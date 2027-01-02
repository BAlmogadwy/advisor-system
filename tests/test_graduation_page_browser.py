"""The page "When do I graduate?" in a real browser: read at one glance, on any screen.

On a computer the answer stays in sight while the terms, a column for each, scroll alone. On a phone
they stand under each other, each folded to a line that opens. Where there are two answers the
chosen one shows its terms. None of it needs a script. Nothing is cut at any width, in both
languages and in fonts as wide as CI's, and every word can be read in both themes.
"""

from __future__ import annotations

from core.models import ProgrammeRequirement
from tests import test_graduation_page as case
from tests.live_server_idle import live_server_paused
from tests.sight_support import SIGHT
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    UNREADABLE,
    _Browsers,
    expect,
)

WIDTHS = (1440, 1100, 1024, 820, 768, 390, 360, 320)
#: The windows of computers, from the largest to one with a browser's own bars in it.
WINDOWS = ((1920, 1080), (1440, 900), (1366, 768), (1280, 720), (1100, 660))

#: PHYS103 opens the chain. The hours of the term have room for it, and for the elective, without
#: STAT301.
PLAN = {
    "COE4991": (5, 3, ""),
    "PHYS103": (5, 3, ""),
    "ENGL214": (6, 3, "PHYS103"),
    "MATH4201": (7, 3, "ENGL214"),
    "CSAI391": (7, 7, ""),
    "STAT301": (8, 7, ""),
}
#: Everything that makes the recommended courses a second plan.
TO_ADD = ("PHYS103", "AI463", "AI464", "AI4651")
OWN, RECOMMENDED = '[data-plan="registered"]', '[data-plan="recommended"]'

# A code is one piece, and the word that it is an estimate stands with its sign on the line of the
# answer, or where two answers leave it no room, under them. On a phone no term stands beside another;
# on a computer they do, and the bars of a row are on one line, in the page's own fonts.
PLACES = r"""(own) => {
  const faults = [], rows = {};
  const shown = (what) => [...document.querySelectorAll(what)].filter((node) => node.checkVisibility());
  for (const code of shown('.sgr bdi[dir="ltr"]')) {
    const lines = new Set([...code.getClientRects()].map((part) => Math.round(part.top)));
    if (lines.size > 1) faults.push(`broken in two: ${code.textContent}`);
  }
  const sign = document.querySelector('.sgr-sure > .ux-info').getBoundingClientRect(), at = sign.top + sign.height / 2;
  const word = document.querySelector('.sgr-sure > .sgr-word').getBoundingClientRect();
  if (Math.abs(word.top + word.height / 2 - at) > 2) faults.push('the word is not beside its sign');
  const two = shown('label.sgr-answer').length > 1, box = (node) => node.getBoundingClientRect();
  const answer = two ? box(shown('.sgr-answer').at(-1)) : box(shown('.sgr-when')[0]);
  if (two && innerWidth <= 1024 ? at < answer.bottom : at > answer.bottom) faults.push('the word is not where the answer is');
  for (const term of shown('.sgr-term')) {
    const bar = term.querySelector('.sgr-bar').getBoundingClientRect();
    (rows[Math.round(term.getBoundingClientRect().top)] ??= []).push(Math.round(bar.top));
  }
  for (const bars of Object.values(rows)) if (own && Math.max(...bars) - Math.min(...bars) > 1) faults.push(`bars at ${bars}`);
  const beside = Math.max(...Object.values(rows).map((bars) => bars.length));
  if (innerWidth <= 768 ? beside > 1 : beside < 2) faults.push(`${beside} terms beside each other`);
  return faults;
}"""

# Of each bar: where the hours of its term begin and end, in hundredths from the start of the line.
BARS = r"""(bars) => bars.map((bar) => {
  const line = bar.getBoundingClientRect(), adds = bar.querySelector('.sgr-adds').getBoundingClientRect();
  const rtl = getComputedStyle(bar).direction === 'rtl';
  if (!adds.width) return null;  // where nothing is drawn: each browser has an answer of its own
  const from = rtl ? line.right - adds.right : adds.left - line.left;
  return [from, from + adds.width].map((at) => Math.round(at / line.width * 100));
})"""

# The list has more than its window shows, and its last line is in sight.
AT_THE_END = """() => {
  const list = document.querySelector('.sgr'), hidden = list.scrollHeight - list.clientHeight;
  return hidden > 200 && list.scrollTop > hidden - 2;
}"""
# What was changed is measured, and scrolled, once the browser has drawn it.
DRAWN = "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"


class GraduationPageTests(_Browsers):
    def _student(self, *offered: str) -> None:
        with live_server_paused(self.server_thread):
            case._student()
            case._plan(PLAN)
            ProgrammeRequirement.objects.filter(program=case.PROG).update(
                course_name="PROBABILITY AND STATISTICS FOR ENGINEERS"
            )
            case._plan({"PE1": (5, 3, "")}, case.PROGRAM)
            case._map("PE1", "AI463", "AI464", "AI4651")
            case._record("studying", "COE4991", "CSAI391", "STAT301")
            case._offer(*offered, course_name="دراسات إسلامية: القيم والأخلاق الإسلامية في المجتمع")

    def _open(self, language: str = "en", **how):
        page = self._page(case.SID, language, **how)
        self._go(page, "/student/graduation/")
        return page

    def _nothing_is_cut(self, plans: int, words: int) -> None:
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._open(language)
                self.assertEqual(page.locator(".sgr-answer").count(), plans)
                if plans > 1:
                    page.locator(".sgr-answer").last.click()
                page.evaluate(fonts)
                for width in WIDTHS:
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'} fonts"
                    with self.subTest(where):
                        page.set_viewport_size({"width": width, "height": 700})
                        page.wait_for_function(SETTLED, arg=width)
                        found = page.evaluate(LAYOUT, "main")
                        self.assertEqual(found["problems"], [], where)
                        self.assertGreater(found["lines"], words, where)
                        self.assertEqual(page.evaluate(PLACES, not fonts), [], where)
                        if width <= 768:
                            self.assertEqual(page.evaluate(SMALL_TARGETS, "main"), [], where)
        self.assertEqual(self.trouble, [])

    def test_two_plans_are_whole_at_every_width(self) -> None:
        self._student(*TO_ADD)
        self._nothing_is_cut(plans=2, words=25)

    def test_one_plan_is_too(self) -> None:
        self._student()
        self._nothing_is_cut(plans=1, words=12)

    def test_every_word_can_be_read_in_light_and_dark(self) -> None:
        self._student(*TO_ADD)
        for theme in ("light", "dark"):
            page = self._open(theme=theme)
            page.locator(".sgr-answer").last.click()
            found = page.evaluate(UNREADABLE)
            self.assertGreater(found["checked"], 40, theme)
            self.assertEqual(found["weak"], [], theme)

    def test_on_a_computer_the_answer_stays_while_the_terms_scroll(self) -> None:
        self._student()
        for language in ("en", "ar"):
            page = self._open(language)
            for width, height in WINDOWS:
                where = f"{language}, {width} x {height}"
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_function(SETTLED, arg=width)
                self.assertEqual(page.evaluate(SIGHT)["faults"], [], where)
                # Every course is there: nothing is folded where there is room.
                expect(page.locator(".sgr-courses")).to_have_count(4)
                for courses in page.locator(".sgr-courses").all():
                    expect(courses).to_be_visible()
                expect(page.locator(".sgr-fold").first).to_be_hidden()
                expect(page.locator(".sgr-back")).to_be_hidden()
            # What is under the edge of the window is scrolled to, by the keyboard too.
            page.set_viewport_size({"width": 1100, "height": 660})
            page.add_style_tag(content=".sgr .sgr-courses > li { padding-block: 60px; }")
            page.evaluate(DRAWN)
            self.assertEqual(page.evaluate(SIGHT)["faults"], [], f"{language}, a long list")
            page.locator(".page-header-right a").focus()
            for _ in range(2):
                page.keyboard.press("Tab")
            expect(page.locator(".sgr")).to_be_focused()
            page.keyboard.press("End")
            page.wait_for_function(AT_THE_END)
            self.assertEqual(page.evaluate("document.querySelector('main').scrollTop"), 0)
            expect(page.locator(".sgr-when")).to_be_in_viewport()
        self.assertEqual(self.trouble, [])

    def test_the_chosen_answer_shows_its_terms(self) -> None:
        self._student(*TO_ADD)
        for script in (True, False):
            page = self._page(case.SID, script=script)
            page.goto(f"{self.live_server_url}/student/graduation/")
            expect(page.get_by_role("radio", name="With your registered courses")).to_be_checked()
            expect(page.locator(OWN).last).to_be_visible()
            expect(page.locator(RECOMMENDED).last).to_be_hidden()

            page.get_by_text("With the recommended courses").click()
            expect(page.locator(RECOMMENDED).last).to_be_visible()
            expect(page.locator(OWN).last).to_be_hidden()
            marks = page.locator(f"{RECOMMENDED} .sgr-mark")
            expect(marks).to_have_text(["Leave out", "Add", "Add"])
            # Both answers stay in sight, and the arrows go from one to the other.
            expect(page.locator(".sgr-when")).to_have_text(["Term 1, 1450", "Term 2, 1449"])
            page.get_by_role("radio", name="With the recommended courses").press("ArrowUp")
            expect(page.locator(OWN).last).to_be_visible()
            expect(page.locator(RECOMMENDED).last).to_be_hidden()

    def test_on_a_phone_a_term_is_a_line_that_opens(self) -> None:
        self._student()
        for script in (True, False):
            page = self._page(case.SID, viewport=PHONE, touch=True, script=script)
            page.goto(f"{self.live_server_url}/student/graduation/")
            heads, courses = page.locator(".sgr-head"), page.locator(".sgr-courses")
            expect(heads).to_have_count(5)
            # The bar says how much is done, and its words are for who cannot see it.
            said = page.locator(".sgr-of").first
            self.assertLessEqual(said.bounding_box()["height"], 1.5)
            self.assertIn("hours of the plan", said.inner_text())
            # The next one with courses is open.
            self.assertEqual(
                [one.is_visible() for one in courses.all()], [False, True, False, False]
            )
            # The whole line is its button: the name opens it, and the far end closes it.
            heads.nth(0).get_by_role("heading").click(force=True)
            expect(courses.nth(0)).to_be_visible()
            heads.nth(0).locator(".sgr-hours").click(force=True)
            expect(courses.nth(0)).to_be_hidden()
            # And the keyboard's: Enter on a button that says which term it is.
            button = heads.nth(0).locator("summary")
            self.assertEqual(" ".join(button.inner_text().split()), "Courses of Term 1, 1448")
            button.focus()
            page.keyboard.press("Enter")
            expect(courses.nth(0)).to_be_visible()
            # A term without courses says so, and has nothing to open.
            self.assertEqual(page.locator(".sgr-fold").count(), 4)
            expect(page.locator(".sgr-none")).to_have_text("No courses")
            page.locator(".sgr-back").click()
            page.wait_for_url("**/student/")

    def test_a_bar_shows_where_the_hours_of_its_term_stand_in_the_plan(self) -> None:
        self._student()
        with live_server_paused(self.server_thread):
            terms = case.graduation_page.page(case.SID, "en")["answers"][0]["terms"]
        said = [
            [round(one[at] / one["total"] * 100) for at in ("before", "done")]
            if one["done"] > one["before"]
            else None
            for one in terms
        ]
        self.assertEqual(said[-1][1], 100)
        self.assertGreater(said[0][1], said[0][0])
        for language in ("en", "ar"):
            drawn = self._open(language).locator(".sgr-bar").evaluate_all(BARS)
            self.assertEqual(drawn, said, language)
