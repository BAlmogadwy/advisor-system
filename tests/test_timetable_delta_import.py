# mypy: disable-error-code="no-untyped-def,index"

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from core.models import (
    DeliveryBoard,
    SectionInstructor,
    SectionPlacement,
    Student,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
    TimetableScenario,
)
from core.services import db_admin_ops
from core.services import timetable_delta_import as importer
from core.services.real_sections import Term
from core.services.student_timetable_ingest import ingest_student_timetable_html
from core.services.timetable_delta import section_key_dict
from tests.section_terms import in_term
from tests.test_college_page import bare, head, page, plan, read
from tests.test_college_page import section as row
from tests.test_student_timetable_ingest import _HTML as STUDENT_PAGE
from tests.timetable_sites import (
    FIRST,
    SECOND,
    WRITTEN_AT,
    File,
    file_for,
    for_programmes,
    in_state,
    leave,
    meet,
    register,
    rows_of,
    section,
    student,
    write,
)

pytestmark = pytest.mark.django_db

#: The state of the site and the term of the file. In B and C the other term has the same classes
#: with the same labels, and the same students in them.
in_every_state = pytest.mark.parametrize(
    "delta_world",
    [("A", FIRST), ("B", FIRST), ("B", SECOND), ("C", SECOND)],
    indirect=True,
    ids=lambda one: f"{one[0]}-{one[1].term}",
)
beside_another_term = pytest.mark.parametrize(
    "delta_world",
    [("B", FIRST), ("B", SECOND), ("C", SECOND)],
    indirect=True,
    ids=lambda one: f"{one[0]}-{one[1].term}",
)

_NEXT = {"academic_year": SECOND.year, "term": SECOND.term}

#: What the file of ``delta_world`` does: AI101 M1 at another time, AI102 M2 created, and one
#: student who changes DS201 F1 for it.
OPERATIONS = {
    "sections_created": 1,
    "sections_updated": 1,
    "section_upserts": 2,
    "programs_added": 0,
    "programs_updated": 0,
    "meetings_added": 2,
    "meetings_updated": 0,
    "meetings_removed": 1,
    "students_replaced": 1,
    "students_left_with_none": 0,
    "student_term_sections_added": 1,
    "student_term_sections_removed": 1,
}


@dataclass(frozen=True)
class World:
    file: File
    term: Term
    other: Term
    section_a: TermSection
    section_c: TermSection
    meeting_a: TermSectionMeeting


@pytest.fixture
def delta_world(request, tmp_path) -> World:
    state, term = getattr(request, "param", ("A", FIRST))
    in_state(state)
    moving, staying = student(1001), student(1002, "DS", "F")
    section_a = section(term, "AI 101", "M1", "MON 09:00 10:00 101")
    section_c = section(term, "DS 201", "F1", "TUE 10:00 11:00 202")
    for_programmes(section_a, "observed", "AI")
    for_programmes(section_c, "observed", "AI", "DS")
    register(moving, section_a, section_c)
    register(staying, section_c)
    register(moving, section_c, source="registration_plan_1448_t1")
    other = SECOND if term == FIRST else FIRST
    if state != "A":
        section(other, "AI 102", "M2", "SUN 08:00 09:00 1")
        twins = [in_term(one, *other) for one in (section_a, section_c)]
        register(moving, *twins)
        register(staying, twins[1])
        register(student(1004), twins[0])  # in the other term alone

    def local_copy() -> None:
        section_a.meetings.update(start_time="11:00", end_time="12:00")
        section_b = section(
            term, "AI 102", "M2", "WED 13:00 14:00 303", available_capacity=20, registered_count=1
        )
        leave(moving, section_c)
        register(moving, section_b)

    return World(
        file=file_for(tmp_path, term, local_copy),
        term=term,
        other=other,
        section_a=section_a,
        section_c=section_c,
        meeting_a=section_a.meetings.get(),
    )


def _tampered(world: World, change: Callable[[dict], object]) -> File:
    document = copy.deepcopy(world.file.document)
    change(document)
    return File(write(world.file.path.with_name("tampered.json"), document), document)


def _scraped(student_id: int, term: Term) -> set[tuple[str, str]]:
    """The course and label of each section that the registrar has the student in."""
    links = StudentTermSection.objects.filter(
        student_id=student_id,
        academic_year=term.year,
        term=term.term,
        source="scraper_timetable",
        term_section__scenario=None,
        term_section__academic_year=term.year,
        term_section__term=term.term,
    )
    return set(links.values_list("term_section__course_key", "term_section__section"))


def _neither(term: Term) -> str:
    """The refusal of a term that changed, the same whatever the file does. What is not as the file
    wants it is in its cause: before the file is applied that is the file's own work."""
    said = (
        f"Term {term} is neither as the baseline has it nor as this file wants it: something of it "
        "changed here after the baseline was written. Export a new baseline and make the file again."
    )
    return f"^{re.escape(said)}$"


# ---------------------------------------------------------------- the file on its way, in each state


@in_every_state
def test_dry_run_is_read_only(delta_world):
    before = rows_of(FIRST), rows_of(SECOND)
    summary = delta_world.file.dry_run()
    assert summary["mode"] == "dry_run"
    assert summary["operations"] == OPERATIONS
    assert summary["scope"] == {
        "academic_year": delta_world.term.year,
        "term": delta_world.term.term,
        "source": "scraper_timetable",
    }
    assert (rows_of(FIRST), rows_of(SECOND)) == before


@in_every_state
def test_apply_replaces_only_touched_registrar_snapshot(delta_world):
    other_term = rows_of(delta_world.other)
    summary = delta_world.file.apply()
    assert summary["mode"] == "applied"
    assert summary["internal_postcondition_zero_pending_operations"] is True
    assert _scraped(1001, delta_world.term) == {("AI101", "M1"), ("AI102", "M2")}
    assert _scraped(1002, delta_world.term) == {("DS201", "F1")}
    assert not TermSectionMeeting.objects.filter(id=delta_world.meeting_a.id).exists()
    assert StudentTermSection.objects.filter(
        student_id=1001,
        source="registration_plan_1448_t1",
        term_section=delta_world.section_c,
    ).exists()
    observed_c = set(
        TermSectionProgram.objects.filter(
            term_section=delta_world.section_c, assignment_source="observed"
        ).values_list("program", flat=True)
    )
    assert observed_c == {"AI", "DS"}, "registration-plan rows still support AI ownership"
    assert rows_of(delta_world.other) == other_term


@beside_another_term
def test_a_new_section_is_of_the_files_term_beside_the_same_label_of_the_other(delta_world):
    there = TermSection.objects.get(course_key="AI102", section="M2")
    delta_world.file.apply()
    new = TermSection.objects.exclude(pk=there.pk).get(course_key="AI102", section="M2")
    assert (new.academic_year, new.term) == delta_world.term
    assert (there.academic_year, there.term) == delta_world.other
    assert new.student_sections.get().term == delta_world.term.term


@beside_another_term
def test_the_other_term_may_change_while_the_file_is_on_its_way(delta_world):
    theirs = TermSection.objects.filter(term=delta_world.other.term)
    renamed, gone = theirs.get(course_key="AI101"), theirs.get(course_key="DS201")
    renamed.course_name = "Another name"
    renamed.save(update_fields=["course_name"])
    meet(renamed, "THU 15:00 16:00 9")
    for_programmes(renamed, "import", "CS")
    gone.delete()
    register(student(1003), section(delta_world.other, "CS 111", "M3", "SUN 10:00 11:00"))
    Student.objects.filter(student_id=1004).update(program="CS")
    other_term = rows_of(delta_world.other)

    assert delta_world.file.dry_run()["operations"] == OPERATIONS
    delta_world.file.apply()

    assert _scraped(1001, delta_world.term) == {("AI101", "M1"), ("AI102", "M2")}
    assert rows_of(delta_world.other) == other_term


@in_every_state
@pytest.mark.parametrize("what", ["a name", "a time", "a programme", "a registration"])
def test_a_change_of_the_files_own_term_in_between_is_refused(delta_world, what):
    """Even one of a section that the file has nothing to do with."""
    {
        "a name": lambda: TermSection.objects.filter(pk=delta_world.section_c.pk).update(
            course_name="concurrent edit"
        ),
        "a time": lambda: meet(delta_world.section_c, "THU 15:00 16:00"),
        "a programme": lambda: for_programmes(delta_world.section_c, "import", "CS"),
        "a registration": lambda: register(student(1003), delta_world.section_c),
    }[what]()
    before = rows_of(FIRST), rows_of(SECOND)
    with pytest.raises(importer.TimetableDeltaError, match=_neither(delta_world.term)):
        delta_world.file.dry_run()
    with pytest.raises(importer.TimetableDeltaError, match=_neither(delta_world.term)):
        importer.import_timetable_delta_artifact(delta_world.file.path, apply=True)
    assert (rows_of(FIRST), rows_of(SECOND)) == before


@pytest.mark.parametrize("who", [1001, 1002, 1003], ids=["in the file", "in the term", "neither"])
def test_a_reading_here_after_the_baseline_is_refused(delta_world, who):
    """It may have changed nothing, and then only its time tells that the file is the older."""
    student(1003)
    written = datetime.fromisoformat(WRITTEN_AT)
    read = Student.objects.filter(student_id=who)
    read.update(portal_read_at=written)
    pins = delta_world.file.dry_run()
    assert pins["operations"] == OPERATIONS, "before the baseline was written, or just then"

    read.update(portal_read_at=written + timedelta(microseconds=1))
    before = rows_of(FIRST)
    said = r"^1 student\(s\) were read from the portal here after the baseline was written\."
    for how in (
        {},
        {
            "apply": True,
            "expected_artifact_sha256": pins["artifact_sha256"],
            "expected_base_state_sha256": pins["base_state_sha256"],
            "expected_operations": pins["operations"],
        },
    ):
        with pytest.raises(importer.TimetableDeltaError, match=said):
            importer.import_timetable_delta_artifact(delta_world.file.path, **how)
    assert rows_of(FIRST) == before


def test_a_reading_here_after_the_file_was_applied_changes_nothing(delta_world):
    delta_world.file.apply()
    Student.objects.update(portal_read_at=datetime(2030, 1, 1, tzinfo=UTC))
    assert delta_world.file.dry_run()["mode"] == "already_applied"


def test_a_section_can_change_that_one_student_joins_and_another_leaves(tmp_path):
    """State B. It is used in the end, whoever comes last in the file."""
    in_state("B")
    joins, leaves = student(1001), student(1002)
    at = section(SECOND, "AI 101", "M1", "MON 09:00 10:00")
    register(leaves, at)

    def local_copy() -> None:
        at.meetings.update(room="R1")
        register(joins, at)
        leave(leaves, at)

    file_for(tmp_path, SECOND, local_copy).apply()
    assert at.meetings.get().room == "R1"
    assert _scraped(1001, SECOND) == {("AI101", "M1")}
    assert _scraped(1002, SECOND) == set()


def test_a_registration_that_leads_out_of_its_term_is_nobodys(tmp_path):
    """State B. It names 1448/2, and leads to a section of 1448/1 or of a department's draft."""
    in_state("B")
    who, other = student(1001), student(1002)
    old = section(FIRST, "AI 101", "M1", "MON 09:00 10:00")
    new = section(SECOND, "AI 101", "M1", "TUE 09:00 10:00")
    scenario = TimetableScenario.objects.create(name="draft", **_NEXT)
    draft = section(Term("", ""), "AI 101", "M1", scenario=scenario)

    def stray(one: Student, at: TermSection, source: str) -> None:
        StudentTermSection.objects.create(
            student_id=one.student_id, term_section=at, source=source, **_NEXT
        )

    stray(who, old, "planner")
    stray(who, old, "scraper_timetable")
    stray(who, draft, "scraper_timetable")
    file = file_for(tmp_path, SECOND, lambda: register(who, new))
    assert file.document["base"]["counts"]["student_term_sections"] == 0
    stray(other, old, "planner")  # and one more while the file is on its way

    file.apply()

    assert file.dry_run()["mode"] == "already_applied"
    assert _scraped(1001, SECOND) == {("AI101", "M1")}
    assert StudentTermSection.objects.filter(term_section=new).count() == 1
    assert StudentTermSection.objects.filter(term_section__in=[old, draft], **_NEXT).count() == 4


def test_a_term_that_is_over_takes_no_file(tmp_path):
    in_state("B")
    who, at = student(1001), section(FIRST, "AI 101", "M1", "MON 09:00 10:00")
    file = file_for(tmp_path, FIRST, lambda: register(who, at))
    assert file.dry_run()["operations"]["students_replaced"] == 1

    in_state("C")
    with pytest.raises(
        importer.TimetableDeltaError,
        match="This file is of 1448/1. Only 1448/2, which is running here, and 1449/1",
    ):
        file.dry_run()
    in_state("B")
    file.apply()
    in_state("C")
    with pytest.raises(importer.TimetableDeltaError, match="This file is of 1448/1"):
        file.dry_run()
    assert _scraped(1001, FIRST) == {("AI101", "M1")}


# ---------------------------------------------------------------- what a section takes from the file


@pytest.mark.parametrize(
    ("online", "local", "in_the_end", "counted"),
    [
        ({}, {"AI": "import", "DS": "import"}, {"AI": "import", "DS": "import"}, "without"),
        (
            {"AI": "observed", "CS": "observed"},
            {"AI": "import", "DS": "import"},
            {"AI": "import", "CS": "observed", "DS": "import"},
            "without",
        ),
        ({"CS": "import"}, {"AI": "import"}, {"CS": "import", "AI": "observed"}, "keep"),
        ({"CS": "manual"}, {"AI": "import"}, {"CS": "manual", "AI": "observed"}, "keep"),
        ({"CS": "import"}, {"CS": "import"}, {"CS": "import", "AI": "observed"}, ""),
        ({}, {"AI": "manual"}, {"AI": "observed"}, ""),
    ],
)
def test_a_section_takes_the_local_programmes_where_the_live_site_has_none_of_its_own(
    tmp_path, online, local, in_the_end, counted
):
    """State B: the page of 1448/2 has been read into one site, or into both, or by hand."""
    in_state("B")
    who, mate = student(1001, "AI"), student(1002, "CS")
    at = section(SECOND, "AI 101", "M1", "MON 09:00 10:00")
    register(mate, at)
    for programme, source in online.items():
        for_programmes(at, source, programme)

    def local_copy() -> None:
        at.program_links.all().delete()
        for programme, source in local.items():
            for_programmes(at, source, programme)
        register(who, at)

    file = file_for(tmp_path, SECOND, local_copy)
    file.apply()

    has = dict(at.program_links.values_list("program", "assignment_source"))
    assert has == ({"CS": "observed"} | in_the_end)
    assert file.document["metadata"]["programmes"] == {
        "new_sections_take": 0,
        "sections_without_take": int(counted == "without"),
        "sections_keep_theirs": int(counted == "keep"),
    }


def test_a_new_section_brings_its_programmes_and_its_term(tmp_path):
    """State B: a class that only the local copy knows."""
    in_state("B")
    who = student(1001, "AI")

    def local_copy() -> None:
        at = section(SECOND, "AI 101", "M1", "MON 09:00 10:00")
        for_programmes(at, "import", "AI", "DS")
        for_programmes(at, "observed", "CS")  # of its students there, not a word of anybody
        register(who, at)

    file = file_for(tmp_path, SECOND, local_copy)
    file.apply()

    new = TermSection.objects.get()
    assert (new.academic_year, new.term) == SECOND
    assert dict(new.program_links.values_list("program", "assignment_source")) == {
        "AI": "import",
        "DS": "import",
    }
    assert file.document["metadata"]["programmes"]["new_sections_take"] == 1
    new.program_links.all().delete()
    with pytest.raises(importer.TimetableDeltaError, match=_neither(SECOND)) as refused:
        file.dry_run()
    assert str(refused.value.__cause__) == "The programmes of its sections differ."


def test_a_file_never_says_other_programmes_than_the_live_site_has(tmp_path):
    """State B. What an import or a person gave a section online is not the file's to change."""
    in_state("B")
    at = section(SECOND, "AI 101", "M1", "MON 09:00 10:00")
    for_programmes(at, "import", "DS")

    def local_copy() -> None:
        at.meetings.update(room="R1")
        register(who, at)

    who = student(1001)
    document = file_for(tmp_path, SECOND, local_copy).document
    assert document["sections"]["upserts"][0]["programs"] == [
        {"program_code": "DS", "assignment_source": "import"}
    ]
    document["sections"]["upserts"][0]["programs"][0]["program_code"] = "AI"
    changed = File(write(tmp_path / "changed.json", document), document)
    with pytest.raises(
        importer.TimetableDeltaError, match="1 section.s. of the file have other programmes"
    ):
        changed.dry_run()


def test_what_the_local_copy_does_not_know_of_a_section_stays_as_it_is_online(tmp_path):
    """State B: the page of 1448/2 was read into the live site alone. The scrape made the same
    sections again, without the seats, and two of them without a time."""
    in_state("B")
    who = student(1001)
    page = {"source_tag": "college_page", "available_capacity": 30, "registered_count": 25}
    timed = section(SECOND, "AI 101", "M1", "MON 09:00 10:00", **page)
    untimed = section(SECOND, "AI 102", "M1", "TUE 09:00 10:00", **page)
    renamed = section(SECOND, "AI 103", "M1", "WED 09:00 10:00", **page)

    def local_copy() -> None:
        TermSection.objects.update(
            source_tag="scraper_timetable", available_capacity=None, registered_count=None
        )
        timed.meetings.update(room="R7")
        untimed.meetings.all().delete()
        renamed.meetings.all().delete()
        TermSection.objects.filter(pk=renamed.pk).update(course_name="Another name")
        register(who, timed, untimed, renamed)

    file = file_for(tmp_path, SECOND, local_copy)
    file.apply()

    for one in (timed, untimed, renamed):
        one.refresh_from_db()
        assert {name: getattr(one, name) for name in page} == page
        assert one.meetings.get().start_time == "09:00"
    assert timed.meetings.get().room == "R7", "the room is what the timetable knows better"
    assert renamed.course_name == "Another name"
    assert file.document["metadata"]["left_out"]["sections_without_times"] == 2
    sent = {one["course_number"] for one in file.document["sections"]["upserts"]}
    assert sent == {"101", "103"}, "of the untimed one nothing else differs"


@in_every_state
def test_the_same_on_both_sides_gives_no_operation(delta_world, tmp_path):
    for_programmes(delta_world.section_a, "import", "DS")
    file = file_for(tmp_path, delta_world.term, lambda: None)
    assert set(file.document["expected_operations"].values()) == {0}
    assert set(file.document["metadata"]["programmes"].values()) == {0}


@pytest.mark.parametrize("students_read", [False, True], ids=["the page alone", "and a student"])
def test_the_page_of_the_college_is_read_into_each_site_and_nothing_of_it_travels(
    tmp_path, settings, monkeypatch, students_read
):
    """State B. The page of 1448/2 is online first; here it comes after the students' timetables."""
    in_state("B")
    settings.BASE_DIR = tmp_path
    monkeypatch.setattr(db_admin_ops, "create_backup_snapshot", lambda: {"ok": True})
    for programme in ("AI", "DS"):
        plan(programme, "CS112", "Intro to CS")
    who = student(1001, "AI", "F")
    as_her_timetable = {"number": "112", "sun": "13:00-14:40", "tue": "13:00-14:40", "wed": ""}
    hers, other = row("F13", **as_her_timetable), row("F14", serial="2", **as_her_timetable)
    of_the_term = {"header": head("F", term="الثاني")}
    read(page(hers, other, **of_the_term))
    read(page(hers, bare("F14", number="112"), **of_the_term))

    def local_copy() -> None:
        TermSection.objects.all().delete()
        SectionInstructor.objects.all().delete()
        if students_read:
            html = STUDENT_PAGE.replace("1447", "1448")
            ingest_student_timetable_html(str(who.pk), html, study_plan_codes={"CS112"})
        read(page(hers, other, **of_the_term))

    file = file_for(tmp_path, SECOND, local_copy)
    done = {name: n for name, n in file.document["expected_operations"].items() if n}
    # The page knows no rooms: they and the registration are what her own timetable says.
    in_a_room = {"section_upserts": 1, "sections_updated": 1, "meetings_removed": 2}
    in_a_room |= {"meetings_added": 2, "students_replaced": 1, "student_term_sections_added": 1}
    assert done == (in_a_room if students_read else {})
    file.apply()

    here, closed = TermSection.objects.order_by("section")
    assert set(here.meetings.values_list("room", flat=True)) == {"830" if students_read else ""}
    assert dict(here.program_links.values_list("program", "assignment_source")) == {
        "AI": "import",
        "DS": "import",
    }
    assert (here.closed, closed.closed) == (False, True)
    assert SectionInstructor.objects.count() == 2


def test_new_times_open_a_closed_section_and_times_it_had_do_not(delta_world):
    TermSection.objects.update(closed=True)
    delta_world.file.apply()
    assert TermSection.objects.get(closed=True) == delta_world.section_c
    TermSection.objects.update(closed=True)
    importer._apply_meeting_targets(
        delta_world.file.document, importer._current_section_index(delta_world.term), now="now"
    )
    assert TermSection.objects.filter(closed=True).count() == 3


# ---------------------------------------------------------------- applied, or neither the one nor the other


@in_every_state
def test_repeated_apply_is_recognized_read_only_with_original_pins(delta_world):
    first = delta_world.file.dry_run()
    pins = {
        "apply": True,
        "expected_artifact_sha256": first["artifact_sha256"],
        "expected_base_state_sha256": first["base_state_sha256"],
        "expected_operations": first["operations"],
    }
    importer.import_timetable_delta_artifact(delta_world.file.path, **pins)
    before = rows_of(FIRST), rows_of(SECOND)

    summary = importer.import_timetable_delta_artifact(delta_world.file.path, **pins)

    assert summary["mode"] == "already_applied"
    assert summary["already_applied"] is True
    assert summary["writes_performed"] is False
    assert summary["operations"] == OPERATIONS
    assert set(summary["pending_operations"].values()) == {0}
    assert summary["internal_postcondition_zero_pending_operations"] is True
    assert (rows_of(FIRST), rows_of(SECOND)) == before


def test_repeated_apply_still_requires_original_operator_pins(delta_world):
    delta_world.file.apply()
    with pytest.raises(importer.TimetableDeltaError, match="requires --expect-sha256"):
        importer.import_timetable_delta_artifact(delta_world.file.path, apply=True)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (
            lambda world: TermSection.objects.filter(pk=world.section_a.pk).update(
                course_name="concurrent edit"
            ),
            "1 section.s. of the file differ",
        ),
        (
            lambda world: world.section_a.meetings.update(room="other"),
            "The times of its sections differ",
        ),
        (
            lambda world: leave(Student(student_id=1001), world.section_a),
            "1 student.s. of the file are registered in other sections",
        ),
        (
            lambda world: leave(Student(student_id=1002), world.section_c),
            "A section or a registration outside the file differs",
        ),
        (
            lambda world: TermSectionProgram.objects.filter(term_section=world.section_a).delete(),
            "The observed programmes of its sections are not rebuilt",
        ),
    ],
    ids=["a name", "a time", "a registration", "somebody else's", "a programme"],
)
def test_a_change_after_the_file_was_applied_is_not_mistaken_for_it(delta_world, change, said):
    delta_world.file.apply()
    change(delta_world)
    before = rows_of(FIRST)
    with pytest.raises(importer.TimetableDeltaError, match=_neither(FIRST)) as refused:
        delta_world.file.dry_run()
    assert re.search(said, str(refused.value.__cause__))
    assert rows_of(FIRST) == before


def test_unknown_student_aborts(delta_world):
    Student.objects.filter(student_id=1001).delete()
    with pytest.raises(
        importer.TimetableDeltaError, match="unknown production student"
    ) as captured:
        delta_world.file.dry_run()
    assert "1001" not in str(captured.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [("program", "DS"), ("section", "F"), ("status", "SUSPENDED")],
)
def test_touched_student_roster_drift_aborts(delta_world, field, value):
    Student.objects.filter(student_id=1001).update(**{field: value})
    with pytest.raises(importer.TimetableDeltaError, match="programme/cohort/status"):
        delta_world.file.dry_run()


def test_the_programme_of_anybody_in_the_term_is_part_of_the_base(delta_world):
    """The observed programmes are rebuilt from those of every student, touched or not."""
    Student.objects.filter(student_id=1002).update(program="CS")
    with pytest.raises(importer.TimetableDeltaError, match="another programme .* new baseline"):
        delta_world.file.dry_run()


# ---------------------------------------------------------------- a file that is not what it should be


def test_a_file_of_another_version_is_refused_in_plain_words(delta_world):
    old = _tampered(
        delta_world,
        lambda document: document.update(schema_version="academic_timetable_delta.v1"),
    )
    with pytest.raises(
        importer.TimetableDeltaError,
        match="written by another version of the export.*Export a new baseline and make the file",
    ):
        old.dry_run()


@pytest.mark.parametrize(
    ("scope", "said"),
    [
        ({"term": ""}, "does not say which term"),
        ({"term": "4"}, "does not say which term"),
        ({"term": None}, "does not say which term"),
        ({"academic_year": ""}, "does not say which term"),
        ({"term": 1}, "scope is not the one"),
    ],
)
def test_a_file_that_does_not_say_its_term_is_refused(delta_world, scope, said):
    silent = _tampered(delta_world, lambda document: document["scope"].update(scope))
    with pytest.raises(importer.TimetableDeltaError, match=said):
        silent.dry_run()


@pytest.mark.parametrize("delta_world", [("B", FIRST)], indirect=True)
def test_the_term_of_a_file_cannot_be_exchanged(delta_world):
    """State B: both terms are open, and have the same classes."""
    exchanged = _tampered(delta_world, lambda document: document["scope"].update(term="2"))
    before = rows_of(SECOND)
    with pytest.raises(importer.TimetableDeltaError, match="Term 1448/2 is neither as"):
        exchanged.dry_run()
    assert rows_of(SECOND) == before


def test_section_removal_artifact_is_rejected(delta_world):
    unsafe = _tampered(
        delta_world,
        lambda document: document["sections"].update(
            removals=[section_key_dict(("AI", "101", "M1"))]
        ),
    )
    with pytest.raises(importer.TimetableDeltaError, match="Section removals are forbidden"):
        unsafe.dry_run()


@pytest.mark.parametrize(
    ("key", "said"),
    [
        ({"course_code": "ai"}, "must be canonical"),
        ({"course_code": "A", "course_number": "I101"}, "split section identities collapse"),
    ],
)
def test_normalized_section_collision_is_rejected(delta_world, key, said):
    def add_double(document: dict) -> None:
        upserts = document["sections"]["upserts"]
        double = next(one for one in upserts if one["course_number"] == "101")
        upserts.append({**double, **key})

    with pytest.raises(importer.TimetableDeltaError, match=said):
        _tampered(delta_world, add_double).dry_run()


def test_apply_requires_artifact_and_operation_expectations(delta_world):
    before = rows_of(FIRST)
    said = delta_world.file.dry_run()
    pins = {
        "expected_artifact_sha256": said["artifact_sha256"],
        "expected_base_state_sha256": said["base_state_sha256"],
        "expected_operations": said["operations"],
    }
    for name, wrong, message in (
        ("expected_artifact_sha256", None, "requires --expect-sha256"),
        ("expected_artifact_sha256", "0" * 64, "does not match the file"),
        ("expected_base_state_sha256", None, "requires --expect-base-state-sha256"),
        ("expected_base_state_sha256", "0" * 64, "does not match production"),
        ("expected_operations", None, "one --expect-count for every operation"),
        ("expected_operations", {**OPERATIONS, "meetings_added": 3}, "do not match the locked"),
    ):
        with pytest.raises(importer.TimetableDeltaError, match=message):
            importer.import_timetable_delta_artifact(
                delta_world.file.path, apply=True, **{**pins, name: wrong}
            )
    assert rows_of(FIRST) == before


def test_strict_schema_rejects_ignored_root_and_nested_payloads(delta_world):
    mutations = (
        lambda document: document.__setitem__("payload", {"ignored": True}),
        lambda document: document["sections"]["upserts"][0].__setitem__(
            "updated_at", "local timestamp"
        ),
        lambda document: document["sections"]["upserts"][0]["meetings"][0].__setitem__(
            "source_file", "C:/private/path"
        ),
        lambda document: document["student_term_sections"]["touched_students"][0].__setitem__(
            "name", "private payload"
        ),
        lambda document: document["base"]["baseline"].__setitem__("path", "C:/private/path"),
    )
    for mutate in mutations:
        with pytest.raises(importer.TimetableDeltaError, match="strict artifact schema"):
            _tampered(delta_world, mutate).dry_run()


@pytest.mark.parametrize(
    ("path_parts", "value", "message"),
    [
        (("metadata", "exporter_version"), {}, "metadata.exporter_version"),
        (("metadata", "left_out", "students_not_online"), -1, "non-negative integers"),
        (("scope", "program_assignments"), "all", "scope is not the one"),
        (("target", "database", "size_bytes"), True, "non-negative integer"),
        (("base", "baseline", "sha256"), "", "base.baseline.sha256"),
        (("target", "source_state_sha256"), [], "lowercase SHA-256"),
        (("sections", "upserts", 0, "course_name"), {}, "must be a string"),
        (
            ("sections", "upserts", 0, "meetings", 0, "building"),
            {},
            "must be a string",
        ),
        (
            ("student_term_sections", "touched_students", 0, "expected_status"),
            [],
            "must be a string",
        ),
        (("expected_operations", "students_left_with_none"), 1, "do not match the locked"),
    ],
)
def test_scalar_and_semantic_tampering_is_rejected(delta_world, path_parts, value, message):
    def tamper(document: dict) -> None:
        parent = document
        for part in path_parts[:-1]:
            parent = parent[part]
        parent[path_parts[-1]] = value

    with pytest.raises(importer.TimetableDeltaError, match=message):
        _tampered(delta_world, tamper).dry_run()


def _upsert(document: dict, number: str) -> dict:
    return next(one for one in document["sections"]["upserts"] if one["course_number"] == number)


def _touched(document: dict) -> dict:
    return document["student_term_sections"]["touched_students"][0]


_A, _C = section_key_dict(("AI", "101", "M1")), section_key_dict(("DS", "201", "F1"))
_NEW = section_key_dict(("AI", "102", "M2"))


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda one: one["meetings"].update(additions=[]), "meeting additions do not exactly"),
        (lambda one: one["meetings"].update(removals=[]), "meeting removals do not exactly"),
        (lambda one: one["meetings"]["removals"][0].update(_C), "targets no section upsert"),
        (
            lambda one: one["meetings"]["updates"].append(
                {
                    "before": one["meetings"]["removals"][0],
                    "after": one["meetings"]["additions"][0],
                }
            ),
            "updates cannot change their natural key",
        ),
        (
            lambda one: _upsert(one, "101")["meetings"].append(_upsert(one, "101")["meetings"][0]),
            "duplicate natural key",
        ),
        (lambda one: _upsert(one, "101").update(meeting_mode="some"), "'replace' or 'preserve'"),
        (lambda one: _upsert(one, "101").update(meetings_complete=False), "meetings_complete=true"),
        (
            lambda one: _upsert(one, "101").update(meetings=[], meeting_mode="preserve"),
            "meetings_complete=false",
        ),
        (
            lambda one: _upsert(one, "101").update(
                meetings_complete=False, meeting_mode="preserve"
            ),
            "cannot carry meeting rows",
        ),
        (
            lambda one: _upsert(one, "101")["programs"].append(
                {"program_code": "AI", "assignment_source": "manual"}
            ),
            "only assignment_source='import'",
        ),
        (
            lambda one: _touched(one).update(target_sections=[_A, _NEW, {**_NEW, "section": "M9"}]),
            "references unknown section",
        ),
        (lambda one: _touched(one).update(target_sections=[_C, _NEW]), "must be referenced by"),
        (
            lambda one: _touched(one).update(target_sections=[_A]),
            "require an explicit touched-stud",
        ),
        (
            lambda one: _touched(one).update(target_sections=[_A, _C]),
            "no registrar snapshot change",
        ),
        (lambda one: _touched(one)["target_sections"].append(_A), "duplicate target_sections"),
        (lambda one: _touched(one).update(base_sections=[_C]), "base section set does not match"),
        (
            lambda one: one["student_term_sections"]["touched_students"].append(_touched(one)),
            "touched-student record is duplicated",
        ),
        (
            lambda one: one["metadata"].update(contains_student_identifiers=False),
            "artifact payload",
        ),
        (lambda one: one["target"]["migrations"].update(applied_count=1), "must match exactly"),
        (lambda one: one["expected_operations"].pop("programs_added"), "must contain exactly"),
        (lambda one: one["base"].update(scoped_state_sha256="0" * 64), "scoped-state digest"),
        (lambda one: one["base"]["counts"].update(sections=9), "base-state counts"),
        (lambda one: one["base"]["scoped_counts"].update(sections=9), "scoped counts"),
    ],
)
def test_a_file_whose_parts_do_not_fit_each_other_is_refused(delta_world, change, said):
    before = rows_of(FIRST)
    with pytest.raises(importer.TimetableDeltaError, match=said):
        _tampered(delta_world, change).dry_run()
    assert rows_of(FIRST) == before


@in_every_state
@pytest.mark.parametrize(
    ("not_done", "said"),
    [
        ("", "scoped-state digest"),
        ("_apply_meeting_targets", "pending section-meeting operations"),
        ("_apply_student_targets", "touched-student record"),
        ("reconcile_observed_section_programs", "observed memberships"),
    ],
)
def test_what_does_not_end_as_the_file_wants_it_is_taken_back(
    delta_world, monkeypatch, not_done, said
):
    """A step that does not do its work, or a file that says another end than its own."""
    before = rows_of(FIRST), rows_of(SECOND)
    file = delta_world.file
    if not_done:
        monkeypatch.setattr(importer, not_done, lambda *args, **more: set())
    else:
        file = _tampered(delta_world, lambda one: one["target"].update(state_sha256="0" * 64))
    with pytest.raises(importer.TimetableDeltaError, match=f"Postcondition failed.*{said}"):
        file.apply()
    assert (rows_of(FIRST), rows_of(SECOND)) == before


def test_production_migrations_must_match_both_snapshots(delta_world):
    def drift(document: dict) -> None:
        for side in ("base", "target"):
            document[side]["migrations"]["applied_count"] += 1

    with pytest.raises(importer.TimetableDeltaError, match="Production is on other core migration"):
        _tampered(delta_world, drift).dry_run()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("day", "FRI", "SUN-THU"),
        ("start_time", "9:00", "HH:MM"),
        ("end_time", "08:00", "earlier than"),
    ],
)
def test_meeting_domain_tampering_is_rejected(delta_world, field, value, message):
    def tamper(document: dict) -> None:
        document["sections"]["upserts"][0]["meetings"][0][field] = value

    with pytest.raises(importer.TimetableDeltaError, match=message):
        _tampered(delta_world, tamper).dry_run()


def test_artifact_requires_canonical_encoding_and_size_cap(delta_world, monkeypatch):
    noncanonical = delta_world.file.path.with_name("pretty.json")
    noncanonical.write_text(json.dumps(delta_world.file.document, indent=2), encoding="utf-8")
    with pytest.raises(importer.TimetableDeltaError, match="canonical JSON encoding"):
        importer.import_timetable_delta_artifact(noncanonical)

    monkeypatch.setattr(importer, "_MAX_ARTIFACT_BYTES", 1)
    with pytest.raises(importer.TimetableDeltaError, match="MiB limit"):
        delta_world.file.dry_run()


# ---------------------------------------------------------------- locks and drafts


def test_lock_query_dedupes_students_in_python_and_includes_zero_base_touched_student():
    linked, unlinked = student(9001), student(9099)
    register(linked, section(SECOND, "AI 901", "M1"), section(SECOND, "AI 902", "M2"))
    register(student(9002), section(FIRST, "AI 901", "M1"))
    with CaptureQueriesContext(connection) as captured:
        with transaction.atomic():
            importer._lock_current_timetable_state(SECOND, [unlinked.student_id])
    sql = [query["sql"] for query in captured.captured_queries]
    registration_queries = [query for query in sql if 'FROM "student_term_sections"' in query]
    student_queries = [query for query in sql if 'FROM "students"' in query]
    assert registration_queries
    assert all("DISTINCT" not in query.upper() for query in registration_queries)
    assert student_queries
    assert student_queries[-1].count("9001") == 1
    assert "9099" in student_queries[-1]
    assert "9002" not in student_queries[-1], "nobody of the other term is locked"


def _place(at: TermSection, program: str) -> None:
    """The section on a board of a department's draft, at the time it has."""
    scenario = TimetableScenario.objects.create(name="integrity test", academic_year="1448")
    board = DeliveryBoard.objects.create(scenario=scenario, label=program, program=program)
    slot = at.meetings.values("day", "start_time", "end_time", "room").get()
    SectionPlacement.objects.create(board=board, term_section=at, **slot)


def test_meeting_replacement_cannot_stale_existing_placement(delta_world):
    _place(delta_world.section_a, "AI")
    with pytest.raises(
        importer.TimetableDeltaError, match="invalidate 1 existing section placement"
    ):
        delta_world.file.dry_run()


@pytest.mark.parametrize("brought", [False, True])
def test_a_section_on_a_board_keeps_the_programme_of_the_board(tmp_path, brought):
    """State B. Its only student of AI leaves: it stays one of AI if the file says so."""
    in_state("B")
    leaves, stays = student(1001, "AI"), student(1002, "DS")
    at = section(SECOND, "AI 101", "M1", "MON 09:00 10:00")
    for_programmes(at, "observed", "AI", "DS")
    register(leaves, at)
    register(stays, at)
    _place(at, "AI")

    def local_copy() -> None:
        leave(leaves, at)
        if brought:
            at.program_links.filter(program="AI").update(assignment_source="import")

    file = file_for(tmp_path, SECOND, local_copy)
    if not brought:
        with pytest.raises(importer.TimetableDeltaError, match="ineligible for board programme AI"):
            file.dry_run()
        return
    file.apply()
    assert dict(at.program_links.values_list("program", "assignment_source")) == {
        "AI": "import",
        "DS": "observed",
    }
