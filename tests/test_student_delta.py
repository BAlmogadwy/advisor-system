# mypy: disable-error-code="no-untyped-def"

"""Student delta: export a baseline, export a delta from a frozen copy, import it.

Each test builds the LOCAL (target) state first and freezes it, then turns the same
test database into the PRODUCTION state, exports the baseline from it and imports
the delta into it.
"""

from __future__ import annotations

import json
import sqlite3
from io import StringIO
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from core.management.commands import export_student_delta as export_command
from core.models import AcademicAdvisor, Course, Student, StudentCourse, UserScope
from core.services import student_delta_import as importer
from core.services.student_delta import (
    StudentDeltaError,
    canonical_bytes,
    capture_sqlite_target,
    iter_database_records,
)

pytestmark = pytest.mark.django_db(transaction=True)

A, B, C, P = 1234567, 1234568, 1234569, 2345678


def _snapshot(path: Path) -> Path:
    path.unlink(missing_ok=True)
    connection.ensure_connection()
    with sqlite3.connect(path) as destination:
        connection.connection.backup(destination)
    return path


def _course(code: str) -> Course:
    return Course.objects.get_or_create(
        course_code=code, defaults={"department": "AI", "description": code, "credit_hours": 3}
    )[0]


def _student(student_id: int, advisor_id: str = "", **overrides) -> Student:
    values = {
        "registration_no": str(student_id),
        "name": f"Student {student_id}",
        "nationality": "SA",
        "status": "ACTIVE",
        "gpa": 3.5,
        "total_registered_credits": 30,
        "total_earned_credits": 27,
        "current_registered_credits": 15,
        "program": "AI",
        "section": "M",
        "advisor_id": advisor_id,
    }
    values.update(overrides)
    return Student.objects.create(student_id=student_id, **values)


def _row(student_id: int, code: str, **overrides) -> StudentCourse:
    values = {"programme_term": 1, "status": "passed", "grade": "A", "mark": 95.0}
    values.update(overrides)
    return StudentCourse.objects.create(student_id=student_id, course=_course(code), **values)


def _advisor(advisor_id: str, name: str) -> AcademicAdvisor:
    return AcademicAdvisor.objects.create(
        advisor_id=advisor_id, full_name=name, email=f"a{advisor_id}@x.test", department="AI"
    )


def _account(username: str, advisor_id: str) -> None:
    UserScope.objects.create(user=User.objects.create(username=username), advisor_id=advisor_id)


def _export(tmp_path: Path, target: Path) -> tuple[Path, dict]:
    baseline = tmp_path / "baseline.json"
    call_command("export_student_baseline", str(baseline), "--force", stdout=StringIO())
    artifact = tmp_path / "delta.json"
    call_command(
        "export_student_delta",
        str(baseline),
        str(target),
        str(artifact),
        "--force",
        stdout=StringIO(),
    )
    return artifact, json.loads(artifact.read_text(encoding="utf-8"))


def _pins(summary: dict) -> dict:
    return {
        "expected_artifact_sha256": summary["artifact_sha256"],
        "expected_base_state_sha256": summary["base_state_sha256"],
        "expected_operations": summary["operations"],
    }


def _local_ahead_of_production(tmp_path: Path) -> Path:
    """Local: A (changed), B (new), C (advisor changed); production: A, C, P, accounts."""

    _advisor("5", "Dr X")
    _advisor("6", "Dr Z")
    _student(A, advisor_id="5", gpa=3.9)
    _row(A, "AI101", grade="A")
    _row(A, "AI102", status="studying", grade="", mark=None)
    _student(B, advisor_id="Dr Y", program="CS")
    _row(B, "NEW200")
    _student(C, advisor_id="5")
    target = _snapshot(tmp_path / "target.sqlite3")

    # Production numbers its advisors differently: "Dr X" is 9 there, and 40 is an
    # account's id with no advisor row at all.
    StudentCourse.objects.all().delete()
    Student.objects.all().delete()
    AcademicAdvisor.objects.all().delete()
    Course.objects.filter(course_code="NEW200").delete()
    _advisor("9", "Dr X")
    _advisor("7", "Dr Z")
    _account("dr.x", "9")
    _account("orphan", "40")
    _student(A, advisor_id="9", gpa=3.1)
    _row(A, "AI101", grade="B", mark=80.0)
    _row(A, "AI999")
    _student(C, advisor_id="7")
    _student(P, advisor_id="7")
    _row(P, "AI101")
    return target


def test_end_to_end_publishes_changes_and_leaves_everything_else(tmp_path):
    target = _local_ahead_of_production(tmp_path)
    artifact, document = _export(tmp_path, target)
    assert [item["student_id"] for item in document["students"]] == [A, B, C]
    assert document["summary"]["students_production_only"] == 1

    dry = importer.import_student_delta_artifact(artifact)
    assert dry["mode"] == "dry_run" and not dry["writes_performed"]
    assert dry["operations"] == {
        "students_created": 1,
        "students_updated": 2,
        "student_courses_created": 2,
        "student_courses_updated": 1,
        "student_courses_deleted": 1,
        "courses_created": 1,
        "advisors_created": 1,
        "students_advisor_changed": 2,
        "students_advisor_without_account": 1,
    }
    assert Student.objects.filter(student_id=B).count() == 0

    applied = importer.import_student_delta_artifact(artifact, apply=True, **_pins(dry))
    assert applied["mode"] == "applied"

    a, b, c = (Student.objects.get(pk=pk) for pk in (A, B, C))
    assert (a.gpa, a.advisor_id) == (3.9, "9")  # same advisor by name: id left alone
    assert c.advisor_id == "9"  # "Dr X" resolves to production's 9, never local 5
    assert b.advisor_id == "41"  # above every numeric id, including the account's 40
    assert AcademicAdvisor.objects.get(pk="41").full_name == "Dr Y"
    assert sorted(
        StudentCourse.objects.filter(student_id=A).values_list("course__course_code", "grade")
    ) == [("AI101", "A"), ("AI102", "")]
    assert Student.objects.get(pk=P).advisor_id == "7"
    assert StudentCourse.objects.filter(student_id=P).count() == 1
    assert UserScope.objects.count() == 2 and User.objects.count() == 2

    again = importer.import_student_delta_artifact(artifact, apply=True, **_pins(dry))
    assert again["mode"] == "already_applied" and not again["writes_performed"]


def test_sqlite_and_orm_readers_agree(tmp_path):
    _advisor("5", "  Dr X  ")
    _student(A, advisor_id=" 5 ", gpa=None, total_earned_credits=None)
    _row(A, "AI101", mark=None, programme_term=None)
    _row(A, "AI102", mark=95, status="failed", grade="F")
    _student(B, advisor_id="Dr  Y", name="طالب", gpa=4)
    _student(C, advisor_id="", program=" ai ", section="f")
    snapshot = capture_sqlite_target(_snapshot(tmp_path / "copy.sqlite3"))
    assert snapshot.records == dict(iter_database_records())
    assert snapshot.records[A]["student"]["advisor"] == "Dr X"
    assert snapshot.records[B]["student"]["advisor"] == "Dr  Y"
    assert snapshot.records[A]["courses"][1]["mark"] == 95.0


def test_a_placeholder_named_advisor_is_never_published(tmp_path):
    # A row named "null" names nobody, exactly like a blank-named row: the
    # exporter refuses the unresolved id instead of publishing "null".
    _advisor("40", "null")
    _student(A, advisor_id="40")
    _student(B, advisor_id="null")
    records = dict(iter_database_records())
    assert records[A]["student"]["advisor"] == "id:40"
    assert records[B]["student"]["advisor"] == ""
    with pytest.raises(StudentDeltaError, match="no advisor row carries"):
        capture_sqlite_target(_snapshot(tmp_path / "copy.sqlite3"))


def test_a_mixed_production_state_is_refused_not_taken_as_applied(tmp_path):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    Student.objects.filter(pk=C).update(advisor_id="9")  # C alone now matches the target
    with pytest.raises(StudentDeltaError, match="Production changed since the baseline"):
        importer.import_student_delta_artifact(artifact)
    assert not Student.objects.filter(pk=B).exists()


def test_dry_run_and_apply_refuse_when_production_moved(tmp_path):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    dry = importer.import_student_delta_artifact(artifact)
    Student.objects.filter(pk=C).update(name="Edited online")
    with pytest.raises(StudentDeltaError, match="Production changed since the baseline"):
        importer.import_student_delta_artifact(artifact, apply=True, **_pins(dry))
    assert not Student.objects.filter(pk=B).exists()


@pytest.mark.parametrize(
    "change",
    [
        {"expected_artifact_sha256": None},
        {"expected_base_state_sha256": "0" * 64},
        {"expected_operations": {"students_created": 1}},
        {"expected_operations": "wrong-count"},
    ],
)
def test_apply_requires_every_pin(tmp_path, change):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    pins = _pins(importer.import_student_delta_artifact(artifact))
    if change.get("expected_operations") == "wrong-count":
        change = {"expected_operations": {**pins["expected_operations"], "students_created": 2}}
    with pytest.raises(StudentDeltaError):
        importer.import_student_delta_artifact(artifact, apply=True, **{**pins, **change})
    assert not Student.objects.filter(pk=B).exists()


def test_a_failed_postcondition_rolls_everything_back(tmp_path, monkeypatch):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    pins = _pins(importer.import_student_delta_artifact(artifact))

    def fail(*_args):
        raise StudentDeltaError("forced")

    monkeypatch.setattr(importer, "_assert_postconditions", fail)
    with pytest.raises(StudentDeltaError, match="forced"):
        importer.import_student_delta_artifact(artifact, apply=True, **pins)
    assert not Student.objects.filter(pk=B).exists()
    assert not AcademicAdvisor.objects.filter(full_name="Dr Y").exists()
    assert Student.objects.get(pk=A).gpa == 3.1


def test_tampered_or_reencoded_artifacts_are_refused(tmp_path):
    target = _local_ahead_of_production(tmp_path)
    artifact, document = _export(tmp_path, target)
    document["students"][0]["record"]["student"]["gpa"] = 4.0
    artifact.write_bytes(canonical_bytes(document) + b"\n")
    with pytest.raises(StudentDeltaError, match="target fingerprint"):
        importer.load_student_delta(artifact)
    artifact.write_text(json.dumps(document, indent=2), encoding="utf-8")
    with pytest.raises(StudentDeltaError, match="canonical JSON"):
        importer.load_student_delta(artifact)


def test_export_refuses_a_dangling_advisor_id_and_an_empty_delta(tmp_path):
    _student(A, advisor_id="77")
    target = _snapshot(tmp_path / "target.sqlite3")
    with pytest.raises(CommandError, match="advisor id that no advisor row carries"):
        _export(tmp_path, target)

    Student.objects.filter(pk=A).update(advisor_id="")
    same = _snapshot(tmp_path / "same.sqlite3")
    with pytest.raises(CommandError, match="Nothing to publish"):
        _export(tmp_path, same)


def test_export_leaves_out_of_scope_students_and_refuses_the_live_database(tmp_path, monkeypatch):
    _student(A)
    _student(B, program="XYZ")
    _student(123, program="AI")
    target = _snapshot(tmp_path / "target.sqlite3")
    Student.objects.all().delete()
    artifact, document = _export(tmp_path, target)
    assert [item["student_id"] for item in document["students"]] == [A]
    assert document["summary"]["students_out_of_scope"] == 2

    monkeypatch.setattr(export_command, "configured_live_sqlite_path", lambda: target)
    with pytest.raises(CommandError, match="not the live local database"):
        call_command(
            "export_student_delta", str(tmp_path / "baseline.json"), str(target), str(artifact)
        )


def test_export_refuses_different_core_migrations(tmp_path):
    _student(A)
    target = _snapshot(tmp_path / "target.sqlite3")
    Student.objects.all().delete()
    baseline = tmp_path / "baseline.json"
    call_command("export_student_baseline", str(baseline), stdout=StringIO())
    document = json.loads(baseline.read_text(encoding="utf-8"))
    document["migrations"]["applied_count"] += 1
    baseline.write_bytes(canonical_bytes(document) + b"\n")
    with pytest.raises(CommandError, match="different core migrations"):
        call_command("export_student_delta", str(baseline), str(target), str(tmp_path / "d.json"))


def test_an_ambiguous_production_advisor_name_is_refused(tmp_path):
    _advisor("5", "Dr X")
    _student(A, advisor_id="5")
    target = _snapshot(tmp_path / "target.sqlite3")
    Student.objects.all().delete()
    AcademicAdvisor.objects.all().delete()
    _advisor("8", "Dr X")
    _advisor("9", "Dr X")
    artifact, _document = _export(tmp_path, target)
    with pytest.raises(StudentDeltaError, match="share one full name"):
        importer.import_student_delta_artifact(artifact)


def test_import_command_prints_counts_and_the_dry_run_notice(tmp_path, capsys):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    call_command("import_student_delta", str(artifact))
    output = capsys.readouterr().out
    assert "DRY RUN ONLY" in output and '"students_created": 1' in output
    assert str(A) not in output and "Dr Y" not in output
