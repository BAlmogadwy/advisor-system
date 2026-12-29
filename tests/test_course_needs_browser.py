"""A student who needs a course and finds no seat in it, in a real browser: on the page of the
course, among their requests, on the page of an answered request, on the home page, in the planner
and in the form about the expected timetable.

What the tests of the pages cannot see:
* nothing cut, off the page or too small for a finger, at seven widths, in English and Arabic,
  with the normal and with wide fonts, and every text readable in light and dark;
* the way there and back, with JavaScript and without: after a press the student is where they
  pressed, and reads what became of it."""

from __future__ import annotations

import os

# Playwright's synchronous API runs through a greenlet; the fixtures are written synchronously
# while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

from datetime import timedelta

import pytest
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import CourseNeed, Department, Programme, Student
from core.services import course_need_page, course_needs
from tests import student_planner_support as sp
from tests import timetable_request_support as rq
from tests.live_server_idle import live_server_paused
from tests.test_timetable_request_browser import (
    DESK,
    PHONE,
    STILL,
    STUDENT_PAGES,
    UNREADABLE,
    _Browsers,
    words_of,
)

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

NAME = "INTRODUCTION TO CONTEMPORARY INFORMATION ADMINISTRATION SYSTEMS"
SUNDAYS = (("SUN", "13:00", "14:15"),)
#: Students of the plan beside its own one: no course of theirs is registered yet.
OFFERED, SAYING, ANSWERED, AT_THE_MOST, EXPECTING = range(4777101, 4777106)


def course(code: str) -> str:
    return reverse("student_course_detail_page", args=[code])


def standing(state: str, button: str = "") -> str:
    """The sections of a course where that stands below them, with a button of that kind."""
    return f"#cdSections:has(#cdNeed[data-state='{state}'] {button or 'p'})"


def said(key: str, language: str = "en", **params: object) -> str:
    return words_of(course_need_page.text(key, language, **params))


class ACourseWithoutASeatTests(_Browsers):
    def setUp(self) -> None:
        super().setUp()
        home, _ = Department.objects.update_or_create(
            code="CS", defaults={"name": "Computer Science", "name_ar": "علوم الحاسب"}
        )
        Programme.objects.update_or_create(
            code="CS", defaults={"name": "CS", "name_ar": "CS", "department": home}
        )
        for sid in (OFFERED, SAYING, ANSWERED, AT_THE_MOST, EXPECTING):
            sp.add_student(sid)
        sp.hold(self.world.sections["SP201", "M1"], sid=EXPECTING, source=sp.FORECAST)
        for code in ("CS999", "CS998", "CS997", "CS996"):
            sp.add_course(code, name=NAME)
        # Of CS999 there is no section, of CS998 nobody knows the seats, and CS997 has many.
        sp.seats(sp.add_section("CS998", "M1", SUNDAYS), None, None)
        self.many = [sp.add_section("CS997", f"M{n}", SUNDAYS) for n in range(1, 7)]
        for section in (*self.many, *self._sections("SP211"), *self._sections("SP212")):
            sp.seats(section, 30, 30)
        sp.upload_seats()

    def _sections(self, code: str) -> list:
        return [one for (of, _label), one in self.world.sections.items() if of == code]

    def _pages(self) -> list[tuple[str, int, str, str]]:
        """(name, whose browser, path, the part that is looked at)."""
        Student.objects.filter(student_id=ANSWERED).update(advisor_id=rq.ADVISOR)
        for section in self._sections("SP211"):
            sp.seats(section, 30, 20)
        case = rq.sent_request("SP211", sid=ANSWERED)
        rq.finish(case, self.people.advisor, SP211="NOT_POSSIBLE:FULL")
        for section in self._sections("SP211"):
            sp.seats(section, 30, 30)
        for code in ("CS997", "CS999", "SP212", "SP213"):
            course_needs.say(SAYING, code)
        for n, section in enumerate(self.many):
            sp.seats(section, 30, 20 + n)
        for n in range(course_needs.MOST_AT_ONCE):
            CourseNeed.objects.create(
                student_id=AT_THE_MOST,
                academic_year=sp.YEAR,
                term=sp.TERM,
                course_code=f"CS90{n}",
                course_name=NAME,
                said_at=timezone.now() - timedelta(days=n),
            )
        form = reverse("student_timetable_feedback_new")
        return [
            ("no section", OFFERED, course("CS999"), standing("offered", ".btn-primary")),
            ("all full", OFFERED, course("SP211"), standing("offered", ".btn-primary")),
            ("not known", OFFERED, course("CS998"), standing("offered", ".btn-outline-secondary")),
            ("said", SAYING, course("CS999"), standing("said")),
            ("said, and a seat now", SAYING, course("CS997"), standing("said", "strong")),
            ("answered", ANSWERED, course("SP211"), standing("said")),
            ("at the most", AT_THE_MOST, course("CS999"), standing("withheld", "a")),
            ("the request", ANSWERED, f"{STUDENT_PAGES}{case.reference}/", "main"),
            ("the requests", SAYING, STUDENT_PAGES, "main"),
            ("many of them", AT_THE_MOST, STUDENT_PAGES, "#ttrNeeds"),
            ("home", SAYING, reverse("student_home"), "#student-home-need-banner"),
            ("the planner", SAYING, reverse("student_planner_start"), "#stpRoot"),
            ("the form", EXPECTING, f"{form}?about=TIMETABLE", "form[data-ttf-describe]"),
        ]

    def _each(self, languages=("en",), themes=("light",)):
        with live_server_paused(self.server_thread):
            pages = self._pages()
        shown = 0
        for theme in themes:
            for language in languages:
                for name, who, path, part in pages:
                    page = self._page(who, language, theme=theme)
                    self._go(page, path)
                    if name == "the planner":
                        page.wait_for_selector('#stpRoot[data-state="ready"]')
                    page.add_style_tag(content=STILL)
                    expect(page.locator(part)).to_be_visible()
                    shown += page.locator(
                        "#cdNeed, [data-need], #ttrNeeds, #student-home-need-banner,"
                        " a.stp-need, #ttfElsewhere"
                    ).count()
                    yield f"{theme}, {language}, {name}", page, part
                    self._close()
        self.assertGreaterEqual(shown, len(pages) * len(themes) * len(languages))
        self.assertEqual(self.trouble, [])

    @override_settings(TIMETABLE_FEEDBACK_ENABLED=True, TIMETABLE_FEEDBACK_ACCEPTING=True)
    def test_nothing_is_cut_and_a_finger_can_hit_every_control(self):
        wrong: list[str] = []
        for name, page, part in self._each(languages=("en", "ar")):
            wrong += self._misfits(page, name, part)
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    @override_settings(TIMETABLE_FEEDBACK_ENABLED=True, TIMETABLE_FEEDBACK_ACCEPTING=True)
    def test_every_text_can_be_read_in_light_and_dark(self):
        weak: list[str] = []
        for name, page, _part in self._each(themes=("light", "dark")):
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 8, name)
            weak += [f"{name}: {line}" for line in seen["weak"]]
        self.assertEqual(weak, [], "\n".join(["", *weak]))

    def test_in_arabic_an_english_name_does_not_run_into_the_code(self):
        """Side by side the two would be read as one English phrase, from its wrong end."""
        with live_server_paused(self.server_thread):
            course_needs.say(SAYING, "CS999")
        for viewport in (PHONE, DESK):
            page = self._page(SAYING, "ar", viewport=viewport)
            self._go(page, STUDENT_PAGES)
            ((code, name),) = page.locator("#ttrNeeds h3 > a").evaluate_all(
                "(all) => all.map((x) => [...x.children].map((y) => y.getBoundingClientRect()))"
            )
            # On a line of its own: how far the two lines' boxes reach differs from browser to browser.
            self.assertGreater(name["top"], code["top"] + code["height"] / 2)
            self._close()

    def test_said_on_a_phone_found_again_and_taken_back(self):
        for script in (True, False):
            with self.subTest(script=script):
                page = self._page(OFFERED, viewport=PHONE, script=script)
                self._go(page, course("CS999"))
                need = page.locator("#cdNeed")
                expect(need).to_have_attribute("data-state", "offered")
                need.get_by_role("button", name=said("say")).click()
                # Where they pressed, and the button that undoes it in its place.
                expect(need).to_have_attribute("data-state", "said")
                expect(need).to_be_in_viewport()
                expect(need).to_contain_text("You said on")
                self.assertEqual(self._db(CourseNeed.objects.count), 1)

                self._go(page, STUDENT_PAGES)
                page.locator("#ttrNeeds").get_by_role("link", name="CS999").click()
                expect(need).to_be_in_viewport()
                need.get_by_role("button", name=said("take_back")).click()
                expect(need).to_have_attribute("data-state", "offered")
                expect(need).to_be_in_viewport()
                self._go(page, STUDENT_PAGES)
                expect(page.locator("#ttrNeeds")).to_have_count(0)
                self._db(CourseNeed.objects.all().delete)
        self.assertEqual(self.trouble, [])

    def test_a_press_that_comes_too_late_is_answered_and_leads_back(self):
        page = self._page(OFFERED, viewport=PHONE)
        self._go(page, course("SP212"))
        with live_server_paused(self.server_thread):
            for section in self._sections("SP212"):
                sp.seats(section, 30, 29)
        page.locator("#cdNeed").get_by_role("button", name=said("say")).click()
        expect(page.locator("main")).to_contain_text(
            words_of(course_need_page.refusal("SEAT_FREE", "en"))
        )
        page.add_style_tag(content=STILL)
        wrong = self._misfits(page, "the answer to a late press")
        page.get_by_role("link", name=said("back_to_course")).click()
        expect(page.locator("#cdSections")).to_be_visible()
        # There is a seat now, so there is nothing to say.
        expect(page.locator("#cdNeed")).to_have_count(0)
        self.assertEqual(self._db(CourseNeed.objects.count), 0)
        self.assertEqual(self.trouble, [f"409: {reverse('student_course_need', args=['SP212'])}"])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_from_the_planner_to_the_course_and_from_the_home_page(self):
        page = self._page(SAYING)
        with live_server_paused(self.server_thread):
            course_needs.say(SAYING, "SP212")
        self._go(page, reverse("student_planner_start"))
        page.wait_for_selector('#stpRoot[data-state="ready"]')
        links = page.locator("a.stp-need")
        expect(links.filter(has_text=said("said_so"))).to_have_count(1)
        links.filter(has_text=said("said_so")).click()
        expect(page.locator("#cdNeed")).to_have_attribute("data-state", "said")
        expect(page.locator("#cdNeed")).to_be_in_viewport()

        with live_server_paused(self.server_thread):
            for section in self._sections("SP212"):
                sp.seats(section, 30, 29)
        self._go(page, reverse("student_home"))
        banner = page.locator("#student-home-need-banner")
        expect(banner).to_contain_text("There is a free seat now in SP212")
        banner.get_by_role("link").click()
        expect(page.locator("#cdNeed")).to_be_in_viewport()
        expect(page.locator("#cdNeed strong")).to_contain_text("There is a free seat now in M1.")
        self.assertEqual(self.trouble, [])
