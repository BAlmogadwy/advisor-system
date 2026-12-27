"""Max students per section (owner 2026-12-02): one section's own seat cap.

``ScenarioSectionCapacity`` overrides the course's ``max_per_section`` for ONE
section. Seating reads it (a real engine input), the workspace payload shows
it, an audited endpoint writes it and a scenario copy carries it.
"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core.models import (
    AuditLog,
    PlannerJob,
    ScenarioSectionCapacity,
    SectionPlacement,
    TimetableScenario,
)
from core.services import timetable_student_assignment as ssa
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_STUDENT
from core.services.section_teacher_assignment import load_assignment
from core.services.timetable_assignment_models import RiskTier, StudentProfile
from core.services.timetable_optimizer_v2 import build_section_states_for_scenario
from core.services.timetable_scenario_copy import copy_timetable_scenario
from core.services.timetable_section_capacity import (
    capacity_overrides,
    reserve_for,
    set_section_capacity,
)
from core.timetable_workspace_views import _placement_to_dict
from tests import one_teacher_support as fx

pytestmark = pytest.mark.django_db
S1 = (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15"))
S2 = (("MON", "09:00", "10:15"), ("WED", "09:00", "10:15"))


def _client(role: str, name: str) -> Client:
    user = User.objects.create_user(username=name)
    user.groups.add(Group.objects.get_or_create(name=role)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def http() -> Client:
    return _client(ROLE_GENERAL_ADVISOR, "cap-advisor")


@pytest.fixture
def world():
    sc, board = fx.scenario("Caps", programs=("AI",))
    key = fx.requirement("AI", "CS289", "Software engineering")
    fx.budget(sc, key, 2)  # max_per_section 40
    s1 = fx.section(sc, key, "S1")
    s2 = fx.section(sc, key, "S2")
    fx.place(board, s1, S1)
    fx.place(board, s2, S2)
    return sc, board, key, s1, s2


def _post(client: Client, body: dict):
    return client.post(
        "/ops/tw/section-capacity/", json.dumps(body), content_type="application/json"
    )


def _cap(client: Client, section, value):
    return _post(client, {"term_section_id": section.id, "max_students": value})


def _states(sc) -> dict[str, tuple]:
    return {
        s.section_id: (s.max_capacity, s.reserve_capacity, s.demand_capacity)
        for s in build_section_states_for_scenario(sc.pk)
    }


# -- model and service -------------------------------------------------------


def test_one_row_per_scenario_course_and_section(world) -> None:
    sc, _board, key, _s1, _s2 = world
    ScenarioSectionCapacity.objects.create(
        scenario=sc, course_key=key, section_label="S1", max_students=30
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ScenarioSectionCapacity.objects.create(
            scenario=sc, course_key=key, section_label="S1", max_students=31
        )
    ScenarioSectionCapacity.objects.create(
        scenario=sc, course_key=key, section_label="S2", max_students=31
    )
    assert ScenarioSectionCapacity._meta.db_table == "scenario_section_capacities"


@pytest.mark.parametrize("bad", [0, 501, -3, "x", "30", 2.5, True, [1]])
def test_the_service_refuses_what_is_not_1_to_500(world, bad) -> None:
    sc, _board, key, _s1, _s2 = world
    with pytest.raises(ValueError):
        set_section_capacity(sc, key, "S1", bad)
    assert not ScenarioSectionCapacity.objects.exists()


def test_the_service_sets_changes_and_clears(world) -> None:
    sc, _board, key, _s1, _s2 = world
    assert set_section_capacity(sc, key, "S1", 30) == (None, 30)
    assert set_section_capacity(sc, key, "S1", 30) == (30, 30)
    assert set_section_capacity(sc, key, "S1", 500) == (30, 500)
    assert set_section_capacity(sc, key, "S1", 1) == (500, 1)
    assert capacity_overrides(sc.pk) == {(key, "S1"): 1}
    assert set_section_capacity(sc, key, "S1", None) == (1, None)
    assert set_section_capacity(sc, key, "S1", None) == (None, None)
    assert capacity_overrides(sc.pk) == {}


# -- seating -----------------------------------------------------------------


@pytest.mark.parametrize(("cap", "reserve"), [(1, 0), (2, 1), (3, 2), (40, 4), (500, 8)])
def test_the_reserve_never_leaves_a_cap_without_a_regular_seat(cap, reserve) -> None:
    assert reserve_for(cap) == reserve


def test_a_capped_section_gets_its_cap_and_the_others_stay_byte_identical(world) -> None:
    sc, _board, key, s1, _s2 = world
    before = _states(sc)
    assert {sid: row[:2] for sid, row in before.items()} == {
        f"{key}_S1": (40, 4),
        f"{key}_S2": (40, 4),
    }
    for cap, reserve in ((1, 0), (2, 1), (3, 2), (40, 4)):
        set_section_capacity(sc, key, "S1", cap)
        after = _states(sc)
        assert after[f"{key}_S1"][:2] == (cap, reserve)
        assert after[f"{key}_S2"] == before[f"{key}_S2"]
    # Room sizing reads the demand, which an override never moves.
    set_section_capacity(sc, key, "S1", 2)
    assert _states(sc)[f"{key}_S1"][2] == before[f"{key}_S1"][2]
    set_section_capacity(sc, key, "S1", None)
    assert _states(sc) == before


def _cap_reads(ctx: CaptureQueriesContext) -> list[str]:
    return [q["sql"] for q in ctx.captured_queries if "scenario_section_capacities" in q["sql"]]


def test_a_reader_that_seats_nobody_skips_the_cap_and_its_query(world) -> None:
    """The one-teacher map seats nobody: it builds its states with
    ``seat_caps=False``, which gives every section its course's numbers and
    reads nothing from the caps' table."""
    sc, _board, key, _s1, _s2 = world
    uncapped = _states(sc)
    set_section_capacity(sc, key, "S1", 2)
    with CaptureQueriesContext(connection) as built:
        states = build_section_states_for_scenario(sc.pk, seat_caps=False)
    with CaptureQueriesContext(connection) as mapped:
        load_assignment(sc.pk)
    assert not _cap_reads(built), "build_section_states_for_scenario(seat_caps=False)"
    assert not _cap_reads(mapped), "the one-teacher map"
    assert {
        s.section_id: (s.max_capacity, s.reserve_capacity, s.demand_capacity) for s in states
    } == uncapped
    # The default (seating, every engine) still reads it.
    assert _states(sc)[f"{key}_S1"][:2] == (2, 1)


def test_room_sizing_demand_stays_the_courses_when_no_demand_is_known(world) -> None:
    """With no demand on the budget, a section's demand is the course's number,
    never its own smaller cap (rooms are sized by demand, not by the cap)."""
    from core.models import ScenarioSectionBudget

    sc, _board, key, _s1, _s2 = world
    ScenarioSectionBudget.objects.filter(scenario=sc).update(total_demand=0)
    set_section_capacity(sc, key, "S1", 2)
    states = _states(sc)
    assert states[f"{key}_S1"] == (2, 1, 40)
    assert states[f"{key}_S2"] == (40, 4, 40)


def test_seating_seats_at_most_the_cap_and_the_rest_are_unresolved(world) -> None:
    sc, _board, key, _s1, _s2 = world
    # One section only: cap S1 at 2 and take S2 off the board.
    SectionPlacement.objects.filter(term_section__section="S2").delete()
    set_section_capacity(sc, key, "S1", 2)
    sections = {s.section_id: s for s in build_section_states_for_scenario(sc.pk)}
    assert list(sections) == [f"{key}_S1"]
    profiles = {
        f"st{i}": StudentProfile(
            student_id=f"st{i}",
            department="AI",
            recommended_courses=[key],
            risk_tier=RiskTier(1),
            intra_tier_score=float(i),
        )
        for i in range(4)
    }
    states, _unresolved = ssa.assign_students_to_sections(
        profiles,
        sections,
        ssa.build_sections_by_course(sections),
        {},
    )
    seated = [sid for sid, st in states.items() if st.assigned_sections]
    left = [sid for sid, st in states.items() if key in st.unresolved_courses]
    assert len(seated) == 2
    assert len(left) == 2
    assert sorted(seated + left) == sorted(profiles)


# -- payload -----------------------------------------------------------------


def _payload(section) -> dict:
    placement = SectionPlacement.objects.select_related("term_section", "board__scenario").filter(
        term_section=section
    )[0]
    return _placement_to_dict(placement)


def test_the_placement_payload_says_which_number_it_shows(world) -> None:
    sc, _board, key, s1, s2 = world
    for section in (s1, s2):
        row = _payload(section)
        assert (row["max_students"], row["max_students_source"], row["course_max_students"]) == (
            40,
            "course",
            40,
        )
    set_section_capacity(sc, key, "S1", 30)
    row = _payload(s1)
    assert (row["max_students"], row["max_students_source"], row["course_max_students"]) == (
        30,
        "section",
        40,
    )
    assert _payload(s2)["max_students_source"] == "course"


def test_the_payload_says_whether_the_section_can_be_capped_here(world) -> None:
    from core.models import TermSection

    _sc, board, key, s1, s2 = world

    def lock(section) -> tuple:
        row = _payload(section)
        return row["max_students_editable"], row["max_students_lock"]

    assert lock(s1) == (True, None)
    other, other_board = fx.scenario("Other", programs=("AI",))
    fx.place(other_board, s1, S1)  # another scenario also places it
    assert lock(s1) == (False, "shared")
    assert lock(s2) == (True, None)
    registrar = TermSection.objects.create(
        academic_year="1448",
        term="1",
        scenario=None,
        course_key=key,
        course_code=key.split("::", 1)[0],
        course_number="CS289",
        course_name=key,
        section="S9",
    )
    fx.place(board, registrar, S1)
    assert lock(registrar) == (False, "registrar")
    foreign = fx.section(other, key, "S7")  # owned by another scenario
    fx.place(board, foreign, S2)
    assert lock(foreign) == (False, "shared")


# -- endpoint ----------------------------------------------------------------


def test_the_endpoint_sets_audits_and_goes_back_to_the_course_default(http, world) -> None:
    sc, _board, key, s1, _s2 = world
    answer = _cap(http, s1, 30)
    assert answer.status_code == 200, answer.content
    assert answer.json() == {
        "ok": True,
        "term_section_id": s1.id,
        "max_students": 30,
        "max_students_source": "section",
        "course_max_students": 40,
        "changed": True,
    }
    assert capacity_overrides(sc.pk) == {(key, "S1"): 30}
    assert _cap(http, s1, 30).json()["changed"] is False
    back = _cap(http, s1, None).json()
    assert (back["max_students"], back["max_students_source"], back["changed"]) == (
        40,
        "course",
        True,
    )
    assert not ScenarioSectionCapacity.objects.exists()
    audits = AuditLog.objects.filter(action="tw.section.capacity").order_by("pk")
    rows = [json.loads(a.details_json) for a in audits]
    assert [(r["from"], r["to"]) for r in rows] == [(None, 30), (30, None)]
    assert rows[0]["scenario_id"] == sc.pk
    assert (rows[0]["course_key"], rows[0]["section"], rows[0]["term_section_id"]) == (
        key,
        "S1",
        s1.id,
    )


def test_the_endpoint_refuses_and_writes_nothing(http, world) -> None:
    sc, _board, _key, s1, _s2 = world

    def refused(response, status: int, code: str) -> None:
        assert response.status_code == status, response.content
        assert response.json()["error"]["code"] == code

    for bad in (0, 501, "x", "30", 2.5, True):
        refused(_cap(http, s1, bad), 400, "INVALID_MAX_STUDENTS")
    refused(_post(http, {"term_section_id": s1.id}), 400, "INVALID_INPUT")
    refused(_post(http, {"max_students": 3}), 400, "INVALID_INPUT")
    refused(_post(http, {"term_section_id": True, "max_students": 3}), 400, "INVALID_INPUT")
    # Ids int() refuses although str.isdigit() passes them ("²", past Python's
    # digit limit), an infinite JSON number, and ids no table can hold.
    for bad_id in ("²", "1" * 4301, float("inf"), "0", -1, 2**63):
        refused(_post(http, {"term_section_id": bad_id, "max_students": 3}), 400, "INVALID_INPUT")
    ghost = type("Ghost", (), {"id": s1.id + 999})()
    refused(_cap(http, ghost, 3), 404, "NOT_FOUND")
    refused(_cap(_client(ROLE_STUDENT, "cap-student"), s1, 3), 403, "ROLE_REQUIRED")
    anonymous = Client().post(
        "/ops/tw/section-capacity/",
        json.dumps({"term_section_id": s1.id, "max_students": 3}),
        content_type="application/json",
    )
    assert anonymous.status_code in (302, 401, 403)
    assert Client().get("/ops/tw/section-capacity/").status_code in (302, 405)
    TimetableScenario.objects.filter(pk=sc.pk).update(status="published")
    refused(_cap(http, s1, 3), 400, "SCENARIO_PUBLISHED")
    assert not ScenarioSectionCapacity.objects.exists()
    assert not AuditLog.objects.filter(action="tw.section.capacity").exists()


def test_a_running_planner_job_holds_the_cap_too(http, world) -> None:
    sc, _board, _key, s1, _s2 = world
    PlannerJob.objects.create(
        id=uuid4(), scenario_id=sc.pk, mode="optimise_current", status="running"
    )
    response = _cap(http, s1, 3)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SCENARIO_BUSY"
    assert not ScenarioSectionCapacity.objects.exists()


def test_a_section_another_scenario_also_places_is_refused(http, world) -> None:
    _sc, _board, _key, s1, _s2 = world
    other, other_board = fx.scenario("Other", programs=("AI",))
    fx.place(other_board, s1, S1)
    response = _cap(http, s1, 3)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PLACEMENT_EXTERNALLY_OWNED"
    assert not ScenarioSectionCapacity.objects.exists()


def test_a_section_the_scenario_does_not_own_is_refused(http, world) -> None:
    _sc, _board, key, _s1, _s2 = world
    from core.models import TermSection

    registrar = TermSection.objects.create(
        academic_year="1448",
        term="1",
        scenario=None,
        course_key=key,
        course_code=key.split("::", 1)[0],
        course_number="CS289",
        course_name=key,
        section="S9",
    )
    response = _cap(http, registrar, 3)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SECTION_NOT_SCENARIO_OWNED"


def test_the_cap_changes_no_section_placement_or_scenario_row(http, world) -> None:
    from core.models import TermSection

    sc, board, _key, s1, _s2 = world

    def state():
        return (
            list(TimetableScenario.objects.filter(pk=sc.pk).values()),
            list(TermSection.objects.filter(scenario=sc).values()),
            list(SectionPlacement.objects.filter(board=board).values()),
        )

    before = state()
    assert _cap(http, s1, 3).json()["changed"] is True
    assert state() == before


# -- copy and re-creation ----------------------------------------------------


def test_a_copy_of_the_scenario_carries_its_caps(world) -> None:
    sc, _board, key, _s1, _s2 = world
    set_section_capacity(sc, key, "S1", 30)
    copy = copy_timetable_scenario(sc.pk, name="Caps (copy)")
    assert capacity_overrides(copy.scenario.pk) == {(key, "S1"): 30}
    assert capacity_overrides(sc.pk) == {(key, "S1"): 30}
    set_section_capacity(copy.scenario, key, "S1", 5)
    assert capacity_overrides(sc.pk) == {(key, "S1"): 30}, "the copy is its own"


def test_deleting_the_scenario_deletes_its_caps(world) -> None:
    sc, _board, key, _s1, _s2 = world
    set_section_capacity(sc, key, "S1", 30)
    TimetableScenario.objects.filter(pk=sc.pk).delete()
    assert not ScenarioSectionCapacity.objects.exists()


def test_a_generate_style_recreate_keeps_the_cap_applied(world) -> None:
    sc, board, key, s1, _s2 = world
    set_section_capacity(sc, key, "S1", 7)
    SectionPlacement.objects.filter(term_section=s1).delete()
    s1.delete()
    again = fx.section(sc, key, "S1")
    fx.place(board, again, S1)
    assert _states(sc)[f"{key}_S1"][:2] == (7, reserve_for(7))
    assert _payload(again)["max_students_source"] == "section"
