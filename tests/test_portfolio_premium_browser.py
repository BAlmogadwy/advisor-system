"""The advisor portfolio's 2026-11 review, in a real browser.

Each test is one defect the live screen showed:

* "High risk" counted 3 students and opened an empty list: two rules under one
  word;
* the picker printed "40 — null (CS2,IS2)", and wrote advisor names into
  ``innerHTML`` unescaped;
* "View (3)" and "3:13:55 AM" inside the Arabic page;
* (2026-12-22) every header sorting by the column before its own, and only the
  fifty rows drawn; status, GPA and risk missing on a phone; the close button
  standing on a long name; an academic warning said nowhere in the list;
* a spread of the GPA drawn for a roster with no GPA;
* the advisor and the count said three times.

The roster and advisor list are served by ``page.route``, so each test controls
exactly the numbers it asserts on.
"""

from __future__ import annotations

import json
import os
import re

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.contrib.auth.models import Group, User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client
from django.urls import reverse

from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    set_user_scope,
)
from tests.test_exam_rosters_browser import WIDE_FONT

playwright = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright.sync_playwright

ADVISER_ID = "A77"

STUDENTS = [
    # high risk (score), healthy GPA
    {"student_id": 990001, "name": "HIGH RISK", "risk_score": 9.0, "gpa": 3.2},
    # low GPA, low risk score
    {"student_id": 990002, "name": "LOW GPA", "risk_score": 2.0, "gpa": 1.4},
    # no GPA, a high-priority course missing
    {
        "student_id": 990003,
        "name": "HP MISSING",
        "risk_score": 0.0,
        "gpa": None,
        "has_high_priority_missing": True,
        "high_priority_missing_courses": [{"course_code": "CS101", "score": 1.0}],
    },
]


def _roster(students, distribution):
    items = []
    for s in students:
        items.append(
            {
                "program": "AI",
                "section": "M",
                "status": "ACTIVE",
                "needs_attention": False,
                "attention_reasons": [],
                "has_high_priority_missing": False,
                "high_priority_missing_courses": [],
                "current_term_registered_hours": 12,
                **s,
            }
        )
    return {
        "advisor": {"advisor_id": ADVISER_ID, "full_name": "Dr Seventy Seven"},
        "advisor_id": ADVISER_ID,
        "mapping_ready": True,
        "count": len(items),
        "items": items,
        "summary": {
            "student_count": len(items),
            "needs_attention_count": 0,
            "very_high_risk_count": sum(1 for s in items if s["risk_score"] >= 8),
            "high_priority_missing_count": sum(1 for s in items if s["has_high_priority_missing"]),
            "gpa_distribution": distribution,
            "program_breakdown": {"AI": len(items)},
            "current_term_registered_hours_total": 12 * len(items),
        },
    }


ADVISERS = [{"advisor_id": ADVISER_ID, "full_name": "Dr Seventy Seven", "department": "AI"}]

# What stands where, and what the line of a phone's bar holds.
PLACE = r"""(wanted) => Object.fromEntries(wanted.map((sel) => {
  const el = document.querySelector(sel), r = el.getBoundingClientRect();
  return [sel, { top: r.top, bottom: r.bottom, left: r.left, right: r.right }];
}))"""


class PortfolioPremiumBrowserTests(StaticLiveServerTestCase):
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

    def _page(
        self,
        *,
        super_admin=False,
        lang="en",
        roster=None,
        advisors=None,
        width=1440,
        wide_font=False,
    ):
        ensure_role_groups()
        username = "boss" if super_admin else "adv"
        # a test may open the page more than once (one per language)
        user = User.objects.filter(username=username).first() or User.objects.create_user(
            username=username, password="x", is_staff=True
        )
        if super_admin:
            user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
        else:
            user.groups.add(Group.objects.get(name=ROLE_ADVISOR))
        set_user_scope(user.id, advisor_id="" if super_admin else ADVISER_ID)
        client = Client()
        client.force_login(user)
        context = self.browser.new_context(viewport={"width": width, "height": 900})
        self.addCleanup(context.close)
        if wide_font:
            # A CI machine without the design's fonts renders wider ones.
            context.add_init_script(WIDE_FONT)
        context.add_cookies(
            [
                {
                    "name": "sessionid",
                    "value": client.cookies["sessionid"].value,
                    "url": self.live_server_url,
                },
                {"name": "advisor_language", "value": lang, "url": self.live_server_url},
            ]
        )
        page = context.new_page()
        if roster is not None:
            page.route(
                re.compile(r".*/report/students-by-advisor/.*"),
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(roster)
                ),
            )
        if advisors is not None:
            page.route(
                re.compile(r".*/report/advisors/$"),
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"count": len(advisors), "items": advisors}),
                ),
            )
        page.goto(f"{self.live_server_url}{reverse('advisor_portfolio_page')}")
        page.wait_for_load_state("networkidle")
        return page

    def _loaded(self, page):
        page.wait_for_selector("#apTable tbody tr[data-sid]", timeout=15_000)

    def _row_ids(self, page):
        return page.eval_on_selector_all(
            "#apTable tbody tr[data-sid]", "rows => rows.map(r => Number(r.dataset.sid))"
        )

    def _counts(self, page):
        return page.eval_on_selector_all(
            "#apFilters .ux-tab",
            "tabs => Object.fromEntries(tabs.map(t => [t.dataset.focus,"
            " t.querySelector('.ux-tab-count').textContent]))",
        )

    def test_each_tab_opens_exactly_the_students_it_counts(self):
        """High risk is the score, from 8 on; a GPA below 2.0 is a list of its own."""
        students = [
            *STUDENTS,
            {"student_id": 990004, "name": "NO HOURS", "risk_score": 7.9, "gpa": 2.0,
             "current_term_registered_hours": 0, "needs_attention": True},
        ]  # fmt: skip
        page = self._page(roster=_roster(students, [1, 1, 1, 0]))
        self._loaded(page)
        lists = {
            "all": [990001, 990002, 990003, 990004],
            "attention": [990004],
            "highrisk": [990001],
            "risk": [990002],
            "missing": [990003],
            "zerohours": [990004],
        }
        assert self._counts(page) == {focus: str(len(ids)) for focus, ids in lists.items()}
        for focus, ids in lists.items():
            tab = f'#apFilters [data-focus="{focus}"]'
            page.click(tab)
            assert sorted(self._row_ids(page)) == ids, focus
            pressed = page.locator('#apFilters [aria-pressed="true"]')
            assert pressed.count() == 1 and pressed.get_attribute("data-focus") == focus
        names = page.eval_on_selector_all(
            "#apFilters .ux-tab", "tabs => tabs.map(t => t.firstChild.textContent)"
        )
        assert names[2:4] == ["High risk", "GPA below 2.0"], names

    def test_the_picker_escapes_names_and_never_prints_a_placeholder(self):
        page = self._page(
            super_admin=True,
            roster=_roster(STUDENTS, [1, 0, 1, 0]),
            advisors=[
                {
                    "advisor_id": "A1",
                    "full_name": "<img src=x onerror=window.__xss=1>",
                    "department": "AI",
                },
                {"advisor_id": "40", "full_name": "", "department": "CS2,IS2"},
            ],
        )
        names = "els => els.map(e => e.textContent.trim())"
        page.wait_for_selector("#apAdvisorTable a", timeout=15_000)
        expected = ["<img src=x onerror=window.__xss=1>", "No name on record"]
        assert page.eval_on_selector_all("#apAdvisorTable a", names) == expected

        page.locator("#apAdvisorTable a").first.click()
        self._loaded(page)
        assert page.input_value("#apAdvisorPicker") == expected[0]
        page.click("#apAdvisorPicker")
        assert page.eval_on_selector_all("#apAdvisorResults strong", names) == expected
        assert "CS2, IS2" in page.inner_text("#apAdvisorResults")
        images = "#apAdvisorTable img, #apAdvisorBar img"
        assert page.locator(images).count() == 0
        assert page.evaluate("() => window.__xss") is None

    def test_the_arabic_page_carries_no_english_view_or_am_pm(self):
        page = self._page(lang="ar", roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        # The missing course is named in the row; there is no "View (1)" to open.
        assert "CS101" in page.inner_text('#apTable tr[data-sid="990003"]')
        assert "View" not in page.inner_text("main")
        assert not re.search(r"\b[AP]M\b", page.inner_text("main"))

    def test_the_foot_says_how_the_gpa_is_spread(self):
        for lang, said in (
            ("en", ["GPA", "below 2: 1", "2–3: 0", "3–3.5: 1", "3.5 and up: 0", "Average 2.30"]),
            ("ar", ["المعدل", "أقل من 2: 1", "2–3: 0", "3–3.5: 1", "3.5 فأكثر: 0", "المتوسط 2.30"]),
        ):
            page = self._page(lang=lang, roster=_roster(STUDENTS, [1, 0, 1, 0]))
            self._loaded(page)
            pieces = page.eval_on_selector_all(
                "#apSpread > span", "all => all.map(one => one.textContent)"
            )
            assert pieces == said
            page.context.close()

    def test_a_roster_without_gpas_says_so(self):
        no_gpa = [{**s, "gpa": None} for s in STUDENTS]
        page = self._page(roster=_roster(no_gpa, [0, 0, 0, 0]))
        self._loaded(page)
        assert page.inner_text("#apSpread").strip() == "No GPA data yet"

    def test_a_search_narrows_the_counts_as_it_narrows_the_list(self):
        """Review finding: the counts ignored the search box, so with a search
        for a low-GPA student "High risk 1" opened an empty list."""
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        page.fill("#apSearch", "LOW GPA")
        page.wait_for_function(
            "() => document.querySelectorAll('#apTable tbody tr[data-sid]').length === 1"
        )
        counts = self._counts(page)
        assert (counts["all"], counts["highrisk"], counts["risk"]) == ("1", "0", "1")
        assert page.inner_text("#apSpread b >> nth=0") == "1"

    # ── What stands where ──────────────────────────────────────────────────

    def _chosen(self, *, lang="en", width=1440, wide_font=False):
        """A super admin's page with the adviser chosen from the directory."""
        page = self._page(
            super_admin=True,
            lang=lang,
            width=width,
            wide_font=wide_font,
            advisors=ADVISERS,
            roster=_roster(STUDENTS, [1, 0, 1, 0]),
        )
        page.click("#apAdvisorTable a")
        self._loaded(page)
        return page

    def test_the_top_says_each_thing_once(self):
        """The advisor is said by the picker, the count by the tab of them all."""
        page = self._chosen()
        assert page.inner_text("h1") == "Students"
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"
        assert "Dr Seventy Seven" not in page.inner_text("main")
        assert self._counts(page)["all"] == "3"
        assert not re.search(r"\b3 students\b", page.inner_text("main"))

    def test_the_bar_the_tabs_and_the_student_beside_the_list(self):
        page = self._chosen()
        bar = ["#apAllAdvisors", "#apAdvisorPicker", "#apSearch", "#apProgramFilter", "#apCopyIds",
               "#apCsvLink"]  # fmt: skip
        at = page.evaluate(PLACE, [*bar, "#apFilters", "#apTable", "#apSide", "#apSpread"])
        # One line, in this order; under it the tabs, the list and its foot, and beside it the student.
        middles = [(at[one]["top"] + at[one]["bottom"]) / 2 for one in bar]
        assert max(middles) - min(middles) < 2, middles
        assert all(at[a]["right"] <= at[b]["left"] for a, b in zip(bar, bar[1:], strict=False)), at
        assert at["#apFilters"]["top"] >= max(at[one]["bottom"] for one in bar)
        assert at["#apTable"]["top"] >= at["#apFilters"]["bottom"] - 1
        assert at["#apSpread"]["top"] > at["#apTable"]["bottom"]
        assert abs(at["#apSide"]["left"] - at["#apTable"]["right"]) < 2
        assert at["#apSide"]["right"] == 1440

    def test_on_a_phone_the_picker_takes_a_line_and_the_program_stands_with_the_tabs(self):
        for lang in ("en", "ar"):
            page = self._chosen(width=390, lang=lang)
            signs = ["#apAllAdvisors", "#apFind .fb-search", "#apCopyMore", "#apCsvLink"]
            at = page.evaluate(
                PLACE, [*signs, "#apAdvisorBar .fb-search", "#apFilters", "#apProgram"]
            )
            tops = [(at[one]["top"] + at[one]["bottom"]) / 2 for one in signs]
            assert max(tops) - min(tops) < 2, (lang, tops)
            assert all(at[one]["bottom"] - at[one]["top"] >= 44 for one in signs), (lang, at)
            picker = at["#apAdvisorBar .fb-search"]
            assert picker["right"] - picker["left"] == 390 - 2 * 16, (lang, picker)
            assert picker["top"] >= max(at[one]["bottom"] for one in signs) - 1, lang
            assert at["#apProgram"]["top"] >= at["#apFilters"]["bottom"] - 1, lang
            assert page.evaluate("() => document.documentElement.scrollWidth") <= 390
            page.context.close()

    def test_what_is_missing_has_one_name_everywhere(self):
        """The tab, the head of the column and the word on a phone."""
        for lang, tab, column, word in (
            ("en", "Missing courses", "Missing courses", "Missing"),
            ("ar", "مقررات ناقصة", "المقررات الناقصة", "ناقصة"),
        ):
            page = self._chosen(lang=lang)
            said = page.evaluate(
                """() => [document.querySelector('#apFilters [data-focus="missing"]').firstChild.textContent,
                  document.querySelector('#apTable th[data-sort-key="missing"]').textContent,
                  document.querySelector('#apTable td[data-label].ap-miss').dataset.label]"""
            )
            assert said == [tab, column, word], said
            page.context.close()

    # ── The directory, the picker, the roster (2026-12-22) ─────────────────

    def _many(self, n=120):
        """More than two pages, every GPA different, in no order."""
        return [
            {
                "student_id": 970000 + i,
                "name": f"STUDENT {i:03d}",
                "gpa": round(1 + ((i * 37) % n) * 0.03, 2),
                "risk_score": float((i * 7) % 10),
            }
            for i in range(n)
        ]

    def _column(self, page, index):
        return page.eval_on_selector_all(
            f"#apTable tbody tr[data-sid] td:nth-child({index})",
            "cells => cells.map(c => c.textContent.trim())",
        )

    def test_a_header_sorts_the_whole_roster_by_its_own_column(self):
        """Every header sorted by the column before its own (the checkbox column
        has no sorter), and only the fifty rows on the page."""
        students = self._many()
        page = self._page(roster=_roster(students, [1, 1, 1, 1]))
        self._loaded(page)
        gpas = sorted(s["gpa"] for s in students)
        header = '#apTable th[data-sort-key="gpa"]'

        page.click(header)
        assert page.get_attribute(header, "aria-sort") == "ascending"
        assert [float(g) for g in self._column(page, 6)] == gpas[:50]
        page.click("#apPagination .pg-btn:has-text('2')")
        assert [float(g) for g in self._column(page, 6)] == gpas[50:100]

        page.click(header)
        assert page.get_attribute(header, "aria-sort") == "descending"
        assert [float(g) for g in self._column(page, 6)] == gpas[::-1][:50]

        page.click('#apTable th[data-sort-key="name"]')
        assert self._column(page, 3) == [f"STUDENT {i:03d}" for i in range(50)]
        assert page.get_attribute(header, "aria-sort") == "none"

    def test_the_sort_arrow_stays_true_under_a_filter(self):
        """A filter put the rows back in the opening order and left the arrow
        pointing at the column they were no longer sorted by."""
        students = self._many()
        page = self._page(roster=_roster(students, [1, 1, 1, 1]))
        self._loaded(page)
        header = '#apTable th[data-sort-key="gpa"]'
        page.click(header)
        page.click(header)
        page.click('#apFilters [data-focus="highrisk"]')
        risky = sorted((s["gpa"] for s in students if s["risk_score"] >= 8), reverse=True)
        assert [float(g) for g in self._column(page, 6)] == risky
        assert page.get_attribute(header, "aria-sort") == "descending"

    def test_a_student_without_a_gpa_sorts_last_both_ways(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        header = '#apTable th[data-sort-key="gpa"]'
        page.click(header)
        assert self._row_ids(page) == [990002, 990001, 990003]
        page.click(header)
        assert self._row_ids(page) == [990001, 990002, 990003]

    def test_the_registrars_warning_is_said_in_the_list(self):
        """An academic warning was said of the open student only: the row said "Attention"."""
        students = [
            {**STUDENTS[0], "status": "ACTIVE WITH  ACADEMIC WARNING 1", "needs_attention": True},
            {
                **STUDENTS[1],
                "status": "GRADUATION EXPECTED",
                "needs_attention": True,
                "attention_reasons": ["low_gpa"],
            },
            {**STUDENTS[2], "status": "EXCUSED WITHDRAWN"},
        ]
        for lang, words in (
            ("en", ["Warning 1", "Low GPA", "Excused withdrawn"]),
            ("ar", ["إنذار 1", "المعدل منخفض", "Excused withdrawn"]),
        ):
            page = self._page(lang=lang, roster=_roster(students, [1, 0, 1, 0]))
            self._loaded(page)
            page.click('#apTable th[data-sort-key="status"]')
            assert self._column(page, 5) == words
            tones = page.eval_on_selector_all(
                "#apTable tbody tr[data-sid] td:nth-child(5) .pill-status",
                "els => els.map(e => e.classList[1])",
            )
            assert tones == ["pill-r", "pill-r", "pill-muted"], tones
            # The open student says it whole, and a standing of the registrar's only once.
            page.click('#apTable tr[data-sid="990001"] .ap-name')
            whole = {"en": "Academic warning 1", "ar": "إنذار أكاديمي 1"}[lang]
            assert page.inner_text("#apWhoState") == whole
            assert not page.is_visible("#apFactStanding")
            page.click('#apTable tr[data-sid="990002"] .ap-name')
            expected = {"en": "Graduation expected", "ar": "متوقع تخرجه"}[lang]
            assert page.inner_text("#apFactStanding dd") == expected
            page.context.close()

    def test_why_a_student_needs_attention_is_said_by_what_weighs_most(self):
        students = [
            {
                **STUDENTS[0],
                "needs_attention": True,
                "attention_reasons": reasons,
                "student_id": sid,
            }
            for sid, reasons in (
                (990011, ["zero_current_term_hours", "low_gpa", "high_priority_missing"]),
                (990012, ["high_priority_missing", "zero_current_term_hours"]),
                (990013, ["high_priority_missing"]),
            )
        ]
        for lang, words in (
            ("en", ["Low GPA", "No hours", "Behind"]),
            ("ar", ["المعدل منخفض", "بلا ساعات", "متأخر عن الخطة"]),
        ):
            page = self._page(lang=lang, roster=_roster(students, [0, 0, 3, 0]))
            self._loaded(page)
            page.click('#apTable th[data-sort-key="id"]')
            assert self._column(page, 5) == words
            page.context.close()

    def test_a_row_on_a_phone_says_every_column(self):
        """Status, GPA and risk were display:none under 769px, and so was the
        message of an empty table."""
        page = self._chosen(width=390)
        for width in (390, 600):
            page.set_viewport_size({"width": width, "height": 900})
            shown = page.eval_on_selector_all(
                '#apTable tr[data-sid="990002"] td',
                """cells => cells.filter(c => c.getClientRects().length)
                    .map(c => [c.dataset.label || '', c.innerText.trim()])""",
            )
            assert shown == [
                ["", "990002"],
                ["", "LOW GPA"],
                ["", "AI"],
                ["", "Active"],
                ["GPA", "1.40"],
                ["Risk", "2.0"],
                ["Hours", "12"],
            ], (width, shown)
            # What is missing is said where something is.
            assert "Missing" in page.eval_on_selector(
                '#apTable tr[data-sid="990003"] .ap-miss',
                "cell => getComputedStyle(cell, '::before').content.replace('attr(data-label)', cell.dataset.label)",
            )
            assert page.inner_text('#apTable tr[data-sid="990003"] .ap-miss') == "CS101"
            assert not page.is_visible("#apTable thead"), width
            assert page.evaluate("() => document.documentElement.scrollWidth") <= width
        # A small tablet has room for the table: the program alone has no column there.
        for width in (700, 768):
            page.set_viewport_size({"width": width, "height": 844})
            heads = page.eval_on_selector_all(
                "#apTable th",
                "all => all.filter(th => th.offsetWidth).map(th => th.dataset.sortKey || 'tick')",
            )
            expected = ["tick", "id", "name", "status", "gpa", "risk", "hours", "missing"]
            assert heads[:8] == expected, (width, heads)
            assert page.evaluate("() => document.documentElement.scrollWidth") <= width
        page.fill("#apSearch", "nobody by this name")
        page.wait_for_selector("#apTable .empty-title", timeout=10_000)
        assert page.is_visible("#apTable .empty-title")

    def test_a_long_name_never_runs_under_the_close_button(self):
        long_name = "ABDULRAHMAN MOHAMMED ABDULAZIZ ALMOTAIRI ALHARBI"
        roster = _roster([{**STUDENTS[0], "name": long_name}], [0, 0, 1, 0])
        for lang, width in (("en", 1366), ("en", 390), ("ar", 390)):
            page = self._page(lang=lang, width=width, roster=roster, wide_font=True)
            self._loaded(page)
            page.click("#apTable tr[data-sid] .ap-name")
            page.wait_for_selector("#apWho", state="visible")
            place = "#apSide" if width > 1024 else "#apSheet"
            overlap = page.evaluate(
                """(place) => { const g = document.createRange();
                  g.selectNodeContents(document.querySelector(`${place} #apWho`));
                  const c = document.querySelector(`${place} .beside-close`).getBoundingClientRect();
                  return [...g.getClientRects()].some(t => t.right > c.left && t.left < c.right
                    && t.bottom > c.top && t.top < c.bottom); }""",
                place,
            )
            assert not overlap, (lang, width)
            assert page.inner_text("#apWho") == long_name
            page.context.close()

    def test_a_student_row_opens_from_the_keyboard(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        page.focus('#apTable tr[data-sid="990002"]')
        page.keyboard.press("Enter")
        assert page.inner_text("#apSide #apWho") == "LOW GPA"
        page.keyboard.press("Escape")
        page.wait_for_selector("#apSide", state="hidden")
        assert page.evaluate("() => document.activeElement.dataset.sid") == "990002"
        # A tick selects a student; it does not open them.
        page.click('#apTable tr[data-sid="990002"] .tick')
        assert not page.is_visible("#apSide")
        assert page.evaluate("() => [...batchSelected]") == ["990002"]

    def test_copy_high_risk_is_offered_only_when_there_is_somebody_to_copy(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        page.context.grant_permissions(
            ["clipboard-read", "clipboard-write"], origin=self.live_server_url
        )
        self._loaded(page)
        # Of the whole roster, whatever the list shows.
        page.click('#apFilters [data-focus="risk"]')
        page.click("#apCopyMore")
        page.click("#apCopyHighRisk")
        page.wait_for_selector(".ux-toast")
        assert page.evaluate("() => navigator.clipboard.readText()") == "990001"
        page.context.close()
        page = self._page(roster=_roster(STUDENTS[1:], [1, 0, 0, 0]))
        self._loaded(page)
        assert not page.is_visible("#apCopyMore")

    THREE = [
        {
            "advisor_id": "A1",
            "full_name": "أحمد رضا",
            "department": "AI",
            "student_count": 30,
            "avg_gpa": 3.5,
            "low_gpa_count": 2,
            "academic_warning_count": 0,
        },
        {
            "advisor_id": "A2",
            "full_name": "سارة خالد",
            "department": "CS,CS2",
            "student_count": 9,
            "avg_gpa": None,
            "low_gpa_count": 0,
            "academic_warning_count": 0,
        },
        {
            "advisor_id": ADVISER_ID,
            "full_name": "Dr Seventy Seven",
            "department": "IS",
            "student_count": 100,
            "avg_gpa": 2.75,
            "low_gpa_count": 11,
            "academic_warning_count": 4,
        },
    ]

    def _directory(self):
        page = self._page(
            super_admin=True, advisors=self.THREE, roster=_roster(STUDENTS, [1, 0, 1, 0])
        )
        page.wait_for_selector("#apAdvisorTable a", timeout=15_000)
        return page

    def _listed(self, page):
        return page.eval_on_selector_all(
            "#apAdvisorTable tr[data-advisor]:not([hidden])",
            "rows => rows.map(r => r.dataset.advisor)",
        )

    def test_the_directory_sorts_and_searches_the_advisers(self):
        page = self._directory()
        assert page.inner_text("#apDirectoryCount") == "3 advisors, 139 students"
        page.click("#apAdvisorTable th:nth-child(3)")
        assert self._listed(page) == ["A2", "A1", ADVISER_ID]
        page.click("#apAdvisorTable th:nth-child(4)")
        assert self._listed(page) == [ADVISER_ID, "A1", "A2"], "no average is not a low one"

        # Typed without the hamza; the order the list was sorted in survives.
        page.fill("#apDirectorySearch", "احمد")
        assert self._listed(page) == ["A1"]
        page.fill("#apDirectorySearch", "cs2")
        assert self._listed(page) == ["A2"]
        assert page.inner_text("#apDirectoryCount") == "1 advisor, 9 students"
        page.fill("#apDirectorySearch", "zzz")
        assert self._listed(page) == []
        assert page.is_visible("#apAdvisorTable .empty-title")
        page.fill("#apDirectorySearch", "")
        assert self._listed(page) == [ADVISER_ID, "A1", "A2"]

    def test_an_adviser_has_an_address_and_back_returns_to_the_directory(self):
        page = self._directory()
        page.click(f'#apAdvisorTable tr[data-advisor="{ADVISER_ID}"] a')
        self._loaded(page)
        assert page.url.endswith(f"?advisor_id={ADVISER_ID}")
        assert not page.is_visible("#apAdvisorTable")

        page.go_back()
        page.wait_for_selector("#apAdvisorTable", state="visible")
        assert page.inner_text("h1") == "Advisor Portfolio"
        assert not page.is_visible("#apAdvisorPicker") and not page.is_visible("#apTable")
        page.go_forward()
        self._loaded(page)
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"

        page.reload()
        self._loaded(page)
        page.click("#apAllAdvisors")
        assert page.is_visible("#apAdvisorTable") and "advisor_id" not in page.url

    def test_the_picker_is_searched_and_driven_from_the_keyboard(self):
        page = self._directory()
        page.click(f'#apAdvisorTable tr[data-advisor="{ADVISER_ID}"] a')
        self._loaded(page)
        picker = "#apAdvisorPicker"
        page.click(picker)
        assert page.get_attribute(picker, "aria-expanded") == "true"
        # It opens on whoever is on the screen.
        assert "Dr Seventy Seven" in page.inner_text("#apAdvisorResults .is-active")

        page.fill(picker, "احمد")
        assert page.locator("#apAdvisorResults [role=option]").count() == 1
        page.keyboard.press("Escape")
        assert page.input_value(picker) == "Dr Seventy Seven"
        assert not page.is_visible("#apAdvisorResults")

        page.fill(picker, "zzz")
        assert page.inner_text("#apAdvisorResults").strip() == "No advisor matches"
        page.keyboard.press("Enter")
        assert page.url.endswith(f"?advisor_id={ADVISER_ID}")

        page.fill(picker, "a")
        page.keyboard.press("ArrowDown")
        active = page.get_attribute(picker, "aria-activedescendant")
        assert page.get_attribute(f"#{active}", "aria-selected") == "true"
        page.fill(picker, "خالد")
        page.keyboard.press("Enter")
        page.wait_for_url("**/?advisor_id=A2")
        self._loaded(page)
        assert page.input_value(picker) == "سارة خالد"
        # Typing on starts a new search; it does not add to the name just chosen.
        page.keyboard.type("seventy")
        assert page.input_value(picker) == "seventy"
        page.click("#apAdvisorResults [role=option]")
        page.wait_for_url(f"**/?advisor_id={ADVISER_ID}")
        assert page.evaluate("() => document.activeElement.id") != "apAdvisorPicker"

    def test_the_next_adviser_opens_whole(self):
        """Not under the search, the filter or the sort of the one before."""
        page = self._directory()
        page.click(f'#apAdvisorTable tr[data-advisor="{ADVISER_ID}"] a')
        self._loaded(page)
        page.click('#apTable th[data-sort-key="gpa"]')
        page.click('#apTable th[data-sort-key="gpa"]')
        page.click('#apFilters [data-focus="highrisk"]')
        page.fill("#apSearch", "HIGH")
        page.click("#apAllAdvisors")
        page.click('#apAdvisorTable tr[data-advisor="A1"] a')
        self._loaded(page)
        assert self._row_ids(page) == [990002, 990001, 990003], "still highest GPA first"
        assert page.input_value("#apSearch") == ""
        assert page.get_attribute('#apTable th[data-sort-key="gpa"]', "aria-sort") == "none"
        assert page.get_attribute('#apFilters [data-focus="all"]', "aria-pressed") == "true"

    def test_a_roster_that_fails_leaves_no_way_to_export_the_last_one(self):
        """The CSV link kept the previous adviser's address, under the name of
        the one whose roster had not come."""
        page = self._directory()
        page.click(f'#apAdvisorTable tr[data-advisor="{ADVISER_ID}"] a')
        self._loaded(page)
        assert f"advisor_id={ADVISER_ID}" in page.get_attribute("#apCsvLink", "href")
        page.evaluate("() => { document.querySelector('#apTruncatedNote').hidden = false; }")

        page.unroute(re.compile(r".*/report/students-by-advisor/.*"))
        page.route(
            re.compile(r".*/report/students-by-advisor/.*"),
            lambda route: route.fulfill(
                status=403, content_type="application/json", body='{"error": "not yours"}'
            ),
        )
        page.fill("#apAdvisorPicker", "خالد")
        page.keyboard.press("Enter")
        page.wait_for_selector("#apTable .empty-hint:has-text('not yours')")
        assert page.input_value("#apAdvisorPicker") == "سارة خالد"
        side = page.eval_on_selector(
            "#apAdvisorPicker", "field => getComputedStyle(field).textAlign"
        )
        assert side == "left", "an Arabic name stands at the far end of its field"
        assert page.get_attribute("#apCsvLink", "href") == "#"
        assert not page.is_visible("#apTruncatedNote")
        # Nor are the last roster's counts left on the tabs, nor one of its students open.
        assert set(self._counts(page).values()) == {""}
        assert not page.is_visible("#apCopyMore") and not page.is_visible("#apFoot")
        assert not page.is_visible("#apSide")

    def test_an_empty_list_says_why_it_is_empty(self):
        """Nobody to list is not a search that found nobody."""
        page = self._page(super_admin=True, advisors=[])
        page.wait_for_selector("#apAdvisorTable .empty-title")
        assert page.inner_text("#apAdvisorTable .empty-title") == "No advisors to show"
        page.context.close()

        for advisor, words, named in (
            (
                {"advisor_id": "A2", "full_name": "سارة خالد"},
                "No students are assigned to this advisor",
                "سارة خالد",
            ),
            (None, "Advisor not found", ""),
        ):
            empty = {**_roster([], [0, 0, 0, 0]), "advisor": advisor}
            page = self._page(super_admin=True, advisors=self.THREE[:1], roster=empty)
            page.goto(f"{self.live_server_url}{reverse('advisor_portfolio_page')}?advisor_id=A2")
            page.wait_for_selector(f"#apTable .empty-title:has-text('{words}')")
            assert page.input_value("#apAdvisorPicker") == named
            page.context.close()

    def test_a_filter_never_speaks_for_a_list_that_has_not_come(self):
        """Typing in a search box, or pressing a tab, painted "nobody assigned"
        over the loading and the error message: a claim about a list the page
        did not have."""
        page = self._directory()
        # One roster arrives first: the next one starts from nothing all the same.
        page.click(f'#apAdvisorTable tr[data-advisor="{ADVISER_ID}"] a')
        self._loaded(page)
        page.click("#apAllAdvisors")
        page.unroute(re.compile(r".*/report/students-by-advisor/.*"))
        page.route(
            re.compile(r".*/report/students-by-advisor/.*"),
            lambda route: route.fulfill(
                status=403, content_type="application/json", body='{"error": "not yours"}'
            ),
        )
        page.click('#apAdvisorTable tr[data-advisor="A1"] a')
        page.wait_for_selector("#apTable .empty-hint:has-text('not yours')")
        page.click('#apFilters [data-focus="risk"]')
        page.fill("#apSearch", "somebody")
        page.wait_for_timeout(600)  # past the search box's own delay
        page.click('#apTable th[data-sort-key="gpa"]')
        assert "not yours" in page.inner_text("#apTable tbody")

        # The directory likewise, while its answer is still on the way.
        page.evaluate("() => { advisorsLoaded = false; advisors = []; }")
        page.evaluate("() => showTableState('apAdvisorTable', 'clock', T.loadingAdvisors)")
        page.click("#apAllAdvisors")
        page.fill("#apDirectorySearch", "x")
        assert page.inner_text("#apAdvisorTable tbody").strip() == "Loading advisors…"

    def test_a_search_typed_while_the_roster_loads_is_kept_for_it(self):
        held = []
        page = self._directory()
        page.unroute(re.compile(r".*/report/students-by-advisor/.*"))
        page.route(
            re.compile(r".*/report/students-by-advisor/.*"), lambda route: held.append(route)
        )
        page.click('#apAdvisorTable tr[data-advisor="A1"] a')
        page.wait_for_selector("#apTable .empty-title:has-text('Loading')")
        page.fill("#apSearch", "LOW")
        page.wait_for_timeout(600)
        assert "Loading" in page.inner_text("#apTable tbody")
        held[0].fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(_roster(STUDENTS, [1, 0, 1, 0])),
        )
        self._loaded(page)
        assert self._row_ids(page) == [990002]

    def _open_link(self, page, held, *, hold):
        """A link straight to one adviser, with one of its two answers held back."""
        page.unroute(re.compile(hold))
        page.route(re.compile(hold), lambda route: held.append(route))
        page.goto(
            f"{self.live_server_url}{reverse('advisor_portfolio_page')}?advisor_id={ADVISER_ID}"
        )
        for _ in range(500):
            if held:
                return
            page.wait_for_timeout(20)
        raise AssertionError(f"never asked for {hold}")

    def test_a_link_to_an_adviser_does_not_wait_for_the_list_of_advisers(self):
        """The directory was drawn until every adviser had loaded; on a slow
        line the link opened the wrong screen first."""
        held = []
        page = self._directory()
        self._open_link(page, held, hold=r".*/report/advisors/$")
        # Right from the start, with no answer in: one adviser, not the list.
        assert page.is_visible("#apAdvisorPicker") and page.is_visible("#apFilters")
        assert not page.is_visible("#apAdvisorTable")

        self._loaded(page)
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"
        # Nothing to pick from yet: the field cannot be asked, so it cannot
        # answer "no advisor matches".
        assert page.is_disabled("#apAdvisorPicker")
        page.fill("#apSearch", "LOW")
        page.wait_for_function(
            "() => document.querySelectorAll('#apTable tr[data-sid]').length === 1"
        )

        held[0].fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"count": len(self.THREE), "items": self.THREE}),
        )
        page.wait_for_selector("#apAdvisorPicker:enabled")
        # The list's arrival touches nothing already on the screen.
        assert self._row_ids(page) == [990002] and page.input_value("#apSearch") == "LOW"
        page.click("#apAdvisorPicker")
        assert page.locator("#apAdvisorResults [role=option]").count() == 3
        page.click("#apAllAdvisors")
        assert len(self._listed(page)) == 3

    def test_the_list_names_the_adviser_whose_students_are_still_loading(self):
        held, lists = [], []
        page = self._directory()
        page.unroute(re.compile(r".*/report/advisors/$"))
        page.route(re.compile(r".*/report/advisors/$"), lambda route: lists.append(route))
        self._open_link(page, held, hold=r".*/report/students-by-advisor/.*")
        # Nobody has named the adviser yet: no bare id stands in for the name.
        assert page.input_value("#apAdvisorPicker") == ""
        lists[0].fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"count": len(self.THREE), "items": self.THREE}),
        )
        page.wait_for_selector("#apAdvisorPicker:enabled")
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"
        assert page.inner_text("#apTable tbody").strip() == "Loading students…"

    def test_an_adviser_nobody_names_is_shown_by_id_whichever_answer_is_first(self):
        """Students can carry an adviser id that no adviser record has."""
        unnamed = {**_roster(STUDENTS, [1, 0, 1, 0]), "advisor": None}
        for first in ("roster", "list"):
            held = []
            page = self._page(super_admin=True, advisors=self.THREE[:1], roster=unnamed)
            page.wait_for_selector("#apAdvisorTable a")
            late = "advisors/$" if first == "roster" else "students-by-advisor/.*"
            self._open_link(page, held, hold=rf".*/report/{late}")
            if first == "roster":
                self._loaded(page)
                shown, body = ADVISER_ID, {"count": 1, "items": self.THREE[:1]}
            else:
                page.wait_for_selector("#apAdvisorPicker:enabled")
                shown, body = "", unnamed  # the roster may still name them
            assert page.input_value("#apAdvisorPicker") == shown, f"{first} alone"
            held[0].fulfill(status=200, content_type="application/json", body=json.dumps(body))
            self._loaded(page)
            page.wait_for_selector("#apAdvisorPicker:enabled")
            assert page.input_value("#apAdvisorPicker") == ADVISER_ID, first
            page.context.close()

    def test_one_adviser_opens_even_when_the_list_fails(self):
        held = []
        page = self._directory()
        self._open_link(page, held, hold=r".*/report/advisors/$")
        held[0].fulfill(status=500, content_type="application/json", body='{"error": "no list"}')
        self._loaded(page)
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"
        assert page.is_disabled("#apAdvisorPicker")
        page.click("#apAllAdvisors")
        assert "no list" in page.inner_text("#apAdvisorTable .empty-hint")

    def test_a_department_head_is_told_whose_students_are_missing(self):
        """The server sends them their own departments' students only: "no
        students are assigned" would be false for an adviser of other ones."""
        empty = {**_roster([], [0, 0, 0, 0]), "advisor": {"advisor_id": "A1", "full_name": "X"}}
        page = self._page(super_admin=True, advisors=self.THREE[:1], roster=empty)
        boss = User.objects.get(username="boss")
        boss.groups.set([Group.objects.get(name=ROLE_GENERAL_ADVISOR)])
        set_user_scope(boss.id, departments="AI")
        page.goto(f"{self.live_server_url}{reverse('advisor_portfolio_page')}?advisor_id=A1")
        assert page.evaluate("() => USER_ROLE") == ROLE_GENERAL_ADVISOR
        page.wait_for_selector("#apTable .empty-title:has-text('No students')")
        assert page.inner_text("#apTable .empty-title") == (
            "No students of your departments are assigned to this advisor"
        )
