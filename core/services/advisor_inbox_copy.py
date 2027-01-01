"""Every code the advisor inbox prints, in English and Arabic.

ONE CLOSED VOCABULARY. The inbox speaks in codes: a case status, the reason a
case was sent to a person, the kind of an entry in its history, and what the
virtual advisor's answer did. This module turns each code into words. The
English of every Status, Reason and event Kind is the model's own label, word
for word but for one: the site writes "advisor". The Arabic lives here because
the model labels are a migration's business and must not change. A code the
models add later shows up as a missing entry in a test, not as English in an
Arabic page.

ARABIC STYLE. The portal's own (see `timetable_feedback_copy`): formal Arabic,
wording that does not depend on whether the reader is male or female, requests
as «يُرجى» with a verbal noun, statements in the passive or as a noun phrase.
The student-facing escalation labels in `advisor_conversation_views` and the
staff timetable-feedback copy already name some of these states; their Arabic
is reused here so one case reads the same on every page.
"""

from __future__ import annotations

from collections.abc import Mapping

from core.services.timetable_feedback_copy import language_of

__all__ = [
    "DISPOSITION",
    "EVENT",
    "LIMIT",
    "MESSAGES",
    "REASON",
    "REASON_SHORT",
    "STATUS",
    "disposition_label",
    "event_label",
    "language_of",
    "limit_label",
    "message",
    "reason_label",
    "reason_short",
    "status_label",
]

#: A case's status (AdvisorEscalation.Status).
STATUS: Mapping[str, tuple[str, str]] = {
    "OPEN": ("Open", "مفتوحة"),
    "ASSIGNED": ("Assigned", "مُسندة"),
    "NEEDS_INFORMATION": ("Needs information", "مطلوب معلومات إضافية"),
    "RESOLVED": ("Resolved", "تمت المعالجة"),
    "CLOSED": ("Closed", "مغلقة"),
}

#: Why a case was sent to a person (AdvisorEscalation.Reason).
REASON: Mapping[str, tuple[str, str]] = {
    "PROHIBITED_FOR_DECISION": (
        "The regulation reserves this decision to a person",
        "تقصر اللائحة هذا القرار على شخص مختص",
    ),
    "POLICY_NOT_FOUND": (
        "No approved policy governs the question",
        "لا توجد سياسة معتمدة تنظّم هذا السؤال",
    ),
    "POLICY_UNAVAILABLE": (
        "The policy store could not be consulted",
        "تعذّر الرجوع إلى مستودع السياسات",
    ),
    "STUDENT_DATA_MISSING": (
        "Required student facts were unavailable",
        "بيانات الطالب اللازمة غير متاحة",
    ),
    "PROCEDURE_NOT_DOCUMENTED": (
        "The procedure is not written down",
        "الإجراء غير موثّق",
    ),
    "CONFLICTING_AUTHORITIES": (
        "Sources disagree and a person must choose",
        "المصادر متعارضة، ويلزم أن يحسم شخص مختص بينها",
    ),
    "JUDGE_REJECTED": ("The answer did not survive review", "لم تجتز الإجابة المراجعة"),
    "MODEL_UNAVAILABLE": ("No answer could be produced", "تعذّر إعداد إجابة"),
    "STUDENT_REQUESTED": (
        "The student asked for a human advisor",
        "طلب الطالب التواصل مع مرشد أكاديمي",
    ),
    "OUTPUT_NOT_GROUNDED": (
        "The answer named identifiers the evidence does not support",
        "ذكرت الإجابة معرّفات لا تدعمها الأدلة",
    ),
}

#: The same reasons in a few words, for a list and its filter. The case itself says the sentence.
REASON_SHORT: Mapping[str, tuple[str, str]] = {
    "PROHIBITED_FOR_DECISION": ("A person must decide", "القرار لشخص مختص"),
    "POLICY_NOT_FOUND": ("No policy covers it", "لا توجد سياسة تنظّمه"),
    "POLICY_UNAVAILABLE": ("Policies could not be read", "تعذّر الرجوع إلى السياسات"),
    "STUDENT_DATA_MISSING": ("Student facts missing", "بيانات الطالب ناقصة"),
    "PROCEDURE_NOT_DOCUMENTED": ("Procedure not written", "الإجراء غير موثّق"),
    "CONFLICTING_AUTHORITIES": ("Sources disagree", "المصادر متعارضة"),
    "JUDGE_REJECTED": ("Answer failed its review", "لم تجتز الإجابة المراجعة"),
    "MODEL_UNAVAILABLE": ("No answer produced", "تعذّر إعداد إجابة"),
    "STUDENT_REQUESTED": ("Asked for a person", "طلب الطالب مرشدًا"),
    "OUTPUT_NOT_GROUNDED": ("Answer not supported", "إجابة لا تدعمها الأدلة"),
}

#: What limited the answer (advisor_outcome.ReasonCode): the reasons above, and two that never
#: send a case to a person by themselves.
LIMIT: Mapping[str, tuple[str, str]] = {
    **REASON,
    "CAPABILITY_UNSUPPORTED": (
        "The student asked for something the virtual advisor cannot do",
        "طلب الطالب أمرًا لا يستطيع المرشد الافتراضي تنفيذه",
    ),
    "SEMANTIC_PLAN_INCOMPLETE": (
        "The answer would not have covered the whole question",
        "لم تكن الإجابة لتغطي السؤال كاملًا",
    ),
}

#: Each entry of a case's history (AdvisorEscalationEvent.Kind).
EVENT: Mapping[str, tuple[str, str]] = {
    "OPENED": ("Opened by the student", "فتحها الطالب"),
    "VIEWED": ("Opened by an advisor", "فتحها مرشد"),
    "ASSIGNED": ("Assigned", "إسناد الحالة"),
    "STATUS_CHANGED": ("Status changed", "تغيير الحالة"),
    "NOTE_ADDED": ("Internal note added", "إضافة ملاحظة داخلية"),
    "RESPONSE_RECORDED": ("Reply to the student recorded", "تسجيل الرد على الطالب"),
}

#: What the virtual advisor's answer did (FinalDisposition).
DISPOSITION: Mapping[str, tuple[str, str]] = {
    "PASS": ("Answered", "تمت الإجابة"),
    "ABSTAIN": ("Declined to answer", "الامتناع عن الإجابة"),
    "ESCALATE": ("Sent to a human advisor", "الإحالة إلى مرشد أكاديمي"),
    "FAILED": ("Could not be produced", "تعذّر إعدادها"),
}

#: What the case-action endpoint says when it refuses. Placeholders are {name}.
MESSAGES: Mapping[str, tuple[str, str]] = {
    "invalid_json": ("Invalid JSON body.", "محتوى الطلب ليس JSON صالحًا."),
    "not_an_object": ("Body must be a JSON object.", "يجب أن يكون محتوى الطلب كائن JSON."),
    "no_adviser_id": (
        "No advisor id is linked to your account.",
        "لا يوجد معرّف مرشد مرتبط بهذا الحساب.",
    ),
    "note_empty": ("The note is empty.", "الملاحظة فارغة."),
    "reply_empty": ("The reply is empty.", "الرد فارغ."),
    "unknown_action": ("Unknown action: {action}", "إجراء غير معروف: {action}"),
    "not_a_status": ("{status} is not a case status.", "القيمة {status} ليست حالة معروفة."),
    "bad_transition": (
        "A {before} case cannot become {after}.",
        "لا يمكن تغيير الحالة من «{before}» إلى «{after}».",
    ),
    "reply_before_resolving": (
        "Record a reply to the student before resolving the case.",
        "يُرجى تسجيل الرد على الطالب قبل إتمام معالجة الحالة.",
    ),
}


def _pick(pair: tuple[str, str], language: str) -> str:
    return pair[1] if language == "ar" else pair[0]


def _lookup(table: Mapping[str, tuple[str, str]], code: object, language: str) -> str:
    key = str(code or "")
    pair = table.get(key)
    return _pick(pair, language) if pair else key


def status_label(code: object, language: str) -> str:
    return _lookup(STATUS, code, language)


def reason_label(code: object, language: str) -> str:
    return _lookup(REASON, code, language)


def reason_short(code: object, language: str) -> str:
    return _lookup(REASON_SHORT, code, language)


def limit_label(code: object, language: str) -> str:
    return _lookup(LIMIT, code, language)


def event_label(code: object, language: str) -> str:
    return _lookup(EVENT, code, language)


def disposition_label(code: object, language: str) -> str:
    return _lookup(DISPOSITION, code, language)


def message(key: str, language: str, **params: object) -> str:
    """A refusal as plain text (it travels in JSON and is set with textContent)."""
    return _pick(MESSAGES[key], language).format(**{k: str(v) for k, v in params.items()})
