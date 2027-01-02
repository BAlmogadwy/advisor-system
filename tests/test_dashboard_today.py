"""What waits today: the first page of a member of staff (`/`), as the server hands it over.

Whoever is in charge of programmes reads one row for each kind of work; an advisor of their own
students reads who waits, the longest first, and which students need a look and why. Here: that
each number is the number of the page behind it, that nobody reads about a student who is not
theirs, and that one part which fails costs that part alone. How the page looks in a browser is
tested in `test_dashboard_panels_browser`.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from core import dashboard_today as today
from core.models import (
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorMessage,
    AuditLog,
    Student,
    TimetableFeedback,
    TimetableFeedbackPoint,
)
from core.services import days_said
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.templatetags.terms import figure
from tests import timetable_request_support as tr
from tests.request_demand_support import (
    NO,
    RUNNING,
    add,
    advisors,
    college,
    head,
    move,
    section,
    send,
    somebody,
    student,
    ten_students,
    vice_dean,
)

pytestmark = pytest.mark.django_db

QUESTION = "May I take one more course in my last term?"


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.ACCESS_ROLES_ENABLED = True
    settings.TIMETABLE_FEEDBACK_ENABLED = True
    settings.STUDENT_ADVISOR_V2_ENABLED = True
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)
    college()


@pytest.fixture(name="staff")
def _staff():
    made = advisors()
    ten_students()
    return made


def feedback(sid: int, *reasons: str, days: float = 0, **more) -> TimetableFeedback:
    came = timezone.now() - timedelta(days=days)
    case = TimetableFeedback.objects.create(
        student_id=sid, academic_year="1448", term="2", status="SUBMITTED",
        last_student_activity_at=came, **more,
    )  # fmt: skip
    for n, reason in enumerate(reasons):
        TimetableFeedbackPoint.objects.create(
            case=case, anchor_kind="SECTION", term_section_id=1000 + n, section_label=f"M{n + 1}",
            course_key="CS323", anchor_key=f"SECTION|{1000 + n}", reason_code=reason,
            seen_fingerprint="a" * 64,
        )  # fmt: skip
    TimetableFeedback.objects.filter(pk=case.pk).update(created_at=came)
    return case


def question(sid: int, words: str = QUESTION, *, days: float = 0) -> AdvisorEscalation:
    talk = AdvisorConversation.objects.create(student_id=sid)
    asked = AdvisorMessage.objects.create(
        conversation=talk, role=AdvisorMessage.ROLE_STUDENT, content=words
    )
    answered = AdvisorMessage.objects.create(
        conversation=talk, role=AdvisorMessage.ROLE_ASSISTANT, in_reply_to=asked, content="No."
    )
    case = AdvisorEscalation.objects.create(
        conversation=talk, source_message=answered, student_id=sid,
        reason_code="PROHIBITED_FOR_DECISION", status=AdvisorEscalation.Status.OPEN,
        evidence_snapshot={"question": words},
    )  # fmt: skip
    AdvisorEscalation.objects.filter(pk=case.pk).update(
        created_at=timezone.now() - timedelta(days=days)
    )
    return case


def first_page(client: Client, language: str = "en"):
    answer = client.get("/", headers={"accept-language": language})
    assert answer.status_code == 200
    return answer


def needs(client: Client, language: str = "en") -> dict[str, dict]:
    return {row["key"]: row for row in first_page(client, language).context["today"]["needs"]}


def words(html: object) -> str:
    return re.sub(r"<[^>]+>", "", str(html))


def test_a_head_reads_one_row_for_each_kind_of_work(staff):
    feedback(NO + 1, "TIME_CLASH", days=2)
    feedback(NO + 2, "TIME_CLASH", days=6, first_staff_action_at=timezone.now())
    question(NO + 3, days=4)
    rows = needs(head())
    # No timetable was made yet, and the audit log is not a head's.
    assert list(rows) == ["requests", "feedback", "questions", "hours", "gpa"]
    # Six students of the department wait; the seventh case was withdrawn, the eighth is done.
    assert rows["requests"]["everyones"] == 6
    assert words(rows["requests"]["note"]) == "1 in their final term"
    assert rows["requests"]["oldest"] == "5 days"
    assert (rows["feedback"]["everyones"], rows["feedback"]["oldest"]) == (2, "6 days")
    assert words(rows["feedback"]["note"]) == "1 without a reply"
    # Nobody is their own student, so a question waits on no advisor here.
    assert (rows["questions"]["yours"], rows["questions"]["everyones"]) == (None, 1)


def test_requests_of_another_term_are_open_as_well(staff):
    """While two terms are on, the list that the row opens holds both, and "for you" counts both."""
    section("CS323", "M1", term=RUNNING, programmes=("CS",))
    Student.objects.filter(pk=NO + 1).update(status=EXPECTED_GRADUATE_STATUS)
    case = send(NO + 1, add("CS323", "M1"), term=RUNNING, days=9)
    rows = needs(head())
    assert rows["requests"]["everyones"] == 7
    assert words(rows["requests"]["note"]) == "2 in their final term"
    assert rows["requests"]["oldest"] == "9 days"
    listed = head().get(rows["requests"]["url"], {"tab": "open"}).content.decode()
    assert listed.count("data-ref=") == 7 and case.reference in listed


def test_the_numbers_are_those_of_the_department_alone(staff):
    """Two of the ten are of other departments, and so are a case and a question."""
    for sid in (NO + 1, NO + 8):
        feedback(sid, "TIME_CLASH")
        question(sid)
    rows = needs(head())
    assert [rows[key]["everyones"] for key in ("requests", "feedback", "questions")] == [6, 1, 1]


def test_a_low_gpa_and_no_hours_are_counted_apart_and_who_is_in_both_once(staff):
    Student.objects.update(gpa=3.0, current_registered_credits=12)
    Student.objects.filter(pk=NO + 4).update(status=EXPECTED_GRADUATE_STATUS)
    for sid, gpa, hours in ((NO + 1, 1.9, 12), (NO + 2, 1.5, 0), (NO + 3, 2.0, 0), (NO + 8, 1, 0)):
        Student.objects.filter(pk=sid).update(gpa=gpa, current_registered_credits=hours)
    page = first_page(head())
    row = next(one for one in page.context["today"]["needs"] if one["key"] == "gpa")
    assert row["everyones"] == 2
    assert words(row["note"]) == "1 in their final term"
    figures = page.context["command_center"]["kpis"]
    assert (figures["low_gpa"], figures["zero_load"], figures["attention"]) == (2, 2, 3)
    assert figures["final_term"] == 2


@pytest.mark.parametrize("language", ("en", "ar"))
def test_a_number_and_a_day_are_written_as_on_every_page(staff, language):
    written = [figure(one) for one in (3965, 999, 1_000_000, "\u2013", None)]
    assert written == ["3,965", "999", "1,000,000", "\u2013", None]
    now, before = timezone.now(), timezone.now() - timedelta(days=1)
    for when in (before, now):
        AuditLog.objects.create(ts_utc=when.isoformat(), actor_username="omar", action="a.b")
    browser = Client()
    browser.force_login(User.objects.create_superuser("activity-reader"))
    page = first_page(browser, language).content.decode()
    log = re.search(r'<ul class="ov-log">.*?</ul>', page, re.S).group()
    # What made the staff of this test is of today, as the computer counts.
    assert re.findall(r"<time[^>]*>([^<]*)</time>", log)[:2] == [
        f"{timezone.localtime(now):%H:%M}",
        days_said.day(before, language),
    ]


def test_an_advisor_reads_who_waits_the_longest_first_whatever_they_wait_for(staff):
    feedback(NO + 6, "TIME_CLASH", "TIME_CLASH", "TIME_CLASH", days=6)
    question(NO + 7, days=3)
    waiting = first_page(somebody("omar")).context["today"]["waiting"]
    seen = [(row["kind"], row["student_id"], row["days"]) for row in waiting["rows"]]
    assert seen == [
        ("feedback", NO + 6, "6 days"),
        ("requests", NO + 1, "5 days"),
        ("questions", NO + 7, "3 days"),
        ("requests", NO + 2, "1 day"),
        ("requests", NO + 10, "1 day"),
    ]
    about = {row["student_id"]: row for row in waiting["rows"]}
    # What each one asks, in the words of the page that it opens.
    assert about[NO + 7]["says"] == QUESTION
    assert about[NO + 6]["code"] == "CS323 M1"
    assert words(about[NO + 6]["others"]) == "and 2 more"
    (change,) = about[NO + 1]["changes"]
    assert (change["code"], change["section"]) == ("CS323", "M1")
    # Late is from the third working day on: a Thursday, so the days before it count.
    assert [row["late"] for row in waiting["rows"]] == [True, True, True, False, False]
    assert waiting["total"] == 5
    assert {tab["key"]: tab["count"] for tab in waiting["tabs"]} == {
        "all": 5, "requests": 3, "feedback": 1, "questions": 1,
    }  # fmt: skip
    assert waiting["more"] == []


def test_a_long_list_shows_ten_and_the_way_to_the_rest(staff):
    section("CS340", "M1")
    for n in range(1, 13):
        student(NO + 40 + n, advisor="9003")
        send(NO + 40 + n, add("CS340", "M1"), days=n / 4)
    waiting = first_page(somebody("faris")).context["today"]["waiting"]
    assert len(waiting["rows"]) == today.MOST_WAITING == 10
    assert waiting["total"] == 14
    (more,) = waiting["more"]
    assert words(more["text"]) == "All 14 timetable requests"
    assert somebody("faris").get(more["url"]).status_code == 200


def test_an_advisor_reads_about_their_own_students_and_no_other(staff):
    for sid in (NO + 1, NO + 3, NO + 8, NO + 9):
        feedback(sid, "TIME_CLASH")
        question(sid, f"A question of {sid}")
    Student.objects.update(gpa=1.2, current_registered_credits=0)
    for who, held in (("omar", "9001"), ("amina", "9002"), ("faris", "9003")):
        mine = set(Student.objects.filter(advisor_id=held).values_list("pk", flat=True))
        others = set(Student.objects.values_list("pk", flat=True)) - mine
        page = first_page(somebody(who))
        said = page.content.decode()
        assert {row["student_id"] for row in page.context["today"]["waiting"]["rows"]} <= mine
        assert {row["student_id"] for row in page.context["today"]["attention"]["rows"]} <= mine
        assert any(str(one) in said for one in mine)
        assert not [one for one in others if re.search(rf"\b{one}\b", said)]


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            [
                "GPA 1.20, academic warning 1, no registered hours",
                "No registered hours, missing CS101, CS102, CS103, and 2 more",
                "Missing CS101",
            ],
        ),
        (
            "ar",
            [
                "المعدل 1.20، إنذار أكاديمي 1، بلا ساعات مسجّلة",
                "بلا ساعات مسجّلة، مقررات ناقصة: CS101، CS102، CS103، وغيرها: 2",
                "مقررات ناقصة: CS101",
            ],
        ),
    ],
)
def test_why_a_student_needs_a_look_is_said_in_words(language, expected):
    lacks = [{"course_code": f"CS10{n}"} for n in range(1, 6)]
    items = [
        {
            "attention_reasons": ["zero_current_term_hours", "low_gpa"], "gpa": 1.2,
            "status": "ACTIVE WITH ACADEMIC WARNING 1", "high_priority_missing_courses": [],
        },
        {
            "attention_reasons": ["high_priority_missing", "zero_current_term_hours"], "gpa": 3.0,
            "status": "ACTIVE", "high_priority_missing_courses": lacks,
        },
        {
            "attention_reasons": ["high_priority_missing"], "gpa": 3.0,
            "status": "ACTIVE", "high_priority_missing_courses": lacks[:1],
        },
    ]  # fmt: skip
    said = [today._why(item, language) for item in items]
    assert [words(why) for why, _tone in said] == expected
    assert [tone for _why, tone in said] == ["critical", "warning", ""]


@pytest.mark.parametrize("language", ["en", "ar"])
@pytest.mark.parametrize(
    ("who", "part", "stays"),
    [
        ("head", "_feedback_row", "requests"),
        ("head", "_requests_row", "feedback"),
        ("omar", "_requests_waiting", "feedback"),
        ("omar", "need_attention", "requests"),
    ],
)
def test_a_part_that_fails_is_left_out_and_the_rest_stands(
    staff, monkeypatch, caplog, language, who, part, stays
):
    feedback(NO + 1, "TIME_CLASH", days=2)

    def broken(*args):
        raise RuntimeError("no such table")

    broken.__name__ = part
    monkeypatch.setattr(today, part, broken)
    client = head() if who == "head" else somebody(who)
    with caplog.at_level(logging.ERROR, logger="core.dashboard_today"):
        shown = first_page(client, language).context["today"]
    assert part in caplog.text
    if who == "head":
        assert stays in {row["key"] for row in shown["needs"]}
    else:
        assert stays in {row["kind"] for row in shown["waiting"]["rows"]}
    if part == "need_attention":
        assert shown["attention"] is None


def test_nothing_waits_on_somebody_who_only_reads_the_requests(staff):
    """The sums are their page; there is no list of theirs to open."""
    client = vice_dean()
    row = needs(client)["requests"]
    assert (row["yours"], row["everyones"]) == (None, 8)
    assert row["url"] == "/ops/timetable-demand/"
    assert client.get(row["url"]).status_code == 200


def test_every_row_opens_a_page_its_reader_may_open(staff):
    feedback(NO + 1, "TIME_CLASH")
    question(NO + 1)
    for client in (head(), somebody("the-superuser")):
        for row in needs(client).values():
            if not row["url"].startswith("#"):
                assert client.get(row["url"]).status_code == 200, row["key"]


def test_a_move_says_its_course_and_the_section_that_is_wanted(staff):
    student(NO + 60, advisor="9003")
    send(NO + 60, move("CS323", "M1", "M2"), days=7)
    oldest, *_ = first_page(somebody("faris")).context["today"]["waiting"]["rows"]
    (change,) = oldest["changes"]
    assert oldest["student_id"] == NO + 60
    assert (change["code"], change["section"]) == ("CS323", "M2")
