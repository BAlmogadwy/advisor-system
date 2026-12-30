"""The workspace pages with ``TIMETABLE_SAME_TIME_TEACHERS``: the board's alarms, what a
move and a new section are told before they are saved, the publish check, the suggested
moves, and the generator that does not know the rule.

The rule: tests/test_section_holders.py. The planner: tests/test_same_time_teachers.py.
The words: tests/frontend/timetable-same-time.test.cjs.
"""

from __future__ import annotations

import itertools
import random
import re
import sys
from collections import Counter
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import (
    DeliveryBoard,
    PlannerJob,
    ProgrammeRequirement,
    Room,
    SectionPlacement,
    Student,
    TimetableRepairCandidate,
)
from core.services import timetable_repair as repair
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.timetable_flags import SCHEDULER_NOT_WITH_SAME_TIME
from core.services.timetable_move_suggestions import _Candidates
from core.services.timetable_optimizer_v2 import build_section_states_for_scenario
from core.services.timetable_repair import _hard_feasibility_rejections_for_move_set
from core.services.timetable_workspace import (
    _pairs_at_one_time,
    check_publish_readiness,
    course_classes,
    course_week_of,
    create_planned_section_placements,
    detect_board_conflicts,
    detect_cross_board_conflicts,
    preview_placement_slot_candidates,
    preview_placement_student_evidence,
    preview_planned_section_slot_candidates,
    validate_placement,
)
from tests import one_teacher_support as ots
from tests.one_teacher_support import FLAG_ON
from tests.test_generate_custom_slots import generate  # noqa: F401 (a fixture)
from tests.test_tw_move_suggestions import production  # noqa: F401 (a fixture)
from tests.tw_slot_verdict_support import demand

pytestmark = pytest.mark.django_db

LECTURES = [
    {"label": "L1", "start": "09:00", "end": "10:15"},
    {"label": "L2", "start": "10:30", "end": "11:45"},
    {"label": "L3", "start": "13:00", "end": "14:15"},
]
ENDS = {slot["start"]: slot["end"] for slot in LECTURES}
KEY = "CS163::DISCRETE"


@pytest.fixture(autouse=True)
def rule_on(settings, request):
    if "production" in request.fixturenames:  # the live switches first, then the rule
        request.getfixturevalue("production")
    for name, value in {**FLAG_ON, "TIMETABLE_SAME_TIME_TEACHERS": True}.items():
        setattr(settings, name, value)
    return settings


@pytest.fixture
def http() -> Client:
    user = User.objects.create_user(username="same-time-admin")
    user.groups.add(Group.objects.get_or_create(name=ROLE_SUPER_ADMIN)[0])
    client = Client()
    client.force_login(user)
    return client


def _course(weeks: dict[str, tuple], *, names: dict | None = None, second_board: tuple = ()):
    """CS163 with a section per label of ``weeks`` (its (day, start) classes), a typed
    teacher for each label of ``names``; the labels of ``second_board`` stand on the
    second board."""
    sc, board = ots.scenario("same time pages")
    sc.slot_config = LECTURES
    sc.save()
    other = DeliveryBoard.objects.create(
        scenario=sc, label="Term 4", nominal_term=4, program="AI", display_order=2
    )
    if not ProgrammeRequirement.objects.filter(course_code="CS163").exists():
        ots.requirement("AI", "CS163", "DISCRETE")
    ots.budget(sc, KEY, len(weeks))
    for index, (label, classes) in enumerate(weeks.items()):
        ots.place(
            other if label in second_board else board,
            ots.section(sc, KEY, label),
            [(day, start, ENDS[start]) for day, start in classes],
            room=f"R{index}",
            instructor_name=(names or {}).get(label, ""),
        )
    return sc, board, other


def _alarms(*boards: DeliveryBoard) -> dict[frozenset, str]:
    """The boards' alarms about two sections of one course: the two classes' ids and
    the reason."""
    return {
        frozenset(row["ids"]): row["same_time"]
        for board in boards
        for row in detect_board_conflicts(board.id)["overlaps"]
        if row["same_course"]
    }


def _labels(sc) -> dict[int, str]:
    return dict(
        SectionPlacement.objects.filter(board__scenario=sc).values_list(
            "id", "term_section__section"
        )
    )


def _class(board: DeliveryBoard, label: str, day: str) -> SectionPlacement:
    return SectionPlacement.objects.get(board=board, term_section__section=label, day=day)


# ── The board ────────────────────────────────────────────────────────────

SUN_9, TUE_9 = ("SUN", "09:00"), ("TUE", "09:00")
WEEK = (SUN_9, TUE_9)


@pytest.mark.parametrize(
    ("count", "names", "why"),
    [
        (2, {"S1": "Dr Amal", "S2": "Dr Badr"}, None),
        (2, {"S1": "Dr Amal", "S2": "Dr Amal"}, "one_teacher"),
        (2, {}, "supposed_teacher"),
        (2, {"S1": "Dr Amal"}, "no_teacher"),
        (4, {}, None),  # more than three sections: two supposed teachers
    ],
)
def test_two_sections_at_one_time_are_an_alarm_only_for_one_teacher(count, names, why) -> None:
    """The owner, 2026-12-30: two sections of a course may meet when their teachers
    differ; without teachers only a course of more than three sections may."""
    weeks = {"S1": WEEK, "S2": WEEK, "S3": (("MON", "13:00"),), "S4": (("WED", "13:00"),)}
    _sc, board, _other = _course(dict(itertools.islice(weeks.items(), count)), names=names)
    alarms = _alarms(board)
    assert set(alarms.values()) == ({why} if why else set())
    assert len(alarms) == (2 if why else 0)  # one for each of their two classes


@pytest.mark.parametrize("names", [{}, {"S1": "Dr Amal", "S2": "Dr Badr"}], ids=["none", "two"])
def test_the_same_rule_across_two_boards(names) -> None:
    sc, *_ = _course({"S1": WEEK, "S2": WEEK}, names=names, second_board=("S2",))
    demand(sc, KEY, range(1, 41))
    rows = detect_cross_board_conflicts(sc.id)
    assert [row.get("same_time") for row in rows] == ([] if names else ["supposed_teacher"] * 2)


def test_the_drawer_of_a_class_lists_only_the_sections_it_may_not_stand_beside() -> None:
    for names, listed in (({}, ["S2"]), ({"S1": "Dr Amal", "S2": "Dr Badr"}, [])):
        _sc, board, *_ = _course({"S1": WEEK, "S2": WEEK}, names=names)
        evidence = preview_placement_student_evidence(_class(board, "S1", "SUN").id)
        rows = [row for row in evidence["conflicts"] if row["kind"] == "same_course"]
        assert [row["section"] for row in rows] == listed
        board.scenario.delete()


# ── Before a change is saved ─────────────────────────────────────────────


def _random_course(
    rng: random.Random, sizes: tuple[int, ...] = (4, 5, 6), *, two_boards: bool = False
):
    """A course of sections of one or two classes, a few with a typed teacher; on
    ``two_boards``, about half of its sections on the second."""
    cells = [(day, start) for day in ("SUN", "TUE") for start in ("09:00", "10:30")]
    weeks = {}
    for number in range(1, rng.choice(sizes) + 1):
        days = rng.sample(("SUN", "TUE"), rng.choice((1, 2, 2)))
        weeks[f"S{number}"] = tuple(
            (day, start) for day, start in cells if day in days and start == rng.choice(cells)[1]
        ) or (rng.choice(cells),)
    names = {label: rng.choice(("Dr Amal", "Dr Badr")) for label in weeks if rng.random() < 0.25}
    # One class a day for a section.
    weeks = {label: tuple(dict(classes).items()) for label, classes in weeks.items()}
    second = tuple(label for label in weeks if two_boards and rng.random() < 0.6)
    return _course(weeks, names=names, second_board=second)


def _alarms_the_move_answers_for(boards, moved: SectionPlacement, before: dict) -> list:
    """The boards' alarms after the move that the move answers for: the moved class's
    own, and those that were not there before. Each as its two sections' labels with
    the reason, and the kind of alarm."""
    label = _labels(moved.board.scenario)
    mine = label[moved.id]
    out = []
    for pair, why in _alarms(*boards).items():
        labels = (*sorted(label[pk] for pk in pair), why)
        if moved.id in pair:
            out.append((labels, "the moved class"))
        elif pair not in before:
            there = SectionPlacement.objects.get(pk=min(pair)).board_id
            others = "two others" + " on another board" * (there != moved.board_id)
            out.append((labels, "its other class" if mine in labels else others))
    return out


def _told(verdict: dict, mine: str) -> Counter:
    """The alarms a verdict of section ``mine`` tells: the two sections of each, and why."""
    pairs: Counter = Counter()
    for item in verdict["items"]:
        if item["source"] == "same_course":
            named = item["other"]["section"].split(" / ")
            pairs[*sorted(named if len(named) == 2 else (mine, *named)), item["same_time"]] += 1
    return pairs


def _checked(check: dict, mine: str, board: DeliveryBoard) -> Counter:
    """The alarms the check of a class of section ``mine`` tells: the two sections of
    each, and why. Every one points at a class of another section, never at one of its
    own, and names its board when that is another one than ``board``."""
    pairs: Counter = Counter()
    for row in check["overlaps"]:
        named = [part.split("-")[-1] for part in row["section"].split(" / ")]
        pairs[*sorted(named if len(named) == 2 else (mine, *named)), row["same_time"]] += 1
        met = SectionPlacement.objects.select_related("board", "term_section").get(pk=row["id"])
        assert met.term_section.section != mine
        where = f"{met.day} {met.start_time}-{met.end_time}"
        if met.board_id == board.id:
            assert "board_id" not in row and row["detail"] == where
        else:
            assert (row["board_id"], row["board_label"]) == (met.board_id, met.board.label)
            assert row["detail"] == f"{met.board.label}: {where}"
    assert check["critical_count"] == len(check["overlaps"])
    assert check["valid"] is not bool(check["overlaps"])
    return pairs


def _in_evidence(candidate: dict, mine: str) -> Counter:
    """The alarms the older evidence lines of a candidate tell: the two sections."""
    pairs: Counter = Counter()
    for row in candidate["evidence"]:
        if row["kind"] == "same_course":
            named = [
                part.removeprefix("CS163-")
                for part in row["title"].removeprefix("Same course section ").split(" / ")
            ]
            pairs[*sorted(named if len(named) == 2 else (mine, *named))] += 1
    return pairs


#: S1 and S2 are one supposed teacher's, and S3 meets S4 on Tuesday. Once the Sunday
#: class of S1 stands elsewhere, S2 goes with S3, and S1 is left with S4, which meets
#: its Tuesday class.
ITS_OTHER_CLASS = {
    "S1": WEEK,
    "S2": (("SUN", "10:30"), ("MON", "09:00")),
    "S3": (("MON", "10:30"), TUE_9),
    "S4": (TUE_9,),
}
#: S1 beside S3 and S4 on Sunday: three of four sections at one time, so S3 and S4, on
#: the second board, are one supposed teacher's.
TWO_OTHERS = {
    "S1": (("TUE", "13:00"),),
    "S2": (("SUN", "10:30"),),
    "S3": (SUN_9,),
    "S4": (SUN_9, ("MON", "10:30")),
}


def test_a_move_can_leave_the_sections_other_class_with_a_shared_teacher() -> None:
    """The answer points at S4, not at the section's own class."""
    sc, board, _other = _course(ITS_OTHER_CLASS)
    moved, met = _class(board, "S1", "SUN"), _class(board, "S4", "TUE")
    room, section = "R8", moved.term_section_id
    check = validate_placement(board.id, "WED", "09:00", "10:15", room, section, moved.id)
    assert [(row["id"], row["section"]) for row in check["overlaps"]] == [
        (met.id, "CS163-S4 / CS163-S1")
    ]


def test_a_move_is_told_what_the_board_says_once_it_is_saved() -> None:
    """For every free time of a class: the preview's alarms and the check of the move
    itself are the boards' own after the move, with their reasons. The supposed
    teachers follow the week, so a move can also leave two OTHER sections, on any
    board, or the other class of the moved section, at the time of one supposed
    teacher. Mutations: leave the pairs of ``SameTimeAnswer.broken`` that name the
    section itself out; judge the week as it was before the move; count the class at
    its old time too; count the days from Monday; look on the class's own board only."""
    rng = random.Random(1)
    kinds: set[str] = set()
    known = [(ITS_OTHER_CLASS, ()), (TWO_OTHERS, ("S2", "S3", "S4"))]
    for number in range(14):
        sc, *boards = (
            _course(known[number][0], second_board=known[number][1])
            if number < len(known)
            else _random_course(rng, (3, 4, 5, 6), two_boards=number % 2 == 1)
        )
        before = _alarms(*boards)
        classes = list(SectionPlacement.objects.filter(board__in=boards).order_by("id"))
        moved = classes[0] if number < len(known) else rng.choice(classes)
        board = moved.board
        mine, now = moved.term_section.section, (moved.day, moved.start_time, moved.end_time)
        own = set(
            SectionPlacement.objects.filter(term_section_id=moved.term_section_id).values_list(
                "day", "start_time"
            )
        )
        for candidate in preview_placement_slot_candidates(moved.id, include_verdict=True)[
            "candidates"
        ]:
            day, start, end = candidate["day"], candidate["start"], candidate["end"]
            if (day, start) in own:
                continue  # onto the section's own other class: another alarm
            check = validate_placement(
                board_id=board.id,
                day=day,
                start_time=start,
                end_time=end,
                room=moved.room,
                term_section_id=moved.term_section_id,
                exclude_placement_id=moved.id,
            )
            moved.day, moved.start_time, moved.end_time = day, start, end
            moved.save()
            alarms = _alarms_the_move_answers_for(boards, moved, before)
            moved.day, moved.start_time, moved.end_time = now
            moved.save()
            wanted = Counter(labels for labels, _kind in alarms)
            assert _told(candidate["verdict"], mine) == wanted, (mine, now, day, start)
            assert _checked(check, mine, board) == wanted, (mine, now, day, start)
            if len(candidate["evidence"]) < 5:  # it lists five lines at most
                pairs: Counter = Counter()
                for (*pair, _why), count in wanted.items():
                    pairs[tuple(pair)] += count
                assert _in_evidence(candidate, mine) == pairs, (mine, now, day, start)
            kinds |= {kind for _labels, kind in alarms}
        sc.delete()
    assert kinds == {
        "the moved class",
        "its other class",
        "two others",
        "two others on another board",
    }


#: A new section may stand beside S3 on Monday at 10:30 or not: that depends on its
#: other class.
THE_OTHER_CLASS_DECIDES = {
    "S1": (("SUN", "10:30"), ("MON", "10:30")),
    "S2": (("TUE", "13:00"),),
    "S3": (("SUN", "10:30"), ("MON", "10:30")),
}


def _patterns(board: DeliveryBoard) -> list[dict]:
    """The weeks a new section S9 of the course is offered, with what each is told."""
    return preview_planned_section_slot_candidates(
        board.id,
        course_code="CS163",
        course_key=KEY,
        section_label="S9",
        limit=1000,
        include_verdict=True,
    )["candidates"]


def _alarms_once_made(boards: list, candidate: dict) -> tuple[Counter, Counter]:
    """The new alarms of the boards with S9 made at ``candidate`` on the first (and
    taken back), and what the answer to the page's create says of its classes."""
    board = boards[0]
    before = _alarms(*boards)
    with transaction.atomic():
        made = create_planned_section_placements(
            board.id,
            course_code="CS163",
            course_key=KEY,
            course_name="DISCRETE",
            section_label="S9",
            capacity=30,
            meetings=[
                {name: row[name] for name in ("day", "start", "end")}
                for row in candidate.get("meetings") or [candidate]
            ],
        )
        label = _labels(board.scenario)
        alarms = Counter(
            (*sorted(label[pk] for pk in pair), why)
            for pair, why in _alarms(*boards).items()
            if pair not in before
        )
        answered = sum((_checked(check, "S9", board) for check in made["validations"]), Counter())
        transaction.set_rollback(True)
    return alarms, answered


def test_a_new_section_is_told_what_the_board_says_once_it_is_made() -> None:
    """The planned section has no teacher yet, so it is judged as one more nameless
    section with the whole week it is offered. The dialog says it before the save, the
    answer after it. Mutations: judge each class of the pattern by itself; compare
    with the week that already holds the section; say it with each of its classes; say
    of a class at one time what it was in another pattern."""
    rng = random.Random(7)
    seen = {False: 0, True: 0}
    for number in range(13):
        sc, *boards = (
            _course(THE_OTHER_CLASS_DECIDES)
            if not number
            else _random_course(rng, (2, 3, 5), two_boards=number % 3 == 0)
        )
        candidates = _patterns(boards[0])
        alarmed = [c for c in candidates if _told(c["verdict"], "S9")]
        quiet = [c for c in candidates if c not in alarmed]
        for some in (alarmed, quiet):
            for candidate in rng.sample(some, min(5, len(some)) if number else len(some)):
                told = _told(candidate["verdict"], "S9")
                wanted, answered = _alarms_once_made(boards, candidate)
                assert told == wanted == answered
                seen[bool(wanted)] += 1
        sc.delete()
    assert min(seen.values()) > 10


@pytest.mark.parametrize(
    "second_board", [(), ("S1", "S2", "S3")], ids=["one-board", "the-others-on-another"]
)
def test_a_new_section_can_leave_two_others_with_one_teacher(http, second_board) -> None:
    """S1, S2 and S3 at one time are three supposed teachers' of the course's five
    sections. A sixth beside them makes four at one time, and six sections are still
    three teachers': S1 and S2 are one person's now."""
    afternoon = (("MON", "13:00"), ("WED", "13:00"))
    late = (("MON", "10:30"), ("WED", "10:30"))
    sc, *boards = _course(
        {"S1": WEEK, "S2": WEEK, "S3": WEEK, "S4": afternoon, "S5": late},
        second_board=second_board,
    )
    board = boards[0]
    assert _alarms(*boards) == {}
    (beside,) = [
        candidate
        for candidate in _patterns(board)
        if tuple((m["day"], m["start"]) for m in candidate["meetings"]) == WEEK
    ]
    wanted, answered = _alarms_once_made(boards, beside)
    two = {("S1", "S2", "supposed_teacher"): 2}  # Sunday and Tuesday
    assert _told(beside["verdict"], "S9") == wanted == answered == two
    # By hand, one class at a time: S9 on Sunday alone is enough.
    new = ots.section(sc, KEY, "S9")
    answer = http.post(
        reverse("tw_placement_create"),
        {
            "board_id": board.id,
            "term_section_id": new.id,
            "day": "SUN",
            "start_time": "09:00",
            "end_time": "10:15",
            "room": "R9",
        },
        content_type="application/json",
    )
    assert answer.status_code == 201, answer.content
    assert _checked(answer.json()["validation"], "S9", board) == two


def test_the_pairs_of_the_own_board_are_told_first() -> None:
    sc, board, other = _course(
        {"S1": WEEK, "S2": WEEK, "S3": WEEK, "S4": WEEK}, second_board=("S3", "S4")
    )
    pairs = [(f"{KEY}_S1", f"{KEY}_S2", "x"), (f"{KEY}_S3", f"{KEY}_S4", "x")]
    for own in (board, other):
        met = _pairs_at_one_time(course_classes(sc.id, KEY), pairs, board_id=own.id)
        assert [a.board_id == own.id for a, _b, _why in met] == [True, True, False, False]


def test_a_class_added_by_hand_is_judged_with_the_teacher_it_gets(http) -> None:
    """S1 is Dr Amal's. A new section S2 at its time is nobody's until it is saved; the
    save gives it Dr Badr, and the answer says what the board says then. Mutation:
    answer with the check made before the save."""
    sc, board, _other = _course({"S1": WEEK})
    ots.link("AI", "CS163", ots.instructor("Dr Amal"))
    ots.link("AI", "CS163", ots.instructor("Dr Badr"), role="co")
    new = ots.section(sc, KEY, "S2")
    before = validate_placement(board.id, "SUN", "09:00", "10:15", "R5", new.id)
    assert [row["same_time"] for row in before["overlaps"]] == ["no_teacher"]
    answer = http.post(
        reverse("tw_placement_create"),
        {
            "board_id": board.id,
            "term_section_id": new.id,
            "day": "SUN",
            "start_time": "09:00",
            "end_time": "10:15",
            "room": "R5",
        },
        content_type="application/json",
    )
    assert answer.status_code == 201, answer.content
    assert answer.json()["validation"]["overlaps"] == []
    assert _alarms(board) == {}


def test_the_rule_is_not_asked_about_an_english_section() -> None:
    """The sections of an English course may always be at one time."""
    sc, board, _other = _course({"S1": WEEK})
    english = ots.section(sc, ots.requirement("AI", "ENG101", "ENGLISH I"), "S1")
    assert course_week_of(board, english) is None
    assert course_week_of(board, _class(board, "S1", "SUN").term_section) is not None


@pytest.mark.usefixtures("production")
def test_a_class_beside_another_teachers_section_is_a_time_to_suggest() -> None:
    """The search for better times offers the time of another teacher's section, and
    never that of the same teacher's (nor, without names, of one of the two)."""
    for names, offered in (
        ({"S1": "Dr Amal", "S2": "Dr Badr"}, True),
        ({"S1": "Dr Amal", "S2": "Dr Amal"}, False),
        ({}, False),
    ):
        sc, board, _other = _course({"S1": (SUN_9,), "S2": (("MON", "10:30"),)}, names=names)
        moves = _Candidates(sc, build_section_states_for_scenario(sc.id)).moves
        mover = _class(board, "S1", "SUN").id
        targets = {(day, start) for pk, day, start, _end in (m.key for m in moves) if pk == mover}
        assert (("MON", "10:30") in targets) is offered
        assert ("SUN", "09:00") not in targets
        sc.delete()


@pytest.mark.usefixtures("production")
def test_the_search_reads_the_week_of_a_course_once() -> None:
    """Not once for each of its sections: a timetable of several departments has some
    180. Mutation: read it for every section."""
    reads = {}
    for sections in (2, 5):
        sc, _board, _other = _course({f"S{n + 1}": (SUN_9,) for n in range(sections)})
        states = build_section_states_for_scenario(sc.id)
        with CaptureQueriesContext(connection) as asked:
            _Candidates(sc, states)
        reads[sections] = len(asked)
        sc.delete()
    assert reads[2] == reads[5]


@pytest.mark.usefixtures("production")
def test_the_times_suggested_are_those_where_the_moved_class_makes_no_alarm() -> None:
    """For every time of the grid the board, once the class stands there, has an alarm for
    it or the search offers it. In the first week S3, moved beside S1 and S2 on Monday,
    is one supposed teacher's with S2 because its other class meets S4. Mutation:
    judge the class without the section's other one."""
    rng = random.Random(5)
    monday = ("MON", "10:30")
    first = {"S1": (monday,), "S2": (SUN_9, monday), "S3": WEEK, "S4": (SUN_9,)}
    seen = {False: 0, True: 0}
    for number in range(12):
        sc, board, _other = _course(first) if not number else _random_course(rng, (3, 4, 5))
        offered = {
            m.key[:3] for m in _Candidates(sc, build_section_states_for_scenario(sc.id)).moves
        }
        classes = list(SectionPlacement.objects.filter(board=board))
        for moved in classes if not number else rng.sample(classes, 2):
            now = (moved.day, moved.start_time, moved.end_time)
            own = moved.term_section.placements.exclude(pk=moved.pk).values_list("day", flat=True)
            for day, start in itertools.product(("SUN", "MON", "TUE"), ("09:00", "10:30")):
                if (day, start) == now[:2] or day in own:
                    continue
                moved.day, moved.start_time, moved.end_time = day, start, ENDS[start]
                moved.save()
                quiet = not any(moved.id in pair for pair in _alarms(board))
                assert ((moved.id, day, start) in offered) is quiet, (now, day, start)
                seen[quiet] += 1
            moved.day, moved.start_time, moved.end_time = now
            moved.save()
        sc.delete()
    assert min(seen.values()) > 10


# ── Repair ───────────────────────────────────────────────────────────────

#: With both classes of S1 at Monday and Tuesday 13:00, S1 is left with S4, which
#: stands there on Monday. Judged class by class, the other one still where it was, no
#: section is refused.
LEAVES_A_CLASH = {
    "S1": (SUN_9, ("MON", "09:00")),
    "S2": (("WED", "09:00"), ("TUE", "10:30")),
    "S3": (("TUE", "13:00"), ("WED", "10:30")),
    "S4": (("WED", "10:30"), ("MON", "13:00")),
}


def _move_set(rows: list[SectionPlacement], targets) -> list[dict]:
    return [
        {
            "placement_id": row.id,
            "term_section_id": row.term_section_id,
            "day": day,
            "start": start,
            "end": ENDS[start],
            "room": f"N{index}",
        }
        for index, (row, (day, start)) in enumerate(zip(rows, targets, strict=True))
    ]


def _clashes_told(reasons: list[dict], sc, mine: str) -> Counter:
    """The clashes of two sections in a move set's refusal. A row about the moved
    section ``mine`` points at the class of the other one."""
    of = _labels(sc)
    out: Counter = Counter()
    for reason in reasons:
        assert reason["code"] == "TIME_OR_INSTRUCTOR_CONFLICT"
        assert of[reason["details"]["placement_id"]] == mine
        for row in reason["details"]["overlaps"]:
            assert row["severity"] == "critical" and of[row["id"]] != mine
            named = [part.split("-")[-1] for part in row["section"].split(" / ")]
            assert named[0] == of[row["id"]]
            out[*sorted(named), row["same_time"]] += 1
    return out


def test_repair_judges_a_move_of_two_classes_as_the_board_will() -> None:
    """Both classes of a section move at once, or one of them. The refusal names the
    clashes the boards show once all stands there, no more and no less. Mutations: judge
    each class with the other one at its old time; forget the class that stays; refuse
    for a clash the boards have already; leave out two other sections; look on the
    section's own board only."""
    rng = random.Random(3)
    seen: Counter = Counter()
    known = [
        (LEAVES_A_CLASH, (), [("MON", "13:00"), ("TUE", "13:00")]),
        (TWO_OTHERS, ("S2", "S3", "S4"), [SUN_9]),
        (TWO_OTHERS, (), [SUN_9]),
    ]
    for number in range(36):
        sc, *boards = (
            _course(known[number][0], second_board=known[number][1])
            if number < len(known)
            else _random_course(rng, (6, 7, 8), two_boards=number % 2 == 1)
        )
        before = _alarms(*boards)
        rows = list(
            SectionPlacement.objects.filter(term_section__section="S1", board__scenario=sc)
            .select_related("board__scenario", "term_section")
            .order_by("id")
        )
        week = rows
        for turn in range(4):
            rows = week if turn % 2 == 0 else rng.sample(week, 1)
            # Never onto the day of the class that stays: that is another alarm.
            taken = {row.day for row in week if row not in rows}
            days = rng.sample([d for d in ("SUN", "TUE") if d not in taken], len(rows))
            targets = [(day, rng.choice(("09:00", "10:30"))) for day in days]
            if number < len(known) and not turn:
                targets = known[number][2]
            moves = _move_set(rows, targets)
            told = _clashes_told(
                _hard_feasibility_rejections_for_move_set(
                    placements_by_id={row.id: row for row in rows}, moves=moves, planning_scope=None
                ),
                sc,
                "S1",
            )
            with transaction.atomic():
                for row in rows:  # off the week first: two rows never share a slot
                    SectionPlacement.objects.filter(pk=row.pk).update(day=f"X{row.pk % 10}")
                for move in moves:
                    SectionPlacement.objects.filter(pk=move["placement_id"]).update(
                        day=move["day"], start_time=move["start"], end_time=move["end"]
                    )
                of, mine = _labels(sc), {row.id for row in rows}
                wanted = Counter(
                    (*sorted(of[pk] for pk in pair), why)
                    for pair, why in _alarms(*boards).items()
                    if pair & mine or pair not in before
                )
                transaction.set_rollback(True)
            assert told == wanted, (number, targets)
            for *pair, _why in wanted:
                seen["its own" if "S1" in pair else "two others"] += 1
            seen["none"] += not wanted
        sc.delete()
    assert min(seen[kind] for kind in ("its own", "two others", "none")) >= 4, seen


def test_repair_leaves_out_the_sections_its_plan_ignores() -> None:
    """The move leaves S1 and S4 with one supposed teacher. A plan that is to move S4
    too ignores its clashes; one that ignores S2 does not."""
    sc, _board, _other = _course(LEAVES_A_CLASH)
    rows = list(
        SectionPlacement.objects.filter(term_section__section="S1", board__scenario=sc)
        .select_related("board__scenario", "term_section")
        .order_by("id")
    )
    told = {}
    for ignored in ("S2", "S4"):
        reasons = _hard_feasibility_rejections_for_move_set(
            placements_by_id={row.id: row for row in rows},
            moves=_move_set(rows, [("MON", "13:00"), ("TUE", "13:00")]),
            planning_scope={
                "ignore_overlap_term_section_ids": list(
                    SectionPlacement.objects.filter(
                        board__scenario=sc, term_section__section=ignored
                    ).values_list("term_section_id", flat=True)
                )
            },
        )
        told[ignored] = _clashes_told(reasons, sc, "S1")
    assert told == {"S2": {("S1", "S4", "supposed_teacher"): 1}, "S4": {}}


def _repair(board: DeliveryBoard, targets) -> tuple[str, TimetableRepairCandidate]:
    """The analysis of a move of S1's whole week, and its option at ``targets``."""
    run = repair.analyse_timetable_repair(
        placement_id=_class(board, "S1", "SUN").id,
        move_scope="all_sessions",
        partner_moves=False,
        limits={"max_candidates": 200},
    )
    run_id = run["run"]["id"]
    (option,) = [
        candidate
        for candidate in TimetableRepairCandidate.objects.filter(run_id=run_id)
        if {(m["day"], m["start"]) for m in repair._candidate_move_set(candidate)} == set(targets)
    ]
    return run_id, option


def test_repair_offers_approves_and_applies_by_the_whole_move() -> None:
    """The analysis refuses the move that leaves S1 and S4 with one supposed teacher
    and offers a clean one, which goes through to the board. When S2 gets a class beside
    it meanwhile, with nobody's name on either, approve refuses it."""
    sc, board, _other = _course(LEAVES_A_CLASH)
    demand(sc, KEY, range(1, 41))
    for number in range(9):
        Room.objects.create(
            room_code=f"R{number}", capacity=60, room_type="lecture", section="M", department="AI"
        )
    Student.objects.bulk_create(
        Student(student_id=n, name=str(n), program="AI", section="M") for n in range(1, 41)
    )
    _run, refused = _repair(board, [("MON", "13:00"), ("TUE", "13:00")])
    assert refused.status == TimetableRepairCandidate.STATUS_REJECTED
    assert _clashes_told(refused.rejection_reasons, sc, "S1") == {
        ("S1", "S4", "supposed_teacher"): 1
    }

    clean = [("MON", "10:30"), ("TUE", "10:30")]  # beside S2 on Tuesday: another teacher's
    run_id, offered = _repair(board, clean)
    assert offered.status == TimetableRepairCandidate.STATUS_FEASIBLE, offered.rejection_reasons
    with transaction.atomic():
        third = _class(board, "S3", "TUE")
        SectionPlacement.objects.filter(pk=third.pk).update(start_time="10:30", end_time="11:45")
        with pytest.raises(repair.TimetableRepairOperationError) as stale:
            repair.approve_repair_candidate(run_id, offered.candidate_id)
        assert stale.value.code == "REPAIR_CANDIDATE_STALE"
        transaction.set_rollback(True)
    repair.approve_repair_candidate(run_id, offered.candidate_id)
    repair.apply_approved_repair_candidate(run_id, offered.candidate_id)
    own = SectionPlacement.objects.filter(board=board, term_section__section="S1")
    assert set(own.values_list("day", "start_time")) == set(clean)
    assert _alarms(board) == {}


def test_a_saved_repair_analysis_does_not_outlive_a_teacher(rule_on) -> None:
    """Who has a section decides beside which others it may stand, so a name typed on
    one makes the analyses made before it out of date. With the rule off the
    fingerprint is what it was. Mutation: leave the names out of it."""
    sc, _board, _other = _course({"S1": WEEK, "S2": (("MON", "09:00"),)})
    section = SectionPlacement.objects.filter(board__scenario=sc).first().term_section
    prints = []
    for on in (True, False):
        rule_on.TIMETABLE_SAME_TIME_TEACHERS = on
        with transaction.atomic():
            before = repair._repair_state_fingerprint(sc.id, [])
            section.meetings.update(instructor="Dr Amal")
            prints.append((before, repair._repair_state_fingerprint(sc.id, [])))
            transaction.set_rollback(True)
    (on_before, on_after), (off_before, off_after) = prints
    assert on_before != on_after
    assert off_before == off_after != on_before


# ── The publish check ────────────────────────────────────────────────────


def _people_to_find(sc) -> list[tuple[str, int, dict]]:
    readiness = check_publish_readiness(sc.id)
    assert not [i for i in readiness["blocker_items"] if i["code"] == CODE]
    items = [item for item in readiness["warning_items"] if item["code"] == CODE]
    texts = [text for text in readiness["warnings"] if "more teacher(s) needed" in text]
    return [(text, item["count"], item["params"]) for text, item in zip(texts, items, strict=True)]


CODE = "too_few_teachers"


def test_the_publish_check_says_how_many_more_people_a_course_needs(rule_on) -> None:
    """Six sections, three typed names, and the three others all at one time: one
    supposed teacher for each two of three is two, and three are needed. It never
    stops the publishing: the department that gives the course finds the person."""
    names = {"S1": "Dr Amal", "S2": "Dr Badr", "S3": "Dr Dana"}
    weeks = {f"S{n}": WEEK for n in (1, 2, 3)} | {f"S{n}": (("MON", "13:00"),) for n in (4, 5, 6)}
    sc, *_ = _course(weeks, names=names)
    assert _people_to_find(sc) == [
        (
            "CS163: 1 more teacher(s) needed than one for each two sections without a teacher",
            1,
            {"course_code": "CS163", "course_key": KEY},
        )
    ]
    rule_on.TIMETABLE_SAME_TIME_TEACHERS = False
    assert _people_to_find(sc) == []


# ── The generator that does not know the rule ────────────────────────────


def test_the_new_scheduler_is_refused_before_a_draft_is_made(generate, rule_on) -> None:  # noqa: F811
    """It keeps every two sections of a course apart, so a draft of it would be a
    draft of the old rule."""
    _http, post, scaffold = generate
    response = post(engine="scheduler", section="M")
    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["code"], error["message"]) == (
        "SAME_TIME_NEEDS_CLASSIC",
        SCHEDULER_NOT_WITH_SAME_TIME,
    )
    scaffold.assert_not_called()
    assert post(section="M").status_code == 201
    rule_on.TIMETABLE_SAME_TIME_TEACHERS = False
    assert post(engine="scheduler", section="M").status_code == 201


def test_a_scheduler_job_queued_before_the_switch_fails_with_the_reason(monkeypatch) -> None:
    from core.services.planner_job_runner import _execute_engine

    monkeypatch.setitem(sys.modules, "scheduler.bridge", None)  # never even imported
    job = SimpleNamespace(mode=PlannerJob.MODE_SCHEDULER_BUILD, params={}, scenario_id=1)
    with pytest.raises(ValueError, match=re.escape(SCHEDULER_NOT_WITH_SAME_TIME)):
        _execute_engine(job)


@pytest.mark.parametrize("rule", [True, False], ids=["on", "off"])
def test_neither_page_offers_the_new_scheduler_with_the_rule(rule_on, http, rule) -> None:
    rule_on.TIMETABLE_SAME_TIME_TEACHERS = rule
    page = http.get("/timetable-workspace/").content.decode()
    assert "twGenProgrammes" in page or "twGenTimes" in page  # the Generate dialog is there
    assert ('name="twGenEngine"' in page) is not rule
    split = http.get("/timetable-workspace/split/").content.decode()
    assert ("window.TWS_CLASSIC_ONLY = true;" in split) is rule
