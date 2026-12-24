"""Additional department downloads; the existing master export is unchanged."""

from __future__ import annotations

import json
from io import BytesIO

from django.http import FileResponse, HttpRequest, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from core.exam_views import _require_exam_access
from core.models import ExamTimetableRun
from core.services.access import guards
from core.services.access.catalogue import EXAMS_VIEW
from core.services.access.resolver import enabled, pairs_of
from core.services.exam_department_export import (
    Covers,
    DepartmentExportUnavailable,
    department_export_options,
    export_department_workbooks,
)
from core.services.exam_run_schema import load_normalised_run


def _own_programmes(request: HttpRequest) -> Covers | None:
    """For somebody whose roles do not cover the whole timetable: the programmes and
    groups the files may be made for."""
    if not enabled():
        return None
    mine = guards.access(request)
    guards.partial_built(request)
    return lambda program, gender: mine.covers(EXAMS_VIEW, pairs_of([program], gender))


@require_GET
def exam_department_options_view(request, run_id: int):
    deny = _require_exam_access(request)
    if deny:
        return deny
    try:
        run = ExamTimetableRun.objects.get(pk=run_id)
        options = department_export_options(
            load_normalised_run(run),
            request.GET.get("language", "en"),
            _own_programmes(request),
        )
    except ExamTimetableRun.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Run not found"}, status=404)
    except DepartmentExportUnavailable as exc:
        return JsonResponse({"ok": False, "code": exc.code, "error": str(exc)}, status=409)
    return JsonResponse({"ok": True, **options})


@require_POST
def exam_department_export_view(request, run_id: int):
    deny = _require_exam_access(request)
    if deny:
        return deny
    try:
        if len(request.body) > 32768:
            raise ValueError("Export options are too large.")
        payload = json.loads(request.body)
        run = ExamTimetableRun.objects.get(pk=run_id)
        content, filename, content_type = export_department_workbooks(
            run, payload, _own_programmes(request)
        )
    except ExamTimetableRun.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Run not found"}, status=404)
    except DepartmentExportUnavailable as exc:
        return JsonResponse({"ok": False, "code": exc.code, "error": str(exc)}, status=409)
    except (ValueError, UnicodeDecodeError) as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    response = FileResponse(
        BytesIO(content), as_attachment=True, filename=filename, content_type=content_type
    )
    response["Cache-Control"] = "private, no-store"
    return response
