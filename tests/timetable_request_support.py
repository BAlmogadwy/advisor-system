"""A made-up student who sends a timetable, and the staff who answer it.

Built on `student_planner_support`: the timetable is made by the real solver and sent through
the real service, so what the tests read is what a student's request really holds.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.utils import timezone

from core.models import Student, TimetableRequest
from core.services import timetable_request as requests
from core.services import timetable_request_staff as staff_service
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)
from tests import student_planner_support as sp
from tests.test_student_plan import Page, open_page

#: The advisor ids are made up, in the university's own shape.
ADVISOR = "9001"
OTHER_ADVISOR = "9002"
#: Switched on for every test here; production has them off.
SWITCHES = {
    "TIMETABLE_REQUESTS_ENABLED": True,
    "TIMETABLE_REQUESTS_ACCEPTING": True,
    "TIMETABLE_REQUESTS_PROGRAMMES": (),
    "TIMETABLE_REQUESTS_REOPEN_DAYS": 14,
}


def switch_on(settings: Any, **changes: Any) -> None:
    for name, value in {**SWITCHES, **changes}.items():
        setattr(settings, name, value)


#: Noon of a Thursday in Madinah. The three days before it are working days, so what came three
#: days before is late, whatever day the tests run on.
THURSDAY = datetime(2026, 12, 31, 9, tzinfo=UTC)


def moving_clock(monkeypatch: pytest.MonkeyPatch, *, at: datetime | None = None) -> None:
    """Make no two moments alike. Windows reads its clock in steps of 16 ms, so two writes of a
    test could carry one time there, which two requests to the server never do. ``at``: begin at
    this moment and not now, for what depends on the day of the week."""
    real = timezone.now
    ahead = at - real() if at else timedelta()
    last = [real() + ahead]

    def now() -> datetime:
        last[0] = max(real() + ahead, last[0] + timedelta(microseconds=1))
        return last[0]

    monkeypatch.setattr(timezone, "now", now)


def staff_user(
    username: str, role: str, *, advisor_id: str = "", departments: str = "", active: bool = True
) -> User:
    ensure_role_groups()
    user = User.objects.create_user(
        username, first_name=username.title(), last_name="Staff", is_active=active
    )
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.pk, advisor_id=advisor_id, departments=departments)
    return user


def make_people() -> SimpleNamespace:
    """The student's advisor, another one, the department, a super admin and a stranger."""
    Student.objects.filter(student_id=sp.SID).update(advisor_id=ADVISOR)
    Student.objects.filter(student_id=sp.OTHER_SID).update(advisor_id=OTHER_ADVISOR)
    return SimpleNamespace(
        advisor=staff_user("ttr-advisor", ROLE_ADVISOR, advisor_id=ADVISOR),
        other=staff_user("ttr-other", ROLE_ADVISOR, advisor_id=OTHER_ADVISOR),
        department=staff_user("ttr-department", ROLE_GENERAL_ADVISOR, departments=sp.PROGRAM),
        elsewhere=staff_user("ttr-elsewhere", ROLE_GENERAL_ADVISOR, departments="ZZZ"),
        admin=staff_user("ttr-admin", ROLE_SUPER_ADMIN),
        committee=staff_user("ttr-committee", ROLE_EXAM_COMMITTEE, departments=sp.PROGRAM),
    )


def staff(user: User) -> staff_service.Staff:
    found = staff_service.staff_of(user)
    assert found is not None
    return found


def client_of(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


def plan(*add: str, sid: int = sp.SID, **choices: Any) -> tuple[Page, dict[str, Any]]:
    """The planner as the student has it after choosing ``add`` and asking for timetables."""
    page = open_page(sid)
    page.save(*add, **choices)
    return page, page.build()


def option_with(body: dict[str, Any], **sections: str) -> dict[str, Any]:
    """The first timetable that has each named course in the section given ('' for any)."""
    for option in body["alternatives"]:
        placed = {row["course_code"]: row["section"] for row in option["courses"]}
        if all(
            code in placed and section in ("", placed[code]) for code, section in sections.items()
        ):
            return option
    raise AssertionError(f"no timetable with {sections}: {body['alternatives']}")


def send(
    page: Page, body: dict[str, Any], option: dict[str, Any], *, sid: int = sp.SID, **more: Any
) -> TimetableRequest:
    return requests.send(
        student_id=sid,
        draft_id=page.draft_id,
        option_key=option["key"],
        draft_version=body["draft"]["version"],
        **more,
    )


def sent_request(*add: str, note: str = "", sid: int = sp.SID, **choices: Any) -> TimetableRequest:
    """A request as the student sends it: the first timetable with every course asked for."""
    page, body = plan(*add, sid=sid, **choices)
    return send(page, body, option_with(body, **dict.fromkeys(add, "")), sid=sid, note=note)


def marks(case: TimetableRequest, **answers: str) -> dict[str, tuple[str, str]]:
    """Marks as a page posts them: ``SP211="DONE"``, ``SP212="NOT_POSSIBLE:FULL"``."""
    posted = {}
    for change in case.changes.all():
        if change.course_code in answers:
            answer, _, reason = answers[change.course_code].partition(":")
            posted[str(change.pk)] = (answer, reason)
    assert len(posted) == len(answers), (sorted(answers), list(case.changes.all()))
    return posted


def answers_of(case: TimetableRequest) -> dict[str, str]:
    """Each change and its mark, in order."""
    return {
        change.course_code: ":".join(filter(None, (change.answer, change.answer_reason)))
        for change in case.changes.all()
    }


def finish(case: TimetableRequest, user: User, *, message: str = "", **answers: str) -> None:
    """The advisor answers every change and tells the student."""
    case.refresh_from_db()
    staff_service.finish(
        staff(user),
        case.reference,
        version=case.version,
        marks=marks(case, **answers),
        message=message,
    )
    case.refresh_from_db()
