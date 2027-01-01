"""
Tests for core.services.exam_timetable

Fixture: 3 students, 4 courses, overlapping enrolments.
  s1: EX101, EX102            → EX101-EX102 conflict (weight 2)
  s2: EX101, EX102, EX201     → +EX101-EX201, +EX102-EX201 (weight 1 each)
  s3: EX201, EX301            → EX201-EX301 (weight 1)
"""

import json

import pytest

from core.models import (
    Course,
    ExamTimetableRun,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
)
from core.services.exam_timetable import (
    _build_qa,
    build_conflict_graph,
    build_enrolled_sets,
    build_exam_timetable,
    build_plan_term_buckets,
    check_bucket_feasibility,
    export_exam_timetable_xlsx,
    schedule,
)
from tests.exam_source_factory import EXAM_TERM

pytestmark = pytest.mark.django_db


def _enrol_scraped(student, course, label="M1", name="") -> None:
    section, _ = TermSection.objects.get_or_create(
        academic_year=EXAM_TERM.year,
        term=EXAM_TERM.term,
        course_key=course.course_code,
        section=label,
        defaults={
            "course_code": course.course_code,
            "course_number": course.course_code[-3:],
            "course_name": name,
        },
    )
    StudentTermSection.objects.create(
        student_id=student.student_id,
        term_section=section,
        academic_year=EXAM_TERM.year,
        term=EXAM_TERM.term,
        source="scraper_timetable",
    )


def _setup_fixture() -> None:
    """Create 3 students and 4 courses with actual scraped timetable links."""
    s1 = Student.objects.create(student_id=990001, program="TESTPROG", section="M")
    s2 = Student.objects.create(student_id=990002, program="TESTPROG", section="M")
    s3 = Student.objects.create(student_id=990003, program="TESTPROG", section="M")

    c1 = Course.objects.create(course_code="EX101", credit_hours=3)
    c2 = Course.objects.create(course_code="EX102", credit_hours=3)
    c3 = Course.objects.create(course_code="EX201", credit_hours=3)
    c4 = Course.objects.create(course_code="EX301", credit_hours=2)

    StudentCourse.objects.create(student=s1, course=c1, status="studying", actual_term="")
    StudentCourse.objects.create(student=s1, course=c2, status="studying", actual_term="")
    StudentCourse.objects.create(student=s2, course=c1, status="studying", actual_term="")
    StudentCourse.objects.create(student=s2, course=c2, status="studying", actual_term="")
    StudentCourse.objects.create(student=s2, course=c3, status="studying", actual_term="")
    StudentCourse.objects.create(student=s3, course=c3, status="studying", actual_term="")
    StudentCourse.objects.create(student=s3, course=c4, status="studying", actual_term="")
    for student, course in [(s1, c1), (s1, c2), (s2, c1), (s2, c2), (s2, c3), (s3, c3), (s3, c4)]:
        _enrol_scraped(student, course)


def test_build_enrolled_sets() -> None:
    _setup_fixture()
    enrolled = build_enrolled_sets(of=EXAM_TERM)

    assert len(enrolled) == 4
    assert enrolled["EX101"] == {990001, 990002}
    assert enrolled["EX102"] == {990001, 990002}
    assert enrolled["EX201"] == {990002, 990003}
    assert enrolled["EX301"] == {990003}


def test_build_enrolled_sets_does_not_fill_partial_scraped_snapshot_from_studying_courses() -> None:
    _setup_fixture()
    StudentTermSection.objects.exclude(student_id=990001, term_section__course_key="EX101").delete()

    enrolled = build_enrolled_sets(of=EXAM_TERM)

    assert enrolled == {"EX101": {990001}}


def test_build_enrolled_sets_splits_same_code_by_program_course_name() -> None:
    course = Course.objects.create(course_code="DUP101", credit_hours=3)
    s1 = Student.objects.create(student_id=991001, program="P1", section="M")
    s2 = Student.objects.create(student_id=991002, program="P2", section="M")
    StudentCourse.objects.create(student=s1, course=course, status="studying")
    StudentCourse.objects.create(student=s2, course=course, status="studying")
    _enrol_scraped(s1, course, "M1", "First Course")
    _enrol_scraped(s2, course, "M2", "Second Course")
    ProgrammeRequirement.objects.create(
        program="P1",
        course_code="DUP101",
        course_name="First Course",
        programme_term=1,
    )
    ProgrammeRequirement.objects.create(
        program="P2",
        course_code="DUP101",
        course_name="Second Course",
        programme_term=2,
    )

    enrolled = build_enrolled_sets(of=EXAM_TERM)

    assert enrolled["DUP101 (1)"] == {991001}
    assert enrolled["DUP101 (2)"] == {991002}


def test_build_conflict_graph() -> None:
    _setup_fixture()
    enrolled = build_enrolled_sets(of=EXAM_TERM)
    conflicts, adj = build_conflict_graph(enrolled)

    # EX101-EX102: shared by s1 + s2 → weight 2
    assert adj["EX101"]["EX102"] == 2
    assert adj["EX102"]["EX101"] == 2

    # EX101-EX201: shared by s2 → weight 1
    assert adj["EX101"]["EX201"] == 1

    # EX102-EX201: shared by s2 → weight 1
    assert adj["EX102"]["EX201"] == 1

    # EX201-EX301: shared by s3 → weight 1
    assert adj["EX201"]["EX301"] == 1

    # EX101-EX301: no overlap
    assert "EX301" not in adj.get("EX101", {})

    # Conflict list should have 4 edges total
    assert len(conflicts) == 4


def test_schedule_no_conflicts() -> None:
    _setup_fixture()
    enrolled = build_enrolled_sets(of=EXAM_TERM)
    _conflicts, adj = build_conflict_graph(enrolled)

    slots = [
        {"index": 0, "day": "Sun", "period": "08:00-10:00"},
        {"index": 1, "day": "Sun", "period": "10:30-12:30"},
        {"index": 2, "day": "Mon", "period": "08:00-10:00"},
        {"index": 3, "day": "Mon", "period": "10:30-12:30"},
        {"index": 4, "day": "Tue", "period": "08:00-10:00"},
        {"index": 5, "day": "Tue", "period": "10:30-12:30"},
    ]

    course_list = sorted(enrolled.keys())
    result = schedule(course_list, adj, slots)

    assert len(result) == 4

    # Verify no two conflicting courses share the same slot
    course_slot = {e["course_code"]: e["slot_index"] for e in result}
    for a, neighbours in adj.items():
        for b in neighbours:
            assert course_slot.get(a) != course_slot.get(b), (
                f"Conflict: {a} and {b} share slot {course_slot.get(a)}"
            )


def test_build_exam_timetable_full() -> None:
    """End-to-end: build, persist, and validate."""
    _setup_fixture()

    result = build_exam_timetable(
        label="Test Run",
        days=["Sun", "Mon", "Tue"],
        periods=["08:00-10:00", "10:30-12:30"],
        of=EXAM_TERM,
    )

    # Basic structure
    assert result["courses_count"] == 4
    assert result["students_count"] == 3
    assert result["conflicts_count"] == 4
    assert len(result["slots"]) == 6  # 3 days × 2 periods
    assert len(result["schedule"]) == 4

    # QA: zero same-slot conflicts
    assert result["qa"]["conflict_count"] == 0
    assert result["qa"]["same_slot_conflicts"] == []
    assert result["qa"]["max_per_day"] == 2
    assert "students_over_limit_per_day" in result["qa"]

    # Persisted in DB
    run_id = result["run_id"]
    run = ExamTimetableRun.objects.get(id=run_id)
    assert run.label == "Test Run"
    stored = json.loads(run.result_json)
    assert stored["courses_count"] == 4
    assert stored["qa"]["conflict_count"] == 0


# ── Programme-plan term bucket tests ──────────────────────────


def _setup_bucket_fixture() -> None:
    """Create fixture with ProgrammeRequirement mappings.

    Programme "AI":
      Term 1: EX101, EX102       (2 courses)
      Term 2: EX201              (1 course)
    Programme "DS":
      Term 1: EX101              (shared with AI term 1)
      Term 2: EX301              (1 course)

    So EX101 belongs to buckets (AI, 1) and (DS, 1) — multi-bucket.
    """
    _setup_fixture()

    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="EX101",
        programme_term=1,
        credit_hours=3,
    )
    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="EX102",
        programme_term=1,
        credit_hours=3,
    )
    ProgrammeRequirement.objects.create(
        program="AI",
        course_code="EX201",
        programme_term=2,
        credit_hours=3,
    )
    ProgrammeRequirement.objects.create(
        program="DS",
        course_code="EX101",
        programme_term=1,
        credit_hours=3,
    )
    ProgrammeRequirement.objects.create(
        program="DS",
        course_code="EX301",
        programme_term=2,
        credit_hours=2,
    )


def test_build_plan_term_buckets() -> None:
    _setup_bucket_fixture()

    running = {"EX101", "EX102", "EX201", "EX301"}
    buckets, course_buckets = build_plan_term_buckets(running, sides="MF")

    # Bucket (AI, 1) → {EX101, EX102}
    assert buckets[("AI", 1)] == {"EX101", "EX102"}
    # Bucket (AI, 2) → {EX201}
    assert buckets[("AI", 2)] == {"EX201"}
    # Bucket (DS, 1) → {EX101}
    assert buckets[("DS", 1)] == {"EX101"}
    # Bucket (DS, 2) → {EX301}
    assert buckets[("DS", 2)] == {"EX301"}

    # EX101 is in two buckets: (AI, 1) and (DS, 1)
    assert set(course_buckets["EX101"]) == {("AI", 1), ("DS", 1)}

    # EX301 is in one bucket: (DS, 2)
    assert course_buckets["EX301"] == [("DS", 2)]


def test_bucket_feasibility_pass() -> None:
    """3 courses in a bucket, 5 days → feasible."""
    buckets = {("AI", 1): {"C1", "C2", "C3"}}
    violations = check_bucket_feasibility(buckets, num_days=5)
    assert violations == []


def test_bucket_feasibility_fail() -> None:
    """6 courses in a bucket, 5 days → infeasible."""
    buckets = {("AI", 1): {"C1", "C2", "C3", "C4", "C5", "C6"}}
    violations = check_bucket_feasibility(buckets, num_days=5)
    assert len(violations) == 1
    assert violations[0]["program"] == "AI"
    assert violations[0]["programme_term"] == 1
    assert violations[0]["bucket_size"] == 6
    assert violations[0]["num_days"] == 5


def test_schedule_bucket_day_rule() -> None:
    """Courses in the same (program, term) bucket must be on different days."""
    _setup_bucket_fixture()
    enrolled = build_enrolled_sets(of=EXAM_TERM)
    _conflicts, adj = build_conflict_graph(enrolled)
    running = set(enrolled.keys())
    ptb, cb = build_plan_term_buckets(running, sides="MF")

    slots = [
        {"index": 0, "day": "Sun", "period": "08:00-10:00"},
        {"index": 1, "day": "Sun", "period": "10:30-12:30"},
        {"index": 2, "day": "Mon", "period": "08:00-10:00"},
        {"index": 3, "day": "Mon", "period": "10:30-12:30"},
        {"index": 4, "day": "Tue", "period": "08:00-10:00"},
        {"index": 5, "day": "Tue", "period": "10:30-12:30"},
    ]

    course_list = sorted(enrolled.keys())
    result = schedule(
        course_list,
        adj,
        slots,
        enrolled_sets=enrolled,
        max_per_day=2,
        plan_term_buckets=ptb,
        course_buckets=cb,
    )

    # Build course→day map
    course_day = {e["course_code"]: e["day"] for e in result}

    # Bucket (AI, 1) has EX101, EX102 → must be on different days
    assert course_day["EX101"] != course_day["EX102"], (
        f"EX101 and EX102 (AI/Term1) should not share day: {course_day['EX101']}"
    )


def test_bucket_qa_uses_course_identity_not_display_code_only() -> None:
    """Same visible code with different plan names is not collapsed."""
    schedule_entries = [
        {
            "course_code": "CS112 (1)",
            "source_course_code": "CS112",
            "course_identity": "CS112::PROGRAMMING_I",
            "day": "Mon",
            "period": "08:30-10:30",
            "slot_index": 0,
        },
        {
            "course_code": "CS112 (2)",
            "source_course_code": "CS112",
            "course_identity": "CS112::PROGRAMMING_II",
            "day": "Mon",
            "period": "11:00-13:00",
            "slot_index": 1,
        },
    ]
    enrolled_sets = {"CS112 (1)": {1}, "CS112 (2)": {2}}
    plan_term_buckets = {
        ("AI2", 2): {"CS112 (1)"},
        ("AI", 4): {"CS112 (2)"},
    }

    qa = _build_qa(
        enrolled_sets,
        schedule_entries,
        plan_term_buckets=plan_term_buckets,
    )

    assert qa["bucket_day_violations_count"] == 0


def test_schedule_multi_bucket_course() -> None:
    """EX101 is in (AI,1) and (DS,1) — must satisfy both bucket day rules."""
    _setup_bucket_fixture()
    enrolled = build_enrolled_sets(of=EXAM_TERM)
    _conflicts, adj = build_conflict_graph(enrolled)
    running = set(enrolled.keys())
    ptb, cb = build_plan_term_buckets(running, sides="MF")

    # EX101 is in (AI,1) with EX102, and in (DS,1) alone.
    # EX101 and EX102 must be on different days.
    assert ("AI", 1) in cb["EX101"]
    assert ("DS", 1) in cb["EX101"]
    assert "EX102" in ptb[("AI", 1)]

    slots = [
        {"index": 0, "day": "Sun", "period": "08:00-10:00"},
        {"index": 1, "day": "Sun", "period": "10:30-12:30"},
        {"index": 2, "day": "Mon", "period": "08:00-10:00"},
        {"index": 3, "day": "Mon", "period": "10:30-12:30"},
        {"index": 4, "day": "Tue", "period": "08:00-10:00"},
        {"index": 5, "day": "Tue", "period": "10:30-12:30"},
    ]

    course_list = sorted(enrolled.keys())
    result = schedule(
        course_list,
        adj,
        slots,
        enrolled_sets=enrolled,
        max_per_day=2,
        plan_term_buckets=ptb,
        course_buckets=cb,
    )

    course_day = {e["course_code"]: e["day"] for e in result}

    # EX101 and EX102 must be on different days (bucket AI/1)
    assert course_day["EX101"] != course_day["EX102"]

    # All 4 courses scheduled (no overflow)
    assert len(result) == 4
    for e in result:
        assert e["day"] != "OVERFLOW"


def test_full_pipeline_with_buckets() -> None:
    """End-to-end build_exam_timetable with ProgrammeRequirement data."""
    _setup_bucket_fixture()

    result = build_exam_timetable(
        label="Bucket Test Run",
        days=["Sun", "Mon", "Tue"],
        periods=["08:00-10:00", "10:30-12:30"],
        of=EXAM_TERM,
    )

    # Should not be a feasibility error
    assert "feasibility_error" not in result

    assert result["courses_count"] == 4
    assert result["students_count"] == 3
    assert result["qa"]["conflict_count"] == 0

    # Bucket QA: zero day violations
    assert result["qa"]["bucket_count"] == 4  # AI/1, AI/2, DS/1, DS/2
    assert result["qa"]["bucket_day_violations_count"] == 0
    assert result["qa"]["bucket_day_violations"] == []

    # Buckets summary included
    assert "buckets_summary" in result
    assert result["bucket_count"] == 4

    # Verify the schedule: EX101 and EX102 (bucket AI/1) on different days
    course_day = {e["course_code"]: e["day"] for e in result["schedule"]}
    assert course_day["EX101"] != course_day["EX102"]

    # Persisted in DB
    run = ExamTimetableRun.objects.get(id=result["run_id"])
    stored = json.loads(run.result_json)
    assert stored["qa"]["bucket_day_violations_count"] == 0


# ── Selected-courses (2-step flow) tests ─────────────────────


def test_preview_courses() -> None:
    """build_enrolled_sets returns scraped timetable courses with student sets."""
    _setup_fixture()
    enrolled = build_enrolled_sets(of=EXAM_TERM)

    # Should return 4 courses with correct enrolled counts
    assert len(enrolled) == 4
    courses = sorted(
        [{"course_code": cc, "enrolled_count": len(sids)} for cc, sids in enrolled.items()],
        key=lambda c: str(c["course_code"]),
    )
    assert courses[0] == {"course_code": "EX101", "enrolled_count": 2}
    assert courses[1] == {"course_code": "EX102", "enrolled_count": 2}
    assert courses[2] == {"course_code": "EX201", "enrolled_count": 2}
    assert courses[3] == {"course_code": "EX301", "enrolled_count": 1}


def test_build_with_selected_courses() -> None:
    """Build with only 2 of 4 courses selected → result has only those 2."""
    _setup_fixture()

    result = build_exam_timetable(
        label="Selected Courses Run",
        days=["Sun", "Mon", "Tue"],
        periods=["08:00-10:00", "10:30-12:30"],
        selected_courses=["EX101", "EX201"],
        of=EXAM_TERM,
    )

    assert result["courses_count"] == 2
    assert len(result["schedule"]) == 2

    scheduled_codes = {e["course_code"] for e in result["schedule"]}
    assert scheduled_codes == {"EX101", "EX201"}

    # Only students enrolled in selected courses should be counted
    # s1: EX101 only (EX102 excluded), s2: EX101+EX201, s3: EX201 only (EX301 excluded)
    assert result["students_count"] == 3

    # QA: zero conflicts
    assert result["qa"]["conflict_count"] == 0

    # Persisted in DB
    run = ExamTimetableRun.objects.get(id=result["run_id"])
    stored = json.loads(run.result_json)
    assert stored["courses_count"] == 2


def test_build_without_selection_uses_all() -> None:
    """Build without selected_courses param → backward compatible, uses all."""
    _setup_fixture()

    result = build_exam_timetable(
        label="All Courses Run",
        days=["Sun", "Mon", "Tue"],
        periods=["08:00-10:00", "10:30-12:30"],
        of=EXAM_TERM,
    )

    # All 4 scraped timetable courses included
    assert result["courses_count"] == 4
    assert len(result["schedule"]) == 4

    scheduled_codes = {e["course_code"] for e in result["schedule"]}
    assert scheduled_codes == {"EX101", "EX102", "EX201", "EX301"}


# ── Pinned courses tests ─────────────────────────────────────


def test_build_with_pinned_course() -> None:
    """Pin EX101 to Mon/08:00-10:00, verify it lands in that exact slot."""
    _setup_fixture()

    result = build_exam_timetable(
        label="Pinned Run",
        days=["Sun", "Mon", "Tue"],
        periods=["08:00-10:00", "10:30-12:30"],
        pinned=[{"course_code": "EX101", "day": "Mon", "period": "08:00-10:00"}],
        of=EXAM_TERM,
    )

    assert result["courses_count"] == 4
    assert len(result["schedule"]) == 4

    # EX101 must be in the exact pinned slot
    ex101 = next(e for e in result["schedule"] if e["course_code"] == "EX101")
    assert ex101["day"] == "Mon"
    assert ex101["period"] == "08:00-10:00"

    # No same-slot conflicts for non-pinned courses
    # (pinned bypasses constraints, but the scheduler should still avoid clashes)
    assert result["qa"]["conflict_count"] == 0


def test_pinned_conflict_reported_in_qa() -> None:
    """Pin two conflicting courses to the same slot → QA reports the clash."""
    _setup_fixture()

    # EX101 and EX102 share 2 students (s1 + s2). Pin both to same slot.
    result = build_exam_timetable(
        label="Pinned Conflict Run",
        days=["Sun", "Mon", "Tue"],
        periods=["08:00-10:00", "10:30-12:30"],
        pinned=[
            {"course_code": "EX101", "day": "Sun", "period": "08:00-10:00"},
            {"course_code": "EX102", "day": "Sun", "period": "08:00-10:00"},
        ],
        of=EXAM_TERM,
    )

    assert result["courses_count"] == 4
    assert len(result["schedule"]) == 4

    # Both pinned courses should be in the exact pinned slot
    ex101 = next(e for e in result["schedule"] if e["course_code"] == "EX101")
    ex102 = next(e for e in result["schedule"] if e["course_code"] == "EX102")
    assert ex101["day"] == "Sun" and ex101["period"] == "08:00-10:00"
    assert ex102["day"] == "Sun" and ex102["period"] == "08:00-10:00"

    # QA must report the conflict
    assert result["qa"]["conflict_count"] > 0
    same_slot = result["qa"]["same_slot_conflicts"]
    assert len(same_slot) > 0
    # At least one conflict involving EX101 and EX102
    conflict_courses = set()
    for c in same_slot:
        conflict_courses.update(c["courses"])
    assert "EX101" in conflict_courses
    assert "EX102" in conflict_courses


# ── Excel export tests ────────────────────────────────────────


def test_export_exam_timetable_xlsx() -> None:
    """Export a built timetable to .xlsx and verify sheet structure."""
    _setup_fixture()

    result = build_exam_timetable(
        label="Export Test Run",
        days=["Sun", "Mon", "Tue"],
        periods=["08:00-10:00", "10:30-12:30"],
        of=EXAM_TERM,
    )
    run_id = result["run_id"]

    # Export
    path = export_exam_timetable_xlsx(run_id)
    assert path.exists()
    assert path.suffix == ".xlsx"

    # Open with openpyxl and verify structure
    from openpyxl import load_workbook  # type: ignore[import-untyped]

    wb = load_workbook(path)
    sheet_names = wb.sheetnames
    assert "Schedule" in sheet_names
    assert "Courses" in sheet_names
    assert "QA Summary" in sheet_names

    # Schedule sheet: header row + 3 day rows = 4 rows, 1 + 2 period columns = 3
    ws_sched = wb["Schedule"]
    assert ws_sched.max_row == 4  # header + Sun, Mon, Tue
    assert ws_sched.cell(1, 1).value == "Day \\ Period"
    assert ws_sched.cell(1, 2).value == "08:00-10:00"
    assert ws_sched.cell(1, 3).value == "10:30-12:30"
    # Day names in column A
    days_in_sheet = [ws_sched.cell(r, 1).value for r in range(2, 5)]
    assert days_in_sheet == ["Sun", "Mon", "Tue"]

    # Courses sheet: header + 4 course rows = 5 rows
    ws_courses = wb["Courses"]
    assert ws_courses.max_row == 5  # header + 4 courses
    assert ws_courses.cell(1, 1).value == "Course Code"
    # Collect all course codes
    course_codes = {ws_courses.cell(r, 1).value for r in range(2, 6)}
    assert course_codes == {"EX101", "EX102", "EX201", "EX301"}

    # QA Summary sheet: header + 10 metric rows = 11 rows minimum
    ws_qa = wb["QA Summary"]
    assert ws_qa.cell(1, 1).value == "Metric"
    assert ws_qa.cell(1, 2).value == "Value"
    # Label should be the first metric
    assert ws_qa.cell(2, 1).value == "Label"
    assert ws_qa.cell(2, 2).value == "Export Test Run"

    # Cleanup
    wb.close()
    path.unlink(missing_ok=True)
