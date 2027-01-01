"""What the page of an advisor's students says beside the roster.

`list_students_by_advisor` is the roster, as the export and the assistant read it too. The page adds
what only its reader needs, for all the students it lists at once and never for one at a time:

* ``waiting``: what a student waits for from staff, which is a change of their timetable, an answer
  to what they said of it, or to a question the assistant passed on. Each kind comes through the
  scope of its own page, so nobody reads here of a case they cannot open there, and a case is late
  from the same day on as everywhere;
* ``this_term``: the courses that add up to the hours of the list;
* ``shown_name``: the student's name as a page writes it;
* ``course_names``: by programme, what these courses and the missing ones are called in the reader's
  language. In one programme a code is one course; CS111 is another one in the next.

The page is a help: a part that fails is logged and left out, and never takes the list with it.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from typing import Any, TypeVar

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AdvisorEscalation,
    Course,
    ProgrammeRequirement,
    StudentCourse,
    TimetableFeedback,
    TimetableRequest,
)
from core.services import readable_names
from core.services import timetable_feedback_staff as feedback_staff
from core.services import timetable_request_staff as request_staff
from core.services import timetable_request_wait as wait
from core.services.advisor_inbox import visible_cases
from core.services.course_identity import SharedCodes
from core.services.rbac import get_user_scope
from core.services.student_helpers import normalize_code
from core.services.student_sections import arabic_term_section_course_names

logger = logging.getLogger(__name__)

Row = dict[str, Any]
T = TypeVar("T")
#: The student, the reference of the case, and when it came to staff.
Case = tuple[int, str, datetime]

#: Where the next step is staff's. A question waits until an advisor has answered it.
_FEEDBACK_WAITS = (*feedback_staff.WAITING_ON_STAFF, TimetableFeedback.Status.FORWARDED)
_QUESTION_WAITS = (AdvisorEscalation.Status.OPEN, AdvisorEscalation.Status.ASSIGNED)


def _or(otherwise: T, part: Callable[..., T], *args: Any, **named: Any) -> T:
    try:
        return part(*args, **named)
    except Exception:  # noqa: BLE001 - a part of the page must never take the list down
        logger.exception("the students of an advisor: %s failed", part.__name__)
        return otherwise


# ---------------------------------------------------------------------------
# What a student waits for
# ---------------------------------------------------------------------------


def _requests(user: Any, scope: Mapping[str, Any], students: Collection[int]) -> list[Case]:
    cases = request_staff.visible_to(request_staff.staff_of(user, scope)).filter(
        student_id__in=students, status__in=sorted(wait.WITH_STAFF)
    )
    found = list(cases.values_list("pk", "student_id", "reference", "created_at"))
    again = wait.came_again(TimetableRequest.objects.filter(pk__in=[case[0] for case in found]))
    return [(student, ref, again.get(pk, sent)) for pk, student, ref, sent in found]


def _feedback(user: Any, scope: Mapping[str, Any], students: Collection[int]) -> list[Case]:
    cases = feedback_staff.visible_to(feedback_staff.staff_of(user, scope))
    waits = cases.filter(student_id__in=students, status__in=_FEEDBACK_WAITS)
    return list(waits.values_list("student_id", "reference", "created_at"))


def _questions(user: Any, scope: Mapping[str, Any], students: Collection[int]) -> list[Case]:
    waits = visible_cases(user, scope).filter(student_id__in=students, status__in=_QUESTION_WAITS)
    return list(waits.values_list("student_id", "reference", "created_at"))


#: Each kind: the setting that switches it on, the page of one case, and what reads them.
_KINDS: tuple[tuple[str, str, str, Callable[..., list[Case]]], ...] = (
    ("requests", "TIMETABLE_REQUESTS_ENABLED", "staff_timetable_request", _requests),
    ("feedback", "TIMETABLE_FEEDBACK_ENABLED", "staff_timetable_feedback_case", _feedback),
    ("questions", "STUDENT_ADVISOR_V2_ENABLED", "advisor_inbox_case", _questions),
)


def waiting(user: Any, students: Collection[int], now: datetime) -> dict[int, list[Row]]:
    """What each of ``students`` waits for from staff that ``user`` may open, the longest first."""
    scope = get_user_scope(user)
    today = timezone.localdate(now)
    found: dict[int, list[Row]] = defaultdict(list)
    nothing: list[Case] = []
    for kind, switch, page, read in _KINDS:
        if not getattr(settings, switch, False):
            continue
        for student, reference, came in _or(nothing, read, user, scope, students):
            day = timezone.localdate(came)
            found[student].append(
                {
                    "kind": kind,
                    "url": reverse(page, args=[reference]),
                    "days": max(0, (today - day).days),
                    "late": wait.late_from(day) <= today,
                }
            )
    for cases in found.values():
        cases.sort(key=lambda case: -case["days"])
    return found


# ---------------------------------------------------------------------------
# Their courses, and what they are called
# ---------------------------------------------------------------------------


def courses_of_this_term(students: Collection[int]) -> dict[int, list[Row]]:
    """The courses each of ``students`` is registered in, the largest first."""
    found: dict[int, list[Row]] = defaultdict(list)
    for student, code, hours in StudentCourse.objects.filter(
        student_id__in=students, status=StudentCourse.Status.STUDYING
    ).values_list("student_id", "course__course_code", "course__credit_hours"):
        found[student].append({"code": normalize_code(code), "hours": hours or 0})
    for courses in found.values():
        courses.sort(key=lambda course: (-course["hours"], course["code"]))
    return found


def course_names(
    wanted: Mapping[str, Collection[str]], *, arabic: bool
) -> dict[str, dict[str, str]]:
    """What the plan of each programme calls these of its courses, by programme and code.

    In Arabic the registrar's name comes first. The course table has one name for a code: it is
    asked last, and not for a code of two courses."""
    codes = {code for found in wanted.values() for code in found}
    if not codes:
        return {}
    plans: dict[str, dict[str, str]] = defaultdict(dict)
    for programme, code, name in ProgrammeRequirement.objects.filter(
        course_code__in=codes
    ).values_list("program", "course_code", "course_name"):
        plans[normalize_code(programme)][normalize_code(code)] = str(name or "").strip()
    table = {
        normalize_code(code): str(name or "").strip()
        for code, name in Course.objects.filter(course_code__in=codes).values_list(
            "course_code", "description"
        )
    }
    shared = SharedCodes(codes)
    registrar = arabic_term_section_course_names(codes) if arabic else {}
    names: dict[str, dict[str, str]] = {}
    for programme, found in wanted.items():
        plan = plans[normalize_code(programme)]
        theirs = shared.in_arabic(programme) if arabic else {}
        names[programme] = {
            code: readable_names.course_name(name)
            for code in sorted(found)
            if (
                name := theirs.get(code)
                or registrar.get(code)
                or plan.get(code)
                or ("" if code in shared else table.get(code, ""))
            )
        }
    return names


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------


def complete(answer: dict[str, Any], user: Any, *, arabic: bool) -> dict[str, Any]:
    """``answer`` of `list_students_by_advisor`, with what the page says beside each student."""
    items: list[Row] = answer.get("items") or []
    students = [item["student_id"] for item in items]
    nothing: dict[int, list[Row]] = {}
    waits = _or(nothing, waiting, user, students, timezone.now()) if students else nothing
    courses = _or(nothing, courses_of_this_term, students) if students else nothing
    wanted: dict[str, set[str]] = defaultdict(set)
    for item in items:
        student = item["student_id"]
        item["shown_name"] = readable_names.person_name(item.get("name"))
        item["waiting"] = waits.get(student, [])
        item["this_term"] = courses.get(student, [])
        missing = item.get("high_priority_missing_courses") or []
        wanted[str(item.get("program") or "")].update(
            [course["code"] for course in item["this_term"]],
            [normalize_code(course["course_code"]) for course in missing],
        )
    names: dict[str, dict[str, str]] = {}
    answer["course_names"] = _or(names, course_names, wanted, arabic=arabic)
    return answer


__all__ = ["complete", "course_names", "courses_of_this_term", "waiting"]
