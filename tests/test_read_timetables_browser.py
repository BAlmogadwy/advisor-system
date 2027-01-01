"""The pages that only read a timetable, in a real browser.

The saved exam timetables of a person who may not change them, one of these timetables, and a class
timetable that a role covers only in part. What the other modules cannot see:
* nothing cut, off the page, scrolling sideways or printed over other text, at six widths, in
  English and Arabic, with the normal and with wide fonts; every control big enough for a finger;
  every text readable in light and dark;
* from the list to a timetable and back with the keyboard; the day that stays under the heads;
* the department files: the panel, its two refusals, the files, and Escape;
* the same pages without JavaScript.

The students, the timetables and the staff are made up (tests/exam_student_export_fixture.py).
"""

from __future__ import annotations

import json
import re

import pytest
from django.test import override_settings
from django.urls import reverse

from core.models import SectionPlacement, TermSectionMeeting
from tests import test_timetable_request_browser as shared
from tests.access_kit import college, exam_run, lesson, person, programme, role, timetable
from tests.exam_student_export_fixture import build_population, build_saved_run
from tests.live_server_idle import live_server_paused
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

LIST = reverse("exam_read_page")
WIDTHS = (1440, 1100, 820, 390, 360, 320)
PHONES = (390, 360, 320)
LONG = "Final examinations of the second term, as agreed with the departments"
LONG_AR = "جدول الاختبارات النهائية للفصل الدراسي الثاني بعد اعتماد الأقسام"
COURSE = "Introduction to the Mathematical Foundations of Artificial Intelligence"
COURSE_AR = "مقدمة في الأسس الرياضية للذكاء الاصطناعي وتطبيقاته"
GIVEN_UP = "export.xlsx net::ERR_ABORTED"


def _exam(code: str, slot: int, day: str, period: str, **more) -> dict:
    return {
        "course_code": code,
        "course_name": "",
        "slot_index": slot,
        "day": day,
        "period": period,
        "programs": ["CS"],
        "rooms": [],
        **more,
    }


def _rooms(count: int) -> list[dict]:
    return [{"building": "172", "room_code": f"172FAA{n:03}"} for n in range(1, count + 1)]


#: An exam of every kind, with names and rooms as long as they come.
EVERY_KIND = [
    _exam("PHYS103 (1)", 0, "W1-Sun", "08:00-10:00", course_name=COURSE, rooms=_rooms(14)),
    _exam("GS135", 0, "W1-Sun", "08:00-10:00", course_name=COURSE_AR, is_online=True),
    _exam("CS111", 1, "W1-Sun", "13:00-15:00", enrolled_count=1234),
    _exam("IS241", 7, "W2-Mon", "08:00-10:00", course_name="Ethics", rooms=_rooms(1)),
    _exam("CS499", 9999, "OVERFLOW", "", course_name=COURSE),
]


@override_settings(ACCESS_ROLES_ENABLED=True)
class _Browsers(shared._Browsers):
    def _invent(self) -> None:
        build_population()
        self.saved = build_saved_run("Midterms")
        # Reads every timetable of the college; the exam committee of some of the students.
        self.dean = person("dean", role("vice_dean", college()))
        men = programme("CS", "M")
        self.member = person(
            "cs-men", role("exam_committee", men), role("timetable_committee", men)
        )
        both = ["CS", "CS2"]
        self.classes = timetable(f"{LONG} (men)", both, "M", boards=["CS", "CS2", "CS,CS2"])
        first = lesson(self.classes)
        again = lesson(self.classes, "CS499", "M12")
        bare = lesson(self.classes, "GS135", "F2")
        for one, name, more in (
            (first, COURSE, {"room": "172FAA001"}),
            (again, COURSE_AR, {"start_time": "17:40", "end_time": "19:20", "room": "ONLINE-204"}),
            (bare, "", {"day": "WED", "start_time": "10:00", "end_time": "11:40"}),
        ):
            one.term_section.course_name = name
            one.term_section.save()
            SectionPlacement.objects.filter(pk=one.pk).update(**more)
        TermSectionMeeting.objects.create(
            term_section=first.term_section,
            day="SUN",
            start_time="08:00",
            end_time="08:50",
            instructor="SAMPLE ABDULRAHMAN ABDULMOHSEN ABDULLATIF ALMUTAIRI",
        )

    def _of(self, run) -> str:
        return reverse("exam_read_run", args=[run.pk])

    def _pages(self) -> list[tuple[str, str, object]]:
        """Every kind of page, and who reads it."""
        with live_server_paused(self.server_thread):
            exam_run("Of no term", ["CS"], ["M"])
            exam_run(LONG_AR, ["CS", "IS", "AI"], ["F"])
            long = exam_run(
                LONG,
                [],
                [],
                status="ok",
                schedule=EVERY_KIND,
                students_count=12345,
                qa={"conflict_count": 12, "students_over_limit_per_day": 3},
            )
            part = exam_run(LONG, ["CS", "IS"], ["M", "F"], status="ok", schedule=EVERY_KIND)
            of_others = [{**row, "programs": ["IS"]} for row in EVERY_KIND]
            others = exam_run("Of others", ["CS", "IS"], ["M"], status="ok", schedule=of_others)
            bare = exam_run("Without exams", [], [], status="ok", schedule=[])
            later = exam_run("Of a later version", [], [], schema_version=999)
            empty = timetable("Without boards", ["CS", "CS2"], "M")
            empty.boards.all().delete()
        classes = reverse("timetable_part_page", args=[self.classes.pk])
        return [
            ("the list", LIST, self.dean),
            ("a whole timetable", self._of(self.saved), self.dean),
            ("every kind of exam", self._of(long), self.dean),
            ("covered in part", self._of(self.saved), self.member),
            ("all exams, covered in part", f"{self._of(part)}?show=all", self.member),
            ("none of theirs", self._of(others), self.member),
            ("without exams", self._of(bare), self.dean),
            ("not to be opened", self._of(later), self.dean),
            ("a class timetable", classes, self.member),
            ("no boards", reverse("timetable_part_page", args=[empty.pk]), self.member),
        ]


class TheLayoutTests(_Browsers):
    def _misfits(self, language: str) -> list[str]:
        pages, found = self._pages(), []
        seats = {who.pk: self._page(who, language) for _name, _path, who in pages}
        for name, path, who in pages:
            page = seats[who.pk]
            page.set_viewport_size(shared.DESK)
            self._go(page, path)
            page.add_style_tag(content=shared.STILL)
            files = page.locator("#examReadFilesBox")
            for fonts in ("normal", "wide"):
                if fonts == "wide":
                    page.evaluate(WIDE_FONTS)
                    page.evaluate("document.fonts.ready")
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    for opened in (False, True)[: 1 + files.count()]:
                        if opened:
                            files.locator("summary").click()
                        seen = page.evaluate(shared.LAYOUT)
                        self.assertGreater(seen["lines"], 2, "there was nothing to measure")
                        small = page.evaluate(shared.SMALL_TARGETS) if width in PHONES else []
                        where = f"{language}: {name}, {fonts}, {width}{', files' if opened else ''}"
                        found += [f"{where}: {problem}" for problem in seen["problems"]]
                        found += [f"{where}: too small: {control}" for control in small]
                        if opened:
                            page.keyboard.press("Escape")
        self.assertEqual(self.trouble, [])
        return found

    def test_nothing_is_cut_overlaps_or_scrolls_and_a_finger_can_hit_every_control(self):
        wrong = self._misfits("en")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_nothing_is_cut_overlaps_or_scrolls_in_arabic_either(self):
        wrong = self._misfits("ar")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read_in_light_and_dark(self):
        pages, weak = self._pages(), []
        for theme in ("light", "dark"):
            seats = {who.pk: self._page(who, theme=theme) for _name, _path, who in pages}
            for name, path, who in pages:
                page = seats[who.pk]
                self._go(page, path)
                page.add_style_tag(content=shared.STILL)
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
                if page.locator("#examReadFilesBox").count():
                    # With a refusal in it.
                    page.locator("#examReadFilesBox > summary").click()
                    for tick in page.locator('#examReadFiles input[name="genders"]').all():
                        tick.uncheck()
                    page.locator("#examReadFiles .btn-export").click()
                    expect(page.locator("#examReadFilesStatus")).not_to_be_empty()
                seen = page.evaluate(shared.UNREADABLE)
                self.assertGreater(seen["checked"], 3, (theme, name))
                weak += [f"{theme}: {name}: {line}" for line in seen["weak"]]
        self.assertEqual(self.trouble, [])
        self.assertEqual(weak, [], "\n".join(["", *weak]))


class AVisitTests(_Browsers):
    def _codes(self, page) -> list[str]:
        return page.locator(".rt-code").all_inner_texts()

    def test_from_the_list_to_a_timetable_and_back_with_the_keyboard_alone(self):
        page = self._page(self.dean)
        self._go(page, LIST)
        link = page.get_by_role("link", name="Midterms", exact=True)
        for _ in range(60):
            page.keyboard.press("Tab")
            if link.evaluate("node => node === document.activeElement"):
                break
        self.assertTrue(page.evaluate(shared.FOCUS)["ring"])
        page.keyboard.press("Enter")
        page.wait_for_url(f"**{self._of(self.saved)}")
        days = page.locator(".rt-exams .table-group-row").all_inner_texts()
        self.assertEqual([day.strip() for day in days], ["Sunday", "Monday"])
        self.assertEqual(
            self._codes(page), ["IS201", "MATH101", "CS101", "PHYS103 (1)", "PHYS103 (2)"]
        )
        # The time is said again in every row, and stands out only where it changes.
        quiet = page.locator(".rt-exams .rt-time").evaluate_all(
            "cells => cells.map(cell => cell.classList.contains('rt-again'))"
        )
        self.assertEqual(quiet, [False, True, False, False, False])
        back = page.get_by_role("link", name="All exam timetables")
        back.focus()
        page.keyboard.press("Enter")
        page.wait_for_url(f"**{LIST}")
        self.assertEqual(self.trouble, [])

    def test_the_exams_of_my_programmes_first_and_all_of_them_on_request(self):
        page = self._page(self.member)
        self._go(page, self._of(self.saved))
        mine, every = page.locator(".rt-show a").all()
        self.assertEqual(self._codes(page), ["IS201", "MATH101", "CS101", "PHYS103 (1)"])
        expect(mine).to_have_attribute("aria-current", "true")
        every.click()
        page.wait_for_url("**?show=all")
        self.assertIn("PHYS103 (2)", self._codes(page))
        expect(every).to_have_attribute("aria-current", "true")
        # How many students sit an exam is not said to somebody who covers a part of them.
        expect(page.locator("#examReadFigures, .rt-exams .num")).to_have_count(0)
        page.get_by_role("link", name="Student lists", exact=True).click()
        page.wait_for_url(re.compile(rf"/rosters/\?run={self.saved.pk}"))
        self.assertEqual(self.trouble, [])

    def test_the_day_stays_under_the_heads_while_its_exams_go_by(self):
        with live_server_paused(self.server_thread):
            rows = [
                _exam(f"CS{day}{n:02}", day, f"W1-{name}", "08:00-10:00")
                for day, name in enumerate(("Sun", "Mon"), 1)
                for n in range(40)
            ]
            run = exam_run("Long", [], [], status="ok", schedule=rows)
        page = self._page(self.dean)
        self._go(page, self._of(run))
        stands = """() => {
          const wrap = document.querySelector('.table-wrap');
          wrap.scrollTop = 500;
          const head = document.querySelector('.rt-exams thead th').getBoundingClientRect();
          const day = document.querySelector('.table-group-row > th').getBoundingClientRect();
          const box = wrap.getBoundingClientRect();
          return [wrap.scrollTop, head.top - box.top, day.top - head.bottom].map(Math.round);
        }"""
        self.assertEqual(page.evaluate(stands), [500, 0, 0])
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_a_class_is_a_block_with_its_time_under_its_day(self):
        for language in ("en", "ar"):
            page = self._page(self.member, language, viewport=shared.PHONE)
            self._go(page, reverse("timetable_part_page", args=[self.classes.pk]))
            expect(page.locator(".rt-classes thead th").first).to_have_css("position", "absolute")
            for row in page.locator(".rt-classes tr:has(.rt-day)").all():
                day, when, what = (
                    row.locator(f"{cell} {words}").first.bounding_box()
                    for cell, words in (("", ".rt-day"), (".rt-time", "bdi"), ("", ".rt-code"))
                )
                self.assertGreater(when["y"], day["y"] + 10)
                self.assertLess(when["y"], day["y"] + 34)
                # The course beside them, at the side where the reading goes on.
                beside = what["x"] - when["x"] - when["width"]
                if language == "ar":
                    beside = when["x"] - what["x"] - what["width"]
                self.assertGreater(beside, 4)
        self.assertEqual(self.trouble, [])


class TheDepartmentFilesTests(_Browsers):
    def _opened(self, language: str = "en", **more):
        page = self._page(self.dean, language, **more)
        self._go(page, self._of(self.saved))
        box = page.locator("#examReadFilesBox")
        # The panel closes by a press beside it once its script is there.
        page.wait_for_load_state("load")
        box.locator("summary").click()
        expect(page.locator("#examReadFiles")).to_be_visible()
        return page, box, page.locator("#examReadFilesStatus")

    def test_nothing_chosen_is_said_before_anything_is_asked(self):
        for language, words in (("en", "Choose at least one"), ("ar", "اختر قسماً واحداً")):
            page, box, status = self._opened(language)
            asked = []
            page.on("request", lambda request, asked=asked: asked.append(request.method))
            for tick in box.locator('input[name="departments"]').all():
                tick.uncheck()
            box.locator(".btn-export").click()
            expect(status).to_contain_text(words)
            expect(status).to_have_attribute("data-tone", "critical")
            self.assertNotIn("POST", asked)
        self.assertEqual(self.trouble, [])

    def test_the_files_arrive_and_the_button_has_the_focus_again(self):
        page, box, status = self._opened()
        sent = []
        page.on("request", lambda request: sent.append(request.post_data_json))
        box.locator('input[name="genders"][value="F"]').uncheck()
        button = box.locator(".btn-export")
        button.focus()
        with page.expect_download() as download:
            page.keyboard.press("Enter")
        self.assertRegex(download.value.suggested_filename, r"\.(xlsx|zip)$")
        expect(status).to_have_text("The download has started.")
        self.assertIsNone(status.get_attribute("data-tone"))
        expect(button).to_be_focused()
        asked = next(body for body in sent if body)
        # The men, and one student of no recorded group.
        self.assertEqual((asked["genders"], asked["language"]), (["M", "U"], "en"))
        self.assertEqual(
            asked["departments"],
            box.locator('input[name="departments"]').evaluate_all("all => all.map(x => x.value)"),
        )
        self.assertEqual(self.trouble, [])

    def test_a_refusal_is_said_in_its_own_words_and_a_failure_in_ours(self):
        page, box, status = self._opened()
        url = f"**{box.locator('form').get_attribute('data-url')}"
        refused = json.dumps({"ok": False, "error": "These files were made before."})
        for act, words in (
            (
                lambda way: way.fulfill(status=409, content_type="application/json", body=refused),
                "made before",
            ),
            (lambda way: way.fulfill(status=500, body="<h1>Error</h1>"), "could not be downloaded"),
            (lambda way: way.abort(), "could not be downloaded"),
        ):
            page.route(url, act)
            box.locator(".btn-export").click()
            expect(status).to_contain_text(words)
            expect(status).to_have_attribute("data-tone", "critical")
            expect(box.locator(".btn-export")).to_be_enabled()
            page.unroute(url)
        self.assertEqual(len(self.trouble), 3, self.trouble)

    def test_escape_and_a_press_beside_it_put_the_panel_away(self):
        page, box, _status = self._opened()
        box.locator("input").first.focus()
        page.keyboard.press("Escape")
        expect(page.locator("#examReadFiles")).to_be_hidden()
        expect(box.locator("summary")).to_be_focused()
        box.locator("summary").click()
        expect(page.locator("#examReadFiles")).to_be_visible()
        page.locator(".rt-exams thead th").first.click()
        expect(page.locator("#examReadFiles")).to_be_hidden()
        self.assertEqual(self.trouble, [])

    def test_on_a_low_screen_the_panel_scrolls_to_its_button(self):
        for width, height in ((390, 360), (1280, 300)):
            page, box, _status = self._opened(viewport={"width": width, "height": height})
            box.locator(".btn-export").scroll_into_view_if_needed()
            expect(box.locator(".btn-export")).to_be_in_viewport(ratio=1)
        self.assertEqual(self.trouble, [])


class WithoutScriptTests(_Browsers):
    def test_the_pages_are_read_without_any_script(self):
        page = self._page(self.dean, script=False)
        self._go(page, LIST)
        page.get_by_role("link", name="Midterms", exact=True).click()
        page.wait_for_url(f"**{self._of(self.saved)}")
        expect(page.locator(".rt-exams .rt-code")).to_have_count(5)
        # The department files are put together by the script; the whole timetable is a link.
        expect(page.locator("#examReadFilesBox")).to_be_hidden()
        with page.expect_download() as download:
            page.get_by_role("link", name="Whole timetable (Excel)").click()
        self.assertTrue(download.value.suggested_filename.endswith(".xlsx"))
        # An address that turns out to be a file is given up as a page.
        self.assertEqual([line.split("/")[-1] for line in self.trouble], [GIVEN_UP])
        self.trouble.clear()
        page = self._page(self.member, script=False)
        self._go(page, reverse("timetable_part_page", args=[self.classes.pk]))
        expect(page.locator(".rt-classes .rt-code")).to_have_count(3)
        expect(page.locator(".rt-classes .rt-empty")).to_have_count(2)
        self.assertEqual(self.trouble, [])
