from __future__ import annotations

import json
import logging
import re
from hashlib import sha256
from typing import Any

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db.models import Q, TextField, Value
from django.db.models.functions import Replace, Upper
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core.authz import throttle
from core.models import (
    AcademicAdvisor,
    Course,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    TermSection,
    TermSectionMeeting,
)
from core.services import real_sections
from core.services.access.catalogue import STUDENTS_ADVISE
from core.services.access.gate import passed
from core.services.access.resolver import access_of, enabled
from core.services.credit_policy import (
    RECOMMENDED_MAX_CREDITS,
    REGULATORY_MAX_CREDITS,
)
from core.services.elective_rows_taken import elective_rows_taken_now, one_reading
from core.services.eligibility import evaluate_prerequisites
from core.services.mapped_electives import elective_codes
from core.services.planner_builder import build_plans, meetings_complete
from core.services.policy import require_student_scope
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, get_user_role
from core.services.recommender import recommend_next_courses
from core.services.section_programmes import filter_sections_for_program
from core.services.student_graduation import registered_elective_rows_filled
from core.services.student_helpers import get_student_passed_and_studying, normalize_code
from core.services.student_plan import is_online, online_meetings
from core.services.student_sections import (
    UnknownStudentGender,
    append_unmapped_studying_courses,
    ensure_student_section_schema,
    gender_section_filter,
    get_student_term_baseline,
    replace_student_term_sections,
    section_course_key,
    section_is_available_to_student,
    snapshot_class_filter,
    student_gender,
    student_gender_strict,
)
from core.services.timetable_snapshots import Snapshot, SnapshotClass
from core.sidebar_context import get_sidebar_context

logger = logging.getLogger(__name__)

#: A shortlist is a term's worth of courses for one student. Anything past
#: this is a malformed or hostile caller, not an adviser planning a term.
MAX_SHORTLIST_COURSES = 40
#: How many sections of one course the adviser may allow ("only these").
MAX_PINNED_SECTIONS_PER_COURSE = 6
ELIGIBILITY_MODES = {"strict", "relaxed"}
_PROJECTION_TOKEN_SALT = "core.planner.graduation-projection.v1"
_PROJECTION_TOKEN_MAX_AGE = 30 * 60
_PROJECTION_MAX_ADD = 6


def _ok(data: dict[str, object], status: int = 200) -> JsonResponse:
    return JsonResponse({"ok": True, **data}, status=status)


def _err(
    message: str, *, code: str, status: int = 400, details: dict[str, object] | None = None
) -> JsonResponse:
    payload: dict[str, object] = {"ok": False, "error": {"code": code, "message": message}}
    if details:
        payload["error"]["details"] = details  # type: ignore[index]
    return JsonResponse(payload, status=status)


def _internal_error(exc: Exception) -> JsonResponse:
    return _err(
        "Internal processing error",
        code="INTERNAL_ERROR",
        status=500,
        details={"type": type(exc).__name__},
    )


def _require_staff(request: HttpRequest) -> JsonResponse | None:
    if enabled():
        # The gate decided; `require_student_scope` decides about the student.
        return (
            None
            if passed(request)
            else _err("Your roles do not include this.", code="STAFF_ROLE_REQUIRED", status=403)
        )
    role = get_user_role(request.user)
    if role not in {ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR, ROLE_ADVISOR}:
        return _err("Staff role required", code="STAFF_ROLE_REQUIRED", status=403)
    return None


def _validate_term_inputs(year: str, term: str) -> JsonResponse | None:
    if not re.fullmatch(r"\d{4}", year):
        return _err("academic_year must be 4 digits", code="VALIDATION_YEAR_FORMAT", status=400)
    if term not in {"1", "2", "3"}:
        return _err("term must be one of: 1, 2, 3", code="VALIDATION_TERM_FORMAT", status=400)
    return None


def _int_field(value: object, field: str, *, default: int = 0) -> tuple[int, JsonResponse | None]:
    """Coerce a numeric payload field, or refuse it with a 400.

    ``int("three")`` raises ValueError, and these coercions sat OUTSIDE the
    try block wrapping the build, so a typo in one shortlist row returned a raw
    HTML 500 from a JSON endpoint. A malformed request is the caller's error and
    must say so in the caller's language.
    """
    if value is None or value == "":
        return default, None
    if isinstance(value, bool):
        return default, _err(f"{field} must be a number", code="VALIDATION_NUMERIC", status=400)
    try:
        return int(value), None
    except (TypeError, ValueError):
        return default, _err(
            f"{field} must be a number, got {value!r}", code="VALIDATION_NUMERIC", status=400
        )


def _parse_student_id(student_id: str) -> tuple[int | None, JsonResponse | None]:
    if not student_id.isdigit():
        return None, _err("student_id must be numeric", code="VALIDATION_STUDENT_ID", status=400)
    return int(student_id), None


def _safe_json(request: HttpRequest) -> tuple[dict[str, object], JsonResponse | None]:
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


def _eligibility_mode(
    payload: dict[str, object],
) -> tuple[str | None, JsonResponse | None]:
    """Parse the planner's eligibility policy, defaulting the screen to strict.

    This is deliberately separate from the existing ``mode`` field, whose
    ``keep``/``ignore`` values control how the registered timetable is handled.
    """

    mode = str(payload.get("eligibility_mode", "strict")).strip().lower()
    if mode not in ELIGIBILITY_MODES:
        return None, _err(
            "eligibility_mode must be strict or relaxed",
            code="VALIDATION_ELIGIBILITY_MODE",
            status=400,
        )
    return mode, None


def _registered_load(rows: list[dict[str, object]]) -> tuple[int, int]:
    """How many courses a baseline holds and their credit hours, each section once.

    ONE count for the page and for the build. The page shows it as the registered
    load and sets it against the cap; the build leaves the shortlist only the room
    it does not use. Counted twice, by two rules, the page could say "3 over" about
    a plan the build had just called within the limit.
    """
    seen: set[tuple[str, str, str]] = set()
    credits_total = 0
    for row in rows:
        key = (
            str(row.get("course_code", "")),
            str(row.get("course_number", "")),
            str(row.get("section", "")),
        )
        if key not in seen:
            seen.add(key)
            credits_total += int(row.get("credits", 0) or 0)  # type: ignore[call-overload]
    return len(seen), credits_total


def _elective_rows_filled_by(
    student_id: int,
    year: str,
    term: str,
    baseline: list[dict[str, object]],
    *,
    program: str,
    record: tuple[set[str], set[str]],
) -> dict[str, dict[str, object]]:
    """Elective row code -> the registered course the forecast counts for it, and on what basis.

    The term's courses are the ones the page shows as registered (``baseline``). The policy is
    ``elective_row_filling``'s, with the arguments the graduation report builds; a failure only
    costs the hint, never the student.

    While another term is planned, a course of the running one may be taken for the row. It is no
    row of the timetable on the page, so it is marked ``taken_now``. ``record`` has the passed and
    the studied courses, as the recommender reads them.
    """
    taken: dict[str, str] = {}
    try:
        filling = registered_elective_rows_filled(
            student_id, int(year), int(term), baseline_rows=baseline
        )
        if not real_sections.is_running(year, term):
            taken = elective_rows_taken_now(program, {student_id: record}).get(student_id, {})
    except Exception:
        logger.warning("elective row filling failed for student=%s", student_id, exc_info=True)
        return {}
    # A course is CODE::NAME where its section says so; the page names it by the code.
    return {row: {"course_code": course, "taken_now": True} for row, course in taken.items()} | {
        row.row_code: {"course_code": row.course_code.partition("::")[0], "basis": row.basis}
        for row in filling.filled
    }


def _student_holds(
    student_id: int, year: str, term: str
) -> tuple[list[dict[str, object]], list[dict[str, object]], dict[str, dict[str, object]]]:
    """What the student holds this term, read from the database exactly as Keep reads it.

    Returns the timetable (``Snapshot.EFFECTIVE``), the same rows with the studying courses no
    section maps (the load the page shows), and per course key: the section ids, the credit hours
    (the baseline's figure, 0 when no source knows them) and whether a build could place it
    (``timed``: a section whose meetings are all usable). A course that is not timed is held as
    load only: counted, never scheduled.
    """
    baseline = list(
        get_student_term_baseline(str(student_id), year, term, snapshot=Snapshot.EFFECTIVE) or []
    )
    rows = append_unmapped_studying_courses(
        str(student_id), baseline, academic_year=year, term=term
    )
    courses: dict[str, dict[str, object]] = {}
    meetings: dict[str, list[tuple[object, object, object]]] = {}
    for row in rows:
        key = normalize_code(row.get("course_key") or row.get("course_code") or "")
        if not key:
            continue
        entry = courses.setdefault(key, {"section_ids": set(), "credits": 0, "timed": False})
        tsid = row.get("term_section_id")
        if tsid:
            entry["section_ids"].add(int(tsid))  # type: ignore[attr-defined]
            meetings.setdefault(key, []).append(
                (row.get("day"), row.get("start_time"), row.get("end_time"))
            )
        entry["credits"] = max(int(entry["credits"]), int(row.get("credits") or 0))  # type: ignore[call-overload]
    for key, entry in courses.items():
        entry["timed"] = bool(entry["section_ids"]) and meetings_complete(meetings.get(key, []))
    return baseline, rows, courses


def _kept_timetable_digest(rows: list[dict[str, object]]) -> str:
    # Include section identity, source and the occupied times used by the build.
    fields = ("term_section_id", "course_key", "source", "day", "start_time", "end_time")
    canonical_rows = sorted(tuple(str(row.get(field) or "") for field in fields) for row in rows)
    return sha256(json.dumps(canonical_rows).encode()).hexdigest()


def _mark_online_classes(options: list[dict[str, Any]]) -> None:
    """Say of each class of a build whether it is online: a week gives those a row of their own."""
    placed = [mapping for option in options for mapping in option["mappings"]]
    online = online_meetings({m["term_section_id"] for m in placed if m["term_section_id"]})
    for mapping in placed:
        for meeting in mapping["meetings"]:
            at = (str(meeting["day"]).upper()[:3], meeting["start_time"])
            meeting["online"] = (mapping["term_section_id"], *at) in online


@login_required(login_url="login")
@require_GET
def planner_page(request: HttpRequest) -> HttpResponse:
    deny = _require_staff(request)
    if deny:
        return HttpResponse(deny.content, status=deny.status_code, content_type="application/json")
    planned, running = real_sections.planned(), real_sections.running()
    ctx = {
        **get_sidebar_context(request),
        "default_year": planned.year,
        "default_term": planned.term,
        # For a later term than this one, what is being studied now will be passed by then.
        "running_term": running,
        "can_save_sections": not enabled() or access_of(request.user).has(STUDENTS_ADVISE),
    }
    # The board is the only planner page (the old page was retired 2026-11-25); ?layout= changes nothing.
    return render(request, "core/planner_board.html", ctx)


@login_required(login_url="login")
@require_POST
def planner_context_view(request: HttpRequest) -> JsonResponse:
    deny = _require_staff(request)
    if deny:
        return deny

    ensure_student_section_schema()

    payload, payload_err = _safe_json(request)
    if payload_err:
        return payload_err
    student_id = str(payload.get("student_id", "")).strip()
    year = str(payload.get("academic_year", "")).strip()
    term = str(payload.get("term", "")).strip()
    eligibility_mode, eligibility_err = _eligibility_mode(payload)
    if eligibility_err:
        return eligibility_err
    assert eligibility_mode is not None

    if not student_id or not year or not term:
        return _err(
            "student_id, academic_year, term are required",
            code="VALIDATION_REQUIRED_FIELDS",
            status=400,
        )

    term_err = _validate_term_inputs(year, term)
    if term_err:
        return term_err

    student_id_int, sid_err = _parse_student_id(student_id)
    if sid_err:
        return sid_err
    assert student_id_int is not None

    scope_err = require_student_scope(request, student_id_int)
    if scope_err:
        return scope_err

    try:
        return _planner_context_inner(
            request,
            student_id,
            student_id_int,
            year,
            term,
            eligibility_mode=eligibility_mode,
        )
    except Exception as exc:
        logger.error("planner_context_view error for student=%s", student_id, exc_info=True)
        return _internal_error(exc)


@one_reading()
def _planner_context_inner(
    request: HttpRequest,
    student_id: str,
    student_id_int: int,
    year: str,
    term: str,
    *,
    eligibility_mode: str,
) -> JsonResponse:
    """Core logic extracted so the caller can catch unexpected exceptions."""
    student = (
        Student.objects.filter(student_id=student_id_int)
        .values(
            "student_id",
            "name",
            "program",
            "section",
            "advisor_id",
            "gpa",
            "total_registered_credits",
            # Needed by the hour-gate half of the prerequisite check below.
            # Taken from THIS query rather than a second lookup: the students
            # table was being hit eight times per request for one student.
            "total_earned_credits",
            "current_registered_credits",
        )
        .first()
    )
    if not student:
        return _err(f"Student not found: {student_id}", code="STUDENT_NOT_FOUND", status=404)

    advisor_name = ""
    if student["advisor_id"]:
        # The board shows the advisor's name, never the number; an unknown advisor has none.
        advisor_name = (
            AcademicAdvisor.objects.filter(advisor_id=str(student["advisor_id"]))
            .values_list("full_name", flat=True)
            .first()
            or ""
        ).strip()
    student_summary = {
        "student_id": student["student_id"],
        "name": student["name"] or "",
        "program": student["program"] or "",
        "cohort_section": student["section"] or "",
        "advisor_id": student["advisor_id"] or "",
        "advisor_name": advisor_name,
        "gpa": student["gpa"],
        "registered_credits": student["total_registered_credits"] or 0,
        # The SUGGESTED cap, not the university's limit. The planner board labels this
        # "الحد الأعلى للساعات" and planner_builder turns it into a hard
        # sum(credits) <= cap constraint, so a literal 18 here silently forbade the
        # 19th unit a student is entitled to. Both figures are sent; the UI decides.
        "credit_cap": RECOMMENDED_MAX_CREDITS,
        "regulatory_max_credits": REGULATORY_MAX_CREDITS,
    }
    program = str(student_summary["program"] or "").strip()
    _earned_credits = student["total_earned_credits"] or 0
    _registered_credits = student["current_registered_credits"] or 0
    gender = student_gender(student_id_int)

    baseline = get_student_term_baseline(student_id, year, term, snapshot=Snapshot.EFFECTIVE)
    if not baseline and real_sections.is_running(year, term):
        # Auto-repair: build current snapshot mappings from studying courses when possible. What
        # is being studied now is in the running term's sections and in no other's.
        studying_codes_qs = (
            StudentCourse.objects.filter(
                student_id=student_id,
                status__iexact="studying",
            )
            .select_related("course")
            .values_list("course__course_code", flat=True)
            .distinct()
        )
        wanted = [normalize_code(c) for c in studying_codes_qs if c]
        wanted = [w for w in wanted if w]
        if wanted:
            from django.db.models import Min

            mapped_qs = filter_sections_for_program(
                real_sections.of_term(year, term).filter(course_key__in=wanted), program
            )
            if gender:
                mapped_qs = mapped_qs.filter(gender_section_filter(gender))
            else:
                mapped_qs = mapped_qs.none()
            mapped_qs = mapped_qs.values("course_key").annotate(sid=Min("id"))
            mapped_ids = [int(x["sid"]) for x in mapped_qs if x["sid"] is not None]
            if mapped_ids:
                try:
                    replace_student_term_sections(
                        student_id, year, term, mapped_ids, source="auto_from_studying"
                    )
                    baseline = get_student_term_baseline(
                        student_id, year, term, snapshot=Snapshot.EFFECTIVE
                    )
                except Exception:
                    logger.warning(
                        "Auto-map sections failed for student %s", student_id, exc_info=True
                    )

    baseline = append_unmapped_studying_courses(student_id, baseline, academic_year=year, term=term)

    recommendation_warning = None
    try:
        rec_codes = recommend_next_courses(
            student_id,
            int(year),
            int(term),
            strict_passed_only=eligibility_mode == "strict",
        )
    except Exception as exc:
        rec_codes = []
        recommendation_warning = f"Recommendation engine fallback: {type(exc).__name__}"

    passed, studying = get_student_passed_and_studying(student_id)
    recommendations: list[dict[str, object]] = []
    # Build credit map for the program
    pr_credit_map: dict[str, int] = {}
    # What the plan itself calls the course: two courses can have one code.
    pr_name_map: dict[str, str] = {}
    if program:
        for pr_cc, pr_ch, pr_name in ProgrammeRequirement.objects.filter(
            program__iexact=program
        ).values_list("course_code", "credit_hours", "course_name"):
            pr_credit_map[normalize_code(pr_cc)] = pr_ch or 0
            pr_name_map[normalize_code(pr_cc)] = str(pr_name or "").strip()

    # Pre-build normalized-code → Course dict — only load courses matching rec_codes
    _needed_codes = {normalize_code(c) for c in rec_codes if c}
    _needed_codes.discard("")
    _course_lookup: dict[str, Course] = {}
    if _needed_codes:
        # Include raw rec_codes too in case DB stores un-normalized forms
        _filter_codes = _needed_codes | {str(c).strip() for c in rec_codes if str(c).strip()}
        for c in Course.objects.filter(course_code__in=_filter_codes):
            _course_lookup[normalize_code(c.course_code)] = c

    # Batch-load all prerequisites for the program to avoid N+1 queries
    _all_prereqs: dict[str, list[str]] = {}
    if program:
        for row in Prerequisite.objects.filter(program=program):
            key = normalize_code(row.course_code)
            prereq_code = row.prerequisite_course_code
            if prereq_code is None:
                continue
            for part in str(prereq_code).split(","):
                p = normalize_code(part)
                if p:
                    _all_prereqs.setdefault(key, []).append(p)

    for idx, code in enumerate(rec_codes, start=1):
        code_n = normalize_code(code)
        course_obj = _course_lookup.get(code_n)
        if course_obj:
            credits = pr_credit_map.get(code_n, course_obj.credit_hours or 0)
            info = (course_obj.course_code, course_obj.description, credits)
        else:
            info = (code, "", pr_credit_map.get(code_n, 0))

        # THE shared prerequisite check — not an inline diff. A raw comparison
        # against passed/studying treats the curriculum's "90(HOURS)" gate as a
        # course code that can never match, which marked every capstone Blocked
        # and disabled its Add button for 68 live students who had all met the
        # gate. evaluate_prerequisites splits the gate out and answers both.
        prereqs = _all_prereqs.get(code_n, []) if program else []
        outcome = evaluate_prerequisites(
            prereqs,
            passed,
            studying,
            earned_credits=_earned_credits,
            registered_credits=_registered_credits,
            strict_passed_only=eligibility_mode == "strict",
        )
        missing = outcome.missing
        status = "Eligible" if outcome.met else "Blocked"
        recommendations.append(
            {
                "course_code": info[0] or code,
                "course_name": pr_name_map.get(code_n) or info[1] or "",
                "credits": int(info[2] or 0),
                "priority": "High" if idx <= 3 else ("Med" if idx <= 7 else "Low"),
                "score": max(0, 100 - idx * 3),
                "status": status,
                "missing_prerequisites": missing,
                "reason_tags": ["recommended"],
            }
        )

    # A registered course outside the plan is posted under an open elective row once its grade
    # lands (FE1 "Free Elective", GSE1 "University Elective"). The recommender leaves such a row
    # out; it stays in the list of the plan, and the page says beside it which course is counted
    # for it, by the forecast's own policy ("GS311 (registered) likely counts for it"). An
    # assumption, never a record: the row stays addable. A recommended one is marked too: the page
    # may show a planned timetable, of which the recommender knows nothing.
    filled_by = _elective_rows_filled_by(
        student_id_int, year, term, baseline, program=program, record=(passed, studying)
    )
    for rec in recommendations:
        filled = filled_by.get(normalize_code(str(rec["course_code"])))
        if filled:
            rec["filled_by"] = filled

    courses_total, credits_total = _registered_load(baseline)

    return _ok(
        {
            "student": student_summary,
            "baseline": baseline,
            "baseline_totals": {
                "courses": courses_total,
                "credits": credits_total,
            },
            "recommendations": recommendations,
            # Row code -> {course_code, basis or taken_now}: the same for the plan's own rows.
            "elective_rows_filled": filled_by,
            "eligibility_mode": eligibility_mode,
            "strict_passed_only": eligibility_mode == "strict",
            "year": year,
            "term": term,
            "warning": recommendation_warning,
        }
    )


@login_required(login_url="login")
@require_POST
def planner_save_student_sections_view(request: HttpRequest) -> JsonResponse:
    deny = _require_staff(request)
    if deny:
        return deny

    ensure_student_section_schema()
    payload, payload_err = _safe_json(request)
    if payload_err:
        return payload_err
    student_id = str(payload.get("student_id", "")).strip()
    year = str(payload.get("academic_year", "")).strip()
    term = str(payload.get("term", "")).strip()
    section_ids = payload.get("term_section_ids", [])
    confirm_replace = bool(payload.get("confirm_replace", False))
    # How the option was built: "ignore" when the registered courses were rows of the plan the
    # adviser could edit. `dropped_registered` names the registered courses they took out of it.
    mode = str(payload.get("mode", "keep")).strip().lower()
    dropped_raw = payload.get("dropped_registered", [])

    if not student_id or not year or not term:
        return _err(
            "student_id, academic_year, term are required",
            code="VALIDATION_REQUIRED_FIELDS",
            status=400,
        )
    if not isinstance(section_ids, list):
        return _err("term_section_ids must be a list", code="VALIDATION_LIST_REQUIRED", status=400)
    if mode not in {"keep", "ignore"}:
        return _err("mode must be keep or ignore", code="VALIDATION_MODE", status=400)
    if not isinstance(dropped_raw, list) or not all(isinstance(c, str) for c in dropped_raw):
        return _err(
            "dropped_registered must be a list of course codes",
            code="VALIDATION_DROPPED_REGISTERED",
            status=400,
        )

    term_err = _validate_term_inputs(year, term)
    if term_err:
        return term_err

    student_id_int, sid_err = _parse_student_id(student_id)
    if sid_err:
        return sid_err
    assert student_id_int is not None

    scope_err = require_student_scope(request, student_id_int)
    if scope_err:
        return scope_err

    if not confirm_replace:
        return _err(
            "confirm_replace=true is required for replace operation",
            code="CONFIRM_REPLACE_REQUIRED",
            status=400,
        )

    cleaned = [int(x) for x in section_ids if str(x).strip().isdigit()]

    try:
        # What the student holds, read as the build read it (the same snapshot): a held section
        # is theirs already and is never refused as outside their programme or cohort.
        _held_baseline, _held_rows, held_courses = _student_holds(student_id_int, year, term)
        held_section_ids = {
            sid
            for held in held_courses.values()
            for sid in held["section_ids"]  # type: ignore[attr-defined]
        }
        dropped = {normalize_code(code) for code in dropped_raw} - {""}
        unknown = sorted(dropped - set(held_courses))
        if unknown:
            return _err(
                "dropped_registered names courses this student is not registered in",
                code="VALIDATION_DROPPED_REGISTERED",
                status=400,
                details={"course_codes": unknown},
            )
        selected_sections: list[TermSection] = []
        if cleaned:
            selected_sections = list(real_sections.of_term(year, term).filter(id__in=cleaned))
            valid_ids = {int(section.id) for section in selected_sections}
            invalid = [sid for sid in cleaned if sid not in valid_ids]
            if invalid:
                return _err(
                    "Some section ids are invalid",
                    code="VALIDATION_SECTION_IDS",
                    status=400,
                    details={"invalid_section_ids": invalid},
                )
            unavailable = [
                int(section.id)
                for section in selected_sections
                if int(section.id) not in held_section_ids
                and not section_is_available_to_student(section, student_id=student_id_int)
            ]
            if unavailable:
                return _err(
                    "Some sections are closed, or outside the student's programme or cohort",
                    code="SECTION_NOT_AVAILABLE_TO_STUDENT",
                    status=409,
                    details={"section_ids": unavailable},
                )

        # WHAT THIS WRITE REMOVES. replace_student_term_sections is a REPLACE
        # over the planner's own snapshot class, so any planner section the
        # student had saved that is not in this option disappears - silently,
        # and with no mention in the response. An adviser applying option B
        # after option A had no way to know A's courses had gone. Read the
        # before-state and report the difference.
        previous = {
            int(row.term_section_id): row
            for row in real_sections.links_of_term(year, term)
            .filter(snapshot_class_filter(SnapshotClass.WORKING), student_id=student_id_int)
            .select_related("term_section")
        }
        removed = [
            {
                "term_section_id": tsid,
                "course_code": str(getattr(row.term_section, "course_key", "") or ""),
                "section": str(getattr(row.term_section, "section", "") or ""),
            }
            for tsid, row in previous.items()
            if tsid not in set(cleaned)
        ]

        # DOES THE PLAN STILL FIT? The build ran against the timetable as it was
        # then. Between building and applying, the registrar snapshot can move -
        # another adviser, a re-scrape - and applying a stale option writes a
        # clash nobody checked for. This does not block the write; it reports
        # the clash so the adviser sees it in the same breath as the result.
        clashes = _planner_apply_clashes(
            student_id,
            student_id_int,
            year,
            term,
            cleaned,
            # Ignore: the registrar's rows of a course this option places (in its old section,
            # or moved) or of one the adviser dropped are not what the plan keeps beside it.
            set_aside=(
                dropped | {section_course_key(section) for section in selected_sections}
                if mode == "ignore"
                else set()
            ),
        )

        write_result = replace_student_term_sections(
            student_id, year, term, cleaned, source="planner"
        )
        result: dict[str, object] = dict(write_result)
        result["removed"] = removed
        result["removed_count"] = len(removed)
        result["clashes_with_registered"] = clashes
        return _ok(result)
    except Exception as exc:
        return _internal_error(exc)


def _planner_apply_clashes(
    student_id: str,
    student_id_int: int,
    year: str,
    term: str,
    section_ids: list[int],
    *,
    set_aside: set[str] | None = None,
) -> list[dict[str, object]]:
    """Meetings in the applied plan that collide with the REGISTRAR's timetable.

    The build ran against the timetable as it stood then. Between building and
    applying, that can move — another adviser, a re-scrape — so a stale option
    could be written straight over a real registration with nothing checking.
    Reported, not enforced: an adviser may legitimately plan a change they
    intend to make at the registrar. Silence was the problem, not the write.
    """
    # ``set_aside``: course keys whose registrar rows are not checked (an edited plan places
    # those courses itself, or drops them).
    aside = {normalize_code(code) for code in set_aside or ()}
    registrar_rows = [
        row
        for row in get_student_term_baseline(student_id, year, term, snapshot=Snapshot.REGISTERED)
        or []
        if row.get("day")
        and row.get("start_time")
        and row.get("end_time")
        and normalize_code(row.get("course_key") or row.get("course_code") or "") not in aside
    ]
    if not registrar_rows or not section_ids:
        return []

    def _minutes(value: object) -> int:
        try:
            hh, mm = str(value).strip().split(":")
            return int(hh) * 60 + int(mm)
        except (ValueError, AttributeError, TypeError):
            return -1

    busy: list[tuple[str, int, int, str]] = []
    for row in registrar_rows:
        start, end = _minutes(row.get("start_time")), _minutes(row.get("end_time"))
        if start < 0 or end <= start:
            continue
        busy.append(
            (
                str(row.get("day") or "").strip().upper()[:3],
                start,
                end,
                str(row.get("course_code") or row.get("course_key") or ""),
            )
        )

    found: list[dict[str, object]] = []
    for meeting in TermSectionMeeting.objects.filter(
        term_section_id__in=section_ids
    ).select_related("term_section"):
        start, end = _minutes(meeting.start_time), _minutes(meeting.end_time)
        if start < 0 or end <= start:
            continue
        day = str(meeting.day or "").strip().upper()[:3]
        for busy_day, busy_start, busy_end, busy_code in busy:
            if day == busy_day and start < busy_end and busy_start < end:
                found.append(
                    {
                        "course_code": str(getattr(meeting.term_section, "course_key", "") or ""),
                        "section": str(getattr(meeting.term_section, "section", "") or ""),
                        "slot": f"{meeting.day} {meeting.start_time}-{meeting.end_time}",
                        "clashes_with": busy_code,
                    }
                )
                break
    return found


@login_required(login_url="login")
@require_POST
def planner_sections_catalog_view(request: HttpRequest) -> JsonResponse:
    deny = _require_staff(request)
    if deny:
        return deny

    payload, payload_err = _safe_json(request)
    if payload_err:
        return payload_err
    year = str(payload.get("academic_year", "")).strip()
    term = str(payload.get("term", "")).strip()
    course_codes = payload.get("course_codes", [])
    student_id = str(payload.get("student_id", "")).strip()
    # Positive contract used by the current UI. The older names remain accepted
    # so bookmarked/older planner pages keep the former programme-safe default.
    program_sections_only = bool(
        payload.get(
            "program_sections_only",
            payload.get("strict_program", payload.get("strict_sections", True)),
        )
    )

    if not year or not term:
        return _err(
            "academic_year and term are required", code="VALIDATION_REQUIRED_FIELDS", status=400
        )

    term_err = _validate_term_inputs(year, term)
    if term_err:
        return term_err

    # Naming a student here reveals that student's programme and cohort, so the
    # caller must be allowed to see them — exactly as planner_context_view,
    # planner_save_student_sections_view and planner_build_view already require.
    # This endpoint was the one sibling that never asked, which let a scoped
    # adviser probe another adviser's student. The no-student path is staff
    # browsing the shared catalogue and stays scope-free by design.
    if student_id:
        scope_sid, scope_sid_err = _parse_student_id(student_id)
        if scope_sid_err:
            return scope_sid_err
        if scope_sid is not None:
            scope_err = require_student_scope(request, scope_sid)
            if scope_err:
                return scope_err

    include_registered = bool(payload.get("include_registered", False))

    try:
        # The sections the student holds this term (Ignore on the board): listed whatever the
        # programme filter says, read from the database, never from the request.
        held_ids: set[int] = set()
        if include_registered and student_id:
            held_ids = {
                int(row["term_section_id"])  # type: ignore[call-overload]
                for row in get_student_term_baseline(
                    student_id, year, term, snapshot=Snapshot.EFFECTIVE
                )
                if row.get("term_section_id")
            }
        # A closed section is offered to nobody; whoever is in it keeps it.
        ts_qs = real_sections.of_term(year, term).filter(Q(closed=False) | Q(id__in=held_ids))
        # Gender-segregated sections: only surface the student's own cohort
        # (M/F) sections. Gender is derived server-side from Student.section.
        #
        # When a student IS named their cohort must resolve, or we refuse: falling
        # back to "" produced an all-pass filter and showed the other cohort.
        # (Historically 722 of 3,807 StudentTermSection ids had no Student row;
        # today's data has none - this refusal is why that stayed harmless.)
        # With no student named, the blank-gender filter still excludes the
        # other branch's YM/YF sections - that is staff browsing the local
        # catalogue, not an all-pass.
        if student_id:
            try:
                gender = student_gender_strict(student_id)
            except UnknownStudentGender as exc:
                return _err(str(exc), code="STUDENT_COHORT_UNRESOLVED", status=409)
            ts_qs = ts_qs.filter(gender_section_filter(gender))
            if program_sections_only:
                student_program = (
                    Student.objects.filter(student_id=student_id)
                    .values_list("program", flat=True)
                    .first()
                )
                if not str(student_program or "").strip():
                    return _err(
                        "Student programme is not recorded",
                        code="STUDENT_PROGRAM_UNRESOLVED",
                        status=409,
                    )
                in_programme = filter_sections_for_program(ts_qs, student_program)
                ts_qs = (
                    ts_qs.filter(Q(id__in=in_programme.values("id")) | Q(id__in=held_ids))
                    if held_ids
                    else in_programme
                )
        if isinstance(course_codes, list) and course_codes:
            normalized = [
                str(c).replace(" ", "").strip().upper() for c in course_codes if str(c).strip()
            ]
            if normalized:
                ts_qs = ts_qs.filter(course_key__in=normalized)
        else:
            # The whole catalogue is a list to pick from. The registrar has sections under the
            # code of an elective as well (AI1), but that is no course: the ones mapped to it are.
            ts_qs = ts_qs.exclude(Q(course_key__in=elective_codes()) & ~Q(id__in=held_ids))

        ts_qs = ts_qs.prefetch_related("program_links").order_by(
            "course_code", "course_number", "section"
        )

        grouped: dict[int, dict[str, object]] = {}
        for ts in ts_qs:
            sid = ts.id
            grouped[sid] = {
                "term_section_id": sid,
                "course_key": ts.course_key or "",
                "course_code": ts.course_code or "",
                "course_number": ts.course_number or "",
                "section": ts.section or "",
                "course_name": ts.course_name or "",
                "available_capacity": ts.available_capacity,
                "registered_count": ts.registered_count,
                "programs": sorted(link.program for link in ts.program_links.all()),
                "credit_hours": None,
                "meetings": [],
            }

        if grouped:
            # Credit hours per section (one query each, never per section): the student's
            # own programme row when it has one, else the course's, else unknown (null).
            student_programme = ""
            if student_id:
                student_programme = str(
                    Student.objects.filter(student_id=student_id)
                    .values_list("program", flat=True)
                    .first()
                    or ""
                ).strip()
            programme_hours: dict[str, int] = {}
            if student_programme:
                for pr_code, pr_hours in ProgrammeRequirement.objects.filter(
                    program__iexact=student_programme
                ).values_list("course_code", "credit_hours"):
                    if pr_hours and pr_hours > 0:
                        programme_hours[normalize_code(pr_code)] = pr_hours

            def hours_key(g: dict[str, object]) -> str:
                # The course key as stored, else code + number (as the page derives it).
                return normalize_code(g["course_key"]) or normalize_code(
                    f"{g['course_code']}{g['course_number']}"
                )

            wanted_keys = {hours_key(g) for g in grouped.values()} - {""}
            # Only the courses of this reply, matched on the code without its spaces. A code held
            # by several rows that disagree on the hours is unknown, not an arbitrary one of them.
            seen_hours: dict[str, set[int]] = {}
            for c_code, c_hours in (
                Course.objects.annotate(
                    norm_code=Upper(
                        Replace("course_code", Value(" "), Value(""), output_field=TextField())
                    )
                )
                .filter(norm_code__in=wanted_keys)
                .values_list("course_code", "credit_hours")
            ):
                seen_hours.setdefault(normalize_code(c_code), set()).add(
                    c_hours if c_hours and c_hours > 0 else 0
                )
            course_hours = {
                k: next(iter(v)) for k, v in seen_hours.items() if len(v) == 1 and 0 not in v
            }
            for g in grouped.values():
                g_key = hours_key(g)
                g["credit_hours"] = programme_hours.get(g_key) or course_hours.get(g_key)

            meetings_qs = TermSectionMeeting.objects.filter(
                term_section_id__in=grouped.keys(),
            ).order_by("day", "start_time")
            for m in meetings_qs:
                if m.day or m.start_time or m.end_time:
                    grouped[m.term_section_id]["meetings"].append(  # type: ignore[attr-defined]
                        {
                            "day": m.day or "",
                            "start_time": m.start_time or "",
                            "end_time": m.end_time or "",
                            "room": m.room or "",
                            "online": is_online(m.building),
                            "instructor": m.instructor or "",
                        }
                    )

        return _ok(
            {
                "sections": list(grouped.values()),
                "count": len(grouped),
                "program_sections_only": program_sections_only,
            }
        )
    except Exception as exc:
        return _internal_error(exc)


@login_required(login_url="login")
@require_POST
@throttle(max_calls=5, window_seconds=60)
def planner_build_view(request: HttpRequest) -> JsonResponse:
    deny = _require_staff(request)
    if deny:
        return deny

    payload, payload_err = _safe_json(request)
    if payload_err:
        return payload_err
    year = str(payload.get("academic_year", "")).strip()
    term = str(payload.get("term", "")).strip()
    mode = str(payload.get("mode", "keep")).strip().lower()
    eligibility_mode, eligibility_err = _eligibility_mode(payload)
    if eligibility_err:
        return eligibility_err
    assert eligibility_mode is not None
    program_sections_only = bool(
        payload.get(
            "program_sections_only",
            payload.get("strict_program", payload.get("strict_sections", True)),
        )
    )
    allow_full_sections = bool(
        payload.get("allow_full_sections", payload.get("ignore_capacity", False))
    )
    shortlist = payload.get("shortlist", [])
    # NOTE: payload["baseline"] is deliberately NOT read. The client still sends
    # it, and older callers may too, but the build re-derives the registered
    # timetable from the database below. Accepting it here is what let a stale
    # browser copy decide what "Keep Registered" avoided.
    student_id = str(payload.get("student_id", "")).strip()

    if not year or not term:
        return _err(
            "academic_year and term are required", code="VALIDATION_REQUIRED_FIELDS", status=400
        )
    # REQUIRED. Without a student there is no gender filter and no programme
    # filter, so the catalogue becomes the entire term and the exhaustive
    # solvers have nothing to bound them: a 14-course shortlist held a
    # synchronous request past 90 seconds. Every real caller sends one, and a
    # build is meaningless without the student it is built for.
    if not student_id:
        return _err(
            "student_id is required to build a timetable",
            code="VALIDATION_REQUIRED_FIELDS",
            status=400,
        )
    if not isinstance(shortlist, list):
        return _err("shortlist must be list", code="VALIDATION_LIST_REQUIRED", status=400)
    term_err = _validate_term_inputs(year, term)
    if term_err:
        return term_err
    if mode not in {"keep", "ignore"}:
        return _err("mode must be keep or ignore", code="VALIDATION_MODE", status=400)

    # Resolve the student for scope enforcement + gender-segregated sections.
    # Gender is derived server-side (never trusted from the client); when a
    # student_id is supplied the build only schedules that student's own cohort
    # sections, and the request is gated by the caller's student scope.
    gender = ""
    program: str | None = None
    student_program = ""
    student_id_for_baseline: int | None = None
    if student_id:
        student_id_int, sid_err = _parse_student_id(student_id)
        if sid_err:
            return sid_err
        if student_id_int is None:
            return _err(
                "student_id must be numeric",
                code="VALIDATION_STUDENT_ID",
                status=400,
            )
        scope_deny = require_student_scope(request, student_id_int)
        if scope_deny:
            return scope_deny
        student_id_for_baseline = student_id_int
        gender = student_gender(student_id_int)
        student_program = str(
            Student.objects.filter(student_id=student_id_int)
            .values_list("program", flat=True)
            .first()
            or ""
        ).strip()
        if program_sections_only and not student_program:
            return _err(
                "Student programme is not recorded",
                code="STUDENT_PROGRAM_UNRESOLVED",
                status=409,
            )
        program = student_program if program_sections_only else None

    if len(shortlist) > MAX_SHORTLIST_COURSES:
        return _err(
            f"shortlist may not exceed {MAX_SHORTLIST_COURSES} courses",
            code="VALIDATION_SHORTLIST_SIZE",
            status=400,
        )

    normalized_shortlist: list[dict[str, object]] = []
    seen_codes: set[str] = set()
    for item in shortlist:
        if not isinstance(item, dict):
            return _err(
                "shortlist items must be objects", code="VALIDATION_SHORTLIST_ITEM", status=400
            )
        code = str(item.get("course_code", "")).strip().upper()
        if not code:
            return _err(
                "shortlist item missing course_code", code="VALIDATION_SHORTLIST_COURSE", status=400
            )
        pinned_raw = item.get("pinned_sections", [])
        pinned_sections: list[dict[str, object]] = []
        if not isinstance(pinned_raw, list):
            return _err(
                "pinned_sections must be a list",
                code="VALIDATION_PINNED_SECTIONS",
                status=400,
            )
        for ps in pinned_raw:
            if not isinstance(ps, dict) or not ps.get("term_section_id"):
                return _err(
                    "Each pinned section must include term_section_id",
                    code="VALIDATION_PINNED_SECTION",
                    status=400,
                )
            try:
                pinned_id = int(ps["term_section_id"])
            except (TypeError, ValueError):
                return _err(
                    "Pinned term_section_id must be a positive integer",
                    code="VALIDATION_PINNED_SECTION",
                    status=400,
                )
            if pinned_id <= 0:
                return _err(
                    "Pinned term_section_id must be a positive integer",
                    code="VALIDATION_PINNED_SECTION",
                    status=400,
                )
            pinned_sections.append(
                {
                    "term_section_id": pinned_id,
                    "section": str(ps.get("section", "")),
                }
            )
        if len(pinned_sections) > MAX_PINNED_SECTIONS_PER_COURSE:
            return _err(
                f"At most {MAX_PINNED_SECTIONS_PER_COURSE} sections may be allowed per course",
                code="VALIDATION_PINNED_SECTION_COUNT",
                status=400,
            )
        if len({ps["term_section_id"] for ps in pinned_sections}) != len(pinned_sections):
            return _err(
                "The same section may not be listed twice for one course",
                code="VALIDATION_PINNED_SECTION_DUPLICATE",
                status=400,
            )

        must_take_raw = item.get("must_take", False)
        if isinstance(must_take_raw, bool):
            must_take = must_take_raw
        elif isinstance(must_take_raw, int) and must_take_raw in (0, 1):
            must_take = bool(must_take_raw)
        else:
            return _err(
                "must_take must be a boolean",
                code="VALIDATION_MUST_TAKE",
                status=400,
            )

        # ONE row per course. Without this, method A builds an unsatisfiable
        # constraint (2*(v1+v2) == 1) and calls the course infeasible, while
        # methods B and C treat the duplicates as two independent slots and
        # return an option holding TWO sections of the same course, reported as
        # fully scheduled. The only previous defence was a client-side check
        # that compares codes case-sensitively where the rest of the file does
        # not; correctness here must not depend on the caller.
        if code in seen_codes:
            return _err(
                f"{code} appears more than once in the shortlist",
                code="VALIDATION_SHORTLIST_DUPLICATE",
                status=400,
            )
        seen_codes.add(code)

        score, score_err = _int_field(item.get("score"), f"{code} score")
        if score_err:
            return score_err
        credits, credits_err = _int_field(item.get("credits"), f"{code} credits")
        if credits_err:
            return credits_err

        normalized_shortlist.append(
            {
                "course_code": code,
                "priority": str(item.get("priority", "Med")),
                "score": score,
                "status": str(item.get("status", "Eligible")),
                "missing_prerequisites": item.get("missing_prerequisites", [])
                if isinstance(item.get("missing_prerequisites", []), list)
                else [],
                "must_take": must_take,
                "credits": credits,
                "pinned_sections": pinned_sections,
            }
        )

    keep_registered = mode != "ignore"
    suggest_swaps = bool(payload.get("swap", False))
    enforce_capacity = not allow_full_sections
    max_credits, max_credits_err = _int_field(payload.get("max_credits"), "max_credits")
    if max_credits_err:
        return max_credits_err

    # IGNORE, THE REGISTERED COURSES AS EDITABLE ROWS. What the student holds is read here, never
    # taken from the request: the sections they hold (always in the catalogue, never "full" for
    # them), the hours of each registered course (a shortlist row of one keeps the registered
    # figure, so the client cannot lower the load) and the courses held as load only (no section,
    # or one with no usable meetings), which the page sends as `registered_load_only`.
    held_baseline: list[dict[str, object]] = []
    held_courses: dict[str, dict[str, object]] = {}
    held_total = 0
    held_load_credits = 0
    held_in_plan = 0
    if not keep_registered and student_id_for_baseline is not None:
        try:
            held_baseline, held_rows, held_courses = _student_holds(
                student_id_for_baseline, year, term
            )
        except Exception:
            logger.warning(
                "planner_build_view: held timetable failed for student=%s",
                student_id_for_baseline,
                exc_info=True,
            )
            return _err(
                "Could not read the student's registered timetable",
                code="BASELINE_UNAVAILABLE",
                status=409,
            )
        _held_courses_count, held_total = _registered_load(held_rows)
        load_only_raw = payload.get("registered_load_only", [])
        if not isinstance(load_only_raw, list) or len(load_only_raw) > MAX_SHORTLIST_COURSES:
            return _err(
                "registered_load_only must be a list of course codes",
                code="VALIDATION_LOAD_ONLY",
                status=400,
            )
        shortlist_keys = {normalize_code(item["course_code"]) for item in normalized_shortlist}
        load_only_keys: set[str] = set()
        for raw in load_only_raw:
            key = normalize_code(raw) if isinstance(raw, str) else ""
            held = held_courses.get(key)
            if not held or held["timed"] or int(held["credits"]) <= 0:  # type: ignore[call-overload]
                return _err(
                    f"{raw!r} is not a registered course of this student held without a timetable",
                    code="VALIDATION_LOAD_ONLY",
                    status=400,
                )
            if key in shortlist_keys or key in load_only_keys:
                return _err(
                    f"{key} is listed twice (load only and in the shortlist, or twice)",
                    code="VALIDATION_LOAD_ONLY_DUPLICATE",
                    status=400,
                )
            load_only_keys.add(key)
            held_load_credits += int(held["credits"])  # type: ignore[call-overload]
        # A registered course in the shortlist counts its registered hours, whatever was sent. It
        # counts in the registered load the plan still holds when the student holds a section of it
        # (usable meetings or not), exactly as the builder counts it beside the limit.
        for item in normalized_shortlist:
            held = held_courses.get(normalize_code(item["course_code"]))
            if held and int(held["credits"]) > 0:  # type: ignore[call-overload]
                item["credits"] = int(held["credits"])  # type: ignore[call-overload]
                if held["section_ids"]:
                    held_in_plan += int(held["credits"])  # type: ignore[call-overload]
        held_in_plan += held_load_credits
    # THE BASELINE IS SERVER-DERIVED. "Keep Registered" promises the build
    # avoids clashing with what the student is already registered for; taking
    # that list from the request body made the promise only as good as whatever
    # the browser last held. A stale tab, a timetable changed in another
    # session, or simply an omitted field, and the build scheduled straight
    # over real registrations. planner_context_view has always read this from
    # the DB (get_student_term_baseline) - the build now does the same.
    effective_baseline: list[dict[str, object]] = []
    if keep_registered and student_id_for_baseline is not None:
        try:
            effective_baseline = list(
                get_student_term_baseline(
                    str(student_id_for_baseline), year, term, snapshot=Snapshot.EFFECTIVE
                )
                or []
            )
        except Exception:
            logger.warning(
                "planner_build_view: baseline re-derivation failed for student=%s",
                student_id_for_baseline,
                exc_info=True,
            )
            return _err(
                "Could not read the student's registered timetable",
                code="BASELINE_UNAVAILABLE",
                status=409,
            )

    # THE CAP IS THE STUDENT'S WHOLE LOAD. What is kept already uses part of it,
    # and the shortlist gets only the rest. The build used to hand the solver the
    # cap untouched, and the solver counts the shortlist alone, so a student
    # holding 15 hours under a cap of 18 was given 18 more. The kept load is
    # counted exactly as the page shows it (the same rows, the same function),
    # so the page's "N of 18" and the build cannot disagree.
    try:
        kept_credits = 0
        if keep_registered and student_id_for_baseline is not None:
            _kept_courses, kept_credits = _registered_load(
                append_unmapped_studying_courses(
                    str(student_id_for_baseline),
                    effective_baseline,
                    academic_year=year,
                    term=term,
                )
            )
        result = build_plans(
            year,
            term,
            normalized_shortlist,
            effective_baseline,
            keep_registered,
            suggest_swaps=suggest_swaps,
            # The staff checkbox named "Strict" historically reached this
            # unrelated exact-one-per-course constraint. It now controls
            # programme scoping above; Must-take remains the course-level rule.
            strict_per_course=False,
            consider_capacity=enforce_capacity,
            max_credits=max_credits,
            kept_credits=kept_credits,
            gender=gender,
            program=program,
            held_section_ids={
                sid
                for held in held_courses.values()
                for sid in held["section_ids"]  # type: ignore[attr-defined]
            },
            held_load_credits=held_load_credits,
            held_credits=held_total,
            student_program=student_program,
        )
        _mark_online_classes(result["options"])
        result["mode"] = mode
        result["eligibility_mode"] = eligibility_mode
        # The limit is never below the load the student holds (Ignore): 21 registered under 18
        # leaves room to swap a course for one of the same hours, none to add one.
        limit = max(max_credits, held_total) if max_credits > 0 else max_credits
        registered = kept_credits if keep_registered else held_in_plan
        result["constraints"] = {
            "program_sections_only": program_sections_only,
            "allow_full_sections": allow_full_sections,
            # What the cap was measured against: the registered load the plan holds (kept, or
            # the registered rows and load-only hours of an edited plan), and the room it left
            # for courses the student does not hold (None when no cap was set).
            "registered_credits": registered,
            "credit_room": max(0, limit - registered) if max_credits > 0 else None,
        }
        if not keep_registered:
            # The limit the build used when the registered load is above the one set; else None.
            result["constraints"]["cap_raised_to"] = (
                limit if max_credits > 0 and limit > max_credits else None
            )
        if result.get("options") and student_id_for_baseline is not None:
            # A later request can use only the exact sections this build returned.
            # Without a student there is nothing to forecast, so no token is issued.
            result["graduation_projection_token"] = signing.dumps(
                {
                    "actor": str(request.user.pk),
                    "student_id": student_id_for_baseline,
                    "year": year,
                    "term": term,
                    "kept_timetable": (
                        _kept_timetable_digest(effective_baseline) if keep_registered else None
                    ),
                    # Ignore: the timetable the held sections and hours were read from. A
                    # forecast of these options is refused once it changed.
                    "held_timetable": (
                        None if keep_registered else _kept_timetable_digest(held_baseline)
                    ),
                    "options": [
                        {
                            "name": option["name"],
                            "mappings": [
                                {
                                    "term_section_id": mapping.get("term_section_id"),
                                    "course_key": mapping.get("course_key")
                                    or mapping.get("course_code"),
                                }
                                for mapping in option["mappings"]
                            ],
                        }
                        for option in result["options"]
                    ],
                },
                salt=_PROJECTION_TOKEN_SALT,
                compress=True,
            )
        return _ok(result)
    except Exception as exc:
        return _internal_error(exc)


@login_required(login_url="login")
@require_POST
@never_cache
@throttle(max_calls=10, window_seconds=60)
def planner_graduation_projection_view(request: HttpRequest) -> JsonResponse:
    """Evaluate the signed build against the student's current academic evidence."""
    deny = _require_staff(request)
    if deny:
        return deny

    payload, payload_err = _safe_json(request)
    if payload_err:
        return payload_err
    token = payload.get("token")
    if not isinstance(token, str) or not token or len(token) > 16_384:
        return _err("A build token is required", code="PROJECTION_TOKEN_INVALID")
    try:
        build = signing.loads(token, salt=_PROJECTION_TOKEN_SALT, max_age=_PROJECTION_TOKEN_MAX_AGE)
    except signing.SignatureExpired:
        return _err("Build the timetable again", code="PROJECTION_BUILD_EXPIRED", status=409)
    except signing.BadSignature:
        return _err("Invalid build token", code="PROJECTION_TOKEN_INVALID")

    if build["actor"] != str(request.user.pk):
        return _err(
            "Build token is outside your scope", code="PROJECTION_SCOPE_MISMATCH", status=403
        )
    student_id = build["student_id"]
    scope_deny = require_student_scope(request, student_id)
    if scope_deny:
        return scope_deny

    from core.services.planner_graduation import compare_planner_graduation

    # "What if" codes for the student the token already scopes; never signed.
    add = payload.get("add", [])
    if (
        not isinstance(add, list)
        or len(add) > _PROJECTION_MAX_ADD
        or not all(isinstance(code, str) and 0 < len(code) <= 20 for code in add)
    ):
        return _err(
            f"add must list at most {_PROJECTION_MAX_ADD} course codes of 1 to 20 characters",
            code="PROJECTION_ADD_INVALID",
        )

    year, term = build["year"], build["term"]
    try:
        kept = None
        if build["kept_timetable"] is not None:
            kept = get_student_term_baseline(
                str(student_id), year, term, snapshot=Snapshot.EFFECTIVE
            )
            if _kept_timetable_digest(kept) != build["kept_timetable"]:
                return _err(
                    "The retained timetable has changed. Build it again.",
                    code="PROJECTION_BUILD_STALE",
                    status=409,
                )
        if build.get("held_timetable") is not None:
            held = get_student_term_baseline(
                str(student_id), year, term, snapshot=Snapshot.EFFECTIVE
            )
            if _kept_timetable_digest(held) != build["held_timetable"]:
                return _err(
                    "The registered timetable has changed. Build it again.",
                    code="PROJECTION_BUILD_STALE",
                    status=409,
                )
        return _ok(
            compare_planner_graduation(
                student_id=student_id,
                year=int(year),
                term=int(term),
                options=build["options"],
                retained_baseline=kept,
                add=add,
            )
        )
    except Exception as exc:
        logger.exception("Planner graduation projection failed")
        return _internal_error(exc)
