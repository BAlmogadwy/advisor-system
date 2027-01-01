"""The planner board's timetables in a real browser: one colour per course, what an option changes,
its figures, the graduation header, and the button that applies it.

The same synthetic student and fakes as the other parts (tests/planner_board_support.py). The plan
is AI331 and AI342; B2 leaves AI342 out, C1 and B1 place both.
"""

from __future__ import annotations

import re

from tests.planner_board_support import (
    FILLED,
    READY,
    BuildFake,
    PlannerBoardCase,
    expect,
)

TINTS = """() => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const rgb = (v) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = v; cx.fillRect(0, 0, 1, 1);
    return [...cx.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const lum = (c) => c.map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; })
    .reduce((s, x, i) => s + x * [0.2126, 0.7152, 0.0722][i], 0);
  const ratio = (a, b) => { const x = lum(a); const y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const root = document.querySelector('.plb');
  const probe = document.createElement('span');
  root.append(probe);
  const out = [];
  for (let i = 1; i <= 10; i += 1) {
    probe.style.background = `var(--c${i}-bg)`;
    const tint = rgb(getComputedStyle(probe).backgroundColor);
    for (const token of ['--t0', '--t1', '--t2']) {
      probe.style.color = `var(${token})`;
      out.push({ hue: i, token, ratio: +ratio(tint, rgb(getComputedStyle(probe).color)).toFixed(2) });
    }
  }
  probe.remove();
  return out;
}"""
# The colour of a course in its row of the plan, and in every block of it in the week.
HUES = """(code) => {
  const row = document.querySelector(`#plbPlanList .plb-prow[data-code='${code}'] .wk-sw`);
  return { row: row ? row.dataset.hue || null : 'missing',
    week: [...new Set([...document.querySelectorAll(`#plbWeek .wk-b:not([data-kind='alt'])[data-code='${code}']`)].map((b) => b.dataset.hue))] };
}"""
# What the blocks of a course are drawn with.
GROUND = """() => { const b = document.querySelector('#plbWeek .wk-b[data-kind="new"]');
  const s = getComputedStyle(b); return [s.backgroundColor, s.borderInlineStartColor]; }"""


class PlannerBoardOptionsTests(PlannerBoardCase):
    start_on = "C1"

    def _projected_board(self, **kwargs):
        fake = BuildFake()
        fake.projection_answer = lambda body: (200, READY)
        page, fake = self._built(fake, **kwargs)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        return page

    @staticmethod
    def _changes(page) -> list[list[str]]:
        """What the option on screen changes: [course, kind] for each line."""
        return page.eval_on_selector_all(
            "#plbSecs .plb-sr", "rs => rs.map(r => [r.dataset.code, r.dataset.kind])"
        )

    # ── 1. One colour per course ─────────────────────────────────────────────────────────
    def test_a_course_has_the_same_colour_in_its_row_and_its_week_blocks(self) -> None:
        page, _fake = self._built()
        codes = ("AI331", "AI342", "CS301", "CS322", "CS330")
        hues = {code: page.evaluate(HUES, code) for code in codes}
        for code, hue in hues.items():
            self.assertEqual(hue["week"], [hue["row"]], msg=code)
        self.assertEqual(len({hue["row"] for hue in hues.values()}), len(codes))
        self.assertEqual((hues["AI331"]["row"], hues["AI342"]["row"]), ("4", "5"))
        # another tab, another week: the colours stay with the courses
        self._pick(page, "B1")
        self.assertEqual({code: page.evaluate(HUES, code) for code in codes}, hues)

    def test_the_planned_hues_clear_contrast_in_both_themes(self) -> None:
        page, _fake = self._built()
        for theme in ("light", "dark"):
            page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
            page.wait_for_function("() => document.getAnimations().length === 0")
            for item in page.evaluate(TINTS):
                self.assertGreaterEqual(item["ratio"], 4.5, msg=(theme, item))

    def test_a_clash_keeps_priority_over_the_hue(self) -> None:
        page, _fake = self._built(clock=False)
        self._pick(page, "C1")
        # the same node has a hue and (when it clashes) the clash's colour: that one is drawn
        own = page.evaluate(GROUND)
        page.evaluate(
            "() => { document.querySelector('#plbWeek .wk-b[data-kind=\"new\"]').dataset.clash = 'true'; }"
        )
        clash = page.evaluate(GROUND)
        self.assertNotEqual(clash[0], own[0])
        self.assertNotEqual(clash[1], own[1])
        wanted = page.evaluate(
            "() => { const n = document.createElement('i'); n.style.background = 'var(--clash-bg)';"
            " document.querySelector('.plb').append(n); const c = getComputedStyle(n).backgroundColor;"
            " n.remove(); return c; }"
        )
        self.assertEqual(clash[0], wanted)

    # ── 2. The graduation header ─────────────────────────────────────────────────────────
    def test_the_graduation_header_names_the_option_its_term_and_the_timing(self) -> None:
        page = self._projected_board()
        expect(page.locator("#plbGradMic")).to_have_text("Graduates with C1")
        expect(page.locator("#plbGradTerm")).to_have_text(re.compile(r"^Term \d, \d{4}$"))
        expect(page.locator("#plbGradPill")).to_have_text("1 term sooner")
        self._pick(page, "B2")
        expect(page.locator("#plbGradPill")).to_have_text("Same term as now")
        page.click("#plbTabRegistered")
        expect(page.locator("#plbGradMic")).to_have_text("As registered")
        expect(page.locator("#plbGradPill")).to_be_hidden()

    def test_before_a_forecast_the_header_is_not_drawn(self) -> None:
        page, _fake = self._built()
        expect(page.locator("#plbGradTop")).to_be_hidden()

    # ── 3. What the timetable on screen comes to, and what it changes ────────────────────
    def test_the_figures_match_the_tab_facts_of_two_options(self) -> None:
        page, _fake = self._built(width=1440)
        expect(page.locator("#plbGlanceTitle")).to_have_text("At a glance")
        self.assertEqual(
            self._facts(page),
            {
                "Hours": "15 of 18",
                "Days on campus": "4",
                "Free day": "Thursday",
                "Last class ends": "14:00",
                "Longest gap": "2 h 30 min",
            },
        )
        self.assertEqual(self._tab_lines(page, "C1")[1], "4 days · Thu free")
        self.assertTrue(self._tab_lines(page, "C1")[2].startswith("ends 14:00 · gap 2 h 30 min"))
        self._pick(page, "B3")
        self.assertEqual(
            self._facts(page),
            {
                "Hours": "15 of 18",
                "Days on campus": "5",
                "Free day": "None",
                "Last class ends": "16:15",
                "Longest gap": "1 h",
            },
        )
        self.assertIn("5 days", self._tab_lines(page, "B3")[1])
        self.assertIn("ends 16:15", self._tab_lines(page, "B3")[2])
        # The registered timetable has its own.
        page.click("#plbTabRegistered")
        self.assertEqual(
            self._facts(page),
            {
                "Hours": "9 of 18",
                "Days on campus": "4",
                "Free day": "Thursday",
                "Last class ends": "14:00",
                "Longest gap": "45 min",
            },
        )

    def test_changes_lists_what_the_option_changes_and_not_what_stays(self) -> None:
        page, _fake = self._built()
        self.assertEqual(self._changes(page), [["AI331", "added"], ["AI342", "added"]])
        self.assertEqual(self._text(page, "#plbChangesTitle"), "Changes 2")
        self.assertEqual(page.locator("#plbSecs .plb-sch[data-only='true']").count(), 0)
        # The registered courses stay: in the plan they have their rows, in the week their blocks.
        self.assertEqual(self._rows(page, "registered"), ["CS301", "CS322", "CS330"])
        self.assertEqual(len(self._blocks(page, "own")), 6)
        # Nothing is changed by the timetable that is registered.
        page.click("#plbTabRegistered")
        expect(page.locator("#plbChanges")).to_be_hidden()

    def test_the_guidance_and_the_why_sentence_live_beside_the_week(self) -> None:
        page, _fake = self._built()
        self.assertGreater(page.locator("#plbGlance #plbGuide .plb-fr").count(), 0)
        self.assertEqual(page.locator("#plbGrad #plbGuide").count(), 0)
        self.assertEqual(page.locator("#plbGlance #plbWhyBtn").count(), 1)
        self.assertEqual(page.locator("#plbGlance #plbWhy").count(), 1)
        # a column of its own on a wide page; the week has the most room
        box = page.locator("#plbGlance").bounding_box()
        week = page.locator("#plbWeekPanel").bounding_box()
        self.assertGreaterEqual(box["width"], 240)
        self.assertLessEqual(box["width"], 281)
        self.assertGreater(week["width"], 2 * box["width"])
        self.assertGreater(box["x"], week["x"] + week["width"] - 1)

    def test_the_panel_says_which_courses_are_not_placed(self) -> None:
        page, _fake = self._built(width=1440)
        self.assertNotIn("notPlaced", [kind for _code, kind in self._changes(page)])
        self._pick(page, "B2")
        self.assertEqual(self._changes(page), [["AI331", "added"], ["AI342", "notPlaced"]])
        row = "#plbSecs .plb-sr[data-code='AI342']"
        self.assertEqual(self._text(page, f"{row} .plb-kind"), "Not placed")
        # Said in words and in the colour of a warning, not by the colour alone.
        colours = page.evaluate(
            "() => ['notPlaced', 'added'].map(k => getComputedStyle("
            "document.querySelector(`#plbSecs [data-kind=${k}] > .plb-kind`)).color)"
        )
        self.assertNotEqual(colours[0], colours[1])
        page.click("#plbTabRegistered")
        expect(page.locator("#plbChanges")).to_be_hidden()

    # ── 4. Review and apply ──────────────────────────────────────────────────────────────
    def test_before_a_build_there_is_nothing_to_apply(self) -> None:
        page = self._open(BuildFake())
        expect(page.locator("#plbReview")).to_have_text("Review and apply")
        expect(page.locator("#plbReview")).to_be_disabled()
        expect(page.locator("#plbChanges")).to_be_hidden()
        expect(page.locator("#plbApplyWhy")).to_be_hidden()
        # That nothing is saved yet stands behind the sign beside it.
        expect(page.locator("#plbActs .ux-info")).to_be_visible()

    def test_the_review_follows_the_selected_tab(self) -> None:
        page, _fake = self._built()
        for name in ("C1", "B1"):
            self._pick(page, name)
            expect(page.locator("#plbReview")).to_have_text("Review and apply")
            expect(page.locator("#plbReview")).to_be_enabled()
            page.click("#plbReview")
            expect(page.locator("#plbApplyTitle")).to_have_text(f"Review and apply option {name}")
            page.click("#plbApplyCancel")
        page.click("#plbTabRegistered")
        expect(page.locator("#plbReview")).to_have_text("Review and apply")
        expect(page.locator("#plbReview")).to_be_disabled()

    def test_exactly_one_button_is_filled_before_and_after_a_build(self) -> None:
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                page = self._open(BuildFake())
                page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
                page.wait_for_function("() => document.getAnimations().length === 0")
                self.assertEqual(page.evaluate(FILLED), ["plbBuild"])
                expect(page.locator("#plbBuild")).to_have_text("Build options")
                page.click("#plbBuild")
                expect(page.locator("#plbBuild")).to_have_text("Rebuild options")
                expect(page.locator("#plbBuild")).to_be_enabled()
                self._start(page)
                page.wait_for_function("() => document.getAnimations().length === 0")
                self.assertEqual(page.evaluate(FILLED), ["plbReview"])
                page.context.close()

    # ── Language and size ────────────────────────────────────────────────────────────────
    def test_the_arabic_words_of_the_panel(self) -> None:
        page = self._projected_board(language="ar")
        self.assertEqual(self._text(page, "#plbGradMic"), "يتخرّج مع C1")
        self.assertEqual(self._text(page, "#plbGlanceTitle"), "لمحة سريعة")
        self.assertEqual(self._text(page, "#plbChangesTitle"), "التغييرات 2")
        self.assertEqual(self._text(page, "#plbSecs .plb-kind"), "إضافة")
        self.assertEqual(self._text(page, "#plbReview"), "مراجعة وتطبيق")
        self.assertEqual(
            list(self._facts(page)),
            ["الساعات", "أيام الحضور", "يوم بلا محاضرات", "نهاية آخر محاضرة", "أطول فجوة"],
        )
        self._pick(page, "B2")
        self.assertEqual(self._text(page, "#plbSecs [data-kind='notPlaced'] .plb-kind"), "لم يوضع")

    def test_a_phone_stacks_the_glance_under_the_week_without_overflow(self) -> None:
        for language in ("en", "ar"):
            page = self._projected_board(width=390, height=900, language=language)
            wide = page.evaluate(
                "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            self.assertLessEqual(wide, 0, msg=language)
            box = page.locator("#plbGlance").bounding_box()
            week = page.locator("#plbWeekPanel").bounding_box()
            self.assertGreaterEqual(box["y"], week["y"] + week["height"] - 1, msg=language)
            self.assertLessEqual(box["width"], 390, msg=language)

    # ── 5. Stable colours, the build's own cap, words not colour alone ─────────────────────
    def test_a_course_keeps_its_colour_when_another_is_removed(self) -> None:
        page, _fake = self._built()
        before = page.evaluate(HUES, "AI342")["row"]
        self.assertEqual(before, "5")
        self._remove(page, "AI331")
        self.assertEqual(page.evaluate(HUES, "AI342")["row"], before)

    def test_the_glance_reads_the_cap_of_the_build_not_the_live_rule(self) -> None:
        page = self._open(BuildFake())
        self._rules(page, max=18)
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_be_enabled()
        self._start(page)
        self.assertEqual(self._facts(page)["Hours"], "15 of 18")
        self._rules(page, max=16)
        self._pick(page, "B1")
        self.assertEqual(self._facts(page)["Hours"], "15 of 18")

    def test_what_is_registered_is_said_in_words_and_by_a_sign(self) -> None:
        page, _fake = self._built()
        tags = page.eval_on_selector_all(
            "#plbPlanList .plb-prow--kept .plb-reg-tag", "ns => ns.map(n => n.textContent.trim())"
        )
        self.assertEqual(tags, ["Registered"] * 3)
        # In the week a registered class has a sign, and the sign its word.
        self.assertEqual(
            page.locator("#plbWeek .wk-b[data-kind='own'] svg").count(),
            page.locator("#plbWeek .wk-b[data-kind='own']").count(),
        )
        self.assertIn("registered", page.locator("#plbLegend > span").all_text_contents())
