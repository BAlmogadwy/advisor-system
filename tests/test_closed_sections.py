"""A section the registrar has closed is offered to nobody, on any page.

The import of the registrar's page sets the mark (``tests/test_college_page.py``). These tests are
about what the mark does: no planner lists the section or places somebody new in it, whoever is
registered in it keeps it, and a source that has it with times again takes the mark away.

The term is the one of `tests/student_planner_support.py`: SP211 has M1 and M2, and the second
student has not taken it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from core.models import (
    DeliveryBoard,
    PlannerDraft,
    SectionPlacement,
    Student,
    StudentTermSection,
    TermSection,
    TimetableScenario,
)
from core.services import timetable_request_checks as checks
from core.services.advisor_graduation_optimization import build_optimized_current_offerings_report
from core.services.advisor_principal import AdvisorPrincipal
from core.services.planner_builder import _catalog_for_courses
from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN
from core.services.real_sections import Term
from core.services.section_programmes import (
    filter_sections_for_delivery_board,
    filter_sections_for_program,
)
from core.services.section_register import Register
from core.services.student_advisor_v2 import execute_student_v2_tool
from core.services.student_plan import read_plan
from core.services.student_planner import (
    SectionLabelPin,
    SectionPinResolutionError,
    resolve_section_label_pins,
)
from core.services.student_sections import section_is_open_to
from core.services.student_timetable_ingest import _ensure_term_section
from core.services.term_sections import import_term_sections_from_csv
from core.services.timetable_feedback import catalogue_sections_for
from core.services.timetable_scenario_copy import copy_timetable_scenario
from core.services.virtual_advisor_capabilities import _student_sections_context
from tests import student_planner_support as sp
from tests import timetable_request_support as support
from tests.test_student_delta import _local_ahead_of_production, _published
from tests.test_student_plan import catalogue_of, open_page
from tests.test_term_section_programmes import _write_section_csv

pytestmark = pytest.mark.django_db

SID = sp.OTHER_SID
TERM = Term(sp.YEAR, sp.TERM)
BOTH = {"M1", "M2"}


@pytest.fixture
def world():
    return sp.build_world()


def close(world, *labels: str) -> None:
    for label in labels:
        TermSection.objects.filter(pk=world.sections["SP211", label].pk).update(closed=True)


def staff():
    return support.client_of(support.staff_user("closed-admin", ROLE_SUPER_ADMIN))


# ---------------------------------------------------------------------------
# The mark
# ---------------------------------------------------------------------------


def test_a_section_is_open_until_it_is_marked_and_only_a_real_one_can_be(world):
    assert not TermSection.objects.filter(closed=True).exists()
    scenario = TimetableScenario.objects.create(name="Draft")
    own = TermSection.objects.create(scenario=scenario, course_key="SP211", section="M1")
    with pytest.raises(IntegrityError), transaction.atomic():
        TermSection.objects.filter(pk=own.pk).update(closed=True)


def test_a_students_own_timetable_with_times_opens_it_again(world):
    close(world, "M1")

    def seen(meetings) -> bool:
        _ensure_term_section("SP211", "SP", "211", "ALGORITHMS II", "M1", meetings, of=TERM)
        return TermSection.objects.get(pk=world.sections["SP211", "M1"].pk).closed

    assert seen(None)  # on no weekday: that says nothing about the section
    assert seen([])
    assert not seen([{"day": "SUN", "start_time": "09:00", "end_time": "10:15"}])


def test_the_oracle_report_opens_it_again(world, tmp_path: Path):
    path = tmp_path / "sections.csv"
    _write_section_csv(path, include_programmes=False)
    import_term_sections_from_csv(
        path, TERM, truncate_existing_term=False, default_programs=[sp.PROGRAM]
    )
    TermSection.objects.filter(course_key="CS112").update(closed=True)
    import_term_sections_from_csv(
        path, TERM, truncate_existing_term=False, default_programs=[sp.PROGRAM]
    )
    assert not TermSection.objects.get(course_key="CS112").closed


@pytest.mark.django_db(transaction=True)
def test_the_update_of_the_students_leaves_the_mark_alone(tmp_path: Path):
    target = _local_ahead_of_production(tmp_path)
    for label, closed in (("M1", True), ("M2", False)):
        TermSection.objects.create(
            academic_year="1448", term="1", course_key="AI101", section=label, closed=closed
        )
    before = list(TermSection.objects.order_by("pk").values())
    _published(tmp_path, target)
    assert list(TermSection.objects.order_by("pk").values()) == before


# ---------------------------------------------------------------------------
# Who is offered it
# ---------------------------------------------------------------------------


def test_the_two_rules_agree_that_it_is_open_to_nobody(world):
    def listed(**how) -> set[str]:
        every = TermSection.objects.filter(course_key="SP211")
        return {one.section for one in filter_sections_for_program(every, sp.PROGRAM, **how)}

    def asked() -> set[str]:
        return {
            one.section
            for one in TermSection.objects.filter(course_key="SP211")
            if section_is_open_to(one, cohort="M", program=sp.PROGRAM)
        }

    assert listed() == asked() == BOTH
    close(world, "M1")
    assert listed() == listed(include_unassigned=True) == asked() == {"M2"}


def test_a_section_without_a_programme_is_not_listed_for_staff_when_it_is_closed(world):
    world.sections["SP211", "M1"].program_links.all().delete()

    def unassigned() -> set[str]:
        every = TermSection.objects.filter(course_key="SP211")
        return {
            one.section for one in filter_sections_for_program(every, "", include_unassigned=True)
        }

    assert unassigned() == {"M1"}
    close(world, "M1")
    assert unassigned() == set()


def test_the_planners_catalogue_leaves_it_out_but_for_who_is_in_it(world):
    def listed(program: str | None, *held: str) -> set[str]:
        found = _catalog_for_courses(
            sp.YEAR,
            sp.TERM,
            ["SP211"],
            "M",
            program,
            extra_section_ids={world.sections["SP211", label].pk for label in held},
        )
        return {row["section"] for row in found.get("SP211", ())}

    close(world, "M1")
    for program in (sp.PROGRAM, None):  # None is a build of the staff, for no student
        assert listed(program) == {"M2"}
        assert listed(program, "M1") == BOTH


def test_the_students_planner_neither_lists_nor_builds_nor_pins_it(world):
    page = open_page(SID)
    assert {one["label"] for one in catalogue_of(page.read())["SP211"]["sections"]} == BOTH
    close(world, "M1")
    assert {one["label"] for one in catalogue_of(page.read())["SP211"]["sections"]} == {"M2"}
    pin = {"SP211": world.sections["SP211", "M1"].pk}
    refused = page.post("planner_draft_edit", {"course_codes": ["SP211"], "fixed_sections": pin})
    assert refused.status_code == 400
    assert "مغلقة في بوابة الجامعة" in refused.content.decode("unicode_escape")
    page.save("SP211")
    options = page.build()["alternatives"]
    assert options
    placed = {
        course["section"]
        for option in options
        for course in option["courses"]
        if course["course_code"] == "SP211"
    }
    assert placed == {"M2"}


def test_a_choice_of_a_section_closed_since_is_told_as_gone(world):
    page = open_page(SID)
    pin = {"SP211": world.sections["SP211", "M1"].pk}
    saved = page.post("planner_draft_edit", {"course_codes": ["SP211"], "fixed_sections": pin})
    assert saved.status_code == 200, saved.content
    draft = PlannerDraft.objects.get(student_id=SID)
    assert (read_plan(draft).pins, read_plan(draft).gone) == (pin, ())
    close(world, "M1")
    assert (read_plan(draft).pins, read_plan(draft).gone) == ({}, ("SP211",))


def test_who_is_registered_in_it_may_fix_it_and_stays_in_a_week_built_anew(world):
    page = open_page(SID)
    pin = {"SP211": world.sections["SP211", "M1"].pk}
    page.save("SP211", pins=pin)
    close(world, "M1", "M2")
    sp.hold(world.sections["SP211", "M1"], sid=SID)
    assert read_plan(page.draft).gone == ()
    # Fixed to where they are already: nothing to move, and no refusal.
    page.save(pins=pin)
    assert page.draft.fixed_sections == {}
    anew = {"course_codes": ["SP211", "SP212"], "keep_current_sections": False}
    page.post("planner_draft_edit", anew)
    sure = page.post("planner_draft_confirm_rebuild").json()["confirmation"]
    built = page.post("planner_draft_generate", {"confirmation": sure})
    weeks = [
        {course["course_code"]: course["section"] for course in option["courses"]}
        for option in built.json()["alternatives"]
    ]
    assert {"SP211": "M1", "SP212": "M1"} in weeks


@pytest.mark.parametrize("keep", [True, False], ids=["kept week", "built anew"])
@pytest.mark.parametrize(
    ("source", "placed"), [(sp.FORECAST, {"M2"}), (sp.REGISTERED, BOTH)], ids=["forecast", "seat"]
)
def test_a_forecast_is_no_seat_in_a_closed_section(world, keep, source, placed):
    close(world, "M1")
    sp.hold(world.sections["SP211", "M1"], sid=SID, source=source)
    page = open_page(SID)
    asked = {
        "course_codes": ["SP212"] if keep else ["SP211", "SP212"],
        "open_courses": ["SP211"],
        "keep_current_sections": keep,
    }
    assert page.post("planner_draft_edit", asked).status_code == 200
    sure = {} if keep else page.post("planner_draft_confirm_rebuild").json()
    built = page.post("planner_draft_generate", sure)
    assert built.status_code == 200, built.content
    courses = [course for option in built.json()["alternatives"] for course in option["courses"]]
    assert {one["section"] for one in courses if one["course_code"] == "SP211"} == placed


def test_the_chat_says_that_it_is_closed_and_does_not_count_it(world):
    scope = {"role": ROLE_SUPER_ADMIN}
    asked = {"student_id": SID, "academic_year": 1448, "term": 1, "course_code": "SP211"}

    def counted() -> tuple[int, int]:
        error, found = _student_sections_context(asked, scope, {})
        assert error is None
        return found["global_section_counts"]["SP211"], len(found["catalog"].get("SP211", ()))

    def pin():
        return resolve_section_label_pins(
            SID,
            ["SP211"],
            (SectionLabelPin("SP211", "M1"),),
            academic_year=sp.YEAR,
            term=sp.TERM,
        )

    assert counted() == (2, 2)
    assert pin()
    close(world, "M1")
    assert counted() == (1, 1)
    with pytest.raises(SectionPinResolutionError, match="has closed SP211 section M1"):
        pin()
    # Expected there is not registered there; who is registered keeps it.
    sp.hold(world.sections["SP211", "M1"], sid=SID, source="registration_plan_1448_t1")
    assert counted() == (1, 1)
    with pytest.raises(SectionPinResolutionError, match="has closed"):
        pin()
    StudentTermSection.objects.filter(student_id=SID).delete()
    sp.hold(world.sections["SP211", "M1"], sid=SID)
    assert counted() == (2, 2)
    assert pin()


def test_the_feedback_form_offers_it_as_no_alternative(world):
    close(world, "M1")
    found = catalogue_sections_for(SID, sp.PROGRAM, *TERM)
    assert {one.section for one in found if one.course_key == "SP211"} == {"M2"}


def test_the_best_next_term_is_not_made_of_closed_sections(world):
    def chosen() -> list[str]:
        report = build_optimized_current_offerings_report(SID, 1448, 1)
        return report["offering_optimization"]["selected_plan_codes"]

    assert "SP211" in chosen()
    close(world, "M1", "M2")
    assert "SP211" not in chosen()


def test_the_page_about_moving_students_moves_nobody_into_it(world):
    for number, label in ((4790001, "M1"), (4790002, "M2")):
        sp.add_student(number)
        sp.hold(world.sections["SP211", label], sid=number)

    def open_to_them() -> set[str]:
        register = Register(sp.YEAR, sp.TERM)
        person = register.people([SID])[SID]
        return {one.label for one in register.open_sections("SP211", person)}

    assert open_to_them() == BOTH
    close(world, "M1")
    assert open_to_them() == {"M2"}


def test_a_week_the_chat_builds_anew_keeps_who_is_registered_in_it(world):
    def built() -> set[str]:
        answer = execute_student_v2_tool(
            "build_timetable_proposal",
            {"mode": "from_scratch", "course_codes": ["SP211", "SP212"]},
            principal=AdvisorPrincipal(role=ROLE_STUDENT, student_id=SID),
            context={"academic_year": 1448, "term": 1},
        )
        return {
            course["section"]
            for option in answer["alternatives"]
            for course in option["courses"]
            if course["course_code"] == "SP211"
        }

    close(world, "M1", "M2")
    assert built() == set()
    sp.hold(world.sections["SP211", "M1"], sid=SID)
    assert built() == {"M1"}


# ---------------------------------------------------------------------------
# The staff's pages
# ---------------------------------------------------------------------------


def test_the_staffs_catalogue_leaves_it_out_but_for_who_is_in_it(world):
    client = staff()

    def listed(**more) -> set[str]:
        answer = client.post(
            reverse("planner_sections_catalog"),
            {"academic_year": sp.YEAR, "term": sp.TERM, "course_codes": ["SP211"], **more},
            content_type="application/json",
        )
        assert answer.status_code == 200, answer.content
        return {one["section"] for one in answer.json()["sections"]}

    assert listed() == BOTH
    close(world, "M1")
    student = {"student_id": SID}
    for more in ({}, student, {**student, "program_sections_only": False}):
        assert listed(**more) == {"M2"}
    sp.hold(world.sections["SP211", "M1"], sid=SID)
    assert listed(**student) == {"M2"}
    for only in (True, False):
        assert listed(**student, include_registered=True, program_sections_only=only) == BOTH


def test_the_staff_cannot_save_it_for_a_student_who_is_not_in_it(world):
    client = staff()

    def save():
        return client.post(
            reverse("planner_save_student_sections"),
            {
                "student_id": SID,
                "academic_year": sp.YEAR,
                "term": sp.TERM,
                "term_section_ids": [world.sections["SP211", "M1"].pk],
                "confirm_replace": True,
            },
            content_type="application/json",
        )

    close(world, "M1")
    refused = save()
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        409,
        "SECTION_NOT_AVAILABLE_TO_STUDENT",
    )
    sp.hold(world.sections["SP211", "M1"], sid=SID)
    assert save().status_code == 200


def test_a_timetable_board_does_not_offer_it(world):
    scenario = TimetableScenario.objects.create(name="Draft")
    board = DeliveryBoard.objects.create(scenario=scenario, program=sp.PROGRAM)

    def offered() -> set[str]:
        found = filter_sections_for_delivery_board(
            TermSection.objects.filter(course_key="SP211"),
            scenario_id=board.scenario_id,
            program=board.program,
            academic_year=sp.YEAR,
            term=sp.TERM,
        )
        return {one.section for one in found}

    assert offered() == BOTH
    close(world, "M1")
    assert offered() == {"M2"}


def test_a_draft_with_a_closed_section_can_still_be_copied(world):
    scenario = TimetableScenario.objects.create(name="Draft")
    board = DeliveryBoard.objects.create(scenario=scenario, program=sp.PROGRAM)
    SectionPlacement.objects.create(
        board=board,
        term_section=world.sections["SP211", "M1"],
        day="SUN",
        start_time="09:00",
        end_time="10:15",
    )
    close(world, "M1")
    copy = copy_timetable_scenario(scenario.pk, name="Copy", created_by="tester").scenario
    (own,) = TermSection.objects.filter(scenario=copy)
    assert (own.section, own.closed) == ("M1", False)
    assert TermSection.objects.get(pk=world.sections["SP211", "M1"].pk).closed


@pytest.mark.parametrize("programme", [sp.PROGRAM, ""], ids=["known", "not on file"])
def test_the_advisor_is_told_that_a_section_asked_for_is_no_longer_offered(
    world, settings, programme
):
    support.switch_on(settings)
    page, body = support.plan("SP211", sid=SID)
    case = support.send(page, body, support.option_with(body, SP211="M1"), sid=SID)
    assert checks.check(case).problems == ()
    Student.objects.filter(pk=SID).update(program=programme)
    close(world, "M1")
    report = checks.check(case)
    assert report.problems == (checks.Problem(checks.SECTION_GONE, "SP211", "M1"),)
    assert not report.sections_hold
    # The portal let them in all the same: then it is theirs.
    sp.hold(world.sections["SP211", "M1"], sid=SID)
    report = checks.check(case)
    assert checks.SECTION_GONE not in {problem.code for problem in report.problems}
    assert report.sections_hold
