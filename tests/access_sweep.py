"""The existing tests with the roles switched on: ``ACCESS_ROLES_SWEEP=1 pytest ...``.

An account a test made the old way (a group and a department text) is read as the role
it would be converted to, so thousands of older checks also run through the gate, the
write guard and the new queries. A former general advisor counts as a head of
department, and works in every timetable as before: these tests' timetables name no
programme. What the new rules refuse on purpose is listed in ``KNOWN``, with the reason.
"""

from __future__ import annotations

import os
import re

from django.contrib.auth.models import User

from core.services.access import catalogue as can
from core.services.access import exam_area, resolver, targets, write_guard
from core.services.access.resolver import SIDES, Access, Grant, pairs_of
from core.services.access.targets import codes_of

ON = os.environ.get("ACCESS_ROLES_SWEEP") == "1"

#: What is different on purpose with the roles on: the tests (a pattern of their ids)
#: and the reason. They run and may fail; any other failure of the sweep is a mistake.
KNOWN: tuple[tuple[str, str], ...] = ()


def known(nodeid: str) -> str:
    """Why this test may fail with the roles on, or nothing."""
    return next((why for pattern, why in KNOWN if re.search(pattern, nodeid)), "")


class _Anywhere(Grant):
    """Works on every timetable, also on one that names no programme."""

    def covers(self, wanted) -> bool:
        return True

    touches = covers


_EVERY_TIMETABLE = frozenset(
    ability for ability in can.ABILITIES if ability.split(".")[0] in {"timetable", "sections"}
)
_COLLEGE = pairs_of([resolver.ANY_PROGRAMME])
_resolve, _accounts = resolver.resolve, resolver.advisor_accounts
_area_of, _job_area = exam_area.area_of, targets.exam_job_area


def _from_old_group(user, scope) -> Access:
    groups = set(user.groups.values_list("name", flat=True))
    advisor_id = str(scope.advisor_id or "").strip() if scope else ""
    own = ""
    if "SUPER_ADMIN" in groups:
        role, grants = "staff", (Grant("superuser", can.ABILITIES, everything=True),)
    elif "STUDENT" in groups and scope is not None and scope.student_id is not None:
        return Access(user.pk, "student", (), "", int(scope.student_id), 0)
    elif "EXAM_COMMITTEE" in groups:
        abilities = can.BUNDLES["exam_committee"]
        role, grants = "staff", (Grant("exam_committee", abilities, college_sides=SIDES),)
    elif "GENERAL_ACADEMIC_ADVISOR" in groups:
        codes = codes_of(str(scope.departments or "").replace(";", ",")) if scope else ()
        head = Grant("head", can.BUNDLES["head"] - _EVERY_TIMETABLE, pairs=pairs_of(codes))
        every = _Anywhere("timetable_committee", _EVERY_TIMETABLE, college_sides=SIDES)
        role, grants = "staff", (head, every)
    elif "ADVISOR" in groups:
        own = advisor_id
        grants = (Grant("advisor", can.BUNDLES["advisor"], advisor_id=advisor_id),)
        role = "staff"
    else:
        return resolver.NOBODY
    return Access(user.pk, role, grants, own, None, 0)


def resolve(user) -> Access:
    found = _resolve(user)
    if found.kind or not getattr(user, "is_authenticated", False) or not user.is_active:
        return found
    scope = resolver.UserScope.objects.filter(user_id=user.pk).first()
    if scope is not None and scope.staff_account:
        return found
    return _from_old_group(user, scope)


def advisor_accounts():
    old = resolver.UserScope.objects.filter(
        user__is_active=True, user__is_superuser=False, user__groups__name="ADVISOR"
    ).exclude(
        user__groups__name__in=[
            "SUPER_ADMIN",
            "GENERAL_ACADEMIC_ADVISOR",
            "EXAM_COMMITTEE",
            "STUDENT",
        ]
    )
    ids = [*old.values_list("pk", flat=True), *_accounts().values_list("pk", flat=True)]
    return resolver.UserScope.objects.filter(pk__in=ids)


def switch_on(settings, monkeypatch) -> None:
    from core.services import exam_jobs, timetable_feedback_staff
    from core.services.access import writer

    counted = writer.permanent_superusers

    def superusers() -> set[int]:
        old = User.objects.filter(is_active=True, groups__name="SUPER_ADMIN")
        return counted() | set(old.values_list("pk", flat=True))

    settings.ACCESS_ROLES_ENABLED = True
    monkeypatch.setattr(resolver, "resolve", resolve)
    monkeypatch.setattr(write_guard, "resolve", resolve)
    monkeypatch.setattr(resolver, "advisor_accounts", advisor_accounts)
    monkeypatch.setattr(writer, "permanent_superusers", superusers)
    # The old tests' exam timetables and jobs seldom say for whom they are.
    monkeypatch.setattr(exam_area, "area_of", lambda result: _area_of(result) or _COLLEGE)
    for module in (targets, exam_jobs):
        monkeypatch.setattr(
            module, "exam_job_area", lambda area, run_id: _job_area(area, run_id) or _COLLEGE
        )
    monkeypatch.setattr(timetable_feedback_staff, "advisor_accounts", advisor_accounts)
