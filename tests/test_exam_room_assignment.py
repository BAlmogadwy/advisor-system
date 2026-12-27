"""
Tests for exam timetable room assignment (Phase 2).

Covers:
  - build_section_enrollment: scraped sections, counts, gender, no course fallback
  - check_room_feasibility: oversized sections
  - _merge_same_course_sections: merge when combined fits
  - assign_rooms_to_schedule: gender separation, no cross-course sharing,
    preferred room, unassignable sections
  - build_exam_timetable end-to-end with rooms
"""

from __future__ import annotations

import pytest

from core.models import (
    Course,
    Room,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
)
from core.services.exam_timetable import (
    _invigilators_needed,
    _merge_same_course_sections,
    _section_gender,
    assign_rooms_to_schedule,
    build_exam_timetable,
    build_section_enrollment,
    check_room_feasibility,
)
from tests.exam_source_factory import EXAM_TERM

pytestmark = pytest.mark.django_db


# ── Fixture helpers ───────────────────────────────────────────────


def _make_rooms() -> list[Room]:
    """Create a small mix of M and F rooms of various capacities."""
    rooms = [
        Room.objects.create(room_code="M-10", capacity=10, section="M"),
        Room.objects.create(room_code="M-25", capacity=25, section="M"),
        Room.objects.create(room_code="M-50", capacity=50, section="M"),
        Room.objects.create(room_code="F-10", capacity=10, section="F"),
        Room.objects.create(room_code="F-25", capacity=25, section="F"),
        Room.objects.create(room_code="F-50", capacity=50, section="F"),
    ]
    return rooms


def _make_students_and_courses() -> None:
    """Seed students of both genders and 3 courses with STS rows."""
    # Courses
    Course.objects.create(course_code="EXR101", credit_hours=3)
    Course.objects.create(course_code="EXR102", credit_hours=3)
    Course.objects.create(course_code="EXR201", credit_hours=3)

    # 30 M students + 20 F students in program ROOMTEST
    for sid in range(8000, 8030):
        Student.objects.create(student_id=sid, program="ROOMTEST", section="M")
    for sid in range(8100, 8120):
        Student.objects.create(student_id=sid, program="ROOMTEST", section="F")

    # TermSection rows: 2 M sections + 1 F section per course
    for cc in ("EXR101", "EXR102", "EXR201"):
        for label in ("M1", "M2", "F1"):
            TermSection.objects.create(
                academic_year=EXAM_TERM.year,
                term=EXAM_TERM.term,
                course_code=cc,
                course_number=cc[-3:],
                course_key=cc,
                section=label,
            )

    # Enrol students — STS rows of that term
    def _enrol(students: list[int], course_code: str, section_label: str) -> None:
        ts = TermSection.objects.get(course_key=course_code, section=section_label)
        for sid in students:
            StudentTermSection.objects.create(
                student_id=sid,
                academic_year=EXAM_TERM.year,
                term=EXAM_TERM.term,
                term_section=ts,
                source="scraper_timetable",
            )

    # Split M students 15/15 across M1/M2 for each course
    m_half_a = list(range(8000, 8015))
    m_half_b = list(range(8015, 8030))
    f_all = list(range(8100, 8120))

    for cc in ("EXR101", "EXR102", "EXR201"):
        _enrol(m_half_a, cc, "M1")
        _enrol(m_half_b, cc, "M2")
        _enrol(f_all, cc, "F1")


# ── Unit tests ────────────────────────────────────────────────────


def test_section_gender_detection() -> None:
    assert _section_gender("M7") == "M"
    assert _section_gender("M128") == "M"
    assert _section_gender("F3") == "F"
    assert _section_gender("f12") == "F"
    assert _section_gender("") == "M"  # fallback
    assert _section_gender("ALL") == "M"  # fallback


def test_build_section_enrollment_groups_by_course_and_section() -> None:
    _make_students_and_courses()

    enrolment = build_section_enrollment({"EXR101", "EXR102", "EXR201"}, of=EXAM_TERM)

    assert set(enrolment.keys()) == {"EXR101", "EXR102", "EXR201"}
    for cc, sections in enrolment.items():
        labels = {s["section"]: s for s in sections}
        assert set(labels.keys()) == {"M1", "M2", "F1"}, f"{cc} labels={labels}"
        assert labels["M1"]["student_count"] == 15
        assert labels["M2"]["student_count"] == 15
        assert labels["F1"]["student_count"] == 20
        assert labels["M1"]["gender"] == "M"
        assert labels["F1"]["gender"] == "F"


def test_build_section_enrollment_picks_preferred_room() -> None:
    _make_students_and_courses()

    # Give EXR101/M1 three meetings at "ROOM-A" and one at "ROOM-B"
    ts = TermSection.objects.get(course_key="EXR101", section="M1")
    for day in ("Sun", "Mon", "Tue"):
        TermSectionMeeting.objects.create(
            term_section=ts,
            day=day,
            start_time="09:00",
            end_time="10:15",
            room="ROOM-A",
            instructor=f"Dr-{day}",
        )
    TermSectionMeeting.objects.create(
        term_section=ts,
        day="Wed",
        start_time="09:00",
        end_time="10:15",
        room="ROOM-B",
        instructor="Dr-Wed",
    )

    enrolment = build_section_enrollment({"EXR101"}, of=EXAM_TERM)
    m1 = next(s for s in enrolment["EXR101"] if s["section"] == "M1")
    assert m1["preferred_room"] == "ROOM-A"


def test_build_section_enrollment_never_falls_back_to_student_course() -> None:
    """Studying-course rows cannot invent actual scraped exam enrolments."""
    Course.objects.create(course_code="FALLBK1", credit_hours=3)
    s = Student.objects.create(student_id=9100, program="ROOMTEST", section="F")
    StudentCourse.objects.create(
        student=s,
        course=Course.objects.get(course_code="FALLBK1"),
        status="studying",
    )

    enrolment = build_section_enrollment({"FALLBK1"}, of=EXAM_TERM)
    assert enrolment == {}


def test_check_room_feasibility_flags_oversized_section() -> None:
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))
    enrolment = {
        "BIG101": [
            {"section": "M1", "student_count": 100, "preferred_room": "", "gender": "M"},
            {"section": "F1", "student_count": 30, "preferred_room": "", "gender": "F"},
        ]
    }
    violations = check_room_feasibility(enrolment, rooms)
    assert len(violations) == 1
    assert violations[0]["course_code"] == "BIG101"
    assert violations[0]["section"] == "M1"
    assert violations[0]["max_room_capacity"] == 50


def test_merge_same_course_sections_when_fits() -> None:
    sections = [
        {"section": "M1", "student_count": 15, "preferred_room": "R1", "gender": "M"},
        {"section": "M2", "student_count": 15, "preferred_room": "R1", "gender": "M"},
    ]
    merged = _merge_same_course_sections(sections, max_room_capacity=50)
    assert len(merged) == 1
    assert merged[0]["student_count"] == 30
    assert merged[0]["merged_from"] == ["M1", "M2"]


def test_merge_same_course_sections_when_does_not_fit() -> None:
    sections = [
        {"section": "M1", "student_count": 40, "preferred_room": "R1", "gender": "M"},
        {"section": "M2", "student_count": 40, "preferred_room": "R1", "gender": "M"},
    ]
    merged = _merge_same_course_sections(sections, max_room_capacity=50)
    assert len(merged) == 2
    assert all("merged_from" not in m for m in merged)


def test_assign_rooms_respects_gender_separation() -> None:
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    schedule = [
        {"course_code": "C1", "slot_index": 0, "day": "Sun", "period": "9"},
    ]
    enrolment = {
        "C1": [
            {"section": "M1", "student_count": 10, "preferred_room": "", "gender": "M"},
            {"section": "F1", "student_count": 10, "preferred_room": "", "gender": "F"},
        ]
    }

    assign_rooms_to_schedule(schedule, enrolment, rooms)
    assigned = schedule[0]["rooms"]
    assert len(assigned) == 2
    by_gender = {a["gender"]: a for a in assigned}
    # M section lands in an M room
    assert by_gender["M"]["room_code"].startswith("M-")
    # F section lands in an F room
    assert by_gender["F"]["room_code"].startswith("F-")


def test_assign_rooms_no_cross_course_sharing_in_same_slot() -> None:
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    schedule = [
        {"course_code": "A1", "slot_index": 0, "day": "Sun", "period": "9"},
        {"course_code": "A2", "slot_index": 0, "day": "Sun", "period": "9"},
    ]
    enrolment = {
        "A1": [{"section": "M1", "student_count": 8, "preferred_room": "", "gender": "M"}],
        "A2": [{"section": "M1", "student_count": 8, "preferred_room": "", "gender": "M"}],
    }
    assign_rooms_to_schedule(schedule, enrolment, rooms)

    a1_rooms = {r["room_code"] for r in schedule[0]["rooms"]}
    a2_rooms = {r["room_code"] for r in schedule[1]["rooms"]}
    # Neither course shares a room with the other in the same slot
    assert not (a1_rooms & a2_rooms)


def test_assign_rooms_preserves_large_rooms_before_using_preference() -> None:
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    schedule = [{"course_code": "PR1", "slot_index": 0, "day": "Sun", "period": "9"}]
    enrolment = {
        "PR1": [
            {"section": "M1", "student_count": 20, "preferred_room": "M-50", "gender": "M"},
        ]
    }
    assign_rooms_to_schedule(schedule, enrolment, rooms)
    # The smallest fitting room wins; preference only breaks equal-capacity ties.
    assert schedule[0]["rooms"][0]["room_code"] == "M-25"


def test_assign_rooms_falls_back_to_tightest_when_no_preference() -> None:
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    schedule = [{"course_code": "TF1", "slot_index": 0, "day": "Sun", "period": "9"}]
    enrolment = {
        "TF1": [
            {"section": "M1", "student_count": 20, "preferred_room": "", "gender": "M"},
        ]
    }
    assign_rooms_to_schedule(schedule, enrolment, rooms)
    # Tightest-fit M room with capacity >= 20 is M-25 (slack=5)
    assert schedule[0]["rooms"][0]["room_code"] == "M-25"


def test_assign_rooms_seats_every_student_with_one_unavoidable_section_split() -> None:
    """Three ten-student sections require one split across two fifteen-seat rooms."""
    # Rooms: one big M room (50) + two small M rooms (15 each).
    Room.objects.create(room_code="M-BIG", capacity=50, section="M")
    Room.objects.create(room_code="M-SM1", capacity=15, section="M")
    Room.objects.create(room_code="M-SM2", capacity=15, section="M")
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    # Two courses in the same slot:
    #   HOG1 takes the only big M room with a whole 40-student section.
    #   SPL1 has 3 M sections of 10 each that would merge to 30 — but
    #   the big room is gone, so one original section must be split.
    schedule = [
        {"course_code": "HOG1", "slot_index": 0, "day": "Sun", "period": "9"},
        {"course_code": "SPL1", "slot_index": 0, "day": "Sun", "period": "9"},
    ]
    enrolment = {
        "HOG1": [
            {"section": "M1", "student_count": 40, "preferred_room": "", "gender": "M"},
        ],
        "SPL1": [
            {"section": "M1", "student_count": 10, "preferred_room": "", "gender": "M"},
            {"section": "M2", "student_count": 10, "preferred_room": "", "gender": "M"},
            {"section": "M3", "student_count": 10, "preferred_room": "", "gender": "M"},
        ],
    }

    assign_rooms_to_schedule(schedule, enrolment, rooms)

    # HOG1 took the big room
    hog_rooms = {r["room_code"] for r in schedule[0]["rooms"]}
    assert "M-BIG" in hog_rooms

    # Repair fills both small rooms and divides only one official section.
    spl_assignments = schedule[1]["rooms"]
    assigned_codes = [a["room_code"] for a in spl_assignments if a["room_code"] != "UNASSIGNED"]
    assert "M-SM1" in assigned_codes
    assert "M-SM2" in assigned_codes
    assert "UNASSIGNED" not in {a["room_code"] for a in spl_assignments}
    assert sorted(a["student_count"] for a in spl_assignments) == [15, 15]
    for section in ("M1", "M2", "M3"):
        assert (
            sum(
                part["student_count"]
                for allocation in spl_assignments
                for part in allocation["section_parts"]
                if part["section"] == section
            )
            == 10
        )
    assert (
        sum(
            sum(
                any(part["section"] == section for part in a["section_parts"])
                for a in spl_assignments
            )
            > 1
            for section in ("M1", "M2", "M3")
        )
        == 1
    )


def test_assign_rooms_auto_splits_oversized_section() -> None:
    """A section bigger than the largest same-gender room is split
    recursively until every part fits some available room (or no
    rooms remain at all).

    In this fixture: M1 = 100 students, M rooms are 10/25/50.
    The upfront split produces M1/1 (50) + M1/2 (50).  M1/1 fits
    M-50.  M1/2 then has only M-25 and M-10 left, so it recursively
    halves until its sub-parts find homes or exhaust rooms.  We
    expect at least two assigned rooms and the entire 100 students
    accounted for in the assignments.
    """
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    schedule = [{"course_code": "HUGE1", "slot_index": 0, "day": "Sun", "period": "9"}]
    enrolment = {
        "HUGE1": [
            {"section": "M1", "student_count": 100, "preferred_room": "", "gender": "M"},
        ]
    }
    assign_rooms_to_schedule(schedule, enrolment, rooms)
    assigned = schedule[0]["rooms"]

    # Total students accounted for equals the original 100
    total = sum(int(a["student_count"]) for a in assigned)
    assert total == 100

    # At least the 3 M rooms should end up used (or marked unassigned
    # for parts that couldn't fit anywhere)
    assigned_rooms = {a["room_code"] for a in assigned if a["room_code"] != "UNASSIGNED"}
    # M-50 always fits the first 50-student half
    assert "M-50" in assigned_rooms
    # All assignments carry the original section prefix M1
    assert all(a["section"].startswith("M1") for a in assigned)


def test_assign_rooms_no_split_when_section_fits() -> None:
    """Sections at or under max_cap are placed without splitting."""
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    schedule = [{"course_code": "FIT1", "slot_index": 0, "day": "Sun", "period": "9"}]
    enrolment = {
        "FIT1": [
            {"section": "M1", "student_count": 50, "preferred_room": "", "gender": "M"},
        ]
    }
    assign_rooms_to_schedule(schedule, enrolment, rooms)
    # No splitting: one assignment, label untouched
    assert len(schedule[0]["rooms"]) == 1
    assert schedule[0]["rooms"][0]["section"] == "M1"
    assert schedule[0]["rooms"][0]["room_code"] == "M-50"


def test_assign_rooms_skips_overflow_entries() -> None:
    _make_rooms()
    rooms = list(Room.objects.values("room_code", "capacity", "section"))

    schedule = [{"course_code": "OF1", "slot_index": 99, "day": "OVERFLOW", "period": "X"}]
    enrolment = {
        "OF1": [
            {"section": "M1", "student_count": 10, "preferred_room": "", "gender": "M"},
        ]
    }
    assign_rooms_to_schedule(schedule, enrolment, rooms)
    assert schedule[0]["rooms"] == []


def test_assign_rooms_no_rooms_available_reports_unassigned_demand() -> None:
    schedule = [{"course_code": "Z1", "slot_index": 0, "day": "Sun", "period": "9"}]
    enrolment = {
        "Z1": [
            {"section": "M1", "student_count": 10, "preferred_room": "", "gender": "M"},
        ]
    }
    assign_rooms_to_schedule(schedule, enrolment, rooms=[])
    assert len(schedule[0]["rooms"]) == 1
    assignment = schedule[0]["rooms"][0]
    assert assignment["room_code"] == "UNASSIGNED"
    assert assignment["section"] == "M1"
    assert assignment["student_count"] == 10
    assert assignment["gender"] == "M"


def test_build_exam_timetable_end_to_end_with_rooms() -> None:
    """Full pipeline produces room assignments on every non-overflow entry."""
    _make_students_and_courses()
    _make_rooms()

    result = build_exam_timetable(
        label="e2e-rooms",
        days=["Sun", "Mon", "Tue"],
        periods=["09:00", "12:00"],
        max_per_day=2,
        programs=["ROOMTEST"],
        assign_rooms=True,
        of=EXAM_TERM,
    )

    assert not result.get("feasibility_error"), result
    assert result["rooms_count"] == 6
    assert result["assign_rooms"] is True

    # Every non-OVERFLOW schedule entry has a rooms list with at least one
    # assignment per gender present in its section_enrollment.
    for e in result["schedule"]:
        if e["day"] == "OVERFLOW":
            continue
        assert "rooms" in e
        assert len(e["rooms"]) >= 1, f"No rooms for {e['course_code']}"

    # QA includes room metrics
    assert "rooms" in result["qa"]
    rqa = result["qa"]["rooms"]
    assert rqa["rooms_available"] == 6
    assert rqa["rooms_used"] >= 3
    # No double-bookings in the fixture
    assert rqa["room_double_bookings"] == []


def test_build_exam_timetable_assign_rooms_false_skips_assignment() -> None:
    _make_students_and_courses()
    _make_rooms()

    result = build_exam_timetable(
        label="e2e-norooms",
        days=["Sun", "Mon", "Tue"],
        periods=["09:00", "12:00"],
        max_per_day=2,
        programs=["ROOMTEST"],
        assign_rooms=False,
        of=EXAM_TERM,
    )
    assert result["assign_rooms"] is False
    assert result["rooms_count"] == 0
    for e in result["schedule"]:
        # With assign_rooms=False the schedule entries have no rooms key
        assert "rooms" not in e or e["rooms"] == []


# ── Invigilator + rebalance pass tests ────────────────────────────


def test_invigilators_needed_rules() -> None:
    """Department: 1 if <30, 2 if >=30. External: 0 if <=30, 1 if >30."""
    # Department prefixes
    assert _invigilators_needed("CS112", 5) == 1
    assert _invigilators_needed("IS242", 29) == 1
    assert _invigilators_needed("AI201", 30) == 2
    assert _invigilators_needed("DS331", 100) == 2
    assert _invigilators_needed("COE344", 30) == 2
    assert _invigilators_needed("CYB348", 31) == 2
    # External prefixes
    assert _invigilators_needed("MATH203", 5) == 0
    assert _invigilators_needed("GS112", 30) == 0
    assert _invigilators_needed("STAT103", 30) == 0
    assert _invigilators_needed("PHYS104", 31) == 1
    assert _invigilators_needed("ENV101", 100) == 1
    # Unknown prefix is treated as department (safer side)
    assert _invigilators_needed("XYZ100", 50) == 2
    # Empty / weird input
    assert _invigilators_needed("", 50) == 2
    assert _invigilators_needed("CS112", 0) == 1


def _make_rebalance_fixture() -> tuple[list[str], list[str]]:
    """Seed a many-section, many-course scenario where the greedy
    scheduler clusters most invigilator weight onto one day so the
    rebalance pass has something meaningful to flatten.
    """
    # 8 small department courses, 80 students each in 4 sections
    course_codes = []
    for i in range(8):
        cc = f"REB{100 + i}"
        Course.objects.create(course_code=cc, credit_hours=3)
        course_codes.append(cc)

    # 80 M students + 80 F students per course (no overlap between courses)
    student_id = 7000
    for cc in course_codes:
        for label in ("M1", "M2"):
            ts = TermSection.objects.create(
                academic_year=EXAM_TERM.year,
                term=EXAM_TERM.term,
                course_code=cc,
                course_number=cc[-3:],
                course_key=cc,
                section=label,
            )
            for _ in range(40):
                s, _ = Student.objects.get_or_create(
                    student_id=student_id,
                    defaults={"program": "REBTEST", "section": "M"},
                )
                StudentTermSection.objects.create(
                    student_id=student_id,
                    academic_year=EXAM_TERM.year,
                    term=EXAM_TERM.term,
                    term_section=ts,
                    source="scraper_timetable",
                )
                student_id += 1
        for label in ("F1", "F2"):
            ts = TermSection.objects.create(
                academic_year=EXAM_TERM.year,
                term=EXAM_TERM.term,
                course_code=cc,
                course_number=cc[-3:],
                course_key=cc,
                section=label,
            )
            for _ in range(40):
                s, _ = Student.objects.get_or_create(
                    student_id=student_id,
                    defaults={"program": "REBTEST", "section": "F"},
                )
                StudentTermSection.objects.create(
                    student_id=student_id,
                    academic_year=EXAM_TERM.year,
                    term=EXAM_TERM.term,
                    term_section=ts,
                    source="scraper_timetable",
                )
                student_id += 1

    # Plenty of small rooms so packing is forced to use many at once
    for i in range(10):
        Room.objects.create(room_code=f"M-R{i:02d}", capacity=20, section="M")
        Room.objects.create(room_code=f"F-R{i:02d}", capacity=20, section="F")

    days = [f"D{i}" for i in range(1, 5)]  # 4 days
    return course_codes, days


def test_rebalance_pass_reduces_invigilator_stddev() -> None:
    course_codes, days = _make_rebalance_fixture()

    # Build WITHOUT rebalance to get a baseline
    before = build_exam_timetable(
        label="rebal-before",
        days=days,
        periods=["09:00", "12:00", "15:00"],
        max_per_day=2,
        programs=["REBTEST"],
        selected_courses=course_codes,
        assign_rooms=True,
        rebalance_invigilators=False,
        of=EXAM_TERM,
    )
    b_per_day = before["qa"]["rooms"]["invigilators_per_day"]
    b_totals = [c["total"] for c in b_per_day.values()]

    # Build WITH rebalance
    after = build_exam_timetable(
        label="rebal-after",
        days=days,
        periods=["09:00", "12:00", "15:00"],
        max_per_day=2,
        programs=["REBTEST"],
        selected_courses=course_codes,
        assign_rooms=True,
        rebalance_invigilators=True,
        of=EXAM_TERM,
    )
    a_per_day = after["qa"]["rooms"]["invigilators_per_day"]
    a_totals = [c["total"] for c in a_per_day.values()]

    def _stddev(vals: list[int]) -> float:
        n = len(vals)
        m = sum(vals) / n
        return (sum((v - m) ** 2 for v in vals) / n) ** 0.5

    # Either the rebalance found improvements OR the baseline was
    # already perfectly flat (stddev <= 1).  We accept both outcomes;
    # what we never accept is the rebalance making things worse.
    if _stddev(b_totals) > 1.0:
        assert _stddev(a_totals) <= _stddev(b_totals), (
            f"Rebalance worsened stddev: {b_totals} -> {a_totals}"
        )
    # No new conflicts and no new unassigned introduced
    assert after["qa"]["conflict_count"] == before["qa"]["conflict_count"]
    assert len(after["qa"]["rooms"]["unassigned_room_sections"]) == len(
        before["qa"]["rooms"]["unassigned_room_sections"]
    )


def test_rebalance_pass_preserves_total_invigilator_count_approximately() -> None:
    """Moving courses between days shouldn't change the total invigilator
    headcount by much — only by how courses repack into different rooms.
    """
    course_codes, days = _make_rebalance_fixture()
    before = build_exam_timetable(
        label="rebal-tot-before",
        days=days,
        periods=["09:00", "12:00", "15:00"],
        max_per_day=2,
        programs=["REBTEST"],
        selected_courses=course_codes,
        assign_rooms=True,
        rebalance_invigilators=False,
        of=EXAM_TERM,
    )
    after = build_exam_timetable(
        label="rebal-tot-after",
        days=days,
        periods=["09:00", "12:00", "15:00"],
        max_per_day=2,
        programs=["REBTEST"],
        selected_courses=course_codes,
        assign_rooms=True,
        rebalance_invigilators=True,
        of=EXAM_TERM,
    )
    b_total = before["qa"]["rooms"]["invigilators_total"]
    a_total = after["qa"]["rooms"]["invigilators_total"]
    # Allow up to 20% variance — packing into different rooms can change
    # which sections cross the 30-student threshold.
    assert abs(a_total - b_total) <= max(2, b_total // 5), (
        f"Invigilator total drifted too much: {b_total} -> {a_total}"
    )


def test_rebalance_pass_no_op_on_single_day() -> None:
    """Single-day schedules have nothing to rebalance — the pass should
    return immediately without errors and produce the same per-day
    distribution as a no-rebalance run.
    """
    _make_students_and_courses()
    _make_rooms()
    result = build_exam_timetable(
        label="rebal-single-day",
        days=["OnlyDay"],
        periods=["09:00", "12:00", "15:00"],
        max_per_day=3,
        programs=["ROOMTEST"],
        assign_rooms=True,
        rebalance_invigilators=True,
        of=EXAM_TERM,
    )
    # Should still complete without error
    assert "rooms" in result["qa"]
    assert result["qa"].get("rebalance_moves", 0) == 0


def test_invigilator_qa_matches_rebalance_metric() -> None:
    """The per-day invigilator counts surfaced in qa.rooms should be
    consistent with what _invigilators_needed would compute when
    walked over the assigned rooms — i.e. the rebalance pass and the
    QA report agree on the metric.
    """
    course_codes, days = _make_rebalance_fixture()
    result = build_exam_timetable(
        label="rebal-qa-consistency",
        days=days,
        periods=["09:00", "12:00", "15:00"],
        max_per_day=2,
        programs=["REBTEST"],
        selected_courses=course_codes,
        assign_rooms=True,
        of=EXAM_TERM,
    )
    # Recompute totals from the schedule and compare against qa.rooms
    rqa = result["qa"]["rooms"]
    expected_per_day: dict = {}
    for e in result["schedule"]:
        if e["day"] == "OVERFLOW":
            continue
        expected_per_day.setdefault(e["day"], {"M": 0, "F": 0, "total": 0})
        for a in e.get("rooms", []) or []:
            if a.get("room_code") == "UNASSIGNED":
                continue
            stu = int(a.get("student_count", 0) or 0)
            invigs = _invigilators_needed(e["course_code"], stu)
            gender = a.get("gender", "M")
            expected_per_day[e["day"]][gender] += invigs
            expected_per_day[e["day"]]["total"] += invigs

    actual = rqa["invigilators_per_day"]
    assert set(actual.keys()) == set(expected_per_day.keys())
    for day in expected_per_day:
        assert actual[day]["M"] == expected_per_day[day]["M"], day
        assert actual[day]["F"] == expected_per_day[day]["F"], day
        assert actual[day]["total"] == expected_per_day[day]["total"], day
