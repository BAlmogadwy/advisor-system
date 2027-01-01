"""The people screens: the list, one person's roles, the account, and who gets there."""

from __future__ import annotations

import json
from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client
from django.urls import reverse

from core.models import (
    AcademicAdvisor,
    AuditLog,
    Person,
    Programme,
    RoleAssignment,
    UserScope,
)
from core.services.access import writer
from core.services.access.resolver import resolve, today
from core.services.access.structure import ensure_structure
from tests.access_kit import college, department, keep_superuser, person, programme, role, student

pytestmark = pytest.mark.django_db

OWN = "a-Password-only-for-tests-7"
FIRST = "First-word-for-tests-31"


@pytest.fixture(autouse=True)
def _on(settings):
    settings.ACCESS_ROLES_ENABLED = True
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def boss() -> Client:
    """The superuser's browser; their password is OWN."""
    user = keep_superuser()
    user.set_password(OWN)
    user.save()
    client = Client()
    client.force_login(user)
    return client


def post(client: Client, name: str, user: User | None, body: dict, **headers: str):
    url = reverse(name, args=[user.pk] if user else [])
    return client.post(url, json.dumps(body), content_type="application/json", **headers)


def spec(name: str, *areas: tuple[str, str, str], ends_on: str = "") -> dict:
    keys = ("kind", "code", "side")
    return {
        "role": name,
        "areas": [dict(zip(keys, one, strict=True)) for one in areas],
        "ends_on": ends_on,
    }


def version(user: User) -> int:
    scope = UserScope.objects.filter(user_id=user.pk).first()
    return scope.access_version if scope else 0


def words(user: User) -> list[str]:
    return sorted(one.words() for one in writer.specs_of(user.pk))


CS_BOTH = ("department", "CS", "B")

# ── Who gets there ───────────────────────────────────────────────


def test_only_a_superuser_reaches_any_of_the_people_pages():
    head = person("head", role("head", department("CS")))
    other = person("other", role("advisor"))
    client = Client()
    client.force_login(head)
    assert client.get(reverse("user_management_page")).status_code == 403
    assert client.get(reverse("person_page", args=[other.pk])).status_code == 403
    before = words(other)
    for name in ("preview", "save", "set_password", "set_active", "delete"):
        body = {"roles": [spec("head", CS_BOTH)], "version": version(other), "active": False}
        assert post(client, f"person_{name}", other, body).status_code == 403, name
    assert post(client, "person_create", None, {"username": "x"}).status_code == 403
    assert words(other) == before
    assert User.objects.get(pk=other.pk).is_active


def test_the_pages_are_closed_while_the_older_roles_decide(settings, boss):
    other = person("other", role("advisor"))
    settings.ACCESS_ROLES_ENABLED = False
    page = boss.get(reverse("person_page", args=[other.pk]))
    assert (page.status_code, page["Location"]) == (302, reverse("user_management_page"))
    assert post(boss, "person_save", other, {"roles": [], "version": 0}).status_code == 409
    assert b"ppFilters" not in boss.get(reverse("user_management_page")).content
    assert words(other) == ["advisor"]


def test_the_older_page_writes_nothing_while_the_new_roles_decide(boss):
    other = person("other", role("advisor"))
    body = {"username": "sneaky", "password": FIRST, "role": "SUPER_ADMIN"}
    for name in ("create", "update_role", "set_password", "set_active", "delete"):
        answer = post(boss, f"users_{name}", None, {**body, "user_id": other.pk})
        assert (answer.status_code, answer.json()["code"]) == (409, "USE_PEOPLE_PAGE"), name
    assert not User.objects.filter(username="sneaky").exists()
    assert User.objects.get(pk=other.pk).is_active


# ── The list ─────────────────────────────────────────────────────


@pytest.fixture
def staff() -> None:
    AcademicAdvisor.objects.create(
        advisor_id="7", full_name="Mona Saleh", email="mona@example.test", department="CS,CS2"
    )
    person("advisor.cs", role("advisor"), advisor_id="7")
    person("exam.cs.men", role("exam_committee", department("CS", "M")))
    person("exam.two", role("exam_committee", department("CS", "F"), department("IS", "M")))
    person("exam.college", role("exam_committee", college()))
    person("tt.cyp", role("timetable_committee", programme("CYP", "F")))
    person("nobody")
    gone = person("was.head", role("head", department("IS")))
    RoleAssignment.objects.filter(user=gone).update(ends_on=today() - timedelta(1))
    off = person("left.us", role("vice_dean", college()))
    User.objects.filter(pk=off.pk).update(is_active=False)
    student(4400001)
    pupil = User.objects.create_user("4400001")
    UserScope.objects.create(user=pupil, student_id=4400001)


EVERYBODY = {
    *("advisor.cs", "exam.cs.men", "exam.two", "exam.college", "tt.cyp"),
    *("nobody", "was.head", "left.us", "the-superuser"),
}


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("", EVERYBODY),
        ("q=mona", {"advisor.cs"}),
        ("q=EXAM.c", {"exam.cs.men", "exam.college"}),
        ("role=exam_committee", {"exam.cs.men", "exam.two", "exam.college"}),
        # one role must fit all of it: exam.two has CS for women only
        ("role=exam_committee&department=CS&side=M", {"exam.cs.men", "exam.college"}),
        ("role=exam_committee&department=IS", {"exam.two", "exam.college"}),
        ("department=CYP", {"tt.cyp", "exam.college", "left.us"}),
        # an advisor's role has no area: the department of their record counts
        ("department=CS", {"advisor.cs", "exam.cs.men", "exam.two", "exam.college", "left.us"}),
        ("role=superuser", {"the-superuser"}),
        ("role=head", set()),
        ("state=ended", {"was.head"}),
        ("state=none", {"nobody", "was.head"}),
        ("state=off", {"left.us"}),
        ("state=students", {"4400001"}),
        ("role=no-such-role&state=no-such-state", EVERYBODY),
    ],
)
def test_the_list_finds_exactly_these_accounts(staff, boss, query, found):
    page = boss.get(f"{reverse('user_management_page')}?{query}")
    assert page.status_code == 200
    assert {one["username"] for one in page.context["people"]} == found


def test_a_page_of_the_list_reads_the_same_number_of_times(staff, boss, django_assert_num_queries):
    from core.services.access import people

    users = list(people.accounts(people.Filters()))
    # The open terms, and five for the people however many they are.
    with django_assert_num_queries(6):
        people.lines(users, arabic=False)
    one = [User.objects.get(username="advisor.cs"), User.objects.get(username="exam.two")]
    with django_assert_num_queries(6):
        people.lines(one, arabic=True)


def test_the_account_of_a_deputy_has_its_own_name(boss):
    """It is linked to the number of another advisor, and still this person's."""
    AcademicAdvisor.objects.create(advisor_id="7", full_name="Sami Alpha", department="CS")
    deputy = person("mona", role("advisor"), advisor_id="7")
    Person.objects.create(name="Mona Beta", user=deputy)
    page = boss.get(f"{reverse('user_management_page')}?q=mona")
    assert [one["name"] for one in page.context["people"]] == ["Mona Beta"]
    assert boss.get(reverse("person_page", args=[deputy.pk])).context["person_name"] == "Mona Beta"


def test_an_ended_role_is_shown_as_ended(staff, boss):
    page = boss.get(f"{reverse('user_management_page')}?q=was.head").content.decode()
    assert "pp-chip is-ended" in page
    assert (today() - timedelta(1)).isoformat() in page


@pytest.mark.parametrize("services", [True, False])
def test_what_is_about_the_student_services_stands_where_the_site_has_them(
    boss, settings, services
):
    settings.EXTENSIONS_ENABLED = services
    listed, one = reverse("user_management_page"), reverse("person_page", args=[person("a").pk])

    def offered() -> set[bool]:
        pages = (boss.get(listed).context["roles"], boss.get(one).context["editor"]["roles"])
        return {"training_committee" in {role["role"] for role in roles} for roles in pages}

    assert offered() == {services}
    lines = {line["key"] for line in boss.get(one).context["can"]}
    assert lines & {"training", "extensions"} == ({"training", "extensions"} if services else set())
    # What somebody holds can be found and taken back all the same.
    person("member", role("training_committee", department("AIDS")))
    assert offered() == {True}


@pytest.mark.parametrize(
    ("side", "limits", "patterns"),
    [
        ("M", ("CS and CS2 (men)", ""), ("", "CS and CS2 (men)")),
        ("", ("CS and CS2", ""), ("CS and CS2", "")),
    ],
)
def test_a_limit_is_of_one_side_and_a_weekly_pattern_of_both(boss, side, limits, patterns):
    """A head of the men sets the men's limits, and only looks at what holds for the women too."""
    head = person("head", role("head", department("CS", side) if side else department("CS")))
    lines = boss.get(reverse("person_page", args=[head.pk])).context["can"]
    can = {line["key"]: (line["edit"], line["view"]) for line in lines}
    assert (can["limits"], can["patterns"]) == (limits, patterns)


# ── After a way back: a role that this version does not know ─────

NEWER = {"en": "Role of a newer version: some new role", "ar": "دور من إصدار أحدث: some new role"}


@pytest.fixture
def newer() -> User:
    """Head of CS, with a second role that only a later version knows."""
    user = person("zainab", role("head", department("CS")), role("vice_dean", college()))
    rows = RoleAssignment.objects.filter(user=user, role="vice_dean")
    with connection.cursor() as cursor:  # the rule of this version's own table would refuse it
        cursor.execute("PRAGMA ignore_check_constraints = ON")
        try:
            rows.update(role="some_new_role")
        finally:
            cursor.execute("PRAGMA ignore_check_constraints = OFF")
    return user


def still_held(user: User) -> bool:
    row = RoleAssignment.objects.prefetch_related("areas").get(user=user, role="some_new_role")
    return row.ended_at is None and [one.kind for one in row.areas.all()] == ["college"]


@pytest.mark.parametrize("language", ["en", "ar"])
def test_a_role_of_a_newer_version_is_shown_and_breaks_no_page(boss, newer, language):
    listed = f"{reverse('user_management_page')}?q=zainab"
    page = boss.get(listed, HTTP_ACCEPT_LANGUAGE=language)
    roles = [one["name"] for one in page.context["people"][0]["roles"]]
    assert len(roles) == 2 and roles[-1] == NEWER[language]
    one = boss.get(reverse("person_page", args=[newer.pk]), HTTP_ACCEPT_LANGUAGE=language)
    assert NEWER[language] in {row["name"] for row in one.context["history"]}
    for shown in (page, one):
        assert NEWER[language] in shown.content.decode()
    assert [spec["role"] for spec in one.context["editor"]["held"]] == ["head"]


def test_a_role_of_a_newer_version_gives_nothing_and_stays_whatever_is_saved(boss, newer):
    assert resolve(newer).roles == ("head",)
    for roles in ([spec("exam_committee", CS_BOTH)], []):
        body = {"version": version(newer), "roles": roles}
        assert post(boss, "person_preview", newer, body).status_code == 200
        assert post(boss, "person_save", newer, body).json()["ok"] is True
        assert len(words(newer)) == len(roles)
        assert still_held(newer)
    assert resolve(User.objects.get(pk=newer.pk)).roles == ()
    writer.restore_superuser(newer.pk)
    assert words(newer) == ["superuser"] and still_held(newer)


def test_a_role_of_a_newer_version_is_written_down_on_the_server_and_before_a_deletion(newer):
    out = StringIO()
    call_command("access", "who", newer.username, stdout=out)
    assert out.getvalue() == "zainab: head [CS]; some_new_role [college]\n"
    writer.delete_account(writer.SERVER, newer.pk)
    row = AuditLog.objects.get(action="user.delete")
    assert json.loads(row.details_json)["roles"] == ["head [CS]", "some_new_role [college]"]


# ── Giving roles ─────────────────────────────────────────────────


def test_two_roles_are_given_in_one_save_and_work_at_once(boss):
    other = person("other")
    body = {
        "version": version(other),
        "roles": [
            spec("head", CS_BOTH),
            spec("exam_committee", ("department", "IS", "M"), ends_on=today().isoformat()),
        ],
    }
    assert post(boss, "person_save", other, body).json()["ok"] is True
    assert words(other) == [
        f"exam_committee [IS:M] until {today().isoformat()}",
        "head [CS]",
    ]
    client = Client()
    client.force_login(other)
    assert client.get(reverse("exam_timetable_page")).status_code == 200
    row = AuditLog.objects.filter(action="access.roles").latest("pk")
    assert row.actor_username == "the-superuser"


def test_the_preview_says_what_a_save_would_do_and_saves_nothing(boss):
    other = person("other", role("exam_committee", department("CS", "M")))
    body = {"roles": [spec("exam_committee", CS_BOTH), spec("vice_dean", ("college", "", "B"))]}
    answer = post(boss, "person_preview", other, body).json()
    assert [(one["kind"], one["role"]) for one in answer["changes"]] == [
        ("changed", "Exam committee"),
        ("given", "Vice Dean for Academic Affairs"),
    ]
    can = {one["key"]: (one["edit"], one["view"]) for one in answer["can"]}
    assert can["exams"] == ("CS and CS2", "every programme")
    assert can["timetable"] == ("", "every programme")
    assert can["system"] == ("", "")
    assert answer["needs_password"] is False
    assert words(other) == ["exam_committee [CS:M]"]


def test_a_save_over_a_newer_change_is_refused(boss):
    other = person("other")
    old = version(other)
    writer.set_roles(writer.SERVER, other.pk, [role("advisor")])
    answer = post(boss, "person_save", other, {"version": old, "roles": [spec("head", CS_BOTH)]})
    assert (answer.status_code, answer.json()["code"]) == (409, "CHANGED_MEANWHILE")
    assert words(other) == ["advisor"]


@pytest.mark.parametrize(
    ("roles", "code"),
    [
        ([spec("head")], "AREA_MISSING"),
        ([spec("head", ("department", "NOPE", "B"))], "AREA_UNKNOWN"),
        ([spec("no-such-role", CS_BOTH)], "ROLE_UNKNOWN"),
        ([spec("head", CS_BOTH, ends_on="2020-01-01")], "ENDS_IN_PAST"),
    ],
)
def test_a_wrong_role_is_refused_with_its_reason(boss, roles, code):
    other = person("other", role("advisor"))
    body = {"version": version(other), "roles": roles}
    for name in ("person_preview", "person_save"):
        answer = post(boss, name, other, body)
        assert answer.status_code == 400, answer.content
        assert answer.json()["code"] == code
    assert words(other) == ["advisor"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"roles": "head"},
        {"roles": [["head"]]},
        {"roles": [{"role": 5}]},
        {"roles": [{"role": "head", "areas": [{"kind": "department", "code": ["CS"]}]}]},
        {"roles": [{"role": "head", "ends_on": "tomorrow"}]},
        {"roles": [{"role": "advisor"}] * 21},
        {"roles": [], "version": True},
        {"roles": []},
    ],
)
def test_a_broken_request_changes_nothing(boss, body):
    other = person("other", role("advisor"))
    assert post(boss, "person_save", other, body).status_code == 400
    assert words(other) == ["advisor"]


def test_an_advisor_link_must_name_an_advisor(boss):
    AcademicAdvisor.objects.create(advisor_id="7", full_name="Mona", email="m@example.test")
    other = person("other")
    body = {"version": version(other), "roles": [spec("advisor")], "advisor_id": "no-one"}
    assert post(boss, "person_save", other, body).json()["code"] == "ADVISOR_UNKNOWN"
    body["advisor_id"] = "7"
    assert post(boss, "person_save", other, body).status_code == 200
    assert UserScope.objects.get(user=other).advisor_id == "7"
    # None keeps the link
    body = {"version": version(other), "roles": [spec("head", CS_BOTH)], "advisor_id": None}
    assert post(boss, "person_save", other, body).status_code == 200
    assert UserScope.objects.get(user=other).advisor_id == "7"


# ── The superuser role ───────────────────────────────────────────


def test_giving_the_superuser_role_asks_for_ones_own_password(boss):
    other = person("other")
    body = {"version": version(other), "roles": [spec("superuser")]}
    assert post(boss, "person_preview", other, body).json()["needs_password"] is True
    for password, status, code in (
        (None, 403, "PASSWORD_NEEDED"),
        ("not-it", 400, "PASSWORD_WRONG"),
    ):
        answer = post(boss, "person_save", other, {**body, "password": password})
        assert (answer.status_code, answer.json()["code"]) == (status, code)
        assert words(other) == []
    assert post(boss, "person_save", other, {**body, "password": OWN}).status_code == 200
    assert words(other) == ["superuser"]
    # and ending it asks again
    body = {"version": version(other), "roles": []}
    assert post(boss, "person_save", other, body).json()["code"] == "PASSWORD_NEEDED"
    assert post(boss, "person_save", other, {**body, "password": OWN}).status_code == 200


def test_guessing_the_password_is_slowed_down(boss):
    other = person("other")
    body = {"version": version(other), "roles": [spec("superuser")], "password": "wrong"}
    codes = [post(boss, "person_save", other, body).json()["code"] for _ in range(12)]
    assert codes[0] == "PASSWORD_WRONG"
    assert codes[-1] == "PASSWORD_WAIT"
    # the right one does not pass either until the wait is over
    late = post(boss, "person_save", other, {**body, "password": OWN})
    assert late.status_code == 429
    assert words(other) == []


def test_the_last_superuser_cannot_end_their_own_role(boss):
    me = User.objects.get(username="the-superuser")
    body = {"version": version(me), "roles": [], "password": OWN}
    answer = post(boss, "person_save", me, body)
    assert (answer.status_code, answer.json()["code"]) == (409, "LAST_SUPERUSER")
    assert User.objects.get(pk=me.pk).is_superuser


def test_ending_an_emergency_superuser_closes_the_django_admin_too(boss):
    other = User.objects.create_superuser("spare", password=None)
    writer.set_roles(writer.SERVER, other.pk, [role("superuser")])
    body = {"version": version(other), "roles": [spec("head", CS_BOTH)], "password": OWN}
    assert post(boss, "person_save", other, body).status_code == 200
    other.refresh_from_db()
    assert (other.is_superuser, other.is_staff) == (False, False)
    client = Client()
    client.force_login(other)
    assert client.get("/admin/").status_code in (302, 403)


# ── The account ──────────────────────────────────────────────────


def test_a_new_account_has_no_role_and_must_choose_a_password(boss):
    answer = post(boss, "person_create", None, {"username": "new.one", "first_password": FIRST})
    made = User.objects.get(username="new.one")
    assert answer.json() == {"ok": True, "url": reverse("person_page", args=[made.pk])}
    assert words(made) == []
    assert UserScope.objects.get(user=made).password_change_required
    client = Client()
    assert client.login(username="new.one", password=FIRST)
    # every other page sends them to choose their own first
    page = client.get(reverse("dashboard"), HTTP_ACCEPT="text/html")
    assert (page.status_code, page["Location"]) == (302, reverse("profile_page"))


@pytest.mark.parametrize(
    ("username", "password", "code"),
    [
        ("OTHER", FIRST, "USERNAME_TAKEN"),
        ("two words", FIRST, "USERNAME"),
        ("4400001", FIRST, "USERNAME"),
        ("new.one", "12345", "PASSWORD_WEAK"),
        ("", FIRST, "INVALID"),
        ("new.one", "", "INVALID"),
    ],
)
def test_an_account_that_cannot_be_made_is_refused(boss, username, password, code):
    student(4400001)
    person("other")
    before = User.objects.count()
    answer = post(boss, "person_create", None, {"username": username, "first_password": password})
    assert answer.json()["code"] == code
    assert User.objects.count() == before


def test_a_new_first_password_signs_the_person_out(boss):
    other = person("other", role("advisor"))
    other.set_password("their-own-words-99")
    other.save()
    client = Client()
    client.force_login(other)
    assert client.get(reverse("profile_page")).status_code == 200
    assert post(boss, "person_set_password", other, {"first_password": FIRST}).status_code == 200
    assert client.get(reverse("profile_page")).status_code == 302
    assert UserScope.objects.get(user=other).password_change_required


def test_a_superusers_account_needs_ones_own_password_for_anything(boss):
    other = person("other", role("superuser"))
    asks = [
        ("person_set_password", {"first_password": FIRST}),
        ("person_set_active", {"active": False}),
        ("person_delete", {"username": "other"}),
    ]
    for name, body in asks:
        answer = post(boss, name, other, body)
        assert (answer.status_code, answer.json()["code"]) == (403, "PASSWORD_NEEDED"), name
    other.refresh_from_db()
    assert other.is_active
    assert post(boss, "person_delete", other, {"username": "other", "password": OWN}).json()["ok"]


def test_nobody_switches_off_or_deletes_themself(boss):
    person("second", role("superuser"))
    me = User.objects.get(username="the-superuser")
    for name, body in (
        ("person_set_active", {"active": False}),
        ("person_set_password", {"first_password": FIRST}),
        ("person_delete", {"username": me.username}),
    ):
        answer = post(boss, name, me, {**body, "password": OWN})
        assert answer.json()["code"] == "OWN_ACCOUNT", name
    page = boss.get(reverse("person_page", args=[me.pk])).content.decode()
    assert "data-pp-do" not in page


def test_switching_off_closes_every_page_and_on_gives_the_roles_back(boss):
    other = person("other", role("head", department("CS")))
    client = Client()
    client.force_login(other)
    assert post(boss, "person_set_active", other, {"active": False}).status_code == 200
    assert client.get(reverse("profile_page")).status_code == 302
    assert post(boss, "person_set_active", other, {"active": True}).status_code == 200
    assert words(other) == ["head [CS]"]


def test_a_delete_needs_the_username_typed(boss):
    other = person("other")
    answer = post(boss, "person_delete", other, {"username": "othre"})
    assert (answer.status_code, answer.json()["code"]) == (400, "NAME_MISMATCH")
    assert post(boss, "person_delete", other, {"username": "other"}).json()["ok"]
    assert not User.objects.filter(pk=other.pk).exists()


def test_a_students_account_never_gets_a_role_here(boss):
    student(4400001)
    pupil = User.objects.create_user("4400001")
    UserScope.objects.create(user=pupil, student_id=4400001)
    page = boss.get(reverse("person_page", args=[pupil.pk])).content.decode()
    assert "ppRoles" not in page
    answer = post(boss, "person_save", pupil, {"version": 0, "roles": [spec("head", CS_BOTH)]})
    assert answer.json()["code"] == "STUDENT_ACCOUNT"
    assert not RoleAssignment.objects.filter(user=pupil).exists()


def test_an_unknown_person_is_not_found(boss):
    for user_id in (999_999, 2**63, 0):
        assert boss.get(f"/user-management/{user_id}/").status_code == 404
    assert boss.post(f"/user-management/{2**70}/save/", "{}", "application/json").status_code == 404


def test_answers_come_in_the_readers_language(boss):
    other = person("other")
    body = {"version": version(other), "roles": [spec("head")]}
    text = post(boss, "person_save", other, body, HTTP_ACCEPT_LANGUAGE="ar").json()["error"]
    assert any("\u0600" <= sign <= "\u06ff" for sign in text)
    page = boss.get(reverse("person_page", args=[other.pk]), HTTP_ACCEPT_LANGUAGE="ar")
    names = [one["name"] for one in page.context["editor"]["roles"]]
    assert all("\u0600" <= name[0] <= "\u06ff" for name in names)


# ── The menu and "My roles" ──────────────────────────────────────

SEEN = {
    "advisor": {"nav_students", "nav_plans", "nav_planner", "can_view_portfolio"},
    "general_advisor": {"nav_students", "nav_timetables", "nav_reports", "nav_teachers"},
    "head": {"nav_students", "nav_timetables", "nav_sections", "can_exam_timetable"},
    "timetable_committee": {"nav_timetables", "nav_sections", "nav_teachers"},
    "exam_committee": {"can_exam_timetable"},
    "vice_dean": {"nav_students", "nav_timetables", "can_exam_timetable", "nav_reports"},
}
HIDDEN = {
    "advisor": {"nav_timetables", "nav_sections", "can_exam_timetable", "nav_reports"},
    "general_advisor": {"can_exam_timetable"},
    "head": set(),
    "timetable_committee": {"nav_students", "can_exam_timetable", "nav_reports"},
    "exam_committee": {"nav_students", "nav_timetables", "nav_sections", "nav_reports"},
    "vice_dean": {"can_delete_exam_timetable"},
}


def _flags(user: User) -> dict:
    client = Client()
    client.force_login(user)
    return client.get(reverse("profile_page")).context


@pytest.mark.parametrize("name", list(SEEN))
def test_the_menu_shows_what_the_role_opens(name):
    areas = () if name == "advisor" else (department("CS"),)
    context = _flags(person("someone", role(name, *areas)))
    assert {flag for flag in SEEN[name] if not context[flag]} == set()
    superusers = {"can_db_admin", "nav_import", "can_admin_advisors", "nav_audit"}
    assert {flag for flag in HIDDEN[name] | superusers if context[flag]} == set()


def test_the_menu_of_two_roles_is_both_menus():
    both = _flags(
        person("both", role("exam_committee", department("CS")), role("advisor")),
    )
    one, two = SEEN["exam_committee"], SEEN["advisor"]
    assert all(both[flag] for flag in one | two)
    assert not both["nav_timetables"]


def test_every_menu_link_opens(boss):
    """No link of anyone's menu answers "not allowed"."""
    import re

    for name in SEEN:
        areas = () if name == "advisor" else (department("CS"),)
        client = Client()
        client.force_login(person(f"menu.{name}", role(name, *areas)))
        page = client.get(reverse("profile_page")).content.decode()
        sidebar = page[page.index('id="appSidebar"') : page.index('id="main-content"')]
        links = {one.split("#")[0] for one in re.findall(r'<a[^>]+href="(/[^"]*)"', sidebar)} - {
            "/logout/",
            "",
        }
        assert links, name
        for link in sorted(links):
            answer = client.get(link)
            assert answer.status_code in (200, 302), (name, link, answer.status_code)


def test_the_profile_page_lists_every_role_with_its_place():
    user = person(
        "both", role("exam_committee", department("CS", "M")), role("head", department("IS"))
    )
    client = Client()
    client.force_login(user)
    page = client.get(reverse("profile_page")).content.decode()
    assert "<dt>Exam committee</dt><dd>CS and CS2 (men)</dd>" in page
    assert "<dt>Head of department</dt><dd>IS and IS2</dd>" in page
    roles = client.get(reverse("profile_me")).json()["user"]["roles"]
    assert {one["name"] for one in roles} == {"Exam committee", "Head of department"}


# ── The server's commands ────────────────────────────────────────


def _run(*args: str) -> str:
    out = StringIO()
    call_command(*args, stdout=out)
    return out.getvalue()


def test_moving_a_programme_first_says_whose_access_changes():
    ensure_structure()
    person("head.cs", role("head", department("CS")))
    person("head.is", role("head", department("IS")))
    text = _run("access", "move-programme", "DS", "CS")
    assert "access changes: head.cs" in text and "Nothing changed" in text
    assert "head.is" not in text
    before = Programme.objects.get(code="DS").department.code
    assert before != "CS"
    assert "Moved" in _run("access", "move-programme", "DS", "CS", "--apply")
    assert Programme.objects.get(code="DS").department.code == "CS"
    with pytest.raises(CommandError):
        _run("access", "move-programme", "DS", "NOPE")


def test_the_older_role_command_steps_aside():
    user = person("other")
    with pytest.raises(CommandError):
        _run("rbac_seed", "other", "--role", "SUPER_ADMIN")
    assert not user.groups.exists()


def test_new_advisor_accounts_get_the_advisor_role(monkeypatch):
    ensure_structure()
    keep_superuser()
    AcademicAdvisor.objects.create(
        advisor_id="7", full_name="Mona Ahmed Saleh", email="m@example.test", department="CS"
    )
    student(4400001, advisor_id="7")
    monkeypatch.setenv("ADVISOR_FIRST_PASSWORD", FIRST)
    _run("seed_advisors", "--password", FIRST)
    made = UserScope.objects.get(advisor_id="7")
    assert words(made.user) == ["advisor"]
    assert made.password_change_required
    # a second run finds the account by its role
    assert "has no advisor role" not in _run("seed_advisors")
    assert UserScope.objects.filter(advisor_id="7").count() == 1
