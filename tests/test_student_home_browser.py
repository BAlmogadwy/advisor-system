"""The timetables on a student's home page, in a real browser.

A week and, beside it or under it, its courses in words: nothing is cut or runs off the page at any
width, in English and Arabic and in fonts as wide as CI's, and the page is whole without its
scripts. The student is made up (tests/student_planner_support.py) and nothing leaves the machine.
"""

from __future__ import annotations

from core.models import TermSectionMeeting
from tests import student_planner_support as sp
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, _Browsers, expect
from tests.week_support import WEEK_FAULTS

#: Beside its courses on a computer; above them on a tablet and on a phone, the narrowest included.
WIDTHS = (1440, 1100, 768, 390, 360, 320)

PLACES = """() => {
  const at = (what) => document.querySelector(`.wk-pair > ${what}`).getBoundingClientRect();
  const week = at('.wk'), list = at('.wk-list');
  return { beside: Math.abs(list.top - week.top) < 2, under: list.top >= week.bottom,
    first: week.left < list.left };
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
                for width in WIDTHS:
                    with self.subTest(language=language, wide=bool(fonts), width=width):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.wait_for_function(SETTLED, arg=width)
                        where = f"{language}, {width} px, {'wide' if fonts else 'own'} fonts"
                        found = page.evaluate(WEEK_FAULTS, "main")
                        self.assertEqual(found, {"weeks": 2, "faults": []}, where)
                        for kind in ("registered", "expected"):
                            found = page.evaluate(LAYOUT, f"#student-home-timetable-{kind}")
                            self.assertEqual(found["problems"], [], f"{kind}, {where}")
                            self.assertGreater(found["lines"], 20, f"{kind}, {where}")
        self.assertEqual(self.trouble, [])

    def test_the_courses_stand_beside_the_week_or_under_it(self) -> None:
        for language in ("en", "ar"):
            page = self._page(sp.SID, language)
            self._go(page, "/student/")
            expect(page.locator(".wk-grid")).to_have_count(2)
            self.assertEqual(
                page.evaluate(PLACES),
                {"beside": True, "under": False, "first": language == "en"},
                language,
            )
            page.set_viewport_size({"width": 390, "height": 900})
            page.wait_for_function(SETTLED, arg=390)
            self.assertTrue(page.evaluate(PLACES)["under"], language)

    def test_without_scripts_the_courses_say_it_all(self) -> None:
        page = self._page(sp.SID, script=False)
        self._go(page, "/student/")
        expect(page.locator(".wk-grid")).to_have_count(0)
        for host in page.locator("[data-week]").all():
            expect(host).to_be_hidden()
        lists = page.locator(".wk-list")
        expect(lists.nth(0)).to_contain_text("Sunday 09:00–10:15")
        expect(lists.nth(1)).to_contain_text("Wednesday 18:00–19:40")
