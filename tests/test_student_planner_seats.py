"""Full sections in the student's planner: what no timetable takes the student into, what they can
choose all the same, and what is said of it.

The made-up plan of `student_planner_support`, real rows and the real solver. SP202 M1 is held on
Monday and Wednesday at nine, and the only section of SP212 meets at the same time."""

from __future__ import annotations

import pytest

from core.models import PlannerDraft, TermSection
from core.planner_draft_views import UNPLACED_AR
from core.services import days_said, planner_drafts
from core.services.planner_drafts import DraftRejected
from tests import student_planner_support as sp
from tests.test_student_plan import Page, catalogue_of, courses_of, open_page

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    return sp.build_world()


@pytest.fixture
def page(world) -> Page:
    return open_page()


def rows_of(option: dict) -> dict[str, dict]:
    return {row["course_code"]: row for row in option["courses"]}


def sections_of(body: dict, code: str) -> set[str]:
    """In which sections of the course the timetables have it."""
    found = (courses_of(option).get(code) for option in body["alternatives"])
    return {course[0] for course in found if course}


def full(world, *keys: tuple[str, str], days_ago: int | None = 0) -> None:
    """The college's page of today, by which those sections have no seat and the others do."""
    for key, section in world.sections.items():
        sp.seats(section, 25, 25 if key in keys else 21)
    if days_ago is not None:
        sp.upload_seats(days_ago=days_ago)


# ── while nothing is known of the seats ──────────────────────────────────────


@pytest.mark.parametrize("days_ago", [None, 8])
def test_numbers_that_do_not_count_change_nothing(world, page, days_ago):
    """No upload on file, or one that is too old: the timetables of a page without numbers."""
    page.save("SP211", "SP212", any_section=["SP202"])
    without_numbers = page.build()
    built = page.draft.alternatives

    full(world, ("SP211", "M1"), ("SP202", "M2"), days_ago=days_ago)
    planner_drafts.forget_generation(page.draft)
    body = page.build()

    assert page.draft.alternatives == built
    assert page.draft.generated_inputs["without_section_ids"] == []
    assert body["alternatives"] == without_numbers["alternatives"]
    assert body["workspace"]["seats_on"] is None
    assert body["workspace"]["seats_said"] == ""
    for course in body["workspace"]["catalog"]:
        assert {(one["free"], one["full"]) for one in course["sections"]} <= {(None, False)}
    for option in body["alternatives"]:
        assert {(row["free"], row["full"]) for row in option["courses"]} == {(None, False)}


# ── a section without a seat ─────────────────────────────────────────────────


def test_no_timetable_takes_the_student_into_a_full_section(world, page):
    page.save("SP211")
    assert sections_of(page.build(), "SP211") == {"M1", "M2"}

    full(world, ("SP211", "M1"))
    body = page.build()

    assert sections_of(body, "SP211") == {"M2"}
    assert page.draft.generated_inputs["without_section_ids"] == [world.id_of("SP211", "M1")]
    assert all(rows_of(one)["SP211"]["free"] == 4 for one in body["alternatives"])
    day = sp.upload_seats()
    assert body["workspace"]["seats_on"] == day.isoformat()
    assert body["workspace"]["seats_said"] == days_said.day(day, "en")
    offered = catalogue_of(body)["SP211"]["sections"]
    assert [(one["label"], one["free"], one["full"]) for one in offered] == [
        ("M1", 0, True),
        ("M2", 4, False),
    ]


def test_a_full_section_the_student_chose_is_in_the_timetable_and_marked(world, page):
    full(world, ("SP211", "M1"))
    page.save("SP211", pins={"SP211": world.id_of("SP211", "M1")})
    body = page.build()
    assert sections_of(body, "SP211") == {"M1"}
    own = rows_of(body["alternatives"][0])["SP211"]
    assert (own["free"], own["full"]) == (0, True)


def test_a_course_whose_every_section_is_full_says_so_and_which_would_fit(world, page):
    full(world, ("SP211", "M1"), ("SP211", "M2"))
    page.save("SP211")
    body = page.build()
    assert body["alternatives"] == []
    (left_out,) = body["unplaced"]
    assert (left_out["course_code"], left_out["why"]) == ("SP211", "full")
    assert left_out["reason"] == UNPLACED_AR["ALL_SECTIONS_FULL"]
    assert left_out["full_sections"] == [world.id_of("SP211", "M1"), world.id_of("SP211", "M2")]
    # Beside another course the same is said of the timetables there are.
    page.save("SP211", drop=["SP203"])
    (option,) = page.build()["alternatives"]
    (left_out,) = option["left_out"]
    assert (left_out["reason"], len(left_out["full_sections"])) == ("full", 2)


def test_a_full_section_that_would_not_fit_either_is_not_offered(world, page):
    full(world, ("SP212", "M1"))
    page.save("SP212")
    (left_out,) = page.build()["unplaced"]
    assert (left_out["why"], left_out["full_sections"]) == ("full", [])
    # Unless the course it meets may change its section.
    page.save("SP212", any_section=["SP202"])
    (left_out,) = page.build()["unplaced"]
    assert (left_out["why"], left_out["full_sections"]) == ("full", [world.id_of("SP212", "M1")])


def test_no_change_into_a_full_section_is_suggested(world, page):
    page.save("SP212")
    (left_out,) = page.build()["unplaced"]
    (way,) = left_out["ways"]
    assert [change["section"] for change in way["changes"]] == ["M2"]

    # The only other section of SP202 has no seat. That no change helps is not said: this one
    # would, were there a seat in it.
    full(world, ("SP202", "M2"))
    (left_out,) = page.build()["unplaced"]
    assert (left_out["why"], left_out["ways"]) == ("clash", None)


# ── a course the student holds already ───────────────────────────────────────


@pytest.mark.parametrize("any_section", [(), ("SP202",)])
def test_a_registered_student_keeps_their_seat_in_a_full_section(world, page, any_section):
    full(world, ("SP202", "M1"))
    page.save("SP211", any_section=any_section)
    body = page.build()
    assert "M1" in sections_of(body, "SP202")
    for option in body["alternatives"]:
        own = rows_of(option)["SP202"]
        # Of their own seat nothing is said; of another one it is.
        assert (own["free"], own["full"]) == (
            (None, False) if own["section"] == "M1" else (4, False)
        )


def test_a_registered_course_is_not_moved_into_a_full_section(world, page):
    full(world, ("SP202", "M2"))
    page.save("SP211", any_section=["SP202"])
    assert sections_of(page.build(), "SP202") == {"M1"}


def test_an_expected_section_is_no_seat():
    world = sp.build_world(source=sp.FORECAST)
    full(world, ("SP202", "M1"))
    page = open_page()
    # It stays while the student keeps it, and is marked.
    page.save("SP211")
    body = page.build()
    assert sections_of(body, "SP202") == {"M1"}
    assert rows_of(body["alternatives"][0])["SP202"]["full"] is True
    # Free to move, it goes where there is a seat.
    page.save("SP211", any_section=["SP202"])
    body = page.build()
    assert sections_of(body, "SP202") == {"M2"}
    # And where there is none anywhere it stays in the timetable, marked again.
    full(world, ("SP202", "M1"), ("SP202", "M2"))
    body = page.build()
    assert sections_of(body, "SP202") == {"M1", "M2"}
    assert all(rows_of(one)["SP202"]["full"] for one in body["alternatives"])


def test_a_course_in_two_sections_needs_a_seat_in_each():
    """A lecture and its exercises, both only expected."""
    world = sp.build_world(source=sp.FORECAST)
    exercises = sp.add_section("SP202", "M1E", (("THU", "12:00", "12:50"),))
    sp.hold(exercises, source=sp.FORECAST)
    full(world)
    page = open_page()
    # Where the page says nothing of the exercises, nobody knows whether there is a seat.
    for taken, told in ((23, (2, False)), (12, (4, False)), (25, (0, True)), (None, (None, False))):
        sp.seats(exercises, 25, taken)
        page.save("SP211")
        own = rows_of(page.build()["alternatives"][0])["SP202"]
        assert (own["free"], own["full"]) == told, taken
    # Nor where one of the two is closed: it is among no numbers a student is told.
    sp.seats(exercises, 25, 12)
    TermSection.objects.filter(pk=exercises.pk).update(closed=True)
    page.save("SP211")
    own = rows_of(page.build()["alternatives"][0])["SP202"]
    assert (own["section"], own["free"]) == ("M1 + M1E", None)


# ── when the college's page is uploaded again ────────────────────────────────


def test_the_timetables_are_made_again_when_other_sections_are_full(world, page):
    full(world, ("SP211", "M1"))
    page.save("SP211")
    page.build()
    made = page.draft.generated_at

    # Another number of seats, and the same sections full: the same timetables.
    sp.seats(world.sections["SP211", "M2"], 25, 24)
    body = page.build()
    assert page.draft.generated_at == made
    # What is shown with them is always today's number.
    assert rows_of(body["alternatives"][0])["SP211"]["free"] == 1

    full(world, ("SP211", "M2"))
    body = page.build()
    assert page.draft.generated_at > made
    assert sections_of(body, "SP211") == {"M1"}


def test_a_seat_that_is_free_again_is_told_on_the_page_of_the_old_timetables(world, page):
    full(world, ("SP211", "M1"), ("SP211", "M2"))
    page.save("SP211", drop=["SP203"])
    page.build()

    sp.seats(world.sections["SP211", "M2"], 25, 24)
    body = page.read()

    # The registration has not changed, so the timetables are still there.
    assert body["draft"]["is_stale"] is False
    (left_out,) = body["alternatives"][0]["left_out"]
    assert (left_out["reason"], left_out["full_sections"]) == ("seat_again", [])
    assert sections_of(page.build(), "SP211") == {"M2"}


def test_a_section_that_filled_up_since_is_marked_in_the_old_timetables(world, page):
    full(world)
    page.save("SP211", pins={"SP211": world.id_of("SP211", "M2")})
    page.build()
    sp.seats(world.sections["SP211", "M2"], 25, 26)
    own = rows_of(page.read()["alternatives"][0])["SP211"]
    assert (own["free"], own["full"]) == (0, True)


# ── from another page, with the section to take it in ────────────────────────


def draft_of(sid: int = sp.SID) -> PlannerDraft:
    return PlannerDraft.objects.filter(student_id=sid).latest("created_at")


def test_a_course_is_added_in_the_section_that_was_pressed(world):
    chosen = world.id_of("SP211", "M2")
    planner_drafts.add_course(sp.SID, "SP211", str(chosen))
    assert (draft_of().course_codes, draft_of().fixed_sections) == (["SP211"], {"SP211": chosen})
    # Another one of it afterwards: the course is there once, in the last one.
    other = world.id_of("SP211", "M1")
    planner_drafts.add_course(sp.SID, "SP211", other)
    assert (draft_of().course_codes, draft_of().fixed_sections) == (["SP211"], {"SP211": other})
    # And without one it may be in any.
    planner_drafts.add_course(sp.SID, "SP212")
    assert draft_of().course_codes == ["SP211", "SP212"]
    assert draft_of().fixed_sections == {"SP211": other}


@pytest.mark.parametrize("before", [{}, {"any_section": ["SP202"]}, {"drop": ["SP202"]}])
def test_a_course_the_student_holds_moves_to_the_section_and_is_not_added(world, page, before):
    page.save("SP211", **before)
    planner_drafts.add_course(sp.SID, "SP202", world.id_of("SP202", "M2"))
    draft = draft_of()
    assert draft.course_codes == ["SP211"]
    assert draft.fixed_sections == {"SP202": world.id_of("SP202", "M2")}
    assert (draft.open_courses, draft.dropped_courses) == ([], [])


def test_only_a_section_that_is_open_to_the_student_is_taken(world):
    closed, next_term = (sp.add_section("SP211", label, sp.MON_WED_13) for label in ("M7", "M8"))
    TermSection.objects.filter(pk=closed.pk).update(closed=True)
    TermSection.objects.filter(pk=next_term.pk).update(term="2")
    wrong = [
        world.id_of("SP202", "M2"),
        sp.add_section("SP211", "F1", sp.MON_WED_13).pk,
        sp.add_section("SP211", "M9", ()).pk,
        next_term.pk,
        closed.pk,
        "",
        "M2",
        "-1",
        "9" * 30,
        [world.id_of("SP211", "M2")],
    ]
    for section_id in wrong:
        with pytest.raises(DraftRejected, match="SP211"):
            planner_drafts.add_course(sp.SID, "SP211", section_id)
    assert not PlannerDraft.objects.exists()
