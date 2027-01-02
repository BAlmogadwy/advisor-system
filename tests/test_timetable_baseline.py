# mypy: disable-error-code="no-untyped-def,index"

"""What the live site writes down of one term, and that a frozen copy is read in the same way."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.models import Student, StudentTermSection, TermSection, TimetableScenario
from core.services import delta_files
from core.services.student_delta import database_migration_metadata
from core.services.timetable_baseline import (
    build_timetable_baseline,
    capture_current_timetable_state,
    current_student_roster,
    load_timetable_baseline,
)
from core.services.timetable_delta import (
    TimetableDeltaError,
    capture_sqlite_timetable_state,
    state_sha256,
)
from tests.timetable_sites import (
    FIRST,
    SECOND,
    WRITTEN_AT,
    for_programmes,
    frozen,
    in_state,
    meet,
    register,
    section,
    student,
    write,
)

pytestmark = pytest.mark.django_db


def _two_terms() -> None:
    """State B: a class with one label in both terms, one of 1448/2 alone, and beside them what is
    of no term: a draft of the department, and links that lead somewhere else."""
    in_state("B")
    one, two = student(700001), student(700002, " ds ", "F")
    Student.objects.update(name="Must not be exported", registration_no="NEITHER-THIS")
    read = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
    Student.objects.filter(pk=one.pk).update(portal_read_at=read)
    old = section(FIRST, "AI 101", "M1", "SUN 09:00 10:00 R1", available_capacity=20)
    new = section(SECOND, "AI 101", "M1", "MON 11:00 12:00 R2", "WED 11:00 12:00")
    alone = section(SECOND, "DS 201", "F1", source_file="C:/private/local-source.xlsx")
    for_programmes(old, "import", "AI")
    for_programmes(new, "observed", "AI")
    for_programmes(alone, "import", "DS")
    register(one, old, new)
    register(two, alone)
    register(one, alone, source="registration_plan_1448_t2")

    draft = TermSection.objects.create(
        scenario=TimetableScenario.objects.create(academic_year="1448", term="2", name="draft"),
        course_code="AI",
        course_number="998",
        course_key="AI998",
        section="M1",
    )
    for at in (old, draft):
        StudentTermSection.objects.create(
            student_id=700002, academic_year="1448", term="2", term_section=at, source="planner"
        )


@pytest.mark.django_db(transaction=True)
def test_the_live_site_and_a_frozen_copy_are_read_the_same(tmp_path):
    _two_terms()
    copy = frozen(tmp_path / "copy.sqlite3")
    for term in (FIRST, SECOND):
        captured = capture_sqlite_timetable_state(copy, term)
        assert captured.state == capture_current_timetable_state(term)
        assert captured.student_roster == current_student_roster()
        assert captured.migrations == database_migration_metadata()


def test_a_state_is_of_its_own_term_and_of_nothing_else():
    _two_terms()
    state = capture_current_timetable_state(SECOND)

    def of(name: str) -> list[dict]:
        return sorted(state[name], key=lambda one: (one["course_code"], one.get("student_id", 0)))

    assert (state["academic_year"], state["term"]) == SECOND
    ai, ds = (
        {"course_code": "AI", "course_number": "101", "section": "M1"},
        {"course_code": "DS", "course_number": "201", "section": "F1"},
    )
    assert [one["available_capacity"] for one in of("sections")] == [None, None]
    assert of("programs") == [
        {**ai, "program_code": "AI", "assignment_source": "observed"},
        {**ds, "program_code": "DS", "assignment_source": "import"},
    ]
    assert {(one["day"], one["room"]) for one in state["meetings"]} == {("MON", "R2"), ("WED", "")}
    assert of("student_term_sections") == [
        {**ai, "student_id": 700001, "source": "scraper_timetable"},
        {**ds, "student_id": 700001, "source": "registration_plan_1448_t2"},
        {**ds, "student_id": 700002, "source": "scraper_timetable"},
    ]
    assert state_sha256(state) != state_sha256({**state, "term": "1"})


@pytest.mark.parametrize(
    ("mistake", "said"),
    [
        (lambda at: section(SECOND, "AI 101", "m1"), "A section of the term .* twice: AI101 M1"),
        (lambda at: TermSection.objects.filter(id=at.id).update(course_key="AI1"), "course_key"),
        (lambda at: meet(at, "FRI 09:00 10:00"), "AI 101 M1 meeting.*SUN-THU"),
        (lambda at: meet(at, "SUN 9:00 10:00"), "AI 101 M1 meeting.*HH:MM"),
        (lambda at: meet(at, "SUN 10:00 09:00"), "AI 101 M1 meeting.*earlier than"),
    ],
)
def test_a_mistake_on_file_is_refused_by_name_in_its_own_term_alone(mistake, said):
    """State B. M1 in each term is two classes; M1 and m1 in one term is a mistake."""
    in_state("B")
    section(FIRST, "AI 101", "M1", "SUN 09:00 10:00")
    mistake(section(SECOND, "AI 101", "M1", "SUN 09:00 10:00"))
    assert len(capture_current_timetable_state(FIRST)["sections"]) == 1
    with pytest.raises(TimetableDeltaError, match=said):
        capture_current_timetable_state(SECOND)


def test_the_command_writes_the_term_and_names_nobody(tmp_path):
    _two_terms()
    output = tmp_path / "out" / "baseline.json"
    said = StringIO()
    call_command(
        "export_timetable_baseline", year="1448", term="2", output=str(output), stdout=said
    )

    payload = output.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    assert output.with_name("baseline.json.sha256").read_text(encoding="ascii") == f"{digest}\n"
    document = json.loads(payload)
    assert document["state"] == capture_current_timetable_state(SECOND)
    assert document["students"] == [
        {
            "student_id": 700001,
            "program": "AI",
            "section": "M",
            "status": "active",
            "portal_read_at": "2026-12-03T08:00:00.000000+00:00",
        },
        {
            "student_id": 700002,
            "program": "DS",
            "section": "F",
            "status": "active",
            "portal_read_at": "",
        },
    ]
    for private in ("Must not be exported", "NEITHER-THIS", "local-source", "AI998"):
        assert private not in payload.decode("utf-8")
    assert f"baseline of term 1448/2 to {output} (sha256={digest})" in said.getvalue()
    assert (
        "Term 1448/2 here: 2 section(s), 2 meeting(s), 3 registration(s) of 2 student(s)."
        in said.getvalue()
    )
    assert "holds student numbers: keep it out of Git" in said.getvalue()

    loaded = load_timetable_baseline(output)
    assert loaded.sha256 == digest
    assert loaded.state == document["state"]
    assert loaded.student_roster == current_student_roster()


def test_a_baseline_is_never_written_over_unasked(tmp_path):
    in_state("B")
    output = tmp_path / "baseline.json"
    asked = {"year": "1448", "term": "2", "output": str(output)}
    call_command("export_timetable_baseline", **asked, stdout=StringIO())
    first = output.read_bytes()
    section(SECOND, "AI 101", "M1")
    with pytest.raises(CommandError, match="already exists; pass --force"):
        call_command("export_timetable_baseline", **asked, stdout=StringIO())
    assert output.read_bytes() == first
    call_command("export_timetable_baseline", **asked, force=True, stdout=StringIO())
    assert len(load_timetable_baseline(output).state["sections"]) == 1


def test_a_baseline_is_never_written_over_the_live_database(tmp_path, monkeypatch):
    live = tmp_path / "live.sqlite3"
    monkeypatch.setattr(delta_files, "configured_live_sqlite_path", lambda: live)
    with pytest.raises(CommandError, match="must not overwrite"):
        call_command(
            "export_timetable_baseline", year="1448", term="1", output=str(live), force=True
        )
    assert not live.exists()


@pytest.mark.parametrize(
    ("state", "open_terms", "closed"),
    [
        ("A", ("1448/1", "1448/2"), ("1447/2", "1448/3")),
        ("B", ("1448/1", "1448/2"), ("1447/2", "1449/1")),
        ("C", ("1448/2", "1449/1"), ("1448/1", "1448/3")),
    ],
)
def test_a_baseline_is_of_a_term_that_is_open(tmp_path, state, open_terms, closed):
    in_state(state)
    for name in (*open_terms, *closed):
        year, term = name.split("/")
        output = tmp_path / f"{year}-{term}.json"
        asked = {"year": year, "term": term, "output": str(output), "stdout": StringIO()}
        if name in open_terms:
            call_command("export_timetable_baseline", **asked)
            assert load_timetable_baseline(output).state["term"] == term
            continue
        with pytest.raises(CommandError, match=f"{name} is neither the running term"):
            call_command("export_timetable_baseline", **asked)
        assert not output.exists()


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda one: one["state"]["sections"][0].update(course_name="x"), "its own digest"),
        (lambda one: one["state"].update(term="1"), "its own digest"),
        (lambda one: one.update(schema_version="academic_timetable_baseline.v0"), "Write a new"),
        (lambda one: one.update(names=["x"]), "exactly the expected keys"),
        (lambda one: one["migrations"].update(applied_sha256=""), "core-migration summary"),
    ],
    ids=["a section", "the term", "the version", "one thing more", "the migrations"],
)
def test_a_baseline_that_is_not_what_the_live_site_wrote_is_refused(tmp_path, change, said):
    _two_terms()
    document = build_timetable_baseline(SECOND, exported_at_utc=WRITTEN_AT)
    change(document)
    with pytest.raises(TimetableDeltaError, match=said):
        load_timetable_baseline(write(tmp_path / "baseline.json", document))
