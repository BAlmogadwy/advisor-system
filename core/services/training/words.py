"""The words of the training letters, in English and Arabic, beside the shared ones.

Everything a student, the committee or a head of department reads on these pages is here. A line
about a request is written so that both sides can read it.
"""

from __future__ import annotations

from collections.abc import Mapping

from core.services.extensions.base import Words
from core.services.extensions.words import SHARED, Deck
from core.services.student_home_cards import arabic_count

_REFUSED: Mapping[str, Words] = {
    "NOT_OFFERED": (
        "Your department does not offer training letters here now.",
        "خدمة خطابات التدريب غير متاحة لبرنامجك حاليًا.",
    ),
    "LETTERS_CLOSED": (
        "Letters cannot be asked for now.",
        "طلب الخطابات غير متاح الآن.",
    ),
    "SAME_LETTER": (
        "This letter is already asked for: {reference}.",
        "سبق طلب هذا الخطاب برقم {reference}.",
    ),
    "LOOK_UP_FIRST": (
        "A condition is missing in our copy. Look it up in the portal, then tick the box.",
        "أحد الشروط غير مكتمل في نسختنا. يُرجى التحقق من البوابة، ثم تحديد الخانة.",
    ),
    "OTHER_SUMMER": (
        "This request is for another summer than the one that is set now. Send it back, so that it"
        " can be sent for the new one.",
        "هذا الطلب لصيف غير الصيف المحدد الآن، ويُرجى إعادته ليُرسَل للصيف الجديد.",
    ),
    "OTHER_PROGRAMME": (
        "This request is for the programme you were in before, so it cannot be sent again.",
        "هذا الطلب لبرنامجك السابق، ولا يمكن إعادة إرساله.",
    ),
    "NOTHING_PICKED": ("Choose at least one letter.", "يُرجى تحديد خطاب واحد على الأقل."),
}

_FIELDS: Mapping[str, Words] = {
    "OVER_BEFORE_CLOSING": (
        "Letters would end before the last day to ask for one.",
        "تنتهي صلاحية الخطابات قبل آخر يوم لطلبها.",
    ),
    "OTHER_SUMMER": (
        "This day is far from the summer that is chosen.",
        "هذا التاريخ بعيد عن الصيف المحدد.",
    ),
    "COURSE_NOT_IN_PLAN": ("Not in this study plan.", "غير موجود في هذه الخطة الدراسية."),
    "NO_PROGRAMME": (
        "Choose at least one programme.",
        "يُرجى تحديد برنامج واحد على الأقل.",
    ),
}

_STUDENT: Mapping[str, Words] = {
    "title": ("Training letters", "خطابات التدريب"),
    "back_to_mine": ("My requests", "طلباتي"),
    "summer": ("Summer {year} ({gregorian})", "صيف {year}هـ ({gregorian}م)"),
    "open_until": ("Letters can be asked for until {day}.", "يمكن طلب الخطابات حتى {day}."),
    "opens_on": ("Letters open on {day}.", "يبدأ طلب الخطابات في {day}."),
    "closed_on": ("Letters closed on {day}.", "انتهى طلب الخطابات في {day}."),
    # The conditions, for both sides
    "met": ("The conditions are met", "الشروط مكتملة"),
    "soon": (
        "The conditions can be met before the summer",
        "يمكن اكتمال الشروط قبل الصيف",
    ),
    "missing": ("A condition is missing", "أحد الشروط غير مكتمل"),
    "cond_hours": ("{have} of {need} hours", "{have} من {need} ساعة"),
    "cond_hours_about": (
        "Hours passed and hours registered now. The rest can come from the terms before the summer.",
        "تشمل الساعات المجتازة والمسجّلة حاليًا، ويمكن إكمال الباقي في الفصول السابقة للصيف.",
    ),
    "cond_course_met": ("{course}: passed or registered", "{course}: مجتاز أو مسجّل"),
    "cond_course_soon": (
        "{course}: still to be registered before the summer",
        "{course}: يلزم تسجيله قبل الصيف",
    ),
    "cond_course_missing": (
        "{course}: not passed and not registered",
        "{course}: غير مجتاز وغير مسجّل",
    ),
    "cond_passed": ("{course}: already passed", "{course}: سبق اجتيازه"),
    "cond_letters": (
        "{have} letters already for this summer",
        "عدد الخطابات لهذا الصيف: {have}",
    ),
    "cond_programme": (
        "The programme in the record has changed to {programme}",
        "تغيّر البرنامج في السجل إلى {programme}",
    ),
    "copy_older": (
        "Our copy of the record can be older than the university portal.",
        "قد تكون نسختنا من السجل أقدم من بوابة الجامعة.",
    ),
    # The form
    "ask": ("Ask for a letter", "طلب خطاب"),
    "ask_another": ("Ask for another letter", "طلب خطاب آخر"),
    "ask_anyway": ("Ask anyway", "إرسال الطلب رغم ذلك"),
    "asks_legend": ("Why should it still be approved?", "ما سبب إرسال الطلب؟"),
    "asks_CORRECTION": ("The portal shows more", "البوابة تعرض بيانات أحدث"),
    "asks_CORRECTION_more": ("The committee looks it up.", "تتحقق اللجنة من ذلك."),
    "asks_EXCEPTION": ("I ask for an exception", "أطلب استثناءً"),
    "asks_EXCEPTION_more": ("The head of department decides.", "يبتّ فيه رئيس القسم."),
    "reason": ("Explain it in one or two lines", "التوضيح في سطر أو سطرين"),
    "reason_hint": (
        "For example: the portal shows 101 hours.",
        "مثال: تعرض البوابة 101 ساعة.",
    ),
    "name_ar": ("Full name in Arabic", "الاسم الكامل بالعربية"),
    "name_ar_hint": ("Printed together with {name}", "يُطبع مع الاسم {name}"),
    "to_legend": ("Who is it for?", "لمن يوجَّه الخطاب؟"),
    "to_anybody": ("Any company", "أي جهة تدريب"),
    "to_anybody_more": (
        "“To whom it may concern”. One letter for all.",
        "«إلى من يهمه الأمر»، ويصلح لجميع الجهات.",
    ),
    "to_named": ("One company by name", "جهة محددة بالاسم"),
    "to_named_more": (
        "When a company wants its name on it.",
        "عندما تشترط الجهة ذكر اسمها.",
    ),
    "organisation": ("Name of the company", "اسم الجهة"),
    "organisation_hint": ("As it should be printed", "كما يُراد طباعته"),
    "due_on": ("Last day the company takes it", "آخر موعد لتسليمه للجهة"),
    "due_on_hint": ("The nearest day is answered first", "يبدأ الرد بالأقرب موعدًا"),
    "letter_as": ("The letter as it will look", "شكل الخطاب بعد إصداره"),
    "letter_alt": (
        "Picture of the letter with the details of this form",
        "صورة الخطاب بالبيانات المكتوبة في هذا النموذج",
    ),
    "letter_larger": ("Open it larger", "عرض أكبر"),
    "letter_failed": (
        "The picture could not be drawn now. The request can still be sent.",
        "تعذّر عرض الصورة الآن، ويمكن إرسال الطلب.",
    ),
    "send": ("Send the request", "إرسال الطلب"),
    "send_again": ("Send it again", "إعادة الإرسال"),
    "answers_when": (
        "The committee answers Sunday to Thursday.",
        "ترد اللجنة من الأحد إلى الخميس.",
    ),
    # A request, as its student sees it
    "state_COMMITTEE": ("With the training committee", "لدى لجنة التدريب"),
    "state_HEAD": ("With the head of department", "لدى رئيس القسم"),
    "state_SENT_BACK": ("Came back for a correction", "أُعيد للتصحيح"),
    "state_READY": ("Ready", "جاهز"),
    "state_REFUSED": ("Not approved", "غير معتمد"),
    "state_CANCELLED": ("Cancelled", "ملغى"),
    "state_WITHDRAWN": ("Withdrawn", "مسحوب"),
    "state_OVER": ("Ended", "انتهت صلاحيته"),
    "sent_on": ("Sent {day}.", "أُرسل في {day}."),
    "for_summer": ("Now it is for {summer}.", "أصبح الطلب من أجل {summer}."),
    "valid_until": ("Valid until {day}.", "صالح حتى {day}."),
    "ended_on": ("Its last day was {day}.", "انتهت صلاحيته في {day}."),
    "withdrawn_on": (
        "The department withdrew it on {day}. Please do not use it.",
        "سحبه القسم في {day}، ولا يُعتد به.",
    ),
    "open_letter": ("Open the letter (PDF)", "فتح الخطاب (PDF)"),
    "cancel": ("Cancel the request", "إلغاء الطلب"),
    "cancel_yes": ("Yes, cancel it", "نعم، إلغاء الطلب"),
    "new": ("New", "جديد"),
    "earlier": ("Earlier", "السابقة"),
    "notice_SENT": ("Sent. Its number is {reference}.", "أُرسل الطلب، ورقمه {reference}."),
    "notice_READY": ("The letter is ready.", "الخطاب جاهز."),
    "notice_AGAIN": ("Sent again.", "أُعيد إرسال الطلب."),
    "notice_CANCELLED": ("The request is cancelled.", "أُلغي الطلب."),
    # The line on the home page
    "home_READY": ("Your training letter is ready", "خطاب التدريب جاهز"),
    "home_SENT_BACK": (
        "Your training letter needs a correction",
        "طلب خطاب التدريب يحتاج إلى تصحيح",
    ),
    "home_REFUSED": ("Your training letter has an answer", "صدر الرد على طلب خطاب التدريب"),
    "home_WITHDRAWN": ("A training letter was withdrawn", "سُحب خطاب تدريب"),
    "home_to": ("Letter: {to}", "الخطاب: {to}"),
    "home_open": ("Open training letters", "فتح خطابات التدريب"),
}

#: Why a request comes back or is refused. The student and the committee read the same words.
_REASONS: Mapping[str, Words] = {
    "back_name": ("The Arabic name needs a correction", "الاسم بالعربية يحتاج إلى تصحيح"),
    "back_organisation": (
        "The name of the company needs a correction",
        "اسم الجهة يحتاج إلى تصحيح",
    ),
    "back_record": ("The portal does not show it", "البوابة لا تعرض ما ذُكر"),
    "back_reason": ("The reason needs more detail", "السبب يحتاج إلى توضيح"),
    "back_summer": (
        "It was for another summer: please send it again",
        "كان الطلب لصيف آخر، ويُرجى إعادة إرساله",
    ),
    "back_other": ("Another reason", "سبب آخر"),
    "refuse_conditions": ("The conditions are not met", "الشروط غير مكتملة"),
    "refuse_organisation": (
        "The company does not fit the training",
        "الجهة غير مناسبة للتدريب",
    ),
    "refuse_twice": ("The same letter was asked for twice", "تكرر طلب الخطاب نفسه"),
    "refuse_other": ("Another reason", "سبب آخر"),
}

_STAFF: Mapping[str, Words] = {
    "tabs": ("Requests by who has them", "الطلبات حسب حالتها"),
    "tab_approve": ("To approve", "بانتظار الاعتماد"),
    "tab_decide": ("Needs a decision", "تحتاج إلى قرار"),
    "tab_student": ("With the student", "لدى الطالب"),
    "tab_done": ("Issued", "الصادرة"),
    "tab_all": ("All", "الكل"),
    "empty_approve": ("Nothing waits for approval.", "لا توجد طلبات بانتظار الاعتماد."),
    "empty_decide": ("Nothing needs a decision.", "لا توجد طلبات تحتاج إلى قرار."),
    "empty_student": ("Nothing came back to a student.", "لا توجد طلبات معادة للتصحيح."),
    "empty_done": ("No letter was issued yet.", "لم يصدر أي خطاب بعد."),
    "empty_all": ("Nobody asked for a letter yet.", "لا توجد طلبات بعد."),
    "empty_found": ("Nothing was found.", "لا توجد نتائج."),
    "find_label": ("Name, number, company", "الاسم أو الرقم أو الجهة"),
    "filters": ("Filters", "عوامل التصفية"),
    "filter_apply": ("Apply", "تطبيق"),
    "filter_clear": ("Clear the filters", "مسح عوامل التصفية"),
    "chip_off": ("Take this filter off", "إزالة هذه التصفية"),
    "all_programmes": ("All programmes", "كل البرامج"),
    "side": ("Men or women", "الشطر"),
    "both_sides": ("Men and women", "الطلاب والطالبات"),
    "men": ("Men", "الطلاب"),
    "women": ("Women", "الطالبات"),
    "col_reference": ("Reference", "الرقم المرجعي"),
    "col_student": ("Student", "الطالب/الطالبة"),
    "col_to": ("Addressed to", "موجّه إلى"),
    "col_due": ("Last day", "آخر موعد"),
    "col_for": ("For", "الفترة"),
    "col_conditions": ("Conditions", "الشروط"),
    "short_met": ("Met", "مكتملة"),
    "short_soon": ("Before the summer", "قبل الصيف"),
    "short_missing": ("Not met", "غير مكتملة"),
    "col_asks": ("Asks for", "المطلوب"),
    "wants_CORRECTION": ("A look in the portal", "التحقق من البوابة"),
    "wants_EXCEPTION": ("An exception", "استثناء"),
    "col_waits": ("Waits", "مدة الانتظار"),
    "col_back": ("Why it came back", "سبب الإعادة"),
    "col_issued": ("Issued", "الإصدار"),
    "col_state": ("State", "الحالة"),
    "waits_today": ("Since today", "منذ اليوم"),
    "due_days": ("in {days}", "بعد {days}"),
    "due_today": ("today", "اليوم"),
    "due_past": ("passed", "مضى"),
    "pick": ("Choose", "التحديد"),
    "pick_all": ("Choose all", "تحديد الكل"),
    "selected": ("Chosen:", "المحددة:"),
    "approve_picked": ("Approve the chosen", "اعتماد المحددة"),
    "pages": ("Pages", "الصفحات"),
    "beside": ("The chosen request", "الطلب المختار"),
    "open_request": ("Open the request", "فتح الطلب"),
    "close": ("Close", "إغلاق"),
    "sure_title": ("Issue {letters}?", "إصدار {letters}؟"),
    "sure_about": (
        "Each one is signed and stamped, and the student can open it at once.",
        "يصدر كل خطاب بالتوقيع والختم، ويمكن للطالب فتحه فورًا.",
    ),
    "sure_yes": ("Issue them", "إصدار الخطابات"),
    "report_done": ("{letters} issued.", "صدر {letters}."),
    "report_left": ("Not issued:", "لم يصدر:"),
    "no_signature": ("Letters cannot be issued: {why}.", "لا يمكن إصدار الخطابات: {why}."),
    "why_NONE": ("the department has no signature yet", "لا يوجد توقيع للقسم"),
    "why_NOT_YET": (
        "the signature starts on a later day",
        "لم يحن تاريخ بداية التوقيع",
    ),
    "why_ENDED": ("the signature has ended", "انتهت مدة التوقيع"),
    "why_OWNER_LEFT": (
        "the owner of the signature is no longer the head",
        "صاحب التوقيع لم يعد رئيسًا للقسم",
    ),
    "to_settings": ("Open the settings", "فتح الإعدادات"),
    # One request
    "name_record": ("Name in the record", "الاسم في السجل"),
    "name_known": (
        "The Arabic name is the one of an earlier letter",
        "الاسم بالعربية مطابق لخطاب سابق",
    ),
    "number": ("University number", "الرقم الجامعي"),
    "programme": ("Programme", "البرنامج"),
    "sent": ("Sent", "الإرسال"),
    "conditions_today": ("Conditions today", "الشروط اليوم"),
    "says_CORRECTION": (
        "The request says that the portal shows more",
        "يفيد الطلب بأن البوابة تعرض بيانات أحدث",
    ),
    "says_EXCEPTION": ("The request is for an exception", "الطلب استثناء"),
    "looked_up": (
        "I looked in the portal: the conditions are met there",
        "تحققت من البوابة: الشروط مكتملة فيها",
    ),
    "approve": ("Approve and issue", "اعتماد وإصدار"),
    "approve_exception": ("Grant the exception and issue", "منح الاستثناء وإصدار الخطاب"),
    "head_decides": (
        "An exception is decided by the head of department.",
        "يبتّ رئيس القسم في طلبات الاستثناء.",
    ),
    "only_reads": ("Your role can read this request only.", "دورك يتيح الاطلاع على الطلب فقط."),
    "correct": ("Correct the name or the company", "تصحيح الاسم أو الجهة"),
    "correct_name": ("Correct the name", "تصحيح الاسم"),
    "correct_go": ("Save the correction", "حفظ التصحيح"),
    "send_back": ("Send back", "إعادة للتصحيح"),
    "send_back_go": ("Send it back", "إعادة الطلب"),
    "refuse": ("Do not approve", "عدم الاعتماد"),
    "refuse_go": ("Close it without a letter", "إغلاق الطلب بلا خطاب"),
    "why": ("Reason", "السبب"),
    "why_pick": ("Choose a reason", "اختيار السبب"),
    "note": ("Message to the student", "رسالة للطالب"),
    "withdraw": ("Withdraw this letter", "سحب هذا الخطاب"),
    "withdraw_about": (
        "Whoever checks it is told at once that it does not count. The student reads the reason.",
        "تظهر صفحة التحقق فورًا أنه غير ساري، ويظهر السبب للطالب.",
    ),
    "withdraw_go": ("Withdraw it", "سحب الخطاب"),
    "open_pdf": ("Open the PDF", "فتح ملف PDF"),
    "letter_now": ("The letter", "الخطاب"),
    "letter_now_alt": ("Picture of this letter", "صورة هذا الخطاب"),
    "history": ("History", "سجل الطلب"),
    "event_SENT": ("Sent by the student", "إرسال الطلب"),
    "event_SENT_AGAIN": ("Corrected and sent again", "تصحيح الطلب وإعادة إرساله"),
    "event_CANCELLED": ("Cancelled by the student", "إلغاء الطلب"),
    "event_CORRECTED": ("Corrected by {name}", "تصحيح بواسطة {name}"),
    "event_SENT_BACK": ("Sent back by {name}", "إعادة للتصحيح بواسطة {name}"),
    "event_REFUSED": ("Not approved by {name}", "عدم اعتماد بواسطة {name}"),
    "event_APPROVED": ("Approved and issued by {name}", "اعتماد وإصدار بواسطة {name}"),
    "event_APPROVED_itself": (
        "Issued at once: every condition was met",
        "إصدار مباشر لاكتمال الشروط",
    ),
    "event_WITHDRAWN": ("Letter withdrawn by {name}", "سحب الخطاب بواسطة {name}"),
    "changed_name_ar": ("Name", "الاسم"),
    "changed_organisation": ("Company", "الجهة"),
    "was_now": ("{before} is now {after}", "من {before} إلى {after}"),
    "staff_ISSUED": ("{reference} is issued.", "صدر الخطاب {reference}."),
    "staff_SENT_BACK": ("{reference} went back to the student.", "أُعيد الطلب {reference} للتصحيح."),
    "staff_REFUSED": (
        "{reference} is closed without a letter.",
        "أُغلق الطلب {reference} بلا خطاب.",
    ),
    "staff_WITHDRAWN": ("The letter is withdrawn.", "سُحب الخطاب."),
    "staff_CORRECTED": ("The correction is saved.", "حُفظ التصحيح."),
}

_SETTINGS: Mapping[str, Words] = {
    "set_title": ("Training letters: settings", "إعدادات خطابات التدريب"),
    "set_to_switch": ("Switch it on", "الانتقال إلى التفعيل"),
    "set_saved": ("Saved.", "تم الحفظ."),
    "set_todo": ("To do", "غير مكتمل"),
    "set_dates": ("Summer and dates", "الصيف والتواريخ"),
    "set_period": ("Summer", "الصيف"),
    "set_opens": ("Letters can be asked for from", "بداية طلب الخطابات"),
    "set_closes": ("Last day to ask for one", "آخر يوم لطلبها"),
    "set_until": ("Letters are valid until", "الخطابات صالحة حتى"),
    "set_rules": ("Conditions of each programme", "شروط كل برنامج"),
    "set_rules_about": (
        "Filled in from the study plans. They are printed on the letter too.",
        "البيانات مأخوذة من الخطط الدراسية، وتُطبع في الخطاب أيضًا.",
    ),
    "set_offered": ("Its students can ask", "متاح لطلابه"),
    "set_course": ("Training course", "مقرر التدريب"),
    "set_hours": ("Hours of study needed", "الساعات الدراسية المطلوبة"),
    "set_needed": ("Courses needed", "المقررات المطلوبة"),
    "set_training_hours": ("Hours of training", "ساعات التدريب"),
    "set_weeks": ("Weeks, at least", "عدد الأسابيع على الأقل"),
    "set_fields": ("Fields of training", "مجالات التدريب"),
    "set_text": ("Text of the letter", "نص الخطاب"),
    "set_text_about": (
        "The student's details stand between the two parts and are filled in by themselves.",
        "تظهر بيانات الطالب بين الجزأين، وتُعبأ تلقائيًا.",
    ),
    "set_department_line": ("Name of the department on top", "اسم القسم في أعلى الخطاب"),
    "set_before": ("Before the student's details", "قبل بيانات الطالب"),
    "set_after": ("After them, with how to reach the department", "بعدها، مع وسيلة التواصل"),
    "set_work": ("How it works", "طريقة العمل"),
    "set_note": ("Note on the student's page", "تنبيه يظهر في صفحة الطالب"),
    "set_at_once": (
        "Issue letters for any company at once",
        "إصدار الخطابات العامة مباشرة",
    ),
    "set_at_once_about": (
        "Only when every condition is met and the Arabic name was approved before.",
        "عند اكتمال جميع الشروط واعتماد الاسم بالعربية سابقًا فقط.",
    ),
    "set_people": ("Training committee", "لجنة التدريب"),
    "set_people_none": (
        "Nobody has this role yet. You can approve the letters yourself.",
        "لم يُسند هذا الدور إلى أحد بعد، ويمكنك اعتماد الخطابات بنفسك.",
    ),
    "set_people_how": (
        "The system administrator gives the role on the People page.",
        "يسند مدير النظام هذا الدور من صفحة الحسابات والأدوار.",
    ),
    "set_letter": ("The letter with these settings", "الخطاب بهذه الإعدادات"),
    "set_letter_alt": (
        "Picture of a letter for an invented student",
        "صورة خطاب ببيانات افتراضية",
    ),
    "set_letter_failed": (
        "The letter could not be drawn. A field may be wrong, or the text too long for one page.",
        "تعذّر عرض الخطاب. قد يكون أحد الحقول غير صحيح، أو النص أطول من صفحة واحدة.",
    ),
    "example_title": ("As a student sees it", "كما يراها الطالب"),
    "example_about": (
        "The student is invented, and nothing can be sent from here.",
        "البيانات افتراضية، ولا يمكن الإرسال من هنا.",
    ),
    "example_name": ("EXAMPLE STUDENT NAME", "EXAMPLE STUDENT NAME"),
    "example_name_ar": ("الاسم الكامل بالعربية", "الاسم الكامل بالعربية"),
}

WORDS = Deck(
    SHARED,
    {f"refused_{code}": words for code, words in _REFUSED.items()},
    {f"field_{code}": words for code, words in _FIELDS.items()},
    _STUDENT,
    _REASONS,
    _STAFF,
    _SETTINGS,
)

_LETTERS = {
    "zero": "خطابات",
    "one": "خطاب واحد",
    "two": "خطابان",
    "few": "خطابات",
    "many": "خطابًا",
    "other": "خطاب",
}
_DAYS = {
    "zero": "أيام",
    "one": "يوم واحد",
    "two": "يومان",
    "few": "أيام",
    "many": "يومًا",
    "other": "يوم",
}


def letters_said(count: int, language: str, *, after: bool = False) -> str:
    """3 letters, 3 خطابات. ``after``: behind a word that rules it, as in إصدار خطابين."""
    if language == "ar":
        return arabic_count(count, {**_LETTERS, "two": "خطابين"} if after else _LETTERS)
    return f"{count} letter" if count == 1 else f"{count} letters"


def days_said(count: int, language: str, *, after: bool = False) -> str:
    """3 days, 3 أيام"""
    if language == "ar":
        return arabic_count(count, {**_DAYS, "two": "يومين"} if after else _DAYS)
    return f"{count} day" if count == 1 else f"{count} days"


__all__ = ["WORDS", "days_said", "letters_said"]
