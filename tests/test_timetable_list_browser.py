"""The list of saved timetables in a real browser: the timetable workspace while none is open.

The way from the list to a timetable and back, a blank timetable, what is said when one does not
open, and that nothing is cut, covered or too small to press, in English and Arabic, light and
dark. What the rows hold is in tests/test_timetable_list.py; the timetables are made up.
"""

from __future__ import annotations

from core.models import ScenarioStudentMap, TimetableScenario
from tests.access_kit import keep_superuser, lesson
from tests.access_kit import timetable as made
from tests.live_server_idle import live_server_paused
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    UNREADABLE,
    _Browsers,
    expect,
)

PAGE = "/timetable-workspace/"
#: The end of a row, far from the name that is its link.
PRESS_ROW = """(id) => {
  const cell = document.querySelector(`[data-scenario="${id}"] .tw-list-saved`).getBoundingClientRect();
  document.elementFromPoint(cell.left + 6, cell.top + 6).click();
}"""
#: The lines each fact of a row takes, and how far the table reaches beyond its box.
ROOM = """() => {
  const lines = cell => {
    const range = document.createRange(); range.selectNodeContents(cell);
    const tops = [...range.getClientRects()].filter(box => box.width > 1).map(box => box.top).sort((a, b) => a - b);
    return tops.filter((top, i) => !i || top - tops[i - 1] > 8).length;
  };
  const most = name => Math.max(...[...document.querySelectorAll(`.tw-list tbody .tw-list-${name}`)].map(lines));
  const box = document.querySelector('#twList .table-wrap');
  return { programs: most('programs'), students: most('students'), saved: most('saved'), by: most('by') > 0,
    hour: most('hour') > 0, beyond: box.scrollWidth - box.clientWidth };
}"""
LONG = "Computer Science and Information Systems, men and women, third draft after the council"


class TheListOfTimetablesTests(_Browsers):
    def _invent(self) -> None:
        self.user = keep_superuser()
        self.one = made("AI and DS, men", ["AI", "DS"])
        lesson(self.one, "AI111", "M1")
        self.long = made(LONG, ["CS", "CS2", "IS", "IS2"], "F")
        TimetableScenario.objects.filter(pk=self.long.pk).update(
            status="published", created_by="the-superuser"
        )
        ScenarioStudentMap.objects.bulk_create(
            ScenarioStudentMap(scenario=self.long, student_id=number, primary_term=4)
            for number in range(1, 121)
        )
        self.old = made("Last term", ["AI"])
        TimetableScenario.objects.filter(pk=self.old.pk).update(academic_year="1447", term="2")

    def _open(self, address: str = "", language: str = "en", **more):
        page = self._page(self.user, language, **more)
        page.goto(f"{self.live_server_url}{PAGE}{address}")
        return page

    def _is_drawn(self, page) -> None:
        """The opened timetable: five requests one after the other, so a slow computer gets time."""
        expect(page.locator("#twGrid .tw-card").first).to_be_visible(timeout=20_000)

    def test_a_row_opens_its_timetable_and_the_picker_leads_back(self) -> None:
        page = self._open()
        expect(page.locator("h1")).to_contain_text("Timetables")
        page.evaluate(PRESS_ROW, self.one.pk)
        picker = page.locator("#twScenario")
        expect(picker).to_be_visible()
        self._is_drawn(page)
        self.assertIn(f"?scenario={self.one.pk}", page.url)
        expect(page.locator("#twScope")).to_have_text("Term 1, 1448")
        picker.select_option("")
        page.wait_for_url(f"**{PAGE}")
        expect(page.locator("#twList")).to_be_visible()
        # Back again at the timetable, the picker names it.
        page.go_back()
        self._is_drawn(page)
        expect(picker).to_have_value(str(self.one.pk))
        self.assertEqual(self.trouble, [])

    def test_the_term_and_the_search_narrow_the_list(self) -> None:
        page = self._open()
        rows = page.locator(".tw-list [data-scenario]")
        expect(rows).to_have_count(3)
        page.locator("#twListTerm").select_option("1447-2")
        page.wait_for_url("**term=1447-2**")
        expect(rows).to_have_count(1)
        page.locator("#twListTerm").select_option("")
        page.wait_for_url(lambda url: "term=1447" not in url)
        page.locator("body").press("/")
        page.keyboard.type("women")
        page.keyboard.press("Enter")
        page.wait_for_url("**q=women**")
        expect(rows).to_have_count(1)
        page.locator("#twListTab-draft").click()
        page.wait_for_url("**state=draft&q=women")
        expect(page.locator("#twListNone")).to_be_visible()
        page.get_by_role("link", name="Show all").click()
        expect(rows).to_have_count(3)
        self.assertEqual(self.trouble, [])

    def test_a_blank_timetable_is_of_the_term_that_was_typed(self) -> None:
        page = self._open("?term=1447-2")
        page.locator("#twNewMenu").click()
        page.locator("#twNewScenario").click()
        expect(page.locator("#twNewYear")).to_have_value("1447")
        page.locator("#twNewYear").fill("1449")
        page.locator("#twNewTerm").fill("1")
        create = page.get_by_role("button", name="Create")
        expect(create).to_be_disabled()
        page.get_by_label("Name", exact=True).fill("From nothing")
        create.click()
        expect(page.locator("#twEmptyState")).to_be_visible()
        expect(page.locator("#twScope")).to_have_text("Term 1, 1449")
        # The address is the timetable's own: none of the list's words are in it.
        self.assertRegex(page.url, rf"{PAGE}\?scenario=\d+$")
        page.locator("#twEmptyBoard").click()
        page.get_by_label("Board label").fill("Term 1")
        page.get_by_role("button", name="Create").click()
        expect(page.locator("#twGrid .tw-grid-table").first).to_be_visible()
        expect(page.locator("#twEmptyState")).to_be_hidden()
        with live_server_paused(self.server_thread):
            scenario = TimetableScenario.objects.get(name="From nothing")
            self.assertEqual(scenario.boards.count(), 1)
        self.assertEqual(self.trouble, [])

    def test_a_timetable_that_does_not_open_says_so_and_can_be_tried_again(self) -> None:
        page = self._page(self.user)
        page.route(f"**/ops/tw/scenarios/{self.one.pk}/", lambda route: route.abort())
        page.goto(f"{self.live_server_url}{PAGE}?scenario={self.one.pk}")
        expect(page.locator("#twNotOpened")).to_be_visible()
        expect(page.locator("#twWorkspace")).to_be_hidden()
        page.unroute_all()
        page.get_by_role("link", name="Try again").click()
        self._is_drawn(page)

    def test_nothing_is_cut_covered_or_too_small(self) -> None:
        for language in ("en", "ar"):
            page = self._open(language=language)
            page.evaluate(WIDE_FONTS)
            for width, height in ((1440, 900), (1280, 720), (1024, 768), (768, 1024), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_function(SETTLED, arg=width)
                where = f"{language} {width}"
                self.assertEqual(page.evaluate(LAYOUT, "main")["problems"], [], where)
        phone = self._open(language="ar", viewport=PHONE, touch=True)
        self.assertEqual(phone.evaluate(SMALL_TARGETS, "main"), [])
        self.assertEqual(self.trouble, [])

    def test_where_the_list_is_narrow_its_facts_stay_together(self) -> None:
        """The name takes more lines; who made it and the hour are left out."""
        for language in ("en", "ar"):
            page = self._open(language=language)
            #: The window's width, whether it says who and when to the minute, the lines of a day.
            for width, all_of_it, day in ((1440, True, 1), (1040, False, 1), (790, False, 2)):
                page.set_viewport_size({"width": width, "height": 760})
                page.wait_for_function(SETTLED, arg=width)
                seen, where = page.evaluate(ROOM), f"{language} {width}"
                self.assertEqual((seen["by"], seen["hour"]), (all_of_it, all_of_it), where)
                self.assertEqual((seen["students"], seen["beyond"]), (1, 0), where)
                self.assertLessEqual(seen["programs"], 2, where)
                self.assertLessEqual(seen["saved"], day, where)
        self.assertEqual(self.trouble, [])

    def test_every_word_reads_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(theme=theme)
            seen = page.evaluate(UNREADABLE)
            self.assertEqual(seen["weak"], [], theme)
