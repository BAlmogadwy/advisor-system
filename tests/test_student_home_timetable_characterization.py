"""What the student home screen derives from a student's term timetable, recorded.

Characterization tests: the facts stay as they are recorded here, whatever reads
the timetable or draws it. Only ``_observe`` knows where the page keeps them.

The four main shapes -- expected only, registered only, both, and the weeks in
which one term is running while the next is planned -- record the whole observable
result: the panels (which snapshot, which term, every meeting, the unscheduled
sections), the two difference lists, the recommendation split, and the rows the
academic-summary cards are given, in English and in Arabic, because the Arabic
course-name swap happens in the middle of this path. The other shapes assert only
the facts that shape changes: a staff WORKING mapping over the imported plan, an
opposite-cohort and an other-branch (YM/YF) section, a student with no recorded
cohort, a term that is over, and a failed read of the planned term, of the running
one, or of both.
"""

from __future__ import annotations

import logging

import pytest
from django.test import Client
from django.urls import reverse

from core.models import (
    Course,
    ProgrammeRequirement,
    Student,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
)
from core.services import student_otp, student_sections
from core.services.academic_settings import save_defaults
from core.services.rbac import ensure_role_groups
from core.services.timetable_snapshots import Snapshot
from tests.section_terms import in_term

SID = 4980101
PROG = "CHR"
YEAR = "1448"
TERM = "1"
#: The term that is still running while 1448/1 is planned, and one that is over.
BEFORE = ("1447", "2")
LONG_AGO = ("1447", "1")
PLAN = "registration_plan_1448_t1"
REGISTRAR = "scraper_timetable"

# The recommender is replaced by this fixed answer, so the split of it into
# "recommended", "already registered" and "already planned" is what is observed.
RECOMMENDED = ["SA101", "SB201", "SC201", "SD301", "SE401"]

AR_SA101 = "مقدمة في البرمجة"


@pytest.fixture
def world(db):
    """Five courses and the sections the scenarios link the student to."""
    ensure_role_groups()
    Student.objects.update_or_create(
        student_id=SID,
        defaults={"name": "Characterized", "program": PROG, "section": "M", "gpa": 3.5},
    )
    names = {
        "SA101": "INTRO TO PROGRAMMING",
        "SB201": "DATA STRUCTURES",
        "SC201": "DISCRETE MATHEMATICS",
        "SD301": "SOFTWARE PROJECT",
        "SE401": "COMPILERS",
    }
    for code, name in names.items():
        Course.objects.update_or_create(
            course_code=code, defaults={"description": name, "credit_hours": 3}
        )
    for code in ("SA101", "SB201", "SC201", "SD301"):
        ProgrammeRequirement.objects.update_or_create(
            program=PROG,
            course_code=code,
            defaults={"programme_term": 1, "credit_hours": 3, "type": "Mandatory"},
        )

    def section(code, label, meetings, course_name=None):
        made = TermSection.objects.create(
            academic_year=YEAR,
            term=TERM,
            source_tag="other",
            course_name=course_name if course_name is not None else names[code],
            course_code=code[:2],
            course_number=code[2:],
            course_key=code,
            section=label,
        )
        for day, start, end, room in meetings:
            TermSectionMeeting.objects.create(
                term_section=made,
                day=day,
                start_time=start,
                end_time=end,
                room=room,
                instructor="Staff",
            )
        return made

    sections = {
        "SA101-M1": section(
            "SA101",
            "M1",
            [("TUE", "09:00", "10:15", "A1"), ("SUN", "09:00", "10:15", "A1")],
        ),
        "SB201-M1": section("SB201", "M1", [("MON", "11:00", "12:15", "B2")]),
        "SC201-M1": section("SC201", "M1", [("WED", "13:00", "14:15", "C3")]),
        # A section the registrar lists with no meeting times at all.
        "SD301-M2": section("SD301", "M2", []),
        # Another cohort's section of a course the student also takes.
        "SA101-F1": section("SA101", "F1", [("SUN", "08:00", "09:15", "F9")]),
        # The other branch: never shown to anyone, whatever their cohort.
        "SB201-YM1": section("SB201", "YM1", [("MON", "08:00", "09:15", "Y9")]),
    }
    # Not linked to the student: the authoritative Arabic name the census finds
    # for SA101. SB201..SE401 have none, so they keep their stored names in Arabic.
    section("SA101", "M9", [("THU", "08:00", "09:15", "Z9")], course_name=AR_SA101)
    return sections


def _link(world, key, source, year=YEAR, term=TERM):
    section = world[key] if (year, term) == (YEAR, TERM) else in_term(world[key], year, term)
    StudentTermSection.objects.create(
        student_id=SID, academic_year=year, term=term, term_section=section, source=source
    )


def _home(monkeypatch, language, running=(YEAR, TERM)):
    """GET the home screen; return the response and the cards' recorded inputs."""
    save_defaults(int(YEAR), int(TERM), int(running[0]), int(running[1]))
    monkeypatch.setattr(
        "core.student_auth_views.recommended_codes",
        lambda student_id, year, term: list(RECOMMENDED),
    )
    from core.services.student_home_cards import build_student_home_cards as real_cards

    card_calls: list[dict] = []

    def recording_cards(**kwargs):
        card_calls.append(kwargs)
        return real_cards(**kwargs)

    monkeypatch.setattr("core.student_auth_views.build_student_home_cards", recording_cards)

    client = Client()
    client.force_login(student_otp.provision_student_user(SID))
    response = client.get(
        reverse("student_home"), headers={"accept-language": language}, SERVER_NAME="testserver"
    )
    assert response.status_code == 200, response.status_code
    return response, card_calls


def _observe(response, card_calls) -> dict:
    """Everything the screen derived from the timetable rows, as plain data."""
    ctx = response.context
    assert len(card_calls) == 1, card_calls
    call = card_calls[0]
    # What a card is called follows from where it stands: the running term's is a registration.
    for panel in ctx["timetable_panels"]:
        assert panel["kind"] == panel["place"].replace("current", "registered")
    return {
        "two_terms": ctx["two_terms"],
        "panels": [
            {
                "place": panel["place"],
                "term": (panel["academic_year"], panel["term"]),
                "days": list(dict.fromkeys(m["day"] for m in panel["week"]["classes"])),
                "meetings": [
                    (
                        m["code"],
                        m["name"],
                        m["section"],
                        m["day"],
                        m["start"],
                        m["end"],
                        m["room"],
                        m["teacher"],
                    )
                    for m in panel["week"]["classes"]
                ],
                "unscheduled": [
                    (row["course_code"], row["course_name"], row["section"], row["source"])
                    for row in panel["unscheduled"]
                ],
            }
            for panel in ctx["timetable_panels"]
        ],
        "has_registered": ctx["has_registered_timetable"],
        "has_expected": ctx["has_expected_timetable"],
        "expected_not_registered": list(ctx["expected_not_registered"]),
        "registered_not_expected": list(ctx["registered_not_expected"]),
        "recommendations": [
            (rec["code"], rec["name"], rec["credits"]) for rec in ctx["recommendations"]
        ],
        "already_current": list(ctx["recommendations_already_current"]),
        "already_expected": list(ctx["recommendations_already_expected"]),
        "cards_term": (str(call["academic_year"]), str(call["term"]), call["prefer_arabic_names"]),
        "cards_rows": [
            (row["course_code"], row["course_name"], row["section"], row["source"])
            for row in call["current_term_rows"]
        ],
    }


def _name(code: str, language: str) -> str:
    """The course name each language shows: only SA101 has an Arabic section name."""
    stored = {
        "SA101": "INTRO TO PROGRAMMING",
        "SB201": "DATA STRUCTURES",
        "SC201": "DISCRETE MATHEMATICS",
        "SD301": "SOFTWARE PROJECT",
        "SE401": "COMPILERS",
    }[code]
    return AR_SA101 if (language == "ar" and code == "SA101") else stored


def _shown(code: str, language: str) -> str:
    """The same in the week, where a name that is stored in capitals is written as words."""
    readable = {
        "SA101": "Intro to Programming",
        "SB201": "Data Structures",
        "SC201": "Discrete Mathematics",
        "SD301": "Software Project",
    }[code]
    return AR_SA101 if (language == "ar" and code == "SA101") else readable


def _sa101_meetings(language):
    return [
        ("SA101", _shown("SA101", language), "M1", "SUN", "09:00", "10:15", "A1", "Staff"),
        ("SA101", _shown("SA101", language), "M1", "TUE", "09:00", "10:15", "A1", "Staff"),
    ]


LANGUAGES = pytest.mark.parametrize("language", ["en", "ar"])


@LANGUAGES
def test_expected_only(world, monkeypatch, language):
    _link(world, "SA101-M1", PLAN)
    _link(world, "SB201-M1", PLAN)
    _link(world, "SD301-M2", PLAN)

    observed = _observe(*_home(monkeypatch, language))

    assert observed == {
        "two_terms": False,
        "panels": [
            {
                "place": "expected",
                "term": (YEAR, TERM),
                "days": ["SUN", "MON", "TUE"],
                "meetings": [
                    _sa101_meetings(language)[0],
                    (
                        "SB201",
                        _shown("SB201", language),
                        "M1",
                        "MON",
                        "11:00",
                        "12:15",
                        "B2",
                        "Staff",
                    ),
                    _sa101_meetings(language)[1],
                ],
                "unscheduled": [("SD301", _name("SD301", language), "M2", PLAN)],
            }
        ],
        "has_registered": False,
        "has_expected": True,
        # Only meaningful when BOTH snapshots exist.
        "expected_not_registered": [],
        "registered_not_expected": [],
        "recommendations": [
            ("SC201", _name("SC201", language), 3),
            ("SE401", _name("SE401", language), 3),
        ],
        "already_current": [],
        "already_expected": ["SA101", "SB201", "SD301"],
        "cards_term": (YEAR, TERM, language == "ar"),
        # A forecast never reaches the academic-summary cards.
        "cards_rows": [],
    }


@LANGUAGES
def test_registered_only(world, monkeypatch, language):
    _link(world, "SA101-M1", REGISTRAR)
    _link(world, "SC201-M1", REGISTRAR)

    observed = _observe(*_home(monkeypatch, language))

    assert observed == {
        "two_terms": False,
        "panels": [
            {
                "place": "registered",
                "term": (YEAR, TERM),
                "days": ["SUN", "TUE", "WED"],
                "meetings": [
                    _sa101_meetings(language)[0],
                    _sa101_meetings(language)[1],
                    (
                        "SC201",
                        _shown("SC201", language),
                        "M1",
                        "WED",
                        "13:00",
                        "14:15",
                        "C3",
                        "Staff",
                    ),
                ],
                "unscheduled": [],
            }
        ],
        "has_registered": True,
        "has_expected": False,
        "expected_not_registered": [],
        "registered_not_expected": [],
        "recommendations": [
            ("SB201", _name("SB201", language), 3),
            ("SD301", _name("SD301", language), 3),
            ("SE401", _name("SE401", language), 3),
        ],
        "already_current": ["SA101", "SC201"],
        "already_expected": [],
        "cards_term": (YEAR, TERM, language == "ar"),
        "cards_rows": [
            ("SA101", _name("SA101", language), "M1", REGISTRAR),
            ("SA101", _name("SA101", language), "M1", REGISTRAR),
            ("SC201", _name("SC201", language), "M1", REGISTRAR),
        ],
    }


@LANGUAGES
def test_both_snapshots_with_differences(world, monkeypatch, language):
    _link(world, "SA101-M1", PLAN)
    _link(world, "SB201-M1", PLAN)
    _link(world, "SB201-M1", REGISTRAR)
    _link(world, "SC201-M1", REGISTRAR)

    observed = _observe(*_home(monkeypatch, language))

    sb201 = (
        "SB201",
        _shown("SB201", language),
        "M1",
        "MON",
        "11:00",
        "12:15",
        "B2",
        "Staff",
    )
    assert observed == {
        "two_terms": False,
        "panels": [
            {
                "place": "registered",
                "term": (YEAR, TERM),
                "days": ["MON", "WED"],
                "meetings": [
                    sb201,
                    (
                        "SC201",
                        _shown("SC201", language),
                        "M1",
                        "WED",
                        "13:00",
                        "14:15",
                        "C3",
                        "Staff",
                    ),
                ],
                "unscheduled": [],
            },
            {
                "place": "expected",
                "term": (YEAR, TERM),
                "days": ["SUN", "MON", "TUE"],
                "meetings": [
                    _sa101_meetings(language)[0],
                    sb201,
                    _sa101_meetings(language)[1],
                ],
                "unscheduled": [],
            },
        ],
        "has_registered": True,
        "has_expected": True,
        "expected_not_registered": ["SA101"],
        "registered_not_expected": ["SC201"],
        "recommendations": [
            ("SD301", _name("SD301", language), 3),
            ("SE401", _name("SE401", language), 3),
        ],
        "already_current": ["SB201", "SC201"],
        "already_expected": ["SA101", "SB201"],
        "cards_term": (YEAR, TERM, language == "ar"),
        "cards_rows": [
            ("SB201", _name("SB201", language), "M1", REGISTRAR),
            ("SC201", _name("SC201", language), "M1", REGISTRAR),
        ],
    }


@LANGUAGES
def test_a_staff_working_mapping_masks_the_imported_plan(world, monkeypatch, language):
    _link(world, "SA101-M1", PLAN)
    _link(world, "SB201-M1", "planner")

    observed = _observe(*_home(monkeypatch, language))

    assert observed["panels"] == [
        {
            "place": "expected",
            "term": (YEAR, TERM),
            "days": ["MON"],
            "meetings": [
                (
                    "SB201",
                    _shown("SB201", language),
                    "M1",
                    "MON",
                    "11:00",
                    "12:15",
                    "B2",
                    "Staff",
                )
            ],
            "unscheduled": [],
        }
    ]
    assert observed["has_registered"] is False
    assert observed["has_expected"] is True
    assert observed["already_expected"] == ["SB201"]
    # The superseded import no longer counts as planned, so it is recommended again.
    assert observed["recommendations"] == [
        ("SA101", _name("SA101", language), 3),
        ("SC201", _name("SC201", language), 3),
        ("SD301", _name("SD301", language), 3),
        ("SE401", _name("SE401", language), 3),
    ]
    assert observed["cards_rows"] == []


@LANGUAGES
def test_other_cohort_and_other_branch_sections_are_never_shown(world, monkeypatch, language):
    """The cohort rule is applied twice: by the reader, then again by the screen.

    The screen's copy removes exactly what the reader already removed, so through
    this page it is unobservable. Its own rule is pinned on the pure function.
    """
    _link(world, "SA101-M1", PLAN)
    _link(world, "SA101-F1", PLAN)
    _link(world, "SB201-YM1", PLAN)
    _link(world, "SA101-F1", REGISTRAR)

    observed = _observe(*_home(monkeypatch, language))

    assert observed["panels"] == [
        {
            "place": "expected",
            "term": (YEAR, TERM),
            "days": ["SUN", "TUE"],
            "meetings": _sa101_meetings(language),
            "unscheduled": [],
        }
    ]
    # The F1 registrar row is another cohort's: it is not this student's registration.
    assert observed["has_registered"] is False
    assert observed["cards_rows"] == []
    assert observed["already_expected"] == ["SA101"]
    assert observed["expected_not_registered"] == []


@LANGUAGES
def test_a_student_with_no_recorded_cohort_sees_both_cohorts_but_not_the_other_branch(
    world, monkeypatch, language
):
    Student.objects.filter(student_id=SID).update(section="")
    _link(world, "SA101-M1", PLAN)
    _link(world, "SA101-F1", PLAN)
    _link(world, "SB201-YM1", PLAN)

    observed = _observe(*_home(monkeypatch, language))

    assert observed["panels"] == [
        {
            "place": "expected",
            "term": (YEAR, TERM),
            "days": ["SUN", "TUE"],
            "meetings": [
                (
                    "SA101",
                    _shown("SA101", language),
                    "F1",
                    "SUN",
                    "08:00",
                    "09:15",
                    "F9",
                    "Staff",
                ),
                _sa101_meetings(language)[0],
                _sa101_meetings(language)[1],
            ],
            "unscheduled": [],
        }
    ]
    assert observed["already_expected"] == ["SA101"]


@LANGUAGES
def test_while_the_next_term_is_planned_the_running_one_stays_on_the_page(
    world, monkeypatch, language
):
    """The student sits in the classes and exams of 1447/2 and chooses courses for 1448/1."""
    _link(world, "SA101-M1", REGISTRAR, *BEFORE)
    # What the department once planned for the running term is over: the registration is there.
    _link(world, "SC201-M1", PLAN, *BEFORE)
    _link(world, "SB201-M1", PLAN)

    observed = _observe(*_home(monkeypatch, language, running=BEFORE))

    assert observed == {
        "two_terms": True,
        "panels": [
            {
                "place": "current",
                "term": BEFORE,
                "days": ["SUN", "TUE"],
                "meetings": _sa101_meetings(language),
                "unscheduled": [],
            },
            {
                "place": "expected",
                "term": (YEAR, TERM),
                "days": ["MON"],
                "meetings": [
                    (
                        "SB201",
                        _shown("SB201", language),
                        "M1",
                        "MON",
                        "11:00",
                        "12:15",
                        "B2",
                        "Staff",
                    )
                ],
                "unscheduled": [],
            },
        ],
        # Registered, planned, different from the plan, suggested: all of the term being planned.
        "has_registered": False,
        "has_expected": True,
        "expected_not_registered": [],
        "registered_not_expected": [],
        "recommendations": [
            ("SA101", _name("SA101", language), 3),
            ("SC201", _name("SC201", language), 3),
            ("SD301", _name("SD301", language), 3),
            ("SE401", _name("SE401", language), 3),
        ],
        "already_current": [],
        "already_expected": ["SB201"],
        # The summary cards say what the student carries now: the running term.
        "cards_term": (*BEFORE, language == "ar"),
        "cards_rows": [
            ("SA101", _name("SA101", language), "M1", REGISTRAR),
            ("SA101", _name("SA101", language), "M1", REGISTRAR),
        ],
    }


def test_a_registration_for_the_next_term_takes_nothing_from_the_running_one(world, monkeypatch):
    """The first registration of 1448/1 arrives while 1447/2 is still running."""
    _link(world, "SA101-M1", REGISTRAR, *BEFORE)
    _link(world, "SB201-M1", REGISTRAR)
    _link(world, "SC201-M1", PLAN)

    observed = _observe(*_home(monkeypatch, "en", running=BEFORE))

    assert [(p["place"], p["term"], {m[0] for m in p["meetings"]}) for p in observed["panels"]] == [
        ("current", BEFORE, {"SA101"}),
        ("registered", (YEAR, TERM), {"SB201"}),
        ("expected", (YEAR, TERM), {"SC201"}),
    ]
    assert observed["already_current"] == ["SB201"]
    assert observed["expected_not_registered"] == ["SC201"]
    assert [row[0] for row in observed["cards_rows"]] == ["SA101", "SA101"]


def test_the_running_term_follows_the_cohort_rule_too(world, monkeypatch):
    _link(world, "SA101-M1", REGISTRAR, *BEFORE)
    _link(world, "SA101-F1", REGISTRAR, *BEFORE)
    _link(world, "SB201-YM1", REGISTRAR, *BEFORE)

    observed = _observe(*_home(monkeypatch, "en", running=BEFORE))

    assert [p["term"] for p in observed["panels"]] == [BEFORE]
    assert [m[2] for m in observed["panels"][0]["meetings"]] == ["M1", "M1"]


@pytest.mark.parametrize("running", [(YEAR, TERM), BEFORE])
def test_a_term_that_is_over_is_not_shown(world, monkeypatch, running):
    """Not even when it is the only one with a registration on file."""
    _link(world, "SA101-M1", REGISTRAR, *LONG_AGO)
    _link(world, "SB201-M1", PLAN, *LONG_AGO)

    observed = _observe(*_home(monkeypatch, "en", running=running))

    assert observed["panels"] == []
    assert observed["cards_rows"] == []


@pytest.fixture
def failing_term_read(monkeypatch):
    """Make every ``Snapshot.ANY`` timetable read raise, as a database error would.

    Patched where ``get_student_term_baseline`` looks it up at call time, so the
    failure reaches the read whichever module the caller imported it into.
    """
    real = student_sections.select_snapshot_rows

    def failing(rows, snapshot):
        if snapshot is Snapshot.ANY:
            raise RuntimeError("timetable store unavailable")
        return real(rows, snapshot)

    monkeypatch.setattr(student_sections, "select_snapshot_rows", failing)


def test_a_failed_read_of_the_planned_term_degrades_to_no_timetable(
    world, monkeypatch, failing_term_read, caplog
):
    _link(world, "SA101-M1", PLAN)
    _link(world, "SB201-M1", REGISTRAR)

    with caplog.at_level(logging.ERROR, logger="core.student_auth_views"):
        observed = _observe(*_home(monkeypatch, "en"))

    assert observed["panels"] == []
    assert observed["has_registered"] is False
    assert observed["has_expected"] is False
    assert observed["cards_rows"] == []
    messages = [record.getMessage() for record in caplog.records]
    assert f"student timetable load failed for {SID}" in messages
    assert not any("running timetable" in message for message in messages)


def test_failed_reads_of_both_open_terms_draw_nothing(
    world, monkeypatch, failing_term_read, caplog
):
    _link(world, "SA101-M1", REGISTRAR, *BEFORE)
    _link(world, "SB201-M1", REGISTRAR)

    with caplog.at_level(logging.ERROR, logger="core.student_auth_views"):
        observed = _observe(*_home(monkeypatch, "en", running=BEFORE))

    assert observed["panels"] == []
    assert observed["cards_rows"] == []
    messages = [record.getMessage() for record in caplog.records]
    assert f"student timetable load failed for {SID}" in messages
    assert f"student running timetable load failed for {SID}" in messages


@pytest.mark.parametrize(
    ("broken", "said", "drawn"),
    [
        ("SA101", "student running timetable load failed", ["registered"]),
        ("SB201", "student timetable load failed", ["current"]),
    ],
)
def test_a_failed_read_of_one_open_term_leaves_the_other_on_the_page(
    world, monkeypatch, caplog, broken, said, drawn
):
    _link(world, "SA101-M1", REGISTRAR, *BEFORE)
    _link(world, "SB201-M1", REGISTRAR)
    real = student_sections.select_snapshot_rows

    def failing(rows, snapshot):
        if snapshot is Snapshot.ANY and any(row["course_code"] == broken for row in rows):
            raise RuntimeError("timetable store unavailable")
        return real(rows, snapshot)

    monkeypatch.setattr(student_sections, "select_snapshot_rows", failing)

    with caplog.at_level(logging.ERROR, logger="core.student_auth_views"):
        observed = _observe(*_home(monkeypatch, "en", running=BEFORE))

    assert [panel["place"] for panel in observed["panels"]] == drawn
    assert [r.getMessage() for r in caplog.records if "timetable load" in r.getMessage()] == [
        f"{said} for {SID}"
    ]
