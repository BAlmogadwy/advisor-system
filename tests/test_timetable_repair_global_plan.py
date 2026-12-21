"""The whole-board ("global") repair plan, built one search at a time (2026-12-21).

Before, one 45 s wall clock, preparation included, covered every section the plan
picked, so production plans searched 3 or 4 of 8; the plan moved one meeting
only and never took a two-section move. Now each picked section is searched the
two ways a production board needed (the meeting alone, all lectures together),
each search with its own budget, two-section moves included, and the chosen
items are trial-applied together before review.
"""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone

from core.models import (
    SectionPlacement,
    StudentTermSection,
    TimetableRepairApproval,
    TimetableRepairGlobalPlan,
    TimetableRepairGlobalPlanItem,
    TimetableRepairRun,
    TimetableRepairSnapshot,
)
from core.services import timetable_repair as repair_service
from core.services.job_runtime import solver_slot
from core.services.timetable_repair import (
    TimetableRepairOperationError,
    advance_global_repair_plan,
    apply_global_repair_plan,
    approve_global_repair_plan,
    create_global_repair_plan,
    rollback_global_repair_plan,
    start_global_repair_plan,
)
from tests.test_timetable_repair_foundation import (
    _fake_simulation_opportunity,
    _fixture,
    _login_general,
    _make_actual_unresolved_scope,
    _partner_pairs,
    _slot,
)

pytestmark = pytest.mark.django_db

PLAN = {"program": "AI", "nominal_term": 1, "limits": {"max_candidates": 1}}


def _steps(plan_id: str) -> list[dict]:
    return TimetableRepairGlobalPlan.objects.get(id=plan_id).simulation_json["build"]["steps"]


def test_every_picked_section_is_searched_each_with_the_plan_s_whole_budget() -> None:
    """No search waits on another's clock: each run gets the plan's own limits."""
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101", "DS201"])

    plan = create_global_repair_plan(scenario_id=scenario.id, max_placements=3, **PLAN)

    build = plan["build"]
    assert build["building"] is False
    assert build["total"] == 3  # AI101 S1, DS201 S1, AI101 S2: one meeting each
    assert build["finished"] == 3 and build["errors"] == 0
    plan_row = TimetableRepairGlobalPlan.objects.get(id=plan["plan"]["id"])
    limits = plan_row.request_payload["limits"]
    assert (
        limits["max_total_solver_seconds"]
        == repair_service.DEFAULT_LIMITS["max_total_solver_seconds"]
    )
    runs = TimetableRepairRun.objects.filter(scenario=scenario)
    assert runs.count() == 3
    assert {run.request_payload["limits"]["max_total_solver_seconds"] for run in runs} == {
        limits["max_total_solver_seconds"]
    }
    assert plan_row.simulation_json["errors"] == []
    assert plan["summary"]["searches"] == {
        "total": 3,
        "finished": 3,
        "errors": 0,
        "untested_candidates": 0,
        "move_scopes": ["single_session", "lectures_only"],
        "two_section_items": 0,
    }


def test_a_section_with_two_lectures_is_searched_both_ways_and_each_move_once() -> None:
    scenario, placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    second = SectionPlacement.objects.create(
        board=placement.board,
        term_section=placement.term_section,
        day="SUN",
        start_time="11:00",
        end_time="12:15",
        room="AI100",
    )
    alt = SectionPlacement.objects.get(board=placement.board, term_section__section="S2")
    targets = repair_service._simulation_placement_targets(
        placements=list(
            SectionPlacement.objects.filter(
                id__in=[placement.id, second.id, alt.id]
            ).select_related("board", "term_section")
        ),
        blocked_by_course={"AI101": [1002]},
        max_placements=3,
        max_students=10,
    )

    steps, merged = repair_service._global_plan_build_steps(targets)

    assert [(row["placement_id"], row["move_scope"]) for row in steps] == [
        (placement.id, "single_session"),
        (placement.id, "lectures_only"),
        (second.id, "single_session"),
        (alt.id, "single_session"),  # one meeting: the meeting alone covers it
    ]
    assert steps[1]["meeting_ids"] == sorted([placement.id, second.id])
    # Both lectures of S1 were picked: all lectures together is searched once.
    assert merged == [
        {
            "placement_id": second.id,
            "course_key": "AI101",
            "section": "S1",
            "move_scope": "lectures_only",
            "same_as_step": 1,
        }
    ]
    assert {row["status"] for row in steps} == {"pending"}


def test_the_plan_is_built_one_search_per_advance_and_approved_only_once_finished() -> None:
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101", "DS201"])

    started = start_global_repair_plan(scenario_id=scenario.id, max_placements=2, **PLAN)
    plan_id = started["plan"]["id"]

    assert started["build"] == {
        "building": True,
        "total": 2,
        "finished": 0,
        "errors": 0,
        "untested_candidates": 0,
        "current": {"course_key": "AI101", "section": "S1", "move_scope": "single_session"},
    }
    assert started["summary"]["status"] == "building"
    assert TimetableRepairRun.objects.filter(scenario=scenario).count() == 0
    with pytest.raises(TimetableRepairOperationError) as caught:
        approve_global_repair_plan(plan_id)
    assert caught.value.code == "REPAIR_GLOBAL_PLAN_BUILDING"

    first = advance_global_repair_plan(plan_id)
    assert first["advance"] == {"did": "search"}
    assert (first["build"]["finished"], first["build"]["current"]["course_key"]) == (1, "DS201")
    assert TimetableRepairRun.objects.filter(scenario=scenario).count() == 1
    assert first["items"] == []

    second = advance_global_repair_plan(plan_id)
    assert second["advance"] == {"did": "search"}
    assert second["build"]["building"] is True and second["build"]["current"] is None

    finished = advance_global_repair_plan(plan_id)
    assert finished["advance"] == {"did": "finish"}
    assert finished["build"]["building"] is False
    assert finished["plan"]["status"] == TimetableRepairGlobalPlan.STATUS_DRAFT
    assert finished["summary"]["status"] == TimetableRepairGlobalPlan.STATUS_DRAFT
    assert len(finished["items"]) == 1

    assert advance_global_repair_plan(plan_id)["advance"] == {"did": "none"}
    assert approve_global_repair_plan(plan_id)["plan"]["status"] == "approved"


def test_a_claimed_search_never_runs_twice_and_a_lost_one_is_claimed_again() -> None:
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    plan_id = start_global_repair_plan(scenario_id=scenario.id, max_placements=1, **PLAN)["plan"][
        "id"
    ]

    did, step, lost_token = repair_service._claim_global_plan_step(plan_id)
    assert did == "search"
    # Another page holds the one open search: this call neither runs it nor finishes.
    waited = advance_global_repair_plan(plan_id)
    assert waited["advance"] == {"did": "wait"}
    assert TimetableRepairRun.objects.filter(scenario=scenario).count() == 0

    plan = TimetableRepairGlobalPlan.objects.get(id=plan_id)
    plan.simulation_json["build"]["steps"][0]["claimed_at"] = (
        timezone.now() - timedelta(seconds=repair_service.GLOBAL_PLAN_STEP_LEASE_SECONDS + 1)
    ).isoformat()
    plan.save(update_fields=["simulation_json"])
    again = advance_global_repair_plan(plan_id)
    assert again["advance"] == {"did": "search"}
    recorded = _steps(plan_id)[0]
    assert recorded["status"] == "done" and recorded["claim"] != lost_token
    assert recorded["attempts"] == 2

    # The call that lost its claim reports late: its answer is dropped.
    repair_service._run_global_plan_step(plan_id, step, lost_token)
    assert _steps(plan_id)[0] == recorded
    assert advance_global_repair_plan(plan_id)["advance"] == {"did": "finish"}


def test_a_search_that_never_reports_back_is_tried_twice_then_given_up() -> None:
    """A search the server stops (gunicorn's 120 s) leaves its claim; it is tried
    once more, then recorded as an error so the plan still finishes."""
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    plan_id = start_global_repair_plan(scenario_id=scenario.id, max_placements=1, **PLAN)["plan"][
        "id"
    ]
    assert repair_service.GLOBAL_PLAN_STEP_LEASE_SECONDS > 120  # never taken from a live request

    def lose_the_claim() -> None:
        plan = TimetableRepairGlobalPlan.objects.get(id=plan_id)
        plan.simulation_json["build"]["steps"][0]["claimed_at"] = (
            timezone.now() - timedelta(seconds=repair_service.GLOBAL_PLAN_STEP_LEASE_SECONDS + 1)
        ).isoformat()
        plan.save(update_fields=["simulation_json"])

    for attempt in (1, 2):
        did, step, _token = repair_service._claim_global_plan_step(plan_id)
        assert (did, step["attempts"]) == ("search", attempt)
        lose_the_claim()

    finished = advance_global_repair_plan(plan_id)

    assert finished["advance"] == {"did": "finish"}
    assert finished["build"]["errors"] == 1 and finished["build"]["building"] is False
    assert finished["plan"]["status"] == TimetableRepairGlobalPlan.STATUS_EMPTY
    assert _steps(plan_id)[0]["error"] == "The search did not finish in time (2 tries)."
    assert TimetableRepairRun.objects.filter(scenario=scenario).count() == 0


def test_a_search_that_fails_is_recorded_and_the_plan_still_finishes(monkeypatch) -> None:
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])

    def broken(**_kwargs):
        raise SectionPlacement.DoesNotExist("placement removed")

    monkeypatch.setattr(repair_service, "analyse_timetable_repair", broken)
    plan = create_global_repair_plan(scenario_id=scenario.id, max_placements=1, **PLAN)

    assert plan["build"] == {**plan["build"], "finished": 1, "errors": 1, "building": False}
    assert plan["plan"]["status"] == TimetableRepairGlobalPlan.STATUS_EMPTY
    assert _steps(plan["plan"]["id"])[0]["error"] == "placement removed"


def test_the_plan_takes_a_two_section_move_and_rollback_restores_both(monkeypatch) -> None:
    scenario, placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    partner = SectionPlacement.objects.get(board=placement.board, term_section__course_key="DS201")
    before = {placement.id: _slot(placement), partner.id: _slot(partner)}
    _partner_pairs(monkeypatch, partner, ("THU", "09:00", "10:15"))

    plan = create_global_repair_plan(scenario_id=scenario.id, max_placements=1, **PLAN)

    assert [item["status"] for item in plan["items"]] == ["ready"]
    item = plan["items"][0]
    assert item["metrics"]["partner"]["label"] == "DS201 S1"
    assert item["metrics"]["section_label"] == "AI101 S1"
    assert {move["placement_id"] for move in item["metrics"]["moves"]} == {
        placement.id,
        partner.id,
    }
    assert {move["section_label"] for move in item["metrics"]["moves"]} == {
        "AI101 S1",
        "DS201 S1",
    }
    assert partner.term_section_id in item["impact"]["section_ids"]
    assert plan["summary"]["searches"]["two_section_items"] == 1
    plan_id = plan["plan"]["id"]

    approve_global_repair_plan(plan_id)
    apply_global_repair_plan(plan_id)

    assert _slot(partner)[:3] == ("THU", "09:00", "10:15")
    assert _slot(placement) != before[placement.id]

    rollback_global_repair_plan(plan_id)

    assert {placement.id: _slot(placement), partner.id: _slot(partner)} == before


def test_a_pair_s_partner_course_keeps_another_option_on_that_course_out() -> None:
    pair = _fake_simulation_opportunity(
        index=1, course_key="AI101", blocked_recovered=5, affected_students=[1], section_ids=[10]
    )
    pair["best_candidate"]["partner"] = {"term_section_id": 20, "course_key": "DS201"}
    other = _fake_simulation_opportunity(
        index=2, course_key="DS201", blocked_recovered=4, affected_students=[2], section_ids=[30]
    )

    plan = repair_service._simulation_batch_plan(
        opportunity_rows=[pair, other], max_opportunities=5
    )

    assert [row["course_key"] for row in plan["selected"]] == ["AI101"]
    assert plan["selected"][0]["partner"]["course_key"] == "DS201"
    assert [(row["course_key"], row["code"]) for row in plan["skipped"]] == [
        ("DS201", "COURSE_OVERLAP")
    ]


def _moving(*moves: tuple[str, str, str, str]) -> SimpleNamespace:
    return SimpleNamespace(
        candidate_id=f"cand_{moves[0][0]}",
        metrics_json={
            "move_scope": {
                "moves": [
                    {
                        "placement_id": index + 1,
                        "day": day,
                        "start": start,
                        "end": end,
                        "room": room,
                    }
                    for index, (day, start, end, room) in enumerate(moves)
                ]
            }
        },
    )


def test_the_room_check_covers_every_meeting_each_item_moves() -> None:
    first = _moving(("MON", "09:00", "10:15", "R1"), ("WED", "09:00", "10:15", "R2"))
    clash = _moving(("TUE", "09:00", "10:15", "R1"), ("WED", "09:30", "10:45", "R2"))
    apart = _moving(("TUE", "09:00", "10:15", "R1"), ("WED", "09:30", "10:45", "R3"))

    conflict = repair_service._global_plan_destination_conflict(clash, [first])

    assert (conflict["code"], conflict["room"], conflict["day"]) == (
        "DESTINATION_ROOM_OVERLAP",
        "R2",
        "WED",
    )
    assert repair_service._global_plan_destination_conflict(apart, [first]) is None


def _placements(scenario) -> list[tuple]:
    return sorted(
        SectionPlacement.objects.filter(board__scenario=scenario).values_list(
            "id", "day", "start_time", "end_time", "room"
        )
    )


def test_the_trial_apply_leaves_no_trace() -> None:
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    layout = _placements(scenario)
    seats = sorted(StudentTermSection.objects.values_list("student_id", "term_section_id"))

    plan = create_global_repair_plan(scenario_id=scenario.id, max_placements=1, **PLAN)

    assert [item["status"] for item in plan["items"]] == ["ready"]
    assert _placements(scenario) == layout
    assert sorted(StudentTermSection.objects.values_list("student_id", "term_section_id")) == seats
    run_id = plan["items"][0]["run_id"]
    assert set(
        TimetableRepairApproval.objects.filter(run_id=run_id).values_list("status", flat=True)
    ) == {TimetableRepairApproval.STATUS_PENDING}
    assert not TimetableRepairSnapshot.objects.filter(
        run_id=run_id, kind=TimetableRepairSnapshot.KIND_AFTER
    ).exists()


def test_an_item_the_trial_refuses_is_skipped_with_its_reason(monkeypatch) -> None:
    """Refused after its writes: they are undone with it, and the plan says why."""
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    layout = _placements(scenario)
    real_apply = repair_service.apply_approved_repair_candidate

    def apply_then_refuse(*args, **kwargs):
        real_apply(*args, **kwargs)
        raise TimetableRepairOperationError(
            "Candidate is no longer feasible; run a fresh analysis",
            code="REPAIR_CANDIDATE_STALE",
            status=409,
        )

    monkeypatch.setattr(repair_service, "apply_approved_repair_candidate", apply_then_refuse)

    plan = create_global_repair_plan(scenario_id=scenario.id, max_placements=1, **PLAN)

    assert plan["plan"]["status"] == TimetableRepairGlobalPlan.STATUS_EMPTY
    assert [item["status"] for item in plan["items"]] == ["skipped"]
    assert plan["items"][0]["metrics"]["skip_reason"]["source"] == "trial_apply"
    assert [row["code"] for row in plan["summary"]["skipped"]] == ["REPAIR_CANDIDATE_STALE"]
    assert _placements(scenario) == layout


def test_each_item_is_tried_after_the_ones_before_it_and_all_is_undone(monkeypatch) -> None:
    """The second item sees the first one's write; a refused item's own writes
    are undone before the next is tried; an unexpected error refuses its item
    only; and the trial undoes everything."""
    scenario, placement = _fixture()
    original = _slot(placement)
    calls, seen = [], []

    def approve(run_id, candidate_id, **_kwargs):
        calls.append(("approve", run_id))

    def apply(run_id, candidate_id, **_kwargs):
        calls.append(("apply", run_id))
        row = SectionPlacement.objects.get(id=placement.id)
        seen.append((run_id, row.day, row.room))
        if run_id == "first":
            SectionPlacement.objects.filter(id=placement.id).update(day="THU")
        elif run_id == "second":
            SectionPlacement.objects.filter(id=placement.id).update(room="AI103")
            raise TimetableRepairOperationError("Room taken", code="REPAIR_CANDIDATE_STALE")
        else:
            raise ValueError("unexpected")

    monkeypatch.setattr(repair_service, "approve_repair_candidate", approve)
    monkeypatch.setattr(repair_service, "apply_approved_repair_candidate", apply)
    items = [
        SimpleNamespace(id=index, repair_run_id=run_id, candidate=SimpleNamespace(candidate_id="c"))
        for index, run_id in enumerate(["first", "second", "third"], start=1)
    ]

    refused = repair_service._global_plan_trial_apply(items)

    assert calls == [
        (step, run_id) for run_id in ["first", "second", "third"] for step in ["approve", "apply"]
    ]
    assert seen == [
        ("first", original[0], original[3]),
        ("second", "THU", original[3]),
        ("third", "THU", original[3]),  # none of the refused second's write
    ]
    assert {item_id: row["code"] for item_id, row in refused.items()} == {
        2: "REPAIR_CANDIDATE_STALE",
        3: "REPAIR_GLOBAL_PLAN_TRIAL_ERROR",
    }
    assert refused[3]["message"] == "unexpected"
    assert _slot(placement) == original


def test_the_trial_stops_trying_items_when_its_time_is_up(monkeypatch) -> None:
    """The first item is always tried; the rest wait for the time left, so the
    plan's last step stays inside one request."""
    scenario, _placement = _fixture()
    calls = []
    monkeypatch.setattr(repair_service, "GLOBAL_PLAN_TRIAL_SECONDS", 0)
    monkeypatch.setattr(
        repair_service, "approve_repair_candidate", lambda run_id, *_a, **_k: calls.append(run_id)
    )
    monkeypatch.setattr(repair_service, "apply_approved_repair_candidate", lambda *_a, **_k: None)
    items = [
        SimpleNamespace(
            id=index, repair_run_id=f"run-{index}", candidate=SimpleNamespace(candidate_id="c")
        )
        for index in (1, 2, 3)
    ]

    refused = repair_service._global_plan_trial_apply(items)

    assert calls == ["run-1"]
    assert {item_id: row["code"] for item_id, row in refused.items()} == {
        2: "REPAIR_GLOBAL_PLAN_TRIAL_TIME",
        3: "REPAIR_GLOBAL_PLAN_TRIAL_TIME",
    }


def test_an_item_left_out_for_time_says_so(monkeypatch) -> None:
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    monkeypatch.setattr(
        repair_service,
        "_global_plan_trial_apply",
        lambda items: {
            item.id: {
                "code": "REPAIR_GLOBAL_PLAN_TRIAL_TIME",
                "message": "Not tried with the items before it in time",
                "details": {},
            }
            for item in items
        },
    )

    plan = create_global_repair_plan(scenario_id=scenario.id, max_placements=1, **PLAN)

    assert [item["status"] for item in plan["items"]] == ["skipped"]
    assert plan["summary"]["skipped"][0]["code"] == "REPAIR_GLOBAL_PLAN_TRIAL_TIME"
    assert plan["summary"]["skipped"][0]["message"] == (
        "Not tried with the items before it in time; build a new plan once this one is applied."
    )


def test_a_plan_may_take_one_item_per_picked_section(monkeypatch) -> None:
    """Not the scan's five: the page picks eight sections by default."""
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    caps = []
    real_result = repair_service._scope_scan_result

    def result(**kwargs):
        caps.append(kwargs["max_batch_opportunities"])
        return real_result(**kwargs)

    monkeypatch.setattr(repair_service, "_scope_scan_result", result)
    create_global_repair_plan(scenario_id=scenario.id, max_placements=7, **PLAN)
    create_global_repair_plan(scenario_id=scenario.id, max_placements=2, **PLAN)

    assert caps == [7, repair_service.DEFAULT_LIMITS["max_batch_opportunities"]]


def test_a_plan_left_building_before_it_had_searches_is_never_approved() -> None:
    scenario, _placement = _fixture()
    plan = TimetableRepairGlobalPlan.objects.create(
        scenario=scenario,
        request_signature="v1",
        summary_json={"status": "building"},
    )

    assert advance_global_repair_plan(plan.id)["advance"] == {"did": "none"}
    with pytest.raises(TimetableRepairOperationError) as caught:
        approve_global_repair_plan(plan.id)
    assert caught.value.code == "REPAIR_GLOBAL_PLAN_BUILDING"


def test_advance_answers_busy_while_another_solve_holds_the_solver(client: Client) -> None:
    scenario, _placement = _fixture()
    _make_actual_unresolved_scope(scenario, unresolved_courses=["AI101"])
    _login_general(client)
    created = client.post(
        "/ops/tw/repair/global-plans/",
        data=json.dumps({"scenario_id": scenario.id, "max_placements": 1, **PLAN}),
        content_type="application/json",
    ).json()
    plan_id = created["plan"]["id"]

    with solver_slot(holder="planner"):
        busy = client.post(
            f"/ops/tw/repair/global-plans/{plan_id}/advance/",
            data="{}",
            content_type="application/json",
        )

    assert busy.status_code == 503
    assert busy.json()["error"]["code"] == "SERVER_BUSY"
    assert _steps(plan_id)[0]["status"] == "pending"  # nothing was claimed
    assert TimetableRepairGlobalPlanItem.objects.filter(plan_id=plan_id).count() == 0
