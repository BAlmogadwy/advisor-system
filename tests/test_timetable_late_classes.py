"""Late classes avoided on request (``timetable_late_classes``; owner, 2026-12-31: "Let staff
choose": a tick in the Generate window, off unless they tick it).

* LC1 — the choice: made with Generate, kept with the timetable, copied with it;
* LC2 — the count: what a late class is, and when any is counted at all;
* LC3 — the ranking, and what an optional step may not do;
* LC4 — the planning of whole weeks: the price of a late class;
* LC5 — the pass over the late classes of a timetable of one department;
* LC6 — the step that finds rooms at the end of a run (``timetable_secondary_recovery``);
* LC7 — whole runs.

The tick itself: ``tests/frontend/timetable-generate-times.test.cjs``, ``timetable-late-classes.test.cjs``
and ``tests/test_timetable_generate_times_browser.py``.
"""

from __future__ import annotations

import itertools
import json
import re
from copy import deepcopy
from pathlib import Path
from random import Random

import pytest

from core.models import (
    AuditLog,
    Room,
    ScenarioSectionHome,
    SectionPlacement,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services import timetable_late_class_moves as moves
from core.services import timetable_optimizer_v2
from core.services import timetable_secondary_recovery as recovery
from core.services import timetable_secondary_recovery_runner as recovery_runner
from core.services.instructor_availability import KIND_UNAVAILABLE, TimeRule, compile_rules
from core.services.section_teacher_assignment import board_holders_scope
from core.services.timetable_assignment_models import (
    CanonicalPattern,
    RiskTier,
    SectionMeeting,
    SectionState,
    StudentProfile,
    TimetableEvaluationResult,
    TimetableMove,
)
from core.services.timetable_candidate_eval import evaluate_generated_timetable_candidate
from core.services.timetable_exact_rooming import ExactRoomingError
from core.services.timetable_generate import generate_workspace_scenario
from core.services.timetable_group_week import (
    LATE_CLASS,
    NO_SEAT,
    NO_SEAT_AVOIDING_LATE,
    _Search,
)
from core.services.timetable_group_week_candidates import STARTS, add_group_weeks
from core.services.timetable_late_classes import (
    LATE_FROM,
    avoiding_late_classes,
    is_late,
    late_classes,
    late_classes_scope,
)
from core.services.timetable_optimisation_policy import (
    DayOffAnchor,
    DayOffPolicy,
    day_off_scope,
    evaluation_is_better,
    evaluation_order_key,
    evaluation_vetoes,
    finished_timetable_is_better,
    ranked_score,
    schedule_metrics_of,
    without_a_seat,
)
from core.services.timetable_room_supply import (
    RoomSupply,
    room_supply_scope,
    rooms_in_force,
)
from core.services.timetable_run_seed import seeded_timetable_run
from core.services.timetable_scenario_copy import copy_timetable_scenario
from core.services.timetable_work_budget import capture_search_stops
from tests import test_group_week_candidates as weeks_given
from tests.test_generate_custom_slots import generate  # noqa: F401  (fixture)
from tests.test_group_week import ONE as ONE_CLASS
from tests.test_group_week import WINDOWS, make, one_week, people, problem, week
from tests.test_group_week_candidates import (  # noqa: F401  (fixtures)
    _judged,
    _problem,
    _read,
    college,
    on,
)
from tests.test_one_teacher_pipeline import _current_run, _full_run, _score_of_saved_board

SUN, MON, TUE, WED, THU = range(5)
NINE, NOON, FOUR = (540, 615), (720, 795), (960, 1035)
TICKED = {"avoid_late_classes": True}


# ── LC1: the choice ──────────────────────────────────────────────────────


@pytest.mark.django_db
def test_lc1_only_the_tick_of_staff_avoids_late_classes(generate) -> None:  # noqa: F811
    _http, post, scaffold = generate
    for sent, kept in (({}, False), ({"avoid_late_classes": False}, False), (TICKED, True)):
        assert post(**sent).status_code == 201
        assert scaffold.call_args.kwargs["avoid_late_classes"] is kept
        made = AuditLog.objects.filter(action="tw.generate_workspace").latest("pk")
        assert json.loads(made.details_json)["avoid_late_classes"] is kept


@pytest.mark.django_db
@pytest.mark.parametrize("sent", ["true", 1, 0, None, [], "no"])
def test_lc1b_the_choice_is_yes_or_no(generate, sent) -> None:  # noqa: F811
    _http, post, scaffold = generate
    answer = post(avoid_late_classes=sent)
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "VALIDATION_GENERATE")
    scaffold.assert_not_called()


@pytest.mark.django_db
def test_lc1c_the_new_engine_cannot_and_says_so(generate) -> None:  # noqa: F811
    _http, post, scaffold = generate
    answer = post(engine="scheduler", section="M", **TICKED)
    assert (answer.status_code, answer.json()["error"]["code"]) == (
        400,
        "LATE_CLASSES_NEED_CLASSIC",
    )
    scaffold.assert_not_called()
    assert post(engine="scheduler", section="M", avoid_late_classes=False).status_code == 201


@pytest.mark.django_db
def test_lc1d_the_timetable_keeps_the_choice_and_its_copy_too(monkeypatch) -> None:
    monkeypatch.setattr("core.services.timetable_generate.get_student_ids", lambda **_kw: [])
    monkeypatch.setattr(
        "core.services.recommender_batch.batch_recommend_multi_program",
        lambda student_ids, _year, _term: {},
    )
    assert TimetableScenario.objects.create(name="by hand").avoid_late_classes is False
    for name, chosen in (("as ever", {}), ("ticked", TICKED)):
        made = generate_workspace_scenario(
            year=1448,
            semester=2,
            program="AI",
            run_autoplace=False,
            scenario_name=name,
            **chosen,
        )
        kept = TimetableScenario.objects.get(pk=made["scenario"]["id"])
        assert kept.avoid_late_classes is bool(chosen), name
        copy_timetable_scenario(kept.pk, name=f"{name}, again", created_by="staff")
        copied = TimetableScenario.objects.get(name=f"{name}, again")
        assert copied.avoid_late_classes is bool(chosen), name


# ── LC2: the count ───────────────────────────────────────────────────────


def _pattern(family: str, *classes) -> CanonicalPattern:
    """The week with a class at each (day, (start, end))."""
    return CanonicalPattern(
        pattern_id=f"{family}: {classes}",
        signature=f"{family}: {classes}",
        meetings=[SectionMeeting(day, *times) for day, times in classes],
        pattern_family=family,
        duration_permutation="",
        is_lab_mixed=False,
        meeting_count=len(classes),
        days_used=frozenset(day for day, _times in classes),
        slot_fingerprint="",
    )


def _section(name: str, *classes, seats: int = 40, **changed) -> SectionState:
    """Section ``name`` ("A" or "A2": the second of course A), with a class at each of
    ``classes``. Its family of weeks is its own."""
    now = _pattern(name, *classes)
    return SectionState(
        section_id=name,
        course_code=name[0],
        meetings=list(now.meetings),
        max_capacity=seats,
        reserve_capacity=0,
        pattern_id=now.pattern_id,
        pattern_family=name,
        **changed,
    )


def test_lc2_a_class_is_late_from_a_quarter_to_four_on() -> None:
    assert LATE_FROM == 15 * 60 + 45
    assert [is_late(LATE_FROM + minutes) for minutes in (-1, 0, 1)] == [False, True, True]
    # The start counts: a lab that began at a quarter to three may end late.
    assert late_classes([_section("A", (SUN, (885, 985)))]) == 0
    two = _section("A", (SUN, FOUR), (TUE, FOUR), (THU, NINE))
    assert late_classes([two, _section("B", (SUN, FOUR))]) == 3
    # On two boards a section has its classes twice, and they are two classes a week.
    assert late_classes([_section("A", *[(SUN, FOUR), (TUE, FOUR)] * 2)]) == 2
    # Nobody stays on campus for an online class.
    for online in ({"is_online": True}, {"delivery_is_online": True}):
        assert late_classes([_section("A", (SUN, FOUR), **online)]) == 0


@pytest.mark.django_db
def test_lc2b_counted_only_for_a_timetable_that_avoids_them(on, college) -> None:  # noqa: F811
    other = TimetableScenario.objects.create(name="ticked", avoid_late_classes=True)
    states, facts = _read(college.sc)
    late = states[0]
    late.meetings = [SectionMeeting(day, *FOUR) for day in (SUN, TUE)]

    def said() -> int | None:
        assert avoiding_late_classes() is ("late_classes" in _judged(states, facts).quality_score)
        return _judged(states, facts).quality_score.get("late_classes")

    assert said() is None
    with late_classes_scope(college.sc.id):
        assert said() is None
        with late_classes_scope(other.id):
            assert said() == 2
        assert said() is None
    with pytest.raises(ZeroDivisionError), late_classes_scope(other.id):
        raise ZeroDivisionError
    assert said() is None


def test_lc2c_both_pages_name_the_hour_from_which_a_class_is_late() -> None:
    """The words behind the sign say 15:45. Whoever changes the hour changes them too."""
    hour = f"{LATE_FROM // 60:02}:{LATE_FROM % 60:02}"
    root = Path(__file__).resolve().parents[1]
    page = (root / "core/templates/core/timetable_workspace.html").read_text(encoding="utf-8")
    split = (root / "static/js/page-timetable-workspace-split.js").read_text(encoding="utf-8")
    for text, words in itertools.product((page, split), ("Fewer classes start at", "تبدأ الساعة")):
        said = re.findall(words + r" (?:<bdi[^>]*>)?(\d\d:\d\d)", text)
        assert said == [hour], words


# ── LC3: the ranking, and what a step may not do ─────────────────────────


HAND = (0, 0, 0, 0, 9000, 2, 0, 0, 0)
#: Another seat gone in a general course, one won there, and one in a main course for two there.
SOLD, WON, FOR_A_MAIN = (
    (0, 0, 0, 0, 1000, 3, 0, 0, 0),
    (0, 0, 0, 0, 12_999, 1, 0, 0, 0),
    (0, 0, 0, 0, 9240, 4, 0, 0, 0),
)
MAIN_COURSE = (0, 0, 1, 0, 9000, 2, 0, 0, 0)


def _waiting(minutes: int) -> tuple[int, ...]:
    return (*HAND[:4], HAND[4] + minutes, *HAND[5:])


def _board(
    late: int | None, score=HAND, *, idle: int = 0, days: int = 4, english: int | None = None
) -> TimetableEvaluationResult:
    quality: dict = {
        "instructor_schedule": {
            "working_days": days,
            "idle_minutes": idle,
            "working_days_by_instructor": {"7": days},
            "idle_minutes_by_instructor": {"7": idle},
            "affected_instructors": 1,
        }
    }
    if late is not None:
        quality["late_classes"] = late
    if english is not None:
        quality["english_access"] = {
            "violations": english,
            "blocked_students": 0,
            "time_unseated": 0,
            "by_course": {},
            "pairs": [],
            "capacity_short": {},
            "placed_sections": 10,
        }
    return TimetableEvaluationResult("x", tuple(score), {}, [], [], [], [], quality_score=quality)


def test_lc3_the_ranking_has_the_seats_before_the_late_classes() -> None:
    """The price of the planning stands on the waiting, and the seats missing in general
    courses before both. The score that is saved, gated and shown has none of it."""
    assert (LATE_CLASS, NO_SEAT) == (4_000, 8_000)
    assert ranked_score(_board(None)) == HAND
    assert ranked_score(_board(0)) == (0, 0, 0, 0, 2, 9000, 0, 0, 0)
    assert ranked_score(_board(3)) == (0, 0, 0, 0, 2, 21_000, 0, 0, 0)
    assert _board(3).lexicographic_score == HAND
    # The older score has its one count of the seats among the hard positions, and another
    # thing at the place of the general courses.
    assert ranked_score(_board(3, HAND[:6])) == (0, 0, 0, 0, 21_000, 2)


def test_lc3a_between_whole_timetables_no_late_class_buys_a_seat() -> None:
    """Neither is a step from the other, so no rule for steps is asked: the ranking decides."""
    for few, many in ((_board(0, SOLD), _board(50)), (_board(0, HAND), _board(50, WON))):
        assert evaluation_order_key(many) < evaluation_order_key(few)
        assert finished_timetable_is_better(many, few)
        assert not finished_timetable_is_better(few, many)
    # With as many seats the late classes count, and nothing here where none are avoided.
    assert finished_timetable_is_better(_board(1), _board(2))
    assert finished_timetable_is_better(_board(None, SOLD), _board(None))


def test_lc3b_a_late_class_is_worth_so_much_waiting_and_no_seat(on) -> None:  # noqa: F811
    assert evaluation_is_better(_board(0, _waiting(3_999)), _board(1))
    assert not evaluation_is_better(_board(0, _waiting(4_000)), _board(1))
    # Not one seat, however many late classes it would save.
    assert not evaluation_is_better(_board(0, SOLD), _board(9))
    assert not evaluation_is_better(_board(0, (0, 0, 1, 0, 0, 0, 0, 0, 0)), _board(9))
    # But for a seat that counts more, and for an English gain.
    assert evaluation_is_better(_board(0, FOR_A_MAIN), _board(1, MAIN_COURSE))
    assert evaluation_is_better(_board(0, SOLD, english=0), _board(1, english=3))
    # The board in hand counts, not the trial before.
    assert evaluation_is_better(
        _board(0, SOLD), _board(1, SOLD), feasibility_ceilings=_board(2, SOLD)
    )
    assert not evaluation_is_better(
        _board(0, SOLD), _board(1, SOLD), feasibility_ceilings=_board(2)
    )
    # Where nothing is avoided the score decides alone, as ever.
    assert evaluation_is_better(_board(None, SOLD), _board(None))


def test_lc3c_no_optional_step_adds_a_late_class(on) -> None:  # noqa: F811
    """A teacher's idle ranks before the waiting, where the price stands, and may not buy one.
    Neither may any amount of waiting."""
    less = _waiting(-5_000)
    assert evaluation_is_better(_board(1, less), _board(1, idle=60))
    assert not evaluation_is_better(_board(1, less), _board(0, idle=60))
    assert not evaluation_is_better(_board(1, less), _board(0))
    assert evaluation_is_better(_board(None, less), _board(None, idle=60))
    # A seat, a teacher's first free day and an English gain come first.
    assert evaluation_is_better(_board(1, WON), _board(0))
    assert evaluation_is_better(_board(1), _board(0, days=5))
    assert not evaluation_is_better(_board(1, days=3), _board(0, days=4))
    assert evaluation_is_better(_board(1, english=0), _board(0, english=3))
    # The stage that looks for seats alone is not asked.
    assert evaluation_vetoes(_board(1), _board(0))


# ── LC4: the planning of whole weeks ─────────────────────────────────────


@pytest.fixture
def one_department(on, college):  # noqa: F811
    """The men of CS and IS without a department on any section, so built course by course.
    The last class of the day starts at 16:00, and there is one lecture room."""
    ScenarioSectionHome.objects.all().delete()
    college.sc.slot_config = [
        *college.sc.slot_config[:3],
        {"label": "L4", "start": "16:00", "end": "17:15"},
    ]
    college.sc.save()
    for code, kind in (("R1", "lecture"), ("R2", "lecture"), ("R3", "lab")):
        Room.objects.create(
            room_code=code, room_type=kind, section="M", capacity=40, department="CS,IS"
        )
    return college


def _late_in(weeks) -> int:
    return sum(start >= LATE_FROM for one in weeks for _day, start, _end in one)


def test_lc4_the_planning_goes_late_only_for_a_seat() -> None:
    """The class times of these weeks start at 9:00, 10:50, 13:00, 14:45 and 16:30."""
    sections = [make(course, "S1", now=week((0, 4)), weeks=ONE_CLASS) for course in "ABCD"]
    made = one_week(problem(sections, people(30, "ABCD"), late_from=LATE_FROM))
    assert (made.no_seat, _late_in(made.weeks)) == (0, 0)
    # One day, two class times, two courses of the same students: one of them goes late.
    last_two = (week((0, 3)), week((0, 4)))
    sections = [make(course, "S1", now=last_two[1], weeks=last_two) for course in "AB"]
    made = one_week(problem(sections, people(30, "AB"), late_from=LATE_FROM))
    assert (made.no_seat, _late_in(made.weeks)) == (0, 1)


def test_lc4b_what_a_late_class_costs_there() -> None:
    def price(classes, *, online: bool = False, late_from: int | None = LATE_FROM) -> int:
        section = make("A", "S1", now=classes, weeks=(), online=online)
        given = problem([section], people(1, "A"), late_from=late_from)
        (own,) = _Search(given, Random(1), lambda _tries: False).own_price
        return own

    early, late, both = week((0, 0)), week((0, 4)), week((0, 4), (2, 4))
    assert [price(one) for one in (early, late, both)] == [0, LATE_CLASS, 2 * LATE_CLASS]
    # A seat costs more than a section with four late classes, the most that any has, though
    # its student would wait five days from the first class of the day to the last.
    a_day = WINDOWS[-1][0] - WINDOWS[0][1]
    assert NO_SEAT < 4 * LATE_CLASS + 5 * a_day < NO_SEAT_AVOIDING_LATE
    assert [price(one, late_from=None) for one in (early, late, both)] == [0, 0, 0]
    assert [price(one, online=True) for one in (early, late, both)] == [0, 0, 0]
    # The other prices of a week stay as they are.
    beside = week((0, 3), (2, 4))
    assert price(beside) == price(beside, late_from=None) + LATE_CLASS


@pytest.mark.parametrize("days", [(0, 2), (0, 2, 4), (0, 1, 2, 3)], ids=["two", "three", "four"])
def test_lc4f_a_section_stays_late_for_the_seat_of_one_student(days) -> None:
    """31 students take A, late or at nine. One of them takes B too, at nine on one of its
    days, and would wait all day there. With B at another hour A starts at nine."""
    late, early = (week(*((day, at) for day in days)) for at in (4, 0))

    def planned(at: int) -> tuple[int, int]:
        sections = [
            make("A", "S1", now=early, weeks=(early, late)),
            make("B", "S1", now=week((0, at)), weeks=()),
        ]
        both = people(1, "AB", name="both", regular=False, in_groups=False)
        made = one_week(problem(sections, [*people(30, "A"), *both], late_from=LATE_FROM))
        return made.no_seat, _late_in(made.weeks)

    assert planned(0) == (0, len(days))
    assert planned(1) == (0, 0)


@pytest.mark.django_db
def test_lc4c_the_planning_is_told_of_the_choice(on, college) -> None:  # noqa: F811
    for avoid in (False, True):
        TimetableScenario.objects.filter(pk=college.sc.id).update(avoid_late_classes=avoid)
        with late_classes_scope(college.sc.id):
            assert _problem(college.sc)[0].late_from == (LATE_FROM if avoid else None)


@pytest.mark.django_db
def test_lc4d_one_department_is_planned_so_too(one_department, settings) -> None:
    """Whole weeks are planned for it, and its ranking counts what they were chosen by: the
    distances between the sections of one teacher, and the rooms. Without the tick, or with
    the switch of the planning off, it is built as before."""
    scenario = one_department.sc
    for switch, avoid in ((True, False), (False, True), (True, True)):
        settings.TIMETABLE_GROUP_WEEK = switch
        TimetableScenario.objects.filter(pk=scenario.pk).update(avoid_late_classes=avoid)
        with (
            late_classes_scope(scenario.pk),
            room_supply_scope(scenario.pk),
            board_holders_scope(scenario.pk),
        ):
            states, facts = _read(scenario)
            start = _judged(states, facts)
            candidates = [{"id": "compact_0", "strategy": "compact", "sections": states}]
            made = add_group_weeks(scenario.pk, candidates, [start], **facts)
        planned = switch and avoid
        assert (made is not None and made.weeks == STARTS) is planned
        assert ("price" in start.quality_score["section_pairs"]) is planned
        assert ("minutes_without_room" in start.quality_score) is planned


CLASH = {**weeks_given.MONDAY, "GS300-S1": ((0, 540, 640),)}


@pytest.mark.django_db
@pytest.mark.parametrize("avoid", [True, False], ids=["avoided", "not avoided"])
@pytest.mark.parametrize(
    ("planned", "missing", "goes_on"),
    [
        # In the first week ten who take English cannot come to GS300.
        (((5, CLASH), (99 * NO_SEAT, weeks_given.MONDAY)), (20, 10), (1, 0)),
        (((9, weeks_given.MONDAY), (5, weeks_given.LATE)), (10, 10), (1, 1)),
    ],
    ids=["fewer seats missing", "as many"],
)
def test_lc4e_of_the_planned_weeks_the_one_with_the_most_seats_goes_on(
    on,  # noqa: F811
    college,  # noqa: F811
    monkeypatch,
    planned,
    missing,
    goes_on,
    avoid,
) -> None:
    """By the site's own seating, whatever the price of the planner, which decides between weeks
    with as many seats. Where late classes are not avoided the price alone decides. (Ten are
    without a seat here in every week.)"""
    TimetableScenario.objects.filter(pk=college.sc.id).update(avoid_late_classes=avoid)
    with late_classes_scope(college.sc.id):
        made, _candidates, _first = weeks_given._with_planned(college, monkeypatch, *planned)
    names = ("compact_5", "compact_6")
    seats = {one.candidate_id: without_a_seat(one.lexicographic_score) for one in made.ranked}
    assert tuple(seats[name] for name in names) == missing
    assert made.kept
    assert made.ranked[0].candidate_id == names[goes_on[0] if avoid else goes_on[1]]


# ── LC5: the pass over the late classes ──────────────────────────────────


class World:
    """Sections and the weeks each may have, students and what they take. ``run`` hands them
    to the pass as a run of Generate does."""

    def __init__(self, settings, *, tiers: str = "") -> None:
        settings.TIMETABLE_TIERED_OBJECTIVE_ENABLED = True
        settings.TIMETABLE_PR4_INSTRUCTOR_CLASH_ENABLED = True
        self.sections: dict[str, SectionState] = {}
        self.catalog: dict[str, list[CanonicalPattern]] = {}
        self.students: dict[str, StudentProfile] = {}
        self.teachers: dict[str, frozenset[int]] = {}
        #: The courses named here are general ones.
        self.general = tiers
        self.stops: list[dict] = []

    def section(self, name: str, *weeks, teacher: int | None = None, **changed) -> None:
        """Its week now, then the others it may have. A week is a tuple of (day, times)."""
        self.sections[name] = _section(name, *weeks[0], **changed)
        self.catalog[name] = [_pattern(name, *one) for one in weeks]
        if teacher is not None:
            self.teachers[name] = frozenset({teacher})

    def take(self, courses: str, students: int = 1) -> None:
        for _ in range(students):
            name = f"P{len(self.students):02}"
            self.students[name] = StudentProfile(name, "AI", list(courses), RiskTier.C, 1.0)

    def facts(self) -> dict:
        courses = {section.course_code for section in self.sections.values()}
        return {
            "student_profiles": self.students,
            "course_rigidity": dict.fromkeys(courses, 1.0),
            "section_instructor_ids": self.teachers,
            "course_tiers": {c: "T3" if c in self.general else "T1" for c in courses},
        }

    def judged(self) -> TimetableEvaluationResult:
        return evaluate_generated_timetable_candidate(
            candidate_id="check",
            generated_sections=list(self.sections.values()),
            **self.facts(),
        )

    def judged_better(self, moved: dict[str, tuple]) -> bool:
        """Whether the searches would take the sections there."""
        start, kept = self.judged(), dict(self.sections)
        for name, its in moved.items():
            self.sections[name] = _section(name, its)
        better = evaluation_is_better(
            self.judged(),
            start,
            day_ceilings=schedule_metrics_of(start),
            feasibility_ceilings=start,
        )
        self.sections = kept
        return better

    def run(self, **more) -> TimetableEvaluationResult | None:
        with capture_search_stops() as stops:
            made = moves.move_late_classes_earlier(
                sections_by_id=self.sections,
                pattern_catalog=self.catalog,
                **self.facts(),
                **more,
            )
        self.stops = [stop for stop in stops if stop["stage"] == "late_classes"]
        return made

    def recovered(self, *, oracle=None, **more) -> dict:
        """The step that finds rooms, on a copy of the sections; ``sections`` are its board
        afterwards. ``oracle``: the classes without a room, by default those counted."""
        rooms = rooms_in_force()

        def counted(states) -> int:
            return rooms.minutes_without_room(states) // 75 if rooms else 0

        def room_evaluator(states) -> dict:
            missing = (oracle or counted)(states)
            return {
                "unassigned_count": missing,
                "recoverable_section_ids": list(self.sections) if missing else [],
            }

        made = recovery.recover_secondary_quality(
            current_eval=self.judged(),
            sections_by_id=self.sections,
            pattern_catalog=self.catalog,
            room_evaluator=room_evaluator,
            **self.facts(),
            **more,
        )
        self.sections = {section.section_id: section for section in made["improved_sections"]}
        return made

    def week(self, name: str) -> list[tuple[int, tuple[int, int]]]:
        return [(m.day, (m.start_min, m.end_min)) for m in self.sections[name].meetings]


@pytest.fixture
def world(settings):
    """A timetable that avoids late classes, whose rooms are not counted."""
    token = _force(True)
    yield World(settings, tiers="G")
    token()


def _force(avoid: bool, rooms=None):
    """The choice, and the rooms, in force as in a run. Returns what undoes it."""
    from core.services import timetable_late_classes, timetable_room_supply

    chosen = timetable_late_classes._IN_FORCE.set(avoid)
    counted = timetable_room_supply._IN_FORCE.set(rooms)

    def undo() -> None:
        timetable_late_classes._IN_FORCE.reset(chosen)
        timetable_room_supply._IN_FORCE.reset(counted)

    return undo


def test_lc5_a_late_class_goes_where_its_students_are_free(world) -> None:
    """Nobody has it in the way of another class, so no search would ever try it."""
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)], [(MON, NINE)])
    world.section("B", [(SUN, NINE)])
    world.take("AB", 5)
    before = world.judged()
    made = world.run()
    assert world.week("A") == [(MON, NINE)]
    assert made.quality_score["late_classes"] == 0
    assert (before.quality_score["late_classes"], before.unresolved_student_ids) == (1, [])
    # What it hands back is the board as it stands.
    again = world.judged()
    assert made.lexicographic_score == again.lexicographic_score
    assert made.quality_score == again.quality_score
    assert [(stop["reason"], stop["work"]) for stop in world.stops] == [("completed", 8)]


def test_lc5b_fewer_late_classes_when_none_is_out_of_reach(world) -> None:
    world.section("A", [(SUN, FOUR), (TUE, FOUR)], [(SUN, NINE), (TUE, FOUR)])
    world.take("A")
    assert world.run().quality_score["late_classes"] == 1
    assert world.week("A") == [(SUN, NINE), (TUE, FOUR)]


def test_lc5b2_as_late_on_another_day_is_no_gain(world) -> None:
    """Its students would wait less there. That is the business of the searches."""
    world.section("A", [(SUN, FOUR)], [(MON, FOUR)])
    world.section("B", [(SUN, NINE)])
    world.take("AB")
    assert (world.run(), world.stops[0]["work"]) == (None, 0)


def test_lc5c_the_class_in_its_way_moves_with_it(world) -> None:
    """B has the only early hour of A, and may have another one."""
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.section("B", [(SUN, NINE)], [(SUN, FOUR)], [(SUN, NOON)])
    world.take("AB", 5)
    assert world.run().quality_score["late_classes"] == 0
    assert (world.week("A"), world.week("B")) == ([(SUN, NINE)], [(SUN, NOON)])


@pytest.mark.parametrize("course", ["B", "G"], ids=["a main course", "a general course"])
def test_lc5d_no_seat_is_sold_for_it(world, course) -> None:
    """One of the five students would lose the other course, and that one cannot move."""
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.section(course, [(SUN, NINE)])
    world.take("A", 4)
    world.take(f"A{course}")
    assert world.run() is None
    assert world.week("A") == [(SUN, FOUR)]


def test_lc5e_the_rules_between_sections_stay(world, settings) -> None:
    """Neither a teacher twice at one time, nor two sections of one course, nor three days in a
    row. The other section of the teacher, or of the course, makes way when it may."""
    settings.TIMETABLE_SECTION_DAY_SPREAD = True
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)], teacher=7)
    world.section("B", [(SUN, NINE)], teacher=7)
    world.section("C", [(MON, FOUR)], [(MON, NINE)])
    world.section("C2", [(MON, NINE)])
    world.section("D", [(SUN, NINE), (TUE, NINE), (THU, FOUR)], [(d, NOON) for d in (1, 2, 3)])
    world.take("A")
    world.take("B")
    world.take("C", 2)
    world.take("D")
    assert world.run() is None
    world.catalog["B"].append(_pattern("B", (SUN, NOON)))
    world.catalog["C2"].append(_pattern("C2", (WED, NINE)))
    assert world.run().quality_score["late_classes"] == 1
    assert [world.week(name) for name in ("A", "B", "C", "C2")] == [
        [(SUN, NINE)],
        [(SUN, NOON)],
        [(MON, NINE)],
        [(WED, NINE)],
    ]


def test_lc5f_no_class_loses_its_room(world) -> None:
    """One lecture room for A and B, who have no student in common. B leaves it when it may."""
    undo = _force(True, RoomSupply({"lecture": [40]}, {}))
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.section("B", [(SUN, NINE)])
    world.take("A", 3)
    world.take("B", 3)
    assert world.run() is None
    world.catalog["B"].append(_pattern("B", (MON, NINE)))
    assert world.run().quality_score["late_classes"] == 0
    assert (world.week("A"), world.week("B")) == ([(SUN, NINE)], [(MON, NINE)])
    undo()


def test_lc5c2_the_other_one_does_not_go_late_for_it(world) -> None:
    """Two late classes for one would be a gain, and staff would ask why B stands there."""
    world.section("A", [(SUN, FOUR), (TUE, FOUR)], [(SUN, NINE), (TUE, NINE)])
    world.section("B", [(SUN, NINE)], [(MON, FOUR)])
    world.take("AB")
    assert world.run() is None


def test_lc5g_what_may_not_move_stays(world) -> None:
    """A locked section and an online one, also where they are in the way of another."""
    for name, more in (("A", {}), ("B", {"is_online": True}), ("C", {"delivery_is_online": True})):
        world.section(name, [(SUN, FOUR)], [(SUN, NINE)], **more)
        world.take(name)
    assert world.run(locked_section_ids={"A"}) is None
    assert world.run().quality_score["late_classes"] == 0
    assert [world.week(name)[0][1] for name in "ABC"] == [NINE, FOUR, FOUR]
    world.section("D", [(MON, FOUR)], [(MON, NINE)])
    world.section("E", [(MON, NINE)], [(MON, NOON)], is_online=True)
    world.section("F", [(MON, NINE)], [(MON, NOON)])
    world.take("DE")
    assert world.run() is None
    world.take("DF")
    world.students.pop("P03")  # the one with the online class
    assert world.run(locked_section_ids={"F"}) is None
    assert world.run().quality_score["late_classes"] == 0


def test_lc5h_nothing_moves_where_nothing_is_avoided(world) -> None:
    """Without the tick, and in a timetable of several departments, which has too many
    sections for it. Then nothing is judged either."""
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.section("B", [(MON, NINE)])
    world.take("AB")
    undo = _force(False)
    assert (world.run(), world.stops) == (None, [])
    undo()
    world.sections["B"].home = "CS"
    assert (world.run(), world.stops) == (None, [])
    world.sections["B"].home = ""
    assert world.run().quality_score["late_classes"] == 0


def test_lc5i_it_stops_on_counted_work_and_says_so(world, monkeypatch) -> None:
    """Four late classes, three better weeks for each, and work for two evaluations of a board
    of four sections: the better one of these two is kept."""
    for name in "ABCD":
        world.section(name, [(SUN, FOUR)], *([(day, NINE)] for day in (SUN, MON, TUE)))
        world.take(name)
    monkeypatch.setattr(moves, "MAX_WORK", 2 * 4 * 4)
    made = world.run()
    assert made.quality_score["late_classes"] == 3
    assert [(stop["reason"], stop["work"]) for stop in world.stops] == [("work_limit", 32)]
    monkeypatch.undo()


def test_lc5j_a_cancelled_run_stops_here_too(world) -> None:
    class Cancelled(Exception):
        pass

    def checkpoint() -> None:
        raise Cancelled

    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.take("A")
    with pytest.raises(Cancelled):
        world.run(checkpoint=checkpoint)
    assert world.week("A") == [(SUN, FOUR)]


def test_lc5k_the_same_board_always_ends_the_same_way(settings) -> None:
    """Three courses of the same students, all late, and three early hours that any may have."""
    ends = []
    for order in itertools.permutations("ABC"):
        undo = _force(True)
        world = World(settings)
        for name in order:
            world.section(name, *([(SUN, times)] for times in (FOUR, NINE, NOON)), [(MON, NINE)])
        world.take("ABC", 4)
        assert world.run().quality_score["late_classes"] == 0
        ends.append({name: world.week(name) for name in "ABC"})
        undo()
    assert all(end == ends[0] for end in ends)


# ── LC6: the step that finds rooms at the end of a run ───────────────────


@pytest.fixture
def no_last_look(monkeypatch):
    """The step without the pass over the late classes that ends it."""
    monkeypatch.setattr(recovery, "move_late_classes_earlier", lambda **_facts: None)


def _two_for_one_room(world, *weeks) -> None:
    """A and B, who have no student in common, in the one room at nine on Sunday. A stays
    there; B may go to ``weeks``."""
    world.section("A", [(SUN, NINE)])
    world.section("B", [(SUN, NINE)], *weeks)
    world.take("A", 3)
    world.take("B", 3)


@pytest.mark.parametrize("avoid", [True, False], ids=["avoided", "not avoided"])
def test_lc6_a_room_at_an_earlier_hour_comes_first(settings, no_last_look, avoid) -> None:
    """The step keeps the first week that has a room. The late one comes first in the
    catalogue."""
    undo = _force(avoid, RoomSupply({"lecture": [40]}, {}))
    world = World(settings)
    _two_for_one_room(world, [(MON, FOUR)], [(MON, NINE)])
    report = world.recovered()["report"]
    assert (report["room_shortages_before"], report["room_shortages_after"]) == (1, 0)
    assert world.week("B") == [(MON, NINE if avoid else FOUR)]
    undo()


def test_lc6b_a_room_at_a_late_hour_is_better_than_none(world) -> None:
    """The pass over the late classes that follows does not take it away again."""
    undo = _force(True, RoomSupply({"lecture": [40]}, {}))
    _two_for_one_room(world, [(MON, FOUR)])
    report = world.recovered()["report"]
    assert (report["room_shortages_before"], report["room_shortages_after"]) == (1, 0)
    assert world.week("B") == [(MON, FOUR)]
    undo()


def test_lc6c_the_moves_that_find_a_room_are_tried_first(world) -> None:
    """The step stops after so many evaluations. With one it finds the room at a late hour, though
    the first week in the order is an earlier one, in which A has a room and B has none."""
    undo = _force(True, RoomSupply({"lecture": [40]}, {}))
    _two_for_one_room(world, [(TUE, NINE)], [(MON, FOUR)])
    world.section("C", [(TUE, NINE)])
    world.take("C")
    report = world.recovered(max_evaluations=1)["report"]
    assert (report["evaluations"], report["room_shortages_after"]) == (1, 0)
    assert world.week("B") == [(MON, FOUR)]
    undo()


def test_lc6c2_the_order_of_the_moves(world) -> None:
    """One room, and too many classes at nine on Sunday and on Tuesday."""
    undo = _force(True, RoomSupply({"lecture": [40]}, {}))
    weeks = {
        "A": ([(SUN, NINE)], [(MON, NINE)], [(MON, FOUR)], [(WED, FOUR)]),
        "B": ([(SUN, NINE), (TUE, NINE)], [(MON, NOON), (THU, NOON)]),
        "C": ([(TUE, NINE)],),
        "L": ([(WED, FOUR)], [(WED, NOON)], [(THU, FOUR)], [(SUN, NINE)]),
    }
    for name, its in weeks.items():
        world.section(name, *its)

    def to(name: str, number: int) -> tuple[str, str, str]:
        now, then = weeks[name][0], weeks[name][number]
        return name, _pattern(name, *now).pattern_id, _pattern(name, *then).pattern_id

    late_to_late = TimetableMove("repattern", *to("L", 2))
    a_late_room = TimetableMove("repattern", *to("A", 2))
    they_change_places = TimetableMove("swap", *to("A", 3), *to("L", 3))
    nowhere = TimetableMove("repattern", "C", "", "no such week")
    a_room = TimetableMove("repattern", *to("A", 1))
    earlier = TimetableMove("repattern", *to("L", 1))
    a_class_more_at_nine = TimetableMove("repattern", *to("L", 3))
    two_rooms = TimetableMove("repattern", *to("B", 1))
    given = [late_to_late, a_late_room, they_change_places, nowhere, a_room, earlier]
    given += [a_class_more_at_nine, two_rooms]
    facts = given, world.sections, world.catalog
    assert recovery.earlier_places_first(*facts, for_a_room=True) == [
        two_rooms,
        a_room,
        a_late_room,
        earlier,
        a_class_more_at_nine,
        late_to_late,
        they_change_places,
        nowhere,
    ]
    given.remove(a_late_room)
    assert recovery.earlier_places_first(*facts, for_a_room=False) == given
    given.append(a_late_room)
    assert recovery.earlier_places_first(*facts, for_a_room=False) == given[:-1]
    assert all(world.week(name) == sorted(its[0]) for name, its in weeks.items())
    undo()


@pytest.mark.parametrize("avoid", [True, False], ids=["avoided", "not avoided"])
def test_lc6d_no_waiting_is_bought_with_a_late_class(settings, no_last_look, avoid) -> None:
    """Sixty students would wait two and a half hours less if A came between B and C, at ten to
    four. That is more than the price of a late class, but where the step only shortens the
    waiting it adds none."""
    undo = _force(avoid)
    world = World(settings)
    world.section("A", [(SUN, NOON)], [(SUN, (950, 1025))], seats=60)
    world.section("B", [(SUN, (870, 945))], seats=60)
    world.section("C", [(SUN, (1030, 1105))], seats=60)
    world.take("ABC", 60)
    world.recovered()
    assert world.week("A") == [(SUN, NOON if avoid else (950, 1025))]
    undo()


def test_lc6e_what_starts_late_is_moved_once_more_at_the_end(world) -> None:
    """Nobody lacks a seat or a room, and nobody would wait less: the rest of the step has no
    reason to move A."""
    undo = _force(True, RoomSupply({"lecture": [40]}, {}))
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.take("A", 3)
    made = world.recovered()
    assert world.week("A") == [(SUN, NINE)]
    assert (made["report"]["applied"], made["report"]["accepted_moves"]) == (True, [])
    assert made["eval"].quality_score["late_classes"] == 0
    assert made["report"]["score_after"] == list(world.judged().lexicographic_score)
    undo()


@pytest.mark.parametrize("known", [True, False], ids=["none is free", "none can be found out"])
def test_lc6f_the_rooms_as_they_are_given_out_hold_for_that_too(world, known) -> None:
    """And not only as they are counted: at nine there is none for A."""

    def oracle(states) -> int:
        if moved := [s for s in states if s.meetings[0].start_min != 960]:
            if not known:
                raise ExactRoomingError("no answer")
            return len(moved)
        return 0

    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.take("A", 3)
    made = world.recovered(oracle=oracle)
    assert (world.week("A"), made["report"]["applied"]) == ([(SUN, FOUR)], False)
    assert made["room_evaluation"]["unassigned_count"] == 0


def test_lc6f2_so_do_the_seats_and_what_may_not_move(world) -> None:
    """At nine a seat in the main course M is won and one in the general course G lost. The
    searches make that trade, this step does not. And a locked section stays, and a teacher's
    hours are kept."""
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)], teacher=7)
    world.section("M", [(SUN, FOUR)])
    world.section("G", [(SUN, NINE)])
    world.take("AM")
    world.take("AG")
    assert world.judged_better({"A": (SUN, NINE)})
    assert world.recovered()["report"]["applied"] is False
    world.catalog["A"].append(_pattern("A", (MON, NINE)))
    monday = compile_rules([TimeRule(7, KIND_UNAVAILABLE, 1 << MON, 0, 12 * 60)])
    for held in ({"locked_section_ids": {"A"}}, {"instructor_availability": monday}):
        assert world.recovered(**held)["report"]["applied"] is False
    assert world.recovered()["report"]["applied"] is True
    assert world.week("A") == [(MON, NINE)]


def test_lc6f3_so_do_the_idle_minutes_of_each_teacher(world) -> None:
    """A has two teachers. At nine one of them would wait 240 minutes more and the other 260
    less. The searches make that trade too (``DayOffPolicy``, R4), this step does not."""
    world.section("A", [(SUN, FOUR)], [(SUN, NINE)])
    world.section("B", [(SUN, (870, 945))], teacher=7)
    world.section("C", [(SUN, (620, 695))], teacher=8)
    for course in "ABC":
        world.take(course)

    def recovered(*teachers: int) -> bool:
        world.teachers["A"] = frozenset(teachers)
        start = world.judged()
        anchor = DayOffAnchor.from_metrics(schedule_metrics_of(start), padded=True, universe=(7, 8))
        with day_off_scope(DayOffPolicy(anchor, start.lexicographic_score, "saved_board")):
            assert world.judged_better({"A": (SUN, NINE)})
            return world.recovered()["report"]["applied"]

    assert recovered(7, 8) is False
    assert recovered(8) is True


def test_lc6g_of_several_departments_only_the_waiting_buys_none(world, monkeypatch) -> None:
    """There the planning has looked for a room at every earlier hour, and the step has far
    too few evaluations for so many sections to look again."""
    asked = []
    real = recovery.earlier_places_first

    def spy(*given, for_a_room: bool):
        asked.append(for_a_room)
        return real(*given, for_a_room=for_a_room)

    monkeypatch.setattr(recovery, "earlier_places_first", spy)
    undo = _force(True, RoomSupply({"lecture": [40]}, {}))
    _two_for_one_room(world, [(MON, NINE)])
    world.section("C", [(SUN, NOON)])
    world.take("AC")  # who waits, so that the step also looks at the waiting
    before = deepcopy(world.sections)
    world.recovered()
    assert True in asked and False in asked
    asked.clear()
    world.sections = before
    world.sections["A"].home = "CS"
    world.recovered()
    assert asked and True not in asked
    undo()


def _late_on_the_board(scenario) -> int:
    """Counted from what is saved, without the module under test: GS300 is online."""
    rows = SectionPlacement.objects.filter(board__scenario=scenario)
    rows = rows.exclude(term_section__course_code="GS300")
    return len({(r.term_section_id, r.day) for r in rows if str(r.start_time)[:5] >= "15:45"})


@pytest.fixture
def last_step(one_department, settings):
    """The step on the saved timetable, as at the end of a run: its report and the result."""
    settings.TIMETABLE_SECONDARY_RECOVERY_ENABLED = True
    settings.TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED = True
    scenario = one_department.sc

    def run(avoid: bool) -> tuple[dict, dict]:
        TimetableScenario.objects.filter(pk=scenario.pk).update(avoid_late_classes=avoid)
        _states, facts = _read(scenario)
        result: dict = {}
        with (
            late_classes_scope(scenario.pk),
            room_supply_scope(scenario.pk),
            board_holders_scope(scenario.pk),
        ):
            report = recovery_runner.run_secondary_recovery_for_scenario(
                scenario.pk,
                result,
                facts["student_profiles"],
                facts["course_rigidity"],
                facts["section_instructor_ids"],
                facts["course_tiers"],
            )
        return report, result

    return run


@pytest.mark.django_db
@pytest.mark.parametrize("avoid", [True, False], ids=["avoided", "not avoided"])
def test_lc6h_it_is_saved_when_nothing_else_is_won(one_department, last_step, avoid) -> None:
    """The step first gives every class its room. Then CS201, the one course of its students,
    is put late with the rooms it has, and nothing but that can be better."""
    for number in range(4, 9):
        Room.objects.create(
            room_code=f"R{number}",
            room_type="lecture" if number < 8 else "lab",
            section="M",
            capacity=40,
            department="CS,IS",
        )
    report, _result = last_step(avoid)
    assert (report["applied"], report["room_shortages_after"]) == (True, 0)
    late = {"start_time": "16:00", "end_time": "17:15"}
    SectionPlacement.objects.filter(term_section__course_code="CS201").update(**late)
    TermSectionMeeting.objects.filter(term_section__course_code="CS201").update(**late)
    before = _late_on_the_board(one_department.sc)
    report, result = last_step(avoid)
    assert report["room_shortages_before"] == report["room_shortages_after"] == 0
    assert report["soft_unresolved_before"] == report["soft_unresolved_after"]
    assert report["applied"] is avoid
    assert before >= 2
    assert _late_on_the_board(one_department.sc) == (0 if avoid else before)
    if avoid:
        assert result["quality_score"]["late_classes"] == 0


@pytest.mark.django_db
@pytest.mark.parametrize("avoid", [True, False], ids=["avoided", "not avoided"])
def test_lc6i_what_it_cannot_save_stays(last_step, monkeypatch, avoid) -> None:
    """It saves classes that need a room of the college. If it moved another one, nothing of all
    it found would be saved (``persistence_guard_rejected``). ENG101 has rooms of its own, GS300
    is online. CS112 is locked by staff. A timetable without the tick keeps the step it had."""
    given: dict = {}

    class Enough(Exception):
        pass

    def spy(**facts) -> None:
        given.update(facts)
        raise Enough

    monkeypatch.setattr(recovery_runner, "recover_secondary_quality", spy)
    with pytest.raises(Enough):
        last_step(avoid)
    held = given["locked_section_ids"]
    assert {sid.split("::")[0] for sid in held} == {
        "CS112",
        *(("ENG101", "GS300") if avoid else ()),
    }
    assert held < set(given["sections_by_id"])


# ── LC7: whole runs ──────────────────────────────────────────────────────


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("planned", "searches"),
    [(True, {}), (False, {}), (False, {"max_iterations": 0})],
    ids=["planned by groups", "course by course", "without the searches"],
)
def test_lc7_generate_then_optimise(one_department, settings, planned, searches) -> None:
    """With the tick fewer classes start late, nobody more is without a seat and no class more
    without a room, and the run says how many are left. Optimise has the choice from the
    timetable: here it finds one that was built without it. In so small a timetable the
    searches find an hour for every class too, so once they do nothing."""
    settings.TIMETABLE_GROUP_WEEK = planned
    scenario = one_department.sc

    def ran(run, avoid: bool) -> tuple[dict, int, tuple[int, int]]:
        """The result, the late classes on the board, and the seats and rooms missing there."""
        TimetableScenario.objects.filter(pk=scenario.pk).update(avoid_late_classes=avoid)
        with seeded_timetable_run(2):
            result = run(scenario, **searches)
        assert result["safety_blocked"] is False
        score = _score_of_saved_board(scenario)
        assert result["final_score"][:6] == score[:6]  # the seats and the waiting
        missing = sum(score[i] for i in (2, 3, 5))
        rooms = SectionPlacement.objects.filter(room="UNASSIGNED").count()
        return result, _late_on_the_board(scenario), (missing, rooms)

    result, before, plain = ran(_full_run, False)
    assert before > 0
    assert "group_week" not in result
    assert "late_classes" not in result["quality_score"]
    assert "baseline_late_classes" not in _current_run(scenario, **searches)

    result, left, missing = ran(_current_run, True)
    assert result["baseline_late_classes"] == before
    assert result["quality_score"]["late_classes"] == left < before
    assert missing[0] <= plain[0] and missing[1] <= plain[1]

    result, left, missing = ran(_full_run, True)
    assert ("group_week" in result) is planned
    assert "baseline_late_classes" not in result
    assert result["quality_score"]["late_classes"] == left < before
    assert missing[0] <= plain[0] and missing[1] <= plain[1]


@pytest.mark.django_db
def test_lc7b_the_rooms_are_known_without_the_planning_of_weeks(
    one_department, settings, monkeypatch
) -> None:
    """The step asks for them, whatever the switch of the group weeks says. Without the tick
    nobody does."""
    settings.TIMETABLE_GROUP_WEEK = False
    known = []

    def step(**_facts) -> None:
        known.append(rooms_in_force() is not None)

    monkeypatch.setattr(timetable_optimizer_v2, "move_late_classes_earlier", step)
    scenario = one_department.sc
    for avoid in (False, True):
        TimetableScenario.objects.filter(pk=scenario.pk).update(avoid_late_classes=avoid)
        for run in (_full_run, _current_run):
            run(scenario, max_iterations=0)
            assert known.pop() is avoid
