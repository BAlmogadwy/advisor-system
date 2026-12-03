"""seed_advisors after the 2026-12-03 re-scrape (owner decisions of that day).

- One sign-in per advisor: re-seeding after a new intake used to add a second
  account (``name_2``) for an advisor who already had one.
- Usernames use the first, second and last name parts, so two people who share
  their first two names no longer collide.
- The portal's placeholder ``null`` is not an advisor.
- New accounts share one first password and must set their own at first sign-in.
"""

from __future__ import annotations

from io import StringIO

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command

from core.models import AcademicAdvisor, Student, UserScope
from core.services.rbac import ROLE_ADVISOR, ensure_role_groups, set_user_scope

pytestmark = pytest.mark.django_db

FIRST_PASSWORD = "SharedFirst!48213"
HARBI = "محمد عبدالله حمدي الحربي"
SAADI = "محمد عبدالله ضيف الله الصاعدي"


@pytest.fixture(autouse=True)
def _fast_test_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def _student(student_id: int, advisor: str, program: str = "AI") -> Student:
    return Student.objects.create(
        student_id=student_id,
        registration_no=str(student_id),
        name="Seed Student",
        nationality="Saudi",
        status="Active",
        gpa=3.0,
        total_registered_credits=30,
        total_earned_credits=30,
        current_registered_credits=15,
        program=program,
        section="M",
        advisor_id=advisor,
    )


def _seed(**options: object) -> str:
    out = StringIO()
    call_command("seed_advisors", stdout=out, **options)
    return out.getvalue()


def test_seed_makes_one_flagged_account_per_advisor_and_skips_null() -> None:
    _student(4100001, HARBI)
    _student(4100002, SAADI, program="DS")
    _student(4100003, "null")

    output = _seed(password=FIRST_PASSWORD)

    harbi = AcademicAdvisor.objects.get(full_name=HARBI)
    saadi = AcademicAdvisor.objects.get(full_name=SAADI)
    assert not AcademicAdvisor.objects.filter(full_name__iexact="null").exists()
    assert Student.objects.get(student_id=4100001).advisor_id == harbi.advisor_id
    assert Student.objects.get(student_id=4100002).advisor_id == saadi.advisor_id
    assert Student.objects.get(student_id=4100003).advisor_id == "null"
    assert "Skipped placeholder value(s) ['null'] on 1 student(s)" in output

    scopes = {
        scope.user.username: scope
        for scope in UserScope.objects.select_related("user").filter(
            user__groups__name=ROLE_ADVISOR
        )
    }
    assert set(scopes) == {"mhmd_abdallh_alhrby", "mhmd_abdallh_alsaady"}
    assert scopes["mhmd_abdallh_alhrby"].advisor_id == harbi.advisor_id
    assert scopes["mhmd_abdallh_alsaady"].advisor_id == saadi.advisor_id
    for scope in scopes.values():
        assert scope.password_change_required is True
        assert scope.user.check_password(FIRST_PASSWORD)


def test_reseed_keeps_the_advisors_account_instead_of_adding_a_second() -> None:
    _student(4100001, HARBI)
    _seed(password=FIRST_PASSWORD)
    account = User.objects.get(username="mhmd_abdallh_alhrby")
    UserScope.objects.filter(user=account).update(password_change_required=False)
    advisor_id = Student.objects.get(student_id=4100001).advisor_id

    _student(4100004, HARBI, program="DS")  # a new intake, stored by name
    output = _seed(password=FIRST_PASSWORD)

    assert Student.objects.get(student_id=4100004).advisor_id == advisor_id
    assert list(User.objects.filter(groups__name=ROLE_ADVISOR)) == [account]
    scope = UserScope.objects.get(user=account)
    assert scope.advisor_id == advisor_id
    assert scope.departments == "AI;DS"
    assert scope.password_change_required is False
    assert "keeps mhmd_abdallh_alhrby" in output


def test_new_advisor_ids_skip_an_id_a_stale_account_still_holds() -> None:
    ensure_role_groups()
    stale = User.objects.create_user(username="stale_advisor", password=FIRST_PASSWORD)
    stale.groups.add(Group.objects.get(name=ROLE_ADVISOR))
    set_user_scope(stale.id, advisor_id="5")
    _student(4100001, HARBI)

    _seed(password=FIRST_PASSWORD)

    assert Student.objects.get(student_id=4100001).advisor_id == "6"
    assert UserScope.objects.get(user=stale).advisor_id == "5"
    assert UserScope.objects.get(user__username="mhmd_abdallh_alhrby").advisor_id == "6"


def test_a_name_two_advisor_rows_share_is_skipped() -> None:
    for advisor_id in ("1", "2"):
        AcademicAdvisor.objects.create(
            advisor_id=advisor_id,
            full_name=HARBI,
            email=f"a{advisor_id}@example.test",
            department="AI",
        )
    _student(4100001, HARBI)

    output = _seed(password=FIRST_PASSWORD)

    assert "share this name; merge them first" in output
    assert Student.objects.get(student_id=4100001).advisor_id == HARBI
    assert not User.objects.filter(groups__name=ROLE_ADVISOR).exists()


def test_dry_run_writes_nothing_and_prints_no_password() -> None:
    _student(4100001, HARBI)
    Group.objects.all().delete()  # a dry run must not even create the role groups

    output = _seed(dry_run=True)

    assert "Dry run -- no changes made." in output
    assert "password" not in output.lower()
    assert not Group.objects.exists()
    assert not User.objects.exists()
    assert not AcademicAdvisor.objects.exists()
    assert Student.objects.get(student_id=4100001).advisor_id == HARBI
