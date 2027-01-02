"""Section Planning laid out in Chromium, in English and in Arabic.

The jsdom suite (tests/frontend/section-planning.test.cjs) covers what the page script does; this
covers what only a browser can. Nothing is cut, runs off the page or scrolls sideways at any width, in
fonts as wide as CI's too; every text can be read in light and dark; a finger can hit every control of
a phone; the keyboard runs the two sides, the tabs and the plan; and a limit typed in the plan is
reviewed and saved.

The page is the real view. Generate is answered with a fixed plan for one side (the planner itself is
tested in tests/test_section_planning_sizing.py), so every run lays out the same rows; the limits and
the weekly meetings are the real ones of a made-up study plan. Nothing leaves the machine
(tests/browser_isolation.py).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client

from core.models import ProgrammeRequirement
from core.services.rbac import ROLE_GENERAL_ADVISOR, ROLE_SUPER_ADMIN, ensure_role_groups
from tests.info_sign_support import ask_the_sign
from tests.live_server_idle import live_server_paused
from tests.section_limits_support import limits_on_file, save_limit
from tests.test_design_contrast_browser import MEASURE
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, SMALL_TARGETS, STILL, UNREADABLE

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

WIDTHS = (1440, 1100, 820, 769, 390, 360, 320)
PHONES = (390, 360, 320)
GENERATE = "**/ops/section-planning/generate/"
STRIP = "scrolls sideways: div#spTabs"
# A finger swipes the strip of tabs: the buttons over its ends are for a pointer (.ux-overflow).
SMALL = (
    """(part) => {
  const cues = [...document.querySelectorAll('.ux-overflow-btn')];
  cues.forEach((cue) => { cue.style.visibility = 'hidden'; });
  const found = ("""
    + SMALL_TARGETS
    + """)(part);
  cues.forEach((cue) => { cue.style.visibility = ''; });
  return found;
}"""
)


def _row(
    code: str,
    name: str,
    *,
    students: int,
    sections: int,
    cap: int,
    fill: int,
    **extra,
) -> dict:
    return {
        "department": extra.pop("department", code.rstrip("0123456789")),
        "course_key": code,
        "course_code": code,
        "course_name": name,
        "credit_hours": 3,
        "is_external": False,
        "total_students": students,
        "num_sections": sections,
        "max_per_section": cap,
        "avg_per_section": round(students / max(1, sections)),
        "fill_percent": fill,
        "status": "full" if fill >= 90 else ("underfilled" if fill < 40 else ""),
        "limit_source": "rule",
        "slots": [],
        "off_timetable": False,
        "no_course": "",
        **extra,
    }


# One side's plan (the women's): long names and the longest word a catalogue has, an elective under
# its slot, a slot whose chosen course cannot be used (the longest of what a row can be), a project,
# a course that two departments open, one without a name, and each kind of fill.
PLAN = [
    _row("AI221", "ARTIFICIAL INTELLIGENCE PROGRAMMING", students=4, sections=1, cap=25, fill=16),
    _row(
        "AI463",
        "INFORMATION RETRIEVAL AND WEB SEARCH ENGINES",
        students=64,
        sections=3,
        cap=30,
        fill=73,
        limit_source="slot",
        slots=["AI1"],
        is_external=True,
    ),
    _row(
        "AI491",
        "GRADUATION PROJECT I",
        students=16,
        sections=4,
        cap=5,
        fill=100,
        limit_source="programme",
        off_timetable=True,
    ),
    _row(
        "AI4",
        "DEPARTMENT ELECTIVE IV",
        students=33,
        sections=1,
        cap=40,
        fill=83,
        no_course="invalid_mapping",
    ),
    _row(
        "CS323",
        "OPERATING SYSTEMS",
        students=90,
        sections=4,
        cap=25,
        fill=96,
        departments=[
            {"short": "AI", "sections": 2, "max_per_section": 25},
            {"short": "DS", "sections": 2, "max_per_section": 30},
        ],
    ),
    _row("DS401", "", students=12, sections=1, cap=25, fill=48),
    _row(
        "GS102",
        "ISLAMIC STUDIES: FEATURES OF THE PROPHET'S BIOGRAPHY",
        students=4,
        sections=1,
        cap=50,
        fill=8,
        is_external=True,
    ),
    _row(
        "STAT305",
        "PROBABILITY&STATISTICS FOR ENGINEERS",
        students=1281,
        sections=26,
        cap=50,
        fill=98,
        is_external=True,
    ),
]


def _summary(rows: list[dict]) -> dict:
    """The server's totals: of what is on the timetable, and apart of what is not."""
    off = [row for row in rows if row["off_timetable"]]
    return {
        **_totals([row for row in rows if row not in off]),
        "off_timetable": _totals(off),
    }


def _totals(rows: list[dict]) -> dict:
    departments: dict[str, dict] = {}
    for row in rows:
        d = departments.setdefault(
            row["department"],
            {
                "department": row["department"],
                "courses": 0,
                "sections": 0,
                "students": 0,
                "total_credits": 0,
            },
        )
        d["courses"] += 1
        d["sections"] += row["num_sections"]
        d["students"] += row["total_students"]
        d["total_credits"] += row["credit_hours"] * row["num_sections"]
    return {
        "total_courses": len(rows),
        "total_sections": sum(r["num_sections"] for r in rows),
        "total_students": sum(r["total_students"] for r in rows),
        "avg_fill_percent": 45,
        "departments": [departments[k] for k in sorted(departments)],
    }


SINGLE = {
    "ok": True,
    "mode": "single",
    "year": 1448,
    "semester": 1,
    "section": "F",
    "student_count": 208,
    "no_section": 0,
    "plan": PLAN,
    "summary": _summary(PLAN),
    "electives": {"dropped": [], "dropped_total": 0},
}

_AI = [row for row in PLAN if row["department"] == "AI"]
_DS = [row for row in PLAN if row["department"] != "AI"]
MULTI = {
    "ok": True,
    "mode": "multi",
    "year": 1448,
    "semester": 1,
    "section": "F",
    "student_count": 1208,
    "no_section": 3,
    "left_students": 2,
    "combined_plan": [dict(row, programs=["AI2", "DS2"]) for row in PLAN],
    "combined_summary": _summary(PLAN),
    "electives": {
        "dropped": [
            {"program": "AI2", "slot": "AI2", "reason": "courses_exhausted", "students": 12},
            {"program": "DS2", "slot": "DS3", "reason": "no_eligible_course", "students": 1},
        ],
        "dropped_total": 13,
    },
    "programs": [
        {"program": "AI2", "student_count": 1, "plan": _AI, "summary": _summary(_AI)},
        {"program": "DS2", "student_count": 1207, "plan": _DS, "summary": _summary(_DS)},
    ],
}

#: The study plans of two programs (program, code, name, weekly meetings): courses that both teach,
#: one whose names differ, one without a name, and an elective slot.
STUDY_PLAN = (
    ("AI2", "AI1", "DEPARTMENT ELECTIVE 1", ""),
    ("AI2", "AI491", "GRADUATION PROJECT I", ""),
    ("DS2", "AI491", "GRADUATION PROJECT I", ""),
    ("AI2", "STAT305", "PROBABILITY&STATISTICS FOR ENGINEERS", ""),
    ("AI2", "STAT103", "PRINCIPLES OF PROBABILITY AND STATISTICS", "2x100"),
    ("DS2", "STAT103", "PRINCIPLES OF PROBABILITY AND STATISTICS", ""),
    ("CS2", "STAT103", "PRINCIPLES OF PROBABILITY AND STATISTICS", "standard"),
    ("AI2", "MATH243", ")\t243\t LINEAR ALGEBRA I", "2x100"),
    ("DS2", "MATH243", ")\t243\t LINEAR ALGEBRA I", "2x100"),
    ("CYP2", "MATH243", "LINEAR ALGEBRA", ""),
    ("AI2", "COE226", "DIGITAL LOGIC DESIGN", "standard"),
    ("DS2", "COE226", "DIGITAL LOGIC DESIGN", "2x100"),
    ("AI2", "CS250", "", "2x100"),
    ("DS2", "IS250", "DATABASE MANAGEMENT SYSTEMS FOR LARGE ORGANISATIONS", ""),
)
STAT = "STAT103::PRINCIPLES_OF_PROBABILITY_AND_STATISTICS"
MATH = "MATH243::243_LINEAR_ALGEBRA_I"

CHOOSE = {"en": "Choose Male or Female.", "ar": "اختر الطلاب أو الطالبات."}

# What a save would change: a long name, a programme that "All programs" brought in,
# a limit that is removed and one where there was none.
CHANGES = [
    {"course_code": code, "course_name": name, "program": "CYP2", "side": "F", **more}
    for code, name, more in (
        (
            "STAT103",
            "PRINCIPLES OF PROBABILITY AND STATISTICS",
            {"old": 100, "new": None, "scope": "all_programmes"},
        ),
        (
            "CYB492",
            "COOPERATIVE TRAINING (CONTINUING WITH SUMMER)",
            {"old": None, "new": 120, "scope": "programmes"},
        ),
    )
]

# The contrast of every text in one part of the page.
CONTRASTS = (
    "(part) => {"
    + MEASURE
    + """
  return [...document.querySelectorAll(`${part} *`)]
    .filter((el) => ownText(el) && shown(el) && !el.closest('svg, option'))
    .map((el) => [label(el), contrastOf(el)]);
}"""
)

# The ring of whatever the keyboard stands on: its own, or the one of the frame around it. In the
# colour of the theme, and how far that stands out from the page.
RING = (
    "() => {"
    + MEASURE
    + """
  const el = document.activeElement, teal = rgbOf(getComputedStyle(el).getPropertyValue('--teal').trim());
  const ringed = (node) => { const s = getComputedStyle(node);
    return (s.outlineStyle === 'solid' && parseFloat(s.outlineWidth) >= 2 && s.outlineColor === teal)
      || s.boxShadow.includes(teal); };
  return { on: el.id || el.className || el.tagName,
    shown: [el, el.closest('.fb-search'), el.closest('.ux-seg-item')].filter(Boolean).some(ringed),
    contrast: ratio(parse(teal), bgOf(el.parentElement) || white) };
}"""
)


class SectionPlanningBrowserTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._pw = sync_playwright().start()
        cls.browser = cls._pw.chromium.launch()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls._pw.stop()
        super().tearDownClass()

    def _study_plan(self) -> dict[tuple[str, str], str]:
        """The made-up study plans, with the limits and the weekly meetings that are saved."""
        for program, code, name, meetings in STUDY_PLAN:
            ProgrammeRequirement.objects.create(
                program=program,
                course_code=code,
                course_name=name,
                credit_hours=3,
                meeting_pattern=meetings,
                type="Program Elective" if code == "AI1" else "Mandatory",
            )
        save_limit("AI2", "AI491", 5)
        save_limit("DS2", "AI491", 5)
        save_limit("AI2", "MATH243", 35)
        return self._meetings()

    def _meetings(self) -> dict[tuple[str, str], str]:
        rows = ProgrammeRequirement.objects.values_list("program", "course_code", "meeting_pattern")
        return {(program, code): meetings for program, code, meetings in rows}

    def _page(
        self,
        language: str,
        width: int = 1440,
        *,
        height: int = 900,
        wide_font: bool = False,
        theme: str = "light",
        plan: dict | None = None,
        section: str | None = "F",
        forced_colors: str = "none",
        path: str = "/section-planning/",
        role: str = ROLE_GENERAL_ADVISOR,
    ):
        """The page, with ``section`` chosen as a user chooses it (None: nothing chosen).

        ``forced_colors="active"``: as Windows High Contrast shows it."""
        with live_server_paused(self.server_thread):
            ensure_role_groups()
            user = get_user_model().objects.create_user(
                username=f"sp-{language}-{get_user_model().objects.count()}", password="unused"
            )
            user.groups.add(Group.objects.get(name=role))
            client = Client()
            client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
            color_scheme=theme,
            forced_colors=forced_colors,
        )
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                },
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": language,
                    "url": self.live_server_url,
                },
            ]
        )
        self.addCleanup(context.close)
        context.add_init_script(
            f"try {{ localStorage.setItem('theme', '{theme}'); }} catch (e) {{}}"
        )
        if wide_font:
            context.add_init_script(WIDE_FONTS)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        requests: list[str] = []
        page.on("request", lambda request: requests.append(f"{request.method} {request.url}"))
        page.requests = requests  # type: ignore[attr-defined]
        body = json.dumps(plan or SINGLE)
        page.route(
            GENERATE,
            lambda route: route.fulfill(status=200, content_type="application/json", body=body),
        )
        page.goto(f"{self.live_server_url}{path}")
        page.add_style_tag(content=STILL)
        self.assertEqual(page.evaluate("document.documentElement.lang"), language)
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
        if section:
            page.locator(f"label[for=spSection{section}]").click()
        return page

    def _generate(self, page, programs: str = "", courses: int = len(PLAN)) -> None:
        page.locator("#spProgram").fill(programs)
        page.locator("#spGenerate").click()
        expect(page.locator("#spTable tbody tr[data-code]")).to_have_count(courses)

    def _limits(self, page) -> None:
        page.locator("#spToggleAdv").click()
        expect(page.locator("#spAdvBody tr[data-code]")).to_have_count(8)

    def _weekly_meetings(self, page) -> None:
        page.locator("#spToggleMeet").click()
        expect(page.locator("#spMeetBody tr[data-key]")).to_have_count(6)

    def _states(self, page) -> Iterator[str]:
        """Every state the page can be in, one after another: it is there while its name is out."""
        yield "nothing planned yet"
        self._generate(page, "AI2, DS2")
        page.locator("#spElectiveNote > summary").click()
        page.locator('.sp-limit[data-code="AI491"]').fill("6")
        expect(page.locator("#spAdvDrafts")).to_have_text(re.compile(r"\b1\b"))
        yield "a plan, with a limit changed in it"
        page.locator("#spTabDepartments").click()
        yield "its departments"
        page.locator("#spTabPrograms").click()
        for program in page.locator(".sp-prog > summary").all():
            program.click()
        yield "its programs"
        page.locator("#spDeptFilter").fill("cs")
        expect(page.locator(".sp-prog .sp-no-match:visible")).to_have_count(1)
        yield "its programs, narrowed to a code that one of them does not have"
        page.locator("#spDeptFilter").fill("")
        self._limits(page)
        page.locator('tr[data-code="STAT103"] .adv-input').fill("9999")
        yield "the limits, with one that is none"
        self._weekly_meetings(page)
        page.locator(f'tr[data-key="{STAT}"] .meet-select').select_option("standard")
        yield "the weekly meetings"
        page.locator("#spTabCourses").click()
        page.locator("label[for=spSectionM]").click()
        expect(page.locator("#spResultsScope")).to_be_visible()
        yield "a plan that the fields no longer name"

    # ── what is drawn ────────────────────────────────────────────

    # Five tabs are more than a phone has room for. Their strip scrolls, with a button at the end that
    # hides more (tests/frontend/ux-overflow.test.cjs); the chosen tab is the one that must be in view.
    CHOSEN_TAB = """() => {
      const box = (selector) => document.querySelector(selector).getBoundingClientRect();
      const strip = box('#spTabs'), tab = box('#spTabs [aria-selected="true"]');
      return tab.left < strip.left - 1 || tab.right > strip.right + 1 ? [tab.left, tab.right, strip.left, strip.right] : [];
    }"""

    def _assert_whole(self, language: str, wide_font: bool) -> None:
        self._study_plan()
        page = self._page(language, wide_font=wide_font, plan=MULTI)
        seen = 0
        wrong: dict[str, list] = {}
        for state in self._states(page):
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function(SETTLED, arg=width)
                found = page.evaluate(LAYOUT, "main")
                problems = [line for line in found["problems"] if STRIP not in line]
                problems += page.evaluate(self.CHOSEN_TAB)
                if width in PHONES:
                    problems += page.evaluate(SMALL, "main")
                if problems:
                    wrong[f"{state}, {width} px"] = problems
                self.assertGreater(found["lines"], 12, f"{language}, {state}, {width} px")
            seen += 1
            page.set_viewport_size({"width": 1440, "height": 900})
        self.assertEqual(wrong, {}, f"{language}, {'wide' if wide_font else 'own'} fonts")
        self.assertEqual(seen, 8)

    def test_nothing_is_cut_at_any_width(self) -> None:
        self._assert_whole("en", wide_font=False)

    def test_nothing_is_cut_at_any_width_in_arabic(self) -> None:
        self._assert_whole("ar", wide_font=False)

    def test_nothing_is_cut_in_a_wide_font(self) -> None:
        self._assert_whole("en", wide_font=True)

    def test_nothing_is_cut_in_a_wide_font_in_arabic(self) -> None:
        self._assert_whole("ar", wide_font=True)

    def _assert_readable(self, theme: str) -> None:
        self._study_plan()
        page = self._page("en", theme=theme, plan=MULTI)
        for state in self._states(page):
            for width in (1440, 390):
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function(SETTLED, arg=width)
                where = f"{theme}, {state}, {width} px"
                with self.subTest(where):
                    found = page.evaluate(UNREADABLE)
                    self.assertEqual(found["weak"], [], where)
                    self.assertGreater(found["checked"], 15, where)
            page.set_viewport_size({"width": 1440, "height": 900})

    def test_every_text_can_be_read_in_light(self) -> None:
        self._assert_readable("light")

    def test_every_text_can_be_read_in_dark(self) -> None:
        self._assert_readable("dark")

    # Whether each field shows its whole value, and for Program a few codes. 1px is rounding: a box
    # can be a fraction of a pixel wide, which scrollWidth rounds up and clientWidth down.
    FIELDS = """() => [['spProgram', 'AI, DS, CS, IS'], ['spYear', '1448'], ['spCapLocal4', '100'],
      ['spCapLocalOther', '100'], ['spCapExternal', '100']].map(([id, longest]) => {
      const field = document.getElementById(id), value = field.value;
      const fits = (text) => { field.value = text; return field.scrollWidth <= field.clientWidth + 1; };
      const misfits = [value, field.placeholder, longest].filter((text) => !fits(text));
      field.value = value;
      return { id, misfits, width: field.clientWidth };
    })"""

    def test_what_is_typed_in_a_field_is_whole_at_every_width(self) -> None:
        for language in ("en", "ar"):
            for wide_font in (False, True):
                page = self._page(language, wide_font=wide_font)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{language} {width}px{' wide font' if wide_font else ''}"
                    for field in page.evaluate(self.FIELDS):
                        self.assertEqual(field["misfits"], [], f"{where}: {field}")
                page.context.close()

    def test_a_computer_shows_the_work_without_scrolling_the_page(self) -> None:
        """The heads stay over their columns and what is not saved yet stays at the foot, while the
        courses scroll between them."""
        self._study_plan()
        more = [dict(row, course_code=f"ZZ{n}", department="ZZ") for n, row in enumerate(PLAN, 101)]
        for language in ("en", "ar"):
            page = self._page(
                language,
                1280,
                height=640,
                plan=dict(MULTI, combined_plan=[*MULTI["combined_plan"], *more]),
            )
            self._generate(page, "AI2, DS2", courses=2 * len(PLAN))
            page.locator('.sp-limit[data-code="AI491"]').fill("6")
            facts = page.evaluate(
                """() => {
                  const wrap = document.getElementById('spTable').closest('.table-wrap');
                  wrap.scrollTop = wrap.scrollHeight;
                  const box = (el) => el.getBoundingClientRect(), main = document.querySelector('main');
                  const last = [...document.querySelectorAll('#spTable tbody tr')].at(-1);
                  return { page: document.documentElement.scrollHeight - innerHeight, main: main.scrollHeight - main.clientHeight,
                    scrolled: wrap.scrollTop, head: box(wrap.querySelector('thead th')).top - box(wrap).top,
                    lastRow: box(last).bottom - box(wrap).bottom, foot: box(document.getElementById('spAdvSaveDb')).bottom - innerHeight };
                }"""
            )
            self.assertLessEqual(facts["page"], 0, f"{language}: {facts}")
            self.assertLessEqual(facts["main"], 1, f"{language}: {facts}")
            self.assertGreater(facts["scrolled"], 20, f"{language}: nothing to scroll: {facts}")
            self.assertAlmostEqual(facts["head"], 0, delta=1.5, msg=f"{language}: {facts}")
            self.assertLessEqual(facts["lastRow"], 1, f"{language}: {facts}")
            self.assertLess(facts["foot"], 0, f"{language}: {facts}")
            page.context.close()

    # Per course: its name and its numbers, each laid out and inside the window.
    PHONE = """() => {
      const shown = (el) => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
        return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 1 && r.height > 1
          && r.left >= -0.5 && r.right <= innerWidth + 0.5; };
      const parts = ['sp-c-code', 'sp-c-name', 'sp-c-demand', 'sp-c-max', 'sp-c-sections', 'sp-c-fill'];
      const table = document.getElementById('spTable'), rows = [...table.tBodies[0].rows];
      return { row: getComputedStyle(rows[0]).display,
        hidden: rows.flatMap((tr) => parts.filter((part) => !shown(tr.querySelector(`.${part}`))).map((part) => `${tr.dataset.code} ${part}`)),
        count: rows.length };
    }"""

    def test_every_course_shows_its_numbers_at_every_width(self) -> None:
        for language in ("en", "ar"):
            for wide_font in (False, True):
                page = self._page(language, wide_font=wide_font)
                self._generate(page)
                for width in (*WIDTHS, 1024, 800, 768, 600, 481):
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{language} {width}px{' wide font' if wide_font else ''}"
                    facts = page.evaluate(self.PHONE)
                    self.assertEqual(facts["count"], len(PLAN), where)
                    self.assertEqual(facts["hidden"], [], where)
                    # Blocks or a table, never the cells of one under the heads of the other.
                    blocks = width <= 768
                    self.assertEqual(facts["row"], "grid" if blocks else "table-row", where)
                page.context.close()

    # ── the keyboard ─────────────────────────────────────────────

    def test_enter_in_a_field_runs_generate_and_saves_nothing(self) -> None:
        page = self._page("en")
        for field in ("spYear", "spCapLocal4"):
            with page.expect_request(lambda request: request.url.endswith("/generate/")):
                page.locator(f"#{field}").press("Enter")
            expect(page.locator("#spTable tbody tr[data-code]")).to_have_count(len(PLAN))
        self.assertEqual([r for r in page.requests if "/limits/" in r], [])
        self.assertTrue(page.url.endswith("/section-planning/"), "no page load")

    # Before any Generate: is a side, or the two together, reported as invalid?
    INVALID = """() => ({
      radios: [...document.querySelectorAll('input[name="spSection"]')].filter(r => r.matches(':invalid')).map(r => r.value),
      group: document.getElementById('spSectionGroup').getAttribute('aria-invalid') })"""
    SIDES = """() => [document.activeElement.id,
      [...document.querySelectorAll('input[name="spSection"]')].filter(r => r.checked).map(r => r.value)]"""

    def test_a_keyboard_chooses_the_side(self) -> None:
        """Nothing is chosen at first; Enter asks the server nothing and takes the keyboard to the
        two sides; Space chooses, an arrow moves the choice, one Tab leaves them, and Generate sends
        the choice."""
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                for width in (390, 820, 1440):
                    where = f"{language} {theme} {width}px"
                    page = self._page(language, width, wide_font=True, theme=theme, section=None)
                    # Nothing is wrong before a try: a screen reader hears no "invalid".
                    self.assertEqual(
                        page.evaluate(self.INVALID), {"radios": [], "group": None}, where
                    )
                    page.locator("#spYear").press("Enter")
                    expect(page.locator("#spSectionMsg")).to_have_text(CHOOSE[language])
                    self.assertEqual(page.evaluate(self.SIDES), ["spSectionM", []], where)
                    ring = page.evaluate(RING)
                    self.assertTrue(ring["shown"], f"{where}: {ring}")
                    self.assertGreaterEqual(ring["contrast"], 3, f"{where}: {ring}")
                    self.assertEqual([r for r in page.requests if "/generate/" in r], [], where)

                    page.keyboard.press("Space")
                    self.assertEqual(page.evaluate(self.SIDES), ["spSectionM", ["M"]], where)
                    expect(page.locator("#spSectionMsg")).to_have_text("")
                    page.keyboard.press("ArrowDown")
                    self.assertEqual(page.evaluate(self.SIDES), ["spSectionF", ["F"]], where)
                    page.keyboard.press("Tab")
                    self.assertNotIn("spSection", page.evaluate(self.SIDES)[0], where)
                    page.keyboard.press("Shift+Tab")
                    self.assertEqual(page.evaluate(self.SIDES), ["spSectionF", ["F"]], where)
                    with page.expect_request(lambda r: r.url.endswith("/generate/")) as sent:
                        page.keyboard.press("Enter")
                    self.assertEqual(json.loads(sent.value.post_data)["section"], "F", where)
                    expect(page.locator("#spResults")).to_be_visible()
                    page.context.close()

    FORCED = """() => ({ forced: matchMedia('(forced-colors: active)').matches,
      sides: Object.fromEntries([...document.querySelectorAll('#spSectionGroup .ux-seg-item')].map(item => {
        const s = getComputedStyle(item);
        return [item.querySelector('input').value, { checked: item.querySelector('input').checked,
          ground: s.backgroundColor, ink: s.color, ring: s.outlineStyle === 'none' ? '' : s.outlineWidth }]; })) })"""

    def test_the_chosen_side_shows_in_windows_high_contrast(self) -> None:
        """Forced colours drop the ground of a control, and the radio itself is not drawn: the chosen
        side still has a ground of its own, and the keyboard's ring is seen on it."""
        for theme in ("light", "dark"):
            page = self._page("en", theme=theme, section=None, forced_colors="active")
            page.locator("#spGenerate").click()
            expect(page.locator("#spSectionMsg")).to_have_text(CHOOSE["en"])
            page.locator("label[for=spSectionF]").click()
            page.evaluate("document.activeElement.blur()")
            state = page.evaluate(self.FORCED)
            self.assertTrue(state["forced"], theme)
            chosen, other = state["sides"]["F"], state["sides"]["M"]
            self.assertEqual((chosen["checked"], other["checked"]), (True, False), theme)
            self.assertNotEqual(chosen["ground"], other["ground"], f"{theme}: {state}")
            self.assertNotEqual(chosen["ink"], chosen["ground"], f"{theme}: {state}")
            self.assertEqual(chosen["ring"], "", f"{theme}: {state}")
            self.assertTrue(self._tab_to(page, page.locator("#spSectionF"))["reached"], theme)
            focused = page.evaluate(self.FORCED)["sides"]["F"]
            self.assertEqual(focused["ring"], "2px", f"{theme}: focus is invisible")
            page.context.close()

    def _tab_to(self, page, target) -> dict:
        target.focus()
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Tab")
        ring = page.evaluate(RING)
        ring["reached"] = target.evaluate("element => element === document.activeElement")
        return ring

    def test_the_keyboard_is_seen_wherever_it_stands(self) -> None:
        self._study_plan()
        for theme in ("light", "dark"):
            page = self._page("en", theme=theme, plan=MULTI)
            for field in ("spProgram", "spSemester", "spYear", "spCapExternal", "spGenerate"):
                ring = self._tab_to(page, page.locator(f"#{field}"))
                self.assertTrue(ring["reached"] and ring["shown"], f"{theme} {field}: {ring}")
                self.assertGreaterEqual(ring["contrast"], 3, f"{theme} {field}: {ring}")
            self._generate(page, "AI2, DS2")
            for place in (
                "#spExport",
                "#spTabCourses",
                "#spDeptFilter",
                "#spElectiveNote > summary",
                "#spTable thead th >> nth=3",
                '.sp-limit[data-code="AI491"]',
            ):
                ring = self._tab_to(page, page.locator(place))
                self.assertTrue(ring["reached"] and ring["shown"], f"{theme} {place}: {ring}")
            page.locator("#spTabPrograms").click()
            ring = self._tab_to(page, page.locator(".sp-prog > summary").first)
            self.assertTrue(ring["reached"] and ring["shown"], f"{theme}: {ring}")
            page.context.close()

    def test_the_arrow_keys_go_to_the_tabs_that_are_there(self) -> None:
        for language, onward, back in (
            ("en", "ArrowRight", "ArrowLeft"),
            ("ar", "ArrowLeft", "ArrowRight"),
        ):
            page = self._page(language, plan=MULTI)
            chosen = page.locator('#spTabs [aria-selected="true"]')
            page.locator("#spTabCourses").focus()
            page.keyboard.press(onward)
            expect(chosen).to_have_attribute("id", "spToggleAdv")
            expect(page.locator("#spToggleAdv")).to_be_focused()
            expect(page.locator("#spAdvPanel")).to_be_visible()
            page.keyboard.press(back)
            expect(page.locator("#spCourses")).to_be_visible()
            self._generate(page, "AI2, DS2")
            page.locator("#spTabCourses").focus()
            for tab, panel in (
                ("spTabDepartments", "spDepartments"),
                ("spTabPrograms", "spMultiPrograms"),
                ("spToggleAdv", "spAdvPanel"),
            ):
                page.keyboard.press(onward)
                expect(page.locator(f"#{tab}")).to_be_focused()
                expect(chosen).to_have_attribute("id", tab)
                expect(page.locator(f"#{panel}")).to_be_visible()
            page.context.close()

    def test_a_slash_goes_to_the_field_that_finds_a_course(self) -> None:
        self._study_plan()
        page = self._page("en")
        self._generate(page, "AI2")
        page.evaluate("document.activeElement.blur()")
        page.keyboard.press("/")
        expect(page.locator("#spDeptFilter")).to_be_focused()
        page.keyboard.type("ai46")
        expect(page.locator("#spTable tbody tr[data-code]:visible")).to_have_count(1)
        page.locator("#spToggleAdv").click()
        page.keyboard.press("/")
        expect(page.locator("#spAdvSearch")).to_be_focused()
        page.keyboard.type("probab")
        expect(page.locator("#spAdvBody tr[data-code]:visible")).to_have_count(2)

    # Where a field stands in the pane: from its two sides, from its top, and how high it is.
    PLACE = """(field) => {
      const box = field.getBoundingClientRect(), pane = document.getElementById('spPane').getBoundingClientRect();
      return [box.left - pane.left, pane.right - box.right, box.top - pane.top, box.height].map(Math.round);
    }"""

    def test_the_files_hold_the_courses_that_the_open_tab_shows(self) -> None:
        """The field of the codes stands over the tables it narrows, and the files take it from there.
        Where it is not in sight they hold the whole plan."""
        for language, width in (("en", 1440), ("ar", 390)):
            page = self._page(language, width, plan=MULTI)
            page.route(
                "**/ops/section-planning/export/",
                lambda route: route.fulfill(
                    status=200, body=b"PK\x03\x04 not a real workbook, only a download"
                ),
            )
            self._generate(page, "AI2, DS2")
            field = page.locator("#spDeptFilter")
            field.fill("cs")
            for tab, codes in (
                ("spTabCourses", "CS"),
                ("spTabDepartments", None),
                ("spTabPrograms", "CS"),
                ("spToggleAdv", None),
                ("spToggleMeet", None),
            ):
                with self.subTest(language=language, tab=tab):
                    page.locator(f"#{tab}").click()
                    expect(field).to_be_visible(visible=codes is not None)
                    with page.expect_request(lambda r: r.url.endswith("/export/")) as sent:
                        page.locator("#spExport").click()
                    self.assertEqual(json.loads(sent.value.post_data).get("dept_filter"), codes)
                    expect(page.locator("#spExport")).to_be_enabled()
            page.locator("#spTabPrograms").click()
            for program in page.locator(".sp-prog > summary").all():
                program.click()
            shown = page.locator("#spMultiPrograms tr[data-code]:visible")
            expect(shown).to_have_count(1)
            expect(shown).to_have_attribute("data-code", "CS323")
            page.evaluate("document.activeElement.blur()")
            page.keyboard.press("/")
            expect(field).to_be_focused()
            # Alone in its line it stands as the one over the limits does.
            over_programs = page.locator("#spPlanHead .sp-find").evaluate(self.PLACE)
            page.locator("#spToggleAdv").click()
            over_limits = page.locator("#spAdvPanel .sp-find").evaluate(self.PLACE)
            self.assertEqual(over_programs, over_limits, f"{language}, {width} px")
            page.context.close()

    # ── what the plan looks like ─────────────────────────────────

    FILLS = (
        "() => {"
        + MEASURE
        + """
      const page = bgOf(document.getElementById('spPane')) || white;
      return [...document.querySelectorAll('#spTable tbody tr')].map((tr) => {
        const bar = tr.querySelector('.bar-of'), s = getComputedStyle(bar);
        return { says: tr.querySelector('.sp-share').textContent, word: tr.querySelector('.sp-c-fill .pill-status')?.textContent || '',
          fill: s.fill, onPage: ratio(parse(s.fill), page), onTrack: ratio(parse(s.fill), parse(s.backgroundColor)) }; });
    }"""
    )

    def test_a_fill_is_said_in_words_and_its_bar_can_be_seen(self) -> None:
        """The number and the word say it all; the bar beside them is for the eye that runs down the
        column, grey where nothing asks for attention."""
        for theme in ("light", "dark"):
            page = self._page("en", theme=theme)
            self._generate(page)
            fills = page.evaluate(self.FILLS)
            self.assertEqual([f["says"] for f in fills], [f"{r['fill_percent']}%" for r in PLAN])
            words = {"full": "Full", "underfilled": "Underfilled", "": ""}
            # A project and a slot without a course say what they are, with their name.
            full = ["" if r["off_timetable"] or r["no_course"] else r["status"] for r in PLAN]
            self.assertEqual([f["word"] for f in fills], [words[state] for state in full])
            for fill in fills:
                self.assertGreater(fill["onPage"], 1.5, f"{theme}: {fill}")
                self.assertGreater(fill["onTrack"], 1.5, f"{theme}: {fill}")
            amber = {f["fill"] for f in fills if f["word"] == "Full"}
            grey = {f["fill"] for f in fills if f["word"] != "Full"}
            self.assertEqual((len(amber), len(grey), amber & grey), (1, 1, set()), theme)
            page.context.close()

    # The figures over the plan, by row: where each name and each number stands, and whether the sign
    # stands beside the last line of its name.
    FIGURES = """() => {
      const rows = {}, box = (el) => el.getBoundingClientRect();
      for (const figure of document.querySelectorAll('#spPlanHead .fig-line > div')) {
        if (!figure.checkVisibility()) continue;
        const [name, number] = figure.children, letters = document.createRange();
        letters.selectNodeContents(name.firstChild);
        const lines = [...letters.getClientRects()], last = lines.at(-1), sign = name.querySelector('svg');
        (rows[Math.round(box(figure).top)] ||= []).push({
          name: Math.round(lines[0].top), number: Math.round(box(number).top), apart: box(number).top - last.bottom,
          beside: !sign || (box(sign).top < last.bottom && box(sign).bottom > last.top) });
      }
      return Object.values(rows);
    }"""

    def test_what_is_not_on_the_timetable_has_a_figure_like_the_others_and_says_why(self) -> None:
        for language, theme in (("en", "light"), ("ar", "dark")):
            for wide_font in (False, True):
                page = self._page(language, theme=theme, wide_font=wide_font)
                self._generate(page)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{language} {width} px{', wide fonts' if wide_font else ''}"
                    rows = page.evaluate(self.FIGURES)
                    self.assertEqual(sum(map(len, rows)), 6, f"{where}: {rows}")
                    for row in rows:
                        for part in ("name", "number"):
                            self.assertEqual(len({one[part] for one in row}), 1, f"{where}: {row}")
                        self.assertTrue(all(one["beside"] for one in row), f"{where}: {row}")
                        # A sign makes no gap under its name.
                        self.assertLess(min(one["apart"] for one in row), 4, f"{where}: {row}")
                    if width in (1440, 769, 320):
                        sign = page.locator("#spKpiOffTile .ux-info")
                        # Words that Escape put away stay away until the mouse has moved.
                        page.mouse.move(2, 2)
                        wrong = ask_the_sign(page, sign, page.locator("#spTabCourses"))
                        self.assertEqual(wrong, [], where)
                page.context.close()

    TOTALS = """() => [...document.querySelectorAll('.sp-sum-table')].filter((table) => table.checkVisibility())
      .map((table) => [...table.querySelector('[data-sum-total]').cells].map((cell) => { const s = getComputedStyle(cell);
        return [s.borderTopStyle, s.borderTopWidth, s.borderTopColor, s.color].join(' '); }))"""

    def test_the_line_over_a_total_runs_over_every_column(self) -> None:
        for language in ("en", "ar"):
            for theme in ("light", "dark"):
                page = self._page(language, theme=theme, plan=MULTI)
                self._generate(page, "AI2, DS2")
                page.locator("#spTabDepartments").click()
                (total,) = page.evaluate(self.TOTALS)
                self.assertEqual((len(total), len(set(total))), (5, 1), f"{language} {theme}")
                self.assertTrue(total[0].startswith("solid 1px"), total[0])
                page.locator("#spTabPrograms").click()
                for program in page.locator(".sp-prog > summary").all():
                    program.click()
                totals = page.evaluate(self.TOTALS)
                self.assertEqual(totals, [total, total], f"{language} {theme}")
                page.context.close()

    # Every kind of name the page has: in Arabic a letter joins the next one.
    LABELS = """() => ['.form-label', '.side-h', '.ux-tab', '.fig-line dt', '#spTable thead th',
      '#spDeptSummary thead th', '.sp-prog-count', '.sp-adv-table th', '#spTable tbody td.sp-c-demand::before']
      .map((where) => { const [selector, pseudo] = where.split('::');
        const s = getComputedStyle(document.querySelector(selector), pseudo ? `::${pseudo}` : null);
        return [where, s.letterSpacing, s.textTransform, s.fontFamily]; })"""

    def test_arabic_labels_are_words_not_spaced_letters(self) -> None:
        for width in (390, 1440):
            page = self._page("ar", width, plan=MULTI)
            self._generate(page, "AI2, DS2")
            for where, spacing, transform, font in page.evaluate(self.LABELS):
                self.assertIn(spacing, ("normal", "0px"), f"{width}px {where}")
                self.assertEqual(transform, "none", f"{width}px {where}")
                self.assertNotIn("mono", font.lower(), f"{width}px {where}")
            page.context.close()

    # Where the corner of each row's sign points: [1, 0] is right, [0, 1] down.
    SIGNS = """() => [...document.querySelectorAll('.sp-prog')].map((block) => {
      const m = new DOMMatrix(getComputedStyle(block.querySelector('summary'), '::before').transform);
      return [block.open, Math.round((m.a + m.c) / Math.SQRT2), Math.round((m.b + m.d) / Math.SQRT2)]; })"""

    def test_a_program_opens_from_the_keyboard_and_its_sign_turns(self) -> None:
        for language, onward in (("en", 1), ("ar", -1)):
            page = self._page(language, plan=MULTI)
            self._generate(page, "AI2, DS2")
            page.locator("#spTabPrograms").click()
            self.assertEqual(page.evaluate(self.SIGNS), [[False, onward, 0], [False, onward, 0]])
            page.locator(".sp-prog > summary").first.focus()
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate(self.SIGNS), [[True, 0, 1], [False, onward, 0]])
            page.keyboard.press("Space")
            self.assertEqual(page.evaluate(self.SIGNS)[0], [False, onward, 0])
            page.context.close()

    # ── the two files ────────────────────────────────────────────

    FILES = """() => ['spExport', 'spExportRosters'].map((id) => {
      const el = document.getElementById(id), box = el.getBoundingClientRect(), words = el.querySelector('span');
      return { id, off: el.disabled, left: box.left, right: box.right, top: box.top, bottom: box.bottom,
        words: words.textContent.trim(), wordsSeen: words.getBoundingClientRect().width > 2,
        inView: box.left >= -0.5 && box.right <= innerWidth + 0.5 };
    })"""

    def test_both_files_can_be_had_at_every_width(self) -> None:
        for language in ("en", "ar"):
            for wide_font in (False, True):
                page = self._page(language, wide_font=wide_font)
                self.assertEqual([b["off"] for b in page.evaluate(self.FILES)], [True, True])
                self._generate(page)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{language} {width}px{' wide font' if wide_font else ''}"
                    plan, rosters = page.evaluate(self.FILES)
                    self.assertFalse(plan["off"] or rosters["off"], where)
                    self.assertTrue(plan["inView"] and rosters["inView"], f"{where}: {plan}")
                    # Two files, two names: a phone shows their signs, and a screen reader says them.
                    self.assertNotEqual(plan["words"], rosters["words"], where)
                    self.assertEqual(plan["wordsSeen"], width > 768, where)
                    self.assertTrue(
                        plan["right"] <= rosters["left"] + 0.5
                        or rosters["right"] <= plan["left"] + 0.5,
                        f"{where}: the buttons overlap",
                    )
                page.context.close()

    def test_the_students_export_asks_its_own_endpoint_for_the_result_on_screen(self) -> None:
        """The button a user clicks reaches the roster endpoint with the plan's
        own section, and the page says nothing went wrong."""
        page = self._page("en", section="F")
        page.route(
            "**/ops/section-planning/export-rosters/",
            lambda route: route.fulfill(
                status=200,
                content_type=("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                headers={
                    "Content-Disposition": 'attachment; filename="section_rosters_1448_1_F.xlsx"'
                },
                body=b"PK\x03\x04 not a real workbook, only a download",
            ),
        )
        self._generate(page)
        with page.expect_request(lambda r: "/export-rosters/" in r.url) as sent:
            page.locator("#spExportRosters").click()
        self.assertEqual(json.loads(sent.value.post_data)["section"], "F")
        expect(page.locator("#spExportRosters")).to_be_enabled()
        expect(page.locator("#spExportRosters")).to_have_text("Export rosters")
        self.assertEqual([r for r in page.requests if "/export/" in r], [])

    # ── what is saved ────────────────────────────────────────────

    def test_a_limit_typed_in_the_plan_is_reviewed_and_saved(self) -> None:
        """For the program and the side of the plan, and only once the review is confirmed."""
        self._study_plan()
        before = limits_on_file()
        page = self._page("en", section="F")
        self._generate(page, "AI2")
        limit = page.get_by_role("textbox", name="Seat limit of AI491 for women")
        expect(limit).to_have_value("5")
        expect(page.locator("#spAdvSaveDb")).to_be_hidden()
        limit.fill("6")
        expect(page.locator("#spAdvDrafts")).to_have_text("1 unsaved change")

        review = page.locator(".dlg-backdrop")
        for answer, title in (("Keep editing", None), ("Save 1 change", "Saved 1 seat limit")):
            page.get_by_role("button", name="Save limits").click()
            expect(review.locator("tbody tr")).to_have_count(1)
            cells = review.locator("tbody td").all_inner_texts()
            self.assertEqual([cells[0].split()[0], *cells[1:]], ["AI491", "AI2", "5", "6"])
            review.get_by_role("button", name=answer).click()
            expect(review).to_have_count(0)
            if title:
                expect(page.locator("#spStatus")).to_contain_text(title)
            with live_server_paused(self.server_thread):
                saved = limits_on_file()
            self.assertEqual(saved, {**before, ("AI2", "AI491", "F"): 6 if title else 5})
        expect(page.locator("#spAdvSaveDb")).to_be_hidden()
        expect(limit).to_have_value("6")
        # The plan is still the one made with 5: its figures stand back until Generate.
        expect(page.locator('#spTable tr[data-code="AI491"]')).to_have_class("sp-was")

    # The cells of the open review that reach out of its window, or whose words reach out
    # of the cell. 1px is rounding.
    CUT = """() => {
      const body = document.querySelector('.dlg-backdrop.open .dlg-body');
      const box = body.getBoundingClientRect();
      const cut = [...body.querySelectorAll('th, td')].filter(cell => {
        const its = cell.getBoundingClientRect();
        return its.left < box.left - 1 || its.right > box.right + 1 || cell.scrollWidth > cell.clientWidth + 1;
      });
      return { cells: body.querySelectorAll('td').length, cut: cut.map(cell => cell.textContent.trim()) };
    }"""

    def _assert_reviews_are_whole(self, language: str, wide_font: bool) -> None:
        meetings = [{**change, "old": "", "new": "2x100"} for change in CHANGES]
        for path, reviews in (
            (
                "/section-planning/",
                {"limitTableHtml": CHANGES, "meetReviewHtml": {"changes": meetings}},
            ),
            ("/db-admin/", {"capReviewHtml": CHANGES}),
        ):
            page = self._page(
                language, wide_font=wide_font, path=path, role=ROLE_SUPER_ADMIN, section=None
            )
            for review, rows in reviews.items():
                page.evaluate(
                    "([name, rows]) => { dlg.confirm({ title: name, body: `${window[name](rows)}`, kind: 'warning' }); }",
                    [review, rows],
                )
                expect(page.locator(".dlg-backdrop.open .sp-limit-review")).to_be_visible()
                for width in (390, 1440):
                    page.set_viewport_size({"width": width, "height": 900})
                    where = f"{language} {review} {width}px{' wide font' if wide_font else ''}"
                    shown = page.evaluate(self.CUT)
                    self.assertGreaterEqual(shown["cells"], 8, where)
                    self.assertEqual(shown["cut"], [], where)
                page.locator(".dlg-backdrop .btn-cancel").click()
                expect(page.locator(".dlg-backdrop")).to_have_count(0)
            page.context.close()

    def test_a_review_shows_the_old_and_the_new_value_of_every_row(self) -> None:
        """Before a save, here and on DB Admin: on a phone they were outside the window."""
        for language in ("en", "ar"):
            self._assert_reviews_are_whole(language, wide_font=False)

    def test_a_review_shows_its_values_in_a_wide_font(self) -> None:
        for language in ("en", "ar"):
            self._assert_reviews_are_whole(language, wide_font=True)

    # How the list lays out right to left, and the words of a choice.
    MEETINGS = """(key) => {
      const table = document.querySelector('.sp-meet-table'), heads = [...table.querySelectorAll('thead th')];
      const row = document.querySelector(`#spMeetBody tr[data-key="${key}"]`), code = row.querySelector('bdi.cr-id');
      return {
        table: getComputedStyle(table).direction,
        courseFirst: heads[0].getBoundingClientRect().left < heads[1].getBoundingClientRect().left,
        code: [code.textContent, getComputedStyle(code).direction, getComputedStyle(code).unicodeBidi],
        chosen: row.querySelector('.meet-select').selectedOptions[0].textContent,
      };
    }"""

    def _assert_weekly_meetings(self, language: str) -> None:
        """The real list and the real review: one read, when the tab is opened; in Arabic the table
        runs right to left, a code stays as it is written and the minutes are the server's; every
        text of the review can be read; and leaving the review saves nothing."""
        saved = self._study_plan()
        for theme in ("light", "dark"):
            where = f"{language} {theme}"
            page = self._page(language, theme=theme)
            page.locator("#spProgram").fill("AI2,DS2")
            self._weekly_meetings(page)
            lists = [r for r in page.requests if "/meeting-patterns/?" in r]
            self.assertEqual(len(lists), 1, f"{where}: one read, when opened: {lists}")
            page.locator(f'tr[data-key="{STAT}"] .meet-select').select_option("standard")
            expect(page.locator("#spMeetBadge")).to_have_text("1")
            facts = page.evaluate(self.MEETINGS, MATH)
            arabic = language == "ar"
            self.assertEqual(
                facts,
                {
                    "table": "rtl" if arabic else "ltr",
                    "courseFirst": not arabic,
                    "code": ["MATH243", "ltr", "isolate"],
                    "chosen": "٢ × ١٠٠ دقيقة" if arabic else "2 × 100 min",
                },
                where,
            )
            for target in ("#spMeetSaveDb", f'tr[data-key="{MATH}"] .meet-select'):
                ring = self._tab_to(page, page.locator(target))
                self.assertTrue(ring["reached"] and ring["shown"], f"{where} {target}: {ring}")
                self.assertGreaterEqual(ring["contrast"], 3, f"{where} {target}: {ring}")

            with page.expect_response(lambda r: "/meeting-patterns/save/" in r.url) as sent:
                page.locator("#spMeetSaveDb").click()
            self.assertTrue(json.loads(sent.value.request.post_data)["dry_run"], where)
            # STAT103 for both programs on screen: AI2 had 2 × 100 and DS2 nothing.
            expect(page.locator(".dlg-backdrop.open .sp-meet-review tbody tr")).to_have_count(2)
            texts = page.evaluate(CONTRASTS, ".dlg-backdrop .dlg-body")
            self.assertGreater(len(texts), 10, f"{where}: {texts}")
            self.assertEqual([t for t in texts if (t[1] or 0) < 4.5], [], where)
            page.locator(".dlg-backdrop .btn-cancel").click()
            expect(page.locator(".dlg-backdrop")).to_have_count(0)
            posts = [r for r in page.requests if r.startswith("POST") and "/save/" in r]
            self.assertEqual(len(posts), 1, f"{where}: only the review: {posts}")
            with live_server_paused(self.server_thread):
                self.assertEqual(self._meetings(), saved, f"{where}: nothing was written")
            page.context.close()

    def test_the_weekly_meetings_are_read_reviewed_and_left(self) -> None:
        self._assert_weekly_meetings("en")

    def test_the_weekly_meetings_run_right_to_left_in_arabic(self) -> None:
        self._assert_weekly_meetings("ar")
