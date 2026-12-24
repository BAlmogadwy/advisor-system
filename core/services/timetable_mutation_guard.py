"""Reject interactive writes while a planner owns a scenario.

Manual edits hold the scenario lock through their write. Planner submission
holds the same lock through job creation, then dispatches after committing.
SQLite writable transactions use BEGIN IMMEDIATE in the project settings;
PostgreSQL uses the scenario row lock. Internal worker services bypass this UI
guard, so cooperative execution and cancellation keep their existing behavior.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps
from typing import Any

from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse

from core.models import (
    DeliveryBoard,
    PlannerJob,
    SectionPlacement,
    TermSection,
    TimetableRepairGlobalPlan,
    TimetableRepairRun,
    TimetableScenario,
)
from core.services.access.gate import passed
from core.services.access.resolver import enabled
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, get_user_role


class ScenarioPlannerBusy(Exception):
    def __init__(self, job: PlannerJob) -> None:
        self.job = job
        super().__init__("This scenario is being updated by a planner job. Wait for it to finish.")


class ScenarioPublished(Exception):
    """Submission must re-check published status under the same scenario lock."""


def active_planner_job(scenario_id: int) -> PlannerJob | None:
    return (
        PlannerJob.objects.filter(
            scenario_id=scenario_id,
            status__in=(PlannerJob.STATUS_QUEUED, PlannerJob.STATUS_RUNNING),
        )
        .order_by("-submitted_at", "-id")
        .first()
    )


def scenario_resource_ids(
    scenario_id: int, *, section_ids: tuple[int, ...] = ()
) -> tuple[set[int], set[int]]:
    """Owners and board copies of a shared section form one write resource.

    Include explicit section IDs when creating a new board copy, before that
    placement exists. Historical cross-owner rows require the same protection
    as intentionally shared imported sections.
    """
    related = {scenario_id}
    sections = set(section_ids)
    while True:
        sections.update(
            TermSection.objects.filter(scenario_id__in=related).values_list("id", flat=True)
        )
        sections.update(
            SectionPlacement.objects.filter(board__scenario_id__in=related).values_list(
                "term_section_id", flat=True
            )
        )
        owners = set(
            TermSection.objects.filter(pk__in=sections, scenario_id__isnull=False).values_list(
                "scenario_id", flat=True
            )
        )
        owners.update(
            SectionPlacement.objects.filter(term_section_id__in=sections).values_list(
                "board__scenario_id", flat=True
            )
        )
        expanded = related | owners
        if expanded == related:
            return related, sections
        related = expanded


def related_scenario_ids(scenario_id: int, *, section_ids: tuple[int, ...] = ()) -> set[int]:
    return scenario_resource_ids(scenario_id, section_ids=section_ids)[0]


def conflicting_planner_job(
    scenario_ids: set[int], section_ids: set[int] | None = None
) -> PlannerJob | None:
    # A rebuild may have removed the rows that connected its board copies.
    # Persisted ownership outlives those intermediate section replacements.
    for job in PlannerJob.objects.filter(
        status__in=(PlannerJob.STATUS_QUEUED, PlannerJob.STATUS_RUNNING)
    ).order_by("-submitted_at", "-id"):
        params = job.params or {}
        owned = {job.scenario_id, *params.get("owned_scenario_ids", [])}
        owned_sections = set(params.get("owned_term_section_ids", []))
        if owned & scenario_ids or owned_sections & (section_ids or set()):
            return job
    return None


class _ScenarioScopeChanged(Exception):
    pass


@contextmanager
def scenario_write_scope(
    scenario_id: int, *, section_ids: tuple[int, ...] = ()
) -> Iterator[tuple[list[TimetableScenario], set[int]]]:
    """Lock related scenarios in one order, retrying a changed shared scope."""
    while True:
        try:
            with transaction.atomic():
                resource_ids = scenario_resource_ids(scenario_id, section_ids=section_ids)
                related = resource_ids[0]
                scenarios = list(
                    TimetableScenario.objects.select_for_update()
                    .filter(pk__in=related)
                    .order_by("pk")
                )
                if scenario_resource_ids(scenario_id, section_ids=section_ids) != resource_ids:
                    # Another writer may have added a board copy while this
                    # transaction waited. Release before extending lock order.
                    raise _ScenarioScopeChanged
                yield scenarios, related
            return
        except _ScenarioScopeChanged:
            continue


def scenario_busy_response(job: PlannerJob) -> JsonResponse:
    from core.services.planner_job_runner import serialize_planner_job

    return JsonResponse(
        {
            "ok": False,
            "error": {
                "code": "SCENARIO_BUSY",
                "message": str(ScenarioPlannerBusy(job)),
                "details": {
                    "scenario_id": job.scenario_id,
                    "active_job": serialize_planner_job(job),
                },
            },
        },
        status=409,
    )


def reject_active_planner_job(scenario_id: int) -> JsonResponse | None:
    resources = scenario_resource_ids(scenario_id)
    job = conflicting_planner_job(*resources)
    if job:
        from core.services.planner_job_runner import reconcile_stale_planner_jobs

        if reconcile_stale_planner_jobs():
            job = conflicting_planner_job(*resources)
    return scenario_busy_response(job) if job else None


# No row has an id past a signed 64-bit column, and an ``__in`` lookup on one
# raises (Django bounds only exact/gt/gte/lt/lte): such an id locks nothing.
_MAX_DB_ID = 2**63 - 1


def _scenario_id(
    request: HttpRequest, arguments: dict[str, Any], *, payload_scope: str
) -> int | None:
    try:
        if arguments.get("scenario_id") is not None:
            return int(arguments["scenario_id"])
        if arguments.get("placement_id") is not None:
            value = (
                SectionPlacement.objects.filter(pk=arguments["placement_id"])
                .values_list(
                    "board__scenario_id",
                    flat=True,
                )
                .first()
            )
            return int(value) if value is not None else None
        if arguments.get("run_id") is not None:
            value = (
                TimetableRepairRun.objects.filter(pk=arguments["run_id"])
                .values_list(
                    "scenario_id",
                    flat=True,
                )
                .first()
            )
            return int(value) if value is not None else None
        if arguments.get("plan_id") is not None:
            value = (
                TimetableRepairGlobalPlan.objects.filter(pk=arguments["plan_id"])
                .values_list(
                    "scenario_id",
                    flat=True,
                )
                .first()
            )
            return int(value) if value is not None else None
        payload = json.loads(request.body or b"{}")
        if not isinstance(payload, dict):
            return None
        if payload_scope == "scenario" and payload.get("scenario_id") is not None:
            return int(payload["scenario_id"])
        if payload_scope == "section" and payload.get("term_section_id") is not None:
            # The section's owner: the scenario the cap is written to.
            value = (
                TermSection.objects.filter(pk=int(payload["term_section_id"]))
                .values_list("scenario_id", flat=True)
                .first()
            )
            return int(value) if value is not None else None
        if payload_scope == "board" and payload.get("board_id") is not None:
            value = (
                DeliveryBoard.objects.filter(pk=int(payload["board_id"]))
                .values_list(
                    "scenario_id",
                    flat=True,
                )
                .first()
            )
            return int(value) if value is not None else None
    except (ValueError, TypeError, OverflowError, UnicodeDecodeError, json.JSONDecodeError):
        # Invalid input retains the endpoint's existing validation response
        # (OverflowError: an infinite JSON number such as 1e999 as an id).
        return None
    return None


def guard_manual_scenario_write(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    signature = inspect.signature(view)
    payload_scope = (
        "scenario"
        if view.__name__ == "tw_board_create_view"
        else "section"
        if view.__name__ == "tw_section_capacity_view"
        else "board"
    )

    @wraps(view)
    def guarded(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        # Leave authentication, role and method responses to the endpoint.
        allowed = (
            passed(request)
            if enabled()
            else get_user_role(request.user) in {ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN}
        )
        if request.method != "POST" or not allowed:
            return view(request, *args, **kwargs)
        arguments = dict(signature.bind_partial(request, *args, **kwargs).arguments)
        scenario_id = _scenario_id(request, arguments, payload_scope=payload_scope)
        if scenario_id is None or not 0 < scenario_id <= _MAX_DB_ID:
            return view(request, *args, **kwargs)
        section_ids: tuple[int, ...] = ()
        try:
            payload = json.loads(request.body or b"{}")
            if isinstance(payload, dict) and payload.get("term_section_id") is not None:
                section_id = int(payload["term_section_id"])
                if 0 < section_id <= _MAX_DB_ID:
                    section_ids = (section_id,)
        except (ValueError, TypeError, OverflowError, UnicodeDecodeError, json.JSONDecodeError):
            pass  # the endpoint answers bad input itself (1e999 is an OverflowError)
        from core.services.planner_job_runner import reconcile_stale_planner_jobs

        while True:
            job = None
            with scenario_write_scope(scenario_id, section_ids=section_ids) as (scenarios, related):
                scenario = next((row for row in scenarios if row.pk == scenario_id), None)
                # Preserve the endpoint's existing missing/published response.
                if scenario is not None and scenario.status != "published":
                    resources = scenario_resource_ids(scenario_id, section_ids=section_ids)
                    job = conflicting_planner_job(related, resources[1])
                if job is None:
                    return view(request, *args, **kwargs)
            # A worker that died cannot close its own job, so the edit does it. Never under
            # the scenario lock: a finishing worker locks its job first, then the timetable.
            if not reconcile_stale_planner_jobs():
                return scenario_busy_response(job)

    return guarded
