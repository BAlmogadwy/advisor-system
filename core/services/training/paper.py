"""The words of the training letter for one student.

The department writes the text before and after a box. The box is filled from the record and from
the conditions, so the letter cannot say another number than the rule it was given by.
"""

from __future__ import annotations

import re

from core.models import Department, Programme
from core.services.extensions.letters import Body
from core.services.student_home_cards import arabic_count
from core.services.timetable_request import names_of
from core.services.training.setup import GREETING, Rule, Setup, year_of

#: The three lines over the department's own, where the letter has no paper of the department.
COLLEGE = (
    "المملكة العربية السعودية",
    "جامعة طيبة",
    "كلية علوم وهندسة الحاسب الآلي",
)
TO_ANYBODY = "إلى من يهمه الأمر"
#: A person's title. A woman's has one letter more, as مدير and مديرة.
_TITLES = frozenset(
    "الأستاذ الدكتور المهندس السيد المدير مدير رئيس عميد وكيل مشرف وزير صاحب".split()
)
#: What can stand before a title, and makes a person of whatever follows.
_POLITE = frozenset({"سعادة", "معالي", "فضيلة"})
#: Short titles, which do not say whether the person is a man or a woman.
_SHORT = frozenset({"د.", "أ.", "م.", "أ.د.", "أ.د", "د/", "أ/", "م/"})
_MEN, _WOMAN, _MAN = "المحترمين", "المحترمة", "المحترم"

_HOURS = {
    "zero": "ساعات",
    "one": "ساعة واحدة",
    "two": "ساعتان",
    "few": "ساعات",
    "many": "ساعة",
    "other": "ساعة",
}
_WEEKS = {
    "zero": "أسابيع",
    "one": "أسبوع واحد",
    "two": "أسبوعين",
    "few": "أسابيع",
    "many": "أسبوعًا",
    "other": "أسبوع",
}


def addressed(organisation: str) -> tuple[str, str]:
    """The line a named addressee is written on, and the word at its end. For one person the word
    that was typed stands: whoever typed it knows them."""
    if not organisation:
        return TO_ANYBODY, ""
    words = organisation.split()
    typed = words.pop() if len(words) > 1 and words[-1] in (_MAN, _WOMAN, _MEN) else ""
    name = " ".join(words)
    if words[0] == "السادة" or words[0].startswith("السادة/"):
        return name, _MEN
    if words[0] in _SHORT:
        return name, typed
    person = _person(words)
    return name if person else f"السادة/ {name}", typed or person or _MEN


def _person(words: list[str]) -> str:
    """How the person is greeted that the first words name, or '' for a company or an office. A
    title before a purpose is the name of a company, as in المهندس للمقاولات."""
    polite = words[0] in _POLITE
    title, after, *_ = [*words[polite:], "", ""]
    if title.endswith("ة") and title[:-1] in _TITLES:
        return _WOMAN
    return _MAN if polite or (title in _TITLES and not after.startswith("لل")) else ""


def programme_name(code: str) -> tuple[str, str]:
    """A programme's name in English and Arabic as a letter has it: without our own code."""
    found = Programme.objects.filter(code=code).first()
    if found is None:
        return code, code
    names = (found.name, found.name_ar)
    english, arabic = (re.sub(rf"\s*\({re.escape(code)}\)$", "", name) for name in names)
    return english, arabic


def course_name(code: str, programme: str) -> tuple[str, str]:
    """A course of a plan in English and Arabic; empty where nobody has the name."""
    english, arabic = names_of([code], programme)
    return english.get(code, ""), arabic.get(code, "")


def length_of(rule: Rule) -> str:
    """150 ساعة تدريب فعلية في 8 أسابيع على الأقل"""
    hours = arabic_count(rule.training_hours, _HOURS)
    return f"{hours} تدريب فعلية في {arabic_count(rule.weeks, _WEEKS)} على الأقل"


def body(
    department: Department,
    setup: Setup,
    rule: Rule,
    *,
    student_id: int,
    side: str,
    name_ar: str,
    name_en: str,
    organisation: str,
) -> Body:
    to, to_after = addressed(organisation)
    course, course_ar = course_name(rule.course, rule.programme)
    programme, programme_ar = programme_name(rule.programme)
    year = year_of(setup.period)
    facts = [
        ("اسم الطالبة" if side == "F" else "اسم الطالب", name_ar),
        ("الاسم بالإنجليزية", name_en),
        ("الرقم الجامعي", str(student_id)),
        ("البرنامج", programme_ar),
        ("مقرر التدريب", f"{course_ar or course} ({rule.course})"),
        ("مدة التدريب", length_of(rule)),
        ("الفترة", f"الفصل الصيفي من العام الجامعي {year}هـ"),
        ("مجالات التدريب", rule.fields),
    ]
    return Body(
        title="خطاب تدريب",
        heading=(*COLLEGE, setup.department_line),
        to=to,
        to_after=to_after,
        greeting=GREETING,
        before=tuple(part for part in setup.before.split("\n") if part),
        facts=tuple((label, value) for label, value in facts if value),
        after=tuple(part for part in setup.after.split("\n") if part),
        shown={
            "name_ar": name_ar,
            "name_en": name_en,
            "organisation": organisation,
            "programme": programme,
            "programme_ar": programme_ar,
            "department": department.name,
            "department_ar": department.name_ar,
            "period": setup.period,
        },
    )


__all__ = ["TO_ANYBODY", "addressed", "body", "course_name", "length_of", "programme_name"]
