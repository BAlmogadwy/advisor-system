"""Every word staff read about timetable requests, in English and Arabic.

One closed vocabulary, like the student's (`timetable_request_copy`), in the staff glossary of
`timetable_feedback_staff_copy`: «المرشد»، «الطالب»، «القسم»، «الشعبة», buttons and labels as
verbal nouns, and «يُرجى» with a verbal noun instead of a command. A note for colleagues is a
«تعليق»; what a student writes is a «رسالة».
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
from core.services import timetable_feedback_copy as shared
from core.services import timetable_feedback_staff_copy as feedback_words
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services import timetable_request_staff as service

S = TimetableRequest.Status
Answer = TimetableRequestChange.Answer
Reason = TimetableRequestChange.Reason

bdi = shared.bdi
times_html = copy.times_html
_pick = shared._pick
_render = shared._render

STRINGS: Mapping[str, tuple[str, str]] = {
    # The list
    "nav": ("Timetable requests", "طلبات الجداول"),
    "list_title": ("Timetable requests", "طلبات الجداول"),
    "list_intro": (
        "Timetables students would like. Make the changes in the university portal, then answer"
        " each one here for the student to read.",
        "جداول يطلبها الطلاب. تُجرى التغييرات في بوابة الجامعة ويُسجَّل الرد على كل تغيير هنا،"
        " فيظهر للطالب.",
    ),
    "list_intro_reader": (
        "Timetables students would like. Your roles let you read the requests, not answer them.",
        "جداول يطلبها الطلاب. أدوارك تتيح لك الاطلاع على الطلبات دون الرد عليها.",
    ),
    "tabs_label": ("Groups of requests", "مجموعات الطلبات"),
    "tab_action": ("Waiting on you", "بانتظار إجرائك"),
    "tab_others": ("Waiting for others", "بانتظار غيرك"),
    "tab_open": ("Not finished", "غير المنتهية"),
    "tab_finished": ("Finished", "المنتهية"),
    "tab_all": ("All", "الكل"),
    "filter_search": ("Name, student ID or request number", "الاسم أو الرقم الجامعي أو رقم الطلب"),
    "filter_placeholder": ("Name or number", "الاسم أو الرقم"),
    "filter_final": ("Only students in their final term", "الطلاب في فصلهم الأخير فقط"),
    "filter_apply": ("Search", "بحث"),
    "filter_clear": ("Show all again", "عرض الكل من جديد"),
    "col_student": ("Student", "الطالب"),
    "col_changes": ("Changes they ask for", "التغييرات المطلوبة"),
    "col_hours": ("Hours", "الساعات"),
    # Between the hours registered and the hours asked for, where an arrow is drawn.
    "hours_to": ("to", "إلى"),
    "col_checks": ("Checks", "الفحص"),
    "col_answer": ("Answer", "الرد"),
    # Of open and finished requests together.
    "col_result": ("Result", "النتيجة"),
    "col_sent": ("Sent", "تاريخ الإرسال"),
    "col_status": ("Status", "الحالة"),
    "all_clear": ("All clear", "لا مشكلات"),
    "all_marked": ("Marked, not finished yet", "سُجّل الرد ولم يُنهَ الطلب بعد"),
    "and_more": ("and {count} more", "و{count} غيرها"),
    "done_of": ("{done} of {all} done", "تم {done} من {all}"),
    "final_term": ("Final term", "الفصل الأخير"),
    "sent_back": ("Sent back by the student", "أعاده الطالب"),
    "wrote": ("The student wrote", "كتب الطالب"),
    "unrouted": ("Their advisor has no account", "لا حساب لمرشده"),
    "handled_by": ("by {name}", "بواسطة {name}"),
    "list_foot": (
        "Requests a student sent back come first, then the oldest. The checks run again each"
        " time this page is opened.",
        "تظهر أولًا الطلبات التي أعادها الطلاب، ثم الأقدم فالأحدث. ويُعاد الفحص عند كل فتح"
        " لهذه الصفحة.",
    ),
    "empty_action": ("No request is waiting on you.", "لا طلبات بانتظار إجرائك."),
    "empty_others": ("No request is waiting for others.", "لا طلبات بانتظار غيرك."),
    "empty_open": ("Every request is finished.", "لا توجد طلبات غير منتهية."),
    "empty_finished": ("No request is finished yet.", "لا توجد طلبات منتهية بعد."),
    "empty_all": ("No request has been sent yet.", "لم يُرسل أي طلب بعد."),
    "empty_filtered": ("No request matches this search.", "لا يوجد طلب يطابق هذا البحث."),
    "empty_NO_ADVISOR_ID": (
        "Your account has no advisor id, so no student's request can reach you. Please contact"
        " the system administrator.",
        "لا يحمل حسابك معرّف مرشد، لذا لا تصل إليك طلبات الطلاب. يُرجى التواصل مع مدير النظام.",
    ),
    "empty_NO_DEPARTMENTS": (
        "No programmes are set on your account, so no request can reach you. Please contact the"
        " system administrator.",
        "لم تُحدَّد أي برامج لحسابك، لذا لا يصل إليك أي طلب. يُرجى التواصل مع مدير النظام.",
    ),
    "pages_label": ("Pages", "الصفحات"),
    "page_of": ("Page {page} of {pages}", "الصفحة {page} من {pages}"),
    "page_previous": ("Previous page", "الصفحة السابقة"),
    "page_next": ("Next page", "الصفحة التالية"),
    # One request
    "kicker": ("Request {reference}", "الطلب {reference}"),
    "page_title": ("Timetable request {reference}", "طلب الجدول {reference}"),
    "facts_line": ("{id} · {programme} · sent {date}", "{id} · {programme} · أُرسل في {date}"),
    "back": ("Timetable requests", "طلبات الجداول"),
    "unknown_student": ("Student record unavailable", "سجل الطالب غير متاح"),
    "other_term": (
        "This request is about term {term}, {year}, which is no longer the term being planned.",
        "يخص هذا الطلب الفصل {term}، {year}، ولم يعد هو الفصل الجاري التخطيط له.",
    ),
    # Of one that somebody else has. What it asks for is then no instruction to the reader.
    "with_department": (
        "The department has this request now. They answer the student or give it back to you."
        " You can still answer it here yourself.",
        "الطلب لدى القسم الآن، وهو يرد على الطالب أو يعيد الطلب إليك. ويمكن الرد على الطالب"
        " من هنا أيضًا.",
    ),
    # The same, of one it was never passed: there is nothing to give back.
    "department_took_up": (
        "The department has taken up this request. You can still answer it here yourself.",
        "تولى القسم هذا الطلب، ويمكن الرد على الطالب من هنا أيضًا.",
    ),
    "with_advisor": (
        "The student's advisor has this request. You can still answer it here yourself.",
        "الطلب لدى مرشد الطالب، ويمكن الرد على الطالب من هنا أيضًا.",
    ),
    # What was written since the reader's side last did its part
    "first_title": ("Read this first", "للاطلاع أولًا"),
    "first_sent_back": (
        "The earlier answers are still marked below. Please change what is different, then"
        " finish again.",
        "الردود السابقة لا تزال مسجّلة أدناه. يُرجى تعديل ما تغيّر منها، ثم الإنهاء من جديد.",
    ),
    "all_messages": ("All messages", "كل الرسائل"),
    "work_title": (
        "Make these changes in the university portal",
        "التغييرات المطلوبة في بوابة الجامعة",
    ),
    "answers_title": ("The changes and the answers", "التغييرات والردود عليها"),
    "copy_list": ("Copy the list", "نسخ القائمة"),
    "copied": ("Copied", "نُسخت"),
    "answer_for": ("Answer for {course}", "الرد على {course}"),
    "done": ("Done", "تم"),
    "not_possible": ("Not possible", "تعذّر"),
    "not_marked": ("Not answered yet", "لم يُسجَّل الرد بعد"),
    "why": ("Why?", "السبب"),
    "why_choose": ("Choose a reason", "اختيار السبب"),
    "why_hint": ("The student sees this reason.", "يظهر هذا السبب للطالب."),
    "already": (
        "The registration on file already shows it",
        "يظهر بالفعل في التسجيل المحفوظ هنا",
    ),
    "already_dropped": (
        "It is no longer in the registration on file",
        "لم يعد ضمن التسجيل المحفوظ هنا",
    ),
    "as_expected": ("As in the expected timetable", "كما في الجدول المتوقع"),
    "expected_in": ("The expected timetable has {section}", "الشعبة في الجدول المتوقع: {section}"),
    "nothing_registered": (
        "The student has only an expected timetable, so every course is one to register.",
        "ليس للطالب إلا جدول متوقع، لذا فكل مقرر هنا مطلوب تسجيله.",
    ),
    # One field for two buttons, or for the last one alone.
    "message_label": ("A question or a message for the student", "سؤال أو رسالة إلى الطالب"),
    "message_needed": (
        "Needed to ask a question. Optional when you finish.",
        "مطلوبة للسؤال، واختيارية عند الإنهاء.",
    ),
    "message_only_label": ("A message for the student", "رسالة إلى الطالب"),
    "optional": ("optional", "اختيارية"),
    "message_placeholder": (
        "For example, what they can do instead",
        "مثل: ما يمكن فعله بدلًا من ذلك",
    ),
    "language_hint": (
        "The student uses the site in {name}.",
        "لغة الموقع لدى الطالب: {name}.",
    ),
    # For the department, about a request that is an advisor's.
    "reply_to_advisor": (
        "The advisor gets the reply to a question.",
        "يصل رد الطالب على السؤال إلى المرشد.",
    ),
    "count_some": (
        "{n} of {all} answered. Answer each change to finish.",
        "سُجّل الرد على {n} من {all}. يلزم الرد على كل تغيير للإنهاء.",
    ),
    "count_reason": (
        "Please choose why {course} is not possible.",
        "يُرجى اختيار سبب تعذّر {course}.",
    ),
    "count_all": (
        "Every change is answered. The student is told when you finish.",
        "سُجّل الرد على كل التغييرات، ويُبلَّغ الطالب عند الإنهاء.",
    ),
    "save": ("Save", "حفظ"),
    "saved": ("Saved", "حُفظ"),
    "saving": ("Saving…", "جارٍ الحفظ…"),
    "not_saved": (
        "Not saved yet. It is saved when you finish.",
        "لم يُحفظ بعد، ويُحفظ عند الإنهاء.",
    ),
    "not_here": (
        "This can no longer be saved from here. Please copy what you wrote, then open the request"
        " again.",
        "لم يعد بالإمكان الحفظ من هذه الصفحة. يُرجى نسخ ما كُتب، ثم فتح الطلب من جديد.",
    ),
    "show_now": ("Show it as it is now", "عرض الطلب كما هو الآن"),
    "clear_mark": ("Press again to take the answer off", "الضغط مرة أخرى يزيل الرد"),
    "ask": ("Ask the student first", "سؤال الطالب أولًا"),
    "finish": ("Finish and tell the student", "إنهاء وإبلاغ الطالب"),
    "forward_title": ("Pass it to the department", "إحالة الطلب إلى القسم"),
    "forward_help": (
        "For what only the department can do, such as opening a full section. The department"
        " then answers the student or gives the request back to you.",
        "لما لا يستطيعه إلا القسم، مثل فتح شعبة ممتلئة. ثم يرد القسم على الطالب أو يعيد"
        " الطلب إليك.",
    ),
    "forward_label": (
        "What should the department do? (staff only)",
        "ما المطلوب من القسم؟ (للموظفين فقط)",
    ),
    "forward": ("Pass to the department", "إحالة إلى القسم"),
    "give_back_title": ("Give it back to the advisor", "إعادة الطلب إلى المرشد"),
    "give_back_label": (
        "What was done, or decided? (staff only)",
        "ما الذي تم أو تقرر؟ (للموظفين فقط)",
    ),
    "give_back": ("Give back to the advisor", "إعادة إلى المرشد"),
    "change": ("Change the answers", "تعديل الردود"),
    "change_help": (
        "Until the student closes the request, the answers can still be corrected.",
        "يمكن تصحيح الردود ما لم يُغلق الطالب الطلب.",
    ),
    "text_hint": ("At most {max} characters.", "الحد الأقصى لعدد الأحرف: {max}."),
    "next": ("Open the next request", "فتح الطلب التالي"),
    "none_next": ("No other request is waiting on you.", "لا طلب آخر بانتظار إجرائك."),
    # The checks
    "checks_title": ("Checked for you just now", "نتيجة الفحص الآن"),
    "check_prerequisites": (
        "Every prerequisite of {courses} is passed",
        "اجتاز الطالب كل المتطلبات السابقة لما يلي: {courses}",
    ),
    # A later term is planned while this one is still being studied.
    "check_this_term": (
        "{course} needs {others}, expected by the end of the current term",
        "يتطلب {course} اجتياز {others}، ويُتوقع ذلك بنهاية الفصل الحالي",
    ),
    "check_clash": (
        "No two classes clash in the week with these changes",
        "لا تعارض بين المحاضرات في الأسبوع بعد هذه التغييرات",
    ),
    "check_hours": ("{hours}, within the limit of {limit}", "{hours}، ضمن الحد الأعلى وهو {limit}"),
    "check_hours_over": (
        "{hours}. The limit is {limit}, and {now} are registered already",
        "{hours}. الحد الأعلى {limit}، والمسجّل الآن {now}",
    ),
    "check_hours_summer": (
        "{hours}. No limit is set here for a summer term",
        "{hours}. لا حد محدد هنا للفصل الصيفي",
    ),
    "check_sections": (
        "The sections asked for have the times the student chose",
        "الشعب المطلوبة بالمواعيد نفسها التي اختارها الطالب",
    ),
    "check_registration": (
        "The registration on file is as it was when this was sent",
        "التسجيل المحفوظ كما كان عند إرسال الطلب",
    ),
    "check_untimed": (
        "No times on file, so a clash cannot be seen here: {courses}",
        "تعذّر التحقق من التعارض لعدم توفر مواعيد: {courses}",
    ),
    "check_without": (
        "Checked without {courses}, marked not possible.",
        "لا يشمل الفحص ما تعذّر من التغييرات: {courses}.",
    ),
    "checks_foot": (
        "Checked against the registration this system has on file. The portal may be newer.",
        "فُحص مقابل التسجيل المحفوظ في هذا النظام، وقد تكون بوابة الجامعة أحدث.",
    ),
    # Beside them
    "messages_title": ("Messages", "الرسائل"),
    "messages_empty": ("The student wrote nothing.", "لم يكتب الطالب شيئًا."),
    "from_student": ("The student", "الطالب"),
    "internal": ("Staff only", "للموظفين فقط"),
    "week_title": ("The week they ask for", "الأسبوع المطلوب"),
    "stays": ("Stays the same: {courses}", "يبقى كما هو: {courses}"),
    "not_dropped": (
        "In the expected timetable and not asked for: {courses}",
        "في الجدول المتوقع وغير مطلوب: {courses}",
    ),
    "open_planner": ("Open the student in the planner", "فتح الطالب في المخطط"),
    "student_title": ("The student", "الطالب"),
    "fact_programme": ("Programme", "البرنامج"),
    "fact_gpa": ("GPA", "المعدل التراكمي"),
    "fact_no_gpa": ("Not yet", "لا يوجد بعد"),
    "fact_passed": ("Passed", "المجتاز"),
    "fact_passed_of": ("{done} of {total} hours", "{done} من {total} ساعة"),
    "fact_now": ("Registered now", "المسجّل الآن"),
    "fact_graduates": ("Graduates with this timetable", "التخرّج بهذا الجدول"),
    "fact_standing": ("Standing", "الوضع الأكاديمي"),
    "expected_graduate": ("Expected to graduate", "تخرج متوقع"),
    "history_title": ("History", "السجل"),
    "history_student": ("The student", "الطالب"),
    "errors_title": ("Nothing was changed", "لم يُجرَ أي تغيير"),
    "changed_by": ("Last changed by {name}, {time}.", "آخر تغيير: {name}، {time}."),
    "unsent_title": copy.STRINGS["unsent_title"],
    "unsent_help": copy.STRINGS["unsent_help"],
    "list_separator": (", ", "، "),
    "and": (" and ", " و"),
    "unavailable_title": ("Timetable requests are not available", "طلبات الجداول غير متاحة"),
    "unavailable_body": (
        "This page is not available. Timetable requests may be switched off.",
        "هذه الصفحة غير متاحة، وربما أُوقفت ميزة طلبات الجداول.",
    ),
}

STATUS: Mapping[str, tuple[str, str]] = {
    S.SUBMITTED: ("New", "جديد"),
    S.IN_REVIEW: ("In progress", "قيد التنفيذ"),
    S.NEEDS_INFORMATION: ("Waiting for the student", "بانتظار الطالب"),
    S.FORWARDED: ("With the department", "لدى القسم"),
    S.FINISHED: ("Finished", "منتهٍ"),
    S.CLOSED: ("Closed", "مغلق"),
    S.WITHDRAWN: ("Withdrawn", "مسحوب"),
}
#: Said of a request the reader is working on.
STATUS_MINE = ("You started it", "بدأت العمل عليه")

#: Why a change could not be made, as the advisor picks it.
REASON: Mapping[str, tuple[str, str]] = {
    Reason.FULL: ("The section is full", "الشعبة ممتلئة"),
    Reason.PORTAL_REFUSED: ("The portal did not accept it", "لم تقبله بوابة الجامعة"),
    Reason.LATER: ("Better in a later term", "الأنسب في فصل لاحق"),
    Reason.OTHER: ("Another reason, in the message", "سبب آخر، في الرسالة"),
}

#: What stands in the way, one sentence each.
PROBLEM: Mapping[str, tuple[str, str]] = {
    checks.PASSED_SINCE: (
        "{course} is passed already",
        "اجتاز الطالب {course} بالفعل",
    ),
    checks.SECTION_GONE: (
        "Section {section} of {course} is no longer offered",
        "الشعبة {section} من {course} لم تعد مطروحة",
    ),
    checks.SECTION_NOT_OPEN: (
        "Section {section} of {course} is not open to this student's programme now",
        "الشعبة {section} من {course} لم تعد متاحة لبرنامج الطالب",
    ),
    checks.SECTION_MOVED: (
        "{course} {section} has other times now: {times}",
        "تغيّرت مواعيد {course} {section}: {times}",
    ),
    checks.CLASH: (
        "{course} clashes with {others} on {days}",
        "يتعارض {course} مع {others}: {days}",
    ),
    checks.PREREQUISITES: (
        "{course} needs {others} passed first",
        "يتطلب {course} اجتياز {others} أولًا",
    ),
    checks.HOURS: (
        "{hours}, over the limit of {limit}",
        "{hours}، أعلى من الحد وهو {limit}",
    ),
    checks.SECTION_FULL: (
        "Section {section} of {course} is full",
        "الشعبة {section} من {course} ممتلئة",
    ),
    checks.NOT_REGISTERED_NOW: (
        "{course} is no longer in the registration on file",
        "لم يعد {course} ضمن التسجيل المحفوظ هنا",
    ),
    checks.REGISTERED_SINCE: (
        "{course} {section} was registered after this was sent",
        "سُجّل {course} {section} بعد إرسال الطلب",
    ),
    checks.OTHER_SECTION_NOW: (
        "{course} is now registered in section {section}",
        "{course} مسجّل الآن في الشعبة {section}",
    ),
}

#: The same where what the sentence would tell is itself not on file.
PROBLEM_NOT_ON_FILE: Mapping[str, tuple[str, str]] = {
    checks.SECTION_MOVED: (
        "{course} {section} has no times on file now",
        "لا تتوفر الآن مواعيد للشعبة {section} من {course}",
    ),
    checks.REGISTERED_SINCE: (
        "{course} is registered already; its section is not on file",
        "{course} مسجّل بالفعل، ولا تظهر شعبته في التسجيل المحفوظ هنا",
    ),
}

EVENT: Mapping[str, tuple[str, str]] = {
    "SUBMITTED": ("Sent by the student", "أرسله الطالب"),
    "VIEWED": ("Opened", "فُتح الطلب"),
    "ANSWERED": ("{course}: {answer}", "{course}: {answer}"),
    "STAFF_MESSAGE": ("Asked the student", "سؤال إلى الطالب"),
    "FORWARDED": ("Passed to the department", "أُحيل إلى القسم"),
    "GIVEN_BACK": ("Given back to the advisor", "أُعيد إلى المرشد"),
    "FINISHED": ("Finished, and the student was told", "انتهى الطلب وأُبلغ الطالب"),
    "CHANGED_ANSWERS": ("Opened again to change the answers", "أُعيد فتحه لتعديل الردود"),
    "STUDENT_REPLY": ("Reply from the student", "رد من الطالب"),
    "STUDENT_FOLLOWUP": ("Message from the student", "رسالة من الطالب"),
    "CONFIRMED": ("The student confirmed the answer", "أكّد الطالب الرد"),
    "REOPENED": ("Sent back by the student", "أعاده الطالب"),
    "WITHDRAWN": ("Withdrawn by the student", "سحبه الطالب"),
    "REPLACED": ("The student sent another timetable", "أرسل الطالب جدولًا آخر"),
}

#: What happened after an action, shown once.
NOTICE: Mapping[str, tuple[str, str]] = {
    "SAVED": ("Your answers are saved.", "حُفظت الردود."),
    "ASKED": ("The question was sent to the student.", "أُرسل السؤال إلى الطالب."),
    "FINISHED": ("The student was told.", "أُبلغ الطالب."),
    "FORWARDED": ("The request was passed to the department.", "أُحيل الطلب إلى القسم."),
    "GIVEN_BACK": ("The request was given back to the advisor.", "أُعيد الطلب إلى المرشد."),
    "CHANGING": (
        "The answers can be changed now. The student keeps seeing the earlier ones until you"
        " finish again.",
        "يمكن تعديل الردود الآن، ويبقى الرد السابق ظاهرًا للطالب حتى الإنهاء من جديد.",
    ),
}

REFUSAL: Mapping[str, tuple[str, str]] = {
    "CASE_NOT_FOUND": (
        "This request was not found, or it is not one you can open.",
        "لم يُعثر على هذا الطلب، أو أنه خارج نطاق صلاحياتك.",
    ),
    "CASE_CHANGED": (
        "This request changed after you opened this page, so nothing was saved. Please read it"
        " again before acting.",
        "تغيّر هذا الطلب بعد عرض الصفحة، فلم يُحفظ شيء. يُرجى مراجعته مجددًا قبل اتخاذ أي إجراء.",
    ),
    "VIEWS_ONLY": (
        "Your roles let you read this, not answer it.",
        "أدوارك تتيح لك الاطلاع على هذا الطلب دون الرد عليه.",
    ),
    "NOT_ALLOWED": (
        "This cannot be done to the request in its current status.",
        "لا يمكن تنفيذ هذا الإجراء على الطلب في وضعه الحالي.",
    ),
    "ANSWER_UNKNOWN": (
        "The answer for {course} could not be read. Please choose it again.",
        "تعذّرت قراءة الرد على {course}. يُرجى تسجيله من جديد.",
    ),
    "NOT_ALL_MARKED": (
        "{course} is not answered yet. Answer every change to finish.",
        "لم يُسجَّل الرد على {course} بعد. يلزم الرد على كل تغيير للإنهاء.",
    ),
    "REASON_REQUIRED": STRINGS["count_reason"],
    "MESSAGE_REQUIRED": (
        "Please write the reason for {course} in the message to the student.",
        "يُرجى كتابة سبب تعذّر {course} في الرسالة إلى الطالب.",
    ),
    "BODY_REQUIRED": feedback_words.REFUSAL["BODY_REQUIRED"],
    "BODY_TOO_LONG": feedback_words.REFUSAL["BODY_TOO_LONG"],
    "BODY_INVALID": feedback_words.REFUSAL["BODY_INVALID"],
}

#: What is missing where nothing was written, by the button pressed.
BODY_REQUIRED: Mapping[str, tuple[str, str]] = {
    "ask": (
        "Please write your question to the student first.",
        "يُرجى كتابة السؤال إلى الطالب أولًا.",
    ),
    "forward": (
        "Please write what the department should do.",
        "يُرجى كتابة المطلوب من القسم.",
    ),
    "give_back": (
        "Please write what was done or decided.",
        "يُرجى كتابة ما تم أو تقرر.",
    ),
}

_AGO: Mapping[int, tuple[str, str]] = {0: ("today", "اليوم"), 1: ("yesterday", "أمس")}
_AGO_DAYS = {
    "zero": "أيام",
    "one": "يوم",
    "two": "يومين",
    "few": "أيام",
    "many": "يومًا",
    "other": "يوم",
}
#: An hour gate of the study plan, "90(HOURS)".
_HOUR_GATE = re.compile(r"(\d+)\(HOURS\)")


def strings(language: str) -> dict[str, str]:
    """Every page string without placeholders, in ``language``, for templates."""
    return {key: _pick(pair, language) for key, pair in STRINGS.items() if "{" not in pair[0]}


def text(key: str, language: str, **params: object) -> SafeString:
    return _render(_pick(STRINGS[key], language), params)


def plain(key: str, language: str, **params: object) -> str:
    """One page string as plain text, for a <title> or a script."""
    return _pick(STRINGS[key], language).format(**{k: str(v) for k, v in params.items()})


def raw(key: str, language: str) -> str:
    """One page string with its placeholders, for a script that fills them."""
    return _pick(STRINGS[key], language)


def language_name(code: str, language: str) -> str:
    """What the student reads the site in, by its name in ``language``."""
    return feedback_words.strings(language)["language_ar" if code == "ar" else "language_en"]


def ago_text(days: int, language: str) -> str:
    if days in _AGO:
        return _pick(_AGO[days], language)
    if language == "ar":
        return f"قبل {shared.arabic_count(days, _AGO_DAYS)}"
    return f"{days} days ago"


def status_label(status: str, language: str, *, mine: bool = False) -> str:
    if mine and status == S.IN_REVIEW:
        return _pick(STATUS_MINE, language)
    return _pick(STATUS.get(status, (status, status)), language)


def reason_label(code: str, language: str) -> str:
    return _pick(REASON[code], language) if code in REASON else ""


def mark_text(mark: str, language: str) -> str:
    """An answer as the history keeps it (``NOT_POSSIBLE:FULL``), in words."""
    answer, _, reason = mark.partition(":")
    if answer == Answer.DONE:
        return _pick(STRINGS["done"], language)
    if answer != Answer.NOT_POSSIBLE:
        return _pick(STRINGS["not_marked"], language)
    words = _pick(STRINGS["not_possible"], language)
    return f"{words} ({reason_label(reason, language)})" if reason in REASON else words


def person(name: object) -> SafeString:
    """A name inside a sentence: apart from it, and in the direction it is written in."""
    return format_html("<bdi>{}</bdi>", name)


def listed(items: Iterable[object], language: str, *, last: str = "") -> SafeString:
    """``items`` one after the other, each isolated; ``last`` goes before the last one."""
    shown = [item if isinstance(item, SafeString) else bdi(item) for item in items]
    comma = _pick(STRINGS["list_separator"], language)
    if last and len(shown) > 1:
        return format_html("{}{}{}", listed(shown[:-1], language), last, shown[-1])
    return format_html_join(comma, "{}", ((item,) for item in shown))


def _still_to_pass(item: str, language: str) -> SafeString:
    gate = _HOUR_GATE.fullmatch(item)
    if gate is None:
        return bdi(item)
    return format_html("{}", copy.credits_text(int(gate[1]), language))


def problem_text(problem: checks.Problem, language: str) -> SafeString:
    """One problem as a sentence."""
    joined = _pick(STRINGS["and"], language)
    not_on_file = (problem.code == checks.SECTION_MOVED and not problem.times) or (
        problem.code == checks.REGISTERED_SINCE and not problem.section
    )
    return _render(
        _pick((PROBLEM_NOT_ON_FILE if not_on_file else PROBLEM)[problem.code], language),
        {
            "course": bdi(problem.course),
            "section": bdi(problem.section),
            "others": listed(
                [_still_to_pass(item, language) for item in problem.others], language, last=joined
            ),
            "days": listed(
                [format_html("{}", shared.day_label(day, language)) for day in problem.days],
                language,
                last=joined,
            ),
            "times": times_html(problem.times, language),
            "hours": copy.credits_text(problem.hours, language),
            "limit": problem.limit,
        },
    )


def fine_lines(report: checks.Report, language: str) -> list[SafeString]:
    """What was checked and is in order, as sentences. A thing not in order is a problem and
    says so itself; one that could not be checked is not said to be fine."""
    lines: list[SafeString] = []
    joined = _pick(STRINGS["and"], language)
    if report.cleared:
        lines.append(
            text(
                "check_prerequisites",
                language,
                courses=listed(report.cleared, language, last=joined),
            )
        )
    for course, others in report.this_term_first:
        needed = [_still_to_pass(item, language) for item in others]
        lines.append(
            text(
                "check_this_term",
                language,
                course=bdi(course),
                others=listed(needed, language, last=joined),
            )
        )
    if report.no_clash:
        lines.append(text("check_clash", language))
    if all(problem.code != checks.HOURS for problem in report.problems):
        hours = copy.credits_text(report.hours_after, language)
        if report.limit is None:
            lines.append(text("check_hours_summer", language, hours=hours))
        elif report.hours_after > report.limit:
            now = report.hours_now
            lines.append(
                text("check_hours_over", language, hours=hours, limit=report.limit, now=now)
            )
        else:
            lines.append(text("check_hours", language, hours=hours, limit=report.limit))
    if report.sections_hold:
        lines.append(text("check_sections", language))
    if report.unmoved:
        lines.append(text("check_registration", language))
    return lines


def event_text(kind: str, language: str, *, course: str = "", mark: str = "") -> SafeString:
    pair = EVENT.get(kind, (kind, kind))
    if kind == "ANSWERED":
        return _render(
            _pick(pair, language), {"course": bdi(course), "answer": mark_text(mark, language)}
        )
    return _render(_pick(pair, language), {})


def notice(code: str, language: str) -> SafeString:
    return _render(_pick(NOTICE[code], language), {})


def refusal(code: str, language: str, *, course: str = "", action: str = "") -> SafeString:
    """The sentence for a refusal code of ``action``, its numbers taken from the service."""
    pair = REFUSAL.get(code)
    if code == "BODY_REQUIRED":
        pair = BODY_REQUIRED.get(action, pair)
    if pair is None:
        return format_html("{} {}", _pick(copy.UNKNOWN_REFUSAL, language), bdi(f"({code})"))
    params: dict[str, object] = {}
    if "{course}" in pair[0]:
        params["course"] = bdi(course)
    if "{max}" in pair[0]:
        params["max"] = bdi(service.STAFF_TEXT_MAX_CHARS)
    return _render(_pick(pair, language), params)
