"""The page that adds the timetable requests up: the college, or one department.

IT ONLY LOOKS. One GET, which changes nothing. No student is named on it: its links lead to the
list of requests, which shows each person the students they may open.

WHO. The route is wrapped in ``login_required(role_required(ROLE_ADVISOR))`` in urls.py, like the
list. Whoever is in charge of programmes reads the departments of those programmes: somebody with
one department its own page, somebody with more the departments side by side and a page for each.
A department that is not theirs is not found. An advisor is in charge of students and of no
programme, so their own sums stand on their list, course by course: the page sends them there.
"""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from core.services import registration_day
from core.services import timetable_request_demand as counts
from core.services import timetable_request_demand_copy as copy
from core.services import timetable_request_demand_page as pages
from core.services import timetable_request_staff_copy as scopy
from core.services.timetable_request_copy import last_day_text
from core.sidebar_context import get_sidebar_context
from core.staff_timetable_request_views import _begin, _not_found


@never_cache
@require_GET
def demand_view(request: HttpRequest) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    if not staff.sees_department:
        return redirect(pages.own_list_by_course())
    demand = counts.read(timezone.now())
    reach = pages.reach_of(staff, demand, language)
    department = str(request.GET.get("department") or "").strip().upper()
    if department and department not in reach.departments:
        return _not_found(request, language)
    department = department or reach.own
    everything = request.GET.get("all") == "1"
    if department:
        course = counts.course_key(request.GET.get("course"))
        page = pages.department(
            demand, reach, department, language, course=course, everything=everything
        )
    else:
        page = pages.overview(demand, reach, language, everything=everything)
    last_day = registration_day.of_planned_term()
    return render(
        request,
        "core/timetable_request_demand.html",
        {
            **get_sidebar_context(request),
            "language": language,
            "t": copy.strings(language),
            # Somebody whose account has no programme is told so, and not shown empty tables.
            "unreachable": ""
            if reach.departments
            else scopy.strings(language)["empty_NO_DEPARTMENTS"],
            "place": pages.place(reach, department, language),
            "term": copy.term_text(*demand.term, language),
            "department": department,
            # Back to the departments side by side, for whoever has more than one.
            "others": bool(department) and not reach.own,
            "last_day": last_day_text(last_day, language) if last_day else "",
            "page": page,
        },
    )
