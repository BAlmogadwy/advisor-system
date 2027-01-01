"""An elective of the plan is shown as the courses mapped to it for the term, on every screen."""

from __future__ import annotations

import csv
import json
from copy import deepcopy
from io import BytesIO, StringIO

import openpyxl
import pytest
from bs4 import BeautifulSoup
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import (
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    TermSection,
    TermSectionProgram,
    UserScope,
)
from core.services import reporting
from core.services.academic_settings import save_defaults
from core.services.advisor_presentations import graduation_presentation_from_tool_results
from core.services.conflict_matrix import build_conflict_matrix_report
from core.services.debug_reporting import build_recommendation_debug_report
from core.services.mapped_electives import (
    elective_codes,
    elective_label,
    electives_for_student,
    electives_of_plan,
    mapped_electives,
    name_electives,
)
from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN, ensure_role_groups
from tests.electives_support import map_elective

pytestmark = pytest.mark.django_db

SID = 4_612_701


def make_plan() -> None:
    """MAP2, a newer plan of MAP. M1 is Q7 or Q8 in 1448/1, and Q9 in 1448/2; M2 is nothing."""
    reporting._aggregate_cache.clear()  # the counts of the test before this one
    save_defaults(1448, 1, 1448, 1)
    for code, kind in (
        ("CORE1", "Mandatory"),
        ("M1", "Program Elective"),
        ("M2", "Program Elective"),
        ("FE1", "Free Elective"),
    ):
        ProgrammeRequirement.objects.create(
            program="MAP2", course_code=code, course_name=code, programme_term=1,
            credit_hours=3, type=kind,
        )  # fmt: skip
        Course.objects.create(course_code=code, description=code, credit_hours=3)
    for code, needs, term in (("Q7", "", 1), ("Q8", "CORE1", 1), ("Q9", "", 2)):
        map_elective(
            academic_year="1448", term=term, programme="MAP", placeholder_code="M1",
            elective=ElectiveCourse.objects.create(
                programme="MAP", course_code=code, course_name=f"{code} name", credit_hours=3,
                prerequisites_csv=needs,
            ),
        )  # fmt: skip
    Student.objects.create(
        student_id=SID, name="One", program="MAP2", section="M", status="ACTIVE",
        total_earned_credits=30,
    )  # fmt: skip


@pytest.fixture(autouse=True)
def plan() -> None:
    make_plan()


@pytest.fixture
def staff() -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="mapped-electives-staff")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)
    return client


def _take(code: str, status: str) -> None:
    course, _ = Course.objects.get_or_create(
        course_code=code, defaults={"description": code, "credit_hours": 3}
    )
    StudentCourse.objects.create(student_id=SID, course=course, status=status)


def _rows(client: Client, **query: object) -> dict[str, dict]:
    response = client.get("/report/student-plan/", {"student_id": SID, **query})
    assert response.status_code == 200, response.content
    return {c["course_code"]: c for t in response.json()["terms"] for c in t["courses"]}


def _codes(row: dict) -> list[str]:
    return [one["course_code"] for one in row["electives"]]


def test_a_term_has_its_own_mapping() -> None:
    first = mapped_electives("MAP2", 1448, 1, side="M")
    assert {slot: [o["course_code"] for o in found] for slot, found in first.items()} == {
        "M1": ["Q7", "Q8"],
        "M2": [],
    }
    assert first["M1"][1] == {
        "course_code": "Q8", "course_name": "Q8 name", "credit_hours": 3, "prerequisites": ["CORE1"]
    }  # fmt: skip
    assert [o["course_code"] for o in mapped_electives("MAP2", "1448", "2", side="M")["M1"]] == [
        "Q9"
    ]
    assert (
        mapped_electives("MAP2", 1448, 9, side="M") == mapped_electives("", 1448, 1, side="M") == {}
    )


@pytest.mark.parametrize(
    ("passed", "studying", "strict", "expected"),
    [
        (set(), set(), True, [("not_taken", [], True), ("not_taken", ["CORE1"], False)]),
        (set(), {"CORE1"}, True, [("not_taken", [], True), ("not_taken", ["CORE1"], False)]),
        (set(), {"CORE1"}, False, [("not_taken", [], True), ("not_taken", [], True)]),
        ({"CORE1", "Q7"}, {"Q8"}, True, [("passed", [], False), ("studying", [], False)]),
    ],
)
def test_where_the_student_stands_in_each(
    passed: set, studying: set, strict: bool, expected: list
) -> None:
    found = electives_for_student(
        mapped_electives("MAP2", 1448, 1, side="M")["M1"],
        passed=passed,
        studying=studying,
        strict_passed_only=strict,
    )
    assert [(o["status"], o["missing_prereqs"], o["can_register"]) for o in found] == expected


def test_the_study_plan_names_the_mapped_courses(staff: Client) -> None:
    rows = _rows(staff)
    assert _codes(rows["M1"]) == ["Q7", "Q8"]
    assert [one["can_register"] for one in rows["M1"]["electives"]] == [True, False]
    assert rows["M2"]["electives"] == []
    assert "electives" not in rows["CORE1"] and "electives" not in rows["FE1"]

    assert _codes(_rows(staff, year=1448, term=2)["M1"]) == ["Q9"]
    assert rows["M1"] | {"electives": 0} == _rows(staff, year=1448, term=2)["M1"] | {"electives": 0}


def test_an_elective_being_studied_is_the_course_it_is(staff: Client) -> None:
    _take("M1", "studying")
    assert _codes(_rows(staff)["M1"]) == ["Q7", "Q8"]
    _take("Q8", "studying")
    assert _codes(_rows(staff)["M1"]) == ["Q8"]


def test_a_passed_elective_is_no_question(staff: Client) -> None:
    _take("M1", "passed")
    assert "electives" not in _rows(staff)["M1"]


@pytest.mark.parametrize("planned", [1, 2])
def test_an_elective_row_being_taken_says_by_which_course(staff: Client, planned: int) -> None:
    """Q7 is taken for M1 now. Nobody has to take M1 again, in this term or in the next one."""
    save_defaults(1448, planned, 1448, 1)

    def asked() -> tuple[dict, dict]:
        reply = staff.get("/report/student-plan/", {"student_id": SID}).json()
        return reply["summary"], {c["course_code"]: c for t in reply["terms"] for c in t["courses"]}

    before, _ = asked()
    assert before["not_taken_can_register"] == 4
    _take("Q7", "studying")

    summary, rows = asked()
    assert {code: row["taken_as"] for code, row in rows.items() if "taken_as" in row} == {
        "M1": "Q7"
    }
    assert rows["M1"]["status"] == "not_taken", "what the record says"
    assert summary == before | {"studying": 1, "not_taken_can_register": 3}

    body = staff.get("/export/student-plan.csv", {"student_id": SID}).content.decode("utf-8-sig")
    (row,) = [one for one in csv.DictReader(StringIO(body)) if one["course_code"] == "M1"]
    assert (row["status"], row["can_register"], row["elective_courses"]) == (
        "studying",
        "False",
        "Q7",
    )


def test_an_elective_row_being_taken_waits_for_nothing(staff: Client) -> None:
    """M1 needs CORE1, which is not passed. That holds nobody up who is taking Q7 for it."""
    Prerequisite.objects.create(program="MAP2", course_code="M1", prerequisite_course_code="CORE1")

    def asked() -> tuple[int, list]:
        reply = staff.get("/report/student-plan/", {"student_id": SID}).json()
        return reply["summary"]["not_taken_locked"], reply["blocker_hints"]

    locked, hints = asked()
    assert (locked, [(one["course_code"], one["blocks"]) for one in hints]) == (1, [("CORE1", 1)])
    _take("Q7", "studying")
    assert asked() == (0, [])


@pytest.mark.parametrize("query", [{"year": 1448}, {"term": 1}, {"year": "x", "term": 1}])
@pytest.mark.parametrize("path", ["/report/student-plan/", "/export/student-plan.csv"])
def test_half_a_term_is_refused(staff: Client, path: str, query: dict) -> None:
    assert staff.get(path, {"student_id": SID, **query}).status_code == 400


def test_the_plan_as_a_file_names_them(staff: Client) -> None:
    body = staff.get("/export/student-plan.csv", {"student_id": SID}).content.decode("utf-8-sig")
    rows = {row["course_code"]: row for row in csv.DictReader(StringIO(body))}
    assert rows["M1"]["elective_courses"] == "Q7,Q8"
    assert rows["CORE1"]["elective_courses"] == rows["M2"]["elective_courses"] == ""


def test_a_code_that_is_a_course_in_another_plan_is_a_course() -> None:
    assert elective_codes() == {"M1", "M2"}
    ProgrammeRequirement.objects.create(
        program="OTHER", course_code="M2", course_name="A course", programme_term=1,
        credit_hours=3, type="Mandatory",
    )  # fmt: skip
    assert elective_codes() == {"M1"}


def test_the_whole_catalogue_does_not_offer_the_code_of_an_elective(staff: Client) -> None:
    for code in ("M1", "Q7"):
        section = TermSection.objects.create(
            academic_year="1448",
            term="1",
            course_code=code,
            course_number=code,
            course_key=code,
            section="M1",
        )
        TermSectionProgram.objects.create(term_section=section, program="MAP2")

    def listed(**body: object) -> list[str]:
        response = staff.post(
            "/ops/planner/sections-catalog/",
            json.dumps({"student_id": SID, "academic_year": "1448", "term": "1", **body}),
            content_type="application/json",
        )
        assert response.status_code == 200, response.content
        return [one["course_key"] for one in response.json()["sections"]]

    assert listed() == listed(program_sections_only=False) == ["Q7"]
    # Asked for by name, it is there: a student can be registered in one.
    assert listed(course_codes=["M1", "Q7"]) == ["M1", "Q7"]


# ── one student's report, on whichever page ───────────────────────────────


@pytest.fixture
def student() -> Client:
    ensure_role_groups()
    user = User.objects.create_user(username="mapped-electives-student")
    user.groups.add(Group.objects.get(name=ROLE_STUDENT))
    UserScope.objects.create(user=user, student_id=SID)
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)
    return client


def _slot(code: str = "M1", **more: object) -> dict:
    return {"code": code, "name": "Elective I", **more}


def _named(row: dict) -> tuple[str, list[str]]:
    return row["name"], [one["course_code"] for one in row["electives"]]


def test_a_report_names_each_elective_by_the_mapping_of_its_term() -> None:
    report = {
        "open": [_slot(), _slot("M2"), _slot("CORE1")],
        "done": [_slot(attempt_status="passed")],
        "optimised": [_slot(offered_course_code="Q7")],
        "term_plan": [
            {"academic_year": 1448, "term": 2, "courses": [_slot()], "course_codes": ["M1"]},
            {"academic_year": 1449, "term": 1, "courses": [_slot()]},
        ],
    }
    before = deepcopy(report)
    named = name_electives(report, SID, 1448, 1)

    assert report == before
    assert _named(named["open"][0]) == ("Q7 name / Q8 name (M1)", ["Q7", "Q8"])
    assert _named(named["open"][1]) == ("Elective I", [])  # nothing mapped: it keeps its name
    assert named["open"][2] == _slot("CORE1")
    assert named["done"] == before["done"] and named["optimised"] == before["optimised"]
    assert _named(named["term_plan"][0]["courses"][0]) == ("Q9 name (M1)", ["Q9"])
    assert _named(named["term_plan"][1]["courses"][0]) == ("Elective I", [])
    assert named["term_plan"][0]["course_codes"] == ["M1"]


def test_an_elective_is_no_longer_what_the_student_has_passed() -> None:
    _take("Q7", "passed")
    assert _named(name_electives({"rows": [_slot()]}, SID, 1448, 1)["rows"][0])[1] == ["Q8"]
    _take("Q8", "studying")
    studied = name_electives({"rows": [_slot(status="studying")]}, SID, 1448, 1)["rows"][0]
    assert _named(studied) == ("Q8 name (M1)", ["Q8"])


def _also_map(slot: str, code: str) -> None:
    map_elective(
        academic_year="1448", term=1, programme="MAP", placeholder_code=slot,
        elective=ElectiveCourse.objects.get(course_code=code),
    )  # fmt: skip


def _stands_for(**student: set) -> dict[str, tuple]:
    found = electives_of_plan(
        "MAP2",
        1448,
        1,
        side="M",
        passed=student.get("passed", set()),
        studying=student.get("studying", set()),
    )
    return {
        slot: (
            [one["course_code"] for one in row["electives"]],
            [one["course_code"] for one in row.get("other_electives", ())],
            row.get("electives_used", False),
        )
        for slot, row in found.items()
    }


def test_a_course_being_taken_counts_for_one_elective() -> None:
    _also_map("M2", "Q7")
    assert _stands_for() == {"M1": (["Q7", "Q8"], [], False), "M2": (["Q7"], [], False)}
    assert _stands_for(studying={"Q7"}) == {"M1": (["Q7"], ["Q8"], False), "M2": ([], [], True)}
    # The row the record itself has in progress is the one it counts for.
    assert _stands_for(studying={"Q7", "M2"}) == {
        "M1": (["Q8"], [], False),
        "M2": (["Q7"], [], False),
    }
    assert _stands_for(studying={"Q7", "Q8"}) == {
        "M1": (["Q7"], [], False),
        "M2": ([], [], True),
    }


def test_the_row_a_report_has_in_progress_is_the_one_the_course_counts_for() -> None:
    _also_map("M2", "Q7")
    _take("Q7", "studying")
    rows = [_slot("M1"), _slot("M2", status="studying")]
    named = name_electives({"rows": rows}, SID, 1448, 1)["rows"]
    assert [_named(row)[1] for row in named] == [["Q8"], ["Q7"]]


def test_a_course_that_is_passed_is_not_what_another_elective_is() -> None:
    _also_map("M2", "Q7")
    assert _stands_for(passed={"Q7"}) == {"M1": (["Q8"], [], False), "M2": ([], [], True)}
    assert _stands_for(passed={"Q7", "M1"}) == {"M2": ([], [], True)}
    _take("Q7", "passed")
    row = name_electives({"rows": [_slot("M2")]}, SID, 1448, 1)["rows"][0]
    assert _named(row) == ("Elective I", []) and row["electives_used"] is True


def test_what_is_taken_now_is_over_in_a_later_term() -> None:
    later = ElectiveCourse.objects.get(course_code="Q9")
    map_elective(
        academic_year="1448", term=1, programme="MAP", placeholder_code="M2", elective=later
    )
    _take("Q9", "studying")
    report = {
        "rows": [_slot("M2")],
        "term_plan": [{"academic_year": 1448, "term": 2, "courses": [_slot()]}],
    }
    named = name_electives(report, SID, 1448, 1)
    assert _named(named["rows"][0])[1] == ["Q9"]
    assert _named(named["term_plan"][0]["courses"][0]) == ("Elective I", [])


def test_the_names_are_arabic_on_an_arabic_page() -> None:
    arabic = "\u0627\u0633\u062a\u0631\u062c\u0627\u0639"
    TermSection.objects.create(
        academic_year="1448",
        term="1",
        course_code="Q7",
        course_number="Q7",
        course_key="Q7",
        section="M1",
        course_name=arabic,
    )
    row = name_electives({"rows": [_slot()]}, SID, 1448, 1, arabic=True)["rows"][0]
    assert row["name"] == f"{arabic} / Q8 name (M1)"


def test_a_map_has_room_for_one_code() -> None:
    options = mapped_electives("MAP2", 1448, 1, side="M")["M1"]
    assert elective_label(options) == "Q7 +1"
    assert elective_label(options[:1]) == "Q7"
    assert elective_label([]) == ""

    graph = {"nameOf": {"M1": "x"}, "statusOf": {"M1": "open", "M2": "open", "CORE1": "open"}}
    named = name_electives({"graph": graph}, SID, 1448, 1)["graph"]
    assert named["labelOf"] == {"M1": "Q7 +1"}
    assert named["nameOf"] == {"M1": "Q7 name / Q8 name (M1)"}
    passed = {"nameOf": {}, "statusOf": {"M1": "passed"}}
    assert name_electives({"graph": passed}, SID, 1448, 1)["graph"] == passed


def _lines(client: Client, place: str = "electives") -> tuple[str, dict[str, str]]:
    """One group of the list of the courses: how many it counts, and the words of each line."""
    page = client.get("/student/courses/", HTTP_ACCEPT_LANGUAGE="en").content.decode()
    group = BeautifulSoup(page, "html.parser").select_one(f"#courses-{place}")
    assert group is not None
    lines = {}
    for row in group.select(".cl-row"):
        cells = [row.select_one(cell) for cell in (".cl-name", ".cl-said")]
        words = (cell.get_text(" ") if cell else "" for cell in cells)
        lines[str(row["data-code"])] = " | ".join(" ".join(one.split()) for one in words)
    count = group.select_one(".cl-head .n")
    return count.get_text() if count else "", lines


def test_my_courses_lists_the_mapped_courses(student: Client) -> None:
    count, lines = _lines(student)
    # Two electives of the plan: the courses named for M1, and M2, for which nobody named one.
    assert count == "2" and list(lines) == ["Q7", "Q8", "M2"]
    assert lines["Q7"].startswith("Q7 name for M1 | ") and "Needs" not in lines["Q7"]
    assert lines["Q8"] == "Q8 name for M1 | Needs CORE1"
    assert lines["M2"].endswith("| Not named yet")

    _take("M1", "studying")
    page = student.get("/student/courses/", HTTP_ACCEPT_LANGUAGE="en").content.decode()
    studying = BeautifulSoup(page, "html.parser").select_one("#courses-studying .row-code")
    assert studying is not None and studying.get_text(strip=True) == "Q7 / Q8"


def test_my_courses_lists_a_course_once(student: Client) -> None:
    _also_map("M2", "Q7")
    count, lines = _lines(student)
    assert count == "2" and lines["Q7"].startswith("Q7 name for M1, M2 | ")
    _take("Q7", "studying")
    count, lines = _lines(student)
    assert lines["Q7"].endswith("| Studying")
    assert [line.rpartition("| ")[2] for line in lines.values()].count(
        "Its courses are passed or being taken"
    ) == 1


@pytest.mark.parametrize(("mode", "open_now"), [("strict", False), ("relaxed", True)])
def test_the_mode_of_the_plan_reaches_the_mapped_courses(
    staff: Client, mode: str, open_now: bool
) -> None:
    _take("CORE1", "studying")
    q8 = _rows(staff, eligibility_mode=mode)["M1"]["electives"][1]
    assert (q8["course_code"], q8["can_register"]) == ("Q8", open_now)


def test_the_plan_map_has_the_names(student: Client) -> None:
    page = student.get("/student/plan-map/", HTTP_ACCEPT_LANGUAGE="en")
    assert page.context["report"]["graph"]["labelOf"] == {"M1": "Q7 +1"}


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_graduation_page_names_them(student: Client, language: str) -> None:
    response = student.get("/student/graduation/", HTTP_ACCEPT_LANGUAGE=language)
    page = BeautifulSoup(response.content.decode(), "html.parser")
    shown = [
        [code.get_text() for code in course.select("bdi[dir=ltr]")]
        for course in page.select(".sgr-courses li")
    ]
    assert ["Q7", "Q8"] in shown and ["M2"] in shown
    assert not any("M1" in codes for codes in shown)


def test_the_map_of_a_forecast_goes_by_the_term_each_course_stands_in() -> None:
    report = name_electives(
        {
            "tool": "graduation_progress",
            "ok": True,
            "scenario_graph": {"items": [], "nameOf": {}, "statusOf": {}},
            "planning_baseline_courses_assumed_passed": [_slot("CORE1")],
            "term_plan": [
                {"sequence": 1, "academic_year": 1448, "term": 2, "courses": [_slot()]},
            ],
        },
        SID,
        1448,
        1,
    )
    graph = graduation_presentation_from_tool_results([report])["graph"]
    assert graph["labelOf"] == {"M1": "Q9"}


def test_the_staff_graduation_page_and_its_file(staff: Client) -> None:
    address = f"/graduation-planning/students/{SID}/"
    query = {"baseline": "recommended_current_term"}
    page = staff.get(address, query, HTTP_ACCEPT_LANGUAGE="en").content.decode()
    assert '<bdi class="ap-grad-course-code" dir="ltr">Q7 / Q8</bdi>' in page
    assert "Q7 / Q8 · Q7 name / Q8 name (M1)" in " ".join(page.split())  # the list of the plan

    book = openpyxl.load_workbook(BytesIO(staff.get(f"{address}export.xlsx", query).content))
    cells = {cell.value for sheet in book for row in sheet.iter_rows() for cell in row}
    assert "Q7 / Q8" in cells and "Q7 name / Q8 name (M1)" in cells


# ── the reports of many students ──────────────────────────────────────────


def test_the_group_reports_count_the_courses(staff: Client) -> None:
    Student.objects.create(
        student_id=SID + 1, name="Two", program="MAP2", section="M", status="ACTIVE"
    )
    scope = {"year": 1448, "semester": 1, "program": "MAP2"}
    rows = {
        row["course_code"]: (row["count"], row["course_name"])
        for row in staff.get("/report/summary/", scope).json()["top_recommended_courses"]
    }
    # Q8 needs CORE1; nothing is mapped to M2, which keeps its own code.
    assert rows["Q7"] == (2, "Q7 name") and rows["M2"][0] == 2
    assert not {"M1", "Q8", "Q9"} & rows.keys()

    listed = staff.get("/export/aggregate.csv", scope).content.decode("utf-8-sig")
    assert ",Q7,Q7 name,2" in listed and ",M1," not in listed

    matrix = build_conflict_matrix_report(1448, 1, program="MAP2")
    assert {"Q7", "M2"} <= set(matrix["courses"]) and "M1" not in matrix["courses"]
    assert (
        build_conflict_matrix_report(1448, 1, program="MAP2,OTHER")["courses"]
        == (matrix["courses"])
    )


def test_the_trace_shows_the_prerequisites_of_the_course(staff: Client) -> None:
    _take("CORE1", "passed")
    _take("Q7", "passed")
    item = build_recommendation_debug_report(1448, 1, program="MAP2")["items"][0]
    detail = {one["course_code"]: one for one in item["recommendation_details"]}
    assert "M1" not in detail
    assert detail["Q8"]["prerequisite_status"] == [{"prerequisite": "CORE1", "status": "PASSED"}]

    scope = {"year": 1448, "semester": 1, "program": "MAP2"}
    book = openpyxl.load_workbook(
        BytesIO(b"".join(staff.get("/export/aggregate.xlsx", scope).streaming_content))
    )
    text = " ".join(
        str(cell.value) for sheet in book for row in sheet.iter_rows() for cell in row if cell.value
    )
    assert "Q8 name" in text and "CORE1" in text and "M1" not in text.split()
