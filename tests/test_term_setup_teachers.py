"""The fourth step of "Term setup": who may teach each course, and which sections have nobody.

- Each course of the coming timetable has the list that names its teachers, as it is saved, and
  what the timetable reads of it: the same people, numbers, classes and hours.
- A course the department teaches has all its sections there, those of other departments' students
  too. Of another department's course the page has the names alone.
- The sections are shared out among them (``tests/test_teacher_cover.py`` has the rules).
- A list that somebody is still choosing counts as the saved one would, and nothing is stored.
- Who may not see the teachers on the page "Instructors" does not see them here.

The department is in ``tests/term_setup_support.py``: it sets up AI, and AI2, a later version of it.
Two more programmes of it, DS and DS2, have no students here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from core.authz import _rate_buckets
from core.models import CourseTeacher, Instructor, ProgrammeRequirement, UserScope
from core.services import section_teacher_assignment as sta
from core.services import term_setup
from core.services.course_teachers import TeacherLists, list_version, teacher_lists_of
from core.services.rbac import ROLE_GENERAL_ADVISOR, ensure_role_groups
from core.services.reporting import clear_aggregate_cache
from core.services.timetable_generate import generate_workspace_scenario
from tests.access_kit import department, person, programme, role
from tests.one_teacher_support import FLAG_ON, instructor
from tests.section_limits_support import save_limit
from tests.teachers_support import edited_list, name_teachers
from tests.term_setup_support import LATER, MEN, TERM, YEAR, build, in_plan, on_the_list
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
    """Of the men AI331 has 2 sections (4 hours), AI471 has 2 and MATH205, of another college,
    has 2 (3 hours each). All three are courses of both plans."""
    build(monkeypatch)
    save_limit("AI", "AI331", 20, sides="M")


@pytest.fixture
def staff() -> dict[str, int]:
    return {name: instructor(f"Dr {name}").pk for name in "ABC"}


def _teachers(*chosen: dict[str, Any], side: str = "M", programmes: str = "AI,AI2"):
    setup = term_setup.setup_of(str(YEAR), TERM, side, programmes.split(","))
    found = term_setup.numbers(setup, {})
    return term_setup.teachers(setup, found["sections"], {}, teacher_lists_of(list(chosen)))


def _course(found: dict[str, Any], code: str) -> dict[str, Any]:
    return next(one for one in found["courses"] if one["course_code"] == code)


def _hours(found: dict[str, Any]) -> dict[int, tuple[int, int | None]]:
    return {one["id"]: (one["hours"], one["max_weekly_hours"]) for one in found["people"]}


def ids(*people: int) -> list[dict[str, int]]:
    return [{"id": one} for one in people]


# ── What the step shows ───────────────────────────────────────────


def test_each_course_has_its_list_and_how_its_sections_are_shared_out(staff) -> None:
    a, b, c = staff.values()
    name_teachers("AI", "AI331", "M", [b, a])
    name_teachers("AI", "MATH205", "M", [c, a], {a: 1})
    name_teachers("AI", "AI331", "F", [c])  # The women's list is another one.
    name_teachers("IS", "MATH205", "M", [b])  # And so is what IS has for its own students.
    found = _teachers()

    course = _course(found, "AI331")
    assert (course["course"], course["students_of"]) == ("AI331::AI331_NAME", "")
    assert course["version"] == list_version(((b, None), (a, None)))
    assert [(one["id"], one["full_name"]) for one in course["instructors"]] == [
        (b, "Dr B"),
        (a, "Dr A"),
    ]
    assert (course["ours"], course["sections"], course["for"]) == (True, 2, [])
    assert (course["given"], course["without"]) == ({b: 1, a: 1}, 0)
    other = _course(found, "MATH205")
    assert (other["students_of"], other["ours"], "chosen_by" in other) == ("AIDS", False, False)
    assert [(one["id"], one["max_sections"]) for one in other["instructors"]] == [(c, None), (a, 1)]
    assert (other["given"], other["without"]) == ({c: 1, a: 1}, 0)
    assert (course["hours"], other["hours"]) == (4, 3)
    assert _hours(found) == {a: (4 + 3, None), b: (4, None), c: (3, None)}


def test_a_course_that_nobody_is_named_for_has_all_its_sections_without() -> None:
    course = _course(_teachers(), "AI471")
    assert (course["version"], course["instructors"]) == (list_version(()), [])
    assert (course["given"], course["without"]) == ({}, 2)


def _students_of_is_need(monkeypatch, *codes: str) -> None:
    """20 men of IS, with these courses in their plan, beside the students of ``build``."""
    for code in codes:
        in_plan("IS", code)
    theirs = _students("IS", 545000001, 20, section="M")
    wants = {sid: ["AI331", "MATH205", "AI1"] for sid in MEN}
    wants |= {sid: ["MATH205", "AI1"] for sid in LATER}
    _recommend_each(monkeypatch, wants | dict.fromkeys(theirs, list(codes)), builder=True)


def test_the_sections_of_another_departments_students_need_our_teachers_too(
    monkeypatch, staff
) -> None:
    """Each department has sections of its own, and one list names the teachers of them all."""
    a = staff["A"]
    _students_of_is_need(monkeypatch, "AI331", "MATH205")
    name_teachers("IS", "AI331", "M", [a], {a: 2})  # The same list, whoever's students.
    found = _teachers()
    course = _course(found, "AI331")
    assert course["for"] == [{"name": "AI/AI2", "sections": 2}, {"name": "IS", "sections": 1}]
    assert (course["sections"], course["given"], course["without"]) == (3, {a: 2}, 1)
    # A course of another college has the sections of our own students alone.
    assert (_course(found, "MATH205")["sections"], _course(found, "MATH205")["for"]) == (2, [])


def test_the_rest_of_the_department_counts_when_a_part_is_set_up(monkeypatch) -> None:
    course = _course(_teachers(programmes="AI2"), "AI471")
    assert course["for"] == [{"name": "AI2", "sections": 1}, {"name": "AI/DS/DS2", "sections": 1}]


def test_of_another_departments_course_there_are_the_names_alone(monkeypatch, staff) -> None:
    """IS chooses who teaches it, and whoever is switched off is nobody to wait for."""
    a, b, c = staff.values()
    in_plan("AI", "IS201")
    wants = {sid: ["AI331", "IS201"] for sid in MEN}
    _recommend_each(monkeypatch, wants, builder=True)
    name_teachers("IS", "IS201", "M", [a, b], {a: 1})
    name_teachers("AI", "AI331", "M", [c])
    Instructor.objects.filter(pk=b).update(is_active=False)
    found = _teachers()
    course = _course(found, "IS201")
    assert course == {
        "course_code": "IS201",
        "title": "IS201 NAME",
        "sections": 1,
        "for": [],
        "course": "IS201::IS201_NAME",
        "ours": False,
        "chosen_by": {"name": "Information Systems", "name_ar": "نظم المعلومات"},
        "instructors": [{"full_name": "Dr A", "full_name_ar": ""}],
    }
    assert [one["id"] for one in found["people"]] == [c]


def test_only_what_a_timetable_gives_times_to_needs_a_teacher() -> None:
    """Not the project AI492, and AI3 only once it has a course."""
    assert {one["course_code"] for one in _teachers()["courses"]} == {"AI331", "AI471", "MATH205"}
    on_the_list("AI3", "AI474")
    assert "AI474" in {one["course_code"] for one in _teachers()["courses"]}


def test_nobody_gets_more_than_their_week_or_their_own_number_has(staff) -> None:
    a, b, _c = staff.values()
    Instructor.objects.filter(pk=a).update(max_weekly_hours=4)
    Instructor.objects.filter(pk=b).update(max_weekly_hours=0)  # As good as none.
    name_teachers("AI", "AI331", "M", [a])
    name_teachers("AI", "AI471", "M", [b], {b: 1})
    found = _teachers()
    assert (_course(found, "AI331")["given"], _course(found, "AI331")["without"]) == ({a: 1}, 1)
    assert (_course(found, "AI471")["given"], _course(found, "AI471")["without"]) == ({b: 1}, 1)
    assert _hours(found) == {a: (4, 4), b: (3, None)}


def test_who_is_switched_off_is_still_named_and_gets_nothing(staff) -> None:
    a, b, _c = staff.values()
    name_teachers("AI", "AI331", "M", [a, b])
    Instructor.objects.filter(pk=a).update(is_active=False, max_weekly_hours=12)
    found = _teachers()
    course = _course(found, "AI331")
    assert [one["id"] for one in course["instructors"]] == [a, b]
    assert (course["given"], course["without"]) == ({b: 2}, 0)
    assert {one["id"]: one["is_active"] for one in found["people"]} == {a: False, b: True}
    assert _hours(found)[a] == (0, None)


def test_two_courses_of_one_code_have_the_teachers_of_their_own_plans(monkeypatch, staff) -> None:
    a, b, _c = staff.values()
    in_plan("AI", "AI201")
    in_plan("AI2", "AI201")
    later = ProgrammeRequirement.objects.filter(program="AI2", course_code="AI201")
    later.update(course_name="ANOTHER COURSE")
    _recommend_each(
        monkeypatch,
        dict.fromkeys((*MEN, *range(543000001, 543000021)), ["AI201"]),
        builder=True,
    )
    name_teachers("AI", "AI201", "M", [a])
    name_teachers("AI2", "AI201", "M", [b])
    found = {one["course"]: set(one["given"]) for one in _teachers()["courses"]}
    assert found == {"AI201::AI201_NAME": {a}, "AI201::ANOTHER": {b}}


def test_the_teachers_hours_go_to_the_departments_own_courses_first(staff) -> None:
    a = staff["A"]
    Instructor.objects.filter(pk=a).update(max_weekly_hours=8)
    name_teachers("AI", "AI331", "M", [a])
    name_teachers("AI", "MATH205", "M", [a])
    found = _teachers()
    assert (_course(found, "AI331")["without"], _course(found, "MATH205")["without"]) == (0, 2)


# ── The same as the timetable reads ───────────────────────────────


def test_the_timetable_that_is_made_reads_the_same(settings, monkeypatch, staff) -> None:
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    a, b, c = staff.values()
    Instructor.objects.filter(pk=a).update(max_weekly_hours=7)
    Instructor.objects.filter(pk=c).update(is_active=False)
    save_limit("AI", "AI331", 8, sides="M")  # 5 sections: nobody gets more than 2 without a number.
    name_teachers("AI", "AI331", "M", [a, b, c], {b: 3})
    name_teachers("AI", "AI471", "M", [b, a], {b: 1})
    read: dict[str, Any] = {}
    share_out = term_setup.share_out

    def spy(courses, weekly):
        read["courses"], read["weekly"] = courses, weekly
        return share_out(courses, weekly)

    monkeypatch.setattr(term_setup, "share_out", spy)
    found = _teachers()
    built = generate_workspace_scenario(
        YEAR, TERM, ["AI", "AI2"], section="M", scenario_name="the same", run_autoplace=True
    )
    lists, slots = TeacherLists("M"), defaultdict(list)
    for slot in sta.collect_slots(built["scenario"]["id"]):
        slots[lists.key_of(slot.course_key, "AIDS").course].append(slot)

    # AI3 has no course yet. The timetable plans it under its own name, which nobody teaches.
    assert slots.keys() - {"AI3::AI3_NAME"} == {one["course"] for one in found["courses"]}
    for course, taught in zip(found["courses"], read["courses"], strict=True):
        its = slots[course["course"]]
        assert len(its) == taught.sections
        for slot in its:
            assert slot.nominal_sessions == taught.classes
            assert slot.hours == taught.hours
            assert set(slot.eligible) == set(taught.most)
            assert {t: slot.cap_for(t) or len(its) for t in slot.eligible} == dict(taught.most)
            assert dict(slot.teacher_hours) == {
                t: read["weekly"][t] for t in slot.eligible if t in read["weekly"]
            }
    made = sta.load_assignment(built["scenario"]["id"])
    for course in found["courses"]:
        nobody = [slot for slot in slots[course["course"]] if made.teacher[slot.key] is None]
        assert len(nobody) >= course["without"]


# ── While somebody is choosing ────────────────────────────────────


def test_a_list_still_being_chosen_counts_as_the_saved_one_would(staff) -> None:
    a, b, c = staff.values()
    name_teachers("AI", "AI331", "M", [a])
    name_teachers("AI", "MATH205", "M", [c])
    before = list(CourseTeacher.objects.order_by("pk").values())
    lists = [
        edited_list("AI", "AI331", [{"id": b, "max_sections": 1}, {"id": a}]),
        edited_list("AI", "AI471", ids(c)),
        edited_list("AI", "MATH205", []),
    ]
    found = _teachers(*lists)

    course = _course(found, "AI331")
    assert (course["given"], course["without"]) == ({b: 1, a: 1}, 0)
    # What is saved is still said beside it, with the version that a save is asked for.
    assert [one["id"] for one in course["instructors"]] == [a]
    assert _course(found, "AI471")["given"] == {c: 2}
    assert _course(found, "MATH205")["without"] == 2
    assert _hours(found) == {a: (4, None), b: (4, None), c: (2 * 3, None)}
    assert list(CourseTeacher.objects.order_by("pk").values()) == before

    name_teachers("AI", "AI331", "M", [b, a], {b: 1})
    name_teachers("AI", "AI471", "M", [c])
    name_teachers("AI", "MATH205", "M", [])
    saved = _teachers()
    for code in ("AI331", "AI471", "MATH205"):
        now, then = _course(saved, code), _course(found, code)
        assert (now["given"], now["without"]) == (then["given"], then["without"])
    assert _hours(saved) == _hours(found)


def test_a_teacher_who_is_gone_or_another_departments_course_is_refused(staff) -> None:
    with pytest.raises(term_setup.SetupError) as refused:
        _teachers(edited_list("AI", "AI331", ids(staff["A"], 999_999)))
    assert refused.value.code == "UNKNOWN_TEACHER"
    in_plan("IS", "IS201")
    for theirs in (("IS", "IS201"), ("IS", "MATH205")):
        with pytest.raises(term_setup.SetupError) as refused:
            _teachers(edited_list(*theirs, ids(staff["A"])))
        assert refused.value.code == "NOT_THEIRS"


# ── Who may ask ───────────────────────────────────────────────────


def _ask(user: User, **body: Any) -> Any:
    asked = {"year": YEAR, "semester": TERM, "section": "M", "program": "AI,AI2", **body}
    client = Client()
    client.force_login(user)
    return client.post(
        reverse("term_setup_state"), json.dumps(asked), content_type="application/json"
    )


@pytest.fixture
def roles(settings) -> None:
    settings.ACCESS_ROLES_ENABLED = True


def test_the_page_gets_them_with_what_is_still_being_chosen(roles, staff) -> None:
    head = person("head", role("head", department("AIDS", "M")))
    answer = _ask(head, teachers=[edited_list("AI", "AI331", ids(staff["A"]))])
    assert answer.status_code == 200, answer.content
    course = _course(answer.json()["teachers"], "AI331")
    assert (course["given"], course["without"]) == ({str(staff["A"]): 2}, 0)
    assert not CourseTeacher.objects.exists()

    refused = _ask(head, teachers=[{"course": "AI331"}])
    assert (refused.status_code, refused.json()["code"]) == (400, "BAD_LISTS")
    refused = _ask(head, teachers=[{"program": "AI", "course_code": "AI331"}])
    assert (refused.status_code, refused.json()["code"]) == (400, "PAGE_TOO_OLD")
    assert refused.json()["error"].endswith("Reload it.")
    refused = _ask(head, teachers=[edited_list("AI", "AI331", ids(999_999))])
    assert (refused.status_code, refused.json()["code"]) == (400, "UNKNOWN_TEACHER")


@pytest.mark.parametrize(
    ("name", "names"),
    [
        ("head", True),
        ("timetable_committee", True),
        ("vice_dean", False),
        ("general_advisor", False),
    ],
)
def test_everybody_is_told_whether_they_may_name_the_teachers(roles, staff, name, names) -> None:
    name_teachers("AI", "AI331", "M", [staff["A"]])
    found = _ask(person("one", role(name, department("AIDS", "M")))).json()
    assert found["may"]["teachers"] is names
    assert _course(found["teachers"], "AI331")["given"] == {str(staff["A"]): 2}


@pytest.mark.parametrize("name", ["head", "timetable_committee", "vice_dean", "general_advisor"])
def test_other_teachers_are_counted_only_for_who_may_save_them(roles, staff, name) -> None:
    """With the numbers come their weekly limits. The page "Instructors" shows somebody's limit
    to who may see one of their courses, so after a save these two would see it as well."""
    a, b, _c = staff.values()
    Instructor.objects.filter(pk__in=(a, b)).update(max_weekly_hours=7)
    name_teachers("AI", "AI331", "M", [a])
    asks = person("one", role(name, department("AIDS", "M")))
    assert _hours(_ask(asks).json()["teachers"]) == {a: (4, 7)}
    other = _ask(asks, teachers=[edited_list("AI", "AI471", ids(b))])
    if name in ("head", "timetable_committee"):
        assert _hours(other.json()["teachers"]) == {a: (4, 7), b: (6, 7)}
    else:
        assert (other.status_code, other.json()["code"]) == (403, "ROLE_REQUIRED")


def test_who_has_a_part_of_the_department_reads_the_lists_and_changes_none(roles, staff) -> None:
    """A list is for the students of all its programmes, also of those that are not set up."""
    name_teachers("AI", "AI331", "M", [staff["A"]])
    part = person("part", role("head", programme("AI", "M"), programme("AI2", "M")))
    found = _ask(part).json()
    assert found["may"]["teachers"] is False
    assert _course(found["teachers"], "AI331")["given"] == {str(staff["A"]): 2}
    refused = _ask(part, teachers=[edited_list("AI", "AI331", [])])
    assert (refused.status_code, refused.json()["code"]) == (403, "ROLE_REQUIRED")
    all_of_it = [programme(code, "M") for code in ("AI", "AI2", "DS", "DS2")]
    whole = person("whole", role("timetable_committee", *all_of_it))
    assert _ask(whole, program="AI").json()["may"]["teachers"] is True


@pytest.mark.parametrize(("name", "sets"), [("head", True), ("timetable_committee", False)])
def test_the_page_says_what_the_numbers_go_by(roles, name, sets) -> None:
    """In the numbers of the timetable's own pick. Who may set somebody's hours gets there."""
    client = Client(headers={"accept-language": "en"})
    client.force_login(person("one", role(name, department("AIDS"))))
    page = client.get(reverse("term_setup_page")).content.decode()
    assert f"weekly hours or {sta.weekly_ceiling()} classes a week" in page
    assert (
        f"more than {sta.D10_MAX_SECTIONS} sections of a course that has more than"
        f" {sta.D10_APPLIES_ABOVE}," in page
    )
    assert ("Set limits" in page) is sets


@pytest.mark.parametrize(
    ("programmes", "sees", "names"),
    [
        (["AI", "AI2", "DS", "DS2"], True, True),
        (["AI"], True, False),
        (["IS"], False, False),
    ],
    ids=["all of it", "a part", "another department"],
)
def test_with_the_roles_switched_off_a_head_has_the_teachers_of_their_own_department(
    settings, staff, programmes, sees, names
) -> None:
    """As on the page "Instructors": of other departments not even the names."""
    settings.ACCESS_ROLES_ENABLED = False
    ensure_role_groups()
    name_teachers("AI2", "MATH205", "M", [staff["A"]])
    head = User.objects.create_user("old-head")
    head.groups.add(Group.objects.get(name=ROLE_GENERAL_ADVISOR))
    UserScope.objects.create(user=head, departments=",".join(programmes))
    answer = _ask(head)
    assert answer.status_code == 200, answer.content
    found = answer.json()
    assert found["may"]["teachers"] is names
    assert (found["teachers"] is not None) is sees
    assert ("Dr A" in answer.content.decode()) is sees
    other = _ask(head, teachers=[edited_list("AI", "AI331", ids(staff["B"]))])
    assert other.status_code == (200 if names else 403)
