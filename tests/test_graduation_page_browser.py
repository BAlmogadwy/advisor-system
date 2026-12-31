"""The page "When do I graduate?" in a real browser: read at one glance, on any screen.

Nothing is cut, printed over other words or wider than the page, in both languages and in fonts as
wide as CI's, and every word can be read in both themes. Two plans stand side by side, on a phone
too, each under its own answer, and the answers are in sight without a scroll.
"""

from __future__ import annotations

from core.models import ProgrammeRequirement
from tests import test_graduation_page as case
from tests.live_server_idle import live_server_paused
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, UNREADABLE, _Browsers

WIDTHS = (1440, 1024, 768, 640, 390, 320)

#: PHYS103 opens the chain. The hours of the term have room for it, and for the elective, without
#: STAT301.
PLAN = {
    "COE4991": (5, 3, ""),
    "PHYS103": (5, 3, ""),
    "ENGL214": (6, 3, "PHYS103"),
    "MATH4201": (7, 3, "ENGL214"),
    "CSAI391": (7, 7, ""),
    "STAT301": (8, 7, ""),
}

# A code is one piece, and what belongs to a plan stands under the answer of that plan.
PLACES = r"""() => {
  const faults = [], right = getComputedStyle(document.documentElement).direction === 'rtl';
  const edge = (node) => { const box = node.getBoundingClientRect(); return right ? innerWidth - box.right : box.left; };
  const answers = [...document.querySelectorAll('.sgr-answer')];
  for (const code of document.querySelectorAll('.sgr bdi[dir="ltr"]')) {
    const lines = new Set([...code.getClientRects()].map((part) => Math.round(part.top)));
    if (lines.size > 1) faults.push(`broken in two: ${code.textContent}`);
  }
  if (answers.length > 1) for (const term of document.querySelectorAll('.sgr-term')) {
    [...term.querySelectorAll('.sgr-step')].forEach((step, place) => {
      if (Math.abs(edge(step) - edge(answers[place])) > 1) faults.push(`not under its answer: ${step.textContent.trim().slice(0, 40)}`);
    });
  }
  const last = answers.at(-1).getBoundingClientRect();
  if (last.bottom > innerHeight) faults.push(`an answer ends at ${Math.round(last.bottom)}`);
  return faults;
}"""


class GraduationPageTests(_Browsers):
    def _student(self, *offered: str) -> None:
        with live_server_paused(self.server_thread):
            case._student()
            case._plan(PLAN)
            ProgrammeRequirement.objects.filter(program=case.PROG).update(
                course_name="PROBABILITY AND STATISTICS FOR ENGINEERS"
            )
            case._plan({"PE1": (5, 3, "")}, case.PROGRAM)
            case._map("PE1", "AI463", "AI464", "AI4651")
            case._record("studying", "COE4991", "CSAI391", "STAT301")
            case._offer(*offered, course_name="دراسات إسلامية: القيم والأخلاق الإسلامية في المجتمع")

    def _open(self, language: str, **how):
        page = self._page(case.SID, language, **how)
        self._go(page, "/student/graduation/")
        return page

    def _nothing_is_cut(self, plans: int, words: int) -> None:
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._open(language)
                self.assertEqual(page.locator(".sgr-answer").count(), plans)
                page.evaluate(fonts)
                for width in WIDTHS:
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'} fonts"
                    page.set_viewport_size({"width": width, "height": 700})
                    page.wait_for_function(SETTLED, arg=width)
                    found = page.evaluate(LAYOUT, ".sgr")
                    self.assertEqual(found["problems"], [], where)
                    self.assertGreater(found["lines"], words, where)
                    self.assertEqual(page.evaluate(PLACES), [], where)
        self.assertEqual(self.trouble, [])

    def test_two_plans_side_by_side(self) -> None:
        self._student("PHYS103", "AI463", "AI464", "AI4651")
        self._nothing_is_cut(plans=2, words=45)
        for theme in ("light", "dark"):
            found = self._open("en", theme=theme).evaluate(UNREADABLE)
            self.assertGreater(found["checked"], 40, theme)
            self.assertEqual(found["weak"], [], theme)

    def test_one_plan(self) -> None:
        self._student()
        self._nothing_is_cut(plans=1, words=25)
