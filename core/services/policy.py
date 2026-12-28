from django.db.models import Q, QuerySet
from django.http import HttpRequest, JsonResponse

from core.models import Student
from core.services.access import guards
from core.services.access.catalogue import STUDENTS_VIEW
from core.services.access.refusals import in_language, is_arabic, why_not
from core.services.access.resolver import ANY_PROGRAMME, enabled, pairs_of
from core.services.access.targets import Place, codes_of
from core.services.audit import log_audit_event
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_EXAM_COMMITTEE,
    ROLE_GENERAL_ADVISOR,
    ROLE_STUDENT,
    ROLE_SUPER_ADMIN,
    get_user_role,
    get_user_scope,
)


def _policy_deny(
    request: HttpRequest,
    *,
    action: str,
    reason_code: str,
    error: str,
    status: int,
    details: dict[str, object] | None = None,
) -> JsonResponse:
    payload: dict[str, object] = {"error": error, "reason_code": reason_code, "decision": "deny"}
    if details:
        payload.update(details)

    log_audit_event(
        request,
        action=action,
        status="deny",
        details={"reason_code": reason_code, **(details or {})},
        error_text=error,
    )
    return JsonResponse(payload, status=status)


def _policy_allow(
    request: HttpRequest,
    *,
    action: str,
    reason_code: str,
    details: dict[str, object] | None = None,
) -> None:
    log_audit_event(
        request,
        action=action,
        status="allow",
        details={"reason_code": reason_code, **(details or {})},
    )


def _programs_by_role(request: HttpRequest) -> set[str] | None:
    """The programmes this address may name: those of the areas, and those of the
    person's own students. None is every programme."""
    mine = guards.access(request)
    ability = guards.ability_of(request, STUDENTS_VIEW)
    codes = mine.programmes(ability)
    if codes is None:
        return None
    own = Q(pk__in=[])
    for grant in mine.with_ability(ability):
        if grant.advisor_id:
            own |= Q(advisor_id=grant.advisor_id)
    of_own = Student.objects.filter(own).values_list("program", flat=True).distinct()
    return set(codes) | {str(code).strip().upper() for code in of_own if code}


def allowed_programs_for_request(request: HttpRequest) -> set[str] | None:
    if enabled():
        return _programs_by_role(request)
    scope = get_user_scope(request.user)
    role = str(scope.get("role", ""))

    if role == ROLE_EXAM_COMMITTEE:
        return set()

    if role == ROLE_SUPER_ADMIN:
        return None

    if role == ROLE_GENERAL_ADVISOR:
        allowed = {str(x).upper() for x in scope.get("departments", []) if str(x).strip()}
        return allowed if allowed else set()

    own_advisor = str(scope.get("advisor_id", "")).strip()
    if not own_advisor:
        return set()

    programs = (
        Student.objects.filter(
            advisor_id=own_advisor,
        )
        .exclude(
            program__isnull=True,
        )
        .exclude(
            program="",
        )
        .values_list("program", flat=True)
        .distinct()
    )
    return {str(p).strip().upper() for p in programs if p is not None}


#: Whose students a report may hold: None for whole programmes, an advisor's id, or
#: (while the roles decide) a condition on ``Student``.
StudentFilter = str | Q | None


def advisor_filter_for_request(request: HttpRequest) -> StudentFilter:
    """Whose students a report may hold: the ``advisor_id`` for ``students_of_advisor``.

    ``None`` is only for the two roles that see whole programmes. An ADVISOR gets
    their own id. A blank text means no student at all: an advisor without an id,
    or a role that has no students.
    """
    if enabled():
        covered = guards.access(request).students(guards.ability_of(request, STUDENTS_VIEW))
        return covered if covered != Q() else None
    scope = get_user_scope(request.user)
    role = scope["role"]
    if role in (ROLE_SUPER_ADMIN, ROLE_GENERAL_ADVISOR):
        return None
    return str(scope["advisor_id"]).strip() if role == ROLE_ADVISOR else ""


def students_of_advisor(
    students: QuerySet[Student], advisor_id: StudentFilter
) -> QuerySet[Student]:
    """``students`` narrowed to one advisor's own; ``None`` leaves them as they are.

    A student without an advisor has a blank ``advisor_id``, so a blank id is never
    compared with it: it selects nobody.
    """
    if advisor_id is None:
        return students
    if isinstance(advisor_id, Q):
        return students.filter(advisor_id)
    own = advisor_id.strip()
    return students.filter(advisor_id=own) if own else students.none()


PROGRAMME_NEEDED = (
    "Please choose a programme: your role covers some of them only.",
    "يُرجى اختيار البرنامج، لأن دورك يشمل بعض البرامج فقط.",
)
PROGRAMME_NOT_YOURS = ("Your role does not cover this programme.", "لا يشمل دورك هذا البرنامج.")


def require_program_scope(
    request: HttpRequest,
    program: str | None,
    *,
    require_program_for_scoped: bool = True,
) -> JsonResponse | None:
    if get_user_role(request.user) == ROLE_EXAM_COMMITTEE:
        return _policy_deny(
            request,
            action="policy.program_scope",
            reason_code="EXAM_COMMITTEE_EXAM_ONLY",
            error="Exam Committee access is limited to exam timetables.",
            status=403,
        )
    allowed = allowed_programs_for_request(request)
    if allowed is None:
        _policy_allow(
            request,
            action="policy.program_scope",
            reason_code="PROGRAM_SCOPE_BYPASS_SUPER_ADMIN",
            details={"program": (program or "").strip().upper() or None},
        )
        return None

    p = (program or "").strip().upper()
    asked = codes_of(p) if enabled() else ({p} if p else set())
    if require_program_for_scoped and not p:
        return _policy_deny(
            request,
            action="policy.program_scope",
            reason_code="PROGRAM_SCOPE_MISSING_PROGRAM",
            error=in_language(request, PROGRAMME_NEEDED),
            status=400,
            details={"allowed_programs": sorted(allowed)},
        )

    if asked - allowed:
        return _policy_deny(
            request,
            action="policy.program_scope",
            reason_code="PROGRAM_SCOPE_OUTSIDE_ALLOWED",
            error=in_language(request, PROGRAMME_NOT_YOURS),
            status=403,
            details={"allowed_programs": sorted(allowed), "program": p},
        )

    _policy_allow(
        request,
        action="policy.program_scope",
        reason_code="PROGRAM_SCOPE_ALLOWED",
        details={"program": p or None},
    )
    return None


def require_cohort_scope(
    request: HttpRequest, program: str | None, section: str | None
) -> JsonResponse | None:
    """For counts over whole programmes, which no list of students narrows: the roles
    must cover each programme on each side that is counted."""
    denied = require_program_scope(request, program)
    if denied is not None or not enabled():
        return denied
    ability = guards.ability_of(request, STUDENTS_VIEW)
    pairs = pairs_of(codes_of(program) or {ANY_PROGRAMME}, section)
    mine = guards.access(request)
    if mine.covers_each(ability, pairs):
        return None
    return _policy_deny(
        request,
        action="policy.program_scope",
        reason_code="PROGRAM_SCOPE_OUTSIDE_ALLOWED",
        error=why_not(mine, ability, Place(pairs, thing="report"), arabic=is_arabic(request)),
        status=403,
        details={"program": program, "section": section},
    )


def require_student_scope(request: HttpRequest, student_id: int) -> JsonResponse | None:
    if get_user_role(request.user) == ROLE_EXAM_COMMITTEE:
        return _policy_deny(
            request,
            action="policy.student_scope",
            reason_code="EXAM_COMMITTEE_EXAM_ONLY",
            error="Exam Committee access is limited to exam timetables.",
            status=403,
        )
    row = Student.objects.filter(student_id=student_id).values_list("advisor_id", "program").first()
    scope = get_user_scope(request.user)
    role = str(scope.get("role", ""))

    def _not_found() -> JsonResponse:
        return _policy_deny(
            request,
            action="policy.student_scope",
            reason_code="STUDENT_SCOPE_NOT_FOUND",
            error=f"Student not found: {student_id}",
            status=404,
            details={"student_id": student_id},
        )

    # A role that sees only some students gets one answer for every other number, so
    # that the answer does not say which numbers exist. It has no advisor and no
    # programme here, and so is refused below.
    if not row and not enabled() and role not in (ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ROLE_STUDENT):
        return _not_found()
    advisor, program = row or (None, None)
    student_advisor_id = "" if advisor is None else str(advisor).strip()
    student_program = "" if program is None else str(program).strip().upper()

    if role == ROLE_STUDENT:
        # A student may only ever touch their OWN record. Identity comes from the
        # session (scope['student_id']), never the requested id.
        own = scope.get("student_id")
        if own is None or int(own) != int(student_id):
            return _policy_deny(
                request,
                action="policy.student_scope",
                reason_code="STUDENT_SCOPE_SELF_ONLY",
                error="Students may only access their own record.",
                status=403,
                details={"student_id": student_id},
            )
        if not row:
            return _not_found()
        _policy_allow(
            request,
            action="policy.student_scope",
            reason_code="STUDENT_SCOPE_SELF",
            details={"student_id": student_id},
        )
        return None

    if enabled():
        ability = guards.ability_of(request, STUDENTS_VIEW)
        if not row and guards.access(request).covers_student(ability, {}):
            return _not_found()  # to a role over the whole college only
        if not guards.covers_student(request, ability, student_id):
            by_area = guards.access(request).has_area(ability)
            return _policy_deny(
                request,
                action="policy.student_scope",
                reason_code="STUDENT_SCOPE_DEPARTMENT_MISMATCH"
                if by_area
                else "STUDENT_SCOPE_ADVISOR_MISMATCH",
                error="Student is outside your department scope."
                if by_area
                else "Student is outside your advisor scope.",
                status=403,
                details={"student_id": student_id},
            )
        _policy_allow(
            request,
            action="policy.student_scope",
            reason_code="STUDENT_SCOPE_ALLOWED",
            details={"student_id": student_id},
        )
        return None

    if role == ROLE_ADVISOR:
        own_advisor = str(scope.get("advisor_id", "")).strip()
        if not own_advisor or own_advisor != student_advisor_id:
            return _policy_deny(
                request,
                action="policy.student_scope",
                reason_code="STUDENT_SCOPE_ADVISOR_MISMATCH",
                error="Student is outside your advisor scope.",
                status=403,
                details={"student_id": student_id},
            )

    if role == ROLE_GENERAL_ADVISOR:
        allowed = {str(x).upper() for x in scope.get("departments", []) if str(x).strip()}
        if not allowed or student_program not in allowed:
            return _policy_deny(
                request,
                action="policy.student_scope",
                reason_code="STUDENT_SCOPE_DEPARTMENT_MISMATCH",
                error="Student is outside your department scope.",
                status=403,
                details={"allowed_programs": sorted(allowed), "student_id": student_id},
            )

    _policy_allow(
        request,
        action="policy.student_scope",
        reason_code="STUDENT_SCOPE_ALLOWED",
        details={"student_id": student_id, "student_program": student_program or None},
    )
    return None
