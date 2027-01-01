"""The exam screens wear the app's own buttons (docs/EXAM-TIMETABLE-UI.md, stage 1).

The exam page used to restyle every `.btn` inside `main.exam-builder-page`
(white face, navy edge, its own disabled grey and focus outline). Now each
button there must look exactly like the same button anywhere else in the app.
Probe buttons of every variant the exam screens use are drawn inside the page's
`<main>` and outside it, in light and dark, at rest and focused, and compared
property by property. The page keeps only component sizes and the look of its
waiting (`aria-disabled`) controls, which are checked for what they are meant
to look like. Nothing leaves the machine (tests/browser_isolation.py).
"""

from __future__ import annotations

import os

# Playwright's synchronous API runs through a greenlet; fixture creation is
# synchronous ORM work while Django serves the page on its own thread.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client

from core.services.rbac import ROLE_EXAM_COMMITTEE, ensure_role_groups
from tests.exam_student_export_fixture import build_population, build_saved_run

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright

#: Every variant the exam screens draw, with whether it is disabled.
VARIANTS = [
    ("btn btn-primary", False),
    ("btn btn-outline-secondary", False),
    ("btn btn-outline-primary", False),
    ("btn btn-outline-danger", False),
    ("btn btn-export", False),
    ("btn btn-sm btn-primary", False),
    ("btn btn-sm btn-outline-secondary", False),
    ("btn btn-sm btn-outline-danger", False),
    ("btn btn-primary", True),
    ("btn btn-outline-secondary", True),
    ("btn btn-export", True),
]

#: Draws one probe per variant inside <main> and one outside it, and returns
#: each pair's computed look, at rest and (for an enabled probe) focused.
#: Transitions are off on the probes: `.btn` animates every property for
#: .2s, and a read in the middle of one would compare two moments.
_PROBE = """([variants, theme]) => {
  document.documentElement.setAttribute('data-theme', theme);
  const PROPS = ['background-color', 'background-image', 'color', 'opacity',
    'border-top-width', 'border-top-style', 'border-top-color', 'border-top-left-radius',
    'box-shadow', 'outline-style', 'outline-width', 'outline-color', 'outline-offset',
    'font-family', 'font-size', 'font-weight', 'line-height',
    'min-height', 'height', 'padding-top', 'padding-inline-start', 'cursor'];
  const look = node => Object.fromEntries(PROPS.map(name => [name, getComputedStyle(node).getPropertyValue(name)]));
  const draw = (host, [classes, disabled]) => {
    const holder = document.createElement('div');
    holder.style.display = 'block';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = classes;
    button.disabled = disabled;
    button.textContent = 'Probe';
    button.style.setProperty('transition', 'none', 'important');
    holder.appendChild(button);
    host.appendChild(holder);
    return button;
  };
  const main = document.querySelector('main.exam-builder-page');
  const results = variants.map(variant => {
    const inside = draw(main, variant);
    const outside = draw(document.body, variant);
    const result = { variant: variant.join(' disabled='), rest: [look(inside), look(outside)] };
    if (!variant[1]) {
      inside.focus();
      const focusedInside = look(inside);
      outside.focus();
      result.focus = [focusedInside, look(outside)];
      outside.blur();
    }
    inside.parentElement.remove();
    outside.parentElement.remove();
    return result;
  });
  document.documentElement.setAttribute('data-theme', 'light');
  return results;
}"""


class ExamSharedButtonsBrowserTests(StaticLiveServerTestCase):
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

    def _page(self, open_run: bool = False, lang: str = "en"):
        ensure_role_groups()
        if open_run:
            build_population()
            build_saved_run()
        user = get_user_model().objects.create_user(username="exam-buttons", password="unused")
        user.groups.add(Group.objects.get(name=ROLE_EXAM_COMMITTEE))
        client = Client()
        client.force_login(user)
        context = self.browser.new_context(
            locale="ar" if lang == "ar" else "en-US",
            extra_http_headers={"Accept-Language": lang},
            viewport={"width": 1280, "height": 900},
        )
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": self.live_server_url,
                }
            ]
        )
        self.addCleanup(context.close)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        page.goto(f"{self.live_server_url}/exam-timetable/")
        if not open_run:
            # No saved timetable is open, so Student data waits and says why.
            expect(page.locator("#examStudentDataBtn")).to_have_attribute("aria-disabled", "true")
            return page
        page.locator("#examHistorySummary").click()
        page.locator("#historyList .et-run-info").first.click()
        expect(page.locator("#examStudentDataBtn")).to_have_attribute("aria-disabled", "false")
        return page

    def test_every_button_on_the_exam_page_looks_like_the_app_button(self) -> None:
        page = self._page()
        for theme in ("light", "dark"):
            for result in page.evaluate(_PROBE, [VARIANTS, theme]):
                where = f"{result['variant']} ({theme})"
                inside, outside = result["rest"]
                self.assertEqual(inside, outside, f"{where} at rest")
                if "focus" in result:
                    focused_inside, focused_outside = result["focus"]
                    self.assertEqual(focused_inside, focused_outside, f"{where} focused")
                    # Not a vacuous pass: focus really changed the look.
                    self.assertNotEqual(focused_outside["box-shadow"], outside["box-shadow"], where)

    def test_the_export_menu_items_match_and_waiting_student_data_looks_disabled(self) -> None:
        page = self._page(open_run=True)
        # Stage 4: one Export button, the app's export button, opens the three.
        trigger = page.locator("#examExportBtn")
        self.assertIn("btn-export", (trigger.get_attribute("class") or "").split())
        trigger.click()
        expect(page.locator("#examExportMenu")).to_be_visible()
        exports = ["#exportXlsx", "#departmentFilesBtn", "#examStudentDataBtn"]
        for selector in exports:
            expect(page.locator(selector)).to_be_visible()
        looks = page.evaluate(
            """(selectors) => selectors.map(selector => {
                const node = document.querySelector(selector);
                const style = getComputedStyle(node);
                const title = getComputedStyle(node.querySelector('.ux-menu-title'));
                return [node.getAttribute('role'), node.classList.contains('ux-menu-item'),
                    ...['background-color', 'color', 'font-size', 'font-weight', 'line-height', 'opacity',
                        'cursor', 'padding-top', 'padding-inline-start', 'text-decoration-line', 'height']
                        .map(name => style.getPropertyValue(name)),
                    title.color, title.fontWeight];
            })""",
            exports,
        )
        for look in looks:
            self.assertEqual(look[:2], ["menuitem", True], looks)
        # The Excel link reads exactly as the two buttons under it.
        self.assertEqual(looks[0], looks[1], "Excel and Department files")
        self.assertEqual(looks[1], looks[2], "Department files and Student data")
        # Student data waits with aria-disabled (still focusable, so its reason
        # can be read); Department files beside it is disabled outright. The
        # two must read as the same state, at rest and under the pointer: at
        # full strength with the name muted, so the reason under it (in the
        # warning colour) stays as readable as anything else in the menu.
        compare = """([theme, hovered]) => {
            document.documentElement.setAttribute('data-theme', theme);
            const look = node => [
                ...['opacity', 'background-color', 'cursor'].map(name => getComputedStyle(node).getPropertyValue(name)),
                getComputedStyle(node.querySelector('.ux-menu-title')).color];
            const waiting = document.getElementById('examStudentDataBtn');
            const disabled = document.getElementById('departmentFilesBtn');
            for (const node of [waiting, disabled]) node.style.setProperty('transition', 'none', 'important');
            waiting.setAttribute('aria-disabled', 'true');
            disabled.disabled = true;
            const muted = document.createElement('span');
            muted.style.color = 'var(--et-muted)';
            waiting.parentElement.append(muted);
            const mutedColour = getComputedStyle(muted).color;
            muted.remove();
            return [look(waiting), look(disabled), waiting.matches(':hover') === hovered, mutedColour];
        }"""
        for theme in ("light", "dark"):
            waiting, disabled, as_expected, muted = page.evaluate(compare, [theme, False])
            self.assertTrue(as_expected)
            self.assertEqual(waiting, disabled, f"Student data waiting at rest ({theme})")
            self.assertEqual(waiting[0], "1", f"full strength ({theme})")
            self.assertEqual(waiting[1], "rgba(0, 0, 0, 0)", f"no fill ({theme})")
            self.assertEqual(waiting[2], "not-allowed", f"the waiting pointer ({theme})")
            self.assertEqual(waiting[3], muted, f"the muted name ({theme})")
            # Under the pointer it stays as it is: a waiting item never
            # lights up as if it would act.
            page.locator("#examStudentDataBtn").hover()
            waiting, disabled, as_expected, _ = page.evaluate(compare, [theme, True])
            self.assertTrue(as_expected, "the pointer is on Student data")
            self.assertEqual(waiting, disabled, f"Student data waiting under the pointer ({theme})")
            page.mouse.move(0, 0)

    def test_a_waiting_download_keeps_an_edge_and_takes_the_app_focus_ring(self) -> None:
        page = self._page(open_run=True)
        link = page.locator('#schedGrid .et-course[data-course="MATH101"] .et-roster-link')
        expect(link).to_contain_text("students")
        # Hold the answers each Download waits for, so it waits for real.
        held = []
        page.route("**/students/export/preflight/", lambda route: held.append(route))
        page.route("**/rosters/**", lambda route: held.append(route))
        try:
            page.locator("#examExportBtn").click()
            page.locator("#examStudentDataBtn").click()
            download = page.locator("#examStudentExportDownload")
            expect(download).to_have_attribute("aria-disabled", "true")
            self._assert_edge_then_ring(page, "#examStudentExportDownload", "btn btn-primary")
            page.keyboard.press("Escape")
            expect(page.locator("#examStudentExportDialog")).to_be_hidden()
            # How a card shows its link at this width is not asked here.
            link.dispatch_event("click")
            expect(page.locator("#examRosterDrawerDownload")).to_have_attribute(
                "aria-disabled", "true"
            )
            self._assert_edge_then_ring(page, "#examRosterDrawerDownload", "btn btn-export")
        finally:
            for route in held:
                route.abort()

    def _assert_edge_then_ring(self, page, selector: str, classes: str) -> None:
        """At rest the waiting control has an edge or a ground of its own; focused, the app's ring.

        A rule for the waiting look that held through focus would leave a
        focused control without its ring. The ring is resolved beside the
        control, in the scope it sees it.
        """
        rest, focused, seen, ring = page.evaluate(
            """([selector, classes]) => {
                const waiting = document.querySelector(selector);
                const host = waiting.parentElement;
                const probe = document.createElement('button');
                probe.type = 'button';
                probe.className = classes;
                probe.textContent = 'Probe';
                host.append(probe);
                for (const node of [waiting, probe]) node.style.setProperty('transition', 'none', 'important');
                const look = node => {
                    const s = getComputedStyle(node);
                    return [s.boxShadow, s.outlineStyle, s.outlineWidth, s.outlineColor].join(' ');
                };
                let ground = host;
                const none = ['rgba(0, 0, 0, 0)', 'transparent'];
                while (none.includes(getComputedStyle(ground).backgroundColor)) ground = ground.parentElement;
                const around = getComputedStyle(ground).backgroundColor;
                waiting.blur();
                const style = getComputedStyle(waiting);
                const edge = style.borderTopWidth !== '0px' && !none.includes(style.borderTopColor)
                    && style.borderTopColor !== around;
                const rest = look(waiting);
                waiting.focus();
                const focused = document.activeElement === waiting ? look(waiting) : 'not focused';
                probe.focus();
                const result = [rest, focused, edge || style.backgroundColor !== around, look(probe)];
                probe.remove();
                return result;
            }""",
            [selector, classes],
        )
        self.assertTrue(seen, f"{selector} waiting at rest")
        self.assertEqual(focused, ring, f"{selector} waiting and focused")
        self.assertNotEqual(focused, rest, f"{selector} waiting and focused")

    def test_the_matrix_zoom_buttons_hold_their_labels(self) -> None:
        # Arabic, where "Fit" is the longest label; global.css fixes the
        # zoom buttons at 28 px wide, so only the page's sizing lets it fit.
        page = self._page(open_run=True, lang="ar")
        page.locator("#toggleMatrix").click()
        expect(page.locator("#etZoomFit")).to_be_visible()
        boxes = page.evaluate(
            """() => ['etZoomOut', 'etZoomIn', 'etZoomFit'].map(id => {
                const node = document.getElementById(id);
                return [id, node.scrollWidth, node.clientWidth, node.getBoundingClientRect().width];
            })"""
        )
        for name, content, inner, outer in boxes:
            self.assertGreater(inner, 0, name)
            self.assertLessEqual(content, inner, f"{name} holds its label")
            self.assertGreaterEqual(round(outer), 36, f"{name} keeps its 36 px square")

    def test_the_period_remove_button_is_as_tall_as_its_fields(self) -> None:
        page = self._page()
        row = page.locator("#etPeriodsRepeater .et-period-row").first
        field = row.locator(".et-period-start").bounding_box()
        remove = row.locator(".et-period-remove").bounding_box()
        self.assertGreater(field["height"], 0)
        self.assertEqual(round(remove["height"]), round(field["height"]))
