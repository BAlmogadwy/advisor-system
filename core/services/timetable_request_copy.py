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
when there is none, or when they have not begun.

A NAME is written in one place, beside "Who has it", and only while the request is with that
person: the advisor the student has today, by the college's own list. What is past says "your
advisor" or "the department".
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from django.conf import settings
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
from core.services import registration_day
from core.services import timetable_feedback_copy as shared
from core.services import timetable_request as requests
from core.services.student_home_cards import arabic_count
from core.services.timetable_request_where import Stand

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
    "and": (" and ", " و"),
    # Who has it. In English as a line of its own and after "is"; in Arabic one form does both.
    "facts": ("Where the request stands", "حالة الطلب"),
    "fact_who": ("Who has it", "أين الطلب الآن؟"),
    "fact_next": ("What comes next", "الخطوة التالية"),
    "fact_dates": ("Dates", "المواعيد"),
    "department_named": ("the department of {name}", "قسم {name}"),
    "department_named_first": ("The department of {name}", "قسم {name}"),
    "has_advisor_named": ("{name}, your academic advisor", "لدى {name}، مرشدك الأكاديمي"),
    "has_advisor": ("Your academic advisor", "لدى مرشدك الأكاديمي"),
    "has_department": ("{Department}", "لدى {Department}"),
    "has_you": ("You", "لديك"),
    "has_nobody": ("Nobody", "انتهى العمل عليه"),
    "with_advisor_named": ("with {name}, your academic advisor", "لدى {name}، مرشدك الأكاديمي"),
    "with_advisor": ("with your academic advisor", "لدى مرشدك الأكاديمي"),
    "with_department": ("with {department}", "لدى {department}"),
    "with_you": ("with you", "لديك"),
    # Since when, and how far they are.
    "since_unopened": ("Not opened yet.", "لم يُفتح بعد."),
    "since_opened": ("Opened on {day}.", "فُتح يوم {day}."),
    "since_unopened_again": ("Not opened since then.", "لم يُفتح بعد ذلك."),
    "since_opened_again": ("Opened since then, on {day}.", "وفُتح بعد ذلك يوم {day}."),
    "since_working": ("Working on it since {day}.", "العمل عليه جارٍ منذ يوم {day}."),
    "since_correcting": (
        "The answers were opened again on {day} to correct them.",
        "يجري تصحيح الردود منذ يوم {day}.",
    ),
    "since_passed_on": (
        "Your advisor passed it to them on {day}.",
        "أحاله مرشدك إلى القسم يوم {day}.",
    ),
    # The same, by an advisor the student no longer has.
    "since_with_them": ("It was passed to them on {day}.", "أُحيل إلى القسم يوم {day}."),
    "since_given_back": (
        "The department gave it back to your advisor on {day}.",
        "أعاده القسم إلى مرشدك يوم {day}.",
    ),
    "since_replied": ("You answered the question on {day}.", "وصل ردك على السؤال يوم {day}."),
    "since_sent_back": (
        "You said on {day} that something is not right.",
        "أُعيد للمراجعة بطلب منك يوم {day}.",
    ),
    "since_asked": ("A question was asked on {day}.", "وصلك سؤال يوم {day}."),
    "since_answered": ("The answer came on {day}.", "وصل الرد يوم {day}."),
    "since_settled": ("It was answered on {day}.", "وصل الرد يوم {day}."),
    # What comes next
    "next_checked": (
        "Each change is checked, and made in the university portal where it is possible. The"
        " answer appears here and on your home page.",
        "يُراجَع كل تغيير، ويُجرى الممكن منها في بوابة الجامعة، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
    ),
    "next_not_yet": ("Your registration has not changed yet.", "لم يتغيّر تسجيلك بعد."),
    "next_department": (
        "The department decides what can be done. The answer appears here and on your home page.",
        "يقرر القسم ما يمكن إجراؤه، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
    ),
    "next_goes_on": (
        "{Who} goes on with it. The answer appears here and on your home page.",
        "يتابع {Who} العمل على الطلب، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
    ),
    "next_again": (
        "{Who} looks at it again. The answer appears here and on your home page.",
        "يراجعه {Who} من جديد، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
    ),
    "next_together": (
        "The answers to all the changes come together, when the work is finished.",
        "تصل الردود على كل التغييرات معًا عند انتهاء العمل.",
    ),
    "next_earlier": (
        "Until the new answers are ready, you see the earlier ones.",
        "تبقى الردود السابقة معروضة هنا حتى تصدر الردود الجديدة.",
    ),
    "next_answer_it": (
        "Please answer it below. Then {who} goes on with the work.",
        "يُرجى الرد عليه أدناه، ثم يتابع {who} العمل على الطلب.",
    ),
    "next_check": (
        "Please check your timetable in the university portal, then say below whether it is right.",
        "يُرجى التحقق من جدولك في بوابة الجامعة، ثم تأكيد النتيجة أدناه.",
    ),
    "next_reasons": ("The reason is beside each change.", "السبب موضح بجانب كل تغيير."),
    "next_report": (
        "If something is not right, you can say so below.",
        "وإذا وُجد خطأ فيمكن الإبلاغ عنه أدناه.",
    ),
    "next_confirm": (
        "If your timetable in the university portal is right, please say so below.",
        "إذا كان جدولك في بوابة الجامعة صحيحًا فيُرجى تأكيد ذلك أدناه.",
    ),
    "next_department_too": (
        "{Department} can answer it too.",
        "ويمكن أن يرد عليه {Department} أيضًا.",
    ),
    # Until when
    "by_late": (
        "If there is no answer before {day}, the request is listed as late.",
        "إذا لم يصدر الرد قبل يوم {day} فسيُدرج الطلب ضمن الطلبات المتأخرة.",
    ),
    "by_late_department": (
        "If there is no answer before {day}, the request is listed as late, and {department}"
        " can answer it too.",
        "إذا لم يصدر الرد قبل يوم {day} فسيُدرج الطلب ضمن الطلبات المتأخرة، ويمكن أن يرد عليه"
        " {department} أيضًا.",
    ),
    "by_late_since": (
        "It has been listed as late since {day}.",
        "الطلب مدرج ضمن الطلبات المتأخرة منذ يوم {day}.",
    ),
    "by_write": ("You can write a message below.", "يمكنك كتابة رسالة أدناه."),
    "by_you": ("The work waits for your answer.", "العمل على الطلب متوقف حتى يصل ردك."),
    "by_report": (
        "A problem can be reported until {day}.",
        "يمكن الإبلاغ عن أي خطأ حتى يوم {day}.",
    ),
    "last_day": (
        "The last day to change registration is {day}.",
        "آخر يوم للحذف والإضافة هو {day}.",
    ),
    "last_day_over": (
        "The last day to change registration was {day}.",
        "كان آخر يوم للحذف والإضافة {day}.",
    ),
    "last_day_unknown": (
        "The last day to change registration is not on this site yet. The university announces it.",
        "لم يُدرج آخر يوم للحذف والإضافة هنا بعد، وتعلنه الجامعة.",
    ),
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
    "same_time": (
        "{course} and {other} meet at the same time on {days}.",
        "{course} و{other} في الوقت نفسه: {days}.",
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
    "check_yes": ("It is right", "ظهرت في جدولي"),
    "check_label": ("What is not right?", "ما الخطأ؟"),
    "check_no": ("Still a problem", "لا تزال هناك مشكلة"),
    "none_title": ("Is the answer clear?", "هل الرد واضح؟"),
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
    # All of the student's requests
    "all_requests": ("All my requests", "كل طلباتي"),
    "mine_intro": (
        "The timetables you sent, the newest first.",
        "الجداول التي أرسلتها، والأحدث أولًا.",
    ),
    "mine_none_title": ("Nothing sent yet", "لم يُرسل شيء بعد"),
    "mine_none": (
        "Build a timetable, then send it to {who}. What happens to it appears here.",
        "يمكن بناء جدول ثم إرساله إلى {who}، وتظهر هنا مراحل الطلب والرد عليه.",
    ),
    "mine_none_closed": (
        "What happens to a timetable you send appears here.",
        "تظهر هنا مراحل أي جدول يُرسل والرد عليه.",
    ),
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
    # It waits on somebody else: who has it, and how far they are.
    "banner_open_title": ("Your timetable request", "طلب جدولك"),
    "banner_open_body": ("Request {reference} is {place}.", "الطلب {reference} الآن {place}."),
    "back_home": shared.STRINGS["back_home"],
    "unavailable_title": ("This request is not available", "هذا الطلب غير متاح"),
    "unavailable_body": (
        "Timetable requests are not open at the moment.",
        "طلبات الجداول غير متاحة في الوقت الحالي.",
    ),
}

#: Where the request stands, as a heading. While staff have it, whether they have begun; once
#: it is answered, what came of it (`headline`).
WAITING_FOR = ("Waiting for {who}", "بانتظار {who}")
ON_IT = ("{Who} is on it", "يعمل {Who} على طلبك")
STATUS: Mapping[str, tuple[str, str]] = {
    S.NEEDS_INFORMATION: ("There is a question for you", "هناك سؤال بانتظار ردك"),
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

#: What is said of a request that is over. Of any other the three facts are told
#: (`timetable_request_facts`).
EXPLAINED_WITHDRAWN = ("Your registration was not changed.", "لم يتغيّر تسجيلك.")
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
#: The same in one word, where the course and its sections stand beside it.
KIND_WORD: Mapping[str, tuple[str, str]] = {
    **KIND,
    Kind.CHANGE: ("Change", "تغيير"),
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
    "REGISTRATION_OVER": (
        "The last day to change registration was {day}, so timetables can no longer be sent.",
        "كان آخر يوم للحذف والإضافة {day}، فلم يعد بالإمكان إرسال الجداول.",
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


#: An hour gate of the study plan, "90(HOURS)".
_HOUR_GATE = re.compile(r"(\d+)\(HOURS\)")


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


def render_pair(pair: tuple[str, str], language: str, **params: object) -> SafeString:
    """The same of a pair that another page keeps itself."""
    return _render(_pick(pair, language), params)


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


def outcome_text(changes: Sequence[TimetableRequestChange], language: str) -> str:
    """The same as a heading: "1 of 2 changes was made"."""
    done = sum(1 for change in changes if change.told_answer == Answer.DONE)
    how = outcome(changes)
    one, several = OUTCOME[how]
    single = (done if how == "SOME" else len(changes)) == 1
    return _pick(one if single else several, language).format(done=done, all=len(changes))


def headline(
    case: TimetableRequest,
    changes: Sequence[TimetableRequestChange],
    language: str,
    *,
    stand: Stand,
) -> str:
    """Where the request stands, in plain words. Plain text: it is a heading, a title and a
    line of the planner's own page. ``stand`` says who has it and whether they have begun
    (`timetable_request_where`)."""
    if case.status != S.FINISHED:
        pair = STATUS.get(case.status) or (ON_IT if stand.begun else WAITING_FOR)
        return _pick(pair, language).format(**who(stand.department, language))
    return outcome_text(changes, language)


def explained(case: TimetableRequest, language: str, *, can_send: bool) -> str:
    """What is said of a request that is over, in plain text; '' of any other. ``can_send``
    says that another timetable could be sent now, which is told where none has been."""
    if case.status == S.WITHDRAWN:
        said = _pick(EXPLAINED_WITHDRAWN, language)
    else:
        said = _pick(EXPLAINED_CLOSED.get(case.close_reason, ("", "")), language)
    replaced = case.close_reason == TimetableRequest.CloseReason.REPLACED
    return f"{said} {_pick(SEND_ANOTHER, language)}" if said and can_send and not replaced else said


def name_html(name: object) -> SafeString:
    """A name inside a sentence: apart from it, and in the direction it is written in."""
    return format_html("<bdi>{}</bdi>", name)


#: The codes of the days in the order of `date.weekday`.
_WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


def day_html(day: date, language: str) -> SafeString:
    """A day by its name and its date: "Wednesday 2026-12-30"."""
    name = shared.day_label(_WEEKDAYS[day.weekday()], language)
    return format_html("{} {}", name, date_html(day.isoformat()))


def last_day_text(day: date | None, language: str) -> SafeString:
    """Until when registration can be changed: a day to come, one that is over, or that none is
    on file."""
    if day is None:
        return text("last_day_unknown", language)
    key = "last_day_over" if registration_day.is_over(day) else "last_day"
    return text(key, language, day=day_html(day, language))


def kind_label(kind: str, language: str) -> str:
    return _pick(KIND[kind], language)


def kind_word(kind: str, language: str) -> str:
    return _pick(KIND_WORD[kind], language)


def answer_label(change: TimetableRequestChange, language: str) -> str:
    """What the student was told of one change, or that they are still waiting."""
    if change.told_answer == Answer.DONE:
        return _pick(DONE[change.kind], language)
    if change.told_answer == Answer.NOT_POSSIBLE:
        return _pick(NOT_POSSIBLE, language)
    return _pick(STRINGS["waiting"], language)


def reason_label(code: str, language: str) -> str:
    return _pick(REASON[code], language) if code in REASON else ""


def listed(items: Iterable[object], language: str, *, last: str = "") -> SafeString:
    """``items`` one after the other, each isolated; ``last`` goes before the last one."""
    shown = [item if isinstance(item, SafeString) else bdi(item) for item in items]
    comma = _pick(STRINGS["list_separator"], language)
    if last and len(shown) > 1:
        return format_html("{}{}{}", listed(shown[:-1], language), last, shown[-1])
    return format_html_join(comma, "{}", ((item,) for item in shown))


def days_listed(days: Iterable[str], language: str) -> SafeString:
    """ "Monday and Wednesday", of the days' codes."""
    return listed(
        [format_html("{}", shared.day_label(day, language)) for day in days],
        language,
        last=_pick(STRINGS["and"], language),
    )


def still_to_pass(items: Iterable[str], language: str) -> SafeString:
    """Courses that are not passed yet, and hours, which a plan writes "90(HOURS)"."""
    gates = ((item, _HOUR_GATE.fullmatch(item)) for item in items)
    return listed(
        [
            bdi(item) if gate is None else format_html("{}", credits_text(int(gate[1]), language))
            for item, gate in gates
        ],
        language,
        last=_pick(STRINGS["and"], language),
    )


def _hours(
    meetings: Iterable[Mapping[str, object]], language: str
) -> list[tuple[str, str, str, str]]:
    """When a section meets, the days of one hour together: each with the names of its days, its
    two times, and what is said of an online one."""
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
    return [
        (comma.join(names), start, end, f" ({online})" if away else "")
        for (start, end, away), names in hours.items()
    ]


def times_html(meetings: Iterable[Mapping[str, object]], language: str) -> SafeString:
    """When a section meets: "Mon, Wed 10:30–11:45 · Thu 10:45–12:25". A line may end between two
    hours, never inside one. The words that plan-week.js gives a class time (`when`), for a page
    that comes from the server."""
    return format_html_join(
        " · ",
        '<span class="wk-nb">{} {}{}</span>',
        (
            (names, bdi(f"{start}–{end}"), away)
            for names, start, end, away in _hours(meetings, language)
        ),
    ) or format_html("{}", _pick(STRINGS["no_times"], language))


def times_text(meetings: Iterable[Mapping[str, object]], language: str) -> str:
    """The same inside a message a student writes. In plain Arabic nothing keeps "10:30–11:45" in
    its order, so words stand between the two times."""
    between = "{} من {} إلى {}{}" if language == "ar" else "{} {}–{}{}"
    return " · ".join(between.format(*hours) for hours in _hours(meetings, language))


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
    if "{day}" in pair[0]:
        last_day = registration_day.of_planned_term()
        if last_day is None:
            # Taken away in the same moment.
            return refusal("NOT_ACCEPTING", language)
        params["day"] = day_html(last_day, language)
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
