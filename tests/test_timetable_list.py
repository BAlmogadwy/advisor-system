"""The list of saved timetables: what the timetable workspace shows while none is open.

* TL1: what a row says of its timetable, and since when it stands so;
* TL2: the terms, the tabs and the words that narrow it;
* TL3: the page is the list until the address names a timetable;
* TL4: with the roles on, whose timetables are in it, and what their rows say;
* TL5: a blank timetable can be made without saying for whom it is.
"""

from __future__ import annotations

import json
from datetime import timedelta
from html import unescape

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from core.models import (
    ProgrammeRequirement,
    ScenarioSectionBudget,
    ScenarioStudentMap,
    SectionPlacement,
    TimetableScenario,
)
from core.services import timetable_list
from tests.access_kit import keep_superuser, lesson, person, programme, role, timetable

pytestmark = pytest.mark.django_db
PAGE = "/timetable-workspace/"


def _client(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _list(asked: dict[str, str] | None = None) -> dict:
    return timetable_list.page(timetable_list.every_timetable(), asked or {})


def _names(listed: dict) -> list[str]:
    return [row["name"] for group in listed["groups"] for row in group["rows"]]


def _saved(scenario: TimetableScenario, days_ago: int) -> None:
    when = timezone.now() - timedelta(days=days_ago)
    TimetableScenario.objects.filter(pk=scenario.pk).update(updated_at=when)
    SectionPlacement.objects.filter(board__scenario=scenario).update(updated_at=when)


def test_a_row_says_what_its_timetable_holds():
    scenario = timetable("One", ["CS"])
    board = scenario.boards.get()
    for course, planned in (("CS111", 3), ("CS112", 1), ("CS900", 0)):
        ScenarioSectionBudget.objects.create(
            scenario=scenario, course_key=course, course_code=course, planned_sections=planned
        )
    first = lesson(scenario, "CS111", "M1")
    lesson(scenario, "CS111", "M2")
    # A second class of one section: still two sections of CS111, and two classes without a room.
    SectionPlacement.objects.filter(board=board).update(room="B1")
    for day, room in (("TUE", "UNASSIGNED"), ("WED", " ")):
        SectionPlacement.objects.create(
            board=board,
            term_section=first.term_section,
            day=day,
            start_time="10:30",
            end_time="11:45",
            room=room,
        )
    # An online course needs none.
    ProgrammeRequirement.objects.create(program="CS", course_code="CS900", is_online=True)
    online = lesson(scenario, "CS900", "M1")
    type(online.term_section).objects.filter(pk=online.term_section_id).update(course_code="CS900")
    SectionPlacement.objects.filter(pk=online.pk).update(room="UNASSIGNED")
    for student in (1, 2):
        ScenarioStudentMap.objects.create(scenario=scenario, student_id=student, primary_term=2)

    (row,) = _list()["groups"][0]["rows"]
    said = {name: row[name] for name in ("placed", "required", "no_room", "students", "gender")}
    # Of CS111 one section is left and of CS112 one; of the online one there is one too many.
    assert said == {"placed": 3, "required": 5, "no_room": 2, "students": 2, "gender": "M"}


def test_a_moved_class_is_a_change_of_its_timetable():
    older, newer = timetable("Older", ["CS"]), timetable("Newer", ["CS"])
    placed = lesson(older)
    lesson(older, "CS999")
    _saved(older, 5)
    _saved(newer, 3)
    assert _names(_list()) == ["Newer", "Older"]
    moved = timezone.now() - timedelta(days=1)
    SectionPlacement.objects.filter(pk=placed.pk).update(updated_at=moved)
    listed = _list()
    assert _names(listed) == ["Older", "Newer"]
    assert listed["groups"][0]["rows"][0]["saved"] == moved
    # A new name is a change too, later than the class that moved.
    renamed = timezone.now()
    TimetableScenario.objects.filter(pk=older.pk).update(updated_at=renamed)
    assert _list()["groups"][0]["rows"][0]["saved"] == renamed


def test_a_timetable_of_every_programme_is_said_to_be():
    for program in ("CS", "IS"):
        ProgrammeRequirement.objects.create(program=program, course_code="CS111")
    timetable("Whole", ["IS", "CS"])
    timetable("Part", ["CS"])
    rows = {row["name"]: row["every_programme"] for row in _list()["groups"][0]["rows"]}
    assert rows == {"Whole": True, "Part": False}


def test_a_term_that_is_no_number_stands_last():
    for name, term in (("Summer", "summer"), ("First", "1")):
        TimetableScenario.objects.create(name=name, academic_year="1448", term=term)
    assert _names(_list()) == ["First", "Summer"]


def test_the_list_goes_by_term_and_a_tab_a_term_and_words_narrow_it():
    User.objects.create_user(username="planner", first_name="Huda", last_name="Salem")
    for name, year, term, status, programs, by in (
        ("Men", "1448", "2", "draft", ["CS", "IS"], "planner"),
        ("Women", "1448", "2", "published", ["CS"], "someone"),
        ("Last year", "1447", "2", "published", ["AI"], "planner"),
        ("Before", "1448", "1", "draft", ["AI"], ""),
    ):
        TimetableScenario.objects.create(
            name=name,
            academic_year=year,
            term=term,
            status=status,
            programs=programs,
            created_by=by,
        )
    listed = _list()
    assert [(group["year"], group["term"]) for group in listed["groups"]] == [
        (1448, 2),
        (1448, 1),
        (1447, 2),
    ]
    assert [(tab["key"], tab["count"], tab["current"]) for tab in listed["tabs"]] == [
        ("all", 4, True),
        ("draft", 2, False),
        ("published", 2, False),
    ]
    # The name, a programme, and the person who made it under their own name.
    assert _names(_list({"q": "  huda "})) == ["Men", "Last year"]
    assert _names(_list({"q": "someone"})) == ["Women"]
    assert _names(_list({"q": "ai"})) == ["Before", "Last year"]
    assert _names(_list({"q": "wom cs"})) == ["Women"]
    assert _names(_list({"term": "1447-2"})) == ["Last year"]
    narrowed = _list({"state": "published", "term": "1448-2", "q": "cs"})
    assert _names(narrowed) == ["Women"]
    # A tab keeps the term and the words, and counts what it would show.
    assert [(tab["query"], tab["count"]) for tab in narrowed["tabs"]] == [
        ("term=1448-2&q=cs", 2),
        ("state=draft&term=1448-2&q=cs", 1),
        ("state=published&term=1448-2&q=cs", 1),
    ]
    # What the address says and the list does not know is left aside.
    assert _names(_list({"state": "gone", "term": "1400-9"})) == _names(listed)


def test_the_page_is_the_list_until_the_address_names_a_timetable():
    client = _client(keep_superuser())
    empty = client.get(PAGE).content.decode()
    assert 'id="twListEmpty"' in empty and 'data-tw="list"' in empty
    scenario = timetable("Mine", ["CS"])
    TimetableScenario.objects.update(academic_year="1451", term="2")
    page = client.get(PAGE, {"term": "1451-2"})
    html = page.content.decode()
    assert f'href="?scenario={scenario.id}"' in html
    assert 'id="twListEmpty"' not in html
    # New and the electives begin with the term that is looked at.
    assert (page.context["default_year"], page.context["default_term"]) == ("1451", "2")
    assert 'id="twListNone"' in client.get(PAGE, {"q": "nothing like it"}).content.decode()
    opened = client.get(PAGE, {"scenario": scenario.id})
    html = opened.content.decode()
    assert opened.context["timetables"] is None
    assert 'data-tw="open"' in html and 'id="twList"' not in html


def _rows(page) -> dict[str, dict]:
    listed = page.context["timetables"]
    return {row["name"]: row for group in listed["groups"] for row in group["rows"]}


def test_with_the_roles_on_the_list_holds_what_the_person_may_open(settings):
    settings.ACCESS_ROLES_ENABLED = True
    for name, programs in (("Ours", ["DS"]), ("Shared", ["AI", "DS"]), ("Theirs", ["IS"])):
        made = timetable(name, programs)
        made.created_by = "the-superuser"
        made.save()
        lesson(made)
    page = _client(person("head-ds", role("head", programme("DS")))).get(PAGE)
    rows = _rows(page)
    assert set(rows) == {"Ours", "Shared"}
    assert rows["Ours"]["can_edit"] is True and rows["Ours"]["placed"] == 1
    # One covered only partly has its name and its own page, and none of its figures.
    part = rows["Shared"]
    assert part["part_url"] and part["can_edit"] is False
    assert not {"placed", "students", "no_room", "saved"} & set(part)
    html = unescape(page.content.decode())
    assert f'href="{part["part_url"]}"' in html
    assert "View only" in html and "Theirs" not in html


@pytest.mark.parametrize("roles_on", [False, True])
def test_a_blank_timetable_does_not_have_to_say_for_whom_it_is(settings, roles_on):
    settings.ACCESS_ROLES_ENABLED = roles_on
    made = _client(keep_superuser()).post(
        "/ops/tw/scenarios/create/",
        json.dumps({"academic_year": "1448", "term": "2", "name": "Blank"}),
        content_type="application/json",
    )
    assert made.status_code == 201, made.content
    scenario = TimetableScenario.objects.get()
    assert (scenario.name, scenario.gender, scenario.programs) == ("Blank", "", [])
