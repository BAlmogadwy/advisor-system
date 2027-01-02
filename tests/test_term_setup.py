"""The guided page "Term setup": what its steps show, and who may ask.

- Its sections are the ones Generate makes for the same department and side, row by row.
- Of an elective it says how many students need it in this term, how many of them can take each
  course that fits it, and how many have none of the courses on its list.
- A list that somebody is still choosing counts as the saved one would, for a later version of
  the plan too, and nothing is stored.
- A course has the limit its programmes saved, or the one that holds without it: that of the
  elective it fills, or the rule.
- Everybody is offered their own programmes and sides only, and told what they may change.

The department is in ``tests/term_setup_support.py``: AI, and AI2, a later version of it.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from core.authz import _rate_buckets
from core.models import (
    Course,
    Department,
    ElectiveMappingScope,
    Programme,
    ProgrammeRequirement,
    SectionLimit,
    Student,
    TermElective,
)
from core.services import term_setup
from core.services.academic_settings import save_defaults
from core.services.elective_validation import ElectiveMappingError, ElectiveSelection
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ensure_role_groups
from core.services.reporting import clear_aggregate_cache
from core.services.timetable_generate import generate_workspace_scenario
from tests.access_kit import college, department, person, role
from tests.electives_support import save_electives, version_now
from tests.section_limits_support import save_limit
from tests.term_setup_support import (
    LATER,
    MEN,
    TERM,
    WOMEN,
    YEAR,
    build,
    in_plan,
    on_the_list,
    passed,
    with_plans,
)
from tests.test_section_planning_sizing import _recommend_each, _students

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_state():
    _rate_buckets.clear()
    clear_aggregate_cache()
    yield
    _rate_buckets.clear()
    clear_aggregate_cache()


@pytest.fixture(autouse=True)
def _a_department(monkeypatch: pytest.MonkeyPatch) -> None:
    build(monkeypatch)


def _rows(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"placeholder_code": slot, "course_code": code} for slot, code in pairs]


def _numbers(side: str = "M", programmes: str = "AI,AI2", **lists: Any) -> dict[str, Any]:
    setup = term_setup.setup_of(str(YEAR), TERM, side, programmes.split(","))
    return term_setup.numbers(setup, lists)


def _needs(found: dict[str, Any], program: str) -> dict[str, Any]:
    return next(one["needs"] for one in found["programmes"] if one["code"] == program)


def _section(found: dict[str, Any], code: str) -> dict[str, Any]:
    return next(row for row in found["sections"] if row["course_code"] == code)


# ── What the steps show ───────────────────────────────────────────


@pytest.mark.parametrize("side", ["M", "F"])
@pytest.mark.parametrize("programmes", ["AI", "AI2", "AI,AI2"])
def test_the_sections_are_the_ones_generate_makes(programmes: str, side: str) -> None:
    save_limit("AI", "AI331", 13, sides="M")
    save_limit("AI", "AI1", 20, sides="F")
    found = _numbers(side, programmes)
    built = generate_workspace_scenario(
        YEAR,
        TERM,
        programmes.split(","),
        section=side,
        scenario_name="the same",
        run_autoplace=False,
    )

    shown = {row["course_key"]: row for row in found["sections"] if not row["off_timetable"]}
    made = {row["course_key"]: row for row in built["section_plan"]}
    assert shown.keys() == made.keys()
    for key, row in made.items():
        assert {name: shown[key][name] for name in row} == row, key
    assert found["summary"]["total_sections"] == built["plan_summary"]["total_sections"]
    assert [row["course_code"] for row in found["sections"] if row["off_timetable"]] == (
        ["AI492"] if found["students"] and "AI" in programmes.split(",") else []
    )


def test_an_elective_says_who_needs_it_who_can_take_what_and_who_has_none() -> None:
    on_the_list("AI3", "AI472", sides="M")
    found = _numbers("M")

    assert _needs(found, "AI") == {
        # AI473 asks for a course that nobody has passed.
        "AI1": {
            "students": 40,
            "can": {"AI471": 40, "AI472": 20, "AI473": 0, "AI474": 40},
            "without": 0,
        },
        "AI3": {
            "students": 40,
            "can": {"AI471": 40, "AI472": 20, "AI473": 0, "AI474": 40},
            "without": 20,
        },
    }
    # AI2 offers what AI offers. Its students need one elective.
    assert _needs(found, "AI2") == {
        "AI1": {
            "students": 20,
            "can": {"AI471": 20, "AI472": 0, "AI473": 0, "AI474": 20},
            "without": 0,
        }
    }
    assert [(one["code"], one["students"]) for one in found["programmes"]] == [
        ("AI", 40),
        ("AI2", 20),
    ]
    assert (found["students"], found["without_elective"]) == (60, 20)


def test_nobody_can_take_a_course_they_know_already() -> None:
    passed("AI474", MEN[:3])
    passed("AI474", MEN[3:10], status="studying")

    assert _needs(_numbers("M"), "AI")["AI1"]["can"]["AI474"] == 30


def test_a_course_of_the_plan_cannot_fill_an_elective_as_well(monkeypatch) -> None:
    """Of the 30 women, 10 are to take AI474 in this term as a course of its own."""
    _recommend_each(
        monkeypatch,
        {sid: ["AI1", *(["AI474"] if sid < WOMEN[10] else [])] for sid in WOMEN},
    )

    assert _needs(_numbers("F"), "AI")["AI1"]["can"] == {
        "AI471": 30,
        "AI472": 0,
        "AI473": 0,
        "AI474": 20,
    }


def test_each_side_has_its_own_list_and_numbers() -> None:
    on_the_list("AI3", "AI474", sides="F")

    assert _needs(_numbers("M"), "AI")["AI3"]["without"] == 40
    women = _numbers("F")
    assert _needs(women, "AI")["AI3"] == {
        "students": 30,
        "can": {"AI471": 30, "AI472": 0, "AI473": 0, "AI474": 30},
        "without": 0,
    }
    assert _needs(women, "AI2") == {}, "AI2 has no woman"
    assert women["without_elective"] == 0


# ── A list that is not saved yet ──────────────────────────────────


@pytest.mark.parametrize("programmes", ["AI,AI2", "AI"])
def test_a_list_still_being_chosen_counts_as_the_saved_one_would(programmes: str) -> None:
    """AI1 gets another course and AI3 its first. The students of AI2 change with AI's list."""
    chosen = _rows(("AI1", "AI474"), ("AI3", "AI472"), ("AI3", "AI471"))
    before = _numbers("M", programmes)
    stored = (list(TermElective.objects.values()), ElectiveMappingScope.objects.count())
    as_it_would_be = _numbers("M", programmes, AI=chosen)

    assert (list(TermElective.objects.values()), ElectiveMappingScope.objects.count()) == stored
    assert _numbers("M", programmes) == before, "the next question is about the saved list again"
    save_electives("AI", chosen, year=YEAR, term=TERM, side="M")
    saved = _numbers("M", programmes)
    for found in (as_it_would_be, saved):
        for one in found["programmes"]:
            one.pop("lists")
    assert as_it_would_be == saved
    assert _section(saved, "AI474")["total_students"] == (60 if "AI2" in programmes else 40)
    assert as_it_would_be["sections"] != before["sections"]


def test_an_emptied_list_leaves_its_students_without_a_course() -> None:
    found = _numbers("M", AI=[])

    assert {slot: its["without"] for slot, its in _needs(found, "AI").items()} == {
        "AI1": 40,
        "AI3": 40,
    }
    assert _needs(found, "AI2")["AI1"]["without"] == 20
    assert found["without_elective"] == 60, "a student counts once, for two electives too"


def test_a_list_still_being_chosen_is_of_its_own_side() -> None:
    plan = ElectiveSelection("AI", str(YEAR), TERM, side="M", unsaved={("AI", "M"): []})

    assert plan.resolve("AI1")[0] == "NOT_PUBLISHED"
    assert plan.for_side("F").resolve("AI1")[0] == "READY", "the women's list is the saved one"


def test_the_lists_come_as_they_are_saved_with_their_version() -> None:
    (own, later) = _numbers("M", AI=[])["programmes"]

    assert own["lists"]["lists"]["M"] == {
        "version": version_now("AI", year=YEAR, term=TERM),
        "own": [["AI1", "AI471"]],
        "base": [],
    }
    assert later["lists"]["lists"]["M"]["base"] == [["AI1", "AI471"]]
    assert later["lists"]["base"] == "AI"


@pytest.mark.parametrize(
    ("lists", "code"),
    [
        ({"AI": _rows(("AI1", "XX999"))}, "INVALID_MAPPING"),
        ({"AI": "AI471"}, "BAD_MAPPINGS"),
    ],
)
def test_a_list_that_could_not_be_saved_is_not_counted(lists: dict, code: str) -> None:
    with pytest.raises(ElectiveMappingError) as refused:
        _numbers("M", **lists)

    assert refused.value.problems[0].code == code


def test_a_list_of_a_programme_that_is_not_set_up_is_refused() -> None:
    with pytest.raises(term_setup.SetupError) as refused:
        _numbers("M", "AI2", AI=[])

    assert refused.value.code == "UNKNOWN_PROGRAMME"


# ── The limits ────────────────────────────────────────────────────


def _limits(found: dict[str, Any], code: str) -> tuple[int, int, dict[str, int]]:
    row = _section(found, code)
    return row["max_per_section"], row["default_max"], row["programme_limits"]


def test_a_course_has_the_limits_saved_for_it_and_the_one_that_holds_without() -> None:
    save_limit("AI", "AI331", 30, sides="M")
    save_limit("AI", "MATH205", 45)
    save_limit("AI2", "MATH205", 35, sides="M")
    save_limit("CS", "MATH205", 10)
    men, women = _numbers("M"), _numbers("F")

    assert _limits(men, "AI331") == (30, 25, {"AI": 30})
    assert _limits(women, "AI331") == (25, 25, {})
    assert _limits(men, "MATH205") == (35, 50, {"AI": 45, "AI2": 35})
    assert _limits(women, "MATH205") == (45, 50, {"AI": 45})


def test_an_elective_without_a_limit_has_the_one_of_what_it_fills() -> None:
    assert _limits(_numbers("M"), "AI471") == (40, 40, {})
    save_limit("AI", "AI1", 20)
    save_limit("AI2", "AI1", 15)
    save_limit("AI2", "AI1", 12, sides="F")

    assert _limits(_numbers("M"), "AI471") == (15, 15, {}), "the lowest of both programmes"
    # Its own number stands before that, and the other is what is left without it.
    save_limit("AI", "AI471", 33)
    save_limit("AI2", "AI471", 33)
    assert _limits(_numbers("M"), "AI471") == (33, 15, {"AI": 33, "AI2": 33})


def test_what_fills_an_elective_has_the_name_it_was_chosen_by(monkeypatch) -> None:
    """The catalogue may have it in Arabic only. AI2 has another course of the same code."""
    Course.objects.create(course_code="AI471", description="ARABIC ONLY")
    in_plan("AI2", "AI471")
    later = ProgrammeRequirement.objects.filter(program="AI2", course_code="AI471")
    later.update(course_name="ANOTHER COURSE")
    wants = dict.fromkeys(MEN, ["AI331", "AI1"]) | dict.fromkeys(LATER, ["AI471"])
    _recommend_each(monkeypatch, wants, builder=True)

    assert {row["course_key"]: row["title"] for row in _numbers("M")["sections"]} == {
        "AI331::AI331_NAME": "AI331 NAME",
        "AI471::ARABIC_ONLY": "AI471 NAME",
        "AI471::ANOTHER_COURSE": "ANOTHER COURSE",
    }


def test_a_course_names_the_programmes_its_limit_is_saved_for(client: Client) -> None:
    """The save takes each course for just these programmes, and refuses one that names none."""
    ProgrammeRequirement.objects.filter(program="AI2", course_code="AI331").delete()
    ProgrammeRequirement.objects.filter(course_code="MATH205").delete()
    said = {row["course_code"]: row["limit_programmes"] for row in _numbers("M")["sections"]}
    both = ["AI", "AI2"]

    assert said == {"AI331": ["AI"], "AI471": both, "AI3": both, "AI492": both, "MATH205": []}
    client.force_login(User.objects.create_superuser("boss"))
    for code, programmes in said.items():
        change = {"course_code": code, "side": "M", "max_capacity": 7, "all_programmes": False}
        answer = client.post(
            reverse("section_plan_save_limits"),
            json.dumps({"programs": both, "changes": [change], "dry_run": True}),
            content_type="application/json",
        ).json()
        assert [one["program"] for one in answer.get("changes", [])] == programmes
        assert answer.get("code") == (None if programmes else "course_not_in_programmes")


def test_a_course_says_whether_the_department_teaches_it() -> None:
    on_the_list("AI3", "AI474", sides="M")
    ours = {row["course_code"]: row["ours"] for row in _numbers("M")["sections"]}

    assert ours == {"AI331": True, "AI471": True, "AI474": True, "AI492": True, "MATH205": False}


# ── What can be set up ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("year", "term", "side", "programmes", "code"),
    [
        (YEAR, TERM, "M", [], "NO_PROGRAMME"),
        (YEAR, TERM, "", ["AI"], "NO_SIDE"),
        (YEAR, TERM, "MF", ["AI"], "NO_SIDE"),
        (YEAR, TERM, "M", ["AI", "ZZ"], "UNKNOWN_PROGRAMME"),
        (YEAR, TERM, "M", ["AI", "CS"], "ONE_DEPARTMENT"),
        ("48", TERM, "M", ["AI"], "BAD_YEAR"),
        (YEAR, 4, "M", ["AI"], "BAD_TERM"),
        (None, None, "M", ["AI"], "BAD_YEAR"),
    ],
)
def test_what_cannot_be_set_up_is_refused_with_the_reason(
    client: Client, year, term, side, programmes, code
) -> None:
    client.force_login(User.objects.create_superuser("boss"))
    answer = _ask(client, year=year, semester=term, section=side, program=",".join(programmes))

    assert (answer.status_code, answer.json()["ok"], answer.json()["code"]) == (400, False, code)


def test_the_departments_with_their_students_of_each_side() -> None:
    """Of a programme without a degree plan, as IS here, there is nothing to set up."""
    with_plans("CS", "CS2", "DS", "CYP")
    Department.objects.filter(code="CYP").update(is_active=False)
    Student.objects.filter(student_id__in=MEN[:2]).update(status="Graduated")
    Student.objects.filter(student_id=MEN[2]).update(section="")
    _students("CS", 545000001, 7, section="F")
    Programme.objects.filter(code="CS2").update(is_active=False)

    def sees(program: str, side: str) -> bool:
        own = program.startswith(("AI", "IS", "CYP"))
        return own or (side == "F" and program.startswith("CS"))

    found = {one["code"]: one["programmes"] for one in term_setup.departments(sees)}
    assert found == {
        "AIDS": [
            {"code": "AI", "students": {"M": 37, "F": 30}},
            {"code": "AI2", "students": {"M": 20, "F": 0}},
        ],
        "CS": [{"code": "CS", "students": {"F": 7}}],
    }


# ── Who may ask ───────────────────────────────────────────────────


def _ask(client: Client, **body: Any) -> Any:
    asked = {"year": YEAR, "semester": TERM, "section": "M", "program": "AI,AI2", **body}
    return client.post(
        reverse("term_setup_state"), json.dumps(asked), content_type="application/json"
    )


def _client(user: User) -> Client:
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def roles(settings) -> None:
    settings.ACCESS_ROLES_ENABLED = True


@pytest.mark.parametrize(
    ("name", "electives", "limits", "timetable"),
    [
        ("head", ["M"], True, True),
        ("timetable_committee", [], True, True),
        ("vice_dean", [], False, False),
        ("general_advisor", [], False, False),
    ],
)
def test_everybody_is_told_what_they_may_change(roles, name, electives, limits, timetable) -> None:
    answer = _ask(_client(person("one", role(name, department("AIDS", "M")))))

    assert answer.status_code == 200, answer.content
    may = answer.json()["may"]
    assert may == {
        "electives": {"AI": electives, "AI2": electives},
        "limits": limits,
        "timetable": timetable,
        "teachers": timetable,
    }


def test_two_roles_may_save_the_limits_and_one_is_needed_for_a_timetable(roles) -> None:
    """A timetable is of all its programmes together, a limit of one."""
    from tests.access_kit import programme

    both = person(
        "both",
        role("timetable_committee", programme("AI", "M")),
        role("head", programme("AI2", "M")),
    )
    may = _ask(_client(both)).json()["may"]

    assert (may["limits"], may["timetable"]) == (True, False)
    assert may["electives"] == {"AI": [], "AI2": ["M"]}


@pytest.mark.parametrize(
    ("asked", "status"),
    [
        ({}, 200),
        ({"section": "F"}, 403),
        ({"program": "AI,DS"}, 200),
        ({"program": "AI,IS"}, 403),
        ({"program": ""}, 403),
    ],
)
def test_the_numbers_are_of_ones_own_programmes_and_side_only(roles, asked, status) -> None:
    client = _client(person("head.ai.m", role("head", department("AIDS", "M"))))

    assert _ask(client, **asked).status_code == status


def test_an_advisor_gets_neither_the_page_nor_the_numbers(roles) -> None:
    client = _client(person("adv", role("advisor"), advisor_id="9001"))

    assert client.get(reverse("term_setup_page")).status_code == 403
    assert _ask(client).status_code == 403


def test_the_page_offers_the_two_open_terms_and_ones_own_programmes(roles) -> None:
    save_defaults(1448, 2, 1448, 1)
    answer = _client(person("head.ai.m", role("head", department("AIDS", "M")))).get(
        reverse("term_setup_page")
    )

    assert answer.status_code == 200
    assert answer.context["terms"] == [
        {"year": "1448", "term": "2", "running": False},
        {"year": "1448", "term": "1", "running": True},
    ]
    assert [one["code"] for one in answer.context["departments"]] == ["AIDS"]
    sides = {
        side
        for one in answer.context["departments"]
        for programme in one["programmes"]
        for side in programme["students"]
    }
    assert sides == {"M"}


def test_a_person_of_the_college_is_offered_every_department_and_side(roles) -> None:
    with_plans("COE", "CS", "CYP", "IS")
    client = _client(person("dean", role("vice_dean", college())))
    found = client.get(reverse("term_setup_page")).context["departments"]

    assert [one["code"] for one in found] == ["AIDS", "COE", "CS", "CYP", "IS"]
    assert all(p["students"].keys() == {"M", "F"} for one in found for p in one["programmes"])


@pytest.mark.parametrize(("name", "status"), [(ROLE_GENERAL_ADVISOR, 200), (ROLE_ADVISOR, 403)])
def test_with_the_roles_switched_off_it_opens_as_section_planning_does(
    settings, name, status
) -> None:
    settings.ACCESS_ROLES_ENABLED = False
    ensure_role_groups()
    user = User.objects.create_user("former")
    user.groups.add(Group.objects.get(name=name))
    client = _client(user)

    assert client.get(reverse("term_setup_page")).status_code == status
    assert _ask(client).status_code == status


def test_no_question_changes_anything(roles) -> None:
    client = _client(person("head.ai", role("head", department("AIDS"))))
    before = (TermElective.objects.count(), SectionLimit.objects.count())
    answer = _ask(client, lists={"AI": _rows(("AI3", "AI474"))})

    assert answer.status_code == 200, answer.content
    assert (TermElective.objects.count(), SectionLimit.objects.count()) == before
    assert _ask(client, lists=[1]).json()["code"] == "BAD_LISTS"
