"""Real-browser checks of the Group Availability page.

The service tests prove the aggregation math.  These tests cover the parts assembled by JavaScript:
partial-coverage wording, registered-only sourcing, the continuous ten-minute view, stale-response
protection, the keyboard, and the page itself: nothing is cut at any width, every number can be read on
its shade, and who is busy at a time stands beside the grid, or at the foot of a phone.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterable, Iterator
from io import BytesIO
from itertools import pairwise
from unittest import mock

# Playwright's synchronous API runs through a greenlet.  Fixture creation is
# still synchronous ORM work, while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook

from core.models import Student, StudentTermSection, TermSection, TermSectionMeeting
from core.services.group_availability import MAX_STUDENTS
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR, set_user_scope
from tests.info_sign_support import ask_the_sign
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, SMALL_TARGETS, STILL, UNREADABLE
from tests.test_timetable_workspace_frame_browser import CONTRAST

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

YEAR = "1448"
TERM = "1"

REGISTERED_ID = 8801001
REGISTERED_ID_2 = 8801002
NO_SCHEDULE_ID = 8801003
PARTLY_ID = 8801004
UNKNOWN_ID = 8899999

WIDTHS = (1440, 1100, 1024, 820, 769, 390, 360, 320)
PHONES = (390, 360, 320)

# Twelve students with a timetable. How many of them are busy, with what, and when: that leaves every
# shade of the grid, from one who is free to all twelve.
GROUP = range(8802001, 8802013)
CLASSES = (
    (11, "CS431", "M10", "SUN", "09:00", "10:15"),
    (8, "STAT301", "M15", "MON", "10:30", "11:45"),
    (6, "MATH320", "M8", "TUE", "13:00", "14:15"),
    (3, "IS482", "M2", "WED", "14:30", "15:45"),
    (1, "GS115", "M21", "THU", "16:00", "17:15"),
)
BANDS = ["0–3", "4–5", "6–8", "9–10", "11", "12"]

LECTURES, DAY = "#gaPanelLecture", "#gaPanelTimeline"
COMPUTE = "**/ops/group-availability/compute/"

# Scrolls the page until an element ends at the foot of the window. The window itself never scrolls.
TO_THE_FOOT = """(one) => { let box = one.parentElement;
  while (box && !(/auto|scroll/.test(getComputedStyle(box).overflowY) && box.scrollHeight > box.clientHeight + 1)) box = box.parentElement;
  (box || document.scrollingElement).scrollTop += one.getBoundingClientRect().bottom - innerHeight + 2; }"""

# Who is not in the numbers: each group's name with how many they are, and its students.
LEFT_OUT = """(parts) => Object.fromEntries(parts.map((part) => [
  [...part.querySelector('h2').childNodes].map((one) => one.textContent).join(' '),
  [...part.querySelectorAll('li')].map((row) => [...row.children].map((one) => one.textContent).join(' '))]))"""
# A computer: what scrolls when its end is asked for, and what stays in sight.
PANES = """() => {
  const box = (one) => document.querySelector(one).getBoundingClientRect(), root = document.documentElement;
  const week = document.querySelector('.ga-main'), people = document.querySelector('#gaPeople');
  for (const one of [week, people]) one.scrollTop = one.scrollHeight;
  const last = [...document.querySelectorAll('#gaPanelTimeline tbody tr')].at(-1).getBoundingClientRect();
  return { page: root.scrollHeight - innerHeight, main: document.querySelector('main').scrollHeight - document.querySelector('main').clientHeight,
    week: week.scrollTop, people: people.scrollTop, head: box('#gaPanelTimeline thead th').top - week.getBoundingClientRect().top,
    last: last.bottom - innerHeight, button: innerHeight - box('#gaCompute').bottom, best: box('#gaBest').top };
}"""
# Where the grid stands, the time that was chosen in it, and who is busy then.
PLACES = """() => {
  const box = (one) => { const at = document.querySelector(one).getBoundingClientRect(); return { left: at.left, right: at.right, top: at.top, bottom: at.bottom }; };
  return { grid: box('#gaPanelLecture table'), week: box('.ga-main'), detail: box('#gaDetail'), chosen: box('#gaPanelLecture .is-chosen'), height: innerHeight };
}"""
# The ring of the keyboard where it stands now, as the browser draws it.
RING = """() => { const style = getComputedStyle(document.activeElement);
  return style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) >= 1.5 || style.boxShadow !== 'none'; }"""


class GroupAvailabilityBrowserTests(StaticLiveServerTestCase):
    """Exercise the production template, JavaScript, endpoint, and service."""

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

    # ── Browser and deterministic timetable fixtures ──────────
    def _session_cookie(self, advisor_id: str | None) -> dict[str, str]:
        """A head of department, who may ask for any student, or an ADVISOR."""
        role = ROLE_GENERAL_ADVISOR if advisor_id is None else ROLE_ADVISOR
        user = get_user_model().objects.get_or_create(username=f"browser-{role}")[0]
        user.groups.add(Group.objects.get_or_create(name=role)[0])
        set_user_scope(user.id, advisor_id=advisor_id or "")
        client = Client()
        client.force_login(user)
        return {
            "name": settings.SESSION_COOKIE_NAME,
            "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
            "url": self.live_server_url,
        }

    def _page(
        self,
        language: str = "en",
        width: int = 1280,
        height: int = 900,
        *,
        advisor_id: str | None = None,
        theme: str = "light",
        wide_font: bool = False,
        forced_colors: str = "none",
        touch: bool = False,
    ):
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
                self._session_cookie(advisor_id),
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": language,
                    "url": self.live_server_url,
                },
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
        page.goto(f"{self.live_server_url}{reverse('group_availability_page')}")
        page.add_style_tag(content=STILL)
        # The page's script is there once it has said what the week is waiting for.
        expect(page.locator("#gaEmptySaid")).not_to_be_empty()
        self.assertEqual(page.evaluate("document.documentElement.lang"), language)
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
        return page

    @staticmethod
    def _sized(page, width: int, height: int = 900) -> None:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_function(SETTLED, arg=width)

    @staticmethod
    def _student(student_id: int, name: str) -> None:
        Student.objects.get_or_create(
            student_id=student_id, defaults={"name": name, "program": "DS", "section": "M"}
        )

    @staticmethod
    def _class(
        student_ids: Iterable[int], course_key: str, section: str, *when: str, source: str = ""
    ) -> None:
        """One section, at ``when`` (a day, from, to) or without a time, and who is registered in it."""
        code = course_key.rstrip("0123456789")
        term_section = TermSection.objects.create(
            academic_year=YEAR,
            term=TERM,
            course_code=code,
            course_number=course_key[len(code) :],
            course_key=course_key,
            course_name=course_key,
            section=section,
            source_tag="browser-test",
        )
        if when:
            day, start, end = when
            TermSectionMeeting.objects.create(
                term_section=term_section, day=day, start_time=start, end_time=end
            )
        for student_id in student_ids:
            StudentTermSection.objects.create(
                student_id=student_id,
                academic_year=YEAR,
                term=TERM,
                term_section=term_section,
                source=source or "scraper_timetable",
            )

    def _seed_partial_group(self) -> list[int]:
        # The off-grid registrar meeting overlaps exactly the 12:00 and 12:10
        # timeline periods.  A second registered schedule supplies a standard
        # lecture-grid conflict.
        self._student(REGISTERED_ID, "Registered Student")
        self._class([REGISTERED_ID], "DS431", "M1", "TUE", "12:05", "12:15")
        self._student(REGISTERED_ID_2, "Registered Student 2")
        self._class([REGISTERED_ID_2], "DS432", "M2", "WED", "09:00", "10:15")
        self._student(NO_SCHEDULE_ID, "No Timetable")
        return [REGISTERED_ID, REGISTERED_ID_2, NO_SCHEDULE_ID, UNKNOWN_ID]

    def _seed_one_registered_student(self) -> None:
        self._student(REGISTERED_ID, "Registered Student")
        self._class([REGISTERED_ID], "DS431", "M1", "MON", "09:00", "10:15")

    def _seed_group(self) -> list[int]:
        """Twelve with a timetable, recorded as the registrar writes names."""
        for n, student_id in enumerate(GROUP):
            name = ("MOHAMMED ABDULRAHMAN ABDULAZIZ AL-GHAMDI", f"SALEH NASSER {n}")[n % 2]
            self._student(student_id, name)
        for many, course_key, section, *when in CLASSES:
            self._class(GROUP[:many], course_key, section, *when)
        # Everybody has a timetable, also who is free at all the times above.
        self._class(GROUP[11:], "GS101", "M1", "THU", "19:00", "20:15")
        return list(GROUP)

    def _seed_group_and_who_is_not_counted(self) -> list[int]:
        """The twelve; somebody without a timetable, a number nobody has, and somebody with one class
        that has a time and one without."""
        ids = self._seed_group()
        self._student(NO_SCHEDULE_ID, "ABDULAZIZ MOHAMMED ABDULRAHMAN AL-SHEHRI")
        self._student(PARTLY_ID, "KHALID OMAR")
        self._class([PARTLY_ID], "CS499", "M4", "SUN", "09:00", "10:15")
        self._class([PARTLY_ID], "CS498", "M5")
        return [*ids, PARTLY_ID, NO_SCHEDULE_ID, UNKNOWN_ID]

    @staticmethod
    def _compute(page, ids: Iterable[int]) -> None:
        page.locator("#gaIds").fill("\n".join(str(student_id) for student_id in ids))
        page.locator("#gaCompute").click()
        expect(page.locator("#gaSummary")).to_be_visible(timeout=10_000)

    @staticmethod
    def _cell(page, panel: str, row: int, day: int):
        """One period of a grid: its row, and the day counted from Sunday."""
        return page.locator(f"{panel} tbody tr").nth(row).locator("td button").nth(day)

    def _assert_waits_for_numbers(self, page) -> None:
        """No representation of a result is left."""
        assert page.locator("table.ga-grid").count() == 0
        expect(page.locator("#gaEmpty")).to_be_visible()
        expect(page.locator("#gaSummary")).to_be_hidden()
        expect(page.locator("#gaPeople")).to_be_hidden()
        expect(page.locator("#gaLegend")).to_be_hidden()
        expect(page.locator("#gaDetail")).to_be_hidden()
        assert page.locator("#gaCaution").inner_text() == ""

    # ── Partial coverage + registered source + full-day timeline ──
    def test_partial_coverage_keeps_results_warnings_source_and_full_timeline(self):
        ids = self._seed_partial_group()
        page = self._page()
        self._compute(page, ids)

        assert page.locator("#gaStatus").inner_text() == "Timetables found: 2 of 4"
        caution = page.locator("#gaCaution")
        assert caution.inner_text() == (
            "Not counted: 2 of 4. These students may be busy at any of these times."
        )
        assert page.locator("#gaFlags section").evaluate_all(LEFT_OUT) == {
            "Not found 1": [str(UNKNOWN_ID)],
            "No timetable found 1": [f"{NO_SCHEDULE_ID} No Timetable"],
        }
        # "Everyone" would overstate partial results as certainty for the whole
        # pasted group.  It must not be anywhere in the rendered result.
        shown = page.locator(".ga-page").inner_text()
        assert "Times when all who are counted are free" in shown
        assert "everyone" not in shown.lower()
        assert "free for all" not in shown.lower()

        # The source is registrar-only, and explicit.
        source = page.locator("#gaFreeMeans").text_content()
        assert "registered timetables of the running term (Term 1, 1448)" in source
        assert "Expected" not in page.locator(".ga-page").text_content()
        assert "Working" not in page.locator(".ga-page").text_content()
        assert "of 2 registered timetables" in page.locator(f"{LECTURES} caption").text_content()

        def periods(panel: str) -> list[str]:
            return page.locator(f"{panel} tbody th").all_text_contents()

        lectures = periods(LECTURES)
        assert (len(lectures), lectures[-1]) == (8, "17:15–18:30")
        page.locator("#gaTabLab").click()
        labs = periods("#gaPanelLab")
        assert (len(labs), labs[-1]) == (6, "16:50–18:30")
        page.locator("#gaTabTimeline").click()
        expect(page.locator(DAY)).to_be_visible()
        steps = periods(DAY)
        assert (len(steps), steps[0], steps[-1]) == (57, "09:00–09:10", "18:20–18:30")
        # Noon is never omitted.
        assert steps[18:21] == ["12:00–12:10", "12:10–12:20", "12:20–12:30"]

        tuesday = 2
        noon, after_noon, known_free = (self._cell(page, DAY, row, tuesday) for row in (18, 19, 20))
        assert noon.get_attribute("aria-label") == (
            "Tuesday 12:00–12:10. 1 free, 1 busy among 2 registered schedules."
        )
        assert "12:10–12:20. 1 free, 1 busy" in after_noon.get_attribute("aria-label")
        assert "12:20–12:30. 2 free, 0 busy" in known_free.get_attribute("aria-label")
        # One class, one block: its number stands at the top of it.
        assert [one.inner_text() for one in (noon, after_noon, known_free)] == ["1", "", "2"]

        page.locator("#gaTabLecture").click()
        page.locator(f'{LECTURES} .ga-cell-button[aria-label^="Wednesday 09:00"]').click()
        expect(page.locator("#gaDetail")).to_be_visible()
        detail = page.locator("#gaDetail").inner_text()
        assert "Wednesday 09:00–10:15" in detail
        assert "Free: 1 of 2" in detail
        assert "DS432 · M2" in detail
        assert "Registered Student 2" in detail
        assert str(REGISTERED_ID_2) in detail
        assert "Expected" not in detail
        assert "Working" not in detail

    def test_who_has_classes_without_a_time_is_counted_in_part(self):
        self._seed_group_and_who_is_not_counted()
        for language, said, part, note in (
            (
                "en",
                "Counted in part: 1 of 13. These students may be busy at more times than shown.",
                "Classes without a time 1",
                "Their other classes are counted.",
            ),
            (
                "ar",
                "محسوبون جزئيًا: 1 من 13. قد يكون هؤلاء الطلاب مشغولين في أوقات أكثر مما يظهر.",
                "شعب بلا وقت 1",
                "شعبهم الأخرى محسوبة.",
            ),
        ):
            page = self._page(language)
            self._compute(page, [*GROUP, PARTLY_ID])
            assert page.locator("#gaCaution").inner_text() == said
            # A name recorded in capitals is written as people write it.
            assert page.locator("#gaFlags section").evaluate_all(LEFT_OUT) == {
                part: [f"{PARTLY_ID} Khalid Omar"]
            }
            assert note in page.locator("#gaFlags").inner_text()

    # ── An ADVISOR sees which numbers are not among their students ──
    def _advisor_flags(self, language: str) -> dict[str, list[str]]:
        ids = self._seed_partial_group()
        Student.objects.filter(student_id=REGISTERED_ID).update(advisor_id="ADV-1")
        page = self._page(language, advisor_id="ADV-1")
        self._compute(page, ids)
        assert page.locator("#gaPeople li").count() == 1
        assert "1" in page.locator("#gaStatus").inner_text()
        return page.locator("#gaFlags section").evaluate_all(LEFT_OUT)

    def test_an_advisor_reads_which_numbers_are_not_among_their_students(self):
        left_out = [str(one) for one in (REGISTERED_ID_2, NO_SCHEDULE_ID, UNKNOWN_ID)]
        assert self._advisor_flags("en") == {"Not found among your students 3": left_out}

    def test_an_advisor_reads_it_in_arabic(self):
        left_out = [str(one) for one in (REGISTERED_ID_2, NO_SCHEDULE_ID, UNKNOWN_ID)]
        assert self._advisor_flags("ar") == {"غير موجود ضمن طلابك 3": left_out}

    # ── Input changes invalidate every representation of old data ──
    def test_editing_ids_immediately_hides_old_results_and_details(self):
        self._seed_one_registered_student()
        page = self._page()
        export_button = page.locator("#gaExport")
        expect(export_button).to_be_disabled()
        self._compute(page, [REGISTERED_ID])
        expect(export_button).to_be_enabled()

        conflict = page.locator(f'{LECTURES} .ga-cell-button[aria-label^="Monday 09:00"]')
        conflict.click()
        expect(page.locator("#gaDetail")).to_be_visible()

        page.locator("#gaIds").fill(f"{REGISTERED_ID}\n{UNKNOWN_ID}")

        expect(export_button).to_be_disabled()
        self._assert_waits_for_numbers(page)
        assert page.locator("#gaStatus").inner_text() == ""
        assert "IDs have changed" in page.locator("#gaEmpty").inner_text()

    # ── A cancelled request may finish, but may not repaint ──────
    def test_clear_during_delayed_compute_cannot_repopulate_stale_results(self):
        self._seed_one_registered_student()
        page = self._page()

        from core.services.group_availability import compute_group_availability

        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def delayed_compute(student_ids, *term, **scope):
            started.set()
            try:
                if not release.wait(timeout=8):
                    raise TimeoutError("browser test did not release delayed availability request")
                return compute_group_availability(student_ids, *term, **scope)
            finally:
                finished.set()

        try:
            with mock.patch(
                "core.group_availability_views.compute_group_availability",
                side_effect=delayed_compute,
            ):
                page.locator("#gaIds").fill(str(REGISTERED_ID))
                page.locator("#gaCompute").click()
                expect(page.locator("#gaExport")).to_be_disabled()
                assert started.wait(timeout=5), (
                    "the live endpoint never entered the delayed service"
                )

                page.locator("#gaClear").click()
                assert page.locator("#gaIds").input_value() == ""
                expect(page.locator("#gaExport")).to_be_disabled()
                expect(page.locator("#gaSummary")).to_be_hidden()

                release.set()
                assert finished.wait(timeout=5), "the delayed service did not finish"
                # Let the fetch rejection/late response handlers run in Chromium.
                page.wait_for_timeout(250)
        finally:
            release.set()

        assert page.locator("#gaIds").input_value() == ""
        assert page.locator("#gaStatus").inner_text() == ""
        self._assert_waits_for_numbers(page)
        expect(page.locator("#gaCompute")).to_be_enabled()

    def test_what_did_not_work_is_said_in_the_readers_language(self):
        """And the same numbers can be asked for again."""
        self._seed_one_registered_student()
        said = {
            "en": (
                "Enter at least one student ID.",
                "Too many requests. Wait a moment and try again.",
                "The timetables could not be read.",
                "The server did not answer. Check the connection and try again.",
            ),
            "ar": (
                "أدخل رقم طالب واحد على الأقل.",
                "طلبات كثيرة. انتظر قليلاً ثم حاول.",
                "تعذّرت قراءة الجداول.",
                "لم يستجب الخادم. تحقق من الاتصال وحاول مرة أخرى.",
            ),
        }
        for language, (nothing, often, broken, silent) in said.items():
            page = self._page(language)
            status, ids = page.locator("#gaStatus"), page.locator("#gaIds")
            page.locator("#gaCompute").click()
            expect(status).to_have_text(nothing)
            expect(ids).to_be_focused()
            expect(ids).to_have_attribute("aria-invalid", "true")
            ids.fill(str(REGISTERED_ID))
            expect(status).to_be_empty()
            expect(ids).to_have_attribute("aria-invalid", "false")
            for words, answer in (
                (often, lambda route: route.fulfill(status=429, json={"error": "Rate limit"})),
                (broken, lambda route: route.fulfill(status=500, body="<h1>Server Error</h1>")),
                (silent, lambda route: route.abort()),
            ):
                page.route(COMPUTE, answer)
                page.locator("#gaCompute").click()
                expect(status).to_have_text(words)
                expect(page.locator("#gaCompute")).to_be_enabled()
                expect(page.locator("#gaExport")).to_be_disabled()
                page.unroute(COMPUTE)
            self._compute(page, [REGISTERED_ID])
            expect(page.locator(f"{LECTURES} tbody tr")).to_have_count(8)

    # ── XLSX export always includes every grid, independent of active tab ──
    def test_xlsx_export_downloads_all_grids_and_invalidates_on_edit(self):
        self._seed_one_registered_student()
        page = self._page()
        export_button = page.locator("#gaExport")
        expect(export_button).to_be_disabled()
        self._compute(page, [REGISTERED_ID])
        expect(export_button).to_be_enabled()

        page.locator("#gaTabTimeline").click()
        with page.expect_download(timeout=15_000) as download_info:
            export_button.click()
        download = download_info.value

        assert download.suggested_filename.startswith("group_availability_")
        assert download.suggested_filename.endswith(".xlsx")
        workbook = load_workbook(BytesIO(download.path().read_bytes()), read_only=True)
        assert workbook.sheetnames == [
            "Summary",
            "Students",
            "Lecture 75m",
            "Lab 100m",
            "Full Day 10m",
        ]
        assert (
            workbook["Lecture 75m"].cell(row=workbook["Lecture 75m"].max_row, column=1).value
            == "17:15–18:30"
        )
        assert (
            workbook["Lab 100m"].cell(row=workbook["Lab 100m"].max_row, column=1).value
            == "16:50–18:30"
        )
        assert (
            workbook["Full Day 10m"].cell(row=workbook["Full Day 10m"].max_row, column=1).value
            == "18:20–18:30"
        )
        workbook.close()

        expect(export_button).to_be_enabled()
        assert export_button.get_attribute("aria-busy") == "false"
        page.locator("#gaIds").fill(f"{REGISTERED_ID}\n{UNKNOWN_ID}")
        expect(export_button).to_be_disabled()

    def test_editing_ids_during_xlsx_export_prevents_stale_download(self):
        self._seed_one_registered_student()
        page = self._page()
        self._compute(page, [REGISTERED_ID])
        export_button = page.locator("#gaExport")
        downloads = []
        page.on("download", lambda download: downloads.append(download))

        from core.services.group_availability_export import build_group_availability_xlsx

        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def delayed_export(result):
            started.set()
            try:
                if not release.wait(timeout=8):
                    raise TimeoutError("browser test did not release delayed XLSX export")
                return build_group_availability_xlsx(result)
            finally:
                finished.set()

        try:
            with mock.patch(
                "core.services.group_availability_export.build_group_availability_xlsx",
                side_effect=delayed_export,
            ):
                export_button.click()
                assert started.wait(timeout=5), "the live endpoint never entered XLSX export"
                expect(export_button).to_be_disabled()
                assert export_button.get_attribute("aria-busy") == "true"
                assert export_button.inner_text() == "Exporting…"

                page.locator("#gaIds").fill(f"{REGISTERED_ID}\n{UNKNOWN_ID}")
                expect(export_button).to_be_disabled()
                expect(page.locator("#gaSummary")).to_be_hidden()

                release.set()
                assert finished.wait(timeout=5), "the delayed XLSX export did not finish"
                page.wait_for_timeout(350)
        finally:
            release.set()

        assert downloads == []
        expect(export_button).to_be_disabled()
        assert export_button.get_attribute("aria-busy") == "false"
        assert export_button.inner_text() == "Export all grids"

    # ── Keyboard tabs, labelled conflicts, and focus restoration ──
    def test_tabs_and_busy_details_are_keyboard_and_screen_reader_operable(self):
        self._seed_one_registered_student()
        page = self._page()
        self._compute(page, [REGISTERED_ID])

        tabs = page.locator('.ga-tabs [role="tab"]')
        assert tabs.count() == 3
        lecture = page.locator("#gaTabLecture")
        lab = page.locator("#gaTabLab")
        timeline = page.locator("#gaTabTimeline")
        assert lecture.get_attribute("aria-controls") == "gaPanelLecture"
        assert page.locator("#gaPanelLecture").get_attribute("aria-labelledby") == "gaTabLecture"
        assert lecture.get_attribute("aria-selected") == "true"
        assert lecture.get_attribute("tabindex") in (None, "0")

        lecture.focus()
        page.keyboard.press("ArrowRight")
        assert page.evaluate("document.activeElement.id") == "gaTabLab"
        assert lab.get_attribute("aria-selected") == "true"
        assert lecture.get_attribute("tabindex") == "-1"
        expect(page.locator("#gaPanelLecture")).to_be_hidden()
        expect(page.locator("#gaPanelLab")).to_be_visible()

        page.keyboard.press("End")
        assert page.evaluate("document.activeElement.id") == "gaTabTimeline"
        assert timeline.get_attribute("aria-selected") == "true"
        page.keyboard.press("Home")
        assert page.evaluate("document.activeElement.id") == "gaTabLecture"
        assert lecture.get_attribute("aria-selected") == "true"

        busy = page.locator(f'{LECTURES} .ga-cell-button[aria-label^="Monday 09:00–10:15"]')
        assert busy.get_attribute("aria-controls") == "gaDetail"
        assert busy.get_attribute("aria-expanded") == "false"
        assert "1 busy among 1 registered schedules" in busy.get_attribute("aria-label")

        busy.focus()
        page.keyboard.press("Enter")
        expect(page.locator("#gaDetail")).to_be_visible()
        assert page.evaluate("document.activeElement.id") == "gaDetailClose"
        assert busy.get_attribute("aria-expanded") == "true"
        assert "DS431 · M1" in page.locator("#gaDetail").inner_text()

        page.keyboard.press("Escape")
        expect(page.locator("#gaDetail")).to_be_hidden()
        assert page.evaluate("document.activeElement.classList.contains('ga-cell-button')") is True
        expect(busy).to_be_focused()
        assert busy.get_attribute("aria-expanded") == "false"

    def test_the_arrows_go_from_period_to_period(self):
        """A whole grid is one stop of the Tab key, in the tabs the arrows follow the reading."""
        self._seed_group()
        for language, on, back in (
            ("en", "ArrowRight", "ArrowLeft"),
            ("ar", "ArrowLeft", "ArrowRight"),
        ):
            page = self._page(language)
            self._compute(page, GROUP)
            stop = page.locator(f'{LECTURES} .ga-cell-button[tabindex="0"]')
            expect(stop).to_have_count(1)
            page.locator("#gaTabLecture").focus()
            # The sign of the legend stands between the tabs and the grid.
            page.keyboard.press("Tab")
            page.keyboard.press("Tab")
            at = [0, 0]
            expect(self._cell(page, LECTURES, *at)).to_be_focused()
            assert page.evaluate(RING), language
            for key, row, day in (
                (on, 0, 1),
                ("ArrowDown", 1, 1),
                ("ArrowDown", 2, 1),
                (back, 2, 0),
                # Over an edge there is nothing.
                (back, 2, 0),
                ("ArrowUp", 1, 0),
                ("ArrowUp", 0, 0),
                ("ArrowUp", 0, 0),
            ):
                page.keyboard.press(key)
                expect(self._cell(page, LECTURES, row, day)).to_be_focused()
                expect(stop).to_have_count(1)
                expect(stop).to_be_focused()
            page.locator("#gaTabLecture").focus()
            page.keyboard.press(on)
            expect(page.locator("#gaTabLab")).to_be_focused()
            page.keyboard.press(back)
            expect(page.locator("#gaTabLecture")).to_be_focused()

    # ── The times that suit most ─────────────────────────────────
    def test_the_best_times_come_first_and_open_in_the_grid(self):
        ids = self._seed_group()
        page = self._page()
        self._compute(page, ids)
        best = page.locator("#gaBestTimes button")
        assert [one.replace("\n", " ") for one in best.all_inner_texts()] == [
            f"Sun {start} 12 of 12"
            for start in ("10:30", "10:50", "13:00", "14:30", "14:45", "16:00")
        ]
        numbers = page.locator(f"{LECTURES} .ga-cell-button").all_inner_texts()
        assert len(numbers) == 40
        assert sorted(set(numbers), key=int) == ["1", "4", "6", "9", "11", "12"]
        assert page.locator("#gaBest dl").inner_text().split("\n") == [
            "Times when everyone is free",
            f"{numbers.count('12')} of 40",
        ]
        assert page.locator("#gaBands > span").all_inner_texts() == BANDS
        assert page.locator("#gaCaution").inner_text() == ""

        best.nth(1).click()
        chosen = self._cell(page, LECTURES, 2, 0)
        for one in (best.nth(1), chosen):
            expect(one).to_have_attribute("aria-expanded", "true")
        expect(page.locator(f"{LECTURES} .is-chosen")).to_have_count(1)
        expect(page.locator("#gaDetailTitle")).to_have_text("Sunday 10:50–12:05")
        # Nobody is busy then: there is nobody to name.
        assert page.locator("#gaDetailBody").inner_text() == "Free: 12 of 12"
        # Pressed again, in the one place or the other, it goes.
        chosen.click()
        expect(page.locator("#gaDetail")).to_be_hidden()
        expect(best.nth(1)).to_have_attribute("aria-expanded", "false")
        expect(page.locator(".is-chosen")).to_have_count(0)

        # Of the whole day: the longest of the times with the most students.
        page.locator("#gaTabTimeline").click()
        assert [one.replace("\n", " ") for one in best.all_inner_texts()] == [
            "Sun 10:20–18:30 12 of 12",
            "Thu 09:00–16:00 12 of 12",
            "Mon 11:50–18:30 12 of 12",
            "Wed 09:00–14:30 12 of 12",
            "Tue 14:20–18:30 12 of 12",
            "Tue 09:00–13:00 12 of 12",
        ]

    def test_a_time_of_the_whole_day_is_one_block(self):
        """Its number stands at its start, and wherever it is pressed all of it is chosen."""
        ids = self._seed_group()
        page = self._page()
        self._compute(page, ids)
        page.locator("#gaTabTimeline").click()
        sunday = page.locator(f"{DAY} tbody td:nth-child(2)")
        assert [one for one in sunday.all_inner_texts() if one] == ["1", "12"]
        # 09:00–10:20 is eight steps; the free time after it goes on to the evening.
        self._cell(page, DAY, 30, 0).click()
        expect(page.locator("#gaDetailTitle")).to_have_text("Sunday 10:20–18:30")
        chosen = page.locator(f"{DAY} .is-chosen")
        expect(chosen).to_have_count(49)
        expect(page.locator(f"{DAY} .is-chosen.is-first")).to_have_count(1)
        expect(page.locator(f"{DAY} .is-chosen.is-last")).to_have_count(1)
        self._cell(page, DAY, 3, 0).click()
        expect(chosen).to_have_count(8)
        expect(page.locator("#gaDetailTitle")).to_have_text("Sunday 09:00–10:20")
        busy = page.locator(".ga-busy li")
        expect(busy).to_have_count(11)
        assert busy.first.inner_text().split("\n") == [
            "Mohammed Abdulrahman Abdulaziz Al-Ghamdi",
            str(GROUP[0]),
            "CS431 · M10",
        ]

    def test_a_long_list_of_students_begins_with_the_first(self):
        """The others come when they are asked for, and the keyboard goes on with them."""
        ids = self._seed_group()
        page = self._page("en", 390, 800)
        self._compute(page, ids)
        rows = page.locator("#gaPeople li")
        expect(rows).to_have_count(12)
        seen = [one.is_visible() for one in rows.all()]
        assert seen == [True] * 4 + [False] * 8
        assert rows.first.inner_text().split("\n") == [
            str(GROUP[0]),
            "Mohammed Abdulrahman Abdulaziz Al-Ghamdi",
        ]
        more = page.locator("#gaPeople [data-ga-more]")
        expect(more).to_have_text("8 more")
        more.focus()
        page.keyboard.press("Enter")
        assert all(one.is_visible() for one in rows.all())
        expect(more).to_have_count(0)
        expect(rows.nth(4)).to_be_focused()

    # ── What is drawn ────────────────────────────────────────────
    def _states(self, page, ids: list[int]) -> Iterator[str]:
        """Every state of the page, one after another: it is there while its name is out."""
        yield "nothing asked"
        page.locator("#gaCompute").click()
        expect(page.locator("#gaStatus")).not_to_be_empty()
        yield "without a number"
        page.locator("#gaIds").fill(" ".join(map(str, range(1000, 1001 + MAX_STUDENTS))))
        expect(page.locator("#gaLimit")).to_be_visible()
        yield "more than are used"
        self._compute(page, ids)
        expect(page.locator("#gaFlags section")).to_have_count(3)
        yield "the lectures"
        self._cell(page, LECTURES, 0, 0).click()
        expect(page.locator(".ga-busy li")).to_have_count(12)
        yield "who is busy at one time"
        page.locator("#gaTabLab").click()
        yield "the labs"
        page.locator("#gaTabTimeline").click()
        yield "the whole day"
        self._cell(page, DAY, 40, 1).click()
        expect(page.locator("#gaDetail")).to_be_visible()
        yield "a long time of it"
        self._compute(page, [NO_SCHEDULE_ID])
        expect(page.locator("#gaEmpty")).to_be_visible()
        yield "nobody has a timetable"

    def _assert_whole(self, language: str, wide_font: bool) -> None:
        ids = self._seed_group_and_who_is_not_counted()
        page = self._page(language, 1440, wide_font=wide_font)
        wrong: dict[str, list] = {}
        seen = 0
        for state in self._states(page, ids):
            for width in WIDTHS:
                self._sized(page, width)
                found = page.evaluate(LAYOUT, "main")
                problems = found["problems"]
                if width in PHONES:
                    problems += page.evaluate(SMALL_TARGETS, "main")
                if problems:
                    wrong[f"{state}, {width} px"] = problems
                self.assertGreater(found["lines"], 5, f"{language}, {state}, {width} px")
            seen += 1
            self._sized(page, 1440)
        self.assertEqual(wrong, {}, f"{language}, {'wide' if wide_font else 'own'} fonts")
        self.assertEqual(seen, 9)

    def test_nothing_is_cut_at_any_width(self) -> None:
        self._assert_whole("en", wide_font=False)

    def test_nothing_is_cut_at_any_width_in_arabic(self) -> None:
        self._assert_whole("ar", wide_font=False)

    def test_nothing_is_cut_in_a_wide_font(self) -> None:
        self._assert_whole("en", wide_font=True)

    def test_nothing_is_cut_in_a_wide_font_in_arabic(self) -> None:
        self._assert_whole("ar", wide_font=True)

    def test_the_longest_name_of_a_day_has_room_on_the_smallest_phone(self) -> None:
        """In Arabic it is 45 px wide in the letters from the web, wider than in installed ones."""
        ids = self._seed_group()
        page = self._page("ar")
        self._compute(page, ids)
        self._sized(page, 320)
        room = """(days) => days.filter((day) => day.checkVisibility()).map((day) => {
          const pads = getComputedStyle(day);
          return day.getBoundingClientRect().width - parseFloat(pads.paddingLeft) - parseFloat(pads.paddingRight);
        })"""
        for tab in page.locator(".ga-tabs > .ux-seg-item").all():
            tab.click()
            rooms = page.locator(".ga-grid thead tr > :not(:first-child)").evaluate_all(room)
            with self.subTest(tab.inner_text()):
                self.assertEqual(len(rooms), 5)
                self.assertGreaterEqual(min(rooms), 45)

    def _assert_readable(self, theme: str) -> None:
        ids = self._seed_group_and_who_is_not_counted()
        page = self._page("en", 1440, theme=theme)
        for state in self._states(page, ids):
            for width in (1440, 390):
                self._sized(page, width)
                found = page.evaluate(UNREADABLE)
                # It cannot read a mixed ground: the numbers on their shades are measured below.
                weak = [one for one in found["weak"] if not one.startswith("button.ga-cell-button")]
                with self.subTest(f"{theme}, {state}, {width} px"):
                    self.assertEqual(weak, [])
                    self.assertGreater(found["checked"], 5)
            self._sized(page, 1440)
        self._compute(page, GROUP)
        page.locator("#gaTabLecture").click()
        shades = [f'{LECTURES} .ga-cell-button[data-shade="{n}"]' for n in range(len(BANDS))]
        self.assertEqual(page.evaluate(CONTRAST, shades), [], theme)

    def test_every_text_can_be_read_in_light(self) -> None:
        self._assert_readable("light")

    def test_every_text_can_be_read_in_dark(self) -> None:
        self._assert_readable("dark")

    def test_a_computer_shows_the_work_without_scrolling_the_page(self) -> None:
        """The days stay over the longest grid while it scrolls, and beside it the students, the
        button under them and the best times stay where they are."""
        ids = self._seed_group()
        for language in ("en", "ar"):
            page = self._page(language, 1280, 640)
            self._compute(page, ids)
            page.locator("#gaTabTimeline").click()
            found = page.evaluate(PANES)
            self.assertLessEqual(found["page"], 0, f"{language}: {found}")
            self.assertLessEqual(found["main"], 1, f"{language}: {found}")
            self.assertGreater(found["week"], 100, f"{language}: nothing to scroll: {found}")
            self.assertGreater(found["people"], 20, f"{language}: nothing to scroll: {found}")
            self.assertAlmostEqual(found["head"], 0, delta=1.5, msg=f"{language}: {found}")
            self.assertLessEqual(found["last"], 0, f"{language}: {found}")
            self.assertGreaterEqual(found["button"], 0, f"{language}: {found}")
            self.assertLess(found["best"], 200, f"{language}: {found}")

    def test_who_is_busy_stands_beside_the_grid_or_at_the_foot_of_the_window(self) -> None:
        ids = self._seed_group()
        for language in ("en", "ar"):
            for width, height in ((1440, 900), (1100, 700), (1024, 700), (390, 700)):
                where = f"{language} {width}px"
                page = self._page(language, width, height)
                self._compute(page, ids)
                # The last period of the week's first day: the sheet of a phone would cover it.
                cell = self._cell(page, LECTURES, 7, 0)
                if width <= 1024:
                    cell.evaluate(TO_THE_FOOT)
                # Pressed where it stands: a click of the test's own would first scroll to it.
                stands = cell.bounding_box()
                page.mouse.click(stands["x"] + 12, stands["y"] + 12)
                expect(page.locator("#gaDetail")).to_be_visible()
                at = page.evaluate(PLACES)
                if width > 1024:
                    start, end = at["week"], at["detail"]
                    if language == "ar":
                        start, end = end, start
                    self.assertAlmostEqual(
                        start["right"], end["left"], delta=1.5, msg=f"{where}: {at}"
                    )
                    self.assertAlmostEqual(
                        at["detail"]["top"], at["week"]["top"], delta=1.5, msg=f"{where}: {at}"
                    )
                else:
                    # Right under the grid where its end is in sight, and else at the window's foot.
                    foot = min(
                        at["height"],
                        at["week"]["bottom"] + at["detail"]["bottom"] - at["detail"]["top"],
                    )
                    self.assertAlmostEqual(
                        at["detail"]["bottom"], foot, delta=1.5, msg=f"{where}: {at}"
                    )
                    self.assertGreaterEqual(at["chosen"]["top"], 50, f"{where}: {at}")
                    self.assertLessEqual(
                        at["chosen"]["bottom"], at["detail"]["top"] + 1, f"{where}: {at}"
                    )
                page.locator("#gaDetailClose").click()
                expect(page.locator("#gaDetail")).to_be_hidden()
                expect(cell).to_be_focused()
                # Of the longest grid, with its end out of sight: at the foot of the window.
                page.locator("#gaTabTimeline").click()
                self._cell(page, DAY, 10, 2).click()
                shown = page.locator("#gaDetail").bounding_box()
                if width <= 1024:
                    self.assertAlmostEqual(
                        shown["y"] + shown["height"], height, delta=1.5, msg=where
                    )
                page.context.close()

    def test_the_whole_week_fits_a_phone(self) -> None:
        """Nothing of it lies beside the window, and every period is a target for a finger."""
        ids = self._seed_group()
        measured = """(panel) => {
          const table = document.querySelector(`${panel} table`).getBoundingClientRect(), root = document.documentElement;
          const cells = [...document.querySelectorAll(`${panel} td button`)].map((one) => one.getBoundingClientRect());
          return { left: table.left, right: innerWidth - table.right, page: root.scrollWidth - root.clientWidth,
            wide: Math.min(...cells.map((box) => box.width)), high: Math.min(...cells.map((box) => box.height)), cells: cells.length };
        }"""
        # The page hears of the bar's new height a moment after it.
        under_the_bar = """(part) => Math.abs(
          [...document.querySelectorAll(`${part} thead th`)].pop().getBoundingClientRect().top
          - document.querySelector('.page-header').getBoundingClientRect().bottom) <= 1.5"""
        for language in ("en", "ar"):
            for width in (375, 320):
                page = self._page(language, width, 812)
                self._compute(page, ids)
                for tab, panel, periods in (
                    ("#gaTabLecture", LECTURES, 8),
                    ("#gaTabLab", "#gaPanelLab", 6),
                    ("#gaTabTimeline", DAY, 57),
                ):
                    page.locator(tab).click()
                    found = page.evaluate(measured, panel)
                    where = f"{language} {width}px {panel}: {found}"
                    self.assertEqual(found["cells"], 5 * periods, where)
                    self.assertGreaterEqual(min(found["left"], found["right"]), 0, where)
                    self.assertLessEqual(found["page"], 0, where)
                    self.assertGreaterEqual(min(found["wide"], found["high"]), 43.5, where)
                # The names of the days stay right under the page's bar, however high it is.
                page.locator(".page-header").evaluate("(bar) => { bar.style.minHeight = '90px'; }")
                page.locator(f"{DAY} tbody tr").last.evaluate(TO_THE_FOOT)
                page.wait_for_function(under_the_bar, arg=DAY)
                page.context.close()

    def test_the_grid_stays_a_grid_in_windows_high_contrast(self) -> None:
        """Forced colours drop the shades: each period has an edge, and the legend goes with them."""
        ids = self._seed_group()
        page = self._page("en", forced_colors="active")
        self._compute(page, ids)
        edges = page.locator(f"{LECTURES} .ga-cell-button").evaluate_all(
            "(cells) => [...new Set(cells.map((cell) => getComputedStyle(cell).borderTopStyle))]"
        )
        self.assertEqual(edges, ["solid"])
        expect(page.locator("#gaLegend")).to_be_visible()
        expect(page.locator("#gaBands")).to_be_hidden()

    def test_the_sign_gives_its_words(self) -> None:
        ids = self._seed_group()
        for language, width, touch in (("en", 1440, False), ("ar", 390, True)):
            page = self._page(language, width, touch=touch)
            self._compute(page, ids)
            sign = page.locator('[aria-describedby="gaFreeMeans"]')
            found = ask_the_sign(page, sign, page.locator("#gaTabLecture"))
            self.assertEqual(found, [], f"{language} {width}px")


def test_the_widths_are_on_both_sides_of_every_change() -> None:
    """The page changes at 1240, 1024 and 768 px: a width on each side of every one is looked at."""
    for line in (1240, 1024, 768):
        assert any(low <= line < high for high, low in pairwise(WIDTHS))
