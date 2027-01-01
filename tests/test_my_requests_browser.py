"""The list of everything a student asked for, in a real browser: what stands beside it at a desk,
how a phone goes from it to one request and back, and what "New request" offers."""

from __future__ import annotations

import os

# Playwright's sync API runs a greenlet loop that Django would otherwise take for
# an async context and refuse ORM calls in.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from core.models import (
    AdvisorEscalation,
    Student,
    TimetableFeedback,
    TimetableFeedbackMessage,
    TimetableRequest,
)
from core.services import real_sections, registration_day
from core.services import timetable_feedback_copy as copy
from core.services import timetable_request as requests
from core.services import timetable_request_copy as request_copy
from tests import student_planner_support as sp
from tests import timetable_request_support as rq
from tests.test_my_requests import about, feedback, question
from tests.test_timetable_request_browser import (
    DESK,
    PHONE,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

LIST = "/student/requests/"
NEW = "/student/timetable-feedback/new/"
SENT = "/student/timetable-requests/"
#: A student who never asked for anything, one who asked for every kind of thing, one whose
#: timetable is expected and not registered yet, and one whose request for a timetable is answered.
NOTHING, EVERYTHING, EXPECTING, ANSWERED = sp.OTHER_SID, sp.SID, 4777009, 4777010
#: Where a part stands on the screen: its edges, and those of the screen.
EDGES = """(el) => { const b = el.getBoundingClientRect();
  return { top: b.top, bottom: b.bottom, left: b.left, right: b.right, height: innerHeight, width: innerWidth }; }"""


@pytest.mark.django_db
@override_settings(
    TIMETABLE_REQUESTS_ENABLED=True,
    TIMETABLE_REQUESTS_ACCEPTING=True,
    TIMETABLE_REQUESTS_PROGRAMMES=(),
    TIMETABLE_FEEDBACK_ENABLED=True,
    TIMETABLE_FEEDBACK_ACCEPTING=True,
    TIMETABLE_FEEDBACK_PROGRAMMES=(),
    STUDENT_ADVISOR_V2_ENABLED=True,
)
class MyRequestsTests(_Browsers):
    def _ask(self) -> None:
        """One of every kind, the newest an answer to feedback that the student has not seen."""
        self.sent = rq.sent_request("SP211")
        TimetableRequest.objects.filter(pk=self.sent.pk).update(
            created_at=timezone.now() - timedelta(days=4)
        )
        self.asked = question(
            status="RESOLVED", days_ago=2, resolution_message="Yes, until week 10."
        )
        now = timezone.now()
        self.said = feedback(
            about("SP201", note="I work in the mornings."),
            {},
            status="ANSWERED",
            answered_at=now,
            last_student_visible_at=now,
        )
        TimetableFeedbackMessage.objects.create(
            case=self.said,
            audience="STUDENT_VISIBLE",
            author_kind="ADVISOR",
            body="Section M2 meets in the afternoon.",
        )

    def _answer(self) -> TimetableRequest:
        """A timetable that was sent: one change was made, and for another the section was full."""
        sp.add_student(ANSWERED)
        Student.objects.filter(student_id=ANSWERED).update(advisor_id=rq.ADVISOR)
        for code, label in sp.HELD:
            sp.hold(self.world.sections[code, label], sid=ANSWERED)
            sp.record(code, "studying", sid=ANSWERED)
        # Another section of the course that was refused, at a time that is free.
        sp.add_section("SP212", "M2", (("THU", "08:00", "09:40"),))
        pins = {"SP212": self.world.id_of("SP212", "M1")}
        case = rq.sent_request("SP212", sid=ANSWERED, any_section=["SP202"], pins=pins)
        rq.finish(case, self.people.advisor, SP212="NOT_POSSIBLE:FULL", SP202="DONE")
        return case

    def _desk(self, language: str = "en", **more):
        with_all = self._page(EVERYTHING, language, viewport=DESK, **more)
        self._go(with_all, LIST)
        return with_all

    def _unread(self, page) -> list[str]:
        return page.locator("#asksRows [data-unread]").evaluate_all(
            "(rows) => rows.map((row) => row.dataset.ref)"
        )

    # ── at a desk ──

    def test_the_newest_stands_beside_the_list_and_stays_new(self):
        self._db(self._ask)
        for language in ("en", "ar"):
            with self.subTest(language=language):
                page = self._desk(language)
                open_one = page.locator("#asked")
                expect(open_one.locator("#ttfCaseTitle")).to_be_visible()
                expect(open_one).to_contain_text(self.said.reference)
                expect(open_one.locator(".talk-words")).to_contain_text("Section M2")
                # The list keeps its place, and its own address.
                self.assertEqual(page.url, self.live_server_url + LIST)
                listed = page.locator(".asks-list").bounding_box()
                beside = open_one.bounding_box()
                self.assertLess(listed["width"], 330)
                if language == "en":
                    self.assertGreaterEqual(beside["x"], listed["x"] + listed["width"] - 1)
                else:
                    self.assertLessEqual(beside["x"] + beside["width"], listed["x"] + 1)
                row = page.locator("#asksRows a").first
                expect(row).to_have_class("asks-row selected")
                # Nobody opened it: what is new on it is still new, here and in the menu.
                self.assertEqual(self._unread(page), [self.said.reference])
                expect(self._sidebar_count(page, LIST)).to_have_text("1")
                self._close()
        seen = self._db(lambda: TimetableFeedback.objects.get().student_seen_at)
        self.assertIsNone(seen)
        self.assertEqual(self.trouble, [])

    def test_what_stands_beside_the_list_is_answered_from_there(self):
        self._db(self._ask)
        page = self._desk()
        foot = page.locator("#asked .pane-foot")
        expect(foot.locator("#ttfAnswer")).to_be_visible()
        foot.get_by_role("button", name=copy.STRINGS["detail_reopen"][0], exact=True).click()
        page.get_by_label(copy.STRINGS["detail_reopen_label"][0]).fill("It is full.")
        foot.get_by_role("button", name=copy.STRINGS["detail_reopen_send"][0]).click()
        # The answer comes on the case's own page, the list still beside it.
        page.wait_for_url(f"**/student/timetable-feedback/{self.said.reference}/")
        expect(page.locator("#ttfNotice")).to_be_focused()
        expect(page.locator("#asksRows [aria-current='page']")).to_have_attribute(
            "data-ref", self.said.reference
        )
        self.assertEqual(self._unread(page), [])
        self.assertEqual(self._db(lambda: TimetableFeedback.objects.get().status), "SUBMITTED")
        self.assertEqual(self.trouble, [])

    def test_a_timetable_that_was_answered_is_confirmed_from_beside_the_list(self):
        case = self._db(self._answer)
        page = self._page(ANSWERED, viewport=DESK)
        self._go(page, LIST)
        beside = page.locator("#asked")
        expect(beside.locator("#ttrTitle")).to_have_text("1 of 2 changes was made")
        # Its week is drawn there too, with the section that could be taken instead.
        expect(beside.locator("[data-week=ttrWeek] .wk-grid")).to_be_visible()
        expect(beside.locator('.wk-b[data-code="SP212"][data-kind="alt"]')).to_have_count(1)
        now = self._db(lambda: TimetableRequest.objects.get(pk=case.pk))
        self.assertTrue(self._db(lambda: requests.has_unread(now)), "nobody opened it")
        beside.get_by_role("button", name=request_copy.STRINGS["check_yes"][0]).click()
        page.wait_for_url(f"**{SENT}{case.reference}/")
        expect(page.locator("#ttfNotice")).to_be_focused()
        self.assertEqual(self._db(lambda: TimetableRequest.objects.get().status), "CLOSED")
        self.assertEqual(self.trouble, [])

    def test_what_is_wrong_is_written_over_the_foot_and_the_answer_waits(self):
        case = self._db(self._answer)
        for viewport in (DESK, PHONE):
            with self.subTest(width=viewport["width"]):
                page = self._page(ANSWERED, viewport=viewport)
                self._go(page, f"{SENT}{case.reference}/")
                foot, question = page.locator("#ttrCheck"), page.locator("#ttrQuestion")
                wrong = foot.get_by_role("button", name=request_copy.STRINGS["check_no"][0])
                fine = foot.locator("button[form=ttrConfirmForm]")
                expect(question).to_be_visible()
                # The answer that all is well comes last.
                expect(foot.get_by_role("button").last).to_have_text(fine.inner_text())
                wrong.click()
                expect(page.locator("#ttrProblem")).to_be_focused()
                for gone in (question, fine, wrong):
                    expect(gone).to_be_hidden()
                # All of the form is in sight: nothing of it is behind the foot.
                form = page.locator("#ttrProblemForm").evaluate(EDGES)
                self.assertLessEqual(form["bottom"], foot.evaluate(EDGES)["top"] + 1)
                self.assertGreaterEqual(form["top"], 0)
                # Without a word written, it is as it was.
                foot.get_by_role("button", name=request_copy.STRINGS["cancel"][0]).click()
                expect(wrong).to_be_focused()
                for back in (question, fine):
                    expect(back).to_be_visible()
                self._close()
        self.assertEqual(self.trouble, [])

    def test_all_of_a_form_that_opens_is_over_the_foot(self):
        """On a low phone too, where a browser by itself leaves a part of the field behind it."""
        case = self._db(self._answer)
        page = self._page(ANSWERED, viewport=PHONE)
        for height in (600, 640, 720, 844):
            with self.subTest(height=height):
                page.set_viewport_size({"width": 390, "height": height})
                self._go(page, f"{SENT}{case.reference}/")
                wrong = request_copy.STRINGS["check_no"][0]
                page.locator("#ttrCheck").get_by_role("button", name=wrong).click()
                expect(page.locator("#ttrProblem")).to_be_focused()
                form, foot = (
                    page.locator(part).evaluate(EDGES) for part in ("#ttrProblemForm", "#ttrCheck")
                )
                self.assertLessEqual(form["bottom"], foot["top"] + 1)
        self.assertEqual(self.trouble, [])

    def test_the_two_answers_stand_beside_each_other_at_every_width(self):
        """With the question before them where there is room for it, and else over them."""
        case = self._db(self._answer)
        for language in ("en", "ar"):
            page = self._page(ANSWERED, language)
            self._go(page, f"{SENT}{case.reference}/")
            for width in (1920, 1440, 1280, 1100, 1025, 820, 390, 360):
                with self.subTest(language=language, width=width):
                    page.set_viewport_size({"width": width, "height": 900})
                    seen = page.locator("#ttrCheck").evaluate(
                        """(foot) => ({
                          tops: [...foot.querySelectorAll('button')].filter((one) => one.checkVisibility())
                            .map((one) => Math.round(one.getBoundingClientRect().top)),
                          question: Math.round(foot.querySelector('#ttrQuestion').getBoundingClientRect().top),
                        })"""
                    )
                    self.assertEqual(len(seen["tops"]), 2)
                    self.assertEqual(*seen["tops"])
                    self.assertLessEqual(seen["question"], seen["tops"][0] + 1)
            self._close()
        self.assertEqual(self.trouble, [])

    def test_the_reference_and_the_last_day_are_said_once_at_every_width(self):
        case = self._db(self._answer)
        day = timezone.localdate() + timedelta(days=40)
        self._db(lambda: registration_day.set_day(real_sections.planned(), day))
        page = self._page(ANSWERED)
        self._go(page, f"{SENT}{case.reference}/")
        for width in (1440, 1100, 1024, 820, 390):
            page.set_viewport_size({"width": width, "height": 900})
            named = page.locator("h1, .asked-head").get_by_text(case.reference, exact=True)
            expect(named.filter(visible=True)).to_have_count(1)
            said = page.locator("main").get_by_text("The last day to change registration is")
            expect(said.filter(visible=True)).to_have_count(1)
        self.assertEqual(self.trouble, [])

    def test_the_list_stays_beside_each_request_that_is_opened(self):
        self._db(self._ask)
        page = self._desk()
        page.locator(f'#asksRows [data-ref="{self.asked.reference}"]').click()
        page.wait_for_url(f"**{LIST}{self.asked.reference}/")
        expect(page.locator("#askedTitle")).to_have_text("Answered")
        expect(page.locator(".talk-words").last).to_have_text("Yes, until week 10.")
        expect(page.locator("#asksRows a")).to_have_count(3)
        # The bar goes on naming the list, and no way back is needed.
        expect(page.locator(".page-header h1 .asks-at-desk")).to_be_visible()
        expect(page.locator(".page-header h1 .asks-on-phone")).to_be_hidden()
        expect(page.locator("#asksBack")).to_be_hidden()
        self.assertEqual(self.trouble, [])

    def test_a_list_longer_than_the_screen_scrolls_by_itself_to_the_open_one(self):
        def many() -> AdvisorEscalation:
            made = [question(f"Question {n}", days_ago=n) for n in range(24)]
            return made[-1]

        last = self._db(many)
        page = self._page(EVERYTHING, viewport=DESK)
        self._go(page, f"{LIST}{last.reference}/")
        expect(page.locator("#asksRows [aria-current='page']")).to_be_in_viewport()
        self.assertEqual(
            page.evaluate(
                "[document.scrollingElement.scrollTop, document.querySelector('main').scrollTop]"
            ),
            [0, 0],
        )
        self.assertEqual(self.trouble, [])

    # ── on a phone ──

    def test_a_phone_goes_from_the_list_to_one_request_and_back(self):
        self._db(self._ask)
        for language in ("en", "ar"):
            with self.subTest(language=language):
                self._db(lambda: TimetableFeedback.objects.update(student_seen_at=None))
                page = self._page(EVERYTHING, language, viewport=PHONE, touch=True)
                self._go(page, LIST)
                expect(page.locator("#asked")).to_be_hidden()
                row = page.locator("#asksRows a").first
                box = row.bounding_box()
                self.assertEqual((box["x"], box["width"]), (0, PHONE["width"]))
                self.assertGreaterEqual(box["height"], 72)
                self.assertEqual(self._unread(page), [self.said.reference])

                # Anywhere on the row opens it.
                page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] - 6)
                page.wait_for_url(f"**/student/timetable-feedback/{self.said.reference}/")
                expect(page.locator(".asks-list")).to_be_hidden()
                expect(page.locator(".page-header h1")).to_contain_text(self.said.reference)
                # What to press stands at the thumb, over the places of the phone.
                foot = page.locator(".pane-foot").evaluate(EDGES)
                places = page.locator("#tabBar").evaluate(EDGES)
                self.assertAlmostEqual(foot["bottom"], places["top"], delta=1)
                page.locator("#asksBack").click()
                page.wait_for_url(f"**{LIST}")
                self.assertEqual(self._unread(page), [])
                self._close()
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_the_button_comes_after_the_week_under_the_form(self):
        self._db(self._expect)
        page = self._page(EXPECTING, "en", viewport=PHONE, touch=True)
        self._go(page, NEW)
        for end in (False, True):
            page.evaluate(
                "(y) => document.querySelector('main').scrollTo(0, y)", 99999 if end else 0
            )
            foot = page.locator(".pane-foot").evaluate(EDGES)
            self.assertAlmostEqual(
                foot["bottom"], page.locator("#tabBar").evaluate(EDGES)["top"], delta=1
            )
            week = page.locator("#ttfNow .wk-grid").evaluate(EDGES)
            (self.assertLessEqual if end else self.assertGreater)(week["bottom"], foot["top"] + 1)
        self._close()
        self.assertEqual(self.trouble, [])

    # ── "New request" ──

    def test_on_a_phone_the_kinds_rise_from_the_foot_of_the_screen(self):
        self._db(self._ask)
        for who in (EVERYTHING, NOTHING):
            with self.subTest(who=who):
                page = self._page(who, viewport=PHONE, touch=True)
                self._go(page, LIST)
                page.add_style_tag(content=STILL)
                button, sheet = page.locator("#newRequest"), page.locator("#newRequestMenu")
                expect(sheet).to_be_hidden()
                # Firefox names the page as what a box that is fixed to the window stands in.
                sheet.evaluate(
                    "(el) => { Object.defineProperty(el, 'offsetParent', { value: document.body }); }"
                )
                button.click()
                expect(sheet).to_be_visible()
                edges = sheet.evaluate(EDGES)
                self.assertEqual(
                    [edges["left"], edges["right"], edges["bottom"]],
                    [0, edges["width"], edges["height"]],
                )
                # Over everything: the places at the thumb are behind it.
                on_top = "(el) => { const b = el.getBoundingClientRect(); return el.contains(document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2)); }"
                items = sheet.get_by_role("menuitem")
                expect(items).to_have_count(3)
                self.assertEqual(items.evaluate_all(f"(all) => all.map({on_top})"), [True] * 3)
                # A press beside it closes it, and nothing else is pressed.
                page.mouse.click(200, 300)
                expect(sheet).to_be_hidden()
                self.assertEqual(page.url, self.live_server_url + LIST)
                button.click()
                page.keyboard.press("Escape")
                expect(sheet).to_be_hidden()
                expect(button).to_be_focused()
                button.click()
                sheet.get_by_role("menuitem", name="Timetable feedback").click()
                page.wait_for_url(f"**{NEW}")
                self._close()
        self.assertEqual(self.trouble, [])

    def test_a_kind_that_is_taken_already_says_so_and_leads_nowhere(self):
        self._db(self._ask)
        page = self._desk()
        page.locator("#newRequest").click()
        taken = page.locator('#newRequestMenu [data-kind="timetable"]')
        expect(taken).to_contain_text(f"{self.sent.reference} is still open")
        taken.click(force=True)
        self.assertEqual(page.url, self.live_server_url + LIST)
        # The keyboard reaches it too, and can go on from it.
        page.keyboard.press("Escape")
        page.keyboard.press("Enter")
        expect(taken).to_be_focused()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        page.wait_for_url(f"**{NEW}")
        self.assertEqual(self.trouble, [])

    # ── without the scripts ──

    def test_without_the_scripts_every_kind_and_every_request_is_reached(self):
        self._db(self._ask)
        for viewport in (DESK, PHONE):
            with self.subTest(width=viewport["width"]):
                page = self._page(EVERYTHING, viewport=viewport, script=False)
                self._go(page, LIST)
                expect(page.locator("#newRequest")).to_be_hidden()
                expect(page.locator(".asks-without a")).to_have_count(2)
                expect(page.locator("#asked")).to_be_hidden()
                page.locator(f'#asksRows [data-ref="{self.said.reference}"]').click()
                page.wait_for_url(f"**/student/timetable-feedback/{self.said.reference}/")
                # Each form stands open with the button that sends it.
                for name in ("#ttfConfirmForm", "#ttfReopenForm"):
                    expect(page.locator(f"{name} button[type=submit]")).to_be_visible()
                self._close()
        self.assertEqual(self.trouble, [])

    # ── on every screen ──

    def _expect(self) -> None:
        sp.add_student(EXPECTING)
        held = self.world.sections["SP201", "M1"]
        times = [(one.day, one.start_time, one.end_time) for one in held.meetings.all()]
        for section in (held, sp.add_section("SP202", "M9", times)):
            sp.hold(section, sid=EXPECTING, source=sp.FORECAST)

    def _pages(self) -> list[tuple[str, int, str, str]]:
        self._ask()
        self._expect()
        reference = self.said.reference
        case = f"/student/timetable-feedback/{reference}/"
        answered = self._answer().reference
        waits = feedback(about("SP202"), status="NEEDS_INFORMATION", academic_year="1447", term="2")
        return [
            ("the list", EVERYTHING, LIST, "#asksRows"),
            ("nothing yet", NOTHING, LIST, "#asksNone"),
            ("a timetable", EVERYTHING, f"{SENT}{self.sent.reference}/", "#ttrFacts"),
            ("what came of it", ANSWERED, f"{SENT}{answered}/", "#ttrCheck"),
            ("a question", EVERYTHING, f"{LIST}{self.asked.reference}/", "#askedTalk"),
            ("an answer", EVERYTHING, case, "#ttfAnswer"),
            (
                "a reply is needed",
                EVERYTHING,
                f"/student/timetable-feedback/{waits.reference}/",
                "#ttfReply",
            ),
            (
                "to withdraw",
                EVERYTHING,
                f"{case.replace(reference, waits.reference)}withdraw/",
                "#ttfConfirmBody",
            ),
            ("a new one", EXPECTING, NEW, "#ttfChooseForm .asked-clash"),
            ("what the issue is", EXPECTING, f"{NEW}?about=TIMETABLE", "#ttfDescribeForm"),
            ("no timetable yet", NOTHING, NEW, "#ttfNoForecastForm"),
            ("not there", NOTHING, f"{LIST}ADV-2026-00000/", "#asksGone"),
        ]

    def _each(self, languages=("en",), themes=("light",)):
        pages = self._db(self._pages)
        for theme in themes:
            for language in languages:
                for name, who, path, part in pages:
                    page = self._page(who, language, theme=theme)
                    self._go(page, path)
                    page.add_style_tag(content=STILL)
                    expect(page.locator(part).first).to_be_visible()
                    if name == "the list":
                        expect(page.locator("#ttfCaseTitle")).to_be_visible()
                    yield f"{theme}, {language}, {name}", page
                    self._close()
        # The one page that is not there answers as such.
        self.assertEqual({line.split(":")[0] for line in self.trouble}, {"404"})

    def test_nothing_is_cut_and_a_finger_can_hit_every_control(self):
        wrong: list[str] = []
        for name, page in self._each(languages=("en", "ar")):
            wrong += self._misfits(page, name)
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read_in_light_and_dark(self):
        weak: list[str] = []
        for name, page in self._each(themes=("light", "dark")):
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 2, name)
            weak += [f"{name}: {line}" for line in seen["weak"]]
        self.assertEqual(weak, [], "\n".join(["", *weak]))
