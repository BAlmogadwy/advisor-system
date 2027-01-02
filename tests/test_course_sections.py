"""The sections a student can take, on the page of a course and on the page of a request, and the
ones staff read below a check that a section is full or gone.

A made-up plan (`student_planner_support`). In it SP211 has M1 on Sunday and Tuesday and M2 on
Monday and Wednesday, both from 10:30 to 11:45; the only section of SP212 meets at the hours of
SP202 M1, which the student holds."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from bs4 import BeautifulSoup, Tag
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import (
    ElectiveCourse,
    PlannerDraft,
    Student,
    TermSection,
    TermSectionMeeting,
    TimetableRequest,
    TimetableRequestEvent,
    TimetableRequestMessage,
)
from core.services import course_sections, days_said, registration_day
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services import timetable_request_demand_copy as sums_copy
from core.services import timetable_request_staff as staff_service
from core.services.planner_drafts import planning_term
from core.services.student_plan import joined_labels
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

pytestmark = pytest.mark.django_db
LANGUAGES = pytest.mark.parametrize("language", ["en", "ar"])


@pytest.fixture(autouse=True)
def _switches(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch, at=tr.THURSDAY)


@pytest.fixture
def world():
    return sp.build_world()


# ── reading a page ───────────────────────────────────────────────────────────


def read(part: Tag | None) -> str:
    """What stands there, with one space between words."""
    return " ".join(part.get_text().split()) if part is not None else ""


def soup(response) -> BeautifulSoup:
    assert response.status_code == 200, response.status_code
    return BeautifulSoup(response.content.decode(), "html.parser")


def said(markup: object) -> str:
    return read(BeautifulSoup(str(markup), "html.parser"))


def words(key: str, language: str = "en", **params: object) -> str:
    return said(course_sections.text(key, language, **params))


def page_of(code: str, language: str = "en", sid: int = sp.SID) -> BeautifulSoup:
    client = sp.student_client(sid, headers={"accept-language": language})
    return soup(client.get(reverse("student_course_detail_page", args=[code])))


def request_of(case: TimetableRequest, language: str = "en") -> BeautifulSoup:
    client = sp.student_client(headers={"accept-language": language})
    return soup(client.get(reverse("student_timetable_request", args=[case.reference])))


def behind(part: Tag, sign: str) -> str:
    """What an information sign tells who opens it."""
    words_of = part.find(id=sign)
    assert part.select_one(f'.ux-info[aria-describedby="{sign}"]') is not None
    return read(words_of)


def lines(part: Tag, *, folded: bool = False) -> dict[str, dict[str, str]]:
    """Each section that is listed: its times, what is said of the week, its seats, its button."""
    rest = part.select(".cs-rest .cs-line")
    shown = rest if folded else [line for line in part.select(".cs-line") if line not in rest]
    return {
        read(line.select_one(".cs-label")): {
            "when": read(line.select_one(".cs-when > span.wk-nb")),
            "beside": read(line.select_one("small")),
            "seats": read(line.select_one(".cs-seats")),
            "button": read(line.select_one("button")),
        }
        for line in shown
    }


# ── the page of a course ─────────────────────────────────────────────────────


@LANGUAGES
def test_the_page_of_a_course_lists_its_sections_with_their_times(world, language):
    page = page_of("SP211", language)

    part = page.select_one("#cdSections")
    assert read(part.select_one("#cdSectionsHeading")) == words("title", language)
    assert read(part.select_one("h2 .n")) == "2"
    found = lines(part)
    assert list(found) == ["M1", "M2"]
    assert found["M2"] == {
        "when": said(copy.times_html(sp_meetings(sp.MON_WED_1030), language)),
        "beside": words("fits", language),
        "seats": "",
        "button": words("build_with", language, section="M2"),
    }
    assert part.select_one(".cs-rest") is None
    # Nothing was uploaded, so of the seats it is only said who knows them.
    assert behind(part, "cdSeatsAbout") == " ".join(
        [words("beside_registered", language), words("seats_unknown", language)]
    )
    assert part.select_one("#cdSeats") is None


def sp_meetings(classes: tuple[tuple[str, str, str], ...]) -> list[dict[str, str]]:
    return [{"day": day, "start": start, "end": end} for day, start, end in classes]


@LANGUAGES
def test_the_seats_are_told_with_their_day_and_a_full_section_comes_last(world, language):
    day = sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    sp.seats(world.sections["SP211", "M2"], 25, 24)

    part = page_of("SP211", language).select_one("#cdSections")

    one = {"en": "1 free seat", "ar": "مقعد شاغر واحد"}[language]
    found = lines(part)
    assert [(label, line["seats"]) for label, line in found.items()] == [
        ("M2", one),
        ("M1", words("full", language)),
    ]
    # It can still be asked for: that is how the department learns of it.
    assert found["M1"]["button"] == words("build_with", language, section="M1")
    assert part.select_one('.cs-line[data-full="true"] .cs-label').get_text(strip=True) == "M1"
    # The numbers and their day are in sight together, and behind the sign stands the rest.
    assert read(part.select_one("#cdSeats")) == words(
        "seats_on", language, date=days_said.day(day, language)
    )
    assert behind(part, "cdSeatsAbout") == words("beside_registered", language)


@LANGUAGES
def test_of_many_sections_the_full_ones_are_folded_away(world, language):
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    for number in range(3, course_sections.SHOWN_AT_ONCE + 2):
        sp.add_section("SP211", f"M{number}", (("THU", "08:00", "09:00"),))
    part = page_of("SP211", language).select_one("#cdSections")
    assert len(lines(part)) == course_sections.SHOWN_AT_ONCE and "M1" not in lines(part)
    assert list(lines(part, folded=True)) == ["M1"]
    assert read(part.select_one(".cs-rest summary")) == words("rest", language, n=1)


@pytest.mark.parametrize(
    ("free", "english", "arabic"),
    [
        (1, "1 free seat", "مقعد شاغر واحد"),
        (2, "2 free seats", "مقعدان شاغران"),
        (4, "4 free seats", "4 مقاعد شاغرة"),
        (13, "13 free seats", "13 مقعدًا شاغرًا"),
        (100, "100 free seats", "100 مقعد شاغر"),
    ],
)
def test_a_number_of_seats_is_written_as_its_language_counts(free, english, arabic):
    assert course_sections.seats_text(free, False, "en") == english
    assert course_sections.seats_text(free, False, "ar") == arabic
    assert course_sections.seats_text(0, True, "en") == "Full"
    assert course_sections.seats_text(None, False, "ar") == ""


def test_a_section_that_meets_another_class_names_that_course(world):
    found = lines(page_of("SP212").select_one("#cdSections"))
    # It is the only one, so it is not hidden behind anything.
    assert found["M1"]["beside"] == "At the same time as SP202"
    assert found["M1"]["button"] == "Add M1"


@pytest.mark.parametrize(
    ("source", "kind"), [(sp.REGISTERED, "registered"), (sp.FORECAST, "expected")]
)
def test_the_students_own_section_comes_first_and_is_not_offered_to_them(source, kind):
    world = sp.build_world(source=source)
    sp.upload_seats()
    sp.seats(world.sections["SP202", "M1"], 20, 20)

    part = page_of("SP202").select_one("#cdSections")

    found = lines(part)
    assert list(found) == ["M1", "M2"]
    # Full, and still at the top: it is theirs.
    assert (found["M1"]["beside"], found["M1"]["button"]) == (words(f"own_{kind}"), "")
    # Beside the other courses, not beside the class it would replace.
    assert (found["M2"]["beside"], found["M2"]["button"]) == ("No clash", "Add M2")
    assert words(f"beside_{kind}") in behind(part, "cdSeatsAbout")


def test_another_section_at_the_time_of_the_one_they_are_in_is_no_clash(world):
    sp.add_section("SP202", "M3", (("MON", "09:30", "10:20"),))
    found = lines(page_of("SP202").select_one("#cdSections"))
    assert (found["M3"]["beside"], found["M3"]["button"]) == ("No clash", "Add M3")


def test_without_a_week_nothing_is_said_to_fit_or_to_clash():
    sp.build_world(source=None)
    part = page_of("SP211").select_one("#cdSections")
    assert {line["beside"] for line in lines(part).values()} == {""}
    assert behind(part, "cdSeatsAbout") == words("seats_unknown")
    # With the seats and their day in sight a sign would have nothing to say.
    sp.upload_seats()
    part = page_of("SP211").select_one("#cdSections")
    assert part.select_one("#cdSeats") and not part.select("#cdSeatsAbout, h2 .ux-info")


@LANGUAGES
def test_a_course_without_a_section_says_so(world, language):
    part = page_of("SP213", language).select_one("#cdSections")
    assert words("none", language) in read(part) and not part.select(".cs-line, .cs-note")


def test_of_a_student_whose_side_is_not_on_file_nothing_is_said_of_sections(world):
    Student.objects.filter(student_id=sp.SID).update(section="")
    page = page_of("SP211")
    assert page.select_one("#cdSections") is None
    target = reverse("student_course_to_planner", args=["SP211"])
    assert page.select(f'form[action="{target}"]')


def test_what_is_passed_or_no_course_has_no_list_of_sections(world):
    for code in ("SP101", "SPE1", "ZZ999"):
        assert page_of(code).select_one("#cdSections") is None


@LANGUAGES
def test_a_course_the_planner_would_refuse_is_listed_without_a_button(world, language):
    # SP301 needs SP201, which they are taking: open on this page, not yet in a plan for now.
    page = page_of("SP301", language)
    assert lines(page.select_one("#cdSections"))["M1"]["button"] == ""
    assert read(page.select_one("#cdAfterPassing")) == words(
        "after_passing", language, courses="SP201"
    )
    target = reverse("student_course_to_planner", args=["SP301"])
    assert not page.select(f'form[action="{target}"]')

    # SP302 needs SP211, which they have not begun: the page says so above already.
    page = page_of("SP302", language)
    assert lines(page.select_one("#cdSections"))["M1"]["button"] == ""
    assert page.select_one("#cdAfterPassing") is None


def test_the_button_of_a_section_opens_the_planner_with_that_section(world):
    client = sp.student_client()
    page = soup(client.get(reverse("student_course_detail_page", args=["SP211"])))
    form = page.select("#cdSections .cs-line form")[1]
    posted = {field["name"]: field.get("value", "") for field in form.select("input")}

    response = client.post(form["action"], posted)

    draft = PlannerDraft.objects.get(student_id=sp.SID)
    assert response.status_code == 302 and str(draft.pk) in response.url
    assert draft.course_codes == ["SP211"]
    assert draft.fixed_sections == {"SP211": world.id_of("SP211", "M2")}


def test_an_open_request_is_the_week_they_wait_for_and_the_place_to_write(world):
    tr.make_people()
    case = tr.sent_request("SP212", any_section=["SP202"])

    page = page_of("SP202")

    # They asked for M2 of it, to make room for SP212.
    part = page.select_one("#cdSections")
    found = lines(part)
    assert found["M2"]["beside"] == words("own_asked")
    assert found["M1"]["beside"] == "At the same time as SP212"
    assert words("beside_asked") in behind(part, "cdSeatsAbout")
    assert not part.select("form, .btn")
    (link,) = page.select("#cdOpenRequest a")
    assert link["href"] == reverse("student_timetable_request", args=[case.reference])
    assert case.reference in read(page.select_one("#cdOpenRequest"))


def test_with_requests_switched_off_an_old_one_says_nothing(world, settings):
    tr.make_people()
    tr.sent_request("SP212", any_section=["SP202"])
    tr.switch_on(settings, TIMETABLE_REQUESTS_ENABLED=False)
    page = page_of("SP202")
    assert page.select_one("#cdOpenRequest") is None
    assert lines(page.select_one("#cdSections"))["M1"]["beside"] == words("own_registered")


def test_a_long_list_shows_the_first_ones_that_can_be_taken(world):
    for number in range(3, 14):
        sp.add_section("SP211", f"M{number}", (("THU", "08:00", "09:00"),))
    part = page_of("SP211").select_one("#cdSections")
    assert len(lines(part)) == course_sections.SHOWN_AT_ONCE
    assert len(lines(part, folded=True)) == 13 - course_sections.SHOWN_AT_ONCE
    assert read(part.select_one(".cs-rest summary")) == "More sections: 5"


# ── an elective the department has named ─────────────────────────────────────


@LANGUAGES
def test_a_named_elective_has_a_page_of_its_own_with_its_sections(world, language):
    sp.name_elective("SP471")
    sp.add_section("SP471", "M1", (("THU", "08:00", "09:40"),))

    page = page_of("SP471", language)

    assert "SPE1" in read(page.select_one("#cdCountsFor"))
    found = lines(page.select_one("#cdSections"))
    assert found["M1"]["button"] == words("build_with", language, section="M1")
    # The page of the row in the plan leads to it, and so does the list of the courses.
    link = reverse("student_course_detail_page", args=["SP471"])
    assert page_of("SPE1", language).select(f'a[href="{link}"]')
    client = sp.student_client(headers={"accept-language": language})
    assert soup(client.get(reverse("student_courses"))).select(f'a[href="{link}"]')


def test_an_elective_whose_prerequisites_are_missing_says_which(world):
    sp.name_elective("SP472", needs="SP302, 90(HOURS)")
    page = page_of("SP472")
    assert "SP302" in read(page.select_one("#cdPrereqs"))
    assert "90" in read(page.select_one(".cd-reasons"))
    assert not page.select(".cd-actions button")


def test_a_course_nobody_named_for_this_plan_stays_unknown(world):
    ElectiveCourse.objects.create(
        programme="OTHER", course_code="SP473", course_name="ELSEWHERE", credit_hours=3
    )
    page = page_of("SP473")
    assert "is not in the data of your study plan" in read(page.select_one("main"))
    assert page.select_one("#cdSections") is None


# ── the student's page of a request ──────────────────────────────────────────


def today(page: BeautifulSoup) -> dict[str, str]:
    """What the row of a change says of the section that was asked for, as it is today."""
    return {
        row["data-change"]: read(row.select_one(".rq-seats"))
        for row in page.select("#asked [data-change]")
        if row.select_one(".rq-seats")
    }


def best(part: Tag) -> dict[str, str] | None:
    """The section that could be taken instead, which is told by itself."""
    one = part.select_one(".rq-fits")
    if one is None:
        return None
    times = read(one.select_one("p > span"))
    return {
        "label": one["data-section"],
        "said": read(one.select_one("p")).removesuffix(times).strip(),
        "when": times,
        "button": read(one.select_one("button")),
    }


def is_open(part: Tag) -> bool:
    """Whether the other sections are listed without a press."""
    (rest,) = part.select("details.rq-rest")
    return rest.has_attr("open")


@pytest.fixture
def people(world):
    return tr.make_people()


@pytest.fixture
def case(people):
    """SP211 M1 is asked for, and nothing else."""
    page, body = tr.plan("SP211", pins={"SP211": section_id("SP211", "M1")})
    return tr.send(page, body, tr.option_with(body, SP211="M1"))


def section_id(code: str, label: str) -> int:
    return TermSection.objects.get(course_key=code, section=label).pk


#: What a row says of today: the seats of the section asked for, and the other sections.
TODAYS = ".rq-others, .rq-seats"


@LANGUAGES
def test_a_request_for_a_full_section_tells_one_that_can_be_taken_first(world, case, language):
    day = sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    # At the time of SP201, which is in the timetable they asked for.
    sp.add_section("SP211", "M3", (("SUN", "09:30", "10:20"),))

    page = request_of(case, language)

    assert today(page) == {"SP211": words("full", language)}
    assert page.select_one("#ttrAsked .rq-seats").has_attr("data-wanting")
    part = page.select_one("#ttrOthers-SP211")
    free = course_sections.free_text(13, language)
    assert best(part) == {
        "label": "M2",
        "said": words("best_with_week", language, section="M2", free=free),
        "when": said(copy.times_html(sp_meetings(sp.MON_WED_1030), language)),
        "button": words("write_that", language, section="M2"),
    }
    # The others wait behind a line. The one they asked for is not one of them.
    assert not is_open(part)
    assert read(part.select_one("summary")) == words("others", language, n=1)
    assert {label: line["beside"] for label, line in lines(part).items()} == {
        "M3": words("clash", language, courses="SP201")
    }
    assert read(page.select_one("#ttrSectionsNote")) == " ".join(
        [
            words("beside_asked", language),
            words("seats_on", language, date=days_said.day(day, language)),
        ]
    )


def test_where_nothing_could_be_taken_instead_the_others_are_listed_at_once(world, case):
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    sp.seats(world.sections["SP211", "M2"], 25, 25)
    part = request_of(case).select_one("#ttrOthers-SP211")
    assert best(part) is None and is_open(part)
    assert lines(part)["M2"]["seats"] == words("full")
    # Nobody could register it, so there is nothing to write.
    assert lines(part)["M2"]["button"] == ""


def test_a_section_with_seats_says_how_many_and_the_others_stay_closed(world, case):
    sp.upload_seats()
    page = request_of(case)
    assert today(page) == {"SP211": "13 free seats"}
    assert not page.select_one("#ttrAsked .rq-seats").has_attr("data-wanting")
    part = page.select_one("#ttrOthers-SP211")
    assert best(part) is None and not is_open(part)
    assert lines(part)["M2"]["button"] == words("write_that", section="M2")


def test_a_course_in_two_sections_has_the_seats_of_the_fuller_one_if_both_are_known(world, case):
    sp.upload_seats()
    exercises = sp.add_section("SP211", "M1E", (("THU", "12:00", "12:50"),))
    case.changes.update(to_section=joined_labels(["M1", "M1E"]))
    for taken, told in ((23, "2 free seats"), (None, None), (25, words("full"))):
        sp.seats(exercises, 25, taken)
        assert today(request_of(case)).get("SP211") == told, taken


def test_where_the_seats_are_not_known_the_page_says_who_knows(case):
    page = request_of(case)
    assert today(page) == {}
    assert words("seats_unknown") in read(page.select_one("#ttrSectionsNote"))
    part = page.select_one("#ttrOthers-SP211")
    assert best(part) is None and not is_open(part)


@pytest.mark.parametrize("change", [{"closed": True}, {"section": "M8"}, {"section": "F8"}])
def test_a_section_that_is_no_longer_theirs_to_take_says_so(world, case, change):
    TermSection.objects.filter(pk=section_id("SP211", "M1")).update(**change)
    page = request_of(case)
    assert today(page) == {"SP211": "No longer open to you"}
    # How many seats it has is not known here, and so not told.
    assert best(page.select_one("#ttrOthers-SP211"))["said"] == "M2 fits your week"


def test_the_classes_of_the_one_that_can_be_taken_are_dashed_in_the_week(world, case):
    def dashed(page: BeautifulSoup) -> set[tuple[str, str, str]]:
        drawn = json.loads(page.find(id="ttrWeek").get_text())
        return {(c["code"], c["section"], c["day"]) for c in drawn if c["kind"] == "alt"}

    page = request_of(case)
    assert not dashed(page) and not page.select_one("#asked .wk-lg").has_attr("data-marks")
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    page = request_of(case)
    assert dashed(page) == {("SP211", "M2", "MON"), ("SP211", "M2", "WED")}
    # And the key beside the week's name says what a dashed class is.
    assert json.loads(page.select_one("#asked .wk-lg")["data-marks"]) == {"alt": "another section"}


def test_a_course_without_another_section_says_so(world, case):
    world.sections["SP211", "M2"].delete()
    part = request_of(case).select_one("#ttrOthers-SP211")
    assert read(part) == words("none_other", course="SP211")


def test_another_section_is_compared_with_the_week_that_was_asked_for(world, people):
    # SP202 goes to M2, 13:00 on Monday and Wednesday, to make room for SP212.
    case = tr.sent_request("SP212", any_section=["SP202"])
    sp.add_section("SP212", "M2", (("WED", "13:30", "14:45"),))
    sp.add_section("SP212", "M3", (("THU", "08:00", "09:40"),))

    page = request_of(case)

    others = page.select_one("#ttrOthers-SP212")
    assert list(lines(others)) == ["M3", "M2"], "the one that fits comes first"
    clashing = lines(others)["M2"]
    assert clashing["beside"] == "At the same time as SP202"
    # Nobody could register it in that week, so there is nothing to write.
    assert clashing["button"] == ""
    # The section they have now is not another one to choose.
    assert read(page.select_one("#ttrOthers-SP202")) == words("none_other", course="SP202")


@pytest.mark.parametrize("full", [True, False], ids=["told first", "listed"])
@LANGUAGES
def test_the_button_writes_a_sentence_and_sends_nothing(world, case, language, full):
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 25, 25 if full else 12)
    client = sp.student_client(headers={"accept-language": language})
    address = reverse("student_timetable_request", args=[case.reference])
    page = soup(client.get(address))
    button = page.select_one("#ttrOthers-SP211 button")
    assert (button.find_parent(class_="rq-fits") is not None) == full
    form = page.find(id=button["form"])
    field = page.find(id=button["formaction"].partition("#")[2])
    assert field.find_parent("form") is form and button["name"] == "section"
    before = TimetableRequest.objects.get(pk=case.pk).version

    def press(typed: str) -> BeautifulSoup:
        posted = {"body": typed, "section": button["value"]}
        return soup(client.post(button["formaction"].partition("#")[0], posted))

    sentence = {
        "en": "Section M2 of SP211 (Mon, Wed 10:30–11:45) suits me too.",
        "ar": "الشعبة M2 من SP211 (الاثنين، الأربعاء من 10:30 إلى 11:45) مناسبة لي أيضًا.",
    }[language]
    drawn = press("")
    assert drawn.find(id=field["id"]).get_text() == sentence
    # What they were writing stays, and a second press adds nothing.
    drawn = press("Before noon, please.  \n")
    kept = drawn.find(id=field["id"]).get_text()
    assert kept == f"Before noon, please.\n{sentence}"
    assert press(kept).find(id=field["id"]).get_text() == kept

    assert not TimetableRequestMessage.objects.filter(case=case).exists()
    assert not TimetableRequestEvent.objects.filter(case=case, kind="STUDENT_FOLLOWUP").exists()
    assert TimetableRequest.objects.get(pk=case.pk).version == before
    # Now it is sent, as any message is.
    response = client.post(form["action"], {"body": kept})
    assert response.status_code == 302 and response.url == address
    (message,) = TimetableRequestMessage.objects.filter(case=case)
    assert message.body == kept


@pytest.mark.parametrize("pressed", ["0", "-1", "9" * 40, "x", "M2"])
def test_a_section_that_is_not_listed_writes_nothing(case, pressed):
    client = sp.student_client()
    address = reverse("student_timetable_request_message", args=[case.reference])
    page = soup(client.post(address, {"body": "Kept.", "section": pressed}))
    assert page.find(id="ttrMessage").get_text() == "Kept."
    assert not TimetableRequestMessage.objects.filter(case=case).exists()


def test_the_section_of_another_course_or_the_one_asked_for_writes_nothing(world, case):
    client = sp.student_client()
    address = reverse("student_timetable_request_message", args=[case.reference])
    for code, label in (("SP202", "M2"), ("SP211", "M1")):
        page = soup(client.post(address, {"body": "", "section": world.id_of(code, label)}))
        assert page.find(id="ttrMessage").get_text() == ""


def test_while_the_advisor_asks_the_sentence_goes_into_the_reply(case, people):
    staff_service.ask(
        tr.staff(people.advisor), case.reference, version=case.version, marks={}, message="Which?"
    )
    page = request_of(case)
    button = page.select_one("#ttrOthers-SP211 button")
    assert button["form"] == "ttrReplyForm" and page.find(id="ttrReplyForm") is not None
    assert button["formaction"] == (
        reverse("student_timetable_request_reply", args=[case.reference]) + "#ttrReply"
    )


def test_when_no_more_messages_are_taken_the_sections_are_still_shown(case, monkeypatch):
    monkeypatch.setattr(requests, "MAX_FOLLOW_UPS", 0)
    part = request_of(case).select_one("#ttrOthers-SP211")
    assert lines(part)["M2"]["button"] == ""


@LANGUAGES
def test_after_a_refusal_for_want_of_a_seat_another_section_starts_a_new_plan(
    world, case, people, language
):
    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")

    client = sp.student_client(headers={"accept-language": language})
    address = reverse("student_timetable_request", args=[case.reference])
    page = soup(client.get(address))

    part = page.select_one("#ttrOthers-SP211")
    assert best(part)["button"] == words("start_with", language, section="M2")
    assert words("beside_answered", language) in read(page.select_one("#ttrSectionsNote"))
    form = part.select_one("form")
    posted = {field["name"]: field.get("value", "") for field in form.select("input")}
    response = client.post(form["action"], posted)
    draft = PlannerDraft.objects.get(student_id=sp.SID)
    assert response.status_code == 302 and str(draft.pk) in response.url
    assert draft.fixed_sections["SP211"] == section_id("SP211", "M2")


@pytest.mark.parametrize(("reason", "beside"), [("FULL", []), ("PORTAL_REFUSED", ["SP211"])])
def test_that_the_section_is_full_is_said_once(world, case, people, reason, beside):
    """The answer says it. Beside an answer with another reason it is news."""
    sp.upload_seats()
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    tr.finish(case, people.advisor, SP211=f"NOT_POSSIBLE:{reason}")
    assert today(request_of(case)) == dict.fromkeys(beside, words("full"))


def test_after_another_refusal_the_others_stay_closed(case, people):
    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:LATER")
    part = request_of(case).select_one("#ttrOthers-SP211")
    assert best(part) is None and not is_open(part)


def test_another_timetable_is_offered_where_no_section_is(world, case, people):
    """Below what was not made. With a section to build one with, its button does the same."""

    def offered() -> list[str]:
        page = request_of(case)
        return [read(one) for one in page.select("#ttrNotChanged .rq-build > a.btn-primary")]

    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    assert offered() == []
    world.sections["SP211", "M2"].delete()
    assert offered() == ["Build another timetable"]


def test_a_change_that_was_made_or_only_drops_a_course_needs_no_other_section(world, people):
    page, body = tr.plan("SP211", drop=["SP203"])
    case = tr.send(page, body, tr.option_with(body, SP211=""))
    assert [one["id"] for one in request_of(case).select(".rq-others")] == ["ttrOthers-SP211"]
    tr.finish(case, people.advisor, SP211="DONE", SP203="NOT_POSSIBLE:LATER")
    page = request_of(case)
    assert not page.select(f"{TODAYS}, #ttrSectionsNote")


def test_a_change_the_registration_shows_already_needs_no_other_section(world, case):
    sp.hold(world.sections["SP211", "M1"])
    page = request_of(case)
    assert not page.select(f"{TODAYS}, #ttrSectionsNote")


def test_only_the_request_that_counts_shows_the_sections_of_today(case, people):
    def shown(one: TimetableRequest) -> bool:
        return bool(request_of(one).select(f"{TODAYS}, #ttrSectionsNote"))

    tr.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    assert shown(case)
    page, body = tr.plan("SP211")
    newer = tr.send(page, body, tr.option_with(body, SP211="M2"))
    assert shown(newer) and not shown(case)
    requests.withdraw(student_id=sp.SID, reference=newer.reference)
    assert not shown(newer) and not shown(case)


def test_after_the_last_day_nothing_can_be_chosen_any_more(case):
    today_ = timezone.localdate()
    registration_day.set_day(planning_term(), today_)
    assert request_of(case).select(".rq-others")
    registration_day.set_day(planning_term(), today_ - timedelta(days=1))
    assert not request_of(case).select(f"{TODAYS}, #ttrSectionsNote")


def test_more_changes_ask_no_more_questions(world, people):
    sp.upload_seats()

    def asked(case: TimetableRequest) -> int:
        client = sp.student_client()
        address = reverse("student_timetable_request", args=[case.reference])
        client.get(address)
        with CaptureQueriesContext(connection) as seen:
            client.get(address)
        return len(seen)

    one = tr.sent_request("SP211")
    first = asked(one)
    requests.withdraw(student_id=sp.SID, reference=one.reference)
    assert asked(tr.sent_request("SP211", "SP212", any_section=["SP202"])) == first


# ── what staff read ──────────────────────────────────────────────────────────


def staff_page(case: TimetableRequest, people, language: str = "en") -> BeautifulSoup:
    client = tr.client_of(people.advisor)
    address = reverse("staff_timetable_request", args=[case.reference])
    return soup(client.get(address, headers={"accept-language": language}))


def instead(case: TimetableRequest, people, language: str = "en") -> list[str]:
    return [
        read(one) for one in staff_page(case, people, language).select("#ttrChecks .rq-instead")
    ]


@LANGUAGES
def test_staff_read_which_others_the_student_could_take(world, case, people, language):
    assert instead(case, people, language) == []
    sp.seats(world.sections["SP211", "M1"], 25, 25)

    times = said(copy.times_html(sp_meetings(sp.MON_WED_1030), language))
    seats = course_sections.free_text(13, language)
    comma = {"en": ", ", "ar": "، "}[language]
    # The numbers are told at any age, as the check above them reads them.
    assert instead(case, people, language) == [
        words("instead", language, sections=f"M2 ({times}{comma}{seats})")
    ]


@LANGUAGES
def test_staff_who_find_it_full_themselves_read_the_others_beside_that(case, people, language):
    """By the seats on file it has room, and no check says anything of it."""
    (change,) = case.changes.all()

    def named(answer: str) -> str:
        case.refresh_from_db()
        staff_service.save(
            tr.staff(people.advisor),
            case.reference,
            version=case.version,
            marks=tr.marks(case, SP211=answer),
        )
        page = staff_page(case, people, language)
        assert instead(case, people, language) == []
        return read(page.select_one(f"#ttrElse-{change.pk}"))

    assert named("NOT_POSSIBLE:PORTAL_REFUSED") == ""
    assert words("instead", language, sections="M2").rstrip(".") in named("NOT_POSSIBLE:FULL")
    assert named("DONE") == ""


def test_one_that_is_full_or_meets_another_class_is_not_named_to_staff(world, case, people):
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    sp.seats(world.sections["SP211", "M2"], 25, 25)
    sp.add_section("SP211", "M3", (("SUN", "09:30", "10:20"),))
    assert instead(case, people) == [words("instead_none")]


def test_the_section_the_student_would_leave_is_not_named_to_staff(world, people):
    leaving = tr.sent_request("SP211", pins={"SP202": section_id("SP202", "M2")})
    sp.seats(world.sections["SP202", "M2"], 25, 25)
    assert instead(leaving, people) == [words("instead_none")]


def test_only_the_first_few_are_named_and_the_others_counted(world, case, people):
    sp.seats(world.sections["SP211", "M1"], 25, 25)
    for number in range(3, 10):
        sp.add_section("SP211", f"M{number}", (("THU", "08:00", "09:00"),))
    (line,) = instead(case, people)
    assert line.count("free seats") == course_sections.NAMED_TO_STAFF and "and 4 more" in line


@pytest.mark.parametrize(
    ("change", "problem"),
    [({"closed": True}, checks.SECTION_GONE), ({"section": "M8"}, checks.SECTION_GONE)],
)
def test_the_others_are_named_below_a_section_that_is_gone(case, people, change, problem):
    TermSection.objects.filter(pk=section_id("SP211", "M1")).update(**change)
    report = checks.check(case)
    assert [one.code for one in report.problems] == [problem]
    (line,) = instead(case, people)
    assert "M2" in line


@LANGUAGES
def test_seats_named_to_staff_are_told_with_their_day(world, case, people, language):
    """Also where nothing is called full: the section asked for is closed here."""

    def note() -> str:
        return read(staff_page(case, people, language).select_one("#ttrChecksSeats"))

    TermSection.objects.filter(pk=section_id("SP211", "M1")).update(closed=True)
    assert course_sections.free_text(13, language) in instead(case, people, language)[0]
    assert note() == said(sums_copy.text("seats_undated", language))
    day = days_said.day(sp.upload_seats(days_ago=40), language)
    assert note() == said(sums_copy.text("seats_on", language, date=day))
    # Without a number there is no day to tell.
    TermSection.objects.filter(pk=section_id("SP211", "M2")).update(registered_count=None)
    assert "M2" in instead(case, people, language)[0]
    assert staff_page(case, people, language).select_one("#ttrChecksSeats") is None


def test_a_problem_of_another_kind_names_no_section(case, people):
    TermSectionMeeting.objects.filter(term_section_id=section_id("SP211", "M1"), day="SUN").update(
        start_time="10:35"
    )
    assert [one.code for one in checks.check(case).problems] == [checks.SECTION_MOVED]
    assert instead(case, people) == []
