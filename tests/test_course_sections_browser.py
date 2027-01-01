"""The seats and the sections of a course in a real browser: on the page of the course, on the
student's page of a request, on the one staff see, and in the box before a timetable is sent.

What the service and the script tests cannot see:
* nothing cut, off the page or too small for a finger, at seven widths, in English and Arabic,
  with the normal and with wide fonts, and every text readable in light and dark;
* that the button which writes a sentence leaves the student in the field with it, and that
  nothing is sent before they send it, with JavaScript and without;
* the whole way of a student whose course is full: told so before anything is made, choosing the
  section all the same, asking for it, and seeing which others there are.
"""

from __future__ import annotations

import os

# Playwright's synchronous API runs through a greenlet; the fixtures are written synchronously
# while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.urls import reverse

from core.models import PlannerDraft, TermSection, TimetableRequest
from core.services import course_sections, days_said
from core.services import timetable_request_copy as copy
from tests import student_planner_support as sp
from tests import timetable_request_support as rq
from tests.live_server_idle import live_server_paused
from tests.test_timetable_request_browser import (
    DESK,
    LIST_URL,
    PHONE,
    STILL,
    STUDENT_PAGES,
    UNREADABLE,
    _Browsers,
    words_of,
)

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

THREE_DAYS = (("SUN", "12:00", "12:50"), ("TUE", "13:00", "13:50"), ("THU", "08:45", "10:25"))
#: At the same time as SP201 and SP202, which the student is in.
BOTH_TAKEN = (("SUN", "09:00", "10:15"), ("MON", "09:00", "10:15"))


def said(key: str, language: str = "en", **params: object) -> str:
    return words_of(course_sections.text(key, language, **params))


class TheSectionsOfACourseTests(_Browsers):
    def _many(self) -> None:
        """Sections of SP211 of every kind: with few and many seats, full, beside other classes."""
        for n in range(10, 22):
            sp.seats(sp.add_section("SP211", f"M{n}", THREE_DAYS), 200, 200 - 9 * (n - 9))
        sp.seats(sp.add_section("SP211", "M22", BOTH_TAKEN), 40, 12)
        sp.seats(sp.add_section("SP211", "M23", THREE_DAYS), 40, 41)
        TermSection.objects.filter(pk__in=[s.pk for s in self.world.sections.values()]).update(
            available_capacity=25, registered_count=25
        )
        sp.upload_seats()

    def _pages(self) -> list[tuple[str, object, str]]:
        """(name, whose browser, path)."""
        case = rq.sent_request("SP211")
        other = sp.OTHER_SID
        for code, label in sp.HELD:
            sp.hold(self.world.sections[code, label], sid=other)
            sp.record(code, "studying", sid=other)
        refused = rq.sent_request("SP211", sid=other)
        rq.finish(refused, self.people.other, SP211="NOT_POSSIBLE:FULL")
        self._many()
        sp.name_elective("SPX491", name="ADVANCED TOPICS IN NETWORKS AND SECURITY")
        sp.name_elective("SPX492")
        course = reverse("student_course_detail_page", args=["SP211"])
        return [
            ("the course, with a request open", sp.SID, course),
            ("the course", other, course),
            ("the elective", other, reverse("student_course_detail_page", args=["SPE1"])),
            ("one named for it", other, reverse("student_course_detail_page", args=["SPX491"])),
            ("the request", sp.SID, f"{STUDENT_PAGES}{case.reference}/"),
            ("refused", other, f"{STUDENT_PAGES}{refused.reference}/"),
            ("staff", self.people.advisor, f"{LIST_URL}{case.reference}/"),
        ]

    def _each_page(self, languages=("en",), themes=("light",)):
        with live_server_paused(self.server_thread):
            pages = self._pages()
        for theme in themes:
            for language in languages:
                for name, who, path in pages:
                    page = self._page(who, language, theme=theme)
                    self._go(page, path)
                    page.add_style_tag(content=STILL)
                    # Everything that is folded away is part of the page too.
                    page.evaluate(
                        "document.querySelectorAll('main details').forEach((d) => { d.open = true; })"
                    )
                    yield f"{theme}, {language}, {name}", page
                    self._close()

    def test_nothing_is_cut_and_a_finger_can_hit_every_control(self):
        wrong: list[str] = []
        listed = 0
        for name, page in self._each_page(languages=("en", "ar")):
            wrong += self._misfits(page, name)
            listed += page.locator(".cs-line").count()
        self.assertGreater(listed, 100, "the lists were not there to measure")
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read_in_light_and_dark(self):
        weak: list[str] = []
        for name, page in self._each_page(themes=("light", "dark")):
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 8, name)
            weak += [f"{name}: {line}" for line in seen["weak"]]
        self.assertEqual(weak, [], "\n".join(["", *weak]))

    def test_the_button_writes_into_the_message_and_only_send_sends_it(self):
        case = self._send("SP211")
        with live_server_paused(self.server_thread):
            asked = case.changes.get().to_section
            other = "M1" if asked == "M2" else "M2"
            sp.seats(self.world.sections["SP211", asked], 25, 25)
            sp.upload_seats()
        for script in (True, False):
            with self.subTest(script=script):
                page = self._page(sp.SID, viewport=PHONE, script=script)
                self._go(page, f"{STUDENT_PAGES}{case.reference}/")
                field = page.locator("#ttrMessage")
                if script:
                    page.get_by_role("button", name=copy.strings("en")["message_label"]).click()
                field.fill("I can come any day.")
                page.get_by_role("button", name=said("write_that", section=other)).click()
                expect(field).to_be_focused()
                expect(field).to_be_in_viewport()
                lines = field.input_value().split("\n")
                self.assertEqual(lines[0], "I can come any day.")
                self.assertTrue(lines[1].startswith(f"Section {other} of SP211 ("), lines)
                self.assertEqual(self._db(case.messages.count), 0)
        page.locator("#ttrMessageForm button").click()
        expect(page.locator("#ttfNotice")).to_be_visible()
        sent = self._db(lambda: case.messages.get().body)
        self.assertIn(f"Section {other} of SP211", sent)
        self.assertEqual(self.trouble, [])

    def test_the_way_of_a_student_whose_course_is_full(self):
        with live_server_paused(self.server_thread):
            for key, section in self.world.sections.items():
                sp.seats(section, 25, 25 if key == ("SP212", "M1") else 20)
            day = sp.upload_seats()
        wrong: list[str] = []
        page = self._page(sp.SID)
        self._go(page, reverse("student_course_detail_page", args=["SP212"]))
        sections = page.locator("#cdSections")
        expect(sections).to_contain_text(f"on {days_said.day(day, 'en')}.")
        expect(sections.locator(".cs-line")).to_contain_text(said("full"))

        # The section goes into the plan with the course, so it is chosen, full or not.
        sections.get_by_role("button", name=said("build_with", section="M1")).click()
        page.wait_for_selector('#stpRoot[data-state="ready"]')
        page.add_style_tag(content=STILL)
        row = page.locator('#stpPlan [data-code="SP212"]')
        expect(row).to_contain_text("Mon, Wed 09:00\u201310:15 · full")
        self.assertEqual(
            self._db(lambda: PlannerDraft.objects.get().fixed_sections),
            {"SP212": self.world.id_of("SP212", "M1")},
        )
        # SP202 meets at the same time: the page offers the change, then makes the timetables.
        page.locator('#stpRoot [data-key="show"]').click()
        page.locator('#stpRoot [data-key="try:above:SP212:0"]').click()
        expect(page.locator("#stpTabs")).to_be_visible()
        expect(page.locator("#stpShow")).to_have_attribute("aria-busy", "false")
        page.locator('#stpRoot [data-key="send"]').click()
        box = page.locator("#stpSend")
        expect(box).to_contain_text(
            f"SP212 M1 was full on {days_said.day(day, 'en')}. You can still ask for it"
        )
        wrong += self._misfits(page, "en: the send box", "#stpSend")
        page.set_viewport_size(DESK)
        page.locator("#stpSendGo").click()
        page.wait_for_url(f"**{STUDENT_PAGES}TTR-*/")
        answer = page.locator('#ttrAsked [data-change="SP212"]')
        expect(answer.locator(".rq-seats")).to_have_text(said("full"))
        # There is no other section of it.
        expect(page.locator("#ttrOthers-SP212")).to_have_text(said("none_other", course="SP212"))
        self.assertEqual(self._db(TimetableRequest.objects.count), 1)
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))
