"""The student's page "When do I graduate?": what it shows, and its words in both languages.

ONE QUESTION, ONE ANSWER: the term in which the student graduates with the courses they are
registered in, and the courses of every term until then, each term with its hours and with how much
of the plan is done after it. The plan with the recommended courses stands beside it only where it
ends SOONER: one that ends in the same term, or later, gives the student nothing to do (the owner,
2026-12-31: clear at one glance, no text without a use). Where the registered courses lead to no end
at all, it stands alone.

WHERE IT STARTS. In the planned term, once the student is registered in it. Before that, in the
running one: a planned term nobody has registered in yet would count as an empty term, and the
answer would be a term or two too late. A student registered in nothing sees the plan with the
recommended courses alone.

WHAT IS RECOMMENDED HERE. The courses of the home page, as something the student can do now. What
they are registered in stays, and is left out only where the hours of the term run out. A course
is added only if a section of it is open to them, as it is for "Missing High Priority".

Every date is an estimate of `student_graduation`. Nothing is written.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from django.utils.safestring import SafeString

from core.services import real_sections
from core.services import timetable_request_copy as copy
from core.services.credit_policy import (
    MAIN_TERMS,
    RECOMMENDED_MAX_CREDITS,
    REGULATORY_MAX_CREDITS,
)
from core.services.elective_row_filling import (
    is_choice_row,
    is_free_elective_row,
    is_university_elective_row,
)
from core.services.mapped_electives import electives_of_plan, name_electives
from core.services.open_sections import OpenSections
from core.services.real_sections import Term
from core.services.student_graduation import (
    RECOMMENDED_CURRENT_TERM,
    REGISTERED_TIMETABLE,
    _passed_and_studying,
    _programme_plan_rows,
    _start_of_a_scenario,
    build_graduation_report,
    forecast_term,
    registered_elective_rows_filled,
    side_of,
    taken_now,
)
from core.services.student_helpers import is_elective_slot, normalize_code
from core.services.student_home_cards import arabic_count
from core.services.student_sections import (
    prefer_arabic_course_names_in_payload,
    prefer_english_timetable_course_names,
)

REGISTERED, RECOMMENDED = "registered", "recommended"
#: What the page says: when; that the plan is done; that some courses found no place in it; or
#: that nothing can be said now.
PLANS, COMPLETE, NO_DATE, FAILED = "PLANS", "COMPLETE", "NO_DATE", "FAILED"
#: What a course of the first term is in the plan with the recommended courses.
NEW, LEFT_OUT = "new", "out"

WORDS: Mapping[str, tuple[str, str]] = {
    REGISTERED: ("With your registered courses", "حسب مقرراتك المسجّلة"),
    RECOMMENDED: ("With the recommended courses", "حسب المقررات المقترحة"),
    "not_registered": (
        "You are not registered in any course of {term}.",
        "لا توجد مقررات مسجّلة لك في {term}.",
    ),
    "now": ("Now", "الآن"),
    "this_term": ("At the end of this term", "بنهاية هذا الفصل"),
    "end": ("Graduation", "التخرّج"),
    "no_courses": ("No courses", "لا توجد مقررات"),
    "courses_of": ("Courses of {term}", "مقررات {term}"),
    "done": ("{done} of {total}", "{done} من {total}"),
    "hours_of_the_plan": ("hours of the plan", "ساعة من ساعات الخطة"),
    "which_plan": ("The plan shown below", "الخطة المعروضة أدناه"),
    "until_then": ("The terms until graduation", "الفصول حتى التخرّج"),
    NEW: ("Add", "إضافة"),
    LEFT_OUT: ("Leave out", "حذف"),
    "programme_elective": ("Programme elective", "مقرر اختياري في البرنامج"),
    "university_elective": ("University elective", "متطلب جامعة اختياري"),
    "free_elective": ("Free elective", "مقرر اختياري حر"),
    "estimated": ("An estimate", "تقديري"),
    # The sentence of the planner, which gives the same estimate.
    "estimate": (
        "An estimate: it assumes you pass every course and take up to {hours} hours in each later"
        " term.",
        "تقدير يفترض اجتياز كل المقررات وتسجيل حتى {hours} ساعة في كل فصل لاحق.",
    ),
    "complete": (
        "You have completed every course of your plan.",
        "اكتملت جميع مقررات خطتك.",
    ),
    "complete_note": (
        "The Deanship of Admission and Registration confirms the graduation.",
        "ويُعتمد التخرّج من عمادة القبول والتسجيل.",
    ),
    "no_date": (
        "Your graduation term cannot be worked out yet.",
        "لا يمكن تقدير فصل تخرّجك حتى الآن.",
    ),
    "no_date_note": (
        "No term could be found for the following. Your academic advisor can help.",
        "تعذّر إدراج ما يأتي من خطتك في أي فصل، ويمكن الرجوع إلى مرشدك الأكاديمي.",
    ),
    "no_date_alone": (
        "Your graduation term cannot be worked out with your registered courses alone.",
        "لا يمكن تقدير فصل تخرّجك حسب مقرراتك المسجّلة وحدها.",
    ),
    "failed": (
        "Your graduation term cannot be worked out right now.",
        "تعذّر تقدير فصل تخرّجك الآن.",
    ),
    "failed_note": (
        "Please try again later, or ask your academic advisor.",
        "يُرجى المحاولة لاحقًا أو الرجوع إلى مرشدك الأكاديمي.",
    ),
}
_TERMS_LEFT = {
    "zero": "فصول",
    "one": "فصل واحد",
    "two": "فصلان",
    "few": "فصول",
    "many": "فصلًا",
    "other": "فصل",
}


def text(key: str, language: str, **params: object) -> SafeString:
    return copy.render_pair(WORDS[key], language, **params)


# ── which plans ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Path:
    """One way to the end of the plan."""

    kind: str
    report: dict[str, Any]
    #: The rows of the plan that the recommended courses add to the first term, each with the
    #: courses the student can register in for it.
    added: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: The registered courses they take the place of.
    left_out: tuple[dict[str, Any], ...] = ()

    @property
    def terms_left(self) -> int | None:
        """Main terms after the first one; None where some courses found no place."""
        left: int | None = self.report["estimated_additional_terms"]
        return left


class _Forecast:
    """The forecasts of one student for one page, which share what they read."""

    def __init__(self, student_id: int) -> None:
        self.student_id = student_id
        self.cache: dict[object, object] = {}

    def __call__(
        self, when: Term, kind: str, courses: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        return build_graduation_report(
            self.student_id,
            int(when.year),
            int(when.term),
            planning_baseline_kind=kind,
            _current_courses_override=courses,
            _query_cache=self.cache,
        )

    def plan(self, program: str) -> dict[str, dict[str, Any]]:
        return _programme_plan_rows(program, self.cache)


def paths(forecast: _Forecast) -> list[Path]:
    """The plans of the page, the student's own first. None without a study plan on file."""
    start, now = forecast_term(), real_sections.running()
    registered = forecast(start, REGISTERED_TIMETABLE)
    if not registered:
        return []
    if _first_courses(registered):
        own = Path(REGISTERED, registered)
        sooner = _with_the_recommended(forecast, start, own)
        return [own, sooner] if sooner else [own]
    if start != now and int(now.term) in MAIN_TERMS:
        program = registered["program"]
        taken = taken_now(
            forecast.student_id,
            program=program,
            plan_rows=forecast.plan(program),
            passed=_passed_and_studying(forecast.student_id, forecast.cache)[0],
            query_cache=forecast.cache,
        ).courses
        if taken:
            # The terms after it are planned with the recommended courses already.
            return [Path(REGISTERED, forecast(now, REGISTERED_TIMETABLE, taken))]
    recommended = forecast(start, RECOMMENDED_CURRENT_TERM)
    # Where nothing is left to plan, the courses of a summer term are the last ones.
    done = not _first_courses(recommended) and not recommended["term_plan"]
    return [Path(REGISTERED if done else RECOMMENDED, recommended)]


def _first_courses(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    courses: list[dict[str, Any]] = report["planning_baseline_courses_assumed_passed"]
    return courses


def _hours(courses: Iterable[Mapping[str, Any]]) -> int:
    return sum(int(course.get("credits") or 0) for course in courses)


def _that_fit(courses: list[dict[str, Any]], more: Iterable[dict[str, Any]]) -> list[dict]:
    """Those of ``more`` that still fit beside ``courses`` in the hours of one term, in order."""
    fitting: list[dict[str, Any]] = []
    for course in more:
        if _hours([*courses, *fitting, course]) <= REGULATORY_MAX_CREDITS:
            fitting.append(course)
    return fitting


def _with_the_recommended(forecast: _Forecast, start: Term, own: Path) -> Path | None:
    """The plan that starts with the recommended courses too, if it ends sooner than ``own``, or
    ends at all where that one does not."""
    if own.terms_left == 0:
        return None
    program = own.report["program"]
    plan = forecast.plan(program)
    # An elective row stands in the list beside the course that carries it, with no hours.
    beside = [one for one in _first_courses(own.report) if _is_carried(one, plan)]
    held = [one for one in _first_courses(own.report) if one not in beside]
    recommended = _first_courses(forecast(start, RECOMMENDED_CURRENT_TERM))
    kept, new = _compare(held, recommended, _rows_of(forecast, start, held, plan), plan)
    can_be = _open_courses(forecast, start, new, held, program=program, plan=plan)
    new = [course for course in new if course["code"] in can_be]

    staying = [course for course in held if course["code"] in kept]
    others = sorted(
        (course for course in held if course["code"] not in kept), key=lambda one: _order(one, plan)
    )
    swapped = [*staying, *_that_fit(staying, new)]
    for courses in (
        # Nothing is left out;
        [*held, *_that_fit(held, new)],
        # or the recommended ones come first, and of the others what still fits.
        [*swapped, *_that_fit(swapped, others)],
    ):
        added = {one["code"]: can_be[one["code"]] for one in courses if one in new}
        if not added:
            continue
        path = Path(
            RECOMMENDED,
            forecast(start, REGISTERED_TIMETABLE, [*courses, *beside]),
            added,
            tuple(one for one in held if one not in courses),
        )
        if path.terms_left is not None and (
            own.terms_left is None or path.terms_left < own.terms_left
        ):
            return path
    return None


def _is_carried(course: Mapping[str, Any], plan: Mapping[str, dict[str, Any]]) -> bool:
    row = plan.get(course["code"])
    return bool(row and row["credits"] and not course["credits"] and is_choice_row(row["type"]))


def _rows_of(
    forecast: _Forecast,
    start: Term,
    held: Sequence[Mapping[str, Any]],
    plan: Mapping[str, dict[str, Any]],
) -> dict[str, str]:
    """The row of the plan each registered course is, or is counted for."""
    filling = registered_elective_rows_filled(
        forecast.student_id, start.year, start.term, query_cache=forecast.cache
    )
    row_of = {one.course_code: one.row_code for one in filling.filled} | dict(filling.carried)
    codes = [course["code"] for course in held]
    return {code: code if code in plan else row_of.get(code, "") for code in codes}


def _compare(
    held: Sequence[Mapping[str, Any]],
    recommended: Sequence[dict[str, Any]],
    row_of: Mapping[str, str],
    plan: Mapping[str, dict[str, Any]],
) -> tuple[set[str], list[dict[str, Any]]]:
    """The registered courses that are recommended too, and the recommended ones that are new."""
    new = {course["code"]: course for course in recommended}
    kept = {course["code"] for course in held if new.pop(row_of[course["code"]], None) is not None}
    # An elective is the same thing under another number: a course that counts for IS1 is what the
    # plan asks for when IS2 is recommended.
    for course in held:
        row = plan.get(row_of[course["code"]])
        if course["code"] in kept or row is None or not is_choice_row(row["type"]):
            continue
        alike = next((code for code in new if plan[code]["type"] == row["type"]), None)
        if alike:
            del new[alike]
            kept.add(course["code"])
    return kept, list(new.values())


def _open_courses(
    forecast: _Forecast,
    start: Term,
    rows: Sequence[Mapping[str, Any]],
    held: Sequence[Mapping[str, Any]],
    *,
    program: str,
    plan: Mapping[str, dict[str, Any]],
) -> dict[str, tuple[str, ...]]:
    """The rows for which a section is open to the student, each with the courses it can be.

    An elective of the programme is one of the courses the department mapped to it, a university
    elective any GS course, and a free elective whatever is offered under the name of one.
    """
    if not rows:
        return {}
    offered = {
        normalize_code(code)
        for code in real_sections.of_term(*start).values_list("course_key", flat=True).distinct()
    }
    taking = {course["code"] for course in held}
    _passed, record = _start_of_a_scenario(
        forecast.student_id, start.year, start.term, program=program, query_cache=forecast.cache
    )
    # What is studied in the running term is over when a later one starts.
    done = record.passed | {course["code"] for course in record.studied}
    open_now = set(OpenSections(forecast.student_id, start).of(offered)) - taking - done
    mapped = electives_of_plan(
        program,
        start.year,
        start.term,
        side=side_of(forecast.student_id, forecast.cache),
        passed=done,
        studying=taking,
        credits=(record.earned, 0),
        strict_passed_only=True,
    )

    def can_be(code: str) -> set[str]:
        kind = plan[code]["type"]
        if is_elective_slot(kind):
            options = mapped.get(code, {}).get("electives", ())
            return {option["course_code"] for option in options if option["can_register"]}
        if is_university_elective_row(kind):
            return {one for one in open_now if one.startswith("GS") and _is_choice(one, plan)}
        if is_free_elective_row(kind):
            return {one for one in open_now if one.startswith("FE")}
        return {code}

    found: dict[str, tuple[str, ...]] = {}
    spoken_for: set[str] = set()
    for row in rows:
        courses = can_be(row["code"]) & open_now
        # One course is not two electives.
        mine = min(courses - spoken_for, default=None)
        if mine is not None:
            spoken_for.add(mine)
            found[row["code"]] = tuple(sorted(courses))
    return found


def _is_choice(code: str, plan: Mapping[str, dict[str, Any]]) -> bool:
    """Whether a course is one to choose: it is no course of the plan itself."""
    return code not in plan or is_choice_row(plan[code]["type"])


def _order(course: Mapping[str, Any], plan: Mapping[str, dict[str, Any]]) -> tuple[bool, int, str]:
    """The courses of the plan by its terms, then the electives."""
    row = plan.get(course["code"])
    if row is None or is_choice_row(row["type"]):
        return (True, 0, course["code"])
    return (False, int(row["term"] or 0), course["code"])


# ── what the page says ───────────────────────────────────────────


def failed(language: str) -> dict[str, Any]:
    return {
        "state": FAILED,
        "lead": text("failed", language),
        "note": text("failed_note", language),
    }


def page(student_id: int, language: str) -> dict[str, Any]:
    """Everything the template shows, in its words."""
    forecast = _Forecast(student_id)
    found = paths(forecast)
    if not found:
        return failed(language)
    own = found[0]
    if not own.report["remaining_courses"]:
        return {
            "state": COMPLETE,
            "lead": text("complete", language),
            "note": text("complete_note", language),
        }
    plan = forecast.plan(own.report["program"])
    found = [path for path in found if path.terms_left is not None]
    if not found:
        stuck = {"courses": _without_a_term(own.report)}
        named = _in_words(own.report["program"], [stuck], student_id, language)
        return {
            "state": NO_DATE,
            "lead": text("no_date", language),
            "note": text("no_date_note", language),
            "courses": [_shown(one, plan, language) for one in named[0]["courses"]],
        }
    now = real_sections.running()
    return {
        "state": PLANS,
        "answers": [
            _answer(path, _terms(path, plan, student_id, now, language), now, own, language)
            for path in found
        ],
        "words": {
            key: text(key, language)
            for key in (
                "now",
                "end",
                "no_courses",
                "hours_of_the_plan",
                "which_plan",
                "until_then",
                "estimated",
                NEW,
                LEFT_OUT,
            )
        },
        "say": _why_the_recommended_alone(own, language),
        "note": text("estimate", language, hours=RECOMMENDED_MAX_CREDITS),
    }


def _why_the_recommended_alone(own: Path, language: str) -> SafeString | str:
    if own.terms_left is None:
        return text("no_date_alone", language)
    if own.kind == RECOMMENDED:
        term = copy.term_text(*_start(own.report), language)
        return text("not_registered", language, term=term)
    return ""


def _without_a_term(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The courses for which a plan without an end has no term. The second graduation project
    follows the first at once: where it cannot, the plan stops there, and it alone is the reason."""
    rows: list[dict[str, Any]] = report["unresolved_requirements"]
    return [row for row in rows if row["project_sequence_gate"]] or rows


def _start(report: Mapping[str, Any]) -> tuple[int, int]:
    return int(report["planning_baseline_academic_year"]), int(report["planning_baseline_term"])


def _place(when: tuple[int, int]) -> int:
    """Where a term stands in the row of the main terms. A summer term is part of the second."""
    year, term = when
    return year * 2 + min(term, 2)


def _answer(
    path: Path, terms: list[dict[str, Any]], now: Term, own: Path, language: str
) -> dict[str, Any]:
    left = _place(terms[-1]["when"]) - _place((int(now.year), int(now.term)))
    sooner = 0 if own.terms_left is None else own.terms_left - (path.terms_left or 0)
    return {
        "kind": path.kind,
        "label": text(path.kind, language),
        "term": terms[-1]["name"],
        "left": _left_text(left, language),
        "sooner": copy.sooner_text(sooner, language) if sooner else "",
        "terms": terms,
    }


def _left_text(terms: int, language: str) -> str | SafeString:
    if terms <= 0:
        return text("this_term", language)
    if language == "ar":
        return f"يتبقّى {arabic_count(terms, _TERMS_LEFT)} بعد هذا الفصل"
    return f"{terms} term{'' if terms == 1 else 's'} left after this one"


def _terms(
    path: Path,
    plan: Mapping[str, dict[str, Any]],
    student_id: int,
    now: Term,
    language: str,
) -> list[dict[str, Any]]:
    """The terms of a plan up to the last one: their courses as they are shown, their hours, and the
    hours of the plan that are done before and after each."""
    report = path.report
    year, term = _start(report)
    # Without a status: "studying" would name an elective by the mapping of the running term.
    first = {
        "academic_year": year,
        "term": term,
        "courses": [
            {
                **course,
                "mark": NEW
                if course["code"] in path.added
                else LEFT_OUT
                if course in path.left_out
                else "",
            }
            for course in [*_first_courses(report), *path.left_out]
            if not _is_carried(course, plan)
        ],
    }
    studied, later = report["studied_before_planning_baseline"], report["term_plan"]
    terms = [studied] if studied["courses"] else []
    # A term without courses is one of those that are left, unless the plan ended before it.
    if first["courses"] or later:
        terms.append(first)
    terms += later
    hours = [
        _hours(one for one in each["courses"] if one.get("mark") != LEFT_OUT) for each in terms
    ]
    taken = {course["code"] for course in _first_courses(report)}
    passed = int(report["passed_credits_in_plan"])
    total = passed + int(report["remaining_credits"])
    shown: list[dict[str, Any]] = []
    for place, one in enumerate(_in_words(report["program"], terms, student_id, language)):
        when = (int(one["academic_year"]), int(one["term"]))
        # Counted from the end, where the whole plan is done: a course that is registered may have
        # other hours than the row it counts for, and one outside the plan counts for none.
        done = max(passed, total - sum(hours[place + 1 :]))
        before = shown[-1]["done"] if shown else passed
        name = copy.term_text(*when, language)
        shown.append(
            {
                "when": when,
                "name": name,
                "now": when == (int(now.year), int(now.term)),
                "last": place == len(terms) - 1,
                "hours": hours[place],
                "before": before,
                "adds": done - before,
                "done": done,
                "total": total,
                "said": text("done", language, done=done, total=total),
                "courses_of": text("courses_of", language, term=name),
                "courses": [
                    _shown(course, plan, language, path.added, taken)
                    for course in sorted(
                        one["courses"],
                        key=lambda course: (course.get("mark") == NEW, *_order(course, plan)),
                    )
                ],
            }
        )
    _the_open_one(shown)["open"] = True
    return shown


def _the_open_one(terms: list[dict[str, Any]]) -> dict[str, Any]:
    """The term a phone shows unfolded: the one with something to change, or else the next one that
    has courses."""
    full = [one for one in terms if one["courses"]]
    changed = [one for one in full if any(course["mark"] for course in one["courses"])]
    later = [one for one in full if not one["now"]]
    return (changed or later or terms)[0]


def _in_words(
    program: str, terms: list[dict[str, Any]], student_id: int, language: str
) -> list[dict[str, Any]]:
    """The same terms with the names in the language, and each elective with its mapped courses."""
    payload: dict[str, Any] = {"program": program, "terms": terms}
    if language == "ar":
        payload = prefer_arabic_course_names_in_payload(payload)
    else:
        payload["terms"] = _in_english(program, terms)
    start = forecast_term()
    payload = name_electives(payload, student_id, start.year, start.term, arabic=language == "ar")
    named: list[dict[str, Any]] = payload["terms"]
    return named


def _in_english(program: str, terms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The registrar names a section in Arabic. In English a course has the name of the plan."""
    rows = [
        {"course_code": course["code"], "course_name": course["name"]}
        for one in terms
        for course in one["courses"]
    ]
    names = {
        row["course_code"]: row["course_name"]
        for row in prefer_english_timetable_course_names(rows, program)
    }
    return [
        {**one, "courses": [{**each, "name": names[each["code"]]} for each in one["courses"]]}
        for one in terms
    ]


def _shown(
    course: Mapping[str, Any],
    plan: Mapping[str, dict[str, Any]],
    language: str,
    added: Mapping[str, tuple[str, ...]] | None = None,
    taken: Collection[str] = (),
) -> dict[str, Any]:
    """A course as code and name. An elective is the courses the department mapped to it, but for
    those ``taken`` in the first term, or its own code while nobody has. One to add now is those
    the student can register in."""
    code, mark = course["code"], course.get("mark", "")
    kind = plan[code]["type"] if code in plan else ""
    hours = _hours([course])
    if not is_choice_row(kind):
        return {"codes": [code], "name": course["name"], "mark": mark, "hours": hours}
    options = [one for one in course.get("electives") or () if one["course_code"] not in taken]
    if mark == NEW and added:
        options = [option for option in options if option["course_code"] in added[code]]
    if len(options) == 1:
        codes, name = [options[0]["course_code"]], options[0]["course_name"]
    else:
        codes = [option["course_code"] for option in options] or [code]
        name = text(_kind(kind), language)
    return {"codes": codes, "name": name, "mark": mark, "hours": hours}


def _kind(requirement_type: object) -> str:
    """The key of the word for an elective row."""
    if is_university_elective_row(requirement_type):
        return "university_elective"
    return "free_elective" if is_free_elective_row(requirement_type) else "programme_elective"
