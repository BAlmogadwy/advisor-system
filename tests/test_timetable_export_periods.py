"""The columns of the weeks in the timetable's Excel files (``timetable_export_periods``).

* EP1 a timetable's columns are the periods of its day, whatever its list of times;
* EP2 a table has a column more only where one of its own classes needs it;
* EP3 a class is in the column it shares most minutes with, and over every one of
  which it takes more than half;
* EP4 on made-up lists and weeks no class is lost or hidden: two that one person can
  attend are in two columns, in their order, every clash is marked, and an empty
  column is at least half free.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import combinations
from random import Random

import pytest

from core.services.timetable_autoplace import DEFAULT_LAB_SLOTS, DEFAULT_SLOTS
from core.services.timetable_export_periods import Meeting, Periods, Span, Table, shared

MEN = (
    "09:00-10:15 10:30-11:45 10:50-12:05 13:00-14:15 14:30-15:45 14:45-16:00 16:00-17:15 "
    "16:30-17:45"
)
WOMEN = (
    "08:30-09:45 09:55-11:10 11:20-12:35 13:00-14:15 14:25-15:40 15:50-17:05 17:15-18:30 "
    "18:45-20:00"
)
EVENING = "17:40-19:20"


def _spans(times: str) -> list[Span]:
    def minutes(clock: str) -> int:
        return int(clock[:2]) * 60 + int(clock[3:])

    return [(minutes(time[:5]), minutes(time[6:])) for time in times.split()]


def _text(times: Iterable[Span]) -> str:
    return " ".join(
        "-".join(f"{one // 60:02}:{one % 60:02}" for one in time) for time in sorted(times)
    )


def _day(times: str) -> list[Meeting]:
    """The classes of a day, a section each: ``"09:00-10:15 13:10-14:25/13:00-14:15"``,
    the second one ten minutes off its slot."""
    day = []
    for number, one in enumerate(times.split()):
        time, _, slot = one.partition("/")
        [real], [regular] = _spans(time), _spans(slot or time)
        day.append(Meeting(real, regular, number))
    return day


def _cells(table: Table, day: list[Meeting]) -> list[tuple[str, str]]:
    """The cells of a day as ``(the columns, the classes in it)``; "!" after a pink one's."""
    return [
        (
            _text(table.columns[cell.first : cell.last + 1]),
            _text(one.time for one in cell.meetings) + "!" * cell.clash,
        )
        for cell in table.cells(day)
    ]


# ── EP1: the periods of a timetable ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("slots", "used", "columns"),
    (
        (
            MEN,
            "10:50-12:05 10:50-12:05 10:30-11:45 14:45-16:00 16:30-17:45",
            "09:00-10:15 10:50-12:05 13:00-14:15 14:45-16:00 16:30-17:45",
        ),
        (
            MEN,
            "10:50-12:05 10:30-11:45 10:30-11:45 14:30-15:45 16:00-17:15",
            "09:00-10:15 10:30-11:45 13:00-14:15 14:30-15:45 16:00-17:15",
        ),
        (  # the labs are nearer to 10:50
            MEN,
            "10:30-11:45 10:30-11:45 10:30-11:45 10:50-12:05 10:50-12:05 10:45-12:25 10:45-12:25",
            "09:00-10:15 10:30-11:45 13:00-14:15 14:30-15:45 16:00-17:15",
        ),
        (WOMEN, "08:30-09:45 13:00-14:15 10:25-12:05", WOMEN),
        (WOMEN, "", WOMEN),
        (  # the labs near it speak for 10:50
            MEN,
            "10:45-12:25 10:45-12:25 09:00-10:15",
            "09:00-10:15 10:50-12:05 13:00-14:15 14:30-15:45 16:00-17:15",
        ),
        (
            "08:00-08:50 09:00-09:50 10:00-10:50 08:00-09:15 09:30-10:45",
            "08:00-08:50 09:00-09:50 10:00-10:50 08:00-09:15 08:00-09:15 08:00-09:15 08:00-09:15",
            "08:00-08:50 09:00-09:50 10:00-10:50",
        ),
        (
            "08:00-08:50 09:00-09:50 10:00-10:50 08:00-09:15 09:30-10:45",
            "08:00-09:15 09:30-10:45",
            "08:00-09:15 09:30-10:45",
        ),
        (
            "09:00-12:00 " + MEN,
            "09:00-12:00 09:00-12:00 09:00-12:00 09:00-10:15 10:30-11:45",
            "09:00-10:15 10:30-11:45 13:00-14:15 14:30-15:45 16:00-17:15",
        ),
        ("08:00-09:00 09:00-10:00 10:00-11:00", "", "08:00-09:00 09:00-10:00 10:00-11:00"),
        ("10:00-11:15", "08:00-09:15", "10:00-11:15"),
        ("", "08:00-09:15", ""),
    ),
    ids=(
        "of 10:30 and 10:50 the one with more classes",
        "and the other way round",
        "the one with more classes, whatever is near it",
        "the women's times, those without a class too",
        "a timetable without a class",
        "neither has a class of its own: the one the labs are nearest to",
        "three slots in use before two with more classes",
        "the slots in use before more that are not",
        "a slot of three hours beside the periods in it",
        "one after the other without a break",
        "one slot",
        "no slot",
    ),
)
def test_the_columns_are_the_periods_of_the_day(slots, used, columns) -> None:
    assert _text(Periods(_spans(slots), _spans(used)).columns) == columns


# ── EP2: a column more where a table needs it ────────────────────────────────


@pytest.mark.parametrize(
    ("days", "more"),
    (
        (("09:00-10:15 10:45-12:25", "13:00-14:40"), ""),
        (("09:00-10:15 17:40-19:20", "17:40-19:20 19:30-21:10"), "17:40-19:20 19:30-21:10"),
        (("12:10-12:50",), "12:10-12:50"),
        (("11:20-12:50",), "11:20-12:50"),
        (("09:00-09:35 09:40-10:15",), "09:00-09:35"),
        (("09:00-09:20 09:25-10:15",), "09:00-09:20"),
        (("09:00-09:35", "09:40-10:15"), ""),  # on two days they share no cell
        (("09:00-09:50 09:40-10:15",), ""),  # they meet at one time: one cell
    ),
    ids=(
        "labs near the periods",
        "evening classes",
        "between two periods",
        "between two periods, a little into one",
        "two classes within one period",
        "of the two the one that fits it less",
        "the same two on two days",
        "two at the same time",
    ),
)
def test_a_table_has_the_columns_its_own_classes_need(days, more) -> None:
    periods = Periods(_spans(MEN), [])
    regular = list(periods.columns)

    table = periods.table(map(_day, days))

    assert table.columns == sorted(regular + _spans(more))
    # The timetable's other tables do not get them.
    assert periods.columns == periods.table([]).columns == regular


# ── EP3: where a class is drawn ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("slots", "day", "cells"),
    (
        (MEN, "09:00-10:40", [("09:00-10:15", "09:00-10:40")]),
        (WOMEN, "10:25-12:05", [("09:55-11:10 11:20-12:35", "10:25-12:05")]),
        (WOMEN, "08:30-10:10", [("08:30-09:45", "08:30-10:10")]),
        (MEN, "13:00-16:00", [("13:00-14:15 14:30-15:45", "13:00-16:00")]),
        (  # it shares as much with 16:00-17:15 and would start with it
            MEN,
            "16:00-17:15/14:30-15:45",
            [("16:00-17:15", "16:00-17:15")],
        ),
        (MEN, "13:35-14:50/13:00-14:15", [("13:00-14:15", "13:35-14:50")]),
        (MEN, "13:40-14:55/14:30-15:45", [("14:30-15:45", "13:40-14:55")]),
        (  # it stays in the first of its slot's two
            WOMEN,
            "10:45-12:25/10:25-12:05",
            [("09:55-11:10 11:20-12:35", "10:45-12:25")],
        ),
        (  # it takes most of the second column too, but a class it does not meet has that
            WOMEN,
            "10:25-12:05 12:05-12:50",
            [("09:55-11:10", "10:25-12:05"), ("11:20-12:35", "12:05-12:50")],
        ),
        (  # neither takes half of the column between them, both together nearly all
            "09:00-10:15 10:30-11:45 12:00-13:15",
            "09:20-11:05 11:10-12:50",
            [("09:00-10:15 10:30-11:45", "09:20-11:05"), ("12:00-13:15", "11:10-12:50")],
        ),
        (
            MEN,
            "09:00-10:40 10:30-11:45 13:00-14:15",
            [
                ("09:00-10:15", "09:00-10:40!"),
                ("10:30-11:45", "10:30-11:45!"),
                ("13:00-14:15", "13:00-14:15"),
            ],
        ),
        (
            MEN,
            "09:00-12:00 09:00-10:15 10:30-11:45",
            [("09:00-10:15 10:30-11:45", "09:00-10:15 09:00-12:00 10:30-11:45!")],
        ),
    ),
    ids=(
        "a lab longer than its period",
        "a lab over two periods",
        "a lab that only reaches into the next one",
        "three hours",
        "off its slot, exactly at another period's time",
        "off its slot, as near to the next period",
        "off its slot, nearer to another period",
        "off a slot over two periods",
        "beside a class it does not meet",
        "a period two classes fill together",
        "two at one time in two columns",
        "two inside a third",
    ),
)
def test_a_class_is_drawn_over_the_periods_it_takes(slots, day, cells) -> None:
    classes = _day(day)
    assert _cells(Periods(_spans(slots), []).table([classes]), classes) == cells


def test_a_section_that_meets_twice_at_one_time_is_no_clash_of_two_classes() -> None:
    [first, second] = _spans("14:25-15:40 14:50-16:30")
    day = [Meeting(first, first, "DS331 S1"), Meeting(second, second, "DS331 S1")]
    assert [cell.clash for cell in Periods(_spans(WOMEN), []).table([day]).cells(day)] == [False]
    # With another section in the cell it is one.
    times = zip(
        _spans("09:00-10:15 09:00-12:00 10:30-11:45"), ("CS111", *2 * ["ENG101"]), strict=True
    )
    day = [Meeting(time, time, section) for time, section in times]
    assert [cell.clash for cell in Periods(_spans(MEN), []).table([day]).cells(day)] == [True]


# ── EP4: any list, any week ──────────────────────────────────────────────────


def _every(minutes: int, length: int, last: int = 20 * 60) -> list[Span]:
    return [(start, start + length) for start in range(8 * 60, last, minutes)]


def _configured(slots: list[dict]) -> list[Span]:
    return _spans(" ".join(f"{slot['start']}-{slot['end']}" for slot in slots))


#: The lectures' and the labs' times of a timetable.
LISTS = {
    "the standard one": (_configured(DEFAULT_SLOTS), _configured(DEFAULT_LAB_SLOTS)),
    "the women's": (_spans(WOMEN), _spans("08:30-10:10 10:25-12:05 13:00-14:40 14:50-16:30")),
    "50 minutes": (_every(60, 50), _every(120, 100)),
    "50 and 75 minutes": (_every(60, 50) + _every(90, 75), _every(120, 100)),
    "no breaks": (_every(60, 60), _every(120, 120)),
    "every quarter of an hour": (_every(15, 75, 18 * 60), _every(15, 100, 18 * 60)),
    "one slot": (_spans("10:00-11:15"), _spans("10:00-11:40")),
    "any times": None,
}


def _made_up(rng: Random) -> list[Span]:
    lengths = (30, 50, 60, 75, 90, 100, 120, 180)
    return [
        (start, start + rng.choice(lengths))
        for start in (rng.randrange(7 * 60, 20 * 60, 5) for _ in range(rng.randint(1, 12)))
    ]


def _made_up_class(rng: Random, slots: list[Span], section: int, odd: float) -> Meeting:
    slot = rng.choice(slots)
    if rng.random() < odd:
        start = rng.randrange(7 * 60, 21 * 60, 5)
        slot = (start, start + rng.choice((25, 50, 75, 100, 150, 180)))
    if rng.random() < 0.1:  # a few minutes off its slot
        off = rng.choice((-15, -10, -5, 5, 10, 15))
        return Meeting((slot[0] + off, slot[1] + off), slot, section)
    return Meeting(slot, slot, section)


@pytest.mark.parametrize("kind", LISTS)
def test_no_class_is_lost_or_hidden_with_any_list_of_times(kind) -> None:
    rng = Random(20261231)
    for number in range(400):
        lectures, labs = LISTS[kind] or (_made_up(rng), _made_up(rng))
        slots, odd = lectures * 2 + labs, rng.choice((0, 0, 0.1, 0.5, 1))
        alone = rng.random() < 0.7  # one person's week: no two classes at one time
        days: list[list[Meeting]] = []
        for _ in range(rng.randint(1, 5)):
            day: list[Meeting] = []
            for section in range(rng.randint(0, 6)):
                one = _made_up_class(rng, slots, section, odd)
                if not (alone and any(shared(one.time, other.time) for other in day)):
                    day.append(one)
            days.append(day)

        periods = Periods(lectures, [one.slot for day in days for one in day])
        table = periods.table(days)

        about = f"{kind}, week {number}: {_text(table.columns)}"
        assert all(a[1] <= b[0] for a, b in zip(periods.columns, periods.columns[1:], strict=False))
        assert set(periods.columns) <= set(lectures), about
        assert all(any(shared(slot, one) for one in periods.columns) for slot in lectures), about
        for day in days:
            _check_day(table, day, f"{about}; the classes: {_text(one.time for one in day)}")


def _check_day(table: Table, day: list[Meeting], about: str) -> None:
    cells = table.cells(day)
    assert sorted(id(one) for cell in cells for one in cell.meetings) == sorted(map(id, day)), about
    held = [index for cell in cells for index in range(cell.first, cell.last + 1)]
    assert held == sorted(set(held)) and set(held) <= set(range(len(table.columns))), about

    home = {one: cell for cell in cells for one in cell.meetings}
    for one, other in combinations(sorted(day, key=lambda one: one.time), 2):
        if shared(one.time, other.time):
            assert home[one].clash and home[other].clash, about
        elif home[one] is home[other]:  # only for a third that meets one of them
            between = [third for third in home[one].meetings if third not in (one, other)]
            assert any(
                shared(third.time, one.time) or shared(third.time, other.time) for third in between
            ), about
        else:
            assert home[one].first < home[other].first, about
    for cell in cells:
        meets = any(
            shared(one.time, other.time) for one in cell.meetings for other in day if other != one
        )
        assert cell.clash == meets, about

    columns = table.columns
    if any(a != b and a[0] <= b[0] and b[1] <= a[1] for a in columns for b in columns):
        return  # one column lies inside another
    for index in set(range(len(columns))) - set(held):
        start, end = columns[index]
        taken = {minute for one in day for minute in range(*one.time) if start <= minute < end}
        assert 2 * len(taken) <= end - start, f"{about}; empty: {_text([columns[index]])}"
