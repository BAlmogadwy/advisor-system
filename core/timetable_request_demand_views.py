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

from core.services import real_sections, registration_day
from core.services import timetable_request_demand as counts
from core.services import timetable_request_demand_copy as copy
from core.services import timetable_request_demand_page as pages
from core.services import timetable_request_staff_copy as scopy
from core.services.section_register import registered_term
from core.sidebar_context import get_sidebar_context
from core.staff_timetable_request_views import _begin, _not_found


def _back(reach: pages.Reach, department: str, one: bool, language: str) -> dict[str, str] | None:
    """Where the page was opened from, for a window without room for two things beside each other:
    ``one`` course from the list of them, a department from all of them."""
    t = copy.strings(language)
    if one:
        named = "" if department == reach.own else department
        address = pages.sums_address(department=named)
        return {"url": f"{address}#{pages.COURSES_ANCHOR}", "text": t["tab_courses"]}
    if department and not reach.own:
        address = pages.sums_address()
        return {"url": f"{address}#{pages.DEPARTMENTS_ANCHOR}", "text": t["all_departments"]}
    return None


def _can_move(sidebar: dict[str, object], term: real_sections.Term) -> bool:
    """Whether the page that moves students between sections is theirs, and about this term: it
    shows the term that has registrations, which may still be the one that is running."""
    return bool(sidebar["can_section_moves"]) and registered_term() == tuple(term)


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
    course = counts.course_key(request.GET.get("course"))
    context = {**get_sidebar_context(request), "language": language, "t": copy.strings(language)}
    if request.GET.get("beside"):
        # One course, for the panel beside the others, and nothing else of the page.
        one = pages.one_course(demand, reach, department, course, language)
        if one is None:
            return _not_found(request, language)
        context["can_move"] = _can_move(context, demand.term)
        return render(request, "core/partials/rqd_course.html", {**context, "one": one})
    if department:
        page = pages.department(demand, reach, department, language, course=course)
    else:
        page = pages.overview(demand, reach, language, course=course)
    last_day = registration_day.of_planned_term()
    return render(
        request,
        "core/timetable_request_demand.html",
        {
            **context,
            # Somebody whose account has no programme is told so, and not shown empty tables.
            "unreachable": ""
            if reach.departments
            else scopy.strings(language)["empty_NO_DEPARTMENTS"],
            "place": pages.place(reach, department, language),
            "choices": pages.choices(reach, language),
            "term": copy.term_text(*demand.term, language),
            "department": department,
            "back": _back(reach, department, bool(page["chosen"]), language),
            "can_move": bool(page["chosen"]) and _can_move(context, demand.term),
            "last_day": copy.day_html(last_day, language) if last_day else "",
            "is_over": registration_day.is_over(last_day),
            "page": page,
        },
    )
