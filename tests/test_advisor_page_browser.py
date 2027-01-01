"""The student's virtual assistant in a real browser: one conversation with every kind of answer.

An answer in words with its sources, a path to graduation, an answer that stops short, a case a
person has replied to and a question that failed stand under each other, with all that folds opened.
Nothing is cut or runs off the page at any width, in English and Arabic and in fonts as wide as
CI's; on a phone every control is as large as a finger; every text can be read in light and dark.
The timetables of an answer have a file of their own (test_advisor_timetable_browser.py). The
student is made up (tests/student_planner_support.py) and nothing leaves the machine.
"""

from __future__ import annotations

from core.models import (
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorMessage,
    AdvisorMessageCitation,
)
from core.services.advisor_presentations import KIND_GRADUATION, normalise_presentation
from tests import student_planner_support as sp
from tests.live_server_idle import live_server_paused
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    DESK,
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

WIDTHS = (1440, 1100, 820, 390, 360, 320)
PHONES = (390, 360, 320)
#: The bar, the conversation and the foot, with the lines of text each has at least. The foot of a
#: phone is a field and a sign.
PARTS = ((".page-header", 1), ("#saMessages", 60), (".va-foot", 0))
GUIDE = "دليل الطالب للائحة الدراسة والاختبارات"
STOPPED = AdvisorMessage.STATUS_ABSTAINED

WORDS = {
    "en": (
        "You can take three courses in 1448/2.\n\n**What is open to you**\n"
        "- CS2112 Algorithms and data structures, 4 hours\n- STAT307 Regression analysis, 3 hours\n\n"
        "The limit is 19 hours a term «p. 23 [TU.LOAD.SEMESTER_RANGE]»."
    ),
    "ar": (
        "الحد الأعلى للانسحاب خمسة مقررات طوال مدة الدراسة «ص 23 [TU.LOAD.SEMESTER_RANGE]».\n\n"
        "**ما يترتب على الانسحاب**\n- يبقى المقرر CS211 في سجلك برمز W.\n- لا يدخل في المعدل التراكمي."
    ),
}
NEEDS = [("SP211", "SP201"), ("SP302", "SP211"), ("SP471", "SP302")]
PATH = {
    "kind": KIND_GRADUATION,
    "program": "SPX",
    "planning_term": "1448/1",
    "simulation_completed": False,
    "lower_bound_terms_including_planning_baseline": 3,
    "max_credits_per_term": 18,
    "band_labels": {
        "0": "Completed before the scenario",
        "1": "Planning baseline 1448/1",
        "2": "Projected 1448/2",
        "3": "Projected 1449/1",
    },
    "graph": {
        "items": [{"course_code": a, "prerequisite_course_code": b} for a, b in NEEDS],
        "termOf": {"SP201": 0, "SP211": 1, "STAT201": 1, "SP302": 2, "SP471": 3},
        "nameOf": {
            "SP211": "DATA MINING AND KNOWLEDGE DISCOVERY",
            "STAT201": "PROBABILITY AND STATISTICS FOR ENGINEERS",
            "SP302": "SOFTWARE MODELLING AND ANALYSIS",
            "SP471": "GRADUATION PROJECT I",
        },
        "statusOf": {
            "SP201": "passed",
            "SP211": "studying",
            "STAT201": "studying",
            "SP302": "open",
            "SP471": "open",
        },
        "extraNodes": ["SP201", "SP211", "STAT201", "SP302", "SP471"],
    },
    "unresolved_requirements": [
        {
            "code": "SP492",
            "name": "GRADUATION PROJECT II",
            "missing_prerequisites": ["MATH204"],
            "credit_hour_gate": {"required": 147, "remaining": 7},
        }
    ],
    "noncompletion_current_courses": [{"code": "SP211"}],
    "read_only": False,
}
#: Everything that folds is open, and so is what would go to a person.
OPEN = """() => {
  document.querySelectorAll('.sa-main details').forEach((part) => { part.open = true; });
  document.querySelector('.is-prominent .sa-escalate-btn').click();
}"""


class TheStudentsAssistantTests(_Browsers):
    def _talk(self, language: str) -> str:
        """The address of a conversation with one answer of every kind."""
        with live_server_paused(self.server_thread):
            AdvisorConversation.objects.filter(student_id=sp.SID).delete()
            talk = AdvisorConversation.objects.create(
                student_id=sp.SID,
                title="Which courses can I take next term, and which of them can wait a year?",
            )
            AdvisorConversation.objects.create(student_id=sp.SID, title="ما الحد الأعلى للانسحاب؟")
            self._turn(talk, "What can I take next term?", WORDS[language], sources=True)
            self._turn(talk, "When would I graduate with these?", "In three terms.", PATH)
            replied = self._turn(
                talk, "My GPA fell below 2. What now?", "Ask your advisor.", status=STOPPED
            )
            AdvisorEscalation.objects.create(
                conversation=talk,
                source_message=replied,
                student_id=sp.SID,
                reason_code=AdvisorEscalation.Reason.PROHIBITED_FOR_DECISION,
                status=AdvisorEscalation.Status.RESOLVED,
                generated_summary="s",
                evidence_snapshot={"question": "q"},
                resolution_message="Come on Sunday before 11:00, room 3-214.\nBring your plan.",
            )
            self._turn(
                talk,
                "Two offices gave me two answers about the summer term. Which one is right?",
                "The regulations I hold do not settle this.",
                status=STOPPED,
            )
            AdvisorMessage.objects.create(
                conversation=talk,
                role=AdvisorMessage.ROLE_STUDENT,
                content="And what is the limit for a whole term?",
                status=AdvisorMessage.STATUS_FAILED,
                sequence=9,
                idempotency_key="failed",
            )
        return f"/student/advisor/?c={talk.pk}"

    def _turn(
        self,
        talk: AdvisorConversation,
        asked: str,
        answer: str,
        card: dict | None = None,
        *,
        status: str = AdvisorMessage.STATUS_COMPLETED,
        sources: bool = False,
    ) -> AdvisorMessage:
        """A question and its answer, as the service stores them."""
        at = talk.messages.count() + 1
        question = AdvisorMessage.objects.create(
            conversation=talk,
            role=AdvisorMessage.ROLE_STUDENT,
            content=asked,
            status=AdvisorMessage.STATUS_COMPLETED,
            sequence=at,
            idempotency_key=f"turn-{at}",
        )
        reply = AdvisorMessage.objects.create(
            conversation=talk,
            role=AdvisorMessage.ROLE_ASSISTANT,
            in_reply_to=question,
            content=answer,
            status=status,
            sequence=at + 1,
            presentation=normalise_presentation(card) if card else {},
            final_disposition="ABSTAIN" if status == STOPPED else "",
            reason_codes=["PROHIBITED_FOR_DECISION"] if status == STOPPED else [],
        )
        if sources:
            AdvisorMessageCitation.objects.create(
                message=reply,
                policy_id="TU.LOAD.SEMESTER_RANGE",
                document_title=GUIDE,
                edition="1447",
                page="23",
                authority_status="AUTHORITY_APPROVED",
                validation_status=AdvisorMessageCitation.VALID,
                source_version_hash="h",
            )
        return reply

    def _open(self, path: str, language: str = "en", fonts: str = "", **how):
        page = self._page(sp.SID, language, **how)
        if fonts:
            page.add_init_script(fonts)
        self._go(page, path)
        expect(page.locator(".va-message-assistant")).to_have_count(4)
        page.evaluate(OPEN)
        expect(page.locator(".sa-preview")).to_be_visible()
        return page

    def test_nothing_is_cut_at_any_width_and_a_finger_finds_every_control(self) -> None:
        for language in ("en", "ar"):
            path = self._talk(language)
            for fonts in ("", WIDE_FONTS):
                page = self._open(path, language, fonts)
                page.add_style_tag(content=STILL)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'}"
                    with self.subTest(where):
                        # Each by itself: the conversation scrolls by behind the foot.
                        for part, least in PARTS:
                            found = page.evaluate(LAYOUT, part)
                            self.assertEqual(found["problems"], [], f"{where}, {part}")
                            self.assertGreaterEqual(found["lines"], least, f"{where}, {part}")
                        small = page.evaluate(SMALL_TARGETS, "main") if width in PHONES else []
                        self.assertEqual(small, [], where)
        self.assertEqual(self.trouble, [])

    def test_the_sessions_of_a_phone_are_whole_and_a_finger_finds_them(self) -> None:
        for language in ("en", "ar"):
            path = self._talk(language)
            for fonts in ("", WIDE_FONTS):
                page = self._open(path, language, fonts, viewport=PHONE, touch=True)
                page.locator("#saHistoryToggle").click()
                expect(page.locator(".sa-conv")).to_have_count(2)
                expect(page.locator("#saHistoryClose")).to_be_focused()
                for width in PHONES:
                    page.set_viewport_size({"width": width, "height": 740})
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'}"
                    with self.subTest(where):
                        found = page.evaluate(LAYOUT, "#saConversationDrawer")
                        self.assertEqual(found["problems"], [], where)
                        self.assertGreater(found["lines"], 4, where)
                        small = page.evaluate(SMALL_TARGETS, "#saConversationDrawer")
                        self.assertEqual(small, [], where)
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        path = self._talk("en")
        for viewport in (DESK, PHONE):
            for theme in ("light", "dark"):
                where = f"{theme}, {viewport['width']} px"
                page = self._open(path, theme=theme, viewport=viewport)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 60, where)
                self.assertEqual(seen["weak"], [], where)
        self.assertEqual(self.trouble, [])
