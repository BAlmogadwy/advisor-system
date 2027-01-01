"""Every word of the pages about moving a student to another section, in English and Arabic.

One closed vocabulary, in the staff glossary of `timetable_request_staff_copy`: «الشعبة»،
«الطالب»، «البرنامج», labels and buttons as verbal nouns, and «يُرجى» with a verbal noun
instead of a command. What a move does to a week is said by `better` and `worse`, and nowhere
else, so the list and the student's card cannot tell it two ways.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.services import section_moves as moves
from core.services import timetable_feedback_copy as shared
from core.services import timetable_request_copy as requests_copy
from core.services import timetable_request_staff_copy as staff_copy
from core.services.class_week import DAYS, Facts, clock_of
from core.services.readable_names import course_name, person_name
from core.services.section_register import Person, Section, code_of
from core.services.section_swaps import Way
from core.services.student_home_cards import arabic_count

bdi = shared.bdi
listed = staff_copy.listed
problem_text = staff_copy.problem_text
times_html = requests_copy.times_html
term_text = requests_copy.term_text
credits_text = requests_copy.credits_text
language_of = shared.language_of
_pick = shared._pick
_render = shared._render
_count = requests_copy._count

#: Sunday to Thursday, as `Meeting.day` counts them.
WEEKDAYS = range(5)
#: Minutes that nobody would notice, in a week's waiting or at either end of a day. A smaller
#: change is called neither better nor worse. The two numbers still stand beside each other.
HARDLY = 15
#: Minutes by which the first or the last class of a week has to change before it is called
#: better. That it gets worse is said from `HARDLY` on.
CLEAR_HOUR = 60
#: Sections that clash said for one student who cannot move.
CLASHES_SAID = 5

STRINGS: Mapping[str, tuple[str, str]] = {
    "and": staff_copy.STRINGS["and"],
    "or": (" or ", " أو "),
    "none": ("none", "لا يوجد"),
    # The list of courses
    "list_title": ("Move students", "نقل الطلاب بين الشعب"),
    "list_intro": (
        "Open a section to see who would be better off in another one. These pages only look:"
        " nobody is moved, and no student is told.",
        "تُظهر كل شعبة من يناسبه الانتقال إلى شعبة أخرى. هذه الصفحات للاطلاع فقط: لا يُنقل أحد"
        " ولا يُبلَّغ أي طالب.",
    ),
    "filter_search": ("Course code, course name or section", "رمز المقرر أو اسمه أو الشعبة"),
    "filter_placeholder": ("Course or section", "المقرر أو الشعبة"),
    "filter_clear": ("Show all again", "عرض الكل من جديد"),
    "side_label": ("Male or female students", "الطلاب أو الطالبات"),
    "side_all": ("All", "الكل"),
    "side_M": ("Male", "طلاب"),
    "side_F": ("Female", "طالبات"),
    "own_title": ("Courses of the college", "مقررات الكلية"),
    "others_title": ("Courses from outside the college", "مقررات من خارج الكلية"),
    "others_note": (
        "Students of other colleges sit in these sections too. Only this college's students are"
        " counted here, so a section can be fuller than it looks.",
        "تضم هذه الشعب طلابًا من كليات أخرى أيضًا. ولا يُحسب هنا إلا طلاب هذه الكلية، فقد تكون"
        " الشعبة أكثر امتلاءً مما يظهر.",
    ),
    "col_course": ("Course", "المقرر"),
    "col_students": ("Students", "الطلاب"),
    "col_sections": ("Sections, with their students", "الشعب وعدد طلابها"),
    "not_listed": (
        "Not listed: courses with only one section, projects and training.",
        "لا تظهر هنا المقررات ذات الشعبة الواحدة ولا المشاريع ولا التدريب.",
    ),
    "empty_filtered": ("No course matches this search.", "لا يوجد مقرر يطابق هذا البحث."),
    "empty_all": (
        "No course with two sections has registered students this term.",
        "لا يوجد في هذا الفصل مقرر له شعبتان فيهما طلاب مسجلون.",
    ),
    "empty_NO_DEPARTMENTS": (
        "No programmes are set on your account, so there are no students to show. Please contact"
        " the system administrator.",
        "لم تُحدَّد أي برامج لحسابك، لذا لا يوجد طلاب لعرضهم. يُرجى التواصل مع مدير النظام.",
    ),
    # One section
    "back": ("All sections", "كل الشعب"),
    "title": ("{course}, section {section}", "{course}، الشعبة {section}"),
    "intro": (
        "The page only looks: nobody is moved, and no student is told.",
        "هذه الصفحة للاطلاع فقط: لا يُنقل أحد ولا يُبلَّغ أي طالب.",
    ),
    "unavailable_title": ("This section cannot be shown", "لا يمكن عرض هذه الشعبة"),
    "unavailable_body": (
        "Nobody is registered in such a section this term.",
        "لا يوجد في هذا الفصل طلاب مسجلون في شعبة بهذا العنوان.",
    ),
    "sections_title": ("Sections of {course}", "شعب {course}"),
    "sections_sum": ("{students} in {sections}", "{students} في {sections}"),
    # The two numbers stay on one line: the spaces between them do not break.
    "section_count": ("{n}\u00a0of\u00a0{limit}", "{n}\u00a0من\u00a0{limit}"),
    "open_to": ("Open to:", "متاحة لبرامج:"),
    "limit_label": ("Limit for a section", "الحد الأعلى للشعبة"),
    "limit_hint": (
        "Only the portal knows the free seats. Type the limit to see which sections are full.",
        "لا تُعرف المقاعد الشاغرة إلا من البوابة. وتُظهر كتابة الحد الأعلى الشعب الممتلئة.",
    ),
    "limit_wrong": ("The limit is a number from 1 to 999.", "الحد الأعلى رقم من 1 إلى 999."),
    "apply": ("Apply", "تطبيق"),
    "full": ("Full", "ممتلئة"),
    # Somebody who needs a place
    "need_title": ("Who needs a place in {section}?", "من يحتاج إلى مقعد في الشعبة {section}؟"),
    "need_label": ("Student ID", "الرقم الجامعي"),
    "need_hint": (
        "Optional. The page looks for another way first, so that perhaps nobody has to move.",
        "اختياري. تبحث الصفحة أولًا عن حل آخر، فقد لا تكون هناك حاجة إلى نقل أحد.",
    ),
    "need_apply": ("Look for a place", "البحث عن مقعد"),
    "need_clear": ("Clear", "مسح"),
    "need_not_number": ("A student ID has digits only.", "يتكون الرقم الجامعي من أرقام فقط."),
    "need_unknown": ("No student has this number.", "لا يوجد طالب بهذا الرقم."),
    "need_not_yours": (
        "No student of your programmes has this number.",
        "لا يوجد في برامجك طالب بهذا الرقم.",
    ),
    "need_seated": (
        "{name} has a place in {course} already, in section {sections}.",
        "لدى {name} مقعد في {course} بالفعل، في الشعبة {sections}.",
    ),
    "need_seated_here_link": (
        "See their week, and where they could go",
        "عرض أسبوع الطالب والشعب المناسبة له",
    ),
    "need_seated_link": (
        "See what a move to {section} would do to their week",
        "عرض أثر الانتقال إلى {section} على الأسبوع",
    ),
    "need_free": ("Nobody has to move.", "لا حاجة إلى نقل أحد."),
    "need_free_alone": (
        "{name} can take {course} in {sections}, where there is a place, and nothing else changes.",
        "يمكن تسجيل {name} في {course} في الشعبة {sections}، وفيها مقعد، دون تغيير أي مقرر آخر.",
    ),
    "need_free_with": (
        "{name} can take {course} in {sections}, where there is a place, if one of their other"
        " courses changes its section.",
        "يمكن تسجيل {name} في {course} في الشعبة {sections}، وفيها مقعد، إذا تغيّرت شعبة أحد"
        " المقررات الأخرى.",
    ),
    "need_fits_alone": (
        "{name} can take {course} in {sections}, and nothing else changes.",
        "يمكن تسجيل {name} في {course} في الشعبة {sections} دون تغيير أي مقرر آخر.",
    ),
    "need_fits_with": (
        "{name} can take {course} in {sections}, if one of their other courses changes its"
        " section.",
        "يمكن تسجيل {name} في {course} في الشعبة {sections} إذا تغيّرت شعبة أحد المقررات الأخرى.",
    ),
    "need_also_with": (
        "If one of their other courses changes its section, {sections} would do too.",
        "وإذا تغيّرت شعبة أحد المقررات الأخرى، فيمكن ذلك أيضًا في {sections}.",
    ),
    "need_no_limit": (
        "Only the portal knows whether there is a free seat. If there is none, somebody has to"
        " leave.",
        "لا يُعرف وجود مقعد شاغر إلا من البوابة. وإن لم يوجد، فلا بد أن يترك أحد مقعده.",
    ),
    # {compared} is `of_compared` where of some section nobody can say whether it would do.
    "need_here": (
        "{name} fits only in {section}{compared}.",
        "لا تناسب {name} إلا الشعبة {section}{compared}.",
    ),
    # From here on {students} is "3 students have" wherever "to leave" follows (`have_to_leave`).
    "need_here_full": (
        "It is full, so {students} to leave it.",
        "وهي ممتلئة، فلا بد أن يتركها {students}.",
    ),
    "need_all_full": (
        "{name} fits only in {sections}{compared}, and all of them are full.",
        "لا تناسب {name} إلا الشعب {sections}{compared}، وكلها ممتلئة.",
    ),
    "need_all_full_note": (
        "So {students} to leave one of them.",
        "فلا بد أن يترك {students} إحداها.",
    ),
    "need_not_here": ("{name} does not fit in {section}.", "الشعبة {section} لا تناسب {name}."),
    "need_closed_here": (
        "{section} is not open to {name}.",
        "الشعبة {section} غير متاحة لـ{name}.",
    ),
    "need_elsewhere_full": (
        "Only {sections} would do{compared}, and it is full, so {students} to leave it.",
        "لا تناسب إلا {sections}{compared}، وهي ممتلئة، فلا بد أن يتركها {students}.",
    ),
    "need_elsewhere_all_full": (
        "Only {sections} would do{compared}, and all of them are full, so {students} to leave one"
        " of them.",
        "لا تناسب إلا {sections}{compared}، وكلها ممتلئة، فلا بد أن يترك {students} إحداها.",
    ),
    "of_compared": (
        ", of the sections that could be compared",
        "، من بين الشعب التي أمكنت مقارنتها",
    ),
    "at_least": ("at least {students}", "{students} على الأقل"),
    "need_even_if": (
        "One of their other courses has to change its section as well.",
        "ويلزم أيضًا تغيير شعبة أحد المقررات الأخرى.",
    ),
    "need_nothing": (
        "No section of {course} fits the week of {name}.",
        "لا تناسب أي شعبة من {course} أسبوع {name}.",
    ),
    "need_nothing_note": (
        "Changing one of their other courses does not help either, and nor does moving somebody"
        " else.",
        "ولا يفيد تغيير أحد المقررات الأخرى ولا نقل طالب آخر.",
    ),
    "need_not_open": (
        "No section of {course} is open to {name}.",
        "لا توجد شعبة من {course} متاحة لـ{name}.",
    ),
    "need_programme": ("Their programme is {programme}.", "البرنامج هو {programme}."),
    "need_no_times": (
        "What is on file does not say whether {name} can take {course}.",
        "لا تكفي البيانات المتوفرة لمعرفة إمكانية تسجيل {name} في {course}.",
    ),
    "need_two_courses": (
        "More than one course has the code {course} this term. This page is about {title}, so"
        " please check that this is the one in their plan.",
        "يحمل أكثر من مقرر الرمز {course} في هذا الفصل، وهذه الصفحة عن {title}. يُرجى التحقق من"
        " أنه المقرر المدرج في خطة الطالب.",
    ),
    "need_two_sections": (
        "Some students sit in two sections of {course}, such as a lecture and its lab. Please"
        " check whether both are needed.",
        "بعض الطلاب مسجلون في شعبتين من {course}، كالمحاضرة والمعمل. يُرجى التحقق مما إذا كانت"
        " الشعبتان مطلوبتين.",
    ),
    "need_record": ("From their record: {problems}", "من سجل الطالب: {problems}"),
    "need_no_registration": (
        "No course is registered for them this term.",
        "لا يوجد مقرر مسجّل للطالب في هذا الفصل.",
    ),
    # What is on file is not enough
    "untimed": (
        "Class times are missing or incomplete for {courses}. Please check them by hand.",
        "مواعيد {courses} غير متوفرة أو غير مكتملة. يُرجى التحقق منها يدويًا.",
    ),
    "not_compared": (
        "Not compared, because class times are missing or incomplete: {sections}",
        "لم تُقارن لأن مواعيدها غير متوفرة أو غير مكتملة: {sections}",
    ),
    "might_do": (
        "{sections} might do if {courses} changes its section, but what is on file is not enough"
        " to be sure.",
        "قد تناسب {sections} إذا تغيّرت شعبة {courses}، لكن البيانات المتوفرة لا تكفي للتأكد من"
        " ذلك.",
    ),
    "other_side": (
        "Registered on the other side of the college: {sections}. Please check this by hand.",
        "التسجيل في شطر غير شطر الدراسة: {sections}. يُرجى التحقق من ذلك يدويًا.",
    ),
    "record_no_side": (
        "Their record does not say whether they study with the male or the female students.",
        "لا يوضح السجل شطر الدراسة (طلاب أو طالبات).",
    ),
    "record_no_programme": ("Their record names no programme.", "لا يوجد برنامج في السجل."),
    # The ways to give the place
    "ways_title": ("Ways to give the place", "طرق توفير المقعد"),
    # A verb would take the side of the student in Arabic, so there is none beside a name.
    "ways_for": ("{name} needs {course} · {hours}", "المطلوب {course} لـ{name} · {hours}"),
    "way_in": ("{course} in {section}", "{course} في {section}"),
    "way_alone": ("No other course changes", "لا يتغيّر أي مقرر آخر"),
    "way_with": ("{course} changes from {old} to {new}", "يتغيّر {course} من {old} إلى {new}"),
    "way_waiting": ("{time} waiting in the week", "الانتظار في الأسبوع: {time}"),
    "way_no_waiting": ("No waiting in the week", "لا انتظار في الأسبوع"),
    "show_all_ways": ("Show all {all} ways", "عرض كل الطرق ({all})"),
    "week_of": ("The week of {name}", "أسبوع {name}"),
    "key_new": ("added", "مضاف"),
    "key_chg": ("another section", "شعبة أخرى"),
    "key_own": ("as registered now", "كما هو مسجّل الآن"),
    "glance": ("At a glance", "نظرة سريعة"),
    "fact_hours": ("Hours", "الساعات"),
    "fact_waiting": ("Waiting in the week", "الانتظار في الأسبوع"),
    "what_changes": ("What changes", "ما الذي يتغيّر"),
    "stays": ("Stays the same: {courses}", "يبقى كما هو: {courses}"),
    "bar_free": (
        "{name} gets the place, and nobody has to move",
        "المقعد متاح لـ{name} دون نقل أحد",
    ),
    "bar_free_note": (
        "Please look at the seat in the portal first, then make the changes there.",
        "يُرجى التحقق من المقعد في البوابة أولًا، ثم إجراء التغييرات فيها.",
    ),
    "bar_unknown": ("Is there a free seat in {section}?", "هل يوجد مقعد شاغر في {section}؟"),
    "bar_unknown_note": (
        "Only the portal can tell. If there is none, somebody has to leave it first.",
        "لا يُعرف ذلك إلا من البوابة. وإن لم يوجد، فلا بد أن يتركها أحد أولًا.",
    ),
    "bar_full": (
        "First, {students} to leave {section}",
        "لا بد أن يترك {students} الشعبة {section} أولًا",
    ),
    "bar_full_note": (
        "The page lists who would gain by leaving it.",
        "تعرض الصفحة من يتحسن أسبوعهم بتركها.",
    ),
    "see_leave": ("See who could leave {section}", "عرض من يمكنه ترك {section}"),
    "see_ways": ("See the week with this place", "عرض الأسبوع مع هذا المقعد"),
    "need_not_covered": (
        "None of the students your roles cover has this number.",
        "لا يوجد طالب بهذا الرقم ضمن من تشملهم أدوارك.",
    ),
    # Who could leave
    "leave_title": ("Who could leave {section}?", "من يمكنه ترك الشعبة {section}؟"),
    "leave_checked": (
        "Checked with each student's real week: {students}",
        "الفحص على الأسبوع الفعلي لكل طالب: {students}",
    ),
    "leave_others": (
        "Not shown, because they are of other programmes: {students}",
        "لا تظهر أسماء طلاب البرامج الأخرى: {students}",
    ),
    "leave_not_covered": (
        "Not shown, because your roles do not cover them: {students}",
        "لا تظهر أسماء من لا تشملهم أدوارك: {students}",
    ),
    "none_covered": (
        "Your roles cover no student in {section}.",
        "لا يوجد في الشعبة {section} طالب تشمله أدوارك.",
    ),
    "none_of_yours": (
        "No student of your programmes is in {section}.",
        "لا يوجد في الشعبة {section} طالب من برامجك.",
    ),
    "no_times_here": (
        "Class times are missing or incomplete for {section}, so no week can be compared.",
        "مواعيد الشعبة {section} غير متوفرة أو غير مكتملة، فلا يمكن مقارنة الأسابيع.",
    ),
    "tied": (
        "{course} is a project or training. Its students stay with their supervisor, so the page"
        " suggests no move.",
        "{course} مشروع أو تدريب، ويبقى طلابه مع مشرفهم، لذا لا تقترح الصفحة أي نقل.",
    ),
    "to_label": ("Where may they move to?", "إلى أي شعبة؟"),
    "to_any": ("To any section", "إلى أي شعبة"),
    "to_one": ("Only to {section}", "إلى {section} فقط"),
    "groups_label": ("Groups of students", "مجموعات الطلاب"),
    "group_gain": ("Would gain", "يتحسن أسبوعهم"),
    "group_same": ("No difference", "لا فرق"),
    "group_lose": ("Would lose", "يسوء أسبوعهم"),
    "group_cannot": ("Cannot move", "لا يمكن نقلهم"),
    "order_gain": (
        "Best first: a free day counts most, then less waiting between classes. At most two"
        " courses change for anybody.",
        "الأفضل أولًا: اليوم الفارغ هو الأهم، ثم قلة الانتظار بين المحاضرات. ولا يتغيّر لأي"
        " طالب أكثر من مقررين.",
    ),
    "order_same": (
        "Their days on campus stay as many, and their waiting changes by less than half an hour"
        " in the week.",
        "يبقى عدد أيام الحضور كما هو، ولا يتغيّر الانتظار في الأسبوع إلا بأقل من نصف ساعة.",
    ),
    "order_lose": (
        "Their week would get worse, so the page does not suggest them.",
        "يسوء أسبوعهم بالانتقال، لذا لا تقترحهم الصفحة.",
    ),
    "order_cannot": (
        "The page found no move for them. The reason is beside each name.",
        "لم تجد الصفحة لهم نقلًا ممكنًا، والسبب موضّح أمام كل اسم.",
    ),
    "nothing_fits": (
        "Nothing fits, even if one other course changes its section too.",
        "لا تناسبهم أي شعبة، حتى إذا تغيّرت معها شعبة مقرر آخر.",
    ),
    "col_student": ("Student", "الطالب"),
    "col_change": ("What would change", "ما الذي يتغيّر"),
    "col_better": ("What gets better", "ما يتحسن"),
    "col_worse": ("What gets worse", "ما يسوء"),
    "col_why": ("Why no other section fits", "لماذا لا تناسبهم شعبة أخرى"),
    "nothing": ("Nothing", "لا شيء"),
    "by_hand": ("Check by hand", "يلزم التحقق يدويًا"),
    "shown_best": ("The best {shown} of {all}", "أفضل {shown} من {all}"),
    "shown_first": ("{shown} of {all}", "{shown} من {all}"),
    "show_all": ("Show all {all}", "عرض الكل ({all})"),
    "group_empty": ("Nobody is in this group.", "لا أحد في هذه المجموعة."),
    # Why a student cannot
    "why_no_other_section": (
        "No other section is open to them.",
        "لا توجد شعبة أخرى متاحة للطالب.",
    ),
    "why_not_open": ("{section} is not open to them.", "{section} غير متاحة للطالب."),
    "why_only_full": (
        "Every other section open to them is full.",
        "كل الشعب الأخرى المتاحة للطالب ممتلئة.",
    ),
    "why_full": ("{section} is full.", "{section} ممتلئة."),
    "why_two_sections": (
        "They are in two sections of the course: {sections}.",
        "الطالب مسجّل في شعبتين من المقرر: {sections}.",
    ),
    "why_clash": ("{section} clashes with {courses}", "{section} تتعارض مع {courses}"),
    "and_more": ("and {count} more", "و{count} غيرها"),
    # The chosen student
    "free_days": ("Free: {days}", "فارغ: {days}"),
    "no_free_day": ("No free day", "لا يوم فارغ"),
    "key_in_the_way": ("in the way", "سبب التعارض"),
    "day_label": ("Day", "اليوم"),
    "whole_week": ("The whole week", "الأسبوع كاملًا"),
    "no_classes": ("No classes", "لا محاضرات"),
    "online": ("Online", "عن بُعد"),
    "cmp_label": ("In one week", "في الأسبوع"),
    "cmp_now": ("Now", "الآن"),
    "cmp_after": ("After", "بعد النقل"),
    "cmp_days": ("On campus", "أيام الحضور"),
    "cmp_waiting": ("Waiting", "الانتظار"),
    "cmp_first": ("First class", "أول محاضرة"),
    "cmp_last": ("Last class ends", "انتهاء آخر محاضرة"),
    "said_better": ("(better)", "(أفضل)"),
    "said_worse": ("(worse)", "(أسوأ)"),
    "other_ways": ("Other ways for them", "خيارات أخرى للطالب"),
    "steps_title": ("If they say yes", "إذا وافق الطالب"),
    "step_ask": (
        "Nobody has asked them yet, so please ask them first.",
        "لم يُسأل الطالب بعد، ويُرجى سؤاله أولًا.",
    ),
    "step_look": (
        "Look in the portal for a free seat in {sections}.",
        "التحقق في البوابة من وجود مقعد شاغر في {sections}.",
    ),
    "step_section": ("{section} ({students})", "{section} ({students})"),
    "step_change_one": ("Make the change in the portal.", "إجراء التغيير في البوابة."),
    "step_change_two": (
        "Make both changes in the portal together, so that the week never clashes.",
        "إجراء التغييرين في البوابة معًا حتى لا يحدث تعارض.",
    ),
    "step_then": (
        "Register {name} in {section} at once, before somebody else takes the seat.",
        "تسجيل {name} في {section} مباشرة، قبل أن يُشغل المقعد.",
    ),
    "step_then_with": (
        "Change {course} of {name} from {old} to {new} and register them in {section}, both at"
        " once, before somebody else takes the seat.",
        "تغيير {course} لـ{name} من {old} إلى {new} مع التسجيل في {section} مباشرة، قبل أن يُشغل"
        " المقعد.",
    ),
    "step_still": (
        "Still to leave {section} before there is a place for {name}: {students}.",
        "يلزم أن يترك {section} أيضًا قبل توفر مقعد لـ{name}: {students}.",
    ),
    # What a move does to a week
    "days_free_1": ("{days} free", "يوم فارغ: {days}"),
    "days_free_2": ("{days} free", "يومان فارغان: {days}"),
    "days_free_3": ("{days} free", "أيام فارغة: {days}"),
    "days_fewer": ("{count} less on campus", "أيام الحضور أقل {count}"),
    "days_more": ("{count} more on campus: {days}", "أيام الحضور أكثر {count}: {days}"),
    "days_swapped": ("{new} in place of {old}", "{new} بدل {old}"),
    "waiting_less": ("{time} less waiting", "انتظار أقل {time}"),
    "waiting_more": ("{time} more waiting", "انتظار أطول {time}"),
    "first_class": ("First class {after}, now {now}", "أول محاضرة {after}، والآن {now}"),
    "last_class": ("Last class ends {after}, now {now}", "تنتهي آخر محاضرة {after}، والآن {now}"),
    "done_by": ("Done by {after}, now {now}", "تنتهي المحاضرات {after}، والآن {now}"),
}

#: The registrar's standing where it is worth knowing before a student is moved, in the words
#: of the advisors' own list (page-advisor-portfolio.js). Another one is shown as recorded.
STANDING: Mapping[str, tuple[str, str]] = {
    "ACTIVE WITH ACADEMIC WARNING 1": ("Academic warning 1", "إنذار أكاديمي 1"),
    "ACTIVE WITH ACADEMIC WARNING 2": ("Academic warning 2", "إنذار أكاديمي 2"),
    "ACTIVE WITH LAST ACADEMIC WARNING": ("Final academic warning", "إنذار أكاديمي أخير"),
    "ACTIVE-LAST WARNING EXCEPTION": ("Final warning (exception)", "إنذار أخير (استثناء)"),
}
_ORDINARY = frozenset({"", "ACTIVE", "GRADUATION EXPECTED"})

_STUDENTS = {
    "zero": "طلاب",
    "one": "طالب واحد",
    "two": "طالبان",
    "few": "طلاب",
    "many": "طالبًا",
    "other": "طالب",
}
#: After «في».
_SECTIONS = {
    "zero": "شعب",
    "one": "شعبة واحدة",
    "two": "شعبتين",
    "few": "شعب",
    "many": "شعبة",
    "other": "شعبة",
}
_DAYS = {
    "zero": "أيام",
    "one": "يوم واحد",
    "two": "يومان",
    "few": "أيام",
    "many": "يومًا",
    "other": "يوم",
}
_HOURS = {
    "zero": "ساعات",
    "one": "ساعة",
    "two": "ساعتان",
    "few": "ساعات",
    "many": "ساعة",
    "other": "ساعة",
}
_MINUTES = {
    "zero": "دقائق",
    "one": "دقيقة",
    "two": "دقيقتان",
    "few": "دقائق",
    "many": "دقيقة",
    "other": "دقيقة",
}
#: The same three after «بـ», where the dual is another word.
_DAYS_BY = {**_DAYS, "one": "يوم", "two": "يومين"}
_HOURS_BY = {**_HOURS, "two": "ساعتين"}
_MINUTES_BY = {**_MINUTES, "two": "دقيقتين"}


def strings(language: str) -> dict[str, str]:
    """Every page string without placeholders, in ``language``, for templates."""
    return {key: _pick(pair, language) for key, pair in STRINGS.items() if "{" not in pair[0]}


def text(key: str, language: str, **params: object) -> SafeString:
    return _render(_pick(STRINGS[key], language), params)


def plain(key: str, language: str, **params: object) -> str:
    """One page string as plain text, for a <title>."""
    return _pick(STRINGS[key], language).format(**{k: str(v) for k, v in params.items()})


# ---------------------------------------------------------------------------
# Counted things
# ---------------------------------------------------------------------------


def students_text(n: int, language: str) -> str:
    return _count(n, ("student", "students"), _STUDENTS, language)


def have_to_leave(n: int, language: str, *, at_least: bool = False) -> str:
    """ "one student has" or "at least 3 students have", which "to leave it" follows."""
    if language == "ar":
        counted = students_text(n, language)
    else:
        counted = "one student has" if n == 1 else f"{n} students have"
    return text("at_least", language, students=counted) if at_least else counted


def sections_text(n: int, language: str) -> str:
    return _count(n, ("section", "sections"), _SECTIONS, language)


def days_text(n: int, language: str) -> str:
    return _count(n, ("day", "days"), _DAYS, language) if n else _pick(STRINGS["none"], language)


def duration(minutes: int, language: str) -> str:
    """ "2 h 50 min". No time at all is "none"."""
    if minutes <= 0:
        return _pick(STRINGS["none"], language)
    return _duration(minutes, language, _HOURS, _MINUTES)


def _duration(
    minutes: int, language: str, hours_ar: Mapping[str, str], minutes_ar: Mapping[str, str]
) -> str:
    hours, left = divmod(minutes, 60)
    if language != "ar":
        return " ".join(
            part for part in (f"{hours} h" if hours else "", f"{left} min" if left else "") if part
        )
    parts = [arabic_count(hours, dict(hours_ar)) if hours else ""]
    parts.append(arabic_count(left, dict(minutes_ar)) if left else "")
    return " و".join(part for part in parts if part)


def _by(counted: str) -> str:
    """«بيومين», «بـ3 أيام»: «ب» joins a word and takes a line before a numeral."""
    return f"بـ{counted}" if counted[:1].isdigit() else f"ب{counted}"


def _days_by(n: int, language: str) -> str:
    return _by(arabic_count(n, dict(_DAYS_BY))) if language == "ar" else days_text(n, language)


def _time_by(minutes: int, language: str) -> str:
    if language != "ar":
        return _duration(minutes, language, _HOURS, _MINUTES)
    return _by(_duration(minutes, language, _HOURS_BY, _MINUTES_BY))


# ---------------------------------------------------------------------------
# People, days and sections
# ---------------------------------------------------------------------------


def person(who: Person) -> SafeString:
    """A student inside a sentence: their name, or their number where none is on file."""
    return staff_copy.person(person_name(who.name) or who.id)


def linked_person(who: Person, url: str, *, programme: bool) -> SafeString:
    """The same as the link to their record, and the programme after it."""
    name = format_html('<a href="{}">{}</a>', url, person(who))
    return format_html("{} ({})", name, bdi(who.programme)) if programme and who.programme else name


def course_title(name: object) -> SafeString:
    """What a course is called, inside a sentence."""
    return staff_copy.person(course_name(name))


def standing(status: str, language: str) -> str:
    """The student's standing when it is out of the ordinary, else ''."""
    recorded = " ".join(str(status or "").split())
    key = recorded.upper()
    if key in _ORDINARY:
        return ""
    return _pick(STANDING[key], language) if key in STANDING else recorded


def joined(items: Iterable[object], language: str, *, last: str = "and") -> SafeString:
    """ "M2, M12 and M15", or with ``last`` "M2, M12 or M15"."""
    return listed(items, language, last=_pick(STRINGS[last], language))


def day_names(days: Iterable[int], language: str) -> SafeString:
    """ "Sunday and Wednesday"."""
    # A day's name is a word of the language, so it is not set apart like a code.
    names = [format_html("{}", shared.day_label(DAYS[day], language)) for day in days]
    return joined(names, language)


def free_days_text(facts: Facts, language: str) -> SafeString:
    """The weekdays without a class on campus."""
    free = [day for day in WEEKDAYS if day not in facts.days]
    if not free:
        return text("no_free_day", language)
    return text("free_days", language, days=day_names(free, language))


def labels(sections: Iterable[Section], language: str, *, last: str = "and") -> SafeString:
    return joined([section.label for section in sections], language, last=last)


def course_codes(courses: Iterable[str], language: str, *, last: str = "and") -> SafeString:
    return joined([code_of(course) for course in courses], language, last=last)


def times_lines(meetings: Sequence[Mapping[str, object]], language: str) -> list[SafeString]:
    """When a section meets, with a line for each hour: "Mon, Wed 10:30–11:45"."""
    hours: dict[tuple[object, ...], list[Mapping[str, object]]] = {}
    for m in meetings:
        hours.setdefault((m["start"], m["end"], m["online"]), []).append(m)
    return [times_html(held, language) for held in hours.values()] or [times_html((), language)]


# ---------------------------------------------------------------------------
# What a move does to a week
# ---------------------------------------------------------------------------


def _days_of(way: Way[Any]) -> tuple[list[int], list[int]]:
    """The days that are over with, and the days that come instead."""
    now, after = way.now.days, way.after.days
    return [day for day in now if day not in after], [day for day in after if day not in now]


def better(way: Way[Any], language: str) -> list[SafeString]:
    gone, come = _days_of(way)
    lines = []
    if gone and not come:
        key = f"days_free_{min(len(gone), 3)}"
        lines.append(text(key, language, days=day_names(gone, language)))
    elif way.fewer_days > 0:
        lines.append(text("days_fewer", language, count=_days_by(way.fewer_days, language)))
    if way.less_waiting >= HARDLY:
        lines.append(text("waiting_less", language, time=_time_by(way.less_waiting, language)))
    if way.later_start >= CLEAR_HOUR:
        lines.append(_moment("first_class", way.after.first, way.now.first, language))
    if way.later_end <= -CLEAR_HOUR:
        lines.append(_moment("done_by", way.after.last, way.now.last, language))
    return lines


def worse(way: Way[Any], language: str) -> list[SafeString]:
    gone, come = _days_of(way)
    lines = []
    if gone and come:
        lines.append(
            text(
                "days_swapped",
                language,
                new=day_names(come, language),
                old=day_names(gone, language),
            )
        )
    elif come:
        count = _days_by(len(come), language)
        lines.append(text("days_more", language, count=count, days=day_names(come, language)))
    if way.less_waiting <= -HARDLY:
        lines.append(text("waiting_more", language, time=_time_by(-way.less_waiting, language)))
    if way.later_end >= HARDLY:
        lines.append(_moment("last_class", way.after.last, way.now.last, language))
    if way.later_start <= -HARDLY:
        lines.append(_moment("first_class", way.after.first, way.now.first, language))
    return lines


def _moment(key: str, after: int | None, now: int | None, language: str) -> SafeString:
    return text(key, language, after=clock_text(after), now=clock_text(now))


def clock_text(minutes: int | None) -> SafeString:
    return bdi("—" if minutes is None else clock_of(minutes))


# ---------------------------------------------------------------------------
# What cannot be done, and what cannot be told
# ---------------------------------------------------------------------------


def why_not(
    verdict: moves.Verdict, course: str, only: Section | None, language: str
) -> list[SafeString]:
    """Why a student has no way out of the course's section, line by line."""
    person, why = verdict.person, verdict.why_not
    lines = [clash_text(blocked, language) for blocked in verdict.blocked]
    if len(lines) > CLASHES_SAID + 1:
        more = text("and_more", language, count=len(lines) - CLASHES_SAID)
        lines = [*lines[:CLASHES_SAID], more]
    if why == moves.TWO_SECTIONS:
        held = labels(person.week[course], language)
        lines.append(text("why_two_sections", language, sections=held))
    elif why == moves.OTHER_SIDE:
        lines.append(other_side(person, language))
    elif why in (moves.NO_OTHER_SECTION, moves.ONLY_FULL):
        if only is None:
            lines.append(text(f"why_{why}", language))
        else:
            key = "why_full" if why == moves.ONLY_FULL else "why_not_open"
            lines.append(text(key, language, section=bdi(only.label)))
        if why == moves.NO_OTHER_SECTION:
            lines += record_gaps(person, language)
    if verdict.unknown:
        lines.append(not_compared(verdict.unknown, language))
    return lines + might_do(verdict.blocked, language)


def record_gaps(person: Person, language: str) -> list[SafeString]:
    """What the student's record leaves out, and no section can be open to them without."""
    needed = (("record_no_side", person.side), ("record_no_programme", person.programme))
    return [text(key, language) for key, recorded in needed if not recorded]


def not_compared(sections: Iterable[Section], language: str) -> SafeString:
    return text("not_compared", language, sections=labels(sections, language))


def might_do(blocked: Iterable[moves.Blocked], language: str) -> list[SafeString]:
    """The sections nobody can be sure of, with a line for each set of courses it hangs on."""
    hangs_on: dict[tuple[str, ...], list[Section]] = {}
    for one in blocked:
        if one.perhaps:
            hangs_on.setdefault(one.perhaps, []).append(one.section)
    return [
        text(
            "might_do",
            language,
            sections=labels(sections, language, last="or"),
            courses=course_codes(courses, language, last="or"),
        )
        for courses, sections in hangs_on.items()
    ]


def other_side(person: Person, language: str) -> SafeString:
    held = joined([f"{code_of(s.course)} {s.label}" for s in person.misplaced], language)
    return text("other_side", language, sections=held)


def by_hand(person: Person, language: str) -> list[SafeString]:
    """What has to be checked before anything that is said of this student's week is believed."""
    lines = []
    if person.untimed:
        lines.append(text("untimed", language, courses=course_codes(person.untimed, language)))
    if person.misplaced:
        lines.append(other_side(person, language))
    return lines


def clash_text(blocked: moves.Blocked, language: str) -> SafeString:
    """ "M1 clashes with COE211 and STAT301"."""
    return text(
        "why_clash",
        language,
        section=bdi(blocked.section.label),
        courses=course_codes(blocked.courses, language),
    )
