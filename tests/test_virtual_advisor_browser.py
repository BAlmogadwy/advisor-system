"""The staff's own assistant in a real browser. These tests play the part of the model.

What only a browser shows: an answer stands with the evidence and the student it is about; the
students a search found are there before the model has written a word, and stay when it cannot be
reached; a new session ends a question that is still running; and nothing is cut at any width, in
English and Arabic and in fonts as wide as CI's, every control of a phone as large as a finger and
every text readable in light and dark. The people are made up; nothing leaves the machine.
"""

from __future__ import annotations

from unittest import mock

from django.core.cache import cache

from core.services.local_llm import LocalLLMError
from tests import student_planner_support as sp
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

VIEWS = "core.virtual_advisor_views."
PAGE = "/virtual-advisor/"
CHAT = "/ops/virtual-advisor/chat/"
#: The search that is read while the model writes.
READ = "/ops/virtual-advisor/tools/preview/"
WIDTHS = (1440, 1100, 820, 390, 360, 320)
PHONES = (390, 360, 320)
MODELS = ("sample-model-35b-instruct-2026", "sample-model-9b")
SEARCH = "Find students with 90+ hours and CS323 passed."
SAID = {
    "en": "**Two** things decide it:\n- STAT301 opens the project\n- The limit is 19 hours",
    "ar": "**أمران** يحددان ذلك:\n- يفتح STAT301 مشروع التخرج\n- الحد الأعلى 19 ساعة",
}
ASKED = {"en": "Will this student graduate on time?", "ar": "هل يتخرج هذا الطالب في موعده؟"}
NAMES = (
    "SAMPLE ABDULRAHMAN MOHAMMED AL-EXAMPLE",
    "Sample Al-Example",
    "طالبة للتجربة من الاختبارات",
)
RECORD = {"tool": "get_student_context", "ok": True, "gpa": 3.42, "note": "a-long-name-" * 9}
LOCKED = {"tool": "why_course_locked", "ok": True, "missing": ["STAT201"]}
NEW_TOOL = {"tool": "tool_of_tomorrow", "ok": True}
BROKEN = {"tool": "policy_lookup", "ok": False}


def found(count: int, rows: int) -> dict:
    """What the search of students gives back (core/services/virtual_advisor.py)."""
    return {
        "tool": "find_students",
        "ok": True,
        "filters": {
            "min_earned_credits": 90,
            "passed_courses": ["CS323"],
            "course_status_any": [{"course_code": "AI331", "statuses": ["passed", "studying"]}],
            "limit": 100,
        },
        "scope_applied": {"role": "STAFF", "scope": "own_area", "advisor_id": "9001"},
        "count": count,
        "returned": rows,
        "truncated": count > rows,
        "students": [
            {
                "student_id": 4778000 + at,
                "name": NAMES[at % len(NAMES)],
                "program": "SPT",
                "section": "M",
                "status": "active",
                "gpa": None if at == 1 else 4.5,
                "total_earned_credits": 139 - at,
                "current_registered_credits": 15,
                "advisor_id": "9001",
            }
            for at in range(rows)
        ],
    }


#: The words of the page itself: not the data, not the question and not its answer.
OWN_WORDS = """() => {
  const words = [];
  const walker = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const at = walker.currentNode.parentElement;
    if (!at.closest('bdi, pre, option, script, noscript, .va-bubble')) words.push(walker.currentNode.textContent);
  }
  for (const at of document.querySelectorAll('main *')) {
    for (const name of ['aria-label', 'title', 'placeholder', 'data-name']) words.push(at.getAttribute(name) || '');
  }
  return words.join(' ').match(/[A-Za-z]{2,}/g) || [];
}"""


class TheStaffsAssistantTests(_Browsers):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        #: What the model was asked, and what it gives back: words, or an exception.
        self.asked: list[dict] = []
        self.reply: dict | Exception = {}
        self.read_first: list[dict] = []
        self.health: dict = {"ok": True, "models": [{"id": name} for name in MODELS]}
        for name, act in (
            ("answer_virtual_advisor", self._answer),
            ("run_planned_tools", lambda question, scope: self.read_first),
            ("check_local_llm_health", lambda: dict(self.health)),
        ):
            patched = mock.patch(VIEWS + name, act)
            patched.start()
            self.addCleanup(patched.stop)

    def _answer(self, **asked) -> dict:
        self.asked.append(asked)
        if isinstance(self.reply, Exception):
            raise self.reply
        general = {"ok": True, "context_summary": {"mode": "general"}, "tool_results": []}
        return {**general, **self.reply}

    def _hold(self, page, address: str = CHAT) -> list:
        """The questions the model is still writing about, or the searches still running. They wait
        in the browser: the tests' server lets in one request at a time
        (tests/live_server_idle.py)."""
        held: list = []
        page.route(f"**{address}", lambda route: held.append(route))
        return held

    def _about_a_student(self, language: str = "en") -> dict:
        return {
            "answer": SAID[language],
            "context_summary": {
                "mode": "student",
                "student_id": sp.SID,
                "program": "SPT",
                "section": "M",
                "gpa": 3.42,
                "total_earned_credits": 86,
                "passed_count": 31,
                "studying_count": 5,
                "current_registration_count": 4,
                "remaining_requirement_count": 14,
                "recommendation_count": 6,
            },
            "verified_context": {"student": {"name": NAMES[0]}},
            "tool_results": [RECORD, LOCKED, NEW_TOOL, BROKEN],
        }

    def _open(self, language: str = "en", fonts: str = "", **how):
        page = self._page(self.people.admin, language, **how)
        if fonts:
            page.add_init_script(fonts)
        self._go(page, PAGE)
        # The page's script is there, and the model has answered.
        expect(page.locator("#vaModel option")).to_have_count(1 + len(MODELS))
        return page

    def _ask(self, page, question: str, answers: int = 1) -> None:
        page.locator("#vaQuestion").fill(question)
        page.locator("#vaQuestion").press("Enter")
        expect(page.locator(".va-message-assistant")).to_have_count(answers)

    def _for(self, page, student: int = sp.SID) -> None:
        """The student that the questions are about, on a desk."""
        page.locator("#vaStudentId").fill(str(student))

    def test_an_answer_stands_with_its_evidence_and_the_student_it_is_about(self) -> None:
        self.reply = self._about_a_student()
        page = self._open()
        facts, fields = page.locator("#vaContextSummary"), page.locator("#vaStudentFields")
        expect(page.locator("#vaEvidence")).to_be_hidden()
        self._for(page)
        page.locator("#vaModel").select_option(MODELS[1], force=True)
        self._ask(page, ASKED["en"])
        answer = page.locator(".va-message-assistant .sa-body")
        expect(answer.locator("strong")).to_have_text("Two")
        expect(answer.locator("li")).to_have_text(
            ["STAT301 opens the project", "The limit is 19 hours"]
        )
        expect(page.locator("#vaQuestion")).to_be_focused()

        expect(page.locator("#vaWhoName")).to_have_text("Sample Abdulrahman Mohammed Al-Example")
        expect(page.locator("#vaWhoLine bdi")).to_have_text([str(sp.SID), "SPT", "M"])
        expect(fields).to_be_hidden()
        self.assertEqual(
            facts.locator("div").all_inner_texts(),
            [
                "GPA\n3.42",
                "Earned hours\n86",
                "Passed courses\n31",
                "Registered this term\n4",
                "Remaining requirements\n14",
                "Recommended courses\n6",
                f"Planned term\nTerm {self.asked[0]['term']}, {self.asked[0]['academic_year']}",
            ],
        )
        # Each that answered, by its name, and what it gave behind it. One that failed is no evidence.
        expect(page.locator("#vaEvidenceCount")).to_have_text("3")
        tools = page.locator("#vaToolResults summary")
        expect(tools).to_have_text(
            ["Academic record", "Why a course is locked", "tool_of_tomorrow"]
        )
        tools.nth(1).click()
        expect(page.locator("#vaToolResults pre").nth(1)).to_contain_text('"STAT201"')
        expect(page.locator("#vaDownload")).to_be_hidden()

        self._ask(page, "And with 15 hours?", answers=2)
        first, second = self.asked
        self.assertEqual(first["principal"].student_id, sp.SID)
        self.assertEqual((first["history"], first["model"]), ([], MODELS[1]))
        self.assertEqual(
            second["history"],
            [
                {"role": "user", "content": ASKED["en"]},
                {"role": "assistant", "content": SAID["en"]},
            ],
        )

        page.locator("#vaChange").click()
        expect(page.locator("#vaStudentId")).to_be_focused()
        expect(page.locator("#vaStudentId")).to_have_value(str(sp.SID))
        page.locator("#vaClear").click()
        expect(page.locator(".va-message")).to_have_count(0)
        expect(page.locator("#vaEmpty")).to_be_visible()
        expect(page.locator("#vaEvidence")).to_be_hidden()
        self._ask(page, "A new one")
        self.assertEqual(self.asked[-1]["history"], [])
        self.assertEqual(self.trouble, [])

    def test_the_students_of_a_search_are_there_before_the_answer(self) -> None:
        self.read_first = [found(42, 3)]
        self.reply = {"answer": "42 students match.", "tool_results": [found(3, 3)]}
        page = self._open()
        held = self._hold(page)
        page.locator("#vaQuestion").fill(SEARCH)
        page.locator("#vaSend").click()
        table = page.locator(".sa-thinking-message .va-found")
        expect(table.locator("tbody tr")).to_have_count(3)
        self.assertEqual(
            table.locator("dl > div").all_inner_texts(),
            [
                "Matched\n42",
                "Shown\n3",
                "Earned hours, at least\n90",
                "Passed\nCS323",
                "Passed or studying\nAI331",
                "Scope\nAdvisor 9001",
            ],
        )
        expect(table.locator("tbody tr").nth(1).locator("td")).to_have_text(
            ["4778001", "Sample Al-Example", "SPT M", "–", "138", "15", "9001"]
        )
        expect(page.locator("#vaSend")).to_be_disabled()
        # Sent once, however often the key is pressed.
        page.locator("#vaQuestion").fill("Another")
        page.locator("#vaQuestion").press("Enter")
        expect(page.locator(".va-message-user")).to_have_count(1)

        held[0].continue_()
        expect(page.locator(".va-message-assistant .sa-body")).to_have_text("42 students match.")
        # The answer's own evidence takes the place of what was read first.
        expect(page.locator(".va-found")).to_have_count(1)
        expect(page.locator(".va-found dl > div").first).to_have_text("Matched3")
        expect(page.locator("#vaSend")).to_be_enabled()
        self.assertEqual([one["question"] for one in self.asked], [SEARCH])
        with page.expect_download() as download:
            page.locator("#vaDownloadResults").click()
        self.assertEqual(download.value.suggested_filename, "virtual-advisor-results.csv")
        lines = download.value.path().read_text(encoding="utf-8").split("\n")
        self.assertEqual(
            lines[:2],
            [
                "student_id,name,program,section,status,gpa,"
                "total_earned_credits,current_registered_credits,advisor_id",
                f"4778000,{NAMES[0]},SPT,M,active,4.5,139,15,9001",
            ],
        )
        self.assertEqual(len(lines), 4)
        self.assertEqual(self.trouble, [])

    def test_a_model_that_is_away_is_said_and_the_students_stay(self) -> None:
        away = "local is not reachable (ConnectionRefusedError)."
        self.health = {"ok": False, "error": away, "models": []}
        self.read_first = [found(0, 0)]
        self.reply = LocalLLMError(away)
        page = self._page(self.people.admin, viewport={"width": 1100, "height": 560})
        self._go(page, PAGE)
        expect(page.locator("#vaNoModel")).to_contain_text(away)
        expect(page.locator("#vaStatus")).to_have_text("Not reachable")
        # Whether the search or the model is the first to come back.
        for answers, late in enumerate((CHAT, READ), 1):
            held = self._hold(page, late)
            page.locator("#vaQuestion").fill(SEARCH)
            page.locator("#vaQuestion").press("Enter")
            last = page.locator(".va-message").last
            said, students = last.locator(".sa-error"), last.locator(".va-found")
            expect(students if late == CHAT else said).to_be_visible()
            held.pop().continue_()
            expect(said).to_have_text(away)
            expect(students).to_contain_text("No verified student matches this search.")
            expect(students).to_be_in_viewport(ratio=1)
            expect(page.locator(".va-message-assistant")).to_have_count(answers)
            expect(page.locator("#vaDownload")).to_be_hidden()
            page.unroute(f"**{late}")
        self.assertEqual(self.trouble, [f"503: {CHAT}"] * 2)
        self.health = {"ok": True, "models": [{"id": MODELS[0]}]}
        page.locator("#vaTryModel").click()
        expect(page.locator("#vaNoModel")).to_be_hidden()
        expect(page.locator("#vaStatus")).to_have_text("1 model")

    def test_a_late_search_takes_the_place_of_no_answer(self) -> None:
        """Neither of the answer to its own question, nor of what was asked after it."""
        self.read_first = [found(42, 3)]
        self.reply = {"answer": "3 students match.", "tool_results": [found(3, 3)]}
        page = self._open()
        held = self._hold(page, READ)
        self._ask(page, SEARCH)
        matched = page.locator(".va-found dl > div:first-child")
        expect(matched).to_have_text(["Matched3"])
        self.reply = LocalLLMError("local is not reachable (ConnectionRefusedError).")
        self._ask(page, SEARCH, answers=2)
        self.reply = {"answer": "No tool was needed."}
        self._ask(page, "And now?", answers=3)
        no_tool = "The last answer needed no data tool."
        expect(page.locator("#vaToolResults")).to_have_text(no_tool)
        self.assertEqual(len(held), 3)
        for search in held:
            with page.expect_response(f"**{READ}"):
                search.continue_()
        page.evaluate("() => new Promise(done => setTimeout(done, 100))")
        expect(matched).to_have_text(["Matched3"])
        expect(page.locator("#vaToolResults")).to_have_text(no_tool)
        self.assertEqual(self.trouble, [f"503: {CHAT}"])

    def test_a_new_session_ends_the_question_that_is_running(self) -> None:
        self.reply = self._about_a_student()
        page = self._open()
        held = self._hold(page)
        self._for(page)
        page.locator("#vaQuestion").fill(ASKED["en"])
        # Its search is over then, and only the answer is still being written.
        with page.expect_request_finished(lambda request: READ in request.url):
            page.locator("#vaQuestion").press("Enter")
        expect(page.locator(".sa-thinking-message")).to_have_count(1)
        page.locator("#vaClear").click()
        expect(page.locator("#vaSend")).to_be_enabled()
        self.assertEqual(len(held), 1)
        page.unroute(f"**{CHAT}")
        self.reply = {"answer": "The second one."}
        self._ask(page, "A second one")
        expect(page.locator(".va-message-assistant")).to_have_text("The second one.")
        expect(page.locator(".va-message-user")).to_have_count(1)
        expect(page.locator("#vaWho")).to_be_hidden()
        expect(page.locator("#vaToolResults")).to_have_text("The last answer needed no data tool.")
        # Given up by the page itself, and nothing else.
        self.assertEqual(len(self.trouble), 1, self.trouble)
        self.assertIn(f"{CHAT} net::ERR_ABORTED", self.trouble[0])

    def test_the_panel_of_a_phone_opens_over_the_conversation(self) -> None:
        page = self._open(viewport=PHONE, touch=True)
        opener, panel = page.locator("#vaPanelOpen"), page.locator("#vaPanel")
        expect(panel).to_be_hidden()
        expect(opener).to_have_text("Student: none")
        opener.click()
        expect(page.locator("#vaStudentId")).to_be_focused()
        page.keyboard.type(str(sp.SID))
        page.keyboard.press("Enter")
        expect(panel).to_be_hidden()
        expect(page.locator("#vaQuestion")).to_be_focused()
        expect(opener).to_have_text(f"Student: {sp.SID}")
        for leave in (
            lambda: page.keyboard.press("Escape"),
            lambda: page.locator("#vaPanelClose").click(),
            lambda: page.locator("#vaPanelBack").click(position={"x": 8, "y": 300}),
        ):
            opener.click()
            expect(page.locator("#vaPanelClose")).to_be_focused()
            leave()
            expect(panel).to_be_hidden()
            expect(opener).to_be_focused()
        # The way to a new session is at the thumb, once there is one to leave.
        expect(page.locator("#vaClear")).to_be_hidden()
        expect(page.locator("#vaClearHere")).to_be_hidden()
        self.reply = {"answer": "Yes."}
        self._ask(page, "Is this right?")
        page.locator("#vaClearHere").click()
        expect(page.locator(".va-message")).to_have_count(0)
        self.assertEqual(self.trouble, [])

    def _full(self, language: str = "en", fonts: str = "", **how):
        """A page with all that it can hold: a search, an answer about a student, every fold open."""
        cache.clear()
        page = self._open(language, fonts, **how)
        self.reply = {"answer": SAID[language], "tool_results": [found(42, 5)]}
        self._ask(page, SEARCH)
        self.reply = self._about_a_student(language)
        self.reply["tool_results"].append(found(2, 2))
        page.evaluate(
            "id => { const at = document.querySelector('#vaStudentId'); at.value = id;"
            " at.dispatchEvent(new Event('input', { bubbles: true })); }",
            str(sp.SID),
        )
        self._ask(page, ASKED[language], answers=2)
        page.evaluate(
            "document.querySelectorAll('.va-panel details').forEach((d) => { d.open = true; })"
        )
        page.add_style_tag(content=STILL)
        return page

    def _measure(self, page, part: str, least: int, width: int, where: str) -> None:
        seen = page.evaluate(LAYOUT, part)
        self.assertEqual(seen["problems"], [], f"{where}, {part}")
        self.assertGreaterEqual(seen["lines"], least, f"{where}, {part}")
        if width in PHONES:
            self.assertEqual(page.evaluate(SMALL_TARGETS, part), [], f"{where}, {part}")

    def test_nothing_is_cut_at_any_width_and_a_finger_finds_every_control(self) -> None:
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._full(language, fonts)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'}"
                    with self.subTest(where):
                        for part, least in (
                            (".page-header", 1),
                            ("#vaMessages", 60),
                            (".va-foot", 2 if width <= 1024 else 4),
                        ):
                            self._measure(page, part, least, width, where)
                        if width <= 1024:
                            page.locator("#vaPanelOpen").click()
                        self._measure(page, "#vaPanel", 30, width, where)
                        if width <= 1024:
                            page.locator("#vaPanelClose").click()
                page.locator("#vaChange").evaluate("(at) => at.click()")
                with self.subTest(f"{language}: the fields, and no English in the Arabic page"):
                    page.evaluate("document.querySelector('#vaPanelOpen').click()")
                    self._measure(page, "#vaPanel", 30, 320, language)
                    if language == "ar":
                        # CSV is the name of the file's kind in both languages.
                        self.assertEqual(sorted(set(page.evaluate(OWN_WORDS))), ["CSV"])
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for viewport in (DESK, PHONE):
            for theme in ("light", "dark"):
                where = f"{theme}, {viewport['width']} px"
                page = self._full(theme=theme, viewport=viewport)
                self.health = {"ok": False, "error": "The model is away.", "models": []}
                page.evaluate("document.querySelector('#vaRefreshModels').click()")
                expect(page.locator("#vaNoModel")).to_be_visible()
                if viewport is PHONE:
                    page.locator("#vaPanelOpen").click()
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 90, where)
                self.assertEqual(seen["weak"], [], where)
                self.health = {"ok": True, "models": [{"id": name} for name in MODELS]}
        self.assertEqual(self.trouble, [])
