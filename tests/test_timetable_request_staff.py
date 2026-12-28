"""The staff side of timetable requests, at the service: who sees which request, which tab it is
in and for whom, every staff action in every status, and what each one writes.

Scopes, tabs and statuses are tested on plain rows, one term each, so many requests can stand
side by side. What an action writes is tested on a request the student really built and sent.
The live checks, the wording and the student's own side have their own modules.
"""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, User
from django.test import RequestFactory
from django.utils import timezone

from core.models import (
    Student,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestEvent,
    TimetableRequestMessage,
    UserScope,
)
from core.services import student_otp
from core.services import timetable_request as requests
from core.services import timetable_request_staff as staff_service
from core.services.policy import require_student_scope
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    set_user_scope,
)
from core.services.timetable_feedback_workflow import WorkflowRefused
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

pytestmark = pytest.mark.django_db

TAB, NBSP = chr(9), chr(0xA0)
OFF_ADVISOR = "9003"
OPEN = ("SUBMITTED", "IN_REVIEW", "NEEDS_INFORMATION", "FORWARDED")
STATUSES = tuple(TimetableRequest.Status.values)

#: Made-up students: the programme and the advisor id as an import might have left them.
STUDENTS: dict[str, tuple[str | None, str]] = {
    "mine": ("SPT", tr.ADVISOR),
    "other": ("SPT", tr.OTHER_ADVISOR),
    "elsewhere": ("ZZZ", tr.ADVISOR),
    "raw_name": ("SPT", "Dr. Somebody"),
    "blank": ("SPT", ""),
    "spaces": (" spt ", f" {tr.ADVISOR} "),
    "tabs": (f"SPT{NBSP}", f"{TAB}{tr.ADVISOR}{NBSP}"),
    # An advisor id is matched as the student's record matches it: its case counts.
    "other_case": ("Spt", "adv-z"),
    "switched_off": ("SPT", OFF_ADVISOR),
    "no_programme": (None, tr.ADVISOR),
}
SIDS = {name: 4888001 + n for n, name in enumerate([*STUDENTS, "gone"])}
_TERMS = itertools.count(1)


# ── helpers ──────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _switched_on(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch)


@pytest.fixture
def people() -> SimpleNamespace:
    found = tr.make_people()
    found.twin = tr.staff_user("ttr-twin", ROLE_ADVISOR, advisor_id=tr.ADVISOR)
    found.upper = tr.staff_user("ttr-upper", ROLE_ADVISOR, advisor_id="ADV-Z")
    found.no_id = tr.staff_user("ttr-no-id", ROLE_ADVISOR)
    found.head_with_id = tr.staff_user(
        "ttr-head-id", ROLE_GENERAL_ADVISOR, advisor_id=tr.ADVISOR, departments="ZZZ"
    )
    found.head_of_nothing = tr.staff_user("ttr-head-none", ROLE_GENERAL_ADVISOR)
    found.off = tr.staff_user("ttr-off", ROLE_ADVISOR, advisor_id=OFF_ADVISOR, active=False)
    found.superuser = User.objects.create_superuser("ttr-root")
    # As an import, not the user page, might have stored them.
    UserScope.objects.filter(user=found.twin).update(advisor_id=f"{TAB}{tr.ADVISOR}{NBSP}")
    UserScope.objects.filter(user=found.department).update(departments=f" ; spt{NBSP}, xx")
    return found


@pytest.fixture
def students() -> None:
    for name, (programme, advisor_id) in STUDENTS.items():
        Student.objects.create(student_id=SIDS[name], program=programme, advisor_id=advisor_id)


@pytest.fixture
def case(people) -> TimetableRequest:
    """Sent by the student: register SP211 and SP212, move SP202 to make room."""
    sp.build_world()
    Student.objects.filter(student_id=sp.SID).update(advisor_id=tr.ADVISOR)
    return tr.sent_request("SP211", "SP212", any_section=["SP202"])


ALL_DONE = {"SP211": "DONE", "SP212": "DONE", "SP202": "DONE"}


def row(student: str = "mine", status: str = "SUBMITTED", **fields) -> TimetableRequest:
    """A request in ``status`` with one change to make, in a term of its own."""
    if status == "CLOSED":
        fields.setdefault("close_reason", "CONFIRMED")
    if status == "FORWARDED":
        fields.setdefault("forwarded_at", timezone.now())
    created = fields.pop("created_at", None)
    found = TimetableRequest.objects.create(
        student_id=SIDS[student],
        academic_year="1448",
        term=str(next(_TERMS)),
        status=status,
        held_kind="EMPTY",
        **fields,
    )
    if created is not None:
        TimetableRequest.objects.filter(pk=found.pk).update(created_at=created)
    TimetableRequestChange.objects.create(
        case=found, position=1, kind="ADD", course_code="SP211", to_section="M1"
    )
    return found


def handled(user: User, advisor_id: str = "") -> dict:
    return {
        "handled_by": user,
        "handled_by_username": user.username,
        "handled_advisor_id": advisor_id,
    }


def names(found, cases: dict[str, TimetableRequest]) -> set[str]:
    pks = list(found.values_list("pk", flat=True))
    assert len(pks) == len(set(pks))
    return {name for name, one in cases.items() if one.pk in pks}


def in_action(user: User, one: TimetableRequest) -> bool:
    return staff_service.in_tab(tr.staff(user), "action").filter(pk=one.pk).exists()


def everything(one: TimetableRequest) -> tuple:
    """All that is stored of a request, to compare before and after a refusal."""
    pk = one.pk
    return (
        TimetableRequest.objects.filter(pk=pk).values().get(),
        list(TimetableRequestChange.objects.filter(case=pk).order_by("position").values()),
        list(TimetableRequestMessage.objects.filter(case=pk).order_by("pk").values()),
        list(TimetableRequestEvent.objects.filter(case=pk).order_by("pk").values()),
    )


ACTIONS = {
    "save": lambda staff, ref, **kw: staff_service.save(staff, ref, **kw),
    "ask": lambda staff, ref, **kw: staff_service.ask(staff, ref, message="Which one?", **kw),
    "finish": lambda staff, ref, **kw: staff_service.finish(staff, ref, **kw),
    "forward": lambda staff, ref, **kw: staff_service.forward(staff, ref, note="It is full.", **kw),
    "give_back": lambda staff, ref, **kw: staff_service.give_back(staff, ref, note="Open.", **kw),
    "change": lambda staff, ref, *, marks, **kw: staff_service.change_answers(staff, ref, **kw),
}


def act(user: User, action: str, one: TimetableRequest, *, version=None, now=None, **answers):
    """``action`` as a page posts it, with SP211 done unless ``answers`` says otherwise."""
    one.refresh_from_db()
    ACTIONS[action](
        tr.staff(user),
        one.reference,
        version=one.version if version is None else version,
        marks=tr.marks(one, **(answers or {"SP211": "DONE"})),
        now=now,
    )
    one.refresh_from_db()


def send_back(one: TimetableRequest) -> None:
    """The student says that something is not right."""
    requests.reopen(
        student_id=one.student_id,
        reference=one.reference,
        version=one.version,
        body="Not there.",
    )


def test_the_actions_tested_here_are_all_there_are():
    assert set(ACTIONS) == set(staff_service.STAFF_ACTIONS)


# ── who sees a request ───────────────────────────────────────────


ADVISORS_OWN = {"mine", "elsewhere", "spaces", "tabs", "no_programme"}
THE_DEPARTMENTS = set(STUDENTS) - {"elsewhere", "no_programme"}
SCOPES = {
    "advisor": ADVISORS_OWN,
    "twin": ADVISORS_OWN,
    "other": {"other"},
    "upper": set(),
    "no_id": set(),
    "department": THE_DEPARTMENTS,
    "elsewhere": {"elsewhere"},
    # A head of department sees by programme alone, whatever advisor id they hold.
    "head_with_id": {"elsewhere"},
    "head_of_nothing": set(),
    "admin": {*STUDENTS, "gone"},
    "superuser": {*STUDENTS, "gone"},
}


@pytest.mark.parametrize("who", SCOPES)
def test_each_person_sees_the_requests_of_their_own_students_only(people, students, who):
    cases = {name: row(name) for name in SIDS}
    assert names(staff_service.visible_to(tr.staff(getattr(people, who))), cases) == SCOPES[who]


@pytest.mark.parametrize("who", SCOPES)
def test_a_request_is_visible_exactly_where_the_students_record_is(people, students, who):
    user = getattr(people, who)
    request = RequestFactory().get("/")
    request.user = user
    for name in STUDENTS:
        allowed = require_student_scope(request, SIDS[name]) is None
        one = row(name)
        seen = staff_service.visible_to(tr.staff(user)).filter(pk=one.pk).exists()
        assert seen == allowed, name


def test_the_committee_a_student_and_nobody_are_not_staff(people, students):
    row()
    student = student_otp.provision_student_user(SIDS["mine"])
    for user in (people.committee, student, SimpleNamespace(is_authenticated=False)):
        assert staff_service.staff_of(user) is None
    assert not staff_service.visible_to(None).exists()
    assert staff_service.action_count(None) == 0


@pytest.mark.parametrize("who", ["other", "elsewhere", "no_id", "head_of_nothing"])
@pytest.mark.parametrize("action", ACTIONS)
def test_a_request_outside_the_scope_is_not_found_and_untouched(people, students, action, who):
    """In a status that refuses the action as well: the refusal must not say the request exists."""
    for status in ("SUBMITTED", "FORWARDED", "FINISHED", "WITHDRAWN"):
        one = row(status=status)
        before = everything(one)
        with pytest.raises(WorkflowRefused) as refused:
            act(getattr(people, who), action, one)
        assert (refused.value.code, refused.value.status) == ("CASE_NOT_FOUND", 404)
        assert everything(one) == before


@pytest.mark.parametrize("reference", ["", None, "TTR-", "TTR-2026-99999", "TTF-2026-00001", "%"])
def test_a_reference_that_names_no_request_is_not_found(people, reference):
    with pytest.raises(WorkflowRefused) as refused:
        staff_service.save(tr.staff(people.admin), reference, version=0, marks={})
    assert (refused.value.code, refused.value.status) == ("CASE_NOT_FOUND", 404)


def test_a_student_who_moves_takes_an_open_request_to_the_new_advisor(people, students):
    one = row()
    act(people.advisor, "save", one)
    assert (one.status, in_action(people.advisor, one)) == ("IN_REVIEW", True)
    Student.objects.filter(student_id=SIDS["mine"]).update(advisor_id=tr.OTHER_ADVISOR)
    with pytest.raises(WorkflowRefused) as refused:
        act(people.advisor, "finish", one)
    assert refused.value.code == "CASE_NOT_FOUND"
    assert in_action(people.other, one) and not in_action(people.department, one)
    act(people.other, "finish", one)
    assert (one.handled_by, one.handled_advisor_id) == (people.other, tr.OTHER_ADVISOR)


# ── the tabs ─────────────────────────────────────────────────────


@pytest.fixture
def cases(people, students) -> dict[str, TimetableRequest]:
    now = timezone.now()
    me, twin = handled(people.advisor, tr.ADVISOR), handled(people.twin, tr.ADVISOR)
    return {
        "new": row(),
        "begun_by_nobody": row(status="IN_REVIEW"),
        "begun_by_me": row(status="IN_REVIEW", **me),
        "begun_by_twin": row(status="IN_REVIEW", **twin),
        "begun_by_department": row(status="IN_REVIEW", **handled(people.department)),
        # The advisor id is still the student's; only the account is off.
        "begun_by_switched_off": row(status="IN_REVIEW", **handled(people.off)),
        "begun_before_the_move": row(status="IN_REVIEW", **handled(people.other, tr.OTHER_ADVISOR)),
        "asked": row(status="NEEDS_INFORMATION", **me),
        "asked_by_department": row(status="NEEDS_INFORMATION", forwarded_at=now, **me),
        "forwarded": row(status="FORWARDED", **me),
        "sent_back": row(status="IN_REVIEW", reopened_at=now, **me),
        "finished": row(status="FINISHED", finished_at=now, **me),
        "confirmed": row(status="CLOSED"),
        "withdrawn": row(status="WITHDRAWN"),
        "others_new": row("other"),
        "elsewhere_new": row("elsewhere"),
        "raw_name_new": row("raw_name"),
        "blank_begun_by_department": row("blank", "IN_REVIEW", **handled(people.department)),
        "other_case_new": row("other_case"),
        "switched_off_begun": row("switched_off", "IN_REVIEW", **handled(people.off, OFF_ADVISOR)),
        "gone_new": row("gone"),
        "gone_begun": row("gone", "IN_REVIEW", **me),
    }


ADVISORS_ACTION = {
    "new",
    "begun_by_nobody",
    "begun_by_me",
    "begun_by_twin",
    "begun_by_switched_off",
    "begun_before_the_move",
    "sent_back",
    "elsewhere_new",
}
NO_ADVISOR = {"raw_name_new", "other_case_new", "switched_off_begun"}
#: Taken up by the department, so any of its accounts may carry on with it.
DEPARTMENTS_OWN = {"begun_by_department", "blank_begun_by_department"}
ACTION = {
    "advisor": ADVISORS_ACTION,
    "twin": ADVISORS_ACTION,
    "other": {"others_new"},
    "department": {"forwarded", *DEPARTMENTS_OWN, *NO_ADVISOR},
    "head_with_id": set(),
    "admin": {"forwarded", "gone_new", "gone_begun", *DEPARTMENTS_OWN, *NO_ADVISOR},
    "no_id": set(),
}


@pytest.mark.parametrize("who", ACTION)
def test_the_first_tab_is_what_waits_on_this_person(people, cases, who):
    staff = tr.staff(getattr(people, who))
    assert names(staff_service.in_tab(staff, "action"), cases) == ACTION[who]
    assert staff_service.action_count(staff) == len(ACTION[who])
    seen = names(staff_service.visible_to(staff), cases)
    assert {name for name in seen if staff_service.waits_on(staff, cases[name])} == ACTION[who]
    # An address with a made-up tab opens the first.
    assert names(staff_service.in_tab(staff, "nonsense"), cases) == ACTION[who]


@pytest.mark.parametrize("who", SCOPES)
def test_every_request_a_person_sees_is_in_exactly_one_of_action_others_and_finished(
    people, cases, who
):
    staff = tr.staff(getattr(people, who))
    seen = names(staff_service.visible_to(staff), cases)
    action, others, finished = (
        names(staff_service.in_tab(staff, tab), cases) for tab in ("action", "others", "finished")
    )
    assert not action & others
    assert action | others == {name for name in seen if cases[name].status in OPEN}
    assert finished == {name for name in seen if cases[name].status not in OPEN}
    assert names(staff_service.in_tab(staff, "all"), cases) == seen


def test_every_open_request_waits_on_somebody_or_on_the_student(people, cases):
    everyone = [getattr(people, who) for who in SCOPES]
    for name, one in cases.items():
        if one.status in OPEN and one.status != "NEEDS_INFORMATION":
            assert any(in_action(user, one) for user in everyone), name


def test_what_the_department_works_on_is_known_whatever_the_status(cases):
    """What the student reads names the department exactly there, and their advisor elsewhere:
    what was passed to it, what it took up, and what no advisor's account can see."""
    theirs = {
        "forwarded",
        "asked_by_department",
        *DEPARTMENTS_OWN,
        *NO_ADVISOR,
        "gone_new",
        "gone_begun",
    }
    found = staff_service.with_department(cases.values())
    assert {name for name, one in cases.items() if one.pk in found} == theirs
    assert staff_service.with_department([cases["forwarded"]]) == {cases["forwarded"].pk}
    # Answered, it is still said who had it.
    TimetableRequest.objects.update(status="FINISHED", close_reason="")
    assert staff_service.with_department(cases.values()) == found
    assert staff_service.with_department([]) == set()


def test_a_student_is_answered_by_an_advisor_whose_account_can_see_them(people, students):
    """What the student reads before there is a request."""
    seen = {name for name, sid in SIDS.items() if staff_service.advisor_can_see(sid)}
    assert seen == {*ADVISORS_OWN, "other"}
    new = {name: row(name) for name in SIDS}
    with_them = staff_service.with_department(new.values())
    assert {name for name, one in new.items() if one.pk not in with_them} == seen


def test_the_lists_are_in_the_order_they_are_worked_through(people, students):
    now = timezone.now()

    def ago(days: int, **fields) -> TimetableRequest:
        return row(created_at=now - timedelta(days=days), **fields)

    newest, oldest, middle = ago(1), ago(9), ago(5)
    sent_back = ago(3, status="IN_REVIEW", reopened_at=now)
    sent_back_older = ago(4, status="IN_REVIEW", reopened_at=now - timedelta(days=1))
    asked, asked_first = ago(2, status="NEEDS_INFORMATION"), ago(8, status="NEEDS_INFORMATION")
    done, done_last = ago(6, status="FINISHED"), ago(7, status="WITHDRAWN")
    TimetableRequest.objects.filter(pk=done.pk).update(updated_at=now - timedelta(hours=2))
    TimetableRequest.objects.filter(pk=done_last.pk).update(updated_at=now - timedelta(hours=1))
    staff = tr.staff(people.advisor)
    expected = {
        "action": [sent_back_older, sent_back, oldest, middle, newest],
        "others": [asked_first, asked],
        "finished": [done_last, done],
        "all": [
            newest,
            asked,
            sent_back,
            sent_back_older,
            middle,
            done,
            done_last,
            asked_first,
            oldest,
        ],
    }
    assert {tab: list(staff_service.in_tab(staff, tab)) for tab in staff_service.TABS} == expected


def test_the_next_one_waiting_is_the_first_of_the_others_in_the_first_tab(people, students):
    now = timezone.now()
    first = row(created_at=now - timedelta(days=2))
    second = row(created_at=now - timedelta(days=1))
    staff = tr.staff(people.advisor)
    assert staff_service.next_waiting(staff, first) == second.reference
    assert staff_service.next_waiting(staff, second) == first.reference
    act(people.advisor, "finish", first)
    assert staff_service.next_waiting(staff, second) == ""


# ── every action in every status ─────────────────────────────────


#: action: {status it is taken in: the status it leads to}
TAKEN = {
    "save": {**{status: status for status in OPEN}, "SUBMITTED": "IN_REVIEW"},
    "ask": dict.fromkeys(("SUBMITTED", "IN_REVIEW", "FORWARDED"), "NEEDS_INFORMATION"),
    "finish": dict.fromkeys(OPEN, "FINISHED"),
    "forward": dict.fromkeys(("SUBMITTED", "IN_REVIEW", "NEEDS_INFORMATION"), "FORWARDED"),
    "give_back": {"FORWARDED": "IN_REVIEW"},
    "change": {"FINISHED": "IN_REVIEW"},
}
NEVER = {("department", "forward"), ("admin", "forward"), ("advisor", "give_back")}


@pytest.mark.parametrize("who", ["advisor", "department", "admin"])
@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("action", ACTIONS)
def test_an_action_is_taken_or_refused_whole_and_offered_only_where_taken(
    people, students, action, status, who
):
    one = row(status=status)
    user = getattr(people, who)
    target = None if (who, action) in NEVER else TAKEN[action].get(status)
    assert staff_service.offered(tr.staff(user), one)[action] is (target is not None)
    before = everything(one)
    if target is not None:
        act(user, action, one)
        assert (one.status, one.version) == (target, 1)
        # Marked, or asked about by the department, it stays with them.
        kept = action == "save" or (action == "ask" and who != "advisor")
        assert (one.forwarded_at is not None) == (
            target == "FORWARDED" or (status == "FORWARDED" and kept)
        )
        return
    with pytest.raises(WorkflowRefused) as refused:
        act(user, action, one)
    assert (refused.value.code, refused.value.status) == ("NOT_ALLOWED", 409)
    assert everything(one) == before


@pytest.mark.parametrize("version", [0, 2, -1, "", "one", None, "1.0", "9" * 5000])
@pytest.mark.parametrize("action", ACTIONS)
def test_a_request_that_changed_since_the_page_showed_it_is_refused(
    people, students, action, version
):
    department = action == "give_back"
    status = {"give_back": "FORWARDED", "change": "FINISHED"}.get(action, "IN_REVIEW")
    one = row(status=status, version=1)
    before = everything(one)
    with pytest.raises(WorkflowRefused) as refused:
        ACTIONS[action](
            tr.staff(people.department if department else people.advisor),
            one.reference,
            version=version,
            marks=tr.marks(one, SP211="DONE"),
        )
    assert (refused.value.code, refused.value.status) == ("CASE_CHANGED", 409)
    assert everything(one) == before


@pytest.mark.parametrize("action", ["ask", "finish", "forward", "give_back"])
def test_a_page_that_is_behind_is_told_so_before_its_words_are_read(people, students, action):
    """Told first that its words will not do, it would be sent again over a colleague's marks."""
    status = "FORWARDED" if action == "give_back" else "IN_REVIEW"
    one = row(status=status, version=1)
    field = "note" if action in ("forward", "give_back") else "message"
    too_long = {field: "x" * (staff_service.STAFF_TEXT_MAX_CHARS + 1), "marks": {}}
    person = tr.staff(people.department if action == "give_back" else people.advisor)
    for version, code in ((0, "CASE_CHANGED"), (1, "BODY_TOO_LONG")):
        with pytest.raises(WorkflowRefused) as refused:
            getattr(staff_service, action)(person, one.reference, version=version, **too_long)
        assert refused.value.code == code


def test_the_version_is_taken_as_the_page_posts_it(people, students):
    one = row()
    act(people.advisor, "save", one, version=" 0 ")
    assert one.version == 1


# ── the marks ────────────────────────────────────────────────────


def test_marks_are_kept_and_the_first_one_begins_the_request(people, case):
    now = timezone.now()
    act(people.advisor, "save", case, now=now, SP211="DONE", SP212="NOT_POSSIBLE:FULL")
    assert (case.status, case.version) == ("IN_REVIEW", 1)
    assert tr.answers_of(case) == {"SP211": "DONE", "SP212": "NOT_POSSIBLE:FULL", "SP202": ""}
    done, _, unmarked = case.changes.all()
    assert (done.answered_by_username, done.answered_at) == ("ttr-advisor", now)
    assert (unmarked.answered_by_username, unmarked.answered_at) == ("", None)


def test_saving_marks_that_say_nothing_new_writes_nothing(people, case):
    before = everything(case)
    act(people.advisor, "save", case, SP211="")
    assert everything(case) == before
    act(people.advisor, "save", case, SP211="DONE")
    before = everything(case)
    act(people.department, "save", case, SP211="DONE")
    assert everything(case) == before


def test_a_mark_can_be_changed_and_taken_away(people, case):
    act(people.advisor, "save", case, SP211="NOT_POSSIBLE:FULL")
    act(people.advisor, "save", case, SP211="DONE")
    act(people.advisor, "save", case, SP211="")
    change = case.changes.first()
    assert (change.answer, change.answer_reason) == ("", "")
    assert (change.answered_at, change.answered_by_username) == (None, "")
    assert case.status == "IN_REVIEW"
    trail = case.events.filter(kind="ANSWERED").order_by("created_at")
    assert list(trail.values_list("change_id", "from_value", "to_value", "actor_username")) == [
        (change.pk, "", "NOT_POSSIBLE:FULL", "ttr-advisor"),
        (change.pk, "NOT_POSSIBLE:FULL", "DONE", "ttr-advisor"),
        (change.pk, "DONE", "", "ttr-advisor"),
    ]


def test_a_reason_is_kept_only_beside_not_possible(people, case):
    act(people.advisor, "save", case, SP211="DONE:FULL", SP212=":LATER")
    assert tr.answers_of(case) == {"SP211": "DONE", "SP212": "", "SP202": ""}


@pytest.mark.parametrize("posted", ["MAYBE", "done", "NOT_POSSIBLE:BORED", "NOT_POSSIBLE:full"])
@pytest.mark.parametrize("action", ["save", "ask", "finish", "forward", "give_back"])
def test_an_answer_or_reason_nobody_offered_is_refused_with_its_course(
    people, case, action, posted
):
    user = people.advisor
    if action == "give_back":
        act(people.advisor, "forward", case)
        user = people.department
    before = everything(case)
    with pytest.raises(requests.RequestRefused) as refused:
        # The others are right, and must not be kept either.
        act(user, action, case, **{**ALL_DONE, "SP212": posted})
    assert (refused.value.code, refused.value.status) == ("ANSWER_UNKNOWN", 400)
    assert refused.value.course == "SP212"
    assert everything(case) == before


def test_a_mark_for_a_change_of_another_request_marks_nothing(people, students):
    one, another = row(), row()
    before = everything(one), everything(another)
    staff_service.save(
        tr.staff(people.advisor),
        one.reference,
        version=0,
        marks={**tr.marks(another, SP211="DONE"), str(uuid.uuid4()): ("DONE", ""), "x": ("", "")},
    )
    assert (everything(one), everything(another)) == before


def test_marks_sent_with_any_other_action_are_kept_too(people, students):
    for user, action, status in (
        (people.advisor, "ask", "IN_REVIEW"),
        (people.advisor, "forward", "IN_REVIEW"),
        (people.department, "give_back", "FORWARDED"),
    ):
        one = row(status=status)
        act(user, action, one, SP211="NOT_POSSIBLE:LATER")
        assert tr.answers_of(one) == {"SP211": "NOT_POSSIBLE:LATER"}, action


# ── finishing ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("answers", "code"),
    [
        ({"SP211": "DONE", "SP202": "DONE"}, "NOT_ALL_MARKED"),
        ({**ALL_DONE, "SP212": "NOT_POSSIBLE"}, "REASON_REQUIRED"),
        ({**ALL_DONE, "SP212": "NOT_POSSIBLE:OTHER"}, "MESSAGE_REQUIRED"),
    ],
)
def test_a_request_is_not_finished_until_every_change_is_answered(people, case, answers, code):
    before = everything(case)
    for message in ("", " \n", chr(0x200B)) if code == "MESSAGE_REQUIRED" else ("", "Look."):
        with pytest.raises(requests.RequestRefused) as refused:
            tr.finish(case, people.advisor, message=message, **answers)
        assert (refused.value.code, refused.value.status) == (code, 400)
        assert refused.value.course == "SP212"
    assert everything(case) == before


def test_finishing_counts_the_marks_kept_earlier(people, case):
    act(people.advisor, "save", case, SP211="DONE", SP212="NOT_POSSIBLE:FULL")
    now = timezone.now()
    act(people.advisor, "finish", case, now=now, SP202="DONE")
    assert (case.status, case.finished_at, case.last_student_visible_at) == ("FINISHED", now, now)
    assert [(c.told_answer, c.told_reason) for c in case.changes.all()] == [
        ("DONE", ""),
        ("NOT_POSSIBLE", "FULL"),
        ("DONE", ""),
    ]
    assert not case.messages.exists()


def test_the_message_that_gives_another_reason_goes_to_the_student(people, case):
    tr.finish(
        case,
        people.advisor,
        message="  Ask me in office hours. ",
        **{**ALL_DONE, "SP212": "NOT_POSSIBLE:OTHER"},
    )
    message = case.messages.get()
    assert (message.audience, message.body) == ("STUDENT_VISIBLE", "Ask me in office hours.")
    assert case.events.get(kind="FINISHED").message_id == message.pk


def test_the_student_is_told_nothing_by_marks_until_the_next_finish(people, case):
    def told():
        case.refresh_from_db()
        answers = {c.course_code: c.told_answer for c in case.changes.all()}
        return answers, case.last_student_visible_at

    act(people.advisor, "save", case, **ALL_DONE)
    act(people.advisor, "forward", case, SP212="NOT_POSSIBLE:FULL")
    act(people.department, "give_back", case, SP212="DONE")
    assert told() == (dict.fromkeys(ALL_DONE, ""), None)
    tr.finish(case, people.advisor)
    first = told()
    assert first[0] == ALL_DONE
    act(people.advisor, "change", case)
    act(people.advisor, "save", case, SP211="NOT_POSSIBLE:FULL")
    assert told() == first
    tr.finish(case, people.advisor)
    assert told()[0] == {**ALL_DONE, "SP211": "NOT_POSSIBLE"}


# ── messages, notes and the history ──────────────────────────────


@pytest.mark.parametrize(
    ("action", "user", "status", "audience", "kind"),
    [
        ("ask", "advisor", "IN_REVIEW", "STUDENT_VISIBLE", "STAFF_MESSAGE"),
        ("forward", "advisor", "IN_REVIEW", "INTERNAL", "FORWARDED"),
        ("give_back", "department", "FORWARDED", "INTERNAL", "GIVEN_BACK"),
    ],
)
def test_a_question_reaches_the_student_and_a_note_only_staff(
    people, students, action, user, status, audience, kind
):
    now = timezone.now()
    one = row(status=status)
    act(getattr(people, user), action, one, now=now, SP211="")
    message, event = one.messages.get(), one.events.get()
    assert (message.audience, message.author) == (audience, getattr(people, user))
    assert (event.kind, event.from_value, event.to_value) == (kind, status, one.status)
    assert (event.message_id, event.actor_username) == (message.pk, f"ttr-{user}")
    # Only what the student may read is news to them.
    assert one.last_student_visible_at == (now if audience == "STUDENT_VISIBLE" else None)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "BODY_REQUIRED"),
        (None, "BODY_REQUIRED"),
        (f" {NBSP}{chr(0x200B)}", "BODY_REQUIRED"),
        ("x" * (staff_service.STAFF_TEXT_MAX_CHARS + 1), "BODY_TOO_LONG"),
        (f"a{chr(0)}b", "BODY_INVALID"),
    ],
)
def test_words_that_are_missing_or_cannot_be_stored_are_refused(people, students, text, code):
    mine, passed = row(), row(status="FORWARDED")
    advisor, department = tr.staff(people.advisor), tr.staff(people.department)
    before = everything(mine), everything(passed)
    tries = [
        lambda kw: staff_service.ask(advisor, mine.reference, message=text, **kw),
        lambda kw: staff_service.forward(advisor, mine.reference, note=text, **kw),
        lambda kw: staff_service.give_back(department, passed.reference, note=text, **kw),
    ]
    if code != "BODY_REQUIRED":
        tries.append(lambda kw: staff_service.finish(advisor, mine.reference, message=text, **kw))
    for attempt in tries:
        with pytest.raises(WorkflowRefused) as refused:
            attempt({"version": 0, "marks": tr.marks(mine, SP211="DONE")})
        assert (refused.value.code, refused.value.status) == (code, 400)
    assert (everything(mine), everything(passed)) == before


@pytest.mark.parametrize(
    ("student", "who", "kind"),
    [
        ("mine", "advisor", "ADVISOR"),
        ("tabs", "twin", "ADVISOR"),
        ("mine", "department", "DEPARTMENT"),
        ("blank", "department", "DEPARTMENT"),
        ("blank", "admin", "DEPARTMENT"),
        # The head of the department is this student's advisor as well.
        ("elsewhere", "head_with_id", "ADVISOR"),
    ],
)
def test_the_student_reads_your_advisor_only_from_the_advisor_they_have(
    people, students, student, who, kind
):
    one = row(student)
    act(getattr(people, who), "ask", one)
    assert one.messages.get().author_kind == kind


def test_a_head_of_department_is_your_advisor_to_their_own_students_only(people, students):
    one = row("elsewhere")
    Student.objects.filter(student_id=SIDS["elsewhere"]).update(advisor_id=tr.OTHER_ADVISOR)
    act(people.head_with_id, "ask", one)
    assert one.messages.get().author_kind == "DEPARTMENT"


def test_the_history_of_a_finish_and_a_correction(people, students):
    one = row()
    act(people.advisor, "finish", one)
    act(people.department, "change", one)
    assert list(
        one.events.order_by("created_at").values_list(
            "kind", "from_value", "to_value", "actor_username", "actor_label"
        )
    ) == [
        ("ANSWERED", "", "DONE", "ttr-advisor", "Ttr-Advisor Staff"),
        ("FINISHED", "SUBMITTED", "FINISHED", "ttr-advisor", "Ttr-Advisor Staff"),
        ("CHANGED_ANSWERS", "FINISHED", "IN_REVIEW", "ttr-department", "Ttr-Department Staff"),
    ]


def test_opening_a_request_is_noted_once_an_hour_each_and_changes_nothing(people, students):
    one = row()
    stored = everything(one)[:3]
    now = timezone.now()
    for user in (people.advisor, people.advisor, people.twin):
        staff_service.record_view(tr.staff(user), one, now=now)
    assert one.events.filter(kind="VIEWED").count() == 2
    staff_service.record_view(tr.staff(people.advisor), one, now=now + timedelta(minutes=61))
    assert one.events.filter(kind="VIEWED").count() == 3
    assert everything(one)[:3] == stored


# ── who handles it, and when ─────────────────────────────────────


@pytest.mark.parametrize("action", ["save", "ask", "finish", "forward"])
def test_whoever_acts_first_on_nobodys_request_handles_it(people, students, action):
    one = row()
    act(people.twin, action, one)
    assert (one.handled_by, one.handled_by_username) == (people.twin, "ttr-twin")
    assert one.handled_advisor_id == tr.ADVISOR


def test_a_head_of_department_never_handles_by_an_advisor_id(people, students):
    """They see by programme, so their work does not lapse when the student's advisor changes."""
    one = row("elsewhere")
    act(people.head_with_id, "save", one)
    assert (one.handled_by, one.handled_advisor_id) == (people.head_with_id, "")
    Student.objects.filter(student_id=one.student_id).update(advisor_id=tr.OTHER_ADVISOR)
    assert in_action(people.head_with_id, one) and not in_action(people.other, one)


def test_passing_it_to_the_department_and_back_keeps_the_handler(people, students):
    one = row()
    act(people.advisor, "forward", one)
    assert in_action(people.department, one) and not in_action(people.advisor, one)
    act(people.department, "save", one, SP211="NOT_POSSIBLE:FULL")
    act(people.department, "give_back", one)
    assert (one.handled_by, one.handled_advisor_id) == (people.advisor, tr.ADVISOR)
    assert in_action(people.advisor, one) and not in_action(people.department, one)


def test_a_colleague_who_acts_does_not_take_a_request_someone_handles(people, students):
    one = row()
    act(people.advisor, "save", one)
    act(people.twin, "save", one, SP211="NOT_POSSIBLE:FULL")
    act(people.admin, "finish", one)
    assert one.handled_by == people.advisor


@pytest.mark.parametrize("gone", ["switched off", "deleted"])
def test_a_request_whose_handlers_account_is_gone_is_taken_by_whoever_acts_next(
    people, students, gone
):
    one = row()
    act(people.advisor, "save", one)
    if gone == "deleted":
        people.advisor.delete()
    else:
        User.objects.filter(pk=people.advisor.pk).update(is_active=False)
    assert in_action(people.twin, one)
    act(people.twin, "save", one, SP211="")
    assert one.handled_by == people.twin


def test_when_the_last_account_of_an_advisor_is_switched_off_the_department_has_it(
    people, students
):
    one = row("other")
    act(people.other, "save", one)
    assert not in_action(people.department, one)
    User.objects.filter(pk=people.other.pk).update(is_active=False)
    assert in_action(people.department, one)


@pytest.mark.parametrize(
    "role", [ROLE_GENERAL_ADVISOR, ROLE_EXAM_COMMITTEE, ROLE_SUPER_ADMIN, "superuser"]
)
def test_an_advisor_id_only_a_colleague_of_another_role_holds_leaves_it_to_the_department(
    people, students, role
):
    """They see nothing by that id, so the student has no advisor to answer."""
    group = ROLE_ADVISOR if role == "superuser" else role
    holder = tr.staff_user("ttr-holder", group, advisor_id="9010", departments="ZZZ")
    User.objects.filter(pk=holder.pk).update(is_superuser=role == "superuser")
    Student.objects.filter(student_id=SIDS["mine"]).update(advisor_id="9010")
    assert in_action(people.department, row())


def test_the_first_and_last_staff_action_are_timed(people, students):
    one = row()
    first = timezone.now() - timedelta(hours=3)
    for hours, user, action in (
        (0, people.advisor, "forward"),
        (1, people.department, "give_back"),
        (2, people.advisor, "finish"),
        (3, people.advisor, "change"),
    ):
        now = first + timedelta(hours=hours)
        act(user, action, one, now=now)
        assert (one.first_staff_action_at, one.last_staff_action_at) == (first, now)
        assert one.updated_at == now


def test_a_student_who_wrote_after_staff_last_acted_shows_as_such(people, case):
    def wrote() -> bool:
        case.refresh_from_db()
        return staff_service.student_wrote_since(
            case.last_student_activity_at, case.last_staff_action_at, case.reopened_at
        )

    # Nobody has done anything yet, so what came with the request is nothing new.
    assert not wrote()
    act(people.advisor, "save", case)
    assert not wrote()
    requests.follow_up(student_id=sp.SID, reference=case.reference, body="Any news?")
    assert wrote()
    act(people.advisor, "finish", case, **ALL_DONE)
    # Sending it back is told by itself.
    send_back(case)
    assert not wrote()
    requests.follow_up(student_id=sp.SID, reference=case.reference, body="Any news now?")
    assert wrote()


def test_a_reply_goes_to_whoever_the_page_says_it_will(people, students):
    """An advisor who asks has the request from then on. The department keeps what was passed to
    it or it took up; what an advisor has stays the advisor's, and its page says so."""
    for before, asks, waits_on in (
        ("save", "advisor", "advisor"),
        ("forward", "advisor", "advisor"),
        ("taken up", "advisor", "advisor"),
        ("taken up", "admin", "department"),
        ("forward", "department", "department"),
        ("forward", "admin", "department"),
        ("", "department", "department"),
        ("save", "department", "advisor"),
    ):
        one = row()
        if before == "taken up":
            act(people.department, "save", one)
        elif before:
            act(people.advisor, before, one)
        asker = tr.staff(getattr(people, asks))
        warned = staff_service.reply_goes_to_advisor(asker, one)
        assert warned == (asks != "advisor" and waits_on == "advisor"), (before, asks)
        act(asker.user, "ask", one)
        assert not any(in_action(getattr(people, x), one) for x in (asks, waits_on))
        assert (one.pk in staff_service.with_department([one])) == (waits_on == "department")
        requests.reply(student_id=one.student_id, reference=one.reference, body="M2, please.")
        other = "advisor" if waits_on == "department" else "department"
        assert in_action(getattr(people, waits_on), one), (before, asks)
        assert not in_action(getattr(people, other), one), (before, asks)


def test_a_request_the_student_sent_back_is_first_on_the_advisors_list(people, students):
    older = row(created_at=timezone.now() - timedelta(days=30))
    one = row()
    act(people.advisor, "forward", one)
    act(people.department, "finish", one)
    send_back(one)
    assert list(staff_service.in_tab(tr.staff(people.advisor), "action")) == [one, older]
    assert not in_action(people.department, one)


# ── a request waits on somebody, whoever has left ────────────────


@pytest.mark.parametrize("who", ["department", "admin"])
def test_what_the_department_took_up_is_the_advisors_when_it_is_sent_back(people, students, who):
    one = row()
    act(getattr(people, who), "finish", one)
    send_back(one)
    assert in_action(people.advisor, one)


@pytest.mark.parametrize("why", ["the student moved", "the account is off"])
def test_given_back_it_goes_to_whoever_advises_the_student_now(people, students, why):
    one = row()
    act(people.advisor, "forward", one)
    if why == "the student moved":
        Student.objects.filter(student_id=one.student_id).update(advisor_id=tr.OTHER_ADVISOR)
        advisor = people.other
    else:
        User.objects.filter(pk=people.advisor.pk).update(is_active=False)
        advisor = people.twin
    act(people.department, "give_back", one)
    assert in_action(advisor, one)


@pytest.mark.parametrize("why", ["another id", "another role"])
def test_an_advisor_who_changed_id_or_role_has_let_go_of_what_they_began(people, students, why):
    """Their account is still on and the student has not moved."""
    one = row("other")
    act(people.other, "save", one)
    if why == "another id":
        set_user_scope(people.other.pk, advisor_id="9009")
    else:
        people.other.groups.set([Group.objects.get(name=ROLE_EXAM_COMMITTEE)])
    assert in_action(people.department, one)


@pytest.mark.parametrize("student", ["mine", "blank"])
def test_what_a_head_of_department_began_waits_on_the_next_one(people, students, student):
    one = row(student)
    act(people.department, "save", one)
    set_user_scope(people.department.pk, departments="ZZZ")
    successor = tr.staff_user("ttr-new-head", ROLE_GENERAL_ADVISOR, departments=sp.PROGRAM)
    assert not staff_service.visible_to(tr.staff(people.department)).filter(pk=one.pk).exists()
    assert in_action(successor, one) and not in_action(people.advisor, one)
    act(successor, "save", one, SP211="NOT_POSSIBLE:FULL")
    assert (one.handled_by, one.handled_advisor_id) == (successor, "")


def test_an_advisors_mark_does_not_take_a_request_from_the_department(people, students):
    one = row()
    act(people.department, "save", one)
    act(people.advisor, "save", one, SP211="NOT_POSSIBLE:FULL")
    assert one.changes.get().answer == "NOT_POSSIBLE"
    assert (one.handled_by, one.handled_advisor_id) == (people.department, "")
    assert in_action(people.department, one) and not in_action(people.advisor, one)


@pytest.mark.parametrize("who", ["advisor", "department"])
def test_answers_opened_again_wait_on_whoever_opened_them(people, students, who):
    """Whoever finished it: the page they came from must not leave them with nothing to do."""
    one = row()
    act(people.department if who == "advisor" else people.advisor, "finish", one)
    act(getattr(people, who), "change", one)
    assert in_action(getattr(people, who), one)
    assert not in_action(people.advisor if who == "department" else people.department, one)


def test_an_account_without_a_role_is_not_an_advisor(people, students):
    """`RoleRequiredMiddleware` lets it open no page, so its students have nobody to answer
    them, and the department must."""
    people.other.groups.clear()
    assert in_action(people.department, row("other"))
