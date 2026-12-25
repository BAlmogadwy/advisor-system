"""The pages about moving a student to another section, for the roles.

What the pages say is tested in test_section_moves_pages.py, with the older groups. Here: who
opens them, whose names each role reads, by programme and by side, and that somebody else's
student is answered like a number nobody has.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.models import AuditLog, Department, Programme
from core.services import section_moves_copy as copy
from tests import section_moves_support as mv
from tests.access_kit import college, department, person, programme, role
from tests.test_section_moves_pages import groups, listed, read, strip, words
from tests.test_section_moves_words import plain
from tests.timetable_request_support import client_of

pytestmark = pytest.mark.django_db
LIST = "/ops/section-moves/"
ADVISOR = "9001"


@pytest.fixture(autouse=True)
def _roles_decide(settings):
    settings.ACCESS_ROLES_ENABLED = True


@pytest.fixture
def world():
    """The made-up term, with its first two programmes in one department."""
    built = mv.build_world()
    first = Department.objects.create(code="MVD", name="First", name_ar="الأول")
    second = Department.objects.create(code="MVE", name="Second", name_ar="الثاني")
    for code in (mv.OWN, mv.OWN_2, mv.OTHER):
        home = second if code == mv.OTHER else first
        Programme.objects.create(code=code, name=code, name_ar=code, department=home)
    return built


def m1(world) -> str:
    return mv.url(world.sections["CS901 M1"])


def f1(world) -> str:
    return mv.url(world.sections["CS901 F1"])


def courses(user: User) -> set[str]:
    page = read(user, LIST)
    return {words(link) for link in page.select("#mvRoot a[href*='/ops/section-moves/']")}


@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("general_advisor", 200),
        ("head", 200),
        ("vice_dean", 200),
        ("timetable_committee", 403),
        ("exam_committee", 403),
    ],
)
def test_who_opens_the_pages(world, name, status):
    user = person("someone", role(name, department("MVD")))
    for address in (LIST, m1(world)):
        assert client_of(user).get(address).status_code == status, address
    menu = client_of(user).get("/profile/").content.decode()
    assert (f'href="{LIST}"' in menu) is (status == 200)


def test_an_advisor_of_single_students_is_turned_away(world):
    """Even from the section of their own student: the page is about a whole section."""
    mv.Student.objects.filter(student_id=mv.GAIN).update(advisor_id=ADVISOR)
    user = person("advisor", role("advisor"), advisor_id=ADVISOR)
    for address in (LIST, m1(world)):
        answer = client_of(user).get(address, headers={"accept": "text/html"})
        assert answer.status_code == 403
        assert "Your roles do not include this." in answer.content.decode()
        assert "SAMPLE" not in answer.content.decode()
    assert AuditLog.objects.filter(action="access.refused", status="deny").count() == 2
    assert f'href="{LIST}"' not in client_of(user).get("/profile/").content.decode()


def test_the_names_are_those_of_the_programmes_of_the_role(world):
    page = read(person("head", role("head", department("MVD"))), m1(world), all="1")
    assert groups(page) == {"gain": 3, "same": 1, "lose": 1, "cannot": 3}
    assert "Not shown, because your roles do not cover them: 1 student" in words(page.main)
    assert str(mv.OUTSIDE) not in str(page)
    # One programme of the department only: ONLY is of the other one.
    page = read(person("one", role("general_advisor", programme(mv.OWN))), m1(world), all="1")
    assert groups(page) == {"gain": 3, "same": 1, "lose": 1, "cannot": 2}
    assert "2 students" in words(page.select_one(".mv-others"))


def test_the_names_are_those_of_the_side_of_the_role(world):
    men = person("men", role("head", department("MVD", "M")))
    women = person("women", role("head", department("MVD", "F")))
    assert listed(read(men, m1(world), all="1", group="gain"))
    for user, address, label in ((men, f1(world), "F1"), (women, m1(world), "M1")):
        for language in ("en", "ar"):
            page = read(user, address, language)
            assert words(page.select_one("#mvNobody")) == plain(
                copy.text("none_covered", language, section=label)
            )
            assert "SAMPLE" not in str(page) and not page.select(".mv-list")
    # How many sit in each section is told, as it is of other programmes.
    assert list(strip(read(men, f1(world)))) == ["F1", "F2"]


def test_the_list_has_the_courses_of_the_students_of_the_role(world):
    men = courses(person("men", role("head", department("MVD", "M"))))
    women = courses(person("women", role("head", department("MVD", "F"))))
    assert any("M1" in one for one in men) and not any("F1" in one for one in men)
    assert any("F1" in one for one in women) and not any("M1" in one for one in women)
    whole = courses(person("dean", role("vice_dean", college())))
    assert men | women <= whole


def test_a_record_without_a_side_is_for_who_has_both(world):
    mv.Student.objects.filter(student_id=mv.GAIN).update(section="")
    men = person("men", role("head", department("MVD", "M")))
    both = person("both", role("head", department("MVD")))
    needs = {"need": str(mv.GAIN)}
    said = copy.strings("en")["need_not_covered"]
    assert said in words(read(men, m1(world), **needs).main)
    assert said not in words(read(both, m1(world), **needs).main)


@pytest.mark.parametrize("language", ["en", "ar"])
def test_somebody_elses_student_is_answered_like_a_number_nobody_has(world, language):
    def answer(user: User, number: int) -> str:
        html = str(read(user, m1(world), language, need=number).select_one("#mvRoot"))
        return html.replace(str(number), "N")

    men = person("men", role("head", department("MVD", "M")))
    unused = answer(men, mv.NOBODY)
    assert copy.strings(language)["need_not_covered"] in unused
    for stranger in (mv.OUTSIDE, mv.CLOSED, mv.IN_F1):  # two of another programme, one woman
        assert answer(men, stranger) == unused
    assert answer(men, mv.FITS_ANY) != unused
    # Only who looks at everybody, on both sides, is told that nobody has the number.
    half = person("half", role("vice_dean", college("M")))
    whole = person("whole", role("vice_dean", college()))
    assert copy.strings(language)["need_not_covered"] in answer(half, mv.NOBODY)
    assert copy.strings(language)["need_unknown"] in answer(whole, mv.NOBODY)


def test_a_second_role_as_an_advisor_adds_no_name(world):
    """The page is for programmes: their one student of another programme is counted."""
    mv.Student.objects.filter(student_id=mv.OUTSIDE).update(advisor_id=ADVISOR)
    roles = (role("general_advisor", department("MVD")), role("advisor"))
    page = read(person("both", *roles, advisor_id=ADVISOR), m1(world), all="1")
    assert str(mv.OUTSIDE) not in str(page) and "1 student" in words(page.select_one(".mv-others"))


def test_the_roles_cost_at_most_two_questions_more(settings, world):
    def questions(user: User, address: str) -> int:
        client = client_of(user)
        client.get(address)  # whatever is kept in memory is there for both
        with CaptureQueriesContext(connection) as seen:
            assert client.get(address).status_code == 200
        return len(seen)

    settings.ACCESS_ROLES_ENABLED = False
    before = mv.staff_user("former", "GENERAL_ACADEMIC_ADVISOR", departments=f"{mv.OWN},{mv.OWN_2}")
    then = [questions(before, address) for address in (LIST, m1(world))]
    settings.ACCESS_ROLES_ENABLED = True
    now = person("head", role("head", department("MVD")), role("advisor"), advisor_id=ADVISOR)
    for address, asked in zip((LIST, m1(world)), then, strict=True):
        assert questions(now, address) <= asked + 2, address


def test_the_mri_page_has_no_link_to_them(world):
    page = client_of(person("head", role("head", department("MVD")))).get(
        reverse("timetable_workspace_mri_page")
    )
    assert page.status_code == 200 and LIST not in page.content.decode()
