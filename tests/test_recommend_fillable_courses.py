"""Students are recommended courses they can take; demand is the students who will come.

- A course ranks by the courses that ask for exactly its code: the elective slot QX1
  gains nothing from a prerequisite QX111.
- A slot no course can fill for a student leaves its hours to the next course in line,
  wherever slots become courses, and is still reported.
- Every slot gets a course of its own, never one the student has passed, is taking now
  or is recommended anyway.
- A slot whose courses are not published stands under its own name in a timetable draft
  and in the shortfall report, in the hours the student's courses leave. So a student has
  the same courses in Section Planning and in the draft.
- A list holds 18 hours at most, in the summer term 9.
- A student who left is no demand; whoever lists students still names them.
- The shortfall report reads the elective publications of its own year and term, counts
  no hours for a slot the student has no course for, and the hours of the student's plan.
  It reads the database once for all its students.

The programme QX, its courses and its students are invented.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import (
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Room,
    ScenarioStudentCourseRequest,
    Student,
    StudentCourse,
    TermElective,
)
from core.services.credit_shortfall_analysis import run_shortfall_analysis
from core.services.elective_slots import leave_out_unfillable_slots
from core.services.recommender import (
    count_unlocks,
    recommend_next_courses,
    recommended_credit_limit,
)
from core.services.recommender_batch import batch_recommend, batch_recommend_multi_program
from core.services.reporting import (
    ElectiveTrace,
    build_aggregate_counts,
    build_course_identity_aggregate_counts,
    build_planning_demand,
    clear_aggregate_cache,
    counts_as_demand,
    get_student_ids,
    resolve_elective_recommendations,
)
from tests.electives_support import map_elective

pytestmark = pytest.mark.django_db

YEAR = 1448
#: Joined in 1446: programme term 5 in 1448/1, and 7 in the summer term 1448/3.
SID = 460000001


@pytest.fixture(autouse=True)
def _fresh_counts():
    clear_aggregate_cache()
    yield
    clear_aggregate_cache()


def _plan(
    *,
    slots: Iterable[str] = (),
    courses: Iterable[str] = (),
    program: str = "QX",
    term: int = 5,
) -> None:
    """Plan rows of 3 hours each, due in ``term``."""
    ProgrammeRequirement.objects.bulk_create(
        ProgrammeRequirement(
            program=program,
            course_code=code,
            course_name=f"{code} NAME",
            programme_term=term,
            credit_hours=3,
            type=kind,
        )
        for kind, codes in (("Program Elective", slots), ("Mandatory", courses))
        for code in codes
    )


def _needs(course: str, *prerequisites: str, program: str = "QX") -> None:
    Prerequisite.objects.create(
        program=program, course_code=course, prerequisite_course_code=",".join(prerequisites)
    )


def _publish(
    slot: str,
    *codes: str,
    program: str = "QX",
    year: int = YEAR,
    term: int = 1,
    needs: str = "",
    sides: str = "MF",
) -> None:
    """The department publishes these courses for the slot this term."""
    for code in codes:
        elective, _ = ElectiveCourse.objects.get_or_create(
            programme=program,
            course_code=code,
            defaults={"course_name": f"{code} NAME", "prerequisites_csv": needs},
        )
        map_elective(
            sides=sides,
            academic_year=str(year),
            term=term,
            programme=program,
            placeholder_code=slot,
            elective=elective,
        )


def _student(
    sid: int = SID,
    *,
    program: str = "QX",
    section: str = "M",
    status: str = "ACTIVE",
    passed: Iterable[str] = (),
    studying: Iterable[str] = (),
    earned: int = 0,
) -> int:
    Student.objects.create(
        student_id=sid,
        registration_no=str(sid),
        program=program,
        section=section,
        status=status,
        total_earned_credits=earned,
    )
    for state, codes in (("passed", passed), ("studying", studying)):
        for code in codes:
            course, _ = Course.objects.get_or_create(course_code=code)
            StudentCourse.objects.create(student_id=sid, course=course, status=state)
    return sid


def _by_name(semester: int = 1, **mode: bool) -> list[str]:
    """The student's list with its slots by name; both recommenders must agree on it."""
    single = recommend_next_courses(SID, YEAR, semester, resolve_electives=False, **mode)
    assert batch_recommend([SID], "QX", YEAR, semester, **mode) == {SID: single}
    assert batch_recommend_multi_program([SID], YEAR, semester, **mode) == {SID: single}
    return single


def _snapshot():
    """What the scheduler is asked to build for the men of QX."""
    from scheduler.intake import build_snapshot

    Room.objects.create(
        room_code="QX-1", capacity=40, room_type="lecture", department="QX", section="M"
    )
    return build_snapshot(
        academic_year=str(YEAR), term=1, gender="M", programs=["QX"], default_capacity=25
    )


def _asked_for(snapshot) -> dict[int, set[str]]:
    codes = {offering.id: offering.course_code for offering in snapshot.offerings}
    return {int(d.student_id): {codes[o] for o in d.offering_ids} for d in snapshot.demand}


def _generate(program: str | list[str] = "QX", section: str | None = "M") -> dict:
    from core.services.timetable_generate import generate_workspace_scenario

    name = f"invented {program} {section}"
    return generate_workspace_scenario(
        YEAR, 1, program, section=section, scenario_name=name, run_autoplace=False
    )


def _seats(built: dict) -> dict[str, int]:
    return {row["course_code"]: row["total_students"] for row in built["section_plan"]}


def _unserved(built: dict) -> list[tuple[str, str, str, int]]:
    """The slots the timetable builder reports, as Section Planning names them."""
    keys = ("programme", "slot", "reason", "students")
    return sorted(tuple(row[key] for key in keys) for row in built["unserved_elective_slots"])


def _drafted(*built: dict) -> dict[int, list[str]]:
    """What each student is down for in these timetable drafts."""
    courses: dict[int, list[str]] = {}
    for sid, code in ScenarioStudentCourseRequest.objects.filter(
        scenario_id__in=[draft["scenario"]["id"] for draft in built]
    ).values_list("student_id", "course_code"):
        courses.setdefault(sid, []).append(code)
    return {sid: sorted(codes) for sid, codes in courses.items()}


# ── whole codes ─────────────────────────────────────────────────────────


def test_a_course_ranks_by_the_courses_that_ask_for_exactly_its_code() -> None:
    unlocks = count_unlocks(
        {"QX301": ["QX111"], "QX302": ["QX111", "QX112", "QX111"], "QX303": ["80(HOURS)"]}
    )

    assert (unlocks["QX111"], unlocks["QX112"]) == (2, 1)
    assert (unlocks["QX1"], unlocks["QX11"], unlocks["QX"]) == (0, 0, 0)


@pytest.mark.parametrize("strict", [False, True])
def test_a_slot_takes_no_place_from_a_course_that_opens_others(strict: bool) -> None:
    """Six due courses each open one later course and fill the 18 hours. QX1 opens
    none, however many courses ask for QX111 and QX112."""
    due = [f"QX30{n}" for n in range(1, 7)]
    _plan(slots=["QX1"], courses=due)
    _plan(courses=[f"QX40{n}" for n in range(1, 7)], term=7)
    for n, course in enumerate(due, 1):
        _needs(f"QX40{n}", course)
        _needs(course, "QX111", "QX112")
    _student(passed=["QX111", "QX112"])

    assert _by_name(strict_passed_only=strict) == due


# ── a slot nothing can fill leaves its hours ────────────────────────────

#: These and the slot QX1 fill the 18 hours. The slot QX9 is next in line, then QY401.
FIRST = ["QX301", "QX302", "QX303", "QX304", "QX305"]


@pytest.fixture
def two_empty_slots() -> None:
    _plan(slots=["QX1", "QX9"], courses=[*FIRST, "QY401", "QY402"])
    _student()


@pytest.mark.parametrize("strict", [False, True])
def test_a_slot_without_a_course_leaves_its_hours_to_a_real_one(
    two_empty_slots, strict: bool
) -> None:
    """QX1 goes, QX9 comes in its place and goes too, and QY401 is what they can take."""
    by_name = _by_name(strict_passed_only=strict)
    resolved = recommend_next_courses(SID, YEAR, 1, strict_passed_only=strict)

    assert by_name == ["QX1", *FIRST], "asked by name, the plan's slots stay"
    assert resolved == [*FIRST, "QY401"]


def test_a_student_with_nothing_but_an_empty_slot_is_shown_no_course() -> None:
    _plan(slots=["QX1"])
    _student()

    assert _by_name() == ["QX1"]
    assert recommend_next_courses(SID, YEAR, 1) == []


@pytest.mark.parametrize("program", ["QX", None])
def test_section_planning_plans_the_real_course_and_reports_both_slots(
    two_empty_slots, program: str | None
) -> None:
    demand = build_planning_demand(YEAR, 1, program, section="M")

    assert [(s.student_id, s.program, s.courses) for s in demand.students] == [
        (SID, "QX", (*FIRST, "QY401"))
    ]
    assert demand.dropped_slots == (
        ("QX", "QX1", "not_published", 1),
        ("QX", "QX9", "not_published", 1),
    )


@pytest.mark.parametrize("program", ["QX", None, ["QX", "QZ"]])
def test_the_counts_ask_for_the_real_course(two_empty_slots, program) -> None:
    wanted = Counter([*FIRST, "QY401"])

    assert build_aggregate_counts(YEAR, 1, program=program, resolve_electives=True) == (1, wanted)
    students, counts, courses = build_course_identity_aggregate_counts(
        YEAR, 1, program=program, resolve_electives=True
    )
    assert students == 1
    assert Counter({courses[key]["course_code"]: n for key, n in counts.items()}) == wanted
    by_name = build_aggregate_counts(YEAR, 1, program=program)[1]
    assert by_name == Counter(["QX1", *FIRST]), "asked by name, the plan's slots stay"


@pytest.mark.parametrize("program", ["QX", None])
def test_the_timetable_builder_plans_the_real_course_and_reports_both_slots(
    two_empty_slots, program: str | None
) -> None:
    """The builder and Section Planning drop the same slots and size the same courses."""
    for slot in ("QX1", "QX9"):
        _publish(slot, "QX481", needs="QX999")  # a course this student may not take yet

    built = _generate()
    planned = build_planning_demand(YEAR, 1, program, section="M")

    assert set(_seats(built)) == {*FIRST, "QY401"}
    assert _unserved(built) == [
        ("QX", "QX1", "no_eligible_course", 1),
        ("QX", "QX9", "no_eligible_course", 1),
    ]
    assert planned.dropped_slots == tuple(_unserved(built))
    assert set(planned.students[0].courses) == {*FIRST, "QY401"}


def test_the_scheduler_is_asked_for_the_real_course(two_empty_slots) -> None:
    assert _asked_for(_snapshot()) == {SID: {*FIRST, "QY401"}}


def test_the_batch_recommender_leaves_out_one_students_slots_only(two_empty_slots) -> None:
    other = _student(SID + 1)
    wanted = {SID: [*FIRST, "QX9"], other: ["QX1", *FIRST]}
    leave_out = {SID: {"QX1"}}

    assert batch_recommend([SID, other], "QX", YEAR, 1, leave_out=leave_out) == wanted
    assert batch_recommend_multi_program([SID, other], YEAR, 1, leave_out=leave_out) == wanted


def test_the_batch_recommender_puts_one_students_slots_last(two_empty_slots) -> None:
    """The courses fill the hours of the first student; the second one's list stays."""
    other = _student(SID + 1)
    wanted = {SID: [*FIRST, "QY401"], other: ["QX1", *FIRST]}
    put_last = {SID: {"QX1", "QX9"}}

    assert batch_recommend([SID, other], "QX", YEAR, 1, put_last=put_last) == wanted
    assert batch_recommend_multi_program([SID, other], YEAR, 1, put_last=put_last) == wanted


def test_recommending_again_ends_even_if_the_slot_comes_back() -> None:
    lists = {SID: ["QX1", "QX301"], SID + 1: ["QX302"]}
    asked = []

    def unfilled(recs: dict[int, list[str]]) -> dict[int, dict[str, str]]:
        return {sid: {"QX1": "not_published"} for sid, codes in recs.items() if "QX1" in codes}

    def recommend(student_ids: list[int], *, leave_out) -> dict[int, list[str]]:
        assert len(asked) < 3, "asked without end"
        asked.append((student_ids, dict(leave_out)))
        return {sid: ["QX1", "QX301", "QX303"] for sid in student_ids}

    left_out = leave_out_unfillable_slots(lists, unfilled, recommend)

    assert left_out == {SID: {"QX1": "not_published"}}
    assert lists == {SID: ["QX301", "QX303"], SID + 1: ["QX302"]}
    assert asked == [([SID], {SID: {"QX1"}})]


# ── a course of its own for every slot ──────────────────────────────────


def test_every_slot_gets_a_course_of_its_own() -> None:
    """QX2 has only QX481, so QX1 takes QX482; nothing is left for QX3."""
    _plan(slots=["QX1", "QX2", "QX3"])
    _publish("QX1", "QX481", "QX482")
    _publish("QX2", "QX481")
    _publish("QX3", "QX481")
    _student()
    trace = ElectiveTrace()

    resolved = resolve_elective_recommendations(
        {SID: ["QX1", "QX2", "QX3"]}, year=YEAR, semester=1, program="QX", trace=trace
    )

    assert resolved == {SID: ["QX482", "QX481"]}
    assert trace.picks == Counter([("QX", "QX1", "QX482"), ("QX", "QX2", "QX481")])
    assert trace.dropped == Counter([("QX", "QX3", "courses_exhausted")])
    assert recommend_next_courses(SID, YEAR, 1) == ["QX482", "QX481"]


@pytest.mark.parametrize(("held", "left"), [("passed", ["QX482"]), ("studying", [])])
def test_a_slot_never_gives_a_course_the_student_passed_or_is_taking(
    held: str, left: list[str]
) -> None:
    """Whoever takes QX481 now takes it for QX1, and only QX2 is left to them."""
    _plan(slots=["QX1", "QX2"])
    _publish("QX1", "QX481", "QX482")
    _publish("QX2", "QX481")
    _student(**{held: ["QX481"]})

    assert recommend_next_courses(SID, YEAR, 1) == left
    demand = build_planning_demand(YEAR, 1, "QX", section="M")
    assert demand.students[0].courses == tuple(left)
    assert demand.dropped_slots == (("QX", "QX2", "no_eligible_course", 1),)


def test_a_slot_never_gives_a_course_the_student_is_recommended_anyway() -> None:
    """QX481 is a course of the plan and is published for both slots."""
    _plan(slots=["QX1", "QX2"], courses=["QX481"])
    _publish("QX1", "QX481", "QX482")
    _publish("QX2", "QX481")
    _student()

    assert _by_name() == ["QX1", "QX2", "QX481"]
    assert recommend_next_courses(SID, YEAR, 1) == ["QX482", "QX481"]
    demand = build_planning_demand(YEAR, 1, "QX", section="M")
    assert demand.students[0].courses == ("QX482", "QX481")
    assert _asked_for(_snapshot()) == {SID: {"QX481", "QX482"}}
    assert _seats(_generate()) == {"QX481": 1, "QX482": 1}


def test_the_scheduler_counts_one_course_for_each_slot() -> None:
    """Both courses are published for both slots: the student takes one for each."""
    _plan(slots=["QX1", "QX2"])
    _publish("QX1", "QX481", "QX482")
    _publish("QX2", "QX481", "QX482")
    _student()

    assert _asked_for(_snapshot()) == {SID: {"QX481", "QX482"}}


def test_the_order_students_come_in_changes_nobodys_course() -> None:
    _plan(slots=["QX1"])
    _publish("QX1", "QX481", "QX482")
    lists = {_student(SID + n): ["QX1"] for n in range(2)}
    wanted = {SID: ["QX481"], SID + 1: ["QX482"]}

    for students in (list(lists), list(reversed(lists))):
        resolved = resolve_elective_recommendations(
            {sid: lists[sid] for sid in students}, year=YEAR, semester=1, program="QX"
        )
        assert resolved == wanted
        assert list(resolved) == students, "and they stay in it"


# ── a slot whose courses are not published ──────────────────────────────


@pytest.mark.parametrize(
    ("passed", "wanted"),
    [
        ([], [*FIRST, "QY401"]),
        (["QY401", "QY402"], [*FIRST, "QX1"]),
        (["QX305", "QY401", "QY402"], [*FIRST[:4], "QX1", "QX9"]),
    ],
)
def test_a_draft_keeps_an_unpublished_slot_by_name_in_the_hours_left_over(
    passed: list[str], wanted: list[str]
) -> None:
    """The courses the student can take come first, then the slots in their own rank."""
    _plan(slots=["QX1", "QX9"], courses=[*FIRST, "QY401", "QY402"])
    _student(passed=passed)

    built = _generate()

    assert _drafted(built) == {SID: sorted(wanted)}
    assert _seats(built) == dict.fromkeys(wanted, 1)
    assert _unserved(built) == [], "not known yet, so nothing is missing"


def test_a_slot_with_an_invalid_publication_stands_by_name_and_is_reported() -> None:
    _plan(slots=["QX1"], courses=["QX301"])
    _publish("QX1", "QX481")
    ElectiveCourse.objects.update(credit_hours=4)  # the slot has 3
    _student()

    built = _generate()

    assert _seats(built) == {"QX1": 1, "QX301": 1}
    assert _unserved(built) == [("QX", "QX1", "invalid_mapping", 1)]


def test_a_draft_reads_the_base_programmes_publications() -> None:
    _plan(slots=["QX1"], courses=["QX301"], program="QX2")
    _publish("QX1", "QX481", program="QX")
    _student(program="QX2")

    assert _seats(_generate("QX2")) == {"QX301": 1, "QX481": 1}


def test_a_draft_knows_the_hours_an_elective_asks_for() -> None:
    """The slot is filled for the student with 90 hours; the other takes QY401 instead."""
    _plan(slots=["QX1"], courses=[*FIRST, "QY401"])
    _publish("QX1", "QX481", needs="90(HOURS)")
    ready, early = _student(earned=90), _student(SID + 1, earned=89)

    built = _generate()

    assert _drafted(built) == {
        ready: [*FIRST, "QX481"],
        early: [*FIRST, "QY401"],
    }
    assert _unserved(built) == [("QX", "QX1", "no_eligible_course", 1)]


def test_a_student_has_the_same_courses_in_section_planning_and_in_the_draft() -> None:
    """QX1 has two courses, QX2 and QX3 one of these, QX4 one that needs QX999, QX5 one
    that is not valid (4 hours, the slot has 3) and QX6 none. QX2's own plan has QX1 and
    QX6, with what QX publishes for them."""
    _plan(
        slots=["QX1", "QX2", "QX3", "QX4", "QX5", "QX6"],
        courses=["QX301", "QX302", "QY401", "QY402", "QY403"],
    )
    _plan(slots=["QX1", "QX6"], courses=["QX301"], program="QX2")
    _publish("QX1", "QX481", "QX482")
    for slot in ("QX2", "QX3"):
        _publish(slot, "QX481")
    _publish("QX4", "QX483", needs="QX999")
    _publish("QX5", "QX484")
    ElectiveCourse.objects.filter(course_code="QX484").update(credit_hours=4)
    rows = [
        # programme, section, passed, courses, slots by name
        ("QX", "M", "", "QX301 QX302 QX481 QX482 QY401 QY402", ""),
        ("QX", "M", "QY401 QY402", "QX301 QX302 QX481 QX482 QY403", "QX5"),
        ("QX", "M", "QX482 QY401 QY402 QY403", "QX301 QX302 QX481", "QX5 QX6"),
        ("QX", "F", "QX999 QY401 QY402 QY403", "QX301 QX302 QX481 QX482 QX483", "QX5"),
        ("QX2", "M", "", "QX301 QX481", "QX6"),
        ("QX2", "F", "", "QX301 QX481", "QX6"),
        ("QX2", "M", "", "QX301 QX482", "QX6"),
    ]
    courses, drafted = {}, {}
    for n, (program, section, passed, real, by_name) in enumerate(rows):
        sid = _student(SID + n, program=program, section=section, passed=passed.split())
        courses[sid] = real.split()
        drafted[sid] = sorted([*real.split(), *by_name.split()])

    def planned(*programs: str | None) -> dict[int, list[str]]:
        return {
            student.student_id: sorted(student.courses)
            for program in programs
            for section in "MF"
            for student in build_planning_demand(YEAR, 1, program, section=section).students
        }

    assert planned("QX", "QX2") == courses
    assert planned(None) == courses
    men = _generate("QX", "M")
    others = [_generate("QX", "F"), _generate("QX2", "M"), _generate("QX2", "F")]
    assert _drafted(men, *others) == drafted
    assert _drafted(_generate(["QX", "QX2"], None)) == drafted
    assert _asked_for(_snapshot()) == {sid: set(courses[sid]) for sid in (SID, SID + 1, SID + 2)}
    assert _unserved(men) == [
        row
        for row in build_planning_demand(YEAR, 1, "QX", section="M").dropped_slots
        if row[2] != "not_published"
    ]


# ── the hours of a term ─────────────────────────────────────────────────


@pytest.mark.parametrize(("semester", "hours"), [(1, 18), (2, 18), (3, 9), (0, 18)])
def test_a_list_may_hold_the_hours_its_term_allows(semester: int, hours: int) -> None:
    assert recommended_credit_limit(semester) == hours


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize(("semester", "courses"), [(1, 6), (3, 3)])
def test_a_summer_list_stops_at_nine_hours(semester: int, courses: int, strict: bool) -> None:
    due = [f"QX30{n}" for n in range(1, 8)]
    _plan(slots=["QX1"], courses=due)
    _student()

    by_name = _by_name(semester, strict_passed_only=strict)

    assert by_name == ["QX1", *due][:courses]
    resolved = recommend_next_courses(SID, YEAR, semester, strict_passed_only=strict)
    assert resolved == due[:courses], "the hours of the empty slot are filled to the same limit"
    if not strict:
        demand = build_planning_demand(YEAR, semester, "QX", section="M")
        assert demand.students[0].courses == tuple(due[:courses])


# ── who will come ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "status",
    [
        "DISMISSED DUE TO ABSENCE",
        "DISMISSED -TIME LIMIT-",
        "Dismissed - academic warning",
        "FINAL WITHDRAWN",
        "  final \t withdrawn ",
        "cancel admission",
        "GRADUATED",
        "BACHELOR OF SCIENCE",
    ],
)
def test_a_student_who_left_is_no_demand(status: str) -> None:
    assert not counts_as_demand(status)


@pytest.mark.parametrize(
    "status",
    [
        None,
        "",
        "ACTIVE",
        "ACTIVE WITH ACADEMIC WARNING 1",
        "GRADUATION EXPECTED",
        "FAIL IN LAST TERM",
        "EXCUSED WITHDRAWN",
        "WITHDRAWN SEMESTER",
        "VISITOR TO ANOTHER UNIVERSITY",
        "A STATUS NOBODY HAS SEEN YET",
    ],
)
def test_every_other_student_is_demand(status: str | None) -> None:
    assert counts_as_demand(status)


@pytest.fixture
def people() -> dict[str, int]:
    """All are due QX301 and have to pass QX201, which they are taking now."""
    _plan(courses=["QX301"])
    _needs("QX301", "QX201")
    rows = {
        "here": ("M", "ACTIVE"),
        "status not recorded": ("M", ""),
        "on leave": ("M", "EXCUSED WITHDRAWN"),
        "left": ("M", "DISMISSED DUE TO ABSENCE"),
        "woman": ("F", "ACTIVE"),
        "woman who left": ("F", "FINAL WITHDRAWN"),
        "no section": ("", "ACTIVE"),
        "no section, left": ("", "cancel admission"),
    }
    return {
        who: _student(SID + n, section=section, status=status, studying=["QX201"])
        for n, (who, (section, status)) in enumerate(rows.items())
    }


@pytest.mark.parametrize("program", ["QX", None])
def test_section_planning_counts_who_left_and_plans_nothing_for_them(
    people, program: str | None
) -> None:
    """Each student is in the plan or in exactly one of the two counts."""
    men = build_planning_demand(YEAR, 1, program, section="M")
    women = build_planning_demand(YEAR, 1, program, section="F")

    assert [s.student_id for s in men.students] == [
        people["here"],
        people["status not recorded"],
        people["on leave"],
    ]
    assert (men.no_section, men.left_students) == (1, 2)
    assert [s.student_id for s in women.students] == [people["woman"]]
    assert (women.no_section, women.left_students) == (1, 2)


def test_the_counts_leave_out_who_left(people) -> None:
    for program in ("QX", None):
        for section, students in ((None, 5), ("M", 3), ("F", 1)):
            wanted = (students, Counter({"QX301": students}))
            assert build_aggregate_counts(YEAR, 1, program=program, section=section) == wanted
            identity = build_course_identity_aggregate_counts(
                YEAR, 1, program=program, section=section
            )
            assert (identity[0], sum(identity[1].values())) == (students, students)


def test_the_timetable_builder_plans_no_seat_for_who_left(people) -> None:
    built = _generate()

    assert built["student_summary"]["total"] == 3
    assert _seats(built) == {"QX301": 3}


def test_the_scheduler_leaves_out_who_left_and_who_is_on_leave(people) -> None:
    from scheduler.readiness import assess

    snapshot = _snapshot()

    assert set(_asked_for(snapshot)) == {people["here"], people["status not recorded"]}
    assert snapshot.excluded_withdrawn == 2
    (said,) = [f for f in assess(snapshot).findings if f.code == "WITHDRAWN_STUDENTS_EXCLUDED"]
    assert "2 student(s)" in said.message and "that they left" in said.message


def test_who_lists_students_still_names_everybody(people) -> None:
    everybody = sorted(people.values())

    assert sorted(get_student_ids("QX")) == everybody
    assert sorted(get_student_ids("QX", "M")) == sorted(
        people[who] for who in ("here", "status not recorded", "on leave", "left")
    )
    assert sorted(get_student_ids(demand_only=True)) == sorted(
        sid for who, sid in people.items() if "left" not in who
    )
    report = run_shortfall_analysis(YEAR, 1, ["QX"])
    assert sorted(s["student_id"] for s in report["shortfall_students"]) == everybody
    for sid in everybody:
        assert recommend_next_courses(sid, YEAR, 1) == ["QX301"], "their own page"


def test_the_batch_workbook_counts_one_group_of_students(people) -> None:
    """In "N of COUNT still studying", N leaves out the students COUNT leaves out."""
    from openpyxl import load_workbook

    from core.services.batch_export import export_batch_recommender_xlsx

    students, counts = build_aggregate_counts(YEAR, 1, program="QX")
    path = export_batch_recommender_xlsx(YEAR, 1, "QX", None, students, counts)
    try:
        sheet = load_workbook(path).worksheets[0]
        words = [str(cell.value) for row in sheet.iter_rows() for cell in row if cell.value]
    finally:
        path.unlink()

    assert "1 prerequisites (5 of 5 still studying)" in words
    assert "5 of 5 students still studying" in words


# ── the shortfall report ────────────────────────────────────────────────


def _slot_in_report(semester: int = 1, *, program: str = "QX", year: int = YEAR) -> tuple:
    """What the report says of the student's slot QX1: (recoverable, blocked)."""
    (student,) = run_shortfall_analysis(year, semester, [program])["shortfall_students"]
    return (
        [c for c in student["recoverable_courses"] if c.startswith("QX1")],
        [tuple(b) for b in student["blocked_courses"] if b[0] == "QX1"],
    )


def test_the_shortfall_report_reads_the_publications_of_its_own_term() -> None:
    """QX1 is a term-6 slot: 1448/1 does not recommend it, the report speaks of it."""
    _plan(slots=["QX1"], term=6)
    _student()
    _publish("QX1", "QX481", term=2)
    _publish("QX1", "QX482", year=YEAR - 1)
    not_published = ([], [("QX1", "not published for this term")])

    assert _slot_in_report(1) == not_published
    assert _slot_in_report(0) == not_published, "no term chosen yet"

    _publish("QX1", "QX483", "QX484", term=1)

    assert _slot_in_report(1) == (["QX1 (QX483/QX484)"], [])


def test_the_shortfall_report_reads_the_publications_of_each_students_side() -> None:
    """The men can still take QX481. The women's list is not typed yet, and a student without a
    side has none."""
    _plan(slots=["QX1"], term=6)
    for number, side in enumerate(("M", "F", "")):
        _student(SID + number, section=side)
    _publish("QX1", "QX481", sides="M")
    found = {
        one["student_id"] - SID: (one["recoverable_courses"], one["blocked_courses"])
        for one in run_shortfall_analysis(YEAR, 1, ["QX"])["shortfall_students"]
    }
    not_published = ([], [("QX1", "not published for this term")])
    assert found == {0: (["QX1 (QX481)"], []), 1: not_published, 2: not_published}


def test_the_shortfall_report_knows_the_base_programmes_publications() -> None:
    """A QX2 student's slot is filled from QX's publication, as everywhere else."""
    _plan(slots=["QX1"], term=6, program="QX2")
    _student(program="QX2")

    assert _slot_in_report(program="QX2") == ([], [("QX1", "not published for this term")])

    _publish("QX1", "QX481", program="QX")

    assert _slot_in_report(program="QX2") == (["QX1 (QX481)"], [])


def test_the_shortfall_report_offers_only_courses_open_to_the_student() -> None:
    """QX481 is passed, QX482 is on this term's list, QX483 needs a course not passed."""
    _plan(slots=["QX1"], term=6)
    _plan(courses=["QX482"])
    _student(passed=["QX481"])
    _publish("QX1", "QX481", "QX482")
    _publish("QX1", "QX483", needs="QX999")

    assert _slot_in_report() == ([], [("QX1", "no eligible elective courses")])

    ElectiveCourse.objects.filter(course_code="QX483").update(credit_hours=4)  # the slot has 3

    assert _slot_in_report() == ([], [("QX1", "mapping is invalid")])


def test_a_slot_without_a_course_for_the_student_is_no_hours_in_the_report() -> None:
    """Three courses and the slot are the 12 hours of the minimum. In 1448/2 the slot's
    only course is not open to the student; what 1448/1 publishes does not help."""
    _plan(slots=["QX1"], courses=["QX301", "QX302", "QX303"], term=6)
    _student()
    _publish("QX1", "QX481", term=1)
    _publish("QX1", "QX482", term=2, needs="QX999")

    (student,) = run_shortfall_analysis(YEAR, 2, ["QX"])["shortfall_students"]

    assert student["recommended_credits"] == 9
    assert student["recommended_courses"] == ["QX301", "QX302", "QX303"]
    assert student["blocked_courses"] == [("QX1", "no eligible elective courses")]
    assert student["recoverable_courses"] == []

    this_term = TermElective.objects.filter(term=2)
    _publish("QX1", "QX483", term=2)
    assert run_shortfall_analysis(YEAR, 2, ["QX"])["shortfall_count"] == 0, "a course of 3 hours"
    this_term.delete()
    assert run_shortfall_analysis(YEAR, 2, ["QX"])["shortfall_count"] == 0, "not known yet"


def test_the_report_counts_an_elective_with_the_hours_of_its_slot() -> None:
    """The slot has 4 hours. QX481 is a course of the plan as well, later and with 3."""
    _plan(slots=["QX1"], courses=["QX301", "QX302"], term=6)
    _plan(courses=["QX481"], term=8)
    _publish("QX1", "QX481", term=2)
    ProgrammeRequirement.objects.filter(course_code="QX1").update(credit_hours=4)
    ElectiveCourse.objects.update(credit_hours=4)
    _student()

    (student,) = run_shortfall_analysis(YEAR, 2, ["QX"])["shortfall_students"]

    assert student["recommended_credits"] == 10
    assert student["recommended_courses"] == ["QX481", "QX301", "QX302"]
    assert (student["blocked_courses"], student["recoverable_courses"]) == ([], [])


def test_the_report_counts_the_hours_of_each_students_own_plan() -> None:
    """The three courses have 4 hours each in QX's plan, a full list, and 3 in QZ's."""
    courses = ["QX301", "QX302", "QX303"]
    _plan(courses=courses)
    ProgrammeRequirement.objects.update(credit_hours=4)
    _plan(courses=courses, program="QZ")
    _student()
    other = _student(SID + 1, program="QZ")

    short = run_shortfall_analysis(YEAR, 1, ["QX", "QZ"])["shortfall_students"]

    assert [(s["student_id"], s["recommended_credits"]) for s in short] == [(other, 9)]


def test_the_report_tells_each_student_of_their_own_plan_and_courses() -> None:
    """QX301 needs two courses in QX's plan and another one in QZ's, which alone has QX303.
    Each programme publishes a course of its own for the slot."""
    _plan(courses=["QX301", "QX302", "QX304"])
    _plan(courses=["QX301", "QX303"], program="QZ")
    for program, elective in (("QX", "QX481"), ("QZ", "QX482")):
        _plan(slots=["QX1"], term=6, program=program)
        _publish("QX1", elective, program=program)
    _needs("QX301", "QX102")
    _needs("QX301", "QX101")
    _needs("QX302", "90 (HOURS)")
    _needs("QX301", "QX103", program="QZ")
    one = _student(passed=["QX304"], earned=30)
    two = _student(SID + 1, studying=["QX102", "QX304"], earned=60)
    three = _student(SID + 2, program="QZ", passed=["QX101"], earned=95)
    failed = Course.objects.get(course_code="QX102")
    StudentCourse.objects.create(student_id=one, course=failed, status="failed")

    short = run_shortfall_analysis(YEAR, 1, ["QX", "QZ"])["shortfall_students"]

    assert {s["student_id"]: (s["program"], s["earned_credits"]) for s in short} == {
        one: ("QX", 30),
        two: ("QX", 60),
        three: ("QZ", 95),
    }
    assert {s["student_id"]: s["blocked_courses"] for s in short} == {
        one: [("QX301", "QX101, QX102"), ("QX302", "90 (HOURS) (have 30+0)")],
        two: [("QX301", "QX101"), ("QX302", "90 (HOURS) (have 60+0)")],
        three: [("QX301", "QX103")],
    }
    assert {s["student_id"]: s["recommended_courses"] for s in short} == {
        one: [],
        two: [],
        three: ["QX303"],
    }
    assert {s["student_id"]: s["studying_courses"] for s in short if s["studying_courses"]} == {
        two: ["QX304"]
    }
    assert {s["student_id"]: s["recoverable_courses"] for s in short} == {
        one: ["QX1 (QX481)"],
        two: ["QX1 (QX481)"],
        three: ["QX1 (QX482)"],
    }


def test_the_report_asks_the_database_no_more_for_more_students() -> None:
    """Two students or six, in the same two programmes. Everybody is recommended a course
    and an elective, and has two courses and two slots that are blocked."""
    for program in ("QX", "QZ"):
        _plan(slots=["QX1"], courses=["QX303"], program=program)
        _publish("QX1", "QX481", program=program)
        _plan(slots=["QX2", "QX3"], courses=["QX301", "QX302"], program=program, term=6)
        _publish("QX2", "QX482", program=program, needs="QX999")
        _needs("QX301", "QX101", program=program)
        _needs("QX302", "90 (HOURS)", program=program)

    def queries(students: int) -> int:
        with CaptureQueriesContext(connection) as asked:
            report = run_shortfall_analysis(YEAR, 1, ["QX", "QZ"])
        found = [
            (len(s["recommended_courses"]), len(s["blocked_courses"]))
            for s in report["shortfall_students"]
        ]
        assert found == [(2, 4)] * students
        return len(asked)

    for n, program in enumerate(("QX", "QZ")):
        _student(SID + n, program=program, passed=["QX102"], studying=["QX103"])
    two = queries(2)
    for n, program in enumerate(("QX", "QZ") * 2, start=2):
        _student(SID + n, program=program, passed=["QX102"], studying=["QX103"])

    assert queries(6) == two


def test_a_full_summer_list_is_no_shortfall() -> None:
    """The slot QX1 comes first; without a course it leaves its hours to the next one."""
    _plan(slots=["QX1"], courses=[f"QX30{n}" for n in range(1, 8)])
    _publish("QX1", "QX481", term=3, needs="QX999")
    _student()

    def short(semester: int, **kwargs) -> tuple[int, int]:
        report = run_shortfall_analysis(YEAR, semester, ["QX"], **kwargs)
        return report["min_credits"], report["shortfall_count"]

    assert short(1) == (12, 0)
    assert short(3) == (9, 0)
    assert short(3, min_credits=12) == (12, 1), "a threshold that is asked for is used"
