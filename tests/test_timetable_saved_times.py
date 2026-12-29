"""Class times saved under a name, to generate a timetable with them again (2026-12-30).

Everyone who makes timetables sees and uses every saved list; a list is changed or
deleted by the person who saved it, or by who holds the college's settings.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse

from core.models import AuditLog, TimeSlotTemplate, TimetableScenario
from core.services import timetable_saved_times
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.timetable_autoplace import DEFAULT_LAB_SLOTS
from tests.access_kit import department, person, role

pytestmark = pytest.mark.django_db

EARLY = [{"label": "", "start": "07:30", "end": "08:45"}]
STORED = [{"label": "07:30-08:45", "start": "07:30", "end": "08:45"}]
EMPTY = {"academic_year": "1448", "term": "2", "name": "Empty one"}
LABS = [
    {"label": "Lab 1", "start": "07:30", "end": "09:10"},
    *(
        {k: s[k] for k in ("label", "start", "end")}
        for s in DEFAULT_LAB_SLOTS
        if "online_only" in s
    ),
]


@pytest.fixture(autouse=True)
def _roles_on(settings):
    settings.ACCESS_ROLES_ENABLED = True


def signed_in(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def head() -> Client:
    user = person("head.is", role("head", department("IS")))
    user.first_name, user.last_name = "Huda", "Saleh"
    user.save()
    return signed_in(user)


@pytest.fixture
def other() -> Client:
    return signed_in(person("head.cs", role("head", department("CS"))))


@pytest.fixture
def boss() -> Client:
    return signed_in(person("boss", role("superuser")))


def send(client: Client, address: str, body: Any, *args: int) -> Any:
    return client.post(
        reverse(address, args=args), json.dumps(body), content_type="application/json"
    )


def save(client: Client, name: Any = "Ramadan", **more: Any) -> Any:
    return send(client, "tw_slot_template_create", {"name": name, "slots": EARLY, **more})


def listed(client: Client) -> list[dict]:
    answer = client.get(reverse("tw_slot_templates_list"))
    assert answer.status_code == 200, answer.content
    return answer.json()["templates"]


def code(answer: Any) -> tuple[int, str]:
    return answer.status_code, answer.json()["error"]["code"]


def test_times_are_saved_as_generate_takes_them_and_listed_for_everybody(head, other):
    answer = save(head, "  Ramadan \n times ", lab_slots=LABS)
    assert answer.status_code == 201, answer.content
    row = answer.json()["template"]
    assert row["name"] == "Ramadan times"
    assert row["slots"] == STORED
    # The evening windows were sent without their rule and keep it.
    assert row["lab_slots"] == [LABS[0], *(s for s in DEFAULT_LAB_SLOTS if "online_only" in s)]
    assert (row["revision"], row["can_edit"], row["is_default"]) == (1, True, False)
    assert row["created_by"] == "Huda Saleh"
    assert listed(head) == [row]
    assert listed(other) == [{**row, "can_edit": False}]
    log = AuditLog.objects.get(action="tw.slot_template.create")
    assert log.details_json and "Ramadan times" in str(log.details_json)


def test_the_list_is_by_name_whatever_the_case(head):
    for name in ("winter", "Autumn", "autumn 2"):
        assert save(head, name).status_code == 201
    assert [row["name"] for row in listed(head)] == ["Autumn", "autumn 2", "winter"]


@pytest.mark.parametrize(
    "body, refusal",
    [
        ({"name": "  "}, "VALIDATION_NAME"),
        ({"name": 7}, "VALIDATION_NAME"),
        ({"name": "x" * 61}, "NAME_TOO_LONG"),
        ({"slots": []}, "VALIDATION_SLOTS"),
        ({"slots": "07:30"}, "VALIDATION_SLOTS"),
        ({"slots": [{"start": "09:00", "end": "08:00"}]}, "VALIDATION_SLOTS"),
        ({"lab_slots": [LABS[0]]}, "SLOT_FLAGS_DROPPED"),
        ({"lab_slots": [{"start": "x", "end": "y"}]}, "VALIDATION_SLOTS"),
    ],
)
def test_what_generate_would_refuse_is_not_saved(head, body, refusal):
    assert code(save(head, **{"name": "Ramadan", **body})) == (400, refusal)
    assert not TimeSlotTemplate.objects.exists()


def test_a_wrong_time_is_named_by_its_place(head):
    answer = save(head, slots=[*EARLY, {"start": "09:00", "end": "08:00"}])
    assert answer.json()["error"]["details"]["errors"] == [
        {
            "list": "slot_config",
            "index": 1,
            "field": "end",
            "message": "must be after the start",
        }
    ]


def test_a_name_is_used_once_whatever_the_case(head, other):
    assert save(head).status_code == 201
    assert code(save(other, "RAMADAN")) == (409, "NAME_TAKEN")
    second = save(head, "Summer").json()["template"]
    taken = {"name": "ramadan", "slots": EARLY, "revision": 1}
    assert code(send(head, "tw_slot_template_update", taken, second["id"])) == (409, "NAME_TAKEN")
    # Two saves at the same moment: the database has the last word.
    with pytest.raises(IntegrityError), transaction.atomic():
        TimeSlotTemplate.objects.create(name="RaMaDaN")


def test_a_name_taken_between_the_check_and_the_save_is_said_too(head, monkeypatch):
    assert save(head).status_code == 201
    monkeypatch.setattr(
        "core.timetable_workspace_views.clean_times_name", lambda name, but=None: (name, None)
    )
    assert code(save(head)) == (409, "NAME_TAKEN")


def test_a_list_is_saved_over_itself_only_as_it_was_read(head):
    row = save(head, lab_slots=LABS).json()["template"]
    late = [{"label": "Late", "start": "10:00", "end": "11:15"}]
    # Its own name in other letters is no clash.
    body = {"name": "RAMADAN", "slots": late, "revision": 1}
    answer = send(head, "tw_slot_template_update", body, row["id"])
    assert answer.status_code == 200, answer.content
    now = answer.json()["template"]
    assert (now["name"], now["slots"], now["lab_slots"]) == ("RAMADAN", late, [])
    assert (now["revision"], now["created_by"]) == (2, "Huda Saleh")
    for stale in ({**body, "name": "Old"}, {"name": "Old", "slots": EARLY}):
        refused = send(head, "tw_slot_template_update", stale, row["id"])
        assert code(refused) == (409, "TEMPLATE_CHANGED")
    assert code(send(head, "tw_slot_template_delete", {"revision": 1}, row["id"])) == (
        409,
        "TEMPLATE_CHANGED",
    )
    assert listed(head) == [now]


def test_only_the_one_who_saved_it_or_the_college_changes_or_deletes_it(head, other, boss):
    row = save(head).json()["template"]
    change = {"name": "Taken over", "slots": EARLY, "revision": 1}
    assert code(send(other, "tw_slot_template_update", change, row["id"])) == (403, "NOT_YOURS")
    delete = {"revision": 1}
    assert code(send(other, "tw_slot_template_delete", delete, row["id"])) == (403, "NOT_YOURS")
    assert listed(boss)[0]["can_edit"] is True
    assert send(boss, "tw_slot_template_update", change, row["id"]).status_code == 200
    assert send(head, "tw_slot_template_delete", {"revision": 2}, row["id"]).status_code == 200
    assert listed(head) == []
    assert code(send(head, "tw_slot_template_delete", {"revision": 2}, row["id"])) == (
        404,
        "TEMPLATE_NOT_FOUND",
    )


def test_the_default_times_are_the_colleges(head, boss):
    assert code(save(head, is_default=True)) == (403, "ROLE_REQUIRED")
    assert save(boss, "Old default", is_default=True).status_code == 201
    row = save(boss, "New default", is_default=True).json()["template"]
    assert row["is_default"] is True
    assert TimeSlotTemplate.objects.filter(is_default=True).count() == 1
    # Also for who saved it: they may have lost the college's settings since.
    TimeSlotTemplate.objects.filter(id=row["id"]).update(created_by="head.is")
    assert [one["can_edit"] for one in listed(head)] == [False, False]
    assert code(send(head, "tw_slot_template_delete", {"revision": 1}, row["id"])) == (
        403,
        "NOT_YOURS",
    )


def test_a_list_nobody_is_named_for_is_the_colleges(head, boss):
    TimeSlotTemplate.objects.create(name="From before", slots=STORED)
    assert [one["can_edit"] for one in (*listed(head), *listed(boss))] == [False, True]


def test_who_only_looks_at_timetables_sees_the_lists_and_saves_none(head):
    dean = signed_in(person("dean", role("vice_dean", department("IS"))))
    row = save(head).json()["template"]
    assert [one["can_edit"] for one in listed(dean)] == [False]
    for address, args in (
        ("tw_slot_template_create", ()),
        ("tw_slot_template_update", (row["id"],)),
        ("tw_slot_template_delete", (row["id"],)),
    ):
        body = {"name": "Mine", "slots": EARLY, "revision": 1}
        assert send(dean, address, body, *args).status_code == 403
    assert len(listed(head)) == 1


def test_there_is_room_for_so_many_and_no_more(head, monkeypatch):
    monkeypatch.setattr("core.timetable_workspace_views.MAX_SAVED_TIMES", 1)
    assert timetable_saved_times.MAX_SAVED_TIMES == 100
    assert save(head).status_code == 201
    assert code(save(head, "Summer")) == (409, "TOO_MANY_SAVED")


def test_with_the_roles_off_everybody_who_makes_timetables_changes_every_list(settings, head):
    save(head)
    settings.ACCESS_ROLES_ENABLED = False
    ensure_role_groups()
    for name, group in (("old.general", ROLE_GENERAL_ADVISOR), ("old.super", ROLE_SUPER_ADMIN)):
        user = User.objects.create_user(username=name)
        user.groups.add(Group.objects.get(name=group))
        assert [one["can_edit"] for one in listed(signed_in(user))] == [True]


def test_deleting_or_changing_a_list_leaves_the_timetables_made_with_it(boss):
    row = save(boss, lab_slots=LABS).json()["template"]
    body = {"name": "Draft", "academic_year": "1448", "term": "2", "template_id": row["id"]}
    made = send(boss, "tw_scenario_create", {**body, "programs": ["IS"], "gender": "M"})
    assert made.status_code == 201, made.content
    scenario = TimetableScenario.objects.get()
    assert scenario.slot_config == STORED
    assert scenario.lab_slot_config == row["lab_slots"]
    late = {"name": "Late", "slots": [{"start": "10:00", "end": "11:15"}], "revision": 1}
    assert send(boss, "tw_slot_template_update", late, row["id"]).status_code == 200
    assert send(boss, "tw_slot_template_delete", {"revision": 2}, row["id"]).status_code == 200
    scenario.refresh_from_db()
    assert (scenario.slot_config, scenario.lab_slot_config) == (STORED, row["lab_slots"])


def test_each_change_is_in_the_audit_log(head):
    tpl = save(head).json()["template"]
    body = {"name": "Ramadan 2", "slots": EARLY, "revision": tpl["revision"]}
    changed = send(head, "tw_slot_template_update", body, tpl["id"]).json()["template"]
    assert send(head, "tw_slot_template_delete", {"revision": 99}, tpl["id"]).status_code == 409
    send(head, "tw_slot_template_delete", {"revision": changed["revision"]}, tpl["id"])
    rows = AuditLog.objects.filter(action__startswith="tw.slot_template.").order_by("id")
    assert [
        (
            row.action,
            row.actor_username,
            (d := json.loads(row.details_json))["template_id"],
            d["name"],
        )
        for row in rows
    ] == [
        ("tw.slot_template.create", "head.is", tpl["id"], "Ramadan"),
        ("tw.slot_template.update", "head.is", tpl["id"], "Ramadan 2"),
        ("tw.slot_template.delete", "head.is", tpl["id"], "Ramadan 2"),
    ]


def test_a_list_of_fixed_windows_only_holds_no_class_and_is_not_saved(head):
    windows = [s for s in DEFAULT_LAB_SLOTS if s.get("online_only")]
    assert windows
    refused = save(head, lab_slots=windows)
    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "VALIDATION_SLOTS")
    assert save(head, lab_slots=[*LABS[:1], *windows]).status_code == 201


def test_the_list_says_what_the_default_times_are_now(boss):
    def defaults():
        return boss.get(reverse("tw_slot_templates_list")).json()["defaults"]

    built_in = defaults()
    assert built_in["lab_slot_config"] == list(DEFAULT_LAB_SLOTS)
    assert save(boss, "The college", is_default=True, lab_slots=LABS).status_code == 201
    now = defaults()
    assert [s["start"] for s in now["slot_config"] if not s.get("policy_only")] == ["07:30"]
    assert now["lab_slot_config"][0] == LABS[0]
    assert now != built_in
    made = send(boss, "tw_scenario_create", {**EMPTY, "programs": ["IS"], "gender": "M"})
    assert made.status_code == 201, made.content
    kept = TimetableScenario.objects.get(name="Empty one")
    assert kept.lab_slot_config == now["lab_slot_config"]
