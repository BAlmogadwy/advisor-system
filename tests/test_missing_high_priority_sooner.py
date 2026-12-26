"""The filter that keeps only the other courses that bring graduation forward."""

from io import BytesIO

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from openpyxl import load_workbook

from core.models import (
    Course,
    ElectiveCourse,
    ElectiveTermMapping,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
    TimetableScenario,
)
from core.services.academic_settings import save_defaults
from core.services.graduation_gain import GraduationGain, graduation_gains
from core.services.high_priority_missing import run_missing_high_priority_report
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.student_graduation import REGISTERED_TIMETABLE, build_graduation_report

pytestmark = pytest.mark.django_db

# Joined in 1447: in 1448/1 the plan is in its term 3, so an odd term is running.
STUDENT = 4_700_001
PATHS = ["/report/missing-high-priority/", "/export/missing-high-priority.xlsx"]

# X2 opens X4 and X4 opens X6, all of the same parity: taken now, X4 follows next term and
# not a year later. W3 and W5 then end last, one term before X6 would have.
# Y2 opens two courses of term 5: taken now or next term, they come in the same term.
PLAN = {
    "R3": (3, 3, None),
    "W3": (3, 3, None),
    "W5": (5, 3, "W3"),
    "X2": (2, 3, None),
    "X4": (4, 3, "X2"),
    "X6": (6, 3, "X4"),
    "Y2": (2, 3, None),
    "Y5": (5, 3, "Y2"),
    "Z5": (5, 3, "Y2"),
}


def _plan(courses: dict[str, tuple[int, int, str | None]], program: str = "GAIN") -> None:
    for code, (term, credits, prerequisite) in courses.items():
        Course.objects.create(course_code=code, description=code, credit_hours=credits)
        ProgrammeRequirement.objects.create(
            program=program,
            course_code=code,
            course_name=code,
            programme_term=term,
            credit_hours=credits,
            type="Mandatory",
        )
        if prerequisite:
            Prerequisite.objects.create(
                program=program, course_code=code, prerequisite_course_code=prerequisite
            )


def _student(studying: tuple[str, ...], student_id: int = STUDENT, program: str = "GAIN") -> None:
    student = Student.objects.create(
        student_id=student_id, name="One", program=program, section="M", status="ACTIVE"
    )
    for code in studying:
        StudentCourse.objects.create(
            student=student, course=Course.objects.get(course_code=code), status="studying"
        )


def _section(
    code: str,
    label: str = "M1",
    program: str = "GAIN",
    start: str | None = "08:00",
    **changes: object,
) -> None:
    section = TermSection.objects.create(
        course_code=code[:-1],
        course_number=code[-1],
        course_key=code,
        course_name=code,
        section=label,
        **changes,
    )
    TermSectionProgram.objects.create(term_section=section, program=program)
    if start is not None:
        TermSectionMeeting.objects.create(
            term_section=section, day="SUN", start_time=start, end_time="09:15"
        )


@pytest.fixture
def both_open() -> None:
    _section("X2")
    _section("Y2")


def _report(**changes: object) -> dict:
    asked: dict = {
        "year": 1448,
        "semester": 1,
        "section": None,
        "program": None,
        "join_year_prefixes": None,
        "term_parity": 0,
        "discount": "1_over_d",
        "min_score": 0.5,
        "top_k_per_student": 10,
        "studying_counts_as_passed": False,
        "other_only_if_sooner": True,
    }
    return run_missing_high_priority_report(**{**asked, **changes})


def _codes(rows: list[dict]) -> list[str]:
    return [row["course_code"] for row in rows]


def test_only_what_brings_graduation_forward_stays_under_missing_other(both_open: None) -> None:
    _plan(PLAN)
    _student(("R3",))

    [everything] = _report(other_only_if_sooner=False)["items"]
    assert _codes(everything["missing_other"]) == ["Y2", "X2"]
    assert all("terms_sooner" not in row for row in everything["missing_other"])

    [row] = _report()["items"]
    assert row["missing_other"] == [
        {"course_code": "X2", "score": 1.5, "terms_sooner": 1, "needs_swap": False}
    ]
    # The courses of this parity are due now, and stay.
    assert _codes(row["missing_this_parity"]) == ["W3"]
    assert row["missing_total"] == 2


def test_who_has_nothing_left_is_not_in_the_report(both_open: None) -> None:
    _plan({code: PLAN[code] for code in ("R3", "Y2", "Y5", "Z5")})
    _student(("R3",))

    assert _report(other_only_if_sooner=False)["count"] == 1
    assert _report()["items"] == []


def test_a_useful_course_is_not_cut_by_useless_ones_with_a_higher_score(both_open: None) -> None:
    _plan({code: PLAN[code] for code in PLAN if code not in {"W3", "W5"}})
    _student(("R3",))

    [everything] = _report(other_only_if_sooner=False, top_k_per_student=1)["items"]
    assert _codes(everything["missing_other"]) == ["Y2"]
    [row] = _report(top_k_per_student=1)["items"]
    assert _codes(row["missing_other"]) == ["X2"]


def test_a_course_resting_on_one_taken_beside_it_cannot_be_added_now(both_open: None) -> None:
    _plan({**PLAN, "X1": (1, 3, None)})
    Prerequisite.objects.create(program="GAIN", course_code="X2", prerequisite_course_code="X1")
    _student(("R3", "X1"))

    [everything] = _report(other_only_if_sooner=False, studying_counts_as_passed=True)["items"]
    assert "X2" in _codes(everything["missing_other"])
    [row] = _report(studying_counts_as_passed=True)["items"]
    assert row["missing_other"] == []


@pytest.mark.parametrize(
    ("hours", "needs_swap"),
    [((3,) * 5, False), ((4, 3, 3, 3, 3), False), ((4, 4, 3, 3, 3), True), ((3,) * 6, True)],
)
def test_a_full_timetable_needs_a_swap(hours: tuple[int, ...], needs_swap: bool) -> None:
    """19 hours are the most: 15 and 16 leave room for three more, 17 and 18 do not."""
    held = {f"R3{n}": (3, credits, None) for n, credits in enumerate(hours)}
    _plan({**held, "X2": PLAN["X2"], "X4": PLAN["X4"], "Y2": PLAN["Y2"], "Y5": PLAN["Y5"]})
    _student(tuple(held))

    assert graduation_gains(STUDENT, 1448, 1, ["X2", "Y2"]) == {
        "X2": GraduationGain(terms_sooner=1, needs_swap=needs_swap)
    }


def test_a_swap_that_costs_what_it_gains_does_not_count() -> None:
    # Without BIG now, Z4 waits a year: as long as X4 waits for X2.
    _plan(
        {
            "BIG": (3, 18, None),
            "Z4": (4, 3, "BIG"),
            "X2": PLAN["X2"],
            "X4": PLAN["X4"],
        }
    )
    _student(("BIG",))

    now = build_graduation_report(STUDENT, 1448, 1, planning_baseline_kind=REGISTERED_TIMETABLE)
    assert now["estimated_additional_terms"] == 3
    assert graduation_gains(STUDENT, 1448, 1, ["X2"]) == {}


@pytest.mark.parametrize(
    ("section", "offered"),
    [
        ({}, True),
        ({"label": "ONLINE"}, True),
        ({"label": "F1"}, False),
        ({"label": "YM1"}, False),
        ({"program": "OTHER"}, False),
        ({"closed": True}, False),
        ({"start": None}, False),
        ({"start": ""}, False),
        (None, False),
    ],
)
def test_the_course_needs_a_section_the_student_may_take(
    section: dict | None, offered: bool
) -> None:
    _plan(PLAN)
    _student(("R3",))
    _section("Y2")
    if section is not None:
        _section("X2", **section)

    [row] = _report()["items"]
    assert _codes(row["missing_other"]) == (["X2"] if offered else [])
    # Only this filter asks for a section.
    [everything] = _report(other_only_if_sooner=False)["items"]
    assert _codes(everything["missing_other"]) == ["Y2", "X2"]


@pytest.mark.parametrize(("name", "offered"), [("برمجة (1)", True), ("أساسيات البرمجة", False)])
def test_a_section_of_another_course_with_the_same_code_is_not_offered(
    name: str, offered: bool
) -> None:
    """As CS111 is: one course in the old plans, another in the new ones."""
    _plan(PLAN)
    ProgrammeRequirement.objects.filter(course_code="X2").update(course_name="PROGRAMMING I")
    ProgrammeRequirement.objects.create(
        program="OTHER",
        course_code="X2",
        course_name="FUNDAMENTALS OF PROGRAMMING",
        programme_term=2,
        credit_hours=3,
        type="Mandatory",
    )
    _student(("R3",))
    _section("X2")
    TermSection.objects.update(course_name=name)

    [row] = _report()["items"]
    assert _codes(row["missing_other"]) == (["X2"] if offered else [])


@pytest.mark.parametrize(
    ("term", "slot", "label", "offered"),
    [(1, "E2", "M1", True), (1, "E2", "F1", False), (2, "E2", "M1", False), (1, "E9", "M1", False)],
)
def test_an_elective_is_open_when_a_course_approved_for_it_is(
    term: int, slot: str, label: str, offered: bool
) -> None:
    _plan({"R3": (3, 3, None), "E2": (2, 3, None)})
    ProgrammeRequirement.objects.filter(course_code="E2").update(type="Program Elective")
    _student(("R3",))
    elective = ElectiveCourse.objects.create(
        programme="GAIN", course_code="Q7", course_name="Q7", credit_hours=3
    )
    ElectiveTermMapping.objects.create(
        academic_year="1448", term=term, programme="GAIN", placeholder_code=slot, elective=elective
    )
    _section("Q7", label=label)

    # Nothing rests on an elective: its score is 0.
    [everything] = _report(other_only_if_sooner=False, min_score=0.0)["items"]
    assert _codes(everything["missing_other"]) == ["E2"]
    kept = [_codes(row["missing_other"]) for row in _report(min_score=0.0)["items"]]
    assert kept == ([["E2"]] if offered else [])


def test_a_section_of_a_timetable_being_built_is_not_offered() -> None:
    _plan(PLAN)
    _student(("R3",))
    draft = TimetableScenario.objects.create(academic_year="1448", term="1", name="Draft")
    _section("X2", scenario=draft)

    [row] = _report()["items"]
    assert row["missing_other"] == []


def test_each_student_is_asked_for_their_own_side() -> None:
    _plan(PLAN)
    _student(("R3",))
    _student(("R3",), student_id=STUDENT + 1)
    _student(("R3",), student_id=STUDENT + 2)
    Student.objects.filter(student_id=STUDENT + 1).update(section="F")
    Student.objects.filter(student_id=STUDENT + 2).update(section="")
    _section("X2", label="F1")

    kept = {row["student_id"]: _codes(row["missing_other"]) for row in _report()["items"]}
    assert kept == {STUDENT: [], STUDENT + 1: ["X2"], STUDENT + 2: []}


def test_nothing_is_gained_after_the_last_term_nor_by_a_course_of_no_plan() -> None:
    _plan({"R3": PLAN["R3"]})
    _student(("R3",))
    assert graduation_gains(STUDENT, 1448, 1, ["R3"]) == {}

    _plan({"X2": PLAN["X2"], "X4": PLAN["X4"]})
    assert graduation_gains(STUDENT, 1448, 1, ["NOPE"]) == {}


def test_the_students_do_not_share_an_answer(both_open: None) -> None:
    _plan(PLAN)
    _student(("R3",))
    _student(("R3", "X2"), student_id=STUDENT + 1)
    _student(("R3",), student_id=STUDENT + 2)

    kept = {row["student_id"]: _codes(row["missing_other"]) for row in _report()["items"]}
    assert kept == {STUDENT: ["X2"], STUDENT + 1: [], STUDENT + 2: ["X2"]}


def test_the_short_forecast_is_the_full_one() -> None:
    _plan(PLAN)
    _student(("R3",))
    asked = {"planning_baseline_kind": REGISTERED_TIMETABLE}

    full = build_graduation_report(STUDENT, 1448, 1, **asked)
    short = build_graduation_report(STUDENT, 1448, 1, _terms_only=True, **asked)

    assert short["estimated_additional_terms"] == 5
    assert short == {key: full[key] for key in short}


# ── the screen and its Excel file ────────────────────────────────


@pytest.fixture
def admin() -> Client:
    save_defaults(1448, 2, 1448, 1)
    ensure_role_groups()
    user = User.objects.create(username="hp-sooner")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    client = Client()
    client.force_login(user)
    return client


ASKED = {"year": 1448, "semester": 1, "min_score": "0.5"}


def test_the_screen_asks_for_it_by_name(admin: Client, both_open: None) -> None:
    _plan(PLAN)
    _student(("R3",))

    kept = {}
    for value in ("", "all", "sooner"):
        payload = admin.get(PATHS[0], {**ASKED, "missing_other": value}).json()
        kept[value] = _codes(payload["items"][0]["missing_other"])
        assert payload["params"]["missing_other"] == (value or "all")
    assert kept == {"": ["Y2", "X2"], "all": ["Y2", "X2"], "sooner": ["X2"]}
    assert payload["params"]["most_hours"] == 19


def test_the_excel_file_says_by_how_much(admin: Client, both_open: None) -> None:
    _plan({**{f"R3{n}": (3, 3, None) for n in range(6)}, **PLAN})
    _student(("R3",))
    _student(tuple(f"R3{n}" for n in range(6)), student_id=STUDENT + 1)

    def rows(value: str) -> list[tuple]:
        response = admin.get(PATHS[1], {**ASKED, "missing_other": value})
        assert response.status_code == 200
        sheet = load_workbook(BytesIO(b"".join(response.streaming_content))).active
        return list(sheet.iter_rows(values_only=True))

    head, *students = rows("sooner")
    assert head[-1] == "graduation"
    assert {row[0]: (row[3], row[5]) for row in students} == {
        STUDENT: ("X2(1.50)", "X2: 1 term sooner"),
        STUDENT + 1: ("X2(1.50)", "X2: 1 term sooner, in place of another course"),
    }
    assert rows("all")[0][-1] == "missing_total"


@pytest.mark.parametrize("path", PATHS)
def test_another_term_than_the_running_one_is_refused(admin: Client, path: str) -> None:
    for year, semester in ((1448, 2), (1447, 1), (1449, 1)):
        asked = {"year": year, "semester": semester}
        response = admin.get(path, {**asked, "missing_other": "sooner"})
        assert response.status_code == 400
        assert "1448/1" in response.json()["error"]
        assert admin.get(path, {**asked, "missing_other": "all"}).status_code == 200


@pytest.mark.parametrize("path", PATHS)
def test_an_unknown_value_is_refused(admin: Client, path: str) -> None:
    response = admin.get(path, {**ASKED, "missing_other": "faster"})

    assert response.status_code == 400
    assert "missing_other" in response.json()["error"]
