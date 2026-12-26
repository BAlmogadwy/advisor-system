"""The check of an answer that the model wrote in its own words.

`answer_consistency.check_answer` decides, and nothing here overrules it by opinion. It was built
for sentences of a known shape, though, and it says only THAT something is wrong. An answer in free
words needs two things more, and they are what this module adds:

* It reads what a person writes. "5:40 in the evening" is 17:40, and «الخيار الأنسب» is "the best
  choice", not the timetable option of a list. A sentence the check objects to is let through only
  when the function results prove all of it: a total that is the sum of recorded credits, or a
  course that is said to have no section and has none.
* It says WHICH line is wrong and what is wrong with it, so that the model can put that line right
  and leave the rest alone.

It also asks what the older check never had to, because the server wrote those sentences itself: a
rule needs a rule from the guide behind it, a date and a grade average must be on record, nothing is
"guaranteed", and a course without a section is not recommended as if it had one.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import date
from itertools import combinations
from typing import Any

from core.services import answer_consistency as ac
from core.services.answer_consistency import (
    CREDIT_CAP_CONTRADICTION,
    EXACT_ACADEMIC_FIGURE_MISMATCH,
    POLICY_FIGURE_MISMATCH,
    SEAT_CLAIM,
    UNSUPPORTED_ACADEMIC_FACT,
    check_answer,
)


@dataclass(frozen=True)
class Problem:
    """One line of the answer that may not reach the student as it stands."""

    line: str
    code: str
    detail: str
    #: Courses whose sections have to be looked up before the line can be judged.
    courses: tuple[str, ...] = ()
    #: Courses of which it says what they open or require, with no lookup of that.
    prerequisites_of: tuple[str, ...] = ()
    #: Courses it names without the one fact that is missing: no section is on file for them.
    without_a_section: tuple[str, ...] = ()
    #: A function that has the fact this line speaks of, and was not called.
    needs: str = ""


# ── reading what a person writes ───────────────────────────────────

_EVENING = re.compile(
    r"مساء|ليلا|عصرا|ظهرا|(?<![a-z])p\.?m(?![a-z])|evening|afternoon", re.IGNORECASE
)
_MORNING = re.compile(r"صباح|فجرا|(?<![a-z])a\.?m(?![a-z])|morning", re.IGNORECASE)
_MARKS = re.compile("[\u064b-\u0652\u0640]")
#: «الخيار 2» and «الخيار الثاني» name an option of a timetable list. Any other «الخيار» is a choice.
_PLAIN_CHOICE = re.compile(
    r"(?<!\w)(ال|لل|كال|بال)?خيار(?=\s+(?!\d|[٠-٩]|(?:ال)?(?:أول|اول|ثان|ثالث|رابع|خامس))|[،,.:؛!؟)]|$)"
)
_ENGLISH_CHOICE = re.compile(r"(?i)\b(best|good|better|only|safest|strongest|great)\s+option\b")


def _in_24_hours(line: str) -> str:
    """The line with "5:40 مساءً" written as the records write it, 17:40."""
    plain = _MARKS.sub("", line)
    evening = [m.start() for m in _EVENING.finditer(plain)]
    if not evening:
        return line
    morning = [m.start() for m in _MORNING.finditer(plain)]

    def convert(match: re.Match[str]) -> str:
        hour, minute = ac._ascii_clock(match.group(1)).split(":")
        nearest = min(abs(at - match.start()) for at in evening)
        if morning and min(abs(at - match.start()) for at in morning) < nearest:
            return match.group(0)
        return f"{int(hour) + 12}:{minute}" if 1 <= int(hour) <= 11 else match.group(0)

    return ac._CLOCK_TOKEN.sub(convert, plain)


#: «مساحة لساعتين» is a figure too. «قبل ساعتين» is a time of the day.
_TWO_HOURS = re.compile(
    r"(?<!قبل )(?<!بعد )(?<!لمدة )(?<!مدة )(?<!كل )(?<=[\s(ل])ساعت(?:ان|ين)(?![\u0621-\u064a])"
)


#: «AI221: programming». To the shared pattern a code before a colon is the start of a clock.
_CODE_BEFORE_A_COLON = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2,4}[0-9]{1,3})(?=:(?![0-9]))")


#: «8 am», «8 صباحًا» and «الساعة 8» are times too.
_FULL_HOUR = re.compile(
    r"(?<![\d٠-٩:.٫/-])([0-9٠-٩]{1,2})(?=\s?(?:[ap]\.?m\b|صباح|مساء|ظهر|عصر))", re.IGNORECASE
)
_HOUR_AT = re.compile(r"(الساعة\s+)([0-9٠-٩]{1,2})(?![\d٠-٩:.٫/-])")


#: «تخصص أمن المعلومات (CYP2)»: a programme, and no course of that name.
_PROGRAMME = re.compile(
    r"((?:تخصص|برنامج|خطة|خطتك|\b(?:program(?:me)?|major)\b)[^.\n]{0,40}?)\b(AI|COE|CS|CYP|DS|IS)2\b",
    re.IGNORECASE,
)


#: «14:30 - 15:45 | برمجة (CS211)»: the course of the time stands behind it.
_TIME_FIRST = re.compile(
    r"^(\W*?)(\d{1,2}:\d{2}\s*(?:-|–|—|إلى|to)\s*\d{1,2}:\d{2})[\s|:،,–—-]+(?=\D)([^|\n]*[A-Z]{2,5}\s?\d{1,3}[^|\n]*)$"
)


def _as_the_check_reads(line: str) -> str:
    line = re.sub(r"[*`#]+|(?<!\w)_+|_+(?!\w)", "", line)
    line = _PLAIN_CHOICE.sub("اختيار", line)
    line = re.sub(r"(?<!\w)(?:ال)?خيارات(?!\w)", "اختيارات", line)
    line = _TIME_FIRST.sub(r"\1\3 \2", line)
    line = _ENGLISH_CHOICE.sub(r"\1 choice", line)
    line = _TWO_HOURS.sub("2 ساعات", line)
    line = _CODE_BEFORE_A_COLON.sub(r"\1 ", line)
    line = _PROGRAMME.sub(r"\1\2", line)
    # «راجع المرشد.» ends in a word, and not in the title of a doctor.
    line = re.sub(r"(?<=[\u0621-\u064a]د)\.", " .", line)
    line = _FULL_HOUR.sub(lambda found: f"{found[1]}:00", line)
    line = _HOUR_AT.sub(lambda found: f"{found[1]}{found[2]}:00", line)
    return _in_24_hours(line)


def course_codes_in(text: str) -> set[str]:
    """The courses that a text names, «CS211:» too, which the check itself does not see."""
    return ac._course_codes_in_text(
        "\n".join(_as_the_check_reads(line) for line in text.splitlines())
    )


# ── what the function results hold ─────────────────────────────────


def _walk(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _numbers(value: Any) -> Iterator[float]:
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        yield float(value)
    elif isinstance(value, dict):
        for child in value.values():
            yield from _numbers(child)
    elif isinstance(value, list):
        for child in value:
            yield from _numbers(child)


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _texts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _texts(child)


def _classes(value: Any, code: str = "", section: str = "") -> Iterator[tuple[str, ...]]:
    """Every (course, section, day, start, end) in the results, wherever a function puts it."""
    if isinstance(value, list):
        for child in value:
            yield from _classes(child, code, section)
        return
    if not isinstance(value, dict):
        return
    code = ac._normalise_course_token(value.get("course_code") or value.get("code")) or code
    section = ac._normalise_section_label(value.get("section")) or section
    start = value.get("start") or value.get("start_time")
    end = value.get("end") or value.get("end_time")
    if code and value.get("day") and start and end:
        yield code, section, ac._canonical_day(value["day"]), str(start)[:5], str(end)[:5]
    for text in value.get("meetings") or [] if isinstance(value.get("meetings"), list) else []:
        parsed = ac._MEETING_STRING.match(text) if isinstance(text, str) else None
        if code and parsed:
            yield code, section, ac._canonical_day(parsed.group(1)), *parsed.groups()[1:]
    for child in value.values():
        yield from _classes(child, code, section)


def _named_sections(value: Any, code: str = "") -> Iterator[tuple[str, str]]:
    """Every (course, section) in the results, also of a section that has no time yet."""
    if isinstance(value, list):
        for child in value:
            yield from _named_sections(child, code)
    elif isinstance(value, dict):
        code = ac._normalise_course_token(value.get("course_code") or value.get("code")) or code
        section = ac._normalise_section_label(value.get("section"))
        if code and section:
            yield code, section
        for child in value.values():
            yield from _named_sections(child, code)


#: «1448/2»: the second term of that year.
_TERM = re.compile(r"(?<![\d/])(14\d\d)\s*/\s*([123])(?![\d/])")
_CREDIT_KEYS = re.compile(r"credit", re.IGNORECASE)
#: The hours a student has in one term. Only to these may the credits of a course be added.
_LOAD_KEYS = re.compile(r"^(?!.*(?:total|min_|remaining|earned)).*(?:registered|baseline|current)")


class _Record:
    """The function results of one turn, asked the questions this module has."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.credits: dict[str, set[float]] = {}
        self.credit_figures: set[float] = set()
        self.loads: set[float] = set()
        self.limits: set[float] = set()
        self.least: set[float] = set()
        without: set[str] = set()
        having: set[str] = set()
        for node in _walk(rows):
            code = ac._normalise_course_token(node.get("course_code") or node.get("code"))
            for key, value in node.items():
                if _CREDIT_KEYS.search(str(key)) and isinstance(value, int | float):
                    if isinstance(value, bool):
                        continue
                    self.credit_figures.add(float(value))
                    if code and key in {"credits", "credit_hours"}:
                        self.credits.setdefault(code, set()).add(float(value))
                    elif code:
                        continue
                    elif "max" in key:
                        self.limits.add(float(value))
                    elif "min" in key:
                        self.least.add(float(value))
                    elif _LOAD_KEYS.search(key):
                        self.loads.add(float(value))
            if not code:
                continue
            states = {str(node.get(key) or "").upper() for key in ("reason_code", "status")}
            if states & {"NOT_ON_FILE", "NOT_MATCHING_STUDENT_PROFILE"} or (
                node.get("sections_on_file") == 0
            ):
                without.add(code)
            if node.get("section") or node.get("clash_free_sections") or node.get("sections"):
                having.add(code)
        self.rooms = {limit - load for limit in self.limits for load in self.loads if limit > load}
        self.without_a_section = without - having
        self.with_a_section = {
            ac._normalise_course_token(node.get("course_code"))
            for node in _walk(rows)
            if isinstance(node.get("sections_on_file"), int) and node["sections_on_file"] > 0
        }
        self.classes = set(_classes(rows))
        self.sections = {row[:2] for row in self.classes} | set(_named_sections(rows))
        self.sections_known = without | having | self.with_a_section | {c[0] for c in self.classes}
        #: Courses by how they ended, where a result says so of the whole record.
        self.ended: dict[str, set[str]] = {}
        for node in _walk(rows):
            for state in ("passed", "failed", "studying"):
                if isinstance(node.get(state), list) and "studying" in node:
                    self.ended.setdefault(state, set()).update(
                        ac._normalise_course_token(code) for code in node[state]
                    )
        self.sections_known |= {
            ac._normalise_course_token(each.get("course_code"))
            for row in rows
            for each in row.get("ranked_feasible_additions") or []
        }
        self.not_open = self._not_open()
        #: The hours that have to be earned before a course: «100(HOURS)».
        self.hours_needed: dict[str, set[float]] = {}
        self.requires, self.opens = self._requirements()
        #: What fits beside the timetable of now, where that was asked. None: it was not.
        self.addable: set[str] | None = None
        for row in rows:
            if row.get("tool") == "recommend_feasible_course_addition":
                self.addable = (self.addable or set()) | {
                    ac._normalise_course_token(each.get("course_code"))
                    for each in row.get("ranked_feasible_additions") or []
                }
        self.terms = {
            (int(year), int(term)) for text in _texts(rows) for year, term in _TERM.findall(text)
        } | {
            (node["academic_year"], node["term"])
            for node in _walk(rows)
            if isinstance(node.get("academic_year"), int) and isinstance(node.get("term"), int)
        }
        self.now = min(self.terms, default=None)
        #: The hours on record by what they are of; see `_HOURS_OF`.
        self.hours: dict[str, set[float]] = {
            **self.credits,
            "remaining": self._still_to_earn(),
            "earned": set(self._figures_at("total_earned_credits", "credits_earned_registrar")),
            "total": set(self._figures_at("total_plan_credit_hours")),
            "room": self.rooms,
            "load": self.loads,
            "limit": self.limits,
        }
        #: Figures in the words of a rule: «أنهيت 90 ساعة» may be a condition of one.
        self.rule_figures = {
            float(number)
            for row in rows
            if row.get("tool") == "policy_lookup"
            for text in _texts(row)
            for number in re.findall(r"\d+(?:\.\d+)?", text.translate(ac._ARABIC_INDIC_DIGITS))
        }
        self.counts_left = set(
            self._figures_at("remaining_course_count", "courses_remaining", "remaining_courses")
        )
        self.registered_counts = set(self._figures_at("registered_course_count"))
        self.left_after_this_term = set(
            self._figures_at("remaining_credit_hours_after_the_courses_of_this_term")
        )
        self.courses_left_after_this_term = set(
            self._figures_at("remaining_course_count_after_the_courses_of_this_term")
        )
        self.codes = set().union(*(ac._course_codes_in_evidence(row) for row in rows), set())
        self.hours_on_record = set().union(*self.hours_needed.values(), *self.hours.values())
        self.hours_on_record |= {
            float(value)
            for node in _walk(rows)
            for key, value in node.items()
            if ("hour" in str(key) or "credit" in str(key))
            and isinstance(value, int | float)
            and not isinstance(value, bool)
        }

    def needed_for(self, courses: set[str]) -> str:
        """What the record says these courses need, in words for the model."""
        told = [
            f"{code} needs "
            + (
                ", ".join(
                    [
                        *sorted(self.requires[code]),
                        *(f"{hours:g} credit hours" for hours in sorted(self.hours_needed[code])),
                    ]
                )
                or "nothing"
            )
            for code in sorted(courses)
            if code in self.requires and code in self.hours_needed
        ]
        return f"{'; '.join(told)}." if told else "Leave it out, or look it up."

    def _requirements(self) -> tuple[dict[str, set[str]], set[tuple[str, str]]]:
        """What each course needs, where the whole list is on record, and each (first, then)."""
        requires: dict[str, set[str]] = {}
        pairs: set[tuple[str, str]] = set()

        def codes(rows: Any) -> set[str]:
            names = [
                str(row.get("code") or row.get("course_code") if isinstance(row, dict) else row)
                for row in (rows if isinstance(rows, list) else [])
            ]
            # «100(HOURS)» stands among the courses, and is a number of hours.
            return {
                ac._normalise_course_token(name)
                for name in names
                if name not in {"", "None"} and "HOURS" not in name
            }

        for row in self.rows:
            if row.get("tool") == "course_prerequisites" and row.get("course_code"):
                of = ac._normalise_course_token(row["course_code"])
                for programme in row.get("per_program") or []:
                    requires.setdefault(of, set()).update(codes(programme.get("prerequisites")))
                    self.hours_needed.setdefault(of, set()).update(
                        float(found)
                        for name in programme.get("prerequisites") or []
                        for found in re.findall(r"(\d+)\s*\(HOURS\)", str(name))
                    )
        for node in _walk(self.rows):
            code = ac._normalise_course_token(node.get("course_code") or node.get("code"))
            if not code:
                continue
            if isinstance(node.get("prerequisites"), list):
                requires.setdefault(code, set()).update(codes(node["prerequisites"]))
            for key in ("blocked_by", "missing_prerequisites", "still_also_waiting_on"):
                pairs |= {(each, code) for each in codes(node.get(key))}
            for key in ("listed_as_prerequisite_for", "sole_remaining_prerequisite_for"):
                pairs |= {(code, each) for each in codes(node.get(key))}
        pairs |= {(first, then) for then, firsts in requires.items() for first in firsts}
        return requires, pairs

    def _still_to_earn(self) -> set[float]:
        """The hours of the plan that are not earned yet, those of this term among them."""
        said = set(self._figures_at("credits_remaining_in_plan"))
        said = said or set(self._figures_at("remaining_credit_hours"))
        totals = set(self._figures_at("total_plan_credit_hours"))
        earned = set(self._figures_at("total_earned_credits", "credits_earned_registrar"))
        return said | {total - has for total in totals for has in earned if total > has}

    def _not_open(self) -> dict[str, list[str]]:
        """The courses whose requirements the student has not passed, with those requirements."""
        blocked: dict[str, list[str]] = {}
        opened: set[str] = set()
        passed = self.ended.get("passed", set())
        for node in _walk(self.rows):
            code = ac._normalise_course_token(node.get("course_code") or node.get("code"))
            if isinstance(node.get("prerequisite_blocked"), list):
                for row in node["prerequisite_blocked"]:
                    blocked.setdefault(ac._normalise_course_token(row.get("code")), [])
            if not code:
                continue
            lacking = node.get("missing_prerequisites")
            if node.get("prerequisites_satisfied") is True:
                opened.add(code)
            elif isinstance(lacking, list) and lacking and node.get("status") != "studying":
                blocked[code] = [str(each) for each in lacking]
            elif node.get("status") == "PREREQUISITE_BLOCKED":
                why = [str(row.get("code") or "") for row in node.get("blocked_by") or []]
                blocked[code] = [each for each in why if each]
            elif passed and isinstance(node.get("prerequisites"), list):
                names = [each for each in node["prerequisites"] if isinstance(each, str)]
                missing = [each for each in names if ac._normalise_course_token(each) not in passed]
                if any(ac._COURSE_TOKEN.fullmatch(each) for each in missing):
                    blocked.setdefault(code, missing)
        return {code: why for code, why in blocked.items() if code and code not in opened}

    def _figures_at(self, *keys: str) -> Iterator[float]:
        for node in _walk(self.rows):
            for key in keys:
                if isinstance(node.get(key), int | float) and not isinstance(node[key], bool):
                    yield float(node[key])

    def holds_the_class(
        self, codes: set[str], sections: set[str], days: set[str], times: set[str]
    ) -> bool:
        """Whether each section, day and time belongs to a class of one of these courses."""
        times = {time.zfill(5) for time in times}
        fitting = [
            row
            for row in self.classes
            if (not codes or row[0] in codes)
            and (not sections or row[1] in sections)
            and (not days or row[2] in days)
            and (not times or {row[3].zfill(5), row[4].zfill(5)} & times)
        ]
        return bool(fitting) and (
            codes <= {row[0] for row in fitting}
            and sections <= {row[1] for row in fitting}
            and days <= {row[2] for row in fitting}
            and times <= {time.zfill(5) for row in fitting for time in row[3:5]}
        )

    def fits_in_the_limit(self, codes: set[str]) -> bool:
        """Whether these courses surely fit: all their credits, a load and a limit are on record."""
        if not codes or not self.loads or not self.limits or not codes <= set(self.credits):
            return False
        return max(self.loads) + sum(max(self.credits[code]) for code in codes) <= min(self.limits)

    def loads_with(self, codes: Iterable[str]) -> set[float]:
        """The load of now with one, two or three of these courses."""
        sizes = [size for code in sorted(codes)[:8] for size in self.credits.get(code, ())]
        return {
            load + sum(added)
            for load in self.loads
            for count in (1, 2, 3)
            for added in combinations(sizes, count)
        }

    def credit_totals(self, codes: Iterable[str]) -> set[float]:
        """Recorded credit figures, a load with some of ``codes`` added or removed, and the room
        that a limit leaves above a load."""
        each = [max(self.credits[code]) for code in sorted(set(codes)) if self.credits.get(code)]
        sums = {
            sum(some)
            for size in range(1, min(len(each), 6) + 1)
            for some in combinations(each[:10], size)
        }
        totals = set(self.credit_figures) | sums
        for load in self.loads:
            totals |= {load + extra for extra in sums} | {load - extra for extra in sums}
        return totals | self.rooms


# ── sentences the results prove ────────────────────────────────────

#: «**لماذا؟**» or «الأسباب:», a line that only opens what follows it.
_HEADING = re.compile(r"^\s*(?:#+\s.*|.{1,70}[:：؟?]\W*)$")
#: A line of a list. Without its marks «* CS112» is an indented line.
_BULLET = re.compile(r"\s*(?:[-*•]|\d+[.)])\s|\s+\S")
_NO_SECTION = re.compile(
    r"(?:لا|ما|لم|ليس|ليست|بدون|دون)\s[^.!؟\n]{0,45}(?:شعب|أقسام|اقسام|أي قسم|قسم (?:مسجل|متاح|لهذ))"
    r"|لا\s+[يت]وجد\s+(?:لها?\s+)?(?:أي\s+)?(?:جدول\s+زمني|موعد|مواعيد)"
    r"|(?:شعبة|الشعبة|قسم|القسم)\s+غير\s+(?:مسجل|مدرج|متاح|متوفر|موجود)"
    r"|\b(?:no|not|without)\b[^.!?\n]{0,40}\bsections?\b",
    re.IGNORECASE,
)
#: «no section that fits» says something else than «no section».
_NO_SECTION_THAT_FITS = re.compile(
    r"تعارض|يتعارض|تتعارض|يناسب|تناسب|مناسب|توافق|تتوافق|خالي|\b(?:clash|conflict|fit|suit|free)",
    re.IGNORECASE,
)
_TOTAL = re.compile(
    r"مجموع|إجمالي|اجمالي|ساعاتك|\btotal\b|\byour (?:load|credits)\b", re.IGNORECASE
)
_FIGURE_OF_ANOTHER_KIND = (
    *ac._REMAINING_WORDS,
    *ac._EARNED_WORDS,
    *ac._POST_BASELINE_WORDS,
)


def _names_a_meeting(sentence: str) -> bool:
    return bool(
        ac._CLOCK_TOKEN.search(sentence)
        or ac._COHORT_SECTION_TOKEN.search(sentence)
        or ac._SECTION_NEAR.search(sentence)
        or ac._days_in_text(sentence)
    )


def _sections_in(text: str) -> set[str]:
    return {
        ac._normalise_section_label(found.group(1))
        for pattern in (ac._SECTION_NEAR, ac._COHORT_SECTION_TOKEN)
        for found in pattern.finditer(text)
    }


def _clocks_in(text: str) -> set[str]:
    return {ac._ascii_clock(found.group(1)) for found in ac._CLOCK_TOKEN.finditer(text)}


def _without_the_class(sentence: str) -> str:
    """The sentence with its section, days and times taken out: what else it says is still read."""
    for pattern in (ac._CLOCK_TOKEN, ac._SECTION_NEAR, ac._COHORT_SECTION_TOKEN):
        sentence = pattern.sub(" ", sentence)
    for _day, names in ac._DAY_ALIASES:
        for name in names:
            sentence = re.sub(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", " ", sentence)
    return sentence


#: What a number of hours is a number of, by the word that stands nearest to it.
_HOURS_OF = {
    "remaining": re.compile(r"متبقي|باقي|بقي|تبقى|\b(?:remaining|left)\b", re.IGNORECASE),
    "earned": re.compile(
        r"مكتسب|مجتاز|اجتزت|أنجزت|أنهيت|حصلت|\b(?:earned|completed|passed)\b", re.IGNORECASE
    ),
    "total": re.compile(
        r"من أصل|من اصل|لتصل إلى|إجمالي|اجمالي|كامل الخطة|\b(?:out of|total)\b", re.IGNORECASE
    ),
    "room": re.compile(
        r"(?:مساحة|مجال|طاقتك|السعة)(?:\s+(?:ال)?متبقية|\s+إضافية?)?(?:\s+تصل\s+إلى)?"
        r"|\b(?:room|space) (?:for|of)\b",
        re.IGNORECASE,
    ),
    "load": re.compile(
        r"مسجّ?ل|جدولك|\b(?:registered|enrolled|current load|timetable)\b", re.IGNORECASE
    ),
    "limit": re.compile(r"الحد|أقصى|\b(?:limit|maximum|cap)\b", re.IGNORECASE),
}
#: «73 من أصل 157», «مساحة 5 ساعات»: these speak of the figure after them.
_BEFORE_ITS_FIGURE = {"total", "room", "limit"}


#: «حتى 19 ساعة كحد أقصى»
_AS_A_LIMIT = re.compile(
    r"\s*(?:كحد\s+(?:أقصى|أعلى|أدنى)|(?:at most|maximum|max)\b)", re.IGNORECASE
)


#: «يسمح بالتسجيل حتى 19 ساعة»
_UP_TO = re.compile(
    r"(?:تسجيل|يسمح|مسموح)\S*[^.\d]{0,25}حتى\s+$|\b(?:register|allowed)\b[^.\d]{0,25}up to\s+$",
    re.IGNORECASE,
)
#: «يصبح إجمالي ساعاتك 16 ساعة»: the load of now with the advised course.
_BECOMES = re.compile(
    r"(?:[يت]صبح|[يت]صل|لإكمال|ليكتمل)\s+(?:إجمالي|مجموع|ساعاتك|عبئك|جدولك)[^.\d]{0,30}$"
    r"|\b(?:becomes?|brings? (?:you|your \w+) to|total of)[^.\d]{0,20}$",
    re.IGNORECASE,
)
#: What is left counted without the courses of this term, which the sentence has to say.
_AFTER_THIS_TERM = re.compile(
    r"بعد[^.\n]{0,40}(?:الفصل|الحالي|هذا|المسجل)|\bafter\b[^.\n]{0,40}\b(?:term|current|registered)",
    re.IGNORECASE,
)


_COMMA = re.compile("[\u060c,;\u061b]")


def _hours_said(sentence: str) -> list[tuple[float, str]]:
    """Each number of hours in a sentence, with what it is of: a kind above or a course code."""
    marks = [
        (found.start(), found.end(), kind)
        for kind, pattern in _HOURS_OF.items()
        for found in pattern.finditer(sentence)
    ]
    marks += [
        (found.start(), found.end(), ac._normalise_course_token(found.group(0)))
        for found in ac._COURSE_TOKEN.finditer(sentence)
    ]
    said: list[tuple[float, str]] = []
    for figure in ac._CREDIT_FIGURE.finditer(sentence):
        apart = sorted(
            (
                max(start - figure.end(), figure.start() - end, 0)
                # «73 ساعة، ويتبقى لك 84»: a word behind the comma is of the next figure.
                + (
                    20
                    if start > figure.end() and _COMMA.search(sentence[figure.end() : start])
                    else 0
                ),
                kind,
            )
            for start, end, kind in marks
            if kind not in _BEFORE_ITS_FIGURE or end <= figure.start()
        )
        if _AS_A_LIMIT.match(sentence, figure.end()) or _UP_TO.search(sentence[: figure.start()]):
            apart = [(0, "limit")]
        elif _BECOMES.search(sentence[: figure.start()]):
            apart = [(0, "after")]
        for number in ac._credit_figures(figure.group(0)):
            said.append((number, apart[0][1] if apart else ""))
    return said


_JOINED = {
    "load": re.compile(
        r"(?:مسجّ?لة?|\b(?:registered|enrolled))\s+(?:حالي\S*\s+|بالفعل\s+|في\s+|ل\S?\s*|for\s+|in\s+)*$",
        re.IGNORECASE,
    ),
    "limit": re.compile(
        r"(?:الحد\s+(?:الأعلى|الأقصى|الأدنى)|\b(?:limit|maximum|minimum))\s+(?:هو\s+|is\s+|of\s+)?$",
        re.IGNORECASE,
    ),
}


#: «14 ساعة (وهي الحد الأدنى المسموح به)»
_IS_THE_LIMIT = re.compile(
    r"\W*(?:و?ه[وي]\s+|which is )(?:the )?(?:(الحد\s+الأدنى|minimum)"
    r"|الحد\s+(?:الأعلى|الأقصى)|maximum|limit)",
    re.IGNORECASE,
)


def _hours_joined_wrongly(sentence: str, record: _Record) -> bool:
    """«مسجل 19 ساعة», «الحد الأعلى 14 ساعة», «GS104 (4 ساعات)»: a figure right after its word."""
    for figure in ac._CREDIT_FIGURE.finditer(sentence):
        named = _IS_THE_LIMIT.match(sentence, figure.end())
        if named:
            known = record.least if named.group(1) else record.limits
            if known and not ac._credit_figures(figure.group(0)) <= known:
                return True
        before = sentence[: figure.start()]
        numbers = ac._credit_figures(figure.group(0))
        for kind, pattern in _JOINED.items():
            known = record.hours[kind] | (record.least if kind == "limit" else set())
            if known and pattern.search(before) and not numbers <= known:
                return True
        up_to = _AS_A_LIMIT.match(sentence, figure.end()) or _UP_TO.search(before)
        if up_to and record.limits and not numbers <= record.limits | record.least:
            return True
        course = re.search(rf"({ac._COURSE_TOKEN.pattern})\s*[(:–—-]\s*$", before)
        code = ac._normalise_course_token(course.group(1)) if course else ""
        if record.credits.get(code) and not numbers <= record.credits[code]:
            return True
    return False


def _hours_left_wrongly(sentence: str, record: _Record, codes: set[str], around: str) -> bool:
    """A figure of the hours still to earn, or of the load to come, that the results do not give."""
    left = record.hours["remaining"] | record.rooms
    if _AFTER_THIS_TERM.search(around):
        left = left | record.left_after_this_term
    to_come = record.loads_with(codes)
    for number, kind in _hours_said(sentence):
        if kind == "remaining" and record.hours["remaining"] and number not in left:
            return True
        if kind == "after" and to_come and number not in to_come | record.loads:
            return True
        earned = record.hours["earned"]
        if kind == "earned" and earned and number not in earned | record.rule_figures:
            if not _IF.search(sentence):
                return True
    count = ac._course_count_figures(sentence)
    left_later = record.courses_left_after_this_term
    # Before the term ends, those of this term are left too.
    most = max(record.registered_counts, default=0)
    left_now = {number + more for number in left_later for more in range(int(most) + 1)}
    known = left_later if _AFTER_THIS_TERM.search(around) else left_now | record.counts_left
    return bool(
        known
        and count
        and not count <= known
        and _HOURS_OF["remaining"].search(sentence)
        and not _TERM_WORD.search(sentence)
        and not ac._course_codes_in_text(sentence)
    )


_TERM_WORD = re.compile(r"مسجل|هذا الفصل|\b(?:registered|this term)\b", re.IGNORECASE)


def _hours_are_recorded(sentence: str, record: _Record, codes: set[str], around: str) -> bool:
    said = _hours_said(sentence)
    sizes = set().union(*(record.credits.get(code, set()) for code in codes), set())
    # Without a word beside it, «إضافة مقرر بـ 2 ساعة», a figure is the size of a course named.
    known = {**record.hours, "after": record.loads_with(codes), "": sizes}
    if _AFTER_THIS_TERM.search(around):
        known["remaining"] = known["remaining"] | record.left_after_this_term
    return bool(said) and all(number in known.get(kind, set()) for number, kind in said)


_HABIT = re.compile(
    r"ذاكر|مذاكر|يومي|كل يوم|في اليوم|أسبوعي|في الأسبوع|نوم|تنام"
    r"|\b(?:(?:a|per|each|every) (?:day|week|night)|daily|weekly|stud(?:y|ying)|sleep|revision)\b",
    re.IGNORECASE,
)


_IF_THERE_IS_A_CLASH = re.compile(
    r"\W*[وف]?(?:إذا|اذا|لو|if)\s+(?:كان|وجد|ظهر|حصل|there|you)[^.،,\n]{0,40}"
    r"(?:تعارض|تداخل|clash|conflict|overlap)\w*(?:\s+(?:في|مع|بين|in|with|between)\s+(?:your\s+)?\w+)?",
    re.IGNORECASE,
)


def _is_a_habit(sentence: str) -> bool:
    """Hours of study or sleep: no course is named, and nothing of the plan."""
    return bool(
        _HABIT.search(sentence)
        and ac._credit_figures(sentence)
        and max(ac._credit_figures(sentence)) <= 40
        and not ac._course_codes_in_text(sentence)
        and not any(
            _HOURS_OF[kind].search(sentence) for kind in ("remaining", "earned", "load", "limit")
        )
    )


_REGISTERED_NOW = re.compile(r"مسجل|جدولك|\b(?:registered|enrolled)\b", re.IGNORECASE)


def _is_proven(
    sentence: str,
    codes: list[str],
    record: _Record,
    answer_codes: set[str],
    objections: Callable[[str], list[str]],
    around: str = "",
) -> bool:
    """Whether the results prove all that the check objected to in this sentence."""
    named = ac._course_codes_in_text(sentence)
    if not named <= record.codes:
        return False
    sections = _cohort_sections(sentence)
    if (condition := _IF_THERE_IS_A_CLASH.match(sentence)) and not named:
        # «إذا كان هناك تعارض فراجع المرشد» says of no clash that there is one; the rest counts.
        return not objections(re.sub(r"^\s*ف", " ", sentence[condition.end() :]))
    if _is_a_habit(sentence):
        # «ذاكر 3 ساعات يوميًا» says nothing of the record.
        return not objections(ac._CREDIT_FIGURE.sub(" ", sentence))
    if sections and named and not _clocks_in(sentence) and not ac._days_in_text(sentence):
        # «M35 of GSE1 does not clash with AI221»: each section is of a course of the sentence.
        return bool(
            set(codes) == {UNSUPPORTED_ACADEMIC_FACT}
            and all(any((c, each) in record.sections for c in named) for each in sections)
            and not objections(_without_the_class(sentence))
        )
    if _names_a_meeting(sentence):
        # One course to a sentence: with two, a time could be the time of the other.
        return bool(
            set(codes) == {UNSUPPORTED_ACADEMIC_FACT}
            and len(named) == 1
            and ac._schedule_kind_from_text(sentence) in {"", "PROPOSAL"}
            and record.holds_the_class(
                named, _sections_in(sentence), ac._days_in_text(sentence), _clocks_in(sentence)
            )
            and not objections(_without_the_class(sentence))
        )
    against = set(codes)
    if (
        against == {UNSUPPORTED_ACADEMIC_FACT}
        and named
        and named <= record.without_a_section
        and _NO_SECTION.search(_MARKS.sub("", sentence))
    ):
        return True
    figures_only = {
        EXACT_ACADEMIC_FIGURE_MISMATCH,
        UNSUPPORTED_ACADEMIC_FACT,
        POLICY_FIGURE_MISMATCH,
    }
    if against <= figures_only:
        rest = ac._CREDIT_FIGURE.sub(" ", sentence)
        counted = ac._course_count_figures(sentence)
        if counted and counted <= record.registered_counts and _REGISTERED_NOW.search(sentence):
            rest = ac._COURSE_COUNT_FIGURE.sub(" ", rest)
        if (
            counted
            and counted <= record.courses_left_after_this_term
            and _HOURS_OF["remaining"].search(sentence)
            and _AFTER_THIS_TERM.search(around)
        ):
            rest = ac._COURSE_COUNT_FIGURE.sub(" ", rest)
            if not ac._CREDIT_FIGURE.search(sentence) and not objections(rest):
                return True
        if _hours_are_recorded(sentence, record, named or answer_codes, around) and not objections(
            rest
        ):
            return True
        if against == {UNSUPPORTED_ACADEMIC_FACT} and named and named <= (record.addable or set()):
            # «GSE1 (2 ساعات) يناسب هذه المساحة»: the function of additions says that it fits.
            if not objections(_FITS.sub(" ", rest)) and not (
                _hours_said(sentence) and not _hours_are_recorded(sentence, record, named, around)
            ):
                return True
    if against <= {EXACT_ACADEMIC_FIGURE_MISMATCH, UNSUPPORTED_ACADEMIC_FACT}:
        # Beside a course, the grade average reads as a figure of the course. It has its own check.
        if _AVERAGE.search(sentence) and _DECIMAL.search(sentence):
            if not objections(_DECIMAL.sub(" ", sentence)):
                return True
    if against == {UNSUPPORTED_ACADEMIC_FACT} and named:
        states = _states_in(sentence)
        if (
            len(states) == 1
            and named <= record.ended.get(states[0], set())
            and not objections(_ENDED[states[0]].sub(" ", sentence))
        ):
            return True
    # Beside a course, a figure reads as the credits of that course, so there the sentence has to
    # say that it speaks of a total. The figure must be all that the check has against it.
    if against == {EXACT_ACADEMIC_FIGURE_MISMATCH} or (
        against <= {EXACT_ACADEMIC_FIGURE_MISMATCH, UNSUPPORTED_ACADEMIC_FACT}
        and _TOTAL.search(_MARKS.sub("", sentence))
        and not objections(ac._CREDIT_FIGURE.sub(" ", sentence))
    ):
        figures = ac._credit_figures(sentence)
        others = (
            ac._course_count_figures(sentence)
            | ac._term_figures(sentence)
            | ac._figures(ac._PERCENT_FIGURE, sentence)
        )
        return bool(
            figures
            and not others
            and not ac._has_words(sentence, _FIGURE_OF_ANOTHER_KIND)
            and figures <= record.credit_totals(named or answer_codes)
        )
    return False


def _without_proven_headings(lines: list[str], record: _Record) -> list[str]:
    """«Your current load:» over a list of the registered courses is true of each of them.

    The check reads the heading into every line under it, and knows the registered courses only
    from the timetable functions."""
    lines = list(lines)
    registered = record.ended.get("studying", set())
    for at, line in enumerate(lines):
        if not _HEADING.search(line) or _states_in(line) != ["studying"]:
            continue
        if ac._course_codes_in_text(line):
            continue
        below: list[str] = []
        for each in lines[at + 1 :]:
            if not _BULLET.match(each):
                break
            below.append(each)
        codes = [ac._course_codes_in_text(each) for each in below]
        if below and all(codes) and set().union(*codes) <= registered:
            lines[at] = " "
    return lines


# ── what only a free answer can get wrong ──────────────────────────

_RULE_CLAIM = re.compile(
    r"لائح|لوائح|(?:نظام|أنظمة|انظمة|سياسة|قوانين)\s+الجامعة|النظام\s+الجامعي|تنص\s"
    r"|\bregulations?\b|\buniversity\s+(?:rules?|polic(?:y|ies))\b",
    re.IGNORECASE,
)
#: A way round a rule, and who grants it. «راجع مرشدك» is no such thing.
_PERMISSION = re.compile(
    r"إذن\s+خاص|استثناء|المخول\w*\s+ب(?:قبول|الموافقة|منح|استقبال)|تدخل\s+يدوي|إضافة\s+خاصة|موافقة\s+(?:خاصة|من|عميد|العميد|رئيس|القسم|الكلية|العمادة)|عميد\s"
    r"|\b(?:special (?:permission|approval)|waiver|the dean|dean's)\b",
    re.IGNORECASE,
)
#: «الأستاذ د. محمد»: a title with a name after it.
_PERSON = re.compile(
    r"(?:(?<!\w)(?:أ\.?\s?د\.|د\.|الدكتورة?|دكتورة?|الأستاذة?)|\b(?:Dr|Prof|Professor)\b\.?)\s*(?:د\.\s*)?"
    r"(?!(?:المقرر|المادة|المواد|المشرفة?|المساعدة?|المشاركة?|المسؤولة?|المختصة?|المعنية?|القسم"
    r"|الشعبة|الرياضيات|الفيزياء|الكيمياء|الأحياء|الإحصاء|البرمجة|الحاسب|اللغة|الإنجليزي\w*"
    r"|الأكاديمية?|الجامعية?|الذي|التي|الخاصة?|حول|عند|قبل|بعد|بشأن|بخصوص|مباشرة|لمعرفة|للسؤال"
    r"|للتأكد|ليساعدك|وسيساعدك|أثناء|خلال|حتى|إذا|لأن|عبر)\b)([\u0621-\u064a]{3,}|[A-Z][a-z]{2,})"
)
_NOT_A_CLAIM = re.compile(
    r"(?:^|\s)(?:[وف]?(?:لا|لم|لن|ما)|ليس|غير|راجع|اسأل|تأكد|تحقق|تواصل|يرجى)\s"
    r"|\b(?:not|no|cannot|can't|check|ask|confirm|contact)\b",
    re.IGNORECASE,
)
_GUARANTEE = re.compile(
    r"(?<!غير )(?<!ليس )(?<!ليست )(?<!\w)(?:و?ال|و)?(?:مضمون[ةه]?|أضمن\s+لك|اضمن\s+لك)(?!\w)"
    r"|(?<!not )(?<!no )\bguaranteed?\b",
    re.IGNORECASE,
)
#: A field or code of a function result, such as fits_this_term or NOT_ON_FILE.
_INTERNAL_WORD = re.compile(r"(?<![\w/.])[A-Za-z]+(?:_[A-Za-z0-9]+)+(?![\w/])")
#: «سجّل» and «تسجّل», not «السجل» or «سجلك الأكاديمي», which are the record.
_REGISTER = r"(?<![\u0621-\u064a\u0651])[وف]?[أاتين]?سجّ?ل(?!ك|ات|ين|\s+الأكاديمي)"
_ADVICE = re.compile(
    rf"نصح|أقترح|اقترح|يقترح|أوص|وصي|{_REGISTER}|خذ|اختر|أضف|إضاف[ةت]|ابدأ|ركز|الأنسب|الأفضل|الأهم|أهم"
    r"|\b(?:recommend|suggest|take|add|choose|register|best|start with|focus on)\b",
    re.IGNORECASE,
)
#: Advice to take a course now, not to work on one that the student is in.
_TAKE = re.compile(
    rf"{_REGISTER}|تسجيل|الخيار|الأنسب|best (?:option|choice)|أضف|اضف|إضاف[ةت]|اضاف[ةت]|خذ|تأخذ|اختر"
    r"|\b(?:take|taking|register|enrol|add|adding|choose|sign up)\b",
    re.IGNORECASE,
)
_NEXT_TERM = re.compile(r"القادم|المقبل|لاحق|\b(?:next term|later)\b", re.IGNORECASE)
#: Advice for a later term, or that says itself that the course is closed.
_LATER = re.compile(
    r"القادم|المقبل|لاحق|مقفل|محجوب|(?<![\u0621-\u064a])(?:بعد|ليست?|غير|لا)(?![\u0621-\u064a])"
    r"|\b(?:next|later|after|once|until|future|locked|blocked|not)\b",
    re.IGNORECASE,
)
_OFFERS_TO_ACT = re.compile(
    r"(?:أبدأ|أقوم|أتولى|أباشر)\s+(?:في\s+)?ب?(?:ال)?(?:إجراءات|تسجيل|إضافة)"
    r"|(?:أسجلها?|أسجلك|أحجز)(?:\s+(?:لك|في))|سأسجل|سأقوم\s+بتسجيل"
    r"|\b(?:shall|should|can) I (?:register|enrol|add) |\bI (?:can|will|could) (?:register|enrol)\b",
    re.IGNORECASE,
)
_WHAT_IT_OPENS = re.compile(
    r"متطلب|(?<![\u0621-\u064a])(?:[وف]?[يت]فتح|لمواد|لمقررات)|\b(?:prerequisite|opens?|unlocks?|leads? to|required for)\b",
    re.IGNORECASE,
)
_EXCEEDS = re.compile(r"[يت]?تجاوز|\b(?:exceed|over the limit)", re.IGNORECASE)
_AVERAGE = re.compile(r"معدل|\b(?:GPA|average)\b", re.IGNORECASE)
#: «معدلك 5 من 5»: a whole number, known as an average by the scale behind it.
_WHOLE_OF_THE_SCALE = re.compile(
    r"(?<![\d.٫])([0-5])(?=\s*(?:من|out of|/)\s*[45](?!\d))", re.IGNORECASE
)
#: The scale, «من 5.00», and an aim, «لو رفعت معدلك إلى 3.00», are not the student's average.
_SCALE = re.compile(r"(?:من|out of|/)\s*[45](?:[.٫]0{1,2})?(?!\d|[.٫]\d)", re.IGNORECASE)
_AIM = re.compile(r"رفع|هدف|[يت]صل\s+إلى|\b(?:raise|reach|target|goal)\b", re.IGNORECASE)
_DECIMAL = re.compile(r"(?<![\d.٠-٩])([0-9٠-٩][.٫][0-9٠-٩]{1,2})(?![\d٠-٩])")
_MONTHS = (
    "محرم|صفر|ربيع|جمادى|رجب|شعبان|رمضان|شوال|ذو|يناير|فبراير|مارس|أبريل|ابريل|مايو|يونيو|يوليو"
    "|أغسطس|اغسطس|سبتمبر|أكتوبر|اكتوبر|نوفمبر|ديسمبر|january|february|march|april|may|june|july"
    "|august|september|october|november|december"
)
MONTHS_AR = (
    *("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر"),
    *("أكتوبر", "نوفمبر", "ديسمبر"),
)
#: The months of the common calendar, for the day of the week. Of a Hijri date no one can tell it.
_MONTH_NUMBER = {
    name: number
    for names in (
        " ".join(MONTHS_AR),
        "يناير فبراير مارس ابريل مايو يونيو يوليو اغسطس سبتمبر اكتوبر نوفمبر ديسمبر",
        "january february march april may june july august september october november december",
    )
    for number, name in enumerate(names.split(), start=1)
}
_WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
_WEEKDAY_NAME = "|".join(
    sorted(
        (
            *(
                "الاثنين",
                "الإثنين",
                "الثلاثاء",
                "الأربعاء",
                "الاربعاء",
                "الخميس",
                "الجمعة",
                "السبت",
            ),
            *("الأحد", "الاحد", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"),
            "Sunday",
        ),
        key=len,
        reverse=True,
    )
)
_DATE = re.compile(
    rf"(?:(?P<weekday>{_WEEKDAY_NAME})\s*[،,(]?\s*(?:الموافق\s*)?(?:the\s+)?)?"
    rf"(?:(?<!\d)(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s*[-/]?\s*(?:من\s+|of\s+)?(?P<month>{_MONTHS})\b"
    rf"|\b(?P<month_first>{_MONTHS})\s+(?P<day_after>\d{{1,2}})(?:st|nd|rd|th)?\b)"
    r"(?:\s*[-/,،]?\s*(?P<year>\d{4}))?",
    re.IGNORECASE,
)


#: «ذاكر من 20:00» is advice about the evening, not the time of a class.
_STUDY_TIME = re.compile(
    r"ذاكر|مذاكر|راجع|مراجعة|نوم|تنام|\b(?:study|studying|revis\w+|sleep)\b", re.I
)


#: «لا يتعارض مع محاضرتك التي تنتهي 15:00» speaks of the time of another course as well.
_BESIDE_ANOTHER = re.compile(
    r"تعارض|بعد|قبل|بين|مع محاضر|\b(?:clash|conflict|after|before|between)", re.IGNORECASE
)


def _class_is_wrong(sentence: str, named: set[str], times: set[str], record: _Record) -> bool:
    """Whether a sentence puts a course at a section, day or time that no result gives it."""
    if len(named) != 1 or _BESIDE_ANOTHER.search(sentence):
        return not record.holds_the_class(set(), set(), set(), times)
    starts = sorted(
        {
            found.start(1): ac._normalise_section_label(found.group(1))
            for pattern in (ac._SECTION_NEAR, ac._COHORT_SECTION_TOKEN)
            for found in pattern.finditer(sentence)
        }.items()
    )
    sections = {section for _at, section in starts}
    if not record.holds_the_class(named, sections, ac._days_in_text(sentence), times):
        return True
    # «M35 الاثنين أو M37 الثلاثاء»: each section with the days written after it.
    ends = [at for at, _section in starts[1:]] + [len(sentence)]
    return len(sections) > 1 and any(
        not record.holds_the_class(named, {section}, ac._days_in_text(sentence[at:end]), set())
        for (at, section), end in zip(starts, ends, strict=True)
    )


def _cohort_sections(text: str) -> set[str]:
    return {
        ac._normalise_section_label(found.group(1))
        for found in ac._COHORT_SECTION_TOKEN.finditer(text)
    }


#: «لا يتعارض مع جدولك»: a claim about the classes of a course.
_FITS = re.compile(
    r"(?:لا|دون|بدون|غير)\s+(?:أي\s+)?[يت]?ت?عارض"
    r"|[يت]ناسب\s+(?:مع\s+)?(?:جدولك|وقتك|هذه المساحة)"
    r"|\b(?:does not|doesn't|no|without(?: any)?) (?:clash|conflict)|\bfits? (?:in |into )?your"
    r" (?:timetable|schedule)\b",
    re.IGNORECASE,
)


def _classes_as_recorded(lines: list[str], record: _Record, said: str) -> Iterator[Problem]:
    """«موعده الأحد 08:00» names no course: it speaks of the one named last."""
    above: set[str] = set()
    for line in lines:
        for sentence in ac._clauses(line):
            here = ac._course_codes_in_text(sentence)
            spoken_of = here | above
            above = here or above
            strange = {
                section
                for section in _cohort_sections(sentence) - _cohort_sections(said)
                if spoken_of and not any((code, section) in record.sections for code in spoken_of)
            }
            if strange:
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    f"{', '.join(sorted(strange))} is not a section of "
                    f"{', '.join(sorted(spoken_of))} in any function result.",
                )
                continue
            if here <= record.without_a_section and _FITS.search(sentence):
                bare = above & record.without_a_section
                if bare and bare == above:
                    yield Problem(
                        line,
                        UNSUPPORTED_ACADEMIC_FACT,
                        f"{', '.join(sorted(bare))} has no section on file, so nothing is known "
                        "of whether it fits the timetable.",
                    )
                    continue
            # Of a course that no result has a class of, `check_answer` has said what there is.
            named = above & {row[0] for row in record.classes}
            times = _clocks_in(sentence) - _clocks_in(said)
            if not times or _STUDY_TIME.search(sentence) or ac._ADMIN_TIME_SPAN.search(sentence):
                continue
            if (here and not named) or not _class_is_wrong(sentence, named, times, record):
                continue
            about = ", ".join(sorted(named)) or "any course"
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                f"This section, day and time is not recorded for {about}. Name the course, and "
                "copy its section, day and times from the function result.",
            )


#: «مسجل» is also "recorded": «لا يوجد موعد مسجل لهذا المقرر» says nothing of a registration.
_REGISTERED = re.compile(
    r"(?<!\w)(?:أنت\s+مسجّ?لة?|مسجّ?لة?\s+(?:حالي\S*\s+)?في|سجّ?لت"
    r"|(?:ال)?(?:مواد|مقررات|جدول)ك?\s+(?:الحالية?\s+)?المسجلة?)(?!\w)"
    r"|\byou(?: are|'re)(?: already| currently)? (?:registered|enrolled)\b"
    r"|\bregistered (?:in|schedule|timetable|courses)\b"
    r"|تدرس\w*\s+حالي|\b(?:currently|now) \W?(?:being )?stud(?:ying|ied)\b",
    re.IGNORECASE,
)
_ENDED = {
    "studying": _REGISTERED,
    "failed": re.compile(r"رسبت|رسوبك|راسب|\byou (?:have )?failed\b", re.IGNORECASE),
    "passed": re.compile(
        r"اجتزت|نجحت|أنهيت|انهيت|أكملت|(?<!\w)درست(?!\w)"
        r"|\byou(?: have|'ve)?(?: already)? (?:passed|completed|finished)\b",
        re.IGNORECASE,
    ),
}
_IF = re.compile(
    r"(?:^|\s)(?:[وف]?(?:لو|إذا|اذا|إن|بعد|عندما|متى))\s|\b(?:if|once|after|when|until)\b",
    re.IGNORECASE,
)
#: A denial that ends where the word it denies begins: «لم تكن قد اجتزت».
_DENIED = re.compile(
    r"(?:^|\s)[وف]?(?:لم|ما|لا|لن|غير|ليس|ليست|لست)\s+(?:[^\s،,]+\s+){0,3}$|\b(?:not|never)\s+(?:[^\s،,]+\s+){0,3}$",
    re.IGNORECASE,
)


#: «يجب أن تكون قد نجحت في CS211»: a condition, and not what the student did.
_MUST_HAVE = re.compile(
    r"(?:يجب|لازم|ينبغي|يشترط|يتعين)\s+(?:عليك\s+)?(?:أن\s+)?(?:[تي]كون|[تي]نجح|[تي]جتاز|اجتياز|إنهاء|[تي]نهي)"
    r"|(?:تحتاج(?:ين)?\s+(?:\S+\s+)?إلى|[يت]تطلب|[يت]شترط)\s+(?:إكمال|اجتياز|إنهاء|إتمام)"
    r"|\b(?:must|need to|have to|should)\s+(?:first\s+)?(?:have\s+)?(?:pass|complete|finish)",
    re.IGNORECASE,
)


def _states_in(sentence: str) -> list[str]:
    """What a sentence says of its courses: passed, failed or registered."""
    if _IF.search(sentence) or _MUST_HAVE.search(sentence):
        return []
    plain = _MARKS.sub("", sentence)
    said = {state: words.search(plain) for state, words in _ENDED.items()}
    if any(found and _DENIED.search(plain[: found.start()]) for found in said.values()):
        return []
    states = [state for state, found in said.items() if found]
    if not states and ac._schedule_kind_from_text(plain) == "REGISTERED":
        return ["studying"]
    return states


_NOT_PASSED = re.compile(
    r"(?:لم|ما)\s+(?:[تي]جتاز\S*|[تي]جتز\S*|اجتزت\S*|[تي]نجح\S*|نجحت|[تي]كمل\S*|أكملت|[تي]نه\S*|أنهيت)"
    r"|\b(?:not|n't|never)\s+(?:yet\s+)?(?:passed|completed|finished)\b",
    re.IGNORECASE,
)


def _how_courses_ended(lines: list[str], record: _Record) -> Iterator[Problem]:
    named: set[str] = set()
    listed = ""  # what the heading says of the courses listed under it
    for line in lines:
        if _HEADING.search(line) and not ac._course_codes_in_text(line):
            states = _states_in(line)
            listed = states[0] if len(states) == 1 else ""
        elif not _BULLET.match(line):
            listed = ""
        elif listed and record.ended.get(listed):
            wrong = ac._course_codes_in_text(line) - record.ended[listed]
            if wrong:
                yield _not_so(line, wrong, listed)
        for sentence in ac._clauses(line):
            if (denied := _NOT_PASSED.search(_MARKS.sub("", sentence))) and not _IF.search(
                sentence
            ):
                # «لأنك لم تجتز MATH101»: what stands behind the denial.
                behind = re.split(
                    r"لكن|\bbut\b", _MARKS.sub("", sentence)[denied.end() :], maxsplit=1
                )[0]
                behind = ac._course_codes_in_text(behind)
                if passed := behind & record.ended.get("passed", set()):
                    yield Problem(
                        line,
                        UNSUPPORTED_ACADEMIC_FACT,
                        f"{', '.join(sorted(passed))}: the student has passed it.",
                    )
            here = ac._course_codes_in_text(sentence)
            named = here or named
            said = _states_in(sentence)
            # With both in one sentence nothing says which course goes with which.
            if len(said) != 1 or not named or not record.ended.get(said[0]):
                continue
            # «أنت مسجل في 6 مقررات أخرى» is not about the course named before it.
            if said[0] == "studying" and not here:
                continue
            wrong = named - record.ended[said[0]]
            if wrong:
                yield _not_so(line, wrong, said[0])


def _not_so(line: str, codes: set[str], state: str) -> Problem:
    return Problem(
        line,
        UNSUPPORTED_ACADEMIC_FACT,
        f"{', '.join(sorted(codes))}: not among the courses the student "
        + ("is registered in." if state == "studying" else f"has {state}."),
    )


def weekday_beside(text: str) -> str:
    """«22-أغسطس-2026» with its weekday before it, where the text is that date and nothing else."""
    found = _DATE.fullmatch(text.strip())
    if not found or found["weekday"] or not found["year"]:
        return text
    _none, day, month, year = next(_dates_in(text))
    weekday = _weekday_of(day, month, year) if year else ""
    if not weekday:
        return text
    names = dict(ac._DAY_ALIASES)[weekday]
    if text.isascii():
        return f"{max(filter(str.isascii, names), key=len).capitalize()} {text}"
    return f"{next(name for name in names if not name.isascii())} {text}"


def _month(name: str) -> str:
    """One name for «August», «Aug» and «أغسطس». A Hijri month keeps its own."""
    folded = ac._fold(name)
    number = {ac._fold(each): at for each, at in _MONTH_NUMBER.items()}.get(folded)
    return (
        ac._fold(next(k for k, at in _MONTH_NUMBER.items() if at == number)) if number else folded
    )


def _dates_in(text: str) -> Iterator[tuple[str, str, str, int | None]]:
    """Each date as (weekday, day, month, year), with an empty weekday or no year if none is said."""
    for found in _DATE.finditer(text.translate(ac._ARABIC_INDIC_DIGITS)):
        weekday = found["weekday"]
        yield (
            ac._canonical_day(weekday) if weekday else "",
            str(int(found["day"] or found["day_after"])),
            _month(found["month"] or found["month_first"]),
            int(found["year"]) if found["year"] else None,
        )


def _weekday_of(day: str, month: str, year: int) -> str:
    """The day of the week, or nothing for a Hijri month and for a date that does not exist."""
    number = {ac._fold(name): at for name, at in _MONTH_NUMBER.items()}.get(month)
    try:
        return _WEEKDAYS[date(year, number, int(day)).weekday()] if number else ""
    except ValueError:
        return ""


def _wrong_dates(line: str, on_record: list[tuple[str, str, str, int | None]]) -> str:
    """What is wrong with the dates of a line, or nothing."""
    for weekday, day, month, year in _dates_in(line):
        same = [row for row in on_record if row[1:3] == (day, month)]
        if not same or (year and not any(row[3] in {year, None} for row in same)):
            return "This date is in no function result."
        years = {year} if year else {row[3] for row in same if row[3]}
        right = {_weekday_of(day, month, each) for each in years if each} - {""}
        right |= {row[0] for row in same if row[0]}
        if weekday and weekday not in right:
            return "The day of the week does not go with this date. Copy it, or leave it out."
    return ""


_LAST_DAY = re.compile(
    r"آخر\s+(?:يوم|موعد|فرصة)|[يت]نتهي|نهاية|\b(?:last (?:day|date)|deadline|ends?|closes?)\b",
    re.IGNORECASE,
)
_FIRST_DAY = re.compile(r"[يت]?بدأ|بداية|من\s|\b(?:start|begin|open|from)", re.IGNORECASE)
_HAS_PASSED = re.compile(
    r"مضى|مضت|انتهى|انتهت|انقض|فات|أغلق|مر\s|سابق|كان"
    r"|\b(?:passed|past|over|closed|was|ended|already)\b",
    re.IGNORECASE,
)


def _wrong_edge(line: str, record: _Record, whole: str) -> str:
    """The first day of a period given as its last, or a deadline of the past told as one to come."""
    if not _LAST_DAY.search(line):
        return ""
    said = {row[1:3] for row in _dates_in(line)}
    for node in _walk(record.rows):
        starts, ends = node.get("starts"), node.get("ends")
        if not (isinstance(starts, str) and isinstance(ends, str)) or _FIRST_DAY.search(line):
            continue
        first = {row[1:3] for row in _dates_in(starts)}
        last = {row[1:3] for row in _dates_in(ends)}
        if said & first and not said & last:
            return f"This is the first day of the period. Its last day is {ends}."
    # «من 1 ديسمبر وينتهي 31 ديسمبر»: the day behind the word is the last one.
    last_word = _LAST_DAY.search(line)
    told = list(_dates_in(line[last_word.start() :] if last_word else line))
    told = told or list(_dates_in(line))
    today = max((_as_date(row.get("today")) for row in record.rows), default=None, key=_or_first)
    if today and not _HAS_PASSED.search(whole):
        years = {found.year for found in map(_as_date, _texts(record.rows)) if found}
        open_since = {
            _as_date(node.get("starts"))
            for node in _walk(record.rows)
            if isinstance(node.get("ends"), str) and _or_first(_as_date(node["ends"])) >= today
        }
        for _weekday, day, month, year in told:
            when = [_as_date(f"{day} {month} {each}") for each in ({year} if year else years)]
            if when and all(each and each < today and each not in open_since for each in when):
                return (
                    f"This day has passed: today is {today.isoformat()}. Say that it has passed, "
                    "and do not tell the student to act before it."
                )
    return ""


_NUMERIC_DATE = re.compile(
    r"(?<![\d/-])(?:(\d{4})([-/])(\d{1,2})\2(\d{1,2})|(\d{1,2})([-/])(\d{1,2})\6(\d{4}))(?![\d/-])"
)


def _numeric_dates(text: str) -> set[tuple[int, int, int]]:
    """«2026-09-30» and «15/3/1448» as (year, month, day)."""
    return {
        (int(found[1]), int(found[3]), int(found[4]))
        if found[1]
        else (int(found[8]), int(found[7]), int(found[5]))
        for found in _NUMERIC_DATE.finditer(text.translate(ac._ARABIC_INDIC_DIGITS))
    }


def _or_first(day: date | None) -> date:
    return day or date.min


def _as_date(text: Any) -> date | None:
    """The one date that a text is, or nothing."""
    found = list(_dates_in(text)) if isinstance(text, str) and len(text) < 40 else []
    if len(found) != 1 or not found[0][3]:
        return None
    _weekday, day, month, year = found[0]
    number = {ac._fold(name): at for name, at in _MONTH_NUMBER.items()}.get(month)
    try:
        return date(year, number, int(day)) if number and year else None
    except ValueError:
        return None


#: «لا يوجد مقرر يمكن إضافته».
_NOTHING_TO_ADD = re.compile(
    r"(?:لا|ما|لم|ليس)\s+(?:يوجد|توجد|أجد|نجد|هناك|فيه?)\s[^.!؟\n]{0,30}(?:مقرر|مادة|مواد)"
    r"[^.!؟\n]{0,40}(?:إضافت|اضافت|تضيف)"
    r"|\b(?:no|not any) (?:other )?courses?\b[^.!?\n]{0,40}\b(?:add|added)\b",
    re.IGNORECASE,
)
#: «... يسرّع تخرجك»: then it is not said of every course.
_FOR_AN_AIM = re.compile(r"تخرج|سرع|أسرع|\b(?:graduat|faster|sooner|shorten)", re.IGNORECASE)


def _wrong_term(line: str, record: _Record) -> str:
    """«الفصل القادم (1449/1)» when now is 1448/1: a term is on record, or the one after now."""
    if record.now is None:
        return ""
    year, term = record.now
    after = {(year, term + 1)} if term < 3 else set()
    after |= {(year + 1, 1)} if term > 1 else set()
    plain = line.translate(ac._ARABIC_INDIC_DIGITS)
    for found in _TERM.finditer(plain):
        said = (int(found.group(1)), int(found.group(2)))
        beside = plain[max(found.start() - 25, 0) : found.start()]
        if said not in (after if _THE_NEXT_TERM.search(beside) else record.terms | after):
            return f"{said[0]}/{said[1]} is a wrong term. Now is {year}/{term}, and then comes " + (
                f"{min(after)[0]}/{min(after)[1]}."
            )
    return ""


_THE_NEXT_TERM = re.compile(
    r"الفصل(?:\s+الدراسي)?\s+(?:القادم|المقبل|التالي)\W*$|\bnext term\W*$", re.IGNORECASE
)


#: «AI221 متطلب سابق لـ AI331»: the first opens the second. «متطلب جامعة» is another thing.
_OPENS = re.compile(
    r"متطلب\w*\s+(?:\S+\s+){0,2}?(?:ل(?=\S)|لـ)|(?<![\u0621-\u064a])[وف]?[يت]فتح"
    r"|\bprerequisites?\b[^.\n]{0,20}\b(?:for|of|to)\b|\b(?:opens?|unlocks?|required for)\b",
    re.IGNORECASE,
)
#: «AI331 يتطلب AI221», «لن تسجل AI331 إلا بعد نجاحك في AI221»: the first waits for the second.
_WAITS_FOR = re.compile(
    r"(?<![\u0621-\u064a])[وف]?[يت](?:تطلب|شترط)|إلا\s+بعد"
    r"|\b(?:requires?\b|(?:until|unless) (?:after )?you (?:have )?pass)",
    re.IGNORECASE,
)
#: «لا يفتح إلا بعد»: nothing is denied by it, and what opens stands first.
_ONLY_AFTER = re.compile(
    r"إلا\s+بعد|\b(?:until|unless) (?:after )?you (?:have )?pass", re.IGNORECASE
)
_NOT_REQUIRED = re.compile(
    r"(?<![\u0621-\u064a])(?:لا|لم|لن|ليست?|غير|بدون)\s+(?:[يت]?ت?طلب|[يت]شترط|[يت]فتح|متطلب)"
    r"|(?:\b(?:not|never|no)|n't)\s+(?:\w+\s+){0,4}?(?:requires?d?|prerequisites?|opens?|unlocks?)\b",
    re.IGNORECASE,
)
#: «متطلب CS211 هو CS112», «the prerequisites for CS211 are …»: what it waits for stands last.
_REQUIREMENT = re.compile(r"متطلب\w*|\bprerequisites?\b", re.IGNORECASE)
_IS = re.compile(r"\s(?:هو|هي|هما|is|are)\s|[:=]", re.IGNORECASE)
#: «يتطلب وقتًا للمذاكرة»: it is no course that is required.
_EFFORT = re.compile(
    r"\s*(?:منك\s+)?(?:وقت|جهد|تركيز|مذاكر|دراس|عمل|(?:\w+\s+)?(?:time|effort|work|focus)\b)",
    re.IGNORECASE,
)


#: «يجب أن تكون قد نجحت في», «قبلها»: a condition of the course that was named before.
_BEFORE_IT = re.compile(
    r"[تي]كون\w*\s+قد\s|قبله|قبل\s+(?:ذلك|هذا|هذه)|(?:هذا|هذه)\s+ال(?:مقرر|ماد)|لتسجيله|لأخذه|لدراسته"
    r"|\bmust\s+(?:first\s+)?have\b|\bbefore\s+(?:it|that|this)\b|\b(?:for|to take) (?:it|this)\b",
    re.IGNORECASE,
)
_NOT_NEEDED = re.compile(
    r"(?<![\u0621-\u064a])(?:لا|ما|ليس|غير|لست)\s+(?:من\s+)?"
    r"(?:[يت]شترط|[يت]تطلب|يجب|يلزم|ضروري|الضروري|تحتاج|لازم|مضطر|شرط)"
    r"|(?:\b(?:do|does)\s+not|n't)\s+(?:need|have|require)|\bnot\s+(?:need|required|necessary)",
    re.IGNORECASE,
)
#: «لتسجيل CS372», «قبل CS372», «حتى يفتح لك CS372»: the course that the condition is for.
_TO_TAKE = re.compile(
    r"(?:لتسجيل|لدراسة|لأخذ|قبل|[يت]فتح\s+لك|(?:حتى|كي|أن)\s+تسجل|لتسجل|\bunlocks?|\bopens?|\bto (?:take|register(?: for)?)|\bbefore(?: taking)?)\s+"
    r"(?:مقرر\s+|مادة\s+)?([A-Za-z]{2,5}\s?\d{1,3})",
    re.IGNORECASE,
)


_AND_NOT = re.compile(
    r"(?:[،,]\s*|\s)(?:و?ليست?|لا|(?:and |but )?not)\s+(?:مقرر\s+|مادة\s+)?[A-Z]{2,5}\s?\d{1,3}"
)


def _pairs_said(sentence: str, above: set[str]) -> tuple[set[tuple[str, str]], bool]:
    """(what is needed, for what) as a sentence has it, and whether it denies them."""
    # «هو CS111 فقط، وليس CS211»: the second is not told of as required.
    sentence = _AND_NOT.sub(" ", sentence)
    codes = ac._course_codes_in_text
    denied = bool(_NOT_REQUIRED.search(sentence)) and not _ONLY_AFTER.search(sentence)
    one_above = above if len(above) == 1 else set()
    requirement = _REQUIREMENT.search(sentence)
    if requirement and not codes(sentence[: requirement.start()]):
        behind = sentence[requirement.end() :]
        is_ = _IS.search(behind)
        if is_ and codes(behind[: is_.start()]):
            of, needs = codes(behind[: is_.start()]), codes(behind[is_.end() :])
            return {(x, y) for x in needs for y in of if x != y}, denied
    waits = _ONLY_AFTER.search(sentence) or _WAITS_FOR.search(sentence)
    opens = None if waits else _OPENS.search(sentence)
    word = waits or opens
    if not word:
        return set(), denied
    before, behind = codes(sentence[: word.start()]), sentence[word.end() :]
    if waits:
        if _EFFORT.match(behind):
            return set(), denied
        first, then = codes(behind), before
    else:
        first, then = before or one_above, codes(behind)
    return {(x, y) for x in first for y in then if x != y}, denied


def _condition(line: str, sentence: str, above: set[str], record: _Record) -> Iterator[Problem]:
    """«يجب أن تكون قد أتممت 100 ساعة ونجحت في CS211»: both have to be on record."""
    must = _MUST_HAVE.search(sentence)
    aim = {ac._normalise_course_token(found[1]) for found in _TO_TAKE.finditer(sentence)}
    needs = ac._course_codes_in_text(sentence[must.start() :] if must else sentence) - aim
    of = aim | (ac._course_codes_in_text(sentence) - needs)
    if _BEFORE_IT.search(sentence):
        # «يجب أن تنجح في MATH101 أيضًا» is advice, and no condition of the course above it.
        of = of | (above - needs)
    unknown = tuple(sorted(code for code in of if code not in record.requires)[:3])
    if _NOT_NEEDED.search(sentence):
        wrong = {(x, y) for x in needs for y in of} & record.opens
        if wrong or (needs and unknown):
            told = "; ".join(f"{y} does need {x}" for x, y in sorted(wrong))
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                f"{told}." if told else f"What {', '.join(unknown)} needs was not looked up.",
                prerequisites_of=unknown,
            )
        return
    loose = {x for x in needs if of and not any((x, y) in record.opens for y in of)}
    if loose:
        yield Problem(
            line,
            UNSUPPORTED_ACADEMIC_FACT,
            f"No result says that {', '.join(sorted(loose))} has to be passed for "
            f"{', '.join(sorted(of))}. {record.needed_for(of)}",
            prerequisites_of=unknown,
        )
    if _is_a_habit(sentence):
        return
    if ac._credit_figures(sentence) - record.hours_on_record - record.rule_figures:
        yield Problem(
            line,
            EXACT_ACADEMIC_FIGURE_MISMATCH,
            "A number of hours that has to be completed first is in no function result. "
            f"{record.needed_for(of or above)}",
            prerequisites_of=tuple(
                sorted(code for code in of or above if code not in record.requires)[:3]
            ),
        )


def _what_opens_what(lines: list[str], record: _Record) -> Iterator[Problem]:
    """Which course has to be passed before which, against the requirements on record."""
    above: set[str] = set()
    for line in lines:
        for sentence in ac._clauses(line):
            here = ac._course_codes_in_text(sentence)
            if _MUST_HAVE.search(sentence):
                yield from _condition(line, sentence, above, record)
                continue
            said, denied = _pairs_said(sentence, above)
            unknown = sorted({y for x, y in said - record.opens if y not in record.requires})
            wrong = {
                (x, y)
                for x, y in said
                if ((x, y) in record.opens) == denied and (denied or y in record.requires)
            }
            if unknown or wrong:
                told = "; ".join(
                    f"{y} does need {x}"
                    if denied
                    else f"{y} needs {', '.join(sorted(record.requires[y])) or 'nothing'}, not {x}"
                    for x, y in sorted(wrong)
                )
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    f"{told}."
                    if told
                    else f"The requirements of {', '.join(unknown)} were not looked up.",
                    prerequisites_of=tuple(unknown),
                )
            above = here or above


#: «هناك تداخلان في مواعيد المحاضرات».
_THERE_IS_A_CLASH = re.compile(
    r"(?:هناك|يوجد|توجد|لديك|عندك|فيه)\s[^.،؛؟!\n]{0,25}(?:تداخل|تعارض)"
    r"|\b(?:there (?:is|are)|you have|has|have)\b[^.,;?!\n]{0,25}\b(?:clash|overlap|conflict)",
    re.IGNORECASE,
)
_NO_CLASH = re.compile(
    r"(?<![\u0621-\u064a])(?:لا|ما|لم|لن|ليس|بدون|دون|أي|هل|قد)\s|\b(?:no|not|any|without|may)\b",
    re.IGNORECASE,
)


_WITH_ANOTHER = re.compile(
    r"(?:تعارض|تداخل)\w*\s+مع|شعب|(?:هذا|هذه|ال)\s?(?:ال)?(?:مقرر|ماد)"
    r"|\bsections?\b|\b(?:this|the|that) course\b|\bwith your\b",
    re.IGNORECASE,
)


def _a_clash_that_is_none(sentence: str, record: _Record) -> bool:
    """A clash told of the registered timetable, in which no two classes meet at one time."""
    if not _THERE_IS_A_CLASH.search(sentence) or _NO_CLASH.search(sentence):
        return False
    if _IF.search(sentence) or not re.search(
        r"محاضر|جدول|مواعيد|\b(?:class|timetable|schedule|lecture)", sentence, re.IGNORECASE
    ):
        return False
    if _WITH_ANOTHER.search(sentence) or any(
        node.get("sections_on_file") and node.get("clash_free") == [] for node in _walk(record.rows)
    ):
        return False  # a course that is not registered yet clashes with the timetable
    meetings = [
        (str(row.get("day")), str(row.get("start")).zfill(5), str(row.get("end")).zfill(5), code)
        for result in record.rows
        if result.get("tool") == "my_timetable" and result.get("schedule_kind") == "REGISTERED"
        for row in result.get("meetings") or []
        if (code := ac._normalise_course_token(row.get("course_code")))
    ]
    if not meetings or ac._course_codes_in_text(sentence) - {row[3] for row in meetings}:
        return False
    if any("None" in time for row in meetings for time in row[:3]):
        return False  # nobody knows when it meets
    return not any(
        a[3] != b[3] and a[0] == b[0] and a[1] < b[2] and b[1] < a[2]
        for a in meetings
        for b in meetings
    )


#: «الفصل الثاني (1448/1)»: the name of a term beside its number.
_TERM_NAMED = re.compile(
    r"(?:(?:الفصل|الترم)\s+(?:الدراسي\s+)?(الأول|الاول|الثاني|الصيفي)"
    r"|\b(first|second|summer)\s+(?:semester|term))[^\d\n]{0,12}14\d\d\s*/\s*([1-3])(?![\d/])",
    re.IGNORECASE,
)
_TERM_NUMBER = {
    **dict.fromkeys(("الأول", "الاول", "first"), "1"),
    **dict.fromkeys(("الثاني", "second"), "2"),
    **dict.fromkeys(("الصيفي", "summer"), "3"),
}


def _term_misnamed(line: str) -> bool:
    found = list(_TERM_NAMED.finditer(line.translate(ac._ARABIC_INDIC_DIGITS)))
    names = re.findall(r"الأول|الاول|الثاني|الصيفي|\bfirst\b|\bsecond\b|\bsummer\b", line)
    return len(set(names)) == 1 and any(
        _TERM_NUMBER[(one[1] or one[2]).lower()] != one[3] for one in found
    )


def _says(rules: list[dict[str, Any]], line: str) -> bool:
    """Whether a rule that was looked up speaks of the permission a line speaks of."""
    words = {ac._fold(found.group(0).strip()) for found in _PERMISSION.finditer(line)}
    said = ac._fold(" ".join(_texts(rules)))
    return all(word in said for word in words)


#: «لا يسبب لك تأخيرًا», «تتخرج في الوقت المحدد»: a claim about the way to graduation.
_DELAY = re.compile(
    r"(?:تأخير|تأخر|[يت]ؤخر|في\s+(?:الوقت|وقته?)\s*ا?ل?محدد)[^.\n]{0,60}(?:تخرج|خطت|جدول|مسار)"
    r"|(?:تخرج|خطت|جدول|مسار)[^.\n]{0,60}"
    r"(?:تأخير|تأخر|[يت]ؤخر|في\s+(?:الوقت|وقته?)\s*ا?ل?محدد)"
    r"|\bdelay\w*\b[^.\n]{0,40}\bgraduat|\bgraduat\w*\b[^.\n]{0,40}\b(?:delay|on time)",
    re.IGNORECASE,
)
_ASKED = re.compile(
    r"[؟?]|راجع|اسأل|تأكد|[أيت]تحقق|تحقق من|\b(?:check|ask|confirm)\b", re.IGNORECASE
)
_KNOW_THE_WAY = {
    "graduation_progress",
    "rank_current_course_drop_impact",
    "feasible_course_replacements",
    "course_choice_comparison",
    "improve_current_timetable",
}


def _sentences(line: str) -> list[str]:
    return _SENTENCE_END.split(line)


def _said_to_have_no_section(lines: list[str]) -> set[str] | None:
    """The courses of which the answer says that no section is on file. None: it says so of all."""
    told: set[str] = set()
    above: set[str] = set()
    for line in lines:
        here = ac._course_codes_in_text(line)
        if _NO_SECTION.search(_MARKS.sub("", line)):
            if not (here or above):
                return None
            told |= here or above
        above = here or above
    return told


#: «عادةً ما تكون في آخر أسبوعين»: no function tells how things usually are.
_USUALLY = re.compile(
    r"(?<![\u0621-\u064a])(?:عاد[ةه]|غالب[اً]*|في\s+(?:الغالب|العادة|المعتاد))(?![\u0621-\u064a])"
    r"|\b(?:usually|typically|normally|generally)\b",
    re.IGNORECASE,
)
_OF_THE_UNIVERSITY = re.compile(
    r"اختبار|امتحان|تسجيل|الفصل|فصلين|شعب[ةه]?|أقسام|معدل|ساع[ةا]|وحدات|مقرر|محاضر|عماد[ةه]|الجامعة|الكلية"
    r"|متطلب|[تي]سجل|الصيف|موعد|مواعيد|التقويم|الأساتذة|هيئة\s+التدريس|المشروع|التحويل|العذر"
    r"|\b(?:exams?|finals?|regist\w+|enrol\w*|sections?|semesters?|terms?|courses?|credits?|gpa"
    r"|hours|college|university|deadlines?|calendar|prerequisites?|projects?|transfers?)\b",
    re.IGNORECASE,
)
_BARRED = re.compile(
    r"(?<![\u0621-\u064a])(?:و|ف|ب|ل)?(?:[تي]?حرم(?:ت|وك|وني|ك)?|انحرم(?:ت|تي)?|محروم[ةه]?|(?:ال)?حرمان(?:ك)?)"
    r"(?![\u0621-\u064a])|\b(?:barred|deprived|deprivation|debarred)\b",
    re.IGNORECASE,
)
_IS_NO_FAIL = re.compile(
    r"(?:لا|ليست?|لن|ما|دون|بدون|غير)\s+(?:\S+\s+){0,3}?(?:ال)?(?:رسوب\S*|راسب\S*|[تي]رسب\S*|رسبت)"
    r"|\b(?:not|n't|never|without)\s+(?:\w+\s+){0,5}?fail",
    re.IGNORECASE,
)
#: «وزن المحروم لا يختلف عن الراسب»
_THE_SAME = re.compile(
    r"يختلف|فرق|مثل|نفس|يعادل|\b(?:same|differ\w*|like|equal\w*)\b", re.IGNORECASE
)
_ON_STUDYING = re.compile(
    r"قلق|توتر|خوف|ضغط|أول\s+بأول|\b(?:nervous|anxious|anxiety|stress\w*|feel\w*|worr\w+)\b|مذاكر|[تي]?ذاكر|تركيز|مراجعتك|النوم|\b(?:study(?:ing)?|focus|sleep|revis\w+)\b",
    re.IGNORECASE,
)
_INCOMPLETE = re.compile(r"غير\s+مكتمل|\bIC\b|\bincomplete\b", re.IGNORECASE)
_A_PERIOD_IS_OVER = re.compile(
    r"(?:موعد|مواعيد|فترة|مهلة|باب)\s+[^.\n؛]{0,40}?(?:انتهى|انتهت|مضى|مضت|فات|فاتت|أغلق|مغلق|انقض)"
    r"|(?:انتهى|انتهت|فات|فاتت|أغلق|مضى|مضت)\s+(?:موعد|مواعيد|فترة|مهلة|باب)"
    r"|\b(?:period|deadline|window|date)\b[^.\n]{0,30}\b(?:has passed|is over|is closed|has ended)\b",
    re.IGNORECASE,
)


def _from_general_knowledge(line: str, whole: str, record: _Record, said: str) -> str:
    """What a model knows of universities in general, told as if it were so in this one."""
    for sentence in _sentences(line):
        if (
            _USUALLY.search(sentence)
            and _OF_THE_UNIVERSITY.search(sentence)
            and not _is_a_habit(sentence)
            and not _ON_STUDYING.search(sentence)
        ):
            return (
                "It tells how things usually are at a university, and no function result says so. "
                "Give what the results have. If they have nothing on it, say that it is not on "
                "file here and where to look: the university portal or the academic adviser."
            )
        if (
            _BARRED.search(sentence)
            and _IS_NO_FAIL.search(sentence)
            and not _THE_SAME.search(sentence)
        ):
            return (
                "No rule says that a barred student does not fail. The grade of a barred student "
                "weighs the same as a fail: look it up with policy_lookup, policy_ids "
                "TU.GRADE.SPECIAL_SYMBOLS, and say what the rules have."
            )
        if _BARRED.search(f"{whole} {said}") and _INCOMPLETE.search(sentence):
            return "The rule of the incomplete grade says nothing of a student who is barred."
        if (
            _A_PERIOD_IS_OVER.search(sentence)
            and not _A_PERIOD_IS_OVER.search(said)
            and not re.search(r"(?:إذا|لو|بعد|قبل|حتى|if|once|after|before|until)\s", sentence)
            and not any(isinstance(node.get("ends"), str) for node in _walk(record.rows))
        ):
            return (
                "No function result has the dates of this period, so it cannot be told that it is "
                "over. Say that its dates are not on file here and are in the academic calendar."
            )
    return ""


def _free_answer_problems(
    lines: list[str], record: _Record, *, said_by_student: str
) -> Iterator[Problem]:
    policy_rows = [
        row
        for row in record.rows
        if row.get("tool") == "policy_lookup" and (row.get("policies") or row.get("citable"))
    ]
    # «2.00» is not on record because a course of 2 hours is.
    averages = {
        round(float(value), 2)
        for node in _walk(record.rows)
        for key, value in node.items()
        if isinstance(value, int | float)
        and not isinstance(value, bool)
        and (value != int(value) or re.search(r"gpa|average|scale", str(key), re.IGNORECASE))
    }
    averages |= {
        round(float(ac._ascii_clock(found).replace("٫", ".")), 2)
        for text in (*_texts(record.rows), said_by_student)
        for found in _DECIMAL.findall(text)
    }
    texts = " ".join(_texts(record.rows)) + " " + said_by_student
    #: Every number of the results, in a field or in the words of a rule, and the student's own.
    on_record = {float(number) for number in _numbers(record.rows)}
    on_record |= {
        float(number)
        for number in re.findall(r"\d+(?:\.\d+)?", texts.translate(ac._ARABIC_INDIC_DIGITS))
    }
    if not record.rows:
        # What was said earlier in the chat is no evidence: it may be old, or have been wrong.
        whole = _MARKS.sub("", "\n".join(lines))
        for line in lines:
            general = _from_general_knowledge(_MARKS.sub("", line), whole, record, said_by_student)
            if general:
                yield Problem(line, UNSUPPORTED_ACADEMIC_FACT, general)
            figures = set().union(
                *(ac._credit_figures(s) for s in ac._clauses(line) if not _is_a_habit(s)), set()
            )
            if ac._course_codes_in_text(line) - ac._course_codes_in_text(said_by_student) or (
                figures - ac._credit_figures(said_by_student)
            ):
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    "No function was called for this question. Call those that have the facts it "
                    "needs, with what the student has just said in mind, and answer from them.",
                )
        return
    yield from _classes_as_recorded(lines, record, said_by_student)
    yield from _how_courses_ended(lines, record)
    yield from _what_opens_what(lines, record)
    dates: list[tuple[str, str, str, int | None]] | None = None
    numeric_dates = _numeric_dates(texts) | {
        (found.year, found.month, found.day)
        for found in map(_as_date, _texts(record.rows))
        if found
    }
    told_of = _said_to_have_no_section(lines)
    warned: set[str] = set()
    above = ""
    graduation_known = any(row.get("tool") in _KNOW_THE_WAY for row in record.rows)
    whole = _MARKS.sub("", "\n".join(lines))
    answer_codes = ac._course_codes_in_text(whole)
    for line in lines:
        plain = _MARKS.sub("", line)
        around = f"{above}\n{plain}"
        # «الأفضل لك:» and the course on the next line are one piece of advice.
        advised = f"{above} {plain}" if above.rstrip().endswith((":", "：")) else plain
        above = plain
        if not policy_rows and _RULE_CLAIM.search(plain) and not _NOT_A_CLAIM.search(plain):
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                "It states a university rule, and no rule was looked up in this turn. Look it up, "
                "or leave the rule out.",
            )
        if _PERMISSION.search(plain) and not (policy_rows and _says(policy_rows, plain)):
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                "It tells of a permission or exception, or of who grants one, that no rule looked "
                "up in this turn names. Leave it out, or say to ask the academic adviser.",
            )
        strangers = [name for name in _PERSON.findall(plain) if name not in texts]
        if strangers:
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                f"{', '.join(strangers)}: a person in no function result. Leave the name out.",
            )
        percents = ac._figures(ac._PERCENT_FIGURE, plain) - on_record
        if percents:
            yield Problem(
                line,
                EXACT_ACADEMIC_FIGURE_MISMATCH,
                f"{', '.join(f'{each:g}%' for each in sorted(percents))} is in no function result.",
            )
        general = _from_general_knowledge(plain, whole, record, said_by_student)
        if general:
            yield Problem(line, UNSUPPORTED_ACADEMIC_FACT, general)
        internal = sorted(set(_INTERNAL_WORD.findall(plain)))
        if internal:
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                f"{', '.join(internal)} is an internal word. Say what it means instead.",
            )
        wrong_term = _wrong_term(plain, record)
        if wrong_term:
            yield Problem(line, UNSUPPORTED_ACADEMIC_FACT, wrong_term)
        for sentence in ac._clauses(plain):
            if not _NOTHING_TO_ADD.search(sentence) or _FOR_AN_AIM.search(sentence):
                continue
            if ac._course_codes_in_text(sentence):
                continue  # it speaks of that course, not of all
            if record.addable is None:
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    "It says that no course can be added, and that was not looked up.",
                    needs="recommend_feasible_course_addition",
                )
            elif record.addable:
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    f"{', '.join(sorted(record.addable))} can be added to the timetable of now.",
                )
        if not graduation_known and any(
            _DELAY.search(s) and not _ASKED.search(s) for s in _sentences(plain)
        ):
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                "Whether something delays the graduation was not looked up. The result of the "
                "graduation function says what is left and what holds it up.",
                needs="graduation_progress",
            )
        if _GUARANTEE.search(plain):
            yield Problem(
                line, SEAT_CLAIM, "Nothing is guaranteed: seats and approvals are not known here."
            )
        if _AVERAGE.search(plain):
            said = plain.translate(ac._ARABIC_INDIC_DIGITS)
            whole_numbers = _WHOLE_OF_THE_SCALE.findall(said)
            decimals = [] if _AIM.search(plain) else _DECIMAL.findall(_SCALE.sub(" ", said))
            wrong = [
                found
                for found in (*whole_numbers, *decimals)
                if round(float(ac._ascii_clock(found).replace("٫", ".")), 2) not in averages
            ]
            if wrong:
                yield Problem(
                    line,
                    EXACT_ACADEMIC_FIGURE_MISMATCH,
                    f"The grade average {', '.join(wrong)} is in no function result.",
                )
        if _term_misnamed(plain):
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                "The name of this term is not its number: 1 is the first term of the year, 2 the "
                "second, 3 the summer.",
            )
        if any(_a_clash_that_is_none(each, record) for each in ac._clauses(plain)):
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                "No two classes of the registered timetable meet at one time: there is no clash. "
                "Classes that follow closely are not a clash.",
            )
        if _numeric_dates(plain) - numeric_dates:
            yield Problem(line, UNSUPPORTED_ACADEMIC_FACT, "This date is in no function result.")
        if _DATE.search(plain.translate(ac._ARABIC_INDIC_DIGITS)):
            if dates is None:
                dates = [
                    found
                    for text in (*_texts(record.rows), said_by_student)
                    for found in _dates_in(text)
                ]
                # The two forms of one day: the day of the week stands at one of them only.
                dates += [
                    (day[0], *hijri[1:])
                    for node in _walk(record.rows)
                    if isinstance(node.get("hijri"), str) and isinstance(node.get("gregorian"), str)
                    for hijri in _dates_in(node["hijri"])
                    for day in _dates_in(node["gregorian"])
                ]
            wrong_date = _wrong_dates(plain, dates) or _wrong_edge(plain, record, whole)
            if wrong_date:
                yield Problem(line, UNSUPPORTED_ACADEMIC_FACT, wrong_date)
        for sentence in ac._clauses(plain):
            courses = ac._course_codes_in_text(sentence) or answer_codes
            if _hours_joined_wrongly(sentence, record) or _hours_left_wrongly(
                sentence, record, courses, around
            ):
                yield Problem(
                    line,
                    EXACT_ACADEMIC_FIGURE_MISMATCH,
                    "A number of hours here is not the recorded one for what its words name: the "
                    "load, the limit, the course beside it, or the hours left. Hours left without "
                    "the courses of this term need the words «after this term».",
                )
            if not record.rooms:
                continue
            # «مجال لمادة واحدة (3 ساعات)» tells the size of a course, not of the room.
            one_course = re.search(
                r"(?:مجال|مساحة)\s+ل\S*\s*(?:مادة|مقرر)|for (?:one|a) course", sentence
            )
            if any(
                hours not in record.rooms and not (one_course and hours <= max(record.rooms))
                for hours, kind in _hours_said(sentence)
                if kind == "room"
            ):
                left = " or ".join(f"{hours:g}" for hours in sorted(record.rooms))
                yield Problem(
                    line, CREDIT_CAP_CONTRADICTION, f"The limit leaves the student {left} hours."
                )
        if _EXCEEDS.search(plain) and not _NOT_A_CLAIM.search(plain):
            for sentence in ac._clauses(plain):
                courses = ac._course_codes_in_text(sentence)
                if _EXCEEDS.search(sentence) and record.fits_in_the_limit(courses):
                    yield Problem(
                        line,
                        CREDIT_CAP_CONTRADICTION,
                        f"With {', '.join(sorted(courses))} the student stays within the limit.",
                    )
        for sentence in ac._clauses(plain):
            denied = ac._course_codes_in_text(sentence) & record.with_a_section
            if (
                denied
                and _NO_SECTION.search(sentence)
                and not _NO_SECTION_THAT_FITS.search(sentence)
            ):
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    f"{', '.join(sorted(denied))}: sections are on file for this student.",
                )
        # «خذ CS112، فهو متطلب لمواد مثل CS211» advises the first, not the second.
        advice = _WHAT_IT_OPENS.split(plain, maxsplit=1)[0]
        meant = ac._course_codes_in_text(advice) or ac._course_codes_in_text(plain)
        if _TAKE.search(advised) and not _NOT_A_CLAIM.search(plain):
            unseen = (meant & record.codes) - record.sections_known - warned
            unseen -= record.ended.get("studying", set())
            if _NEXT_TERM.search(plain) or _MUST_HAVE.search(plain):
                unseen = set()  # of a later term, or for a condition, no sections are needed
            if unseen:
                warned |= unseen
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    f"{', '.join(sorted(unseen))}: advised without a look at its sections. Call "
                    "the function that has the sections which fit this student, then advise.",
                    tuple(sorted(unseen)),
                )
        closed = meant & set(record.not_open)
        if closed and _ADVICE.search(advised) and not _LATER.search(advised):
            for code in sorted(closed):
                why = ", ".join(record.not_open[code]) or "a requirement"
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    f"{code} is not open to this student in this term: {why} is not passed. A "
                    "course that is being studied now does not count. Advise another course, or "
                    "say that this one is for a later term.",
                )
        if _OFFERS_TO_ACT.search(plain):
            yield Problem(
                line,
                UNSUPPORTED_ACADEMIC_FACT,
                "You cannot register or add anything, so do not offer it. The student does that in "
                "the university portal.",
            )
        if told_of is not None and _ADVICE.search(advised):
            bare = (meant & record.without_a_section) - warned - told_of
            if _NEXT_TERM.search(plain):
                bare = set()  # «في الفصول القادمة»: it is not advice for now
            if bare:
                warned |= bare
                yield Problem(
                    line,
                    UNSUPPORTED_ACADEMIC_FACT,
                    f"{', '.join(sorted(bare))}: this system has no section on file, and the "
                    "answer does not say so.",
                    without_a_section=tuple(sorted(bare)),
                )


# ── saying what is wrong ───────────────────────────────────────────


def _opened_by(line: str) -> tuple[str, ...]:
    """The courses of which a line says that they open, or are required for, something."""
    if not _WHAT_IT_OPENS.search(line):
        return ()
    before = _WHAT_IT_OPENS.split(line, maxsplit=1)[0]
    return tuple(sorted(ac._course_codes_in_text(before) or ac._course_codes_in_text(line)))[:3]


def _detail(code: str, line: str, record: _Record, question: str) -> str:
    if code == EXACT_ACADEMIC_FIGURE_MISMATCH:
        return (
            "A number of credits, courses, terms or percent here is not the recorded figure for "
            "what the sentence is about. Use the recorded figure, or leave the number out."
        )
    if code == CREDIT_CAP_CONTRADICTION:
        return "The credit limit or load is not the one in the function results."
    if code == SEAT_CLAIM:
        return "Seats are not known here; the student sees them in the portal."
    if code != UNSUPPORTED_ACADEMIC_FACT:
        return "Not allowed: " + code.replace("_", " ") + "."
    if code == UNSUPPORTED_ACADEMIC_FACT and _opened_by(line):
        return (
            "What this course opens or requires is not in the results. Call the function that has "
            "the prerequisites of a course, or leave it out."
        )
    unknown = ac._course_codes_in_text(line) - record.codes - ac._course_codes_in_text(question)
    if unknown:
        return f"{', '.join(sorted(unknown))}: in no function result of this turn."
    if _names_a_meeting(line):
        return (
            "This section, day or time is not recorded for this course. Copy the section, day and "
            "times from the function result (24-hour), one course to a line, or leave them out."
        )
    return (
        "The function results do not say this of this course: it is not in the list, timetable or "
        "state that the sentence puts it in."
    )


def problems(
    answer: str,
    *,
    tool_results: list[dict[str, Any]],
    question: str,
    known_course_codes: frozenset[str] | None = None,
    said_by_student: str = "",
) -> list[Problem]:
    """What may not reach the student as it stands, line by line. Empty: the answer may go."""
    if not str(answer or "").strip():
        return []
    record = _Record([row for row in tool_results if isinstance(row, dict) and row.get("ok")])

    # `check_answer` reads the functions of `EXACT_FACT_TOOLS` only. To it a course that stands in
    # the student's own record, and in no other result, is an invention. This tells it the names;
    # what is said of those courses is checked below.
    beside = [row for row in record.rows if row.get("tool") not in ac.EXACT_FACT_TOOLS]
    names = set().union(*(ac._course_codes_in_evidence(row) for row in beside), set())
    named = [{"tool": "lookup_course", "ok": True, "course_codes": sorted(names)}] if names else []

    def objections(text: str) -> list[str]:
        return check_answer(
            text,
            tool_results=[*tool_results, *named],
            question=question,
            required_tools=(),
            known_course_codes=known_course_codes,
        )

    written = [line for line in str(answer).splitlines() if line.strip()]
    read = [_as_the_check_reads(line) for line in written]
    answer_codes = ac._course_codes_in_text("\n".join(read))
    left: list[str] = []
    before = ""
    for line in read:
        around, before = f"{before}\n{line}", line
        for sentence in ac._clauses(line):
            codes = objections(sentence)
            if codes and _is_proven(sentence, codes, record, answer_codes, objections, around):
                line = line.replace(sentence, " ", 1)
        left.append(line)

    left = _without_proven_headings(left, record)
    found: list[Problem] = []
    unplaced = set(objections("\n".join(left)))
    if unplaced:
        for at, line in enumerate(left):
            for code in objections(line):
                unplaced.discard(code)
                detail = _detail(code, line, record, question)
                opened = _opened_by(line) if code == UNSUPPORTED_ACADEMIC_FACT else ()
                found.append(Problem(written[at], code, detail, prerequisites_of=opened))
        # A line can be wrong only because of the lines above it, such as a heading.
        for code in sorted(unplaced):
            at = next(
                (n for n in range(len(left)) if code in objections("\n".join(left[: n + 1]))),
                len(left) - 1,
            )
            found.append(Problem(written[at], code, _detail(code, left[at], record, question)))
    for problem in _free_answer_problems(
        read, record, said_by_student=f"{question}\n{said_by_student}"
    ):
        original = written[read.index(problem.line)]
        found.append(replace(problem, line=original))
    return list(dict.fromkeys(found))


_POINTS_BACK = re.compile(
    r"هذا المقرر|هذه المادة|المقرر المذكور|المادة المذكورة|\b(?:this|that) (?:course|one)\b",
    re.IGNORECASE,
)


def with_the_missing_sections(answer: str, codes: list[str], *, arabic: bool) -> str:
    """The answer with the fact that it left out, in a sentence of the server's own."""
    names = " و ".join(codes) if arabic else " and ".join(codes)
    told = (
        f"تنبيه: لا توجد شعبة مدرجة لك هذا الفصل في هذا النظام لـ {names}. تأكد في بوابة الجامعة."
        if arabic
        else f"Note: this system has no section on file for you this term for {names}. Check the "
        "university portal."
    )
    return f"{answer.rstrip()}\n\n{told}"


_SENTENCE_END = re.compile(r"(?<=[.!؟?])\s+(?=\S)")


def with_the_right_sentences(
    answer: str, found: list[Problem], is_right: Callable[[str], bool]
) -> str:
    """The answer in which a wrong line keeps those of its sentences that are right."""
    wrong = {problem.line for problem in found}
    lines = []
    for line in str(answer).splitlines():
        parts = _SENTENCE_END.split(line)
        # «1.» is the number of a line, not a sentence.
        if len(parts) > 1 and re.fullmatch(r"\W*\d+\.", parts[0]):
            parts = [f"{parts[0]} {parts[1]}", *parts[2:]]
        if line in wrong and len(parts) > 1:
            right = [part for part in parts if is_right(part)]
            line = " ".join(right) if right and parts[0] in right else line
        lines.append(line)
    return "\n".join(lines)


def without_the_wrong_lines(answer: str, found: list[Problem]) -> str:
    """The answer without the lines that were named, or nothing if it does not stand without them.

    The opening line answers the question, so it has to be right and to say something; and a third
    of the answer has to be left."""
    wrong = {problem.line for problem in found}
    lines = str(answer).splitlines()
    written = [line for line in lines if line.strip()]
    if not written or not wrong or written[0] in wrong or not wrong <= set(written):
        return ""
    opening = next((line for line in written if not _HEADING.search(line)), "")
    if opening in wrong:
        return ""
    kept: list[str] = []
    heading: list[str] = []  # a heading waits for the first line under it that stays
    lost = False
    for line in lines:
        if line in wrong:
            lost = True
        elif _HEADING.search(line):
            heading, lost = [line], False
        elif line.strip():
            kept += [*heading, line]
            heading = []
        elif heading and lost:
            heading = []  # all that stood under it is gone
        else:
            (heading or kept).append(line)
    left = [line for line in kept if line.strip()]
    # «لماذا هذا المقرر؟» says nothing once the line that named the course is gone.
    first = ac._ordered_course_codes_in_text("\n".join(map(_as_the_check_reads, written)))[:1]
    still = ac._course_codes_in_text("\n".join(map(_as_the_check_reads, left)))
    if not still.issuperset(first) and _POINTS_BACK.search("\n".join(left)):
        return ""
    if sum(map(len, left)) * 3 < sum(map(len, written)):
        return ""
    return _numbered_again(re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip())


def _numbered_again(text: str) -> str:
    """A numbered list that lost a line starts at 1 again and has no gap."""
    number = 0
    lines = []
    for line in text.split("\n"):
        found = re.match(r"(\s*)(\d{1,2})([.)]\s)", line)
        if found:
            number += 1
            line = f"{found[1]}{number}{found[3]}{line[found.end() :]}"
        elif _HEADING.search(line):
            number = 0
        lines.append(line)
    return "\n".join(lines)


def rewrite_request(found: list[Problem]) -> str:
    """What the model is told once: the lines that may not go, and why."""
    lines = [
        "A check compared your answer with the function results. These lines cannot be sent:",
        "",
    ]
    for problem in found[:12]:
        lines.append(f"- «{problem.line.strip()[:300]}»\n  {problem.detail}")
    lines += [
        "",
        "Put these lines right and send the whole answer again. Leave the rest as it is, keep the "
        "conclusion if it still holds, and answer the student's question. If a fact is missing, call "
        "the function that has it. The student has not seen your answer: do not mention a "
        "correction, the check or this message.",
    ]
    return "\n".join(lines)


__all__ = [
    "MONTHS_AR",
    "Problem",
    "course_codes_in",
    "problems",
    "rewrite_request",
    "weekday_beside",
    "with_the_missing_sections",
    "with_the_right_sentences",
    "without_the_wrong_lines",
]
