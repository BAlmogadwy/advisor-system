"""The one search behind every "what has to change so that this fits" (`section_swaps`).

Small weeks written out here, each made for one rule. And weeks drawn at random, where what the
search gives, and what it does not, is held against trying everything.
"""

from __future__ import annotations

import itertools
import random
from collections import Counter
from dataclasses import replace

import pytest

from core.services.class_week import DAYS, Section, facts_of, read_meetings
from core.services.section_swaps import (
    Row,
    Steps,
    Way,
    fewest_changes,
    make_room,
    registered,
    week_after,
)
from tests.section_moves_support import ONLINE, classes


class Term:
    """Sections by name, with their times. Of the ``partly`` known ones a class is missing."""

    def __init__(self, sections: dict[str, str], *, partly: tuple[str, ...] = ()) -> None:
        self.sections = {}
        for pk, (name, times) in enumerate(sections.items(), 1):
            course, label = name.split()
            meetings, complete = read_meetings(
                (day, start, end, building == ONLINE)
                for day, start, end, building in classes(times)
            )
            self.sections[name] = Section(
                pk, course, label, meetings, complete and name not in partly
            )

    def of(self, course: str, labels: str) -> tuple[Section, ...]:
        return tuple(self.sections[f"{course} {label}"] for label in labels.split())

    def held(self, course: str, here: str, others: str = "") -> Row:
        """Registered in ``here``. Each of the ``others`` would be a change."""
        return Row(course, self.of(course, here), change=self.of(course, others))

    def planned(self, course: str, here: str, others: str = "") -> Row:
        """Planned in ``here``. It may go to the ``others`` without asking."""
        return Row(course, self.of(course, here), free=self.of(course, others))

    def wanted(self, course: str, labels: str) -> Row:
        return Row(course, free=self.of(course, labels))


def said(way: Way) -> str:
    """ "CS901 >M1, CS902 M1>M2 (CS903 M1>M2)": in brackets what goes without asking."""

    def each(changes) -> str:
        return ", ".join(
            f"{c.course} {c.old.label if c.old else ''}>{c.new.label}" for c in changes
        )

    return each(way.changes) + (f" ({each(way.moved)})" if way.moved else "")


def ways(wanted: Row, *week: Row, **how) -> list[str]:
    return [said(way) for way in fewest_changes([wanted], week, **how).ways]


# ---------------------------------------------------------------------------
# What has to change
# ---------------------------------------------------------------------------

#: CS901 meets on Sunday morning. CS902 is in its way in M1, and in no other section.
SUNDAY = {
    "CS901 M1": "SUN 08:00-09:15",
    "CS902 M1": "SUN 08:30-09:45",
    "CS902 M2": "MON 08:00-09:15",
    "CS903 M1": "TUE 08:00-09:15",
    "CS903 M2": "WED 08:00-09:15",
}


def test_what_is_in_the_way_takes_another_section_and_nothing_else_does():
    term = Term(SUNDAY)
    week = term.held("CS902", "M1", "M2"), term.held("CS903", "M1", "M2")
    answer = fewest_changes([term.wanted("CS901", "M1")], week)
    assert [said(way) for way in answer.ways] == ["CS901 >M1, CS902 M1>M2"]
    assert not answer.fits and answer.complete
    (way,) = answer.ways
    assert [c.course for c in way.switches] == ["CS902"], "CS901 is no section given up"
    assert way.now == facts_of(section for row in week for section in row.here)
    assert way.after == facts_of(
        [*term.of("CS901", "M1"), *term.of("CS902", "M2"), *term.of("CS903", "M1")]
    )


def test_a_course_that_fits_asks_nobody_for_anything():
    term = Term(SUNDAY)
    answer = fewest_changes([term.wanted("CS901", "M1")], [term.held("CS903", "M1", "M2")])
    assert answer.fits and answer.ways == ()


def test_a_planned_course_steps_aside_without_asking():
    term = Term(SUNDAY)
    planned = term.planned("CS902", "M1", "M2")
    assert fewest_changes([term.wanted("CS901", "M1")], [planned]).fits
    # And where a registered one has to change as well, it is said apart from it.
    term = Term({**SUNDAY, "CS903 M3": "SUN 09:00-10:15"})
    found = ways(
        term.wanted("CS901", "M1"),
        term.planned("CS902", "M1", "M2"),
        term.held("CS903", "M3", "M1"),
    )
    assert found == ["CS901 >M1, CS903 M3>M1 (CS902 M1>M2)"]


def test_one_change_is_asked_for_where_one_will_do():
    # With two changes the week would be shorter: CS901 M2 needs both, and frees Tuesday.
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:15; TUE 08:00-09:15",
            "CS901 M2": "MON 08:00-10:30",
            "CS902 M1": "MON 08:00-09:15; SUN 08:00-09:15",
            "CS902 M2": "SUN 10:00-11:15; MON 11:00-12:15",
            "CS903 M1": "MON 09:15-10:30",
            "CS903 M2": "SUN 11:15-12:30",
        }
    )
    week = term.held("CS902", "M1", "M2"), term.held("CS903", "M1", "M2")
    assert ways(term.wanted("CS901", "M1 M2"), *week) == ["CS901 >M1, CS902 M1>M2"]
    both = [said(way) for way in make_room([term.wanted("CS901", "M1 M2")], week, most=2)]
    assert "CS901 >M2, CS902 M1>M2, CS903 M1>M2" in both


@pytest.mark.parametrize("most, found", [(1, []), (2, ["CS901 >M1, CS902 M1>M2, CS903 M1>M2"])])
def test_two_courses_in_the_way_both_change(most, found):
    term = Term(
        {
            "CS901 M1": "SUN/MON 08:00-09:15",
            "CS902 M1": "SUN 08:30-09:45",
            "CS902 M2": "TUE 08:30-09:45",
            "CS903 M1": "MON 08:30-09:45",
            "CS903 M2": "WED 08:30-09:45",
        }
    )
    week = term.held("CS902", "M1", "M2"), term.held("CS903", "M1", "M2")
    assert ways(term.wanted("CS901", "M1"), *week, most=most) == found


def test_a_course_that_goes_elsewhere_can_push_the_next_one():
    # CS902 can only go where CS903 is, and CS903 has somewhere to go.
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:15",
            "CS902 M1": "SUN 08:00-09:15",
            "CS902 M2": "MON 08:00-09:15",
            "CS903 M1": "MON 08:00-09:15",
            "CS903 M2": "TUE 08:00-09:15",
        }
    )
    week = term.held("CS902", "M1", "M2"), term.held("CS903", "M1", "M2")
    assert ways(term.wanted("CS901", "M1"), *week) == ["CS901 >M1, CS902 M1>M2, CS903 M1>M2"]
    # Never where the first one has just been put.
    term.sections["CS903 M2"] = term.sections["CS901 M1"]
    week = term.held("CS902", "M1", "M2"), term.held("CS903", "M1", "M2")
    answer = fewest_changes([term.wanted("CS901", "M1")], week)
    assert answer.ways == () and answer.complete and not answer.fits


def test_nobody_is_asked_for_more_changes_than_the_most():
    days = ["SUN", "MON", "TUE"]
    term = Term(
        {
            "CS901 M1": "SUN/MON/TUE 08:00-09:15",
            **{f"CS90{n} M1": f"{day} 08:00-09:15" for n, day in enumerate(days, 2)},
            **{f"CS90{n} M2": f"{day} 10:00-11:15" for n, day in enumerate(days, 2)},
        }
    )
    week = [term.held(f"CS90{n}", "M1", "M2") for n in (2, 3, 4)]
    answer = fewest_changes([term.wanted("CS901", "M1")], week)
    assert answer.ways == () and answer.complete
    assert len(fewest_changes([term.wanted("CS901", "M1")], week, most=3).ways) == 1


def test_courses_asked_for_together_fit_together():
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:15",
            "CS902 M1": "SUN 08:00-09:15",
            "CS902 M2": "MON 08:00-09:15",
            "CS903 M1": "MON 08:00-09:15",
            "CS903 M2": "TUE 08:00-09:15",
        }
    )
    both = [term.wanted("CS901", "M1"), term.wanted("CS902", "M1 M2")]
    # Each of them fits alone beside CS903. Together one has to make room.
    assert all(fewest_changes([one], [term.held("CS903", "M1", "M2")]).fits for one in both)
    answer = fewest_changes(both, [term.held("CS903", "M1", "M2")])
    assert [said(way) for way in answer.ways] == ["CS901 >M1, CS902 >M2, CS903 M1>M2"]


# ---------------------------------------------------------------------------
# What stays, and what is never offered
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "here, partly, tied, elective, may, might",
    [
        ("M1", (), False, False, "M2", ""),
        ("M1", (), True, False, "", ""),  # A project or training.
        ("M1 ML1", (), False, False, "", ""),  # A lecture and its lab.
        ("", (), False, False, "", ""),
        # Too little is on file to offer another section, and enough to know that there is one.
        ("M1", ("CS902 M1",), False, False, "", "M2"),  # A class of it is at an unknown time.
        ("M9", (), False, False, "", "M1 M2"),  # No class of it is on file.
        ("M1", (), False, True, "", "M2"),  # AI1: nothing says which course the other one is.
    ],
)
def test_which_registered_courses_may_change(here, partly, tied, elective, may, might):
    term = Term({**SUNDAY, "CS902 ML1": "THU 08:00-09:15", "CS902 M9": ""}, partly=partly)
    here, two = term.of("CS902", here), term.of("CS902", "M1 M2")
    row = registered("CS902", here, two, tied=tied, elective=elective)
    assert row.here == here and row.free == ()
    assert [section.label for section in row.change if section.readable] == may.split()
    assert [section.label for section in row.change if not section.readable] == might.split()


def test_no_other_section_is_offered_of_an_elective_under_its_own_code():
    """Nothing says which course CS902 M2 is. So with it nobody can say that nothing helps."""
    term = Term(SUNDAY)
    here, wanted = term.of("CS902", "M1"), term.wanted("CS901", "M1")
    row = registered("CS902", here, term.of("CS902", "M1 M2"), tied=False, elective=True)
    answer = fewest_changes([wanted], [row])
    assert answer.ways == () and not answer.complete
    row = registered("CS902", here, here, tied=False, elective=True)
    assert fewest_changes([wanted], [row]).complete


def test_what_has_nowhere_to_go_is_in_the_way_for_good():
    term = Term(SUNDAY)
    answer = fewest_changes([term.wanted("CS901", "M1")], [term.held("CS902", "M1")])
    assert answer.ways == () and answer.complete and not answer.fits


def test_a_section_with_a_class_at_an_unknown_time_is_not_offered():
    # CS902 M2 is known to meet on Monday, and somewhere else in the week too.
    term = Term(SUNDAY, partly=("CS902 M2",))
    assert ways(term.wanted("CS901", "M1"), term.held("CS902", "M1", "M2")) == []
    term = Term(SUNDAY, partly=("CS901 M1",))
    assert not fewest_changes([term.wanted("CS901", "M1")], []).fits


@pytest.mark.parametrize("labels", ["M2 M3 M5", "M3 M2 M5"])
@pytest.mark.parametrize("half", ["M2", "M3", "M5"])
def test_a_half_known_section_neither_hides_a_whole_one_nor_is_named_beside_it(labels, half):
    """What is known of it is held at the very times of the other two."""
    same = {f"CS902 {label}": SUNDAY["CS902 M2"] for label in labels.split()}
    term = Term({**SUNDAY, **same}, partly=(f"CS902 {half}",))
    (way,) = fewest_changes([term.wanted("CS901", "M1")], [term.held("CS902", "M1", labels)]).ways
    change = way.changes[1]
    named = [change.new.label, *(section.label for section in change.same_times)]
    assert named == [label for label in ("M2", "M3", "M5") if label != half]


@pytest.mark.parametrize(
    "times, nothing_helps",
    [
        ("MON 08:00-09:15", False),  # As far as anybody knows it is out of the way there.
        ("", False),
        (SUNDAY["CS901 M1"], True),  # Whatever is unknown of it, it meets CS901 again.
        ("TUE 08:30-09:45", True),  # CS903 stays, and would be in its way.
    ],
)
def test_a_half_known_section_leaves_it_open_where_it_might_do(times, nothing_helps):
    term = Term({**SUNDAY, "CS902 M2": times}, partly=("CS902 M2",))
    week = [term.held("CS902", "M1", "M2"), term.held("CS903", "M1")]
    answer = fewest_changes([term.wanted("CS901", "M1")], week)
    assert not answer.fits and answer.ways == ()
    assert answer.complete == nothing_helps
    # A course that is not in the way may have any number of them.
    term = Term(SUNDAY, partly=("CS903 M2",))
    week = [term.held("CS902", "M1"), term.held("CS903", "M1", "M2")]
    assert fewest_changes([term.wanted("CS901", "M1")], week).complete


def test_in_a_week_that_is_half_known_itself_nobody_can_say_that_nothing_helps():
    term = Term(SUNDAY, partly=("CS902 M1",))
    answer = fewest_changes([term.wanted("CS901", "M1")], [term.held("CS902", "M1")])
    assert answer.ways == () and not answer.complete


def test_what_is_known_of_a_half_known_section_takes_its_time():
    term = Term(SUNDAY, partly=("CS902 M1",))
    assert not fewest_changes([term.wanted("CS901", "M1")], [term.held("CS902", "M1")]).fits


def test_an_online_class_is_in_the_way_like_any_other_but_is_no_day_on_campus():
    term = Term({**SUNDAY, "CS902 M1": "SUN 08:30-09:45 online"})
    (way,) = fewest_changes([term.wanted("CS901", "M1")], [term.held("CS902", "M1", "M2")]).ways
    assert (way.now.days, way.after.days) == ((), (0, 1))


# ---------------------------------------------------------------------------
# Which way comes first
# ---------------------------------------------------------------------------


def test_the_week_that_asks_least_comes_first():
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:00",
            "CS902 M1": "SUN 08:00-09:00",
            "CS902 M2": "MON 08:00-09:00",  # A day more.
            "CS902 M3": "SUN 12:00-13:00",  # Three hours of waiting.
            "CS902 M11": "SUN 09:00-10:00",  # Neither.
        }
    )
    row = term.held("CS902", "M1", "M2 M3 M11")
    found = ways(term.wanted("CS901", "M1"), row)
    assert found == [f"CS901 >M1, CS902 M1>{label}" for label in ("M11", "M3", "M2")]


def test_every_course_that_could_change_is_named_before_a_second_section_of_one():
    # CS901 M1 needs CS902 to change, and M2 needs CS903 to. The weeks of CS902 are the better.
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:00",
            "CS901 M2": "MON 08:00-09:00",
            "CS902 M1": "SUN 08:00-09:00",
            "CS902 M2": "MON 09:00-10:00",
            "CS902 M3": "MON 10:00-11:00",
            "CS902 M4": "MON 11:00-12:00",
            "CS903 M1": "MON 08:00-09:00",
            "CS903 M2": "WED 08:00-09:00",
        }
    )
    week = term.held("CS902", "M1", "M2 M3 M4"), term.held("CS903", "M1", "M2")
    wanted = term.wanted("CS901", "M1 M2")
    assert ways(wanted, *week) == [
        "CS901 >M1, CS902 M1>M2",
        "CS901 >M2, CS903 M1>M2",
        "CS901 >M1, CS902 M1>M3",
    ]
    assert len(ways(wanted, *week, show=2)) == 2


def test_one_change_is_said_once_with_its_better_week():
    # Either section of CS901 fits once CS902 has changed.
    term = Term({**SUNDAY, "CS901 M2": "SUN 09:00-10:15", "CS902 M1": "SUN 08:00-10:00"})
    week = term.held("CS902", "M1", "M2"), term.held("CS903", "M1")
    wanted = term.wanted("CS901", "M2 M1")
    assert len(list(make_room([wanted], week))) == 2
    assert ways(wanted, *week) == ["CS901 >M1, CS902 M1>M2"], "the shorter Sunday"


def test_a_registered_course_that_may_go_anywhere_stays_where_that_will_do():
    # Asked about beside CS902, which has to change. In M1 or in M2, the week is as good.
    term = Term(
        {
            "CS901 M1": "SUN 08:00-09:15",
            "CS901 M2": "SUN 09:15-10:30",
            "CS902 M1": "SUN 08:00-10:30",
            "CS902 M2": "MON 08:00-10:30",
        }
    )
    for here in ("M1", "M2"):
        wanted = term.planned("CS901", here, "M1 M2")
        first, *_others = fewest_changes([wanted], [term.held("CS902", "M1", "M2")]).ways
        assert [change.course for change in first.switches] == ["CS902"]


def test_sections_at_the_same_times_are_one_way_that_names_them_all():
    # Nobody here knows which of them has a seat.
    term = Term(
        {
            **SUNDAY,
            "CS902 M11": SUNDAY["CS902 M2"],
            "CS902 M7": SUNDAY["CS902 M2"],
            "CS902 M8": SUNDAY["CS902 M2"] + " online",
            "CS901 M4": SUNDAY["CS901 M1"],
        }
    )
    week = [term.held("CS902", "M1", "M11 M7 M2 M8")]
    found = fewest_changes([term.wanted("CS901", "M4 M1")], week).ways
    assert [said(way) for way in found] == ["CS901 >M1, CS902 M1>M8", "CS901 >M1, CS902 M1>M2"]
    in_place_of_it = [[s.label for s in change.same_times] for change in found[1].changes]
    assert in_place_of_it == [["M4"], ["M7", "M11"]]
    # Online at the same hour is another week: no day on campus.
    assert found[0].changes[1].same_times == ()


def test_the_section_a_course_is_in_stands_for_the_others_at_its_times():
    """Asked about where it is, or in M1 at the same times, it stays: that would be no change."""
    term = Term({**SUNDAY, "CS903 M4": SUNDAY["CS902 M1"], "CS902 M3": SUNDAY["CS902 M1"]})
    asked = term.planned("CS902", "M3", "M1 M3")
    (way,) = fewest_changes([asked], [term.held("CS903", "M4", "M2")]).ways
    assert said(way) == "CS902 M3>M3, CS903 M4>M2"
    assert [change.course for change in way.switches] == ["CS903"]


def test_a_course_asked_about_counts_in_the_week_where_it_is():
    """The student is in CS902 on Sunday and in CS903 on Tuesday, and asks for CS902 on Tuesday."""
    term = Term({**SUNDAY, "CS902 M5": "TUE 08:30-09:45"})
    asked, beside = term.planned("CS902", "M1", "M5"), term.held("CS903", "M1", "M2")
    (way,) = fewest_changes([asked], [beside]).ways
    assert said(way) == "CS902 M1>M5, CS903 M1>M2"
    assert (way.now.days, way.after.days) == ((0, 2), (2, 3))
    assert way.group == "same", "two days before and two after"
    # Unless the week it is asked about is one that does not have it.
    without = facts_of(beside.here)
    (way,) = fewest_changes([asked], [beside], now=without).ways
    assert (way.now, way.group) == (without, "lose")


def test_the_week_after_a_way_has_each_course_where_the_way_puts_it():
    term = Term({**SUNDAY, "CS903 M3": "SUN 09:00-10:15"})
    rows = [term.wanted("CS901", "M1"), term.held("CS902", "M1", "M2"), term.held("CS903", "M1")]
    (way,) = fewest_changes(rows[:1], rows[1:]).ways
    after = week_after(rows, way)
    assert [row.here for row in after] == [
        term.of("CS901", "M1"),
        term.of("CS902", "M2"),
        term.of("CS903", "M1"),
    ]
    assert facts_of(section for row in after for section in row.here) == way.after
    # What is only planned can still step aside in it.
    assert after[0].free == term.of("CS901", "M1")


# ---------------------------------------------------------------------------
# A search that stops
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("others, ways", [("", 0), ("M2 M3", 2)])
def test_a_search_that_stopped_says_so(others, ways):
    term = Term({**SUNDAY, "CS902 M3": "WED 10:00-11:15"})
    asked = [term.wanted("CS901", "M1")], [term.held("CS902", "M1", others)]
    steps = Steps(100)
    answer = fewest_changes(*asked, steps=steps)
    assert answer.complete and len(answer.ways) == ways
    enough = 100 - steps.left
    assert fewest_changes(*asked, steps=Steps(enough)) == answer
    stopped = [fewest_changes(*asked, steps=Steps(limit)) for limit in range(enough)]
    assert stopped and not any(one.complete or one.fits for one in stopped)
    # What it had found by then it gives.
    assert {len(one.ways) for one in stopped} == {0, *range(ways)}


def test_one_search_of_several_takes_its_share_and_no_more():
    whole = Steps(5)
    first = whole.share(3)
    assert [first.take() for _ in range(4)] == [True, True, True, False]
    assert first.ran_out and not whole.ran_out and whole.left == 2
    # The next has a share of its own, as far as there is anything left of the whole.
    second = whole.share(3)
    assert [second.take() for _ in range(3)] == [True, True, False]
    assert second.ran_out and whole.ran_out


# ---------------------------------------------------------------------------
# Against trying everything
# ---------------------------------------------------------------------------


def _random_times(draw: random.Random) -> str:
    parts = []
    for day in draw.sample(DAYS[:3], draw.choice([1, 2, 2])):
        start = 8 * 60 + 30 * draw.randrange(6)
        end = start + draw.choice([50, 75])
        parts.append(f"{day} {start // 60:02}:{start % 60:02}-{end // 60:02}:{end % 60:02}")
    return "; ".join(parts)


def _random_week(draw: random.Random, partly: float = 0) -> tuple[Row, list[Row]]:
    """A course to fit in, and four of a week: registered, planned, open or there for good.
    Of so many of the sections a class is missing."""
    names = [f"CS90{course} M{label}" for course in range(1, 6) for label in range(1, 5)]
    half_known = tuple(name for name in names if partly and draw.random() < partly)
    term = Term({name: _random_times(draw) for name in names}, partly=half_known)
    week = []
    for course in ("CS902", "CS903", "CS904", "CS905"):
        first, *others = draw.sample(["M1", "M2", "M3", "M4"], draw.choice([1, 3, 4, 4]))
        split = draw.choice([0, 0, 0, 0, len(others), len(others) // 2])
        week.append(
            Row(
                course,
                term.of(course, first),
                free=term.of(course, " ".join(others[:split])),
                change=term.of(course, " ".join(others[split:])),
            )
        )
    return term.wanted("CS901", " ".join(draw.sample(["M1", "M2", "M3", "M4"], 2))), week


def _clash(one: Section, other: Section) -> bool:
    return any(
        a.day == b.day and a.start < b.end and b.start < a.end
        for a in one.meetings
        for b in other.meetings
    )


def _everything(wanted: Row, week: list[Row]):
    """Every week with the course in it: where each course is that moved, what it costs in
    changes, and whether each of them had to."""
    for new in wanted.free:
        for seats in itertools.product(*((*row.here, *row.free, *row.change) for row in week)):
            moved = {r.course: s for r, s in zip(week, seats, strict=True) if s not in r.here}
            put = [new, *moved.values()]
            stay = [s for r, s in zip(week, seats, strict=True) if r.course not in moved]
            # What was there before may already meet at one time. What is put somewhere may not.
            if any(_clash(a, b) for a, b in itertools.combinations(put, 2)) or any(
                _clash(a, b) for a in put for b in stay
            ):
                continue
            pushed, reached = {new}, set()
            while pushed:
                by = pushed.pop()
                for row in week:
                    if row.course in moved and row.course not in reached:
                        if _clash(row.here[0], by):
                            reached.add(row.course)
                            pushed.add(moved[row.course])
            cost = sum(moved[r.course] in r.change for r in week if r.course in moved)
            yield frozenset(s.id for s in put), cost, reached == set(moved)


def test_the_search_finds_what_trying_everything_finds_and_nothing_else():
    draw = random.Random(20261226)
    seen: Counter[str] = Counter()
    for _ in range(1000):
        wanted, week = _random_week(draw)
        possible = list(_everything(wanted, week))
        for most in (0, 1, 2):
            found = [
                frozenset(change.new.id for change in (*way.changes, *way.moved))
                for way in make_room([wanted], week, most=most)
            ]
            assert len(found) == len(set(found)), "a way was given twice"
            assert set(found) == {put for put, cost, needed in possible if needed and cost <= most}
        # Whatever else could be changed as well, nobody gets away with fewer changes.
        cheapest = min((cost for _put, cost, _needed in possible), default=9)
        answer = fewest_changes([wanted], week)
        assert answer.complete and answer.fits == (cheapest == 0)
        assert bool(answer.ways) == (cheapest in (1, 2))
        assert all(len(way.switches) == cheapest for way in answer.ways)
        if answer.ways:
            asks = [
                way.asks
                for way in make_room([wanted], week, most=cheapest)
                if len(way.switches) == cheapest
            ]
            assert answer.ways[0].asks == min(asks)
        seen["fits" if answer.fits else str(cheapest) if answer.ways else "none"] += 1
    assert min(seen[kind] for kind in ("fits", "1", "2", "none")) >= 20, seen


def test_that_nothing_helps_is_said_exactly_where_no_unknown_time_leaves_a_way_open():
    """Trying everything twice: with the sections whose times are known, and with all of them, as
    if the rest of their week were free."""
    draw = random.Random(20261227)
    seen: Counter[str] = Counter()

    def cheapest(wanted: Row, week: list[Row]) -> int:
        return min((cost for _put, cost, _needed in _everything(wanted, week)), default=9)

    def known(row: Row) -> Row:
        return replace(
            row,
            free=tuple(s for s in row.free if s.readable),
            change=tuple(s for s in row.change if s.readable),
        )

    for _ in range(1000):
        wanted, week = _random_week(draw, partly=0.3)
        answer = fewest_changes([wanted], week)
        need = cheapest(known(wanted), [known(row) for row in week])
        assert (answer.fits, bool(answer.ways)) == (need == 0, need in (1, 2))
        if need > 2:
            week_is_known = all(section.readable for row in week for section in row.here)
            might = cheapest(wanted, week) <= 2
            assert answer.complete == (week_is_known and not might)
            seen[f"{week_is_known} {might}"] += 1
    assert len(seen) == 4 and min(seen.values()) >= 20, seen
