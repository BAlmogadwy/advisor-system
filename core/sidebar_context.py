"""
core/sidebar_context.py
Shared helper that builds the sidebar permission context variables.
Import and call `get_sidebar_context(request)` in any view that
renders a template including the sidebar partial.
"""

import logging
from typing import Any, cast

from django.conf import settings
from django.http import HttpRequest

from core.models import AdvisorEscalation, Student, TimetableFeedback
from core.services.access import menu
from core.services.access.catalogue import (
    EXTENSIONS_VIEW,
    REQUESTS_ANSWER,
    REQUESTS_VIEW,
    STUDENTS_VIEW,
)
from core.services.access.display import role_list
from core.services.access.refusals import is_arabic
from core.services.access.resolver import access_of, enabled, is_named_superuser
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    ensure_scope_schema,
    get_user_scope,
)
from core.services.readable_names import person_name
from core.services.timetable_feedback_workflow import unread_q

logger = logging.getLogger(__name__)

#: The roles the staff side of timetable feedback and of timetable requests is for.
_FEEDBACK_STAFF_ROLES = frozenset({ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR, ROLE_ADVISOR})
#: The roles the advisor inbox's `role_required(ROLE_ADVISOR)` lets in.
_INBOX_ROLES = frozenset({ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR, ROLE_ADVISOR})


def get_sidebar_context(request: HttpRequest) -> dict[str, object]:
    """Return the template context variables needed by sidebar.html."""
    ensure_role_groups()
    ensure_scope_schema()
    scope = get_user_scope(request.user)
    role = str(scope.get("role", ROLE_ADVISOR))
    is_student = role == ROLE_STUDENT
    # Who may do everything where the roles are switched off.
    runs_the_site = role == ROLE_SUPER_ADMIN
    # Who answers students: by the abilities, or by the older single role.
    access = access_of(request.user) if enabled() else None
    answers_students = role in _FEEDBACK_STAFF_ROLES
    reads_cases = role in _INBOX_ROLES
    moves_students = adds_requests_up = role in {ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR}
    # Somebody who reads requests and answers none has the sums in the place of the list, which
    # nothing waits in for them. The page of the sums leads to it.
    only_reads = False
    # An advisor who sees the students they advise and no other: the list of them is their own
    # page, beside the dashboard, and not one of the reports on a department.
    own_students_only = role == ROLE_ADVISOR
    if access is not None:
        own_students_only = access.has(STUDENTS_VIEW) and not access.has_area(STUDENTS_VIEW)
        answers_students = reads_cases = access.has(REQUESTS_VIEW)
        moves_students = access.has_area(STUDENTS_VIEW)
        adds_requests_up = access.has_area(REQUESTS_VIEW)
        only_reads = adds_requests_up and not access.has(REQUESTS_ANSWER)
    feedback_staff = answers_students and bool(settings.TIMETABLE_FEEDBACK_ENABLED)
    # The timetables students send to their advisor: the same rules, their own switch.
    requests_on = bool(settings.TIMETABLE_REQUESTS_ENABLED)
    requests_staff = answers_students and requests_on
    # The questions the virtual advisor passes to a person: their inbox, for the
    # roles that may open it, while students can send them (the same setting).
    advisor_inbox = reads_cases and bool(getattr(settings, "STUDENT_ADVISOR_V2_ENABLED", False))
    # What waits on this person behind each of these links: one COUNT each, behind
    # the same settings.
    requests_waiting = _requests_waiting_on(request, scope) if requests_staff else 0
    feedback_waiting = _feedback_waiting_on(request, scope) if feedback_staff else 0
    cases_waiting = _escalations_waiting(request, scope) if advisor_inbox else 0
    services = (
        _student_services(request, is_student, scope.get("student_id"))
        if settings.EXTENSIONS_ENABLED
        else {}
    )

    match = request.resolver_match
    return {
        "role": role,
        "narrow_menu": match is not None and match.url_name in _TOOL_PAGES,
        "user_advisor_id": str(scope.get("advisor_id", "")),
        "can_admin_advisors": runs_the_site,
        "own_students_only": own_students_only,
        "can_view_portfolio": role in {ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR, ROLE_ADVISOR},
        "can_graduation_planning": runs_the_site,
        "can_db_admin": runs_the_site,
        "can_set_registration_day": runs_the_site,
        "can_exam_timetable": role in {ROLE_SUPER_ADMIN, ROLE_EXAM_COMMITTEE},
        "can_delete_exam_timetable": runs_the_site,
        "can_section_planning": role in {ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR},
        "can_section_moves": moves_students,
        "can_timetable_feedback_staff": feedback_staff,
        "timetable_feedback_staff_count": feedback_waiting,
        "can_timetable_requests_staff": requests_staff,
        "can_request_demand": adds_requests_up and requests_on,
        "only_reads_requests": only_reads,
        "timetable_requests_staff_count": requests_waiting,
        "can_advisor_inbox": advisor_inbox,
        "advisor_inbox_waiting": cases_waiting,
        # The three together, for where their links are hidden: the heading of the
        # closed "Advising" section and a phone's menu button.
        "advising_waiting": requests_waiting + feedback_waiting + cases_waiting,
        **({} if access is None else menu.flags(access)),
        # Only for the accounts a setting names; no query while it is empty.
        "can_open_as_student": _may_open_as_student(request),
        "can_read_portal": is_named_superuser(request.user, settings.PORTAL_HELPER_USERS),
        "my_roles": [] if access is None else role_list(access, arabic=is_arabic(request)),
        # Who the account is of: a student signs in with a number, and is a person with a name.
        "account_name": _student_name(scope.get("student_id")) if is_student else "",
        # A setting decides, not a query: staff pages pay nothing.
        **(_my_requests(request, scope.get("student_id"), services) if is_student else {}),
        **services,
    }


#: The tools that use the whole window: their pages start with the narrow menu of icons. Whoever
#: opens the menu there has it open on all of them (the first script of base.html).
_TOOL_PAGES = frozenset(
    {
        "exam_rosters_page",
        "exam_timetable_page",
        "timetable_workspace_graph_page",
        "timetable_workspace_page",
        "timetable_workspace_split_page",
    }
)

#: The pages of what a student asked for: one entry of the menu stands for them all.
_ASKED_PAGES = (
    "/student/requests/",
    "/student/timetable-requests/",
    "/student/timetable-feedback/",
)


def _my_requests(
    request: HttpRequest, student_id: object, services: dict[str, object]
) -> dict[str, object]:
    """The one entry a student has for everything they asked for: whether there is anything to ask
    for, how many hold something they have not seen (one indexed query for each kind, for that
    student only), and whether one of its pages is open."""
    from core.services import student_asks

    links = cast(list[dict[str, Any]], services.get("service_links") or [])
    unread = int(str(services.get("services_waiting") or 0))
    if settings.TIMETABLE_REQUESTS_ENABLED:
        unread += _unread_requests(student_id)
    if settings.TIMETABLE_FEEDBACK_ENABLED:
        unread += _unread_feedback(student_id)
    return {
        "can_my_requests": student_asks.any_on() or bool(links),
        "my_requests_unread": unread,
        "my_requests_open": request.path.startswith(_ASKED_PAGES)
        or any(link["active"] for link in links),
    }


def _student_services(
    request: HttpRequest, is_student: bool, student_id: object
) -> dict[str, object]:
    """The links of the student services with what waits behind each: a student's own, or the lists
    a member of staff may open. Those pages go by the roles alone: while the older rules decide,
    only the superuser gets in, and only the superuser sees the links."""
    # Imported here, like the counts below: every page draws the sidebar.
    from core.services.extensions import menu as services

    language = "ar" if is_arabic(request) else "en"
    links: list[dict[str, Any]] = []
    may_set = False
    try:
        if is_student:
            links = services.of_student(int(str(student_id)), language) if student_id else []
        else:
            access = access_of(request.user)
            if enabled() or access.is_superuser:
                links = services.of_staff(access, language)
                may_set = access.has(EXTENSIONS_VIEW)
    except Exception:  # noqa: BLE001 - a link of the menu must never break the page
        logger.exception("student services: the links of the menu failed")
        links = []
    for link in links:
        link["active"] = request.path.startswith(str(link["url"]))
    return {
        "service_links": links,
        "services_waiting": sum(int(link["waiting"]) for link in links),
        "can_extensions": may_set,
    }


def _may_open_as_student(request: HttpRequest) -> bool:
    # Imported here: that page draws this sidebar.
    from core.student_test_sign_in_views import tester_of

    return tester_of(request) is not None


def _student_name(student_id: object) -> str:
    if student_id is None:
        return ""
    found = Student.objects.filter(student_id=int(str(student_id)))
    return person_name(found.values_list("name", flat=True).first())


def _unread_feedback(student_id: object) -> int:
    """How many of the student's cases hold something they have not seen."""
    if student_id is None:
        return 0
    return TimetableFeedback.objects.filter(student_id=student_id).filter(unread_q()).count()


def _feedback_waiting_on(request: HttpRequest, scope: dict[str, object]) -> int:
    """How many feedback cases wait on this member of staff. A count that fails is
    logged and drawn as none: the sidebar must never take a page down with it."""
    # Imported here: the staff service pulls in the feedback services, which every
    # page that draws the sidebar would otherwise import too.
    from core.services import timetable_feedback_staff

    try:
        return timetable_feedback_staff.action_count(
            timetable_feedback_staff.staff_of(request.user, scope)
        )
    except Exception:  # noqa: BLE001 - a badge must never break the page
        logger.exception("timetable feedback: the staff count failed")
        return 0


def _unread_requests(student_id: object) -> int:
    """How many of the student's timetable requests hold something they have not seen."""
    if student_id is None:
        return 0
    from core.services.timetable_request import unread_count

    try:
        return unread_count(int(str(student_id)))
    except Exception:  # noqa: BLE001 - a badge must never break the page
        logger.exception("timetable requests: the unread count failed")
        return 0


def _requests_waiting_on(request: HttpRequest, scope: dict[str, object]) -> int:
    """How many timetable requests wait on this member of staff. Like the feedback
    count: a failure is logged and drawn as none."""
    from core.services import timetable_request_staff

    try:
        staff = timetable_request_staff.staff_of(request.user, scope)
        return timetable_request_staff.action_count(staff) if staff else 0
    except Exception:  # noqa: BLE001 - a badge must never break the page
        logger.exception("timetable requests: the staff count failed")
        return 0


#: An escalation waits for an advisor until one has answered it: once it needs
#: information it waits on the student, and once resolved or closed on nobody.
_WAITING_FOR_ADVISOR = (AdvisorEscalation.Status.OPEN, AdvisorEscalation.Status.ASSIGNED)


def _escalations_waiting(request: HttpRequest, scope: dict[str, object]) -> int:
    """How many escalated questions this person can see wait for an advisor,
    counted over the inbox's own scope (the one already read for the sidebar, so
    the count is the only query). A count that fails is logged and drawn as none:
    the sidebar must never take a page down with it."""
    # Imported here, like the feedback count: every page draws the sidebar.
    from core.services.advisor_inbox import visible_cases

    try:
        return (
            visible_cases(request.user, scope=scope).filter(status__in=_WAITING_FOR_ADVISOR).count()
        )
    except Exception:  # noqa: BLE001 - a badge must never break the page
        logger.exception("advisor inbox: the waiting count failed")
        return 0
