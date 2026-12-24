"""Who sits in which section, and each student's real week, as `section_register` reads them.

A page about one student reads one week at a time; the register reads fifty in a few queries.
The two must say the same of everybody, so they are held together here on weeks with everything
in them that real imports have had: a forecast beside a registration, a section of the other
side, of the other branch or of a planner's draft, and a course whose section nobody recorded.
"""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import (
    ElectiveCourse,
    ProgrammeRequirement,
    Student,
    StudentTermSection,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services import section_register as register
from core.services.academic_settings import save_defaults
from core.services.student_plan import held_rows
from core.services.student_sections import get_student_term_baseline
from core.services.timetable_snapshots import Snapshot
from tests import section_moves_support as mv

# ---------------------------------------------------------------------------
# Names, labels and times
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "tied"),
    [
        ("GRADUATION PROJECT I", True),
        ("Project  II", True),
        ("COOPERATIVE TRAINING", True),
        ("مشروع التخرج 2", True),
        ("مشروع (1)", True),
        ("التدريب التعاوني", True),
        ("PROJECT MANAGEMENT", False),
        ("IT PROJECT IMPLEMENTATION", False),
        ("إدارة المشاريع", False),
        ("DATA STRUCTURES", False),
        ("", False),
        (None, False),
    ],
)
def test_a_project_or_training_is_known_by_its_name(name, tied):
    assert register.stays_with_its_supervisor(["LOGIC", name]) is tied


def test_labels_go_by_their_numbers():
    labels = ["M11", "M2", "ML1", "M1", "m3", "", "F10", "F9"]
    assert sorted(labels, key=register.label_order) == [
        "",
        "F9",
        "F10",
        "M1",
        "M2",
        "m3",
        "M11",
        "ML1",
    ]


@pytest.mark.parametrize(
    ("other", "meets"),
    [
        ("SUN 09:15-10:30", False),
        ("SUN 06:45-08:00", False),
        ("SUN 09:10-10:30", True),
        ("SUN 06:45-08:05", True),
        ("SUN 06:45-08:02", True),
        ("SUN 08:30-08:40", True),
        ("SUN 07:00-12:00", True),
        ("MON 08:00-09:15", False),
        ("THU 08:00-09:00; SUN 09:00-09:20", True),
        # An online class is at a time too.
        ("SUN 08:00-09:15 online", True),
        # The end of one day is not the start of the next.
        ("SAT 23:00-24:00", False),
        ("", False),
    ],
)
def test_two_sections_meet_when_they_share_a_moment_of_the_week(other, meets):
    mine, theirs = mv.in_memory("SUN 08:00-09:15"), mv.in_memory(other)
    assert mine.meets_with([mv.in_memory("WED 08:00-09:15"), theirs]) is meets
    assert theirs.meets_with([mine]) is meets
    assert not mine.meets_with([])


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


@pytest.fixture
def world():
    return mv.build_world()


@pytest.mark.django_db
def test_a_section_has_its_classes_in_the_order_of_the_week_and_the_page_no_more(world):
    row = mv.add_section(
        "CS950 M1", "THU 08:00-09:15; SUN 10:00-11:15 online", course_name=" A  B "
    )
    mv.register(mv.NEW, row)
    found = mv.the_register().section(row.pk)
    assert found.times == [
        {"day": "SUN", "start": "10:00", "end": "11:15", "online": True},
        {"day": "THU", "start": "08:00", "end": "09:15", "online": False},
    ]
    assert (found.course, found.label, found.name, found.side) == ("CS950", "M1", "A B", "M")
    assert found.programmes == (mv.OWN, mv.OTHER) and found.students == 1 and found.readable


@pytest.mark.django_db
@pytest.mark.parametrize(
    "broken",
    [
        {"start_time": ""},
        {"end_time": "25:00"},
        {"end_time": "09:61"},
        {"start_time": "10:00", "end_time": "09:00"},
        {"start_time": "11:15"},
        {"day": "XYZ"},
        {"day": ""},
    ],
)
def test_one_class_without_a_readable_time_leaves_the_section_without_times(world, broken):
    """Half a week would be compared as if the other half were free."""
    row = world.sections["CS901 M2"]
    TermSectionMeeting.objects.filter(term_section=row, day="WED").update(**broken)
    found = mv.the_register().section(row.pk)
    assert found.times == [] and not found.readable and not found.busy


@pytest.mark.django_db
def test_times_are_read_as_imports_have_written_them(world):
    row = world.sections["CS906 M1"]
    row.meetings.update(day="Thursday", start_time=" 9:00", end_time="10:15:00")
    # The same class on file twice is one class.
    TermSectionMeeting.objects.create(
        term_section=row, day="THU", start_time="09:00", end_time="10:15", building="B9"
    )
    assert mv.the_register().section(row.pk).times == [
        {"day": "THU", "start": "09:00", "end": "10:15", "online": False}
    ]


@pytest.mark.django_db
def test_a_section_runs_when_the_registrar_has_somebody_in_it(world):
    planned = TimetableScenario.objects.create(academic_year=mv.YEAR, term=mv.TERM, name="A plan")
    empty = mv.add_section("CS901 M4", "THU 12:00-13:00")
    forecast = mv.add_section("CS901 M5", "THU 13:00-14:00")
    of_a_plan = mv.add_section("CS901 M6", "THU 14:00-15:00", scenario=planned)
    next_term = mv.add_section("CS901 M7", "THU 15:00-16:00")
    branch = mv.add_section("CS901 YM1", "THU 16:00-17:00")
    mv.register(mv.GAIN, forecast, source=mv.EXPECTED)
    mv.register(mv.GAIN, of_a_plan, source="auto_assign")
    mv.register(mv.NEW, of_a_plan)
    mv.register(mv.GAIN, next_term, term="2")
    mv.register(mv.GAIN, branch)

    found = mv.the_register()
    assert [s.label for s in found.sections_of("CS901")] == ["F1", "F2", "M1", "M2", "M3", "M11"]
    assert [s.label for s in found.sections_of(" cs 901 ", "F")] == ["F1", "F2"]
    for row in (empty, forecast, of_a_plan, next_term, branch):
        assert found.section(row.pk) is None, row.section
    assert found.section(987654321) is None
    recorded = register.registered_rows(mv.YEAR, mv.TERM)
    assert not recorded.filter(term_section__in=[forecast, of_a_plan, next_term]).exists()
    assert found.section(world.sections["CS901 M1"].pk).students == len(mv.IN_M1)
    assert found.sections_of("CS555") == () and "CS901" in found.courses


@pytest.mark.django_db
def test_somebody_registered_twice_in_a_section_is_one_student(world):
    row = world.sections["CS901 M3"]
    mv.register(mv.IN_M3, row, source="fallback_studying")
    assert StudentTermSection.objects.filter(term_section=row).count() == 2
    found = mv.the_register()
    assert found.section(row.pk).students == 1
    assert found.student_ids(found.section(row.pk)) == [mv.IN_M3]
    assert len(found.people([mv.IN_M3])[mv.IN_M3].sections) == 1


@pytest.mark.django_db
def test_the_students_of_a_programme_are_counted_by_section(world):
    own = mv.the_register().students_of(Student.objects.filter(program=mv.OTHER))
    assert own == {world.sections[name].pk: 1 for name in ("CS901 M1", "CS902 M1")}


@pytest.mark.django_db
def test_a_shared_section_is_there_for_both_sides(world):
    row = mv.add_section("CS901 S1", "THU 12:00-13:00")
    mv.register(mv.NEW, row)
    found = mv.the_register()
    assert [s.label for s in found.sections_of("CS901", "F")] == ["S1", "F1", "F2"]
    assert "S1" in [s.label for s in found.sections_of("CS901", "M")]


@pytest.mark.django_db
def test_a_course_is_tied_by_any_of_its_names(world):
    found = mv.the_register()
    assert found.is_tied("CS999") and not found.is_tied("CS901")
    # Its sections have a name nobody could tell it by; the plan, or the electives, do.
    for number, model in (("951", ProgrammeRequirement), ("952", ElectiveCourse)):
        programme = "program" if model is ProgrammeRequirement else "programme"
        mv.register(mv.NEW, mv.add_section(f"CS{number} M1", "THU 12:00-13:00"))
        assert not mv.the_register().is_tied(f"CS{number}")
        model.objects.create(
            course_code=f"CS{number}", course_name="Summer Training", **{programme: mv.OWN}
        )
        assert mv.the_register().is_tied(f"CS{number}")


# ---------------------------------------------------------------------------
# What a student may take
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_section_is_open_on_the_students_side_for_their_programme_and_with_times(world):
    world.sections["CS901 M3"].meetings.all().delete()
    found = mv.the_register()
    people = found.people([mv.GAIN, mv.ONLY, mv.IN_F1, mv.CLOSED])

    def open_to(sid: int) -> list[str]:
        return [s.label for s in found.open_sections("CS901", people[sid])]

    # Not M3, whose times are not on file: nobody could tell whether it fits.
    assert open_to(mv.GAIN) == ["M1", "M2", "M11"]
    assert open_to(mv.ONLY) == ["M1"]
    assert open_to(mv.IN_F1) == ["F1", "F2"]
    assert open_to(mv.CLOSED) == []


# ---------------------------------------------------------------------------
# The students
# ---------------------------------------------------------------------------


def _everything_an_import_has_brought(world) -> None:
    """Rows beside the real ones that are not, or not wholly, a student's week."""
    planned = TimetableScenario.objects.create(academic_year=mv.YEAR, term=mv.TERM, name="A plan")
    mv.register(mv.GAIN, world.sections["CS903 M1"], source=mv.EXPECTED)
    mv.register(mv.GAIN, mv.add_section("CS905 M9", "FRI 08:00-09:00", scenario=planned))
    mv.register(mv.GAIN, world.sections["CS906 M1"], term="2")
    mv.register(mv.SAME, world.sections["CS901 F2"])
    mv.register(mv.SAME, mv.add_section("CS905 YM1", "FRI 08:00-09:00"))
    mv.register(mv.SAME, world.sections["CS903 M1"], source="fallback_studying")
    mv.register(mv.IN_F1, world.sections["CS902 M1"])
    mv.register(mv.NEW, mv.add_section("CS905 S1", "FRI 08:00-09:00"))
    # A student whose side the record does not say.
    Student.objects.filter(student_id=mv.FITS_ANY).update(section="")
    mv.register(mv.FITS_ANY, world.sections["CS901 F2"])


@pytest.mark.django_db
def test_fifty_weeks_at_once_are_the_weeks_that_are_read_one_by_one(world):
    _everything_an_import_has_brought(world)
    # Of what is being studied, one course with a section for GAIN and one without.
    for sid in (mv.GAIN, mv.NEW):
        for code in ("CS902", "CS955"):
            mv.record(sid, code, "studying")
    people = mv.the_register().people(mv.STUDENTS)
    assert set(people) == set(mv.STUDENTS)

    for sid, person in people.items():
        rows = get_student_term_baseline(sid, mv.YEAR, mv.TERM, snapshot=Snapshot.REGISTERED)
        assert sorted({(s.course, s.label) for s in person.sections}) == sorted(
            {(row["course_code"], row["section"]) for row in rows}
        ), sid
        # A registration recorded by two imports is there twice in the one, and once in the other.
        assert {(c["day"], c["start"], c["end"]) for s in person.sections for c in s.times} == {
            (row["day"], row["start_time"], row["end_time"]) for row in rows if row["day"]
        }, sid
        held = held_rows(sid, mv.YEAR, mv.TERM, registered_only=True)
        assert list(person.untimed) == sorted(
            {row["course_code"] for row in held if not row["day"]}
        ), sid
    assert people[mv.NEW].untimed == ("CS902", "CS955")
    assert people[mv.BY_HAND].untimed == ("CS907",)


@pytest.mark.django_db
def test_an_elective_row_of_the_plan_is_not_a_course_without_times(world):
    """AI1 is how the plan names the elective, which is on the record under its own code."""
    ProgrammeRequirement.objects.create(
        program=mv.OWN,
        course_code="AI1",
        course_name="ELECTIVE",
        type="Program Elective",
        programme_term=7,
        credit_hours=3,
    )
    for code in ("AI1", "AI950"):
        mv.record(mv.GAIN, code, "studying")
        mv.record(mv.OUTSIDE, code, "studying")
    people = mv.the_register().people([mv.GAIN, mv.OUTSIDE])
    assert people[mv.GAIN].untimed == ("AI950",)
    # In a plan without that row it is a course like any other.
    assert people[mv.OUTSIDE].untimed == ("AI1", "AI950")


@pytest.mark.django_db
def test_of_a_later_term_the_record_says_nothing_yet(world):
    """What is being studied now belongs to the term before it."""
    mv.record(mv.GAIN, "CS955", "studying")
    assert mv.the_register().people([mv.GAIN])[mv.GAIN].untimed == ("CS955",)
    save_defaults(1448, 1, 1447, 2)
    assert mv.the_register().people([mv.GAIN])[mv.GAIN].untimed == ()


@pytest.mark.django_db
def test_a_person_is_who_the_record_says_and_nobody_is_not_there(world):
    Student.objects.filter(student_id=mv.GAIN).update(
        name="  SAMPLE \n GAIN ", program=" mvp ", section=" m", status=" ACTIVE "
    )
    people = mv.the_register().people([mv.GAIN, mv.GAIN, mv.NOBODY])
    (person,) = people.values()
    assert (person.name, person.programme, person.side, person.status) == (
        "SAMPLE GAIN",
        mv.OWN,
        "M",
        "ACTIVE",
    )
    assert mv.the_register().people([]) == {}


@pytest.mark.django_db
def test_a_lecture_and_its_lab_are_two_sections_of_one_course(world):
    held = mv.the_register().people([mv.LAB])[mv.LAB].week
    assert {course: [s.label for s in own] for course, own in held.items()} == {
        "CS901": ["M1", "M11"]
    }


@pytest.mark.django_db
def test_more_students_cost_no_more_reads(world):
    def reads(ids: list[int]) -> int:
        with CaptureQueriesContext(connection) as seen:
            mv.the_register().people(ids)
        return len(seen)

    few = reads([mv.GAIN, mv.SAME])
    assert reads(mv.more_like(world, mv.GAIN, 30)) <= few < 20


# ---------------------------------------------------------------------------
# The term
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_term_is_the_one_being_planned_once_the_registrar_has_recorded_it(world):
    assert register.registered_term() == ("1448", "1")
    save_defaults(1448, 2, 1448, 1)
    # Nothing is recorded for term 2 yet: the running term can still change.
    mv.register(mv.GAIN, world.sections["CS901 M2"], source=mv.EXPECTED, term="2")
    assert register.registered_term() == ("1448", "1")
    mv.register(mv.GAIN, world.sections["CS901 M2"], term="2")
    assert register.registered_term() == ("1448", "2")
    save_defaults(1449, 1, 1449, 1)
    assert register.registered_term() is None
