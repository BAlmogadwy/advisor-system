"""What the planner suggests for a course that does not fit (`planner_swaps`), from real rows.

The search itself is tested in `test_section_swaps`. Here: what is asked about, what may change,
what the reply says, and that a build keeps the promise once somebody makes the change.
"""

from __future__ import annotations

import itertools
import json
import random
from collections.abc import Sequence
from typing import Any

import pytest
from django.test import Client

from core.models import ProgrammeRequirement, TermSection
from core.services import planner_swaps
from core.services.academic_settings import save_defaults
from core.services.class_week import Meeting, Section
from core.services.planner_builder import Meeting as BuilderMeeting
from core.services.planner_builder import _catalog_for_courses, build_plans
from core.services.rbac import ROLE_SUPER_ADMIN
from core.services.section_swaps import Row
from core.services.student_sections import get_student_term_baseline
from core.services.timetable_snapshots import Snapshot
from tests.section_moves_support import (
    OTHER,
    OWN,
    TERM,
    YEAR,
    add_section,
    add_student,
    register,
)
from tests.timetable_request_support import staff_user

pytestmark = pytest.mark.django_db

SID = 4_790_001

#: The student is in CS902 M1 and CS903 M1. CS901 M1 meets at the time of CS902 M1.
SECTIONS = {
    "CS901 M1": "SUN 08:00-09:15",
    "CS902 M1": "SUN 08:30-09:45",
    "CS902 M2": "MON 08:00-09:15",
    "CS903 M1": "TUE 08:00-09:15",
    "CS903 M2": "WED 08:00-09:15",
}


@pytest.fixture(autouse=True)
def _a_student_of_this_term(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("core.authz._rate_buckets", {})
    save_defaults(int(YEAR), int(TERM), int(YEAR), int(TERM))
    add_student(SID)


@pytest.fixture()
def staff() -> Client:
    client = Client()
    client.force_login(staff_user("sw-admin", ROLE_SUPER_ADMIN))
    return client


def term(sections: dict[str, str] = SECTIONS, **changed: Any) -> dict[str, TermSection]:
    """These sections on file, each course in the student's plan for three hours."""
    rows = {}
    for name, times in {**sections, **changed}.items():
        code = name.split()[0]
        ProgrammeRequirement.objects.get_or_create(
            program=OWN,
            course_code=code,
            defaults={
                "course_name": f"COURSE {code}",
                "programme_term": 3,
                "credit_hours": 3,
                "type": "Mandatory",
            },
        )
        rows[name] = add_section(name, times, course_name=f"مقرر {code}")
    return rows


def item(code: str, *pins: TermSection, **fields: Any) -> dict[str, Any]:
    return {
        "course_code": code,
        "credits": 3,
        "status": "Eligible",
        "must_take": False,
        "pinned_sections": [{"term_section_id": s.pk, "section": s.section} for s in pins],
        **fields,
    }


def build(client: Client, *shortlist: dict[str, Any], **fields: Any) -> dict[str, Any]:
    """The reply the page gets, with the rule switched on."""
    body = {
        "student_id": str(SID),
        "academic_year": YEAR,
        "term": TERM,
        "mode": "keep",
        "swap": True,
        "shortlist": list(shortlist),
        **fields,
    }
    reply = client.post("/ops/planner/build/", json.dumps(body), content_type="application/json")
    assert reply.status_code == 200, reply.content
    return reply.json()


def told(suggestions: list[dict[str, Any]]) -> dict[str, list[str]]:
    """{"CS901": ["CS902 M1>M2 instead of CS904 or CS905"]}: the changes that let each course in,
    and what goes for it."""

    def read(way: dict[str, Any]) -> str:
        changes = ", ".join(
            f"{c['course_code']} {c['from_section']}>{c['section']}" for c in way["changes"]
        )
        gone = " or ".join("+".join(courses) for courses in way["instead_of"])
        return f"{changes} instead of {gone}" if gone else changes

    return {
        "+".join(found["course_codes"]): list(map(read, found["ways"])) for found in suggestions
    }


# ---------------------------------------------------------------------------
# The reply
# ---------------------------------------------------------------------------


def test_a_course_with_a_registered_one_in_its_way_is_told_what_would_let_it_in(staff):
    rows = term(
        **{"CS902 M7": SECTIONS["CS902 M2"], "CS903 M1": "TUE 10:00-11:15; TUE 08:00-09:15"}
    )
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    reply = build(staff, item("CS901"))
    assert reply["options"] == [], "nothing fits as the week is"
    assert reply["summary"]["swaps_required"] == 1
    assert reply["swap_suggestions"] == [
        {
            "course_codes": ["CS901"],
            "complete": True,
            "ways": [
                {
                    "places": [
                        {
                            "course_code": "CS901",
                            "section": "M1",
                            "term_section_id": rows["CS901 M1"].pk,
                            "meetings": [
                                {
                                    "day": "SUN",
                                    "start_time": "08:00",
                                    "end_time": "09:15",
                                    "online": False,
                                }
                            ],
                            "same_times": [],
                        }
                    ],
                    "changes": [
                        {
                            "course_code": "CS902",
                            "from_section": "M1",
                            "from_term_section_id": rows["CS902 M1"].pk,
                            "section": "M2",
                            "term_section_id": rows["CS902 M2"].pk,
                            "meetings": [
                                {
                                    "day": "MON",
                                    "start_time": "08:00",
                                    "end_time": "09:15",
                                    "online": False,
                                }
                            ],
                            # At the same times, so it would do as well.
                            "same_times": [
                                {"section": "M7", "term_section_id": rows["CS902 M7"].pk}
                            ],
                        }
                    ],
                    "moved": [],
                    "now": {
                        "days_on_campus": 2,
                        "idle_minutes": 45,
                        "earliest_start": "08:00",
                        "latest_end": "11:15",
                    },
                    "after": {
                        "days_on_campus": 3,
                        "idle_minutes": 45,
                        "earliest_start": "08:00",
                        "latest_end": "11:15",
                    },
                    "also": [],
                    "instead_of": [],
                }
            ],
        }
    ]


def test_nothing_is_looked_for_unless_it_is_asked_for_and_something_is_left_out(staff, monkeypatch):
    rows = term()
    register(SID, rows["CS902 M1"])
    monkeypatch.setattr(planner_swaps, "for_build", lambda *a, **k: pytest.fail("it was asked"))
    assert build(staff, item("CS901"), swap=False)["swap_suggestions"] == []
    # CS903 fits, and nothing is left out.
    assert build(staff, item("CS903"))["swap_suggestions"] == []


def test_that_no_change_helps_is_said_too(staff):
    rows = term(**{"CS902 M2": SECTIONS["CS901 M1"]})
    register(SID, rows["CS902 M1"])
    reply = build(staff, item("CS901"))
    assert reply["swap_suggestions"] == [{"course_codes": ["CS901"], "complete": True, "ways": []}]
    assert reply["summary"]["swaps_required"] == 0


def test_an_online_class_makes_no_day_on_campus(staff):
    rows = term(**{"CS902 M1": "SUN 08:30-09:45 online", "CS902 M2": "MON 18:00-19:40 online"})
    register(SID, rows["CS902 M1"])
    (way,) = build(staff, item("CS901"))["swap_suggestions"][0]["ways"]
    assert way["changes"][0]["meetings"][0]["online"] is True
    assert (way["now"]["days_on_campus"], way["after"]["days_on_campus"]) == (0, 1)
    assert way["now"]["earliest_start"] is None


# ---------------------------------------------------------------------------
# Beside the options
# ---------------------------------------------------------------------------


def test_an_option_says_what_would_let_in_the_courses_it_leaves_out(staff):
    rows = term(**{"CS904 M1": "WED 10:00-11:15"})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    reply = build(staff, item("CS901"), item("CS904"))
    placed = {m["course_code"]: m["section"] for m in reply["options"][0]["mappings"]}
    assert placed == {"CS904": "M1"}
    assert told(reply["options"][0]["swap_suggestions"]) == {"CS901": ["CS902 M1>M2"]}
    assert reply["swap_suggestions"] == reply["options"][0]["swap_suggestions"]


def test_an_option_that_places_fewer_is_asked_only_about_what_no_option_has(staff):
    """CS905 meets at the time CS902 would move to. So beside it CS901 fits only instead of it,
    and beside CS904 alone it does. CS904 and CS905 have an option without any change."""
    rows = term(**{"CS904 M1": "WED 10:00-11:15", "CS905 M1": SECTIONS["CS902 M2"]})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    reply = build(staff, item("CS901"), item("CS904"), item("CS905"))
    beside = {
        " ".join(sorted(m["course_code"] for m in option["mappings"])): told(
            option["swap_suggestions"]
        )
        for option in reply["options"]
    }
    instead = {"CS901": ["CS902 M1>M2 instead of CS905"]}
    assert beside == {
        "CS904 CS905": instead,
        "CS904": {"CS901": ["CS902 M1>M2"]},
        "CS905": instead,
    }
    # The reply's own are those of the option that places the most.
    assert told(reply["swap_suggestions"]) == instead


def beside(
    rows: dict[str, TermSection],
    *options: str,
    must: tuple[str, ...] = (),
    tried: str = "",
    room: int | None = None,
) -> tuple[list[dict], list[list[dict]]]:
    """What the reply and each of these options say, for a student who is in CS902 M1, or in CS903
    as well. Every course has three hours."""
    baseline = get_student_term_baseline(str(SID), YEAR, TERM, snapshot=Snapshot.EFFECTIVE)
    codes = sorted({name.split()[0] for name in rows} - {"CS902", "CS903"})

    def offered(*codes: str) -> dict[str, Any]:
        return _catalog_for_courses(YEAR, TERM, list(codes), "M", OWN)

    built = [
        {
            "scheduled": len(names),
            "mappings": [
                {"course_key": name.split()[0], "term_section_id": rows[name].id} for name in names
            ],
        }
        for names in (option.split(", ") for option in options)
    ]
    found = planner_swaps.for_build(
        built,
        shortlist=[
            item(code, must_take=code in (*must, tried), only_tried=code == tried) for code in codes
        ],
        usable=offered(*codes),
        kept=baseline,
        held_ids=(),
        open_to_held=offered("CS902", "CS903"),
        program=OWN,
        hours=dict.fromkeys(codes, 3),
        room=room,
    )
    return found, [option["swap_suggestions"] for option in built]


def test_the_reply_repeats_the_fullest_option_wherever_it_stands():
    rows = term(**{"CS904 M1": "WED 10:00-11:15", "CS905 M1": SECTIONS["CS902 M2"]})
    register(SID, rows["CS902 M1"])
    found, each = beside(rows, "CS904 M1", "CS904 M1, CS905 M1")
    assert list(map(told, each)) == [
        {"CS901": ["CS902 M1>M2"]},
        {"CS901": ["CS902 M1>M2 instead of CS905"]},
    ]
    assert found == each[1]


def test_nothing_is_asked_for_where_another_option_has_the_course():
    """CS904 meets at the times of CS905 M1 and of CS906. CS905 would also fit beside it, in M2,
    if CS902 changed. But it is in the other option, and nobody has to change anything for it."""
    rows = term(
        **{
            "CS901 M1": "THU 10:00-11:15",
            "CS904 M1": "WED 10:00-11:15",
            "CS905 M1": "WED 09:00-10:15",
            "CS905 M2": SECTIONS["CS902 M1"],
            "CS906 M1": "WED 11:00-12:15",
        }
    )
    register(SID, rows["CS902 M1"])
    # Nor does the fuller one say that nothing helps CS904: the other has it.
    options = "CS901 M1, CS905 M1, CS906 M1", "CS901 M1, CS904 M1"
    assert beside(rows, *options)[1] == [[], []]
    # Where it places as many as the other, the change would give more than either has. CS906 is in
    # neither, and fits instead of CS904 without any change.
    options = "CS901 M1, CS905 M1", "CS901 M1, CS904 M1"
    way = ["CS902 M1>M2"]
    assert list(map(told, beside(rows, *options)[1])) == [{"CS904": way}, {"CS905": way}]


# ---------------------------------------------------------------------------
# Instead of another course
# ---------------------------------------------------------------------------


@pytest.fixture()
def three_hours_a_day() -> dict[str, TermSection]:
    """CS902 is in the way of CS901, and could move to Monday. CS904, CS905 and CS906 are new too,
    and nothing meets CS901."""
    rows = term(
        **{
            "CS904 M1": "WED 10:00-11:15",
            "CS905 M1": "THU 10:00-11:15",
            "CS906 M1": "THU 12:00-13:15",
        }
    )
    register(SID, rows["CS902 M1"])
    return rows


ALL_THREE = "CS904 M1, CS905 M1, CS906 M1"


def test_a_course_that_has_no_hours_left_fits_instead_of_any_other(three_hours_a_day):
    found, _each = beside(three_hours_a_day, ALL_THREE, room=9)
    assert told(found) == {"CS901": ["CS902 M1>M2 instead of CS904 or CS905 or CS906"]}
    ((way,),) = [one["ways"] for one in found]
    # Each of them leaves another week. What CS901 and CS902 do is the same with all of them.
    assert (way["now"], way["after"]) == (None, None)
    assert [place["section"] for place in way["places"]] == ["M1"]


def test_with_fewer_hours_several_courses_have_to_go(three_hours_a_day):
    found, _each = beside(three_hours_a_day, ALL_THREE, room=6)
    # One choice of two is enough to read.
    assert told(found) == {"CS901": ["CS902 M1>M2 instead of CS904+CS905"]}
    # Where one course goes, or two, the week is known: Sunday and Monday, and CS906 on Thursday.
    ((way,),) = [one["ways"] for one in found]
    assert (way["now"]["days_on_campus"], way["after"]["days_on_campus"]) == (3, 3)
    assert way["now"]["idle_minutes"] == 45 and way["after"]["idle_minutes"] == 0


def test_no_required_course_goes_for_another(three_hours_a_day):
    must = "CS904", "CS906"
    found, _each = beside(three_hours_a_day, ALL_THREE, must=must, room=9)
    assert told(found) == {"CS901": ["CS902 M1>M2 instead of CS905"]}
    must = "CS904", "CS905", "CS906"
    assert beside(three_hours_a_day, ALL_THREE, must=must, room=9)[0] == []


def test_a_course_that_is_only_tried_may_go_like_any_other_new_one(three_hours_a_day):
    """Every option has it, as if it were required. The student can still do without it."""
    must, tried = ("CS904", "CS906"), "CS905"
    found, _each = beside(three_hours_a_day, ALL_THREE, must=must, tried=tried, room=9)
    assert told(found) == {"CS901": ["CS902 M1>M2 instead of CS905"]}
    found, _each = beside(three_hours_a_day, ALL_THREE, tried=tried, room=9)
    assert told(found) == {"CS901": ["CS902 M1>M2 instead of CS904 or CS905 or CS906"]}


def test_that_nothing_helps_is_said_only_where_it_is_always_so():
    """CS905 is where CS902 would have to go. Without it CS901 fits, so something helps. Nothing
    does where CS905 has to stay, or where CS902 has no other section."""
    rows = term(**{"CS905 M1": SECTIONS["CS902 M2"], "CS906 M1": "WED 08:00-09:15"})
    register(SID, rows["CS902 M1"])
    option = "CS905 M1, CS906 M1"
    assert told(beside(rows, option)[0]) == {"CS901": ["CS902 M1>M2 instead of CS905"]}
    nothing_helps = [{"course_codes": ["CS901"], "complete": True, "ways": []}]
    assert beside(rows, option, must=("CS905",))[0] == nothing_helps
    rows["CS902 M2"].delete()
    assert beside(rows, option)[0] == nothing_helps
    # With a section of CS902 at an unknown time nobody knows.
    add_section("CS902 M9", "", course_name="COURSE CS902")
    assert beside(rows, option)[0] == [{**nothing_helps[0], "complete": False}]


def test_nothing_is_said_of_a_course_that_only_another_new_one_keeps_out():
    """CS907 meets at the time of CS905 and of nothing else: it is one or the other, and no change
    of section decides it. CS901 stands beside it with a change."""
    rows = term(**{"CS905 M1": "WED 08:00-09:15", "CS907 M1": "WED 08:30-09:45"})
    register(SID, rows["CS902 M1"])
    assert told(beside(rows, "CS905 M1")[0]) == {"CS901": ["CS902 M1>M2"]}


def test_a_course_goes_only_where_no_change_does_it_beside_all_of_them():
    """CS902 could go to M2, where CS905 is, or to M3 with one more change."""
    rows = term(
        **{
            "CS902 M3": "TUE 08:30-09:45",
            "CS905 M1": SECTIONS["CS902 M2"],
            "CS906 M1": "WED 10:00-11:15",
        }
    )
    register(SID, rows["CS902 M1"])
    option = "CS905 M1, CS906 M1"
    assert told(beside(rows, option)[0]) == {"CS901": ["CS902 M1>M3"]}


def test_the_fewest_changes_are_first_whichever_course_goes_for_them():
    """Without CS904 the student changes CS902 and CS903, and without CS905 CS902 only."""
    rows = term(
        **{
            "CS902 M2": "TUE 08:30-09:45",
            "CS902 M3": "MON 08:00-09:15",
            "CS904 M1": SECTIONS["CS903 M2"],
            "CS905 M1": "MON 08:30-09:45",
        }
    )
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    assert told(beside(rows, "CS904 M1, CS905 M1")[0]) == {
        "CS901": [
            "CS902 M1>M3 instead of CS905",
            "CS902 M1>M2, CS903 M1>M2 instead of CS904",
        ]
    }


def test_no_more_ways_are_told_than_somebody_reads():
    """CS902 could go to four sections, and a course of the option is where each of them is."""
    hours = dict(
        enumerate(("MON 08:00-09:15", "TUE 08:00-09:15", "WED 08:00-09:15", "THU 08:00-09:15"), 2)
    )
    rows = term(
        **{f"CS902 M{n}": when for n, when in hours.items()},
        **{f"CS91{n} M1": when for n, when in hours.items()},
    )
    register(SID, rows["CS902 M1"])
    found, _each = beside(rows, ", ".join(f"CS91{n} M1" for n in hours))
    assert told(found) == {"CS901": [f"CS902 M1>M{n} instead of CS91{n}" for n in (2, 3, 4)]}


def test_a_course_with_a_way_of_its_own_is_named_where_it_fits_with_this_change_too():
    """CS901 fits if CS902 goes where CS905 is. CS906 would fit then as well. By itself it takes
    the hours of CS903, which has another section, and no course goes for that."""
    rows = term(
        **{
            "CS905 M1": SECTIONS["CS902 M2"],
            "CS906 M1": "SUN 09:20-10:10",
            "CS906 M2": SECTIONS["CS903 M1"],
        }
    )
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    first, second = beside(rows, "CS905 M1")[0]
    # In the order of the shortlist, whichever kind of way each has.
    assert told([first]) == {"CS901": ["CS902 M1>M2 instead of CS905"]}
    assert told([second]) == {"CS906": ["CS903 M1>M2"]}
    assert first["ways"][0]["also"] == ["CS906"]


def test_what_else_is_so_is_said_only_where_it_is_so_whichever_course_goes():
    ways = [
        {
            "changes": [{"term_section_id": 7}],
            "places": [{"section": "M1"}],
            "moved": [{"section": "M4"}, {"section": "M5"}],
            "now": {"days_on_campus": 3},
            "after": {"days_on_campus": days},
            "also": also,
            "instead_of": [[gone]],
        }
        for gone, days, also in (("CS904", 2, ["CS908"]), ("CS905", 3, ["CS907", "CS908"]))
    ]
    ways[1]["moved"] = ways[1]["moved"][1:]
    assert planner_swaps._whichever_goes(ways) == {
        "changes": [{"term_section_id": 7}],
        "places": [{"section": "M1"}],
        "moved": [{"section": "M5"}],
        "now": None,
        "after": None,
        "also": ["CS908"],
        "instead_of": [["CS904"], ["CS905"]],
    }
    assert planner_swaps._whichever_goes(ways[:1]) == ways[0]


class MadeUp:
    """A plan made up by chance: two registered courses and four new ones, each with up to three
    sections in a week of eight hours, a timetable of some of the new ones, which of them are
    required or only tried, and the hours there are. Every course has three."""

    HELD, NEW = ("HH1", "HH2"), ("AA1", "BB1", "CC1", "DD1")

    def __init__(self, seed: int) -> None:
        draw = random.Random(seed)
        number = itertools.count(1)
        hours = [(day, hour) for day in ("SUN", "MON") for hour in range(8, 12)]
        self.sections = {
            code: [
                {
                    "term_section_id": next(number),
                    "section": f"M{n + 1}",
                    "course_name": code,
                    "meetings": [
                        BuilderMeeting(day, f"{hour:02d}:00", f"{hour + 1:02d}:00")
                        for day, hour in draw.sample(hours, draw.choice([1, 1, 2]))
                    ],
                }
                for n in range(draw.randint(1, 3))
            ]
            for code in (*self.HELD, *self.NEW)
        }
        self.room = draw.choice([99, 9, 6, 3])
        self.placed: dict[str, int] = {}
        taken = [self.sections[code][0] for code in self.HELD]
        self.possible = self._free(taken)
        for code in draw.sample(self.NEW, 4):
            for section in self.sections[code]:
                if self._free([*taken, section]) and 3 * len(self.placed) < self.room:
                    taken.append(section)
                    self.placed[code] = section["term_section_id"]
                    break
        self.required = {code for code in self.placed if draw.random() < 0.25}
        self.others = [code for code in self.placed if code not in self.required]
        self.tried = draw.choice([None, *self.others])

    @staticmethod
    def _free(sections: Sequence[dict[str, Any]]) -> bool:
        hours = [(m.day, m.start) for section in sections for m in section["meetings"]]
        return len(hours) == len(set(hours))

    def said(self) -> dict[str, dict[str, Any]]:
        """What the planner says, by course."""
        kept = [
            {
                "course_key": code,
                "course_name": code,
                "term_section_id": self.sections[code][0]["term_section_id"],
                "section": "M1",
                "day": m.day,
                "start_time": m.start,
                "end_time": m.end,
            }
            for code in self.HELD
            for m in self.sections[code][0]["meetings"]
        ]
        mappings = [
            {"course_key": code, "term_section_id": section}
            for code, section in self.placed.items()
        ]
        found = planner_swaps.for_build(
            [{"scheduled": len(mappings), "mappings": mappings}],
            shortlist=[
                item(
                    code,
                    must_take=code in self.required or code == self.tried,
                    only_tried=code == self.tried,
                )
                for code in self.NEW
            ],
            usable={code: self.sections[code] for code in self.NEW},
            kept=kept,
            held_ids=(),
            open_to_held={code: self.sections[code] for code in self.HELD},
            program=OWN,
            hours=dict.fromkeys(self.NEW, 3),
            room=self.room,
        )
        return {one["course_codes"][0]: one for one in found}

    def changes(
        self, *new: str, gone: Sequence[str] = (), to: set[int] | None = None
    ) -> int | None:
        """By trying every week there is: how many registered courses change so that these fit
        beside the timetable without some of it. None where not even all of them do. ``to``: only
        the weeks where those that change are in these sections."""
        new = *(code for code in self.placed if code not in gone), *new
        if 3 * len(new) > self.room:
            return None
        counts = []
        for week in itertools.product(*(self.sections[code] for code in (*self.HELD, *new))):
            changed = {
                section["term_section_id"]
                for code, section in zip(self.HELD, week, strict=False)
                if section is not self.sections[code][0]
            }
            if to in (None, changed) and self._free(week):
                counts.append(len(changed))
        return min(counts, default=None)


def test_it_says_what_trying_every_week_there_is_says():
    """Whether a course fits, how many others go for it, with how few changes, and that each week
    it speaks of can be had."""
    seen = dict.fromkeys(("beside", "instead", "nothing helps", "nothing said"), 0)
    for seed in range(400):
        plan = MadeUp(seed)
        if not plan.possible or not plan.placed:
            continue
        said = plan.said()
        for course in set(plan.NEW) - set(plan.placed):
            case, found = (seed, course), said.get(course)
            beside, alone = plan.changes(course), plan.changes(course, gone=plan.others)
            no_hours = 3 * (len(plan.required) + 1) > plan.room
            if beside == 0 or no_hours or (beside is None and alone == 0):
                seen["nothing said"] += 1
                assert found is None, case
                continue
            assert found and found["complete"], case
            if alone is None:
                seen["nothing helps"] += 1
                assert found["ways"] == [], case
                continue
            tried = {
                gone: plan.changes(course, gone=gone)
                for size in range(len(plan.others) + 1)
                for gone in itertools.combinations(plan.others, size)
            }
            fits = {gone: changes for gone, changes in tried.items() if changes is not None}
            fewest_gone = min(map(len, fits))
            fewest_changes = min(fits[gone] for gone in fits if len(gone) == fewest_gone)
            seen["instead" if fewest_gone else "beside"] += 1
            assert len(found["ways"][0]["changes"]) == fewest_changes, case
            for way in found["ways"]:
                to = {change["term_section_id"] for change in way["changes"]}
                for gone in way["instead_of"] or [[]]:
                    assert len(gone) == fewest_gone, case
                    assert plan.changes(course, *way["also"], gone=gone, to=to) == len(to), case
    assert min(seen.values()) >= 20, seen


def test_what_is_only_planned_steps_aside_without_being_asked_about(staff):
    # CS904 is new as well. It goes to M2, so that CS902 can take the hours of its M1.
    rows = term(**{"CS904 M1": SECTIONS["CS902 M2"], "CS904 M2": "THU 08:00-09:15"})
    register(SID, rows["CS902 M1"])
    reply = build(staff, item("CS901"), item("CS904", rows["CS904 M1"]))
    # Fixed to M1 by the adviser, it stays, and CS902 has nowhere to go beside it.
    assert told(reply["swap_suggestions"]) == {"CS901": ["CS902 M1>M2 instead of CS904"]}
    reply = build(staff, item("CS901"), item("CS904"))
    options = reply["options"]
    assert reply["swap_suggestions"] == options[0]["swap_suggestions"]
    ways = {
        o["mappings"][0]["section"]: o["swap_suggestions"][0]["ways"][0]
        for o in options
        if len(o["mappings"]) == 1
    }
    assert ways["M2"]["moved"] == []
    (moved,) = ways["M1"]["moved"]
    assert (moved["course_code"], moved["from_section"], moved["section"]) == ("CS904", "M1", "M2")
    # Each option has its own, and the reply repeats those of the first.
    assert len({json.dumps(o["swap_suggestions"]) for o in options if len(o["mappings"]) == 1}) == 2


def test_other_courses_that_fit_with_the_same_change_are_named(staff):
    rows = term(
        **{
            "CS902 M1": "SUN 08:00-11:00",
            "CS904 M1": "SUN 09:30-10:45",
            "CS905 M1": "SUN 08:00-10:45",
        }
    )
    register(SID, rows["CS902 M1"])
    found = build(staff, item("CS901"), item("CS904"), item("CS905"))["swap_suggestions"]
    also = {s["course_codes"][0]: [way["also"] for way in s["ways"]] for s in found}
    # CS905 takes the hours of both others.
    assert also == {"CS901": [["CS904"]], "CS904": [["CS901"]], "CS905": [[]]}
    # With hours left for one course only, no other one is.
    found = build(staff, item("CS901"), item("CS904"), max_credits=6)["swap_suggestions"]
    assert [way["also"] for s in found for way in s["ways"]] == [[], []]


# ---------------------------------------------------------------------------
# What is asked about
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "asked, fields",
    [
        ({"course_code": "CS999"}, {}),  # No section of it is on file.
        ({"course_code": "CS906"}, {}),  # The times of its section are not.
        ({"status": "Blocked", "missing_prerequisites": ["CS800"]}, {}),
        ({}, {"max_credits": 3}),  # The registered course has them all.
        ({"credits": 4}, {"max_credits": 6}),
    ],
)
def test_a_course_that_no_change_of_section_would_let_in_is_not_asked_about(staff, asked, fields):
    rows = term(**{"CS906 M1": ""})
    register(SID, rows["CS902 M1"])
    reply = build(staff, item("CS901", **asked), **fields)
    assert reply["options"] == [] and reply["swap_suggestions"] == []


def test_nor_is_one_that_the_required_courses_leave_no_hours_for(staff):
    # Room for one new course, and CS904 has it.
    rows = term(**{"CS904 M1": "WED 10:00-11:15"})
    register(SID, rows["CS902 M1"])
    reply = build(staff, item("CS901"), item("CS904", must_take=True), max_credits=6)
    assert [m["course_code"] for m in reply["options"][0]["mappings"]] == ["CS904"]
    assert reply["swap_suggestions"] == []
    # One that nobody requires could go for it.
    reply = build(staff, item("CS901"), item("CS904"), max_credits=6)
    assert told(reply["swap_suggestions"]) == {"CS901": ["CS902 M1>M2 instead of CS904"]}
    assert reply["summary"]["swaps_required"] == 1


@pytest.mark.parametrize("beside_an_option", [True, False])
def test_a_course_the_student_is_in_is_not_asked_about_as_a_new_one(staff, beside_an_option):
    rows = term(
        **{
            "CS902 M2": "SUN 08:00-09:15",
            "CS904 M1": "WED 10:00-11:15",
            "CS905 M1": "THU 10:00-11:15",
        }
    )
    register(SID, rows["CS902 M1"])
    fits = [item("CS904"), item("CS905")] if beside_an_option else []
    reply = build(staff, item("CS901"), item("CS902"), *fits)
    assert {o["scheduled"] for o in reply["options"]} == ({1, 2} if beside_an_option else set())
    for said in (reply, *reply["options"]):
        assert list(told(said["swap_suggestions"])) == ["CS901"]


def test_a_course_that_fits_as_the_week_is_needs_no_change():
    """No build leaves such a course out, unless it had no time to look at everything."""
    first, second = (
        Section(n, code, "M1", (Meeting(n, 480, 555),)) for n, code in enumerate(("CS901", "CS902"))
    )
    week = [Row("CS902", (second,))]
    assert planner_swaps.suggest(week, [[Row("CS901", free=(first,))]]) == []


def test_a_section_with_a_class_at_an_unknown_time_is_known_as_one():
    # The catalogue leaves a class without a time out of the meetings, and says so beside them.
    option = {
        "term_section_id": 1,
        "section": " M1 ",
        "meetings": [BuilderMeeting("SUN", "08:00", "09:15")],
    }
    ((whole,), (half,)) = (
        planner_swaps.catalogue_sections("CS901", [{**option, **more}], set())
        for more in ({}, {"meeting_issue_codes": ["MISSING_MEETING_DATA"]})
    )
    assert (whole.label, whole.readable, half.readable) == ("M1", True, False)
    assert whole.meetings == half.meetings == (Meeting(0, 480, 555),)


@pytest.mark.parametrize("mode", ["keep", "ignore"])
@pytest.mark.parametrize(
    "unknown, whole_weeks_only",
    [
        ("CS902 M2", True),
        ("CS902 M2", False),
        # Unless whole weeks are asked for, a build takes such a section and leaves nothing out.
        ("CS901 M2", True),
    ],
)
def test_a_section_of_unknown_times_leaves_open_whether_a_change_helps(
    unknown, whole_weeks_only, mode
):
    """One of the course that is left out, or one that the course in its way could go to. A build
    that takes whole weeks only has no such section to choose from, and it is on file all the same.
    """
    sections = {name: SECTIONS[name] for name in ("CS901 M1", "CS902 M1")}
    rows = term({**sections, unknown: ""})
    register(SID, rows["CS902 M1"])
    baseline = get_student_term_baseline(str(SID), YEAR, TERM, snapshot=Snapshot.EFFECTIVE)
    held = [item("CS902", rows["CS902 M1"], must_take=True)] if mode == "ignore" else []
    how = {
        "gender": "M",
        "program": OWN,
        "suggest_swaps": True,
        "require_complete_meetings": whole_weeks_only,
        "held_section_ids": {rows["CS902 M1"].pk} if mode == "ignore" else None,
    }

    def answer() -> list[dict[str, Any]]:
        built = build_plans(YEAR, TERM, [*held, item("CS901")], baseline, mode == "keep", **how)
        return built["swap_suggestions"]

    assert answer() == [{"course_codes": ["CS901"], "complete": False, "ways": []}]
    # Without it everything is known.
    rows[unknown].delete()
    assert answer() == [{"course_codes": ["CS901"], "complete": True, "ways": []}]


def test_with_the_hours_for_it_the_same_course_is(staff):
    rows = term()
    register(SID, rows["CS902 M1"])
    assert told(build(staff, item("CS901"), max_credits=6)["swap_suggestions"]) == {
        "CS901": ["CS902 M1>M2"]
    }


def test_an_exact_total_leaves_nothing_to_gain():
    rows = term(**{"CS904 M1": "WED 10:00-11:15"})
    register(SID, rows["CS902 M1"])
    how = {"gender": "M", "program": OWN, "suggest_swaps": True}
    baseline = [
        {
            "course_key": "CS902",
            "term_section_id": rows["CS902 M1"].pk,
            "section": "M1",
            "day": "SUN",
            "start_time": "08:30",
            "end_time": "09:45",
        }
    ]
    asked = [item("CS901"), item("CS904")]
    assert told(build_plans(YEAR, TERM, asked, baseline, True, **how)["swap_suggestions"]) == {
        "CS901": ["CS902 M1>M2"]
    }
    exact = build_plans(YEAR, TERM, asked, baseline, True, target_credits=3, **how)
    assert exact["options"] and exact["swap_suggestions"] == []


# ---------------------------------------------------------------------------
# What may change, and to what
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change, fields",
    [
        ({"closed": True}, {}),
        ({"section": "F2"}, {}),
        ({"section": "YM2"}, {}),
        ({"available_capacity": 30, "registered_count": 30}, {}),
        ({"programmes": (OTHER,)}, {}),
    ],
)
def test_a_section_the_student_cannot_take_is_not_suggested(staff, change, fields):
    rows = term({k: v for k, v in SECTIONS.items() if k != "CS902 M2"})
    register(SID, rows["CS902 M1"])
    programmes = change.pop("programmes", (OWN,)) if "programmes" in change else (OWN,)
    add_section("CS902 M2", "MON 08:00-09:15", programmes=programmes, **change)
    assert told(build(staff, item("CS901"), **fields)["swap_suggestions"]) == {"CS901": []}


@pytest.mark.parametrize(
    "change, programmes, allowed",
    [
        ({"available_capacity": 30, "registered_count": 30}, (OWN,), {"allow_full_sections": True}),
        ({}, (OTHER,), {"program_sections_only": False}),
    ],
)
def test_the_rules_of_the_build_hold_for_the_sections_it_suggests(
    staff, change, programmes, allowed
):
    rows = term({k: v for k, v in SECTIONS.items() if k != "CS902 M2"})
    register(SID, rows["CS902 M1"])
    add_section("CS902 M2", "MON 08:00-09:15", programmes=programmes, **change)
    assert told(build(staff, item("CS901"), **allowed)["swap_suggestions"]) == {
        "CS901": ["CS902 M1>M2"]
    }


@pytest.mark.parametrize("own_programme_only", [True, False])
@pytest.mark.parametrize(
    "on_the_section, in_the_plan, stays",
    [
        ("مقرر", "ORDINARY COURSE", False),
        ("مشروع التخرج (1)", "ORDINARY COURSE", True),
        ("مقرر", "INTERNSHIP", True),
    ],
)
def test_a_project_and_training_stay(staff, on_the_section, in_the_plan, stays, own_programme_only):
    rows = term()
    TermSection.objects.filter(course_key="CS902").update(course_name=on_the_section)
    ProgrammeRequirement.objects.filter(course_code="CS902").update(course_name=in_the_plan)
    register(SID, rows["CS902 M1"])
    reply = build(staff, item("CS901"), program_sections_only=own_programme_only)
    assert told(reply["swap_suggestions"]) == {"CS901": [] if stays else ["CS902 M1>M2"]}


def test_a_section_of_an_elective_under_its_own_code_is_not_offered(staff):
    """CS902 is the code that an elective has in the plan. Nothing says which course its M2 is,
    and as long as there is one, nobody can say that no change helps."""
    rows = term()
    ProgrammeRequirement.objects.filter(course_code="CS902").update(type="Program Elective")
    register(SID, rows["CS902 M1"])
    (found,) = build(staff, item("CS901"))["swap_suggestions"]
    assert (found["ways"], found["complete"]) == ([], False)
    rows["CS902 M2"].delete()
    (found,) = build(staff, item("CS901"))["swap_suggestions"]
    assert (found["ways"], found["complete"]) == ([], True)


def test_a_course_held_in_two_sections_stays(staff):
    rows = term(**{"CS902 ML1": "THU 08:00-09:15"})
    register(SID, rows["CS902 M1"], rows["CS902 ML1"])
    assert told(build(staff, item("CS901"))["swap_suggestions"]) == {"CS901": []}


def in_two(
    rows: dict[str, TermSection], *more: str, named: tuple[str, ...] = ("CS902 M1", "CS902 ML1")
) -> list[dict[str, Any]]:
    """The student is in CS902 M1 and its lab ML1, and in these. All of them as rows of the plan,
    which names ``named`` as the sections CS902 may use."""
    held = [rows["CS902 M1"], rows["CS902 ML1"]]
    register(SID, *held, *(rows[name] for name in more))
    return [
        item("CS902", *(rows[name] for name in named), must_take=True),
        *(item(name.split()[0], rows[name], must_take=True) for name in more),
    ]


#: What a plan may say of a course in two sections. The page names the first of them, and a course
#: that may take any section has none named.
BOTH, LECTURE, LAB, NONE = ("CS902 M1", "CS902 ML1"), ("CS902 M1",), ("CS902 ML1",), ()
NAMED = pytest.mark.parametrize("named", [BOTH, LECTURE, LAB, NONE])


@pytest.mark.parametrize(
    ("lab", "named"),
    [
        *(("THU 08:00-09:15", named) for named in (BOTH, LECTURE, LAB, NONE)),
        # Nobody knows when the lab is held, so nobody can say that nothing helps.
        *(("", named) for named in (BOTH, LECTURE, NONE)),
    ],
)
def test_nor_does_it_change_as_a_row_of_the_plan(staff, lab, named):
    rows = term(
        **{"CS902 ML1": lab, "CS902 M2": "", "CS901 M1": "SUN 08:00-09:15; THU 08:30-09:45"}
    )
    asked = *in_two(rows, named=named), item("CS901")
    (found,) = build(staff, *asked, mode="ignore")["swap_suggestions"]
    assert told([found]) == {"CS901": []}
    assert found["complete"] is bool(lab)


@NAMED
def test_nothing_is_put_on_top_of_a_lab_or_of_its_lecture(staff, named):
    """A build puts CS902 in one of its two sections. The student is in both."""
    lecture_and_lab = {"CS903 M2": "SUN 08:00-09:15", "CS903 M3": "THU 08:30-09:45"}
    rows = term(
        **{
            "CS902 ML1": "THU 08:00-09:15",
            "CS902 M2": "",
            "CS901 M1": SECTIONS["CS903 M1"],
            **lecture_and_lab,
        }
    )
    asked = *in_two(rows, "CS903 M1", named=named), item("CS901")

    def found() -> dict[str, list[str]]:
        option = build(staff, *asked, mode="ignore")["options"][0]
        assert option["scheduled"] == 2
        return told(option["swap_suggestions"])

    assert found() == {"CS901": []}
    add_section("CS903 M4", "WED 08:00-09:15", course_name="مقرر CS903")
    assert found() == {"CS901": ["CS903 M1>M4"]}


def test_of_a_course_in_two_sections_that_is_left_out_nothing_is_said(staff):
    """Its lab alone would fit beside CS901, once CS903 has changed. That is half of the course."""
    rows = term(**{"CS902 ML1": "THU 08:00-09:15", "CS903 M1": "SUN 08:00-09:15; THU 08:00-09:15"})
    two, other = in_two(rows, "CS903 M1")
    reply = build(staff, {**two, "must_take": False}, other, item("CS901"), mode="ignore")
    assert {m["course_code"] for m in reply["options"][0]["mappings"]} == {"CS903"}
    (found,) = reply["options"][0]["swap_suggestions"]
    assert told([found]) == {"CS901": ["CS903 M1>M2"]}
    assert [way["also"] for way in found["ways"]] == [[]]


def test_nor_does_it_go_back_where_the_build_gave_it_a_section_of_its_own(staff):
    """Its lecture meets CS903 and its lab CS904, so the build puts it in M3, in the way of CS901.
    With CS903 changed it could go back to the lecture, and would lack the lab."""
    rows = term(
        **{
            "CS902 ML1": "THU 08:00-09:15",
            "CS902 M2": "THU 08:15-09:00",
            "CS902 M3": "MON 08:00-09:15",
            "CS903 M1": SECTIONS["CS901 M1"],
            "CS904 M1": "THU 08:30-09:45",
            "CS901 M1": "MON 08:30-09:45",
        }
    )
    _two, *others = in_two(rows, "CS903 M1", "CS904 M1")
    anywhere = item("CS902", must_take=True)
    (option, *_more) = build(staff, *others, anywhere, item("CS901"), mode="ignore")["options"]
    assert {m["course_code"]: m["section"] for m in option["mappings"]}["CS902"] == "M3"
    assert told(option["swap_suggestions"]) == {"CS901": []}


@NAMED
def test_the_others_are_placed_around_a_course_in_two_sections(staff, named):
    """CS903 meets its lecture and CS904 its lab. It gives way to neither."""
    rows = term(
        **{
            "CS902 ML1": "THU 08:00-09:15",
            "CS902 M2": "",
            "CS903 M1": SECTIONS["CS901 M1"],
            "CS904 M1": "THU 08:30-09:45",
            "CS904 M2": "MON 11:00-12:15",
        }
    )
    two, *others = in_two(rows, "CS903 M1", "CS904 M1", named=named)
    reply = build(staff, *others, two, mode="ignore")
    assert reply["options"] == []
    assert told(reply["swap_suggestions"]) == {"CS903+CS904": ["CS903 M1>M2, CS904 M1>M2"]}


@pytest.mark.parametrize("own_programme_only", [True, False])
def test_a_section_of_another_course_with_the_same_code_is_no_other_section(
    staff, own_programme_only
):
    rows = term(**{"CS902 M3": "WED 08:00-09:15"})
    register(SID, rows["CS902 M1"])
    ProgrammeRequirement.objects.create(
        program=OTHER, course_code="CS902", course_name="ANOTHER COURSE", programme_term=3
    )
    TermSection.objects.filter(pk=rows["CS902 M2"].pk).update(course_name="مقرر آخر")
    TermSection.objects.filter(pk=rows["CS902 M3"].pk).update(course_name=" مقرر  CS902 ")
    reply = build(staff, item("CS901"), program_sections_only=own_programme_only)
    assert told(reply["swap_suggestions"]) == {"CS901": ["CS902 M1>M3"]}


def test_the_sections_the_adviser_fixed_for_a_new_course_hold(staff):
    # M2 of CS901 would fit as the week is. The adviser wants M1.
    rows = term(**{"CS901 M2": "THU 08:00-09:15"})
    register(SID, rows["CS902 M1"])
    reply = build(staff, item("CS901", rows["CS901 M1"]))
    (way,) = reply["swap_suggestions"][0]["ways"]
    assert [place["section"] for place in way["places"]] == ["M1"]


# ---------------------------------------------------------------------------
# Courses that have to be in the timetable together
# ---------------------------------------------------------------------------


def test_required_courses_are_let_in_together(staff):
    rows = term(**{"CS904 M1": "MON 08:30-09:45", "CS902 M3": "WED 10:00-11:15"})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    asked = [item(code, must_take=True) for code in ("CS901", "CS904")]
    # M2 of CS902 would do for CS901 alone. With CS904 beside it only M3 does.
    reply = build(staff, *asked, item("CS905"))
    assert reply["options"] == []
    assert told(reply["swap_suggestions"]) == {"CS901+CS904": ["CS902 M1>M3"]}


def test_a_required_course_that_waits_for_another_leaves_nothing_to_suggest(staff):
    rows = term()
    register(SID, rows["CS902 M1"])
    waiting = item("CS903", must_take=True, status="Blocked", missing_prerequisites=["CS800"])
    reply = build(staff, item("CS901", must_take=True), waiting)
    assert reply["options"] == [] and reply["swap_suggestions"] == []


# ---------------------------------------------------------------------------
# With the registered courses as rows of the plan
# ---------------------------------------------------------------------------


def test_a_registered_row_that_only_stays_is_asked_to_change(staff):
    rows = term()
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    held = [item(name.split()[0], rows[name], must_take=True) for name in ("CS902 M1", "CS903 M1")]
    reply = build(staff, *held, item("CS901"), mode="ignore")
    assert told(reply["swap_suggestions"]) == {"CS901": ["CS902 M1>M2"]}
    # Allowed to take any section, it needs no suggestion: the build moves it.
    reply = build(staff, item("CS902", must_take=True), held[1], item("CS901"), mode="ignore")
    assert reply["options"][0]["scheduled"] == 3 and reply["swap_suggestions"] == []


def test_a_registered_row_in_a_section_of_another_programme_may_leave_it(staff):
    rows = term({name: times for name, times in SECTIONS.items() if name != "CS902 M1"})
    theirs = add_section("CS902 M1", SECTIONS["CS902 M1"], programmes=(OTHER,))
    register(SID, theirs)
    reply = build(staff, item("CS902", theirs, must_take=True), item("CS901"), mode="ignore")
    assert told(reply["swap_suggestions"]) == {"CS901": ["CS902 M1>M2"]}
    # And nobody is sent there: CS901 M9 is of that programme only.
    add_section("CS901 M9", "THU 08:00-09:15", programmes=(OTHER,))
    reply = build(staff, item("CS902", theirs, must_take=True), item("CS901"), mode="ignore")
    del reply["graduation_projection_token"]  # Its signature can have any letters in it.
    assert "M9" not in json.dumps(reply)
    assert rows


def test_a_registered_row_that_may_go_anywhere_is_still_registered(staff):
    """It cannot stay beside CS903, which only the student could move. What the reply says of it
    is where it comes from, not that it is new."""
    rows = term(**{"CS902 M1": SECTIONS["CS903 M1"], "CS902 M2": SECTIONS["CS903 M1"]})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    held = [item("CS903", rows["CS903 M1"], must_take=True), item("CS902", must_take=True)]
    (found,) = build(staff, *held, mode="ignore")["swap_suggestions"]
    assert found["course_codes"] == ["CS902"]
    # One change is enough: CS902 stays in M1, though M2 meets at the same time.
    assert told([found]) == {"CS902": ["CS903 M1>M2"]}
    assert found["ways"][0]["places"] == []


def test_a_registered_row_the_adviser_put_elsewhere_is_not_offered_its_old_section(staff):
    # In M3, by the adviser, CS902 meets CS903. Its own M1 would not, but M3 is what was asked.
    rows = term(**{"CS902 M3": SECTIONS["CS903 M1"]})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    held = [
        item("CS903", rows["CS903 M1"], must_take=True),
        item("CS902", rows["CS902 M3"], must_take=True),
    ]
    (found,) = build(staff, *held, mode="ignore")["swap_suggestions"]
    assert told([found]) == {"CS902": ["CS903 M1>M2"]}
    assert [place["section"] for place in found["ways"][0]["places"]] == ["M3"]


def test_a_registered_row_the_adviser_put_elsewhere_stays_there(staff):
    # In M3, by the adviser, it is in the way of CS901. In M2 it would not be.
    rows = term(**{"CS902 M3": "SUN 09:00-10:15"})
    register(SID, rows["CS902 M1"])
    moved = item("CS902", rows["CS902 M3"], must_take=True)
    reply = build(staff, moved, item("CS901"), mode="ignore")
    assert told(reply["swap_suggestions"]) == {"CS901": []}


def test_registered_courses_that_clash_with_each_other_are_taken_apart(staff):
    # The student is registered in both. No timetable can have them as they are.
    rows = term(**{"CS903 M1": SECTIONS["CS902 M1"]})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    held = [item(name.split()[0], rows[name], must_take=True) for name in ("CS902 M1", "CS903 M1")]
    reply = build(staff, *held, mode="ignore")
    assert reply["options"] == []
    assert told(reply["swap_suggestions"]) == {"CS903": ["CS903 M1>M2", "CS902 M1>M2"]}


# ---------------------------------------------------------------------------
# Courses asked about by themselves, beside the week a student holds
# ---------------------------------------------------------------------------


def beside_the_week(*codes: str) -> dict[str, dict[str, Any]]:
    """What the advisor chat is given."""
    kept = get_student_term_baseline(str(SID), YEAR, TERM, snapshot=Snapshot.EFFECTIVE)
    held = sorted({row["course_key"] for row in kept})
    return planner_swaps.for_courses(
        _catalog_for_courses(YEAR, TERM, list(codes), "M", OWN),
        kept=kept,
        open_to_held=_catalog_for_courses(YEAR, TERM, held, "M", OWN),
        program=OWN,
    )


def answers(found: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    return told([{"course_codes": [code], "ways": one["ways"]} for code, one in found.items()])


def test_each_course_is_answered_for_by_itself():
    # Together CS901 and CS904 would need more than CS902 to change. Nobody asked for both.
    rows = term(
        **{
            "CS904 M1": SECTIONS["CS901 M1"],
            "CS905 M1": "THU 08:00-09:15",  # Fits as the week is.
            "CS906 M1": "",  # Its times are not known.
        }
    )
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    found = beside_the_week("CS901", "CS904", "CS905", "CS906", "CS999")
    assert answers(found) == {"CS901": ["CS902 M1>M2"], "CS904": ["CS902 M1>M2"]}
    assert all(set(one) == {"complete", "ways"} and one["complete"] for one in found.values())


def test_where_the_times_of_one_section_are_unknown_nobody_can_say_that_nothing_helps():
    rows = term(**{"CS902 M2": SECTIONS["CS901 M1"], "CS901 M2": ""})
    register(SID, rows["CS902 M1"])
    assert beside_the_week("CS901") == {"CS901": {"complete": False, "ways": []}}


def test_a_course_the_student_is_in_is_asked_about_for_its_other_sections():
    # M2 of CS902 takes the hours of CS903, which has another section. It takes some of those
    # of M1 as well, and those would be free.
    rows = term(**{"CS902 M2": f"SUN 09:00-10:15; {SECTIONS['CS903 M1']}"})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    assert answers(beside_the_week("CS902", "CS903")) == {"CS902": ["CS902 M1>M2, CS903 M1>M2"]}


def test_where_it_is_now_counts_in_the_week_before_the_change():
    rows = term(**{"CS902 M2": SECTIONS["CS903 M1"]})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    (way,) = beside_the_week("CS902")["CS902"]["ways"]
    assert (way["now"]["days_on_campus"], way["after"]["days_on_campus"]) == (2, 2)


def test_a_timetable_without_a_registered_course_is_the_week_it_speaks_of(staff):
    """CS902 is one of the student's, on two days, and the adviser put CS901 in its place. What
    the reply compares with is the timetable on the page."""
    rows = term(
        **{"CS902 M1": "SUN 08:30-09:45; THU 08:00-09:15", "CS902 M2": SECTIONS["CS903 M1"]}
    )
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    asked = item("CS901", must_take=True), item("CS903", rows["CS903 M1"], must_take=True)
    (option, *_more) = build(staff, *asked, item("CS902"), mode="ignore")["options"]
    (found,) = option["swap_suggestions"]
    assert told([found]) == {"CS902": ["CS902 M1>M2, CS903 M1>M2"]}
    (way,) = found["ways"]
    assert (way["now"]["days_on_campus"], way["after"]["days_on_campus"]) == (2, 3)


def test_a_course_that_takes_long_to_look_through_leaves_the_others_their_time(monkeypatch):
    monkeypatch.setattr(planner_swaps, "STEPS_OF_ONE", 10)
    rows = term(
        **{f"CS901 M{n}": SECTIONS["CS901 M1"] + f"; THU {n}:00-{n}:50" for n in range(10, 22)}
    )
    rows |= {"CS904 M1": add_section("CS904 M1", SECTIONS["CS901 M1"], course_name="مقرر CS904")}
    register(SID, rows["CS902 M1"])
    found = beside_the_week("CS901", "CS904")
    assert {code: one["complete"] for code, one in found.items()} == {"CS901": False, "CS904": True}
    assert answers(found)["CS904"] == ["CS902 M1>M2"]


def test_a_project_the_student_is_in_has_no_other_section_to_ask_about():
    rows = term(**{"CS902 M2": SECTIONS["CS903 M1"]})
    TermSection.objects.filter(course_key="CS902").update(course_name="مشروع التخرج (1)")
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    assert beside_the_week("CS902") == {}


# ---------------------------------------------------------------------------
# The promise
# ---------------------------------------------------------------------------


def test_once_the_change_is_made_the_build_places_the_course(staff):
    rows = term(**{"CS902 M3": "TUE 08:30-09:45", "CS903 M2": "SUN 09:00-10:15"})
    register(SID, rows["CS902 M1"], rows["CS903 M1"])
    (found,) = build(staff, item("CS901"), max_credits=9)["swap_suggestions"]
    assert found["ways"]
    for way in found["ways"]:
        sections = {
            "CS902": rows["CS902 M1"],
            "CS903": rows["CS903 M1"],
            **{
                c["course_code"]: TermSection.objects.get(pk=c["term_section_id"])
                for c in way["changes"]
            },
        }
        held = [item(code, section, must_take=True) for code, section in sections.items()]
        reply = build(staff, *held, item("CS901"), mode="ignore", max_credits=9)
        placed = {m["course_code"]: m["section"] for m in reply["options"][0]["mappings"]}
        assert placed == {"CS901": "M1", **{code: s.section for code, s in sections.items()}}
