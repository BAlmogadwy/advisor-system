# mypy: disable-error-code="no-untyped-def"

"""Student delta: export a baseline, export a delta from a frozen copy, import it.

Each test builds the LOCAL (target) state first and freezes it, then turns the same
test database into the PRODUCTION state, exports the baseline from it and imports
the delta into it.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from core.models import (
    AcademicAdvisor,
    Course,
    Instructor,
    Person,
    PersonName,
    SectionInstructor,
    Student,
    StudentCourse,
    UserScope,
)
from core.services import delta_files, people_names
from core.services import student_delta_import as importer
from core.services.student_delta import (
    StudentDeltaError,
    build_database_baseline,
    canonical_bytes,
    capture_sqlite_target,
    iter_database_records,
    load_student_baseline,
)

pytestmark = pytest.mark.django_db(transaction=True)

A, B, C, P = 1234567, 1234568, 1234569, 2345678

#: Two readings of the portal. SQLite writes the first without a fraction of a second.
EARLIER = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 20, 21, 30, 5, 120000, tzinfo=UTC)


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


def _advisor(advisor_id: str, name: str, *others: str, source: str = "portal") -> AcademicAdvisor:
    """An advisor of the list of people; ``others`` are the other spellings on file."""
    row = AcademicAdvisor.objects.create(
        advisor_id=advisor_id, full_name=name, email=f"a{advisor_id}@x.test", department="AI"
    )
    if people_names.name_key(name):
        # A second one with the same name is somebody else, as after the answer "another".
        person = people_names.new_person(name, source="portal")
        people_names._link(row, person)
        for one in others:
            people_names.add_spelling(person, one, source=source)
    return row


def _teacher(name: str, side: str = "", source: str = "college_page") -> Instructor:
    one = people_names.Incoming(name)
    settled = people_names.settle([one], people_names.TEACHER, source=source)
    row, _made = people_names.teacher_of(settled.people[people_names.name_key(name)])
    if side:
        SectionInstructor.objects.create(
            academic_year="1448", term="1", course_key="AI101", section=f"{side}1", instructor=row
        )
    return row


def _empty() -> None:
    """The other database: nobody has a name there yet."""
    for model in (StudentCourse, Student, SectionInstructor, AcademicAdvisor, Instructor, Person):
        model.objects.all().delete()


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
    _empty()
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
        "people_created": 1,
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
    new = AcademicAdvisor.objects.get(pk="41")
    assert (new.full_name, new.person.name, new.person.user) == ("Dr Y", "Dr Y", None)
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
    _student(A, advisor_id=" 5 ", gpa=None, total_earned_credits=None, portal_read_at=EARLIER)
    _row(A, "AI101", mark=None, programme_term=None)
    _row(A, "AI102", mark=95, status="failed", grade="F")
    _student(B, advisor_id="Dr  Y", name="طالب", gpa=4, portal_read_at=LATER)
    _student(C, advisor_id="", program=" ai ", section="f")
    snapshot = capture_sqlite_target(_snapshot(tmp_path / "copy.sqlite3"))
    assert snapshot.records == dict(iter_database_records())
    entries = build_database_baseline(exported_at_utc="")["students"]
    assert snapshot.read_at == {student_id: when for student_id, _print, when in entries}
    assert list(snapshot.read_at.values()) == [
        "2026-12-03T08:00:00.000000+00:00",
        "2026-12-20T21:30:05.120000+00:00",
        "",
    ]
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

    monkeypatch.setattr(delta_files, "configured_live_sqlite_path", lambda: target)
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
    _empty()
    _advisor("8", "Dr X", "Dr Ex")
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
    assert "NEW PERSON: Dr Y\n" in output and "Dr Z" not in output
    assert not {str(one) for one in (A, B, C)} & set(re.findall(r"\d+", output))


# ── Who was read from the portal later in production ─────────────


@pytest.mark.parametrize(
    ("there", "here", "travels"),
    [
        (None, None, True),
        (None, EARLIER, True),
        (EARLIER, EARLIER, True),
        (EARLIER, LATER, True),
        (LATER, EARLIER, False),
        (EARLIER, None, False),
    ],
)
def test_the_later_reading_of_a_student_stays(tmp_path, there, here, travels):
    _student(A, gpa=3.9, portal_read_at=here)
    _student(B, portal_read_at=here)
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _student(A, gpa=3.1, portal_read_at=there)
    artifact, document = _export(tmp_path, target)
    assert [one["student_id"] for one in document["students"]] == ([A, B] if travels else [B])
    assert document["summary"]["students_read_later_in_production"] == (0 if travels else 1)

    _publish(artifact)
    a, b = Student.objects.order_by("pk")
    assert (a.gpa, a.portal_read_at) == ((3.9, here) if travels else (3.1, there))
    assert b.portal_read_at == here


def _publish(artifact: Path) -> dict:
    pins = _pins(importer.import_student_delta_artifact(artifact))
    return importer.import_student_delta_artifact(artifact, apply=True, **pins)


def test_the_same_record_is_unchanged_whoever_read_it_later(tmp_path):
    _student(A, portal_read_at=EARLIER)
    _student(B, gpa=3.9, portal_read_at=EARLIER)
    target = _snapshot(tmp_path / "target.sqlite3")
    Student.objects.update(portal_read_at=LATER)
    with pytest.raises(CommandError, match=r"matches the baseline\.$"):
        _export(tmp_path, target)
    Student.objects.filter(pk=B).update(gpa=3.1)
    with pytest.raises(CommandError, match=r"^Nothing to publish.*later in production \(1\)\.$"):
        _export(tmp_path, target)


def test_a_new_result_alone_brings_the_time_of_its_reading(tmp_path):
    """It is no part of the record, so the count of changed students leaves it out."""
    _student(A, portal_read_at=LATER)
    _row(A, "AI101")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _student(A, portal_read_at=EARLIER)
    artifact, _document = _export(tmp_path, target)
    done = _publish(artifact)["operations"]
    assert (done["students_updated"], done["student_courses_created"]) == (0, 1)
    assert Student.objects.get().portal_read_at == LATER


def test_a_student_read_here_after_the_baseline_is_not_replaced(tmp_path):
    """The reading changed nothing of the record, so only its time tells."""
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    Student.objects.filter(pk=P).update(portal_read_at=LATER)  # not in the file
    pins = _pins(importer.import_student_delta_artifact(artifact))
    Student.objects.filter(pk=A).update(portal_read_at=EARLIER)
    for how in ({}, {"apply": True, **pins}):
        with pytest.raises(StudentDeltaError, match=r"^1 touched .* read from the portal later"):
            importer.import_student_delta_artifact(artifact, **how)
    assert not Student.objects.filter(pk=B).exists()

    Student.objects.filter(pk=A).update(portal_read_at=None)
    importer.import_student_delta_artifact(artifact, apply=True, **pins)
    Student.objects.update(portal_read_at=LATER)
    again = importer.import_student_delta_artifact(artifact, apply=True, **pins)
    assert again["mode"] == "already_applied"
    assert not Student.objects.exclude(portal_read_at=LATER).exists()


@pytest.mark.parametrize("wrong", [None, 5, "yesterday", "2026-12-20", "2026-12-20T21:30:05Z"])
def test_a_time_in_another_form_is_refused(tmp_path, wrong):
    """Times are compared as text, so there is one form."""
    target = _local_ahead_of_production(tmp_path)
    artifact, document = _export(tmp_path, target)
    document["students"][0]["read_at"] = wrong
    artifact.write_bytes(canonical_bytes(document) + b"\n")
    with pytest.raises(StudentDeltaError, match="read_at must be a time in UTC"):
        importer.load_student_delta(artifact)

    path = tmp_path / "baseline.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["students"][0][2] = wrong
    path.write_bytes(canonical_bytes(document) + b"\n")
    with pytest.raises(StudentDeltaError, match="a baseline's reading must be a time in UTC"):
        load_student_baseline(path)


# ── Whose name an advisor's is ───────────────────────────────────


def _published(tmp_path: Path, target: Path, **answers) -> dict:
    """The dry run, then the real one with everything it printed; the summary of the dry run."""
    artifact, _document = _export(tmp_path, target)
    dry = importer.import_student_delta_artifact(artifact, **answers)
    done = importer.import_student_delta_artifact(artifact, apply=True, **_pins(dry), **answers)
    assert (dry["mode"], done["mode"], done["operations"]) == (
        "dry_run",
        "applied",
        dry["operations"],
    )
    # The same file again changes nothing, also without the answers.
    again = importer.import_student_delta_artifact(artifact, apply=True, **_pins(dry))
    assert (again["mode"], again["names"]) == ("already_applied", [])
    return dry


def _made(summary: dict) -> tuple[int, int]:
    return summary["operations"]["advisors_created"], summary["operations"]["people_created"]


def _advisor_of(student_id: int) -> str:
    return Student.objects.get(pk=student_id).advisor_id


def _spellings(advisor_id: str) -> set[str]:
    names = PersonName.objects.filter(person__advisor__advisor_id=advisor_id)
    return set(names.values_list("spelling", flat=True))


def test_marks_that_change_leave_the_advisor_alone(tmp_path):
    _advisor("5", "Dr X")
    _student(A, "5", gpa=3.9)
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _advisor("9", "Dr X")
    _student(A, "9", gpa=3.1)
    dry = _published(tmp_path, target)
    assert (_made(dry), dry["operations"]["students_advisor_changed"]) == ((0, 0), 0)
    assert (Student.objects.get(pk=A).gpa, _advisor_of(A)) == (3.9, "9")


@pytest.mark.parametrize(
    ("here", "said"),
    [
        (("Dr  X",), []),  # two spaces
        # Renamed there, the old name is still known.
        (("Dr Xavier", "Dr X"), ["BY ANOTHER NAME: Dr X = Dr Xavier (advisor 9)"]),
        # Known there only by the other spelling of the local list.
        (("Dr Ex",), ["BY ANOTHER NAME: Dr X = Dr Ex (advisor 9)"]),
    ],
)
def test_an_advisor_of_another_spelling_is_the_one_who_is_there(tmp_path, here, said):
    _advisor("5", "Dr X", "Dr Ex")
    _student(A, "5")
    _student(B, "5")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _advisor("9", *here)
    _student(A, "9")
    dry = _published(tmp_path, target)
    assert (_made(dry), dry["operations"]["students_advisor_changed"]) == ((0, 0), 1)
    assert (_advisor_of(A), _advisor_of(B), dry["names"]) == ("9", "9", said)
    row = AcademicAdvisor.objects.get()
    assert row.full_name == here[0]
    assert people_names.advisor_ids_named("Dr X", unseen=True) == ["9"]  # for the next update


@pytest.mark.parametrize("teaches", [False, True])
def test_an_advisor_whose_full_name_somebody_else_has_there_is_asked_about(tmp_path, teaches):
    _advisor("5", "Dr X", "Dr Ex")
    _student(A, "5")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    advisor = _advisor("9", "Dr Ex").person
    other = (
        _teacher("Dr X").person if teaches else people_names.new_person("Dr X", source="account")
    )
    artifact, _document = _export(tmp_path, target)
    asked = importer.import_student_delta_artifact(artifact)
    assert asked["mode"] == "questions"
    assert f"(person {advisor.pk}," in asked["names"][0] and f"{other.pk}," in asked["names"][0]
    dry = _published(tmp_path, target, same=[f"Dr X={advisor.pk}"])
    assert dry["names"] == ["BY ANOTHER NAME: Dr X = Dr Ex (advisor 9)"]
    assert (_made(dry), _advisor_of(A)) == ((0, 0), "9")


def test_a_former_name_of_somebody_else_does_not_count_against_a_name(tmp_path):
    _advisor("5", "Dr X", "Dr Ex")
    _advisor("6", "Dr Z", "Dr X", "Dr Zed")
    _student(A, "5")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _advisor("9", "Dr X")
    _advisor("7", "Dr Ex", "Dr X")
    _student(A)
    artifact, document = _export(tmp_path, target)
    assert [one["spellings"] for one in document["advisors"]] == [["Dr Ex"]]
    _published(tmp_path, target)
    assert _advisor_of(A) == "9"


def test_an_advisor_whom_nobody_gets_now_is_not_asked_about(tmp_path):
    _student(A, "Dr Y", gpa=3.9)
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _teacher("Dr Y", "F")
    _student(A, "Dr Y", gpa=3.1)  # the name itself, as the scraper leaves it
    dry = _published(tmp_path, target)
    assert (_made(dry), dry["names"], _advisor_of(A)) == ((0, 0), [], "Dr Y")


def test_one_person_too_many_rolls_everything_back(tmp_path, monkeypatch):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    pins = _pins(importer.import_student_delta_artifact(artifact))
    settle = people_names.settle

    def one_more(*args, **options):
        people_names.new_person("Dr Extra", source="tests")
        return settle(*args, **options)

    monkeypatch.setattr(people_names, "settle", one_more)
    with pytest.raises(StudentDeltaError, match="row-count postcondition"):
        importer.import_student_delta_artifact(artifact, apply=True, **pins)
    assert not Person.objects.filter(name__in=["Dr Extra", "Dr Y"]).exists()


def test_an_advisor_renamed_only_online_keeps_the_name(tmp_path):
    _advisor("5", "Dr X")
    _student(A, "5")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _advisor("9", "Dr Xavier", "Dr X")
    _student(A, "9")
    artifact, document = _export(tmp_path, target)
    assert document["summary"]["students_changed"] == 1  # the names differ
    assert importer.import_student_delta_artifact(artifact)["mode"] == "already_applied"


def test_two_names_of_one_person_there_are_one_advisor(tmp_path):
    _advisor("5", "Dr X")
    _advisor("6", "Dr Ex")
    _student(A, "5")
    _student(B, "6", program="CS", section="F")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    person = _teacher("Dr X").person
    people_names.add_spelling(person, "Dr Ex", source="college_page")
    dry = _published(tmp_path, target)
    assert (_made(dry), dry["names"]) == (
        (1, 0),
        [
            "BY ANOTHER NAME: Dr X = Dr Ex",
            f"BECOMES AN ADVISOR: Dr Ex = Dr X (person {person.pk}, side unknown)",
        ],
    )
    row = AcademicAdvisor.objects.get()
    assert (row.person, row.full_name, row.department) == (person, "Dr Ex", "AI,CS")
    assert _advisor_of(A) == _advisor_of(B) == row.advisor_id
    assert not UserScope.objects.exists() and Instructor.objects.count() == 1


def test_two_raw_spellings_of_one_new_name_are_one_person(tmp_path):
    _student(A, "Dr  Y")
    _student(B, "Dr Y")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    dry = _published(tmp_path, target)
    assert (_made(dry), dry["names"]) == ((1, 1), ["NEW PERSON: Dr Y"])
    assert _advisor_of(A) == _advisor_of(B) == AcademicAdvisor.objects.get(full_name="Dr Y").pk


def test_a_nearly_equal_name_is_shown_beside_a_new_person(tmp_path):
    near = chr(0x623) + "حمد فهد", chr(0x627) + "حمد فهد"  # with and without a hamza
    _student(A, near[0])
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _advisor("9", near[1])
    dry = _published(tmp_path, target)
    assert dry["names"] == [f"NEW PERSON: {near[0]} (nearly the same name: {near[1]})"]
    assert _made(dry) == (1, 1)


@pytest.mark.parametrize(("answer", "made"), [("same", (1, 0)), ("another", (1, 1))])
def test_a_name_that_does_not_fit_waits_for_an_answer(tmp_path, answer, made):
    _advisor("5", "Dr X")
    _student(A, "5", section="F")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    teacher = _teacher("Dr X", "M")  # teaches only men, and the advisor has only women
    _student(P)
    artifact, _document = _export(tmp_path, target)
    asked = importer.import_student_delta_artifact(artifact)
    who = f"Dr X (person {teacher.person_id}, M)"
    assert (asked["mode"], asked["operations"], asked["names"]) == (
        "questions",
        {},
        [f"ASK: Dr X - the name is already here (side): {who}. The same person?"],
    )
    pins = {
        **_pins(asked),
        "expected_operations": dict.fromkeys(importer.EXPECTED_OPERATION_KEYS, 0),
    }
    with pytest.raises(StudentDeltaError, match="wait for an answer"):
        importer.import_student_delta_artifact(artifact, apply=True, **pins)
    assert not Student.objects.filter(pk=A).exists()

    dry = _published(tmp_path, target, **{answer: ["Dr X"]})
    assert _made(dry) == made
    row = AcademicAdvisor.objects.get(pk=_advisor_of(A))
    assert (row.person == teacher.person) == (answer == "same")


def test_an_answer_nobody_asked_for_is_refused(tmp_path):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    for wrong in ("Dr X", "Dr Y", "Nobody"):
        with pytest.raises(StudentDeltaError, match="No question is open about this name"):
            importer.import_student_delta_artifact(artifact, same=[wrong])


def test_of_several_people_the_number_says_who_is_meant(tmp_path):
    _advisor("5", "Dr New", "Dr X", "Dr Ex")
    _student(A, "5")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    people = _teacher("Dr X").person, _advisor("9", "Dr Ex").person
    artifact, _document = _export(tmp_path, target)
    # Two people there have the other spellings, so neither is taken, not even the advisor.
    assert importer.import_student_delta_artifact(artifact)["mode"] == "questions"
    with pytest.raises(StudentDeltaError, match="Say which person"):
        importer.import_student_delta_artifact(artifact, same=["Dr New"])
    dry = _published(tmp_path, target, same=[f"Dr New={people[1].pk}"])
    assert (_made(dry), _advisor_of(A), _spellings("9")) == ((0, 0), "9", {"Dr Ex", "Dr New"})


def test_a_delta_that_needed_answers_is_applied_already_with_the_same_answers(tmp_path):
    _advisor("5", "Dr X")
    _advisor("6", "Dr Y")
    _student(A, "5")
    _student(B, "6", section="F")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    person = _advisor("9", "Dr P", "Dr X").person
    _advisor("7", "Dr Q", "Dr X")  # this name stays a question, whatever is answered once
    _teacher("Dr Y", "M")  # and this one is none any more after the answer
    artifact, _document = _export(tmp_path, target)
    same = ["Dr Y", f"Dr X={person.pk}"]
    dry = importer.import_student_delta_artifact(artifact, same=same)
    importer.import_student_delta_artifact(artifact, apply=True, **_pins(dry), same=same)
    assert _advisor_of(A) == "9"
    again = importer.import_student_delta_artifact(artifact, apply=True, **_pins(dry), same=same)
    assert again["mode"] == "already_applied"
    with pytest.raises(StudentDeltaError, match="give the same answers again"):
        importer.import_student_delta_artifact(artifact)


@pytest.mark.parametrize("advises", [False, True])
def test_what_only_the_teacher_screen_calls_somebody_gives_no_students(tmp_path, advises):
    _advisor("5", "Dr X")
    _student(A, "5")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    if advises:
        person = _advisor("9", "Dr Z", "Dr X", source="teacher_screen").person
    else:
        person = _teacher("Dr X", source="teacher_screen").person
    artifact, _document = _export(tmp_path, target)
    asked = importer.import_student_delta_artifact(artifact)
    assert asked["mode"] == "questions" and "(screen)" in asked["names"][0]
    _published(tmp_path, target, same=["Dr X"])
    assert AcademicAdvisor.objects.get(pk=_advisor_of(A)).person == person
    # The operator has said so: the next update asks nothing.
    assert PersonName.objects.get(person=person, spelling="Dr X").source == "portal"


def test_the_export_leaves_out_what_only_the_teacher_screen_or_somebody_else_has(tmp_path):
    advisor = _advisor("5", "Dr X", "Dr Ex", "Dr Shared")
    people_names.add_spelling(advisor.person, "Dr Screen", source="teacher_screen")
    _teacher("Dr Other")
    people_names.add_spelling(
        Person.objects.get(name="Dr Other"), "Dr Shared", source="college_page"
    )
    _student(A, "5", program="CS")
    _student(B, "5", section="F")
    _student(C, "Dr Ex")  # the scraper's raw name, older than the spelling
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _artifact, document = _export(tmp_path, target)
    assert document["advisors"] == [
        {"full_name": "Dr X", "department": "AI;CS", "sides": ["F", "M"], "spellings": ["Dr Ex"]}
    ]


@pytest.mark.parametrize("raw", [False, True])
def test_the_export_refuses_two_local_advisors_with_one_name(tmp_path, raw):
    _advisor("5", "Dr X", *(["Dr Y"] if raw else []))
    _advisor("6", "Dr Z" if raw else "Dr X", *(["Dr Y"] if raw else []))
    _student(A, "Dr Y" if raw else "6")
    target = _snapshot(tmp_path / "target.sqlite3")
    named = "Dr Y" if raw else "Dr X"
    with pytest.raises(CommandError, match=f"Advisors 5 and 6 are or were both called {named},"):
        _export(tmp_path, target)


@pytest.mark.parametrize("what", ["advisor", "teacher"])
def test_a_database_whose_people_are_not_listed_yet_is_refused(tmp_path, what):
    target = _local_ahead_of_production(tmp_path)
    artifact, _document = _export(tmp_path, target)
    old = (
        AcademicAdvisor.objects.create(advisor_id="77", full_name="Dr Old", email="old@x.test")
        if what == "advisor"
        else Instructor.objects.create(full_name="Dr Old", normalised_name="dr old")
    )
    with pytest.raises(StudentDeltaError, match="people_convert first"):
        importer.import_student_delta_artifact(artifact)
    call_command("people_convert", "--apply")
    assert importer.import_student_delta_artifact(artifact)["mode"] == "dry_run"
    # Rows that name nobody get no person, and nothing waits for them.
    type(old).objects.filter(pk=old.pk).update(full_name="null", person=None)
    AcademicAdvisor.objects.create(advisor_id="Dr Q", full_name="Dr Q", email="q@x.test")
    assert importer.import_student_delta_artifact(artifact)["mode"] == "dry_run"


def test_an_advisor_whose_number_has_letters_gets_no_students(tmp_path):
    _advisor("5", "Dr X")
    _student(A, "5")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _advisor("A002", "Dr X")
    artifact, _document = _export(tmp_path, target)
    with pytest.raises(StudentDeltaError, match="not made of digits"):
        importer.import_student_delta_artifact(artifact)


def test_a_file_of_the_older_kind_is_refused(tmp_path):
    target = _local_ahead_of_production(tmp_path)
    artifact, document = _export(tmp_path, target)
    document["schema_version"] = "academic_student_delta.v2"
    artifact.write_bytes(canonical_bytes(document) + b"\n")
    with pytest.raises(StudentDeltaError, match="unsupported version"):
        importer.load_student_delta(artifact)


def test_the_command_asks_and_takes_the_answer(tmp_path, capsys):
    _advisor("5", "Dr X")
    _student(A, "5", section="F")
    target = _snapshot(tmp_path / "target.sqlite3")
    _empty()
    _teacher("Dr X", "M")
    artifact, _document = _export(tmp_path, target)
    call_command("import_student_delta", str(artifact))
    output = capsys.readouterr().out
    assert "ASK: Dr X - the name is already here (side)" in output and "ANSWER FIRST" in output
    call_command("import_student_delta", str(artifact), same=["Dr X"])
    output = capsys.readouterr().out
    assert "BECOMES AN ADVISOR: Dr X = Dr X" in output and "and the same answers." in output
    with pytest.raises(CommandError, match="No question is open"):
        call_command("import_student_delta", str(artifact), another=["Dr Q"])
