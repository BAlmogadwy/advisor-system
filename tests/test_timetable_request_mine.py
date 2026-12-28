"""The student's own list of the timetables they sent ("My requests"), and its entry in the menu.

Who has each request and how far it is comes from the same place as on its own page
(`test_timetable_request_facts`); here is what the list makes of it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import AcademicAdvisor, TimetableRequest
from core.services import real_sections, registration_day
from core.services import timetable_request_staff as staff_service
from tests import student_planner_support as sp
from tests import timetable_request_support as tr
from tests.test_timetable_request_student_views import (
    LANGUAGES,
    LIST,
    Node,
    Screen,
    begin,
    by_staff,
    see,
    stored,
    url,
)

pytestmark = pytest.mark.django_db

PLANNER = "/student/timetable/"


@pytest.fixture(autouse=True)
def _here(settings, monkeypatch):
    tr.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)


def cards(screen: Screen) -> list[Node]:
    listed = screen.id("ttrRequests")
    return listed.all("li") if listed else []


def lines(card: Node) -> list[str]:
    return [" ".join(part.text().split()) for part in card.children if isinstance(part, Node)]


def buttons(screen: Screen) -> list[tuple[str, str]]:
    found = [link for link in screen.id("ttrMine").all("a") if "btn" in link.attrs.get("class", "")]
    return [(link.text().strip(), link.attrs["href"]) for link in found]


@pytest.mark.parametrize(
    ("language", "title", "text", "build"),
    [
        (
            "en",
            "Nothing sent yet",
            "Build a timetable, then send it to your advisor. What happens to it appears here.",
            "Build my timetable",
        ),
        (
            "ar",
            "لم يُرسل شيء بعد",
            "يمكن بناء جدول ثم إرساله إلى مرشدك، وتظهر هنا مراحل الطلب والرد عليه.",
            "بناء جدولي",
        ),
    ],
)
def test_before_the_first_one_the_page_says_what_it_is_for(language, title, text, build):
    begin()
    page = see(LIST, language)
    assert page.status == 200 and not cards(page)
    assert (page.said("ttrNoneTitle"), page.said("ttrNone")) == (title, text)
    assert buttons(page) == [(build, PLANNER)]


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("why", ["the switch", "the programme", "the day"])
def test_where_none_can_be_sent_nothing_is_promised(settings, language, why):
    begin()
    if why == "the day":
        yesterday = timezone.localdate() - timedelta(days=1)
        registration_day.set_day(real_sections.planned(), yesterday)
    elif why == "the switch":
        tr.switch_on(settings, TIMETABLE_REQUESTS_ACCEPTING=False)
    else:
        tr.switch_on(settings, TIMETABLE_REQUESTS_PROGRAMMES=("ZZZ",))
    page = see(LIST, language)
    said = {"en": "advisor", "ar": "مرشد"}[language]
    assert page.said("ttrNoneTitle") and said not in page.said("ttrNone")
    assert not buttons(page)


def test_every_request_is_listed_the_newest_first_with_who_has_it():
    people = begin()
    AcademicAdvisor.objects.create(
        advisor_id=tr.ADVISOR, full_name="Omar Sami", email="omar@example.invalid"
    )
    older = tr.sent_request("SP211")
    tr.finish(older, people.advisor, SP211="NOT_POSSIBLE:FULL")
    TimetableRequest.objects.filter(pk=older.pk).update(academic_year="1447")
    newer = tr.sent_request("SP211")
    by_staff(staff_service.forward, newer, people.advisor, note="Between us")
    somebody_elses = tr.sent_request("SP211", sid=sp.OTHER_SID)
    before = stored()

    for _ in range(2):
        page = see(LIST)
        listed = [lines(card) for card in cards(page)]
        assert listed == [
            [
                newer.reference,
                "Waiting for the department",
                "With the department. Your advisor passed it to them on Thursday 2026-12-31.",
                "Sent 2026-12-31.",
            ],
            [
                f"{older.reference} · Term 1, 1447 New",
                "The change could not be made",
                "With you. The answer came on Thursday 2026-12-31.",
                "Sent 2026-12-31.",
            ],
        ], listed
        assert [card.attrs["data-open"] for card in cards(page)] == ["true", "false"]
        links = [card.all("a")[0].attrs["href"] for card in cards(page)]
        assert links == [url(newer), url(older)]
        assert somebody_elses.reference not in page.html
    assert stored() == before
    # A name is told as it is written, and stays apart from the sentence around it.
    by_staff(staff_service.give_back, newer, people.department, note="Between us")
    (first, _second) = cards(see(LIST))
    assert lines(first)[2].startswith("With Omar Sami, your academic advisor. The department gave")
    assert [name.text() for name in first.all("strong")[0].all("bdi")] == ["Omar Sami"]
    # Looking at the list opens none of them: the new answer is still new.
    assert see(url(older)).status == 200
    assert "New" not in lines(cards(see(LIST))[1])[0]


def test_one_that_is_over_is_with_nobody_and_another_can_be_sent():
    begin()
    case = tr.sent_request("SP211")
    assert buttons(see(LIST)) == [], "one is open"
    sp.student_client().post(url(case, "withdraw"))
    page = see(LIST)
    (card,) = cards(page)
    assert not card.all("strong") and lines(card)[1] == "You withdrew this request"
    assert buttons(page) == [("Build another timetable", PLANNER)]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_last_day_stands_over_the_list_where_it_is_on_file(language):
    begin()
    assert see(LIST, language).id("ttrLastDay") is None
    registration_day.set_day(real_sections.planned(), timezone.localdate())
    assert "2026-12-31" in see(LIST, language).said("ttrLastDay")


# ── the entry in the menu ────────────────────────────────────────


def entry(screen: Screen, address: str) -> Node | None:
    found = screen.id("appSidebar").all("a", href=address, class_="nav-link")
    assert len(found) < 2
    return found[0] if found else None


def lit(screen: Screen) -> list[str]:
    """The entries of the menu that say "you are here"."""
    marked = screen.id("appSidebar").all("a", class_="active")
    assert {link.attrs.get("aria-current") for link in marked} <= {"page"}
    return [link.attrs["href"] for link in marked]


@pytest.mark.parametrize(
    ("language", "name", "new"), [("en", "My requests", "(New: 1)"), ("ar", "طلباتي", "(جديد: 1)")]
)
def test_the_menu_leads_there_from_the_first_day_and_says_what_is_new(language, name, new):
    people = begin()
    home = reverse("student_home")
    link = entry(see(home, language), LIST)
    assert link.text().split() == name.split(), "there before anything was sent"
    case = tr.sent_request("SP211")
    tr.finish(case, people.advisor, SP211="DONE")
    page = see(home, language)
    assert " ".join(entry(page, LIST).text().split()) == f"{name} 1 {new}"
    assert "1" not in entry(page, PLANNER).text()
    # Opened, it is not new any more.
    assert see(url(case), language).badge == ""


def test_the_menu_marks_the_page_that_is_open():
    begin()
    case = tr.sent_request("SP211")
    for address in (LIST, url(case), url(case, "withdraw")):
        assert lit(see(address)) == [LIST], address
    assert LIST not in lit(see(reverse("student_home")))


def test_no_member_of_staff_has_it_in_their_menu():
    people = begin()
    for user in (people.advisor, people.department, people.admin):
        page = see("/", client=tr.client_of(user))
        assert page.status == 200 and entry(page, LIST) is None, user
