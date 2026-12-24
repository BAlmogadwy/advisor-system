"""Whom an exam timetable covers, read from its saved contents.

``record_exam_area`` is called by ``ExamTimetableRun.save`` and by the one place
that rewrites a run (``exam_run_store.overwrite_run``), in their transaction.
"""

from __future__ import annotations

import json
from typing import Any

from django.db import transaction

SIDES = ("M", "F")


def area_of(result: Any) -> frozenset[tuple[str, str]] | None:
    """The (programme, side) pairs of a saved result, or None when it cannot say.

    An empty list means "everyone", as the enrolment query reads it: ``*`` is the
    whole college. A malformed scope or an unknown side gives None, and a run
    without an area is open to a superuser only.
    """
    scope = result.get("enrollment_scope") if isinstance(result, dict) else None
    if not isinstance(scope, dict):
        return None
    programmes, sections = scope.get("programs"), scope.get("sections")
    if not isinstance(programmes, list) or not isinstance(sections, list):
        return None
    if any(not isinstance(value, str) for value in [*programmes, *sections]):
        return None
    codes = {value.strip().upper() for value in programmes} or {"*"}
    sides = {value.strip().upper() for value in sections} or set(SIDES)
    if "" in codes or not sides <= set(SIDES):
        return None
    return frozenset((code, side) for code in codes for side in sides)


def refresh_exam_areas() -> int:
    """Read every saved run again, and answer how many had to be put right."""
    from core.models import ExamTimetableRun

    changed = 0
    # One run at a time: a saved result can be several megabytes.
    for run_id in list(ExamTimetableRun.objects.order_by("pk").values_list("pk", flat=True)):
        with transaction.atomic():
            run = ExamTimetableRun.objects.select_for_update().filter(pk=run_id)
            for text in run.values_list("result_json", flat=True):
                changed += record_exam_area(run_id, text)
    return changed


def record_exam_area(run_id: int, result_json: str, *, using: str | None = None) -> bool:
    """Keep whom this run covers; whether that was something new."""
    from core.models import ExamRunArea

    try:
        area = area_of(json.loads(result_json or "{}"))
    except (TypeError, ValueError, RecursionError):
        area = None
    rows = ExamRunArea.objects.using(using) if using else ExamRunArea.objects.all()
    held = set(rows.filter(run_id=run_id).values_list("programme", "side"))
    wanted = {pair for pair in area or () if len(pair[0]) <= 32}
    if held == wanted:
        return False
    rows.filter(run_id=run_id).delete()
    rows.bulk_create(
        [ExamRunArea(run_id=run_id, programme=code, side=side) for code, side in sorted(wanted)]
    )
    return True
