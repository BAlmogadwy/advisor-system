"""The student's own planner: five endpoints over one draft.

Every one of them resolves the student from the session and puts that id in the
same query that fetches the draft, so a draft belonging to someone else is not
found rather than found-and-refused.

Nothing here decides anything. The lifecycle — what an edit invalidates, when a
rebuild needs confirming, whether a generation may be reused — lives in
`services.planner_drafts`, because those rules have to hold no matter which door
the request came through. These views parse, spend a budget, call it, and shape
the reply.

**What goes on the wire.** Course code and name, section label, day, start and
end, whether a class is online, and the free seats while the college's page is new
enough. Not rooms, not instructors, not registered counts, not the solver baseline,
and not the fingerprint. Section ids cross only for the explicit pin control and are
re-authorised against the signed-in student's cohort when posted back.

Sending a timetable to the advisor is `student_timetable_request_views`; what these
views say of a request is only whether one can be sent and where the last one stands.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .advisor_http import forbidden as _forbidden
from .advisor_http import json_body as _body
from .advisor_http import over_budget as _over_budget
from .advisor_http import student_principal as _principal
from .services import days_said
from .services.access.refusals import in_language
from .services.course_need_page import in_planner
from .services.elective_rows_taken import one_reading
from .services.open_sections import OpenSections
from .services.planner_drafts import (
    ConfirmationRequired,
    DraftConflict,
    DraftError,
    DraftExpired,
    DraftRejected,
    create_draft,
    edit_draft,
    generate,
    generation_is_stale,
    issue_rebuild_token,
    open_draft,
    owned_draft,
    planning_term,
)
from .services.rate_limit import CONVERSATION, HISTORY, PLANNER_EDIT, PLANNING
from .services.rate_limit import release as _refund_budget
from .services.real_sections import Term
from .services.student_plan import (
    StudentPlan,
    current_courses_will_be_done,
    held_rows,
    read_plan,
)
from .services.student_plan_page import (
    LeftOut,
    campus_facts,
    catalogue,
    compare_options,
    graduation,
    held_meetings,
    left_to_say,
    plan_progress,
    recommended_codes,
    ways_in,
    why_in_none,
)
from .services.student_planner import PlannerUnavailable
from .sidebar_context import get_sidebar_context

logger = logging.getLogger(__name__)


def _request_prefers_arabic(request: HttpRequest) -> bool:
    return str(getattr(request, "LANGUAGE_CODE", "") or "").lower().startswith("ar")


def _names(codes: set[str], program: str, *, prefer_arabic_names: bool = False) -> dict[str, str]:
    """Course titles, from the resolver the adviser already uses.

    It searches four places — the course table, the programme plan, the elective
    catalogue and the live offerings — because a resolved elective can exist in
    only the last of them. A second, simpler lookup here would show a bare code
    for exactly the courses an elective slot was opened to offer.

    The student's ``program`` says which course a code is, where two courses share it.
    """
    from .services.virtual_advisor import _course_names

    names = _course_names(codes, program=program)
    if prefer_arabic_names:
        from .services.student_sections import arabic_term_section_course_names

        names.update(arabic_term_section_course_names(codes, program=program))
    return names


def _public_timetable(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "course_code": str(row.get("course_code") or row.get("course_key") or ""),
            "course_name": str(row.get("course_name") or ""),
            "section": str(row.get("section") or ""),
            "credits": int(row.get("credits") or 0),
            "day": str(row.get("day") or ""),
            "start": str(row.get("start_time") or ""),
            "end": str(row.get("end_time") or ""),
        }
        for row in rows
    ]


def _plan_json(plan: StudentPlan, draft: Any, names: dict[str, str]) -> dict[str, Any]:
    """The plan as it stands: what is held and what is to happen to it, and what is added.

    ``limit`` is absent for a summer term. The bound the build applies then is not a rule this
    system may quote to a student (see ``credit_policy``).
    """
    from core.services.credit_policy import MAIN_TERMS

    counted = int(draft.term) in MAIN_TERMS if str(draft.term).isdigit() else False
    choice = {
        **dict.fromkeys(plan.kept, "keep"),
        **dict.fromkeys(plan.movable, "any"),
        **dict.fromkeys(plan.dropped, "drop"),
    }
    meetings = held_meetings(plan)
    week = campus_facts(meeting for rows in meetings.values() for meeting in rows)
    return {
        "held": [
            {
                "course_code": code,
                "course_name": names.get(code) or course.name,
                "credits": course.credits,
                "section": course.section,
                "section_ids": list(course.section_ids),
                # A forecast is never called a registration, on this page either.
                "registered": course.registered,
                "choice": "pin" if code in plan.pins else choice[code],
                "fixed_section_id": plan.pins.get(code),
                "meetings": meetings.get(code, []),
            }
            for code, course in plan.held.items()
        ],
        "added": [
            {"course_code": code, "fixed_section_id": plan.pins.get(code)} for code in plan.added
        ],
        "refused": [
            {
                "course_code": item.code,
                "reason": item.reason_code,
                "missing": list(item.missing),
            }
            for item in plan.refused
        ],
        "limit": plan.limit if counted else None,
        "cap": plan.cap if counted else None,
        "held_hours": plan.held_hours,
        # The week as it is held, described as every timetable beside it is.
        "held_week": {
            name: week[name] for name in ("days_on_campus", "days", "earliest_start", "latest_end")
        },
    }


def _workspace_json(
    draft: Any,
    plan: StudentPlan,
    courses: list[dict[str, Any]],
    outlook: dict[str, Any],
    names: dict[str, str],
    seats_on: date | None,
    needs: dict[str, dict[str, Any]],
    *,
    prefer_arabic_names: bool = False,
) -> dict[str, Any]:
    """Student-safe facts needed to build a proposal on screen.

    This is deliberately not the staff planner catalogue.  Identity and term come
    from the owned draft; sections are cohort-filtered server-side; and rooms,
    instructors, limits, enrolment counts and internal source fields never cross
    the HTTP boundary.
    """
    from core.services.student_sections import (
        get_student_term_baseline,
        prefer_arabic_timetable_course_names,
    )
    from core.services.timetable_snapshots import Snapshot, forecast_rows
    from core.services.timetable_snapshots import select as select_snapshot_rows

    # Read the term once, then keep its two student-facing snapshots separate.
    # The planner baseline follows the same precedence as every clash/occupancy
    # reader: registrar evidence wins when it exists; an expected plan is only a
    # fallback when no registrar snapshot has been recorded.  In particular,
    # legitimate coexistence is not a mixed baseline and must never disable the
    # planner.
    timetable_rows = get_student_term_baseline(
        draft.student_id, draft.academic_year, draft.term, snapshot=Snapshot.ANY
    )
    if prefer_arabic_names:
        timetable_rows = prefer_arabic_timetable_course_names(timetable_rows)
    registered_rows = [
        dict(row) for row in select_snapshot_rows(timetable_rows, Snapshot.REGISTERED)
    ]
    expected_rows = [dict(row) for row in forecast_rows(timetable_rows)]
    baseline = [dict(row) for row in select_snapshot_rows(timetable_rows, Snapshot.EFFECTIVE)]

    return {
        "program": plan.program,
        "credit_ceiling": plan.limit,
        "progress": plan_progress(plan.student_id, plan.program),
        "plan": _plan_json(plan, draft, names),
        "graduation": outlook["held"],
        "catalog": [
            {
                **row,
                "course_name": names.get(row["course_code"], ""),
                "waiting_terms": outlook["waiting"].get(row["course_code"], 0),
            }
            for row in courses
        ],
        "current_timetable": _public_timetable(baseline),
        # Explicit siblings make the provenance contract inspectable without
        # asking the browser to infer it from a merged list.  `current_timetable`
        # remains the single build baseline for compatibility with the UI.
        "registered_timetable": _public_timetable(registered_rows),
        "expected_timetable": _public_timetable(expected_rows),
        "timetable_kind": plan.held_kind,
        # The day the free seats are from, None while nothing is known of them. That one is
        # there for the student is for the university portal to say.
        "seats_on": seats_on.isoformat() if seats_on else None,
        "seats_said": days_said.day(seats_on, "ar" if prefer_arabic_names else "en"),
        # For a course with no seat left: the link to where the student says that they need it.
        "needs": needs,
        "section_catalog_term_known": True,
        "clash_check_scope": "recorded_complete_meeting_times",
        "workspace_persistence": "temporary_draft",
        "registration_action": "student_manual_portal_only",
        "can_save_timetable": False,
        "can_register_courses": False,
    }


def _alternative_json(
    compared: dict[str, Any],
    names: dict[str, str],
    requested: set[str],
    said_above: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """One timetable, read against what the student holds (`student_plan_page.compare_options`)."""
    alternative = compared["option"]
    scheduled = int(alternative.get("scheduled_courses") or 0)
    target = int(alternative.get("target_courses") or 0)
    return {
        "key": alternative.get("key", ""),
        # A V2 timetable is an on-screen proposal, not a stored preference.
        # Keep the field false for compatibility with the existing response shape.
        "selected": False,
        "credit_hours": alternative.get("credit_hours", 0),
        "course_count": alternative.get("course_count", 0),
        # Classes held online are not days on campus.
        "days_on_campus": compared["days_on_campus"],
        "days": compared["days"],
        "earliest_start": compared["earliest_start"],
        "latest_end": compared["latest_end"],
        # The exact planner identities and its coverage statement are part of the
        # answer, not operator trivia.  Dropping them made a 3/5 result look like a
        # complete anonymous timetable in the browser.
        "planner_options": [str(name) for name in (alternative.get("planner_options") or [])],
        "scheduled_courses": scheduled,
        "target_courses": target,
        "complete": bool(target and scheduled >= target),
        "unplaced": [_unplaced_json(item, names) for item in (alternative.get("unplaced") or [])],
        "courses": [
            {
                **course,
                "course_name": names.get(course["course_code"], ""),
                # The builder fills the term from the student's own plan, so an
                # alternative routinely contains courses nobody asked for. Marked,
                # because a course the student never named must not be presented as
                # though they did.
                "requested": course["course_code"] in requested,
                # `term_section_id` is deliberately NOT here: nothing on the screen
                # reads it.
            }
            for course in compared["courses"]
        ],
        "meetings": [
            {**meeting, "course_name": names.get(meeting["course_code"], "")}
            for meeting in compared["meetings"]
        ],
        "dropped": compared["dropped"],
        "left_out": [
            {**item, "ways": left_to_say(item["ways"], said_above.get(item["course_code"]))}
            for item in compared["left_out"]
        ],
        "graduation": compared["graduation"],
    }


def _unplaced_json(item: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """Why a requested course is missing, in the student's own language.

    From the code rather than from the solver's own sentence. The machine-readable code
    goes no further than here.
    """
    code = str(item.get("course_code") or "")
    return {
        "course_code": code,
        "course_name": names.get(code, ""),
        "reason": UNPLACED_AR.get(str(item.get("reason_code") or ""), UNPLACED_AR_DEFAULT),
    }


def _request_json(
    draft: Any, programme: str, *, prefer_arabic: bool = False
) -> dict[str, Any] | None:
    """Whether a timetable of this term can be sent, and where the last one sent stands;
    nothing at all while requests are switched off."""
    from .services import timetable_request as requests
    from .services import timetable_request_copy as copy
    from .services.timetable_request_where import stand_of

    if not requests.enabled():
        return None
    latest = requests.latest_request(draft.student_id, str(draft.academic_year), str(draft.term))
    return {
        "accepting": requests.accepting_for(programme),
        "latest": {
            "reference": latest.reference,
            "status": latest.status,
            "open": requests.is_open(latest),
            "unread": requests.has_unread(latest),
            "title": copy.headline(
                latest,
                list(latest.changes.all()),
                "ar" if prefer_arabic else "en",
                stand=stand_of(latest),
            ),
            "url": reverse("student_timetable_request", args=[latest.reference]),
        }
        if latest
        else None,
    }


@one_reading()
def _draft_json(draft: Any, *, prefer_arabic_names: bool = False) -> dict[str, Any]:
    codes = list(draft.course_codes or [])
    pins = dict(draft.fixed_sections or {})
    # The held courses are read ONCE. The plan, the staleness check and the comparison all
    # speak of the same registration, whatever a scrape does while this runs.
    rows = held_rows(draft.student_id, draft.academic_year, draft.term)
    plan = read_plan(draft, rows=rows)
    stale = generation_is_stale(draft, baseline=rows)
    # Alternatives generated from inputs the student has since changed describe a
    # different question, and so do ones built around a registration that has moved. They
    # are withheld rather than shown with a caveat nobody reads.
    shown = draft.has_current_generation and not stale
    built = list(draft.alternatives or []) if shown else []
    made_from = draft.generated_inputs or {}
    made_without = list(made_from.get("without_section_ids") or [])
    unplaced = list(made_from.get("unplaced") or []) if shown else []

    open_to = OpenSections(plan.student_id, Term(str(draft.academic_year), str(draft.term)))
    courses = catalogue(plan, draft, open_to)
    by_code = {row["course_code"]: row for row in courses}
    outlook = graduation(
        plan,
        draft,
        built,
        [row["course_code"] for row in courses if row["status"] == "ready" and not row["held"]],
    )
    tried_for = str(made_from.get("tried_for") or "")
    compared = compare_options(
        plan, built, by_code, outlook, tried_for=tried_for, made_without=made_without
    )
    # What lets in a course that no timetable has stands above them all. It is what is so beside
    # the first one, or beside what is held when there is none to show.
    first = compared[0]["option"] if compared else made_from
    in_none = {str(item.get("course_code") or "") for item in unplaced}
    said_above = {
        code: ways
        for code, ways in ways_in(first.get("swap_suggestions") or []).items()
        if code in in_none
    }
    names = _names(
        {code for code in codes if code}
        | set(plan.held)
        | {row["course_code"] for row in courses}
        | {str(item.get("course_code") or "") for item in unplaced}
        | {course["course_code"] for option in compared for course in option["courses"]},
        plan.program,
        prefer_arabic_names=prefer_arabic_names,
    )

    return {
        "draft": {
            "id": str(draft.id),
            "version": draft.version,
            "academic_year": draft.academic_year,
            "term": draft.term,
            "keep_current_sections": draft.keep_current_sections,
            # The screen asks for confirmation; the server decides whether it has
            # one. A client that skips the dialog gets refused at generate.
            "needs_confirmation": not draft.keep_current_sections,
            "requested": [
                {
                    "course_code": code,
                    "course_name": names.get(code, ""),
                    "fixed_section_id": pins.get(code),
                }
                for code in codes
            ],
            "expires_at": draft.expires_at.isoformat(),
            "is_live": draft.is_live,
            "generated_at": (draft.generated_at.isoformat() if draft.generated_at else None),
            "has_current_generation": draft.has_current_generation,
            # The version catches the student changing their own mind. This catches
            # the other thing that invalidates a timetable — their registrations
            # moving underneath it — which no amount of version bumping can see.
            "is_stale": stale,
            # A stored choice that is no longer possible (a withdrawn section or elective) is not
            # in the plan below. The stored one is still refused by a build, so the page saves
            # what it shows before it asks for one.
            "outdated": bool(plan.gone),
            "selected_alternative": "",
        },
        "alternatives": [
            _alternative_json(option, names, set(codes), said_above) for option in compared
        ],
        "unplaced": [
            {
                **_unplaced_json(item, names),
                # Which of the page's own sentences applies, in either language, and what the
                # student could do about it. A course refused before the build has its reason in
                # `workspace.plan.refused`.
                "why": why.reason,
                "full_sections": why.full_sections,
                "ways": said_above.get(code),
            }
            for item in unplaced
            for code in [str(item.get("course_code") or "")]
            for why in [
                why_in_none(code, by_code[code], plan, made_without)
                if code in by_code
                else LeftOut("")
            ]
        ],
        "workspace": _workspace_json(
            draft,
            plan,
            courses,
            outlook,
            names,
            open_to.seats_on,
            in_planner(plan, courses, open_to, "ar" if prefer_arabic_names else "en"),
            prefer_arabic_names=prefer_arabic_names,
        ),
        "request": _request_json(draft, plan.program, prefer_arabic=prefer_arabic_names),
    }


#: Why a course could not be placed, said in Arabic, keyed on the CODE.
#:
#: Not on the accompanying English sentence, and never on the solver's own string.
#: `_translate_unplaced` falls through to `("OTHER", text)`, so an unrecognised
#: reason returns the builder's internal wording — "No candidate sections after
#: hard filters" — which would land on an Arabic page under an Arabic heading.
#: A closed vocabulary in, one sentence out, and an unknown code says only what is
#: actually known.
UNPLACED_AR: dict[str, str] = {
    "NOT_ON_FILE": (
        "لا تظهر لهذا المقرر شُعب في بيانات الشعب المتاحة للنظام. تحقّق من بوابة التسجيل."
    ),
    "ALL_SECTIONS_CLASH": (
        "تتعارض مواعيد كل الشُعب المدرجة لهذا المقرر في بيانات النظام مع موعد آخر "
        "في هذا الجدول المقترح."
    ),
    "ALL_SECTIONS_FULL": "كل الشُعب المدرجة لهذا المقرر في بيانات النظام ممتلئة.",
    "MEETING_DATA_INCOMPLETE": (
        "بيانات مواعيد إحدى شُعب هذا المقرر ناقصة أو غير صالحة؛ لذلك تعذّر التحقق من التعارضات."
    ),
    "OMITTED_IN_THIS_VARIANT": ("لا يتضمن هذا الجدول المقترح المقرر؛ قد يتضمنه جدول مقترح آخر."),
    "PREREQUISITES": "لم تُستوفَ متطلبات هذا المقرر السابقة بعد.",
    "ALREADY_PASSED": "سبق اجتياز هذا المقرر.",
    "DID_NOT_FIT": "لم يتمكّن النظام من إضافته مع بقية المقررات ضمن قيود الجدول المحددة.",
}
UNPLACED_AR_DEFAULT = "تعذّرت إضافة هذا المقرر إلى الجدول المقترح."


def _refused(exc: Exception, status: int = 409) -> JsonResponse:
    return JsonResponse({"error": str(exc)}, status=status)


def _owned_message(raw: Any, student_id: int) -> Any:
    """The student's own turn, or nothing.

    Parsed before it is queried. `AdvisorMessage.id` is a UUID primary key, so
    `filter(pk="abc")` raises `ValidationError` — a 500 on a value a client picked,
    where the sibling lookup in `owned_draft` correctly answers "nothing here".
    """
    if not raw:
        return None
    import uuid as _uuid

    from .models import AdvisorMessage

    try:
        parsed = _uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError):
        return None
    return AdvisorMessage.objects.filter(pk=parsed, conversation__student_id=student_id).first()


# ── endpoints ────────────────────────────────────────────────────


@require_POST
def draft_create_view(request: HttpRequest) -> JsonResponse:
    """The hand-off from chat: make a draft, answer with a link to it.

    The reply is an id and a path. Not the courses, not the sections, not the
    timetable — the planner reads all of that back from the row under the student's
    own principal, so what the address bar carries cannot decide what the planner
    acts on.

    `course_codes` is OPTIONAL, and that is the whole point of the hand-off. Omit
    it and the server recomputes the student's own recommendation; the browser
    never has to scrape course codes out of an Arabic answer, and no eligibility
    rule ends up half-implemented in JavaScript. Supply it — «أريد تسجيل CS113» —
    and every code is still checked against what this student may actually take.
    """
    principal = _principal(request)
    if principal is None:
        return _forbidden()
    payload, err = _body(request)
    if err:
        return err
    over = _over_budget(CONVERSATION, principal.student_id)
    if over:
        return over

    codes = payload.get("course_codes")
    if codes is None:
        codes = recommended_codes(principal.student_id, *planning_term())
    elif not isinstance(codes, list):
        return JsonResponse({"error": "course_codes must be a list."}, status=400)

    # A draft may point back at the turn that produced it, but only at one this
    # student owns — the id is checked against their own messages, in the query.
    source = _owned_message(payload.get("source_message_id"), principal.student_id)

    try:
        draft = create_draft(
            student_id=principal.student_id,
            course_codes=codes,
            keep_current_sections=bool(payload.get("keep_current_sections", True)),
            source_message=source,
        )
    except DraftRejected as exc:
        return _refused(exc, status=400)
    except PlannerUnavailable as exc:
        # No programme on file, or an unresolvable cohort. A real answer, not a
        # crash: the student is told what is missing rather than shown a 500.
        return _refused(exc, status=409)

    return JsonResponse(
        {
            "draft_id": str(draft.id),
            "url": reverse("student_planner_page", args=[str(draft.id)]),
        },
        status=201,
    )


@require_GET
def draft_detail_view(request: HttpRequest, draft_id: str) -> JsonResponse:
    principal = _principal(request)
    if principal is None:
        return _forbidden()
    over = _over_budget(HISTORY, principal.student_id)
    if over:
        return over
    draft = owned_draft(principal.student_id, draft_id)
    return JsonResponse(_draft_json(draft, prefer_arabic_names=_request_prefers_arabic(request)))


@require_POST
def draft_edit_view(request: HttpRequest, draft_id: str) -> JsonResponse:
    """Change the selection. THE only writer of course codes, pins, held courses and the toggle."""
    principal = _principal(request)
    if principal is None:
        return _forbidden()
    payload, err = _body(request)
    if err:
        return err
    for name in ("open_courses", "dropped_courses"):
        # Refused, not read as "none": that would undo choices the student made.
        if payload.get(name) is not None and not isinstance(payload[name], list):
            return JsonResponse({"error": f"{name} must be a list."}, status=400)
    version = payload.get("version")
    if version is not None and type(version) is not int:
        return JsonResponse({"error": "version must be a whole number."}, status=400)
    # Its own budget. The page saves as the student chooses, and a few minutes of choosing
    # must not use up the allowance for asking the adviser a question.
    over = _over_budget(PLANNER_EDIT, principal.student_id)
    if over:
        return over

    draft = owned_draft(principal.student_id, draft_id)
    keep = payload.get("keep_current_sections")
    try:
        draft = edit_draft(
            draft,
            course_codes=payload.get("course_codes"),
            fixed_sections=payload.get("fixed_sections"),
            keep_current_sections=None if keep is None else bool(keep),
            open_courses=payload.get("open_courses"),
            dropped_courses=payload.get("dropped_courses"),
            version=version,
        )
    except DraftRejected as exc:
        # The student named a course they may not take, or a section not open to
        # them. That is a bad request, not a conflict.
        return _refused(exc, status=400)
    except DraftExpired as exc:
        return _refused(exc, status=410)
    except DraftConflict as exc:
        # Another window, or a course page, changed the plan since this page read it. 409
        # with the reason, so the screen reads it again instead of silently overwriting.
        return _refused(exc, status=409)
    return JsonResponse(_draft_json(draft, prefer_arabic_names=_request_prefers_arabic(request)))


@require_POST
def draft_confirm_rebuild_view(request: HttpRequest, draft_id: str) -> JsonResponse:
    """Issue the one-use permission to discard the student's current sections."""
    principal = _principal(request)
    if principal is None:
        return _forbidden()
    over = _over_budget(CONVERSATION, principal.student_id)
    if over:
        return over

    draft = owned_draft(principal.student_id, draft_id)
    try:
        token = issue_rebuild_token(draft)
    except DraftExpired as exc:
        return _refused(exc, status=410)
    except DraftConflict as exc:
        return _refused(exc, status=409)
    except DraftError as exc:
        return _refused(exc, status=400)
    draft.refresh_from_db()
    return JsonResponse(
        {
            "confirmation": token,
            "version": draft.version,
            # Said plainly, because this is the sentence the student is agreeing to.
            "warning": (
                "سيُنشئ النظام جدولًا مقترحًا جديدًا قد يستخدم شُعبًا مختلفة عن "
                "الشُعب في الجدول المسجّل فعليًا. لن يتغيّر تسجيلك الفعلي؛ فالجدول "
                "الجديد مقترح للتخطيط فقط."
            ),
        }
    )


@require_POST
def draft_generate_view(request: HttpRequest, draft_id: str) -> JsonResponse:
    principal = _principal(request)
    if principal is None:
        return _forbidden()
    payload, err = _body(request)
    if err:
        return err
    # The PLANNER's budget, not the adviser's. They were shared on the reasoning
    # that both "generate"; measurement says one is 0.09 s of local solver and the
    # other is a ninety-second model turn, and sharing them let a student spend
    # their questions on timetables.
    over = _over_budget(PLANNING, principal.student_id)
    if over:
        return over

    # Handed back on every path that did NOT run a solve. The budget is meant to
    # measure work done, not requests made — and the screen's own flow posts once
    # to discover it needs a confirmation, so without this a rebuild would cost two
    # of the six generations a student gets in ten minutes.
    try:
        draft = owned_draft(principal.student_id, draft_id)
    except Http404:
        _refund_budget(PLANNING, principal.student_id)
        raise

    before = draft.generated_version
    try:
        draft = generate(
            draft,
            confirmation=payload.get("confirmation"),
            with_course=payload.get("with_course"),
        )
    except ConfirmationRequired as exc:
        _refund_budget(PLANNING, principal.student_id)
        # 428: the request is well-formed and the student is entitled to make it;
        # what is missing is the confirmation.
        return JsonResponse({"error": str(exc), "needs_confirmation": True}, status=428)
    except DraftExpired as exc:
        _refund_budget(PLANNING, principal.student_id)
        return _refused(exc, status=410)
    except DraftRejected as exc:
        _refund_budget(PLANNING, principal.student_id)
        # Revalidation at generation time: a section withdrawn since the draft was
        # made, or a course the student may no longer take.
        return _refused(exc, status=409)
    except PlannerUnavailable as exc:
        _refund_budget(PLANNING, principal.student_id)
        return _refused(exc, status=409)
    except DraftError as exc:
        _refund_budget(PLANNING, principal.student_id)
        return _refused(exc, status=409)

    if draft.generated_version == before:
        # A replay: this version was already generated, and the result came from
        # storage rather than the solver. It has been paid for once already.
        _refund_budget(PLANNING, principal.student_id)
    return JsonResponse(_draft_json(draft, prefer_arabic_names=_request_prefers_arabic(request)))


@require_POST
def draft_select_view(request: HttpRequest, draft_id: str) -> JsonResponse:
    """Legacy endpoint retained as an explicit refusal.

    V2 proposals stay on screen.  There is intentionally no server-side notion of
    a student's chosen timetable and no path from this endpoint to registration.
    """
    principal = _principal(request)
    if principal is None:
        return _forbidden()
    owned_draft(principal.student_id, draft_id)
    return JsonResponse(
        {
            "error": (
                "لا تحفظ أداة التخطيط الجدول المقترح في بوابة الجامعة. انسخ قائمة "
                "المقررات والشُعب، ثم أدخلها بنفسك في بوابة الجامعة الرئيسية."
            ),
            "code": "TIMETABLE_SAVE_DISABLED",
        },
        status=405,
    )


@require_GET
def student_timetable_start_view(request: HttpRequest):
    """Open the signed-in student's plan in progress, or a new one."""
    principal = _principal(request)
    if principal is None:
        raise PermissionDenied("هذه الصفحة متاحة للطلاب الذين سجّلوا دخولهم فقط.")
    try:
        draft = open_draft(principal.student_id)
    except (DraftRejected, PlannerUnavailable) as exc:
        return render(
            request,
            "core/student_planner_unavailable.html",
            {
                **get_sidebar_context(request),
                "planner_error": in_language(request, exc.words),
            },
            status=409,
        )
    return redirect("student_planner_page", draft_id=str(draft.id))


@require_GET
def student_planner_page(request: HttpRequest, draft_id: str):
    """The screen itself. Renders the shell; every fact on it arrives by fetch.

    The draft is looked up here too, under the same ownership filter, so someone
    else's id gives a 404 page rather than an empty planner that only fails once
    JavaScript runs.
    """
    principal = _principal(request)
    if principal is None:
        # An HTML route, so an HTML answer: a JsonResponse here would render as a
        # line of JSON in the browser window where a page should be.
        raise PermissionDenied("هذه الصفحة متاحة للطلاب الذين سجّلوا دخولهم فقط.")
    from .models import TimetableRequest
    from .services import registration_day
    from .services import timetable_request as requests
    from .services import timetable_request_copy as copy
    from .services.timetable_request_staff import advisor_can_see

    draft = owned_draft(principal.student_id, draft_id)
    language = "ar" if _request_prefers_arabic(request) else "en"
    requests_on = requests.enabled()
    to_department = requests_on and not advisor_can_see(principal.student_id)
    last_day = registration_day.last_day(draft.academic_year, draft.term) if requests_on else None
    over = registration_day.is_over(last_day)
    return render(
        request,
        "core/student_planner.html",
        {
            **get_sidebar_context(request),
            # The id, and the term for the title. Courses, sections and timetables are
            # fetched, so the template cannot become a second, divergent serialiser of
            # the same row.
            "draft_id": str(draft.id),
            "academic_year": draft.academic_year,
            "term": draft.term,
            "later": current_courses_will_be_done(draft.academic_year, draft.term),
            "requests_on": requests_on,
            "can_send": requests.accepting_from(principal.student_id),
            # Told where it is on file: over, in the place of the invitation to send; to come,
            # in the box that sends.
            "over": copy.refusal("REGISTRATION_OVER", language) if over else "",
            "last_day": copy.last_day_text(last_day, language) if last_day and not over else "",
            "to_department": to_department,
            **copy.who(to_department, language),
            "has_requests": requests_on
            and TimetableRequest.objects.filter(student_id=principal.student_id).exists(),
            "note_max": requests.STUDENT_TEXT_MAX_CHARS,
        },
    )


__all__ = [
    "draft_confirm_rebuild_view",
    "draft_create_view",
    "draft_detail_view",
    "draft_edit_view",
    "draft_generate_view",
    "draft_select_view",
    "student_timetable_start_view",
    "student_planner_page",
]
