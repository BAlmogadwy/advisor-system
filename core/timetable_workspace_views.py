"""
core/timetable_workspace_views.py
Timetable Builder Workspace -- page view + JSON API endpoints.

All API endpoints return ``JsonResponse`` with a top-level ``"ok"`` boolean.
Successful responses include ``"ok": true`` plus the data payload; errors
include ``"ok": false`` plus an ``"error"`` object with ``code`` and
``message`` fields.

Authentication / Authorisation
------------------------------
Every endpoint requires ``@login_required`` **and** the General Advisor or
Super Admin role (enforced by ``_require_general_advisor``).  Published
scenarios are immutable -- any mutation attempt returns
``SCENARIO_PUBLISHED`` (HTTP 400).

Endpoint catalogue
------------------
Page
    GET  timetable_workspace_page        -- render the SPA shell

Scenarios
    GET  tw_scenarios_list_view          -- list scenarios for year/term
    POST tw_scenario_create_view         -- create a new scenario
    POST tw_scenario_copy_view           -- copy the workspace into a new draft
    GET  tw_scenario_detail_view         -- get scenario detail
    POST tw_scenario_slots_update_view   -- edit scenario slot config
    POST tw_scenario_publish_view        -- publish (lock) a scenario
    GET  tw_scenario_budget_view         -- section budget consumption
    GET  tw_scenario_export_view         -- download XLSX export

Generate
    POST tw_generate_workspace_view      -- create scenario + boards + students

Boards
    GET  tw_boards_list_view             -- list boards for a scenario
    POST tw_board_create_view            -- create a board
    GET  tw_board_detail_view            -- board detail + placements
    GET  tw_board_summary_view           -- board summary stats
    GET  tw_board_conflicts_view         -- full conflict analysis
    GET  tw_board_capacity_view          -- demand vs raw capacity
    GET  tw_board_unplaced_view          -- unplaced sections for a board

Placements
    POST tw_placement_create_view        -- place an existing section on a board
    POST tw_placement_create_planned_view -- auto-create section + place it
    POST tw_placement_move_view          -- move placement to new slot
    POST tw_placement_remove_view        -- remove placement
    POST tw_placement_lock_view          -- toggle lock on a placement
    POST tw_placement_own_time_view      -- start a class a few minutes off its slot
    POST tw_placement_own_time_preview_view -- what that would do (writes nothing)
    POST tw_placement_programme_preference_view -- mark a section mainly for a programme

Slot Templates
    GET  tw_slot_templates_list_view     -- list slot templates
    POST tw_slot_template_create_view    -- create a slot template
    POST tw_slot_template_update_view    -- save a slot template over itself
    POST tw_slot_template_delete_view    -- delete a slot template
"""

from __future__ import annotations

import functools
import json
import logging
import math
import re
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import F
from django.db.models.functions import Lower
from django.http import FileResponse, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.models import (
    DeliveryBoard,
    ScenarioSectionBudget,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimeSlotTemplate,
    TimetableRepairGlobalPlan,
    TimetableRepairJob,
    TimetableRepairRun,
    TimetableScenario,
)
from core.services import timetable_kept_teachers, timetable_list
from core.services.academic_settings import load_defaults
from core.services.access import guards
from core.services.access.catalogue import ELECTIVES_EDIT, TIMETABLE_EDIT, TIMETABLE_VIEW
from core.services.access.gate import passed
from core.services.access.resolver import access_of, enabled
from core.services.access.targets import (
    Place,
    codes_of,
    department_of,
    new_side,
    planned_of,
    scenario_areas,
    scenario_places,
)
from core.services.access.targets import timetable as timetable_area
from core.services.access.teachers import names_teachers
from core.services.audit import log_audit_event
from core.services.board_ownership import external_shared_section_ids
from core.services.job_runtime import (
    HOLDER_EXAM_JOB,
    HOLDER_PLANNER,
    HOLDER_REPAIR_ANALYSIS,
    SolverBusy,
    solver_slot,
)
from core.services.natural_order import natural_key
from core.services.programme_meeting_patterns import (
    budget_value,
    resolve_for_keys,
    scenario_programmes,
)
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, get_user_role
from core.services.request_lanes import preview_lane, server_busy_response
from core.services.section_home_plan import open_for_department, section_homes
from core.services.section_home_report import (
    department_of_each_section,
    department_report,
    departments_of,
)
from core.services.section_move_optimisation import section_move_optimisation_engine
from core.services.section_planning import what_if_limits
from core.services.section_programme_preference import allowed_programmes, normalise_programme
from core.services.section_programmes import (
    filter_sections_for_delivery_board,
    section_is_available_to_delivery_board,
)
from core.services.temp_files import read_and_remove
from core.services.timetable_demand import compute_board_capacity, demand_read_scope
from core.services.timetable_edit_values import (
    ImpossibleValue,
    check_blocked_cell,
    check_rooms,
    check_text,
    meeting_slot,
    not_an_id,
    seat_count,
)
from core.services.timetable_flags import (
    SCHEDULER_NOT_WITH_SAME_TIME,
    is_one_teacher_active,
    is_same_time_teachers_active,
    is_section_programme_preference_enabled,
)
from core.services.timetable_generate import default_generate_slots, generate_workspace_scenario
from core.services.timetable_graph_twin import (
    TimetableGraphError,
    build_scenario_graph_summary,
    build_scenario_graph_view,
    neo4j_status,
    sync_scenario_graph_to_neo4j,
)
from core.services.timetable_meeting_shape import normalise_meeting_pattern
from core.services.timetable_move_outcome import preview_placement_student_outcome_candidates
from core.services.timetable_mutation_guard import (
    ScenarioPlannerBusy,
    ScenarioPublished,
    active_planner_job,
    guard_manual_scenario_write,
    reject_active_planner_job,
    scenario_busy_response,
)
from core.services.timetable_online import OnlineCourseLookup
from core.services.timetable_optimizer_v2 import IncompletePolicyPattern
from core.services.timetable_overlap import HARD_OVERLAP_THRESHOLD
from core.services.timetable_own_times import (
    ClassLocked,
    Columns,
    class_state,
    going_back_ids,
    plan_change,
    preview_change,
    restore,
    stored_start,
    unlocked_count,
    write_change,
)
from core.services.timetable_plan_lens import build_scenario_plan_lens
from core.services.timetable_repair import (
    TimetableRepairOperationError,
    advance_global_repair_plan,
    apply_global_repair_plan,
    approve_global_repair_plan,
    global_repair_plan_detail,
    rollback_global_repair_plan,
    simulate_timetable_repair_scope,
    start_global_repair_plan,
)
from core.services.timetable_repair_jobs import (
    cancel_repair_job,
    get_repair_job,
    list_repair_jobs,
    recover_stale_repair_jobs,
    repair_job_collection_api_contract,
    retry_repair_job,
    serialize_repair_job,
    submit_repair_analysis_job,
    submit_repair_simulation_job,
)
from core.services.timetable_run_seed import parse_run_seed, resolve_run_seed
from core.services.timetable_saved_times import (
    MAX_SAVED_TIMES,
    clean_times_name,
    may_change_times,
    may_set_default_times,
    names_of_savers,
)
from core.services.timetable_scenario_copy import ScenarioCopyError, copy_timetable_scenario
from core.services.timetable_section_capacity import (
    DEFAULT_COURSE_MAX,
    MAX_STUDENTS,
    MIN_STUDENTS,
    capacity_overrides,
    course_max_students,
    section_capacity_key,
    set_section_capacity,
)
from core.services.timetable_section_policy import (
    SectionPolicyError,
    create_policy_section_bundle,
    policy_payload,
    remove_policy_section_bundle,
    section_policy,
    switch_policy_section_bundle,
)
from core.services.timetable_slot_config import (
    GRID_DAYS,
    carry_slot_flags,
    clean_slot_rows,
    confirmation_fingerprint,
    dropped_flagged_columns,
    effective_lab_slots,
    effective_lecture_slots,
    hidden_by_slot_change,
)
from core.services.timetable_student_blockers import build_scenario_student_blockers
from core.services.timetable_teacher_change import (
    TeacherChangeRefused,
    change_teacher,
    take_back,
    teacher_choices,
)
from core.services.timetable_workspace import (
    MeetingShapeMismatch,
    SectionLabelInUse,
    apply_bulk_clean_room_assignments,
    apply_bulk_safe_time_moves,
    assert_section_label_free,
    assign_physical_meeting_room,
    board_placement_read_scope,
    build_scenario_builder_actions,
    check_publish_readiness,
    compute_affected_students,
    compute_board_summary,
    compute_scenario_budget,
    compute_scenario_safety_summary,
    course_meeting_shape_mismatches,
    course_week_of,
    create_planned_section_placements,
    detect_board_conflicts,
    detect_cross_board_conflicts,
    get_scenario_boards_summary,
    preview_bulk_clean_room_assignments,
    preview_bulk_safe_time_moves,
    preview_placement_room_candidates,
    preview_placement_slot_candidates,
    preview_placement_student_evidence,
    preview_planned_section_slot_candidates,
    revalidate_new_classes,
    summarize_cross_board_conflict_impact,
    validate_budget_meeting_pattern,
    validate_placement,
)
from core.sidebar_context import get_sidebar_context

logger = logging.getLogger(__name__)

# WS-E — the V2 optimiser's safety gate (snapshot/restore + regression checks)
# lives in ``timetable_v2_runner`` so it runs identically from the request
# thread and the async planner job runner.

# ── Helpers ──────────────────────────────────────────────────────


def _ok(data: dict[str, object], status: int = 200) -> JsonResponse:
    """Return a success JSON envelope: ``{"ok": true, ...data}``."""
    return JsonResponse({"ok": True, **data}, status=status)


def _err(
    message: str, *, code: str, status: int = 400, details: dict[str, object] | None = None
) -> JsonResponse:
    """Return an error JSON envelope: ``{"ok": false, "error": {...}}``.

    Parameters
    ----------
    message : str
        Human-readable error description.
    code : str
        Machine-readable error code (e.g. ``"NOT_FOUND"``).
    status : int
        HTTP status code (default 400).
    details : dict, optional
        Extra structured data attached to the error object.
    """
    payload: dict[str, object] = {"ok": False, "error": {"code": code, "message": message}}
    if details:
        payload["error"]["details"] = details  # type: ignore[index]
    return JsonResponse(payload, status=status)


def _solver_busy_response(busy: SolverBusy) -> JsonResponse:
    kind = (busy.holder or {}).get("kind")
    return server_busy_response(
        "Another timetable action is using the solver. Retrying shortly.",
        retry_after={HOLDER_PLANNER: 30, HOLDER_EXAM_JOB: 15}.get(kind, 5),
        details={"holder": busy.holder},
    )


def _section_label_in_use(exc: SectionLabelInUse) -> JsonResponse:
    """409 ``SECTION_LABEL_IN_USE``: the label, its course and the first free label.

    The page says it in its own words from ``details`` (stage 3, B1).
    """

    return _err(
        str(exc),
        code=SectionLabelInUse.code,
        status=409,
        details={"course_code": exc.course_code, "label": exc.label, "next_free": exc.next_free},
    )


def _require_general_advisor(request: HttpRequest) -> JsonResponse | None:
    """Guard: returns a 403 error response if the user lacks the required role.

    Returns ``None`` if the user is a General Advisor or Super Admin,
    allowing the caller to proceed.
    """
    if enabled():
        # The gate checked the timetable this request names (core.services.access).
        if passed(request):
            return None
        return _err("Your roles do not include this.", code="ROLE_REQUIRED", status=403)
    role = get_user_role(request.user)
    if role not in {ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN}:
        return _err("General Advisor access required", code="ROLE_REQUIRED", status=403)
    return None


def _covered_scenarios(request: HttpRequest) -> list[int]:
    """The timetables the person may open whole."""
    mine = access_of(request.user)
    return [pk for pk, area in scenario_areas().items() if mine.covers(TIMETABLE_VIEW, area)]


def _with_access(request: HttpRequest, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each timetable with what the person may do in it. One of several departments says
    whose sections they may change (``edit_departments``). One they cover only partly
    keeps its name, and opens on its own page (``timetable_part_page``); one they do
    not cover at all is left out."""
    if not enabled():
        return rows
    mine = access_of(request.user)
    looked_at = guards.place_of(request)
    if looked_at is not None and len(rows) == 1:
        places = {rows[0]["id"]: looked_at}
    else:
        places = scenario_places([row["id"] for row in rows])
    shown = []
    for row in rows:
        place = places.get(row["id"], Place())
        area = place.pairs
        if mine.covers(TIMETABLE_VIEW, area):
            shown.append({**row, "can_edit": mine.covers(TIMETABLE_EDIT, area)})
        elif mine.covers_one(TIMETABLE_VIEW, place.parts.values()):
            own = [code for code, one in place.parts.items() if mine.covers(TIMETABLE_EDIT, one)]
            shown.append({**row, "can_edit": False, "edit_departments": own})
        elif mine.touches(TIMETABLE_VIEW, area):
            shown.append(
                {
                    **{key: row[key] for key in ("id", "academic_year", "term", "name", "status")},
                    "can_edit": False,
                    "part_url": reverse("timetable_part_page", args=[row["id"]]),
                }
            )
    return shown


def _programmes_to_make(request: HttpRequest) -> list[str]:
    """The programmes with a degree plan the person may make a timetable for."""
    from core.services.section_limits import known_programmes

    mine = access_of(request.user).programmes(TIMETABLE_EDIT) if enabled() else None
    return sorted(code for code in known_programmes() if mine is None or code.upper() in mine)


def _editor_choices(request: HttpRequest) -> dict[str, object]:
    """What the person may make a timetable for (static/js/timetable-access.js).
    Nothing for a superuser, and with the roles switched off: the page is as before."""
    if not enabled() or access_of(request.user).is_superuser:
        return {}
    mine = access_of(request.user)
    codes = _programmes_to_make(request)
    return {
        "timetable_access": {
            "roles_decide": True,
            "can_make_timetables": bool(codes),
            "can_map_electives": mine.has(ELECTIVES_EDIT),
            "programmes": codes,
            "sides": sorted({side for _, side in mine.area(TIMETABLE_EDIT)}, reverse=True),
        }
    }


def _safe_json(request: HttpRequest) -> tuple[dict[str, object], JsonResponse | None]:
    """Parse the request body as JSON, returning ``(payload, None)`` on success.

    On failure returns ``({}, error_response)``.  An empty body is treated as
    an empty dict (not an error), to support POST endpoints with optional bodies.
    """
    if not request.body:
        return {}, None
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}, _err("Invalid JSON payload", code="INVALID_JSON", status=400)
    if payload is None:
        return {}, None
    if not isinstance(payload, dict):
        return {}, _err("JSON body must be an object", code="INVALID_JSON_SHAPE", status=400)
    return payload, None


def _validate_term_inputs(year: str, term: str) -> JsonResponse | None:
    """Validate academic year (4 digits) and term (1, 2, or 3).

    Returns ``None`` on success or a 400 error response on failure.
    """
    if not re.fullmatch(r"\d{4}", year):
        return _err("academic_year must be 4 digits", code="VALIDATION_YEAR", status=400)
    if term not in {"1", "2", "3"}:
        return _err("term must be 1, 2, or 3", code="VALIDATION_TERM", status=400)
    return None


def _scenario_to_dict(s: TimetableScenario) -> dict[str, object]:
    """Serialise a ``TimetableScenario`` instance to a JSON-safe dict."""
    return {
        "id": s.id,
        "academic_year": s.academic_year,
        "term": s.term,
        "name": s.name,
        "status": s.status,
        "slot_config": s.slot_config,
        "lab_slot_config": s.lab_slot_config,
        # The columns the scenario really uses (its own, or the defaults): the
        # pages draw and edit these, never defaults of their own.
        "effective_slot_config": effective_lecture_slots(s),
        "effective_lab_slot_config": effective_lab_slots(s),
        "blocked_slots": s.blocked_slots,
        # What the scenario was generated for, so a new generation (and the
        # elective mapping) can start from the open scenario's scope.
        "gender": s.gender or "",
        "programs": list(s.programs or []),
        # Its teachers do not follow the Instructors page any more: one section's
        # teacher is changed in the timetable itself.
        "teachers_kept": s.teachers_kept_at is not None and is_one_teacher_active(),
        "created_by": s.created_by,
        "created_at": s.created_at.isoformat() if s.created_at else "",
        "updated_at": s.updated_at.isoformat() if s.updated_at else "",
        "notes": s.notes,
    }


def _board_to_dict(b: DeliveryBoard) -> dict[str, object]:
    """Serialise a ``DeliveryBoard`` instance to a JSON-safe dict."""
    return {
        "id": b.id,
        "scenario_id": b.scenario_id,
        "label": b.label,
        "nominal_term": b.nominal_term,
        "board_type": b.board_type,
        "program": b.program,
        "target_size": b.target_size,
        "display_order": b.display_order,
        "notes": b.notes,
    }


def _section_teachers(scenario_id: int) -> dict[int, dict] | None:
    """One teacher per section: each placed section's teacher, read once per
    request from the map the engine charges (``section_teacher_display``);
    None with the rule off, so no placement gets a ``teacher`` key."""
    if not is_one_teacher_active():
        return None
    from core.services.section_teacher_assignment import section_teacher_display

    return section_teacher_display(scenario_id)


def _one_teacher_request(view):
    """One teacher per section: every map read in the request (validation,
    backstop, display) shares one read of the stored rows. Off: the view as is."""

    @functools.wraps(view)
    def wrapped(request, *args, **kwargs):
        if not is_one_teacher_active():
            return view(request, *args, **kwargs)
        from core.services.section_teacher_assignment import request_scope

        with request_scope():
            return view(request, *args, **kwargs)

    return wrapped


def _teaching_rules_request(view):
    """Teaching-time rules: a request scope for every scenario the request touches
    (one read of the stored rows, the rules and the map per request, not per board)
    -- only while the rules are on; otherwise the view as is."""

    @functools.wraps(view)
    def wrapped(request, *args, **kwargs):
        from core.services.timetable_instructor_availability import teaching_rules_request

        with teaching_rules_request():
            return view(request, *args, **kwargs)

    return wrapped


def _programme_marks(scenario_id: int) -> dict | None:
    """The "mainly for programme" context for ``_placement_to_dict``, read once
    per request: None with the feature off (no placement gets the keys, as with
    ``teacher``), else the board's scenario and the sections another scenario
    also places — a mark, like a time, is set where the section is owned."""
    if not is_section_programme_preference_enabled():
        return None
    return {"scenario_id": scenario_id, "frozen": external_shared_section_ids(scenario_id)}


_MEETING_FIELDS = ("day", "start_time", "end_time", "building", "room", "instructor")


@dataclass
class PlacementPayloadContext:
    """What every placement payload of one request shares, read once.

    ``meetings`` maps a section to its meeting rows (one query for a list, not
    one per placement); ``shared`` is the set of sections another scenario
    also places (``external_shared_section_ids``); ``online`` answers whether a
    course is online for a board, as the publish check decides it.
    """

    meetings: dict[int, list[dict[str, object]]]
    shared: set[int]
    online: OnlineCourseLookup
    boards: dict[int, DeliveryBoard]
    #: Per-section seat caps and the courses' own numbers (see
    #: ``timetable_section_capacity``), read once for the scenario.
    capacities: dict[tuple[str, str], int] = field(default_factory=dict)
    course_max: dict[str, int] = field(default_factory=dict)
    #: The department that opened each section; empty unless its timetable has them.
    departments: dict[tuple[str, str], dict[str, str]] = field(default_factory=dict)
    #: The board's scenario: a section is capped here only if it owns it.
    scenario_id: int | None = None
    #: Read only when a class has its own time: the scenario's columns, and the
    #: placements the next optimiser run puts back in theirs.
    columns: Columns | None = None
    going_back: frozenset[int] = frozenset()

    @classmethod
    def build(
        cls, scenario_id: int, placements: list[SectionPlacement], *, shared: set[int] | None = None
    ) -> PlacementPayloadContext:
        section_ids = {p.term_section_id for p in placements}
        meetings: dict[int, list[dict[str, object]]] = {sid: [] for sid in section_ids}
        for row in (
            TermSectionMeeting.objects.filter(term_section_id__in=section_ids)
            .order_by("id")
            .values("term_section_id", *_MEETING_FIELDS)
        ):
            meetings[row.pop("term_section_id")].append(row)
        boards = {
            b.id: b for b in DeliveryBoard.objects.filter(id__in={p.board_id for p in placements})
        }
        columns: Columns | None = None
        going_back: frozenset[int] = frozenset()
        if any(p.own_start for p in placements):
            columns = Columns.of(TimetableScenario.objects.get(pk=scenario_id))
            going_back = going_back_ids(scenario_id)
        return cls(
            meetings=meetings,
            # The programme marks already read this set (their "frozen").
            shared=shared if shared is not None else external_shared_section_ids(scenario_id),
            online=OnlineCourseLookup(),
            boards=boards,
            capacities=capacity_overrides(scenario_id),
            course_max=course_max_students(scenario_id),
            departments=department_of_each_section(scenario_id),
            scenario_id=scenario_id,
            columns=columns,
            going_back=going_back,
        )


def _capacity_fields(ts: TermSection, ctx: PlacementPayloadContext) -> dict[str, object]:
    """The section's seat cap as seating reads it: ``max_students`` (effective),
    ``max_students_source`` (``section`` or ``course``) and the course's own
    ``course_max_students``; ``max_students_editable``: the capacity
    endpoint's own acceptance rule (the board's scenario owns the section and
    no other scenario also places it); and ``max_students_lock``, why it is
    not: ``registrar`` (no scenario owns the section) or ``shared`` (another
    scenario places it too, whichever of the two owns it), else None."""
    course_key, label = section_capacity_key(ts)
    course = ctx.course_max.get(course_key, DEFAULT_COURSE_MAX)
    own = ctx.capacities.get((course_key, label))
    editable = (
        ts.scenario_id is not None and ts.scenario_id == ctx.scenario_id and ts.id not in ctx.shared
    )
    lock = None
    if not editable:
        lock = "registrar" if ts.scenario_id is None else "shared"
    return {
        "max_students": course if own is None else own,
        "max_students_source": "course" if own is None else "section",
        "course_max_students": course,
        "max_students_editable": editable,
        "max_students_lock": lock,
    }


def _room_state(room: str | None) -> str:
    """``assigned``, ``unset`` (blank) or ``unassigned`` (the placer's marker).

    Exact equality with ``UNASSIGNED``, as the publish check filters it.
    """
    if room == "UNASSIGNED":
        return "unassigned"
    return "assigned" if (room or "").strip() else "unset"


def _placement_payloads(
    primary: SectionPlacement, rows, teachers: dict | None, marks: dict | None
) -> dict[str, object]:
    """``placement`` and the board's ``placements``, from one shared context."""
    rows = list(rows)
    ctx = PlacementPayloadContext.build(
        primary.board.scenario_id, [primary, *rows], shared=marks["frozen"] if marks else None
    )
    return {
        "placement": _placement_to_dict(primary, teachers, marks, ctx),
        "placements": [_placement_to_dict(row, teachers, marks, ctx) for row in rows],
    }


def _placement_to_dict(
    p: SectionPlacement,
    teachers: dict | None = None,
    marks: dict | None = None,
    ctx: PlacementPayloadContext | None = None,
) -> dict[str, object]:
    """Serialise a ``SectionPlacement`` with its meetings to a JSON-safe dict.

    Includes the related ``TermSection`` fields (course code, capacity, etc.)
    and all ``TermSectionMeeting`` records for that section. ``teachers``
    (``_section_teachers``, one teacher per section only) adds the section's
    ``teacher``: ``{"id", "name", "status", "source", "reason"}``, or None for
    a section the map leaves out. ``marks`` (``_programme_marks``) adds the
    section's ``preferred_programme`` and whether this board may change it
    (``preferred_programme_editable``: the board's scenario owns the section
    and no other scenario places it).

    Every payload also says, whatever the flags, what the publish check would
    say about its room: ``is_online`` (online for its board), ``needs_room``
    (not online, and no meeting policy or one that uses a shared room),
    ``room_state`` and ``shared_with_other_scenario``. A list passes one
    ``ctx`` (``PlacementPayloadContext.build``); a single payload builds its own.

    A class with its own time (``timetable_own_times``) also has ``regular_slot``,
    the start and end it has in its column (the grid draws it there) and whether the
    next optimiser run puts it back (``goes_back``). ``own_start`` and
    ``regular_start`` are the stored texts, for the undo of a removal.

    In a timetable whose sections have a department, ``department`` is the one that
    opened the section (``code`` and ``short``), or None for a section of nobody.
    """
    ts = p.term_section
    if ctx is None:
        ctx = PlacementPayloadContext.build(p.board.scenario_id, [p])
    meetings = ctx.meetings.get(ts.id)
    if meetings is None:
        meetings = list(
            TermSectionMeeting.objects.filter(term_section=ts)
            .order_by("id")
            .values(*_MEETING_FIELDS)
        )
    policy = section_policy(ts)
    board = ctx.boards.get(p.board_id) or p.board
    is_online = ctx.online.is_online_course_for_board(board, ts.course_code)
    out: dict[str, object] = {
        "id": p.id,
        "board_id": p.board_id,
        "term_section_id": ts.id,
        "course_code": ts.course_code,
        "course_name": ts.course_name,
        "course_key": ts.course_key,
        "section": ts.section,
        "available_capacity": ts.available_capacity,
        "registered_count": ts.registered_count,
        "day": p.day,
        "start_time": p.start_time,
        "end_time": p.end_time,
        "room": p.room,
        "is_locked": p.is_locked,
        **({"room_required": False, "no_room_required": True} if policy else {}),
        "meetings": meetings,
        "section_policy": policy_payload(policy, meetings) if policy else None,
        "is_online": is_online,
        "needs_room": not is_online and (policy is None or bool(policy.uses_shared_room)),
        "room_state": _room_state(p.room),
        "shared_with_other_scenario": ts.id in ctx.shared,
        **_capacity_fields(ts, ctx),
    }
    if ctx.departments:
        out["department"] = ctx.departments.get(section_capacity_key(ts))
    if p.own_start:
        out["own_start"], out["regular_start"] = p.own_start, p.regular_start
        regular = ctx.columns.regular_times(p) if ctx.columns else None
        if regular:
            out["regular_slot"] = {
                "start": regular[0],
                "end": regular[1],
                "goes_back": p.id in ctx.going_back,
            }
    if teachers is not None:
        out["teacher"] = teachers.get(ts.id)
    if marks is not None:
        out["preferred_programme"] = ts.preferred_programme
        out["preferred_programme_editable"] = (
            ts.scenario_id == marks["scenario_id"] and ts.id not in marks["frozen"]
        )
    return out


# ── Page View ────────────────────────────────────────────────────


def _workspace_page_scope(request: HttpRequest) -> dict[str, str]:
    """Use an explicitly requested scenario's scope before filter lists load."""
    defaults = load_defaults()
    scope = {
        "default_year": str(defaults.get("academic_year", "") or ""),
        "default_term": str(defaults.get("term", "") or ""),
        "initial_scenario": "",
        "initial_board": request.GET.get("board") or "",
    }
    try:
        scenario_id = int(request.GET.get("scenario") or "0")
    except (ValueError, TypeError):
        return scope
    if not 0 < scenario_id <= 2**63 - 1:
        return scope
    scenario = (
        TimetableScenario.objects.filter(pk=scenario_id).values("academic_year", "term").first()
    )
    if scenario and enabled():
        mine, place = access_of(request.user), timetable_area(scenario_id)
        if not mine.covers(TIMETABLE_VIEW, place.pairs) and not mine.covers_one(
            TIMETABLE_VIEW, place.parts.values()
        ):
            return scope
    if scenario:
        scope.update(
            default_year=str(scenario["academic_year"] or ""),
            default_term=str(scenario["term"] or ""),
            initial_scenario=str(scenario_id),
        )
    return scope


def _timetables(request: HttpRequest) -> dict[str, Any]:
    """The saved timetables this person may open, as the address narrows them."""
    return timetable_list.page(_with_access(request, timetable_list.every_timetable()), request.GET)


@login_required(login_url="login")
@require_GET
def timetable_workspace_page(request: HttpRequest) -> HttpResponse:
    """Render the Timetable Workspace: the list of timetables, or the one the
    address names.

    Uses an explicit scenario's academic year and term, otherwise saved system
    defaults, so the frontend initializes its filters in the requested scope.
    ``programme_choices`` lists the programme codes that have a degree plan.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    import json as _json

    from django.middleware.csrf import get_token as _csrf

    from core.services.pr8_async_job_ui import (
        POLL_INTERVAL_MS,
        endpoint_map,
        is_async_job_ui_effective,
    )

    pr8_on = is_async_job_ui_effective()
    pr8_config = {
        "submitUrl": endpoint_map()["submit"],
        "pollUrl": endpoint_map()["poll"],
        "resultUrl": endpoint_map()["result"],
        "cancelUrl": endpoint_map()["cancel"],
        "pollIntervalMs": POLL_INTERVAL_MS,
        "csrfToken": _csrf(request) if pr8_on else "",
        "scenarioId": None,
        "mode": "full_rebuild",
        # The workspace's card is a monitor: Optimise ▾ Full rebuild is the
        # rebuild here, so the card's legacy one is not offered.
        "offerRebuild": False,
    }
    scope = _workspace_page_scope(request)
    # Without an open timetable the page is the list of them.
    timetables = None if scope["initial_scenario"] else _timetables(request)
    if timetables and timetables["term"]:
        # New and the electives begin with the term that is looked at.
        scope["default_year"] = str(timetables["term"]["year"])
        scope["default_term"] = str(timetables["term"]["term"])
    context = {
        **get_sidebar_context(request),
        **scope,
        "timetables": timetables,
        # The programmes with a degree plan (ProgrammeRequirement), one
        # DISTINCT query: the Generate dialog's chips, not student data.
        "programme_choices": _programmes_to_make(request),
        **_editor_choices(request),
        "classic_engine_only": is_same_time_teachers_active(),
        # The columns a draft is generated with when the dialog sets none:
        # the Generate dialog's time slots start from these.
        "generate_default_slots": _generate_default_slots_payload(),
        "TIMETABLE_PR8_ASYNC_JOB_UI_ENABLED": pr8_on,
        "pr8_job": None,
        "pr8_config_json": _json.dumps(pr8_config),
    }
    return render(request, "core/timetable_workspace.html", context)


@login_required(login_url="login")
def timetable_workspace_split_page(request: HttpRequest) -> HttpResponse:
    """Render the split-pane timetable workspace shell.

    Hosts four side-by-side compact boards (lecture + lab grids each),
    each rendering real placements directly from the existing ``/ops/tw/``
    API. Coordinates scenario selection, cross-pane drag-drop, undo/redo,
    optimisation, publish, and export at the shell level.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    context = {
        **get_sidebar_context(request),
        **_workspace_page_scope(request),
        **_editor_choices(request),
        "classic_engine_only": is_same_time_teachers_active(),
    }
    return render(request, "core/timetable_workspace_split.html", context)


@login_required(login_url="login")
@require_GET
def timetable_workspace_graph_page(request: HttpRequest) -> HttpResponse:
    """Render the Neo4j timetable graph twin control page."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    context = {
        **get_sidebar_context(request),
        **_workspace_page_scope(request),
    }
    return render(request, "core/timetable_workspace_graph.html", context)


# ── Generate Workspace Endpoint ──────────────────────────────────


def _generate_default_slots_payload() -> dict[str, list[dict]]:
    lectures, labs = default_generate_slots()
    return {"slot_config": lectures, "lab_slot_config": labs}


def _generate_slot_lists(payload: dict) -> tuple[dict[str, list[dict]], list, list[dict]]:
    """The grid columns a new draft is generated with, from the request.

    ``slot_config`` (lecture columns) and ``lab_slot_config`` (lab columns) are
    optional, each an array of ``{label, start, end}`` validated as a slot
    save validates them (``clean_slot_rows``). A list left out, null or empty
    is the defaults (``default_generate_slots``). A column keeps the flags of
    the default column with the same start and end unless the row sets them,
    so the online evening windows stay online-only when they are sent as
    plain rows.

    Returns the lists, their errors, and the flags a custom list would take
    off a default column (``dropped_flagged_columns``): an online window moved
    or left out. A slot save asks to confirm that; a new draft refuses it,
    since the dialog cannot mark a column online-only and a window without
    its flag is a place an engine may book a room in the evening. All of it is
    checked before the scaffold exists: refused columns must not leave an
    empty scenario behind.
    """
    defaults = dict(zip(("slot_config", "lab_slot_config"), default_generate_slots(), strict=True))
    lists: dict[str, list[dict]] = {}
    errors: list = []
    dropped: list[dict] = []
    for name, default_rows in defaults.items():
        rows = payload.get(name)
        if rows is None:
            continue
        cleaned, list_errors = clean_slot_rows(rows, name)
        errors += list_errors
        if cleaned:
            lists[name] = carry_slot_flags(cleaned, default_rows)
            dropped += dropped_flagged_columns(default_rows, lists[name], name)
    return lists, errors, dropped


def _budget_meeting_patterns(result: dict) -> dict[str, str]:
    """Each course of a new scaffold with the weekly meetings its budget row holds.

    Read from Generate's answer (its ``section_budget``), every course, the
    credit default ("") included, for the scheduler's build job: it plans each
    course in that shape instead of deciding it again from the programmes
    when the job runs. A scaffold without budget rows gives ``{}``.
    """
    return {
        str(row["course_key"]): str(row.get("meeting_pattern") or "")
        for row in result.get("section_budget") or []
        if row.get("course_key")
    }


@login_required(login_url="login")
@require_POST
def tw_generate_workspace_view(request: HttpRequest) -> JsonResponse:
    """Generate a full workspace: scenario + boards + student classification + budget.

    Creates a TimetableScenario with one board per term level, classifies students
    by primary term, and computes the section budget.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        seed = parse_run_seed(payload.get("seed"))
    except ValueError as exc:
        return _err(str(exc), code="VALIDATION_SEED", status=400)

    year = payload.get("year")
    semester = payload.get("semester")
    program_raw = str(payload.get("program", "")).strip().upper()
    # Accept comma-separated programmes: "AI,DS" -> ["AI", "DS"].
    # When a single programme is given, pass it as a string to the generator;
    # when multiple are given, pass the list so boards are created per programme.
    programs = [p.strip() for p in program_raw.split(",") if p.strip()] if program_raw else []
    program = programs[0] if len(programs) == 1 else None

    if not year or not semester or not programs:
        return _err(
            "year, semester, and program are required",
            code="VALIDATION_GENERATE",
            status=400,
        )

    try:
        year_int = int(year)
        semester_int = int(semester)
    except (TypeError, ValueError):
        return _err("year and semester must be integers", code="VALIDATION_GENERATE", status=400)

    # One side at a time: men and women have their own electives, sections and rooms.
    section = new_side(payload)
    if not section:
        return _err("Choose Male (M) or Female (F).", code="VALIDATION_GENERATE", status=400)
    custom_slots, slot_errors, dropped_flags = _generate_slot_lists(payload)
    if slot_errors:
        return _err(
            "Some time slots are not valid",
            code="VALIDATION_SLOTS",
            status=400,
            details={"errors": [error.as_dict() for error in slot_errors]},
        )
    if dropped_flags:
        return _err(
            "Flagged default columns (online windows, policy columns) must stay as they are",
            code="SLOT_FLAGS_DROPPED",
            status=400,
            details={"dropped_flags": dropped_flags},
        )
    strategy = str(payload.get("strategy", "compact")).strip().lower()
    scenario_name = str(payload.get("scenario_name", "")).strip()
    max_local_4cr = int(payload.get("max_local_4cr", 25))
    max_local_other = int(payload.get("max_local_other", 40))
    max_external = int(payload.get("max_external", 50))
    course_overrides = what_if_limits(payload.get("course_overrides"))
    # Which placement engine fills the scaffold. Both build the SAME scenario
    # scaffold first — same students, same boards, same section budgets — so the
    # two differ in exactly one respect: where the classes go.
    engine = str(payload.get("engine") or "classic").strip().lower()
    if engine not in {"classic", "scheduler"}:
        return _err("Unknown timetable engine", code="VALIDATION_GENERATE", status=400)
    if engine == "scheduler" and custom_slots:
        # The new engine builds on its own fixed grid (scheduler.intake
        # default_grid) and writes the windows it used back into the draft's
        # columns, so custom ones would be ignored, then widened.
        return _err(
            "The new scheduler engine builds on its own fixed grid: custom time "
            "slots need the current generator.",
            code="SLOTS_NEED_CLASSIC",
            status=400,
        )
    avoid_late_classes = payload.get("avoid_late_classes", False)
    if not isinstance(avoid_late_classes, bool):
        return _err("avoid_late_classes must be true or false", code="VALIDATION_GENERATE")
    if engine == "scheduler" and avoid_late_classes:
        return _err(
            "The new scheduler engine cannot avoid late classes: use the current generator.",
            code="LATE_CLASSES_NEED_CLASSIC",
        )
    if engine == "scheduler" and is_same_time_teachers_active():
        return _err(SCHEDULER_NOT_WITH_SAME_TIME, code="SAME_TIME_NEEDS_CLASSIC", status=400)
    scheduler_params: dict | None = None
    if engine == "scheduler":
        # Validate before creating the scaffold: invalid tuning must not leave
        # an empty scenario behind. Existing `seconds` means per attempt;
        # `total_seconds` includes the shared seating-confirmation allowance.
        try:
            runs = int(str(payload.get("runs", 3)))
            confirmation_seconds = float(str(payload.get("confirmation_seconds", 20)))
            if "total_seconds" in payload:
                total_seconds = float(str(payload["total_seconds"]))
                seconds = (total_seconds - confirmation_seconds) / max(1, runs)
            else:
                seconds = float(str(payload.get("seconds", 120)))
            clash_tolerance = float(str(payload.get("clash_tolerance", 0.20)))
            if not (
                1 <= runs <= 8
                and math.isfinite(seconds)
                and seconds > 0
                and math.isfinite(confirmation_seconds)
                and confirmation_seconds > 0
                and math.isfinite(clash_tolerance)
                and 0 <= clash_tolerance <= 1
            ):
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            return _err(
                "Scheduler requires 1-8 runs, positive finite search/confirmation "
                "budgets, and clash_tolerance between 0 and 1.",
                code="VALIDATION_GENERATE",
                status=400,
            )
        scheduler_params = {
            "academic_year": str(year_int),
            "term": semester_int,
            "programs": programs,
            "gender": section,
            "seconds": seconds,
            "runs": runs,
            "confirmation_seconds": confirmation_seconds,
            "clash_tolerance": clash_tolerance,
            "default_capacity": max_local_4cr,
        }

    # WS-E follow-up — defer the heavy section placement off the request thread.
    # When ``defer_build`` is set and the async planner is available, build only
    # the scenario scaffold synchronously (fast) and run the placement + optimise
    # + compaction as an async planner job, so a multi-program build can't overrun
    # the request timeout (the failure mode that SIGKILLed sync generate). Falls
    # back to the synchronous build when async is unavailable.
    from core.models import PlannerJob
    from core.services.planner_job_runner import is_async_planner_enabled, synchronous_planner

    use_async_build = bool(payload.get("defer_build")) and is_async_planner_enabled()

    seed = resolve_run_seed(seed)

    def prepare_build() -> tuple[dict, dict]:
        with transaction.atomic() if enabled() else nullcontext():
            result = generate_workspace_scenario(
                year=year_int,
                semester=semester_int,
                program=programs if len(programs) > 1 else programs[0],
                section=section,
                scenario_name=scenario_name,
                strategy=strategy,
                max_local_4cr=max_local_4cr,
                max_local_other=max_local_other,
                max_external=max_external,
                course_overrides=course_overrides,
                created_by=request.user.username,
                run_autoplace=False,
                avoid_late_classes=avoid_late_classes,
                **custom_slots,
            )
            made = result["scenario"]["id"]
            guards.check_made(request, TIMETABLE_EDIT, lambda: timetable_area(made))
        result["seed"] = seed
        if scheduler_params is not None:
            # Keep the budget's weekly meetings even if programme defaults change before dispatch.
            return result, {
                **scheduler_params,
                "seed": seed,
                "meeting_patterns": _budget_meeting_patterns(result),
            }
        return result, {"cpsat_time_limit": 60, "seed": seed}

    job_mode = (
        PlannerJob.MODE_SCHEDULER_BUILD
        if engine == "scheduler"
        else PlannerJob.MODE_OPTIMISE_V2_FULL
    )
    if use_async_build:
        from core.services.planner_job_runner import dispatch_planner_job, submit_planner_job

        try:
            result, build_params = prepare_build()
        except Exception as exc:
            logger.exception("Generate workspace failed")
            return _err(str(exc), code="GENERATE_FAILED", details={"seed": seed}, status=500)
        try:
            build_job_id = submit_planner_job(
                scenario_id=result["scenario"]["id"],
                mode=job_mode,
                user=request.user,
                params=build_params,
            )
            dispatch_planner_job(build_job_id)
            result["build_job_id"] = str(build_job_id)
            result["engine"] = engine
        except Exception:
            logger.exception(
                "Deferred build dispatch failed for scenario %s", result["scenario"]["id"]
            )
            result["build_job_id"] = None  # frontend falls back to a manual rebuild
    else:
        # The same engine/policy runs when background execution is disabled.
        # Choosing scheduler must never silently build a classic timetable.
        try:
            with synchronous_planner() as run:
                result, build_params = prepare_build()
                build_summary = run(
                    scenario_id=result["scenario"]["id"],
                    mode=job_mode,
                    user=request.user,
                    params=build_params,
                )
            if "error" in build_summary:
                return _err(
                    str(build_summary["error"]),
                    code="GENERATE_FAILED",
                    details={"seed": seed},
                    status=500,
                )
            result["engine"] = engine
            result["build_summary"] = build_summary
            built = TimetableScenario.objects.filter(id=result["scenario"]["id"]).first()
            result["section_budget"] = compute_scenario_budget(
                result["scenario"]["id"], department_for=built
            )
        except SolverBusy as busy:
            return _solver_busy_response(busy)
        except Exception as exc:
            logger.exception("Synchronous workspace generation failed")
            return _err(str(exc), code="GENERATE_FAILED", details={"seed": seed}, status=500)

    log_audit_event(
        request,
        action="tw.generate_workspace",
        status="success",
        details={
            "scenario_id": result["scenario"]["id"],
            "program": program,
            "boards": len(result["boards"]),
            "students": result["student_summary"]["classified"],
            "custom_slot_lists": sorted(custom_slots),
            "avoid_late_classes": avoid_late_classes,
        },
    )
    return _ok(result, status=201)


def _names_to_come(scenario_id: int, course_key: str) -> set[str]:
    """The names the sections get that a course still has to place."""
    row = next(
        (r for r in compute_scenario_budget(scenario_id) if r["course_key"] == course_key), None
    )
    return set(row["next_section_labels"][: row["remaining_sections"]]) if row else set()


def _open_sections(
    scenario: TimetableScenario, course_key: str, count: int, department: str, before: set[str]
) -> None:
    """Give this department the names of the ``count`` sections it has just added.

    ``before``: the names that were still to be placed already. The plan first gives out
    the name of a section somebody took off the timetable. Where that section is another
    department's, it comes back as theirs, and the plan grows by one more, so that the new
    section has a name nobody holds.
    """
    homes = section_homes(scenario.pk)
    new: list[str] = []
    for _try in range(len(homes) + 1):
        names = sorted(_names_to_come(scenario.pk, course_key) - before, key=natural_key)
        new = [n for n in names if homes.get((course_key, n), department) == department]
        if len(new) >= count:
            break
        ScenarioSectionBudget.objects.filter(scenario=scenario, course_key=course_key).update(
            planned_sections=F("planned_sections") + count - len(new)
        )
    open_for_department(scenario, course_key, new, department)


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
@guard_manual_scenario_write
def tw_scenario_budget_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return the section budget consumption table for a scenario.

    Shows planned vs used vs remaining sections and total demand per course.

    POST adds sections to a course (Add course). A NEW course may name its
    weekly ``meeting_pattern`` (``""`` or ``"standard"`` the credit default,
    ``"2x100"`` two 100-minute meetings; checked against the posted credit
    hours) and is stored with it. Left out (or null), it takes what the
    scenario's programmes agreed on for the course, fitted to the posted credit
    hours (``programme_meeting_patterns.budget_value``; never refused, since
    nothing was sent), and the audit names that source. The answer says what
    was applied: ``meeting_pattern_applied`` = ``{value, source ("request",
    "programmes" or "standard"), status (the programmes' decision)}``, null
    for a course already in the budget. That course keeps its own: the same
    value (or none) is accepted as before, a different one is refused with
    ``VALIDATION_BUDGET`` - never dropped in silence - because a pattern is
    changed with the course's weekly-meetings control
    (``tw_scenario_budget_meeting_pattern_view``).

    Every answer's rows carry the programmes' decision for each course
    (``compute_scenario_budget`` with ``department_for``).

    In a timetable whose sections have a department (``section_home_plan``) every
    answer also has its ``departments``, each row the department of every section still to
    be placed (``next_section_departments``, beside ``next_section_labels``), and a POST
    names the one that opens the new sections (``department``, its code): without one of
    them it is refused with ``VALIDATION_DEPARTMENT``. The new sections get that
    department and its limit.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    answer: dict[str, object] = {}
    departments = departments_of(scenario)
    if departments:
        answer["departments"] = departments
    opened_for, named_before = "", set()
    if request.method == "POST":
        if scenario.status == "published":
            return _err("Cannot modify published scenario.", code="SCENARIO_PUBLISHED")
        payload, err = _safe_json(request)
        if err:
            return err
        key = str(payload.get("course_key") or payload.get("course_code") or "").strip().upper()
        existing = ScenarioSectionBudget.objects.filter(scenario=scenario, course_key=key).first()
        # JSON null reads as left out, as for the other optional fields.
        posted_pattern = payload.get("meeting_pattern")
        try:
            count = int(str(payload.get("sections", 1)))
            if not 1 <= count <= 100:
                raise ValueError("Sections must be between 1 and 100.")
            if not key or len(key) > 100:
                raise ValueError("A course code is required (maximum 100 characters).")
            if not existing:
                code = str(payload.get("course_code") or key).strip().upper()
                hours = int(str(payload.get("credit_hours", 3)))
                capacity = int(str(payload.get("max_per_section", 40)))
                term_raw = payload.get("programme_term")
                programme_term = int(str(term_raw)) if term_raw not in (None, "") else None
                if not code or len(code) > 100 or not 1 <= hours <= 12 or not 1 <= capacity <= 1000:
                    raise ValueError("Enter a course code, 1–12 credit hours and capacity 1–1000.")
                if programme_term is not None and not 1 <= programme_term <= 20:
                    raise ValueError("Programme term must be between 1 and 20.")
                meeting_pattern = (
                    validate_budget_meeting_pattern(
                        posted_pattern, credit_hours=hours, course_code=code, course_key=key
                    )
                    if posted_pattern is not None
                    else ""
                )
            elif (
                posted_pattern is not None
                and normalise_meeting_pattern(posted_pattern) != existing.meeting_pattern
            ):
                raise ValueError(
                    "Change the weekly meetings with the course's weekly-meetings control."
                )
        except (TypeError, ValueError) as exc:
            return _err(str(exc), code="VALIDATION_BUDGET")
        if departments:
            opened_for = department_of(payload)
            if opened_for not in {row["code"] for row in departments}:
                return _err(
                    "Choose the department that opens the section.", code="VALIDATION_DEPARTMENT"
                )
            named_before = _names_to_come(scenario_id, key)
        applied: dict[str, str] | None = None
        if existing:
            used = next(
                (
                    row["used_sections"]
                    for row in compute_scenario_budget(scenario_id)
                    if row["course_key"] == key
                ),
                0,
            )
            existing.planned_sections = max(existing.planned_sections, used) + count
            existing.save(update_fields=["planned_sections"])
            meeting_pattern = existing.meeting_pattern
        else:
            # What the scenario's programmes decided, for the key the course is
            # stored under: its exact CODE::NAME, or a typed code read as its
            # one course (two courses behind one code are never guessed between).
            decision = resolve_for_keys([key], scenario_programmes(scenario))[key]
            if posted_pattern is None:
                # Left on "Programme default": nothing was sent, so nothing is
                # refused; a value that does not fit is the credit default.
                meeting_pattern = budget_value(
                    decision, course_key=key, course_code=code, credit_hours=hours
                )
                source = "programmes" if meeting_pattern else "standard"
            else:
                source = "request"
            applied = {"value": meeting_pattern, "source": source, "status": decision.status}
            ScenarioSectionBudget.objects.create(
                scenario=scenario,
                course_key=key,
                course_code=code,
                course_name=str(payload.get("course_name") or code).strip(),
                credit_hours=hours,
                max_per_section=capacity,
                programme_term=programme_term,
                planned_sections=count,
                meeting_pattern=meeting_pattern,
            )
        details: dict[str, object] = {
            "scenario_id": scenario_id,
            "course_key": key,
            "sections": count,
            "meeting_pattern": meeting_pattern,
        }
        # Only a value the programmes chose is named: any other add is audited
        # exactly as before.
        if applied is not None and applied["source"] == "programmes":
            details["meeting_pattern_source"] = "programmes"
        if opened_for:
            _open_sections(scenario, key, count, opened_for, named_before)
            details["department"] = opened_for
        log_audit_event(
            request,
            action="tw.scenario.budget.add",
            status="success",
            details=details,
        )
        answer["meeting_pattern_applied"] = applied
    budget = compute_scenario_budget(scenario_id, department_for=scenario)
    if departments:
        opened_by = department_of_each_section(scenario_id)
        for row in budget:
            row["next_section_departments"] = [
                opened_by.get((row["course_key"], label)) for label in row["next_section_labels"]
            ]
    return _ok({"budget": budget, **answer})


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_scenario_budget_meeting_pattern_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Set the weekly shape one course of the scenario is taught in.

    ``{"course_key", "meeting_pattern"}``: ``""`` is the credit default and
    ``"2x100"`` two 100-minute meetings a week in a lecture room, for a 3-credit
    course only (``timetable_meeting_shape``). It writes the scenario's budget
    row, which every engine of the scenario reads, and moves no placement: a
    placed section that is now another shape keeps its times (owner rule: shown,
    never moved) and is listed in ``mismatched_sections`` - with whether a lock
    or another scenario keeps its times - and, while the course is set to a
    shape, warned about by Check until it is re-placed. A section of a course
    online for its board whose meetings all sit in online-only windows is not
    listed: it is placed by its number of meetings, as long as the windows are,
    whatever its shape (``course_meeting_shape_mismatches``). Not undoable, like
    Add course: set the old value to go back. The answer's rows carry the
    programmes' decision for each course, as the budget's do.

    ``{"course_key", "use_programme_default": true, "expected_meeting_pattern"}``
    instead saves what the scenario's programmes decide for the course NOW,
    read on this request ("Use programme default(s)"), never a value the page
    read earlier: 409 ``PROGRAMME_DEFAULT_UNAVAILABLE`` when they decide none
    (they differ, none set it, or two courses are behind the code:
    ``details.reason``), 409 ``PROGRAMME_DEFAULT_CHANGED`` when it is not the
    ``expected_meeting_pattern`` the page showed (optional); the value is then
    checked as an explicit one. Its audit and answer add
    ``meeting_pattern_source: "programmes"``; an explicit post's are as before.

    400 ``SCENARIO_PUBLISHED`` for a published scenario; 404 ``NOT_FOUND`` for a
    course the scenario's budget does not have; 400
    ``VALIDATION_MEETING_PATTERN`` for a value that is not a shape, or a shape
    the course's credit hours do not fit, with the reason, and for a body that
    sends both modes (or neither).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    if scenario.status == "published":
        return _err("Cannot modify published scenario.", code="SCENARIO_PUBLISHED")
    payload, err = _safe_json(request)
    if err:
        return err

    key = str(payload.get("course_key") or "").strip().upper()
    budget = (
        ScenarioSectionBudget.objects.filter(scenario=scenario, course_key=key).first()
        if key
        else None
    )
    if budget is None and key:
        # The row compute_scenario_budget names by its code: one stored without
        # a course_key (bulk-created rows skip the model's save()).
        from django.db.models import Q

        budget = (
            ScenarioSectionBudget.objects.filter(scenario=scenario, course_code=key)
            .filter(Q(course_key__isnull=True) | Q(course_key=""))
            .order_by("pk")
            .first()
        )
    if budget is None:
        return _err(
            f"{key or 'This course'} is not in this scenario's section budget.",
            code="NOT_FOUND",
            status=404,
        )
    use_default = payload.get("use_programme_default", False)
    if not isinstance(use_default, bool):
        return _err(
            "use_programme_default must be true or false.", code="VALIDATION_MEETING_PATTERN"
        )
    if use_default and "meeting_pattern" in payload:
        return _err(
            "Send meeting_pattern or use_programme_default, not both.",
            code="VALIDATION_MEETING_PATTERN",
        )
    if not use_default and "expected_meeting_pattern" in payload:
        return _err(
            "expected_meeting_pattern goes with use_programme_default.",
            code="VALIDATION_MEETING_PATTERN",
        )
    if not use_default and "meeting_pattern" not in payload:
        return _err(
            'meeting_pattern is required ("" for the credit default).',
            code="VALIDATION_MEETING_PATTERN",
        )
    if use_default:
        wanted, refused = _programme_default_pattern(
            scenario, budget, payload.get("expected_meeting_pattern")
        )
        if refused is not None:
            return refused
    else:
        wanted = payload.get("meeting_pattern")
    try:
        value = validate_budget_meeting_pattern(
            wanted,
            credit_hours=budget.credit_hours,
            course_code=budget.course_code,
            course_key=key,
        )
    except ValueError as exc:
        return _err(str(exc), code="VALIDATION_MEETING_PATTERN")

    previous = budget.meeting_pattern
    if value != previous:
        budget.meeting_pattern = value
        budget.save(update_fields=["meeting_pattern"])
    rows = compute_scenario_budget(scenario_id, department_for=scenario)
    mismatched = course_meeting_shape_mismatches(scenario_id, key, rows)
    details: dict[str, object] = {
        "scenario_id": scenario_id,
        "course_key": key,
        "old": previous,
        "new": value,
        "mismatched": len(mismatched),
    }
    answer: dict[str, object] = {
        "course_key": key,
        "meeting_pattern": value,
        "previous": previous,
        "changed": value != previous,
        "budget": rows,
        "mismatched_sections": mismatched,
    }
    # Only the programmes' value is named: an explicit choice is audited and
    # answered exactly as before.
    if use_default:
        details["meeting_pattern_source"] = "programmes"
        answer["meeting_pattern_source"] = "programmes"
    log_audit_event(
        request,
        action="tw.scenario.budget.meeting_pattern",
        status="success",
        details=details,
    )
    return _ok(answer)


#: Why a course has no programme default to use, by the programmes' decision
#: (409 ``PROGRAMME_DEFAULT_UNAVAILABLE``; ``details.reason`` is the status).
_NO_PROGRAMME_DEFAULT = {
    "mixed": "{code}'s programmes differ on its weekly meetings, so there is no programme default to use.",
    "none": "No programme of this scenario has set {code}'s weekly meetings.",
    "ambiguous": (
        "{code} names two courses in this scenario's programmes, so its programme default "
        "cannot be told; open the course by its name."
    ),
}


def _programme_default_pattern(
    scenario: TimetableScenario, budget: ScenarioSectionBudget, expected: object
) -> tuple[str, JsonResponse | None]:
    """The value "Use programme default" saves for a budget row: what the
    scenario's programmes decide for it NOW, read on this request.

    ``("", refusal)`` when there is none to use - 409
    ``PROGRAMME_DEFAULT_UNAVAILABLE`` (``details.reason``: ``mixed``, ``none``
    or ``ambiguous``) - or when the page showed another one (``expected``, the
    value it would have saved): 409 ``PROGRAMME_DEFAULT_CHANGED``; both carry
    the decision as the budget rows do (``programme_meeting_pattern``). A
    value that is not a pattern at all is 400 ``VALIDATION_MEETING_PATTERN``.
    The value found is then checked as an explicit choice is.
    """
    from core.services.programme_meeting_patterns import decision_block
    from core.services.timetable_meeting_shape import AGREE, PROGRAMME_NOT_SET, budget_form

    row_key = budget.course_key or budget.course_code
    decision = resolve_for_keys([row_key], scenario_programmes(scenario))[row_key]
    block = decision_block(decision, budget.credit_hours)
    code = budget.course_code or row_key
    if decision.status != AGREE or decision.meeting_pattern == PROGRAMME_NOT_SET:
        template = _NO_PROGRAMME_DEFAULT.get(decision.status, _NO_PROGRAMME_DEFAULT["none"])
        return "", _err(
            template.format(code=code),
            code="PROGRAMME_DEFAULT_UNAVAILABLE",
            status=409,
            details={"reason": decision.status, "programme_meeting_pattern": block},
        )
    value = budget_form(decision.meeting_pattern)
    if expected is not None:
        try:
            shown = normalise_meeting_pattern(expected)
        except ValueError as exc:
            return "", _err(str(exc), code="VALIDATION_MEETING_PATTERN")
        if shown != value:
            return "", _err(
                f"{code}'s programme default has changed since the page was drawn; "
                "it was not saved. Read the list again.",
                code="PROGRAMME_DEFAULT_CHANGED",
                status=409,
                details={
                    "expected": shown,
                    "meeting_pattern": value,
                    "programme_meeting_pattern": block,
                },
            )
    return value, None


@login_required(login_url="login")
@require_GET
@preview_lane
def tw_scenario_plan_lens_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return read-only programme demand and section ownership metadata.

    It runs a full seating evaluation (the drawer's seated mix by programme and
    the per-plan counts), so it is a heavy preview and takes the preview lane.
    Its ``seating`` says whether that seating was assessed: a failed one is
    ``{"assessed": false, "students": 0, "reason": "assessment_failed"}``,
    never "nobody sits here". ``quality/?lens=1`` answers the same lens from
    the quality read's own seating.

    ``?lanes=1`` (exactly ``"1"``) adds ``board_lanes`` after the lens: each
    board's programme lanes from the same one seating (display only; ``null``
    when they cannot be built). Without it the answer is exactly what it was.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    if request.GET.get("lanes") != "1":
        return _ok({"plan_lens": build_scenario_plan_lens(scenario_id)})
    from core.services.timetable_plan_lens import section_assignment_evidence
    from core.services.timetable_scenario_quality import board_lanes_or_none

    seating = section_assignment_evidence(scenario_id)
    lens = build_scenario_plan_lens(scenario_id, seating=seating)
    return _ok(
        {
            "plan_lens": lens,
            "board_lanes": board_lanes_or_none(scenario_id, seating=seating, lens=lens),
        }
    )


@login_required(login_url="login")
@require_GET
@preview_lane
def tw_scenario_student_groups_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """The student groups each board shows, one whole week per group (display only).

    The same groups as the programme Excel (docs/STUDENT-GROUPS.md): what the
    regular students need, never who is seated. ``student_groups`` has ``known``
    (false: no student demand is stored), ``programmes``, ``placed`` (the
    sections with a time) and ``boards``: by board id its ``levels`` and, in
    ``elsewhere``, the meetings of their courses that only other boards hold,
    each like a placement of ``tw_board_detail_view``. It is ``null`` when the
    groups cannot be planned (logged). Choosing them is solver work, so it takes
    the preview lane.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    from core.services.timetable_board_groups import scenario_board_groups

    try:
        groups, elsewhere = scenario_board_groups(scenario)
    except Exception:
        logger.exception("The student groups of scenario %s could not be planned", scenario_id)
        return _ok({"student_groups": None})
    rows = [placement for meetings in elsewhere.values() for placement in meetings]
    teachers = _section_teachers(scenario_id) if rows else None
    marks = _programme_marks(scenario_id) if rows else None
    ctx = PlacementPayloadContext.build(
        scenario_id, rows, shared=marks["frozen"] if marks else None
    )
    for board_id, meetings in elsewhere.items():
        groups["boards"][str(board_id)]["elsewhere"] = [
            _placement_to_dict(placement, teachers, marks, ctx) for placement in meetings
        ]
    return _ok({"student_groups": groups})


@login_required(login_url="login")
@require_GET
def tw_scenario_departments_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """What each department has in a timetable of several departments, and what to look at
    (``section_home_report.department_report``); null for any other timetable."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    return _ok({"departments": department_report(scenario)})


# ── Scenario Endpoints ───────────────────────────────────────────


@login_required(login_url="login")
@require_GET
def tw_scenarios_list_view(request: HttpRequest) -> JsonResponse:
    """List all scenarios, optionally filtered by ``?year=`` and ``?term=``."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    year = request.GET.get("year", "")
    term = request.GET.get("term", "")
    qs = TimetableScenario.objects.all().order_by("-created_at")
    if year:
        qs = qs.filter(academic_year=year)
    if term:
        qs = qs.filter(term=term)
    return _ok({"scenarios": _with_access(request, [_scenario_to_dict(s) for s in qs])})


def _new_timetable_area(payload: dict[str, object]) -> dict[str, object]:
    """The programmes and side an empty timetable is for, as the gate read them."""
    if not enabled():
        return {}
    codes = codes_of(payload.get("program") or payload.get("programs"))
    return {"programs": sorted(codes), "gender": new_side(payload) or ""}


@login_required(login_url="login")
@require_POST
def tw_scenario_create_view(request: HttpRequest) -> JsonResponse:
    """Create a new empty scenario.

    Accepts ``academic_year``, ``term``, ``name``, optional ``template_id``
    for slot config seeding, and optional ``notes``.  If no template is
    given, the system default template is used (if one exists).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    year = str(payload.get("academic_year", "")).strip()
    term = str(payload.get("term", "")).strip()
    name = str(payload.get("name", "")).strip()
    template_id = payload.get("template_id")
    notes = str(payload.get("notes", "")).strip()

    term_err = _validate_term_inputs(year, term)
    if term_err:
        return term_err
    if not name:
        return _err("name is required", code="VALIDATION_NAME", status=400)

    # Seed slot_config from template if provided
    slot_config: list[object] = []
    lab_slot_config: list[object] = []
    if template_id:
        try:
            tpl = TimeSlotTemplate.objects.get(id=int(template_id))
            slot_config = tpl.slots  # type: ignore[assignment]
            lab_slot_config = tpl.lab_slots
        except TimeSlotTemplate.DoesNotExist:
            return _err("Slot template not found", code="TEMPLATE_NOT_FOUND", status=404)
    else:
        # Try default template
        default_tpl = TimeSlotTemplate.objects.filter(is_default=True).first()
        if default_tpl:
            slot_config = default_tpl.slots  # type: ignore[assignment]
            lab_slot_config = default_tpl.lab_slots

    try:
        scenario = TimetableScenario.objects.create(
            academic_year=year,
            term=term,
            name=name,
            slot_config=slot_config,
            lab_slot_config=lab_slot_config,
            created_by=request.user.username,
            notes=notes,
            **_new_timetable_area(payload),
        )
    except IntegrityError:
        return _err(
            f"Scenario '{name}' already exists for {year}/{term}",
            code="SCENARIO_EXISTS",
            status=409,
        )

    log_audit_event(
        request,
        action="tw.scenario.create",
        status="success",
        details={"scenario_id": scenario.id, "name": name, "year": year, "term": term},
    )
    return _ok({"scenario": _scenario_to_dict(scenario)}, status=201)


@login_required(login_url="login")
@require_POST
def tw_scenario_copy_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Create a separate draft without changing or publishing the source."""
    deny = _require_general_advisor(request)
    if deny is not None:
        return deny
    payload, error = _safe_json(request)
    if error is not None:
        return error
    try:
        result = copy_timetable_scenario(
            scenario_id, name=payload.get("name"), created_by=request.user.get_username()
        )
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    except ScenarioPlannerBusy as exc:
        return scenario_busy_response(exc.job)
    except ScenarioCopyError as exc:
        return _err(str(exc), code=exc.code, status=exc.status)
    log_audit_event(
        request,
        action="tw.scenario.copy",
        status="success",
        details={
            "source_scenario_id": scenario_id,
            "scenario_id": result.scenario.pk,
            **result.counts,
        },
    )
    return _ok(
        {
            "scenario": _scenario_to_dict(result.scenario),
            "boards": [_board_to_dict(board) for board in result.boards],
            "copied_from_scenario_id": scenario_id,
            "copy_summary": result.counts,
        },
        status=201,
    )


@login_required(login_url="login")
@require_GET
def tw_scenario_detail_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return the full detail of a single scenario, and how many of its classes start
    off their regular slot with no lock (``own_times_unlocked``): an optimiser run puts
    them back, and the pages say so before they start one."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    from core.services.planner_job_runner import (
        is_async_planner_enabled,
        serialize_planner_job,
    )

    active_job = None
    if is_async_planner_enabled():
        job = active_planner_job(scenario_id)
        if job is not None:
            active_job = serialize_planner_job(job)
    shown = _with_access(request, [_scenario_to_dict(scenario)])[0]
    return _ok(
        {
            "scenario": shown,
            "active_job": active_job,
            "own_times_unlocked": unlocked_count(scenario_id),
        }
    )


@login_required(login_url="login")
@require_GET
def tw_scenario_quality_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return current scenario-wide quality without modifying or solving rooms.

    ``?lens=1`` (exactly ``"1"``) adds ``plan_lens``, last: the plan lens from
    the quality read's own seating, so the page pays one seating for both, or
    ``null`` when it cannot be built. That lens ends with ``programme_view``,
    what each board programme's per-plan file shows (``null`` when it cannot
    be built). No preview lane, with or without it.

    ``?blockers=1`` (exactly ``"1"``) adds ``registration_blockers`` after the
    quality keys: every course some student cannot register for, why, and the
    sections that take its times, read off the same seating. Without either
    parameter the answer is exactly what it always was.

    ``?lanes=1`` (exactly ``"1"``, only with ``?lens=1``) adds ``board_lanes``
    after the lens: each board's programme lanes from the same seating
    (display only; ``null`` when they cannot be built).

    ``?best=1`` (exactly ``"1"``) adds ``best_seats`` after the quality keys
    (after any blockers, before any lens): the counts of the best seating the
    board allows, in ``seats``' shape, or ``assessed: false`` with a
    ``reason`` when they cannot be proven in time (display only).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    if not TimetableScenario.objects.filter(id=scenario_id).exists():
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    from core.services.timetable_scenario_quality import build_scenario_quality

    with_lens = request.GET.get("lens") == "1"
    with_blockers = request.GET.get("blockers") == "1"
    with_lanes = request.GET.get("lanes") == "1"
    with_best = request.GET.get("best") == "1"
    return _ok(
        build_scenario_quality(
            scenario_id,
            with_lens=with_lens,
            with_blockers=with_blockers,
            with_lanes=with_lanes,
            with_best=with_best,
        )
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_scenario_slots_update_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Replace the grid columns (time slots) of a draft scenario.

    Body: ``slot_config`` (lecture columns) and optionally ``lab_slot_config``
    (lab columns; left as it is when absent), each an array of
    ``{label, start, end}``; an empty array means the defaults.

    - Every column is validated (``clean_slot_rows``); a bad one is a 400
      ``VALIDATION_SLOTS`` naming its list, index and field.
    - A column keeps the flags of the column it replaces (``online_only``,
      ``policy_only``), matched by start and end, unless the request sets them:
      the editors send plain rows, and an online window that lost its flag
      would become a place an engine may book a room in the evening.
    - A change that would leave drawn meetings off the grid, on any board, is
      a 409 ``SLOT_EDIT_NEEDS_CONFIRMATION`` listing them, and so is one that
      removes a flagged column (an online-only window moved to another time
      becomes a plain column); it saves only when the request repeats the
      ``fingerprint`` of exactly that list as ``confirm``.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    if scenario.status == "published":
        return _err("Cannot edit published scenario", code="SCENARIO_PUBLISHED", status=400)

    if not isinstance(payload.get("slot_config"), list):
        return _err("slot_config must be an array", code="VALIDATION_SLOTS", status=400)
    slots, errors = clean_slot_rows(payload["slot_config"], "slot_config")
    lab_given = payload.get("lab_slot_config") is not None
    if lab_given:
        lab_slots, lab_errors = clean_slot_rows(payload["lab_slot_config"], "lab_slot_config")
        errors += lab_errors
    else:
        lab_slots = list(scenario.lab_slot_config or [])
    if errors:
        return _err(
            "Some time slots are not valid",
            code="VALIDATION_SLOTS",
            status=400,
            details={"errors": [error.as_dict() for error in errors]},
        )

    # The flags of the columns being replaced: the effective ones, so a
    # scenario still on the defaults keeps the online windows' flag too.
    slots = carry_slot_flags(slots, effective_lecture_slots(scenario))
    if lab_given:
        lab_slots = carry_slot_flags(lab_slots, effective_lab_slots(scenario))

    hidden = hidden_by_slot_change(scenario, slots, lab_slots)
    dropped = dropped_flagged_columns(effective_lecture_slots(scenario), slots, "slot_config")
    if lab_given:
        dropped += dropped_flagged_columns(
            effective_lab_slots(scenario), lab_slots, "lab_slot_config"
        )
    if hidden or dropped:
        fingerprint = confirmation_fingerprint(hidden, dropped)
        if payload.get("confirm") != fingerprint:
            return _err(
                f"This change would leave {len(hidden)} meeting(s) off the grid"
                f" and remove {len(dropped)} flagged column(s)",
                code="SLOT_EDIT_NEEDS_CONFIRMATION",
                status=409,
                details={
                    "hidden": hidden[:200],
                    "hidden_count": len(hidden),
                    "dropped_flags": dropped,
                    "fingerprint": fingerprint,
                },
            )

    scenario.slot_config = slots
    update_fields = ["slot_config", "updated_at"]
    if lab_given:
        scenario.lab_slot_config = lab_slots
        update_fields.append("lab_slot_config")
    scenario.save(update_fields=update_fields)

    log_audit_event(
        request,
        action="tw.scenario.slots_update",
        status="success",
        details={
            "scenario_id": scenario_id,
            "slot_count": len(slots),
            "lab_slot_count": len(lab_slots) if lab_given else None,
            "hidden_count": len(hidden),
            "dropped_flag_count": len(dropped),
        },
    )
    return _ok({"scenario": _scenario_to_dict(scenario), "hidden_count": len(hidden)})


@login_required(login_url="login")
@require_GET
@_one_teacher_request
@demand_read_scope()
@board_placement_read_scope()
def tw_scenario_readiness_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return publish readiness without mutating the scenario.

    ``readiness`` is ``check_publish_readiness`` as is: the English
    ``blockers`` / ``warnings`` and the parallel structured ``blocker_items`` /
    ``warning_items``. One teacher map is read for the whole request (each
    board's conflict check would otherwise recompute it).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    readiness = check_publish_readiness(scenario_id)
    return _ok(
        {
            "readiness": readiness,
            "summary": {
                "ready": readiness.get("ready", False),
                "blockers": len(readiness.get("blockers", [])),
                "warnings": len(readiness.get("warnings", [])),
            },
        }
    )


@login_required(login_url="login")
@require_GET
@_one_teacher_request
def tw_scenario_builder_actions_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return the ranked next actions for professional timetable building."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    try:
        limit = max(1, min(50, int(request.GET.get("limit", "18"))))
    except ValueError:
        limit = 18
    return _ok(build_scenario_builder_actions(scenario_id, limit=limit))


@login_required(login_url="login")
@require_GET
def tw_scenario_clean_room_assignments_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Preview clean room assignments that can be applied as one batch."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    try:
        limit = max(1, min(100, int(request.GET.get("limit", "20"))))
    except ValueError:
        limit = 20
    return _ok(preview_bulk_clean_room_assignments(scenario_id, limit=limit))


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_scenario_clean_room_assignments_apply_view(
    request: HttpRequest, scenario_id: int
) -> JsonResponse:
    """Apply clean room assignments as a single audited batch operation."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    try:
        limit = max(1, min(100, int(payload.get("limit", 20))))
    except (TypeError, ValueError):
        limit = 20
    try:
        result = apply_bulk_clean_room_assignments(scenario_id, limit=limit)
    except ValueError as exc:
        return _err(str(exc), code="SCENARIO_PUBLISHED", status=400)
    log_audit_event(
        request,
        action="tw.clean_rooms.apply_bulk",
        status="success",
        details={
            "scenario_id": scenario_id,
            "applied_count": result.get("applied_count", 0),
            "requested_count": result.get("requested_count", 0),
        },
    )
    return _ok(result)


@login_required(login_url="login")
@require_GET
def tw_scenario_safe_time_moves_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Preview conservative clean time moves for auto-fix workflows."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    try:
        limit = max(1, min(12, int(request.GET.get("limit", "3"))))
    except ValueError:
        limit = 3
    board_id = request.GET.get("board_id")
    try:
        parsed_board_id = int(board_id) if board_id else None
    except ValueError:
        parsed_board_id = None
    return _ok(preview_bulk_safe_time_moves(scenario_id, board_id=parsed_board_id, limit=limit))


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_scenario_safe_time_moves_apply_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Apply conservative clean time moves in a single revalidated batch."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    try:
        limit = max(1, min(12, int(payload.get("limit", 3))))
    except (TypeError, ValueError):
        limit = 3
    try:
        board_id = int(payload["board_id"]) if payload.get("board_id") else None
    except (TypeError, ValueError):
        board_id = None
    try:
        result = apply_bulk_safe_time_moves(scenario_id, board_id=board_id, limit=limit)
    except ValueError as exc:
        return _err(str(exc), code="SCENARIO_PUBLISHED", status=400)
    log_audit_event(
        request,
        action="tw.safe_time_moves.apply_bulk",
        status="success",
        details={
            "scenario_id": scenario_id,
            "board_id": board_id,
            "applied_count": result.get("applied_count", 0),
            "requested_count": result.get("requested_count", 0),
        },
    )
    return _ok(result)


@login_required(login_url="login")
@require_GET
def tw_graph_status_view(request: HttpRequest) -> JsonResponse:
    """Return local Neo4j driver/configuration readiness."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    return _ok({"neo4j": neo4j_status()})


@login_required(login_url="login")
@require_GET
@_teaching_rules_request
def tw_scenario_graph_summary_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Preview the scenario graph twin generated from Django source tables."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        return _ok(build_scenario_graph_summary(scenario_id))
    except TimetableGraphError as exc:
        return _err(str(exc), code="GRAPH_SUMMARY_FAILED", status=404)


@login_required(login_url="login")
@require_GET
@_teaching_rules_request
def tw_scenario_graph_view_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return an embedded graph slice for the selected timetable lens."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    mode = str(request.GET.get("mode") or "clashes")
    progressive = str(request.GET.get("progressive") or "").lower() in {"1", "true", "yes"}
    try:
        max_limit = 1200 if mode == "plan" and progressive else 260
        limit = max(20, min(max_limit, int(request.GET.get("limit", "80"))))
    except ValueError:
        limit = 80
    include_students = str(request.GET.get("include_students") or "").lower() in {
        "1",
        "true",
        "yes",
    }
    try:
        return _ok(
            build_scenario_graph_view(
                scenario_id,
                mode=mode,
                limit=limit,
                program=str(request.GET.get("program") or ""),
                plan_term=str(request.GET.get("plan_term") or ""),
                include_students=include_students,
                progressive=progressive,
            )
        )
    except TimetableGraphError as exc:
        return _err(str(exc), code="GRAPH_VIEW_FAILED", status=404)


@login_required(login_url="login")
@require_POST
def tw_scenario_graph_sync_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Rebuild the selected scenario inside Neo4j."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        result = sync_scenario_graph_to_neo4j(scenario_id)
    except TimetableGraphError as exc:
        return _err(str(exc), code="NEO4J_SYNC_FAILED", status=503)

    log_audit_event(
        request,
        action="tw.graph.sync",
        status="success",
        details={
            "scenario_id": scenario_id,
            "node_count": result.get("summary", {}).get("node_count"),
            "relationship_count": result.get("summary", {}).get("relationship_count"),
        },
    )
    return _ok(result)


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
@_one_teacher_request
def tw_scenario_publish_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Publish (lock) a scenario, preventing further modifications.

    Runs a readiness check first; if any blocker exists the publish is
    rejected with ``PUBLISH_BLOCKED``, a message that counts the blockers, and
    ``details`` carrying the blockers/warnings (English strings) and the
    structured ``blocker_items`` / ``warning_items``.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny

    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    if scenario.status == "published":
        return _err("Scenario is already published", code="ALREADY_PUBLISHED", status=400)

    readiness = check_publish_readiness(scenario_id)

    if not readiness["ready"]:
        blocker_count = len(readiness["blockers"])
        return _err(
            f"Cannot publish: {blocker_count} {'blocker' if blocker_count == 1 else 'blockers'}",
            code="PUBLISH_BLOCKED",
            status=400,
            details={
                "blockers": readiness["blockers"],
                "warnings": readiness["warnings"],
                "blocker_items": readiness["blocker_items"],
                "warning_items": readiness["warning_items"],
            },
        )

    with transaction.atomic():
        scenario.status = "published"
        scenario.save(update_fields=["status", "updated_at"])
        if is_one_teacher_active() and scenario.teachers_kept_at is None:
            # A draft of a term that is over was finished already, and keeps what was stored.
            finished = timetable_kept_teachers.is_due_as_draft(scenario)
            timetable_kept_teachers.keep(scenario, as_stored=finished)

    log_audit_event(
        request,
        action="tw.scenario.publish",
        status="success",
        details={"scenario_id": scenario_id, "name": scenario.name},
    )
    return _ok({"scenario": _scenario_to_dict(scenario)})


def _request_prefers_arabic(request: HttpRequest) -> bool:
    """The request's language (``LocaleMiddleware``: the language cookie, then
    ``Accept-Language``), as the page that sent it renders: the words a page
    shows from an error envelope follow the page."""
    return str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")


#: The words of an export that failed for a reason the user cannot act on
#: (en, ar).
EXPORT_FAILED_MESSAGE = (
    "The export could not be built. Try again; if it fails again, tell the timetable administrator."
)
EXPORT_FAILED_MESSAGE_AR = (
    "تعذّر إنشاء ملف التصدير. حاول مرة أخرى، وإن تكرّر ذلك فأبلغ مسؤول الجداول."
)


def _export_failed(request: HttpRequest, scenario_id: int, kind: str) -> JsonResponse:
    """An export that raised: logged with its traceback, answered in words
    (JSON ``EXPORT_FAILED``) in the page's language, never a raw server page.
    The page downloads exports itself (``safeDownload``), so it shows these
    words."""
    logger.exception("Timetable export failed (scenario %s, %s)", scenario_id, kind)
    message = (
        EXPORT_FAILED_MESSAGE_AR if _request_prefers_arabic(request) else EXPORT_FAILED_MESSAGE
    )
    return _err(message, code="EXPORT_FAILED", status=500)


#: What needs every section's meetings, for the refusal below (en, ar).
_NEEDS_EVERY_SECTION = {
    "student_blockers": ("Student blockers", "تعارضات الطلاب الفعلية"),
    "student_outcomes": ("Student outcomes", "نتائج الطلاب"),
    "move_suggestions": ("Move suggestions", "اقتراحات النقل"),
    "best_seating": ("Best seating counts", "أعداد أفضل توزيع"),
}


def _incomplete_english_refusal(
    request: HttpRequest, exc: IncompletePolicyPattern, *, what: str
) -> JsonResponse:
    """409 ``INCOMPLETE_ENGLISH_PATTERN``, in the page's language: a read that
    seats students needs every section's meetings, and one English section has
    no one complete weekly pattern, so it cannot be counted honestly (D-4: it
    refuses, in words, instead of a raw 500)."""
    en, ar = _NEEDS_EVERY_SECTION[what]
    # A no-break space: the code and the section never wrap apart.
    section = f"{exc.course_code}\u00a0{exc.section}".strip()
    message = (
        f"تحتاج {ar} إلى نمط أسبوعي كامل واحد لكل شعبة إنجليزية، والشعبة {section} "
        f"ليست كذلك. احذفها وضعها من جديد."
        if _request_prefers_arabic(request)
        else f"{en} need every English section on one complete weekly pattern; "
        f"{section} is not. Remove it and place it again."
    )
    return _err(
        message,
        code="INCOMPLETE_ENGLISH_PATTERN",
        status=409,
        details={
            "term_section_id": exc.term_section_id,
            "course_code": exc.course_code,
            "section": exc.section,
            "board_ids": list(exc.board_ids),
        },
    )


@login_required(login_url="login")
@require_GET
@_one_teacher_request
def tw_scenario_export_view(request: HttpRequest, scenario_id: int) -> HttpResponse:
    """Export scenario timetable as XLSX."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    from core.services.timetable_export import export_scenario_xlsx

    try:
        path = export_scenario_xlsx(scenario_id)
    except Exception:
        return _export_failed(request, scenario_id, "combined")
    filename = f"timetable_{scenario.name.replace(' ', '_')}_{scenario.academic_year}_T{scenario.term}.xlsx"
    response = FileResponse(
        read_and_remove(path),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required(login_url="login")
@require_GET
def tw_scenario_export_per_plan_view(request: HttpRequest, scenario_id: int) -> HttpResponse:
    """Export one XLSX per program in the scenario, organised by plan term.

    When the scenario spans a single program, returns a plain ``.xlsx``.
    Otherwise, bundles each program's workbook into a ``.zip`` archive named
    ``<scenario_name>__per_plan.zip``.

    Within each program's workbook:

    * **Plan Coverage** sheet — per-course audit (matched / misplaced /
      missing) so the registrar can spot off-plan placements at a glance.
    * **Term N** sheets — one per ``programme_term`` from this program's
      ``ProgrammeRequirement`` rows.  Courses are placed under their plan
      term, even when the scenario placed them on a different board's
      nominal term.  Misplaced courses are tinted amber and labelled with
      the actual board term ("AI113 S1 (on T3)").  Each sheet draws the
      level's student groups, one week each (docs/STUDENT-GROUPS.md).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    if not TimetableScenario.objects.filter(id=scenario_id).exists():
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    from core.services.timetable_per_plan_export import export_scenario_per_plan

    search = (request.GET.get("search") or request.GET.get("q") or "").strip()
    try:
        path, filename, is_zip = export_scenario_per_plan(scenario_id, search=search)
    except RuntimeError as exc:
        # The export's own refusals (no programme, a filter matching none):
        # their words are the user's, in the page's language when they have
        # Arabic ones (``PerPlanExportRefused``).
        arabic = getattr(exc, "ar", "") if _request_prefers_arabic(request) else ""
        return _err(arabic or str(exc), code="EXPORT_FAILED", status=500)
    except Exception:
        return _export_failed(request, scenario_id, "per_plan")

    content_type = (
        "application/zip"
        if is_zip
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response = FileResponse(read_and_remove(path), content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required(login_url="login")
@require_GET
def tw_scenario_student_blockers_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Return actual student blockers grouped by course for the inspector.

    Somebody of one department of a timetable of several reads how many, and no student.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    if not TimetableScenario.objects.filter(id=scenario_id).exists():
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    try:
        blockers = build_scenario_student_blockers(scenario_id)
    except IncompletePolicyPattern as exc:
        # Seating needs every section's meetings; one English section has no
        # one complete pattern, so the blockers cannot be counted honestly.
        return _incomplete_english_refusal(request, exc, what="student_blockers")
    if not guards.sees_students(request):
        for course in blockers["courses"]:
            course["sample_students"] = []
    return _ok(blockers)


@login_required(login_url="login")
@require_GET
@preview_lane
@_one_teacher_request
def tw_scenario_move_suggestions_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """The best single-meeting moves of the scenario by the best seating
    (``timetable_move_suggestions``): which meeting, moved where, lets the
    most students be seated, each move proven and checked by the Move
    dialog's slot verdict. Read-only and display only; laned, as it proves
    the best seating of up to hundreds of boards in one request."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    if not TimetableScenario.objects.filter(id=scenario_id).exists():
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    from core.services.timetable_move_suggestions import suggest_moves

    try:
        return _ok(suggest_moves(scenario_id))
    except IncompletePolicyPattern as exc:
        # Seats every student on every board it ranks, as the outcomes do.
        return _incomplete_english_refusal(request, exc, what="move_suggestions")


@login_required(login_url="login")
@require_GET
@preview_lane
def tw_scenario_best_seating_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """The strip's and Issues' seating parts (``seats``,
    ``assigned_student_clashes``, ``registration_blockers``) off the best
    seating the board allows, for the workspace's Apply best seating
    (``timetable_scenario_quality.build_best_seating``): ``assessed`` False
    with a ``reason`` when it cannot be proven. Read-only and display only:
    nothing is saved and no optimiser reads it. Laned: it proves the best
    seating with up to 20 s and every week listed."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    if not TimetableScenario.objects.filter(id=scenario_id).exists():
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    from core.services.timetable_scenario_quality import build_best_seating

    try:
        return _ok(build_best_seating(scenario_id))
    except IncompletePolicyPattern as exc:
        return _incomplete_english_refusal(request, exc, what="best_seating")


# ── Board Endpoints ──────────────────────────────────────────────


@login_required(login_url="login")
@require_GET
@_one_teacher_request
@demand_read_scope()
@board_placement_read_scope()
def tw_boards_list_view(request: HttpRequest) -> JsonResponse:
    """List all boards for a scenario with summary stats (``?scenario_id=``)."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    scenario_id = request.GET.get("scenario_id")
    if not scenario_id:
        return _err("scenario_id is required", code="VALIDATION_SCENARIO", status=400)
    scenario_id_int = int(scenario_id)
    boards = list(
        DeliveryBoard.objects.filter(scenario_id=scenario_id_int).order_by("display_order")
    )
    board_conflicts = {board.id: detect_board_conflicts(board.id) for board in boards}
    boards_summary = get_scenario_boards_summary(
        scenario_id_int,
        boards=boards,
        conflicts_by_board=board_conflicts,
    )
    cross_board_clashes = detect_cross_board_conflicts(scenario_id_int)
    cross_board_impact = summarize_cross_board_conflict_impact(cross_board_clashes)
    return _ok(
        {
            "boards": boards_summary,
            "cross_board_clashes": cross_board_impact["conflict_pairs"],
            "cross_board_affected_students": cross_board_impact["affected_students"],
            "cross_board_student_conflict_incidences": cross_board_impact[
                "student_conflict_incidences"
            ],
            "scenario_summary": compute_scenario_safety_summary(
                scenario_id_int,
                boards=boards,
                board_conflicts_by_id=board_conflicts,
                cross_board_conflicts=cross_board_clashes,
            ),
        }
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_board_create_view(request: HttpRequest) -> JsonResponse:
    """Create a new delivery board within a draft scenario.

    Requires ``scenario_id`` and ``label``; optional fields include
    ``nominal_term``, ``board_type``, ``program``, ``target_size``,
    ``display_order``, and ``notes``.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    # A positive whole id, as the section endpoints read theirs: "²", "x",
    # 1e999, true or 2.5 is a 400, never a 500 or another scenario.
    scenario_id = _id_field(payload, "scenario_id")
    label = str(payload.get("label", "")).strip()
    if not scenario_id or not label:
        return _err("scenario_id and label are required", code="VALIDATION_BOARD", status=400)

    try:
        scenario = TimetableScenario.objects.get(id=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    if scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
    outside = codes_of(payload.get("program")) - codes_of(scenario.programs)
    if enabled() and outside and scenario.programs:
        return _err(
            f"This timetable is for {', '.join(sorted(codes_of(scenario.programs)))}. "
            f"A board for {', '.join(sorted(outside))} belongs in a timetable of its own.",
            code="BOARD_OUTSIDE_TIMETABLE",
            status=400,
        )

    try:
        board = DeliveryBoard.objects.create(
            scenario=scenario,
            label=label,
            nominal_term=payload.get("nominal_term"),
            board_type=str(payload.get("board_type", "standard")),
            program=payload.get("program") or None,
            target_size=int(payload.get("target_size", 0)),  # type: ignore[arg-type]
            display_order=int(payload.get("display_order", 0)),  # type: ignore[arg-type]
            notes=str(payload.get("notes", "")),
        )
    except IntegrityError:
        return _err(
            f"Board '{label}' already exists in this scenario",
            code="BOARD_EXISTS",
            status=409,
        )

    log_audit_event(
        request,
        action="tw.board.create",
        status="success",
        details={"board_id": board.id, "label": label, "scenario_id": scenario.id},
    )
    return _ok({"board": _board_to_dict(board)}, status=201)


@login_required(login_url="login")
@require_GET
def tw_board_detail_view(request: HttpRequest, board_id: int) -> JsonResponse:
    """Return a board's metadata, slot config, all placements, and student counts.

    ``online_course_codes`` lists the courses that are online for the board
    (its programmes' online requirements, ``OnlineCourseLookup``: the rule
    every placement's ``is_online`` and the publish check use), sorted, even
    those not placed on it yet, so a page can tell an online course before its
    first section is placed.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)

    placements = list(
        SectionPlacement.objects.filter(board=board).select_related("term_section", "board")
    )
    from core.models import BoardStudentLink

    primary_count = BoardStudentLink.objects.filter(board=board, link_type="primary").count()
    visitor_count = BoardStudentLink.objects.filter(board=board, link_type="visitor").count()
    teachers = _section_teachers(board.scenario_id)
    marks = _programme_marks(board.scenario_id)
    ctx = PlacementPayloadContext.build(
        board.scenario_id, placements, shared=marks["frozen"] if marks else None
    )
    return _ok(
        {
            "board": _board_to_dict(board),
            "slot_config": board.scenario.slot_config,
            "lab_slot_config": board.scenario.lab_slot_config,
            "effective_slot_config": effective_lecture_slots(board.scenario),
            "effective_lab_slot_config": effective_lab_slots(board.scenario),
            "placements": [_placement_to_dict(p, teachers, marks, ctx) for p in placements],
            "online_course_codes": sorted(ctx.online.codes_for_board(board)),
            "primary_student_count": primary_count,
            "visitor_student_count": visitor_count,
        }
    )


@login_required(login_url="login")
@require_GET
@_teaching_rules_request
def tw_board_summary_view(request: HttpRequest, board_id: int) -> JsonResponse:
    """Return aggregate summary stats for a board (sections, students, etc.)."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        DeliveryBoard.objects.get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)

    summary = compute_board_summary(board_id)
    return _ok({"summary": summary})


@login_required(login_url="login")
@require_GET
@_one_teacher_request
@demand_read_scope()
@board_placement_read_scope()
def tw_board_conflicts_view(request: HttpRequest, board_id: int) -> JsonResponse:
    """Return the full conflict analysis for a board.

    Includes time-slot overlaps, instructor clashes, room clashes, the
    student impact count, and cross-board conflicts involving this board.
    Somebody of one department of a timetable of several reads how many
    students each one has, and no student.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        board = DeliveryBoard.objects.only("scenario_id").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)

    conflicts = detect_board_conflicts(board_id)
    student_impact = compute_affected_students(board_id, conflicts=conflicts)
    cross_board = [
        c
        for c in detect_cross_board_conflicts(board.scenario_id)
        if c["board_a_id"] == board_id or c["board_b_id"] == board_id
    ]
    if not guards.sees_students(request):
        for overlap in student_impact["overlap_details"]:
            overlap["students"] = []
        for clash in cross_board:
            for listed in ("affected_student_ids", "affected_student_ids_sample"):
                clash[listed] = []
            clash["affected_students"] = []

    return _ok(
        {
            "board_id": board_id,
            **conflicts,
            "student_impact": student_impact,
            "cross_board_conflicts": cross_board,
            # Publish readiness warns about a cross-board pair at this many
            # shared students; sent so that no page keeps a copy of its own.
            "hard_overlap_threshold": HARD_OVERLAP_THRESHOLD,
        }
    )


@login_required(login_url="login")
@require_GET
def tw_board_capacity_view(request: HttpRequest, board_id: int) -> JsonResponse:
    """Return demand vs raw capacity for each course on a board.

    Includes per-course deficit and aggregate totals.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        DeliveryBoard.objects.get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)

    courses = compute_board_capacity(board_id)
    total_demand = sum(c["demand"] for c in courses)
    total_raw = sum(c["raw_capacity"] for c in courses)
    total_deficit = sum(c["deficit"] for c in courses)
    return _ok(
        {
            "board_id": board_id,
            "courses": courses,
            "totals": {
                "demand": total_demand,
                "raw_capacity": total_raw,
                "deficit": total_deficit,
                "course_count": len(courses),
            },
        }
    )


@login_required(login_url="login")
@require_GET
def tw_board_unplaced_view(request: HttpRequest, board_id: int) -> JsonResponse:
    """Return sections not yet placed on this board.

    Supports ``?search=`` to filter by course code, name, or section label.
    Used by the UI's section picker sidebar.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_id)
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)

    # Scenario-owned sections belong to this workspace. Global current-snapshot
    # sections must explicitly serve the board's programme (shared memberships
    # such as AI+DS naturally appear on both boards).
    all_sections = filter_sections_for_delivery_board(
        TermSection.objects.all(),
        scenario_id=board.scenario_id,
        program=board.program,
        academic_year=board.scenario.academic_year,
        term=board.scenario.term,
    ).prefetch_related("program_links", "meetings")

    # Get sections already placed on this board
    placed_ids = set(
        SectionPlacement.objects.filter(board=board).values_list("term_section_id", flat=True)
    )

    search = request.GET.get("search", "").strip().upper()
    departments = department_of_each_section(board.scenario_id)

    unplaced = []
    for ts in all_sections:
        if ts.id in placed_ids:
            continue

        # Apply search filter
        if (
            search
            and search not in (ts.course_code or "").upper()
            and search not in (ts.course_name or "").upper()
            and search not in (ts.section or "").upper()
        ):
            continue

        meetings = [
            {
                "day": meeting.day,
                "start_time": meeting.start_time,
                "end_time": meeting.end_time,
                "room": meeting.room,
                "instructor": meeting.instructor,
            }
            for meeting in ts.meetings.all()
        ]
        unplaced.append(
            {
                "term_section_id": ts.id,
                "course_code": ts.course_code,
                "course_name": ts.course_name,
                "course_key": ts.course_key,
                "section": ts.section,
                "available_capacity": ts.available_capacity,
                "registered_count": ts.registered_count,
                "programs": sorted(link.program for link in ts.program_links.all()),
                "meetings": meetings,
            }
        )
        if departments:
            unplaced[-1]["department"] = departments.get(section_capacity_key(ts))

    return _ok({"unplaced": unplaced, "count": len(unplaced)})


@login_required(login_url="login")
@require_GET
@preview_lane
@_teaching_rules_request
def tw_board_planned_slot_candidates_view(request: HttpRequest, board_id: int) -> JsonResponse:
    """Return ranked read-only target slots for a missing planned section.

    ``verdict=1`` adds the slot verdict (the Place dialog's) to each candidate.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny

    course_code = str(request.GET.get("course_code", "")).strip().upper()
    if not course_code:
        return _err("course_code is required", code="VALIDATION_COURSE", status=400)

    def _optional_int(name: str) -> int | None:
        raw = str(request.GET.get(name, "")).strip()
        if not raw:
            return None
        return int(raw)

    try:
        preview = preview_planned_section_slot_candidates(
            board_id,
            course_code=course_code,
            course_key=str(request.GET.get("course_key") or course_code).strip().upper(),
            section_label=str(request.GET.get("section_label") or "S1").strip().upper(),
            credit_hours=_optional_int("credit_hours"),
            max_per_section=_optional_int("max_per_section"),
            kind=str(request.GET.get("kind") or "").strip(),
            limit=_optional_int("limit") or 80,
            include_verdict=request.GET.get("verdict") == "1",
        )
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)
    except ValueError as exc:
        return _err(str(exc), code="VALIDATION_PLANNED_SLOT", status=400)
    return _ok(preview)


# ── Placement Endpoints ──────────────────────────────────────────


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
@_one_teacher_request
def tw_placement_create_planned_view(request: HttpRequest) -> JsonResponse:
    """Create one planned section, including full multi-meeting patterns.

    A label already placed in the scenario is refused with 409
    ``SECTION_LABEL_IN_USE`` and ``details`` ``{course_code, label, next_free}``.
    Meetings that are not the weekly shape the scenario teaches the course in
    (two 75-minute meetings where it meets 2 x 100 min) are refused with 400
    ``FULL_SECTION_PATTERN_REQUIRED``, a message naming the shape, and
    ``details`` ``{course_code, meeting_pattern, expected_durations,
    placed_minutes}``. On that code the classic Place dialog says the shape
    the details name and reads the course's patterns again; the split page
    warns with the message (in Arabic, the shape's minutes from the details),
    reads its section budget again and starts the section being placed again
    from its course's row, so its targets are the course's shape now.
    A value no section can have (``timetable_edit_values``) is refused with 400
    ``VALIDATION_PLANNED_PATTERN``.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    board_id = payload.get("board_id")
    course_code, course_key, section_label = planned_of(payload)
    course_name = str(payload.get("course_name") or course_code).strip()
    day = str(payload.get("day", "")).strip().upper()
    start_time = str(payload.get("start_time", "")).strip()
    end_time = str(payload.get("end_time", "")).strip()
    raw_meetings = payload.get("meetings")

    if isinstance(raw_meetings, list) and raw_meetings:
        meetings = raw_meetings
    elif day and start_time and end_time:
        meetings = [{"day": day, "start_time": start_time, "end_time": end_time}]
    else:
        meetings = []

    if not all([board_id, course_code, section_label]) or not meetings:
        return _err(
            "board_id, course_code, section_label, and at least one meeting are required",
            code="VALIDATION_PLACEMENT",
            status=400,
        )

    try:
        check_text("section label", section_label)
        check_rooms(payload)
        result = create_planned_section_placements(
            _required_id(payload, "board_id"),
            course_code=course_code,
            course_key=course_key,
            course_name=course_name,
            section_label=section_label,
            capacity=seat_count(payload.get("capacity", 40)),
            meetings=meetings,
        )
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)
    except SectionLabelInUse as exc:
        return _section_label_in_use(exc)
    except MeetingShapeMismatch as exc:
        # By its type, never by its wording (the other refusals below are
        # still read from theirs).
        return _err(
            str(exc),
            code="FULL_SECTION_PATTERN_REQUIRED",
            status=400,
            details={
                "course_code": exc.course_code,
                "meeting_pattern": exc.shape.shape_id,
                "expected_durations": list(exc.shape.durations),
                "placed_minutes": exc.placed_minutes,
            },
        )
    except ImpossibleValue as exc:
        # By its type too: its message holds the value that was sent.
        return _err(str(exc), code="VALIDATION_PLANNED_PATTERN", status=400)
    except ValueError as exc:
        message = str(exc)
        code = (
            "SCENARIO_PUBLISHED"
            if "published" in message.lower()
            else "FULL_SECTION_PATTERN_REQUIRED"
            if "complete" in message.lower() and "meeting" in message.lower()
            else "VALIDATION_PLANNED_PATTERN"
        )
        return _err(
            message,
            code=code,
            status=400,
        )
    except IntegrityError:
        return _err(
            "Duplicate placement for this section/day/time",
            code="PLACEMENT_DUPLICATE",
            status=409,
        )

    placements = list(result["placements"])
    validations = list(result["validations"])
    placement = placements[0]
    validation = {
        "valid": not any(int(v.get("critical_count") or 0) for v in validations),
        "critical_count": sum(int(v.get("critical_count") or 0) for v in validations),
        "warning_count": sum(int(v.get("warning_count") or 0) for v in validations),
        "items": validations,
    }

    log_audit_event(
        request,
        action="tw.placement.create_planned",
        status="success",
        details={
            "placement_id": placement.id,
            "placement_ids": [item.id for item in placements],
            "board_id": result["board"].id,
            "course_code": course_code,
            "course_key": course_key,
            "section_label": section_label,
            "meeting_count": len(placements),
        },
    )
    teachers = _section_teachers(result["board"].scenario_id)
    marks = _programme_marks(result["board"].scenario_id)
    return _ok(
        {
            **_placement_payloads(placement, placements, teachers, marks),
            "validation": validation,
            "validations": validations,
            # Forwarded from the service, which already populated
            # involving_this_section. Without this key the JS
            # notifyInstructorClashBackstop call on this path is dead code and
            # the scenario-wide scan the service paid for is thrown away.
            "instructor_clash_backstop": result["instructor_clash_backstop"],
            "required_meetings": result["required_meetings"],
        },
        status=201,
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
@_one_teacher_request
def tw_placement_create_view(request: HttpRequest) -> JsonResponse:
    """Place an existing ``TermSection`` onto a board at a given day/time.

    Validates the placement for conflicts before persisting but still creates
    it even if warnings exist (the validation result is returned alongside).
    The section itself may be placed again (on another board, or back where an
    Undo puts it), but not beside another section of its course placed under
    the same label in the scenario: 409 ``SECTION_LABEL_IN_USE``. A value no
    class can have (``timetable_edit_values``) is 400 ``VALIDATION_PLACEMENT``.
    ``own_start`` and ``regular_start``, as the removed class had them, give it
    its own time again (``timetable_own_times``).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    board_id = payload.get("board_id")
    term_section_id = payload.get("term_section_id")
    day = str(payload.get("day", "")).strip().upper()
    start_time = str(payload.get("start_time", "")).strip()
    end_time = str(payload.get("end_time", "")).strip()
    room = str(payload.get("room", "")).strip()

    if not all([board_id, term_section_id]) or not (
        all([day, start_time, end_time]) or isinstance(payload.get("meetings"), list)
    ):
        return _err(
            "board_id, term_section_id, day, start_time, end_time are required",
            code="VALIDATION_PLACEMENT",
            status=400,
        )

    try:
        board_pk = _required_id(payload, "board_id")
        section_pk = _required_id(payload, "term_section_id")
        check_rooms(payload)
        if day and start_time and end_time:
            day, start_time, end_time = meeting_slot(day, start_time, end_time)
        own_start, regular_start = map(
            stored_start, (payload.get("own_start"), payload.get("regular_start"))
        )
    except ImpossibleValue as exc:
        return _err(str(exc), code="VALIDATION_PLACEMENT", status=400)

    try:
        board = DeliveryBoard.objects.select_related("scenario").get(id=board_pk)
    except DeliveryBoard.DoesNotExist:
        return _err("Board not found", code="NOT_FOUND", status=404)

    if board.scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)

    try:
        ts = TermSection.objects.get(id=section_pk)
    except TermSection.DoesNotExist:
        return _err("TermSection not found", code="NOT_FOUND", status=404)

    if not section_is_available_to_delivery_board(
        ts,
        scenario_id=board.scenario_id,
        program=board.program,
        academic_year=board.scenario.academic_year,
        term=board.scenario.term,
    ):
        return _err(
            "TermSection is outside this board's scenario or programme",
            code="SECTION_NOT_AVAILABLE_TO_BOARD",
            status=409,
        )

    # One section per label in the scenario (D-3). Over HTTP this runs under
    # the manual-write guard's scenario row lock, so no other write of the
    # scenario lands between the check and the placement.
    try:
        assert_section_label_free(
            board.scenario_id,
            course_key=ts.course_key or ts.course_code,
            course_code=ts.course_code,
            label=ts.section,
            term_section_id=ts.id,
        )
    except SectionLabelInUse as exc:
        return _section_label_in_use(exc)

    if OnlineCourseLookup().is_online_course_for_board(board, ts.course_code):
        room = ""

    if section_policy(ts):
        try:
            placements = create_policy_section_bundle(
                board,
                ts,
                meetings=payload.get("meetings"),
                day=day,
                start_time=start_time,
                end_time=end_time,
                room=room,
            )
        except (SectionPolicyError, ValueError, TypeError, DeliveryBoard.DoesNotExist) as exc:
            return _err(str(exc), code=SectionPolicyError.code, status=400)
        except IntegrityError:
            return _err(
                "Duplicate English section placement", code="PLACEMENT_DUPLICATE", status=409
            )
        if is_one_teacher_active():
            from core.services.section_teacher_assignment import name_new_section

            name_new_section(board.scenario_id, ts, board)
        placement = placements[0]
        log_audit_event(
            request,
            action="tw.placement.create",
            status="success",
            details={
                "placement_id": placement.id,
                "placement_ids": [row.id for row in placements],
                "board_id": board.id,
                "term_section_id": ts.id,
            },
        )
        teachers = _section_teachers(board.scenario_id)
        marks = _programme_marks(board.scenario_id)
        return _ok(
            {
                **_placement_payloads(placement, placements, teachers, marks),
                "section_policy": policy_payload(section_policy(ts), placements),
                **_policy_bundle_feedback(placements),
            },
            status=201,
        )

    if not all([day, start_time, end_time]):
        return _err(
            "day, start_time and end_time are required", code="VALIDATION_PLACEMENT", status=400
        )

    # Validate before persisting. NOTE: validate_placement is BOARD-scoped and
    # keys on the free-text meeting.instructor, so it cannot see an instructor
    # double-booked across two boards. The scenario-wide backstop below reports
    # that class of clash, which this validation structurally misses.
    validation = validate_placement(
        board_id=board.id,
        day=day,
        start_time=start_time,
        end_time=end_time,
        room=room,
        term_section_id=ts.id,
    )

    from core.services.timetable_instructor_backstop import (
        clashes_involving,
        section_id_for,
        verify_persisted_scenario,
    )

    # The course as it is, for the same-time rule (None with it off).
    before = course_week_of(board, ts)
    try:
        placement = SectionPlacement.objects.create(
            board=board,
            term_section=ts,
            day=day,
            start_time=start_time,
            end_time=end_time,
            room=room,
            own_start=own_start,
            regular_start=regular_start,
        )
    except IntegrityError:
        return _err(
            "Duplicate placement for this section/day/time on this board",
            code="PLACEMENT_DUPLICATE",
            status=409,
        )

    log_audit_event(
        request,
        action="tw.placement.create",
        status="success",
        details={
            "placement_id": placement.id,
            "board_id": board.id,
            "term_section_id": ts.id,
            "day": day,
            "start_time": start_time,
        },
    )
    if is_one_teacher_active():
        # One teacher per section: the new section gets a teacher it does not
        # clash with, when there is one, and shows that teacher's name.
        from core.services.section_teacher_assignment import name_new_section

        name_new_section(board.scenario_id, ts, board)
        if before is not None:
            # Which other sections of the course it may meet depends on that teacher.
            (validation,) = revalidate_new_classes([placement], before)
    backstop = verify_persisted_scenario(board.scenario_id, context="manual_placement_create")
    backstop["involving_this_section"] = clashes_involving(backstop, section_id_for(ts))
    return _ok(
        {
            "placement": _placement_to_dict(
                placement,
                _section_teachers(board.scenario_id),
                _programme_marks(board.scenario_id),
            ),
            "validation": validation,
            "instructor_clash_backstop": backstop,
        },
        status=201,
    )


@login_required(login_url="login")
@require_GET
@preview_lane
@_one_teacher_request
def tw_placement_slot_candidates_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Return student-aware move candidates for a placement without mutating data.

    ``verdict=1`` adds the slot verdict (the Move dialog's); ``offer=manual``
    offers the columns a manual move may use (an evening window only to a
    meeting already in one).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        preview = preview_placement_slot_candidates(
            placement_id,
            include_verdict=request.GET.get("verdict") == "1",
            offer_manual=request.GET.get("offer") == "manual",
        )
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    return _ok(preview)


@login_required(login_url="login")
@require_http_methods(["GET", "POST"])
@preview_lane
@_one_teacher_request
def tw_placement_student_outcome_candidates_view(
    request: HttpRequest, placement_id: int
) -> JsonResponse:
    """Return move candidates scored by full student reassignment outcome.

    ``?best=1`` (exactly) adds the best seating's counts before and after each
    move (``best`` in each outcome), as ``?best=1`` adds them to the quality.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    candidate_moves = None
    if request.method == "POST":
        payload, err = _safe_json(request)
        if err:
            return err
        raw_candidates = payload.get("candidates")
        if isinstance(raw_candidates, list):
            candidate_moves = raw_candidates[:60]
    try:
        preview = preview_placement_student_outcome_candidates(
            placement_id,
            candidate_moves=candidate_moves,
            with_best=request.GET.get("best") == "1",
        )
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    except IncompletePolicyPattern as exc:
        # Re-seats every student after each candidate move: like the student
        # blockers, it needs every section's meetings (the page keeps the
        # slot preview's own candidates).
        return _incomplete_english_refusal(request, exc, what="student_outcomes")
    return _ok(preview)


@login_required(login_url="login")
@require_POST
@preview_lane
def tw_repair_analyse_view(request: HttpRequest) -> JsonResponse:
    """Create a read-only audited registration repair analysis run.

    ``run.target_placement_id`` says which class it is about: a ``move_scope`` that
    leaves the selected one in its place is about the first that moves, unless
    ``selected_moves`` asks for the selected class itself.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    placement_id = payload.get("placement_id")
    if not placement_id:
        return _err("placement_id is required", code="VALIDATION_PLACEMENT", status=400)
    blocked_student_ids = payload.get("blocked_student_ids") or []
    if not isinstance(blocked_student_ids, list):
        return _err(
            "blocked_student_ids must be an array",
            code="VALIDATION_BLOCKED_STUDENTS",
            status=400,
        )
    blocked_requests = payload.get("blocked_requests") or []
    if not isinstance(blocked_requests, list):
        return _err(
            "blocked_requests must be an array",
            code="VALIDATION_BLOCKED_REQUESTS",
            status=400,
        )
    limits = payload.get("limits") or {}
    if not isinstance(limits, dict):
        return _err("limits must be an object", code="VALIDATION_LIMITS", status=400)

    # A synchronous CP-SAT search of up to 45 s: it takes the process's one
    # solver slot like every other solve (job_runtime), without waiting - a
    # planner run or an exam job may hold it for minutes.
    try:
        with solver_slot(holder=HOLDER_REPAIR_ANALYSIS, wait=False):
            detail = section_move_optimisation_engine.analyse_section_move(
                placement_id=int(placement_id),
                blocked_student_ids=blocked_student_ids,
                blocked_requests=blocked_requests,
                mode=str(payload.get("mode") or "conservative"),
                move_scope=str(payload.get("move_scope") or "single_session"),
                requested_by=request.user,
                limits=limits,
                active_plan_filter=str(payload.get("active_plan_filter") or "ALL"),
                selected_moves=payload.get("selected_moves") is True,
            )
    except SolverBusy as busy:
        return _solver_busy_response(busy)
    except (TypeError, ValueError):
        return _err("placement_id must be an integer", code="VALIDATION_PLACEMENT", status=400)
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    return _ok(detail, status=201)


@login_required(login_url="login")
@require_POST
def tw_repair_simulate_view(request: HttpRequest) -> JsonResponse:
    """Run a bounded analysis-only repair simulation across a scenario scope."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    scenario_id = payload.get("scenario_id")
    if not scenario_id:
        return _err("scenario_id is required", code="VALIDATION_SCENARIO", status=400)
    course_keys = payload.get("course_keys") or []
    if not isinstance(course_keys, list):
        return _err("course_keys must be an array", code="VALIDATION_COURSE_KEYS", status=400)
    limits = payload.get("limits") or {}
    if not isinstance(limits, dict):
        return _err("limits must be an object", code="VALIDATION_LIMITS", status=400)
    nominal_term = payload.get("nominal_term")
    try:
        result = simulate_timetable_repair_scope(
            scenario_id=int(scenario_id),
            program=str(payload.get("program") or ""),
            nominal_term=int(nominal_term) if nominal_term not in {None, ""} else None,
            course_keys=[str(course) for course in course_keys],
            requested_by=request.user,
            limits=limits,
            max_placements=int(payload.get("max_placements") or 8),
        )
    except (TypeError, ValueError):
        return _err(
            "scenario_id and max_placements must be integers",
            code="VALIDATION_SIMULATION",
            status=400,
        )
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    return _ok({"simulation": result}, status=201)


@login_required(login_url="login")
@require_POST
def tw_repair_global_plan_create_view(request: HttpRequest) -> JsonResponse:
    """Start a durable programme/level repair plan targeting unresolved students.

    It answers at once with the plan's searches listed; the page then runs them
    one per request (``tw_repair_global_plan_advance_view``), so no request
    searches every section for minutes.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    scenario_id = payload.get("scenario_id")
    if not scenario_id:
        return _err("scenario_id is required", code="VALIDATION_SCENARIO", status=400)
    course_keys = payload.get("course_keys") or []
    if not isinstance(course_keys, list):
        return _err("course_keys must be an array", code="VALIDATION_COURSE_KEYS", status=400)
    limits = payload.get("limits") or {}
    if not isinstance(limits, dict):
        return _err("limits must be an object", code="VALIDATION_LIMITS", status=400)
    nominal_term = payload.get("nominal_term")
    try:
        plan = start_global_repair_plan(
            scenario_id=int(scenario_id),
            program=str(payload.get("program") or ""),
            nominal_term=int(nominal_term) if nominal_term not in {None, ""} else None,
            course_keys=[str(course) for course in course_keys],
            mode=str(payload.get("mode") or TimetableRepairRun.MODE_CONSERVATIVE),
            requested_by=request.user,
            limits=limits,
            max_placements=int(payload.get("max_placements") or 8),
            notes=str(payload.get("notes") or ""),
        )
    except (TypeError, ValueError):
        return _err(
            "Invalid global repair plan payload", code="VALIDATION_GLOBAL_REPAIR_PLAN", status=400
        )
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    log_audit_event(
        request,
        action="tw.repair.global_plan.create",
        status="success",
        details={"plan_id": plan["plan"]["id"], "scenario_id": int(scenario_id)},
    )
    return _ok(plan, status=201)


@login_required(login_url="login")
@require_POST
@preview_lane
def tw_repair_global_plan_advance_view(request: HttpRequest, plan_id) -> JsonResponse:
    """Run the next search of a global repair plan being built, or finish it.

    A search is the same CP-SAT analysis as ``tw_repair_analyse_view``: it takes
    the process's one solver slot without waiting, and a busy slot answers 503
    SERVER_BUSY for the page to ask again.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        with solver_slot(holder=HOLDER_REPAIR_ANALYSIS, wait=False):
            plan = advance_global_repair_plan(plan_id, requested_by=request.user)
    except SolverBusy as busy:
        return _solver_busy_response(busy)
    except TimetableRepairGlobalPlan.DoesNotExist:
        return _err("Global repair plan not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    if plan["advance"]["did"] == "finish":
        log_audit_event(
            request,
            action="tw.repair.global_plan.build",
            status="success",
            details={"plan_id": str(plan_id), "status": plan["plan"]["status"]},
        )
    return _ok(plan)


@login_required(login_url="login")
@require_GET
def tw_repair_global_plan_detail_view(request: HttpRequest, plan_id) -> JsonResponse:
    """Return one global repair plan with selected repair items."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        plan = global_repair_plan_detail(plan_id)
    except TimetableRepairGlobalPlan.DoesNotExist:
        return _err("Global repair plan not found", code="NOT_FOUND", status=404)
    return _ok(plan)


@login_required(login_url="login")
@require_POST
def tw_repair_global_plan_approve_view(request: HttpRequest, plan_id) -> JsonResponse:
    """Approve all ready candidates in a global repair plan."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        plan = approve_global_repair_plan(
            plan_id,
            decided_by=request.user,
            notes=str(payload.get("notes") or ""),
        )
    except TimetableRepairGlobalPlan.DoesNotExist:
        return _err("Global repair plan not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    log_audit_event(
        request,
        action="tw.repair.global_plan.approve",
        status="success",
        details={"plan_id": str(plan_id)},
    )
    return _ok(plan)


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_repair_global_plan_apply_view(request: HttpRequest, plan_id) -> JsonResponse:
    """Apply an approved global repair plan."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        plan = apply_global_repair_plan(plan_id, decided_by=request.user)
    except TimetableRepairGlobalPlan.DoesNotExist:
        return _err("Global repair plan not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    log_audit_event(
        request,
        action="tw.repair.global_plan.apply",
        status="success",
        details={"plan_id": str(plan_id)},
    )
    return _ok(plan)


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_repair_global_plan_rollback_view(request: HttpRequest, plan_id) -> JsonResponse:
    """Rollback all applied items in a global repair plan."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        plan = rollback_global_repair_plan(plan_id, decided_by=request.user)
    except TimetableRepairGlobalPlan.DoesNotExist:
        return _err("Global repair plan not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    log_audit_event(
        request,
        action="tw.repair.global_plan.rollback",
        status="success",
        details={"plan_id": str(plan_id)},
    )
    return _ok(plan)


def _require_repair_worker(request: HttpRequest) -> JsonResponse | None:
    """503 where no repair worker runs: a queued job would wait for ever."""
    if settings.TIMETABLE_REPAIR_WORKER:
        return None
    return _err(
        "لا يعمل منفّذ مهام إصلاح الجداول على هذا الخادم، فلم تُضف أي مهمة."
        if _request_prefers_arabic(request)
        else "Repair jobs are not run on this server, so nothing was queued.",
        code="REPAIR_WORKER_OFF",
        status=503,
    )


@login_required(login_url="login")
@require_POST
def tw_repair_job_submit_view(request: HttpRequest) -> JsonResponse:
    """Submit a durable repair analysis/simulation job."""
    deny = _require_general_advisor(request) or _require_repair_worker(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    kind = str(payload.get("kind") or TimetableRepairJob.KIND_ANALYSIS)
    limits = payload.get("limits") or {}
    if not isinstance(limits, dict):
        return _err("limits must be an object", code="VALIDATION_LIMITS", status=400)
    try:
        if kind == TimetableRepairJob.KIND_ANALYSIS:
            placement_id = payload.get("placement_id")
            if not placement_id:
                return _err("placement_id is required", code="VALIDATION_PLACEMENT", status=400)
            blocked_student_ids = payload.get("blocked_student_ids") or []
            if not isinstance(blocked_student_ids, list):
                return _err(
                    "blocked_student_ids must be an array",
                    code="VALIDATION_BLOCKED_STUDENTS",
                    status=400,
                )
            blocked_requests = payload.get("blocked_requests") or []
            if not isinstance(blocked_requests, list):
                return _err(
                    "blocked_requests must be an array",
                    code="VALIDATION_BLOCKED_REQUESTS",
                    status=400,
                )
            job = submit_repair_analysis_job(
                placement_id=int(placement_id),
                blocked_student_ids=blocked_student_ids,
                blocked_requests=blocked_requests,
                mode=str(payload.get("mode") or "conservative"),
                requested_by=request.user,
                limits=limits,
                active_plan_filter=str(payload.get("active_plan_filter") or "ALL"),
            )
        elif kind == TimetableRepairJob.KIND_SIMULATION:
            scenario_id = payload.get("scenario_id")
            if not scenario_id:
                return _err("scenario_id is required", code="VALIDATION_SCENARIO", status=400)
            course_keys = payload.get("course_keys") or []
            if not isinstance(course_keys, list):
                return _err(
                    "course_keys must be an array", code="VALIDATION_COURSE_KEYS", status=400
                )
            nominal_term = payload.get("nominal_term")
            job = submit_repair_simulation_job(
                scenario_id=int(scenario_id),
                program=str(payload.get("program") or ""),
                nominal_term=int(nominal_term) if nominal_term not in {None, ""} else None,
                course_keys=course_keys,
                requested_by=request.user,
                limits=limits,
                max_placements=int(payload.get("max_placements") or 8),
            )
        else:
            return _err(
                "Unsupported repair job kind", code="VALIDATION_REPAIR_JOB_KIND", status=400
            )
    except (TypeError, ValueError):
        return _err("Invalid repair job payload", code="VALIDATION_REPAIR_JOB", status=400)
    except (SectionPlacement.DoesNotExist, TimetableScenario.DoesNotExist):
        return _err("Repair job target not found", code="NOT_FOUND", status=404)
    return _ok({"job": serialize_repair_job(job)}, status=201)


@login_required(login_url="login")
@require_GET
def tw_repair_job_list_view(request: HttpRequest) -> JsonResponse:
    """Return recent repair jobs for an operational monitor."""
    deny = _require_general_advisor(request)
    if deny:
        return deny

    allowed_kinds = {choice[0] for choice in TimetableRepairJob.KIND_CHOICES}
    allowed_statuses = {choice[0] for choice in TimetableRepairJob.STATUS_CHOICES}
    kind = str(request.GET.get("kind") or "")
    status = str(request.GET.get("status") or "")
    if kind and kind not in allowed_kinds:
        return _err("Unsupported repair job kind", code="VALIDATION_REPAIR_JOB_KIND", status=400)
    if status and status not in allowed_statuses:
        return _err(
            "Unsupported repair job status", code="VALIDATION_REPAIR_JOB_STATUS", status=400
        )

    scenario_id = None
    raw_scenario_id = request.GET.get("scenario_id")
    raw_limit = request.GET.get("limit") or 50
    try:
        if raw_scenario_id not in {None, ""}:
            scenario_id = int(raw_scenario_id)
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return _err(
            "scenario_id and limit must be integers", code="VALIDATION_REPAIR_JOB_LIST", status=400
        )

    mine = str(request.GET.get("mine") or "").lower() in {"1", "true", "yes"}
    submitted_by_id = request.user.id if mine else None
    jobs, meta = list_repair_jobs(
        scenario_id=scenario_id,
        kind=kind,
        status=status,
        submitted_by_id=submitted_by_id,
        limit=limit,
        scenario_ids=_covered_scenarios(request) if enabled() else None,
    )
    return _ok(
        {
            "api_contract": repair_job_collection_api_contract(),
            "filters": meta["filters"],
            "count": len(jobs),
            "has_more": bool(meta["has_more"]),
            "jobs": [serialize_repair_job(job) for job in jobs],
        }
    )


@login_required(login_url="login")
@require_POST
def tw_repair_job_recover_stale_view(request: HttpRequest) -> JsonResponse:
    """Recover stale running repair jobs for operational maintenance."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        stale_after_seconds = int(payload.get("stale_after_seconds") or 30 * 60)
        max_attempts = int(payload.get("max_attempts") or 3)
        limit = int(payload.get("limit") or 50)
    except (TypeError, ValueError):
        return _err(
            "Recovery options must be integers", code="VALIDATION_REPAIR_JOB_RECOVERY", status=400
        )
    recovered = recover_stale_repair_jobs(
        stale_after_seconds=stale_after_seconds,
        max_attempts=max_attempts,
        limit=limit,
        worker_id=f"api-recovery:{request.user.id}",
    )
    return _ok(
        {
            "count": len(recovered),
            "jobs": [serialize_repair_job(job) for job in recovered],
        }
    )


@login_required(login_url="login")
@require_GET
def tw_repair_job_poll_view(request: HttpRequest, job_id) -> JsonResponse:
    """Poll a repair job without returning the full result package."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    job = get_repair_job(job_id)
    if job is None:
        return _err("Repair job not found", code="NOT_FOUND", status=404)
    return _ok({"job": serialize_repair_job(job)})


@login_required(login_url="login")
@require_GET
def tw_repair_job_result_view(request: HttpRequest, job_id) -> JsonResponse:
    """Return the full repair job result after the job succeeds."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    job = get_repair_job(job_id)
    if job is None:
        return _err("Repair job not found", code="NOT_FOUND", status=404)
    if job.status != TimetableRepairJob.STATUS_SUCCEEDED:
        return _err(
            "Repair job result is not ready", code="REPAIR_JOB_RESULT_NOT_READY", status=404
        )
    return _ok({"job": serialize_repair_job(job, include_result=True)})


@login_required(login_url="login")
@require_POST
def tw_repair_job_cancel_view(request: HttpRequest, job_id) -> JsonResponse:
    """Cooperatively request cancellation of a queued/running repair job."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    ok = cancel_repair_job(job_id, requested_by=request.user)
    if not ok:
        return _err("Repair job cannot be cancelled", code="REPAIR_JOB_CANNOT_CANCEL", status=404)
    job = get_repair_job(job_id)
    return _ok({"job": serialize_repair_job(job) if job else {"job_id": str(job_id)}})


@login_required(login_url="login")
@require_POST
def tw_repair_job_retry_view(request: HttpRequest, job_id) -> JsonResponse:
    """Create a fresh queued retry for a failed/cancelled repair job."""
    deny = _require_general_advisor(request) or _require_repair_worker(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    source = get_repair_job(job_id)
    if source is None:
        return _err("Repair job not found", code="NOT_FOUND", status=404)
    try:
        max_attempts = int(payload.get("max_attempts") or 3)
    except (TypeError, ValueError):
        return _err(
            "max_attempts must be an integer", code="VALIDATION_REPAIR_JOB_RETRY", status=400
        )
    retry = retry_repair_job(
        job_id,
        requested_by=request.user,
        max_attempts=max_attempts,
    )
    if retry is None:
        return _err(
            "Repair job cannot be retried",
            code="REPAIR_JOB_CANNOT_RETRY",
            status=409,
            details={"status": source.status, "attempt_count": int(source.attempt_count or 0)},
        )
    return _ok({"job": serialize_repair_job(retry)}, status=201)


@login_required(login_url="login")
@require_GET
def tw_repair_run_detail_view(request: HttpRequest, run_id) -> JsonResponse:
    """Return one audited repair run with candidates and snapshots."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        detail = section_move_optimisation_engine.run_detail(run_id)
    except TimetableRepairRun.DoesNotExist:
        return _err("Repair run not found", code="NOT_FOUND", status=404)
    return _ok(detail)


@login_required(login_url="login")
@require_GET
def tw_repair_run_report_view(request: HttpRequest, run_id) -> JsonResponse:
    """Return a stable admin evidence report for one repair run."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        report = section_move_optimisation_engine.report(
            run_id,
            candidate_id=(request.GET.get("candidate_id") or None),
        )
    except TimetableRepairRun.DoesNotExist:
        return _err("Repair run not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    return _ok(report)


@login_required(login_url="login")
@require_GET
def tw_repair_candidate_detail_view(
    request: HttpRequest,
    run_id,
    candidate_id: str,
) -> JsonResponse:
    """Return one repair candidate with direct evidence and student-level changes."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        detail = section_move_optimisation_engine.candidate_detail(run_id, candidate_id)
    except TimetableRepairRun.DoesNotExist:
        return _err("Repair run not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    return _ok(detail)


@login_required(login_url="login")
@require_POST
def tw_repair_candidate_approve_view(
    request: HttpRequest, run_id, candidate_id: str
) -> JsonResponse:
    """Approve a solved repair candidate without applying it."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        detail = section_move_optimisation_engine.approve_candidate(
            run_id,
            candidate_id,
            decided_by=request.user,
            notes=str(payload.get("notes") or ""),
        )
    except TimetableRepairRun.DoesNotExist:
        return _err("Repair run not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    log_audit_event(
        request,
        action="tw.repair.approve",
        status="success",
        details={"run_id": str(run_id), "candidate_id": candidate_id},
    )
    return _ok(detail)


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_repair_candidate_apply_view(request: HttpRequest, run_id, candidate_id: str) -> JsonResponse:
    """Apply an approved repair candidate inside one transaction."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        detail = section_move_optimisation_engine.apply_candidate(
            run_id,
            candidate_id,
            decided_by=request.user,
        )
    except TimetableRepairRun.DoesNotExist:
        return _err("Repair run not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    log_audit_event(
        request,
        action="tw.repair.apply",
        status="success",
        details={"run_id": str(run_id), "candidate_id": candidate_id},
    )
    return _ok(detail)


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_repair_run_rollback_view(request: HttpRequest, run_id) -> JsonResponse:
    """Rollback the applied repair candidate for a run."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        detail = section_move_optimisation_engine.rollback_run(run_id, decided_by=request.user)
    except TimetableRepairRun.DoesNotExist:
        return _err("Repair run not found", code="NOT_FOUND", status=404)
    except TimetableRepairOperationError as exc:
        return _err(exc.message, code=exc.code, status=exc.status, details=exc.details)
    log_audit_event(
        request,
        action="tw.repair.rollback",
        status="success",
        details={"run_id": str(run_id)},
    )
    return _ok(detail)


@login_required(login_url="login")
@require_GET
@preview_lane
@_one_teacher_request
def tw_placement_room_candidates_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Return room candidates for a placement at its current or previewed slot.

    ``?audit=1`` (exactly "1") adds the quality audit's answer for each room
    (``include_audit``); without it the answer is unchanged.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        preview = preview_placement_room_candidates(
            placement_id,
            day=request.GET.get("day") or None,
            start_time=request.GET.get("start_time") or None,
            end_time=request.GET.get("end_time") or None,
            include_audit=request.GET.get("audit") == "1",
        )
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    return _ok(preview)


@login_required(login_url="login")
@require_GET
def tw_placement_student_evidence_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Return exact student evidence for conflicts involving one placement."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    try:
        limit = max(1, min(100, int(request.GET.get("limit", "40"))))
    except ValueError:
        limit = 40
    try:
        preview = preview_placement_student_evidence(placement_id, limit=limit)
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    return _ok(preview)


def _policy_bundle_feedback(rows: list[SectionPlacement]) -> dict[str, object]:
    from core.services.timetable_instructor_backstop import (
        clashes_involving,
        section_id_for,
        verify_persisted_scenario,
    )

    validations = [
        validate_placement(
            board_id=row.board_id,
            day=row.day,
            start_time=row.start_time,
            end_time=row.end_time,
            room=row.room,
            term_section_id=row.term_section_id,
            exclude_placement_id=row.id,
        )
        for row in rows
    ]
    backstop = verify_persisted_scenario(rows[0].board.scenario_id, context="english_section_edit")
    backstop["involving_this_section"] = clashes_involving(
        backstop, section_id_for(rows[0].term_section)
    )
    return {
        "validation": {
            "valid": all(row["valid"] for row in validations),
            "items": validations,
            "critical_count": sum(row.get("critical_count", 0) for row in validations),
            "warning_count": sum(row.get("warning_count", 0) for row in validations),
            "overlaps": [item for row in validations for item in row.get("overlaps", [])],
            "instructor_clashes": [
                item for row in validations for item in row.get("instructor_clashes", [])
            ],
            "room_clashes": [item for row in validations for item in row.get("room_clashes", [])],
        },
        "validations": validations,
        "instructor_clash_backstop": backstop,
    }


def _switch_policy_response(
    request: HttpRequest, placement: SectionPlacement, payload: dict
) -> JsonResponse:
    try:
        result = switch_policy_section_bundle(
            placement,
            pattern_id=payload.get("pattern_id"),
            day=payload.get("day"),
            start_time=payload.get("start_time"),
            end_time=payload.get("end_time"),
            room=payload.get("room"),
            override=bool(payload.get("override")),
            placements=payload.get("placements"),
        )
    except (SectionPolicyError, ValueError, TypeError, KeyError) as exc:
        return _err(str(exc), code=SectionPolicyError.code, status=400)
    except IntegrityError:
        return _err(
            "Duplicate placement at English pattern destination",
            code="PLACEMENT_DUPLICATE",
            status=409,
        )
    rows = result["placements"]
    teachers = _section_teachers(placement.board.scenario_id)
    log_audit_event(
        request,
        action="tw.placement.switch_pattern",
        status="success",
        details={
            "placement_id": placement.id,
            "placement_ids": [row.id for row in rows],
            "before_pattern_id": result["before_section_policy"]["current_pattern_id"],
            "pattern_id": result["section_policy"]["current_pattern_id"],
        },
    )
    marks = _programme_marks(placement.board.scenario_id)
    return _ok(
        {
            **result,
            **_placement_payloads(result["placement"], rows, teachers, marks),
            **_policy_bundle_feedback(rows),
        }
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
@_one_teacher_request
def tw_placement_pattern_switch_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        placement = SectionPlacement.objects.select_related("board__scenario", "term_section").get(
            pk=placement_id
        )
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    if not payload.get("pattern_id"):
        return _err("pattern_id is required", code=SectionPolicyError.code, status=400)
    try:
        check_rooms(payload)
    except ImpossibleValue as exc:
        return _err(str(exc), code="VALIDATION_PLACEMENT", status=400)
    # A pattern switch changes times; a section another scenario also places is
    # owned there, exactly as on the move endpoint.
    if placement.term_section_id in external_shared_section_ids(placement.board.scenario_id):
        return _err(
            "This section is also placed by another scenario, which owns its time and room.",
            code="PLACEMENT_EXTERNALLY_OWNED",
            status=409,
        )
    return _switch_policy_response(request, placement, payload)


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
@_one_teacher_request
def tw_placement_move_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Move an existing placement to a new day/time/room.

    A lock freezes days, start/end times and the contact pattern, not the room:
    changing day/start/end (or ``pattern_id``) on a locked placement requires
    ``override: true``, while a room-only change (same day/start/end) keeps the
    lock and needs none. A room-only change writes the same-scenario copies of
    that physical meeting that share its room, and their canonical meetings
    (``assign_physical_meeting_room``). Sections that
    another scenario also places are fully frozen (409
    ``PLACEMENT_EXTERNALLY_OWNED``), override or not.
    A move is never refused for a clash; a new day or time no class can have
    (``timetable_edit_values``) is 400 ``VALIDATION_PLACEMENT``.
    Returns updated placement data plus the new validation result.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    try:
        placement = SectionPlacement.objects.select_related("board__scenario", "term_section").get(
            id=placement_id
        )
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)

    if placement.board.scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)

    new_day = str(payload.get("day", placement.day)).strip().upper()
    new_start = str(payload.get("start_time", placement.start_time)).strip()
    new_end = str(payload.get("end_time", placement.end_time)).strip()
    new_room = str(payload.get("room", placement.room)).strip()
    if OnlineCourseLookup().is_online_course_for_board(
        placement.board, placement.term_section.course_code
    ):
        new_room = ""

    old_day, old_start, old_end = placement.day, placement.start_time, placement.end_time
    old_room = str(placement.room or "").strip()
    old_slot = (str(old_day).strip().upper(), str(old_start).strip(), str(old_end).strip())
    try:
        check_rooms(payload)
        if (new_day, new_start, new_end) != old_slot:
            new_day, new_start, new_end = meeting_slot(new_day, new_start, new_end)
    except ImpossibleValue as exc:
        return _err(str(exc), code="VALIDATION_PLACEMENT", status=400)
    time_changed = bool(payload.get("pattern_id")) or (new_day, new_start, new_end) != old_slot
    room_only = not time_changed and new_room != old_room
    scenario_id = placement.board.scenario_id

    # Another scenario also places this physical section and owns its time and
    # room; neither an override nor a room-only edit may change it from here.
    if placement.term_section_id in external_shared_section_ids(scenario_id) and (
        time_changed or room_only
    ):
        return _err(
            "This section is also placed by another scenario, which owns its time and room.",
            code="PLACEMENT_EXTERNALLY_OWNED",
            status=409,
        )

    # A lock freezes days, times and the contact pattern; the room stays assignable.
    if placement.is_locked and time_changed and not payload.get("override"):
        return _err(
            "Placement is locked: its days and times cannot change (its room can). "
            "Pass override: true to force.",
            code="PLACEMENT_LOCKED",
            status=400,
        )

    if section_policy(placement.term_section) and time_changed:
        return _switch_policy_response(request, placement, payload)

    # Validate before persisting. Board-scoped and free-text-instructor keyed —
    # see the note in tw_placement_create_view; the backstop covers what it misses.
    validation = validate_placement(
        board_id=placement.board_id,
        day=new_day,
        start_time=new_start,
        end_time=new_end,
        room=new_room,
        term_section_id=placement.term_section_id,
        exclude_placement_id=placement.id,
    )

    from core.services.timetable_instructor_backstop import (
        clashes_involving,
        section_id_for,
        verify_persisted_scenario,
    )

    if room_only:
        rows = assign_physical_meeting_room(placement, new_room)
    else:
        placement.day = new_day
        placement.start_time = new_start
        placement.end_time = new_end
        placement.room = new_room
        try:
            placement.save(update_fields=["day", "start_time", "end_time", "room", "updated_at"])
        except IntegrityError:
            return _err(
                "Duplicate placement at new position", code="PLACEMENT_DUPLICATE", status=409
            )
        rows = [placement]

    log_audit_event(
        request,
        action="tw.placement.move",
        status="success",
        details={
            "placement_id": placement_id,
            "placement_ids": [row.id for row in rows],
            "from": f"{old_day} {old_start}-{old_end}",
            "to": f"{new_day} {new_start}-{new_end}",
            "room_from": old_room,
            "room_to": new_room,
            "is_locked": placement.is_locked,
        },
    )
    backstop = verify_persisted_scenario(scenario_id, context="manual_placement_move")
    backstop["involving_this_section"] = clashes_involving(
        backstop, section_id_for(placement.term_section)
    )
    teachers = _section_teachers(scenario_id)
    marks = _programme_marks(scenario_id)
    return _ok(
        {
            **_placement_payloads(placement, rows, teachers, marks),
            "validation": validation,
            "instructor_clash_backstop": backstop,
        }
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_placement_remove_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Remove a placement from its board.

    A section another scenario also places is owned there and fully frozen
    here: 409 ``PLACEMENT_EXTERNALLY_OWNED``, override or not (stage 3, D-17),
    as on the move, pattern-switch and programme-preference endpoints. Locked
    placements require ``override: true`` in the payload.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err

    try:
        placement = SectionPlacement.objects.select_related("board__scenario", "term_section").get(
            id=placement_id
        )
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)

    if placement.board.scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)

    # Before the lock: an override unlocks a lock, never another scenario's section.
    if placement.term_section_id in external_shared_section_ids(placement.board.scenario_id):
        return _err(
            "This section is also placed by another scenario, which owns its time and room.",
            code="PLACEMENT_EXTERNALLY_OWNED",
            status=409,
        )

    if placement.is_locked and not payload.get("override"):
        return _err(
            "Placement is locked. Pass override: true to force.",
            code="PLACEMENT_LOCKED",
            status=400,
        )

    pid = placement.id
    ts_id = placement.term_section_id
    board_id = placement.board_id
    if section_policy(placement.term_section):
        try:
            removed = remove_policy_section_bundle(
                placement, override=bool(payload.get("override"))
            )
        except SectionPolicyError as exc:
            return _err(str(exc), code=SectionPolicyError.code, status=400)
        log_audit_event(request, action="tw.placement.remove", status="success", details=removed)
        return _ok(removed)
    placement.delete()

    log_audit_event(
        request,
        action="tw.placement.remove",
        status="success",
        details={"placement_id": pid, "board_id": board_id, "term_section_id": ts_id},
    )
    return _ok({"removed": pid})


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_placement_lock_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Toggle the lock flag on a placement.

    Locked placements resist time moves and removal; their room can still change.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny

    try:
        placement = SectionPlacement.objects.select_related("board__scenario").get(id=placement_id)
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)

    if placement.board.scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)

    placement.is_locked = not placement.is_locked
    placement.save(update_fields=["is_locked", "updated_at"])
    return _ok({"placement_id": placement_id, "is_locked": placement.is_locked})


def _own_time_class(
    request: HttpRequest, placement_id: int
) -> tuple[SectionPlacement, dict[str, Any], JsonResponse | None]:
    """The class whose time a request changes, the request's body and the refusal,
    if any: no published timetable, no section another scenario also places, and no
    English bundle (it moves by its own patterns)."""
    placement = SectionPlacement()
    deny = _require_general_advisor(request)
    if deny:
        return placement, {}, deny
    payload, err = _safe_json(request)
    if err:
        return placement, {}, err
    try:
        placement = SectionPlacement.objects.select_related("board__scenario", "term_section").get(
            id=placement_id
        )
    except SectionPlacement.DoesNotExist:
        return placement, {}, _err("Placement not found", code="NOT_FOUND", status=404)
    refusal = None
    if placement.board.scenario.status == "published":
        refusal = _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
    elif placement.term_section_id in external_shared_section_ids(placement.board.scenario_id):
        refusal = _err(
            "This section is also placed by another scenario, which owns its time and room.",
            code="PLACEMENT_EXTERNALLY_OWNED",
            status=409,
        )
    elif section_policy(placement.term_section):
        refusal = _err(
            "An English section moves by its own weekly patterns.",
            code=SectionPolicyError.code,
            status=400,
        )
    return placement, payload, refusal


_OWN_TIME_REFUSALS = (
    ClassLocked,
    IntegrityError,
    SectionPlacement.DoesNotExist,
    KeyError,
    TypeError,
    ValueError,
)


def _own_time_refusal(exc: Exception) -> JsonResponse:
    """Why a change of time was refused: a lock, a class of the section that already
    starts then on that day, one that went meanwhile, or a time no class can have."""
    if isinstance(exc, ClassLocked):
        return _err(
            "Placement is locked: its time cannot change. Unlock it first.",
            code="PLACEMENT_LOCKED",
            status=400,
        )
    if isinstance(exc, IntegrityError):
        return _err(
            "This section already has a class that starts then on that day",
            code="PLACEMENT_DUPLICATE",
            status=409,
        )
    if isinstance(exc, SectionPlacement.DoesNotExist):
        return _err("Placement not found", code="NOT_FOUND", status=404)
    why = str(exc) if isinstance(exc, ImpossibleValue) else "This is no state a class had."
    return _err(why, code="VALIDATION_PLACEMENT", status=400)


@login_required(login_url="login")
@require_POST
@preview_lane
@_one_teacher_request
def tw_placement_own_time_preview_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """What ``tw_placement_own_time_view`` would do with this body: writes nothing.

    The classes that would change, their clashes now and then, and the ``moves``
    whose effect on the students ``tw_placement_student_outcome_candidates_view``
    counts (``timetable_own_times.preview_change``).
    """
    placement, payload, refusal = _own_time_class(request, placement_id)
    if refusal:
        return refusal
    try:
        change = plan_change(
            placement,
            payload.get("start_time"),
            whole_section=payload.get("whole_section") is True,
        )
    except _OWN_TIME_REFUSALS as exc:
        return _own_time_refusal(exc)
    return _ok(preview_change(placement, change))


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
@_one_teacher_request
def tw_placement_own_time_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Start a class a few minutes off its regular slot (``timetable_own_times``).

    Body: ``start_time`` (``HH:MM``, on five minutes; the class keeps its length),
    ``whole_section`` (every class of the section at this time, not only this one)
    and ``lock`` (lock them too, so that no optimiser run puts them back). A start
    of a column makes it a regular class again. Like a move, it is never refused
    for a clash. The answer has the classes, and their states ``before`` and
    ``after``: either one sent back as ``restore`` undoes or redoes the change
    (``override`` when the change had locked them).
    """
    placement, payload, refusal = _own_time_class(request, placement_id)
    if refusal:
        return refusal
    states = payload.get("restore")
    before: list[dict] = []
    kept: list[dict[str, str]] = []
    try:
        if states:
            rows = restore(placement, states, override=payload.get("override") is True)
        else:
            change = plan_change(
                placement,
                payload.get("start_time"),
                whole_section=payload.get("whole_section") is True,
            )
            before = write_change(change, lock=payload.get("lock") is True)
            rows = change.rows
            kept = [{"day": row.day, "start": row.start_time} for row in change.locked]
    except _OWN_TIME_REFUSALS as exc:
        return _own_time_refusal(exc)

    from core.services.timetable_instructor_backstop import (
        clashes_involving,
        section_id_for,
        verify_persisted_scenario,
    )

    after = [class_state(row) for row in rows]
    log_audit_event(
        request,
        action="tw.placement.own_time",
        status="success",
        details={"placement_id": placement_id, "before": before, "after": after},
    )
    scenario_id = placement.board.scenario_id
    backstop = verify_persisted_scenario(scenario_id, context="manual_placement_move")
    backstop["involving_this_section"] = clashes_involving(
        backstop, section_id_for(placement.term_section)
    )
    primary = next((row for row in rows if row.pk == placement.pk), rows[0])
    return _ok(
        {
            **_placement_payloads(
                primary, rows, _section_teachers(scenario_id), _programme_marks(scenario_id)
            ),
            "before": before,
            "after": after,
            "locked": kept,
            "instructor_clash_backstop": backstop,
        }
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_placement_programme_preference_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Mark the placement's section "mainly for programme" X, or for any ("").

    POST body ``{"preferred_programme": "AI2" | ""}``. The seating then puts
    X's students in this section first and others in the course's other
    sections, without ever costing a seat. A lock freezes only days and times,
    so a locked section may be marked; a section this scenario does not own (a
    global one, another scenario's) or that another scenario also places is
    marked where it is owned. Saving the same value is a no-op with no audit
    row. Returns ``{term_section_id, preferred_programme, changed}``.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    if not is_section_programme_preference_enabled():
        return _err(
            "Grouping sections by programme is not enabled.", code="FEATURE_DISABLED", status=409
        )
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        placement = SectionPlacement.objects.select_related("board__scenario", "term_section").get(
            pk=placement_id
        )
    except SectionPlacement.DoesNotExist:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    scenario = placement.board.scenario
    if scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
    section = placement.term_section
    if section.scenario_id != scenario.id:
        return _err(
            "This section belongs to another scenario or to the registrar; mark it there.",
            code="SECTION_NOT_SCENARIO_OWNED",
            status=409,
        )
    if section.id in external_shared_section_ids(scenario.id):
        return _err(
            "This section is also placed by another scenario.",
            code="PLACEMENT_EXTERNALLY_OWNED",
            status=409,
        )
    raw = payload.get("preferred_programme", "")
    allowed = allowed_programmes(scenario)
    programme = normalise_programme(raw) if isinstance(raw, str) else None
    if programme is None or (programme and programme not in allowed):
        return _err(
            "Choose one of this scenario's programmes, or Any.",
            code="INVALID_PROGRAMME",
            status=400,
            details={"allowed": allowed},
        )
    with transaction.atomic():
        row = TermSection.objects.select_for_update().get(pk=section.pk)
        before = row.preferred_programme
        if before == programme:
            return _ok(
                {"term_section_id": row.id, "preferred_programme": programme, "changed": False}
            )
        row.preferred_programme = programme
        row.save(update_fields=["preferred_programme"])
    log_audit_event(
        request,
        action="tw.section.programme_preference",
        status="success",
        details={
            "scenario_id": scenario.id,
            "placement_id": placement.id,
            "term_section_id": row.id,
            "course_key": row.course_key,
            "section": row.section,
            "from": before,
            "to": programme,
        },
    )
    return _ok({"term_section_id": row.id, "preferred_programme": programme, "changed": True})


_MAX_ID = 2**63 - 1  # a database id fits a signed 64-bit column


def _id_field(payload: dict[str, object], name: str) -> int | None:
    """A positive whole id from a JSON body (a number or ASCII digits), else
    None. ``str.isdigit`` alone also passes characters ``int`` refuses (``²``)
    and lengths past Python's int-parsing limit: a 500 instead of a 400."""
    value = payload.get(name)
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not (text.isascii() and text.isdigit()) or len(text) > 19:
            return None
        value = int(text)
    if isinstance(value, int) and 0 < value <= _MAX_ID:
        return value
    return None


def _required_id(payload: dict[str, object], name: str) -> int:
    """``_id_field`` of an id a placement cannot do without, else ``ImpossibleValue``."""
    value = _id_field(payload, name)
    if value is None:
        raise not_an_id(name, payload.get(name))
    return value


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_section_capacity_view(request: HttpRequest) -> JsonResponse:
    """Set the most students seating puts in ONE section, or back to the
    course's own number.

    POST body ``{"term_section_id": 12, "max_students": 30 | null}`` (1 to
    500; null = the course default). A real edit: seating reads it, so the
    page reads its quality again. A published scenario, a section another
    scenario also places and one this scenario does not own are refused.
    Saving the number it already has is a no-op with no audit row. Returns
    ``{term_section_id, max_students, max_students_source, course_max_students,
    changed}``.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    section_id = _id_field(payload, "term_section_id")
    if section_id is None or "max_students" not in payload:
        return _err(
            "term_section_id and max_students are required.", code="INVALID_INPUT", status=400
        )
    section = TermSection.objects.select_related("scenario").filter(pk=section_id).first()
    if section is None:
        return _err("Section not found", code="NOT_FOUND", status=404)
    scenario = section.scenario
    if scenario is None:
        return _err(
            "This section belongs to the registrar; cap it in a scenario that owns it.",
            code="SECTION_NOT_SCENARIO_OWNED",
            status=409,
        )
    if scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
    if section.id in external_shared_section_ids(scenario.id):
        return _err(
            "This section is also placed by another scenario.",
            code="PLACEMENT_EXTERNALLY_OWNED",
            status=409,
        )
    course_key, label = section_capacity_key(section)
    try:
        before, after = set_section_capacity(scenario, course_key, label, payload["max_students"])
    except ValueError:
        return _err(
            "Max students must be a whole number from 1 to 500, or empty for the course default.",
            code="INVALID_MAX_STUDENTS",
            status=400,
            details={"min": MIN_STUDENTS, "max": MAX_STUDENTS},
        )
    if before != after:
        log_audit_event(
            request,
            action="tw.section.capacity",
            status="success",
            details={
                "scenario_id": scenario.id,
                "term_section_id": section.id,
                "course_key": course_key,
                "section": label,
                "from": before,
                "to": after,
            },
        )
    course = course_max_students(scenario.id).get(course_key, DEFAULT_COURSE_MAX)
    return _ok(
        {
            "term_section_id": section.id,
            "max_students": course if after is None else after,
            "max_students_source": "course" if after is None else "section",
            "course_max_students": course,
            "changed": before != after,
        }
    )


@login_required(login_url="login")
@require_GET
@_one_teacher_request
def tw_section_teachers_view(request: HttpRequest, placement_id: int) -> JsonResponse:
    """Who may teach the section of this class: ``{term_section_id, teacher_id, name,
    chosen_by, teachers: [{id, name, name_ar, named, busy, away}]}``, those named for its
    course first. ``chosen_by`` is the department (``{name, name_ar}``) whose choice it is
    when the person can only choose among those it has named, else null. Only in a
    timetable that keeps its teachers (``timetable_teacher_change``).
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    placed = (
        SectionPlacement.objects.select_related("term_section__scenario")
        .filter(pk=placement_id)
        .first()
    )
    if placed is None:
        return _err("Placement not found", code="NOT_FOUND", status=404)
    try:
        return _ok(
            teacher_choices(
                placed.term_section, may_name=functools.partial(names_teachers, request)
            )
        )
    except TeacherChangeRefused as refused:
        return _err(str(refused), code=refused.code, status=refused.status)


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_section_teacher_view(request: HttpRequest) -> JsonResponse:
    """Another teacher for ONE section of a timetable that keeps its teachers, a
    published one too (``timetable_teacher_change``).

    POST body ``{"term_section_id": 12, "teacher_id": 7 | null, "seen": 5 | null}``:
    null = still to be decided, ``seen`` the teacher the person saw when they chose.
    Returns ``{term_section_id, teacher_id, before, back, changed}``; ``back`` in place
    of ``teacher_id`` takes that change back, with exactly what was there before it.
    Saving the teacher it already has is a no-op with no audit row.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    section_id = _id_field(payload, "term_section_id")
    back = payload.get("back", "")
    asked = ("seen",) if back else ("teacher_id", "seen")
    people = {name: _id_field(payload, name) for name in asked}
    if (
        section_id is None
        or not isinstance(back, str)
        or any(
            name not in payload or (one is None and payload[name] is not None)
            for name, one in people.items()
        )
    ):
        return _err(
            "term_section_id, seen and teacher_id (or back) are required.",
            code="INVALID_INPUT",
            status=400,
        )
    section = TermSection.objects.select_related("scenario").filter(pk=section_id).first()
    if section is None:
        return _err("Section not found", code="NOT_FOUND", status=404)
    try:
        if back:
            change = take_back(section, back, seen=people["seen"])
        else:
            change = change_teacher(
                section,
                people["teacher_id"],
                seen=people["seen"],
                may_name=functools.partial(names_teachers, request),
            )
    except TeacherChangeRefused as refused:
        return _err(str(refused), code=refused.code, status=refused.status)
    if change.changed:
        # Nobody of the list, but names all the same: the record says which.
        names = {"from_name": change.before.name, "to_name": change.after.name}
        log_audit_event(
            request,
            action="tw.section.teacher",
            status="success",
            details={
                "scenario_id": section.scenario_id,
                "term_section_id": section.id,
                "course_key": section.course_key,
                "section": section.section,
                "from": change.before.teacher,
                "to": change.after.teacher,
                **{what: name for what, name in names.items() if name},
            },
        )
    return _ok(
        {
            "term_section_id": section.id,
            "teacher_id": change.after.teacher,
            "before": change.before.teacher,
            "back": change.back,
            "changed": change.changed,
        }
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_section_lane_view(request: HttpRequest) -> JsonResponse:
    """Put a section in a programme lane of one board by hand, or back to
    automatic.

    POST body ``{"board_id": 5, "term_section_id": 12, "lane": "AI2" | "SHARED" | ""}``.
    Display only (programme lanes, owner 2026-12-01): the timetable, the
    seating and every score stay as they are, so nothing needs reading again.
    Any section the board shows may be put in a lane, a time-locked one or one
    another scenario also places included: a lane changes nothing about it.
    Saving the lane it already has is a no-op with no audit row. Returns
    ``{board_id, term_section_id, course_key, section, lane, before, changed}``.
    """
    from core.services.timetable_board_arrangement import (
        allowed_lanes,
        section_key,
        set_section_lane,
    )

    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    board_id = _id_field(payload, "board_id")
    section_id = _id_field(payload, "term_section_id")
    if board_id is None or section_id is None:
        return _err("board_id and term_section_id are required.", code="INVALID_INPUT", status=400)
    board = DeliveryBoard.objects.select_related("scenario").filter(pk=board_id).first()
    if board is None:
        return _err("Board not found", code="NOT_FOUND", status=404)
    if board.scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
    placement = (
        SectionPlacement.objects.select_related("term_section")
        .filter(board=board, term_section_id=section_id)
        .first()
    )
    if placement is None:
        return _err("This section is not on this board.", code="SECTION_NOT_ON_BOARD", status=404)
    section = placement.term_section
    try:
        change = set_section_lane(board, section, payload.get("lane", ""))
    except ValueError:
        return _err(
            "Choose one of this scenario's programmes, Shared, or automatic.",
            code="INVALID_LANE",
            status=400,
            details={"allowed": allowed_lanes(board.scenario)},
        )
    course_key, label = section_key(section)
    if change.changed:
        log_audit_event(
            request,
            action="tw.board.section_lane",
            status="success",
            details={
                "scenario_id": board.scenario_id,
                "board_id": board.id,
                "term_section_id": section.id,
                "course_key": course_key,
                "section": label,
                "from": change.before,
                "to": change.after,
                "group_before": change.group_before,
            },
        )
    return _ok(
        {
            "board_id": board.id,
            "term_section_id": section.id,
            "course_key": course_key,
            "section": label,
            "lane": change.after,
            "before": change.before,
            "changed": change.changed,
            "group_before": change.group_before,
        }
    )


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_section_group_view(request: HttpRequest) -> JsonResponse:
    """Pin sections to groups inside their programme lane on one board, or
    give them back to the lane's own packing, in one write.

    POST body ``{"board_id": 5, "assignments": [{"term_section_id": 12,
    "group": 2 | null}, ...]}`` (1 = G1; up to 200 sections, each once). Display
    only (programme lanes, PR 3): nothing else changes and nothing needs
    reading again. All the assignments are saved or none; a group a section
    already has is a no-op for it; one audit row per call that changed
    anything. Returns ``{board_id, changes: [{term_section_id, before, after,
    changed}]}``.
    """
    from core.services.timetable_board_arrangement import set_section_groups

    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    board_id = _id_field(payload, "board_id")
    raw = payload.get("assignments")
    pairs = (
        [
            (_id_field(item, "term_section_id"), item.get("group"))
            if isinstance(item, dict)
            else (None, None)
            for item in raw
        ]
        if isinstance(raw, list) and 0 < len(raw) <= 200
        else []
    )
    ids = [section_id for section_id, _group in pairs]
    if board_id is None or not pairs or None in ids or len(set(ids)) != len(ids):
        return _err(
            "board_id and one to 200 assignments, each a distinct term_section_id, are required.",
            code="INVALID_INPUT",
            status=400,
        )
    board = DeliveryBoard.objects.select_related("scenario").filter(pk=board_id).first()
    if board is None:
        return _err("Board not found", code="NOT_FOUND", status=404)
    if board.scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
    sections = {
        placement.term_section_id: placement.term_section
        for placement in SectionPlacement.objects.select_related("term_section").filter(
            board=board, term_section_id__in=ids
        )
    }
    if len(sections) != len(ids):
        return _err("A section is not on this board.", code="SECTION_NOT_ON_BOARD", status=404)
    try:
        changes = set_section_groups(board, [(sections[i], group) for i, group in pairs])
    except ValueError:
        return _err(
            "Choose a group from 1 to 30, or the lane's own packing.",
            code="INVALID_GROUP",
            status=400,
        )
    rows = [
        {
            "term_section_id": c.term_section_id,
            "before": c.before,
            "after": c.after,
            "changed": c.changed,
        }
        for c in changes
    ]
    if any(c.changed for c in changes):
        log_audit_event(
            request,
            action="tw.board.section_group",
            status="success",
            details={"scenario_id": board.scenario_id, "board_id": board.id, "changes": rows},
        )
    return _ok({"board_id": board.id, "changes": rows})


@login_required(login_url="login")
@require_POST
@guard_manual_scenario_write
def tw_blocked_slots_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Block or unblock cells in the scenario's blocked-slots list.

    Blocked slots are institutionally reserved cells the planner must never use
    — enforced by construction across every placement stage, and a publish
    blocker if a placement still occupies one. POST body, one of:

    * ``{day, start}``: toggle that one cell — added if absent, removed if
      present. ``blocked`` answers whether the cell is now blocked, and
      ``occupied`` counts the scenario's meetings in it (on every board), as a
      scope's answer does. Only a cell a board can have is added.
    * ``{scope: "day", day, blocked?}``: a whole teaching day, written as one
      cell per column start of the scenario (:func:`_scenario_column_starts`).
    * ``{scope: "period", start, blocked?}``: one column start on every
      teaching day (``GRID_DAYS``); ``start`` must be a column start.

    See :func:`_block_scope` for the two scopes. Returns the updated
    ``blocked_slots`` list.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny

    try:
        scenario = TimetableScenario.objects.get(pk=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    if scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)

    payload, err = _safe_json(request)
    if err:
        return err

    if payload.get("scope") is not None:
        return _block_scope(scenario_id, payload)

    day = str(payload.get("day", "")).strip()
    start = str(payload.get("start", "")).strip()
    if not day or not start:
        return _err("day and start are required", code="VALIDATION", status=400)

    key = (day, start)
    with transaction.atomic():
        # Locked: a whole-day or whole-period write must not interleave with this one.
        scenario = TimetableScenario.objects.select_for_update().get(pk=scenario_id)
        if scenario.status == "published":
            return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
        blocked = list(scenario.blocked_slots or [])
        already = any((bs.get("day"), bs.get("start")) == key for bs in blocked)
        if already:
            blocked = [bs for bs in blocked if (bs.get("day"), bs.get("start")) != key]
            now_blocked = False
        else:
            try:
                check_blocked_cell(day, start, _scenario_column_starts(scenario))
            except ImpossibleValue as exc:
                return _err(str(exc), code="VALIDATION", status=400)
            blocked.append({"day": day, "start": start})
            now_blocked = True

        scenario.blocked_slots = blocked
        scenario.save(update_fields=["blocked_slots", "updated_at"])
    occupied = _classes_in_cells(scenario, {key})
    return _ok(
        {
            "scenario_id": scenario_id,
            "day": day,
            "start": start,
            "blocked": now_blocked,
            "occupied": occupied,
            "blocked_slots": blocked,
        }
    )


def _classes_in_cells(scenario: TimetableScenario, cells: set[tuple[str, str]]) -> int:
    """How many of the scenario's meetings are in these ``(day, column start)`` cells.

    A block never moves a meeting: the board and publish checks flag each one in a
    blocked cell, and the page says how many there are.
    """
    columns = Columns.of(scenario)
    return sum(
        (row.day, columns.times(row)[0]) in cells
        for row in SectionPlacement.objects.filter(board__scenario=scenario)
    )


def _scenario_column_starts(scenario: TimetableScenario) -> list[str]:
    """Every column start of the scenario, lecture columns first, once each.

    Raw strings, as the engines key a blocked cell (``blocked_slot_keys``).
    Every lecture and lab column counts, the online windows (``online_only``)
    and the policy columns (``policy_only``) included, so a whole day blocked
    with them leaves no start an automatic placer could still use that day.
    """
    starts: list[str] = []
    for slot in [*effective_lecture_slots(scenario), *effective_lab_slots(scenario)]:
        start = slot.get("start")
        if isinstance(start, str) and start and start not in starts:
            starts.append(start)
    return starts


def _block_scope(scenario_id: int, payload: dict) -> JsonResponse:
    """Block or unblock a whole day or a whole period of a scenario.

    A scope is written as cells, exactly the ``{day, start}`` entries a cell
    click writes, so the engines, the board check and the publish check need
    nothing new. ``blocked`` (true or false) says whether to block or unblock;
    without it a scope blocked in full is unblocked and any other is blocked in
    full. Unblocking removes every blocked cell of the day (or at the period's
    start): the ones blocked one by one, and one at a start no column has any
    more (the columns were edited after it was blocked), which no board draws
    and so no click could clear. ``occupied`` counts the scenario's meetings
    in the scope's cells: a block never moves a meeting, and the board and
    publish checks flag each one while its cell is blocked.
    """
    scope = payload.get("scope")
    if scope not in ("day", "period"):
        return _err("scope must be day or period", code="VALIDATION", status=400)
    want = payload.get("blocked")
    if want is not None and not isinstance(want, bool):
        return _err("blocked must be true or false", code="VALIDATION", status=400)

    with transaction.atomic():
        scenario = TimetableScenario.objects.select_for_update().get(pk=scenario_id)
        if scenario.status == "published":
            return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
        starts = _scenario_column_starts(scenario)
        if scope == "day":
            day = str(payload.get("day", "")).strip()
            if day not in GRID_DAYS:
                return _err(
                    f"day must be one of {', '.join(GRID_DAYS)}", code="VALIDATION", status=400
                )
            cells = [(day, start) for start in starts]
            where = {"day": day}
        else:
            start = str(payload.get("start", "")).strip()
            if start not in starts:
                return _err(
                    "start must be a column start of this scenario",
                    code="VALIDATION",
                    status=400,
                )
            cells = [(grid_day, start) for grid_day in GRID_DAYS]
            where = {"start": start}
        if not cells:
            return _err("This scenario has no columns to block", code="VALIDATION", status=400)

        targets = set(cells)
        current = list(scenario.blocked_slots or [])
        held = {(row.get("day"), row.get("start")) for row in current if isinstance(row, dict)}
        if want is None:
            want = not targets <= held
        if want:
            added = [{"day": d, "start": s} for d, s in cells if (d, s) not in held]
            blocked = current + added
            changed = len(added)
        else:
            ((field, value),) = where.items()
            blocked = [
                row for row in current if not (isinstance(row, dict) and row.get(field) == value)
            ]
            changed = len(current) - len(blocked)
        if changed:
            scenario.blocked_slots = blocked
            scenario.save(update_fields=["blocked_slots", "updated_at"])

    occupied = _classes_in_cells(scenario, targets)
    return _ok(
        {
            "scenario_id": scenario_id,
            "scope": scope,
            **where,
            "blocked": want,
            "cells": [{"day": d, "start": s} for d, s in cells],
            "changed": changed,
            "occupied": occupied,
            "blocked_slots": blocked,
        }
    )


# ── Slot Template Endpoints ──────────────────────────────────────


def _template_row(tpl: TimeSlotTemplate, request: HttpRequest, names: dict[str, str]) -> dict:
    return {
        "id": tpl.id,
        "name": tpl.name,
        "slots": tpl.slots,
        "lab_slots": tpl.lab_slots,
        "is_default": tpl.is_default,
        "revision": tpl.revision,
        "created_by": names.get(tpl.created_by, tpl.created_by),
        "can_edit": may_change_times(request.user, tpl),
        "created_at": tpl.created_at.isoformat() if tpl.created_at else "",
    }


def _template_answer(
    tpl: TimeSlotTemplate, request: HttpRequest, status: int = 200
) -> JsonResponse:
    row = _template_row(tpl, request, names_of_savers([tpl]))
    return _ok({"template": row}, status=status)


def _template_values(
    payload: dict[str, object], *, but: int | None = None
) -> tuple[dict[str, object], JsonResponse | None]:
    """The name and both lists of a save, or the answer that refuses them.

    The lists are held to what Generate accepts (``_generate_slot_lists``): what is
    saved here must be usable there, the online windows in their place included.
    """
    name, problem = clean_times_name(payload.get("name"), but=but)
    if problem:
        return {}, _err(problem.message, code=problem.code, status=problem.status)
    if not isinstance(payload.get("slots"), list) or not payload["slots"]:
        return {}, _err("slots must name a column", code="VALIDATION_SLOTS", status=400)
    lists, errors, dropped = _generate_slot_lists(
        {"slot_config": payload["slots"], "lab_slot_config": payload.get("lab_slots")}
    )
    if errors:
        return {}, _err(
            "Some time slots are not valid",
            code="VALIDATION_SLOTS",
            status=400,
            details={"errors": [error.as_dict() for error in errors]},
        )
    if dropped:
        return {}, _err(
            "Flagged default columns (online windows, policy columns) must stay as they are",
            code="SLOT_FLAGS_DROPPED",
            status=400,
            details={"dropped_flags": dropped},
        )
    # The fixed windows alone hold no class: a list of nothing else leaves none a place.
    for list_name in ("slot_config", "lab_slot_config"):
        columns = lists.get(list_name, [])
        if columns and all(one.get("online_only") or one.get("policy_only") for one in columns):
            return {}, _err("slots must name a column", code="VALIDATION_SLOTS", status=400)
    return {
        "name": name,
        "slots": lists["slot_config"],
        "lab_slots": lists.get("lab_slot_config", []),
    }, None


def _name_taken() -> JsonResponse:
    return _err("Another saved list has this name", code="NAME_TAKEN", status=409)


@login_required(login_url="login")
@require_GET
def tw_slot_templates_list_view(request: HttpRequest) -> JsonResponse:
    """The saved class times, by name, with what this person may change."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    templates = list(TimeSlotTemplate.objects.order_by(Lower("name"), "id"))
    names = names_of_savers(templates)
    lectures, labs = default_generate_slots()
    return _ok(
        {
            "templates": [_template_row(tpl, request, names) for tpl in templates],
            "defaults": {"slot_config": lectures, "lab_slot_config": labs},
        }
    )


@login_required(login_url="login")
@require_POST
def tw_slot_template_create_view(request: HttpRequest) -> JsonResponse:
    """Save class times under a new name.

    Accepts ``name``, ``slots`` (lecture columns), optional ``lab_slots`` (left out:
    the default ones) and optional ``is_default``, which changes every new draft and
    so needs the college's settings.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    values, refused = _template_values(payload)
    if refused:
        return refused
    is_default = payload.get("is_default") is True
    if is_default and not may_set_default_times(request.user):
        return _err(
            "Only the college's settings change the default times", code="ROLE_REQUIRED", status=403
        )
    if TimeSlotTemplate.objects.count() >= MAX_SAVED_TIMES:
        return _err("Too many saved lists", code="TOO_MANY_SAVED", status=409)
    try:
        with transaction.atomic():
            if is_default:
                TimeSlotTemplate.objects.filter(is_default=True).update(is_default=False)
            tpl = TimeSlotTemplate.objects.create(
                **values, is_default=is_default, created_by=request.user.username
            )
    except IntegrityError:
        return _name_taken()
    _log_template(request, "create", tpl)
    return _template_answer(tpl, request, status=201)


def _log_template(request: HttpRequest, what: str, tpl: TimeSlotTemplate) -> None:
    log_audit_event(
        request,
        action=f"tw.slot_template.{what}",
        status="success",
        details={
            "template_id": tpl.id,
            "name": tpl.name,
            "slot_count": len(tpl.slots),
            "lab_slot_count": len(tpl.lab_slots),
        },
    )


def _template_to_change(
    request: HttpRequest, template_id: int, payload: dict[str, object]
) -> TimeSlotTemplate | JsonResponse:
    """The saved list a change names, or why this person cannot change it now."""
    tpl = TimeSlotTemplate.objects.select_for_update().filter(id=template_id).first()
    if tpl is None:
        return _err("Saved times not found", code="TEMPLATE_NOT_FOUND", status=404)
    if not may_change_times(request.user, tpl):
        return _err(
            "Only the person who saved these times may change them", code="NOT_YOURS", status=403
        )
    if payload.get("revision") != tpl.revision:
        return _err(
            "These times were changed since you opened them", code="TEMPLATE_CHANGED", status=409
        )
    return tpl


@login_required(login_url="login")
@require_POST
def tw_slot_template_update_view(request: HttpRequest, template_id: int) -> JsonResponse:
    """Save a list over itself: ``name``, ``slots``, ``lab_slots`` and the ``revision`` read.

    Timetables generated with it keep the columns they were given.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    try:
        with transaction.atomic():
            tpl = _template_to_change(request, template_id, payload)
            if isinstance(tpl, JsonResponse):
                return tpl
            values, refused = _template_values(payload, but=tpl.id)
            if refused:
                return refused
            for field, value in values.items():
                setattr(tpl, field, value)
            tpl.revision += 1
            tpl.save(update_fields=[*values, "revision"])
    except IntegrityError:
        return _name_taken()
    _log_template(request, "update", tpl)
    return _template_answer(tpl, request)


@login_required(login_url="login")
@require_POST
def tw_slot_template_delete_view(request: HttpRequest, template_id: int) -> JsonResponse:
    """Delete a saved list. Timetables generated with it stay as they are."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    payload, err = _safe_json(request)
    if err:
        return err
    with transaction.atomic():
        tpl = _template_to_change(request, template_id, payload)
        if isinstance(tpl, JsonResponse):
            return tpl
        tpl.delete()
    tpl.id = template_id
    _log_template(request, "delete", tpl)
    return _ok({"deleted": template_id})


# ── V2 Optimiser ────────────────────────────────────────────────


@login_required(login_url="login")
@require_POST
def tw_optimise_v2_view(request: HttpRequest, scenario_id: int) -> JsonResponse:
    """Run the v2 optimisation pipeline on an existing scenario.

    POST body (all optional):
        mode: str              — "current" (improve existing board) or
                                 "full" (regenerate from scratch). Default "current".
        strategies: list[str]  — strategies for "full" mode. Default all.
        run_local_search: bool — run local search. Default true.
        max_iterations: int    — local search iterations. Default 50.
        run_chain_search: bool — run chain-2 search. Default true.
        run_cpsat_polish: bool — run CP-SAT polisher. Default true.
        cpsat_time_limit: int  — CP-SAT time budget (seconds). Default 60.
    """
    deny = _require_general_advisor(request)
    if deny:
        return deny

    try:
        scenario = TimetableScenario.objects.get(pk=scenario_id)
    except TimetableScenario.DoesNotExist:
        return _err("Scenario not found", code="NOT_FOUND", status=404)

    if scenario.status == "published":
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
    busy = reject_active_planner_job(scenario_id)
    if busy is not None:
        return busy

    payload, err = _safe_json(request)
    if err:
        return err
    try:
        seed = parse_run_seed(payload.get("seed"))
    except ValueError as exc:
        return _err(str(exc), code="VALIDATION_SEED", status=400)

    mode = payload.get("mode", "current")
    seed = resolve_run_seed(seed)

    # WS-E — opt-in async dispatch. When ``async_run`` is set, the slow V2
    # pipeline is queued on the planner job runner (off the request thread, so
    # gunicorn's 120s timeout can't SIGKILL it mid-run) and a 202 + job id is
    # returned for the existing PR8 job-poll UI.
    #
    # The flag check is NOT belt-and-braces. Every /planner-jobs/ endpoint
    # (status, result, cancel) returns 404 when the flag is off, so accepting
    # async_run in that state would hand the client a job_id it can never poll
    # — while the job still runs and still PERSISTS. The client would report a
    # failure for a run that actually mutated the board. Falling through to the
    # sync path instead means no job_id comes back, which is exactly the signal
    # both front-ends already treat as "async unavailable → run synchronously".
    from core.services.planner_job_runner import is_async_planner_enabled

    if payload.get("async_run") and is_async_planner_enabled():
        from core.models import PlannerJob
        from core.services.planner_job_runner import dispatch_planner_job, submit_planner_job

        job_mode = (
            PlannerJob.MODE_OPTIMISE_V2_FULL
            if mode == "full"
            else PlannerJob.MODE_OPTIMISE_V2_CURRENT
        )
        # Carry the per-request tuning so the async job reproduces the same
        # rebuild the sync path would have (the runner replays these).
        job_params = {
            "seed": seed,
            "strategies": payload.get("strategies") or None,
            "max_iterations": payload.get("max_iterations", 50),
            "run_chain_search": payload.get("run_chain_search", True),
            "run_cpsat_polish": payload.get("run_cpsat_polish", True),
            "cpsat_time_limit": payload.get("cpsat_time_limit", 60),
            "max_chain_iterations": payload.get("max_chain_iterations", 10),
        }
        try:
            job_id = submit_planner_job(
                scenario_id=scenario_id, mode=job_mode, user=request.user, params=job_params
            )
        except ScenarioPlannerBusy as exc:
            return scenario_busy_response(exc.job)
        except ScenarioPublished:
            return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)
        dispatch_planner_job(job_id)
        return _ok({"job_id": str(job_id), "mode": mode, "async": True, "seed": seed}, status=202)

    # Synchronous clients still receive the existing result envelope, while
    # using the same durable ownership as background jobs. The async feature
    # flag controls dispatch/polling only, never this scenario write lease.
    from core.models import PlannerJob
    from core.services.planner_job_runner import run_planner_job_synchronously

    try:
        result = run_planner_job_synchronously(
            scenario_id=scenario_id,
            mode=PlannerJob.MODE_OPTIMISE_V2_FULL
            if mode == "full"
            else PlannerJob.MODE_OPTIMISE_V2_CURRENT,
            user=request.user,
            params={
                "seed": seed,
                "strategies": payload.get("strategies") or None,
                "max_iterations": payload.get("max_iterations", 50),
                "run_chain_search": payload.get("run_chain_search", True),
                "run_cpsat_polish": payload.get("run_cpsat_polish", True),
                "cpsat_time_limit": payload.get("cpsat_time_limit", 60),
                "max_chain_iterations": payload.get("max_chain_iterations", 10),
            },
        )
    except SolverBusy as busy:
        return _solver_busy_response(busy)
    except ScenarioPlannerBusy as exc:
        return scenario_busy_response(exc.job)
    except ScenarioPublished:
        return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=400)

    if "error" in result:
        # Internal optimiser exception → 500; no-data (no candidates / no
        # profiles) → 400 — preserving the prior status-code contract.
        is_internal = str(result["error"]).startswith("Optimiser error")
        return _err(
            result["error"],
            details={"seed": result.get("seed", seed)},
            code="OPTIMISER_ERROR" if is_internal else "OPTIMISER_NO_DATA",
            status=500 if is_internal else 400,
        )

    return _ok({"optimisation": result})
