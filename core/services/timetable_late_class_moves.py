"""Move the late classes of a timetable to earlier hours, where no student pays with a seat.

For a timetable that avoids late classes (``timetable_late_classes``). The searches of the
optimiser look for seats: they try the sections of the courses in which somebody has none, and
a late class of any other course stays where the placer put it. This pass is about the late
classes alone. It runs on the board the searches end with, before that board is saved, and
again on what the last step makes of it (``timetable_secondary_recovery``): that one finds
classes a room, at a late hour where it must (``earlier_places_first``). A timetable of
several departments does without the pass: it has too many sections for so many trials, and
the price of a late class is part of its planning (``timetable_group_week``).

The sections with late classes take their turn, those with the most first, as long as anything
moves. A section is tried

* alone, in every week of its kind that has fewer late classes;
* and when none of them will do, together with one other section that is in its way there: one
  that meets at those hours, or has the same course or teacher. That one goes to another week
  of its own, with no more late classes than now.

The weeks at which the fewest of their students have another class come first. A move is kept
only when it breaks no structural rule, takes no class its room, and is better by the rule of
every optional step (``evaluation_is_better``): there a late class costs ``LATE_CLASS``, and
no seat is sold to be rid of one. Of several the best is kept.

The pass is bounded by counted work, so the same board always ends the same way. The ceiling in
seconds is for a machine too slow to finish, and the run says when it was reached.
"""

from __future__ import annotations

import heapq
import logging
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from core.services.instructor_availability import EMPTY_AVAILABILITY, InstructorAvailability
from core.services.timetable_assignment_models import (
    CanonicalPattern,
    SectionMeeting,
    SectionState,
    StudentProfile,
    TimetableEvaluationResult,
    TimetableMove,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_five_day_repair import (
    Candidate,
    _alternatives,
    _apply,
    _breaks_a_hard_rule,
    _disturbance,
    _is_campus,
    _moves_of,
    _rollback,
)
from core.services.timetable_flags import is_of_several_departments
from core.services.timetable_late_classes import avoiding_late_classes, late_meetings
from core.services.timetable_optimisation_policy import (
    evaluation_is_better,
    schedule_metrics_of,
)
from core.services.timetable_room_repair import PatternNotInCatalog
from core.services.timetable_room_supply import rooms_in_force
from core.services.timetable_work_budget import WorkBudget

logger = logging.getLogger(__name__)

#: How many weeks are evaluated for one section: alone, and with another section moving too.
SINGLES = 40
PAIRS = 240
#: How many pairs are looked at for one section. Most break a rule or find no room, which
#: costs far less to see than an evaluation.
PAIRS_LOOKED_AT = 3_000
#: The work of the whole pass, in the unit of the local search: an evaluation costs the square
#: of the number of sections.
MAX_WORK = 10_000_000
CEILING_SECONDS = 120.0

_SLOTS_A_DAY = 24 * 60 // 5


def _hours(meetings: Iterable[SectionMeeting]) -> int:
    """The hours of a week as one number: two weeks that share a bit overlap."""
    hours = 0
    for meeting in meetings:
        hours |= meeting.mask << (meeting.day * _SLOTS_A_DAY)
    return hours


@dataclass(frozen=True)
class _Week:
    """A week a section could have."""

    pattern: CanonicalPattern
    hours: int
    late: int


class _Seats:
    """Who sits in which section on the board in hand, and at which hours."""

    def __init__(
        self, sections_by_id: dict[str, SectionState], evaluation: TimetableEvaluationResult
    ) -> None:
        self.hours = {sid: _hours(section.meetings) for sid, section in sections_by_id.items()}
        self.students: dict[str, set[str]] = defaultdict(set)
        self._sections: dict[str, set[str]] = {}
        for student, state in evaluation.assignment_states.items():
            self._sections[student] = set(state.assigned_sections.values())
            for sid in self._sections[student]:
                self.students[sid].add(student)

    def busy(self, sid: str, weeks: Sequence[_Week], *, without: str = "") -> list[int]:
        """For each week: how many students of the section have another class at its hours,
        the classes of the section ``without`` left out."""
        taken = []
        for student in self.students[sid]:
            hours = 0
            for other in self._sections[student]:
                if other not in (sid, without):
                    hours |= self.hours[other]
            taken.append(hours)
        return [sum(1 for hours in taken if hours & week.hours) for week in weeks]


class _Pass:
    def __init__(
        self,
        *,
        sections_by_id: dict[str, SectionState],
        pattern_catalog: dict[str, list[CanonicalPattern]],
        section_instructor_ids: dict[str, frozenset[int]] | None,
        locked_section_ids: set[str] | None,
        availability: InstructorAvailability,
        evaluate: Callable[[], TimetableEvaluationResult],
        keeps: Callable[[TimetableEvaluationResult], bool] | None,
        checkpoint: Callable[[], None] | None,
    ) -> None:
        self.sections = sections_by_id
        self.catalog = pattern_catalog
        self.teachers = section_instructor_ids or {}
        self.availability = availability
        self.evaluate = evaluate
        self.keeps = keeps
        self.checkpoint = checkpoint
        locked = locked_section_ids or set()
        self.movable = [
            sid
            for sid, section in sorted(sections_by_id.items())
            if sid not in locked and _is_campus(section)
        ]
        self.current = evaluate()
        self.moves = 0
        self.work = max(1, len(sections_by_id)) ** 2
        self.budget = WorkBudget("late_classes", max_work=MAX_WORK, ceiling_seconds=CEILING_SECONDS)

    def run(self) -> None:
        #: The number of moves kept when a section was last tried in vain.
        in_vain: dict[str, int] = {}
        while True:
            late = {sid: late_meetings(self.sections[sid].meetings) for sid in self.movable}
            waiting = [sid for sid in self.movable if late[sid] and in_vain.get(sid) != self.moves]
            if not waiting or self.budget.exhausted():
                break
            sid = min(waiting, key=lambda sid: (in_vain.get(sid, -1), -late[sid], sid))
            if self.checkpoint is not None:
                self.checkpoint()
            if not self._move_earlier(sid):
                in_vain[sid] = self.moves
        self.budget.finish()

    # ── One section ──────────────────────────────────────────────────────

    def _move_earlier(self, sid: str) -> bool:
        section = self.sections[sid]
        seats = _Seats(self.sections, self.current)
        now = late_meetings(section.meetings)
        weeks = [week for week in self._weeks(section) if week.late < now]
        weeks = self._in_order(section, weeks, seats.busy(sid, weeks))
        refused = [self._refused([(section, week.pattern)]) for week in weeks]
        best = self._best(
            (
                [(section, week.pattern)]
                for week, why in zip(weeks, refused, strict=True)
                if why is None
            ),
            SINGLES,
        ) or self._best(self._with_another(sid, weeks, refused, seats), PAIRS)
        if best is None:
            return False
        candidate, self.current = best
        _apply(_moves_of(candidate), self.sections, self.catalog)
        self.moves += 1
        return True

    def _weeks(self, section: SectionState) -> list[_Week]:
        return [
            _Week(pattern, _hours(pattern.meetings), late_meetings(pattern.meetings))
            for pattern in _alternatives(section, self.catalog)
        ]

    @staticmethod
    def _in_order(
        section: SectionState, weeks: Sequence[_Week], busy: Sequence[int]
    ) -> list[_Week]:
        """The weeks that suit the students of the section best come first."""
        order = sorted(
            zip(busy, weeks, strict=True),
            key=lambda one: (
                one[0],
                one[1].late,
                _disturbance(section, one[1].pattern),
                one[1].pattern.pattern_id,
            ),
        )
        return [week for _busy, week in order]

    def _with_another(
        self, sid: str, weeks: Sequence[_Week], refused: Sequence[str | None], seats: _Seats
    ) -> list[Candidate]:
        """The section in one of ``weeks`` and one that is in its way there in another."""
        section = self.sections[sid]
        teachers = self.teachers.get(sid, frozenset())

        def pairs() -> Iterator[tuple[tuple[int, int, int, str, int, int], Candidate]]:
            for other_id in self.movable:
                if other_id == sid:
                    continue
                other = self.sections[other_id]
                shared = len(seats.students[sid] & seats.students[other_id])
                related = other.course_code == section.course_code or bool(
                    teachers & self.teachers.get(other_id, frozenset())
                )
                there = seats.hours[other_id]
                # What stops the section alone says who may be in its way: for a rule those
                # of its course or teacher, for a room whoever meets then, else the classes
                # of its own students.
                mine = [
                    week
                    for week, why in zip(weeks, refused, strict=True)
                    if (
                        related
                        if why == "rule"
                        else week.hours & there and (shared or why == "room")
                    )
                ]
                if not mine:
                    continue
                now = late_meetings(other.meetings)
                theirs = [week for week in self._weeks(other) if week.late <= now]
                theirs = self._in_order(other, theirs, seats.busy(other_id, theirs, without=sid))
                busy_mine = seats.busy(sid, mine, without=other_id)
                busy_theirs = seats.busy(other_id, theirs, without=sid)
                for i, week in enumerate(mine):
                    for j, away in enumerate(theirs):
                        busy = busy_mine[i] + busy_theirs[j]
                        if week.hours & away.hours:
                            busy += shared
                        yield (
                            (busy, week.late + away.late - now, i + j, other_id, i, j),
                            [(section, week.pattern), (other, away.pattern)],
                        )

        looked_at = heapq.nsmallest(PAIRS_LOOKED_AT, pairs(), key=lambda one: one[0])
        return [candidate for _key, candidate in looked_at]

    # ── One move ─────────────────────────────────────────────────────────

    def _refused(self, candidate: Candidate) -> str | None:
        """What stops the move before anybody is seated: a "rule", or no "room"."""
        before = self._minutes_without_room()
        try:
            snapshots = _apply(_moves_of(candidate), self.sections, self.catalog)
        except (PatternNotInCatalog, KeyError):
            return "catalog"
        try:
            return self._why(candidate, snapshots, before)
        finally:
            _rollback(snapshots, self.sections)

    def _why(self, candidate: Candidate, snapshots: list[Any], before: int) -> str | None:
        moved = {section.section_id for section, _pattern in candidate}
        if _breaks_a_hard_rule(snapshots, moved, self.sections, self.teachers, self.availability):
            return "rule"
        return "room" if self._minutes_without_room() > before else None

    def _minutes_without_room(self) -> int:
        rooms = rooms_in_force()
        return rooms.minutes_without_room(self.sections.values()) if rooms else 0

    def _best(
        self, candidates: Iterable[Candidate], most: int
    ) -> tuple[Candidate, TimetableEvaluationResult] | None:
        """The best of the first ``most`` candidates that can be evaluated, or None."""
        best: tuple[Candidate, TimetableEvaluationResult] | None = None
        before, evaluated = self._minutes_without_room(), 0
        for candidate in candidates:
            if evaluated >= most or self.budget.exhausted():
                break
            try:
                snapshots = _apply(_moves_of(candidate), self.sections, self.catalog)
            except (PatternNotInCatalog, KeyError):
                continue
            try:
                if self._why(candidate, snapshots, before):
                    continue
                test = self.evaluate()
                evaluated += 1
                self.budget.spend(self.work)
                if evaluation_is_better(
                    test,
                    best[1] if best else self.current,
                    day_ceilings=schedule_metrics_of(self.current),
                    feasibility_ceilings=self.current,
                ) and (self.keeps is None or self.keeps(test)):
                    best = candidate, test
            finally:
                _rollback(snapshots, self.sections)
        return best


def move_late_classes_earlier(
    *,
    sections_by_id: dict[str, SectionState],
    pattern_catalog: dict[str, list[CanonicalPattern]],
    student_profiles: dict[str, StudentProfile],
    course_rigidity: dict[str, float],
    section_instructor_ids: dict[str, frozenset[int]] | None,
    locked_section_ids: set[str] | None = None,
    course_tiers: dict[str, str] | None = None,
    availability: InstructorAvailability = EMPTY_AVAILABILITY,
    keeps: Callable[[TimetableEvaluationResult], bool] | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> TimetableEvaluationResult | None:
    """The pass (see the module docstring). ``sections_by_id`` is the board in hand, changed in
    place. ``keeps`` is what the caller asks of a move beyond the rule of every optional step;
    the board stands as moved while it is asked. ``checkpoint`` (the job's cancellation check)
    may raise out of it. Returns the evaluation of the board as it then stands, or None:
    nothing moved."""
    if not avoiding_late_classes() or is_of_several_departments(sections_by_id.values()):
        return None

    def evaluate() -> TimetableEvaluationResult:
        return evaluate_generated_timetable_candidate(
            candidate_id="late_classes",
            generated_sections=list(sections_by_id.values()),
            student_profiles=student_profiles,
            course_rigidity=course_rigidity,
            section_instructor_ids=section_instructor_ids,
            course_tiers=course_tiers,
        )

    work = _Pass(
        sections_by_id=sections_by_id,
        pattern_catalog=pattern_catalog,
        section_instructor_ids=section_instructor_ids,
        locked_section_ids=locked_section_ids,
        availability=availability,
        evaluate=evaluate,
        keeps=keeps,
        checkpoint=checkpoint,
    )
    work.run()
    if not work.moves:
        return None
    logger.info("Late classes: %d moves to earlier hours", work.moves)
    return work.current


def earlier_places_first(
    moves: list[TimetableMove],
    sections_by_id: dict[str, SectionState],
    pattern_catalog: dict[str, list[CanonicalPattern]],
    *,
    for_a_room: bool,
) -> list[TimetableMove]:
    """The moves of the step that finds rooms (``timetable_secondary_recovery``), which keeps
    the first that serves, in the order for a timetable that avoids late classes. Those after
    which more classes have a room come first, and among them, as among the others, those that
    leave the fewest late classes, and then those that find the most room. Where the step only
    shortens the students' waiting (``for_a_room`` is false) those that add a late class are
    left out. Else the order stays."""
    late: dict[tuple[str, str], int] = {}
    for family, patterns in pattern_catalog.items():
        for pattern in patterns:
            late.setdefault((family, pattern.pattern_id), late_meetings(pattern.meetings))

    def added(move: TimetableMove) -> int:
        more = 0
        for sid, pattern_id in (
            (move.section_id_a, move.to_pattern_id_a),
            (move.section_id_b, move.to_pattern_id_b),
        ):
            if sid and pattern_id:
                section = sections_by_id[sid]
                more += late.get((section.pattern_family, pattern_id), 0)
                more -= late_meetings(section.meetings)
        return more

    if not for_a_room:
        return [move for move in moves if added(move) <= 0]
    rooms = rooms_in_force()
    without = rooms.minutes_without_room(sections_by_id.values()) if rooms else 0

    def key(move: TimetableMove) -> tuple[bool, int, int]:
        found = 0
        if rooms and without:
            try:
                snapshots = _apply([move], sections_by_id, pattern_catalog)
            except (PatternNotInCatalog, KeyError):
                return True, 0, 0
            try:
                left = rooms.minutes_without_room(sections_by_id.values())
            finally:
                _rollback(snapshots, sections_by_id)
            found = max(0, without - left)
        return not found, added(move), -found

    return sorted(moves, key=key)


__all__ = ["earlier_places_first", "move_late_classes_earlier"]
