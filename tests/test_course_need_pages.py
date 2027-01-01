"""Where a student says that they need a course, and where they read of it later: the page of the
course, the page of a request that was answered, "My requests" and the home page.

When it is taken and what stands is `test_course_needs`. The helpers that read a page are those of
`test_course_sections`."""

from __future__ import annotations

from datetime import timedelta

import pytest
from bs4 import BeautifulSoup, Tag
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AuditLog,
    CourseNeed,
    Department,
    Programme,
    TermSectionMeeting,
    TimetableRequest,
)
from core.services import course_need_page, course_needs, course_sections, registration_day
from core.services import timetable_request_copy as copy
from core.services.course_needs import NeedRefused, say, standing
from core.services.rate_limit import CONVERSATION, LIMITS
from core.services.readable_names import course_name
from core.services.real_sections import Term
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.test_course_sections import behind, page_of, read, request_of, said, soup

pytestmark = pytest.mark.django_db
LANGUAGES = pytest.mark.parametrize("language", ["en", "ar"])
TERM = Term(sp.YEAR, sp.TERM)
NO_SECTION, SECTIONS = "SP213", "SP211"


@pytest.fixture(autouse=True)
def _switches(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)


@pytest.fixture
def world():
    return sp.build_world()


@pytest.fixture
def people(world):
    return tr.make_people()


def words(key: str, language: str = "en", **params: object) -> str:
    return said(course_need_page.text(key, language, **params))


def full(world, *labels: str) -> None:
    sp.upload_seats()
    for label in labels:
        sp.seats(world.sections[SECTIONS, label], 30, 30)


def today(language: str = "en") -> str:
    return said(copy.day_html(timezone.localdate(), language))


def client(language: str = "en"):
    return sp.student_client(headers={"accept-language": language})


def need_of(page: BeautifulSoup) -> Tag | None:
    return page.select_one("#cdSections #cdNeed")


def lines(part: Tag) -> list[str]:
    return [read(line) for line in part.select("p")]


def news(part: Tag) -> str:
    """What stands out."""
    return read(part.select_one("strong"))


def press(part: Tag, language: str = "en"):
    """The one button of the block, pressed as a browser would."""
    (form,) = part.select("form")
    assert form["method"] == "post"
    fields = {field["name"]: field.get("value", "") for field in form.select("input")}
    return client(language).post(form["action"], fields)


# ── on the page of the course ────────────────────────────────────────────────


@LANGUAGES
def test_a_course_without_a_section_offers_to_say_that_it_is_needed(world, language):
    page = page_of(NO_SECTION, language)
    part = need_of(page)
    # The list above says already that there is no section.
    assert course_sections.text("none", language) in read(page.select_one("#cdSections"))
    college = course_need_page.text("college", language)
    (button,) = part.select(".btn")
    assert read(button) == words("say", language) and "btn-primary" in button["class"]
    # Who sees it, behind the sign; what it is not, where nobody can miss it.
    assert not lines(part)
    assert behind(part, "cdNeedAbout") == words("what_it_does", language, Department=college)
    assert read(part.select_one("form small")) == words("what_it_is_not", language)
    # The planner can do nothing with it.
    planner = reverse("student_course_to_planner", args=[NO_SECTION])
    assert not page.select(f'form[action="{planner}"]')


@LANGUAGES
def test_a_course_with_full_sections_says_so_first(world, language):
    full(world, "M1", "M2")
    page = page_of(SECTIONS, language)
    part = need_of(page)
    assert [news(part)] == lines(part) == [words("lead_ALL_FULL", language)]
    assert "btn-primary" in part.select_one("button")["class"]
    # A plan can still be made with it, for the day a seat is free. That is not the main thing now.
    planner = reverse("student_course_to_planner", args=[SECTIONS])
    (button,) = page.select(f'form.cd-actions[action="{planner}"] button')
    assert "btn-outline-secondary" in button["class"]


@LANGUAGES
def test_where_no_seat_is_known_the_button_does_not_stand_out(world, language):
    page = page_of(SECTIONS, language)
    part = need_of(page)
    assert lines(part) == [words("lead_SEATS_UNKNOWN", language)]
    assert not news(part) and "btn-outline-secondary" in part.select_one("button")["class"]
    assert "btn-primary" in page.select_one("form.cd-actions button")["class"]


@pytest.mark.parametrize(("language", "name"), [("en", "Computer Science"), ("ar", "علوم الحاسب")])
def test_the_department_that_teaches_the_course_is_named(world, language, name):
    home, _ = Department.objects.update_or_create(
        code="CS", defaults={"name": "Computer Science", "name_ar": "علوم الحاسب"}
    )
    Programme.objects.update_or_create(
        code="CS", defaults={"name": "CS", "name_ar": "CS", "department": home}
    )
    sp.add_course("CS999", name="LOGIC")
    reader = said(copy.text("department_named_first", language, name=copy.name_html(name)))
    offered = behind(need_of(page_of("CS999", language)), "cdNeedAbout")
    assert offered == words("what_it_does", language, Department=reader)
    say(sp.SID, "CS999")
    assert reader in lines(need_of(page_of("CS999", language)))[0]


@LANGUAGES
def test_it_is_said_with_one_press_and_taken_back_with_another(world, language):
    response = press(need_of(page_of(NO_SECTION, language)), language)
    course = reverse("student_course_detail_page", args=[NO_SECTION])
    assert (response.status_code, response.url) == (302, f"{course}#cdNeed")

    part = need_of(page_of(NO_SECTION, language))
    college = course_need_page.text("college", language)
    said_so = words("said", language, day=today(language), Department=college)
    assert lines(part) == [f"{said_so} {words('keep_looking', language)}"]
    assert read(part.select_one("button")) == words("take_back", language)
    assert "btn-outline-secondary" in part.select_one("button")["class"]

    response = press(part, language)
    assert (response.status_code, response.url) == (302, f"{course}#cdNeed")
    again = need_of(page_of(NO_SECTION, language))
    assert read(again.select_one("button")) == words("say", language)


@LANGUAGES
def test_once_a_seat_is_free_the_student_reads_where(world, language):
    full(world, "M1", "M2")
    say(sp.SID, SECTIONS)
    sp.seats(world.sections[SECTIONS, "M2"], 30, 28)
    part = need_of(page_of(SECTIONS, language))
    where = f"{words('seat_now', language, sections='M2')} {words('register', language)}"
    assert news(part) == lines(part)[0] == where and len(lines(part)) == 2
    # Which is where the student is to look, whatever is said of a seat here.
    assert ("university portal" if language == "en" else "بوابة الجامعة") in where
    assert words("keep_looking", language) not in read(part)
    assert read(part.select_one("button")) == words("take_back", language)


@LANGUAGES
def test_after_an_answer_that_the_section_is_full(people, language):
    case = tr.sent_request(SECTIONS)
    assert need_of(page_of(SECTIONS, language)) is None, "the open request asks for it"
    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")

    college = course_need_page.text("college", language)
    part = need_of(page_of(SECTIONS, language))
    told = words("answered_full", language, reference=case.reference, Department=college)
    assert lines(part) == [f"{told} {words('keep_looking', language)}"]
    # The page of the request says it too, with the way to where it can be taken back.
    (note,) = request_of(case, language).select("p[data-need]")
    still = words("still", language, course=SECTIONS, Department=college)
    assert read(note) == f"{still} {words('see_course', language)}"
    address = f"{reverse('student_course_detail_page', args=[SECTIONS])}#cdNeed"
    assert note.select_one("a")["href"] == address

    assert press(part, language).status_code == 302
    assert not request_of(case, language).select("p[data-need]")


def test_an_answer_of_another_term_leaves_no_note(people):
    """The department counts who needs a course in the term that is being planned."""
    case = tr.sent_request(SECTIONS)
    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    assert request_of(case).select("p[data-need]")
    TimetableRequest.objects.update(term="2")
    assert not request_of(case).select("p[data-need]")


def test_an_answer_about_something_else_leaves_no_note(people):
    case = tr.sent_request(SECTIONS)
    say(sp.SID, NO_SECTION)
    assert not request_of(case).select("p[data-need]")
    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:LATER")
    assert not request_of(case).select("p[data-need]")


@pytest.mark.parametrize("code", ["SP201", "SP301", "SP302", "SP401", "SP101", "SPE1", "ZZ999"])
def test_nothing_is_offered_for_a_course_they_could_not_plan_now(world, code):
    assert page_of(code).select_one("#cdNeed") is None


def test_nothing_is_offered_while_a_seat_is_free_or_the_term_is_not_here(world):
    full(world, "M1")
    assert need_of(page_of(SECTIONS)) is None
    sp.TermSectionMeeting.objects.all().delete()
    page = page_of(NO_SECTION)
    assert need_of(page) is None
    assert said(course_sections.text("none_published", "en")) in read(
        page.select_one("#cdSections")
    )


def test_a_section_whose_times_are_not_here_is_not_said_to_be_missing(world):
    sp.add_section(NO_SECTION, "M1", ())
    page = page_of(NO_SECTION)
    assert said(course_sections.text("none_timed", "en")) in read(page.select_one("#cdSections"))
    assert lines(need_of(page))[0] == words("lead_SEATS_UNKNOWN")


@pytest.mark.parametrize("switch", ["TIMETABLE_REQUESTS_ENABLED", "TIMETABLE_REQUESTS_ACCEPTING"])
def test_nothing_is_offered_where_requests_are_not_taken(world, settings, switch):
    setattr(settings, switch, False)
    assert need_of(page_of(NO_SECTION)) is None


@LANGUAGES
def test_a_row_that_any_of_several_courses_fills_is_no_course_to_need(world, language):
    """Nobody is counted for it, and the student reads why a section is not all there is."""
    sp.add_course("SPU1", name="UNIVERSITY ELECTIVE I", hours=2, kind="University Elective")
    part = need_of(page_of("SPU1", language))
    assert lines(part) == [said(course_need_page.refusal("ANY_OF_SEVERAL", language))]
    assert part["data-state"] == "withheld" and not part.select("form, button")
    # The planner has it in its list and does not lead there.
    space = planner(language)
    assert {"SPU1", NO_SECTION} <= {row["course_code"] for row in space["catalog"]}
    assert in_the_list(space, language) == {NO_SECTION: "say"}


@LANGUAGES
def test_after_the_last_day_nobody_is_sent_to_a_free_seat(world, language):
    full(world, "M1", "M2")
    say(sp.SID, SECTIONS)
    sp.seats(world.sections[SECTIONS, "M2"], 30, 28)
    assert news(need_of(page_of(SECTIONS, language))) and len(listed(language)[0]["says"]) == 2
    yesterday = timezone.localdate() - timedelta(days=1)
    registration_day.set_day(TERM, yesterday)
    part = need_of(page_of(SECTIONS, language))
    college = course_need_page.text("college", language)
    since = words("said", language, day=today(language), Department=college)
    assert lines(part) == [f"{since} {said(copy.last_day_text(yesterday, language))}"]
    assert not news(part) and read(part.select_one("button")) == words("take_back", language)
    (row,) = listed(language)
    assert row["says"] == [words("mine_said", language, day=today(language))]
    assert lines(list_of(language))[-1] == row["says"][0], "nor is there a word about the numbers"


@LANGUAGES
def test_after_the_last_day_there_is_no_button_but_for_taking_it_back(world, language):
    say(sp.SID, NO_SECTION)
    yesterday = timezone.localdate() - timedelta(days=1)
    registration_day.set_day(TERM, yesterday)
    assert need_of(page_of(NO_SECTION, language)).select("button")
    part = need_of(page_of(SECTIONS, language))
    assert lines(part) == [said(copy.last_day_text(yesterday, language))]
    assert not part.select("form, button")


@LANGUAGES
def test_at_the_most_the_page_says_where_the_others_are(world, language, monkeypatch):
    monkeypatch.setattr(course_needs, "MOST_AT_ONCE", 3)
    for code in (NO_SECTION, SECTIONS, "SP212"):
        say(sp.SID, code)
    sp.name_elective("EL900")
    part = need_of(page_of("EL900", language))
    (line,) = lines(part)
    assert {"en": "of 3 courses", "ar": "إلى 3 مقررات"}[language] in line
    assert not part.select("form, button")
    address, _, place = part.select_one("a")["href"].partition("#")
    listed = soup(client(language).get(address)).select_one(f"#{place}")
    assert len(listed.select("li")) == 3


# ── a press that is not taken ────────────────────────────────────────────────


@LANGUAGES
@pytest.mark.parametrize("code", list(course_need_page.REFUSED))
def test_a_press_that_is_not_taken_says_why_and_leads_back(world, monkeypatch, code, language):
    registration_day.set_day(TERM, timezone.localdate())

    def refuse(*_args):
        raise NeedRefused(code)

    monkeypatch.setattr(course_needs, "say", refuse)
    response = client(language).post(reverse("student_course_need", args=[NO_SECTION]))
    assert response.status_code == 409
    page = BeautifulSoup(response.content.decode(), "html.parser")
    card = page.select_one(".cd-layout .cd-top")
    heading = {"en": "The request was not carried out", "ar": "تعذّر تنفيذ الطلب"}
    assert read(card.select_one("h2")) == heading[language]
    sentence = read(card.select_one("p"))
    assert sentence == said(course_need_page.refusal(code, language)) and "{" not in sentence
    back = card.select_one(".cs-note a")
    assert back["href"] == reverse("student_course_detail_page", args=[NO_SECTION])


def test_a_press_from_an_old_page_is_judged_by_what_holds_now(world):
    part = need_of(page_of(SECTIONS))
    full(world, "M1")
    response = press(part)
    assert response.status_code == 409 and not CourseNeed.objects.exists()
    assert "There is a free seat" in response.content.decode()


def test_pressed_without_end_it_is_refused_in_words(world):
    address = reverse("student_course_need", args=[NO_SECTION])
    browser = client("ar")
    for _ in range(LIMITS[CONVERSATION][0]):
        assert browser.post(address).status_code == 302
    response = browser.post(address)
    assert response.status_code == 429 and response["Retry-After"]
    assert "لقد أرسلت طلبات كثيرة" in response.content.decode()


@pytest.mark.parametrize("name", ["student_course_need", "student_course_need_back"])
def test_only_a_student_who_is_signed_in_can_press_and_only_press(people, name):
    from django.test import Client

    address = reverse(name, args=[NO_SECTION])
    assert client().get(address).status_code == 405
    assert Client().post(address).status_code == 302
    assert tr.client_of(people.advisor).post(address).status_code == 403
    assert not CourseNeed.objects.exists()


# ── among the requests ───────────────────────────────────────────────────────


def list_of(language: str = "en") -> Tag | None:
    page = soup(client(language).get(reverse("student_requests")))
    return page.select_one("#asks #ttrNeeds")


def listed(language: str = "en") -> list[dict[str, object]]:
    part = list_of(language)
    if part is None:
        return []
    assert read(part.select_one("h2 > span")) == words("mine_title", language)
    return [
        {
            "course": read(row.select_one("h3")),
            "to": row.select_one("h3 a")["href"],
            "says": lines(row),
        }
        for row in part.select("li")
    ]


@LANGUAGES
def test_the_courses_needed_are_listed_with_what_is_known_now(world, people, language):
    assert listed(language) == []
    case = tr.sent_request("SP212", any_section=["SP202"])
    tr.finish(case, people.advisor, SP212="NOT_POSSIBLE:FULL", SP202="DONE")
    full(world, "M1", "M2")
    say(sp.SID, SECTIONS)
    say(sp.SID, NO_SECTION)

    seats = said(course_sections.seats_line(timezone.localdate(), language))
    name = sp.COURSES[SECTIONS][language == "ar"]
    since = words("mine_said", language, day=today(language))
    found = {row["course"].split()[0]: row for row in listed(language)}
    assert list(found) == ["SP212", SECTIONS, NO_SECTION]
    assert found[SECTIONS] == {
        "course": f"{SECTIONS} {course_name(name)}",
        "to": f"{reverse('student_course_detail_page', args=[SECTIONS])}#cdNeed",
        "says": [since],
    }
    # SP212 has the seats that the section was made with, and by the page of today they count.
    assert found["SP212"]["says"] == [
        words("seat_now", language, sections="M1"),
        words("mine_answered", language, reference=case.reference),
    ]
    assert lines(list_of(language))[-1] == seats

    # A section is there now where there was none, and of its seats nothing is known.
    sp.seats(sp.add_section(NO_SECTION, "M1", sp.MON_WED_13), None, None)
    found = {row["course"].split()[0]: row for row in listed(language)}
    assert found[NO_SECTION]["says"] == [words("section_now", language), since]
    # Without news there is no number, and so no word about where numbers are from.
    course_needs.take_back(sp.SID, "SP212")
    course_needs.take_back(sp.SID, NO_SECTION)
    assert lines(list_of(language))[-1] == since


# ── the way there from the planner ────────────────────────────────────────


def planner(language: str = "en", sid: int = sp.SID) -> dict:
    """What the planner gets for its list, for a plan with nothing chosen yet."""
    student = sp.student_client(sid, headers={"accept-language": language})
    draft = student.get(reverse("student_planner_start")).url.rstrip("/").split("/")[-1]
    return student.get(reverse("planner_draft_detail", args=[draft])).json()["workspace"]


def by_their_pages(codes, sid: int = sp.SID) -> dict[str, str]:
    """What the page of each course says of it: only where no seat is known to be left does the
    planner lead there."""
    found = {}
    for code in codes:
        part = need_of(page_of(code, sid=sid))
        if part is not None and "btn-outline-secondary" not in part.select_one("button")["class"]:
            found[code] = "say"
        elif part is not None and part["data-state"] == "said":
            found[code] = "said_so"
    return found


def in_the_list(space: dict, language: str = "en") -> dict[str, str]:
    labels = {words(key, language): key for key in ("say", "said_so")}
    for code, need in space["needs"].items():
        address, _, place = need["url"].partition("#")
        assert address == reverse("student_course_detail_page", args=[code])
        assert place == course_need_page.ON_COURSE_PAGE
        assert need["said"] is (labels[need["label"]] == "said_so")
    return {code: labels[need["label"]] for code, need in space["needs"].items()}


@LANGUAGES
def test_the_planner_leads_where_no_seat_is_left(world, people, language):
    """The list and the page of each course say the same, for every course of the plan: held,
    blocked, studied, with a seat, full, without a section and not named yet."""
    sp.name_elective("EL900")
    sp.seats(sp.add_section("EL900", "M1", sp.MON_WED_13), 30, 30)
    sp.record("SP212", "studying")
    for key in (("SP212", "M1"), ("SP301", "M1"), ("SP201", "M1")):
        sp.seats(world.sections[key], 30, 30)
    full(world, "M1", "M2")
    say(sp.SID, SECTIONS)
    space = planner(language)
    codes = [row["course_code"] for row in space["catalog"]]
    assert {"SP201", "SP202", "SP211", "SP212", "SP213", "SP301", "EL900"} <= set(codes)
    assert in_the_list(space, language) == by_their_pages(codes)
    assert in_the_list(space, language) == {"EL900": "say", NO_SECTION: "say", SECTIONS: "said_so"}

    # One with a seat is not needed, and one that the open request asks for is asked for there.
    sp.seats(world.sections[SECTIONS, "M2"], 30, 29)
    tr.sent_request(SECTIONS)
    sp.seats(world.sections[SECTIONS, "M2"], 30, 30)
    space = planner(language)
    assert in_the_list(space, language) == {"EL900": "say", NO_SECTION: "say"}
    assert in_the_list(space, language) == by_their_pages(codes)


def test_an_expected_course_with_no_seat_left_can_be_needed(world):
    other = sp.OTHER_SID
    for key in sp.HELD:
        sp.hold(world.sections[key], sid=other, source=sp.FORECAST)
        sp.seats(world.sections[key], 30, 30)
    sp.seats(world.sections["SP202", "M2"], 30, 29)
    sp.upload_seats()
    space = planner(sid=other)
    codes = [row["course_code"] for row in space["catalog"]]
    assert in_the_list(space) == by_their_pages(codes, sid=other)
    # SP202 has a seat in the other section.
    assert set(in_the_list(space)) == {"SP201", "SP203", NO_SECTION}


def test_the_planner_looks_for_seats_only_where_none_was_seen(world, monkeypatch):
    """Every change in the planner is judged anew: a course with a seat costs no question."""
    looked: list[set[str]] = []
    seen = course_needs.in_a_list
    monkeypatch.setattr(
        course_needs, "in_a_list", lambda who, codes: looked.append(set(codes)) or seen(who, codes)
    )
    full(world, "M1", "M2")
    sp.seats(world.sections["SP212", "M1"], 30, 29)
    planner()
    assert looked == [{NO_SECTION, SECTIONS}]


def test_the_planner_leads_nowhere_where_nothing_can_be_said(world):
    full(world, "M1", "M2")
    assert set(in_the_list(planner())) == {NO_SECTION, SECTIONS}
    AuditLog.objects.all().delete()
    assert set(in_the_list(planner())) == {NO_SECTION}, "nobody knows whether one has a seat"
    TermSectionMeeting.objects.all().delete()
    assert in_the_list(planner()) == {}, "the sections of the term are not here"


def test_after_the_last_day_the_planner_leads_only_to_what_was_said(world, settings):
    say(sp.SID, NO_SECTION)
    full(world, "M1", "M2")
    assert in_the_list(planner()) == {NO_SECTION: "said_so", SECTIONS: "say"}
    registration_day.set_day(TERM, timezone.localdate() - timedelta(days=1))
    assert in_the_list(planner()) == {NO_SECTION: "said_so"}
    settings.TIMETABLE_REQUESTS_ENABLED = False
    assert in_the_list(planner()) == {}


# ── on the home page ─────────────────────────────────────────────────────────


def home(language: str = "en") -> tuple[BeautifulSoup, Tag | None]:
    page = soup(client(language).get(reverse("student_home")))
    return page, page.select_one("#student-home-need-banner")


@LANGUAGES
def test_the_home_page_says_when_there_is_a_seat(world, language):
    full(world, "M1", "M2")
    say(sp.SID, SECTIONS)
    say(sp.SID, NO_SECTION)
    assert home(language)[1] is None

    sp.seats(world.sections[SECTIONS, "M2"], 30, 28)
    page, part = home(language)
    seats = said(course_sections.seats_line(timezone.localdate(), language))
    assert read(part.select_one("h2")) == words("home_seat", language, courses=SECTIONS)
    assert read(part.select_one("p")) == f"{words('home_in', language, sections='M2')} {seats}"
    link = part.select_one("a.btn")
    assert link["href"] == f"{reverse('student_course_detail_page', args=[SECTIONS])}#cdNeed"
    assert read(link) == words("see_course", language) and part["data-tone"] == "info"

    # Of two courses the list is the place.
    sp.seats(sp.add_section(NO_SECTION, "M1", sp.MON_WED_13), 30, 10)
    _page, part = home(language)
    both = said(copy.listed([SECTIONS, NO_SECTION], language))
    assert read(part.select_one("h2")) == words("home_seat", language, courses=both)
    assert read(part.select_one("p")) == seats
    assert part.select_one("a.btn")["href"] == (f"{reverse('student_requests')}#ttrNeeds")


def test_a_section_where_there_was_none_is_news_and_a_full_one_is_not(world):
    say(sp.SID, NO_SECTION)
    say(sp.SID, SECTIONS)
    assert home()[1] is None, "that nobody knows of a seat was so when they said it"
    section = sp.add_section(NO_SECTION, "M1", sp.MON_WED_13)
    part = home()[1]
    assert read(part.select_one("h2")) == "There is a section of SP213 for you now"
    assert read(part.select_one("p")) == said(course_sections.text("seats_unknown", "en"))
    sp.upload_seats()
    sp.seats(section, 30, 30)
    for label in ("M1", "M2"):
        sp.seats(world.sections[SECTIONS, label], 30, 30)
    assert home()[1] is None


def test_the_home_page_says_nothing_of_it_when_nothing_can_be_done(world, settings):
    full(world, "M1", "M2")
    say(sp.SID, SECTIONS)
    sp.seats(world.sections[SECTIONS, "M2"], 30, 28)
    assert home()[1] is not None
    registration_day.set_day(TERM, timezone.localdate() - timedelta(days=1))
    assert home()[1] is None
    registration_day.take_away()
    settings.TIMETABLE_REQUESTS_ENABLED = False
    assert home()[1] is None


def test_what_waits_for_the_student_comes_first(people):
    case = tr.sent_request("SP212", any_section=["SP202"])
    tr.finish(case, people.advisor, SP212="NOT_POSSIBLE:FULL", SP202="DONE")
    sp.upload_seats()
    page, part = home()
    notes = page.select("section.page-note")
    assert [one["id"] for one in notes] == ["student-home-request-banner", part["id"]]
    # The one filled button of the page is the way to a new timetable.
    filled = [one.get_text(strip=True) for one in page.select("#main-content .btn-primary")]
    assert filled == ["Build a timetable"]


def test_a_failure_to_read_them_leaves_the_home_page_whole(world, monkeypatch):
    def broken(*_args):
        raise RuntimeError

    monkeypatch.setattr(course_need_page, "home_entry", broken)
    page, part = home()
    assert part is None and page.select("#student-home-summary")


@LANGUAGES
def test_of_many_sections_with_a_seat_the_first_are_named(world, language):
    full(world, "M1", "M2")
    say(sp.SID, SECTIONS)
    for n in range(3, 8):
        sp.seats(sp.add_section(SECTIONS, f"M{n}", sp.MON_WED_13), 30, 30 - n)
    three = said(copy.listed(["M7", "M6", "M5"], language))
    shown = {"en": f"{three} and 2 more", "ar": f"{three} و2 غيرها"}[language]
    assert words("seat_now", language, sections=shown) in news(need_of(page_of(SECTIONS, language)))
    assert shown in read(home(language)[1])


def test_nothing_that_was_said_is_lost_between_the_pages(world):
    """The page of the course, the list and the service read one and the same."""
    press(need_of(page_of(NO_SECTION)))
    assert (
        list(standing(TERM)[sp.SID])
        == [NO_SECTION]
        == [str(row["course"]).split()[0] for row in listed()]
    )
