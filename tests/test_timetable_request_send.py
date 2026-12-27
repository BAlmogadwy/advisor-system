"""Sending a timetable to the advisor: `timetable_request.send`.

What a request asks for (registered, expected, empty and mixed terms), what is frozen into it,
every reason a send is refused with nothing written, one open request per term, what happens to
earlier requests, the reference numbers and the note.

The plan, the student and the sections are those of `student_planner_support`; the timetables
are made by the real solver through the page's own requests.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.forms.models import model_to_dict
from django.http import Http404
from django.utils import timezone

from core.models import (
    Course,
    PlannerDraft,
    Prerequisite,
    ProgrammeRequirement,
    RateLimitBucket,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestCounter,
    TimetableRequestEvent,
    TimetableRequestMessage,
)
from core.services import planner_drafts
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services.academic_settings import save_defaults
from core.services.timetable_feedback_workflow import WorkflowRefused
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

pytestmark = pytest.mark.django_db

S = TimetableRequest.Status
TABLES = (
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestMessage,
    TimetableRequestEvent,
    TimetableRequestCounter,
    RateLimitBucket,
)
THU_13 = (("THU", "13:00", "14:40"),)
NUL = chr(0)


@pytest.fixture(autouse=True)
def _open_for_requests(settings):
    tr.switch_on(settings)


@pytest.fixture
def world():
    return sp.build_world()


def everything() -> list[list[dict[str, Any]]]:
    """Every row a send may write, the allowance included."""
    return [list(table.objects.order_by("pk").values()) for table in TABLES]


def refused(page, body, option, *, code: str, status: int = 409, **more: Any) -> WorkflowRefused:
    """The refusal of a send that must leave every table as it was."""
    before = everything()
    with pytest.raises(WorkflowRefused) as caught:
        tr.send(page, body, option, **more)
    assert (caught.value.code, caught.value.status) == (code, status)
    assert everything() == before
    return caught.value


def kinds(case: TimetableRequest) -> list[tuple[str, str, str, str]]:
    return [(c.kind, c.course_code, c.from_section, c.to_section) for c in case.changes.all()]


def change_of(case: TimetableRequest, code: str) -> TimetableRequestChange:
    return case.changes.get(course_code=code)


def times(classes: tuple[tuple[str, str, str], ...], *, online: bool = False) -> list[dict]:
    return [{"day": d, "start": s, "end": e, "online": online} for d, s, e in classes]


def without_a_section_on_file(world, code: str) -> None:
    """Still registered, by the academic record alone."""
    StudentTermSection.objects.filter(term_section__course_key=code).delete()


def hold_a_lab(code: str, classes=THU_13, *, source: str = sp.REGISTERED, building="B1"):
    section = sp.add_section(code, "ML1", classes, building=building)
    sp.hold(section, source=source)
    return section


def every_kind_of_change():
    """SP211 and SP212 added, SP202 moved to make room for SP212, SP203 dropped."""
    page, body = tr.plan("SP211", "SP212", any_section=["SP202"], drop=["SP203"])
    return page, body, tr.option_with(body, SP211="", SP212="", SP202="M2")


# ── what a request asks for ──────────────────────────────────────


def test_only_what_differs_is_asked_for_adds_first_then_moves_then_drops(world):
    page, body, option = every_kind_of_change()
    case = tr.send(page, body, option)
    listed = kinds(case)
    assert [row[0] for row in listed] == ["ADD", "ADD", "CHANGE", "DROP"]
    assert {row[1] for row in listed[:2]} == {"SP211", "SP212"}
    assert listed[2:] == [("CHANGE", "SP202", "M1", "M2"), ("DROP", "SP203", "M1", "")]
    assert [change.position for change in case.changes.all()] == [1, 2, 3, 4]
    assert case.held_kind == "REGISTERED"


def test_each_change_carries_its_sections_times_and_hours(world):
    page, body, option = every_kind_of_change()
    case = tr.send(page, body, option)

    added = change_of(case, "SP212")
    assert (added.credits, added.to_section_ids) == (3, [world.id_of("SP212", "M1")])
    assert (added.from_meetings, added.to_meetings) == ([], times(sp.MON_WED_9))

    moved = change_of(case, "SP202")
    assert (moved.credits, moved.to_section_ids) == (3, [world.id_of("SP202", "M2")])
    assert moved.from_meetings == times(sp.MON_WED_9)
    assert moved.to_meetings == times(sp.MON_WED_13)

    dropped = change_of(case, "SP203")
    assert (dropped.credits, dropped.to_section_ids, dropped.to_meetings) == (2, [], [])
    assert dropped.from_meetings == times(sp.THU_EVENING, online=True)


def test_courses_are_named_in_both_languages(world):
    page, body, option = every_kind_of_change()
    case = tr.send(page, body, option)
    for change in case.changes.all():
        english, arabic = sp.COURSES[change.course_code][:2]
        assert (change.course_name, change.course_name_ar) == (english, arabic)
        assert change.course_identity == f"{change.course_code}::{arabic}"
    for course in (*case.asked["courses"], *case.held["courses"]):
        assert (course["name"], course["name_ar"]) == sp.COURSES[course["code"]][:2]


def test_an_expected_timetable_is_registered_course_by_course():
    """The same section or another one: nothing says the student is in either."""
    sp.build_world(source=sp.FORECAST)
    page, body = tr.plan("SP211", any_section=["SP202"])
    case = tr.send(page, body, tr.option_with(body, SP211="", SP202="M2"))
    assert {row[0] for row in kinds(case)} == {"ADD"}
    sections = {code: (old, new) for _kind, code, old, new in kinds(case)}
    assert sections.pop("SP211")[0] == ""
    assert sections == {"SP201": ("", "M1"), "SP202": ("", "M2"), "SP203": ("", "M1")}
    assert case.held_kind == "EXPECTED_PLAN"
    assert {course["registered"] for course in case.held["courses"]} == {False}


def test_an_expected_course_left_out_is_nothing_to_drop():
    sp.build_world(source=sp.FORECAST)
    page, body = tr.plan("SP211", drop=["SP203"])
    case = tr.send(page, body, tr.option_with(body, SP211=""))
    assert {(kind, code) for kind, code, *_ in kinds(case)} == {
        ("ADD", "SP201"),
        ("ADD", "SP202"),
        ("ADD", "SP211"),
    }


def test_a_student_with_nothing_registers_every_course():
    sp.build_world(source=None)
    case = tr.sent_request("SP211", "SP212")
    assert sorted(kinds(case)) == [
        ("ADD", "SP211", "", change_of(case, "SP211").to_section),
        ("ADD", "SP212", "", "M1"),
    ]
    assert (case.held_kind, case.held) == ("EMPTY", {"courses": [], "meetings": []})


@pytest.mark.parametrize(
    ("choices", "expected"),
    [
        ({}, None),
        ({"any_section": ["SP212"]}, ("CHANGE", "SP212", "", "M1")),
        ({"drop": ["SP212"]}, ("DROP", "SP212", "", "")),
    ],
    ids=["kept", "given a section", "dropped"],
)
def test_a_registered_course_beside_expected_ones_answers_for_itself(choices, expected):
    """SP212 is studied by the record, with no section on file; SP201 is only expected."""
    sp.build_world(source=sp.FORECAST, held=(("SP201", "M1"),))
    sp.record("SP212", "studying")
    page, body = tr.plan("SP211", **choices)
    case = tr.send(page, body, tr.option_with(body, SP211="", SP201=""))
    found = {row[1]: row for row in kinds(case)}
    assert found.pop("SP201") == ("ADD", "SP201", "", "M1")
    assert found.pop("SP211")[0] == "ADD"
    assert found == ({"SP212": expected} if expected else {})
    assert case.held_kind == "EXPECTED_PLAN"
    assert {c["code"]: c["registered"] for c in case.held["courses"]} == {
        "SP201": False,
        "SP212": True,
    }


def test_the_registrars_rows_stand_in_place_of_a_forecast_for_the_same_term(world):
    """SP211 was expected too, but the registrar has not got it: it is still to be registered."""
    for key in (("SP201", "M1"), ("SP211", "M1"), ("SP212", "M1")):
        sp.hold(world.sections[key], source=sp.FORECAST)
    page, body = tr.plan("SP211")
    case = tr.send(page, body, tr.option_with(body, SP211="M1"))
    assert kinds(case) == [("ADD", "SP211", "", "M1")]
    assert case.held_kind == "REGISTERED"


def test_two_sections_held_together_are_left_together(world):
    """A lecture and its lab: one change, naming both and the times of both."""
    hold_a_lab("SP202")
    page, body = tr.plan("SP211", drop=["SP202"])
    case = tr.send(page, body, tr.option_with(body, SP211=""))
    dropped = change_of(case, "SP202")
    assert (dropped.kind, dropped.from_section) == ("DROP", "M1 + ML1")
    assert dropped.from_meetings == times((*sp.MON_WED_9, *THU_13))


def test_a_move_out_of_two_sections_names_both(world):
    hold_a_lab("SP202")
    page, body = tr.plan(pins={"SP202": world.id_of("SP202", "M2")})
    case = tr.send(page, body, body["alternatives"][0])
    assert kinds(case) == [("CHANGE", "SP202", "M1 + ML1", "M2")]


def test_an_expected_section_with_no_times_is_asked_for_without_them():
    world = sp.build_world(source=sp.FORECAST)
    TermSectionMeeting.objects.filter(term_section=world.sections["SP203", "M1"]).delete()
    case = tr.sent_request("SP211")
    change = change_of(case, "SP203")
    assert (change.kind, change.to_section, change.to_meetings) == ("ADD", "M1", [])


# ── what is frozen ───────────────────────────────────────────────


def test_the_request_keeps_the_week_asked_for_and_the_week_held(world):
    page, body, option = every_kind_of_change()
    case = tr.send(page, body, option)
    asked = {c["code"]: (c["section"], c["change"], c["credits"]) for c in case.asked["courses"]}
    assert asked == {
        "SP201": ("M1", "same", 3),
        "SP202": ("M2", "moved", 3),
        "SP211": (change_of(case, "SP211").to_section, "added", 3),
        "SP212": ("M1", "added", 3),
    }
    moved = [m for m in case.asked["meetings"] if m["code"] == "SP202"]
    assert moved == [{"code": "SP202", **m} for m in times(sp.MON_WED_13)]
    held = {c["code"]: (c["section"], c["registered"], c["credits"]) for c in case.held["courses"]}
    assert held == {
        "SP201": ("M1", True, 3),
        "SP202": ("M1", True, 3),
        "SP203": ("M1", True, 2),
    }
    evening = [m for m in case.held["meetings"] if m["code"] == "SP203"]
    assert evening == [{"code": "SP203", **m} for m in times(sp.THU_EVENING, online=True)]


def test_later_imports_do_not_alter_a_request(world):
    page, body, option = every_kind_of_change()
    case = tr.send(page, body, option)

    def stored():
        fresh = TimetableRequest.objects.get(pk=case.pk)
        return model_to_dict(fresh), [model_to_dict(c) for c in fresh.changes.all()]

    before = stored()
    TermSectionMeeting.objects.update(start_time="07:00", end_time="07:50")
    TermSection.objects.update(course_name="RENAMED")
    Course.objects.update(description="RENAMED", credit_hours=1)
    assert stored() == before
    StudentTermSection.objects.all().delete()
    TermSection.objects.all().delete()
    PlannerDraft.objects.all().delete()
    assert stored() == before


def test_hours_limit_and_graduation_are_those_the_page_showed(world):
    page, body, option = every_kind_of_change()
    case = tr.send(page, body, option)
    assert (case.facts["hours"], case.facts["held_hours"], case.facts["limit"]) == (12, 8, 19)
    shown = {"now": body["workspace"]["graduation"], "with": option["graduation"]}
    assert shown["now"] != shown["with"]
    for name, forecast in case.facts["graduation"].items():
        assert forecast == {key: shown[name][key] for key in ("academic_year", "term", "terms")}


def test_the_limit_is_not_quoted_to_a_student_already_past_it(world):
    for index in range(3):
        code = f"SP9{index}1"
        sp.add_course(code, hours=4)
        sp.hold(sp.add_section(code, "M1", (("THU", f"{11 + index}:00", f"{11 + index}:50"),)))
        sp.record(code, "studying")
    page, body = tr.plan("SP211", drop=["SP201"])
    facts = tr.send(page, body, tr.option_with(body, SP211="")).facts
    assert (facts["held_hours"], facts["hours"], facts["limit"]) == (20, 20, None)


def test_no_limit_is_quoted_in_summer():
    sp.build_world(source=None)
    TermSection.objects.update(term="3")
    save_defaults(1448, 3, 1448, 3)
    case = tr.sent_request("SP211")
    assert (case.term, case.facts["hours"], case.facts["limit"]) == ("3", 3, None)


def test_a_student_with_nothing_has_no_graduation_as_things_stand():
    sp.build_world(source=None)
    forecasts = tr.sent_request("SP211").facts["graduation"]
    assert forecasts["now"] is None
    assert forecasts["with"]["terms"] > 0


def test_the_request_says_whose_student_it_was_and_in_which_language(world):
    tr.make_people()
    page, body = tr.plan("SP211")
    case = tr.send(page, body, body["alternatives"][0], language="ar")
    assert (case.student_id, case.academic_year, case.term) == (sp.SID, sp.YEAR, sp.TERM)
    assert (case.status, case.routed_advisor_id) == (S.SUBMITTED, tr.ADVISOR)
    assert (case.program_at_submission, case.submitted_language) == (sp.PROGRAM, "ar")
    assert [(e.kind, e.to_value) for e in case.events.all()] == [("SUBMITTED", "SUBMITTED")]


# ── refusals ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "switch",
    [
        {"TIMETABLE_REQUESTS_ENABLED": False},
        {"TIMETABLE_REQUESTS_ACCEPTING": False},
        {"TIMETABLE_REQUESTS_PROGRAMMES": ("ZZZ",)},
    ],
    ids=["switched off", "not accepting", "outside the pilot"],
)
def test_nothing_is_sent_while_sending_is_closed_to_the_student(world, settings, switch):
    page, body = tr.plan("SP211")
    tr.switch_on(settings, **switch)
    refused(page, body, body["alternatives"][0], code="NOT_ACCEPTING")


def test_a_programme_of_the_pilot_may_send(world, settings):
    tr.switch_on(settings, TIMETABLE_REQUESTS_PROGRAMMES=("ZZZ", sp.PROGRAM))
    assert tr.sent_request("SP211").status == S.SUBMITTED


def test_a_plan_that_is_over_cannot_be_sent(world):
    page, body = tr.plan("SP211")
    PlannerDraft.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(page, body, body["alternatives"][0], code="PLAN_EXPIRED", status=410)


def test_timetables_of_an_earlier_plan_cannot_be_sent(world):
    """Changed and changed back, the plan has the same timetables again, under a new version."""
    page, old = tr.plan("SP211")
    page.save("SP211", drop=["SP203"])
    page.save("SP211")
    keys = {option["key"] for option in page.build()["alternatives"]}
    assert old["alternatives"][0]["key"] in keys
    refused(page, old, old["alternatives"][0], code="PLAN_CHANGED")


def test_timetables_not_made_for_the_plans_version_cannot_be_sent(world):
    page, body = tr.plan("SP211")
    PlannerDraft.objects.update(version=body["draft"]["version"] + 1)
    body["draft"]["version"] += 1
    refused(page, body, body["alternatives"][0], code="PLAN_CHANGED")


def test_a_plan_changed_and_not_built_again_cannot_be_sent(world):
    page, old = tr.plan("SP211")
    body = page.save("SP211", drop=["SP203"])
    refused(page, body, old["alternatives"][0], code="PLAN_CHANGED")


def test_a_timetable_the_plan_does_not_have_cannot_be_sent(world):
    page, body = tr.plan("SP211")
    refused(page, body, {"key": "made-up"}, code="PLAN_CHANGED")


def _other_section(world):
    StudentTermSection.objects.filter(term_section=world.sections["SP202", "M1"]).update(
        term_section=world.sections["SP202", "M2"]
    )


def _one_course_more(world):
    sp.hold(world.sections["SP212", "M1"])


def _one_course_less(world):
    without_a_section_on_file(world, "SP203")
    StudentCourse.objects.filter(course__course_code="SP203").delete()


def _held_class_moved(world):
    TermSectionMeeting.objects.filter(term_section=world.sections["SP203", "M1"]).update(day="WED")


@pytest.mark.parametrize(
    "event", [_other_section, _one_course_more, _one_course_less, _held_class_moved]
)
def test_a_registration_that_moved_since_the_timetables_were_made_is_refused(world, event):
    page, body = tr.plan("SP211")
    event(world)
    refused(page, body, body["alternatives"][0], code="REGISTRATION_CHANGED")


def test_leaving_out_only_expected_courses_changes_nothing():
    sp.build_world(source=sp.FORECAST, held=(("SP201", "M1"),))
    sp.record("SP212", "studying")
    page, body = tr.plan(drop=["SP201"])
    refused(page, body, body["alternatives"][0], code="NOTHING_CHANGES")


def test_the_registered_week_kept_as_it_is_changes_nothing(world):
    page, _ = tr.plan(any_section=["SP202"])
    draft = page.draft
    same = next(
        option
        for option in draft.alternatives
        if {(c["course_code"], c["section"]) for c in option["courses"]} == set(sp.HELD)
    )
    refused(page, {"draft": {"version": draft.version}}, same, code="NOTHING_CHANGES")


def _passed_since(world):
    sp.record("SP211", "passed")


def _prerequisite_lost(world):
    StudentCourse.objects.filter(course__course_code="SP101").delete()


@pytest.mark.parametrize("event", [_passed_since, _prerequisite_lost])
def test_a_course_that_can_no_longer_be_added_is_named(world, event):
    page, body = tr.plan("SP211")
    event(world)
    refusal = refused(page, body, tr.option_with(body, SP211=""), code="COURSE_NOT_OPEN")
    assert refusal.course == "SP211"


def test_a_course_no_longer_open_does_not_stop_a_timetable_without_it(world):
    page, body = tr.plan("SP211", "SP212", any_section=["SP202"])
    option = next(
        o
        for o in body["alternatives"]
        if "SP212" not in {c["course_code"] for c in o["courses"]}
        and "SP211" in {c["course_code"] for c in o["courses"]}
    )
    sp.record("SP212", "passed")
    assert "SP211" in tr.answers_of(tr.send(page, body, option))


def test_an_expected_section_with_no_label_cannot_be_looked_up_in_the_portal():
    world = sp.build_world(source=sp.FORECAST)
    TermSection.objects.filter(pk=world.id_of("SP201", "M1")).update(section="")
    page, body = tr.plan("SP211")
    refusal = refused(page, body, body["alternatives"][0], code="COURSE_NOT_OPEN")
    assert refusal.course == "SP201"


def _withdrawn(section):
    section.delete()


def _moved(section):
    section.meetings.filter(day="MON").update(start_time="15:00", end_time="16:15")


def _a_class_more(section):
    TermSectionMeeting.objects.create(
        term_section=section, day="THU", start_time="08:00", end_time="08:50", building="B1"
    )


def _a_class_less(section):
    section.meetings.filter(day="MON").delete()


def _of_another_course(section):
    TermSection.objects.filter(pk=section.pk).update(course_key="SP301")


def _of_another_programme(section):
    TermSectionProgram.objects.filter(term_section=section).update(program="ZZZ")


def _for_the_other_cohort(section):
    TermSection.objects.filter(pk=section.pk).update(section="F2")


SECTION_EVENTS = (
    _withdrawn,
    _moved,
    _a_class_more,
    _a_class_less,
    _of_another_course,
    _of_another_programme,
    _for_the_other_cohort,
)


@pytest.mark.parametrize("event", SECTION_EVENTS)
def test_a_section_to_add_that_is_not_as_shown_is_named(world, event):
    page, body = tr.plan("SP211")
    option = tr.option_with(body, SP211="M2")
    event(world.sections["SP211", "M2"])
    assert refused(page, body, option, code="SECTION_CHANGED").course == "SP211"


@pytest.mark.parametrize("event", [_withdrawn, _moved, _of_another_programme])
def test_a_section_to_move_to_that_is_not_as_shown_is_named(world, event):
    page, body = tr.plan(any_section=["SP202"])
    option = tr.option_with(body, SP202="M2")
    event(world.sections["SP202", "M2"])
    assert refused(page, body, option, code="SECTION_CHANGED").course == "SP202"


def _section_moved(world):
    _moved(world.sections["SP211", "M2"])


@pytest.mark.parametrize("event", [_section_moved, _passed_since])
def test_timetables_that_name_what_is_no_longer_so_are_not_shown_again(world, event):
    """The student is told to show the timetables again. With no choice changed the server hands
    back the ones it has, and each of those would only be refused again."""
    page, body = tr.plan("SP211")
    code = "SECTION_CHANGED" if event is _section_moved else "COURSE_NOT_OPEN"
    event(world)
    refused(page, body, tr.option_with(body, SP211="M2"), code=code)
    now = page.read()
    assert (now["alternatives"], now["draft"]["version"]) == ([], body["draft"]["version"] + 1)
    assert page.draft.course_codes == ["SP211"]
    again = page.build()
    if event is _section_moved:
        case = tr.send(page, again, tr.option_with(again, SP211="M2"))
        assert change_of(case, "SP211").to_meetings == times(
            (("MON", "15:00", "16:15"), ("WED", "10:30", "11:45"))
        )
    else:
        shown = {c["course_code"] for o in again["alternatives"] for c in o["courses"]}
        assert "SP211" not in shown


def test_a_refusal_for_any_other_reason_leaves_the_timetables_on_the_page(world, settings):
    page, body = tr.plan("SP211")
    before = page.draft
    refused(page, body, {"key": "made-up"}, code="PLAN_CHANGED")
    settings.TIMETABLE_REQUESTS_ACCEPTING = False
    refused(page, body, body["alternatives"][0], code="NOT_ACCEPTING")
    settings.TIMETABLE_REQUESTS_ACCEPTING = True
    tr.send(page, body, body["alternatives"][0])
    refused(page, body, body["alternatives"][0], code="ALREADY_OPEN")
    assert model_to_dict(page.draft) == model_to_dict(before)
    assert page.read()["alternatives"] == body["alternatives"]


def test_timetables_made_since_are_not_the_ones_forgotten(world):
    """Another window made new ones between the reading and the refusal."""
    page, _ = tr.plan("SP211")
    read = page.draft
    page.save("SP211", drop=["SP203"])
    page.build()
    newer = page.draft
    planner_drafts.forget_generation(read)
    assert model_to_dict(page.draft) == model_to_dict(newer)


def test_a_change_to_a_section_of_another_timetable_is_no_obstacle(world):
    page, body = tr.plan("SP211")
    option = tr.option_with(body, SP211="M1")
    _withdrawn(world.sections["SP211", "M2"])
    assert kinds(tr.send(page, body, option)) == [("ADD", "SP211", "", "M1")]


def test_a_held_section_of_another_programme_stays_the_students(world):
    """A department registers a student in a section it opened for others. Kept, it is no change."""
    page, body = tr.plan("SP211", any_section=["SP201"])
    _of_another_programme(world.sections["SP201", "M1"])
    case = tr.send(page, body, tr.option_with(body, SP211="", SP201="M1"))
    assert [row[1] for row in kinds(case)] == ["SP211"]


@pytest.mark.parametrize("draft_id", ["theirs", "not-an-id", None])
def test_only_the_students_own_draft_can_be_sent(world, draft_id):
    page, body = tr.plan("SP211")
    before = everything()
    with pytest.raises(Http404):
        requests.send(
            student_id=sp.OTHER_SID,
            draft_id=page.draft_id if draft_id == "theirs" else draft_id,
            option_key=body["alternatives"][0]["key"],
            draft_version=body["draft"]["version"],
        )
    assert everything() == before


# ── how many ─────────────────────────────────────────────────────


def _send_and_withdraw(page, body, now) -> None:
    case = tr.send(page, body, body["alternatives"][0], now=now)
    requests.withdraw(student_id=sp.SID, reference=case.reference, now=now)


def test_five_an_hour_can_be_sent(world):
    page, body = tr.plan("SP211")
    now = timezone.now()
    for _ in range(5):
        _send_and_withdraw(page, body, now)
    refusal = refused(page, body, body["alternatives"][0], code="RATE_LIMITED", status=429, now=now)
    assert 0 < refusal.retry_after <= 3601
    assert tr.send(page, body, body["alternatives"][0], now=now + timedelta(hours=2))


def test_ten_a_day_can_be_sent(world):
    page, body = tr.plan("SP211")
    now = timezone.now()
    for turn in range(10):
        _send_and_withdraw(page, body, now + timedelta(hours=2 * turn))
    refusal = refused(
        page,
        body,
        body["alternatives"][0],
        code="RATE_LIMITED",
        status=429,
        now=now + timedelta(hours=20),
    )
    assert refusal.retry_after > 3601, "the day's allowance, not the hour's"


# ── one open request ─────────────────────────────────────────────


@pytest.mark.parametrize("status", [S.SUBMITTED, S.IN_REVIEW, S.NEEDS_INFORMATION, S.FORWARDED])
def test_an_open_request_stops_a_second_one_and_is_named(world, status):
    page, body = tr.plan("SP211")
    case = tr.send(page, body, body["alternatives"][0])
    TimetableRequest.objects.update(status=status)
    refusal = refused(page, body, body["alternatives"][0], code="ALREADY_OPEN")
    assert refusal.reference == case.reference


def test_an_open_request_is_told_of_before_anything_about_the_plan(world):
    page, body = tr.plan("SP211")
    tr.send(page, body, body["alternatives"][0])
    PlannerDraft.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    refused(page, body, body["alternatives"][0], code="ALREADY_OPEN")


def test_an_open_request_of_another_student_or_term_is_no_obstacle(world):
    first = tr.sent_request("SP211")
    assert tr.sent_request("SP211", sid=sp.OTHER_SID).status == S.SUBMITTED
    TimetableRequest.objects.filter(pk=first.pk).update(term="2")
    assert tr.sent_request("SP211").status == S.SUBMITTED


def test_of_two_presses_at_once_one_is_made_and_the_other_is_told(world, monkeypatch):
    """Both looked before either wrote, which one connection cannot do: the look is blinded once."""
    page, body = tr.plan("SP211")
    case = tr.send(page, body, body["alternatives"][0])
    looked, look = [], requests.open_request

    def blind_the_first_time(*args):
        looked.append(args)
        return look(*args) if len(looked) > 1 else None

    monkeypatch.setattr(requests, "open_request", blind_the_first_time)
    refusal = refused(page, body, body["alternatives"][0], code="ALREADY_OPEN", note="again")
    assert (len(looked), refusal.reference) == (2, case.reference)


# ── sending again ────────────────────────────────────────────────


def _finished(world) -> tuple[Any, dict, TimetableRequest]:
    people = tr.make_people()
    page, body = tr.plan("SP211")
    case = tr.send(page, body, body["alternatives"][0])
    tr.finish(case, people.advisor, SP211="DONE")
    assert case.status == S.FINISHED
    return page, body, case


def test_another_timetable_takes_the_place_of_a_finished_one(world):
    page, body, old = _finished(world)
    version, now = old.version, timezone.now()
    new = tr.send(page, body, body["alternatives"][0], now=now)
    old.refresh_from_db()
    assert (old.status, old.close_reason, old.closed_at) == (S.CLOSED, "REPLACED", now)
    assert old.version == version + 1
    last = old.events.last()
    assert (last.kind, last.from_value, last.to_value) == ("REPLACED", "FINISHED", "CLOSED")
    assert (new.status, new.reference != old.reference) == (S.SUBMITTED, True)


def test_a_finished_request_of_another_term_is_left_alone(world):
    page, body, old = _finished(world)
    TimetableRequest.objects.update(term="2")
    tr.send(page, body, body["alternatives"][0])
    old.refresh_from_db()
    assert old.status == S.FINISHED


def test_a_refused_send_leaves_the_finished_request_as_it_was(world):
    page, body, _old = _finished(world)
    now = timezone.now()
    RateLimitBucket.objects.update(count=99, window_start=now)
    refused(page, body, body["alternatives"][0], code="RATE_LIMITED", status=429, now=now)


@pytest.mark.parametrize("ending", ["withdrawn", "confirmed"])
def test_a_request_already_over_is_not_touched_by_the_next(world, ending):
    if ending == "withdrawn":
        page, body = tr.plan("SP211")
        old = tr.send(page, body, body["alternatives"][0])
        requests.withdraw(student_id=sp.SID, reference=old.reference)
    else:
        page, body, old = _finished(world)
        old.refresh_from_db()
        requests.confirm(student_id=sp.SID, reference=old.reference, version=old.version)
    old.refresh_from_db()
    before = model_to_dict(old), old.events.count()
    tr.send(page, body, body["alternatives"][0])
    old.refresh_from_db()
    assert (model_to_dict(old), old.events.count()) == before


# ── the reference number ─────────────────────────────────────────


def test_requests_are_numbered_in_one_series_for_the_year(world):
    year = timezone.now().year
    TimetableRequestCounter.objects.create(year=year - 1, last_number=70)
    references = [tr.sent_request("SP211", sid=sid).reference for sid in (sp.SID, sp.OTHER_SID)]
    assert references == [f"TTR-{year}-00001", f"TTR-{year}-00002"]


# ── the note ─────────────────────────────────────────────────────


def test_a_note_is_the_students_first_message(world):
    case = tr.sent_request("SP211", note="  رجاء قبل الأحد\nthank you  ")
    message = case.messages.get()
    assert message.body == "رجاء قبل الأحد\nthank you"
    assert (message.audience, message.author_kind) == ("STUDENT_VISIBLE", "STUDENT")


@pytest.mark.parametrize("note", ["", "   \n\t ", None, chr(0x200B)])
def test_a_note_that_says_nothing_is_no_message(world, note):
    page, body = tr.plan("SP211")
    assert not tr.send(page, body, body["alternatives"][0], note=note).messages.exists()


def test_a_note_of_a_thousand_characters_is_kept_whole(world):
    assert tr.sent_request("SP211", note="ع" * 1000).messages.get().body == "ع" * 1000


@pytest.mark.parametrize(
    ("note", "code"),
    [
        ("ع" * 1001, "BODY_TOO_LONG"),
        (f"before{NUL}after", "BODY_INVALID"),
        (f"before{chr(0xD800)}", "BODY_INVALID"),
    ],
    ids=["too long", "a NUL", "half a character"],
)
def test_a_note_that_cannot_be_kept_is_refused_with_the_request(world, note, code):
    page, body = tr.plan("SP211")
    refused(page, body, body["alternatives"][0], code=code, status=400, note=note)


# ── a course in two sections, a course only expected ─────────────


def test_a_lecture_and_its_lab_are_one_course_to_register(world):
    StudentTermSection.objects.update(source=sp.FORECAST)
    hold_a_lab("SP201", source=sp.FORECAST)
    page, body = tr.plan("SP211")
    case = tr.send(page, body, tr.option_with(body, SP211=""))
    change = change_of(case, "SP201")
    assert (change.kind, change.to_section) == ("ADD", "M1 + ML1")


def test_a_lab_whose_hour_is_given_away_is_asked_for_as_a_change(world):
    world.sections["SP211", "M2"].delete()
    hold_a_lab("SP201", (("SUN", "10:30", "11:45"),))
    page, body = tr.plan("SP211", any_section=["SP201"])
    case = tr.send(page, body, tr.option_with(body, SP211="M1", SP201="M1"))
    assert "SP201" in tr.answers_of(case)


def test_an_expected_timetable_can_be_asked_for_as_it_is():
    """Nobody has registered it, so all of it is to be registered."""
    sp.build_world(source=sp.FORECAST)
    page, body = tr.plan()
    (option,) = body["alternatives"]
    assert {course["change"] for course in option["courses"]} == {"same"}
    case = tr.send(page, body, option)
    assert sorted(kinds(case)) == [("ADD", code, "", label) for code, label in sp.HELD]


def test_a_registered_timetable_is_never_offered_as_one_to_ask_for(world):
    _page, body = tr.plan(any_section=["SP202"])
    asked = [{c["course_code"]: c["section"] for c in o["courses"]} for o in body["alternatives"]]
    assert asked and dict(sp.HELD) not in asked


@pytest.mark.parametrize(
    ("before", "after"),
    [(sp.FORECAST, sp.REGISTERED), (sp.REGISTERED, sp.FORECAST)],
    ids=["registered since", "no longer registered"],
)
def test_a_registration_that_came_or_went_in_the_same_sections_is_a_change(before, after):
    """The page listed other changes than the ones that would be sent."""
    sp.build_world(source=before)
    StudentCourse.objects.filter(status="studying").delete()
    page, body = tr.plan("SP211")
    StudentTermSection.objects.update(source=after)
    refused(page, body, body["alternatives"][0], code="REGISTRATION_CHANGED")


def test_a_section_that_took_another_label_is_not_the_one_shown(world):
    """The row now belongs to M7, at the same times. There is no M2 left to register."""
    page, body = tr.plan("SP211")
    option = tr.option_with(body, SP211="M2")
    TermSection.objects.filter(pk=world.id_of("SP211", "M2")).update(section="M7")
    assert refused(page, body, option, code="SECTION_CHANGED").course == "SP211"


def test_an_expected_section_closed_to_the_student_is_refused_by_name():
    world = sp.build_world(source=sp.FORECAST)
    page, body = tr.plan("SP211")
    _of_another_programme(world.sections["SP201", "M1"])
    refusal = refused(page, body, body["alternatives"][0], code="SECTION_CHANGED")
    assert refusal.course == "SP201"


def _passed(code: str) -> None:
    sp.record(code, "passed")


def _needs_what_is_not_passed(code: str) -> None:
    Prerequisite.objects.create(
        program=sp.PROGRAM, course_code=code, prerequisite_course_code="SP302"
    )


@pytest.mark.parametrize("event", [_passed, _needs_what_is_not_passed])
def test_an_expected_course_the_student_may_not_take_is_refused_by_name(event):
    """The planner asks this of the courses they add; here every course is one to register."""
    sp.build_world(source=sp.FORECAST)
    page, body = tr.plan("SP211")
    event("SP201")
    refusal = refused(page, body, body["alternatives"][0], code="COURSE_NOT_OPEN")
    assert refusal.course == "SP201"


def test_a_registered_course_is_not_asked_whether_it_may_be_taken(world):
    """The portal let the student in, whatever this record says."""
    page, body = tr.plan("SP211")
    _needs_what_is_not_passed("SP201")
    assert {row[1] for row in kinds(tr.send(page, body, body["alternatives"][0]))} == {"SP211"}


def test_an_expected_course_without_times_is_asked_for_without_times():
    world = sp.build_world(source=sp.FORECAST)
    TermSectionMeeting.objects.filter(term_section=world.sections["SP203", "M1"]).delete()
    change = change_of(tr.sent_request("SP211"), "SP203")
    assert (change.kind, change.to_section, change.to_meetings) == ("ADD", "M1", [])


def test_a_course_that_left_the_plan_is_named(world):
    page, body = tr.plan("SP211")
    ProgrammeRequirement.objects.filter(course_code="SP211").delete()
    refusal = refused(page, body, body["alternatives"][0], code="COURSE_NOT_OPEN")
    assert refusal.course == "SP211"


@pytest.mark.parametrize("event", [_withdrawn, _of_another_course, _of_another_programme])
def test_a_section_the_student_fixed_is_refused_like_any_other(world, event):
    page, body = tr.plan("SP211", pins={"SP211": world.id_of("SP211", "M2")})
    event(world.sections["SP211", "M2"])
    refusal = refused(page, body, body["alternatives"][0], code="SECTION_CHANGED")
    assert refusal.course == "SP211"


def test_a_studied_course_with_an_expected_section_is_asked_for_and_the_advisor_is_told():
    """The registrar has SP201 with no section on file, and only the forecast names one. Whether
    it is the section the student is in is not known, so it is asked for."""
    sp.build_world(source=sp.FORECAST)
    sp.record("SP201", "studying")
    case = tr.sent_request("SP211")
    assert ("ADD", "SP201", "", "M1") in kinds(case)
    assert checks.check(case).problems == (checks.Problem(checks.REGISTERED_SINCE, "SP201", ""),)


def test_each_class_of_a_course_says_for_itself_whether_it_is_online(world):
    hold_a_lab("SP203")
    case = tr.sent_request("SP211")
    asked, held = (
        [m for m in week["meetings"] if m["code"] == "SP203"] for week in (case.asked, case.held)
    )
    assert [m["online"] for m in held] == [False, True]
    assert asked == held


def test_two_sections_without_a_label_are_not_taken_for_one(world):
    """There is no section to name to the advisor, so the move is refused, not left out."""
    without_a_section_on_file(world, "SP202")
    world.sections["SP202", "M2"].delete()
    TermSection.objects.filter(pk=world.id_of("SP202", "M1")).update(section="")
    page, body = tr.plan("SP211", any_section=["SP202"])
    refusal = refused(page, body, tr.option_with(body, SP211=""), code="COURSE_NOT_OPEN")
    assert refusal.course == "SP202"
