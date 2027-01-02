"""The planner board as a working screen (S5): a long list keeps to its place and shows its first
rows, the bar says who and which term, the page says whether the options still match, and every week
uses one colour per course.
"""

from __future__ import annotations

import copy

from tests.planner_board_support import (
    FIVE,
    OVERFLOWS,
    STUDENT_ID,
    STUDENT_PLAN,
    BuildFake,
    PlannerBoardCase,
    _plan_course,
    catalog_plus,
    expect,
)

MATCH = "The options match these courses and rules"
STALE = "The plan changed since this build. Rebuild to apply."


class PlannerBoardParityBrowserTests(PlannerBoardCase):
    start_on = "C1"

    def _long_list(self, extra: int):
        plan = copy.deepcopy(STUDENT_PLAN)
        plan["terms"][0]["courses"] += [
            _plan_course(f"EL{n:03d}", f"Elective {n}", "not_taken", True)
            for n in range(1, extra + 1)
        ]
        fake = BuildFake()
        fake.plan_payload = plan
        fake.catalog_payload = catalog_plus(*(f"EL{n:03d}" for n in range(1, extra + 1)))
        return fake

    # ── item 3: a long list keeps to its place; a long source shows its first rows and a button ─
    def test_a_long_list_scrolls_in_its_place_where_the_window_has_room_and_nowhere_else(
        self,
    ) -> None:
        for width, height, scrolls in ((1440, 900, True), (1280, 600, False), (820, 1000, False)):
            with self.subTest(width=width, height=height):
                page = self._open(self._long_list(30), width=width, height=height)
                page.select_option("#plbSource", "eligible")
                style, more, foot = page.evaluate(
                    "() => { const n = document.getElementById('plbAvailList');"
                    " return [getComputedStyle(n).overflowY, n.scrollHeight - n.clientHeight,"
                    " document.getElementById('plbXAdd').getBoundingClientRect().bottom]; }"
                )
                self.assertEqual(style, "auto" if scrolls else "visible")
                if scrolls:  # what is done with the rows stays in sight under them
                    self.assertGreater(more, 100)
                    self.assertLessEqual(foot, height)
                else:  # the page is the one scroller
                    self.assertLessEqual(more, 1)
                self.assertEqual(page.locator("#plbAvailList .plb-showall").count(), 0)
                page.context.close()

    def test_a_long_source_shows_a_show_all_button_with_the_count_and_it_works(self) -> None:
        for language, label in (("en", "Show all 52"), ("ar", "عرض الكل 52")):
            with self.subTest(language=language):
                page = self._open(self._long_list(50), language=language)
                page.select_option("#plbSource", "eligible")
                self.assertEqual(page.locator("#plbAvailList .plb-arow").count(), 40)
                expect(page.locator("#plbAvailList .plb-showall")).to_have_text(label)
                self.assertEqual(page.evaluate(OVERFLOWS), [])
                page.focus("#plbAvailList .plb-showall")
                page.keyboard.press("Enter")
                self.assertEqual(page.locator("#plbAvailList .plb-arow").count(), 52)
                # the keyboard lands on the first revealed row (the 41st), not in Find
                expect(
                    page.locator("#plbAvailList .plb-arow").nth(40).locator('[data-act="tick"]')
                ).to_be_focused()
                self.assertEqual(page.locator("#plbAvailList .plb-showall").count(), 0)
                page.context.close()

    # ── item 9: who, and which term ────────────────────────────────────────────────────────
    def test_the_title_is_the_student_and_the_number_stands_once(self) -> None:
        page = self._open(BuildFake())
        self.assertEqual(self._text(page, "main h1"), "Sample Student")
        self.assertEqual(self._text(page, "#plbTermBtn"), "Term 1, 1448")
        # The number is in the field it was typed in; a second one, with the term, is for a screen
        # reader only.
        self.assertEqual(page.input_value("#plbStudentId"), STUDENT_ID)
        box = page.locator("#plbContext").bounding_box()
        self.assertLessEqual(box["width"], 2)
        shown = page.evaluate("document.querySelector('.page-header').innerText")
        self.assertEqual(shown.replace("\u00a0", " ").count(STUDENT_ID), 1)  # the hidden one's

    def test_the_term_button_follows_the_term_that_was_loaded(self) -> None:
        for language, before, after in (
            ("en", "Term 1, 1448", "Term 2, 1447"),
            ("ar", "الفصل 1، 1448", "الفصل 2، 1447"),
        ):
            with self.subTest(language=language):
                fake = BuildFake()
                base = fake.context_answer

                def echo(body, base=base):
                    status, payload = base(body)
                    return status, {
                        **payload,
                        "year": body["academic_year"],
                        "term": body["term"],
                    }

                fake.context_answer = echo
                page = self._open(fake, language=language)
                self.assertEqual(self._text(page, "#plbTermBtn"), before)
                page.click("#plbTermBtn")
                page.fill("#plbYear", "1447")
                page.select_option("#plbTerm", "2")
                page.click("#plbTermPop button[type='submit']")
                expect(page.locator("#plbContext")).to_have_text(f"{STUDENT_ID} · 1447/2")
                self.assertEqual(self._text(page, "#plbTermBtn"), after)
                expect(page.locator("#plbTermPop")).to_be_hidden()
                page.context.close()

    # ── item 11: do the options still match? ───────────────────────────────────────────────
    def test_the_page_says_whether_the_options_still_match(self) -> None:
        # That they match is what one expects: a screen reader hears it, the page shows no line.
        # That they no longer do stands over the week until the next build.
        for language, match, stale in (
            ("en", MATCH, STALE),
            (
                "ar",
                "الخيارات تطابق هذه المقررات والقواعد",
                "تغيّرت الخطة منذ هذا البناء. أعد البناء قبل التطبيق.",
            ),
        ):
            with self.subTest(language=language):
                page = self._open(BuildFake(), language=language)
                state, line = page.locator("#plbBuildState"), page.locator("#plbBuildLine")
                expect(state).to_have_text("")  # before any build: nothing said
                expect(line).to_have_text("")
                page.click("#plbBuild")
                expect(state).to_have_text(match)
                self.assertLessEqual(state.bounding_box()["width"], 2)
                self._rules(page, full=True)
                expect(line).to_have_text(stale)
                expect(line).to_be_visible()
                self.assertGreater(line.bounding_box()["width"], 200)
                expect(state).to_have_text("")
                page.click("#plbBuild")
                expect(state).to_have_text(match)
                expect(line).to_have_text("")
                page.context.close()

    # ── S6 item F: what is said stands in live regions that are always there ─────────────
    LIVE = """() => Object.fromEntries(['plbBuildState', 'plbBuildLine'].map((id) => { const n = document.getElementById(id); const cs = getComputedStyle(n);
      return [id, { hidden: n.hidden, display: cs.display, visibility: cs.visibility, live: n.getAttribute('aria-live'),
        text: n.textContent, same: n.dataset.probe === '1', box: Math.round(n.getBoundingClientRect().height) }]; }))"""

    def test_both_regions_stay_in_the_accessibility_tree_and_only_their_words_change(
        self,
    ) -> None:
        fake = BuildFake()
        fake.hold_build = 1
        page = self._open(fake)
        page.evaluate(
            "for (const id of ['plbBuildState', 'plbBuildLine']) document.getElementById(id).dataset.probe = '1'"
        )

        def held() -> None:
            for _ in range(250):
                if fake.pending_build:
                    return
                page.wait_for_timeout(20)
            raise AssertionError("the build was not asked")

        def look(state, line):
            expect(page.locator("#plbBuildState")).to_have_text(state)
            expect(page.locator("#plbBuildLine")).to_contain_text(line)
            both = page.evaluate(self.LIVE)
            for now in both.values():
                # Never hidden: there for a screen reader before its words change, so they are said.
                self.assertFalse(now["hidden"], now)
                self.assertNotEqual(now["display"], "none", now)
                self.assertEqual(now["visibility"], "visible", now)
                self.assertEqual(now["live"], "polite", now)
                self.assertTrue(now["same"], "the region was replaced, not its words")
            return both["plbBuildLine"]

        before = look("", "")  # no build: nothing said, and no room taken
        self.assertLessEqual(before["box"], 1)
        page.click("#plbBuild")
        held()
        look("", "Building options")  # nothing claimed yet
        fake.pending_build.pop().fulfill(json=FIVE)
        look(MATCH, "")
        self._rules(page, full=True)
        stale = look("", STALE)
        self.assertGreater(stale["box"], 1)
        # A rebuild: the out-of-date claim goes while it runs, and the new words come back.
        fake.hold_build = 1
        page.click("#plbBuild")
        held()
        look("", "Building options")
        self.assertNotIn(STALE, self._text(page, "#plbBuildLine"))
        fake.pending_build.pop().fulfill(json=FIVE)
        look(MATCH, "")

    # ── item F: one week style, one colour per course, registered ones locked ──────────────
    def test_every_week_draws_registered_courses_in_their_own_colour(self) -> None:
        page, _fake = self._built()
        # Beside what the option adds, a class that stays carries a lock.
        blocks = page.evaluate(
            "() => [...document.querySelectorAll('#plbWeek .wk-b[data-kind=\"own\"]')]"
            ".map(b => [b.dataset.code, b.dataset.hue || '',"
            " !!b.querySelector('.wk-b1 > .wk-cd + svg'),"
            " b.querySelector('.wk-sc')?.textContent || ''])"
        )
        self.assertEqual(len(blocks), 6)
        sections = {"CS301": "M1", "CS322": "M2", "CS330": "M3"}
        for code, hue, lock, section in blocks:
            self.assertTrue(hue, "a registered block has a course colour")
            self.assertTrue(lock, "a registered block carries the lock")
            self.assertEqual(section, sections[code])
        # the same colour for the same course in the rows of the plan
        mine = page.evaluate(
            "() => Object.fromEntries([...document.querySelectorAll('#plbPlanList .plb-prow--kept')].map(r => [r.dataset.code, r.querySelector('.wk-sw').dataset.hue]))"
        )
        drawn = (
            "() => Object.fromEntries([...document.querySelectorAll('#plbWeek .wk-b')]"
            ".map(b => [b.dataset.code, b.dataset.hue]))"
        )
        theirs = page.evaluate(drawn)
        self.assertEqual(mine, {code: theirs[code] for code in mine})
        # the coloured edge of a registered class is the course's own colour
        edges = page.evaluate(
            """() => [...document.querySelectorAll('#plbWeek .wk-b[data-kind="own"]')].map(b => {
              const probe = document.body.appendChild(document.createElement('i'));
              probe.style.color = `var(--c${b.dataset.hue})`;
              const token = getComputedStyle(probe).color;
              probe.remove();
              const s = getComputedStyle(b);
              return [s.borderInlineStartColor, token, s.borderTopStyle];
            })"""
        )
        self.assertEqual(len(edges), 6)
        for edge, token, top in edges:
            self.assertEqual(edge, token)
            self.assertEqual(top, "solid")  # a class of the student is not dashed
        # Their own week: the same classes and colours, and no sign, for there is nothing else there.
        page.click("#plbTabRegistered")
        self.assertEqual(page.evaluate(drawn), mine)
        self.assertEqual(page.locator("#plbWeek .wk-b").count(), 6)
        self.assertEqual(page.locator("#plbWeek .wk-b1 svg").count(), 0)

    def test_a_registered_course_keeps_one_colour_across_tabs(self) -> None:
        page, _fake = self._built()
        page.click("#plbTabRegistered")
        before = page.evaluate(
            "() => document.querySelector('#plbWeek .wk-b[data-code=\"CS301\"]').dataset.hue"
        )
        self._pick(page, "C1")
        after = page.evaluate(
            "() => document.querySelector('#plbWeek .wk-b[data-code=\"CS301\"]').dataset.hue"
        )
        self.assertEqual(before, after)

    def test_the_student_id_is_still_the_context_for_screen_readers(self) -> None:
        page = self._open(BuildFake())
        self.assertEqual(self._text(page, "#plbContext"), f"{STUDENT_ID} · 1448/1")
