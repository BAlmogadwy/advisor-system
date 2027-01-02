"""Instructor management is limited to a General Advisor's own department.

A General Advisor is the head of the programmes on their account. On the
instructor screen they may see in full, and change, only the instructors whose
department names one of those programmes, and name the teachers of only their own
department's courses. The teacher picker still finds everyone, by name only.
Super Admin is not limited.
"""

from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import CourseTeacher, Instructor, InstructorTimeRule
from core.services.rbac import (
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)
from tests.teachers_support import (
    SET_URL,
    a_plan_for_every_programme,
    edited_list,
    may_teach,
)

pytestmark = pytest.mark.django_db


def _client(role: str, departments: str = "") -> Client:
    ensure_role_groups()
    user, _ = User.objects.get_or_create(username=f"scope-{role.lower()}-{departments or 'none'}")
    user.groups.clear()
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.pk, departments=departments)
    client = Client()
    client.force_login(user)
    return client


def _head(departments: str = "CS,CS2") -> Client:
    return _client(ROLE_GENERAL_ADVISOR, departments)


def _admin() -> Client:
    return _client(ROLE_SUPER_ADMIN)


def _post(client: Client, url: str, payload: dict) -> object:
    return client.post(url, data=json.dumps(payload), content_type="application/json")


def _person(name: str, department: str, **kw) -> Instructor:
    return Instructor.objects.create(
        full_name=name, normalised_name=name.lower(), department=department, **kw
    )


@pytest.fixture
def people() -> dict[str, Instructor]:
    return {
        "cs": _person("Dr Cs", "CS,CS2", email="cs@example.test"),
        "is": _person("Dr Is", "IS,IS2", email="is@example.test"),
        "shared": _person("Dr Shared", "CS,IS"),
        "blank": _person("Dr Blank", ""),
    }


def _names(response) -> list[str]:
    return sorted(row["full_name"] for row in response.json()["instructors"])


# ── Roster ───────────────────────────────────────────────────────


def test_head_roster_holds_only_their_department(people) -> None:
    response = _head().get("/ops/instructors/list/?include_inactive=1")
    assert response.status_code == 200
    assert _names(response) == ["Dr Cs", "Dr Shared"]
    assert all(row["can_manage"] for row in response.json()["instructors"])


def test_department_match_ignores_case_and_spaces(people) -> None:
    _person("Dr Spaced", " cs2 ; ai ")
    assert "Dr Spaced" in _names(_head("CS2").get("/ops/instructors/list/"))


def test_super_admin_roster_holds_everyone(people) -> None:
    response = _admin().get("/ops/instructors/list/?include_inactive=1")
    assert _names(response) == ["Dr Blank", "Dr Cs", "Dr Is", "Dr Shared"]
    assert all(row["can_manage"] for row in response.json()["instructors"])


def test_head_without_departments_sees_nobody(people) -> None:
    assert _names(_head("").get("/ops/instructors/list/")) == []


def test_picker_finds_everyone_but_others_by_name_only(people) -> None:
    response = _head().get("/ops/instructors/list/?q=Dr&picker=1")
    rows = {row["full_name"]: row for row in response.json()["instructors"]}
    assert sorted(rows) == ["Dr Blank", "Dr Cs", "Dr Is", "Dr Shared"]
    other = rows["Dr Is"]
    assert other["can_manage"] is False
    assert set(other) == {
        "id",
        "full_name",
        "full_name_ar",
        "is_active",
        "department",
        "programmes",
        "can_manage",
    }
    assert other["programmes"] == ["IS", "IS2"]
    assert rows["Dr Cs"]["can_manage"] is True
    assert rows["Dr Cs"]["email"] == "cs@example.test"
    assert "time_rules" in rows["Dr Cs"]


def test_nobody_is_left_out_of_a_long_list() -> None:
    Instructor.objects.bulk_create(
        Instructor(full_name=f"Dr {n:03}", normalised_name=f"dr {n:03}", department="CS")
        for n in range(501)
    )
    for client, query in ((_admin(), ""), (_head(), ""), (_head("IS"), "?picker=1")):
        assert len(_names(client.get(f"/ops/instructors/list/{query}"))) == 501


# ── Changing an instructor ───────────────────────────────────────


def test_head_cannot_change_another_departments_instructor(people) -> None:
    head, other = _head(), people["is"]
    edit = _post(head, "/ops/instructors/update/", {"id": other.pk, "max_weekly_hours": 2})
    off = _post(head, "/ops/instructors/set-active/", {"id": other.pk, "is_active": False})
    assert edit.status_code == off.status_code == 403
    assert edit.json()["error"]["code"] == "OUTSIDE_DEPARTMENT"
    other.refresh_from_db()
    assert other.max_weekly_hours is None and other.is_active is True


def test_head_cannot_change_an_instructor_with_no_department(people) -> None:
    response = _post(_head(), "/ops/instructors/update/", {"id": people["blank"].pk, "email": "x"})
    assert response.status_code == 403


def test_head_changes_their_own_instructor(people) -> None:
    mine = people["cs"]
    response = _post(_head(), "/ops/instructors/update/", {"id": mine.pk, "max_weekly_hours": 12})
    assert response.status_code == 200
    mine.refresh_from_db()
    assert mine.max_weekly_hours == 12


@pytest.mark.parametrize(
    ("department", "status"),
    [
        ("CS", 200),  # drops CS2, keeps one of theirs
        ("CS,CS2,AI", 403),  # adds another department's programme
        ("IS", 403),  # hands the teacher to another department
        ("", 403),  # leaves every department
    ],
)
def test_head_may_only_rewrite_their_own_programmes(people, department, status) -> None:
    mine = people["cs"]
    response = _post(_head(), "/ops/instructors/update/", {"id": mine.pk, "department": department})
    assert response.status_code == status
    mine.refresh_from_db()
    assert mine.department == (department if status == 200 else "CS,CS2")


def test_shared_teacher_keeps_the_other_departments_tag(people) -> None:
    shared, head = people["shared"], _head()
    keep = _post(head, "/ops/instructors/update/", {"id": shared.pk, "department": "CS,CS2,IS"})
    drop = _post(head, "/ops/instructors/update/", {"id": shared.pk, "department": "CS,CS2"})
    assert keep.status_code == 200
    assert drop.status_code == 403
    shared.refresh_from_db()
    assert shared.department == "CS,CS2,IS"


@pytest.mark.parametrize(("department", "status"), [("CS2", 201), ("IS", 403), ("", 403)])
def test_head_creates_only_in_their_department(department, status) -> None:
    response = _post(
        _head(), "/ops/instructors/create/", {"full_name": "Dr New", "department": department}
    )
    assert response.status_code == status
    assert Instructor.objects.filter(full_name="Dr New").exists() is (status == 201)


def test_super_admin_still_changes_anyone(people) -> None:
    admin = _admin()
    assert _post(admin, "/ops/instructors/create/", {"full_name": "Dr Any"}).status_code == 201
    response = _post(admin, "/ops/instructors/update/", {"id": people["is"].pk, "department": ""})
    assert response.status_code == 200


# ── Teaching times ───────────────────────────────────────────────


def _rule() -> dict:
    return {"kind": "unavailable", "days": ["SUN"], "start": "09:00", "end": "10:15", "note": ""}


def test_head_cannot_read_or_set_another_departments_times(people) -> None:
    head, other = _head(), people["is"]
    revision = (
        _admin().get(f"/ops/instructors/time-rules/?instructor_id={other.pk}").json()["revision"]
    )
    read = head.get(f"/ops/instructors/time-rules/?instructor_id={other.pk}")
    write = _post(
        head,
        "/ops/instructors/time-rules/set/",
        {"instructor_id": other.pk, "expected_revision": revision, "rules": [_rule()]},
    )
    assert read.status_code == write.status_code == 403
    assert not InstructorTimeRule.objects.filter(instructor=other).exists()


def test_head_sets_their_own_instructors_times(people) -> None:
    head, mine = _head(), people["cs"]
    loaded = head.get(f"/ops/instructors/time-rules/?instructor_id={mine.pk}")
    assert loaded.status_code == 200
    saved = _post(
        head,
        "/ops/instructors/time-rules/set/",
        {
            "instructor_id": mine.pk,
            "expected_revision": loaded.json()["revision"],
            "rules": [_rule()],
        },
    )
    assert saved.status_code == 200
    assert InstructorTimeRule.objects.filter(instructor=mine).count() == 1


# ── Course assignments ───────────────────────────────────────────


def _save(http: Client, *lists: dict):
    return _post(http, SET_URL, {"section": "M", "lists": list(lists)})


def test_head_cannot_touch_another_departments_teachers(people) -> None:
    head, mine = _head(), people["cs"]
    may_teach("IS", "IS101", people["is"])
    responses = [
        head.get("/ops/instructors/course-assignments/?department=IS&section=M"),
        _save(head, edited_list("IS", "IS101", [{"id": mine.pk}])),
        _save(head, edited_list("IS", "IS101", [])),
    ]
    assert [r.status_code for r in responses] == [403] * 3
    assert {r.json()["error"]["code"] for r in responses} == {"OUTSIDE_DEPARTMENT"}
    assert list(CourseTeacher.objects.values_list("instructor_id", flat=True)) == [people["is"].pk]


def test_head_names_the_teachers_of_their_own_department(people) -> None:
    head = _head()
    may_teach("CS", "MATH101", people["blank"])
    seen = head.get("/ops/instructors/course-assignments/?department=CS&section=M")
    assert (seen.status_code, seen.json()["may_change"]) == (200, True)
    assert _save(head, edited_list("CS", "MATH101", [])).status_code == 200
    assert not CourseTeacher.objects.exists()


def test_head_of_one_plan_only_reads_what_the_whole_department_has(people) -> None:
    """CS and CS2 have one list for each course."""
    head = _head("CS")
    may_teach("CS", "MATH101", people["blank"])
    seen = head.get("/ops/instructors/course-assignments/?department=CS&section=M")
    assert (seen.status_code, seen.json()["may_change"]) == (200, False)
    assert _save(head, edited_list("CS", "MATH101", [])).status_code == 403
    assert CourseTeacher.objects.exists()


def test_scenario_wide_name_refresh_is_super_admin_only() -> None:
    response = _post(_head(), "/ops/instructors/course-assignments/reconcile/", {"scenario_id": 1})
    assert response.status_code == 403


def test_load_report_shows_the_heads_teachers_with_their_whole_load(people) -> None:
    for program, code, who in (
        ("CS", "CS101", "blank"),  # teaches for CS, no department
        ("IS", "IS101", "blank"),  # ... and for IS
        ("IS", "IS102", "is"),  # an IS teacher only
    ):
        may_teach(program, code, people[who])
    rows = _head().get("/ops/instructors/load-report/").json()["rows"]
    assert [(r["full_name"], r["course_count"]) for r in rows] == [("Dr Blank", 2)]


# ── Page ─────────────────────────────────────────────────────────


def test_the_page_has_only_the_heads_department() -> None:
    a_plan_for_every_programme()
    mine, all_of_them = (one.get("/instructor-management/") for one in (_head(), _admin()))
    departments = mine.context["departments"]
    assert [(one["code"], one["programmes"]) for one in departments] == [("CS", ["CS", "CS2"])]
    assert len(all_of_them.context["departments"]) == 5
    # With one department there is nothing to choose.
    choice = 'id="caDepartment"'
    assert (choice in mine.content.decode(), choice in all_of_them.content.decode()) == (
        False,
        True,
    )


# ── Review follow-ups ────────────────────────────────────────────


def test_picker_email_search_finds_only_the_heads_own_people(people) -> None:
    head = _head()
    assert _names(head.get("/ops/instructors/list/?q=is@example&picker=1")) == []
    assert _names(head.get("/ops/instructors/list/?q=cs@example&picker=1")) == ["Dr Cs"]
    assert _names(_admin().get("/ops/instructors/list/?q=is@example&picker=1")) == ["Dr Is"]


@pytest.mark.parametrize("department", ["IS CS2", "IS/CS2", "IS\u060cCS2", "is ;\tcs2"])
def test_every_department_separator_is_understood(department) -> None:
    _person("Dr Mixed", department)
    assert _names(_head("CS2").get("/ops/instructors/list/")) == ["Dr Mixed"]


def test_a_department_that_is_not_text_is_refused(people) -> None:
    mine = people["cs"]
    response = _post(_head(), "/ops/instructors/update/", {"id": mine.pk, "department": ["IS"]})
    assert response.status_code == 403
    mine.refresh_from_db()
    assert mine.department == "CS,CS2"


def test_head_seeds_instructors_only_from_their_departments_advisors() -> None:
    from core.models import AcademicAdvisor

    for pk, dept in (("1", "CS,CS2"), ("2", "IS"), ("3", "AI2,CS")):
        AcademicAdvisor.objects.create(
            advisor_id=pk, full_name=f"Advisor {pk}", email=f"a{pk}@example.test", department=dept
        )

    def names(client: Client) -> list[str]:
        rows = client.get("/ops/instructors/advisors/").json()["advisors"]
        return sorted(a["full_name"] for a in rows)

    assert names(_head()) == ["Advisor 1", "Advisor 3"]
    assert names(_admin()) == ["Advisor 1", "Advisor 2", "Advisor 3"]
