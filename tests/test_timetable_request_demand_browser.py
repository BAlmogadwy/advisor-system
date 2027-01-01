"""The pages that add the timetable requests up, in a real browser.

Nothing cut, off the page, scrolling sideways or printed over other text, at ten widths, in
English and Arabic, with the normal and with wide fonts; every control big enough for a finger
on a phone; every text readable in light and dark; the tabs, and the course beside the others,
with the mouse, on the keyboard and without scripts; and somebody goes from the college to a
department, to the requests behind a number and back, with no error on the way. The names are as
long as real ones get. How it is measured is told in `test_timetable_request_browser`.
"""

from __future__ import annotations

import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone

from core.models import AcademicAdvisor, CourseNeed, Student, TermSection, TimetableRequest
from core.services import real_sections, registration_day
from core.services import timetable_request_demand_copy as copy
from tests.access_kit import college as whole
from tests.access_kit import department, keep_superuser, person, role
from tests.live_server_idle import live_server_paused
from tests.request_demand_support import (
    NO,
    RUNNING,
    SUMS,
    add,
    advisors,
    college,
    move,
    need,
    section,
    send,
    student,
    ten_students,
    uploaded,
)
from tests.test_student_planner_browser import WIDTHS
from tests.test_timetable_request_browser import (
    DESK,
    LAYOUT,
    PHONE,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

T = copy.strings("en")

LONG = "SAMPLE ABDULRAHMAN ABDULMOHSEN ABDULLATIF ALMUTAIRI ALSHAMMARI"
LONG_AR = "عبدالرحمن عبدالمحسن عبداللطيف المطيري الشمري"
COURSE = {
    "course_name": "INTRODUCTION TO CONTEMPORARY INFORMATION ADMINISTRATION SYSTEMS",
    "course_name_ar": "مقدمة في أنظمة الإدارة المعلوماتية المعاصرة",
}


@override_settings(ACCESS_ROLES_ENABLED=True)
class _College(_Browsers):
    """A made-up college with requests of every kind, for whoever reads them."""

    def setUp(self) -> None:
        self.contexts, self.trouble = [], []
        self.addCleanup(self._close)
        with live_server_paused(self.server_thread):
            self.people = self._college()

    def _college(self) -> dict[str, User]:
        college()
        made = advisors()
        ten_students()
        # A long course with sections of two parts, more of them than there is room for, asked
        # for by students with long names whose advisor has one too.
        for n in range(1, 10):
            section("STAT201", f"M{n}", 40, 40 - n % 2)
            section("CS340", f"M{n}", 25, 25 - n % 3, programmes=("CS",))
            section("CS340", f"M{n + 20}", 25, 25, programmes=("CS",))
        AcademicAdvisor.objects.filter(advisor_id="9001").update(full_name=LONG)
        for n in range(1, 12):
            student(NO + 100 + n, advisor="9001", final=n % 4 == 0, name=LONG if n % 2 else LONG_AR)
            where = f"M{(n - 1) % 9 + 1} + M{(n - 1) % 9 + 21}"
            wanted = add("CS340", where, **COURSE)
            if n % 3 == 0:
                wanted = move("CS340", "M1 + M21", where, **COURSE)
            send(NO + 100 + n, wanted, add("STAT201", f"M{(n - 1) % 9 + 1}"), days=n)
        # One of each other kind: marked and not finished, refused, sent back with a message
        # since, and for another term.
        back = {
            "reopened_at": timezone.now() - timedelta(hours=2),
            "last_staff_action_at": timezone.now() - timedelta(hours=1),
            "last_student_activity_at": timezone.now(),
        }
        for n, answer, more in (
            (1, "DONE", {}),
            (2, "NOT_POSSIBLE:FULL", {}),
            (3, "DONE", back),
            (4, "NOT_POSSIBLE:FULL", back),
        ):
            student(NO + 200 + n, advisor="9001", name=LONG)
            change = add("CS323", "M1", answer=answer)
            send(NO + 200 + n, change, status="IN_REVIEW", **more)
        # Swaps, more of them than there is room for; sections that students only want to leave;
        # and all that the checks can find about one student at once.
        for n in range(1, 10):
            student(NO + 300 + n, advisor="9001", name=LONG)
            here, there = (n + 1) // 2 * 2 - 1, (n + 1) // 2 * 2
            held, wanted = (here, there) if n % 2 else (there, here)
            change = move("CS340", f"M{held}", f"M{wanted}" if n < 9 else "M8", **COURSE)
            send(NO + 300 + n, change)
        section("CS390", "M1", at=("SUN", "08:10", "09:00"), programmes=("CS",))
        section("CS391", "M1", at=("SUN", "08:30", "09:20"), programmes=("IS",))
        section("CS392", "M1", at=None, programmes=("CS",))
        student(NO + 320, advisor="9001", name=LONG)
        codes = ("CS390", "CS391", "CS392", "CS393", "CS394", "CS395", "CS396")
        send(NO + 320, *(add(code, "M1", **COURSE) for code in codes))
        # Students who need a course and ask for it in no request: of more programmes than there is
        # room for; where a seat is free for some of them; and where another college teaches it.
        section("CS455", "F1", 25, 25, programmes=("CS", "CS2", "AI"))
        section("CS455", "F2", 25, 24, programmes=("CS",))
        programmes = ("CS", "CS2", "AI", "AI2", "DS", "DS2", "IS", "IS2", "COE", "COE2")
        for n in range(1, 21):
            sid = NO + 400 + n
            student(sid, programmes[n % 10], "F" if n % 3 else "M", final=n % 4 == 0)
            need(sid, "CS455", name=COURSE["course_name"], days=n % 7)
            if n < 6:
                need(sid, "CS340", "PHYS140", "IS302", name=COURSE["course_name"])
        for side in "MF":
            uploaded(side, timezone.now().isoformat())
        section("CS323", "M9", term=RUNNING)
        student(NO + 210, advisor="9001")
        send(NO + 210, add("CS323", "M9"), term=RUNNING)
        TermSection.objects.filter(course_key="CS323", section="F1").update(closed=True)
        return {
            "advisor": made.omar,
            "head": person("head", role("head", department("CS"))),
            "vice": person("vice", role("vice_dean", whole())),
            # Whoever may set the last day to change registration, which nobody has.
            "admin": keep_superuser(),
        }


class ThePagesOfTheSumsTests(_College):
    PAGES = (
        ("a head's department", "head", SUMS),
        ("a course that the address names", "head", f"{SUMS}?course=CS455"),
        ("the advisors of a department", "head", f"{SUMS}#rqdAdvisors"),
        ("the courses that others teach", "head", f"{SUMS}#rqdOutside"),
        ("what stands in the way", "head", f"{SUMS}#rqdWay"),
        ("the college", "vice", SUMS),
        ("its departments", "vice", f"{SUMS}#rqdDepartments"),
        ("a department of the college", "vice", f"{SUMS}?department=IS"),
        ("the college, without its last day", "admin", SUMS),
    )

    def _look(self, page, path: str) -> None:
        """A page of its own at a desk, once the course beside the list has come."""
        page.set_viewport_size(DESK)
        page.goto("about:blank")
        self._go(page, path)
        page.add_style_tag(content=STILL)
        if page.locator("#rqdCourse").count():
            page.locator("#rqdCourse [data-beside-part]").wait_for(state="attached")

    def _wrong(self, language: str, pages) -> list[str]:
        wrong: list[str] = []
        browsers: dict = {}
        for name, who, path in pages:
            if who not in browsers:
                browsers[who] = self._page(self.people[who], language)
            page = browsers[who]
            self._look(page, path)
            where = f"{language}: {name}"
            wrong += self._misfits(page, where, widths=(*WIDTHS, 1100, 820, 320))
        return wrong

    def _last_day(self) -> None:
        with live_server_paused(self.server_thread):
            day = timezone.localdate() + timedelta(days=9)
            registration_day.set_day(real_sections.planned(), day)

    def test_in_english_nothing_is_cut_and_a_finger_can_hit_every_control(self):
        wrong = self._wrong("en", self.PAGES)
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_in_arabic_nothing_is_cut_and_a_finger_can_hit_every_control(self):
        wrong = self._wrong("ar", self.PAGES)
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_without_seat_numbers_and_without_requests_the_pages_fit_too(self):
        self._last_day()
        with live_server_paused(self.server_thread):
            TermSection.objects.update(available_capacity=None, registered_count=None)
        wrong = self._wrong("ar", (self.PAGES[1], self.PAGES[3], self.PAGES[6], self.PAGES[8]))
        with live_server_paused(self.server_thread):
            TimetableRequest.objects.all().delete()
        wrong += self._wrong("en", (self.PAGES[0], self.PAGES[6]))
        with live_server_paused(self.server_thread):
            CourseNeed.objects.all().delete()
        wrong += self._wrong("en", (self.PAGES[0], self.PAGES[8]))
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_the_main_numbers_on_the_first_page_fit_and_can_be_read(self):
        """The rest of that page has tests of its own, so it is taken off before the measuring."""
        others = "#overview > .fig-line, #overview .work-side, #overview .work-main > .table-wrap"
        alone = f"document.querySelectorAll('{others}').forEach((x) => x.remove())"
        wrong: list[str] = []
        for who in ("head", "vice", "admin"):
            for language, theme in (("en", "light"), ("ar", "dark")):
                where = f"the first page of the {who}, {language}, {theme}"
                page = self._page(self.people[who], language, theme=theme)
                self._go(page, "/")
                page.add_style_tag(content=STILL)
                page.evaluate(alone)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 14, where)
                wrong += [f"{where}: {one}" for one in seen["weak"]]
                # Nothing of a digit reaches below its line, only the box of its large font.
                digits = re.compile(r'text on text: bdi "[\d–]+" / span\.db-fig-n ')
                found = self._misfits(page, where, "#dccAsks")
                wrong += [one for one in found if not digits.search(one)]
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_the_numbers_stand_in_one_row_and_on_a_phone_in_two_columns(self):
        boxes = "(all) => all.map((x) => x.getBoundingClientRect()).filter((x) => x.width)"
        self._last_day()
        for path, each, seen_at in (
            # The last day is one of them where the bar has no room for it.
            (SUMS, "#rqdFigures > div", {1440: [6], 390: [2, 2, 2, 1]}),
            ("/", "#dccAsks .db-fig", {1280: [5], 390: [2, 2, 1]}),
        ):
            for width, rows in seen_at.items():
                page = self._page(
                    self.people["head"], viewport={"width": width, "height": DESK["height"]}
                )
                self._go(page, path)
                page.add_style_tag(content=STILL)
                seen = page.locator(each).evaluate_all(boxes)
                tops = [round(one["top"]) for one in seen]
                where = f"{path} at {width}"
                self.assertEqual([tops.count(top) for top in sorted(set(tops))], rows, where)
                if width == PHONE["width"]:
                    self.assertGreater(seen[-1]["width"], 1.9 * seen[0]["width"], where)
                self._close()
        self.assertEqual(self.trouble, [])

    def test_the_last_day_is_in_sight_once_at_every_width(self):
        self._last_day()
        for path in (SUMS, f"{SUMS}?department=IS"):
            page = self._page(self.people["admin"])
            self._go(page, path)
            for width in (1440, 1280, 1279, 1025, 1024, 768, 390):
                page.set_viewport_size({"width": width, "height": 900})
                shown = page.locator("#rqdLastDay, .rqd-day-too").filter(visible=True)
                expect(shown).to_have_count(1)
                expect(shown).to_contain_text(T["last_day"])
                expect(page.get_by_role("link", name=T["change_day"])).to_have_count(1)
            self._close()
        self.assertEqual(self.trouble, [])

    def test_in_arabic_an_english_name_does_not_run_into_the_code(self):
        """Side by side the two would be read as one English phrase, from its wrong end."""
        for viewport in (PHONE, DESK):
            page = self._page(self.people["head"], "ar", viewport=viewport)
            self._go(page, f"{SUMS}?course=CS455")
            code, name = page.locator("#rqdCourseName > bdi").evaluate_all(
                "(all) => all.map((x) => x.getBoundingClientRect())"
            )
            self.assertGreaterEqual(name["top"], code["bottom"] - 1)
            self._close()

    def test_only_a_number_that_opens_something_answers_the_mouse(self):
        """In light and in dark: a figure of nobody must not look like a link."""
        with live_server_paused(self.server_thread):
            Student.objects.update(status="ACTIVE")
        looks = "(x) => { const s = getComputedStyle(x); return [s.color, s.textDecorationLine]; }"
        for theme in ("light", "dark"):
            page = self._page(self.people["head"], theme=theme)
            self._go(page, "/")
            page.add_style_tag(content=STILL)
            answers = {}
            for key in ("long", "final"):
                box = page.locator(f"#dccAsks [data-key='{key}']")
                parts = [box.locator(".db-fig-k"), box.locator("strong")]
                page.mouse.move(0, 0)
                before = [part.evaluate(looks) for part in parts]
                box.hover()
                answers[key] = [
                    part.evaluate(looks) != was for part, was in zip(parts, before, strict=True)
                ]
            self.assertEqual(answers, {"long": [True, True], "final": [False, False]}, theme)
        self.assertEqual(self.trouble, [])

    def test_from_the_first_page_to_the_requests_behind_a_number(self):
        for who, viewport in (("head", DESK), ("vice", PHONE)):
            page = self._page(self.people[who], viewport=viewport)
            self._go(page, "/")
            box = page.locator("#dccAsks [data-key='long']")
            number = int(box.locator("strong").inner_text())
            self.assertGreater(number, 3)
            box.click()
            expect(page.locator("#ttrTab-open .ux-tab-count")).to_have_text(str(number))
            expect(page.locator("#ttrFilters")).to_contain_text("Waiting 3 working days or more")
            # From there back to the sums, where the same number leads to the same requests.
            page.locator("#ttrBack").click()
            number_there = page.locator("#rqdFigures [data-key='long'] dd").first
            expect(number_there).to_have_text(str(number))
            box = number_there.bounding_box()
            page.mouse.click(box["x"] + 4, box["y"] + box["height"] / 2)
            expect(page.locator("#ttrTab-open .ux-tab-count")).to_have_text(str(number))
            # And from the first page to the course in its first line.
            self._go(page, "/")
            page.locator("#dccAsksFirst a").click()
            expect(page.locator("#rqdCourseName")).to_be_in_viewport()
            self._close()
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self):
        weak: list[str] = []
        for theme in ("light", "dark"):
            browsers: dict = {}
            for name, who, path in self.PAGES:
                if who not in browsers:
                    browsers[who] = self._page(self.people[who], theme=theme)
                page = browsers[who]
                self._look(page, path)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 20, name)
                weak += [f"{theme}, {name}: {one}" for one in seen["weak"]]
        self.assertEqual(self.trouble, [])
        self.assertEqual(weak, [], "\n".join(["", *weak]))

    def test_one_part_is_shown_at_a_time_and_the_address_says_which(self):
        page = self._page(self.people["head"])
        self._go(page, SUMS)
        tabs, parts = page.get_by_role("tab"), page.locator(".rqd-panel").filter(visible=True)
        names = [T["tab_courses"], T["tab_advisors"], T["tab_outside"], T["way"]]
        said = [re.sub(r"\s*\d+$", "", one).strip() for one in tabs.all_inner_texts()]
        self.assertEqual(said, names)
        for n in (1, 2, 3, 0):
            tabs.nth(n).click()
            expect(parts).to_have_count(1)
            expect(parts).to_have_id(tabs.nth(n).get_attribute("aria-controls"))
            expect(page.locator("[role=tab][aria-selected=true]")).to_have_count(1)
            expect(tabs.nth(n)).to_have_attribute("aria-selected", "true")
            self.assertEqual(
                urlsplit(page.url).fragment, ["", "rqdAdvisors", "rqdOutside", "rqdWay"][n]
            )
        # On the keyboard the arrows go from one to the next, and the part is the next stop.
        tabs.nth(0).focus()
        page.keyboard.press("ArrowRight")
        expect(tabs.nth(1)).to_be_focused()
        expect(parts).to_have_id("rqdPane-advisors")
        # Left and come back to, the same part is open. A name in the address opens its part.
        page.reload()
        expect(parts).to_have_id("rqdPane-advisors")
        page.evaluate("window.location.hash = '#rqdRefused'")
        expect(parts).to_have_id("rqdPane-way")
        expect(tabs.nth(3)).to_have_attribute("aria-selected", "true")
        self.assertEqual(self.trouble, [])

    def _courses(self, page):
        """The rows of the courses, the panel beside them and the name of the one that is open."""
        side = page.get_by_role("complementary", name=T["course_open"])
        return page.locator("#rqdPane-courses tbody tr"), side, side.locator("#rqdCourseName")

    def test_a_course_opens_beside_the_others(self):
        page = self._page(self.people["head"])
        self._go(page, SUMS)
        rows, _side, name = self._courses(page)
        # The one that most students ask for is there by itself.
        expect(name).to_contain_text(rows.nth(0).locator("th bdi").inner_text())
        page.evaluate("window.stillHere = true")
        # A press anywhere in a row, and one on its name.
        last = rows.filter(has_text="CS323")
        for row, where in ((rows.nth(3), "td.num >> nth=0"), (last, "th a")):
            row.locator(where).click()
            expect(name).to_contain_text(row.locator("th bdi").inner_text())
            expect(page.locator("#rqdPane-courses tr.selected")).to_have_count(1)
            expect(row).to_have_class("selected")
            query = parse_qs(urlsplit(page.url).query)
            self.assertEqual(query, {"open": [row.get_attribute("data-ref")]})
        self.assertTrue(page.evaluate("window.stillHere === true"), "the page was loaded again")
        # Its requests open from there, and the way back leads to the same course.
        page.locator("#rqdOpen").click()
        expect(page.locator("#ttrList")).to_be_visible()
        page.go_back()
        expect(name).to_contain_text("CS323")
        self.assertEqual(self.trouble, [])

    def test_on_the_keyboard_a_course_is_opened_and_closed_again(self):
        page = self._page(self.people["head"])
        self._go(page, SUMS)
        rows, side, name = self._courses(page)
        row, close = rows.nth(2), side.get_by_role("button", name=T["close"])
        expect(name).to_be_visible()
        row.locator("a").focus()
        page.keyboard.press("Enter")
        expect(name).to_contain_text(row.locator("th bdi").inner_text())
        expect(close).to_be_focused()
        page.keyboard.press("Escape")
        expect(side).to_be_hidden()
        expect(row.locator("a")).to_be_focused()
        self.assertEqual(urlsplit(page.url).query, "")
        # Who closed it finds it closed, until a course is pressed.
        page.reload()
        expect(rows.nth(0)).to_be_visible()
        expect(side).to_be_hidden()
        row.locator("a").click()
        expect(name).to_contain_text(row.locator("th bdi").inner_text())
        self.assertEqual(self.trouble, [])

    def test_a_course_that_the_address_names_is_one_of_the_list_or_the_page(self):
        path = f"{SUMS}?course=CS455"
        page = self._page(self.people["head"])
        self._go(page, path)
        rows, _side, name = self._courses(page)
        expect(name).to_contain_text("CS455")
        expect(page.locator("#rqdPane-courses tr.selected")).to_be_in_viewport()
        expect(page.locator("#rqdPane-courses tr.selected th")).to_have_text("CS455")
        query = parse_qs(urlsplit(page.url).query)
        self.assertEqual([*query], ["open"], "another course could not be told from this one")
        page.reload()
        expect(name).to_contain_text("CS455")
        # Without room for two things it is the whole page, with the way back to the others.
        for viewport in (PHONE, {"width": 1024, "height": 768}):
            page = self._page(self.people["head"], viewport=viewport)
            self._go(page, path)
            rows, _side, name = self._courses(page)
            expect(name).to_be_in_viewport()
            expect(rows.nth(0)).to_be_hidden()
            expect(page.locator("#rqdFigures")).to_be_hidden()
            expect(page.locator("#rqdTabs")).to_be_hidden()
            page.locator("#rqdBack").click()
            expect(rows.nth(0)).to_be_visible()
            expect(name).to_have_count(0)
            address = urlsplit(page.url)
            self.assertEqual((address.path, address.query), (SUMS, ""))
        self.assertEqual(self.trouble, [])

    def test_a_department_is_chosen_at_a_desk_and_opened_on_a_phone(self):
        page = self._page(self.people["vice"])
        self._go(page, SUMS)
        pick = page.get_by_role("combobox", name=T["col_department"])
        pick.select_option("CS")
        page.wait_for_url("**?department=CS*")
        expect(pick).to_have_value("CS")
        expect(page.get_by_role("tab", name=T["tab_advisors"])).to_be_visible()
        page.go_back()
        expect(page.get_by_role("tab", name=T["tab_departments"])).to_be_visible()
        expect(pick).to_have_value("")
        # Nor does a browser that kept the page as it was left show the choice made there.
        page.evaluate("""() => {
          document.querySelector('#rqdPick select').value = 'CS';
          window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
        }""")
        expect(pick).to_have_value("")
        phone = self._page(self.people["vice"], viewport=PHONE)
        self._go(phone, SUMS)
        expect(phone.locator("#rqdPick")).to_be_hidden()
        phone.get_by_role("tab", name=T["tab_departments"]).click()
        row = phone.locator("#rqdPane-departments tbody tr", has_text="Computer Science")
        box = row.bounding_box()
        row.click(position={"x": box["width"] * 0.7, "y": box["height"] - 8})
        phone.wait_for_url("**?department=CS*")
        expect(phone.locator(".page-header")).to_contain_text("Computer Science")
        phone.locator("#rqdBack").click()
        expect(phone.get_by_role("tab", name=T["tab_departments"])).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_without_scripts_every_part_stands_on_the_page(self):
        for viewport in (DESK, PHONE):
            page = self._page(self.people["vice"], viewport=viewport, script=False)
            self._go(page, SUMS)
            for name in ("rqdCourses", "rqdDepartments", "rqdOutside", "rqdWay"):
                expect(page.locator(f"#{name}")).to_be_visible()
                expect(page.locator(f"section[aria-labelledby={name}]")).to_be_visible()
            expect(page.locator("#rqdTabs")).to_be_hidden()
            self.assertEqual(page.evaluate(LAYOUT)["problems"], [])
            row = page.locator("#rqdPane-courses tbody tr").nth(2)
            code = row.locator("th bdi").inner_text()
            row.locator("th a").click()
            page.wait_for_url(f"**course={code}*")
            expect(page.locator("#rqdCourseName")).to_contain_text(code)
            expect(page.locator("#rqdPane-courses .beside-close")).to_be_hidden()
            self.assertEqual(page.evaluate(LAYOUT)["problems"], [])
            if viewport is DESK:
                page.locator("#rqdPick select").select_option("CS")
                page.locator("#rqdPick button").click()
                page.wait_for_url("**?department=CS*")
                expect(page.locator("#rqdAdvisors")).to_be_visible()
            self._close()
        self.assertEqual(self.trouble, [])

    def test_from_the_college_to_the_requests_behind_a_number_and_back(self):
        for viewport in (DESK, PHONE):
            page = self._page(self.people["vice"], viewport=viewport)
            self._go(page, SUMS)
            page.get_by_role("tab", name=T["tab_departments"]).click()
            page.get_by_role("link", name="Computer Science", exact=True).click()
            page.wait_for_url("**?department=CS*")
            page.locator("#rqdPane-courses").get_by_role("link", name="CS323").click()
            expect(page.locator("#rqdCourseName")).to_contain_text("CS323")
            expect(page.locator("#rqdCourseName")).to_be_in_viewport()
            label = page.locator("#rqdOpen").inner_text()
            page.locator("#rqdOpen").click()
            expect(page.locator("#ttrList")).to_be_visible()
            number = label.split("department's ")[1].split()[0]
            self.assertEqual(page.locator("#ttrList tbody tr").count(), int(number))
            page.locator("#ttrView-course").click()
            expect(page.locator("#ttrByCourse")).to_be_visible()
            page.locator("#ttrBack").click()
            expect(page.locator("#rqdCourseName")).to_contain_text("CS323")
            self._close()
        self.assertEqual(self.trouble, [])
