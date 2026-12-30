"""A course is placed on one board: the board of its own term.

Each board places the courses of its own term. It also places a course of another term when
most of the course's students are on it, because the course's own term may have no board at all
(FE2 stands in term 10 of a plan while its students are on boards 3 to 9). But when the own
term does have a board, that board places the course as well, and the same section then stood on
two boards at two times of the week (CS487 S1, scenario 82).
"""

from __future__ import annotations

import pytest

from core.models import (
    BoardStudentLink,
    DeliveryBoard,
    Room,
    ScenarioStudentCourseRequest,
    SectionPlacement,
)
from core.services.timetable_autoplace import auto_place_scenario
from core.services.timetable_run_seed import seeded_timetable_run
from tests.one_teacher_support import budget, requirement, scenario

pytestmark = pytest.mark.django_db

SLOTS = (("08:00", "09:15"), ("09:30", "10:45"), ("11:00", "12:15"), ("12:30", "13:45"))
STRATEGIES = ("compact", "balanced", "hybrid", "load_balanced", "adaptive")


def _timetable(own_term: int | None, *, later_term: int | None = 4):
    """AI401, two sections. Three of its four students are on the first board (term 2), one is on
    the later board. The other course of each board has all of the board's students."""
    sc, first = scenario()
    sc.slot_config = [{"start": start, "end": end} for start, end in SLOTS]
    sc.lab_slot_config = []
    sc.save()
    first.label, first.display_order = "first", 1
    first.save()
    later = DeliveryBoard.objects.create(
        scenario=sc, label="later", nominal_term=later_term, program="AI", display_order=2
    )
    for code in ("R1", "R2", "R3"):
        Room.objects.create(room_code=code, capacity=60, room_type="lecture", department="AI")
    course = requirement("AI", "AI401", "VISION", term=own_term or 9)
    others = {first: requirement("AI", "AI201", "ML"), later: requirement("AI", "AI301", "NLP")}
    for key, term, sections in (
        (course, own_term, 2),
        (others[first], 2, 1),
        (others[later], later_term, 1),
    ):
        row = budget(sc, key, sections)
        row.programme_term = term
        row.save()
    for board, students in ((first, (1, 2, 3)), (later, (4,))):
        for student in students:
            BoardStudentLink.objects.create(board=board, student_id=student, link_type="primary")
            for key in (course, others[board]):
                ScenarioStudentCourseRequest.objects.create(
                    scenario=sc,
                    student_id=student,
                    course_key=key,
                    course_code=key.split("::", 1)[0],
                    primary_term=board.nominal_term,
                )
    return sc, course


def _week(sc, course) -> dict[str, list[tuple[str, str]]]:
    """Section -> its classes, each as (board, day)."""
    week: dict[str, list[tuple[str, str]]] = {}
    for label, board, day in SectionPlacement.objects.filter(
        board__scenario=sc, term_section__course_key=course
    ).values_list("term_section__section", "board__label", "day"):
        week.setdefault(label, []).append((board, day))
    return week


def _boards(week) -> dict[str, set[str]]:
    return {label: {board for board, _day in classes} for label, classes in week.items()}


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_a_course_stands_on_the_board_of_its_own_term_only(strategy) -> None:
    """Most of its students are on the board that is filled first."""
    sc, course = _timetable(own_term=4)

    with seeded_timetable_run(1):
        auto_place_scenario(sc.id, strategy=strategy, candidate_gen_budget=1.0)

    week = _week(sc, course)
    assert _boards(week) == {"S1": {"later"}, "S2": {"later"}}
    assert {label: len(classes) for label, classes in week.items()} == {"S1": 2, "S2": 2}


def test_a_board_the_exact_solver_leaves_empty_takes_no_course_of_another_term() -> None:
    """``optimal`` solves each board from the board's own courses. One that stays empty is
    filled by the greedy placer after the others: here the first board, which has no course of
    its own, and also the later one when its solve gives nothing in the time it has."""
    sc, course = _timetable(own_term=4)
    sc.section_budgets.filter(programme_term=2).delete()

    auto_place_scenario(sc.id, strategy="optimal", candidate_gen_budget=1.0)

    assert _boards(_week(sc, course)) == {"S1": {"later"}, "S2": {"later"}}


def test_a_board_without_a_term_is_the_own_board_of_the_courses_without_one() -> None:
    sc, course = _timetable(own_term=None, later_term=None)

    auto_place_scenario(sc.id)

    assert _boards(_week(sc, course)) == {"S1": {"later"}, "S2": {"later"}}


def test_a_course_that_lost_its_classes_comes_back_to_its_own_board() -> None:
    sc, course = _timetable(own_term=4)
    auto_place_scenario(sc.id)
    SectionPlacement.objects.filter(board__scenario=sc, term_section__course_key=course).delete()

    auto_place_scenario(sc.id)

    assert _boards(_week(sc, course)) == {"S1": {"later"}, "S2": {"later"}}


@pytest.mark.parametrize("own_term", (6, None))
def test_a_course_whose_term_has_no_board_goes_where_most_of_its_students_are(own_term) -> None:
    sc, course = _timetable(own_term=own_term)

    auto_place_scenario(sc.id)

    week = _week(sc, course)
    assert _boards(week) == {"S1": {"first"}, "S2": {"first"}}
    assert {label: len(classes) for label, classes in week.items()} == {"S1": 2, "S2": 2}


def test_a_course_without_a_budget_is_placed_nowhere() -> None:
    sc, course = _timetable(own_term=6)
    sc.section_budgets.filter(course_key=course).delete()

    auto_place_scenario(sc.id)

    assert _week(sc, course) == {}
    assert SectionPlacement.objects.filter(board__scenario=sc).exists()  # the others are placed
