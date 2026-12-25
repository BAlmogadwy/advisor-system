"""One timetable on a student's home page: its week, and its courses beside it.

static/js/plan-week.js draws the week (partials/week.html). The courses say the same in words, so
the page is whole without the script.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from core.services.student_home_cards import arabic_count
from core.services.timetable_feedback_copy import DAY, day_label

#: How many colours static/css/plan-week.css has for courses.
HUES = 10


def _in_week(item: Mapping[str, Any]) -> tuple[int, str, str]:
    """Sunday first. A day that is written in no known way stays, after the others."""
    days = list(DAY)
    return (
        days.index(item["day"]) if item["day"] in DAY else len(days),
        item["day"],
        item["start"],
    )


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
                "name": row.get("course_name") or "",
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
        "courses": list(courses.values()),
        "course_count": (
            arabic_count(count)
            if language == "ar"
            else f"{count} course{'' if count == 1 else 's'}"
        ),
        "unscheduled": unscheduled,
    }
