"""What the advisor chat says of the sections a course has on file, and of a change of section that
would let the course in: the sentences themselves, in both languages.

TWO READ THEM. The answer that the server writes (`student_advisor_v2`), and the check that an
answer says nothing its evidence does not hold (`answer_consistency`). To that check a section
beside a course is a claim about the timetable spoken of last. None of these sentences is one:
they say what is on file, or what would be the case after a change. So the check has to know them,
and it knows them word for word, as lines of their own. The same thing put differently, or with
other words on its line, it reads like any other claim.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from core.services.student_advisor_v21_synthesis import _AR_TIMETABLE_DAYS


def on_file(language: str, course: Mapping[str, Any]) -> str:
    """How many sections of the course there are for this student."""
    code = str(course.get("course_code") or "").strip()
    count = int(course.get("sections_on_file") or 0)
    recorded = int(course.get("recorded_sections_on_file") or 0)
    status = str(course.get("status") or "").strip().upper()
    for_others = not count and recorded and status == "NOT_MATCHING_STUDENT_PROFILE"
    if language == "Arabic":
        if count:
            return f"عدد الشُعب المدرجة للمقرر {code} في بيانات النظام: {count}."
        if for_others:
            return (
                f"توجد للمقرر {code} شُعب مدرجة في بيانات النظام وعددها {recorded}، لكنها لا "
                "تطابق برنامجك أو شطر الدراسة المسجّل في ملفك."
            )
        return f"لا تظهر للمقرر {code} أي شعبة مدرجة في بيانات النظام."
    if count:
        return f"The system has {count} recorded sections for {code}."
    if for_others:
        return (
            f"The system records {recorded} sections for {code}, but none match the programme or "
            "study cohort recorded in your profile."
        )
    return f"No section for {code} is recorded in this system's data."


def changes(language: str, course: Mapping[str, Any], *, expected: bool) -> list[str]:
    """``changes_that_make_room`` of a course: the best way, and whether there are others.

    Nothing where the search found no way without looking at everything. ``expected`` says that
    the timetable it was held against is a forecast.
    """
    found = course.get("changes_that_make_room")
    if not isinstance(found, dict):
        return []
    code = str(course.get("course_code") or "").strip()
    held = bool(course.get("baseline_sections"))
    arabic = language == "Arabic"
    ways = [way for way in found.get("ways") or [] if isinstance(way, dict)]
    if not ways:
        if found.get("searched_to_the_end") is not True:
            return []
        if arabic:
            room = f"لشعبة أخرى من مقرر {code}" if held else f"لمقرر {code}"
            return [f"لا يكفي تغيير شعبة أو شعبتين لإفساح المجال {room}."]
        room = f"another section of {code}" if held else code
        return [f"No change of one or two sections makes room for {room}."]

    def classes(row: dict[str, Any]) -> str:
        shown = []
        for meeting in row.get("meetings") or []:
            day, _, times = str(meeting).partition(" ")
            day = _AR_TIMETABLE_DAYS.get(day, day) if arabic else day.title()
            shown.append(f"{day} {times}")
        return ("، " if arabic else ", ").join(shown)

    def also(row: dict[str, Any]) -> str:
        same = [str(label) for label in row.get("same_times") or []]
        if not same:
            return ""
        if arabic:
            return f" (أو {' أو '.join(same)} في الأوقات نفسها)"
        return f" (or {' or '.join(same)} at the same times)"

    way = ways[0]
    conditions = []
    for change in way.get("sections_to_change") or []:
        other, old = change.get("course_code"), change.get("from_section")
        new = change.get("to_section")
        if arabic and expected:
            words = f"كان {other} في الشعبة {new} بدلًا من {old} المتوقعة"
        elif arabic:
            words = f"تغيّرت شعبة {other} من {old} إلى {new}"
        elif expected:
            words = f"{other} is in section {new} instead of the expected {old}"
        else:
            words = f"{other} changes from section {old} to {new}"
        conditions.append(f"{words}{also(change)} ({classes(change)})")
    section = f"{way.get('section')}{also(way)} ({classes(way)})"
    if arabic:
        start = f"يمكن الانتقال إلى شعبة أخرى من {code}" if held else f"يمكن إدراج {code}"
        condition = "، و".join(conditions)
        sentences = [f"{start} إذا {condition}، ويكون {code} حينها في الشعبة {section}."]
        if len(ways) > 1:
            sentences.append("وتوجد طرق أخرى كذلك.")
    else:
        start = f"Another section of {code}" if held else code
        condition = " and ".join(conditions)
        sentences = [f"{start} fits if {condition}; {code} would then be in section {section}."]
        if len(ways) > 1:
            sentences.append("There are other ways as well.")
    return sentences


def true_of(rows: Iterable[Mapping[str, Any]]) -> Iterator[str]:
    """Every sentence of this module that the evidence bears out, in both languages."""
    for row in rows:
        if row.get("tool") != "my_clash_free_sections" or not row.get("ok"):
            continue
        expected = row.get("baseline_kind") == "EXPECTED_PLAN"
        for course in row.get("courses") or []:
            if isinstance(course, dict):
                for language in ("English", "Arabic"):
                    yield on_file(language, course)
                    yield from changes(language, course, expected=expected)
