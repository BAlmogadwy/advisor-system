"""What a department sets for its training letters, read through one checked form.

Four parts, each saved by itself: the summer with its dates, the conditions of each programme,
the words of the letter, and how the committee works. Every part has values before anybody saved
it. The conditions come from the study plan, so nobody types what the plan already says.

A part counts as done once the department has saved it, so somebody has looked at it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from django.utils import timezone

from core.models import Department, DepartmentExtension, Programme, ProgrammeRequirement
from core.services import real_sections
from core.services.eligibility import split_hour_prereqs
from core.services.extensions import switches, texts
from core.services.extensions.base import Refused
from core.services.student_helpers import get_prerequisites, normalize_code

KEY = "training"

#: The training course of each programme, and whether its students take part from the start. In
#: the new plans the training is a term and a summer, and its first students come in 2029. In CS
#: it is an elective.
COURSES: Mapping[str, tuple[str, bool]] = {
    "AI": ("AI490", True),
    "DS": ("DS490", True),
    "IS": ("IS490", True),
    "CYP": ("CYB386", True),
    "CS": ("CS490", False),
    "AI2": ("AI492", False),
    "DS2": ("DS492", False),
    "CS2": ("CS498", False),
    "IS2": ("IS400", False),
    "COE2": ("COE490", False),
    "CYP2": ("CYB486", False),
}
#: Hours of work at the company, and the fewest weeks they may take.
TRAINING_HOURS, TRAINING_WEEKS = 150, 8

SUMMER = "3"
_PERIOD = re.compile(r"^(1[45]\d\d)/3$")
#: A summer of the year 1448 is the summer of 2027.
_TO_GREGORIAN = 579
#: The last day to ask for a letter, by month and day, until the department says another one.
_CLOSES = (6, 10)

GREETING = "السلام عليكم ورحمة الله وبركاته، وبعد:"
BEFORE = (
    "يُعد التدريب الميداني من متطلبات الدراسة في القسم، ويُنفَّذ في جهة عمل خارج الجامعة خلال"
    " الفصل الصيفي. ويوافق القسم على تدريب من وردت بياناته أدناه، ويأمل إتاحة الفرصة لديكم وفق"
    " المدة المبينة:"
)
AFTER = (
    "هذا الخطاب لتعريف جهة التدريب، ولا يُعد موافقة نهائية على مكان التدريب. وعند القبول نأمل"
    " تزويد القسم بخطاب يوضح مكان التدريب وتاريخ بدايته ونهايته واسم المشرف لديكم.\n\n"
    "شاكرين لكم تعاونكم، وتفضلوا بقبول خالص التحية والتقدير."
)

PARTS = ("dates", "rules", "text", "work")


@dataclass(frozen=True)
class Rule:
    """The conditions of one programme, and the training it asks for."""

    programme: str
    #: Whether students of this programme can ask for a letter.
    offered: bool
    course: str
    #: Hours of study, passed and registered together.
    hours: int
    #: Courses that have to be passed, or registered at least.
    needed: tuple[str, ...]
    training_hours: int
    weeks: int
    #: One line for the letter, as "Data engineering, machine learning"; empty leaves it out.
    fields: str = ""


@dataclass(frozen=True)
class Setup:
    #: The summer the letters are for, as "1448/3".
    period: str
    opens_on: date | None
    closes_on: date | None
    valid_until: date | None
    rules: Mapping[str, Rule]
    department_line: str
    before: str
    after: str
    #: A note of the department on the student's page.
    note: str
    #: A letter to anybody that meets every condition is issued without waiting.
    at_once: bool
    #: The parts the department has saved.
    saved: frozenset[str]

    def open_on(self, day: date) -> bool:
        return bool(self.opens_on and self.closes_on and self.opens_on <= day <= self.closes_on)

    @property
    def offered(self) -> frozenset[str]:
        return frozenset(code for code, rule in self.rules.items() if rule.offered)


# ── Summers ─────────────────────────────────────────────────────


def summer_of(year: object) -> str:
    return f"{int(str(year))}/{SUMMER}"


def year_of(period: str) -> int:
    return int(period.partition("/")[0])


def gregorian_year(period: str) -> int:
    """1448/3 is the summer of 2027."""
    return year_of(period) + _TO_GREGORIAN


def coming_summer(day: date | None = None) -> str:
    """The first summer whose letters can still be asked for."""
    day = day or timezone.localdate()
    year = int(real_sections.running().year)
    while day > date(year + _TO_GREGORIAN, *_CLOSES):
        year += 1
    return summer_of(year)


def suggested_dates(period: str, day: date | None = None) -> dict[str, date]:
    """Last summer's calendar, moved to this one: something to start from."""
    day = day or timezone.localdate()
    year = gregorian_year(period)
    closes = date(year, *_CLOSES)
    return {
        "opens_on": min(day, closes),
        "closes_on": closes,
        "valid_until": date(year, 8, 31),
    }


def filled_in(values: Setup) -> Setup:
    """The same values, with the suggested dates where the department has none yet."""
    days = suggested_dates(values.period)
    return replace(
        values,
        opens_on=values.opens_on or days["opens_on"],
        closes_on=values.closes_on or days["closes_on"],
        valid_until=values.valid_until or days["valid_until"],
    )


# ── Reading ─────────────────────────────────────────────────────


def _day(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value or ""))
    except ValueError:
        return None


def _whole(value: object, default: int, least: int, most: int) -> int:
    try:
        found = int(str(value))
    except ValueError:
        return default
    return found if least <= found <= most else default


def plan_rule(programme: str) -> Rule:
    """The conditions as the study plan has them."""
    course, offered = COURSES.get(programme, ("", False))
    needed, hours = split_hour_prereqs(get_prerequisites(course, programme)) if course else ([], 0)
    return Rule(
        programme=programme,
        offered=offered and bool(course),
        course=course,
        hours=hours,
        needed=tuple(needed),
        training_hours=TRAINING_HOURS,
        weeks=TRAINING_WEEKS,
    )


def _rule(programme: str, kept: object) -> Rule:
    start = plan_rule(programme)
    if not isinstance(kept, Mapping):
        return start
    course = normalize_code(str(kept.get("course") or ""))
    return Rule(
        programme=programme,
        offered=bool(kept.get("offered")) and bool(course),
        course=course,
        hours=_whole(kept.get("hours"), start.hours, 0, 250),
        needed=tuple(normalize_code(str(code)) for code in kept.get("needed") or []),
        training_hours=_whole(kept.get("training_hours"), TRAINING_HOURS, 1, 2000),
        weeks=_whole(kept.get("weeks"), TRAINING_WEEKS, 1, 60),
        fields=str(kept.get("fields") or ""),
    )


def _part(kept: Mapping[str, Any], part: str) -> Mapping[str, Any]:
    found = kept.get(part)
    return found if isinstance(found, Mapping) else {}


def read(department: Department, row: DepartmentExtension | None = None) -> Setup:
    """The values that work now for this department."""
    row = row or switches.row_of(KEY, department)
    kept = row.setup if isinstance(row.setup, Mapping) else {}
    dates, rules, text, work = (_part(kept, part) for part in PARTS)
    period = str(dates.get("period") or "")
    codes = Programme.objects.filter(department=department, is_active=True).values_list(
        "code", flat=True
    )
    return Setup(
        period=period if _PERIOD.match(period) else coming_summer(),
        opens_on=_day(dates.get("opens_on")),
        closes_on=_day(dates.get("closes_on")),
        valid_until=_day(dates.get("valid_until")),
        rules={code: _rule(code, rules.get(code)) for code in sorted(codes)},
        department_line=str(text.get("department_line") or f"قسم {department.name_ar}"),
        before=str(text.get("before") or BEFORE),
        after=str(text.get("after") or AFTER),
        note=str(work.get("note") or ""),
        at_once=bool(work.get("at_once")),
        saved=frozenset(part for part in PARTS if part in kept),
    )


def typed_over(department: Department, typed: Mapping[str, Any]) -> Setup:
    """The values as they would be if what is typed now were saved. Nothing is kept. Of the dates
    only the summer is on the letter: last year's days are no reason not to draw it. Nor is it one
    that no programme takes part yet, as in a department that begins with the words."""
    row = switches.row_of(KEY, department)
    kept = row.setup if isinstance(row.setup, Mapping) else {}
    row.setup = {
        **kept,
        "dates": {**_part(kept, "dates"), "period": str(typed.get("period") or "")},
        "rules": read_rules(department, typed, someone=False),
        "text": read_text(typed),
    }
    return read(department, row)


# ── Saving: what was typed, checked ─────────────────────────────


def read_dates(typed: Mapping[str, Any]) -> dict[str, Any]:
    """The summer and its dates, or a refusal that names every field that is wrong."""
    wrong: dict[str, str] = {}
    period = str(typed.get("period") or "")
    if not _PERIOD.match(period):
        wrong["period"] = "NEEDED"
    days = {name: _day(typed.get(name)) for name in ("opens_on", "closes_on", "valid_until")}
    for name, day in days.items():
        if day is None:
            wrong[name] = "NEEDED"
    opens, closes, until = days["opens_on"], days["closes_on"], days["valid_until"]
    if opens and closes and closes < opens:
        wrong["closes_on"] = "ENDS_BEFORE_START"
    if closes and until and until < closes:
        wrong["valid_until"] = "OVER_BEFORE_CLOSING"
    if until and "valid_until" not in wrong and until < timezone.localdate():
        wrong["valid_until"] = "DAY_PAST"
    if "period" not in wrong and until and "valid_until" not in wrong:
        # A year typed wrong would print a letter that is over before the summer, or years after.
        if abs((until - date(gregorian_year(period), 8, 1)).days) > 200:
            wrong["valid_until"] = "OTHER_SUMMER"
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    return {"period": period, **{name: day.isoformat() for name, day in days.items() if day}}


def read_rules(
    department: Department, typed: Mapping[str, Any], *, someone: bool = True
) -> dict[str, Any]:
    """The conditions of every programme. The fields are named ``AI-hours``. ``someone``: at least
    one programme has to take part."""
    kept: dict[str, Any] = {}
    wrong: dict[str, str] = {}
    programmes = list(Programme.objects.filter(department=department, is_active=True))
    for programme in programmes:
        code = programme.code

        def field(name: str, code: str = code) -> str:
            return str(typed.get(f"{code}-{name}") or "").strip()

        offered = bool(field("offered"))
        course = normalize_code(field("course"))
        plan = {
            normalize_code(one)
            for one in ProgrammeRequirement.objects.filter(program=code).values_list(
                "course_code", flat=True
            )
        }
        known = plan | {normalize_code(COURSES.get(code, ("", False))[0])} - {""}
        if offered and not course:
            wrong[f"{code}-course"] = "NEEDED"
        elif course and course not in known:
            wrong[f"{code}-course"] = "COURSE_NOT_IN_PLAN"
        needed = [normalize_code(one) for one in re.split(r"[,،;\s]+", field("needed")) if one]
        if any(one not in plan for one in needed):
            wrong[f"{code}-needed"] = "COURSE_NOT_IN_PLAN"
        numbers = {}
        for name, least, most in (("hours", 0, 250), ("training_hours", 1, 2000), ("weeks", 1, 60)):
            value = field(name)
            if value.isascii() and value.isdigit() and least <= int(value) <= most:
                numbers[name] = int(value)
            elif offered:
                wrong[f"{code}-{name}"] = "NOT_A_NUMBER"
        try:
            fields = texts.line(field("fields"), most=220)
        except Refused as refused:
            wrong[f"{code}-fields"] = refused.code
            fields = ""
        kept[code] = {
            "offered": offered,
            "course": course,
            "needed": needed,
            "fields": fields,
            **numbers,
        }
    if someone and programmes and not any(one["offered"] for one in kept.values()):
        wrong["offered"] = "NO_PROGRAMME"
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    return kept


def read_text(typed: Mapping[str, Any]) -> dict[str, Any]:
    """The words around the box of the letter."""
    wrong: dict[str, str] = {}
    kept: dict[str, Any] = {}
    for name, most, several in (
        ("department_line", 120, False),
        ("before", 1200, True),
        ("after", 1200, True),
    ):
        try:
            kept[name] = (texts.note if several else texts.line)(typed.get(name), most=most)
        except Refused as refused:
            wrong[name] = refused.code
            continue
        if not texts.says_something(kept[name]):
            wrong[name] = "NEEDED"
    if wrong:
        raise Refused("CHECK_FIELDS", status=400, fields=wrong)
    return kept


def read_work(typed: Mapping[str, Any]) -> dict[str, Any]:
    try:
        note = texts.note(typed.get("note"), most=400)
    except Refused as refused:
        raise Refused("CHECK_FIELDS", status=400, fields={"note": refused.code}) from refused
    return {"note": note, "at_once": bool(typed.get("at_once"))}


def is_over(setup: Setup, day: date | None = None) -> bool:
    """Whether the summer of these dates is behind us: somebody has to set the next one."""
    return bool(setup.valid_until and setup.valid_until < (day or timezone.localdate()))


def next_summers(day: date | None = None) -> list[str]:
    """The summers a department can choose: the coming one and the one after it, and until August
    the one that has begun."""
    day = day or timezone.localdate()
    year = year_of(coming_summer(day))
    begun = day < date(year - 1 + _TO_GREGORIAN, 8, 1)
    return [summer_of(one) for one in range(year - begun, year + 2)]


__all__ = [
    "COURSES",
    "GREETING",
    "KEY",
    "PARTS",
    "Rule",
    "Setup",
    "coming_summer",
    "filled_in",
    "gregorian_year",
    "is_over",
    "next_summers",
    "plan_rule",
    "read",
    "read_dates",
    "read_rules",
    "read_text",
    "read_work",
    "suggested_dates",
    "typed_over",
    "year_of",
]
