"""The advisor portfolio's 2026-11 review, in a real browser.

Each test is one defect the live screen showed:

* the High Risk tile said 3 while its "At Risk" chip opened an empty list —
  two rules under one word;
* the picker printed "40 — null (CS2,IS2)", and wrote advisor names into
  ``innerHTML`` unescaped;
* "View (3)" and "3:13:55 AM" inside the Arabic page;
* (2026-12-22) every header sorting by the column before its own, and only the
  fifty rows drawn; status, GPA and risk missing on a phone; the drawer's close
  button standing on a long name; an academic warning said nowhere in the list;
* a GPA chart of four stub bars titled "0 students" for a roster with no GPA;
* (the top-section redesign the owner approved as a mock-up, 2026-11-28) the
  advisor and the count said three times, a "Loaded" time and a Term Hrs tile
  nobody used, and no visible line between choosing, the overview and the
  roster.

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

# Where each piece of the top section sits: its box, and the zone it is in.
TOP = r"""() => {
  const box = sel => { const el = document.querySelector(sel); if (!el) return null;
    const r = el.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, left: r.left, right: r.right }; };
  const ZONES = ['ap-ov-alerts', 'ap-ov-profile', 'ap-roster-head', 'page-header'];
  const zoneOf = sel => { const el = document.querySelector(sel);
    const z = el && el.closest(ZONES.map(c => '.' + c).join(', '));
    return z ? ZONES.find(c => z.classList.contains(c)) : null; };
  return {
    titles: [...document.querySelectorAll('#apPortfolio .ap-zone-title')].map(e => e.textContent.trim()),
    alerts: [...document.querySelectorAll('.ap-ov-alerts .mc-drill')].map(e => e.dataset.focus),
    zones: Object.fromEntries(['#apScope', '#apAdvisorPicker', '#apProgramFilter', '#mStudents', '#mAvgGpa',
      '#apGpaChart', '#apPrograms', '#apInsights', '#apCsvLink'].map(s => [s, zoneOf(s)])),
    h1: box('.page-header h1'), scope: box('#apScope'), alertsBox: box('.ap-ov-alerts'),
    profileBox: box('.ap-ov-profile'), band: box('#apMetricsWrap'), rosterHead: box('#apPortfolio .ap-roster-head'),
    table: box('#apTable'),
  };
}"""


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
        page.wait_for_selector("#apTable tbody tr.cr-row", timeout=15_000)

    def _row_ids(self, page):
        return page.eval_on_selector_all(
            "#apTable tbody tr.cr-row", "rows => rows.map(r => Number(r.dataset.sid))"
        )

    def test_the_high_risk_tile_opens_exactly_the_students_it_counts(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)

        tile_count = page.inner_text("#mHighRisk").strip()
        chip_count = page.inner_text('#apFilters [data-focus="highrisk"] .fb-dd-count').strip()
        assert tile_count == chip_count == "1", (tile_count, chip_count)

        page.click('#apMetrics .mc-drill[data-focus="highrisk"]')
        assert self._row_ids(page) == [990001]
        assert page.get_attribute('#apFilters [data-focus="highrisk"]', "aria-pressed") == "true"
        assert (
            page.get_attribute('#apMetrics .mc-drill[data-focus="highrisk"]', "aria-pressed")
            == "true"
        )

        # Low GPA is its own list, and labelled as one.
        page.click('#apFilters [data-focus="risk"]')
        assert self._row_ids(page) == [990002]
        assert "Low GPA" in page.inner_text('#apFilters [data-focus="risk"]')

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
        # The "Loaded 3:13:55 AM" label that printed English inside the Arabic
        # page is gone with the redesign (the owner: "loaded time can be deleted").
        assert page.locator("#apLoadedTime, #apLoadedLabel").count() == 0

    def test_a_roster_without_gpas_says_so_instead_of_drawing_stub_bars(self):
        no_gpa = [{**s, "gpa": None} for s in STUDENTS]
        page = self._page(roster=_roster(no_gpa, [0, 0, 0, 0]))
        self._loaded(page)
        assert page.locator("#apGpaChart .ap-gpa-bar").count() == 0
        assert page.inner_text("#apGpaChart").strip() == "No GPA data yet"
        assert not page.is_visible("#apGpaLabels")

    def test_a_roster_with_gpas_draws_bars_to_scale_with_a_label(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        heights = page.eval_on_selector_all(
            "#apGpaChart .ap-gpa-bar", "bars => bars.map(b => b.style.height)"
        )
        assert heights == ["100%", "0%", "100%", "0%"], heights
        assert "below 2: 1" in (page.get_attribute("#apGpaChart", "aria-label") or "")

    def test_a_search_narrows_the_tiles_as_it_narrows_the_list(self):
        """Review finding: the tiles ignored the search box, so with a search
        for a low-GPA student "High Risk 1" opened an empty list."""
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        page.fill("#apSearch", "LOW GPA")
        page.wait_for_function(
            "() => document.querySelectorAll('#apTable tbody tr.cr-row').length === 1"
        )
        assert page.inner_text("#mHighRisk").strip() == "0"
        assert page.inner_text('#apFilters [data-focus="highrisk"] .fb-dd-count').strip() == "0"
        assert page.inner_text("#mStudents").strip() == "1"

    def test_a_pressed_tile_unpresses_back_to_all(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        tile = '#apMetrics .mc-drill[data-focus="highrisk"]'
        page.click(tile)
        assert self._row_ids(page) == [990001]
        page.click(tile)
        assert sorted(self._row_ids(page)) == [990001, 990002, 990003]
        assert page.get_attribute(tile, "aria-pressed") == "false"
        assert page.get_attribute('#apFilters [data-focus="all"]', "aria-pressed") == "true"

    # ── The top section as the owner approved it (2026-11-28 mock-up) ──────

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
        """The advisor is said by the picker, the count by the Students tile:
        the header chips that repeated both, the "Loaded" time and the Term Hrs
        tile are gone, not hidden."""
        page = self._chosen()
        gone = (
            "#apAdvisorChip, #apCountChip, #apLoadedLabel, #apLoadedTime, #mTermHours, .ap-topbar"
        )
        assert page.locator(gone).count() == 0
        assert "Term Hrs" not in page.inner_text("main")
        assert page.inner_text("#mStudents").strip() == "3"
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"
        assert "Dr Seventy Seven" not in page.inner_text(".page-header-left")

    def test_the_top_is_three_named_zones(self):
        page = self._chosen()
        top = page.evaluate(TOP)
        assert top["titles"] == ["Needs action", "Cohort profile", "Student roster"], top["titles"]
        assert top["alerts"] == ["attention", "highrisk", "missing"], top["alerts"]
        assert top["zones"] == {
            "#apScope": "page-header",
            "#apAdvisorPicker": "page-header",
            "#apProgramFilter": "page-header",
            "#mStudents": "ap-ov-profile",
            "#mAvgGpa": "ap-ov-profile",
            "#apGpaChart": "ap-ov-profile",
            "#apPrograms": "ap-ov-profile",
            "#apInsights": "ap-ov-alerts",
            "#apCsvLink": "ap-roster-head",
        }, top["zones"]
        assert page.get_attribute("#apTable", "aria-labelledby") == "apRosterTitle"
        # The scope sits on the title's line, not on a row of its own.
        h1, scope = top["h1"], top["scope"]
        assert min(h1["bottom"], scope["bottom"]) - max(h1["top"], scope["top"]) > 0, (h1, scope)
        # The overview's two halves sit side by side, and the roster opens below them.
        alerts, profile = top["alertsBox"], top["profileBox"]
        assert abs(alerts["top"] - profile["top"]) < 1, (alerts, profile)
        assert alerts["right"] <= profile["left"] + 1, (alerts, profile)
        assert top["rosterHead"]["top"] >= top["band"]["bottom"] - 1, top
        assert top["table"]["top"] > top["rosterHead"]["bottom"], top

    def test_on_a_phone_the_halves_stack_and_the_scope_takes_the_line(self):
        page = self._chosen(width=390)
        top = page.evaluate(TOP)
        assert top["profileBox"]["top"] >= top["alertsBox"]["bottom"] - 1, top
        scope_width = top["scope"]["right"] - top["scope"]["left"]
        widths = page.eval_on_selector_all(
            "#apScope .fb-search", "els => els.map(e => e.getBoundingClientRect().width)"
        )
        assert len(widths) == 2, widths
        assert all(abs(w - scope_width) < 1 for w in widths), (widths, scope_width)
        assert page.evaluate("() => document.documentElement.scrollWidth") <= 390

    def test_the_arabic_hp_tile_says_what_its_chip_says(self):
        page = self._chosen(lang="ar")
        tile = page.inner_text('#apMetrics .mc-drill[data-focus="missing"] .mc-lbl').strip()
        chip = page.evaluate(
            """() => { const c = document.querySelector('#apFilters [data-focus="missing"]').cloneNode(true);
              c.querySelectorAll('.fb-dd-count').forEach(n => n.remove()); return c.textContent.trim(); }"""
        )
        column = page.inner_text('#apTable th[data-sort-key="missing"]').strip()
        assert tile == chip == column == "مقررات ناقصة", (tile, chip, column)
        titles = page.eval_on_selector_all(
            "#apPortfolio .ap-zone-title", "els => els.map(e => e.textContent.trim())"
        )
        assert titles == ["بحاجة إلى إجراء", "نظرة عامة على الطلاب", "قائمة الطلاب"], titles

    def test_on_a_phone_the_exports_share_one_line_at_touch_size(self):
        """They left the toolbar for the roster heading; on a phone they are
        still one row of 44px targets, in Arabic and in a wide font too."""
        for lang in ("ar", "en"):
            page = self._chosen(lang=lang, width=390, wide_font=True)
            boxes = page.eval_on_selector_all(
                ".ap-roster-head .fb-actions > *",
                """els => els.map(e => { const r = e.getBoundingClientRect();
                  return { text: e.textContent.trim(), top: r.top, height: r.height, left: r.left,
                           right: r.right, cut: e.scrollWidth > e.clientWidth + 1 }; })""",
            )
            assert len(boxes) == 3, boxes
            assert max(b["top"] for b in boxes) - min(b["top"] for b in boxes) < 2, (lang, boxes)
            assert all(b["height"] >= 44 for b in boxes), (lang, boxes)
            assert not any(b["cut"] for b in boxes), (lang, boxes)
            assert all(b["left"] >= 0 and b["right"] <= 390 for b in boxes), (lang, boxes)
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
            f"#apTable tbody tr.cr-row td:nth-child({index})",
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
        """An academic warning was in the drawer only: the row said "Attention"."""
        students = [
            {**STUDENTS[0], "status": "ACTIVE WITH  ACADEMIC WARNING 1", "needs_attention": True},
            {**STUDENTS[1], "status": "GRADUATION EXPECTED", "needs_attention": True},
            {**STUDENTS[2], "status": "EXCUSED WITHDRAWN"},
        ]
        for lang, words in (
            ("en", ["Academic warning 1", "Attention", "EXCUSED WITHDRAWN"]),
            ("ar", ["إنذار أكاديمي 1", "يحتاج متابعة", "EXCUSED WITHDRAWN"]),
        ):
            page = self._page(lang=lang, roster=_roster(students, [1, 0, 1, 0]))
            self._loaded(page)
            page.click('#apTable th[data-sort-key="status"]')
            assert self._column(page, 5) == words
            tones = page.eval_on_selector_all(
                "#apTable tbody .cr-row td:nth-child(5) .pill-status",
                "els => els.map(e => e.classList[1])",
            )
            assert tones == ["pill-r", "pill-a", "pill-muted"], tones
            page.context.close()

    def test_a_phone_card_carries_every_column(self):
        """Status, GPA and risk were display:none under 769px, and so was the
        message of an empty table. A small tablet gets the same card: between
        481 and 768px the whole table was wider than the screen."""
        page = self._chosen(width=390)
        for width in (390, 600, 768):
            page.set_viewport_size({"width": width, "height": 900})
            shown = page.eval_on_selector_all(
                '#apTable tr[data-sid="990002"] td',
                """cells => cells.filter(c => c.getClientRects().length)
                    .map(c => [c.dataset.label || '', c.innerText.trim()])""",
            )
            assert shown == [
                ["ID", "990002"],
                ["", "LOW GPA"],
                ["Program", "AI"],
                ["Status", "Active"],
                ["GPA", "1.40"],
                ["Risk", "2.0"],
                ["Term hours", "12"],
                ["Missing courses", "—"],
            ], (width, shown)
            assert not page.is_visible("#apTable thead"), width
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
            page.click("#apTable tr[data-sid] .cr-nm")
            page.wait_for_selector(".ap-drawer-name")
            page.evaluate(
                "() => Promise.all(document.querySelector('.ap-drawer').getAnimations().map(a => a.finished))"
            )
            overlap = page.evaluate(
                """() => { const g = document.createRange();
                  g.selectNodeContents(document.querySelector('.ap-drawer-name'));
                  const c = document.querySelector('.ap-drawer-close').getBoundingClientRect();
                  return [...g.getClientRects()].some(t => t.right > c.left && t.left < c.right
                    && t.bottom > c.top && t.top < c.bottom); }"""
            )
            assert not overlap, (lang, width)
            page.context.close()

    def test_a_student_row_opens_from_the_keyboard(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        page.focus('#apTable tr[data-sid="990002"]')
        page.keyboard.press("Enter")
        assert "LOW GPA" in page.inner_text(".ap-drawer-name")
        page.keyboard.press("Escape")
        page.wait_for_selector(".ap-drawer", state="detached")
        # Ticking a row selects it; it does not open the drawer.
        page.click('#apTable tr[data-sid="990002"] .ap-check')
        assert page.locator(".ap-drawer").count() == 0
        assert page.evaluate("() => [...batchSelected]") == ["990002"]

    def test_copy_high_risk_is_offered_only_when_there_is_somebody_to_copy(self):
        page = self._page(roster=_roster(STUDENTS, [1, 0, 1, 0]))
        self._loaded(page)
        assert page.is_visible("#apCopyHighRisk")
        page.context.close()
        page = self._page(roster=_roster(STUDENTS[1:], [1, 0, 0, 0]))
        self._loaded(page)
        assert not page.is_visible("#apCopyHighRisk")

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
            "#apAdvisorTable tr[data-advisor]:not(.d-none)",
            "rows => rows.map(r => r.dataset.advisor)",
        )

    def test_the_directory_sorts_and_searches_the_advisers(self):
        page = self._directory()
        assert page.inner_text("#apDirectoryCount") == "3 advisors · 139 students"
        page.click("#apAdvisorTable th:nth-child(3)")
        assert self._listed(page) == ["A2", "A1", ADVISER_ID]
        page.click("#apAdvisorTable th:nth-child(4)")
        assert self._listed(page) == [ADVISER_ID, "A1", "A2"], "no average is not a low one"

        # Typed without the hamza; the order the list was sorted in survives.
        page.fill("#apDirectorySearch", "احمد")
        assert self._listed(page) == ["A1"]
        page.fill("#apDirectorySearch", "cs2")
        assert self._listed(page) == ["A2"]
        assert page.inner_text("#apDirectoryCount") == "1 advisor · 9 students"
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
        assert not page.is_visible("#apDirectory")

        page.go_back()
        page.wait_for_selector("#apDirectory", state="visible")
        assert not page.is_visible("#apScope") and not page.is_visible("#apTable")
        page.go_forward()
        self._loaded(page)
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"

        page.reload()
        self._loaded(page)
        page.click("#apAllAdvisors")
        assert page.is_visible("#apDirectory") and "advisor_id" not in page.url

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
        page.evaluate("() => document.querySelector('#apTruncatedNote').classList.remove('d-none')")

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
        assert page.get_attribute("#apCsvLink", "href") == "#"
        assert not page.is_visible("#apTruncatedNote")
        # Nor are the last roster's counts left on the chips.
        assert page.locator("#apFilters .fb-dd-count").count() == 0
        assert not page.is_visible("#apCopyHighRisk")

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
        """Typing in a search box, or pressing a chip, painted "nobody assigned"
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
        page.evaluate("() => showTableState('apAdvisorTable', 'busy', T.loadingAdvisors)")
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
        assert page.is_visible("#apScope") and page.is_visible("#apPortfolio .filter-bar")
        assert not page.is_visible("#apDirectory")

        self._loaded(page)
        assert page.input_value("#apAdvisorPicker") == "Dr Seventy Seven"
        # Nothing to pick from yet: the field cannot be asked, so it cannot
        # answer "no advisor matches".
        assert page.is_disabled("#apAdvisorPicker")
        page.fill("#apSearch", "LOW")
        page.wait_for_function("() => document.querySelectorAll('#apTable tr.cr-row').length === 1")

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
