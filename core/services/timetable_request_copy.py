"""Every word a student reads about a timetable they sent to their advisor, in English and Arabic.

ONE CLOSED VOCABULARY, as in `timetable_feedback_copy`, whose helpers this module uses: the
services speak in codes, and each code is an entry here, so one added later is a missing entry
in a test and not English on an Arabic page.

ARABIC STYLE is that module's too: formal, the same words for a woman and a man, «يُرجى» with a
verbal noun instead of a command, and a counted noun through `arabic_count`. The thing sent is
«الطلب»; what a student writes in it is a «رسالة», never a «ملاحظة», which is feedback.

NOTHING IS PROMISED. A request is not a registration and holds no seat. The sentences say who
does what next, and that the university portal is where a registration is made and seen.

WHO ANSWERS is their advisor, or the department: for a student whose advisor has no account
here, and for what the department took up or was passed. A sentence about them has «{who}», or
«{Who}» where it opens with the name, filled by `who`. No page may say that an advisor is on it
when there is none.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping, Sequence

from django.conf import settings
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
from core.services import timetable_feedback_copy as shared
from core.services import timetable_request as requests
from core.services.student_home_cards import arabic_count

S = TimetableRequest.Status
Answer = TimetableRequestChange.Answer
Kind = TimetableRequestChange.Kind

language_of = shared.language_of
bdi = shared.bdi
date_html = shared.date_html
author_label = shared.author_label
_pick = pick = shared._pick
_render = shared._render

#: Who answers the student: the department, or else their advisor.
WHO: Mapping[bool, tuple[str, str]] = {
    True: ("the department", "القسم"),
    False: ("your advisor", "مرشدك"),
}
#: Added where a request is over, for a student who could send another timetable now.
SEND_ANOTHER = ("You can send another timetable.", "ويمكن إرسال جدول آخر.")

STRINGS: Mapping[str, tuple[str, str]] = {
    "page_title": ("My timetable request", "طلب الجدول"),
    "my_requests": ("My requests", "طلباتي"),
    "kicker": ("Request {reference}", "الطلب {reference}"),
    "back": ("Build my timetable", "بناء جدولي"),
    "sent_on": ("Sent {date}.", "أُرسل في {date}."),
    "for_term": ("Term {term}, {year}", "الفصل {term}، {year}"),
    "other_term": (
        "This request is about a term that is no longer the one being planned. It is shown as"
        " it was sent.",
        "يخص هذا الطلب فصلًا لم يعد هو الفصل الجاري التخطيط له، ويُعرض كما أُرسل.",
    ),
    "progress": ("Progress", "مراحل الطلب"),
    "step_done": ("done", "مكتملة"),
    "step_current": ("current step", "المرحلة الحالية"),
    "step_next": ("to come", "قادمة"),
    "list_separator": (", ", "، "),
    # What was asked for
    "asked_title": ("What you asked for", "ما طلبته"),
    "col_change": ("Change", "التغيير"),
    "col_course": ("Course", "المقرر"),
    "col_section": ("Section", "الشعبة"),
    "col_answer": ("Answer", "الرد"),
    "from_to": ("from {old} to {new}", "من {old} إلى {new}"),
    # A course that is registered while its section is on no list this system has.
    "from_unknown": (
        "from a section not on file to {new}",
        "من شعبة غير متوفرة في بياناتنا إلى {new}",
    ),
    "waiting": ("Waiting", "بانتظار الرد"),
    "no_times": ("No times on file", "لا تتوفر مواعيد"),
    "online": ("online", "عن بُعد"),
    "as_expected": ("In your expected timetable", "ضمن جدولك المتوقع"),
    "stays": ("Stays the same: {courses}", "يبقى كما هو: {courses}"),
    # The week beside it
    "week_asked": ("The week you asked for", "الأسبوع الذي طلبته"),
    "week_after": ("Your week after these changes", "أسبوعك بعد هذه التغييرات"),
    "week_facts": ("{hours} · {days}.", "{hours} · {days}."),
    "week_untimed": (
        "No class times are on file for {courses}.",
        "لا تتوفر في بياناتنا مواعيد لهذه المقررات: {courses}.",
    ),
    "portal_official": (
        "The university portal is the official record.",
        "بوابة الجامعة هي السجل الرسمي.",
    ),
    "graduate_title": ("With this timetable you graduate", "التخرّج بهذا الجدول"),
    "graduate_note": (
        "An estimate. It assumes you pass every course.",
        "تقدير يفترض اجتياز كل المقررات.",
    ),
    # Messages
    "messages_title": ("Messages", "الرسائل"),
    "messages_empty": (
        "No messages yet. {Who} can write to you here.",
        "لا توجد رسائل بعد، وتظهر هنا رسائل {Who} إليك.",
    ),
    "reply_label": ("Your reply", "ردك"),
    "reply_hint": (
        "Please answer the question above. At most {max} characters.",
        "يُرجى الإجابة عن السؤال أعلاه. الحد الأقصى لعدد الأحرف: {max}.",
    ),
    "reply_send": ("Send reply", "إرسال الرد"),
    "message_label": ("Add a message", "إضافة رسالة"),
    "message_hint": (
        "Messages you can still add: {left}. At most {max} characters each.",
        "عدد الرسائل التي يمكن إضافتها: {left}. الحد الأقصى لعدد الأحرف في كل رسالة: {max}.",
    ),
    "message_send": ("Add message", "إضافة الرسالة"),
    # When every change is answered, the student looks in the portal
    "check_title": ("Is your timetable right?", "هل ظهرت التغييرات في جدولك؟"),
    "check_body": (
        "Please look at your timetable in the university portal. If something is not right, you"
        " can say so here until {date}, and {who} looks at it again.",
        "يُرجى الاطلاع على جدولك في بوابة الجامعة. وإذا وُجد خطأ فيمكنك الإبلاغ عنه هنا حتى"
        " {date} ليراجعه {who} من جديد.",
    ),
    "check_yes": ("It is right", "ظهرت في جدولي"),
    "check_label": ("What is not right?", "ما الخطأ؟"),
    "check_no": ("Still a problem", "لا تزال هناك مشكلة"),
    "none_title": ("Is the answer clear?", "هل الرد واضح؟"),
    "none_body": (
        "If something is not right, you can say so here until {date}, and {who} looks at it again.",
        "إذا وُجد خطأ فيمكنك الإبلاغ عنه هنا حتى {date} ليراجعه {who} من جديد.",
    ),
    "none_yes": ("Close the request", "إغلاق الطلب"),
    "check_hint": ("At most {max} characters.", "الحد الأقصى لعدد الأحرف: {max}."),
    # Taking it back
    "withdraw_title": ("No longer needed?", "لم يعد الطلب لازمًا؟"),
    "withdraw_body": (
        "You can withdraw the request until {who} starts on it.",
        "يمكنك سحب الطلب قبل أن يبدأ {who} العمل عليه.",
    ),
    # While a question waits for them, whoever asked it has started already.
    "withdraw_instead": (
        "If you no longer need it, you can withdraw the request instead of answering.",
        "إذا لم يعد الطلب لازمًا فيمكن سحبه بدلًا من الرد.",
    ),
    # Where another one could be sent then.
    "withdraw_then": (
        "After withdrawing it, you can send another timetable.",
        "ويمكن بعد السحب إرسال جدول آخر.",
    ),
    "withdraw_link": ("Withdraw the request", "سحب الطلب"),
    "confirm_title": ("Withdraw this request?", "سحب هذا الطلب؟"),
    "confirm_body": (
        "{Who} will not work on it, and this cannot be undone. Your registration stays as it is.",
        "لن يعمل {Who} على الطلب بعد سحبه، ولا يمكن التراجع عن ذلك. ويبقى تسجيلك كما هو.",
    ),
    "confirm_yes": ("Withdraw the request", "سحب الطلب"),
    "confirm_keep": ("Keep it", "الإبقاء عليه"),
    "build_another": ("Build another timetable", "بناء جدول آخر"),
    # The student's other requests
    "others_title": ("Your other requests", "طلباتك الأخرى"),
    "unsent_title": ("What you wrote was not sent", "نص لم يُرسل"),
    "unsent_help": ("It can be copied from here.", "يمكن نسخه من هنا."),
    "errors_title": ("Nothing was changed", "لم يُغيَّر شيء"),
    # On the home page and in the other requests
    "see_request": ("See the request", "عرض الطلب"),
    "unread": ("New", "جديد"),
    # The advisor may have asked it, or the department.
    "banner_question_title": ("There is a question for you", "هناك سؤال بانتظار ردك"),
    "banner_question_body": (
        "Timetable request {reference} is waiting for your reply.",
        "طلب الجدول {reference} بانتظار ردك.",
    ),
    "banner_answer_title": (
        "Your timetable request has an answer",
        "وصل الرد على طلب جدولك",
    ),
    "banner_answer_body": (
        "Request {reference}: the answer to each change is there to read.",
        "الطلب {reference}: يمكن الاطلاع على الرد على كل تغيير.",
    ),
    # It waits on somebody else. The status is one of `STATUS`.
    "banner_open_title": ("Your timetable request", "طلب جدولك"),
    "banner_open_body": ("{status}. Request {reference}.", "{status}. الطلب {reference}."),
    "back_home": shared.STRINGS["back_home"],
    "unavailable_title": ("This request is not available", "هذا الطلب غير متاح"),
    "unavailable_body": (
        "Timetable requests are not open at the moment.",
        "طلبات الجداول غير متاحة في الوقت الحالي.",
    ),
}

#: Where the request stands, as a heading. A finished one says what came of it (`headline`).
STATUS: Mapping[str, tuple[str, str]] = {
    S.SUBMITTED: ("Waiting for {who}", "بانتظار {who}"),
    S.IN_REVIEW: ("{Who} is on it", "يعمل {Who} على طلبك"),
    S.NEEDS_INFORMATION: ("There is a question for you", "هناك سؤال بانتظار ردك"),
    S.FORWARDED: ("The department is looking at it", "طلبك لدى القسم"),
    S.FINISHED: ("Your request has an answer", "وصل الرد على طلبك"),
    S.CLOSED: ("Finished", "انتهى الطلب"),
    S.WITHDRAWN: ("You withdrew this request", "سُحب هذا الطلب"),
}
#: What a finished request came to: (one change, several). For SOME, how many were made.
OUTCOME: Mapping[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "ALL": (
        ("The change you asked for was made", "أُجري التغيير الذي طلبته"),
        ("All the changes you asked for were made", "أُجريت جميع التغييرات التي طلبتها"),
    ),
    # The Arabic is a label and a figure, so one, two and many need no agreement.
    "SOME": (
        ("1 of {all} changes was made", "التغييرات التي أُجريت: 1 من {all}"),
        ("{done} of {all} changes were made", "التغييرات التي أُجريت: {done} من {all}"),
    ),
    "NONE": (
        ("The change could not be made", "تعذّر إجراء التغيير الذي طلبته"),
        ("The changes could not be made", "تعذّر إجراء التغييرات التي طلبتها"),
    ),
}

#: What happens next, in one sentence.
EXPLAINED: Mapping[str, tuple[str, str]] = {
    S.SUBMITTED: (
        "{Who} looks at each change, makes the ones that are possible in the university portal"
        " and answers you here. Your registration has not changed yet.",
        "ينظر {Who} في كل تغيير، ويُجري الممكن منها في بوابة الجامعة، ثم يرد عليك هنا. لم"
        " يتغيّر تسجيلك بعد.",
    ),
    S.IN_REVIEW: (
        "The answer to each change appears here when {who} finishes.",
        "يظهر هنا الرد على كل تغيير بعد انتهاء {who} من العمل على الطلب.",
    ),
    S.NEEDS_INFORMATION: (
        "Please answer in the messages below, so that work on your request can go on.",
        "يُرجى الرد في الرسائل أدناه لمتابعة العمل على طلبك.",
    ),
    S.FORWARDED: (
        "Your advisor passed it to the department. The answer still comes here.",
        "أحال مرشدك الطلب إلى القسم، وسيصلك الرد هنا.",
    ),
    S.FINISHED: (
        "Please check your timetable in the university portal, then say below whether it is right.",
        "يُرجى التحقق من جدولك في بوابة الجامعة، ثم تأكيد النتيجة أدناه.",
    ),
    S.WITHDRAWN: ("Your registration was not changed.", "لم يتغيّر تسجيلك."),
}
#: The same, where the status alone does not decide it.
EXPLAINED_NONE_DONE = ("The reason is beside each change.", "السبب موضح بجانب كل تغيير.")
EXPLAINED_CLOSED: Mapping[str, tuple[str, str]] = {
    TimetableRequest.CloseReason.CONFIRMED: ("You confirmed the answer.", "تم تأكيد الرد."),
    TimetableRequest.CloseReason.REPLACED: (
        "You sent a newer timetable after this one.",
        "أُرسل جدول أحدث بعد هذا الطلب.",
    ),
}

#: The way of a request, as the student sees it.
STEPS: tuple[tuple[str, str], ...] = (
    ("Sent", "أُرسل"),
    ("With {who}", "لدى {who}"),
    ("Answered", "تم الرد"),
    ("Checked by you", "تحققك من الجدول"),
)
#: How many steps are done in each status; the next one is the current one.
STEPS_DONE: Mapping[str, int] = {
    S.SUBMITTED: 1,
    S.IN_REVIEW: 1,
    S.NEEDS_INFORMATION: 1,
    S.FORWARDED: 1,
    S.FINISHED: 3,
    S.CLOSED: 4,
}

KIND: Mapping[str, tuple[str, str]] = {
    Kind.ADD: ("Add", "إضافة"),
    Kind.CHANGE: ("Change section", "تغيير الشعبة"),
    Kind.DROP: ("Drop", "حذف"),
}
#: A change that was made, by its kind.
DONE: Mapping[str, tuple[str, str]] = {
    Kind.ADD: ("Registered", "سُجّل"),
    Kind.CHANGE: ("Section changed", "تغيّرت الشعبة"),
    Kind.DROP: ("Dropped", "حُذف"),
}
NOT_POSSIBLE = ("Not possible", "تعذّر")
#: Why a change could not be made, as the student reads it.
REASON: Mapping[str, tuple[str, str]] = {
    TimetableRequestChange.Reason.FULL: ("The section is full", "الشعبة ممتلئة"),
    TimetableRequestChange.Reason.PORTAL_REFUSED: (
        "The portal did not accept it",
        "لم تقبله بوابة الجامعة",
    ),
    TimetableRequestChange.Reason.LATER: (
        "It is better to leave this to a later term",
        "الأنسب تأجيل ذلك إلى فصل لاحق",
    ),
    TimetableRequestChange.Reason.OTHER: (
        "The messages explain why",
        "السبب موضح في الرسائل",
    ),
}

#: What happened after the student acted, shown once.
NOTICE: Mapping[str, tuple[str, str]] = {
    "SENT": (
        "Sent to {who}. The request number is {reference}.",
        "أُرسل الجدول إلى {who}، ورقم الطلب: {reference}.",
    ),
    "REPLY_SENT": ("Your reply was sent.", "أُرسل ردك."),
    "MESSAGE_SENT": ("Your message was added.", "أُضيفت رسالتك."),
    "WITHDRAWN": ("The request was withdrawn.", "سُحب الطلب."),
    "CONFIRMED": ("Thank you. The request is finished.", "شكرًا لك. انتهى الطلب."),
    "REOPENED": ("{Who} will look at it again.", "سيراجع {Who} الطلب من جديد."),
}

#: Every refusal the service can give a student, by code.
REFUSAL: Mapping[str, tuple[str, str]] = {
    "NOT_ACCEPTING": (
        "Timetables cannot be sent at the moment.",
        "لا يمكن إرسال الجداول في الوقت الحالي.",
    ),
    "ALREADY_OPEN": (
        "Request {reference} is still open. Another timetable can be sent when it is finished.",
        "لا يزال الطلب {reference} قائمًا، ويمكن إرسال جدول آخر بعد انتهائه.",
    ),
    "PLAN_EXPIRED": (
        "This plan has expired, so nothing was sent.",
        "انتهت صلاحية هذه الخطة، فلم يُرسل شيء.",
    ),
    "PLAN_CHANGED": (
        "Your plan changed after you opened this page, so nothing was sent. Please look at the"
        " timetables again.",
        "تغيّرت خطتك بعد عرض هذه الصفحة، فلم يُرسل شيء. يُرجى مراجعة الجداول من جديد.",
    ),
    "REGISTRATION_CHANGED": (
        "Your registration changed after these timetables were made, so nothing was sent."
        " Please show the timetables again.",
        "تغيّر تسجيلك بعد إعداد هذه الجداول، فلم يُرسل شيء. يُرجى عرض الجداول من جديد.",
    ),
    "NOTHING_CHANGES": (
        "This timetable changes nothing in your registration, so there is nothing to send.",
        "لا يغيّر هذا الجدول شيئًا في تسجيلك، فلا يوجد ما يُرسل.",
    ),
    "COURSE_NOT_OPEN": (
        "{course} can no longer be added, so nothing was sent. Please check your plan.",
        "لم يعد بالإمكان إضافة {course}، فلم يُرسل شيء. يُرجى مراجعة خطتك.",
    ),
    "SECTION_CHANGED": (
        "The section of {course} in this timetable has changed, so nothing was sent. Please"
        " show the timetables again.",
        "تغيّرت شعبة {course} في هذا الجدول، فلم يُرسل شيء. يُرجى عرض الجداول من جديد.",
    ),
    "RATE_LIMITED": shared.REFUSAL["RATE_LIMITED"],
    "CASE_CHANGED": (
        "Your request was changed at the same moment. Please try again.",
        "تغيّر طلبك في اللحظة نفسها. يُرجى المحاولة مجددًا.",
    ),
    "CASE_NOT_FOUND": ("We could not find that request.", "تعذّر العثور على هذا الطلب."),
    "NOT_ALLOWED": (
        "This cannot be done for your request at the moment.",
        "لا يمكن تنفيذ هذا الإجراء على طلبك في الوقت الحالي.",
    ),
    "ANSWERS_CHANGED": (
        "The answers changed after you opened this page. Please read them again.",
        "تغيّرت الردود بعد عرض هذه الصفحة. يُرجى الاطلاع عليها من جديد.",
    ),
    "ALREADY_STARTED": (
        "{Who} has started on this request, so it can no longer be withdrawn. You can still"
        " write to them.",
        "بدأ {Who} العمل على هذا الطلب، فلم يعد بالإمكان سحبه. وتبقى مراسلته متاحة.",
    ),
    "TOO_MANY_FOLLOW_UPS": (
        "You have added the most messages allowed ({max}). {Who} answers you here.",
        "بلغت رسائلك الحد الأقصى المسموح به: {max}. ويصلك رد {Who} هنا.",
    ),
    "REOPEN_WINDOW_PASSED": (
        "More than {days} have passed since the answer, so this request can no longer be reopened.",
        "مضى على الرد أكثر من {days}، فلم يعد بالإمكان إعادة فتح هذا الطلب.",
    ),
    "BODY_REQUIRED": shared.REFUSAL["BODY_REQUIRED"],
    "BODY_TOO_LONG": shared.REFUSAL["BODY_TOO_LONG"],
    "BODY_INVALID": shared.REFUSAL["BODY_INVALID"],
}

#: For a code no entry covers yet, with the code shown so it can be reported.
UNKNOWN_REFUSAL = (
    "Something went wrong and nothing was changed. Please try again.",
    "حدث خطأ ولم يُغيَّر شيء. يُرجى المحاولة مجددًا.",
)

#: Days as a line of class times has them, the same words as `plan-week.js`.
SHORT_DAY: Mapping[str, tuple[str, str]] = {
    "SUN": ("Sun", "الأحد"),
    "MON": ("Mon", "الاثنين"),
    "TUE": ("Tue", "الثلاثاء"),
    "WED": ("Wed", "الأربعاء"),
    "THU": ("Thu", "الخميس"),
    "FRI": ("Fri", "الجمعة"),
    "SAT": ("Sat", "السبت"),
}
_CREDITS = {
    "zero": "ساعات",
    "one": "ساعة واحدة",
    "two": "ساعتان",
    "few": "ساعات",
    "many": "ساعة",
    "other": "ساعة",
}
_CAMPUS_DAYS = {
    "zero": "أيام حضور",
    "one": "يوم حضور واحد",
    "two": "يوما حضور",
    "few": "أيام حضور",
    "many": "يوم حضور",
    "other": "يوم حضور",
}
_TERMS = {
    "zero": "فصول",
    "one": "فصل واحد",
    "two": "فصلين",
    "few": "فصول",
    "many": "فصلًا",
    "other": "فصل",
}


def _count(n: int, english: tuple[str, str], arabic: Mapping[str, str], language: str) -> str:
    if language == "ar":
        return arabic_count(n, dict(arabic))
    return f"{n} {english[0] if n == 1 else english[1]}"


def credits_text(n: int, language: str) -> str:
    return _count(n, ("hour", "hours"), _CREDITS, language)


def campus_days_text(n: int, language: str) -> str:
    return _count(n, ("day on campus", "days on campus"), _CAMPUS_DAYS, language)


def sooner_text(n: int, language: str) -> str:
    """How many terms earlier. «ب» joins a word and takes a line before a numeral."""
    counted = _count(n, ("term", "terms"), _TERMS, language)
    if language == "ar":
        return f"أبكر ب{counted}" if n <= 2 else f"أبكر بـ{counted}"
    return f"{counted} sooner"


def strings(language: str) -> dict[str, str]:
    """Every page string without placeholders, in ``language``, for templates."""
    return {key: _pick(pair, language) for key, pair in STRINGS.items() if "{" not in pair[0]}


def text(key: str, language: str, **params: object) -> SafeString:
    """One page string, with its placeholders filled and escaped."""
    return _render(_pick(STRINGS[key], language), params)


def plain(key: str, language: str, **params: object) -> str:
    """One page string as plain text, for places markup cannot go."""
    return _pick(STRINGS[key], language).format(**{k: str(v) for k, v in params.items()})


def who(department: bool, language: str) -> dict[str, str]:
    """What fills «{who}», and «{Who}» where the name opens a sentence."""
    name = _pick(WHO[department], language)
    return {"who": name, "Who": name[0].upper() + name[1:]}


def step_label(position: int, language: str, *, department: bool) -> str:
    return _pick(STEPS[position], language).format(**who(department, language))


def outcome(changes: Sequence[TimetableRequestChange]) -> str:
    """What the student was told: ALL, SOME or NONE of the changes made."""
    done = sum(1 for change in changes if change.told_answer == Answer.DONE)
    return "NONE" if not done else "ALL" if done == len(changes) else "SOME"


def headline(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    language: str,
    *,
    department: bool,
) -> str:
    """Where the request stands, in plain words. Plain text: it is a heading, a title and a
    line of the planner's own page. ``department`` says that the department has it
    (`timetable_request_staff.with_department`)."""
    if case.status != S.FINISHED:
        words = _pick(STATUS.get(case.status, (case.status, case.status)), language)
        return words.format(**who(department, language))
    done = sum(1 for change in changes if change.told_answer == Answer.DONE)
    how = outcome(changes)
    one, several = OUTCOME[how]
    single = (done if how == "SOME" else len(changes)) == 1
    return _pick(one if single else several, language).format(done=done, all=len(changes))


def explained(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    language: str,
    *,
    department: bool,
    can_send: bool,
) -> str:
    """What happens next, in plain text. ``can_send`` says that another timetable could be sent
    now, which is told where nothing more will come of this one."""
    over = case.status == S.WITHDRAWN
    pair = EXPLAINED.get(case.status, ("", ""))
    if case.status == S.CLOSED:
        over = case.close_reason == TimetableRequest.CloseReason.CONFIRMED
        pair = EXPLAINED_CLOSED.get(case.close_reason, ("", ""))
    elif case.status == S.FINISHED and outcome(changes) == "NONE":
        over, pair = True, EXPLAINED_NONE_DONE
    said = _pick(pair, language).format(**who(department, language))
    return f"{said} {_pick(SEND_ANOTHER, language)}" if over and can_send else said


def kind_label(kind: str, language: str) -> str:
    return _pick(KIND[kind], language)


def answer_label(change: TimetableRequestChange, language: str) -> str:
    """What the student was told of one change, or that they are still waiting."""
    if change.told_answer == Answer.DONE:
        return _pick(DONE[change.kind], language)
    if change.told_answer == Answer.NOT_POSSIBLE:
        return _pick(NOT_POSSIBLE, language)
    return _pick(STRINGS["waiting"], language)


def reason_label(code: str, language: str) -> str:
    return _pick(REASON[code], language) if code in REASON else ""


def times_html(meetings: Iterable[Mapping[str, object]], language: str) -> SafeString:
    """When a section meets, the days of one hour together: "Mon, Wed 10:30–11:45 · Thu
    10:45–12:25". A line may end between two hours, never inside one. The words that
    plan-week.js gives a class time (`when`), for a page that comes from the server."""
    days = list(SHORT_DAY)
    in_order = sorted(
        meetings,
        key=lambda m: (days.index(str(m["day"])) if m["day"] in SHORT_DAY else 7, str(m["start"])),
    )
    hours: dict[tuple[str, str, bool], list[str]] = {}
    for m in in_order:
        day = str(m["day"])
        key = (str(m["start"]), str(m["end"]), bool(m.get("online")))
        hours.setdefault(key, []).append(_pick(SHORT_DAY.get(day, (day, day)), language))
    comma, online = (_pick(STRINGS[key], language) for key in ("list_separator", "online"))
    return format_html_join(
        " · ",
        '<span class="wk-nb">{} {}{}</span>',
        (
            (comma.join(names), bdi(f"{start}–{end}"), f" ({online})" if away else "")
            for (start, end, away), names in hours.items()
        ),
    ) or format_html("{}", _pick(STRINGS["no_times"], language))


def term_text(academic_year: object, term: object, language: str) -> SafeString:
    return text("for_term", language, term=term, year=bdi(academic_year))


def notice(code: str, language: str, *, reference: str, department: bool) -> SafeString:
    return _render(
        _pick(NOTICE[code], language),
        {"reference": bdi(reference), **who(department, language)},
    )


def refusal(
    code: str,
    language: str,
    *,
    retry_after: int = 0,
    course: str = "",
    reference: str = "",
    department: bool = False,
    can_send: bool = False,
) -> SafeString:
    """The sentence for a refusal code, its numbers taken from the service's own limits.

    A request's own page says who has it and whether another timetable could be sent. The
    refusals of one that was not made name neither."""
    pair = REFUSAL.get(code)
    if pair is None:
        return format_html("{} {}", _pick(UNKNOWN_REFUSAL, language), bdi(f"({code})"))
    params: dict[str, object] = {}
    if "{wait}" in pair[0]:
        params["wait"] = shared.wait_text(retry_after, language)
    if "{course}" in pair[0]:
        params["course"] = bdi(course)
    if "{reference}" in pair[0]:
        params["reference"] = bdi(reference)
    if "{days}" in pair[0]:
        params["days"] = shared.count_text(
            int(settings.TIMETABLE_REQUESTS_REOPEN_DAYS), "day", language
        )
    if "{max}" in pair[0]:
        limit = (
            requests.MAX_FOLLOW_UPS
            if code == "TOO_MANY_FOLLOW_UPS"
            else requests.STUDENT_TEXT_MAX_CHARS
        )
        params["max"] = bdi(limit)
    if "{Who}" in pair[0]:
        params |= who(department, language)
    said = _render(_pick(pair, language), params)
    if can_send and code == "REOPEN_WINDOW_PASSED":
        return format_html("{} {}", said, _pick(SEND_ANOTHER, language))
    return said


#: What keeps a code left to right in plain text, where a page has <bdi>.
_ISOLATE, _END_ISOLATE = chr(0x2066), chr(0x2069)


def refusal_text(code: str, language: str, **params: object) -> str:
    """`refusal` as plain text, for the planner's own page, which writes no markup."""
    sentence = str(refusal(code, language, **params))  # type: ignore[arg-type]
    sentence = re.sub(r"<bdi[^>]*>", _ISOLATE, sentence).replace("</bdi>", _END_ISOLATE)
    return html.unescape(sentence)
