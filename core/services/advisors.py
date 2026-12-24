import csv
import io
import logging
import re
import time
import unicodedata
from typing import Any

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import Coalesce, Upper

from core.models import AcademicAdvisor, Student
from core.services.academic_settings import load_defaults
from core.services.access.catalogue import STUDENTS_VIEW
from core.services.access.resolver import access_of, enabled
from core.services.advisor_names import (
    advisor_display_name,
    clean_advisor_name,
    is_numeric_advisor_id,
)
from core.services.high_priority_missing import run_missing_high_priority_report
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, get_user_scope

logger = logging.getLogger(__name__)

#: Which students of an advisor's list a caller is given: None for all of them, the
#: programmes of a department, or (while the roles decide) a condition on ``Student``.
ProgrammeFilter = list[str] | Q | None


def normalize_arabic(text: str) -> str:
    """Normalize Arabic text for comparison: unify hamza/alef variants."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u0625", "\u0627")  # إ -> ا
    text = text.replace("\u0623", "\u0627")  # أ -> ا
    text = text.replace("\u0622", "\u0627")  # آ -> ا
    return text.strip()


# ── Arabic → English transliteration ─────────────────────────────────
_AR_TO_EN: dict[str, str] = {
    "ا": "a",
    "أ": "a",
    "إ": "i",
    "آ": "a",
    "ب": "b",
    "ت": "t",
    "ث": "th",
    "ج": "j",
    "ح": "h",
    "خ": "kh",
    "د": "d",
    "ذ": "dh",
    "ر": "r",
    "ز": "z",
    "س": "s",
    "ش": "sh",
    "ص": "s",
    "ض": "d",
    "ط": "t",
    "ظ": "dh",
    "ع": "a",
    "غ": "gh",
    "ف": "f",
    "ق": "q",
    "ك": "k",
    "ل": "l",
    "م": "m",
    "ن": "n",
    "ه": "h",
    "و": "w",
    "ي": "y",
    "ى": "a",
    "ة": "h",
    "ء": "a",
    "ئ": "e",
    "ؤ": "o",
}


def transliterate_arabic(text: str) -> str:
    """Convert Arabic text to a lowercase English transliteration.

    Keeps existing ASCII letters/digits. Strips diacritics (tashkeel).
    Non-mappable characters are dropped.
    """
    # Strip tashkeel (Arabic diacritics: fatha, damma, kasra, sukun, shadda, etc.)
    text = re.sub(r"[\u0610-\u061A\u064B-\u065F\u0670]", "", text)
    result: list[str] = []
    for ch in text:
        if ch.isascii() and (ch.isalnum() or ch in "_ "):
            result.append(ch.lower())
        elif ch in _AR_TO_EN:
            result.append(_AR_TO_EN[ch])
        elif ch == " ":
            result.append(" ")
        # else: skip unmappable characters
    return "".join(result).strip()


def _normalize_departments(raw: str) -> tuple[str, list[str]]:
    parts = [p.strip().upper() for p in str(raw).replace(";", ",").split(",") if p.strip()]
    seen: list[str] = []
    for p in parts:
        if p not in seen:
            seen.append(p)
    return ",".join(seen), seen


def _to_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return default
    return default


def _to_float(value: object, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return default
    return default


_HP_CACHE_TTL_SECONDS = 300
_hp_missing_cache: dict[tuple[str, int, int], tuple[float, dict[int, list[dict[str, object]]]]] = {}


def _report_parity_for_current_term(current_term: int) -> int:
    """Translate the global semester number to the report's legacy flag.

    Site defaults use the registrar-facing values ``1`` (first semester) and
    ``2`` (second semester).  The high-priority report predates those defaults
    and uses ``0`` for odd study-plan terms and ``1`` for even study-plan
    terms, so passing ``currentTerm`` through unchanged reverses semester one.
    """

    if current_term not in (1, 2):
        raise ValueError("currentTerm must be 1 or 2 for advisor portfolio parity")
    return current_term - 1


def _get_high_priority_by_program(program: str) -> dict[int, list[dict[str, object]]]:
    now = time.time()

    # Use the global current semester.  Include it in the cache key so changing
    # System Defaults switches the portfolio immediately rather than serving
    # the previous semester's bucket until the five-minute TTL expires.
    defaults = load_defaults()
    current_year = _to_int(defaults.get("currentYear"), 1447)
    current_term = _to_int(defaults.get("currentTerm"), 1)
    cache_key = (program, current_year, current_term)

    cached = _hp_missing_cache.get(cache_key)
    if cached and (now - cached[0]) < _HP_CACHE_TTL_SECONDS:
        return cached[1]

    # The portfolio's odd/even pattern is defined only for the two main
    # semesters.  Do not invent a parity for any other configured term.
    if current_term not in (1, 2):
        _hp_missing_cache[cache_key] = (now, {})
        return {}

    term_parity = _report_parity_for_current_term(current_term)

    report = run_missing_high_priority_report(
        year=current_year,
        semester=current_term,
        section=None,
        program=program,
        join_year_prefixes=None,
        term_parity=term_parity,
        discount="1_over_d",
        min_score=1.0,
        top_k_per_student=5,
        studying_counts_as_passed=False,
    )

    # Only include "this_parity" courses — courses matching the current
    # semester.  The "other" bucket (opposite-semester courses) is excluded
    # so the advisor sees only what's actionable right now.
    parsed: dict[int, list[dict[str, object]]] = {}
    for r in report.get("items", []):
        if not isinstance(r, dict):
            continue
        sid = _to_int(r.get("student_id", 0))
        if not sid:
            continue
        merged: list[dict[str, object]] = []
        for c in r.get("missing_this_parity", []) or []:
            merged.append(
                {
                    "course_code": str(c.get("course_code", "")),
                    "score": _to_float(c.get("score", 0.0)),
                    "bucket": "this_parity",
                    "term_pattern": "odd" if current_term == 1 else "even",
                }
            )
        if merged:
            parsed[sid] = merged

    _hp_missing_cache[cache_key] = (now, parsed)
    # Cap cache size to prevent unbounded memory growth
    if len(_hp_missing_cache) > 20:
        oldest_key = min(_hp_missing_cache, key=lambda k: _hp_missing_cache[k][0])
        del _hp_missing_cache[oldest_key]
    return parsed


def ensure_advisors_schema() -> None:
    # Schema is managed by Django migrations.
    # Keep this function as a compatibility no-op for existing call sites.
    return


def ensure_students_advisor_column() -> dict:
    # Column always exists in Django ORM model.
    return {"ok": True, "added": False, "column": "students.advisor_id"}


def _students_has_advisor_column() -> bool:
    # Column always exists in Django ORM model.
    return True


def upsert_academic_advisor(advisor_id: str, full_name: str, email: str, department: str) -> dict:
    department_text, departments = _normalize_departments(department)
    AcademicAdvisor.objects.update_or_create(
        advisor_id=advisor_id,
        defaults={
            "full_name": full_name,
            "email": email,
            "department": department_text,
        },
    )
    return {
        "ok": True,
        "advisor": {
            "advisor_id": advisor_id,
            "full_name": full_name,
            "email": email,
            "department": department_text,
            "departments": departments,
        },
    }


# A risk score at or above this is "high risk": the portfolio card, its filter
# chip, its CSV focus and the summary count all read this one number.
HIGH_RISK_SCORE = 8.0


def stored_advisor_for_portal_name(portal_name: object, current: object = "") -> str:
    """What ``Student.advisor_id`` should hold for the advisor the portal shows.

    The scraper always takes the portal's current advisor (owner 2026-12-03), so
    a reassignment at the university reaches this database without a wipe:

    - a name exactly one numbered advisor row carries -> that row's id, so the
      advisor keeps (or starts) seeing the student. Only numbered rows count:
      seed_advisors and the student delta read any other value as a name;
    - an unknown name -> the name, until ``seed_advisors`` creates its advisor;
    - a blank or a placeholder such as ``null`` -> ``""`` (no advisor);
    - a name two or more advisor rows share -> never a guess between them: the
      stored value stays.
    """
    name = clean_advisor_name(portal_name)
    if not name:
        return ""
    current_value = str(current if current is not None else "").strip()
    ids = sorted(
        {
            str(advisor_id).strip()
            for advisor_id, full_name in AcademicAdvisor.objects.values_list(
                "advisor_id", "full_name"
            )
            if is_numeric_advisor_id(str(advisor_id).strip())
            and clean_advisor_name(full_name) == name
        }
    )
    if not ids:
        return name
    if len(ids) == 1:
        return ids[0]
    logger.warning(
        "%d advisor rows share one full name; the student's stored advisor is kept", len(ids)
    )
    return current_value


def list_academic_advisors() -> dict:
    rows = AcademicAdvisor.objects.order_by("full_name", "advisor_id").values_list(
        "advisor_id",
        "full_name",
        "email",
        "department",
    )
    items = []
    for r in rows:
        dep_text, deps = _normalize_departments(str(r[3]))
        items.append(
            {
                "advisor_id": str(r[0]),
                "full_name": advisor_display_name(r[1]),
                "email": str(r[2]),
                "department": dep_text,
                "departments": deps,
            }
        )
    return {"count": len(items), "items": items}


def advisor_caseloads(
    allowed_departments: ProgrammeFilter = None,
) -> dict[str, dict[str, Any]]:
    """Each adviser's caseload in four numbers, keyed by adviser id, in one query.

    ``allowed_departments`` means what it means in ``list_students_by_advisor``:
    ``None`` is a caller who is not department scoped, a list counts only the
    students of those programmes. A count must never include a student whose row
    the same caller would not be given.
    """
    students = Student.objects.exclude(advisor_id="")
    if isinstance(allowed_departments, Q):
        students = students.filter(allowed_departments)
    elif allowed_departments is not None:
        allow = {x.strip().upper() for x in allowed_departments if x and str(x).strip()}
        students = students.annotate(program_key=Upper("program")).filter(program_key__in=allow)
    rows = (
        students.values("advisor_id")
        .annotate(
            student_count=Count("pk"),
            avg_gpa=Avg("gpa"),
            low_gpa_count=Count("pk", filter=Q(gpa__lt=2.0)),
            # The registrar's own words: "ACTIVE WITH ACADEMIC WARNING 1",
            # "ACTIVE-LAST WARNING EXCEPTION".
            academic_warning_count=Count("pk", filter=Q(status__icontains="WARNING")),
        )
        .order_by()
    )
    return {
        str(row["advisor_id"]): {
            "student_count": row["student_count"],
            "avg_gpa": round(row["avg_gpa"], 2) if row["avg_gpa"] is not None else None,
            "low_gpa_count": row["low_gpa_count"],
            "academic_warning_count": row["academic_warning_count"],
        }
        for row in rows
    }


#: An adviser with no students yet.
EMPTY_CASELOAD: dict[str, Any] = {
    "student_count": 0,
    "avg_gpa": None,
    "low_gpa_count": 0,
    "academic_warning_count": 0,
}


def assign_students_to_advisors(mappings: list[dict[str, Any]]) -> dict[str, Any]:
    from django.db import transaction

    updated = 0
    errors: list[dict] = []

    with transaction.atomic():
        for i, row in enumerate(mappings):
            try:
                student_id = _to_int(row.get("student_id"), 0)
                advisor_id = str(row.get("advisor_id", "")).strip()
            except Exception:
                errors.append({"index": i, "error": "invalid student_id/advisor_id"})
                continue

            if student_id <= 0:
                errors.append({"index": i, "error": "invalid student_id"})
                continue

            if not advisor_id:
                errors.append(
                    {
                        "index": i,
                        "student_id": row.get("student_id"),
                        "error": "advisor_id is required",
                    }
                )
                continue

            if not AcademicAdvisor.objects.filter(advisor_id=advisor_id).exists():
                errors.append(
                    {
                        "index": i,
                        "student_id": student_id,
                        "advisor_id": advisor_id,
                        "error": "advisor not found",
                    }
                )
                continue

            count = Student.objects.filter(student_id=student_id).update(advisor_id=advisor_id)
            if count == 0:
                errors.append(
                    {
                        "index": i,
                        "student_id": student_id,
                        "advisor_id": advisor_id,
                        "error": "student not found",
                    }
                )
                continue

            updated += count

    return {
        "ok": True,
        "received": len(mappings),
        "updated": updated,
        "errors_count": len(errors),
        "errors": errors[:30],
    }


def parse_student_advisor_csv(csv_text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(csv_text))
    required = {"student_id", "advisor_id"}
    if not required.issubset(set(reader.fieldnames or [])):
        raise ValueError("CSV must include headers: student_id, advisor_id")

    rows: list[dict[str, str]] = []
    for r in reader:
        sid = str(r.get("student_id", "")).strip()
        aid = str(r.get("advisor_id", "")).strip()
        if not sid:
            continue
        rows.append({"student_id": sid, "advisor_id": aid})
    return rows


def _apply_advisor_filters(
    items: list[dict[str, Any]],
    search: str | None = None,
    focus: str | None = None,
    program_filter: str | None = None,
) -> list[dict]:
    rows = list(items)

    s = (search or "").strip().lower()
    if s:
        rows = [
            r
            for r in rows
            if s in str(r.get("student_id", "")).lower() or s in str(r.get("name", "")).lower()
        ]

    p = (program_filter or "").strip().upper()
    if p:
        rows = [r for r in rows if str(r.get("program", "")).upper() == p]

    f = (focus or "all").strip().lower()
    # "risk" is the LOW-GPA focus (GPA below 2.0) — a published contract: the
    # virtual advisor's portfolio_triage documents it. "highrisk" is the risk
    # score, the same rule as the summary's very_high_risk_count.
    if f == "risk":
        rows = [r for r in rows if r.get("gpa") is not None and _to_float(r.get("gpa")) < 2.0]
    elif f == "highrisk":
        rows = [r for r in rows if _to_float(r.get("risk_score", 0.0)) >= HIGH_RISK_SCORE]
    elif f == "missing":
        rows = [r for r in rows if bool(r.get("has_high_priority_missing"))]
    elif f == "zerohours":
        rows = [r for r in rows if int(r.get("current_term_registered_hours", 0)) == 0]
    elif f == "attention":
        rows = [r for r in rows if bool(r.get("needs_attention"))]

    return rows


def _summarize_advisor_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the portfolio metrics for exactly the supplied student rows."""
    gpas = [_to_float(item.get("gpa"), -1.0) for item in items if item.get("gpa") is not None]
    by_program: dict[str, int] = {}
    for item in items:
        program = str(item.get("program") or "")
        by_program[program] = by_program.get(program, 0) + 1

    return {
        "student_count": len(items),
        "avg_gpa": round(sum(gpas) / len(gpas), 3) if gpas else None,
        "low_gpa_count": sum(1 for gpa in gpas if gpa < 2.0),
        "gpa_distribution": [
            sum(1 for gpa in gpas if gpa < 2.0),
            sum(1 for gpa in gpas if 2.0 <= gpa < 3.0),
            sum(1 for gpa in gpas if 3.0 <= gpa < 3.5),
            sum(1 for gpa in gpas if gpa >= 3.5),
        ],
        "program_breakdown": by_program,
        "high_priority_missing_count": sum(
            1 for item in items if bool(item.get("has_high_priority_missing"))
        ),
        "needs_attention_count": sum(1 for item in items if bool(item.get("needs_attention"))),
        "very_high_risk_count": sum(
            1 for item in items if _to_float(item.get("risk_score", 0.0)) >= HIGH_RISK_SCORE
        ),
        "zero_current_term_hours_count": sum(
            1 for item in items if _to_int(item.get("current_term_registered_hours", 0)) == 0
        ),
        "two_plus_high_priority_missing_count": sum(
            1
            for item in items
            if len(
                item.get("high_priority_missing_courses", [])
                if isinstance(item.get("high_priority_missing_courses"), list)
                else []
            )
            >= 2
        ),
        "current_term_registered_hours_total": sum(
            _to_int(item.get("current_term_registered_hours", 0)) for item in items
        ),
    }


_NO_ADVISOR_LINK = (
    "Your account is not linked to an advisor id, so it has no portfolio. "
    "Ask an administrator to set one."
)
_NOT_YOUR_ROSTER = "You can only access your assigned advisor portfolio."


#: Who this caller may read, or a refusal. FAIL CLOSED.
#:
#: The two views that read an adviser's roster each computed this inline, and both
#: wrote the same falsy guard:
#:
#:     if forced_advisor_id and advisor_id != forced_advisor_id: -> 403
#:
#: `rbac.get_user_role` returns ROLE_ADVISOR as the DEFAULT for any authenticated
#: non-superuser outside the STUDENT and GENERAL_ACADEMIC_ADVISOR groups, and a user
#: with no `UserScope` row gets `advisor_id = ""`. Blank is falsy, so the comparison
#: was skipped entirely and the request was served. Measured: an account created with
#: `User.objects.create_user(...)` and nothing else read another adviser's full
#: roster — student ids, names, GPA — by naming them in the query string.
#:
#: An adviser with no portfolio has no portfolio to read. Absence of scope is a
#: refusal, not a wildcard.
def resolve_roster_scope(user: object, advisor_id: str) -> tuple[str, ProgrammeFilter, str]:
    """Return `(forced_advisor_id, allowed_departments, error)`.

    A non-empty `error` means deny with 403 and read nothing else. `allowed_departments`
    is `None` for callers who are not department scoped, and a LIST — possibly empty —
    for those who are; `list_students_by_advisor` distinguishes the two. While the roles
    decide it is a condition on ``Student``: the whole of the person's own list, and of
    another's only the students of their programmes and sides.
    """
    if enabled():
        access = access_of(user)
        if not access.has_area(STUDENTS_VIEW) and advisor_id != access.advisor_id:
            own = access.advisor_id
            return own, None, _NOT_YOUR_ROSTER if own else _NO_ADVISOR_LINK
        return "", access.students(STUDENTS_VIEW), ""
    scope = get_user_scope(user)
    role = str(scope.get("role", ""))

    if role == ROLE_SUPER_ADMIN:
        return "", None, ""

    if role == ROLE_GENERAL_ADVISOR:
        departments = [str(x).upper() for x in scope.get("departments", []) if str(x).strip()]
        if not departments:
            # Scoped to nothing is not scoped to everything.
            return "", [], "Your account has no departments assigned. Ask an administrator."
        return "", departments, ""

    own = str(scope.get("advisor_id", "")).strip()
    if not own:
        return "", None, _NO_ADVISOR_LINK
    if advisor_id != own:
        return own, None, _NOT_YOUR_ROSTER
    return own, None, ""


def list_students_by_advisor(
    advisor_id: str,
    search: str | None = None,
    focus: str | None = None,
    program_filter: str | None = None,
    forced_advisor_id: str | None = None,
    allowed_departments: ProgrammeFilter = None,
    page: int = 1,
    page_size: int = 0,
) -> dict[str, Any]:
    advisor_obj = (
        AcademicAdvisor.objects.filter(advisor_id=advisor_id)
        .values_list(
            "advisor_id",
            "full_name",
            "email",
            "department",
        )
        .first()
    )
    advisor = None
    if advisor_obj:
        dep_text, deps = _normalize_departments(str(advisor_obj[3]))
        advisor = {
            "advisor_id": str(advisor_obj[0]),
            "full_name": advisor_display_name(advisor_obj[1]),
            "email": str(advisor_obj[2]),
            "department": dep_text,
            "departments": deps,
        }

    if forced_advisor_id and advisor_id != forced_advisor_id:
        return {
            "advisor": advisor,
            "advisor_id": advisor_id,
            "mapping_ready": True,
            "count": 0,
            "shown_count": 0,
            "filters": {
                "search": search or "",
                "focus": focus or "all",
                "program_filter": program_filter or "",
            },
            "items": [],
            "summary": {},
            "error": _NOT_YOUR_ROSTER,
        }

    # Annotate students with current_term_registered_hours via subquery
    students_qs = (
        Student.objects.filter(
            allowed_departments if isinstance(allowed_departments, Q) else Q(),
            advisor_id=advisor_id,
        )
        .annotate(
            current_term_registered_hours=Coalesce(
                Sum(
                    "student_courses__course__credit_hours",
                    filter=Q(student_courses__status="studying"),
                ),
                0,
            ),
        )
        .order_by("student_id")
    )

    items: list[dict[str, Any]] = []
    for s in students_qs:
        items.append(
            {
                "student_id": s.student_id,
                "registration_no": s.registration_no or "",
                "name": s.name or "",
                "program": s.program or "",
                "section": s.section or "",
                "status": s.status or "",
                "gpa": float(s.gpa) if s.gpa is not None else None,
                "total_registered_credits": s.total_registered_credits or 0,
                "total_earned_credits": s.total_earned_credits or 0,
                "current_term_registered_hours": s.current_term_registered_hours or 0,
            }
        )

    # `is not None`, NOT truthiness. `None` means "this caller is not department
    # scoped" (an adviser, a super admin). `[]` means "scoped to no departments" —
    # a general adviser whose scope row lists none. Under `if allowed_departments:`
    # those two collapsed, and the second was served as the first: an empty
    # allow-list disabled the filter instead of matching nothing.
    if allowed_departments is not None and not isinstance(allowed_departments, Q):
        allow = {x.strip().upper() for x in allowed_departments if x and str(x).strip()}
        items = [x for x in items if str(x.get("program", "")).upper() in allow]

    by_program: dict[str, int] = {}
    for item in items:
        p = str(item.get("program") or "")
        by_program[p] = by_program.get(p, 0) + 1

    high_priority_by_student: dict[int, list[dict[str, object]]] = {}
    for prog in by_program.keys():
        if not prog:
            continue
        hp_for_program = _get_high_priority_by_program(prog)
        for sid, courses in hp_for_program.items():
            high_priority_by_student[sid] = courses

    for item in items:
        sid = _to_int(item.get("student_id", 0))
        missing_courses = high_priority_by_student.get(sid, [])
        has_missing = len(missing_courses) > 0
        item["has_high_priority_missing"] = has_missing
        item["high_priority_missing_courses"] = missing_courses

        gpa_val = item.get("gpa")
        gpa_num = _to_float(gpa_val, 0.0) if gpa_val is not None else None
        low_gpa = gpa_num is not None and gpa_num < 2.0
        zero_hours = _to_int(item.get("current_term_registered_hours", 0)) == 0

        attention_reasons: list[str] = []
        if low_gpa:
            attention_reasons.append("low_gpa")
        if has_missing:
            attention_reasons.append("high_priority_missing")
        if zero_hours:
            attention_reasons.append("zero_current_term_hours")

        missing_score = sum(_to_float(c.get("score", 0.0)) for c in missing_courses)
        gpa_penalty = max(0.0, 2.0 - gpa_num) * 5.0 if gpa_num is not None else 0.0
        zero_penalty = 3.0 if zero_hours else 0.0
        risk_score = round(gpa_penalty + missing_score + zero_penalty, 2)

        item["needs_attention"] = bool(attention_reasons)
        item["attention_reasons"] = attention_reasons
        item["risk_score"] = risk_score
        item["missing_courses_compact"] = "; ".join(
            f"{str(c.get('course_code', ''))}({_to_float(c.get('score', 0.0)):.2f})"
            for c in missing_courses
        )

    items.sort(
        key=lambda s: (
            0 if bool(s.get("needs_attention")) else 1,
            -_to_float(s.get("risk_score", 0.0)),
            _to_float(s.get("gpa", 99.0), 99.0) if s.get("gpa") is not None else 99.0,
            0 if bool(s.get("has_high_priority_missing")) else 1,
            _to_int(s.get("current_term_registered_hours", 0)),
            _to_int(s.get("student_id", 0)),
        )
    )

    filtered_items = _apply_advisor_filters(
        items,
        search=search,
        focus=focus,
        program_filter=program_filter,
    )

    # Pagination: page_size=0 means return all (used by CSV export).
    total_filtered = len(filtered_items)
    if page_size > 0:
        total_pages = max(1, -(-total_filtered // page_size))  # ceil division
        clamped_page = max(1, min(page, total_pages))
        start = (clamped_page - 1) * page_size
        page_items = filtered_items[start : start + page_size]
    else:
        total_pages = 1
        clamped_page = 1
        page_items = filtered_items

    summary = _summarize_advisor_items(items)
    items_by_program: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        program = str(item.get("program") or "").strip().upper()
        if program:
            items_by_program.setdefault(program, []).append(item)
    summary["program_summaries"] = {
        program: _summarize_advisor_items(program_items)
        for program, program_items in items_by_program.items()
    }

    return {
        "advisor": advisor,
        "advisor_id": advisor_id,
        "mapping_ready": True,
        "count": len(items),
        "shown_count": total_filtered,
        "page": clamped_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "filters": {
            "search": search or "",
            "focus": (focus or "all"),
            "program_filter": program_filter or "",
        },
        "items": page_items,
        "summary": summary,
    }
