"""Suggested swaps on the planner board: which registered section could change so that a course the
option leaves out fits, and what "Use this swap" does.

The suggestions are the server's (core/services/planner_swaps.py; tests/test_planner_swaps.py).
Here is what the page makes of them, answered by the board fakes (tests/planner_board_support.py).
The real build, the swap and the build after it: tests/test_planner_board_end_to_end_browser.py.
"""

from __future__ import annotations

import copy
import re

from tests.planner_board_support import (
    B1,
    B3,
    BASELINE,
    C1,
    EXPECTED_BUILD_BODY,
    OTHER_ID,
    OVERFLOWS,
    READY,
    SECTIONS_CATALOG,
    BuildFake,
    PlannerBoardCase,
    _mapping,
    _option,
    _section,
    build_reply,
    expect,
)

WEEK = {
    "days_on_campus": 4,
    "idle_minutes": 300,
    "earliest_start": "08:00",
    "latest_end": "15:00",
}


# ── A suggestion as the server writes it ──────────────────────────────────────────────────────
def place(code, section, tsid, days, start, end, same=()):
    return {
        "course_code": code,
        "section": section,
        "term_section_id": tsid,
        "meetings": [
            {"day": day, "start_time": start, "end_time": end, "online": False} for day in days
        ],
        "same_times": [{"section": label, "term_section_id": n} for label, n in same],
    }


def change(old, old_tsid, *new, **same):
    return {**place(*new, **same), "from_section": old, "from_term_section_id": old_tsid}


def way(places, changes, *, moved=(), days=0, waiting=0, also=(), instead_of=()):
    """``instead_of``: any one of these goes for it, "CS351", or "CS351+STAT305" together."""
    after = {
        **WEEK,
        "days_on_campus": WEEK["days_on_campus"] + days,
        "idle_minutes": WEEK["idle_minutes"] + waiting,
    }
    # Each of several courses leaves another week, and the server says none.
    one_week = len(instead_of) < 2
    return {
        "places": list(places),
        "changes": list(changes),
        "moved": list(moved),
        "now": WEEK if one_week else None,
        "after": after if one_week else None,
        "also": list(also),
        "instead_of": [codes.split("+") for codes in instead_of],
    }


def suggestion(*codes, ways=(), complete=True):
    return {"course_codes": list(codes), "complete": complete, "ways": list(ways)}


AI342 = place("AI342", "M1", 15, ["SUN"], "13:00", "14:15")
AI331 = place("AI331", "M1", 11, ["SUN", "TUE"], "10:00", "11:15")
CS301_M3 = change("M1", 1, "CS301", "M3", 31, ["MON", "WED"], "08:00", "09:15")
CS322_M5 = change("M2", 2, "CS322", "M5", 32, ["THU"], "08:00", "10:30")


def cs301_to(label, tsid, same=()):
    return change("M1", 1, "CS301", label, tsid, ["THU"], "08:00", "10:30", same=same)


ONE = suggestion("AI342", ways=[way([AI342], [CS301_M3], days=-1, waiting=-45)])


def option(name, *swaps, unscheduled=("AI342",)):
    """An option that places AI331 only, with the server's suggestions for what it leaves out."""
    left = [{"course_code": code, "reason_code": "ALL_SECTIONS_CLASH"} for code in unscheduled]
    placed = _mapping("AI331", "M1", 11, ["SUN", "TUE"], "11:30", "12:45")
    return {**_option(name, [placed], unscheduled=left), "swap_suggestions": list(swaps)}


def no_option(*swaps):
    """A build that found nothing: the suggestions are the build's own."""
    return {**build_reply([]), "swap_suggestions": list(swaps)}


# The option after the swap: CS301 in its new section and AI342 with the rest.
SWAPPED = _option(
    "A1",
    [
        _mapping("CS301", "M3", 31, ["MON", "WED"], "08:00", "09:15"),
        _mapping("CS322", "M2", 2, ["SUN", "TUE"], "10:00", "11:15"),
        _mapping("CS330", "M3", 3, ["MON", "WED"], "12:45", "14:00"),
        _mapping("AI331", "M1", 11, ["SUN", "TUE"], "11:30", "12:45"),
        _mapping("AI342", "M1", 15, ["SUN"], "13:00", "14:15"),
    ],
)
CATALOG = {
    **SECTIONS_CATALOG,
    "sections": [
        *SECTIONS_CATALOG["sections"],
        _section(31, "CS301", "M3", ["MON", "WED"], "08:00", "09:15", 10, 40),
    ],
}

# What is said of a swap, in both languages: the suggestion, its line, what comes with it.
WORDS = [
    (
        ONE,
        "AI342 fits if CS301 moves from M1 to M3 (Mon, Wed 08:00–09:15).",
        "AI342 in M1 (Sun 13:00–14:15) · 1 day less on campus · 45 min less waiting in the week",
        "يمكن إدراج AI342 إذا انتقل CS301 من M1 إلى M3 (الاثنين، الأربعاء 08:00–09:15).",
        "AI342 في M1 (الأحد 13:00–14:15) · أيام الحضور أقل بيوم واحد · انتظار أقل في الأسبوع بـ45 د",
    ),
    (  # two sections change; more days and longer waiting are said too
        suggestion("AI342", ways=[way([AI342], [CS301_M3, CS322_M5], days=2, waiting=90)]),
        "AI342 fits if CS301 moves from M1 to M3 (Mon, Wed 08:00–09:15)"
        " and CS322 from M2 to M5 (Thu 08:00–10:30).",
        "AI342 in M1 (Sun 13:00–14:15) · 2 days more on campus"
        " · 1 h 30 min more waiting in the week",
        "يمكن إدراج AI342 إذا انتقل CS301 من M1 إلى M3 (الاثنين، الأربعاء 08:00–09:15)"
        " وCS322 من M2 إلى M5 (الخميس 08:00–10:30).",
        "AI342 في M1 (الأحد 13:00–14:15) · أيام الحضور أكثر بيومين"
        " · انتظار أطول في الأسبوع بـ1 س 30 د",
    ),
    (  # sections at the same times; a difference nobody notices is not said
        suggestion("AI342", ways=[way([AI342], [cs301_to("M3", 31, [("M7", 37)])], waiting=-29)]),
        "AI342 fits if CS301 moves from M1 to M3 or M7 (Thu 08:00–10:30).",
        "AI342 in M1 (Sun 13:00–14:15)",
        "يمكن إدراج AI342 إذا انتقل CS301 من M1 إلى M3 أو M7 (الخميس 08:00–10:30).",
        "AI342 في M1 (الأحد 13:00–14:15)",
    ),
    (
        suggestion(
            "AI342",
            ways=[way([AI342], [cs301_to("M3", 31, [("M7", 37), ("M9", 39)])], waiting=30)],
        ),
        "AI342 fits if CS301 moves from M1 to M3, M7 or M9 (Thu 08:00–10:30).",
        "AI342 in M1 (Sun 13:00–14:15) · 30 min more waiting in the week",
        "يمكن إدراج AI342 إذا انتقل CS301 من M1 إلى M3 أو M7 أو M9 (الخميس 08:00–10:30).",
        "AI342 في M1 (الأحد 13:00–14:15) · انتظار أطول في الأسبوع بـ30 د",
    ),
    (  # more than two of them are counted; a planned course goes elsewhere; another one fits too
        suggestion(
            "AI342",
            ways=[
                way(
                    [AI342],
                    [cs301_to("M3", 31, [("M7", 37), ("M9", 39), ("M11", 41)])],
                    moved=[change("M1", 11, "AI331", "M2", 12, ["MON", "WED"], "10:00", "11:15")],
                    also=["CS351"],
                )
            ],
        ),
        "AI342 fits if CS301 moves from M1 to M3 or 3 others at the same times (Thu 08:00–10:30).",
        "AI342 in M1 (Sun 13:00–14:15) · AI331 goes to M2 (Mon, Wed 10:00–11:15) · CS351 fits too",
        "يمكن إدراج AI342 إذا انتقل CS301 من M1 إلى M3 أو 3 شعب أخرى في المواعيد نفسها"
        " (الخميس 08:00–10:30).",
        "AI342 في M1 (الأحد 13:00–14:15) · ينتقل AI331 إلى M2 (الاثنين، الأربعاء 10:00–11:15)"
        " · يمكن إدراج CS351 أيضًا",
    ),
    (  # required courses go in together; a CODE::NAME course is shown by its code
        suggestion(
            "AI331",
            "CS111::PROGRAMMING",
            ways=[
                way(
                    [AI331, place("CS111::PROGRAMMING", "M4", 54, ["THU"], "12:00", "13:15")],
                    [CS301_M3],
                    also=["CS351", "STAT305"],
                )
            ],
        ),
        "AI331 and CS111 fit together if CS301 moves from M1 to M3 (Mon, Wed 08:00–09:15).",
        "AI331 in M1 (Sun, Tue 10:00–11:15) · CS111 in M4 (Thu 12:00–13:15)"
        " · CS351 and STAT305 fit too",
        "يمكن إدراج AI331 وCS111 معًا إذا انتقل CS301 من M1 إلى M3 (الاثنين، الأربعاء 08:00–09:15).",
        "AI331 في M1 (الأحد، الثلاثاء 10:00–11:15) · CS111 في M4 (الخميس 12:00–13:15)"
        " · يمكن إدراج CS351 وSTAT305 أيضًا",
    ),
    (  # another course of the option goes for it
        suggestion("AI342", ways=[way([AI342], [CS301_M3], days=-1, instead_of=["AI331"])]),
        "AI342 fits instead of AI331 if CS301 moves from M1 to M3 (Mon, Wed 08:00–09:15).",
        "AI342 in M1 (Sun 13:00–14:15) · 1 day less on campus",
        "يمكن إدراج AI342 بدلًا من AI331 إذا انتقل CS301 من M1 إلى M3 (الاثنين، الأربعاء 08:00–09:15).",
        "AI342 في M1 (الأحد 13:00–14:15) · أيام الحضور أقل بيوم واحد",
    ),
    (  # any one of several, each with a week of its own
        suggestion(
            "AI342",
            ways=[
                way([AI342], [CS301_M3], instead_of=["AI331", "CS351", "CS111::PROGRAMMING"]),
            ],
        ),
        "AI342 fits instead of AI331, CS351 or CS111 if CS301 moves from M1 to M3"
        " (Mon, Wed 08:00–09:15).",
        "AI342 in M1 (Sun 13:00–14:15)",
        "يمكن إدراج AI342 بدلًا من AI331 أو CS351 أو CS111 إذا انتقل CS301 من M1 إلى M3"
        " (الاثنين، الأربعاء 08:00–09:15).",
        "AI342 في M1 (الأحد 13:00–14:15)",
    ),
    (  # and in a section of its own beside each of them, so nothing more is said
        suggestion("AI342", ways=[way([], [CS301_M3], instead_of=["AI331", "CS351"])]),
        "AI342 fits instead of AI331 or CS351 if CS301 moves from M1 to M3 (Mon, Wed 08:00–09:15).",
        None,
        "يمكن إدراج AI342 بدلًا من AI331 أو CS351 إذا انتقل CS301 من M1 إلى M3"
        " (الاثنين، الأربعاء 08:00–09:15).",
        None,
    ),
    (  # several at once
        suggestion("AI342", ways=[way([AI342], [CS301_M3], instead_of=["AI331+CS351"])]),
        "AI342 fits instead of AI331 and CS351 if CS301 moves from M1 to M3"
        " (Mon, Wed 08:00–09:15).",
        "AI342 in M1 (Sun 13:00–14:15)",
        "يمكن إدراج AI342 بدلًا من AI331 وCS351 إذا انتقل CS301 من M1 إلى M3"
        " (الاثنين، الأربعاء 08:00–09:15).",
        "AI342 في M1 (الأحد 13:00–14:15)",
    ),
]

TITLE = {"en": "Swaps that make room", "ar": "تبديلات تفسح المجال"}
SEATS = {
    "en": "Check the seats in the portal first: a swap holds none.",
    "ar": "تحقق من المقاعد في البوابة أولًا: التبديل لا يحجز مقعدًا.",
}


class PlannerBoardSwapsTests(PlannerBoardCase):
    # ── helpers ──────────────────────────────────────────────────────────────
    def _swaps(self, *replies, fake=None, **kwargs):
        """The board after a build. The replies answer one build each, the last one all later ones."""
        fake = fake or BuildFake()
        fake.catalog_payload = CATALOG
        answers = list(replies)
        fake.build_answer = lambda body: (200, answers.pop(0) if len(answers) > 1 else answers[0])
        page, fake = self._built(fake, **kwargs)
        return page, fake

    def _texts(self, page, selector: str) -> list[str]:
        found = page.locator(f"#plbSwaps {selector}").all_text_contents()
        return [re.sub(r"\s+", " ", text).strip() for text in found]

    def _lines(self, page) -> list[str]:
        return self._texts(page, ".plb-sw-l")

    @staticmethod
    def _after(page) -> str:
        """What the block stands under."""
        return page.evaluate("document.getElementById('plbSwaps').previousElementSibling.id")

    @staticmethod
    def _plan(page) -> dict[str, tuple[bool, str]]:
        """The plan: each course, whether it is Required and what its section button says."""
        rows = page.eval_on_selector_all(
            "#plbPlanList .plb-prow",
            """rows => rows.map(r => [r.dataset.code,
                 r.querySelector('.plb-req').getAttribute('aria-pressed') === 'true',
                 r.querySelector('.plb-secbtn').textContent.replace(/\\s+/g, ' ').trim()])""",
        )
        return {code: (required, section) for code, required, section in rows}

    @staticmethod
    def _use(page, n: int = 0) -> None:
        page.locator("#plbSwaps .plb-sw-way button").nth(n).click()

    # ── what is said ─────────────────────────────────────────────────────────
    def test_a_swap_is_said_in_both_languages(self) -> None:
        for language in ("en", "ar"):
            with self.subTest(language=language):
                reply = build_reply([option("B1", *(said for said, *_ in WORDS))])
                page, _fake = self._swaps(reply, language=language)
                expect(page.get_by_role("region", name=TITLE[language])).to_be_visible()
                line, facts = (1, 2) if language == "en" else (3, 4)
                self.assertEqual(self._lines(page), [row[line] for row in WORDS])
                said = [row[facts] for row in WORDS if row[facts]]
                self.assertEqual(self._texts(page, ".plb-sw-x"), said)
                self.assertEqual(self._text(page, "#plbSwapsSeats"), SEATS[language])
                self.assertEqual(self._text(page, "#plbSwapsNone"), "")
                page.context.close()

    def test_the_other_ways_wait_behind_a_line_and_so_do_the_courses_after_the_third(self) -> None:
        ways = [way([AI342], [cs301_to(f"M{n}", 30 + n)]) for n in (3, 5, 7)]
        codes = ("AI342", "CS351", "STAT305", "GSE1", "FE1")
        swaps = [suggestion(code, ways=ways if code == "AI342" else ways[:1]) for code in codes]
        for language, others, more, alone in (
            (
                "en",
                "2 other ways",
                "Swaps for 2 more courses",
                "CS301 moves from M1 to M5 (Thu 08:00–10:30).",
            ),
            (
                "ar",
                "طريقتان أخريان",
                "تبديلات لمقررين آخرين",
                "ينتقل CS301 من M1 إلى M5 (الخميس 08:00–10:30).",
            ),
        ):
            with self.subTest(language=language):
                page, _fake = self._swaps(build_reply([option("B1", *swaps)]), language=language)
                self.assertEqual(self._texts(page, "summary"), [others, more])
                shown = page.locator("#plbSwaps .plb-sw-l:visible")
                expect(shown).to_have_count(3)
                page.locator("#plbSwaps summary").nth(0).click()
                expect(shown).to_have_count(5)
                self.assertEqual(self._lines(page)[1], alone)
                page.locator("#plbSwaps summary").nth(1).click()
                expect(shown).to_have_count(7)
                page.context.close()

    def test_a_way_that_costs_a_course_says_so_among_the_other_ways_too(self) -> None:
        ways = [
            way([AI342], [cs301_to(f"M{n}", 30 + n)], instead_of=[code])
            for n, code in ((3, "AI331"), (5, "CS351"))
        ]
        for language, second in (
            ("en", "AI342 fits instead of CS351 if CS301 moves from M1 to M5 (Thu 08:00–10:30)."),
            (
                "ar",
                "يمكن إدراج AI342 بدلًا من CS351 إذا انتقل CS301 من M1 إلى M5 (الخميس 08:00–10:30).",
            ),
        ):
            with self.subTest(language=language):
                reply = build_reply([option("B1", suggestion("AI342", ways=ways))])
                page, _fake = self._swaps(reply, language=language)
                self.assertEqual(self._lines(page)[1], second)
                page.context.close()

    def test_that_no_change_helps_is_said_only_after_everything_was_looked_at(self) -> None:
        none = suggestion("CS351")
        stopped = suggestion("STAT305", complete=False)
        for language, one, two in (
            (
                "en",
                "No change of one or two sections makes room for CS351.",
                "No change of one or two sections makes room for CS351 or GSE1.",
            ),
            (
                "ar",
                "لا يكفي تغيير شعبة أو شعبتين لإدراج CS351.",
                "لا يكفي تغيير شعبة أو شعبتين لإدراج CS351 أو GSE1.",
            ),
        ):
            with self.subTest(language=language):
                page, _fake = self._swaps(
                    build_reply(
                        [
                            option("B1", none, stopped),
                            {**B3, "swap_suggestions": [none, ONE, suggestion("GSE1")]},
                            {**C1, "swap_suggestions": [stopped]},
                        ]
                    ),
                    language=language,
                )
                page.click("#plbTabs [data-opt='B1']")
                expect(page.locator("#plbSwapsNone")).to_be_visible()
                self.assertEqual(self._text(page, "#plbSwapsNone"), one)
                self.assertEqual(self._lines(page), [])
                # The seats are the business of who changes a section: nobody does here.
                expect(page.locator("#plbSwapsSeats")).to_be_hidden()
                page.click("#plbTabs [data-opt='B3']")
                self.assertEqual(self._text(page, "#plbSwapsNone"), two)
                self.assertEqual(len(self._lines(page)), 1)
                # A search that stopped has not found that nothing helps: nothing is said.
                page.click("#plbTabs [data-opt='C1']")
                expect(page.locator("#plbSwaps")).to_be_hidden()
                page.context.close()

    # ── which ones, and where ────────────────────────────────────────────────
    def test_every_option_has_its_own_and_the_week_stays_where_it_is(self) -> None:
        other = suggestion("AI342", ways=[way([AI342], [cs301_to("M9", 39)])])
        fewer = _option("C1", [], unscheduled=[{"course_code": "AI331"}, {"course_code": "AI342"}])
        # The reply's own list is that of its best option (the server's way), and no tab's.
        reply = build_reply([option("B1", ONE), option("B2", other), fewer])
        page, _fake = self._swaps({**reply, "swap_suggestions": [ONE]})
        # B2 is B1 again (the same sections): the page shows it once, as B1.
        # The week in its own part of the page. Above that, a row of the plan is higher where "not
        # scheduled in this option" needs a second line, which it does in a wide font.
        week = """['plbWeek', 'plbZoneOptions'].map(id =>
                   document.getElementById(id).getBoundingClientRect().top).reduce((a, b) => a - b)"""
        page.click("#plbTabs [data-opt='B1']")
        self.assertIn("M3", self._lines(page)[0])
        self.assertEqual(self._after(page), "plbSecs")  # beside the week, under its sections
        top = page.evaluate(week)
        # The registered week is no option, and this option has nothing to say.
        for tab in (page.locator("#plbTabRegistered"), page.locator("#plbTabs [data-opt='C1']")):
            tab.click()
            expect(page.locator("#plbSwaps")).to_be_hidden()
            self.assertEqual(page.evaluate(week), top)
        page.click("#plbTabs [data-opt='B1']")
        expect(page.locator("#plbSwaps")).to_be_visible()

    def test_with_no_option_at_all_they_answer_the_line_that_says_so(self) -> None:
        page, _fake = self._swaps(no_option(ONE), build_reply([option("B1", ONE)]), no_option())
        expect(page.locator("#plbBuildNote")).to_contain_text("No option could be built")
        self.assertEqual(self._lines(page), [WORDS[0][1]])
        self.assertEqual(self._after(page), "plbBuildNote")
        page.click("#plbBuild")  # this one has an option
        expect(page.locator("#plbTabs [data-opt='B1']")).to_be_visible()
        self.assertEqual(self._after(page), "plbSecs")
        page.click("#plbBuild")  # and this one neither an option nor a swap
        expect(page.locator("#plbBuildNote")).to_be_visible()
        expect(page.locator("#plbSwaps")).to_be_hidden()

    def test_they_go_with_their_build(self) -> None:
        page, fake = self._swaps(build_reply([option("B1", ONE)]))
        expect(page.locator("#plbSwaps")).to_be_visible()
        fake.build_answer = lambda body: (500, {"error": "no"})
        page.click("#plbBuild")
        expect(page.locator("#plbBuildLine")).to_have_attribute("data-kind", "error")
        expect(page.locator("#plbSwaps")).to_be_hidden()
        fake.build_answer = lambda body: (200, build_reply([option("B1", ONE)]))
        page.click("#plbBuild")
        expect(page.locator("#plbSwaps")).to_be_visible()
        self._fetch(page, OTHER_ID)
        expect(page.locator("#plbContext")).to_contain_text(OTHER_ID)
        expect(page.locator("#plbSwaps")).to_be_hidden()

    # ── the rule ─────────────────────────────────────────────────────────────
    def test_the_rule_shows_and_hides_them_without_another_build(self) -> None:
        page, fake = self._swaps(build_reply([option("B1", ONE)]))
        box, rule = page.locator("#plbSwaps"), page.locator("#plbSwapIn")
        expect(rule).to_be_checked()  # on unless somebody turns it off
        self._rule(page, "#plbSwapIn")
        expect(box).to_be_hidden()
        # The options are the same ones with the rule or without it.
        expect(page.locator("#plbReview")).to_be_enabled()
        self.assertEqual(page.locator("#plbActs").get_attribute("data-stale"), "")
        page.click("#plbBuild")
        expect(page.locator("#plbReview")).to_be_enabled()
        expect(box).to_be_hidden()
        self._rule(page, "#plbSwapIn")
        expect(box).to_be_visible()
        self._rule(page, "#plbSwapIn")
        self._rule(page, "#plbRulesReset")
        expect(rule).to_be_checked()
        expect(box).to_be_visible()
        self.assertEqual([body["swap"] for body in fake.build_bodies], [True, True])

    # ── using one ────────────────────────────────────────────────────────────
    def test_using_a_swap_changes_the_section_requires_the_course_and_builds_again(self) -> None:
        for language, said, back in (
            (
                "en",
                "Registered courses are now editable (Ignore). CS301 takes M3; AI342 is required.",
                "Back to Keep (drops 1 change)",
            ),
            (
                "ar",
                "أصبحت المقررات المسجّلة قابلة للتعديل (تجاهل). CS301 في M3؛ AI342 إلزامي.",
                "العودة إلى الإبقاء (تلغي تغيير واحد)",
            ),
        ):
            with self.subTest(language=language):
                page, fake = self._swaps(
                    build_reply([option("B1", ONE)]), build_reply([SWAPPED]), language=language
                )
                button = page.locator("#plbSwaps .plb-sw-way button")
                self.assertEqual(
                    self._text(page, f"#{button.get_attribute('aria-describedby')}"),
                    WORDS[0][1 if language == "en" else 3],
                )
                self._use(page)
                expect(page.locator("#plbTabs [data-opt='A1']")).to_be_visible()
                expect(page.locator("#plbSwaps")).to_be_hidden()
                self.assertEqual(self._text(page, "#plbStatus"), said)
                self.assertEqual(self._text(page, "#plbBackKeep"), back)
                # The keyboard was on the button, which is gone: it is on what came of it.
                expect(page.locator("#plbTab_A1")).to_be_focused()
                first, second = fake.build_bodies
                self.assertEqual((first["mode"], second["mode"]), ("keep", "ignore"))
                self.assertEqual(
                    {
                        row["course_code"]: (
                            row["must_take"],
                            [pin["term_section_id"] for pin in row.get("pinned_sections", [])],
                        )
                        for row in second["shortlist"]
                    },
                    {
                        "AI331": (False, []),
                        "AI342": (True, []),
                        "CS301": (True, [31]),
                        "CS322": (True, [2]),
                        "CS330": (True, [3]),
                    },
                )
                page.context.close()

    def test_a_section_at_the_same_times_is_named_but_the_first_one_is_taken(self) -> None:
        # The build would answer every one of them with the same week.
        both = suggestion("AI342", ways=[way([AI342], [cs301_to("M3", 31, [("M7", 37)])])])
        page, fake = self._swaps(build_reply([option("B1", both)]), build_reply([SWAPPED]))
        self._use(page)
        expect(page.locator("#plbTabs [data-opt='A1']")).to_be_visible()
        rows = {row["course_code"]: row for row in fake.build_bodies[-1]["shortlist"]}
        self.assertEqual(
            rows["CS301"]["pinned_sections"], [{"term_section_id": 31, "section": "M3"}]
        )

    def test_back_to_keep_takes_all_of_it_back(self) -> None:
        page, fake = self._swaps(build_reply([option("B1", ONE)]), build_reply([SWAPPED]))
        self._use(page)
        expect(page.locator("#plbTabs [data-opt='A1']")).to_be_visible()
        self.assertEqual(self._plan(page)["AI342"][0], True)
        page.click("#plbBackKeep")
        page.click("#plbConvGo")
        expect(page.locator("#plbRegKeep")).to_be_checked()
        page.click("#plbBuild")
        expect(page.locator("#plbReview")).to_be_enabled()
        self.assertEqual(fake.build_bodies[-1], fake.build_bodies[0])
        self.assertEqual(fake.build_bodies[0], EXPECTED_BUILD_BODY)

    def test_a_course_the_adviser_required_stays_required(self) -> None:
        for before in (True, False):  # before the swap, or taken off and put back after it
            with self.subTest(before=before):
                required = page_button = "#plbPlanList button[data-act='must'][data-code='AI342']"
                fake = BuildFake()
                fake.catalog_payload = CATALOG
                fake.build_answer = lambda body: (
                    200,
                    build_reply([SWAPPED if body["mode"] == "ignore" else option("B1", ONE)]),
                )
                page = self._open(fake)
                if before:
                    page.click(required)
                page.click("#plbBuild")
                expect(page.locator("#plbSwaps")).to_be_visible()
                self._use(page)
                expect(page.locator("#plbTabs [data-opt='A1']")).to_be_visible()
                if not before:
                    page.click(page_button)
                    page.click(page_button)
                page.click("#plbBackKeep")
                page.click("#plbConvGo")
                expect(page.locator("#plbRegKeep")).to_be_checked()
                self.assertEqual(self._plan(page)["AI342"][0], True)
                page.context.close()

    def test_two_changes_and_a_second_swap_after_the_first(self) -> None:
        both = suggestion("AI342", ways=[way([AI342], [CS301_M3, CS322_M5])])
        # The plan is of rows now: the course that moved is asked to move on from there.
        onward = suggestion(
            "AI331",
            ways=[
                way(
                    [AI331],
                    [change("M3", 3, "CS330", "M8", 38, ["TUE"], "16:00", "18:30")],
                )
            ],
        )
        page, fake = self._swaps(
            build_reply([option("B1", both)]),
            build_reply([{**SWAPPED, "swap_suggestions": [onward]}]),
            build_reply([SWAPPED]),
        )
        self._use(page)
        expect(page.locator("#plbTabs [data-opt='A1']")).to_be_visible()
        self.assertEqual(
            self._text(page, "#plbStatus"),
            "Registered courses are now editable (Ignore)."
            " CS301 takes M3 and CS322 takes M5; AI342 is required.",
        )
        self._use(page)
        expect(page.locator("#plbStatus")).to_have_text("CS330 takes M8; AI331 is required.")
        expect(page.locator("#plbBuild")).to_be_enabled()
        pins = {
            row["course_code"]: [pin["term_section_id"] for pin in row["pinned_sections"]]
            for row in fake.build_bodies[-1]["shortlist"]
            if row.get("pinned_sections")
        }
        self.assertEqual(pins, {"CS301": [31], "CS322": [32], "CS330": [38]})
        self.assertEqual(self._text(page, "#plbBackKeep"), "Back to Keep (drops 3 changes)")

    def test_a_build_that_is_out_of_date_keeps_its_swaps_but_none_can_be_used(self) -> None:
        page, fake = self._swaps(build_reply([option("B1", ONE)]))
        button = page.locator("#plbSwaps .plb-sw-way button")
        expect(button).to_be_enabled()
        self._remove(page, "AI331")
        expect(page.locator("#plbSwaps")).to_be_visible()
        expect(button).to_be_disabled()
        self.assertEqual(self._lines(page), [WORDS[0][1]])
        self.assertEqual(len(fake.build_bodies), 1)

    # ── the page around it ───────────────────────────────────────────────────
    def test_a_forecast_that_arrives_leaves_what_was_opened_and_the_keyboard(self) -> None:
        two = suggestion(
            "AI342", ways=[way([AI342], [CS301_M3]), way([AI342], [cs301_to("M9", 39)])]
        )
        fake = BuildFake()
        fake.hold_projection = 1
        page, fake = self._swaps(build_reply([option("B1", two)]), fake=fake)
        summary = page.locator("#plbSwaps summary")
        summary.click()
        expect(summary).to_be_focused()
        forecast = copy.deepcopy(READY)
        fake.pending_projection.pop().fulfill(json=forecast)
        expect(page.locator("#plbGrad")).to_have_attribute("data-state", "ready")
        self.assertTrue(page.evaluate("document.querySelector('#plbSwaps details').open"))
        expect(summary).to_be_focused()

    def test_on_a_phone_nothing_sticks_out_and_every_control_can_be_pressed(self) -> None:
        swaps = [row[0] for row in WORDS[:2]]
        costly = way([AI342], [CS301_M3, CS322_M5], instead_of=["AI331", "CS351", "STAT305"])
        swaps[0] = {**swaps[0], "ways": [costly, *swaps[1]["ways"], costly]}
        for language in ("en", "ar"):
            for reply in (build_reply([option("B1", *swaps)]), no_option(*swaps)):
                with self.subTest(language=language, options=len(reply["options"])):
                    page, _fake = self._swaps(
                        reply, language=language, width=390, height=844, font="wide"
                    )
                    expect(page.locator("#plbSwaps")).to_be_visible()
                    page.locator("#plbSwaps summary").click()
                    self.assertEqual(page.evaluate(OVERFLOWS), [])
                    small = page.evaluate(
                        """() => [...document.querySelectorAll('#plbSwaps button, #plbSwaps summary')]
                             .map(n => n.getBoundingClientRect()).filter(r => r.height < 44 || r.width < 44).length"""
                    )
                    self.assertEqual(small, 0)
                    # A course, a section, a time or a duration is never split over two lines.
                    split = page.evaluate(
                        """() => [...document.querySelectorAll('#plbSwaps bdi, #plbSwaps .plb-nb')]
                             .filter(n => new Set([...n.getClientRects()].map(r => Math.round(r.bottom))).size > 1)
                             .map(n => n.textContent)"""
                    )
                    self.assertEqual(split, [])
                    page.context.close()


# The registered week of the fakes is what the suggestions here speak of.
assert {(row["course_key"], row["section"], row["term_section_id"]) for row in BASELINE} == {
    ("CS301", "M1", 1),
    ("CS322", "M2", 2),
    ("CS330", "M3", 3),
}
assert B1["name"] == "B1"
