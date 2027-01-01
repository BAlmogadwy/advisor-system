"""The planner screen on phones (<= 768 px), in a real browser: the picker's two-tab switch, the "+"
on every available row, a course's sections under its row, the foot that holds what the plan comes
to and the one button to press next, the option tabs in one line, the week fitting its frame, and
44 px targets - at 390 and 360,
English and Arabic. Same synthetic student and fakes as the other board tests.
"""

from __future__ import annotations

from tests.planner_board_support import BuildFake, PlannerBoardCase, expect
from tests.test_planner_board_picker_browser import CATALOG

SIZES = (390, 360)
PAGE_OVERFLOW = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
SCROLL_TO_END = "() => { const m = document.querySelector('main'); m.scrollTo(0, m.scrollHeight); }"
# What is not the foot's own and stands over it, wherever the page is scrolled to.
OVER_THE_FOOT = """() => {
  const main = document.querySelector('main');
  const ground = [...document.querySelectorAll('#plbBuildWhy, #plbPhoneSum')]
    .find((n) => n.getClientRects().length && getComputedStyle(n).position === 'fixed');
  const foot = ground.getBoundingClientRect();
  const over = new Set();
  for (let y = 0; y <= main.scrollHeight - main.clientHeight + 40; y += 40) {
    main.scrollTop = y;
    for (let x = 4; x < window.innerWidth; x += 20) {
      for (const line of [foot.top + 3, foot.top + foot.height / 2, foot.bottom - 3]) {
        const on = document.elementFromPoint(x, line);
        if (!on || !on.closest('#plbBuild, #plbBuildWhy, #plbPhoneSum, #plbActs')) {
          over.add(on ? `${on.tagName.toLowerCase()}#${on.id}.${on.getAttribute('class')}` : 'nothing');
        }
      }
    }
  }
  return { over: [...over], far: main.scrollHeight - main.clientHeight, top: Math.round(foot.top) };
}"""


class PlannerBoardPhoneTests(PlannerBoardCase):
    def _phone(self, width=390, language="en", built=False, plan=True):
        fake = BuildFake()
        fake.catalog_payload = CATALOG
        if built:
            page, fake = self._built(fake, width=width, height=900, language=language)
        else:
            page = self._open(fake, width=width, height=900, language=language, plan=plan)
        return page, fake

    @staticmethod
    def _shown(page, selector) -> bool:
        return page.locator(selector).is_visible()

    def _at_the_foot(self, page, selector, msg=None) -> dict:
        """The box of a control that stands in the foot of the window, a finger high."""
        box = page.locator(selector).bounding_box()
        foot = page.locator("#plbPhoneSum").bounding_box() or {"y": 900 - 64}
        self.assertGreaterEqual(box["y"], foot["y"], msg=msg)
        self.assertLessEqual(box["y"] + box["height"], 900, msg=msg)
        self.assertGreaterEqual(box["height"], 43.9, msg=msg)
        return box

    # ── the two-tab switch ────────────────────────────────────────────────────────────────
    def test_the_switch_shows_one_panel_and_keeps_its_choice(self) -> None:
        page, _fake = self._phone()
        tabs = page.locator("#plbPickTabs")
        self.assertEqual(tabs.get_attribute("role"), "tablist")
        self.assertEqual(self._text(page, "#plbPickTabAvail"), "Available 2")
        self.assertTrue(self._shown(page, "#plbAvail"))
        self.assertFalse(self._shown(page, "#plbPlan"))
        # Every row has its own "+": no button that adds the ticked ones, for there are no ticks.
        self.assertFalse(self._shown(page, "#plbXAdd"))
        self.assertEqual(page.locator("#plbAvailList .plb-tick:visible").count(), 0)
        page.click("#plbPickTabPlan")
        self.assertTrue(self._shown(page, "#plbPlan"))
        self.assertFalse(self._shown(page, "#plbAvail"))
        self.assertEqual(page.get_attribute("#plbPickTabPlan", "aria-selected"), "true")
        self.assertEqual(self._text(page, "#plbPickTabPlan"), "Plan 5")
        # a redraw (a course taken out) keeps the chosen panel
        self._remove(page, "AI342")
        self.assertTrue(self._shown(page, "#plbPlan"))
        self.assertEqual(self._text(page, "#plbPickTabPlan"), "Plan 4")
        # a desktop width shows both panels and no switch
        page.set_viewport_size({"width": 1440, "height": 900})
        self.assertTrue(self._shown(page, "#plbAvail") and self._shown(page, "#plbPlan"))
        self.assertFalse(self._shown(page, "#plbPickTabs"))

    # ── the "+" on every row ──────────────────────────────────────────────────────────────
    def test_plus_adds_the_whole_course_and_stays_on_available(self) -> None:
        page, _fake = self._phone()
        plus = page.locator("#plbAvailList .plb-addbtn[data-code='STAT305']")
        self.assertEqual(plus.get_attribute("aria-label"), "Add STAT305")
        box = plus.bounding_box()
        self.assertGreaterEqual(min(box["width"], box["height"]), 43.9)
        before = page.locator("#plbPlanList .plb-prow:not(.plb-prow--kept)").count()
        plus.click()
        self.assertEqual(
            page.locator("#plbPlanList .plb-prow:not(.plb-prow--kept)").count(), before + 1
        )
        self.assertEqual(page.locator("#plbZoneCourses").get_attribute("data-tab"), "avail")
        self.assertTrue(self._shown(page, "#plbAvail"))
        self.assertEqual(page.locator("#plbAvailList .plb-addbtn[data-code='STAT305']").count(), 0)
        page.click("#plbPickTabPlan")
        self.assertEqual(
            page.locator("#plbPlanList .plb-prow[data-code='STAT305'] .plb-secbtn").get_attribute(
                "data-limited"
            ),
            None,
        )

    def test_plus_adds_only_the_ticked_sections(self) -> None:
        page, _fake = self._phone()
        page.click("#plbAvailList .plb-secsbtn[data-code='CS351']")
        page.locator("#plbAvailList .plb-sec[data-tsid='14']").click()
        plus = page.locator("#plbAvailList .plb-addbtn[data-code='CS351']")
        self.assertEqual(plus.get_attribute("aria-label"), "Add CS351, section M1")
        plus.click()
        page.click("#plbPickTabPlan")
        expect(
            page.locator("#plbPlanList .plb-prow[data-code='CS351'] .plb-secbtn")
        ).to_have_attribute("data-limited", "true")

    # ── the foot: what the plan comes to, and the one thing to press next ─────────────────
    def test_the_foot_says_what_the_plan_comes_to_beside_build(self) -> None:
        for language, words in (("en", "15 of 18 hours"), ("ar", "15 من 18 ساعة")):
            page, _fake = self._phone(language=language)
            total = page.locator("#plbPhoneSum")
            expect(total).to_be_visible()
            self.assertEqual(self._text(page, "#plbPhoneSum"), words)
            build = self._at_the_foot(page, "#plbBuild", language)
            # The words have the width the button leaves.
            line = page.locator("#plbPhoneSum > b").bounding_box()
            apart = (
                build["x"] - (line["x"] + line["width"])
                if language == "en"
                else line["x"] - (build["x"] + build["width"])
            )
            self.assertGreater(apart, 8, msg=language)
            # There whichever list is shown, and however far the page is scrolled.
            page.click("#plbPickTabPlan")
            expect(total).to_be_visible()
            page.evaluate(SCROLL_TO_END)
            self.assertEqual(self._at_the_foot(page, "#plbBuild", language), build)
        # the warning when over the limit
        self._rules_open(page)
        page.fill("#plbMaxIn", "3")
        page.press("#plbMaxIn", "Enter")
        self.assertEqual(total.get_attribute("data-over"), "true")
        self.assertEqual(self._text(page, "#plbPhoneSum"), "15 من 3 ساعات 6 ساعات فوق الحد")

    def test_the_foot_says_why_build_is_off(self) -> None:
        page, _fake = self._phone(plan=False)
        why = page.locator("#plbBuildWhy")
        expect(why).to_have_text("Add a course to the plan to build options.")
        expect(why).to_be_in_viewport()
        expect(page.locator("#plbPhoneSum")).to_be_hidden()  # one thing at a time
        expect(page.locator("#plbBuild")).to_be_disabled()
        self._at_the_foot(page, "#plbBuild")
        page.click("#plbAvailList .plb-addbtn[data-code='AI331']")
        expect(why).to_be_empty()
        expect(page.locator("#plbPhoneSum")).to_have_text("12 of 18 hours")
        expect(page.locator("#plbBuild")).to_be_enabled()

    def test_whatever_passes_under_the_foot_stays_under_it(self) -> None:
        for width, height in ((390, 640), (320, 568)):
            for state in ("nothing chosen", "a plan", "built", "out of date"):
                page, _fake = self._phone(
                    width, built=state in ("built", "out of date"), plan=state != "nothing chosen"
                )
                page.set_viewport_size({"width": width, "height": height})
                if state == "nothing chosen":
                    page.click("#plbAvailList .plb-secsbtn[data-code='CS351']")
                if state == "out of date":
                    page.click("#plbAvailList .plb-addbtn[data-code='STAT305']")
                for tab in ("#plbPickTabAvail", "#plbPickTabPlan"):
                    page.click(tab)
                    seen = page.evaluate(OVER_THE_FOOT)
                    where = f"{width}px, {state}, {tab}: {seen}"
                    self.assertEqual(seen["over"], [], msg=where)
                    self.assertGreater(seen["far"], 300, msg=where)  # there is much to scroll
                    self.assertGreater(seen["top"], height - 110, msg=where)

    def test_after_a_build_review_takes_the_foot_and_rebuild_the_bar(self) -> None:
        for language in ("en", "ar"):
            page, _fake = self._phone(language=language, built=True)
            self._at_the_foot(page, "#plbReview", language)
            bar = page.locator(".page-header").bounding_box()
            rebuild = page.locator("#plbBuild").bounding_box()
            self.assertLessEqual(rebuild["y"] + rebuild["height"], bar["y"] + bar["height"])
            # A changed plan cannot be applied: Build comes back to the foot.
            page.click("#plbAvailList .plb-addbtn[data-code='STAT305']")
            self._at_the_foot(page, "#plbBuild", language)
            review = page.locator("#plbReview").bounding_box()
            side = page.locator("#plbGlance").bounding_box()
            self.assertGreater(review["y"], side["y"])  # in its place at the end of the page
            # The end of the page comes clear of the foot.
            page.evaluate(SCROLL_TO_END)
            last = page.locator("#plbActs").bounding_box()
            self.assertLessEqual(
                last["y"] + last["height"], page.locator("#plbPhoneSum").bounding_box()["y"]
            )

    def test_the_section_panel_opens_over_the_whole_width_under_its_row(self) -> None:
        for language in ("en", "ar"):
            page, _fake = self._phone(language=language)
            page.click("#plbPickTabPlan")
            row = page.locator("#plbPlanList .plb-prow[data-code='AI331']")
            row.locator(".plb-secbtn").click()
            pop = page.locator("#plbPop")
            expect(pop).to_be_visible()
            self.assertEqual(
                pop.evaluate("n => getComputedStyle(n).position"), "static", msg=language
            )
            pb, rb = pop.bounding_box(), row.bounding_box()
            lb = page.locator("#plbPlanList").bounding_box()
            self.assertGreaterEqual(pb["y"], rb["y"] + rb["height"] - 1, msg=language)
            self.assertGreaterEqual(pb["width"], lb["width"] - 2, msg=language)
            self.assertLessEqual(page.evaluate(PAGE_OVERFLOW), 0, msg=language)

    def test_a_class_in_the_week_opens_its_panel_whichever_list_is_shown(self) -> None:
        page, _fake = self._phone(built=True)
        self.assertEqual(page.locator("#plbZoneCourses").get_attribute("data-tab"), "avail")
        block = page.locator("#plbWeek .wk-b[data-act='week-open'][data-code='AI331']").first
        block.click()
        expect(page.locator("#plbPop")).to_be_in_viewport()
        expect(page.locator("#plbDetailTitle")).to_contain_text("AI331")
        page.keyboard.press("Escape")
        expect(page.locator("#plbPop")).to_be_hidden()
        expect(block).to_be_focused()

    # ── no page overflow: one line of tabs, the week fits ─────────────────────────────────────
    def test_the_tabs_stand_in_one_line_and_the_week_fits(self) -> None:
        for language in ("en", "ar"):
            for width in SIZES:
                page, _fake = self._phone(width=width, language=language, built=True)
                msg = (language, width)
                self.assertLessEqual(page.evaluate(PAGE_OVERFLOW), 0, msg=msg)
                # The registered timetable and the option on screen; the rest under "More".
                tabs = page.eval_on_selector_all(
                    "#plbTabs .plb-tab",
                    "ts => ts.map(t => { const r = t.getBoundingClientRect();"
                    " return [Math.round(r.top), r.left, r.right, t.scrollWidth - t.clientWidth]; })",
                )
                self.assertGreater(len(tabs), 1, msg=msg)
                self.assertEqual(len({t[0] for t in tabs}), 1, msg=msg)
                more = page.locator("#plbMoreBtn").bounding_box()
                self.assertEqual([t for t in tabs if t[3] > 1], [], msg=msg)
                self.assertEqual([t for t in tabs if t[1] < 0 or t[2] > width], [], msg=msg)
                # None of them runs under the button that lists the rest.
                inside = more["x"] + 1, more["x"] + more["width"] - 1
                self.assertEqual(
                    [t for t in tabs if t[1] < inside[1] and t[2] > inside[0]], [], msg=msg
                )
                grid, frame = page.evaluate(
                    "() => { const g = document.querySelector('#plbWeek .wk-grid');"
                    " const f = document.getElementById('plbWeek');"
                    " return [[g.scrollWidth, g.clientWidth, g.getBoundingClientRect().width],"
                    " f.clientWidth]; }"
                )
                self.assertLessEqual(grid[0], grid[1], msg=msg)  # no sideways scroll
                self.assertLessEqual(grid[2], frame + 0.5, msg=msg)
                outside = page.eval_on_selector_all(
                    "#plbWeek *",
                    "ns => ns.filter(n => !n.closest('.sr-only'))"
                    ".map(n => [n.getAttribute('class'), n.getBoundingClientRect()])"
                    ".filter(([, r]) => r.width && (r.left < -0.5 || r.right > innerWidth + 0.5))"
                    ".map(([name]) => name)",
                )
                self.assertEqual(outside, [], msg=msg)
                page.click("#plbPickTabPlan")
                self.assertLessEqual(page.evaluate(PAGE_OVERFLOW), 0, msg=msg)
                week = page.locator("#plbWeekPanel").bounding_box()
                glance = page.locator("#plbGlance").bounding_box()
                self.assertGreaterEqual(glance["y"], week["y"] + week["height"] - 1, msg=msg)

    def test_the_bar_and_its_panels_fill_the_width(self) -> None:
        for language in ("en", "ar"):
            page, _fake = self._phone(built=True, language=language)
            sid = page.locator("#plbStudentId").evaluate(
                "n => n.closest('.fb-search').getBoundingClientRect().toJSON()"
            )
            term = page.locator("#plbTermBtn").bounding_box()
            name = page.locator("#plbWho").bounding_box()
            rules = page.locator("#plbRulesBox > summary").bounding_box()
            self.assertAlmostEqual(term["y"], sid["y"], delta=1)
            self.assertGreaterEqual(name["y"], sid["y"] + sid["height"] - 1)
            self.assertGreaterEqual(rules["y"], term["y"] + term["height"] - 1)
            self.assertGreaterEqual(min(term["height"], rules["height"], sid["height"]), 43.9)
            # Each panel opens under the bar, from edge to edge, one rule to a line.
            for opener, panel in (
                ("#plbTermBtn", "#plbTermPop"),
                ("#plbRulesBox > summary", "#plbZoneRules"),
            ):
                page.click(opener)
                box = page.locator(panel).bounding_box()
                bar = page.locator(".page-header").bounding_box()
                self.assertEqual((box["x"], box["width"]), (0, 390), msg=(language, panel))
                self.assertGreaterEqual(box["y"], bar["y"] + bar["height"] - 2)
            rows = page.eval_on_selector_all(
                "#plbZoneRules > :is(.plb-rule, .tick)",
                "rs => rs.map(r => Math.round(r.getBoundingClientRect().top))",
            )
            self.assertEqual(len(rows), 6)
            self.assertEqual(len(rows), len(set(rows)))
            self.assertLessEqual(page.evaluate(PAGE_OVERFLOW), 0, msg=language)

    # ── touch targets ─────────────────────────────────────────────────────────────────────
    def test_every_control_of_the_page_is_44px_on_a_phone(self) -> None:
        small = """() => {
          const out = [];
          for (const c of document.querySelectorAll('main :is(button, input, select, summary, a, [role=tab])')) {
            if (c.closest('.wk-b, [hidden], .sr-only, .visually-hidden')) continue;      // a block of the week is a picture
            if (c.closest('details:not([open]) > :not(summary)')) continue;
            if (c.type === 'hidden' || !c.getClientRects().length) continue;
            const target = c.closest('label, .fb-search') || c;
            const r = target.getBoundingClientRect();
            if (!r.width || !r.height) continue;
            if (Math.min(r.width, r.height) < 43.5) out.push((c.id || c.className || c.tagName) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
          }
          return out;
        }"""
        for language in ("en", "ar"):
            for width in SIZES:
                page, _fake = self._phone(width=width, language=language, built=True)
                page.click("#plbAvailList .plb-secsbtn[data-code='CS351']")
                self.assertEqual(page.evaluate(small), [], msg=(language, width, "avail"))
                page.click("#plbPickTabPlan")
                page.click("#plbPlanList .plb-prow[data-code='AI331'] .plb-secbtn")
                self.assertEqual(page.evaluate(small), [], msg=(language, width, "plan"))
                self._rules_open(page)
                self.assertEqual(page.evaluate(small), [], msg=(language, width, "rules"))
