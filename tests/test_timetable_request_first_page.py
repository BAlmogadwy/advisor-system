"""What students ask for, in the main numbers, on the first page of whoever is in charge (`/`).

Who reads it; that the numbers are those of the page of sums, for every kind of reader, and that
each opens the very requests it counted; what stands under them; and that nothing of it can take
the first page down or make it slow. The page of sums itself is tested in
`test_timetable_request_demand_pages`, and how the first page looks in a browser in
`test_timetable_request_demand_browser`.
"""

from __future__ import annotations

import logging
import re

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core import views
from core.models import (
    CourseNeed,
    ProgrammeRequirement,
    Student,
    TermSection,
    TimetableRequest,
    TimetableRequestChange,
)
from core.services import timetable_request_demand as demand
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN
from tests import timetable_request_support as tr
from tests.access_kit import college as whole
from tests.access_kit import department as of
from tests.access_kit import person, role
from tests.request_demand_support import (
    LIST,
    NO,
    RUNNING,
    SECRET_NAME,
    SUMS,
    Part,
    _Reader,
    add,
    advisors,
    college,
    head,
    need,
    random_college,
    read_page,
    section,
    send,
    somebody,
    student,
    ten_students,
    uploaded,
    vice_dean,
)
from tests.test_timetable_request_demand_pages import READERS, requests_opened

pytestmark = pytest.mark.django_db

HOME = "/"
UPLOAD = "/ops/sections-import/"
KEYS = ["waiting", "final", "long", "short", "needing"]


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    settings.ACCESS_ROLES_ENABLED = True
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)
    college()


@pytest.fixture(name="advisors")
def _advisors():
    return advisors()


@pytest.fixture(name="sent")
def _sent(advisors):
    ten_students()


def html_of(client: Client, language: str = "en", address: str = HOME) -> str:
    answer = client.get(address, headers={"accept-language": language})
    assert answer.status_code == 200, answer.status_code
    return answer.content.decode()


def band(client: Client, language: str = "en") -> Part | None:
    """What stands about requests on somebody's first page, None where there is nothing."""
    found = re.findall(
        r'<section [^>]*id="dccAsks".*?</section>', html_of(client, language), re.DOTALL
    )
    assert len(found) < 2
    if not found:
        return None
    reader = _Reader()
    reader.feed(found[0])
    assert len(reader.open) == 1, "a piece of it is never closed"
    return reader.open[0]


def figures(part: Part) -> dict[str, tuple[str, str, str]]:
    """Each number with its note and where it leads, '' where it leads nowhere."""
    found = {}
    for one in part.all():
        if "data-key" in one.attributes:
            (value,), (note,) = one.all("strong"), one.all("span", class_="db-fig-n")
            found[one.attributes["data-key"]] = (
                value.words,
                note.words,
                one.attributes.get("href", ""),
            )
    return found


def says(part: Part, name: str) -> str:
    return next((one.words for one in part.all(id=name)), "")


# ── who reads it ─────────────────────────────────────────────────


@pytest.mark.parametrize("roles", [False, True], ids=["older-roles", "roles"])
def test_whoever_is_in_charge_of_programmes_reads_it_first(settings, sent, advisors, roles):
    settings.ACCESS_ROLES_ENABLED = roles
    if roles:
        read_it = [
            person("a.head", role("head", of("CS"))),
            person("a.general", role("general_advisor", of("IS"))),
            person("a.vice.dean", role("vice_dean", whole())),
            User.objects.get(username="the-superuser"),
        ]
        without = [advisors.omar]
        elsewhere = [
            person("exams", role("exam_committee", whole())),
            person("tables", role("timetable_committee", of("CS"))),
        ]
    else:
        read_it = [
            tr.staff_user("a.general", ROLE_GENERAL_ADVISOR, departments="CS,CS2"),
            tr.staff_user("an.admin", ROLE_SUPER_ADMIN),
        ]
        without = [tr.staff_user("an.advisor", ROLE_ADVISOR, advisor_id="9001")]
        elsewhere = []

    for user in read_it:
        html = html_of(tr.client_of(user))
        assert band(tr.client_of(user)) is not None, user
        # Under what waits today, and before what stands beside the work.
        places = ['id="overview"', 'class="ov-needs"', 'id="dccAsks"', 'class="work-side"']
        found = [html.index(place) for place in places]
        assert found == sorted(found)
    for user in without:
        # An advisor's own requests are on their list, which the menu counts.
        assert band(tr.client_of(user)) is None, user
    for user in elsewhere:
        assert tr.client_of(user).get(HOME).status_code == 302


def test_an_account_without_a_programme_reads_nothing(settings, sent):
    settings.ACCESS_ROLES_ENABLED = False
    assert band(tr.client_of(tr.staff_user("nobody", ROLE_GENERAL_ADVISOR))) is None


@pytest.mark.parametrize("language", ["en", "ar"])
def test_switched_off_there_is_nothing(settings, sent, language):
    client = head()
    assert band(client, language) is not None
    settings.TIMETABLE_REQUESTS_ENABLED = False
    assert band(client, language) is None


# ── the numbers ──────────────────────────────────────────────────


def test_the_numbers_of_a_head_as_somebody_counted_them(sent):
    found = band(head())
    of_ours = f"{LIST}?tab=open&department=CS"
    assert figures(found) == {
        "waiting": ("6", "of 8 requests this term, 1 withdrawn", of_ours),
        "final": ("1", "among those waiting", f"{of_ours}&final=1"),
        "long": ("2", "the oldest came 5 days ago", f"{of_ours}&long=1"),
        "short": (
            "4",
            "in 2 sections, for open requests, where the numbers are known",
            f"{SUMS}#rqdCourses",
        ),
        # Student 6 was told that the section is full, and stands in no request that is open.
        "needing": ("1", "in 1 course, without an open request", f"{SUMS}#rqdCourses"),
    }
    assert list(figures(found)) == KEYS
    assert "Our students waiting" in found.words and "Seats short in our courses" in found.words
    assert found.words.startswith("What students ask for Computer Science Term 2, 1448 ")
    assert found.links["Open the full page"] == SUMS


@pytest.mark.parametrize("who", [*READERS, "older-general-advisor"])
@pytest.mark.parametrize("language", ["en", "ar"])
def test_they_are_the_numbers_of_the_page_of_sums(settings, advisors, who, language):
    random_college(len(who) + 1, 45, ("9001", "9002", "9003", "9999", ""))
    if who in READERS:
        client = somebody(who, *READERS[who])
    else:
        settings.ACCESS_ROLES_ENABLED = False
        client = tr.client_of(tr.staff_user(who, ROLE_GENERAL_ADVISOR, departments="CS,CS2,IS"))
    page = read_page(client, SUMS, language)
    found = band(client, language)
    ours = {key: value for key, (value, _note, _link) in figures(found).items()}
    there = {key: value for key, (value, _note) in page.figures.items()}
    assert ours == {key: there[key] for key in KEYS} and int(ours["waiting"]) > 3
    # That page has one more, which takes a check of each request.
    assert list(there) == [*KEYS, "ready"]
    # Those of the requests are called the same and open the same list.
    called = [one.words for one in found.all("span", class_="db-fig-k")]
    assert [one.words for one in page.part("rqdFigures").all("dt")][:3] == called[:3]
    links = [link for _value, _note, link in figures(found).values()][:3]
    opened = page.part("rqdFigures").links
    assert [opened.get(label, "") for label in called[:3]] == links


@pytest.mark.parametrize("who", [*READERS, "older-general-advisor"])
def test_each_number_opens_the_requests_it_counted(settings, advisors, who):
    random_college(len(who) + 2, 60, ("9001", "9002", "9003", "9999", ""))
    # What is open for another term is in no number, so it is behind no link either; nor is what
    # a head's own student of another department sent.
    section("CS211", "M9", term=RUNNING, programmes=("CS",))
    for number in range(101, 104):
        student(number, advisor="9001", final=True)
        send(number, add("CS211", "M9"), term=RUNNING, days=9)
    if who in READERS:
        client = somebody(who, *READERS[who])
    else:
        settings.ACCESS_ROLES_ENABLED = False
        client = tr.client_of(tr.staff_user(who, ROLE_GENERAL_ADVISOR, departments="CS,CS2,IS"))
    opened = 0
    for key, (value, _note, link) in figures(band(client)).items():
        if key in ("short", "needing") or value == "0":
            continue
        assert requests_opened(client, link) == (int(value), int(value)), (key, link)
        opened += 1
    assert opened == 3


def test_a_head_who_also_advises_elsewhere_counts_the_department_alone(advisors):
    """The list holds their own students too; what a number of the page counted does not."""
    section("CS211", "M1", programmes=("CS", "IS"))
    student(NO + 1, "CS")
    student(NO + 2, "IS", advisor="9007")
    send(NO + 1, add("CS211", "M1"))
    send(NO + 2, add("CS211", "M1"))
    both = person("both", role("head", of("CS"), of("COE")), role("advisor"), advisor_id="9007")
    client = tr.client_of(both)
    value, _note, link = figures(band(client))["waiting"]
    assert (value, link) == ("1", f"{LIST}?tab=open&counted=1")
    assert requests_opened(client, link) == (1, 1)
    everything = read_page(client, LIST, tab="open")
    assert everything.says("ttrTab-open").endswith("2")
    # What narrows the list is named there, and can be taken off.
    page = read_page(client, link)
    assert page.says("ttrFilters").startswith("Term 2, 1448")
    (off,) = page.part("ttrFilters").all("a")
    assert off.attributes["href"] == "?tab=open"
    assert page.part("ttrBack").attributes["href"] == SUMS


def test_an_advisors_address_cannot_narrow_their_list_that_way(sent, advisors):
    client = tr.client_of(advisors.omar)
    assert read_page(client, LIST, counted="1").part("ttrFilters") is None


def test_a_number_of_nobody_opens_nothing(advisors):
    section("CS211", "M1", 30, 10, programmes=("CS",))
    student(NO + 1)
    send(NO + 1, add("CS211", "M1"))
    assert figures(band(head())) == {
        "waiting": ("1", "of 1 request this term", f"{LIST}?tab=open&department=CS"),
        "final": ("0", "among those waiting", ""),
        "long": ("0", "the oldest came today", ""),
        "short": ("0", "for open requests", ""),
        "needing": ("0", "", ""),
    }


def test_the_courses_asked_for_are_those_of_the_page_of_sums(sent):
    """The same courses in the same order with the same numbers, and each opens its sections."""
    for client in (head(), vice_dean()):
        page = read_page(client, SUMS)
        (table,) = band(client).all("table")
        rows = [
            [cell.words for cell in row.all() if cell.tag in ("th", "td")]
            for row in table.all("tr", class_="db-go")
        ]
        there = page.cells("rqdCourses")[: len(rows)]
        assert rows and [[row[0], *row[2:]] for row in rows] == [
            # Its page also parts the number into who wants in and who wants another section.
            [code, asking.split()[0], *rest]
            for code, _name, asking, *rest in there
        ]
        code = rows[0][0]
        opened = read_page(client, table.links[code])
        assert opened.says("rqdCourseName").startswith(code)


@pytest.mark.parametrize(
    ("language", "name"), (("en", "Data & Ethics"), ("ar", "البيانات & الأخلاقيات"))
)
def test_a_course_is_named_with_its_own_signs(sent, language, name):
    ProgrammeRequirement.objects.update(course_name="DATA & ETHICS")
    TimetableRequestChange.objects.update(
        course_name="DATA & ETHICS", course_name_ar="البيانات & الأخلاقيات"
    )
    found = band(head(), language).all("td", class_="ov-c-name")
    assert {one.words for one in found} == {name}


def test_it_names_no_student(sent):
    for client in (head(), vice_dean()):
        words = band(client).words
        assert SECRET_NAME not in words and not re.search(r"\b\d{7}\b", words)


# ── what stands under them ───────────────────────────────────────


def test_the_course_that_needs_seats_most_is_named_and_opens_its_sections(sent):
    # 1, 2 and 8 want into M1 and 3 leaves it; 4 and 9 want into F1; no seat is free in either.
    for client in (head(), vice_dean()):
        (line,) = band(client).all(id="dccAsksFirst")
        assert line.words == "Most seats short: CS323, 4 seats in 2 sections."
        address = line.links["CS323"]
        assert address == f"{SUMS}?department=CS&course=CS323#rqdCourse"
        page = read_page(client, address)
        assert page.says("rqdCourseName").startswith("CS323") and page.part("rqdCourse")
    # Somebody who has the women's side alone reads of that side.
    line = "Most seats short: CS323 (women), 2 seats in 1 section."
    assert says(band(vice_dean("F")), "dccAsksFirst") == line


def test_the_most_is_the_most_of_the_page_of_sums_and_one_side_is_named_for_a_need_of_one_side(
    sent,
):
    # Three seats short in one section are more than CS323 needs on either side, and fewer than it
    # needs in all, which is what its line on the page of sums says.
    section("CS211", "M2", 20, 20, programmes=("CS",))
    for number in (21, 22, 23):
        student(NO + number)
        send(NO + number, add("CS211", "M2"))
    short = {row[0]: row[4] for row in read_page(head(), SUMS).cells("rqdCourses")}
    assert short == {"CS323": "4", "CS211": "3"}
    line = "Most seats short: CS323, 4 seats in 2 sections."
    assert says(band(head()), "dccAsksFirst") == line
    # As many as CS323: neither is the most. One more: all of it is on the side of the men.
    for number, line in (
        (24, "Most in open requests: CS323, 6 students from 3 departments."),
        (25, "Most seats short: CS211 (men), 5 seats in 1 section."),
    ):
        student(NO + number)
        send(NO + number, add("CS211", "M2"))
        assert says(band(head()), "dccAsksFirst") == line


def test_two_courses_that_need_as_many_seats_leave_the_line_to_the_one_asked_for_most(sent):
    # Two seats short on each side in CS323, and now in CS211 too.
    for side in "MF":
        section("CS211", f"{side}2", 20, 20, programmes=("CS",))
        for number in (21, 22):
            sid = NO + number + 10 * (side == "F")
            student(sid, side=side)
            send(sid, add("CS211", f"{side}2"))
    # 1, 2, 4, 8 and 9 want into CS323, and 3 to another section of it.
    assert says(band(head()), "dccAsksFirst") == (
        "Most in open requests: CS323, 6 students from 3 departments."
    )
    # Over several departments the final term is told, as on their page of sums.
    assert says(band(vice_dean()), "dccAsksFirst") == (
        "Most in open requests: CS323, 6 students, 2 of them in their final term."
    )


def test_among_equals_no_course_is_named(advisors):
    """What is said of one holds only where it has more than every other."""
    for number, code in ((1, "CS211"), (2, "CS323")):
        section(code, "M1", programmes=("CS",))
        student(NO + number)
        send(NO + number, add(code, "M1"))
    assert says(band(head()), "dccAsksFirst") == ""
    student(NO + 3)
    send(NO + 3, add("CS323", "M1"))
    assert says(band(head()), "dccAsksFirst") == "Most in open requests: CS323, 2 students."


def test_the_course_in_which_most_find_no_seat_is_named_too(sent):
    line = "dccAsksNeeded"
    # In one course one of them, who was told that its section is full.
    assert says(band(head()), line) == "Most without a seat: CS211 (men), 1 student."
    section("CS340", "F1", 25, 25, programmes=("CS",))
    for number, side in ((21, "F"), (22, "F"), (23, "M")):
        student(NO + number, side=side)
        need(NO + number, "CS340")
    for client in (head(), vice_dean()):
        (needed,) = band(client).all(id=line)
        assert needed.words == "Most without a seat: CS340, 3 students."
        page = read_page(client, needed.links["CS340"])
        assert page.says("rqdCourseName").startswith("CS340") and page.part("rqdCourse")
        # What it needs in seats is said of the course that others ask for.
        assert says(band(client), "dccAsksFirst").startswith("Most seats short: CS323")
    assert says(band(head("F")), line) == "Most without a seat: CS340 (women), 2 students."
    # One in each of two courses: neither has the most.
    assert says(band(head("M")), line) == ""


def test_who_waits_for_an_advisor_who_never_signed_in_is_told(sent):
    # Amina, who never signed in, advises 3 (of CS2) and 4 (of CS).
    line = (
        "Waiting for advisors who have not signed in yet: 2 students. The department can answer"
        " them."
    )
    assert says(band(head()), "dccAsksNever") == line
    assert says(band(vice_dean()), "dccAsksNever") == line
    assert read_page(head(), SUMS).says("rqdNever") == line
    User.objects.filter(username="amina").update(last_login="2026-11-01T08:00:00Z")
    assert says(band(head()), "dccAsksNever") == ""


def test_the_seats_line_says_from_which_day_the_numbers_are(sent):
    undated = (
        "Seats: the numbers on file here. The day they were read is not recorded, so the portal"
        " may differ."
    )
    assert says(band(head()), "dccAsksSeats") == undated
    uploaded("M", "2026-12-20T08:00:00+00:00")
    uploaded("F", "2026-12-20T09:00:00+00:00")
    said = says(band(head()), "dccAsksSeats")
    assert said.startswith("Seats: the college page uploaded on 20 December.")
    # And the page of sums says the same of them.
    assert said in read_page(head(), SUMS).root.words
    # There is nothing to upload then, also for whoever could.
    superuser = tr.client_of(User.objects.get(username="the-superuser"))
    assert says(band(superuser), "dccAsksSeats") == said


def test_without_seat_numbers_the_way_to_them_is_shown_to_whoever_can_go_it(sent):
    TermSection.objects.update(available_capacity=None, registered_count=None)
    unknown = (
        "No seat numbers yet. They come from the portal's page of sections, once it is uploaded."
    )
    for client in (head(), vice_dean()):
        found = band(client)
        assert figures(found)["short"] == ("–", "no seat numbers yet", "")
        assert says(found, "dccAsksSeats") == unknown
        assert UPLOAD not in found.links.values()
        # Without a number the line above it names the course asked for most.
        assert says(found, "dccAsksFirst").startswith("Most in open requests: CS323, 6 students")
    superuser = tr.client_of(User.objects.get(username="the-superuser"))
    assert says(band(superuser), "dccAsksSeats") == f"{unknown} Upload it"
    assert band(superuser).links["Upload it"] == UPLOAD
    assert superuser.get(UPLOAD).status_code == 200


def test_before_the_first_request_there_is_one_quiet_line(advisors):
    for client in (head(), vice_dean()):
        found = band(client)
        assert figures(found) == {}
        assert found.words.startswith("What students ask for ")
        assert found.words.endswith(
            " Open the full page No student has sent a timetable request for this term yet."
            " What they ask for is added up here as it comes."
        )


def test_what_is_open_for_another_term_is_told_apart(advisors):
    section("CS323", "M1", term=RUNNING, programmes=("CS",))
    student(NO + 1)
    send(NO + 1, add("CS323", "M1"), term=RUNNING)
    line = "Still open for another term, and not counted here: 1 request."
    assert says(band(head()), "dccAsksElsewhere") == line
    assert figures(band(head())) == {}


# ── the page it stands on ────────────────────────────────────────


def test_a_failure_costs_the_numbers_and_never_the_page(sent, monkeypatch, caplog):
    client = head()

    def broken(*_given, **_more):
        raise RuntimeError("the count is broken")

    monkeypatch.setattr(views, "first_page", broken)
    with caplog.at_level(logging.ERROR, logger="core.views"):
        html = html_of(client)
    assert "dccAsks" not in html and 'id="overview"' in html
    (told,) = [one for one in caplog.records if one.name == "core.views"]
    assert "timetable requests" in told.getMessage() and told.exc_info


def test_the_requests_are_not_checked_one_by_one_for_it(sent, monkeypatch):
    """That is what makes the page of sums dear, and this is the page everybody lands on."""

    def refused(*_given, **_more):
        raise AssertionError("a check of the requests ran")

    monkeypatch.setattr(demand.checks, "check_many", refused)
    monkeypatch.setattr(demand, "in_the_way", refused)
    waiting = [figures(band(client))["waiting"][0] for client in (head(), vice_dean())]
    assert waiting == ["6", "8"]


def test_it_costs_the_same_for_a_few_requests_and_for_many(settings, advisors):
    def asked(client: Client) -> int:
        band(client)
        with CaptureQueriesContext(connection) as captured:
            assert band(client) is not None
        return len(captured)

    readers = [head(), vice_dean()]
    counted = []
    for students in (12, 80):
        TimetableRequest.objects.all().delete()
        TermSection.objects.all().delete()
        Student.objects.all().delete()
        CourseNeed.objects.all().delete()
        random_college(7, students, ("9001", "9002", "9003"))
        counted.append([asked(client) for client in readers])
    few, many = counted
    settings.TIMETABLE_REQUESTS_ENABLED = False
    without = []
    for client in readers:
        client.get(HOME)
        with CaptureQueriesContext(connection) as captured:
            client.get(HOME)
        without.append(len(captured))
    # Two are asked only where somebody finds no section of a course.
    assert all(b <= a + 2 for a, b in zip(few, many, strict=True)), (few, many)
    assert all(n - bare <= 29 for n, bare in zip(many, without, strict=True)), (many, without)


@pytest.mark.parametrize("numbers", ["known", "unknown", "nothing"])
def test_in_arabic_it_is_arabic(sent, numbers):
    if numbers == "unknown":
        TermSection.objects.update(available_capacity=None, registered_count=None)
    if numbers == "nothing":
        TimetableRequest.objects.all().delete()
    superuser = tr.client_of(User.objects.get(username="the-superuser"))
    for client in (head(), vice_dean(), superuser):
        found = band(client, "ar")
        words = found.words
        # Codes stay as they are written, and the name of a course as it is on file; every other
        # word is Arabic.
        on_file = " ".join(one.words for one in found.all("td", class_="ov-c-name"))
        latin = {"CS211", "CS323", *re.findall(r"[A-Za-z]+[0-9]*", on_file)}
        assert set(re.findall(r"[A-Za-z][A-Za-z0-9]*", words)) <= latin, words
        assert "ما يطلبه الطلاب" in words and "فتح الصفحة كاملة" in words
    if numbers == "known":
        assert says(band(head(), "ar"), "dccAsksFirst") == (
            "أكبر نقص في المقاعد: CS323، 4 مقاعد في شعبتين."
        )


def test_section_planning_leads_to_what_students_ask_for(settings, sent, advisors):
    planning = reverse("section_plan_page")
    found = re.search(r'<a [^>]*id="spAsked"[^>]*href="([^"]+)"', html_of(head(), address=planning))
    assert found and found[1] == SUMS
    settings.TIMETABLE_REQUESTS_ENABLED = False
    assert "spAsked" not in html_of(head(), address=planning)
