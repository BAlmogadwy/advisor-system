"""PostgreSQL only: a timetable request that two people write to at the same moment, and a course
that a student says they need from two pages at once.

The student and their advisor work on one request from two pages, and a student may have the
planner open in two windows. Whoever is second waits for the first, and is then told what
became of the request, never written over it. The races are forced and proven with the
feedback schema's helper: the first writer holds its transaction until PostgreSQL shows the
second blocked BY it. SQLite runs one writer at a time, so these skip there and are required in
the ``planner (PostgreSQL 16)`` job.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from core.models import (
    CourseNeed,
    TermSection,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestCounter,
    TimetableRequestEvent,
    TimetableRequestMessage,
)
from core.services import course_needs, planner_drafts, real_sections
from core.services import timetable_request as requests
from core.services import timetable_request_staff as staff_service
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.test_student_plan import open_page
from tests.test_timetable_feedback_postgres import _race

pytestmark = pytest.mark.django_db(transaction=True)

S = TimetableRequest.Status


@pytest.fixture(autouse=True)
def _postgresql_only():
    if connection.vendor == "postgresql":
        return
    if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
        pytest.fail(
            "PostgreSQL timetable-request race tests were required, but Django is using "
            f"{connection.vendor!r}."
        )
    pytest.skip("Requires PostgreSQL row locks and concurrent unique-index checks.")


@pytest.fixture(autouse=True)
def _no_budgets(monkeypatch):
    """The writers are to meet at the request, not at the student's allowance."""
    monkeypatch.setattr(requests, "_spend", lambda *_args: None)


@pytest.fixture
def people(_postgresql_only, settings) -> SimpleNamespace:
    tr.switch_on(settings)
    sp.build_world()
    return tr.make_people()


def racer(action: Callable[..., Any], *args: Any, **kwargs: Any) -> Callable[[], Any]:
    """``action`` as one side of a race: the request it returns, or what it was refused with."""

    def run() -> Any:
        try:
            return action(*args, **kwargs).reference
        except requests.WorkflowRefused as refused:
            return ("refused", refused.code, getattr(refused, "reference", ""))

    return run


def sending(page: Any, body: dict[str, Any], *codes: str, **more: Any) -> Callable[[], Any]:
    option = tr.option_with(body, **dict.fromkeys(codes, ""))
    return racer(tr.send, page, body, option, **more)


def saving(case: TimetableRequest, user: Any, **answers: str) -> Callable[[], Any]:
    return racer(
        staff_service.save,
        tr.staff(user),
        case.reference,
        version=case.version,
        marks=tr.marks(case, **answers),
    )


def finishing(
    case: TimetableRequest, user: Any, message: str = "", **answers: str
) -> Callable[[], Any]:
    return racer(
        staff_service.finish,
        tr.staff(user),
        case.reference,
        version=case.version,
        marks=tr.marks(case, **answers),
        message=message,
    )


def opening_again(case: TimetableRequest, user: Any) -> Callable[[], Any]:
    return racer(staff_service.change_answers, tr.staff(user), case.reference, version=case.version)


def student(action: Callable[..., Any], case: TimetableRequest, **more: Any) -> Callable[[], Any]:
    return racer(action, student_id=sp.SID, reference=case.reference, **more)


def confirming(case: TimetableRequest) -> Callable[[], Any]:
    return student(requests.confirm, case, version=case.version)


def history(case: TimetableRequest) -> list[str]:
    """What happened to the request, looking at it aside."""
    kinds = case.events.exclude(kind=TimetableRequestEvent.Kind.VIEWED).order_by("created_at")
    return list(kinds.values_list("kind", flat=True))


def finished(people: SimpleNamespace) -> TimetableRequest:
    case = tr.sent_request("SP211")
    tr.finish(case, people.advisor, SP211="DONE")
    return case


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------


def test_two_presses_of_send_leave_one_request(people):
    """One planner, two presses: the second waits for the draft, and finds the request."""
    page, body = tr.plan("SP211")

    first, second = _race(sending(page, body, "SP211"), sending(page, body, "SP211"))

    case = TimetableRequest.objects.get()
    assert first == case.reference
    assert second == ("refused", "ALREADY_OPEN", case.reference)
    assert history(case) == ["SUBMITTED"]
    assert TimetableRequestChange.objects.count() == case.changes.count() == 1


def test_a_timetable_sent_from_each_of_two_windows_leaves_one_request(people):
    """Two plans of one student: nothing but the rule of one open request stops the second,
    which writes nothing at all, its note included."""
    first_page, first_body = tr.plan("SP211")
    planner_drafts.create_draft(student_id=sp.SID, course_codes=[])
    second_page = open_page()
    assert second_page.draft_id != first_page.draft_id
    second_page.save("SP213", drop=["SP203"])
    second_body = second_page.build()
    # SP213 has no section, so what the second window asks for is the drop alone.
    dropped = [o for o in second_body["alternatives"] if o["dropped"] == ["SP203"]]

    first, second = _race(
        sending(first_page, first_body, "SP211", note="From the first window."),
        racer(tr.send, second_page, second_body, dropped[0], note="From the second window."),
    )

    case = TimetableRequest.objects.get()
    assert first == case.reference
    assert second == ("refused", "ALREADY_OPEN", case.reference)
    assert list(case.changes.values_list("kind", "course_code")) == [("ADD", "SP211")]
    assert TimetableRequestChange.objects.count() == 1
    assert list(TimetableRequestMessage.objects.values_list("body", flat=True)) == [
        "From the first window."
    ]
    # The number the second one had taken is given back with everything else.
    assert TimetableRequestCounter.objects.get().last_number == 1


def test_a_plan_changed_while_it_is_sent_is_not_sent_as_it_was(people):
    """Another window changes the plan as Send is pressed: the send waits for that change, and
    the timetable given up is not handed to the advisor."""
    page, body = tr.plan("SP211")
    draft = page.draft

    first, second = _race(
        lambda: planner_drafts.edit_draft(draft, course_codes=[], version=draft.version).version,
        sending(page, body, "SP211"),
    )

    assert first == body["draft"]["version"] + 1
    assert second == ("refused", "PLAN_CHANGED", "")
    assert not TimetableRequest.objects.exists()


@pytest.mark.parametrize("sent_before", [0, 4], ids=["first-of-the-year", "after-others"])
def test_two_students_sending_at_once_get_a_number_each(people, sent_before):
    if sent_before:
        TimetableRequestCounter.objects.create(year=timezone.now().year, last_number=sent_before)
    page, body = tr.plan("SP211")
    other_page, other_body = tr.plan("SP211", sid=sp.OTHER_SID)

    first, second = _race(
        sending(page, body, "SP211"),
        sending(other_page, other_body, "SP211", sid=sp.OTHER_SID),
    )

    owners = dict(TimetableRequest.objects.values_list("reference", "student_id"))
    assert owners == {first: sp.SID, second: sp.OTHER_SID}
    assert [int(reference.rpartition("-")[2]) for reference in (first, second)] == [
        sent_before + 1,
        sent_before + 2,
    ]
    assert TimetableRequestCounter.objects.get().last_number == sent_before + 2


# ---------------------------------------------------------------------------
# Two of the staff
# ---------------------------------------------------------------------------


def test_two_people_finishing_at_once_tell_the_student_once(people):
    """Each has marked every change on their own page. The second is told the request changed,
    and neither their answers nor their words reach the student."""
    case = tr.sent_request("SP211", any_section=["SP202"], drop=["SP203"])

    first, second = _race(
        finishing(case, people.advisor, "Registered.", SP211="DONE", SP203="DONE"),
        finishing(
            case, people.department, "Full.", SP211="NOT_POSSIBLE:FULL", SP203="NOT_POSSIBLE:LATER"
        ),
    )

    assert first == case.reference
    assert second == ("refused", "CASE_CHANGED", "")
    case.refresh_from_db()
    assert (case.status, case.version, case.handled_by_username) == (
        S.FINISHED,
        1,
        "ttr-advisor",
    )
    assert set(case.changes.values_list("told_answer", "told_reason")) == {("DONE", "")}
    assert list(case.messages.values_list("body", flat=True)) == ["Registered."]
    assert history(case).count("FINISHED") == 1


# ---------------------------------------------------------------------------
# The student and the advisor
# ---------------------------------------------------------------------------


def test_a_change_marked_first_is_not_withdrawn_from_under_the_advisor(people):
    """The course may be in the portal already, so the withdrawal that waited is refused."""
    case = tr.sent_request("SP211")

    first, second = _race(
        saving(case, people.advisor, SP211="DONE"), student(requests.withdraw, case)
    )

    assert first == case.reference
    assert second == ("refused", "ALREADY_STARTED", "")
    case.refresh_from_db()
    assert (case.status, case.closed_at) == (S.IN_REVIEW, None)
    assert history(case) == ["SUBMITTED", "ANSWERED"]


def test_a_withdrawal_made_first_stops_the_mark(people):
    case = tr.sent_request("SP211")

    first, second = _race(
        student(requests.withdraw, case), saving(case, people.advisor, SP211="DONE")
    )

    assert first == case.reference
    assert second == ("refused", "CASE_CHANGED", "")
    case.refresh_from_db()
    assert (case.status, tr.answers_of(case)) == (S.WITHDRAWN, {"SP211": ""})
    assert (case.handled_by, history(case)) == (None, ["SUBMITTED", "WITHDRAWN"])


def test_a_message_from_the_student_is_read_before_the_request_is_finished(people):
    """It arrived while the advisor pressed Finish: they are told, and read it first."""
    case = tr.sent_request("SP211")

    first, second = _race(
        student(requests.follow_up, case, body="Please not in the morning."),
        finishing(case, people.advisor, SP211="DONE"),
    )

    assert first == case.reference
    assert second == ("refused", "CASE_CHANGED", "")
    case.refresh_from_db()
    assert (case.status, case.finished_at) == (S.SUBMITTED, None)
    assert tr.answers_of(case) == {"SP211": ""}


def test_answers_opened_again_first_cannot_be_confirmed(people):
    case = finished(people)

    first, second = _race(opening_again(case, people.advisor), confirming(case))

    assert first == case.reference
    assert second == ("refused", "NOT_ALLOWED", "")
    case.refresh_from_db()
    assert (case.status, case.close_reason) == (S.IN_REVIEW, "")


def test_a_confirmed_request_is_not_opened_again(people):
    case = finished(people)

    first, second = _race(confirming(case), opening_again(case, people.advisor))

    assert first == case.reference
    assert second == ("refused", "CASE_CHANGED", "")
    case.refresh_from_db()
    assert (case.status, case.close_reason) == (S.CLOSED, "CONFIRMED")


def test_a_message_posted_twice_at_once_is_kept_once_and_both_are_taken(people):
    """A double click: the second waits for the first, and finds its own words there."""
    case = tr.sent_request("SP211")
    pressing = student(requests.follow_up, case, body="Please not in the morning.")

    first, second = _race(pressing, pressing)

    assert first == second == case.reference
    assert case.messages.count() == 1
    assert history(case).count("STUDENT_FOLLOWUP") == 1


def test_a_confirmation_posted_twice_at_once_is_one_and_both_are_taken(people):
    case = finished(people)

    first, second = _race(confirming(case), confirming(case))

    assert first == second == case.reference
    assert history(case).count("CONFIRMED") == 1


def test_a_new_timetable_does_not_replace_answers_being_opened_again(people):
    """The student sends another timetable as the advisor opens the finished answers again: one
    of the two happens. The send that waited is refused whole, to be tried again."""
    case = finished(people)
    page, body = tr.plan("SP213", drop=["SP203"])
    dropped = next(o for o in body["alternatives"] if o["dropped"] == ["SP203"])

    first, second = _race(opening_again(case, people.advisor), racer(tr.send, page, body, dropped))

    assert first == case.reference
    assert second == ("refused", "CASE_CHANGED", "")
    case.refresh_from_db()
    assert (case.status, TimetableRequest.objects.count()) == (S.IN_REVIEW, 1)
    # Pressed again, they are told which request is open.
    assert racer(tr.send, page, body, dropped)() == ("refused", "ALREADY_OPEN", case.reference)


def test_answers_replaced_by_a_new_timetable_are_not_opened_again(people):
    case = finished(people)
    page, body = tr.plan("SP213", drop=["SP203"])
    dropped = next(o for o in body["alternatives"] if o["dropped"] == ["SP203"])

    first, second = _race(racer(tr.send, page, body, dropped), opening_again(case, people.advisor))

    assert second == ("refused", "CASE_CHANGED", "")
    case.refresh_from_db()
    assert (case.status, case.close_reason) == (S.CLOSED, "REPLACED")
    assert TimetableRequest.objects.get(requests.OPEN).reference == first


# ---------------------------------------------------------------------------
# A course that a student needs
# ---------------------------------------------------------------------------


def pressing(action: Callable[[int, str], None], code: str) -> Callable[[], str]:
    """``action`` as one side of a race: whether it was taken, or what it was refused with."""

    def run() -> str:
        try:
            action(sp.SID, code)
        except course_needs.NeedRefused as refused:
            return refused.code
        return "taken"

    return run


def needed() -> list[str]:
    return list(course_needs.standing(real_sections.planned()).get(sp.SID, {}))


def test_a_course_said_twice_at_once_is_needed_once(people):
    said = pressing(course_needs.say, "SP213")

    first, second = _race(said, said)

    assert first == second == "taken"
    assert CourseNeed.objects.count() == 1 and needed() == ["SP213"]


def test_two_pages_do_not_say_more_courses_than_there_may_be(people, monkeypatch):
    """Each of them was drawn while there was room for one more."""
    monkeypatch.setattr(course_needs, "MOST_AT_ONCE", 1)
    sp.upload_seats()
    sp.seats(TermSection.objects.get(course_key="SP212"), 30, 30)

    first, second = _race(pressing(course_needs.say, "SP213"), pressing(course_needs.say, "SP212"))

    assert (first, second, needed()) == ("taken", "TOO_MANY", ["SP213"])


def test_a_course_taken_back_while_it_is_said_is_not_needed(people):
    first, second = _race(
        pressing(course_needs.say, "SP213"), pressing(course_needs.take_back, "SP213")
    )

    assert first == second == "taken"
    assert CourseNeed.objects.get().withdrawn_at is not None and needed() == []
