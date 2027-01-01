"""One elective, two courses: each side has its own (ADR-035).

A man and a woman are each other's mirror image: the same plan, the same record, the same
classes at the same hours, only that the men and the women of the department have other courses
for the two electives of the plan:

=====  ============================  =====  =====
AI2    1448/1, which is running      MX401  FX401    each of them is taking theirs
AI1    1448/2, which is being made   MX402  FX402    each of them is offered theirs
=====  ============================  =====  =====

It goes as in a real term: the sections come first and say nothing of the programme, then the
department saves the list of each side, and then the registrations are matched to the electives
(AI2 is marked as being studied; until the next scrape it is not, so both are looked at). AI1
comes first in the plan: a course that is on no list would be counted for it.

So every page, report, export and tool must say the same of both of them, but for the names of
those courses. That is what the tests compare, for everything in the lists below. A page that is
added later and shows courses belongs in them.
"""

from __future__ import annotations

import difflib
import json
import re
from io import BytesIO
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook

from core.models import (
    Course,
    ElectiveCourse,
    PlannerDraft,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    TermSection,
)
from core.services import section_snapshot_guard
from core.services.academic_settings import save_defaults
from core.services.elective_resolver import resolve_elective_placeholders
from core.services.rbac import ROLE_STUDENT
from core.services.virtual_advisor_capabilities import build_default_registry
from tests import student_planner_support as sp
from tests.electives_support import save_electives

pytestmark = pytest.mark.django_db

MAN, WOMAN, NOBODY = 4777101, 4777202, 4777303
#: The course of each elective, by side.
NOW = {"M": "MX401", "F": "FX401"}
NEXT = {"M": "MX402", "F": "FX402"}

#: What a student opens, signed in as themselves.
OWN = (
    "/student/",
    "/student/courses/",
    "/student/plan-map/",
    "/student/courses/AI1/",
    "/student/courses/AI1/detail/",
    "/student/courses/AI2/",
    "/student/courses/AI2/detail/",
    "/student/courses/{now}/",
    "/student/courses/{now}/detail/",
    "/student/courses/{next}/",
    "/student/courses/{next}/detail/",
    "/student/graduation/",
)
#: What the staff open about one student.
OF_A_STUDENT = (
    "/graduation-planning/students/{sid}/export.xlsx",
    "/advisor-portfolio/students/{sid}/graduation/export.xlsx",
    "/recommend/{sid}/?year=1448&semester=1",
    "/recommend/{sid}/?year=1448&semester=2",
    "/report/student-plan/?student_id={sid}&year=1448&term=1",
    "/report/student-plan/?student_id={sid}&year=1448&term=2",
    "/export/student-plan.csv?student_id={sid}",
    "/export/student.csv?student_id={sid}&year=1448&semester=2",
    "/advisor-portfolio/students/{sid}/graduation/",
    "/api/advisor-portfolio/students/{sid}/graduation/",
    "/api/advisor-portfolio/students/{sid}/graduation/?baseline=recommended_current_term",
    "/api/advisor-portfolio/students/{sid}/graduation/?baseline=optimized_current_offerings",
    "/graduation-planning/students/{sid}/",
)
#: What the staff open about all students of one side, or of both.
REPORTS = (
    "/export/aggregate.xlsx?year=1448&semester=2&program=SPT&section={side}",
    "/export/recommendation-debug.xlsx?year=1448&semester=2&program=SPT&section={side}",
    "/export/conflict-matrix.xlsx?year=1448&semester=2&program=SPT&section={side}",
    "/export/missing-high-priority.xlsx?year=1448&semester=2&program=SPT&section={side}"
    "&min_score=0",
    "/report/summary/?year=1448&semester=2&program=SPT&section={side}",
    "/report/recommendation-debug/?year=1448&semester=2&program=SPT&section={side}",
    "/export/recommendation-debug.csv?year=1448&semester=2&program=SPT&section={side}",
    "/report/conflict-matrix/?year=1448&semester=2&program=SPT&section={side}",
    "/report/missing-high-priority/?year=1448&semester=2&program=SPT&section={side}&min_score=0",
    "/report/missing-high-priority/?year=1448&semester=2&program=SPT&section={side}&min_score=0"
    "&missing_other=sooner",
    "/export/aggregate.csv?year=1448&semester=2&program=SPT&section={side}",
)
#: Section planning is always for one side.
PLANNING = "/ops/section-planning/courses/?year=1448&semester=2&program=SPT&section={side}"
#: What the adviser asks for a student: the tool, and what it is called with.
TOOLS: tuple[tuple[str, dict[str, object]], ...] = (
    ("my_progress", {}),
    ("my_plan_by_term", {}),
    ("my_timetable", {}),
    ("course_prerequisites", {"course_code": "AI1"}),
    ("course_prerequisites", {"course_code": "{next}"}),
    ("lookup_course", {"query": "{now}"}),
    ("my_clash_free_sections", {"course_code": "{next}"}),
    ("build_timetable_proposal", {"mode": "from_scratch", "must_take_courses": ["{next}"]}),
    ("build_my_timetable", {}),
    ("improve_current_timetable", {"academic_year": 1448, "term": 1}),
    ("recommend_courses", {}),
    ("recommend_feasible_course_addition", {}),
    ("course_choice_comparison", {"course_codes": ["SP301", "{next}"]}),
    ("rank_current_course_drop_impact", {"academic_year": 1448, "term": 1}),
    ("feasible_course_replacements", {"remove_course": "{now}"}),
    ("graduation_progress", {}),
    ("graduation_progress", {"academic_year": 1448, "term": 1}),
)
#: AI2 has no course in the term that is being made, and nobody is advised to take what they
#: are taking.
MAY_SAY_NOTHING = {
    "/student/courses/AI2/",
    "/student/courses/AI2/detail/",
    "/recommend/{sid}/?year=1448&semester=1",
    "improve_current_timetable {'academic_year': 1448, 'term': 1}",
}


def _mirrored(
    code: str, classes: tuple, building: str, term: str = "1", programs: tuple[str, ...] = ("SPT",)
) -> dict[str, TermSection]:
    """A section for the men and the same one for the women."""
    made = {
        side: sp.add_section(
            code, f"{side}{classes[0]}", classes[1], building=building, programs=programs
        )
        for side in "MF"
    }
    TermSection.objects.filter(pk__in=[one.pk for one in made.values()]).update(term=term)
    return made


def _named_for(slot: str, term: int, courses: dict[str, str]) -> None:
    """The department names the course of an elective: each side its own, one after the other."""
    for code in courses.values():
        ElectiveCourse.objects.create(
            programme="SPT",
            course_code=code,
            course_name=f"{code} TOPICS",
            credit_hours=3,
            prerequisites_csv="SP101",
        )
    for side, code in courses.items():
        row = {"placeholder_code": slot, "course_code": code}
        save_electives("SPT", [row], year="1448", term=term, side=side)


@pytest.fixture(autouse=True)
def _own_lock(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An import in another test run of this folder must not make a forecast answer "busy"."""
    monkeypatch.setattr(section_snapshot_guard, "_LOCK_PATH", tmp_path / "sections.lock")


@pytest.fixture(autouse=True)
def world(request: pytest.FixtureRequest) -> None:
    sp.build_world(source=None)
    save_defaults(1448, 2, 1448, 1)
    TermSection.objects.all().delete()
    # The numbers of sections can be told from every other number on a page.
    TermSection.objects.create(
        pk=910000, academic_year="1400", term="1", course_code="Z", course_key="Z1", section="M1"
    )
    for model in (ProgrammeRequirement, Course):
        model.objects.filter(course_code="SPE1").delete()
    for slot, due in (("AI1", 4), ("AI2", 5)):
        sp.add_course(slot, name="PROGRAM ELECTIVE", plan_term=due, kind="Program Elective")
    Student.objects.all().delete()
    for sid, side in ((MAN, "M"), (WOMAN, "F"), (NOBODY, "")):
        sp.add_student(sid)
        Student.objects.filter(pk=sid).update(section=side)
    held = [
        _mirrored(code, (label[1:], sp.SECTIONS[code, label][0]), sp.SECTIONS[code, label][1])
        for code, label in sp.HELD
    ]
    _mirrored("SP301", ("1", sp.SECTIONS["SP301", "M1"][0]), "B1", "2")
    # Each side has a section of the other one's course too, as where a course is an elective of
    # one plan and something else in another.
    for courses, classes, term in (
        (NOW, sp.SUN_TUE_1030, "1"),
        (NEXT, sp.SUN_TUE_9, "2"),
    ):
        made = {
            code: _mirrored(code, ("1", classes), "B1", term, programs=())
            for code in courses.values()
        }
        if courses is NOW:
            held.append({side: made[code][side] for side, code in NOW.items()})
            Course.objects.bulk_create(Course(course_code=code, credit_hours=3) for code in made)
    for sid, side in ((MAN, "M"), (WOMAN, "F")):
        for one in held:
            sp.hold(one[side], sid=sid)
            sp.record(one[side].course_key, "studying", sid=sid)
        for slot in ("AI1", "AI2"):
            sp.record(slot, "not_taken", sid=sid)
    _named_for("AI2", 1, NOW)
    _named_for("AI1", 2, NEXT)
    if getattr(request, "param", "matched") == "matched":
        resolve_elective_placeholders("SPT")
        taken = StudentCourse.objects.filter(course__course_code="AI2", status="studying")
        assert set(taken.values_list("student_id", flat=True)) == {MAN, WOMAN}


@pytest.fixture
def staff() -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("each-side", password=None))
    return client


def _read(client: Client, address: str) -> str:
    answer = client.get(address)
    # 422: a forecast that cannot be made for this student, and says why.
    assert answer.status_code in (200, 422), (address, answer.status_code)
    if ".xlsx" in address:
        book = load_workbook(BytesIO(answer.getvalue()))
        cells = (cell.value for sheet in book for row in sheet.iter_rows() for cell in row)
        return "\n".join(str(value) for value in cells if value is not None)
    return answer.content.decode("utf-8-sig")


def _tool(sid: int, name: str, args: dict[str, object]) -> str:
    scope = {"role": ROLE_STUDENT, "student_id": sid, "advisor_id": "", "departments": []}
    context = {"academic_year": 1448, "term": 2}
    found = build_default_registry().execute(name, args, scope=scope, ctx=context)
    return json.dumps(found, default=str, sort_keys=True)


def _planner(sid: int) -> str:
    """The student's own timetable planner. Without a side on file there are no sections to
    choose from, and the page says so instead."""
    client = sp.student_client(sid)
    start = client.get(reverse("student_planner_start"))
    if start.status_code != 302:
        return start.content.decode()
    draft = start.url.rstrip("/").rsplit("/", 1)[-1]
    return _read(client, reverse("planner_draft_detail", args=[draft]))


def _staff_planner(sid: int, term: str, staff: Client) -> str:
    asked = {"student_id": str(sid), "academic_year": "1448", "term": term}
    answer = staff.post("/ops/planner/context/", json.dumps(asked), content_type="application/json")
    assert answer.status_code == 200, answer.content[:200]
    return answer.content.decode()


def _everything(sid: int, side: str, staff: Client) -> dict[str, str]:
    """Each thing that is about one student, by its name."""
    client = sp.student_client(sid)
    fill = {"sid": sid, "now": NOW[side or "M"], "next": NEXT[side or "M"]}
    said = {
        "the student's planner": _planner(sid),
        "the staff's planner, now": _staff_planner(sid, "1", staff),
        "the staff's planner, next": _staff_planner(sid, "2", staff),
    }
    for address in OWN:
        said[address] = _read(client, address.format(**fill))
    for address in OF_A_STUDENT:
        said[address] = _read(staff, address.format(**fill))
    for name, args in TOOLS:
        text = json.dumps(args).replace("{now}", fill["now"]).replace("{next}", fill["next"])
        said[f"{name} {args}"] = _tool(sid, name, json.loads(text))
    return said


#: What differs between two readings of the same page, whoever it is about.
PASSING = (
    # A drawing starts with M and a number too, as the label of a section does.
    (r"<svg.*?</svg>|%3Csvg.*?%3C/svg%3E", "#drawing"),
    (r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "#draft"),
    # The day too: the second reading may be after midnight. Before the sections: a part of a
    # second looks like one.
    (r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d[.\d]*)?(?:\+00:00|Z)?)?", "#moment"),
    (r"\b91\d{4}\b", "#section"),
    (r"\b[0-9a-f]{64}\b", "#fingerprint"),
    (r'(csrf\w*["\']?\s*(?:value=|[:=,])\s*["\'])\w+', r"\1#token"),
)


def _neutral(text: str, side: str) -> str:
    """The text with neither side in it: the courses of the reader's side, and of the other."""
    for courses in (NOW, NEXT):
        number = courses["M"][2:]
        for one, code in courses.items():
            whose = "OWN" if one == side else "OTHER"
            text = text.replace(code, f"{whose}{number}")
            text = text.replace(f'"department": "{code[:2]}"', f'"department": "{whose}"')
    for pattern, word in PASSING:
        text = re.sub(pattern, word, text, flags=re.IGNORECASE | re.DOTALL)
    text = text.replace(str(MAN if side == "M" else WOMAN), "#student")
    # The label of a section, and the side wherever it is said by itself.
    text = re.sub(rf"\b{side}(\d)\b", r"S\1", text)
    return re.sub(rf"\b(?:{side}|{'Male|Men' if side == 'M' else 'Female|Women'})\b", "#side", text)


def _differences(man: dict[str, str], woman: dict[str, str]) -> dict[str, list[str]]:
    """What the two readings of each thing do not share, in short."""
    found = {}
    for name, his in man.items():
        one, two = (re.split(r"(?<=[,>{}])|\n", text) for text in (his, woman[name]))
        if one != two:
            lines = [
                ln for ln in difflib.unified_diff(one, two, lineterm="", n=0) if ln[2:].strip()
            ]
            found[name] = [
                line[:200] for line in lines if not line.startswith(("---", "+++", "@@"))
            ]
    return found


@pytest.mark.parametrize("world", ["matched", "not matched yet"], indirect=True)
def test_a_man_and_a_woman_with_the_same_record_are_told_the_same(staff: Client) -> None:
    man = {k: _neutral(v, "M") for k, v in _everything(MAN, "M", staff).items()}
    woman = {k: _neutral(v, "F") for k, v in _everything(WOMAN, "F", staff).items()}
    assert _differences(man, woman) == {}
    # And it is theirs that they are told of, wherever there is one to tell of.
    assert {name for name, text in man.items() if "OWN40" not in text} <= MAY_SAY_NOTHING
    assert [name for name, text in man.items() if "OTHER" in text] == []


def test_a_report_about_the_men_is_the_mirror_of_one_about_the_women(staff: Client) -> None:
    man, woman = (
        {
            name: _neutral(_read(staff, name.format(side=side)), side)
            for name in (*REPORTS, PLANNING)
        }
        for side in "MF"
    )
    assert _differences(man, woman) == {}
    assert [name for name, text in man.items() if "OWN402" not in text] == []
    assert [name for name, text in man.items() if "OTHER" in text] == []


def test_a_report_about_both_sides_has_the_courses_of_both(staff: Client) -> None:
    found = {name: _read(staff, name.format(side="")) for name in REPORTS}
    named = {name: [code for code in NEXT.values() if code in text] for name, text in found.items()}
    assert named == dict.fromkeys(REPORTS, ["MX402", "FX402"])


def test_a_student_without_a_side_on_file_is_offered_neither(staff: Client) -> None:
    every = (*NOW.values(), *NEXT.values())
    named = {
        name
        for name, text in _everything(NOBODY, "", staff).items()
        if any(code in text for code in every)
    }
    asked_about_one = {name for name in named if "{now}" in name or "{next}" in name}
    assert named == asked_about_one


@pytest.mark.parametrize(("sid", "own", "other"), [(MAN, "M", "F"), (WOMAN, "F", "M")])
def test_a_student_cannot_plan_the_course_of_the_other_side(sid: int, own: str, other: str) -> None:
    client = sp.student_client(sid)

    def plan(code: str) -> int:
        answer = client.post(
            reverse("planner_draft_create"),
            json.dumps({"course_codes": [code]}),
            content_type="application/json",
        )
        return answer.status_code

    assert plan(NEXT[other]) == 400
    assert not PlannerDraft.objects.exists()
    assert plan(NEXT[own]) == 201
