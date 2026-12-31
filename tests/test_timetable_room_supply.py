"""A room for every class, to the end of a run (``timetable_room_supply``).

* RS1 — the count: how long classes stand without a room;
* RS2 — which rooms a timetable has, and when they are counted at all;
* RS3 — an optional step takes no class's room, unless it seats many, and no student's seat;
* RS4 — a whole run.

The planning of the weeks counts rooms its own way: ``tests/test_group_week.py``.
"""

from __future__ import annotations

import pytest

from core.models import Room, ScenarioSectionHome, SectionPlacement
from core.services.timetable_assignment_models import (
    SectionMeeting,
    SectionState,
    TimetableEvaluationResult,
)
from core.services.timetable_group_week import FORBIDDEN, NO_FREE_DAY, NO_SEAT
from core.services.timetable_optimisation_policy import (
    MINUTES_FOR_A_SEAT,
    evaluation_is_better,
    evaluation_vetoes,
    ranked_score,
    stage_is_better,
)
from core.services.timetable_room_supply import (
    RoomSupply,
    room_supply_scope,
    rooms_in_force,
)
from core.services.timetable_run_seed import seeded_timetable_run
from tests.test_group_week_candidates import (  # noqa: F401  (fixtures)
    _judged,
    _read,
    college,
    on,
)
from tests.test_one_teacher_pipeline import _current_run, _full_run
from tests.test_timetable_exact_optimise import _bare_run

NINE, TEN, ONE = (540, 615), (650, 725), (780, 855)


def _class(name: str, chairs: int, *times, day: int = 0, **changed) -> SectionState:
    """Section ``name`` of its own course, with a class at each of ``times``."""
    meetings = [SectionMeeting(day, *time) for time in times]
    return SectionState(f"{name}_S1", name, meetings, chairs, 0, **changed)


def _missing(rooms: dict, *sections, **credits) -> int:
    return RoomSupply(rooms, credits).minutes_without_room(sections)


# ── RS1: the count ───────────────────────────────────────────────────────


def test_rs1_each_class_takes_a_room_it_fits_into() -> None:
    rooms = {"lecture": [25, 60, 40]}
    small, middle, large = _class("A", 25, NINE), _class("B", 40, NINE), _class("C", 60, NINE)
    assert _missing(rooms, small, middle, large) == 0
    # Two that need the largest room: one of them has none, for its 75 minutes.
    assert _missing(rooms, small, large, _class("D", 41, NINE)) == 75
    # Three small ones fit into any, and so many rooms there are; a fourth has none.
    three = [_class(name, 20, NINE) for name in "ABC"]
    assert _missing(rooms, *three) == 0
    assert _missing(rooms, *three, _class("D", 20, NINE)) == 75
    # At another hour, or on another day, the rooms are free again.
    assert _missing(rooms, *three, _class("D", 20, TEN)) == 0
    assert _missing(rooms, *three, _class("D", 20, NINE, day=1)) == 0


def test_rs1b_only_the_minutes_at_one_time_count() -> None:
    """A long class from nine to 10:40 and one from ten to 11:15 meet for forty minutes; one
    that begins when the other ends has its room."""
    rooms = {"lecture": [40]}
    long = _class("A", 40, (540, 640))
    assert _missing(rooms, long, _class("B", 40, (600, 675))) == 40
    assert _missing(rooms, long, _class("B", 40, (640, 715))) == 0


def test_rs1c_a_class_that_no_room_can_hold_has_no_better_hour() -> None:
    """It gets no room at any time, and takes none from the others."""
    rooms = {"lecture": [40]}
    assert _missing(rooms, _class("A", 41, NINE)) == 0
    assert _missing(rooms, _class("A", 41, NINE), _class("B", 40, NINE)) == 0
    assert _missing({"lab": [40]}, _class("A", 20, NINE), _class("B", 20, NINE)) == 0
    # Not even one that asks for no chair, where there is no room of its kind.
    assert _missing({"lab": [40]}, _class("A", 0, NINE)) == 0
    assert _missing({"lecture": [40]}, _class("A", 0, NINE), _class("B", 40, NINE)) == 75


def test_rs1d_a_lab_needs_a_lab() -> None:
    """The long class of a course of four hours is a lab, that of another course is not."""
    rooms = {"lecture": [40], "lab": [25]}
    lab, long = (540, 640), _class("B", 25, (540, 640))
    assert _missing(rooms, _class("A", 25, lab), long, A=4, B=2) == 0
    assert _missing(rooms, _class("A", 25, lab), long, A=4, B=4) == 100
    # A course whose hours nobody knows counts as one of three.
    assert _missing(rooms, _class("A", 25, lab), long, A=4) == 0
    # Its lectures need no lab.
    assert _missing(rooms, _class("A", 25, NINE), _class("B", 25, lab), A=4, B=4) == 0


def test_rs1e_who_needs_no_shared_room_takes_none() -> None:
    rooms, here = {"lecture": [40]}, _class("A", 40, NINE)
    assert _missing(rooms, here, _class("B", 40, NINE)) == 75
    for changed in ({"is_online": True}, {"delivery_is_online": True}, {"uses_shared_room": False}):
        assert _missing(rooms, here, _class("B", 40, NINE, **changed)) == 0
    # On two boards a section has its classes twice, and sits in one room.
    assert _missing(rooms, _class("A", 40, NINE, NINE)) == 0
    # The chairs are those its room must have, not its students.
    two = [_class(name, 40, NINE, demand_capacity=44) for name in "BC"]
    assert _missing({"lecture": [40, 44]}, *two) == 75
    assert _missing({"lecture": [44, 44]}, *two) == 0


# ── RS2: which rooms, and when ───────────────────────────────────────────


def _rooms(*rows) -> None:
    for number, (kind, side, chairs, department) in enumerate(rows, start=1):
        Room.objects.create(
            room_code=f"R{number}",
            room_type=kind,
            section=side,
            capacity=chairs,
            department=department,
        )


@pytest.mark.django_db
def test_rs2_the_rooms_of_the_boards_programmes(on, college) -> None:  # noqa: F811
    """The same rooms and the same hours of the courses as the planning of the week."""
    _rooms(
        ("lecture", "M", 40, "CS"),
        ("lecture", "M", 25, "IS,CYP"),
        ("lab", "M", 24, "CS,IS"),
        ("lecture", "F", 90, "CS"),
        ("lecture", "M", 90, "COE"),
    )
    assert rooms_in_force() is None
    with room_supply_scope(college.sc.id):
        supply = rooms_in_force()
    assert rooms_in_force() is None
    assert {kind: sorted(chairs) for kind, chairs in supply.rooms.items()} == {
        "lecture": [25, 40],
        "lab": [24],
    }
    assert supply.credits[college.keys["CS112"]] == 4
    assert supply.credits[college.keys["CS210"]] == 2


@pytest.mark.django_db
def test_rs2b_nothing_is_counted_without_the_switch_or_without_rooms(
    on,  # noqa: F811
    college,  # noqa: F811
    django_assert_num_queries,
) -> None:
    states, facts = _read(college.sc)
    with room_supply_scope(college.sc.id):  # the college has no rooms yet
        assert rooms_in_force() is None
        assert "minutes_without_room" not in _judged(states, facts).quality_score
    _rooms(("lecture", "M", 40, "CS"))
    on.TIMETABLE_GROUP_WEEK = False
    with django_assert_num_queries(0), room_supply_scope(college.sc.id):
        assert rooms_in_force() is None


@pytest.mark.django_db
def test_rs2c_the_evaluation_says_it_for_several_departments(on, college) -> None:  # noqa: F811
    """One lecture room: S1 and S4 of CS163 stand at the same two hours. A timetable of one
    department is built and ranked as before, so nothing is counted there."""
    _rooms(("lecture", "M", 40, "CS"), ("lab", "M", 40, "CS"))
    states, facts = _read(college.sc)
    with room_supply_scope(college.sc.id):
        judged = _judged(states, facts)
        assert judged.quality_score["minutes_without_room"] == 2 * 75
        ScenarioSectionHome.objects.all().delete()
        states, facts = _read(college.sc)
        assert "minutes_without_room" not in _judged(states, facts).quality_score
    assert "minutes_without_room" not in _judged(states, facts).quality_score


# ── RS3: the ranking, and what a step may not do ─────────────────────────


HAND = (0, 0, 0, 0, 5000, 2, 0, 0, 0)
LESS_WAITING = (0, 0, 0, 0, 1000, 2, 0, 0, 0)
#: One student without a main course; and that seat won for two in general courses.
MAIN_COURSE = (0, 0, 1, 0, 5000, 2, 0, 0, 0)
TWO_FOR_ONE = (0, 0, 0, 0, 5240, 4, 0, 0, 0)


def _board(
    missing: int | None,
    score=HAND,
    *,
    idle: int = 0,
    days: int = 4,
    english: int | None = None,
    planned: bool = True,
):
    quality: dict = {
        "instructor_schedule": {
            "working_days": days,
            "idle_minutes": idle,
            "working_days_by_instructor": {"7": days},
            "idle_minutes_by_instructor": {"7": idle},
            "affected_instructors": 1,
        },
        "section_pairs": {"wanted": 10, "apart": 0, **({"price": 0} if planned else {})},
    }
    if missing is not None:
        quality["minutes_without_room"] = missing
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


@pytest.mark.django_db
def test_rs3_a_minute_without_a_room_counts_as_a_minute_of_waiting(on) -> None:  # noqa: F811
    """A low price: a room is found again when that costs next to nothing, and never paid
    for with a seat, not even in a course of the last tier (120 minutes and one more)."""
    assert ranked_score(_board(75)) == (0, 0, 0, 0, 5075, 2, 0, 0, 0)
    assert ranked_score(_board(0)) == ranked_score(_board(None)) == HAND
    # The score that is saved, gated and shown does not carry it.
    assert _board(75).lexicographic_score == HAND
    for better in (evaluation_is_better, stage_is_better):
        assert better(_board(0, (0, 0, 0, 0, 5074, 2, 0, 0, 0)), _board(75))
        assert not better(_board(0, (0, 0, 0, 0, 5076, 2, 0, 0, 0)), _board(75))
        assert not better(_board(0, (0, 0, 0, 0, 5120, 3, 0, 0, 0)), _board(75))


@pytest.mark.django_db
def test_rs3b_no_optional_step_takes_the_room_of_a_class(on) -> None:  # noqa: F811
    """Neither for the students' waiting nor for a teacher's, which ranks before it."""
    assert evaluation_is_better(_board(0, LESS_WAITING, idle=60), _board(0, idle=60))
    assert not evaluation_is_better(_board(1, LESS_WAITING, idle=60), _board(0, idle=60))
    assert evaluation_is_better(_board(0), _board(0, idle=60))
    assert not evaluation_is_better(_board(1), _board(0, idle=60))
    # As many as before is no loss, whatever else the step costs; and the board in hand
    # counts, not the trial before.
    assert evaluation_is_better(_board(75, LESS_WAITING), _board(75))
    assert evaluation_is_better(_board(75, TWO_FOR_ONE), _board(75, MAIN_COURSE))
    assert evaluation_is_better(
        _board(75, LESS_WAITING), _board(75), feasibility_ceilings=_board(150)
    )
    assert not evaluation_is_better(
        _board(75, idle=0), _board(75, idle=60), feasibility_ceilings=_board(0, idle=60)
    )


@pytest.mark.django_db
def test_rs3b2_unless_it_seats_as_many_as_the_planning_asks_for_a_room(on) -> None:  # noqa: F811
    """Fifteen for a class of 75 minutes, twenty for a lab, whatever the courses. The stage
    that only looks for seats is asked too."""
    assert 75 / MINUTES_FOR_A_SEAT * NO_SEAT == FORBIDDEN
    for better in (evaluation_is_better, evaluation_vetoes):
        for missing, seated in ((75, 15), (100, 20)):
            assert better(_board(missing), _board(0, (0, 0, seated, *HAND[3:])))
            assert not better(_board(missing), _board(0, (0, 0, seated - 1, *HAND[3:])))
        assert better(_board(75), _board(0, (0, 0, 5, 5, 5000, 7, 0, 0, 0)))
        assert not better(_board(75), _board(0, (0, 0, 5, 5, 5000, 6, 0, 0, 0)))
        # The older score has one count of them; its last number is another thing.
        assert better(_board(75, HAND[:6]), _board(0, (0, 0, 15, 0, 5000, 2)))
        assert not better(_board(75, HAND[:6]), _board(0, (0, 0, 14, 0, 5000, 9)))


@pytest.mark.django_db
def test_rs3b3_the_stage_that_seeks_seats_names_a_lost_room(on) -> None:  # noqa: F811
    def refusal(before: int, missing: int) -> str | None:
        here = _board(0, (0, 0, before, *HAND[3:]))
        return _bare_run(board=here, baseline=here).refusal(_board(missing))

    assert refusal(1, 0) is None
    assert refusal(1, 75) == "lost_room"
    assert refusal(15, 75) is None


@pytest.mark.django_db
def test_rs3c_an_english_gain_may_cost_a_room(on) -> None:  # noqa: F811
    assert evaluation_is_better(_board(75, english=0), _board(0, english=3))
    assert not evaluation_is_better(_board(75, LESS_WAITING, english=3), _board(0, english=3))


@pytest.mark.django_db
def test_rs3d_no_optional_step_takes_the_seat_of_a_student(on) -> None:  # noqa: F811
    """The planning gives the seats before everything else. The tiered score alone sells one in
    a general course: for 120 minutes of waiting, or for any minute of a teacher's idle."""
    sold = (0, 0, 0, 0, 1000, 3, 0, 0, 0)
    for idle in (0, 60):
        assert evaluation_is_better(_board(0, LESS_WAITING), _board(0, idle=idle))
        assert not evaluation_is_better(_board(0, sold), _board(0, idle=idle))
        # A week that was not planned by groups goes on as before.
        assert evaluation_is_better(
            _board(None, sold, planned=False), _board(None, idle=idle, planned=False)
        )
    # The board in hand counts, not the trial before.
    assert evaluation_is_better(_board(0, sold), _board(0), feasibility_ceilings=_board(0, sold))
    assert not evaluation_is_better(
        _board(0, sold), _board(0, (0, 0, 0, 0, 2000, 3, 0, 0, 0)), feasibility_ceilings=_board(0)
    )
    # For a seat that counts more, and for an English gain, it may. The stage that looks for
    # such seats does not ask.
    assert evaluation_is_better(_board(0, TWO_FOR_ONE), _board(0, MAIN_COURSE))
    assert evaluation_is_better(_board(0, sold, english=0), _board(0, english=3))
    assert evaluation_vetoes(_board(0, sold), _board(0))


@pytest.mark.django_db
def test_rs3e_a_teachers_first_free_day_buys_neither(on) -> None:  # noqa: F811
    """The planning counts it as one seat, and a room as fifteen."""
    assert NO_FREE_DAY == NO_SEAT
    assert evaluation_is_better(_board(0), _board(0, days=5))
    assert not evaluation_is_better(_board(1), _board(0, days=5))
    assert not evaluation_is_better(_board(0, (0, 0, 0, 0, 1000, 3, 0, 0, 0)), _board(0, days=5))


# ── RS4: a whole run ─────────────────────────────────────────────────────


@pytest.mark.django_db
def test_rs4_with_one_lecture_room_every_class_has_it(on, college) -> None:  # noqa: F811
    """Fifteen classes in one room, none at the time of another. Another strategy has a week
    with less waiting there, in which three classes have no room: the run goes on with the
    planned one, and Optimise takes no room afterwards."""
    _rooms(("lecture", "M", 40, "CS"), ("lab", "M", 40, "CS"))

    def without_a_room() -> tuple[int, int]:
        states, _facts = _read(college.sc)
        with room_supply_scope(college.sc.id):
            missing = rooms_in_force().minutes_without_room(states)
        return missing, SectionPlacement.objects.filter(room="UNASSIGNED").count()

    with seeded_timetable_run(2):
        for run in (_full_run, _current_run):
            result = run(college.sc)
            assert result["safety_blocked"] is False
            assert without_a_room() == (0, 0), run.__name__
