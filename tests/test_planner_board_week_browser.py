"""The student's week on the staff planner, in a real browser: its colours, and that it is whole.

static/js/plan-week.js draws the week on every page (tests/test_plan_week_browser.py measures the
drawing by itself). Asked here is what this page gives it and where it puts it.

One colour per course. Registered courses are coloured too, and there are ten hues, assigned
first-free; past ten the least-used hue is shared. A course has its colour in the plan and in the
week.

The board fakes answer every request (tests/planner_board_support.py).
"""

from __future__ import annotations

import copy

from tests.planner_board_support import (
    BASELINE,
    STUDENT_ID,
    STUDENT_PLAN,
    BuildFake,
    PlannerBoardCase,
    _mapping,
    _option,
    _plan_course,
    _row,
    build_reply,
    catalog_plus,
    context_for,
    expect,
)
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.week_support import WEEK_FAULTS

# Six registered courses (the owner's student had six), two of them 50 and 60 minutes long.
SIX = [
    _row("CS205", "Data Structures", "M1", 3, "SUN", "08:00", "09:15", 61),
    _row("CS285", "Algorithms", "M2", 3, "MON", "08:00", "09:15", 62),
    _row("COE124", "Logic Design", "M3", 3, "TUE", "08:00", "09:15", 63),
    _row("ENGL214", "English", "M4", 3, "WED", "08:00", "09:15", 64),
    _row("IS482", "Information Systems", "M15", 3, "SUN", "11:50", "12:40", 65),
    _row("STAT301", "Statistics", "F12", 3, "THU", "14:15", "15:15", 66),
]
SIX_CODES = ["CS205", "CS285", "COE124", "ENGL214", "IS482", "STAT301"]


def six_fake(options=None):
    fake = BuildFake()
    fake.context_answer = lambda body: (
        200,
        {**context_for(str(body["student_id"])), "baseline": SIX},
    )
    if options is not None:
        fake.build_answer = lambda body: (200, build_reply(options))
    return fake


# Option B1 for the planned AI331, AI342 and STAT305: a 50-minute class, a 75-minute one, a long one.
SHORT_WEEK = _option(
    "B1",
    [
        _mapping("AI331", "M2", 12, ["MON"], "11:50", "12:40"),
        _mapping("AI342", "M1", 15, ["TUE"], "10:00", "11:15"),
        _mapping("STAT305", "M1", 13, ["WED"], "10:00", "12:30"),
    ],
)


class PlannerBoardWeekColourTests(PlannerBoardCase):
    @staticmethod
    def _hues(page, selector: str) -> dict:
        return page.evaluate(
            """(sel) => Object.fromEntries([...document.querySelectorAll(sel)]
              .map((n) => [n.dataset.code || n.closest('[data-code]').dataset.code, n.dataset.hue || null]))""",
            selector,
        )

    def test_six_registered_and_three_planned_courses_have_nine_colours(self) -> None:
        page = self._open(six_fake(), plan=False)
        week = self._hues(page, "#plbWeek .wk-b")
        self.assertEqual(sorted(week), sorted(SIX_CODES))
        self._plan_recommended(page)
        self._add(page, "STAT305")
        rows = self._hues(page, "#plbPlanList .plb-prow .wk-sw")
        colours = {**week, **rows}
        self.assertEqual(len(colours), 9)
        self.assertEqual(len(set(colours.values())), 9, colours)  # IS482 and STAT301 included
        self.assertNotIn(None, colours.values())

    def test_the_registered_rows_of_the_plan_carry_their_week_colour(self) -> None:
        page = self._open(six_fake())
        week = self._hues(page, "#plbWeek .wk-b")
        rows = self._hues(page, "#plbPlanList .plb-prow--kept .wk-sw")
        self.assertEqual(rows, week)
        expect(page.locator("#plbPlanList .plb-prow--kept .wk-sw[data-hue]")).to_have_count(6)

    def test_past_ten_courses_the_least_used_hue_is_shared(self) -> None:
        plan = copy.deepcopy(STUDENT_PLAN)
        plan["terms"][0]["courses"] = [
            _plan_course(f"EL{n:03d}", f"Elective {n}", "not_taken", True) for n in range(1, 14)
        ]
        fake = BuildFake()
        fake.plan_payload = plan
        fake.catalog_payload = catalog_plus(*(f"EL{n:03d}" for n in range(1, 14)))
        fake.context_answer = lambda body: (
            200,
            {**context_for(str(body["student_id"])), "baseline": [], "recommendations": []},
        )
        page = self._open(fake, load=False)
        self._fetch(page, STUDENT_ID)
        expect(page.locator("#plbSource")).to_be_enabled()
        page.select_option("#plbSource", "plan")
        for n in range(1, 13):
            page.check(f"#plbAvailList .plb-arow[data-code='EL{n:03d}'] input[data-act='tick']")
        page.click("#plbXAdd")
        hues = self._hues(page, "#plbPlanList .plb-prow .wk-sw")
        # Ten distinct, first-free; the eleventh and twelfth share the least-used ones.
        self.assertEqual(
            [hues[f"EL{n:03d}"] for n in range(1, 13)], [*map(str, range(1, 11)), "1", "2"]
        )
        # EL001 goes: hue 1 is now held once, every other hue once or twice. The next course takes
        # hue 1, the least used (a count-based pick would have given the most-used hue 2).
        self._remove(page, "EL001")
        page.select_option("#plbSource", "plan")
        self._add(page, "EL013", source="plan")
        self.assertEqual(self._hues(page, "#plbPlanList .plb-prow .wk-sw")["EL013"], "1")


class PlannerBoardWeekLayoutTests(PlannerBoardCase):
    start_on = "B1"

    @staticmethod
    def _add_any(page, code: str) -> None:
        """Add a course from the eligible list."""
        page.select_option("#plbSource", "eligible")
        page.check(f"#plbAvailList .plb-arow[data-code='{code}'] input[data-act='tick']")
        page.click("#plbXAdd")
        expect(page.locator(f"#plbPlanList .plb-prow[data-code='{code}']")).to_be_attached()

    def test_no_class_is_cut_at_three_widths_in_both_languages(self) -> None:
        """In an option's week and in the registered one, also in fonts as wide as CI's."""
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page, _ = self._built(six_fake([SHORT_WEEK]), language=language)
                page.evaluate(fonts)
                self._add_any(page, "STAT305")  # the option places it
                page.click("#plbBuild")
                expect(page.locator("#plbBuild")).to_be_enabled()
                for tab in ("B1", "registered"):
                    if tab == "registered":
                        page.click("#plbTabRegistered")
                        expect(page.locator("#plbWeek .wk-b")).to_have_count(6)
                    else:
                        self._start(page)
                    for width in (1440, 1152, 390):
                        with self.subTest(
                            language=language, wide=bool(fonts), tab=tab, width=width
                        ):
                            page.set_viewport_size({"width": width, "height": 900})
                            page.wait_for_function(SETTLED, arg=width)
                            self.assertEqual(
                                page.evaluate(WEEK_FAULTS, "#plbRoot"), {"weeks": 1, "faults": []}
                            )
                page.context.close()

    def test_an_online_class_has_a_row_of_its_own_and_makes_no_campus_day(self) -> None:
        """Nobody comes to the campus for it, waits for it there, or goes home after it."""
        fake = BuildFake()
        online = [
            {**_row("GS104", "Skills", "M7", 2, day, start, end, 70), "online": True}
            for day, start, end in (("SUN", "19:00", "20:40"), ("THU", "18:00", "19:40"))
        ]
        fake.context_answer = lambda body: (
            200,
            {**context_for(str(body["student_id"])), "baseline": [*BASELINE, *online]},
        )
        page = self._open(fake)
        evening = page.locator("#plbWeek .wk-onc .wk-b")
        expect(evening).to_have_count(2)
        self.assertEqual(self._text(page, "#plbWeek .wk-onl"), "Online")
        feet = page.locator("#plbWeek .wk-df").all_inner_texts()
        self.assertEqual(
            [" ".join(foot.split()) for foot in feet],
            [
                "ends 11:15",
                "ends 14:00",
                "ends 11:15",
                "ends 14:00",
                "Online only",
            ],
        )
        # The tab's facts: Thursday is no campus day, and it is not free either.
        self.assertEqual(self._text(page, "#plbTabFacts1"), "4 days · no free day")
        self.assertEqual(self._text(page, "#plbTabFacts2"), "ends 14:00 · gap 45 min")

    def test_every_tab_opens_at_the_same_hour(self) -> None:
        """The earliest class of the registered week and of all the options: no class moves with a
        tab. Before there are options the registered week starts at its own first class."""
        fake = BuildFake()
        late = [_row("CS330", "Operating Systems", "M3", 3, "MON", "12:45", "14:00", 3)]
        fake.context_answer = lambda body: (
            200,
            {**context_for(str(body["student_id"])), "baseline": late},
        )
        options = [
            _option("B1", [_mapping("AI331", "M2", 12, ["TUE"], "11:50", "12:40")]),
            _option("B2", [_mapping("AI331", "M1", 11, ["TUE"], "10:15", "11:30")]),
        ]
        fake.build_answer = lambda body: (200, build_reply(options))
        page = self._open(fake)
        first = page.locator("#plbWeek .wk-tm").first
        expect(first).to_have_text("12:00")
        page.click("#plbBuild")
        for tab in ("#plbTab_B1", "#plbTab_B2", "#plbTabRegistered"):
            page.click(tab)
            expect(page.locator(tab)).to_have_attribute("aria-selected", "true")
            expect(first).to_have_text("10:00")

    def test_an_option_is_named_for_its_classes_on_campus(self) -> None:
        """An online evening is no afternoon, or the name says more days than the facts under it."""
        evening = _mapping("AI331", "M1", 11, ["THU"], "18:00", "19:40")
        evening["meetings"][0]["online"] = True
        fake = BuildFake()
        fake.build_answer = lambda body: (200, build_reply([_option("B1", [evening])]))
        page, _ = self._built(fake)
        tab = self._text(page, "#plbTab_B1")
        self.assertIn("Two afternoons", tab)
        self.assertIn("4 days · no free day", tab)
        self.assertIn("ends 14:00", tab)
        expect(page.locator("#plbWeek .wk-onc .wk-b[data-code='AI331']")).to_have_count(1)
