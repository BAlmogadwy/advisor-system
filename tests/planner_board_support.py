"""Shared fixtures and a base class for the planner board browser tests (parts one and two).

Part one: shell, student, rules, courses, week.

/planner/, answered from a synthetic student made up below (no
database rows, no real data), the three data requests mocked the way the retired
page's tests did (2026-11-25). Nothing leaves the machine
(tests/browser_isolation.py).

The student: three registered courses (nine credits) on four days with a Thursday
off and one 45-minute wait, two recommended courses (which `_open` moves into the plan through the
picker, as an adviser does: Fetch adds none), two more that could be added, and one that is blocked
until a course in the plan is passed.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client

from tests.test_exam_rosters_browser import WIDE_FONT

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

STUDENT_ID = "4500000"
OTHER_ID = "4500001"
SCRIPT = Path(settings.BASE_DIR) / "static" / "js" / "page-planner-board.js"
# Motion off for the tests. The `:not(#...)` carries an id's specificity, so this beats the
# stylesheet's own `!important` transitions (`html body .btn` has one), which a bare `*` did not.
NO_MOTION = (
    "html body *:not(#plb-no-motion), html body *:not(#plb-no-motion)::before,"
    " html body *:not(#plb-no-motion)::after"
    " { transition: none !important; animation: none !important; }"
)


def _row(code: str, name: str, section: str, credits: int | None, day, start, end, tsid: int):
    return {
        "course_code": code,
        "course_key": code,
        "course_name": name,
        "course_number": "",
        "section": section,
        "registered_count": None,
        "credits": credits,
        "day": day,
        "start_time": start,
        "end_time": end,
        "room": "",
        "instructor": "",
        "term_section_id": tsid,
        # The registrar's own source: these are registrations (the board calls a row held only as a
        # forecast, a `registration_plan_*` one, "Expected"; S7 decision 4).
        "source": "scraper_timetable",
    }


# Sun and Tue: CS301 then CS322 (a 45 minute wait); Mon and Wed: CS330 at 12:45.
BASELINE = [
    _row("CS301", "Algorithms", "M1", 3, "SUN", "08:00", "09:15", 1),
    _row("CS301", "Algorithms", "M1", 3, "TUE", "08:00", "09:15", 1),
    _row("CS322", "Databases", "M2", 3, "SUN", "10:00", "11:15", 2),
    _row("CS322", "Databases", "M2", 3, "TUE", "10:00", "11:15", 2),
    _row("CS330", "Operating Systems", "M3", 3, "MON", "12:45", "14:00", 3),
    _row("CS330", "Operating Systems", "M3", 3, "WED", "12:45", "14:00", 3),
]


def _rec(code, name, status, missing=()):
    return {
        "course_code": code,
        "course_name": name,
        "credits": 3,
        "priority": "High",
        "score": 90,
        "status": status,
        "missing_prerequisites": list(missing),
        "reason_tags": ["recommended"],
    }


RECOMMENDATIONS = [
    _rec("AI331", "Machine Learning", "Eligible"),
    _rec("AI342", "Computer Vision", "Eligible"),
    _rec("AI431", "Deep Learning", "Blocked", ["AI331"]),
    _rec("AI450", "Robotics", "Blocked", ["CS999"]),
]


def context_for(
    student_id: str = STUDENT_ID,
    name: str = "Sample Student",
    eligibility_mode: str = "strict",
    **student,
) -> dict:
    return {
        "ok": True,
        "student": {
            "student_id": int(student_id),
            "name": name,
            "program": "AI",
            "cohort_section": "M",
            "advisor_id": "",
            "gpa": 3.42,
            # The registrar's running total, as the real endpoint sends it. The page must show
            # this term's registered credits (9, from the baseline below), never this figure.
            "registered_credits": 96,
            "credit_cap": 18,
            "regulatory_max_credits": 19,
            **student,
        },
        "baseline": BASELINE,
        "baseline_totals": {"courses": 3, "credits": 9},
        "recommendations": RECOMMENDATIONS,
        "eligibility_mode": eligibility_mode,
        "strict_passed_only": eligibility_mode == "strict",
        "year": "1448",
        "term": "1",
        "warning": None,
    }


def _plan_course(code, name, status, can):
    return {
        "course_code": code,
        "course_name": name,
        "type": "Mandatory",
        "programme_term": 1,
        "credit_hours": 3,
        "status": status,
        "can_register": can,
        "prerequisites": [],
        "missing_prereqs": [],
        "importance_score": 3.0,
    }


STUDENT_PLAN = {
    "student_id": int(STUDENT_ID),
    "program": "AI",
    "eligibility_mode": "strict",
    "strict_passed_only": True,
    "terms": [
        {
            "term": 1,
            "courses": [
                _plan_course("CS301", "Algorithms", "studying", False),
                _plan_course("CS322", "Databases", "studying", False),
                _plan_course("CS330", "Operating Systems", "studying", False),
                _plan_course("AI331", "Machine Learning", "not_taken", True),
                _plan_course("AI342", "Computer Vision", "not_taken", True),
                _plan_course("STAT305", "Probability", "not_taken", True),
                _plan_course("CS351", "Networks", "not_taken", True),
                _plan_course("AI431", "Deep Learning", "not_taken", False),
            ],
        }
    ],
}


def _section(tsid, code, section, days, start, end, registered, capacity):
    return {
        "term_section_id": tsid,
        "course_key": code,
        "course_code": "".join(c for c in code if c.isalpha()),
        "course_number": "".join(c for c in code if c.isdigit()),
        "section": section,
        "course_name": code,
        "available_capacity": capacity,
        "registered_count": registered,
        "programs": ["AI"],
        "meetings": [
            {"day": d, "start_time": start, "end_time": end, "room": "", "instructor": ""}
            for d in days
        ],
    }


SECTIONS_CATALOG = {
    "ok": True,
    "count": 5,
    "program_sections_only": True,
    "sections": [
        _section(11, "AI331", "M1", ["SUN", "TUE"], "10:00", "11:15", 20, 40),
        _section(12, "AI331", "M2", ["MON", "WED"], "10:00", "11:15", 20, 40),
        _section(13, "STAT305", "M1", ["MON", "WED"], "08:00", "09:15", 30, 40),
        _section(14, "CS351", "M1", ["THU"], "09:00", "11:30", 37, 40),
        _section(15, "AI342", "M1", ["SUN"], "13:00", "14:15", None, None),
    ],
}


class Fake:
    """What the three data requests answer, and what was asked."""

    def __init__(self) -> None:
        self.context_bodies: list[dict] = []
        self.catalog_bodies: list[dict] = []
        self.plan_urls: list[str] = []
        self.pending: list = []  # routes a test holds back to answer later
        self.hold_ids: set[str] = set()
        self.context_answer = lambda body: (
            200,
            context_for(str(body["student_id"]), eligibility_mode=body["eligibility_mode"]),
        )
        self.plan_status = 200
        self.plan_payload = STUDENT_PLAN
        self.catalog_payload = SECTIONS_CATALOG
        self.catalog_status = 200
        self.hold_catalog = 0  # how many of the next catalogue requests to hold back
        self.pending_catalog: list = []
        self.hold_plan = 0  # how many of the next plan requests to hold back
        self.pending_plan: list = []
        self.baseline: list[dict] = []  # the registered week of the last student answered

    def context(self, route) -> None:
        body = route.request.post_data_json
        self.context_bodies.append(body)
        if str(body["student_id"]) in self.hold_ids:
            self.pending.append((body, route))
            return
        status, payload = self.context_answer(body)
        if status == 200 and isinstance(payload, dict):
            self.baseline = list(payload.get("baseline") or [])
        route.fulfill(status=status, json=payload)

    def plan(self, route) -> None:
        self.plan_urls.append(route.request.url)
        if self.hold_plan:
            self.hold_plan -= 1
            self.pending_plan.append(route)
            return
        if self.plan_status != 200:
            route.fulfill(status=self.plan_status, json={"error": "plan failed"})
            return
        route.fulfill(json=self.plan_payload)

    def held_sections(self, body) -> list[dict]:
        """The sections the student holds, as the server adds them when the board asks with
        `include_registered` (Ignore: the registered courses are rows of the plan): listed whatever
        the programme filter says, for the courses the request names. Simplified: the server reads
        them from the student's effective timetable, within the student's cohort and the live
        timetable, which is where every fake's registered week is anyway."""
        if not body.get("include_registered"):
            return []
        wanted = {str(c).replace(" ", "").upper() for c in body.get("course_codes") or []}
        held: dict = {}
        for row in self.baseline:
            tsid, code = row.get("term_section_id"), str(row.get("course_key") or "")
            if not tsid or code not in wanted:
                continue
            section = held.setdefault(
                tsid, _section(tsid, code, row.get("section") or "", [], "", "", None, None)
            )
            if row.get("day"):
                section["meetings"].append(
                    {
                        "day": row["day"],
                        "start_time": row["start_time"],
                        "end_time": row["end_time"],
                        "room": "",
                        "instructor": "",
                    }
                )
        return list(held.values())

    def catalog(self, route) -> None:
        body = route.request.post_data_json
        self.catalog_bodies.append(body)
        if self.hold_catalog:
            self.hold_catalog -= 1
            self.pending_catalog.append(route)
            return
        if self.catalog_status != 200:
            route.fulfill(status=self.catalog_status, json={"error": "catalog failed"})
            return
        payload = self.catalog_payload
        listed = {s.get("term_section_id") for s in payload.get("sections") or []}
        held = [s for s in self.held_sections(body or {}) if s["term_section_id"] not in listed]
        if held:
            sections = [*payload["sections"], *held]
            payload = {**payload, "sections": sections, "count": len(sections)}
        route.fulfill(json=payload)


def _mapping(code, section, tsid, days, start, end):
    return {
        "course_code": code,
        "course_key": code,
        "course_number": "",
        "section": section,
        "term_section_id": tsid,
        "meetings": [{"day": d, "start_time": start, "end_time": end} for d in days],
        "meeting_issue_codes": [],
    }


def _option(name, mappings, unscheduled=()):
    return {
        "name": name,
        "method": name[0],
        "rank": int(name[1]),
        "scheduled": len(mappings),
        "target": 2,
        "mappings": mappings,
        "unscheduled": list(unscheduled),
    }


# Each option with what its tab must say (registered week included, three credits a course):
#   B1  15 hours  4 days, Thu free   ends 14:15  longest gap 1 h 45 min
#   B2  12 hours  4 days, Thu free   ends 14:00  longest gap 45 min, one course not scheduled
#   B3  15 hours  5 days, no free    ends 16:15  longest gap 1 h
#   C1  15 hours  4 days, Thu free   ends 14:00  longest gap 2 h 30 min
#   C2  15 hours  5 days, no free    ends 14:00  longest gap 3 h 30 min
B1 = _option(
    "B1",
    [
        _mapping("AI331", "M2", 12, ["MON", "WED"], "10:00", "11:15"),
        _mapping("AI342", "M1", 15, ["SUN"], "13:00", "14:15"),
    ],
)
B2 = _option(
    "B2",
    [_mapping("AI331", "M1", 11, ["SUN", "TUE"], "11:30", "12:45")],
    unscheduled=[{"course_code": "AI342", "reason_code": "ALL_SECTIONS_CLASH"}],
)
B3 = _option(
    "B3",
    [
        _mapping("AI331", "M2", 12, ["MON", "WED"], "15:00", "16:15"),
        _mapping("AI342", "M1", 15, ["THU"], "09:00", "10:15"),
    ],
)
C1 = _option(
    "C1",
    [
        _mapping("AI331", "M1", 11, ["SUN", "TUE"], "12:00", "13:15"),
        _mapping("AI342", "M1", 15, ["MON"], "09:00", "10:15"),
    ],
)
C2 = _option(
    "C2",
    [
        _mapping("AI331", "M2", 12, ["MON", "WED"], "08:00", "09:15"),
        _mapping("AI342", "M1", 15, ["THU"], "08:00", "09:15"),
    ],
)


def build_reply(options):
    return {
        "ok": True,
        "summary": {
            "scheduled": 2,
            "target": 2,
            "conflicts": 0,
            "swaps_required": 0,
            "best_feasible": bool(options),
            "hard_constraint_failures": [],
        },
        "options": options,
        "unscheduled": [],
        "swap_suggestions": [],
        "mode": "keep",
        "eligibility_mode": "strict",
        "constraints": {"program_sections_only": True, "allow_full_sections": False},
        "graduation_projection_token": "token",
    }


FIVE = build_reply([B1, B2, B3, C1, C2])


# ── The graduation projection (part four): replies of /ops/planner/graduation-projection/ ─────
def term_rows(values, waiting=(), year=1448, term=1):
    """credits_by_term for these credits, from the planning term on (1448/1, 1448/2, 1449/1, ...)."""
    rows = []
    for i, credits in enumerate(values):
        rows.append(
            {"academic_year": year, "term": term, "credits": credits, "waiting": i in waiting}
        )
        year, term = (year, 2) if term == 1 else (year + 1, 1)
    return rows


def forecast(values, delta=None, waiting=(), reasons=(), unresolved=(), **extra):
    """A complete forecast: one tick per entry of `values`; the completion term is the last one."""
    rows = term_rows(values, waiting)
    return {
        "status": "complete",
        "course_codes": [],
        "terms_including_planning_term": len(rows),
        "completion_academic_year": rows[-1]["academic_year"],
        "completion_term": rows[-1]["term"],
        "credits_by_term": rows,
        "unresolved_requirements": list(unresolved),
        "delta_terms": delta,
        "reasons": list(reasons),
        **extra,
    }


NO_FORECAST = {
    "status": "unavailable",
    "course_codes": [],
    "terms_including_planning_term": None,
    "completion_academic_year": None,
    "completion_term": None,
    "credits_by_term": [],
    "unresolved_requirements": [],
    "delta_terms": None,
    "reasons": [{"code": "section_metadata_unavailable"}],
}
UNRESOLVED = {**NO_FORECAST, "status": "unresolved", "reasons": []}


def projection_reply(baseline, options, **top):
    return {
        "ok": True,
        "planning_term": {"academic_year": 1448, "term": 1},
        "future_max_credits_per_term": 18,
        "retained_baseline_kind": None,
        "baseline": baseline,
        "options": options,
        **top,
    }


# What every board test that does not look at the projection gets: nothing is forecast, so the
# tabs read as they did before the band existed.
DEFAULT_PROJECTION = projection_reply(
    {**NO_FORECAST, "kind": None, "reason_code": "no_registered_timetable"},
    {name: NO_FORECAST for name in ("B1", "B2", "B3", "C1", "C2")},
)
REG_FORECAST = forecast([6, 18, 18, 18, 6], kind="registered_timetable", reason_code=None)
# The mock-up's example: B1 finishes one term sooner than the registered week, B2 in the same term,
# B3 later (with a term in which no course can be taken), C1 sooner, C2 cannot be resolved.
READY = projection_reply(
    REG_FORECAST,
    {
        "B1": forecast([15, 18, 18, 15], delta=-1),
        "B2": forecast([12, 18, 18, 18, 6], delta=0),
        "B3": forecast([15, 0, 18, 18, 18, 9], delta=1, waiting=(1,)),
        "C1": forecast([15, 18, 18, 12], delta=-1),
        "C2": UNRESOLVED,
    },
)
SAVED = {
    "ok": True,
    "inserted": 2,
    "removed": [],
    "removed_count": 0,
    "clashes_with_registered": [],
}
SAVED_ROWS = [
    _row("AI331", "Machine Learning", "M2", 3, "MON", "10:00", "11:15", 12),
    _row("AI331", "Machine Learning", "M2", 3, "WED", "10:00", "11:15", 12),
    _row("AI342", "Computer Vision", "M1", 3, "SUN", "13:00", "14:15", 15),
]

EXPECTED_BUILD_BODY = {
    "student_id": STUDENT_ID,
    "academic_year": "1448",
    "term": "1",
    "mode": "keep",
    "eligibility_mode": "strict",
    "swap": True,
    "program_sections_only": True,
    "allow_full_sections": False,
    "max_credits": 18,
    "shortlist": [
        {
            "course_code": "AI331",
            "course_name": "Machine Learning",
            "credits": 3,
            "priority": "High",
            "status": "Eligible",
            "missing_prerequisites": [],
            "must_take": False,
            "score": 90,
        },
        {
            "course_code": "AI342",
            "course_name": "Computer Vision",
            "credits": 3,
            "priority": "High",
            "status": "Eligible",
            "missing_prerequisites": [],
            "must_take": False,
            "score": 90,
        },
    ],
    "baseline": BASELINE,
}
EXPECTED_SAVE_BODY = {
    "student_id": STUDENT_ID,
    "academic_year": "1448",
    "term": "1",
    "term_section_ids": [11, 15],
    "confirm_replace": True,
}


class BuildFake(Fake):
    """Fake with the build and the save endpoints, and a student who changes once saved."""

    def __init__(self) -> None:
        super().__init__()
        self.build_bodies: list[dict] = []
        self.save_bodies: list[dict] = []
        self.build_answer = lambda body: (200, FIVE)
        self.save_answer = lambda body: (200, SAVED)
        self.hold_build = 0
        self.pending_build: list = []
        self.hold_save = 0
        self.pending_save: list = []
        self.saved = False
        self.build_raw = None  # a callable(route) that answers the next build itself
        self.projection_bodies: list[dict] = []
        self.projection_answer = lambda body: (200, DEFAULT_PROJECTION)
        self.hold_projection = 0  # how many of the next projection requests to hold back
        self.pending_projection: list = []
        self.projection_raw = None  # a callable(route) that answers the next one itself
        self.context_answer = self._context

    def _context(self, body):
        payload = context_for(str(body["student_id"]), eligibility_mode=body["eligibility_mode"])
        if self.saved:
            payload["baseline"] = [*BASELINE, *SAVED_ROWS]
        return 200, payload

    def build(self, route) -> None:
        self.build_bodies.append(route.request.post_data_json)
        if self.build_raw is not None:
            self.build_raw(route)
            return
        if self.hold_build:
            self.hold_build -= 1
            self.pending_build.append(route)
            return
        status, payload = self.build_answer(route.request.post_data_json)
        route.fulfill(status=status, json=payload)

    def projection(self, route) -> None:
        self.projection_bodies.append(route.request.post_data_json)
        if self.projection_raw is not None:
            self.projection_raw(route)
            return
        if self.hold_projection:
            self.hold_projection -= 1
            self.pending_projection.append(route)
            return
        status, payload = self.projection_answer(route.request.post_data_json)
        route.fulfill(status=status, json=payload)

    def save(self, route) -> None:
        body = route.request.post_data_json
        self.save_bodies.append(body)
        if self.hold_save:
            self.hold_save -= 1
            self.pending_save.append(route)
            return
        status, payload = self.save_answer(body)
        if status == 200:
            self.saved = True
        route.fulfill(status=status, json=payload)


# ── Part five: options crafted for the order, the names and the guidance ──────────────────────
PLAN_CODES = ("AI331", "AI342")  # the two courses of the plan the fixtures build


def _tsid(name: str, k: int) -> int:
    return int(f"{ord(name[0])}{name[1]}{k}")


def week_option(name: str, first=None, second=None, *, sections=(None, None), tsids=None):
    """An option that places AI331 as `first` and AI342 as `second`, each (days, start, end);
    a course given as None is left out (and listed as unscheduled, as the server would)."""
    placed, left = [], []
    for k, (code, spec) in enumerate(zip(PLAN_CODES, (first, second), strict=True)):
        if spec is None:
            left.append({"course_code": code, "reason_code": "ALL_SECTIONS_CLASH"})
            continue
        days, start, end = spec
        tsid = (tsids or {}).get(code) or _tsid(name, k)
        placed.append(_mapping(code, sections[k] or f"{name}{k}", tsid, days, start, end))
    return _option(name, placed, unscheduled=left)


def catalog_plus(*codes, first_tsid: int = 500) -> dict:
    """SECTIONS_CATALOG and one section of each of these courses. A course the picker lists with
    no section this term folds away and cannot be added, so a test that lists or adds courses of
    its own gives them a section (as the registrar's timetable would)."""
    sections = [
        *SECTIONS_CATALOG["sections"],
        *(
            _section(first_tsid + n, code, "M1", ["THU"], "13:00", "14:15", 10, 40)
            for n, code in enumerate(codes)
        ),
    ]
    return {**SECTIONS_CATALOG, "count": len(sections), "sections": sections}


def catalog_with(*rows):
    """A sections catalogue from (tsid, code, section, registered, capacity) rows."""
    sections = [
        _section(tsid, code, section, ["SUN"], "08:00", "09:15", registered, capacity)
        for tsid, code, section, registered, capacity in rows
    ]
    return {"ok": True, "count": len(sections), "program_sections_only": True, "sections": sections}


def board_fake(options, *, projection=None, catalog=None):
    """A BuildFake whose build answers with these options (and its projection and catalogue)."""
    fake = BuildFake()
    fake.build_answer = lambda body: (200, build_reply(options))
    if projection is not None:
        fake.projection_answer = lambda body: (200, projection)
    if catalog is not None:
        fake.catalog_payload = catalog
    return fake


class PlannerBoardCase(StaticLiveServerTestCase):
    """The browser harness, with no tests of its own."""

    maxDiff = None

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

    def setUp(self) -> None:
        user = get_user_model().objects.create_superuser(
            username="planner-board", email="planner-board@example.test", password="unused"
        )
        client = Client()
        client.force_login(user)
        self.session = client.cookies[settings.SESSION_COOKIE_NAME].value
        self.page_errors: list[str] = []
        self.addCleanup(lambda: self.assertEqual(self.page_errors, [], "the page threw"))

    def _open(
        self,
        fake: Fake,
        language="en",
        width=1440,
        height=900,
        font="app",
        load=True,
        clock=False,
        source="eligible",
        plan=True,
        script="on",
        address="/planner/",
    ):
        """`script`: "off" = a browser with scripts switched off, "late" = the page's own script has
        not arrived yet (the first moment of every visit, which a slow connection makes long)."""
        context = self.browser.new_context(
            java_script_enabled=script != "off",
            locale="ar" if language == "ar" else "en-US",
            extra_http_headers={"Accept-Language": language},
            viewport={"width": width, "height": height},
        )
        self.addCleanup(context.close)
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": self.session,
                    "url": self.live_server_url,
                },
                {
                    "name": settings.LANGUAGE_COOKIE_NAME,
                    "value": language,
                    "url": self.live_server_url,
                },
            ]
        )
        context.add_init_script("try { localStorage.setItem('theme', 'light'); } catch (e) {}")
        if source != "recommended":
            # Most tests read the courses the student could add: the picker is put on that source
            # the moment the first student loads (also for a test that fetches the student itself).
            context.add_init_script(
                "document.addEventListener('DOMContentLoaded', () => {"
                " const sel = document.getElementById('plbSource'); if (!sel) return;"
                " new MutationObserver(() => { if (!sel.disabled && !window.__srcSet) {"
                " window.__srcSet = true; sel.value = " + repr(source) + ";"
                " sel.dispatchEvent(new Event('change', {bubbles: true})); } })"
                ".observe(sel, {attributes: true, attributeFilter: ['disabled']}); });"
            )
        if font == "wide":
            context.add_init_script(WIDE_FONT)
        if script == "late":
            context.route("**/js/page-planner-board*.js*", lambda route: route.abort())
        context.route("**/ops/planner/context/", fake.context)
        context.route("**/report/student-plan/**", fake.plan)
        context.route("**/ops/planner/sections-catalog/", fake.catalog)
        if hasattr(fake, "build"):
            context.route("**/ops/planner/build/", fake.build)
        if hasattr(fake, "save"):
            context.route("**/ops/planner/save-student-sections/", fake.save)
        if hasattr(fake, "projection"):
            context.route("**/ops/planner/graduation-projection/", fake.projection)
        page = context.new_page()
        page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        if clock:
            page.clock.install()  # the test moves time itself (the 30 minute rule)
        page.goto(f"{self.live_server_url}{address}")
        if script != "off":
            page.add_style_tag(content=NO_MOTION)
        self.assertEqual(page.evaluate("document.documentElement.lang"), language)
        if load:
            self._fetch(page, STUDENT_ID)
            # The recommendations and the plan's own list (the "eligible" source lists the courses
            # the student could add) have both arrived: each choice says how many courses it holds,
            # and the chosen one's number is in the head of the list.
            expect(page.locator("#plbSource")).to_be_enabled()
            chosen = page.input_value("#plbSource")
            for name in ("recommended", "eligible"):
                count = "#plbAvailCount" if name == chosen else f"#plbSource option[value='{name}']"
                expect(page.locator(count)).to_have_text(re.compile(r" [1-9]\d*$"))
            if plan:
                self._plan_recommended(page)
            # Most tests read the courses the student could add: that is the "eligible" source.
            page.select_option("#plbSource", source)
        return page

    @staticmethod
    def _plan_recommended(page, codes=("AI331", "AI342")) -> None:
        """Move the eligible recommended courses (AI331, AI342) into Your plan, as an adviser does.

        FETCH ADDS NO COURSE (owner, 2026-11-28): Your plan starts as the registered courses only.
        Until then the page filled it with every eligible recommendation, and most of these tests
        read a plan of exactly those two. They now get it the way an adviser would: the
        "Recommended" source and » (on a phone, where the transfer column is hidden, each row's +).
        """
        was = page.input_value("#plbSource")
        page.select_option("#plbSource", "recommended")
        expect(page.locator(f"#plbAvailList .plb-arow[data-code='{codes[0]}']")).to_be_attached()
        if page.locator("#plbXAddAll").is_visible():
            page.click("#plbXAddAll")
        else:
            for code in codes:
                page.click(f"#plbAvailList button[data-act='add'][data-code='{code}']")
        for code in codes:
            expect(page.locator(f"#plbPlanList .plb-prow[data-code='{code}']")).to_be_attached()
        page.select_option("#plbSource", was)  # back to the list the test was reading

    @staticmethod
    def _eligible(page) -> None:
        """After a load=False fetch: wait for the picker and show the courses the student could add."""
        expect(page.locator("#plbSource")).to_be_enabled()
        page.select_option("#plbSource", "eligible")

    @staticmethod
    def _fetch(page, student_id: str) -> None:
        page.fill("#plbStudentId", student_id)
        page.click("#plbFetch")

    @staticmethod
    def _fetch_forced(page, student_id: str) -> None:
        """Submit the load form although Fetch is disabled (a load is in flight): the page's own
        code can still start a newer load (a rule that reloads the suggestions), and its answers
        must still win."""
        page.fill("#plbStudentId", student_id)
        page.evaluate("document.getElementById('plbLoad').requestSubmit()")

    #: After a build the page shows the first option of its own order (C1 for FIVE). A test class
    #: that is about something else than the order names the tab it reads from here.
    start_on: str | None = None

    def _start(self, page) -> None:
        if self.start_on in self._options(page):
            self._pick(page, self.start_on)

    def _built(self, fake=None, **kwargs):
        fake = fake or BuildFake()
        page = self._open(fake, **kwargs)
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text(
            "Rebuild options" if kwargs.get("language", "en") == "en" else "أعد بناء الخيارات"
        )
        expect(page.locator("#plbBuild")).to_be_enabled()
        self._start(page)
        return page, fake

    def _projected(self, reply=None, fake=None, **kwargs):
        """A built board whose projection has arrived (READY unless a reply is given)."""
        fake = fake or BuildFake()
        answer = READY if reply is None else reply
        fake.projection_answer = lambda body: (200, answer)
        page, fake = self._built(fake, **kwargs)
        expect(page.locator("#plbGradLine")).to_be_hidden()
        return page, fake

    @staticmethod
    def _grad(page, selector: str) -> list[str]:
        """The text of every node of the band that matches, whitespace collapsed."""
        return page.eval_on_selector_all(
            f"#plbGrad {selector}",
            "nodes => nodes.map(n => n.textContent.replace(/\\s+/g, ' ').trim())",
        )

    @staticmethod
    def _tab_names(page) -> list[str]:
        return page.eval_on_selector_all(
            "#plbTabs [role='tab']", "tabs => tabs.map(t => t.dataset.opt || '(registered)')"
        )

    @staticmethod
    def _options(page) -> list[str]:
        """Every option on offer, in order: the ones with a tab, then those that wait under "More"."""
        return page.eval_on_selector_all(
            "#plbTabs [data-opt], #plbMoreList [data-more]",
            "ns => ns.map(n => n.dataset.opt || n.dataset.more)",
        )

    @staticmethod
    def _tab_lines(page, name: str) -> list[str]:
        """A tab's lines, without its Changes line (an edited plan's build; read on its own)."""
        return page.eval_on_selector_all(
            f"#plbTabs [data-opt='{name}'] > span:not(.plb-tab-chg)",
            "spans => spans.map(s => s.textContent.replace(/\\s+/g, ' ').trim())",
        )

    @staticmethod
    def _blocks(page, kind: str | None = None) -> list[str]:
        """The classes of the week, "CS301 own": a registered one that is kept is "own", one with
        no mark "-". The dashed other sections (kind "alt") are no classes, and only asked for."""
        kinds = f"[data-kind='{kind}']" if kind else ":not([data-kind='alt'])"
        return page.eval_on_selector_all(
            f"#plbWeek .wk-b{kinds}",
            "bs => bs.map(b => b.dataset.code + ' ' + (b.dataset.kind || '-'))",
        )

    def _cell(self, page, code: str) -> str:
        """What a planned course's row says about its section: on an option's tab the line says
        what that option did with it, otherwise the section button's own label."""
        row = f"#plbPlanList .plb-prow[data-code='{code}']"
        if page.locator(f"{row} .plb-sc").count():
            return self._text(page, f"{row} .plb-sc")
        return self._text(page, f"{row} .plb-secbtn")

    @staticmethod
    def _rows(page, group: str) -> list[str]:
        """The codes of a list: 'new' (the plan), 'registered' (the kept rows), 'could' (what the
        "eligible" source offers) or 'blocked' (the "recommended" source's folded rows)."""
        if group in ("could", "blocked"):
            page.select_option("#plbSource", "eligible" if group == "could" else "recommended")
        if group == "blocked":
            if page.locator("#plbFold").get_attribute("aria-expanded") != "true":
                page.click("#plbFold")
        selector = {
            "new": "#plbPlanList .plb-prow:not(.plb-prow--kept)",
            "registered": "#plbPlanList .plb-prow--kept",
            "could": "#plbAvailList .plb-arow:not(.plb-arow--off)",
            "blocked": "#plbBlocked .plb-arow",
        }[group]
        return page.eval_on_selector_all(selector, "rows => rows.map(r => r.dataset.code)")

    def _load(self, page) -> tuple[str, str]:
        """The plan panel's load ("15 of 18 hours") and the line under its meter."""
        return self._text(page, "#plbPlanLoad"), self._text(page, "#plbMeterLine")

    @staticmethod
    def _facts(page, part: str = "#plbFacts") -> dict[str, str]:
        """The facts of a part of the column beside the week, by their names."""
        return page.evaluate(
            "(part) => Object.fromEntries([...document.querySelectorAll(`${part} dt`)].map((dt) =>"
            " [dt, dt.nextElementSibling].map((n) => n.textContent.replace(/\\s+/g, ' ').trim())))",
            part,
        )

    def _offered(self, page, code: str) -> tuple[str, str, str]:
        """A course of the Available list: its hours, its sections, and the words under its name."""
        row = f"#plbAvailList .plb-arow[data-code='{code}']"
        under = f"{row} .plb-meta"
        return (
            self._text(page, f"{row} .plb-cr"),
            self._text(page, f"{row} .plb-secsbtn"),
            self._text(page, under) if page.locator(under).count() else "",
        )

    @staticmethod
    def _add(page, code: str, source: str = "eligible") -> None:
        """Tick a course in the Available list and press the arrow (any section)."""
        page.select_option("#plbSource", source)
        page.check(f"#plbAvailList .plb-arow[data-code='{code}'] input[data-act='tick']")
        page.click("#plbXAdd")

    @staticmethod
    def _plan_panel(page) -> None:
        """On a phone only one picker panel shows: bring the plan's forward."""
        if page.locator("#plbPickTabs").is_visible() and not page.locator("#plbPlan").is_visible():
            page.click("#plbPickTabPlan")

    @staticmethod
    def _remove(page, code: str) -> None:
        PlannerBoardCase._plan_panel(page)
        page.click(f"#plbPlanList button[data-act='remove'][data-code='{code}']")

    @staticmethod
    def _sections_pop(page, code: str) -> None:
        """Open the section popover of a planned course."""
        PlannerBoardCase._plan_panel(page)
        page.click(f"#plbPlanList button[data-act='detail'][data-code='{code}']")
        expect(page.locator("#plbPop")).to_be_visible()

    @staticmethod
    def _text(page, selector: str) -> str:
        return re.sub(r"\s+", " ", (page.locator(selector).first.text_content() or "").strip())

    def _board(
        self,
        options,
        *,
        ignore=True,
        projection=None,
        catalog=None,
        hold_projection=False,
        **kwargs,
    ):
        """A board built from exactly these options (the registered week ignored unless asked)."""
        fake = board_fake(options, projection=projection, catalog=catalog)
        if hold_projection:
            fake.hold_projection = 1
        page = self._open(fake, **kwargs)
        if ignore:
            self._registered_ignored(page)
        page.click("#plbBuild")
        expect(page.locator("#plbBuild")).to_have_text(
            "Rebuild options" if kwargs.get("language", "en") == "en" else "أعد بناء الخيارات"
        )
        expect(page.locator("#plbBuild")).to_be_enabled()
        return page, fake

    @staticmethod
    def _pick(page, name: str) -> None:
        """Select an option, from its tab or from "More"."""
        if page.locator(f"#plbTabs [data-opt='{name}']").count():
            page.click(f"#plbTabs [data-opt='{name}']")
        else:
            page.click("#plbMoreBtn")
            page.click(f"#plbMoreList [data-more='{name}']")

    @staticmethod
    def _rules_open(page) -> None:
        """The rules stand in a panel behind their button, closed until they are asked for."""
        if page.locator("#plbRulesBox").get_attribute("open") is None:
            page.click("#plbRulesBox > summary")

    @staticmethod
    def _rules_close(page) -> None:
        if page.locator("#plbRulesBox").get_attribute("open") is not None:
            page.click("#plbRulesBox > summary")

    @classmethod
    def _rule(cls, page, selector: str) -> None:
        """Press a control of the rules. Their panel stays open, as it does for an adviser. A radio
        button is pressed on its words, as everyone does: they cover it."""
        cls._rules_open(page)
        words = page.locator(f"#plbZoneRules label:has({selector})")
        (words if words.count() else page.locator(selector)).click()

    @staticmethod
    def _rules_now(page) -> dict:
        """What the rules controls on the board say: the checked switches and the max credits field."""
        return page.evaluate(
            """() => ({
              mode: document.querySelector('input[name=plbRegIn]:checked')?.value,
              elig: document.querySelector('input[name=plbEligIn]:checked')?.value,
              max: document.getElementById('plbMaxIn').value,
            })"""
        )

    @classmethod
    def _registered_ignored(cls, page) -> None:
        """Ignore with every registered course taken out of the plan: the registered week plays no
        part in the build, which is what Ignore meant before the registered courses became rows
        of the plan (S7). The adviser's own way there: Ignore, then × on each registered row."""
        cls._rules(page, mode="ignore")
        codes = page.eval_on_selector_all(
            "#plbPlanList .plb-prow[data-reg]", "rows => rows.map(r => r.dataset.code)"
        )
        for code in codes:
            cls._remove(page, code)
        expect(page.locator("#plbPlanList .plb-prow[data-reg]")).to_have_count(0)

    @classmethod
    def _rules(cls, page, **values) -> None:
        """Set the given rules on the board's own controls (a changed eligibility over an edited
        course list is confirmed with "Change and clear"; Keep over changed registered rows with
        "Drop the changes"), and close their panel."""
        cls._rules_open(page)
        if "mode" in values:
            cls._rule(page, "#plbRegIgnore" if values["mode"] == "ignore" else "#plbRegKeep")
            if values["mode"] == "keep" and page.locator("#plbEligConfirm").is_visible():
                page.click("#plbEligGo")
        if "elig" in values:
            cls._rule(page, "#plbEligRelaxed" if values["elig"] == "relaxed" else "#plbEligStrict")
            if page.locator("#plbEligConfirm").is_visible():
                page.click("#plbEligGo")
        if "max" in values:
            page.fill("#plbMaxIn", str(values["max"]))
            page.press("#plbMaxIn", "Enter")
        if "prog" in values:
            cls._rule(page, "#plbProgOnly" if values["prog"] else "#plbProgAny")
        if "full" in values:
            page.set_checked("#plbFullIn", values["full"])
        if "swap" in values:
            page.set_checked("#plbSwapIn", values["swap"])
        cls._rules_close(page)


# The page never scrolls sideways, nothing sits past the screen and no class of the week is cut.
OVERFLOWS = """() => {
  const W = innerWidth, bad = [];
  const root = document.documentElement;
  if (root.scrollWidth > W + 1) bad.push(`the page scrolls sideways: ${root.scrollWidth} > ${W}`);
  for (const el of document.querySelectorAll('.page-header *, .plb *')) {
    // What a closed part holds, and what is there for a screen reader (by its class, or a line of
    // the page that is only heard), is laid out unseen.
    if (!el.getClientRects().length || el.closest('.visually-hidden, .sr-only, details:not([open]) > :not(summary)')) continue;
    const said = el.closest('.plb-said');
    if (said && said.offsetWidth <= 1) continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 2 && r.height <= 2) continue;
    if (r.left < -0.5 || r.right > W + 0.5)
      bad.push(`${el.tagName.toLowerCase()}.${[...el.classList].join('.')} ${Math.round(r.left)}..${Math.round(r.right)} of ${W}`);
  }
  for (const el of document.querySelectorAll('.plb td, .plb th, .wk-df')) {
    if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== 'visible')
      bad.push(`clipped: ${el.className} ${el.scrollWidth} > ${el.clientWidth}`);
  }
  return bad;
}"""

OVERLAPS = """() => {
  const blocks = [...document.querySelectorAll('#plbWeek .wk-b:not([data-kind="alt"])')].map(b => [b, b.getBoundingClientRect()]);
  const bad = [];
  for (let i = 0; i < blocks.length; i++) for (let j = i + 1; j < blocks.length; j++) {
    const a = blocks[i][1], b = blocks[j][1];
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1)
      bad.push(`${blocks[i][0].dataset.code} over ${blocks[j][0].dataset.code}`);
  }
  return bad;
}"""

# The points of a floating box (its corners and the middle of its sides) where something else is on
# top, or where the box is cut off.
COVERED = """(selector) => {
  const node = document.querySelector(selector);
  node.scrollIntoView({ block: 'nearest' });
  const r = node.getBoundingClientRect();
  const [xs, ys] = [[r.left + 6, r.left + r.width / 2, r.right - 6], [r.top + 6, r.top + r.height / 2, r.bottom - 6]];
  return ys.flatMap((y) => xs.map((x) => {
    const on = document.elementFromPoint(x, y);
    return on && node.contains(on) ? null : `${Math.round(x)},${Math.round(y)}: ${on ? on.tagName + '#' + on.id + '.' + on.className : 'outside'}`;
  })).filter(Boolean);
}"""

# The buttons that are filled, by their id or their words: their ground stands out of the page's, at
# least 3:1. An ordinary button has the page's ground and a line round it, and one that is off is pale.
FILLED = """() => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', { willReadFrequently: true });
  const lum = (ground, ...over) => {
    cx.globalAlpha = 1;
    for (const v of [ground, ...over]) { cx.fillStyle = '#fff'; cx.fillStyle = v; cx.fillRect(0, 0, 1, 1); }
    return [...cx.getImageData(0, 0, 1, 1).data].slice(0, 3)
      .map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; })
      .reduce((s, x, i) => s + x * [0.2126, 0.7152, 0.0722][i], 0);
  };
  const page = getComputedStyle(document.body).backgroundColor;
  return [...document.querySelectorAll('.page-header .btn, .plb .btn')]
    .filter((b) => b.getClientRects().length && !b.closest('details:not([open]) > :not(summary)'))
    .filter((b) => { const [x, y] = [lum(page), lum(page, getComputedStyle(b).backgroundColor)];
      return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05) >= 3; })
    .map((b) => b.id || b.textContent.trim());
}"""

# Every control and how high the place to press is. `finger` counts the ticks and the signs that
# explain too: a mouse finds them at their own size, a finger needs as much room as for a button.
CONTROL_HEIGHTS = """(finger) => {
  const out = [];
  for (const el of document.querySelectorAll('.page-header :is(button, input, select, summary), .plb :is(button, input, select, summary)')) {
    if (!el.getClientRects().length || el.closest('.visually-hidden, details:not([open]) > :not(summary)')) continue;
    if (!finger && el.matches('.ux-info, [type="checkbox"], [type="radio"]')) continue;
    const box = el.closest('.fb-search, label') || el;
    out.push([el.id || el.className || el.tagName, box.getBoundingClientRect().height]);
  }
  return out;
}"""
