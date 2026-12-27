from __future__ import annotations

import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.models import (
    Course,
    ExamTimetableRun,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
)
from core.services.academic_settings import save_defaults
from core.services.course_identity import planner_course_key
from tests.exam_source_factory import scraped_exam_registration

pytestmark = pytest.mark.django_db

#: The term whose finals the files of these tests list.
FINALS = {"year": "1447", "term": "2"}


def test_import_exam_timetable_csv_creates_saved_run(tmp_path) -> None:
    course_a = Course.objects.create(course_code="IMP101", credit_hours=3)
    course_b = Course.objects.create(course_code="IMP102", credit_hours=3)
    student = Student.objects.create(student_id=771001, program="IMPORT", section="M")
    StudentCourse.objects.create(student=student, course=course_a, status="studying")
    StudentCourse.objects.create(student=student, course=course_b, status="studying")
    for course in [course_a, course_b]:
        section = TermSection.objects.create(
            academic_year="1447",
            term="2",
            course_key=course.course_code,
            course_code=course.course_code,
            course_number=course.course_code[-3:],
            section="M1",
        )
        StudentTermSection.objects.create(
            student_id=student.student_id,
            term_section=section,
            academic_year="1447",
            term="2",
            source="scraper_timetable",
        )

    csv_path = tmp_path / "manual_exam.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Day,Date,Period,Time,Course Name,Course Code",
                "Tuesday,16/12/1447 H - 02/06/2026,Period 1,08:30 AM - 10:30 AM,Intro A,IMP101",
                "Tuesday,16/12/1447 H - 02/06/2026,Period 1,08:30 AM - 10:30 AM,Intro B,IMP102",
            ]
        ),
        encoding="utf-8",
    )

    call_command(
        "import_exam_timetable_csv",
        str(csv_path),
        label="Manual Import",
        no_rooms=True,
        **FINALS,
    )

    run = ExamTimetableRun.objects.get(label="Manual Import")
    payload = json.loads(run.result_json)

    assert payload["schema_version"] >= 1
    assert payload["rebuild_mode"] == "manual_csv_import"
    assert payload["courses"] == ["IMP101", "IMP102"]
    assert payload["schedule"][0]["day"] == "Tuesday 02/06/2026"
    assert payload["schedule"][0]["period"] == "Period 1 (08:30 AM - 10:30 AM)"
    assert payload["qa"]["conflict_count"] == 1
    assert payload["primary_status"] == "contains_manual_override"
    assert payload["enrollment_source"] == "scraper_timetable"
    assert payload["enrollment_scope"] == {"programs": [], "sections": []}
    assert all(entry["enrolled_count"] == 1 for entry in payload["schedule"])


def _duplicate_scraped_courses():
    Course.objects.create(course_code="CS112", credit_hours=4)
    for index, (name, term_rank) in enumerate([("Programming 1", 2), ("Programming 2", 1)], 1):
        student = Student.objects.create(
            student_id=772000 + index, program=f"P{index}", section="F"
        )
        ProgrammeRequirement.objects.create(
            program=student.program,
            course_code="CS112",
            course_name=name,
            programme_term=term_rank,
        )
        section = TermSection.objects.create(
            academic_year="1447",
            term="2",
            course_code="CS",
            course_number="112",
            course_key="CS112",
            course_name=name,
            section=f"F{index}",
        )
        StudentTermSection.objects.create(
            student_id=student.student_id,
            term_section=section,
            academic_year="1447",
            term="2",
            source="scraper_timetable",
        )


def test_import_exam_timetable_csv_matches_duplicate_names_not_display_suffixes(tmp_path) -> None:
    _duplicate_scraped_courses()
    csv_path = tmp_path / "manual_duplicate.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Day,Date,Period,Time,Course Name,Course Code",
                "Monday,22/12/1447 H - 08/06/2026,Period 1,08:30 AM - 10:30 AM,Programming 1,CS112",
                "Monday,22/12/1447 H - 08/06/2026,Period 2,11:00 AM - 01:00 PM,Programming 2,CS112",
            ]
        ),
        encoding="utf-8",
    )

    call_command(
        "import_exam_timetable_csv",
        str(csv_path),
        label="Duplicate Import",
        no_rooms=True,
        **FINALS,
    )

    payload = json.loads(ExamTimetableRun.objects.get(label="Duplicate Import").result_json)

    assert payload["courses"] == ["CS112 (1)", "CS112 (2)"]
    assert [entry["source_course_code"] for entry in payload["schedule"]] == ["CS112", "CS112"]
    assert [entry["course_code"] for entry in payload["schedule"]] == ["CS112 (1)", "CS112 (2)"]
    assert [entry["course_name"] for entry in payload["schedule"]] == [
        "Programming 1",
        "Programming 2",
    ]
    assert [entry["course_identity"] for entry in payload["schedule"]] == [
        planner_course_key("CS112", name) for name in ["Programming 1", "Programming 2"]
    ]
    assert [entry["programs"] for entry in payload["schedule"]] == [["P1"], ["P2"]]
    assert [
        payload["section_enrollment"][entry["course_code"]][0]["section"]
        for entry in payload["schedule"]
    ] == ["F1", "F2"]
    assert payload["credit_map"] == {"CS112 (1)": 4, "CS112 (2)": 4}
    assert payload["students_count"] == 2
    assert payload["enrollment_source"] == "scraper_timetable"


def _write_one_course_csv(tmp_path, code, name):
    path = tmp_path / "strict-source.csv"
    path.write_text(
        "Day,Date,Period,Time,Course Name,Course Code\n"
        f"Monday,08/06/2026,Period 1,08:30 AM - 10:30 AM,{name},{code}\n",
        encoding="utf-8",
    )
    return path


def test_csv_import_rejects_studying_course_without_scraped_enrollments(tmp_path):
    course = Course.objects.create(course_code="ONLY101", description="Academic record only")
    student = Student.objects.create(student_id=773001, program="IMPORT", section="M")
    StudentCourse.objects.create(student=student, course=course, status="studying")
    path = _write_one_course_csv(tmp_path, "ONLY101", "Academic record only")
    with pytest.raises(
        CommandError, match="no actual scraped timetable enrollments in term 1448/1"
    ):
        call_command("import_exam_timetable_csv", str(path), no_rooms=True)
    assert not ExamTimetableRun.objects.exists()


def test_csv_import_rejects_ambiguous_variant_even_with_known_display_suffix(tmp_path):
    _duplicate_scraped_courses()
    path = _write_one_course_csv(tmp_path, "CS112 (1)", "Unclear programming name")
    with pytest.raises(CommandError, match="multiple scraped course identities"):
        call_command("import_exam_timetable_csv", str(path), no_rooms=True, **FINALS)
    assert not ExamTimetableRun.objects.exists()


@pytest.mark.parametrize("section_label", ["F01", "ALL"])
def test_csv_single_identity_alias_uses_authoritative_name_and_metadata(tmp_path, section_label):
    course = Course.objects.create(
        course_code="ONE101", description="Recorded course name", credit_hours=4
    )
    student = Student.objects.create(student_id=774001, program="IMPORT", section="F")
    section = TermSection.objects.create(
        academic_year="1447",
        term="2",
        course_code="ONE",
        course_number="101",
        course_key="ONE101",
        section=section_label,
    )
    StudentTermSection.objects.create(
        student_id=student.student_id,
        term_section=section,
        academic_year="1447",
        term="2",
        source="scraper_timetable",
    )
    path = _write_one_course_csv(tmp_path, "ONE101", "An import spelling alias")
    call_command("import_exam_timetable_csv", str(path), no_rooms=True, **FINALS)
    payload = json.loads(ExamTimetableRun.objects.get().result_json)
    entry = payload["schedule"][0]
    assert entry["course_name"] == course.description
    assert entry["course_identity"] == planner_course_key(course.course_code, course.description)
    assert entry["enrolled_count"] == 1
    assert entry["programs"] == ["IMPORT"]
    assert payload["credit_map"]["ONE101"] == 4
    assert payload["section_enrollment"]["ONE101"][0]["section"] == section_label
    assert payload["qa"]["section_mapping"]["mapped_enrollments"] == 1
    snapshot = payload["qa"]["enrolment_snapshot"]
    assert snapshot["fallback_used"] is False
    assert snapshot["synthetic_all_sections_count"] == 0


def test_csv_rejects_two_aliases_resolving_to_one_actual_exam(tmp_path):
    _duplicate_scraped_courses()
    StudentTermSection.objects.filter(term_section__section="F2").delete()
    path = tmp_path / "duplicate-identities.csv"
    path.write_text(
        "Day,Date,Period,Time,Course Name,Course Code\n"
        "Monday,08/06/2026,Period 1,08:30 AM - 10:30 AM,Alias One,CS112\n"
        "Monday,08/06/2026,Period 2,11:00 AM - 01:00 PM,Alias Two,CS112\n",
        encoding="utf-8",
    )
    with pytest.raises(CommandError, match="selected more than once"):
        call_command("import_exam_timetable_csv", str(path), no_rooms=True, **FINALS)
    assert not ExamTimetableRun.objects.exists()


@pytest.mark.parametrize(
    ("named", "term", "students"),
    [([], "1448/1", 2), (["--year", "1448", "--term", "2"], "1448/2", 1)],
    ids=["running", "named"],
)
def test_the_file_is_of_the_running_term_unless_one_is_named(tmp_path, named, term, students):
    """State B: the course has students in both terms, under the same section label."""
    save_defaults(1448, 2, 1448, 1)
    for sid in (775001, 775002):
        Student.objects.create(student_id=sid, program="IMPORT", section="F")
        scraped_exam_registration(sid, "TWO101", term="1")
    scraped_exam_registration(775001, "TWO101", term="2")
    path = _write_one_course_csv(tmp_path, "TWO101", "Taught twice")
    said = StringIO()
    call_command("import_exam_timetable_csv", str(path), "--no-rooms", *named, stdout=said)
    payload = json.loads(ExamTimetableRun.objects.get().result_json)
    [row] = payload["section_enrollment"]["TWO101"]
    assert f"{row['academic_year']}/{row['term']}" == term
    assert row["student_count"] == payload["students_count"] == students
    assert said.getvalue().startswith(f"Term: {term}\n")


@pytest.mark.parametrize(
    ("named", "refusal"),
    [
        (["--year", "1448"], "--year and --term must be supplied together"),
        (["--term", "2"], "--year and --term must be supplied together"),
        (["--year", "next", "--term", "2"], "Not a term"),
    ],
)
def test_half_a_term_is_refused(tmp_path, named, refusal):
    path = _write_one_course_csv(tmp_path, "TWO101", "Taught twice")
    with pytest.raises(CommandError, match=refusal):
        call_command("import_exam_timetable_csv", str(path), *named)


@pytest.mark.parametrize(
    ("running", "course"), [(1, "NOW101"), (2, "NEXT101")], ids=["state-b", "state-c"]
)
def test_the_build_command_is_for_the_running_term(running, course):
    """Both terms have registrations on file, whichever of them is running."""
    save_defaults(1448, 2, 1448, running)
    Student.objects.create(student_id=776001, program="IMPORT", section="F")
    scraped_exam_registration(776001, "NOW101", term="1")
    scraped_exam_registration(776001, "NEXT101", term="2")
    said = StringIO()
    call_command(
        "build_exam_timetable", label="Finals", days="Sun", periods="08:00-10:00", stdout=said
    )
    payload = json.loads(ExamTimetableRun.objects.get().result_json)
    assert payload["courses"] == [course]
    assert f"Term: 1448/{running}" in said.getvalue()
