"""Exam timetables for reading: for somebody who may look but not change.

The builder (``exam_views.exam_timetable_page``) is an editor. Whoever may change no
exam timetable, or opens one their roles cover only in part, reads it here: days,
times, courses and rooms. The page is built from the few fields named here, never from
the saved result with fields taken away. Counts of students are shown to somebody who
covers the whole timetable; the student lists have their own page and their own check.
"""

from __future__ import annotations

import re
from typing import Any

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from core.models import ExamTimetableRun
from core.services.access import guards
from core.services.access.catalogue import EXAMS_EDIT, EXAMS_ROSTERS, EXAMS_VIEW
from core.services.access.refusals import describe, is_arabic
from core.services.access.resolver import Access, enabled, pairs_of
from core.services.access.targets import exam_run_area, exam_run_areas, runs_touched
from core.services.days_said import WEEKDAYS
from core.services.exam_department_export import (
    DepartmentExportUnavailable,
    day_weekday,
    department_export_options,
)
from core.services.exam_run_schema import ExamRunDisplayPayload, load_normalised_run
from core.services.exam_run_store import term_of_run
from core.services.exam_sections import terms_to_show
from core.services.exam_student_export import arabic_names_of
from core.sidebar_context import get_sidebar_context

RUNS_PER_PAGE = 15
_OVERFLOW = "OVERFLOW"
_IN_A_WEEK = re.compile(r"[Ww](\d+)[-\s]")


@login_required(login_url="login")
@never_cache
@require_GET
def exam_read_page(request: HttpRequest) -> HttpResponse:
    """The saved exam timetables this person may open, last saved first."""
    if not enabled():
        return redirect("exam_timetable_page")
    mine = guards.access(request)
    runs = (
        ExamTimetableRun.objects.filter(runs_touched(mine, EXAMS_VIEW))
        .order_by("-saved_at", "-id")
        .values("id", "label", "saved_at")
    )
    page = Paginator(runs, RUNS_PER_PAGE).get_page(request.GET.get("page"))
    rows: list[dict[str, Any]] = [dict(row) for row in page.object_list]
    areas = exam_run_areas(row["id"] for row in rows)
    for row in rows:
        area = areas[row["id"]]
        row["covers"] = describe(area, arabic=is_arabic(request))
        row["whole"] = mine.covers(EXAMS_VIEW, area)
        row["exam_term"] = term_of_run(row["id"], row["saved_at"])
    return render(
        request,
        "core/exam_read_list.html",
        {**get_sidebar_context(request), "runs": rows, "page": page},
    )


@login_required(login_url="login")
@never_cache
@require_GET
def exam_read_run(request: HttpRequest, run_id: int) -> HttpResponse:
    """One saved exam timetable: when and where each exam is."""
    if not enabled():
        return redirect(f"{reverse('exam_timetable_page')}?run={run_id}")
    run = ExamTimetableRun.objects.filter(pk=run_id).first()
    if run is None:
        raise Http404
    mine, area = guards.access(request), exam_run_area(run_id)
    if mine.covers(EXAMS_EDIT, area):
        # Theirs to change: the builder is the place for it.
        return redirect(f"{reverse('exam_timetable_page')}?run={run_id}")
    whole = mine.covers(EXAMS_VIEW, area)
    guards.partial_built(request)
    arabic = is_arabic(request)
    result = load_normalised_run(run)
    exams = _exams(result, mine, whole=whole, arabic=arabic)
    only_mine = not whole and request.GET.get("show") != "all"
    return render(
        request,
        "core/exam_read.html",
        {
            **get_sidebar_context(request),
            "run": {"id": run.pk, "label": run.label, "saved_at": run.saved_at},
            **terms_to_show(result),
            "whole": whole,
            "readable": result.get("status") == "ok",
            "covers": describe(area, arabic=arabic),
            "yours": describe(mine.part_of(EXAMS_VIEW, area), arabic=arabic),
            "only_mine": only_mine,
            "days": _days([exam for exam in exams if exam["mine"] or not only_mine], arabic),
            "figures": _figures(result) if whole else None,
            "files": _department_files(result, mine, arabic=arabic),
            "has_lists": mine.touches(EXAMS_ROSTERS, area),
        },
    )


def _programmes_of(entry: dict[str, Any], result: ExamRunDisplayPayload) -> set[tuple[str, str]]:
    """The programme and group pairs that sit this exam, where the run recorded them."""
    snapshot = result.get("operations_snapshot")
    courses = snapshot.get("courses") if isinstance(snapshot, dict) else None
    course = courses.get(entry.get("course_code")) if isinstance(courses, dict) else None
    counts = course.get("program_counts") if isinstance(course, dict) else None
    if isinstance(counts, list):
        return {
            (str(item.get("program") or ""), str(item.get("gender") or ""))
            for item in counts
            if isinstance(item, dict)
        }
    return {(str(program), "") for program in entry.get("programs") or []}


def _exams(
    result: ExamRunDisplayPayload, mine: Access, *, whole: bool, arabic: bool
) -> list[dict[str, Any]]:
    schedule = [row for row in result.get("schedule") or [] if isinstance(row, dict)]
    names: dict[str, str] = {}
    if arabic:
        names = arabic_names_of(
            (
                str(row.get("course_code") or ""),
                str(row.get("source_course_code") or ""),
                str(row.get("course_name") or ""),
            )
            for row in schedule
        )
    exams = []
    for row in schedule:
        rooms = {
            (str(room.get("building") or ""), str(room.get("room_code") or ""))
            for room in row.get("rooms") or []
            if isinstance(room, dict) and room.get("room_code") not in {None, "", "UNASSIGNED"}
        }
        # A pair whose group was not recorded counts when either group is theirs.
        is_mine = whole or any(
            mine.touches(EXAMS_VIEW, pairs_of([program], gender))
            for program, gender in _programmes_of(row, result)
        )
        exam = {
            "slot": row.get("slot_index") if isinstance(row.get("slot_index"), int) else 10**6,
            "day": str(row.get("day") or ""),
            "period": str(row.get("period") or ""),
            "code": str(row.get("course_code") or ""),
            "name": names.get(str(row.get("course_code"))) or row.get("course_name") or "",
            "online": bool(row.get("is_online")),
            "rooms": [code for _building, code in sorted(rooms)],
            "mine": is_mine,
        }
        if whole:
            exam["students"] = _number(row.get("enrolled_count"))
        exams.append(exam)
    return sorted(exams, key=lambda exam: (exam["slot"], exam["code"]))


def _days(exams: list[dict[str, Any]], arabic: bool) -> list[dict[str, Any]]:
    days: dict[str, list[dict[str, Any]]] = {}
    for exam in exams:
        days.setdefault(exam["day"], []).append(exam)
    unplaced = "دون موعد" if arabic else "No time yet"
    return [
        {"name": unplaced if day in {"", _OVERFLOW} else _day_name(day, arabic), "exams": rows}
        for day, rows in sorted(days.items(), key=lambda item: item[0] in {"", _OVERFLOW})
    ]


def _day_name(day: str, arabic: bool) -> str:
    """A day as the student lists say it: W2-Sun is "Week 2, Sunday". Another name stays as it is."""
    week, weekday = _IN_A_WEEK.match(day), day_weekday(day)
    if weekday is None:
        return day
    name = WEEKDAYS[weekday][arabic]
    if week is None:
        return name
    return f"الأسبوع {week[1]}، {name}" if arabic else f"Week {week[1]}, {name}"


def _number(value: object) -> str:
    return f"{value:,}" if isinstance(value, int) else "–"


def _figures(result: ExamRunDisplayPayload) -> dict[str, Any]:
    held = result.get("qa")
    qa: dict[str, Any] = dict(held) if isinstance(held, dict) else {}
    figures = {
        "exams": len(result.get("schedule") or []),
        "students": result.get("students_count"),
        "clashes": qa.get("conflict_count"),
        "over_limit": qa.get("students_over_limit_per_day"),
    }
    return {
        **{name: _number(value) for name, value in figures.items()},
        "some": {name: bool(value) for name, value in figures.items()},
    }


def _department_files(
    result: ExamRunDisplayPayload, mine: Access, *, arabic: bool
) -> dict[str, Any]:
    """The department files offered here: the person's own programmes only."""
    try:
        options = department_export_options(
            dict(result),
            "ar" if arabic else "en",
            lambda program, gender: mine.covers(EXAMS_VIEW, pairs_of([program], gender)),
        )
    except DepartmentExportUnavailable:
        return {}
    return options if options["departments"] else {}
