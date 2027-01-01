"""The panels of the dashboard (`/` and `/#<panel>`), in a real browser.

Each in English and Arabic: nothing cut, off the page, scrolling sideways or printed over other
text, at every width, with the normal and with wide fonts; every control big enough for a finger
on a phone; every text readable in light and dark; and what each panel does when it is used. The
people are made up, and their names are as long as real ones get. How it is measured is told in
`test_timetable_request_browser`.
"""

from __future__ import annotations

from django.contrib.auth.models import Group, User
from django.test import override_settings

from core.models import (
    Course,
    ElectiveCourse,
    ElectiveTermMapping,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
)
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.readable_names import person_name
from tests import test_timetable_request_demand_browser as sums
from tests.live_server_idle import live_server_paused
from tests.test_timetable_request_browser import (
    DESK,
    PHONE,
    STILL,
    UNREADABLE,
    _Browsers,
    expect,
)

LANGUAGES = ("en", "ar")
TABLET = {"width": 820, "height": 1100}

#: On a phone the page scrolls as a whole, and nothing in it by itself; and a name in the other
#: script does not turn the side its block begins at.
INSIDE = r"""() => {
  const said = [], name = (el) => `${el.tagName.toLowerCase()} ${el.id || el.className}`;
  for (const el of document.querySelectorAll('main *')) {
    if (!el.getClientRects().length || el.matches('input, textarea, select')) continue;
    const style = getComputedStyle(el);
    if (/auto|scroll/.test(style.overflowY) && el.scrollHeight > el.clientHeight + 1)
      said.push(`scrolls inside the page: ${name(el)}`);
    if (el.dir === 'auto' && style.display !== 'inline')
      said.push(`takes its side from its words: ${name(el)}`);
  }
  return said;
}"""

#: Names of courses and of people as long as real ones get.
COURSES = (
    "PROBABILITY AND STATISTICS FOR ENGINEERS",
    "ARTIFICIAL INTELLIGENCE PROGRAMMING",
    "CALCULUS II",
    "ISLAMIC STUDIES: ETHICS OF THE PROFESSION",
    "COMPUTER ORGANIZATION AND ARCHITECTURE",
)
PEOPLE = (
    "ABDULRAHMAN MOHAMMED ABDULAZIZ ALSUBAIE",
    "\u0639\u0628\u062f\u0627\u0644\u0631\u062d\u0645\u0646 \u0628\u0646 \u0645\u062d\u0645\u062f \u0627\u0644\u0633\u0628\u064a\u0639\u064a",
    "NOURA SALEH",
)
#: A student in the middle of the plan, and one who has failed what comes next.
MIDDLE, FAILED = 4_510_001, 4_510_002


def a_plan_and_its_students() -> None:
    """CS: ten terms of five courses, each after the one above it in the term before, with an
    elective in term 7 (two courses to choose from) and one in term 8 that nobody has named; and
    thirty students, who have passed the first terms and study the next."""
    save_defaults(1448, 1, 1448, 1)
    courses: dict[str, Course] = {}
    for term in range(1, 11):
        for n in range(1, 6):
            code, name = f"CS{term if term < 10 else 9}{n}{term % 10}", COURSES[(term + n) % 5]
            kind = "Program Elective" if (term, n) in {(7, 5), (8, 5)} else "Mandatory"
            if kind != "Mandatory":
                code = f"CS{term - 6}"
            ProgrammeRequirement.objects.create(
                program="CS", course_code=code, course_name=name, programme_term=term,
                credit_hours=2 + n % 3, type=kind,
            )  # fmt: skip
            courses[code] = Course.objects.create(
                course_code=code, description=name, credit_hours=2 + n % 3
            )
            if term > 1 and n < 5 and kind == "Mandatory":
                before = f"CS{term - 1}{n}{(term - 1) % 10}"
                Prerequisite.objects.create(
                    program="CS", course_code=code, prerequisite_course_code=before
                )
    Prerequisite.objects.create(
        program="CS", course_code="CS910", prerequisite_course_code="130(HOURS)"
    )
    for code in ("CS463", "CS468"):
        ElectiveTermMapping.objects.create(
            academic_year="1448", term=1, programme="CS", placeholder_code="CS1",
            elective=ElectiveCourse.objects.create(
                programme="CS", course_code=code, course_name=COURSES[1], credit_hours=3,
                prerequisites_csv="",
            ),
        )  # fmt: skip
    plan = list(ProgrammeRequirement.objects.order_by("programme_term", "course_code"))
    for n in range(1, 31):
        sid, level = 4_510_000 + n, 5 if n < 3 else 2 + n % 7
        Student.objects.create(
            student_id=sid, name=PEOPLE[n % 3], program="CS", section="F" if n % 3 == 0 else "M",
            status="ACTIVE WITH ACADEMIC WARNING 1" if n == 1 else "ACTIVE",
            gpa=1.8 if n % 5 == 0 else 2.0 + n / 12, total_earned_credits=15 * level,
            current_registered_credits=14,
        )  # fmt: skip
        for row in plan:
            late = sid == FAILED and row.programme_term == level
            status = (
                "failed" if late
                else "passed" if row.programme_term <= level
                else "studying" if row.programme_term == level + 1 and row.credit_hours > 2
                else None
            )  # fmt: skip
            if status:
                StudentCourse.objects.create(
                    student_id=sid, course=courses[row.course_code], status=status
                )


def the_super_admin() -> User:
    ensure_role_groups()
    user = User.objects.create_user(username="panels")
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    return user


class _Panels(_Browsers):
    def _ready(self, page, path: str) -> None:
        self._go(page, path)
        page.add_style_tag(content=STILL)

    def _fits(self, looks) -> None:
        """``looks``: who opens what, and what happens there before it is measured."""
        wrong: list[str] = []
        for who, path, before in looks:
            for language in LANGUAGES:
                page = self._page(self.people[who], language)
                self._ready(page, path)
                if before:
                    before(page)
                wrong += self._misfits(page, f"{language}, {who}, {path}")
                page.set_viewport_size({"width": 390, "height": 640})
                wrong += [f"{language}, {who}, {path}: {one}" for one in page.evaluate(INSIDE)]
                self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong[:60]]))

    def _reads(self, looks) -> None:
        weak: list[str] = []
        for who, path, before in looks:
            for theme in ("light", "dark"):
                page = self._page(self.people[who], theme=theme)
                self._ready(page, path)
                if before:
                    before(page)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 20, path)
                weak += [f"{theme}, {who}, {path}: {one}" for one in seen["weak"]]
                self._close()
        self.assertEqual(weak, [], "\n".join(["", *weak]))


@override_settings(ACCESS_ROLES_ENABLED=True)
class TheFirstPageTests(_Panels):
    """What waits today, of whoever is in charge of programmes and of an advisor."""

    _college = sums.ThePagesOfTheSumsTests._college
    LOOKS = (("head", "/", None), ("admin", "/", None), ("advisor", "/", None))

    def setUp(self) -> None:
        self.contexts, self.trouble = [], []
        self.addCleanup(self._close)
        with live_server_paused(self.server_thread):
            self.people = self._college()

    def test_everything_fits_and_a_finger_can_hit_it(self):
        self._fits(self.LOOKS)

    def test_every_text_can_be_read(self):
        self._reads(self.LOOKS)

    def test_a_press_anywhere_on_a_row_opens_what_it_is_about(self):
        page = self._page(self.people["head"])
        self._ready(page, "/")
        row = page.locator('.ov-needs tr[data-key="requests"]')
        number = row.locator(".ov-all").inner_text()
        self.assertGreater(int(number), 9)
        row.locator(".ov-note").click()
        page.wait_for_url("**/ops/timetable-requests/**")
        self.assertEqual(self.trouble, [])

    def test_an_advisor_reads_who_waits_and_can_look_at_one_kind(self):
        for viewport in (DESK, PHONE):
            page = self._page(self.people["advisor"], viewport=viewport)
            self._ready(page, "/")
            rows = page.locator("#ovQueue tbody tr:visible")
            # Ten of the list, the longest first, and the way to all of it.
            self.assertEqual(rows.count(), 10)
            waited = rows.locator(".ov-since").all_inner_texts()
            days = [int(one.split()[0]) if one != "Today" else 0 for one in waited]
            self.assertEqual(days, sorted(days, reverse=True))
            self.assertGreater(days[0], 2)
            expect(rows.first.locator(".ov-since")).to_have_class("ov-since is-late")
            expect(page.locator(".ov-more a")).to_contain_text("timetable requests")
            page.locator("#ovTab-questions").click()
            self.assertEqual(rows.count(), 0)
            expect(page.locator("#ovClear")).to_be_visible()
            expect(page.locator("#ovQueue")).to_have_attribute("aria-labelledby", "ovTab-questions")
            page.locator("#ovTab-requests").click()
            expect(page.locator("#ovClear")).to_be_hidden()
            self.assertEqual(rows.count(), 10)
            self._close()
        self.assertEqual(self.trouble, [])


class _OfThePlan(_Panels):
    """A panel that reads the plan and its students, as the super administrator sees it."""

    def setUp(self) -> None:
        self.contexts, self.trouble = [], []
        self.addCleanup(self._close)
        with live_server_paused(self.server_thread):
            a_plan_and_its_students()
            self.people = {"admin": the_super_admin()}

    def _open(self, path: str, **look):
        page = self._page(self.people["admin"], **look)
        self._ready(page, path)
        return page


class OneStudentTests(_OfThePlan):
    """The plan of one student: the map, the list, what to take next, the chosen course."""

    PATH = f"/?student_id={MIDDLE}#student"

    @staticmethod
    def _locked(page) -> None:
        page.locator("#sdRows tr").first.wait_for()
        page.locator("#sdTab-locked").click()
        page.locator("#spTargetStrategy").select_option("max")
        page.evaluate("document.getElementById('sdPlan').open = true")

    def test_everything_fits_and_a_finger_can_hit_it(self):
        wait = lambda page: page.locator("#sdRows tr").first.wait_for()  # noqa: E731
        self._fits(
            (
                ("admin", "/#student", None),
                ("admin", self.PATH, wait),
                ("admin", self.PATH, self._locked),
                ("admin", f"/?student_id={FAILED}#student", lambda p: p.click("#sdTab-all")),
            )
        )

    def test_every_text_can_be_read(self):
        self._reads((("admin", self.PATH, self._locked),))

    def test_a_number_and_enter_show_the_plan_and_the_address_keeps_it(self):
        page = self._open("/#student")
        expect(page.locator("#currentModule")).to_have_text("Student Recommender")
        expect(page.locator("#studentIdInput")).to_be_focused()
        expect(page.locator("#sdEmpty")).to_be_visible()
        expect(page.locator("#sdCsv")).to_be_hidden()
        page.keyboard.type(str(MIDDLE))
        page.keyboard.press("Enter")
        expect(page.locator("#sdName")).to_have_text(person_name(PEOPLE[1]))
        expect(page.locator("#sdStanding")).to_have_text("Academic warning 1")
        self.assertIn(f"student_id={MIDDLE}&year=1448&semester=1&mode=strict#student", page.url)
        # Every course of the plan is in one of the states, and on the map.
        counts = [int(one) for one in page.locator("#sdTabs .ux-tab-count").all_inner_texts()]
        self.assertEqual(sum(counts[:4]), counts[4])
        self.assertEqual(counts[4], page.locator("#sdMap .sd-chip").count())
        self.assertEqual(counts[0], page.locator("#sdRows tr").count())
        page.reload()
        expect(page.locator("#sdPassed")).to_have_text(str(counts[3]))
        self.assertEqual(self.trouble, [])

    def test_what_opens_a_course_is_a_choice(self):
        page = self._open(self.PATH)
        count = page.locator("#sdTab-open .ux-tab-count")
        expect(count).not_to_have_text("")
        strict = int(count.inner_text())
        page.get_by_text("Passed and studying", exact=True).click()
        page.wait_for_url("**mode=relaxed**")
        self.assertGreater(int(count.inner_text()), strict)
        self.assertIn(
            "eligibility_mode=relaxed", page.locator("#spCsvExport").get_attribute("href")
        )
        self.assertIn("mode=relaxed", page.locator("#studentCsvLink").get_attribute("href"))

    def test_the_map_and_the_list_speak_of_the_same_course(self):
        for viewport in (DESK, TABLET):
            page = self._open(self.PATH, viewport=viewport)
            rows = page.locator("#sdRows tr")
            rows.first.wait_for()
            chip = page.locator("#sdMap .sd-chip.is-locked").first
            code = chip.inner_text()
            chip.click()
            title = page.locator("#sdCourse h2")
            expect(title).to_contain_text(code)
            expect(title).to_be_in_viewport()
            expect(page.locator("#sdCourse")).to_contain_text("Locked")
            # A term of the map is a filter of the list, and the same press takes it away.
            page.locator('.sd-term[data-term="7"]').click()
            self.assertEqual(set(rows.locator(".sd-in").all_inner_texts()), {"7"})
            expect(page.locator("#sdTab-all")).to_have_class("ux-tab active")
            page.locator('[data-clear="term"]').click()
            self.assertEqual(rows.count(), page.locator("#sdMap .sd-chip").count())
            rows.nth(3).locator(".sd-name").click()
            expect(rows.nth(3)).to_have_class("sd-row selected")
            expect(title).to_contain_text(rows.nth(3).locator(".sd-code bdi").first.inner_text())
            self._close()

    def test_what_holds_the_most_back_narrows_the_locked(self):
        page = self._open(self.PATH)
        page.locator("#sdRows tr").first.wait_for()
        page.locator("#sdTab-locked").click()
        rows = page.locator("#sdRows tr")
        every = rows.count()
        first = page.locator("[data-waits]").first
        code, blocks = first.get_attribute("data-waits"), int(first.locator(".n").inner_text())
        first.click()
        self.assertEqual(rows.count(), blocks)
        self.assertLess(blocks, every)
        for said in rows.locator(".sd-lacks").all_inner_texts():
            self.assertIn(code.removesuffix("(HOURS)"), said)
        expect(page.locator(f'[data-waits="{code}"]')).to_be_focused()
        page.keyboard.press("Enter")
        self.assertEqual(rows.count(), every)
        page.locator("#sdFind").fill("no such course")
        expect(page.locator("#sdNone")).to_have_text("No course matches.")

    def test_the_next_term_fills_the_hours_asked_for(self):
        page = self._open(f"/?student_id={FAILED}#student")
        page.locator("#sdRows tr").first.wait_for()
        expect(page.locator("#spTargetCredits")).to_be_hidden()
        recommended = page.locator("#sdNext .row-code").all_inner_texts()
        # A course that was failed is one to take again.
        expect(page.locator("#sdRows")).to_contain_text("Failed before")
        self.assertTrue(recommended)
        page.locator("#spTargetStrategy").select_option("max")
        for hours in ("12", "15", "18"):
            page.locator(f'#spTargetCredits [value="{hours}"]').click()
            said = sum(int(one) for one in page.locator("#sdNext .row-end").all_inner_texts())
            self.assertTrue(0 < said <= int(hours))
            expect(page.locator("#sdNextHours")).to_have_text(f"{said} hours")
            marked = page.locator(".sd-mark .visually-hidden", has_text="In the next term")
            self.assertEqual(marked.count(), page.locator("#sdNext li").count())
        link = page.locator("#studentCtxFullProfile").get_attribute("href")
        self.assertEqual(link, f"/planner/?student={FAILED}")

    def test_a_number_nobody_has_says_so_and_the_next_one_works(self):
        page = self._open("/#student")
        page.fill("#studentIdInput", "999")
        with page.expect_response("**/report/student-plan/**"):
            page.keyboard.press("Enter")
        expect(page.locator("#sdError")).to_be_visible()
        expect(page.locator("#sdWork")).to_be_hidden()
        page.fill("#studentIdInput", str(MIDDLE))
        page.keyboard.press("Enter")
        expect(page.locator("#sdWork")).to_be_visible()
        expect(page.locator("#sdError")).to_be_hidden()
