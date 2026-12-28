"""Two courses under one code: each student is offered, and told the name of, their own.

In 1448 CS111 is PROGRAMMING I in the old plans and FUNDAMENTALS OF PROGRAMMING in the new ones.
The plans have the names in English and the registrar's sections in Arabic, and the programmes a
section is marked for come from a list that was wrong about some of them: ten students of the old
plans were offered sections of the new course, and everybody read one name for both.
`course_identity.SharedCodes` tells the sections apart by the plans of the students registered in
them. These tests are about that rule and about each page that has to follow it.

The term is the one of `tests/student_planner_support.py`, where SP211 is ALGORITHMS II of the
plan SPT, with M1 and M2. Here the plan SPN has the same code for ADVANCED ALGORITHMS, with M11,
M12, M13 and F11, and all of those but M13 are marked for SPT as well. More sections have the
other name, so "the name most sections have" is the wrong one for every student of SPT, and the
course table has the SPT name, which is the wrong one for every student of SPN.
"""

from __future__ import annotations

from itertools import count, cycle
from types import SimpleNamespace
from typing import Any

import pytest
from django.conf import settings as django_settings
from django.db.models import QuerySet
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import (
    Course,
    ProgrammeRequirement,
    Student,
    StudentTermSection,
    TermSection,
    TimetableRequest,
    TimetableScenario,
)
from core.services import real_sections, section_moves_page
from core.services import timetable_request_checks as checks
from core.services.academic_settings import save_defaults
from core.services.advisor_graduation_optimization import build_optimized_current_offerings_report
from core.services.advisor_principal import AdvisorPrincipal
from core.services.course_identity import (
    _IN_ARABIC,
    _IN_PLANS,
    SharedCodes,
    programme_course_names,
    registrar_course_name,
)
from core.services.exam_roster_view import build_roster_view
from core.services.exam_student_export import arabic_exam_names
from core.services.open_sections import OpenSections
from core.services.planner_builder import _catalog_for_courses
from core.services.planner_graduation import compare_planner_graduation
from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN
from core.services.real_sections import Term
from core.services.section_programmes import filter_sections_for_program
from core.services.section_register import Register
from core.services.student_advisor_v2 import answer_student_advisor_v2, execute_student_v2_tool
from core.services.student_graduation import _programme_plan_rows
from core.services.student_sections import (
    arabic_term_section_course_names,
    gender_section_filter,
    prefer_arabic_course_names_in_payload,
    prefer_arabic_timetable_course_names,
    section_is_open_to,
)
from core.services.student_term_timetable import read_student_term_timetable
from core.services.student_unlock import build_unlock_report
from core.services.timetable_feedback import seen_sections
from core.services.virtual_advisor import _course_names
from tests import student_planner_support as sp
from tests import timetable_request_support as support
from tests.exam_student_export_fixture import build_population, build_saved_run
from tests.section_terms import in_term
from tests.test_exam_student_export import AR, SHEETS, _book, _export, _rows
from tests.test_student_advisor_v2 import FakeClient, _answer_turn, _tool_turn
from tests.test_student_plan import catalogue_of, open_page

pytestmark = pytest.mark.django_db

#: The plan of the made-up term, and the one that has SP211 for another course.
OLD, NEW = sp.PROGRAM, "SPN"
OWN, OWN_AR = sp.COURSES["SP211"][:2]
THEIRS, THEIRS_AR = "ADVANCED ALGORITHMS", "الخوارزميات المتقدمة"
#: A student of each plan who has not taken SP211.
OLD_STUDENT, NEW_STUDENT = sp.OTHER_SID, 4777100
#: What each is to be told in each language, whatever the other is told.
NAMES = {
    (OLD_STUDENT, "en"): OWN,
    (OLD_STUDENT, "ar"): OWN_AR,
    (NEW_STUDENT, "en"): THEIRS,
    (NEW_STUDENT, "ar"): THEIRS_AR,
}
EVERYBODY = pytest.mark.parametrize(("sid", "language"), list(NAMES))
_numbers = count(4778001)


def seat(
    program: str,
    students: int,
    *sections: TermSection,
    source: str = sp.REGISTERED,
    term: str = sp.TERM,
) -> list[int]:
    """More students of that plan, each in one of those sections."""
    now = timezone.now().isoformat()
    sids = [next(_numbers) for _ in range(students)]
    Student.objects.bulk_create(
        Student(student_id=sid, name=f"SAMPLE {sid}", program=program, section="M", status="ACTIVE")
        for sid in sids
    )
    StudentTermSection.objects.bulk_create(
        StudentTermSection(
            student_id=sid,
            academic_year=sp.YEAR,
            term=term,
            term_section=section,
            source=source,
            created_at=now,
            updated_at=now,
        )
        for sid, section in zip(sids, cycle(sections), strict=False)
    )
    return sids


def build(*, old: int = 12, new: int = 20) -> dict[str, TermSection]:
    """The term, with that many students of each plan registered in their own SP211."""
    world = sp.build_world()
    found = {label: world.sections["SP211", label] for label in ("M1", "M2")}
    sp.add_course("SP211", name=THEIRS, program=NEW)
    for label, day, marked in (
        ("M11", "SUN", (NEW, OLD)),
        ("M12", "MON", (NEW, OLD)),
        ("M13", "TUE", (NEW,)),
        ("F11", "SUN", (NEW, OLD)),
    ):
        section = sp.add_section("SP211", label, ((day, "16:00", "17:15"),), programs=marked)
        section.course_name = THEIRS_AR
        section.save(update_fields=["course_name"])
        found[label] = section
    # A timetable somebody is making has the course too. Nobody can register there.
    draft = TimetableScenario.objects.create(academic_year=sp.YEAR, term=sp.TERM, name="DRAFT")
    in_draft = sp.add_section("SP211", "M14", (("MON", "16:00", "17:15"),), programs=(OLD,))
    in_draft.course_name, in_draft.scenario = THEIRS_AR, draft
    in_draft.academic_year = in_draft.term = ""
    in_draft.save(update_fields=["course_name", "scenario", "academic_year", "term"])
    seat(OLD, old, found["M1"], found["M2"])
    seat(NEW, new, found["M11"], found["M12"], found["M13"])
    sp.add_student(NEW_STUDENT)
    Student.objects.filter(pk=NEW_STUDENT).update(program=NEW)
    return found


@pytest.fixture
def sections() -> dict[str, TermSection]:
    return build()


def listed_now() -> QuerySet[TermSection]:
    """The sections of SP211 in the term that is being planned."""
    return real_sections.of_term(*real_sections.planned()).filter(course_key="SP211")


def open_to(program: str, side: str = "M") -> set[str]:
    """The sections of SP211 a student of that plan may take. The two ways of asking agree."""
    every = listed_now()
    listed = filter_sections_for_program(every, program).filter(gender_section_filter(side))
    asked = {
        section.section
        for section in every.prefetch_related("program_links")
        if section_is_open_to(section, cohort=side, program=program)
    }
    assert asked == {section.section for section in listed}
    return asked


#: By their marks alone, as before anybody has registered.
MARKED = {"M1", "M2", "M11", "M12"}


# ---------------------------------------------------------------------------
# Which sections are whose
# ---------------------------------------------------------------------------


def test_a_student_is_offered_the_sections_of_their_own_course(sections):
    assert open_to(OLD) == {"M1", "M2"}
    assert open_to(NEW) == {"M11", "M12", "M13"}
    # The only section marked for the women of the old plan is of the other course.
    assert open_to(OLD, "F") == set()
    assert open_to(NEW, "F") == {"F11"}


def test_the_marks_decide_until_students_have_registered(sections):
    StudentTermSection.objects.filter(term_section__course_key="SP211").delete()
    assert open_to(OLD) == MARKED
    assert open_to(OLD, "F") == {"F11"}


def test_seats_the_department_only_planned_say_nothing(sections):
    # A plan made from the wrong list puts the old plan's students in the other course.
    seat(OLD, 12, sections["M11"], source=sp.FORECAST)
    assert open_to(OLD) == {"M1", "M2"}
    # And planned seats alone are no registration.
    StudentTermSection.objects.update(source=sp.FORECAST)
    assert open_to(OLD) == MARKED


@pytest.mark.parametrize(
    ("old", "new", "known"), [(10, 20, True), (9, 20, False), (12, 10, True), (12, 9, False)]
)
def test_fewer_than_ten_students_on_either_side_prove_nothing(old, new, known):
    build(old=old, new=new)
    assert open_to(OLD) == ({"M1", "M2"} if known else MARKED)


@pytest.mark.parametrize(
    ("at_home", "across", "still_another"), [(12, 1, True), (10, 1, True), (9, 1, False)]
)
def test_fewer_than_one_in_ten_across_are_an_exception(at_home, across, still_another):
    seat(OLD, across, build(old=at_home)["M11"])
    assert open_to(OLD) == ({"M1", "M2"} if still_another else MARKED)


@pytest.mark.parametrize("name", [OWN_AR, f" {OWN_AR}."])
def test_a_student_in_two_sections_of_a_course_is_one_student(name):
    """A lecture with its lab, however each is spelled."""
    sections = build(old=9)
    TermSection.objects.filter(pk=sections["M2"].pk).update(course_name=name)
    for row in StudentTermSection.objects.filter(term_section=sections["M1"]):
        row.pk, row.term_section = None, sections["M2"]
        row.save(force_insert=True)
    assert open_to(OLD) == MARKED


def test_what_students_registered_for_tells_of_the_next_term_too(sections):
    """Its sections stand empty for weeks. Their labels say nothing: M1 and M2 are there of the
    new course, and M11, M12 and F11 of the old one."""
    of_the_next_term(sections)
    call(THEIRS_AR, "M1", "M2", "M13")
    call(OWN_AR, "M11", "M12", "F11")
    assert open_to(OLD) == {"M11", "M12"}
    assert open_to(OLD, "F") == {"F11"}
    assert open_to(NEW) == {"M13"}
    # A name nobody has registered under yet can be a new spelling of either.
    call("خوارزميات", "M1")
    assert open_to(OLD) == {"M1", "M11", "M12"}


def test_who_registered_before_a_name_was_on_the_list_has_not_chosen_against_it(sections):
    """The next term's list calls the one course of both plans something new, and the students of
    the new plan are the first to be read."""
    found = of_the_next_term(sections)
    call("خوارزميات", *found)
    seat(NEW, 30, found["M1"], found["M11"], term="2")
    assert open_to(OLD) == MARKED
    seat(OLD, 9, found["M12"], term="2")
    assert open_to(OLD) == MARKED
    assert open_to(NEW) == {"M11", "M12", "M13"}


def test_the_latest_term_in_which_enough_have_registered_decides(sections):
    """The registrar puts the students of both plans under one name from now on."""
    found = of_the_next_term(sections)
    assert open_to(OLD) == {"M1", "M2"}
    seat(NEW, 12, found["M11"], term="2")
    seat(OLD, 9, found["M11"], term="2")
    assert open_to(OLD) == {"M1", "M2"}
    seat(OLD, 1, found["M11"], term="2")
    assert open_to(OLD) == MARKED


def test_a_course_the_registrar_has_two_names_for_is_one_course(sections):
    # As FE1 is: the students of both plans sit under both names.
    seat(OLD, 10, sections["M11"])
    seat(NEW, 10, sections["M1"])
    assert SharedCodes().others(OLD) == SharedCodes().others(NEW) == frozenset()
    assert open_to(OLD) == MARKED


def test_each_code_is_judged_by_its_own_students():
    """CS112 is called in the new plans what CS111 is called in the old ones."""
    build(old=9)
    sp.add_course("SP212", name=OWN, program=NEW)
    for program, label, name in ((OLD, "M8", "الإحصاء"), (NEW, "M9", OWN_AR)):
        section = sp.add_section("SP212", label, sp.MON_WED_9, programs=(OLD, NEW))
        TermSection.objects.filter(pk=section.pk).update(course_name=name)
        seat(program, 12, section)
    assert SharedCodes(["SP212"]).others(OLD)
    assert open_to(OLD) == MARKED


def test_two_spellings_are_one_name(sections):
    TermSection.objects.filter(course_name=THEIRS_AR).update(course_name="الخوارزميّات (٢)")
    assert registrar_course_name("الخوارزميّات (٢)") == registrar_course_name(f" {OWN_AR} ")
    assert open_to(OLD) == MARKED


@pytest.mark.parametrize("name", [OWN, "Algorithms  II.", ""])
def test_a_code_the_plans_have_one_name_for_is_left_as_it_is(sections, name):
    ProgrammeRequirement.objects.filter(program=NEW, course_code="SP211").update(course_name=name)
    assert open_to(OLD) == MARKED


def test_a_plan_without_the_course_has_no_other_course(sections):
    assert SharedCodes().others("ELSE") == frozenset()
    assert SharedCodes().others("") == frozenset()


def test_only_the_codes_asked_about_are_looked_at(sections):
    of_the_new_plan = {sections[label].pk for label in ("M11", "M12", "M13", "F11")}
    assert SharedCodes(["SP211"]).others(OLD) == of_the_new_plan
    assert SharedCodes(["sp 211", None]).others(f" {OLD.lower()} ") == of_the_new_plan
    assert SharedCodes(["SP212"]).others(OLD) == SharedCodes([]).others(OLD) == frozenset()


def test_the_evidence_is_read_once_for_any_number_of_questions(sections, django_assert_num_queries):
    every = list(TermSection.objects.prefetch_related("program_links"))
    with django_assert_num_queries(3):
        shared = SharedCodes()
        for program in (OLD, NEW, "ELSE"):
            for section in every:
                section_is_open_to(section, cohort="M", program=program, shared=shared)


def test_a_code_with_one_name_is_not_looked_into(sections, django_assert_num_queries):
    TermSection.objects.filter(course_name=THEIRS_AR).update(course_name=OWN_AR)
    with django_assert_num_queries(2):
        assert SharedCodes().others(OLD) == frozenset()
    ProgrammeRequirement.objects.filter(program=NEW, course_code="SP211").update(course_name=OWN)
    with django_assert_num_queries(1):
        assert SharedCodes().others(OLD) == frozenset()


def test_a_section_the_student_is_in_stays_in_their_catalogue(sections):
    def listed(*held: str) -> set[str]:
        found = _catalog_for_courses(
            sp.YEAR,
            sp.TERM,
            ["SP211"],
            "M",
            OLD,
            extra_section_ids={sections[label].pk for label in held},
        )
        return {row["section"] for row in found["SP211"]}

    assert listed() == {"M1", "M2"}
    assert listed("M11") == {"M1", "M2", "M11"}


# ---------------------------------------------------------------------------
# Before anybody has registered: names known in both languages
# ---------------------------------------------------------------------------

#: SP211 as CS112 is from the second term of 1448 on: in the plans, and in the registrar's list.
KNOWN = {OLD: ("PROGRAMMING II", "برمجة (2)"), NEW: ("PROGRAMMING I", "برمجة (1)")}


def call(course_name: str, *labels: str) -> None:
    """The registrar's list of the planned term calls the course of those sections so."""
    listed_now().filter(section__in=labels).update(course_name=course_name)


def in_the_plans(names: dict[str, tuple[str, str]]) -> None:
    for program, (name, _arabic) in names.items():
        ProgrammeRequirement.objects.filter(program=program, course_code="SP211").update(
            course_name=name
        )


def of_the_next_term(sections: dict[str, TermSection]) -> dict[str, TermSection]:
    """Students plan the next term. It has sections of its own, with the labels, the times and the
    marks of this one's, and nobody in them."""
    save_defaults(1448, 2, 1448, 1)
    return {label: in_term(section, "1448", "2") for label, section in sections.items()}


def begin_next_term(
    sections: dict[str, TermSection], names: dict[str, tuple[str, str]]
) -> dict[str, TermSection]:
    """M1 and M2 are there of the new course, M11, M12 and F11 of the old one."""
    found = of_the_next_term(sections)
    in_the_plans(names)
    call(names[OLD][1], "M11", "M12", "F11")
    call(names[NEW][1], "M1", "M2", "M13")
    return found


@pytest.fixture
def next_term(sections) -> dict[str, TermSection]:
    return begin_next_term(sections, KNOWN)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (("PROGRAMMING I", "برمجة (1)"), ("FUNDAMENTALS OF PROGRAMMING", "أساسيات البرمجة")),
        (KNOWN[OLD], KNOWN[NEW]),
        (("PHYSICS I", "فيزياء (1)"), ("PHYSICS", "مقدمة في الفيزياء")),
    ],
    ids=["CS111", "CS112", "PHYS103"],
)
def test_known_names_decide_before_anybody_has_registered(sections, old, new):
    begin_next_term(sections, {OLD: old, NEW: new})
    assert open_to(OLD) == {"M11", "M12"}
    assert open_to(NEW) == {"M13"}
    assert open_to(OLD, "F") == {"F11"}
    assert open_to(NEW, "F") == set()


@pytest.mark.parametrize("spelled", ["بَرمجـــة(١)", " برمجه  ( 1 ). "])
def test_a_known_name_is_known_however_it_is_spelled(next_term, spelled):
    call(spelled, "M1", "M2", "M13")
    assert open_to(OLD) == {"M11", "M12"}
    assert open_to(NEW) == {"M13"}


def test_a_course_that_does_not_run_is_not_offered_as_the_other(next_term):
    call(KNOWN[NEW][1], "M11", "M12", "F11")
    assert open_to(OLD) == open_to(OLD, "F") == set()
    assert open_to(NEW) == {"M11", "M12", "M13"}


@pytest.mark.parametrize("name", ["مبادئ البرمجة", "فيزياء (1)", ""])
def test_a_name_that_no_plan_has_for_the_code_leaves_it_to_the_marks(next_term, name):
    call(name, "M1", "M2")
    assert open_to(OLD) == MARKED
    # What the registrar calls the old course is no less known for that.
    assert open_to(NEW) == {"M13"}


@pytest.mark.parametrize("new", [KNOWN[NEW][0], KNOWN[OLD][0]], ids=["two courses", "one"])
def test_a_plan_that_spells_its_course_its_own_way_loses_no_section(next_term, new):
    """What the old plan calls PROGRAMMING 2, a third plan calls PROGRAMMING II."""
    rows = ProgrammeRequirement.objects.filter(course_code="SP211")
    third = rows.get(program=OLD)
    third.pk, third.program = None, "SPX"
    third.save()
    rows.filter(program=OLD).update(course_name="PROGRAMMING 2")
    rows.filter(program=NEW).update(course_name=new)
    assert open_to(OLD) == MARKED


@pytest.mark.parametrize(("students", "allowed"), [(10, True), (9, False)])
def test_what_enough_students_registered_for_weighs_more_than_a_name(next_term, students, allowed):
    """The registrar gives the old plan the new course in place of its own."""
    seat(OLD, students, next_term["M1"], term="2")
    seat(NEW, 10, next_term["M13"], term="2")
    assert open_to(OLD) == (MARKED if allowed else {"M11", "M12"})


def test_the_planner_goes_by_the_known_names(next_term):
    row = catalogue_of(open_page(OLD_STUDENT).read())["SP211"]
    assert row["course_name"] == KNOWN[OLD][0]
    assert {section["label"] for section in row["sections"]} == {"M11", "M12"}


def test_a_course_has_its_arabic_name_while_only_the_other_one_is_on_file(next_term):
    """As CS112 of the new plans in the first term of 1448."""
    for program, (_name, arabic) in KNOWN.items():
        assert arabic_term_section_course_names(["SP211"], program=program) == {"SP211": arabic}
    call(KNOWN[OLD][1], "M1", "M2", "M13")
    assert arabic_term_section_course_names(["SP211"], program=NEW) == {"SP211": KNOWN[NEW][1]}
    page = in_language(sp.student_client(NEW_STUDENT), "ar")
    course = page.get(reverse("student_course_detail", args=["SP211"])).json()
    assert course["course_name"] == KNOWN[NEW][1]


def test_a_known_name_comes_before_the_one_that_most_sections_have(next_term):
    call("مبادئ البرمجة", "M1", "M2", "M11", "M12", "F11")
    assert arabic_term_section_course_names(["SP211"]) == {"SP211": "مبادئ البرمجة"}
    assert arabic_term_section_course_names(["SP211"], program=NEW) == {"SP211": KNOWN[NEW][1]}


def test_only_the_plans_that_have_the_code_have_a_known_name_for_it(next_term):
    assert SharedCodes().in_arabic(f" {OLD.lower()} ") == {"SP211": KNOWN[OLD][1]}
    assert SharedCodes(["SP212"]).in_arabic(OLD) == SharedCodes().in_arabic("ELSE") == {}
    assert SharedCodes().others("ELSE") == SharedCodes().others("") == frozenset()
    assert " sp211 " in SharedCodes()
    assert "SP212" not in SharedCodes()


def test_a_course_that_runs_alone_is_called_what_its_own_students_call_it(sections):
    """On the page about moving students, where the course table has the other name."""
    in_the_plans(KNOWN)
    call(KNOWN[OLD][1], "M1", "M2", "M12", "M13", "F11")
    call(KNOWN[NEW][1], "M11")
    StudentTermSection.objects.exclude(term_section=sections["M11"]).delete()
    register = Register(sp.YEAR, sp.TERM)
    assert register.courses == ("SP211",)
    called = [
        section_moves_page.called(
            register, "SP211", section_moves_page.course_names(["SP211"], language), language
        )
        for language in ("en", "ar")
    ]
    assert called == list(KNOWN[NEW])


def test_no_two_known_courses_have_one_name():
    """The second would silently take the place of the first."""
    assert len(_IN_ARABIC) == len(_IN_PLANS)


def test_each_exam_of_a_code_has_the_arabic_name_of_its_own_course():
    """PHYS103 (1) is PHYSICS and PHYS103 (2) is PHYSICS I, as their students' plans have it."""
    build_population()
    for program, name, label, arabic in (
        ("IS", "PHYSICS", "M5", "مقدمة في الفيزياء"),
        ("CS", "PHYSICS I", "M4", "فيزياء (1)"),
    ):
        ProgrammeRequirement.objects.filter(program=program, course_code="PHYS103").update(
            course_name=name
        )
        TermSection.objects.filter(course_key="PHYS103", section=label).update(course_name=arabic)
    TermSection.objects.filter(course_key="MATH101").update(course_name="تفاضل وتكامل (1)")
    ProgrammeRequirement.objects.filter(course_code="IS201").update(course_name="PROGRAMMING I")
    Course.objects.filter(course_code="IS201").update(description="PROGRAMMING I")
    run = build_saved_run()
    own = {
        "PHYS103 (1)": ("PHYSICS", "مقدمة في الفيزياء"),
        "PHYS103 (2)": ("PHYSICS I", "فيزياء (1)"),
        "MATH101": ("CALCULUS I", "تفاضل وتكامل (1)"),
        # The code of one course: only its own sections could say what that is in Arabic.
        "IS201": ("PROGRAMMING I", None),
    }
    on_screen = {
        exam["code"]: (exam["name"], exam["name_ar"])
        for exam in build_roster_view(run, built=0.0).navigator["exams"]
    }
    assert {code: on_screen[code] for code in own} == own
    header, rows = _rows(_book(_export(run, language="ar")[0]), SHEETS["ar"][1], "StudentExams")
    assert header == AR["StudentExams"]
    in_file = {(row[header.index("الاختبار")], row[header.index("اسم المقرر")]) for row in rows}
    assert {(code, arabic or name) for code, (name, arabic) in own.items()} <= in_file


def test_an_exam_that_has_the_code_to_itself_has_its_own_name_too(next_term):
    """In a run of the old plans only there is no SP211 (2)."""
    exam = SimpleNamespace(code="SP211", source_code="SP211", name=KNOWN[OLD][0])
    assert arabic_term_section_course_names(["SP211"]) != {"SP211": KNOWN[OLD][1]}
    assert arabic_exam_names(SimpleNamespace(exams={"SP211": exam})) == {"SP211": KNOWN[OLD][1]}


# ---------------------------------------------------------------------------
# What a course is called
# ---------------------------------------------------------------------------


def test_a_code_is_called_what_the_plan_asked_about_calls_it(sections):
    assert arabic_term_section_course_names(["SP211"], program=OLD) == {"SP211": OWN_AR}
    assert arabic_term_section_course_names(["SP211"], program=NEW) == {"SP211": THEIRS_AR}
    assert _course_names({"SP211"}, program=OLD) == {"SP211": OWN}
    assert _course_names({"SP211"}, program=NEW) == {"SP211": THEIRS}


def test_without_a_plan_a_code_is_called_what_it_was(sections):
    """The name of most sections, and the course table's."""
    assert arabic_term_section_course_names(["SP211"]) == {"SP211": THEIRS_AR}
    assert _course_names({"SP211"}) == {"SP211": OWN}


def test_a_course_the_plan_does_not_name_still_has_a_name(sections):
    ProgrammeRequirement.objects.filter(program=OLD, course_code="SP212").update(course_name=" ")
    assert programme_course_names(OLD, ["SP211", "SP212", "ZZ999"]) == {"SP211": OWN}
    assert _course_names({"SP212"}, program=OLD) == {"SP212": "STATISTICS"}
    # Not in the new plan at all.
    assert _course_names({"SP212"}, program=NEW) == {"SP212": "STATISTICS"}


def test_a_timetable_calls_each_section_what_it_is(sections):
    def called(name: str) -> str:
        (row,) = prefer_arabic_timetable_course_names(
            [{"course_key": "SP211", "course_name": name}]
        )
        return row["course_name"]

    assert called(OWN_AR) == OWN_AR
    assert called(THEIRS_AR) == THEIRS_AR
    # A row that has no Arabic name of its own is called what its code is called elsewhere.
    assert called(OWN) == THEIRS_AR


@pytest.mark.parametrize(("program", "name"), [(OLD, OWN_AR), (NEW, THEIRS_AR)])
def test_a_report_about_a_student_uses_the_names_of_its_plan(sections, program, name):
    report = {"program": program, "rows": [{"code": "SP211", "name": "?", "course_name": "?"}]}
    (row,) = prefer_arabic_course_names_in_payload(report)["rows"]
    assert row == {"code": "SP211", "name": name, "course_name": name}


# ---------------------------------------------------------------------------
# The student's planner and the request to the advisor
# ---------------------------------------------------------------------------


def in_language(client: Client, language: str) -> Client:
    client.cookies[django_settings.LANGUAGE_COOKIE_NAME] = language
    return client


@EVERYBODY
def test_the_planner_offers_and_names_the_students_own_course(sections, sid, language):
    page = open_page(sid)
    in_language(page.client, language)
    row = catalogue_of(page.read())["SP211"]
    assert row["course_name"] == NAMES[sid, language]
    assert {section["label"] for section in row["sections"]} == (
        {"M1", "M2"} if sid == OLD_STUDENT else {"M11", "M12", "M13"}
    )


def test_the_planner_builds_with_the_students_own_course(sections):
    page = open_page(OLD_STUDENT)
    page.save("SP211")
    options = page.build()["alternatives"]
    assert options
    assert {course["section"] for option in options for course in option["courses"]} <= {"M1", "M2"}


@pytest.mark.parametrize(
    ("sid", "own"), [(OLD_STUDENT, {"M1", "M2"}), (NEW_STUDENT, {"M11", "M12", "M13"})]
)
def test_a_seat_in_the_other_course_is_no_seat(sections, sid, own):
    """Whoever looks for one in their own is told of the sections they are offered."""
    sp.upload_seats()
    open_to = OpenSections(sid, Term(sp.YEAR, sp.TERM))
    assert {one["label"] for one in open_to.of({"SP211"})["SP211"]} == own
    assert {label for label, _free in open_to.wall("SP211").free} == own


def test_a_section_of_the_other_course_cannot_be_pinned(sections):
    page = open_page(OLD_STUDENT)
    refused = page.post(
        "planner_draft_edit",
        {"course_codes": ["SP211"], "fixed_sections": {"SP211": sections["M11"].pk}},
    )
    assert refused.status_code == 400, refused.content


@pytest.mark.parametrize("sid", [OLD_STUDENT, NEW_STUDENT])
def test_the_advisor_reads_the_name_of_the_students_course(sections, settings, sid):
    support.switch_on(settings)
    case = support.sent_request("SP211", sid=sid)
    names = (NAMES[sid, "en"], NAMES[sid, "ar"])
    (change,) = case.changes.all()
    assert (change.course_name, change.course_name_ar) == names
    (course,) = case.asked["courses"]
    assert (course["name"], course["name_ar"]) == names


def test_a_request_for_the_other_course_is_reported_to_the_advisor(sections, settings):
    """A section asked for while its marks were all there was to go by."""
    support.switch_on(settings)
    registered = StudentTermSection.objects.filter(term_section__course_key="SP211")
    kept = list(registered)
    registered.delete()
    page, body = support.plan("SP211", sid=OLD_STUDENT)
    case = support.send(page, body, support.option_with(body, SP211="M11"), sid=OLD_STUDENT)
    assert checks.check(case).problems == ()
    StudentTermSection.objects.bulk_create(kept)
    assert [problem.code for problem in checks.check(case).problems] == [checks.SECTION_NOT_OPEN]


def bring_your_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """From here on the evidence is not read for one section: who asks of many brings it."""
    monkeypatch.setattr("core.services.student_sections.SharedCodes", None)


def test_a_list_of_requests_reads_the_evidence_once(sections, settings, monkeypatch):
    support.switch_on(settings)
    for sid in (OLD_STUDENT, NEW_STUDENT):
        support.sent_request("SP211", sid=sid)
    bring_your_own(monkeypatch)
    found = checks.check_many(TimetableRequest.objects.prefetch_related("changes"))
    assert [report.problems for report in found.values()] == [(), ()]


def open_in_the_register() -> dict[int, set[str]]:
    register = Register(sp.YEAR, sp.TERM)
    return {
        sid: {
            section.label
            for course in register.courses
            for section in register.open_sections(course, person)
            if section.course.startswith("SP211")
        }
        for sid, person in register.people([OLD_STUDENT, NEW_STUDENT]).items()
    }


def test_the_page_about_moving_students_reads_the_evidence_once(sections, monkeypatch):
    bring_your_own(monkeypatch)
    own = {OLD_STUDENT: {"M1", "M2"}, NEW_STUDENT: {"M11", "M12", "M13"}}
    assert open_in_the_register() == own


def test_the_page_about_moving_students_goes_by_its_own_term(sections):
    """It shows the running term until somebody has registered for the one being planned."""
    save_defaults(1448, 2, 1448, 1)
    own = {OLD_STUDENT: {"M1", "M2"}, NEW_STUDENT: {"M11", "M12", "M13"}}
    assert open_in_the_register() == own


# ---------------------------------------------------------------------------
# The student's other pages
# ---------------------------------------------------------------------------


@EVERYBODY
def test_the_home_page_names_the_students_own_course(sections, sid, language):
    page = in_language(sp.student_client(sid), language).get(reverse("student_home"))
    recommended = {row["code"]: row["name"] for row in page.context["recommendations"]}
    assert recommended["SP211"] == NAMES[sid, language]


@EVERYBODY
def test_the_page_of_a_course_names_the_students_own(sections, sid, language):
    client = in_language(sp.student_client(sid), language)
    course = client.get(reverse("student_course_detail", args=["SP211"])).json()
    assert course["course_name"] == NAMES[sid, language]


def test_what_a_course_opens_is_named_by_the_students_plan(sections):
    client = in_language(sp.student_client(OLD_STUDENT), "ar")
    opened = client.get(reverse("student_course_detail", args=["SP101"])).json()["unlocks"]
    assert {row["course_code"]: row["course_name"] for row in opened}["SP211"] == OWN_AR


@EVERYBODY
def test_the_report_of_what_is_open_names_the_students_own(sections, sid, language):
    report = build_unlock_report(sid, 1448, 1, prefer_arabic_names=language == "ar")
    names = {row["code"]: row["name"] for row in report["open_courses"]}
    assert names["SP211"] == NAMES[sid, language]


def test_two_reports_that_share_their_names_agree(sections):
    """They keep the names of a plan under one key, and either may come first."""

    def unlock(cache: dict[object, object]) -> str:
        report = build_unlock_report(NEW_STUDENT, 1448, 1, _query_cache=cache)
        return {row["code"]: row["name"] for row in report["open_courses"]}["SP211"]

    def graduation(cache: dict[object, object]) -> str:
        return _programme_plan_rows(NEW, cache)["SP211"]["name"]

    for readers in ((unlock, graduation), (graduation, unlock)):
        cache: dict[object, object] = {}
        assert [reader(cache) for reader in readers] == [THEIRS, THEIRS]


def test_the_feedback_form_calls_a_section_what_the_timetable_calls_it(sections):
    sp.hold(sections["M1"], sid=OLD_STUDENT, source=sp.FORECAST)
    timetable = read_student_term_timetable(OLD_STUDENT, sp.YEAR, sp.TERM)
    (seen,) = seen_sections(timetable, programme=OLD, language="ar")
    assert (seen.displayed_course_name, seen.stored_course_name) == (OWN_AR, OWN_AR)


# ---------------------------------------------------------------------------
# The adviser chat
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sid", [OLD_STUDENT, NEW_STUDENT])
@pytest.mark.parametrize(
    ("question", "turns"),
    [
        ("ما المقررات المتاحة لي؟", [_tool_turn("recommend_courses", {}), _answer_turn("تمام")]),
        ("ماذا لو حذفت مقرر SP201 متى أتخرج؟", [_answer_turn("تمام")]),
        ("ما المقررات المتاحة لي؟", [_answer_turn("")]),
    ],
    ids=["looked up by the model", "looked up before it is asked", "after it has said nothing"],
)
def test_the_chat_is_told_the_students_own_course_in_arabic(
    sections, monkeypatch, question, turns, sid
):
    monkeypatch.setattr(
        "core.services.student_advisor_v2.execute_student_v2_tool",
        lambda name, arguments, **kwargs: {
            "ok": True,
            "tool": name,
            "what_if": {},
            "recommendations": [{"course_code": "SP211", "course_name": "NAME ON FILE"}],
        },
    )
    model = FakeClient(*turns, *turns[-1:] * 5)
    answer_student_advisor_v2(
        question=question,
        principal=AdvisorPrincipal(role=ROLE_STUDENT, student_id=sid),
        academic_year=1448,
        term=1,
        llm_client=model,
    )
    told = [
        message["content"]
        for message in model.messages[-1]
        if '"course_name"' in str(message["content"])
    ]
    assert told
    assert all(NAMES[sid, "ar"] in text and "NAME ON FILE" not in text for text in told)


@pytest.mark.parametrize("sid", [OLD_STUDENT, NEW_STUDENT])
def test_a_timetable_the_chat_builds_is_of_the_students_own_course(sections, sid):
    built = execute_student_v2_tool(
        "build_timetable_proposal",
        {"mode": "from_scratch", "course_codes": ["SP211"]},
        principal=AdvisorPrincipal(role=ROLE_STUDENT, student_id=sid),
        context={"academic_year": 1448, "term": 1},
    )
    placed = [
        course
        for option in built["alternatives"]
        for course in option["courses"]
        if course["course_code"] == "SP211"
    ]
    assert {course["course_name"] for course in placed} == {NAMES[sid, "en"]}
    assert {course["section"] for course in placed} <= (
        {"M1", "M2"} if sid == OLD_STUDENT else {"M11", "M12", "M13"}
    )


# ---------------------------------------------------------------------------
# The advisor's pages about one student
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("sid", [OLD_STUDENT, NEW_STUDENT])
def test_the_advisors_board_names_the_students_own_course(sections, sid):
    advisor = support.client_of(support.staff_user("two-courses-admin", ROLE_SUPER_ADMIN))
    answer = advisor.post(
        reverse("planner_context"),
        {"student_id": sid, "academic_year": sp.YEAR, "term": sp.TERM},
        content_type="application/json",
    ).json()
    names = {row["course_code"]: row["course_name"] for row in answer["recommendations"]}
    assert names["SP211"] == NAMES[sid, "en"]


def offered(sid: int) -> dict[str, Any]:
    return build_optimized_current_offerings_report(sid, 1448, 1)["offering_optimization"]


def test_the_best_next_term_counts_only_the_students_own_course(sections):
    assert "SP211" in offered(OLD_STUDENT)["selected_plan_codes"]
    # For a woman the only section marked for the plan is of the other course.
    sp.add_section("SP212", "F1", sp.MON_WED_9)
    Student.objects.filter(pk=OLD_STUDENT).update(section="F")
    assert "SP211" not in offered(OLD_STUDENT)["selected_plan_codes"]
    StudentTermSection.objects.filter(term_section__course_key="SP211").delete()
    assert "SP211" in offered(OLD_STUDENT)["selected_plan_codes"]


def test_no_forecast_is_made_from_a_section_of_the_other_course(sections):
    def forecast(label: str) -> str:
        section = sections[label]
        result = compare_planner_graduation(
            student_id=OLD_STUDENT,
            year=1448,
            term=1,
            options=[
                {
                    "name": "A",
                    "mappings": [{"term_section_id": section.pk, "course_key": section.course_key}],
                }
            ],
        )
        return result["options"]["A"]["status"]

    assert forecast("M1") == "complete"
    assert forecast("M11") == "unavailable"
    # Unless they are registered in it: what the registrar accepted is taken at its word.
    sp.hold(sections["M11"], sid=OLD_STUDENT)
    assert forecast("M11") == "complete"
