import json
from typing import Any

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.authz import role_required, throttle
from core.models import ProgrammeRequirement, TermSectionProgram
from core.services.audit import audit_actor, log_audit_event
from core.services.caretaker_marks import BackupMissing, needs_backup
from core.services.db_admin_ops import (
    MEETING_PATTERN_ADVICE_AR,
    SectionSnapshotClearError,
    backups_are_nightly,
    clear_section_snapshot,
    create_backup_snapshot,
    delete_external_courses,
    delete_program_catalog,
    delete_students,
    import_elective_catalogue,
    import_oracle_plan_from_rows,
    import_program_plan,
    legacy_load_department_files_exact,
    list_external_courses,
    preview_clear_section_snapshot,
    preview_delete_program_catalog,
    preview_delete_students,
    preview_oracle_plan,
    run_integrity_checks,
    set_elective_term_mapping,
)
from core.services.elective_validation import ElectiveMappingError, programme_variants
from core.services.rbac import ROLE_ADVISOR, ROLE_SUPER_ADMIN
from core.services.section_limits import (
    SOURCE_DB_ADMIN,
    LimitSaveContext,
    known_programmes,
    save_limits,
)
from core.services.section_programmes import normalize_section_program
from core.services.student_helpers import is_elective_slot, normalize_code
from core.services.term_sections import (
    import_term_sections_from_csv,
    preview_term_sections_from_csv,
)
from core.sidebar_context import get_sidebar_context
from core.utils import parse_json_body as _parse_json_body
from core.utils import validate_import_path


def _invalidate_course_catalogue() -> None:
    """The adviser's existence floor caches the catalogue per process.

    Every view that writes Course/ProgrammeRequirement/ElectiveCourse rows
    must drop that cache, or a just-imported course reads as an invented one
    to the answer checker until the TTL expires.  Called on ENTRY as well -
    cheap, and it also covers the delete view's early-exit paths.
    """
    from core.services.course_catalogue import invalidate_cache

    invalidate_cache()


def _is_arabic(request: HttpRequest) -> bool:
    """The request's language (``LocaleMiddleware``), as the other pages read it."""
    return str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")


def _import_refused(request: HttpRequest, exc: IntegrityError) -> str:
    """The answer when the database refuses a row of an import (nothing is saved)."""
    if _is_arabic(request):
        return f"لم يُستورد شيء: رفضت قاعدة البيانات أحد الصفوف ({exc})."
    return f"Nothing was imported: the database refused a row ({exc})."


def _with_meeting_patterns(details: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """An import's audit details, plus the weekly-meetings votes it kept and dropped.

    Only when the import touched one, so an import of a programme that set none
    audits exactly as before. Like every importer audit here this is best
    effort (``log_audit_event``, after the import commits) - a deliberate
    choice: the votes are also in the import's own answer, and Section
    Planning, which sets them, keeps the strict in-transaction audit.
    """
    if "meeting_patterns" in result:
        details["meeting_patterns"] = result["meeting_patterns"]
    return details


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def db_admin_page(request: HttpRequest) -> HttpResponse:
    context = get_sidebar_context(request)
    linked_programs = TermSectionProgram.objects.values_list("program", flat=True).distinct()
    configured_programs = ProgrammeRequirement.objects.values_list("program", flat=True).distinct()
    context["section_program_options"] = sorted(
        {
            normalized
            for value in [*linked_programs, *configured_programs]
            if (normalized := normalize_section_program(value))
        }
    )
    context["nightly_backups"] = backups_are_nightly()
    return render(request, "core/db_admin.html", context)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
def db_preview_section_snapshot_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err

    try:
        result = preview_clear_section_snapshot(
            program=payload.get("program", ""),
            gender=payload.get("gender", "ALL"),
            all_programs=payload.get("all_programs"),
            user_id=request.user.pk,
        )
    except SectionSnapshotClearError as exc:
        log_audit_event(
            request,
            action="db.section_snapshot.preview",
            status="error",
            details={**exc.details, "code": exc.code},
            error_text=str(exc),
        )
        return JsonResponse(
            {"ok": False, "error": str(exc), "code": exc.code, **exc.details},
            status=exc.status_code,
        )

    log_audit_event(
        request,
        action="db.section_snapshot.preview",
        status="success",
        details={
            "scope": result.get("scope", {}),
            "sections_count": result.get("sections_count", 0),
            "physical_sections_count": result.get("physical_sections_count", 0),
            "student_links_count": result.get("student_links_count", 0),
        },
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.section_snapshot.clear")
def db_clear_section_snapshot_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err

    try:
        result = clear_section_snapshot(
            preview_token=str(payload.get("preview_token", "")),
            confirm=str(payload.get("confirm", "")),
            user_id=request.user.pk,
        )
    except SectionSnapshotClearError as exc:
        log_audit_event(
            request,
            action="db.section_snapshot.clear",
            status="error",
            details={**exc.details, "code": exc.code},
            error_text=str(exc),
        )
        return JsonResponse(
            {"ok": False, "error": str(exc), "code": exc.code, **exc.details},
            status=exc.status_code,
        )

    log_audit_event(
        request,
        action="db.section_snapshot.clear",
        status="success",
        details={
            "scope": result.get("scope", {}),
            "deleted": result.get("deleted", {}),
            "retained_sections_count": result.get("retained_sections_count", 0),
            "backup_file": result.get("backup", {}).get("backup_file", ""),
        },
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def db_preview_delete_students_view(request: HttpRequest) -> JsonResponse:
    program = (request.GET.get("program") or "").strip() or None
    section = (request.GET.get("section") or "").strip() or None
    return JsonResponse(preview_delete_students(program=program, section=section))


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.delete_students")
def db_delete_students_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err
    confirm = str(payload.get("confirm", ""))
    if confirm != "DELETE":
        log_audit_event(
            request,
            action="db.delete_students",
            status="error",
            error_text="missing confirm=DELETE",
        )
        return JsonResponse({"error": "Confirmation required: send confirm=DELETE"}, status=400)

    program = str(payload.get("program", "")).strip() or None
    section = str(payload.get("section", "")).strip() or None
    result = delete_students(program=program, section=section)
    log_audit_event(
        request,
        action="db.delete_students",
        status="success",
        details={
            "program": program or "",
            "section": section or "",
            "deleted_students": result.get("deleted_students", 0),
            "deleted_student_courses": result.get("deleted_student_courses", 0),
            "deleted_student_term_sections": result.get("deleted_student_term_sections", 0),
            "affected_term_sections": result.get("affected_term_sections_count", 0),
        },
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def db_preview_delete_program_catalog_view(request: HttpRequest) -> JsonResponse:
    program = (request.GET.get("program") or "").strip()
    if not program:
        return JsonResponse({"error": "program is required"}, status=400)
    return JsonResponse(preview_delete_program_catalog(program=program))


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.delete_program_catalog")
def db_delete_program_catalog_view(request: HttpRequest) -> JsonResponse:
    _invalidate_course_catalogue()
    payload, err = _parse_json_body(request)
    if err:
        return err
    confirm = str(payload.get("confirm", ""))
    if confirm != "DELETE":
        log_audit_event(
            request,
            action="db.delete_program_catalog",
            status="error",
            error_text="missing confirm=DELETE",
        )
        return JsonResponse({"error": "Confirmation required: send confirm=DELETE"}, status=400)

    program = str(payload.get("program", "")).strip()
    if not program:
        log_audit_event(
            request,
            action="db.delete_program_catalog",
            status="error",
            error_text="missing program",
        )
        return JsonResponse({"error": "program is required"}, status=400)

    result = delete_program_catalog(program=program)
    details: dict[str, Any] = {
        "program": program,
        "deleted_requirements": result.get("requirements_count", 0),
        "deleted_prerequisites": result.get("prerequisites_count", 0),
    }
    # The weekly-meetings votes deleted with the catalogue (only when there
    # were any), so they can be set again in Section Planning.
    if "deleted_meeting_patterns" in result:
        details["deleted_meeting_patterns"] = result["deleted_meeting_patterns"]
    log_audit_event(
        request,
        action="db.delete_program_catalog",
        status="success",
        details=details,
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.import_program_plan")
def db_import_program_plan_view(request: HttpRequest) -> JsonResponse:
    _invalidate_course_catalogue()
    payload, err = _parse_json_body(request)
    if err:
        return err
    program = str(payload.get("program", "")).strip()
    csv_text = str(payload.get("csv_text", ""))
    replace_existing = bool(payload.get("replace_existing", False))

    if not program:
        log_audit_event(
            request,
            action="db.import_program_plan",
            status="error",
            error_text="missing program",
        )
        return JsonResponse({"error": "program is required"}, status=400)
    if not csv_text.strip():
        log_audit_event(
            request,
            action="db.import_program_plan",
            status="error",
            details={"program": program},
            error_text="missing csv_text",
        )
        return JsonResponse({"error": "csv_text is required"}, status=400)

    try:
        result = import_program_plan(
            program=program,
            csv_text=csv_text,
            replace_existing=replace_existing,
        )
        log_audit_event(
            request,
            action="db.import_program_plan",
            status="success",
            details=_with_meeting_patterns(
                {
                    "program": program,
                    "replace_existing": replace_existing,
                    "rows_upserted": result.get("rows_upserted", 0),
                },
                result,
            ),
        )
        return JsonResponse(result)
    except ValueError as exc:
        log_audit_event(
            request,
            action="db.import_program_plan",
            status="error",
            details={"program": program},
            error_text=str(exc),
        )
        return JsonResponse({"error": str(exc)}, status=400)
    except IntegrityError as exc:
        # The import ran in one transaction, so nothing of it was saved.
        log_audit_event(
            request,
            action="db.import_program_plan",
            status="error",
            details={"program": program},
            error_text=str(exc),
        )
        return JsonResponse({"error": _import_refused(request, exc)}, status=400)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.import_legacy_exact")
def db_import_legacy_exact_view(request: HttpRequest) -> JsonResponse:
    _invalidate_course_catalogue()
    payload, err = _parse_json_body(request)
    if err:
        return err
    req_path = str(payload.get("requirements_csv_path", "")).strip() or None
    pre_path = str(payload.get("prerequisites_csv_path", "")).strip() or None

    if req_path:
        resolved, err_msg = validate_import_path(req_path)
        if err_msg:
            return JsonResponse({"error": f"requirements_csv_path: {err_msg}"}, status=400)
        req_path = str(resolved)
    if pre_path:
        resolved, err_msg = validate_import_path(pre_path)
        if err_msg:
            return JsonResponse({"error": f"prerequisites_csv_path: {err_msg}"}, status=400)
        pre_path = str(resolved)

    try:
        result = legacy_load_department_files_exact(
            requirements_csv_path=req_path,
            prerequisites_csv_path=pre_path,
        )
        log_audit_event(
            request,
            action="db.import_legacy_exact",
            status="success",
            details=_with_meeting_patterns(
                {
                    "requirements_csv_path": req_path or "",
                    "prerequisites_csv_path": pre_path or "",
                },
                result,
            ),
        )
        return JsonResponse(result)
    except ValueError as exc:
        log_audit_event(
            request,
            action="db.import_legacy_exact",
            status="error",
            details={
                "requirements_csv_path": req_path or "",
                "prerequisites_csv_path": pre_path or "",
            },
            error_text=str(exc),
        )
        return JsonResponse({"error": str(exc)}, status=400)
    except IntegrityError as exc:
        # The import ran in one transaction, so nothing of it was saved.
        log_audit_event(
            request,
            action="db.import_legacy_exact",
            status="error",
            details={
                "requirements_csv_path": req_path or "",
                "prerequisites_csv_path": pre_path or "",
            },
            error_text=str(exc),
        )
        return JsonResponse({"error": _import_refused(request, exc)}, status=400)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
def db_preview_term_sections_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err

    csv_path = str(payload.get("csv_path", "")).strip()
    source_tag = str(payload.get("source_tag", "other")).strip().lower()
    default_programs_raw = payload.get("default_programs", [])

    if not csv_path:
        return JsonResponse({"error": "csv_path is required"}, status=400)
    if source_tag not in {"department", "other"}:
        return JsonResponse({"error": "source_tag must be 'department' or 'other'"}, status=400)
    if not isinstance(default_programs_raw, list):
        return JsonResponse({"error": "default_programs must be a list"}, status=400)
    try:
        default_programs = sorted(
            {
                normalized
                for value in default_programs_raw
                if (normalized := normalize_section_program(value))
            }
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    resolved, err_msg = validate_import_path(csv_path)
    if err_msg:
        return JsonResponse({"error": f"csv_path: {err_msg}"}, status=400)
    csv_path = str(resolved)

    try:
        result = preview_term_sections_from_csv(
            csv_path=csv_path,
            source_tag=source_tag,
            default_programs=default_programs,
        )
        impact = result.get("impact", {})
        sections_count = int(impact.get("sections_unique", result.get("sections_in_file", 0)) or 0)
        result.setdefault("sections_in_file", sections_count)
        result.setdefault(
            "meeting_rows_in_file",
            int(impact.get("meeting_rows_unique", result.get("total_rows", 0)) or 0),
        )
        result["confirmation_phrase"] = str(
            result.get("expected_confirmation") or f"IMPORT {sections_count}"
        )
        result["can_import"] = bool(result.get("can_import", True)) and sections_count > 0
        return JsonResponse(result)
    except (ValueError, FileNotFoundError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.import_term_sections")
def db_import_term_sections_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err

    csv_path = str(payload.get("csv_path", "")).strip()
    source_tag = str(payload.get("source_tag", "other")).strip().lower()
    default_programs_raw = payload.get("default_programs", [])
    confirmation_value = payload.get("confirm", "")
    confirmation = confirmation_value if isinstance(confirmation_value, str) else ""
    preview_fingerprint_value = payload.get("preview_fingerprint", "")
    preview_fingerprint = (
        preview_fingerprint_value if isinstance(preview_fingerprint_value, str) else ""
    )

    if not csv_path:
        return JsonResponse({"error": "csv_path is required"}, status=400)
    if source_tag not in {"department", "other"}:
        return JsonResponse({"error": "source_tag must be 'department' or 'other'"}, status=400)
    if not isinstance(default_programs_raw, list):
        return JsonResponse({"error": "default_programs must be a list"}, status=400)
    if len(preview_fingerprint) != 64 or any(
        char not in "0123456789abcdef" for char in preview_fingerprint
    ):
        return JsonResponse(
            {
                "error": "A valid preview fingerprint is required; run Preview again",
                "code": "preview_required",
            },
            status=400,
        )
    try:
        default_programs = sorted(
            {
                normalized
                for value in default_programs_raw
                if (normalized := normalize_section_program(value))
            }
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    resolved, err_msg = validate_import_path(csv_path)
    if err_msg:
        return JsonResponse({"error": f"csv_path: {err_msg}"}, status=400)
    csv_path = str(resolved)

    try:
        # Recalculate against the current database. A browser preview never
        # authorizes an import after its file or DB impact has changed.
        preview = preview_term_sections_from_csv(
            csv_path=csv_path,
            source_tag=source_tag,
            default_programs=default_programs,
        )
        impact = preview.get("impact", {})
        sections_count = int(impact.get("sections_unique", preview.get("sections_in_file", 0)) or 0)
        expected_confirmation = f"IMPORT {sections_count}"
        fresh_fingerprint = str(preview.get("preview_fingerprint", ""))
        if sections_count <= 0 or not bool(preview.get("can_import", True)):
            return JsonResponse(
                {
                    "ok": False,
                    "error": "Import is blocked by the current preview",
                    "preview": preview,
                },
                status=409,
            )
        if fresh_fingerprint != preview_fingerprint:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "The file or section data changed after Preview; run Preview again",
                    "code": "preview_stale",
                },
                status=409,
            )
        if confirmation != expected_confirmation:
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"Type {expected_confirmation} to confirm this import",
                    "confirmation_phrase": expected_confirmation,
                },
                status=400,
            )

        result = import_term_sections_from_csv(
            csv_path=csv_path,
            source_tag=source_tag,
            default_programs=default_programs,
            expected_preview_fingerprint=preview_fingerprint,
            backup_before_import=True,
        )
        result.setdefault("ok", True)
        backup = result.get("backup")
        if not isinstance(backup, dict) or backup.get("ok") is not True:
            raise ValueError("Import completed without valid backup metadata")
        log_audit_event(
            request,
            action="db.import_term_sections",
            status="success",
            details={
                "csv_path": csv_path,
                "source_tag": source_tag,
                "default_programs": default_programs,
                "sections_in_file": sections_count,
                "backup_file": backup.get("backup_file", backup.get("backup_path", "")),
            },
        )
        return JsonResponse(result)
    except BackupMissing:
        raise  # answered by needs_backup
    except Exception as exc:
        preview_stale = "Import preview is stale; run preview again" in str(exc)
        client_error = isinstance(exc, ValueError | FileNotFoundError)
        log_audit_event(
            request,
            action="db.import_term_sections",
            status="error",
            details={
                "csv_path": csv_path,
                "source_tag": source_tag,
                "default_programs": default_programs,
            },
            error_text=str(exc),
        )
        payload = {
            "error": (
                str(exc)
                if client_error or preview_stale
                else "Section import failed. Review the server audit log and retry."
            )
        }
        if preview_stale:
            payload["code"] = "preview_stale"
        elif not client_error:
            payload["code"] = "import_failed"
        status = 409 if preview_stale else 400
        if not preview_stale and not client_error:
            status = 500
        return JsonResponse(payload, status=status)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
def db_preview_oracle_plan_view(request: HttpRequest) -> JsonResponse:
    uploaded_file = request.FILES.get("file")
    program = request.POST.get("program", "").strip()
    encoding = request.POST.get("encoding", "windows-1256").strip() or "windows-1256"

    if not uploaded_file:
        return JsonResponse({"error": "file is required"}, status=400)
    if not program:
        return JsonResponse({"error": "program is required"}, status=400)

    # File size check: 5 MB max
    max_size = 5 * 1024 * 1024
    if uploaded_file.size and uploaded_file.size > max_size:
        return JsonResponse(
            {"error": f"File too large ({uploaded_file.size} bytes). Maximum is 5 MB."},
            status=400,
        )

    # File extension validation
    allowed_extensions = {".csv", ".tsv", ".txt", ".dat"}
    file_name = uploaded_file.name or ""
    file_ext = ("." + file_name.rsplit(".", 1)[-1]).lower() if "." in file_name else ""
    if file_ext not in allowed_extensions:
        return JsonResponse(
            {
                "error": f"Unsupported file extension '{file_ext}'. Allowed: {', '.join(sorted(allowed_extensions))}"
            },
            status=400,
        )

    try:
        raw_bytes = uploaded_file.read()
        content = raw_bytes.decode(encoding)
    except (UnicodeDecodeError, LookupError) as exc:
        return JsonResponse({"error": f"Encoding error: {exc}"}, status=400)

    try:
        result = preview_oracle_plan(
            program=program,
            encoding=encoding,
            content=content,
        )
        return JsonResponse(result)
    except (ValueError, FileNotFoundError, OSError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.import_oracle_plan")
def db_import_oracle_plan_view(request: HttpRequest) -> JsonResponse:
    _invalidate_course_catalogue()
    payload, err = _parse_json_body(request)
    if err:
        return err
    program = str(payload.get("program", "")).strip()
    rows = payload.get("rows", [])
    replace_existing = bool(payload.get("replace_existing", False))

    if not program:
        log_audit_event(
            request,
            action="db.import_oracle_plan",
            status="error",
            error_text="missing program",
        )
        return JsonResponse({"error": "program is required"}, status=400)
    if not rows:
        log_audit_event(
            request,
            action="db.import_oracle_plan",
            status="error",
            details={"program": program},
            error_text="no rows provided",
        )
        return JsonResponse({"error": "rows are required"}, status=400)

    try:
        result = import_oracle_plan_from_rows(
            program=program,
            rows=rows,
            replace_existing=replace_existing,
        )
        log_audit_event(
            request,
            action="db.import_oracle_plan",
            status="success",
            details=_with_meeting_patterns(
                {
                    "program": program,
                    "replace_existing": replace_existing,
                    "requirements_upserted": result.get("requirements_upserted", 0),
                    "prerequisites_inserted": result.get("prerequisites_inserted", 0),
                    "courses_upserted": result.get("courses_upserted", 0),
                },
                result,
            ),
        )
        return JsonResponse(result)
    except ValueError as exc:
        log_audit_event(
            request,
            action="db.import_oracle_plan",
            status="error",
            details={"program": program},
            error_text=str(exc),
        )
        return JsonResponse({"error": str(exc)}, status=400)
    except IntegrityError as exc:
        # The import ran in one transaction, so nothing of it was saved.
        log_audit_event(
            request,
            action="db.import_oracle_plan",
            status="error",
            details={"program": program},
            error_text=str(exc),
        )
        return JsonResponse({"error": _import_refused(request, exc)}, status=400)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.backup_snapshot")
def db_backup_snapshot_view(request: HttpRequest) -> JsonResponse:
    result = create_backup_snapshot()
    if made := result.get("backup_made"):
        result["message"] = (
            f"آخر نسخة احتياطية بتاريخ {made['ar']}، وقد جرى التحقق منها باستعادتها."
            if _is_arabic(request)
            else f"The last backup is from {made['en']}. It was proven by restoring it."
        )
    log_audit_event(
        request,
        action="db.backup_snapshot",
        status="success",
        details={"backup_file": result.get("backup_file", "")},
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def db_integrity_report_view(request: HttpRequest) -> JsonResponse:
    result = run_integrity_checks()
    advice = result.get("advice")
    if (
        _is_arabic(request)
        and isinstance(advice, dict)
        and "meeting_patterns_not_eligible" in advice
    ):
        advice["meeting_patterns_not_eligible"] = MEETING_PATTERN_ADVICE_AR
    log_audit_event(
        request,
        action="db.integrity_report",
        status="success",
        details={
            "ok": result.get("ok", False),
            "issues_count": len(result.get("issues", []))
            if isinstance(result.get("issues"), list)
            else 0,
            # Votes on rows that may no longer hold one (Section Planning
            # lists them as clear-only).
            "meeting_patterns_not_eligible": int(
                result.get("meeting_patterns_not_eligible", 0) or 0
            ),
        },
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def db_list_external_courses_view(request: HttpRequest) -> JsonResponse:
    return JsonResponse(list_external_courses())


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("db.delete_external_courses")
def db_delete_external_courses_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err
    confirm = str(payload.get("confirm", ""))
    if confirm != "DELETE":
        log_audit_event(
            request,
            action="db.delete_external_courses",
            status="error",
            error_text="missing confirm=DELETE",
        )
        return JsonResponse({"error": "Confirmation required: send confirm=DELETE"}, status=400)

    raw_ids = payload.get("course_ids")
    try:
        course_ids = [int(x) for x in raw_ids] if isinstance(raw_ids, list) else None
    except (ValueError, TypeError):
        return JsonResponse({"error": "course_ids must be a list of integers"}, status=400)

    result = delete_external_courses(course_ids=course_ids)
    log_audit_event(
        request,
        action="db.delete_external_courses",
        status="success",
        details={
            "course_ids": course_ids,
            "courses_deleted": result.get("courses_deleted", 0),
        },
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_GET
def db_programme_capacities_view(request: HttpRequest) -> JsonResponse:
    """A programme's requirement rows and their saved seat limits (read-only).

    ``program`` is matched as ``section_limits`` matches it (case and spaces
    aside) and answered in its stored spelling: the panel saves for exactly the
    programme it loaded. Each row carries its course name, so two courses that
    share a code read as two courses.
    """
    raw = (request.GET.get("program") or "").strip()
    if not raw:
        return JsonResponse({"error": "program is required"}, status=400)
    program = known_programmes().get(normalize_code(raw), "")
    rows = list(
        ProgrammeRequirement.objects.filter(program=program)
        .values("course_code", "course_name", "credit_hours", "max_capacity")
        .order_by("course_code")
        if program
        else []
    )
    return JsonResponse({"ok": True, "program": program or normalize_code(raw), "rows": rows})


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@throttle(max_calls=20, window_seconds=120)
def db_save_programme_limits_view(request: HttpRequest) -> JsonResponse:
    """Preview, then save, seat limits for the ONE programme the panel loaded.

    Section Planning's write path (``section_limits.save_limits``) with DB
    Admin's shape: one programme, no widening, super admins only. The body,
    answers and audit rows are the same as Section Planning's; each audit row
    says ``"source": "db_admin"``.
    """
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {"ok": False, "code": "invalid_json", "error": "Invalid JSON"}, status=400
        )
    actor, actor_role = audit_actor(request)
    result = save_limits(
        body,
        LimitSaveContext(
            actor_username=actor,
            actor_role=actor_role,
            endpoint=request.path,
            method=str(request.method),
            source=SOURCE_DB_ADMIN,
        ),
        one_programme=True,
    )
    return JsonResponse(result.body, status=result.status)


# ── Elective Catalogue & Mapping ────────────────────────────────────


@role_required(ROLE_SUPER_ADMIN)
@require_POST
@needs_backup("elective.catalogue.import")
def elective_catalogue_import_view(request: HttpRequest) -> JsonResponse:
    """Import elective course catalogue from tab-separated content.

    Expects JSON body: ``{"programme": "AI", "content": "...tsv..."}``
    TSV columns: Code, Name, Req (prerequisites), Cat, T, L, C
    """
    _invalidate_course_catalogue()
    payload, err = _parse_json_body(request)
    if err:
        return err

    programme = str(payload.get("programme", "")).strip().upper()
    content = str(payload.get("content", "")).strip()
    if not programme or not content:
        return JsonResponse({"error": "programme and content required"}, status=400)

    import csv as _csv

    rows = []
    reader = _csv.reader(content.splitlines(), delimiter="\t")
    for line in reader:
        if len(line) < 2:
            continue
        code = line[0].strip()
        if not code or code.upper() == "CODE":
            continue  # skip header
        name = line[1].strip() if len(line) > 1 else ""
        prereqs = line[2].strip() if len(line) > 2 else ""
        category = line[3].strip() if len(line) > 3 else ""
        credit_hours = int(line[6]) if len(line) > 6 and line[6].strip().isdigit() else 3
        rows.append(
            {
                "course_code": code,
                "course_name": name,
                "prerequisites": prereqs,
                "category": category,
                "credit_hours": credit_hours,
            }
        )

    result = import_elective_catalogue(programme, rows)
    log_audit_event(
        request,
        action="elective.catalogue.import",
        status="success",
        details=result,
    )
    return JsonResponse(result)


@login_required(login_url="login")
@role_required(ROLE_ADVISOR)  # curriculum config: not for students
@require_GET
def elective_catalogue_list_view(request: HttpRequest) -> JsonResponse:
    """List all elective courses for a programme."""
    from core.models import ElectiveCourse

    programme = (request.GET.get("programme") or "").strip().upper()
    data = list(
        ElectiveCourse.objects.order_by("programme", "course_code", "id").values(
            "id",
            "course_code",
            "course_name",
            "programme",
            "category",
            "credit_hours",
            "prerequisites_csv",
        )
    )
    if programme:
        # The replacement writer accepts the curriculum's base catalogue too.
        # Return exactly one checkbox per canonical code, preferring the same
        # exact-programme owner as publication validation.
        variants = programme_variants(programme)
        choices = {}
        for row in sorted(data, key=lambda row: normalize_code(row["programme"]) != programme):
            owner, code = normalize_code(row["programme"]), normalize_code(row["course_code"])
            if owner in variants and code:
                choices.setdefault(code, {**row, "programme": owner, "course_code": code})
        data = [choices[code] for code in sorted(choices)]
    return JsonResponse({"ok": True, "items": data, "count": len(data)})


@login_required(login_url="login")
@role_required(ROLE_SUPER_ADMIN)  # destructive: replaces a programme/term's elective mappings
@require_POST
def elective_mapping_set_view(request: HttpRequest) -> JsonResponse:
    """Set elective-to-placeholder mappings for a term.

    Expects JSON: ``{"academic_year": "1448", "term": 1, "programme": "AI",
    "mappings": [{"placeholder_code": "AI1", "course_code": "AI461"}, ...]}``
    """
    payload, err = _parse_json_body(request)
    if err:
        return err

    try:
        result = set_elective_term_mapping(
            payload.get("academic_year"),
            payload.get("term"),
            payload.get("programme"),
            payload.get("mappings"),
        )
    except ElectiveMappingError as exc:
        return JsonResponse(exc.as_dict(), status=400)

    transaction.on_commit(
        lambda: log_audit_event(
            request,
            action="elective.mapping.set",
            status="success",
            details=result,
        )
    )
    return JsonResponse(result)


@login_required(login_url="login")
@role_required(ROLE_ADVISOR)  # curriculum config: not for students
@require_GET
def elective_mapping_list_view(request: HttpRequest) -> JsonResponse:
    """List current elective mappings for a term/programme."""
    from core.models import ElectiveTermMapping

    year = (request.GET.get("academic_year") or "").strip()
    term = request.GET.get("term")
    programme = (request.GET.get("programme") or "").strip().upper()

    qs = ElectiveTermMapping.objects.select_related("elective").all()
    if year:
        qs = qs.filter(academic_year=year)
    if term:
        if term not in {"1", "2", "3"}:
            return JsonResponse({"ok": False, "error": "term must be 1, 2 or 3"}, status=400)
        qs = qs.filter(term=int(term))

    data = []
    for m in qs.order_by("programme", "placeholder_code", "elective__course_code"):
        owner = normalize_code(m.programme)
        # This is an editor of one publication scope, so base publications stay
        # separate. Catalogue fallback does not make their rows part of a clear.
        if programme and owner != programme:
            continue
        data.append(
            {
                "id": m.id,
                "academic_year": m.academic_year,
                "term": m.term,
                "programme": owner,
                "placeholder_code": normalize_code(m.placeholder_code),
                "elective_id": m.elective_id,
                "course_code": normalize_code(m.elective.course_code),
                "course_name": m.elective.course_name,
                "prerequisites_csv": m.elective.prerequisites_csv,
            }
        )
    return JsonResponse({"ok": True, "items": data, "count": len(data)})


@login_required(login_url="login")
@role_required(ROLE_ADVISOR)  # curriculum config: not for students
@require_GET
def elective_placeholders_view(request: HttpRequest) -> JsonResponse:
    """List elective placeholder codes from ProgrammeRequirement for a programme.

    Only actual programme elective slots; Free/University Elective courses are
    ordinary courses, not placeholders.
    """
    programme = (request.GET.get("programme") or "").strip().upper()
    if not programme:
        return JsonResponse({"error": "programme required"}, status=400)

    qs = ProgrammeRequirement.objects.order_by("programme_term", "course_code")

    items = [
        {
            "course_code": normalize_code(pr.course_code),
            "type": pr.type,
            "programme_term": pr.programme_term,
            "credit_hours": pr.credit_hours,
        }
        for pr in qs
        if normalize_code(pr.program) == programme and is_elective_slot(pr.type)
    ]
    return JsonResponse({"ok": True, "items": items, "count": len(items)})
