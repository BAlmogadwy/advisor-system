"""The timetables of the student's chat: what the tool says of their classes, and the card.

The tool builds them over real rows (tests/student_planner_support.py describes the plan) and the
answer keeps what the card may know. ``tests/frontend/advisor-timetable.test.cjs`` then gives those
answers to ``static/js/page-student-advisor.js`` in jsdom: a field renamed on one side fails here.
"""

from __future__ import annotations

import json

import pytest

from core.models import TermSectionMeeting
from core.services.advisor_presentations import timetable_presentation_from_tool_results
from core.services.rbac import ROLE_STUDENT
from core.services.virtual_advisor_capabilities import _exec_build_timetable_proposal
from tests import student_planner_support as sp
from tests.test_student_planner_frontend import _run

pytestmark = pytest.mark.django_db


@pytest.fixture
def cards() -> dict[str, dict]:
    """The answers for a student whose online course also meets on campus, in the afternoon."""
    world = sp.build_world()
    TermSectionMeeting.objects.create(
        term_section=world.sections["SP203", "M1"],
        day="WED",
        start_time="17:00",
        end_time="18:15",
        building="B1",
    )
    scope = {"role": ROLE_STUDENT, "student_id": sp.SID}
    term = {"academic_year": sp.YEAR, "term": sp.TERM}
    built = {}
    for name, mode in (("around", "around_current"), ("scratch", "from_scratch")):
        result = _exec_build_timetable_proposal({"mode": mode}, scope, term)
        assert result["ok"] and result["alternatives"], result
        built[name] = timetable_presentation_from_tool_results([result])
    return built


def test_each_class_says_whether_it_is_online(cards):
    kept = {row["course_code"]: row for row in cards["around"]["baseline_sections"]}
    assert set(kept["SP203"]["meetings"]) == {"WED 17:00-18:15", "THU 19:00-20:40"}
    assert {code: row["online_meetings"] for code, row in kept.items()} == {
        "SP201": [],
        "SP202": [],
        "SP203": ["THU 19:00-20:40"],
    }
    for option in cards["scratch"]["alternatives"]:
        said = {(m["course_code"], m["day"]) for m in option["meetings"] if m["online"]}
        assert said == {("SP203", "THU")}


def test_an_online_class_is_not_a_day_on_campus(cards):
    options = cards["scratch"]["alternatives"] + cards["around"]["alternatives"]
    assert len(options) >= 4
    for option in options:
        assert "WED" in option["days"] and "THU" not in option["days"]
        assert option["days_on_campus"] == len(option["days"])
        assert option["latest_end"] == "18:15"


def test_the_card_draws_the_answers_of_the_tool(cards, tmp_path):
    data = tmp_path / "cards.json"
    data.write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
    _run("tests/frontend/advisor-timetable.test.cjs", {"SA_CARDS": str(data)})
