"""The filter that keeps only the other courses that bring graduation forward."""

from io import BytesIO

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from openpyxl import load_workbook

from core.models import (
    Course,
    ElectiveCourse,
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
from tests.electives_support import map_elective
from tests.section_terms import term_of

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
    term: str = "1",
    **changes: object,
) -> None:
    section = TermSection.objects.create(
        **term_of(changes.get("scenario"), term=term),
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


def _elective(
    slots: tuple[str, ...], term: int = 1, needs: str = "", code: str = "Q7", sides: str = "MF"
) -> None:
    """Q7, or the course named, approved for these electives of the plan."""
    ProgrammeRequirement.objects.filter(course_code__startswith="E").update(type="Program Elective")
    elective = ElectiveCourse.objects.create(
        programme="GAIN",
        course_code=code,
        course_name=code,
        credit_hours=3,
        prerequisites_csv=needs,
    )
    for slot in slots:
        map_elective(
            sides=sides,
            academic_year="1448",
            term=term,
            programme="GAIN",
            placeholder_code=slot,
            elective=elective,
        )


@pytest.mark.parametrize(
    ("approved", "label", "offered"),
    [
        ({}, "M1", True),
        ({}, "F1", False),
        ({"term": 2}, "M1", False),
        ({"slots": ("E9",)}, "M1", False),
        ({"needs": "P1"}, "M1", True),
        # Being studied is not passed: this term's timetable cannot rest on it.
        ({"needs": "P1,R3"}, "M1", False),
    ],
)
def test_an_elective_is_open_when_a_course_approved_for_it_is(
    approved: dict, label: str, offered: bool
) -> None:
    _plan({"P1": (1, 3, None), "R3": (3, 3, None), "E2": (2, 3, None)})
    _elective(**{"slots": ("E2",), **approved})
    _student(("R3",))
    StudentCourse.objects.create(
        student_id=STUDENT, course=Course.objects.get(course_code="P1"), status="passed"
    )
    _section("Q7", label=label)

    # Nothing rests on an elective: its score is 0.
    [everything] = _report(other_only_if_sooner=False, min_score=0.0)["items"]
    assert _codes(everything["missing_other"]) == ["E2"]
    kept = [row["missing_other"] for row in _report(min_score=0.0)["items"]]
    row = {"course_code": "E2", "score": 0.0, "terms_sooner": 1, "needs_swap": False}
    assert kept == ([[{**row, "electives": ["Q7"]}]] if offered else [])


def test_an_elective_is_open_through_the_list_of_the_students_own_side() -> None:
    """Each side has a section of both courses. Only one of them stands for E2 there. Without a
    side on file nothing is open."""
    _plan({"R3": (3, 3, None), "E2": (2, 3, None)})
    _elective(("E2",), code="Q7", sides="M")
    _elective(("E2",), code="Q8", sides="F")
    for number, side in enumerate(("M", "F", "")):
        _student(("R3",), student_id=STUDENT + number)
        Student.objects.filter(student_id=STUDENT + number).update(section=side)
    for code in ("Q7", "Q8"):
        for label in ("M1", "F1"):
            _section(code, label=label)

    found = {row["student_id"]: row["missing_other"] for row in _report(min_score=0.0)["items"]}
    offered = {sid - STUDENT: [one["electives"] for one in rows] for sid, rows in found.items()}
    assert offered == {0: [["Q7"]], 1: [["Q8"]]}


def test_a_section_under_the_code_of_the_elective_does_not_open_it() -> None:
    """The registrar has sections called AI1. Only the mapping says what AI1 is this term."""
    _plan({"R3": (3, 3, None), "E2": (2, 3, None)})
    _elective(())
    _student(("R3",))
    _section("E2")
    assert _report(min_score=0.0)["items"] == []


def test_one_course_does_not_open_a_second_elective() -> None:
    """Q7 is approved for both. The student takes it now, for one of them."""
    _plan({"R3": (3, 3, None), "E2": (2, 3, None), "E4": (2, 3, None)})
    _elective(("E2", "E4"))
    Course.objects.create(course_code="Q7", description="Q7", credit_hours=3)
    _student(("R3", "Q7"))
    _section("Q7")
    assert _report(min_score=0.0)["items"] == []

    # With another course for them it can be taken now. Nothing says which of the two Q7 is
    # for, so either can be the one that is left.
    other = ElectiveCourse.objects.create(
        programme="GAIN", course_code="Q8", course_name="Q8", credit_hours=3
    )
    for slot in ("E2", "E4"):
        map_elective(
            academic_year="1448", term=1, programme="GAIN", placeholder_code=slot, elective=other
        )
    _section("Q8")
    [row] = _report(min_score=0.0)["items"]
    assert [(one["course_code"], one["electives"]) for one in row["missing_other"]] == [
        ("E2", ["Q8"]),
        ("E4", ["Q8"]),
    ]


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


@pytest.mark.parametrize(
    ("plan", "terms", "stays_open"),
    [(PLAN, 5, []), ({**PLAN, "Q4": (4, 3, "OUT101")}, None, ["Q4"])],
    ids=["with an end", "without one"],
)
def test_the_short_forecast_is_the_full_one(
    plan: dict[str, tuple[int, int, str | None]], terms: int | None, stays_open: list[str]
) -> None:
    _plan(plan)
    _student(("R3",))
    asked = {"planning_baseline_kind": REGISTERED_TIMETABLE}

    full = build_graduation_report(STUDENT, 1448, 1, **asked)
    short = build_graduation_report(STUDENT, 1448, 1, _terms_only=True, **asked)

    assert short["estimated_additional_terms"] == terms
    assert [row["code"] for row in short["unresolved_requirements"]] == stays_open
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


def test_the_excel_file_names_the_courses_of_an_elective(admin: Client) -> None:
    _plan({"R3": (3, 3, None), "E2": (2, 3, None)})
    _elective(("E2",))
    _student(("R3",))
    _section("Q7")
    response = admin.get(PATHS[1], {**ASKED, "missing_other": "sooner", "min_score": 0})
    sheet = load_workbook(BytesIO(b"".join(response.streaming_content))).active
    [_head, row] = sheet.iter_rows(values_only=True)
    assert (row[3], row[5]) == ("Q7(0.00) elective E2", "Q7 (elective E2): 1 term sooner")


def test_every_list_names_the_courses_of_an_elective(admin: Client) -> None:
    """E1 is due in a term like the running one, E2 in another. No filter, no section."""
    _plan({"R3": (3, 3, None), "E1": (1, 3, None), "E2": (2, 3, None), "E3": (3, 3, None)})
    _elective(("E1", "E2"))
    # Mapped in the other semester only.
    _elective(("E2",), term=2, code="Q8")
    _student(("R3",))

    def rows(**changes: object) -> list[dict]:
        [row] = _report(other_only_if_sooner=False, min_score=0.0, **changes)["items"]
        return [*row["missing_this_parity"], *row["missing_other"]]

    assert [(row["course_code"], row.get("electives")) for row in rows()] == [
        ("E1", ["Q7"]),
        ("E3", None),
        ("E2", ["Q7"]),
    ]
    assert [(row["course_code"], row.get("electives")) for row in rows(semester=2)] == [
        ("E1", None),
        ("E3", None),
        ("E2", ["Q8"]),
    ]

    response = admin.get(PATHS[1], {**ASKED, "min_score": 0})
    sheet = load_workbook(BytesIO(b"".join(response.streaming_content))).active
    [_head, row] = sheet.iter_rows(values_only=True)
    assert row[2:4] == ("Q7(0.00) elective E1;E3(0.00)", "Q7(0.00) elective E2")


def test_the_filter_names_only_the_courses_with_an_open_section() -> None:
    _plan({"R3": (3, 3, None), "E2": (2, 3, None)})
    _elective(("E2",))
    _elective(("E2",), code="Q8")
    _student(("R3",))
    _section("Q8")
    for sooner, named in ((True, ["Q8"]), (False, ["Q7", "Q8"])):
        [row] = _report(other_only_if_sooner=sooner, min_score=0.0)["items"]
        assert [one["electives"] for one in row["missing_other"]] == [named]


@pytest.mark.parametrize("status", ["passed", "studying"])
def test_a_course_the_student_has_is_not_named_as_missing(status: str) -> None:
    _plan({"R3": (3, 3, None), "E1": (1, 3, None)})
    _elective(("E1",))
    _elective(("E1",), code="Q8")
    _student(("R3",))

    def named() -> list[str] | None:
        [row] = _report(other_only_if_sooner=False, min_score=0.0)["items"]
        [elective] = row["missing_this_parity"]
        assert elective["course_code"] == "E1"
        return elective.get("electives")

    assert named() == ["Q7", "Q8"]
    for code, left in (("Q7", ["Q8"]), ("Q8", None)):
        course = Course.objects.create(course_code=code, description=code, credit_hours=3)
        StudentCourse.objects.create(student_id=STUDENT, course=course, status=status)
        assert named() == left


def test_each_term_is_judged_by_its_own_open_sections() -> None:
    """While the next term is planned, both have a CS301 M1: one open, one not."""
    _plan(PLAN)
    _student(("R3",))
    save_defaults(1448, 2, 1448, 1)
    _section("X2", term="2")

    [row] = _report()["items"]
    assert row["missing_other"] == []
    _section("X2")
    [row] = _report()["items"]
    assert _codes(row["missing_other"]) == ["X2"]


def test_for_the_next_term_what_is_studied_now_is_done() -> None:
    """In 1448/2 the student is in term 4 of the plan, and W3 of term 3 is late. W5 waits for
    it, and nothing else decides when they finish."""
    _plan({"R3": PLAN["R3"], "W3": (3, 3, "R3"), "W5": PLAN["W5"]})
    _student(("R3",))
    _section("W3", term="2")
    following: dict = {"semester": 2, "term_parity": 1}

    # Nobody says yet that 1448/1 is over by then.
    save_defaults(1448, 2, 1448, 2)
    assert _report(**following)["items"] == []

    save_defaults(1448, 2, 1448, 1)
    [row] = _report(**following, studying_counts_as_passed=True)["items"]
    assert row["missing_other"] == [
        {"course_code": "W3", "score": 1.0, "terms_sooner": 2, "needs_swap": False}
    ]


@pytest.mark.parametrize("path", PATHS)
def test_a_term_with_no_timetable_to_compare_with_is_refused(admin: Client, path: str) -> None:
    def answers(year: int, semester: int) -> int:
        asked = {"year": year, "semester": semester}
        response = admin.get(path, {**asked, "missing_other": "sooner"})
        if response.status_code == 400:
            assert "1448/1" in response.json()["error"]
        assert admin.get(path, {**asked, "missing_other": "all"}).status_code == 200
        return response.status_code

    terms = ((1448, 1), (1448, 2), (1447, 1), (1449, 1))
    save_defaults(1448, 1, 1448, 1)
    assert [answers(*one) for one in terms] == [200, 400, 400, 400]
    # The next term, once it is being planned.
    save_defaults(1448, 2, 1448, 1)
    assert [answers(*one) for one in terms] == [200, 200, 400, 400]


@pytest.mark.parametrize("path", PATHS)
def test_an_unknown_value_is_refused(admin: Client, path: str) -> None:
    response = admin.get(path, {**ASKED, "missing_other": "faster"})

    assert response.status_code == 400
    assert "missing_other" in response.json()["error"]
