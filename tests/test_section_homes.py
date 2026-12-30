"""How many sections each department opens (owner, 2026-12-30; core/services/section_homes.py).

* SH1 — a department opens a section for every full limit of its own students;
* SH2 — half a section or more left over opens one more at home;
* SH3 — fewer than that take the free seats of the other departments;
* SH4 — with too few free seats elsewhere, as few sections as possible are opened, where
  the fewest regular students have to leave;
* SH5 — on any numbers: everybody has a seat, nobody opens more than for their own;
* SH6 — the names of the sections, the small raises and the last section.
"""

from __future__ import annotations

import math
import random
from itertools import product

import pytest

from core.services.section_homes import (
    Need,
    Raise,
    Share,
    deal_departments,
    share_sections,
    small_raises,
    students_of_the_last_section,
)


def opened(*needs: tuple[str, int, int, int]) -> dict[str, tuple[int, int, int]]:
    """(department, regular, irregular, limit) each -> {department: (sections, away, free)}"""
    return {
        share.department: (share.sections, share.away, share.free)
        for share in share_sections(Need(*need) for need in needs)
    }


@pytest.mark.parametrize(
    ("needs", "expected"),
    [
        # SH1: the irregular students count too, "under their department".
        pytest.param([("CS", 40, 10, 25)], {"CS": (2, 0, 0)}, id="full sections"),
        pytest.param([("CS", 1, 0, 40)], {"CS": (1, 0, 39)}, id="one student has a section"),
        # Each department by its own limit.
        pytest.param(
            [("CS", 40, 0, 20), ("IS", 50, 0, 25)],
            {"CS": (2, 0, 0), "IS": (2, 0, 0)},
            id="own limits",
        ),
        # SH2: 25 of 50 left over is half a section; the free seats of IS do not matter.
        pytest.param(
            [("CS", 75, 0, 50), ("IS", 30, 0, 60)],
            {"CS": (2, 0, 25), "IS": (1, 0, 30)},
            id="half a section stays at home",
        ),
        # SH3: "just over the limit of the section": no new section for two students.
        pytest.param(
            [("CS", 52, 0, 50), ("IS", 30, 0, 50)],
            {"CS": (1, 2, 0), "IS": (1, 0, 20)},
            id="a few take free seats elsewhere",
        ),
        pytest.param(
            [("CS", 74, 0, 50), ("IS", 30, 0, 60)],
            {"CS": (1, 24, 0), "IS": (1, 0, 30)},
            id="less than half a section",
        ),
        # A department with a few students of a course opens nothing when others have seats.
        pytest.param(
            [("CS", 3, 0, 50), ("IS", 40, 0, 50)],
            {"CS": (0, 3, 0), "IS": (1, 0, 10)},
            id="no section for three",
        ),
        # SH4: no free seat elsewhere.
        pytest.param([("CS", 52, 0, 50)], {"CS": (2, 0, 48)}, id="nobody else teaches it"),
        pytest.param(
            [("CS", 52, 0, 50), ("IS", 49, 0, 50)],
            {"CS": (2, 0, 48), "IS": (1, 0, 1)},
            id="one free seat is too few for two",
        ),
        # One more is enough for both: at the department whose regular students would leave.
        pytest.param(
            [("CS", 50, 2, 50), ("IS", 52, 0, 50)],
            {"CS": (1, 2, 0), "IS": (2, 0, 48)},
            id="the irregular students leave",
        ),
        # Nobody regular leaves either way: where more students would have to leave.
        pytest.param(
            [("CS", 40, 12, 50), ("IS", 40, 18, 50)],
            {"CS": (1, 2, 0), "IS": (2, 0, 42)},
            id="fewer students leave",
        ),
        # As many leave either way: where more seats stay free, then the first by its code.
        pytest.param(
            [("CS", 42, 0, 40), ("IS", 52, 0, 50)],
            {"CS": (1, 2, 0), "IS": (2, 0, 48)},
            id="more free seats",
        ),
        pytest.param(
            [("CS", 52, 0, 50), ("IS", 52, 0, 50)],
            {"CS": (2, 0, 48), "IS": (1, 2, 0)},
            id="the first by its code",
        ),
        # One more at C (60 seats) would do for the 58, but none of them is of C.
        pytest.param(
            [("A", 24, 0, 50), ("B", 24, 0, 50), ("C", 60, 0, 60), ("D", 10, 0, 25)],
            {"A": (1, 0, 26), "B": (1, 0, 26), "C": (1, 0, 0), "D": (0, 10, 0)},
            id="nobody opens a section for others only",
        ),
        pytest.param([("CS", 0, 0, 50), ("IS", 5, 0, 50)], {"IS": (1, 0, 45)}, id="nobody asks"),
        pytest.param([("CS", 0, 0, 50)], {}, id="nobody at all"),
    ],
)
def test_sh1_to_sh4_the_sections_each_department_opens(needs, expected):
    assert opened(*needs) == expected
    assert opened(*reversed(needs)) == expected  # the order they are given in says nothing


def test_sh4b_the_irregular_students_leave_before_a_regular_one():
    room_elsewhere = Need("IS", 30, 0, 50)
    share, _of_is = share_sections([Need("CS", 48, 6, 50), room_elsewhere])
    assert (share.sections, share.away, share.regular_away) == (1, 4, 0)
    share, _of_is = share_sections([Need("CS", 52, 6, 50), room_elsewhere])
    assert (share.sections, share.away, share.regular_away) == (1, 8, 2)


@pytest.mark.parametrize("need", [("CS", 1, 0, 0), ("CS", -1, 0, 5), ("CS", 0, -1, 5)])
def test_sh4c_a_need_that_makes_no_sense_is_refused(need):
    with pytest.raises(ValueError):
        Need(*need)


def test_sh4d_a_department_counts_once():
    with pytest.raises(ValueError, match="once"):
        share_sections([Need("CS", 1, 0, 5), Need("CS", 2, 0, 5)])


@pytest.mark.parametrize("seed", range(30))
def test_sh5_everybody_has_a_seat_and_no_section_is_opened_for_nothing(seed):
    rng = random.Random(seed)
    for _ in range(40):
        needs = [
            Need(code, rng.randint(0, 120), rng.randint(0, 40), rng.choice([20, 25, 40, 50]))
            for code in ("A", "B", "C", "D", "E")[: rng.randint(1, 5)]
        ]
        shares = share_sections(needs)
        asking = [need for need in needs if need.students]
        assert [share.need for share in shares] == asking
        seats = sum(share.seats for share in shares)
        assert seats >= sum(need.students for need in asking)
        assert sum(share.away for share in shares) <= sum(share.free for share in shares)
        at_least = {}
        for share in shares:
            full, left = divmod(share.need.students, share.limit)
            assert share.sections <= math.ceil(share.need.students / share.limit)
            at_least[share.department] = full + (2 * left >= share.limit)
            assert share.sections >= at_least[share.department]
        # No way with fewer sections seats everybody and keeps those at home.
        fewer = (
            counts
            for counts in product(
                *(
                    range(at_least[need.department], math.ceil(need.students / need.limit) + 1)
                    for need in asking
                )
            )
            if sum(counts) < sum(share.sections for share in shares)
        )
        assert not any(
            sum(n * need.limit for n, need in zip(counts, asking, strict=True))
            >= sum(need.students for need in asking)
            for counts in fewer
        )


def test_sh6_the_departments_take_turns():
    shares = [
        Share(Need("CS", 60, 0, 30), 2),
        Share(Need("AIDS", 0, 2, 30), 0),
        Share(Need("IS", 80, 0, 30), 3),
        Share(Need("COE", 60, 0, 30), 2),
    ]
    assert deal_departments(shares) == ["IS", "COE", "CS", "IS", "COE", "CS", "IS"]
    assert deal_departments([]) == []


def test_sh6b_the_smallest_raise_that_saves_a_section():
    # Two departments, four sections: B needs two seats more in each, A three in its one.
    both = [Need("A", 42, 0, 40), Need("B", 101, 0, 50)]
    assert small_raises(both) == (Raise("B", 50, 52, 4, 3), Raise("A", 40, 43, 4, 3))
    # Five more is still a small raise, six is not.
    assert small_raises([Need("A", 45, 0, 40)]) == (Raise("A", 40, 45, 2, 1),)
    assert small_raises([Need("A", 46, 0, 40)]) == ()
    alone = [Need("AIDS", 40, 8, 45)]  # AI371 in the timetable the owner built
    assert small_raises(alone) == (Raise("AIDS", 45, 48, 2, 1),)
    assert small_raises(alone, highest=48) == (Raise("AIDS", 45, 48, 2, 1),)
    assert small_raises(alone, highest=47) == ()  # the largest lab has no more chairs
    assert small_raises([Need("AIDS", 51, 0, 45)]) == ()  # six more is not a small raise
    assert small_raises([Need("AIDS", 90, 0, 45)]) == ()  # nothing to save
    # One department's raise frees seats for another one too.
    both = [Need("CS", 48, 0, 45), Need("IS", 44, 0, 45)]
    assert small_raises(both) == (Raise("CS", 45, 47, 3, 2), Raise("IS", 45, 47, 3, 2))


def test_sh6c_the_students_a_last_section_is_open_for():
    def last(*needs):
        shares = share_sections(Need(*need) for need in needs)
        limits = [share.limit for share in shares for _section in range(share.sections)]
        return students_of_the_last_section(sum(need[1] + need[2] for need in needs), limits)

    assert last(("CS", 48, 0, 45)) == 3
    assert last(("CS", 90, 0, 45)) == 45
    # Half a section stays at home though IS has the seats: it could go.
    assert last(("CS", 75, 0, 50), ("IS", 30, 0, 60)) == 0
    # CS opens none, so its limit is no section's: one of 50 seats less.
    assert last(("CS", 3, 0, 10), ("IS", 90, 0, 50)) == 43
    assert last() == 0
    assert students_of_the_last_section(45, [25, 40]) == 5  # the smallest one goes
