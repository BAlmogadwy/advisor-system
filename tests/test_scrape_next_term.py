"""Reading the students' pages while the next term is planned and the running one is not over."""

from __future__ import annotations

import pytest

from core.management.commands import scrape_students
from core.models import Student, StudentCourse, StudentTermSection
from core.services.academic_settings import save_defaults
from core.services.real_sections import Term
from tests.test_scrape_student_response_validation import (
    _STUDENT_ID,
    _confirmed_empty_timetable_html,
    _snapshot_state,
    _valid_study_html,
    _valid_timetable_html,
)

pytestmark = pytest.mark.django_db

NOW, NEXT = Term("1448", "1"), Term("1448", "2")
ORDINAL = {
    "1": "\u0627\u0644\u0623\u0648\u0644",
    "2": "\u0627\u0644\u062b\u0627\u0646\u064a",
}


def _plan(*unfinished: int) -> str:
    """The student's study plan: these courses have no result yet, every other one is passed."""
    page = _valid_study_html()
    for number in (101, 102):
        open_, done = (
            f"<td>{letter}</td><td>{mark}</td><td>3</td><td>{number}</td>"
            for letter, mark in (("", ""), ("A", "90"))
        )
        page = page.replace(open_, done)
        if number in unfinished:
            page = page.replace(done, open_)
    return page


def _week(term: str, number: int) -> str:
    """The timetable the portal shows for a term: one course, section M7."""
    page = _valid_timetable_html()
    first, other = (f": {ORDINAL[one]}</div>" for one in ("1", term))
    assert first in page and "<td>101</td>" in page
    return page.replace(first, other).replace("<td>101</td>", f"<td>{number}</td>")


def _read(plan: str, week: str, of: Term) -> dict:
    return scrape_students._process_student(
        str(_STUDENT_ID), plan, week, program="AI", section="M", of=of
    )


def _facts() -> dict[str, object]:
    links = StudentTermSection.objects.filter(student_id=_STUDENT_ID).select_related("term_section")
    return {
        "registered": sorted(
            (
                f"{link.academic_year}/{link.term}",
                f"{link.term_section.academic_year}/{link.term_section.term}",
                link.term_section.course_key,
            )
            for link in links
        ),
        "courses": {
            code: status
            for code, status in StudentCourse.objects.filter(
                student_id=_STUDENT_ID, course__course_code__in=("VX101", "VX102")
            ).values_list("course__course_code", "status")
        },
        "hours": Student.objects.get(student_id=_STUDENT_ID).current_registered_credits,
    }


@pytest.fixture
def start() -> dict[str, object]:
    """VX101 is studied in 1448/1, and 1448/2 is being planned."""
    save_defaults(1448, 1, 1448, 1)
    _read(_plan(101, 102), _week("1", 101), NOW)
    # More than the one course of the pages here, to see that it stays.
    Student.objects.filter(student_id=_STUDENT_ID).update(current_registered_credits=15)
    save_defaults(1448, 2, 1448, 1)
    facts = _facts()
    assert facts == {
        "registered": [("1448/1", "1448/1", "VX101")],
        "courses": {"VX101": "studying", "VX102": "not_taken"},
        "hours": 15,
    }
    return facts


def test_the_page_of_the_next_term_adds_its_registration_and_nothing_else(start) -> None:
    result = _read(_plan(101, 102), _week("2", 102), NEXT)

    assert (result["academic_year"], result["term"]) == NEXT
    assert _facts() == {
        **start,
        "registered": [("1448/1", "1448/1", "VX101"), ("1448/2", "1448/2", "VX102")],
    }


def test_a_result_on_the_page_of_the_next_term_counts_at_once(start) -> None:
    """The marks come while the running term is still the running one."""
    _read(_plan(102), _week("2", 102), NEXT)

    assert _facts()["courses"] == {"VX101": "passed", "VX102": "not_taken"}


@pytest.mark.parametrize(("of", "shown"), [(NEXT, "1"), (NOW, "2")])
def test_a_page_of_the_other_term_is_refused_and_writes_nothing(start, of, shown) -> None:
    before = _snapshot_state()

    with pytest.raises(
        scrape_students.StudentRefusedError, match=f"of 1448/{shown}, and this run reads {of}"
    ):
        _read(_plan(102), _week(shown, 102), of)

    assert _snapshot_state() == before


def test_an_empty_page_beside_the_next_term_empties_nothing(start) -> None:
    """It names no term, and may be that of the next one, where nothing is registered yet."""
    result = _read(_plan(101, 102), _confirmed_empty_timetable_html(), NOW)

    assert result["schedule_state"] == scrape_students.EMPTY_NOT_USED
    assert _facts() == start
    # With one term open it can only be that one's.
    save_defaults(1448, 1, 1448, 1)
    _read(_plan(101, 102), _confirmed_empty_timetable_html(), NOW)
    assert (_facts()["registered"], _facts()["hours"]) == ([], 0)


def test_an_empty_page_of_the_next_term_clears_that_term_alone(start) -> None:
    _read(_plan(101, 102), _week("2", 102), NEXT)
    result = _read(_plan(101, 102), _confirmed_empty_timetable_html(), NEXT)

    assert result["deleted_student_section_links"] == 1
    assert _facts() == start


def test_once_it_runs_its_page_says_what_is_studied(start) -> None:
    _read(_plan(101, 102), _week("2", 102), NEXT)
    save_defaults(1448, 2, 1448, 2)
    _read(_plan(102), _week("2", 102), NEXT)

    assert _facts() == {
        # What was registered for the term before stays, as history.
        "registered": [("1448/1", "1448/1", "VX101"), ("1448/2", "1448/2", "VX102")],
        "courses": {"VX101": "passed", "VX102": "studying"},
        "hours": 3,
    }
