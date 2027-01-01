"""Who advises whom is what the university's portal says.

So an advisor's account stays theirs, and goes on working as their advisor, whatever roles it
is given or loses here; and no page changes whose student somebody is.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from io import StringIO
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import CommandError, call_command
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.urls import reverse

from core.models import AcademicAdvisor, AuditLog, Person, RoleAssignment, Student, UserScope
from core.services import people_names
from core.services.access import writer
from core.services.access.catalogue import AREA_ROLES
from core.services.access.resolver import today
from core.services.policy import require_student_scope
from core.services.rbac import ROLE_NAMES, ensure_role_groups, set_user_scope
from core.services.timetable_feedback_staff import accounts_holding
from tests.access_kit import ACTOR, college, department, keep_superuser, person, role, student

pytestmark = pytest.mark.django_db

PASSWORD = "a-Password-only-for-tests-7"
OTHER_ROLES = sorted(set(RoleAssignment.Role.values) - {"advisor"})
COLLEGE = [{"kind": "college", "code": "", "side": "B"}]


@pytest.fixture(autouse=True)
def _on(settings):
    settings.ACCESS_ROLES_ENABLED = True
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def boss() -> Client:
    user = keep_superuser()
    user.set_password(PASSWORD)
    user.save()
    client = Client()
    client.force_login(user)
    return client


def advisor(number: str, name: str) -> Person:
    owner = people_names.new_person(name, source="portal")
    AcademicAdvisor.objects.create(
        advisor_id=number,
        full_name=name,
        person=owner,
        department="CS",
        email=f"{number}@x.test",
    )
    return owner


@pytest.fixture
def sami() -> User:
    """The account of advisor no. 3, who has two students."""
    advisor("3", "Sami Alpha")
    student(1, advisor_id="3")
    student(2, "IS", advisor_id="3")
    return person("sami", role("advisor"), advisor_id="3")


def posted(name: str) -> dict[str, Any]:
    return {"role": name, "areas": COLLEGE if name in AREA_ROLES else []}


def ask(client: Client, what: str, user: User, *roles: str, **more: Any) -> HttpResponse:
    """The page's Review ("preview") or Save, as its script sends it."""
    body = {
        "version": UserScope.objects.get(user=user).access_version,
        "password": PASSWORD,
        "roles": [posted(name) for name in roles],
        **more,
    }
    address = reverse(f"person_{what}", args=[user.pk])
    return client.post(address, json.dumps(body), content_type="application/json")


def editor(client: Client, user: User, **headers: str) -> dict[str, Any]:
    page = client.get(reverse("person_page", args=[user.pk]), **headers)
    return page.context["editor"]


def held(user: User) -> list[str]:
    return sorted(one.role for one in writer.specs_of(user.pk))


def link(user: User) -> str:
    return UserScope.objects.get(user=user).advisor_id


def assert_still_their_advisor(user: User) -> None:
    """The account, the list of people, the students' requests and the students' pages."""
    assert link(user) == "3"
    assert Person.objects.get(advisor__advisor_id="3").user_id == user.pk
    assert accounts_holding("3") == 1
    request = RequestFactory().get("/")
    request.user = User.objects.get(pk=user.pk)
    assert [require_student_scope(request, one) for one in (1, 2)] == [None, None]
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {"3"}


# ── Any change of roles ──────────────────────────────────────────


@pytest.mark.parametrize("beside", [True, False], ids=["beside advisor", "instead of advisor"])
@pytest.mark.parametrize("name", OTHER_ROLES)
def test_another_role_leaves_an_advisor_their_students(boss, sami, name, beside):
    roles = [name, "advisor"] if beside else [name]
    assert ask(boss, "save", sami, *roles, advisor_id="").status_code == 200
    assert held(sami) == sorted(["advisor", name])
    assert_still_their_advisor(sami)
    # ... and taking it away again, with everything else.
    assert ask(boss, "save", sami, advisor_id="").status_code == 200
    assert held(sami) == ["advisor"]
    assert_still_their_advisor(sami)


@pytest.mark.parametrize(
    "sent", [{}, {"advisor_id": None}, {"advisor_id": ""}, {"advisor_id": "9"}]
)
def test_what_is_sent_about_the_link_counts_for_nothing(boss, sami, sent):
    """A page opened before this rule has a button that empties the link."""
    advisor("9", "Mona Beta")
    assert ask(boss, "save", sami, "general_advisor", "advisor", **sent).status_code == 200
    assert_still_their_advisor(sami)
    assert Person.objects.get(advisor__advisor_id="9").user_id is None


def test_an_advisors_role_has_no_last_day(sami):
    writer.set_roles(ACTOR, sami.pk, [role("advisor", ends_on=today() + timedelta(1))])
    assert [one.ends_on for one in writer.specs_of(sami.pk)] == [None]
    # One that was given a last day before this rule loses it with the next change.
    RoleAssignment.objects.filter(user=sami).update(ends_on=today())
    writer.set_roles(ACTOR, sami.pk, [role("head", college())])
    assert {one.role: one.ends_on for one in writer.specs_of(sami.pk)} == {
        "advisor": None,
        "head": None,
    }
    # Any other role, and the role Advisor of an account of nobody, still may have one.
    day = today() + timedelta(1)
    other = person("other", role("advisor", ends_on=day))
    assert [one.ends_on for one in writer.specs_of(other.pk)] == [day]


@pytest.mark.parametrize("roles", [(), ("advisor",), ("head",), ("advisor", "head")])
@pytest.mark.parametrize("chosen", ["", "9"])
@pytest.mark.parametrize("linked", [True, False])
def test_the_review_says_what_the_save_does(sami, linked, chosen, roles):
    advisor("9", "Mona Beta")
    user = sami if linked else person("other", role("exam_committee", college()))
    specs = [role(name, *([college()] if name in AREA_ROLES else [])) for name in roles]
    before = link(user)
    seen = writer.review(user.pk, specs, advisor_id=chosen)
    assert (link(user), held(user)) == (before, ["advisor"] if linked else ["exam_committee"])
    writer.set_roles(ACTOR, user.pk, specs, advisor_id=chosen)
    assert seen.advisor == (before, link(user)) == (before, before or chosen)
    assert {one.words() for one in seen.after} == {one.words() for one in writer.held_by(user)}
    assert ("advisor" in held(user)) is (bool(link(user)) or "advisor" in roles)


# ── The page ─────────────────────────────────────────────────────


def test_the_page_says_whose_account_it_is_and_offers_nobody_else(boss, sami):
    advisor("9", "Mona Beta")
    page = editor(boss, sami)
    assert (page["advisor"]["name"], page["advisor"]["places"]) == ("Advisor no. 3", ["2 students"])
    assert page["advisors"] == []
    page = editor(boss, sami, HTTP_ACCEPT_LANGUAGE="ar")
    assert (page["advisor"]["name"], page["advisor"]["places"]) == ("مرشد رقم 3", ["الطلاب: 2"])
    seen = ask(boss, "preview", sami, "head").json()
    assert (seen["advisor"], seen["warnings"]) == ("", [])
    assert [one["kind"] for one in seen["changes"]] == ["given"]


def test_an_account_from_before_the_rule_shows_what_it_holds_until_a_save(boss, sami):
    """The older page could leave it with the number and without the role."""
    RoleAssignment.objects.filter(user=sami).delete()
    page = editor(boss, sami)
    assert (page["held"], page["advisor"]["name"]) == ([], "Advisor no. 3")
    seen = ask(boss, "preview", sami, "head").json()
    assert sorted((one["kind"], one["role"]) for one in seen["changes"]) == [
        ("given", "Advisor"),
        ("given", "Head of department"),
    ]
    assert ask(boss, "save", sami, "head").status_code == 200
    assert held(sami) == ["advisor", "head"]
    assert_still_their_advisor(sami)


def test_the_advisor_of_an_account_of_nobody_is_chosen_once(boss, sami):
    """From those who have no account; who has one keeps it."""
    advisor("9", "Mona Beta")
    advisor("8", "Huda Gamma")
    mona = person("mona", role("head", college()))
    page = editor(boss, mona)
    assert page["advisor"] is None
    assert [one["id"] for one in page["advisors"]] == ["8", "9"]
    for what in ("preview", "save"):
        for taken in ("3", "no-one"):
            answer = ask(boss, what, mona, "head", advisor_id=taken)
            assert (answer.status_code, answer.json()["code"]) == (400, "ADVISOR_UNKNOWN")
    assert (link(mona), held(mona)) == ("", ["head"])
    seen = ask(boss, "preview", mona, "head", advisor_id="9").json()
    assert seen["advisor"] == "Mona Beta"
    assert "Check the name: once it is saved, it cannot be changed here." in seen["warnings"]
    assert ask(boss, "save", mona, "head", advisor_id="9").status_code == 200
    assert (link(mona), held(mona)) == ("9", ["advisor", "head"])
    assert Person.objects.get(advisor__advisor_id="9").user_id == mona.pk
    assert ask(boss, "save", mona, "head", advisor_id="8").status_code == 200
    assert (link(mona), Person.objects.get(advisor__advisor_id="8").user_id) == ("9", None)
    assert_still_their_advisor(sami)


def test_a_new_account_of_an_advisor_works_as_theirs_at_once(boss):
    advisor("9", "Mona Beta")
    body = {"username": "mona", "first_password": PASSWORD, "name": "Mona Beta"}
    answer = boss.post(reverse("person_create"), json.dumps(body), content_type="application/json")
    assert answer.status_code == 200, answer.content
    mona = User.objects.get(username="mona")
    assert (link(mona), held(mona)) == ("9", ["advisor"])


# ── The ways back, for the server and the repairs ────────────────


def access(*args: str) -> str:
    out = StringIO()
    call_command("access", *args, stdout=out)
    return out.getvalue()


def test_the_server_corrects_whose_account_it_is(sami):
    advisor("9", "Mona Beta")
    said = access("link", "sami", "9")
    theirs, hers = (
        "advisor no. 3 (Sami Alpha, students: 2)",
        "advisor no. 9 (Mona Beta, students: 0)",
    )
    assert said == f"sami: {theirs} -> {hers}. Nothing changed; add --apply to save it.\n"
    assert_still_their_advisor(sami)

    assert access("link", "sami", "9", "--apply") == f"sami: {theirs} -> {hers}. Saved.\n"
    assert (link(sami), held(sami)) == ("9", ["advisor"])
    assert Person.objects.get(user=sami).name == "Mona Beta"
    told = AuditLog.objects.filter(action="access.roles").latest("pk")
    assert json.loads(told.details_json)["advisor_link"] == ["3", "9"]
    # Whose students they are is not for this command.
    assert set(Student.objects.values_list("advisor_id", flat=True)) == {"3"}

    access("link", "sami", "none", "--apply")
    assert (link(sami), held(sami)) == ("", ["advisor"])
    assert not Person.objects.filter(user=sami).exists()


def test_the_server_names_who_shares_an_advisor_and_refuses_what_it_does_not_know(sami):
    head = person("head", role("head", department("CS")))
    assert access("link", "head", "3").startswith("linked to the same advisor: sami\nhead: no ad")
    for wrong in (("head", "77"), ("missing", "3")):
        with pytest.raises(CommandError):
            access("link", *wrong, "--apply")
    assert (link(head), held(head)) == ("", ["head"])
    # An account whose number nobody has any more can be put right.
    UserScope.objects.filter(user=head).update(advisor_id="404")
    assert "advisor no. 404 (not on the list, students: 0) -> no ad" in access(
        "link", "head", "none"
    )


def test_the_server_links_an_account_that_was_never_saved_here(sami):
    advisor("9", "Mona Beta")
    fresh = User.objects.create_user("fresh", password=None)
    assert not UserScope.objects.filter(user=fresh).exists()
    assert access("link", "fresh", "9").startswith("fresh: no advisor -> advisor no. 9 (")
    assert not UserScope.objects.filter(user=fresh).exists()
    access("link", "fresh", "9", "--apply")
    assert (link(fresh), held(fresh)) == ("9", ["advisor"])
    # The same number again gives back a role that is missing.
    RoleAssignment.objects.filter(user=fresh).delete()
    access("link", "fresh", "9", "--apply")
    assert (link(fresh), held(fresh)) == ("9", ["advisor"])


def test_the_server_links_only_while_the_roles_decide(settings, sami):
    """Else the role it writes would make ``access convert`` pass the account by."""
    head = person("head", role("head", department("CS")))
    RoleAssignment.objects.all().delete()
    settings.ACCESS_ROLES_ENABLED = False
    for number in ("3", "none"):
        with pytest.raises(CommandError, match="rbac_seed"):
            access("link", "head", number, "--apply")
    assert (link(head), RoleAssignment.objects.count()) == ("", 0)


# ── Other doors ──────────────────────────────────────────────────


@pytest.mark.parametrize("name", ROLE_NAMES)
def test_the_older_page_keeps_the_link_as_well(settings, boss, name):
    settings.ACCESS_ROLES_ENABLED = False
    ensure_role_groups()
    users = [User.objects.create_user(one, password=None) for one in ("linked", "nobodys")]
    for user in users:
        user.groups.add(Group.objects.get(name="ADVISOR"))
    set_user_scope(users[0].pk, advisor_id="3", departments="CS")
    for user, sent in ((users[0], ""), (users[0], "9"), (users[1], "9")):
        body = {"username": user.username, "role": name, "advisor_id": sent, "departments": "IS"}
        answer = boss.post(
            reverse("users_update_role"), json.dumps(body), content_type="application/json"
        )
        assert answer.status_code == 200, answer.content
    assert link(users[0]) == "3"
    assert link(users[1]) == ("" if name == "EXAM_COMMITTEE" else "9")


def test_the_older_command_keeps_the_link_unless_it_is_given_another(settings, sami):
    settings.ACCESS_ROLES_ENABLED = False
    call_command("rbac_seed", "sami", "--role", "SUPER_ADMIN", stdout=StringIO())
    assert link(sami) == "3"
    call_command("rbac_seed", "sami", "--role", "ADVISOR", "--advisor-id", "9", stdout=StringIO())
    assert link(sami) == "9"


def test_djangos_own_pages_show_a_students_advisor_and_do_not_change_it(boss, sami):
    address = reverse("admin:core_student_change", args=[1])
    page = boss.get(address)
    assert 'name="advisor_id"' not in page.content.decode()
    form = page.context["adminform"].form
    now = {name: "" if value is None else value for name, value in form.initial.items()}
    answer = boss.post(address, {**now, "name": "Another Name", "advisor_id": "9"})
    assert answer.status_code == 302
    one = Student.objects.get(pk=1)
    assert (one.name, one.advisor_id) == ("Another Name", "3")


def test_nobody_assigns_students_by_hand(boss, sami):
    advisor("9", "Mona Beta")
    body = json.dumps({"mappings": [{"student_id": 1, "advisor_id": "9"}]})
    answer = boss.post("/ops/advisors/assign-students/", body, content_type="application/json")
    assert answer.status_code == 404
    assert Student.objects.get(pk=1).advisor_id == "3"
    page = boss.get(reverse("dashboard")).content.decode()
    panel = page.split('id="advisoradmin"')[1].split('class="panel')[1]
    fields = set(re.findall(r'<(?:input|textarea|button|select)\b[^>]*\bid="(\w+)"', panel))
    assert fields == {
        *("advId", "advName", "advEmail", "advDept", "advSave"),
        *("advSeedBtn", "advSeedPassword", "advSeedPasswordAgain"),
        *("advSeedConfirmBtn", "advSeedCancelBtn"),
    }
