"""Who is a regular student, and the reads that use it (owner, 2026-12-15).

* RS1 — regular: takes every timetabled course of their own plan term not yet
  passed; ahead (passed one, or takes one for an elective row now), an extra
  other-term course and plan courses with no section (graduation project,
  elective placeholders) keep a student regular;
  missing one, a failed attempt, no own term or no plan at that term do not;
* RS2 — the profiles carry the flag only under TIMETABLE_REGULAR_FIRST_SEATING,
  which is never the cross-term "visitor" flag;
* RS3 — with the switch on, the quality read reports what the pass did and the
  plan lens seats with it; off, neither asks for it and the payload has no key.
"""

from __future__ import annotations

import pytest

from core.models import (
    Course,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    TermSection,
    TimetableScenario,
)
from core.services import timetable_student_assignment as ssa
from core.services.academic_settings import save_defaults
from core.services.timetable_demand import StudentCourseDemand
from core.services.timetable_regular_students import regular_student_ids
from tests._section_programme_fixture import AI2_IDS, DS_IDS, build_marked_scenario

pytestmark = pytest.mark.django_db


def _scenario(**kwargs):
    return TimetableScenario.objects.create(
        academic_year="1448",
        term="2",
        name=kwargs.get("name", "Regular students"),
        status="draft",
        gender="M",
        programs=["AI2"],
    )


def _sections(scenario, codes):
    for code in codes:
        TermSection.objects.create(
            scenario=scenario,
            source_tag="tw_auto",
            course_key=code,
            course_code=code,
            course_number=code[-3:],
            course_name=code,
            section="S1",
        )


def _plan(program, term, codes):
    for code in codes:
        ProgrammeRequirement.objects.create(program=program, course_code=code, programme_term=term)


def _student(sid, program="AI2"):
    return Student.objects.create(
        student_id=sid,
        registration_no=str(sid),
        name=f"Student {sid}",
        program=program,
        section="M",
        status="active",
    )


def _record(student, code, status):
    course, _ = Course.objects.get_or_create(course_code=code)
    StudentCourse.objects.create(student=student, course=course, status=status)


def _rows(scenario, sid, codes, term=4):
    return [
        StudentCourseDemand(
            scenario_id=scenario.id,
            student_id=sid,
            course_key=f"{code}::{code} name",
            course_code=code,
            primary_term=term,
        )
        for code in codes
    ]


# ── RS1: who is regular ──────────────────────────────────────────────────


def test_rs1_who_is_regular():
    scenario = _scenario()
    # Term 4 of AI2: AI401 and AI402 are timetabled; AI490 (graduation project)
    # and "AI4" (an elective placeholder) have no section. AI201 is term 2.
    _plan("AI2", 4, ["AI401", "AI402", "AI490", "AI4"])
    _plan("AI2", 2, ["AI201"])
    _sections(scenario, ["AI401", "AI402", "AI201", "DS482"])
    cases = {
        1: (["AI401", "AI402"], 4, "AI2"),  # every own-term course: regular
        2: (["AI401"], 4, "AI2"),  # misses AI402: irregular
        3: (["AI401"], 4, "AI2"),  # passed AI402 (ahead): regular
        4: (["AI401", "AI402", "AI201"], 4, "AI2"),  # an extra term-2 course: regular
        5: (["AI401", "AI402", "DS482"], 4, "AI2"),  # a chosen elective too: regular
        6: (["AI401"], 4, "AI2"),  # failed AI402 before: still owes it, irregular
        7: (["AI401", "AI402"], None, "AI2"),  # no own term: irregular
        8: (["AI401", "AI402"], 4, "ZZ"),  # no plan at that term: irregular
        9: (["AI401", "AI402"], 2, "AI2"),  # own term 2, misses AI201: irregular
    }
    rows = []
    programs = {}
    for sid, (codes, term, program) in cases.items():
        student = _student(900000 + sid, program)
        programs[student.student_id] = program
        rows += _rows(scenario, student.student_id, codes, term)
    _record(Student.objects.get(student_id=900003), "AI402", StudentCourse.Status.PASSED)
    _record(Student.objects.get(student_id=900006), "AI402", StudentCourse.Status.FAILED)

    regular = regular_student_ids(scenario.id, rows, programs)

    assert regular == {900001, 900003, 900004, 900005}


def test_rs1b_codes_are_compared_bare_and_normalised():
    scenario = _scenario()
    _plan("AI2", 4, ["ai 401", "AI402"])
    _sections(scenario, ["AI401", "ai402"])
    student = _student(900101)
    rows = [
        StudentCourseDemand(
            scenario_id=scenario.id,
            student_id=student.student_id,
            course_key="AI401::Programming",
            course_code="",
            primary_term=4,
        ),
        *_rows(scenario, student.student_id, ["Ai402"]),
    ]
    assert regular_student_ids(scenario.id, rows, {student.student_id: "AI2"}) == {900101}


def test_rs1c_only_this_scenarios_sections_count():
    scenario = _scenario()
    other = _scenario(name="Another")
    _plan("AI2", 4, ["AI401", "AI402"])
    _sections(scenario, ["AI401"])
    _sections(other, ["AI402"])  # timetabled elsewhere only: not asked here
    student = _student(900201)
    rows = _rows(scenario, student.student_id, ["AI401"])
    assert regular_student_ids(scenario.id, rows, {student.student_id: "AI2"}) == {900201}


def test_rs1d_an_elective_being_taken_now_is_not_missing():
    """EDCT416 is taken for AIFE2 in the running term, so nobody asks for AIFE2 in the next one."""
    save_defaults(1448, 2, 1448, 1)
    scenario = _scenario()
    _plan("AI2", 4, ["AI401", "AI402"])
    for row, kind in (("AIFE2", "Free Elective"), ("AIGSE2", "University Elective")):
        ProgrammeRequirement.objects.create(
            program="AI2", course_code=row, programme_term=4, credit_hours=2, type=kind
        )
    _sections(scenario, ["AI401", "AI402", "AIFE2", "AIGSE2"])
    Course.objects.create(course_code="EDCT416", credit_hours=2)
    lists = {
        900301: ["AI401", "AI402", "AIGSE2"],  # takes EDCT416: regular
        900302: ["AI401", "AI402", "AIGSE2"],  # takes nothing for AIFE2: irregular
        900303: ["AI401", "AIGSE2"],  # takes EDCT416, but AI402 is missing too: irregular
        900304: ["AI401", "AI402"],  # the same with the other elective: irregular
        900305: ["AI401", "AI402", "AIFE2", "AIGSE2"],  # a list made before the rule: regular
    }
    rows = []
    for sid, codes in lists.items():
        student = _student(sid)
        rows += _rows(scenario, sid, codes)
        if sid != 900302:
            _record(student, "EDCT416", StudentCourse.Status.STUDYING)

    assert regular_student_ids(scenario.id, rows, dict.fromkeys(lists, "AI2")) == {900301, 900305}


# ── RS2-RS3: the reads ───────────────────────────────────────────────────


def _marked_scenario_with_plans():
    """The marked board (AI236 S1/S2, IS124 S1; six AI2 and six DS students who
    want both), with plans: AI2's term 2 is AI236 + IS124 (all regular); DS's
    also has DS299, timetabled but asked by nobody (all irregular)."""
    scenario, board, placements = build_marked_scenario(mark="AI2")
    _plan("AI2", 2, ["AI236", "IS124"])
    _plan("DS", 2, ["AI236", "IS124", "DS299"])
    _sections(scenario, ["DS299"])
    return scenario


def test_rs2_the_profiles_carry_the_flag_only_with_the_switch_on(settings):
    from core.services.timetable_optimizer_v2 import build_student_profiles_for_scenario

    scenario = _marked_scenario_with_plans()
    settings.TIMETABLE_REGULAR_FIRST_SEATING = False
    profiles = build_student_profiles_for_scenario(scenario.id)
    assert not any(p.is_regular for p in profiles.values())

    settings.TIMETABLE_REGULAR_FIRST_SEATING = True
    settings.TIMETABLE_GAP_REGULAR_STUDENTS_ONLY = True
    profiles = build_student_profiles_for_scenario(scenario.id)
    assert {sid for sid, p in profiles.items() if p.is_regular} == {str(s) for s in AI2_IDS}
    assert not any(p.is_visitor for p in profiles.values())
    assert len(profiles) == len(AI2_IDS) + len(DS_IDS)


def _spy_on_seating(monkeypatch):
    asked = []
    real = ssa.assign_students_to_sections

    def spy(*args, **kwargs):
        asked.append(kwargs.get("regular_first", False))
        return real(*args, **kwargs)

    monkeypatch.setattr(ssa, "assign_students_to_sections", spy)
    return asked


@pytest.mark.parametrize("on", [False, True])
def test_rs3_the_quality_read_reports_the_pass_only_with_the_switch_on(settings, monkeypatch, on):
    from core.services.timetable_scenario_quality import _build_scenario_quality

    scenario = _marked_scenario_with_plans()
    settings.TIMETABLE_SECTION_PROGRAMME_PREFERENCE = True
    settings.TIMETABLE_REGULAR_FIRST_SEATING = on
    asked = _spy_on_seating(monkeypatch)

    result, _seated = _build_scenario_quality(scenario.id)

    assert asked == [on]
    assert ("regular_first_seating" in result) is on
    if on:
        report = result["regular_first_seating"]
        assert report["outcome"] in {"moved", "unchanged"}
        assert report["students"] == len(AI2_IDS) + len(DS_IDS)
        assert report["regular_students"] == len(AI2_IDS)
        assert report["regular_students_worse"] == 0


@pytest.mark.parametrize("on", [False, True])
def test_rs3b_the_plan_lens_seats_with_the_pass_only_with_the_switch_on(settings, monkeypatch, on):
    from core.services.timetable_plan_lens import build_scenario_plan_lens

    scenario = _marked_scenario_with_plans()
    settings.TIMETABLE_REGULAR_FIRST_SEATING = on
    asked = _spy_on_seating(monkeypatch)

    lens = build_scenario_plan_lens(scenario.id)

    assert asked == [on]
    assert lens["seating"]["assessed"] is True
