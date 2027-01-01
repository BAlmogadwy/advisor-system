"""The student's page "When do I graduate?": one answer, and a second one only where it is sooner.

The student joined in 1446, so 1448/1 is term 5 of the plan. ``CHAIN`` hangs on B5, a course of
this term: not taken now, it is offered again in a year, and C6 and D7 wait for it.
"""

from __future__ import annotations

import re

import pytest
from bs4 import BeautifulSoup

from core.models import (
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services import graduation_page
from core.services.academic_settings import save_defaults
from tests.electives_support import map_elective
from tests.student_planner_support import student_client

pytestmark = pytest.mark.django_db

SID, PROG = 4_690_501, "GRP"
MANDATORY, PROGRAM, UNIVERSITY, FREE = (
    "Mandatory",
    "Program Elective",
    "University Elective",
    "Free Elective",
)
CHAIN = {"A5": (5, 3, ""), "B5": (5, 3, ""), "C6": (6, 3, "B5"), "D7": (7, 3, "C6")}


def _student() -> None:
    save_defaults(1448, 1, 1448, 1)
    Student.objects.create(
        student_id=SID, name="One", program=PROG, section="M", total_earned_credits=0
    )


@pytest.fixture(autouse=True)
def student() -> None:
    _student()


def _plan(rows: dict[str, tuple[int, int, str]], kind: str = MANDATORY) -> None:
    for code, (term, hours, needs) in rows.items():
        Course.objects.create(course_code=code, description=f"Course {code}", credit_hours=hours)
        ProgrammeRequirement.objects.create(
            program=PROG, course_code=code, course_name=f"Course {code}", type=kind,
            programme_term=term, credit_hours=hours,
        )  # fmt: skip
        if needs:
            Prerequisite.objects.create(
                program=PROG, course_code=code, prerequisite_course_code=needs
            )


def _record(status: str, *codes: str, hours: int = 3) -> None:
    for code in codes:
        course, _ = Course.objects.get_or_create(
            course_code=code, defaults={"description": f"Course {code}", "credit_hours": hours}
        )
        StudentCourse.objects.create(student_id=SID, course=course, status=status)


def _offer(
    *codes: str, term: str = "1", label: str = "M1", program: str = PROG, **changes: object
) -> list[TermSection]:
    """A section of each course that is open to the student."""
    sections = []
    for code in codes:
        named = {"course_name": f"Course {code}", **changes}
        section = TermSection.objects.create(
            academic_year="1448", term=term, course_code=code, course_number="", course_key=code,
            section=label, **named,
        )  # fmt: skip
        TermSectionProgram.objects.create(term_section=section, program=program)
        TermSectionMeeting.objects.create(
            term_section=section, day="SUN", start_time="08:00", end_time="09:15"
        )
        sections.append(section)
    return sections


def _register(*sections: TermSection) -> None:
    for section in sections:
        StudentTermSection.objects.create(
            student_id=SID, academic_year=section.academic_year, term=section.term,
            term_section=section, source="scraper_timetable",
        )  # fmt: skip


def _map(
    slot: str, *codes: str, needs: str = "", year: str = "1448", term: int = 1, sides: str = "MF"
) -> None:
    for code in codes:
        map_elective(
            sides=sides, academic_year=year, term=term, programme=PROG, placeholder_code=slot,
            elective=ElectiveCourse.objects.get_or_create(
                programme=PROG, course_code=code,
                defaults={
                    "course_name": f"Elective {code}", "credit_hours": 3,
                    "prerequisites_csv": needs,
                },
            )[0],
        )  # fmt: skip


def _text(html: object) -> str:
    return re.sub(r"<[^>]+>", "", str(html))


def _answers(language: str = "en") -> list[tuple[str, str, str]]:
    """The term of graduation of each plan, how many are left, and how much sooner that is."""
    page = graduation_page.page(SID, language)
    assert page["state"] == graduation_page.PLANS
    return [
        (_text(one["term"]), _text(one["left"]), _text(one["sooner"])) for one in page["answers"]
    ]


def _terms(plan: int = 0) -> dict[str, list[str]]:
    """The terms of one plan with their courses: + is one to add, - one to leave out."""
    page = graduation_page.page(SID, "en")
    sign = {"": "", graduation_page.NEW: "+", graduation_page.LEFT_OUT: "-"}
    return {
        _text(term["name"]): [
            sign[one["mark"]] + "/".join(one["codes"]) for one in term["columns"][plan]["courses"]
        ]
        for term in page["terms"]
        if term["columns"][plan]["there"]
    }


# ── the answer ───────────────────────────────────────────────────


def test_it_says_when_and_shows_every_term_until_then() -> None:
    _plan(CHAIN)
    _record("studying", "A5", "B5")

    page = graduation_page.page(SID, "en")
    assert [str(one["label"]) for one in page["answers"]] == ["With your registered courses"]
    assert _answers() == [("Term 1, 1449", "2 terms left after this one", "")]
    assert _terms() == {
        "Term 1, 1448": ["A5", "B5"],
        "Term 2, 1448": ["C6"],
        "Term 1, 1449": ["D7"],
    }
    assert [term["now"] for term in page["terms"]] == [True, False, False]
    assert [term["columns"][0]["last"] for term in page["terms"]] == [False, False, True]
    assert page["say"] == ""


def test_a_term_without_courses_is_one_of_them() -> None:
    _plan({"A5": (5, 3, ""), "B5": (5, 3, "")})
    _record("studying", "A5")

    assert _answers() == [("Term 1, 1449", "2 terms left after this one", "")]
    assert _terms() == {"Term 1, 1448": ["A5"], "Term 2, 1448": [], "Term 1, 1449": ["B5"]}


def test_the_courses_of_a_term_stand_by_the_plan_and_the_electives_last() -> None:
    _plan({"Z5": (5, 3, ""), "A7": (7, 3, ""), "Z6": (6, 3, "")})
    _plan({"FE1": (6, 2, "")}, FREE)
    _record("studying", "A7", "Z5")
    _record("studying", "AA100", hours=2)  # no course of the plan: it counts for FE1

    assert _terms() == {"Term 1, 1448": ["Z5", "A7", "AA100"], "Term 2, 1448": ["Z6"]}
    assert _answers() == [("Term 2, 1448", "1 term left after this one", "")]
    StudentCourse.objects.filter(course__course_code="AA100").delete()
    assert _terms()["Term 2, 1448"] == ["Z6", "FE1"]


def test_a_plan_can_end_with_this_term() -> None:
    _plan({"A5": (5, 3, "")})
    _record("studying", "A5")

    assert _answers() == [("Term 1, 1448", "At the end of this term", "")]


def test_a_finished_plan_has_no_term_to_wait_for() -> None:
    _plan({"A5": (5, 3, "")})
    _record("passed", "A5")

    page = graduation_page.page(SID, "en")
    assert page["state"] == graduation_page.COMPLETE
    assert "completed every course" in page["lead"]


def test_a_course_that_finds_no_place_is_named_and_no_date_is_given() -> None:
    _plan({"A5": (5, 3, ""), "B7": (7, 3, "GONE101")})
    _record("studying", "A5")

    page = graduation_page.page(SID, "en")
    assert page["state"] == graduation_page.NO_DATE
    assert [(one["codes"], one["name"]) for one in page["courses"]] == [(["B7"], "Course B7")]


def _projects() -> None:
    """P5 is the first graduation project. P6 follows it at once, and asks for X5 beside it."""
    _plan({"P5": (5, 3, ""), "P6": (6, 3, "P5"), "X5": (5, 3, ""), "C6": (6, 3, "")})
    Prerequisite.objects.create(program=PROG, course_code="P6", prerequisite_course_code="X5")
    for code, name in (("P5", "GRADUATION PROJECT I"), ("P6", "GRADUATION PROJECT II")):
        ProgrammeRequirement.objects.filter(course_code=code).update(course_name=name)
    _record("studying", "P5")


def test_a_second_project_that_cannot_follow_the_first_is_the_only_one_named() -> None:
    """The plan stops there: that C6 has no term either is no fault of C6."""
    _projects()

    page = graduation_page.page(SID, "en")
    assert page["state"] == graduation_page.NO_DATE
    assert [one["codes"] for one in page["courses"]] == [["P6"]]


def test_where_the_registered_courses_lead_to_no_end_the_recommended_ones_may() -> None:
    _projects()
    _offer("X5")

    page = graduation_page.page(SID, "en")
    assert [str(one["label"]) for one in page["answers"]] == ["With the recommended courses"]
    assert _answers() == [("Term 2, 1448", "1 term left after this one", "")]
    assert _terms() == {"Term 1, 1448": ["P5", "+X5"], "Term 2, 1448": ["C6", "P6"]}
    assert page["say"] == (
        "Your graduation term cannot be worked out with your registered courses alone."
    )


def test_without_a_study_plan_it_says_that_nothing_can_be_said() -> None:
    assert graduation_page.page(SID, "en")["state"] == graduation_page.FAILED


def test_registered_in_nothing_the_recommended_courses_are_the_plan() -> None:
    _plan(CHAIN)

    page = graduation_page.page(SID, "en")
    assert [str(one["label"]) for one in page["answers"]] == ["With the recommended courses"]
    assert _text(page["say"]) == "You are not registered in any course of Term 1, 1448."
    # What is recommended is all there is: nothing in it is marked as new.
    assert _terms()["Term 1, 1448"] == ["A5", "B5"]


# ── the second plan ──────────────────────────────────────────────


def test_the_recommended_courses_stand_beside_it_where_they_end_sooner() -> None:
    _plan(CHAIN)
    _record("studying", "A5")
    _offer("B5")

    assert _answers() == [
        ("Term 1, 1450", "4 terms left after this one", ""),
        ("Term 1, 1449", "2 terms left after this one", "2 terms sooner"),
    ]
    assert _terms(0)["Term 1, 1448"] == ["A5"]
    assert _terms(1) == {
        "Term 1, 1448": ["A5", "+B5"],
        "Term 2, 1448": ["C6"],
        "Term 1, 1449": ["D7"],
    }


def test_one_that_ends_in_the_same_term_is_not_shown() -> None:
    """E5 is recommended too, and is taken in the same term as D7 without any harm."""
    _plan({**CHAIN, "E5": (5, 3, "")})
    _record("studying", "A5", "B5")
    _offer("E5")

    assert _terms()["Term 1, 1449"] == ["E5", "D7"]
    assert len(_answers()) == 1


@pytest.mark.parametrize(
    "section",
    [
        None,
        {"closed": True},
        {"label": "F1"},
        {"program": "OTHER"},
        {"term": "2"},
    ],
    ids=["no section", "closed", "the other side", "another programme", "another term"],
)
def test_a_course_the_student_cannot_register_in_is_not_promised(section: dict | None) -> None:
    _plan(CHAIN)
    _record("studying", "A5")
    if section is not None:
        _offer("B5", **section)

    assert len(_answers()) == 1


def test_nothing_is_left_out_while_the_hours_of_a_term_allow_it() -> None:
    """B5 makes the 16 hours 19. E5 is recommended after it, and is no reason to drop H8."""
    _plan({**CHAIN, "E5": (5, 3, ""), "H8": (8, 13, "")})
    _record("studying", "A5", "H8")
    _offer("B5", "E5")

    assert _terms(1)["Term 1, 1448"] == ["A5", "H8", "+B5"]


def test_past_them_what_is_not_recommended_makes_room() -> None:
    """19 hours are full. B5 takes the place of H8: I7 is due before it, and J8 still fits."""
    _plan({**CHAIN, "H8": (8, 7, ""), "I7": (7, 7, ""), "J8": (8, 2, "")})
    _record("studying", "A5", "H8", "I7", "J8")
    _offer("B5")

    assert _terms(0)["Term 1, 1448"] == ["A5", "I7", "H8", "J8"]
    assert _terms(1)["Term 1, 1448"] == ["A5", "I7", "-H8", "J8", "+B5"]
    assert _terms(1)["Term 2, 1449"] == ["H8"]
    assert _answers()[1] == ("Term 2, 1449", "3 terms left after this one", "1 term sooner")


def test_what_is_recommended_too_makes_no_room() -> None:
    """GS303 is what GSE2 asks for, and Q7 is taken for PE1: I8 is left out, and neither of them."""
    _plan({**CHAIN, "H8": (8, 6, ""), "I8": (8, 4, "")})
    _plan({"GSE1": (4, 2, ""), "GSE2": (5, 2, "")}, UNIVERSITY)
    _plan({"PE1": (5, 3, "")}, PROGRAM)
    _map("PE1", "Q7")
    _record("studying", "A5", "H8", "I8", "PE1", "Q7")
    _record("studying", "GS303", hours=2)
    _offer("B5", "GS311")

    assert _terms(1)["Term 1, 1448"] == ["A5", "H8", "-I8", "GS303", "Q7", "+B5"]


def test_an_elective_of_another_number_is_nothing_new() -> None:
    """GS303 counts for GSE1, the first open row. That GSE2 is recommended asks for the same."""
    _plan(CHAIN)
    _plan({"GSE1": (4, 2, ""), "GSE2": (5, 2, "")}, UNIVERSITY)
    _record("studying", "A5")
    _record("studying", "GS303", hours=2)
    _offer("B5", "GS311")

    assert _terms(1)["Term 1, 1448"] == ["A5", "GS303", "+B5"]


def test_one_of_another_kind_is() -> None:
    _plan({"A5": (5, 3, "")})
    _plan({"GSE1": (4, 2, "")}, UNIVERSITY)
    _plan({"PE1": (5, 3, "")}, PROGRAM)
    _record("studying", "A5")
    _record("studying", "GS303", hours=2)
    _map("PE1", "Q7")
    _offer("Q7")

    assert _terms(1)["Term 1, 1448"] == ["A5", "GS303", "+Q7"]


def test_an_elective_to_add_is_the_courses_the_student_can_register_in() -> None:
    _plan({"A3": (3, 3, ""), "A5": (5, 3, "")})
    _plan({"PE1": (5, 3, "")}, PROGRAM)
    _record("passed", "A3")
    _record("studying", "A5")
    _map("PE1", "Q7", needs="A3")
    _map("PE1", "Q8")
    _map("PE1", "Q9", needs="A5")  # taken now, not passed
    _map("PE1", "Q6", needs="30(HOURS)")
    _offer("Q6", "Q9")
    assert len(_answers()) == 1

    _offer("Q7")
    assert _answers()[1] == ("Term 1, 1448", "At the end of this term", "2 terms sooner")
    added = graduation_page.page(SID, "en")["terms"][0]["columns"][1]["courses"][-1]
    assert (added["codes"], added["name"]) == (["Q7"], "Elective Q7")

    _offer("Q8")
    added = graduation_page.page(SID, "en")["terms"][0]["columns"][1]["courses"][-1]
    assert (added["codes"], _text(added["name"])) == (["Q7", "Q8"], "Programme elective")


@pytest.mark.parametrize(("side", "course"), [("M", "Q7"), ("F", "Q8")])
def test_an_elective_to_add_is_one_of_the_students_own_side(side: str, course: str) -> None:
    Student.objects.update(section=side)
    _plan({"A5": (5, 3, "")})
    _plan({"PE1": (5, 3, "")}, PROGRAM)
    _record("studying", "A5")
    _map("PE1", "Q7", sides="M")
    _map("PE1", "Q8", sides="F")
    # Both are open to the student: the other one is a course of another plan too.
    _offer("Q7", "Q8", label=f"{side}1")
    assert _terms(1)["Term 1, 1448"] == ["A5", f"+{course}"]


def test_two_electives_need_two_courses() -> None:
    _plan({"A5": (5, 3, "")})
    _plan({"PE1": (5, 3, ""), "PE2": (5, 3, "")}, PROGRAM)
    _record("studying", "A5")
    for slot in ("PE1", "PE2"):
        _map(slot, "Q7", "Q8")
    _offer("Q7")
    assert len(_answers()) == 1

    _offer("Q8")
    assert _terms(1)["Term 1, 1448"] == ["A5", "+Q7/Q8", "+Q7/Q8"]


def test_an_elective_that_asks_for_hours_waits_for_them() -> None:
    _plan({"A5": (5, 3, "")})
    _plan({"PE1": (5, 3, "")}, PROGRAM)
    _record("studying", "A5")
    _map("PE1", "Q6", needs="30(HOURS)")
    _offer("Q6")
    assert len(_answers()) == 1

    Student.objects.filter(student_id=SID).update(total_earned_credits=30)
    assert _terms(1)["Term 1, 1448"] == ["A5", "+Q6"]


@pytest.mark.parametrize(("status", "electives"), [("studying", 2), ("passed", 1)])
def test_no_course_is_taken_twice(status: str, electives: int) -> None:
    """The one that is left asks for another course than GS303."""
    _plan({"A5": (5, 3, "")})
    _plan({f"GSE{number}": (5, 2, "") for number in range(1, electives + 1)}, UNIVERSITY)
    _record("studying", "A5")
    _record(status, "GS303", hours=2)
    _offer("GS303")
    assert len(_answers()) == 1

    _offer("GS311")
    assert _terms(1)["Term 1, 1448"][-1] == f"+GSE{electives}"


def test_a_gs_course_of_the_plan_is_no_university_elective() -> None:
    _plan({**CHAIN, "GS101": (6, 2, "")})
    _plan({"GSE1": (5, 2, "")}, UNIVERSITY)
    _record("studying", "A5")
    _offer("B5", "GS101")
    assert _terms(1)["Term 1, 1448"] == ["A5", "+B5"]

    _offer("GS311")
    assert _terms(1)["Term 1, 1448"] == ["A5", "+B5", "+GSE1"]


@pytest.mark.parametrize(
    ("row", "kind", "offered", "word"),
    [
        ("GSE1", UNIVERSITY, "GS311", "University elective"),
        ("GSE1", UNIVERSITY, "GSE1", "University elective"),
        ("GSE1", UNIVERSITY, "HIS100", None),
        ("FE1", FREE, "FE1", "Free elective"),
        ("FE1", FREE, "GS311", None),
    ],
)
def test_a_university_or_free_elective_needs_a_section_too(
    row: str, kind: str, offered: str, word: str | None
) -> None:
    _plan({"A5": (5, 2, "")})
    _plan({row: (5, 2, "")}, kind)
    _record("studying", "A5")
    _offer(offered)

    assert len(_answers()) == (2 if word else 1)
    if word:
        added = graduation_page.page(SID, "en")["terms"][0]["columns"][1]["courses"][-1]
        assert (added["codes"], _text(added["name"])) == ([row], word)


def test_the_row_a_course_is_taken_for_is_not_shown_beside_it() -> None:
    _plan({"A5": (5, 3, "")})
    _plan({"PE1": (5, 3, "")}, PROGRAM)
    _map("PE1", "Q7")
    _register(*_offer("A5", "Q7"))
    _record("studying", "A5", "PE1", "Q7")

    assert _terms() == {"Term 1, 1448": ["A5", "Q7"]}
    assert _answers() == [("Term 1, 1448", "At the end of this term", "")]


def test_the_second_plan_knows_the_row_too() -> None:
    """Q7 can be either elective, and the registrar has it under PE2: PE1 is the one left."""
    _plan(CHAIN)
    _plan({"PE1": (5, 3, ""), "PE2": (7, 3, "")}, PROGRAM)
    _map("PE1", "Q7")
    _map("PE2", "Q7")
    _record("studying", "A5", "PE2", "Q7")
    _offer("B5")

    assert _terms(1) == {
        "Term 1, 1448": ["A5", "Q7", "+B5"],
        "Term 2, 1448": ["C6"],
        "Term 1, 1449": ["D7", "PE1"],
    }


def test_a_second_elective_is_new_beside_the_one_that_is_taken() -> None:
    _plan({"A5": (5, 3, "")})
    _plan({"PE1": (5, 3, ""), "PE2": (5, 3, "")}, PROGRAM)
    _map("PE1", "Q7")
    _map("PE2", "Q8")
    _record("studying", "A5", "PE1", "Q7")
    _offer("Q8")

    assert _terms(1) == {"Term 1, 1448": ["A5", "Q7", "+Q8"]}


# ── the next term is planned while this one runs ─────────────────


def test_the_page_is_the_same_on_the_day_the_next_term_is_planned() -> None:
    _plan(CHAIN)
    _record("studying", "A5")
    before = graduation_page.page(SID, "en")

    save_defaults(1448, 2, 1448, 1)
    assert graduation_page.page(SID, "en") == before
    # The recommended courses are those of the next term now, and the plan has them already.
    _offer("C6", term="2")
    assert len(_answers()) == 1


@pytest.mark.parametrize(("result", "then"), [("failed", ["B5"]), ("passed", ["D7"])])
def test_a_course_that_has_its_result_is_not_taken_now(result: str, then: list[str]) -> None:
    _plan(CHAIN)
    _register(*_offer("A5", "B5"))
    _record("studying", "A5")
    _record(result, "B5")
    save_defaults(1448, 2, 1448, 1)

    assert _terms()["Term 1, 1448"] == ["A5"]
    assert _terms()["Term 1, 1449"] == then


def test_registered_in_neither_term_the_plan_starts_with_the_next_one() -> None:
    _plan(CHAIN)
    _record("passed", "A5", "B5")
    save_defaults(1448, 2, 1448, 1)

    page = graduation_page.page(SID, "en")
    assert _text(page["say"]) == "You are not registered in any course of Term 2, 1448."
    assert _terms() == {"Term 2, 1448": ["C6"], "Term 1, 1449": ["D7"]}
    assert _answers() == [("Term 1, 1449", "2 terms left after this one", "")]
    assert [term["now"] for term in page["terms"]] == [False, False]


def test_the_registration_of_the_next_term_counts_once_there_is_one() -> None:
    _plan({**CHAIN, "E6": (6, 3, "")})
    _record("studying", "A5", "B5")
    save_defaults(1448, 2, 1448, 1)
    sections = _offer("C6", "E6", term="2")
    _register(sections[1])

    # C6 is not among them, and is offered again in a year.
    assert _terms(0) == {
        "Term 1, 1448": ["A5", "B5"],
        "Term 2, 1448": ["E6"],
        "Term 1, 1449": [],
        "Term 2, 1449": ["C6"],
        "Term 1, 1450": ["D7"],
    }
    assert _terms(1) == {
        "Term 1, 1448": ["A5", "B5"],
        "Term 2, 1448": ["E6", "+C6"],
        "Term 1, 1449": ["D7"],
    }
    assert _answers() == [
        ("Term 1, 1450", "4 terms left after this one", ""),
        ("Term 1, 1449", "2 terms left after this one", "2 terms sooner"),
    ]


def test_a_course_of_this_term_cannot_be_added_to_the_next_one() -> None:
    """It is over by then. What rests on it can be: Q8 asks for Q7."""
    _plan({"A5": (5, 3, ""), "B6": (6, 3, "")})
    _plan({"PE1": (5, 3, ""), "PE2": (6, 3, "")}, PROGRAM)
    _map("PE2", "Q7", term=2)
    _map("PE2", "Q8", needs="Q7", term=2)
    _record("studying", "A5", "Q7")
    save_defaults(1448, 2, 1448, 1)
    _register(_offer("B6", "Q7", term="2")[0])
    assert len(_answers()) == 1

    _offer("Q8", term="2")
    assert _terms(1) == {"Term 1, 1448": ["A5", "Q7"], "Term 2, 1448": ["B6", "+Q8"]}


def test_nor_can_a_university_elective_of_this_term() -> None:
    _plan({"A5": (5, 3, ""), "B6": (6, 3, "")})
    _plan({"GSE1": (5, 2, ""), "GSE2": (6, 2, "")}, UNIVERSITY)
    _record("studying", "A5")
    _record("studying", "GS303", hours=2)
    save_defaults(1448, 2, 1448, 1)
    _register(_offer("B6", "GS303", term="2")[0])
    assert len(_answers()) == 1

    _offer("GS311", term="2")
    assert _terms(1)["Term 2, 1448"] == ["B6", "+GSE2"]


def test_an_elective_is_the_courses_mapped_for_its_own_term() -> None:
    _plan({"B6": (6, 3, ""), "C6": (6, 3, "")})
    _plan({"PE1": (6, 3, "")}, PROGRAM)
    _map("PE1", "Q7", term=1)
    save_defaults(1448, 2, 1448, 1)
    # Registered in nothing. No course is mapped for the next term yet: its own code says so.
    assert _terms() == {"Term 2, 1448": ["B6", "C6", "PE1"]}
    _map("PE1", "Q8", term=2)
    assert _terms() == {"Term 2, 1448": ["B6", "C6", "Q8"]}

    # One to add,
    sections = _offer("B6", "C6", "Q8", "PE1", term="2")
    _register(*sections[:2])
    assert _terms(1)["Term 2, 1448"] == ["B6", "C6", "+Q8"]
    # and one registered under the code of the elective itself.
    _register(sections[3])
    assert _terms() == {"Term 2, 1448": ["B6", "C6", "Q8"]}


def test_a_registered_elective_is_no_choice_for_a_later_one() -> None:
    _plan({"D7": (7, 3, "")})
    _plan({"PE1": (6, 3, ""), "PE2": (8, 3, "")}, PROGRAM)
    _map("PE1", "Q7", term=2)
    _map("PE2", "Q7", "Q8", year="1449", term=2)
    save_defaults(1448, 2, 1448, 1)
    _register(*_offer("Q7", term="2"))

    assert _terms() == {"Term 2, 1448": ["Q7"], "Term 1, 1449": ["D7"], "Term 2, 1449": ["Q8"]}


def test_a_term_in_which_nothing_is_due_is_shown_too() -> None:
    _plan({"B5": (5, 3, "")})
    save_defaults(1448, 2, 1448, 1)

    page = graduation_page.page(SID, "en")
    assert _text(page["say"]) == "You are not registered in any course of Term 2, 1448."
    assert _terms() == {"Term 2, 1448": [], "Term 1, 1449": ["B5"]}


def test_a_summer_term_stands_before_the_recommended_courses() -> None:
    _plan({**CHAIN, "S4": (4, 3, "")})
    _record("studying", "S4")
    save_defaults(1448, 1, 1447, 3)

    page = graduation_page.page(SID, "en")
    assert _text(page["say"]) == "You are not registered in any course of Term 1, 1448."
    assert _answers() == [("Term 1, 1449", "3 terms left after this one", "")]
    assert _terms() == {
        "Term 3, 1447": ["S4"],
        "Term 1, 1448": ["A5", "B5"],
        "Term 2, 1448": ["C6"],
        "Term 1, 1449": ["D7"],
    }
    assert [term["now"] for term in page["terms"]] == [True, False, False, False]


def test_a_plan_can_end_with_a_summer_term() -> None:
    _plan({"S4": (4, 3, "")})
    _record("studying", "S4")
    save_defaults(1448, 1, 1447, 3)

    page = graduation_page.page(SID, "en")
    assert [str(one["label"]) for one in page["answers"]] == ["With your registered courses"]
    assert page["say"] == ""
    assert _answers() == [("Term 3, 1447", "At the end of this term", "")]
    assert _terms() == {"Term 3, 1447": ["S4"]}


def test_a_summer_term_that_is_planned_changes_nothing() -> None:
    """The plan goes by main terms: the one before the summer is where it starts."""
    _plan(CHAIN)
    _record("passed", "A5", "B5")
    _record("studying", "C6")
    save_defaults(1448, 3, 1448, 2)

    assert _terms() == {"Term 2, 1448": ["C6"], "Term 1, 1449": ["D7"]}
    assert _answers() == [("Term 1, 1449", "1 term left after this one", "")]


# ── the page ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("terms", "said"),
    [
        (0, "بنهاية هذا الفصل"),
        (1, "يتبقّى فصل واحد بعد هذا الفصل"),
        (2, "يتبقّى فصلان بعد هذا الفصل"),
        (3, "يتبقّى 3 فصول بعد هذا الفصل"),
        (11, "يتبقّى 11 فصلًا بعد هذا الفصل"),
    ],
)
def test_arabic_counts_the_terms_as_arabic_does(terms: int, said: str) -> None:
    assert _text(graduation_page._left_text(terms, "ar")) == said


def _open(language: str) -> BeautifulSoup:
    client = student_client(SID, SERVER_NAME="localhost", headers={"accept-language": language})
    response = client.get("/student/graduation/")
    assert response.status_code == 200
    page = response.content.decode()
    assert f'<html lang="{language}"' in page and "{#" not in page
    return BeautifulSoup(page, "html.parser")


def _words(tag: object) -> str:
    return " ".join(tag.get_text(" ").split()).replace(" ,", ",").replace(" ،", "،")


@pytest.mark.parametrize(
    ("language", "title", "answers", "added", "note"),
    [
        (
            "en",
            "When do I graduate?",
            [
                "With your registered courses Term 1, 1450 4 terms left after this one",
                "With the recommended courses Term 1, 1449 2 terms left after this one"
                " 2 terms sooner",
            ],
            "+ Add: B5 Course B5",
            "An estimate: it assumes you pass every course and take up to 18 hours in each later"
            " term.",
        ),
        (
            "ar",
            "متى أتخرّج؟",
            [
                "حسب مقرراتك المسجّلة الفصل 1، 1450 يتبقّى 4 فصول بعد هذا الفصل",
                "حسب المقررات المقترحة الفصل 1، 1449 يتبقّى فصلان بعد هذا الفصل أبكر بفصلين",
            ],
            "+ إضافة: B5 مقرر ب",
            "تقدير يفترض اجتياز كل المقررات وتسجيل حتى 18 ساعة في كل فصل لاحق.",
        ),
    ],
)
def test_the_page_in_both_languages(
    language: str, title: str, answers: list[str], added: str, note: str
) -> None:
    _plan(CHAIN)
    _register(*_offer("A5", course_name="مقرر أ"))
    _record("studying", "A5")
    _offer("B5", course_name="مقرر ب")

    page = _open(language)
    assert _words(page.h1) == title
    assert title in _words(page.select_one("nav"))
    assert [_words(one) for one in page.select(".sgr-answer")] == answers
    first = page.select(".sgr-term")[0].select(".sgr-step")
    # The registrar names a section in Arabic: a page in English has the name of the plan.
    assert _words(first[0].li) == ("A5 Course A5" if language == "en" else "A5 مقرر أ")
    assert _words(first[1].select("li")[-1]) == added
    assert [_words(one.find_parent(class_="sgr-term").h3) for one in page.select(".sgr-end")] == (
        ["Term 1, 1449", "Term 1, 1450"] if language == "en" else ["الفصل 1، 1449", "الفصل 1، 1450"]
    )
    assert _words(page.select_one(".sgr-note")) == note


@pytest.mark.parametrize(
    ("language", "sentence"),
    [("en", "cannot be worked out right now"), ("ar", "تعذّر تقدير فصل تخرّجك الآن")],
)
def test_a_fault_in_the_forecast_is_no_fault_of_the_page(
    monkeypatch: pytest.MonkeyPatch, language: str, sentence: str
) -> None:
    def broken(*_args: object) -> None:
        raise ValueError("no forecast")

    monkeypatch.setattr(graduation_page, "paths", broken)
    page = _open(language)
    assert sentence in _words(page.select_one(".sgr"))
    assert not page.select(".sgr-term")
