"""The panels of the dashboard (`/` and `/#<panel>`), in a real browser.

Each in English and Arabic: nothing cut, off the page, scrolling sideways or printed over other
text, at every width, with the normal and with wide fonts; every control big enough for a finger
on a phone; every text readable in light and dark; and what each panel does when it is used. The
people are made up, and their names are as long as real ones get. How it is measured is told in
`test_timetable_request_browser`.
"""

from __future__ import annotations

import itertools
import re
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import Group, User
from django.test import override_settings

from core.models import (
    AcademicAdvisor,
    Course,
    Department,
    ElectiveCourse,
    Prerequisite,
    Programme,
    ProgrammeRequirement,
    Student,
    StudentCourse,
)
from core.report_views import _parse_join_years
from core.services.academic_settings import save_defaults
from core.services.conflict_matrix import build_conflict_matrix_report
from core.services.rbac import ROLE_SUPER_ADMIN, ensure_role_groups
from core.services.readable_names import course_name, person_name
from tests import test_timetable_request_demand_browser as sums
from tests.electives_support import map_elective
from tests.live_server_idle import live_server_paused
from tests.request_demand_support import section
from tests.test_on_paper_browser import LOST
from tests.test_plan_map_browser import BROKEN
from tests.test_timetable_request_browser import (
    DESK,
    PHONE,
    STILL,
    UNREADABLE,
    WIDTHS,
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
    if (el.dir === 'auto' && style.display !== 'inline' && style.textAlign === 'start')
      said.push(`takes its side from its words: ${name(el)}`);
  }
  return said;
}"""

#: What a part keeps back at its side: paper has no scrollbar.
BESIDE = r"""() => [...document.querySelectorAll('.panel.active *')]
  .filter((el) => el.checkVisibility() && el.clientWidth > 2 && el.scrollWidth > el.clientWidth + 2
    && !el.matches('select, input, .visually-hidden') && getComputedStyle(el).overflowX !== 'visible')
  .map((el) => `cut at the side: ${el.tagName.toLowerCase()}#${el.id}.${el.className}`)"""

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
        map_elective(
            academic_year="1448", term=1, programme="CS", placeholder_code="CS1",
            elective=ElectiveCourse.objects.create(
                programme="CS", course_code=code, course_name=COURSES[1], credit_hours=4,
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

    def _fits(self, looks, scrolls: str = "") -> None:
        """``looks``: who opens what, and what happens there before it is measured; and, where a
        part floats over the page, that part, which is then measured by itself. ``scrolls`` is a
        drawing that a window narrower than 1280 moves sideways in its own place."""
        wrong: list[str] = []
        for who, path, before, *part in looks:
            for language in LANGUAGES:
                page = self._page(self.people[who], language)
                self._ready(page, path)
                if before:
                    before(page)
                wrong += self._misfits(page, f"{language}, {who}, {path}", *part)
                page.set_viewport_size({"width": 390, "height": 640})
                wrong += [f"{language}, {who}, {path}: {one}" for one in page.evaluate(INSIDE)]
                self._close()
        if scrolls:
            narrow = re.compile(rf", 1(?:024|152): scrolls sideways: {scrolls}\b")
            wrong = [one for one in wrong if not narrow.search(one)]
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


@override_settings(ACCESS_ROLES_ENABLED=True, TIMETABLE_FEEDBACK_ENABLED=True)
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
            expect(page.locator("#ovTabs .ux-tab")).to_have_count(4)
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

    def test_the_sign_beside_a_name_moves_no_number_on_a_phone(self):
        """It is as large as a finger there, and the numbers of a row still stand in line."""
        for language in LANGUAGES:
            page = self._page(self.people["head"], language, viewport=PHONE)
            self._ready(page, "/")
            expect(page.locator("#overview .fig-line .ux-info")).to_be_visible()
            tops = page.locator("#overview .fig-line dd").evaluate_all(
                "all => all.map((one) => Math.round(one.getBoundingClientRect().top))"
            )
            self.assertEqual((tops[0], tops[2]), (tops[1], tops[3]), (language, tops))
            self._close()
        self.assertEqual(self.trouble, [])

    def test_the_way_to_the_content_closes_no_panel(self):
        page = self._page(self.people["head"])
        self._ready(page, "/#prereq")
        page.evaluate("location.hash = 'main-content'")
        page.wait_for_timeout(200)
        expect(page.locator("#prereq")).to_be_visible()
        # An address that names no panel leads to the first one, and the menu says so.
        self._ready(page, "/?#main-content")
        expect(page.locator("#overview")).to_be_visible()
        expect(page.locator('.nav-a[data-target="overview"]')).to_contain_class("active")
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


def asks(link: str) -> dict[str, str]:
    """What an address asks for, each part once."""
    return {name: one for name, (one,) in parse_qs(urlsplit(link).query, True).items()}


class EligibilityTests(_OfThePlan):
    """Who may take a course: the bar that asks, the list, and the course beside it."""

    PATH = "/#eligibility"
    #: Of two hours, so nobody studies it: open to the five who have passed terms 1 to 5. And one
    #: that waits for a course these five are studying, as does the one who failed term 5.
    OPEN, OPEN_LATER = "CS636", "CS747"
    FIVE = ("4510001", "4510003", "4510010", "4510017", "4510024")

    def _check(self, page, code: str, **fields: str) -> None:
        page.fill("#elCourse", code)
        for field, value in fields.items():
            page.fill(f"#{field}", value)
        with page.expect_response("**/report/course-eligibility/**"):
            page.keyboard.press("Enter")
        page.locator(
            "#eligibility .db-after:not([aria-busy]), #eligibility .db-note:visible"
        ).first.wait_for()

    def _another_plan(self) -> None:
        """A second programme that gives one of the codes to a course of another name."""
        with live_server_paused(self.server_thread):
            ProgrammeRequirement.objects.create(
                program="IS", course_code="CS111", course_name="PROGRAMMING FOR INFORMATION SYSTEMS",
                programme_term=2, credit_hours=3, type="Mandatory",
            )  # fmt: skip
            for n in range(1, 4):
                Student.objects.create(
                    student_id=4_620_000 + n, name=PEOPLE[n % 3], program="IS", section="M",
                    status="ACTIVE", total_earned_credits=12,
                )  # fmt: skip

    def _many(self, page, count: int) -> None:
        """An answer with more students than stand on one page."""
        answer = {
            "course_code": "CS242",
            "strict_passed_only": True,
            "filters": {"program": None},
            "total_students": 400,
            "total_eligible": count,
            "per_program": [
                {
                    "program": "CS", "students": 400, "eligible_count": count,
                    "course": {
                        "name": COURSES[0], "hours": 3, "term": 4, "needs_hours": 90,
                        "needs": [{"course_code": "CS141", "name": COURSES[3], "term": 3}],
                        "opens": [{"course_code": "CS545", "name": COURSES[4], "term": 5}],
                    },
                }
            ],
            "eligible": [
                {
                    "student_id": 4_010_001 + n, "program": "CS", "name": person_name(PEOPLE[n % 3]),
                    "gpa": f"{1 + n % 400 / 100:.2f}" if n else None, "earned": n % 140,
                }
                for n in range(count)
            ],
        }  # fmt: skip
        page.route("**/report/course-eligibility/**", lambda route: route.fulfill(json=answer))

    def test_everything_fits_and_a_finger_can_hit_it(self):
        self._another_plan()

        def many(page) -> None:
            self._many(page, 130)
            self._check(page, "CS242")

        self._fits(
            (
                ("admin", self.PATH, None),
                ("admin", self.PATH, many),
                ("admin", self.PATH, lambda page: self._check(page, "CS111")),
                ("admin", self.PATH, lambda page: self._check(page, "NONE1")),
                ("admin", self.PATH, lambda page: page.click("#elRun")),
            )
        )

    def test_every_text_can_be_read(self):
        def wrong_year(page) -> None:
            self._check(page, self.OPEN)
            page.fill("#elJoin", "2024")
            page.click("#elRun")

        self._reads((("admin", self.PATH, wrong_year),))

    def test_it_asks_for_what_the_bar_says(self):
        page = self._open(self.PATH)
        expect(page.locator("#elCourse")).to_be_focused()
        page.locator("#eligibility").get_by_text("Women", exact=True).click()
        page.locator("#eligibility").get_by_text("Passed and studying", exact=True).click()
        page.select_option("#elProgram", "CS")
        page.fill("#elCourse", "cs747")
        # Digits of any keyboard; and a year of four is the two its students' numbers begin with.
        page.fill("#elJoin", "\u0661\u0664\u0664\u0665\u060c 44")
        with page.expect_response("**/report/course-eligibility/**") as answer:
            page.click("#elRun")
        wanted = {
            "course_code": "cs747", "section": "F", "program": "CS", "join_years": "45,44",
            "mode": "relaxed",
        }  # fmt: skip
        self.assertEqual(asks(answer.value.url), wanted)
        expect(page.locator("#elCount")).to_have_text("2 eligible")
        expect(page.locator("#elOf")).to_have_text("of 10 students")
        expect(page.locator("#elTable tbody .el-id")).to_have_text(["4510003", "4510024"])
        for link in ("#elCsv", "#exEligibilityCsv"):
            self.assertEqual(asks(page.locator(link).get_attribute("href")), wanted, link)
        # A change in the bar is a question for the next press: the file is of what stands here.
        page.fill("#elCourse", "CS545")
        page.locator("#elCourse").blur()
        self.assertEqual(asks(page.locator("#elCsv").get_attribute("href")), wanted)
        self.assertEqual(
            asks(page.locator("#exEligibilityCsv").get_attribute("href"))["course_code"], "CS545"
        )
        self.assertEqual(self.trouble, [])

    def test_what_is_missing_is_said_and_nothing_is_asked(self):
        words = {
            "en": ("Type the course first.", "like 45 or 1445"),
            "ar": ("اكتب المقرر أولًا.", "45 أو 1445"),
        }
        for language in LANGUAGES:
            page = self._page(self.people["admin"], language)
            self._ready(page, self.PATH)
            sent: list[str] = []
            page.on("request", lambda one, sent=sent: sent.append(one.url))
            note = page.locator("#eligibility .db-note")
            page.click("#elRun")
            expect(note).to_have_text(words[language][0])
            expect(page.locator("#elCourse")).to_be_focused()
            page.keyboard.type("CS242")
            expect(note).to_be_hidden()
            for typed in ("abc", "2024", "45, \u0662\u0660\u0662\u0664"):
                page.fill("#elJoin", typed)
                page.click("#elRun")
                expect(note).to_contain_text(words[language][1])
                expect(page.locator("#elJoin")).to_have_attribute("aria-invalid", "true")
            self.assertEqual([one for one in sent if "eligibility" in one], [])
            self._close()

    def test_the_list_sorts_and_turns_its_pages_as_one(self):
        page = self._open(self.PATH)
        self._many(page, 250)
        self._check(page, "CS242")
        seen = page.locator("#elTable tbody tr:visible")
        info = page.locator("#eligibility .pg-info")
        back, following = page.locator("#eligibility .pg-btn").all()
        self.assertEqual(seen.count(), 100)
        expect(info).to_have_text("Page 1 of 3")
        expect(back).to_be_disabled()
        following.click()
        following.click()
        self.assertEqual(seen.count(), 50)
        expect(info).to_have_text("Page 3 of 3")
        # The button that leads no further hands the keyboard to the other one.
        expect(following).to_be_disabled()
        expect(back).to_be_focused()
        # A sort is of the whole list, and starts at its first page; no average comes last.
        page.locator("#elTable th.el-gpa").click()
        expect(info).to_have_text("Page 1 of 3")
        expect(seen.first.locator(".el-id")).to_have_text("4010002")
        page.locator("#elTable th.el-gpa").focus()
        page.keyboard.press("Enter")
        expect(seen.first.locator(".el-id")).to_have_text("4010250")
        whole = page.locator('#eligibility [data-page="all"]')
        whole.click()
        self.assertEqual(seen.count(), 250)
        expect(seen.last.locator(".el-id")).to_have_text("4010001")
        expect(info).to_be_hidden()
        whole.click()
        self.assertEqual(seen.count(), 100)
        # The next answer begins again: in the server's order, at the first page.
        following.click()
        self._check(page, "CS343")
        expect(info).to_have_text("Page 1 of 3")
        expect(seen.first.locator(".el-id")).to_have_text("4010001")
        expect(page.locator("#elTable th.el-gpa")).to_have_attribute("aria-sort", "none")

    def test_the_course_stands_beside_the_list(self):
        page = self._open(self.PATH)
        page.select_option("#elProgram", "CS")
        side = page.locator("#elSide")
        self._check(page, "CS242")
        expect(side.locator(".db-code")).to_have_text("CS242")
        expect(side.locator(".db-name")).to_have_text("Artificial Intelligence Programming")
        expect(side.locator(".facts dd")).to_have_text(["3", "2"])
        needs, opens = side.locator(".rows").all()
        expect(needs.locator("li")).to_have_text(
            ["CS141Term 1Probability and Statistics for Engineers"]
        )
        expect(opens.locator("li")).to_have_text(["CS343Term 3Calculus II"])
        # Hours stand after the courses, and the last course of the plan opens nothing.
        self._check(page, "CS910")
        expect(side.locator(".rows li")).to_have_text(
            ["CS919Term 9Probability and Statistics for Engineers", "130 earned hours"]
        )
        expect(side).to_contain_text("It opens no other course.")

    def test_a_course_of_many_plans_is_asked_about_plan_by_plan(self):
        self._another_plan()
        page = self._open(self.PATH)
        self._check(page, "CS111")
        plans = page.locator("#elSide [data-program]")
        self.assertEqual(plans.count(), 2)
        expect(plans.nth(1)).to_contain_text("Programming for Information Systems, Term 2")
        expect(plans.nth(1).locator(".row-end")).to_have_text("3 of 3")
        plans.nth(1).click()
        expect(page.locator("#elSide .db-name")).to_have_text("Programming for Information Systems")
        expect(page.locator("#elProgram")).to_have_value("IS")
        expect(page.locator("#elCount")).to_have_text("3 eligible")
        expect(page.locator("#elTable tbody .el-id")).to_have_text(
            ["4620001", "4620002", "4620003"]
        )

    def test_nobody_and_no_such_course_say_which(self):
        page = self._open(self.PATH)
        none, some = page.locator("#elNone"), page.locator("#elCopyIds, #elCsv, #elTable")
        self._check(page, "NONE1")
        expect(none).to_have_text("NONE1 is in no plan.")
        expect(page.locator("#elSide")).to_be_hidden()
        self.assertFalse(any(one.is_visible() for one in some.all()))
        # Everybody who could take it is studying what it needs: passed only, that is nobody.
        self._check(page, self.OPEN_LATER)
        expect(none).to_have_text("Nobody may take it with these choices.")
        expect(page.locator("#elSide .db-code")).to_have_text(self.OPEN_LATER)
        self._check(page, self.OPEN)
        expect(none).to_be_hidden()
        expect(page.locator("#elTable tbody .el-id")).to_have_text(list(self.FIVE))

    def test_the_newest_question_is_the_one_answered(self):
        page = self._open(self.PATH)
        held: list = []
        page.route(
            "**/report/course-eligibility/?course_code=CS111&*", lambda route: held.append(route)
        )
        page.fill("#elCourse", "CS111")
        # Asked twice in a row, it is one question.
        page.keyboard.press("Enter")
        page.keyboard.press("Enter")
        expect(page.locator("#elRun")).to_have_attribute("aria-busy", "true")
        self._check(page, self.OPEN)
        code = page.locator("#elSide .db-code")
        expect(code).to_have_text(self.OPEN)
        self.assertEqual(len(held), 1)
        # Its answer comes late, and is no longer the one that was asked for.
        with page.expect_response("**/report/course-eligibility/?course_code=CS111&*"):
            held[0].continue_()
        page.wait_for_timeout(300)
        expect(code).to_have_text(self.OPEN)
        expect(page.locator("#elTable tbody .el-id")).to_have_text(list(self.FIVE))
        self.assertEqual(self.trouble, [])

    def test_an_answer_that_fails_takes_the_place_of_the_last_one(self):
        page = self._open(self.PATH)
        self._check(page, self.OPEN)
        page.route(
            "**/report/course-eligibility/**",
            lambda route: route.fulfill(status=400, json={"error": "course_code is required"}),
        )
        self._check(page, "CS343")
        expect(page.locator("#eligibility .db-note")).to_contain_text("course_code is required")
        expect(page.locator("#eligibility .db-after")).to_be_hidden()
        page.unroute("**/report/course-eligibility/**")
        page.keyboard.press("Enter")
        expect(page.locator("#eligibility .db-after")).to_be_visible()
        expect(page.locator("#eligibility .db-note")).to_be_hidden()


class HighPriorityTests(_OfThePlan):
    """Who misses a course that is due and opens others: the list, and the courses missed most."""

    PATH = "/#highpriority"
    #: Due by term 7 and not taken: the course of two hours in the term after those passed, and of
    #: whoever failed term 5 its courses. By the terms passed (2, 3, 4, 5):
    MISSED = (("CS333", 4), ("CS434", 4), ("CS535", 4), ("CS636", 5))

    def _run(self, page) -> None:
        with page.expect_response("**/report/missing-high-priority/**"):
            page.click("#hpRun")
        page.locator(
            "#highpriority .db-after:not([aria-busy]), #highpriority .db-note:visible"
        ).first.wait_for()

    def _every_score(self, page) -> None:
        page.click("#hpSettings summary")
        page.fill("#hpMinScore", "0")
        self._run(page)

    def _all_kinds(self, page) -> None:
        """An answer with everything a row can say, and more rows than stand on one page."""
        slot = {"course_code": "CS2", "score": 0.0, "electives": ["CS403", "CS468", "STAT487"]}
        items = [
            {
                "student_id": 4_010_001 + n, "program": "COE2", "name": person_name(PEOPLE[n % 3]),
                "gpa": f"{1 + n % 400 / 100:.2f}" if n else None, "earned": n,
                "missing_this_parity": [
                    {"course_code": f"MATH{100 + one}", "score": 12.25} for one in range(n % 6)
                ] + [{**slot, "course_code": "CS1"}] * (n % 2),
                "missing_other": [
                    {**slot, "terms_sooner": 1, "needs_swap": True},
                    {"course_code": "STAT301", "score": 3.83, "terms_sooner": 2},
                ][: n % 3],
                "missing_total": n % 6 + n % 2 + n % 3,
            }
            for n in range(130)
        ]  # fmt: skip
        answer = {"params": {"missing_other": "sooner"}, "items": items}
        page.route("**/report/missing-high-priority/**", lambda route: route.fulfill(json=answer))
        self._run(page)

    def test_everything_fits_and_a_finger_can_hit_it(self):
        def wrong_year(page) -> None:
            page.click("#hpSettings summary")
            page.fill("#hpJoin", "2024")
            page.click("#hpRun")

        def wrong_term(page) -> None:
            page.locator("#hpOther label").last.click()
            page.fill("#hpYear", "1440")
            page.click("#hpRun")

        self._fits(
            (
                ("admin", self.PATH, None),
                ("admin", self.PATH, self._all_kinds),
                ("admin", self.PATH, self._every_score),
                ("admin", self.PATH, wrong_term),
                ("admin", self.PATH, wrong_year, "#hpSettings"),
            )
        )

    def test_every_text_can_be_read(self):
        def all_and_settings(page) -> None:
            self._all_kinds(page)
            page.click("#hpSettings summary")
            page.fill("#hpJoin", "2024")

        self._reads((("admin", self.PATH, all_and_settings),))

    def test_who_misses_the_most_comes_first_with_each_course_and_its_score(self):
        page = self._open(self.PATH)
        held: list = []
        page.route("**/report/missing-high-priority/**", lambda route: held.append(route))
        page.click("#hpRun")
        # Until the first answer is there, its place says that it is on its way.
        expect(page.locator("#highpriority .db-before")).to_have_attribute("aria-busy", "true")
        with page.expect_response("**/report/missing-high-priority/**"):
            held[0].continue_()
        expect(page.locator("#hpCount")).to_have_text("18 students")
        rows = page.locator("#hpTable tbody tr")
        numbers = [int(one) for one in rows.locator(".hp-id").all_inner_texts()]
        self.assertEqual((numbers[0], len(numbers)), (FAILED, 18))
        self.assertEqual(numbers[1:], sorted(numbers[1:]))
        cells = [" ".join(one.split()) for one in rows.first.locator("td").all_inner_texts()]
        four = " ".join(f"CS5{n}5 2.28" for n in (1, 2, 3, 4))
        self.assertEqual(
            cells, [person_name(PEOPLE[2]), str(FAILED), "CS", "2.17", four, "\u2013", "4"]
        )
        cells = [" ".join(one.split()) for one in rows.nth(1).locator("td").all_inner_texts()]
        self.assertEqual(cells[1:], [str(MIDDLE), "CS", "2.08", "\u2013", "CS636 2.08", "1"])
        low = rows.filter(has=page.locator(".is-low"))
        expect(low.locator(".hp-id")).to_have_text(["4510010", "4510015", "4510030"])
        # Who failed term 5 misses CS535 too, and is the only one without the others of that term.
        most = [
            (one.locator("bdi").inner_text(), int(one.locator("b").inner_text()))
            for one in page.locator("#hpMost li").all()
        ]
        counts = {**dict(self.MISSED), "CS535": 5, "CS515": 1, "CS525": 1, "CS545": 1}
        self.assertEqual(dict(most), counts)
        self.assertEqual([n for _, n in most], sorted(counts.values(), reverse=True))
        badge = page.locator(".sb-badge-hp")
        expect(badge).to_have_text("18")
        # The next answer is counted too, and not only the first.
        page.unroute("**/report/missing-high-priority/**")
        page.locator("#hpSection").get_by_text("Women", exact=True).click()
        self._run(page)
        expect(page.locator("#hpCount")).to_have_text(f"{rows.count()} students")
        self.assertLess(rows.count(), 18)
        expect(badge).to_have_text(str(rows.count()))
        self.assertEqual(self.trouble, [])

    def test_an_elective_is_one_course_by_those_mapped_to_it(self):
        page = self._open(self.PATH)
        self._every_score(page)
        row = page.locator("#hpTable tbody tr").filter(has_text=str(MIDDLE))
        expect(row.locator(".hp-list li").first).to_have_text("CS463/CS468 0.00 elective CS1")
        # Whoever does not study term 7 yet misses it; counted once for each, not by its courses.
        first = page.locator("#hpMost li").first
        expect(first).to_have_text("CS463/CS468 elective CS118")
        expect(first.locator("b")).to_have_text("18")
        self.assertEqual(page.locator("#hpMost").get_by_text("CS463").count(), 1)

    def test_the_settings_open_under_their_button_and_enter_asks_and_closes_them(self):
        edges = """(side) => ['#hpSettings summary', '#hpSettings .fb-panel'].map(
            (one) => Math.round(document.querySelector(one).getBoundingClientRect()[side]))"""
        for language, side in (("en", "left"), ("ar", "right")):
            page = self._page(
                self.people["admin"], language, viewport={"width": 1440, "height": 900}
            )
            self._ready(page, self.PATH)
            settings = page.locator("#hpSettings summary")
            settings.click()
            button, panel = page.evaluate(edges, side)
            self.assertEqual(button, panel, language)
            page.fill("#hpTopK", "1")
            with page.expect_response("**/report/missing-high-priority/**"):
                page.keyboard.press("Enter")
            expect(page.locator("#hpTopK")).to_be_hidden()
            expect(settings).to_be_focused()
            self._close()

    def test_nobody_misses_any_and_the_next_answer_shows_again(self):
        page = self._open(self.PATH)
        some = page.locator("#hpTable, #hpMost")
        page.click("#hpSettings summary")
        page.fill("#hpJoin", "46")
        self._run(page)
        expect(page.locator("#hpNone")).to_be_visible()
        self.assertFalse(any(one.is_visible() for one in some.all()))
        expect(page.locator(".sb-badge-hp")).to_be_hidden()
        page.click("#hpSettings summary")
        page.fill("#hpJoin", "1445")
        self._run(page)
        expect(page.locator("#hpNone")).to_be_hidden()
        self.assertTrue(all(one.is_visible() for one in some.all()))


class ConflictMatrixTests(_OfThePlan):
    """Which courses are recommended to the same students: the cells, and the students of two."""

    PATH = "/#conflictmatrix"

    def _run(self, page) -> None:
        with page.expect_response("**/report/conflict-matrix/**"):
            page.click("#cmRun")
        page.locator(
            "#conflictmatrix .db-after:not([aria-busy]), #conflictmatrix .db-note:visible"
        ).first.wait_for()

    @staticmethod
    def _told(page, matrix: list[list[int]]) -> None:
        """The report says these numbers, and that nine students are recommended every course."""
        courses = [f"CS{n}" for n in range(101, 101 + len(matrix))]
        answer = {
            "courses": courses, "matrix": matrix, "student_count": 99, "total_students": 120,
            "students": [
                {"student_id": 4_010_001 + n, "name": PEOPLE[n % 3], "recommended_courses": courses}
                for n in range(9)
            ],
        }  # fmt: skip
        page.route("**/report/conflict-matrix/**", lambda route: route.fulfill(json=answer))

    def _forty(self, page) -> None:
        self._told(page, [[9] * 40 for _course in range(40)])
        self._run(page)

    def _all(self, page) -> None:
        self._run(page)
        page.click("#cmAll")
        page.click("#cmPair .cx-more")

    def _report(self) -> dict:
        with live_server_paused(self.server_thread):
            return build_conflict_matrix_report(1448, 1)

    def test_everything_fits_and_a_finger_can_hit_it(self):
        def nobody(page) -> None:
            page.fill("#cmJoin", "46")
            self._run(page)

        self._fits(
            (
                ("admin", self.PATH, None),
                ("admin", self.PATH, self._all),
                ("admin", self.PATH, nobody),
            )
        )

    def test_every_text_can_be_read(self):
        def every_blue(page) -> None:
            steps = (3, 8, 15, 25, 40, 90)
            matrix = [
                [99 if i == j else steps[(max(i, j) - 1) % 6] for j in range(7)] for i in range(7)
            ]
            self._told(page, matrix)
            self._run(page)
            page.locator("#cmGrid button").last.hover()
            expect(page.locator("#conflictmatrix > .ux-info-words")).to_be_visible()
            # The measuring reads rgb() alone, and a mixed colour is told as color(srgb ...).
            mixed = page.evaluate(
                """() => [...document.querySelectorAll('#cmGrid [data-step]')].map((cell) => {
                    const parts = getComputedStyle(cell).backgroundColor.match(/^color\\(srgb (.*)\\)$/);
                    const rgb = parts && parts[1].split(' ').map((one) => Math.round(one * 255));
                    if (rgb) cell.style.backgroundColor = `rgb(${rgb})`;
                    return cell.style.backgroundColor;
                })"""
            )
            self.assertEqual((len(mixed), len(set(mixed))), (21, 6))

        self._reads((("admin", self.PATH, every_blue),))

    def test_every_two_courses_stand_once_with_their_students(self):
        report = self._report()
        courses, students = report["courses"], report["students"]
        number = {
            frozenset((one, other)): report["matrix"][i][j]
            for i, one in enumerate(courses)
            for j, other in enumerate(courses[:i])
        }
        pairs = {pair: n for pair, n in number.items() if n}
        page = self._open(self.PATH)
        self._run(page)
        expect(page.locator("#cmCount")).to_have_text("30 students")
        expect(page.locator("#cmOf")).to_have_text(f"{len(courses)} courses, {len(pairs)} pairs")
        rows = page.evaluate(
            """() => [...document.querySelectorAll('#cmGrid tr')].map((row) => [...row.cells].map(
                (cell) => cell.innerText.trim()))"""
        )
        *rows, foot = rows
        order = [row[0] for row in rows]
        self.assertEqual((sorted(order), foot[1:]), (courses, order))
        for at, (one, *cells) in enumerate(rows):
            own = report["matrix"][courses.index(one)][courses.index(one)]
            wanted = [str(number[frozenset((one, other))] or "") for other in order[:at]]
            self.assertEqual(cells, [*wanted, str(own)], one)
        shares = [sum(n for pair, n in pairs.items() if one in pair) for one in order]
        self.assertEqual(shares, sorted(shares, reverse=True))
        # Nine of them, the most students first, and the first one is open.
        listed = page.locator("#cmMost button")
        self.assertEqual(listed.count(), 9)
        first = listed.first
        expect(first).to_have_attribute("aria-pressed", "true")
        expect(first.locator("b")).to_have_text(str(max(pairs.values())))
        page.click("#cmAll")
        expect(listed.nth(9)).to_be_focused()
        expect(page.locator("#cmAll")).to_be_hidden()
        counts = [int(one) for one in page.locator("#cmMost b").all_inner_texts()]
        self.assertEqual(counts, sorted(pairs.values(), reverse=True))
        # The students of two: a few of them, then all, whichever way the two are chosen.
        both = set(first.locator("bdi").all_inner_texts())
        wanted = [
            str(one["student_id"]) for one in students if both <= {*one["recommended_courses"]}
        ]
        people = page.locator("#cmPair li > span")
        self.assertGreater(len(wanted), 5)
        expect(people).to_have_text(wanted[:5])
        more = page.locator("#cmPair .cx-more")
        expect(more).to_have_text(f"{len(wanted) - 5} more")
        more.click()
        expect(people).to_have_text(wanted)
        expect(page.locator("#cmPair")).to_be_focused()
        cell = page.locator("#cmGrid button").last
        cell.click()
        expect(cell).to_have_attribute("aria-pressed", "true")
        expect(first).to_have_attribute("aria-pressed", "false")
        both = set(page.locator("#cmPair h2 bdi").all_inner_texts())
        self.assertEqual(int(cell.inner_text()), pairs[frozenset(both)])
        expect(people).to_have_count(min(5, pairs[frozenset(both)]))
        self.assertEqual(self.trouble, [])

    def test_a_course_that_shares_nobody_stands_last_however_many_need_it(self):
        answer = {
            "courses": ["CS101", "CS102", "CS103"],
            "matrix": [[50, 0, 0], [0, 5, 3], [0, 3, 4]],
            "students": [], "student_count": 56, "total_students": 56,
        }  # fmt: skip
        page = self._open(self.PATH)
        page.route("**/report/conflict-matrix/**", lambda route: route.fulfill(json=answer))
        self._run(page)
        rows = page.locator("#cmGrid tr:not(.cx-foot) th bdi")
        self.assertEqual(list(dict.fromkeys(rows.all_inner_texts())), ["CS102", "CS103", "CS101"])
        expect(page.locator("#cmOf")).to_have_text("3 courses, 1 pair")
        expect(page.locator("#cmMost button")).to_have_count(1)

    def test_the_arrows_go_from_pair_to_pair(self):
        for language, on, back in (
            ("en", "ArrowRight", "ArrowLeft"),
            ("ar", "ArrowLeft", "ArrowRight"),
        ):
            page = self._page(self.people["admin"], language)
            self._ready(page, self.PATH)
            self._run(page)
            held = page.locator('#cmGrid button[tabindex="0"]')
            self.assertEqual(held.count(), 1)
            held.focus()
            place = "document.activeElement.closest('td').cellIndex + ',' + document.activeElement.closest('tr').rowIndex"
            self.assertEqual(page.evaluate(place), "1,1")
            tip = page.locator("#conflictmatrix > .ux-info-words")
            expect(tip).to_be_visible()
            page.keyboard.press(back)  # there is none
            page.keyboard.press("ArrowUp")
            self.assertEqual(page.evaluate(place), "1,1")
            page.keyboard.press("ArrowDown")
            self.assertEqual(page.evaluate(place), "1,2")
            page.keyboard.press(on)
            self.assertEqual(page.evaluate(place), "2,2")
            self.assertEqual(held.count(), 1)
            expect(held).to_be_focused()
            codes = page.locator("#cmGrid th bdi").all_inner_texts()
            for code in (codes[2], codes[1], held.inner_text()):
                expect(tip).to_contain_text(code)
                self.assertIn(code, held.get_attribute("aria-label"))
            page.keyboard.press("Enter")
            expect(held).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#cmPair h2 bdi")).to_have_text([codes[2], codes[1]])
            held.blur()
            expect(tip).to_be_hidden()
            self._close()

    def test_a_count_of_thousands_has_its_comma(self):
        for language, said in (("en", "1,204 students"), ("ar", "الطلاب: 1,204")):
            page = self._open(self.PATH, language=language)
            self._told(page, [[1500, 1204], [1204, 1300]])
            self._run(page)
            expect(page.locator("#cmGrid .cx-own")).to_have_text(["1,500", "1,300"])
            expect(page.locator("#cmGrid button")).to_have_text("1,204")
            expect(page.locator("#cmPair h2 .n")).to_have_text(said)

    def test_a_large_matrix_keeps_the_names_of_its_courses_in_sight(self):
        """However far it is scrolled, a row begins with its course, and the line under the cells
        names the other one: both at the edge, so that no cell passes beside them."""
        for language, viewport in itertools.product(LANGUAGES, (DESK, TABLET)):
            where = (language, viewport["width"])
            page = self._page(self.people["admin"], language, viewport=viewport)
            self._ready(page, self.PATH)
            self._forty(page)
            seen = page.locator("#cmGrid").evaluate(
                """(grid) => {
                  const wrap = grid.closest('.cx-wrap'), rows = [...grid.rows], foot = rows.pop();
                  const turned = getComputedStyle(wrap).direction === 'rtl', far = turned ? -9999 : 9999;
                  wrap.scrollIntoView({ block: 'nearest' });
                  const from = wrap.getBoundingClientRect(), bottom = from.top + wrap.clientHeight;
                  const place = (cell) => {
                    const at = cell.getBoundingClientRect(), high = (at.top + at.bottom) / 2;
                    const over = [at.left + 3, (at.left + at.right) / 2, at.right - 3];
                    return {
                      start: Math.round(turned ? from.right - at.right : at.left - from.left),
                      end: Math.round(bottom - at.bottom),
                      shown: over.every((x) => cell.contains(document.elementFromPoint(x, high))),
                    };
                  };
                  wrap.scrollTo(far, 0);
                  const top = { name: place(rows[3].cells[0]), code: place(foot.cells[37]), corner: place(foot.cells[0]) };
                  wrap.scrollTo(far, 9999);
                  const end = { name: place(rows[36].cells[0]), code: place(foot.cells[37]), corner: place(foot.cells[0]) };
                  return { moved: [Math.abs(wrap.scrollLeft), wrap.scrollTop], top, end };
                }"""
            )
            self.assertGreater(min(seen["moved"]), 40, (where, seen))
            for at, one in itertools.product(("top", "end"), ("name", "code", "corner")):
                place = seen[at][one]
                self.assertTrue(place["shown"], (where, at, one, seen))
                if one != "code":
                    self.assertEqual(place["start"], 0, (where, at, one))
                if one != "name":
                    self.assertEqual(place["end"], 0, (where, at, one))
            if viewport is DESK:
                self._close()
                continue
            # Nor does the cell with the keyboard lie under them, or under the words beside it.
            on = "ArrowRight" if language == "ar" else "ArrowLeft"
            page.locator("#cmGrid tr").nth(39).locator("button").last.focus()
            page.keyboard.press(on)
            faults = page.evaluate(
                """async (keys) => {
                  const frame = () => new Promise(requestAnimationFrame), found = [], walked = new Set();
                  for (const key of keys) {
                    await frame();  // what has scrolled has told so by now
                    const cell = document.activeElement, at = cell.getBoundingClientRect();
                    const words = document.querySelector('#conflictmatrix > .ux-info-words').getBoundingClientRect();
                    const front = document.elementFromPoint((at.left + at.right) / 2, (at.top + at.bottom) / 2);
                    const away = Math.max(words.left - at.right, at.left - words.right);
                    const name = cell.getAttribute('aria-label');
                    walked.add(name);
                    if (front !== cell) found.push(`${name}: covered`);
                    if (Math.abs(away - 8) > 1 || words.top > at.bottom || words.bottom < at.top) found.push(`${name}: not beside it`);
                    if (words.left < 8 || words.right > innerWidth - 8 || words.bottom > innerHeight) found.push(`${name}: cut`);
                    cell.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
                  }
                  return [found, walked.size];
                }""",
                [on] * 37 + ["ArrowUp"] * 38 + ["ArrowDown"] * 38,
            )
            self.assertEqual(faults, [[], 37 + 39], where)
            self._close()

    def test_the_words_are_of_the_cell_pointed_at_or_with_the_keyboard(self):
        page = self._open(self.PATH)
        self._forty(page)
        cell, words = (
            page.locator("#cmGrid button").nth(100),
            page.locator(".ux-info-words:visible"),
        )

        def of(one) -> None:
            both = re.findall(r"CS\d+", one.get_attribute("aria-label"))
            expect(words.locator("bdi")).to_have_text(both)
            at, by = one.bounding_box(), words.bounding_box()
            self.assertAlmostEqual(by["x"] - at["x"] - at["width"], 8, delta=1)
            self.assertAlmostEqual(by["y"], at["y"], delta=1)

        cell.hover()
        of(cell)
        page.locator("#cmCount").hover()
        expect(words).to_have_count(0)
        cell.hover()
        expect(words).to_have_count(1)
        page.mouse.wheel(0, 60)
        expect(words).to_have_count(0)
        # The mouse rests over the matrix, and a cell has the keyboard: the words stay its own.
        cell.click()
        page.keyboard.press("ArrowDown")
        held = page.locator('#cmGrid button[tabindex="0"]')
        of(held)
        before = held.bounding_box()["y"]
        page.mouse.wheel(0, 50)
        page.wait_for_timeout(400)  # the browser tells what came under the mouse a moment later
        self.assertNotEqual(held.bounding_box()["y"], before)
        of(held)
        # A new answer has other cells.
        page.focus("#cmLimit")
        cell.hover()
        expect(words).to_have_count(1)
        with page.expect_response("**/report/conflict-matrix/**"):
            page.keyboard.press("Enter")
        expect(words).to_have_count(0)
        self.assertEqual(self.trouble, [])

    def test_a_phone_lists_the_pairs_and_shows_the_students_of_the_pressed_one(self):
        page = self._open(self.PATH, viewport=PHONE)
        self._run(page)
        expect(page.locator("#cmGrid")).to_be_hidden()
        page.click("#cmAll")
        last = page.locator("#cmMost button").last
        last.click()
        title = page.locator("#cmPair h2")
        expect(title.locator("bdi")).to_have_text(last.locator("bdi").all_inner_texts())
        expect(title).to_be_in_viewport()

    def test_nobody_and_nothing_recommended_are_said_apart(self):
        page = self._open(self.PATH)
        none = page.locator("#cmNone")
        seen = page.locator("#cmGrid, #cmSide, #conflictmatrix .cx-key")
        page.fill("#cmJoin", "46")
        self._run(page)
        expect(none).to_have_text("There is no student with these choices.")
        self.assertFalse(any(one.is_visible() for one in seen.all()))
        answer = {
            "courses": [], "matrix": [], "students": [], "student_count": 3, "total_students": 3,
        }  # fmt: skip
        page.route("**/report/conflict-matrix/**", lambda route: route.fulfill(json=answer))
        page.fill("#cmJoin", "")
        self._run(page)
        expect(none).to_have_text("No course is recommended to these students.")
        page.unroute("**/report/conflict-matrix/**")
        page.fill("#cmLimit", "12")
        self._run(page)
        expect(page.locator("#cmCount")).to_have_text("12 of 30 students")
        expect(none).to_be_hidden()
        self.assertTrue(all(one.is_visible() for one in seen.all()))

    def test_the_file_is_of_what_the_bar_says(self):
        page = self._open(self.PATH)
        page.select_option("#cmSemester", "2")
        page.select_option("#cmProgram", "CS")
        page.locator("#cmSection").get_by_text("Women", exact=True).click()
        page.fill("#cmJoin", "1445")
        page.fill("#cmLimit", "20")
        link = page.locator("#cmXlsx").get_attribute("href")
        self.assertTrue(link.startswith("/export/conflict-matrix.xlsx?"), link)
        wanted = {
            "year": "1448", "semester": "2", "section": "F", "program": "CS", "join_years": "45",
            "limit": "20",
        }  # fmt: skip
        self.assertEqual(asks(link), wanted)
        with page.expect_response("**/report/conflict-matrix/**") as answer:
            page.click("#cmRun")
        self.assertEqual(asks(answer.value.url), wanted)


class BatchTests(_OfThePlan):
    """What a cohort should take next: the courses recommended to the most students."""

    PATH = "/#batch"

    def _run(self, page) -> None:
        with page.expect_response("**/report/summary/**"):
            page.click("#runBatch")
        page.locator("#batch .db-after:not([aria-busy]), #batch .db-note:visible").first.wait_for()

    def _answer(self, page, answer: dict) -> None:
        page.route("**/report/summary/**", lambda route: route.fulfill(json=answer))
        self._run(page)

    def _of_every_plan(self, page) -> None:
        """An answer with long names, and with the codes of many programmes."""
        codes = ("AI", "AI2", "COE", "COE2", "CS", "CS2", "CYP", "CYP2", "DS", "DS2", "IS", "IS2")
        rows = [
            {
                "course_code": f"MATH{100 + n}", "course_name": COURSES[n % 5],
                "name": course_name(COURSES[n % 5]), "programs": codes[: 1 + n * 5 % 12],
                "show_programs": True, "count": 1200 // n,
            }
            for n in range(1, 21)
        ]  # fmt: skip
        self._answer(page, {"student_count": 3971, "top_recommended_courses": rows})

    def test_everything_fits_and_a_finger_can_hit_it(self):
        def no_year(page) -> None:
            page.fill("#batchYear", "")
            page.click("#runBatch")

        self._fits(
            (
                ("admin", self.PATH, None),
                ("admin", self.PATH, self._of_every_plan),
                ("admin", self.PATH, self._run),
                ("admin", self.PATH, no_year),
            )
        )

    def test_every_text_can_be_read(self):
        self._reads((("admin", self.PATH, self._of_every_plan),))

    def test_the_most_recommended_stands_first_with_its_students(self):
        page = self._open(self.PATH)
        with page.expect_response("**/report/summary/**") as answer:
            page.click("#runBatch")
        told = answer.value.json()["top_recommended_courses"]
        rows = page.locator("#batchTable tbody tr")
        expect(rows).to_have_count(len(told))
        self.assertGreater(len(told), 4)
        expect(page.locator("#batchCount")).to_have_text("30 students")
        expect(page.locator("#batchOf")).to_have_text(f"{len(told)} courses")
        seen = [int(one) for one in rows.locator(".ba-n b").all_inner_texts()]
        self.assertEqual(seen, sorted((one["count"] for one in told), reverse=True))
        # The bar beside a number is of the largest one.
        bars = rows.locator(".bar-of rect")
        widths = [int(bars.nth(n).get_attribute("width")) for n in range(len(seen))]
        self.assertEqual(widths, [round(100 * one / seen[0]) for one in seen])
        self.assertLessEqual(
            set(rows.locator(".ba-name").all_inner_texts()), {course_name(one) for one in COURSES}
        )
        # One programme needs no column of its own.
        expect(page.locator("#batchTable th.ba-programs")).to_be_hidden()
        self.assertEqual(self.trouble, [])
        self._of_every_plan(page)
        self._run(page)
        expect(page.locator("#batchCount")).to_have_text("3,971 students")
        expect(rows.locator(".ba-n b").first).to_have_text("1,200")

    def test_the_files_are_of_what_the_bar_says(self):
        page = self._open(self.PATH)
        page.locator("#batch").get_by_text("Women", exact=True).click()
        page.locator("#batch").get_by_text("Passed and studying", exact=True).click()
        page.select_option("#batchProgram", "CS")
        with page.expect_response("**/report/summary/**") as answer:
            page.click("#runBatch")
        wanted = {
            "year": "1448", "semester": "1", "program": "CS", "section": "F", "mode": "relaxed",
        }  # fmt: skip
        self.assertEqual(asks(answer.value.url), wanted)
        files = page.locator("#batchFilesMenu")
        expect(files).to_be_hidden()
        page.click("#batchFiles")
        for name in ("XLSX", "CSV"):
            link = files.get_by_role("menuitem", name=name)
            expect(link).to_be_visible()
            href = link.get_attribute("href")
            self.assertEqual(urlsplit(href).path, f"/export/aggregate.{name.lower()}")
            self.assertEqual(asks(href), wanted)
            self.assertTrue(page.request.get(self.live_server_url + href).ok, name)
        # A file that could not be asked for is refused, and the bar says why.
        page.keyboard.press("Escape")
        page.fill("#batchYear", "")
        page.click("#batchFiles")
        files.get_by_role("menuitem", name="CSV").click()
        expect(page.locator("#batch .db-note")).to_have_text("Type the year first.")
        expect(page.locator("#batchYear")).to_be_focused()
        self.assertEqual(self.trouble, [])

    def test_a_new_start_brings_the_fields_back(self):
        page = self._open(self.PATH)
        before, after = (page.locator(f"#batch .db-{one}") for one in ("before", "after"))
        page.select_option("#batchProgram", "CS")
        self._run(page)
        expect(after).to_be_visible()
        expect(before).to_be_hidden()
        page.click("#resetBatch")
        expect(after).to_be_hidden()
        expect(before).to_be_visible()
        expect(page.locator("#batchProgram")).to_have_value("")
        page.wait_for_function("!document.getElementById('batchCsv').href.includes('CS')")
        # An answer that is on its way is of the fields as they were: it comes too late.
        held: list = []
        page.route("**/report/summary/**", lambda route: held.append(route))
        page.click("#runBatch")
        expect(page.locator("#runBatch")).to_have_attribute("aria-busy", "true")
        page.click("#resetBatch")
        expect(page.locator("#runBatch")).not_to_have_attribute("aria-busy", "true")
        with page.expect_response("**/report/summary/**"):
            held[0].continue_()
        page.wait_for_timeout(300)
        expect(after).to_be_hidden()
        expect(before).to_be_visible()

    def test_nobody_and_nothing_recommended_are_said_apart(self):
        page = self._open(self.PATH)
        none, head = page.locator("#batchNone"), page.locator("#batchTable thead")
        for count, words in (
            (0, "There is no student with these choices."),
            (3, "No course is recommended to these students."),
        ):
            self._answer(page, {"student_count": count, "top_recommended_courses": []})
            expect(none).to_have_text(words)
            expect(head).to_be_hidden()
        page.unroute("**/report/summary/**")
        self._run(page)
        expect(none).to_be_hidden()
        expect(head).to_be_visible()


class DebugTests(_OfThePlan):
    """Why a course is recommended: the students, and for the chosen one what each course needs."""

    PATH = "/#debug"

    def _run(self, page) -> None:
        with page.expect_response("**/report/recommendation-debug/**"):
            page.click("#dbgRun")
        page.locator("#debug .db-after:not([aria-busy]), #debug .db-note:visible").first.wait_for()

    def _many(self, page) -> None:
        """An answer with everything a row can say, and more rows than stand on one page."""
        codes = [f"MATH{100 + n}" for n in range(60)]
        needs = [
            [],
            [{"prerequisite": "90(HOURS)", "status": "MISSING"}],
            [
                {"prerequisite": "ENGL214", "status": "PASSED"},
                {"prerequisite": "STAT301", "status": "STUDYING"},
                {"prerequisite": "ACCT201", "status": "MISSING"},
            ],
        ]
        items = [
            {
                "student_id": 4_010_001 + n, "name": person_name(PEOPLE[n % 3]), "program": "COE2",
                "real_term": n % 12, "next_term": n % 12 + 1, "passed": codes[: n % 60],
                "studying": codes[n % 50 : n % 50 + n % 7],
                "recommended_courses": codes[: n % 6],
                "recommendation_details": [
                    {"course_code": code, "prerequisite_status": needs[at % 3]}
                    for at, code in enumerate(codes[: n % 6])
                ],
            }
            for n in range(130)
        ]  # fmt: skip
        answer = {"count": 130, "total_students": 3971, "items": items}
        page.route("**/report/recommendation-debug/**", lambda route: route.fulfill(json=answer))
        self._run(page)

    def test_everything_fits_and_a_finger_can_hit_it(self):
        def one_of_many(page) -> None:
            self._many(page)
            page.locator("#dbgTable tbody tr").nth(5).click()

        def nobody(page) -> None:
            page.fill("#dbgJoin", "31")
            self._run(page)

        self._fits(
            (
                ("admin", self.PATH, None),
                ("admin", self.PATH, one_of_many),
                ("admin", self.PATH, nobody),
            )
        )

    def test_the_window_over_the_list_fits_too(self):
        wrong: list[str] = []
        for language in LANGUAGES:
            page = self._page(self.people["admin"], language, viewport=TABLET)
            self._ready(page, self.PATH)
            self._many(page)
            page.locator("#dbgTable tbody tr").nth(5).click()
            expect(page.locator("#dbgDialog")).to_be_visible()
            narrow = [one for one in WIDTHS if one < 1025]
            wrong += self._misfits(page, language, "#dbgDialog", narrow)
            self._close()
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read(self):
        def one_of_many(page) -> None:
            self._many(page)
            page.locator("#dbgTable tbody tr").nth(5).click()

        self._reads((("admin", self.PATH, one_of_many),))

    def test_each_student_comes_with_the_reasons(self):
        page = self._open(self.PATH)
        page.fill("#dbgLimit", "20")
        with page.expect_response("**/report/recommendation-debug/**") as answer:
            page.click("#dbgRun")
        self.assertEqual(
            asks(answer.value.url),
            {
                "year": "1448", "semester": "1", "section": "", "program": "", "join_years": "",
                "limit": "20", "mode": "relaxed",
            },
        )  # fmt: skip
        told = {one["student_id"]: one for one in answer.value.json()["items"]}
        rows = page.locator("#dbgTable tbody tr")
        expect(rows).to_have_count(20)
        expect(page.locator("#dbgCount")).to_have_text("20 of 30 students")
        some = sum(bool(one["recommended_courses"]) for one in told.values())
        expect(page.locator("#dbgOf")).to_have_text(
            f"{some} with a recommendation, {20 - some} without"
        )
        # The first one is chosen at once, and a press anywhere on a row chooses another.
        side = page.locator("#dbgSide")
        expect(rows.first).to_have_class("db-go selected")
        expect(side.locator("h2")).to_have_text(person_name(PEOPLE[1]))
        rows.nth(1).locator(".da-term").click()
        expect(rows.nth(1)).to_have_class("db-go selected")
        expect(rows.first).to_have_class("db-go")
        expect(side.locator("h2")).to_have_text(person_name(PEOPLE[2]))
        one = told[FAILED]
        expect(side.locator(".facts dd")).to_have_text(
            [str(FAILED), "CS", str(one["real_term"]), str(one["real_term"] + 1)]
        )
        said = {"PASSED": "Passed", "STUDYING": "Studying", "MISSING": "Missing"}
        reasons = [
            (
                course.locator("> bdi").inner_text(),
                [" ".join(need.split()) for need in course.locator("li").all_inner_texts()],
            )
            for course in side.locator(".da-why > li").all()
        ]
        self.assertEqual(
            reasons,
            [
                (
                    course["course_code"],
                    [f"{need['prerequisite']} {said[need['status']]}" for need in course["prerequisite_status"]],
                )
                for course in one["recommendation_details"]
            ],
        )  # fmt: skip
        self.assertIn("Passed", " ".join(need for _, all_of in reasons for need in all_of))
        parts = side.locator(".side-sec")
        expect(parts.nth(1).locator(".n")).to_have_text(str(len(one["recommended_courses"])))
        for part, codes in ((2, one["studying"]), (3, one["passed"])):
            expect(parts.nth(part).locator(".n")).to_have_text(str(len(codes)))
            self.assertEqual(parts.nth(part).locator("bdi").all_inner_texts(), codes)
        self.assertEqual(self.trouble, [])

    def test_hours_are_a_need_without_a_state(self):
        page = self._open(self.PATH)
        self._many(page)
        expect(page.locator("#dbgCount")).to_have_text("130 of 3,971 students")
        page.locator("#dbgTable tbody tr").nth(5).click()
        courses = page.locator("#dbgTrace .da-why > li")
        expect(courses.nth(0)).to_contain_text("No prerequisites")
        expect(courses.nth(1).locator("li")).to_have_text(["90 earned hours"])
        states = courses.nth(2).locator(".pill-status")
        expect(states).to_have_text(["Passed", "Studying", "Missing"])
        for state, tone in zip(states.all(), "gbr", strict=True):
            expect(state).to_have_class(f"pill-status pill-{tone}")

    def test_the_next_student_is_read_from_the_top(self):
        page = self._open(self.PATH, viewport={"width": 1280, "height": 700})
        self._many(page)
        rows = page.locator("#dbgTable tbody tr")
        rows.nth(59).locator(".da-id").click()
        side = "document.getElementById('dbgSide')"
        self.assertGreater(page.evaluate(f"{side}.scrollTop = 9999, {side}.scrollTop"), 0)
        rows.nth(58).locator(".da-id").click()
        self.assertEqual(page.evaluate(f"{side}.scrollTop"), 0)

    def test_a_narrow_window_opens_the_student_over_the_list(self):
        page = self._open(self.PATH, viewport=TABLET)
        self._run(page)
        window, trace = page.locator("#dbgDialog"), page.locator("#dbgTrace")
        rows = page.locator("#dbgTable tbody tr")
        expect(rows.first).to_have_class("db-go")
        expect(window).to_be_hidden()
        rows.nth(2).locator(".da-id").click()
        expect(window).to_be_visible()
        expect(trace.locator("h2")).to_have_text(person_name(PEOPLE[0]))
        page.keyboard.press("Escape")
        expect(window).to_be_hidden()
        expect(rows.nth(2).locator("button")).to_be_focused()
        # With room beside the list again, the student stands there.
        rows.nth(1).locator("button").click()
        expect(window).to_be_visible()
        page.set_viewport_size({"width": 1280, "height": 900})
        expect(window).to_be_hidden()
        expect(page.locator("#dbgSide h2")).to_have_text(person_name(PEOPLE[2]))
        expect(rows.nth(1)).to_have_class("db-go selected")
        self.assertEqual(self.trouble, [])

    def test_a_student_is_copied_in_a_few_lines(self):
        page = self._open(self.PATH)
        self._many(page)
        page.locator("#dbgTable tbody tr").nth(5).click()
        page.locator("#dbgTrace").get_by_role("button", name="Copy summary").click()
        copied = page.evaluate("() => navigator.clipboard.readText()")
        self.assertIn("4010006", copied)
        self.assertIn("MATH100, MATH101, MATH102, MATH103, MATH104", copied)

    def test_the_files_are_of_what_the_bar_says(self):
        page = self._open(self.PATH)
        page.fill("#dbgJoin", "1445")
        page.fill("#dbgLimit", "7")
        page.locator("#debug").get_by_text("Passed only", exact=True).click()
        page.locator("#debug").get_by_text("Men", exact=True).click()
        page.click("#dbgFiles")
        for name in ("XLSX", "CSV"):
            href = (
                page.locator("#dbgFilesMenu")
                .get_by_role("menuitem", name=name)
                .get_attribute("href")
            )
            self.assertEqual(urlsplit(href).path, f"/export/recommendation-debug.{name.lower()}")
            self.assertEqual(
                asks(href),
                {
                    "year": "1448", "semester": "1", "section": "M", "program": "",
                    "join_years": "45", "limit": "7", "mode": "strict",
                },
            )  # fmt: skip
            self.assertTrue(page.request.get(self.live_server_url + href).ok, name)


class JoinYearTests(_OfThePlan):
    """The year of joining. The page reads it as the server does, so what the server would refuse
    is said at the field, and nothing is asked."""

    def test_a_year_nobody_can_read_is_said_at_its_field(self):
        page = self._open("/#conflictmatrix")
        sent: list[str] = []
        page.on(
            "request", lambda one: re.search("/(report|export)/", one.url) and sent.append(one.url)
        )
        for panel, field, presses in (
            ("conflictmatrix", "cmJoin", (("#cmRun",), ("#cmXlsx",))),
            ("debug", "dbgJoin", (("#dbgRun",), ("#dbgFiles", "#dbgCsv"))),
        ):
            page.evaluate("(panel) => { location.hash = panel; }", panel)
            note = page.locator(f"#{panel} .db-note")
            for press in presses:
                page.fill(f"#{field}", "45, abc")
                expect(note).to_be_hidden()
                for one in press:
                    page.click(one)
                expect(note).to_contain_text("like 45 or 1445")
                expect(page.locator(f"#{field}")).to_have_attribute("aria-invalid", "true")
                expect(page.locator(f"#{field}")).to_be_focused()
        self.assertEqual(sent, [])
        self.assertEqual(self.trouble, [])

    def test_the_page_reads_a_year_as_the_server_does(self):
        page = self._open("/#conflictmatrix")
        nobody = {
            "courses": [], "matrix": [], "students": [], "student_count": 0, "total_students": 0,
        }  # fmt: skip
        sent: list[str] = []
        page.route(
            "**/report/**",
            lambda route: sent.append(route.request.url) or route.fulfill(json=nobody),
        )
        field, run = page.locator("#cmJoin"), page.locator("#cmRun:not([aria-busy])")
        for typed in (
            "", ",", "45", "1445", " 1445 ", "44, 1445", "44 45", "44\u060c45", "1400", "145", "4500001",
            "14450001", "\u0661\u0664\u0664\u0665", "\u06f4\u06f5", "2024", "45, 1999", "45,x", "abc", "14.45", "-45",
        ):  # fmt: skip
            years, refused = _parse_join_years(typed)
            sent.clear()
            field.fill(typed)
            run.click()
            run.wait_for()
            asked = [asks(one)["join_years"] for one in sent]
            self.assertEqual(asked, [] if refused else [",".join(years or [])], typed)
            marked = field.get_attribute("aria-invalid")
            self.assertEqual(marked, "true" if refused else None, typed)


class ExportsTests(_OfThePlan):
    """The files of the reports: whose and for which term, and the rest as each report is set."""

    PATH = "/#exports"
    BAR = {"year": "1448", "semester": "1", "program": "CS", "section": "F"}

    @staticmethod
    def _file(page, link: str) -> tuple[str, dict[str, str]]:
        href = page.locator(f"#{link}").get_attribute("href")
        return urlsplit(href).path, asks(href)

    @staticmethod
    def _without_a_student(page) -> None:
        page.click("#exPlanCsv")

    def test_everything_fits_and_a_finger_can_hit_it(self):
        self._fits((("admin", self.PATH, None), ("admin", self.PATH, self._without_a_student)))

    def test_every_text_can_be_read(self):
        self._reads((("admin", self.PATH, self._without_a_student),))

    def test_every_file_is_there_and_of_what_is_asked_here(self):
        page = self._open(self.PATH)
        page.select_option("#exProgram", "CS")
        page.locator("#exSection").get_by_text("Women", exact=True).click()
        page.fill("#exCourse", "cs242")
        page.fill("#exStudent", str(MIDDLE))
        joined, mode = {"join_years": "", "limit": "80"}, {"mode": "strict"}
        wanted = {
            "exAggregateCsv": ("aggregate.csv", {**self.BAR, **mode}),
            "exDebugCsv": ("recommendation-debug.csv", {**self.BAR, **joined, "mode": "relaxed"}),
            "exConflictXlsx": ("conflict-matrix.xlsx", {**self.BAR, **joined}),
            "exEligibilityCsv": (
                "course-eligibility.csv",
                {"course_code": "cs242", "program": "CS", "section": "F", "join_years": "", **mode},
            ),
            "exStudentCsv": (
                "student.csv", {"student_id": str(MIDDLE), "year": "1448", "semester": "1", **mode},
            ),
            "exPlanCsv": (
                "student-plan.csv", {"student_id": str(MIDDLE), "eligibility_mode": "strict"},
            ),
        }  # fmt: skip
        for link, (name, query) in wanted.items():
            self.assertEqual(self._file(page, link), (f"/export/{name}", query), link)
        path, query = self._file(page, "exHighPriorityXlsx")
        self.assertEqual(path, "/export/missing-high-priority.xlsx")
        self.assertEqual({one: query[one] for one in self.BAR}, self.BAR)
        # The other form of the same file.
        for link in ("Aggregate", "Debug"):
            page.locator(f"#ex{link}As").get_by_text("XLSX", exact=True).click()
            path, query = self._file(page, f"ex{link}Csv")
            self.assertTrue(path.endswith(".xlsx"), path)
            self.assertEqual(query, wanted[f"ex{link}Csv"][1])
        for link in (*wanted, "exHighPriorityXlsx", "exAdvisorCsv"):
            href = page.locator(f"#{link}").get_attribute("href")
            self.assertTrue(page.request.get(self.live_server_url + href).ok, link)
        self.assertEqual(self.trouble, [])

    def test_a_row_says_what_its_report_is_set_to(self):
        page = self._open("/#conflictmatrix")
        page.fill("#cmLimit", "12")
        page.fill("#cmJoin", "1445")
        page.evaluate("location.hash = 'highpriority'")
        page.click("#hpSettings summary")
        page.fill("#hpMinScore", "3")
        page.evaluate("location.hash = 'eligibility'")
        page.fill("#elCourse", "CS343")
        page.locator("#elSection").get_by_text("Men", exact=True).click()
        page.locator("#eligibility").get_by_text("Passed and studying", exact=True).click()
        page.evaluate("location.hash = 'exports'")
        how = lambda link: page.locator(f"tr:has(#{link}) .dx-how span").all_inner_texts()  # noqa: E731
        self.assertEqual(how("exConflictXlsx"), ["Joined: 1445", "Students, at most: 12"])
        self.assertEqual(how("exHighPriorityXlsx"), ["Minimum score: 3"])
        self.assertEqual(how("exEligibilityCsv"), ["Passed and studying"])
        self.assertEqual(how("exAggregateCsv"), ["Passed only"])
        self.assertEqual(self._file(page, "exConflictXlsx")[1]["join_years"], "45")
        # What a report was last asked about is asked about here.
        expect(page.locator("#exCourse")).to_have_value("CS343")
        expect(page.locator('#exSection [value="M"]')).to_be_checked()
        self.assertEqual(self.trouble, [])

    def test_the_student_looked_at_is_the_one_of_the_files(self):
        page = self._open(f"/?student_id={MIDDLE}#student")
        page.locator("#sdRows tr").first.wait_for()
        for link in ("exStudentCsv", "exPlanCsv"):
            self.assertEqual(self._file(page, link)[1]["student_id"], str(MIDDLE), link)

    def test_what_is_missing_is_said_and_no_file_is_asked_for(self):
        page = self._open(self.PATH)
        sent: list[str] = []
        page.on("request", lambda one: "/export/" in one.url and sent.append(one.url))
        note = page.locator("#exports .db-note")
        for press, words, field in (
            ("#exPlanCsv", "Type the student ID first.", "exStudent"),
            ('[data-link-id="exStudentCsv"]', "Type the student ID first.", "exStudent"),
            ("#exEligibilityCsv", "Type the course first.", "exCourse"),
        ):
            page.evaluate("() => navigator.clipboard.writeText('as before')")
            page.click(press)
            self.assertIsNone(page.locator(press).get_attribute("aria-busy"))
            expect(note).to_have_text(words)
            self.assertEqual(page.evaluate("() => navigator.clipboard.readText()"), "as before")
            # It stands beside the field, which may be far from the top of the page.
            expect(page.locator(f"tr:has(#{field}) .db-note")).to_be_visible()
            expect(page.locator(f"#{field}")).to_be_focused()
            page.keyboard.type("1")
            expect(note).to_be_hidden()
            page.fill(f"#{field}", "")
        # The report of the high priority is for the two main terms.
        page.select_option("#exSemester", "3")
        page.click("#exHighPriorityXlsx")
        expect(note).to_have_text("This report is for Term 1 or Term 2.")
        expect(page.locator("#exSemester")).to_be_focused()
        page.select_option("#exSemester", "1")
        expect(note).to_be_hidden()
        # What is wrong in the report itself is said here, until a file can be made.
        page.evaluate("document.getElementById('dbgJoin').value = 'abc'")
        page.click("#exDebugCsv")
        expect(note).to_contain_text("45 or 1445")
        expect(page.locator("#exports form + .db-note")).to_be_visible()
        expect(page.locator("#dbgJoin")).not_to_have_attribute("aria-invalid", "true")
        self.assertEqual(sent, [])
        page.route("**/export/**", lambda route: route.fulfill(status=204))
        page.click("#exAggregateCsv")
        expect(note).to_be_hidden()
        self.assertEqual(len(sent), 1)

    def test_a_link_is_copied_whole(self):
        page = self._open(self.PATH)
        page.fill("#exStudent", str(MIDDLE))
        page.click('[data-link-id="exPlanCsv"]')
        expect(page.locator("#toast-container")).to_contain_text("Link copied")
        wanted = self.live_server_url + page.locator("#exPlanCsv").get_attribute("href")
        self.assertEqual(page.evaluate("() => navigator.clipboard.readText()"), wanted)

    def test_a_file_on_its_way_takes_no_second_press(self):
        page = self._open(self.PATH)
        page.route("**/export/**", lambda route: route.fulfill(status=204))
        link = page.locator("#exAggregateCsv")
        link.click()
        expect(link).to_have_attribute("aria-busy", "true")
        expect(link).to_have_css("pointer-events", "none")
        # Of a file in a menu, the button over the menu.
        page.evaluate("location.hash = 'batch'")
        page.click("#batchFiles")
        page.locator("#batchXlsx").click()
        expect(page.locator("#batchFiles")).to_have_attribute("aria-busy", "true")
        expect(page.locator("#batchFiles")).not_to_have_attribute("aria-busy", "true")
        expect(link).not_to_have_attribute("aria-busy", "true")


def a_count(done: int, left: str = "11:15", speed: str = "2.30it/s") -> str:
    """What the counter of a run writes, over and over."""
    bar = "\u2588" * (10 * done // 3971)
    return f"Scraping students: {100 * done // 3971:3d}%|{bar:<10}| {done}/3971 [17:32<{left},  {speed}]"


def a_run_of_the_scraper(how: str = "running") -> dict[str, object]:
    """What the server says of a run that began on 23 July at 09:04, and of the runs before it."""
    BEGUN = {
        "event": "started", "at": "2024-07-23 09:04:11", "pid": 4242, "concurrency": 4,
        "student_source": "database", "students_csv": None, "student_count": 3971,
        "read_term": "1448/1",
    }  # fmt: skip
    before = [
        # Two events to a run; the first of these began before the list does.
        {**BEGUN, "event": "finished", "at": "2023-09-22 10:00:00", "pid": 7, "exit_code": 0},
        {**BEGUN, "at": "2024-04-16 11:00:10", "pid": 8},
        {**BEGUN, "event": "stopped", "at": "2024-04-16 11:06:20", "pid": 8, "exit_code": 1},
        {
            **BEGUN, "at": "2024-05-10 08:30:00", "pid": 9, "concurrency": 2, "read_term": "1448/2",
            "student_source": "csv", "students_csv": "/app/data/students_list.csv",
            "student_count": None,
        },
        {**BEGUN, "event": "failed", "at": "2024-05-10 08:30:20", "pid": 9, "exit_code": None},
    ]  # fmt: skip
    over = how not in {"running", "lost"}
    lines = [
        "Loaded 3971 students from the database",
        "Starting scrape for 3971 students, term 1448/1 (concurrency=4)",
        a_count(12),
        a_count(13),
        "Student 4510003 failed: the portal gave no answer in 60 s",
        *(a_count(done) for done in range(2300, 2419)),
    ]
    if over:
        lines += [
            a_count(3971, "00:00"),
            "Done. 3957 succeeded, 14 not scraped.",
            "Advisors: 31 student(s) got a new or changed advisor from the portal.",
            "Not scraped: 14 student(s): 2 refused, 12 failed. Retry them with the file.",
            *(f"  {4_510_003 + n} failed: the portal gave no answer in 60 s" for n in range(14)),
        ]
    end = {**BEGUN, "event": how, "at": "2024-07-23 09:33:40", "exit_code": 1}
    return {
        "running": not over, "process_control_available": how == "running", "pid": 4242,
        "started_at": BEGUN["at"], "stopped_at": end["at"] if over else None,
        "last_action": how if over else "started", "exit_code": 1 if over else None,
        "log_path": "/app/runtime/batch_scrape.log", "log_tail": "\n".join(lines),
        "history": [*before, BEGUN, *([end] if over else [])],
    }  # fmt: skip


#: Before the first run.
NO_RUN = {
    "running": False, "process_control_available": False, "pid": None, "started_at": None,
    "stopped_at": None, "last_action": None, "exit_code": None, "log_tail": "", "history": [],
    "log_path": "/app/runtime/batch_scrape.log",
}  # fmt: skip


class ScrapeTests(_OfThePlan):
    """Reading many students from the portal: whom and how, the run with its log, and the runs
    before it. Whatever the page asks or orders is answered here, and no run ever starts."""

    PATH = "/#scrape"
    ROSTER = {
        "total": 1527, "valid": 1396, "excluded": 131, "invalid": 0, "ready": True,
        "roster_token": "token",
    }  # fmt: skip

    def setUp(self) -> None:
        super().setUp()
        self.status: dict[str, object] | None = a_run_of_the_scraper()
        self.after: dict[str, object] = NO_RUN
        self.roster: dict[str, object] = self.ROSTER
        self.oracle = {"ok": True, "count": 1204, "skipped": 3, "path": "data/students_list.csv"}
        self.asked: list[tuple[str, str]] = []

    def _ready(self, page, path: str) -> None:
        page.clock.set_fixed_time(datetime(2024, 7, 23, 12, 0))
        page.route("**/ops/scrape/**", self._answer)
        super()._ready(page, path)

    def _answer(self, route) -> None:
        what = urlsplit(route.request.url).path.split("/")[-2]
        sent = route.request.post_data_buffer or b""
        self.asked.append((what, sent.decode()))
        if what in {"start", "stop"}:
            self.status = self.after
        said = {
            "status": self.status,
            "source-summary": {"ok": True, "database": self.roster},
            "start": {"ok": True, "pid": 4242},
            "stop": {"ok": True},
            "oracle-students-csv": self.oracle,
        }[what]
        route.fulfill(status=200 if said else 503, json=said or {})

    def _asked(self, what: str) -> list[str]:
        return [sent for name, sent in self.asked if name == what]

    def _look(self, page, status) -> None:
        """Somebody asks for the state again, and it is this one."""
        self.status = a_run_of_the_scraper(status) if isinstance(status, str) else status
        with page.expect_response("**/ops/scrape/status/") as answer:
            page.click("#scrapeRefresh")
        answer.value.finished()
        page.evaluate(
            "() => new Promise((drawn) => requestAnimationFrame(() => setTimeout(drawn)))"
        )

    def _failed(self, page) -> None:
        """A run with students who were not read, and the list of students open."""
        self._look(page, "failed")
        page.select_option("#scrapeSource", "csv")
        page.click(".sc-list summary")
        page.click("#oracleStudentsBtn")
        page.locator("#oracleStudentsResult").wait_for()

    def test_everything_fits_and_a_finger_can_hit_it(self):
        lost = lambda page: self._look(page, "lost")  # noqa: E731
        for before in (None, self._failed, lost):
            self.status = a_run_of_the_scraper()
            self._fits((("admin", self.PATH, before),))

    def test_every_text_can_be_read(self):
        self._reads((("admin", self.PATH, None), ("admin", self.PATH, self._failed)))

    def test_a_run_is_told_by_its_log(self):
        page = self._open(self.PATH)
        expect(page.locator("#scDone")).to_have_text("2,418 of 3,971 students")
        expect(page.locator("#scLeft")).to_have_text("about 11 minutes left")
        bar = page.locator("#scBar")
        expect(bar).to_have_attribute("aria-valuenow", "60")
        share = bar.evaluate(
            "el => el.firstElementChild.getBoundingClientRect().width / el.getBoundingClientRect().width"
        )
        self.assertAlmostEqual(share, 0.6, places=2)
        facts = page.locator("#scFacts")
        expect(facts).to_have_text("Each second2.3Started09:04Process4242")
        expect(page.locator("#scrapeState")).to_have_text("Running")
        expect(page.locator("#scrapeState")).to_have_attribute("data-tone", "info")
        expect(page.locator("#scrapeUpdatedAt")).to_have_text("Last update: 12:00:00")
        expect(page.locator("#scLogFile")).to_have_text("batch_scrape.log")
        expect(page.locator("#scLogFile")).to_have_attribute(
            "title", "/app/runtime/batch_scrape.log"
        )
        # Of the counter only what it says last, before another line and now.
        lines = page.locator("#scrapeOut > div")
        self.assertEqual(
            lines.all_inner_texts(),
            [
                "Loaded 3971 students from the database",
                "Starting scrape for 3971 students, term 1448/1 (concurrency=4)",
                a_count(13),
                "Student 4510003 failed: the portal gave no answer in 60 s",
                a_count(2418),
            ],
        )
        self.assertEqual(page.locator("#scrapeOut > .is-bad").count(), 1)

        # A slow run counts the seconds of a student, and does not know yet how long it will take.
        slow = a_run_of_the_scraper()
        slow["log_tail"] = a_count(3, "?", "2.50s/it")
        self._look(page, slow)
        expect(page.locator("#scDone")).to_have_text("3 of 3,971 students")
        expect(page.locator("#scLeft")).to_have_text("")
        expect(facts).to_have_text("Each second0.4Started09:04Process4242")
        slow["log_tail"] = a_count(3970, "00:02")
        self._look(page, slow)
        expect(page.locator("#scLeft")).to_have_text("less than a minute left")

        self._look(page, "failed")
        expect(page.locator("#scrapeState")).to_have_text("Failed")
        expect(page.locator("#scrapeState")).to_have_attribute("data-tone", "critical")
        expect(page.locator("#scDone")).to_have_text("3,971 of 3,971 students")
        expect(page.locator("#scLeft")).to_have_text("")
        expect(facts).to_have_text("Read3957Not read14Started09:04Ended09:33Process4242")
        expect(facts.locator(".is-bad")).to_have_text("Not read14")
        for how, words in (("finished", "Finished"), ("stopped", "Stopped")):
            self._look(page, how)
            expect(page.locator("#scrapeState")).to_have_text(words)
        # One that fell over says so in its log alone.
        fell = a_run_of_the_scraper("finished")
        self._look(
            page, {**fell, "log_tail": f"{fell['log_tail']}\nTraceback (most recent call last):"}
        )
        expect(page.locator("#scrapeState")).to_have_text("Failed")
        self._look(page, NO_RUN)
        expect(page.locator("#scrapeState")).to_have_text("Idle")
        expect(page.locator("#scNow")).to_be_hidden()
        expect(page.locator("#scrapeOut")).to_have_text("No logs yet.")
        expect(page.locator("#scrapeHistory")).to_have_text("No runs yet.")
        self.assertEqual(self.trouble, [])

    def test_the_newest_line_stays_in_sight_unless_somebody_reads_above_it(self):
        def more(n: int) -> dict[str, object]:
            return {**a_run_of_the_scraper(), "log_tail": "\n".join(f"line {i}" for i in range(n))}

        self.status = more(90)
        page = self._open(self.PATH, viewport={"width": 1440, "height": 700})
        out = page.locator("#scrapeOut")
        under = lambda: out.evaluate("el => el.scrollHeight - el.scrollTop - el.clientHeight")  # noqa: E731
        expect(out).to_contain_text("line 89")
        self.assertGreater(out.evaluate("el => el.scrollHeight - el.clientHeight"), 400)
        self.assertLess(under(), 2)
        self._look(page, more(100))
        expect(out).to_contain_text("line 99")
        self.assertLess(under(), 2)
        out.evaluate("el => { el.scrollTop = 30; }")
        self._look(page, more(110))
        expect(out).to_contain_text("line 109")
        self.assertEqual(out.evaluate("el => el.scrollTop"), 30)
        expect(page.locator("#scrapeTermToggle")).to_be_hidden()

    def test_a_phone_shows_the_last_lines_of_the_log_until_all_are_asked_for(self):
        self.status = a_run_of_the_scraper("failed")
        page = self._open(self.PATH, viewport=PHONE)
        lines, toggle = page.locator("#scrapeOut > div:visible"), page.locator("#scrapeTermToggle")
        expect(lines).to_have_count(12)
        expect(lines.last).to_contain_text("4510016 failed")
        for words, count, opened in (("Show less", 22, "true"), ("Show all", 12, "false")):
            toggle.click()
            expect(lines).to_have_count(count)
            expect(toggle).to_have_text(words)
            expect(toggle).to_have_attribute("aria-expanded", opened)
        # A short one is there as it is.
        self._look(page, "running")
        expect(lines).to_have_count(5)
        expect(toggle).to_be_hidden()

    def test_the_history_has_one_line_for_a_run(self):
        page = self._open(self.PATH)
        runs = page.locator("#scrapeHistory > li")
        said = [
            (
                one.locator(".sc-when").inner_text(),
                one.locator(".pill-status").inner_text(),
                one.locator(".sc-of > span").all_inner_texts(),
            )
            for one in runs.all()
        ]
        four = ["3,971 current students", "Term 1, 1448", "4 at the same time"]
        self.assertEqual(
            said,
            [
                ("23 July 09:04", "Running", [*four, "process 4242"]),
                (
                    "10 May 08:30",
                    "Failed",
                    ["students_list.csv", "less than a minute", "Term 2, 1448", "2 at the same time",
                     "process 9", "its end was not seen"],
                ),
                ("16 April 11:00", "Stopped", [four[0], "6 min", *four[1:], "process 8"]),
                ("22 September 2023 10:00", "Finished", [*four, "process 7"]),
            ],
        )  # fmt: skip
        expect(page.locator('#scrapeHistory [title="/app/data/students_list.csv"]')).to_be_visible()
        # One whose end nobody wrote down is not said to run.
        self._look(page, {**a_run_of_the_scraper(), "running": False})
        expect(runs.first.locator(".pill-status")).to_have_text("Started")
        self._look(page, "failed")
        expect(runs.first).to_contain_text("Failed")
        expect(runs.first.locator(".sc-of")).to_contain_text("29 min")
        expect(runs.first.locator(".sc-of")).to_contain_text("exit code 1")
        expect(runs).to_have_count(4)

    def test_a_run_is_started_as_it_is_set_and_after_a_question(self):
        self.status, self.after = NO_RUN, a_run_of_the_scraper()
        page = self._open(self.PATH)
        start, note = page.locator("#scrapeStart"), page.locator("#scrapeMeta")
        expect(start).to_be_enabled()
        # The fields stand one under the other, each as wide as their column.
        wide = "(all) => all.map((one) => Math.round(one.getBoundingClientRect().width))"
        column, *fields = page.locator(
            "#scForm > .ux-field:visible, #scrapeSource, #scrapeTerm"
        ).evaluate_all(wide)
        self.assertEqual({column, *fields}, {column})
        expect(page.locator("#scrapeSource")).to_be_focused()
        expect(page.locator("#scrapeSourceMeta")).to_have_text("1,396 students, 131 left out")
        page.select_option("#scrapeTerm", "1448/2")
        for wrong in ("9", "0", "x"):
            page.fill("#scrapeConcurrency", wrong)
            start.click()
            expect(note).to_have_text("Type a number from 1 to 8.")
            expect(page.locator("#scrapeConcurrency")).to_be_focused()
            page.fill("#scrapeConcurrency", "3")
            expect(note).to_be_hidden()
        page.press("#scrapeConcurrency", "Enter")
        question = page.locator(".dlg-body dl")
        expect(question).to_have_text(
            "Students1,396 students, 131 left outTermTerm 2, 1448At the same time3"
        )
        page.locator(".dlg-backdrop").get_by_text("Cancel", exact=True).click()
        expect(question).to_have_count(0)
        self.assertEqual(self._asked("start"), [])
        start.click()
        page.click(".btn-confirm")
        expect(page.locator("#scrapeStop")).to_be_focused()
        expect(start).to_be_hidden()
        self.assertEqual(
            parse_qs(self._asked("start")[0], True),
            {
                "concurrency": ["3"],
                "read_term": ["1448/2"],
                "student_source": ["database"],
                "students_csv": [""],
                "database_roster_token": ["token"],
            },
        )
        self.assertEqual(len(self._asked("start")), 1)
        self.assertEqual(self.trouble, [])

    def test_nobody_can_start_a_run_without_students(self):
        for roster, words in (
            ({"total": 0, "valid": 0, "ready": False}, "There are no students in the database."),
            ({"valid": 0, "ready": False}, "There are no eligible current students to scrape."),
            ({"invalid": 4, "ready": False}, "Cannot start: 4 database student records"),
            ({"ready": True, "roster_token": ""}, "Could not inspect the database"),
        ):
            self.status, self.roster = NO_RUN, {**self.ROSTER, **roster}
            page = self._open(self.PATH)
            hint, start = page.locator("#scrapeSourceMeta"), page.locator("#scrapeStart")
            expect(hint).to_contain_text(words)
            expect(hint).to_have_attribute("data-tone", "critical")
            expect(start).to_be_disabled()
            path = page.locator("#scrapeCsv")
            expect(path).to_be_hidden()
            page.select_option("#scrapeSource", "csv")
            expect(hint).to_have_text("")
            expect(start).to_be_enabled()
            path.fill("data/students_list.csv")
            page.select_option("#scrapeSource", "database")
            expect(path).to_be_disabled()
            expect(hint).to_contain_text(words)
            expect(start).to_be_disabled()
            self._close()

    def test_a_run_is_stopped_after_a_question(self):
        page = self._open(self.PATH)
        stop, start = page.locator("#scrapeStop"), page.locator("#scrapeStart")
        expect(start).to_be_hidden()
        # Nor does the key that sends a form start a second one.
        page.press("#scrapeConcurrency", "Enter")
        page.wait_for_timeout(300)
        expect(page.locator(".dlg-backdrop")).to_have_count(0)
        stop.click()
        page.locator(".dlg-backdrop").get_by_text("Cancel", exact=True).click()
        expect(stop).to_be_focused()
        self.assertEqual(self._asked("stop"), [])
        self.after = a_run_of_the_scraper("stopped")
        stop.click()
        page.click(".btn-confirm")
        expect(start).to_be_focused()
        expect(stop).to_be_hidden()
        self.assertEqual(len(self._asked("stop")), 1)
        expect(page.locator("#scrapeState")).to_have_text("Stopped")
        # One the server cannot reach any more is told of, and has no way to be stopped.
        self._look(page, "lost")
        expect(stop).to_be_visible()
        expect(stop).to_be_disabled()
        expect(page.locator("#scrapeMeta")).to_contain_text("its control handle was lost")
        expect(page.locator("#scrapeMeta")).to_have_attribute("data-tone", "warning")
        self.assertEqual(self.trouble, [])

    def test_a_run_is_followed_while_the_panel_is_open(self):
        page = self._page(self.people["admin"])
        page.clock.install(time=datetime(2024, 7, 23, 12, 0))
        page.route("**/ops/scrape/**", self._answer)
        _Panels._ready(self, page, "/")
        asked = lambda: len(self._asked("status"))  # noqa: E731

        def later() -> int:
            before = asked()
            page.clock.run_for(3100)
            page.wait_for_timeout(300)
            return asked() - before

        self.assertEqual(asked(), 0)
        page.evaluate("location.hash = 'scrape'")
        expect(page.locator("#scrapeState")).to_have_text("Running")
        self.assertEqual(later(), 1)
        self.assertEqual(later(), 1)
        page.evaluate("location.hash = 'batch'")
        expect(page.locator("#scrape")).to_be_hidden()
        self.assertEqual(later(), 0)
        before = asked()
        page.evaluate("location.hash = 'scrape'")
        later()
        self.assertEqual(asked(), before + 2)
        # Nothing follows a run that is over, or a server that does not answer.
        page.locator("#scrapeStop").focus()
        self.status = a_run_of_the_scraper("finished")
        self.assertEqual(later(), 1)
        expect(page.locator("#scrapeStart")).to_be_enabled()
        # Whoever stood on the button that has gone stands on the one in its place.
        expect(page.locator("#scrapeStart")).to_be_focused()
        self.assertEqual(later(), 0)
        self.assertEqual(self.trouble, [])
        self._look(page, "running")
        expect(page.locator("#scrapeState")).to_have_text("Running")
        self.status = None
        self.assertEqual(later(), 1)
        expect(page.locator("#scrapeMeta")).to_have_text("Could not load scraper status.")
        expect(page.locator("#scrapeStart")).to_be_disabled()
        expect(page.locator("#scrapeState")).to_be_hidden()
        self.assertEqual(later(), 0)

    def test_the_list_of_oracle_becomes_the_file_of_the_next_run(self):
        self.status = NO_RUN
        page = self._open(self.PATH)
        page.click(".sc-list summary")
        result = page.locator("#oracleStudentsResult")
        page.click("#oracleStudentsBtn")
        expect(result).to_have_text("Please select an Oracle file.")
        expect(page.locator("#oracleStudentsFile")).to_be_focused()
        a_list = {"name": "list.csv", "mimeType": "text/csv", "buffer": b"4510001,CS"}
        page.set_input_files("#oracleStudentsFile", a_list)
        page.select_option("#oracleStudentsSection", "F")
        oracle, self.oracle = self.oracle, {"ok": False, "error": "no student numbers in it"}
        page.click("#oracleStudentsBtn")
        expect(result).to_have_text("Failed to generate CSV: no student numbers in it")
        expect(result).to_have_attribute("data-tone", "critical")
        expect(page.locator("#scrapeSource")).to_have_value("database")
        self.oracle = oracle
        # Pressed twice before the answer, it is asked once.
        held: list = []
        page.route("**/ops/scrape/oracle-students-csv/", lambda route: held.append(route))
        page.click("#oracleStudentsBtn")
        page.press("#oracleStudentsSection", "Enter")
        page.locator("#oracleStudentsForm").evaluate("(form) => form.requestSubmit()")
        page.wait_for_timeout(200)
        self.assertEqual(len(held), 1)
        self._answer(held[0])
        expect(result).to_have_text("1,204 students in data/students_list.csv, 3 lines skipped")
        expect(result).not_to_have_attribute("data-tone", "critical")
        sent = self._asked("oracle-students-csv")[1]
        for name, value in (("program", "CS"), ("section", "F")):
            self.assertRegex(sent, rf'name="{name}"\s+{value}\s')
        self.assertIn("4510001,CS", sent)
        expect(page.locator("#scrapeSource")).to_have_value("csv")
        expect(page.locator("#scrapeCsv")).to_have_value("data/students_list.csv")
        page.click("#scrapeStart")
        expect(page.locator(".dlg-body dl")).to_contain_text("data/students_list.csv")
        page.click(".btn-confirm")
        expect(page.locator(".dlg-body")).to_have_count(0)
        started = parse_qs(self._asked("start")[0], True)
        self.assertEqual(started["students_csv"], ["data/students_list.csv"])
        self.assertEqual(started["database_roster_token"], [""])
        self.assertEqual(self.trouble, [])


class GoToTests(_OfThePlan):
    """Ctrl or Cmd with K, which goes to a student or a page; and "?", which says the keys."""

    KEPT = "cmd_recent_students"

    @staticmethod
    def _asked(typed: str):
        def before(page) -> None:
            page.evaluate(
                "localStorage.setItem('cmd_recent_students', '[\"4510007\",\"4510012\"]')"
            )
            page.keyboard.press("Control+k")
            page.fill("#cmdInput", typed)

        return before

    @staticmethod
    def _keys(page) -> None:
        page.keyboard.press("?")

    def test_everything_fits_and_a_finger_can_hit_it(self):
        panel = "#cmdPalette .sbp-panel"
        self._fits(
            [
                ("admin", "/", self._asked(""), panel),
                ("admin", "/", self._asked("4510"), panel),
                ("admin", "/", self._asked("no such page"), panel),
                ("admin", "/", self._keys, "#dbKeys"),
            ]
        )

    def test_every_text_can_be_read(self):
        self._reads([("admin", "/", self._asked("")), ("admin", "/", self._keys)])

    def test_a_page_is_found_by_its_name_or_by_its_group(self):
        page = self._open("/")
        page.keyboard.press("Control+k")
        rows = page.locator("#cmdResults .sbp-opt")
        links = page.locator("#appSidebar .nav-sec .nav-a[href]")
        # At first every page of the sidebar, and no student yet.
        expect(rows).to_have_count(links.count())
        expect(page.locator("#cmdResults .sbp-group")).to_have_text(["Pages"])
        page.keyboard.type("PLAN")
        name = rows.locator(".sbp-opt-t")
        expect(name.first).to_have_text("Program Plan Viewer")
        expect(name.first.locator("mark")).to_have_text("Plan")
        expect(rows.first.locator(".sbp-opt-sec")).to_have_text("Curriculum")
        expect(rows.first.locator(".i svg")).to_be_visible()
        for one in name.all_inner_texts():
            self.assertIn("plan", one.lower())
        expect(page.locator("#cmdPalette [role=status]")).to_have_text(f"{rows.count()} results")
        expect(rows.first).to_have_attribute("aria-selected", "true")
        # The pages of a group follow those that are called so themselves.
        page.keyboard.press("ArrowDown")
        page.fill("#cmdInput", "curriculum")
        expect(rows.first).to_have_attribute("aria-selected", "true")
        self.assertEqual(rows.locator("mark").count(), 0)
        for one in rows.locator(".sbp-opt-sec").all_inner_texts():
            self.assertEqual(one, "Curriculum")
        self.assertGreater(rows.count(), 1)
        page.fill("#cmdInput", "no such page")
        expect(rows).to_have_count(0)
        expect(page.locator("#cmdPalette .sbp-empty")).to_be_visible()
        page.keyboard.press("Enter")
        expect(page.locator("#cmdInput")).to_be_focused()
        page.fill("#cmdInput", "program plan")
        page.keyboard.press("Enter")
        expect(page.locator("#cmdPalette")).to_be_hidden()
        expect(page.locator("#currentModule")).to_have_text("Program Plan Viewer")
        self.assertTrue(page.url.endswith("/#plan"), page.url)
        self.assertEqual(self.trouble, [])

    def test_a_student_is_opened_by_the_number_and_offered_again(self):
        page = self._open("/#plan")
        rows = page.locator("#cmdResults .sbp-opt")
        groups = page.locator("#cmdResults .sbp-group")
        for number in (MIDDLE, FAILED):
            page.evaluate("location.hash = 'plan'")
            expect(page.locator("#plan")).to_be_visible()
            page.keyboard.press("Control+k")
            page.keyboard.type(str(number)[:5])
            page.keyboard.type(str(number)[5:])
            expect(rows).to_have_text([str(number)])
            expect(groups).to_have_text(["Students"])
            page.keyboard.press("Enter")
            expect(page.locator("#sdName")).to_be_visible()
            expect(page.locator("#studentIdInput")).to_have_value(str(number))
            expect(page.locator("#sdRows tr").first).to_be_visible()
            expect(page).to_have_url(re.compile(rf"\?student_id={number}&.*#student$"))
            # The way back leads to where the number was typed.
            page.go_back()
            expect(page.locator("#plan")).to_be_visible()
        # The last one stands first, before the pages.
        page.keyboard.press("Control+k")
        expect(groups).to_have_text(["Recent students", "Pages"])
        self.assertEqual(rows.all_inner_texts()[:2], [str(FAILED), str(MIDDLE)])
        # Part of a number that is kept is enough, in the digits of either language.
        page.fill("#cmdInput", "\u0664\u0665\u0661\u0660\u0660\u0660\u0661")
        expect(rows).to_have_text([str(MIDDLE)])
        expect(rows.locator("mark")).to_have_text("4510001")
        page.fill("#cmdInput", "0001")
        expect(rows).to_have_text([str(MIDDLE)])
        rows.first.click()
        expect(page.locator("#studentIdInput")).to_have_value(str(MIDDLE))
        kept = page.evaluate(f"JSON.parse(localStorage.getItem('{self.KEPT}'))")
        self.assertEqual(kept, [str(MIDDLE), str(FAILED)])
        # No more than five are kept.
        page.evaluate(f"localStorage.setItem('{self.KEPT}', '[1, 2, 3, 4, 5]')")
        page.keyboard.press("Control+k")
        page.keyboard.type(str(FAILED))
        page.keyboard.press("Enter")
        kept = page.evaluate(f"JSON.parse(localStorage.getItem('{self.KEPT}'))")
        self.assertEqual(kept, [str(FAILED), "1", "2", "3", "4"])
        # What is there and cannot be read is nothing, and no trouble.
        for broken in ("not a list", "7", "null"):
            page.evaluate(f"localStorage.setItem('{self.KEPT}', '{broken}')")
            page.keyboard.press("Control+k")
            expect(groups).to_have_text(["Pages"])
            page.keyboard.press("Escape")
        self.assertEqual(self.trouble, [])

    def test_the_keys_move_in_the_list_and_give_the_keyboard_back(self):
        page = self._open("/#plan", viewport={"width": 1280, "height": 720})
        field, rows = page.locator("#planProgram"), page.locator("#cmdResults .sbp-opt")
        field.focus()
        page.keyboard.press("Control+k")
        expect(page.locator("#cmdInput")).to_be_focused()
        # What is behind it cannot be reached.
        self.assertTrue(page.locator("main").evaluate("(el) => Boolean(el.closest('[inert]'))"))
        many = rows.count()
        for key, at in (("ArrowDown", 1), ("ArrowUp", 0), ("ArrowUp", many - 1), ("Home", 0),
                        ("End", many - 1), ("ArrowDown", 0)):  # fmt: skip
            page.keyboard.press(key)
            expect(rows.nth(at)).to_have_attribute("aria-selected", "true")
            expect(rows.nth(at)).to_be_in_viewport(ratio=1)
            expect(page.locator("#cmdResults [aria-selected=true]")).to_have_count(1)
            expect(page.locator("#cmdInput")).to_have_attribute(
                "aria-activedescendant", rows.nth(at).get_attribute("id")
            )
        # Back at the first, the name of its group is in sight again.
        expect(page.locator("#cmdResults .sbp-group").first).to_be_in_viewport(ratio=1)
        rows.nth(3).hover()
        expect(rows.nth(3)).to_have_attribute("aria-selected", "true")
        page.keyboard.press("Tab")
        expect(page.locator("#cmdInput")).to_be_focused()
        page.locator("#cmdResults .sbp-group").first.click()
        expect(page.locator("#cmdInput")).to_be_focused()
        for leave in (
            lambda: page.keyboard.press("Escape"),
            lambda: page.keyboard.press("Control+k"),
            lambda: page.mouse.click(8, 300),
        ):
            expect(page.locator("#cmdPalette")).to_be_visible()
            leave()
            expect(page.locator("#cmdPalette")).to_be_hidden()
            expect(field).to_be_focused()
            self.assertFalse(
                page.locator("main").evaluate("(el) => Boolean(el.closest('[inert]'))")
            )
            page.keyboard.press("Control+k")
        page.keyboard.press("End")
        page.keyboard.press("Escape")
        page.keyboard.press("Control+k")
        expect(rows.first).to_be_in_viewport(ratio=1)
        page.keyboard.press("Escape")
        # An Arabic keyboard has another letter on the same key.
        page.evaluate("""document.body.dispatchEvent(new KeyboardEvent('keydown',
            { key: '\u0646', code: 'KeyK', ctrlKey: true, bubbles: true, cancelable: true }))""")
        expect(page.locator("#cmdPalette")).to_be_visible()
        page.keyboard.press("Escape")
        # Not over another window.
        page.locator("main").click(position={"x": 900, "y": 400})
        page.keyboard.press("?")
        page.keyboard.press("Control+k")
        expect(page.locator("#cmdPalette")).to_be_hidden()
        self.assertEqual(self.trouble, [])

    def test_a_question_mark_says_the_keys(self):
        page = self._open("/#plan")
        keys, tab = page.locator("#dbKeys"), page.locator("#planTabTerms")
        tab.click()
        for leave in ("Escape", "?"):
            page.keyboard.press("?")
            expect(keys).to_be_visible()
            expect(keys.locator("kbd")).to_have_text(["Ctrl", "\u2318", "K", "Esc", "?"])
            page.keyboard.press(leave)
            expect(keys).to_be_hidden()
            expect(tab).to_be_focused()
        # Typed into a field it is a letter.
        page.keyboard.press("Control+k")
        page.keyboard.type("?")
        expect(page.locator("#cmdInput")).to_have_value("?")
        expect(keys).to_be_hidden()
        self.assertEqual(self.trouble, [])


class AdvisorAdminTests(_OfThePlan):
    """Advisors: one added or changed by hand, and many made from the names on the students. What
    the second does to the data is in `test_seed_advisors_button_browser`."""

    PATH = "/#advisoradmin"
    SAVE, PREVIEW = "**/ops/advisors/upsert/", "**/ops/advisors/seed/preview/"
    QUESTION = {
        "key": "one", "name": PEOPLE[1], "why": "department",
        "people": [
            {
                "id": 41, "name": PEOPLE[1], "teaches": True, "advises": False, "signs_in": True,
                "sides": ["M"], "programmes": ["CS", "CS2"], "same_allowed": True,
            },
        ],
    }  # fmt: skip
    ASKED = {
        "error": "A person in another department already has this name. Is it the same person?",
        "question": QUESTION,
    }
    FOUND = {"ok": True, "fingerprint": "a" * 64, "new_accounts": 27, "questions": [QUESTION]}

    def _found(self, many: int) -> dict[str, object]:
        """What the preview of so many advisors answers: a table made for a terminal."""
        lines = [
            "",
            "  #  ID     Status   Username",
            "-" * 115,
            *(
                f"{n:>3}  {4000 + n}   NEW      advisor.{4000 + n}   {PEOPLE[1]}"
                for n in range(many)
            ),
            "",
            "Dry run -- no changes made.",
        ]
        return {**self.FOUND, "output": "\n".join(lines)}

    def _fill(self, page, **other: str) -> None:
        typed = {
            "advId": "4990001",
            "advName": PEOPLE[1],
            "advEmail": "one@uni.edu",
            "advDept": "CS",
        }
        for field, words in {**typed, **other}.items():
            page.fill(f"#{field}", words)

    def _nothing_typed(self, page) -> None:
        page.click("#advSave")
        page.locator("#advIdErr").wait_for()

    def _both_ask(self, page) -> None:
        """A name somebody has, by hand, and the same in the preview of the many."""
        page.route(self.SAVE, lambda route: route.fulfill(status=409, json=self.ASKED))
        page.route(self.PREVIEW, lambda route: route.fulfill(json=self._found(8)))
        self._fill(page)
        page.click("#advSave")
        page.locator("#advNameQuestion select").wait_for()
        self.trouble.clear()
        page.click("#advSeedBtn")
        page.locator("#advSeedQuestions select").wait_for()

    def test_everything_fits_and_a_finger_can_hit_it(self):
        self._fits(
            (("admin", self.PATH, self._nothing_typed), ("admin", self.PATH, self._both_ask))
        )

    def test_every_text_can_be_read(self):
        def both_and_a_wrong_field(page) -> None:
            self._both_ask(page)
            page.fill("#advEmail", "")
            page.click("#advSave")

        self._reads((("admin", self.PATH, both_and_a_wrong_field),))

    def test_what_is_missing_or_wrong_is_said_at_its_field(self):
        page = self._open(self.PATH)
        expect(page.locator("#advId")).to_be_focused()
        sent: list[str] = []
        page.on("request", lambda one: "/ops/advisors/" in one.url and sent.append(one.url))
        errors = page.locator("#aaForm .ux-field-error:visible")
        page.fill("#advName", PEOPLE[2])
        page.press("#advName", "Enter")
        self.assertEqual(
            errors.all_inner_texts(),
            ["Type the advisor ID.", "Type the email.", "Type at least one department."],
        )
        expect(page.locator("#advId")).to_be_focused()
        expect(page.locator("#advId")).to_have_accessible_description("Type the advisor ID.")
        # In the red of what is wrong.
        red = "(el) => getComputedStyle(el).color.match(/[0-9]+/g).map(Number)"
        r, g, b = errors.first.evaluate(red)[:3]
        self.assertTrue(r > 2 * g and r > 2 * b, (r, g, b))
        page.keyboard.type("4990001")
        expect(errors).to_have_count(2)
        self._fill(page, advEmail="one@uni")
        expect(errors).to_have_count(0)
        page.click("#advSave")
        self.assertEqual(
            errors.all_inner_texts(), ["Type the whole address, like advisor@uni.edu."]
        )
        expect(page.locator("#advEmail")).to_be_focused()
        self.assertEqual(sent, [])

    def test_an_advisor_is_saved_and_a_refusal_is_told_at_its_field(self):
        with live_server_paused(self.server_thread):
            AcademicAdvisor.objects.create(
                advisor_id="4990002", full_name=PEOPLE[0], email="taken@uni.edu", department="AI"
            )
        page = self._open(self.PATH)
        self._fill(page, advEmail="taken@uni.edu")
        page.click("#advSave")
        expect(page.locator("#advEmailErr")).to_have_text("Email is invalid or already used.")
        expect(page.locator("#advEmail")).to_be_focused()
        expect(page.locator("#advSaid")).to_be_hidden()
        self._fill(page)
        page.click("#advSave")
        expect(page.locator("#advSaid")).to_contain_text("Advisor saved: 4990001")
        expect(page.locator("#advSaid")).to_have_attribute("data-tone", "done")
        expect(page.locator("#advSave")).not_to_have_attribute("aria-busy", "true")
        with live_server_paused(self.server_thread):
            made = AcademicAdvisor.objects.get(advisor_id="4990001")
        self.assertEqual(
            (made.full_name, made.email, made.department), (PEOPLE[1], "one@uni.edu", "CS")
        )

    def test_a_name_somebody_has_is_asked_about(self):
        page = self._open(self.PATH)
        sent: list[dict[str, str]] = []

        def answer(route) -> None:
            sent.append(route.request.post_data_json)
            known = sent[-1]["person"]
            route.fulfill(status=200 if known else 409, json={"ok": True} if known else self.ASKED)

        page.route(self.SAVE, answer)
        self._fill(page)
        page.click("#advSave")
        question, note = page.locator("#advNameQuestion select"), page.locator("#advSaid")
        expect(question).to_be_focused()
        expect(note).to_have_text(self.ASKED["error"])
        # The question speaks of another department. That says nothing of the field.
        expect(page.locator("#aaForm .ux-field-error:visible")).to_have_count(0)
        expect(page.locator("#aaForm [aria-invalid=true]")).to_have_count(0)
        question.select_option("41")
        page.click("#advSave")
        expect(note).to_contain_text("Advisor saved: 4990001")
        expect(question).to_have_count(0)
        self.assertEqual([one["person"] for one in sent], ["", "41"])
        # Another name is another question.
        page.fill("#advName", PEOPLE[2])
        expect(note).to_be_hidden()
        page.unroute(self.SAVE)
        page.route(self.SAVE, lambda route: route.abort())
        page.click("#advSave")
        expect(note).to_have_attribute("data-tone", "critical")
        expect(note).not_to_be_empty()

    def test_the_preview_of_many_is_shown_taken_back_or_not_there(self):
        page = self._open(self.PATH)
        note, output = page.locator("#advMeta"), page.locator("#advSeedOutput")
        confirm, before = page.locator("#advSeedConfirm"), page.locator("#aaBefore")
        expect(before).to_be_visible()
        expect(note).to_be_hidden()
        page.route(self.PREVIEW, lambda route: route.fulfill(json=self._found(60)))
        page.click("#advSeedBtn")
        expect(note).to_have_text("Check the preview, then confirm. Nothing has changed yet.")
        expect(before).to_be_hidden()
        expect(page.locator("#advSeedQuestions select")).to_be_focused()
        # All of it is there, the buttons as well: the list scrolls by itself.
        self.assertEqual(output.inner_text().split("\n")[0], "  #  ID     Status   Username")
        self.assertNotIn("----", output.inner_text())
        self.assertTrue(output.evaluate("el => el.scrollHeight > el.clientHeight + 200"))
        expect(page.locator("#advSeedCancelBtn")).to_be_in_viewport(ratio=1)
        page.click("#advSeedCancelBtn")
        expect(note).to_have_text("Cancelled. Nothing was changed.")
        expect(page.locator("#advSeedBtn")).to_be_focused()
        for gone in (output, confirm):
            expect(gone).to_be_hidden()
        # Nobody to ask about and no new account: only the confirmation is left.
        quiet = {**self._found(3), "questions": [], "new_accounts": 0}
        page.unroute(self.PREVIEW)
        page.route(self.PREVIEW, lambda route: route.fulfill(json=quiet))
        page.click("#advSeedBtn")
        expect(page.locator("#advSeedConfirmBtn")).to_be_focused()
        for gone in ("#advSeedPasswordRow", "#advSeedQuestionsBox"):
            expect(page.locator(gone)).to_be_hidden()
        nothing = {
            "ok": True,
            "output": "No advisors found in student data.\n",
            "fingerprint": None,
        }
        page.unroute(self.PREVIEW)
        page.route(self.PREVIEW, lambda route: route.fulfill(json=nothing))
        page.click("#advSeedBtn")
        expect(note).to_have_text("Nothing to add. The preview has the details.")
        expect(output).to_have_text("No advisors found in student data.")
        expect(confirm).to_be_hidden()
        self.assertEqual(self.trouble, [])
        page.unroute(self.PREVIEW)
        page.route(
            self.PREVIEW, lambda route: route.fulfill(status=500, json={"error": "no table"})
        )
        page.click("#advSeedBtn")
        expect(note).to_contain_text("no table")
        expect(note).to_have_attribute("data-tone", "critical")
        expect(before).to_be_visible()


class PrerequisitesTests(_OfThePlan):
    """What comes before what in a plan: the map, its two ways, and the line at its foot."""

    PATH = "/#prereq"
    CHAIN = (
        "CS111",
        "CS212",
        "CS313",
        "CS414",
        "CS515",
        "CS616",
        "CS717",
        "CS818",
        "CS919",
        "CS910",
    )

    def _map(self, page, panel: str = "prereq") -> None:
        page.locator(f"#{panel} .db-after:not([aria-busy]) .pg-node").first.wait_for()

    def _box(self, page, code: str, host: str = "#preGraph"):
        return page.locator(f'{host} .pg-node[data-c="{code}"]')

    def _before(self, *links: tuple[str, str]) -> None:
        with live_server_paused(self.server_thread):
            for before, after in links:
                Prerequisite.objects.create(
                    program="CS", course_code=after, prerequisite_course_code=before
                )

    def _eleven_rows(self) -> None:
        """Six more courses in term 1, which nothing asks for: the map is high by itself."""
        with live_server_paused(self.server_thread):
            for n in range(6):
                ProgrammeRequirement.objects.create(
                    program="CS", course_code=f"GS10{n}", course_name=COURSES[3], programme_term=1,
                    credit_hours=2, type="Mandatory",
                )  # fmt: skip

    def test_everything_fits_and_a_finger_can_hit_it(self):
        def chosen(page) -> None:
            self._map(page)
            self._box(page, "CS616").click()

        def by_term(page) -> None:
            chosen(page)
            page.click('#preMode [data-mode="term"]')

        def no_plan(page) -> None:
            page.route("**/report/program-plan/**", lambda route: route.fulfill(json={}))
            self._ready(page, "/?again#prereq")
            page.locator("#prereq .db-note").wait_for()

        looks = (("admin", self.PATH, look) for look in (chosen, by_term, no_plan))
        self._fits(looks, scrolls="div#preGraph")

    def test_every_text_can_be_read(self):
        def chosen(page) -> None:
            self._map(page)
            self._box(page, "CS616").click()

        self._reads((("admin", self.PATH, chosen),))

    def test_it_opens_with_the_plan_and_its_longest_chain(self):
        self._before(("10(HOURS)", "CS111"))  # hours are no course of the chain
        for viewport, lines in ((DESK, 36), (PHONE, 0)):
            page = self._open(self.PATH, viewport=viewport)
            self._map(page)
            expect(page.locator("#prereq .pq-sum")).to_have_text("50 courses, 160 hours")
            self.assertEqual(page.locator("#preProgram option").all_inner_texts(), ["CS"])
            self.assertEqual(page.locator("#preGraph .pg-node").count(), 50)
            # A phone has the courses of a term under each other, and nothing to choose between.
            self.assertEqual(page.locator("#preGraph .pg-edge").count(), lines)
            self.assertEqual(page.locator("#preMode").is_visible(), bool(lines))
            self.assertEqual(
                page.locator("#preGraph .pg-band-lbl b").all_inner_texts(),
                [f"Term {n}" for n in range(1, 11)],
            )
            chain = page.locator("#prereq .pq-chain")
            expect(chain.locator("span").first).to_have_text("Longest chain: 10 terms")
            self.assertEqual(tuple(chain.locator("bdi").all_inner_texts()), self.CHAIN)
            # The address names the panel: to go there again leaves the bar where it is.
            page.goto(f"{self.live_server_url}{self.PATH}")
            self.assertEqual(page.locator("main").evaluate("(main) => main.scrollTop"), 0)
            # Two courses can be the elective of term 7; nobody has named one for term 8.
            expect(self._box(page, "CS1").locator(".pg-code")).to_have_text("CS463 +1")
            expect(self._box(page, "CS2").locator(".pg-code")).to_have_text("CS2")
            self._close()
        self.assertEqual(self.trouble, [])

    def test_a_chosen_course_says_what_it_needs_and_what_it_opens(self):
        page = self._open(self.PATH)
        self._map(page)
        said = page.locator("#prereq .pq-said")
        expect(said).to_have_text("Choose a course to see what it needs and opens.")
        for code, words in (
            ("CS616", ["CS616 Calculus II", "Needs CS515", "Opens CS717"]),
            ("CS910", ["CS910 Artificial Intelligence Programming", "Needs 130 earned hours, CS919"]),
            ("CS1", [f"CS463 +1 {' / '.join(['Artificial Intelligence Programming'] * 2)} (CS1)",
                     "No prerequisites"]),
        ):  # fmt: skip
            self._box(page, code).click()
            expect(said.locator("> span")).to_have_text(words)
            expect(self._box(page, code)).to_have_attribute("aria-pressed", "true")
        # With lines or without, the choice stays; Escape lets go of it.
        self._box(page, "CS616").click()
        self.assertEqual(page.locator("#preGraph .pg-edge.hl").count(), 9)
        self.assertEqual(
            page.locator("#preGraph .hl.pg-node").evaluate_all("(all) => all.length"), 10
        )
        page.click('#preMode [data-mode="term"]')
        expect(page.locator('#preMode [aria-pressed="true"]')).to_have_text("By term")
        self.assertEqual(page.locator("#preGraph .pg-edge").count(), 0)
        expect(self._box(page, "CS616")).to_have_attribute("aria-pressed", "true")
        expect(said.locator("b")).to_have_text("CS616")
        self._box(page, "CS616").press("Escape")
        expect(said).to_have_text("Choose a course to see what it needs and opens.")
        page.click('#preMode [data-mode="depth"]')
        self.assertEqual(page.locator("#preGraph .pg-edge").count(), 36)
        self.assertEqual(self.trouble, [])

    def test_the_rows_fill_the_window_and_nothing_has_to_be_scrolled(self):
        self._eleven_rows()
        page = self._open(self.PATH)
        self._map(page)
        tops = """() => {
            const host = document.querySelector('#preGraph'), all = [...host.querySelectorAll('.pg-node')]
                .map((one) => one.getBoundingClientRect());
            const end = Math.max(...all.map((one) => one.bottom));
            return { left: Math.round(host.getBoundingClientRect().bottom - end), over: host.scrollHeight - host.clientHeight,
                     first: Math.round(Math.min(...all.map((one) => one.top)) - host.querySelector('b').getBoundingClientRect().bottom) };
        }"""
        # Eleven rows have their own height at about 840: they move apart to fill a higher window, a
        # little together to fit a lower one, and keep their height where that would not do.
        for height, fits in ((1000, True), (900, True), (800, True), (700, False)):
            page.set_viewport_size({"width": 1440, "height": height})
            page.wait_for_function("(h) => innerHeight === h", arg=height)
            page.wait_for_timeout(60)
            seen = page.evaluate(tops)
            self.assertEqual(seen["over"] <= 1, fits, height)
            self.assertLess(seen["first"], 30, height)
            if fits:
                self.assertLess(seen["left"], 40, height)
        # The lines still end at their boxes.
        off = page.evaluate(
            """() => {
              const box = (code) => document.querySelector(`#preGraph [data-c="${code}"]`).getBoundingClientRect();
              return Math.max(...[...document.querySelectorAll('#preGraph .pg-edge')].map((line) => {
                const at = line.getPointAtLength(0).matrixTransform(line.getScreenCTM()), from = box(line.dataset.f);
                return Math.abs(at.y - (from.top + from.height / 2));
              }));
            }"""
        )
        self.assertLess(off, 1.5)
        # A link that draws the first boxes down draws the map with them: nothing is left over it.
        self._before(("CS212", "CS555"))
        self._ready(page, "/?again#prereq")
        self._map(page)
        self.assertLess(page.evaluate(tops)["first"], 30)
        self.assertEqual(self.trouble, [])

    def test_the_field_finds_a_course_and_the_file_is_about_it(self):
        page = self._open(self.PATH)
        self._map(page)
        link, aside = page.locator("#preXlsx"), page.locator("#preGraph .is-aside")
        page.locator("#prereq .pq-chain").click()
        page.keyboard.press("/")
        expect(page.locator("#preCourse")).to_be_focused()
        whole = {"program": "CS", "course_code": ""}
        for typed, others, course in (("calculus", 41, ""), ("cs 515", 49, "CS515"), ("", 0, "")):
            page.fill("#preCourse", typed)
            self.assertEqual(aside.count(), others, typed)
            self.assertEqual(asks(link.get_attribute("href")), {**whole, "course_code": course})
            expect(link).to_have_text(f"Export {course or 'XLSX'}")
        page.fill("#preCourse", "cs 515")
        page.keyboard.press("Enter")
        expect(aside).to_have_count(0)
        expect(self._box(page, "CS515")).to_have_attribute("aria-pressed", "true")
        file = page.request.get(f"{self.live_server_url}{link.get_attribute('href')}")
        self.assertEqual((file.status, file.headers["content-type"].split(".")[-1]), (200, "sheet"))
        # Nobody is called so: nothing is chosen, and the file is of the whole plan.
        page.fill("#preCourse", "XYZ999")
        self.assertEqual(aside.count(), 50)
        page.keyboard.press("Enter")
        expect(self._box(page, "CS515")).to_have_attribute("aria-pressed", "true")
        self.assertEqual(asks(link.get_attribute("href")), whole)
        self.assertEqual(self.trouble, [])

    def test_what_cannot_be_loaded_is_said_and_can_be_asked_for_again(self):
        broken = {"program-plan": True, "prerequisites": False}

        def answer(route) -> None:
            name = urlsplit(route.request.url).path.split("/")[2]
            route.fulfill(status=500, json={}) if broken.get(name) else route.continue_()

        page = self._page(self.people["admin"])
        page.route("**/report/**", answer)
        self._go(page, self.PATH)
        note = page.locator("#prereq .db-note")
        expect(note).to_contain_text("The plan could not be loaded.")
        expect(page.locator("#prereq .db-after")).to_be_hidden()
        broken.update({"program-plan": False, "prerequisites": True})
        note.locator("button").click()
        expect(note).to_contain_text("The prerequisites could not be loaded.")
        expect(page.locator("#prereq .db-after")).to_be_hidden()
        # The plan shows all the same, and says of the one column that it is not known.
        page.evaluate("location.hash = '#plan'")
        row = page.locator('#planTable tr:has([data-course="CS212"])')
        expect(row.locator(".pq-first")).to_have_text("Unavailable")
        expect(page.locator("#plan .db-note")).to_contain_text("The prerequisites could not be")
        broken.clear()
        page.locator("#plan .db-note button").click()
        expect(page.locator("#plan .db-note")).to_be_hidden()
        expect(row.locator(".pq-first")).to_have_text("CS111")
        page.evaluate("location.hash = '#prereq'")
        self._map(page)
        expect(note).to_be_hidden()
        self.assertEqual({"500" in one for one in self.trouble}, {True})

    def test_a_plan_does_not_wait_for_its_requirements_for_ever(self):
        page = self._page(self.people["admin"])
        page.clock.install()
        held = []
        page.route("**/report/prerequisites/**", lambda route: held.append(route))
        self._go(page, "/#plan")
        row = page.locator('#planTable tr:has([data-course="CS212"])')
        with page.expect_response("**/report/program-plan/**"):
            pass
        self.assertEqual(row.count(), 0)
        page.clock.run_for(10_500)
        expect(row.locator(".pq-first")).to_have_text("Unavailable")
        expect(page.locator("#plan .pq-needs")).to_have_count(0)

    def test_a_requirement_in_the_wrong_term_is_said_under_the_map(self):
        # Two courses of a term that each ask for the other.
        self._before(("CS222", "CS212"), ("CS212", "CS222"))
        self._eleven_rows()
        page = self._open(self.PATH)
        self._map(page)
        expect(page.locator("#preGraph .pg-warn")).to_contain_text("CS222 \u2192 CS212")
        over = page.evaluate(
            "() => { const one = q('preGraph'); return one.scrollHeight - one.clientHeight; }"
        )
        self.assertLessEqual(over, 1)
        self.assertEqual(self.trouble, [])


class ProgramPlanTests(_OfThePlan):
    """The plan of a programme: its courses as a list, in the columns of their terms, and as the map."""

    PATH = "/#plan"

    def _plan(self, page) -> None:
        page.locator("#plan .db-after:not([aria-busy]) .pq-course").first.wait_for(state="attached")

    def _short_term(self) -> None:
        with live_server_paused(self.server_thread):
            ProgrammeRequirement.objects.filter(course_code="CS950").delete()

    def test_everything_fits_and_a_finger_can_hit_it(self):
        def view(name: str):
            def opened(page) -> None:
                self._plan(page)
                page.click(f"#planTab{name}")

            return opened

        self._fits(
            (("admin", self.PATH, view(name)) for name in ("Terms", "List", "Map")),
            scrolls="div#planMap",
        )

    def test_every_text_can_be_read(self):
        def the_list(page) -> None:
            self._plan(page)
            page.click("#planTabList")

        self._reads((("admin", self.PATH, self._plan), ("admin", self.PATH, the_list)))

    def test_a_course_is_called_as_the_reader_reads(self):
        with live_server_paused(self.server_thread):
            one = section("CS121", "M1")
            one.course_name = "\u0641\u064a\u0632\u064a\u0627\u0621 ( 2 )"
            one.save()
        page = self._open(self.PATH, language="ar")
        self._plan(page)

        def called(code: str):
            return page.locator(f'#planTerms [data-course="{code}"] .pq-name')

        expect(called("CS121")).to_have_text("\u0641\u064a\u0632\u064a\u0627\u0621 (2)")
        # Nobody has an Arabic name for this one.
        expect(called("CS131")).to_have_text(course_name(COURSES[4]))
        self.assertEqual(self.trouble, [])

    def test_the_terms_stand_beside_each_other_with_their_hours(self):
        self._short_term()
        page = self._open(self.PATH, viewport={"width": 1440, "height": 900})
        self._plan(page)
        expect(page.locator('.db-acts[data-for="plan"] .pq-sum')).to_have_text(
            "49 courses, 156 hours"
        )
        seen = page.evaluate(
            """() => [...document.querySelectorAll('#planTerms .pq-term')].map((one) => ({
                name: one.querySelector('h2').innerText, hours: one.querySelector('.pq-h .num').innerText,
                full: Number(one.querySelector('.bar-of rect:last-of-type').getAttribute('width')),
                boxes: [...one.querySelectorAll('.pq-course')].map((box) => {
                  const at = box.getBoundingClientRect();
                  return [Math.round(at.top), Math.round(at.height)];
                }),
                left: Math.round(one.getBoundingClientRect().left),
            }))"""
        )
        self.assertEqual([one["name"] for one in seen], [f"Term {n}" for n in range(1, 11)])
        self.assertEqual([one["hours"] for one in seen], ["16"] * 9 + ["12"])
        most = seen[0]["full"]
        self.assertEqual([round(one["full"] / most, 2) for one in seen], [1] * 9 + [0.75])
        self.assertEqual([len(one["boxes"]) for one in seen], [5] * 9 + [4])
        # Ten columns, and the courses of a row are as high as each other.
        self.assertEqual(len({one["left"] for one in seen}), 10)
        for row in range(4):
            self.assertEqual(len({tuple(one["boxes"][row]) for one in seen}), 1, row)
        course = page.locator('#planTerms [data-course="CS212"]')
        expect(course.locator(".pq-top")).to_have_text("CS2123")
        expect(course.locator(".pq-name")).to_have_text("Islamic Studies: Ethics of the Profession")
        expect(course.locator(".pq-needs")).to_have_text("CS111")
        expect(page.locator('#planTerms [data-course="CS111"] .pq-needs')).to_have_count(0)
        expect(page.locator('#planTerms [data-course="CS910"] .pq-needs')).to_have_text(
            "130 earned hours, CS919"
        )
        # Every elective is dashed, named by the department or not.
        dashed = page.locator("#planTerms .is-elective")
        self.assertEqual(dashed.locator("b").all_inner_texts(), ["CS463 +1", "CS2"])
        styles = dashed.evaluate_all("(all) => all.map((one) => getComputedStyle(one).borderStyle)")
        self.assertEqual(styles, ["dashed"] * 2)
        # A narrower window has them in two rows of five, and a phone one under the other.
        for width, columns in ((900, 5), (390, 1)):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function(
                """(n) => new Set([...document.querySelectorAll('.pq-term')]
                    .map((one) => Math.round(one.getBoundingClientRect().left))).size === n""",
                arg=columns,
            )
        self.assertEqual(self.trouble, [])

    def test_a_word_wider_than_its_card_is_parted_with_a_hyphen(self):
        with live_server_paused(self.server_thread):
            ProgrammeRequirement.objects.filter(course_code="CS111").update(
                course_name="LEADERSHIP AND ENTREPRENEURSHIP"
            )
        page = self._open(self.PATH, viewport={"width": 1440, "height": 900})
        self._plan(page)
        name = page.locator('#planTerms [data-course="CS111"] .pq-name > bdi')
        for width, said in (
            (1440, "Leadership and Entrepreneur\u00adship"),
            (1280, "Leadership and Entre\u00adpreneur\u00adship"),
            (1100, "Leadership and Entrepreneurship"),
            (1440, "Leadership and Entrepreneur\u00adship"),
        ):
            page.set_viewport_size({"width": width, "height": 900})
            expect(name).to_have_js_property("textContent", said)
            self.assertEqual(page.evaluate(BROKEN, "#planTerms .pq-name > bdi"), [], width)
        self.assertEqual(self.trouble, [])

    def test_the_list_keeps_its_terms_and_says_what_each_course_needs(self):
        self._short_term()
        with live_server_paused(self.server_thread):
            ElectiveCourse.objects.filter(course_code="CS463").update(prerequisites_csv="CS414")
            ElectiveCourse.objects.filter(course_code="CS468").update(course_name=COURSES[4])
        page = self._open(self.PATH)
        self._plan(page)
        # Its two courses need different things: that is for the list to say.
        expect(page.locator('#planTerms [data-course="CS1"] .pq-needs')).to_have_count(0)
        expect(page.locator('#planMap .pg-edge[data-t="CS1"]')).to_have_count(0)
        page.click("#planTabList")
        expect(page.locator("#planTabList")).to_have_attribute("aria-selected", "true")
        expect(page.locator("#planViewTerms")).to_be_hidden()
        heads = page.locator("#planTable .table-group-row")
        self.assertEqual(heads.count(), 10)
        expect(heads.first).to_have_text("Term 1 5 courses, 16 hours")
        expect(heads.last).to_have_text("Term 10 4 courses, 12 hours")
        row = lambda code: page.locator(f'#planTable tr:has([data-course="{code}"]) > td')  # noqa: E731
        expect(row("CS111").nth(2)).to_have_text("None")
        expect(row("CS212")).to_have_text(
            ["CS212", "Islamic Studies: Ethics of the Profession", "CS111", "3"]
        )
        expect(row("CS910").nth(2)).to_have_text("130 earned hours, CS919")
        expect(row("CS1")).to_have_text([
            "CS463 / CS468elective CS1",
            "Artificial Intelligence Programming / Computer Organization and Architecture",
            "CS414 / None", "4",
        ])  # fmt: skip
        # Sorted, each term keeps its own courses.
        page.click("#planTable th.pq-hours")
        page.click("#planTable th.pq-hours")
        hours = page.evaluate(
            """() => [...document.querySelectorAll('#planTable tbody tr')].map((one) =>
                one.matches('.table-group-row') ? '|' : one.cells[3].innerText).join('')"""
        )
        self.assertEqual(hours, "|44332" * 9 + "|4332")
        page.set_viewport_size(PHONE)
        # On a phone a course that needs nothing does not say so.
        expect(row("CS111").nth(2)).to_be_hidden()
        expect(row("CS212").nth(2)).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_one_named_course_speaks_for_its_elective(self):
        with live_server_paused(self.server_thread):
            map_elective(
                academic_year="1448", term=1, programme="CS", placeholder_code="CS2",
                elective=ElectiveCourse.objects.create(
                    programme="CS", course_code="CS470", course_name=COURSES[3], credit_hours=4,
                    prerequisites_csv="CS313, CS424",
                ),
            )  # fmt: skip
        page = self._open(self.PATH)
        self._plan(page)
        box = page.locator('#planTerms [data-course="CS2"]')
        expect(box.locator("b")).to_have_text("CS470")
        expect(box.locator(".pq-name")).to_have_text(
            "Islamic Studies: Ethics of the Profession (CS2)"
        )
        expect(box.locator(".pq-needs")).to_have_text("CS313, CS424")
        box.click()
        expect(page.locator("#plan .pq-said > span")).to_have_text([
            "CS470 Islamic Studies: Ethics of the Profession (CS2)", "Needs CS313, CS424",
        ])  # fmt: skip
        lines = page.locator('#planMap .pg-edge[data-t="CS2"]')
        self.assertEqual(
            sorted(lines.evaluate_all("(all) => all.map((one) => one.dataset.f)")),
            ["CS313", "CS424"],
        )
        # The term the department named it for is the one the sign speaks of.
        page.click("#planTabTerms")
        page.click("#plan .pq-legend .ux-info")
        expect(page.locator(".ux-info-words:visible")).to_contain_text("Term 1, 1448")
        self.assertEqual(self.trouble, [])

    def test_an_elective_of_many_courses_is_called_by_the_first(self):
        with live_server_paused(self.server_thread):
            map_elective(
                academic_year="1448", term=1, programme="CS", placeholder_code="CS1",
                elective=ElectiveCourse.objects.create(
                    programme="CS", course_code="CS499", course_name=COURSES[2], credit_hours=4,
                    prerequisites_csv="",
                ),
            )  # fmt: skip
        page = self._open(self.PATH)
        self._plan(page)
        box = page.locator('#planTerms [data-course="CS1"]')
        expect(box.locator("b")).to_have_text("CS463 +2")
        expect(box.locator(".pq-name")).to_have_text(
            "Artificial Intelligence Programming / \u2026 (CS1)"
        )
        names = ["Artificial Intelligence Programming"] * 2 + ["Calculus II"]
        expect(box).to_have_attribute("title", " / ".join(names))
        row = page.locator('#planTable tr:has([data-course="CS1"])')
        expect(row.locator(".pq-name")).to_have_text(" / ".join(names))
        self.assertEqual(self.trouble, [])

    def test_an_elective_says_whose_it_is_where_men_and_women_have_different_ones(self):
        with live_server_paused(self.server_thread):
            for code, name, sides in (("CS470", COURSES[3], "M"), ("CS475", COURSES[2], "F")):
                map_elective(
                    academic_year="1448", term=1, programme="CS", placeholder_code="CS2",
                    sides=sides,
                    elective=ElectiveCourse.objects.create(
                        programme="CS", course_code=code, course_name=name, credit_hours=4,
                        prerequisites_csv="",
                    ),
                )  # fmt: skip
        for language, men, women in (("en", "men", "women"), ("ar", "للطلاب", "للطالبات")):
            page = self._open(self.PATH, language=language)
            self._plan(page)
            said = f"Islamic Studies: Ethics of the Profession ({men}) / Calculus II ({women})"
            box = page.locator('#planTerms [data-course="CS2"]')
            expect(box.locator("b")).to_have_text("CS470 +1")
            expect(box.locator(".pq-name")).to_have_text(f"{said} (CS2)")
            page.click("#planTabList")
            row = page.locator('#planTable tr:has([data-course="CS2"])')
            expect(row.locator(".pq-name")).to_have_text(said)
            # What both have says nothing of it.
            row = page.locator('#planTable tr:has([data-course="CS1"])')
            expect(row.locator(".pq-name")).not_to_contain_text(women)
            self._close()
        self.assertEqual(self.trouble, [])

    def test_a_course_of_the_list_or_a_term_opens_its_place_on_the_map(self):
        for viewport in (DESK, PHONE):
            page = self._open(self.PATH, viewport=viewport)
            self._plan(page)
            for tab, place in (("Terms", "#planTerms"), ("List", "#planTable")):
                page.click(f"#planTab{tab}")
                page.locator(f'{place} [data-course="CS717"]').click()
                expect(page.locator("#planTabMap")).to_have_attribute("aria-selected", "true")
                box = page.locator('#planMap .pg-node[data-c="CS717"]')
                expect(box).to_be_focused()
                expect(box).to_be_in_viewport()
                expect(box).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#plan .pq-said")).to_be_in_viewport()
                expect(page.locator("#plan .pq-said b")).to_have_text("CS717")
                box.press("Escape")
                expect(page.locator("#plan .pq-said b")).to_have_count(0)
            self._close()
        self.assertEqual(self.trouble, [])

    def test_both_panels_are_about_the_same_programme(self):
        with live_server_paused(self.server_thread):
            for term, code in enumerate(("IS111", "IS212"), 1):
                ProgrammeRequirement.objects.create(
                    program="IS", course_code=code, course_name=COURSES[term], programme_term=term,
                    credit_hours=3, type="Mandatory",
                )  # fmt: skip
            # A programme that has no name yet is told by its code.
            Programme.objects.all().delete()
            Programme.objects.create(
                code="IS", name="Information Systems", name_ar="\u0646\u0638\u0645",
                department=Department.objects.create(code="XIS", name="X", name_ar="X"),
            )  # fmt: skip
        page = self._open(self.PATH)
        self._plan(page)
        self.assertEqual(
            page.locator("#planProgram option").all_inner_texts(), ["CS", "IS, Information Systems"]
        )
        page.click("#planTabList")
        page.click("#planTable th.pq-hours")
        sorts = page.locator('#planTable th:is([aria-sort="ascending"], [aria-sort="descending"])')
        expect(sorts).to_have_count(1)
        page.select_option("#planProgram", "IS")
        # Another plan comes in the order of its codes.
        expect(sorts).to_have_count(0)
        sums = page.locator('.db-acts[data-for="plan"] .pq-sum')
        expect(sums).to_have_text("2 courses, 6 hours")
        # Nothing comes before anything in it, so there is no chain to tell.
        page.evaluate("location.hash = '#prereq'")
        expect(page.locator("#prereq .pq-sum")).to_have_text("2 courses, 6 hours")
        expect(page.locator("#prereq .pq-chain")).to_be_hidden()
        link = page.locator("#preXlsx")
        self.assertEqual(asks(link.get_attribute("href"))["program"], "IS")
        # What is looked for is looked for in the next plan too, and so is the file's course.
        page.fill("#preCourse", "CS212")
        self.assertEqual(asks(link.get_attribute("href"))["course_code"], "")
        page.select_option("#preProgram", "CS")
        expect(page.locator("#prereq .pq-sum")).to_have_text("50 courses, 160 hours")
        self.assertEqual(
            asks(link.get_attribute("href")), {"program": "CS", "course_code": "CS212"}
        )
        self.assertEqual(page.locator("#preGraph .is-aside").count(), 49)
        page.click('#preMode [data-mode="term"]')
        self.assertEqual(page.locator("#preGraph .is-aside").count(), 49)
        page.evaluate("location.hash = '#plan'")
        expect(sums).to_have_text("50 courses, 160 hours")
        self.assertEqual(self.trouble, [])

    def test_the_programme_chosen_last_is_the_one_shown(self):
        with live_server_paused(self.server_thread):
            ProgrammeRequirement.objects.create(
                program="IS", course_code="IS111", course_name=COURSES[0], programme_term=1,
                credit_hours=3, type="Mandatory",
            )  # fmt: skip
        page = self._open(self.PATH)
        self._plan(page)
        held = []
        page.route("**/report/program-plan/**", lambda route: held.append(route))
        page.select_option("#planProgram", "IS")
        # The other panel's file is of the same programme at once.
        self.assertEqual(asks(page.locator("#preXlsx").get_attribute("href"))["program"], "IS")
        page.locator('#plan .db-after[aria-busy="true"]').wait_for()
        page.select_option("#planProgram", "CS")
        page.locator("#plan .db-after:not([aria-busy])").wait_for()
        with page.expect_response("**/report/program-plan/**"):
            held[0].continue_()
        page.wait_for_timeout(200)
        sums = page.locator('.db-acts[data-for="plan"] .pq-sum')
        expect(sums).to_have_text("50 courses, 160 hours")
        page.select_option("#planProgram", "IS")
        expect(sums).to_have_text("1 course, 3 hours")
        self.assertEqual(self.trouble, [])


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

    def test_back_and_forward_lead_from_one_student_to_the_other(self):
        page = self._open("/#batch")
        number, field = page.locator("#sdNumber"), page.locator("#studentIdInput")
        strict, relaxed = (
            page.locator(f'#sdMode input[value="{mode}"]') for mode in ("strict", "relaxed")
        )
        page.click('#appSidebar [data-target="student"]')
        for sid in (MIDDLE, FAILED):
            field.fill(str(sid))
            page.keyboard.press("Enter")
            expect(number).to_have_text(str(sid))
        page.locator("#sdMode").get_by_text("Passed and studying", exact=True).click()
        expect(page).to_have_url(re.compile(rf"student_id={FAILED}&.*&mode=relaxed#student"))
        page.go_back()
        expect(number).to_have_text(str(MIDDLE))
        expect(field).to_have_value(str(MIDDLE))
        expect(strict).to_be_checked()
        self.assertIn(f"student_id={MIDDLE}&year=1448&semester=1&mode=strict#student", page.url)
        # Before them was another panel, with its own name over it.
        page.go_back()
        expect(page.locator("#batch")).to_be_visible()
        expect(page.locator("#student")).to_be_hidden()
        expect(page.locator("#currentModule")).to_have_text("Batch Recommender")
        page.go_forward()
        expect(number).to_have_text(str(MIDDLE))
        page.go_forward()
        expect(number).to_have_text(str(FAILED))
        expect(relaxed).to_be_checked()
        # From the menu, where nobody is named, the panel waits for a number.
        page.go_back()
        page.go_back()
        page.click('#appSidebar [data-target="student"]')
        expect(page.locator("#sdEmpty")).to_be_visible()
        expect(page.locator("#sdWork")).to_be_hidden()
        expect(field).to_have_value("")
        self.assertEqual(self.trouble, [])

    def test_what_opens_a_course_is_a_choice(self):
        page = self._open(self.PATH)
        count = page.locator("#sdTab-open .ux-tab-count")
        expect(count).not_to_have_text("")
        strict = int(count.inner_text())
        page.locator("#student").get_by_text("Passed and studying", exact=True).click()
        for link in ("#spCsvExport", "#studentCsvLink"):
            expect(page.locator(link)).to_have_attribute("href", re.compile("mode=relaxed"))
        self.assertGreater(int(count.inner_text()), strict)
        self.assertIn("&mode=relaxed#student", page.url)
        # Whoever opens that address has the same choice, and the same files.
        page.reload()
        for link in ("#spCsvExport", "#studentCsvLink"):
            expect(page.locator(link)).to_have_attribute("href", re.compile("mode=relaxed"))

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


class _EveryPanel(_OfThePlan):
    """All the panels of the super administrator, each with its answer."""

    def _ready(self, page, path: str) -> None:
        scraper = {
            "status": a_run_of_the_scraper("failed"),
            "source-summary": {"ok": True, "database": ScrapeTests.ROSTER},
        }
        page.route(
            "**/ops/scrape/**",
            lambda route: route.fulfill(json=scraper[route.request.url.split("/")[-2]]),
        )
        super()._ready(page, path)

    @staticmethod
    def _looks():
        """The way to each panel, and what somebody does there first."""

        def wait_for(panel: str, part: str):
            there = f"#{panel} .db-after:not([aria-busy]) {part}"
            return lambda page: page.locator(there).first.wait_for()

        def reasons(page) -> None:
            DebugTests()._many(page)
            page.locator("#dbgTable tbody tr").nth(5).click()

        def who_may(code: str):
            return lambda page: EligibilityTests()._check(page, code)

        return (
            ("/", None),
            (f"/?student_id={MIDDLE}#student", lambda page: page.click("#sdTab-all")),
            (f"/?student_id={FAILED}#student", lambda page: page.click("#sdTab-locked")),
            ("/#batch", BatchTests()._run),
            ("/#prereq", wait_for("prereq", ".pg-node")),
            ("/#plan", wait_for("plan", ".pq-course")),
            ("/#scrape", lambda page: page.locator("#scrapeHistory > li").nth(3).wait_for()),
            ("/#debug", reasons),
            ("/#conflictmatrix", ConflictMatrixTests()._forty),
            ("/#eligibility", who_may(EligibilityTests.OPEN)),
            ("/#eligibility", who_may("XX999")),
            ("/#advisoradmin", lambda page: page.click("#advSave")),
            ("/#exports", None),
            ("/#highpriority", HighPriorityTests()._all_kinds),
        )


class OnPaperTests(_EveryPanel):
    """What comes out of a printer: the panel with its answer, and nothing that is only pressed."""

    def test_every_panel_is_printed_whole(self):
        lost = []
        for language in LANGUAGES:
            for path, before in self._looks():
                page = self._open(path, language=language)
                if before:
                    before(page)
                page.emulate_media(media="print")
                # A window of 718 px draws the map of a phone. The sheet has the one of the screen.
                for width, height in ((718, 1000), (780, 1000), (1047, 700)):
                    page.set_viewport_size({"width": width, "height": height})
                    page.wait_for_timeout(100)
                    found = page.evaluate(LOST) + page.evaluate(BESIDE)
                    lost += [f"{language}, {path}, {width} px: {one}" for one in found]
                self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(lost, [], "\n".join(["", *lost]))

    def test_what_is_only_pressed_stays_on_the_screen(self):
        page = self._open(OneStudentTests.PATH)
        page.locator("#sdRows tr").first.wait_for()
        page.emulate_media(media="print")
        expect(page.locator("#sdTabs .ux-tab:visible")).to_have_text(re.compile("^Can register"))
        for name in ("#sdForm", "#sdMode", "#sdFind", "#sdSort", "#sdCourse", "#sdRows .sd-mark"):
            expect(page.locator(name).first).to_be_hidden()
        self._close()

        page = self._open(ProgramPlanTests.PATH)
        page.locator("#plan .pq-course").first.wait_for()
        page.emulate_media(media="print")
        expect(page.locator("#plan .ux-tab:visible")).to_have_count(1)
        # The bar says whose plan it is, and how large.
        for name in ("#planProgram", '[data-for="plan"] .pq-sum'):
            expect(page.locator(name)).to_be_visible()
            expect(page.locator(name)).to_be_in_viewport()
        self.assertEqual(self.trouble, [])
