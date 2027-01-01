"""The pages that add the timetable requests up, and the list by course, in a real browser.

Nothing cut, off the page, scrolling sideways or printed over other text, at seven widths, in
English and Arabic, with the normal and with wide fonts; every control big enough for a finger
on a phone; every text readable in light and dark; and somebody goes from the college to a
department, to the requests behind a number and back, with no error on the way. The names are as
long as real ones get. How it is measured is told in `test_timetable_request_browser`.
"""

from __future__ import annotations

import re
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone

from core.models import AcademicAdvisor, Student, TermSection, TimetableRequest
from tests.access_kit import college as whole
from tests.access_kit import department, keep_superuser, person, role
from tests.live_server_idle import live_server_paused
from tests.request_demand_support import (
    LIST,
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
from tests.test_timetable_request_browser import (
    DESK,
    PHONE,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

LONG = "SAMPLE ABDULRAHMAN ABDULMOHSEN ABDULLATIF ALMUTAIRI ALSHAMMARI"
LONG_AR = "عبدالرحمن عبدالمحسن عبداللطيف المطيري الشمري"
COURSE = {
    "course_name": "INTRODUCTION TO CONTEMPORARY INFORMATION ADMINISTRATION SYSTEMS",
    "course_name_ar": "مقدمة في أنظمة الإدارة المعلوماتية المعاصرة",
}


@override_settings(ACCESS_ROLES_ENABLED=True)
class ThePagesOfTheSumsTests(_Browsers):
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

    PAGES = (
        ("a head's department", "head", SUMS),
        ("a head's department, all of it", "head", f"{SUMS}?course=CS323&all=1"),
        ("a course in which students find no seat", "head", f"{SUMS}?course=CS455"),
        ("the college", "vice", SUMS),
        ("a department of the college", "vice", f"{SUMS}?department=IS"),
        ("the college, without its last day", "admin", SUMS),
        ("an advisor's list", "advisor", LIST),
        ("an advisor's list by course", "advisor", f"{LIST}?view=course"),
        ("a list that one of its own numbers opened", "advisor", f"{LIST}?view=course&long=1"),
        (
            "a list that a number opened",
            "head",
            f"{LIST}?tab=open&view=course&department=CS&course=CS340&advisor=9001",
        ),
        ("a list to look at", "vice", f"{LIST}?tab=open&view=course"),
        ("a line of what stands in the way", "vice", f"{LIST}?tab=open&way=SECTION_FULL"),
    )

    def _wrong(self, language: str, pages) -> list[str]:
        wrong: list[str] = []
        browsers: dict = {}
        for name, who, path in pages:
            if who not in browsers:
                browsers[who] = self._page(self.people[who], language)
            page = browsers[who]
            page.set_viewport_size(DESK)
            self._go(page, path)
            page.add_style_tag(content=STILL)
            wrong += self._misfits(page, f"{language}: {name}")
        return wrong

    def test_in_english_nothing_is_cut_and_a_finger_can_hit_every_control(self):
        wrong = self._wrong("en", self.PAGES)
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_in_arabic_nothing_is_cut_and_a_finger_can_hit_every_control(self):
        wrong = self._wrong("ar", self.PAGES)
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_without_seat_numbers_and_without_requests_the_pages_fit_too(self):
        with live_server_paused(self.server_thread):
            TermSection.objects.update(available_capacity=None, registered_count=None)
        few = [one for one in self.PAGES if one[1] != "advisor"][:4]
        wrong = self._wrong("ar", few)
        with live_server_paused(self.server_thread):
            TimetableRequest.objects.all().delete()
        wrong += self._wrong("en", few)
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_the_main_numbers_on_the_first_page_fit_and_can_be_read(self):
        """The rest of that page has tests of its own, so it is taken off before the measuring."""
        others = "#overview > .db-figs, #overview .work-side, #overview .work-main > .table-wrap"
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

    def test_the_five_numbers_stand_in_one_row_and_on_a_phone_the_last_has_its_own(self):
        boxes = "(all) => all.map((x) => x.getBoundingClientRect())"
        for path, each in ((SUMS, "#rqdFigures > div"), ("/", "#dccAsks .db-fig")):
            for viewport, rows in ((DESK, [5]), (PHONE, [2, 2, 1])):
                page = self._page(self.people["head"], viewport=viewport)
                self._go(page, path)
                page.add_style_tag(content=STILL)
                seen = page.locator(each).evaluate_all(boxes)
                tops = [round(one["top"]) for one in seen]
                self.assertEqual([tops.count(top) for top in sorted(set(tops))], rows, path)
                if viewport is PHONE:
                    self.assertGreater(seen[-1]["width"], 1.9 * seen[0]["width"], path)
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
            expect(page.locator("#ttrTab-open .ttfs-count")).to_have_text(str(number))
            expect(page.locator("#ttrFilters")).to_contain_text("Waiting 3 working days or more")
            # From there back to the sums, and from the first page to the course in its first line.
            page.locator("#ttrBack").click()
            expect(page.locator("#rqdFigures [data-key='long'] dd").first).to_have_text(str(number))
            self._go(page, "/")
            page.locator("#dccAsksFirst a").click()
            expect(page.locator("#rqdCourse")).to_be_in_viewport()
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self):
        weak: list[str] = []
        for theme in ("light", "dark"):
            browsers: dict = {}
            for name, who, path in self.PAGES:
                if who not in browsers:
                    browsers[who] = self._page(self.people[who], theme=theme)
                page = browsers[who]
                self._go(page, path)
                page.add_style_tag(content=STILL)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 20, name)
                weak += [f"{theme}, {name}: {one}" for one in seen["weak"]]
        self.assertEqual(self.trouble, [])
        self.assertEqual(weak, [], "\n".join(["", *weak]))

    def test_an_advisor_presses_a_number_and_presses_it_again(self):
        for viewport in (DESK, PHONE):
            page = self._page(self.people["advisor"], viewport=viewport)
            self._go(page, f"{LIST}?view=course")
            box = page.locator("#rqdFigures [data-key='long']")
            number = int(box.locator("dd").first.inner_text())
            self.assertGreater(number, 3)
            box.get_by_role("link").click()
            # Its number is the one of the tab now, and it is seen to be the one pressed.
            expect(page.locator("#ttrTab-action .ttfs-count")).to_have_text(str(number))
            expect(page.locator("#ttrFilters")).to_contain_text("Waiting 3 working days or more")
            link = page.locator("#rqdFigures [data-key='long'] a")
            expect(link).to_have_attribute("aria-current", "true")
            link.click()
            expect(page.locator("#ttrFilters")).to_have_count(0)
            expect(page.locator("#ttrByCourse")).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_from_the_college_to_the_requests_behind_a_number_and_back(self):
        for viewport in (DESK, PHONE):
            page = self._page(self.people["vice"], viewport=viewport)
            self._go(page, SUMS)
            page.get_by_role("link", name="Computer Science", exact=True).click()
            expect(page.locator("#rqdAdvisors")).to_be_visible()
            page.locator("section[aria-labelledby='rqdCourses']").get_by_role(
                "link", name="CS323"
            ).click()
            # The course that was pressed is the one in sight, also where it stands below.
            expect(page.locator("#rqdCourseName")).to_contain_text("CS323")
            expect(page.locator("#rqdCourse")).to_be_in_viewport()
            label = page.locator("#rqdOpen").inner_text()
            page.locator("#rqdOpen").click()
            expect(page.locator("#ttrList")).to_be_visible()
            number = label.split("department's ")[1].split()[0]
            self.assertEqual(page.locator("#ttrList tbody tr").count(), int(number))
            page.locator("#ttrView-course").click()
            expect(page.locator("#ttrByCourse")).to_be_visible()
            page.locator("#ttrBack").click()
            expect(page.locator("#rqdCourseName")).to_contain_text("CS323")
        self.assertEqual(self.trouble, [])
