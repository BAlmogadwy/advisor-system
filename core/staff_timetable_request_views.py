"""The staff side of timetable requests: the list, one request, and what is done to it.

WHO. Every route is wrapped in ``login_required(role_required(ROLE_ADVISOR))`` in urls.py, so
students and the exam committee never reach a view. Inside, every request comes from
`timetable_request_staff.visible_to`: one outside a person's scope is not found, in the same
words as one that does not exist.

SWITCHES. With TIMETABLE_REQUESTS_ENABLED off nothing here exists. ACCEPTING and the pilot
programmes stop the sending, not the work on what was sent, so they are not read here.

WRITING. A request is one form: the marks, the words and the button pressed, with the version
of the request the page showed. Taken, it redirects back with a one-time notice. Refused, the
request is drawn again as it is now, with the sentence at the top and where it belongs, and
with what was marked and typed. The page's script saves each mark as it is made, at the same
address, asking for JSON, and gets back what follows from the answers then: the checks, the words
for the student and the week (`_outlook`). Without the script the Save button does that. Every
opening and every action goes to the audit log, and the request's own history keeps them too.
"""

from __future__ import annotations

import html
import logging
import re
import unicodedata
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse, QueryDict
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from core.models import (
    Department,
    Programme,
    Student,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestEvent,
    TimetableRequestMessage,
)
from core.services import course_sections
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services import timetable_request_demand as demand
from core.services import timetable_request_demand_copy as demand_copy
from core.services import timetable_request_demand_page as sums
from core.services import timetable_request_page as drawing
from core.services import timetable_request_staff as service
from core.services import timetable_request_staff_copy as scopy
from core.services.access import guards
from core.services.audit import log_audit_event
from core.services.class_week import held_together
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.services.days_said import moment
from core.services.planner_drafts import planning_term
from core.services.real_sections import Term
from core.services.staff_names import names_of_labels
from core.services.student_plan_page import plan_progress
from core.services.student_sections import cohort_of_student_section
from core.services.timetable_feedback_staff import (
    VIEWS_ONLY,
    may_open_student_record,
    students_advised_by,
    students_in,
)
from core.services.timetable_request_wait import LONG_WAIT_DAYS, came_again, is_late, late_q
from core.sidebar_context import get_sidebar_context
from core.staff_timetable_feedback_views import _date, _normalise_newlines, _students

logger = logging.getLogger(__name__)

S = TimetableRequest.Status
Kind = TimetableRequestChange.Kind
Answer = TimetableRequestChange.Answer
Event = TimetableRequestEvent.Kind
Author = TimetableRequestMessage.AuthorKind

#: The marker on this side's one-time notices, apart from the student pages' own.
NOTICE_TAG = "ttrs"
#: Requests on one page of the list. Each open one is checked against the registration on file.
PAGE_SIZE = 20
#: The longest name, number or reference the list searches for.
_SEARCH_MAX = 100
#: A reference as people type it: "ttr 2026 12".
_LOOSE_REFERENCE = re.compile(r"ttr[\s-]*(\d{4})[\s-]*(\d{1,9})", re.ASCII | re.IGNORECASE)
#: Open requests in one person's hands. Passed to the department, a request is in nobody's.
_IN_HAND = frozenset({S.IN_REVIEW, S.NEEDS_INFORMATION})
#: Refusals about text that was typed, which are shown at its field too.
_TEXT_CODES = frozenset({"BODY_REQUIRED", "BODY_TOO_LONG", "BODY_INVALID", "MESSAGE_REQUIRED"})
#: Refusals about the answer to one change.
_ANSWER_CODES = frozenset({"ANSWER_UNKNOWN", "NOT_ALL_MARKED", "REASON_REQUIRED"})
#: History entries the student made.
_STUDENT_EVENTS = frozenset(
    {
        Event.SUBMITTED,
        Event.STUDENT_REPLY,
        Event.STUDENT_FOLLOWUP,
        Event.CONFIRMED,
        Event.REOPENED,
        Event.WITHDRAWN,
        Event.REPLACED,
    }
)
#: History entries by which one side does its part and hands the request on.
_HANDING_ON = frozenset({Event.STAFF_MESSAGE, Event.FINISHED, Event.FORWARDED, Event.GIVEN_BACK})
#: Notices after which the request waits on somebody else, so the next one is offered.
_HANDED_ON = frozenset({"ASKED", "FINISHED", "FORWARDED", "GIVEN_BACK"})


# ---------------------------------------------------------------------------
# Shared
# ---------------------------------------------------------------------------


def _url(reference: str) -> str:
    return reverse("staff_timetable_request", args=[reference])


def _context(
    request: HttpRequest, language: str, *, whole_page: bool = True, **extra: Any
) -> dict[str, Any]:
    return {
        **(get_sidebar_context(request) if whole_page else {}),
        "language": language,
        "t": scopy.strings(language),
        **extra,
    }


def _unavailable(
    request: HttpRequest, language: str, *, status: int, message: object = None
) -> HttpResponse:
    context = _context(request, language)
    context["message"] = message or context["t"]["unavailable_body"]
    return render(request, "core/staff_timetable_request_unavailable.html", context, status=status)


def _begin(request: HttpRequest) -> tuple[str, service.Staff] | HttpResponse:
    """The page's language and the member of staff, or the response that ends the request."""
    language = copy.language_of(getattr(request, "LANGUAGE_CODE", ""))
    if not requests.enabled():
        return _unavailable(request, language, status=404)
    staff = service.staff_of(request.user)
    if staff is None:
        # role_required has already let only staff through; this is its backstop.
        return _unavailable(request, language, status=403)
    return language, staff


def _in_scope(staff: service.Staff, reference: object) -> TimetableRequest | None:
    """The request by its reference, within what ``staff`` may see now."""
    wanted = requests.request_reference(reference)
    return (
        service.visible_to(staff).filter(reference=wanted).select_related("handled_by").first()
        if wanted
        else None
    )


def _not_found(request: HttpRequest, language: str) -> HttpResponse:
    return _unavailable(
        request, language, status=404, message=scopy.refusal("CASE_NOT_FOUND", language)
    )


def _as_text(value: object) -> str:
    """A sentence of the copy deck as plain text, for a script or the clipboard."""
    return html.unescape(strip_tags(str(value)))


def _change_text(change: TimetableRequestChange, *, arrow: str = "") -> str:
    """ "M28 > M29" for a change of section, else the one section it is about."""
    if change.kind == Kind.CHANGE:
        return f"{change.from_section or '—'}{arrow}{change.to_section or '—'}"
    return change.to_section or change.from_section


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------


def _typed(query: QueryDict, name: str) -> str:
    return str(query.get(name) or "").replace("\x00", "").strip()[:_SEARCH_MAX]


@dataclass(frozen=True)
class _Filters:
    tab: str
    search: str
    final: bool
    page: str
    #: 'course' for the open requests course by course.
    view: str = ""
    #: What a link of the page that adds the requests up narrowed the list to: it opens the very
    #: requests that its number counted. ``way`` is a line of "What stands in the way".
    course: str = ""
    department: str = ""
    advisor: str = ""
    way: str = ""
    #: Only those that are late (`timetable_request_wait`).
    long: bool = False
    #: Only what the page of sums counts: a number of all its departments together leads here.
    counted: bool = False

    @classmethod
    def read(cls, query: QueryDict, staff: service.Staff) -> _Filters:
        tabs = service.tabs_of(staff)
        tab = str(query.get("tab") or "")
        way = _typed(query, "way").upper()
        return cls(
            tab=tab if tab in tabs else tabs[0],
            search=_typed(query, "q"),
            final=query.get("final") == "1",
            page=str(query.get("page") or "1"),
            view="course" if query.get("view") == "course" else "",
            course=demand.course_key(query.get("course")),
            # An advisor's list is their own students', of whatever department.
            department=_typed(query, "department").upper() if staff.sees_department else "",
            advisor=_typed(query, "advisor") if staff.sees_department else "",
            way=way if way in demand_copy.WAY else "",
            long=query.get("long") == "1",
            counted=query.get("counted") == "1" and staff.sees_department,
        )

    @property
    def by_course(self) -> bool:
        return self.view == "course" and self.tab in service.OPEN_TABS

    @property
    def narrowed(self) -> bool:
        return self.values_for() != self.cleared

    def linked(self, staff: service.Staff) -> bool:
        """Whether a link of the page of sums led here. An advisor has no such page: the numbers
        over their own list open what waits on them, of whatever term."""
        return bool(
            self.course
            or self.department
            or self.advisor
            or self.counted
            or (self.way and staff.sees_department)
        )

    def _counted_q(self, staff: service.Staff) -> Q:
        """What the sums count: the term being planned, and of the students somebody is in charge
        of, not one they only advise."""
        year, term = planning_term()
        q = Q(academic_year=year, term=term)
        if staff.sees_department:
            q &= Q(pk__in=service.in_area(staff).values("pk"))
        if self.course:
            q &= demand.asking_for(self.course)
        if self.department:
            programmes = Programme.objects.filter(department__code=self.department)
            students = students_in(list(programmes.values_list("code", flat=True)))
            q &= Q(student_id__in=students.values("student_id"))
        if self.advisor == sums.NO_ADVISOR:
            q &= service.unrouted_q()
        elif self.advisor:
            advised = students_advised_by(self.advisor)
            q &= Q(student_id__in=advised.values("student_id"))
        return q

    def q(self, staff: service.Staff, now: datetime) -> Q:
        """Everything but the tab, and but ``way``, which only the checks can tell."""
        q = self._counted_q(staff) if self.linked(staff) else Q()
        if self.search:
            # Digits as an Arabic keyboard types them are the same numbers.
            typed = "".join(
                str(unicodedata.decimal(c)) if c.isdecimal() else c for c in self.search
            )
            loose = _LOOSE_REFERENCE.fullmatch(typed)
            if loose:
                q &= Q(reference=f"TTR-{loose[1]}-{int(loose[2]):05d}")
            elif typed.isascii() and typed.isdigit():
                q &= Q(student_id=int(typed))
            else:
                named = Student.objects.filter(name__icontains=self.search)
                q &= Q(student_id__in=named.values("student_id"))
        if self.final:
            graduating = Student.objects.filter(status=EXPECTED_GRADUATE_STATUS)
            q &= Q(student_id__in=graduating.values("student_id"))
        if self.long:
            q &= late_q(now)
        return q

    @property
    def kept(self) -> dict[str, str]:
        """What a search leaves as it is."""
        values = {
            "tab": self.tab,
            "view": self.view,
            "course": self.course,
            "department": self.department,
            "advisor": self.advisor,
            "way": self.way,
            "long": "1" if self.long else "",
            "counted": "1" if self.counted else "",
        }
        return {key: value for key, value in values.items() if value}

    def values_for(self, **changes: object) -> dict[str, str]:
        """These filters with ``changes``, as an address names them."""
        values = {**self.kept, "q": self.search, "final": "1" if self.final else ""}
        values.update({key: str(value) for key, value in changes.items()})
        return {key: value for key, value in values.items() if value}

    def query_for(self, **changes: object) -> str:
        """The query string for these filters with ``changes``, for links."""
        return urlencode(self.values_for(**changes))

    @property
    def cleared(self) -> dict[str, str]:
        """The same tab, seen the same way, narrowed by nothing."""
        return {key: value for key, value in self.kept.items() if key in ("tab", "view")}


def _tags(
    case: TimetableRequest, student: Mapping[str, Any] | None, language: str, *, unrouted: bool
) -> list[dict[str, str]]:
    """What to know about a request before opening it, each in words."""
    t = scopy.strings(language)
    waiting = requests.is_open(case)
    held = {
        "sent_back": waiting and case.reopened_at is not None,
        "wrote": waiting
        and service.student_wrote_since(
            case.last_student_activity_at, case.last_staff_action_at, case.reopened_at
        ),
        "final_term": (student or {}).get("status") == EXPECTED_GRADUATE_STATUS,
        "unrouted": waiting and unrouted,
    }
    return [{"key": key, "label": t[key]} for key, on in held.items() if on]


def _verdict(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    report: checks.Report | None,
    language: str,
) -> dict[str, object]:
    """One cell: what the checks say while it is open, and what came of it afterwards. How many
    things there are to look at is enough to choose a request by: they are told where it opens."""
    if report is None:
        told = [change for change in changes if change.told_answer]
        if not told or case.status == S.WITHDRAWN:
            return {"state": "", "text": ""}
        done = sum(change.told_answer == Answer.DONE for change in told)
        words = scopy.text("done_of", language, done=copy.bdi(done), all=copy.bdi(len(changes)))
        return {"state": "done" if done else "none", "text": words}
    if all(change.answer for change in changes):
        # Nothing of it is left to register, whatever the checks say. That it was sent back is
        # said beside its status.
        text = "" if case.reopened_at else scopy.strings(language)["all_marked"]
        return {"state": "", "text": text}
    found = len(report.problems) + bool(report.untimed)
    if not found:
        return {"state": "done", "text": scopy.strings(language)["all_clear"]}
    full = sum(problem.code == checks.SECTION_FULL for problem in report.problems)
    if full == found:
        return {"state": "look", "text": scopy.seats_short_text(full, language)}
    return {"state": "look", "text": scopy.text("to_check", language, n=copy.bdi(found))}


def _hours(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    report: checks.Report | None,
) -> tuple[int, int]:
    """Registered hours and what the changes make of them: as things are now while the request
    is open, else when it was sent and as its answers left them. An expected timetable is none."""
    if report is not None:
        return report.hours_now, report.hours_after
    held = (case.held or {}).get("courses") or []
    before = sum(int(course.get("credits") or 0) for course in held if course.get("registered"))
    if not any(change.told_answer for change in changes) or case.status == S.WITHDRAWN:
        return before, int((case.facts or {}).get("hours") or 0)
    left = requests.week_after(case, changes)["courses"]
    return before, sum(int(course.get("credits") or 0) for course in left)


def _seats_named(
    case: TimetableRequest,
    student: Mapping[str, Any] | None,
    report: checks.Report | None,
    *,
    others: bool = False,
) -> tuple[Term, str] | None:
    """Whose seats are spoken of, the term and the side: the page then says how old the numbers
    are. None where no section is called full, and none of ``others`` is told with its seats."""
    if report is None:
        return None
    if not others and all(p.code != checks.SECTION_FULL for p in report.problems):
        return None
    side = cohort_of_student_section((student or {}).get("section"))
    return Term(str(case.academic_year), str(case.term)), side


def _seats_note(named: Sequence[tuple[Term, str] | None], language: str) -> object:
    """From which day those seats are, '' where none are spoken of."""
    told = [one for one in named if one is not None]
    if not told:
        return ""
    term = told[0][0]
    sides = sums.sides_among(side for its_term, side in told if its_term == term)
    return sums.seats_of_day(term, sides, language)


def _list_rows(
    staff: service.Staff, cases: Sequence[TimetableRequest], language: str, now: datetime
) -> list[dict[str, Any]]:
    students = _students({case.student_id for case in cases})
    reports = checks.check_many([case for case in cases if requests.is_open(case)])
    # Only the department answers for students whose advisor has no account.
    unrouted = (
        set(
            TimetableRequest.objects.filter(pk__in=[case.pk for case in cases])
            .filter(service.unrouted_q())
            .values_list("pk", flat=True)
        )
        if staff.sees_department and cases
        else set()
    )
    # Somebody else's request says whose. One whose handler can no longer act on it is nobody's.
    named = {
        case.pk
        for case in cases
        if case.status in _IN_HAND and case.handled_by_id not in (None, staff.user.pk)
    }
    if named:
        gone = TimetableRequest.objects.filter(pk__in=named).filter(service.handler_gone_q())
        named -= set(gone.values_list("pk", flat=True))
    came = came_again(TimetableRequest.objects.filter(pk__in=list(reports))) if reports else {}
    today = timezone.localdate(now)
    planned = planning_term()
    rows = []
    for case in cases:
        student = students.get(case.student_id)
        its_term = (str(case.academic_year), str(case.term))
        changes = list(case.changes.all())
        report = reports.get(case.pk)
        hours_now, hours_after = _hours(case, changes, report)
        rows.append(
            {
                "reference": case.reference,
                "url": _url(case.reference),
                "name": (student or {}).get("name") or "",
                "student_id": case.student_id,
                "programme": (student or {}).get("program") or case.program_at_submission,
                "tags": _tags(case, student, language, unrouted=case.pk in unrouted),
                "changes": [
                    {
                        "kind": drawing.KIND_KEY[change.kind],
                        "icon": drawing.KIND_ICON[change.kind],
                        "label": copy.kind_label(change.kind, language),
                        "code": change.course_code,
                        # The one they want, and of a drop the one they leave.
                        "section": change.to_section or change.from_section,
                        # The first page tells both, where there are two.
                        "sections": " › ".join(
                            filter(None, (change.from_section, change.to_section))
                        ),
                        # The hours beside it are without this one.
                        "off": (change.told_answer if report is None else change.answer)
                        == Answer.NOT_POSSIBLE,
                    }
                    for change in changes
                ],
                "hours_now": hours_now,
                "hours_after": hours_after,
                "check": _verdict(case, changes, report, language),
                "seats": _seats_named(case, student, report),
                # The page is headed by the term being planned: a request for another says so.
                "term": "" if its_term == planned else copy.term_text(*its_term, language),
                "sent": _date(case.created_at),
                "ago": scopy.ago_text(
                    max(0, (today - timezone.localdate(case.created_at)).days), language
                ),
                "late": is_late(case.status, came.get(case.pk, case.created_at), now),
                "status_code": case.status,
                "status": scopy.status_label(
                    case.status, language, mine=case.handled_by_id == staff.user.pk
                ),
                "handler": scopy.text("handled_by", language, name=scopy.person(_handler(case)))
                if case.pk in named
                else "",
            }
        )
    return rows


def _handler(case: TimetableRequest) -> str:
    person = case.handled_by
    return (person.get_full_name() if person else "") or case.handled_by_username


def _chips(
    filters: _Filters, staff: service.Staff, ticks: Sequence[Mapping[str, Any]], language: str
) -> list[dict[str, Any]]:
    """What a link narrowed the list to, each with a way to take it off. A tick that is on says
    so itself."""
    said = {(tick["name"], tick["value"]) for tick in ticks}
    chips: list[dict[str, Any]] = []

    def chip(name: str, label: object) -> None:
        chips.append({"label": label, "query": filters.query_for(**{name: ""})})

    if filters.course:
        course = copy.bdi(filters.course.replace("::", " · "))
        chip("course", demand_copy.text("chip_course", language, course=course))
    if filters.department:
        column = "name_ar" if language == "ar" else "name"
        rows = Department.objects.filter(code=filters.department)
        name = rows.values_list(column, flat=True).first() or filters.department
        label = demand_copy.text("chip_department", language, name=scopy.person(name))
        chip("department", label)
    if filters.advisor == sums.NO_ADVISOR:
        chip("advisor", demand_copy.strings(language)["unrouted"])
    elif filters.advisor:
        name = filters.advisor
        # The name of an advisor is told only to whoever reads requests of their students.
        theirs = students_advised_by(filters.advisor).values("student_id")
        if service.in_area(staff).filter(student_id__in=theirs).exists():
            name = sums.advisor_name(filters.advisor)
        chip("advisor", demand_copy.text("chip_advisor", language, name=scopy.person(name)))
    if filters.way and ("way", filters.way) not in said:
        ready = filters.way == demand.CLEAR
        words = demand_copy.strings(language)
        chip("way", words["ready"] if ready else demand_copy.way_label(filters.way, language))
    if filters.long and ("long", "1") not in said:
        chip("long", demand_copy.text("long", language, days=LONG_WAIT_DAYS))
    if filters.counted:
        chip("counted", copy.term_text(*planning_term(), language))
    return chips


def _meeting(staff: service.Staff, whole: demand.Demand, wanted: Q, line: str) -> set[uuid.UUID]:
    """The open requests that one line of "What stands in the way" counts."""
    seen = set(service.visible_to(staff).filter(wanted).values_list("pk", flat=True))
    found = demand.in_the_way(
        whole, [one for one in (*whole.requests, *whole.elsewhere) if one.pk in seen]
    )
    return {pk for pk, code in found.items() if demand_copy.way_line(code) == line}


#: What each tick over the list narrows it to, as the address names it.
_TICKS = {"final": ("final", "1"), "long": ("long", "1"), "ready": ("way", demand.CLEAR)}


def _ticks(
    staff: service.Staff,
    filters: _Filters,
    whole: demand.Demand | None,
    language: str,
    now: datetime,
) -> list[dict[str, Any]]:
    """What narrows the list at one press. Everybody has the students in their final term. An
    advisor also has those that are late and those that are ready to be registered, while there
    are any: whoever is in charge of programmes opens them from the page that adds the requests
    up. Each says how many it opens, where it opens exactly those."""
    on = {"final": filters.final, "long": filters.long, "ready": filters.way == demand.CLEAR}
    counted = _counted(staff, filters, whole, language, now)
    everything = {**filters.cleared, "tab": "action"}
    seen = filters.values_for()
    t = scopy.strings(language)
    names = {
        "final": t["final_term"] if counted else t["filter_final"],
        "long": t["filter_late"],
        "ready": demand_copy.strings(language)["ready"],
    }
    ticks = []
    for key, (name, value) in _TICKS.items():
        count, note = counted.get(key, (0, ""))
        if key != "final" and (staff.sees_department or not (on[key] or count)):
            continue
        ticks.append(
            {
                "key": key,
                "name": name,
                "value": value,
                "label": names[key],
                "on": on[key],
                "count": count if seen in (everything, {**everything, name: value}) else 0,
                "note": note,
            }
        )
    return ticks


def _counted(
    staff: service.Staff,
    filters: _Filters,
    whole: demand.Demand | None,
    language: str,
    now: datetime,
) -> dict[str, tuple[int, str]]:
    """The numbers of an advisor's ticks, by their key: of what waits on them, so they stand over
    that alone, and not beside what somebody looks for. The list is there to work on: numbers that
    fail are logged and left out, and never take it down."""
    if staff.sees_department or filters.tab != "action" or filters.search or filters.course:
        return {}
    try:
        waiting = list(service.in_tab(staff, "action").values_list("pk", flat=True))
        if not waiting:
            return {}
        return sums.advisor_counts(whole or demand.read(now, needs=False), waiting, language)
    except Exception:  # noqa: BLE001 - a number must never break the list
        logger.exception("timetable requests: the numbers of an advisor failed")
        return {}


@never_cache
@require_GET
def list_view(request: HttpRequest) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    now = timezone.now()
    filters = _Filters.read(request.GET, staff)
    wanted = filters.q(staff, now)
    linked = filters.linked(staff)
    t = scopy.strings(language)
    words = demand_copy.strings(language)
    # The sums read every request of the term: they are asked for only where they are needed.
    whole = demand.read(now, needs=False) if filters.by_course or filters.way else None
    if whole is not None and filters.way:
        wanted &= Q(pk__in=_meeting(staff, whole, wanted, filters.way))
    cases = service.in_tab(staff, filters.tab).filter(wanted)
    rows: list[dict[str, Any]] = []
    asked: dict[str, Any] | None = None
    elsewhere: object = ""
    seats: object = ""
    if filters.by_course and whole is not None:
        shown = set(cases.values_list("pk", flat=True))
        asked = sums.by_course(
            whole,
            [one for one in whole.requests if one.pk in shown],
            language,
            own=set(service.visible_to(staff).values_list("pk", flat=True)),
            only=filters.course,
            number=filters.page,
            reader="look" if not staff.may_act else "theirs" if staff.sees_department else "yours",
        )
        in_tab, number, last = len(shown), asked["number"], asked["pages"]
        seats = asked["seats"]
        left_out = sum(one.pk in shown for one in whole.elsewhere)
        if left_out:
            counted = demand_copy.requests_text(left_out, language)
            elsewhere = demand_copy.text("list_elsewhere", language, requests=counted)
    else:
        page = Paginator(
            cases.select_related("handled_by").prefetch_related("changes"), PAGE_SIZE
        ).get_page(filters.page)
        in_tab, number, last = page.paginator.count, page.number, page.paginator.num_pages
        rows = _list_rows(staff, list(page.object_list), language, now)
        seats = _seats_note([row["seats"] for row in rows], language)
    empty = service.why_nothing_is_visible(staff)
    # Where no request can reach this person, the notice says why, and "nothing is waiting on
    # you" would not be the reason.
    unreachable = empty in ("NO_ADVISOR_ID", "NO_DEPARTMENTS")
    year, term = planning_term()
    ticks = _ticks(staff, filters, whole, language, now)
    ticked = {(tick["name"], tick["value"]) for tick in ticks}
    return render(
        request,
        "core/staff_timetable_requests.html",
        _context(
            request,
            language,
            search=filters.search,
            # What a search leaves as it is. A tick is a field of the same form.
            kept={
                name: value for name, value in filters.kept.items() if (name, value) not in ticked
            },
            narrowed=filters.narrowed,
            ticks=ticks,
            tabs=[
                {
                    "key": tab,
                    "label": t[f"tab_{tab}"],
                    "count": in_tab
                    if tab == filters.tab
                    else service.in_tab(staff, tab).filter(wanted).count(),
                    "current": tab == filters.tab,
                    "query": filters.query_for(tab=tab),
                }
                for tab in service.tabs_of(staff)
            ],
            intro=t["list_intro" if staff.may_act else "list_intro_reader"],
            only_reads=not staff.may_act,
            late_means=scopy.text("late_means", language, days=copy.bdi(LONG_WAIT_DAYS)),
            words=words,
            views=[
                {
                    "key": view or "student",
                    "label": words[f"view_{view or 'student'}"],
                    "current": (view == "course") is filters.by_course,
                    "query": filters.query_for(view=view),
                }
                for view in ("", "course")
            ]
            if filters.tab in service.OPEN_TABS
            else [],
            chips=_chips(filters, staff, ticks, language),
            # Back to the sums, for whoever came from one of their links.
            back=sums.sums_address(department=filters.department, course=filters.course)
            if linked and staff.sees_department
            else "",
            rows=rows,
            asked=asked,
            elsewhere=elsewhere,
            seats=seats,
            # What waits on the reader is new, unless its status says otherwise.
            waits_on_reader=filters.tab == "action",
            verdict_label=t[
                {"finished": "col_answer", "all": "col_result"}.get(filters.tab, "col_checks")
            ],
            foot=(words if filters.by_course else t)["list_foot"]
            if filters.tab in service.OPEN_TABS
            else "",
            term=copy.term_text(year, term, language),
            pages=last,
            page_label=scopy.text("page_of", language, page=copy.bdi(number), pages=copy.bdi(last)),
            previous_query=filters.query_for(page=number - 1) if number > 1 else "",
            next_query=filters.query_for(page=number + 1) if number < last else "",
            unreachable=t[f"empty_{empty}"] if unreachable else "",
            empty_list=t["empty_filtered" if filters.narrowed else f"empty_{filters.tab}"],
            clear_query=urlencode(filters.cleared),
        ),
    )


# ---------------------------------------------------------------------------
# One request
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Opened:
    """One request with what its page is drawn from, read once."""

    case: TimetableRequest
    changes: list[TimetableRequestChange]
    student: Mapping[str, Any] | None
    #: What the checks say today; None of a request that is over.
    report: checks.Report | None
    colours: Mapping[str, int]
    language: str

    @classmethod
    def read(cls, case: TimetableRequest, language: str) -> _Opened:
        changes = list(case.changes.all())
        return cls(
            case=case,
            changes=changes,
            student=_students({case.student_id}).get(case.student_id),
            report=checks.check(case) if requests.is_open(case) else None,
            colours=drawing.hues(case, changes),
            language=language,
        )

    @property
    def opens(self) -> int | None:
        """The hour its weeks are drawn from: the same one, so that they can be compared."""
        now = self.report.times if self.report is not None else {}
        today = {"meetings": [meeting for times in now.values() for meeting in times]}
        return drawing.opens_at(self.case.held, self.case.asked, today)


def _rows(opened: _Opened, marks: service.Marks) -> list[dict[str, Any]]:
    """Each change with its mark: the one posted, or the one it has. Of a request that is over,
    what the student was told."""
    language, report = opened.language, opened.report
    t = scopy.strings(language)
    rows = []
    for change, row in zip(
        opened.changes,
        drawing.change_rows(opened.case, opened.changes, opened.colours, language),
        strict=True,
    ):
        if report is None:
            answer, reason = change.told_answer, change.told_reason
        else:
            answer, reason = marks.get(row["id"], (change.answer, change.answer_reason))
        already = ""
        if report is not None and change.course_code in report.already:
            already = t["already_dropped" if change.kind == Kind.DROP else "already"]
        expected = ""
        if row["expected"] and row["expected_section"]:
            expected = (
                t["as_expected"]
                if row["expected_section"] == change.to_section
                else scopy.text("expected_in", language, section=copy.bdi(row["expected_section"]))
            )
        rows.append(
            {
                **row,
                "answer": answer,
                "reason": reason,
                # A refused press is drawn with the marks it carried, which are not stored.
                "stored": f"{change.answer}:{change.answer_reason}",
                "state": drawing.STATE.get(answer, "wait"),
                # Nobody answers a request that was taken back.
                "answer_text": scopy.mark_text(answer, language)
                if answer or opened.case.status != S.WITHDRAWN
                else "",
                "reason_text": scopy.reason_label(reason, language),
                "legend": scopy.text("answer_for", language, course=copy.bdi(change.course_code)),
                "already": already,
                "expected_note": expected,
            }
        )
    return rows


def _checks_view(opened: _Opened) -> dict[str, Any] | None:
    case, language, report = opened.case, opened.language, opened.report
    if report is None:
        return None
    without = [c.course_code for c in opened.changes if c.answer == Answer.NOT_POSSIBLE]
    found_full = {
        str(change.pk): change.course_code
        for change in opened.changes
        if change.kind != Kind.DROP
        and change.answer == Answer.NOT_POSSIBLE
        and change.answer_reason == TimetableRequestChange.Reason.FULL
    }
    # For the problem of the section itself, not for another one of the same course.
    others = course_sections.instead(case, report, language, full=found_full.values())
    seats_told = any(one.seats for one in others.values())
    untimed = (
        scopy.text("check_untimed", language, courses=scopy.listed(report.untimed, language))
        if report.untimed
        else ""
    )
    seats = _seats_named(case, opened.student, report, others=seats_told)
    return {
        "problems": [
            {
                "text": scopy.problem_text(problem, language),
                "instead": others[problem.course].text
                if problem.code in course_sections.WANTING and problem.course in others
                else "",
                "clash": _clash(opened, problem, report) if problem.code == checks.CLASH else None,
            }
            for problem in report.problems
        ],
        "clashes": sum(problem.code == checks.CLASH for problem in report.problems),
        # Of every change, so that one which no longer has any loses its line.
        "others": [
            {
                "id": str(change.pk),
                "text": others[change.course_code].text
                if str(change.pk) in found_full and change.course_code in others
                else "",
            }
            for change in opened.changes
        ],
        "untimed": untimed,
        "fine": scopy.fine_lines(report, language),
        "seats": _seats_note([seats], language),
        "without": scopy.text("check_without", language, courses=scopy.listed(without, language))
        if without
        else "",
    }


def _clash(opened: _Opened, problem: checks.Problem, report: checks.Report) -> dict[str, Any]:
    """Two classes at one time: which sections, when they are both held, and the changes that
    would undo it if they were not possible either."""
    case, language = opened.case, opened.language
    other = problem.others[0]
    section = {
        str(course["code"]): str(course.get("section") or "")
        for course in (case.held or {}).get("courses") or []
    }
    placed = [
        change
        for change in opened.changes
        if change.kind != Kind.DROP and change.answer != Answer.NOT_POSSIBLE
    ]
    section.update({change.course_code: change.to_section for change in placed})
    together = held_together(report.times.get(problem.course, ()), report.times.get(other, ()))
    refused = any(change.answer == Answer.NOT_POSSIBLE for change in opened.changes)
    return {
        "where": scopy.text(
            "clash_where",
            language,
            course=copy.bdi(f"{problem.course} {section.get(problem.course, '')}".strip()),
            other=copy.bdi(f"{other} {section.get(other, '')}".strip()),
            times=copy.times_html([one.row for one in together], language),
        ),
        "ways_out": [
            {
                "id": str(change.pk),
                "label": scopy.text(
                    "refuse_too" if refused else "refuse",
                    language,
                    course=copy.bdi(change.course_code),
                ),
            }
            for change in placed
            if change.course_code in (problem.course, other)
        ],
    }


def _missing(changes: Sequence[TimetableRequestChange], language: str) -> str:
    """What still keeps the request from being finished, or ''. ``changes`` as they would be told."""
    marked = sum(bool(change.told_answer) for change in changes)
    if marked < len(changes):
        return scopy.plain("count_some", language, n=marked, all=len(changes))
    for change in changes:
        if change.told_answer == Answer.NOT_POSSIBLE and not change.told_reason:
            return scopy.plain("count_reason", language, course=change.course_code)
    return ""


def _outlook(opened: _Opened, marks: service.Marks, *, can_mark: bool) -> dict[str, Any]:
    """What follows from the answers, and is drawn again with every mark: what is still missing,
    the checks, the words the student will read, and the week they leave."""
    case, language = opened.case, opened.language
    changes = opened.changes
    if opened.report is not None:
        changes = drawing.as_marked(changes, marks)
    week = requests.week_after(case, changes)
    missing = _missing(changes, language) if can_mark else ""
    read = None
    if can_mark and not missing:
        read = {
            "headline": copy.outcome_text(changes, language),
            "rows": drawing.told_rows(changes, language),
            "same_time": drawing.same_time(changes, week, language),
        }
    if opened.report is not None:
        # The checks are of the times the classes have now, and the week beside them as well.
        week = drawing.at_times(week, opened.report.times)
    answered = can_mark or (
        opened.report is None
        and case.status != S.WITHDRAWN
        and any(change.told_answer for change in changes)
    )
    return {
        "can_mark": can_mark,
        "missing": missing,
        "read": read,
        "checked": _checks_view(opened),
        "week": {
            "of": "answers",
            "label": scopy.strings(language)["with_answers" if can_mark else "week_after"],
            **drawing.week_view(
                changes,
                week,
                opened.colours,
                language,
                answered=True,
                before=case.held,
                opens=opened.opens,
            ),
        }
        if answered
        else None,
    }


def _weeks(opened: _Opened, after: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The weeks of the request, one shown at a time: what the student had, what they ask for,
    and the one the answers leave. The last one is the one to look at first."""
    case, language = opened.case, opened.language
    t = scopy.strings(language)
    opens = opened.opens
    weeks: list[dict[str, Any]] = []
    if (case.held or {}).get("courses"):
        before = "week_expected" if drawing.only_expected(case) else "week_before"
        weeks.append(
            {
                "of": "before",
                "label": t[before],
                **drawing.week_view(
                    (), case.held or {}, opened.colours, language, key="ttrWeekBefore", opens=opens
                ),
            }
        )
    weeks.append(
        {
            "of": "asked",
            "label": t["week_asked"],
            **drawing.week_view(
                opened.changes,
                case.asked or {},
                opened.colours,
                language,
                before=case.held,
                key="ttrWeekAsked",
                opens=opens,
            ),
        }
    )
    return [*weeks, dict(after)] if after else weeks


def _queue(staff: service.Staff, case: TimetableRequest, language: str) -> dict[str, Any] | None:
    """Where the request stands among those that wait on this person, and the ones beside it."""
    waiting = list(service.in_tab(staff, "action").values_list("reference", flat=True))
    if len(waiting) < 2 or case.reference not in waiting:
        return None
    n = waiting.index(case.reference)
    return {
        "said": scopy.text("queue", language, n=n + 1, all=len(waiting)),
        "previous": _url(waiting[n - 1]) if n else "",
        "next": _url(waiting[n + 1]) if n + 1 < len(waiting) else "",
    }


def _facts(
    case: TimetableRequest,
    student: Mapping[str, Any] | None,
    report: checks.Report | None,
    language: str,
) -> dict[str, Any]:
    """The student as they are today, in the few figures an advisor decides with. What is not on
    file is left out. That somebody is in their final term is a tag beside them."""
    programme = str((student or {}).get("program") or case.program_at_submission or "")
    progress = plan_progress(case.student_id, programme) if student else None
    gpa = progress["gpa"] if progress else None
    return {
        "programme": programme,
        "gpa": "" if gpa is None else f"{gpa:.2f}",
        "passed": scopy.text(
            "fact_passed_of", language, done=progress["done"], total=progress["total"]
        )
        if progress
        else "",
        "now": scopy.text("fact_now", language, hours=copy.credits_text(report.hours_now, language))
        if report is not None
        else "",
        "graduates": drawing.graduation(case, language),
    }


def _thread(
    written: Sequence[TimetableRequestMessage], names: Mapping[str, str], language: str
) -> list[dict[str, Any]]:
    """Messages as staff read them. ``names``: of the colleagues, by the label kept on each."""
    t = scopy.strings(language)
    return [
        {
            "from_student": message.author_kind == Author.STUDENT,
            "internal": message.audience == TimetableRequestMessage.Audience.INTERNAL,
            "author": t["from_student"]
            if message.author_kind == Author.STUDENT
            else names.get(message.author_label.strip()) or message.author_username,
            "sent": message.created_at,
            "body": message.body,
        }
        for message in written
    ]


def _last_words(
    written: Sequence[TimetableRequestMessage], names: Mapping[str, str], language: str
) -> list[dict[str, Any]]:
    """The last message of a request that waits on somebody else, or on nobody."""
    rows = _thread(written[-1:], names, language)
    for row in rows:
        if row["from_student"]:
            row["author"] = scopy.event_text(Event.STUDENT_FOLLOWUP, language)
    return rows


def _first(
    staff: service.Staff,
    case: TimetableRequest,
    written: Sequence[TimetableRequestMessage],
    events: Sequence[TimetableRequestEvent],
    names: Mapping[str, str],
    language: str,
) -> dict[str, Any] | None:
    """What to read before anything else of a request that waits on ``staff``: all that was
    written since their side last did its part, each of the student's messages by what it was,
    and their own question before the answer to it. A finish without a word closes what came
    before it for both sides. None when nothing was written since, or only what a student sent
    to somebody who has done nothing with it yet: that is read among the messages."""
    # A head of department who is also the student's advisor writes as the advisor.
    side = {Author.DEPARTMENT if staff.is_department else Author.ADVISOR}
    if staff.access is not None and staff.has_department_powers(case):
        side.add(Author.DEPARTMENT)
    by_id = {message.pk: message for message in written}
    # What the student wrote with the request has no entry of its own: it came with the first.
    place = dict.fromkeys(by_id, 0)
    kinds = {}
    handed_on = -1
    for n, event in enumerate(events):
        message = by_id.get(event.message_id)
        if message is not None:
            place[message.pk], kinds[message.pk] = n, event.kind
        if event.kind in _HANDING_ON and (message is None or message.author_kind in side):
            handed_on = n
    since = [message for message in written if place[message.pk] > handed_on]
    if not since or (
        handed_on < 0 and all(message.author_kind == Author.STUDENT for message in since)
    ):
        return None
    if handed_on >= 0 and events[handed_on].kind == Event.STAFF_MESSAGE:
        since.insert(0, by_id[events[handed_on].message_id])
    rows = _thread(since, names, language)
    for message, row in zip(since, rows, strict=True):
        if row["from_student"]:
            row["author"] = scopy.event_text(
                kinds.get(message.pk, Event.STUDENT_FOLLOWUP), language
            )
    return {
        "messages": rows,
        "sent_back": any(kinds.get(message.pk) == Event.REOPENED for message in since),
        "everything": len(since) == len(written),
    }


def _who(event: TimetableRequestEvent, names: Mapping[str, str], language: str) -> str:
    if event.kind in _STUDENT_EVENTS:
        return scopy.strings(language)["history_student"]
    return names.get(event.actor_label.strip()) or event.actor_username


def _history(
    happened: Sequence[TimetableRequestEvent],
    changes: Sequence[TimetableRequestChange],
    names: Mapping[str, str],
    language: str,
) -> list[dict[str, Any]]:
    """What happened, in order. Marks are saved one by one as they are made, so of several
    in a row by one person only the last one for each course is shown. All are kept."""
    course = {change.pk: change.course_code for change in changes}
    events: list[TimetableRequestEvent] = []
    for event in happened:
        if event.kind == Event.ANSWERED:
            for n in range(len(events) - 1, -1, -1):
                earlier = events[n]
                if (earlier.kind, earlier.actor_username) != (event.kind, event.actor_username):
                    break
                if earlier.change_id == event.change_id:
                    del events[n]
                    break
        events.append(event)
    return [
        {
            "what": scopy.event_text(
                event.kind,
                language,
                course=course.get(event.change_id, ""),
                mark=event.to_value,
            ),
            # The student's own lines say it was the student.
            "who": "" if event.kind in _STUDENT_EVENTS else _who(event, names, language),
            "when": event.created_at,
        }
        for event in events
    ]


def _last_change(case: TimetableRequest, language: str) -> object:
    """Who changed the request last and when, for a refusal that says it changed."""
    event = case.events.exclude(kind=Event.VIEWED).order_by("-created_at", "-id").first()
    if event is None:
        return ""
    return scopy.text(
        "changed_by",
        language,
        name=scopy.person(_who(event, names_of_labels([event.actor_label]), language)),
        time=scopy.person(moment(event.created_at, language)),
    )


def _clipboard(
    case: TimetableRequest,
    student: Mapping[str, Any] | None,
    changes: Sequence[TimetableRequestChange],
    language: str,
) -> str:
    """The list to work from in the portal: who, then a line for each change."""
    name = " ".join(str((student or {}).get("name") or "").split())
    lines = [f"{name} ({case.student_id})" if name else str(case.student_id)]
    for change in changes:
        line = (
            f"{copy.kind_label(change.kind, language)}: "
            f"{change.course_code} {_change_text(change, arrow=' > ')}"
        )
        if change.kind != Kind.DROP:
            line += f" ({_as_text(copy.times_html(change.to_meetings, language))})"
        lines.append(line)
    return "\n".join(lines)


def request_page(
    request: HttpRequest,
    case: TimetableRequest,
    *,
    staff: service.Staff,
    language: str,
    notice: str = "",
    errors: Sequence[dict[str, Any]] = (),
    marks: service.Marks | None = None,
    values: Mapping[str, str] | None = None,
    status: int = 200,
    beside: bool = False,
) -> HttpResponse:
    """One request as staff see it, with what this person can do to it now; or ``beside`` the
    list, the part of it that they choose by."""
    opened = _Opened.read(case, language)
    changes, student, report = opened.changes, opened.student, opened.report
    queue = None if beside else _queue(staff, case, language)
    staff = staff.on(case)
    t = scopy.strings(language)
    offered = service.offered(staff, case)
    values = values or {}
    # Words come back in the field they were typed in, while there is one.
    unsent = [
        values.get(name)
        for name, has_field in (
            ("message", offered["ask"] or offered["finish"]),
            ("note", offered["forward"] or offered["give_back"]),
        )
        if values.get(name) and not has_field
    ]
    rows = _rows(opened, marks or {})
    listed = [{**error, "id": f"ttfError-{n}"} for n, error in enumerate(errors, start=1)]
    error_for = {error["field"]: error for error in listed if error.get("field")}
    this_term = (str(case.academic_year), str(case.term)) == planning_term()
    record = may_open_student_record(staff, student)
    after = service.next_waiting(staff, but=case) if notice in _HANDED_ON else ""
    written = list(case.messages.order_by("created_at", "id"))
    happened = list(case.events.order_by("created_at", "id"))
    names = names_of_labels(
        [*(one.author_label for one in written), *(one.actor_label for one in happened)]
    )
    first, elsewhere = None, ""
    if staff.role == VIEWS_ONLY:
        elsewhere = scopy.refusal("VIEWS_ONLY", language)
    elif report is not None and service.waits_on(staff, case):
        first = _first(staff, case, written, happened, names, language)
    elif report is not None:
        with_department = case.pk in service.with_department([case])
        if with_department and not staff.is_department:
            elsewhere = t["with_department" if case.forwarded_at else "department_took_up"]
        elif staff.is_department and not with_department:
            elsewhere = t["with_advisor"]
    left_out = drawing.expected_left_out(case)
    text_max = service.STAFF_TEXT_MAX_CHARS
    outlook = _outlook(opened, marks or {}, can_mark=offered["save"])
    others = {one["id"]: one["text"] for one in (outlook["checked"] or {}).get("others", ())}
    sent = max(0, (timezone.localdate() - timezone.localdate(case.created_at)).days)
    return render(
        request,
        "core/partials/ttr_beside.html" if beside else "core/staff_timetable_request.html",
        _context(
            request,
            language,
            whole_page=not beside,
            case={
                "reference": case.reference,
                "version": case.version,
                "page_title": scopy.plain("page_title", language, reference=case.reference),
                "sent": scopy.text("sent", language, ago=scopy.ago_text(sent, language)),
                "status_code": case.status,
                "status": scopy.status_label(
                    case.status, language, mine=case.handled_by_id == staff.user.pk
                ),
                "other_term": ""
                if this_term
                else scopy.text(
                    "other_term",
                    language,
                    term=copy.bdi(case.term),
                    year=copy.bdi(case.academic_year),
                ),
                "nothing_registered": drawing.only_expected(case),
            },
            queue=queue,
            student_name=(student or {}).get("name") or "",
            student_id=case.student_id,
            # What `first` shows needs no tag as well.
            tags=[
                tag
                for tag in _tags(case, student, language, unrouted=False)
                if not first or tag["key"] not in ("sent_back", "wrote")
            ],
            notice=scopy.notice(notice, language) if notice else "",
            next_url=_url(after) if after else "",
            handed_on=notice in _HANDED_ON,
            errors=listed,
            error_for=error_for,
            offered=offered,
            elsewhere=elsewhere,
            first=first,
            rows=[
                {
                    **row,
                    "error": error_for.get(row["id"]),
                    "others": others.get(row["id"], ""),
                }
                for row in rows
            ],
            reasons=[(code, scopy.reason_label(code, language)) for code in scopy.REASON],
            **outlook,
            weeks=[] if beside else _weeks(opened, outlook["week"]),
            values=values,
            unsent=unsent,
            text_max=text_max,
            text_hint=scopy.text("text_hint", language, max=copy.bdi(text_max)),
            language_hint=scopy.text(
                "language_hint",
                language,
                name=scopy.language_name(case.submitted_language, language),
            )
            if case.submitted_language in ("ar", "en")
            else "",
            reply_to_advisor=t["reply_to_advisor"]
            if offered["ask"] and service.reply_goes_to_advisor(staff, case)
            else "",
            copy_text=_clipboard(case, student, changes, language),
            script_words={
                "some": scopy.raw("count_some", language),
                "reason": scopy.raw("count_reason", language),
                "all": scopy.raw("will_read", language),
                **{
                    key: t[key]
                    for key in (
                        "saved",
                        "saving",
                        "not_saved",
                        "not_here",
                        "show_now",
                        "copied",
                        "clear_mark",
                    )
                },
            },
            not_dropped=scopy.text(
                "not_dropped", language, courses=drawing.listed_courses(left_out)
            )
            if left_out
            else "",
            planner_url=(
                f"{reverse('planner_page')}?"
                + urlencode(
                    {"student": case.student_id, "year": case.academic_year, "term": case.term}
                )
            )
            if record
            else "",
            record_url=reverse("advisor_portfolio_student_graduation_page", args=[case.student_id])
            if record
            else "",
            facts=_facts(case, student, report, language),
            url=_url(case.reference),
            # Beside the list: what waits for an answer, or else what was written last.
            last_words=first["messages"] if first else _last_words(written, names, language),
            thread=_thread(written, names, language),
            show_thread=first is None or not first["everything"],
            history=_history(happened, changes, names, language),
        ),
        status=status,
    )


def _parts(
    request: HttpRequest, staff: service.Staff, case: TimetableRequest, language: str
) -> str:
    """The parts of the page that follow from the answers, each under the id it has there."""
    can_mark = service.offered(staff.on(case), case)["save"]
    outlook = _outlook(_Opened.read(case, language), {}, can_mark=can_mark)
    return render_to_string(
        "core/partials/ttr_live.html", _context(request, language, whole_page=False, **outlook)
    )


def _notice(request: HttpRequest, case: TimetableRequest) -> str:
    """The word for what just happened, once. If the page that was to say it never opened,
    another request's page says nothing about it."""
    said = ""
    for message in messages.get_messages(request):
        ours = {NOTICE_TAG, case.reference} <= set(message.tags.split())
        if ours and message.message in scopy.NOTICE:
            said = str(message.message)
    return said


@never_cache
@require_GET
def request_view(request: HttpRequest, reference: str) -> HttpResponse:
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    case = _in_scope(staff, reference)
    if case is None:
        return _not_found(request, language)
    # "1" is a request somebody pressed in the list. "first" is the one the list shows by itself:
    # nobody has opened it, and its student is not told that somebody has.
    beside = request.GET.get("beside")
    if beside != "first":
        service.record_view(staff, case)
    log_audit_event(
        request,
        action="timetable_request.case_view",
        status="allow",
        details={"reference": case.reference, "student_id": case.student_id},
    )
    if beside:
        return request_page(request, case, staff=staff, language=language, beside=True)
    return request_page(
        request, case, staff=staff, language=language, notice=_notice(request, case)
    )


# ---------------------------------------------------------------------------
# Acting on one request
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Posted:
    version: object
    marks: dict[str, tuple[str, str]]
    #: To the student.
    message: str
    #: For staff only.
    note: str

    @classmethod
    def read(cls, post: QueryDict, case: TimetableRequest) -> _Posted:
        """What the form holds. A change with no answer posted keeps the mark it has: a browser
        sends nothing for a pair of buttons with neither pressed."""
        marks = {}
        for change in case.changes.all():
            key = str(change.pk)
            if f"answer-{key}" in post:
                marks[key] = (
                    str(post.get(f"answer-{key}") or ""),
                    str(post.get(f"reason-{key}") or ""),
                )
        return cls(
            version=post.get("version"),
            marks=marks,
            message=_normalise_newlines(post.get("message")),
            note=_normalise_newlines(post.get("note")),
        )


_Act = Callable[[service.Staff, str, _Posted], TimetableRequest]
#: Each action: what it does with the form, the field its words are in, and its notice.
_ACTIONS: Mapping[str, tuple[_Act, str, str]] = {
    "save": (
        lambda staff, ref, form: service.save(staff, ref, version=form.version, marks=form.marks),
        "",
        "SAVED",
    ),
    "ask": (
        lambda staff, ref, form: service.ask(
            staff, ref, version=form.version, marks=form.marks, message=form.message
        ),
        "message",
        "ASKED",
    ),
    "finish": (
        lambda staff, ref, form: service.finish(
            staff, ref, version=form.version, marks=form.marks, message=form.message
        ),
        "message",
        "FINISHED",
    ),
    "forward": (
        lambda staff, ref, form: service.forward(
            staff, ref, version=form.version, marks=form.marks, note=form.note
        ),
        "note",
        "FORWARDED",
    ),
    "give_back": (
        lambda staff, ref, form: service.give_back(
            staff, ref, version=form.version, marks=form.marks, note=form.note
        ),
        "note",
        "GIVEN_BACK",
    ),
    "change": (
        lambda staff, ref, form: service.change_answers(staff, ref, version=form.version),
        "",
        "CHANGING",
    ),
}


def _refusal(refused: requests.WorkflowRefused, language: str, action: str) -> object:
    course = getattr(refused, "course", "")
    return scopy.refusal(refused.code, language, course=course, action=action)


def _field_of(refused: requests.WorkflowRefused, case: TimetableRequest, field: str) -> str:
    """Where on the page a refusal belongs: a text field, or the change it is about."""
    if refused.code in _TEXT_CODES:
        return field
    if refused.code in _ANSWER_CODES:
        course = getattr(refused, "course", "")
        for change in case.changes.all():
            if change.course_code == course:
                return str(change.pk)
    return ""


@never_cache
@require_http_methods(["GET", "POST"])
def action_view(request: HttpRequest, reference: str) -> HttpResponse:
    """What the page's buttons post to. Asked for by itself, as when the language is changed on
    the page a refused press came back with, it is the request."""
    if request.method == "GET":
        return redirect("staff_timetable_request", reference=reference)
    begun = _begin(request)
    if isinstance(begun, HttpResponse):
        return begun
    language, staff = begun
    # The page's own script asks for JSON. A form that posts asks for a page.
    by_script = request.headers.get("Accept", "").startswith("application/json")
    guards.keep_same(request)
    case = _in_scope(staff, reference)
    if case is None:
        if by_script:
            gone = _as_text(scopy.refusal("CASE_NOT_FOUND", language))
            return JsonResponse({"error": gone, "code": "CASE_NOT_FOUND"}, status=404)
        return _not_found(request, language)
    action = str(request.POST.get("action") or "")
    form = _Posted.read(request.POST, case)
    act, field, notice_code = _ACTIONS.get(action, (None, "", ""))
    try:
        if act is None:
            raise requests.RequestRefused("NOT_ALLOWED", status=400)
        case = act(staff, case.reference, form)
    except requests.WorkflowRefused as refused:
        log_audit_event(
            request,
            action=f"timetable_request.{action if act else 'unknown'}",
            status="deny",
            details={"reference": case.reference, "reason_code": refused.code},
        )
        if by_script:
            sentence = _refusal(refused, language, action)
            return JsonResponse(
                {"error": _as_text(sentence), "code": refused.code}, status=refused.status
            )
        # Read again through the person's scope, which may have changed too.
        fresh = _in_scope(staff, case.reference) if refused.code != "CASE_NOT_FOUND" else None
        if fresh is None:
            return _not_found(request, language)
        if str(fresh.version) != str(form.version or "").strip():
            # The page now names another version than the one that was posted, whatever else was
            # wrong. The marks of the one must never be drawn as those of the other.
            refused = requests.RequestRefused("CASE_CHANGED")
        changed = refused.code == "CASE_CHANGED"
        return request_page(
            request,
            fresh,
            staff=staff,
            language=language,
            errors=[
                {
                    "field": _field_of(refused, fresh, field),
                    "html": _refusal(refused, language, action),
                    "changed_by": _last_change(fresh, language) if changed else "",
                }
            ],
            # What somebody else has just written stands; the words typed are kept.
            marks={} if changed else form.marks,
            values={"message": form.message, "note": form.note},
            status=refused.status,
        )
    log_audit_event(
        request,
        action=f"timetable_request.{action}",
        status="success",
        details={"reference": case.reference},
    )
    if by_script:
        mine = case.handled_by_id == staff.user.pk
        return JsonResponse(
            {
                "version": case.version,
                "status": scopy.status_label(case.status, language, mine=mine),
                "status_code": case.status,
                "parts": _parts(request, staff, case, language),
            }
        )
    tags = f"{NOTICE_TAG} {case.reference}"
    messages.add_message(request, messages.SUCCESS, notice_code, extra_tags=tags)
    return redirect("staff_timetable_request", reference=case.reference)


__all__ = ["action_view", "list_view", "request_page", "request_view"]
