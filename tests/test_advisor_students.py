"""What the page of an advisor's students says beside the roster (`core.services.advisor_students`).

What each student waits for from staff, the courses of this term, and what the courses are called.
Here: that it is what the pages of these cases say, that nobody reads of a case they cannot open,
that fifty students cost the database no more questions than two, and that a part which fails costs
that part alone. How the page looks and works is tested in `test_portfolio_layout_browser`.
"""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import (
    AdvisorEscalation,
    Course,
    Student,
    StudentCourse,
    TermSection,
    TimetableFeedback,
    TimetableRequest,
    TimetableRequestEvent,
)
from core.services import advisor_students
from core.services import timetable_request_wait as request_wait
from core.services.advisors import list_students_by_advisor
from core.services.rbac import ROLE_ADVISOR, set_user_scope
from tests import timetable_request_support as tr
from tests.request_demand_support import (
    ALGORITHMS,
    NO,
    add,
    college,
    head,
    in_plan,
    section,
    send,
    somebody,
    student,
    vice_dean,
)
from tests.test_dashboard_today import (  # noqa: F401 - _staff is a fixture
    _staff,
    feedback,
    question,
)

pytestmark = pytest.mark.django_db

ROSTER = "/report/students-by-advisor/"


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.ACCESS_ROLES_ENABLED = True
    settings.TIMETABLE_FEEDBACK_ENABLED = True
    settings.STUDENT_ADVISOR_V2_ENABLED = True
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)
    college()


def roster(client, advisor: str = "9001", language: str = "en") -> dict:
    answer = client.get(
        ROSTER, {"advisor_id": advisor, "page_size": 500}, headers={"accept-language": language}
    )
    assert answer.status_code == 200, answer.content[:200]
    return answer.json()


def by_number(answer: dict) -> dict[int, dict]:
    return {item["student_id"]: item for item in answer["items"]}


def waits(answer: dict) -> dict[int, list[tuple[str, int, bool]]]:
    return {
        sid: [(one["kind"], one["days"], one["late"]) for one in item["waiting"]]
        for sid, item in by_number(answer).items()
    }


# ── what a student waits for ─────────────────────────────────────


def test_what_each_student_waits_for_the_longest_first(staff):
    feedback(NO + 1, "TIME_CLASH", days=7)
    question(NO + 1, days=1)
    question(NO + 2, days=4)
    assert waits(roster(somebody("omar"))) == {
        NO + 1: [("feedback", 7, True), ("requests", 5, True), ("questions", 1, False)],
        NO + 2: [("questions", 4, True), ("requests", 1, False)],
        NO + 6: [],  # answered
        NO + 7: [],  # taken back
        NO + 10: [("requests", 1, False)],
    }


def test_it_is_late_from_the_day_the_page_of_requests_calls_it_late(staff):
    """Three working days: on every day of two weeks, the weekends among them."""
    for days in range(15):
        question(NO + 2, days=days)
    now = timezone.now()
    late = [request_wait.is_late("SUBMITTED", now - timedelta(days=d), now) for d in range(15)]
    assert True in late and False in late
    seen = {d: on for kind, d, on in waits(roster(somebody("omar")))[NO + 2] if kind == "questions"}
    assert seen == dict(enumerate(late))


def test_only_what_waits_on_staff_counts(staff):
    """Not what waits on the student, and not what is done."""
    n = 100
    expected = {}
    for model, on_staff, make in (
        (TimetableRequest, {"SUBMITTED", "IN_REVIEW", "FORWARDED"}, lambda sid: send(sid)),
        (TimetableFeedback, {"SUBMITTED", "IN_REVIEW", "FORWARDED"}, feedback),
        (AdvisorEscalation, {"OPEN", "ASSIGNED"}, question),
    ):
        for status in model.Status.values:
            n += 1
            student(NO + n, advisor="9001")
            case = make(NO + n)
            reason = {"close_reason": "CONFIRMED"} if model is TimetableRequest else {}
            if model is TimetableFeedback:
                reason = {"close_reason": "ANSWER_ACCEPTED"}
            model.objects.filter(pk=case.pk).update(
                status=status, **(reason if status == "CLOSED" else {})
            )
            expected[NO + n] = status in on_staff
    seen = waits(roster(somebody("omar")))
    assert {sid: bool(seen[sid]) for sid in expected} == expected


def test_a_request_that_came_again_waits_from_that_day(staff):
    """The staff had asked, and the student answered two days ago."""
    case = TimetableRequest.objects.get(student_id=NO + 1)
    event = TimetableRequestEvent.objects.create(
        case=case, kind="STUDENT_REPLY", from_value="NEEDS_INFORMATION", to_value="IN_REVIEW"
    )
    TimetableRequestEvent.objects.filter(pk=event.pk).update(
        created_at=timezone.now() - timedelta(days=2)
    )
    assert waits(roster(somebody("omar")))[NO + 1] == [("requests", 2, False)]


@pytest.mark.parametrize(
    ("switch", "kind"),
    [
        ("TIMETABLE_REQUESTS_ENABLED", "requests"),
        ("TIMETABLE_FEEDBACK_ENABLED", "feedback"),
        ("STUDENT_ADVISOR_V2_ENABLED", "questions"),
    ],
)
def test_what_is_switched_off_is_not_read(staff, settings, switch, kind):
    feedback(NO + 1, "TIME_CLASH")
    question(NO + 1)
    setattr(settings, switch, False)
    seen = {one[0] for one in waits(roster(somebody("omar")))[NO + 1]}
    assert seen == {"requests", "feedback", "questions"} - {kind}


def test_every_case_that_is_named_opens_for_whoever_reads_of_it(staff):
    for sid in (NO + 1, NO + 4, NO + 8):
        feedback(sid, "TIME_CLASH")
        question(sid)
    for client, advisor, sid in (
        (somebody("omar"), "9001", NO + 1),
        (head(), "9002", NO + 4),
        (vice_dean(), "9003", NO + 8),
        (somebody("the-superuser"), "9003", NO + 8),
    ):
        cases = by_number(roster(client, advisor))[sid]["waiting"]
        assert {case["kind"] for case in cases} == {"requests", "feedback", "questions"}
        for case in cases:
            page = client.get(case["url"])
            assert page.status_code == 200, case["url"]
            assert str(sid) in page.content.decode()


def test_nobody_reads_of_a_case_they_cannot_open(staff):
    """Asked about the students of a colleague, and of another department."""
    everyone = [NO + n for n in range(1, 11)]
    for sid in everyone:
        feedback(sid, "TIME_CLASH")
        question(sid)
    now = timezone.now()
    of_omar = set(Student.objects.filter(advisor_id="9001").values_list("pk", flat=True))
    assert (
        set(advisor_students.waiting(User.objects.get(username="omar"), everyone, now)) == of_omar
    )
    head()
    of_cs = set(Student.objects.filter(program__in=("CS", "CS2")).values_list("pk", flat=True))
    his = advisor_students.waiting(User.objects.get(username="head.B"), everyone, now)
    assert set(his) == of_cs


def test_it_says_the_same_where_the_old_groups_decide(staff, settings):
    settings.ACCESS_ROLES_ENABLED = False
    account = User.objects.create_user(username="by.group", password=None)
    account.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(account.pk, advisor_id="9001", departments="")
    question(NO + 2)
    seen = advisor_students.waiting(account, [NO + 1, NO + 2, NO + 3], timezone.now())
    assert {sid: [one["kind"] for one in cases] for sid, cases in seen.items()} == {
        NO + 1: ["requests"],
        NO + 2: ["requests", "questions"],
    }


# ── their courses, and what these are called ─────────────────────


def studies(sid: int, *codes: str, hours: int = 3, status: str = "studying") -> None:
    for code in codes:
        course, _ = Course.objects.get_or_create(
            course_code=code,
            defaults={"description": f"{code} IN THE TABLE", "credit_hours": hours},
        )
        StudentCourse.objects.create(student_id=sid, course=course, status=status)


def test_the_courses_of_this_term_the_largest_first(staff):
    studies(NO + 1, "CS323", "IS301")
    studies(NO + 1, "MATH101", hours=4)
    studies(NO + 1, "CS211", status="passed")
    answer = roster(somebody("omar"))
    assert by_number(answer)[NO + 1]["this_term"] == [
        {"code": "MATH101", "hours": 4},
        {"code": "CS323", "hours": 3},
        {"code": "IS301", "hours": 3},
    ]
    assert by_number(answer)[NO + 2]["this_term"] == []


def test_a_course_is_called_what_the_students_own_plan_calls_it(staff):
    """In two plans the same code is the code of two courses."""
    student(NO + 20, "CS", advisor="9001")
    student(NO + 21, "CS2", advisor="9001")
    student(NO + 22, "IS", advisor="9001")
    in_plan("CS111", "PROGRAMMING I", "CS")
    in_plan("CS111", "FUNDAMENTALS OF PROGRAMMING", "CS2")
    for sid in (NO + 20, NO + 21, NO + 22):
        studies(sid, "CS111", "GS900")
    names = roster(somebody("omar"))["course_names"]
    assert names["CS"] == {"CS111": "Programming I", "GS900": "GS900 in the Table"}
    assert names["CS2"]["CS111"] == "Fundamentals of Programming"
    # The course table knows one of the two, and does not say which: no name is better than a wrong one.
    assert names["IS"] == {"GS900": "GS900 in the Table"}


def test_in_arabic_the_registrars_name_comes_first(staff):
    section("CS450", "M1")
    TermSection.objects.filter(course_key="CS450").update(course_name=ALGORITHMS["course_name_ar"])
    in_plan("CS450", "ALGORITHMS")
    in_plan("CS451", "ONLY IN THE PLAN")
    studies(NO + 1, "CS450", "CS451")
    client = somebody("omar")
    assert roster(client)["course_names"]["CS"]["CS450"] == "Algorithms"
    arabic = roster(client, language="ar")["course_names"]["CS"]
    assert (arabic["CS450"], arabic["CS451"]) == (ALGORITHMS["course_name_ar"], "Only in the Plan")


def test_a_name_is_written_to_be_read(staff):
    Student.objects.filter(pk=NO + 1).update(name="SALEM BIN OMAR ALHARBI")
    item = by_number(roster(somebody("omar")))[NO + 1]
    # What the registrar wrote stays as it is, for the search and the files.
    assert item["name"] == "SALEM BIN OMAR ALHARBI"
    assert item["shown_name"] == "Salem Bin Omar Alharbi"


def test_the_parts_of_the_risk_add_up_to_it(staff):
    Student.objects.filter(pk=NO + 1).update(gpa=1.25)
    Student.objects.filter(pk=NO + 2).update(gpa=3.5)
    studies(NO + 2, "CS323", "IS301")
    students = by_number(roster(somebody("omar")))
    assert students[NO + 1]["risk_parts"] == {"gpa": 3.75, "no_hours": 3.0}
    assert students[NO + 2]["risk_parts"] == {"gpa": 0.0, "no_hours": 0.0}
    for item in students.values():
        parts = item["risk_parts"]
        missing = sum(course["score"] for course in item["high_priority_missing_courses"])
        assert parts["gpa"] + parts["no_hours"] + missing == pytest.approx(item["risk_score"])
        # And the courses of this term to its hours.
        hours = sum(course["hours"] for course in item["this_term"])
        assert hours == item["current_term_registered_hours"]


# ── the cost, and what fails ─────────────────────────────────────


def asked(advisor: str) -> int:
    user = User.objects.get(username="omar")
    answer = list_students_by_advisor(advisor, page=1, page_size=500)
    with CaptureQueriesContext(connection) as seen:
        advisor_students.complete(answer, user, arabic=True)
    return len(seen)


def test_many_students_cost_no_more_questions_than_a_few(staff):
    section("CS340", "M1")
    in_plan("CS340", "OPERATING SYSTEMS")

    def more(first: int, count: int) -> None:
        for sid in range(NO + first, NO + first + count):
            student(sid, advisor="9001")
            send(sid, add("CS340", "M1"), days=1)
            feedback(sid, "TIME_CLASH")
            question(sid)
            studies(sid, "CS340")

    more(200, 1)
    few = asked("9001")
    more(300, 40)
    assert asked("9001") == few


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize(
    "part", ["waiting", "courses_of_this_term", "course_names", "_requests", "_feedback"]
)
def test_a_part_that_fails_is_left_out_and_the_rest_stands(
    staff, monkeypatch, caplog, language, part
):
    question(NO + 1)
    studies(NO + 1, "CS323")

    def broken(*args, **named):
        raise RuntimeError("no such table")

    broken.__name__ = part
    monkeypatch.setattr(advisor_students, part, broken)
    if part in ("_requests", "_feedback"):
        kinds = tuple(
            (*kind[:3], broken if kind[3].__name__ == part else kind[3])
            for kind in advisor_students._KINDS
        )
        monkeypatch.setattr(advisor_students, "_KINDS", kinds)
    with caplog.at_level(logging.ERROR, logger="core.services.advisor_students"):
        answer = roster(somebody("omar"), language=language)
    assert part in caplog.text
    item = by_number(answer)[NO + 1]
    assert item["risk_score"] >= 0
    assert ("questions" in {one["kind"] for one in item["waiting"]}) is (part != "waiting")
    assert bool(item["this_term"]) is (part != "courses_of_this_term")
    assert bool(answer["course_names"]) is (part not in ("course_names", "courses_of_this_term"))


def test_nobody_at_all_is_an_answer_too():
    answer = {"items": [], "count": 0}
    assert advisor_students.complete(answer, User(), arabic=False) == {
        "items": [],
        "count": 0,
        "course_names": {},
    }
