"""One timetable on a student's home page: its week, and its courses beside it.

static/js/plan-week.js draws the week (partials/week.html). Its days in words (partials/week_days.html)
are what a phone shows first, and what the page says without the script.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from core.services.readable_names import course_name
from core.services.student_home_cards import arabic_count
from core.services.timetable_feedback_copy import DAY, day_label

#: How many colours static/css/plan-week.css has for courses.
HUES = 10

#: The days of a working week: each is shown, one without classes too.
WORKING_DAYS = ("SUN", "MON", "TUE", "WED", "THU")

#: «محاضرة» with its number.
_CLASS_FORMS = {
    "zero": "محاضرات",
    "one": "محاضرة",
    "two": "محاضرتان",
    "few": "محاضرات",
    "many": "محاضرة",
    "other": "محاضرة",
}


def _in_week(item: Mapping[str, Any]) -> tuple[int, str, str]:
    """Sunday first. A day that is written in no known way stays, after the others."""
    days = list(DAY)
    return (
        days.index(item["day"]) if item["day"] in DAY else len(days),
        item["day"],
        item["start"],
    )


def _how_many(count: int, language: str) -> tuple[str, str]:
    """A number and its word; one of them is the whole of it where a word says both."""
    if language == "ar":
        said = "فارغ" if not count else arabic_count(count, _CLASS_FORMS)
    else:
        said = "Free" if not count else f"{count} class{'' if count == 1 else 'es'}"
    number, _, word = said.rpartition(" ")
    return number, word


def week_days(classes: Iterable[Mapping[str, Any]], language: str) -> list[dict[str, Any]]:
    """The days of a week, each with its classes in the order of their hours."""
    held: dict[str, list[dict[str, Any]]] = {day: [] for day in WORKING_DAYS}
    for item in classes:
        held.setdefault(item["day"], []).append(dict(item))
    days = []
    for day, of_day in held.items():
        name = day_label(day, language)
        number, word = _how_many(len(of_day), language)
        days.append(
            {
                "day": day,
                "name": name,
                # «الاثنين» is its own short form.
                "short": name if language == "ar" else name[:3],
                "number": number,
                "word": word,
                "classes": of_day,
            }
        )
    return days


def home_week(
    rows: Iterable[Mapping[str, Any]], *, key: str, hues: dict[str, int], language: str
) -> dict[str, Any]:
    """What the page shows of the ``rows`` of one timetable.

    ``key`` is the week's id on the page. ``hues`` is shared by the timetables of a page, so that
    a course has one colour in all of them.
    """
    classes: list[dict[str, Any]] = []
    unscheduled = []
    for row in rows:
        day, start = (str(row.get(field) or "").strip() for field in ("day", "start_time"))
        if not day or not start:
            unscheduled.append(row)
            continue
        classes.append(
            {
                "code": row["course_code"],
                "name": course_name(row.get("course_name")),
                "section": row.get("section") or "",
                # Stored as SUN, MON, …; a full name starts with the same three letters.
                "day": day[:3].upper(),
                "start": start,
                "end": row.get("end_time") or "",
                "room": row.get("room") or "",
                "online": bool(row.get("online")),
                "teacher": row.get("instructor") or "",
            }
        )
    classes.sort(key=_in_week)

    # Two courses can share a code; their names tell them apart.
    courses: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in classes:
        item["hue"] = hues.setdefault(item["code"], len(hues) % HUES + 1)
        course = courses.setdefault(
            (item["code"], item["name"], item["section"]), {**item, "teachers": [], "classes": []}
        )
        course["classes"].append({**item, "day": day_label(item["day"], language)})
        # A teacher is on file for each class, so a section can have more than one.
        if item["teacher"] and item["teacher"] not in course["teachers"]:
            course["teachers"].append(item["teacher"])
    count = len({(item["code"], item["name"]) for item in classes})
    return {
        "week": {"key": key, "classes": classes},
        "days": week_days(classes, language),
        "courses": list(courses.values()),
        "course_count": (
            arabic_count(count)
            if language == "ar"
            else f"{count} course{'' if count == 1 else 's'}"
        ),
        "unscheduled": unscheduled,
        "untimed_about": f"{key}UntimedAbout",
    }
