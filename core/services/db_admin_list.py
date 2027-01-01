"""The list DB Admin opens with: what can be done there, what is on file for it, and when it was last
done. It only reads.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from django.db.models import Count, Max
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AuditLog,
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
)
from core.services import db_admin_ops, real_sections
from core.services.academic_settings import load_defaults
from core.services.audit_page import moment_of
from core.services.caretaker_marks import last_backup
from core.services.days_said import day


class Operation(NamedTuple):
    """One thing that can be done. ``key`` names its part of the page (``panel-<key>``) and stands in
    its address (``?open=<key>``)."""

    key: str
    name: tuple[str, str]
    #: How the log of actions names it, once it is done.
    done: tuple[str, ...]


#: The groups of the list, each with its name in English and in Arabic.
GROUPS: tuple[tuple[tuple[str, str], tuple[Operation, ...]], ...] = (
    (
        ("Add and update", "الإضافة والتحديث"),
        (
            Operation(
                "plan",
                ("Import program plan", "استيراد خطة البرنامج"),
                ("db.import_program_plan",),
            ),
            Operation(
                "oracleplan",
                ("Import Oracle plan", "استيراد خطة Oracle"),
                ("db.import_oracle_plan",),
            ),
            Operation(
                "sections",
                ("Import sections", "استيراد الشعب"),
                ("sections_import.insert", "sections_import.college_page"),
            ),
            Operation(
                "legacy",
                ("Legacy import", "الاستيراد القديم"),
                ("db.import_legacy_exact",),
            ),
            Operation(
                "externalcourses",
                ("Courses of other colleges", "مقررات الكليات الأخرى"),
                ("db.delete_external_courses",),
            ),
        ),
    ),
    (
        ("Settings", "الإعدادات"),
        (
            Operation(
                "capacities",
                ("Program capacities", "سعة البرامج"),
                ("section_planning.limit_change",),
            ),
            Operation(
                "defaults",
                ("System defaults", "إعدادات النظام"),
                ("settings.academic_term",),
            ),
            Operation(
                "electives",
                ("Elective catalogue", "كتالوج المقررات الاختيارية"),
                ("elective.catalogue.import",),
            ),
        ),
    ),
    (
        ("Safety", "السلامة"),
        (Operation("maintenance", ("Backup and integrity", "النسخ الاحتياطي والتحقق"), ()),),
    ),
    (
        ("Delete", "الحذف"),
        (
            Operation(
                "section-snapshot",
                ("Clear current sections", "مسح الشعب الحالية"),
                ("db.section_snapshot.clear",),
            ),
            Operation("students", ("Delete students", "حذف الطلاب"), ("db.delete_students",)),
            Operation(
                "catalog",
                ("Delete catalog", "حذف كتالوج البرنامج"),
                ("db.delete_program_catalog",),
            ),
        ),
    ),
)
#: What is done on a page of its own.
ELSEWHERE = {"sections": "sections_import_page"}
#: What takes data away: their names are red, and they begin with a preview.
DELETING = ("section-snapshot", "students", "catalog")


def _counted(arabic: bool, *these: tuple[int, str, str]) -> str:
    """``12 programs, 609 courses``. In Arabic the word comes before its number, and takes one form."""
    if arabic:
        return "، ".join(f"{word}: {number:,}" for number, _, word in these)
    return ", ".join(f"{number:,} {word}{'' if number == 1 else 's'}" for number, word, _ in these)


def _term(one: real_sections.Term, arabic: bool) -> str:
    return f"الفصل {one.term}، {one.year}" if arabic else f"Term {one.term}, {one.year}"


def _sections(arabic: bool) -> tuple[str, str]:
    """The terms that have sections here, and how many each has."""
    terms = real_sections.terms_on_file()
    if not terms:
        none = "لا توجد شعب" if arabic else "No sections"
        return none, none
    comma = "، " if arabic else ", "
    many = [
        _counted(arabic, (real_sections.of_term(*one).count(), "section", "الشعب"))
        + comma
        + _term(one, arabic)
        for one in terms
    ]
    return " · ".join(_term(one, arabic) for one in terms), " · ".join(many)


def _the_terms(arabic: bool) -> str:
    now = load_defaults()
    same = now["currentYear"] == now["academic_year"]
    if arabic:
        running, planning = f"الفصل {now['currentTerm']}", f"الفصل {now['term']}"
        if not same:
            running += f"، {now['currentYear']}"
        return f"الجاري: {running} · التخطيط: {planning}، {now['academic_year']}"
    running = f"Running Term {now['currentTerm']}"
    if not same:
        running += f", {now['currentYear']}"
    return f"{running} · planning Term {now['term']}, {now['academic_year']}"


def _newest_copy() -> Path | None:
    """The newest copy of the database that was made here, where it is a file."""
    made = db_admin_ops.BACKUP_DIR.glob("db_*.sqlite3")
    return max(made, key=lambda one: one.stat().st_mtime, default=None)


def backup_size(size_bytes: int, *, arabic: bool) -> str:
    megabytes = max(1, round(size_bytes / 1024**2))
    return f"آخر نسخة: {megabytes:,} ميجابايت" if arabic else f"Last backup: {megabytes:,} MB"


def _backup(arabic: bool) -> tuple[str, datetime | None]:
    if db_admin_ops.backups_are_nightly():
        return "كل ليلة عند الساعة 02:00" if arabic else "Every night at 02:00", last_backup()
    newest = _newest_copy()
    if newest is None:
        return "لا توجد نسخة بعد" if arabic else "No backup yet", None
    made = newest.stat()
    when = datetime.fromtimestamp(made.st_mtime, timezone.get_current_timezone())
    return backup_size(made.st_size, arabic=arabic), when


def _last_runs() -> dict[str, datetime]:
    """When each was last done, by its key."""
    names = [name for _, group in GROUPS for one in group for name in one.done]
    done = AuditLog.objects.filter(action__in=names, status="success").values("action")
    when = {row["action"]: moment_of(row["last"]) for row in done.annotate(last=Max("ts_utc"))}
    found = {
        one.key: [said for name in one.done if (said := when.get(name)) is not None]
        for _, group in GROUPS
        for one in group
    }
    return {key: max(moments) for key, moments in found.items() if moments}


def last_said(when: datetime | None, *, arabic: bool) -> str:
    """``Today 08:50``, ``12 December``, ``Never``."""
    if when is None:
        return "لم يُشغَّل بعد" if arabic else "Never"
    local = timezone.localtime(when)
    if local.date() == timezone.localdate():
        return f"{'اليوم' if arabic else 'Today'} {local:%H:%M}"
    return day(local, "ar" if arabic else "en")


def _now(arabic: bool) -> dict[str, str]:
    """What is on file for each, by its key."""
    plans = ProgrammeRequirement.objects.aggregate(
        programs=Count("program", distinct=True), courses=Count("id")
    )
    programs = (plans["programs"], "program", "البرامج")
    courses = (plans["courses"], "course", "المقررات")
    prerequisites = (Prerequisite.objects.count(), "prerequisite", "المتطلبات السابقة")
    external = Course.objects.filter(is_external=True).count()
    files = (db_admin_ops.DEFAULT_REQ_CSV, db_admin_ops.DEFAULT_PRE_CSV)
    terms, sections = _sections(arabic)
    if all(one.is_file() for one in files):
        legacy = "ملفات القسم على الخادم" if arabic else "Department files on the server"
    else:
        legacy = "لا توجد ملفات على الخادم" if arabic else "No files on the server"
    return {
        "plan": _counted(arabic, programs, courses),
        "oracleplan": _counted(arabic, courses, prerequisites),
        "sections": terms,
        "legacy": legacy,
        "externalcourses": _counted(arabic, (external, "course", "المقررات")),
        "capacities": _counted(arabic, programs),
        "defaults": _the_terms(arabic),
        "electives": _counted(arabic, (ElectiveCourse.objects.count(), "course", "المقررات")),
        "section-snapshot": sections,
        "students": _counted(arabic, (Student.objects.count(), "student", "الطلاب")),
        "catalog": _counted(arabic, programs),
    }


def operations(*, arabic: bool) -> list[dict[str, Any]]:
    """The groups, each with its name and its rows."""
    now, last = _now(arabic), _last_runs()
    now["maintenance"], made = _backup(arabic)
    if made is not None:
        last["maintenance"] = made
    return [
        {
            "name": name[arabic],
            "rows": [
                {
                    "key": one.key,
                    "name": one.name[arabic],
                    "now": now[one.key],
                    "last": last_said(last.get(one.key), arabic=arabic),
                    "page": reverse(ELSEWHERE[one.key]) if one.key in ELSEWHERE else "",
                    "deletes": one.key in DELETING,
                }
                for one in group
            ],
        }
        for name, group in GROUPS
    ]


def opened(key: str, *, arabic: bool) -> dict[str, str] | None:
    """The one that an address names, or nothing."""
    for _, group in GROUPS:
        for one in group:
            if one.key == key and key not in ELSEWHERE:
                return {"key": key, "name": one.name[arabic]}
    return None
