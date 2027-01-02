# mypy: disable-error-code="no-untyped-def,index"

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.models import (
    Student,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services import delta_files, timetable_delta
from core.services.real_sections import Term
from core.services.timetable_delta import LEFT_OUT, canonical_state_document, state_sha256
from tests.section_terms import in_term
from tests.timetable_sites import (
    FIRST,
    SECOND,
    file_for,
    for_programmes,
    frozen,
    in_state,
    leave,
    register,
    rows_of,
    section,
    student,
    write,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _baseline(term: Term, path: Path) -> Path:
    call_command(
        "export_timetable_baseline",
        year=term.year,
        term=term.term,
        output=str(path),
        stdout=StringIO(),
    )
    return path


def _export(term: Term, baseline: Path, target: Path, output: Path, **more) -> list[str]:
    """The lines that the command prints."""
    said = StringIO()
    call_command(
        "export_timetable_delta",
        year=term.year,
        term=term.term,
        baseline=str(baseline),
        target=str(target),
        output=str(output),
        stdout=said,
        **more,
    )
    return said.getvalue().splitlines()


def _refused(match: str, *args, **more) -> None:
    with pytest.raises(CommandError, match=match):
        _export(*args, **more)


def _one_student_to_send(tmp_path: Path) -> tuple[Path, Path]:
    """State B: the baseline, and a copy with one registration of 1448/2 more."""
    in_state("B")
    who, at = student(710001), section(SECOND, "AI 201", "A")
    baseline = _baseline(SECOND, tmp_path / "baseline.json")
    register(who, at)
    return baseline, frozen(tmp_path / "target.sqlite3")


@pytest.mark.parametrize(("state", "term"), [("A", FIRST), ("B", SECOND), ("C", SECOND)])
def test_export_is_scoped_deterministic_and_uses_complete_touched_student_sets(
    tmp_path, state, term
):
    in_state(state)
    stable, unchanged, unscheduled, roster_changed = (
        student(number, section="G1") for number in range(700001, 700005)
    )
    student(700006)  # registered in nothing, here and there
    Student.objects.update(name="Must not be exported")

    first = section(term, "AI 101", "A", source_file="C:/private/local-source.xlsx")
    second = section(term, "AI 102", "A")
    no_longer_scheduled = section(term, "AI 104", "A", "TUE 11:00 12:00 R4")
    removed_orphan = section(term, "AI 199", "A", source_tag="other")
    for_programmes(first, "import", "AI")
    for_programmes(first, "observed", "CY")
    slot_a = {"building": "B1", "floor_wing": "F1", "instructor": "Instructor A"}
    slot_b = {"floor_wing": "F2", "room": "R2", "instructor": "Instructor B"}
    first_meeting = TermSectionMeeting.objects.create(
        term_section=first, day="SUN", start_time="09:00", end_time="10:00", room="R1", **slot_a
    )
    second_meeting = TermSectionMeeting.objects.create(
        term_section=second,
        day="MON",
        start_time="10:00",
        end_time="11:00",
        building="Old",
        **slot_b,
    )
    register(stable, first)
    register(unchanged, first)
    register(unscheduled, no_longer_scheduled)
    register(roster_changed, first)
    register(stable, first, source="registration_plan_1448_t1")

    scenario = TimetableScenario.objects.create(academic_year="1448", term="1", name="private")
    scenario_section = TermSection.objects.create(
        scenario=scenario,
        source_tag="tw_auto",
        course_code="AI",
        course_number="998",
        course_key="AI998",
        section="A",
    )
    StudentTermSection.objects.create(
        student_id=stable.student_id,
        academic_year=term.year,
        term=term.term,
        source="scraper_timetable",
        term_section=scenario_section,
    )
    if state != "A":
        # The same class in the other term, and what happens there is no business of this file.
        elsewhere = in_term(first, *(FIRST if term == SECOND else SECOND))
        register(stable, elsewhere)
        register(unchanged, elsewhere)
    baseline = _baseline(term, tmp_path / "baseline.json")
    baseline_hash = hashlib.sha256(baseline.read_bytes()).hexdigest()

    if state != "A":
        leave(stable, elsewhere)
        elsewhere.meetings.update(room="R77")
        section(FIRST if term == SECOND else SECOND, "AI 777", "A")
    third = section(term, "AI 103", "A", "WED 12:00 13:00 R3", available_capacity=20)
    leave(stable, first)
    register(stable, second, third)

    Student.objects.filter(pk=roster_changed.pk).update(program="DS")
    leave(roster_changed, first)
    register(roster_changed, second)
    target_only = student(700005, section="G1")
    register(target_only, third)

    StudentTermSection.objects.filter(source="registration_plan_1448_t1").delete()
    first.program_links.all().delete()
    for_programmes(first, "import", "DS")
    for_programmes(second, "observed", "CY")

    first_meeting.delete()
    TermSectionMeeting.objects.create(
        term_section=first, day="THU", start_time="09:00", end_time="10:00", room="R9", **slot_a
    )
    second_meeting.building = "New"
    second_meeting.save(update_fields=["building"])
    no_longer_scheduled.meetings.all().delete()
    no_longer_scheduled.registered_count = 9
    no_longer_scheduled.save(update_fields=["registered_count"])
    section(term, "AI 197", "A", source_tag="other")  # Nobody is in it: it does not travel.
    removed_orphan.delete()  # A section that is missing here is never one to delete there.
    scenario_section.course_name = "Changed scenario data"
    scenario_section.save(update_fields=["course_name"])

    target = frozen(tmp_path / "target.sqlite3")
    target_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    said = _export(term, baseline, target, tmp_path / "delta-one.json")
    _export(term, baseline, target, tmp_path / "delta-two.json")

    payload = (tmp_path / "delta-one.json").read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    assert payload == (tmp_path / "delta-two.json").read_bytes()
    assert (tmp_path / "delta-one.json.sha256").read_text(encoding="ascii") == f"{digest}\n"
    assert hashlib.sha256(baseline.read_bytes()).hexdigest() == baseline_hash
    assert hashlib.sha256(target.read_bytes()).hexdigest() == target_hash
    artifact = json.loads(payload)
    assert artifact["schema_version"] == "academic_timetable_delta.v3"
    assert (artifact["scope"]["academic_year"], artifact["scope"]["term"]) == term
    assert artifact["scope"]["source"] == "scraper_timetable"
    assert artifact["scope"]["untouched_students"] == "preserve"
    assert artifact["base"]["baseline"]["sha256"] == baseline_hash
    assert artifact["sections"]["removals"] == []
    assert artifact["metadata"]["data_classification"] == "restricted_student_timetable"
    assert artifact["metadata"]["contains_student_identifiers"] is True

    touched = artifact["student_term_sections"]["touched_students"]
    assert touched == [
        {
            "student_id": stable.student_id,
            "expected_program": "AI",
            "expected_section": "G1",
            "expected_status": "active",
            "base_sections": [{"course_code": "AI", "course_number": "101", "section": "A"}],
            "target_sections": [
                {"course_code": "AI", "course_number": "102", "section": "A"},
                {"course_code": "AI", "course_number": "103", "section": "A"},
            ],
        }
    ]
    artifact_text = payload.decode("utf-8")
    # Whole values: the digits alone are in a digest now and then, by chance.
    assert f":{stable.student_id}," in artifact_text
    assert f":{roster_changed.student_id}," not in artifact_text
    assert f":{target_only.student_id}," not in artifact_text
    for forbidden in (
        "Must not be exported",
        "source_file",
        "created_at",
        "updated_at",
        "scenario_id",
        "AI998",
        '"998"',
        '"777"',
        "R77",
    ):
        assert forbidden not in artifact_text

    slot = {
        "course_code": "AI",
        "course_number": "102",
        "section": "A",
        "day": "MON",
        "start_time": "10:00",
        "end_time": "11:00",
        **slot_b,
    }
    assert artifact["meetings"]["updates"] == [
        {"before": {**slot, "building": "Old"}, "after": {**slot, "building": "New"}}
    ]
    upserts = {row["course_number"]: row for row in artifact["sections"]["upserts"]}
    assert upserts.keys() == {"101", "102", "103", "104"}
    assert upserts["104"]["meeting_mode"] == "preserve"
    assert upserts["104"]["meetings_complete"] is False
    assert upserts["104"]["meetings"] == []
    assert not any(row["course_number"] == "104" for row in artifact["meetings"]["removals"])
    assert upserts["101"]["programs"] == [{"program_code": "AI", "assignment_source": "import"}]

    assert said[: said.index(f"SHA-256 sidecar: {tmp_path / 'delta-one.json.sha256'}")] == [
        f"Term {term}: the registrations of 1 student(s) change.",
        "  Registrations: 2 added, 1 removed.",
        "  Students left with none: 0.",
        "  Sections: 1 created, 3 changed.",
        "  Meetings (a time in a room): 2 added, 1 changed, 1 removed.",
        "Programmes:",
        "  1 section(s) keep the programmes they have online; the local copy has others.",
        "Left as it is online:",
        "  1 student(s) are not on production's list. Send the student records first.",
        "  1 student(s) have another programme online. Send the student records first.",
        "  2 registration(s) of these students are not added.",
        "  1 registration(s) of these students are not removed.",
        "  1 registration(s) differ and were not scraped (an expected plan, an entry by hand).",
        "  1 section(s) have a time online and none in the local copy: it stays.",
        "  1 section(s) of the local copy are not online, and nobody in the file is registered in "
        "them: the college's page brings them.",
        "  1 section(s) online are not in the local copy.",
        f"1 of the 6 student(s) in the local copy have no registration of term {term} there: they "
        "have none, or their page of this term was not read.",
        f"Exported the timetable delta of term {term} to {tmp_path / 'delta-one.json'} "
        f"(sha256={digest}).",
    ]
    assert "holds student numbers: keep it out of Git" in said[-1]


# ---------------------------------------------------------------- nobody loses a week by accident


@pytest.mark.parametrize(("state", "term"), [("A", FIRST), ("B", SECOND), ("C", SECOND)])
def test_a_file_that_empties_weeks_is_written_only_for_the_number_it_says(tmp_path, state, term):
    in_state(state)
    at = section(term, "AI 101", "M1", "SUN 09:00 10:00")
    emptied, also, elsewhere, stays = (student(number) for number in range(700001, 700005))
    for one in (emptied, also, elsewhere, stays):
        register(one, at)
    baseline = _baseline(term, tmp_path / "baseline.json")
    leave(emptied, at)
    leave(also, at)
    # This one cannot travel, so the file takes nothing away from them.
    leave(elsewhere, at)
    Student.objects.filter(pk=elsewhere.pk).update(program="DS")
    target = frozen(tmp_path / "target.sqlite3")
    asked = term, baseline, target, tmp_path / "delta.json"

    said = StringIO()
    with pytest.raises(CommandError) as refused:
        call_command(
            "export_timetable_delta",
            year=term.year,
            term=term.term,
            baseline=str(baseline),
            target=str(target),
            output=str(asked[-1]),
            stdout=said,
        )
    assert f"2 student(s) have registrations of term {term} online and none in the local copy" in (
        str(refused.value)
    )
    for meaning in (
        "dropped everything",
        "their page of this term was not read",
        "data/failed_scrapes.csv",
        "run this again with --left-with-none 2.",
    ):
        assert meaning in str(refused.value)
    assert "  Students left with none: 2." in said.getvalue().splitlines(), "said before it stops"
    for wrong in (1, 3):
        _refused("--left-with-none 2", *asked, left_with_none=wrong)
    assert not asked[-1].exists()

    _export(*asked, left_with_none=2)
    operations = json.loads(asked[-1].read_bytes())["expected_operations"]
    assert operations["students_left_with_none"] == 2
    assert operations["student_term_sections_removed"] == 2


def test_the_number_is_not_kept_for_a_file_that_empties_nobody(tmp_path):
    baseline, target = _one_student_to_send(tmp_path)
    asked = SECOND, baseline, target, tmp_path / "delta.json"
    _refused("leaves nobody with none", *asked, left_with_none=1)
    _export(*asked)


@pytest.mark.parametrize(("state", "term"), [("A", FIRST), ("B", SECOND), ("C", SECOND)])
def test_the_same_on_both_sides_is_nothing_to_publish(tmp_path, state, term):
    """The page of the college is read into each site by itself: that alone sends nothing."""
    in_state(state)
    page = {"source_tag": "college_page", "available_capacity": 30, "registered_count": 5}
    at = section(term, "AI 101", "M1", "SUN 09:00 10:00", **page)
    section(term, "AI 102", "M1", **page)
    for_programmes(at, "import", "AI", "DS")
    register(student(700001), at)
    baseline = _baseline(term, tmp_path / "baseline.json")
    # Only which of the two imports made the row first is not the same.
    TermSection.objects.update(source_tag="scraper_timetable")
    if state != "A":
        register(student(700002), in_term(at, *(FIRST if term == SECOND else SECOND)))
    target = frozen(tmp_path / "target.sqlite3")
    _refused(f"Nothing to publish.*{term}", term, baseline, target, tmp_path / "delta.json")
    assert not (tmp_path / "delta.json").exists()


# ---------------------------------------------------------------- who is left out, and why


#: Two readings of the portal, both before the baseline of ``file_for`` was written. SQLite
#: writes the first without a fraction of a second.
EARLIER = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 20, 21, 30, 5, 120000, tzinfo=UTC)


def _change(**fields: object) -> Callable[[Student], object]:
    return lambda one: Student.objects.filter(pk=one.pk).update(**fields)


@pytest.mark.parametrize(
    ("reason", "online", "local"),
    [
        ("students_not_online", lambda one: one.delete(), None),
        ("students_not_in_the_copy", None, lambda one: one.delete()),
        ("students_without_programme", _change(program=""), _change(program="")),
        ("students_programme_differs", None, _change(program="DS")),
        ("students_side_differs", None, _change(section="F")),
        ("students_status_differs", None, _change(status="graduated")),
        (
            "students_read_later_online",
            _change(portal_read_at=EARLIER),
            _change(portal_read_at=None),
        ),
    ],
)
def test_who_differs_on_the_two_sides_stays_as_they_are_online(tmp_path, reason, online, local):
    """State B. Their record travels first, or nobody would know whose week this is. Until then
    a section that only they are in stays here too."""
    in_state("B")
    old, new = section(SECOND, "AI 101", "M1"), section(SECOND, "AI 102", "M1")
    one, mate = student(700001), student(700002)
    register(one, old)
    register(mate, old)
    changed = Student(student_id=one.student_id)
    if online:
        online(changed)

    def local_copy() -> None:
        if reason == "students_not_online":
            student(700001)
        if local:
            local(Student(student_id=one.student_id))
        for who in (one, mate):
            leave(who, old)
            register(who, new)
        register(one, section(SECOND, "AI 103", "M1"))

    file = file_for(tmp_path, SECOND, local_copy)
    touched = file.document["student_term_sections"]["touched_students"]
    assert [row["student_id"] for row in touched] == [mate.student_id]
    assert file.document["sections"]["upserts"] == []
    assert {name: n for name, n in file.document["metadata"]["left_out"].items() if n} == {
        reason: 1,
        "registrations_not_added": 2,
        "registrations_not_removed": 1,
        "sections_not_online": 1,
    }
    assert reason in LEFT_OUT
    before = rows_of(SECOND)["links"]
    file.apply()
    theirs = [row for row in rows_of(SECOND)["links"] if row["student_id"] == one.student_id]
    assert theirs == [row for row in before if row["student_id"] == one.student_id]


@pytest.mark.parametrize(
    ("online", "here", "travels"),
    [
        (None, None, True),
        (None, EARLIER, True),
        (EARLIER, EARLIER, True),
        (EARLIER, LATER, True),
        (LATER, EARLIER, False),
        (EARLIER, None, False),
    ],
)
def test_the_later_reading_of_a_student_stays(tmp_path, online, here, travels):
    """State B. The live site reads students from the portal too: what it has is then the newer."""
    in_state("B")
    old, new = section(SECOND, "AI 101", "M1"), section(SECOND, "AI 102", "M1")
    one = student(700001)
    Student.objects.update(portal_read_at=online)
    register(one, old)

    def local_copy() -> None:
        Student.objects.update(portal_read_at=here)
        leave(one, old)
        register(one, new)

    document = file_for(tmp_path, SECOND, local_copy).document
    assert document["expected_operations"]["students_replaced"] == (1 if travels else 0)
    assert document["metadata"]["left_out"]["students_read_later_online"] == (0 if travels else 1)


@pytest.mark.parametrize(
    ("online", "here", "travels"),
    [
        ((None, None), (None, None), True),
        ((EARLIER, None), (LATER, None), True),
        # Whoever of them was read last says when the class is.
        ((LATER, EARLIER), (EARLIER, LATER), True),
        ((EARLIER, LATER), (EARLIER, EARLIER), False),
        ((None, EARLIER), (None, None), False),
    ],
)
def test_a_class_has_the_time_of_its_latest_reading(tmp_path, online, here, travels):
    """State B. Nobody changes sections; the class is at another time here than online."""
    in_state("B")
    at = section(SECOND, "AI 101", "M1", "SUN 09:00 10:00")
    both = student(700001), student(700002)

    def read(*times: datetime | None) -> None:
        for one, when in zip(both, times, strict=True):
            Student.objects.filter(pk=one.pk).update(portal_read_at=when)

    read(*online)
    register(both[0], at)
    register(both[1], at)
    # A student of another class, read last of all, says nothing about this one.
    register(student(700003), section(SECOND, "AI 102", "M1"))
    Student.objects.filter(pk=700003).update(portal_read_at=LATER + timedelta(days=1))

    def local_copy() -> None:
        read(*here)
        at.meetings.update(start_time="11:00", end_time="12:00")

    file = file_for(tmp_path, SECOND, local_copy)
    left = file.document["metadata"]["left_out"]["sections_read_later_online"]
    assert (len(file.document["sections"]["upserts"]), left) == ((1, 0) if travels else (0, 1))
    if travels:
        file.apply()
    assert at.meetings.get().start_time == ("11:00" if travels else "09:00")


def test_a_new_class_travels_whoever_was_read_later(tmp_path):
    """State B. It is not online, so nothing there is newer than it."""
    in_state("B")
    one, mate = student(700001), student(700002)
    register(one, section(SECOND, "AI 101", "M1", "SUN 09:00 10:00"))
    Student.objects.filter(pk=mate.pk).update(portal_read_at=LATER)

    def local_copy() -> None:
        Student.objects.filter(pk=mate.pk).update(portal_read_at=EARLIER)
        new = section(SECOND, "AI 102", "M1", "MON 09:00 10:00")
        register(one, new)
        register(mate, new)

    file = file_for(tmp_path, SECOND, local_copy)
    touched = file.document["student_term_sections"]["touched_students"]
    assert [row["student_id"] for row in touched] == [one.student_id]
    file.apply()
    assert TermSection.objects.get(course_key="AI102").meetings.get().day == "MON"


def test_a_time_is_the_same_text_from_either_database():
    """They are compared as text."""
    assert timetable_delta.read_at(None) == timetable_delta.read_at("") == ""
    for same in (
        "2026-12-03 08:00:00",
        "2026-12-03 08:00:00.000000",
        "2026-12-03T08:00:00Z",
        "2026-12-03T11:00:00+03:00",
        EARLIER,
    ):
        assert timetable_delta.read_at(same) == "2026-12-03T08:00:00.000000+00:00"
    assert timetable_delta.read_at(EARLIER) < timetable_delta.read_at(LATER)
    with pytest.raises(timetable_delta.TimetableDeltaError, match="'yesterday' is no time"):
        timetable_delta.read_at("yesterday")


# ---------------------------------------------------------------- what the export refuses to read or write


def test_the_baseline_is_of_the_term_that_was_asked_for(tmp_path):
    baseline, target = _one_student_to_send(tmp_path)
    said = "The baseline is of 1448/2, and this file is to be of 1448/1"
    _refused(said, FIRST, baseline, target, tmp_path / "delta.json")


def test_both_sides_have_the_same_core_migrations(tmp_path):
    baseline, target = _one_student_to_send(tmp_path)
    document = json.loads(baseline.read_bytes())
    document["migrations"]["applied_count"] += 1
    write(baseline, document)
    _refused("different core migrations", SECOND, baseline, target, tmp_path / "delta.json")


def test_export_rejects_live_or_non_frozen_inputs_and_existing_output(tmp_path, monkeypatch):
    baseline, target = _one_student_to_send(tmp_path)
    output = tmp_path / "delta.json"
    _export(SECOND, baseline, target, output)
    _refused("already exists", SECOND, baseline, target, output)

    data_bearing = Path(f"{target}-wal")
    data_bearing.write_bytes(b"not-empty")
    _refused("data-bearing WAL", SECOND, baseline, target, tmp_path / "unsafe.json")
    data_bearing.unlink()

    def changed_meanwhile(*args) -> dict:
        os.utime(target, (0, 0))
        return read(*args)

    with monkeypatch.context() as patch:
        read = timetable_delta._capture_state
        patch.setattr(timetable_delta, "_capture_state", changed_meanwhile)
        _refused("while it was being read", SECOND, baseline, target, tmp_path / "torn.json")

    monkeypatch.setattr(delta_files, "configured_live_sqlite_path", lambda: target)
    _refused("not the live local database", SECOND, baseline, target, tmp_path / "live.json")


def test_force_cannot_overwrite_sources_sidecar_collision_or_live_database(tmp_path, monkeypatch):
    baseline, target = _one_student_to_send(tmp_path)
    before = baseline.read_bytes(), target.read_bytes()
    for output in (baseline, target):
        _refused("must not overwrite", SECOND, baseline, target, output, force=True)
    assert (baseline.read_bytes(), target.read_bytes()) == before

    output = tmp_path / "sidecar-collision.json"
    sidecar_target = target.rename(tmp_path / "sidecar-collision.json.sha256")
    _refused("must not overwrite", SECOND, baseline, sidecar_target, output, force=True)
    assert sidecar_target.read_bytes() == before[1]

    live_path = tmp_path / "future-live.sqlite3"
    monkeypatch.setattr(delta_files, "configured_live_sqlite_path", lambda: live_path)
    _refused("must not overwrite", SECOND, baseline, sidecar_target, live_path, force=True)
    assert not live_path.exists()


def test_artifact_is_not_published_when_sidecar_replace_fails(tmp_path, monkeypatch):
    output = tmp_path / "delta.json"
    sidecar = tmp_path / "delta.json.sha256"
    output.write_bytes(b"old artifact")
    sidecar.write_bytes(b"old digest")
    real_replace = delta_files.os.replace

    def fail_sidecar_replace(source, destination):
        if Path(destination) == sidecar:
            raise OSError("forced sidecar publication failure")
        return real_replace(source, destination)

    monkeypatch.setattr(delta_files.os, "replace", fail_sidecar_replace)
    with pytest.raises(OSError, match="forced sidecar publication failure"):
        delta_files.write_file_with_sidecar(
            output, b"new artifact", "new digest", force=True, label="timetable delta"
        )

    assert output.read_bytes() == b"old artifact"
    assert sidecar.read_bytes() == b"old digest"


def test_state_hash_is_backend_neutral_and_row_order_independent():
    at = {
        "course_code": "AI",
        "course_number": "301",
        "section": "A",
        "source_tag": "test",
        "course_name": "State",
        "available_capacity": None,
        "registered_count": 1,
    }
    meeting_one = {
        "course_code": "AI",
        "course_number": "301",
        "section": "A",
        "day": "SUN",
        "start_time": "09:00",
        "end_time": "10:00",
        "building": "",
        "floor_wing": "",
        "room": "R1",
        "instructor": "",
    }
    meeting_two = {**meeting_one, "day": "MON"}
    first = canonical_state_document(
        SECOND,
        sections=[at],
        programs=[],
        meetings=[meeting_one, meeting_two],
        student_term_sections=[],
    )
    second = canonical_state_document(
        SECOND,
        sections=[dict(reversed(list(at.items())))],
        programs=[],
        meetings=[meeting_two, meeting_one],
        student_term_sections=[],
    )
    assert state_sha256(first) == state_sha256(second)
    assert state_sha256(first) != state_sha256({**first, "term": "1"})
