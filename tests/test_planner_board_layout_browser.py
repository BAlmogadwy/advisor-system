"""The timetable builder's page, measured (core/templates/core/planner_board.html).

Every state an adviser meets, from a desk to a small phone, in both languages and with the wide
letters of a browser that has not got the site's: no word is cut, runs off the page or lies on
another, the number of the student is whole in its field, the parts of the bar keep apart, and on a
phone everything to press is as big as a finger. The student is made up
(tests/planner_board_support.py), with a name and courses as long as real ones.
"""

from __future__ import annotations

import copy
from collections.abc import Callable

from tests.planner_board_support import (
    BASELINE,
    OTHER_ID,
    READY,
    RECOMMENDATIONS,
    SECTIONS_CATALOG,
    STUDENT_ID,
    STUDENT_PLAN,
    BuildFake,
    PlannerBoardCase,
    build_reply,
    context_for,
    expect,
)
from tests.test_student_planner_browser import SETTLED
from tests.test_timetable_request_browser import LAYOUT, SMALL_TARGETS

DESK = (1440, 900)
PHONE = (390, 844)
SIZES = (DESK, (1280, 720), (1100, 760), (820, 1000), PHONE, (360, 640), (320, 640))

NAME = "Sample Student Of A Rather Long Name"
NAMES = {
    "en": {
        "CS301": "Introduction to the Design and Analysis of Algorithms",
        "CS322": "Database Management Systems",
        "CS330": "Operating Systems",
        "AI331": "Machine Learning and Statistical Pattern Recognition",
        "AI342": "Computer Vision",
        "AI431": "Deep Learning for Natural Language Understanding",
        "STAT305": "Probability and Statistics for Engineers",
        "CS351": "Computer Networks and Communications",
    },
    "ar": {
        "CS301": "مقدمة في تصميم الخوارزميات وتحليلها",
        "CS322": "نظم إدارة قواعد البيانات",
        "CS330": "نظم التشغيل",
        "AI331": "تعلم الآلة والتعرف الإحصائي على الأنماط",
        "AI342": "الرؤية الحاسوبية",
        "AI431": "التعلم العميق لفهم اللغات الطبيعية",
        "STAT305": "الاحتمالات والإحصاء للمهندسين",
        "CS351": "شبكات الحاسب والاتصالات",
    },
}

# The bar: the number whole in its field, every part of it clear of the others and of its edges, and
# how many lines the name takes. On a phone the button that builds stands at the foot of the page.
BAR = r"""(phone) => {
  const bar = document.querySelector('.page-header').getBoundingClientRect(), problems = [];
  const parts = ['.plb-id', '.page-header-module', '.page-header-chips', '#plbTermBtn', '#plbRulesBox > summary', ...(phone ? [] : ['#plbBuild'])]
    .map((what) => [what, document.querySelector(what)])
    .filter(([, node]) => node && node.checkVisibility() && node.getBoundingClientRect().width)
    .map(([what, node]) => [what, node.getBoundingClientRect()]);
  parts.forEach(([what, a], i) => {
    if (a.top < bar.top + 3 || a.bottom > bar.bottom - 3) problems.push(`${what} touches the edge of the bar`);
    for (const [other, b] of parts.slice(i + 1)) {
      const across = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const down = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (across > -4 && down > 0) problems.push(`${what} and ${other} are ${Math.round(-across)}px apart`);
    }
  });
  const field = document.getElementById('plbStudentId');
  if (field.scrollWidth > field.clientWidth) problems.push(`the number is ${field.scrollWidth - field.clientWidth}px too wide for its field`);
  const words = document.createRange();
  words.selectNodeContents(document.querySelector('.page-header-module'));
  const lines = new Set([...words.getClientRects()].filter((r) => r.width > 1).map((r) => Math.round(r.top)));
  return { problems, lines: lines.size, parts: parts.length };
}"""


# The week and the panel beside it move up and down only: what stands past their side edges is cut
# there, and of a sign or a button no cut word tells it.
PAST_THE_EDGE = """() => [...document.querySelectorAll('.plb-mid, .plb-side')].flatMap((column) => {
  const edge = column.getBoundingClientRect();
  return [...column.querySelectorAll('*')].filter((node) => {
    const box = node.getBoundingClientRect();
    return box.width > 2 && (box.left < edge.left - 1 || box.right > edge.right + 1)
      && node.checkVisibility({ visibilityProperty: true }) && !node.closest('.visually-hidden, .sr-only');
  }).map((node) => `past the edge of its column: ${node.localName}#${node.id}.${[...node.classList].join('.')}`);
})"""


def _named(names: dict[str, str], rows: list[dict]) -> list[dict]:
    return [
        {**row, "course_name": names.get(str(row["course_code"]), row["course_name"])}
        for row in rows
    ]


def student(language: str) -> BuildFake:
    """A student with long names, whose three registered courses are kept."""
    names = NAMES[language]
    fake = BuildFake()

    def context(body):
        payload = context_for(
            str(body["student_id"]), name=NAME, eligibility_mode=body["eligibility_mode"]
        )
        payload["baseline"] = _named(names, BASELINE)
        payload["recommendations"] = _named(names, RECOMMENDATIONS)
        return 200, payload

    fake.context_answer = context
    fake.projection_answer = lambda body: (200, READY)
    fake.plan_payload = copy.deepcopy(STUDENT_PLAN)
    for term in fake.plan_payload["terms"]:
        term["courses"] = _named(names, term["courses"])
    sections = [
        {**one, "course_name": names.get(one["course_key"], one["course_name"])}
        for one in SECTIONS_CATALOG["sections"]
    ]
    # As long as the portal's own names of sections are.
    sections[1]["section"] = "M121"
    fake.catalog_payload = {**SECTIONS_CATALOG, "sections": sections}
    return fake


class PlannerBoardLayoutTests(PlannerBoardCase):
    def _size(self, page, size: tuple[int, int]) -> None:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        page.wait_for_function(SETTLED, arg=size[0])

    def _look(self, page, state: str, *, lists: bool = False, sizes=SIZES) -> list[str]:
        """What is wrong with the page as it stands. `lists`: on a phone the two lists of courses
        take turns, so each is looked at."""
        found = []
        for size in sizes:
            self._size(page, size)
            phone = size[0] <= 768
            tabs = ("#plbPickTabAvail", "#plbPickTabPlan") if phone and lists else ("",)
            for tab in tabs:
                if tab:
                    page.click(tab)
                layout = page.evaluate(LAYOUT)
                self.assertGreater(layout["lines"], 5, (state, size))
                problems = [*layout["problems"], *page.evaluate(PAST_THE_EDGE)]
                if phone:
                    problems += [f"small: {one}" for one in page.evaluate(SMALL_TARGETS, "main")]
                found += [f"{state}, {size[0]}{tab}: {one}" for one in problems]
        return found

    def _steps(self, page) -> tuple[tuple[str, tuple[int, int], Callable[[], None], bool], ...]:
        """The states of one visit in their order: (name, the size it is done at, what is done,
        whether both lists of a phone are in it)."""

        def load() -> None:
            self._fetch(page, STUDENT_ID)
            expect(page.locator("#plbRoot")).to_have_attribute("data-loaded", "true")
            expect(page.locator("#plbSource")).to_be_enabled()
            page.select_option("#plbSource", "recommended")
            page.click("#plbFold")

        def sections() -> None:
            page.click("#plbAvailList button[data-act='open'][data-code='AI331']")
            page.check("#plbAvailList input[data-act='sectick'][data-tsid='12']")

        def opened(opener: str) -> Callable[[], None]:
            return lambda: (page.keyboard.press("Escape"), page.click(opener))[0]

        def planned() -> None:
            page.keyboard.press("Escape")
            page.click("#plbPickTabAvail")
            for code in ("AI331", "AI342"):
                page.click(f"#plbAvailList button[data-act='add'][data-code='{code}']")
            self._sections_pop(page, "AI331")

        def built() -> None:
            page.keyboard.press("Escape")
            page.click("#plbBuild")
            expect(page.locator("#plbTabs [data-opt]").first).to_be_visible()
            expect(page.locator("#plbGradLine")).to_be_hidden()
            page.click("#plbGradTerms > summary")

        def changed() -> None:
            page.keyboard.press("Escape")
            expect(page.locator("#plbApplyDialog")).to_be_hidden()
            page.click("#plbPlanList button[data-act='must'][data-code='AI331']")
            expect(page.locator("#plbBuildLine")).to_be_visible()

        def editable() -> None:
            page.click("#plbPlanList button[data-act='remove'][data-code='CS330']")
            expect(page.locator("#plbConvBar")).to_be_visible()
            page.click("#plbBackKeep")
            expect(page.locator("#plbConvAsk")).to_be_visible()

        return (
            ("loaded", DESK, load, True),
            ("a course's sections", DESK, sections, False),
            ("the rules", DESK, opened("#plbRulesBox > summary"), False),
            ("the term", DESK, opened("#plbTermBtn"), False),
            ("a planned course's sections", PHONE, planned, False),
            ("built", DESK, built, True),
            ("more options", DESK, opened("#plbMoreBtn"), False),
            ("review", DESK, opened("#plbReview"), False),
            ("out of date", DESK, changed, True),
            ("editable", DESK, editable, True),
        )

    def _visit(self, language: str, font: str) -> None:
        page = self._open(student(language), language=language, font=font, load=False)
        found = self._look(page, "no student")
        for state, size, act, lists in self._steps(page):
            self._size(page, size)
            act()
            found += self._look(page, state, lists=lists)
        self.assertEqual(found, [], f"{len(found)} in all")

    def test_nothing_is_cut_or_off_the_page_in_english(self) -> None:
        self._visit("en", "app")

    def test_nothing_is_cut_or_off_the_page_in_arabic(self) -> None:
        self._visit("ar", "app")

    def test_nor_with_the_wide_letters_of_another_font(self) -> None:
        for language in ("en", "ar"):
            with self.subTest(language=language):
                self._visit(language, "wide")

    def test_what_went_wrong_is_read_whole_too(self) -> None:
        nothing = build_reply([])
        nothing["unscheduled"] = [
            {"course_code": "AI331", "reason_code": "ALL_SECTIONS_CLASH"},
            {"course_code": "AI342", "reason_code": "DID_NOT_FIT"},
        ]
        sizes = (DESK, (820, 1000), PHONE, (320, 640))
        for language in ("en", "ar"):
            with self.subTest(language=language):
                fake = student(language)
                page = self._open(fake, language=language, source="recommended")
                found = []
                for state, answer in (
                    ("no option", (200, nothing)),
                    ("the build failed", (500, {"error": "no"})),
                ):
                    self._size(page, DESK)
                    fake.build_answer = lambda body, answer=answer: answer
                    page.click("#plbBuild")
                    expect(page.locator("#plbBuild")).to_be_enabled()
                    found += self._look(page, state, sizes=sizes)
                self._size(page, DESK)
                fake.context_answer = lambda body: (
                    404,
                    {"error": {"code": "STUDENT_NOT_FOUND", "message": "no"}},
                )
                self._fetch(page, OTHER_ID)
                expect(page.locator("#plbStatus")).to_have_attribute("data-kind", "error")
                found += self._look(page, "no such student", sizes=sizes)
                self.assertEqual(found, [])
                page.context.close()

    def test_the_bar_keeps_its_parts_apart_and_the_number_whole(self) -> None:
        # From where the sidebar and the bar have little room between them down to a small phone.
        widths = (1920, 1440, 1280, 1200, 1152, 1100, 1024, 960, 900, 820, 769)
        phones = (430, 412, 390, 389, 375, 360, 340, 320)
        for language in ("en", "ar"):
            for font in ("app", "wide"):
                page = self._open(student(language), language=language, font=font, plan=False)
                for width in (*widths, *phones):
                    with self.subTest(language=language, font=font, width=width):
                        self._size(page, (width, 800))
                        bar = page.evaluate(BAR, width <= 768)
                        self.assertEqual(bar["problems"], [])
                        self.assertEqual(bar["parts"], 5 if width <= 768 else 6)
                        # On a narrow phone the name has a row of its own.
                        most = 1 if width > 768 else 2 if width < 390 else 3
                        self.assertLessEqual(bar["lines"], most)
                page.context.close()
