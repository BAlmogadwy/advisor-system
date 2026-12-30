"""Who holds a section, and may two sections of one course stand at one time
(``core.services.timetable_section_holders``, owner 2026-12-30). Pure: no database."""

from __future__ import annotations

import itertools
import random
from dataclasses import replace

import pytest

from core.services import timetable_section_holders as th
from core.services.timetable_section_holders import SectionFacts

#: Five class times a day, as the registrar's own week has them.
WINDOWS = ((540, 615), (650, 725), (780, 855), (885, 960), (990, 1065))
EIGHT, TEN, ONE = ((d, *WINDOWS[i]) for d, i in ((0, 0), (0, 1), (0, 2)))


def facts(course: str, rows, *, n: int | None = None) -> list[SectionFacts]:
    """One course's sections. A row: (who, *meetings); who = None nobody, "?" somebody
    not known, a name in capitals typed by a person, any other name picked."""
    out = []
    for rank, (who, *meetings) in enumerate(rows, start=1):
        known = who not in (None, "?")
        out.append(
            SectionFacts(
                key=f"{course}_S{rank}",
                course_key=course,
                rank=rank,
                course_sections=n if n is not None else len(rows),
                people=frozenset({who}) if known else frozenset(),
                unknown=who == "?",
                typed=known and str(who).isupper(),
                meetings=tuple(meetings),
            )
        )
    return out


def may(rows, a: int, b: int, **kwargs) -> bool:
    return th.build_holders(facts("X", rows, **kwargs)).may_meet(f"X_S{a}", f"X_S{b}")


# ── May two sections meet? ───────────────────────────────────────────────


def test_two_teachers_may_teach_at_one_time_and_one_teacher_may_not() -> None:
    assert may([("ann",), ("bob",)], 1, 2)
    assert not may([("ann",), ("ann",)], 1, 2)


def test_up_to_three_sections_a_section_without_a_teacher_meets_no_other() -> None:
    rows = [("ann",), (None,), (None,)]
    assert not may(rows, 1, 2)
    assert not may(rows, 2, 3)
    # The course has more sections elsewhere in the timetable: then the rule of two.
    assert may(rows, 1, 2, n=4)


def test_above_three_only_the_two_of_one_supposed_teacher_never_meet() -> None:
    holders = th.build_holders(facts("X", [(None,)] * 5))
    assert holders.mates == {
        "X_S1": ("X_S2",),
        "X_S2": ("X_S1",),
        "X_S3": ("X_S4",),
        "X_S4": ("X_S3",),
    }
    assert not holders.may_meet("X_S1", "X_S2")
    for a, b in (("S1", "S3"), ("S1", "S5"), ("S2", "S4"), ("S4", "S5")):
        assert holders.may_meet(f"X_{a}", f"X_{b}")


def test_the_sections_of_one_teacher_two_by_two_are_those_the_week_shows_best() -> None:
    """Three sections of one teacher: S1 and S3 stand back to back, S2 on another day.
    The labels alone would say S1 and S2."""
    week = {"X_S1": [EIGHT], "X_S2": [(1, *WINDOWS[0])], "X_S3": [TEN], "X_S4": [EIGHT]}
    held = th.build_holders(
        facts("X", [("ann", EIGHT), ("ann", (1, *WINDOWS[0])), ("ann", TEN), ("bob", EIGHT)]),
        windows=WINDOWS,
    )
    assert held.two_by_two(week) == [("X_S1", "X_S3")]


def test_the_two_of_a_supposed_teacher_are_the_two_that_stand_back_to_back() -> None:
    # S1 08+ and S4 right after it; S2 and S3 the same on another day.
    rows = [(None, (0, 540, 615)), (None, (2, 540, 615)), (None, (2, 650, 725)), (None, TEN)]
    holders = th.build_holders(facts("X", rows), windows=WINDOWS)
    assert holders.mates["X_S1"] == ("X_S4",)
    assert holders.mates["X_S2"] == ("X_S3",)


def test_somebody_not_known_meets_nobody() -> None:
    rows = [("?",), ("ann",), (None,), (None,)]
    assert not any(may(rows, 1, other) for other in (2, 3, 4))


def test_a_helper_of_one_section_is_not_the_teacher_of_another_at_the_same_time() -> None:
    first, second, *rest = facts("X", [("ann",), ("bob",), (None,), (None,)])
    helped = [replace(first, helpers=frozenset({"bob"})), second, *rest]
    assert not th.build_holders(helped).may_meet("X_S1", "X_S2")
    # He is no teacher of the first section: the two do not ask to stand together.
    assert not th.build_holders(helped).one_person("X_S1", "X_S2")
    assert th.build_holders(helped).may_meet("X_S1", "X_S3")


def test_a_section_taken_from_its_teacher_during_a_run_meets_nobody() -> None:
    holders = th.build_holders(facts("X", [("ann",), ("bob",), ("cat",)]))
    assert holders.may_meet("X_S1", "X_S2")
    holders.released.add("X_S1")
    assert not holders.may_meet("X_S1", "X_S2")
    assert not holders.may_meet("X_S2", "X_S1")
    assert holders.may_meet("X_S2", "X_S3")
    holders.released.clear()
    assert holders.may_meet("X_S1", "X_S2")


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        ([("ann",), ("ann",)], th.ONE_TEACHER),
        ([(None,), (None,)], th.SUPPOSED),
        ([("ann",), (None,), (None,)], th.NO_TEACHER),
        ([(None,), (None,), (None,), (None,)], th.SUPPOSED),  # S1 and S2 are one person's
        ([("?",), ("ann",)], th.NOT_KNOWN),
    ],
)
def test_two_that_may_not_meet_are_told_why(rows, why) -> None:
    """The words of the pages. In a small course the section without a teacher may get
    the other's; mutation: say ``supposed`` for it, as for two without one."""
    holders = th.build_holders(facts("X", rows))
    for pair in (("X_S1", "X_S2"), ("X_S2", "X_S1")):
        assert not holders.may_meet(*pair)
        assert holders.why_not(*pair) == why


def test_a_helper_with_both_sections_is_the_one_teacher_named() -> None:
    first, second = facts("X", [("ann",), ("bob",)])
    holders = th.build_holders([replace(first, helpers=frozenset({"bob"})), second])
    assert holders.why_not("X_S1", "X_S2") == th.ONE_TEACHER


# ── Which sections want to stand back to back ────────────────────────────


def test_the_sections_of_one_person_belong_together() -> None:
    holders = th.build_holders(facts("X", [("ann",), ("ann",), ("bob",), (None,), (None,)]))
    assert holders.one_person("X_S1", "X_S2")
    assert not holders.one_person("X_S1", "X_S3")
    assert holders.one_person("X_S4", "X_S5")
    assert not holders.one_person("X_S3", "X_S4")


def test_in_a_small_course_the_sections_without_a_teacher_have_one_supposed_teacher() -> None:
    holders = th.build_holders(facts("X", [(None,), ("ann",), (None,)]))
    assert holders.one_person("X_S1", "X_S3")
    assert not holders.one_person("X_S1", "X_S2")
    assert holders.mates == {"X_S1": ("X_S3",), "X_S3": ("X_S1",)}


@pytest.mark.parametrize(
    ("end", "start", "expected"),
    [
        (615, 650, th.DIRECT),  # 09:00-10:15, then 10:50
        (725, 780, th.OVER_NOON),  # the noon break between them
        (615, 780, th.NOT_ADJACENT),  # a class time fits between
        (855, 885, th.DIRECT),
        (725, 650, th.NOT_ADJACENT),  # not after it
    ],
)
def test_back_to_back_is_the_next_class_time(end, start, expected) -> None:
    holders = th.SectionHolders(of={}, windows=WINDOWS)
    assert holders.adjacency(end, start) == expected
    assert holders.meetings_adjacency((0, start, start + 75), (0, end - 75, end)) == expected
    assert holders.meetings_adjacency((1, start, start + 75), (0, end - 75, end)) == 0


def test_past_an_hour_and_a_half_nothing_is_back_to_back() -> None:
    holders = th.SectionHolders(of={}, windows=((540, 615), (705, 780), (720, 795)))
    assert holders.adjacency(615, 705) == th.DIRECT
    assert holders.adjacency(615, 720) == th.NOT_ADJACENT


def test_no_exchange_makes_the_pairs_better() -> None:
    """Not two pairs the other way round, nor one of a pair with one left alone.
    Mutation: stop after ``_to_largest``."""
    rng = random.Random(20261230)
    for _ in range(300):
        count = rng.randint(3, 8)
        fits = [[False] * count for _ in range(count)]
        worth = [[0] * count for _ in range(count)]
        for i, j in itertools.combinations(range(count), 2):
            fits[i][j] = fits[j][i] = rng.random() < 0.6
            worth[i][j] = worth[j][i] = rng.randint(0, 5)
        mate = th._best_pairs(count, fits, worth)
        pairs = [(i, j) for i, j in enumerate(mate) if i < j]
        alone = [i for i, j in enumerate(mate) if j < 0]
        for (a, b), c in itertools.product(pairs, alone):
            for one in (a, b):
                assert not fits[one][c] or worth[one][c] <= worth[a][b]
        for (a, b), pair in itertools.combinations(pairs, 2):
            for c, d in (pair, pair[::-1]):
                if fits[a][c] and fits[b][d]:
                    assert worth[a][c] + worth[b][d] <= worth[a][b] + worth[c][d]


def test_without_class_times_a_short_gap_is_back_to_back() -> None:
    holders = th.SectionHolders(of={})
    assert holders.adjacency(600, 610) == th.DIRECT
    assert holders.adjacency(600, 630) == th.NOT_ADJACENT


# ── What is wrong with a week ────────────────────────────────────────────


def wrong(rows, **kwargs) -> list[tuple[str, str]]:
    members = facts("X", rows, **kwargs)
    return th.forbidden_pairs(members, th.build_holders(members))


def test_more_sections_at_one_time_than_supposed_teachers_is_wrong() -> None:
    # Four without a teacher: two supposed teachers, so a third at one time is wrong.
    assert wrong([(None, EIGHT), (None, EIGHT), (None, TEN), (None, TEN)]) == []
    assert len(wrong([(None, EIGHT), (None, EIGHT), (None, EIGHT), (None, TEN)])) == 1
    assert len(wrong([(None, EIGHT)] * 4)) == 2


def test_two_that_must_share_a_supposed_teacher_are_the_two_that_overlap_least() -> None:
    both_days = (EIGHT, (2, 540, 615))
    rows = [(None, *both_days), (None, *both_days), (None, EIGHT), (None, EIGHT)]
    # S1 with S2 would be two classes at one time, S1 with S3 is one.
    assert wrong(rows) == [("X_S1", "X_S3"), ("X_S2", "X_S4")]


def test_a_typed_name_never_makes_a_week_wrong() -> None:
    """Two supposed teachers of four sections, S1 with S3 and S2 with S4. A person
    names S3's and S4's teachers: S1 and S2, at one time, are left without a partner,
    and nobody moved a class."""
    rows = [(None, EIGHT), (None, EIGHT), (None, TEN), (None, TEN)]
    typed = [*rows[:2], ("ANN", TEN), ("BOB", TEN)]
    assert wrong(typed) == []
    assert th.build_holders(facts("X", typed)).extra == {"X": 1}  # but two are to be found
    # A pick of the planner may not do the same: its names are no excuse.
    picked = [*rows[:2], ("ann", TEN), ("bob", TEN)]
    assert wrong(picked) == [("X_S1", "X_S2")]


def _random_week(rng: random.Random) -> list[SectionFacts]:
    """A crowded week: most sections at the same class time of the same day."""
    rows = []
    for _ in range(rng.randint(2, 9)):
        who = rng.choice((None, None, None, "ann", "bob", "ANN", "CAT", "?"))
        meetings = []
        for day in rng.choice(((), (0,), (0,), (0,), (0, 1), (1,))):
            start, end = WINDOWS[rng.choice((0, 0, 0, 1))]
            meetings.append((day, start, end))
        rows.append((who, *meetings))
    return facts("X", rows, n=rng.choice((None, 4, 12)))


def _fewest_supposed(nameless: list[SectionFacts]) -> int:
    """Brute force: the fewest people that teach ``nameless``, two each at most."""
    if not nameless:
        return 0
    first, *rest = nameless
    best = 1 + _fewest_supposed(rest)
    for other in rest:
        if not th.meetings_clash(first.meetings, other.meetings):
            best = min(best, 1 + _fewest_supposed([s for s in rest if s is not other]))
    return best


def test_a_week_is_wrong_exactly_when_the_people_do_not_suffice() -> None:
    rng = random.Random(20261230)
    seen_wrong = 0
    for _ in range(400):
        members = _random_week(rng)
        if not th.is_large(members):
            continue
        holders = th.build_holders(members)
        nameless = [s for s in members if s.is_nameless]
        typed = sum(1 for s in members if s.typed)
        short = max(0, _fewest_supposed(nameless) - th.supposed_allowed(len(nameless), typed))
        both = {s.key for s in nameless}
        found = [p for p in th.forbidden_pairs(members, holders) if set(p) <= both]
        assert len(found) == short
        seen_wrong += bool(short)
        # Everybody named keeps to the plain rule: one person, one place.
        for a, b in itertools.combinations(members, 2):
            if a.people and b.people:
                assert holders.may_meet(a.key, b.key) == a.people.isdisjoint(b.people)
            if a.unknown or b.unknown:
                assert not holders.may_meet(a.key, b.key)
    assert seen_wrong > 10  # the check has something to find


def test_the_answer_does_not_depend_on_the_order_of_the_sections() -> None:
    rng = random.Random(7)
    for _ in range(100):
        members = _random_week(rng)
        shuffled = members[:]
        rng.shuffle(shuffled)
        a, b = th.build_holders(members), th.build_holders(shuffled)
        assert (a.of, a.team, a.mates, a.extra) == (b.of, b.team, b.mates, b.extra)


# ── The scope ────────────────────────────────────────────────────────────


def test_outside_a_scope_the_old_rule_holds() -> None:
    assert th.holders_in_force() is None
    assert not th.may_meet("X_S1", "X_S2")
    assert th.belong_together("X_S1", "X_S2")


def test_inside_a_scope_its_holders_answer_and_a_section_they_do_not_know_meets_nobody() -> None:
    outer = th.build_holders(facts("X", [("ann",), ("bob",)]))
    inner = th.build_holders(facts("X", [("ann",), ("ann",)]))
    with th.holders_scope(outer):
        assert th.may_meet("X_S1", "X_S2")
        assert not th.belong_together("X_S1", "X_S2")
        assert not th.may_meet("X_S1", "Y_S1")
        with th.holders_scope(inner):
            assert not th.may_meet("X_S1", "X_S2")
            assert th.belong_together("X_S1", "X_S2")
        with th.holders_scope(None):
            assert not th.may_meet("X_S1", "X_S2")
        assert th.may_meet("X_S1", "X_S2")
    assert th.holders_in_force() is None


def test_the_two_numbers_are_those_of_the_teacher_limit() -> None:
    from core.services import section_teacher_assignment as sta

    assert th.SUPPOSED_SECTIONS == sta.D10_MAX_SECTIONS
    assert th.SUPPOSED_ABOVE == sta.D10_APPLIES_ABOVE
