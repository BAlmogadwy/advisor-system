"""``manage.py access``: from the older roles to the new ones, and the ways back.

The older accounts here are written by hand with the group and department text they have
in the database, and each is looked at after the conversion.
"""

from __future__ import annotations

import ast
import json
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from core.models import ExamRunArea, ExamTimetableRun, Programme, RoleAssignment, UserScope
from core.services import rbac
from core.services.access import writer
from core.services.access.display import roles_in_words
from core.services.access.resolver import access_of, today
from core.services.access.targets import exam_run_area
from core.services.rbac import ensure_role_groups
from tests.access_kit import (
    ACTOR,
    college,
    department,
    exam_run,
    keep_superuser,
    person,
    programme,
    role,
)

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parents[1]


def access(*args: str) -> str:
    out = StringIO()
    call_command("access", *args, stdout=out)
    return out.getvalue()


def old_account(username: str, group: str = "", departments: str = "", **scope) -> User:
    ensure_role_groups()
    user = User.objects.create_user(username=username, password=None)
    if group:
        user.groups.add(Group.objects.get(name=group))
    UserScope.objects.update_or_create(user=user, defaults={"departments": departments, **scope})
    return user


@pytest.fixture
def old_accounts():
    keep_superuser()
    old_account("boss", "SUPER_ADMIN")
    old_account("general.is", "GENERAL_ACADEMIC_ADVISOR", "IS, IS2")
    old_account("general.none", "GENERAL_ACADEMIC_ADVISOR")
    old_account("general.odd", "GENERAL_ACADEMIC_ADVISOR", "IS,XX")
    old_account("exams", "EXAM_COMMITTEE")
    old_account("advisor.one", "ADVISOR", advisor_id="9001")
    old_account("a.student", "STUDENT", student_id=4470001)
    old_account("nobody")


def roles_of(username: str) -> list[str]:
    user = User.objects.get(username=username)
    return [spec.words() for spec in writer.specs_of(user.pk)]


def test_the_plan_says_everything_and_changes_nothing(old_accounts):
    said = access("plan")
    lines = {line.split()[1].rstrip(":"): line for line in said.splitlines()}
    assert lines["boss"].startswith("same")
    assert lines["general.is"].startswith("loses")
    assert lines["general.none"].startswith("asks")
    assert lines["general.odd"].startswith("asks") and "XX" in lines["general.odd"]
    assert lines["exams"].startswith("same")
    assert lines["advisor.one"].startswith("same")
    assert lines["a.student"].startswith("skip")
    assert lines["nobody"].startswith("skip")
    assert not RoleAssignment.objects.exists()


def test_the_conversion_gives_each_account_what_the_plan_said(old_accounts):
    access("convert")
    assert roles_of("boss") == ["superuser"]
    assert roles_of("general.is") == ["general_advisor [IS, IS2]"]
    assert roles_of("exams") == ["exam_committee [college]"]
    assert roles_of("advisor.one") == ["advisor"]
    for left_out in ("general.none", "general.odd", "a.student", "nobody"):
        assert roles_of(left_out) == []
    # The old groups stay until the switch, so the old rules go on as they were.
    assert User.objects.get(username="general.is").groups.get().name == "GENERAL_ACADEMIC_ADVISOR"


def test_an_advisor_who_had_another_role_keeps_their_students(old_accounts):
    """The older roles were one for each account; who advises whom comes from the portal."""
    linked = UserScope.objects.filter(user__username__in=["general.is", "general.none", "boss"])
    linked.update(advisor_id="9002")
    lines = {line.split()[1].rstrip(":"): line for line in access("plan").splitlines()}
    said = {name for name, line in lines.items() if "an advisor's account: also Advisor" in line}
    assert said == {"general.is", "boss"}
    access("convert")
    assert roles_of("general.is") == ["advisor", "general_advisor [IS, IS2]"]
    assert roles_of("boss") == ["advisor", "superuser"]
    assert roles_of("general.none") == []  # asked about, as before
    assert set(linked.values_list("advisor_id", flat=True)) == {"9002"}


def test_the_conversion_can_run_again_and_leaves_a_later_edit_alone(old_accounts):
    access("convert")
    user = User.objects.get(username="general.is")
    writer.set_roles(ACTOR, user.pk, [role("head", department("IS"))])
    assert "0 accounts converted" in access("convert")
    assert roles_of("general.is") == ["head [IS]"]


def test_somebody_whose_roles_were_ended_does_not_get_them_back(old_accounts):
    access("convert")
    user = User.objects.get(username="general.is")
    writer.set_roles(ACTOR, user.pk, [])
    access("convert")
    assert roles_of("general.is") == []


def test_a_former_general_advisor_is_made_head_by_name(old_accounts):
    access("convert", "--role", "general.is=head")
    assert roles_of("general.is") == ["head [IS, IS2]"]


@pytest.mark.parametrize("choice", ["exams=head", "nobody=head", "missing=head", "general.is"])
def test_a_role_is_chosen_for_former_general_advisors_only(old_accounts, choice):
    with pytest.raises(CommandError):
        access("convert", "--role", choice)
    assert not RoleAssignment.objects.exists()


def test_a_role_that_covers_students_is_not_given_by_a_wrong_name(old_accounts):
    """``superuser`` is never one of the choices."""
    assert "asks" in access("convert", "--role", "general.is=superuser")
    assert roles_of("general.is") == []


def test_who_lists_the_accounts_with_a_role():
    person("head.is", role("head", department("IS", "M")))
    person("no.role")
    said = access("who")
    assert "head.is: head [IS:M]" in said
    assert "the-superuser (emergency superuser): -" in said
    assert "no.role" not in said
    assert "no.role: -" in access("who", "no.role")


@pytest.mark.parametrize(
    "roles, group",
    [
        ([role("superuser")], "SUPER_ADMIN"),
        ([role("exam_committee", college())], "EXAM_COMMITTEE"),
        ([role("exam_committee", college("M"))], None),
        ([role("exam_committee", department("IS"))], None),
        ([role("exam_committee", college(), ends_on=today() + timedelta(days=3))], None),
        ([role("head", college())], None),
        ([role("vice_dean", college())], None),
        ([role("general_advisor", department("IS"))], None),
        ([role("timetable_committee", department("IS"))], None),
        ([role("head", department("IS")), role("advisor")], "ADVISOR"),
        ([], None),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_going_back_never_gives_more_than_the_present_roles(settings, roles, group):
    """The older groups worked in every department, so a department role gets none."""
    user = person("somebody", *roles)
    ensure_role_groups()
    user.groups.set(Group.objects.filter(name="GENERAL_ACADEMIC_ADVISOR"))
    said = access("old-groups")
    assert f"somebody: GENERAL_ACADEMIC_ADVISOR -> {group or '-'}" in said
    assert user.groups.get().name == "GENERAL_ACADEMIC_ADVISOR", "only --apply changes it"
    access("old-groups", "--apply")
    assert list(user.groups.values_list("name", flat=True)) == ([group] if group else [])
    assert "somebody" not in access("old-groups")


def test_the_way_back_in_for_a_superuser(settings):
    settings.ACCESS_ROLES_ENABLED = True
    user = person("locked.out", role("head", department("IS")))
    User.objects.filter(pk=user.pk).update(is_active=False)
    access("restore-superuser", "locked.out")
    user = User.objects.get(pk=user.pk)
    assert access_of(user).is_superuser
    client = Client()
    client.force_login(user)
    assert client.get(reverse("user_management_page")).status_code == 200
    assert roles_of("locked.out") == ["head [IS]", "superuser"]


def test_a_student_account_is_never_made_a_superuser(old_accounts):
    with pytest.raises(CommandError):
        access("restore-superuser", "a.student")
    with pytest.raises(CommandError):
        access("restore-superuser", "no.such.account")


def test_a_programme_moves_only_with_apply_and_names_whose_access_changes():
    person("head.is", role("head", department("IS")))
    person("only.ds", role("head", programme("DS")))
    person("head.cs", role("head", department("CS")))
    said = access("move-programme", "DS", "IS")
    assert "access changes: head.is" in said
    assert "only.ds" not in said and "head.cs" not in said
    assert Programme.objects.get(code="DS").department.code == "AIDS"
    access("move-programme", "DS", "IS", "--apply")
    assert Programme.objects.get(code="DS").department.code == "IS"
    for wrong in (("ZZ", "IS"), ("DS", "ZZ")):
        with pytest.raises(CommandError):
            access("move-programme", *wrong)


def test_converting_changes_nothing_while_the_older_rules_decide(old_accounts):
    """Not the groups, and not the door to Django's own admin pages."""
    User.objects.filter(username="general.is").update(is_staff=True)
    access("convert")
    user = User.objects.get(username="general.is")
    assert user.is_staff
    assert user.groups.get().name == "GENERAL_ACADEMIC_ADVISOR"


def test_going_back_leaves_the_admin_pages_to_superusers():
    User.objects.filter(pk=person("head.is", role("head", department("IS"))).pk).update(
        is_staff=True
    )
    User.objects.filter(pk=person("boss", role("superuser")).pk).update(is_staff=True)
    said = access("old-groups")
    assert "head.is: Django admin pages -> -" in said
    access("old-groups", "--apply")
    assert not User.objects.get(username="head.is").is_staff
    assert User.objects.get(username="boss").is_staff


def test_whom_an_exam_timetable_covers_is_read_again():
    """An older version saves a run, or saves over one, and does not keep whom it covers."""
    changed = exam_run("Changed", ["IS"], ["M"])
    unknown = exam_run("Unknown", ["CS"], ["F"])
    kept = exam_run("Kept", ["DS"], ["M"])
    wider = json.dumps({"enrollment_scope": {"programs": ["CS"], "sections": ["M", "F"]}})
    ExamTimetableRun.objects.filter(pk=changed.pk).update(result_json=wider)
    ExamRunArea.objects.filter(run=unknown).delete()
    assert "2 exam timetables" in access("exam-areas")
    assert exam_run_area(changed.pk) == {("CS", "M"), ("CS", "F")}
    assert exam_run_area(unknown.pk) == {("CS", "F")}
    assert exam_run_area(kept.pk) == {("DS", "M")}
    assert "0 exam timetables" in access("convert")


def test_a_role_of_an_emptied_department_is_not_called_an_advisors():
    head = person("head.ds", role("head", department("IS")))
    for code in ("IS", "IS2"):
        access("move-programme", code, "CS", "--apply")
    held = access_of(User.objects.get(pk=head.pk))
    assert roles_in_words(held) == "Head of department: no programme"
    assert roles_in_words(held, arabic=True).endswith("لا برامج")
    advisor = access_of(person("advisor", role("advisor"), advisor_id="9001"))
    assert roles_in_words(advisor) == "Advisor: own students"


# ── The older names do not spread ────────────────────────────────

#: How often each file outside the package compares an older role name. A number may only
#: get smaller: new code asks for an ability (``core.services.access``).
OLD_COMPARISONS: dict[str, int] = {
    "core/advisor_views.py": 2,
    "core/auth_views.py": 3,
    "core/authz.py": 1,
    "core/dev_student_advisor_lab_views.py": 1,
    "core/exam_views.py": 4,
    "core/instructor_views.py": 2,
    "core/management/commands/access.py": 1,
    "core/middleware.py": 1,
    "core/planner_job_views.py": 1,
    "core/planner_views.py": 1,
    "core/portfolio_views.py": 1,
    "core/profile_views.py": 1,
    "core/section_plan_views.py": 1,
    "core/services/advisor_inbox.py": 2,
    "core/services/advisor_principal.py": 4,
    "core/services/advisor_remote_boundary.py": 1,
    "core/services/advisor_turn.py": 1,
    "core/services/advisors.py": 2,
    "core/services/dashboard_command_center.py": 4,
    "core/services/llm_remote_privacy.py": 1,
    "core/services/policy.py": 11,
    "core/services/rbac.py": 7,
    "core/services/section_moves_page.py": 1,
    "core/services/sign_in_records.py": 1,
    "core/services/student_advisor_v2.py": 2,
    "core/services/timetable_feedback_staff.py": 5,
    "core/services/timetable_mutation_guard.py": 1,
    "core/services/timetable_request_staff.py": 2,
    "core/services/virtual_advisor.py": 7,
    "core/services/virtual_advisor_capabilities.py": 12,
    "core/settings_views.py": 1,
    "core/sidebar_context.py": 9,
    "core/staff_timetable_feedback_views.py": 2,
    "core/student_auth_views.py": 6,
    "core/student_timetable_feedback_views.py": 1,
    "core/timetable_workspace_views.py": 1,
    "core/user_admin_views.py": 11,
    "core/views.py": 6,
    "core/virtual_advisor_views.py": 1,
}


OLD_NAMES = {name for name in vars(rbac) if name.startswith("ROLE_")}


def _compares_a_role(node: ast.AST) -> bool:
    if not isinstance(node, ast.Compare):
        return False
    names = {
        part.id
        for side in (node.left, *node.comparators)
        for part in ast.walk(side)
        if isinstance(part, ast.Name)
    }
    return bool(names & OLD_NAMES)


def test_no_new_code_compares_the_name_of_a_role():
    found = {}
    for path in sorted((ROOT / "core").rglob("*.py")):
        name = path.relative_to(ROOT).as_posix()
        if name.startswith(("core/services/access/", "core/migrations/")):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if number := sum(_compares_a_role(node) for node in ast.walk(tree)):
            found[name] = number
    assert found == OLD_COMPARISONS
