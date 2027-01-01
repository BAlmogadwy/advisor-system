"""An advisor's students in a real browser: the list, its foot, and the student who is open.

Nothing is cut, runs off the page or is printed over other text at any width, in English and Arabic
and in fonts as wide as CI's; on a phone a finger can hit every control; and every text can be read
in light and dark. The open student stands beside the list, or over it where the window has no room
for both. The students are made up, with names and courses as long as real ones, and only the last
test asks the server itself for them. What the tabs, the heads and the picker do is tested in
`test_portfolio_premium_browser`.
"""

from __future__ import annotations

import re
from pathlib import Path

from django.test import override_settings

from tests.access_kit import college as whole
from tests.access_kit import person, role
from tests.live_server_idle import live_server_paused
from tests.request_demand_support import (
    ALGORITHMS,
    NO,
    add,
    college,
    in_plan,
    section,
    send,
    student,
)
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
from tests.test_timetable_request_demand_browser import COURSE, LONG, LONG_AR

PAGE = "/advisor-portfolio/"
ADVISOR = "9001"
#: As long as the longest name of a real one.
ADVISOR_NAME = "عبدالمحسن عبدالرحمن محمد الشمراني"
DESK = {"width": 1440, "height": 900}
WIDTHS = (1440, 1100, 820, 390, 360, 320)
FIRST = 4400100
STATUSES = (
    "ACTIVE",
    "ACTIVE WITH ACADEMIC WARNING 1",
    "ACTIVE-LAST WARNING EXCEPTION",
    "EXCUSED WITHDRAWN",
    "GRADUATION EXPECTED",
    "",
)
REASONS = ([], ["high_priority_missing"], ["zero_current_term_hours"], [], ["low_gpa"])
CODES = ("CS340", "MATH204", "STAT301", "ENGL102", "PHYS103", "GS161", "CYBR472")
WAITS = (
    {"kind": "feedback", "url": "/ops/timetable-feedback/TF-1/", "days": 41, "late": True},
    {"kind": "requests", "url": "/ops/timetable-requests/TR-1/", "days": 11, "late": True},
    {"kind": "questions", "url": "/ops/advisor-inbox/#case-1", "days": 0, "late": False},
)


def one(n: int) -> dict:
    """The nth student. The first has something of everything and is the first one listed."""
    full = n == 0
    missing = [
        {"course_code": code, "score": 9.25 - at, "term_pattern": "odd"}
        for at, code in enumerate(CODES[: 7 if full else n % 4])
    ]
    reasons = ["low_gpa", "high_priority_missing"] if full else REASONS[n % len(REASONS)]
    hours = 21 if full else (0 if "zero_current_term_hours" in reasons else 9 + n % 10)
    return {
        "student_id": FIRST + n,
        "registration_no": "448100777" if full else str(FIRST + n),
        "name": LONG if full or n % 3 else LONG_AR,
        "shown_name": LONG.title() if full or n % 3 else LONG_AR,
        "program": ("CS", "AI2", "CYP2")[n % 3],
        "section": "F" if n % 2 == 0 else "M",
        "status": "GRADUATION EXPECTED" if full else STATUSES[n % len(STATUSES)],
        "gpa": 1.02 if full else (None if n % 9 == 4 else 1.6 + (n * 7 % 34) / 10),
        "total_earned_credits": 131 if full else 20 + n,
        "total_registered_credits": 152 if full else 30 + n,
        "current_term_registered_hours": hours,
        "needs_attention": bool(reasons),
        "attention_reasons": reasons,
        "has_high_priority_missing": bool(missing),
        "high_priority_missing_courses": missing,
        "risk_score": 47.65 if full else round(sum(c["score"] for c in missing) / 4, 2),
        "risk_parts": {"gpa": 4.9, "no_hours": 3.0} if full else {"gpa": 0, "no_hours": 0},
        "waiting": WAITS if full else WAITS[1:2] if n % 5 == 1 else [],
        "this_term": [{"code": code, "hours": 3} for code in CODES] if full else [],
    }


def a_roster(language: str = "en", count: int = 57, **changes) -> dict:
    called = COURSE["course_name_ar" if language == "ar" else "course_name"]
    students = [one(n) for n in range(count)]
    return {
        "mapping_ready": True,
        "advisor": {"advisor_id": ADVISOR, "full_name": ADVISOR_NAME},
        "items": students,
        "count": count,
        "summary": {"program_breakdown": {"CS": 19, "AI2": 19, "CYP2": 19}},
        "course_names": {
            programme: dict.fromkeys(CODES, called) for programme in ("CS", "AI2", "CYP2")
        },
        **changes,
    }


#: How many lines the words of an element take.
LINES = """(what) => { const range = document.createRange();
  range.selectNodeContents(document.querySelector(what));
  return new Set([...range.getClientRects()].filter(r => r.width).map(r => Math.round(r.bottom))).size; }"""

#: Whether the line of tabs ends before the words at its end, or stands above them.
PARTED = """() => { const box = it => document.querySelector(it).getBoundingClientRect();
  const tabs = box('.ap-line > .ux-overflow'), end = box('#apLineEnd');
  return tabs.bottom <= end.top + 1 || tabs.right <= end.left + 1 || end.right <= tabs.left + 1; }"""

#: What shared parts do on purpose: tabs without room scroll, and an arrow beside them says so; a
#: field is as high as the frame round it; and the longest name there is ends in dots where the
#: site's own letters could not be loaded.
MEANT = re.compile(
    r'scrolls sideways: div#apFilters|button "": 24 x|(select#apProgramFilter|input#apAdv\w+) .* x 42$'
    r"|text on text: (button\.ux-tab|span\.ux-tab-count) .* / (span#apInsights|b \"\d+\")"
    r"|(1100|320) px, wide fonts: cut short in input#apAdvisorPicker"
)

ADVISORS = {
    "items": [
        {
            "advisor_id": ADVISOR,
            "full_name": ADVISOR_NAME,
            "department": "CS,AI2,CYP2",
            "student_count": 57,
        },
        {"advisor_id": "9002", "full_name": LONG, "department": "IS", "student_count": 3},
    ]
}


@override_settings(
    ACCESS_ROLES_ENABLED=True, TIMETABLE_FEEDBACK_ENABLED=True, STUDENT_ADVISOR_V2_ENABLED=True
)
class TheStudentsOfAnAdvisorTests(_Browsers):
    def setUp(self) -> None:
        self.contexts, self.trouble = [], []
        self.addCleanup(self._close)
        with live_server_paused(self.server_thread):
            college()
            self.people = {
                "advisor": person("omar", role("advisor"), advisor_id=ADVISOR),
                "vice": person("vice", role("vice_dean", whole())),
            }

    def _open(self, who: str = "advisor", language: str = "en", *, roster=None, **more):
        """Their students, drawn from ``roster``; "waiting" and "broken" are answers as well."""
        page = self._page(self.people[who], language, **{"viewport": DESK, **more})
        answer = a_roster(language) if roster is None else roster

        def students(route) -> None:
            if answer != "waiting":
                route.fulfill(json={"error": "busy"} if answer == "broken" else answer)

        page.route("**/report/students-by-advisor/**", students)
        page.route("**/report/advisors/", lambda route: route.fulfill(json=ADVISORS))
        self._go(page, PAGE if who == "advisor" else f"{PAGE}?advisor_id={ADVISOR}")
        page.add_style_tag(content=STILL)
        if answer == "broken":
            expect(page.locator("#apTable .empty-hint")).to_have_text("busy")
        elif answer != "waiting":
            expect(page.locator("#apFilters .ux-tab-count").first).not_to_be_empty()
        return page

    def _row(self, page, n: int):
        return page.locator(f'#apTable tr[data-sid="{FIRST + n}"]')

    # ── Nothing is cut, and everything can be hit and read ──────────────────

    def _states(self, language: str):
        """Every state of the page: what it is called, who sees it, its roster, what is done."""

        def tick(page) -> None:
            for n in (0, 2, 4):
                self._row(page, n).locator(".tick").click()

        def search(page) -> None:
            page.locator("#apSearch").fill("zzz")
            expect(page.locator("#apTable .empty-title")).to_be_visible()

        more = a_roster(language, count=57) | {"count": 1612}
        yield "their own students", "advisor", None, None
        yield "somebody else's", "vice", None, None
        yield "more of them than are sent, and some ticked", "vice", more, tick
        yield "one with a warning", "advisor", None, lambda page: self._row(page, 2).click()
        yield "nobody matches", "vice", None, search
        yield "nobody is assigned", "vice", a_roster(language, 0), None
        yield "on its way", "advisor", "waiting", None
        yield "it cannot be read", "advisor", "broken", None

    def _fits(self, language: str) -> None:
        wrong: list[str] = []
        for name, who, roster, act in self._states(language):
            page = self._open(who, language, roster=roster)
            if act:
                act(page)
            for fonts in ("", WIDE_FONTS):
                page.evaluate(fonts)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{name}, {width} px, {'wide' if fonts else 'own'} fonts"
                    # A tick far down the list has scrolled it.
                    page.evaluate(
                        "document.querySelector('#apTable').parentElement.scrollTop = 0; scrollTo(0, 0)"
                    )
                    seen = page.evaluate(LAYOUT)
                    self.assertGreater(seen["lines"], 3, where)
                    wrong += [f"{where}: {one}" for one in seen["problems"]]
                    if width > 400 and page.evaluate(LINES, "h1") != 1:
                        wrong.append(f"{where}: the name of the page is broken over lines")
                    if not page.evaluate(PARTED):
                        wrong.append(f"{where}: the tabs reach under the words at their end")
                    if width < 400:
                        small = page.evaluate(SMALL_TARGETS)
                        wrong += [f"{where}: too small: {one}" for one in small]
            self._close()
        self.assertEqual(self.trouble, [])
        wrong = [one for one in wrong if not MEANT.search(one)]
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_in_english_nothing_is_cut_at_any_width(self) -> None:
        self._fits("en")

    def test_in_arabic_nothing_is_cut_at_any_width(self) -> None:
        self._fits("ar")

    def test_over_the_list_the_open_student_is_cut_nowhere_either(self) -> None:
        wrong: list[str] = []
        for language in ("en", "ar"):
            for n in (0, 2):
                page = self._open(language=language, viewport={"width": 820, "height": 900})
                self._row(page, n).locator(".ap-name").click()
                expect(page.locator("#apSheet #apWho")).to_be_visible()
                for fonts in ("", WIDE_FONTS):
                    page.evaluate(fonts)
                    for width in (820, 390, 360, 320):
                        page.set_viewport_size({"width": width, "height": 800})
                        page.wait_for_function(SETTLED, arg=width)
                        where = f"{language}, {n}, {width} px, {'wide' if fonts else 'own'} fonts"
                        seen = page.evaluate(LAYOUT, "#apSheet")
                        self.assertGreater(seen["lines"], 15, where)
                        wrong += [f"{where}: {one}" for one in seen["problems"]]
                        if width < 400:
                            small = page.evaluate(SMALL_TARGETS, "#apSheet")
                            wrong += [f"{where}: too small: {one}" for one in small]
                # Its menu opens under its button and inside the window, also when the sheet has
                # been scrolled.
                for width in (700, 390, 320):
                    page.set_viewport_size({"width": width, "height": 420})
                    page.wait_for_function(SETTLED, arg=width)
                    page.locator("#apSheet").evaluate("sheet => { sheet.scrollTop = 50; }")
                    page.locator("#apMore").click()
                    button, menu = (
                        page.locator(it).bounding_box() for it in ("#apMore", "#apMoreMenu")
                    )
                    under = menu["y"] - button["y"] - button["height"]
                    inside = menu["x"] >= 0 and menu["x"] + menu["width"] <= width
                    if not inside or not 0 <= under <= 60:
                        wrong.append(f"{language}, {n}, {width} px: the menu {menu} of {button}")
                    page.locator("#apMore").click()
                    expect(page.locator("#apMoreMenu")).to_be_hidden()
                self._close()
        self.assertEqual(self.trouble, [])
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for name, who, roster, act in self._states("en"):
                page = self._open(who, roster=roster, theme=theme)
                if act:
                    act(page)
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 8, name)
                self.assertEqual(seen["weak"], [], f"{theme}, {name}")
                self._close()
            page = self._open(theme=theme, viewport=PHONE)
            self._row(page, 0).locator(".ap-name").click()
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 40)
            self.assertEqual(seen["weak"], [], f"{theme}, over the list")
            self._close()

    # ── The open student ────────────────────────────────────────────────────

    def test_the_first_student_is_open_with_everything_about_them(self) -> None:
        page = self._open()
        side, row = page.locator("#apSide"), page.locator("#apTable tbody tr").first
        expect(row).to_have_class("selected")
        expect(row).to_have_attribute("aria-current", "true")
        expect(side.get_by_role("heading", level=2)).to_have_text(LONG.title())
        expect(side.locator(".line-of > *")).to_have_text([str(FIRST), "CS", "Female", "Low GPA"])
        facts = side.locator(".ap-facts > div:visible")
        said = [re.sub(r"\s+", " ", text) for text in facts.all_text_contents()]
        self.assertEqual(
            said,
            [
                "WaitingTimetable feedback, 41 daysTimetable change, 11 daysQuestion, Today",
                "GPA1.02",
                "StandingGraduation expected",
                "Earned hours131",
                "Registered hours, all terms152",
                "Registration number448100777",
            ],
        )
        waits = side.locator("#apFactWaiting a")
        self.assertEqual(
            [link.get_attribute("href") for link in waits.all()], [w["url"] for w in WAITS]
        )
        expect(side.locator("#apRisk")).to_have_text("47.6")
        risks = side.locator("#apRiskRows .row-end").all_text_contents()
        self.assertEqual(
            risks, ["4.9", "3.0", "9.25", "8.25", "7.25", "6.25", "5.25", "4.25", "3.25"]
        )
        expect(side.locator("#apNoMissing")).to_be_hidden()
        expect(side.locator("#apTermHours")).to_have_text("21 hours")
        term = side.locator("#apTermRows li")
        self.assertEqual(term.locator(".row-code").all_text_contents(), list(CODES))
        expect(term.first.locator(".row-name")).to_have_text(COURSE["course_name"])
        # What can be done for them.
        doors = {
            "Open student": f"/?student_id={FIRST}#student",
            "Plan next term": f"/planner/?student={FIRST}",
        }
        for words, address in doors.items():
            expect(side.get_by_role("link", name=words)).to_have_attribute("href", address)
        side.get_by_role("button", name="More").click()
        menu = side.get_by_role("menu")
        expect(menu.get_by_role("menuitem")).to_have_text(
            ["Graduation plan", "Copy ID", "Copy missing courses"]
        )
        expect(menu.get_by_role("menuitem", name="Graduation plan")).to_have_attribute(
            "href", f"{PAGE}students/{FIRST}/graduation/"
        )
        for words, copied in (
            ("Copy missing courses", "CS340(9.25), MATH204(8.25), STAT301(7.25)"),
            ("Copy ID", str(FIRST)),
        ):
            menu.get_by_role("menuitem", name=words, exact=True).click()
            expect(page.locator(".ux-toast").first).to_be_visible()
            read = page.evaluate("navigator.clipboard.readText()")
            self.assertTrue(read.startswith(copied), read)
            side.get_by_role("button", name="More").click()
        self.assertEqual(self.trouble, [])

    def test_the_keys_go_through_the_list(self) -> None:
        page = self._open()
        who, rows = page.locator("#apSide #apWhoId"), page.locator("#apTable tbody tr")
        ids = [row.get_attribute("data-sid") for row in rows.all()]
        self.assertEqual(len(ids), 50)
        expect(who).to_have_text(ids[0])
        for key, at in (("j", 1), ("ArrowDown", 2), ("k", 1), ("ArrowUp", 0), ("k", 49), ("j", 0)):
            page.keyboard.press(key)
            expect(who).to_have_text(ids[at])
            expect(rows.nth(at)).to_be_focused()
            expect(page.locator("#apTable tr.selected")).to_have_count(1)
        page.keyboard.press("/")
        expect(page.locator("#apSearch")).to_be_focused()
        # There they are letters.
        page.keyboard.type("jk")
        expect(page.locator("#apSearch")).to_have_value("jk")
        expect(page.locator("#apTable .empty-title")).to_be_visible()
        expect(page.locator("#apSide")).to_be_hidden()

    def test_the_panel_stays_closed_once_it_is_closed(self) -> None:
        page = self._open()
        side = page.locator("#apSide")
        for shut in (
            lambda: side.get_by_role("button", name="Close").click(),
            lambda: page.keyboard.press("Escape"),
        ):
            expect(side).to_be_visible()
            shut()
            expect(side).to_be_hidden()
            expect(page.locator("#apTable tbody tr").first).to_be_focused()
            page.reload()
            expect(page.locator("#apTable tbody tr").first).to_be_visible()
            expect(side).to_be_hidden()
            # A student who is pressed brings it back, also for the next time.
            self._row(page, 2).locator(".ap-name").click()
            expect(side.locator("#apWhoId")).to_have_text(str(FIRST + 2))
            page.reload()
        # Whoever is open stays open while the list still has them.
        expect(side.locator("#apWhoId")).to_have_text(str(FIRST))
        self._row(page, 2).locator(".ap-name").click()
        page.locator('#apFilters [data-focus="missing"]').click()
        expect(side.locator("#apWhoId")).to_have_text(str(FIRST + 2))
        page.locator('#apFilters [data-focus="zerohours"]').click()
        expect(side.locator("#apWhoId")).to_have_text(str(FIRST + 2))
        page.locator('#apFilters [data-focus="highrisk"]').click()
        expect(side.locator("#apWhoId")).to_have_text(str(FIRST))

    def test_where_there_is_no_room_beside_the_list_a_student_opens_over_it(self) -> None:
        for viewport in (PHONE, {"width": 1024, "height": 700}):
            page = self._open(viewport=viewport)
            sheet = page.get_by_role("dialog", name=LONG.title())
            expect(sheet).to_be_hidden()
            row = self._row(page, 0)
            row.locator(".ap-name").click()
            expect(sheet.locator("#apWhoId")).to_have_text(str(FIRST))
            expect(sheet.get_by_role("link", name="Open student")).to_be_focused()
            # The keys lead on to the next one in it, and what closes it leads back to their row.
            page.keyboard.press("j")
            second = page.locator("#apTable tbody tr").nth(1)
            expect(page.locator("#apSheet #apWhoId")).to_have_text(second.get_attribute("data-sid"))
            page.keyboard.press("Escape")
            expect(page.locator("#apSheet")).to_be_hidden()
            expect(page.locator("#apTable tr.selected")).to_have_count(0)
            # The next one is opened, and there is room now: they stand beside the list.
            second.locator(".ap-name").click()
            expect(page.locator("#apSheet #apWho")).to_be_visible()
            page.set_viewport_size(DESK)
            expect(page.locator("#apSide #apWhoId")).to_have_text(second.get_attribute("data-sid"))
            expect(page.locator("#apSheet")).to_be_hidden()
            self.assertEqual(self.trouble, [])
            self._close()

    # ── The foot, and what leaves the page ──────────────────────────────────

    def test_ticks_are_kept_from_page_to_page_and_leave_as_numbers_or_a_file(self) -> None:
        page = self._open()
        rows, head = page.locator("#apTable tbody tr"), page.locator("#apCheckAll")
        picked, pages = page.locator("#apBatchBar"), page.locator("#apPages")
        expect(picked).to_be_hidden()
        expect(pages).to_have_text(re.compile("1–50 of 57"))
        chosen = [rows.nth(n).get_attribute("data-sid") for n in (0, 3)]
        for n in (0, 3):
            rows.nth(n).locator(".tick").click()
        expect(picked).to_contain_text("2 selected")
        self.assertTrue(head.evaluate("box => box.indeterminate"))
        pages.get_by_role("button", name="Next page").click()
        expect(rows).to_have_count(7)
        self.assertFalse(head.evaluate("box => box.indeterminate"))
        page.locator("#apTable thead .tick").click()
        expect(picked).to_contain_text("9 selected")
        chosen += [row.get_attribute("data-sid") for row in rows.all()]
        pages.get_by_role("button", name="1", exact=True).click()
        expect(rows.nth(0).locator(".ap-check")).to_be_checked()
        expect(rows.nth(1).locator(".ap-check")).not_to_be_checked()
        picked.get_by_role("button", name="Copy IDs").click()
        expect(page.locator(".ux-toast").first).to_be_visible()
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), ",".join(chosen))
        with page.expect_download() as file:
            picked.get_by_role("button", name="CSV").click()
        lines = Path(file.value.path()).read_text("utf-8-sig").splitlines()
        self.assertEqual(
            lines[0],
            "student_id,name,program,section,gpa,risk_score,needs_attention,has_hp_missing,term_hours",
        )
        self.assertEqual({line.split(",")[0] for line in lines[1:]}, set(chosen))
        self.assertIn(f'{FIRST},"{LONG}",CS,F,1.02,47.65,1,1,21', lines)
        picked.get_by_role("button", name="Clear").click()
        expect(picked).to_be_hidden()
        expect(page.locator(".ap-check:checked")).to_have_count(0)
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_one_sign_copies_the_numbers(self) -> None:
        for language, all_of_them, high in (
            ("en", "Copy IDs", "Copy high-risk IDs"),
            ("ar", "نسخ الأرقام", "نسخ أرقام ذوي الخطورة العالية"),
        ):
            page = self._open(language=language, viewport=PHONE)
            sign = page.locator("#apCopy button:visible")
            expect(sign).to_have_count(1)
            for words, count in ((high, 1), (all_of_them, 57)):
                sign.first.click()
                menu = page.locator("#apCopyMenu")
                expect(menu.get_by_role("menuitem")).to_have_text([all_of_them, high])
                box = menu.bounding_box()
                self.assertGreaterEqual(box["x"], 0)
                self.assertLessEqual(box["x"] + box["width"], PHONE["width"])
                menu.get_by_role("menuitem", name=words, exact=True).click()
                expect(page.locator(".ux-toast").first).to_be_visible()
                read = page.evaluate("navigator.clipboard.readText()")
                self.assertEqual(len(read.split(",")), count)
            self._close()
        # With nobody at high risk there is one thing to copy, and the sign copies it.
        calm = a_roster()
        calm["items"] = [{**item, "risk_score": 2} for item in calm["items"]]
        page = self._open(roster=calm, viewport=PHONE)
        page.locator("#apCopy button:visible").click()
        expect(page.locator(".ux-toast").first).to_be_visible()
        expect(page.locator("#apCopyMenu")).to_be_hidden()
        self.assertEqual(len(page.evaluate("navigator.clipboard.readText()").split(",")), 57)

    # ── What the server says ────────────────────────────────────────────────

    def test_what_students_wait_for_as_the_server_says_it(self) -> None:
        with live_server_paused(self.server_thread):
            in_plan("CS323", "ALGORITHMS")
            section("CS323", "M1")
            for n in (1, 2, 3):
                student(NO + n, advisor=ADVISOR, name=f"SALEM BIN OMAR NUMBER {n}")
            case = send(NO + 2, add("CS323", "M1", **ALGORITHMS), days=30)
            send(NO + 3, add("CS323", "M1", **ALGORITHMS))
        page = self._page(self.people["advisor"], viewport=DESK)
        self._go(page, PAGE)
        waiting = page.locator("#apTable tbody .ap-wait")
        expect(waiting).to_have_count(3)
        page.locator('#apTable th[data-sort-key="waiting"]').click()
        page.locator('#apTable th[data-sort-key="waiting"]').click()
        # Who waits longest is first, and who waits for nothing last.
        expect(waiting).to_have_text(["30 days", "Today", "–"])
        page.locator("#apTable tbody tr").first.locator(".ap-name").click()
        side = page.locator("#apSide")
        expect(side.locator("#apWho")).to_have_text("Salem Bin Omar Number 2")
        link = side.locator("#apFactWaiting a")
        expect(link).to_have_text("Timetable change")
        with page.expect_popup() as opened:
            link.click()
        opened.value.wait_for_url(f"**/ops/timetable-requests/{case.reference}/")
        self.assertEqual(self.trouble, [])

    def test_with_all_three_switched_off_nobody_is_said_to_wait(self) -> None:
        off = dict.fromkeys(
            ("TIMETABLE_REQUESTS_ENABLED", "TIMETABLE_FEEDBACK_ENABLED"), False
        )  # the assistant's questions are off with their own switch
        with override_settings(STUDENT_ADVISOR_V2_ENABLED=False, **off):
            page = self._open(roster=a_roster(count=3))
            expect(page.locator("#apTable th")).to_have_count(9)
            expect(page.locator("#apTable tbody tr").first.locator("td")).to_have_count(9)
            self.assertNotIn("Waiting", page.locator("#apTable").inner_text())
