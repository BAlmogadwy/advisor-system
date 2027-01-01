"""The timetables on a student's home page, in a real browser.

One timetable at a time, and beside it or under it the student's figures and courses: nothing is cut
or runs off the page at any width, in English and Arabic and in fonts as wide as CI's. A phone shows
the week a day at a time, and the page is whole without its scripts. The student is made up (tests/student_planner_support.py) and nothing leaves the machine.
"""

from __future__ import annotations

from core.models import TermSectionMeeting
from tests import student_planner_support as sp
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, _Browsers, expect
from tests.week_support import WEEK_FAULTS

#: Beside the panel on a computer; above it on a tablet and on a phone, the narrowest included.
WIDTHS = (1440, 1100, 768, 390, 360, 320)

PLACES = """() => {
  const at = (what) => document.querySelector(what).getBoundingClientRect();
  const week = at('.hm-week:not([hidden])'), panel = at('.work-side');
  return { beside: panel.top < week.bottom && (panel.left >= week.right - 1 || panel.right <= week.left + 1),
    under: panel.top >= week.bottom - 1, first: week.left < panel.left };
}"""
#: The days of the open week, as a phone has them: which buttons are pressed, which classes stand.
DAYS = """() => {
  const open = document.querySelector('.hm-week:not([hidden])');
  const seen = (node) => node.checkVisibility();
  return { pressed: [...open.querySelectorAll('[aria-pressed=true]')].map((b) => b.dataset.day),
    classes: [...open.querySelectorAll('.wk-dc')].filter(seen).map((c) => c.querySelector('strong').textContent),
    week: seen(open.querySelector('.wk-grid')) };
}"""


class StudentHomeWeekTests(_Browsers):
    def setUp(self) -> None:
        super().setUp()
        # The registration, and a forecast of other courses: the shortest class, long codes, a long
        # name, an evening online.
        sp.COURSES["ENGL214"] = ("ENGLISH FOR ENGINEERS", "", 3, 3, "Mandatory")
        self.addCleanup(sp.COURSES.pop, "ENGL214")
        long_name = "دراسات إسلامية: القيم والأخلاق الإسلامية في المجتمع المعاصر"
        sp.COURSES["ISLS101"] = ("ISLAMIC STUDIES", long_name, 2, 3, "Mandatory")
        self.addCleanup(sp.COURSES.pop, "ISLS101")
        for code, label, classes, building in (
            ("ENGL214", "M28", (("SUN", "11:50", "12:40"), ("MON", "11:50", "12:40")), "B1"),
            ("ISLS101", "M46", (("SUN", "08:00", "08:50"), ("WED", "18:00", "19:40")), sp.ONLINE),
        ):
            sp.hold(sp.add_section(code, label, classes, building=building), source=sp.FORECAST)
        TermSectionMeeting.objects.filter(building="B1").update(room="172GBCL001")

    def test_nothing_is_cut_at_any_width(self) -> None:
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._page(sp.SID, language)
                self._go(page, "/student/")
                page.evaluate(fonts)
                expect(page.locator(".wk-grid")).to_have_count(2)
                for place in ("registered", "expected"):
                    page.locator(f"#student-timetable-tab-{place}").click()
                    for width in WIDTHS:
                        where = f"{place}, {language}, {width} px, {'wide' if fonts else 'own'}"
                        with self.subTest(where):
                            page.set_viewport_size({"width": width, "height": 900})
                            page.wait_for_function(SETTLED, arg=width)
                            whole = page.locator(".hm-week:not([hidden]) .wk-day-all")
                            for day_at_a_time in (False, True)[: 2 if width <= 640 else 1]:
                                if width <= 640 and not day_at_a_time:
                                    whole.click()
                                elif day_at_a_time:
                                    page.locator(".hm-week:not([hidden]) .wk-day-b").first.click()
                                if not day_at_a_time:
                                    found = page.evaluate(WEEK_FAULTS, "main")
                                    self.assertEqual(found, {"weeks": 1, "faults": []}, where)
                                found = page.evaluate(LAYOUT, "main")
                                self.assertEqual(found["problems"], [], where)
                                self.assertGreater(found["lines"], 20, where)
        self.assertEqual(self.trouble, [])

    def test_one_timetable_at_a_time_beside_the_panel_or_over_it(self) -> None:
        for language in ("en", "ar"):
            page = self._page(sp.SID, language)
            self._go(page, "/student/")
            expect(page.locator(".wk-grid")).to_have_count(2)
            self.assertEqual(
                page.evaluate(PLACES),
                {"beside": True, "under": False, "first": language == "en"},
                language,
            )
            shown = page.locator(".hm-of:visible")
            self.assertEqual(
                {part.get_attribute("data-of") for part in shown.all()}, {"registered"}
            )
            expected = page.get_by_role("tab").nth(1)
            expected.click()
            expect(expected).to_have_attribute("aria-selected", "true")
            self.assertEqual({part.get_attribute("data-of") for part in shown.all()}, {"expected"})
            page.set_viewport_size({"width": 390, "height": 900})
            page.wait_for_function(SETTLED, arg=390)
            self.assertTrue(page.evaluate(PLACES)["under"], language)

    def test_a_phone_shows_a_day_at_a_time_and_the_week_when_asked(self) -> None:
        # A Tuesday of the running term, then a Friday, which has no classes at all.
        for now, first, classes in (
            ("2026-09-15T08:00:00", "TUE", ["SP201"]),
            ("2026-09-18T08:00:00", "SUN", ["SP201"]),
        ):
            page = self._page(sp.SID, viewport={"width": 390, "height": 900})
            page.clock.set_fixed_time(now)
            self._go(page, "/student/")
            expect(page.locator(".wk-grid")).to_have_count(2)
            self.assertEqual(
                page.evaluate(DAYS), {"pressed": [first], "classes": classes, "week": False}, now
            )
        days = page.locator(".hm-week:not([hidden]) .wk-daybar").get_by_role("button")
        days.nth(3).click()
        self.assertEqual(
            page.evaluate(DAYS), {"pressed": ["WED"], "classes": ["SP202"], "week": False}
        )
        page.get_by_role("button", name="The whole week").click()
        self.assertEqual(page.evaluate(DAYS), {"pressed": ["all"], "classes": [], "week": True})
        # On a computer the week stands by itself.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.wait_for_function(SETTLED, arg=1280)
        expect(page.locator(".hm-week:not([hidden]) .wk-days")).to_be_hidden()
        self.assertTrue(page.evaluate(DAYS)["week"])

    def test_without_scripts_the_days_say_it_all(self) -> None:
        page = self._page(sp.SID, script=False)
        self._go(page, "/student/")
        expect(page.locator(".wk-grid")).to_have_count(0)
        for host in page.locator("[data-week]").all():
            expect(host).to_be_hidden()
        weeks = page.locator(".hm-week")
        for week, heading, day in (
            (weeks.nth(0), "My registered timetable", "Sunday 09:00 10:15 SP201 M1"),
            (weeks.nth(1), "My expected timetable", "Wednesday 18:00 19:40 ISLS101 M46"),
        ):
            expect(week.get_by_role("heading", name=heading)).to_be_visible()
            expect(week.locator(".wk-days")).to_contain_text(day)
            expect(week.locator(".wk-daybar")).to_be_hidden()
        expect(page.locator(".hm-courses")).to_have_count(2)
