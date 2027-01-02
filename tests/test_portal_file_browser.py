"""The students of a file one after the other, by the Chrome helper (``core/chrome_helper/``) in a real
browser.

How such a reading fails, waits and ends is the same for every list: test_portal_list_browser.py.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from core.models import PortalFileReading, Student
from tests.imitation_portal import pages_of
from tests.live_server_idle import live_server_paused
from tests.portal_helper_support import DROPS, NEW_NAME, STUDENT, PortalHelperBrowser, expect

OTHERS = (4990102, 4990103, 4990104)
#: The portal knows this student, and the site does not.
NEW = 4990109
TITLE = "Read students from the portal"
THESE = "Read these students"
HEAD = "student_id,program,section\n"


class PortalFileBrowserTests(PortalHelperBrowser):
    list_said, list_count = "#phFileSaid", "#phFileCount"

    def setUp(self) -> None:
        super().setUp()
        self._add(*OTHERS)
        self.portal.students[NEW] = pages_of(NEW, "New Name")
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        #: On the computer of the person.
        self.file = Path(folder.name) / "students.csv"

    def _write(self, *numbers: int) -> None:
        lines = (f"{one},CS2,{'M' if one == STUDENT else 'F'}\n" for one in numbers)
        self.file.write_text(HEAD + "".join(lines), encoding="utf-8")

    def _choose(self, page: Any, *numbers: int, new: int) -> None:
        self._write(*numbers)
        page.locator("#phFile").set_input_files(self.file)
        self._holds(page, len(numbers), new)

    def _holds(self, page: Any, students: int, new: int, moved: int = 0) -> None:
        figures = [str(students), str(new), str(moved)]
        expect(page.locator("#phFileHolds dd")).to_have_text(figures)

    def _hold_looks(self, page: Any, many: int) -> list[Any]:
        """The site has not said yet what the next files hold, so many of them. What it is asked later
        it answers."""
        held: list[Any] = []

        def hold(route: Any) -> None:
            if route.request.method == "POST" and len(held) < many:
                held.append(route)
            else:
                route.continue_()

        page.route("**/ops/portal-helper/file/", hold)
        return held

    def _hand_over(self, page: Any, *numbers: int) -> None:
        """The file is chosen, and nobody has looked at it yet."""
        self._write(*numbers)
        with page.expect_request("**/ops/portal-helper/file/"):
            page.locator("#phFile").set_input_files(self.file)
        self._ends(page, "Checking the file…")

    def _all_end(self, page: Any, words: str) -> None:
        expect(page.locator("#phListSaid")).to_have_text(words, timeout=40_000)

    def test_the_students_of_a_file_are_read_and_nobody_else(self) -> None:
        page = self._open()
        begin = page.get_by_role("button", name=THESE, exact=True)
        expect(begin).to_be_hidden()
        self._choose(page, STUDENT, OTHERS[1], NEW, new=1)
        expect(page.locator("#phFileBox")).to_contain_text("students.csv")
        expect(begin).to_be_disabled()
        self._sign_in(page)
        self.assertEqual(self._green(page), [THESE])
        with live_server_paused(self.server_thread):
            self.assertFalse(PortalFileReading.objects.exists(), "it began by itself")
        begin.click()
        self._ends(page, "Finished.")
        self._count(page, "3 of 3", read=3, fresh=3, refused=0, failed=0)
        self.assertEqual(self.portal.plans_of, [STUDENT, OTHERS[1], NEW])
        expect(page.get_by_role("heading", name="students.csv")).to_be_visible()
        self.assertEqual(page.title().partition(" | ")[0], f"Finished · {TITLE}")
        with live_server_paused(self.server_thread):
            names = dict(Student.objects.values_list("student_id", "name"))
        untouched = dict.fromkeys(OTHERS, "Name Before")
        self.assertEqual(
            names, {**untouched, STUDENT: NEW_NAME, OTHERS[1]: f"Name {OTHERS[1]}", NEW: "New Name"}
        )
        # The box waits for the next file, and the list of all students has not begun.
        expect(page.locator("#phFileBox")).to_contain_text("Choose a file or drop it here")
        expect(page.locator("#phFileHolds")).to_be_hidden()
        expect(begin).to_be_hidden()
        expect(page.locator("#phList")).to_be_hidden()
        self.assertEqual(self._green(page), ["Read all students"])
        self._what_left_the_portal_is_only_the_student()
        self.assertEqual(self.trouble, [])

    def test_it_stops_and_goes_on_beside_the_list_of_all(self) -> None:
        page = self._open()
        self._sign_in(page)
        with self._in_the_middle_of(OTHERS[0]):
            self._press(page, "Read all students")
            expect(page.locator("#phCount")).to_contain_text("1 of 4", timeout=20_000)
            self._press(page, "Stop")
        self._all_end(page, "Stopped.")
        self._choose(page, *OTHERS[1:], NEW, new=1)
        with self._in_the_middle_of(OTHERS[2]):
            self._press(page, THESE)
            self._count(page, "1 of 3", read=1)
            self.assertRegex(page.title(), rf"^33% · {TITLE}")
            # Nothing else can be read meanwhile, and no other file is taken.
            expect(page.locator("#phAll")).to_be_disabled()
            expect(page.locator("#phAnew")).to_be_disabled()
            expect(page.locator("#phFileBox")).to_have_js_property("inert", True)
            # What is being read stands over the other list.
            names = page.locator(".ph-list h2")
            expect(names).to_have_text(["students.csv", "All students"])
            self._press(page, "Stop")
        self._ends(page, "Stopped.")
        # Also in a browser that was closed meanwhile. It is said which file goes on.
        page.reload()
        go_on = page.locator("#phFileRead")
        expect(go_on).to_have_text("Go on")
        self._ends(page, "students.csv")
        expect(go_on).to_be_enabled()
        # Both lists have such a button now: green is the one of the file.
        self.assertEqual(self._green(page), ["Go on"])
        expect(go_on).to_have_class(re.compile("btn-primary"))
        go_on.click()
        self._ends(page, "Finished.")
        self._count(page, "3 of 3", read=3, fresh=3, refused=0, failed=0)
        self.assertEqual(self.portal.plans_of, [STUDENT, *OTHERS, NEW])
        # Who was read meanwhile is still on the list of all, which has lost nobody.
        expect(page.locator("#phCount")).to_contain_text("2 of 4")
        page.locator("#phAll").click()
        self._all_end(page, "Finished.")
        self.assertEqual(self.portal.plans_of[5:], [*OTHERS[1:]])

    def test_a_file_that_cannot_be_used_says_why_and_is_chosen_again(self) -> None:
        page = self._open()
        self._sign_in(page)
        self.file.write_text(f"{HEAD}{STUDENT},CS2,M\n{NEW},CS2,\n12,CS2,F\n", encoding="utf-8")
        field = page.locator("#phFile")
        field.set_input_files(self.file)
        wrong = (
            "Line 3: the section has to be M or F.",
            "Line 4: a student number has 7 digits.",
        )
        self._ends(page, " ".join(wrong))
        self.assertEqual(page.locator("#phFileSaid").inner_text(), "\n".join(wrong))
        expect(page.locator("#phFileBox")).to_contain_text("students.csv")
        expect(page.locator("#phFileRead")).to_be_hidden()
        self.assertEqual(self._green(page), ["Read all students"])
        # With the file still in it Chrome would not say that the same one is chosen once more.
        expect(field).to_have_value("")
        self._choose(page, STUDENT, NEW, new=1)
        expect(page.locator("#phFileSaid")).to_be_empty()
        page.get_by_role("button", name="Remove the file").click()
        expect(page.locator("#phFileHolds")).to_be_hidden()
        expect(page.locator("#phFileRead")).to_be_hidden()
        expect(page.locator("#phFileBox")).to_contain_text("Choose a file or drop it here")

    def test_a_file_that_chrome_cannot_open_is_said(self) -> None:
        """One that is gone again, or that another program keeps to itself."""
        page = self._open()
        page.evaluate("File.prototype.slice = () => ({ arrayBuffer: () => Promise.reject() })")
        self._write(STUDENT)
        page.locator("#phFile").set_input_files(self.file)
        expect(page.locator("#phFileSaid")).to_contain_text("Chrome could not open this file.")
        expect(page.locator("#phFileRead")).to_be_hidden()

    def test_what_is_read_is_the_file_as_it_was_looked_at(self) -> None:
        """Chrome gives nothing of a file any more that was saved again after it was chosen."""
        page = self._open()
        self._sign_in(page)
        self._choose(page, STUDENT, NEW, new=1)
        self._write(*OTHERS)
        self._press(page, THESE)
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, [STUDENT, NEW])

    def test_a_late_answer_about_an_earlier_file_changes_nothing(self) -> None:
        page = self._open()
        self._sign_in(page)
        held = self._hold_looks(page, 1)
        self._hand_over(page, *OTHERS)
        self._choose(page, NEW, new=1)
        with page.expect_response("**/ops/portal-helper/file/"):
            held[0].continue_()
        self._press(page, THESE)
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, [NEW])

    def test_while_a_file_is_looked_at_the_one_before_cannot_go_on(self) -> None:
        """Its button would read students of whom the box says nothing, and lose the new file."""
        page = self._open()
        self._sign_in(page)
        self._choose(page, *OTHERS, new=0)
        with self._in_the_middle_of(OTHERS[1]):
            self._press(page, THESE)
            self._count(page, "1 of 3")
            self._press(page, "Stop")
        self._ends(page, "Stopped.")
        button = page.locator("#phFileRead")
        expect(button).to_have_text("Go on")
        held = self._hold_looks(page, 2)
        self._hand_over(page, STUDENT)
        self._hand_over(page, NEW)
        expect(button).to_be_disabled()
        self.assertEqual(self._green(page), [])
        # The answer about the first of the two says nothing of the second. Back from another tab the
        # page looks anew what may be pressed.
        with page.expect_response("**/ops/portal-helper/file/"):
            held[0].continue_()
        page.wait_for_timeout(300)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(300)
        expect(button).to_be_disabled()
        self._ends(page, "Checking the file…")
        held[1].continue_()
        self._holds(page, 1, 1)
        expect(button).to_have_text(THESE)
        expect(button).to_be_enabled()
        # After one that cannot be used the file before goes on.
        self.file.write_text("nothing", encoding="utf-8")
        page.locator("#phFile").set_input_files(self.file)
        expect(page.locator("#phFileSaid")).to_contain_text("The first line has to name")
        expect(button).to_have_text("Go on")
        button.click()
        self._ends(page, "Finished.")
        self._count(page, "3 of 3", read=3, fresh=3, refused=0, failed=0)
        self.assertEqual(self.portal.plans_of, [*OTHERS])

    def test_a_file_from_a_window_that_was_open_is_looked_at_afterwards(self) -> None:
        """While its list is read the box takes none. But the list may have gone on by itself while the
        person was choosing the next file."""
        page = self._open()
        self._sign_in(page)
        self._choose(page, *OTHERS, new=0)
        button = page.locator("#phFileRead")
        with self._in_the_middle_of(OTHERS[1]):
            self._press(page, THESE)
            self._count(page, "1 of 3")
            self._write(NEW)
            page.locator("#phFile").set_input_files(self.file)
            expect(page.locator("#phFileBox button")).to_be_visible()
            expect(page.locator("#phFileHolds")).to_be_hidden()
            expect(button).to_have_text("Stop")
        self._holds(page, 1, 1)
        self._count(page, "3 of 3", read=3, fresh=3, refused=0, failed=0)
        self.assertEqual(self._green(page), [THESE])
        self._press(page, THESE)
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, [*OTHERS, NEW])

    def test_a_file_is_dropped_on_the_box_and_lost_nowhere_else(self) -> None:
        page = self._open()
        page.evaluate(
            """(text) => {
              const dataTransfer = new DataTransfer();
              dataTransfer.items.add(new File([text], 'dropped.csv'));
              document.getElementById('phFileBox').dispatchEvent(
                new DragEvent('drop', { dataTransfer, bubbles: true, cancelable: true }));
            }""",
            f"{HEAD}{NEW},CS2,F\n",
        )
        self._holds(page, 1, 1)
        expect(page.locator("#phFileBox")).to_contain_text("dropped.csv")
        # Beside it the browser would open the file, and leave the page.
        place = page.locator("#phStudentTitle").bounding_box()
        self.assertEqual(page.evaluate(DROPS, [place["x"] + 5, place["y"] + 5]), [True, True])
        expect(page.locator("#phFileBox")).to_contain_text("dropped.csv")

    def test_a_file_can_be_chosen_while_all_students_are_read(self) -> None:
        page = self._open()
        self._sign_in(page)
        these = page.get_by_role("button", name=THESE, exact=True)
        with self._in_the_middle_of(OTHERS[0]):
            self._press(page, "Read all students")
            expect(page.locator("#phCount")).to_contain_text("1 of 4", timeout=20_000)
            self._choose(page, NEW, new=1)
            expect(these).to_be_disabled()
            expect(page.locator("#phAll")).to_have_text("Stop")
        self._all_end(page, "Finished.")
        self.assertEqual(self._green(page), [THESE])
        these.click()
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, [STUDENT, *OTHERS, NEW])

    def test_another_file_ends_the_waiting_for_the_first(self) -> None:
        """Or the first would go on by itself, while the person wants the other one."""
        self.portal.late = 0.5
        page = self._open()
        tab = self._sign_in(page)
        self._choose(page, *OTHERS, new=0)
        self._press(page, THESE)
        self._count(page, "1 of 3")
        self.portal.sign_out_everybody()
        expect(page.locator("#phFileSaid")).to_contain_text("goes on by itself", timeout=20_000)
        self.assertRegex(page.title(), "^Waiting for you · ")
        self._choose(page, NEW, new=1)
        self.assertRegex(page.title(), f"^{TITLE}")
        read = len(self.portal.plans_of)
        self._press(page, "Open the portal")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        expect(page.locator("#phFileRead")).to_be_enabled(timeout=20_000)
        page.wait_for_timeout(1500)
        self.assertEqual(self.portal.plans_of[read:], [])
        self._press(page, THESE)
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of[read:], [NEW])

    def test_a_file_that_may_not_begin_now_stays_chosen(self) -> None:
        """As where the site has no backup of last night."""
        page = self._open()
        self._sign_in(page)
        self._choose(page, NEW, new=1)
        refusal = '{"ok": false, "error": "No backup.", "code": "backup_missing"}'
        page.route(
            "**/ops/portal-helper/file/",
            lambda route: route.fulfill(status=409, body=refusal)
            if route.request.method == "POST"
            else route.continue_(),
        )
        self._press(page, THESE)
        self._ends(page, "No backup.")
        self.assertRegex(page.title(), "^Stopped · ")
        self._holds(page, 1, 1)
        page.unroute("**/ops/portal-helper/file/")
        self._press(page, THESE)
        self._ends(page, "Finished.")
        self.assertEqual(self.portal.plans_of, [NEW])

    def test_who_is_not_on_the_site_is_named_by_the_number(self) -> None:
        del self.portal.students[NEW]
        page = self._open()
        self._sign_in(page)
        self._choose(page, STUDENT, NEW, new=1)
        page.get_by_role("button", name=THESE).press("Enter")
        self._ends(page, "Finished.")
        self._count(page, "2 of 2", read=1, fresh=1, refused=1, failed=0)
        expect(page.locator("#phFileNotRead tbody tr")).to_have_text(
            f"{NEW}CS2The portal has no student with this number."
        )
        # The button is gone, and with the keyboard one goes on from the box.
        expect(page.locator("#phFileRead")).to_be_hidden()
        expect(page.locator("#phFile")).to_be_focused()
