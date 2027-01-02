"""The lists of who may teach a course: one for the men and one for the women (ADR-042).

The department that teaches a course names its teachers once, whichever department's students sit
in the sections. For a course of another college each department has a list of its own.
"""

from __future__ import annotations

from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError

from core.models import (
    CourseInstructor,
    CourseTeacher,
    ElectiveCourse,
    Instructor,
    ProgrammeRequirement,
)
from core.services.course_identity import one_course, planner_course_key
from core.services.course_teachers import (
    ListKey,
    TeacherList,
    TeacherLists,
    Teachers,
    hand_over,
    list_version,
    save_teacher_lists,
    sides_of,
)

pytestmark = pytest.mark.django_db

FIRST, SECOND = "CS112::PROGRAMMING_I", "CS112::PROGRAMMING_II"
ALGEBRA = "MATH243::LINEAR_ALGEBRA_I"


def teacher(name: str, **details) -> int:
    return Instructor.objects.create(full_name=name, normalised_name=name.lower(), **details).pk


@pytest.fixture
def people() -> tuple[int, int, int]:
    return teacher("Dr A"), teacher("Dr B"), teacher("Dr C")


def plan(code: str, name: str, *programs: str, hours: int | None = 3) -> None:
    for program in programs:
        ProgrammeRequirement.objects.create(
            program=program,
            course_code=code,
            course_name=name,
            programme_term=1,
            credit_hours=hours,
        )


def named(
    course: str, *teachers: int | tuple[int, int], students_of: str = "", side: str = "M"
) -> None:
    """A list on file: each teacher, or with the most sections they may have."""
    for place, one in enumerate(teachers):
        pk, most = one if isinstance(one, tuple) else (one, None)
        CourseTeacher.objects.create(
            course_key=course,
            side=side,
            students_of=students_of,
            instructor_id=pk,
            place=place,
            max_sections=most,
        )


def in_timetable(course_key: str, *programmes: str, side: str = "M") -> Teachers:
    code = course_key.partition("::")[0]
    return TeacherLists(side).in_timetable(programmes)(course_key, code)


# ── who may teach a section ──────────────────────────────────────


def test_the_teachers_of_a_course_are_for_the_students_of_every_department(people):
    """CS names them once. A timetable of one department, or of several, has the same ones."""
    a, b, _c = people
    plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "CS2", "IS2", "AI2")
    named("CS111::FUNDAMENTALS_PROGRAMMING", (a, 2), b)
    for programmes in (["CS2"], ["IS2"], ["COE"], ["AI2", "CS2", "IS2"]):
        its = in_timetable("CS111::FUNDAMENTALS_OF_PROGRAMMING", *programmes)
        assert its == ((a, 2), (b, None)), programmes


def test_the_women_have_a_list_of_their_own(people):
    a, b, _c = people
    plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "CS2")
    named("CS111::FUNDAMENTALS_PROGRAMMING", a)
    named("CS111::FUNDAMENTALS_PROGRAMMING", b, side="F")
    key = "CS111::FUNDAMENTALS_OF_PROGRAMMING"
    assert in_timetable(key, "CS2") == ((a, None),)
    assert in_timetable(key, "CS2", side="F") == ((b, None),)


def test_a_course_of_another_college_has_a_list_for_each_department(people):
    """A timetable of two departments has the teachers of both, each once and with the smaller of
    their numbers. A department whose students do not take the course is not asked."""
    a, b, c = people
    plan("MATH243", "LINEAR ALGEBRA I", "AI", "IS")
    named(ALGEBRA, (a, 3), students_of="AIDS")
    named(ALGEBRA, b, (a, 2), students_of="IS")
    named(ALGEBRA, c, students_of="CS")
    assert in_timetable(ALGEBRA, "AI") == ((a, 3),)
    assert in_timetable(ALGEBRA, "IS") == ((b, None), (a, 2))
    assert in_timetable(ALGEBRA, "AI", "IS", "CS") == ((a, 2), (b, None))
    # Nor for a section that has no name.
    assert in_timetable("MATH243", "AI") == ((a, 3),)


def test_two_courses_of_one_code_have_lists_of_their_own(people):
    """CS112 is PROGRAMMING I in the new plans and PROGRAMMING II in the old ones."""
    a, b, _c = people
    plan("CS112", "PROGRAMMING II", "CS", "IS")
    plan("CS112", "PROGRAMMING I", "CS2", "IS2")
    named(FIRST, a)
    named(SECOND, b)
    assert in_timetable(FIRST, "IS", "IS2") == ((a, None),)
    assert in_timetable(SECOND, "IS", "IS2") == ((b, None),)
    # A section that does not say which of them it is.
    assert in_timetable("CS112", "IS") == ((a, None), (b, None))


@pytest.mark.parametrize(
    ("code", "first", "second"),
    [
        ("CS424", "INTRO TO PARALLEL COMPUTING", "INTRODUCTION TO PARALLEL COMPUTING"),
        ("MATH243", "LINEAR ALGEBRA I", "LINEAR ALGEBRA"),
    ],
)
def test_a_course_in_two_spellings_has_one_list(people, code, first, second):
    a, *_ = people
    plan(code, first, "CYP")
    plan(code, second, "CYP2")
    lists = TeacherLists("M")
    spellings = [planner_course_key(code, name) for name in (first, second)]
    (key,) = {lists.key_of(one, "CYP") for one in spellings}
    named(key.course, a, students_of=key.students_of)
    assert {in_timetable(one, "CYP", "CYP2") for one in spellings} == {((a, None),)}


@pytest.mark.parametrize(
    ("course_key", "course"),
    [
        ("CS424::INTRO_TO_PARALLEL_COMPUTING", "CS424::INTRODUCTION_PARALLEL_COMPUTING"),
        ("IS482::COMPUTING_ETHICS_AND_SOCIETY", "IS482::COMPUTING_ETHICS_SOCIETY"),
        (FIRST, FIRST),
        (SECOND, SECOND),
        ("PHYS103::PHYSICS", "PHYS103::PHYSICS"),
        ("PHYS103::PHYSICS_I", "PHYS103::PHYSICS_I"),
        ("MATH243::LINEAR_ALGEBRA", ALGEBRA),
        (" cs112 ", "CS112"),
        ("CS112::", "CS112"),
        ("CS112::THE", "CS112"),
        ("", ""),
        (None, ""),
    ],
)
def test_a_course_is_its_code_and_the_words_of_its_name(course_key, course):
    assert one_course(course_key) == course
    assert one_course(course) == course


# ── a list whose course has changed ──────────────────────────────


def test_a_list_is_found_when_the_plan_calls_its_course_by_another_name(people):
    """A save takes it over under the name of today: nobody is asked to name them again."""
    a, b, _c = people
    plan("AI301", "MACHINE VISION", "AI")
    named("AI301::VISION_MACHINES", a)
    lists = TeacherLists("M")
    key = lists.key_of("AI301::MACHINE_VISION", "AIDS")
    assert lists.teachers(key) == ((a, None),)
    assert lists.unused([key]) == []
    assert in_timetable("AI301::MACHINE_VISION", "AI") == ((a, None),)

    wanted = TeacherList(key, ((b, 1),), list_version(((a, None),)))
    save_teacher_lists("M", [wanted], record=lambda *_: None)
    rows = CourseTeacher.objects.values_list("course_key", "instructor_id", "max_sections")
    assert list(rows) == [("AI301::MACHINE_VISION", b, 1)]


def test_a_list_says_nothing_when_its_code_has_two_courses_by_now(people):
    """Whoever was named for the one could not be told from the other. The list is shown by
    itself (``unused``)."""
    a, *_ = people
    plan("CS112", "PROGRAMMING II", "CS")
    plan("CS112", "PROGRAMMING I", "CS2")
    named("CS112::PROGRAMMING", a)
    lists = TeacherLists("M")
    keys = [ListKey(FIRST), ListKey(SECOND)]
    assert [lists.teachers(key) for key in keys] == [(), ()]
    assert lists.unused(keys) == [ListKey("CS112::PROGRAMMING")]


def test_a_list_of_another_department_never_stands_in_for_one(people):
    a, *_ = people
    plan("MATH243", "LINEAR ALGEBRA I", "AI", "IS")
    named("MATH243::ALGEBRA", a, students_of="IS")
    assert in_timetable(ALGEBRA, "IS") == ((a, None),)
    assert in_timetable(ALGEBRA, "AI") == ()


def test_a_timetable_may_call_an_elective_as_the_registrar_does(people):
    """The plan or the catalogue has one course by that code: it is that one."""
    a, *_ = people
    ElectiveCourse.objects.create(
        programme="AI", course_code="AI463", course_name="INFORMATION RETRIEVAL", credit_hours=3
    )
    named("AI463::INFORMATION_RETRIEVAL", a)
    lists = TeacherLists("M")
    assert lists.key_of("AI463::INFO_RETRIEVAL", "AIDS") == lists.keys()[0]
    assert in_timetable("AI463::INFO_RETRIEVAL", "AI") == ((a, None),)


# ── whose list it is ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("course", "asked_by", "students_of", "in_charge"),
    [
        ("CS111::FUNDAMENTALS_PROGRAMMING", "IS", "", "CS"),
        ("CS111::FUNDAMENTALS_PROGRAMMING", "CS", "", "CS"),
        ("DS331::DATA_MINING", "CS", "", "AIDS"),
        ("CYB386::SECURITY", "CS", "", "CYP"),
        (ALGEBRA, "IS", "IS", "IS"),
        (ALGEBRA, "AIDS", "AIDS", "AIDS"),
        (ALGEBRA, "", "", ""),
    ],
)
def test_the_department_that_teaches_a_course_names_its_teachers(
    course, asked_by, students_of, in_charge
):
    lists = TeacherLists("M")
    key = lists.key_of(course, asked_by)
    assert key == ListKey(course, students_of)
    assert lists.in_charge(key) == in_charge


@pytest.mark.parametrize(
    ("course", "students_of", "there"),
    [
        ("CS111::FUNDAMENTALS_PROGRAMMING", "", True),
        ("CS111::FUNDAMENTALS_PROGRAMMING", "IS", False),
        ("CS111::FUNDAMENTALS_PROGRAMMING", "CS", False),
        (ALGEBRA, "IS", True),
        (ALGEBRA, "", False),
        (ALGEBRA, "NOWHERE", False),
        ("CS999::NO_SUCH_COURSE", "", False),
        ("CS998::LEFT_ALL_PLANS", "", True),
        ("CS998::LEFT_ALL_PLANS", "IS", False),
    ],
)
def test_which_lists_there_can_be(people, course, students_of, there):
    """One that has teachers is there even when no plan has its course any more."""
    plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "CS2")
    plan("MATH243", "LINEAR ALGEBRA I", "IS")
    named("CS998::LEFT_ALL_PLANS", people[0])
    assert TeacherLists("M").can_be(ListKey(course, students_of)) is there


def test_what_a_list_says_of_its_course(people):
    plan("CS111", "Fundamentals of Programming", "CS2", hours=None)
    plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "IS2", hours=4)
    lists = TeacherLists("M")
    known = lists.about(ListKey("CS111::FUNDAMENTALS_PROGRAMMING"))
    assert known == ("Fundamentals of Programming", 4)
    assert lists.about(ListKey("CS998::LEFT_ALL_PLANS")) == ("LEFT ALL PLANS", None)


def test_another_department_reads_names_and_nothing_else(people):
    a, b, c = people
    Instructor.objects.filter(pk=a).update(full_name_ar="د. أ")
    Instructor.objects.filter(pk=b).update(is_active=False)
    named(FIRST, (a, 2), b, c)
    assert TeacherLists("M").names(ListKey(FIRST)) == [
        {"full_name": "Dr A", "full_name_ar": "د. أ"},
        {"full_name": "Dr C", "full_name_ar": ""},
    ]


@pytest.mark.parametrize("side", [None, "", "m", "MF", "X"])
def test_what_is_no_side_is_refused_at_once(side):
    with pytest.raises(ValueError, match="Name the side"):
        TeacherLists(side)


def test_on_which_sides_somebody_is_named(people):
    a, b, c = people
    named(FIRST, a, b)
    named(SECOND, a)
    named(FIRST, a, side="F")
    assert sides_of([a, c]) == {(a, "M"), (a, "F")}


# ── the table ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "wrong",
    [
        {"side": "X"},
        {"side": ""},
        {"max_sections": 0},
        {"max_sections": 100},
        {"place": 0},
        {"person": 0},
    ],
    ids=str,
)
def test_the_table_takes_only_what_means_something(people, wrong):
    """Nobody twice in a list, and no two at one place."""
    a, b, _c = people
    named(FIRST, a)
    good = {"course_key": FIRST, "side": "M", "place": 1, "max_sections": 99}
    good["instructor_id"] = people[wrong.pop("person")] if "person" in wrong else b
    with pytest.raises(IntegrityError), transaction.atomic():
        CourseTeacher.objects.create(**good | wrong)
    assert CourseTeacher.objects.count() == 1


def test_a_teacher_who_is_named_cannot_be_deleted(people):
    named(FIRST, people[0])
    with pytest.raises(ProtectedError):
        Instructor.objects.get(pk=people[0]).delete()


# ── two records that are one teacher ─────────────────────────────


def test_the_lists_of_a_record_go_to_the_other(people):
    """A list that names both keeps the one named first, with that one's number."""
    goes, stays, other = people
    named("CS111", other, (goes, 3))
    named("CS113", (goes, 2), other, (stays, 5))
    named("CS114", (stays, 1), (goes, 4), other)
    named("CS111", stays, side="F")

    done = hand_over(Instructor.objects.get(pk=goes), Instructor.objects.get(pk=stays))

    lists = TeacherLists("M")
    assert {key.code: lists.teachers(key) for key in lists.keys()} == {
        "CS111": ((other, None), (stays, 3)),
        "CS113": ((stays, 2), (other, None)),
        "CS114": ((stays, 1), (other, None)),
    }
    assert TeacherLists("F").teachers(ListKey("CS111")) == ((stays, None),)
    assert len(done["moved"]) == 2
    assert done["removed"] == [[stays, 2, "CS113", "M", ""], [goes, 1, "CS114", "M", ""]]


# ── from a list for each programme to one for each course ────────


def test_the_lists_of_the_programmes_become_one_for_each_course(people):
    """First who was named by the department that teaches the course, then the others, each with
    the smallest number they had. The rows of before stay as they were."""
    a, b, c = people
    plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "CS2", "IS2", "AI2", "DS2")
    plan("CS112", "PROGRAMMING II", "IS")
    plan("CS112", "PROGRAMMING I", "IS2")
    plan("MATH243", "LINEAR ALGEBRA I", "AI", "DS", "IS")
    plan("CS281", "INTRO TO SOFTWARE ENGINEERING", "CS")
    ElectiveCourse.objects.create(
        programme="AI", course_code="AI463", course_name="INFORMATION RETRIEVAL", credit_hours=3
    )
    for program, code, side, who, role, most in (
        ("AI2", "CS111", "M", c, "primary", None),
        ("AI2", "CS111", "M", a, "co", 2),
        ("DS2", "CS111", "M", a, "co", 5),
        ("CS2", "CS111", "M", b, "co", None),
        ("CS2", "CS111", "M", a, "primary", 3),
        ("IS2", "CS111", "M", b, "primary", 4),
        ("IS2", "CS111", "F", c, "primary", None),
        ("IS", "CS112", "M", a, "primary", None),
        ("IS2", "CS112", "M", b, "primary", None),
        ("AI", "MATH243", "M", a, "primary", 1),
        ("DS", "MATH243", "M", b, "primary", None),
        ("IS", "MATH243", "M", c, "primary", None),
        ("AI", "AI463", "M", a, "primary", None),
        ("AI", "AI499", "M", a, "primary", None),
        ("IS", "CYB386", "M", a, "primary", None),
        # In no plan of IS, and CS has one course by that code.
        ("IS", "CS281", "M", a, "primary", None),
        ("CS", "CS281", "M", b, "primary", None),
        # In no plan of COE, and the others have two.
        ("COE", "CS112", "M", c, "primary", None),
    ):
        CourseInstructor.objects.create(
            program=program,
            course_code=code,
            section=side,
            instructor_id=who,
            role=role,
            max_sections=most,
        )
    before = list(CourseInstructor.objects.order_by("pk").values())

    change = import_module("core.migrations.0117_one_list_for_each_course")
    change.one_list_for_each_course(apps, SimpleNamespace(connection=connection))

    men, women = TeacherLists("M"), TeacherLists("F")
    assert {key: men.teachers(key) for key in men.keys()} == {
        ("CS111::FUNDAMENTALS_PROGRAMMING", ""): ((a, 2), (b, 4), (c, None)),
        (FIRST, ""): ((b, None),),
        (SECOND, ""): ((a, None),),
        (ALGEBRA, "AIDS"): ((a, 1), (b, None)),
        (ALGEBRA, "IS"): ((c, None),),
        ("AI463::INFORMATION_RETRIEVAL", ""): ((a, None),),
        ("AI499", ""): ((a, None),),
        ("CYB386", ""): ((a, None),),
        ("CS281::INTRODUCTION_SOFTWARE_ENGINEERING", ""): ((b, None), (a, None)),
        ("CS112", ""): ((c, None),),
    }
    assert {key: women.teachers(key) for key in women.keys()} == {
        ("CS111::FUNDAMENTALS_PROGRAMMING", ""): ((c, None),)
    }
    assert list(CourseInstructor.objects.order_by("pk").values()) == before
