"""A class timetable for somebody whose role covers only a part of it.

They see the timetable itself: its boards, courses, times, rooms and teachers. The page
is built from the few fields named here, never from the workspace's full answer with
fields taken away: no student, count, note, evidence or job is ever read for it.
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from core.models import DeliveryBoard, SectionPlacement, TermSectionMeeting, TimetableScenario
from core.services.access import guards
from core.services.access.catalogue import TIMETABLE_VIEW
from core.services.access.refusals import describe, is_arabic
from core.services.access.resolver import access_of
from core.services.access.targets import scenario_areas
from core.sidebar_context import get_sidebar_context

_DAYS = {
    "SUN": (0, "Sunday", "الأحد"),
    "MON": (1, "Monday", "الاثنين"),
    "TUE": (2, "Tuesday", "الثلاثاء"),
    "WED": (3, "Wednesday", "الأربعاء"),
    "THU": (4, "Thursday", "الخميس"),
}


def _teachers(scenario_id: int) -> dict[int, str]:
    """The name each section is taught under; free text where no person is linked."""
    from core.services.section_teacher_assignment import section_teacher_display
    from core.services.timetable_flags import is_one_teacher_active

    if is_one_teacher_active():
        shown = section_teacher_display(scenario_id)
        return {pk: str(row.get("name") or "") for pk, row in shown.items() if row}
    rows = TermSectionMeeting.objects.filter(
        term_section__placements__board__scenario_id=scenario_id
    ).values_list("term_section_id", "instructor")
    return {pk: name for pk, name in rows if name}


def _boards(scenario_id: int, arabic: bool) -> list[dict[str, Any]]:
    teachers = _teachers(scenario_id)
    classes: dict[int, list[dict[str, Any]]] = {}
    for row in SectionPlacement.objects.filter(board__scenario_id=scenario_id).values(
        "board_id",
        "term_section_id",
        "term_section__course_code",
        "term_section__course_name",
        "term_section__section",
        "day",
        "start_time",
        "end_time",
        "room",
    ):
        order, name, name_ar = _DAYS.get(str(row["day"]).upper()[:3], (9, row["day"], row["day"]))
        classes.setdefault(row["board_id"], []).append(
            {
                "order": (order, str(row["start_time"]), str(row["term_section__course_code"])),
                "day": name_ar if arabic else name,
                "start": row["start_time"],
                "end": row["end_time"],
                "course": row["term_section__course_code"],
                "name": row["term_section__course_name"],
                "section": row["term_section__section"],
                "room": row["room"],
                "teacher": teachers.get(row["term_section_id"], ""),
            }
        )
    boards = DeliveryBoard.objects.filter(scenario_id=scenario_id).order_by("display_order", "pk")
    return [
        {
            "label": board["label"],
            "program": ", ".join(
                filter(None, map(str.strip, str(board["program"] or "").split(",")))
            ),
            "term": board["nominal_term"],
            "classes": sorted(classes.get(board["pk"], []), key=lambda one: one["order"]),
        }
        for board in boards.values("pk", "label", "program", "nominal_term")
    ]


@login_required(login_url="login")
@require_GET
def timetable_part_page(request: HttpRequest, scenario_id: int) -> HttpResponse:
    """The timetable without anything about students."""
    scenario = (
        TimetableScenario.objects.filter(pk=scenario_id)
        .values("name", "academic_year", "term")
        .first()
    )
    if scenario is None:
        raise Http404
    if not guards.is_partial(request):
        # Covered whole: the workspace is the place for it.
        return redirect(f"{reverse('timetable_workspace_page')}?scenario={scenario_id}")
    arabic = is_arabic(request)
    area = scenario_areas([scenario_id])[scenario_id]
    mine = access_of(request.user)
    guards.partial_built(request)
    return render(
        request,
        "core/timetable_part.html",
        {
            **get_sidebar_context(request),
            "timetable": scenario,
            "covers": describe(area, arabic=arabic),
            "yours": describe(
                {pair for pair in area if mine.touches(TIMETABLE_VIEW, {pair})}, arabic=arabic
            ),
            "boards": _boards(scenario_id, arabic),
        },
    )
