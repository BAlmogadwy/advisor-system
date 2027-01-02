"""One course, explained to the student who asked about it.

ONE surface, not two. The recon proposed a "prerequisites" screen and an "elective
options" screen; `_exec_course_prerequisites` already showed they are one thing
branching on whether the code names a real course or a placeholder slot, and
splitting them would have meant two endpoints resolving the same code two ways.

**The words are written here, in English and in Arabic, before anything is assembled.**
Every vocabulary on this surface is closed — the status of a course, the status of a
prerequisite, why a course is blocked, whether a slot has published options — and every
one of them is translated from its CODE, into both languages side by side: a page picks
the one of its reader. Nothing derives a sentence from a solver string, a
requirement type, or an English label. The adviser shipped with every server error
rendering in English on an Arabic page, and a one-line rule in a design document
did not prevent that; writing the strings did.

**Nothing here says a student may register.** It says what a course *is*, what it
formally requires, and where they stand against it. `eligible_now` is a claim the
university acts on and it needs the canonical engine (issue #56); absence of a
blocking reason is not the same statement, and this module never converts one into
the other.
"""

from __future__ import annotations

from typing import Any

from core.services.student_helpers import (
    get_prerequisites,
    get_student_passed_and_studying,
    is_elective_slot,
    normalize_code,
)

#: What this course IS. Three values, not two: a code can name a real course, an
#: elective placeholder, or nothing in this student's programme at all — and that
#: third state is one `_exec_course_prerequisites` and `why_course_locked`
#: currently disagree about.
KIND_COURSE = "COURSE"
KIND_ELECTIVE_SLOT = "ELECTIVE_SLOT"
KIND_NOT_IN_PLAN = "NOT_IN_PLAN"

#: The same sentence in English and in Arabic.
Words = tuple[str, str]

#: Where the student stands. `UNKNOWN` is a real answer and is not permission.
STATUS: dict[str, Words] = {
    "passed": ("In your record: passed.", "حالة المقرر في سجلك: مجتاز."),
    "studying": (
        "In your record: in progress. You still have to pass it.",
        "حالة المقرر في سجلك: قيد الدراسة، ويلزم اجتيازه.",
    ),
    "open_now": (
        "Its prerequisites are met, by the data on file.",
        "المتطلبات السابقة لهذا المقرر مستوفاة وفق البيانات المتاحة.",
    ),
    "blocked": ("Its prerequisites are not met yet.", "لم تُستوفَ متطلباته السابقة بعد."),
    "unknown": (
        "The data on file do not say where you stand with this course.",
        "لا يمكن تحديد حالة هذا المقرر في سجلك من البيانات المتاحة.",
    ),
}

#: A prerequisite's own state, short enough for a list of five to be read at a glance.
PREREQ_STATUS: dict[str, Words] = {
    "passed": ("Passed", "مجتاز"),
    "studying": ("In progress", "قيد الدراسة حاليًا"),
    # NOT «تستطيع تسجيله الآن». That is a personalised registration-permission
    # claim — the very thing this surface refuses to make — wearing the clothes of a
    # status badge. It says what is true of the PREREQUISITE, not what the student
    # may do about it. And it says first that it is not passed: "its prerequisites are
    # met" alone was read as a prerequisite that is met.
    "open": (
        "Not passed yet; its own prerequisites are met",
        "لم يُجتز بعد، ومتطلباته السابقة مستوفاة",
    ),
    "blocked": (
        "Not passed yet; its own prerequisites are not met",
        "لم يُجتز بعد، ومتطلباته السابقة غير مستوفاة",
    ),
    "unknown": ("Unknown", "غير معروف"),
}
#: What the report calls a course whose prerequisites are not met.
_REPORT_WORD = {"locked": "blocked"}

#: Why a course is blocked. FOUR members with DIFFERENT payloads — see
#: `student_unlock.py`. A flat `{code, text}` reason cannot carry three of them:
#: `MISSING_HOURS` has no course and is entirely numbers, `ASK_ADVISOR` has no
#: payload, and `UNKNOWN_PREREQ` names a code that is by definition not in the
#: plan, so it has no name and no chain to point at.
REASON_DEFAULT: Words = (
    "The reason why its prerequisites are not met could not be found out. Please ask your"
    " academic advisor.",
    "تعذّر تحديد سبب عدم استيفاء المتطلبات؛ راجع مرشدك الأكاديمي.",
)
REASON: dict[str, Words] = {
    "MISSING_COURSE": ("It requires passing {course}.", "يتطلب اجتياز {course}."),
    "MISSING_HOURS": (
        "It requires {required} completed credit hours. Counted for you: {effective}. Still"
        " missing: {remaining}.",
        "يتطلب إكمال {required} ساعة معتمدة. الساعات المحتسبة لك: {effective}، "
        "والمتبقي لاستيفاء الشرط: {remaining}.",
    ),
    "UNKNOWN_PREREQ": (
        "It requires {course}, but that course is not in the data of your plan. Please check"
        " with your academic advisor.",
        "تتضمن متطلبات المقرر {course}، لكن هذا المقرر غير موجود في بيانات خطتك. "
        "راجع مرشدك الأكاديمي للتحقق.",
    ),
    "ASK_ADVISOR": REASON_DEFAULT,
}

NOT_IN_PLAN: Words = (
    "This course is not in the data of your study plan, so its status for you is not known.",
    "هذا المقرر غير مدرج في بيانات خطتك الدراسية، لذلك لا يمكن تحديد حالته لك.",
)
NO_PROGRAMME: Words = (
    "Your file names no programme, so there is no study plan to read. Please ask the academic"
    " department to update your data.",
    "لا يظهر برنامج دراسي في ملفك، لذلك لا يمكن الرجوع إلى خطة دراسية محددة. "
    "راجع القسم الأكاديمي لتحديث بياناتك.",
)
NO_CODE: Words = ("No course code was given.", "لم يُحدّد رمز المقرر المطلوب.")


def _both(name: str, words: Words) -> dict[str, str]:
    """A sentence of the answer: ``name_en`` and ``name_ar``."""
    return {f"{name}_en": words[0], f"{name}_ar": words[1]}


class CourseDetailUnavailable(Exception):
    """The question cannot be answered, and guessing would be worse than refusing.

    The planner's `PlannerUnavailable` sets the precedent: a student with no
    programme on file gets a sentence they can act on, not a report built from
    whichever programme happened to sort first.
    """

    def __init__(self, words: Words) -> None:
        super().__init__(words[0])
        self.words = words


#: The two states that mean the student has settled a requirement themselves,
#: mapped to this surface's vocabulary. Anything else — `not_taken`, a status the
#: registrar invents next year, no row at all — is not a settlement and must fall
#: through to the ordinary answer rather than be guessed at.
SETTLED_STATUSES: dict[str, str] = {"passed": "passed", "studying": "studying"}


def _own_status(student_id: int, code: str) -> str:
    """This student's own recorded result for this code, or `""`.

    One query, and only asked where the answer changes what is said. `passed`
    outranks `studying` because a student who retook and passed has passed.

    NORMALISED before comparison. `StudentCourse.status` is a bare `TextField` —
    no `choices`, default `''` — so lowercase is a convention of the writers, not
    a constraint of the schema. Every one of the 16,434 live rows happens to be
    canonical today, which is exactly the kind of fact that stops being true after
    one import written by someone who did not know it was load-bearing.
    `"PASSED"` matching nothing would silently return this student to the
    not-published branch: the failure is invisible and it favours the wrong answer.
    """
    from core.models import StudentCourse

    found = {
        str(status or "").strip().casefold()
        for status in StudentCourse.objects.filter(
            student_id=int(student_id), course__course_code__iexact=code
        ).values_list("status", flat=True)
    }
    for raw, value in SETTLED_STATUSES.items():
        if raw in found:
            return value
    return ""


def _approved_elective(
    student_id: int, program: str, side: str, code: str, academic_year: str, term: str
) -> dict[str, Any] | None:
    """The course as an elective of this student's plan: where they stand in it, and the rows of
    the plan it can be taken for this term. None when the department has not named it for one,
    or only for the other side."""
    from core.models import Student
    from core.services.mapped_electives import electives_for_student, mapped_electives

    options = {
        slot: option
        for slot, named in mapped_electives(program, academic_year, term, side=side).items()
        for option in named
        if option["course_code"] == code
    }
    if not options:
        return None
    passed, studying = get_student_passed_and_studying(student_id)
    earned, registered = Student.objects.filter(student_id=student_id).values_list(
        "total_earned_credits", "current_registered_credits"
    ).first() or (0, 0)
    option = next(iter(options.values()))
    own = electives_for_student(
        [option], passed=passed, studying=studying, credits=(earned or 0, registered or 0)
    )[0]
    return {**own, "slots": sorted(options)}


def _standing(student_id: int, elective: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """The status of an elective in this surface's words, and what is still missing before it."""
    from core.services.eligibility import hour_gate, split_hour_prereqs

    if elective["status"] in SETTLED_STATUSES:
        return SETTLED_STATUSES[elective["status"]], []
    courses, hours = split_hour_prereqs(elective["missing_prereqs"])
    reasons: list[dict[str, Any]] = [{"kind": "MISSING_COURSE", "code": code} for code in courses]
    if hours:
        reasons.append({"kind": "MISSING_HOURS", **hour_gate(student_id, hours)})
    return ("blocked" if reasons else "open_now"), reasons


def _reason(reason: dict[str, Any], names: dict[str, str]) -> Words:
    code = normalize_code(reason.get("code") or "")
    given = {
        "course": f"{code} {names.get(code, '')}".strip(),
        "required": reason.get("required", ""),
        "effective": reason.get("effective", ""),
        "remaining": reason.get("remaining", ""),
    }
    english, arabic = REASON.get(str(reason.get("kind") or ""), REASON_DEFAULT)
    return english.format(**given), arabic.format(**given)


def build_course_detail(
    student_id: int,
    course_code: str,
    *,
    academic_year: str = "",
    term: str = "",
    report: dict[str, Any] | None = None,
    prefer_arabic_names: bool = False,
    named_electives: bool = False,
) -> dict[str, Any]:
    """Everything this surface shows, for one code, for one student.

    With ``named_electives`` a course that the department has named for an elective of the plan
    this term is a course like any other, with ``counts_for``, the rows it can be taken for. The
    pages ask for that. The adviser speaks of the row of the plan instead.

    `report` is an already-built `build_unlock_report`, and it is a parameter for a
    measured reason: the report costs 118–158 queries, and the obvious journey —
    locked list, then "why?", then this — would pay it twice. A caller that already
    has one passes it along instead of re-deriving it.

    It is also built LAST, and only for a real course: `NOT_IN_PLAN` and every
    elective slot answer without it.
    """
    from core.models import ProgrammeRequirement, Student
    from core.services.elective_readiness import READY, slot_status, student_message
    from core.services.student_sections import cohort_of_student_section
    from core.services.student_unlock import build_unlock_report

    code = normalize_code(course_code)
    if not code:
        raise CourseDetailUnavailable(NO_CODE)

    student = Student.objects.filter(student_id=int(student_id)).values_list("program", "section")
    of_program, of_section = student.first() or ("", "")
    program = str(of_program or "").strip()
    if not program:
        raise CourseDetailUnavailable(NO_PROGRAMME)
    side = cohort_of_student_section(of_section)

    # The term is resolved ONCE, here, and echoed in every response. Three code
    # paths in this project pick a term three different ways and agree today only
    # because the live data is one combination; a surface that does not say which
    # term it answered for cannot be checked.
    if not academic_year or not term:
        from core.services.planner_drafts import planning_term

        default_year, default_term = planning_term()
        academic_year = academic_year or default_year
        term = term or default_term

    # CLASSIFY FIRST, then pay for the report — and only in the branch that reads
    # it. `build_unlock_report` costs 118-158 queries, and it used to run before
    # this row was even fetched, so `NOT_IN_PLAN` and every elective slot paid for
    # a report neither of them opens. The unmapped elective slot is not a rare
    # path: 31 of 38 declared slots are unmapped — 10 of the 12 in a programme that
    # has students — so the most common elective answer on the whole surface was
    # also the most expensive way of saying "nothing published yet": measured at 129
    # queries to return one sentence.
    row = (
        ProgrammeRequirement.objects.filter(program__iexact=program, course_code__iexact=code)
        .values("type", "course_name", "credit_hours")
        .first()
    )

    base: dict[str, Any] = {
        "course_code": code,
        "program": program,
        "academic_year": academic_year,
        "term": term,
    }

    if row is None:
        # The third `kind`. `_exec_course_prerequisites` answers "not found",
        # `why_course_locked` returns an error and `eligibility` passes over it in
        # silence; a student clicking a code from a friend's programme lands here.
        #
        # Deliberately NO global catalogue lookup for a name. A code valid in
        # another programme must stay NOT_IN_PLAN and stop there — resolving it
        # against the whole catalogue would turn a plan-scoped surface into a
        # course search, one step from answering about a programme this student is
        # not in.
        elective = (
            _approved_elective(int(student_id), program, side, code, academic_year, term)
            if named_electives
            else None
        )
        if elective is None:
            return {**base, "kind": KIND_NOT_IN_PLAN, **_both("message", NOT_IN_PLAN)}
        if report is None:
            report = build_unlock_report(int(student_id), int(academic_year), int(term)) or {}
        return {
            **_course_detail(
                code,
                program,
                elective,
                report,
                base,
                prefer_arabic_names=prefer_arabic_names,
                elective=_standing(int(student_id), elective),
            ),
            "counts_for": elective["slots"],
        }

    if is_elective_slot(row["type"]):
        from core.services.student_sections import arabic_term_section_course_names

        slot_arabic_name = (
            arabic_term_section_course_names([code]).get(code, "") if prefer_arabic_names else ""
        )
        # BEFORE the gate: has this student already settled the slot? The registrar
        # records a result against the PLACEHOLDER code — 26 students have `DS1`
        # passed — so a slot is not automatically an open question.
        #
        # Narrowing the placeholder set was not enough to fix this. Free and
        # University Electives stopped being slots, which answered 364 enrolments;
        # the ordering defect that produced them survived for the set that stayed,
        # because the type was read before the student was. A code can be a
        # placeholder AND completed, and the answer to someone who completed it is
        # not "the options have not been published yet".
        settled = _own_status(int(student_id), code)
        if settled:
            return {
                **base,
                "kind": KIND_ELECTIVE_SLOT,
                "course_name": slot_arabic_name or str(row.get("course_name") or ""),
                "credit_hours": row.get("credit_hours") or 0,
                "your_status": settled,
                **_both("status", STATUS[settled]),
                # No `slot_status` call, and deliberately no options: "choose one of
                # these" is not something to say to a student who already did. It
                # also costs nothing to answer, which is the right shape — the
                # cheapest answer for the student with the least to decide.
                "mapping_ready": False,
                **_both("message", ("", "")),
                "options": [],
            }

        # The gate is a BACKEND answer, never a programme name in a template.
        # `slot_status` returns options ONLY when READY — a caller that received
        # them in any other state would be one `if` away from rendering the list
        # the gate exists to withhold.
        status, options, _problems = slot_status(program, code, academic_year, term, side=side)
        option_arabic_names = (
            arabic_term_section_course_names(
                [code] + [normalize_code(option.get("course_code") or "") for option in options]
            )
            if prefer_arabic_names
            else {}
        )
        return {
            **base,
            "kind": KIND_ELECTIVE_SLOT,
            "course_name": option_arabic_names.get(code) or str(row.get("course_name") or ""),
            "credit_hours": row.get("credit_hours") or 0,
            # A BOOLEAN, never the operational state name. `student_message`
            # deliberately says the same thing for every non-ready state so a
            # student cannot tell "nobody published this" from "somebody published
            # it wrongly" — and shipping `INVALID_MAPPING` in the payload alongside
            # it hands them exactly that, one view-source away. The detailed state
            # stays in `readiness()`, where an operator reads it.
            "mapping_ready": status == READY,
            **_both("message", student_message(status)),
            "options": [
                {
                    "course_code": normalize_code(o.get("course_code") or ""),
                    "course_name": option_arabic_names.get(
                        normalize_code(o.get("course_code") or "")
                    )
                    or str(o.get("course_name") or ""),
                    "credit_hours": o.get("credit_hours") or 0,
                    "prerequisites": [
                        {"course_code": normalize_code(c)}
                        for c in str(o.get("prerequisites_csv") or "").split(",")
                        if c.strip()
                    ],
                }
                for o in options
            ],
        }

    # Only here. A real course is the one branch that reads the report, and a
    # caller that already built one still passes it in rather than paying twice.
    if report is None:
        report = build_unlock_report(int(student_id), int(academic_year), int(term)) or {}
    return _course_detail(
        code,
        program,
        row,
        report,
        base,
        prefer_arabic_names=prefer_arabic_names,
    )


def _course_detail(
    code: str,
    program: str,
    row: dict[str, Any],
    report: dict[str, Any],
    base: dict[str, Any],
    *,
    prefer_arabic_names: bool = False,
    elective: tuple[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """A real course. ``elective`` is the student's standing in one that no plan lists, so the
    report does not know it; ``row`` then has its own prerequisites."""
    from core.services.eligibility import split_hour_prereqs
    from core.services.virtual_advisor import _course_names

    status = "unknown"
    reasons: list[dict[str, Any]] = []
    start_with: dict[str, Any] | None = None
    for bucket, value in (
        ("done", "passed"),
        ("in_progress", "studying"),
        ("open_courses", "open_now"),
        ("locked_courses", "blocked"),
    ):
        entry = next((c for c in report.get(bucket) or [] if c.get("code") == code), None)
        if entry is not None:
            status = value
            reasons = list(entry.get("reasons") or [])
            start_with = entry.get("nearest_open")
            break

    graph = report.get("graph") or {}
    status_of = graph.get("statusOf") or {}
    graph_prerequisites = [
        normalize_code(item.get("prerequisite_course_code"))
        for item in graph.get("items") or []
        if normalize_code(item.get("course_code")) == code
        and normalize_code(item.get("prerequisite_course_code"))
    ]
    graph_codes = {normalize_code(value) for value in graph.get("extraNodes") or []}
    if elective is not None:
        status, reasons = elective
        prereq_codes, hours_gate = split_hour_prereqs(row["prerequisites"])
    elif code in graph_codes:
        prereq_codes = graph_prerequisites
        hours_gate = int((report.get("hours_required") or {}).get(code, 0))
    else:
        prereq_codes, hours_gate = split_hour_prereqs(get_prerequisites(code, program))

    # "If I pass this, what opens?" — read from the report's own `dependents`
    # rather than recounted from `graph.items` here.
    #
    # The local count was every edge naming this course, rendered under the heading
    # «اجتيازه يفتح لك» / "Passing this opens". For AI331 that puts five courses
    # under a sentence that is true of three: AI482 is also waiting on COE332 and
    # AI491 on CS289, and neither opens the day AI331 is passed.
    # `waiting_only_on_this` is the flag that separates them, and the template now
    # renders the difference instead of hiding it behind one heading.
    forward = (report.get("dependents") or {}).get(code) or {}
    unlock_rows = forward.get("listed") or []
    unlocks = [r["code"] for r in unlock_rows]

    # AFTER `unlocks`, and including it. Looking the names up first meant every
    # downstream course rendered with an empty name — the list showed codes and
    # nothing else, and the test only asserted the codes, so it passed.
    names = _course_names(
        {code} | {normalize_code(c) for c in prereq_codes} | {normalize_code(u) for u in unlocks},
        program=program,
    )
    if prefer_arabic_names:
        from core.services.student_sections import arabic_term_section_course_names

        names.update(
            arabic_term_section_course_names(
                {code}
                | {normalize_code(c) for c in prereq_codes}
                | {normalize_code(u) for u in unlocks},
                program=program,
            )
        )

    def of_a_prerequisite(prereq: str) -> dict[str, str]:
        found = str(status_of.get(prereq) or "unknown")
        state = _REPORT_WORD.get(found, found)
        return {
            "course_code": prereq,
            "course_name": names.get(prereq, ""),
            "student_status": state,
            **_both("student_status", PREREQ_STATUS.get(state, PREREQ_STATUS["unknown"])),
        }

    return {
        **base,
        "kind": KIND_COURSE,
        "course_name": names.get(code) or str(row.get("course_name") or ""),
        "credit_hours": row.get("credit_hours") or 0,
        # The term of the plan it is in, 0 where the plan does not say or does not list it.
        "plan_term": (graph.get("termOf") or {}).get(code) or 0,
        "your_status": status,
        **_both("status", STATUS[status]),
        # Of a course that is not within reach: the open one its chain begins with.
        "start_with": start_with,
        "prerequisites": [of_a_prerequisite(normalize_code(c)) for c in prereq_codes],
        "credit_hours_required": hours_gate or 0,
        "reasons": [
            {"kind": str(r.get("kind") or ""), **_both("text", _reason(r, names))} for r in reasons
        ],
        "unlocks": [
            {
                "course_code": r["code"],
                "course_name": names.get(r["code"], "") or r["name"],
                "waiting_only_on_this": r["waiting_only_on_this"],
                "also_waiting_on": r["also_waiting_on"],
                "also_short_on_credit_hours": r["also_waiting_on_credit_hours"],
            }
            for r in unlock_rows
        ],
        # All the remaining courses it comes before, one by one or over another course.
        "comes_before": forward.get("on_chain_of_count") or 0,
    }


__all__ = [
    "KIND_COURSE",
    "KIND_ELECTIVE_SLOT",
    "KIND_NOT_IN_PLAN",
    "CourseDetailUnavailable",
    "build_course_detail",
]
