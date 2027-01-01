"""Linked exams on the exam page in a real browser, against the real endpoints.

The jsdom suite (tests/frontend/exam-linked.test.cjs) covers every state with
fake answers. This loads a run the real build made with a link (MATH101 and
IS201, pinned together; the IS students sit both, so the warnings show), and
lays out what linking adds - the setup's part with its warnings, the framed
cards on the board and the alignment dialog - at 1366px and at phone width
(375px), in English and in Arabic, in the design's font and in a wide one
(Verdana, DejaVu Sans), so a layout that only fits the fonts of the machine
running it fails anywhere. Linking two courses that sit apart goes through the
dialog to the real Check. What a card says is measured against every colouring
of the cards, light and dark, for WCAG AA contrast. Nothing leaves the
machine (tests/browser_isolation.py).
"""

from __future__ import annotations

from core.models import ProgrammeRequirement
from core.services.exam_timetable import build_enrolled_sets_with_meta, build_exam_timetable
from tests.exam_page_browser_case import FADED, ExamPageBrowserCase, expect
from tests.exam_source_factory import EXAM_TERM
from tests.exam_student_export_fixture import DAYS, PERIODS, PINS, build_population
from tests.test_design_contrast_browser import MEASURE

# Everything under a container that pokes out of its content box, everything
# in a table cell that spills out of its cell, every code in a left-to-right
# isolate broken over two lines, and how far the page scrolls sideways.
# Hidden-for-screen-readers boxes (1px) are not layout.
FITS = """(id) => {
  const element = document.getElementById(id);
  const box = element.getBoundingClientRect();
  const style = getComputedStyle(element);
  const left = box.left + parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft);
  const right = box.right - parseFloat(style.borderRightWidth) - parseFloat(style.paddingRight);
  const shown = node => { const r = node.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  const outside = [...element.querySelectorAll('*')].filter(shown)
    .filter(node => { const r = node.getBoundingClientRect(); return r.left < left - 1 || r.right > right + 1; })
    .map(node => node.id || node.className || node.tagName);
  const broken = [...element.querySelectorAll('bdi[dir=ltr]')].filter(shown)
    .filter(node => { const range = document.createRange(); range.selectNodeContents(node); return range.getClientRects().length > 1; })
    .map(node => node.textContent);
  const spill = [...element.querySelectorAll(':is(td, th) *')].filter(shown).filter(node => {
    const cell = node.parentElement.closest('td, th').getBoundingClientRect();
    const r = node.getBoundingClientRect();
    return r.left < cell.left - 1 || r.right > cell.right + 1;
  }).map(node => `${node.className || node.tagName} ${node.textContent.trim().slice(0, 24)}`);
  return {
    outside, broken, spill,
    page: document.documentElement.scrollWidth - window.innerWidth,
    left: box.left, right: box.right, viewport: window.innerWidth,
  };
}"""
# Each linked group inside its timetable cell, each card inside its group, what the
# frame round them says, and no code broken over two lines.
GROUPS = """() => {
  const inside = (inner, outer) => {
    const a = inner.getBoundingClientRect(), b = outer.getBoundingClientRect();
    return a.left >= b.left - 1 && a.right <= b.right + 1;
  };
  // The phone's day agenda draws one day at a time: a day not shown has no box.
  const shown = group => !document.getElementById('schedGrid').classList.contains('et-agenda') || group.getBoundingClientRect().width > 0;
  return [...document.querySelectorAll('#schedGrid .et-link-group')].filter(shown).map(group => ({
    cards: [...group.querySelectorAll('.et-course')].map(card => card.dataset.course),
    inCell: inside(group, group.closest('td, .et-agenda-period')),
    cardsInGroup: [...group.querySelectorAll('.et-course')].every(card => inside(card, group)),
    said: group.getAttribute('aria-label'),
    broken: [...group.querySelectorAll('bdi[dir=ltr]')].filter(node => {
      const range = document.createRange(); range.selectNodeContents(node); return range.getClientRects().length > 1;
    }).map(node => node.textContent),
  }));
}"""
# Everything a card says, with its contrast against what the card is coloured.
CONTRAST = (
    "() => {"
    + MEASURE
    + """
return [...document.querySelectorAll('#schedGrid .et-course:not(.et-review-muted) :is(.et-course-code, .et-count, .et-term-badge, .et-related-count)')]
  .filter(node => shown(node) && ownText(node)).map(node => [node.closest('.et-course').dataset.course, node.className, contrastOf(node)]);
}"""
)
SIZES = ["1-30", "31-60", "61-100", "101-150", "151-200", "201-plus"]


class ExamLinkedBrowserTests(ExamPageBrowserCase):
    label = "Linked exams fixture"

    def populate(self) -> None:
        build_population()
        # A plan name as long as real ones get, so every place that shows a
        # name - the chosen courses, the links, the dialog - has to fit it.
        ProgrammeRequirement.objects.filter(program="IS", course_code="PHYS103").update(
            course_name="PHYSICS FOR BUSINESS AND MANAGEMENT INFORMATION SYSTEMS STUDENTS"
        )

    def saved_run(self) -> int:
        _, meta = build_enrolled_sets_with_meta(of=EXAM_TERM)
        identity = {code: row["course_identity"] for code, row in meta.items()}
        result = build_exam_timetable(
            label=self.label,
            days=DAYS,
            periods=PERIODS,
            pinned=PINS,
            seed=7,
            assign_rooms=True,
            rebalance_invigilators=False,
            linked_exams=[
                {
                    "members": [
                        {"course_identity": identity["MATH101"]},
                        {"course_identity": identity["IS201"]},
                    ]
                }
            ],
            of=EXAM_TERM,
        )
        assert result.get("status") == "ok", result
        # The IS students sit both linked courses: the warning the page shows.
        self.clash = result["qa"]["linked_exams"]["students_in_two_linked_courses"]
        assert self.clash > 0
        return result["run_id"]

    def _page(self, language: str, width: int, **look):
        page = self.open_page(language, width, **look)
        expect(page.locator("#schedGrid .et-link-group")).to_have_count(1)
        return page

    def _agenda(self, page) -> bool:
        return page.evaluate("document.getElementById('schedGrid').classList.contains('et-agenda')")

    def _groups(self, page) -> list[dict]:
        """GROUPS of the board; of the agenda's phone, of each day's tab in turn."""
        if not self._agenda(page):
            return page.evaluate(GROUPS)
        groups = []
        for tab in page.locator("#schedGrid [data-agenda-day]").all():
            tab.click()
            groups += page.evaluate(GROUPS)
        return groups

    def _pin(self, page, code: str) -> None:
        """Pins it, or takes its pin off: in the panel of the exam, as on every size of screen."""
        card = page.locator(f'#schedGrid .et-course[data-course="{code}"]')
        if self._agenda(page):
            day = card.evaluate("node => node.closest('[data-agenda-panel]').dataset.agendaPanel")
            page.locator(f'#schedGrid [data-agenda-day="{day}"]').click()
        card.locator("[data-exam-details]").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#examInspector")).to_be_visible()
        pin = page.locator("#examInspectorPin")
        before = pin.get_attribute("aria-pressed")
        pin.click()
        expect(pin).to_have_attribute("aria-pressed", "false" if before == "true" else "true")
        page.locator("#examInspectorClose").click()
        expect(page.locator("#examInspector")).to_be_hidden()

    def _assert_fits(self, page, element_id: str, where: str) -> None:
        facts = page.evaluate(FITS, element_id)
        self.assertEqual(facts["outside"], [], f"{where}: {element_id} spills: {facts}")
        self.assertEqual(facts["broken"], [], f"{where}: a code broke over two lines")
        self.assertEqual(facts["spill"], [], f"{where}: something left its table cell")
        self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")

    def _assert_layout(self, language: str, width: int, wide_font: bool) -> None:
        where = f"{language} {width}px{' wide font' if wide_font else ''}"
        page = self._page(language, width, wide_font=wide_font, touch=width < 600)
        # The board: one group, both cards inside it, each naming the other.
        groups = self._groups(page)
        self.assertEqual(len(groups), 1, where)
        group = groups[0]
        self.assertEqual(sorted(group["cards"]), ["IS201", "MATH101"], where)
        self.assertTrue(
            group["inCell"] and group["cardsInGroup"],
            f"{where}: {group}",
        )
        self.assertEqual(group["broken"], [], where)
        for code in group["cards"]:
            self.assertIn(code, group["said"], f"{where}: the frame does not name {code}")
        self._assert_fits(page, "linkBar", where)
        # Two exams that sit apart, free to be linked.
        for code in ("PHYS103 (1)", "PHYS103 (2)"):
            self._pin(page, code)
        # The setup: the link, its time and the warning, inside the part.
        page.locator("#examSetupTab").click()
        editor = page.locator("#examLinkEditor")
        expect(editor).to_be_visible()
        editor.scroll_into_view_if_needed()
        expect(page.locator("#examLinkRows tr")).to_have_count(1)
        expect(page.locator("#examLinkWarnings")).to_be_visible()
        expect(page.locator("#examLinkWarningList li").first).to_contain_text(str(self.clash))
        self._assert_fits(page, "examLinkEditor", where)
        # Linking two courses that sit apart: the dialog fits, and the real
        # Check accepts the board it leaves.
        for code in ("PHYS103 (1)", "PHYS103 (2)"):
            search = page.locator("#examLinkCourseSearch")
            search.click()
            search.fill(code)
            page.locator(f'#examLinkCourseResults [role="option"][data-value="{code}"]').click()
        # The chosen courses, as chips, before they are linked.
        expect(page.locator("#examLinkPending .et-link-chip")).to_have_count(2)
        self._assert_fits(page, "examLinkEditor", f"{where}, two courses chosen")
        page.locator("#applyExamLink").click()
        dialog = page.locator("#examLinkDialog")
        expect(dialog).to_be_visible()
        expect(page.locator("#examLinkOptions input[type=radio]")).to_have_count(2)
        facts = page.evaluate(FITS, "examLinkDialog")
        self.assertEqual(facts["outside"], [], f"{where}: the dialog spills: {facts}")
        self.assertEqual(facts["broken"], [], f"{where}: a dialog code broke")
        self.assertGreaterEqual(facts["left"], 0, where)
        self.assertLessEqual(facts["right"], facts["viewport"], where)
        page.locator("#confirmExamLink").click()
        expect(dialog).to_be_hidden()
        expect(page.locator("#schedGrid .et-link-group")).to_have_count(2)
        expect(page.locator("#examLinkRows tr")).to_have_count(2)
        self._assert_fits(page, "examLinkEditor", f"{where}, two links")
        page.locator("#examTimetableTab").click()
        page.locator("#checkDraftBtn").click()
        expect(page.locator("#examCheckStatus")).to_contain_text(
            "تم الفحص" if language == "ar" else "Checked"
        )
        expect(page.locator("#examEditorRequestError")).to_be_hidden()
        for group in self._groups(page):
            self.assertTrue(
                group["inCell"] and group["cardsInGroup"],
                f"{where}: {group}",
            )
            self.assertEqual(group["broken"], [], where)

    def test_linked_exams_fit_a_laptop_in_english_and_arabic(self) -> None:
        for language in ("en", "ar"):
            self._assert_layout(language, 1366, wide_font=False)

    def test_linked_exams_fit_a_phone_in_english_and_arabic(self) -> None:
        for language in ("en", "ar"):
            self._assert_layout(language, 375, wide_font=False)

    def test_what_a_card_says_reads_on_every_colouring(self) -> None:
        # Small text needs 4.5:1, whatever the cards are coloured by, in each theme.
        for theme in ("light", "dark"):
            page = self._page("en", 1366, theme=theme)
            page.emulate_media(reduced_motion="reduce")
            linked = '#schedGrid .et-course[data-course="MATH101"]'
            for size in SIZES:
                page.evaluate(
                    "([card, size]) => { document.querySelector(card).dataset.examSize = size; }",
                    [linked, size],
                )
                self._assert_legible(page, (theme, size))
            modes = page.locator("#examReviewMode option").evaluate_all(
                "options => options.map(option => option.value)"
            )
            self.assertEqual(modes[:3], ["size", "term", "students"])
            for mode in modes[1:]:
                page.locator("#examReviewMode").select_option(mode)
                if mode == "term":
                    # The plan both exams are in: the others step back.
                    page.locator("#examReviewPlan").select_option("IS")
                if mode == "students":
                    page.locator(linked).click()
                    expect(
                        page.locator('#schedGrid .et-course[data-course="IS201"]')
                    ).to_contain_class("et-related-conflict")
                self._assert_legible(page, (theme, mode))
            page.context.close()

    def _assert_legible(self, page, where) -> None:
        page.evaluate(FADED)
        measured = page.evaluate(CONTRAST)
        self.assertGreaterEqual(len({code for code, _, _ in measured}), 2, where)
        low = [one for one in measured if one[2] is None or one[2] < 4.5]
        self.assertEqual(low, [], where)

    def test_linked_exams_fit_in_a_wide_font(self) -> None:
        for language in ("en", "ar"):
            for width in (1366, 375):
                self._assert_layout(language, width, wide_font=True)
