"""The college's departments and programmes as first recorded.

``ensure_structure`` adds what is missing and never changes a row that exists: a name
or a department changed on the people screen stays as it is.
"""

from __future__ import annotations

from typing import Any

from core.models import AccessLock, Department, Programme

DEPARTMENTS: tuple[tuple[str, str, str, tuple[tuple[str, str, str], ...]], ...] = (
    (
        "AIDS",
        "AI and Data Science",
        "الذكاء الاصطناعي وعلوم البيانات",
        (
            ("AI", "Artificial Intelligence", "الذكاء الاصطناعي"),
            ("AI2", "Artificial Intelligence (AI2)", "الذكاء الاصطناعي (AI2)"),
            ("DS", "Data Science", "علوم البيانات"),
            ("DS2", "Data Science (DS2)", "علوم البيانات (DS2)"),
        ),
    ),
    (
        "CS",
        "Computer Science",
        "علوم الحاسب",
        (
            ("CS", "Computer Science", "علوم الحاسب"),
            ("CS2", "Computer Science (CS2)", "علوم الحاسب (CS2)"),
        ),
    ),
    (
        "IS",
        "Information Systems",
        "نظم المعلومات",
        (
            ("IS", "Information Systems", "نظم المعلومات"),
            ("IS2", "Information Systems (IS2)", "نظم المعلومات (IS2)"),
        ),
    ),
    (
        "COE",
        "Computer Engineering",
        "هندسة الحاسب",
        (
            ("COE", "Computer Engineering", "هندسة الحاسب"),
            ("COE2", "Computer Engineering (COE2)", "هندسة الحاسب (COE2)"),
        ),
    ),
    (
        "CYP",
        "Cybersecurity",
        "الأمن السيبراني",
        (
            ("CYP", "Cybersecurity", "الأمن السيبراني"),
            ("CYP2", "Cybersecurity (CYP2)", "الأمن السيبراني (CYP2)"),
        ),
    ),
)


def ensure_structure(
    department_model: Any = Department,
    programme_model: Any = Programme,
    lock_model: Any = AccessLock,
) -> None:
    """The models are parameters because the migration passes its own."""
    for code, name, name_ar, programmes in DEPARTMENTS:
        department, _ = department_model.objects.get_or_create(
            code=code, defaults={"name": name, "name_ar": name_ar}
        )
        for programme, title, title_ar in programmes:
            programme_model.objects.get_or_create(
                code=programme,
                defaults={"name": title, "name_ar": title_ar, "department": department},
            )
    for key in ("admin", "structure"):
        lock_model.objects.get_or_create(key=key)
