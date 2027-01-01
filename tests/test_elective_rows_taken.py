"""A course taken this term for an elective row of the plan: nobody asks for that row again.

The owner's case (2027-01-01): CS486 stands for CS2, "Program Elective II". It is in no plan, the
record calls CS2 "not taken" until the result is posted, and the student was asked to take CS2
again, with a seat planned for it. A free or a university elective beside it made that worse.

- The reader of many students says of each what the graduation forecast says of one.
- Both recommenders leave the row out, in the running term and in the next one, strict or not.
  Its hours go to the next course in line, and no seat is planned for it.
- The rule is in the recommenders themselves, so every page that asks them has it.
- After a failed result the row is asked for again. One course is taken for one row only.
- The report on too few hours asks nobody to add such a row.
- A page that needs the answer in several places asks the database once.

The programme RT2, a later version of RT, its courses and its students are invented.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import (
    Course,
    ElectiveCourse,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
)
from core.services import real_sections
from core.services.academic_settings import save_defaults
from core.services.credit_shortfall_analysis import run_shortfall_analysis
from core.services.elective_rows_taken import elective_rows_taken_now, one_reading
from core.services.recommender import (
    eligible_next_term_courses,
    recommend_next_courses,
    recommend_next_courses_for_state,
)
from core.services.recommender_batch import batch_recommend, batch_recommend_multi_program
from core.services.reporting import build_planning_demand, clear_aggregate_cache
from core.services.student_graduation import _programme_plan_rows, taken_now
from core.services.student_helpers import get_student_passed_and_studying
from core.services.student_sections import (
    append_unmapped_studying_courses,
    courses_taken_now,
    get_student_term_baseline,
    sides_on_file,
)
from core.services.timetable_snapshots import Snapshot
from tests.electives_support import map_elective

pytestmark = pytest.mark.django_db

PROGRAM = "RT2"
YEAR, TERM = 1448, 1
#: Joined in 1446: programme term 5 in 1448/1 and 6 in 1448/2.
SID = 460000001

MANDATORY, PROGRAM_ELECTIVE = "Mandatory", "Program Elective"
FREE, UNIVERSITY = "Free Elective", "University Elective"

#: The courses that are in no plan, and their hours. Nobody knows those of XY101.
OUTSIDE = {"RT463": 3, "RT468": 3, "EDCT416": 2, "GS303": 2, "XY101": 0}


@pytest.fixture(autouse=True)
def _the_first_term_runs():
    save_defaults(YEAR, TERM, YEAR, TERM)
    Course.objects.bulk_create(
        Course(course_code=code, description=f"{code} NAME", credit_hours=hours)
        for code, hours in OUTSIDE.items()
    )
    Course.objects.create(course_code="RT470", description="Data Mining", credit_hours=3)
    for code in ("RT463", "RT468", "RT470"):
        ElectiveCourse.objects.create(
            programme="RT", course_code=code, course_name=f"{code} NAME", credit_hours=3
        )
    clear_aggregate_cache()
    yield
    clear_aggregate_cache()


def _plan(kind: str, term: int, hours: int, *codes: str) -> None:
    ProgrammeRequirement.objects.bulk_create(
        ProgrammeRequirement(
            program=PROGRAM,
            course_code=code,
            course_name=f"{code} PLAN NAME",
            programme_term=term,
            credit_hours=hours,
            type=kind,
        )
        for code in codes
    )


def _map(slot: str, code: str, *, term: int = TERM, sides: str = "MF") -> None:
    elective, _ = ElectiveCourse.objects.get_or_create(
        programme="RT",
        course_code=code,
        defaults={"course_name": f"{code} NAME", "credit_hours": 3},
    )
    map_elective(
        sides=sides,
        academic_year=str(YEAR),
        term=term,
        programme="RT",
        placeholder_code=slot,
        elective=elective,
    )


def _student(sid: int = SID, *, side: str = "M", **record: Iterable[str]) -> int:
    Student.objects.create(
        student_id=sid, registration_no=str(sid), program=PROGRAM, section=side, status="ACTIVE"
    )
    for status, codes in record.items():
        for code in codes:
            _result(sid, code, status)
    return sid


def _result(sid: int, code: str, status: str) -> None:
    course, _ = Course.objects.get_or_create(course_code=code, defaults={"credit_hours": 3})
    StudentCourse.objects.update_or_create(
        student_id=sid, course=course, defaults={"status": status}
    )


def _registered(
    sid: int,
    *keys: str,
    label: str = "M1",
    source: str = "scraper_timetable",
    of: tuple[int, int] = (YEAR, TERM),
) -> None:
    year, term = map(str, of)
    for key in keys:
        section, _ = TermSection.objects.get_or_create(
            academic_year=year,
            term=term,
            course_key=key,
            section=label,
            defaults={"course_code": key.partition("::")[0], "course_name": f"{key} NAME"},
        )
        StudentTermSection.objects.create(
            student_id=sid, academic_year=year, term=term, term_section=section, source=source
        )


# ── which rows, for many students at once ───────────────────────────────


def _rows_of_the_plan() -> None:
    _plan(MANDATORY, 5, 3, "RT201")
    _plan(PROGRAM_ELECTIVE, 5, 3, "RTE1")
    _plan(PROGRAM_ELECTIVE, 7, 3, "RTE2")
    _plan(FREE, 5, 2, "RTFE1")
    _plan(UNIVERSITY, 5, 2, "RTGSE1")
    _map("RTE1", "RT463")
    # Here the men and the women go by other lists. RT470 would go under the earlier row without.
    _map("RTE2", "RT470", sides="F")


def _everybody(first: int = SID) -> dict[int, tuple[str, dict[str, str]]]:
    """Students in every situation: what it is, and the rows they take a course for."""
    told: dict[int, tuple[str, dict[str, str]]] = {}

    def one(situation: str, rows: dict[str, str], *keys: str, side: str = "M", **record) -> int:
        sid = _student(first + len(told), side=side, **record)
        told[sid] = (situation, rows)
        _registered(sid, *keys)
        return sid

    one("the department maps the course to the row", {"RTE1": "RT463"}, "RT463")
    one("the programme lists the course", {"RTE1": "RT468"}, "RT468")
    one("two electives", {"RTE1": "RT463", "RTE2": "RT468"}, "RT463", "RT468")
    one(
        "a programme, a free and a university elective",
        {"RTE1": "RT468", "RTFE1": "EDCT416", "RTGSE1": "GS303"},
        *("RT201", "RT468", "EDCT416", "GS303"),
        studying=("RT201", "RT468", "EDCT416", "GS303"),
    )
    one("the record has marked the row already", {}, "RT463", studying=("RT463", "RTE1"))
    one(
        "the record has marked the row of one of two",
        {"RTE2": "RT468"},
        *("RT463", "RT468"),
        studying=("RT463", "RT468", "RTE1"),
    )
    one("the first elective is passed", {"RTE2": "RT468"}, "RT468", passed=["RTE1"])
    one(
        "the result has come: failed, and the row is open again",
        {},
        "RT468",
        failed=["RTE1"],
        not_taken=["RT468"],
    )
    one(
        "the result of another course has come",
        {"RTE1": "RT468"},
        "RT468",
        "RT201",
        passed=["RT201"],
    )
    one("nothing outside the plan", {}, "RT201", studying=["RT201"])
    one("the section names its course", {"RTE1": "RT470"}, "RT470::DATA_MINING")
    one("the section names another course of that number", {}, "RT470::ROBOTICS")
    woman = one("the women's list has it for the later row", {"RTE2": "RT470"}, side="F")
    _registered(woman, "RT470::DATA_MINING", label="F1")
    marked = {"studying": ("RT470", "RTE2")}
    one("a row marked by the women's list, and no side on file", {}, side="", **marked)
    one("the same row of a man: nothing says what it stands for", {"RTE1": "RT470"}, **marked)
    one("a course whose hours nobody knows", {}, "XY101")
    one("studied on the record, in no section", {"RTE1": "RT468"}, studying=["RT468"])
    one("the same beside another course", {"RTE1": "RT468"}, "RT201", studying=["RT201", "RT468"])
    before = one(
        "still studied since the term before: nobody has read them", {}, studying=["RT468"]
    )
    _registered(before, "RT468", of=(YEAR - 1, 2))
    _registered(one("registered the term before", {}), "RT468", of=(YEAR - 1, 2))
    _registered(one("a section of the other side", {}), "RT468", label="F1")
    _registered(one("a section of another branch", {}), "RT468", label="YM1")
    _registered(one("no side on file", {"RTE1": "RT468"}, side=""), "RT468", label="F1")
    _registered(one("only expected", {}), "RT468", source="registration_plan_1448_t1")
    _registered(one("only a draft of the department", {}), "RT468", source="planner")
    one("nothing at all", {})
    return told


def _record(students: Iterable[int]) -> dict[int, tuple[Collection[str], Collection[str]]]:
    return {sid: get_student_passed_and_studying(sid) for sid in students}


def test_each_student_takes_a_course_for_these_rows() -> None:
    _rows_of_the_plan()
    told = _everybody()

    found = elective_rows_taken_now(PROGRAM, _record(told))

    assert {what: found.get(sid, {}) for sid, (what, _rows) in told.items()} == dict(told.values())
    assert all(found.values()), "a student without such a row is not named"


def test_the_forecast_says_the_same_of_every_one_of_them() -> None:
    _rows_of_the_plan()
    told = _everybody()
    record = _record(told)
    plan_rows = _programme_plan_rows(PROGRAM, None)

    found = elective_rows_taken_now(PROGRAM, record)

    for sid, (what, _rows) in told.items():
        one = taken_now(sid, program=PROGRAM, plan_rows=plan_rows, passed=set(record[sid][0]))
        forecast = {row.row_code: row.course_code.partition("::")[0] for row in one.filling.filled}
        assert found.get(sid, {}) == forecast, what


def test_the_courses_and_hours_are_those_of_the_reader_of_one() -> None:
    _rows_of_the_plan()
    told = _everybody()
    running = real_sections.running()
    plan_hours = {code: row["credits"] for code, row in _programme_plan_rows(PROGRAM, None).items()}
    studied = {sid: codes for sid, (_passed, codes) in _record(told).items()}

    found = courses_taken_now(
        PROGRAM, studied, running, sides=sides_on_file(studied), plan_hours=plan_hours
    )

    for sid, (what, _rows) in told.items():
        baseline = get_student_term_baseline(sid, *running, snapshot=Snapshot.REGISTERED)
        rows = append_unmapped_studying_courses(
            sid, baseline, academic_year=running.year, term=running.term
        )
        assert found.get(sid, {}) == {row["course_key"]: row["credits"] for row in rows}, what


def test_more_students_cost_no_more_questions_to_the_database() -> None:
    _rows_of_the_plan()

    def questions(students: Iterable[int]) -> int:
        record = _record(students)
        with CaptureQueriesContext(connection) as asked:
            assert elective_rows_taken_now(PROGRAM, record)
        return len(asked)

    some = _everybody()
    alone = questions(some)
    more = _everybody(SID + 1000)

    assert questions([*some, *more]) == alone


def test_one_page_asks_the_database_once() -> None:
    _rows_of_the_plan()
    record = _record(_everybody())
    alone = elective_rows_taken_now(PROGRAM, record)

    with one_reading():
        for rows in elective_rows_taken_now(PROGRAM, record).values():
            rows.clear()  # what one place of the page does with its answer
        with CaptureQueriesContext(connection) as asked:
            assert elective_rows_taken_now(PROGRAM, record) == alone
    assert len(asked) == 0


def test_another_question_on_the_same_page_has_its_own_answer() -> None:
    """Each of these differs from the first one in a single thing."""
    _rows_of_the_plan()
    for sid in (SID, SID + 1):
        _student(sid, studying=["RT468"])
    nothing, mine = set(), {"RT468"}

    with one_reading():
        for program, sid, passed, studied, rows in (
            (PROGRAM, SID, nothing, mine, {"RTE1": "RT468"}),
            (PROGRAM, SID, {"RTE1"}, mine, {"RTE2": "RT468"}),
            (PROGRAM, SID, nothing, nothing, {}),
            (PROGRAM, SID + 1, nothing, mine, {"RTE1": "RT468"}),
            ("RT1", SID, nothing, mine, {}),
        ):
            found = elective_rows_taken_now(program, {sid: (passed, studied)})
            assert found == ({sid: rows} if rows else {})
        both = {sid: (nothing, mine) for sid in (SID, SID + 1)}
        assert set(elective_rows_taken_now(PROGRAM, both)) == set(both)


def test_nothing_is_kept_after_the_page() -> None:
    _rows_of_the_plan()
    _registered(_student(), "RT463")
    record = {SID: (set(), set())}

    with one_reading():
        assert elective_rows_taken_now(PROGRAM, record) == {SID: {"RTE1": "RT463"}}
    with pytest.raises(ZeroDivisionError), one_reading():
        assert elective_rows_taken_now(PROGRAM, record)
        raise ZeroDivisionError

    StudentTermSection.objects.all().delete()
    assert elective_rows_taken_now(PROGRAM, record) == {}
    with one_reading():
        assert elective_rows_taken_now(PROGRAM, record) == {}


def test_a_plan_without_elective_rows_is_asked_nothing_more() -> None:
    _plan(MANDATORY, 5, 3, "RT201")
    _registered(_student(), "RT468")

    with CaptureQueriesContext(connection) as asked:
        assert elective_rows_taken_now(PROGRAM, {SID: (set(), set())}) == {}
    assert len(asked) == 1, "the plan"


# ── the recommenders ────────────────────────────────────────────────────

#: What the plan asks for in the running term and in the next one, beside the elective rows.
COURSES = {1: ["RT501", "RT502", "RT503", "RT504"], 2: ["RT601", "RT602", "RT603", "RT604"]}
#: The elective rows due with them.
ROWS = {1: ["RTE1", "RTFE1"], 2: ["RTE2", "RTGSE1"]}


@pytest.fixture
def two_terms() -> None:
    """A student with everything of two terms to take. Each programme elective has a course on
    offer in its term."""
    for semester, due in ((1, 5), (2, 6)):
        _plan(MANDATORY, due, 3, *COURSES[semester])
        _plan(PROGRAM_ELECTIVE, due, 3, ROWS[semester][0])
    _plan(FREE, 5, 2, "RTFE1")
    _plan(UNIVERSITY, 6, 2, "RTGSE1")
    _map("RTE1", "RT481", term=1)
    _map("RTE2", "RT482", term=2)
    _student()


def _by_name(semester: int, **mode: bool) -> list[str]:
    """The student's list with its rows by name; both recommenders must agree on it."""
    single = recommend_next_courses(SID, YEAR, semester, resolve_electives=False, **mode)
    assert batch_recommend([SID], PROGRAM, YEAR, semester, **mode) == {SID: single}
    assert batch_recommend_multi_program([SID], YEAR, semester, **mode) == {SID: single}
    return single


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("semester", [1, 2])
def test_a_row_that_is_being_taken_is_not_asked_for_again(
    two_terms, semester: int, strict: bool
) -> None:
    on_offer = {1: "RT481", 2: "RT482"}[semester]
    assert _by_name(semester, strict_passed_only=strict) == [*COURSES[semester], *ROWS[semester]]
    shown = recommend_next_courses(SID, YEAR, semester, strict_passed_only=strict)
    assert shown == [*COURSES[semester], on_offer, ROWS[semester][1]], "nobody takes one yet"

    _registered(SID, "RT463", "RT468", "EDCT416", "GS303")

    assert _by_name(semester, strict_passed_only=strict) == COURSES[semester]
    shown = recommend_next_courses(SID, YEAR, semester, strict_passed_only=strict)
    assert shown == COURSES[semester], "nor under the name of the course on offer"


def test_one_course_is_taken_for_one_row(two_terms) -> None:
    """RT468 stands for RTE1. RTE2 has to be taken all the same."""
    _registered(SID, "RT468")

    assert _by_name(1) == [*COURSES[1], "RTFE1"]
    assert _by_name(2) == [*COURSES[2], *ROWS[2]]


def test_a_failed_elective_is_asked_for_again(two_terms) -> None:
    """The result is posted under the row, and ends the course that was taken for it."""
    _registered(SID, "RT468")
    _result(SID, "RT468", "studying")
    assert "RTE1" not in _by_name(1)

    _result(SID, "RTE1", "failed")
    _result(SID, "RT468", "not_taken")

    assert _by_name(1) == [*COURSES[1], *ROWS[1]]


def test_the_hours_of_the_row_go_to_the_next_course_in_line() -> None:
    """Five courses and RTE1 are the 18 hours. RTZ01 is next."""
    first = ["RT501", "RT502", "RT503", "RT504", "RT505"]
    _plan(MANDATORY, 5, 3, *first, "RTZ01")
    _plan(PROGRAM_ELECTIVE, 5, 3, "RTE1")
    _student()
    assert _by_name(1) == [*first, "RTE1"]

    _registered(SID, "RT468")

    assert _by_name(1) == [*first, "RTZ01"]
    assert recommend_next_courses(SID, YEAR, 1) == [*first, "RTZ01"]


def test_one_students_row_is_nobody_elses(two_terms) -> None:
    """And what a caller leaves out is left out beside it."""
    other = _student(SID + 1)
    _registered(SID, "RT468")
    wanted = {SID: ["RT502", "RT503", "RT504", "RTFE1"], other: [*COURSES[1], *ROWS[1]]}
    leave_out = {SID: {"RT501"}}

    assert batch_recommend([SID, other], PROGRAM, YEAR, 1, leave_out=leave_out) == wanted
    assert batch_recommend_multi_program([SID, other], YEAR, 1, leave_out=leave_out) == wanted


def test_the_courses_a_student_may_take_leave_it_out_too(two_terms) -> None:
    assert {"RTE1", "RTFE1"} <= set(eligible_next_term_courses(SID, YEAR, 1))

    _registered(SID, "RT468", "EDCT416")

    assert eligible_next_term_courses(SID, YEAR, 1) == COURSES[1]


def test_a_forecast_goes_by_the_state_it_is_given(two_terms) -> None:
    """It counts the row among the passed ones itself. Asked without it, the row is due."""
    _registered(SID, "RT463", "RT468", "EDCT416", "GS303")

    def asked(passed: set[str]) -> list[str]:
        return recommend_next_courses_for_state(SID, YEAR, 2, passed=passed)

    assert asked(set()) == [*COURSES[2], *ROWS[2]]
    assert asked({"RTE2", "RTGSE1"}) == COURSES[2]


# ── what is planned with the lists ──────────────────────────────────────


def test_no_page_goes_around_the_rule() -> None:
    """Every page asks a function that has the rule. The one without it is the forecast's alone,
    which counts these rows as done by a later term (`record_by_then`)."""
    root = Path(real_sections.__file__).parents[2]
    callers = {
        path.relative_to(root).as_posix()
        for folder in ("core", "scheduler", "telegram_gateway", "whatsapp_gateway", "scripts")
        for path in (root / folder).rglob("*.py")
        if "recommend_next_courses_for_state" in path.read_text(encoding="utf-8")
    }
    assert callers == {"core/services/recommender.py", "core/services/student_graduation.py"}


def test_no_seat_is_planned_for_it(two_terms) -> None:
    def planned() -> set[str]:
        clear_aggregate_cache()
        demand = build_planning_demand(YEAR, 2, PROGRAM, section="M")
        assert demand.dropped_slots == ()
        (student,) = demand.students
        return set(student.courses)

    assert planned() == {*COURSES[2], "RT482", "RTGSE1"}

    _registered(SID, "RT463", "RT468", "GS303")

    assert planned() == set(COURSES[2])


def test_the_report_on_too_few_hours_asks_nobody_to_add_it() -> None:
    """One course is passed and the rest is being taken: the student graduates."""
    _plan(MANDATORY, 5, 3, "RT501")
    _plan(PROGRAM_ELECTIVE, 5, 3, "RTE1")
    _plan(FREE, 6, 2, "RTFE1")
    _student(passed=["RT501"])

    def report() -> tuple:
        found = run_shortfall_analysis(YEAR, 2, [PROGRAM])
        (student,) = found["shortfall_students"]
        keys = ("recommended_courses", "blocked_courses", "recoverable_courses", "studying_courses")
        graduates = found["zero_recommendation_summary"]["graduating_this_term"]
        return (*(student[key] for key in keys), graduates)

    assert report() == (["RTFE1"], [("RTE1", "not published for this term")], [], [], 0)

    _registered(SID, "RT468", "EDCT416")

    assert report() == ([], [], [], ["RTE1", "RTFE1"], 1)
