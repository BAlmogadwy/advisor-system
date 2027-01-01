"""The planner board in a real browser: "Graduation", what the timetable on screen leads to.

The same synthetic student and fakes as the other parts (tests/planner_board_support.py). The
projection endpoint is mocked: READY is the mock-up's example (the registered week finishes in
Term 1, 1450 after five terms; B1 in four, one term sooner; B2 in the same term; B3 one term later
with a term in which no course can be taken; C1 sooner; C2 cannot be resolved).

The head of the section says the term the timetable graduates in, the line under it how that
compares with the registration (or why one of the two cannot be said), and "Hours per term", folded,
holds the terms one by one: the option beside the registration.
"""

from __future__ import annotations

import copy

from tests.planner_board_support import (
    FIVE,
    NO_FORECAST,
    OTHER_ID,
    OVERFLOWS,
    READY,
    REG_FORECAST,
    UNRESOLVED,
    BuildFake,
    PlannerBoardCase,
    _mapping,
    _option,
    build_reply,
    expect,
    forecast,
    projection_reply,
)

EXPIRED = "Build the options again to refresh the projection."
LOADING = "Calculating projected completion…"
NONE = "Build options to see the projection."
STALE = "The plan changed since this build. Rebuild to apply."
SESSION = "Your session has expired. Sign in again, then retry."

# The hours of each term, as the table says them: the option, the registration, or both.
COLUMN = """(line) => {
  const of = (part) => [...document.querySelectorAll(`#plbGradRunway ${part} [data-line='${line}']`)].map((n) => n.textContent.trim());
  const [terms = '', ends = ''] = of('tfoot');
  return {name: of('thead')[0] || '', hours: of('tbody'), terms, ends};
}"""
# What does not fit: a cell whose words stand out of it, or a part of the section outside it.
CUT = """() => {
  const grad = document.getElementById('plbGrad'), all = grad.getBoundingClientRect();
  const out = [], words = document.createRange();
  const walker = document.createTreeWalker(grad, NodeFilter.SHOW_TEXT);
  let read = 0;
  while (walker.nextNode()) {
    const node = walker.currentNode, n = node.parentElement, said = node.textContent.trim().slice(0, 40);
    if (!said || !n.checkVisibility() || n.closest('.visually-hidden')) continue;
    words.selectNodeContents(node);
    const r = words.getBoundingClientRect(), cell = n.closest('th, td');
    read += 1;
    if (r.left < all.left - 1 || r.right > all.right + 1) out.push(`outside: ${said}`);
    const box = cell && cell.getBoundingClientRect();
    if (box && (r.left < box.left - 1 || r.right > box.right + 1)) out.push(`cut: ${said}`);
  }
  return read > 4 ? out : [`only ${read} texts were read`];
}"""


def _reply(**options):
    """READY with some options replaced."""
    reply = copy.deepcopy(READY)
    reply["options"].update(options)
    return reply


class PlannerBoardGraduationBrowserTests(PlannerBoardCase):
    # The band is read for option B1; the order of the options is not what these tests are about.
    start_on = "B1"

    # ── helpers ──────────────────────────────────────────────────────────────
    @staticmethod
    def _wait_for(page, predicate, what="the request") -> None:
        for _ in range(250):
            if predicate():
                return
            page.wait_for_timeout(20)
        raise AssertionError(f"timed out waiting for {what}")

    def _held(self, **kwargs):
        """A board whose first projection request is held back; returns (page, fake)."""
        fake = BuildFake()
        fake.hold_projection = 1
        page = self._open(fake, **kwargs)
        page.click("#plbBuild")
        expect(page.locator("#plbGradLine")).to_have_text(
            LOADING if kwargs.get("language", "en") == "en" else "جارٍ حساب الإكمال المتوقع…"
        )
        self._wait_for(page, lambda: len(fake.pending_projection) == 1)
        self._start(page)
        return page, fake

    def _more(self, page, name: str) -> None:
        self._pick(page, name)  # a tab, or one of "More options"

    def _line(self, page, line: str) -> dict:
        """One column of "Hours per term": "opt", the option on screen, or "reg", the registration."""
        return page.evaluate(COLUMN, line)

    def _terms(self, page) -> list[str]:
        """The terms the table goes through, by their names."""
        return self._grad(page, "tbody th")

    def _said(self, page) -> tuple[str, str]:
        """The head of the section: the term of graduation, and the line under it."""
        shown = [
            self._text(page, node) if page.locator(node).is_visible() else ""
            for node in ("#plbGradTerm", "#plbGradPill")
        ]
        return shown[0], shown[1]

    # ── before, during and without a projection ─────────────────────────────
    def test_the_section_says_so_before_any_build(self) -> None:
        fake = BuildFake()
        page = self._open(fake)
        expect(page.locator("#plbGradLine")).to_have_text(NONE)
        self.assertEqual(page.get_attribute("#plbGradLine", "role"), "status")
        self.assertEqual(self._said(page), ("", ""))
        for waiting in ("#plbGradTerms", "#plbGradWhyBtn", "#plbGradRetry"):
            self.assertTrue(page.locator(waiting).is_hidden(), waiting)
        self.assertEqual(fake.projection_bodies, [])

    def test_loading_line_while_the_reply_is_held_then_the_forecast(self) -> None:
        page, fake = self._held()
        self.assertTrue(page.locator("#plbGradTerms").is_hidden())
        self.assertEqual(page.get_attribute("#plbGrad", "data-state"), "loading")
        fake.pending_projection.pop().fulfill(json=READY)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        self.assertEqual(self._text(page, "#plbGradLine"), "")
        self.assertEqual(self._said(page), ("Term 2, 1449", "1 term sooner"))
        expect(page.locator("#plbGradTerms")).to_be_visible()

    def test_the_request_carries_the_builds_token(self) -> None:
        page, fake = self._projected()
        self.assertEqual(fake.projection_bodies, [{"token": "token", "add": ["STAT305", "CS351"]}])
        fake.build_answer = lambda body: (200, {**FIVE, "graduation_projection_token": "second"})
        page.click("#plbBuild")
        self._wait_for(page, lambda: len(fake.projection_bodies) == 2)
        self.assertEqual(
            fake.projection_bodies[1], {"token": "second", "add": ["STAT305", "CS351"]}
        )

    def test_no_request_without_options_or_without_a_token(self) -> None:
        for reply in (
            build_reply([]),
            {**FIVE, "graduation_projection_token": ""},
            {k: v for k, v in FIVE.items() if k != "graduation_projection_token"},
            {**FIVE, "graduation_projection_token": 7},
        ):
            fake = BuildFake()
            fake.build_answer = lambda body, reply=reply: (200, reply)
            page, fake = self._built(fake)
            page.wait_for_timeout(150)
            self.assertEqual(fake.projection_bodies, [])
            expect(page.locator("#plbGradLine")).to_have_text(NONE)
            self.assertEqual(page.locator("#plbGradRunway table").count(), 0)

    # ── the forecast, and the hours of each term ─────────────────────────────
    def test_the_option_against_the_registration(self) -> None:
        page, _fake = self._projected()
        self.assertEqual(self._said(page), ("Term 2, 1449", "1 term sooner"))
        # Folded: the head of the section has said what it comes to.
        expect(page.locator("#plbGradTerms > summary")).to_have_text("Hours per term")
        expect(page.locator("#plbGradRunway table")).to_be_hidden()
        page.click("#plbGradTerms > summary")
        expect(page.locator("#plbGradRunway table")).to_be_visible()
        self.assertEqual(
            self._line(page, "opt"),
            {"name": "B1", "hours": ["15", "18", "18", "15", ""], "terms": "4", "ends": "1449/2"},
        )
        self.assertEqual(
            self._line(page, "reg"),
            {
                "name": "Registered",
                "hours": ["6", "18", "18", "18", "6"],
                "terms": "5",
                "ends": "1450/1",
            },
        )
        self.assertEqual(self._terms(page), ["1448/1", "1448/2", "1449/1", "1449/2", "1450/1"])
        self.assertEqual(self._grad(page, "tfoot th"), ["Terms", "Completes"])

    def test_a_term_is_one_row_and_a_timetable_one_column(self) -> None:
        # By the eye and for a screen reader: each number belongs to its term and its timetable.
        page, _fake = self._projected()
        page.click("#plbGradTerms > summary")
        rows = page.eval_on_selector_all(
            "#plbGradRunway tr",
            "rs => rs.map(r => [...r.children].map(c => { const w = document.createRange(); w.selectNodeContents(c);"
            " const b = w.getBoundingClientRect(); return {tag: c.tagName, scope: c.scope || '', line: c.dataset.line || '',"
            " top: Math.round(c.getBoundingClientRect().top), end: Math.round(b.right), width: b.width}; }))",
        )
        self.assertEqual(len(rows), 1 + 5 + 2)
        self.assertEqual([c["scope"] for c in rows[0]], ["", "col", "col"])
        for row in rows:
            self.assertEqual(len({c["top"] for c in row}), 1)
            self.assertEqual([c["line"] for c in row], ["", "opt", "reg"])
            for cell, head in zip(row[1:], rows[0][1:], strict=True):
                if cell["width"]:
                    self.assertAlmostEqual(cell["end"], head["end"], delta=1)
        for row in rows[1:]:
            self.assertEqual((row[0]["tag"], row[0]["scope"]), ("TH", "row"))

    def test_sooner_later_and_the_same_term(self) -> None:
        page, _fake = self._projected()
        pill = page.locator("#plbGradPill")
        ink = "n => getComputedStyle(n).color"
        seen = {}
        for name, said, result in (
            ("B1", ("Term 2, 1449", "1 term sooner"), "sooner"),
            ("B3", ("Term 2, 1450", "1 term later"), "later"),
            ("B2", ("Term 1, 1450", "Same term as now"), "same"),
        ):
            self._pick(page, name)
            self.assertEqual(self._said(page), said, name)
            self.assertEqual(pill.get_attribute("data-result"), result, name)
            seen[result] = pill.evaluate(ink)
            # A screen reader hears whose term it is; the eye sees it on the tab.
            self.assertEqual(
                self._text(page, "#plbGradTop"), f"Graduates with {name} {said[0]}", name
            )
        self.assertEqual(len(set(seen.values())), 3, seen)  # sooner, later and the same differ

    def test_a_null_difference_shows_no_result(self) -> None:
        page, _fake = self._projected(_reply(B1=forecast([15, 18, 18, 15], delta=None)))
        self.assertEqual(self._said(page), ("Term 2, 1449", ""))
        expect(page.locator("#plbGradPill")).to_be_hidden()
        self.assertEqual(self._line(page, "opt")["terms"], "4")

    def test_another_tab_shows_its_own_figures(self) -> None:
        page, _fake = self._projected()
        page.click("#plbGradTerms > summary")
        self._pick(page, "B2")
        opt = self._line(page, "opt")
        self.assertEqual((opt["name"], opt["terms"], opt["ends"]), ("B2", "5", "1450/1"))
        self.assertEqual(opt["hours"], ["12", "18", "18", "18", "6"])
        self.assertEqual(self._terms(page)[-1], "1450/1")
        self.assertEqual(self._line(page, "reg")["terms"], "5")
        self._pick(page, "B3")
        self.assertEqual(self._line(page, "opt")["terms"], "6")
        self.assertEqual(len(self._terms(page)), 6)
        # What was opened stays open, and the section follows the tab without announcing itself.
        expect(page.locator("#plbGradRunway table")).to_be_visible()
        self.assertEqual(self._text(page, "#plbGradLine"), "")

    def test_the_registered_tab_shows_the_registration_alone(self) -> None:
        page, _fake = self._projected()
        page.click("#plbTabRegistered")
        self.assertEqual(self._said(page), ("Term 1, 1450", ""))
        self.assertEqual(self._text(page, "#plbGradTop"), "As registered Term 1, 1450")
        self.assertEqual(page.locator("#plbGradRunway [data-line='opt']").count(), 0)
        reg = self._line(page, "reg")
        # The tab has the name; the column says what its numbers are.
        self.assertEqual((reg["name"], reg["hours"]), ("Hours", ["6", "18", "18", "18", "6"]))
        self.assertEqual(len(self._terms(page)), 5)
        self.assertTrue(page.locator("#plbGradWhyBtn").is_hidden())
        self.assertTrue(page.locator("#plbGradWhy").is_hidden())

    def test_a_waiting_term_shows_a_dash_and_says_why(self) -> None:
        page, _fake = self._projected()
        self.assertNotIn("–", self._text(page, "#plbGradRunway"))
        self._pick(page, "B3")
        self.assertEqual(self._line(page, "opt")["hours"], ["15", "–", "18", "18", "18", "9"])
        page.click("#plbGradTerms > summary")
        note = page.locator("#plbGradRunway > p")
        expect(note).to_be_visible()
        expect(note).to_have_text("– No course can be taken in this term")

    def test_assumptions_use_the_replys_cap_and_the_retained_sentence(self) -> None:
        page, _fake = self._projected()
        self.assertEqual(
            self._text(page, "#plbGradAsm"),
            "Includes this term (1448/1) · assumes courses are passed · up to 18 hours per future term",
        )
        self.assertTrue(page.locator("#plbGradRetained").is_hidden())
        for kind, sentence in (
            ("expected_plan", "This option includes retained courses from the expected plan."),
            (
                "working_timetable",
                "This option includes retained courses from the working timetable.",
            ),
        ):
            reply = {**READY, "future_max_credits_per_term": 17, "retained_baseline_kind": kind}
            page, _fake = self._projected(reply)
            self.assertIn("up to 17 hours per future term", self._text(page, "#plbGradAsm"))
            self.assertEqual(self._text(page, "#plbGradRetained"), sentence)
        page, _fake = self._projected({**READY, "retained_baseline_kind": "registered_timetable"})
        self.assertTrue(page.locator("#plbGradRetained").is_hidden())

    # ── terms on every tab ───────────────────────────────────────────────────
    def test_terms_lead_the_facts_of_every_tab(self) -> None:
        # The eye reads them in the panel; a screen reader hears them on each tab, before it is
        # chosen, and "More" shows them beside each name.
        page, _fake = self._projected()
        self.assertEqual(self._tab_names(page), ["(registered)", "C1", "B1"])
        self.assertEqual(self._tab_lines(page, "C1")[1], "4 terms · 4 days · Thu free")
        self.assertEqual(self._tab_lines(page, "B1")[1], "4 terms · 4 days · Thu free")
        self.assertEqual(self._text(page, "#plbTabFacts1"), "5 terms · 4 days · Thu free")
        self.assertEqual(page.locator("#plbTabFacts1 b").count(), 1)
        page.click("#plbMoreBtn")
        for name, said in (
            ("C2", "5 days · no free day"),  # unresolved: no number of terms
            ("B3", "15 hours · 6 terms · 5 days · no free day"),
            ("B2", "12 hours · 5 terms · 4 days · Thu free"),
        ):
            item = self._text(page, f"#plbMoreList [data-more='{name}']")
            self.assertTrue(item.startswith(name), item)
            self.assertTrue(item.endswith(said), item)
            self.assertEqual("terms" in item, name != "C2", item)
        weight = page.locator("#plbMoreList [data-more='B3'] .plb-tab-terms").evaluate(
            "n => getComputedStyle(n).fontWeight"
        )
        self.assertGreaterEqual(int(weight), 600)

    def test_no_terms_while_loading_or_when_a_forecast_is_not_complete(self) -> None:
        page, fake = self._held()
        self.assertEqual(self._tab_lines(page, "B1")[1], "4 days · Thu free")
        self.assertEqual(self._text(page, "#plbTabFacts1"), "4 days · Thu free")
        page.click("#plbMoreBtn")
        waiting = self._text(page, "#plbMoreList [data-more='B3']")
        self.assertTrue(waiting.endswith("15 hours · 5 days · no free day"), waiting)
        fake.pending_projection.pop().fulfill(
            json=_reply(
                B1=UNRESOLVED, B2=NO_FORECAST, B3={**forecast([15, 18]), "status": "unavailable"}
            )
        )
        expect(page.locator("#plbGradLine")).to_be_hidden()
        page.keyboard.press("Escape")
        for name in ("B1", "B2", "B3"):
            self._pick(page, name)
            self.assertNotIn("terms", self._tab_lines(page, name)[1])
        broken = copy.deepcopy(READY)
        broken["baseline"] = {**NO_FORECAST, "reason_code": "no_registered_timetable"}
        page, _fake = self._projected(broken)
        self.assertEqual(self._text(page, "#plbTabFacts1"), "4 days · Thu free")
        self.assertEqual(self._tab_lines(page, "B1")[1], "4 terms · 4 days · Thu free")

    # ── the states ───────────────────────────────────────────────────────────
    def test_each_state_has_its_line_and_the_retry_button_where_it_belongs(self) -> None:
        cases = [
            (
                "expired",
                lambda route: route.fulfill(status=409, json={"error": "expired"}),
                EXPIRED,
                False,
            ),
            (
                "unavailable",
                lambda route: route.fulfill(status=500, json={}),
                "Projection unavailable",
                True,
            ),
            (
                "unavailable",
                lambda route: route.fulfill(status=200, body="not json"),
                "Projection unavailable",
                True,
            ),
            (
                "unavailable",
                lambda route: route.fulfill(status=200, json={"ok": True, "baseline": {}}),
                "Projection unavailable",
                True,
            ),
            (
                "unavailable",
                lambda route: route.fulfill(
                    status=200, json={"ok": False, "baseline": {}, "options": {}}
                ),
                "Projection unavailable",
                True,
            ),
            (
                "unavailable",
                lambda route: route.fulfill(status=400, json={"error": "bad"}),
                "Projection unavailable",
                True,
            ),
            ("unavailable", lambda route: route.abort(), "Projection unavailable", True),
            (
                "busy",
                lambda route: route.fulfill(status=429, json={"error": "slow down"}),
                "Too many requests. Try again in a moment.",
                True,
            ),
            ("signedout", lambda route: route.fulfill(status=401, json={}), SESSION, False),
        ]
        for state, raw, line, retry in cases:
            fake = BuildFake()
            fake.projection_raw = raw
            page, fake = self._built(fake)
            expect(page.locator("#plbGradLine")).to_have_text(line)
            self.assertEqual(page.get_attribute("#plbGrad", "data-state"), state)
            self.assertEqual(page.locator("#plbGradRetry").is_visible(), retry, line)
            self.assertEqual(page.locator("#plbGradRunway table").count(), 0)
            if retry:
                self.assertEqual(self._text(page, "#plbGradRetry"), "Try again")

    def test_try_again_sends_the_token_again_and_recovers(self) -> None:
        fake = BuildFake()
        answers = [(500, {}), (200, READY)]
        fake.projection_answer = lambda body: answers.pop(0)
        page, fake = self._built(fake)
        expect(page.locator("#plbGradRetry")).to_be_visible()
        fake.hold_projection = 1
        page.click("#plbGradRetry")
        expect(page.locator("#plbGradLine")).to_have_text(LOADING)
        self._wait_for(page, lambda: len(fake.pending_projection) == 1)
        self.assertTrue(
            page.evaluate("document.getElementById('plbGrad').contains(document.activeElement)")
        )
        status, payload = answers.pop(0)
        fake.pending_projection.pop().fulfill(status=status, json=payload)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        body = {"token": "token", "add": ["STAT305", "CS351"]}
        self.assertEqual(fake.projection_bodies, [body, body])
        self.assertEqual(self._line(page, "opt")["terms"], "4")
        self.assertTrue(
            page.evaluate("document.getElementById('plbGrad').contains(document.activeElement)")
        )
        self.assertEqual(page.locator("#plbGradRetry").is_visible(), False)

    def test_try_again_from_busy_and_a_second_failure(self) -> None:
        fake = BuildFake()
        answers = [(429, {"error": "slow"}), (429, {"error": "slow"}), (200, READY)]
        fake.projection_answer = lambda body: answers.pop(0)
        page, fake = self._built(fake)
        expect(page.locator("#plbGradLine")).to_have_text(
            "Too many requests. Try again in a moment."
        )
        page.click("#plbGradRetry")
        self._wait_for(page, lambda: len(fake.projection_bodies) == 2)
        expect(page.locator("#plbGradRetry")).to_be_visible()
        page.click("#plbGradRetry")
        expect(page.locator("#plbGradLine")).to_be_hidden()
        self.assertEqual(len(fake.projection_bodies), 3)

    # ── a reply is believed only for the build it was asked for ─────────────
    def test_a_reply_for_another_student_never_writes(self) -> None:
        page, fake = self._held()
        self._fetch(page, OTHER_ID)
        expect(page.locator("#plbContext")).to_contain_text(OTHER_ID)
        expect(page.locator("#plbGradLine")).to_have_text(NONE)
        fake.pending_projection.pop().fulfill(json=READY)
        page.wait_for_timeout(150)
        expect(page.locator("#plbGradLine")).to_have_text(NONE)
        self.assertEqual(page.locator("#plbGradRunway table").count(), 0)
        self.assertEqual(self._tab_names(page), ["(registered)"])
        self.assertEqual(self._text(page, "#plbTabFacts1"), "4 days · Thu free")

    def test_a_reply_for_a_rebuilt_build_never_writes(self) -> None:
        page, fake = self._held()
        fake.projection_answer = lambda body: (200, READY)
        old = copy.deepcopy(READY)
        old["baseline"] = forecast([6] * 9, kind="registered_timetable", reason_code=None)
        page.click("#plbBuild")
        self._wait_for(page, lambda: len(fake.projection_bodies) == 2)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        self.assertEqual(self._line(page, "reg")["terms"], "5")
        fake.pending_projection.pop().fulfill(json=old)
        page.wait_for_timeout(150)
        self.assertEqual(self._line(page, "reg")["terms"], "5")
        self.assertEqual(page.locator("#plbGradRunway table").count(), 1)

    def test_a_save_drops_the_band_and_a_late_reply_cannot_bring_it_back(self) -> None:
        page, fake = self._held()
        page.click("#plbReview")
        page.click("#plbApplyGo")
        expect(page.locator("#plbGradLine")).to_have_text(NONE)
        fake.pending_projection.pop().fulfill(json=READY)
        page.wait_for_timeout(150)
        expect(page.locator("#plbGradLine")).to_have_text(NONE)
        self.assertEqual(page.locator("#plbGradRunway table").count(), 0)

    def test_a_reply_after_a_plan_change_still_shows_as_out_of_date(self) -> None:
        page, fake = self._held()
        self._rules(page, full=True)
        fake.pending_projection.pop().fulfill(json=READY)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        self.assertEqual(self._said(page), ("Term 2, 1449", "1 term sooner"))
        # One line over the week says it for the whole build, the forecast with it.
        expect(page.locator("#plbBuildLine")).to_have_text(STALE)
        expect(page.locator("#plbBuildLine")).to_be_visible()
        self.assertEqual(page.get_attribute("#plbGrad", "data-stale"), "changed")
        self.assertEqual(self._tab_lines(page, "B1")[1], "4 terms · 4 days · Thu free")
        # A fresh build clears the warning.
        page.click("#plbBuild")
        expect(page.locator("#plbBuildLine")).to_have_text("")
        self.assertIsNone(page.get_attribute("#plbGrad", "data-stale"))

    # ── a forecast that cannot be said ───────────────────────────────────────
    def test_a_registration_with_no_forecast_leaves_the_options_own(self) -> None:
        for baseline, sentence in (
            (
                {**NO_FORECAST, "reason_code": "no_registered_timetable"},
                "No registrar registration for this term",
            ),
            ({**UNRESOLVED, "reason_code": None}, "Completion term unresolved"),
            ({**NO_FORECAST, "reason_code": "academic_plan_unavailable"}, "Projection unavailable"),
        ):
            reply = {**copy.deepcopy(READY), "baseline": baseline}
            reply["options"]["B1"] = forecast([15, 18, 18, 15], delta=-1)
            page, _fake = self._projected(reply)
            # The option's own term, and why there is nothing to compare it with.
            self.assertEqual(self._said(page), ("Term 2, 1449", f"As registered: {sentence}"))
            self.assertIsNone(page.get_attribute("#plbGradPill", "data-result"))
            self.assertEqual(self._line(page, "opt")["hours"], ["15", "18", "18", "15"])
            self.assertEqual(page.locator("#plbGradRunway [data-line='reg']").count(), 0)
            self.assertEqual(len(self._terms(page)), 4)
            # On the registration's own tab there is the sentence alone.
            page.click("#plbTabRegistered")
            self.assertEqual(self._said(page), ("", sentence))
            expect(page.locator("#plbGradTerms")).to_be_hidden()

    def test_an_option_that_is_not_complete_lists_its_reasons_open(self) -> None:
        reply = _reply(
            C2={
                **UNRESOLVED,
                "reasons": [{"code": "requirement_unresolved", "course_code": "AI480"}],
                "unresolved_requirements": [
                    {
                        "code": "AI480",
                        "missing_course_prerequisites": ["NEVER100"],
                        "credit_hour_gate": None,
                        "project_sequence_gate": None,
                    }
                ],
            },
            C1={**NO_FORECAST},
        )
        page, _fake = self._projected(reply)
        self._more(page, "C2")
        self.assertEqual(self._said(page), ("", "Completion term unresolved"))
        self.assertEqual(page.locator("#plbGradRunway [data-line='opt']").count(), 0)
        self.assertEqual(self._line(page, "reg")["hours"], ["6", "18", "18", "18", "6"])
        self.assertEqual(self._line(page, "reg")["name"], "Registered")
        self.assertEqual(len(self._terms(page)), 5)
        self.assertTrue(page.locator("#plbGradWhyBtn").is_hidden())
        # The "could not be placed" reason is skipped: the blocked requirement says it already.
        self.assertEqual(
            self._grad(page, "#plbGradWhy li"), ["AI480 · missing prerequisites NEVER100"]
        )
        self.assertTrue(page.locator("#plbGradWhy").is_visible())
        self._more(page, "C1")
        self.assertEqual(self._said(page), ("", "Projection unavailable"))
        self.assertEqual(
            self._grad(page, "#plbGradWhy li"), ["Section data is incomplete for this projection."]
        )

    # ── "Course-level reasons" ───────────────────────────────────────────────
    def _disclosure_reply(self):
        moved = {
            "code": "course_moved_earlier",
            "course_code": "AI331",
            "before": {"academic_year": 1449, "term": 1},
            "after": {"academic_year": 1448, "term": 2},
        }
        return _reply(
            B1=forecast([15, 18, 18, 15], delta=-1, reasons=[moved]),
            B2=forecast([12, 18, 18, 18, 6], delta=0, reasons=[]),
            B3=forecast(
                [15, 0, 18, 18, 18, 9],
                delta=1,
                waiting=(1,),
                reasons=[{"code": "course_added", "course_code": "AI342"}],
            ),
        )

    def test_the_reasons_disclosure(self) -> None:
        page, _fake = self._projected(self._disclosure_reply())
        button = page.locator("#plbGradWhyBtn")
        self.assertEqual(button.get_attribute("aria-controls"), "plbGradWhy")
        self.assertEqual(button.get_attribute("aria-expanded"), "false")
        self.assertTrue(page.locator("#plbGradWhy").is_hidden())
        self.assertIn("Course-level reasons", self._text(page, "#plbGradWhyBtn"))
        button.click()
        self.assertEqual(button.get_attribute("aria-expanded"), "true")
        self.assertEqual(
            self._grad(page, "#plbGradWhy li"), ["AI331 moves from Term 1, 1449 to Term 2, 1448."]
        )
        # It stays open across a tab change, with the other option's reasons.
        self._pick(page, "B3")
        self.assertEqual(button.get_attribute("aria-expanded"), "true")
        self.assertEqual(
            self._grad(page, "#plbGradWhy li"), ["This option includes AI342 in the planning term."]
        )
        # Nothing to list: no button at all.
        self._pick(page, "B2")
        self.assertTrue(button.is_hidden())
        self.assertTrue(page.locator("#plbGradWhy").is_hidden())
        self._pick(page, "B1")
        button.click()
        self.assertEqual(button.get_attribute("aria-expanded"), "false")
        self.assertTrue(page.locator("#plbGradWhy").is_hidden())

    def test_escape_closes_the_reasons_only_from_the_band(self) -> None:
        page, _fake = self._projected(self._disclosure_reply())
        page.click("#plbGradWhyBtn")
        expect(page.locator("#plbGradWhy")).to_be_visible()
        page.focus("#plbBuild")
        page.keyboard.press("Escape")
        expect(page.locator("#plbGradWhy")).to_be_visible()
        page.focus("#plbGradWhyBtn")
        page.keyboard.press("Escape")
        expect(page.locator("#plbGradWhy")).to_be_hidden()
        self.assertEqual(page.get_attribute("#plbGradWhyBtn", "aria-expanded"), "false")
        self.assertEqual(page.evaluate("document.activeElement.id"), "plbGradWhyBtn")

    def test_a_new_build_closes_the_reasons(self) -> None:
        page, fake = self._projected(self._disclosure_reply())
        page.click("#plbGradWhyBtn")
        expect(page.locator("#plbGradWhy")).to_be_visible()
        page.click("#plbBuild")
        expect(page.locator("#plbGradLine")).to_be_hidden()
        self.assertEqual(page.get_attribute("#plbGradWhyBtn", "aria-expanded"), "false")
        self.assertTrue(page.locator("#plbGradWhy").is_hidden())

    def test_every_reason_code_has_its_sentence_in_both_languages(self) -> None:
        moved = {
            "course_code": "AI331",
            "before": {"academic_year": 1449, "term": 1},
            "after": {"academic_year": 1448, "term": 2},
        }
        reasons = [
            {"code": "same_course_set"},
            {"code": "course_moved_earlier", **moved},
            {"code": "course_moved_later", **moved},
            {"code": "prerequisite_moved_earlier", **moved, "related_course_code": "AI451"},
            {"code": "prerequisite_moved_later", **moved, "related_course_code": "AI451"},
            {"code": "requirement_resolved", "course_code": "CS301"},
            {"code": "requirement_unresolved", "course_code": "AI499"},
            {"code": "course_added", "course_code": "AI342"},
            {"code": "course_removed", "course_code": "CS322"},
            {"code": "academic_plan_unavailable"},
            {"code": "no_registered_timetable"},
            {"code": "unsupported_planning_term"},
            {
                "code": "unmet_course_prerequisites",
                "course_code": "CS401",
                "missing_prerequisites": ["CS301", "CS302"],
            },
            {"code": "section_metadata_unavailable"},
            {"code": "a_code_from_the_future"},
        ]
        blocked = [
            {
                "code": "AI480",
                "missing_course_prerequisites": ["NEVER100", "X200"],
                "credit_hour_gate": {"remaining": 12},
                "project_sequence_gate": {"x": 1},
            },
            {
                "code": "AI481",
                "missing_course_prerequisites": [],
                "credit_hour_gate": {"remaining": 0},
                "project_sequence_gate": None,
            },
            {
                "code": "AI482",
                "missing_course_prerequisites": [],
                "credit_hour_gate": None,
                "project_sequence_gate": True,
            },
        ]
        reply = _reply(
            B1=forecast(
                [15, 18, 18, 15],
                delta=-1,
                reasons=reasons + [{"code": "requirement_unresolved", "course_code": "AI480"}],
                unresolved=blocked,
            )
        )
        expected = {
            "en": [
                "This option includes the same courses as current registration.",
                "AI331 moves from Term 1, 1449 to Term 2, 1448.",
                "AI331 moves from Term 1, 1449 to Term 2, 1448.",
                "Prerequisite AI331 moves from Term 1, 1449 to Term 2, 1448. Its dependent course AI451 also moves earlier.",
                "Prerequisite AI331 moves from Term 1, 1449 to Term 2, 1448. Its dependent course AI451 also moves later.",
                "CS301 can now be placed in the projection.",
                "AI499 could not be placed in the projection.",
                "This option includes AI342 in the planning term.",
                "This option omits CS322 from the planning term.",
                "The academic plan is unavailable.",
                "A registrar timetable is needed to compare graduation dates.",
                "Graduation forecasts are available for regular terms 1 and 2.",
                "CS401 requires CS301, CS302 before the planning term.",
                "Section data is incomplete for this projection.",
                "AI480 · missing prerequisites NEVER100, X200, 12 more hours required, project sequence requirement",
                "AI481 could not be placed in the projection.",
                "AI482 · project sequence requirement",
            ],
            "ar": [
                "يتضمن الخيار المقررات نفسها في التسجيل الحالي.",
                "انتقل AI331 من الفصل 1، 1449 إلى الفصل 2، 1448.",
                "انتقل AI331 من الفصل 1، 1449 إلى الفصل 2، 1448.",
                "انتقل المتطلب السابق AI331 من الفصل 1، 1449 إلى الفصل 2، 1448، وانتقل المقرر AI451 أيضًا إلى فصل أبكر.",
                "انتقل المتطلب السابق AI331 من الفصل 1، 1449 إلى الفصل 2، 1448، وانتقل المقرر AI451 أيضًا إلى فصل لاحق.",
                "أمكن إدراج CS301 في التوقع.",
                "تعذّر إدراج AI499 في التوقع.",
                "يتضمن هذا الخيار AI342 في فصل التخطيط.",
                "يخلو هذا الخيار من CS322 في فصل التخطيط.",
                "الخطة الدراسية غير متاحة.",
                "يلزم وجود جدول مسجّل رسميًا لمقارنة موعد التخرّج.",
                "يشمل توقع التخرّج الفصلين الدراسيين الأول والثاني فقط.",
                "لم تكتمل متطلبات CS401 قبل فصل التخطيط: CS301، CS302.",
                "بيانات إحدى الشعب غير كافية لحساب التوقع.",
                "AI480 · المتطلبات السابقة المتبقية NEVER100، X200، الساعات الإضافية المطلوبة 12، قيد تسلسل مقررات المشروع",
                "تعذّر إدراج AI481 في التوقع.",
                "AI482 · قيد تسلسل مقررات المشروع",
            ],
        }
        for language in ("en", "ar"):
            page, _fake = self._projected(reply, language=language)
            page.click("#plbGradWhyBtn")
            self.assertEqual(self._grad(page, "#plbGradWhy li"), expected[language], language)
            # Codes stay left-to-right islands inside the Arabic sentence.
            self.assertGreater(page.locator("#plbGradWhy bdi[dir='ltr']").count(), 10)

    # ── languages, and the room it takes ─────────────────────────────────────
    def test_arabic_counts_for_one_two_three_and_eleven_terms(self) -> None:
        for count, tab, result in (
            (1, "فصل واحد", "أبكر بـ4 فصول"),
            (2, "فصلان", "أبكر بـ3 فصول"),
            (3, "3 فصول", "أبكر بفصلين"),
            (11, "11 فصلًا", "أبعد بـ6 فصول"),
        ):
            reply = _reply(B1=forecast([9] * count, delta=count - 5))
            page, _fake = self._projected(reply, language="ar")
            self.assertEqual(self._line(page, "opt")["terms"], str(count))
            self.assertEqual(self._said(page)[1], result)
            self.assertTrue(
                self._tab_lines(page, "B1")[1].startswith(f"{tab} · "), self._tab_lines(page, "B1")
            )
            self.assertEqual(self._line(page, "reg")["name"], "المسجّل")

    def test_the_section_in_arabic(self) -> None:
        page, _fake = self._projected(language="ar")
        self.assertEqual(self._text(page, "#plbGradTitle"), "التخرّج")
        self.assertEqual(self._said(page), ("الفصل 2، 1449", "أبكر بفصل واحد"))
        self.assertEqual(self._text(page, "#plbGradTop"), "يتخرّج مع B1 الفصل 2، 1449")
        expect(page.locator("#plbGradTerms > summary")).to_have_text("الساعات في كل فصل")
        self.assertEqual(self._grad(page, "thead th"), ["الفصل", "B1", "المسجّل"])
        self.assertEqual(self._grad(page, "tfoot th"), ["عدد الفصول", "يكتمل في"])
        self.assertEqual(
            self._text(page, "#plbGradAsm"),
            "يشمل هذا الفصل (1448/1) · يفترض اجتياز المقررات · حتى 18 ساعة في كل فصل لاحق",
        )
        self._pick(page, "B3")
        self.assertEqual(self._said(page)[1], "أبعد بفصل واحد")
        self._pick(page, "B2")
        self.assertEqual(self._said(page)[1], "الفصل نفسه كما هو الآن")

    def test_every_term_has_its_row_however_many_there_are(self) -> None:
        for count in (3, 5, 8, 15):
            page, _fake = self._projected(_reply(B1=forecast([9] * count, delta=count - 5)))
            rows = max(count, 5)  # the registration takes five
            terms = self._terms(page)
            self.assertEqual(len(terms), rows)
            self.assertEqual((terms[0], terms[4]), ("1448/1", "1450/1"))
            self.assertEqual(
                self._line(page, "opt")["hours"], ["9"] * count + [""] * (rows - count)
            )
            self.assertEqual(
                self._line(page, "reg")["hours"], ["6", "18", "18", "18", "6"] + [""] * (rows - 5)
            )

    def test_both_buttons_show_focus_and_are_touch_sized_on_a_phone(self) -> None:
        page, _fake = self._projected(self._disclosure_reply(), width=390)
        page.keyboard.press("Tab")
        page.focus("#plbGradWhyBtn")
        self.assertNotEqual(
            page.evaluate(
                "getComputedStyle(document.getElementById('plbGradWhyBtn')).outlineStyle"
            ),
            "none",
        )
        height = page.evaluate(
            "document.getElementById('plbGradWhyBtn').getBoundingClientRect().height"
        )
        self.assertGreaterEqual(height, 44)
        fake = BuildFake()
        fake.projection_answer = lambda body: (500, {})
        page, _fake = self._built(fake, width=390)
        page.keyboard.press("Tab")
        page.focus("#plbGradRetry")
        self.assertNotEqual(
            page.evaluate("getComputedStyle(document.getElementById('plbGradRetry')).outlineStyle"),
            "none",
        )
        self.assertGreaterEqual(
            page.evaluate("document.getElementById('plbGradRetry').getBoundingClientRect().height"),
            44,
        )

    def test_everything_fits_however_wide_the_page_the_letters_or_the_plan(self) -> None:
        reply = _reply(
            B1=forecast([15] + [18] * 10 + [9], delta=1, reasons=[{"code": "same_course_set"}]),
        )
        reply["baseline"] = forecast([6] + [18] * 10, kind="registered_timetable", reason_code=None)
        for language in ("en", "ar"):
            for width in (1920, 1440, 1100, 820, 390, 320):
                for font in ("app", "wide"):
                    with self.subTest(language=language, width=width, font=font):
                        page, _fake = self._projected(
                            reply, language=language, width=width, font=font
                        )
                        page.click("#plbGradTerms > summary")
                        page.click("#plbGradWhyBtn")
                        self.assertEqual(len(self._terms(page)), 12)
                        for name in ("B1", "B3"):  # every term with hours, and one without
                            self._pick(page, name)
                            self.assertEqual(page.evaluate(CUT), [], name)
                            self.assertEqual(page.evaluate(OVERFLOWS), [], name)
                        page.context.close()

    def test_an_option_the_reply_does_not_mention_is_unavailable(self) -> None:
        reply = copy.deepcopy(READY)
        del reply["options"]["B2"]
        page, _fake = self._projected(reply)
        self._pick(page, "B2")
        self.assertEqual(self._said(page), ("", "Projection unavailable"))
        self.assertEqual(self._line(page, "reg")["terms"], "5")
        self.assertNotIn("terms", self._tab_lines(page, "B2")[1])

    # ── what the forecast does to the page when it lands ────────────────────
    def test_a_forecast_that_lands_leaves_the_keyboard_where_it_is(self) -> None:
        # The tabs are redrawn when the forecast lands (they gain their term counts).
        page, fake = self._held()
        self._pick(page, "B2")
        page.focus("#plbTab_B2")
        fake.pending_projection.pop().fulfill(json=READY)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        self.assertEqual(self._tab_lines(page, "B2")[1], "5 terms · 4 days · Thu free")
        expect(page.locator("#plbTab_B2")).to_be_focused()
        # An item of "More options" has no id: it is found again by the option it stands for.
        page, fake = self._held()
        page.click("#plbMoreBtn")
        page.focus("#plbMoreList [data-more='B3']")
        fake.pending_projection.pop().fulfill(json=READY)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        expect(page.locator("#plbMoreList [data-more='B2']")).to_contain_text("5 terms")
        expect(page.locator("#plbMoreList [data-more='B3']")).to_be_focused()
        expect(page.locator("#plbMoreList")).to_be_visible()

    def test_a_reply_for_a_retired_build_redraws_nothing(self) -> None:
        page, fake = self._held()
        fake.projection_answer = lambda body: (200, READY)
        page.click("#plbBuild")
        self._wait_for(page, lambda: len(fake.projection_bodies) == 2)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        # A redraw replaces the nodes it draws: mark the ones on screen.
        page.evaluate(
            "() => { document.getElementById('plbTab_B1').dataset.probe = '1';"
            " document.querySelector('#plbGradRunway table').dataset.probe = '1'; }"
        )
        fake.pending_projection.pop().fulfill(json=READY)
        page.wait_for_timeout(150)
        self.assertEqual(page.get_attribute("#plbTab_B1", "data-probe"), "1")
        self.assertEqual(page.get_attribute("#plbGradRunway table", "data-probe"), "1")

    def test_neither_the_tabs_nor_the_week_move_when_the_forecast_lands(self) -> None:
        # The forecast has the end of the panel beside the week (on a phone the end of the page):
        # whoever reads the tabs or the week when it lands, or turns to another tab, keeps them
        # where they are.
        tops = (
            "() => ['plbStrip', 'plbWeekPanel'].map((id) =>"
            " document.getElementById(id).getBoundingClientRect().top"
            " - document.getElementById('plbRoot').getBoundingClientRect().top)"
        )
        for kwargs in (
            {"width": 1152},
            {"width": 1152, "language": "ar"},
            {"width": 1440},
            {"width": 390, "height": 900},
            {"width": 390, "height": 900, "language": "ar"},
        ):
            page, fake = self._held(**kwargs)
            loading = page.evaluate(tops)
            fake.pending_projection.pop().fulfill(json=READY)
            expect(page.locator("#plbGradTerms")).to_be_visible()
            for name in ("B1", "C1", "B3"):
                self._pick(page, name)
                for was, now in zip(loading, page.evaluate(tops), strict=True):
                    self.assertAlmostEqual(was, now, delta=2, msg=(kwargs, name))

    def test_no_assumptions_when_no_line_is_drawn(self) -> None:
        nothing = projection_reply(
            {**NO_FORECAST, "kind": None, "reason_code": "no_registered_timetable"},
            {name: NO_FORECAST for name in ("B1", "B2", "B3", "C1", "C2")},
            retained_baseline_kind="expected_plan",
        )
        page, _fake = self._projected(nothing)
        self.assertEqual(self._said(page), ("", "Projection unavailable"))
        expect(page.locator("#plbGradAsm")).to_be_hidden()
        expect(page.locator("#plbGradRetained")).to_be_hidden()
        # One forecast is enough for them to be there.
        page, _fake = self._projected(
            projection_reply(REG_FORECAST, READY["options"], retained_baseline_kind="expected_plan")
        )
        page.click("#plbTabRegistered")
        page.click("#plbGradTerms > summary")
        expect(page.locator("#plbGradAsm")).to_be_visible()
        expect(page.locator("#plbGradRetained")).to_be_visible()

    def test_escape_is_left_alone_when_the_reasons_button_is_not_shown(self) -> None:
        reply = _reply(
            B1=forecast([15, 18, 18, 15], delta=-1, reasons=[{"code": "same_course_set"}])
        )
        page, _fake = self._projected(reply)
        page.click("#plbGradWhyBtn")
        expect(page.locator("#plbGradWhy")).to_be_visible()
        page.click("#plbTabRegistered")
        expect(page.locator("#plbGradWhyBtn")).to_be_hidden()
        # Registered after the page's own listener, so it sees what that one decided.
        page.evaluate(
            "() => { window.__esc = []; document.addEventListener('keydown', (e) => {"
            " if (e.key === 'Escape') window.__esc.push(e.defaultPrevented); }); }"
        )
        page.focus("#plbGrad")
        page.keyboard.press("Escape")
        self.assertEqual(page.evaluate("window.__esc"), [False])
        # Back on the option the list is still open, and there Escape closes it.
        self._pick(page, "B1")
        expect(page.locator("#plbGradWhy")).to_be_visible()
        page.focus("#plbGradWhyBtn")
        page.keyboard.press("Escape")
        expect(page.locator("#plbGradWhy")).to_be_hidden()
        self.assertEqual(page.evaluate("window.__esc"), [False, True])

    def test_a_requirement_with_no_course_code_is_not_listed(self) -> None:
        blocked = [{"missing_course_prerequisites": ["AI331"]}, {"code": "AI431"}]
        reply = _reply(B1={**UNRESOLVED, "unresolved_requirements": blocked})
        page, _fake = self._projected(reply)
        self.assertEqual(self._grad(page, "li"), ["AI431 could not be placed in the projection."])
        self.assertNotIn("undefined", self._text(page, "#plbGrad"))

    def test_a_tab_that_stands_for_several_options_reads_its_own_forecast(self) -> None:
        def option(name: str, tsid: int, label: str) -> dict:
            return _option(
                name,
                [
                    _mapping("AI331", label, tsid, ["MON", "WED"], "10:00", "11:15"),
                    _mapping("AI342", "M1", 15, ["SUN"], "13:00", "14:15"),
                ],
            )

        fake = BuildFake()
        fake.build_answer = lambda body: (
            200,
            build_reply([option("A1", 11, "M2"), option("C1", 11, "M2"), option("B1", 12, "M3")]),
        )
        # The reply answers for every name the build returned; the merged tab is A1's.
        reply = projection_reply(
            REG_FORECAST,
            {
                "A1": forecast([15, 18, 18, 15], delta=-1),
                "C1": forecast([9] * 7, delta=2),
                "B1": forecast([12, 18, 18, 18, 6], delta=0),
            },
        )
        self.start_on = None  # the first of the order is the merged tab
        page, _fake = self._projected(reply, fake=fake)
        self.assertEqual(self._tab_names(page), ["(registered)", "A1", "B1"])
        self.assertIn("A1 | C1", self._text(page, "#plbTab_A1 .plb-tab-n"))
        line = self._line(page, "opt")
        self.assertEqual((line["name"], line["terms"]), ("A1", "4"))
        self.assertEqual(self._said(page), ("Term 2, 1449", "1 term sooner"))
        self.assertEqual(self._tab_lines(page, "A1")[1][:7], "4 terms")
        self.assertIn("Graduates with A1", self._text(page, "#plbGradTop"))
