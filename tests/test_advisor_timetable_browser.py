"""The timetable card of the student's chat, in a real browser.

The week is the one every page draws (tests/test_plan_week_browser.py measures it alone). Here it
stands in a message, with the longest codes and a course online on all five days, on a computer and
on the narrowest phone: nothing is cut or runs off the page, in English and Arabic and in fonts as
wide as CI's. The student is made up (tests/student_planner_support.py) and nothing leaves the
machine.
"""

from __future__ import annotations

from core.models import AdvisorConversation, AdvisorMessage
from core.services.advisor_presentations import KIND_TIMETABLE, normalise_presentation
from tests import student_planner_support as sp
from tests.live_server_idle import live_server_paused
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, UNREADABLE, _Browsers, expect
from tests.week_support import WEEK_FAULTS

WIDTHS = (1440, 1024, 768, 390, 360, 320)

# What stands around the week. A code and a time are one piece. The key and the facts of an option
# keep the room at the side of their card. In the bar of the page the name and the buttons stand
# beside each other, and the title of every session in the list is whole.
AROUND = r"""() => {
  const faults = [], box = (node) => node.getBoundingClientRect();
  for (const piece of document.querySelectorAll('.sa-timetable bdi[dir="ltr"]')) {
    if (!piece.checkVisibility() || piece.closest('.wk-grid')) continue;
    const letters = document.createRange();
    letters.selectNodeContents(piece);
    const parts = [...letters.getClientRects()];
    if (parts.some((part) => part.top > parts[0].bottom - 2)) faults.push(`broken in two: ${piece.textContent}`);
  }
  const inside = (part, card, name) => {
    const { paddingLeft, paddingRight } = getComputedStyle(card);
    if (box(part).left < box(card).left + parseFloat(paddingLeft) - 1 || box(part).right > box(card).right - parseFloat(paddingRight) + 1) faults.push(`${name} at the edge`);
  };
  for (const key of document.querySelectorAll('.sa-timetable .wk-lg')) inside(key.firstElementChild, key.closest('.sa-tt-body'), 'the key is');
  for (const facts of document.querySelectorAll('.sa-tt-summary-meta')) inside(facts, facts.parentElement, 'the facts are');
  const name = box(document.querySelector('.page-header h1'));
  const buttons = [...document.querySelectorAll('.page-header-right > .btn')].filter((button) => button.checkVisibility());
  if (!buttons.length) faults.push('the bar has no button');
  for (const button of buttons) {
    const at = box(button);
    if (at.left < 0 || at.right > innerWidth) faults.push(`cut: ${button.id}`);
    if (at.left < name.right && at.right > name.left) faults.push(`the name runs into ${button.id}`);
  }
  const titles = [...document.querySelectorAll('.sa-conv-title')];
  if (!titles.length) faults.push('no session in the list');
  for (const title of titles) if (title.scrollWidth > title.clientWidth + 1) faults.push(`cut: ${title.textContent}`);
  return faults;
}"""

EVERY_DAY = [f"{day} 17:00-18:15" for day in ("SUN", "MON", "TUE", "WED", "THU")]
LONG_NAME = "دراسات إسلامية: القيم والأخلاق الإسلامية في المجتمع المعاصر"
#: The shortest class, a class online on every day, another one that evening, and no time at all.
KEPT = [
    ("STAT201", "M28", "PROBABILITY AND STATISTICS FOR ENGINEERS", ["SUN 08:00-08:50"], []),
    ("GS104", "M17", "ENTREPRENEURSHIP", ["THU 19:00-20:40"], ["THU 19:00-20:40"]),
    ("ISLS101", "M46", LONG_NAME, ["MON 09:00-10:15", "WED 09:00-10:15"], []),
    ("ENGL102", "F31", "ENGLISH II", EVERY_DAY, EVERY_DAY),
    ("COE4991", "M1", "FIELD TRAINING", [], []),
]
ADDED = [
    ("ENGL214", "M35", [("SUN", "09:00", "10:00"), ("TUE", "09:00", "10:00")]),
    ("PHYS103", "F9", [("MON", "10:30", "12:10"), ("WED", "10:30", "12:10")]),
]


def _option(name: str, added: list) -> dict:
    return {
        "planner_options": [name],
        "scheduled_courses": len(added),
        "target_courses": 3,
        "total_credit_hours": 15,
        "courses": [{"course_code": code, "section": section} for code, section, _ in added],
        "meetings": [
            {"course_code": code, "section": section, "day": day, "start": start, "end": end}
            for code, section, classes in added
            for day, start, end in classes
        ],
        "unplaced_courses": [
            {
                "course_code": "CS211",
                "course_name": "ALGORITHMS AND DATA STRUCTURES",
                "reason": "No section for this course is recorded in our data. "
                "Check the registration portal.",
            }
        ],
    }


CARD = {
    "kind": KIND_TIMETABLE,
    "planning_term": "1448/1",
    "mode": "around_current",
    "baseline_kind": "REGISTERED",
    "credit_ceiling": 19,
    "must_take_courses": ["PHYS103"],
    "pinned_sections": [{"course_code": "ENGL214", "section_label": "M35"}],
    "baseline_sections": [
        {
            "course_code": code,
            "section": section,
            "course_name": name,
            "meetings": meetings,
            "online_meetings": online,
        }
        for code, section, name, meetings, online in KEPT
    ],
    "alternatives": [_option("A1", ADDED), _option("B1", ADDED[:1])],
}


class AdvisorTimetableTests(_Browsers):
    def _answer(self, words: str) -> str:
        """The address of a conversation that holds one answer: these words, and the card."""
        with live_server_paused(self.server_thread):
            # The list shows the whole title: a long one must not make it wider.
            talk = AdvisorConversation.objects.create(
                student_id=sp.SID,
                title="Which courses can I take next term, and which of them can wait a year?",
            )
            AdvisorMessage.objects.create(
                conversation=talk,
                role=AdvisorMessage.ROLE_ASSISTANT,
                content=words,
                presentation=normalise_presentation(CARD),
                status=AdvisorMessage.STATUS_COMPLETED,
            )
        return f"/student/advisor/?c={talk.pk}"

    def _open(self, path: str, language: str, fonts: str = "", **how):
        page = self._page(sp.SID, language, **how)
        # From the start, as on a machine that has no others: a week counts the letters of its
        # codes in the font it is drawn in.
        if fonts:
            page.add_init_script(fonts)
        self._go(page, path)
        expect(page.locator(".wk-grid")).to_have_count(3)
        page.evaluate("document.querySelectorAll('.sa-timetable details').forEach(d => d.open = 1)")
        return page

    def test_nothing_is_cut_at_any_width(self) -> None:
        # Each answer is in the other language than its page. The card's words are the page's, so
        # it runs the page's way.
        for language, words, way in (
            ("en", "هذه جداول مقترحة لك.", "ltr"),
            ("ar", "Two timetables.", "rtl"),
        ):
            path = self._answer(words)
            for fonts in ("", WIDE_FONTS):
                page = self._open(path, language, fonts)
                self.assertEqual(page.locator(".sa-timetable").get_attribute("dir"), way)
                # The catalogue writes its names in capitals. No page does.
                said = page.locator(".sa-timetable").inner_text()
                self.assertIn("Probability and Statistics for Engineers", said)
                self.assertNotRegex(said, "[A-Z]{9}")
                for width in WIDTHS:
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'} fonts"
                    with self.subTest(where):
                        page.set_viewport_size({"width": width, "height": 900})
                        page.wait_for_function(SETTLED, arg=width)
                        found = page.evaluate(WEEK_FAULTS, ".sa-timetable")
                        self.assertEqual(found, {"weeks": 3, "faults": []}, where)
                        self.assertEqual(page.evaluate(AROUND), [], where)
                        found = page.evaluate(LAYOUT, ".sa-timetable")
                        self.assertEqual(found["problems"], [], where)
                        self.assertGreater(found["lines"], 60, where)
        self.assertEqual(self.trouble, [])

    def test_every_word_can_be_read_in_both_themes(self) -> None:
        path = self._answer("Two timetables.")
        for theme in ("light", "dark"):
            found = self._open(path, "en", theme=theme).evaluate(UNREADABLE)
            self.assertGreater(found["checked"], 60, theme)
            weak = [said for said in found["weak"] if "wk-" in said or "sa-tt-" in said]
            self.assertEqual(weak, [], theme)
