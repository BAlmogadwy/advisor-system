"""All students one after the other, by the Chrome helper (``core/chrome_helper/``) in a real browser."""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from django.conf import settings

from core.models import PortalReading, Student
from core.services.academic_settings import save_defaults
from tests.imitation_portal import SIGN_IN_HOST, pages_of
from tests.live_server_idle import live_server_paused
from tests.portal_helper_support import (
    IN_A_HURRY,
    STUDENT,
    PortalHelperBrowser,
    changed,
    expect,
    playwright_api,
)

OTHERS = (4990102, 4990103, 4990104)
EVERYBODY = [STUDENT, *OTHERS]
PLAN_FORM = "GET studentStudyPlanEnquiryEng.do preEx"
NUMBER_SENT = "POST studentStudyPlanEnquiryEng.do ex"
WANTS = "The portal wants you to sign in again. Sign in there, then come back to this page."
TITLE = "Read students from the portal"
ARABIC_NAME = "طالب مخترع"
#: A page that the helper does not know is no answer, and no refusal either.
ANOTHER_PAGE = {"plan": "<p>Another page</p>", "timetable": ""}
SCRIPT = Path(settings.BASE_DIR) / "static/js/page-portal-helper.js"


def half_of(number: int) -> dict[str, str]:
    """The study plan has the student's number and no courses: the site does not take it."""
    plan = f"<tr><td>Registration No</td><td>{number}</td></tr>"
    return {**pages_of(number), "plan": f'<table class="forumline" dir="ltr">{plan}</table>'}


class PortalListBrowserTests(PortalHelperBrowser):
    def setUp(self) -> None:
        super().setUp()
        self._add(*OTHERS)

    def _add(self, *numbers: int) -> None:
        for number in numbers:
            Student.objects.create(
                student_id=number, name="Name Before", status="ACTIVE", program="CS2", section="F"
            )
            self.portal.students[number] = pages_of(number, f"Name {number}")

    def _press(self, page: Any, name: str) -> None:
        page.get_by_role("button", name=name, exact=True).click()

    def _ends(self, page: Any, words: str) -> None:
        expect(page.locator("#phListSaid")).to_have_text(words, timeout=40_000)

    def _count(self, page: Any, asked: str, *, within: float = 20_000, **became: int) -> None:
        """So many were asked, and what became of them, all at the same moment: ``read``, ``fresh``,
        ``refused`` and ``failed``."""
        names = {"Read": "read", "With something new": "fresh", "Refused": "refused"}
        names["Failed"] = "failed"
        facts = "".join(f"{name}{became.get(key, '[0-9]+')}" for name, key in names.items())
        said = re.compile(f"^Students{asked}{facts}(Minutes left.*)?$")
        expect(page.locator("#phCount")).to_have_text(said, timeout=within)

    @contextmanager
    def _in_the_middle_of(self, student: int) -> Iterator[None]:
        """The portal answers for this student only after the block. So "Stop" is pressed in time, also
        on a slow computer: nobody after this student is asked for meanwhile."""
        self.portal.holds_up = student
        yield
        self.portal.holds_up = None

    def _in_a_hurry(self, folder: str, pause: int = 50, away: int = 50) -> Any:
        """Neither the helper nor the page waits as long as usual: ``pause`` after a failure, and
        ``away`` for a site that does not answer."""
        text = SCRIPT.read_text(encoding="utf-8")
        for usual, sooner in (
            ("IN_A_ROW) * 5000", f"IN_A_ROW) * {pause}"),
            (
                "SITE_BACK_AFTER = [2000, 10000, 30000]",
                f"SITE_BACK_AFTER = [{away}, {away}, {away}]",
            ),
        ):
            assert text.count(usual) == 1, usual
            text = text.replace(usual, sooner)
        page = self._open(changed(folder, "portal.js", *IN_A_HURRY))
        page.route(
            "**/page-portal-helper.js*",
            lambda route: route.fulfill(content_type="text/javascript", body=text),
        )
        page.reload()
        self._sign_in(page)
        return page

    def _handed_in(self, number: int) -> list[dict[str, Any]]:
        """What this site was sent of the student, one reading after the other."""
        return [one for one in self.sent if one.get("student") == str(number)]

    def _names(self) -> list[str]:
        with live_server_paused(self.server_thread):
            return list(Student.objects.order_by("pk").values_list("name", flat=True))

    def test_all_are_read_and_who_was_refused_is_named(self) -> None:
        _first, odd, unknown, _last = EVERYBODY
        over = self.portal.students[odd]["timetable"]
        self.portal.students[odd]["timetable"] = over.replace("1448", "1447")
        del self.portal.students[unknown]
        Student.objects.filter(pk=unknown).update(name=ARABIC_NAME)
        page = self._open()
        begin = page.get_by_role("button", name="Read all students", exact=True)
        expect(begin).to_be_disabled()
        expect(page.locator("#phBar")).to_be_hidden()
        self._sign_in(page)
        begin.click()
        self._ends(page, "Finished.")
        self._count(page, "4 of 4", read=2, fresh=2, refused=2, failed=0)
        self.assertEqual(page.title().partition(" | ")[0], f"Finished · {TITLE}")
        self.assertEqual(self.portal.plans_of, EVERYBODY)
        refused = page.locator("#phNotRead tbody tr")
        expect(refused).to_have_count(2)
        row = refused.filter(has_text=str(unknown))
        expect(row).to_have_text(
            f"{ARABIC_NAME}{unknown} · CS2The portal has no student with this number."
        )
        names = refused.locator("th > bdi")
        expect(names).to_have_count(2)
        begin_at = {names.nth(one).bounding_box()["x"] for one in range(2)}
        self.assertEqual(len(begin_at), 1, "an Arabic name does not begin where the other does")
        expect(refused.filter(has_text=str(odd))).to_contain_text("1447/1 is neither the running")
        self.assertEqual(self._names(), ["Name After", "Name Before", ARABIC_NAME, "Name 4990104"])
        self._what_left_the_portal_is_only_the_student()
        # Once more from the first, now that the portal has the right week of the second one.
        self.portal.students[odd]["timetable"] = over
        begin.click()
        self._count(page, "4 of 4", read=3, fresh=1, refused=1, failed=0)
        self._ends(page, "Finished.")
        expect(refused).to_have_count(1)
        self.assertEqual(self.portal.plans_of, EVERYBODY * 2)
        self.assertEqual(self.trouble, [])

    def test_it_ends_when_results_are_out_and_the_next_term_is_not_planned(self) -> None:
        save_defaults(1448, 1, 1448, 1)
        taken, passed = (
            "<td></td><td></td><td>3</td><td>101</td>",
            "<td>A</td><td>95</td><td>3</td><td>101</td>",
        )
        *three, last = EVERYBODY
        for number in three:
            plan = self.portal.students[number]["plan"]
            self.assertEqual(plan.count(taken), 1)
            self.portal.students[number]["plan"] = plan.replace(taken, passed)
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        page = self._in_a_hurry(folder.name)
        # It is said before anybody presses anything, and where to go.
        next_term = page.locator("#phNext")
        expect(next_term).to_contain_text("1448/2 is not the planning term yet.")
        expect(next_term.get_by_role("link", name="Sections Import")).to_be_visible()
        # One alone may be an odd case: it is said of them only.
        of_one = "This student already has a result of this term, and the next term is not the planning term yet. So they are not saved."
        kept, save = page.locator("#phKept"), page.get_by_role("button", name="Save")
        self._read(page)
        self._shown(page)
        expect(kept).to_have_text(of_one)
        expect(save).to_be_hidden()
        self._press(page, "Read all students")
        words = "The results of this term are out, and the next term is not the planning term yet. So nothing is saved."
        self._ends(page, words)
        self._count(page, "3 of 4", read=0, fresh=0, refused=0, failed=3)
        # Who they were is said too, and why.
        expect(page.locator("#phNotRead tbody tr")).to_have_count(3)
        for row in page.locator("#phNotRead tbody tr").all():
            expect(row).to_contain_text(of_one)
        self.assertEqual(self.portal.plans_of, [STUDENT, *three])
        # One student can be looked at, and not be saved: also who has no result.
        self._read(page, last)
        expect(page.locator("#phWho")).to_contain_text(str(last), timeout=20_000)
        expect(kept).to_have_text(words)
        expect(save).to_be_hidden()
        self.assertEqual(self._names(), ["Name Before"] * 4)
        # Once the next term is planned it goes on with everybody.
        with live_server_paused(self.server_thread):
            save_defaults(1448, 2, 1448, 1)
        page.reload()
        expect(next_term).to_have_count(0)
        self._press(page, "Go on")
        self._ends(page, "Finished.")
        self._count(page, "4 of 4", read=4, fresh=4, refused=0, failed=0)

    def test_an_advisor_whom_the_site_does_not_know_is_said(self) -> None:
        page = self._open()
        new = page.locator("#phAdvisors")
        expect(new).to_be_hidden()
        self._sign_in(page)
        self._press(page, "Read all students")
        self._ends(page, "Finished.")
        expect(new).to_contain_text("Advisors not added yet: 1")
        expect(new.get_by_role("link", name="Advisor Admin")).to_have_attribute(
            "href", "/#advisoradmin"
        )

    def test_it_stops_and_goes_on_with_who_is_left(self) -> None:
        page = self._open()
        self._sign_in(page)
        with self._in_the_middle_of(OTHERS[0]):
            self._press(page, "Read all students")
            self._count(page, "1 of 4", read=1)
            self.assertRegex(page.title(), rf"^25% · {TITLE}")
            expect(page.locator("#phListSaid")).to_have_text(
                "Keep this page and the portal’s tab open."
            )
            # Nothing else can be read meanwhile.
            expect(page.get_by_role("button", name="Read from the portal")).to_be_disabled()
            self._press(page, "Stop")
        # Whoever was being read then is kept too.
        self._ends(page, "Stopped.")
        page.wait_for_timeout(1500)
        self.assertEqual(self.portal.plans_of, EVERYBODY[:2])
        # Also in a browser that was closed meanwhile.
        page.reload()
        self._count(page, "2 of 4", read=2)
        self._press(page, "Go on")
        self._ends(page, "Finished.")
        self._count(page, "4 of 4", read=4, fresh=4, refused=0, failed=0)
        self.assertEqual(self.portal.plans_of, EVERYBODY, "somebody was read twice, or nobody")
        expect(page.get_by_role("button", name="Go on")).to_have_count(0)

    def test_a_page_that_was_opened_before_goes_on_too(self) -> None:
        """It would begin anew, since it knows of no list, and forget who was read."""
        page = self._open()
        self._sign_in(page)
        other = page.context.new_page()
        other.goto(page.url)
        expect(other.locator("#phPortal")).to_contain_text("You are signed in there.")
        page.bring_to_front()
        with self._in_the_middle_of(OTHERS[1]):
            self._press(page, "Read all students")
            self._count(page, "2 of 4", read=2)
            self._press(page, "Stop")
        self._ends(page, "Stopped.")
        other.bring_to_front()
        self._press(other, "Read all students")
        self._ends(other, "Finished.")
        self.assertEqual(self.portal.plans_of, EVERYBODY)
        # And the first one, which still says "Go on", does not begin anew.
        page.bring_to_front()
        self._press(page, "Go on")
        self._ends(page, "Finished.")
        self._count(page, "4 of 4", read=4)
        self.assertEqual(self.portal.plans_of, EVERYBODY)

    def test_a_double_click_begins_it_and_does_not_stop_it(self) -> None:
        page = self._open()
        self._sign_in(page)
        # At its left end: "Stop", which comes in its place, is not as long.
        begin = page.get_by_role("button", name="Read all students", exact=True)
        begin.dblclick(position={"x": 12, "y": 12}, delay=60)
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, EVERYBODY)

    def test_one_student_cannot_be_saved_or_read_meanwhile(self) -> None:
        """Two would read in the same tab of the portal, and the older pages would be saved last."""
        self.portal.late = 0.5
        page = self._open()
        self._sign_in(page)
        self._read(page)
        self._shown(page)
        save = page.get_by_role("button", name="Save")
        expect(save).to_be_visible()
        self._press(page, "Read all students")
        self._count(page, "1 of 4")
        expect(save).to_be_hidden()
        expect(page.get_by_role("button", name="Read from the portal")).to_be_disabled()
        self._ends(page, "Finished.")
        expect(save).to_be_hidden()
        self.assertEqual(self.portal.plans_of, [STUDENT, *EVERYBODY])

    def test_or_it_begins_again_from_the_first(self) -> None:
        page = self._open()
        self._sign_in(page)
        again = page.get_by_role("button", name="Start again from the first")
        expect(again).to_be_hidden()
        with self._in_the_middle_of(OTHERS[0]):
            self._press(page, "Read all students")
            self._count(page, "1 of 4")
            expect(again).to_be_hidden()
            self._press(page, "Stop")
        self._ends(page, "Stopped.")
        again.click()
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, [*EVERYBODY[:2], *EVERYBODY])

    def test_without_the_portal_it_ends_at_once_and_then_goes_on_by_itself(self) -> None:
        self.portal.late = 0.5
        page = self._open()
        tab = self._sign_in(page)
        go_on = page.get_by_role("button", name="Go on")
        self._press(page, "Read all students")
        self._count(page, "1 of 4")
        self.portal.sign_out_everybody()
        self._ends(
            page,
            "The portal has signed you out. Press “Open the portal” and sign in: the reading then "
            "goes on by itself.",
        )
        self.assertRegex(page.title(), "^Waiting for you · ")
        expect(page.locator("#phPortal")).to_contain_text("Sign in there")
        expect(go_on).to_be_disabled()
        self._press(page, "Open the portal")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        self._count(page, "2 of 4")
        # In the middle of a student, and it is not the student's fault.
        asked = len(self.portal.asked)
        self._until(lambda: len(self.portal.asked) > asked)
        tab.close()
        expect(page.locator("#phListSaid")).to_contain_text("tab is closed", timeout=20_000)
        expect(page.locator("#phNotRead")).to_be_hidden()
        expect(go_on).to_be_disabled()
        self._press(page, "Open the portal")
        self._ends(page, "Finished.")
        self.assertRegex(page.title(), "^Finished · ")
        self._count(page, "4 of 4", read=4, fresh=4, refused=0, failed=0)

    def test_without_the_helper_it_ends_for_good(self) -> None:
        self.portal.late = 0.5
        page = self._open()
        self._sign_in(page)
        self._press(page, "Read all students")
        self._count(page, "1 of 4")
        helper = page.context.service_workers[0]
        helper.evaluate("() => { setTimeout(() => chrome.runtime.reload(), 0); }")
        self._ends(page, "The helper was changed or removed. Reload this page.")
        self.assertRegex(page.title(), "^Stopped · ")

    def test_who_has_pressed_stop_must_press_go_on(self) -> None:
        self.portal.late = 0.5
        page = self._open()
        tab = self._sign_in(page)
        self._press(page, "Read all students")
        self._count(page, "1 of 4")
        # At the last moment: the portal has signed them out, and the page asks the site once more.
        held: list[Any] = []
        page.route("**/ops/portal-helper/list/", lambda route: held.append(route))
        self.portal.sign_out_everybody()
        self._until(lambda: held)
        self._press(page, "Stop")
        held[0].continue_()
        self._ends(page, WANTS)
        page.unroute("**/ops/portal-helper/list/")
        self.assertRegex(page.title(), "^Stopped · ")
        self._press(page, "Open the portal")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        self._nothing_begins(page)

    def test_a_start_that_brought_nobody_is_not_repeated_by_itself(self) -> None:
        """It would end and begin for ever: the portal says that the person is signed in."""
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder, pause=3000)
            self.portal.cut = [PLAN_FORM] * 99
            self._press(page, "Read all students")
            self._count(page, r"\d of 4", failed=1)
            self.portal.cut, self.portal.forgetful = [], True
            self._ends(page, WANTS)
            # The next student, in both ways, and only once: who failed counts for nothing.
            self.assertEqual(self.portal.asked.count(NUMBER_SENT), 2)
            self._nothing_begins(page)

    def _nothing_begins(self, page: Any) -> None:
        expect(page.get_by_role("button", name="Go on")).to_be_enabled()
        asked = self.portal.asked.count(NUMBER_SENT)
        page.wait_for_timeout(2000)
        expect(page.get_by_role("button", name="Go on")).to_be_enabled()
        self.assertEqual(self.portal.asked.count(NUMBER_SENT), asked)

    def test_who_gave_no_answer_is_asked_once_more_at_the_end(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder, pause=2000)
            self.portal.silent = [PLAN_FORM] * 3
            held: list[Any] = []

            def hold_the_second(route: Any) -> None:
                sent = json.loads(route.request.post_data)
                if sent["student"] == str(STUDENT) and "pages" in sent:
                    held.append(route)
                else:
                    route.continue_()

            page.route("**/ops/portal-helper/read/", hold_the_second)
            self._press(page, "Read all students")
            self._count(page, "1 of 4", read=0, fresh=0, refused=0, failed=1)
            self.assertRegex(page.title(), "^0% · ")
            self._until(lambda: held)
            # Everybody was asked, and it is not over: the bar says so too.
            self._ends(page, "Now once more for those who failed.")
            self._count(page, "4 of 4", read=3)
            expect(page.locator("#phBar")).to_have_js_property("value", 3)
            self.assertRegex(page.title(), "^75% · ")
            held.pop().continue_()
            self._ends(page, "Finished.")
            self.assertEqual(self.portal.plans_of, [*OTHERS, STUDENT])
            self._count(page, "4 of 4", read=4, fresh=4, refused=0, failed=0)
            expect(page.locator("#phBar")).to_have_js_property("value", 4)

    def test_a_dropped_connection_leaves_the_portals_tab_as_it_is(self) -> None:
        """Chrome's error page would stand in it, and nobody after this student would be read."""
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder, pause=3000)
            tab = page.context.pages[-1]
            there = tab.url
            self.assertIn("staffWelcomePage.do", there)
            self.portal.cut = [PLAN_FORM] * 99
            self._press(page, "Read all students")
            self._count(page, r"\d of 4", failed=1)
            self.portal.cut = []
            self._ends(page, "Finished.")
            self.assertEqual(tab.url, there)
            self.assertEqual(self.portal.plans_of, [*OTHERS, STUDENT])
            tries = [one.get("why") for one in self._handed_in(STUDENT)]
            self.assertEqual(tries, ["no_connection", None])

    def test_stop_does_not_wait_for_the_pause_after_a_failure(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder, pause=3_600_000)
            self.portal.silent = [PLAN_FORM] * 3
            self._press(page, "Read all students")
            self._count(page, r"\d of 4", failed=1)
            self._press(page, "Stop")
            self._ends(page, "Stopped.")
            self.assertEqual(self.portal.plans_of, [])

    def test_nor_for_this_site_when_it_is_away(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder, away=3_600_000)
            page.route(
                "**/ops/portal-helper/read/", lambda route: route.fulfill(status=502, body="x")
            )
            self._press(page, "Read all students")
            self._until(lambda: self._handed_in(STUDENT))
            self._press(page, "Stop")
            self._ends(page, "This site answered with an error (502).")
            self.assertEqual(self.portal.plans_of, [STUDENT])

    def test_it_ends_when_one_after_the_other_gets_no_answer(self) -> None:
        self._add(4990105, 4990106, 4990107)
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder)
            self.portal.silent = [PLAN_FORM] * 15
            self._press(page, "Read all students")
            self._ends(
                page, "5 students failed one after the other. Wait a few minutes before you go on."
            )
            self._count(page, "5 of 7", read=0, fresh=0, refused=0, failed=5)
            expect(page.locator("#phNotRead tbody tr")).to_have_count(5)
            self.assertEqual(self.portal.plans_of, [])
            # The two who were not asked yet are asked first now.
            self._press(page, "Go on")
            self._ends(page, "Finished.")
            self.assertEqual(self.portal.plans_of[:3], [4990106, 4990107, STUDENT])
            self.assertEqual(len(self.portal.plans_of), 7)

    def test_the_portals_page_is_loaded_again_when_it_has_crashed(self) -> None:
        """As it does in the background when the computer runs out of memory."""
        self.portal.late = 0.5
        page = self._open()
        tab = self._sign_in(page)
        self._press(page, "Read all students")
        self._count(page, "1 of 4", read=1)
        with suppress(playwright_api.Error):  # its way to say that the page is gone
            tab.goto("chrome://crash")
        self._ends(page, "Finished.")
        self._count(page, "4 of 4", read=4, fresh=4, refused=0, failed=0)

    def test_a_tab_that_shows_another_site_is_left_to_the_person(self) -> None:
        self.portal.late = 0.5
        page = self._open()
        tab = self._sign_in(page)
        self._press(page, "Read all students")
        self._count(page, "1 of 4", read=1)
        elsewhere = f"https://{SIGN_IN_HOST}/"
        tab.goto(elsewhere)
        expect(page.locator("#phListSaid")).to_contain_text("shows another site", timeout=20_000)
        self.assertEqual(tab.url, elsewhere)

    def test_chrome_is_asked_to_keep_both_tabs(self) -> None:
        page = self._open()
        tab = self._sign_in(page)
        page.context.new_page()
        helper = page.context.service_workers[0]
        tabs = helper.evaluate("() => chrome.tabs.query({})")
        # This page, the portal's, and the new one. The helper sees the address of the portal's only.
        self.assertEqual([one["autoDiscardable"] for one in tabs], [False, False, True])
        self.assertEqual([one.get("url") for one in tabs], [None, tab.url, None])

    def test_failures_here_and_there_do_not_end_it(self) -> None:
        """Nor when they are asked again, though then they stand one after the other."""
        self._add(*range(4990105, 4990110))
        bad, last = (STUDENT, 4990102, 4990104, 4990105, 4990107), 4990109
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder)
            self.portal.students |= {number: half_of(number) for number in (*bad, last)}
            self._press(page, "Read all students")
            asks_again = "Everybody was asked. “Go on” asks again for those who failed."
            self._ends(page, asks_again)
            self._count(page, "9 of 9", read=3, fresh=3, refused=0, failed=6)
            self.assertEqual(len(self._handed_in(last)), 2)
            # With five who fail again before this one, it is still asked.
            self.portal.students[last] = pages_of(last)
            self._press(page, "Go on")
            self._count(page, r"\d of 9", read=4, within=40_000)
            self._ends(page, asks_again)
            self._count(page, "9 of 9", read=4, fresh=4, refused=0, failed=5)
            expect(page.locator("#phNotRead tbody tr")).to_have_count(5)
            for number in (*bad, last):
                self.assertEqual(len(self._handed_in(number)), 3, number)

    def test_who_fails_twice_is_named_and_can_be_asked_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder)
            everything = self.portal.students.pop(OTHERS[0])
            self.portal.students[OTHERS[0]] = ANOTHER_PAGE
            self._press(page, "Read all students")
            self._ends(page, "Everybody was asked. “Go on” asks again for those who failed.")
            self._count(page, "4 of 4", read=3, fresh=3, refused=0, failed=1)
            expect(page.locator("#phNotRead tbody tr")).to_contain_text(
                "The portal showed a page that the helper does not know."
            )
            self.portal.students[OTHERS[0]] = everything
            self._press(page, "Go on")
            self._ends(page, "Finished.")
            self._count(page, "4 of 4", read=4, fresh=4, refused=0, failed=0)

    def test_two_tabs_do_not_read_at_the_same_time(self) -> None:
        self.portal.late = 0.5
        page = self._open()
        self._sign_in(page)
        self._press(page, "Read all students")
        self._count(page, "1 of 4")
        other = page.context.new_page()
        other.goto(page.url)
        self._press(other, "Go on")
        self._ends(other, "They are being read in another tab of this page.")
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, EVERYBODY)

    def test_a_tab_that_waits_gives_up_when_another_one_begins(self) -> None:
        """Stopped there, it would begin here, as soon as the person looks at this one again."""
        self.portal.late = 0.5
        page = self._open()
        tab = self._sign_in(page)
        self._press(page, "Read all students")
        self._count(page, "1 of 4")
        tab.close()
        said = page.locator("#phListSaid")
        expect(said).to_contain_text("goes on by itself", timeout=20_000)
        other = page.context.new_page()
        other.goto(page.url)
        self._press(other, "Open the portal")
        self._press(other, "Go on")
        expect(said).to_have_text("They are being read in another tab of this page.")
        self.assertRegex(page.title(), f"^{TITLE}")
        self._press(other, "Stop")
        self._ends(other, "Stopped.")
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        self._nothing_begins(page)

    def test_leaving_the_page_meanwhile_is_asked_about(self) -> None:
        self.portal.late = 0.5
        page = self._open()
        self._sign_in(page)
        asked: list[str] = []
        page.on("dialog", lambda dialog: (asked.append(dialog.type), dialog.dismiss()))
        self._press(page, "Read all students")
        self._count(page, "1 of 4")
        page.close(run_before_unload=True)
        self._until(lambda: asked == ["beforeunload"])
        self._ends(page, "Finished.")
        # Nothing is lost now.
        with page.expect_event("close"):
            page.close(run_before_unload=True)
        self.assertEqual(asked, ["beforeunload"])

    def test_nothing_begins_before_the_site_says_how_far_it_is(self) -> None:
        """A list that begins anew forgets who was read already."""
        page = self._open()
        self._sign_in(page)
        page.route("**/ops/portal-helper/list/", lambda r: r.fulfill(status=500, body="x"), times=1)
        page.reload()
        expect(page.locator("#phListSaid")).to_contain_text("answered with an error (500)")
        expect(page.locator("#phPortal")).to_contain_text("You are signed in there.")
        expect(page.locator("#phAll")).to_be_disabled()
        page.reload()
        expect(page.locator("#phAll")).to_be_enabled()

    def test_a_site_that_is_away_for_a_moment_is_asked_again(self) -> None:
        """A dropped line, or the site being renewed: the portal is not asked for the student again."""
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder)
            read = "**/ops/portal-helper/read/"
            page.route(read, lambda route: route.fulfill(status=502, body="x"), times=2)
            page.route(read, lambda route: route.abort(), times=1)
            self._press(page, "Read all students")
            self._ends(page, "Finished.")
            self._count(page, "4 of 4", read=4, fresh=4, refused=0, failed=0)
            self.assertEqual(self.portal.plans_of, EVERYBODY)
            self.assertEqual(len(self._handed_in(STUDENT)), 4)

    def test_a_site_that_does_not_answer_ends_it(self) -> None:
        # Each with how often it is asked: again only where that may be enough.
        cases = [
            ("read", lambda route: route.abort(), "This site did not answer.", 4),
            ("read", lambda route: route.fulfill(status=500, body="x"), "with an error (500).", 1),
            ("list", lambda route: route.fulfill(status=401, body="{}"), "signed out of this", 0),
            (
                "list",
                lambda route: route.fulfill(status=400, body='{"error": "Not in order."}'),
                "Not in order.",
                0,
            ),
            (
                "read",
                lambda route: route.fulfill(
                    status=409, body='{"error": "No backup.", "code": "x"}'
                ),
                "No backup.",
                1,
            ),
        ]
        with tempfile.TemporaryDirectory() as folder:
            page = self._in_a_hurry(folder)
            for address, answer, words, tries in cases:
                with self.subTest(words=words):
                    asked = len(self._handed_in(STUDENT))
                    page.route(f"**/ops/portal-helper/{address}/", answer)
                    first = page.get_by_role("button", name="Start again from the first")
                    if address == "read" and first.is_visible():
                        # The new list is made, and the student is not taken.
                        first.click()
                    else:
                        page.locator("#phAll").click()
                    expect(page.locator("#phListSaid")).to_contain_text(words, timeout=20_000)
                    expect(page).to_have_title(re.compile("^Stopped · "))
                    self.assertEqual(len(self._handed_in(STUDENT)) - asked, tries)
                    page.unroute(f"**/ops/portal-helper/{address}/")
        with live_server_paused(self.server_thread):
            self.assertEqual(
                set(PortalReading.objects.values_list("state", flat=True)), {"waiting"}
            )
        self.assertEqual(self.trouble, [])
