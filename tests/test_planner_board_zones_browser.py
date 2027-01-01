"""The planner screen in a real browser: its bar, its three columns and the facts beside the week.

The bar holds the one load form, who the student is, the term, the rules (a panel behind their
button) and Build. Under it stand the plan with the courses that can be added, the timetables with a
tab each (the registered one first), and what the one on screen changes, comes to and leads to.
Answered by the same fakes as the other board tests (tests/planner_board_support.py).
"""

from __future__ import annotations

import copy

from tests.planner_board_support import (
    OTHER_ID,
    OVERFLOWS,
    READY,
    STUDENT_PLAN,
    BuildFake,
    PlannerBoardCase,
    _plan_course,
    _row,
    context_for,
    expect,
)

COLUMNS = ["#plbZoneCourses", "#plbZoneOptions", "#plbGlance"]
# Where a part begins: how far from the side the language starts at, and how far down.
BEGINS = """(selectors) => selectors.map((s) => {
  const r = document.querySelector(s).getBoundingClientRect();
  return [Math.round(document.documentElement.dir === 'rtl' ? innerWidth - r.right : r.left), Math.round(r.top)];
})"""
HEADS = """() => [...document.querySelectorAll('#plbRoot h2')]
  .filter((h) => h.getClientRects().length).map((h) => h.textContent.replace(/\\s+/g, ' ').trim())"""


def _plan_with_passed() -> dict:
    """The sample plan plus two passed courses: 6 of 30 hours."""
    plan = copy.deepcopy(STUDENT_PLAN)
    plan["terms"][0]["courses"] += [
        _plan_course("MATH101", "Calculus", "passed", False),
        _plan_course("PHY101", "Physics", "passed", False),
    ]
    return plan


class PlannerBoardZonesTests(PlannerBoardCase):
    # ── the order of the page ───────────────────────────────────────────────
    def test_the_page_is_the_bar_then_the_plan_the_timetables_and_their_facts(self) -> None:
        for language, heads in (
            ("en", ["Plan 5", "Available 2", "At a glance", "Graduation", "Student"]),
            ("ar", ["الخطة 5", "المتاحة 2", "لمحة سريعة", "التخرّج", "الطالب"]),
        ):
            with self.subTest(language=language):
                page = self._open(BuildFake(), language=language)
                # side by side, in the order of the work, from the side the language begins at
                begins = page.evaluate(BEGINS, COLUMNS)
                starts = [start for start, _top in begins]
                self.assertEqual(starts, sorted(starts), begins)
                self.assertEqual(len(set(starts)), 3, begins)
                self.assertEqual(len({top for _start, top in begins}), 1, begins)
                self.assertEqual(page.evaluate(HEADS), heads)
                # what lives where
                for part, holds in (
                    (".page-header", ("#plbLoad", "#plbWho", "#plbTermBtn", "#plbMaxIn")),
                    (".page-header", ("#plbBuild",)),
                    ("#plbZoneCourses", ("#plbPlanList", "#plbAvailList", "#plbPop")),
                    ("#plbZoneOptions", ("#plbTabs", "#plbBuildLine", "#plbBuildNote")),
                    ("#plbZoneOptions", ("#plbBuildWhy", "#plbWeekPanel")),
                    ("#plbGlance", ("#plbSecs", "#plbFacts", "#plbGrad", "#plbGuide")),
                    ("#plbGlance", ("#plbWhyBtn", "#plbStudent")),
                    ("#plbGlance #plbActs", ("#plbReview", "#plbApplyWhy")),
                ):
                    for inside in holds:
                        found = page.locator(f"{part} {inside}").count()
                        self.assertEqual(found, 1, (part, inside))
                # What a build leaves alone is said where one is applied, behind its sign.
                said = page.get_attribute("#plbActs .ux-info", "aria-describedby")
                self.assertIn(
                    "until you apply" if language == "en" else "حتى تضغط تطبيق",
                    self._text(page, f"#{said}"),
                )
                page.context.close()

    # ── the registered timetable ────────────────────────────────────────────
    def test_the_registered_timetable_is_the_first_tab_and_what_a_load_shows(self) -> None:
        # Until 2027 a folded "Current timetable" above the page drew the same week a second time.
        fake = BuildFake()
        fake.context_answer = lambda body: (
            200,
            {
                **context_for(str(body["student_id"])),
                **(
                    {"baseline": [_row("AI499", "Thesis", "M1", 3, "THU", "09:00", "10:00", 9)]}
                    if str(body["student_id"]) == OTHER_ID
                    else {}
                ),
            },
        )
        page = self._open(fake)
        expect(page.locator("#plbTabs [role='tab']")).to_have_count(1)
        expect(page.locator("#plbTabRegistered")).to_have_attribute("aria-selected", "true")
        expect(page.locator("#plbWeek .wk-b")).to_have_count(6)
        # the week of the page, and no second one
        self.assertEqual(page.locator(".wk .wk-grid").count(), 1)
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("Rebuild options")
        first = page.locator("#plbTabs [role='tab']").first
        expect(first).to_have_attribute("id", "plbTabRegistered")
        expect(first).to_have_attribute("aria-selected", "false")
        first.click()
        self.assertEqual(
            sorted(set(self._blocks(page))), ["CS301 -", "CS322 -", "CS330 -"]
        )  # as registered: nothing in it is marked as added or kept
        # the next student's own
        self._fetch(page, OTHER_ID)
        expect(page.locator("#plbContext")).to_have_text("4500001 · 1448/1")
        self.assertEqual(self._blocks(page), ["AI499 -"])

    def test_a_student_without_timed_classes_has_a_week_that_says_so(self) -> None:
        for language, words in (
            ("en", "No registered classes this term."),
            ("ar", "لا محاضرات مسجلة في هذا الفصل."),
        ):
            with self.subTest(language=language):
                fake = BuildFake()
                fake.context_answer = lambda body: (
                    200,
                    {**context_for(str(body["student_id"])), "baseline": []},
                )
                page = self._open(fake, language=language)
                expect(page.locator("#plbWeek")).to_contain_text(words)
                expect(page.locator("#plbWeek .wk-b")).to_have_count(0)
                page.context.close()

    def test_the_registered_week_is_inert(self) -> None:
        page, _ = self._built()
        page.click("#plbTabRegistered")
        expect(page.locator("#plbWeek .wk-b")).to_have_count(6)
        controls = "#plbWeek button, #plbWeek [data-act], #plbWeek [tabindex]"
        self.assertEqual(page.locator(controls).count(), 0)
        tags = page.eval_on_selector_all("#plbWeek .wk-b", "bs => bs.map(b => b.tagName)")
        self.assertEqual(tags, ["DIV"] * 6)

    # ── who it is, and the facts ────────────────────────────────────────────
    def test_who_it_is_and_the_facts_beside_the_week(self) -> None:
        fake = BuildFake()
        fake.plan_payload = _plan_with_passed()
        fake.projection_answer = lambda body: (200, READY)
        page = self._open(fake)
        self.assertEqual(self._text(page, "#plbWho"), "Sample Student")
        self.assertEqual(self._text(page, "#plbProgram"), "AI")
        self.assertEqual(self._text(page, "#plbGpa"), "GPA 3.42")
        # the plan's hours passed, of all of them
        self.assertEqual(self._facts(page, "#plbStudent"), {"Progress": "6 of 30 hours"})
        # what the registered week comes to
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
        # before a build no term is named; after it, the one the registered week leads to
        expect(page.locator("#plbGradLine")).to_have_text("Build options to see the projection.")
        expect(page.locator("#plbGradTerm")).to_be_hidden()
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("Rebuild options")
        page.click("#plbTabRegistered")
        expect(page.locator("#plbGradTerm")).to_have_text("Term 1, 1450")
        expect(page.locator("#plbGradLine")).to_be_hidden()
        # a new student has no build
        self._fetch(page, OTHER_ID)
        expect(page.locator("#plbGradLine")).to_have_text("Build options to see the projection.")
        expect(page.locator("#plbGradTerm")).to_be_hidden()

    def test_progress_shows_a_dash_while_the_plan_is_loading_and_when_it_failed(self) -> None:
        fake = BuildFake()
        fake.hold_plan = 1
        page = self._open(fake, load=False)
        self._fetch(page, "4500000")
        progress = page.locator("#plbStudent dd").first
        expect(progress).to_have_text("—")
        fake.pending_plan.pop().fulfill(json=_plan_with_passed())
        expect(progress).to_have_text("6 of 30 hours")
        page.context.close()
        failing = BuildFake()
        failing.plan_status = 500
        page = self._open(failing, load=False)
        self._fetch(page, "4500000")
        expect(page.locator("#plbStatus")).to_contain_text("plan")
        expect(page.locator("#plbStudent dd").first).to_have_text("—")

    def test_the_advisor_is_a_fact_of_the_student_by_name(self) -> None:
        # the name, never the number (the other tests' student has none on file)
        for language, label in (("en", "Advisor"), ("ar", "المرشد")):
            with self.subTest(language=language):
                fake = BuildFake()
                fake.context_answer = lambda body: (
                    200,
                    context_for(
                        str(body["student_id"]), advisor_id="987654", advisor_name="Sample Advisor"
                    ),
                )
                page = self._open(fake, language=language)
                self.assertEqual(self._facts(page, "#plbStudent")[label], "Sample Advisor")
                self.assertNotIn("987654", page.content())
                page.context.close()

    def test_the_facts_in_arabic(self) -> None:
        fake = BuildFake()
        fake.plan_payload = _plan_with_passed()
        fake.projection_answer = lambda body: (200, READY)
        page = self._open(fake, language="ar")
        self.assertEqual(self._text(page, "#plbGpa"), "المعدل 3.42")
        self.assertEqual(self._facts(page, "#plbStudent"), {"التقدم": "6 من 30 ساعة"})
        self.assertEqual(
            self._facts(page),
            {
                "الساعات": "9 من 18",
                "أيام الحضور": "4",
                "يوم بلا محاضرات": "الخميس",
                "نهاية آخر محاضرة": "14:00",
                "أطول فجوة": "45 د",
            },
        )
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text("أعد بناء الخيارات")
        # The completion term comes from the forecast, a request of its own after the build reply:
        # wait for it, as the English test does (a single read raced it on a slower CI runner).
        page.click("#plbTabRegistered")
        expect(page.locator("#plbGradTerm")).to_have_text("الفصل 1، 1450")

    # ── fit ─────────────────────────────────────────────────────────────────
    def test_the_bar_and_the_rules_fit_without_sideways_scrolling(self) -> None:
        for language in ("en", "ar"):
            for width in (1440, 1152, 900, 390):
                with self.subTest(language=language, width=width):
                    page = self._open(BuildFake(), language=language, width=width, height=900)
                    self.assertEqual(page.evaluate(OVERFLOWS), [])
                    self._rules_open(page)
                    self.assertEqual(page.evaluate(OVERFLOWS), [])
                    # the six rules are all reachable at every width
                    for selector in (
                        "#plbRegKeep",
                        "#plbEligStrict",
                        "#plbMaxIn",
                        "#plbProgOnly",
                        "#plbFullIn",
                        "#plbSwapIn",
                        "#plbRulesReset",
                    ):
                        control = page.locator(selector)
                        control.scroll_into_view_if_needed()
                        box = control.evaluate(
                            "n => { const r = (n.closest('label') || n).getBoundingClientRect();"
                            " const x = r.left + r.width / 2, y = r.top + r.height / 2;"
                            " const hit = document.elementFromPoint(x, y);"
                            " return !!hit && (n.closest('label') || n).contains(hit); }"
                        )
                        self.assertTrue(box, selector)
                    page.context.close()

    # ── reset and escape ─────────────────────────────────────────────────────
    def test_reset_over_an_edited_list_and_a_changed_eligibility_asks_first(self) -> None:
        fake = BuildFake()
        page = self._open(fake, plan=False)
        self._rule(page, "#plbEligRelaxed")  # nothing added yet: applied at once
        expect(page.locator("#plbEligRelaxed")).to_be_checked()
        self._rules_close(page)
        self._add(page, "AI331")
        self.assertEqual(self._rows(page, "new"), ["AI331"])
        loads = len(fake.context_bodies)
        self._rule(page, "#plbRulesReset")
        expect(page.locator("#plbEligConfirm")).to_be_visible()
        expect(page.locator("#plbEligGo")).to_be_focused()
        # Keep: nothing changes
        page.click("#plbEligKeep")
        expect(page.locator("#plbEligConfirm")).to_be_hidden()
        expect(page.locator("#plbEligRelaxed")).to_be_checked()
        self.assertEqual(self._rows(page, "new"), ["AI331"])
        self.assertEqual(len(fake.context_bodies), loads)
        # Go: the usual rules come back, the student is reloaded and the plan is the registered
        # courses only again (the course the adviser added is cleared)
        self._rule(page, "#plbRulesReset")
        page.click("#plbEligGo")
        expect(page.locator("#plbEligStrict")).to_be_checked()
        expect(page.locator("#plbRulesUsual")).to_be_visible()
        expect(page.locator("#plbAvailList .plb-arow[data-code='AI331']")).to_be_visible()
        self.assertEqual(self._rows(page, "new"), [])
        self.assertEqual(self._rows(page, "registered"), ["CS301", "CS322", "CS330"])
        self.assertEqual(fake.context_bodies[-1]["eligibility_mode"], "strict")

    def test_reset_without_an_edited_list_applies_at_once(self) -> None:
        page = self._open(BuildFake(), plan=False)
        self._rule(page, "#plbEligRelaxed")
        expect(page.locator("#plbEligRelaxed")).to_be_checked()
        self._rule(page, "#plbRulesReset")
        expect(page.locator("#plbEligConfirm")).to_be_hidden()
        expect(page.locator("#plbEligStrict")).to_be_checked()

    def test_escape_closes_the_eligibility_confirm_wherever_the_keyboard_is(self) -> None:
        page = self._open(BuildFake())
        page.click("#plbPlanList [data-act='remove'][data-code='AI342']")
        self._rule(page, "#plbEligRelaxed")
        expect(page.locator("#plbEligConfirm")).to_be_visible()
        page.focus("#plbMaxIn")
        page.keyboard.press("Escape")
        expect(page.locator("#plbEligConfirm")).to_be_hidden()
        expect(page.locator("#plbEligStrict")).to_be_focused()

    # ── the bar and the rules wording ────────────────────────────────────────
    def test_the_title_and_the_term_button(self) -> None:
        for language, title, button in (
            ("en", "Plan next term", "Term 1, 1447"),
            ("ar", "خطة الفصل القادم", "الفصل 1، 1447"),
        ):
            with self.subTest(language=language):
                page = self._open(BuildFake(), language=language, load=False)
                self.assertIn(title, page.title())
                self.assertEqual(self._text(page, "h1"), title)
                expect(page.locator("#plbStudentId")).to_be_visible()
                expect(page.locator("#plbFetch")).to_be_visible()
                expect(page.locator("#plbYear")).to_be_hidden()
                expect(page.locator("#plbTermBtn")).to_have_attribute("aria-expanded", "false")
                page.click("#plbTermBtn")
                expect(page.locator("#plbTermBtn")).to_have_attribute("aria-expanded", "true")
                expect(page.locator("#plbYear")).to_be_visible()
                expect(page.locator("#plbYear")).to_be_focused()
                page.select_option("#plbTerm", "1")
                page.fill("#plbYear", "1447")
                self.assertEqual(self._text(page, "#plbTermBtn"), button)
                page.keyboard.press("Escape")
                expect(page.locator("#plbYear")).to_be_hidden()
                expect(page.locator("#plbTermBtn")).to_be_focused()
                # the fields keep their ids and still drive the load
                self.assertEqual(page.input_value("#plbYear"), "1447")
                page.context.close()

    def test_the_rules_wording_and_the_usual_rules_line(self) -> None:
        for language, usual, reset, changed, labels in (
            (
                "en",
                "The usual rules",
                "Reset",
                "1 rule changed",
                ["Prerequisites", "Most hours", "Use full sections", "Sections from"],
            ),
            (
                "ar",
                "القواعد المعتادة",
                "استعادة",
                "قاعدة واحدة تغيّرت",
                ["المتطلبات السابقة", "أقصى عدد للساعات", "استخدام الشُعب الممتلئة", "الشُعب من"],
            ),
        ):
            with self.subTest(language=language):
                page = self._open(BuildFake(), language=language)
                zone = self._text(page, "#plbZoneRules")
                for label in labels:
                    self.assertIn(label, zone)
                self._rules_open(page)
                self.assertEqual(self._text(page, "#plbRulesUsual"), usual)
                self.assertEqual(self._text(page, "#plbRulesReset"), reset)
                expect(page.locator("#plbRulesCount")).to_be_empty()
                self._rule(page, "#plbRegIgnore")
                expect(page.locator("#plbRulesUsual")).to_be_hidden()
                expect(page.locator("#plbRulesChanged")).to_have_text(changed)
                # With the panel closed the button still says that a rule is not the usual one.
                expect(page.locator("#plbRulesCount")).to_have_text("1")
                self._rule(page, "#plbRulesReset")
                expect(page.locator("#plbRulesUsual")).to_be_visible()
                expect(page.locator("#plbRulesChanged")).to_be_hidden()
                expect(page.locator("#plbRulesCount")).to_be_empty()
                page.context.close()
