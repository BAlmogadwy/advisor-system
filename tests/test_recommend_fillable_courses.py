"""Students are recommended courses they can take; demand is the students who will come.

- A course ranks by the courses that ask for exactly its code: the elective slot QX1
  gains nothing from a prerequisite QX111.
- A slot no course can fill for a student leaves its hours to the next course in line,
  wherever slots become courses, and is still reported.
- Every slot gets a course of its own, never one the student has passed, is taking now
  or is recommended anyway.
- A list holds 18 hours at most, in the summer term 9.
- A student who left is no demand; whoever lists students still names them.
- The shortfall report reads the elective publications of its own year and term.

The programme QX, its courses and its students are invented.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

import pytest

from core.models import (
    Course,
    ElectiveCourse,
    ElectiveTermMapping,
    Prerequisite,
    ProgrammeRequirement,
    Room,
    Student,
    StudentCourse,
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


def _needs(course: str, *prerequisites: str) -> None:
    Prerequisite.objects.create(
        program="QX", course_code=course, prerequisite_course_code=",".join(prerequisites)
    )


def _publish(
    slot: str, *codes: str, program: str = "QX", year: int = YEAR, term: int = 1, needs: str = ""
) -> None:
    """The department publishes these courses for the slot this term."""
    for code in codes:
        elective, _ = ElectiveCourse.objects.get_or_create(
            programme=program,
            course_code=code,
            defaults={"course_name": f"{code} NAME", "prerequisites_csv": needs},
        )
        ElectiveTermMapping.objects.create(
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
) -> int:
    Student.objects.create(
        student_id=sid, registration_no=str(sid), program=program, section=section, status=status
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


def _generate(**scope) -> dict:
    from core.services.timetable_generate import generate_workspace_scenario

    return generate_workspace_scenario(
        YEAR, 1, "QX", section="M", scenario_name="invented", run_autoplace=False, **scope
    )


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

    assert {row["course_code"] for row in built["section_plan"]} == {*FIRST, "QY401"}
    dropped = [
        (r["programme"], r["slot"], r["reason"], r["students"])
        for r in built["unserved_elective_slots"]
    ]
    assert sorted(dropped) == [
        ("QX", "QX1", "no_eligible_course", 1),
        ("QX", "QX9", "no_eligible_course", 1),
    ]
    assert planned.dropped_slots == tuple(sorted(dropped))
    assert set(planned.students[0].courses) == {*FIRST, "QY401"}


def test_the_scheduler_is_asked_for_the_real_course(two_empty_slots) -> None:
    assert _asked_for(_snapshot()) == {SID: {*FIRST, "QY401"}}


def test_the_batch_recommender_leaves_out_one_students_slots_only(two_empty_slots) -> None:
    other = _student(SID + 1)
    wanted = {SID: [*FIRST, "QX9"], other: ["QX1", *FIRST]}
    leave_out = {SID: {"QX1"}}

    assert batch_recommend([SID, other], "QX", YEAR, 1, leave_out=leave_out) == wanted
    assert batch_recommend_multi_program([SID, other], YEAR, 1, leave_out=leave_out) == wanted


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


@pytest.mark.parametrize("held", ["passed", "studying"])
def test_a_slot_never_gives_a_course_the_student_passed_or_is_taking(held: str) -> None:
    _plan(slots=["QX1", "QX2"])
    _publish("QX1", "QX481", "QX482")
    _publish("QX2", "QX481")
    _student(**{held: ["QX481"]})

    assert recommend_next_courses(SID, YEAR, 1) == ["QX482"]
    demand = build_planning_demand(YEAR, 1, "QX", section="M")
    assert demand.students[0].courses == ("QX482",)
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
    built = _generate()
    assert {r["course_code"]: r["total_students"] for r in built["section_plan"]} == {
        "QX481": 1,
        "QX482": 1,
    }


def test_the_scheduler_counts_one_course_for_each_slot() -> None:
    """Both courses are published for both slots: the student takes one for each."""
    _plan(slots=["QX1", "QX2"])
    _publish("QX1", "QX481", "QX482")
    _publish("QX2", "QX481", "QX482")
    _student()

    assert _asked_for(_snapshot()) == {SID: {"QX481", "QX482"}}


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
    assert [(r["course_code"], r["total_students"]) for r in built["section_plan"]] == [
        ("QX301", 3)
    ]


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


def test_a_full_summer_list_is_no_shortfall() -> None:
    _plan(courses=[f"QX30{n}" for n in range(1, 8)])
    _student()

    def short(semester: int, **kwargs) -> tuple[int, int]:
        report = run_shortfall_analysis(YEAR, semester, ["QX"], **kwargs)
        return report["min_credits"], report["shortfall_count"]

    assert short(1) == (12, 0)
    assert short(3) == (9, 0)
    assert short(3, min_credits=12) == (12, 1), "a threshold that is asked for is used"
