"""A teacher's weekly limit of credit hours (owner, 2026-12-31: a real limit).

``Instructor.max_weekly_hours`` counts every section the teacher holds in one
timetable. Both planners obey it, together with the 15 sessions a week and the most
sections of a course; blank means no limit of the teacher's own.
"""

from __future__ import annotations

import dataclasses
import json
from collections import Counter
from itertools import product

import pytest
from django.test import Client

from core.models import Instructor, PersonName, SectionInstructor
from core.services import section_teacher_assignment as sta
from tests.one_teacher_support import (
    FLAG_ON,
    budget,
    course,
    instructor,
    link,
    pinned_load,
    place,
    requirement,
    scenario,
    section,
)


@pytest.fixture
def flags(settings):
    for name, value in FLAG_ON.items():
        setattr(settings, name, value)
    return settings


def limited(name: str, hours: int | None):
    person = instructor(name)
    Instructor.objects.filter(pk=person.pk).update(max_weekly_hours=hours)
    return person


def world(hours: int | None, sections: int = 3, credit: int = 3):
    """One course of ``sections`` sections, taught by one teacher with ``hours``."""
    key = requirement("AI", "CS112", "PROGRAMMING I", credit=credit)
    sc, board = scenario()
    person = limited("Dr Only", hours)
    link("AI", "CS112", person)
    budget(sc, key, sections, code="CS112", credit=credit)
    return sc, board, key, person


def held(assignment, person) -> list[str]:
    return sorted(k.rsplit("_", 1)[1] for k, t in assignment.teacher.items() if t == person.id)


def with_hours(slots, hours: int, limits: dict[int, int]):
    return [
        dataclasses.replace(
            s,
            hours=hours,
            teacher_hours=tuple((t, n) for t, n in sorted(limits.items()) if t in s.eligible),
        )
        for s in slots
    ]


# ── The planner ───────────────────────────────────────────────────────────


@pytest.mark.django_db
@pytest.mark.parametrize("read", [sta.load_assignment, sta.propose_layout_assignment])
@pytest.mark.parametrize(
    ("hours", "expected"), [(6, 2), (5, 1), (3, 1), (2, 0), (9, 3), (None, 3), (0, 3)]
)
def test_every_section_counts_and_the_limit_itself_is_allowed(flags, read, hours, expected) -> None:
    sc, _board, key, person = world(hours)

    got = read(sc.id)

    assert len(held(got, person)) == expected
    left = [k for k, status in got.status.items() if status == sta.STATUS_TBD]
    assert len(left) == 3 - expected
    assert {got.tbd_reason[k] for k in left} <= {"weekly_ceiling"}


@pytest.mark.django_db
def test_the_hours_are_added_over_courses(flags) -> None:
    sc, _board, _key, person = world(8, sections=1, credit=4)
    other = requirement("AI", "AI210", "SEARCH", credit=3)
    link("AI", "AI210", person)
    budget(sc, other, 2, code="AI210")

    got = sta.propose_layout_assignment(sc.id)

    # 4 + 3 = 7 or 3 + 3 = 6 of 8 hours: a third section never fits.
    assert len(held(got, person)) == 2


@pytest.mark.django_db
def test_another_teacher_takes_what_is_over_the_limit(flags) -> None:
    sc, _board, _key, person = world(3)
    second = instructor("Dr Second")
    link("AI", "CS112", second, role="co")

    got = sta.propose_layout_assignment(sc.id)

    assert (len(held(got, person)), len(held(got, second))) in {(1, 2), (0, 3)}
    assert sta.STATUS_TBD not in got.status.values()


@pytest.mark.django_db
def test_a_pinned_section_over_the_limit_is_kept_and_nothing_is_added(flags) -> None:
    sc, _board, key, person = world(3)
    for label in ("S1", "S2"):
        SectionInstructor.objects.create(
            scenario=sc, course_key=key, section=label, instructor=person, source="department"
        )

    got = sta.propose_layout_assignment(sc.id)

    assert held(got, person) == ["S1", "S2"]


@pytest.mark.django_db
def test_a_new_limit_drops_the_stored_sections_over_it_the_first_ones_kept(flags) -> None:
    sc, _board, key, person = world(None)
    sta.persist_assignment(sc.id, sta.propose_layout_assignment(sc.id))
    assert held(sta.load_assignment(sc.id), person) == ["S1", "S2", "S3"]

    Instructor.objects.filter(pk=person.pk).update(max_weekly_hours=6)
    sta.invalidate_scope(sc.id)
    got = sta.load_assignment(sc.id)

    assert held(got, person) == ["S1", "S2"]
    assert got.report["ignored_row_keys"] == [[key.upper(), "S3"]]


@pytest.mark.django_db
def test_the_bridge_refuses_a_section_over_the_limit(flags) -> None:
    sc, _board, key, person = world(6)

    result = sta.persist_bridge_assignment(sc.id, {(key, f"S{n}"): person.id for n in (1, 2, 3)})

    assert result["written"] == 2
    assert [r["reason"] for r in result["bridge_rejected"]] == ["weekly_ceiling"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("code", "name", "credit", "classes"),
    [
        ("AI330", "ROBOTICS", 4, [("SUN", "08:00", "09:15"), ("TUE", "08:00", "09:15")]),
        # Four classes of three hours a week, and 4 credits all the same.
        ("ENG101", "ENGLISH I", 4, [(d, "09:00", "12:00") for d in ("SUN", "MON", "WED", "THU")]),
    ],
)
def test_a_section_outside_the_timetables_plan_counts_its_credits_placed_or_not(
    flags, code, name, credit, classes
) -> None:
    sc, board, _key, person = world(9)
    extra = requirement("AI", code, name, credit=credit)
    link("AI", code, person)
    place(board, section(sc, extra, "S1", name=name), classes)
    [ts] = {p.term_section_id for p in board.placements.all()}

    placed = {s.course_key: s for s in sta.collect_slots(sc.id)}[extra]
    waiting = {s.course_key: s for s in sta.collect_slots(sc.id, placed_filter=set())}[extra]

    assert (placed.placed, placed.hours) == (True, credit)
    assert (waiting.placed, waiting.hours) == (False, credit), ts

    SectionInstructor.objects.create(
        scenario=sc, course_key=extra, section="S1", instructor=person, source="department"
    )
    sta.invalidate_scope(sc.id)
    # 4 pinned and one of 3 hours: with two of them it would be 10 of 9.
    assert len(held(sta.propose_layout_assignment(sc.id), person)) == 2


@pytest.mark.django_db
def test_a_registrars_section_with_a_bare_code_has_its_credits_too(flags) -> None:
    sc, _board, _key, _person = world(9)
    requirement("AI", "CS111", "PROGRAMMING", credit=4)
    requirement("CS", "CS111", "INTRODUCTION", credit=2)

    static = sta._load_static(sc.id)

    assert static is not None
    assert static.credits("CS111::INTRODUCTION", None) == 2
    assert static.credits("CS111", None) == 4  # which of the two is not known
    assert static.credits("CS111::AN OLD NAME", None) == 4
    assert static.credits("ZZ999", None) == 3


@pytest.mark.django_db
def test_the_plans_are_not_read_while_nobody_has_a_limit(flags) -> None:
    sc, board, _key, _person = world(None)
    extra = requirement("AI", "AI330", "ROBOTICS", credit=4)
    place(board, section(sc, extra, "S1"), [("SUN", "08:00", "09:15")])

    static = sta._load_static(sc.id)

    assert static is not None and static.credits(extra, None) == 3 and static.plan_credits is None


def test_the_exact_answer_is_the_best_one_inside_every_limit(flags) -> None:
    """Against every possible sharing-out of five sections between two teachers."""
    for one, two in product((2, 3, 6, 7, 9), repeat=2):
        slots = with_hours(
            [
                pinned_load(1, 1),
                *course("X", [{}, {}], nominal=2, cap=None),
                *course("Y", [{}, {}, {}], nominal=2, cap=None, eligible=(2,)),
            ],
            3,
            {1: one, 2: two},
        )
        a = sta.solve_layout_aware(slots)
        # Teacher 1 begins with the pinned section.
        load = Counter({1: 1})
        best = 0
        for x1, x2, y2 in product(range(3), range(3), range(4)):
            fits = 3 * (load[1] + x1) <= one or x1 == 0
            if x1 + x2 <= 2 and fits and 3 * (x2 + y2) <= two:
                best = max(best, x1 + x2 + y2)
        given = Counter(t for k, t in a.teacher.items() if t is not None and k[0] in "XY")

        assert sum(given.values()) == best, (one, two)
        assert given[1] == 0 or 3 * (1 + given[1]) <= one
        assert 3 * given[2] <= two


def test_the_fifteen_sessions_stay_when_the_hours_allow_more(flags) -> None:
    slots = with_hours([pinned_load(1, 13), *course("X", [{}], eligible=(1,))], 3, {1: 40})

    assert sta.solve_layout_aware(slots).teacher["X_S1"] is None
    assert sta.greedy_assign(slots).teacher["X_S1"] is None


# ── scheduler/ ────────────────────────────────────────────────────────────


def _scheduled(hours: int | None, forbidden=()) -> int:
    from scheduler.domain import (
        DeliveryMode,
        MeetingKind,
        MeetingRequirement,
        Section,
    )
    from scheduler.domain import (
        Instructor as Teacher,
    )
    from scheduler.instructors import assign_instructors
    from tests.test_scheduler_rules import _offering, _snapshot_with

    offering = dataclasses.replace(
        _offering(
            "off1", reqs=(MeetingRequirement(MeetingKind.LECTURE, DeliveryMode.IN_PERSON, 75, 1),)
        ),
        credit_hours=3,
    )
    teacher = Teacher(
        1, "A", frozenset({"off1"}), (("off1", 5),), forbidden=forbidden, max_weekly_hours=hours
    )
    sections = [Section(f"off1#S{i}", "off1", i, 30) for i in range(1, 5)]
    out = assign_instructors(_snapshot_with([offering], sections, [teacher]))
    return sum(1 for s in out.sections if s.instructor_id == 1)


@pytest.mark.parametrize("forbidden", [(), ((0, 0, 1440),)])
def test_the_scheduler_obeys_the_same_limit(forbidden) -> None:
    assert _scheduled(None, forbidden) == 4
    assert _scheduled(6, forbidden) == 2
    assert _scheduled(5, forbidden) == 1
    assert _scheduled(2, forbidden) == 0


@pytest.mark.django_db
def test_the_scheduler_reads_the_limit() -> None:
    from scheduler.intake import build_snapshot
    from tests.test_scheduler_snapshot import _plan, _room, _student

    _plan("AI", "AI1")
    for sid in range(3001, 3011):
        _student(sid, "AI", "M")
    _room("M-1", "M")
    people = {n: limited(f"Dr {n}", n) for n in (12, 0, None)}
    for n, person in people.items():
        link("AI", "AI1", person, role="primary" if n == 12 else "co")

    snap = build_snapshot(
        academic_year="1448", term=1, gender="M", programs=["AI"], default_capacity=25
    )

    read = {i.id: i.max_weekly_hours for i in snap.instructors}
    assert read == {people[12].id: 12, people[0].id: None, people[None].id: None}


# ── The form ──────────────────────────────────────────────────────────────


@pytest.fixture
def client(django_user_model) -> Client:
    out = Client()
    out.force_login(django_user_model.objects.create_superuser("hours", password="test-only"))
    return out


def _post(client: Client, url: str, body: dict):
    return client.post(url, data=json.dumps(body), content_type="application/json")


@pytest.mark.django_db
@pytest.mark.parametrize("bad", ["x", "12.5", 12.5, 0, -3, 41, True, "9" * 5000, [3]])
def test_a_limit_that_cannot_be_read_is_refused_and_the_saved_one_stays(client, bad) -> None:
    person = limited("Dr Saved", 12)

    change = _post(client, "/ops/instructors/update/", {"id": person.pk, "max_weekly_hours": bad})
    new = _post(client, "/ops/instructors/create/", {"full_name": "Dr N", "max_weekly_hours": bad})

    assert (change.status_code, new.status_code) == (400, 400)
    assert "whole number from 1 to 40" in change.json()["error"]["message"]
    person.refresh_from_db()
    assert person.max_weekly_hours == 12
    assert not Instructor.objects.filter(full_name="Dr N").exists()


@pytest.mark.django_db
@pytest.mark.parametrize(("typed", "saved"), [(16, 16), (" 40 ", 40), ("", None), (None, None)])
def test_a_whole_number_or_a_blank_is_saved(client, typed, saved) -> None:
    person = limited("Dr Saved", 12)

    answer = _post(client, "/ops/instructors/update/", {"id": person.pk, "max_weekly_hours": typed})

    assert answer.status_code == 200
    person.refresh_from_db()
    assert person.max_weekly_hours == saved


@pytest.mark.django_db
def test_a_refused_limit_keeps_nothing_of_the_new_name(client) -> None:
    person = limited("Dr Old Name", 12)
    names = PersonName.objects.count()

    body = {"id": person.pk, "full_name": "Dr New Name", "max_weekly_hours": 41}
    answer = _post(client, "/ops/instructors/update/", body)

    assert answer.status_code == 400
    person.refresh_from_db()
    assert person.full_name == "Dr Old Name"
    assert PersonName.objects.count() == names


@pytest.mark.django_db
def test_a_change_that_does_not_name_the_limit_keeps_it(client) -> None:
    person = limited("Dr Saved", 12)

    assert (
        _post(client, "/ops/instructors/update/", {"id": person.pk, "department": "AI"}).status_code
        == 200
    )
    person.refresh_from_db()
    assert (person.department, person.max_weekly_hours) == ("AI", 12)
