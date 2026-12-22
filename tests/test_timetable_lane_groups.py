"""Groups inside programme lanes (owner 2026-12-01; PR 3, display only).

A section is pinned to a group of its lane by hand (G1 = 1), or given back to
the lane's own packing: a guarded, audited write of the arrangement table
only. The lanes payload carries the pin. The board packs its groups in the
browser (``static/js/timetable-lane-groups.js``) by the programme Excel's time
packing; the parity test runs both on the same random cases.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.models import AuditLog, BoardSectionArrangement, TimetableScenario
from core.services.rbac import ROLE_GENERAL_ADVISOR
from core.services.timetable_board_lanes import build_board_lanes
from core.services.timetable_per_plan_export import _time_fit_groups
from core.services.timetable_workspace import _time_mask
from tests import one_teacher_support as fx

ROOT = Path(__file__).resolve().parents[1]
MEETINGS = (("SUN", "09:00", "10:15"), ("TUE", "09:00", "10:15"))
LENS = {"sections": {}, "courses": {}}


@pytest.fixture
def http() -> Client:
    user = User.objects.create_user(username="groups-advisor")
    user.groups.add(Group.objects.get_or_create(name=ROLE_GENERAL_ADVISOR)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def board():
    sc, board = fx.scenario("Groups by hand", programs=("AI", "AI2"))
    key = fx.requirement("AI", "CS289", "Software engineering")
    fx.budget(sc, key, 2)
    s1 = fx.section(sc, key, "S1")
    s2 = fx.section(sc, key, "S2")
    fx.place(board, s1, MEETINGS, room="R101")
    fx.place(board, s2, (("MON", "09:00", "10:15"), ("WED", "09:00", "10:15")), room="R101")
    return sc, board, s1, s2


def _assign(client: Client, board, pairs):
    body = {
        "board_id": board.id,
        "assignments": [{"term_section_id": i, "group": g} for i, g in pairs],
    }
    return client.post("/ops/tw/section-group/", json.dumps(body), content_type="application/json")


def _group(client: Client, board, ids, group):
    return _assign(client, board, [(i, group) for i in ids])


def _row(sc, board, section) -> dict:
    return build_board_lanes(sc.pk, seating=None, lens=LENS)[str(board.pk)]["sections"][
        str(section.pk)
    ]


@pytest.mark.django_db
def test_a_section_is_pinned_to_a_group_and_given_back(http, board) -> None:
    sc, board, s1, s2 = board
    answer = _group(http, board, [s1.id], 2)
    assert answer.status_code == 200
    assert answer.json()["changes"] == [
        {"term_section_id": s1.id, "before": None, "after": 2, "changed": True}
    ]
    assert _row(sc, board, s1)["group"] == 2
    assert _row(sc, board, s2)["group"] is None
    row = BoardSectionArrangement.objects.get()
    assert (row.lane, row.group_no) == ("", 2), "a group pinned, the lane still the rule's"
    assert _row(sc, board, s1)["placed"] == "" and _row(sc, board, s1)["reason"] != "placed"
    # The same group again changes nothing; back to the packing, the row goes.
    assert _group(http, board, [s1.id], 2).json()["changes"][0]["changed"] is False
    assert _group(http, board, [s1.id], None).json()["changes"][0] == {
        "term_section_id": s1.id,
        "before": 2,
        "after": None,
        "changed": True,
    }
    assert not BoardSectionArrangement.objects.exists()
    audits = [
        json.loads(a.details_json) for a in AuditLog.objects.filter(action="tw.board.section_group")
    ]
    assert [a["changes"][0]["after"] for a in audits] == [2, None]


@pytest.mark.django_db
def test_a_lane_by_hand_clears_the_group_pin_and_says_which(http, board) -> None:
    """Group numbers belong to one lane: a section put in another lane by hand,
    or given back to the rule, loses its pin; the answer names it for Undo."""
    sc, board, s1, _s2 = board

    def lane(value):
        return http.post(
            "/ops/tw/section-lane/",
            json.dumps({"board_id": board.id, "term_section_id": s1.id, "lane": value}),
            content_type="application/json",
        ).json()

    lane("AI2")
    _group(http, board, [s1.id], 3)
    assert (_row(sc, board, s1)["lane"], _row(sc, board, s1)["group"]) == ("AI2", 3)
    assert lane("AI")["group_before"] == 3
    row = BoardSectionArrangement.objects.get()
    assert (row.lane, row.group_no) == ("AI", None)
    _group(http, board, [s1.id], 2)
    assert lane("")["group_before"] == 2
    assert not BoardSectionArrangement.objects.exists(), "nothing left to say: the row goes"
    # A group pinned with the lane left to the rule stays while the lane does.
    _group(http, board, [s1.id], 2)
    assert lane("")["changed"] is False
    assert BoardSectionArrangement.objects.get().group_no == 2


@pytest.mark.django_db
def test_one_call_pins_each_section_to_its_own_group_all_or_none(http, board) -> None:
    sc, board, s1, s2 = board
    refused = _assign(http, board, [(s1.id, 2), (s2.id, 31)])
    assert refused.json()["error"]["code"] == "INVALID_GROUP"
    assert not BoardSectionArrangement.objects.exists(), "nothing saved when one is refused"
    answer = _assign(http, board, [(s1.id, 2), (s2.id, 1)]).json()
    assert [(c["term_section_id"], c["after"]) for c in answer["changes"]] == [
        (s1.id, 2),
        (s2.id, 1),
    ]
    assert (_row(sc, board, s1)["group"], _row(sc, board, s2)["group"]) == (2, 1)
    assert AuditLog.objects.filter(action="tw.board.section_group").count() == 1


@pytest.mark.django_db
def test_a_lane_resets_its_groups_in_one_call(http, board) -> None:
    sc, board, s1, s2 = board
    _group(http, board, [s1.id], 2)
    _group(http, board, [s2.id], 1)
    answer = _group(http, board, [s1.id, s2.id], None).json()
    assert [c["before"] for c in answer["changes"]] == [2, 1]
    assert not BoardSectionArrangement.objects.exists()


@pytest.mark.django_db
def test_group_refusals_write_nothing(http, board) -> None:
    sc, board, s1, s2 = board
    other = fx.section(sc, s1.course_key, "S3")  # not on the board

    def refused(response, status: int, code: str) -> None:
        assert response.status_code == status, response.content
        assert response.json()["error"]["code"] == code

    for bad in (0, 31, "2", True, 1.5):
        refused(_group(http, board, [s1.id], bad), 400, "INVALID_GROUP")
    refused(_group(http, board, [], 1), 400, "INVALID_INPUT")
    refused(_group(http, board, [s1.id, s1.id], 1), 400, "INVALID_INPUT")
    refused(_group(http, board, [s1.id, "x"], 1), 400, "INVALID_INPUT")
    # Ids int() refuses although str.isdigit() passes them, and an infinite
    # JSON number, as the board or a section: a 400 each, never a 500.
    for bad_id in ("²", "1" * 4301, float("inf"), 2**63):
        refused(_group(http, board, [s1.id, bad_id], 1), 400, "INVALID_INPUT")
        refused(_group(http, type("Bad", (), {"id": bad_id})(), [s1.id], 1), 400, "INVALID_INPUT")
    refused(_group(http, board, [s1.id, other.id], 1), 404, "SECTION_NOT_ON_BOARD")
    TimetableScenario.objects.filter(pk=sc.pk).update(status="published")
    refused(_group(http, board, [s2.id], 1), 400, "SCENARIO_PUBLISHED")
    assert not BoardSectionArrangement.objects.exists()


@pytest.mark.django_db
def test_a_copy_carries_the_groups(http, board) -> None:
    from core.services.timetable_scenario_copy import copy_timetable_scenario

    sc, board, s1, _s2 = board
    _group(http, board, [s1.id], 2)
    copy = copy_timetable_scenario(sc.pk, name="Groups by hand (copy)")
    assert list(
        BoardSectionArrangement.objects.filter(board__scenario=copy.scenario).values_list(
            "section_label", "lane", "group_no"
        )
    ) == [("S1", "", 2)]


DAYS = ("SUN", "MON", "TUE", "WED", "THU")
STARTS = ("08:00", "09:00", "09:30", "10:30", "11:00", "13:00", "14:30")
LENGTHS = (50, 75, 100)


def _end(start: str, length: int) -> str:
    h, m = map(int, start.split(":"))
    total = h * 60 + m + length
    return f"{total // 60:02d}:{total % 60:02d}"


def _cases(seed: int, count: int) -> list[list[dict]]:
    rng = random.Random(seed)
    cases = []
    next_id = 1
    for _ in range(count):
        courses = []
        for code in range(rng.randint(1, 5)):
            sections = []
            for _section in range(rng.randint(1, 4)):
                meetings = []
                for _meeting in range(rng.randint(1, 2)):
                    start = rng.choice(STARTS)
                    meetings.append(
                        {
                            "day": rng.choice(DAYS),
                            "start": start,
                            "end": _end(start, rng.choice(LENGTHS)),
                        }
                    )
                sections.append({"id": next_id, "meetings": meetings})
                next_id += 1
            courses.append({"course": f"C{code}", "sections": sections})
        cases.append(courses)
    return cases


def _python_groups(courses: list[dict]) -> list[list[int]]:
    options = {}
    for course in courses:
        options[course["course"]] = []
        for section in course["sections"]:
            mask = 0
            for meeting in section["meetings"]:
                mask |= _time_mask(meeting["day"], meeting["start"], meeting["end"])
            options[course["course"]].append((section["id"], mask))
    return _time_fit_groups(options, repeat=True)


def test_the_board_packs_its_groups_as_the_programme_excel_does() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed to run the board's packing")
    cases = _cases(seed=20261201, count=300)
    script = (
        "const G = require(process.argv[1]);"
        "let input = '';"
        "process.stdin.on('data', chunk => { input += chunk; });"
        "process.stdin.on('end', () => { process.stdout.write(JSON.stringify(JSON.parse(input).map(G.pack))); });"
    )
    result = subprocess.run(
        [node, "-e", script, str(ROOT / "static/js/timetable-lane-groups.js")],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=True,
    )
    board = json.loads(result.stdout)
    assert board == [_python_groups(courses) for courses in cases]
    # The cases are not trivial: groups repeat sections and meet at one time.
    assert sum(len(groups) > 1 for groups in board) > 150
