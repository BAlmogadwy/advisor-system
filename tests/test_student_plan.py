"""The student planner's rules, from the request a page sends to the answer it draws.

A student starts from the courses they hold, says what is to change, and compares the weeks that
come out. Every rule here is asked for at the endpoint the page uses, over real rows and the real
solver (tests/student_planner_support.py describes the plan), because the page trusts what it is
told: it holds no second copy of any of them.
"""

from __future__ import annotations

import itertools
import json
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import (
    ElectiveCourse,
    PlannerDraft,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermElective,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services import elective_rows_taken, planner_drafts, student_plan_page
from core.services.academic_settings import save_defaults
from core.services.student_plan import HeldCourse, StudentPlan, read_plan
from tests import student_planner_support as sp
from tests.electives_support import map_elective
from tests.section_terms import offer_again

pytestmark = pytest.mark.django_db


class Page:
    """What the page does, in the page's own requests."""

    def __init__(self, client, draft_id: str) -> None:
        self.client = client
        self.draft_id = draft_id

    def _url(self, name: str) -> str:
        return reverse(name, args=[self.draft_id])

    def read(self) -> dict:
        response = self.client.get(self._url("planner_draft_detail"))
        assert response.status_code == 200, response.content
        return response.json()

    def post(self, name: str, payload: dict | None = None):
        return self.client.post(
            self._url(name), data=json.dumps(payload or {}), content_type="application/json"
        )

    def save(self, *add: str, pins=None, any_section=(), drop=()) -> dict:
        response = self.post(
            "planner_draft_edit",
            {
                "course_codes": list(add),
                "fixed_sections": pins or {},
                "open_courses": list(any_section),
                "dropped_courses": list(drop),
                "keep_current_sections": True,
            },
        )
        assert response.status_code == 200, response.content
        return response.json()

    def build(self, **asked) -> dict:
        response = self.post("planner_draft_generate", asked)
        assert response.status_code == 200, response.content
        return response.json()

    @property
    def draft(self) -> PlannerDraft:
        return PlannerDraft.objects.get(pk=self.draft_id)


def open_page(sid: int = sp.SID) -> Page:
    client = sp.student_client(sid)
    response = client.get(reverse("student_planner_start"))
    assert response.status_code == 302, response.content
    return Page(client, response.url.rstrip("/").split("/")[-1])


@pytest.fixture
def world():
    return sp.build_world()


@pytest.fixture
def page(world) -> Page:
    return open_page()


def courses_of(option: dict) -> dict[str, tuple[str, str]]:
    return {row["course_code"]: (row["section"], row["change"]) for row in option["courses"]}


def held_of(body: dict) -> dict[str, dict]:
    return {row["course_code"]: row for row in body["workspace"]["plan"]["held"]}


def catalogue_of(body: dict) -> dict[str, dict]:
    return {row["course_code"]: row for row in body["workspace"]["catalog"]}


# ── the plan a student starts from ───────────────────────────────


def test_the_planner_opens_with_the_held_courses_and_nothing_added(page):
    """It used to fill the list with recommended courses the student never chose."""
    body = page.read()
    assert body["draft"]["requested"] == []
    assert body["alternatives"] == []
    held = held_of(body)
    assert {code: row["choice"] for code, row in held.items()} == dict.fromkeys(
        ("SP201", "SP202", "SP203"), "keep"
    )
    assert held["SP202"]["section"] == "M1"
    assert held["SP202"]["registered"] is True
    assert body["workspace"]["timetable_kind"] == "REGISTERED"
    assert body["workspace"]["plan"]["held_hours"] == 8


def test_coming_back_finds_the_same_plan(page):
    """The menu item made a new draft each time, so looking at another page threw the work away."""
    page.save("SP211", any_section=["SP202"])
    again = page.client.get(reverse("student_planner_start"))
    assert again.url == reverse("student_planner_page", args=[page.draft_id])
    # The older address of the same door.
    assert page.client.get(reverse("student_timetable_start")).url == again.url
    body = page.read()
    assert [row["course_code"] for row in body["draft"]["requested"]] == ["SP211"]
    assert held_of(body)["SP202"]["choice"] == "any"


def test_an_expired_plan_is_followed_by_a_new_one(page):
    PlannerDraft.objects.filter(pk=page.draft_id).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    again = page.client.get(reverse("student_planner_start"))
    assert again.url != reverse("student_planner_page", args=[page.draft_id])


def test_the_plan_of_another_term_is_not_reopened(page):
    save_defaults(1448, 2, 1448, 1)
    again = page.client.get(reverse("student_planner_start"))
    assert again.url != reverse("student_planner_page", args=[page.draft_id])


def test_what_is_held_is_read_now_and_never_copied_into_the_plan(world, page):
    """A registration that moves after the plan was made moves the plan with it."""
    page.save("SP211", drop=["SP203"])
    row = StudentTermSection.objects.get(term_section=world.sections["SP202", "M1"])
    row.term_section = world.sections["SP202", "M2"]
    row.save()
    assert held_of(page.read())["SP202"]["section"] == "M2"


def test_a_forecast_is_never_called_a_registration():
    sp.build_world(source=sp.FORECAST)
    body = open_page().read()
    assert body["workspace"]["timetable_kind"] == "EXPECTED_PLAN"
    assert {row["registered"] for row in body["workspace"]["plan"]["held"]} == {False}


def test_a_registered_course_beside_a_forecast_does_not_make_it_a_registration():
    """The record can say a course is being studied while the term has only a forecast. That
    mixture was no kind the page knew, and opening the planner was a server error."""
    sp.build_world(source=sp.FORECAST, held=(("SP201", "M1"),))
    sp.record("SP212", "studying")
    body = open_page().read()
    held = held_of(body)
    assert {code: row["registered"] for code, row in held.items()} == {
        "SP201": False,
        "SP212": True,
    }
    assert body["workspace"]["timetable_kind"] == "EXPECTED_PLAN"


def test_a_student_with_no_courses_starts_with_an_empty_plan():
    sp.build_world(source=None)
    body = open_page().read()
    assert body["workspace"]["timetable_kind"] == "EMPTY"
    assert body["workspace"]["plan"]["held"] == []
    assert body["workspace"]["plan"]["held_week"] == {
        "days_on_campus": 0,
        "days": [],
        "earliest_start": None,
        "latest_end": None,
    }
    # As things stand is not a timetable, so there is no date to compare with.
    assert body["workspace"]["graduation"] is None


def test_a_registered_course_with_no_section_on_file_still_uses_its_hours(world):
    """Leaving it out offered room the student does not have."""
    StudentTermSection.objects.filter(term_section=world.sections["SP202", "M1"]).delete()
    body = open_page().read()
    row = held_of(body)["SP202"]
    assert (row["section"], row["section_ids"], row["meetings"], row["credits"]) == ("", [], [], 3)
    assert body["workspace"]["plan"]["held_hours"] == 8


def test_rebuilding_the_week_leaves_a_course_with_no_section_on_file_alone(world):
    """It may have none to take, and a build that has to place it finds nothing at all."""
    StudentTermSection.objects.filter(term_section=world.sections["SP202", "M1"]).delete()
    TermSection.objects.filter(course_key="SP202").delete()
    page = open_page()
    PlannerDraft.objects.update(keep_current_sections=False)
    choices = {code: row["choice"] for code, row in held_of(page.read()).items()}
    assert choices == {"SP201": "any", "SP202": "keep", "SP203": "any"}

    page.save("SP211", any_section=["SP201", "SP203"])
    assert page.build()["alternatives"]


def test_a_student_may_still_ask_for_a_section_where_none_is_on_file(world):
    """Undoing the choice without a word would be worse than any answer to it."""
    StudentTermSection.objects.filter(term_section=world.sections["SP202", "M1"]).delete()
    page = open_page()
    assert held_of(page.save(any_section=["SP202"]))["SP202"]["choice"] == "any"
    built = page.build()["alternatives"]
    assert built and all("SP202" in courses_of(option) for option in built)


@pytest.mark.parametrize("time", ["TBA", "25:00", "8"])
def test_a_held_class_whose_time_cannot_be_read_does_not_break_the_page(world, time):
    """The build places nothing around such a course, so the page shows it without class times."""
    section = world.sections["SP202", "M1"]
    TermSectionMeeting.objects.filter(
        pk=TermSectionMeeting.objects.filter(term_section=section).first().pk
    ).update(start_time=time)
    page = open_page()
    held = held_of(page.read())
    assert held["SP202"]["meetings"] == []
    assert held["SP201"]["meetings"] and held["SP203"]["meetings"]

    page.save("SP211")
    page.build()
    for option in page.read()["alternatives"]:
        assert "SP202" in courses_of(option), "it still counts"
        assert "SP202" not in {meeting["course_code"] for meeting in option["meetings"]}
        assert "SP211" in {meeting["course_code"] for meeting in option["meetings"]}


def test_an_elective_row_beside_its_course_is_not_a_second_registration(world):
    """The registrar marks the plan's row as studied too. It has no hours of its own."""
    ProgrammeRequirement.objects.filter(course_code="SPE1").update(credit_hours=0)
    from core.models import Course

    Course.objects.filter(course_code="SPE1").update(credit_hours=0)
    sp.record("SPE1", "studying")
    assert set(held_of(open_page().read())) == {"SP201", "SP202", "SP203"}


# ── what a student may ask of a course they hold ─────────────────


def test_each_held_course_answers_for_itself(world, page):
    m2 = world.id_of("SP202", "M2")
    held = held_of(page.save(pins={"SP202": m2}, any_section=["SP201"], drop=["SP203"]))
    assert {code: row["choice"] for code, row in held.items()} == {
        "SP201": "any",
        "SP202": "pin",
        "SP203": "drop",
    }
    assert held["SP202"]["fixed_section_id"] == m2


def test_one_course_carries_one_wish(world, page):
    """However many are posted: dropped beats fixed, and fixed beats any section."""
    m2 = world.id_of("SP202", "M2")
    page.save(pins={"SP202": m2}, any_section=["SP202"], drop=["SP202"])
    draft = page.draft
    assert (draft.dropped_courses, draft.open_courses, draft.fixed_sections) == (["SP202"], [], {})

    page.save(pins={"SP202": m2}, any_section=["SP202"])
    draft = page.draft
    assert (draft.dropped_courses, draft.open_courses) == ([], [])
    assert draft.fixed_sections == {"SP202": m2}


def test_fixing_a_course_to_the_section_it_is_in_asks_for_nothing(world, page):
    before = page.draft.version
    body = page.save(pins={"SP202": world.id_of("SP202", "M1")})
    assert held_of(body)["SP202"]["choice"] == "keep"
    assert page.draft.fixed_sections == {}
    assert page.draft.version == before, "nothing was asked for, so nothing changed"


def test_a_course_no_longer_held_cannot_move_or_be_dropped(page):
    """A registration can end between the choice and now. It is left out, not refused."""
    page.save(any_section=["SP212"], drop=["SP211", "NOSUCH"])
    draft = page.draft
    assert (draft.open_courses, draft.dropped_courses) == ([], [])


@pytest.mark.parametrize("name", ["open_courses", "dropped_courses"])
def test_a_malformed_list_is_refused_not_read_as_none(page, name):
    """Reading it as "none" would undo choices the student made."""
    page.save(any_section=["SP202"], drop=["SP203"])
    response = page.post("planner_draft_edit", {"course_codes": [], name: "SP202"})
    assert response.status_code == 400
    draft = page.draft
    assert (draft.open_courses, draft.dropped_courses) == (["SP202"], ["SP203"])


def test_an_edit_that_names_no_held_course_leaves_their_choices(page):
    """An older page knows nothing of them, and must not undo them."""
    page.save(any_section=["SP202"], drop=["SP203"])
    assert page.post("planner_draft_edit", {"course_codes": ["SP211"]}).status_code == 200
    draft = page.draft
    assert (draft.open_courses, draft.dropped_courses) == (["SP202"], ["SP203"])


@pytest.mark.parametrize("change", [{"any_section": ["SP202"]}, {"drop": ["SP203"]}])
def test_a_choice_about_a_held_course_ends_the_timetables_shown(page, change):
    page.save("SP211")
    assert page.build()["alternatives"]
    body = page.save("SP211", **change)
    assert body["alternatives"] == []
    assert body["draft"]["has_current_generation"] is False


def _requested(page: Page) -> list[str]:
    return page.draft.course_codes


def test_a_choice_made_on_an_older_plan_takes_nothing_out(page):
    """The planner posts its whole selection. Made before a course was added in another window,
    that selection would take the course out again without a word."""
    seen = page.read()["draft"]["version"]
    page.client.post(reverse("student_course_to_planner", args=["SP211"]))

    older = {"course_codes": ["SP212"], "version": seen}
    assert page.post("planner_draft_edit", older).status_code == 409
    assert _requested(page) == ["SP211"]

    now = page.read()["draft"]["version"]
    both = {"course_codes": ["SP211", "SP212"], "version": now}
    assert page.post("planner_draft_edit", both).status_code == 200
    assert _requested(page) == ["SP211", "SP212"]


def test_the_same_save_sent_twice_is_no_conflict(page):
    """The answer to the first can be lost on the way back."""
    save = {"course_codes": ["SP211"], "version": page.read()["draft"]["version"]}
    first, second = (page.post("planner_draft_edit", save) for _ in range(2))
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["draft"]["version"] == second.json()["draft"]["version"]


@pytest.mark.parametrize("version", ["1", 1.0, True, [1]])
def test_a_malformed_version_is_refused(page, version):
    response = page.post("planner_draft_edit", {"course_codes": ["SP211"], "version": version})
    assert response.status_code == 400
    assert _requested(page) == []


# ── which courses may be added ───────────────────────────────────


def test_the_list_says_what_may_be_added_and_why_the_rest_may_not(page):
    rows = catalogue_of(page.read())
    assert rows["SP211"]["status"] == "ready"
    assert [section["label"] for section in rows["SP211"]["sections"]] == ["M1", "M2"]
    assert rows["SP213"]["status"] == "offering_unknown"
    assert (rows["SP301"]["status"], rows["SP301"]["missing_prerequisites"]) == (
        "blocked",
        ["SP201"],
    )
    assert rows["SP401"]["missing_prerequisites"] == ["24(HOURS)"]
    assert not {"SP101", "SP102"} & set(rows), "a passed course is nothing to add"


def test_the_next_courses_of_the_plan_come_first(page):
    rows = page.read()["workspace"]["catalog"]
    assert [row["course_code"] for row in rows][:2] == ["SP211", "SP212"]
    assert all(row["recommended"] for row in rows[:2])


def test_a_course_being_studied_opens_nothing_for_the_running_term(page):
    """A course cannot rest on one taken beside it."""
    refused = page.save("SP301")["workspace"]["plan"]["refused"]
    assert refused == [{"course_code": "SP301", "reason": "PREREQUISITES", "missing": ["SP201"]}]


def test_a_course_being_studied_opens_the_term_after_it(world):
    """Planning next term, the running courses are the ones before it."""
    offer_again("1448", "2")
    save_defaults(1448, 2, 1448, 1)
    rows = catalogue_of(open_page().read())
    assert rows["SP301"]["status"] == "ready"
    assert rows["SP302"]["missing_prerequisites"] == ["SP211"], "nobody is taking this one"


def _passed_all(rows: dict[str, dict], *codes: str) -> dict[str, bool]:
    return {code: rows[code]["prerequisites_passed"] for code in codes}


def test_a_prerequisite_being_studied_opens_the_next_term_and_is_not_called_passed(world):
    offer_again("1448", "2")
    save_defaults(1448, 2, 1448, 1)
    rows = catalogue_of(open_page().read())
    assert {rows[code]["status"] for code in ("SP211", "SP212", "SP301")} == {"ready"}
    assert _passed_all(rows, "SP211", "SP212", "SP301", "SP302") == {
        "SP211": True,
        "SP212": True,
        "SP301": False,
        "SP302": False,
    }


def test_the_running_term_says_which_courses_have_every_prerequisite_passed(page):
    assert _passed_all(catalogue_of(page.read()), "SP211", "SP212", "SP301", "SP401") == {
        "SP211": True,
        "SP212": True,
        "SP301": False,
        "SP401": False,
    }


@pytest.mark.parametrize(
    ("source", "missing", "status"),
    [(sp.FORECAST, ["SP201"], "blocked"), (sp.REGISTERED, [], "ready")],
)
def test_an_expected_course_answers_to_its_prerequisites_and_a_registered_one_does_not(
    source, missing, status
):
    """The registrar let the student into the second. Nobody has said that of the first."""
    sp.build_world(source=source, held=(("SP301", "M1"),))
    row = catalogue_of(open_page().read())["SP301"]
    assert (row["held"], row["missing_prerequisites"], row["status"]) == (True, missing, status)
    assert row["prerequisites_passed"] is False


def test_an_expected_course_passed_since_says_so():
    sp.build_world(source=sp.FORECAST, held=(("SP201", "M1"),))
    assert catalogue_of(open_page().read())["SP201"]["passed"] is False
    sp.record("SP201", "passed")
    row = catalogue_of(open_page().read())["SP201"]
    assert (row["held"], row["passed"]) == (True, True)


@pytest.mark.parametrize(("earned", "status"), [(23, "blocked"), (24, "ready")])
def test_a_gate_of_hours_counts_the_hours_earned(world, earned, status):
    Student.objects.filter(student_id=sp.SID).update(total_earned_credits=earned)
    assert catalogue_of(open_page().read())["SP401"]["status"] == status


def test_hours_being_studied_do_not_open_a_gate_of_hours(world):
    Student.objects.filter(student_id=sp.SID).update(
        total_earned_credits=20, current_registered_credits=8
    )
    assert catalogue_of(open_page().read())["SP401"]["status"] == "blocked"


def _name_the_elective(code: str = "SPX41", *, prerequisites: str = "") -> ElectiveCourse:
    elective = ElectiveCourse.objects.create(
        course_code=code,
        course_name="ROBOTICS",
        programme=sp.PROGRAM,
        credit_hours=3,
        prerequisites_csv=prerequisites,
    )
    map_elective(
        programme=sp.PROGRAM,
        placeholder_code="SPE1",
        elective=elective,
        academic_year=sp.YEAR,
        term=int(sp.TERM),
    )
    sp.add_section(code, "M1", (("THU", "09:00", "10:40"),))
    return elective


def test_an_elective_nobody_has_named_is_said_to_be_so(page):
    """The recommendation leaves it out in silence, and the student's own plan has it."""
    row = catalogue_of(page.read())["SPE1"]
    assert (row["unnamed_elective"], row["recommended"], row["sections"]) == (True, True, [])


def test_a_named_elective_is_offered_in_place_of_its_row(world):
    _name_the_elective()
    rows = catalogue_of(open_page().read())
    assert "SPE1" not in rows
    assert (rows["SPX41"]["status"], rows["SPX41"]["elective"]) == ("ready", True)


def test_an_elective_row_of_a_later_term_is_not_mentioned_yet(world):
    ProgrammeRequirement.objects.filter(course_code="SPE1").update(programme_term=5)
    assert "SPE1" not in catalogue_of(open_page().read())


def test_an_elective_answers_to_its_own_prerequisites(world):
    """It is in no programme plan, and reading the plan alone reported it as free to take."""
    _name_the_elective(prerequisites="SP101, SP201")
    assert catalogue_of(open_page().read())["SPX41"]["missing_prerequisites"] == ["SP201"]


def _move_to_a_later_plan() -> str:
    """The student is in a later version of the plan, as AI2 is of AI. It has the same rows."""
    later = f"{sp.PROGRAM}2"
    for rows in (ProgrammeRequirement, Prerequisite):
        for row in rows.objects.filter(program=sp.PROGRAM):
            row.pk, row.program = None, later
            row.save()
    for link in TermSectionProgram.objects.filter(program=sp.PROGRAM):
        TermSectionProgram.objects.create(term_section=link.term_section, program=later)
    Student.objects.filter(student_id=sp.SID).update(program=later)
    return later


def test_a_later_plan_takes_the_electives_of_the_first_and_what_comes_before_them(world):
    """Every student of AI2, CS2 and DS2 could add an elective without its prerequisites."""
    _name_the_elective(prerequisites="SP101, SP201")
    _move_to_a_later_plan()
    row = catalogue_of(open_page().read())["SPX41"]
    assert (row["status"], row["missing_prerequisites"]) == ("blocked", ["SP201"])


def test_what_a_later_plan_says_of_an_elective_itself_comes_first(world):
    _name_the_elective(prerequisites="SP101, SP201")
    later = _move_to_a_later_plan()
    ElectiveCourse.objects.create(
        course_code="SPX41", course_name="ROBOTICS", programme=later, prerequisites_csv="SP101"
    )
    assert catalogue_of(open_page().read())["SPX41"]["missing_prerequisites"] == []


@pytest.mark.parametrize(
    "spelt", [{"programme": f" {sp.PROGRAM.lower()} "}, {"course_code": "spx 41"}]
)
def test_the_catalogue_is_read_however_it_is_spelt(world, spelt):
    """As where the elective is offered from (`ElectiveSelection`)."""
    _name_the_elective(prerequisites="SP101, SP201")
    ElectiveCourse.objects.update(**spelt)
    row = catalogue_of(open_page().read())["SPX41"]
    assert (row["status"], row["missing_prerequisites"]) == ("blocked", ["SP201"])


def test_no_second_elective_is_offered_for_a_row_that_is_taken(world):
    _name_the_elective()
    sp.record("SPE1", "studying")
    assert "SPX41" not in catalogue_of(open_page().read())


def test_a_section_without_complete_times_is_neither_offered_nor_used(world, page):
    """Nothing can be said about its clashes, and the solver liked it best for that."""
    for index, row in enumerate(
        TermSectionMeeting.objects.filter(term_section__course_key="SP211")
    ):
        if index % 2:
            row.start_time = ""
            row.save()
    assert catalogue_of(page.read())["SP211"]["status"] == "offering_unknown"
    page.save("SP211")
    body = page.build()
    assert body["alternatives"] == []
    assert [(row["course_code"], row["why"]) for row in body["unplaced"]] == [
        ("SP211", "no_section")
    ]


def test_a_course_that_may_not_be_added_is_in_no_timetable_and_says_why(page):
    """Whoever put it into the plan: the course's own page, the adviser, or a page left open."""
    page.save("SP211", "SP301")
    body = page.build()
    assert body["alternatives"]
    assert all("SP301" not in courses_of(option) for option in body["alternatives"])
    assert [row["course_code"] for row in body["unplaced"]] == ["SP301"]


def test_a_course_passed_since_is_refused_as_passed(page):
    page.save("SP211")
    sp.record("SP211", "passed")
    body = page.read()
    plan = body["workspace"]["plan"]
    assert plan["refused"] == [{"course_code": "SP211", "reason": "ALREADY_PASSED", "missing": []}]
    assert plan["added"] == []
    # The page still has to name it, to say what became of it.
    assert catalogue_of(body)["SP211"]["course_name"] == "ALGORITHMS II"


# ── hours ────────────────────────────────────────────────────────


def _hold_more(world, count: int) -> None:
    """Registered courses beside the three, each of 4 hours on a day of its own hour."""
    for index in range(count):
        code = f"SP9{index}1"
        sp.add_course(code, hours=4)
        start = 11 + index
        section = sp.add_section(code, "M1", (("THU", f"{start:02d}:00", f"{start:02d}:50"),))
        sp.hold(section)
        sp.record(code, "studying")


def test_the_limit_is_the_terms_and_a_student_over_it_keeps_their_hours(world):
    plan = open_page().read()["workspace"]["plan"]
    assert (plan["limit"], plan["cap"]) == (19, 19)
    _hold_more(world, 3)
    plan = open_page().read()["workspace"]["plan"]
    assert (plan["held_hours"], plan["limit"], plan["cap"]) == (20, 19, 20)


def test_over_the_limit_a_course_can_still_be_exchanged(world):
    """A cap of 19 over a registered 20 refused even one course for another of the same size."""
    _hold_more(world, 3)
    page = open_page()
    page.save("SP211")
    body = page.build()
    assert body["alternatives"] == []
    assert [(row["course_code"], row["why"]) for row in body["unplaced"]] == [("SP211", "limit")]

    page.save("SP211", drop=["SP201"])
    options = page.build()["alternatives"]
    assert options and options[0]["credit_hours"] == 20
    assert options[0]["dropped"] == ["SP201"]


def test_no_limit_is_quoted_for_a_summer_term(world):
    """The bound a build uses then is not a rule this system may tell a student."""
    save_defaults(1448, 3, 1448, 3)
    plan = open_page().read()["workspace"]["plan"]
    assert (plan["limit"], plan["cap"]) == (None, None)


# ── the timetables ───────────────────────────────────────────────


def test_every_timetable_keeps_what_was_not_opened(page):
    page.save("SP211")
    options = page.build()["alternatives"]
    assert options
    for option in options:
        courses = courses_of(option)
        assert {code: courses[code] for code in ("SP201", "SP202", "SP203")} == dict.fromkeys(
            ("SP201", "SP202", "SP203"), ("M1", "same")
        )
        assert courses["SP211"][1] == "added"
        assert option["dropped"] == []


def test_a_course_that_may_move_makes_room(page):
    """SP212 meets only when SP202 does today, so it needs SP202 to take its other section."""
    page.save("SP212")
    body = page.build()
    assert body["alternatives"] == []
    assert [(row["course_code"], row["why"]) for row in body["unplaced"]] == [("SP212", "clash")]

    page.save("SP212", any_section=["SP202"])
    option = page.build()["alternatives"][0]
    assert courses_of(option)["SP202"] == ("M2", "moved")
    assert courses_of(option)["SP212"] == ("M1", "added")
    moved = next(row for row in option["courses"] if row["course_code"] == "SP202")
    assert moved["from_section"] == "M1"


# ── what the student could change, so that a course fits ─────────


def test_a_course_that_does_not_fit_says_which_change_would_let_it_in(world, page):
    """And with that change made, the build has the course."""
    page.save("SP212")
    body = page.build()
    assert body["alternatives"] == []
    (unplaced,) = body["unplaced"]
    assert unplaced["ways"] == [
        {
            "changes": [
                {
                    "course_code": "SP202",
                    "from_section": "M1",
                    "section": "M2",
                    "section_id": world.id_of("SP202", "M2"),
                    "same_times": [],
                    "meetings": [
                        {"day": day, "start": "13:00", "end": "14:15", "online": False}
                        for day in ("MON", "WED")
                    ],
                }
            ],
            "moved": [],
            # SP203 is held online, and Thursday is no day on campus.
            "now": {
                "days_on_campus": 4,
                "earliest_start": "09:00",
                "latest_end": "10:15",
                "idle_minutes": 0,
            },
            "after": {
                "days_on_campus": 4,
                "earliest_start": "09:00",
                "latest_end": "14:15",
                "idle_minutes": 330,
            },
            "also": [],
            "instead_of": [],
        }
    ]
    (change,) = unplaced["ways"][0]["changes"]
    page.save("SP212", pins={change["course_code"]: change["section_id"]})
    body = page.build()
    assert body["unplaced"] == []
    assert courses_of(body["alternatives"][0]) == {
        "SP201": ("M1", "same"),
        "SP202": ("M2", "moved"),
        "SP203": ("M1", "same"),
        "SP212": ("M1", "added"),
    }


@pytest.fixture
def one_or_the_other(page) -> Page:
    """SP212 and SP214 clash. With SP202 out of the way one of them fits, and the week with SP214
    is the easier one: it leaves less time between classes."""
    sp.add_course("SP214")
    sp.add_section("SP214", "M1", (("MON", "09:30", "10:45"), ("WED", "09:30", "10:45")))
    page.save("SP212", "SP214")
    return page


def left_out_of(body: dict) -> list[tuple[str, ...]]:
    """What the timetables leave out, in the order they are shown, each once in a row."""
    each = [tuple(row["course_code"] for row in o["left_out"]) for o in body["alternatives"]]
    return [codes for codes, _ in itertools.groupby(each)]


def try_a_change(page: Page, code: str, *added: str) -> dict:
    """Press the page's button beside a course: fix what it would change, and ask again."""
    ((way,),) = [row["ways"] for row in page.build()["unplaced"] if row["course_code"] == code]
    page.save(*added, pins={c["course_code"]: c["section_id"] for c in way["changes"]})
    return page.build(with_course=code)


@pytest.mark.parametrize(("tried", "other"), [("SP212", "SP214"), ("SP214", "SP212")])
def test_a_change_tried_for_a_course_shows_the_timetables_with_it_first(
    one_or_the_other, tried, other
):
    """Whichever of the two the builder would take by itself. The other one is a choice too, and
    a page that made timetables with the first only would say that nothing lets the other in."""
    page = one_or_the_other
    body = try_a_change(page, tried, "SP212", "SP214")
    assert left_out_of(body) == [(other,), (tried,)]
    assert body["unplaced"] == []
    assert {courses_of(option)["SP202"] for option in body["alternatives"]} == {("M2", "moved")}
    # Coming back to the page, or asking for them once more, shows the same ones.
    assert page.read()["alternatives"] == page.build()["alternatives"] == body["alternatives"]


def test_a_timetable_that_only_lacks_the_course_is_not_shown_beside_those_with_it(page):
    page.save("SP211", "SP212")
    body = try_a_change(page, "SP212", "SP211", "SP212")
    assert left_out_of(body)[0] == ()
    assert not any("SP212" in codes for codes in left_out_of(body))
    # Asked for as always, the same plan also gives timetables without it.
    pins = page.draft.fixed_sections
    page.save("SP212", pins=pins)
    page.save("SP211", "SP212", pins=pins)
    assert ("SP212",) in left_out_of(page.build())


def test_every_timetable_with_the_course_is_shown_and_what_they_lack_beside_them():
    def made(*timetables: str, unplaced: str = "") -> dict:
        """One letter is a course. A number tells two timetables of the same courses apart."""
        return {
            "alternatives": [
                {"key": key, "courses": [{"course_code": code} for code in key if code.isalpha()]}
                for key in timetables
            ],
            "unplaced": [{"course_code": code} for code in unplaced],
            "swap_suggestions": [{"beside": timetables}],
        }

    tried = made("HA", "HAEF", unplaced="BCDX")
    always = made("H", "HB", "HBE", "HA", "HA2", "HE", "HCD", "HABE", unplaced="FX")
    both = planner_drafts._with_the_rest("A", tried, always)
    shown = [option["key"] for option in both["alternatives"]]
    assert shown == ["HA", "HAEF", "HA2", "HABE", "HCD"]
    assert both["unplaced"] == [{"course_code": "X"}]
    assert both["swap_suggestions"] == tried["swap_suggestions"]
    assert planner_drafts._with_the_rest("A", made(unplaced="A"), always) == always


@pytest.mark.parametrize(
    "asked",
    [
        "SP212",  # Of the plan, but nothing was changed for it.
        "SP301",  # Of the plan, and refused.
        "SP201",  # Held.
        "SP401",  # Not of the plan.
        "",
        None,
        5,
        ["SP212"],
        {"SP212": 1},
    ],
)
def test_where_no_timetable_can_have_the_course_they_are_made_as_always(page, asked):
    page.save("SP211", "SP212", "SP301")
    options = [set(courses_of(option)) for option in page.build(with_course=asked)["alternatives"]]
    assert options
    assert all(courses == {"SP201", "SP202", "SP203", "SP211"} for courses in options)


def told(ways: list[dict] | None) -> list[str] | None:
    """["SP202 M2 instead of SP214"]: the changes that let a course in, and what goes for it."""

    def read(way: dict) -> str:
        changes = ", ".join(f"{c['course_code']} {c['section']}" for c in way["changes"])
        gone = " or ".join("+".join(courses) for courses in way["instead_of"])
        return f"{changes} instead of {gone}" if gone else changes

    return ways if ways is None else list(map(read, ways))


def told_of(code: str, body: dict) -> tuple[list[str] | None, dict[str, list[str] | None]]:
    """What the page says of a course above the timetables, and beside each that leaves it out, by
    the courses that this one adds."""
    (above,) = [row["ways"] for row in body["unplaced"] if row["course_code"] == code]
    beside = {
        " ".join(c["course_code"] for c in option["courses"] if c["change"] == "added"): told(
            row["ways"]
        )
        for option in body["alternatives"]
        for row in option["left_out"]
        if row["course_code"] == code
    }
    return told(above), beside


def test_what_is_so_beside_them_all_is_said_once_above_them(page):
    page.save("SP211", "SP212")
    body = page.build()
    assert len(body["alternatives"]) > 1
    assert told_of("SP212", body) == (["SP202 M2"], {"SP211": None})
    # Each of them says it by itself, and the page once for them all.
    assert all(option["swap_suggestions"][0]["ways"] for option in page.draft.alternatives)


def test_a_course_that_another_timetable_has_says_its_change_beside_this_one(page):
    """SP214 and SP215 clash, and SP215 has a second section, at the time of SP202. So another
    section of SP202 makes room for both. Each has a timetable, and nothing stands above them."""
    sp.add_course("SP214")
    sp.add_course("SP215")
    sp.add_section("SP214", "M1", (("THU", "08:00", "10:00"),))
    sp.add_section("SP215", "M1", (("THU", "09:00", "10:00"),))
    sp.add_section("SP215", "M2", (("MON", "09:00", "10:15"),))
    page.save("SP214", "SP215")
    body = page.build()
    assert body["unplaced"] == []
    said = [
        (row["course_code"], told(row["ways"]))
        for option in body["alternatives"]
        for row in option["left_out"]
    ]
    assert sorted(said) == [("SP214", ["SP202 M2"]), ("SP215", ["SP202 M2"])]


def test_of_a_course_that_another_timetable_has_nothing_stands_above_them(one_or_the_other):
    body = try_a_change(one_or_the_other, "SP212", "SP212", "SP214")
    assert body["unplaced"] == []
    # They clash with each other, and no change of section decides which one it is.
    assert [row["ways"] for option in body["alternatives"] for row in option["left_out"]] == [
        None
    ] * 2


def test_a_planned_course_that_steps_aside_is_told_apart_from_a_change(world, page):
    # The only other section of SP202 takes the hours of SP211 M2, which is not the student's yet.
    sp.TermSectionMeeting.objects.filter(term_section=world.sections["SP202", "M2"]).update(
        start_time="10:30", end_time="11:45"
    )
    page.save("SP211", "SP212")
    page.build()
    moved = {
        next(c["section"] for c in option["courses"] if c["course_code"] == "SP211"): [
            (c["course_code"], c["section"])
            for c in student_plan_page.ways_in(option["swap_suggestions"])["SP212"][0]["moved"]
        ]
        for option in page.draft.alternatives
    }
    assert moved == {"M1": [], "M2": [("SP211", "M1")]}


def test_that_nothing_helps_is_said_too(world, page):
    world.sections["SP202", "M2"].closed = True
    world.sections["SP202", "M2"].save()
    page.save("SP212")
    assert [row["ways"] for row in page.build()["unplaced"]] == [[]]


@pytest.mark.parametrize("unknown", [("SP212", "M9"), ("SP202", "M9")])
def test_where_a_section_has_no_times_nobody_says_that_nothing_helps(world, page, unknown):
    code, label = unknown
    world.sections["SP202", "M2"].closed = True
    world.sections["SP202", "M2"].save()
    sp.add_section(code, label, ())
    page.save("SP212")
    assert [row["ways"] for row in page.build()["unplaced"]] == [None]


def test_nothing_is_said_of_a_course_that_no_change_of_section_would_let_in(page):
    # No section on file, prerequisites not passed.
    page.save("SP213", "SP301")
    body = page.build()
    assert {row["course_code"]: row["ways"] for row in body["unplaced"]} == dict.fromkeys(
        ("SP213", "SP301")
    )


def test_a_search_that_did_not_end_says_nothing_rather_than_that_nothing_helps():
    ended = {"course_codes": ["AA1"], "complete": True, "ways": []}
    stopped = {"course_codes": ["BB2"], "complete": False, "ways": []}
    assert student_plan_page.ways_in([ended, stopped]) == {"AA1": []}


def _way(to: int, *instead_of: str) -> dict:
    """Another section, where any one of these goes for it: "CC1", or "CC1+DD1" together."""
    return {
        "changes": [{"course_code": "HH1", "section_id": to}],
        "instead_of": [courses.split("+") for courses in instead_of],
    }


@pytest.mark.parametrize(
    ("beside", "above", "left"),
    [
        # Nothing stands above them: the course is in another timetable, or nobody knows.
        (None, None, None),
        ([], None, []),
        ([_way(1)], None, [_way(1)]),
        # The same stands there.
        ([_way(1)], [_way(1)], None),
        ([_way(1), _way(2)], [_way(2), _way(3)], [_way(1)]),
        ([_way(1, "CC1", "DD1")], [_way(1, "DD1", "CC1")], None),
        ([_way(1, "CC1+DD1")], [_way(1, "DD1+CC1")], None),
        # It costs nothing there, so that is the better thing to read.
        ([_way(1, "CC1")], [_way(1)], None),
        # It costs nothing here, or another course.
        ([_way(1)], [_way(1, "CC1")], [_way(1)]),
        ([_way(1, "DD1")], [_way(1, "CC1")], [_way(1, "DD1")]),
        ([_way(1, "CC1+DD1")], [_way(1, "CC1", "DD1")], [_way(1, "CC1+DD1")]),
        # What stands there is all there is to say.
        ([], [_way(1)], None),
        ([], [], None),
        (None, [_way(1)], None),
    ],
)
def test_a_change_is_not_said_twice_unless_it_costs_something_else(beside, above, left):
    assert student_plan_page.left_to_say(beside, above) == left


@pytest.mark.parametrize("shown_first", ["SP214", "SP215"])
def test_what_lets_a_course_in_is_said_of_the_timetable_shown_first(page, shown_first):
    """SP214 and SP215 clash, and SP216 clashes with SP202 and with SP214. So another section of
    SP202 lets it in beside SP215, and only instead of SP214. The builder makes the timetable with
    SP214 first. The page shows first the one that graduates sooner."""
    for code, classes in (
        ("SP214", (("THU", "08:00", "10:00"),)),
        ("SP215", (("THU", "08:00", "09:00"), ("SUN", "14:00", "15:00"))),
        ("SP216", (("MON", "09:00", "10:15"), ("THU", "09:15", "10:15"))),
    ):
        sp.add_course(code, plan_term=8 if code == shown_first == "SP215" else 3)
        sp.add_section(code, "M1", classes)
    page.save("SP214", "SP215", "SP216")
    body = page.build()
    assert "SP214" in {row["course_code"] for row in page.draft.alternatives[0]["courses"]}
    assert shown_first in courses_of(body["alternatives"][0])
    assert (
        told_of("SP216", body)
        == {
            "SP214": (["SP202 M2 instead of SP214"], {"SP214": None, "SP215": ["SP202 M2"]}),
            "SP215": (["SP202 M2"], {"SP214": None, "SP215": None}),
        }[shown_first]
    )


def test_a_course_that_fits_only_instead_of_another_is_said_to_and_can_be_tried(page):
    """SP214 and SP215 fit, and SP216 clashes with SP202 and with SP215. With another section of
    SP202 it fits beside SP214."""
    for code, classes in (
        ("SP214", (("THU", "08:00", "09:00"),)),
        ("SP215", (("SUN", "14:00", "15:00"),)),
        ("SP216", (("MON", "09:00", "10:15"), ("SUN", "14:00", "15:00"))),
    ):
        sp.add_course(code)
        sp.add_section(code, "M1", classes)
    page.save("SP214", "SP215", "SP216")
    instead = ["SP202 M2 instead of SP215"]
    beside = {"SP214 SP215": None, "SP214": ["SP202 M2"], "SP215": None}
    assert told_of("SP216", page.build()) == (instead, beside)

    # Tried, it gives SP216 beside SP214, and after it what there was without it.
    tried = try_a_change(page, "SP216", "SP214", "SP215", "SP216")
    first, *others = [courses_of(option).keys() for option in tried["alternatives"]]
    assert {"SP214", "SP216"} <= first and "SP215" not in first
    assert any({"SP214", "SP215"} <= other for other in others)
    assert tried["unplaced"] == []


def test_a_change_goes_to_the_week_that_is_held_where_that_is_all_there_is_to_show(world, page):
    """SP212 fits in no timetable, and one that changes nothing is not shown beside the week that
    is registered. It is the week that the change is about."""
    page.save("SP212", any_section=["SP203"])
    body = page.build()
    assert body["alternatives"] == [] and page.draft.alternatives
    assert told_of("SP212", body) == (["SP202 M2"], {})


@pytest.mark.parametrize("others", [(), ("SP215", "SP216")])
def test_after_a_try_it_says_what_it_said_of_the_same_timetable_before(page, others):
    """SP217 clashes with SP202, which could change, and with SP214. So it fits instead of SP214,
    also where every timetable is made with SP214 because the student tries that one. For the
    other section of SP214 both SP215 and SP216 would have to go. Nothing lets in SP218."""
    for code, label, *classes in (
        ("SP214", "M1", "TUE 08:00"),
        *([("SP214", "M2", "SUN 14:00", "THU 08:00")] if others else []),
        ("SP215", "M1", "SUN 14:00"),
        ("SP216", "M1", "THU 08:00"),
        ("SP217", "M1", "MON 09:00", "TUE 08:00"),
        ("SP218", "M1", "SUN 09:00"),
    ):
        if label == "M1":
            sp.add_course(code)
        times = tuple((day, start, start[:3] + "50") for day, start in map(str.split, classes))
        sp.add_section(code, label, times)
    page.save("SP214", *others, "SP217", "SP218")
    for asked in ({}, {"with_course": "SP214"}):
        body = page.build(**asked)
        assert {"SP214", *others} <= courses_of(body["alternatives"][0]).keys()
        assert told_of("SP217", body)[0] == ["SP202 M2 instead of SP214"]
        assert told_of("SP218", body)[0] == []


def test_timetables_made_before_there_were_suggestions_still_read(page):
    page.save("SP211", "SP212")
    page.build()
    draft = PlannerDraft.objects.get(pk=page.draft_id)
    for option in draft.alternatives:
        del option["swap_suggestions"]
    del draft.generated_inputs["swap_suggestions"]
    draft.save()
    body = page.read()
    assert body["alternatives"]
    assert [row["ways"] for row in body["unplaced"]] == [None]
    assert [row["ways"] for row in body["alternatives"][0]["left_out"]] == [None]


def test_moving_a_course_is_not_permission_to_lose_it(page):
    """In every timetable, whatever is left out to make them fit."""
    page.save("SP211", "SP212", any_section=["SP201", "SP202", "SP203"])
    options = page.build()["alternatives"]
    assert options
    for option in options:
        assert {"SP201", "SP202", "SP203"} <= set(courses_of(option))


def test_the_held_section_stays_a_choice_whatever_programme_it_was_opened_for(world, page):
    """A department opens a section for one programme and registers another's student in it."""
    own = world.sections["SP202", "M1"]
    TermSectionProgram.objects.filter(term_section=own).update(program="ANOTHER")
    TermSection.objects.filter(pk=world.sections["SP202", "M2"].pk).delete()
    page.save("SP211", any_section=["SP202"])
    options = page.build()["alternatives"]
    assert options
    assert {courses_of(option)["SP202"] for option in options} == {("M1", "same")}


def _hold_a_course_outside_the_plan() -> None:
    from core.models import Course

    Course.objects.create(course_code="COE150", description="GENERAL TOPIC", credit_hours=3)
    sp.hold(sp.add_section("COE150", "M1", (("THU", "09:00", "10:40"),)))
    sp.add_section("COE150", "M2", (("THU", "13:00", "14:40"),))
    sp.record("COE150", "studying")


def test_a_held_course_outside_the_plan_may_move_too(world):
    """The registration itself says the student takes it. No plan has to agree."""
    _hold_a_course_outside_the_plan()
    page = open_page()
    page.save("SP211", any_section=["COE150"])
    options = page.build()["alternatives"]
    assert options
    assert all("COE150" in courses_of(option) for option in options)


def test_a_fixed_section_is_the_only_one_used(world, page):
    page.save(
        "SP211", pins={"SP211": world.id_of("SP211", "M2"), "SP202": world.id_of("SP202", "M2")}
    )
    options = [courses_of(option) for option in page.build()["alternatives"]]
    assert options[0]["SP211"] == ("M2", "added")
    assert {courses["SP211"] for courses in options if "SP211" in courses} == {("M2", "added")}
    assert {courses["SP202"] for courses in options} == {("M2", "moved")}


def test_a_dropped_course_frees_its_time_and_its_hours(page):
    page.save("SP212", drop=["SP202"])
    option = page.build()["alternatives"][0]
    assert option["dropped"] == ["SP202"]
    assert "SP202" not in courses_of(option)
    assert courses_of(option)["SP212"] == ("M1", "added")
    assert option["credit_hours"] == 8


def test_a_timetable_that_changes_nothing_is_not_offered(page):
    """The page shows the held week beside the others already."""
    page.save(any_section=["SP202"])
    options = page.build()["alternatives"]
    assert options
    assert all(any(change != "same" for _, change in courses_of(o).values()) for o in options)


@pytest.mark.parametrize("plan", [{"any_section": ["SP202"]}, {}])
def test_the_page_never_receives_a_teacher_a_room_or_a_count(page, plan):
    # In the second plan SP212 is left out, and the page says what would let it in.
    page.save("SP211", *([] if plan else ["SP212"]), **plan)
    body = json.dumps(page.build(), ensure_ascii=False)
    for private in ("ROOM-77", "TEACHER NAME", "registered_count", "capacity", str(sp.OTHER_SID)):
        assert private not in body, private
    assert '"17"' not in body


# ── when the registration moves underneath ───────────────────────


def _move_the_registration(world) -> None:
    row = StudentTermSection.objects.get(term_section=world.sections["SP202", "M1"])
    row.term_section = world.sections["SP202", "M2"]
    row.save()


def test_timetables_around_an_old_registration_are_withheld(world, page):
    page.save("SP211")
    assert page.build()["alternatives"]
    _move_the_registration(world)
    body = page.read()
    assert body["draft"]["is_stale"] is True
    assert body["alternatives"] == []


def test_asked_again_they_are_made_again(world, page):
    """Serving the old ones left no way out but to change a choice the student had no wish to."""
    page.save("SP211")
    page.build()
    version = page.draft.version
    _move_the_registration(world)
    body = page.build()
    assert body["draft"]["is_stale"] is False
    assert {courses_of(option)["SP202"] for option in body["alternatives"]} == {("M2", "same")}
    assert page.draft.version == version + 1


# ── a choice that is no longer possible ──────────────────────────


def test_a_section_withdrawn_after_it_was_fixed_is_let_go(world, page):
    """The build refuses it, so the page has to hear of it, and what it saves has to work."""
    page.save("SP211", pins={"SP211": world.id_of("SP211", "M1")})
    assert page.read()["draft"]["outdated"] is False
    world.sections["SP211", "M1"].delete()

    assert page.post("planner_draft_generate").status_code == 409
    body = page.read()
    assert body["draft"]["outdated"] is True
    assert body["workspace"]["plan"]["added"] == [
        {"course_code": "SP211", "fixed_section_id": None}
    ]

    assert page.save("SP211")["draft"]["outdated"] is False
    assert {courses_of(o)["SP211"][0] for o in page.build()["alternatives"]} == {"M2"}


def test_a_held_course_fixed_to_a_withdrawn_section_is_kept(world, page):
    page.save("SP211", pins={"SP202": world.id_of("SP202", "M2")})
    world.sections["SP202", "M2"].delete()
    body = page.read()
    assert body["draft"]["outdated"] is True
    assert held_of(body)["SP202"]["choice"] == "keep"


def test_an_elective_withdrawn_after_it_was_added_says_so(world):
    _name_the_elective()
    page = open_page()
    page.save("SPX41", "SP211")
    TermElective.objects.all().delete()
    body = page.read()
    assert body["draft"]["outdated"] is True
    plan = body["workspace"]["plan"]
    assert plan["refused"] == [{"course_code": "SPX41", "reason": "NOT_OFFERED", "missing": []}]
    assert [row["course_code"] for row in plan["added"]] == ["SP211"]


def test_a_course_can_be_added_from_its_page_whatever_became_of_the_plan(world):
    """A refusal about yesterday's choice would answer a question the student is not asking."""
    _name_the_elective()
    page = open_page()
    page.save("SPX41", "SP212", pins={"SP212": world.id_of("SP212", "M1")}, drop=["SP203"])
    TermElective.objects.all().delete()
    world.sections["SP212", "M1"].delete()

    response = page.client.post(reverse("student_course_to_planner", args=["SP211"]))
    assert response.status_code == 302, response.content
    assert response.url == reverse("student_planner_page", args=[page.draft_id])
    draft = page.draft
    assert draft.course_codes == ["SP212", "SP211"]
    assert (draft.fixed_sections, draft.dropped_courses) == ({}, ["SP203"])


def test_a_course_added_from_its_page_joins_the_plan_in_progress(world, page):
    page.save("SP212", pins={"SP212": world.id_of("SP212", "M1")}, any_section=["SP202"])
    page.client.post(reverse("student_course_to_planner", args=["SP211"]))
    draft = page.draft
    assert draft.course_codes == ["SP212", "SP211"]
    assert draft.fixed_sections == {"SP212": world.id_of("SP212", "M1")}
    assert draft.open_courses == ["SP202"]


def _save_in_between(monkeypatch, times: int) -> None:
    """The open planner page saves while a course is being added from the course's own page."""
    read = planner_drafts.read_plan
    waiting = [["SP212"], [], ["SP212"], []][:times]

    def read_then_saved_over(draft):
        plan = read(draft)
        if waiting:
            planner_drafts.edit_draft(
                planner_drafts.latest_draft(sp.SID), course_codes=waiting.pop(0)
            )
        return plan

    monkeypatch.setattr(planner_drafts, "read_plan", read_then_saved_over)


def test_a_course_added_while_the_planner_saves_joins_what_was_saved(page, monkeypatch):
    _save_in_between(monkeypatch, 1)
    page.client.post(reverse("student_course_to_planner", args=["SP211"]))
    assert page.draft.course_codes == ["SP212", "SP211"]


def test_a_plan_that_never_stands_still_is_a_refusal_not_a_loss(page, monkeypatch):
    _save_in_between(monkeypatch, 4)
    response = page.client.post(reverse("student_course_to_planner", args=["SP211"]))
    assert response.status_code == 409
    assert page.draft.course_codes == ["SP212"], "the last save stands as it was made"


def test_a_plan_that_ends_while_a_course_is_being_added_is_a_refusal_on_a_page(page, monkeypatch):
    read = planner_drafts.read_plan

    def read_as_time_runs_out(draft):
        plan = read(draft)
        PlannerDraft.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        return plan

    monkeypatch.setattr(planner_drafts, "read_plan", read_as_time_runs_out)
    response = page.client.post(reverse("student_course_to_planner", args=["SP211"]))
    assert response.status_code == 409
    assert "text/html" in response["Content-Type"]
    assert 'id="cdHeading"' in response.content.decode()


# ── graduation ───────────────────────────────────────────────────


def test_the_page_says_when_the_student_graduates_as_registered_and_with_each_timetable(page):
    """SP211 opens a course a term later, so taking it now ends the plan two terms sooner."""
    page.save("SP211")
    body = page.build()
    held = body["workspace"]["graduation"]
    assert (held["academic_year"], held["term"], held["terms"]) == (1450, 1, 5)
    assert {option["graduation"]["terms"] for option in body["alternatives"]} == {3}
    assert [row["credits"] for row in held["by_term"]] == [8, 3, 11, 3, 3]


def test_what_waiting_costs_is_said_for_the_course_it_is_true_of(page):
    rows = catalogue_of(page.read())
    assert rows["SP211"]["waiting_terms"] == 2
    assert rows["SP212"]["waiting_terms"] == 0


def test_a_course_that_would_not_bring_graduation_nearer_costs_nothing_to_wait_for(
    page, monkeypatch
):
    """The forecast can also say "no change", "unknown", or that a fuller term ends later."""
    effects = {"SP211": -1, "SP212": 0, "SP213": None, "SPE1": 1}

    def forecast(**_kwargs):
        added = {code: {"delta_terms": delta} for code, delta in effects.items()}
        held = {"status": "incomplete", "course_effects": {"added": added}}
        return {"options": {"held": held}}

    monkeypatch.setattr("core.services.planner_graduation.compare_planner_graduation", forecast)
    found = student_plan_page.graduation(read_plan(page.draft), page.draft, [], list(effects))
    assert found["waiting"] == {"SP211": 1}
    assert found["held"] is None, "an unfinished forecast is no date"


def test_a_failed_forecast_costs_the_forecast_and_nothing_else(page, monkeypatch):
    def broken(**_kwargs):
        raise RuntimeError("no forecast today")

    monkeypatch.setattr("core.services.planner_graduation.compare_planner_graduation", broken)
    page.save("SP211")
    body = page.build()
    assert body["alternatives"]
    assert body["workspace"]["graduation"] is None
    assert {option["graduation"] for option in body["alternatives"]} == {None}


# ── the facts beside each week ───────────────────────────────────


def test_an_online_class_is_not_a_day_on_campus(page):
    body = page.read()
    assert body["workspace"]["plan"]["held_week"] == {
        "days_on_campus": 4,
        "days": ["SUN", "MON", "TUE", "WED"],
        "earliest_start": "09:00",
        "latest_end": "10:15",
    }
    assert held_of(body)["SP203"]["meetings"] == [
        {"day": "THU", "start": "19:00", "end": "20:40", "online": True}
    ]
    page.save("SP211")
    option = page.build()["alternatives"][0]
    assert (option["days_on_campus"], option["latest_end"]) == (4, "11:45")
    assert {m["course_code"] for m in option["meetings"] if m["online"]} == {"SP203"}


def test_an_evening_class_on_campus_is_not_taken_for_an_online_one(world):
    """The building says it. The hour never does."""
    TermSectionMeeting.objects.filter(term_section__course_key="SP203").update(building="B1")
    body = open_page().read()
    assert body["workspace"]["plan"]["held_week"]["days_on_campus"] == 5
    assert body["workspace"]["plan"]["held_week"]["latest_end"] == "20:40"


def test_progress_is_counted_in_the_plans_own_hours(page):
    assert page.read()["workspace"]["progress"] == {"done": 7, "total": 35, "gpa": 3.42}


def test_a_first_term_student_has_no_gpa_yet():
    sp.build_world(gpa=0)
    assert open_page().read()["workspace"]["progress"]["gpa"] is None


def test_a_course_taken_outside_the_plan_is_said_to_count_for_its_elective_row(world):
    """The row is not recommended then. Whoever wants it all the same still finds it."""
    sp.add_course("SPFE1", name="FREE ELECTIVE I", kind="Free Elective")
    free = catalogue_of(open_page().read())["SPFE1"]
    assert (free["recommended"], free["counted_by"]) == (True, "")

    _hold_a_course_outside_the_plan()

    free = catalogue_of(open_page().read())["SPFE1"]
    assert (free["recommended"], free["counted_by"]) == (False, "COE150")

    save_defaults(1448, 2, 1448, 1)
    free = catalogue_of(open_page().read())["SPFE1"]
    assert (free["recommended"], free["counted_by"]) == (False, "COE150"), "planning next term"


def test_an_elective_that_is_being_taken_is_not_offered_again(world):
    """COE150 is taken for SPE1. Neither the row nor the course named for it is asked for."""
    assert catalogue_of(open_page().read())["SPE1"]["recommended"]
    _hold_a_course_outside_the_plan()
    assert "SPE1" not in catalogue_of(open_page().read())

    _name_the_elective()
    assert "SPX41" not in catalogue_of(open_page().read())

    StudentTermSection.objects.filter(term_section__course_key="COE150").delete()
    StudentCourse.objects.filter(course__course_code="COE150").delete()
    assert catalogue_of(open_page().read())["SPX41"]["recommended"]


def test_the_page_asks_once_which_electives_are_being_taken(world, monkeypatch):
    """Its list, the electives without a name, its rows and the forecast all need the answer."""
    _hold_a_course_outside_the_plan()
    page = open_page()
    asked, read = [], elective_rows_taken._read
    monkeypatch.setattr(
        elective_rows_taken, "_read", lambda *said: asked.append(said) or read(*said)
    )

    assert "SPE1" not in catalogue_of(page.read())
    assert len(asked) == 1
    page.read()
    assert len(asked) == 2, "the next page asks anew"


# ── the reasons, one by one ──────────────────────────────────────


def _plan(**changes) -> StudentPlan:
    """A held course on SUN and MON at nine, of three hours."""
    held = HeldCourse("AA1", "", 3, "M1", (1,), True)
    rows = tuple(
        {
            "course_code": "AA1",
            "section": "M1",
            "term_section_id": 1,
            "day": day,
            "start_time": "09:00",
            "end_time": "10:15",
        }
        for day in ("SUN", "MON")
    )
    plan = StudentPlan(
        student_id=sp.SID,
        program=sp.PROGRAM,
        side="M",
        rows=rows,
        held={"AA1": held},
        kept=("AA1",),
        movable=(),
        dropped=(),
        added=("BB2",),
        refused=(),
        pins={},
        limit=19,
        held_hours=3,
    )
    return replace(plan, **changes)


def _course(
    *classes: tuple[tuple[str, str, str], ...], credits: int = 3, full: tuple[int, ...] = ()
) -> dict:
    """A course with those sections, 11, 12 and so on. Of ``full`` it is known that no seat is
    left."""
    return {
        "credits": credits,
        "sections": [
            {
                "id": index,
                "free": 0 if index in full else None,
                "full": index in full,
                "meetings": [
                    {"day": day, "start": start, "end": end, "online": False}
                    for day, start, end in meetings
                ],
            }
            for index, meetings in enumerate(classes, 11)
        ],
    }


def _said(why: student_plan_page.LeftOut) -> str:
    """The reason, and the full sections the student could choose all the same."""
    return " ".join([why.reason, *map(str, why.full_sections)])


BUSY = (("SUN", "10:00", "11:00"),)
FREE = (("SUN", "10:15", "11:00"),)
OTHER_DAY = (("TUE", "09:00", "10:15"),)


@pytest.mark.parametrize(
    ("course", "changes", "why"),
    [
        (_course(), {}, "no_section"),
        (_course(FREE, credits=17), {}, "limit"),
        # Hours are said first: moving a course to another time would not help.
        (_course(BUSY, credits=17), {}, "limit"),
        (_course(BUSY), {}, "clash"),
        # A class may start the minute another ends.
        (_course(FREE), {}, "together"),
        (_course(OTHER_DAY), {}, "together"),
        (_course(BUSY, FREE), {}, "together"),
        # Fixed to the section that clashes, the free one does not count.
        (_course(BUSY, FREE), {"pins": {"BB2": 11}}, "clash"),
        (_course(BUSY, FREE), {"pins": {"BB2": 99}}, "no_section"),
        # A course that may move is in nobody's way.
        (_course(BUSY), {"kept": (), "movable": ("AA1",)}, "together"),
        (_course(BUSY), {"kept": (), "dropped": ("AA1",)}, "together"),
        # Without a seat anywhere nothing else matters: neither the hours nor another course.
        # What would fit all the same can be chosen, and nothing where there are no hours for it.
        (_course(FREE, OTHER_DAY, full=(11, 12)), {}, "full 11 12"),
        (_course(BUSY, OTHER_DAY, full=(11, 12)), {}, "full 12"),
        (_course(FREE, credits=17, full=(11,)), {}, "full"),
        (_course(BUSY, full=(11,)), {}, "full"),
        # The one with a seat clashes, the one that fits has none.
        (_course(BUSY, FREE, full=(12,)), {}, "full 12"),
        # No section fits, full or not: a seat would change nothing.
        (_course(BUSY, BUSY, full=(11,)), {}, "clash"),
        # The student chose the full one, so it is looked at like any other.
        (_course(FREE, full=(11,)), {"pins": {"BB2": 11}}, "together"),
        (_course(BUSY, full=(11,)), {"pins": {"BB2": 11}}, "clash"),
    ],
)
def test_the_first_thing_that_rules_a_course_out_is_the_reason_given(course, changes, why):
    assert _said(student_plan_page.why_in_none("BB2", course, _plan(**changes))) == why


@pytest.mark.parametrize(
    ("course", "made_without", "why"),
    [
        # Left aside at the build for want of a seat, and there is one now.
        (_course(BUSY, FREE), (12,), "seat_again"),
        (_course(FREE, OTHER_DAY, full=(12,)), (11, 12), "seat_again"),
        (_course(FREE, OTHER_DAY), (11, 12), "seat_again"),
        # Another one that fits had a seat all along: that was not the reason.
        (_course(FREE, OTHER_DAY), (12,), "together"),
        # It has a seat now and still does not fit.
        (_course(BUSY, FREE, full=(12,)), (11, 12), "full 12"),
        (_course(BUSY, BUSY, full=(11,)), (11, 12), "clash"),
    ],
)
def test_a_seat_that_came_free_after_the_build_is_a_reason_of_its_own(course, made_without, why):
    assert _said(student_plan_page.why_in_none("BB2", course, _plan(), made_without)) == why


def _option(hours: int, *classes: tuple[str, str, str]) -> dict:
    return {
        "key": "k",
        "credit_hours": hours,
        "courses": [{"course_code": "CC3", "section": "M1", "credits": 3, "term_section_id": 31}],
        "meetings": [
            {"course_code": "CC3", "section": "M1", "day": day, "start": start, "end": end}
            for day, start, end in classes
        ],
    }


@pytest.mark.parametrize(
    ("hours", "course", "reason"),
    [
        (6, _course(), "no_section"),
        (17, _course(FREE), "limit"),
        (6, _course(BUSY), "clash"),
        (6, _course(BUSY, FREE), "choice"),
        (17, _course(FREE, full=(11,)), "full"),
        (6, _course(BUSY, FREE, full=(12,)), "full 12"),
        (6, _course(BUSY, BUSY, full=(11,)), "clash"),
        (6, _course(BUSY, FREE, OTHER_DAY, full=(12,)), "seat_again"),
    ],
)
def test_each_timetable_says_why_a_course_is_not_in_it(hours, course, reason):
    compared = student_plan_page.compare_options(
        _plan(held={}, kept=()),
        [_option(hours, ("SUN", "09:00", "10:15"))],
        {"BB2": course},
        {"options": {}},
        # The third had no seat when the timetables were made.
        made_without=(13,),
    )
    (left_out,) = compared[0]["left_out"]
    assert set(left_out) == {"course_code", "reason", "full_sections", "ways"}
    assert (left_out["course_code"], left_out["ways"]) == ("BB2", None)
    why = student_plan_page.LeftOut(left_out["reason"], left_out["full_sections"])
    assert _said(why) == reason


def _ranked(*options: tuple[str, dict, int | None], tried_for: str = "") -> list[str]:
    """The order the page shows them in."""
    compared = student_plan_page.compare_options(
        _plan(held={}, kept=(), added=("CC3", "DD4")),
        [{**option, "key": key} for key, option, _terms in options],
        {"CC3": _course(FREE), "DD4": _course(FREE)},
        {
            "options": {
                key: None if terms is None else {"terms": terms} for key, _option, terms in options
            }
        },
        tried_for=tried_for,
    )
    return [row["option"]["key"] for row in compared]


def test_the_suggested_timetable_is_the_one_with_the_fewest_courses_left_out():
    full = _option(6, ("SUN", "14:00", "15:00"), ("MON", "14:00", "15:00"))
    full["courses"].append(
        {"course_code": "DD4", "section": "M1", "credits": 3, "term_section_id": 41}
    )
    light = _option(3, ("SUN", "09:00", "10:00"))
    assert _ranked(("light", light, 3), ("full", full, 5)) == ["full", "light"]


def test_then_the_one_that_graduates_sooner_and_then_the_easier_week():
    one_day = _option(3, ("SUN", "14:00", "15:00"))
    two_days = _option(3, ("SUN", "09:00", "10:00"), ("MON", "09:00", "10:00"))
    early = _option(3, ("SUN", "09:00", "10:00"))
    gap = _option(3, ("SUN", "08:00", "08:30"), ("SUN", "09:30", "10:00"))
    assert _ranked(("a", one_day, 5), ("b", two_days, 4)) == ["b", "a"]
    assert _ranked(("a", two_days, 4), ("b", one_day, 4)) == ["b", "a"], "fewer days"
    assert _ranked(("a", one_day, 4), ("b", early, 4)) == ["b", "a"], "an earlier last class"
    assert _ranked(("a", gap, 4), ("b", early, 4)) == ["b", "a"], "less idle time"


def test_those_with_the_course_a_change_was_tried_for_come_before_all():
    def without(code: str) -> dict:
        option = _option(3, ("SUN", "09:00", "10:00"))
        option["courses"] = [row for row in option["courses"] if row["course_code"] != code]
        if code != "DD4":
            option["courses"].append({"course_code": "DD4", "section": "M1", "credits": 3})
        return option

    options = ("a", without("CC3"), 3), ("b", without("DD4"), 5)
    assert _ranked(*options) == ["a", "b"], "the earlier graduation"
    assert _ranked(*options, tried_for="CC3") == ["b", "a"]
    assert _ranked(*options, tried_for="DD4") == ["a", "b"]


def test_a_missing_forecast_does_not_decide_the_order():
    one_day = _option(3, ("SUN", "14:00", "15:00"))
    two_days = _option(3, ("SUN", "09:00", "10:00"), ("MON", "09:00", "10:00"))
    assert _ranked(("a", two_days, 2), ("b", one_day, None)) == ["b", "a"]


# ── budgets ──────────────────────────────────────────────────────


def test_saving_choices_does_not_use_up_the_questions_to_the_adviser(page, monkeypatch):
    """The page saves as the student chooses. A few minutes of choosing must cost nothing else."""
    from core import planner_draft_views
    from core.services.rate_limit import PLANNER_EDIT

    charged = []

    def spend(bucket, _subject):
        charged.append(bucket)
        return None

    monkeypatch.setattr(planner_draft_views, "_over_budget", spend)
    page.save("SP211")
    assert charged == [PLANNER_EDIT]


def test_a_plan_older_than_these_choices_still_reads(page):
    """A row written before the columns existed holds NULL in them: nothing was changed."""
    PlannerDraft.objects.filter(pk=page.draft_id).update(open_courses=None, dropped_courses=None)
    body = page.read()
    assert {row["choice"] for row in body["workspace"]["plan"]["held"]} == {"keep"}
    assert page.save("SP211")["draft"]["version"] == body["draft"]["version"] + 1


def test_one_reading_of_the_plan_serves_the_build_and_the_page(page, monkeypatch):
    """The solver is handed what `read_plan` says, not a second spelling of it."""
    seen = []
    real = planner_drafts.build_student_options
    monkeypatch.setattr(
        planner_drafts,
        "build_student_options",
        lambda request: seen.append(request) or real(request),
    )
    page.save("SP211", any_section=["SP202"], drop=["SP203"])
    page.build()
    plan = read_plan(page.draft)
    asked = seen[0]
    assert asked.must_include == plan.added
    assert (asked.held_to_place, asked.held_section_ids) == (plan.movable, plan.movable_section_ids)
    assert {row["course_code"] for row in asked.baseline_override} == set(plan.kept)
    assert asked.max_credits == plan.cap
    assert asked.include_recommendations is False
    assert asked.require_complete_meetings is True


def test_the_week_order_is_the_universitys():
    """Sunday first, and a class in the order it is held, not the order it was recorded."""
    facts = student_plan_page.campus_facts(
        SimpleNamespace(**row).__dict__
        for row in (
            {"day": "MON", "start": "13:00", "end": "14:15", "online": False},
            {"day": "SUN", "start": "10:30", "end": "11:45", "online": False},
            {"day": "SUN", "start": "09:00", "end": "10:15", "online": False},
            {"day": "WED", "start": "19:00", "end": "20:40", "online": True},
        )
    )
    assert facts == {
        "days": ["SUN", "MON"],
        "days_on_campus": 2,
        "earliest_start": "09:00",
        "latest_end": "14:15",
        "idle_minutes": 15,
    }
