"""The staff planner is told which classes are online: the week draws those apart, and they make no
day on campus.

The evidence is the building the timetable gives a class (core/services/student_plan.py). It is
never guessed from the hour: a class on campus can be held in the evening too.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import TermSectionMeeting
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.student_plan import is_online
from tests import student_planner_support as sp

pytestmark = pytest.mark.django_db

EVENING = ("THU", "19:00")


@pytest.fixture
def ask():
    """The world of the student planner, with one evening class more: that one is on campus."""
    world = sp.build_world()
    sp.add_section("SP213", "M1", (("SUN", "19:00", "20:40"),))
    ensure_role_groups()
    user = User.objects.create(username="online-classes")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)

    def post(path: str, **body: object) -> dict:
        response = client.post(
            f"/ops/planner/{path}/",
            data={
                "student_id": str(sp.SID),
                "academic_year": sp.YEAR,
                "term": sp.TERM,
                "eligibility_mode": "relaxed",
                "program_sections_only": True,
                **body,
            },
            content_type="application/json",
        )
        assert response.status_code == 200, response.content
        return response.json()

    post.world = world
    return post


def _said(rows: list[dict]) -> dict[tuple[str, str], bool]:
    return {(row["day"], row["start_time"]): row["online"] for row in rows}


@pytest.mark.parametrize(
    ("building", "online"),
    [("أونلاين", True), ("  أونلاين ", True), ("B1", False), ("", False), (None, False)],
)
def test_the_building_says_whether_a_class_is_online(building, online):
    assert is_online(building) is online


def test_the_registered_classes_say_it(ask):
    rows = ask("context")["baseline"]
    assert len(rows) == 5
    said = _said(rows)
    assert said.pop(EVENING) is True
    assert set(said.values()) == {False}


def test_the_sections_a_course_could_have_say_it(ask):
    sections = ask("sections-catalog", course_codes=["SP203", "SP213"])["sections"]
    said = {s["course_key"]: _said(s["meetings"]) for s in sections}
    assert said == {"SP203": {EVENING: True}, "SP213": {("SUN", "19:00"): False}}


def test_the_classes_of_a_built_timetable_say_it_one_by_one(ask):
    # Half of the online course is held on campus, and the days are written in full.
    TermSectionMeeting.objects.filter(day=EVENING[0]).update(day="Thursday")
    TermSectionMeeting.objects.create(
        term_section=ask.world.sections["SP203", "M1"],
        day="Wednesday",
        start_time="17:00",
        end_time="18:15",
        building="B1",
    )
    reply = ask(
        "build",
        mode="ignore",
        swap=False,
        allow_full_sections=False,
        max_credits=18,
        shortlist=[
            {
                "course_code": code,
                "credits": 2,
                "priority": "Med",
                "score": 50,
                "status": "Eligible",
                "missing_prerequisites": [],
                "must_take": True,
            }
            for code in ("SP203", "SP213")
        ],
    )
    assert reply["options"], reply
    for option in reply["options"]:
        said = {
            m["course_key"]: {row["start_time"]: row["online"] for row in m["meetings"]}
            for m in option["mappings"]
        }
        assert said == {"SP203": {"17:00": False, "19:00": True}, "SP213": {"19:00": False}}
