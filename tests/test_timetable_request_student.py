"""The student's side of a timetable request, and the state machine both sides share.

Covers `core.services.timetable_request` after sending: which action is taken in which status
and with which refusal, that a refusal writes nothing, a button pressed twice, answers that
changed under an open page, who a reply and a reopening go back to, the limits (the window, the
five messages, the ten writes an hour, the text), the claim, what the student is told and when,
what is unread, and the week after the answers. The staff side is driven only through
`core.services.timetable_request_staff`, to reach the states.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from django.utils import timezone

from core.models import Student, TimetableRequest
from core.services import timetable_request as requests
from core.services import timetable_request_copy as copy
from core.services import timetable_request_facts as facts
from core.services import timetable_request_page as page
from core.services import timetable_request_staff as staff_service
from core.services import timetable_request_where as where
from tests import student_planner_support as sp
from tests import timetable_request_support as support

pytestmark = pytest.mark.django_db

S = TimetableRequest.Status
WORDS = "Something the student writes."
WITH_WORDS = ("reply", "follow_up", "reopen")
ACTIONS = ("withdraw", "reply", "follow_up", "confirm", "reopen")
#: What the student says of the answers names the page that showed them.
OF_THE_ANSWERS = ("confirm", "reopen")


@pytest.fixture(autouse=True)
def people(settings, monkeypatch) -> SimpleNamespace:
    support.switch_on(settings)
    support.moving_clock(monkeypatch)
    sp.build_world()
    return support.make_people()


# ── helpers ──────────────────────────────────────────────────────


def act(action: str, case: TimetableRequest, *, sid: int = sp.SID, **more: Any) -> None:
    """One action by the student, as the page asks for it."""
    if action in WITH_WORDS:
        more.setdefault("body", WORDS)
    if action in OF_THE_ANSWERS:
        more.setdefault("version", case.version)
    reference = more.pop("reference", case.reference)
    getattr(requests, action)(student_id=sid, reference=reference, **more)
    case.refresh_from_db()


def staff_does(action: str, case: TimetableRequest, user: Any, *, now=None, **more: Any) -> None:
    """One action by staff on the request as it is now. Marks are given as course="ANSWER"."""
    case.refresh_from_db()
    given: dict[str, Any] = {"version": case.version, "now": now}
    given |= {key: more.pop(key) for key in ("message", "note") if key in more}
    if action != "change_answers":
        given["marks"] = support.marks(case, **more)
    getattr(staff_service, action)(support.staff(user), case.reference, **given)
    case.refresh_from_db()


def ask(case: TimetableRequest, user: Any, **more: Any) -> None:
    staff_does("ask", case, user, message="Which section do you prefer?", **more)


def forward(case: TimetableRequest, user: Any, **more: Any) -> None:
    staff_does("forward", case, user, note="Between staff only.", **more)


def case_in(status: str, people: SimpleNamespace) -> TimetableRequest:
    """A request for SP211 brought to ``status`` by the real services, with nothing DONE
    unless it was finished."""
    case = support.sent_request("SP211")
    if status == S.IN_REVIEW:
        staff_does("save", case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    elif status == S.NEEDS_INFORMATION:
        ask(case, people.advisor)
    elif status == S.FORWARDED:
        forward(case, people.advisor)
    elif status in (S.FINISHED, S.CLOSED):
        support.finish(case, people.advisor, SP211="DONE")
        if status == S.CLOSED:
            act("confirm", case)
    elif status == S.WITHDRAWN:
        act("withdraw", case)
    assert case.status == status
    return case


def refused(call: Callable[[], Any]) -> tuple[str, int]:
    with pytest.raises(requests.WorkflowRefused) as caught:
        call()
    return caught.value.code, caught.value.status


def everything() -> list[list[dict[str, Any]]]:
    """Every row of every request, to show that a refusal wrote nothing."""
    return [
        list(TimetableRequest.objects.order_by("pk").values()),
        *(
            list(model.objects.order_by("pk").values())
            for model in (
                requests.TimetableRequestChange,
                requests.TimetableRequestMessage,
                requests.TimetableRequestEvent,
            )
        ),
    ]


def assert_refused(action: str, case: TimetableRequest, code: str, **more: Any) -> None:
    """The action is refused with ``code``, `student_refusal` says so first, nothing is written."""
    case.refresh_from_db()
    before = everything()
    foreseen = requests.student_refusal(case, action, now=more.get("now"))
    assert foreseen is not None and (foreseen.code, foreseen.status) == (code, 409)
    assert refused(lambda: act(action, case, **more)) == (code, 409)
    assert everything() == before


def assert_taken(action: str, case: TimetableRequest, **more: Any) -> None:
    case.refresh_from_db()
    assert requests.student_refusal(case, action, now=more.get("now")) is None
    act(action, case, **more)


def reads(case: TimetableRequest) -> dict[str, Any]:
    """Everything the student's pages can draw from a request, in both languages."""
    case.refresh_from_db()
    changes = list(case.changes.all())
    stand = where.stand_of(case)
    return {
        "words": [
            (
                copy.headline(case, changes, language, stand=stand),
                facts.facts(case, changes, stand, language, this_term=True),
                copy.check_question(changes, language),
                page.told_rows(changes, language),
                [copy.answer_label(c, language) for c in changes],
            )
            for language in ("en", "ar")
        ],
        **told(case),
    }


def told(case: TimetableRequest) -> dict[str, Any]:
    """The part of it that no status decides."""
    case.refresh_from_db()
    changes = list(case.changes.all())
    return {
        "told": [(c.course_code, c.told_answer, c.told_reason) for c in changes],
        "week": requests.week_after(case, changes),
        "unread": (requests.has_unread(case), requests.unread_count(case.student_id)),
        "messages": list(
            case.messages.filter(audience="STUDENT_VISIBLE").values_list("body", flat=True)
        ),
    }


def week_of(case: TimetableRequest) -> tuple[dict[str, str], set[tuple[str, str, str]]]:
    """The week after the answers: each course's section, and each class."""
    week = requests.week_after(case, case.changes.all())
    sections = {course["code"]: course["section"] for course in week["courses"]}
    classes = [(m["code"], m["day"], m["start"]) for m in week["meetings"]]
    assert len(sections) == len(week["courses"]) and len(set(classes)) == len(classes)
    return sections, set(classes)


def classes_of(*sections: tuple[str, str]) -> set[tuple[str, str, str]]:
    return {(code, day, at) for code, m in sections for day, at, _ in sp.SECTIONS[code, m][0]}


# ── every action in every status ─────────────────────────────────

#: Done already: answered as when it was done, and nothing is written.
AGAIN = "AGAIN"
#: What each action does in each status: the status it leads to, or the refusal.
TABLE: dict[str, dict[str, str]] = {
    "withdraw": {
        S.SUBMITTED: S.WITHDRAWN,
        S.IN_REVIEW: "ALREADY_STARTED",
        S.NEEDS_INFORMATION: S.WITHDRAWN,
        S.FORWARDED: "ALREADY_STARTED",
        S.WITHDRAWN: AGAIN,
    },
    "reply": {S.NEEDS_INFORMATION: S.IN_REVIEW},
    "follow_up": {status: status for status in (S.SUBMITTED, S.IN_REVIEW, S.FORWARDED)},
    "confirm": {S.FINISHED: S.CLOSED, S.CLOSED: AGAIN},
    "reopen": {S.FINISHED: S.IN_REVIEW},
}
EVENTS = {
    "withdraw": "WITHDRAWN",
    "reply": "STUDENT_REPLY",
    "follow_up": "STUDENT_FOLLOWUP",
    "confirm": "CONFIRMED",
    "reopen": "REOPENED",
}


@pytest.mark.parametrize("status", S.values)
@pytest.mark.parametrize("action", ACTIONS)
def test_each_action_is_taken_or_refused_by_the_status_alone(people, action, status):
    case = case_in(status, people)
    result = TABLE[action].get(status, "NOT_ALLOWED")
    if result == AGAIN:
        before = everything()
        act(action, case)
        assert everything() == before
        # It is taken, and still no page offers it.
        assert requests.student_refusal(case, action) is not None
        return
    if result not in S.values:
        assert_refused(action, case, result)
        return

    version, events, messages = case.version, case.events.count(), case.messages.count()
    assert_taken(action, case)
    assert (case.status, case.version) == (result, version + 1)
    assert case.events.count() == events + 1
    event = case.events.get(kind=EVENTS[action])
    moved = (status, result) if result != status else ("", "")
    assert (event.from_value, event.to_value, event.actor) == (*moved, None)
    assert case.messages.count() == messages + (action in WITH_WORDS)
    if action in WITH_WORDS:
        message = case.messages.get(pk=event.message_id)
        assert (message.body, message.author_kind) == (WORDS, "STUDENT")
        assert message.audience == "STUDENT_VISIBLE"


def test_the_moves_are_these_and_no_others():
    def moves(actor: str) -> dict[str, set[str]]:
        return {a: {b for b in S.values if requests.may_move(actor, a, b)} for a in S.values}

    assert moves(requests.STUDENT) == {
        "SUBMITTED": {"WITHDRAWN"},
        "IN_REVIEW": set(),
        "NEEDS_INFORMATION": {"IN_REVIEW", "FORWARDED", "WITHDRAWN"},
        "FORWARDED": set(),
        "FINISHED": {"CLOSED", "IN_REVIEW"},
        "CLOSED": set(),
        "WITHDRAWN": set(),
    }
    assert moves(requests.STAFF) == {
        "SUBMITTED": {"IN_REVIEW", "NEEDS_INFORMATION", "FORWARDED", "FINISHED"},
        "IN_REVIEW": {"NEEDS_INFORMATION", "FORWARDED", "FINISHED"},
        "NEEDS_INFORMATION": {"FORWARDED", "FINISHED"},
        "FORWARDED": {"IN_REVIEW", "NEEDS_INFORMATION", "FINISHED"},
        "FINISHED": {"IN_REVIEW"},
        "CLOSED": set(),
        "WITHDRAWN": set(),
    }


# ── a button pressed twice ───────────────────────────────────────


@pytest.mark.parametrize("action", ACTIONS)
def test_a_second_press_is_answered_like_the_first_and_writes_nothing(people, action):
    """A double click posts the form twice, and both name the page as it was. Only the second
    answer is read, so it must not say that nothing was done."""
    case = case_in(next(iter(TABLE[action])), people)
    shown = {"version": case.version} if action in OF_THE_ANSWERS else {}
    act(action, case, **shown)
    before = everything()
    act(action, case, **shown)
    assert everything() == before


def test_a_second_press_is_known_by_what_was_written_last(people):
    """What they wrote before that is an answer to an earlier question."""
    case = case_in(S.NEEDS_INFORMATION, people)
    act("reply", case, body="Section M1.")
    ask(case, people.advisor)
    act("reply", case, body="Section M2.")
    before = everything()
    act("reply", case, body="Section M2.")
    assert everything() == before
    assert_refused("reply", case, "NOT_ALLOWED", body="Section M1.")


@pytest.mark.parametrize("action", WITH_WORDS)
def test_other_words_are_not_the_same_press(people, action):
    case = case_in(next(iter(TABLE[action])), people)
    act(action, case)
    if action == "follow_up":
        act(action, case, body="Something else.")
        assert case.messages.count() == 2
    else:
        assert_refused(action, case, "NOT_ALLOWED", body="Something else.")


def test_the_same_words_a_minute_later_are_another_message(people):
    case, now = case_in(S.SUBMITTED, people), timezone.now()
    for seconds, messages in ((0, 1), (60, 1), (61, 2)):
        act("follow_up", case, now=now + timedelta(seconds=seconds))
        assert case.messages.count() == messages


@pytest.mark.parametrize("action", ["reply", "reopen"])
def test_the_same_words_to_a_new_question_or_answer_are_said_anew(people, action):
    case = case_in(next(iter(TABLE[action])), people)
    act(action, case)
    if action == "reply":
        ask(case, people.advisor)
    else:
        support.finish(case, people.advisor, SP211="DONE")
    mine = case.messages.filter(author_kind="STUDENT")
    before = mine.count()
    assert_taken(action, case)
    assert mine.count() == before + 1


@pytest.mark.parametrize("action", ["reply", "reopen"])
def test_words_repeated_to_what_staff_said_since_are_not_called_sent(people, action):
    """The page they were pressed on is out of date, and they were not put down."""
    case = case_in(next(iter(TABLE[action])), people)
    act(action, case)
    if action == "reply":
        # Asked something else, and finished without waiting for the answer.
        ask(case, people.advisor)
    support.finish(case, people.advisor, SP211="DONE")
    if action == "reopen":
        staff_does("change_answers", case, people.advisor)
    assert_refused(action, case, "NOT_ALLOWED")


def test_a_problem_said_again_of_a_request_confirmed_since_is_not_being_looked_at(people):
    """An old page, its words still in the box, after the request came back and was confirmed."""
    case = case_in(S.FINISHED, people)
    shown = case.version
    act("reopen", case)
    support.finish(case, people.advisor, SP211="DONE")
    act("confirm", case)
    assert_refused("reopen", case, "NOT_ALLOWED", version=shown)


def test_the_words_of_a_reply_can_be_said_once_more_as_a_message(people):
    case = case_in(S.NEEDS_INFORMATION, people)
    act("reply", case)
    act("follow_up", case)
    assert case.messages.filter(author_kind="STUDENT").count() == 2


def test_a_request_closed_by_a_newer_one_was_not_confirmed(people):
    case = case_in(S.FINISHED, people)
    support.sent_request("SP211")
    assert_refused("confirm", case, "NOT_ALLOWED")


# ── the answers the page showed ──────────────────────────────────


@pytest.mark.parametrize("action", OF_THE_ANSWERS)
def test_nothing_is_said_of_answers_that_changed_since_the_page_showed_them(people, action):
    """The advisor corrects an answer while the page with the old one stands open."""
    case = case_in(S.FINISHED, people)
    shown = case.version
    staff_does("change_answers", case, people.advisor)
    support.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    before = everything()
    assert refused(lambda: act(action, case, version=shown)) == ("ANSWERS_CHANGED", 409)
    assert everything() == before
    assert_taken(action, case)


@pytest.mark.parametrize("version", [None, "", "one", "1.0", -1, "9" * 5000])
@pytest.mark.parametrize("action", OF_THE_ANSWERS)
def test_a_press_that_does_not_name_the_page_it_was_made_on_is_not_taken(people, action, version):
    case = case_in(S.FINISHED, people)
    before = everything()
    assert refused(lambda: act(action, case, version=version)) == ("ANSWERS_CHANGED", 409)
    assert everything() == before


# ── withdrawing ──────────────────────────────────────────────────


def test_a_request_with_a_change_already_made_cannot_be_withdrawn(people):
    case = support.sent_request("SP211")
    ask(case, people.advisor, SP211="DONE")
    assert_refused("withdraw", case, "ALREADY_STARTED")


@pytest.mark.parametrize("mark", ["", "NOT_POSSIBLE:FULL"])
def test_a_done_mark_taken_back_no_longer_stops_a_withdrawal(people, mark):
    case = support.sent_request("SP211")
    ask(case, people.advisor, SP211="DONE")
    staff_does("save", case, people.advisor, SP211=mark)
    assert_taken("withdraw", case)


def test_a_withdrawn_request_makes_room_for_another(people):
    first = case_in(S.WITHDRAWN, people)
    second = support.sent_request("SP211")
    assert requests.open_request(sp.SID, sp.YEAR, sp.TERM) == second
    act("withdraw", second)
    assert requests.open_request(sp.SID, sp.YEAR, sp.TERM) is None
    assert requests.latest_request(sp.SID, sp.YEAR, sp.TERM) == second != first
    assert requests.latest_request(sp.SID, sp.YEAR, "2") is None


# ── whose request it is ──────────────────────────────────────────


@pytest.mark.parametrize("action", ACTIONS)
def test_another_students_request_is_not_found(people, action):
    status = next(s for s, result in TABLE[action].items() if result in S.values)
    case = case_in(status, people)
    before = everything()
    assert refused(lambda: act(action, case, sid=sp.OTHER_SID)) == ("CASE_NOT_FOUND", 404)
    assert everything() == before


@pytest.mark.parametrize(
    ("typed", "read"),
    [
        ("TTR-2026-00012", "TTR-2026-00012"),
        ("  ttr-2026-00012 ", "TTR-2026-00012"),
        ("TTR-2026-123456", "TTR-2026-123456"),
        ("TF-2026-00012", ""),
        ("TTR-26-00012", ""),
        ("TTR-2026-", ""),
        ("TTR-2026-00012-1", ""),
        ("TTR-2026-0001\N{ARABIC-INDIC DIGIT TWO}", ""),
        ("TTR-2026-0001\0", ""),
        ("", ""),
        (None, ""),
        (12, ""),
    ],
)
def test_a_reference_is_read_as_typed_or_not_at_all(typed, read):
    assert requests.request_reference(typed) == read


def test_a_reference_that_cannot_be_one_is_not_found(people):
    case = case_in(S.SUBMITTED, people)
    assert refused(lambda: act("withdraw", case, reference="x")) == ("CASE_NOT_FOUND", 404)
    act("withdraw", case, reference=f" {case.reference.lower()} ")
    assert case.status == S.WITHDRAWN


# ── a reply goes on where the request is ─────────────────────────


def test_a_reply_to_the_department_goes_back_to_the_department(people):
    case = case_in(S.FORWARDED, people)
    ask(case, people.department)
    act("reply", case)
    assert case.status == S.FORWARDED
    assert case in staff_service.in_tab(support.staff(people.department), "action")
    assert case not in staff_service.in_tab(support.staff(people.advisor), "action")


def test_what_the_advisor_asks_of_a_request_they_passed_on_is_answered_to_them(people):
    """Asking takes it back, or the answer would wait on a department that did not ask."""
    case = case_in(S.FORWARDED, people)
    ask(case, people.advisor)
    act("reply", case)
    assert (case.status, case.forwarded_at) == (S.IN_REVIEW, None)
    assert case in staff_service.in_tab(support.staff(people.advisor), "action")
    assert case not in staff_service.in_tab(support.staff(people.department), "action")


def test_a_reply_after_the_department_gave_it_back_goes_to_the_advisor(people):
    case = case_in(S.FORWARDED, people)
    staff_does("give_back", case, people.department, note="A seat was opened.")
    ask(case, people.advisor)
    act("reply", case)
    assert case.status == S.IN_REVIEW
    assert case in staff_service.in_tab(support.staff(people.advisor), "action")


def test_a_question_asked_after_the_department_finished_is_the_advisors(people):
    case = case_in(S.FORWARDED, people)
    support.finish(case, people.department, SP211="DONE")
    staff_does("change_answers", case, people.advisor)
    ask(case, people.advisor)
    act("reply", case)
    assert case.status == S.IN_REVIEW


# ── "still a problem" ────────────────────────────────────────────


def advisors_list(people: SimpleNamespace) -> list[TimetableRequest]:
    return list(staff_service.in_tab(support.staff(people.advisor), "action"))


@pytest.mark.parametrize("finisher", ["advisor", "department"])
def test_a_reopened_request_goes_to_the_top_of_the_advisors_list(people, finisher):
    Student.objects.filter(student_id=sp.OTHER_SID).update(advisor_id=support.ADVISOR)
    older = support.sent_request("SP211", sid=sp.OTHER_SID)
    case = case_in(S.FORWARDED, people)
    support.finish(case, getattr(people, finisher), SP211="DONE")
    reference = case.reference
    act("reopen", case)
    assert (case.reference, case.status, case.forwarded_at) == (reference, S.IN_REVIEW, None)
    assert advisors_list(people) == [case, older]
    assert case not in staff_service.in_tab(support.staff(people.department), "action")


def test_a_reopened_request_is_never_still_with_the_department(people):
    """Finishing clears it already, so only a row changed by hand can show that reopening does."""
    case = case_in(S.FINISHED, people)
    TimetableRequest.objects.filter(pk=case.pk).update(forwarded_at=case.finished_at)
    act("reopen", case)
    assert case.forwarded_at is None


def test_what_the_department_answered_by_itself_is_the_advisors_when_reopened(people):
    case = support.sent_request("SP211")
    support.finish(case, people.department, SP211="DONE")
    act("reopen", case)
    assert advisors_list(people) == [case]


def test_an_answer_can_be_said_to_be_wrong_until_the_last_second_of_the_window(people):
    case = case_in(S.FINISHED, people)
    last = case.finished_at + timedelta(days=14)
    assert requests.reopen_until(case) == last
    assert_refused("reopen", case, "REOPEN_WINDOW_PASSED", now=last + timedelta(seconds=1))
    assert_taken("reopen", case, now=last)


def test_the_window_is_the_one_in_the_settings(people, settings):
    case = case_in(S.FINISHED, people)
    settings.TIMETABLE_REQUESTS_REOPEN_DAYS = 3
    assert requests.reopen_until(case) == case.finished_at + timedelta(days=3)


def test_corrected_answers_open_a_window_of_their_own(people):
    case = case_in(S.FINISHED, people)
    later = case.finished_at + timedelta(days=10)
    staff_does("change_answers", case, people.advisor, now=later)
    staff_does("finish", case, people.advisor, now=later, SP211="NOT_POSSIBLE:FULL")
    assert_taken("reopen", case, now=later + timedelta(days=14))


def test_a_confirmation_is_taken_after_the_window(people):
    case = case_in(S.FINISHED, people)
    assert_taken("confirm", case, now=case.finished_at + timedelta(days=60))


def test_a_finished_request_stays_finished_while_another_is_open(people):
    """Sending closes a finished request, so only a row put there by hand can show this."""
    case = case_in(S.FINISHED, people)
    TimetableRequest.objects.create(
        student_id=sp.SID, academic_year=sp.YEAR, term=sp.TERM, held_kind="REGISTERED"
    )
    assert_refused("reopen", case, "NOT_ALLOWED")


# ── the limits ───────────────────────────────────────────────────


def test_five_messages_may_be_added_unasked_and_replies_are_not_among_them(people):
    case = support.sent_request("SP211", note="A note sent with it is not one of the five.")
    ask(case, people.advisor)
    act("reply", case)
    for n in range(5):
        assert_taken("follow_up", case, body=f"Message {n}")
    assert_refused("follow_up", case, "TOO_MANY_FOLLOW_UPS")
    ask(case, people.advisor)
    assert_taken("reply", case)


def test_ten_writes_an_hour_and_the_next_is_refused_whatever_it_is(people):
    case = support.sent_request("SP211")
    start = timezone.now()
    for minute in range(10):
        ask(case, people.advisor)
        act("reply", case, now=start + timedelta(minutes=minute))
    ask(case, people.advisor)
    before = everything()
    for action in ACTIONS:
        with pytest.raises(requests.RequestRefused) as caught:
            act(action, case, now=start + timedelta(minutes=59))
        assert (caught.value.code, caught.value.status) == ("RATE_LIMITED", 429)
        assert caught.value.retry_after >= 60
    assert everything() == before
    act("reply", case, now=start + timedelta(hours=1))
    assert case.status == S.IN_REVIEW


def test_one_students_writes_do_not_use_up_anothers(people):
    mine, theirs = support.sent_request("SP211"), support.sent_request("SP211", sid=sp.OTHER_SID)
    for _ in range(10):
        ask(mine, people.advisor)
        act("reply", mine)
    act("follow_up", theirs, sid=sp.OTHER_SID)
    assert theirs.messages.count() == 1


@pytest.mark.parametrize("action", WITH_WORDS)
@pytest.mark.parametrize(
    ("body", "code"),
    [
        (None, "BODY_REQUIRED"),
        (" \n\t ", "BODY_REQUIRED"),
        ("\N{ZERO WIDTH SPACE}\N{RIGHT-TO-LEFT MARK}", "BODY_REQUIRED"),
        ("x" * 1001, "BODY_TOO_LONG"),
        ("a\0b", "BODY_INVALID"),
        ("a\ud800b", "BODY_INVALID"),
    ],
    ids=["none", "spaces", "invisible", "too long", "nul", "lone surrogate"],
)
def test_text_that_says_nothing_or_cannot_be_kept_is_refused(people, action, body, code):
    status = next(iter(TABLE[action]))
    case = case_in(status, people)
    before = everything()
    assert refused(lambda: act(action, case, body=body)) == (code, 400)
    assert everything() == before


def test_a_text_of_exactly_a_thousand_characters_is_kept_without_the_spaces_around_it(people):
    case = case_in(S.SUBMITTED, people)
    act("follow_up", case, body=f"  {'x' * 1000}\n")
    assert case.messages.get().body == "x" * 1000


# ── the claim ────────────────────────────────────────────────────


@pytest.mark.parametrize("behind", ["version", "status", "scope"])
def test_a_claim_on_a_request_that_is_not_as_it_was_read_writes_nothing(people, behind):
    case = case_in(S.SUBMITTED, people)
    scope = TimetableRequest.objects.filter(student_id=sp.SID)
    if behind == "version":
        act("follow_up", TimetableRequest.objects.get(pk=case.pk))
    elif behind == "status":
        # Never by a service, which moves the version too: the status is checked on its own.
        TimetableRequest.objects.filter(pk=case.pk).update(status=S.IN_REVIEW)
    else:
        scope = TimetableRequest.objects.filter(student_id=sp.OTHER_SID)
    before = everything()

    def claim() -> None:
        requests.claim(
            scope, case, actor=requests.STUDENT, now=timezone.now(), to_status=S.WITHDRAWN
        )

    assert refused(claim) == ("CASE_CHANGED", 409)
    assert everything() == before


def test_a_claim_makes_only_the_moves_in_the_table(django_assert_num_queries):
    """Each action asks its own rule first; any other move is refused here all the same."""
    others = [
        (actor, before, after)
        for actor, moves in requests.MOVES.items()
        for before in S.values
        for after in S.values
        if after not in moves[before]
    ]
    assert len(others) > 70
    with django_assert_num_queries(0):
        for actor, before, after in others:
            with pytest.raises(requests.WorkflowRefused) as caught:
                requests.claim(
                    TimetableRequest.objects.all(),
                    TimetableRequest(status=before),
                    actor=actor,
                    now=timezone.now(),
                    to_status=after,
                    **({"close_reason": "CONFIRMED"} if after == S.CLOSED else {}),
                )
            assert caught.value.code == "NOT_ALLOWED", (actor, before, after)


@pytest.mark.parametrize("action", TABLE)
def test_each_action_is_dated_as_the_last_thing_the_student_did(people, action):
    """What tells the advisor that the student wrote after them."""
    case = case_in(next(iter(TABLE[action])), people)
    TimetableRequest.objects.update(last_student_activity_at=None)
    act(action, case)
    assert case.last_student_activity_at == case.updated_at


@pytest.mark.parametrize(
    ("to_status", "reason"),
    [(S.CLOSED, ""), (S.IN_REVIEW, "CONFIRMED"), (None, "CONFIRMED")],
)
def test_a_close_reason_is_given_exactly_with_closed(people, to_status, reason):
    case = case_in(S.FINISHED, people)
    before = everything()
    with pytest.raises(ValueError):
        requests.claim(
            TimetableRequest.objects.all(),
            case,
            actor=requests.STUDENT,
            now=timezone.now(),
            to_status=to_status,
            close_reason=reason,
        )
    assert everything() == before


def test_a_confirmed_request_and_a_replaced_one_say_why_they_closed(people):
    confirmed = case_in(S.CLOSED, people)
    assert (confirmed.close_reason, confirmed.closed_at is not None) == ("CONFIRMED", True)
    replaced = case_in(S.FINISHED, people)
    support.sent_request("SP211")
    replaced.refresh_from_db()
    assert (replaced.status, replaced.close_reason) == (S.CLOSED, "REPLACED")
    assert replaced.events.filter(kind="REPLACED").count() == 1
    confirmed.refresh_from_db()
    assert confirmed.close_reason == "CONFIRMED"


# ── what the student is told, and when ───────────────────────────


@pytest.mark.parametrize("status", [S.IN_REVIEW, S.NEEDS_INFORMATION, S.FORWARDED])
def test_no_mark_reaches_the_student_before_the_finish(people, status):
    case = case_in(status, people)
    before = reads(case)
    for mark in ("DONE", "", "NOT_POSSIBLE:LATER"):
        staff_does("save", case, people.advisor, SP211=mark)
        assert support.answers_of(case) == {"SP211": mark}
        assert reads(case) == before
    support.finish(case, people.advisor, SP211="DONE")
    assert told(case)["told"] == [("SP211", "DONE", "")]


def test_the_first_mark_changes_only_where_the_request_stands(people):
    case = support.sent_request("SP211")
    before = told(case)
    staff_does("save", case, people.advisor, SP211="DONE")
    assert told(case) == before
    heading = copy.headline(case, case.changes.all(), "en", stand=where.stand_of(case))
    assert heading == "Your advisor is on it"


@pytest.mark.parametrize("looked", [True, False], ids=["seen", "not seen"])
def test_answers_being_corrected_do_not_reach_the_student_before_the_next_finish(people, looked):
    case = case_in(S.FINISHED, people)
    if looked:
        requests.mark_seen(case)
    finished = told(case)
    staff_does("change_answers", case, people.advisor)
    assert told(case) == finished
    reopened = reads(case)
    for mark in ("NOT_POSSIBLE:FULL", ""):
        staff_does("save", case, people.advisor, SP211=mark)
        assert reads(case) == reopened
    support.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    assert told(case)["told"] == [("SP211", "NOT_POSSIBLE", "FULL")]
    assert requests.has_unread(case)


# ── what is unread ───────────────────────────────────────────────


def assert_unread(case: TimetableRequest, unread: bool) -> None:
    """The request, the count and the query say the same."""
    case.refresh_from_db()
    assert requests.has_unread(case) is unread
    assert requests.unread_count(case.student_id) == int(unread)
    assert TimetableRequest.objects.filter(requests.unread_q(), pk=case.pk).exists() is unread


def test_a_question_and_a_finish_are_news_until_the_student_looks(people):
    case = support.sent_request("SP211")
    assert_unread(case, False)
    ask(case, people.advisor)
    assert_unread(case, True)
    requests.mark_seen(case)
    assert_unread(case, False)
    support.finish(case, people.advisor, SP211="DONE")
    assert_unread(case, True)
    assert requests.unread_count(sp.OTHER_SID) == requests.unread_count(None) == 0
    requests.mark_seen(case)
    assert_unread(case, False)


def test_what_staff_do_among_themselves_is_not_news(people):
    case = case_in(S.NEEDS_INFORMATION, people)
    requests.mark_seen(case)
    staff_does("save", case, people.advisor, SP211="DONE")
    assert_unread(case, False)
    forward(case, people.advisor)
    assert_unread(case, False)
    staff_does("give_back", case, people.department, note="A seat was opened.")
    assert_unread(case, False)


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("looked", [True, False], ids=["seen", "not seen"])
def test_what_the_student_does_neither_makes_news_nor_marks_it_read(people, action, looked):
    case = case_in(S.FINISHED if action in ("confirm", "reopen") else S.NEEDS_INFORMATION, people)
    if action == "follow_up":
        act("reply", case)
    if looked:
        requests.mark_seen(case)
    act(action, case)
    assert_unread(case, not looked)


def test_an_answer_that_lands_while_the_page_is_drawn_stays_unread(people):
    drawn = case_in(S.NEEDS_INFORMATION, people)
    case = TimetableRequest.objects.get(pk=drawn.pk)
    support.finish(case, people.advisor, SP211="DONE")
    requests.mark_seen(drawn)
    assert_unread(case, True)


def test_an_old_page_does_not_make_a_seen_answer_unread_again(people):
    drawn = case_in(S.NEEDS_INFORMATION, people)
    case = TimetableRequest.objects.get(pk=drawn.pk)
    support.finish(case, people.advisor, SP211="DONE")
    requests.mark_seen(case)
    requests.mark_seen(drawn)
    assert_unread(case, False)


# ── the week after the answers ───────────────────────────────────


@pytest.mark.parametrize("not_possible", ["", "SP212", "SP202", "SP203", "SP212 SP202 SP203"])
def test_the_week_after_has_only_the_changes_that_were_made(people, not_possible):
    """SP212 is added, SP202 moves from M1 to M2 for it, SP203 is dropped, SP201 stays."""
    case = support.sent_request("SP212", any_section=("SP202",), drop=("SP203",))
    kinds = {change.course_code: change.kind for change in case.changes.all()}
    assert kinds == {"SP212": "ADD", "SP202": "CHANGE", "SP203": "DROP"}
    answers = {code: "NOT_POSSIBLE:FULL" if code in not_possible else "DONE" for code in kinds}
    support.finish(case, people.advisor, **answers)

    expected = {"SP201": "M1", "SP202": "M1" if "SP202" in not_possible else "M2"}
    if "SP212" not in not_possible:
        expected["SP212"] = "M1"
    if "SP203" in not_possible:
        expected["SP203"] = "M1"
    assert week_of(case) == (expected, classes_of(*expected.items()))


def test_before_any_answer_the_week_after_is_the_week_asked_for(people):
    case = support.sent_request("SP212", any_section=("SP202",), drop=("SP203",))
    assert requests.week_after(case, case.changes.all()) == case.asked


def test_an_expected_course_that_could_not_be_registered_is_not_in_the_week(people):
    """Nothing says the student has it, so there is no old section to fall back on."""
    sp.StudentTermSection.objects.filter(student_id=sp.SID).update(source=sp.FORECAST)
    case = support.sent_request("SP211")
    assert {c.course_code: c.kind for c in case.changes.all()} == dict.fromkeys(
        ("SP201", "SP202", "SP203", "SP211"), "ADD"
    )
    support.finish(
        case,
        people.advisor,
        SP201="NOT_POSSIBLE:FULL",
        SP202="DONE",
        SP203="NOT_POSSIBLE:PORTAL_REFUSED",
        SP211="DONE",
    )
    sections, classes = week_of(case)
    assert sorted(sections) == ["SP202", "SP211"]
    assert classes == classes_of(*sections.items())


def test_a_student_holding_both_kinds_keeps_only_what_the_registrar_has(people):
    """SP202 is registered, its section not on file; SP201 and SP203 are only expected."""
    rows = sp.StudentTermSection.objects.filter(student_id=sp.SID)
    rows.filter(term_section__course_key="SP202").delete()
    rows.update(source=sp.FORECAST)
    for code in ("SP201", "SP203"):
        sp.record(code, "not_taken")
    case = support.sent_request("SP211", drop=("SP202",))
    kinds = {change.course_code: change.kind for change in case.changes.all()}
    assert kinds == {"SP201": "ADD", "SP203": "ADD", "SP211": "ADD", "SP202": "DROP"}
    support.finish(case, people.advisor, **dict.fromkeys(kinds, "NOT_POSSIBLE:FULL"))
    assert week_of(case) == ({"SP202": ""}, set())
