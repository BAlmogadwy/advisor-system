"""A run saved before migration 0085 cleaned six course names still opens, checks and saves.

Owner report 2026-12-02: moving ANY exam on the saved timetable "S1_Final_V1 - AI" was
refused with "This selection includes courses without actual enrollments in imported
student timetables ... Unavailable courses: IS345". The run held IS345 as
``IS345::345_WEB_APPLICATION_DEVELOPMENT_II``, made from the name the Oracle plan import
had stored ("345<TAB> WEB APPLICATION DEVELOPMENT II"). Migration 0085 cleaned that name
on 2026-11-28, so the live lists call the course ``IS345::WEB_APPLICATION_DEVELOPMENT_II``
and the run's identity matched nothing - although the same 205 students sit it. Every
Check covers the whole board, so one such course blocked every move. Online, 139 of the
144 saved runs held such a name; their student lists left the course out too.

The reader now reads those names clean, with their identities, wherever the run holds
them; the stored row is untouched until the next Save.
"""

import json
from copy import deepcopy

import pytest
from django.urls import reverse

from core.models import Course, ExamTimetableRun, ProgrammeRequirement, Student
from core.services.course_identity import (
    display_course_label,
    planner_course_key,
    strip_course_number_debris,
)
from core.services.exam_rosters import build_roster_model
from core.services.exam_run_schema import normalise_exam_run_payload
from core.services.exam_timetable import build_enrolled_sets_with_meta, build_exam_timetable
from tests.exam_source_factory import scraped_exam_registration
from tests.test_course_title_debris import CLEAN, DAMAGED, TAB, UNTOUCHED, _Apps, _migration
from tests.test_exam_export_source import export_client as export_client
from tests.test_exam_run_schema import _v3_ok_payload

pytestmark = pytest.mark.django_db

IS_NAME = DAMAGED["IS345"]
IS_OLD = planner_course_key("IS345", IS_NAME)
IS_NEW = planner_course_key("IS345", CLEAN["IS345"])
COE_NAME = DAMAGED["COE224"]
COE_OLD = planner_course_key("COE224", COE_NAME)
COE_NEW = planner_course_key("COE224", CLEAN["COE224"])
#: COE224's link partner on the owner's board: a clean name, never renamed.
PARTNER = planner_course_key("COE124", CLEAN["COE224"])
#: A tab after a number that is not the course's own: not debris.
NOT_OWN = UNTOUCHED["CS211"]


# ── The rule: exactly migration 0085's ──────────────────────────────────────────────────────
@pytest.mark.parametrize("code", sorted({**DAMAGED, **UNTOUCHED}))
def test_the_reader_cleans_exactly_the_names_migration_0085_cleaned(code):
    name = {**DAMAGED, **UNTOUCHED}[code]

    assert strip_course_number_debris(name, code) == CLEAN.get(code)
    assert strip_course_number_debris(name, code) == _migration().clean_name(name, code)


@pytest.mark.parametrize(
    ("name", "code"),
    [
        # A display code is not the registrar code: its own number cannot be read.
        (DAMAGED["MATH203"], "MATH203 (1)"),
        # Nothing but the debris: there is no name to clean it to.
        (f"203{TAB}", "MATH203"),
        (f"){TAB}203{TAB}   ", "MATH203"),
        # Spaces before the number, a lower-case code.
        (f"  345{TAB} WEB APPLICATION DEVELOPMENT II", "is345"),
        (None, "IS345"),
        (IS_NAME, ""),
        (IS_NAME, None),
    ],
)
def test_the_edge_cases_agree_with_the_migration(name, code):
    assert strip_course_number_debris(name, code) == _migration().clean_name(name, code)


# ── The reader ──────────────────────────────────────────────────────────────────────────────
def _scheduled(code, name, identity=None):
    return {
        "course_code": code,
        "source_course_code": code,
        "course_name": name,
        "course_identity": planner_course_key(code, name) if identity is None else identity,
        "course_label": display_course_label(code, name),
        "slot_index": 0,
        "day": "SUN",
        "period": "P1",
    }


def _saved_before_0085() -> dict:
    """The shape of the owner's run 177, with every place a damaged name was found online."""
    payload = _v3_ok_payload()
    payload["schedule"] = [
        _scheduled("IS345", IS_NAME),
        _scheduled("COE224", COE_NAME),
        _scheduled("COE124", CLEAN["COE224"]),
        _scheduled("CS211", NOT_OWN),
    ]
    payload["courses"] = ["CS211", "COE124", "COE224", "IS345"]
    payload["operations_snapshot"] = {
        "courses": {
            "IS345": {"course_name": IS_NAME, "course_identity": IS_OLD},
            "COE224": {"course_name": COE_NAME, "course_identity": COE_OLD},
        }
    }
    payload["linked_exams"] = [
        {
            "members": [
                {"course_identity": PARTNER, "course_code": "COE124"},
                {"course_identity": COE_OLD, "course_code": "COE224"},
            ]
        }
    ]
    payload["qa"]["exam_locks"] = {
        "cells": [
            {
                "day": "SUN",
                "period": "P1",
                "courses": [{"course_code": "IS345", "course_identity": IS_OLD}],
            }
        ]
    }
    return payload


def test_a_run_saved_before_0085_is_read_with_the_clean_names_everywhere():
    raw = _saved_before_0085()
    as_stored = deepcopy(raw)

    read = normalise_exam_run_payload(raw)

    assert raw == as_stored, "reading must never change what was read"
    scheduled = {entry["course_code"]: entry for entry in read["schedule"]}
    assert scheduled["IS345"] == {
        **as_stored["schedule"][0],
        "course_name": "WEB APPLICATION DEVELOPMENT II",
        "course_identity": "IS345::WEB_APPLICATION_DEVELOPMENT_II",
        "course_label": "IS345 - WEB APPLICATION DEVELOPMENT II",
    }
    assert scheduled["COE224"]["course_identity"] == COE_NEW
    assert scheduled["COE224"]["course_name"] == CLEAN["COE224"]
    # A clean course, and a tab after a number that is not the course's own: as they were.
    assert scheduled["COE124"] == as_stored["schedule"][2]
    assert scheduled["CS211"] == as_stored["schedule"][3]
    assert read["operations_snapshot"]["courses"] == {
        "IS345": {"course_name": CLEAN["IS345"], "course_identity": IS_NEW},
        "COE224": {"course_name": CLEAN["COE224"], "course_identity": COE_NEW},
    }
    assert read["linked_exams"] == [
        {
            "members": [
                {"course_identity": PARTNER, "course_code": "COE124"},
                {"course_identity": COE_NEW, "course_code": "COE224"},
            ]
        }
    ]
    assert read["qa"]["exam_locks"]["cells"][0]["courses"] == [
        {"course_code": "IS345", "course_identity": IS_NEW}
    ]
    assert normalise_exam_run_payload(read) == read


def test_only_whole_strings_are_replaced_and_a_clean_key_wins():
    raw = _saved_before_0085()
    raw["note"] = f"IS345 was saved as {IS_NAME}"
    # The clean key comes first, so an old key read after it could overwrite it.
    raw["by_identity"] = {IS_NEW: "clean", IS_OLD: "old", COE_OLD: "only old"}

    read = normalise_exam_run_payload(raw)

    assert read["note"] == raw["note"]
    assert read["by_identity"] == {COE_NEW: "only old", IS_NEW: "clean"}


def test_an_identity_the_damaged_name_did_not_make_is_left_alone():
    raw = _saved_before_0085()
    foreign = "IS345::SOMETHING_ELSE"
    raw["schedule"][0] = _scheduled("IS345", IS_NAME, identity=foreign)
    raw["operations_snapshot"]["courses"]["IS345"]["course_identity"] = foreign

    read = normalise_exam_run_payload(raw)

    assert read["schedule"][0] == raw["schedule"][0]
    assert read["operations_snapshot"]["courses"]["IS345"] == {
        "course_name": IS_NAME,
        "course_identity": foreign,
    }
    # The other damaged course is still read clean.
    assert read["schedule"][1]["course_identity"] == COE_NEW


def test_a_name_without_an_identity_and_a_numbered_display_code_are_read_clean():
    raw = _saved_before_0085()
    raw["schedule"][0] = {**_scheduled("IS345", IS_NAME), "course_identity": ""}
    shared = {**_scheduled("MATH203", DAMAGED["MATH203"]), "course_code": "MATH203 (1)"}
    del shared["source_course_code"]
    raw["schedule"].append(shared)

    read = normalise_exam_run_payload(raw)

    assert read["schedule"][0]["course_name"] == CLEAN["IS345"]
    assert read["schedule"][0]["course_identity"] == ""
    assert read["schedule"][-1]["course_name"] == CLEAN["MATH203"]
    assert read["schedule"][-1]["course_identity"] == "MATH203::CALCULUS_I"
    # The label is made from the registrar code, never the numbered display code.
    assert read["schedule"][-1]["course_label"] == "MATH203 - CALCULUS I"


def test_two_courses_with_the_same_damaged_name_and_number_are_both_read_clean():
    raw = _saved_before_0085()
    raw["schedule"].append(_scheduled("CS224", COE_NAME))

    read = normalise_exam_run_payload(raw)

    scheduled = {entry["course_code"]: entry for entry in read["schedule"]}
    for code in ("COE224", "CS224"):
        assert scheduled[code]["course_name"] == CLEAN["COE224"]
        assert scheduled[code]["course_identity"] == planner_course_key(code, CLEAN["COE224"])


@pytest.mark.parametrize(
    "schedule",
    [
        None,
        "IS345",
        {"IS345": IS_NAME},
        [None, 7, "IS345", [IS_NAME]],
        [{"course_code": None, "course_name": IS_NAME}],
        [{"course_code": "IS345", "course_name": 345}],
        [{"course_name": IS_NAME, "course_identity": None}],
    ],
)
def test_an_odd_schedule_never_raises_and_is_read_as_it_is(schedule):
    raw = _saved_before_0085()
    raw["schedule"] = schedule

    read = normalise_exam_run_payload(raw)

    assert read["schedule"] == schedule
    assert read["linked_exams"] == raw["linked_exams"]


def test_a_run_without_damaged_names_reads_as_before():
    raw = _saved_before_0085()
    raw["schedule"] = [_scheduled("COE124", CLEAN["COE224"]), _scheduled("CS211", NOT_OWN)]
    raw["operations_snapshot"]["courses"]["IS345"] = {"course_name": IS_NAME}

    read = normalise_exam_run_payload(raw)

    # Only the schedule decides; nothing scheduled is damaged, so nothing is rewritten.
    assert read["schedule"] == raw["schedule"]
    assert read["operations_snapshot"] == raw["operations_snapshot"]
    assert read["linked_exams"] == raw["linked_exams"]


# ── The owner's failure, end to end ─────────────────────────────────────────────────────────
@pytest.fixture
def saved_before_0085():
    """A run built while IS345's name was damaged, then 0085 cleaned the names."""
    for code, name in [("IS345", IS_NAME), ("IS101", "INTRODUCTION TO INFORMATION SYSTEMS")]:
        Course.objects.create(course_code=code, description=name, credit_hours=3)
        ProgrammeRequirement.objects.create(
            program="IS", course_code=code, course_name=name, programme_term=7
        )
    for sid, cohort, code in [
        (1, "F", "IS345"),
        (2, "F", "IS345"),
        (3, "M", "IS345"),
        (4, "F", "IS101"),
        (5, "M", "IS101"),
    ]:
        student = Student.objects.create(student_id=sid, program="IS", section=cohort)
        scraped_exam_registration(student, code)
    _, meta = build_enrolled_sets_with_meta()
    assert meta["IS345"]["course_identity"] == IS_OLD
    built = build_exam_timetable(
        label="S1_Final_V1 - AI",
        days=["Sun", "Mon"],
        periods=["08:00-10:00"],
        assign_rooms=False,
        linked_exams=[
            {"members": [{"course_identity": meta[code]["course_identity"]} for code in meta]}
        ],
    )
    _migration().forwards(_Apps, None)
    _, meta = build_enrolled_sets_with_meta()
    assert meta["IS345"]["course_identity"] == IS_NEW
    return built


def _post(client, route, payload):
    return client.post(reverse(route), payload, content_type="application/json")


def test_a_run_saved_before_0085_opens_checks_and_saves(export_client, saved_before_0085):  # noqa: F811
    run_id = saved_before_0085["run_id"]
    stored = json.loads(ExamTimetableRun.objects.get(pk=run_id).result_json)
    assert IS_OLD in {entry["course_identity"] for entry in stored["schedule"]}

    opened = export_client.get(reverse("exam_timetable_detail", args=[run_id])).json()
    scheduled = {entry["course_code"]: entry for entry in opened["schedule"]}
    assert scheduled["IS345"]["course_identity"] == IS_NEW
    assert scheduled["IS345"]["course_name"] == CLEAN["IS345"]
    assert IS_NEW in {member["course_identity"] for member in opened["linked_exams"][0]["members"]}

    # The owner's step: move an exam (both linked members move together), then Check.
    moved = [{**entry, "day": "Mon", "slot_index": 1} for entry in opened["schedule"]]
    check = _post(
        export_client,
        "exam_timetable_draft_impact",
        {"previous_run_id": run_id, "schedule": moved, "programs": [], "sections": []},
    )
    assert check.status_code == 200, check.content
    assert check.json()["students_count"] == 5
    assert IS_NEW in {entry["course_identity"] for entry in check.json()["schedule"]}

    saved = _post(
        export_client,
        "exam_timetable_build",
        {
            "label": opened["label"],
            "days": ["Sun", "Mon"],
            "periods": ["08:00-10:00"],
            "assign_rooms": False,
            "mode": "save_loaded_changes",
            "previous_run_id": run_id,
            "run_revision": opened["run_revision"],
            "base_schedule": moved,
            "selected_courses": [entry["course_code"] for entry in moved],
            "selected_course_entries": moved,
            "expected_input_fingerprint": check.json()["input_fingerprint"],
        },
    )
    assert saved.status_code == 200, saved.content
    assert saved.json()["run_id"] == run_id
    stored = json.loads(ExamTimetableRun.objects.get(pk=run_id).result_json)
    assert {entry["course_identity"]: entry["day"] for entry in stored["schedule"]}[IS_NEW] == "Mon"
    assert IS_NEW in {member["course_identity"] for member in stored["linked_exams"][0]["members"]}
    assert IS_OLD not in ExamTimetableRun.objects.get(pk=run_id).result_json


def test_the_student_lists_of_a_run_saved_before_0085_keep_the_course(saved_before_0085):
    model = build_roster_model(ExamTimetableRun.objects.get(pk=saved_before_0085["run_id"]))

    assert model.missing_exams == ()
    assert model.exams["IS345"].in_lists
    assert {sid for group in model.groups if group.exam == "IS345" for sid in group.members} == {
        1,
        2,
        3,
    }
