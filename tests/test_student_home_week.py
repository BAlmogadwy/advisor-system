"""The timetables on a student's home page: the week of each, its days, and its courses.

static/js/plan-week.js draws the week from what the page gives it (tests/test_plan_week_browser.py
measures the drawing). The days say the same in words: a phone shows one at a time, and nothing is
lost to a reader without the script.
"""

from __future__ import annotations

import json
import re

import pytest
from bs4 import BeautifulSoup
from django.urls import reverse

from core.models import TermSection, TermSectionMeeting
from core.services.readable_names import course_name
from core.services.student_home_week import HUES, home_week
from tests import student_planner_support as sp

ARABIC = "ar"


def _row(code: str, day: str = "", start: str = "", end: str = "", **more: object) -> dict:
    return {
        "course_code": code,
        "course_name": f"{code} NAME",
        "section": "M1",
        "day": day,
        "start_time": start,
        "end_time": end,
        **more,
    }


def _week(rows: list[dict], *, hues: dict[str, int] | None = None, language: str = "en") -> dict:
    return home_week(rows, key="week", hues={} if hues is None else hues, language=language)


# ── what the page is given ───────────────────────────────────────────────


def test_the_classes_run_through_the_week_and_a_course_without_a_time_stands_apart():
    view = _week(
        [
            _row("B", "THU", "09:00", "10:15"),
            _row("A", "MON", "13:00", "14:15"),
            _row("A", "MON", "08:00", "09:15"),
            _row("X", "SOMEDAY", "07:00", "08:00"),
            _row("C", "SUN", "10:00", "11:15"),
            _row("Z"),
            _row("Y", "Sunday", "11:00", "12:15"),
            _row("W", "TUE"),
        ]
    )
    assert [(c["day"], c["start"], c["code"]) for c in view["week"]["classes"]] == [
        ("SUN", "10:00", "C"),
        ("SUN", "11:00", "Y"),
        ("MON", "08:00", "A"),
        ("MON", "13:00", "A"),
        ("THU", "09:00", "B"),
        # A day nobody can read is not lost: it is last, and the list shows it.
        ("SOM", "07:00", "X"),
    ]
    assert [row["course_code"] for row in view["unscheduled"]] == ["Z", "W"]


def test_a_course_is_listed_once_with_its_classes_and_a_second_section_apart():
    view = _week(
        [
            _row("A", "WED", "09:00", "10:15", room="B12", instructor="ONE TEACHER"),
            _row("A", "MON", "09:00", "10:15", room="B12", instructor=None),
            _row("A", "THU", "09:00", "10:15", room="B12", instructor="ANOTHER"),
            _row("A", "THU", "13:00", "14:15", room="B12", instructor="ONE TEACHER"),
            _row("A", "TUE", "13:00", "14:40", section="L1", room=None, instructor=None),
            _row("B", "SUN", "18:00", "19:40", online=True, course_name=None),
        ]
    )
    assert [
        (c["code"], c["section"], c["teachers"], [(m["day"], m["room"]) for m in c["classes"]])
        for c in view["courses"]
    ] == [
        ("B", "M1", [], [("Sunday", "")]),
        (
            "A",
            "M1",
            # Every teacher of its classes, each named once.
            ["ONE TEACHER", "ANOTHER"],
            [("Monday", "B12"), ("Wednesday", "B12"), ("Thursday", "B12"), ("Thursday", "B12")],
        ),
        ("A", "L1", [], [("Tuesday", "")]),
    ]
    # Two sections of a course are one course, and one colour.
    assert view["course_count"] == "2 courses"
    assert {(c["code"], c["hue"]) for c in view["courses"]} == {("B", 1), ("A", 2)}
    assert [(c["code"], c["online"], c["name"]) for c in view["week"]["classes"]][0] == (
        "B",
        True,
        "",
    )
    assert _week([_row("A", "MON", "09:00", "10:15")])["course_count"] == "1 course"


def test_two_courses_of_one_code_are_two_courses():
    view = _week(
        [
            _row("A", "MON", "09:00", "10:15", course_name="ONE"),
            _row("A", "TUE", "09:00", "10:15", course_name="ANOTHER"),
        ]
    )
    assert [c["name"] for c in view["courses"]] == ["One", "Another"]
    assert view["course_count"] == "2 courses"


def test_a_course_has_one_colour_in_all_the_timetables_of_the_page():
    hues: dict[str, int] = {}

    def colours(*codes: str) -> list[int]:
        rows = [_row(code, "MON", f"{8 + i:02d}:00", "20:00") for i, code in enumerate(codes)]
        return [c["hue"] for c in _week(rows, hues=hues)["week"]["classes"]]

    assert colours("A", "B") == [1, 2]
    assert colours("C", "B", "A") == [3, 2, 1]
    # There are ten; an eleventh course shares the first.
    assert colours(*"DEFGHIJK") == [4, 5, 6, 7, 8, 9, HUES, 1]


def test_the_days_and_the_count_are_in_the_language_of_the_page():
    rows = [_row(code, "SUN", "09:00", "10:15") for code in "ABC"]
    view = _week(rows, language=ARABIC)
    assert {m["day"] for c in view["courses"] for m in c["classes"]} == {"الأحد"}
    assert view["course_count"] == "3 مقررات"
    # The drawing reads the day's code and says it itself.
    assert {c["day"] for c in view["week"]["classes"]} == {"SUN"}


@pytest.mark.parametrize(
    ("language", "names", "said"),
    [
        (
            "en",
            ["Sun", "Mon", "Tue", "Wed", "Thu"],
            ["3 classes", "2 classes", "1 class", "Free", "Free"],
        ),
        (
            ARABIC,
            ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس"],
            ["3 محاضرات", "محاضرتان", "محاضرة", "فارغ", "فارغ"],
        ),
    ],
)
def test_each_working_day_says_how_many_classes_it_has(language, names, said):
    rows = [
        _row(code, "SUN", f"{hour}:00", f"{hour}:50")
        for code, hour in (("A", "12"), ("B", "09"), ("C", "10"))
    ]
    rows += [_row("A", "MON", "09:00", "10:15"), _row("B", "MON", "11:00", "12:15")]
    rows += [_row("A", "TUE", "09:00", "10:15")]
    days = _week(rows, language=language)["days"]
    assert [day["short"] for day in days] == names
    assert [f"{day['number']} {day['word']}".strip() for day in days] == said
    # A day has its classes in the order of their hours.
    assert [item["code"] for item in days[0]["classes"]] == ["B", "C", "A"]


def test_a_class_on_another_day_has_its_day_too():
    days = _week([_row("A", "SAT", "09:00", "10:15"), _row("B", "SUN", "09:00", "10:15")])["days"]
    assert [day["day"] for day in days] == ["SUN", "MON", "TUE", "WED", "THU", "SAT"]
    assert [item["code"] for item in days[-1]["classes"]] == ["A"]


# ── the page ─────────────────────────────────────────────────────────────


@pytest.fixture
def world(db):
    return sp.build_world()


def _page(language: str = "en") -> BeautifulSoup:
    response = sp.student_client().get(
        reverse("student_home"), headers={"accept-language": language}
    )
    assert response.status_code == 200
    return BeautifulSoup(response.content.decode(), "html.parser")


def _words(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ")).strip()


def test_the_page_gives_the_drawing_each_class_and_says_it_in_words_too(world):
    page = _page()
    host = page.select_one("[data-week]")
    # Nothing is seen of the drawing until it is there.
    assert host.has_attr("hidden") and not host.contents
    classes = json.loads(page.find(id=host["data-week"]).string)
    assert [(c["code"], c["day"], c["start"], c["end"], c["online"]) for c in classes] == [
        ("SP201", "SUN", "09:00", "10:15", False),
        ("SP202", "MON", "09:00", "10:15", False),
        ("SP201", "TUE", "09:00", "10:15", False),
        ("SP202", "WED", "09:00", "10:15", False),
        ("SP203", "THU", "19:00", "20:40", True),
    ]
    # The university names the sections in Arabic; a page in English has the names of the plan.
    name = {code: course_name(english) for code, (english, *_rest) in sp.COURSES.items()}
    assert [_words(day) for day in page.select(".wk-day")] == [
        f"Sunday 09:00 10:15 SP201 M1 {name['SP201']} ROOM-77",
        f"Monday 09:00 10:15 SP202 M1 {name['SP202']} ROOM-77",
        f"Tuesday 09:00 10:15 SP201 M1 {name['SP201']} ROOM-77",
        f"Wednesday 09:00 10:15 SP202 M1 {name['SP202']} ROOM-77",
        # Online is said in place of the room, whatever the portal wrote as one.
        f"Thursday 19:00 20:40 SP203 M1 {name['SP203']} Online",
    ]
    assert [_words(item) for item in page.select(".hm-courses li")] == [
        f"{code} M1 {name[code]} TEACHER NAME" for code in ("SP201", "SP202", "SP203")
    ]
    # The colour beside a course is the one it has in the week.
    hues = {c["code"]: str(c["hue"]) for c in classes}
    assert [i["data-hue"] for i in page.select(".hm-courses .wk-sw")] == list(hues.values())


def test_in_arabic_the_words_are_arabic_and_codes_and_times_keep_their_order(world):
    page = _page(ARABIC)
    assert page.html["dir"] == "rtl"
    assert _words(page.select_one(".hm-courses h2")) == "مقرراتك المسجّلة"
    evening = page.select(".wk-day")[-1]
    assert _words(evening) == "الخميس 19:00 20:40 SP203 M1 مهارات الاتصال عن بُعد"
    assert [bdi.string for bdi in evening.select("bdi[dir=ltr]")] == ["SP203", "M1"]
    assert evening.select_one(".wk-dt")["dir"] == "ltr"


def test_a_section_two_teachers_share_names_both(world):
    TermSectionMeeting.objects.filter(term_section=world.sections["SP201", "M1"], day="TUE").update(
        instructor="ANOTHER"
    )
    first = _page().select_one(".hm-courses li")
    assert [_words(teacher) for teacher in first.select("small")] == ["TEACHER NAME", "ANOTHER"]


def test_a_class_without_a_room_or_a_teacher_has_none_invented(world):
    TermSectionMeeting.objects.filter(term_section=world.sections["SP201", "M1"]).update(
        room="", instructor=""
    )
    TermSection.objects.filter(course_key="SP201").update(course_name="")
    page = _page()
    assert _words(page.select_one(".wk-day")) == "Sunday 09:00 10:15 SP201 M1 —"
    assert _words(page.select_one(".hm-courses li")) == "SP201 M1"
    assert not page.select(".hm bdi:empty")


def test_a_timetable_with_no_time_on_file_has_no_empty_week(world):
    TermSectionMeeting.objects.all().delete()
    page = _page()
    assert not page.select("[data-week], .wk-days, .hm-courses")
    assert [_words(li) for li in page.select(".hm-untimed li")] == [
        "SP201 M1",
        "SP202 M1",
        "SP203 M1",
    ]
