"""The list of a student's courses (student_courses.html): its groups and tabs, what a line says,
and the course that is open beside it.

What is open and what is locked is `test_student_unlock`, what a course's own page says
`test_course_detail` and `test_course_sections`. Here the two are held together: the list offers
what the page offers, and no more.

A made-up plan (`student_planner_support`). The student passed SP101 and SP102, is taking SP201,
SP202 and SP203, and the running term is the term that is planned."""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup, Tag
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.services import course_sections
from core.services import student_course_list as course_list
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

pytestmark = pytest.mark.django_db
LANGUAGES = pytest.mark.parametrize("language", ["en", "ar"])


@pytest.fixture(autouse=True)
def _switches(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)


@pytest.fixture
def world():
    return sp.build_world()


def read(part: Tag | None) -> str:
    return " ".join(part.get_text(" ").split()) if part is not None else ""


def page(language: str = "en", **query: str) -> BeautifulSoup:
    client = sp.student_client(headers={"accept-language": language})
    response = client.get(reverse("student_courses"), query)
    assert response.status_code == 200
    return BeautifulSoup(response.content.decode(), "html.parser")


def rows(part: BeautifulSoup | Tag) -> dict[str, Tag]:
    return {row["data-code"]: row for row in part.select(".cl-row")}


def offered(part: BeautifulSoup | Tag) -> set[str]:
    """The courses with a button that adds them to a timetable."""
    return {code for code, row in rows(part).items() if row.select_one('button[type="submit"]')}


def test_the_list_offers_to_add_a_course_exactly_where_its_own_page_does(world):
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 30, 30)
    sp.seats(world.sections["SP211", "M2"], 30, 30)
    listed = page()
    in_the_list = offered(listed)
    client = sp.student_client()
    on_its_page = set()
    for code in rows(listed):
        address = reverse("student_course_detail_page", args=[code])
        course = BeautifulSoup(client.get(address).content.decode(), "html.parser")
        if course.select_one("form.cd-actions"):
            on_its_page.add(code)
    assert in_the_list == on_its_page
    # Both kinds are there, or the comparison says nothing: SP211 is full and can be planned for
    # the day a seat is free, SP213 has no section, SP301 waits for a course being taken.
    assert {"SP211", "SP212"} <= in_the_list and not in_the_list & {"SP213", "SP301", "SP302"}
    form = rows(listed)["SP211"].select_one("button").find_parent("form") or listed.find(
        id=rows(listed)["SP211"].select_one("button")["form"]
    )
    button = rows(listed)["SP211"].select_one("button")
    target = reverse("student_course_to_planner", args=["SP211"])
    assert (button.get("formaction") or form["action"]) == target and form["method"] == "post"


@LANGUAGES
def test_a_line_says_what_stands_between_the_student_and_the_course(world, language):
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 30, 30)
    sp.seats(world.sections["SP211", "M2"], 30, 30)
    said = {code: read(row.select_one(".cl-said")) for code, row in rows(page(language)).items()}
    words = {
        "en": {
            "SP211": "2 sections, full",
            "SP212": "1 section",
            "SP213": "No section this term",
            "SP301": "After you pass SP201",
            "SP302": "Needs SP211",
        },
        "ar": {
            "SP211": "شعبتان، ممتلئة",
            "SP212": "شعبة واحدة",
            "SP213": "لا شعبة هذا الفصل",
            "SP301": "بعد اجتياز SP201",
            "SP302": "يلزمه SP211",
        },
    }[language]
    assert {code: said[code] for code in words} == words


def test_the_tabs_count_the_rows_of_the_plan_and_every_course_stands_once(world):
    # One elective of the plan, and two courses a student can take for it.
    sp.name_elective("SP471")
    sp.name_elective("SP472")
    listed = page()
    counts = {
        tab["data-show"]: int(read(tab.select_one(".ux-tab-count")))
        for tab in listed.select('[role="tab"][data-show]')
    }
    groups = {
        group["id"].removeprefix("courses-"): int(read(group.select_one(".cl-head .n")))
        for group in listed.select(".cl-group")
    }
    left = sum(n for place, n in groups.items() if place not in ("studying", "passed"))
    assert counts == {
        "take": left,
        "studying": groups["studying"],
        "passed": groups["passed"],
        "all": left + groups["studying"] + groups["passed"],
    }
    assert counts["studying"] == 3 and counts["passed"] == 2
    codes = [row["data-code"] for row in listed.select(".cl-row")]
    assert len(codes) == len(set(codes)) and {"SP471", "SP472"} <= set(codes)
    assert groups["electives"] == 1


@pytest.mark.parametrize(
    ("asked", "tab", "opened"),
    [
        ("SP302", "take", "SP302"),
        ("sp302", "take", "SP302"),
        ("SP201", "studying", "SP201"),
        ("SP101", "passed", "SP101"),
        # Not in the list, or nothing that is asked for: the first one.
        ("ZZ999", "take", ""),
        ("", "take", ""),
        ("<script>", "take", ""),
    ],
)
def test_the_course_that_is_asked_for_stands_beside_the_list(world, asked, tab, opened):
    listed = page(course=asked)
    (chosen,) = listed.select(".cl-row.selected")
    assert chosen["data-code"] == (opened or next(iter(rows(listed))))
    assert listed.select_one("#clList")["data-show"] == tab
    (active,) = listed.select('[role="tab"][aria-selected="true"]')
    assert active["data-show"] == tab
    # The panel has that course, as its own page tells it.
    title = listed.select_one("#clFacts #cdHeading")
    assert read(title.select_one(".cd-code")) == chosen["data-code"]
    address = reverse("student_course_detail_page", args=[chosen["data-code"]])
    own = BeautifulSoup(sp.student_client().get(address).content.decode(), "html.parser")
    assert read(own.select_one("#cdSections")) == read(listed.select_one("#clFacts #cdSections"))
    assert read(own.select_one(".cd-more")) == read(listed.select_one("#clFacts .cd-more"))


def test_the_course_beside_the_list_is_not_read_a_second_time(world, monkeypatch):
    times = []
    held_week = course_sections.held_week
    monkeypatch.setattr(
        course_sections, "held_week", lambda *who: times.append(who) or held_week(*who)
    )
    first = page().select_one("#clFacts #cdHeading .cd-code")
    assert read(first) in {"SP211", "SP212", "SP213"} and len(times) == 1
    # A locked course is not among those the list looks at: it is read for itself.
    page(course="SP302")
    assert len(times) == 3


def test_the_list_stands_when_the_course_beside_it_cannot_be_told(world, monkeypatch, caplog):
    def broken(*_args, **_more):
        raise RuntimeError("facts failed")

    monkeypatch.setattr("core.student_auth_views.facts_of", broken)
    listed = page(course="SP302")
    assert "SP302" in rows(listed) and not listed.select("#cdFacts")
    assert listed.select_one("#clSide").has_attr("hidden") and not listed.select(".selected")
    assert "facts failed" in caplog.text


def test_many_courses_are_read_with_the_queries_of_a_few(world):
    def queries() -> int:
        client = sp.student_client()
        client.get(reverse("student_courses"))
        with CaptureQueriesContext(
            connection,
        ) as captured:
            client.get(reverse("student_courses"))
        return len(captured)

    few = queries()
    for number in range(40):
        sp.add_course(f"SP8{number:02}", name=f"MORE {number}")
        sp.add_section(f"SP8{number:02}", "M1", (("THU", "08:00", "09:00"),))
    assert len(rows(page())) >= 40
    assert queries() <= few + 2, "the list asks the database for each course by itself"


@LANGUAGES
def test_an_empty_group_says_so(world, language):
    from core.models import StudentCourse

    StudentCourse.objects.filter(student_id=sp.SID).delete()
    listed = page(language)
    for place, key in (("studying", "studying_none"), ("passed", "no_record")):
        part = listed.select_one(f"#courses-{place}")
        assert not rows(part)
        assert course_list.WORDS[key][language == "ar"] in read(part)
