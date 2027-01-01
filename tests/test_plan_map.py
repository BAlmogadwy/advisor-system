"""The map of a student's plan (services/plan_map.py and student_plan_map.html).

It has the courses of the list in the states of the list: what one page calls open is not locked on
the other. How it is drawn is tests/test_plan_map_browser.py.

A made-up plan (`student_planner_support`)."""

from __future__ import annotations

import json

import pytest
from bs4 import BeautifulSoup
from django.urls import reverse

from core.models import Prerequisite
from core.services import student_home_cards
from core.services.mapped_electives import name_electives
from core.services.plan_map import STATES, map_of, states
from core.services.real_sections import Term
from core.services.student_course_list import course_list
from core.services.student_unlock import build_unlock_report
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

LANGUAGES = pytest.mark.parametrize("language", ["en", "ar"])


def _report(*electives: tuple[str, bool]) -> dict:
    return {
        "graph": {"statusOf": {"X1": "open", "C1": "passed"}},
        "elective_slots": [
            {
                "code": "X1",
                "electives": [{"status": one, "can_register": can} for one, can in electives],
            }
        ],
    }


@pytest.mark.parametrize(
    ("electives", "state"),
    [
        ((), "open"),
        ((("open", True), ("locked", False)), "open"),
        ((("locked", False), ("locked", False)), "locked"),
        ((("locked", False), ("studying", False)), "studying"),
    ],
)
def test_an_elective_has_the_state_of_the_courses_it_can_be(electives, state):
    assert states(_report(*electives)) == {"X1": state, "C1": "passed"}


@pytest.fixture
def report(db, settings, monkeypatch):
    """One elective of the plan is not chosen yet, and the course it can be waits for another."""
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)
    sp.build_world()
    sp.name_elective("SP472", needs="SP302")
    return name_electives(build_unlock_report(sp.SID, 1448, 1), sp.SID, 1448, 1, arabic=False)


def test_the_map_counts_what_the_list_counts(report):
    made = map_of(report)
    assert made is not None
    listed = course_list(report, student_id=sp.SID, term=Term(1448, 1), language="en")
    counts = {tab.place: tab.count for tab in listed.tabs}
    assert made["counts"]["passed"] == counts["passed"]
    assert made["counts"]["studying"] == counts["studying"]
    assert made["counts"]["open"] + made["counts"]["locked"] == counts["take"]
    assert sum(made["counts"].values()) == len(made["drawn"]["extraNodes"])


def test_the_small_map_of_the_home_page_has_the_same_states(report):
    made = map_of(report)
    assert made is not None and made["drawn"]["statusOf"]["SPE1"] == "locked"
    small = [state for term in student_home_cards.plan_glance(report) for state in term["states"]]
    assert {state: small.count(state) for state in STATES} == made["counts"]
    for term in student_home_cards.plan_glance(report):
        assert term["states"] == sorted(term["states"], key=STATES.index), "done first"


def _page(language: str = "en", **query: str) -> tuple[BeautifulSoup, dict]:
    client = sp.student_client(headers={"accept-language": language})
    response = client.get(reverse("student_plan_map"), query)
    assert response.status_code == 200
    page = BeautifulSoup(response.content.decode(), "html.parser")
    data = page.select_one("#scGraphData")
    return page, json.loads(data.string) if data else {}


@LANGUAGES
def test_the_page_has_every_course_with_its_name_hours_and_state(report, language):
    page, drawn = _page(language)
    assert set(drawn["statusOf"]) == set(drawn["termOf"]) == set(drawn["extraNodes"])
    assert drawn["statusOf"]["SP201"] == "studying"
    assert drawn["hoursOf"]["SP211"] > 0
    # Written to be read, and never in capitals.
    names = [name for name in drawn["nameOf"].values() if len(name) > 4 and name.isascii()]
    assert names and not [name for name in names if name == name.upper()]
    legend = [" ".join(one.get_text(" ").split()) for one in page.select(".pg-legend > span")]
    assert len(legend) == len(STATES)
    for state, said in zip(STATES, legend, strict=True):
        assert said.endswith(f" {list(drawn['statusOf'].values()).count(state)}"), said


def test_a_plan_without_requirements_says_so_and_loads_no_map(report):
    Prerequisite.objects.filter(program=sp.PROGRAM).delete()
    page, drawn = _page()
    assert not drawn
    assert page.select_one("#scGraph") is None
    assert "no prerequisites on record" in page.select_one("main").get_text()
    assert "prereq-graph.js" not in str(page)
    # The list is one press away, as it is from the map.
    assert page.select_one(f'.view-seg a[href="{reverse("student_courses")}"]')
