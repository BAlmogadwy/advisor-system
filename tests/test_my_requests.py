"""Everything a student asked for, in one list ("My requests"), the one entry of the menu that leads
there, and the page of a question to the advisor.

Four kinds stand in it: a timetable sent to the advisor, feedback on the expected timetable, a
question from the assistant and a letter of a service. Each has its own page and its own tests; here
is what the list makes of them, and that it only looks.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorMessage,
    RateLimitBucket,
    TimetableFeedback,
    TimetableFeedbackPoint,
    TimetableRequest,
    UserScope,
)
from core.services import real_sections, registration_day, student_asks
from core.services import timetable_feedback as feedback_service
from core.services import timetable_feedback_copy as feedback_words
from core.services import timetable_request_staff as staff_service
from core.student_pages import typed_text
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests import training_kit
from tests.test_timetable_feedback_copy import (
    ARABIC_LETTER,
    BANNED,
    GENDERED_IMPERATIVE,
    _placeholders,
)
from tests.test_timetable_request_student_views import (
    LANGUAGES,
    LIST,
    STATES,
    Node,
    Screen,
    begin,
    press,
    request_in,
    see,
    stored,
    url,
)

pytestmark = pytest.mark.django_db

PLANNER = "/student/timetable/"
FEEDBACK = "/student/timetable-feedback/new/"
ASSISTANT = "/student/advisor/"
ASKED = "Can I withdraw from one course after the eighth week?"


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    """Everything a student can ask for is on, on a Thursday."""
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.TIMETABLE_FEEDBACK_ENABLED = settings.TIMETABLE_FEEDBACK_ACCEPTING = True
    settings.TIMETABLE_FEEDBACK_PROGRAMMES = ()
    settings.STUDENT_ADVISOR_V2_ENABLED = True
    monkeypatch.setattr(feedback_service, "planning_term", lambda: (sp.YEAR, sp.TERM))
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)


# ── one of each kind ─────────────────────────────────────────────


def feedback(
    *points: dict[str, Any],
    status: str = "SUBMITTED",
    days_ago: int = 0,
    sid: int = sp.SID,
    **more: Any,
) -> TimetableFeedback:
    """A case of feedback with these points, each about the whole timetable unless it says more."""
    values = {"academic_year": sp.YEAR, "term": sp.TERM, **more}
    if status == "CLOSED":
        values.setdefault("close_reason", "ANSWER_ACCEPTED")
    case = TimetableFeedback.objects.create(student_id=sid, status=status, **values)
    for n, point in enumerate(points or ({},)):
        TimetableFeedbackPoint.objects.create(
            case=case,
            seen_fingerprint=f"{n:064d}",
            **{
                "anchor_kind": "TIMETABLE",
                "anchor_key": "TIMETABLE",
                "reason_code": "TOO_MANY_CAMPUS_DAYS",
                **point,
            },
        )
    _sent_on(case, days_ago)
    return case


def about(code: str, section: str = "M1", **more: Any) -> dict[str, Any]:
    """A point about one section of a course."""
    number = int(code[2:])
    return {
        "anchor_kind": "SECTION",
        "anchor_key": f"SECTION|{number}",
        "term_section_id": number,
        "course_key": code,
        "section_label": section,
        "reason_code": "TIME_UNSUITABLE",
        **more,
    }


def question(
    asked: str = ASKED, *, status: str = "OPEN", days_ago: int = 0, sid: int = sp.SID, **more: Any
) -> AdvisorEscalation:
    conversation = AdvisorConversation.objects.create(student_id=sid)
    answered = AdvisorMessage.objects.create(
        conversation=conversation,
        role=AdvisorMessage.ROLE_ASSISTANT,
        in_reply_to=AdvisorMessage.objects.create(
            conversation=conversation, role=AdvisorMessage.ROLE_STUDENT, content=asked
        ),
        content="A person decides that.",
    )
    case = AdvisorEscalation.objects.create(
        conversation=conversation,
        source_message=answered,
        student_id=sid,
        reason_code="STUDENT_REQUESTED",
        status=status,
        generated_summary="A summary for the staff",
        evidence_snapshot={},
        **more,
    )
    _sent_on(case, days_ago)
    return case


def _sent_on(case: Any, days_ago: int) -> None:
    at = timezone.now() - timedelta(days=days_ago)
    type(case).objects.filter(pk=case.pk).update(created_at=at)
    case.refresh_from_db()


# ── reading the list ─────────────────────────────────────────────


def rows(screen: Screen) -> list[Node]:
    listed = screen.id("asksRows")
    return listed.all("a", class_="asks-row") if listed else []


def row_of(screen: Screen, case: Any) -> Node:
    (found,) = (row for row in rows(screen) if row.attrs["data-ref"] == case.reference)
    return found


def read(row: Node) -> dict[str, str]:
    """What a row says, part by part."""
    parts = {"what": "asks-what", "when": "asks-when", "kind": "asks-kind", "state": "pill-status"}
    said = {name: row.all(class_=mark)[0].text().strip() for name, mark in parts.items()}
    more = [part for line in row.all(class_="asks-more") for part in line.children]
    return {**said, "more": " / ".join(one.text() for one in more if isinstance(one, Node))}


def tone(row: Node) -> str:
    return row.all(class_="pill-status")[0].attrs.get("data-tone") or ""


def offered(screen: Screen) -> dict[str, tuple[str, str, str]]:
    """What "New request" holds: the address, the name and where it goes, or why it cannot be."""
    menu = screen.id("newRequestMenu")
    found = {}
    for one in menu.all(role="menuitem") if menu else []:
        address = one.attrs.get("href") or ""
        assert (one.attrs.get("aria-disabled") == "true") == (not address)
        name, desc = (one.all(class_=part)[0].text() for part in ("ux-menu-title", "ux-menu-desc"))
        found[str(one.attrs["data-kind"])] = (address, name.strip(), desc.strip())
    return found


def test_each_kind_stands_in_the_one_list_the_newest_first():
    begin()
    theirs = [
        feedback(about("SP201"), days_ago=1, sid=sp.OTHER_SID),
        question("Somebody else's question", sid=sp.OTHER_SID),
        tr.sent_request("SP211", sid=sp.OTHER_SID),
    ]
    sent = tr.sent_request("SP211")
    _sent_on(sent, 3)
    asked, said = question(days_ago=1), feedback(about("SP201"), {}, days_ago=2)
    before = stored()
    for _ in range(2):
        page = see(LIST)
        assert [row.attrs["data-ref"] for row in rows(page)] == [
            asked.reference,
            said.reference,
            sent.reference,
        ]
        assert [read(row) for row in rows(page)] == [
            {
                "what": ASKED,
                "when": "30 December",
                "kind": "Question to my advisor",
                "state": "Sent",
                "more": "",
            },
            {
                "what": "SP201: The time does not suit me",
                "when": "29 December",
                "kind": "Timetable feedback",
                "state": "Sent",
                "more": "Points: 2",
            },
            {
                "what": "SP211",
                "when": "28 December",
                "kind": "Timetable change",
                "state": "With your advisor",
                "more": "Not opened yet.",
            },
        ]
        assert [row.attrs["href"] for row in rows(page)] == [
            f"/student/requests/{asked.reference}/",
            f"/student/timetable-feedback/{said.reference}/",
            url(sent),
        ]
        # Each can stand beside the list, and none is chosen until one is opened.
        assert all("data-shown-here" in row.attrs for row in rows(page))
        assert not [row for row in rows(page) if row.attrs.get("aria-current")]
        assert not any(one.reference in page.html for one in theirs)
    assert stored() == before


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_list_is_whole_in_its_language(language):
    begin()
    feedback(about("SP201"), {}, academic_year="1447", term="2")
    question("سؤال" if language == "ar" else "A question")
    tr.sent_request("SP211")
    page = see(LIST, language)
    assert page.language == language
    other = re.compile(
        "[A-Za-z]" if language == "ar" else "[" + chr(0x0621) + "-" + chr(0x064A) + "]"
    )
    for part in (page.id("asks"), page.root.all(class_="page-header")[0]):
        left = part.text(lambda node: node.tag in {"bdi", "svg"})
        assert not other.search(left), left


# ── where each stands ────────────────────────────────────────────


#: The states of a request (`STATES` there): its status, what the row says of it, and the colour.
STANDS = {
    "sent": ("SUBMITTED", ("With your advisor", "لدى مرشدك"), ""),
    "reviewed": ("IN_REVIEW", ("With your advisor", "لدى مرشدك"), ""),
    "forwarded": ("FORWARDED", ("With the department", "لدى القسم"), ""),
    "asked": ("NEEDS_INFORMATION", ("Waiting for your reply", "بانتظار ردك"), "warning"),
    "all made": ("FINISHED", ("Answered, check it", "تم الرد، للمراجعة"), "info"),
    "none made": ("FINISHED", ("Answered, check it", "تم الرد، للمراجعة"), "info"),
    "sent back": ("IN_REVIEW", ("With your advisor", "لدى مرشدك"), ""),
    "confirmed": ("CLOSED", ("Finished", "انتهى"), "ok"),
    "replaced": ("CLOSED", ("Replaced by a newer one", "حلّ محله طلب أحدث"), ""),
    "withdrawn": ("WITHDRAWN", ("Withdrawn", "مسحوب"), ""),
}


@pytest.mark.parametrize(
    ("language", "of_another"), [("en", "Term 2, 1447"), ("ar", "الفصل 2، 1447")]
)
def test_a_timetable_of_another_term_says_which(language, of_another):
    begin()
    case = tr.sent_request("SP211")
    assert of_another not in read(row_of(see(LIST, language), case))["more"]
    TimetableRequest.objects.filter(pk=case.pk).update(academic_year="1447", term="2")
    assert of_another in read(row_of(see(LIST, language), case))["more"].split(" / ")


@pytest.mark.parametrize("state", STANDS)
def test_where_a_timetable_that_was_sent_stands(state):
    case, _people = request_in(state)
    status, said, colour = STANDS[state]
    assert case.status == status
    for n, language in enumerate(LANGUAGES):
        row = row_of(see(LIST, language), case)
        assert (read(row)["state"], tone(row)) == (said[n], colour)
        # How far it is is told only while somebody works on it.
        open_now = status in {"SUBMITTED", "IN_REVIEW", "NEEDS_INFORMATION", "FORWARDED"}
        assert bool(read(row)["more"]) == open_now, read(row)


def test_every_status_of_a_timetable_is_told():
    assert {status for status, _said, _colour in STANDS.values()} == set(
        TimetableRequest.Status.values
    )


@pytest.mark.parametrize(
    ("status", "colour"),
    [
        ("SUBMITTED", ""),
        ("IN_REVIEW", ""),
        ("NEEDS_INFORMATION", "warning"),
        ("FORWARDED", ""),
        ("ANSWERED", "info"),
        ("CLOSED", "ok"),
        ("WITHDRAWN", ""),
    ],
)
def test_where_feedback_stands(status, colour):
    begin()
    case = feedback(status=status)
    for language in LANGUAGES:
        row = row_of(see(LIST, language), case)
        assert read(row)["state"] == feedback_words.status_label(status, language)
        assert tone(row) == colour


@pytest.mark.parametrize(
    ("status", "said", "colour"),
    [
        ("OPEN", ("Sent", "أُرسل"), ""),
        ("ASSIGNED", ("Being looked at", "قيد المراجعة"), ""),
        ("NEEDS_INFORMATION", ("More information is needed", "مطلوب معلومات إضافية"), "warning"),
        ("RESOLVED", ("Answered", "تم الرد"), "ok"),
        ("CLOSED", ("Closed", "مغلق"), ""),
    ],
)
def test_where_a_question_stands_in_the_list_and_on_its_page(status, said, colour):
    begin()
    case = question(status=status)
    for n, language in enumerate(LANGUAGES):
        row = row_of(see(LIST, language), case)
        assert (read(row)["state"], tone(row)) == (said[n], colour)
        page = see(f"{LIST}{case.reference}/", language)
        assert page.status == 200 and page.said("askedTitle") == said[n]
    assert set(student_asks.QUESTION_STATES) == set(AdvisorEscalation.Status.values)


# ── what a row is about ──────────────────────────────────────────


def test_feedback_is_named_by_its_first_point_that_stands():
    begin()
    gone = timezone.now()
    title = lambda case: read(row_of(see(LIST), case))["what"]  # noqa: E731
    more = lambda case: read(row_of(see(LIST), case))["more"]  # noqa: E731
    first = feedback(about("SP201", withdrawn_at=gone), about("SP202"), {})
    assert (title(first), more(first)) == ("SP202: The time does not suit me", "Points: 2")
    first.status, first.close_reason = "CLOSED", "DUPLICATE"
    first.save()
    # The course it asks for, where a course is missing; the issue alone, where it is about it all.
    missing = {
        "reason_code": "MISSING_COURSE",
        "requested_course_key": "SP212",
        "request_key": "COURSE|SP212",
    }
    assert title(feedback(missing, term="2")) == "SP212: A course I need is missing"
    whole = feedback({}, academic_year="1447", term="1")
    assert (title(whole), more(whole)) == ("Too many days on campus", "Term 1, 1447")
    # All of it withdrawn: what it was about, and no number.
    every = feedback(about("SP201", withdrawn_at=gone), academic_year="1446", status="WITHDRAWN")
    assert (title(every), more(every)) == ("SP201: The time does not suit me", "Term 1, 1446")


@pytest.mark.parametrize(
    ("asked", "shown"),
    [
        (ASKED, ASKED),
        ("  Two\n lines  ", "Two lines"),
        ("x" * 70, "x" * 70),
        ("word " * 30, "word " * 13 + "word…"),
        ("كلمة " * 30, "كلمة " * 13 + "كلمة…"),
        ("<b>bold</b>", "<b>bold</b>"),
    ],
)
def test_a_question_is_named_by_the_students_own_words_cut_at_the_end_of_one(asked, shown):
    begin()
    case = question(asked)
    row = row_of(see(LIST), case)
    assert read(row)["what"] == shown and len(shown) <= student_asks._QUESTION_LENGTH + 1
    # In the direction it was written in.
    assert row.all(class_="asks-what")[0].attrs.get("class") == "asks-what"


def test_a_question_without_its_message_is_named_by_the_note_or_by_its_number():
    begin()
    noted, bare = question(student_note="A note"), question()
    AdvisorMessage.objects.filter(role=AdvisorMessage.ROLE_ASSISTANT).update(in_reply_to=None)
    page = see(LIST)
    assert read(row_of(page, noted))["what"] == "A note"
    assert read(row_of(page, bare))["what"] == bare.reference


# ── the page of a question ───────────────────────────────────────


def talk(page: Screen) -> list[tuple[str, str]]:
    found = []
    for one in page.root.all("li", class_="talk-one"):
        (who,) = one.all("b")
        found.append((who.text(), one.all(class_="talk-words")[0].text().strip()))
    return found


def test_a_question_reads_like_every_other_request():
    begin()
    case = question(
        status="RESOLVED",
        student_note="I am in my final year.",
        resolution_message="Until the tenth week.\nIn the portal.",
        adviser_notes="Between us, a remark of ours",
        assigned_adviser_id="ADV-SECRET",
        resolved_at=timezone.now(),
    )
    page = see(f"{LIST}{case.reference}/")
    assert talk(page) == [
        ("You", ASKED),
        ("You", "I am in my final year."),
        ("Your academic advisor", "Until the tenth week.\nIn the portal."),
    ]
    # The list stays beside it, with this one chosen.
    assert row_of(page, case).attrs["aria-current"] == "page"
    assert page.id("askedConversation").attrs["href"] == f"{ASSISTANT}?c={case.conversation_id}"
    # What staff write among themselves is on no page of a student.
    for secret in ("Between us", "ADV-SECRET", "A summary for the staff", "STUDENT_REQUESTED"):
        assert secret not in page.html, secret


def test_a_note_that_repeats_the_question_is_said_once():
    begin()
    case = question(student_note=f" {ASKED} ")
    assert talk(see(f"{LIST}{case.reference}/")) == [("You", ASKED)]


@pytest.mark.parametrize("language", LANGUAGES)
def test_another_students_question_reads_like_one_that_does_not_exist(language, settings):
    begin()
    theirs = question(sid=sp.OTHER_SID)
    pages = [see(f"{LIST}{ref}/", language) for ref in (theirs.reference, "ADV-2026-99999")]
    for page in pages:
        assert page.status == 404 and page.language == language
        assert page.said("asksGone") == student_asks.text("gone_body", language)
        assert ASKED not in page.html
    mine = question()
    assert see(f"{LIST}{mine.reference}/", language).status == 200
    settings.STUDENT_ADVISOR_V2_ENABLED = False
    assert see(f"{LIST}{mine.reference}/", language).status == 404


# ── what is new ──────────────────────────────────────────────────


def test_what_is_new_is_marked_until_it_is_opened_and_looking_opens_nothing():
    answered, _people = request_in("all made")
    said = feedback(status="IN_REVIEW")
    TimetableFeedback.objects.filter(pk=said.pk).update(last_student_visible_at=timezone.now())
    old = question()
    before = stored()
    for _ in range(2):
        page = see(LIST)
        new = {row.attrs["data-ref"] for row in rows(page) if "data-unread" in row.attrs}
        assert new == {answered.reference, said.reference} and old.reference not in new
        assert page.badge == "2"
        assert read(row_of(page, answered))["what"].startswith("New: ")
    assert stored() == before
    # Shown beside the list, which nobody asked for, it stays new as well.
    assert see(f"{url(answered)}?beside=first").badge == "2"
    assert see(url(answered)).badge == "1"
    assert "data-unread" not in row_of(see(LIST), answered).attrs


# ── what can be asked for ────────────────────────────────────────


def test_each_kind_says_where_it_goes():
    begin()
    page = see(LIST)
    assert offered(page) == {
        "timetable": (PLANNER, "Timetable change", "To your advisor"),
        "feedback": (FEEDBACK, "Timetable feedback", "To your advisor"),
        "question": (ASSISTANT, "Question to my advisor", "Through the virtual assistant"),
    }
    assert [one[1:] for one in offered(see(LIST, "ar")).values()] == [
        ("تعديل الجدول", "إلى مرشدك"),
        ("ملاحظة على الجدول", "إلى مرشدك"),
        ("سؤال إلى المرشد", "عن طريق المساعد الافتراضي"),
    ]
    # An advisor who does not use the site answers nothing: the department does.
    User.objects.filter(username="advisor").update(is_active=False)
    UserScope.objects.exclude(advisor_id="").delete()
    assert {one[2] for one in offered(see(LIST)).values()} == {
        "To the department",
        "Through the virtual assistant",
    }


def test_a_kind_that_cannot_be_asked_for_now_stays_in_its_place_and_says_why():
    begin()
    case = tr.sent_request("SP211")
    assert offered(see(LIST))["timetable"] == (
        "",
        "Timetable change",
        f"{case.reference} is still open",
    )
    press(case, "withdraw")
    assert offered(see(LIST))["timetable"][0] == PLANNER
    # One of a term that is over is in nobody's way.
    later = tr.sent_request("SP211")
    TimetableRequest.objects.filter(pk=later.pk).update(academic_year="1447")
    assert offered(see(LIST))["timetable"][0] == PLANNER
    yesterday = timezone.localdate() - timedelta(days=1)
    registration_day.set_day(real_sections.planned(), yesterday)
    address, _name, why = offered(see(LIST))["timetable"]
    assert not address and "Wednesday 30 December" in why
    for n in range(feedback_service.MAX_LIVE_POINTS):
        if not n:
            full = feedback()
        else:
            TimetableFeedbackPoint.objects.create(
                case=full,
                anchor_kind="TIMETABLE",
                anchor_key="TIMETABLE",
                reason_code="OTHER",
                note=f"{n}",
                seen_fingerprint=f"{n:064d}",
            )
    address, _name, why = offered(see(LIST))["feedback"]
    assert not address and full.reference in why


@pytest.mark.parametrize(
    ("switches", "left"),
    [
        ({"TIMETABLE_REQUESTS_ACCEPTING": False}, {"feedback", "question"}),
        ({"TIMETABLE_REQUESTS_PROGRAMMES": ("ZZZ",)}, {"feedback", "question"}),
        ({"STUDENT_ADVISOR_V2_ENABLED": False}, {"timetable", "feedback"}),
    ],
    ids=lambda value: next(iter(value)) if isinstance(value, dict) else "",
)
def test_a_kind_that_is_not_taken_is_not_offered_and_what_was_sent_stays(settings, switches, left):
    begin()
    sent = [tr.sent_request("SP211"), feedback()]
    for name, value in switches.items():
        setattr(settings, name, value)
    page = see(LIST)
    assert set(offered(page)) == left
    assert {case.reference for case in sent} <= {row.attrs["data-ref"] for row in rows(page)}


@pytest.mark.parametrize(
    "switch",
    [{"TIMETABLE_FEEDBACK_ACCEPTING": False}, {"TIMETABLE_FEEDBACK_PROGRAMMES": ("ZZZ",)}],
    ids=lambda value: next(iter(value)),
)
def test_feedback_that_is_not_taken_now_says_so_in_its_place(settings, switch):
    begin()
    sent = feedback()
    for name, value in switch.items():
        setattr(settings, name, value)
    for language, name in (("en", "Timetable feedback"), ("ar", "ملاحظة على الجدول")):
        page = see(LIST, language)
        why = str(feedback_words.refusal("NOT_ACCEPTING", language))
        assert offered(page)["feedback"] == ("", name, why)
        assert row_of(page, sent)
    settings.TIMETABLE_FEEDBACK_ENABLED = False
    assert set(offered(see(LIST))) == {"timetable", "question"}


def test_without_the_script_the_same_can_be_reached():
    begin()
    case = tr.sent_request("SP211")
    listed = re.search(r'<noscript><ul class="asks-without".*?</noscript>', see(LIST).html, re.S)[0]
    assert re.findall(r'<a href="([^"]+)">', listed) == [FEEDBACK, ASSISTANT]
    assert "<b>Timetable change</b>" in listed and case.reference in listed


# ── nothing yet, and nothing at all ──────────────────────────────


@pytest.mark.parametrize(
    ("language", "title"), [("en", "No requests yet"), ("ar", "لا توجد طلبات بعد")]
)
def test_before_the_first_one_the_page_has_the_button_in_its_middle(language, title):
    begin()
    page = see(LIST, language)
    assert page.status == 200 and not rows(page) and title in page.said("asksNone")
    (button,) = page.root.all(id="newRequest")
    assert button in page.id("asksNone").all("button"), "not in the bar as well"


@pytest.mark.parametrize("language", LANGUAGES)
def test_with_all_of_it_switched_off_there_is_no_list(settings, language):
    begin()
    case = question()
    for name in ("TIMETABLE_REQUESTS", "TIMETABLE_FEEDBACK", "STUDENT_ADVISOR_V2"):
        assert see(LIST, language).status == 200
        setattr(settings, f"{name}_ENABLED", False)
    for address in (LIST, f"{LIST}{case.reference}/"):
        page = see(address, language)
        assert page.status == 404 and page.language == language
        # There is no list to lead back to: only the home page is offered.
        assert [link.attrs["href"] for link in page.root.all("a", class_="btn")] == ["/student/"]
    assert entry(see(reverse("student_home"), language), LIST) is None


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_last_day_stands_over_the_list_where_it_is_on_file(settings, language):
    begin()
    assert see(LIST, language).id("ttrLastDay") is None
    registration_day.set_day(real_sections.planned(), timezone.localdate())
    said = see(LIST, language).said("ttrLastDay")
    assert {"en": "Thursday 31 December", "ar": "الخميس 31 ديسمبر"}[language] in said
    # It is about timetables that are sent, and of no use to anything else.
    tr.switch_on(settings, TIMETABLE_REQUESTS_ENABLED=False)
    assert see(LIST, language).id("ttrLastDay") is None


@pytest.mark.parametrize(
    ("name", "switch"),
    [
        ("student_timetable_request_list", "TIMETABLE_REQUESTS_ENABLED"),
        ("student_timetable_feedback_list", "TIMETABLE_FEEDBACK_ENABLED"),
    ],
)
def test_the_lists_there_used_to_be_lead_here(settings, name, switch):
    begin()
    client = sp.student_client()
    answer = client.get(reverse(name))
    assert (answer.status_code, answer["Location"]) == (302, LIST)
    setattr(settings, switch, False)
    assert client.get(reverse(name)).status_code == 404


def test_only_a_student_with_a_record_gets_in():
    people = begin()
    case = question()
    unlinked = sp.student_client(sp.OTHER_SID)
    UserScope.objects.filter(user__username=str(sp.OTHER_SID)).update(student_id=None)
    for address in (LIST, f"{LIST}{case.reference}/"):
        answer = Client().get(address)
        assert answer.status_code == 302
        assert answer["Location"].startswith(reverse("student_login"))
        answer = tr.client_of(people.advisor).get(address)
        assert (answer.status_code, answer["Location"]) == (302, reverse("dashboard"))
        assert unlinked.get(address).status_code == 409
        mine = sp.student_client().get(address)
        assert mine.status_code == 200 and "no-store" in mine["Cache-Control"]
        assert sp.student_client().post(address).status_code == 405


# ── a letter of a service ────────────────────────────────────────


def _letters(monkeypatch) -> tuple[Callable[[str, str], Screen], Any]:
    """A department that gives training letters, and a student of it who asked for one."""
    training_kit.ready()
    training_kit.student()
    case = training_kit.send(**training_kit.named())

    def look(address: str, language: str = "en") -> Screen:
        return Screen(training_kit.student_client(language=language).get(address))

    return look, case


def test_a_letter_stands_among_the_rest_and_can_be_asked_for_here(settings, monkeypatch):
    settings.EXTENSIONS_ENABLED = True
    look, case = _letters(monkeypatch)
    page = look(LIST)
    row = row_of(page, case)
    said = read(row)
    assert said["kind"] == "Training letter" and said["state"]
    assert "Example IT Co." in said["what"] and row.attrs["href"] == "/student/training/"
    # Its page is the service's own: it does not stand beside the list.
    assert "data-shown-here" not in row.attrs
    assert offered(page)["training"] == (
        "/student/training/",
        "Training letter",
        "To the department",
    )
    # And its page is one of these in the menu, which has one entry for them all.
    for address in (LIST, "/student/training/"):
        opened = look(address)
        assert lit(opened) == [LIST], address
        assert entry(opened, "/student/training/") is None
    settings.EXTENSIONS_ENABLED = False
    page = look(LIST)
    assert "training" not in offered(page) and not rows(page)


def test_a_letter_alone_is_enough_for_the_list(settings, monkeypatch):
    settings.EXTENSIONS_ENABLED = True
    for name in ("TIMETABLE_REQUESTS", "TIMETABLE_FEEDBACK", "STUDENT_ADVISOR_V2"):
        setattr(settings, f"{name}_ENABLED", False)
    look, case = _letters(monkeypatch)
    assert [row.attrs["data-ref"] for row in rows(look(LIST))] == [case.reference]


# ── what it costs ────────────────────────────────────────────────


def test_it_costs_the_same_for_one_of_each_and_for_several():
    people = begin()
    client = sp.student_client()

    def asked() -> int:
        see(LIST, client=client)
        with CaptureQueriesContext(connection) as queries:
            assert see(LIST, client=client).status == 200
        return len(queries)

    def one_of_each(year: str) -> TimetableRequest:
        RateLimitBucket.objects.all().delete()
        case = tr.sent_request("SP211")
        feedback(about("SP201"), {}, academic_year=year)
        question()
        TimetableRequest.objects.filter(pk=case.pk).update(academic_year=year)
        return case

    one_of_each("1439")
    one = asked()
    # Opened, worked on, asked about, passed on and answered: each tells more than one just sent.
    seen = lambda case: staff_service.record_view(tr.staff(people.advisor), case)  # noqa: E731
    steps = (seen, *(STATES[name].reach for name in ("reviewed", "asked", "forwarded", "all made")))
    for n, step in enumerate(steps):
        case = one_of_each(str(1440 + n))
        step(case) if step is seen else step(case, people)
    assert len(rows(see(LIST, client=client))) == 18
    assert asked() == one


# ── the entry in the menu ────────────────────────────────────────


def entry(screen: Screen, address: str) -> Node | None:
    found = screen.id("appSidebar").all("a", href=address, class_="nav-link")
    assert len(found) < 2
    return found[0] if found else None


def lit(screen: Screen) -> list[str]:
    """The entries of the menu that say "you are here"."""
    marked = screen.id("appSidebar").all("a", class_="active")
    assert {link.attrs.get("aria-current") for link in marked} <= {"page"}
    return [str(link.attrs["href"]) for link in marked]


def at_the_foot(screen: Screen) -> list[tuple[str, bool]]:
    """The places at the foot of a phone, and which is the one the student is on."""
    links = screen.id("tabBar").all("a", class_="tab-to")
    return [(str(link.attrs["href"]), link.attrs.get("aria-current") == "page") for link in links]


def test_a_page_that_is_only_in_the_menu_is_found_under_more(settings):
    begin()
    under_more = [reverse("student_graduation"), reverse("student_advisor")]

    def marked(path: str) -> list[str]:
        """What at the foot of a phone says "you are here"."""
        foot = see(path, "en").id("tabBar")
        found = [*foot.all("a", class_="tab-to"), *foot.all("button", class_="tab-to")]
        return [one.text().split()[0] for one in found if one.attrs.get("aria-current")]

    assert [marked(path) for path in under_more] == [["More"], ["More"]]
    assert marked(reverse("student_home")) == ["Record"]
    assert marked(LIST) == ["Requests"]
    # Where nothing can be asked for, the graduation has a place of its own.
    settings.TIMETABLE_REQUESTS_ENABLED = settings.TIMETABLE_FEEDBACK_ENABLED = False
    settings.EXTENSIONS_ENABLED = settings.STUDENT_ADVISOR_V2_ENABLED = False
    assert marked(reverse("student_graduation")) == ["Graduation"]


@pytest.mark.parametrize(
    ("language", "name", "new"), [("en", "My requests", "(New: 2)"), ("ar", "طلباتي", "(جديد: 2)")]
)
def test_the_menu_leads_there_from_the_first_day_and_says_what_is_new(language, name, new):
    people = begin()
    home = reverse("student_home")
    page = see(home, language)
    assert entry(page, LIST).text().split() == name.split(), "there before anything was sent"
    assert see(LIST, language).root.all("h1")[0].text().strip() == name
    case = tr.sent_request("SP211")
    tr.finish(case, people.advisor, SP211="DONE")
    said = feedback(status="ANSWERED")
    TimetableFeedback.objects.filter(pk=said.pk).update(last_student_visible_at=timezone.now())
    page = see(home, language)
    assert " ".join(entry(page, LIST).text().split()) == f"{name} 2 {new}"
    (tab,) = page.id("tabBar").all("a", href=LIST)
    assert " ".join(tab.text().split()).endswith(f"2 {new}")
    # Opened, it is not new any more.
    assert see(url(case), language).badge == "1"


def test_the_menu_marks_the_page_that_is_open():
    begin()
    case, asked, said = tr.sent_request("SP211"), question(), feedback()
    inside = (
        LIST,
        url(case),
        url(case, "withdraw"),
        f"{LIST}{asked.reference}/",
        f"/student/timetable-feedback/{said.reference}/",
        FEEDBACK,
    )
    for address in inside:
        page = see(address)
        assert lit(page) == [LIST], address
        assert [href for href, here in at_the_foot(page) if here] == [LIST], address
    home = see(reverse("student_home"))
    assert LIST not in lit(home)
    assert at_the_foot(home) == [
        ("/student/", True),
        ("/student/courses/", False),
        (PLANNER, False),
        (LIST, False),
    ]


def test_no_member_of_staff_has_it_in_their_menu():
    people = begin()
    for user in (people.advisor, people.department, people.admin):
        page = see("/", client=tr.client_of(user))
        assert page.status == 200 and entry(page, LIST) is None, user


# ── the words ────────────────────────────────────────────────────


@pytest.mark.parametrize("key", student_asks.WORDS)
def test_each_word_is_in_both_languages_and_keeps_the_portals_rules(key):
    english, arabic = student_asks.WORDS[key]
    assert english.strip() and not ARABIC_LETTER.search(english)
    assert ARABIC_LETTER.search(arabic) or key == "about_course"
    assert _placeholders(english) == _placeholders(arabic)
    assert not GENDERED_IMPERATIVE.search(arabic)
    for phrase in BANNED:
        assert phrase not in english and phrase not in arabic


def test_every_word_of_the_list_is_said_somewhere():
    """A word nobody says any more is taken out of the deck."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "core"
    files = [
        *root.glob("*.py"),
        *root.glob("services/*.py"),
        *root.glob("templates/core/**/*.html"),
    ]
    written = "\n".join(path.read_text(encoding="utf-8") for path in files)
    deck = written.split("WORDS: Mapping[str, Words] = {", 1)[1].split("\n}\n", 1)[0]
    rest = written.replace(deck, "")
    for key in student_asks.WORDS:
        assert re.search(rf"[\"'.]{key}\b", rest) or key in {"timetable", "feedback"}, key


@pytest.mark.parametrize(
    ("typed", "kept"),
    [("one\r\ntwo\rthree\nfour", "one\ntwo\nthree\nfour"), (None, ""), ("", "")],
)
def test_a_line_break_counts_as_one_character(typed, kept):
    assert typed_text(typed) == kept
