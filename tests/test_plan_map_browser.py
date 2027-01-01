"""The map of a plan in a real browser (static/js/prereq-graph.js and student_plan_map.html).

A course that is chosen marks what it needs and what it leads to, and the line over the map says it
in words; the field finds a course; a phone has the terms under each other. Nothing is cut or runs
off the page, in English and Arabic, light and dark. The student is made up
(tests/student_planner_support.py); the other pages with a map are in their own tests.
"""

from __future__ import annotations

import re

from core.models import Prerequisite
from tests import student_planner_support as sp
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    UNREADABLE,
    _Browsers,
    expect,
)

MAP = "/student/plan-map/"
LIST = "/student/courses/"
#: The courses a class is on, in the order of the map.
WITH = "(boxes, name) => boxes.filter((b) => b.classList.contains(name)).map((b) => b.dataset.c)"
#: Each line with the two boxes it joins: how far its ends are from their sides.
#: How far the lines of each name begin from where its code begins.
SIDES = r"""() => {
  const rtl = document.documentElement.dir === 'rtl';
  const begins = (el) => {
    const words = document.createRange();
    words.selectNodeContents(el);
    // A line of words in two directions is drawn in several pieces, each as high as its own letters.
    const lines = [];
    for (const piece of [...words.getClientRects()].filter((one) => one.width)) {
      const middle = (piece.top + piece.bottom) / 2;
      const line = lines.find((one) => middle > one[0].top && middle < one[0].bottom);
      if (line) line.push(piece); else lines.push([piece]);
    }
    return lines.map((pieces) => (rtl ? Math.max(...pieces.map((one) => one.right)) : Math.min(...pieces.map((one) => one.left))));
  };
  return [...document.querySelectorAll('.pg-node')].flatMap((node) => {
    const [code] = begins(node.querySelector('.pg-code bdi'));
    return begins(node.querySelector('.pg-name')).map((line) => line - code);
  });
}"""
#: The words that go on in the next line without a hyphen.
BROKEN = r"""(names) => [...document.querySelectorAll(names)].flatMap((name) => {
  const letters = name.firstChild, line = (at) => {
    const one = document.createRange();
    one.setStart(letters, at); one.setEnd(letters, at + 1);
    // The letter after the hyphen has two pieces, and the hyphen is the first.
    return Math.round([...one.getClientRects()].pop().top);
  };
  return [...letters.data.matchAll(/\S+/g)].filter(({0: word, index}) => {
    for (let at = index + 1; at < index + word.length; at += 1) {
      if (letters.data[at] !== '\u00ad' && line(at) !== line(index)) return letters.data[at - 1] !== '\u00ad';
    }
    return false;
  }).map(([word]) => word);
})"""
ENDS = """() => [...document.querySelectorAll('.pg-edge')].map((line) => {
  const box = (code) => document.querySelector(`.pg-node[data-c="${code}"]`).getBoundingClientRect();
  const from = box(line.dataset.f), to = box(line.dataset.t), rtl = document.documentElement.dir === 'rtl';
  // By the frame of the drawing: Safari's getScreenCTM leaves out that an Arabic one is turned round.
  const svg = line.ownerSVGElement, frame = svg.getBoundingClientRect(), view = svg.viewBox.baseVal;
  const at = (length) => {
    const point = line.getPointAtLength(length), across = point.x / view.width * frame.width;
    return {
      x: rtl ? frame.right - across : frame.left + across,
      y: frame.top + point.y / view.height * frame.height,
    };
  };
  const start = at(0), end = at(line.getTotalLength());
  return {
    off: Math.max(
      Math.abs(start.x - (rtl ? from.left : from.right)), Math.abs(end.x - (rtl ? to.right : to.left)),
      Math.abs(start.y - (from.top + from.height / 2)), Math.abs(end.y - (to.top + to.height / 2)),
    ),
  };
})"""


class TheMapOfThePlanTests(_Browsers):
    def setUp(self) -> None:
        super().setUp()
        for code, name, term, needs in (
            ("SPL301", "PROBABILITY AND STATISTICS FOR ENGINEERS", 5, "SP211"),
            ("SPL302", "SOFTWARE MODELLING AND ANALYSIS", 7, "SPL301"),
        ):
            sp.add_course(code, name=name, plan_term=term)
            Prerequisite.objects.create(
                program=sp.PROGRAM, course_code=code, prerequisite_course_code=needs
            )
        Prerequisite.objects.create(
            program=sp.PROGRAM, course_code="SPL302", prerequisite_course_code="90(HOURS)"
        )

    def _open(self, language: str = "en", path: str = MAP, **more):
        page = self._page(sp.SID, language, **more)
        self._go(page, path)
        page.locator(".pg-node").first.wait_for()
        return page

    def _are(self, page, name: str) -> list[str]:
        return sorted(page.eval_on_selector_all(".pg-node", WITH, name))

    def test_a_chosen_course_shows_its_chain_and_says_it_in_words(self) -> None:
        page = self._open()
        expect(page.locator("#mapHint")).to_be_visible()
        page.locator('[data-c="SPL301"]').click()
        self.assertEqual(self._are(page, "is-on"), ["SPL301"])
        before = {"SP211", "SPL301", "SPL302"}
        self.assertTrue(before <= set(self._are(page, "hl")), self._are(page, "hl"))
        self.assertNotIn("SP212", self._are(page, "hl"))
        expect(page.locator("#mapHint")).to_be_hidden()
        chosen = page.locator("#mapChosen")
        expect(chosen).to_contain_text("SPL301")
        expect(chosen).to_contain_text("Probability and Statistics for Engineers")
        expect(chosen).to_contain_text("Needs SP211")
        expect(chosen).to_contain_text("Leads to 1 course")
        expect(page.locator('[data-c="SPL301"]')).to_have_attribute("aria-pressed", "true")
        # The hours a course asks for are said as its requirement and are no course of the map.
        page.locator('[data-c="SPL302"]').click()
        expect(chosen).to_contain_text("Needs SPL301, 90 hours")
        self.assertEqual(page.locator('.pg-node[data-c*="HOURS"]').count(), 0)
        # Its code leads to its page; the address and the way to the list keep it.
        expect(page.locator("#mapCode")).to_have_attribute("href", f"{LIST}SPL302/")
        self.assertTrue(page.url.endswith("?course=SPL302"), page.url)
        page.reload()
        expect(chosen).to_contain_text("SPL302")
        page.get_by_role("link", name="List").click()
        page.wait_for_url(f"**{LIST}?course=SPL302")
        expect(page.locator("#cdHeading")).to_contain_text("SPL302")
        page.get_by_role("link", name="Plan map").click()
        page.wait_for_url(f"**{MAP}?course=SPL302")
        # Pressed again, or Clear, or Escape: nothing is chosen.
        for leave in (
            lambda: page.locator('[data-c="SPL302"]').click(),
            lambda: page.get_by_role("button", name="Clear").click(),
            lambda: page.keyboard.press("Escape"),
        ):
            if not self._are(page, "is-on"):
                page.locator('[data-c="SPL302"]').click()
            leave()
            self.assertEqual(self._are(page, "is-on") + self._are(page, "hl"), [])
            expect(page.locator("#mapHint")).to_be_visible()
            self.assertTrue(page.url.endswith(MAP), page.url)
        self.assertEqual(self.trouble, [])

    def test_the_chain_shows_while_a_course_is_pointed_at(self) -> None:
        page = self._open()
        page.locator('[data-c="SP211"]').hover()
        self.assertIn("SPL302", self._are(page, "hl"))
        expect(page.locator("#mapHint")).to_be_visible()
        page.locator("h1").hover()
        self.assertEqual(self._are(page, "hl"), [])
        # A chosen course stays marked, whatever is pointed at.
        page.locator('[data-c="SPL302"]').click()
        marked = self._are(page, "hl")
        page.locator('[data-c="SP201"]').hover()
        self.assertEqual(self._are(page, "hl"), marked)

    def test_the_field_sets_the_others_aside_and_enter_chooses(self) -> None:
        page = self._open()
        every = page.locator(".pg-node").count()
        find = page.get_by_label("Find a course")
        for typed, found in (("probab", ["SPL301"]), ("spl 302", ["SPL302"])):
            find.fill(typed)
            aside = self._are(page, "is-aside")
            self.assertEqual(len(aside), every - 1, typed)
            self.assertNotIn(found[0], aside)
        find.press("Enter")
        expect(page.locator("#mapChosen")).to_contain_text("SPL302")
        find.fill("nothing like it")
        find.press("Enter")
        expect(page.locator("#mapChosen")).to_contain_text("SPL302")
        find.fill("")
        self.assertEqual(self._are(page, "is-aside"), [])

    def test_a_name_in_the_other_language_stands_at_the_side_of_its_code(self) -> None:
        for language in ("en", "ar"):
            page = self._open(language)
            sides = page.evaluate(SIDES)
            self.assertGreater(len(sides), 10)
            self.assertLess(max(abs(side) for side in sides), 1.5, language)

    def test_the_lines_join_the_boxes_in_both_directions(self) -> None:
        for language in ("en", "ar"):
            page = self._open(language, f"{MAP}?course=SPL301")
            self.assertEqual(page.locator(".pg-edge").count(), 0)
            page.locator("#scPgChain").click()
            expect(page.locator("#scPgChain")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#scPgTerm")).to_have_attribute("aria-pressed", "false")
            self.assertEqual(self._are(page, "is-on"), ["SPL301"], "the choice stays")
            for width in (1440, 1000):
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function(SETTLED, arg=width)
                ends = page.evaluate(ENDS)
                self.assertGreater(len(ends), 4)
                self.assertLess(max(one["off"] for one in ends), 2, (language, width, ends))
                found = page.evaluate(LAYOUT, "main")
                self.assertEqual(found["problems"], [], (language, width))
            lit = page.eval_on_selector_all(
                ".pg-edge.hl", "(all) => all.map((one) => `${one.dataset.f} ${one.dataset.t}`)"
            )
            self.assertIn("SP211 SPL301", lit)
            self.assertIn("SPL301 SPL302", lit)
        self.assertEqual(self.trouble, [])

    def test_nothing_is_cut_at_any_width(self) -> None:
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._open(language, f"{MAP}?course=SPL301")
                page.evaluate(fonts)
                for width in (1440, 1280, 1100, 900, 390, 360, 320):
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'}"
                    with self.subTest(where):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.wait_for_function(SETTLED, arg=width)
                        found = page.evaluate(LAYOUT, "main")
                        self.assertEqual(found["problems"], [], where)
                        self.assertGreater(found["lines"], 20, where)
                        if width < 400:
                            # The field of the bar is a sign of its own size until it is pressed.
                            small = page.evaluate(SMALL_TARGETS, "main")
                            self.assertEqual(
                                [one for one in small if "#mapFind" not in one], [], where
                            )
        self.assertEqual(self.trouble, [])

    def test_a_word_wider_than_its_card_is_parted_with_a_hyphen(self) -> None:
        sp.add_course("SPL303", name="PROGRAMMING AND ENTREPRENEURSHIP", plan_term=8)
        page = self._open(viewport={"width": 1100, "height": 900})
        name = page.locator('[data-c="SPL303"] .pg-name')
        for width, said in (
            (1100, "Programming and Entrepreneur\u00adship"),
            (1440, "Programming and Entrepreneurship"),
            (1100, "Programming and Entrepreneur\u00adship"),
        ):
            page.set_viewport_size({"width": width, "height": 900})
            expect(name).to_have_js_property("textContent", said)
            self.assertEqual(page.evaluate(BROKEN, ".pg-name"), [], width)
        page.locator("#mapFind").fill("entrepreneurship")
        expect(page.locator('[data-c="SP211"]')).to_have_class(re.compile("is-aside"))
        self.assertNotIn("is-aside", page.locator('[data-c="SPL303"]').get_attribute("class"))
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(path=f"{MAP}?course=SPL301", theme=theme)
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 20, theme)
            self.assertEqual(seen["weak"], [], theme)

    def test_a_phone_has_the_terms_under_each_other_and_the_choice_stays_in_sight(self) -> None:
        for language in ("en", "ar"):
            page = self._open(language, viewport=PHONE)
            expect(page.locator("#scPgChain")).to_be_hidden()
            tops = page.eval_on_selector_all(
                ".pg-band", "(all) => all.map((one) => Math.round(one.getBoundingClientRect().top))"
            )
            self.assertEqual(tops, sorted(set(tops)), "a term stands beside another")
            last = page.locator('[data-c="SPL302"]')
            last.scroll_into_view_if_needed()
            last.click()
            chosen = page.locator("#mapChosen").bounding_box()
            self.assertGreaterEqual(chosen["y"], 0, "the line with the choice has scrolled away")
            self.assertLess(chosen["y"], PHONE["height"] / 3)
        self.assertEqual(self.trouble, [])

    def test_a_plan_without_a_student_says_what_is_wrong_in_it(self) -> None:
        # The staff's map has the table of requirements as it is, hours and all.
        page = self._open()
        page.evaluate(
            """() => {
              const host = document.createElement('div');
              host.id = 'plain';
              document.querySelector('#scGraph').replaceChildren(host);
              const needs = (course_code, prerequisite_course_code) => ({ course_code, prerequisite_course_code });
              PrereqGraph.render([
                needs('AA201', 'AA101'), needs('AA202', 'AA201'), needs('AA301', 'AA302'),
                needs('AA301', '144(HOURS)'), needs('AA201', 'ZZ100'),
              ], host, { termOf: { AA101: 1, AA201: 2, AA202: 2, AA301: 3, AA302: 4 } });
            }"""
        )
        boxes = page.locator("#plain .pg-node")
        self.assertEqual(
            sorted(boxes.evaluate_all("(all) => all.map((one) => one.dataset.c)")),
            ["AA101", "AA201", "AA202", "AA301", "AA302", "ZZ100"],
        )
        expect(page.locator('#plain [data-c="AA301"]')).to_contain_text("After 144 hours")
        expect(page.locator('#plain [data-c="ZZ100"]')).to_contain_text("Not in the plan")
        said = page.locator("#plain .pg-warn")
        expect(said).to_contain_text("Prerequisites in the same term: 1")
        expect(said).to_contain_text("Prerequisites after their course: 1")
        expect(said).to_contain_text("AA201 → AA202, AA302 → AA301")
        # No student, so no states to explain.
        expect(page.locator("#plain .pg-legend")).to_have_count(0)

    def test_without_scripts_the_page_leads_to_the_list(self) -> None:
        page = self._page(sp.SID, script=False)
        page.goto(f"{self.live_server_url}{MAP}")
        # Nothing that needs a script is shown as if it worked.
        for part in ("#scPgChain", "#mapFind"):
            expect(page.locator(part)).to_be_hidden()
        page.locator("#scGraph a").click()
        page.wait_for_url(f"**{LIST}")
