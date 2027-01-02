"""The courses of a department, and who may teach them, as the page "Instructors" lists them."""

from __future__ import annotations

from typing import Any

import pytest

from core.models import ElectiveCourse, Instructor, ProgrammeRequirement
from core.services.department_courses import courses_of, teachers_of
from tests.electives_support import map_elective
from tests.teachers_support import may_teach

pytestmark = pytest.mark.django_db


def plan(program: str, code: str, term: int = 1, *, name: str = "", hours: int = 3) -> None:
    ProgrammeRequirement.objects.create(
        program=program,
        course_code=code,
        course_name=name or f"{code} name",
        programme_term=term,
        credit_hours=hours,
    )


def elective(programme: str, code: str) -> ElectiveCourse:
    return ElectiveCourse.objects.create(
        programme=programme, course_code=code, course_name=f"{code} name", credit_hours=3
    )


def offer(programme: str, slot: str, course: ElectiveCourse, term: int = 1) -> None:
    map_elective(
        academic_year="1448",
        term=term,
        programme=programme,
        placeholder_code=slot,
        elective=course,
    )


def listed(department: str, term: int = 1) -> dict[str, dict[str, Any]]:
    return {row["course_code"]: row for row in courses_of(department, "1448", term, side="M")}


def with_teachers(department: str, side: str = "M") -> dict[str, dict[str, Any]]:
    return {row["course_code"]: row for row in teachers_of(department, "1448", 1, side=side)}


def teacher(name: str, **details: Any) -> Instructor:
    return Instructor.objects.create(full_name=name, normalised_name=name.lower(), **details)


# ── which courses ────────────────────────────────────────────────


def test_a_course_of_several_plans_is_one_row():
    plan("AI", "DS211", 4)
    plan("DS", "DS211", 3)
    plan("IS", "DS211", 7)
    rows = courses_of("AIDS", "1448", 1, side="M")
    assert [(row["course_code"], row["terms"]) for row in rows] == [
        ("DS211", {"AI": [4], "DS": [3]})
    ]


def test_what_the_department_teaches_for_others_is_there_too():
    """CS258 stands in no plan of CS. IS's courses for others are none of its business."""
    plan("CYP", "CS258")
    plan("CYP", "IS102")
    rows = listed("CS")
    assert list(rows) == ["CS258"]
    assert rows["CS258"]["terms"] == {}


def test_in_the_order_of_the_departments_own_plans():
    """What is in none of them comes last."""
    plan("CYP", "CS104")
    plan("CS", "CS301", 5)
    plan("CS", "CS201", 3)
    plan("CS2", "CS301", 2)
    plan("CS2", "MATH101", 1)
    rows = courses_of("CS", "1448", 1, side="M")
    assert [row["course_code"] for row in rows] == ["MATH101", "CS301", "CS201", "CS104"]


def test_two_courses_of_one_code_are_two_rows_and_two_spellings_are_one():
    plan("CS", "CS112", 2, name="PROGRAMMING II")
    plan("CS2", "CS112", 1, name="PROGRAMMING I")
    plan("CS", "CS424", 8, name="INTRO TO PARALLEL COMPUTING")
    plan("CS2", "CS424", 8, name="INTRODUCTION TO PARALLEL COMPUTING")
    rows = courses_of("CS", "1448", 1, side="M")
    assert [(row["course"], row["course_name"], row["terms"]) for row in rows] == [
        ("CS112::PROGRAMMING_I", "PROGRAMMING I", {"CS2": [1]}),
        ("CS112::PROGRAMMING_II", "PROGRAMMING II", {"CS": [2]}),
        (
            "CS424::INTRODUCTION_PARALLEL_COMPUTING",
            "INTRO TO PARALLEL COMPUTING",
            {"CS": [8], "CS2": [8]},
        ),
    ]


# ── electives ────────────────────────────────────────────────────


def test_an_elective_slot_gives_way_to_the_courses_that_can_fill_it():
    """AI1 has no sections. The courses of the catalogue have them, in the term of the slot."""
    plan("AI", "AI201", 5)
    plan("AI", "AI1", 9)
    elective("AI", "AI461")
    elective("AI", "AI462")
    rows = listed("AIDS")
    assert list(rows) == ["AI201", "AI461", "AI462"]
    assert (rows["AI461"]["is_elective"], rows["AI461"]["terms"]) == (True, {"AI": [9]})
    assert rows["AI461"]["offered_this_term"] is False
    assert rows["AI201"]["offered_this_term"] is True


def test_an_elective_that_only_an_offer_has_is_listed_for_every_term():
    """The electives of IS have no programme in the catalogue. Who may teach one is said for
    every term, and ``offered_this_term`` is about the term that is asked for."""
    plan("IS", "IS1", 8)
    offer("IS", "IS1", elective("", "IS481"), term=1)
    now, later = listed("IS", 1)["IS481"], listed("IS", 2)["IS481"]
    assert (now["is_elective"], now["offered_this_term"]) == (True, True)
    assert (later["is_elective"], later["offered_this_term"]) == (True, False)
    assert "IS1" not in listed("IS", 2)


def test_an_elective_of_the_women_is_listed_for_the_men():
    """Somebody can be named for it before the men are offered it."""
    plan("AI", "GSE1", 9)
    map_elective(
        academic_year="1448",
        term=1,
        programme="AI",
        placeholder_code="GSE1",
        elective=elective("", "GS203"),
        sides="F",
    )
    its = listed("AIDS")["GS203"]
    assert (its["terms"], its["offered_this_term"]) == ({"AI": [9]}, False)


def test_a_second_plan_goes_by_the_electives_of_the_first():
    """The catalogue and the offers of AI2 are under AI."""
    plan("AI2", "AI1", 9)
    elective("AI", "AI461")
    offer("AI", "AI1", elective("AI", "AI463"))
    rows = listed("AIDS")
    assert "AI1" not in rows
    assert rows["AI461"]["terms"] == {"AI2": [9]}
    assert rows["AI463"]["offered_this_term"] is True


@pytest.mark.parametrize(
    ("department", "program", "slot"),
    [("COE", "COE", "COE1"), ("AIDS", "AI", "FE1"), ("AIDS", "AI", "GSE1")],
)
def test_a_slot_that_nothing_fills_is_listed_itself(department, program, slot):
    plan(program, slot, 9)
    row = listed(department)[slot]
    assert (row["is_placeholder"], row["is_elective"]) == (True, False)


def test_a_course_that_the_plan_requires_is_no_elective():
    """AI461 is in the catalogue as well, and the slot comes before it in the plan."""
    plan("AI", "AI1", 3)
    plan("AI", "AI461", 9, hours=4)
    elective("AI", "AI461")
    row = listed("AIDS")["AI461"]
    assert (row["is_elective"], row["terms"], row["credit_hours"]) == (False, {"AI": [9]}, 4)


# ── who may teach them ───────────────────────────────────────────


def test_the_department_edits_its_own_lists_and_reads_the_names_of_the_others():
    """Its own: what it teaches, and for its own students what another college teaches."""
    for program in ("IS", "CS"):
        plan(program, "CS111")
        plan(program, "IS201")
        plan(program, "MATH101")
    cs, its, algebra = teacher("Dr Cs"), teacher("Dr Is"), teacher("Dr Maths")
    left = teacher("Dr Left", is_active=False)
    for one in (cs, left):
        may_teach("CS", "CS111", one, most=2)
    may_teach("IS", "IS201", its, most=3)
    may_teach("CS", "MATH101", algebra)

    rows = with_teachers("IS")

    assert rows["IS201"]["students_of"] == ""
    assert [(one["id"], one["max_sections"]) for one in rows["IS201"]["instructors"]] == [
        (its.pk, 3)
    ]
    # CS named somebody for its own students. IS has not yet.
    assert (rows["MATH101"]["students_of"], rows["MATH101"]["instructors"]) == ("IS", [])
    assert rows["CS111"]["chosen_by"] == {"name": "Computer Science", "name_ar": "علوم الحاسب"}
    assert rows["CS111"]["instructors"] == [{"full_name": "Dr Cs", "full_name_ar": ""}]
    assert "version" not in rows["CS111"]


def test_the_women_have_their_own_teachers():
    plan("IS", "IS201")
    may_teach("IS", "IS201", teacher("Dr Is"))
    assert with_teachers("IS", "F")["IS201"]["instructors"] == []


def test_a_list_that_no_course_uses_is_shown_so_that_it_can_be_emptied():
    """AI1 was a course of its own before the catalogue had electives for it."""
    plan("AI", "AI1", 9)
    may_teach("AI", "AI1", teacher("Dr Before"))
    may_teach("IS", "IS481", teacher("Dr Elsewhere"))
    elective("AI", "AI463")

    rows = with_teachers("AIDS")

    assert list(rows) == ["AI463", "AI1"]
    assert "is_orphan" not in rows["AI463"]
    orphan = rows["AI1"]
    assert (orphan["is_orphan"], orphan["course_name"], orphan["credit_hours"]) == (
        True,
        "AI1 name",
        3,
    )
    assert [one["full_name"] for one in orphan["instructors"]] == ["Dr Before"]


def test_a_list_from_before_the_course_had_its_name_is_that_courses():
    may_teach("AI", "AI301", teacher("Dr Before"))  # No plan has it yet.
    plan("AI", "AI301", name="MACHINE VISION")
    rows = with_teachers("AIDS")
    assert list(rows) == ["AI301"]
    assert [one["full_name"] for one in rows["AI301"]["instructors"]] == ["Dr Before"]
