"""
core/section_plan_views.py
Next Semester Section Planning — page view + API endpoints.

Endpoints:
    GET  section_plan_page          – render the section planning page
    POST section_plan_generate_view – compute section demand from recommendations
    POST section_plan_export_view   – download section plan as styled .xlsx
    POST section_plan_export_rosters_view – download the students behind the plan
    GET  section_plan_meeting_patterns_view – a programme's weekly meetings, per course
    POST section_plan_save_meeting_patterns_view – preview, then save, those votes
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.authz import role_required, throttle
from core.services.academic_settings import load_defaults
from core.services.access.catalogue import SECTIONS_EDIT, SECTIONS_VIEW
from core.services.access.gate import passed, refuse
from core.services.access.guards import check_pairs
from core.services.access.refusals import is_arabic, why_not
from core.services.access.resolver import (
    ANY_PROGRAMME,
    SIDES,
    Access,
    access_of,
    enabled,
    pairs_of,
)
from core.services.access.targets import Place, codes_of
from core.services.audit import audit_actor
from core.services.programme_meeting_pattern_editor import (
    EditorActor,
    PatternRequestError,
    meeting_pattern_rows,
    save_meeting_patterns,
)
from core.services.programme_meeting_patterns import programme_pattern_label
from core.services.rbac import ROLE_GENERAL_ADVISOR, get_user_role
from core.services.section_home_plan import students_a_section
from core.services.section_limits import SOURCE_SECTION_PLANNING, LimitSaveContext, save_limits
from core.services.section_plan_pipeline import (
    OFF_TIMETABLE,
    PLANNING_SECTIONS,
    not_planned_note,
    plan_all_programmes,
    plan_programme,
    plan_programmes,
    standing_text,
)
from core.services.section_planning import (
    DEFAULT_MAX_EXTERNAL,
    DEFAULT_MAX_LOCAL_4CR,
    DEFAULT_MAX_LOCAL_OTHER,
    LOCAL_DEPARTMENTS,
    Sizes,
    compute_plan_summary,
    get_all_courses_with_defaults,
)
from core.services.section_roster_export import export_course_rosters_xlsx
from core.services.student_helpers import normalize_code
from core.services.temp_files import read_and_remove, save_to_temp
from core.sidebar_context import get_sidebar_context

logger = logging.getLogger(__name__)


def _format_export_course_name(row: dict, course_names: dict[str, str]) -> str:
    """Return the display name written into the XLSX export."""
    code = normalize_code(str(row.get("course_code", "")))
    course_name = str(row.get("course_name") or course_names.get(code, "") or "")
    programs = [str(program) for program in row.get("programs", []) if str(program).strip()]
    if programs:
        program_label = ", ".join(programs)
        return f"{program_label} - {course_name}" if course_name else program_label
    return course_name


#: How a plan names its section, in the export (the page has its own words).
SECTION_LABELS = {"M": "Male (M)", "F": "Female (F)"}


def _filename_part(text: str) -> str:
    """A programme code as it may stand in a download's file name."""
    return re.sub(r"[^A-Za-z0-9]+", "-", str(text)).strip("-") or "programme"


def _require_general_advisor(request: HttpRequest) -> JsonResponse | None:
    """Guard: returns a 403 JsonResponse if user is below GENERAL_ADVISOR, else None."""
    from core.services.rbac import ROLE_SUPER_ADMIN

    if enabled():
        if passed(request):
            return None
        return JsonResponse({"error": "Your roles do not include this."}, status=403)
    role = get_user_role(request.user)
    if role not in {ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN}:
        return JsonResponse({"error": "General Advisor access required"}, status=403)
    return None


def _codes_named(programs: object) -> list[str]:
    """The programmes a body names, as text; the save itself judges their form."""
    return [str(p) for p in programs] if isinstance(programs, list) else []


def _refuse_save(request: HttpRequest, body: object, *, by_side: bool) -> HttpResponse | None:
    """Each programme takes a role for the side a change names (``by_side``, a seat limit), or
    for both where it holds for men and women alike, as weekly meetings do; "every programme
    that teaches it" is the college's."""
    if not enabled():
        return None
    asked = body if isinstance(body, dict) else {}
    programmes = _codes_named(asked.get("programs")) or [ANY_PROGRAMME]
    changes = asked.get("changes")
    rows = [row for row in changes if isinstance(row, dict)] if isinstance(changes, list) else []
    places = set()
    for row in rows or [{}]:
        side = row.get("side") if by_side else ""
        for code in [ANY_PROGRAMME] if row.get("all_programmes") else programmes:
            places.add((code, side if side in PLANNING_SECTIONS else ""))
    for code, side in sorted(places):
        pairs = pairs_of([code], side)
        if denied := check_pairs(request, SECTIONS_EDIT, pairs, thing="section_plan"):
            return denied
    return None


def _wrong_section(section: str) -> JsonResponse | None:
    """Refuse a request that does not name its section; None when it is M or F."""
    if section in PLANNING_SECTIONS:
        return None
    code, error = "section_invalid", "section must be M (male) or F (female)."
    if not section:
        code, error = "section_required", "Choose the section to plan: M (male) or F (female)."
    return JsonResponse({"ok": False, "code": code, "error": error}, status=400)


def _parse_payload(request: HttpRequest) -> tuple[dict | None, JsonResponse | None]:
    """Parse JSON body and extract validated parameters.

    Returns (params_dict, None) on success or (None, error_response) on failure.
    """
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, JsonResponse(
            {"ok": False, "code": "invalid_json", "error": "Invalid JSON"}, status=400
        )

    try:
        year = int(body.get("year", 0))
        semester = int(body.get("semester", 0))
    except (ValueError, TypeError):
        return None, JsonResponse(
            {"ok": False, "code": "invalid_term", "error": "year and semester must be integers"},
            status=400,
        )

    if not (1400 <= year <= 1600):
        return None, JsonResponse(
            {"ok": False, "code": "invalid_term", "error": "year must be between 1400 and 1600"},
            status=400,
        )
    if semester not in (1, 2, 3):
        return None, JsonResponse(
            {"ok": False, "code": "invalid_term", "error": "semester must be 1, 2, or 3"},
            status=400,
        )

    # One section per plan: the department never plans M and F together.
    raw_section = body.get("section")
    section = "" if raw_section is None else str(raw_section).strip().upper()
    if wrong := _wrong_section(section):
        return None, wrong

    # Support comma-separated programs  e.g. "AI,DS" → ["AI", "DS"]
    program_raw = str(body.get("program", "")).strip()
    if program_raw and "," in program_raw:
        # Each programme once: a repeated code would count its students twice.
        listed = list(dict.fromkeys(p.strip() for p in program_raw.split(",") if p.strip()))
        program: str | list[str] | None = (
            listed if len(listed) > 1 else (listed[0] if listed else None)
        )
    else:
        program = program_raw or None

    try:
        max_local_4cr = int(body.get("max_local_4cr", DEFAULT_MAX_LOCAL_4CR))
        max_local_other = int(body.get("max_local_other", DEFAULT_MAX_LOCAL_OTHER))
        max_external = int(body.get("max_external", DEFAULT_MAX_EXTERNAL))
    except (ValueError, TypeError):
        return None, JsonResponse(
            {"ok": False, "code": "invalid_capacity", "error": "Capacity limits must be integers"},
            status=400,
        )

    # Clamp to reasonable range
    max_local_4cr = max(5, min(max_local_4cr, 200))
    max_local_other = max(5, min(max_local_other, 200))
    max_external = max(5, min(max_external, 200))

    # Per-course capacity overrides  { "CS101": 30, "AI201": 20, ... }
    raw_overrides = body.get("course_overrides") or {}
    course_overrides: dict[str, int] = {}
    if isinstance(raw_overrides, dict):
        for k, v in raw_overrides.items():
            try:
                val = int(v)
                if val >= 1:
                    course_overrides[normalize_code(str(k))] = min(val, 500)
            except (ValueError, TypeError):
                pass

    # Department prefix filter for export  e.g. "CS,AI"
    dept_filter_raw = str(body.get("dept_filter", "")).strip().upper()
    dept_prefixes = (
        [p.strip() for p in dept_filter_raw.split(",") if p.strip()] if dept_filter_raw else []
    )

    return {
        "year": year,
        "semester": semester,
        "section": section,
        "program": program,
        "max_local_4cr": max_local_4cr,
        "max_local_other": max_local_other,
        "max_external": max_external,
        "course_overrides": course_overrides,
        "dept_filter": dept_prefixes,
    }, None


# ── Page view ──────────────────────────────────────────────────


def _own_programmes(access: Access) -> dict[str, list[str]]:
    """What the page works on until other programmes are typed: a person's own ones of each
    side, and of both while no side is chosen (""). An empty list is every programme.

    One person can plan the men of one department and the women of another. A side on which
    they plan nobody keeps the ones of the other: the refusal is then about their own.
    """
    area = access.area(SECTIONS_VIEW)
    found = {"": sorted(access.programmes(SECTIONS_VIEW) or ())}
    for side in SIDES:
        its = sorted(code for code, one in area if one == side)
        found[side] = [] if ANY_PROGRAMME in its else its or found[""]
    return found


@login_required(login_url="login")
@require_GET
def section_plan_page(request: HttpRequest) -> HttpResponse:
    """Render the section planning page."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    defaults = load_defaults()
    ctx = {
        **get_sidebar_context(request),
        "plan_access": {
            "programmes": _own_programmes(access_of(request.user)) if enabled() else {},
            "can_edit": not enabled() or access_of(request.user).has(SECTIONS_EDIT),
            "every_programme": not enabled() or access_of(request.user).is_superuser,
        },
        "default_year": defaults["academic_year"],
        "default_term": defaults["term"],
        "local_departments": sorted(LOCAL_DEPARTMENTS),
        # The weekly-meetings panel's note names the credit hours' own pattern
        # in the engine's minutes, never the page's.
        "standard_meetings_label": programme_pattern_label("standard"),
        "standard_meetings_label_ar": programme_pattern_label("standard", arabic=True),
    }
    return render(request, "core/section_planning.html", ctx)


# ── Generate API ───────────────────────────────────────────────


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
@throttle(max_calls=3, window_seconds=120)
def section_plan_generate_view(request: HttpRequest) -> JsonResponse:
    """Compute one section's demand from batch recommendations.

    ``section`` is required: ``M`` (the male section) or ``F`` (the female
    section), trimmed and in either case. The plan is that section's alone;
    students with no recorded section are in neither plan and are counted in
    ``no_section``, those who left in ``left_students``.
    """
    params, err = _parse_payload(request)
    if err:
        return err
    assert params is not None

    try:
        body = _plan(params)
    except Exception:
        logger.exception("section_plan_generate error")
        return JsonResponse(
            {"ok": False, "code": "generate_failed", "error": "The plan could not be computed."},
            status=500,
        )
    return JsonResponse(
        {"ok": True, "year": params["year"], "semester": params["semester"], **body}
    )


def _rules(params: dict) -> Sizes:
    return Sizes(
        max_local_4cr=params["max_local_4cr"],
        max_local_other=params["max_local_other"],
        max_external=params["max_external"],
        course_overrides=params.get("course_overrides") or {},
    )


def _plan(params: dict, *, with_rosters: bool = False) -> dict:
    """The plan for the request's section and scope: one programme, several, or all.

    ``with_rosters`` carries the students behind each course's demand into the
    rows (the roster export's only extra); the page's own result never asks
    for them.
    """
    program = params["program"]
    rules = _rules(params)
    year, semester, section = params["year"], params["semester"], params["section"]
    if isinstance(program, list):
        return {
            "mode": "multi",
            **plan_programmes(
                year, semester, program, rules, section=section, with_rosters=with_rosters
            ),
        }
    if isinstance(program, str):
        return {
            "mode": "single",
            **plan_programme(
                year, semester, program, rules, section=section, with_rosters=with_rosters
            ),
        }
    return {
        "mode": "combined",
        **plan_all_programmes(year, semester, rules, section=section, with_rosters=with_rosters),
    }


# ── Courses list API (for advanced per-course settings) ───────


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def section_plan_courses_view(request: HttpRequest) -> HttpResponse:
    """Return all courses with their computed default capacities and the limits of one side.

    ``section`` names the side, M or F. Optional: max_local_4cr, max_local_other, max_external
    — so the list reflects the current global settings; year and semester
    — so the courses an elective slot stands for in that plan are in the list.
    """
    try:
        max_local_4cr = int(request.GET.get("max_local_4cr", DEFAULT_MAX_LOCAL_4CR))
        max_local_other = int(request.GET.get("max_local_other", DEFAULT_MAX_LOCAL_OTHER))
        max_external = int(request.GET.get("max_external", DEFAULT_MAX_EXTERNAL))
    except (ValueError, TypeError):
        max_local_4cr = DEFAULT_MAX_LOCAL_4CR
        max_local_other = DEFAULT_MAX_LOCAL_OTHER
        max_external = DEFAULT_MAX_EXTERNAL

    program_raw = request.GET.get("program", "").strip()
    if program_raw and "," in program_raw:
        program: str | list[str] | None = [p.strip() for p in program_raw.split(",") if p.strip()]
    else:
        program = program_raw or None
    section = request.GET.get("section", "").strip().upper()
    if wrong := _wrong_section(section):
        return wrong
    if enabled():
        access = access_of(request.user)
        held = {code for code, side in access.area(SECTIONS_VIEW) if side == section}
        if program is None and ANY_PROGRAMME not in held:
            program = sorted(held)
        place = Place(pairs_of(codes_of(program) or {ANY_PROGRAMME}, section), thing="section_plan")
        if not access.covers_each(SECTIONS_VIEW, place.pairs):
            text = why_not(access, SECTIONS_VIEW, place, arabic=is_arabic(request))
            return refuse(request, text, code="OUTSIDE_AREA", place=place)
    try:
        year: int | None = int(request.GET.get("year", ""))
        semester: int | None = int(request.GET.get("semester", ""))
    except (ValueError, TypeError):
        year = semester = None
    courses = get_all_courses_with_defaults(
        max_local_4cr,
        max_local_other,
        max_external,
        program=program,
        side=section,
        year=year,
        semester=semester,
    )
    return JsonResponse({"ok": True, "courses": courses})


# ── Save per-course seat limits (Section Planning's write path) ─


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
@throttle(max_calls=20, window_seconds=120)
def section_plan_save_limits_view(request: HttpRequest) -> HttpResponse:
    """Preview, then save, per-course seat limits for the programmes on screen.

    The request, its answers and its audit rows are ``section_limits.save_limits``'s;
    this view only reads the body and names the caller.
    """
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {"ok": False, "code": "invalid_json", "error": "Invalid JSON"}, status=400
        )
    denied = _refuse_save(request, body, by_side=True)
    if denied is not None:
        return denied
    actor, actor_role = audit_actor(request)
    result = save_limits(
        body,
        LimitSaveContext(
            actor_username=actor,
            actor_role=actor_role,
            endpoint=request.path,
            method=str(request.method),
            source=SOURCE_SECTION_PLANNING,
        ),
    )
    return JsonResponse(result.body, status=result.status)


# ── A programme's weekly meetings (its 3-credit courses) ──────


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def section_plan_meeting_patterns_view(request: HttpRequest) -> JsonResponse:
    """The weekly-meetings votes of the programmes on screen, one entry per course.

    ``?program=AI2,DS2``. Not throttled: the panel reads it when it opens, when
    the programmes change and after each save, and those reads must never use
    up the saves' allowance. The rows are
    ``programme_meeting_pattern_editor.meeting_pattern_rows``'s.
    """
    raw = request.GET.get("program", "")
    programs = [p.strip() for p in raw.split(",") if p.strip()]
    if enabled():
        own = access_of(request.user).programmes(SECTIONS_VIEW)
        programs = [p for p in programs if own is None or p.upper() in own]
    try:
        listing = meeting_pattern_rows(programs)
    except PatternRequestError as exc:
        return JsonResponse(exc.as_dict(), status=exc.status)
    return JsonResponse({"ok": True, **listing})


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
@throttle(max_calls=20, window_seconds=120)
def section_plan_save_meeting_patterns_view(request: HttpRequest) -> HttpResponse:
    """Preview, then save, the weekly-meetings votes of the programmes on screen.

    The request, its answers and its audit rows are
    ``programme_meeting_pattern_editor.save_meeting_patterns``'s; this view
    only reads the body and names the caller.
    """
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {"ok": False, "code": "invalid_json", "error": "Invalid JSON"}, status=400
        )
    denied = _refuse_save(request, body, by_side=False)
    if denied is not None:
        return denied
    actor, actor_role = audit_actor(request)
    result = save_meeting_patterns(
        body,
        actor=EditorActor(
            username=actor,
            role=actor_role,
            endpoint=request.path,
            method=str(request.method),
        ),
        source=SOURCE_SECTION_PLANNING,
    )
    return JsonResponse(result.body, status=result.status)


# ── Export XLSX API ────────────────────────────────────────────


def _kept_rows(plan: list[dict], dept_prefixes: list[str]) -> list[dict]:
    """The plan rows the department filter keeps (every row when it is empty)."""
    if not dept_prefixes:
        return plan
    return [
        entry
        for entry in plan
        if any(normalize_code(entry["course_code"]).startswith(p) for p in dept_prefixes)
    ]


def _course_name_lookup() -> dict[str, str]:
    """Normalised course code -> catalogue name, for rows whose plan has none."""
    from core.models import Course as CourseModel
    from core.models import ElectiveCourse as EC

    names: dict[str, str] = {}
    for code, desc in CourseModel.objects.values_list("course_code", "description"):
        names[normalize_code(code)] = desc or ""
    for code, name in EC.objects.values_list("course_code", "course_name"):
        ncode = normalize_code(code)
        if not names.get(ncode):
            names[ncode] = name or ""
    return names


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
@throttle(max_calls=5, window_seconds=120)
def section_plan_export_view(request: HttpRequest) -> HttpResponseBase:
    """Generate and download section plan as styled XLSX."""
    params, err = _parse_payload(request)
    if err:
        return err
    assert params is not None

    program = params["program"]
    section = params["section"]
    dept_prefixes = params.get("dept_filter", [])

    def _filter_plan(plan: list[dict]) -> list[dict]:
        return _kept_rows(plan, dept_prefixes)

    def _scoped(plan: list[dict], result: dict) -> tuple[list[dict], dict]:
        """The rows the department filter keeps, and the totals of exactly those."""
        rows = _filter_plan(plan)
        summary = {
            **compute_plan_summary(rows),
            "section": section,
            "student_count": int(result.get("student_count") or 0),
            "no_section": int(result.get("no_section") or 0),
            "left_students": int(result.get("left_students") or 0),
            "electives": result.get("electives") or {},
        }
        return rows, summary

    try:
        result = _plan(params)
        stem = f"section_plan_{params['year']}_{params['semester']}"
        if result["mode"] == "multi":
            combined, combined_summary = _scoped(result["combined_plan"], result)
            programs_data = []
            for entry in result["programs"]:
                rows, summary = _scoped(entry["plan"], entry)
                programs_data.append(
                    {"program": entry["program"], "plan": rows, "summary": summary}
                )
            path = _export_section_plan_xlsx(
                combined, combined_summary, params, mode="multi", programs_data=programs_data
            )
            filename = f"{stem}_multi_{section}.xlsx"
        else:
            rows, summary = _scoped(result["plan"], result)
            path = _export_section_plan_xlsx(rows, summary, params, mode=result["mode"])
            scope = f"_{_filename_part(program)}" if isinstance(program, str) else ""
            filename = f"{stem}{scope}_{section}.xlsx"

        return FileResponse(
            read_and_remove(path),
            as_attachment=True,
            filename=filename,
        )

    except Exception:
        logger.exception("section_plan_export error")
        return JsonResponse(
            {"ok": False, "code": "export_failed", "error": "The file could not be made."},
            status=500,
        )


# ── Export course rosters XLSX API ─────────────────────────────


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
@throttle(max_calls=5, window_seconds=120)
def section_plan_export_rosters_view(request: HttpRequest) -> HttpResponseBase:
    """Download the student roster behind the plan: who registers each course.

    The same scope, section and department filter as the plan export, so the
    two files are the same plan seen twice: the plan export counts the
    sections, this one names the students the count is made of. It assigns no
    student to a numbered section — that is the registrar's at registration.
    """
    params, err = _parse_payload(request)
    if err:
        return err
    assert params is not None

    program = params["program"]
    section = params["section"]
    dept_prefixes = params.get("dept_filter", [])

    try:
        result = _plan(params, with_rosters=True)
        plan = result["combined_plan"] if result["mode"] == "multi" else result["plan"]
        rows = _kept_rows(plan, dept_prefixes)
        path = export_course_rosters_xlsx(
            rows,
            section_label=SECTION_LABELS.get(section, section),
            year=params["year"],
            semester=params["semester"],
            dept_filter=dept_prefixes,
            no_section=int(result.get("no_section") or 0),
            left_students=int(result.get("left_students") or 0),
            course_names=_course_name_lookup(),
        )
        stem = f"section_rosters_{params['year']}_{params['semester']}"
        if result["mode"] == "multi":
            filename = f"{stem}_multi_{section}.xlsx"
        else:
            scope = f"_{_filename_part(program)}" if isinstance(program, str) else ""
            filename = f"{stem}{scope}_{section}.xlsx"
        return FileResponse(read_and_remove(path), as_attachment=True, filename=filename)
    except Exception:
        logger.exception("section_plan_export_rosters error")
        return JsonResponse(
            {"ok": False, "code": "export_failed", "error": "The file could not be made."},
            status=500,
        )


#: The Sections sheet's columns, in order: ONE section's plan, which the
#: sheet's title names. Sections, Avg/Section and Fill % are formulas of
#: Students and Max/Section, computed as the page computes them, so editing a
#: Max/Section in Excel re-sizes its row.
EXPORT_HEADERS = [
    "#",
    "Department",
    "Course",
    "Name",
    "Credits",
    "External",
    "Students",
    "Max/Section",
    "Sections",
    "Avg/Section",
    "Fill %",
    "Status",
    "Limit from",
    "Fills slot",
]
_STATUS_COLUMN = EXPORT_HEADERS.index("Status") + 1
_STATUS_TEXT = {"full": "Full", "underfilled": "Underfilled"}


def _limit_source_text(row: dict) -> str:
    """Where a row's Max/Section came from, in words."""
    source = row.get("limit_source") or "rule"
    slots = ", ".join(row.get("slots") or [])
    if source == "slot":
        return f"Slot {slots} limit" if slots else "Slot limit"
    if source == "draft":
        return "Draft (what-if)"
    if source == "programme":
        return "Programme limit"
    if source == "department":
        opened = (
            f"{its['short']} {its['sections']} × {its['max_per_section']}"
            for its in row["departments"]
            if its["sections"]
        )
        return f"By department: {', '.join(opened)}"
    return "Rule"


_DROP_REASON_TEXT = {
    "no_eligible_course": "no course the student is eligible for",
    "courses_exhausted": "its courses already fill the student's other slots",
}


def _export_section_plan_xlsx(
    plan: list[dict] | None = None,
    summary: dict | None = None,
    params: dict | None = None,
    *,
    mode: str = "single",
    programs_data: list[dict] | None = None,
) -> Path:
    """Build a styled XLSX workbook with Sections + Summary sheets.

    For mode="single" or "combined": one pair of sheets from plan/summary.
    For mode="multi": plan/summary are the pooled plan ("-All" sheets), then one
    pair per programme from programs_data.
    """
    from openpyxl import Workbook  # type: ignore[import-untyped]
    from openpyxl.styles import (  # type: ignore[import-untyped]
        Alignment,
        Border,
        Font,
        PatternFill,
        Side,
    )
    from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

    wb = Workbook()
    headers = EXPORT_HEADERS

    # Course names for the rows whose own plan declares none.
    _course_names = _course_name_lookup()

    # ── Styles ──
    thin = Side(style="thin", color="D5D8DC")
    cell_border = Border(top=thin, bottom=thin, left=thin, right=thin)
    header_font = Font(name="Calibri", bold=True, color="FFFFFF", size=10)
    header_fill = PatternFill(start_color="0A8E6E", end_color="0A8E6E", fill_type="solid")
    title_fill = PatternFill(start_color="1B2631", end_color="1B2631", fill_type="solid")
    title_font = Font(name="Calibri", bold=True, color="FFFFFF", size=12)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left_center = Alignment(horizontal="left", vertical="center")
    alt_fill = PatternFill(start_color="F8F9FA", end_color="F8F9FA", fill_type="solid")
    full_fill = PatternFill(start_color="D5F5E3", end_color="D5F5E3", fill_type="solid")
    under_fill = PatternFill(start_color="FADBD8", end_color="FADBD8", fill_type="solid")
    ext_fill = PatternFill(start_color="EBF5FB", end_color="EBF5FB", fill_type="solid")
    bold = Font(bold=True)
    mono = Font(name="Consolas", bold=True, size=10)
    dept_font = Font(name="Calibri", bold=True, size=10, color="2E4053")
    num_font = Font(name="Consolas", size=10)
    status_full_font = Font(bold=True, color="1E8449")
    status_under_font = Font(bold=True, color="C0392B")

    # Department colour map (hash-based pastel, same idea as exam export)
    _dept_colors: dict[str, PatternFill] = {}

    def _dept_fill(dept: str) -> PatternFill:
        if dept in _dept_colors:
            return _dept_colors[dept]
        import colorsys

        h = 0
        for ch in str(dept):
            h = (h * 31 + ord(ch)) % 360
        r, g, b = colorsys.hls_to_rgb(h / 360.0, 0.94, 0.50)
        hex_c = f"{int(r * 255):02X}{int(g * 255):02X}{int(b * 255):02X}"
        fill = PatternFill("solid", fgColor=hex_c)
        _dept_colors[dept] = fill
        return fill

    col_widths = [5, 12, 14, 30, 8, 9, 10, 11, 10, 11, 9, 20, 18, 10]
    section_label = SECTION_LABELS.get(str((params or {}).get("section") or ""), "")

    def _cell(ws, r: int, c: int, value, *, font=None, align=center):
        cell = ws.cell(row=r, column=c, value=value)
        cell.alignment = align
        cell.border = cell_border
        if font is not None:
            cell.font = font
        return cell

    def _write_sections_sheet(ws, plan_data: list[dict], not_planned: str) -> None:
        """Write the sections data rows with styled formatting."""
        # Title row: the section this plan is for, and who is in neither plan.
        title = f"Section Planning — Section: {section_label}"
        if not_planned:
            title += f" — {not_planned}"
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
        tc = ws.cell(row=1, column=1, value=title)
        tc.font = title_font
        tc.fill = title_fill
        tc.alignment = Alignment(horizontal="center", vertical="center")
        for c in range(2, len(headers) + 1):
            ws.cell(row=1, column=c).fill = title_fill

        # Header row
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=2, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center
            cell.border = cell_border

        # Data rows
        for i, row in enumerate(plan_data, 1):
            r = i + 2
            is_alt = i % 2 == 0
            is_ext = row.get("is_external", False)
            dept = row.get("department", "")

            _cell(ws, r, 1, i, font=num_font)
            c = _cell(ws, r, 2, dept, font=dept_font, align=left_center)
            c.fill = _dept_fill(dept)
            _cell(ws, r, 3, row["course_code"], font=mono, align=left_center)
            _cell(
                ws,
                r,
                4,
                _format_export_course_name(row, _course_names),
                font=Font(size=9, color="566573"),
                align=left_center,
            )
            _cell(ws, r, 5, row["credit_hours"], font=num_font)
            c = _cell(ws, r, 6, "Yes" if is_ext else "")
            if is_ext:
                c.font = Font(color="2980B9", bold=True)
            _cell(ws, r, 7, int(row["total_students"]), font=Font(bold=True, size=10))
            # Max/Section (editable — the section count follows it)
            _cell(ws, r, 8, students_a_section(row), font=num_font)
            # As the page: sections = ceil(students / max), avg = ceil(students /
            # sections), fill = avg / max. Each department opens its own: then the page's
            # count and fill are written, no formula of the row's one limit gives them.
            apart = "departments" in row
            sections = row["num_sections"] if apart else f"=IF(G{r}>0,CEILING(G{r}/H{r},1),0)"
            fill = f'=IF(AND(H{r}>0,I{r}>0),ROUND(J{r}/H{r}*100,0)&"%","")'
            _cell(ws, r, 9, sections, font=Font(bold=True, size=10))
            _cell(ws, r, 10, f"=IF(I{r}>0,CEILING(G{r}/I{r},1),0)", font=num_font)
            c = _cell(ws, r, 11, f"{row['fill_percent']}%" if apart else fill)
            # Conditional formatting via static check (formulas recalculate in Excel)
            fill_pct = row.get("fill_percent", 0)
            if fill_pct >= 90:
                c.font = Font(bold=True, color="1E8449")
            elif fill_pct < 50:
                c.font = Font(bold=True, color="C0392B")
            else:
                c.font = num_font

            status = row.get("status", "")
            standing = standing_text(row)
            c = _cell(ws, r, _STATUS_COLUMN, standing or _STATUS_TEXT.get(status, ""))
            if standing:
                pass  # no course with classes: how full it is says nothing
            elif status == "full":
                c.fill = full_fill
                c.font = status_full_font
            elif status == "underfilled":
                c.fill = under_fill
                c.font = status_under_font
            _cell(ws, r, 13, _limit_source_text(row), align=left_center)
            _cell(ws, r, 14, ", ".join(row.get("slots") or []), font=mono)

            # Row fill: external gets blue tint, alternating gets grey
            row_fill = ext_fill if is_ext else (alt_fill if is_alt else None)
            if row_fill:
                for col in range(1, len(headers) + 1):
                    cell = ws.cell(row=r, column=col)
                    # Don't override the department's colour or the status colour
                    if col not in (2, _STATUS_COLUMN):
                        cell.fill = row_fill

        # Column widths
        for ci, w in enumerate(col_widths, 1):
            ws.column_dimensions[get_column_letter(ci)].width = w

        # Freeze panes below headers
        ws.freeze_panes = "A3"

    thin_border = Border(
        left=Side(style="thin", color="D5D8DC"),
        right=Side(style="thin", color="D5D8DC"),
        top=Side(style="thin", color="D5D8DC"),
        bottom=Side(style="thin", color="D5D8DC"),
    )
    alt_fill = PatternFill(start_color="F4F6F7", end_color="F4F6F7", fill_type="solid")

    def _write_summary_sheet(
        ws, summary_data: dict, p: dict, sec_sheet: str = "Sections", data_rows: int = 0
    ) -> None:
        """Write one section's summary, with formulas over its Sections sheet."""
        width = 6
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
        title_val = (
            f"Section Plan Summary — {p.get('year', '')}/{p.get('semester', '')}"
            f" — Section: {section_label}"
        )
        dept_filter = p.get("dept_filter", [])
        if dept_filter:
            title_val += f" (filtered: {', '.join(dept_filter)})"
        tc = ws.cell(row=1, column=1, value=title_val)
        tc.font = title_font
        tc.fill = title_fill
        tc.alignment = Alignment(horizontal="center", vertical="center")
        for c in range(2, width + 1):
            ws.cell(row=1, column=c).fill = title_fill

        # Sections sheet reference (quote if has spaces/hyphens)
        sq = f"'{sec_sheet}'" if "-" in sec_sheet or " " in sec_sheet else sec_sheet
        last_row = 2 + max(data_rows, 1)
        rng = lambda col: f"{sq}!{col}3:{col}{last_row}"  # noqa: E731
        standing = rng(get_column_letter(_STATUS_COLUMN))
        on_it = f'{standing},"<>{OFF_TIMETABLE}"'

        kpi = Font(bold=True, size=11, color="0A8E6E")
        # KPI rows: the section and its students, then formulas over the Sections sheet
        # (G students, I sections), the totals the page's KPIs and summary show: of what is
        # on the timetable.
        kpis = [
            (3, "Section", section_label),
            (3, "Students", int(summary_data.get("student_count") or 0)),
            (3, "No recorded section", int(summary_data.get("no_section") or 0)),
            (4, "Courses", f'=COUNTIFS({rng("I")},">0",{on_it})'),
            (4, "Sections", f"=SUMIFS({rng('I')},{on_it})"),
            (4, "Seat demand", f"=SUMIFS({rng('G')},{on_it})"),
        ]
        for i, (r, label, value) in enumerate(kpis):
            col = 1 + 2 * (i % 3)
            ws.cell(row=r, column=col, value=label).font = bold
            ws.cell(row=r, column=col + 1, value=value).font = kpi
        note = f"{section_label} students only: the other section is planned on its own."
        if not_planned := not_planned_note(summary_data):
            note += f" {not_planned}"
        ws.cell(row=5, column=1, value=note).font = Font(italic=True, size=9, color="566573")
        electives = summary_data.get("electives") or {}
        if electives.get("dropped_total"):
            parts = [
                f"{d['program']} {d['slot']}: {_DROP_REASON_TEXT.get(d['reason'], d['reason'])}"
                f" ({d['students']})"
                for d in electives.get("dropped", [])
            ]
            ws.cell(
                row=6,
                column=1,
                value=(
                    f"Elective-slot demand that became no course: {electives['dropped_total']}"
                    f" — {'; '.join(parts)}"
                ),
            ).font = Font(italic=True, size=9, color="C0392B")

        def _write_departments(top: int, title: str, depts: list[dict], which: str) -> int:
            """A table of departments: the page's columns, in the page's order; the next free row."""
            ws.cell(row=top, column=1, value=title).font = Font(bold=True, size=11)
            dept_headers = ["Department", "Sections", "Courses", "Seat demand", "Teaching hours"]
            for col_idx, h in enumerate(dept_headers, 1):
                cell = ws.cell(row=top + 1, column=col_idx, value=h)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = center
                cell.border = thin_border

            first = top + 2
            for i, dept in enumerate(depts):
                r = first + i
                dept_name = dept["department"]
                its = f'({rng("B")}="{dept_name}")*({standing}{which}"{OFF_TIMETABLE}")'
                c = ws.cell(row=r, column=1, value=dept_name)
                c.font = bold
                c.border = thin_border
                c.fill = _dept_fill(dept_name)
                formulas = [
                    f"=SUMPRODUCT({its}*{rng('I')})",
                    f"=SUMPRODUCT({its}*({rng('I')}>0))",
                    f"=SUMPRODUCT({its}*{rng('G')})",
                    f"=SUMPRODUCT({its}*{rng('I')}*{rng('E')})",
                ]
                for col, formula in enumerate(formulas, 2):
                    c = ws.cell(row=r, column=col, value=formula)
                    c.alignment = center
                    c.border = thin_border
                    if i % 2 == 1:
                        c.fill = alt_fill

            # Totals row — SUM of the formula rows above
            if depts:
                tr = first + len(depts)
                ws.cell(row=tr, column=1, value="TOTAL").font = Font(bold=True, size=10)
                ws.cell(row=tr, column=1).border = thin_border
                for col in range(2, len(dept_headers) + 1):
                    letter = get_column_letter(col)
                    c = ws.cell(row=tr, column=col, value=f"=SUM({letter}{first}:{letter}{tr - 1})")
                    c.font = Font(bold=True, size=10)
                    c.alignment = center
                    c.border = thin_border
            return first + len(depts) + 2

        row = _write_departments(7, "Department Summary", summary_data.get("departments", []), "<>")
        if off := (summary_data.get("off_timetable") or {}).get("departments"):
            _write_departments(row, OFF_TIMETABLE, off, "=")

        for col_idx in range(1, width + 1):
            ws.column_dimensions[get_column_letter(col_idx)].width = 18

    if mode == "multi" and programs_data:
        # ── Pooled sheets first (all programmes, as the builder pools them) ──
        default_sheet = wb.active
        default_sheet.title = "Sections-All"
        _write_sections_sheet(default_sheet, plan or [], not_planned_note(summary or {}))
        sum_all_ws = wb.create_sheet("Summary-All")
        _write_summary_sheet(
            sum_all_ws,
            summary or {},
            params or {},
            sec_sheet="Sections-All",
            data_rows=len(plan or []),
        )

        # ── Per-program sheet pairs ──
        for prog_entry in programs_data:
            prog_name = prog_entry["program"]
            sec_name = f"Sections-{prog_name}"
            sec_ws = wb.create_sheet(sec_name)
            _write_sections_sheet(
                sec_ws, prog_entry["plan"], not_planned_note(prog_entry["summary"])
            )
            sum_ws = wb.create_sheet(f"Summary-{prog_name}")
            _write_summary_sheet(
                sum_ws,
                prog_entry["summary"],
                params or {},
                sec_sheet=sec_name,
                data_rows=len(prog_entry["plan"]),
            )
    else:
        ws = wb.active
        ws.title = "Sections"
        _write_sections_sheet(ws, plan or [], not_planned_note(summary or {}))
        ws2 = wb.create_sheet("Summary")
        _write_summary_sheet(
            ws2,
            summary or {},
            params or {},
            sec_sheet="Sections",
            data_rows=len(plan or []),
        )
    # Save to temp file
    return save_to_temp(wb.save)
