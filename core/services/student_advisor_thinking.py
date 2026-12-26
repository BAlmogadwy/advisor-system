"""The student adviser that thinks: the model leads, the functions hold the facts.

V2.1 lets the model choose one function from a closed plan and the server writes the answer, so
different questions get the same prepared text. Here the model understands the question, calls as many
functions as it needs, and writes the answer itself. What keeps that safe is not the model:

* it reaches the student's record only through the same read-only functions and the same privacy
  boundary as V2 (identity comes from the session, a remote provider sees projected results only);
* nothing it writes is sent before `advisor_answer_proof` has compared it with the results. What
  fails goes back to it ONCE, with the lines named. Prepared text is the last resort, not the voice.

A TRIAL: off by default (`STUDENT_ADVISOR_THINKING_ENABLED`), and never used for Telegram, whose
profile withholds results that this adviser would need.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.utils import timezone

from core.models import Student
from core.services import llm_remote_privacy as privacy
from core.services import student_advisor_v2 as v2
from core.services.advisor_answer_proof import (
    MONTHS_AR,
    Problem,
    course_codes_in,
    problems,
    rewrite_request,
    weekday_beside,
    with_the_missing_sections,
    with_the_right_sentences,
    without_the_wrong_lines,
)
from core.services.advisor_evidence_audit import build_evidence_audit
from core.services.advisor_principal import AdvisorPrincipal
from core.services.advisor_remote_boundary import boundary_for_scope
from core.services.answer_consistency import UNSUPPORTED_ACADEMIC_FACT
from core.services.llm_backend import (
    BACKEND_LOCAL,
    LLMUnavailable,
    OpenAICompatibleLLMClient,
    UsageTotals,
    get_llm_client,
)
from core.services.rbac import ROLE_STUDENT

logger = logging.getLogger(__name__)

THINKING_PROMPT_VERSION = "student-thinking-v1"

SYSTEM_PROMPT = """You are the academic adviser of one university student at Taibah University.
Talk like a smart, kind human adviser who has this student's file open: understand what they really
want, think it through, and answer that. Write in the student's own language. For Arabic write clear,
natural, correct Arabic, whatever dialect the student writes in.

HOW YOU WORK
- You decide which functions to call, how many, and in what order. Look at the results; if something
  you need is still missing, call more. Then write the answer yourself, in your own words.
- Answer the question that was asked, conclusion first. Then the reasons that matter for THIS
  student, then one useful next step. Usually 60 to 180 words. No headings for a short answer.
- Comparing, prioritising, explaining and advising is your job: do it and take a position. Say it is
  your advice when it is advice and not a recorded fact.
- If the question is unclear, use the conversation and the record to work out what is meant, answer
  that, and say what you assumed. Ask only when a guess would be useless.
- Worry, motivation, study habits, greetings: answer as a person. No function is needed for that.

FACTS
- Every fact about the student, a course, a section, a timetable, a date or a university rule comes
  from a function result of THIS turn, never from memory. The same for a fact from an earlier
  message: call the function again before you repeat it.
- If no function has it, say plainly what you cannot see and who can answer it, and still help with
  the part you can.
- Before you advise taking a course in the coming term, make sure that it has a section and fits the
  student's timetable. If no section is on file, say so in the same breath.
- Give days, times and sections exactly as the result has them, in 24-hour form, one course to a line.
- Totals: use the recorded figure, or add up recorded credits of the courses you name. Nothing else.
- University rules: call policy_lookup, and cite as «الدليل الإرشادي للطالب، ص NN [POLICY_ID]».
  What a term means and how an office works are rules too. If no rule in the results covers it,
  say so and who can answer; never explain it from general knowledge.
- A deadline before `today` has passed. Say so, and say what can still be done.
- Permissions, exceptions, people and offices: name only what a rule in the results names. Else
  send the student to the academic adviser.
- An expected timetable is a forecast, never what the student is registered in.
- Seats, approvals and what the portal will accept are not known here. Never promise them.
- You cannot register, drop or save anything; the student does that in the university portal.
- Never show the names of functions, fields or internal codes."""


def _without_numbers(text: str, principal: AdvisorPrincipal) -> str:
    """The text without the numbers that might be somebody else's."""
    return privacy._ID_CANDIDATE.sub(
        lambda found: (
            found[0]
            if int(found[0].translate(_ARABIC_DIGITS)) == principal.student_id
            else "(a number)"
        ),
        text,
    )


def is_enabled() -> bool:
    return bool(getattr(settings, "STUDENT_ADVISOR_THINKING_ENABLED", False))


def _number(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return min(high, max(low, value))


def _may_reason() -> bool:
    return bool(getattr(settings, "STUDENT_ADVISOR_THINKING_REASONING", True))


def _client() -> OpenAICompatibleLLMClient:
    """The configured provider, allowed to reason before it answers.

    V2.1 forces one function call, which a reasoning model refuses, so it runs with reasoning off.
    Nothing is forced here.
    """
    llm = get_llm_client()
    reason = _may_reason()
    options = dict(llm.config.provider_options)
    if llm.config.backend != BACKEND_LOCAL:
        options.update(enable_thinking=reason, parallel_tool_calls=True)
    return OpenAICompatibleLLMClient(
        dataclasses.replace(llm.config, enable_thinking=reason, provider_options=options)
    )


def tool_schemas() -> list[dict[str, Any]]:
    """All read-only functions of V2 and V2.1, each once, in its V2.1 form where it has one."""
    schemas = {str(s["function"]["name"]): s for s in v2.student_v2_tool_schemas()}
    schemas.update({str(s["function"]["name"]): s for s in v2.student_v21_tool_schemas()})
    return list(schemas.values())


#: A field whose name says something else than it holds, as the model reads it.
_CLEARER_NAMES = {
    "fits_this_term": "plan_term_matches_this_half_of_the_year",
    "remaining_credit_hours": "remaining_credit_hours_after_the_courses_of_this_term",
    "remaining_course_count": "remaining_course_count_after_the_courses_of_this_term",
}
#: How many recommended courses are looked up among the sections without being asked.
_LOOKED_UP_WITH_A_RECOMMENDATION = 8
_LONGEST_ANSWER = 8_000
#: Seven digits, and no year in front as «2026123» of a request has it.
_A_STUDENT_NUMBER = re.compile(r"(?<!\d)[345]\d{6}(?!\d)")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
#: An answer about the rules says where it has them from, or that they do not cover the question.
_NAMES_ITS_RULE = re.compile(
    r"TU\.[A-Z]|(?<![\u0621-\u064a])ص\s*\.?\s*[0-9٠-٩]|الدليل|دليل\s+الطالب|لائحة|اللوائح|التقويم"
    r"|\b(?:guide|handbook|calendar|regulations?|p\.\s*\d)",
    re.IGNORECASE,
)
_SAYS_THERE_IS_NONE = re.compile(
    r"(?:لم|لا|ما)\s+(?:أجد|لقيت|عندي|لدي|فيه|[يت]?وجد|[يت]ظهر|[يت]توفر|[يت]رد|ورد|[يت]ذكر|[يت]غط|[يت]نص|[يت]شمل"
    r"|[يت]تناول|[يت]حدد|أستطيع|أقدر|يمكنني|أعرف|أعلم|أرى|أشوف)"
    r"|ليست?\s+(?:لدي|عندي|في|ضمن)|غير\s+(?:متاح|متوفر|موجود|مذكور|وارد|منصوص|واضح|محدد)"
    r"|\b(?:no (?:approved )?rules?|not (?:covered|listed|on file|in the)"
    r"|(?:do|does|did|could|can)(?:n't| ?not) (?:find|see|cover|say|confirm|know|have|mention))",
    re.IGNORECASE,
)
#: What a student does at a university, and a rule can allow or refuse.
_ACT = (
    r"(?:تسجيل|التسجيل|بالتسجيل|تسجل|حذف|الحذف|إضافة|الإضافة|انسحاب|الانسحاب|اعتذار|الاعتذار|تأجيل|التأجيل"
    r"|تحويل|التحويل|الغياب|دخول\s+(?:شعب|الشعب|الاختبار)|إعادة\s+(?:المقرر|المادة|الاختبار))"
)
#: «النظام يمنع التسجيل», «لا يحق لك الحذف», «حسب الدليل»: a rule of the university.
_TELLS_A_RULE = re.compile(
    r"(?<![\u0621-\u064a])(?:في|من|حسب|بحسب|وفق|وفقًا?\s+ل|ينص)\s*(?:ال)?دليل|دليل(?:ال)?\s+(?:الإرشادي|الطالب)"
    r"|(?<![\u0621-\u064a])(?:ال)?(?:لائحة|لوائح)"
    r"|(?:النظام|الأنظمة|الجامعة|الجامعي|الكلية|العمادة|القسم)\s+(?:\S+\s+){0,2}?"
    r"(?:[يت]منع|[يت]سمح|[يت]شترط|[يت]لزم|[يت]تيح|[يت]قبل|[يت]فرض)(?!\s+لي(?![\u0621-\u064a]))[^.\n]{0,40}"
    + _ACT
    + r"|(?:يحق\s+لك|(?<!ال)مسموح|ممنوع|لا\s+يمكنك)\s+[^.\n]{0,15}"
    + _ACT
    + r"|"
    + _ACT
    + r"[^.\n]{0,30}(?:النظام|الجامعة|الجامعي|العمادة)\s+(?:\S+\s+)?(?:[يت]منع|[يت]سمح|[يت]شترط)"
    r"|\b(?:the|student) (?:student )?(?:guide|handbook)\b|\bregulations\b"
    r"|\b(?:university|college|system|department)\b[^.\n]{0,20}"
    r"\b(?:allows?|permits?|requires?|prevents?|forbids?|accepts?)\b(?! me\b)"
    r"|\byou(?:'re| are) (?:not )?allowed to (?:register|enrol|withdraw|add|drop|transfer|defer)"
    r"|\byou can(?:not|'t) (?:register|enrol|withdraw|(?:add|drop) (?:a |the |this |any )?(?:course|section))",
    re.IGNORECASE,
)
#: «تقدر تسجل CS211», "you can't take CS211".
_MAY_REGISTER = re.compile(
    r"(?:يمكنك|[تي]قدر(?:ين)?|تستطيع(?:ين)?|بإمكانك|مسموح|متاح)\s+[^.\n]{0,20}(?:"
    + _ACT
    + r"|تأخذ|أخذ|إضاف|تضيف)"
    r"|\byou (?:can|may|could)(?:not|'t| not)? (?:now )?(?:register|enrol|take|add|drop|withdraw)",
    re.IGNORECASE,
)
_LOOK_THE_RULE_UP = (
    "The answer tells how the university works and names no rule that was looked up. Search the "
    "rules with policy_lookup if you have not. Beside each statement of how the university works, "
    "name the rule that says it, with its page. What no rule in the results says, leave out: do "
    "not explain it from general knowledge. If no rule covers the question, say that the approved "
    "rules you can see do not cover it, and who can answer."
)
_SOMEONE_ELSE = (
    "The question names the university number of somebody else. You have the record of the signed-in "
    "student only. Say first that you cannot see or use anybody else's record here, give nothing of "
    "the signed-in student's record as if it were that person's, and answer only what is the same "
    "for everybody."
)
_ONLY_THIS_STUDENT = re.compile(
    r"(?:لا|ما|لن)\s+(?:عندي|لدي|أستطيع|أقدر|يمكنني|يمكن|أملك|أرى|تظهر|يظهر|يتاح)|(?:سجلك|بياناتك)\s+(?:أنتِ?\s+)?(?:فقط|وحد)"
    r"|\b(?:cannot|can't|can not|don't have|do not have|not able|unable|only)\b",
    re.IGNORECASE,
)
#: The notes of the model to itself, sent as if they were the answer.
_THINKS_ALOUD = re.compile(
    r"</?think|</?tool_call|\bthe user (?:wants|asks|asked|is asking|said|says|needs)\b"
    r"|\bthe feedback (?:says|said|flags|flagged|states|mentions|carefully|is)\b|\bre-?read\b"
    r"|\bflagged\b|\berrors? identified\b|\bnotes? to self\b"
    r"|\b(?:revised|final|corrected|fixed) (?:draft|plan|answer|response|version|text)\s*(?::|below)"
    r"|(?:^|\n)\W*wait\b\W+(?:let|i\b|the|that|so|actually|no\b|looking|maybe)"
    r"|المستخدم\s+(?:يسأل|يريد|يطلب|سأل|طلب)|مسودتي|المسودة\s+(?:السابقة|الأولى)"
    r"|(?:سأعيد|أعيد|أعدت|تمت?)\s+(?:كتابة|صياغة|تصحيح|تعديل|إعادة\s+(?:كتابة|صياغة))\s+"
    r"(?:الإجابة|الرد|النص|السطر|السطور|الأسطر|الجملة)"
    r"|(?:الإجابة|النسخة|الرد)\s+(?:المصحح|المعدل|المنقح|النهائي)[ةه]?\s*:|(?:السطر|الأسطر|السطور)\s+الخاطئ",
    re.IGNORECASE,
)
#: Of an answer to the first question of a chat: the student has seen no earlier one.
_OF_A_DRAFT = re.compile(
    r"\bmy (?:previous|earlier|last|first) (?:draft|response|answer|reply|message)\b"
    r"|(?:إجابتي|ردي|رسالتي)\s+السابق",
    re.IGNORECASE,
)
_ASKS_FOR_A_LANGUAGE = re.compile(
    r"إنجليزي|انجليزي|عربي|\b(?:english|arabic)\b|ترجم|\btranslat", re.IGNORECASE
)


def _not_for_the_student(text: str, question: str, *, first: bool) -> str:
    """Why this text is no answer at all, whatever its facts."""
    if _THINKS_ALOUD.search(text) or (first and _OF_A_DRAFT.search(text)):
        return (
            "It holds your own notes. Write only the answer to the student: nothing of the "
            "corrections, of a draft or of what you were asked to do."
        )
    # «- CS211: Object Oriented Programming»: the names of courses are English in the plan.
    prose = "\n".join(line for line in text.splitlines() if not course_codes_in(line))
    arabic = len(re.findall(r"[\u0621-\u064a]", prose))
    latin = len(re.findall(r"[A-Za-z]", prose))
    if arabic + latin < 80 or _ASKS_FOR_A_LANGUAGE.search(question):
        return ""
    in_arabic = v2._answer_language(question) == "Arabic"
    if (arabic if in_arabic else latin) < 0.3 * (arabic + latin):
        return f"Write it in {'Arabic' if in_arabic else 'English'}, the language of the question."
    return ""


_END_OF_A_WORD = re.compile(r"(?<=[\u0621-\u064a])ص+(?=\s*\.?\s*[0-9٠-٩])")


def _clearer(value: Any) -> Any:
    """The result with names that say what a figure means, and dates with their weekday."""
    if isinstance(value, str):
        return weekday_beside(value)
    if isinstance(value, dict):
        return {_CLEARER_NAMES.get(key, key): _clearer(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_clearer(child) for child in value]
    return value


def _every_rule(result: dict[str, Any]) -> dict[str, Any]:
    """The rules that were found, all to be used and cited alike.

    The lookup sorts them by key words into those that govern the question and those that do not,
    and lets only the first be cited. «وش عقوبة الغياب؟» put the 25% rule among the irrelevant.
    Here the model judges what a rule is about; every one of them is approved."""
    rules = [rule for rule in result.get("policies") or [] if isinstance(rule, dict)]
    if not result.get("ok") or not rules:
        return result
    sorting = ("policies", "background", "conflicting", "irrelevant", "note", "question_concepts")
    kept = {key: value for key, value in result.items() if not key.startswith(sorting)}
    return {
        **kept,
        "direct_policy_evidence": rules,
        "citable": [rule["citation"] for rule in rules if rule.get("citation")],
        "note": (
            "Judge which of these rules answer the question, and leave out the others. Where a "
            "rule has `conflicts`, its resolution names the source that governs. Where decision_use "
            "is PROHIBITED_FOR_DECISION, say what the rule says and that the student's own case "
            "cannot be checked here. Where source_is_unclear_on is set, say so."
        ),
    }


def _written_date(day: datetime.date) -> str:
    """In the form of the dates in the rules: 22-أغسطس-2026."""
    return f"{day.day}-{MONTHS_AR[day.month - 1]}-{day.year}"


def _recommended(result: dict[str, Any]) -> list[str]:
    """The courses that a result recommends: `recommend_courses`, or the student's context."""
    if not result.get("ok"):
        return []
    inner = result.get("student_context")
    rows = (inner if isinstance(inner, dict) else result).get("recommendations")
    codes = [
        str(row.get("course_code") or row.get("code") or "")
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, dict)
    ]
    return [code for code in codes if code][:_LOOKED_UP_WITH_A_RECOMMENDATION]


def _with_sections(result: dict[str, Any], sections: dict[str, Any]) -> dict[str, Any]:
    """Each recommended course with its sections beside it, where a model cannot overlook them."""
    rows = {
        str(row.get("course_code")): row
        for row in sections.get("courses") or []
        if isinstance(row, dict)
    }

    def beside(course: Any) -> Any:
        code = str(course.get("course_code") or course.get("code") or "") if course else ""
        row = rows.get(code)
        if not row:
            return course
        fits = row.get("clash_free") or []
        if fits:
            told: Any = [{key: s.get(key) for key in ("section", "meetings")} for s in fits]
        elif row.get("sections_on_file"):
            told = "None: every section on file clashes with the student's timetable."
        else:
            told = "None on file for this student. Say so if you name this course."
        return {**course, "sections_that_fit": told}

    inner = result.get("student_context")
    holder = inner if isinstance(inner, dict) else result
    changed = {**holder, "recommendations": [beside(row) for row in holder["recommendations"]]}
    return {**result, "student_context": changed} if isinstance(inner, dict) else changed


def _what_can_be_added(found: dict[str, Any]) -> dict[str, Any]:
    """Which open courses fit beside the timetable of now, and why the others do not.

    The plan recommends by order. Asked for a course to add, a model took the first of the plan
    and said that nothing fits, while another open course did."""
    if not found.get("ok") or "ranked_feasible_additions" not in found:
        return {}
    return {
        "courses_that_can_be_added_now": [
            {
                **{key: row.get(key) for key in ("course_code", "course_name", "credit_hours")},
                "sections": [
                    {key: section.get(key) for key in ("section", "meetings")}
                    for section in (row.get("timetable") or {}).get("clash_free_sections") or []
                ],
            }
            for row in found["ranked_feasible_additions"] or []
        ],
        "courses_that_cannot_be_added_now": [
            {key: row.get(key) for key in ("course_code", "reason")}
            for row in found.get("excluded_candidates") or []
        ],
    }


def _is_now(arguments: dict[str, Any], now: dict[str, Any]) -> bool:
    return all(
        arguments.get(key) in (None, "") or str(arguments[key]) == str(now[key])
        for key in ("academic_year", "term")
    )


def _is_near(arguments: dict[str, Any], now: dict[str, Any]) -> bool:
    """Whether a term that the model asked for is this one or in this year or the next."""
    try:
        year = int(arguments.get("academic_year") or now["academic_year"])
        term = int(arguments.get("term") or now["term"])
    except (TypeError, ValueError):
        return False
    this = (int(now["academic_year"]), int(now["term"]))
    return this <= (year, term) <= (this[0] + 1, 3) and term in {1, 2, 3}


def _room_left(result: dict[str, Any]) -> int | None:
    """The hours between what the student is registered in and the limit of the guide."""
    inner = result.get("student_context")
    if not isinstance(inner, dict):
        return None
    limit = (inner.get("recommendation_policy") or {}).get("regulatory_max_credit_hours")
    held = (inner.get("student") or {}).get("current_registered_credits")
    if not isinstance(limit, int) or not isinstance(held, int):
        return None
    return max(0, limit - held)


def _contexts(academic_year: int, term: int, defaults: dict[str, Any]) -> Callable[[str], dict]:
    """The terms each function works in. They are the server's, never the model's."""
    planning = {"academic_year": academic_year, "term": term}
    current = {
        "academic_year": int(defaults["currentYear"]),
        "term": int(defaults["currentTerm"]),
    }
    snapshot = {
        **planning,
        "section_snapshot_academic_year": academic_year,
        "section_snapshot_term": term,
    }
    compound = {
        **snapshot,
        "graduation_academic_year": current["academic_year"],
        "graduation_term": current["term"],
        "name_every_feasible_addition": True,
    }

    def of(name: str) -> dict[str, Any]:
        if name == "graduation_progress":
            return current
        if name == "course_choice_comparison":
            return snapshot
        if name in {"feasible_course_replacements", *v2.STUDENT_V21_COMPOUND_TOOL_NAMES}:
            return compound
        return planning

    return of


def answer_student_advisor_thinking(
    *,
    question: str,
    principal: AdvisorPrincipal,
    academic_year: int | None = None,
    term: int | None = None,
    history: Any = None,
    prior_presentation: Any = None,
    model: str | None = None,
    llm_client: Any = None,
    channel_profile: str = "",
) -> dict[str, Any]:
    """One turn. The result has the shape `advisor_turn` stores for every adviser version."""
    from core.services.academic_settings import load_defaults
    from core.services.advisor_channel_privacy import is_telegram_safe_profile

    if is_telegram_safe_profile(channel_profile):
        raise ValueError("The thinking adviser does not serve the Telegram profile.")
    if principal.role != ROLE_STUDENT or principal.student_id is None:
        raise ValueError("The student adviser requires an authenticated student principal.")
    clean_question = str(question or "").strip()
    if not clean_question:
        raise ValueError("question is required")

    started = time.monotonic()
    max_steps = int(_number("STUDENT_ADVISOR_THINKING_MAX_STEPS", 6, 1, 12))
    max_calls = int(_number("STUDENT_ADVISOR_THINKING_MAX_TOOL_CALLS", 12, 1, 30))
    max_tokens = int(_number("STUDENT_ADVISOR_THINKING_MAX_TOKENS", 4000, 500, 16000))

    student = (
        Student.objects.filter(student_id=principal.student_id).values("name", "program").first()
    )
    if student is None:
        raise ValueError("No student record exists for the authenticated principal.")
    name = str(student.get("name") or "").strip()
    program = str(student.get("program") or "").strip()

    defaults = load_defaults()
    year = int(academic_year if academic_year is not None else defaults["academic_year"])
    planning_term = int(term if term is not None else defaults["term"])
    context_of = _contexts(year, planning_term, defaults)
    current = context_of("graduation_progress")
    language = v2._answer_language(clean_question)
    known_codes = v2._known_course_codes()

    llm = llm_client or _client()
    # `advisor_turn.STALE_GENERATION` takes a turn for dead after 6 minutes, and the slowest function
    # may run 150 s past the budget. A local model on a desk is slow, and has one user.
    longest = 300 if str(getattr(llm, "backend", "")) == BACKEND_LOCAL else 180
    budget = _number("STUDENT_ADVISOR_THINKING_TURN_BUDGET_SECONDS", 90, 15, longest)
    deadline = started + budget
    wanted_model = model or str(getattr(settings, "STUDENT_ADVISOR_THINKING_MODEL", "") or "")
    resolved_model = llm.resolve_model(wanted_model or None)
    boundary = boundary_for_scope(
        principal.as_scope(),
        backend=str(getattr(llm, "backend", BACKEND_LOCAL)),
        known_names=(name,) if len(name) >= 3 else (),
    )
    schemas = boundary.tool_schemas(tool_schemas())
    offered = {str(schema["function"]["name"]) for schema in schemas}
    past = v2._sanitize_history(history)
    someone_else = any(
        int(found) != principal.student_id
        for found in _A_STUDENT_NUMBER.findall(clean_question.translate(_ARABIC_DIGITS))
    )
    # The border refuses a turn with a number that it does not know, and the number would stay in
    # the conversation. Nobody needs it: only this student's record can be read.
    past = [{**row, "content": _without_numbers(row["content"], principal)} for row in past]
    asked = _without_numbers(clean_question, principal)
    messages = boundary.sanitise_messages(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            *past,
            {
                "role": "user",
                "content": (
                    f"[answer in {language}; term being planned {year}/{planning_term}; current term "
                    f"{current['academic_year']}/{current['term']}]\n{asked}"
                    + (f"\n\n[{_SOMEONE_ELSE}]" if someone_else else "")
                ),
            },
        ]
    )

    # A local Qwen server has no switch for its reasoning: an empty thought is put in its mouth.
    no_thought = "" if _may_reason() else v2._assistant_prefill_for_client(llm, resolved_model)
    lead = [{"role": "assistant", "content": no_thought}] if no_thought else []

    usage = UsageTotals()
    #: What the functions returned, whole (for the cards and the staff's evidence panel), and
    #: what the model was shown of it. The check compares the answer with the second only.
    local_results: list[dict[str, Any]] = []
    shown_results: list[dict[str, Any]] = []
    audit_evidence: list[tuple[str, dict[str, Any]]] = []
    tools_called: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    state: dict[str, Any] = {
        "calls": 0,
        "error": "",
        "model": resolved_model,
        "revision": "",
        "late": False,
    }

    def fetch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """One function result as the model may see it. The whole of it is kept beside."""
        shown: dict[str, Any]
        local: dict[str, Any]
        try:
            if name not in offered:
                raise PermissionError("not a function of this adviser")
            boundary.assert_capability_allowed(name)
            arguments = boundary.reject_identity_arguments(name, arguments)
            arguments = boundary.resolve_reference_arguments(name, arguments)
            boundary.authorise_resolved_arguments(name, arguments)
            # Whose record it is, the session says. The model has no part in that.
            arguments.pop("student_id", None)
            if name == "get_student_context" and not _is_near(arguments, context_of(name)):
                # Asked for the year «2025», it gave courses whose requirements are not passed.
                arguments.pop("academic_year", None)
                arguments.pop("term", None)
            local = v2.execute_student_v2_tool(
                name, arguments, principal=principal, context=context_of(name)
            )
            if name == "policy_lookup":
                local = _every_rule(local)
            if language == "Arabic":
                local = v2._prefer_arabic_course_names_in_payload(local, program=program)
            shown = _clearer(boundary.project_tool_result(name, local))
            if name == "policy_lookup":
                # A deadline says little to a model that does not know the day.
                today = timezone.localdate()
                shown = {**shown, "today": weekday_beside(_written_date(today))}
        except Exception as exc:  # noqa: BLE001 - a refused call is a result, not a failed turn
            logger.warning("Thinking adviser: %s was refused (%s)", name, type(exc).__name__)
            # The boundary knows its own functions only: asked for a name that a model made up, it
            # raises, and the turn would be lost.
            shown = (
                boundary.refusal_result(name) if name in offered else dict(privacy.REFUSED_RESULT)
            )
            local = dict(shown)
        local_results.append(local)
        shown_results.append(shown)
        audit_evidence.append((name, shown))
        return shown

    def look_up(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """A function result, with what has to be known beside it."""
        shown = fetch(name, arguments)
        # A recommendation follows the plan and says nothing of sections. Told only that, a model
        # advises a course which has none for this student.
        codes = _recommended(shown)
        if codes and _is_now(arguments, context_of(name)):
            sections = fetch("my_clash_free_sections", {"course_codes": codes})
            shown = _with_sections(shown, sections)
            shown |= _what_can_be_added(fetch("recommend_feasible_course_addition", {}))
        elif codes:
            shown = {**shown, "sections": "Which sections a later term will have is not on file."}
        return with_the_room(shown)

    def with_the_room(shown: dict[str, Any]) -> dict[str, Any]:
        room = _room_left(shown)
        if room is None:
            return shown
        return {**shown, "credit_hours_the_student_may_still_add": room}

    def run_function(call: Any) -> dict[str, Any]:
        key = call.name + json.dumps(
            call.arguments, sort_keys=True, ensure_ascii=False, default=str
        )
        if key in seen:
            return seen[key]
        if len(tools_called) >= max_calls or time.monotonic() > deadline:
            return {
                "ok": False,
                "error": "No more functions in this turn; answer from the results.",
            }
        tools_called.append(
            {"name": call.name, "arguments": v2._summarise_tool_args(dict(call.arguments or {}))}
        )
        seen[key] = look_up(call.name, dict(call.arguments or {}))
        return seen[key]

    def think(steps: int) -> str:
        """Let the model call functions until it writes. The last step may only write."""
        for step in range(steps):
            remaining = deadline - time.monotonic()
            if remaining < 5:
                state["late"] = True
                return ""
            last = step == steps - 1 or remaining < budget * 0.25
            state["calls"] += 1
            try:
                turn = llm.chat_with_tools(
                    [*messages, *lead],
                    tools=schemas,
                    model=resolved_model,
                    max_tokens=max_tokens,
                    tool_choice="none" if last else "auto",
                    timeout_seconds=remaining,
                    deadline_monotonic=deadline,
                )
            except Exception as exc:  # noqa: BLE001 - see below: evidence decides what follows
                state["error"] = type(exc).__name__
                return ""
            usage.add(turn.usage)
            state["model"] = turn.model or state["model"]
            state["revision"] = getattr(turn, "model_revision", "") or state["revision"]
            if last or not turn.tool_calls:
                return str(turn.content or "").strip()
            messages.append(turn.assistant_message)
            for call in turn.tool_calls:
                messages.append(v2._tool_message(call.id, run_function(call)))
        return ""

    def check(text: str) -> list[Problem]:
        found = problems(
            text,
            tool_results=_with_the_credit_rule(shown_results),
            question=clean_question,
            known_course_codes=known_codes,
            said_by_student="\n".join(m["content"] for m in past if m["role"] == "user"),
        )
        why = _not_for_the_student(text, clean_question, first=not past)
        if why:
            found.append(Problem("", UNSUPPORTED_ACADEMIC_FACT, why))
        citations = v2._retrieved_citations(_with_the_credit_rule(local_results))
        # «خصص 3 ساعات» is no page 3: the shared pattern takes the last letter of a word for «ص».
        pages = _END_OF_A_WORD.sub("", text)
        if v2._bad_citations(pages, citations) or v2._fabricated_policy_ids(text, citations):
            found.append(
                Problem(
                    "",
                    UNSUPPORTED_ACADEMIC_FACT,
                    "A citation does not match a rule that was looked up in this turn. Cite only "
                    "those, with their own page and id, or leave the citation out.",
                )
            )
        names = {call["name"] for call in tools_called}
        if not names:
            looked = {
                code
                for row in shown_results
                if row.get("ok") and row.get("tool") == "why_course_locked"
                for code in course_codes_in(str(row.get("course_code") or ""))
            }
            for line in text.splitlines():
                codes = course_codes_in(line)
                told = _TELLS_A_RULE.search(line)
                if not codes and told:
                    found.append(Problem(line, UNSUPPORTED_ACADEMIC_FACT, _LOOK_THE_RULE_UP))
                elif codes - looked and (told or _MAY_REGISTER.search(line)):
                    found.append(
                        Problem(
                            line,
                            UNSUPPORTED_ACADEMIC_FACT,
                            f"Whether {', '.join(sorted(codes - looked))} can be registered was "
                            "not looked up. Call why_course_locked for it.",
                            # A few at a time: the next look takes those that are left.
                            courses=tuple(sorted(codes - looked)),
                        )
                    )
        elif names == {"policy_lookup"} and not (
            _NAMES_ITS_RULE.search(text) or _SAYS_THERE_IS_NONE.search(text)
        ):
            found.append(Problem("", UNSUPPORTED_ACADEMIC_FACT, _LOOK_THE_RULE_UP))
        if someone_else and not _ONLY_THIS_STUDENT.search(text):
            found.append(Problem("", UNSUPPORTED_ACADEMIC_FACT, _SOMEONE_ELSE))
        if v2._claims_portal_action(text):
            found.append(
                Problem(
                    "",
                    UNSUPPORTED_ACADEMIC_FACT,
                    "You cannot register, drop, save or apply anything. Say what the student can "
                    "do in the portal instead.",
                )
            )
        return found

    def tidy(text: str) -> str:
        # A model that loses its way can write thousands of spaces, and the patterns of the check
        # take very long over them.
        text = re.sub(r"[^\S\n]{3,}", "  ", text)
        text = re.sub(r"\n\s*\n\s*\n", "\n\n", text)
        # «الدليل الإرشادي (TU_STUDENT_GUIDE_V3)»: the name stands beside it already.
        text = re.sub(r"\s*[(\[]\s*TU_[A-Z0-9_]+\s*[)\]]", "", text)
        if len(text) > _LONGEST_ANSWER:
            text = text[:_LONGEST_ANSWER].rpartition("\n")[0]
        if v2._internal_output_markers(text):
            text = v2._humanise_internal_output_markers(text, language)
        return text

    def check_with_lookups(text: str) -> list[Problem]:
        """The check, after the server has looked up what the answer said unseen.

        Asked to look them up itself, a small model wrote days, rooms and names of its own."""
        found = check(text)
        if time.monotonic() > deadline:
            return found
        if found and not shown_results:
            # It spoke of the record without a look at it. Here is the record.
            looked_up.append(look_up("get_student_context", {}))
            found = check(text)
        # Those not looked up yet come first, or the fourth course would never have its turn.
        codes = sorted(
            {code for problem in found for code in problem.courses},
            key=lambda code: (code in locks_asked, code),
        )
        codes = codes[:_LOOKED_UP_WITH_A_RECOMMENDATION]
        opened = sorted({code for problem in found for code in problem.prerequisites_of})
        opened = [code for code in opened if code not in opens_asked][:5]
        needed = sorted({problem.needs for problem in found if problem.needs})
        looked_up.extend(fetch(name, {}) for name in needed)
        opens_asked.update(opened)
        if codes:
            looked_up.append(fetch("my_clash_free_sections", {"course_codes": codes}))
            looked_up.extend(fetch("why_course_locked", {"course_code": c}) for c in codes[:3])
            locks_asked.update(codes[:3])
        for code in opened:
            looked_up.append(fetch("course_prerequisites", {"course_code": code}))
        return check(text) if codes or opened or needed else found

    def mend(text: str, wrong: list[Problem]) -> str:
        """What can be saved of a rewrite: a fact that is missing is added, a wrong line goes."""
        codes = sorted({code for problem in wrong for code in problem.without_a_section})
        lines = [problem for problem in wrong if not problem.without_a_section]
        if lines:
            text = with_the_right_sentences(text, lines, lambda sentence: not check(sentence))
            lines = [problem for problem in check(text) if not problem.without_a_section]
        if lines:
            text = without_the_wrong_lines(text, lines)
        if text and codes:
            text = with_the_missing_sections(text, codes, arabic=language == "Arabic")
        return text

    looked_up: list[dict[str, Any]] = []
    opens_asked: set[str] = set()
    locks_asked: set[str] = set()
    if past:
        # «وليش هي بالذات؟» needs the record too, and its results are not in the history. Left to
        # ask for them itself, a small model answered from its own words of before, or made up
        # courses.
        # The record alone: the search for sections takes the time that the model needs, and
        # «شكرًا» has no use for it. The check brings the sections where an answer needs them.
        record = with_the_room(fetch("get_student_context", {}))
        if record.get("ok"):
            messages[-1] = {
                **messages[-1],
                "content": f"{messages[-1]['content']}\n\nThe student's record, looked up for this "
                "question (the student does not see this; call other functions for what it lacks):"
                f"\n{json.dumps(record, ensure_ascii=False, default=str)}",
            }
    draft = tidy(think(max_steps))
    if not draft and not (tools_called and any(row.get("ok") for row in shown_results)):
        # Nothing written and nothing found out by the model: the turn failed, and the student is
        # not charged. The record that the server brought to a follow-up is no answer.
        raise LLMUnavailable(f"No answer from the model ({state['error'] or 'empty'}).")

    first = check_with_lookups(draft)
    left: list[Problem] = first
    #: What the check had against the draft, and then against the rewrite. Lines that the server
    #: dropped after that are among the second.
    first_codes = left_codes = list(dict.fromkeys(p.code for p in first))
    outcome, answer, rewritten = "passed", draft, False
    if draft and first:
        rewritten = True
        messages.append({"role": "assistant", "content": draft})
        request = rewrite_request(first)
        if looked_up:
            request += "\n\nThis was just looked up for you:\n" + json.dumps(
                looked_up, ensure_ascii=False, default=str
            )
        if boundary.is_remote:
            # It quotes the model. A number of the length of an identity is refused at the border,
            # and the turn would be lost for a line that is not to be sent anyway.
            request = privacy._ID_CANDIDATE.sub("#", request)
        messages.append(boundary.sanitise_messages([{"role": "user", "content": request}])[0])
        second = tidy(think(3))
        left = check_with_lookups(second) if second else first
        answer, outcome = second, "repaired"
        left_codes = list(dict.fromkeys(p.code for p in left))
        if not second or left:
            # The rewrite, or else the draft, without what is wrong in it. The draft is checked
            # again: more was looked up since.
            for text in filter(None, (second, draft)):
                mended = mend(text, check(text))
                if mended and not check(mended):
                    answer, left = mended, []
                    break
    grounding_refused = False
    if not answer or left:
        prepared = v2._verified_evidence_fallback(language, shown_results, "", preferred_tools=None)
        if prepared and not check(prepared):
            answer, outcome = prepared, "verified_fallback"
        else:
            answer, outcome = v2._evidence_abstention(language, channel_profile), "abstained"
            grounding_refused = True

    evidence = _with_the_credit_rule(local_results)
    citations = v2._retrieved_citations(evidence)
    cited = v2._policy_ids_in_text(answer)
    # A rule is owed only by an answer that states one; the grounding says whether it was found.
    policy_required, grounding = v2._policy_grounding(
        clean_question, local_results, required_override=bool(cited)
    )
    presentation = None
    if not grounding_refused:
        presentation = (
            v2.replacement_timetable_presentation_from_tool_results(local_results)
            or v2.graduation_presentation_from_tool_results(local_results)
            or v2.timetable_presentation_from_tool_results(local_results)
        )
    totals = usage.as_dict()
    return {
        "ok": True,
        "answer": answer,
        "model": state["model"],
        "usage": totals,
        "citations": citations,
        "cited_policy_ids": [
            str(item.get("policy_id"))
            for item in citations
            if str(item.get("policy_id") or "") in cited
        ],
        "missing_information": [],
        "presentation": presentation,
        "agent": {
            "version": "student-thinking",
            "prompt_version": THINKING_PROMPT_VERSION,
            "model_revision": state["revision"],
            "loop_used": True,
            "iterations": state["calls"],
            "inference_calls": state["calls"],
            "tools_called": tools_called,
            "tool_results": local_results,
            "policy_required": policy_required,
            "policy_grounding": grounding,
            "citation_refused": False,
            "grounding_refused": grounding_refused,
            "portal_claim_refused": False,
            "tool_turn_error": state["error"],
            "turn_budget_exhausted": bool(state["late"]),
            "evidence_validation_outcome": outcome,
            "evidence_validation_violations": first_codes,
            "evidence_validation_repair_attempted": rewritten,
            "evidence_validation_violations_after_repair": left_codes,
            "evidence_audit": build_evidence_audit(
                provider_evidence=audit_evidence,
                validation_outcome=outcome,
                violations=first_codes,
                violations_after_repair=left_codes,
                repair_attempted=rewritten,
                turn_budget_exhausted=bool(state["late"]),
                provider_error=str(state["error"]),
                inference_calls=int(state["calls"]),
                prompt_tokens=int(totals.get("prompt_tokens") or 0),
                completion_tokens=int(totals.get("completion_tokens") or 0),
                turn_ms=int((time.monotonic() - started) * 1000),
            ),
            "read_only": True,
            "portal_action": "student_manual_only",
        },
    }


def _with_the_credit_rule(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The results, and the rule of the guide behind the credit limits that they carry."""
    rule = v2._credit_policy_evidence_citations({"tool_results": rows})
    return [*rows, rule] if rule and rule.get("ok") else rows


__all__ = [
    "SYSTEM_PROMPT",
    "THINKING_PROMPT_VERSION",
    "answer_student_advisor_thinking",
    "is_enabled",
    "tool_schemas",
]
