"""Saving per-course seat limits from Section Planning is data-safe.

A limit belongs to a programme and to its men or its women: a save writes only
the side each change names and the programmes on screen, unless ONE course is
explicitly widened to every programme that teaches it.
Nothing is written without a preview listing course · programme · old -> new,
and the commit must carry that preview's token. Every changed row is audited
in the same transaction, and a failed audit write saves nothing.
"""

from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import NoReverseMatch, reverse

from core.authz import _rate_buckets
from core.models import AuditLog, ElectiveCourse, ProgrammeRequirement
from core.services import audit as audit_service
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ensure_role_groups,
    ensure_scope_schema,
    set_user_scope,
)
from core.services.section_limits import (
    AUDIT_ACTION,
    LimitChange,
    LimitConflict,
    apply_limit_writes,
    plan_limit_writes,
    saved_limits,
    teaches,
)
from tests.section_limits_support import limits_on_file, of_men, save_limit

pytestmark = pytest.mark.django_db

URL = "/ops/section-planning/limits/"


@pytest.fixture(autouse=True)
def _fresh_throttle():
    _rate_buckets.clear()
    yield
    _rate_buckets.clear()


def _login(client: Client, role: str = ROLE_GENERAL_ADVISOR, username: str = "sp-limits") -> User:
    ensure_role_groups()
    ensure_scope_schema()
    user, _ = User.objects.get_or_create(username=username)
    user.groups.clear()
    user.groups.add(Group.objects.get(name=role))
    set_user_scope(user.id, advisor_id="", departments="")
    client.force_login(user)
    return user


def _req(program: str, code: str, cap: int | None, name: str = "", kind: str = "Core") -> None:
    ProgrammeRequirement.objects.create(
        program=program, course_code=code, course_name=name, credit_hours=3, type=kind
    )
    save_limit(program, code, cap)


def _post(client: Client, body: dict):
    return client.post(URL, json.dumps(body), content_type="application/json")


def _save(client: Client, programs: list[str], changes: list[dict]):
    """Preview, then commit with the preview's token (what the page does)."""
    preview = _post(client, {"programs": programs, "changes": changes, "dry_run": True})
    assert preview.status_code == 200, preview.content
    token = preview.json()["preview_token"]
    return preview, _post(
        client,
        {"programs": programs, "changes": changes, "dry_run": False, "preview_token": token},
    )


@pytest.fixture
def shared_courses():
    """CS211 and CS323 are taught by AI, DS and CS, each with its own saved limit."""
    for program, cs211, cs323 in (("AI", 30, None), ("DS", 35, 25), ("CS", None, 40)):
        _req(program, "CS211", cs211)
        _req(program, "CS323", cs323)
    _req("AI", "AI491", 5)


# ── scope ──────────────────────────────────────────────────────────


def test_save_writes_only_the_programmes_on_screen(client: Client, shared_courses) -> None:
    _login(client)
    before = limits_on_file()

    _, response = _save(client, ["AI"], [of_men("CS211", 28)])

    assert response.status_code == 200, response.content
    after = limits_on_file()
    assert after["AI", "CS211", "M"] == 28
    # The women's limit, every other programme's, and every other course, is untouched.
    assert {k: v for k, v in after.items() if k != ("AI", "CS211", "M")} == {
        k: v for k, v in before.items() if k != ("AI", "CS211", "M")
    }
    assert response.json()["changed"] == [
        {
            "course_code": "CS211",
            "course_name": "",
            "program": "AI",
            "side": "M",
            "old": 30,
            "new": 28,
            "scope": "programmes",
        }
    ]


def test_one_save_has_a_limit_for_the_men_and_another_for_the_women(
    client: Client, shared_courses
) -> None:
    _login(client)
    save_limit("DS", "CS323", 27, sides="F")
    before = limits_on_file()

    _, response = _save(client, ["DS"], [of_men("CS323", 20), {**of_men("CS323", 33), "side": "F"}])

    assert response.status_code == 200, response.content
    assert [(c["side"], c["old"], c["new"]) for c in response.json()["changed"]] == [
        ("M", 25, 20),
        ("F", 27, 33),
    ]
    assert limits_on_file() == before | {("DS", "CS323", "M"): 20, ("DS", "CS323", "F"): 33}
    audited = [json.loads(row.details_json) for row in AuditLog.objects.filter(action=AUDIT_ACTION)]
    assert sorted((d["side"], d["old"], d["new"]) for d in audited) == [
        ("F", 27, 33),
        ("M", 25, 20),
    ]


def test_all_programmes_flag_widens_only_that_course(client: Client, shared_courses) -> None:
    _login(client)

    _, response = _save(
        client,
        ["AI"],
        [
            of_men("CS211", 32, all_programmes=True),
            of_men("CS323", 20),
        ],
    )

    assert response.status_code == 200, response.content
    after = limits_on_file()
    assert [after[p, "CS211", "M"] for p in ("AI", "CS", "DS")] == [32, 32, 32]
    # CS323 was not flagged: only the programme on screen changes.
    assert after["AI", "CS323", "M"] == 20
    assert after["DS", "CS323", "M"] == 25
    assert after["CS", "CS323", "M"] == 40
    scopes = {(c["course_code"], c["program"]): c["scope"] for c in response.json()["changed"]}
    assert scopes == {
        ("CS211", "AI"): "all_programmes",
        ("CS211", "CS"): "all_programmes",
        ("CS211", "DS"): "all_programmes",
        ("CS323", "AI"): "programmes",
    }


def test_several_programmes_on_screen_are_each_written(client: Client, shared_courses) -> None:
    _login(client)

    _, response = _save(client, ["AI", "DS"], [of_men("CS323", 22)])

    assert response.status_code == 200
    after = limits_on_file()
    assert [after[program, "CS323", "M"] for program in ("AI", "DS", "CS")] == [22, 22, 40]


def test_a_course_the_programmes_on_screen_do_not_teach_is_refused(
    client: Client, shared_courses
) -> None:
    _login(client)
    before = limits_on_file()

    response = _post(
        client,
        {
            "programs": ["DS"],
            "changes": [of_men("AI491", 9, all_programmes=True)],
            "dry_run": True,
        },
    )

    assert response.status_code == 400
    assert response.json()["code"] == "course_not_in_programmes"
    assert response.json()["course_code"] == "AI491"
    assert limits_on_file() == before


# ── the preview is what gets written ───────────────────────────────


def test_preview_lists_course_programme_old_and_new_and_writes_nothing(
    client: Client, shared_courses
) -> None:
    _login(client)
    before = limits_on_file()

    response = _post(
        client,
        {
            "programs": ["AI", "DS"],
            "changes": [
                of_men("CS211", 35),
                of_men("CS323", None),
            ],
            "dry_run": True,
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["dry_run"] is True
    # Rows that CHANGE, not rows matched: DS CS211 already holds 35, AI CS323 is empty.
    assert data["changes"] == [
        {
            "course_code": "CS211",
            "course_name": "",
            "program": "AI",
            "side": "M",
            "old": 30,
            "new": 35,
            "scope": "programmes",
        },
        {
            "course_code": "CS323",
            "course_name": "",
            "program": "DS",
            "side": "M",
            "old": 25,
            "new": None,
            "scope": "programmes",
        },
    ]
    assert data["unchanged"] == 2
    assert len(data["preview_token"]) == 64
    assert limits_on_file() == before
    assert not AuditLog.objects.filter(action=AUDIT_ACTION).exists()


def test_commit_without_the_preview_token_writes_nothing(client: Client, shared_courses) -> None:
    _login(client)
    before = limits_on_file()

    response = _post(client, {"programs": ["AI"], "changes": [of_men("CS211", 20)]})

    assert response.status_code == 409
    assert response.json()["code"] == "preview_stale"
    assert limits_on_file() == before


def test_commit_after_the_rows_moved_is_refused(client: Client, shared_courses) -> None:
    _login(client)
    changes = [of_men("CS211", 20)]
    preview = _post(client, {"programs": ["AI"], "changes": changes, "dry_run": True}).json()
    # Someone else saves AI CS211 between the preview and the commit.
    save_limit("AI", "CS211", 33)

    response = _post(
        client,
        {
            "programs": ["AI"],
            "changes": changes,
            "dry_run": False,
            "preview_token": preview["preview_token"],
        },
    )

    assert response.status_code == 409
    assert response.json()["code"] == "preview_stale"
    # The fresh preview is returned so the page can show what WOULD change now.
    assert response.json()["changes"][0]["old"] == 33
    assert limits_on_file()["AI", "CS211", "M"] == 33


def test_what_was_shown_for_the_men_confirms_nothing_for_the_women(
    client: Client, shared_courses
) -> None:
    """Both have 30 today, so the two previews differ in the side alone."""
    _login(client)
    before = limits_on_file()
    asked = {"programs": ["AI"], "dry_run": True}
    seen = _post(client, {**asked, "changes": [of_men("CS211", 20)]}).json()["preview_token"]

    women = {**asked, "changes": [{**of_men("CS211", 20), "side": "F"}], "dry_run": False}
    response = _post(client, {**women, "preview_token": seen})

    assert (response.status_code, response.json()["code"]) == (409, "preview_stale")
    assert limits_on_file() == before


def test_removing_a_saved_limit_is_an_explicit_change(client: Client, shared_courses) -> None:
    _login(client)

    _, response = _save(client, ["DS"], [of_men("CS323", None)])

    assert response.status_code == 200
    assert ("DS", "CS323", "M") not in limits_on_file()
    assert limits_on_file()["DS", "CS323", "F"] == 25
    assert response.json()["changed"] == [
        {
            "course_code": "CS323",
            "course_name": "",
            "program": "DS",
            "side": "M",
            "old": 25,
            "new": None,
            "scope": "programmes",
        }
    ]


# ── audit, fail-closed ─────────────────────────────────────────────


def test_every_changed_row_is_audited(client: Client, shared_courses) -> None:
    _login(client, username="limit-auditor")

    _, response = _save(client, ["AI"], [of_men("CS211", 31, all_programmes=True)])

    assert response.status_code == 200
    rows = list(AuditLog.objects.filter(action=AUDIT_ACTION).order_by("id"))
    assert len(rows) == 3
    details = [json.loads(row.details_json) for row in rows]
    assert [(d["program"], d["old"], d["new"]) for d in details] == [
        ("AI", 30, 31),
        ("CS", None, 31),
        ("DS", 35, 31),
    ]
    assert {d["course_code"] for d in details} == {"CS211"}
    assert {d["scope"] for d in details} == {"all_programmes"}
    assert {d["programs_on_screen"][0] for d in details} == {"AI"}
    assert {d["source"] for d in details} == {"section_planning"}
    assert [d["position"] for d in details] == [1, 2, 3]
    assert {row.actor_username for row in rows} == {"limit-auditor"}
    assert {row.endpoint for row in rows} == {URL}
    assert {row.status for row in rows} == {"success"}


def test_a_failed_audit_write_saves_nothing(
    client: Client, shared_courses, monkeypatch: pytest.MonkeyPatch
) -> None:
    _login(client)
    before = limits_on_file()
    calls = []
    real_append = audit_service._append_audit_row

    def failing_second(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise RuntimeError("audit store down")
        return real_append(**kwargs)

    monkeypatch.setattr(audit_service, "_append_audit_row", failing_second)

    _, response = _save(client, ["AI"], [of_men("CS211", 29, all_programmes=True)])

    assert response.status_code == 503
    assert response.json()["code"] == "audit_unavailable"
    # The first row was written and audited before the second audit failed:
    # both are rolled back together.
    assert len(calls) == 2
    assert limits_on_file() == before
    assert not AuditLog.objects.filter(action=AUDIT_ACTION).exists()


@pytest.mark.parametrize("now", [99, None])
def test_apply_refuses_a_row_that_no_longer_holds_the_previewed_value(shared_courses, now) -> None:
    writes, _ = plan_limit_writes(
        ["AI", "DS"],
        [LimitChange(course_code="CS211", side="M", max_capacity=21, all_programmes=False)],
    )
    save_limit("DS", "CS211", now)
    audited = []

    with pytest.raises(LimitConflict):
        apply_limit_writes(writes, audit=lambda w, i, n: audited.append(w))

    # AI was updated first, then DS failed its condition: all of it is rolled back.
    assert limits_on_file()["AI", "CS211", "M"] == 30
    assert limits_on_file().get(("DS", "CS211", "M")) == now
    assert len(audited) == 1


def test_apply_refuses_a_new_limit_where_somebody_saved_one_meanwhile(shared_courses) -> None:
    writes, _ = plan_limit_writes(
        ["AI"], [LimitChange(course_code="CS323", side="F", max_capacity=21, all_programmes=False)]
    )
    save_limit("AI", "CS323", 30)

    with pytest.raises(LimitConflict):
        apply_limit_writes(writes, audit=lambda w, i, n: None)

    assert limits_on_file()["AI", "CS323", "F"] == 30


# ── validation ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"changes": [of_men("CS211", 20)]}, "programs_required"),
        (
            {"programs": [], "changes": [of_men("CS211", 20)]},
            "programs_required",
        ),
        (
            {"programs": ["XYZ"], "changes": [of_men("CS211", 20)]},
            "unknown_program",
        ),
        ({"programs": ["AI"], "changes": []}, "changes_required"),
        ({"programs": ["AI"], "changes": [{"max_capacity": 20}]}, "invalid_course"),
        (
            {"programs": ["AI"], "changes": [of_men("CS211", 0)]},
            "invalid_limit",
        ),
        (
            {"programs": ["AI"], "changes": [of_men("CS211", 501)]},
            "invalid_limit",
        ),
        (
            {"programs": ["AI"], "changes": [of_men("CS211", "30")]},
            "invalid_limit",
        ),
        (
            {"programs": ["AI"], "changes": [of_men("CS211", True)]},
            "invalid_limit",
        ),
        (
            {"programs": ["AI"], "changes": [of_men("CS211", 2.5)]},
            "invalid_limit",
        ),
        ({"programs": ["AI"], "changes": [{"course_code": "CS211", "side": "M"}]}, "invalid_limit"),
        (
            {"programs": ["AI"], "changes": [{"course_code": "CS211", "max_capacity": 20}]},
            "side_required",
        ),
        *(
            ({"programs": ["AI"], "changes": [{**of_men("CS211", 20), "side": side}]}, wrong)
            for side, wrong in [
                ("", "side_required"),
                ("m", "side_required"),
                ("MF", "side_required"),
                (["M"], "side_required"),
            ]
        ),
        (
            {
                "programs": ["AI"],
                "changes": [of_men("CS211", 20, all_programmes="yes")],
            },
            "invalid_scope",
        ),
        (
            {
                "programs": ["AI"],
                "changes": [
                    of_men("CS211", 20),
                    of_men(" cs211", 21),
                ],
            },
            "duplicate_course",
        ),
    ],
)
def test_invalid_requests_are_refused_with_a_code(
    client: Client, shared_courses, body: dict, code: str
) -> None:
    _login(client)
    before = limits_on_file()

    response = _post(client, {**body, "dry_run": True})

    assert response.status_code == 400
    assert response.json()["code"] == code
    assert limits_on_file() == before


def test_limits_bounds_are_inclusive(client: Client, shared_courses) -> None:
    _login(client)

    for value in (1, 500):
        _, response = _save(client, ["AI"], [of_men("AI491", value)])
        assert response.status_code == 200
        assert limits_on_file()["AI", "AI491", "M"] == value


def test_saving_needs_a_general_advisor(client: Client, shared_courses) -> None:
    body = json.dumps({"programs": ["AI"], "changes": [of_men("CS211", 20)]})
    assert client.post(URL, body, content_type="application/json").status_code == 401
    _login(client, role=ROLE_ADVISOR, username="plain-advisor")
    assert client.post(URL, body, content_type="application/json").status_code == 403
    assert limits_on_file()["AI", "CS211", "M"] == 30


def test_the_unscoped_write_endpoints_are_gone(client: Client) -> None:
    """The per-field save and the every-programme bulk save no longer exist."""
    for name in ("section_plan_save_capacity", "section_plan_save_overrides_bulk"):
        with pytest.raises(NoReverseMatch):
            reverse(name)
    _login(client)
    for url in (
        "/ops/section-planning/save-capacity/",
        "/ops/section-planning/save-overrides-bulk/",
    ):
        assert client.post(url, "{}", content_type="application/json").status_code == 404


def test_all_programmes_widens_only_rows_that_are_the_same_course(client: Client) -> None:
    """AI492 is a graduation project in AI and co-op training in AI2: not one course."""
    for program, name, cap in (
        ("AI", "GRADUATION PROJECT II", 5),
        ("AI2", "COOPERATIVE TRAINING (CONTINUING WITH SUMMER)", 5),
        ("DS", "Graduation  project II", None),
    ):
        _req(program, "AI492", cap, name)
    _login(client)

    preview, response = _save(client, ["AI"], [of_men("AI492", 8, all_programmes=True)])

    assert [
        (c["program"], c["course_name"], c["old"], c["new"]) for c in preview.json()["changes"]
    ] == [("AI", "GRADUATION PROJECT II", 5, 8), ("DS", "Graduation  project II", None, 8)]
    assert response.status_code == 200
    assert limits_on_file()["AI2", "AI492", "M"] == 5
    assert limits_on_file()["DS", "AI492", "M"] == 8


# ── a limit of an elective's own ───────────────────────────────────


@pytest.fixture
def electives():
    """AI and AI2 have an elective slot and take AI's catalogue; DS has no slot."""
    for program in ("AI", "AI2"):
        _req(program, "AI1", 30, "PROGRAM ELECTIVE I", kind="Program Elective")
    _req("DS", "DS201", None)
    for owner, code in (("AI", "AI463"), ("AI", "AI464"), ("DS", "DS487")):
        ElectiveCourse.objects.create(programme=owner, course_code=code, course_name=f"{code} NAME")


def test_an_elective_has_a_limit_of_its_own_in_the_programme_that_offers_it(
    client: Client, electives
) -> None:
    """AI463 stands in no study plan. AI2 takes the electives of AI."""
    _login(client)

    preview, response = _save(client, ["AI2"], [of_men("AI463", 24)])

    assert response.status_code == 200, response.content
    assert [(c["program"], c["course_name"], c["new"]) for c in preview.json()["changes"]] == [
        ("AI2", "AI463 NAME", 24)
    ]
    assert saved_limits(["AI", "AI2"], ["AI463"], sides=("M",)) == {("AI2", "AI463"): 24}
    assert saved_limits(["AI", "AI2"], ["AI463"], sides=("F",)) == {}


@pytest.mark.parametrize("program", ["AI", "DS"])
def test_an_elective_no_programme_on_screen_offers_is_refused(
    client: Client, electives, program
) -> None:
    """DS487 is in the catalogue of DS, whose plan has no elective slot."""
    _login(client)

    body = {"programs": [program], "changes": [of_men("DS487", 24)], "dry_run": True}
    response = _post(client, body)

    assert (response.status_code, response.json()["code"]) == (400, "course_not_in_programmes")


def test_a_course_has_the_name_its_own_programme_gives_it(electives) -> None:
    """The study plan's, else the own catalogue's, else the one of the version before it."""
    _req("AI2", "DS201", None, "NAME IN THE PLAN")
    for code, name in (("AI464", "OWN NAME"), ("DS201", "NAME IN THE CATALOGUE")):
        ElectiveCourse.objects.create(programme="AI2", course_code=code, course_name=name)

    found = teaches(["AI463", "AI464", "DS201"])

    assert {code: names["AI2"] for code, names in found.items()} == {
        "AI463": "AI463 NAME",
        "AI464": "OWN NAME",
        "DS201": "NAME IN THE PLAN",
    }


# ── the one reader ─────────────────────────────────────────────────


def test_each_side_reads_its_own_limit_and_both_together_the_lower(shared_courses) -> None:
    save_limit("AI", "CS211", 22, sides="F")
    read = {
        sides: saved_limits(["AI", "CS"], ["CS211"], sides=sides)
        for sides in (("M",), ("F",), ("M", "F"))
    }
    assert read == {
        ("M",): {("AI", "CS211"): 30},
        ("F",): {("AI", "CS211"): 22},
        ("M", "F"): {("AI", "CS211"): 22},
    }


@pytest.mark.parametrize("sides", [(), ("X",), ("",), ("M", "X")])
def test_who_reads_limits_says_whose(shared_courses, sides) -> None:
    with pytest.raises(ValueError, match="Name the side"):
        saved_limits(["AI"], ["CS211"], sides=sides)


def test_a_limit_says_nothing_while_its_course_is_not_in_the_plan(shared_courses) -> None:
    """A plan that is taken in anew finds its limits again."""
    ProgrammeRequirement.objects.filter(program="AI", course_code="CS211").delete()
    assert saved_limits(["AI", "DS"], ["CS211"], sides=("M",)) == {("DS", "CS211"): 35}

    ProgrammeRequirement.objects.create(program="AI", course_code="cs 211", credit_hours=3)
    assert saved_limits(["AI"], ["CS211"], sides=("M",)) == {("AI", "CS211"): 30}
