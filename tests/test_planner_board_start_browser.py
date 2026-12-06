"""The planner board's first screen, its Build gate, the no-section fold and the source select.

The owner's go-ahead on 2026-12-06 ("Yes, build them") for the fixes drawn on the planner fix
mock-up (today against proposed):

1. Before a student is loaded the page is one task, the start panel: Student ID, Term, a filled
   Fetch, then three quiet steps. The band, the zones and the apply bar wait for a student; the
   load form (the page's only one) moves to the page header once a student loads.
2. Build stays off until Your plan holds a course for it to place, and the line beside it says
   why. A build that found no option never says "The options below match these courses and rules".
3. A course with no section this term folds away like the prerequisite-blocked ones.
4. "Courses from" draws the app's chevron, not the browser's arrow.

The page name and the 12 px body text are the owner's to decide and are not touched here. The same
synthetic student and fakes as the other board tests (tests/planner_board_support.py).
"""

from __future__ import annotations

from tests.planner_board_support import (
    FIVE,
    OVERFLOWS,
    SECTIONS_CATALOG,
    STUDENT_ID,
    BuildFake,
    Fake,
    PlannerBoardCase,
    _rec,
    board_fake,
    catalog_plus,
    expect,
)
from tests.test_planner_board_guards_browser import CONTRAST, FALSE_AFFORDANCES

START = {
    "en": {
        "title": "Load a student",
        "lead": "Type the student's university ID and press Fetch. Their registered courses come with them.",
        "labels": ["Student ID", "Term"],
        "steps": ["Rules", "Courses", "Options"],
        "safe": "Nothing is saved and no seat is held until you apply.",
    },
    "ar": {
        "title": "تحميل طالب",
        "lead": "أدخل رقم الطالب الجامعي ثم اضغط جلب. تُحمَّل معه مقرراته المسجّلة.",
        "labels": ["رقم الطالب", "الفصل"],
        "steps": ["القواعد", "المقررات", "الخيارات"],
        "safe": "لا يُحفظ شيء ولا يُحجز أي مقعد حتى تضغط تطبيق.",
    },
}
WHY = {
    "en": "Move at least one course into Your plan to build options.",
    "ar": "انقل مقررًا واحدًا على الأقل إلى خطتك لبناء الخيارات.",
}
MATCH = "The options below match these courses and rules"
WAITING = (
    "#plbStudent",
    "#plbCurTT",
    "#plbZoneRules",
    "#plbZoneCourses",
    "#plbZoneOptions",
    "#plbActs",
)

# The visible filled (primary) buttons, by id.
FILLED = """() => [...document.querySelectorAll('.btn-primary')]
  .filter((b) => b.getClientRects().length).map((b) => b.id)"""

# A recommended course the registrar offers no section of this term (the sections catalogue of the
# fixtures has none for it).
NO_SECTION = _rec("AI360", "Reinforcement Learning", "Eligible")


def _wait_until(page, predicate) -> None:
    for _ in range(250):
        if predicate():
            return
        page.wait_for_timeout(20)
    raise AssertionError("timed out")


def with_no_section_course(fake):
    """The fake's student, with one more eligible recommendation that has no section this term."""
    base = fake.context_answer

    def answer(body):
        status, payload = base(body)
        return status, {**payload, "recommendations": [*payload["recommendations"], NO_SECTION]}

    fake.context_answer = answer
    return fake


class PlannerBoardStartPanelTests(PlannerBoardCase):
    # ── 1. The start panel ─────────────────────────────────────────────────────────────────────
    def test_before_a_student_loads_the_page_is_the_start_panel_alone(self) -> None:
        for language in ("en", "ar"):
            with self.subTest(language=language):
                words = START[language]
                page = self._open(Fake(), language=language, load=False)
                expect(page.locator("#plbStart")).to_be_visible()
                self.assertEqual(self._text(page, "#plbStartTitle"), words["title"])
                self.assertEqual(self._text(page, "#plbStart .plb-start-p"), words["lead"])
                self.assertEqual(self._text(page, "#plbStart .plb-start-safe"), words["safe"])
                # The page's one load form is in the panel; the header holds nothing yet.
                self.assertEqual(page.locator("#plbStart #plbLoad").count(), 1)
                self.assertEqual(page.locator(".page-header-right *").count(), 0)
                labels = page.eval_on_selector_all(
                    "#plbStart .plb-cap > span, #plbStart .plb-start-l",
                    "ls => ls.filter((l) => l.getClientRects().length).map((l) => l.textContent.trim())",
                )
                self.assertEqual(labels, words["labels"])
                expect(page.locator("#plbStudentId")).to_be_focused()
                # Fetch is the one filled button; the board waits for a student.
                self.assertEqual(page.evaluate(FILLED), ["plbFetch"])
                for waiting in WAITING:
                    expect(page.locator(waiting)).to_be_hidden()
                steps = page.eval_on_selector_all(
                    "#plbSteps .plb-step-h",
                    "hs => hs.map((h) => h.textContent.replace(/\\s+/g, ' ').trim())",
                )
                self.assertEqual(
                    steps,
                    [
                        f"{n} {name}"
                        for n, name in zip(("01", "02", "03"), words["steps"], strict=True)
                    ],
                )
                self.assertEqual(page.locator("#plbSteps .plb-step-p").count(), 3)
                page.context.close()

    def test_the_fields_stand_in_one_row_and_the_steps_side_by_side(self) -> None:
        page = self._open(Fake(), load=False)
        boxes = [
            page.locator(s).bounding_box() for s in ("#plbStudentId", "#plbTermBtn", "#plbFetch")
        ]
        bottoms = [round(b["y"] + b["height"]) for b in boxes]
        self.assertEqual(len(set(bottoms)), 1, bottoms)
        self.assertLess(boxes[0]["x"], boxes[1]["x"])
        self.assertLess(boxes[1]["x"], boxes[2]["x"])
        for box in boxes:
            self.assertGreaterEqual(
                box["height"], 37.9
            )  # the panel's controls are full size, not 32 px
        tops = page.eval_on_selector_all(
            "#plbSteps .plb-step", "s => s.map((x) => Math.round(x.getBoundingClientRect().top))"
        )
        self.assertEqual(len(set(tops)), 1, tops)
        self.assertEqual(page.evaluate(OVERFLOWS), [])

    def test_on_a_phone_the_id_has_its_own_row_and_every_control_is_44px(self) -> None:
        for language in ("en", "ar"):
            with self.subTest(language=language):
                page = self._open(Fake(), language=language, width=390, height=844, load=False)
                sid = page.locator("#plbStudentId").bounding_box()
                term = page.locator("#plbTermBtn").bounding_box()
                fetch = page.locator("#plbFetch").bounding_box()
                self.assertGreaterEqual(term["y"], sid["y"] + sid["height"] - 1)
                # The ID fills its row: as wide as the term and Fetch below it together.
                row = max(term["x"] + term["width"], fetch["x"] + fetch["width"])
                row -= min(term["x"], fetch["x"])
                self.assertAlmostEqual(sid["width"], row, delta=1)
                self.assertAlmostEqual(
                    term["y"] + term["height"], fetch["y"] + fetch["height"], delta=1
                )
                for box in (sid, term, fetch):
                    self.assertGreaterEqual(box["height"], 43.9)
                tops = page.eval_on_selector_all(
                    "#plbSteps .plb-step",
                    "s => s.map((x) => Math.round(x.getBoundingClientRect().top))",
                )
                self.assertEqual(len(set(tops)), 3, tops)  # one under another
                self.assertEqual(page.evaluate(OVERFLOWS), [])
                page.context.close()

    def test_a_load_moves_the_form_to_the_header_and_the_panel_goes(self) -> None:
        page = self._open(Fake(), load=False)
        self._fetch(page, STUDENT_ID)
        expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
        expect(page.locator("#plbStudent")).to_contain_text("Sample Student")
        self.assertEqual(page.locator("#plbStart, #plbSteps").count(), 0)
        self.assertEqual(page.locator(".page-header-right > #plbLoad").count(), 1)
        self.assertEqual(page.input_value("#plbStudentId"), STUDENT_ID)
        classes = page.evaluate(
            "() => ['plbFetch', 'plbTermBtn'].map((id) => [...document.getElementById(id).classList].sort())"
        )
        self.assertEqual(
            classes,
            [["btn", "btn-neutral", "btn-sm"], ["btn", "btn-neutral", "btn-sm", "plb-termbtn"]],
        )
        for control in ("#plbStudentId", "#plbTermBtn", "#plbFetch"):
            box = page.locator(control).evaluate(
                "n => (n.closest('.plb-cap') || n).getBoundingClientRect().height"
            )
            self.assertAlmostEqual(box, 32, delta=0.5, msg=control)
        expect(page.locator(".page-header-right .plb-start-l")).to_be_hidden()
        for waiting in WAITING[:1] + WAITING[2:]:
            expect(page.locator(waiting)).to_be_visible()
        # Build is the one filled button now.
        self.assertEqual(page.evaluate(FILLED), ["plbBuild"])
        # A second student loads from the header, and nothing moves again.
        self._fetch(page, "4500001")
        expect(page.locator("#plbContext")).to_have_text("4500001 · 1448/1")
        self.assertEqual(page.locator(".page-header-right > #plbLoad").count(), 1)

    def test_a_failed_first_load_keeps_the_start_panel(self) -> None:
        fake = Fake()
        fake.context_answer = lambda body: (404, {"error": {"code": "STUDENT_NOT_FOUND"}})
        page = self._open(fake, load=False)
        self._fetch(page, "4999999")
        expect(page.locator("#plbStatus")).to_have_text("No student found with that ID.")
        expect(page.locator("#plbStart #plbLoad")).to_be_visible()
        self.assertEqual(page.get_attribute("#plbRoot", "data-loaded"), "false")
        expect(page.locator("#plbZoneCourses")).to_be_hidden()
        self.assertEqual(page.evaluate(FILLED), ["plbFetch"])

    def test_the_keyboard_stays_in_the_field_when_the_form_moves(self) -> None:
        # Enter in the Student ID field loads the student: the field keeps the keyboard, now in the
        # header. (Fetch keeping it is test_planner_board_gaps_browser's keyboard test.)
        page = self._open(Fake(), load=False)
        page.fill("#plbStudentId", STUDENT_ID)
        page.press("#plbStudentId", "Enter")
        expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
        expect(page.locator(".page-header-right #plbStudentId")).to_be_focused()

    def test_the_start_panel_clears_the_contrast_and_cursor_audits(self) -> None:
        for language in ("en", "ar"):
            for width in (1440, 390):
                page = self._open(Fake(), language=language, width=width, load=False)
                for theme in ("light", "dark"):
                    with self.subTest(language=language, width=width, theme=theme):
                        page.evaluate(
                            f"document.documentElement.setAttribute('data-theme', '{theme}')"
                        )
                        low = [
                            f"{item['what']} {item['ratio']}:1"
                            for item in page.evaluate(CONTRAST)
                            if item["ratio"] < 4.5
                        ]
                        self.assertEqual(low, [])
                        self.assertEqual(page.evaluate(FALSE_AFFORDANCES), [])
                page.context.close()


class PlannerBoardBuildGateTests(PlannerBoardCase):
    # ── 2. Build needs a course to place ───────────────────────────────────────────────────────
    def test_build_waits_for_a_course_in_your_plan_and_says_why(self) -> None:
        for language in ("en", "ar"):
            with self.subTest(language=language):
                page = self._open(BuildFake(), language=language, plan=False)
                # Keep: the registered courses are kept as they are; nothing is planned yet.
                expect(page.locator("#plbBuild")).to_be_disabled()
                expect(page.locator("#plbBuildWhy")).to_be_visible()
                expect(page.locator("#plbBuildWhy")).to_have_text(WHY[language])
                self.assertEqual(page.get_attribute("#plbBuild", "aria-describedby"), "plbBuildWhy")
                # A status region, so the reason is announced when it appears.
                self.assertEqual(page.get_attribute("#plbBuildWhy", "role"), "status")
                # The first course moved in turns Build on (no build on screen redraws anything else).
                self._add(page, "STAT305")
                expect(page.locator("#plbBuild")).to_be_enabled()
                # Emptied, the region stays in the accessibility tree and takes no room.
                expect(page.locator("#plbBuildWhy")).to_be_empty()
                box = page.locator("#plbBuildWhy").bounding_box()
                self.assertIsNotNone(box)  # still rendered, so still in the tree
                self.assertLessEqual(box["width"] * box["height"], 1)
                self.assertIsNone(page.get_attribute("#plbBuild", "aria-describedby"))
                # The last one taken out turns it off again.
                self._remove(page, "STAT305")
                expect(page.locator("#plbBuild")).to_be_disabled()
                expect(page.locator("#plbBuildWhy")).to_have_text(WHY[language])
                page.context.close()

    def test_ignore_holds_the_registered_courses_as_planned_rows_and_can_build(self) -> None:
        fake = BuildFake()
        page = self._open(fake, plan=False)
        self._rules(page, mode="ignore")
        expect(page.locator("#plbPlanList .plb-prow[data-reg]")).to_have_count(3)
        expect(page.locator("#plbBuild")).to_be_enabled()
        expect(page.locator("#plbBuildWhy")).to_be_empty()
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("Rebuild options")
        self.assertEqual(
            [c["course_code"] for c in fake.build_bodies[-1]["shortlist"]],
            ["CS301", "CS322", "CS330"],
        )
        # Every row taken out: nothing left to place.
        self._registered_ignored(page)
        expect(page.locator("#plbBuild")).to_be_disabled()
        expect(page.locator("#plbBuildWhy")).to_have_text(WHY["en"])

    def test_an_emptied_plan_after_a_build_says_what_to_do_not_rebuild(self) -> None:
        page, _fake = self._built()
        expect(page.locator("#plbBuildState")).to_have_text(MATCH)
        page.click("#plbXRemAll")  # « in Keep starts from scratch: the plan is empty
        expect(page.locator("#plbBuild")).to_be_disabled()
        expect(page.locator("#plbBuildWhy")).to_have_text(WHY["en"])
        # No "rebuild" beside a button that cannot: the options stay, out of date.
        expect(page.locator("#plbBuildState")).to_have_text("")
        expect(page.locator("#plbActs")).to_have_attribute("data-stale", "changed")
        # A course back: Rebuild is on, and the line says the options are out of date.
        self._plan_recommended(page)
        expect(page.locator("#plbBuild")).to_be_enabled()
        expect(page.locator("#plbBuildWhy")).to_be_empty()
        expect(page.locator("#plbBuildState")).to_have_text("Options are out of date — rebuild")

    def test_a_build_that_found_no_option_claims_no_match(self) -> None:
        fake = board_fake([])
        page = self._open(fake)
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("Rebuild options")
        expect(page.locator("#plbBuildNote")).to_contain_text("No option could be built")
        expect(page.locator("#plbBuildState")).to_have_text("")
        expect(page.locator("#plbBuild")).to_be_enabled()
        # The same plan with options found does say they match.
        fake.build_answer = lambda body: (200, FIVE)
        page.click("#plbBuild")
        expect(page.locator("#plbBuildState")).to_have_text(MATCH)

    def test_after_a_save_that_empties_the_plan_the_keyboard_goes_to_the_course_search(
        self,
    ) -> None:
        page, _fake = self._built()
        page.click("#plbReview")
        page.click("#plbApplyGo")
        expect(page.locator("#plbApplyDialog")).not_to_be_visible()
        expect(page.locator("#plbBuildLine")).to_contain_text("Saved")
        # Keep starts again from the registered courses: nothing planned, nothing to build.
        expect(page.locator("#plbBuild")).to_be_disabled()
        expect(page.locator("#plbFind")).to_be_focused()


class PlannerBoardNoSectionFoldTests(PlannerBoardCase):
    # ── 3. No section this term ─────────────────────────────────────────────────────────────────
    def test_a_course_with_no_section_this_term_folds_away_and_cannot_be_added(self) -> None:
        page = self._open(with_no_section_course(BuildFake()), source="recommended", plan=False)
        fold = page.locator("#plbFoldNoSec")
        expect(fold).to_have_text("1 can't be added · no section this term")
        expect(fold).to_have_attribute("aria-expanded", "false")
        expect(page.locator("#plbNoSec")).to_be_hidden()
        avail = page.eval_on_selector_all(
            "#plbAvailList > .plb-arow", "rows => rows.map((r) => r.dataset.code)"
        )
        self.assertEqual(avail, ["AI331", "AI342"])
        # The source still counts it: two to add, two blocked, one with no section.
        expect(page.locator("#plbSource option[value='recommended']")).to_have_text(
            "Recommended for this student (5)"
        )
        fold.click()
        expect(fold).to_have_attribute("aria-expanded", "true")
        expect(fold).to_be_focused()
        row = page.locator("#plbNoSec .plb-arow[data-code='AI360']")
        self.assertEqual(
            self._text(page, "#plbNoSec .plb-arow[data-code='AI360'] .plb-sc"),
            "No section this term · 3 cr",
        )
        expect(row).to_contain_text("Reinforcement Learning")
        self.assertEqual(row.locator("input, button").count(), 0)  # words only
        # Neither » (every course shown) nor a double-click moves it.
        page.dblclick("#plbNoSec .plb-arow[data-code='AI360'] .plb-code")
        page.click("#plbXAddAll")
        self.assertEqual(self._rows(page, "new"), ["AI331", "AI342"])
        expect(page.locator("#plbFoldNoSec")).to_have_text(
            "1 can't be added · no section this term"
        )

    def test_the_search_narrows_the_fold_too(self) -> None:
        page = self._open(with_no_section_course(Fake()), source="recommended", plan=False)
        expect(page.locator("#plbFoldNoSec")).to_be_visible()
        page.fill("#plbFind", "reinforcement")
        expect(page.locator("#plbFoldNoSec")).to_have_text(
            "1 can't be added · no section this term"
        )
        page.fill("#plbFind", "AI331")
        expect(page.locator("#plbFoldNoSec")).to_have_count(0)
        expect(page.locator("#plbAvailList > .plb-arow[data-code='AI331']")).to_be_visible()

    def test_nothing_is_folded_for_want_of_a_section_until_the_sections_are_in(self) -> None:
        fake = with_no_section_course(Fake())
        fake.hold_catalog = 1
        page = self._open(fake, source="recommended", plan=False)
        expect(page.locator("#plbAvailList > .plb-arow[data-code='AI360']")).to_be_visible()
        self.assertEqual(page.locator("#plbFoldNoSec").count(), 0)
        _wait_until(page, lambda: fake.pending_catalog)
        fake.pending_catalog.pop().fulfill(json=SECTIONS_CATALOG)
        expect(page.locator("#plbFoldNoSec")).to_be_visible()
        expect(page.locator("#plbAvailList > .plb-arow[data-code='AI360']")).to_have_count(0)

    def test_a_course_the_sections_were_not_asked_for_is_never_called_sectionless(self) -> None:
        # Ignore makes the registered courses rows and asks for their sections again. Until that
        # answer lands, a registered course taken out of the plan is one the section list does not
        # speak for: it stays in the list, addable, and says nothing about sections.
        fake = Fake()
        page = self._open(fake, plan=False)
        fake.hold_catalog = 1
        self._rules(page, mode="ignore")
        _wait_until(page, lambda: fake.pending_catalog)
        self._remove(page, "CS330")
        row = "#plbAvailList > .plb-arow[data-code='CS330']"
        expect(page.locator(row)).to_be_visible()
        self.assertNotIn("section", self._text(page, f"{row} .plb-meta"))
        expect(page.locator("#plbFoldNoSec")).to_have_count(0)
        expect(page.locator(f"{row} input[data-act='tick']")).to_be_focused()
        # The answer lists the section CS330 is held in (the server adds what the student holds).
        held = fake.held_sections(fake.catalog_bodies[-1])
        sections = [*SECTIONS_CATALOG["sections"], *held]
        fake.pending_catalog.pop().fulfill(json={**SECTIONS_CATALOG, "sections": sections})
        expect(page.locator(f"{row} .plb-meta")).to_contain_text("1 section")
        expect(page.locator("#plbFoldNoSec")).to_have_count(0)

    def test_a_tick_on_a_course_that_folds_away_goes_with_it(self) -> None:
        # Ticked before the section list arrived, then folded for want of a section: when a later
        # list gives it a section it comes back unticked (no hidden tick rode along).
        fake = with_no_section_course(Fake())
        fake.hold_catalog = 1
        page = self._open(fake, source="recommended", plan=False)
        tick = "#plbAvailList > .plb-arow[data-code='AI360'] input[data-act='tick']"
        page.check(tick)
        expect(page.locator("#plbAvailTicked")).to_have_text("1 ticked · 3 cr")
        _wait_until(page, lambda: fake.pending_catalog)
        fake.pending_catalog.pop().fulfill(json=SECTIONS_CATALOG)
        expect(page.locator("#plbFoldNoSec")).to_be_visible()
        expect(page.locator("#plbAvailTicked")).to_have_text("0 ticked · 0 cr")
        # Another rule asks again, and this time the registrar lists a section of it.
        fake.catalog_payload = catalog_plus("AI360")
        self._rules(page, prog=False)
        expect(page.locator(tick)).to_be_visible()
        expect(page.locator(tick)).not_to_be_checked()
        expect(page.locator("#plbAvailTicked")).to_have_text("0 ticked · 0 cr")

    def test_the_fold_in_arabic(self) -> None:
        page = self._open(
            with_no_section_course(Fake()), language="ar", source="recommended", plan=False
        )
        expect(page.locator("#plbFoldNoSec")).to_have_text("1 لا يمكن إضافتها · لا شُعب هذا الفصل")
        page.click("#plbFoldNoSec")
        self.assertEqual(
            self._text(page, "#plbNoSec .plb-arow[data-code='AI360'] .plb-sc"),
            "لا شُعب هذا الفصل · 3 ساعات",
        )


class PlannerBoardSourceSelectTests(PlannerBoardCase):
    # ── 4. "Courses from" draws the app's chevron ──────────────────────────────────────────────
    READ = """() => { const s = getComputedStyle(document.getElementById('plbSource'));
      return {appearance: s.appearance, image: s.backgroundImage, x: s.backgroundPositionX,
              start: s.paddingInlineStart, end: s.paddingInlineEnd, left: s.paddingLeft, right: s.paddingRight}; }"""

    def test_the_select_draws_the_design_system_chevron_at_the_inline_end(self) -> None:
        seen = {}
        for language in ("en", "ar"):
            with self.subTest(language=language):
                page = self._open(Fake(), language=language, plan=False)
                for theme in ("light", "dark"):
                    page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
                    got = page.evaluate(self.READ)
                    self.assertEqual(got["appearance"], "none")
                    self.assertIn("data:image/svg+xml", got["image"])
                    seen[(language, theme)] = got["image"]
                    # The arrow's side (Chrome computes "right 12px" as a calc): the right in
                    # English, the left in Arabic; the text keeps clear of it.
                    if language == "en":
                        self.assertEqual(
                            (got["x"], got["right"], got["left"]),
                            ("calc(100% - 12px)", "34px", "10px"),
                        )
                    else:
                        self.assertEqual(
                            (got["x"], got["left"], got["right"]), ("12px", "34px", "10px")
                        )
                page.context.close()
        # The grey follows the theme (--t3 in each).
        self.assertIn("5c5c7a", seen[("en", "light")])
        self.assertIn("a0a4b8", seen[("en", "dark")])
        self.assertEqual(seen[("en", "light")], seen[("ar", "light")])

    def test_the_option_list_reads_in_both_themes(self) -> None:
        # The browser's arrow is gone, so the open list takes the card and ink colours of the theme.
        ratio = """() => {
          const cv = document.createElement('canvas'); cv.width = cv.height = 1;
          const cx = cv.getContext('2d', { willReadFrequently: true });
          const rgb = (v) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = v; cx.fillRect(0, 0, 1, 1);
            return [...cx.getImageData(0, 0, 1, 1).data].slice(0, 3); };
          const lum = (c) => c.map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; })
            .reduce((s, x, i) => s + x * [0.2126, 0.7152, 0.0722][i], 0);
          const o = getComputedStyle(document.querySelector('#plbSource option'));
          const a = lum(rgb(o.color)), b = lum(rgb(o.backgroundColor));
          return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        }"""
        page = self._open(Fake(), plan=False)
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
                self.assertGreaterEqual(page.evaluate(ratio), 4.5)
