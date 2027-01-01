"""The panels of the dashboard (`/` and `/#<panel>`), in a real browser.

Each in English and Arabic: nothing cut, off the page, scrolling sideways or printed over other
text, at every width, with the normal and with wide fonts; every control big enough for a finger
on a phone; every text readable in light and dark; and what each panel does when it is used. The
people are made up, and their names are as long as real ones get. How it is measured is told in
`test_timetable_request_browser`.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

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
from core.services.conflict_matrix import build_conflict_matrix_report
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

    def _fits(self, looks) -> None:
        """``looks``: who opens what, and what happens there before it is measured; and, where a
        part floats over the page, that part, which is then measured by itself."""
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
        expect(side.locator(".db-facts dd")).to_have_text(["3", "2"])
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
            courses = [f"CS10{n}" for n in range(1, 8)]
            matrix = [
                [99 if i == j else steps[(max(i, j) - 1) % 6] for j in range(7)] for i in range(7)
            ]
            answer = {
                "courses": courses, "matrix": matrix, "student_count": 99, "total_students": 120,
                "students": [
                    {"student_id": 4_010_001 + n, "name": PEOPLE[n % 3], "recommended_courses": courses}
                    for n in range(9)
                ],
            }  # fmt: skip
            page.route("**/report/conflict-matrix/**", lambda route: route.fulfill(json=answer))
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
        page.locator("#student").get_by_text("Passed and studying", exact=True).click()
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
