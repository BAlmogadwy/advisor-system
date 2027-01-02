"""The instructors page laid out in Chromium, in English and in Arabic.

The jsdom suite (tests/frontend/instructor-management.test.cjs) covers what the page script does; this
covers what only a browser can. Nothing is cut, runs off the page or scrolls sideways at any width, in
fonts as wide as CI's too; every text can be read in light and dark; a finger can hit every control of
a phone; one person stands beside a list, or in its place where there is no room for both; the search
for an instructor stands whole beside what opened it; and who teaches a course is chosen, limited,
replaced and removed, with a mouse and with the keyboard alone, and stored.

The page is the real view over a made-up program and made-up people: it has courses of its own
department, of another college and of another department. What the window of the teaching times does is
in tests/test_instructor_time_rules_browser.py. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from itertools import pairwise, product

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings

from core.models import (
    AcademicAdvisor,
    ElectiveCourse,
    Instructor,
    InstructorTimeRule,
    ProgrammeRequirement,
)
from core.services import people_names
from core.services.timetable_pr4_instructor import normalise_instructor
from tests.info_sign_support import ask_the_sign
from tests.live_server_idle import live_server_paused
from tests.teachers_support import may_teach, teachers_now
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, SMALL_TARGETS, STILL, UNREADABLE
from tests.test_timetable_workspace_frame_browser import CONTRAST

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

WIDTHS = (1440, 1100, 1024, 820, 769, 390, 360, 320)
PHONES = (390, 360, 320)

# One program's plan, in the order of its terms: a plain name, the longest word a catalogue has, a
# course that nobody teaches, and a slot that has no course yet. The elective comes from the catalogue.
# STAT103 and FE1 are taught by another college, and the two of CS by another department.
PLAN = (
    (1, "AI111", "INTRODUCTION TO PROGRAMMING"),
    (2, "CS112", "PROGRAMMING AND SOFTWARE ENGINEERING FUNDAMENTALS"),
    (3, "AI221", "ARTIFICIAL INTELLIGENCE PROGRAMMING"),
    (3, "CS163", "DISCRETE STRUCTURES"),
    (3, "STAT103", "PRINCIPLES OF PROBABILITY AND STATISTICS"),
    (5, "AI361", "FOUNDATIONS OF MACHINE LEARNING"),
    (9, "FE1", "FREE ELECTIVE"),
)
COURSES = len(PLAN) + 2  # with the elective, and a code that the plan no longer has

# Whether a part lies whole inside the window, with nothing of the page over its corners.
WHOLE = """(part) => {
  const box = part.getBoundingClientRect(), at = (x, y) => part.contains(document.elementFromPoint(x, y));
  return { inside: box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight,
    over: at(box.left + 3, box.top + 12) && at(box.right - 3, box.bottom - 12),
    box: [box.left, box.top, box.right, box.bottom].map(Math.round) };
}"""
# The ring of the keyboard where it stands now, as the browser draws it.
RING = """() => {
  const style = getComputedStyle(document.activeElement);
  return { id: document.activeElement.id, drawn: style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) >= 1.5 || style.boxShadow !== 'none' };
}"""


def _person(name: str, other: str = "", **more) -> Instructor:
    return Instructor.objects.create(
        full_name=name, normalised_name=normalise_instructor(name), full_name_ar=other, **more
    )


class InstructorsBrowserTests(StaticLiveServerTestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        user = get_user_model().objects.create_superuser("im-browser", "im@example.test", None)
        client = Client()
        client.force_login(user)
        self.session = client.cookies[settings.SESSION_COOKIE_NAME].value
        for term, code, name in PLAN:
            ProgrammeRequirement.objects.create(
                program="AI",
                course_code=code,
                course_name=name,
                programme_term=term,
                credit_hours=3,
            )
        # A slot of the program itself: its courses are listed in its place.
        ProgrammeRequirement.objects.create(
            program="AI",
            course_code="AI1",
            course_name="PROGRAM ELECTIVE I",
            type="Program Elective",
            programme_term=7,
            credit_hours=3,
        )
        ElectiveCourse.objects.create(
            programme="AI",
            course_code="AI463",
            course_name="INFORMATION RETRIEVAL AND WEB SEARCH ENGINES",
            credit_hours=3,
        )
        self.hala = _person(
            "Dr Hala Omar",
            "د. هالة عمر",
            email="hala.omar@example.test",
            employee_no="4410023",
            department="AI",
            max_weekly_hours=5,
        )
        self.long = _person(
            "Dr Abdulrahman Mohammed Abdulaziz Al-Ghamdi", department="AI,DS,CS", max_weekly_hours=3
        )
        self.sami = _person("Dr Sami Noor", "د. سامي نور", department="DS")
        self.nada = _person("Dr Nada Saleh", department="AI", max_weekly_hours=12)
        self.gone = _person("Dr Yasir Qasim", department="AI", is_active=False)
        for code, who, limit in (
            ("AI221", self.hala, 2),
            ("AI221", self.long, None),
            ("STAT103", self.hala, None),
            ("AI463", self.sami, None),
            ("AI499", self.gone, None),
            ("CS112", self.sami, None),
            ("CS112", self.long, 1),
        ):
            may_teach("AI", code, who, most=limit)
        InstructorTimeRule.objects.create(
            instructor=self.hala, kind="unavailable", day_mask=31, start_minute=0, end_minute=780
        )
        self.advisor = AcademicAdvisor.objects.create(
            advisor_id="im-1",
            full_name="Dr Mohammed Abdulrahman Al-Harbi",
            email="mohammed.alharbi@example.test",
            department="AI, DS",
        )
        # The list of people knows the name: an instructor of another department is asked about.
        people_names.person_of_row(self.advisor, source=people_names.TEACHER_SCREEN)

    def _page(
        self,
        language: str,
        width: int = 1440,
        height: int = 900,
        *,
        theme: str = "light",
        wide_font: bool = False,
        forced_colors: str = "none",
        touch: bool = False,
        people: int = 4,
        courses: int = COURSES,
    ):
        """The page with its first list read: ``people`` who teach, and ``courses`` of the department."""
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
            color_scheme=theme,
            forced_colors=forced_colors,
            has_touch=touch,
        )
        self.addCleanup(context.close)
        context.add_cookies(
            [
                {"name": name, "value": value, "url": self.live_server_url}
                for name, value in (
                    (settings.SESSION_COOKIE_NAME, self.session),
                    (settings.LANGUAGE_COOKIE_NAME, language),
                )
            ]
        )
        context.add_init_script(
            f"try {{ localStorage.setItem('theme', '{theme}'); }} catch (e) {{}}"
        )
        if wide_font:
            context.add_init_script(WIDE_FONTS)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        page.goto(f"{self.live_server_url}/instructor-management/")
        page.add_style_tag(content=STILL)
        self.assertEqual(page.evaluate("document.documentElement.lang"), language)
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
        expect(page.locator("#caTable tr[data-course]")).to_have_count(courses)
        expect(page.locator("#caTable .table-group-row")).to_have_count(3)
        expect(page.locator("#imInstructorCount")).to_have_text(str(people))
        return page

    @staticmethod
    def _sized(page, width: int, height: int = 900) -> None:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_function(SETTLED, arg=width)

    def _taught(self, code: str) -> list[tuple[str, int | None]]:
        """Who teaches a course to the men, the main teacher first."""
        with live_server_paused(self.server_thread):
            names = dict(Instructor.objects.values_list("pk", "full_name"))
            return [(names[one], most) for one, most in teachers_now("AI", code)]

    def _more_courses(self, many: int) -> None:
        with live_server_paused(self.server_thread):
            for n in range(many):
                ProgrammeRequirement.objects.create(
                    program="AI",
                    course_code=f"ZZ{100 + n}",
                    course_name=f"MADE UP {n}",
                    programme_term=8,
                    credit_hours=3,
                )

    # ── what is drawn ────────────────────────────────────────────

    def _lists(self, page) -> Iterator[str]:
        """Every state of the page itself, one after another: it is there while its name is out."""
        yield "the courses"
        for code in ("AI111", "AI221"):
            page.locator(f'tr[data-course^="{code}"] .pick label').click()
        expect(page.locator("#caPicked")).to_be_visible()
        yield "two of them ticked"
        page.locator(f'tr[data-course^="AI221"] [data-ca-who="{self.long.pk}"]').click()
        page.locator("#caPopDetails").click()
        expect(page.locator("#imSideLoad li")).to_have_count(2)
        yield "one instructor beside them"
        page.locator("#imTabBtnRoster").click()
        page.locator("label:has(#imIncludeInactive)").click()
        expect(page.locator("#imInstructorTable tbody tr")).to_have_count(5)
        yield "the roster, with who is not active"
        page.locator(f'#imInstructorTable [data-im-open="{self.hala.pk}"]').click()
        expect(page.locator("#imSideWeek table")).to_be_visible()
        yield "one of them beside the roster"
        page.locator("#imTabBtnReport").click()
        expect(page.locator("#imLoadTable tbody tr")).to_have_count(4)
        yield "the load"
        page.locator(f'#imLoadTable [data-im-open="{self.hala.pk}"]').click()
        expect(page.locator("#imSideLoad li")).to_have_count(2)
        yield "one of them beside the load"

    def _windows(self, page) -> Iterator[tuple[str, str]]:
        """Each window over the page, with everything in it: its name, and where its words are."""
        page.locator("#imTabBtnRoster").click()
        page.locator("#imCreateInstructor").click()
        page.locator("#imInstructorSave").click()
        expect(page.locator("#imInstructorError")).to_be_visible()
        yield "a new instructor, refused", "#imInstructorDialog"
        page.locator("#imAdvisorPicker").click()
        expect(page.locator("#imAdvisorResults .im-ac-opt")).to_have_count(1)
        yield "the advisors to begin with", "#imInstructorDialog"
        page.keyboard.press("Escape")
        page.locator("#imInstructorName").fill(self.advisor.full_name)
        page.locator("#imInstructorDepartment").fill("CS")
        page.locator("#imInstructorSave").click()
        expect(page.locator("#imNameQuestion select")).to_be_visible()
        yield "whether it is the same person", "#imInstructorDialog"
        page.locator("#imModalCancel").click()
        page.locator(f'[data-im-rules="{self.hala.pk}"]').click()
        page.locator("#imRulesAddOnlyBetween").click()
        page.locator("#imRulesAddOnlyDays").click()
        page.locator("#imRulesSave").click()
        expect(page.locator("#imRulesError")).to_be_visible()
        yield "the times somebody can teach at, refused", "#imRulesDialog"
        page.locator("#imRulesCancel").click()

    def _assert_whole(self, language: str, wide_font: bool) -> None:
        page = self._page(language, wide_font=wide_font)
        wrong: dict[str, list] = {}
        seen = 0
        for state in self._lists(page):
            for width in WIDTHS:
                self._sized(page, width)
                found = page.evaluate(LAYOUT, "main")
                problems = found["problems"]
                if width in PHONES:
                    problems += page.evaluate(SMALL_TARGETS, "main")
                if problems:
                    wrong[f"{state}, {width} px"] = problems
                self.assertGreater(found["lines"], 12, f"{language}, {state}, {width} px")
            seen += 1
            self._sized(page, 1440)
        self.assertEqual(seen, 7)
        for state, part in self._windows(page):
            for width in (1440, 820, *PHONES):
                self._sized(page, width, 800)
                found = page.evaluate(LAYOUT, part)["problems"]
                # It lies over the page, also where it is wider than the part the page has.
                problems = [one for one in found if not one.startswith("cut in main#main-content")]
                if width in PHONES:
                    problems += page.evaluate(SMALL_TARGETS, part)
                whole = page.locator(part).evaluate(WHOLE)
                if not whole["inside"]:
                    problems.append(f"out of the window: {whole['box']}")
                if problems:
                    wrong[f"{state}, {width} px"] = problems
            seen += 1
            self._sized(page, 1440)
        self.assertEqual(wrong, {}, f"{language}, {'wide' if wide_font else 'own'} fonts")
        self.assertEqual(seen, 11)

    def test_nothing_is_cut_at_any_width(self) -> None:
        self._assert_whole("en", wide_font=False)

    def test_nothing_is_cut_at_any_width_in_arabic(self) -> None:
        self._assert_whole("ar", wide_font=False)

    def test_nothing_is_cut_in_a_wide_font(self) -> None:
        self._assert_whole("en", wide_font=True)

    def test_nothing_is_cut_in_a_wide_font_in_arabic(self) -> None:
        self._assert_whole("ar", wide_font=True)

    def test_the_longest_name_of_a_day_has_room_on_the_smallest_phone(self) -> None:
        """In Arabic it is 44 px wide in the letters from the web, wider than in installed ones."""
        page = self._page("ar")
        page.locator("#imTabBtnRoster").click()
        page.locator(f'[data-im-rules="{self.hala.pk}"]').click()
        expect(page.locator("#imRulesDialog .im-week").first).to_be_visible()
        self._sized(page, 320)
        rooms = page.locator("#imRulesDialog .im-week thead th:not(:first-child)").evaluate_all(
            "(days) => days.map((day) => day.getBoundingClientRect().width)"
        )
        self.assertEqual(len(rooms) % 5, 0)
        self.assertGreaterEqual(min(rooms), 44)

    def test_a_window_keeps_its_head_and_its_button_in_sight(self) -> None:
        """However low the screen is, with why it was refused: what is between them scrolls."""
        out_of_sight = """(part) => [...document.querySelectorAll(`${part} :is(.ux-dialog-title, .ux-dialog-head > .btn, .ux-dialog-foot > *)`)]
          .filter((one) => one.checkVisibility())
          .map((one) => [one.textContent.trim() || one.getAttribute('aria-label'), one.getBoundingClientRect()])
          .filter(([, box]) => box.top < 0 || box.bottom > innerHeight || box.height < 8).map(([words]) => words)"""
        foot = """(part) => { const [said, ...buttons] = [...document.querySelectorAll(`${part} .ux-dialog-foot > *`)]
          .filter((one) => one.checkVisibility()).map((one) => one.getBoundingClientRect());
          return { buttons: buttons.length, rows: new Set(buttons.map((box) => Math.round(box.top))).size, over: buttons[0].top - said.bottom }; }"""
        for language in ("en", "ar"):
            page = self._page(language)
            for state, part in self._windows(page):
                for width, height in ((1100, 520), (390, 560), (320, 480)):
                    self._sized(page, width, height)
                    with self.subTest(f"{language}, {state}, {width}x{height}"):
                        self.assertEqual(page.evaluate(out_of_sight, part), [])
                        # The words of the refusal never part the two buttons.
                        at = page.evaluate(foot, part)
                        self.assertEqual((at["buttons"], at["rows"]), (2, 1))
                        if width in PHONES:
                            self.assertGreaterEqual(at["over"], 0)
                self._sized(page, 1440)

    def _assert_readable(self, theme: str) -> None:
        page = self._page("en", theme=theme)

        def look(state: str) -> None:
            for width in (1440, 390):
                self._sized(page, width)
                found = page.evaluate(UNREADABLE)
                with self.subTest(f"{theme}, {state}, {width} px"):
                    self.assertEqual(found["weak"], [])
                    self.assertGreater(found["checked"], 15)
            self._sized(page, 1440)

        for state in self._lists(page):
            look(state)
        for state, _part in self._windows(page):
            look(state)
        # The search stands outside the page's own part.
        page.locator("#imTabBtnAssignments").click()
        page.locator(f'tr[data-course^="AI221"] [data-ca-who="{self.hala.pk}"]').click()
        expect(page.locator("#caPopResults .ca-pop-opt")).to_have_count(4)
        words = ["#caPopTitle", "#caPopSearch"]
        words += ["#caPopRemove", "#caPopRemoveAll", "#caPopDetails"]
        options = '.ca-pop-opt[aria-disabled="false"]'
        words += [f"{options} > bdi", f"{options} > span"]
        found = [one for one in page.evaluate(CONTRAST, words) if "nothing matches" not in one]
        self.assertEqual(found, [], theme)

    def test_every_text_can_be_read_in_light(self) -> None:
        self._assert_readable("light")

    def test_every_text_can_be_read_in_dark(self) -> None:
        self._assert_readable("dark")

    def test_a_computer_shows_the_work_without_scrolling_the_page(self) -> None:
        """The heads stay over their columns while the people scroll under them, and the person beside
        them stays where they are."""
        with live_server_paused(self.server_thread):
            for n in range(30):
                _person(f"Dr Made Up {n}", department="AI")
        look = """() => {
          const box = (one) => document.querySelector(one).getBoundingClientRect(), wrap = document.querySelector('#imTabRoster .table-wrap');
          const last = [...document.querySelectorAll('#imInstructorTable tbody tr')].at(-1);
          wrap.scrollTop = wrap.scrollHeight;
          return { page: document.documentElement.scrollHeight - innerHeight, main: document.querySelector('main').scrollHeight - document.querySelector('main').clientHeight,
            scrolled: wrap.scrollTop, head: box('#imInstructorTable thead th').top - wrap.getBoundingClientRect().top,
            last: last.getBoundingClientRect().bottom - wrap.getBoundingClientRect().bottom, name: box('#imSideName').top - wrap.getBoundingClientRect().top };
        }"""
        for language in ("en", "ar"):
            page = self._page(language, 1280, 640, people=34)
            page.locator("#imTabBtnRoster").click()
            page.locator(f'[data-im-open="{self.hala.pk}"]').click()
            expect(page.locator("#imSideWeek table")).to_be_visible()
            found = page.evaluate(look)
            self.assertLessEqual(found["page"], 0, f"{language}: {found}")
            self.assertLessEqual(found["main"], 1, f"{language}: {found}")
            self.assertGreater(found["scrolled"], 100, f"{language}: nothing to scroll: {found}")
            self.assertAlmostEqual(found["head"], 0, delta=1.5, msg=f"{language}: {found}")
            self.assertLessEqual(found["last"], 1, f"{language}: {found}")
            self.assertLess(abs(found["name"]), 60, f"{language}: {found}")
            page.context.close()

    # ── one person, beside a list ────────────────────────────────

    def test_a_person_stands_beside_the_list_or_in_its_place(self) -> None:
        places = """() => { const box = (id) => document.getElementById(id).getBoundingClientRect(), list = box('imTabRoster'), side = box('imSide');
          return { list: [list.left, list.right, list.top, list.width], side: [side.left, side.right, side.top, side.width], width: innerWidth }; }"""
        for language in ("en", "ar"):
            for width in (1440, 1100, 820, 390):
                where = f"{language} {width}px"
                page = self._page(language, width)
                page.locator("#imTabBtnRoster").click()
                name = page.locator(f'#imInstructorTable [data-im-open="{self.hala.pk}"]')
                name.click()
                expect(page.locator("#imSide")).to_be_visible()
                expect(page.locator("#imSideName")).to_have_text("Dr Hala Omar")
                expect(name).to_have_attribute("aria-expanded", "true")
                at = page.evaluate(places)
                if width > 1024:
                    # At the end of the line, as high as the list, and the list keeps its room.
                    (start, end) = (at["list"], at["side"])
                    if language == "ar":
                        (start, end) = (at["side"], at["list"])
                    self.assertAlmostEqual(start[1], end[0], delta=1.5, msg=f"{where}: {at}")
                    self.assertAlmostEqual(at["list"][2], at["side"][2], delta=1, msg=where)
                    self.assertGreater(at["list"][3], 440, f"{where}: {at}")
                    page.locator("#imSideClose").click()
                else:
                    # What is asked of the list goes with it.
                    expect(page.locator("#imTabRoster")).to_be_hidden()
                    expect(page.locator("#imIncludeInactive")).to_be_hidden()
                    self.assertGreater(at["side"][3], 380, f"{where}: {at}")
                    self.assertLess(at["side"][2], 200, f"{where}: it begins out of sight: {at}")
                    expect(page.locator("#imSideName")).to_be_focused()
                    page.locator("#imSideBack").click()
                expect(page.locator("#imSide")).to_be_hidden()
                expect(page.locator("#imTabRoster")).to_be_visible()
                expect(name).to_be_focused()
                if width <= 1024:
                    # Who searches wants the list: it is there again.
                    name.click()
                    expect(page.locator("#imTabRoster")).to_be_hidden()
                    page.locator("#imInstructorSearch").fill("sami")
                    expect(page.locator("#imSide")).to_be_hidden()
                    expect(page.locator("#imInstructorTable tbody tr")).to_have_count(1)
                    expect(page.locator("#imInstructorSearch")).to_be_focused()
                page.context.close()

    def test_the_periods_show_in_windows_high_contrast(self) -> None:
        """Forced colours drop a ground: what the rules leave is told apart by more than that."""
        cells = """() => [...document.querySelectorAll('#imSideWeek td')].map(cell => {
          const s = getComputedStyle(cell); return [cell.dataset.open, s.backgroundColor, s.borderTopStyle]; })"""
        page = self._page("en", forced_colors="active")
        page.locator("#imTabBtnRoster").click()
        page.locator(f'[data-im-open="{self.hala.pk}"]').click()
        expect(page.locator("#imSideWeek table")).to_be_visible()
        looks = {state: set() for state in ("true", "false")}
        for state, ground, edge in page.evaluate(cells):
            looks[state].add((ground, edge))
        self.assertEqual([len(looks["true"]), len(looks["false"])], [1, 1], looks)
        (left, closed) = (looks["true"].pop(), looks["false"].pop())
        self.assertNotEqual(left[0], closed[0], "the same ground")
        self.assertEqual((left[1], closed[1]), ("none", "solid"))

    # ── the search for an instructor ─────────────────────────────

    def test_the_search_stands_whole_beside_what_opened_it(self) -> None:
        """Where a finger types it stands at the top, clear of the keyboard, and stays there."""
        mouse = ((1440, 900), (1100, 560), (820, 700), (768, 640))
        finger = ((1024, 768), (844, 390), (667, 375), (390, 640), (320, 560))
        scrolled = """() => [document.querySelector('main'), document.querySelector('#imTabAssignments .table-wrap')]
          .map((one) => { const at = one.scrollTop; one.scrollTop += one.scrollTop ? -40 : 40; return Math.abs(one.scrollTop - at); }).some((by) => by > 20)"""
        for language, (width, height) in product(("en", "ar"), mouse + finger):
            touch = (width, height) in finger
            page = self._page(language, width, height, touch=touch)
            self.assertEqual(page.evaluate("matchMedia('(pointer: coarse)').matches"), touch)
            for code in ("AI111", "AI463"):
                where = f"{language} {width}x{height} {code}"
                opener = page.locator(f'tr[data-course^="{code}"] .ca-teacher-name')
                opener.click()
                pop = page.locator("#caPop")
                expect(pop).to_be_visible()
                expect(page.locator("#caPopSearch")).to_be_focused()
                expect(pop.locator(".ca-pop-opt")).to_have_count(4)
                whole = pop.evaluate(WHOLE)
                self.assertTrue(whole["inside"] and whole["over"], f"{where}: {whole}")
                self.assertEqual(page.evaluate(LAYOUT, "#caPop")["problems"], [], where)
                at, its = opener.bounding_box(), pop.bounding_box()
                if touch or width <= 768:
                    self.assertLess(its["y"], 1, where)
                    self.assertAlmostEqual(its["width"], min(width, 640), delta=1, msg=where)
                    self.assertAlmostEqual(
                        its["x"], (width - its["width"]) / 2, delta=1, msg=f"{where}: in the middle"
                    )
                    self.assertEqual(page.evaluate(SMALL_TARGETS, "#caPop"), [], where)
                    for option in pop.locator(".ca-pop-opt").all():
                        self.assertGreaterEqual(option.bounding_box()["height"], 43.5, where)
                    # The keyboard that opens for it can move the page.
                    if height < 600:
                        self.assertTrue(page.evaluate(scrolled), f"{where}: nothing to scroll")
                        page.evaluate("new Promise((done) => setTimeout(done, 100))")
                        self.assertEqual(pop.bounding_box(), its, where)
                    # Its last name can be reached in what the keyboard leaves of the screen.
                    pop.evaluate("(pop) => pop.style.setProperty('--seen', '190px')")
                    last = pop.locator(".ca-pop-opt").last
                    last.scroll_into_view_if_needed()
                    for part in (pop, last):
                        box = part.bounding_box()
                        self.assertLessEqual(box["y"] + box["height"], 190.5, where)
                    pop.evaluate("(pop) => pop.style.removeProperty('--seen')")
                else:
                    apart = max(
                        its["y"] - at["y"] - at["height"], at["y"] - its["y"] - its["height"]
                    )
                    self.assertAlmostEqual(apart, 6, delta=1.5, msg=f"{where}: {at} {its}")
                    near = (at["x"] + at["width"]) - (its["x"] + its["width"])
                    if language == "en":
                        near = its["x"] - at["x"]
                    self.assertLess(abs(near), 130, f"{where}: {at} {its}")
                page.keyboard.press("Escape")
                expect(pop).to_be_hidden()
                expect(opener).to_be_focused()
            page.context.close()

    def test_the_search_stays_while_its_own_names_are_scrolled(self) -> None:
        """It goes when the list under it scrolls, for then it stands beside another course."""
        with live_server_paused(self.server_thread):
            for n in range(30):
                _person(f"Dr Made Up {n}", department="AI")
        self._more_courses(40)
        page = self._page("en", 1280, 640, people=34, courses=COURSES + 40)
        page.locator('tr[data-course^="AI111"] .ca-teacher-name').click()
        results = page.locator("#caPopResults")
        expect(results.locator(".ca-pop-opt")).to_have_count(34)
        # A scroll from before the press, which the browser reports only now, moves nothing.
        page.evaluate(
            "document.querySelector('#imTabAssignments .table-wrap').dispatchEvent(new Event('scroll'))"
        )
        expect(page.locator("#caPop")).to_be_visible()
        results.hover()
        page.mouse.wheel(0, 400)
        page.wait_for_function("document.getElementById('caPopResults').scrollTop > 100")
        expect(page.locator("#caPop")).to_be_visible()
        page.mouse.move(600, 560)
        page.mouse.wheel(0, 300)
        expect(page.locator("#caPop")).to_be_hidden()

    # ── who teaches a course ─────────────────────────────────────

    def test_who_teaches_a_course_is_chosen_limited_replaced_and_removed(self) -> None:
        for language, width in (("en", 1440), ("ar", 390)):
            with self.subTest(language=language, width=width):
                page = self._page(language, width)
                row = page.locator('tr[data-course^="AI111"]')
                row.locator("[data-ca-assign]").click()
                # The server looks for what is typed: an address too, and everybody of the program.
                page.locator("#caPopSearch").fill("nada")
                option = page.locator("#caPopResults .ca-pop-opt")
                expect(option).to_have_count(1)
                option.click()
                name = row.locator("[data-ca-who]")
                expect(name).to_have_text("Dr Nada Saleh")
                expect(name).to_be_focused()
                self.assertEqual(self._taught("AI111"), [("Dr Nada Saleh", None)])

                limit = row.locator("[data-ca-limit]")
                limit.fill("3")
                limit.press("Tab")
                expect(limit).to_have_attribute("value", "3")
                self.assertEqual(self._taught("AI111"), [("Dr Nada Saleh", 3)])

                # Another one in the same place takes the limit over.
                name.click()
                page.locator(f'#caPopResults [data-id="{self.sami.pk}"]').click()
                expect(name).to_have_text("Dr Sami Noor")
                self.assertEqual(self._taught("AI111"), [("Dr Sami Noor", 3)])

                # And one more, after the first.
                row.locator("[data-ca-assign]").click()
                page.locator(f'#caPopResults [data-id="{self.hala.pk}"]').click()
                expect(name).to_have_count(2)
                both_now = [("Dr Sami Noor", 3), ("Dr Hala Omar", None)]
                self.assertEqual(self._taught("AI111"), both_now)
                # Away again: one after the other, or both at once.
                one, both = ("#caPopRemove", 1), ("#caPopRemoveAll", 0)
                for way, left in [one, ("#caPopRemove", 0)] if language == "en" else [both]:
                    name.first.click()
                    page.locator(way).click()
                    expect(name).to_have_count(left)
                self.assertEqual(self._taught("AI111"), [])
                expect(row.locator(".ca-nobody")).to_be_visible()
                page.context.close()

    def test_the_keyboard_alone_finds_and_gives_an_instructor(self) -> None:
        for theme in ("light", "dark"):
            page = self._page("en", theme=theme)
            row = page.locator('tr[data-course^="AI361"]')
            row.locator("input[name=pick]").focus()
            page.keyboard.press("Tab")
            expect(row.locator("[data-ca-assign]")).to_be_focused()
            self.assertTrue(page.evaluate(RING)["drawn"], theme)
            page.keyboard.press("Enter")
            expect(page.locator("#caPopSearch")).to_be_focused()
            page.keyboard.type("dr")
            options = page.locator("#caPopResults .ca-pop-opt")
            expect(options).to_have_count(4)
            for _ in range(2):
                page.keyboard.press("ArrowDown")
            marked = page.locator('#caPopResults [aria-selected="true"]')
            expect(marked).to_have_count(1)
            chosen = marked.locator("bdi").inner_text()
            self.assertEqual(
                marked.get_attribute("id"),
                page.locator("#caPopSearch").get_attribute("aria-activedescendant"),
            )
            page.keyboard.press("Enter")
            name = row.locator("[data-ca-who]")
            expect(name).to_have_text(chosen)
            expect(name).to_be_focused()
            self.assertTrue(page.evaluate(RING)["drawn"], theme)
            self.assertEqual([one[0] for one in self._taught("AI361")], [chosen])
            # And away again, from the same place.
            page.keyboard.press("Enter")
            expect(page.locator("#caPopSearch")).to_be_focused()
            for _ in range(20):
                page.keyboard.press("Tab")
                if page.evaluate("document.activeElement.id") == "caPopRemove":
                    break
            page.keyboard.press("Enter")
            expect(row.locator("[data-ca-assign]")).to_be_focused()
            self.assertEqual(self._taught("AI361"), [])
            page.context.close()

    def test_an_instructor_is_added_to_the_ticked_courses(self) -> None:
        """Who taught them stays. What can be done with them stays at the foot of the window, under
        a list of any length."""
        foot = """() => { const box = document.getElementById('caPicked').getBoundingClientRect();
          const on = document.elementFromPoint((box.left + box.right) / 2, box.top + 4);
          return { bottom: innerHeight - box.bottom, seen: document.getElementById('caPicked').contains(on) }; }"""
        # How much there is to scroll to under the last thing on the page.
        empty = """() => { const main = document.querySelector('main'), seen = [...main.children].filter((one) => one.getClientRects().length);
          return Math.round(main.getBoundingClientRect().top - main.scrollTop + main.scrollHeight - Math.max(...seen.map((one) => one.getBoundingClientRect().bottom))); }"""
        self._more_courses(30)
        teach: dict[str, list[str]] = {"AI111": [], "STAT103": ["Dr Hala Omar"]}
        for width, height, one in (
            (1440, 900, self.nada),
            (1440, 560, self.sami),
            (390, 640, self.hala),
        ):
            page = self._page("en", width, height, courses=COURSES + 30)
            expect(page.locator("#caPicked")).to_be_hidden()
            self.assertLessEqual(page.evaluate(empty), 1, f"{width}px")
            for code in ("AI111", "STAT103"):
                box = page.locator(f'tr[data-course^="{code}"] .pick label')
                box.scroll_into_view_if_needed()
                stood = box.bounding_box()
                box.click()
                self.assertEqual(box.bounding_box(), stood, f"{width}px: a tick moves no row")
            expect(page.locator("#caPickedCount")).to_have_text("2")
            page.evaluate("scrollTo(0, 0)")
            at = page.evaluate(foot)
            self.assertTrue(at["seen"], f"{width}px: {at}")
            self.assertAlmostEqual(at["bottom"], 0, delta=1.5, msg=f"{width}px: {at}")
            page.locator("#caBulkAssign").click()
            expect(page.locator("#caPopResults .ca-pop-opt")).to_have_count(4)
            whole = page.locator("#caPop").evaluate(WHOLE)
            self.assertTrue(whole["inside"] and whole["over"], f"{width}px: {whole}")
            page.locator(f'#caPopResults [data-id="{one.pk}"]').click()
            for code, names in teach.items():
                if one.full_name not in names:
                    names.append(one.full_name)
                who = page.locator(f'tr[data-course^="{code}"] [data-ca-who]')
                expect(who).to_have_text(names)
                self.assertEqual([name for name, _most in self._taught(code)], names)
            expect(page.locator("#caPicked")).to_be_hidden()
            page.context.close()

    # ── the keyboard, and the signs ──────────────────────────────

    def test_the_arrows_go_through_the_lists_and_a_slash_to_their_search(self) -> None:
        for language, on in (("en", "ArrowRight"), ("ar", "ArrowLeft")):
            page = self._page(language)
            page.locator("#imTabBtnAssignments").focus()
            panels = (
                ("imTabBtnRoster", "imTabRoster", "imInstructorSearch"),
                ("imTabBtnReport", "imTabReport", "imInstructorSearch"),
                ("imTabBtnAssignments", "imTabAssignments", "caSearch"),
            )
            for tab, panel, search in panels:
                page.keyboard.press(on)
                expect(page.locator(f"#{tab}")).to_be_focused()
                expect(page.locator(f"#{tab}")).to_have_attribute("aria-selected", "true")
                expect(page.locator(f"#{panel}")).to_be_visible()
                page.keyboard.press("/")
                expect(page.locator(f"#{search}")).to_be_focused()
                self.assertEqual(page.locator(f"#{search}").input_value(), "")
                page.locator(f"#{tab}").focus()
            page.context.close()

    @override_settings(
        TIMETABLE_ONE_TEACHER_PER_SECTION=True, TIMETABLE_INSTRUCTOR_LINKS_ENABLED=True
    )
    def test_every_sign_gives_its_words(self) -> None:
        for language, touch in (("en", False), ("ar", True)):
            width = 390 if touch else 1440
            page = self._page(language, width, touch=touch)
            expect(page.locator("#caTable .ux-info")).to_have_count(4)
            first = page.locator('[aria-describedby="caAssignedMeans"]')
            found = ask_the_sign(page, first, page.locator("#caSelectAll"))
            limits = page.locator('.ux-info[aria-describedby="caLimitsHelp"]')
            found += ask_the_sign(page, limits, first)
            # Over the department's own courses, and over those of other colleges.
            (own, colleges) = (page.locator(f'[aria-describedby="caPart{n}"]') for n in (0, 1))
            found += ask_the_sign(page, own, limits)
            last_own = page.locator('tr[data-course^="AI499"] [data-ca-clear]')
            found += ask_the_sign(page, colleges, last_own)
            page.locator("#imTabBtnReport").click()
            expect(page.locator("#imReportFigures")).to_be_visible()
            hours = page.locator('[aria-describedby="imHoursMean"]')
            found += ask_the_sign(page, hours, page.locator("#imTabBtnReport"))
            self.assertEqual(found, [], f"{language} {width}px")
            page.context.close()


def test_the_widths_are_on_both_sides_of_every_change() -> None:
    """The page changes at 1024, 768 and 640 px: a width on each side of every one is looked at."""
    for line in (1024, 768, 640):
        assert any(low <= line < high for high, low in pairwise(WIDTHS))
