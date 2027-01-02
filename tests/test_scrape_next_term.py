"""Reading the students' pages while the next term is planned and the running one is not over."""

from __future__ import annotations

import pytest

from core.management.commands import scrape_students
from core.models import (
    ElectiveCourse,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
)
from core.services.academic_settings import save_defaults
from core.services.real_sections import Term
from core.services.recommender import recommend_next_courses
from core.services.student_graduation import _programme_plan_rows, record_by_then
from tests.electives_support import map_elective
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


def _result(page: str, number: int, letter: str, mark: str) -> str:
    """The plan with another result for a course."""
    code = f"<td>3</td><td>{number}</td><td>VX</td>"
    before, after = page.split(code)
    row = before.rindex("<tr>")
    return f"{before[:row]}<tr><td>{letter}</td><td>{mark}</td>{code}{after}"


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
    # The sections of the next term come before anybody plans with them.
    save_defaults(1448, 1, 1448, 1)
    section = TermSection.objects.create(
        academic_year="1448", term="2", course_key="VX102", course_code="VX", section="M1"
    )
    result = _read(_plan(101, 102), _confirmed_empty_timetable_html(), NOW)
    assert result["schedule_state"] == scrape_students.EMPTY_NOT_USED
    assert _facts() == start
    # With one term open it can only be that one's. What is on file of the term before is history.
    section.delete()
    TermSection.objects.create(
        academic_year="1447", term="2", course_key="VX102", course_code="VX", section="M1"
    )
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


# ---------------------------------------------------------------------------
# The results of the running term come while the next one is planned
# ---------------------------------------------------------------------------


def _stored(number: int = 101) -> tuple[str, str, float | None]:
    row = StudentCourse.objects.get(student_id=_STUDENT_ID, course__course_code=f"VX{number}")
    return row.status, row.grade, row.mark


def test_a_course_failed_now_is_not_done_by_the_next_term(start) -> None:
    page = _result(_plan(101, 102), 101, "F", "45")
    _read(page, _week("2", 102), NEXT)

    assert _stored() == ("failed", "F", 45.0)
    # It was the only one being studied. What was registered for this term stays on file.
    assert (_facts()["hours"], _facts()["registered"][0]) == (0, start["registered"][0])
    # The result is there the next time too. Registered in again, the course loses its letter.
    _read(page, _week("2", 101), NEXT)
    assert _stored() == ("failed", "F", 45.0)
    _read(_result(_plan(101, 102), 101, "", "45"), _week("2", 101), NEXT)
    assert _stored() == ("failed", "", 45.0)


def test_a_course_failed_and_registered_in_again_between_two_readings(start) -> None:
    """Its letter has gone again, and the mark was not there before."""
    _read(_result(_plan(101, 102), 101, "", "45"), _week("2", 101), NEXT)

    assert _stored() == ("failed", "", 45.0)


@pytest.mark.parametrize(
    ("of", "week", "hours"),
    # The portal may keep a course in the week of the running term after its result has come.
    [(NEXT, ("2", 102), 15), (NOW, ("1", 101), 3)],
)
@pytest.mark.parametrize(
    ("letter", "mark", "status"),
    [("", "40", "studying"), ("F", "40", "failed"), ("F", "45", "failed"), ("C", "70", "passed")],
)
def test_the_mark_of_the_time_before_is_no_result_of_now(
    start, letter, mark, status, of, week, hours
) -> None:
    """A course being taken again shows its old mark, without a letter."""
    StudentCourse.objects.filter(student_id=_STUDENT_ID, course__course_code="VX101").update(
        mark=40
    )
    for _reading in ("the first", "one more"):
        _read(_result(_plan(101, 102), 101, letter, mark), _week(*week), of)

        assert _stored() == (status, letter, float(mark))
        assert _facts()["hours"] == (hours if status == "studying" else 0)
        # It stays registered: who sat in it is asked for the exams.
        assert _facts()["registered"][0] == start["registered"][0]


@pytest.mark.parametrize(
    ("of", "week", "hours"), [(NEXT, ("2", 102), 15), (NOW, ("1", 101), 3)], ids=["next", "running"]
)
@pytest.mark.parametrize(
    ("letter", "stored"),
    [("C+", ("passed", "C+", None)), ("IC", ("studying", "IC", 40.0))],
    ids=["passed", "incomplete"],
)
def test_the_new_letter_counts_while_the_old_mark_still_stands_beside_it(
    start, letter, stored, of, week, hours
) -> None:
    StudentCourse.objects.filter(student_id=_STUDENT_ID, course__course_code="VX101").update(
        mark=40
    )
    page = _result(_plan(101, 102), 101, letter, "40")
    for _reading in ("the first", "one more"):
        _read(page, _week(*week), of)

        assert _stored() == stored
        assert _facts()["hours"] == (0 if stored[0] == "passed" else hours)
    # Its own mark comes later.
    _read(_result(_plan(101, 102), 101, "C+", "78"), _week(*week), of)
    assert (_stored(), _facts()["hours"]) == (("passed", "C+", 78.0), 0)


@pytest.mark.parametrize(("of", "week"), [(NEXT, ("2", 102)), (NOW, ("1", 101))])
def test_a_result_that_was_read_before_the_next_term_came_ends_its_course_too(
    start, of, week
) -> None:
    """With one term open the week alone says what is studied, and the letter is written down."""
    page = _result(_plan(101, 102), 101, "F", "45")
    save_defaults(1448, 1, 1448, 1)
    _read(page, _week("1", 101), NOW)
    assert _stored() == ("studying", "F", 45.0)

    save_defaults(1448, 2, 1448, 1)
    _read(page, _week(*week), of)
    assert _stored() == ("failed", "F", 45.0)


@pytest.mark.parametrize("known", [True, False], ids=["registered-since", "new-on-file"])
def test_a_course_of_the_week_that_was_not_on_file_is_studied(start, known: bool) -> None:
    """Failed long ago and taken again. The last reading saw no registration, or no such course."""
    before = StudentCourse.objects.filter(student_id=_STUDENT_ID, course__course_code="VX102")
    if known:
        before.update(status="failed", grade="F", mark=40)
    else:
        before.delete()
    page = _result(_plan(101, 102), 102, "", "40")
    for _reading in ("the first", "one more"):
        _read(page, _week("1", 102), NOW)

        assert (_stored(102), _stored()) == (("studying", "", 40.0), ("not_taken", "", None))
        assert _facts()["hours"] == 3


def test_on_the_first_day_the_week_alone_says_what_is_studied(start) -> None:
    """Failed in the term before, and registered in again for the one that runs now."""
    page = _result(_plan(101, 102), 101, "F", "45")
    _read(page, _week("2", 101), NEXT)
    assert _stored() == ("failed", "F", 45.0)
    save_defaults(1448, 2, 1448, 2)
    _read(page, _week("2", 101), NEXT)

    assert (_stored(), _facts()["hours"]) == (("studying", "F", 45.0), 3)


KIND = {102: "University Elective", 103: "University Elective", 104: "Free Elective"}


@pytest.fixture
def electives() -> str:
    """VX101 and GS110 are studied now, and three elective rows of the plan are open.

    GS110 is counted for the first University Elective row, VX102. The page of the plan is
    returned as it is before the results.
    """
    save_defaults(1448, 1, 1448, 1)
    ProgrammeRequirement.objects.bulk_create(
        ProgrammeRequirement(
            program="AI",
            course_code=f"VX{number}",
            type=KIND.get(number, "Mandatory"),
            programme_term=(number - 91) // 10,
            credit_hours=3,
        )
        for number in range(101, 131)
    )
    page = _plan(101)
    for number in KIND:
        page = _result(page, number, "", "")
    _read(page, _week_of_both(), NOW)
    Student.objects.filter(student_id=_STUDENT_ID).update(current_registered_credits=15)
    save_defaults(1448, 2, 1448, 1)
    assert _studied() == {"VX101", "GS110"}
    assert _done_by_then() == ({"VX101", "VX102"}, 6)
    return page


def _week_of_both() -> str:
    """The week of the running term with VX101 and GS110, three hours each."""
    week = _week("1", 101)
    row = week[week.rindex("<tr>") : week.rindex("</table>")]
    other = row.replace("<td>VX</td><td>101</td>", "<td>GS</td><td>110</td>").replace("09:", "13:")
    week = week.replace(row, row + other.replace("10:15", "14:15"))
    return week.replace("<td>3</td></tr>", "<td>6</td></tr>", 1)


def _studied() -> set[str]:
    return set(
        StudentCourse.objects.filter(student_id=_STUDENT_ID, status="studying").values_list(
            "course__course_code", flat=True
        )
    )


def _done_by_then() -> tuple[set[str], int]:
    """The plan rows done by the next term beside the ones passed long ago, and their hours."""
    passed = set(
        StudentCourse.objects.filter(student_id=_STUDENT_ID, status="passed").values_list(
            "course__course_code", flat=True
        )
    )
    record = record_by_then(
        _STUDENT_ID,
        *NEXT,
        program="AI",
        plan_rows=_programme_plan_rows("AI", None),
        passed=passed,
        earned=3 * len(passed),
    )
    before = {f"VX{number}" for number in range(105, 131)}
    assert before <= record.passed
    return record.passed - before, record.earned - 3 * len(before)


@pytest.mark.parametrize("row", [102, 103])
def test_an_elective_ends_with_the_result_of_its_row(electives, row) -> None:
    """The result comes under the plan's own code, on whichever row of the kind."""
    _read(_result(electives, row, "B", "82"), _week("2", 101), NEXT)

    assert (_studied(), _facts()["hours"]) == ({"VX101"}, 12)
    # One elective was taken and one is done: the other row is still open.
    assert _done_by_then() == ({"VX101", f"VX{row}"}, 6)


def test_an_elective_that_ended_stays_ended_while_the_portal_shows_it(electives) -> None:
    """The result is not under its own code, and at the second reading it is no news."""
    for _reading in ("the first", "one more"):
        _read(_result(electives, 102, "B", "82"), _week_of_both(), NOW)

        assert (_studied(), _facts()["hours"]) == ({"VX101"}, 3)
        assert _done_by_then() == ({"VX101", "VX102"}, 6)
    assert [course for *_term, course in _facts()["registered"]] == ["GS110", "VX101"]


@pytest.mark.parametrize(("letter", "mark"), [("F", "30"), ("DN", "")])
def test_a_failed_elective_leaves_its_row_open(electives, letter, mark) -> None:
    def asked_for() -> list[str]:
        # By the number of the student on these pages, they came to the university in 1499.
        return recommend_next_courses(_STUDENT_ID, 1500, 1, strict_passed_only=False)

    assert asked_for() == ["VX103", "VX104"], "GS110 is being taken for VX102"
    _read(_result(electives, 102, letter, mark), _week("2", 101), NEXT)

    result = ("failed", letter, float(mark) if mark else None)
    assert (_studied(), _stored(102)) == ({"VX101"}, result)
    assert _done_by_then() == ({"VX101"}, 3)
    assert asked_for() == ["VX102", "VX103", "VX104"]


@pytest.mark.parametrize(
    ("row", "letter", "mark"),
    # A transfer is no result of a class, and a result of another kind of elective is not its own.
    [(102, "TRS", ""), (104, "B", "82")],
)
def test_another_result_does_not_end_an_elective(electives, row, letter, mark) -> None:
    _read(_result(electives, row, letter, mark), _week("2", 101), NEXT)

    assert (_studied(), _facts()["hours"]) == ({"VX101", "GS110"}, 15)


def test_an_incomplete_elective_goes_on(electives) -> None:
    """Incomplete stands on the plan's own row, with the mark so far. The course is not over."""
    for _reading in ("the first", "one more"):
        _read(_result(electives, 102, "IC", "57"), _week("2", 101), NEXT)

        assert (_studied(), _facts()["hours"]) == ({"VX101", "GS110"}, 15)
        assert _stored(102) == ("not_taken", "IC", 57.0)
        assert _done_by_then() == ({"VX101", "VX102"}, 6)


def test_an_elective_passed_at_last_ends_beside_the_old_mark(electives) -> None:
    StudentCourse.objects.filter(student_id=_STUDENT_ID, course__course_code="VX102").update(
        mark=45
    )
    _read(_result(electives, 102, "B", "45"), _week("2", 101), NEXT)

    assert (_studied(), _stored(102)) == ({"VX101"}, ("passed", "B", None))
    assert (_facts()["hours"], _done_by_then()) == (12, ({"VX101", "VX102"}, 6))


def test_a_correction_of_an_old_result_does_not_end_an_elective(electives) -> None:
    StudentCourse.objects.filter(student_id=_STUDENT_ID, course__course_code="VX103").update(
        status="passed", grade="B", mark=82
    )
    _read(_result(electives, 103, "A", "90"), _week("2", 101), NEXT)

    assert (_studied(), _stored(103)) == ({"VX101", "GS110"}, ("passed", "A", 90.0))


def test_an_elective_the_department_named_ends_with_its_row(electives) -> None:
    """The row itself is marked as studied beside the course, and its hours count once."""
    ProgrammeRequirement.objects.filter(course_code="VX104").update(type="Program Elective")
    map_elective(
        academic_year="1448",
        term=1,
        programme="AI",
        placeholder_code="VX104",
        elective=ElectiveCourse.objects.create(
            programme="AI", course_code="GS110", course_name="Named", credit_hours=3
        ),
    )
    # As the resolver marks it after a reading of the running term.
    StudentCourse.objects.filter(student_id=_STUDENT_ID, course__course_code="VX104").update(
        status="studying"
    )

    _read(_result(electives, 104, "B", "82"), _week("2", 101), NEXT)

    assert (_studied(), _facts()["hours"]) == ({"VX101"}, 12)
    assert _done_by_then() == ({"VX101", "VX104"}, 6)
