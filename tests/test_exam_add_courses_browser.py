"""Add courses in Chromium, against the real endpoints, in English and in Arabic.

The jsdom suite (tests/frontend/exam-add-courses.test.cjs) covers every state
with fake answers. This opens a saved timetable built from part of its scope,
opens Add courses - the list arrives by itself, no Load Courses - searches,
ticks two new courses and adds them through the real server, at 1440px and at
phone width (390px). It also opens the setup section of the saved timetable
and finds a course that is not in it. Nothing leaves the machine
(tests/browser_isolation.py).
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse

from core import models
from core.models import ExamTimetableRun
from core.services.exam_timetable import build_enrolled_sets_with_meta
from tests import exam_linked_parity_corpus as corpus
from tests.exam_page_browser_case import ExamPageBrowserCase, expect
from tests.exam_source_factory import EXAM_TERM

DAYS = corpus.POPULATION_DAYS
PERIODS = corpus.POPULATION_PERIODS
SCOPE = {"programs": ["AI", "CS"], "sections": ["F", "M"]}
ISOLATES = {code: None for code in range(0x2066, 0x206A)}

# Everything in the dialog inside it, the dialog inside the window, how far
# the page scrolls sideways, how far the dialog's body scrolls, and how much of
# the list is seen.
FITS = """() => {
  const dialog = document.getElementById('examAddCoursesDialog');
  const body = dialog.querySelector('.et-add-body');
  const box = dialog.getBoundingClientRect();
  const shown = node => { const r = node.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  return {
    inWindow: box.left >= 0 && box.right <= innerWidth + 1 && box.top >= 0 && box.bottom <= innerHeight + 1,
    outside: [...dialog.querySelectorAll('*')].filter(shown).filter(node => {
      const r = node.getBoundingClientRect(); return r.left < box.left - 1 || r.right > box.right + 1; })
      .map(node => node.id || node.className || node.tagName),
    page: document.documentElement.scrollWidth - window.innerWidth,
    // The list scrolls; on a tall window the body around it never does.
    overflow: body.scrollHeight - body.clientHeight,
    list: Math.min(body.getBoundingClientRect().bottom, document.getElementById('examAddCoursesList').getBoundingClientRect().bottom)
      - Math.max(body.getBoundingClientRect().top, document.getElementById('examAddCoursesList').getBoundingClientRect().top),
  };
}"""

# On a window too short for the list, the name, Cancel and Add are still inside the
# dialog, inside the window, and the element under their own centre - a mouse
# or a finger reaches them without scrolling anything.
REACHABLE = """() => {
  const dialog = document.getElementById('examAddCoursesDialog');
  const box = dialog.getBoundingClientRect();
  return ['examAddCoursesName', 'cancelAddCourses', 'confirmAddCourses'].map(id => {
    const button = document.getElementById(id);
    const r = button.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    return {
      id,
      inDialog: r.top >= box.top - 1 && r.bottom <= box.bottom + 1 && r.left >= box.left - 1 && r.right <= box.right + 1,
      inWindow: r.top >= 0 && r.bottom <= innerHeight + 1,
      hit: document.elementFromPoint(x, y) === button,
    };
  });
}"""

# A control or message in sight: the element under its own centre is itself,
# so nothing - the buttons included - is drawn over it (WCAG 2.4.11); and
# whether it has focus.
IN_VIEW = """(id) => {
  const node = document.getElementById(id);
  const r = node.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {
    id,
    shown: r.width > 1 && r.height > 1,
    hit: hit === node,
    under: hit ? hit.id || String(hit.className) || hit.tagName : null,
    focused: document.activeElement === node,
  };
}"""


def _plain(text: str | None) -> str:
    return (text or "").translate(ISOLATES).strip()


@override_settings(EXAM_JOBS_ENABLED=False)
class ExamAddCoursesBrowserTests(ExamPageBrowserCase):
    label = "Part one"

    def populate(self) -> None:
        corpus.create_population(models)

    def saved_run(self) -> int:
        """Six of the scope's courses; `codes` names all of them."""
        admin = get_user_model().objects.create_superuser(username="add-browser-admin")
        client = Client()
        client.force_login(admin)
        _, metadata = build_enrolled_sets_with_meta(**SCOPE, of=EXAM_TERM)
        self.codes = sorted(metadata)
        part = self.codes[:6]
        response = client.post(
            reverse("exam_timetable_build"),
            {
                "label": self.label,
                "days": DAYS,
                "periods": PERIODS,
                "max_per_day": 2,
                **SCOPE,
                "assign_rooms": True,
                "selected_courses": part,
                "selected_course_entries": [{"course_code": c, **metadata[c]} for c in part],
                "pinned": [],
            },
            content_type="application/json",
        )
        assert response.status_code == 200, response.content
        return response.json()["run_id"]

    def _add_two(self, language: str, width: int) -> None:
        where = f"{language} {width}px"
        page = self.open_page(language, width, touch=width < 600)
        runs = ExamTimetableRun.objects.count()
        button = page.locator("#addCoursesBtn")
        expect(button).to_be_visible()
        expect(page.locator("#loadedRunBuildNote")).to_be_hidden()  # The setup is another view.
        button.click()
        dialog = page.locator("#examAddCoursesDialog")
        expect(dialog).to_be_visible()
        rows = page.locator("#examAddCoursesList .et-add-row")
        # Every course of the scope, at once: nothing is loaded first.
        expect(rows).to_have_count(len(self.codes))
        expect(page.locator("#examAddCoursesList input[type=checkbox]")).to_have_count(
            len(self.codes) - 6
        )
        expect(page.locator("#examAddCoursesList input:checked")).to_have_count(0)
        self.assertEqual(
            page.evaluate("() => document.activeElement.id"), "examAddCoursesSearch", where
        )
        facts = page.evaluate(FITS)
        self.assertTrue(facts["inWindow"], f"{where}: the list leaves the window")
        self.assertEqual(facts["outside"], [], f"{where}: something spills out of the list")
        self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
        if width > 768:  # Only the list scrolls; on a phone all over the foot does.
            self.assertLessEqual(facts["overflow"], 1, where)
        expect(page.locator("#examAddCoursesName")).to_be_in_viewport()
        expect(page.locator("#confirmAddCourses")).to_be_in_viewport()
        # Search, then tick two new courses.
        new = self.codes[6:8]
        page.locator("#examAddCoursesSearch").fill(new[0])
        expect(page.locator("#examAddCoursesList .et-add-row:not([hidden])")).to_have_count(1)
        page.locator("#examAddCoursesList input[type=checkbox]:visible").first.check()
        page.locator("#examAddCoursesSearch").fill(new[1])
        page.locator("#examAddCoursesList input[type=checkbox]:visible").first.check()
        page.locator("#examAddCoursesSearch").fill("")
        expect(page.locator("#examAddCoursesList input:checked")).to_have_count(2)
        page.locator("#confirmAddCourses").click()
        expect(dialog).to_be_hidden()
        report = page.locator("#examRepairReport")
        expect(report).to_contain_text(new[0])
        text = _plain(report.inner_text())
        self.assertIn("أُضيف" if language == "ar" else "Added 2 courses", text, f"{where}: {text}")
        self.assertEqual(ExamTimetableRun.objects.count(), runs + 1, where)
        cards = page.evaluate(
            "() => [...document.querySelectorAll('#schedGrid .et-course')].map(card => card.dataset.course)"
        )
        self.assertTrue(set(new) <= set(cards), where)

    def test_adding_two_courses_in_english_and_arabic_on_a_laptop(self) -> None:
        for language in ("en", "ar"):
            self._add_two(language, 1440)

    def test_adding_two_courses_in_english_and_arabic_on_a_phone(self) -> None:
        for language in ("en", "ar"):
            self._add_two(language, 390)

    def _foot_in_reach(self, page, where: str) -> None:
        for button in page.evaluate(REACHABLE):
            self.assertTrue(all(button.values()), f"{where}: {button}")

    def _in_view(self, page, element: str, where: str, *, focused: bool) -> None:
        facts = page.evaluate(IN_VIEW, element)
        self.assertTrue(facts["shown"] and facts["hit"], f"{where}: {facts}")
        self.assertEqual(facts["focused"], focused, f"{where}: {facts}")

    def test_on_short_windows_the_buttons_stay_in_reach(self) -> None:
        """A laptop at 125% scaling, a short window, and phones either way up.

        The name, Cancel and Add stand at the dialog's foot, in reach whatever has
        focus and wherever the list is; the list keeps room to be read. By keyboard,
        the search, the show filter and the last course are each in sight when Tab
        reaches them, never under the foot (WCAG 2.4.11), and so are the refusal of
        an empty name and the field it gives the keyboard to.
        """
        for width, height in ((1280, 560), (1093, 525), (360, 640), (390, 600), (844, 390)):
            for language in ("en", "ar"):
                where = f"{language} {width}x{height}"
                page = self.open_page(language, width, height=height, touch=width < 1000)
                page.locator("#addCoursesBtn").click()
                expect(page.locator("#examAddCoursesDialog")).to_be_visible()
                rows = page.locator("#examAddCoursesList .et-add-row")
                expect(rows).to_have_count(len(self.codes))
                facts = page.evaluate(FITS)
                self.assertTrue(facts["inWindow"], f"{where}: the list leaves the window")
                self.assertEqual(facts["outside"], [], where)
                self.assertLessEqual(facts["page"], 0, f"{where}: the page scrolls sideways")
                self.assertGreater(facts["list"], 80, f"{where}: {facts}")
                self._foot_in_reach(page, where)
                # Keyboard: the search has focus on open; Tab reaches the filter.
                self._in_view(page, "examAddCoursesSearch", where, focused=True)
                page.keyboard.press("Tab")
                self._in_view(page, "examAddCoursesShow", where, focused=True)
                # The last course, reached by the keyboard, stands clear of the foot. The count gets
                # longer as it is ticked, in the letters of the web more than here: the list stays.
                page.add_style_tag(content="#examAddCoursesCount { padding-inline-start: 30px; }")
                last = page.locator("#examAddCoursesList input[type=checkbox]").last
                last.focus()
                page.keyboard.press("Space")
                expect(last).to_be_checked()
                box = last.evaluate(
                    "node => { const r = node.closest('.et-add-row').getBoundingClientRect();"
                    " const foot = document.querySelector('.et-add-foot').getBoundingClientRect(); return foot.top - r.bottom; }"
                )
                self.assertGreaterEqual(box, -1, f"{where}: the foot lies on the last course")
                self._foot_in_reach(page, f"{where} after a tick")
                # Tab from the last course reaches the name.
                page.keyboard.press("Tab")
                self._in_view(page, "examAddCoursesName", where, focused=True)
                # The name emptied, back up at the search: Add refuses, and the refusal and the
                # field it gives the keyboard to are in sight.
                page.locator("#examAddCoursesName").fill("")
                page.locator("#examAddCoursesSearch").focus()
                page.locator("#confirmAddCourses").click()
                expect(page.locator("#examAddCoursesError")).to_be_visible()
                self._in_view(page, "examAddCoursesName", f"{where} refused", focused=True)
                expect(page.locator("#examAddCoursesError")).to_be_in_viewport(ratio=0.99)
                self._foot_in_reach(page, f"{where} refused")
                page.context.close()

    def test_the_setup_of_a_saved_timetable_finds_a_course_not_in_it(self) -> None:
        for language in ("en", "ar"):
            page = self.open_page(language, 1440)
            page.locator("#examSetupTab").click()
            expect(page.locator("#loadedRunBuildNote")).to_be_visible()
            outside = page.locator("#courseOutsideList .et-course-option")
            expect(outside).to_have_count(len(self.codes) - 6)
            self.assertEqual(page.locator("#courseOutsideList input").count(), 0)
            page.locator("#courseSearch").fill(self.codes[-1])
            expect(
                page.locator("#courseOutsideList .et-course-option:not([hidden])")
            ).to_have_count(1)
            expect(page.locator("#courseNoMatches")).to_be_hidden()
            # The saved board is still on screen, nothing to save.
            expect(page.locator("#saveLoadedBtn")).to_be_disabled()
