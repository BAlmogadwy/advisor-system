"""How a class is read from the record, and what a section makes of its classes (`class_week`).

What a week asks of a student (`facts_of`) is tested with the weeks of `test_section_moves`.
"""

from __future__ import annotations

import pytest

from core.services.class_week import (
    DAYS,
    Meeting,
    Section,
    clock_of,
    facts_of_meetings,
    minutes_of,
    read_meetings,
)


@pytest.mark.parametrize(
    "clock, minutes",
    [
        ("08:00", 480),
        ("8:05", 485),
        (" 08:05:00 ", 485),
        ("00:00", 0),
        ("23:59", 1439),
        # Not a time of day.
        ("24:00", None),
        ("08:60", None),
        ("08:00:30", None),
        ("0800", None),
        ("08", None),
        ("08:00:00:00", None),
        ("-1:00", None),
        ("08:0a", None),
        ("²:00", None),
        ("", None),
        (None, None),
    ],
)
def test_a_time_of_day_is_read_or_refused(clock, minutes):
    assert minutes_of(clock) == minutes


def test_every_minute_of_the_day_is_written_as_it_is_read():
    assert [minutes_of(clock_of(minute)) for minute in range(24 * 60)] == list(range(24 * 60))


def test_the_classes_of_a_section_are_read_in_the_order_of_the_week():
    meetings, complete = read_meetings(
        [
            ("TUE", "10:00", "11:15", False),
            ("Sunday", "18:00", "19:40", True),
            (" sun ", "08:00:00", "09:15", False),
            ("TUE", "10:00", "11:15", False),  # On the record twice.
        ]
    )
    assert complete
    assert [m.row for m in meetings] == [
        {"day": "SUN", "start": "08:00", "end": "09:15", "online": False},
        {"day": "SUN", "start": "18:00", "end": "19:40", "online": True},
        {"day": "TUE", "start": "10:00", "end": "11:15", "online": False},
    ]


@pytest.mark.parametrize(
    "day, start, end",
    [
        ("", "08:00", "09:00"),
        (None, "08:00", "09:00"),
        ("XXX", "08:00", "09:00"),
        ("SUN", "", "09:00"),
        ("SUN", "08:00", None),
        ("SUN", "09:00", "09:00"),
        ("SUN", "09:00", "08:00"),
    ],
)
def test_a_class_that_cannot_be_read_is_left_out_and_said(day, start, end):
    known = ("MON", "08:00", "09:00", False)
    assert read_meetings([known, (day, start, end, False)]) == (
        (Meeting(DAYS.index("MON"), 480, 540),),
        False,
    )


def test_a_section_with_no_class_on_file_has_no_readable_week():
    meetings, complete = read_meetings([])
    assert (meetings, complete) == ((), True)
    assert not Section(1, "CS901", "M1", meetings, complete).readable


@pytest.mark.parametrize(
    "one, other, meet",
    [
        (Meeting(0, 480, 555), Meeting(0, 554, 600), True),
        (Meeting(0, 480, 555), Meeting(0, 500, 510), True),
        (Meeting(0, 480, 555), Meeting(0, 480, 555, online=True), True),
        (Meeting(0, 480, 555), Meeting(0, 555, 600), False),
        (Meeting(0, 480, 555), Meeting(1, 480, 555), False),
    ],
)
def test_two_classes_meet_when_they_share_a_minute(one, other, meet):
    assert one.meets(other) is other.meets(one) is meet


def test_what_a_week_asks_is_named_as_the_pages_name_it():
    week = [Meeting(0, 485, 555), Meeting(0, 600, 675), Meeting(3, 720, 800, online=True)]
    assert facts_of_meetings(week).row == {
        "days_on_campus": 1,
        "earliest_start": "08:05",
        "latest_end": "11:15",
        "idle_minutes": 45,
    }
    assert facts_of_meetings(week[2:]).row == {
        "days_on_campus": 0,
        "earliest_start": None,
        "latest_end": None,
        "idle_minutes": 0,
    }
