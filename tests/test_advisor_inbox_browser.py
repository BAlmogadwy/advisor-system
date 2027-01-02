"""The escalated cases in a real browser: the list with a case beside it, and a case on its page.

What only a browser shows: a case opens beside the list and is answered there; what is said after
an action, and that words written in the other field outlive it; a refusal stands at its field with
the words still in it; the moves of a case on the keyboard; the list without scripts; and nothing is
cut at any width, in English and Arabic and in fonts as wide as CI's, every control of a phone as
large as a finger and every text readable in light and dark. The people are made up.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from core.models import (
    AcademicAdvisor,
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorEscalationEvent,
    AdvisorMessage,
    FinalDisposition,
    Student,
)
from core.services.advisor_outcome import ReasonCode
from tests import student_planner_support as sp
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    PHONE,
    SMALL_TARGETS,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

LIST = "/ops/advisor-cases/"
COMPUTER = {"width": 1440, "height": 900}
WIDTHS = (1440, 1100, 820, 390, 360, 320)
PHONES = (390, 360, 320)
#: What this browser keeps of things that were begun (takeBegun, shared-utils.js).
KEPT = "Object.keys(sessionStorage).filter((name) => name.startsWith('begun:'))"
Kind = AdvisorEscalationEvent.Kind
Status = AdvisorEscalation.Status
LINK = "https://portal.example/" + "registration" * 7
NAME = "SAMPLE ABDULRAHMAN MOHAMMED AL-EXAMPLE"
LONG = (
    "Two offices gave me two answers about the summer term. The registrar says nine hours, the"
    " college says six, and my training office says none at all while I train. Which is right, and"
    " whom do I ask for a paper that says so? " + LINK
)
ARABIC = "هل أقدر أنسحب من CS103 بعد الأسبوع الثامن؟ موعد المحاضرة 09:00-10:15."
ANSWER = (
    "The limit is **two** withdrawals.\n\nA person has to decide:\n"
    "- whether the eighth week still counts\n- whether CS103 may be left"
)
SOURCES = [
    {
        "policy_id": "TU.WITHDRAWAL.MAXIMUM",
        "document_title": "دليل الطالب",
        "edition": "1447",
        "page": "24",
    },
    {
        "policy_id": "TU.LOAD.FINAL.TERM.OF.THE.PLAN",
        "document_title": "Study and Examination Regulations of the University",
        "edition": "1445",
        "page": "14",
    },
]
MISSING = [
    {"code": "WITHDRAWAL_HISTORY_OF_THE_STUDENT", "label_ar": "سجل الانسحاب السابق"},
]

#: The words of the page itself: not the data, and not what somebody wrote.
OWN_WORDS = """(part) => {
  const words = [], written = 'bdi, option, script, .ai-question, .ai-their p, .ai-words, .ai-kept, textarea';
  for (const root of document.querySelectorAll(part)) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      if (!walker.currentNode.parentElement.closest(written)) words.push(walker.currentNode.textContent);
    }
    for (const at of root.querySelectorAll('*')) {
      for (const name of ['aria-label', 'title', 'placeholder', 'data-said']) words.push(at.getAttribute(name) || '');
    }
  }
  return words.join(' ').match(/[A-Za-z]{2,}/g) || [];
}"""


class TheEscalatedCasesTests(_Browsers):
    def setUp(self) -> None:
        super().setUp()
        Student.objects.filter(student_id=sp.SID).update(name=NAME)
        Student.objects.filter(student_id=sp.OTHER_SID).update(name="طالبة للتجربة من الاختبارات")
        for number, name in (
            ("9001", "DR SAMPLE ABDULMOHSEN AL-ADVISOR"),
            ("9002", "د. مرشدة أكاديمية للتجربة"),
        ):
            AcademicAdvisor.objects.update_or_create(
                advisor_id=number,
                defaults={"full_name": name, "email": f"{number}@example.test", "department": "S"},
            )

    def _case(self, question: str = "May I withdraw now?", days: int = 0, **fields):
        """A case as the student's page opens it (core/services/advisor_escalation.py)."""
        sid = fields.pop("sid", sp.SID)
        evidence = {
            "question": question,
            "assistant_answer": "Your advisor decides this.",
            "final_disposition": FinalDisposition.ABSTAIN,
            "reason_codes": [ReasonCode.PROHIBITED_FOR_DECISION],
            "citations": [],
            "missing_information": [],
            **fields.pop("evidence", {}),
        }
        conversation = AdvisorConversation.objects.create(student_id=sid)
        asked = AdvisorMessage.objects.create(
            conversation=conversation, role=AdvisorMessage.ROLE_STUDENT, content=question
        )
        answered = AdvisorMessage.objects.create(
            conversation=conversation,
            role=AdvisorMessage.ROLE_ASSISTANT,
            in_reply_to=asked,
            content=evidence["assistant_answer"],
            final_disposition=FinalDisposition.ABSTAIN,
        )
        case = AdvisorEscalation.objects.create(
            conversation=conversation,
            source_message=answered,
            student_id=sid,
            evidence_snapshot=evidence,
            **{"reason_code": ReasonCode.PROHIBITED_FOR_DECISION, **fields},
        )
        came = timezone.now() - timedelta(days=days)
        AdvisorEscalation.objects.filter(pk=case.pk).update(created_at=came)
        case.events.create(kind=Kind.OPENED, actor_label="")
        return case

    def _full_case(self, **fields):
        """A case with all that it can hold."""
        case = self._case(
            LONG,
            3,
            student_note="I have a job offer. " + LINK,
            adviser_notes="Asked the registrar on Sunday.\n\n" + LINK,
            resolution_message="21 hours in the final term need the college’s approval.",
            generated_summary="The student asks: " + LONG,
            evidence={
                "assistant_answer": ANSWER,
                "citations": SOURCES,
                "missing_information": MISSING,
                "reason_codes": [
                    ReasonCode.PROHIBITED_FOR_DECISION,
                    ReasonCode.STUDENT_DATA_MISSING,
                ],
            },
            **{"status": Status.NEEDS_INFORMATION, "assigned_adviser_id": "9002", **fields},
        )
        for kind, moved in (
            (Kind.VIEWED, {}),
            (Kind.ASSIGNED, {"from_status": Status.OPEN, "to_status": Status.ASSIGNED}),
            (Kind.NOTE_ADDED, {}),
            (
                Kind.STATUS_CHANGED,
                {"from_status": Status.ASSIGNED, "to_status": Status.NEEDS_INFORMATION},
            ),
        ):
            case.events.create(kind=kind, actor_label="9001", **moved)
        return case

    def _kinds(self, case) -> list[str]:
        return self._db(
            lambda: list(case.events.order_by("created_at").values_list("kind", flat=True))
        )

    def _now(self, case) -> AdvisorEscalation:
        return self._db(lambda: AdvisorEscalation.objects.get(pk=case.pk))

    def test_a_case_opens_beside_the_list_and_is_answered_there(self) -> None:
        first = self._case("The first one?")
        second = self._case(
            "The second one?",
            status=Status.ASSIGNED,
            assigned_adviser_id="9001",
            evidence={"assistant_answer": ANSWER},
        )
        page = self._page(self.people.advisor, viewport=COMPUTER)
        self._go(page, LIST)
        panel = page.locator("#aiSide")
        # The newest stands there by itself, and nobody has opened it.
        expect(panel.locator(".ai-question")).to_have_text("The second one?")
        expect(panel.locator(".ai-words strong")).to_have_text("two")
        expect(panel.locator(".ai-words li")).to_have_count(2)
        expect(panel.locator("#aiWith")).to_have_text("You")
        # Its menu works there as on the page, and Escape leaves the menu, not the case.
        panel.locator("#aiMore").click()
        expect(panel.get_by_role("menuitem")).to_have_count(2)
        page.keyboard.press("Escape")
        expect(panel.locator("#aiMoves")).to_be_hidden()
        expect(panel.locator("#aiMore")).to_be_focused()
        self.assertEqual(self._kinds(second), [Kind.OPENED])

        page.locator(f'[data-ref="{first.reference}"] .ai-asked p').click()
        expect(panel.locator(".ai-question")).to_have_text("The first one?")
        expect(panel.locator("#aiWith")).to_have_text("Nobody yet")
        self.assertEqual(self._kinds(first), [Kind.OPENED, Kind.VIEWED])

        # Taken from the panel: the list, the panel and the tabs say so, and words begun in
        # the two fields are still there.
        panel.locator("#ai-reply").fill("Come on Sunday.")
        panel.locator("#aiNotePart > summary").click()
        panel.locator("#ai-note").fill("Ask the registrar.")
        panel.locator('[data-ai-action="assign_to_me"]').click()
        expect(page.locator(".ux-toast-title")).to_have_text("Assigned to you")
        expect(panel.locator("#aiWith")).to_have_text("You")
        expect(page.locator(f'[data-ref="{first.reference}"] .pill-status')).to_have_text(
            "Assigned"
        )
        expect(panel.locator("#ai-reply")).to_have_value("Come on Sunday.")
        expect(panel.locator("#ai-note")).to_have_value("Ask the registrar.")
        self.assertEqual(self._now(first).assigned_adviser_id, "9001")

        # Now it may be resolved, with the reply as it stands there.
        panel.locator('[data-ai-status="RESOLVED"]').click()
        expect(page.locator(f'[data-ref="{first.reference}"] .pill-status')).to_have_text(
            "Resolved"
        )
        now = self._now(first)
        self.assertEqual((now.status, now.resolution_message), (Status.RESOLVED, "Come on Sunday."))
        self.assertEqual(now.adviser_notes, "")
        expect(panel.locator("#ai-note")).to_have_value("Ask the registrar.")
        panel.locator('[data-ai-action="add_note"]').click()
        expect(panel.locator("#aiKept")).to_have_text("Ask the registrar.")
        now = self._now(first)
        self.assertEqual(now.resolution_message, "Come on Sunday.")
        self.assertIn("Ask the registrar.", now.adviser_notes)

        panel.get_by_role("link", name="Open the case").click()
        expect(page.locator("h1")).to_have_text(first.reference)
        self.assertEqual(self.trouble, [])

    def test_words_begun_on_one_case_are_there_after_another_is_answered(self) -> None:
        """The list is read again then, and when it is narrowed."""
        mine = {"status": Status.ASSIGNED, "assigned_adviser_id": "9001"}
        first, second = self._case("The first one?", **mine), self._case("The second one?", **mine)
        page = self._page(self.people.advisor, viewport=COMPUTER)
        self._go(page, LIST)
        panel = page.locator("#aiSide")

        def look_at(case, question: str) -> None:
            page.locator(f'[data-ref="{case.reference}"] .ai-asked p').click()
            expect(panel.locator(".ai-question")).to_have_text(question)

        def begun() -> None:
            look_at(first, "The first one?")
            expect(panel.locator("#ai-reply")).to_have_value("Come on Sunday, and bring")
            expect(panel.locator("#ai-note")).to_have_value("Ask the registrar.")

        look_at(first, "The first one?")
        panel.locator("#ai-reply").fill("Come on Sunday, and bring")
        panel.locator("#aiNotePart > summary").click()
        panel.locator("#ai-note").fill("Ask the registrar.")
        look_at(second, "The second one?")
        panel.locator("#ai-reply").fill("Yes, until Thursday.")
        panel.locator('[data-ai-status="RESOLVED"]').click()
        expect(page.locator(".ux-toast-title")).to_have_text("Case resolved")
        begun()
        # What was sent is not begun any more, and nothing of the first was saved.
        look_at(second, "The second one?")
        expect(panel.locator("#ai-reply")).to_have_value("Yes, until Thursday.")
        self.assertEqual(self._now(first).resolution_message, "")
        # Any other way to the same list brings them back as well, once.
        page.reload()
        begun()
        panel.locator("#ai-reply").fill("")
        panel.locator("#ai-note").fill("")
        page.reload()
        look_at(first, "The first one?")
        expect(panel.locator("#ai-reply")).to_have_value("")
        self.assertEqual(page.evaluate(KEPT), [])
        self.assertEqual(self.trouble, [])

    def test_words_begun_do_not_cover_a_colleagues_and_do_not_outlive_the_visit(self) -> None:
        mine = {"status": Status.ASSIGNED, "assigned_adviser_id": "9001"}
        case = self._case("The first one?", **mine)
        page = self._page(self.people.advisor, viewport=COMPUTER)
        self._go(page, LIST)
        panel = page.locator("#aiSide")
        reply, note = panel.locator("#ai-reply"), panel.locator("#ai-note")

        def write() -> None:
            reply.fill("Come on Sunday.")
            if not panel.locator("#aiNotePart").evaluate("(fold) => fold.open"):
                panel.locator("#aiNotePart > summary").click()
            note.fill("Ask the registrar.")

        # Somebody else saved a reply before this one was sent: theirs is what stands there.
        write()
        self._db(
            lambda: AdvisorEscalation.objects.filter(pk=case.pk).update(
                resolution_message="Saved by a colleague."
            )
        )
        page.reload()
        expect(note).to_have_value("Ask the registrar.")
        expect(reply).to_have_value("Saved by a colleague.")

        # Signing out clears them, whoever signs in here next.
        write()
        page.evaluate("leaveBegun('people', { somebody: { at: Date.now() } })")
        page.locator("#accountMenu > summary").click()
        page.locator(".s-usr-logout").click()
        expect(page.locator("#id_username")).to_be_visible()
        page.wait_for_function(f"{KEPT}.length === 0")
        self.assertEqual(self.trouble, [])

    def test_a_pressed_row_opens_beside_the_list_or_where_there_is_no_room_its_page(self) -> None:
        first = self._case("The first one?")
        self._case("The second one?")
        row = f'tr[data-ref="{first.reference}"]'
        # At 1100 px the rows are blocks, as on a phone, and the panel still has its place.
        page = self._page(self.people.advisor, viewport={"width": 1100, "height": 900})
        self._go(page, LIST)
        expect(page.locator("#aiSide .ai-question")).to_have_text("The second one?")
        box = page.locator(row).bounding_box()
        for share in (0.2, 0.5, 0.9):
            page.mouse.click(box["x"] + box["width"] * share, box["y"] + box["height"] - 4)
            expect(page.locator("#aiSide .ai-question")).to_have_text("The first one?")
            self.assertIn(LIST + "?open=", page.url)
        page.set_viewport_size({"width": 820, "height": 900})
        page.wait_for_function(SETTLED, arg=820)
        box = page.locator(row).bounding_box()
        page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] - 4)
        expect(page.locator("h1")).to_have_text(first.reference)
        self.assertEqual(self.trouble, [])

    def test_a_refusal_stands_at_its_field_and_the_words_stay(self) -> None:
        case = self._case(status=Status.ASSIGNED, assigned_adviser_id="9001")
        page = self._page(self.people.advisor)
        self._go(page, f"{LIST}{case.reference}/")
        foot, note = page.locator("#aiFoot"), page.locator("#aiNotePart")
        reply = page.locator("#ai-reply")
        # No reply: the server says so, and the keyboard is where it is written.
        foot.get_by_role("button", name="Reply and resolve").click()
        expect(foot.get_by_role("alert")).to_have_text(
            "Record a reply to the student before resolving the case."
        )
        expect(reply).to_be_focused()
        # An empty note says so at the note, and the other refusal is gone.
        note.get_by_role("button", name="Add note").click()
        expect(note.get_by_role("alert")).to_be_visible()
        expect(foot.get_by_role("alert")).to_be_hidden()
        expect(page.locator("#ai-note")).to_be_focused()
        self.assertEqual(len(self.trouble), 2, self.trouble)
        self.trouble.clear()

        # No way to the server: nothing was changed, and every button is there again.
        page.route("**/action/", lambda route: route.abort())
        reply.fill("Come on Sunday.")
        foot.get_by_role("button", name="Save reply").click()
        expect(foot.get_by_role("alert")).to_have_text(
            "The action could not be sent. Nothing was changed."
        )
        expect(reply).to_have_value("Come on Sunday.")
        expect(page.locator("[data-ai-action]:disabled")).to_have_count(0)
        self.assertEqual(self._now(case).resolution_message, "")
        page.unroute("**/action/")
        self.trouble.clear()

        # The reply arrives and the state does not follow: both are said.
        sent: list[str] = []

        def second_fails(route) -> None:
            sent.append(route.request.post_data_json["action"])
            if len(sent) == 1:
                route.continue_()
            else:
                route.fulfill(status=409, json={"error": "Not now."})

        page.route("**/action/", second_fails)
        foot.get_by_role("button", name="Reply and resolve").click()
        expect(foot.get_by_role("alert")).to_have_text(
            "The reply is saved, the status did not change: Not now."
        )
        self.assertEqual(sent, ["record_response", "set_status"])
        now = self._now(case)
        self.assertEqual((now.status, now.resolution_message), ("ASSIGNED", "Come on Sunday."))
        page.unroute("**/action/")

    def test_the_moves_of_a_case_are_reached_on_the_keyboard(self) -> None:
        case = self._case()
        page = self._page(self.people.admin)
        self._go(page, f"{LIST}{case.reference}/")
        # Nobody without an advisor's number can take a case, and an open one is not resolved.
        expect(page.locator('[data-ai-action="assign_to_me"]')).to_have_count(0)
        expect(page.get_by_role("button", name="Reply and resolve")).to_have_count(0)
        more = page.locator("#aiMore")
        more.focus()
        page.keyboard.press("Enter")
        moves = page.get_by_role("menuitem")
        expect(moves).to_have_text(
            ["Mark assigned", "Mark needs information", "Mark closedIt cannot be opened again"]
        )
        expect(moves.first).to_be_focused()
        page.keyboard.press("Escape")
        expect(more).to_be_focused()
        expect(page.locator("#aiMoves")).to_be_hidden()
        page.keyboard.press("Enter")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(page.locator(".page-header .pill-status")).to_have_text("Needs information")
        expect(page.locator(".ux-toast-title")).to_have_text("Status: Needs information")
        expect(page.locator("#aiHistory li p").last).to_have_text("Opened by an advisor")
        self.assertIn(Kind.STATUS_CHANGED, self._kinds(case))
        self.assertEqual(self._now(case).status, Status.NEEDS_INFORMATION)
        self.assertEqual(self.trouble, [])

    def test_the_list_works_without_scripts(self) -> None:
        mine = self._case("Mine?", reason_code=ReasonCode.STUDENT_REQUESTED)
        self._case("Closed?", status=Status.CLOSED)
        page = self._page(self.people.admin, script=False, viewport=COMPUTER)
        self._go(page, LIST)
        rows = page.locator("#aiList tbody tr")
        expect(rows).to_have_count(2)
        expect(page.locator("#aiSide")).to_be_hidden()
        page.get_by_role("link", name="Open 1").click()
        expect(rows).to_have_count(1)
        page.locator("#aiFilters > summary").click()
        page.locator("#f-reason").select_option("STUDENT_REQUESTED")
        page.get_by_role("button", name="Apply").click()
        expect(page.locator(".list-chips li > span")).to_have_text("Asked for a person")
        expect(page.locator('.ux-tab[aria-current="page"]')).to_have_text("Open1")
        rows.get_by_role("link").click()
        expect(page.locator("h1")).to_have_text(mine.reference)
        expect(page.locator(".ai-question")).to_have_text("Mine?")
        expect(page.locator(".ai-words")).to_have_text("Your advisor decides this.")
        page.locator(".ph-back").click()
        expect(rows).to_have_count(2)
        self.assertEqual(self.trouble, [])

    # ── measured ──

    def _several(self) -> AdvisorEscalation:
        """A list with a case of each state, and the fullest one, which comes first."""
        for at, state in enumerate(Status.values):
            self._case(
                ARABIC if at % 2 else LONG,
                at * 4,
                sid=sp.OTHER_SID if at % 2 else sp.SID,
                status=state,
                assigned_adviser_id="" if state == Status.OPEN else f"900{1 + at % 2}",
                reason_code=list(ReasonCode.ALL & set(AdvisorEscalation.Reason.values))[at],
            )
        return self._full_case()

    def _measure(self, page, part: str, least: int, width: int, where: str) -> None:
        seen = page.evaluate(LAYOUT, part)
        self.assertEqual(seen["problems"], [], f"{where}, {part}")
        self.assertGreaterEqual(seen["lines"], least, f"{where}, {part}")
        if width in PHONES:
            self.assertEqual(page.evaluate(SMALL_TARGETS, part), [], f"{where}, {part}")

    def _at(self, page, width: int) -> None:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_function(SETTLED, arg=width)

    def test_nothing_is_cut_in_the_list_and_a_finger_finds_every_control(self) -> None:
        full = self._several()
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._page(self.people.admin, language, viewport=COMPUTER)
                if fonts:
                    page.add_init_script(fonts)
                self._go(page, f"{LIST}?program={sp.PROGRAM}&open={full.reference}")
                page.add_style_tag(content=STILL)
                expect(page.locator("#aiSide .ai-question")).to_be_visible()
                for width in WIDTHS:
                    self._at(page, width)
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'}"
                    with self.subTest(where):
                        for part, least in (
                            (".page-header", 1),
                            (".tab-line-end", 2),
                            (".list-chips", 1),
                            (".list-pane", 30),
                            *([("#aiSide", 30)] if width > 1024 else []),
                        ):
                            self._measure(page, part, least, width, where)
                        page.locator("#aiFilters > summary").click()
                        self._measure(page, ".fb-panel", 4, width, where)
                        page.locator("#aiFilters > summary").click()
                if language == "ar":
                    self.assertEqual(page.evaluate(OWN_WORDS, ".ai-line, .ai-work"), [])
        self.assertEqual(self.trouble, [])

    def test_nothing_is_cut_in_a_case_and_a_finger_finds_every_control(self) -> None:
        full = self._full_case()
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._page(self.people.advisor, language, viewport=COMPUTER)
                if fonts:
                    page.add_init_script(fonts)
                self._go(page, f"{LIST}{full.reference}/")
                page.add_style_tag(content=STILL)
                page.locator("#aiSummary > summary").click()
                page.evaluate(
                    "document.querySelectorAll('#ai-actions [role=alert]').forEach((at) => {"
                    " at.hidden = false; at.textContent = 'The reply is saved, 09:00-10:15.'; })"
                )
                for width in WIDTHS:
                    self._at(page, width)
                    where = f"{language}, {width} px, {'wide' if fonts else 'own'}"
                    with self.subTest(where):
                        self._measure(page, ".page-header", 2, width, where)
                        self._measure(page, "#ai-actions", 40, width, where)
                        page.locator("#aiMore").click()
                        self._measure(page, "#aiMoves", 3, width, where)
                        page.keyboard.press("Escape")
                if language == "ar":
                    page.evaluate(
                        "document.querySelectorAll('[role=alert]').forEach((at) => at.remove())"
                    )
                    self.assertEqual(page.evaluate(OWN_WORDS, "#ai-actions"), [])
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        full = self._several()
        for viewport in (COMPUTER, PHONE):
            for theme in ("light", "dark"):
                page = self._page(self.people.admin, viewport=viewport, theme=theme)
                for path, least in (
                    (f"{LIST}?program={sp.PROGRAM}&open={full.reference}", 50),
                    (f"{LIST}{full.reference}/", 40),
                    (f"{LIST}?status=CLOSED&mine=1", 4),
                ):
                    where = f"{path}, {theme}, {viewport['width']} px"
                    self._go(page, path)
                    page.add_style_tag(content=STILL)
                    if viewport is COMPUTER and "open=" in path:
                        expect(page.locator("#aiSide .ai-question")).to_be_visible()
                    if full.reference + "/" in path:
                        page.locator("#aiMore").click()
                    seen = page.evaluate(UNREADABLE)
                    self.assertGreater(seen["checked"], least, where)
                    self.assertEqual(seen["weak"], [], where)
        self.assertEqual(self.trouble, [])
