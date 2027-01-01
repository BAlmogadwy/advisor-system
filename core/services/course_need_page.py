"""What a student reads about the courses they need and find no seat in: on the page of the course,
where they say it and to which other pages lead them, among their requests, and on the home page
when a section is there for them.

The words are rules like those of the requests (`timetable_request_copy`), whose style they keep. A
student is told what their word does and what it does not: the department sees a number and no name,
nobody is registered by it and no seat is kept. In Arabic the two buttons speak for the student,
because "I need" is the same for a woman and a man where "you need" is not.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.models import TimetableRequest
from core.services import (
    course_department,
    course_needs,
    course_sections,
    real_sections,
    registration_day,
)
from core.services import timetable_request as requests
from core.services import timetable_request_copy as copy
from core.services.course_needs import Need
from core.services.course_sections import Look
from core.services.open_sections import (
    ALL_FULL,
    NO_SECTION,
    SEAT,
    SEATS_UNKNOWN,
    OpenSections,
    Wall,
)
from core.services.real_sections import Term
from core.services.student_home_cards import arabic_count
from core.services.student_plan import StudentPlan

#: The place on the page of a course where this is said, and the list on the page of the requests.
ON_COURSE_PAGE, AMONG_REQUESTS = "cdNeed", "ttrNeeds"
#: So many sections with a free seat are named, and the others counted.
LABELS_SHOWN = 3

WORDS: Mapping[str, tuple[str, str]] = {
    "say": ("I need this course", "أحتاج هذا المقرر"),
    "take_back": ("I no longer need it", "لم أعد أحتاجه"),
    # What the student meets, where the list of the sections does not say it.
    "lead_ALL_FULL": (
        "Every section that is open to you is full.",
        "كل الشُعب المتاحة لك ممتلئة.",
    ),
    "lead_SEATS_UNKNOWN": (
        "Is every section full in the university portal? Then you can say here that you need the"
        " course.",
        "إن كانت كل الشُعب ممتلئة في بوابة الجامعة، فيمكن إبداء الحاجة إلى المقرر هنا.",
    ),
    "what_it_does": (
        "{Department} sees how many students need the course and find no seat. Nobody writes back"
        " to each student, so please keep looking in the university portal.",
        "يظهر لدى {Department} عدد الطلاب الذين يحتاجون المقرر ولا يجدون فيه مقعدًا. ولا يصل رد إلى"
        " كل طالب، لذا يُرجى الاستمرار في متابعة بوابة الجامعة.",
    ),
    # Beside the button, where nobody can miss it.
    "what_it_is_not": (
        "This does not register you and keeps no seat for you.",
        "لا يُعد ذلك تسجيلًا ولا حجزًا لمقعد.",
    ),
    "said": (
        "You said on {day} that you need this course. {Department} sees how many students need it.",
        "وصلت إفادتك يوم {day} بالحاجة إلى هذا المقرر، ويظهر لدى {Department} عدد من يحتاجونه.",
    ),
    "answered_full": (
        "The answer to your request {reference} was that the section is full, so you still count"
        " among the students who need this course. {Department} sees how many they are.",
        "كان الرد على طلبك {reference} أن الشعبة ممتلئة، لذا ما زلت ضمن من يحتاجون هذا المقرر،"
        " ويظهر عددهم لدى {Department}.",
    ),
    "keep_looking": (
        "Please keep looking in the university portal.",
        "يُرجى الاستمرار في متابعة بوابة الجامعة.",
    ),
    "seat_now": ("There is a free seat now in {sections}.", "يوجد الآن مقعد شاغر في {sections}."),
    "section_now": (
        "There is a section of it for you now.",
        "توجد الآن شعبة منه متاحة لك.",
    ),
    "register": (
        "Registration is in the university portal.",
        "والتسجيل في بوابة الجامعة.",
    ),
    "college": ("The college", "الكلية"),
    "most": (
        "You have said of {courses} that you need them, which is the most at one time. They are"
        " in {my_requests}.",
        "وصلت إفادتك بالحاجة إلى {courses}، وهو الحد الأقصى في وقت واحد. وتظهر في {my_requests}.",
    ),
    # In the planner, and in the form about the expected timetable
    "said_so": ("You said that you need it", "وصلت إفادتك بالحاجة إليه"),
    "beside_missing": (
        "A course that has no section, or whose sections are all full, is not asked for here. Open"
        " it in {my_courses} and say there that you need it.",
        "أما المقرر الذي لا شعبة له أو امتلأت كل شعبه فلا يُطلب من هنا، بل يمكن إبداء الحاجة إليه"
        " في صفحته من {my_courses}.",
    ),
    "my_courses": ("What can I take?", "مقررات الخطة ومتطلباتها"),
    # Among the requests
    "mine_title": ("Courses I need", "مقررات أحتاجها"),
    "mine_intro": (
        "Courses in which you found no seat. The departments see how many students need them.",
        "مقررات لم يتوفر لك فيها مقعد، ويظهر لدى الأقسام عدد من يحتاجونها.",
    ),
    "mine_said": ("You said so on {day}.", "وصلت إفادتك يوم {day}."),
    "mine_answered": (
        "The answer to your request {reference} was that the section is full.",
        "كان الرد على طلبك {reference} أن الشعبة ممتلئة.",
    ),
    # On the page of a request, below an answer that the section is full
    "still": (
        "You still count among the students who need {course}. {Department} sees how many they"
        " are.",
        "ما زلت ضمن من يحتاجون {course}، ويظهر عددهم لدى {Department}.",
    ),
    # On the home page
    "home_seat": ("There is a free seat now in {courses}", "يوجد الآن مقعد شاغر في {courses}"),
    "home_section": (
        "There is a section of {courses} for you now",
        "توجد الآن شعبة متاحة لك من {courses}",
    ),
    "home_in": ("It is in {sections}.", "وهو في {sections}."),
    "see_course": ("See the course", "عرض المقرر"),
    "see_courses": ("See the courses", "عرض المقررات"),
    "back_to_course": ("Back to the course", "العودة إلى المقرر"),
}
#: Why it was not taken down, by the code of `course_needs`.
REFUSED: Mapping[str, tuple[str, str]] = {
    "CLOSED": (
        "This cannot be said here at the moment.",
        "لا يمكن إبداء الحاجة إلى مقرر هنا في الوقت الحالي.",
    ),
    "NOT_THIS_COURSE": (
        "This course cannot be planned for you this term, or you are registered in it already.",
        "لا يمكن إدراج هذا المقرر في جدولك لهذا الفصل، أو أن تسجيلك فيه قائم.",
    ),
    "ASKED_FOR": (
        "Your open request asks for this course already.",
        "طلبك المفتوح يشمل هذا المقرر.",
    ),
    "SEAT_FREE": (
        "There is a free seat in a section that is open to you.",
        "يوجد مقعد شاغر في شعبة متاحة لك.",
    ),
    "NOT_PUBLISHED": course_sections.WORDS["none_published"],
    "TOO_LATE": copy.STRINGS["last_day_over"],
    "ANY_OF_SEVERAL": (
        "Several courses can fill this place in your plan, so there may be a seat in another one."
        " Your academic advisor can tell you which courses count.",
        "يُستوفى هذا المتطلب الاختياري بأي مقرر من عدة مقررات، فقد يتوفر مقعد في مقرر آخر منها."
        " ويمكن الاستفسار من مرشدك الأكاديمي عن المقررات المحتسبة له.",
    ),
    "TOO_MANY": WORDS["most"],
}
_COURSES = {
    "zero": "مقررات",
    "one": "مقرر واحد",
    "two": "مقررين",
    "few": "مقررات",
    "many": "مقررًا",
    "other": "مقرر",
}


def text(key: str, language: str, **params: object) -> SafeString:
    return copy.render_pair(WORDS[key], language, **params)


def _day(moment: datetime, language: str) -> SafeString:
    return copy.day_html(timezone.localtime(moment).date(), language)


def _department(
    code: str, names: Mapping[str, tuple[str, str]], language: str
) -> dict[str, SafeString]:
    """Who sees how many need a course, where a sentence opens with it: the department that
    teaches it, or the college for a course of another college."""
    name = names.get(course_department.programme_of(code), ("", ""))[language == "ar"]
    if not name:
        return {"Department": text("college", language)}
    return {"Department": copy.text("department_named_first", language, name=copy.name_html(name))}


def _most(language: str) -> dict[str, object]:
    n = course_needs.MOST_AT_ONCE
    return {
        "courses": arabic_count(n, _COURSES) if language == "ar" else f"{n} courses",
        "my_requests": format_html(
            '<a href="{}#{}">{}</a>',
            reverse("student_timetable_request_list"),
            AMONG_REQUESTS,
            copy.strings(language)["my_requests"],
        ),
    }


def refusal(code: str, language: str) -> SafeString:
    """Why the word of a student was not taken."""
    params: dict[str, object] = {}
    if code == "TOO_LATE":
        day = registration_day.of_planned_term()
        if day is None:
            # Taken away in the same moment.
            return refusal("CLOSED", language)
        params["day"] = copy.day_html(day, language)
    if code == "TOO_MANY":
        params = _most(language)
    return copy.render_pair(REFUSED[code], language, **params)


# ---------------------------------------------------------------------------
# On the page of the course
# ---------------------------------------------------------------------------


def on_course_page(look: Look, language: str) -> dict[str, Any] | None:
    """What stands there of this course, or what the student can say: its sentences, the ``first``
    of them where there is news, and the button that goes with them, with what it does (``about``)
    and what it does not (``note``). None for nothing to say."""
    if not requests.enabled():
        return None
    needed = course_needs.standing(look.term, look.student_id).get(look.student_id, {})
    need = needed.get(look.code)
    who = _department(look.code, course_department.names(), language)
    if need is not None:
        # Nobody can register any more after the last day, whatever is free.
        over = requests.registration_is_over()
        seat = not over and look.wall is not None and look.wall.kind == SEAT
        said = _said(need, who, language)
        if not seat:
            said = _joined(
                said, refusal("TOO_LATE", language) if over else text("keep_looking", language)
            )
        return {
            "state": "said",
            "first": _joined(_seat_now(look.wall, language), text("register", language))
            if seat and look.wall
            else "",
            "lines": [said],
            "button": text("take_back", language),
        }
    why = course_needs.why_not(look, needed)
    if why in ("TOO_LATE", "ANY_OF_SEVERAL", "TOO_MANY"):
        return {"state": "withheld", "lines": [refusal(why, language)]}
    if why or look.wall is None:
        return None
    kind = look.wall.kind
    return {
        "state": "offered",
        # Before anybody knows that there is no seat, the button does not stand out.
        "sure": kind != SEATS_UNKNOWN,
        "first": text("lead_ALL_FULL", language) if kind == ALL_FULL else "",
        "lines": [text("lead_SEATS_UNKNOWN", language)] if kind == SEATS_UNKNOWN else [],
        "button": text("say", language),
        "about": text("what_it_does", language, **who),
        "note": text("what_it_is_not", language),
    }


def _joined(*sentences: SafeString) -> SafeString:
    return format_html_join(" ", "{}", ((one,) for one in sentences))


def _said(need: Need, who: Mapping[str, SafeString], language: str) -> SafeString:
    if need.reference:
        return text("answered_full", language, reference=copy.bdi(need.reference), **who)
    return text("said", language, day=_day(need.since, language), **who)


def _seat_now(wall: Wall, language: str) -> SafeString:
    return text("seat_now", language, sections=_labels(wall, language))


def _labels(wall: Wall, language: str) -> SafeString:
    """The sections with a free seat: those with the most, and how many others there are."""
    labels = [label for label, _free in wall.free]
    shown = copy.listed(labels[:LABELS_SHOWN], language)
    if more := len(labels[LABELS_SHOWN:]):
        return course_sections.text("instead_more", language, sections=shown, n=copy.bdi(more))
    return shown


# ---------------------------------------------------------------------------
# The ways there: from the planner and from the form about the expected timetable
# ---------------------------------------------------------------------------


def in_planner(
    plan: StudentPlan, courses: Iterable[Mapping[str, Any]], open_to: OpenSections, language: str
) -> dict[str, dict[str, Any]]:
    """For the courses of the planner, by code, the link to where the student says that they need
    one, or has ``said`` so. ``courses`` are the rows of `student_plan_page.catalogue`."""
    if not requests.enabled():
        return {}
    plannable = {
        row["course_code"]
        for row in courses
        # With a section that is not full there is nothing to ask.
        if all(section["full"] for section in row["sections"])
        and not ((held := plan.held.get(row["course_code"])) and held.registered)
        and (
            held
            or row["status"] != "blocked"
            and not (row["studying"] or row["passed"] or row["unnamed_elective"])
        )
    }
    needed, open_ones = course_needs.in_a_list(open_to, plannable)
    return {
        code: {
            "label": str(text("said_so" if code in needed else "say", language)),
            "said": code in needed,
            "url": _course_url(code),
        }
        for code in sorted(needed | open_ones)
    }


def beside_missing(programme: str, language: str) -> SafeString:
    """For the form that lists only courses with a section: where a course without one is asked
    for. '' while that is not taken."""
    if not requests.accepting_for(programme):
        return SafeString("")
    where = format_html(
        '<a href="{}">{}</a>', reverse("student_courses"), text("my_courses", language)
    )
    return text("beside_missing", language, my_courses=where)


# ---------------------------------------------------------------------------
# Among the requests, on the page of one, and on the home page
# ---------------------------------------------------------------------------


def _news(need: Need, wall: Wall | None) -> str:
    """What has changed for a student who needs a course: a seat is free, a section is there where
    there was none, or '' for nothing. Not to be asked after the last day to register."""
    if wall is None:
        return ""
    if wall.kind == SEAT:
        return "seat"
    return "section" if wall.kind == SEATS_UNKNOWN and need.wall == NO_SECTION else ""


def _course_url(code: str) -> str:
    return f"{reverse('student_course_detail_page', args=[code])}#{ON_COURSE_PAGE}"


def among_requests(student_id: int, language: str) -> dict[str, Any] | None:
    """The courses a student needs, for the page of their requests."""
    term = real_sections.planned()
    needed = course_needs.standing(term, student_id).get(student_id)
    if not needed:
        return None
    open_to = OpenSections(student_id, term)
    walls = {} if requests.registration_is_over() else open_to.walls(needed)
    rows: list[dict[str, Any]] = []
    for code, need in needed.items():
        wall = walls.get(code)
        news = _news(need, wall)
        since = (
            text("mine_answered", language, reference=copy.bdi(need.reference))
            if need.reference
            else text("mine_said", language, day=_day(need.since, language))
        )
        rows.append(
            {
                "code": code,
                "name": (need.name_ar if language == "ar" else "") or need.name,
                "url": _course_url(code),
                "since": since,
                "now": _seat_now(wall, language)
                if news == "seat" and wall is not None
                else text("section_now", language)
                if news
                else "",
            }
        )
    return {
        "title": text("mine_title", language),
        "intro": text("mine_intro", language),
        "rows": rows,
        "seats": course_sections.seats_line(open_to.seats_on, language)
        if any(row["now"] for row in rows)
        else "",
    }


def after_answer(case: TimetableRequest, language: str) -> list[dict[str, Any]]:
    """The courses whose section was full by the answer to this request and that the student needs
    still, for the page of the request: where they can say that they do not."""
    term = Term(str(case.academic_year), str(case.term))
    needed = course_needs.standing(term, int(case.student_id)).get(int(case.student_id), {})
    codes = [code for code, need in needed.items() if need.reference == case.reference]
    names = course_department.names() if codes else {}
    return [
        {
            "text": text(
                "still", language, course=copy.bdi(code), **_department(code, names, language)
            ),
            "url": _course_url(code),
            "link": text("see_course", language),
        }
        for code in codes
    ]


def home_entry(student_id: int, language: str) -> dict[str, Any] | None:
    """What the home page says once there is a section for a course the student needs. None while
    there is nothing new, and after the last day to register."""
    if not requests.enabled() or requests.registration_is_over():
        return None
    language = copy.language_of(language)
    term = real_sections.planned()
    needed = course_needs.standing(term, student_id).get(student_id)
    if not needed:
        return None
    open_to = OpenSections(student_id, term)
    walls = open_to.walls(needed)
    news = {code: _news(need, walls.get(code)) for code, need in needed.items()}
    kind = "seat" if "seat" in news.values() else "section"
    codes = [code for code, one in news.items() if one == kind]
    if not codes:
        return None
    alone = codes[0] if len(codes) == 1 else ""
    said = [course_sections.seats_line(open_to.seats_on, language)]
    if alone and kind == "seat":
        said.insert(0, text("home_in", language, sections=_labels(walls[alone], language)))
    return {
        "kind": kind,
        "title": text(f"home_{kind}", language, courses=copy.listed(codes, language)),
        "body": _joined(*said),
        "url": _course_url(alone)
        if alone
        else f"{reverse('student_timetable_request_list')}#{AMONG_REQUESTS}",
        "link": text("see_course" if alone else "see_courses", language),
    }


__all__ = [
    "AMONG_REQUESTS",
    "ON_COURSE_PAGE",
    "REFUSED",
    "WORDS",
    "after_answer",
    "among_requests",
    "beside_missing",
    "home_entry",
    "in_planner",
    "on_course_page",
    "refusal",
    "text",
]
