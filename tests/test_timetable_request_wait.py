"""From which day on a request is late (`timetable_request_wait`).

One rule, asked for one request, for a filter of the database, for the sums and for the student's
own page. Here it is held against the calendar as somebody counts it on their fingers, and its four
readers against one another: nobody may read "late" where another page says that there is time.
"""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from core.models import TimetableRequest
from core.services import timetable_request as requests
from core.services import timetable_request_demand as demand
from core.services import timetable_request_staff as staff_service
from core.services import timetable_request_wait as wait
from core.services import timetable_request_where as where
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.request_demand_support import (
    LIST,
    NO,
    SUMS,
    add,
    college,
    head,
    read_page,
    section,
    send,
    student,
)
from tests.test_timetable_request_first_page import band, figures
from tests.test_timetable_request_student_views import by_staff, mark

pytestmark = pytest.mark.django_db

HERE = ZoneInfo("Asia/Riyadh")
MON, TUE, WED, THU, FRI, SAT, SUN = (date(2026, 12, 28) + timedelta(days=n) for n in range(7))
NEXT_MON, NEXT_TUE = date(2027, 1, 4), date(2027, 1, 5)


def at(day: date, hour: int = 0, minute: int = 0) -> datetime:
    """This time in Madinah, as the server has it: in UTC, where the day begins three hours later."""
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=HERE).astimezone(UTC)


@pytest.fixture(autouse=True)
def _here(settings):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.ACCESS_ROLES_ENABLED = True


def test_the_days_as_somebody_counts_them():
    """The day it came does not count, nor do Friday and Saturday: two working days to answer it
    in, late on the third."""
    by_hand = {
        SUN: date(2027, 1, 6),
        MON: THU,
        TUE: SUN,
        WED: NEXT_MON,
        THU: NEXT_TUE,
        FRI: NEXT_TUE,
        SAT: NEXT_TUE,
    }
    assert {day: wait.late_from(day) for day in by_hand} == by_hand


def test_the_day_a_student_is_told_is_still_to_come_until_the_request_is_late():
    """At the weekend too: what came on a Tuesday is told of Sunday, not of the Thursday before."""
    for came, later in itertools.product((MON + timedelta(days=n) for n in range(7)), range(10)):
        today = came + timedelta(days=later)
        late = wait.is_late("SUBMITTED", at(came, 9), at(today, 9))
        assert (wait.late_from(came) > today) is not late, (came, today)


def late_by_hand(came: datetime, now: datetime) -> bool:
    """Whether the third working day after the day it came has begun."""
    came_on, today = (one.astimezone(HERE).date() for one in (came, now))
    after = [came_on + timedelta(days=n) for n in range(1, (today - came_on).days + 1)]
    return len([day for day in after if day.strftime("%a") not in ("Fri", "Sat")]) >= 3


def test_a_filter_the_sums_and_the_students_page_agree_at_every_turn_of_the_day():
    college()
    statuses = itertools.cycle(sorted(wait.WITH_STAFF))
    turns = [at(MON + timedelta(days=n)) for n in range(-7, 9)]
    # One of each moment around midnight, and some that wait on nobody of the staff.
    for number, came in enumerate(turn + timedelta(minutes=m) for turn in turns for m in (-1, 0)):
        student(number + 1)
        case = send(number + 1, status=next(statuses))
        TimetableRequest.objects.filter(pk=case.pk).update(created_at=came)
    for number, status in enumerate(("NEEDS_INFORMATION", "FINISHED", "CLOSED", "WITHDRAWN")):
        student(number + 101)
        case = send(number + 101, status=status)
        TimetableRequest.objects.filter(pk=case.pk).update(
            created_at=turns[0], finished_at=turns[1]
        )
    cases = list(TimetableRequest.objects.all())

    seen = set()
    for turn in turns[7:]:
        for now in (turn - timedelta(microseconds=1), turn):
            expected = {
                case.student_id
                for case in cases
                if case.status in wait.WITH_STAFF and late_by_hand(case.created_at, now)
            }
            assert expected == {
                case.student_id for case in cases if wait.is_late(case.status, case.created_at, now)
            }
            found = TimetableRequest.objects.filter(wait.late_q(now))
            assert set(found.values_list("student_id", flat=True)) == expected, now
            assert {one.student_id for one in demand.read(now).requests if one.late} == expected
            if now == turn:
                told = {
                    case.student_id for case in cases[::3] if where.stand_of(case, now=now).late
                }
                assert told == expected & {case.student_id for case in cases[::3]}, now
            seen.add(len(expected))
    # It is not one answer for all of them.
    assert len(seen) > 5


# ── what starts the clock afresh ─────────────────────────────────


def _answered(case, people) -> None:
    mark(case, people.advisor, "DONE")
    by_staff(staff_service.finish, case, people.advisor)


def _asked_and_answered(case, people) -> None:
    """Twice: the second time counts."""
    for body in ("This one", "No, that one"):
        by_staff(staff_service.ask, case, people.advisor, message="Which one?")
        requests.reply(student_id=sp.SID, reference=case.reference, body=body)


def _sent_back(case, people) -> None:
    _answered(case, people)
    requests.reopen(
        student_id=sp.SID, reference=case.reference, version=case.version, body="Not there"
    )


def _corrected(case, people) -> None:
    _answered(case, people)
    by_staff(staff_service.change_answers, case, people.advisor)


def _reminded(case, people) -> None:
    requests.follow_up(student_id=sp.SID, reference=case.reference, body="Is it seen?")


def _opened_and_marked(case, people) -> None:
    staff_service.record_view(tr.staff(people.advisor), case)
    mark(case, people.advisor, "DONE")


def _passed_on(case, people) -> None:
    by_staff(staff_service.forward, case, people.advisor, note="Between us")


def _passed_on_unanswered(case, people) -> None:
    by_staff(staff_service.ask, case, people.advisor, message="Which one?")
    _passed_on(case, people)


def _passed_there_and_back(case, people) -> None:
    _passed_on(case, people)
    by_staff(staff_service.give_back, case, people.department, note="Between us")


@pytest.mark.parametrize(
    ("step", "afresh"),
    [
        (_asked_and_answered, True),
        (_sent_back, True),
        (_corrected, True),
        (_passed_on_unanswered, True),
        (_reminded, False),
        (_opened_and_marked, False),
        (_passed_on, False),
        (_passed_there_and_back, False),
    ],
)
def test_the_clock_starts_afresh_only_when_it_comes_to_staff_again(
    settings, monkeypatch, step, afresh
):
    """What the student adds unasked, and what staff do among themselves, makes nobody wait from
    the beginning."""
    settings.ACCESS_ROLES_ENABLED = False
    sp.build_world()
    people = tr.make_people()
    tr.moving_clock(monkeypatch, at=at(MON, 9))
    case = tr.sent_request("SP211")
    tr.moving_clock(monkeypatch, at=at(WED, 9))
    step(case, people)
    case.refresh_from_db()

    for now, late in ((at(THU), not afresh), (at(SUN, 23), not afresh), (at(NEXT_MON), True)):
        cases = TimetableRequest.objects.all()
        came = wait.came_again(cases).get(case.pk, case.created_at)
        assert timezone.localdate(came) == (WED if afresh else MON)
        assert wait.is_late(case.status, came, now) is late, now
        assert cases.filter(wait.late_q(now)).exists() is late, now
        (counted,) = demand.read(now).requests
        waited = (timezone.localdate(now) - timezone.localdate(came)).days
        assert (counted.late, counted.waited) == (late, waited), now
        stand = where.stand_of(case, now=now)
        assert (stand.late, stand.came) == (late, came), now


def test_every_step_from_the_students_turn_to_the_staffs_starts_it(settings):
    """Of all the steps there are, so that a new one is thought of."""
    steps = {
        (before, after)
        for table in requests.MOVES.values()
        for before, afters in table.items()
        for after in afters
    }
    assert {step for step in steps if wait.comes_to_staff(*step)} == {
        ("NEEDS_INFORMATION", "IN_REVIEW"),
        ("NEEDS_INFORMATION", "FORWARDED"),
        ("FINISHED", "IN_REVIEW"),
    }


def test_nobody_is_late_with_what_waits_for_the_student(settings, monkeypatch):
    settings.ACCESS_ROLES_ENABLED = False
    sp.build_world()
    people = tr.make_people()
    tr.moving_clock(monkeypatch, at=at(MON, 9))
    case = tr.sent_request("SP211")
    by_staff(staff_service.ask, case, people.advisor, message="Which one?")
    now = at(NEXT_TUE)
    assert not TimetableRequest.objects.filter(wait.late_q(now)).exists()
    (counted,) = demand.read(now).requests
    assert (counted.late, counted.waited, counted.waiting) == (False, None, True)
    assert not where.stand_of(case, now=now).late


# ── the pages, over a weekend ────────────────────────────────────


@pytest.mark.parametrize(
    ("today", "ago", "late"),
    [(SUN, "3 days ago", 0), (NEXT_MON, "4 days ago", 0), (NEXT_TUE, "5 days ago", 1)],
    ids=["Sunday", "Monday", "Tuesday"],
)
def test_what_came_on_a_thursday_is_late_on_tuesday_for_every_page(monkeypatch, today, ago, late):
    """The days are told as days, and late is counted in working days."""
    college()
    tr.moving_clock(monkeypatch, at=at(today, 9))
    section("CS211", "M1", 30, 10, programmes=("CS",))
    student(NO + 1)
    case = send(NO + 1, add("CS211", "M1"))
    TimetableRequest.objects.filter(pk=case.pk).update(created_at=at(THU, 12))
    client = head()

    opens = f"{LIST}?tab=open&department=CS&long=1" if late else ""
    assert figures(band(client))["long"] == (str(late), f"the oldest came {ago}", opens)
    assert read_page(client, SUMS).figures["long"] == (str(late), f"the oldest came {ago}")
    listed = read_page(client, LIST, tab="open", long="1")
    assert (case.reference in listed.html) is bool(late)
