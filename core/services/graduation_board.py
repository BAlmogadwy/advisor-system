"""What the staff's graduation page shows of a forecast (advisor_student_graduation.html).

The forecast is made by student_graduation.py, and is only read here: its figures, its terms as
columns, the line of courses that decides the date, two forecasts beside each other, and the map.
Nothing in it is changed: a course that is shown with something more is a copy.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from core.services.student_sections import prefer_english_timetable_course_names

_ARABIC = re.compile(r"[\u0600-\u06ff]")
#: The term at the end of a band of the map: "Projected 1448/2".
_TERM = re.compile(r"(\d{4})/(\d)$")

#: Why a source gives no forecast, by the code of its error.
_PROBLEMS = {
    "INVALID_GRADUATION_BASELINE": (
        "This source is not known. Choose one of the three above.",
        "هذا المصدر غير معروف. اختر أحد المصادر الثلاثة أعلاه.",
    ),
    "UNSUPPORTED_GRADUATION_TERM": (
        "A forecast can start in term 1 or 2, not in the summer term.",
        "يبدأ التقدير من الفصل الأول أو الثاني فقط، لا من الفصل الصيفي.",
    ),
    "GRADUATION_REPORT_UNAVAILABLE": (
        "There is no study plan on file for this student.",
        "لا توجد خطة دراسية محفوظة لهذا الطالب.",
    ),
    "PROGRAMME_PLAN_UNAVAILABLE": (
        "There is no study plan on file for this student.",
        "لا توجد خطة دراسية محفوظة لهذا الطالب.",
    ),
    "PROGRAMME_UNRESOLVED": (
        "The program of this student is not on file.",
        "برنامج هذا الطالب غير مسجّل.",
    ),
    "SECTION_SNAPSHOT_TERM_MISMATCH": (
        "The sections of this term have not been imported yet.",
        "لم تُستورد شعب هذا الفصل بعد.",
    ),
    "SECTION_SNAPSHOT_BUSY": (
        "The sections are being updated. Try again in a moment.",
        "يجري تحديث الشعب الآن. أعد المحاولة بعد قليل.",
    ),
    "GRADUATION_REPORT_FAILED": (
        "The forecast could not be worked out.",
        "تعذّر حساب التقدير.",
    ),
}


def problem(error: Mapping[str, Any] | None, *, arabic: bool) -> str:
    """Why there is no forecast, in the language of the page."""
    if not error:
        return ""
    words = _PROBLEMS.get(str(error.get("code") or ""))
    return words[arabic] if words else str(error.get("error") or "")


def board(
    report: Mapping[str, Any],
    presentation: Mapping[str, Any] | None,
    *,
    now: tuple[int, int],
    arabic: bool,
) -> dict[str, Any]:
    """Everything the page shows of one forecast; ``now`` is the running term."""
    terms = _terms(report, now, arabic)
    gates = {
        str(row["code"]): int(row["required"])
        for row in report.get("hour_gates") or []
        if row.get("code") and row.get("required")
    }
    # Where a course found no term there is no date, and nothing that decides it.
    complete = bool(report.get("simulation_completed"))
    line = _deciding(terms, _edges(report.get("scenario_graph")), gates) if complete else ()
    for one in terms:
        for course in one["courses"]:
            course["decides"] = course["code"] in line
    return {
        "sums": sums(report),
        "finished": report.get("remaining_courses") == 0,
        "hours": _hours_of_the_plan(report),
        "terms": terms,
        "columns": len(terms),
        "line": [
            {**course, "when": one, "gate": gates.get(course["code"])}
            for one in terms
            for course in one["courses"]
            if course["decides"]
        ],
        "map": _map(presentation or {}, gates, arabic),
    }


def sums(report: Mapping[str, Any]) -> dict[str, Any]:
    """The few numbers by which one forecast is compared with another."""
    complete = bool(report.get("simulation_completed"))
    start = _start(report)
    later = list(report.get("term_plan") or [])
    last = later[-1] if later else start
    return {
        "complete": complete,
        "last": last if complete and (later or start["courses"]) else None,
        "terms": report.get(
            "estimated_terms_including_planning_baseline"
            if complete
            else "lower_bound_terms_including_planning_baseline"
        ),
        "start": start,
        "most": max(int(one.get("credits") or 0) for one in [start, *later]),
    }


def _start(report: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "academic_year": report.get("planning_baseline_academic_year"),
        "term": report.get("planning_baseline_term"),
        "courses": report.get("planning_baseline_courses_assumed_passed") or [],
        "credits": int(report.get("planning_baseline_credits") or 0),
    }


def _hours_of_the_plan(report: Mapping[str, Any]) -> dict[str, int] | None:
    left = report.get("remaining_credits")
    if left is None:
        return None
    passed = report.get("passed_credits_in_plan")
    return {"left": int(left), **({} if passed is None else {"all": int(passed) + int(left)})}


def _terms(report: Mapping[str, Any], now: tuple[int, int], arabic: bool) -> list[dict[str, Any]]:
    """The terms up to the last one, and how much of the plan is done after each."""
    studied = report.get("studied_before_planning_baseline") or {}
    start, later = _start(report), list(report.get("term_plan") or [])
    terms: list[dict[str, Any]] = []
    if studied.get("courses"):
        terms.append({**studied, "assumed": True})
    # Without courses it is one of the terms that are left, unless the plan ended before it.
    if start["courses"] or later:
        terms.append({**start, "assumed": True, "start": True})
    # Where courses found no term, the forecast ends in two without any: nothing opens in them.
    while later and later[-1].get("waiting_term"):
        later.pop()
    terms += [{**one} for one in later]

    hours = [
        int(one["credits"])
        if one.get("credits") is not None
        else sum(int(course.get("credits") or 0) for course in one["courses"])
        for one in terms
    ]
    plan = _hours_of_the_plan(report) or {}
    whole = plan.get("all")
    unplaced = sum(
        int(row.get("credits") or 0) for row in report.get("unresolved_requirements") or []
    )
    shown = []
    for place, one in enumerate(terms):
        courses = [{**course} for course in one.get("courses") or []]
        if one.get("assumed") and not arabic:
            courses = _in_english(courses, report.get("program"))
        row = {
            **one,
            # What is studied now is given with its year and term as words.
            "now": f"{one.get('academic_year')}/{one.get('term')}" == f"{now[0]}/{now[1]}",
            "hours": hours[place],
            "waiting": bool(one.get("waiting_term")),
            "courses": courses,
        }
        if whole is not None:
            # Counted from the end, where all of it is done but what found no term: a course that
            # is registered may have other hours than its row of the plan, and one that is not of
            # the plan counts for none.
            done = whole - unplaced - sum(hours[place + 1 :])
            row["done"] = max(whole - plan["left"], done)
        shown.append(row)
    return shown


def _in_english(courses: list[dict[str, Any]], program: object) -> list[dict[str, Any]]:
    """The registrar names a section in Arabic. In English a course has the name of the plan."""
    rows = [
        {"course_code": course["code"], "course_name": course.get("name")}
        for course in courses
        if _ARABIC.search(str(course.get("name") or ""))
    ]
    if not rows:
        return courses
    names = {
        row["course_code"]: row["course_name"]
        for row in prefer_english_timetable_course_names(rows, program)
    }
    return [{**course, "name": names.get(course["code"], course.get("name"))} for course in courses]


def _edges(graph: object) -> list[tuple[str, str]]:
    """What each course needs: (the course, what it needs)."""
    items = graph.get("items") if isinstance(graph, Mapping) else None
    return [
        (str(edge.get("course_code") or ""), str(edge.get("prerequisite_course_code") or ""))
        for edge in items or []
    ]


def _deciding(
    terms: list[dict[str, Any]], edges: Iterable[tuple[str, str]], gates: Mapping[str, int]
) -> tuple[str, ...]:
    """The longest line of courses, each after one that it needs, that ends in the last term; of
    several the one with the least waiting. None where nothing leads to the last term."""
    place = {course["code"]: at for at, one in enumerate(terms) for course in one["courses"]}
    if not place:
        return ()
    needs = defaultdict(set)
    for course, need in edges:
        if course in place and need in place and place[need] < place[course]:
            needs[course].add(need)

    def rank(line: tuple[str, ...]) -> tuple[int, int]:
        return len(line), place[line[0]]

    lines: dict[str, tuple[str, ...]] = {}
    for code in sorted(place, key=lambda one: (place[one], one)):
        before = [lines[need] for need in sorted(needs[code])]
        lines[code] = (*max(before, key=rank, default=()), code)
    last = max(place.values())
    ends = [lines[code] for code in sorted(place) if place[code] == last]
    longest = max(ends, key=rank)
    if len(longest) > 1:
        return longest
    return next((line for line in ends if line[0] in gates), ())


def _map(presentation: Mapping[str, Any], gates: Mapping[str, int], arabic: bool) -> dict[str, Any]:
    """What PrereqGraph draws: the courses that are left, and of those passed only the ones that a
    course which is left asks for. Forty courses passed long ago stand in the way of nothing."""
    graph = presentation.get("graph") or {}
    state = graph.get("statusOf") or {}
    left = {code for code in graph.get("extraNodes") or [] if state.get(code) != "passed"}
    edges = _edges(graph)
    shown = left | {need for code, need in edges if code in left and state.get(need) == "passed"}
    bands = {str(band) for code, band in (graph.get("termOf") or {}).items() if code in shown}
    return {
        "items": [
            {"course_code": code, "prerequisite_course_code": need}
            for code, need in edges
            if code in shown and need in shown
        ],
        "extraNodes": sorted(shown),
        "gateOf": {code: hours for code, hours in gates.items() if code in left},
        **{
            key: {code: said for code, said in (graph.get(key) or {}).items() if code in shown}
            for key in ("termOf", "nameOf", "labelOf", "statusOf")
        },
        "bands": {
            band: _band(str(label), arabic)
            for band, label in (presentation.get("band_labels") or {}).items()
            if str(band) in bands
        },
    }


def _band(label: str, arabic: bool) -> str:
    """The name of a column of the map: its term, or that it was passed before the first one."""
    found = _TERM.search(label)
    if not found:
        return "مجتازة من قبل" if arabic else "Passed before"
    year, term = found.groups()
    return f"الفصل {term}، {year}" if arabic else f"Term {term}, {year}"
