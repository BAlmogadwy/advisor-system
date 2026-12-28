"""Which sections a student may take, what is known of their seats, and what fits beside a week."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import AuditLog, Student, TermSection, TermSectionMeeting
from core.services.open_sections import (
    SEATS_FRESH_DAYS,
    OpenSections,
    beside,
    fewest_free,
    seats_uploaded,
)
from core.services.real_sections import Term
from tests import student_planner_support as sp

TERM = Term(sp.YEAR, sp.TERM)
MON_WED = sp.MON_WED_13

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    return sp.build_world()


def of(code: str, sid: int = sp.SID, **more) -> list[dict]:
    return OpenSections(sid, TERM, **more).of({code}).get(code, [])


def labels(code: str, sid: int = sp.SID) -> list[str]:
    return [section["label"] for section in of(code, sid)]


# ── which sections ───────────────────────────────────────────────────────────


def test_a_section_is_told_with_its_classes_in_the_order_of_the_week(world):
    found = of("SP202")

    assert [(one["id"], one["label"]) for one in found] == [
        (world.id_of("SP202", "M1"), "M1"),
        (world.id_of("SP202", "M2"), "M2"),
    ]
    assert found[1]["meetings"] == [
        {"day": "MON", "start": "13:00", "end": "14:15", "online": False},
        {"day": "WED", "start": "13:00", "end": "14:15", "online": False},
    ]
    assert of("SP203")[0]["meetings"][0]["online"] is True


def test_only_the_sections_open_to_this_student_are_told(world):
    sp.add_section("SP202", "M3", MON_WED)
    sp.add_section("SP202", "F1", MON_WED)
    sp.add_section("SP202", "M4", MON_WED, programs=("OTHER",))
    closed = sp.add_section("SP202", "M5", MON_WED)
    TermSection.objects.filter(pk=closed.pk).update(closed=True)
    untimed = sp.add_section("SP202", "M6", MON_WED)
    TermSectionMeeting.objects.filter(term_section=untimed, day="MON").update(start_time="")
    sp.add_section("SP202", "M7", ())
    later = sp.add_section("SP202", "M8", MON_WED)
    TermSection.objects.filter(pk=later.pk).update(term="2")

    assert labels("SP202") == ["M1", "M2", "M3"]
    assert OpenSections(sp.SID, TERM).of(()) == {}
    # A course that has none is not there at all.
    assert set(OpenSections(sp.SID, TERM).of({"SP202", "SP213", "NONE1"})) == {"SP202"}


@pytest.mark.parametrize("missing", [{"program": ""}, {"section": ""}, {"section": "X"}])
def test_nobody_guesses_for_a_student_whose_record_does_not_say_enough(world, missing):
    assert OpenSections(sp.SID, TERM).known
    Student.objects.filter(student_id=sp.SID).update(**missing)

    open_to = OpenSections(sp.SID, TERM)
    assert not open_to.known and open_to.of({"SP202"}) == {}


def test_nothing_is_open_to_a_student_who_is_not_on_file(world):
    open_to = OpenSections(1, TERM)
    assert not open_to.known and open_to.of({"SP202"}) == {}


# ── their seats ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("limit", "taken", "free", "full"),
    [
        (30, 17, 13, False),
        (30, 29, 1, False),
        (30, 30, 0, True),
        # The registrar let in more than the limit: there are no fewer than no seats.
        (30, 33, 0, True),
        (0, 0, 0, True),
        # Half a number is none, and is not "full" either.
        (30, None, None, False),
        (None, 17, None, False),
        (None, None, None, False),
    ],
)
def test_the_seats_come_from_the_two_numbers_of_the_college_page(world, limit, taken, free, full):
    sp.upload_seats()
    sp.seats(world.sections["SP201", "M1"], limit, taken)

    (section,) = of("SP201")

    assert (section["free"], section["full"]) == (free, full)


@pytest.mark.parametrize(
    ("days", "counts"),
    [(0, True), (1, True), (SEATS_FRESH_DAYS, True), (SEATS_FRESH_DAYS + 1, False)],
)
def test_the_numbers_count_for_a_week_and_then_nothing_is_known(world, days, counts):
    day = sp.upload_seats(days_ago=days)
    sp.seats(world.sections["SP201", "M1"], 30, 30)

    open_to = OpenSections(sp.SID, TERM)
    (section,) = open_to.of({"SP201"})["SP201"]

    assert open_to.seats_on == (day if counts else None)
    assert (section["free"], section["full"]) == ((0, True) if counts else (None, False))


def test_the_day_must_be_the_one_of_the_students_own_side_and_term(world):
    sp.seats(world.sections["SP201", "M1"], 30, 30)

    def told() -> tuple[object, bool]:
        open_to = OpenSections(sp.SID, TERM)
        return open_to.seats_on, open_to.of({"SP201"})["SP201"][0]["full"]

    assert told() == (None, False)
    sp.upload_seats(side="F")
    assert told() == (None, False)
    sp.upload_seats(term="2")
    assert told() == (None, False)
    day = sp.upload_seats()
    assert told() == (day, True)


def test_staff_read_the_numbers_at_any_age_as_their_checks_do(world):
    sp.seats(world.sections["SP201", "M1"], 30, 30)
    sp.seats(world.sections["SP202", "M2"], 30, 26)

    # Not even the day of the upload is on file.
    assert of("SP201", any_age=True)[0]["full"] is True
    assert [one["free"] for one in of("SP202", any_age=True)] == [13, 4]
    assert [one["free"] for one in of("SP202")] == [None, None]


def test_the_day_of_each_side_is_the_one_of_its_last_upload_for_the_term():
    def log(side: str, stamp: str, *, term: str = "1", status: str = "success", of: str = ""):
        page = f'{{"page": {{"side": "{side}", "year": "1448", "term": "{term}", "department": "{of}"}}}}'
        AuditLog.objects.create(
            ts_utc=stamp, action="sections_import.college_page", status=status, details_json=page
        )

    assert seats_uploaded(TERM) == {}

    log("F", "2026-12-20T09:00:00+00:00")
    log("M", "2026-12-20T09:00:00+00:00")
    # 21:30 in London is the next day in Madinah.
    log("M", "2026-12-26T21:30:00+00:00")
    log("M", "2026-12-28T09:00:00+00:00", status="error")
    log("M", "2026-12-28T09:00:00+00:00", term="2")
    # The page of one department: the numbers of the others are as old as before.
    log("M", "2026-12-28T09:00:00+00:00", of="Computer Science")
    for broken in ("", "[]", '{"page": null}', '{"page": []}', '{"page": {"year": "1448"}}'):
        AuditLog.objects.create(
            ts_utc="?", action="sections_import.college_page", status="success", details_json=broken
        )

    days = seats_uploaded(TERM)

    assert {side: str(day) for side, day in days.items()} == {"M": "2026-12-27", "F": "2026-12-20"}


def test_many_courses_are_read_with_as_many_questions_as_one(world):
    sp.upload_seats()

    def asked(codes: set[str]) -> int:
        with CaptureQueriesContext(connection) as seen:
            OpenSections(sp.SID, TERM).of(codes)
        return len(seen)

    assert asked({code for code, _label in sp.SECTIONS}) == asked({"SP201"})


@pytest.mark.parametrize(
    ("free", "told"),
    [((3, 2), 2), ((2,), 2), ((0, 4), 0), ((3, None), None), ((None,), None), ((), None)],
)
def test_a_course_taken_in_several_sections_has_the_seats_of_the_fullest(free, told):
    assert fewest_free([{"free": one} for one in free]) == told


# ── beside a week ────────────────────────────────────────────────────────────


def section(label: str, *classes: tuple[str, str, str], free: int | None = None) -> dict:
    return {
        "id": hash(label),
        "label": label,
        "meetings": [
            {"day": day, "start": start, "end": end, "online": False} for day, start, end in classes
        ],
        "free": free,
        "full": free == 0,
    }


def classes(*times: tuple[str, str, str]) -> list[dict]:
    return section("", *times)["meetings"]


MORNING = ("SUN", "09:00", "10:15")
WEEK = {
    "AA1": classes(MORNING, ("TUE", "09:00", "10:15")),
    "BB2": classes(("MON", "11:00", "12:00")),
}


def test_what_could_be_taken_comes_before_what_clashes_and_that_before_what_is_full():
    choices = beside(
        [
            section("M1", ("THU", "08:00", "09:00"), free=0),
            section("M2", MORNING, free=9),
            section("M10", ("THU", "10:00", "11:00"), free=2),
            section("M9", ("THU", "10:00", "11:00"), free=2),
            section("M3", ("THU", "12:00", "13:00")),
            section("M4", ("SUN", "10:00", "11:30"), ("MON", "11:30", "12:30"), free=5),
        ],
        WEEK,
    )

    # A seat that is known to be free comes before one nobody knows of; M9 before M10.
    assert [one.label for one in choices] == ["M9", "M10", "M3", "M2", "M4", "M1"]
    assert [one.label for one in choices if one.fits] == ["M9", "M10", "M3"]
    assert {one.label: one.clashes for one in choices if one.clashes} == {
        "M2": ("AA1",),
        "M4": ("AA1", "BB2"),
    }


def test_a_class_may_begin_the_minute_another_ends():
    (one,) = beside([section("M1", ("SUN", "10:15", "11:00"))], WEEK)
    assert one.fits and one.clashes == ()
    (one,) = beside([section("M1", ("SUN", "10:14", "11:00"))], WEEK)
    assert not one.fits and one.clashes == ("AA1",)


def test_beside_an_empty_week_everything_with_a_seat_fits():
    choices = beside([section("M1", MORNING), section("M2", MORNING, free=0)], {})
    assert [(one.label, one.fits) for one in choices] == [("M1", True), ("M2", False)]
