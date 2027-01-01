"""The entry of training letters in the list of extensions."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.models import Department, DepartmentExtension
from core.services.access import catalogue as can
from core.services.extensions import signatures
from core.services.extensions.base import Extension, Missing, Words
from core.services.training import setup as settings_of

#: What the head of department still has to do, in the order of the settings page.
_DATES: Words = ("Choose the summer and its dates", "اختيار الصيف وتواريخه")
_DATES_OVER: Words = (
    "The summer that was set is over: choose the next one",
    "انتهى الصيف المحدد: يُختار الصيف التالي",
)
_RULES: Words = ("Confirm the conditions of each programme", "اعتماد شروط كل برنامج")
_TEXT: Words = ("Confirm the text of the letter", "اعتماد نص الخطاب")
_SIGNATURE: dict[str, Words] = {
    signatures.NONE: ("Add the signature and the stamp", "إضافة التوقيع والختم"),
    signatures.NOT_YET: (
        "The signature starts on a later day",
        "تاريخ بداية التوقيع لم يحن بعد",
    ),
    signatures.ENDED: ("The signature has ended: renew it", "انتهت مدة التوقيع: يلزم تجديده"),
    signatures.OWNER_LEFT: (
        "The owner of the signature is no longer the head: add the new one",
        "لم يعد صاحب التوقيع رئيسًا للقسم: يلزم إضافة التوقيع الجديد",
    ),
}


def missing(department: Department) -> list[Missing]:
    found = []
    values = settings_of.read(department)
    if "dates" not in values.saved:
        found.append(Missing("dates", _DATES))
    elif settings_of.is_over(values):
        found.append(Missing("dates", _DATES_OVER))
    if "rules" not in values.saved:
        found.append(Missing("rules", _RULES))
    if "text" not in values.saved:
        found.append(Missing("text", _TEXT))
    why = signatures.state_of(department)[1]
    if why:
        found.append(Missing("signature", _SIGNATURE[why]))
    return found


def programmes(row: DepartmentExtension) -> frozenset[str]:
    """The programmes whose students can ask. Before the conditions were saved: none."""
    kept = row.setup.get("rules") if isinstance(row.setup, Mapping) else None
    if not isinstance(kept, Mapping):
        return frozenset()
    return frozenset(
        str(code)
        for code, rule in kept.items()
        if isinstance(rule, Mapping) and rule.get("offered") and rule.get("course")
    )


def _home(student_id: int, language: str) -> dict[str, Any] | None:
    # Imported here: the page reads this entry.
    from core.services.training.page import home_entry

    return home_entry(student_id, language)


def _asked(student_id: int, language: str) -> list[dict[str, Any]]:
    from core.services.training.page import asked_rows

    return asked_rows(student_id, language)


TRAINING = Extension(
    key=settings_of.KEY,
    prefix="TRN",
    name=("Training letters", "خطابات التدريب"),
    single=("Training letter", "خطاب تدريب"),
    about=(
        "Students ask for the official letter to a company. The training committee approves it.",
        "يطلب الطالب الخطاب الرسمي الموجّه إلى جهة التدريب، وتعتمده لجنة التدريب.",
    ),
    icon="M14 3H6v18h12V7zM14 3v4h4M9 12h6M9 16h3",
    view=can.TRAINING_VIEW,
    handle=can.TRAINING_HANDLE,
    decide=can.TRAINING_DECIDE,
    manage=can.TRAINING_SETTINGS,
    student_page="student_training",
    staff_page="training_letters",
    settings_page="training_settings",
    example_page="training_example",
    missing=missing,
    programmes=programmes,
    home=_home,
    asked=_asked,
)

__all__ = ["TRAINING", "missing", "programmes"]
