"""Instructor management — page shell, roster CRUD, advisor-seed, who may teach each
course, teaching-time rules, and a load report.

Who may teach a course is said once for every term and every timetable, by the
department that teaches it (``core.services.course_teachers``). RBAC mirrors section
planning (``ROLE_GENERAL_ADVISOR`` admits Super Admin); all writes are audited.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.authz import role_required
from core.models import Department, Instructor, InstructorTimeRule
from core.services import course_department, people_names
from core.services.academic_settings import load_defaults
from core.services.access.catalogue import TEACHERS_ASSIGN, TEACHERS_EDIT, TEACHERS_VIEW
from core.services.access.gate import passed, refuse
from core.services.access.guards import check_pairs, check_place
from core.services.access.refusals import in_language, is_arabic, why_not
from core.services.access.resolver import access_of, enabled, pairs_of
from core.services.access.targets import Place
from core.services.access.teachers import names_teachers, sees_teachers
from core.services.audit import (
    AuditUnavailable,
    audit_actor,
    audited_transaction,
    log_audit_event,
    record_audit_event,
)
from core.services.course_teachers import (
    BadTeacherLists,
    ListsOfAProgramme,
    TeacherList,
    TeacherLists,
    TeacherListsChanged,
    Teachers,
    UnknownTeacher,
    save_teacher_lists,
    teacher_lists_of,
)
from core.services.department_courses import teachers_of
from core.services.instructor_availability import (
    KINDS,
    MAX_NOTE_LENGTH,
    MAX_RULES_PER_INSTRUCTOR,
    MINUTES_PER_DAY,
    TimeRule,
    compile_rules,
    days_from_mask,
    default_period_grid,
    load_time_rules,
    open_summary,
    rules_revision,
    to_hhmm,
    wire_day_index,
    wire_minutes,
)
from core.services.policy import allowed_programs_for_request
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, get_user_role
from core.services.section_limits import known_programmes
from core.services.term_electives import SIDES
from core.services.timetable_flags import is_one_teacher_active
from core.services.timetable_kept_teachers import keep_due
from core.services.timetable_pr4_instructor import normalise_instructor
from core.sidebar_context import get_sidebar_context


def _ok(data: dict[str, object], status: int = 200) -> JsonResponse:
    return JsonResponse({"ok": True, **data}, status=status)


def _err(
    message: str, *, code: str, status: int = 400, details: dict[str, object] | None = None
) -> JsonResponse:
    error: dict[str, object] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return JsonResponse({"ok": False, "error": error}, status=status)


def _require_general_advisor(request: HttpRequest) -> JsonResponse | None:
    if enabled():
        if passed(request):
            return None
        return _err("Your roles do not include this.", code="ROLE_REQUIRED", status=403)
    if get_user_role(request.user) not in {ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN}:
        return _err("General Advisor access required", code="ROLE_REQUIRED", status=403)
    return None


# ── Department scope ─────────────────────────────────────────────
#
# A General Advisor is the head of their own department(s): the programmes on
# their account (``UserScope.departments``), the same scope that limits which
# students they may open (``core.services.policy``). Here it limits which
# instructors they may see in full and change, and whose courses they may see and
# name the teachers of (``access.teachers``). Super Admin is not limited (scope None).
# An instructor belongs to a department when their ``department`` names at
# least one of its programmes; an instructor with no department belongs to no
# head, so only a Super Admin can change them until one is set.
#
# While the roles decide (``core.services.access``) the same questions are asked of
# them: whoever covers one of a teacher's programmes sees the teacher; changing the
# teacher's own details and teaching times takes one role over all of them, because the
# other department's timetable reads them too.


def _manage_scope(request: HttpRequest) -> frozenset[str] | None:
    """The programmes this user manages; None means every one (Super Admin)."""
    if enabled():
        return access_of(request.user).programmes(TEACHERS_VIEW)
    if get_user_role(request.user) == ROLE_SUPER_ADMIN:
        return None
    allowed = allowed_programs_for_request(request)
    return None if allowed is None else frozenset(allowed)


_PROGRAMME_SEPARATORS = re.compile(r"[\s,;/\u060c]+")


def _programmes(text: object) -> frozenset[str]:
    """The programmes a department text names, e.g. ``"IS, is2"`` → IS, IS2.

    Commas, semicolons, the Arabic comma, slashes and spaces all separate.
    """
    return frozenset(p.upper() for p in _PROGRAMME_SEPARATORS.split(str(text or "")) if p)


def _can_manage(instructor: Instructor, scope: frozenset[str] | None) -> bool:
    return scope is None or bool(_programmes(instructor.department) & scope)


def _may_change(request: HttpRequest, instructor: Instructor) -> bool:
    if not enabled():
        return True  # whoever sees a teacher in full changes them
    of = pairs_of(_programmes(instructor.department))
    return access_of(request.user).covers(TEACHERS_EDIT, of)


def _refuse_change(request: HttpRequest, instructor: Instructor) -> HttpResponse | None:
    """Refuse whoever may not change this teacher, whose row the caller has locked.

    A refusal is an audit row, so the caller opens its transaction with
    ``audited_transaction``: the audit lock comes before the row and the list of people."""
    if not enabled():
        return None if _can_manage(instructor, _manage_scope(request)) else _outside_department()
    pk = instructor.pk

    def now() -> Place:
        text = Instructor.objects.filter(pk=pk).values_list("department", flat=True).first()
        return Place(pairs_of(_programmes(text)), thing="teacher")

    return check_place(request, TEACHERS_EDIT, now)


def _keep_finished_timetables(request: HttpRequest, pk: Any) -> HttpResponse | None:
    """Before a teacher's record changes: the timetables that are finished keep the teachers
    they have (``timetable_kept_teachers``). It saves, so the person's right is asked first,
    and it locks timetables, so it comes before the audit lock."""
    if not is_one_teacher_active():
        return None
    instructor = Instructor.objects.filter(pk=pk).first()
    refused = _refuse_change(request, instructor) if instructor is not None else None
    if refused is None:
        keep_due()
    return refused


def _refuse_department(request: HttpRequest, before: object, after: object) -> HttpResponse | None:
    """Refuse a department text the person may not write. The one it replaces was asked
    about before (``_refuse_change``)."""
    if not enabled():
        return _department_change_error(before, after, _manage_scope(request))
    # A teacher of no programme is nobody's: only the superuser leaves one so.
    return check_pairs(request, TEACHERS_EDIT, pairs_of(_programmes(after)), thing="teacher")


def _refuse_lists(
    request: HttpRequest, ability: str, department: str, section: str
) -> HttpResponse | None:
    """Refuse whoever may not see, or not name, the teachers of a department's courses."""
    programmes = course_department.programmes_of(department, course_department.homes())
    place = Place(pairs_of(programmes, section), thing="teachers")
    if enabled() and ability == TEACHERS_ASSIGN:
        return check_place(request, ability, lambda: place)
    may = names_teachers if ability == TEACHERS_ASSIGN else sees_teachers
    if may(request, programmes, section):
        return None
    if not enabled():
        return _err(
            "These courses are outside your department", code="OUTSIDE_DEPARTMENT", status=403
        )
    text = why_not(access_of(request.user), ability, place, arabic=is_arabic(request))
    return refuse(request, text, code="OUTSIDE_AREA", place=place)


def _outside_department() -> JsonResponse:
    return _err(
        "This instructor is outside your department",
        code="OUTSIDE_DEPARTMENT",
        status=403,
    )


def _department_change_error(
    before: object, after: object, scope: frozenset[str] | None
) -> JsonResponse | None:
    """Refuse a department a General Advisor may not write.

    They may add or remove only their own programmes: every other programme
    the instructor already carries stays exactly as it was (a teacher shared
    with another department keeps that tag), and at least one of their own
    must remain, or the instructor would leave their care.
    """
    if scope is None:
        return None
    old, new = _programmes(before), _programmes(after)
    if new - scope != old - scope or not new & scope:
        return _err(
            "The department must include one of your programmes and keep the others unchanged",
            code="OUTSIDE_DEPARTMENT",
            status=403,
            details={"allowed_programs": sorted(scope)},
        )
    return None


def _safe_json(request: HttpRequest) -> tuple[dict[str, object], JsonResponse | None]:
    if not request.body:
        return {}, None
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}, _err("Invalid JSON payload", code="INVALID_JSON", status=400)
    if not isinstance(payload, dict):
        return {}, _err("Payload must be an object", code="INVALID_JSON", status=400)
    return payload, None


def _instructor_to_dict(i: Instructor) -> dict[str, object]:
    return {
        "id": i.pk,
        "full_name": i.full_name,
        "full_name_ar": i.full_name_ar,
        "email": i.email,
        "employee_no": i.employee_no,
        "department": i.department,
        "max_weekly_hours": i.max_weekly_hours,
        "is_active": i.is_active,
    }


def _text(value: object) -> str:
    """A text field from a JSON payload: a missing or null value is empty,
    never the string "None" (``str(None)``)."""
    return "" if value is None else str(value).strip()


def _asked(request: HttpRequest, asked: people_names.NameAsked) -> JsonResponse:
    text = in_language(request, asked.text)
    question = asked.question()
    details: dict[str, object] | None = {"question": question} if question else None
    return _err(text, code=asked.code, status=409, details=details)


def _sees(request: HttpRequest) -> people_names.Sees | None:
    """Whom of the college this user may be told about; None = everybody."""
    scope = _manage_scope(request)
    if scope is None:
        return None
    return lambda who: bool(who.programmes & scope)


def _parse_int_or_none(value: object) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


MAX_WEEKLY_HOURS = 40


def _weekly_hours(value: object) -> tuple[int | None, HttpResponse | None]:
    """A typed weekly limit, or the refusal: the planner obeys it, so a number that
    cannot be read is never taken for "no limit"."""
    text = "" if value is None else str(value).strip()
    if not text:
        return None, None
    if text.isascii() and text.isdigit() and len(text) < 4 and 1 <= int(text) <= MAX_WEEKLY_HOURS:
        return int(text), None
    return None, _err(
        f"The weekly limit must be a whole number from 1 to {MAX_WEEKLY_HOURS}, or empty",
        code="VALIDATION",
        status=400,
    )


# ── Page ─────────────────────────────────────────────────────────


@login_required(login_url="login")
@require_GET
def instructor_management_page(request: HttpRequest) -> HttpResponse:
    """Render the instructor management page (Assignments / Roster / Load Report)."""
    deny = _require_general_advisor(request)
    if deny:
        return deny
    defaults = load_defaults()
    ctx = {
        **get_sidebar_context(request),
        "departments": _departments_seen(request),
        "can_edit": not enabled() or access_of(request.user).has(TEACHERS_EDIT),
        "default_year": defaults["academic_year"],
        "default_term": defaults["term"],
        "time_rules_enforced": _time_rules_enforced(),
        # With one teacher per section a finished timetable keeps its own (timetable_kept_teachers).
        "timetables_keep_teachers": is_one_teacher_active(),
    }
    return render(request, "core/instructor_management.html", ctx)


def _departments_seen(request: HttpRequest) -> list[dict[str, object]]:
    """The departments of which this user sees who teaches, each with its programmes and with
    the sides they see."""
    planned = known_programmes()
    found: list[dict[str, object]] = []
    for one in Department.objects.filter(is_active=True).prefetch_related("programmes"):
        programmes = sorted(one.programmes.all(), key=lambda programme: programme.code)
        codes = [programme.code for programme in programmes]
        if sides := [side for side in SIDES if sees_teachers(request, codes, side)]:
            shown = [its.code for its in programmes if its.is_active and its.code in planned]
            found.append(
                {
                    "code": one.code,
                    "name": one.name,
                    "name_ar": one.name_ar,
                    "programmes": shown,
                    "sides": sides,
                }
            )
    return found


def _time_rules_enforced() -> bool:
    """Whether the timetable builder applies the teaching-time rules today.

    The rules editor tells staff the truth either way: the builder honours a
    rule only when its setting is on and one teacher per section is active (a
    rule binds the one teacher a section is charged to). This asks the engine's
    own switch, so the sentence on the page can never disagree with the builder.
    """
    from core.services.timetable_instructor_availability import rules_enabled

    return rules_enabled()


# ── Roster CRUD ──────────────────────────────────────────────────


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def instructors_list_view(request: HttpRequest) -> JsonResponse:
    """Roster + typeahead. ``?q=`` substring filter, ``?include_inactive=1``.

    A General Advisor's roster holds only their department's instructors. The
    course-assignment picker (``?picker=1``) also lists everyone else — a
    service course may be taught from another department — but only by name
    (``can_manage: false``): no contact details and no teaching times.
    ``programmes`` are those that a person's department names.
    """
    scope = _manage_scope(request)
    picker = request.GET.get("picker") in ("1", "true", "yes")
    qs = Instructor.objects.all()
    if request.GET.get("include_inactive") not in ("1", "true", "yes"):
        qs = qs.filter(is_active=True)
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(full_name__icontains=q) | Q(full_name_ar__icontains=q) | Q(email__icontains=q)
        )
    ordered = qs.order_by("full_name")
    if scope is not None and picker and q:
        # Others are found by name only: an e-mail search must not tell a head
        # which other department's instructor has that address.
        needle = q.casefold()
        ordered = [
            i
            for i in ordered
            if _can_manage(i, scope)
            or needle in i.full_name.casefold()
            or needle in i.full_name_ar.casefold()
        ]
    # The department is free text, so the match is made here.
    instructors = [i for i in ordered if picker or _can_manage(i, scope)]
    managed = {i.pk for i in instructors if _can_manage(i, scope)}
    summaries = _time_rule_summaries(sorted(managed))
    rows: list[dict[str, object]] = []
    for i in instructors:
        if i.pk in managed:
            row = {
                **_instructor_to_dict(i),
                "time_rules": summaries[i.pk],
                "can_manage": _may_change(request, i),
            }
        else:
            row = {**_instructor_brief(i), "department": i.department, "can_manage": False}
        rows.append({**row, "programmes": sorted(_programmes(i.department))})
    return _ok({"instructors": rows})


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
def instructors_create_view(request: HttpRequest) -> HttpResponse:
    payload, err = _safe_json(request)
    if err:
        return err
    full_name = people_names.clean_name(payload.get("full_name"))
    norm = normalise_instructor(full_name)
    if not norm:
        return _err("full_name is required", code="VALIDATION", status=400)
    refused = _refuse_department(request, "", payload.get("department"))
    if refused:
        return refused
    max_weekly_hours, refused = _weekly_hours(payload.get("max_weekly_hours"))
    if refused:
        return refused
    try:
        with transaction.atomic():
            if Instructor.objects.filter(normalised_name=norm).exists():
                raise IntegrityError  # said below, as for a double e-mail
            person = people_names.typed(
                full_name,
                people_names.TEACHER,
                source=people_names.TEACHER_SCREEN,
                by=request.user.get_username(),
                answer=_text(payload.get("person")),
                programmes=_programmes(payload.get("department")),
                sees=_sees(request),
            )
            instructor, _made = people_names.teacher_of(
                person,
                full_name=full_name,
                full_name_ar=_text(payload.get("full_name_ar")),
                email=_text(payload.get("email")),
                employee_no=_text(payload.get("employee_no")),
                department=_text(payload.get("department")),
                max_weekly_hours=max_weekly_hours,
                is_active=bool(payload.get("is_active", True)),
            )
    except people_names.NameAsked as asked:
        return _asked(request, asked)
    except (IntegrityError, people_names.NameUsed):
        return _err(
            "An instructor with this name or email already exists", code="DUPLICATE", status=409
        )
    log_audit_event(
        request, action="instructor_create", status="success", details={"id": instructor.pk}
    )
    return _ok({"instructor": _instructor_to_dict(instructor)}, status=201)


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
def instructors_update_view(request: HttpRequest) -> HttpResponse:
    payload, err = _safe_json(request)
    if err:
        return err
    # Before the transaction: a refusal inside it would keep what was already written.
    max_weekly_hours, refused = _weekly_hours(payload.get("max_weekly_hours"))
    refused = refused or _keep_finished_timetables(request, payload.get("id"))
    if refused:
        return refused
    try:
        with audited_transaction():
            if "full_name" in payload:
                # Before the row: whoever reads a page of names holds the list, and then
                # needs the rows of its teachers.
                people_names.hold_the_list()
            # The row lock makes the department checked here the one this save
            # replaces, even if someone else is moving the instructor right now.
            instructor = Instructor.objects.select_for_update().filter(pk=payload.get("id")).first()
            if instructor is None:
                return _err("Instructor not found", code="NOT_FOUND", status=404)
            refused = _refuse_change(request, instructor)
            if refused:
                return refused
            if "department" in payload:
                refused = _refuse_department(
                    request, instructor.department, payload.get("department")
                )
                if refused:
                    return refused
            fields: list[str] = []
            if "full_name" in payload:
                full_name = people_names.clean_name(payload.get("full_name"))
                norm = normalise_instructor(full_name)
                if not norm:
                    return _err("full_name cannot be empty", code="VALIDATION", status=400)
                source = people_names.TEACHER_SCREEN
                people_names.rename(
                    people_names.person_of_row(instructor, source=source),
                    full_name,
                    source=source,
                    by=request.user.get_username(),
                    answer=_text(payload.get("person")),
                    sees=_sees(request),
                )
                instructor.full_name = full_name
                instructor.normalised_name = norm
                fields += ["full_name", "normalised_name"]
            for key in ("full_name_ar", "email", "employee_no", "department"):
                if key in payload:
                    setattr(instructor, key, _text(payload.get(key)))
                    fields.append(key)
            if "max_weekly_hours" in payload:
                instructor.max_weekly_hours = max_weekly_hours
                fields.append("max_weekly_hours")
            if "is_active" in payload:
                instructor.is_active = bool(payload.get("is_active"))
                fields.append("is_active")
            if not fields:
                return _ok({"instructor": _instructor_to_dict(instructor)})
            instructor.save(update_fields=[*fields, "updated_at"])
    except people_names.NameAsked as asked:
        return _asked(request, asked)
    except IntegrityError:
        return _err(
            "Another instructor already has this name or email", code="DUPLICATE", status=409
        )
    details: dict[str, object] = {"id": instructor.pk, "fields": sorted(fields)}
    if "is_active" in fields:
        details["is_active"] = instructor.is_active
    log_audit_event(request, action="instructor_update", status="success", details=details)
    return _ok({"instructor": _instructor_to_dict(instructor)})


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
def instructors_set_active_view(request: HttpRequest) -> HttpResponse:
    payload, err = _safe_json(request)
    if err:
        return err
    refused = _keep_finished_timetables(request, payload.get("id"))
    if refused:
        return refused
    with audited_transaction():
        instructor = Instructor.objects.select_for_update().filter(pk=payload.get("id")).first()
        if instructor is None:
            return _err("Instructor not found", code="NOT_FOUND", status=404)
        refused = _refuse_change(request, instructor)
        if refused:
            return refused
        instructor.is_active = bool(payload.get("is_active", True))
        instructor.save(update_fields=["is_active", "updated_at"])
    log_audit_event(
        request,
        action="instructor_set_active",
        status="success",
        details={"id": instructor.pk, "is_active": instructor.is_active},
    )
    return _ok({"instructor": _instructor_to_dict(instructor)})


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def instructor_advisors_view(request: HttpRequest) -> JsonResponse:
    """Existing ``AcademicAdvisor`` people, to seed a new instructor from."""
    from core.models import AcademicAdvisor

    qs = AcademicAdvisor.objects.all()
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(email__icontains=q))
    scope = _manage_scope(request)
    if scope is None:
        advisors = list(qs.order_by("full_name")[:500])
    else:
        # A head seeds instructors from their own department's advisors only.
        advisors = [a for a in qs.order_by("full_name") if _programmes(a.department) & scope][:500]
    existing = set(Instructor.objects.values_list("normalised_name", flat=True))
    teaching = set(
        Instructor.objects.filter(person__isnull=False).values_list("person_id", flat=True)
    )
    return _ok(
        {
            "advisors": [
                {
                    "advisor_id": a.advisor_id,
                    "full_name": a.full_name,
                    "email": a.email,
                    "department": a.department,
                    "already_instructor": a.person_id in teaching
                    or (normalise_instructor(a.full_name) or "") in existing,
                }
                for a in advisors
            ]
        }
    )


# ── Course assignment ────────────────────────────────────────────


def _page_too_old(request: HttpRequest) -> JsonResponse:
    return _err(in_language(request, ListsOfAProgramme.text), code="PAGE_TOO_OLD", status=400)


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def course_assignments_view(request: HttpRequest) -> HttpResponse:
    """A department's courses and who may teach them, on one side (``teachers_of``).

    ``may_change`` is whether this user names the teachers of this department's courses. The
    term says which electives are ``offered_this_term``: the planning term, or the one asked
    for with ``?year=`` and ``?term=``.
    """
    if "program" in request.GET:
        return _page_too_old(request)
    department = (request.GET.get("department") or "").strip()
    section = (request.GET.get("section") or "").strip().upper()
    programmes = course_department.programmes_of(department, course_department.homes())
    if not programmes:
        return _err("Unknown department", code="VALIDATION", status=400)
    if section not in SIDES:
        return _err("section must be M or F", code="VALIDATION", status=400)
    refused = _refuse_lists(request, TEACHERS_VIEW, department, section)
    if refused:
        return refused
    defaults = load_defaults()
    year = (request.GET.get("year") or "").strip() or defaults["academic_year"]
    term = _parse_int_or_none(request.GET.get("term"))
    if term is None:
        term = defaults["term"]
    return _ok(
        {
            "department": department,
            "section": section,
            "year": year,
            "term": term,
            "may_change": names_teachers(request, programmes, section),
            "courses": teachers_of(department, year, term, side=section),
        }
    )


def _record_list(request: HttpRequest, section: str) -> Callable[[TeacherList, Teachers], object]:
    """One audit row for each list that changed: ids and numbers only, no names."""
    actor_username, actor_role = audit_actor(request)

    def notes(teachers: Teachers) -> list[dict[str, int | None]]:
        return [{"id": one, "max_sections": most} for one, most in teachers]

    def record(one: TeacherList, before: Teachers) -> None:
        record_audit_event(
            actor_username=actor_username,
            actor_role=actor_role,
            action="course_instructor_set",
            endpoint=request.path,
            method=str(request.method),
            status="success",
            details={
                "actor_user_id": request.user.pk,
                "course": one.key.course,
                "students_of": one.key.students_of,
                "section": section,
                "before": notes(before),
                "instructors": notes(one.teachers),
            },
        )

    return record


_TEACHERS_CHANGED = (
    "Somebody else has changed these teachers meanwhile. Nothing was saved.",
    "غيّر شخص آخر هؤلاء المدرسين في هذه الأثناء. لم يُحفظ شيء.",
)
_NOT_RECORDED = (
    "The change could not be recorded in the audit log, so nothing was saved.",
    "تعذّر تدوين التغيير في سجل العمليات، لذلك لم يُحفظ شيء.",
)


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
def course_assignment_set_view(request: HttpRequest) -> HttpResponse:
    """Save who teaches some courses of one side: all of these lists, or none of them.

    ``{"section": "M", "lists": [{"course", "students_of", "instructors": [{"id",
    "max_sections"}], "seen"}]}``. ``seen`` is the ``version`` the list had when it was read,
    here or in "Term setup". When somebody else has saved one of them since, the answer is 409
    ``STALE``, with each of those as it is now in ``details.lists``.

    Only the department that teaches a course names its teachers, or for a course of another
    college the one whose students take it.
    """
    payload, err = _safe_json(request)
    if err:
        return err
    if "lists" not in payload:
        return _page_too_old(request)
    section = _text(payload.get("section")).upper()
    if section not in SIDES:
        return _err("section must be M or F", code="VALIDATION", status=400)
    try:
        lists = teacher_lists_of(payload["lists"])
    except ListsOfAProgramme:
        return _page_too_old(request)
    except BadTeacherLists as exc:
        return _err(str(exc), code="VALIDATION", status=400)
    if not lists:
        return _err("lists must name at least one course", code="VALIDATION", status=400)
    on_file = TeacherLists(section)
    if unknown := [one.key.code for one in lists if not on_file.can_be(one.key)]:
        return _err(f"There is no list for {unknown[0]}", code="NOT_FOUND", status=404)
    for department in sorted({on_file.in_charge(one.key) for one in lists}):
        refused = _refuse_lists(request, TEACHERS_ASSIGN, department, section)
        if refused:
            return refused
    try:
        saved = save_teacher_lists(section, lists, record=_record_list(request, section))
    except UnknownTeacher as exc:
        return _err(str(exc), code="NOT_FOUND", status=404)
    except TeacherListsChanged as exc:
        return _err(
            in_language(request, _TEACHERS_CHANGED),
            code="STALE",
            status=409,
            details={"lists": exc.lists},
        )
    except AuditUnavailable:
        return _err(in_language(request, _NOT_RECORDED), code="AUDIT_UNAVAILABLE", status=503)
    return _ok({"section": section, "lists": [saved.to_wire(one.key) for one in lists]})


# Scenario-wide: it rewrites the names of every programme's sections, so it
# belongs to the one role that is not limited to a department.
@role_required(ROLE_SUPER_ADMIN)
@require_POST
def course_assignment_reconcile_view(request: HttpRequest) -> JsonResponse:
    """Re-fan current course-assignment names into an existing scenario's
    timetable (so edits reach an already-built scenario without a rebuild)."""
    from core.models import TimetableScenario
    from core.services.course_instructor_assignment import reconcile_scenario_instructors

    payload, err = _safe_json(request)
    if err:
        return err
    scenario = TimetableScenario.objects.filter(pk=payload.get("scenario_id")).first()
    if scenario is None:
        return _err("Scenario not found", code="NOT_FOUND", status=404)
    if is_one_teacher_active():
        # One teacher per section: the names come from the map the engine
        # charges (no row is written here), so never under a running job, and
        # never into a published timetable.
        from core.services.timetable_mutation_guard import reject_active_planner_job

        busy = reject_active_planner_job(scenario.id)
        if busy is not None:
            return busy
        if scenario.status == "published":
            return _err("Cannot modify published scenario", code="SCENARIO_PUBLISHED", status=409)
    updated = reconcile_scenario_instructors(scenario)
    log_audit_event(
        request,
        action="course_instructor_reconcile",
        status="success",
        details={"scenario_id": scenario.id, "sections_updated": updated},
    )
    return _ok({"scenario_id": scenario.id, "sections_updated": updated})


# ── Teaching-time rules ──────────────────────────────────────────
#
# What the rules MEAN is defined once in core/services/instructor_availability.py.
# Here they are only read, validated and replaced as a set. A save carries the
# revision the editor loaded; a different stored revision means someone else
# saved in between, and the request is refused (409 STALE) with the fresh rules
# so nothing is overwritten unseen.

_RULE_FIELDS = ("kind", "day_mask", "start_minute", "end_minute", "note")


def _positive_id(value: int) -> int | None:
    """Within the database's integer range (a longer one would not query)."""
    return value if 0 < value < 2**63 else None


def _query_instructor_id(value: object) -> int | None:
    """An instructor id from the query string: ASCII digits only, nothing else."""
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return _positive_id(int(value))
    return None


def _body_instructor_id(value: object) -> int | None:
    """An instructor id from a JSON body: a positive int, never a bool or a string."""
    if isinstance(value, int) and not isinstance(value, bool):
        return _positive_id(value)
    return None


def _instructor_brief(instructor: Instructor) -> dict[str, object]:
    return {
        "id": instructor.pk,
        "full_name": instructor.full_name,
        "full_name_ar": instructor.full_name_ar,
        "is_active": instructor.is_active,
    }


def _rule_sort_key(rule: dict[str, Any]) -> tuple[str, int, int, int, int]:
    mask = rule["day_mask"]
    first_day = (mask & -mask).bit_length() - 1
    return (rule["kind"], first_day, rule["start_minute"], rule["end_minute"], mask)


def _stored_rules(instructor: Instructor) -> list[dict[str, Any]]:
    """The instructor's stored rules in display order: kind, first day, start, end."""
    rows = InstructorTimeRule.objects.filter(instructor=instructor).values(*_RULE_FIELDS)
    return sorted(rows, key=_rule_sort_key)


def _rule_to_wire(rule: dict[str, Any]) -> dict[str, object]:
    return {
        "kind": rule["kind"],
        "days": list(days_from_mask(rule["day_mask"])),
        "start": to_hhmm(rule["start_minute"]),
        "end": to_hhmm(rule["end_minute"]),
        "note": rule["note"],
        "all_day": rule["start_minute"] == 0 and rule["end_minute"] == MINUTES_PER_DAY,
    }


def _rule_to_audit(rule: dict[str, Any]) -> str:
    """``kind|DAYS|HH:MM-HH:MM`` — the rule without its note."""
    days = ",".join(days_from_mask(rule["day_mask"]))
    window = f"{to_hhmm(rule['start_minute'])}-{to_hhmm(rule['end_minute'])}"
    return f"{rule['kind']}|{days}|{window}"


def _open_for(instructor_id: int, rules: list[dict[str, Any]]) -> dict[str, Any]:
    availability = compile_rules(
        TimeRule(
            instructor_id, rule["kind"], rule["day_mask"], rule["start_minute"], rule["end_minute"]
        )
        for rule in rules
    )
    return open_summary(availability, instructor_id, default_period_grid())


def _rules_payload(instructor: Instructor, rules: list[dict[str, Any]]) -> dict[str, object]:
    return {
        "instructor": _instructor_brief(instructor),
        "rules": [_rule_to_wire(rule) for rule in rules],
        "revision": rules_revision(rules),
        "open": _open_for(instructor.pk, rules),
    }


def _time_rule_summaries(instructor_ids: list[int]) -> dict[int, dict[str, object]]:
    """Per instructor: rule count and the feasibility summary of the default
    periods (``instructor_availability.feasibility_summary``) — one query for all."""
    rules = load_time_rules(instructor_ids)
    counts: dict[int, int] = {}
    for rule in rules:
        counts[rule.instructor_id] = counts.get(rule.instructor_id, 0) + 1
    availability = compile_rules(rules)
    grid = default_period_grid()
    return {
        pk: {"count": counts.get(pk, 0), "open": open_summary(availability, pk, grid)}
        for pk in instructor_ids
    }


def _rule_error(index: int, field: str, code: str) -> dict[str, object]:
    return {"index": index, "field": field, "code": code}


def _clean_rule(index: int, item: object) -> tuple[dict[str, Any] | None, list[dict[str, object]]]:
    """One wire rule -> a storable row, or every problem it has.

    The wire is strings only and is never coerced: days are SUN..THU codes,
    times ASCII "HH:MM" ("24:00" only as an end), a note is a string.
    """
    if not isinstance(item, dict):
        return None, [_rule_error(index, "rule", "rule_not_object")]
    errors: list[dict[str, object]] = []
    kind = item.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        errors.append(_rule_error(index, "kind", "kind_invalid"))
    days = item.get("days")
    mask = 0
    if days is None or days == []:
        errors.append(_rule_error(index, "days", "days_empty"))
    elif not isinstance(days, list):
        errors.append(_rule_error(index, "days", "days_invalid"))
    else:
        indexes = [wire_day_index(day) for day in days]
        if None in indexes:
            errors.append(_rule_error(index, "days", "days_invalid"))
        else:
            # A repeated day is the same day: the mask dedupes it.
            mask = sum({1 << day for day in indexes if day is not None})
    start = wire_minutes(item.get("start"), end=False)
    if start is None:
        errors.append(_rule_error(index, "start", "start_invalid"))
    end = wire_minutes(item.get("end"), end=True)
    if end is None:
        errors.append(_rule_error(index, "end", "end_invalid"))
    elif start is not None and end <= start:
        errors.append(_rule_error(index, "end", "end_not_after_start"))
    raw_note = item.get("note", "")
    note = ""
    if not isinstance(raw_note, str):
        errors.append(_rule_error(index, "note", "note_invalid"))
    else:
        note = raw_note.strip()
        if len(note) > MAX_NOTE_LENGTH:
            errors.append(_rule_error(index, "note", "note_too_long"))
    if errors:
        return None, errors
    rule = {"kind": kind, "day_mask": mask, "start_minute": start, "end_minute": end, "note": note}
    return rule, []


def _clean_rules(raw: object) -> tuple[list[dict[str, Any]], list[dict[str, object]]]:
    """A replace-all rule list -> storable rows, and EVERY error in the list."""
    if not isinstance(raw, list):
        return [], [_rule_error(-1, "rules", "rules_not_list")]
    if len(raw) > MAX_RULES_PER_INSTRUCTOR:
        # One error and nothing else: per-item errors of an over-long list
        # would let one small request build an unbounded response.
        return [], [_rule_error(-1, "rules", "too_many")]
    errors: list[dict[str, object]] = []
    clean: list[dict[str, Any]] = []
    seen: set[tuple[object, ...]] = set()
    for index, item in enumerate(raw):
        rule, problems = _clean_rule(index, item)
        errors += problems
        if rule is None:
            continue
        identity = (rule["kind"], rule["day_mask"], rule["start_minute"], rule["end_minute"])
        if identity in seen:
            errors.append(_rule_error(index, "rule", "duplicate"))
        seen.add(identity)
        clean.append(rule)
    return clean, errors


def _rule_set(rules: list[dict[str, Any]]) -> set[tuple[object, ...]]:
    return {tuple(rule[field] for field in _RULE_FIELDS) for rule in rules}


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def instructor_time_rules_view(request: HttpRequest) -> JsonResponse:
    """One instructor's teaching-time rules, their revision, and the default
    teaching periods they leave open (``grid`` lets the editor preview edits)."""
    instructor_id = _query_instructor_id(request.GET.get("instructor_id"))
    if instructor_id is None:
        return _err("instructor_id must be an integer", code="VALIDATION", status=400)
    instructor = Instructor.objects.filter(pk=instructor_id).first()
    if instructor is None:
        return _err("Instructor not found", code="NOT_FOUND", status=404)
    if not _can_manage(instructor, _manage_scope(request)):
        return _outside_department()
    payload = _rules_payload(instructor, _stored_rules(instructor))
    return _ok({**payload, "grid": default_period_grid()})


@role_required(ROLE_GENERAL_ADVISOR)
@require_POST
def instructor_time_rules_set_view(request: HttpRequest) -> HttpResponse:
    """Replace one instructor's teaching-time rules as a whole set.

    Body ``{instructor_id, expected_revision, rules: [...]}``. Every validation
    problem is reported at once (``details.errors``: ``{index, field, code}``,
    index -1 for the request itself). A stale ``expected_revision`` is refused
    with 409 ``STALE`` and the stored rules. Saving the stored set again
    rewrites nothing and audits nothing.
    """
    payload, err = _safe_json(request)
    if err:
        return err
    errors: list[dict[str, object]] = []
    instructor_id = _body_instructor_id(payload.get("instructor_id"))
    if instructor_id is None:
        errors.append(_rule_error(-1, "instructor_id", "instructor_id_invalid"))
    expected = payload.get("expected_revision")
    if not isinstance(expected, str) or not expected:
        errors.append(_rule_error(-1, "expected_revision", "revision_required"))
    rules, rule_errors = _clean_rules(payload.get("rules"))
    errors += rule_errors
    if errors:
        return _err(
            "The time rules are not valid",
            code="VALIDATION",
            status=400,
            details={"errors": errors},
        )

    refused = _keep_finished_timetables(request, instructor_id)
    if refused:
        return refused
    with audited_transaction():
        # The row lock serialises two saves of the same instructor, so the
        # revision compared below is the one this save replaces.
        instructor = Instructor.objects.select_for_update().filter(pk=instructor_id).first()
        if instructor is None:
            return _err("Instructor not found", code="NOT_FOUND", status=404)
        refused = _refuse_change(request, instructor)
        if refused:
            return refused
        before = _stored_rules(instructor)
        revision = rules_revision(before)
        if expected != revision:
            return _err(
                "The time rules changed since they were loaded",
                code="STALE",
                status=409,
                details={"rules": [_rule_to_wire(rule) for rule in before], "revision": revision},
            )
        if _rule_set(rules) == _rule_set(before):
            return _ok(_rules_payload(instructor, before))
        InstructorTimeRule.objects.filter(instructor=instructor).delete()
        InstructorTimeRule.objects.bulk_create(
            InstructorTimeRule(instructor=instructor, **rule) for rule in rules
        )
        after = _stored_rules(instructor)

    details: dict[str, object] = {
        "id": instructor.pk,
        "before": [_rule_to_audit(rule) for rule in before],
        "after": [_rule_to_audit(rule) for rule in after],
    }
    if _notes_changed(before, after):
        details["notes_changed"] = True
    log_audit_event(request, action="instructor_time_rules_set", status="success", details=details)
    return _ok(_rules_payload(instructor, after))


def _notes_changed(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> bool:
    """Whether a save changed any note (the audit records only THAT, never the text).

    True when the notes written differ (one added, removed or edited), or when
    the rules themselves are the same -- a save that went through and changed
    no rule changed a note (one moved to another rule, say).
    """

    def notes(rules: list[dict[str, Any]]) -> list[str]:
        return sorted(rule["note"] for rule in rules if rule["note"])

    def windows(rules: list[dict[str, Any]]) -> list[str]:
        return sorted(_rule_to_audit(rule) for rule in rules)

    return notes(before) != notes(after) or windows(before) == windows(after)


# ── Load report ──────────────────────────────────────────────────


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def instructor_load_report_view(request: HttpRequest) -> JsonResponse:
    """What each instructor has been named for, and the credit hours it comes to.

    A course counts once for each list that names them: one for the men and one for the women,
    and for a course of another college one for each department (``students_of`` has its
    names). The hours are held against ``max_weekly_hours`` (``load_status``). ``?section=`` is
    for one side alone.
    """
    asked = (request.GET.get("section") or "").strip().upper()
    scope, titles = _manage_scope(request), course_department.titles()
    per: dict[int, dict[str, Any]] = {}
    for side in [asked] if asked in SIDES else SIDES:
        lists = TeacherLists(side)
        seen = {
            department: sees_teachers(
                request, course_department.programmes_of(department, lists.homes), side
            )
            for department in set(lists.homes.values())
        }
        for key in lists.keys():
            hours = lists.about(key).credit_hours
            for teacher, most in lists.teachers(key):
                instructor = lists.people[teacher]
                acc = per.setdefault(
                    teacher,
                    {
                        "instructor": instructor,
                        "courses": [],
                        # A head sees the teachers of their department and of its courses,
                        # each with their whole load, so a shared teacher is not over-booked.
                        "seen": _can_manage(instructor, scope),
                    },
                )
                acc["seen"] |= seen.get(lists.in_charge(key), scope is None)
                acc["courses"].append(
                    {
                        "course": key.course,
                        "course_code": key.code,
                        "section": side,
                        "students_of": titles.get(key.students_of),
                        "max_sections": most,
                        "credit_hours": hours,
                    }
                )

    rows: list[dict[str, object]] = []
    tot_courses = tot_credit = 0
    for acc in sorted(per.values(), key=lambda one: one["instructor"].full_name):
        if not acc["seen"]:
            continue
        instr = acc["instructor"]
        max_h = instr.max_weekly_hours
        load = sum(one["credit_hours"] or 0 for one in acc["courses"])
        if max_h is None:
            load_status = "na"
        elif load > max_h:
            load_status = "over"
        elif load == max_h:
            load_status = "at"
        else:
            load_status = "under"
        rows.append(
            {
                "instructor_id": instr.pk,
                "full_name": instr.full_name,
                "full_name_ar": instr.full_name_ar,
                "department": instr.department,
                "course_count": len(acc["courses"]),
                "courses": acc["courses"],
                "distinct_courses": len({one["course"] for one in acc["courses"]}),
                "total_credit_hours": load,
                "max_weekly_hours": max_h,
                "load_status": load_status,
            }
        )
        tot_courses += len(acc["courses"])
        tot_credit += load

    return _ok(
        {
            "rows": rows,
            "totals": {
                "instructors": len(rows),
                "course_count": tot_courses,
                "total_credit_hours": tot_credit,
            },
        }
    )
