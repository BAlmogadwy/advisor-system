import io
import re

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_GET, require_POST

from core.authz import role_required
from core.management.commands.seed_advisors import Command as SeedAdvisorsCommand
from core.management.commands.seed_advisors import StalePreviewError
from core.models import AcademicAdvisor, Person
from core.services import people_names
from core.services.access import guards
from core.services.access.catalogue import STUDENTS_VIEW
from core.services.access.refusals import in_language
from core.services.access.resolver import enabled
from core.services.advisors import (
    EMPTY_CASELOAD,
    advisor_caseloads,
    assign_students_to_advisors,
    ensure_students_advisor_column,
    list_academic_advisors,
    list_students_by_advisor,
    parse_student_advisor_csv,
    resolve_roster_scope,
    upsert_academic_advisor,
)
from core.services.audit import log_audit_event
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, get_user_scope
from core.utils import parse_json_body as _parse_json_body


def _advisors_by_roles(request: HttpRequest) -> JsonResponse:
    """The person themselves, the advisors of their programmes, and whoever advises one
    of their students; each with the numbers of those students only."""
    mine = guards.access(request)
    caseloads = advisor_caseloads(mine.students(STUDENTS_VIEW))
    programmes = mine.programmes(STUDENTS_VIEW)
    items = [
        {**advisor, **caseloads.get(advisor["advisor_id"], EMPTY_CASELOAD)}
        for advisor in list_academic_advisors()["items"]
        if programmes is None
        or advisor["advisor_id"] in caseloads
        or advisor["advisor_id"] == mine.advisor_id
        or programmes & set(advisor["departments"])
    ]
    return JsonResponse({"count": len(items), "items": items})


@role_required(ROLE_GENERAL_ADVISOR)
@require_GET
def advisors_list_view(request: HttpRequest) -> JsonResponse:
    if enabled():
        return _advisors_by_roles(request)
    payload = list_academic_advisors()
    scope = get_user_scope(request.user)
    role = str(scope.get("role", ""))

    items = list(payload.get("items", []))
    departments: list[str] | None = None
    if role == ROLE_GENERAL_ADVISOR:
        departments = [str(x).upper() for x in scope.get("departments", [])]
        allowed = set(departments)
        items = [
            a for a in items if any(str(d).upper() in allowed for d in a.get("departments", []))
        ]
    elif role != ROLE_SUPER_ADMIN:
        own = str(scope.get("advisor_id", "")).strip()
        items = [a for a in items if str(a.get("advisor_id", "")).strip() == own]

    caseloads = advisor_caseloads(departments)
    items = [{**a, **caseloads.get(str(a.get("advisor_id", "")), EMPTY_CASELOAD)} for a in items]
    return JsonResponse({"count": len(items), "items": items})


def _person_of_advisor(
    advisor_id: str, full_name: str, department: str, *, by: str, answer: str
) -> Person:
    """Who the advisor with this number is, or ``NameAsked``. A new name of an advisor we have
    becomes the person's main name; the old spelling stays known."""
    people_names.hold_the_list()  # first: a save beside this one may give the row its person
    row = AcademicAdvisor.objects.filter(advisor_id=advisor_id).first()
    if row is None:
        return people_names.typed(
            full_name,
            people_names.ADVISOR,
            source=people_names.ADVISOR_SCREEN,
            by=by,
            answer=answer,
            programmes=people_names.programmes_in(department),
        )
    source = people_names.ADVISOR_SCREEN
    person = people_names.person_of_row(row, source=source)
    people_names.rename(person, full_name, source=source, by=by, answer=answer)
    person.name = full_name
    person.save(update_fields=["name"])
    return person


@role_required(ROLE_SUPER_ADMIN)
@require_POST
def advisor_upsert_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err

    advisor_id = str(payload.get("advisor_id", "")).strip()
    full_name = people_names.clean_name(payload.get("full_name"))
    email = str(payload.get("email", "")).strip()
    department = str(payload.get("department", "")).strip()

    if not advisor_id or not full_name or not email or not department:
        log_audit_event(
            request,
            action="advisor.upsert",
            status="error",
            details={"advisor_id": advisor_id, "email": email, "department": department},
            error_text="missing required fields",
        )
        return JsonResponse(
            {"error": "advisor_id, full_name, email, and department are required"},
            status=400,
        )

    try:
        with transaction.atomic():
            person = _person_of_advisor(
                advisor_id,
                full_name,
                department,
                by=request.user.get_username(),
                answer=str(payload.get("person") or ""),
            )
            result = upsert_academic_advisor(advisor_id, full_name, email, department, person)
        log_audit_event(
            request,
            action="advisor.upsert",
            status="success",
            details={"advisor_id": advisor_id, "email": email, "department": department},
        )
        return JsonResponse(result)
    except people_names.NameAsked as asked:
        text = in_language(request, asked.text)
        return JsonResponse(
            {"error": text, "code": asked.code, "question": asked.question()}, status=409
        )
    except Exception as exc:
        msg = str(exc)
        log_audit_event(
            request,
            action="advisor.upsert",
            status="error",
            details={"advisor_id": advisor_id, "email": email, "department": department},
            error_text=msg,
        )
        if (
            "academic_advisors.email" in msg
            or "idx_academic_advisors_email" in msg
            or "UNIQUE constraint failed" in msg
        ):
            return JsonResponse({"error": "Email already exists for another advisor."}, status=400)
        if "advisor_id" in msg and "UNIQUE" in msg:
            return JsonResponse({"error": "Advisor ID already exists."}, status=400)
        return JsonResponse({"error": msg}, status=400)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
def ensure_students_advisor_column_view(request: HttpRequest) -> JsonResponse:
    result = ensure_students_advisor_column()
    log_audit_event(
        request,
        action="advisor.ensure_students_column",
        status="success",
        details=result,
    )
    return JsonResponse(result)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
def assign_students_advisors_view(request: HttpRequest) -> JsonResponse:
    payload, err = _parse_json_body(request)
    if err:
        return err

    mappings = payload.get("mappings")
    csv_text = str(payload.get("csv_text", "")).strip()

    try:
        if isinstance(mappings, list):
            rows = mappings
        elif csv_text:
            rows = parse_student_advisor_csv(csv_text)
        else:
            log_audit_event(
                request,
                action="advisor.assign_students",
                status="error",
                details={"input": "none"},
                error_text="Provide mappings[] or csv_text",
            )
            return JsonResponse({"error": "Provide mappings[] or csv_text"}, status=400)

        result = assign_students_to_advisors(rows)
        log_audit_event(
            request,
            action="advisor.assign_students",
            status="success",
            details={
                "received": result.get("received", len(rows) if isinstance(rows, list) else 0),
                "updated": result.get("updated", 0),
                "errors_count": result.get("errors_count", 0),
            },
        )
        return JsonResponse(result)
    except ValueError as exc:
        log_audit_event(
            request,
            action="advisor.assign_students",
            status="error",
            error_text=str(exc),
        )
        return JsonResponse({"error": str(exc)}, status=400)


@role_required(ROLE_ADVISOR)
@require_GET
def students_by_advisor_view(request: HttpRequest) -> JsonResponse:
    advisor_id = (request.GET.get("advisor_id") or "").strip()
    if not advisor_id:
        return JsonResponse({"error": "advisor_id is required"}, status=400)

    search = (request.GET.get("search") or "").strip() or None
    focus = (request.GET.get("focus") or "").strip() or None
    program_filter = (request.GET.get("program_filter") or "").strip() or None

    try:
        page = max(1, int(request.GET.get("page", "1")))
    except (ValueError, TypeError):
        page = 1
    try:
        page_size = max(0, min(int(request.GET.get("page_size", "50")), 500))
    except (ValueError, TypeError):
        page_size = 50

    forced_advisor_id, allowed_departments, scope_error = resolve_roster_scope(
        request.user, advisor_id
    )
    if scope_error:
        return JsonResponse({"error": scope_error}, status=403)

    return JsonResponse(
        list_students_by_advisor(
            advisor_id,
            search=search,
            focus=focus,
            program_filter=program_filter,
            forced_advisor_id=forced_advisor_id,
            allowed_departments=allowed_departments,
            page=page,
            page_size=page_size,
        )
    )


#: The preview fingerprint the page sends back: seed_advisors' SHA-256 hex digest.
_PREVIEW_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


def _run_seed(**options: object) -> tuple[SeedAdvisorsCommand, str]:
    """Run seed_advisors in this request; return the command and everything it printed."""
    command = SeedAdvisorsCommand()
    out = io.StringIO()
    call_command(command, stdout=out, stderr=out, no_color=True, **options)
    return command, out.getvalue()


def _seed_refused(request: HttpRequest, message: str, status: int = 400) -> JsonResponse:
    log_audit_event(request, action="advisor.seed", status="error", error_text=message)
    return JsonResponse({"ok": False, "error": message}, status=status)


@role_required(ROLE_SUPER_ADMIN)
@require_POST
def seed_advisors_preview_view(request: HttpRequest) -> JsonResponse:
    """The Seed Advisors button's first step: the seed's dry run. It writes nothing.

    The page shows the output and, when the seed would do anything, keeps the
    preview's fingerprint to send back with the confirm.
    """
    try:
        command, output = _run_seed(dry_run=True)
    except Exception as exc:
        log_audit_event(request, action="advisor.seed.preview", status="error", error_text=str(exc))
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)
    log_audit_event(
        request,
        action="advisor.seed.preview",
        status="ok",
        details={"new_accounts": command.new_accounts, "output_length": len(output)},
    )
    return JsonResponse(
        {
            "ok": True,
            "output": output,
            "fingerprint": command.preview_fingerprint,
            "new_accounts": command.new_accounts,
            "questions": [people_names.describe(one) for one in command.questions],
        }
    )


@sensitive_variables()
@role_required(ROLE_SUPER_ADMIN)
@require_POST
def seed_advisors_view(request: HttpRequest) -> JsonResponse:
    """The Seed Advisors button's confirm: run the seed the super admin previewed.

    The page sends back the preview's fingerprint and the shared first password
    typed twice. The seed refuses, writing nothing, unless it would do exactly
    what that preview showed. The password is never echoed, logged or kept, and
    the page never gets a generated one.
    """
    payload, err = _parse_json_body(request)
    if err:
        return err
    fingerprint = payload.get("fingerprint")
    password = payload.get("password", "")
    password_again = payload.get("password_again", "")
    if not isinstance(fingerprint, str) or not _PREVIEW_FINGERPRINT.fullmatch(fingerprint):
        return _seed_refused(request, "Preview the seed first. Nothing was changed.")
    if not isinstance(password, str) or not isinstance(password_again, str):
        return _seed_refused(request, "The password must be text. Nothing was changed.")
    if password != password_again:
        return _seed_refused(request, "The two passwords differ. Nothing was changed.")
    answers = payload.get("answers", {})
    if not isinstance(answers, dict) or not all(isinstance(one, str) for one in answers.values()):
        return _seed_refused(request, "The answers are not usable. Nothing was changed.")
    try:
        command, output = _run_seed(
            expect_preview=fingerprint, password=password or None, answers=answers
        )
    except StalePreviewError as exc:
        return _seed_refused(request, str(exc), status=409)
    except CommandError as exc:
        return _seed_refused(request, str(exc))
    except Exception as exc:
        log_audit_event(request, action="advisor.seed", status="error", error_text=str(exc))
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)
    log_audit_event(
        request,
        action="advisor.seed",
        status="ok",
        details={
            "new_accounts": command.new_accounts,
            "output_length": len(output),
            "answers": answers,
        },
    )
    return JsonResponse({"ok": True, "output": output})
