"""WS-D — registrar write-path for scenario blocked slots.

Blocked slots are enforced by construction across every placement stage and are
a publish blocker; this endpoint is how a registrar actually sets them.
"""

from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import DeliveryBoard, SectionPlacement, TermSection, TimetableScenario
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.timetable_autoplace import DEFAULT_LAB_SLOTS, DEFAULT_SLOTS, placeable_slots
from core.services.timetable_slot_config import GRID_DAYS
from core.services.timetable_validation import blocked_slot_keys
from core.services.timetable_workspace import check_publish_readiness

pytestmark = pytest.mark.django_db

client = Client()


def _login() -> None:
    ensure_role_groups()
    user, _ = User.objects.get_or_create(username="tw-blk-admin")
    user.groups.clear()
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client.force_login(user)


def _post(scenario_id: int, body: dict):
    return client.post(
        f"/ops/tw/scenarios/{scenario_id}/blocked-slots/",
        data=json.dumps(body),
        content_type="application/json",
    )


def test_blocked_slots_toggle_add_then_remove() -> None:
    _login()
    scenario = TimetableScenario.objects.create(academic_year="1448", term="1", name="blk")

    # Add
    resp = _post(scenario.id, {"day": "SUN", "start": "09:00"})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["blocked"] is True
    assert {"day": "SUN", "start": "09:00"} in payload["blocked_slots"]
    scenario.refresh_from_db()
    assert {"day": "SUN", "start": "09:00"} in scenario.blocked_slots

    # Toggle off
    resp2 = _post(scenario.id, {"day": "SUN", "start": "09:00"})
    assert resp2.status_code == 200
    assert resp2.json()["blocked"] is False
    scenario.refresh_from_db()
    assert scenario.blocked_slots == []


def test_blocked_slots_requires_day_and_start() -> None:
    _login()
    scenario = TimetableScenario.objects.create(academic_year="1448", term="1", name="blk2")
    resp = _post(scenario.id, {"day": "SUN"})
    assert resp.status_code == 400


def test_blocked_slots_rejects_published_scenario() -> None:
    _login()
    scenario = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="blk3", status="published"
    )
    resp = _post(scenario.id, {"day": "SUN", "start": "09:00"})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "SCENARIO_PUBLISHED"


# ── Whole day and whole period (scope) ──────────────────────────────────────
# A scope is written as cells, the entries a cell click writes, so the engines
# (which exclude a blocked cell by its raw (day, start)) need nothing new.


def _starts(columns) -> list[str]:
    out: list[str] = []
    for column in columns:
        if column["start"] not in out:
            out.append(column["start"])
    return out


ALL_STARTS = _starts([*DEFAULT_SLOTS, *DEFAULT_LAB_SLOTS])


def _scenario(name: str, **fields) -> TimetableScenario:
    _login()
    return TimetableScenario.objects.create(academic_year="1448", term="1", name=name, **fields)


def test_day_scope_blocks_every_start_an_automatic_placer_could_use_that_day() -> None:
    scenario = _scenario("day")
    payload = _post(scenario.id, {"scope": "day", "day": "TUE"}).json()
    assert payload["ok"] is True
    assert (payload["scope"], payload["day"], payload["blocked"]) == ("day", "TUE", True)
    assert payload["changed"] == len(ALL_STARTS)
    assert payload["occupied"] == 0
    scenario.refresh_from_db()
    keys = blocked_slot_keys(scenario.blocked_slots)
    assert keys == {("TUE", start) for start in ALL_STARTS}
    # The lecture and lab columns every placer uses, and the evening windows an
    # online section is given: none is left open on that day.
    online = [column for column in DEFAULT_LAB_SLOTS if column.get("online_only")]
    assert online
    for column in [*placeable_slots(DEFAULT_SLOTS), *placeable_slots(DEFAULT_LAB_SLOTS), *online]:
        assert ("TUE", column["start"]) in keys
    # No other day is touched.
    assert {day for day, _start in keys} == {"TUE"}


def test_day_scope_reads_the_scenario_own_columns_once_each() -> None:
    scenario = _scenario(
        "own",
        slot_config=[{"label": "A", "start": "08:00", "end": "09:15"}],
        lab_slot_config=[
            {"label": "L1", "start": "08:00", "end": "09:40"},
            {"label": "L2", "start": "13:00", "end": "14:40"},
        ],
    )
    payload = _post(scenario.id, {"scope": "day", "day": "SUN"}).json()
    assert payload["cells"] == [{"day": "SUN", "start": "08:00"}, {"day": "SUN", "start": "13:00"}]


def test_day_scope_toggles_and_unblocking_clears_its_single_cells() -> None:
    other = {"day": "SUN", "start": "09:00"}
    scenario = _scenario("toggle", blocked_slots=[{"day": "MON", "start": "10:30"}, other])
    # Partly blocked: blocked in full, the cells it had kept in place.
    first = _post(scenario.id, {"scope": "day", "day": "MON"}).json()
    assert first["blocked"] is True
    assert first["changed"] == len(ALL_STARTS) - 1
    assert first["blocked_slots"][:2] == [{"day": "MON", "start": "10:30"}, other]
    # Blocked in full: unblocked, the cell blocked by hand before included.
    second = _post(scenario.id, {"scope": "day", "day": "MON"}).json()
    assert second["blocked"] is False
    assert second["changed"] == len(ALL_STARTS)
    scenario.refresh_from_db()
    assert scenario.blocked_slots == [other]


def test_period_scope_blocks_its_start_on_every_teaching_day() -> None:
    scenario = _scenario("period")
    payload = _post(scenario.id, {"scope": "period", "start": "13:00"}).json()
    assert (payload["scope"], payload["start"], payload["blocked"]) == ("period", "13:00", True)
    assert payload["cells"] == [{"day": day, "start": "13:00"} for day in GRID_DAYS]
    scenario.refresh_from_db()
    assert blocked_slot_keys(scenario.blocked_slots) == {(day, "13:00") for day in GRID_DAYS}


def test_scope_with_blocked_sets_it_and_a_repeat_changes_nothing() -> None:
    scenario = _scenario("set")
    on = {"scope": "period", "start": "10:30", "blocked": True}
    assert _post(scenario.id, on).json()["changed"] == len(GRID_DAYS)
    scenario.refresh_from_db()
    stamp = scenario.updated_at
    again = _post(scenario.id, on).json()
    assert (again["blocked"], again["changed"]) == (True, 0)
    scenario.refresh_from_db()
    assert scenario.updated_at == stamp
    off = {"scope": "period", "start": "10:30", "blocked": False}
    assert _post(scenario.id, off).json()["changed"] == len(GRID_DAYS)
    repeat = _post(scenario.id, off).json()
    assert (repeat["blocked"], repeat["changed"]) == (False, 0)
    scenario.refresh_from_db()
    assert scenario.blocked_slots == []


def test_unblocking_a_scope_clears_cells_no_column_draws_any_more() -> None:
    # Blocked before the columns were edited: 07:00 is no column now, so no
    # board draws these cells and no click could clear them.
    kept = {"day": "MON", "start": "07:00"}
    stale = [{"day": "SUN", "start": "07:00"}, kept, {"day": "FRI", "start": "09:00"}]
    scenario = _scenario("stale", blocked_slots=stale)
    day = _post(scenario.id, {"scope": "day", "day": "SUN", "blocked": False}).json()
    assert (day["blocked"], day["changed"]) == (False, 1)
    period = _post(scenario.id, {"scope": "period", "start": "09:00", "blocked": False}).json()
    assert (period["blocked"], period["changed"]) == (False, 1)
    scenario.refresh_from_db()
    assert scenario.blocked_slots == [kept]


@pytest.mark.parametrize(
    "body",
    [
        {"scope": "week", "day": "SUN"},
        {"scope": "", "day": "SUN"},
        {"scope": "day", "day": "FRI"},
        {"scope": "day"},
        {"scope": "period", "start": "07:00"},
        {"scope": "period"},
        {"scope": "day", "day": "SUN", "blocked": "yes"},
        {"scope": "day", "day": "SUN", "blocked": 1},
    ],
)
def test_scope_refuses_what_it_cannot_block(body: dict) -> None:
    scenario = _scenario("bad")
    resp = _post(scenario.id, body)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "VALIDATION"
    scenario.refresh_from_db()
    assert scenario.blocked_slots == []


def test_scope_refused_on_a_published_scenario() -> None:
    scenario = _scenario("pub", status="published")
    resp = _post(scenario.id, {"scope": "day", "day": "SUN"})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "SCENARIO_PUBLISHED"


def _meeting(board: DeliveryBoard, code: str, day: str, start: str) -> SectionPlacement:
    section = TermSection.objects.create(
        scenario=board.scenario,
        source_tag="tw_auto",
        course_key=code,
        course_code=code,
        course_number=code[-3:],
        course_name=code,
        section="S1",
    )
    return SectionPlacement.objects.create(
        board=board, term_section=section, day=day, start_time=start, end_time="10:15", room="R1"
    )


def test_scope_counts_the_meetings_in_its_cells_moves_none_and_publish_flags_them() -> None:
    scenario = _scenario("occupied")
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="T1", nominal_term=1, program="AI"
    )
    other_board = DeliveryBoard.objects.create(
        scenario=scenario, label="T2", nominal_term=2, program="AI"
    )
    stranger = TimetableScenario.objects.create(academic_year="1448", term="1", name="elsewhere")
    stranger_board = DeliveryBoard.objects.create(
        scenario=stranger, label="T1", nominal_term=1, program="AI"
    )
    tuesday = _meeting(board, "AI101", "TUE", "09:00")
    wednesday = _meeting(other_board, "AI102", "WED", "09:00")
    _meeting(stranger_board, "AI103", "TUE", "09:00")

    day = _post(scenario.id, {"scope": "day", "day": "TUE"}).json()
    assert day["occupied"] == 1
    period = _post(scenario.id, {"scope": "period", "start": "09:00", "blocked": True}).json()
    assert period["occupied"] == 2

    # A block never moves a meeting; the publish check flags each one.
    for meeting, where in ((tuesday, ("TUE", "09:00")), (wednesday, ("WED", "09:00"))):
        meeting.refresh_from_db()
        assert (meeting.day, meeting.start_time) == where
    flagged = [
        item
        for item in check_publish_readiness(scenario.id)["blocker_items"]
        if item["code"] == "board_blocked_slot_placements"
    ]
    assert sorted((item["board_label"], item["count"]) for item in flagged) == [
        ("T1", 1),
        ("T2", 1),
    ]
    # The other scenario's blocked list is untouched.
    stranger.refresh_from_db()
    assert stranger.blocked_slots == []


def test_a_cell_counts_the_meetings_in_it_on_every_board_and_moves_none() -> None:
    """A cell's hover toggle blocks a cell with meetings: the answer counts them."""
    scenario = _scenario("cell-occupied")
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="T1", nominal_term=1, program="AI"
    )
    other_board = DeliveryBoard.objects.create(
        scenario=scenario, label="T2", nominal_term=2, program="AI"
    )
    stranger = TimetableScenario.objects.create(
        academic_year="1448", term="1", name="elsewhere-cell"
    )
    stranger_board = DeliveryBoard.objects.create(
        scenario=stranger, label="T1", nominal_term=1, program="AI"
    )
    tuesday = _meeting(board, "AI101", "TUE", "09:00")
    _meeting(other_board, "AI102", "TUE", "09:00")
    # Not in the cell: another start that day, the same start another day,
    # and the same cell in another scenario.
    _meeting(board, "AI104", "TUE", "10:30")
    _meeting(board, "AI105", "WED", "09:00")
    _meeting(stranger_board, "AI103", "TUE", "09:00")

    blocked = _post(scenario.id, {"day": "TUE", "start": "09:00"}).json()
    assert (blocked["blocked"], blocked["occupied"]) == (True, 2)
    tuesday.refresh_from_db()
    assert (tuesday.day, tuesday.start_time) == ("TUE", "09:00")
    # Unblocking answers the same count (the page says it only for a block).
    unblocked = _post(scenario.id, {"day": "TUE", "start": "09:00"}).json()
    assert (unblocked["blocked"], unblocked["occupied"]) == (False, 2)
    assert _post(scenario.id, {"day": "THU", "start": "09:00"}).json()["occupied"] == 0
