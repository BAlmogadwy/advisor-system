"""The English access incident fixture: ``bench_english_fixture`` (docs/ENGLISH-ACCESS-DOR.md).

The command copies a scenario INSIDE a database copy and shapes the copy into production
scenario 63's incident: ENG102 2 x 50 both PM, STAT103 2 x 50 with one teacher at MON/WED
16:00-17:15 and 14:45-16:00. With ``--rename ENG101`` every ENG102 value of the copy becomes
ENG101. These tests pin: the refusal of the repository's database (bench_timetable's own),
the incident shape and its measure (V = 27 for both English codes, identical numbers), that
the rename leaves no ENG102 value behind and changes nothing else, that the source scenario
is never changed, and that the command is safe to re-run. Each test names what it pins.

The source board is local scenario 666's shape for the two courses: ENG102 4 x 25 (S1, S3,
S4 PM; S2 AM), STAT103 2 x 50 (S1 MON/WED 16:00-17:15, S2 SUN/TUE 10:50-12:05), 77 students
who need both, 4 who need only ENG102, 8 only STAT103, and MATH243, which the shape and the
rename must leave alone.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.core.management import call_command
from django.core.management.base import CommandError

from core.management.commands import bench_english_fixture as fixture
from core.management.commands import bench_timetable
from core.models import (
    Course,
    DeliveryBoard,
    ScenarioSectionBudget,
    ScenarioStudentCourseRequest,
    ScenarioStudentMap,
    SectionInstructor,
    SectionPlacement,
    TermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services.timetable_demand import load_scenario_course_demands
from core.services.timetable_english_access import EnglishDemand, english_access_report
from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

ENG = "ENG102::ENGLISH_LANGUAGE_SKILLS_II"
ENG101 = "ENG101::ENGLISH_LANGUAGE_SKILLS_I"
STAT = "STAT103::PRINCIPLES_OF_PROBABILITY_AND_STATISTICS"
MATH = "MATH243::LINEAR_ALGEBRA_I"
LOOKALIKE = "ENG102A::ENGLISH_LAB"  # not English (no policy), and never renamed
SHARED, ENGLISH_ONLY, STAT_ONLY = 77, 4, 8
FIRST_STUDENT = 8_600_000
PM = [(day, "13:00", "16:00") for day in ("SUN", "MON", "WED", "THU")]
AM = [(day, "09:00", "12:00") for day in ("SUN", "MON", "WED", "THU")]


def _section(sc, board, key, label, meetings, *, name, room):
    code = key.split("::", 1)[0]
    ts = TermSection.objects.create(
        scenario=sc,
        course_key=key,
        course_code=code,
        course_number=code,
        course_name=name,
        section=label,
        source_tag="tw_auto",
    )
    for day, start, end in meetings:
        SectionPlacement.objects.create(
            board=board, term_section=ts, day=day, start_time=start, end_time=end, room=room
        )
        TermSectionMeeting.objects.create(
            term_section=ts, day=day, start_time=start, end_time=end, room=room
        )
    return ts


def _budget(sc, key, planned, seats, *, credit, name):
    ScenarioSectionBudget.objects.create(
        scenario=sc,
        course_key=key,
        course_code=key.split("::", 1)[0],
        course_name=name,
        department=key[:3],
        credit_hours=credit,
        planned_sections=planned,
        max_per_section=seats,
        total_demand=planned * seats,
        programme_term=2,
    )


def demand_of_source() -> dict[int, list[str]]:
    """student -> course keys: 77 need ENG102 and STAT103, 4 only ENG102, 8 only STAT103;
    the 4 and 6 of the 8 also need MATH243, and 3 of those 6 the look-alike ENG102A."""
    demand: dict[int, list[str]] = {}
    sid = FIRST_STUDENT
    for _ in range(SHARED):
        demand[sid] = [ENG, STAT]
        sid += 1
    for _ in range(ENGLISH_ONLY):
        demand[sid] = [ENG, MATH]
        sid += 1
    for k in range(STAT_ONLY):
        demand[sid] = [STAT, MATH, LOOKALIKE][: 3 if k < 3 else 2 if k < 6 else 1]
        sid += 1
    return demand


def source_scenario(name: str = "PERF profile AI M T2") -> TimetableScenario:
    """Local 666's shape for ENG102 and STAT103 (see the module docstring)."""
    sc = TimetableScenario.objects.create(
        academic_year="1448", term="2", name=name, gender="M", programs=["AI"]
    )
    board = DeliveryBoard.objects.create(scenario=sc, label="Term 2", nominal_term=2, program="AI")
    Course.objects.get_or_create(
        course_code="ENG101",
        defaults={"description": "ENGLISH LANGUAGE SKILLS I", "department": "ENG"},
    )
    _budget(sc, ENG, 4, 25, credit=4, name="ENGLISH LANGUAGE SKILLS II")
    _budget(sc, STAT, 2, 50, credit=3, name="PRINCIPLES OF PROBABILITY AND STATISTICS")
    _budget(sc, MATH, 1, 40, credit=3, name="LINEAR ALGEBRA I")
    _budget(sc, LOOKALIKE, 1, 40, credit=1, name="ENGLISH LAB")
    for label, meetings in (("S1", PM), ("S2", AM), ("S3", PM), ("S4", PM)):
        _section(sc, board, ENG, label, meetings, name="ENGLISH LANGUAGE SKILLS II", room="")
    stat_name = "PRINCIPLES OF PROBABILITY AND STATISTICS"
    _section(
        sc,
        board,
        STAT,
        "S1",
        [("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")],
        name=stat_name,
        room="172FAA001",
    )
    _section(
        sc,
        board,
        STAT,
        "S2",
        [("SUN", "10:50", "12:05"), ("TUE", "10:50", "12:05")],
        name=stat_name,
        room="172FAA001",
    )
    _section(
        sc,
        board,
        MATH,
        "S1",
        [("TUE", "08:00", "09:15"), ("TUE", "13:00", "14:15")],
        name="LINEAR ALGEBRA I",
        room="R2",
    )
    _section(sc, board, LOOKALIKE, "S1", [("TUE", "10:00", "11:15")], name="ENGLISH LAB", room="R3")
    for sid, keys in demand_of_source().items():
        codes = [key.split("::", 1)[0] for key in keys]
        ScenarioStudentMap.objects.create(
            scenario=sc,
            student_id=sid,
            primary_term=2,
            recommended_courses=codes,
            recommended_course_keys=keys,
        )
        for key, code in zip(keys, codes, strict=True):
            ScenarioStudentCourseRequest.objects.create(
                scenario=sc,
                student_id=sid,
                course_key=key,
                course_code=code,
                source_payload={"recommended_course_display": code},
            )
    return sc


@pytest.fixture
def on_the_test_database(monkeypatch):
    """The real command repoints the connection at a copy; here the test database stays put."""
    monkeypatch.setattr(bench_timetable, "point_default_database_at", lambda path: Path(path))


def build(source_id: int, *, rename: str | None = None, **options) -> int:
    out = io.StringIO()
    call_command(
        "bench_english_fixture",
        database="copy.sqlite3",
        from_scenario=source_id,
        shape="incident",
        rename=rename,
        stdout=out,
        stderr=io.StringIO(),
        **options,
    )
    return int(out.getvalue().strip())


def renamed_demand(rename: str | None) -> EnglishDemand:
    """The test's own demand, under the English code the copy should carry."""
    english = ENG if rename is None else ENG101
    return EnglishDemand.from_mapping(
        {
            sid: [english if key == ENG else key for key in keys]
            for sid, keys in demand_of_source().items()
        }
    )


def _times(scenario_id: int, key: str) -> dict[str, list[tuple[str, str, str, str]]]:
    out: dict[str, list[tuple[str, str, str, str]]] = {}
    for label, day, start, end, room in SectionPlacement.objects.filter(
        board__scenario_id=scenario_id, term_section__course_key=key
    ).values_list("term_section__section", "day", "start_time", "end_time", "room"):
        out.setdefault(label, []).append((day, start, end, room))
    return {label: sorted(rows) for label, rows in sorted(out.items())}


def _numbers(report: dict) -> tuple:
    """A report's numbers with the English course's name taken out."""
    return (
        report["violations"],
        report["blocked_students"],
        [
            (row["shared"], row["need"], row["flow"], row["shortfall"], row["classes"])
            for row in report["pairs"]
        ],
        list(report["by_course"].values()),  # per-course numbers, keyed by the name
        list(report["capacity_short"].values()),
    )


# ── the database guard ─────────────────────────────────────────────────────


def test_a_the_repository_database_is_refused_before_any_database_access(tmp_path, settings):
    """Pins that the command runs bench_timetable's refusal first (no django_db mark: any query
    would fail this test). Mutation: skip ``point_default_database_at``."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "db.sqlite3").write_bytes(b"")
    settings.BASE_DIR = repo
    with pytest.raises(CommandError, match="repository's db.sqlite3"):
        call_command(
            "bench_english_fixture",
            database=str(repo / "db.sqlite3"),
            from_scenario=666,
            shape="incident",
        )


def test_a2_the_settings_database_is_refused_whatever_its_name(tmp_path, monkeypatch):
    """Any path equal to ``settings.DATABASES['default']['NAME']`` is the repository's database,
    whatever the file is called. Mutation: a weaker refusal that only checks ``db.sqlite3``."""
    live = tmp_path / "live-data.sqlite3"
    live.write_bytes(b"")
    monkeypatch.setitem(django_settings.DATABASES["default"], "NAME", str(live))
    with pytest.raises(CommandError, match="repository's db.sqlite3"):
        call_command(
            "bench_english_fixture", database=str(live), from_scenario=666, shape="incident"
        )
    with pytest.raises(CommandError, match="not an existing file"):
        call_command(
            "bench_english_fixture",
            database=str(tmp_path / "missing.sqlite3"),
            from_scenario=666,
            shape="incident",
        )


def test_a3_the_command_uses_bench_timetables_own_refusal(monkeypatch):
    """The SAME function, not a copy of it: a change to bench_timetable's guard reaches this
    command. Mutation: a private copy of the guard in the fixture command."""
    seen = []

    def guard(path):
        seen.append(path)
        raise CommandError("guarded")

    monkeypatch.setattr(bench_timetable, "point_default_database_at", guard)
    with pytest.raises(CommandError, match="guarded"):
        call_command(
            "bench_english_fixture", database="x.sqlite3", from_scenario=1, shape="incident"
        )
    assert seen == ["x.sqlite3"]


# ── the incident ───────────────────────────────────────────────────────────


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_b_the_copy_has_the_incident_shape_and_the_source_is_unchanged():
    """Pins the shape (ENG102 2 x 50 both PM; STAT103 2 x 50, one teacher, S1 MON/WED
    16:00-17:15 and S2 MON/WED 14:45-16:00 keeping its free room) and that the --from scenario
    is never written. Mutations: S2 at its old time; 25 seats; a teacher per section; shaping
    the source instead of the copy."""
    source = source_scenario()
    before = {key: _times(source.pk, key) for key in (ENG, STAT, MATH, LOOKALIKE)}
    new_id = build(source.pk)

    assert new_id != source.pk
    copy = TimetableScenario.objects.get(pk=new_id)
    assert (copy.academic_year, copy.term, copy.programs) == ("1448", "2", ["AI"])
    assert copy.name == f"bench incident from scenario {source.pk}"
    pm = sorted((day, "13:00", "16:00", "") for day in ("SUN", "MON", "WED", "THU"))
    assert _times(new_id, ENG) == {"S1": pm, "S2": pm}
    assert _times(new_id, STAT) == {
        "S1": [("MON", "16:00", "17:15", "172FAA001"), ("WED", "16:00", "17:15", "172FAA001")],
        "S2": [("MON", "14:45", "16:00", "172FAA001"), ("WED", "14:45", "16:00", "172FAA001")],
    }
    assert _times(new_id, MATH) == before[MATH]  # every other course as it was
    assert _times(new_id, LOOKALIKE) == before[LOOKALIKE]
    budgets = dict(
        ScenarioSectionBudget.objects.filter(scenario_id=new_id).values_list(
            "course_key", "planned_sections"
        )
    )
    assert budgets == {ENG: 2, STAT: 2, MATH: 1, LOOKALIKE: 1}
    seats = dict(
        ScenarioSectionBudget.objects.filter(scenario_id=new_id).values_list(
            "course_key", "max_per_section"
        )
    )
    assert seats[ENG] == seats[STAT] == 50
    teachers = list(
        SectionInstructor.objects.filter(scenario_id=new_id)
        .order_by("section")
        .values_list("course_key", "section", "instructor_id", "role", "source")
    )
    assert [row[:2] for row in teachers] == [(STAT, "S1"), (STAT, "S2")]
    assert len({row[2] for row in teachers}) == 1  # ONE teacher for both sections
    assert {row[3:] for row in teachers} == {("primary", "department")}
    meetings = sorted(
        TermSectionMeeting.objects.filter(
            term_section__scenario_id=new_id, term_section__course_key=STAT
        ).values_list("term_section__section", "day", "start_time")
    )
    assert meetings == [
        ("S1", "MON", "16:00"),
        ("S1", "WED", "16:00"),
        ("S2", "MON", "14:45"),
        ("S2", "WED", "14:45"),
    ]
    # the source scenario is exactly as it was
    assert {key: _times(source.pk, key) for key in (ENG, STAT, MATH, LOOKALIKE)} == before
    assert ScenarioSectionBudget.objects.get(scenario=source, course_key=ENG).planned_sections == 4
    assert not SectionInstructor.objects.filter(scenario=source).exists()


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_c_the_incident_board_reads_v_27_for_eng102_and_for_eng101_with_identical_numbers():
    """Pins the incident's measure on the copies: V = 27, B = 0, the one short pair
    (English x STAT103, 77 shared, flow 50), for ENG102 and for ``--rename ENG101``, with
    identical numbers; and that the copy's demand is the test's demand under the new code
    (``load_scenario_course_demands``, what the engine and the bench read). Mutations: leave
    the demand rows unrenamed (V = 0 for ENG101); leave STAT103 S2 at its old time (V = 0)."""
    source = source_scenario()
    reports = {}
    for rename in (None, "ENG101"):
        new_id = build(source.pk, rename=rename)
        demand = EnglishDemand.from_demand_rows(load_scenario_course_demands(new_id))
        assert demand == renamed_demand(rename)
        report = english_access_report(build_section_states_for_scenario(new_id), demand)
        english = ENG if rename is None else ENG101
        assert (report["violations"], report["blocked_students"]) == (27, 0)
        assert [(p["english"], p["course"], p["shortfall"]) for p in report["pairs"]] == [
            (english, STAT, 27)
        ]
        assert report["pairs"][0]["shared"] == SHARED and report["pairs"][0]["flow"] == 50
        assert set(report["by_course"]) == {english}
        assert report["by_course"][english]["seats"] == {"AM": 0, "PM": 100}
        reports[rename] = report
    assert _numbers(reports[None]) == _numbers(reports["ENG101"])


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_d_the_rename_leaves_no_eng102_value_and_changes_nothing_else():
    """Pins that ``--rename ENG101`` renames EVERY ENG102 value of the copy (sections, budget,
    demand rows, the student map lists, their payloads) and nothing else, and that the check
    is not vacuous (the unrenamed copy does name ENG102). The look-alike ENG102A is another
    course: neither renamed nor counted as ENG102. Mutations: skip the student map or the
    payload; rename by substring (ENG102A becomes ENG101A); scan by substring."""
    source = source_scenario()
    inc = build(source.pk)
    inc101 = build(source.pk, rename="ENG101")

    hits = fixture.rows_naming(inc, "ENG102")
    assert {hit.split("#")[0] for hit in hits} >= {
        "TermSection",
        "ScenarioSectionBudget",
        "ScenarioStudentCourseRequest",
        "ScenarioStudentMap",
    }
    assert fixture.rows_naming(inc101, "ENG102") == []
    assert len(fixture.rows_naming(inc101, "ENG101")) == len(hits)
    assert set(
        ScenarioSectionBudget.objects.filter(scenario_id=inc101, course_code="ENG102A").values_list(
            "course_key", flat=True
        )
    ) == {LOOKALIKE}
    assert not TermSection.objects.filter(scenario_id=inc101, course_code="ENG102").exists()
    assert set(
        TermSection.objects.filter(scenario_id=inc101, course_code="ENG101").values_list(
            "course_key", "course_number", "course_name"
        )
    ) == {(ENG101, "ENG101", "ENGLISH LANGUAGE SKILLS I")}
    maps = ScenarioStudentMap.objects.filter(scenario_id=inc101, student_id=FIRST_STUDENT).get()
    assert maps.recommended_courses == ["ENG101", "STAT103"]
    assert maps.recommended_course_keys == [ENG101, STAT]
    request = ScenarioStudentCourseRequest.objects.get(
        scenario_id=inc101, student_id=FIRST_STUDENT, course_code="ENG101"
    )
    assert (request.course_key, request.source_payload) == (
        ENG101,
        {"recommended_course_display": "ENG101"},
    )

    def everything_but_english(scenario_id):
        return {
            "times": {key: _times(scenario_id, key) for key in (STAT, MATH, LOOKALIKE)},
            "english": _times(scenario_id, ENG) or _times(scenario_id, ENG101),
            "requests": sorted(
                ScenarioStudentCourseRequest.objects.filter(scenario_id=scenario_id)
                .exclude(course_key__in=[ENG, ENG101])
                .values_list("student_id", "course_key", "course_code", "source_payload")
            ),
            "budgets": sorted(
                ScenarioSectionBudget.objects.filter(scenario_id=scenario_id).values_list(
                    "course_code", "planned_sections", "max_per_section", "credit_hours"
                )
            ),
        }

    renamed = everything_but_english(inc101)
    renamed["budgets"] = [
        ("ENG102" if row[0] == "ENG101" else row[0], *row[1:]) for row in renamed["budgets"]
    ]
    assert renamed == everything_but_english(inc)


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_e_a_second_run_is_refused_unless_replace_which_never_deletes_the_source():
    """Pins idempotent safety: an existing target name is refused, ``--replace`` rebuilds it,
    and a target named like the source is refused even with ``--replace``. Mutations: drop
    the name check; let --replace delete the --from scenario."""
    source = source_scenario()
    first = build(source.pk)
    with pytest.raises(CommandError, match="already named"):
        build(source.pk)
    second = build(source.pk, replace=True)
    assert second != first
    assert not TimetableScenario.objects.filter(pk=first).exists()
    assert TimetableScenario.objects.filter(pk=second).exists()
    with pytest.raises(CommandError, match="--from scenario's own name"):
        build(source.pk, name=source.name, replace=True)
    assert TimetableScenario.objects.filter(pk=source.pk).exists()
    assert ScenarioSectionBudget.objects.get(scenario=source, course_key=ENG).planned_sections == 4


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_f_a_refusal_half_way_writes_nothing():
    """Pins the single transaction and the option checks: a scenario without STAT103 is
    refused after the copy started and leaves no scenario behind; --rename takes only the
    other English course; --from must exist. Mutation: copy outside the transaction."""
    source = source_scenario()
    ScenarioSectionBudget.objects.filter(scenario=source, course_key=STAT).delete()
    TermSection.objects.filter(scenario=source, course_key=STAT).delete()
    count = TimetableScenario.objects.count()
    with pytest.raises(CommandError, match="exactly one STAT103"):
        build(source.pk)
    assert TimetableScenario.objects.count() == count
    for code in ("ENG102", "STAT103"):
        with pytest.raises(CommandError, match="other intensive English course"):
            build(source.pk, rename=code)
    with pytest.raises(CommandError, match="no such scenario"):
        build(source.pk + 999)


# ── what a production copy can carry and the plain source does not ─────────

PHYS = "PHYS101::GENERAL_PHYSICS_I"
REGISTRAR_TEACHER = "BENCH TEST REGISTRAR TEACHER"


def _registrar_pin(sc, key: str, label: str) -> None:
    from core.models import Instructor
    from core.services.timetable_pr4_instructor import normalise_instructor

    teacher, _ = Instructor.objects.get_or_create(
        normalised_name=normalise_instructor(REGISTRAR_TEACHER),
        defaults={"full_name": REGISTRAR_TEACHER, "department": "X"},
    )
    SectionInstructor.objects.create(
        scenario=sc, course_key=key, section=label, instructor=teacher, source="registrar"
    )


def robust_source() -> TimetableScenario:
    """The source plus registrar teacher pins on STAT103 S1 and on ENG102 S3 (a section the
    shape removes), and another course, PHYS101, in STAT103's room 172FAA001 on MON
    14:45-16:00: the time the shape gives STAT103 S2."""
    sc = source_scenario()
    _registrar_pin(sc, STAT, "S1")
    _registrar_pin(sc, ENG, "S3")
    board = DeliveryBoard.objects.get(scenario=sc)
    _section(
        sc,
        board,
        PHYS,
        "S1",
        [("MON", "14:45", "16:00")],
        name="GENERAL PHYSICS I",
        room="172FAA001",
    )
    return sc


def _teacher_rows(scenario_id: int) -> list[tuple]:
    return list(
        SectionInstructor.objects.filter(scenario_id=scenario_id)
        .order_by("course_key", "section")
        .values_list("course_key", "section", "instructor__full_name", "role", "source")
    )


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_b2_teacher_pins_and_a_busy_room_of_the_source_never_leak_into_the_incident():
    """Pins the clean-up on a source with teacher pins and a busy room: STAT103 has ONE
    teacher (the source's registrar pin on S1 is replaced, never kept beside it), the teacher
    row of the removed ENG102 S3 goes with the section, and the S2 meeting whose new time
    finds 172FAA001 taken (PHYS101, MON 14:45-16:00) is unroomed while its free WED meeting
    keeps the room. The source keeps its own pins and its PHYS101.
    Mutations: Y03 (STAT103 rows kept); Y04 (rows of removed sections kept); Y05 (the room
    kept although busy)."""
    source = robust_source()
    source_rows = _teacher_rows(source.pk)
    phys_before = _times(source.pk, PHYS)
    new_id = build(source.pk)

    assert _teacher_rows(new_id) == [
        (STAT, "S1", fixture.TEACHER_NAME, "primary", "department"),
        (STAT, "S2", fixture.TEACHER_NAME, "primary", "department"),
    ]
    room = "172FAA001"
    assert _times(new_id, STAT) == {
        "S1": [("MON", "16:00", "17:15", room), ("WED", "16:00", "17:15", room)],
        "S2": [("MON", "14:45", "16:00", ""), ("WED", "14:45", "16:00", room)],
    }
    assert sorted(
        TermSectionMeeting.objects.filter(
            term_section__scenario_id=new_id, term_section__course_key=STAT
        ).values_list("term_section__section", "day", "room")
    ) == [("S1", "MON", room), ("S1", "WED", room), ("S2", "MON", ""), ("S2", "WED", room)]
    assert _times(new_id, PHYS) == phys_before == {"S1": [("MON", "14:45", "16:00", room)]}
    # the source as it was
    assert (
        _teacher_rows(source.pk)
        == source_rows
        == [
            (ENG, "S3", REGISTRAR_TEACHER, "primary", "registrar"),
            (STAT, "S1", REGISTRAR_TEACHER, "primary", "registrar"),
        ]
    )


def _payloads(scenario_id: int) -> dict[int, dict]:
    return {
        sid: payload
        for sid, payload in ScenarioStudentCourseRequest.objects.filter(
            scenario_id=scenario_id, student_id__in=[FIRST_STUDENT, FIRST_STUDENT + 1]
        )
        .exclude(course_key__in=[STAT, MATH])
        .values_list("student_id", "source_payload")
    }


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_d2_the_rename_takes_every_spelling_of_a_whole_value_json_keys_included():
    """Pins the rename of values that ARE ENG102 in another spelling: a lower-case code
    (renamed lower-case), a JSON key naming the course, and a mixed-case course name (on
    the section the old name is NOT read from, and the upper-case one elsewhere): every one
    is renamed, and the copy's own check finds no ENG102 left.
    Mutations: Y02 (JSON keys kept: the check then refuses); an exact-case lookup (the
    lower-case code is then left and refused, the mixed-case name kept); case not kept."""
    source = source_scenario()
    ScenarioStudentCourseRequest.objects.filter(
        scenario=source, student_id=FIRST_STUDENT, course_key=ENG
    ).update(source_payload={"recommended_course_display": "eng102", "seen": {ENG: 3}})
    ScenarioStudentCourseRequest.objects.filter(
        scenario=source, student_id=FIRST_STUDENT + 1, course_key=ENG
    ).update(source_payload={"ENG102": {"display": "ENG102"}})
    TermSection.objects.filter(scenario=source, course_key=ENG, section="S2").update(
        course_name="English Language Skills II"
    )
    inc101 = build(source.pk, rename="ENG101")

    assert fixture.rows_naming(inc101, "ENG102") == []
    assert _payloads(inc101) == {
        FIRST_STUDENT: {"recommended_course_display": "eng101", "seen": {ENG101: 3}},
        FIRST_STUDENT + 1: {"ENG101": {"display": "ENG101"}},
    }
    assert dict(
        TermSection.objects.filter(scenario_id=inc101, course_key=ENG101).values_list(
            "section", "course_name"
        )
    ) == {"S1": "ENGLISH LANGUAGE SKILLS I", "S2": "ENGLISH LANGUAGE SKILLS I"}
    assert ScenarioSectionBudget.objects.get(scenario_id=inc101, course_key=ENG101).course_name == (
        "ENGLISH LANGUAGE SKILLS I"
    )


@pytest.mark.django_db
@pytest.mark.usefixtures("on_the_test_database")
def test_f2_each_copy_the_rename_cannot_make_clean_is_refused_and_leaves_nothing():
    """Pins each refusal of ``--rename`` and that every one rolls the whole copy back:

    * the copy already names ENG101 (renaming would merge two courses);
    * a section's code columns spell ENG102 split in two (``ENG`` / ``102``), which no single
      value names and the renamed key would leave half renamed;
    * a value that only mentions ENG102, in lower case (free text is never rewritten).

    The same sources build without ``--rename``. Mutations: Y06 (no ENG101 check); Y08 (no
    split-code check); Y01 (a case-sensitive check)."""

    def refused(source, match: str) -> None:
        count = TimetableScenario.objects.count()
        with pytest.raises(CommandError, match=match):
            build(source.pk, rename="ENG101")
        assert TimetableScenario.objects.count() == count
        build(source.pk)  # the incident itself is fine

    names_101 = source_scenario("names ENG101")
    ScenarioStudentCourseRequest.objects.create(
        scenario=names_101, student_id=FIRST_STUDENT, course_key=ENG101, course_code="ENG101"
    )
    refused(names_101, "the copy already names ENG101")

    split = source_scenario("split code")
    TermSection.objects.filter(scenario=split, course_key=ENG, section="S1").update(
        course_code="ENG", course_number="102"
    )
    refused(split, r"still names ENG102 after the rename: \[\] \[\] \['TermSection#")

    mention = source_scenario("free text")
    ScenarioStudentCourseRequest.objects.filter(
        scenario=mention, student_id=FIRST_STUDENT, course_key=ENG
    ).update(source_payload={"note": "moved from eng102 s4 by hand"})
    refused(mention, r"still names ENG102 after the rename: \['ScenarioStudentCourseRequest#")
