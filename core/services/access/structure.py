"""The college's departments and programmes as first recorded.

``ensure_structure`` adds what is missing and never changes a row that exists: a name
or a department changed on the people screen stays as it is. It runs in the migration
and again whenever the tables were emptied, by a flush or by the import of a release.
"""

from __future__ import annotations

from typing import Any

from django.apps import apps as installed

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
    using: str = "default",
) -> None:
    """The models are parameters because the migration passes its own."""
    for code, name, name_ar, programmes in DEPARTMENTS:
        department, _ = department_model.objects.using(using).get_or_create(
            code=code, defaults={"name": name, "name_ar": name_ar}
        )
        for programme, title, title_ar in programmes:
            programme_model.objects.using(using).get_or_create(
                code=programme,
                defaults={"name": title, "name_ar": title_ar, "department": department},
            )
    for key in ("admin", "structure"):
        lock_model.objects.using(using).get_or_create(key=key)


def after_migrate(
    sender: Any = None, using: str = "default", apps: Any = installed, **_: Any
) -> None:
    """Django calls this after a migration and after a flush."""
    try:
        departments = apps.get_model("core", "Department")
        programmes = apps.get_model("core", "Programme")
        locks = apps.get_model("core", "AccessLock")
    except LookupError:
        return  # migrated back to before these tables
    ensure_structure(departments, programmes, locks, using=using)
