"""The look ahead of the graduation forecast (``core/services/fewest_terms.py``, ADR-028).

Its answers are compared with a search through EVERY possible plan, on small plans made up at
random. That search takes no shortcut, and it has the rules written down a second time, in
``_allowed``. The examples after it say in words what the look ahead is for.
"""

from __future__ import annotations

import random
from collections.abc import Collection, Iterator
from dataclasses import replace
from itertools import combinations

import pytest

from core.services import fewest_terms
from core.services.fewest_terms import LookAhead, OpenCourse, Standing

#: No made-up plan is followed any further than this.
LONGEST = 8


def _allowed(
    look: LookAhead, chosen: Collection[str], left: Collection[str], standing: Standing
) -> bool:
    """The rules of the forecast for one term: may ``chosen`` be taken in it?"""
    for course in (look.courses[code] for code in left):
        due_now = course.right_after in standing.just_taken
        if due_now and course.code not in chosen:
            return False
        if course.code not in chosen:
            continue
        if not due_now and course.term > standing.term:
            return False
        if not due_now and not course.any_half and course.term % 2 != standing.term % 2:
            return False
        if course.needs & set(left) or course.hours > standing.hours:
            return False
    taken = [look.courses[code] for code in chosen]
    return (
        sum(course.credits for course in taken) <= look.max_credits
        and sum(course.elective for course in taken) <= look.electives[standing.term % 2]
    )


def _next(look: LookAhead, chosen: Collection[str], standing: Standing) -> Standing:
    hours = standing.hours + sum(look.courses[code].credits for code in chosen)
    return Standing(standing.term + 1, hours, frozenset(chosen))


def _every_term(
    look: LookAhead, left: frozenset[str], standing: Standing
) -> Iterator[frozenset[str]]:
    for size in range(len(left) + 1):
        for chosen in combinations(sorted(left), size):
            if _allowed(look, chosen, left, standing):
                yield frozenset(chosen)


def _shortest(look: LookAhead, left: Collection[str], standing: Standing) -> int | None:
    """The number of terms of the shortest plan, from all the plans there are."""
    states = {frozenset(left): {standing}}
    for terms in range(LONGEST + 1):
        if frozenset() in states:
            return terms
        after: dict[frozenset[str], set[Standing]] = {}
        for still_left, standings in states.items():
            for now in standings:
                for chosen in _every_term(look, still_left, now):
                    then = _next(look, chosen, now)
                    projects = then.just_taken & look._first_projects
                    after.setdefault(still_left - chosen, set()).add(
                        Standing(then.term, then.hours, projects)
                    )
        states = after
    return None


def _made_up(rng: random.Random) -> tuple[LookAhead, Standing]:
    courses = []
    for number in range(rng.randint(2, 6)):
        kind = rng.choice(["required", "required", "free elective", "programme elective"])
        courses.append(
            OpenCourse(
                code=f"C{number}",
                credits=rng.randint(1, 4),
                term=rng.randint(1, 8),
                needs=frozenset(f"C{before}" for before in range(number) if rng.random() < 0.15),
                hours=rng.choice([0, 0, 0, 0, rng.randint(1, 30)]),
                any_half=kind != "required",
                elective=kind == "programme elective",
            )
        )
    in_half = [sum(c.elective and c.term % 2 == half for c in courses) for half in (0, 1)]
    project_one = OpenCourse("P1", rng.randint(1, 4), rng.randint(1, 8), hours=rng.choice([0, 12]))
    needs = {"P1"} | {course.code for course in courses if rng.random() < 0.2}
    project_two = OpenCourse("P2", 3, rng.randint(1, 8), frozenset(needs), right_after="P1")
    projects = rng.choice(["both", "both", "both", "II is due", "II was left behind", "none"])
    if projects == "both":
        courses.append(project_one)
    if projects != "none":
        courses.append(project_two)
    look = LookAhead(
        courses,
        max_credits=rng.randint(4, 8),
        # An elective that is passed already keeps its place.
        electives=(in_half[0] + rng.randint(0, 1), in_half[1] + rng.randint(0, 1)),
    )
    just_taken = frozenset({"P1"} if projects == "II is due" else ())
    return look, Standing(rng.randint(1, 8), rng.randint(0, 20), just_taken)


@pytest.mark.parametrize("seed", range(10))
def test_no_plan_is_shorter_than_the_one_it_finds(seed: int) -> None:
    rng = random.Random(seed)
    lengths = []
    for _ in range(100):
        look, start = _made_up(rng)
        fewest = _shortest(look, look.courses, start)
        lengths.append(fewest)

        assert look.fewest_terms(look.courses, start, below=LONGEST + 1) == fewest
        if fewest is not None:
            assert look.fewest_terms(look.courses, start, below=fewest) is None

            left, now = frozenset(look.courses), start
            for chosen in look.plan(look.courses, start, fewest) or []:
                assert _allowed(look, chosen, left, now)
                left, now = left - set(chosen), _next(look, chosen, now)
            assert not left

    # Short plans, long ones, and some that have no end. One kind alone would say little.
    assert {None, 2, 3, 4, 5, 6} <= set(lengths)


def _in_time(
    look: LookAhead, chosen: Collection[str], left: frozenset[str], now: Standing, terms: int
) -> bool:
    """Whether the rest can be taken in ``terms`` when ``chosen`` is taken now."""
    rest = _shortest(look, left - set(chosen), _next(look, chosen, now))
    return rest is not None and rest <= terms


@pytest.mark.parametrize("seed", range(10, 20))
def test_the_usual_choice_stays_wherever_it_costs_no_term(seed: int) -> None:
    """And where it costs one, as much of it stays as can be, its first courses before the others."""
    rng = random.Random(seed)
    stayed = changed = 0
    for _ in range(60):
        look, now = _made_up(rng)
        left = frozenset(look.courses)
        fewest = _shortest(look, left, now)
        if fewest is None:
            continue
        for terms in range(fewest - 1, -1, -1):
            allowed = list(_every_term(look, left, now))
            usual = sorted(rng.choice(allowed), key=lambda _code: rng.random())
            chosen = look.nearest(usual, left, now, terms + 1)

            assert _allowed(look, chosen, left, now)
            assert _in_time(look, chosen, left, now, terms)
            if _in_time(look, usual, left, now, terms):
                stayed += 1
                assert chosen == usual
            else:
                changed += 1
                possible = [
                    choice for choice in allowed if _in_time(look, choice, left, now, terms)
                ]
                most = max([code in choice for code in usual] for choice in possible)
                assert [code in chosen for code in usual] == most
            left, now = left - set(chosen), _next(look, chosen, now)
        assert not left

    assert stayed > 20
    assert changed > 20


@pytest.mark.parametrize("seed", range(20, 26))
def test_what_it_keeps_from_one_question_is_right_for_the_next(seed: int) -> None:
    """One report asks for many students of a plan, and for many registrations of one student."""
    rng = random.Random(seed)
    for _ in range(40):
        look, begins = _made_up(rng)
        for _ in range(5):
            passed = {code for code in look.courses if rng.random() < 0.3}
            hours = begins.hours + sum(look.courses[code].credits for code in passed)
            start = Standing(
                begins.term + rng.choice([0, 0, 1]),
                hours + rng.choice([0, 0, 2]),
                frozenset(passed if rng.random() < 0.5 else begins.just_taken),
            )
            left = look.courses.keys() - passed

            assert look.fewest_terms(left, start, below=LONGEST + 1) == _shortest(look, left, start)


# ── what it is for, in words ─────────────────────────────────────


def _look(*courses: OpenCourse, max_credits: int = 6, electives: tuple[int, int] = (1, 1)):
    return LookAhead(courses, max_credits=max_credits, electives=electives)


def test_a_course_that_runs_once_a_year_goes_before_one_that_can_wait() -> None:
    """The recommender may put the free elective first, and then the plan has three terms."""
    look = _look(
        OpenCourse("BIG", 3, term=4),
        OpenCourse("FREE", 3, term=4, any_half=True),
        OpenCourse("YEARLY", 3, term=4),
    )
    start = Standing(term=4, hours=0)

    assert look.fewest_terms(look.courses, start, below=3) == 2
    assert look.nearest(["BIG", "FREE"], look.courses, start, 2) == ["BIG", "YEARLY"]


def test_the_free_elective_goes_between_the_two_terms_of_the_others() -> None:
    """The four that run once a year fill terms 4 and 6. The recommender would start with FREE."""
    look = _look(
        *(OpenCourse(code, 3, term=4) for code in ("A", "B", "C", "D")),
        OpenCourse("FREE", 3, term=4, any_half=True),
    )
    start = Standing(term=4, hours=0)

    assert look.fewest_terms(look.courses, start, below=9) == 3
    assert look.nearest(["FREE", "A"], look.courses, start, 3) == ["A", "B"]


def test_a_choice_that_costs_no_term_stays_though_it_is_not_its_own() -> None:
    look = _look(
        OpenCourse("BIG", 3, term=4),
        OpenCourse("FREE1", 3, term=4, any_half=True),
        OpenCourse("FREE2", 3, term=4, any_half=True),
    )
    start = Standing(term=4, hours=0)
    usual = ["FREE2", "BIG"]

    assert look.plan(look.courses, start, 2) == [["BIG", "FREE1"], ["FREE2"]]
    assert look.nearest(usual, look.courses, start, 2) == usual


def test_project_one_waits_where_project_two_could_not_follow_it_at_once() -> None:
    """Project II needs SKILLS as well, which runs in even terms only. Taken in term 3, Project I
    would call for Project II in term 4, and SKILLS is not done by then."""
    look = _look(
        OpenCourse("PROJECT1", 3, term=3),
        OpenCourse("SKILLS", 3, term=4),
        OpenCourse(
            "PROJECT2", 3, term=4, needs=frozenset({"PROJECT1", "SKILLS"}), right_after="PROJECT1"
        ),
    )

    assert look.plan(look.courses, Standing(term=3, hours=0), 4) == [
        [],
        ["SKILLS"],
        ["PROJECT1"],
        ["PROJECT2"],
    ]
    assert look.fewest_terms(look.courses, Standing(term=3, hours=0), below=9) == 4


def test_project_one_waits_for_what_project_two_needs_where_one_of_them_fits() -> None:
    """The two look alike: three hours, the same terms, and Project II after both. But Project I
    can be left for the next year, and SKILLS cannot."""
    look = _look(
        OpenCourse("PROJECT1", 3, term=4),
        OpenCourse("SKILLS", 3, term=4),
        OpenCourse(
            "PROJECT2", 3, term=5, needs=frozenset({"PROJECT1", "SKILLS"}), right_after="PROJECT1"
        ),
        max_credits=3,
    )

    assert look.plan(look.courses, Standing(term=4, hours=0), 4) == [
        ["SKILLS"],
        [],
        ["PROJECT1"],
        ["PROJECT2"],
    ]


def test_the_training_waits_for_its_hours() -> None:
    look = _look(
        OpenCourse("TRAINING", 6, term=4, hours=12),
        OpenCourse("A", 6, term=1, any_half=True),
        OpenCourse("B", 3, term=1, any_half=True),
    )

    assert look.fewest_terms(look.courses, Standing(term=4, hours=3), below=9) == 3
    assert look.fewest_terms(look.courses, Standing(term=4, hours=2), below=9) is None


def test_a_term_has_no_more_electives_than_the_plan_has_in_its_half() -> None:
    electives = [OpenCourse(f"E{n}", 1, term=1, any_half=True, elective=True) for n in range(4)]
    look = LookAhead(electives, max_credits=18, electives=(1, 2))

    assert [len(term) for term in look.plan(look.courses, Standing(4, 0), 3) or []] == [1, 2, 1]
    assert look.fewest_terms(look.courses, Standing(term=5, hours=0), below=9) == 3


def test_a_search_that_gets_long_gives_up_and_changes_nothing(monkeypatch) -> None:
    look = _look(OpenCourse("FREE", 6, term=4, any_half=True), OpenCourse("YEARLY", 6, term=4))
    start = Standing(term=4, hours=0)

    with monkeypatch.context() as short_of_time:
        # Enough for one look at two terms, and none after it.
        short_of_time.setattr(fewest_terms, "MOST_WORK", 2**2)
        assert look.fewest_terms(look.courses, start, below=3) is None
        assert look.nearest(["FREE"], look.courses, start, 2) == ["FREE"]

    # And it does not take that for an answer the next time.
    assert look.fewest_terms(look.courses, start, below=3) == 2
    assert look.nearest(["FREE"], look.courses, start, 2) == ["YEARLY"]


def test_two_students_with_the_same_courses_left_can_differ_in_their_hours() -> None:
    """The training needs 6. With 2 there are 6 when term 4 begins, and with none there are 4."""
    look = _look(
        OpenCourse("TRAINING", 6, term=4, hours=6),
        OpenCourse("A", 4, term=1, any_half=True),
        OpenCourse("B", 4, term=1, any_half=True),
    )

    assert look.fewest_terms(look.courses, Standing(term=3, hours=2), below=9) == 3
    assert look.fewest_terms(look.courses, Standing(term=3, hours=0), below=9) == 4


def test_the_same_rest_is_worked_out_once() -> None:
    """The best registration for a student is found by a thousand forecasts, and most of them come
    to the same few rests."""
    look = _look(OpenCourse("FREE", 6, term=4, any_half=True), OpenCourse("YEARLY", 6, term=4))

    def work() -> int:
        assert look.plan(look.courses, Standing(term=4, hours=0), 2) == [["YEARLY"], ["FREE"]]
        return fewest_terms.MOST_WORK - look._work_left

    assert work() == 2**2 + 2**1
    assert work() == 2**2


def test_a_plan_with_more_terms_than_it_looks_at_is_not_found() -> None:
    def chain(length: int) -> LookAhead:
        return _look(
            *(
                OpenCourse(f"{n}", 1, term=1, any_half=True, needs=frozenset({f"{n - 1}"}))
                for n in range(length)
            )
        )

    most = fewest_terms.MOST_TERMS
    for length, expected in ((most, most), (most + 1, None)):
        look = chain(length)
        assert look.fewest_terms(look.courses, Standing(1, 0), below=40) == expected


def _beginner(seed: int) -> tuple[LookAhead, Standing]:
    """A student with most of the plan left. It is of the size of a real one: 46 rows in ten terms,
    a project in terms 8 and 9, and a training at the end that needs 100 hours or all the others."""
    rng = random.Random(seed)
    free = {(3, 4), (4, 4), (5, 4), (6, 4)}
    of_the_programme = {(8, 4), (9, 2), (9, 3)}
    courses: dict[str, OpenCourse] = {}
    for term in range(1, 10):
        for number in range(5):
            elective = (term, number) in of_the_programme
            any_half = elective or (term, number) in free
            follows = term > 1 and number < 3 and not elective
            needs = {f"{term - 1}-{rng.randrange(4)}"} if follows else set()
            credits = (3 if elective else 2) if any_half else rng.choice([3, 4, 4])
            code = f"{term}-{number}"
            courses[code] = OpenCourse(
                code, credits, term, frozenset(needs), any_half=any_half, elective=elective
            )
    courses["9-4"] = OpenCourse("9-4", 3, 9, frozenset({"8-0"}), right_after="8-0")
    all_others = sum(course.credits for course in courses.values())
    courses["10-0"] = OpenCourse("10-0", 6, 10, hours=rng.choice([100, all_others, all_others]))

    level, share = rng.randint(5, 13), rng.choice([0.3, 0.5, 0.7])
    passed: set[str] = set()
    for course in courses.values():
        if course.term < min(level, 10) and course.needs <= passed and rng.random() < share:
            passed.add(course.code)
    look = LookAhead(
        [
            replace(course, needs=course.needs - passed)
            for course in courses.values()
            if course.code not in passed
        ],
        max_credits=18,
        electives=(1, 2),
    )
    return look, Standing(level, sum(courses[code].credits for code in passed))


@pytest.mark.parametrize("seed", [376, 503, 783, 794])
def test_one_look_settles_a_student_with_most_of_the_plan_left(seed: int) -> None:
    """The search runs while the student waits for the page. These four are chosen from a thousand:
    whichever shortcut is taken out of the search, one of them needs 60 looks and more."""
    look, start = _beginner(seed)

    fewest = look.fewest_terms(look.courses, start, below=fewest_terms.MOST_TERMS + 1)

    # The last search is the one that shows that nothing shorter exists.
    assert fewest
    assert fewest_terms.MOST_WORK - look._work_left == 2 ** (fewest - 1)


def test_what_is_not_in_the_plan_is_never_taken() -> None:
    look = _look(OpenCourse("AA", 3, term=1))
    start = Standing(term=1, hours=0)

    assert look.plan({"AA"}, start, 4) == [["AA"]]
    assert look.plan({"AA", "OUT101"}, start, 4) is None


def test_nothing_left_to_take_needs_no_term() -> None:
    assert _look().fewest_terms((), Standing(term=9, hours=0), below=2) == 0
