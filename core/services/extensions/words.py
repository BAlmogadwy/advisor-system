"""The words of the extensions, in English and Arabic, each once.

An extension has a deck of its own that begins with this one. A view asks for a sentence by its
key; a template reads ``t.key``. A key that is missing in a language fails a test.

ARABIC STYLE. The wording does not depend on whether the reader is a man or a woman: a request is
«يُرجى» with a verbal noun, a button is a verbal noun, and a person is named by their part.
"""

from __future__ import annotations

from collections.abc import Mapping

from django.utils.html import conditional_escape, format_html
from django.utils.safestring import SafeString

from core.services.extensions.base import Refused, Words
from core.services.extensions.pictures import MAX_BYTES, MIN_ROOM_MM


class Deck:
    """Sentences by their keys. A value is escaped where it is put in, unless the caller made
    markup of it (``timetable_feedback_copy.bdi``)."""

    def __init__(self, *tables: Mapping[str, Words]) -> None:
        self.words: dict[str, Words] = {}
        for table in tables:
            self.words.update(table)

    def text(self, key: str, language: str, **said: object) -> SafeString:
        sentence = self.words[key][language == "ar"]
        # format_html() without a value is an error in Django 6.
        return format_html(sentence, **said) if said else conditional_escape(sentence)

    def strings(self, language: str) -> dict[str, str]:
        """Every sentence that needs no value, for a template."""
        return {
            key: pair[language == "ar"] for key, pair in self.words.items() if "{" not in pair[0]
        }

    def refusal(self, refused: Refused, language: str) -> SafeString:
        """Why something was not done."""
        key = f"refused_{refused.code}"
        said = {**_SAID, **refused.said}
        if refused.code == "TOO_MANY_TRIES":
            said["minutes"] = max(1, -(-int(str(said.get("wait") or 60)) // 60))
        sentence = self.words[key][language == "ar"]
        return format_html(sentence, **said) if "{" in sentence else conditional_escape(sentence)

    def fields(self, refused: Refused, language: str) -> dict[str, SafeString]:
        """What is wrong with each field of a form that was refused."""
        wrong = refused.said.get("fields")
        if not isinstance(wrong, Mapping):
            return {}
        found = {}
        for name, code in wrong.items():
            sentence = self.words[f"field_{code}"][language == "ar"]
            found[str(name)] = (
                format_html(sentence, **_SAID) if "{" in sentence else conditional_escape(sentence)
            )
        return found


#: Numbers that sentences name, from the one place that knows them.
_SAID: Mapping[str, object] = {"most_mb": MAX_BYTES // (1024 * 1024), "least_mm": MIN_ROOM_MM}

_FILES: Mapping[str, Words] = {
    "FILE_NEEDED": ("Choose a file.", "يُرجى اختيار ملف."),
    "FILE_AGAIN": ("Choose this file again.", "يُرجى اختيار هذا الملف مرة أخرى."),
    "FILE_TOO_LARGE": (
        "The file is larger than {most_mb} MB.",
        "حجم الملف أكبر من {most_mb} ميجابايت.",
    ),
    "PICTURE_TOO_LARGE": (
        "The picture has too many dots. Please save it smaller.",
        "أبعاد الصورة كبيرة جدًا، ويُرجى حفظها بحجم أصغر.",
    ),
    "NOT_A_PICTURE": (
        "This is not a picture that can be read. Use PNG or JPG.",
        "تعذّرت قراءة الملف كصورة. الصيغ المقبولة: PNG أو JPG.",
    ),
    "PICTURE_EMPTY": (
        "Nothing was found on the picture. Use dark ink on white paper.",
        "لم يظهر شيء في الصورة. المطلوب حبر داكن على ورق أبيض.",
    ),
    "PICTURE_NOT_INK": (
        "The paper round it could not be removed. Photograph it on plain white paper.",
        "تعذّرت إزالة الخلفية. المطلوب صورة على ورق أبيض خالٍ.",
    ),
    "PAPER_NOT_A4": ("This is not a whole A4 page.", "هذه ليست صفحة A4 كاملة."),
    "PAPER_UNREADABLE": ("This file could not be opened.", "تعذّر فتح هذا الملف."),
    "PAPER_NO_ROOM": (
        "The paper leaves less than {least_mm} mm for the letter.",
        "المساحة المتبقية للخطاب أقل من {least_mm} ملم.",
    ),
    "ROOM_OUT_OF_RANGE": (
        "These edges are not possible on an A4 page.",
        "هذه الهوامش غير ممكنة في صفحة A4.",
    ),
}

_REFUSED: Mapping[str, Words] = {
    "NOT_FOUND": ("This request was not found.", "لم يُعثر على هذا الطلب."),
    "CHANGED": (
        "This changed while the page was open. This is how it is now. Please try again.",
        "تغيّرت البيانات أثناء فتح الصفحة، وهذه حالتها الآن. يُرجى إعادة المحاولة.",
    ),
    "NOT_WAITING": (
        "This request does not wait for an answer any more.",
        "لم يعد هذا الطلب بانتظار رد.",
    ),
    "HEAD_DECIDES": (
        "This is an exception, so the head of department decides.",
        "هذا طلب استثناء، ويبتّ فيه رئيس القسم.",
    ),
    "NOT_YOURS": ("Your role does not cover this.", "هذا خارج نطاق دورك."),
    "NOT_SENT_BACK": (
        "This request did not come back, so it cannot be sent again.",
        "لم يُعَد هذا الطلب للتصحيح، فلا يمكن إرساله مرة أخرى.",
    ),
    "ALREADY_DECIDED": (
        "This request is already decided, so it cannot be cancelled.",
        "صدر القرار في هذا الطلب، فلا يمكن إلغاؤه.",
    ),
    "CHECK_FIELDS": ("Please check the marked fields.", "يُرجى مراجعة الحقول المشار إليها."),
    "TOO_MANY_TRIES": (
        "Too many tries. Please wait {minutes} min.",
        "محاولات كثيرة. يُرجى الانتظار {minutes} د.",
    ),
    "NO_SIGNATURE": (
        "The letter was not issued: the department has no valid signature now.",
        "لم يصدر الخطاب: لا يوجد توقيع ساري للقسم الآن.",
    ),
    "LETTER_TOO_LONG": (
        "The letter does not fit on one page. Please make the text shorter.",
        "الخطاب لا تتسع له صفحة واحدة، ويُرجى اختصار النص.",
    ),
    "LETTERS_OVER": (
        "The last day of these letters has passed.",
        "انتهت مدة صلاحية هذه الخطابات.",
    ),
    "LETTER_FAILED": (
        "The letter could not be made. Nothing was changed. Please try again.",
        "تعذّر إعداد الخطاب، ولم يتغيّر شيء. يُرجى إعادة المحاولة.",
    ),
    "ALREADY_WITHDRAWN": ("This letter was already withdrawn.", "سبق سحب هذا الخطاب."),
    "NOT_READY": (
        "It cannot be switched on yet. Something is still missing.",
        "لا يمكن التفعيل الآن، فما زالت هناك بيانات ناقصة.",
    ),
}

_FIELDS: Mapping[str, Words] = {
    "NEEDED": ("This is needed.", "هذا الحقل مطلوب."),
    "TOO_LONG": ("This is too long.", "النص أطول من الحد المسموح."),
    "SAY_MORE": ("Please say a little more.", "يُرجى إضافة توضيح."),
    "NAME_NOT_ARABIC": ("Please use Arabic letters only.", "يُرجى استخدام الحروف العربية فقط."),
    "NAME_TOO_SHORT": ("Please write the full name.", "يُرجى كتابة الاسم الكامل."),
    "NOT_A_DAY": ("This is not a date.", "هذا ليس تاريخًا صحيحًا."),
    "DAY_PAST": ("This day has passed.", "هذا اليوم مضى."),
    "DAY_TOO_FAR": ("This day is more than a year away.", "هذا اليوم بعد أكثر من سنة."),
    "ENDS_BEFORE_START": ("The end is before the start.", "تاريخ النهاية قبل تاريخ البداية."),
    "NOT_A_NUMBER": ("Please write a number.", "يُرجى كتابة رقم صحيح."),
}

#: What the pages of every extension say.
SHARED: Mapping[str, Words] = {
    **{f"refused_{code}": words for code, words in {**_REFUSED, **_FILES}.items()},
    **{f"field_{code}": words for code, words in {**_FIELDS, **_FILES}.items()},
    "save": ("Save", "حفظ"),
    "set_done": ("Done", "مكتمل"),
    "back": ("Back", "رجوع"),
    "back_to_list": ("All requests", "كل الطلبات"),
    "find": ("Find", "بحث"),
    "show_all": ("Show all", "عرض الكل"),
    "page_previous": ("Previous", "السابق"),
    "page_next": ("Next", "التالي"),
    "page_of": ("Page {page} of {pages}", "صفحة {page} من {pages}"),
    "about": ("About this", "توضيح"),
    "optional": ("optional", "اختياري"),
    "nothing_there": ("This page is not available.", "هذه الصفحة غير متاحة."),
    "mail_tells": (
        "An e-mail tells you when there is an answer.",
        "يصل إشعار إلى البريد الجامعي عند صدور الرد.",
    ),
    # The page of all extensions
    "services": ("Student services", "خدمات الطلاب"),
    "services_none": (
        "No department is in your area.",
        "لا يوجد قسم ضمن نطاقك.",
    ),
    "col_department": ("Department", "القسم"),
    "col_seen": ("Students see it", "تظهر للطلاب"),
    "col_before": ("Before it can be on", "قبل التفعيل"),
    "col_waiting": ("Waiting requests", "الطلبات المنتظرة"),
    "ready": ("Ready", "جاهزة"),
    "things_left": ("{count} things left", "المتبقي: {count}"),
    "is_on": ("On", "مُفعّلة"),
    "is_off": ("Off", "متوقفة"),
    "switched_on_by": ("Switched on {day} by {name}.", "فُعّلت في {day} بواسطة {name}."),
    "switched_off_by": ("Switched off {day} by {name}.", "أُوقفت في {day} بواسطة {name}."),
    "never_on": ("Not used yet.", "لم تُستخدم بعد."),
    "still_missing": ("Still to do before it can be on", "المطلوب قبل التفعيل"),
    "settings": ("Settings", "الإعدادات"),
    "requests": ("Requests", "الطلبات"),
    "as_student": ("See it as a student", "عرضها كما يراها الطالب"),
    "switch_on": ("Switch on", "تفعيل"),
    "switch_off": ("Switch off", "إيقاف"),
    "switch_on_asks": (
        "Students of {programmes} will see it at once.",
        "ستظهر فورًا لطلاب {programmes}.",
    ),
    "switch_off_asks": (
        "No new requests can be sent. What was sent stays and can be finished.",
        "لن يمكن إرسال طلبات جديدة. وتبقى الطلبات المرسلة ويمكن إكمالها.",
    ),
    "switch_on_yes": ("Yes, switch it on", "نعم، تفعيل الخدمة"),
    "switch_off_yes": ("Yes, switch it off", "نعم، إيقاف الخدمة"),
    "notice_on": ("It is on now.", "فُعّلت الخدمة."),
    "notice_off": ("It is off now.", "أُوقفت الخدمة."),
    # The signature, the stamp and the paper of a department
    "sign_title": ("Signature and stamp", "التوقيع والختم"),
    "sign_about": (
        "They are printed only on a letter that was approved, and only while you are the head.",
        "يُطبعان على الخطاب بعد اعتماده فقط، وطوال مدة رئاستك للقسم فقط.",
    ),
    "sign_own_only": (
        "Only the head of department adds this, from their own account.",
        "يضيفهما رئيس القسم من حسابه فقط.",
    ),
    "sign_name": ("Name under the signature", "الاسم أسفل التوقيع"),
    "sign_role": ("Title over the signature", "الصفة أعلى التوقيع"),
    "sign_from": ("First day", "من تاريخ"),
    "sign_to": ("Last day", "إلى تاريخ"),
    "sign_picture": ("Picture of the signature", "صورة التوقيع"),
    "sign_stamp": ("Picture of the stamp", "صورة الختم"),
    "sign_picture_about": (
        "Dark ink on white paper. The paper is removed by itself.",
        "حبر داكن على ورق أبيض، وتُزال الخلفية تلقائيًا.",
    ),
    "sign_keep": (
        "Leave it empty to keep the one that is there.",
        "يبقى الحالي عند ترك الحقل فارغًا.",
    ),
    "sign_now": ("{name}, from {start} to {end}", "{name}، من {start} إلى {end}"),
    "sign_end": ("Stop this signature", "إيقاف هذا التوقيع"),
    "sign_end_asks": (
        "No letter can be issued until a new one is added. Issued letters stay valid.",
        "لن يصدر أي خطاب حتى يُضاف توقيع جديد. وتبقى الخطابات الصادرة سارية.",
    ),
    "sign_end_yes": ("Yes, stop it", "نعم، إيقاف التوقيع"),
    "paper_title": ("Department paper", "الورق الرسمي للقسم"),
    "paper_about": (
        "The letter is printed on it. Without one, the college and the department stand on top.",
        "يُطبع الخطاب عليه. وبدونه يظهر اسم الكلية والقسم في أعلى الصفحة.",
    ),
    "paper_file": ("One A4 page, as PDF or picture", "صفحة A4 واحدة، ملف PDF أو صورة"),
    "paper_top": ("Free from the top, mm", "الهامش العلوي، ملم"),
    "paper_bottom": ("Free from the bottom, mm", "الهامش السفلي، ملم"),
    "paper_remove": ("Remove the paper", "إزالة الورق الرسمي"),
    # The public check page
    "check_by": (
        "Taibah University, College of Computer Science and Engineering",
        "جامعة طيبة، كلية علوم وهندسة الحاسب الآلي",
    ),
    "check_title": ("Check a letter", "التحقق من خطاب"),
    "check_intro": (
        "The code is at the foot of the letter.",
        "رمز التحقق موجود أسفل الخطاب.",
    ),
    "check_code": ("Check code", "رمز التحقق"),
    "check_go": ("Check", "التحقق"),
    "check_again": ("Check another letter", "التحقق من خطاب آخر"),
    "check_GENUINE": ("This letter is genuine", "الخطاب صحيح وساري"),
    "check_GENUINE_more": (
        "Compare these lines with the paper. They must be the same.",
        "تُقارن هذه البيانات بالخطاب الورقي، ويجب أن تتطابق.",
    ),
    "check_OVER": ("This letter has ended", "انتهت صلاحية الخطاب"),
    "check_OVER_more": (
        "The university issued it, but its last day was {day}.",
        "صدر الخطاب من الجامعة، وانتهت صلاحيته في {day}.",
    ),
    "check_WITHDRAWN": ("This letter was withdrawn", "سُحب هذا الخطاب"),
    "check_WITHDRAWN_more": (
        "The department withdrew it on {day}. It does not count.",
        "سحبه القسم في {day}، ولا يُعتد به.",
    ),
    "check_NONE": ("No such letter", "لا يوجد خطاب بهذا الرمز"),
    "check_NONE_more": (
        "Please compare the code with the one on the letter.",
        "يُرجى مطابقة الرمز مع المكتوب على الخطاب.",
    ),
    "check_row_number": ("Number", "رقم الخطاب"),
    "check_row_issued": ("Issued", "تاريخ الإصدار"),
    "check_row_until": ("Valid until", "صالح حتى"),
    "check_row_name": ("Student", "الطالب/الطالبة"),
    "check_row_to": ("Addressed to", "موجّه إلى"),
    "check_row_programme": ("Programme", "البرنامج"),
    "check_row_department": ("Department", "القسم"),
    "check_row_kind": ("Letter", "نوع الخطاب"),
    "check_language": ("العربية", "English"),
}

__all__ = ["SHARED", "Deck"]
