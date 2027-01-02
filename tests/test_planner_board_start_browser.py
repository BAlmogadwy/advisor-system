"""The planner board's first screen, its Build gate, the no-section fold and the source select.

1. Before a student is loaded the page is one task: an ID, typed in the bar where the page's one
   load form always stands, and one line that says so. The columns wait for a student.
2. Build stays off until the plan holds a course for it to place, and the line beside the timetables
   says why. A build that found no option never says "The options match these courses and rules".
3. A course with no section this term folds away like the prerequisite-blocked ones.
4. The select of the source draws the app's chevron, not the browser's arrow.

The same synthetic student and fakes as the other board tests (tests/planner_board_support.py).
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
        "name": "Plan next term",
        "ask": "Enter a student ID",
        "field": "ID",
        "term": "Term 1, 1448",
        "build": "Build options",
        "off": "This page needs JavaScript.",
        "loading": "Loading student…",
    },
    "ar": {
        "name": "خطة الفصل القادم",
        "ask": "أدخل رقم الطالب",
        "field": "الرقم",
        "term": "الفصل 1، 1448",
        "build": "ابنِ الخيارات",
        "off": "تحتاج هذه الصفحة إلى تفعيل JavaScript.",
        "loading": "جارٍ تحميل بيانات الطالب…",
    },
}
WHY = {
    "en": "Add a course to the plan to build options.",
    "ar": "أضف مقررًا إلى الخطة لبناء الخيارات.",
}
MATCH = "The options match these courses and rules"
STALE = "The plan changed since this build. Rebuild to apply."
WAITING = ("#plbZoneCourses", "#plbZoneOptions", "#plbGlance")

# What the page shows while it has no student: the controls in sight that say nothing (an empty
# frame), the lines of the title, and where the field, the term and Build stand.
FRAME = """() => {
  const seen = (n) => n.checkVisibility({visibilityProperty: true}) && n.getBoundingClientRect().height > 2;
  const box = (id) => { const n = document.getElementById(id); const r = (n.closest('.fb-search') || n).getBoundingClientRect();
    return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, mid: (r.top + r.bottom) / 2}; };
  const name = document.createRange(); name.selectNodeContents(document.querySelector('.page-header h1'));
  const pieces = [...name.getClientRects()].sort((a, b) => a.top - b.top);
  return {
    empty: [...document.querySelectorAll('.page-header :is(button, summary, a), main :is(button, summary, a)')].filter(seen)
      .filter((n) => !n.textContent.trim() && !n.getAttribute('aria-label') && !n.title).map((n) => n.id || n.className),
    titleLines: pieces.filter((r, i) => !i || r.top > pieces[i - 1].top + pieces[i - 1].height / 2).length,
    lines: [...document.querySelectorAll('#plbRoot p')].filter(seen).map((n) => n.textContent.trim()),
    field: box('plbStudentId'), term: box('plbTermBtn'), build: box('plbBuild'),
    height: innerHeight, width: innerWidth,
  };
}"""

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


class PlannerBoardStartTests(PlannerBoardCase):
    # ── 1. Before a student is loaded ──────────────────────────────────────────────────────────
    def test_before_a_student_loads_the_page_asks_for_an_id_and_nothing_else(self) -> None:
        for language in ("en", "ar"):
            with self.subTest(language=language):
                words = START[language]
                page = self._open(Fake(), language=language, load=False)
                self.assertEqual(self._text(page, "h1"), words["name"])
                expect(page.locator("#plbStart")).to_be_visible()
                self.assertEqual(self._text(page, "#plbAsk"), words["ask"])
                # The page's one load form is in the bar, and the keyboard is in its field.
                self.assertEqual(page.locator("form#plbLoad").count(), 1)
                self.assertEqual(page.locator(".page-header #plbLoad").count(), 1)
                self.assertEqual(self._text(page, "label[for='plbStudentId']"), words["field"])
                expect(page.locator("#plbStudentId")).to_be_focused()
                # Nothing can be built yet, and nothing else is on the page. Build says what it
                # waits for, and the rules come with the student they are for.
                expect(page.locator("#plbBuild")).to_be_visible()
                expect(page.locator("#plbBuild")).to_be_disabled()
                self.assertEqual(page.get_attribute("#plbBuild", "aria-describedby"), "plbAsk")
                expect(page.locator("#plbRulesBox")).to_be_hidden()
                for waiting in WAITING:
                    expect(page.locator(waiting)).to_be_hidden()
                self.assertEqual(page.evaluate(OVERFLOWS), [])
                page.context.close()

    def _frame(self, language: str, width: int, **kwargs) -> dict:
        """The page with no student on it: no empty frame, the title on one line, the number and
        the term beside each other, Build at the foot of a phone and in the bar of a computer."""
        phone = width < 768
        page = self._open(
            Fake(),
            language=language,
            width=width,
            height=844 if phone else 900,
            load=False,
            **kwargs,
        )
        frame = page.evaluate(FRAME)
        where = (language, width, kwargs)
        self.assertEqual(frame["empty"], [], where)
        self.assertEqual(frame["titleLines"], 1, where)
        self.assertAlmostEqual(frame["field"]["mid"], frame["term"]["mid"], delta=1, msg=where)
        self.assertEqual(self._text(page, "#plbBuild"), START[language]["build"], where)
        expect(page.locator("#plbBuild")).to_be_disabled()
        if phone:
            self.assertGreater(frame["build"]["top"], frame["height"] - 64, where)
            self.assertLessEqual(frame["build"]["bottom"], frame["height"], where)
        else:
            self.assertAlmostEqual(frame["build"]["mid"], frame["term"]["mid"], delta=1, msg=where)
        self.assertEqual(page.evaluate(OVERFLOWS), [], where)
        frame["page"] = page
        return frame

    def test_the_page_stands_in_order_before_its_script_and_without_scripts(self) -> None:
        for language in ("en", "ar"):
            words = START[language]
            for width in (1440, 390):
                for script, lines in (
                    ("on", [words["ask"]]),
                    ("late", []),
                    ("off", [words["off"]]),
                ):
                    with self.subTest(language=language, width=width, script=script):
                        frame = self._frame(language, width, script=script)
                        # One line says what to do, or what the page lacks; none that is not true yet.
                        self.assertEqual(frame["lines"], lines)
                        self.assertEqual(self._text(frame["page"], "#plbTermBtn"), words["term"])
                        frame["page"].context.close()

    def test_a_link_to_a_student_says_loading_and_never_asks_for_an_id(self) -> None:
        for language in ("en", "ar"):
            for width in (1440, 390):
                with self.subTest(language=language, width=width):
                    link = f"/planner/?student={STUDENT_ID}&year=1447&term=2"
                    # Before the script has read the link, the term of the page's own start is not
                    # this link's: its place is kept, without a word and without a frame.
                    late = self._frame(language, width, script="late", address=link)
                    self.assertEqual(late["lines"], [])
                    self.assertFalse(late["page"].locator("#plbTermBtn").is_visible())
                    self.assertGreater(late["term"]["right"] - late["term"]["left"], 100)
                    late["page"].context.close()
                    fake = Fake()
                    fake.hold_ids = {STUDENT_ID}
                    page = self._open(
                        fake, language=language, width=width, height=844, load=False, address=link
                    )
                    self.assertEqual(page.evaluate(FRAME)["lines"], [START[language]["loading"]])
                    self.assertIn("1447", self._text(page, "#plbTermBtn"))
                    page.context.close()

    def test_on_a_phone_every_control_of_the_bar_is_44px(self) -> None:
        for language in ("en", "ar"):
            with self.subTest(language=language):
                page = self._open(Fake(), language=language, width=390, height=844, load=False)
                # The rules wait for a student, here as on a wide screen.
                for control in ("#plbStudentId", "#plbFetch", "#plbTermBtn", "#plbBuild"):
                    height = page.locator(control).evaluate(
                        "n => (n.closest('.fb-search') || n).getBoundingClientRect().height"
                    )
                    self.assertGreaterEqual(height, 43.9, control)
                self.assertGreaterEqual(page.locator("#plbFetch").bounding_box()["width"], 43.9)
                self.assertEqual(page.evaluate(OVERFLOWS), [])
                page.context.close()

    def test_a_load_says_who_it_is_and_brings_the_columns(self) -> None:
        page = self._open(Fake(), load=False)
        before = page.locator("#plbStudentId").bounding_box()
        self._fetch(page, STUDENT_ID)
        expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
        expect(page.locator("#plbWho")).to_have_text("Sample Student")
        expect(page.locator("#plbStart")).to_be_hidden()
        for waiting in WAITING:
            expect(page.locator(waiting)).to_be_visible()
        # The form stays where it is, with the ID in it, for the next student.
        self.assertEqual(page.locator("#plbStudentId").bounding_box(), before)
        self.assertEqual(page.input_value("#plbStudentId"), STUDENT_ID)
        # Build is the one filled button.
        self.assertEqual(page.evaluate(FILLED), ["plbBuild"])
        self._fetch(page, "4500001")
        expect(page.locator("#plbContext")).to_have_text("4500001 · 1448/1")
        self.assertEqual(page.locator("#plbStudentId").bounding_box(), before)

    def test_a_failed_first_load_keeps_the_start(self) -> None:
        fake = Fake()
        fake.context_answer = lambda body: (404, {"error": {"code": "STUDENT_NOT_FOUND"}})
        page = self._open(fake, load=False)
        self._fetch(page, "4999999")
        expect(page.locator("#plbStatus")).to_have_text("No student found with that ID.")
        expect(page.locator("#plbStart")).to_be_visible()
        expect(page.locator("#plbAsk")).to_be_visible()
        self.assertEqual(page.get_attribute("#plbRoot", "data-loaded"), "false")
        for waiting in WAITING:
            expect(page.locator(waiting)).to_be_hidden()
        self.assertEqual(self._text(page, "#plbWho"), "Plan next term")

    def test_the_keyboard_stays_in_the_field_after_a_load(self) -> None:
        # Enter in the ID field loads the student: the next ID can be typed at once. (The button
        # keeping the keyboard is test_planner_board_gaps_browser's keyboard test.)
        page = self._open(Fake(), load=False)
        page.fill("#plbStudentId", STUDENT_ID)
        page.press("#plbStudentId", "Enter")
        expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
        expect(page.locator("#plbStudentId")).to_be_focused()

    def test_the_start_clears_the_contrast_and_cursor_audits(self) -> None:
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
        expect(page.locator("#plbBuildLine")).to_have_text("")
        expect(page.locator("#plbActs")).to_have_attribute("data-stale", "changed")
        # A course back: Rebuild is on, and the line says the options are out of date.
        self._plan_recommended(page)
        expect(page.locator("#plbBuild")).to_be_enabled()
        expect(page.locator("#plbBuildWhy")).to_be_empty()
        expect(page.locator("#plbBuildState")).to_have_text("")
        expect(page.locator("#plbBuildLine")).to_have_text(STALE)
        expect(page.locator("#plbBuildLine")).to_be_visible()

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
        expect(fold).to_have_text("No section this term 1")
        expect(fold).to_have_attribute("aria-expanded", "false")
        expect(page.locator("#plbNoSec")).to_be_hidden()
        avail = page.eval_on_selector_all(
            "#plbAvailList > .plb-arow", "rows => rows.map((r) => r.dataset.code)"
        )
        self.assertEqual(avail, ["AI331", "AI342"])
        # Two to add, two whose prerequisites are missing, one with no section: each group says
        # its own number.
        self.assertEqual(self._text(page, "#plbAvailCount"), "Available 2")
        expect(page.locator("#plbFold")).to_have_text("Prerequisites missing 2")
        fold.click()
        expect(fold).to_have_attribute("aria-expanded", "true")
        expect(fold).to_be_focused()
        row = page.locator("#plbNoSec .plb-arow[data-code='AI360']")
        self.assertEqual(
            self._text(page, "#plbNoSec .plb-arow[data-code='AI360'] .plb-cr"), "3 hours"
        )
        expect(row).to_contain_text("Reinforcement Learning")
        self.assertEqual(row.locator("input, button").count(), 0)  # words only
        # Neither » (every course shown) nor a double-click moves it.
        page.dblclick("#plbNoSec .plb-arow[data-code='AI360'] .plb-code")
        page.click("#plbXAddAll")
        self.assertEqual(self._rows(page, "new"), ["AI331", "AI342"])
        expect(page.locator("#plbFoldNoSec")).to_have_text("No section this term 1")

    def test_the_search_narrows_the_fold_too(self) -> None:
        page = self._open(with_no_section_course(Fake()), source="recommended", plan=False)
        expect(page.locator("#plbFoldNoSec")).to_be_visible()
        page.fill("#plbFind", "reinforcement")
        expect(page.locator("#plbFoldNoSec")).to_have_text("No section this term 1")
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
        self.assertEqual(self._offered(page, "CS330"), ("3 hours", "Sections", ""))
        expect(page.locator("#plbFoldNoSec")).to_have_count(0)
        expect(page.locator(f"{row} input[data-act='tick']")).to_be_focused()
        # The answer lists the section CS330 is held in (the server adds what the student holds).
        held = fake.held_sections(fake.catalog_bodies[-1])
        sections = [*SECTIONS_CATALOG["sections"], *held]
        fake.pending_catalog.pop().fulfill(json={**SECTIONS_CATALOG, "sections": sections})
        expect(page.locator(f"{row} .plb-secsbtn")).to_have_text("1 section")
        expect(page.locator("#plbFoldNoSec")).to_have_count(0)

    def test_a_tick_on_a_course_that_folds_away_goes_with_it(self) -> None:
        # Ticked before the section list arrived, then folded for want of a section: when a later
        # list gives it a section it comes back unticked (no hidden tick rode along).
        fake = with_no_section_course(Fake())
        fake.hold_catalog = 1
        page = self._open(fake, source="recommended", plan=False)
        tick = "#plbAvailList > .plb-arow[data-code='AI360'] input[data-act='tick']"
        page.check(tick)
        expect(page.locator("#plbAvailTicked")).to_have_text("1 selected · 3 hours")
        _wait_until(page, lambda: fake.pending_catalog)
        fake.pending_catalog.pop().fulfill(json=SECTIONS_CATALOG)
        expect(page.locator("#plbFoldNoSec")).to_be_visible()
        expect(page.locator("#plbAvailTicked")).to_be_empty()
        # Another rule asks again, and this time the registrar lists a section of it.
        fake.catalog_payload = catalog_plus("AI360")
        self._rules(page, prog=False)
        expect(page.locator(tick)).to_be_visible()
        expect(page.locator(tick)).not_to_be_checked()
        expect(page.locator("#plbAvailTicked")).to_be_empty()

    def test_the_fold_in_arabic(self) -> None:
        page = self._open(
            with_no_section_course(Fake()), language="ar", source="recommended", plan=False
        )
        expect(page.locator("#plbFoldNoSec")).to_have_text("لا شُعب هذا الفصل 1")
        page.click("#plbFoldNoSec")
        self.assertEqual(
            self._text(page, "#plbNoSec .plb-arow[data-code='AI360'] .plb-cr"), "3 ساعات"
        )


class PlannerBoardSourceSelectTests(PlannerBoardCase):
    # ── 4. The select of the source draws the app's chevron ──────────────────────────────────────────────
    READ = """() => { const s = getComputedStyle(document.getElementById('plbSource'));
      return {appearance: s.appearance, arrow: getComputedStyle(document.documentElement).getPropertyValue('--select-arrow'), image: s.backgroundImage, x: s.backgroundPositionX,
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
                    # The app's own arrow, in the grey of the theme.
                    self.assertEqual(got["image"].replace("\\", ""), got["arrow"].strip())
                    seen[(language, theme)] = got["image"]
                    # The arrow stands at the end of the field: the right in English, the left
                    # in Arabic; the text keeps clear of it.
                    if language == "en":
                        self.assertEqual(
                            (got["x"], got["right"], got["left"]), ("100%", "20px", "0px")
                        )
                    else:
                        self.assertEqual(
                            (got["x"], got["left"], got["right"]), ("0%", "20px", "0px")
                        )
                page.context.close()
        self.assertNotEqual(seen[("en", "light")], seen[("en", "dark")])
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
