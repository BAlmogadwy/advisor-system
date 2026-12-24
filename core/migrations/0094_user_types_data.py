"""The departments and programmes, and whom each saved exam timetable covers.

Data only, in its own migration: PostgreSQL refuses to alter a table that has rows
waiting for a foreign-key check in the same transaction.
"""

import json

from django.db import migrations

from core.services.access.structure import ensure_structure


def _area_of(result):
    """As ``core.services.access.exam_area.area_of`` read a run when this was written."""
    scope = result.get("enrollment_scope") if isinstance(result, dict) else None
    if not isinstance(scope, dict):
        return set()
    programmes, sections = scope.get("programs"), scope.get("sections")
    if not isinstance(programmes, list) or not isinstance(sections, list):
        return set()
    if any(not isinstance(value, str) for value in [*programmes, *sections]):
        return set()
    codes = {value.strip().upper() for value in programmes} or {"*"}
    sides = {value.strip().upper() for value in sections} or {"M", "F"}
    if "" in codes or not sides <= {"M", "F"}:
        return set()
    return {(code, side) for code in codes for side in sides if len(code) <= 32}


def fill(apps, schema_editor):
    ensure_structure(
        apps.get_model("core", "Department"),
        apps.get_model("core", "Programme"),
        apps.get_model("core", "AccessLock"),
    )
    run_model = apps.get_model("core", "ExamTimetableRun")
    area_model = apps.get_model("core", "ExamRunArea")
    # One run at a time: a saved result can be several megabytes.
    for run_id in list(run_model.objects.order_by("pk").values_list("pk", flat=True)):
        text = run_model.objects.filter(pk=run_id).values_list("result_json", flat=True).get()
        try:
            area = _area_of(json.loads(text or "{}"))
        except (TypeError, ValueError, RecursionError):
            area = set()
        area_model.objects.bulk_create(
            [
                area_model(run_id=run_id, programme=code, side=side)
                for code, side in sorted(area)
            ],
            ignore_conflicts=True,
        )


class Migration(migrations.Migration):
    dependencies = [("core", "0093_user_types")]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
