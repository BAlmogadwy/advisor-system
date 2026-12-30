"""The weeks planned group by group, as candidates of Generate (``TIMETABLE_GROUP_WEEK``).

``timetable_group_week`` plans weeks from plain data. This module reads that data from one
timetable, and gives each finished week back as one more candidate: the best candidate of the
strategies, at other class times. Two questions, two judges:

* Is a planned week better than what Generate has? The site's own ranking says so, as for
  every other candidate.
* Which of those that are? The planner's own price: it weighs all the wishes of the owner
  together, where the ranking looks at one after the other. (On timetable 82, 24 weeks: the
  week with the lowest price makes a regular student wait 23 minutes less than the one the
  ranking would take, 2026-12-30.)

The run goes on from the week it keeps like from any other.

No rule has a second copy here. The weeks a section may have come from the pattern catalogue
and the online windows, the teachers' hours from their availability, who may meet from the
section holders, the limits and the departments from the sections themselves.
"""

from __future__ import annotations

import copy
import logging
from collections import defaultdict
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from random import Random
from typing import Any

from core.services.timetable_assignment_models import (
    CanonicalPattern,
    SectionMeeting,
    SectionState,
    StudentProfile,
    TimetableEvaluationResult,
)
from core.services.timetable_constraints import (
    count_instructor_availability_violations,
    count_instructor_clashes,
    count_instructor_daily_overloads,
    days_form_day_run,
    has_same_course_overlap,
)
from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_demand import load_scenario_course_demands
from core.services.timetable_english_plan import active_plan
from core.services.timetable_flags import (
    get_group_week_ceiling_seconds,
    is_group_week_active,
    is_planned_by_groups,
)
from core.services.timetable_group_week import (
    DAYS,
    Plan,
    PlanSection,
    PlanStudent,
    Week,
    WeekProblem,
    plan_weeks,
)
from core.services.timetable_instructor_availability import InstructorAvailability
from core.services.timetable_pr4_instructor import (
    get_instructor_daily_cap,
    is_instructor_clash_enabled,
    is_instructor_daily_cap_enabled,
)
from core.services.timetable_regular_students import regular_student_ids
from core.services.timetable_run_seed import random_for
from core.services.timetable_section_holders import SectionHolders, holders_in_force
from core.services.timetable_work_budget import WorkBudget

logger = logging.getLogger(__name__)

STAGE = "group_week"

#: The weeks to finish. The best of four is about a tenth better than a single one, and the
#: best of eight was among the first four (timetable 82, 2026-12-30); each takes about as
#: long as one strategy of Generate.
STARTS = 4

#: Without the rule of so many classes a day for a teacher.
_NO_CAP = 99

_Teachers = dict[str, frozenset[int]]


@dataclass(frozen=True)
class GroupWeeks:
    """What came of it. ``ranked`` holds every candidate again, the one to go on with first."""

    ranked: list[TimetableEvaluationResult]
    #: The first of them is a planned week.
    kept: bool
    #: The groups planned, and the weeks finished.
    groups: int
    weeks: int
    #: The teachers whose sections and hours leave no day of the week free, and the sections.
    never_free: dict[int, frozenset[str]]

    def report(
        self, quality_score: Mapping[str, Any] | None, section_instructor_ids: _Teachers | None
    ) -> dict[str, Any]:
        """For the result of the run: the facts, and by name who comes on every day in the
        finished week because the same sections leave no other way."""
        from core.models import Instructor

        schedule = (quality_score or {}).get("instructor_schedule") or {}
        days = schedule.get("working_days_by_instructor") or {}
        every_day = [
            teacher
            for teacher, sections in self.never_free.items()
            if int(days.get(str(teacher), 0)) >= DAYS
            and sections <= _sections_of(teacher, section_instructor_ids or {})
        ]
        names = Instructor.objects.filter(pk__in=every_day).order_by("full_name")
        return {
            "groups": self.groups,
            "weeks": self.weeks,
            "kept": self.kept,
            "no_free_day": list(names.values_list("full_name", flat=True)),
        }


def add_group_weeks(
    scenario_id: int,
    candidates: list[dict],
    ranked: list[TimetableEvaluationResult],
    *,
    student_profiles: dict[str, StudentProfile],
    course_rigidity: dict[str, float],
    section_instructor_ids: _Teachers | None,
    course_tiers: dict[str, str] | None,
    locked_section_ids: set[str],
    availability: InstructorAvailability,
    checkpoint: Callable[[], None] | None = None,
) -> GroupWeeks | None:
    """Plan the weeks, add them to ``candidates`` and rank everything again.

    They start from the best candidate so far and carry the name of its strategy, whose
    placements they move. None: the switch is off, the timetable is of one department, there
    is nothing to plan, or the run is a try of another English arrangement: such a try
    follows when none of the planned weeks was the best, and is run as without them.
    """
    if not is_group_week_active() or not ranked or active_plan():
        return None
    from core.services.timetable_candidate_eval import (
        evaluate_generated_timetable_candidate,
        rank_evaluated_candidates,
    )

    holders = holders_in_force()
    base = next((c for c in candidates if c["id"] == ranked[0].candidate_id), None)
    if holders is None or base is None or not is_planned_by_groups(base["sections"]):
        return None
    teachers = section_instructor_ids or {}
    timetable = _Timetable(
        scenario_id,
        base["sections"],
        teachers=teachers,
        holders=holders,
        availability=availability,
        locked=locked_section_ids,
    )
    plan = _plan(timetable.problem(student_profiles), checkpoint)
    if not plan.starts:
        return None

    strategy = base.get("strategy") or base["id"].rsplit("_", 1)[0]
    number = 1 + max(int(c["id"].rsplit("_", 1)[1]) for c in candidates)
    before = (*plan.forbidden_before, *_broken_rules(base["sections"], teachers, availability))
    planned: list[dict] = []
    price: dict[str, int] = {}
    for start in plan.starts:
        sections = timetable.sections_with(start.weeks)
        # The planner's own counts know the helpers and the rooms too; the site's functions
        # know the hours, and look at the sections as they will be saved. Each kind by itself:
        # a room found does not pay for a person in two places.
        broken = (*start.forbidden, *_broken_rules(sections, teachers, availability))
        if any(mine > theirs for mine, theirs in zip(broken, before, strict=True)):
            # Hardly ever: the planner's price forbids it. The other weeks stay.
            logger.warning("A planned week breaks more rules: %s, before %s", broken, before)
            continue
        name = f"{strategy}_{number}"
        planned.append({"id": name, "strategy": strategy, "sections": sections})
        price[name] = start.price
        number += 1
    judged = [
        evaluate_generated_timetable_candidate(
            candidate_id=candidate["id"],
            generated_sections=candidate["sections"],
            student_profiles=student_profiles,
            course_rigidity=course_rigidity,
            section_instructor_ids=section_instructor_ids,
            course_tiers=course_tiers,
        )
        for candidate in planned
    ]
    candidates.extend(planned)
    again = rank_evaluated_candidates([*ranked, *judged])
    order = [result.candidate_id for result in again]
    better = [name for name in order[: order.index(ranked[0].candidate_id)] if name in price]
    if better:
        again.insert(0, again.pop(order.index(min(better, key=price.__getitem__))))
    logger.info(
        "Planned %d week(s) for %d groups, %d better than %s; on with %s: %s",
        len(planned),
        plan.groups,
        len(better),
        ranked[0].lexicographic_score,
        again[0].candidate_id,
        again[0].lexicographic_score,
    )
    return GroupWeeks(
        ranked=again,
        kept=bool(better),
        groups=plan.groups,
        weeks=len(planned),
        never_free={t: _sections_of(t, teachers) for t in plan.never_free if isinstance(t, int)},
    )


def _sections_of(teacher: int, teachers: _Teachers) -> frozenset[str]:
    return frozenset(section for section, people in teachers.items() if teacher in people)


def _plan(problem: WeekProblem, checkpoint: Callable[[], None] | None) -> Plan:
    """The search under its ceiling: a machine too slow for all starts keeps the finished
    ones, and the run says that it stopped there."""
    budget = WorkBudget(STAGE, max_work=None, ceiling_seconds=get_group_week_ceiling_seconds())

    def stop(tries: int) -> bool:
        if checkpoint:
            checkpoint()
        budget.spend(tries)
        return budget.exhausted()

    plan = plan_weeks(problem, random_for(STAGE) or Random(42), starts=STARTS, stop=stop)
    budget.finish()
    for start in plan.starts:
        logger.info(
            "Planned week: price %d, %d without a seat, waiting %d / %d minutes",
            start.price,
            start.no_seat,
            start.waiting_regular,
            start.waiting_others,
        )
    return plan


def _broken_rules(
    sections: Sequence[SectionState], teachers: _Teachers, availability: InstructorAvailability
) -> tuple[int, ...]:
    """What no candidate may have more of, by the site's own functions: a teacher in two
    places, over the classes of a day or outside the hours, and two sections of a course at
    one time that may not meet."""
    by_id = {section.section_id: section for section in sections}
    return (
        count_instructor_clashes(by_id, teachers) if is_instructor_clash_enabled() else 0,
        count_instructor_daily_overloads(by_id, teachers, get_instructor_daily_cap())
        if is_instructor_daily_cap_enabled()
        else 0,
        count_instructor_availability_violations(
            by_id,
            teachers,
            availability,
            exempt=[section.section_id for section in sections if _is_online(section)],
        ),
        int(has_same_course_overlap(by_id)),
    )


def _is_online(section: SectionState) -> bool:
    return section.is_online or section.delivery_is_online


def _week_of(meetings: Sequence[SectionMeeting]) -> Week:
    """Each class once: a section that stands on two boards has its classes twice."""
    return tuple(sorted({(m.day, m.start_min, m.end_min) for m in meetings}))


def _lengths(week: Week) -> list[int]:
    return sorted(end - start for _day, start, end in week)


class _Timetable:
    """The sections of one candidate, as the planner needs them and back."""

    def __init__(
        self,
        scenario_id: int,
        sections: Sequence[SectionState],
        *,
        teachers: _Teachers,
        holders: SectionHolders,
        availability: InstructorAvailability,
        locked: set[str],
    ) -> None:
        from core.models import ScenarioSectionBudget, TimetableScenario
        from core.services.timetable_optimizer_v2 import (
            _build_pattern_catalog_for_scenario,
            _catalog_rules,
        )

        self.scenario = TimetableScenario.objects.get(pk=scenario_id)
        self.sections = list(sections)
        self.teachers, self.holders = teachers, holders
        self.availability, self.locked = availability, locked
        self.catalog: dict[str, list[CanonicalPattern]] = _build_pattern_catalog_for_scenario(
            scenario_id, **_catalog_rules(availability, teachers)
        )
        self.credits = {
            budget.course_key or budget.course_code: budget.credit_hours
            for budget in ScenarioSectionBudget.objects.filter(scenario_id=scenario_id)
        }
        #: The name of each week of the catalogue, for the stages that come after.
        self.pattern_ids: dict[tuple[str, Week], str] = {}
        self.online_weeks = self._online_weeks()

    # ── To the planner ───────────────────────────────────────────────────

    def problem(self, student_profiles: Mapping[str, StudentProfile]) -> WeekProblem:
        sections = tuple(self._section(section) for section in self.sections)
        courses = {section.course for section in sections}
        regulars = self._regular(student_profiles, courses)
        students = []
        for key, profile in sorted(student_profiles.items()):
            wanted = tuple(sorted(courses.intersection(profile.recommended_courses)))
            if wanted:
                regular = key in regulars
                intensive = any(get_course_meeting_policy(course) for course in wanted)
                students.append(
                    PlanStudent(
                        key=key,
                        courses=wanted,
                        home=profile.home,
                        programme=profile.department,
                        regular=regular,
                        in_groups=regular or intensive,
                    )
                )
        return WeekProblem(
            sections=sections,
            students=tuple(students),
            never_together=self._never_together(),
            pairs=self._pairs(),
            follows=self.holders.meetings_adjacency,
            starts=self._starts(),
            online_starts=tuple(
                (start,) for start in sorted({week[0][1] for week in self.online_weeks.get(1, [])})
            ),
            rooms=self._rooms(),
            daily_cap=get_instructor_daily_cap() if is_instructor_daily_cap_enabled() else _NO_CAP,
        )

    def _regular(self, profiles: Mapping[str, StudentProfile], courses: set[str]) -> set[str]:
        """The regular students, by the courses of THIS week. The profiles do not know: they
        are read before the run, when a new timetable has no section yet, and then everybody
        passes for regular. Where nobody is regular, all are planned as if they were."""
        found = regular_student_ids(
            self.scenario.pk,
            load_scenario_course_demands(self.scenario.pk),
            {int(key): profile.department for key, profile in profiles.items()},
            offered=courses,
        )
        return {str(student) for student in found} or set(profiles)

    def _section(self, section: SectionState) -> PlanSection:
        from core.services.timetable_rooming import _room_type_for_credit_duration

        week = _week_of(section.meetings)
        online, course = _is_online(section), section.course_code
        in_a_room = section.uses_shared_room and not online
        credits = int(self.credits.get(course) or 3)
        return PlanSection(
            key=section.section_id,
            course=course,
            limit=section.max_capacity,
            now=week,
            weeks=self._weeks(section, week),
            home=section.home,
            online=online,
            teachers=tuple(sorted(self.teachers.get(section.section_id) or ())),
            chairs=section.room_demand() if in_a_room else 0,
            lab_lengths=frozenset(
                length
                for length in _lengths(week)
                if in_a_room and _room_type_for_credit_duration(credits, length) == "lab"
            ),
        )

    def _weeks(self, section: SectionState, now: Week) -> tuple[Week, ...]:
        """The weeks a section may have: of its own kind, inside its teacher's hours, and
        three days in a row only where the hours leave nothing else. None for a section that
        is locked, and none for one whose classes stand on two boards: it stays. (Intensive
        English is read from one of its boards and saved on all, so it may move.)"""
        if section.section_id in self.locked or len(now) != len(section.meetings):
            return ()
        if _is_online(section):
            weeks = self.online_weeks.get(len(now), [])
            fitting = [week for week in weeks if _lengths(week) == _lengths(now)]
        else:
            fitting = []
            for pattern in self.catalog.get(section.pattern_family, ()):
                week = _week_of(pattern.meetings)
                self.pattern_ids[section.pattern_family, week] = pattern.pattern_id
                if not self._outside_the_hours(section, week):
                    fitting.append(week)
        spread = [week for week in fitting if not days_form_day_run(day for day, _s, _e in week)]
        return tuple(spread or fitting)

    def _outside_the_hours(self, section: SectionState, week: Week) -> bool:
        return bool(self.availability) and any(
            self.availability.blocks(teacher, day, start, end)
            for teacher in self.teachers.get(section.section_id) or ()
            for day, start, end in week
        )

    def _online_weeks(self) -> dict[int, list[Week]]:
        """The weeks in the online windows, by the number of classes; none without them:
        then an online section stays where it is, as in every search of the site."""
        from core.services.timetable_online_windows import (
            WINDOW_DAYS,
            active_online_windows,
            online_window_meeting_options,
        )
        from core.services.timetable_slot_config import _minutes
        from core.services.timetable_validation import blocked_slot_keys

        out: dict[int, list[Week]] = defaultdict(list)
        windows = active_online_windows(self.scenario.slot_config, self.scenario.lab_slot_config)
        if windows:
            blocked = blocked_slot_keys(self.scenario.blocked_slots)
            for classes in {1, *(len(section.meetings) for section in self.sections)}:
                for option in online_window_meeting_options(classes, windows, blocked):
                    out[classes].append(
                        tuple(
                            sorted(
                                (
                                    WINDOW_DAYS.index(meeting["day"]),
                                    int(_minutes(meeting["start"]) or 0),
                                    int(_minutes(meeting["end"]) or 0),
                                )
                                for meeting in option
                            )
                        )
                    )
        return out

    def _never_together(self) -> frozenset[tuple[int, int]]:
        """Two sections of one person, who may only help in one of them, and two of one
        course that may not meet. The holders do not know the English sections, the teachers
        of the run do."""
        nobody: frozenset = frozenset()
        people = [
            self.holders.of.get(section.section_id, nobody)
            | self.teachers.get(section.section_id, nobody)
            for section in self.sections
        ]
        out = set()
        for b, second in enumerate(self.sections):
            for a, first in enumerate(self.sections[:b]):
                if not people[a].isdisjoint(people[b]) or (
                    first.course_code == second.course_code
                    and not get_course_meeting_policy(first.course_code)
                    and not self.holders.may_meet(first.section_id, second.section_id)
                ):
                    out.add((a, b))
        return frozenset(out)

    def _pairs(self) -> tuple[tuple[int, int], ...]:
        """The sections of a course that one person has, real or supposed, two by two. English
        has none: nobody holds its sections."""
        of_person: dict[tuple[str, Hashable], list[int]] = defaultdict(list)
        for index, section in enumerate(self.sections):
            if not _is_online(section):
                for person in sorted(self.holders.team.get(section.section_id, ()), key=str):
                    of_person[section.course_code, person].append(index)
        pairs = [
            pair for mine in of_person.values() for pair in zip(mine[::2], mine[1::2], strict=False)
        ]
        return tuple(dict.fromkeys(pairs))

    def _starts(self) -> tuple[tuple[int, ...], ...]:
        """When the lectures of the day start, by class time. Two that overlap are one class
        time: a new timetable has 10:30 and 10:50. A class counts as at the nearest start,
        so a lab that starts five minutes earlier is at the same hour."""
        from core.services.timetable_autoplace import DEFAULT_SLOTS, placeable_slots
        from core.services.timetable_slot_config import _minutes

        slots = placeable_slots(self.scenario.slot_config or DEFAULT_SLOTS)
        times: list[list[int]] = []
        until = 0  # the end of the first lecture of the class time at hand
        for start, end in sorted(
            {(int(_minutes(slot["start"]) or 0), int(_minutes(slot["end"]) or 0)) for slot in slots}
        ):
            if times and start < until:
                times[-1].append(start)
            else:
                times.append([start])
                until = end
        return tuple(map(tuple, times))

    def _rooms(self) -> dict[str, list[int]] | None:
        """The chairs of the rooms the boards may use, by kind. None: no rooms are known,
        and then the site gives none either."""
        from core.models import DeliveryBoard
        from core.services.timetable_rooming import get_programme_rooms

        programmes = {
            programme.strip()
            for names in DeliveryBoard.objects.filter(scenario=self.scenario).values_list(
                "program", flat=True
            )
            for programme in (names or "").split(",")
            if programme.strip()
        }
        rooms: dict[str, list[int]] = defaultdict(list)
        for room in get_programme_rooms(sorted(programmes)):
            if self.scenario.gender not in ("M", "F") or room["section"] == self.scenario.gender:
                rooms[room["room_type"]].append(room["capacity"])
        return dict(rooms) or None

    # ── And back ─────────────────────────────────────────────────────────

    def sections_with(self, weeks: Sequence[Week]) -> list[SectionState]:
        """New sections at these class times, everything else as it was."""
        from core.services.timetable_optimizer_v2 import _compute_pattern_id

        sections = copy.deepcopy(self.sections)
        for section, week in zip(sections, weeks, strict=True):
            if week != _week_of(section.meetings):
                section.meetings = [SectionMeeting(*meeting) for meeting in week]
                section.pattern_id = self.pattern_ids.get(
                    (section.pattern_family, week)
                ) or _compute_pattern_id(section.meetings)
        return sections
