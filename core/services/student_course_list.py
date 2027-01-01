"""The courses of a student's plan as one list (student_courses.html): a line for each, in groups by
how far it is from being taken.

What is open, what is locked and why comes from `student_unlock`; how many sections are open to the
student and whether a course can be planned now, from `course_sections`, as on the page of the
course itself. Here are the words of the list, in English and in Arabic.

ELIGIBILITY IS NOT REGISTRATION. A group is named for what is known: that the prerequisites are
met. Neither its name nor a line in it says that the student may register.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.services import course_sections
from core.services import timetable_request_copy as copy
from core.services.course_sections import Glance, Look
from core.services.eligibility import split_hour_prereqs
from core.services.mapped_electives import courses_of_electives
from core.services.real_sections import Term

#: What a tab shows.
TAKE, STUDYING, PASSED, ALL = "take", "studying", "passed", "all"
#: The states of the report in which nothing is left to do about a course.
_SETTLED = ("passed", "studying")
#: The reasons of a locked course that name what it still needs.
_NEEDS = ("MISSING_COURSE", "MISSING_HOURS", "UNKNOWN_PREREQ")

WORDS: Mapping[str, tuple[str, str]] = {
    TAKE: ("To take", "المتبقية"),
    STUDYING: ("Studying", "قيد الدراسة"),
    PASSED: ("Passed", "المجتازة"),
    ALL: ("All", "الكل"),
    # The groups
    "open": ("Requirements met, next term", "متطلباتها مستوفاة، الفصل القادم"),
    "open_about": (
        "You meet their requirements and they appear among the next-term planning options. Check"
        " section offerings in the university portal. This is academic eligibility, not registration"
        " availability. For next-term planning, the system assumes that courses currently in"
        " progress will be passed by the end of this term.",
        "متطلباتها الأكاديمية مستوفاة، وهي مدرجة ضمن نطاق التخطيط للفصل القادم. هذا تصنيف تخطيطي"
        " وليس توصية بالتسجيل، ولا يعني ذلك أن المقرر مطروح في هذا الفصل أو أن التسجيل فيه متاح."
        " وعند التخطيط للفصل القادم، يفترض النظام اجتياز المقررات التي تظهر في سجلك الأكاديمي"
        " بوصفها قيد الدراسة بنهاية الفصل الحالي.",
    ),
    "open_none": (
        "No course has all its requirements met now.",
        "لا يوجد الآن مقرر مستوفٍ لجميع متطلباته.",
    ),
    "open_other": ("Requirements met, other terms", "متطلباتها مستوفاة، فصول أخرى"),
    "open_other_about": (
        "Their requirements are met, but they are not among the next-term planning options. This is"
        " academic eligibility, not registration availability.",
        "متطلباتها مستوفاة، لكنها غير مدرجة ضمن خيارات التخطيط للفصل القادم، ولا يعني ذلك أن"
        " المقرر مطروح في هذا الفصل أو أن التسجيل فيه متاح.",
    ),
    "one_step": ("One course away", "متطلب واحد غير مستوفى"),
    "further": ("More than one course away", "أكثر من متطلب غير مستوفى"),
    "electives": ("Electives", "المقررات الاختيارية"),
    "electives_about": (
        "The courses the department has named this term for the electives of your plan. Agree with"
        " your academic advisor which of them to take.",
        "هذه مقررات حددها القسم في هذا الفصل للمتطلبات الاختيارية في خطتك. اتفق مع مرشدك الأكاديمي"
        " على ما ستأخذه منها.",
    ),
    "studying_none": ("No course in progress.", "لا توجد مقررات قيد الدراسة."),
    "passed_none": ("No passed course yet.", "لا توجد مقررات مجتازة بعد."),
    "no_record": (
        "We have no completed courses on record for you yet, so everything shows as not taken.",
        "لا تظهر في بيانات سجلك الحالية مقررات مجتازة؛ لذلك لا يعامل النظام أيًا من مقررات الخطة على"
        " أنه مجتاز.",
    ),
    # A line
    "needs": ("Needs {what}", "يلزمه {what}"),
    "outside": ("not in your plan", "ليس في خطتك"),
    "hours": ("{remaining} more hours", "ساعات متبقية: {remaining}"),
    "hours_one": ("1 more hour", "ساعات متبقية: 1"),
    "hours_of": ("{effective} of {required}", "{effective} من {required}"),
    "ask": ("Ask your academic advisor", "راجع مرشدك الأكاديمي"),
    "steps": ("{n} steps", "المراحل المتبقية: {n}"),
    "elective": ("Program elective", "مقرر اختياري في البرنامج"),
    "not_named": ("Not named yet", "لم يحدده القسم بعد"),
    "used": ("Its courses are passed or being taken", "مقرراته مجتازة أو قيد الدراسة"),
}


@dataclass(frozen=True)
class Row:
    """One course."""

    #: Whose page it leads to.
    code: str
    name: str
    hours: int | None
    plan_term: int = 0
    #: What stands in place of the code, where one row of the plan is any of several courses.
    label: str = ""
    #: The rows of the plan an elective can be taken for.
    fills: tuple[str, ...] = ()
    said: SafeString | str = ""
    #: Every section open to the student is full.
    full: bool = False
    retake: bool = False
    studying: bool = False
    #: The courses still to be taken that list it as a prerequisite.
    needed_for: tuple[str, ...] = ()
    can_add: bool = False

    @property
    def more_needed_for(self) -> int:
        """How many there are beyond the first, which alone is named in the list."""
        return max(0, len(self.needed_for) - 1)


@dataclass(frozen=True)
class Group:
    place: str
    tab: str
    title: str
    count: int
    rows: tuple[Row, ...]
    about: str = ""
    #: What is said where there is no line.
    none: str = ""


@dataclass(frozen=True)
class Tab:
    place: str
    title: str
    count: int


@dataclass(frozen=True)
class CourseList:
    tabs: tuple[Tab, ...]
    groups: tuple[Group, ...]
    #: What was read of each course within reach. The one beside the list needs no second reading.
    looks: Mapping[str, Look] = field(default_factory=dict)

    def first(self) -> str:
        """The course to open beside the list when none was asked for."""
        return next((row.code for group in self.groups for row in group.rows), "")

    def tab_of(self, code: str) -> str:
        """The tab that shows the course, '' where the list does not have it."""
        return next(
            (group.tab for group in self.groups for row in group.rows if row.code == code), ""
        )


def text(key: str, language: str, **params: object) -> SafeString:
    return copy.render_pair(WORDS[key], language, **params)


def course_list(
    report: Mapping[str, Any], *, student_id: int, term: Term, language: str
) -> CourseList:
    """The list of one student. ``report`` is that of `student_unlock`, its electives named
    (`mapped_electives.name_electives`)."""
    electives = courses_of_electives(list(report["elective_slots"]))
    within_reach = [course["code"] for course in report["open_courses"]] + [
        course["course_code"] for course in electives if course["slots"] and course["can_register"]
    ]
    looks = course_sections.look_at_all(student_id, str(report["program"]), within_reach, term)
    make = _Lines(report, course_sections.at_a_glance(looks, language), language)
    open_courses, locked = report["open_courses"], report["locked_courses"]
    later = [course for course in open_courses if not course["fits_this_term"]]
    near = [course for course in locked if course["steps"] == 2]
    left = len(open_courses) + len(locked) + len(report["elective_slots"])
    studying, done = report["in_progress"], report["done"]
    now = [make.open(course) for course in open_courses if course["fits_this_term"]]
    groups = [
        make.group("open", TAKE, now) if now or not open_courses else None,
        make.group("open_other", TAKE, [make.open(course) for course in later]) if later else None,
        make.group("one_step", TAKE, [make.locked(course) for course in near]) if near else None,
        make.group("further", TAKE, [make.locked(one) for one in locked if one["steps"] != 2])
        if len(locked) > len(near)
        else None,
        make.group(
            "electives",
            TAKE,
            [make.elective(course) for course in electives],
            count=len(report["elective_slots"]),
        )
        if electives
        else None,
        make.group(STUDYING, STUDYING, [make.settled(course) for course in studying]),
        make.group(
            PASSED,
            PASSED,
            [make.settled(course) for course in done],
            none="no_record" if report["no_record_at_all"] else "",
        ),
    ]
    tabs = ((TAKE, left), (STUDYING, len(studying)), (PASSED, len(done)))
    return CourseList(
        tabs=tuple(Tab(place, text(place, language), n) for place, n in tabs)
        + (Tab(ALL, text(ALL, language), left + len(studying) + len(done)),),
        groups=tuple(group for group in groups if group is not None),
        looks=looks,
    )


@dataclass(frozen=True)
class _Lines:
    """The lines of one student's list."""

    report: Mapping[str, Any]
    glances: Mapping[str, Glance]
    language: str

    def group(
        self, place: str, tab: str, rows: Iterable[Row], *, count: int | None = None, none: str = ""
    ) -> Group:
        rows = tuple(rows)
        about, without = f"{place}_about", none or f"{place}_none"
        return Group(
            place=place,
            tab=tab,
            title=text(place, self.language),
            count=len(rows) if count is None else count,
            rows=rows,
            about=text(about, self.language) if about in WORDS else "",
            none=text(without, self.language) if not rows and without in WORDS else "",
        )

    def open(self, course: Mapping[str, Any]) -> Row:
        glance = self.glances.get(course["code"], Glance())
        return Row(
            **self._facts(course),
            said=glance.said,
            full=glance.full,
            can_add=glance.can_add,
        )

    def locked(self, course: Mapping[str, Any]) -> Row:
        return Row(**self._facts(course), said=self._why(course))

    def settled(self, course: Mapping[str, Any]) -> Row:
        """One that is passed or being taken. An elective is known by the course taken for it."""
        taken = [option["course_code"] for option in course.get("electives") or ()]
        facts = self._facts(course)
        if len(taken) == 1:
            facts["code"] = taken[0]
        return Row(**{**facts, "retake": False}, label=" / ".join(taken))

    def elective(self, course: Mapping[str, Any]) -> Row:
        if not course["slots"]:
            # Nobody has named a course for it.
            facts = self._facts(course)
            if self.language == "ar":
                facts["name"] = text("elective", self.language)
            used = bool(course.get("electives_used"))
            return Row(**facts, said=text("used" if used else "not_named", self.language))
        code = course["course_code"]
        glance = self.glances.get(code, Glance())
        studying = course["status"] == "studying"
        missing, hours = split_hour_prereqs(list(course["missing_prereqs"]))
        needs = [copy.bdi(one) for one in missing]
        if hours:
            needs.append(format_html("{}", copy.credits_text(hours, self.language)))
        return Row(
            code=code,
            name=course["course_name"],
            hours=course["credit_hours"],
            fills=tuple(course["slots"]),
            studying=studying,
            said=text(STUDYING, self.language)
            if studying
            else self._needs(needs)
            if needs
            else glance.said,
            full=glance.full and not (studying or needs),
            can_add=glance.can_add and course["can_register"],
        )

    def _facts(self, course: Mapping[str, Any]) -> dict[str, Any]:
        code = course["code"]
        listed = (self.report["dependents"].get(code) or {}).get("listed") or ()
        return {
            "code": code,
            "name": course["name"],
            "hours": course["credits"],
            "plan_term": course["term"],
            "retake": course["attempt_status"] == "failed",
            "needed_for": tuple(one["code"] for one in listed if one["status"] not in _SETTLED),
        }

    def _needs(self, parts: Iterable[object]) -> SafeString:
        return text("needs", self.language, what=copy.listed(parts, self.language))

    def _with(self, what: object, aside: object) -> SafeString:
        """A word said of it, after a comma."""
        comma = "،" if self.language == "ar" else ","
        return format_html("{}{} <small>{}</small>", what, comma, aside)

    def _why(self, course: Mapping[str, Any]) -> SafeString:
        """What stands between the student and a locked course. Where each of the missing ones
        stands is told on the page of the course."""
        reasons = [one for one in course["reasons"] if one["kind"] in _NEEDS]
        if not reasons:
            return text("ask", self.language)
        said = self._needs(self._part(one) for one in reasons)
        if (course["steps"] or 0) > 2:
            return self._with(said, text("steps", self.language, n=course["steps"]))
        return said

    def _part(self, reason: Mapping[str, Any]) -> SafeString:
        if reason["kind"] == "MISSING_HOURS":
            return self._hours(reason)
        code = format_html("<b>{}</b>", copy.bdi(reason["code"]))
        if reason["kind"] == "UNKNOWN_PREREQ":
            return format_html("{} <small>({})</small>", code, text("outside", self.language))
        return code

    def _hours(self, gate: Mapping[str, Any]) -> SafeString:
        key = "hours_one" if gate["remaining"] == 1 else "hours"
        return self._with(
            text(key, self.language, remaining=gate["remaining"]),
            text(
                "hours_of",
                self.language,
                effective=copy.bdi(gate["effective"]),
                required=copy.bdi(gate["required"]),
            ),
        )
