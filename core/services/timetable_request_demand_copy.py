"""Every word of the pages that add the timetable requests up, in English and Arabic.

One closed vocabulary, in the staff glossary of `timetable_request_staff_copy`: «الشعبة»،
«الطالب»، «المرشد»، «القسم», labels as nouns, and «يُرجى» or a verbal noun instead of a command.
A sentence with a number in it holds for every number: the noun is counted here, and the rest of
the sentence does not agree with it.
"""

from __future__ import annotations

from collections.abc import Mapping

from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.models import TimetableRequest, TimetableRequestChange
from core.services import open_sections
from core.services import timetable_feedback_copy as shared
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as requests_copy
from core.services import timetable_request_demand as demand
from core.services import timetable_request_staff_copy as staff_copy

Kind = TimetableRequestChange.Kind
Status = TimetableRequest.Status

bdi = shared.bdi
date_html = shared.date_html
person = staff_copy.person
listed = staff_copy.listed
ago_text = staff_copy.ago_text
reason_label = staff_copy.reason_label
times_html = requests_copy.times_html
term_text = requests_copy.term_text
kind_label = requests_copy.kind_label
_pick = shared._pick
_render = shared._render
_count = requests_copy._count

STRINGS: Mapping[str, tuple[str, str]] = {
    "title": ("What students ask for", "ما يطلبه الطلاب"),
    "intro": (
        "Every open timetable request, added up. Nothing on this page changes a registration.",
        "طلبات الجداول المفتوحة مجموعةً في صفحة واحدة. ولا تغيّر هذه الصفحة أي تسجيل.",
    ),
    "whole_college": ("Whole college", "الكلية كاملة"),
    "list_separator": staff_copy.STRINGS["list_separator"],
    "with_side": ("{place} ({side})", "{place} ({side})"),
    "side_M": ("men", "الطلاب"),
    "side_F": ("women", "الطالبات"),
    "all_departments": ("All departments", "كل الأقسام"),
    "requests_link": staff_copy.STRINGS["nav"],
    "nothing_sent": (
        "No student has sent a timetable request for this term yet. What they ask for is added"
        " up here as it comes.",
        "لم يُرسل أي طلب جدول لهذا الفصل بعد. وتُجمع الطلبات هنا عند وصولها.",
    ),
    "elsewhere": (
        "Still open for another term, and not counted here: {requests}.",
        "لا تشمل هذه الأرقام ما بقي مفتوحًا لفصل آخر: {requests}.",
    ),
    # The figures
    "waiting": ("Students waiting", "طلاب ينتظرون"),
    "waiting_ours": ("Our students waiting", "طلابنا المنتظرون"),
    "waiting_you": staff_copy.STRINGS["tab_action"],
    "waiting_note": ("of {requests} this term", "من أصل {requests} هذا الفصل"),
    "waiting_note_withdrawn": (
        "of {requests} this term, {n} withdrawn",
        "من أصل {requests} هذا الفصل، سُحب منها {n}",
    ),
    "withdrawn": ("{n} withdrawn", "المسحوب: {n}"),
    "waiting_elsewhere": ("{n} of them for another term", "منها لفصل آخر: {n}"),
    "final": ("In their final term", "في فصلهم الأخير"),
    "final_note": ("among those waiting", "من بين المنتظرين"),
    "long": ("Waiting {days} working days or more", "ينتظرون {days} أيام عمل فأكثر"),
    # Counted from the day it came to staff: sent, or answered or sent back by the student.
    "long_note": ("the oldest came {ago}", "أقدمها وصل {ago}"),
    "short_ours": ("Seats short in our courses", "مقاعد ناقصة في مقرراتنا"),
    "short_theirs": ("Seats short in its courses", "مقاعد ناقصة في مقرراته"),
    # The two figures of a seat stand side by side: the one counts those who ask in a request, the
    # other those who could not even do that. Their notes say so.
    "short_note": ("in {sections}, for open requests", "في {sections}، للطلبات المفتوحة"),
    "short_none": ("for open requests", "للطلبات المفتوحة"),
    "short_note_known": (
        "in {sections}, for open requests, where the numbers are known",
        "في {sections}، للطلبات المفتوحة، حيث تتوفر الأرقام",
    ),
    "short_known": (
        "for open requests, where the numbers are known",
        "للطلبات المفتوحة، حيث تتوفر الأرقام",
    ),
    "short_unknown": ("no seat numbers yet", "لا تتوفر أرقام المقاعد بعد"),
    "short_means": (
        "Seats short in a section: those who want in, less those who want out, less the free"
        " seats.",
        "المقاعد الناقصة في الشعبة: عدد من يريدونها، ناقص من يتركونها، ناقص المقاعد الشاغرة.",
    ),
    "short_of_course": ("Seats short: {n}", "المقاعد الناقصة: {n}"),
    "short_most": (
        "Most seats short: {course}, {seats} in {sections}.",
        "أكبر نقص في المقاعد: {course}، {seats} في {sections}.",
    ),
    # Students who need a course, and ask for it in no request because it has no seat for them
    "needing_ours": ("Find no seat in our courses", "لم يجدوا مقعدًا في مقرراتنا"),
    "needing_theirs": ("Find no seat in its courses", "لم يجدوا مقعدًا في مقرراته"),
    "needing_note": ("in {courses}, without an open request", "في {courses}، دون طلب مفتوح"),
    "needing_means": (
        "Find no seat: students who said that they need the course, or were told that the section"
        " is full, and have no open request for it.",
        "لم يجدوا مقعدًا: طلاب أفادوا بحاجتهم إلى المقرر أو كان الرد عليهم أن الشعبة ممتلئة، وليس"
        " لهم طلب مفتوح عليه.",
    ),
    "needing_there": ("Find no seat in its courses: {n}", "لم يجدوا مقعدًا في مقرراته: {n}"),
    "needing_of_course": ("Find no seat: {n}", "لم يجدوا مقعدًا: {n}"),
    "needing_most": (
        "Most without a seat: {course}, {students}.",
        "أكبر عدد لم يجدوا مقعدًا: {course}، {students}.",
    ),
    "ready": ("Ready to register", "جاهزة للتسجيل"),
    "ready_note": ("nothing stands in the way", "لا يعيقها شيء"),
    "ready_note_unknown": ("not all free seats are known", "لا تتوفر أرقام كل المقاعد"),
    # On the first page of whoever is in charge
    "open_page": ("Open the full page", "فتح الصفحة كاملة"),
    "upload_seats": ("Upload it", "رفع الصفحة"),
    # Read by whoever may set the day
    "last_day_missing": (
        "The last day to change registration is not on this site yet, and students are told so.",
        "لم يُدرج آخر يوم للحذف والإضافة في الموقع بعد، ويظهر ذلك للطلاب.",
    ),
    "last_day_set": ("Set the day", "إدراج اليوم"),
    # By department
    "departments": ("By department", "حسب القسم"),
    "departments_most": (
        "{name} has the most waiting: {students}.",
        "أكبر عدد من المنتظرين في قسم {name}: {students}.",
    ),
    "no_department": ("No department on file", "بلا قسم مسجّل"),
    "col_department": ("Department", "القسم"),
    "col_waiting": ("Waiting", "ينتظرون"),
    "col_final": ("Final term", "الفصل الأخير"),
    "col_long": ("{days} working days or more", "{days} أيام عمل فأكثر"),
    "col_short": ("Seats short", "مقاعد ناقصة"),
    "col_needing": ("Find no seat", "لم يجدوا مقعدًا"),
    "col_answered": ("Answered", "تم الرد"),
    # The courses
    "courses_ours": ("Our courses", "مقررات القسم"),
    "courses_department": ("Courses of the department", "مقررات القسم"),
    "courses_college": ("Asked for most in the college", "الأكثر طلبًا في الكلية"),
    "courses_departments": ("Asked for most in these departments", "الأكثر طلبًا في هذه الأقسام"),
    "course_most": (
        "Most in open requests: {course}, {students}.",
        "أكبر عدد في الطلبات المفتوحة: {course}، {students}.",
    ),
    "course_most_from": (
        "Most in open requests: {course}, {students} from {departments}.",
        "أكبر عدد في الطلبات المفتوحة: {course}، {students} من {departments}.",
    ),
    "course_most_final": (
        "Most in open requests: {course}, {students}, {final} of them in their final term.",
        "أكبر عدد في الطلبات المفتوحة: {course}، {students}، منهم {final} في الفصل الأخير.",
    ),
    "courses_note": (
        "Students of every department are counted here, because they share the seats.",
        "تشمل هذه الأرقام طلاب كل الأقسام، لأن المقاعد مشتركة بينهم.",
    ),
    "courses_none": (
        "None of these courses is asked for now.",
        "لا يوجد طلب على أي من هذه المقررات الآن.",
    ),
    "key_add": ("Not in the course yet", "غير مسجّلين في المقرر"),
    "key_change": ("Want another section", "يريدون شعبة أخرى"),
    "col_course": ("Course", "المقرر"),
    "col_students": ("Students asking", "الطلاب"),
    "outside": ("Taught by other colleges", "مقررات تدرّسها كليات أخرى"),
    "outside_note": (
        "More seats here need a word with the other college.",
        "زيادة المقاعد هنا تحتاج إلى التواصل مع الكلية الأخرى.",
    ),
    "others_ours": ("Other courses our students ask for", "مقررات أخرى يطلبها طلابنا"),
    "others_department": (
        "Other courses its students ask for",
        "مقررات أخرى يطلبها طلاب القسم",
    ),
    "others_note": (
        "Taught by another department or college. Only the department's own students are counted.",
        "يدرّسها قسم آخر أو كلية أخرى، والعدد هنا لطلاب القسم وحدهم.",
    ),
    # One course and its sections
    "asked_by_nobody": (
        "Without a seat in it: {students}. No open request asks for it.",
        "لم يجدوا مقعدًا فيه: {students}. ولا يوجد طلب مفتوح عليه.",
    ),
    "asked": ("Asked for by {students}.", "يطلبه {students}."),
    "asked_short": (
        "Asked for by {students}. {seats} would give everybody the section they want.",
        "يطلبه {students}. وتكفي زيادة {seats} ليجد كل طالب مكانًا في الشعبة التي يريدها.",
    ),
    "asked_short_known": (
        "Asked for by {students}. Seats short where the numbers are known: {n}.",
        "يطلبه {students}. المقاعد الناقصة حيث تتوفر الأرقام: {n}.",
    ),
    "asked_enough": (
        "Asked for by {students}, and the seats there are enough.",
        "يطلبه {students}، والمقاعد الحالية تكفي.",
    ),
    "asked_enough_known": (
        "Asked for by {students}. The seats are enough where the numbers are known.",
        "يطلبه {students}. والمقاعد تكفي حيث تتوفر الأرقام.",
    ),
    "col_section": ("Section", "الشعبة"),
    "col_in": ("Want in", "يريدونها"),
    "col_out": ("Want out", "يتركونها"),
    "col_taken": ("Seats taken", "المشغول"),
    "col_less": ("Seats short", "الناقص"),
    "of": ("{a} of {b}", "{a} من {b}"),
    "not_offered": ("No longer offered", "لم تعد مطروحة"),
    "only_left": (
        "Sections that students only want to leave: {sections}",
        "شعب يُطلب تركها فقط: {sections}",
    ),
    "swaps": ("Swaps possible: {n}", "تبادل ممكن: {n}"),
    "swap": (
        "A swap is possible between {a} and {b}: {students} on each side.",
        "تبادل ممكن بين {a} و{b}: {students} من كل طرف.",
    ),
    "seatless": ("Who finds no seat in it", "من لم يجدوا مقعدًا فيه"),
    "col_programme": ("Programme", "البرنامج"),
    "col_number": ("Students", "الطلاب"),
    "col_meets": ("What they find", "ما يجدونه"),
    "served": (
        "Not counted: students who needed it and have a free seat now, {n} in all.",
        "لا يشمل العدد من احتاجوا إليه ولهم الآن مقعد شاغر، وعددهم {n}.",
    ),
    "who": ("Who asks", "من يطلبه"),
    "open_ours": ("Open our {requests} for {course}", "فتح {requests} من طلابنا على {course}"),
    "open_department": (
        "Open the department's {requests} for {course}",
        "فتح {requests} من طلاب القسم على {course}",
    ),
    "seats_on": (
        "Seats: the college page uploaded on {date}.",
        "المقاعد من صفحة الكلية المرفوعة في {date}.",
    ),
    "seats_on_side": (
        "Seats: the college page uploaded on {date} ({side}).",
        "المقاعد من صفحة الكلية المرفوعة في {date} ({side}).",
    ),
    "seats_on_both": (
        "Seats: the college pages uploaded on {men} (men) and {women} (women).",
        "المقاعد من صفحتي الكلية المرفوعتين في {men} (الطلاب) و{women} (الطالبات).",
    ),
    "seats_undated": (
        "Seats: the numbers on file here. The day they were read is not recorded, so the portal"
        " may differ.",
        "المقاعد حسب الأرقام المحفوظة هنا، ويوم قراءتها غير مسجّل، وقد تختلف عن بوابة الجامعة.",
    ),
    "seats_unknown": (
        "No seat numbers yet. They come from the portal's page of sections, once it is uploaded.",
        "لا تتوفر أرقام المقاعد بعد، وتأتي من صفحة الشعب في بوابة الجامعة عند رفعها.",
    ),
    # By advisor
    "advisors_ours": ("Our students, by advisor", "طلاب القسم حسب المرشد"),
    "advisors_department": ("Students of the department, by advisor", "طلاب القسم حسب المرشد"),
    "advisors_most": (
        "{name} has the most waiting: {students}, the oldest came {ago}.",
        "أكبر عدد من المنتظرين لدى {name}: {students}، وأقدم طلب وصل {ago}.",
    ),
    "advisors_most_only": (
        "{name} has the most waiting: {students}.",
        "أكبر عدد من المنتظرين لدى {name}: {students}.",
    ),
    "advisors_never": (
        "Waiting for advisors who have not signed in yet: {students}. The department can answer"
        " them.",
        "بانتظار مرشدين لم يُسجَّل لهم أي دخول بعد: {students}. ويمكن للقسم الرد عليهم.",
    ),
    "col_advisor": ("Advisor", "المرشد"),
    "col_oldest": ("Oldest", "الأقدم"),
    "never": ("Has not signed in yet", "لم يُسجَّل أي دخول بعد"),
    "unrouted": ("Their advisor has no account", "لا حساب لمرشدهم"),
    "unrouted_note": ("Their requests wait on the department", "طلباتهم بانتظار القسم مباشرة"),
    # What stands in the way
    "way": ("What stands in the way", "ما يعيق الطلبات"),
    "way_open": ("Of the open requests", "من الطلبات المفتوحة"),
    "way_oldest": (
        "Of the open requests, the {n} that have waited longest",
        "أقدم الطلبات المفتوحة، وعددها {n}",
    ),
    "way_none": ("No request is open.", "لا توجد طلبات مفتوحة."),
    "way_once": (
        "Each request is counted once. A clash or a prerequisite is told before a full section.",
        "يُحسب كل طلب مرة واحدة، ويُذكر التعارض أو المتطلب السابق قبل امتلاء الشعبة.",
    ),
    "way_unknown": (
        "A section whose free seats are not known is not counted as full.",
        "لا تُحسب الشعبة ممتلئة إذا لم تتوفر أرقام مقاعدها.",
    ),
    "refused": ("Changes answered “not possible”", "تغييرات كان الرد عليها «تعذّر»"),
    "refused_none": ("No change was answered like that.", "لا تغييرات بهذا الرد."),
    # The list of requests, by course
    "view_label": ("Show the requests", "عرض الطلبات"),
    "view_student": ("By student", "حسب الطالب"),
    "view_course": ("By course", "حسب المقرر"),
    "col_wanted": ("Section they want", "الشعبة المطلوبة"),
    "col_yours": ("Your students", "طلابك"),
    "col_theirs": ("Students", "الطلاب"),
    "col_others_yours": ("Other advisors' students", "طلاب مرشدين آخرين"),
    "col_others": ("Students of other programmes", "طلاب برامج أخرى"),
    "col_free": ("Free seats", "مقاعد شاغرة"),
    "full": ("Full", "ممتلئة"),
    "singles": ("{courses} with one student each", "{courses}، لكل منها طالب واحد"),
    "unchecked": (
        "Not checked here. The request's own page has the checks.",
        "لم يُفحص هنا، ونتائج الفحص في صفحة الطلب.",
    ),
    "drop_course": ("Drop the course", "حذف المقرر"),
    "on_student": staff_copy.STATUS[Status.NEEDS_INFORMATION],
    "from_section": ("from {section}", "من {section}"),
    "together_yours": (
        "{course} is in the requests of {students} of yours. Open it in the portal once, then"
        " answer each request on its page.",
        "المقرر {course} وارد في طلبات {students} من طلابك. ويمكن فتحه في البوابة مرة واحدة، ثم"
        " الرد على كل طلب في صفحته.",
    ),
    "together": (
        "{course} is in the requests of {students}. Open it in the portal once, then answer each"
        " request on its page.",
        "المقرر {course} وارد في طلبات {students}. ويمكن فتحه في البوابة مرة واحدة، ثم الرد على كل"
        " طلب في صفحته.",
    ),
    "list_elsewhere": (
        "Still open for another term, and shown only by student: {requests}.",
        "ما بقي مفتوحًا لفصل آخر يظهر في العرض حسب الطالب فقط: {requests}.",
    ),
    "list_foot": (
        "A request stands under each course it names. Students in their final term come first,"
        " then those who have waited longest. What the checks found stands under the name.",
        "يظهر الطلب تحت كل مقرر فيه. ويأتي أولًا الطلاب في فصلهم الأخير، ثم الأقدم فالأحدث."
        " وتظهر نتائج الفحص تحت اسم الطالب.",
    ),
    # Requests of which nothing is left to do in the portal.
    "back": staff_copy.STRINGS["sent_back"],
    "back_note": (
        "Every change was made, and the student says that something is not right. What they wrote"
        " is in the request.",
        "تم تنفيذ كل التغييرات، ويرى الطالب أن فيها خطأً. وما كتبه موجود في الطلب.",
    ),
    "marked": ("Marked done, not finished yet", "تم تنفيذها ولم تُنهَ بعد"),
    "marked_note": (
        "The student reads the answer once the request is finished.",
        "يصل الرد إلى الطالب عند إنهاء الطلب.",
    ),
    # What the list is narrowed to
    "chip_course": ("Asks for {course}", "يطلب {course}"),
    "chip_department": ("Students of {name}", "طلاب قسم {name}"),
    "chip_advisor": ("Advisor: {name}", "المرشد: {name}"),
    "chip_off": ("Take this filter off", "إزالة هذه التصفية"),
}

#: What stands in the way, in the order it is told where two are as frequent.
WAY: Mapping[str, tuple[str, str]] = {
    demand.CLEAR: ("Nothing: ready to register", "لا شيء: جاهزة للتسجيل"),
    demand.SENT_BACK: staff_copy.STRINGS["sent_back"],
    demand.MARKED: staff_copy.STRINGS["all_marked"],
    demand.ASKED: ("Waiting for the student's reply", "بانتظار رد الطالب"),
    checks.SECTION_FULL: ("The section is full", "الشعبة ممتلئة"),
    checks.CLASH: ("Two classes clash", "تعارض بين محاضرتين"),
    checks.PREREQUISITES: ("A prerequisite is not passed", "متطلب سابق لم يُجتز"),
    checks.HOURS: ("Over the limit of hours", "تجاوز الحد الأعلى للساعات"),
    checks.PASSED_SINCE: ("The course is passed already", "المقرر مجتاز بالفعل"),
    checks.SECTION_GONE: ("The section is no longer offered", "الشعبة لم تعد مطروحة"),
    checks.SECTION_NOT_OPEN: (
        "The section is not open to their programme",
        "الشعبة غير متاحة لبرنامج الطالب",
    ),
    checks.SECTION_MOVED: ("The section has new times", "تغيّر وقت الشعبة"),
    "REGISTRATION": (
        "The registration has changed since",
        "تغيّر التسجيل بعد إرسال الطلب",
    ),
    demand.UNTIMED: ("A class has no time on file", "محاضرة بلا موعد مسجّل"),
}
#: What students meet in a course that has no seat for them, for whoever may open a section.
WALLS: Mapping[str, tuple[str, str]] = {
    open_sections.NO_SECTION: ("No section is open to them", "لا توجد شعبة متاحة لهم"),
    open_sections.ALL_FULL: (
        "Every section open to them is full",
        "كل الشعب المتاحة لهم ممتلئة",
    ),
    open_sections.SEATS_UNKNOWN: (
        "The free seats are not known here",
        "لا تتوفر هنا أرقام المقاعد الشاغرة",
    ),
    open_sections.SEAT: ("More students than free seats", "المقاعد الشاغرة أقل من عددهم"),
}
#: Three findings of the checks that say one thing to whoever reads a sum.
ONE_LINE: Mapping[str, str] = {
    checks.NOT_REGISTERED_NOW: "REGISTRATION",
    checks.REGISTERED_SINCE: "REGISTRATION",
    checks.OTHER_SECTION_NOW: "REGISTRATION",
}

_STUDENTS = {
    "zero": "طلاب",
    "one": "طالب واحد",
    "two": "طالبان",
    "few": "طلاب",
    "many": "طالبًا",
    "other": "طالب",
}
#: After a word that governs it, where only the dual is another.
_STUDENTS_OF = {**_STUDENTS, "two": "طالبين"}
_REQUESTS = {
    "zero": "طلبات",
    "one": "طلب واحد",
    "two": "طلبان",
    "few": "طلبات",
    "many": "طلبًا",
    "other": "طلب",
}
_REQUESTS_OF = {**_REQUESTS, "two": "طلبين"}
_COURSES = {
    "zero": "مقررات",
    "one": "مقرر واحد",
    "two": "مقرران",
    "few": "مقررات",
    "many": "مقررًا",
    "other": "مقرر",
}
_COURSES_IN = {**_COURSES, "two": "مقررين"}
_SECTIONS_IN = {
    "zero": "شعب",
    "one": "شعبة واحدة",
    "two": "شعبتين",
    "few": "شعب",
    "many": "شعبة",
    "other": "شعبة",
}
_DEPARTMENTS_FROM = {
    "zero": "أقسام",
    "one": "قسم واحد",
    "two": "قسمين",
    "few": "أقسام",
    "many": "قسمًا",
    "other": "قسم",
}
_SEATS_MORE = {
    "zero": "مقاعد",
    "one": "مقعد واحد",
    "two": "مقعدين",
    "few": "مقاعد",
    "many": "مقعدًا",
    "other": "مقعد",
}
_SEATS = {**_SEATS_MORE, "two": "مقعدان"}
#: The rows a table has no room for: English one and many, and the Arabic forms.
_MORE: Mapping[str, tuple[tuple[str, str], Mapping[str, str]]] = {
    "course": (
        ("more course", "more courses"),
        {
            "zero": "مقررات أخرى",
            "one": "مقرر آخر",
            "two": "مقرران آخران",
            "few": "مقررات أخرى",
            "many": "مقررًا آخر",
            "other": "مقرر آخر",
        },
    ),
    "section": (
        ("more section", "more sections"),
        {
            "zero": "شعب أخرى",
            "one": "شعبة أخرى",
            "two": "شعبتان أخريان",
            "few": "شعب أخرى",
            "many": "شعبة أخرى",
            "other": "شعبة أخرى",
        },
    ),
    "group": (
        ("more group", "more groups"),
        {
            "zero": "مجموعات أخرى",
            "one": "مجموعة أخرى",
            "two": "مجموعتان أخريان",
            "few": "مجموعات أخرى",
            "many": "مجموعة أخرى",
            "other": "مجموعة أخرى",
        },
    ),
    "swap": (
        ("more possible swap", "more possible swaps"),
        {
            "zero": "تبادلات أخرى ممكنة",
            "one": "تبادل آخر ممكن",
            "two": "تبادلان آخران ممكنان",
            "few": "تبادلات أخرى ممكنة",
            "many": "تبادلًا آخر ممكنًا",
            "other": "تبادل آخر ممكن",
        },
    ),
    "advisor": (
        ("more advisor", "more advisors"),
        {
            "zero": "مرشدين آخرين",
            "one": "مرشد آخر",
            "two": "مرشدان آخران",
            "few": "مرشدين آخرين",
            "many": "مرشدًا آخر",
            "other": "مرشد آخر",
        },
    ),
}


def strings(language: str) -> dict[str, str]:
    """Every page string without placeholders, in ``language``, for templates."""
    return {key: _pick(pair, language) for key, pair in STRINGS.items() if "{" not in pair[0]}


def text(key: str, language: str, **params: object) -> SafeString:
    return _render(_pick(STRINGS[key], language), params)


def students_text(n: int, language: str) -> str:
    return _count(n, ("student", "students"), _STUDENTS, language)


def of_students(n: int, language: str) -> str:
    return _count(n, ("student", "students"), _STUDENTS_OF, language)


def of_them(n: int, language: str) -> str:
    """Some of the students a sentence has just counted."""
    return students_text(n, language) if language == "ar" else str(n)


def requests_text(n: int, language: str) -> str:
    return _count(n, ("request", "requests"), _REQUESTS, language)


def of_requests(n: int, language: str) -> str:
    return _count(n, ("request", "requests"), _REQUESTS_OF, language)


def courses_text(n: int, language: str) -> str:
    return _count(n, ("course", "courses"), _COURSES, language)


def in_courses(n: int, language: str) -> str:
    return _count(n, ("course", "courses"), _COURSES_IN, language)


def in_sections(n: int, language: str) -> str:
    return _count(n, ("section", "sections"), _SECTIONS_IN, language)


def from_departments(n: int, language: str) -> str:
    return _count(n, ("department", "departments"), _DEPARTMENTS_FROM, language)


def seats_text(n: int, language: str) -> str:
    return _count(n, ("seat", "seats"), _SEATS, language)


def seats_more(n: int, language: str) -> str:
    return _count(n, ("more seat", "more seats"), _SEATS_MORE, language)


def more_text(what: str, n: int, language: str) -> str:
    """The rows left out of a table: "28 more courses"."""
    english, arabic = _MORE[what]
    return _count(n, english, arabic, language)


def split_text(adding: int, changing: int, language: str) -> str:
    """How many students are not in a course yet, and how many want another section of it. Plain
    text: it is a bar's title too."""
    t = strings(language)
    parts = [("key_add", adding), ("key_change", changing)]
    return t["list_separator"].join(f"{t[key]}: {n}" for key, n in parts if n)


def counted(what: object, n: int) -> SafeString:
    """ "M3 (2)": something, and how many. A line does not end between the two."""
    return format_html('<span class="stp-nb">{} ({})</span>', bdi(what), bdi(n))


def of_text(a: int, b: int, language: str) -> SafeString:
    """ "23 of 25", each number apart from the word between them."""
    return text("of", language, a=bdi(a), b=bdi(b))


def way_label(code: str, language: str) -> str:
    return _pick(WAY[code], language)


def way_line(code: str) -> str:
    """The line of the page that a finding of the checks is counted on."""
    return ONE_LINE.get(code, code)


def wall_label(wall: str, language: str) -> str:
    return _pick(WALLS[wall], language)


def side_label(side: str, language: str) -> str:
    return _pick(STRINGS[f"side_{side}"], language)


def course_name(name: str, name_ar: str, language: str) -> SafeString:
    """In the reader's language where the plan has it, and in its own direction."""
    return format_html("<bdi>{}</bdi>", (name_ar if language == "ar" else "") or name)
