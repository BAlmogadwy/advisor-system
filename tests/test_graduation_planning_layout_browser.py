"""When one student graduates, for the staff, in a real browser.

Nothing is cut, runs off the page or is printed over other text at any width, in English and Arabic
and in fonts as wide as CI's; on a phone a finger can hit every control; and every text can be read
in light and dark. The forecasts are real ones, of a made-up plan with courses named as long as the
longest there are. What the page says of a forecast is tested in `test_graduation_board`, and the way
there and back in `test_admin_graduation_planning_browser`.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import Group, User

from core.models import ProgrammeRequirement, Student, StudentCourse
from core.services.academic_settings import save_defaults
from core.services.rbac import ROLE_ADVISOR, ROLE_SUPER_ADMIN, set_user_scope
from tests import test_graduation_page as case
from tests.live_server_idle import live_server_paused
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
from tests.test_timetable_request_demand_browser import COURSE, LONG

SID = case.SID
START = "/graduation-planning/"
STAFF = f"{START}students/{SID}/"
OWN = f"/advisor-portfolio/students/{SID}/graduation/"
ADVISOR = "9001"
DESK = {"width": 1440, "height": 900}
WIDTHS = (1440, 1100, 820, 390, 360, 320)

#: PHYS103 and STAT301 are taken now. The training waits for its hours, so it is the last one.
PLAN = {
    "COE1011": (1, 3, ""),
    "MATH1021": (2, 9, ""),
    "PHYS103": (5, 3, "COE1011"),
    "STAT301": (5, 3, ""),
    "ENGL214": (6, 4, "PHYS103"),
    "CSAI391": (6, 4, ""),
    "MATH4201": (7, 3, "ENGL214"),
    "CYBR472": (7, 3, "STAT301"),
    "GS161": (7, 2, ""),
    "TRAIN490": (8, 6, "27(HOURS)"),
}
#: COE499 asks for a course that the plan does not have, and COE498 for COE499.
BLOCKED = {"COE499": (8, 3, "GONE101"), "COE498": (8, 3, "COE499")}

#: The map has a column for each term and scrolls to the side; and a field is as high as the frame
#: round it.
MEANT = re.compile(r"scrolls sideways: div\.ag-map, |too small: input#adminGrad\w+ .* x 42$")

#: How many lines the name of the page takes.
LINES = """() => { const range = document.createRange();
  range.selectNodeContents(document.querySelector('h1'));
  return new Set([...range.getClientRects()].filter(r => r.width).map(r => Math.round(r.bottom))).size; }"""

#: What does not begin at the side of its code, of the courses in the terms, in the line that decides
#: the date, chosen for the first term and blocked.
SIDES = """() => {
  const ahead = document.documentElement.dir === 'rtl' ? -1 : 1, wrong = [];
  for (const box of document.querySelectorAll('.ag-course, .ag-step, .ag-chosen li, .ag-blocked > li')) {
    const lines = new Map(), words = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    while (words.nextNode()) {
      const text = words.currentNode, range = document.createRange();
      if (!text.data.trim() || text.parentElement.closest('.visually-hidden, .pill, .ag-cr, .ag-step-when')) continue;
      range.selectNodeContents(text);
      for (const part of range.getClientRects()) {
        const line = Math.round(part.bottom / 8), edge = ahead * (ahead > 0 ? part.left : part.right);
        lines.set(line, Math.min(edge, lines.get(line) ?? Infinity));
      }
    }
    const edges = [...lines.values()];
    if (Math.max(...edges) - Math.min(...edges) > 3) wrong.push(`${box.className || box.parentElement.className}: ${box.innerText.slice(0, 40)}`);
  }
  return wrong;
}"""

#: The list of terms with as many of them as asked for: in how many columns they stand, how wide the
#: narrowest is, whether those of a line begin and end together and stay in the list, and whether the
#: hours of a term stand in the line of what is done by its end.
COLUMNS = """(count) => {
  const list = document.querySelector('.ag-terms');
  // The term that runs now, which says so, and the next one.
  const two = window.firstTwo ||= [...list.children].slice(0, 2);
  list.replaceChildren(...Array.from({ length: count }, (_, place) => two[place % 2].cloneNode(true)));
  list.dataset.terms = count;
  const boxes = [...list.children].map(term => term.getBoundingClientRect()), room = list.getBoundingClientRect();
  const lines = Map.groupBy(boxes, box => Math.round(box.top));
  return { columns: Math.max(...[...lines.values()].map(line => line.length)),
    last: [...lines.values()].at(-1).length,
    narrowest: Math.round(Math.min(...boxes.map(box => box.width))),
    even: [...lines.values()].every(line => new Set(line.map(box => Math.round(box.bottom))).size === 1),
    inside: boxes.every(box => box.left >= room.left - 2 && box.right <= room.right + 2),
    level: [...list.children].every(term => Math.abs(term.querySelector('.ag-term-hours').getBoundingClientRect().bottom
      - term.querySelector('.ag-term-of').getBoundingClientRect().bottom) < 6) };
}"""


class GraduationPlanningTests(_Browsers):
    def setUp(self) -> None:
        self.contexts, self.trouble = [], []
        self.addCleanup(self._close)
        with live_server_paused(self.server_thread):
            case._student()
            Student.objects.filter(student_id=SID).update(
                name=LONG, advisor_id=ADVISOR, total_earned_credits=12
            )
            case._plan(PLAN)
            case._plan({"PE1": (6, 3, "")}, case.PROGRAM)
            ProgrammeRequirement.objects.filter(program=case.PROG).update(
                course_name=COURSE["course_name"]
            )
            case._map("PE1", "AI463", "AI464", "AI4651", term=2)
            case._record("passed", "COE1011", "MATH1021")
            case._register(*case._offer("PHYS103", "STAT301", course_name=COURSE["course_name_ar"]))
            case._offer("CSAI391", "GS161", "CYBR472", label="M2")
            self.people = {
                "staff": self._person("staff", ROLE_SUPER_ADMIN),
                "advisor": self._person("advisor", ROLE_ADVISOR),
            }
            set_user_scope(self.people["advisor"].id, advisor_id=ADVISOR, student_id=None)

    def _person(self, name: str, role: str) -> User:
        user = User.objects.create_user(username=name, password="x", is_staff=True)
        user.groups.add(Group.objects.get_or_create(name=role)[0])
        return user

    def _open(self, address: str, language: str = "en", *, who: str = "staff", **more):
        page = self._page(self.people[who], language, **{"viewport": DESK, **more})
        self._go(page, address)
        if more.get("script", True):
            page.add_style_tag(content=STILL)
        return page

    # ── Nothing is cut, and everything can be hit and read ──────────────────

    def _states(self):
        """Every state of the page: its name, its address, who sees it, and what is changed on file
        before it is opened."""
        tried = "&must_have=CYBR472&must_have=CSAI391&allow_same_term_prerequisites=1"
        yield "registered", STAFF, "staff", None
        yield "optimized", f"{STAFF}?baseline=optimized_current_offerings", "staff", None
        yield "with what is tried", f"{STAFF}?baseline=registered_timetable{tried}", "staff", None
        yield "not applied", f"{STAFF}?must_have=MATH4201&must_have=TRAIN490", "staff", None
        yield "nobody yet", START, "staff", None
        yield "nobody of that number", f"{START}?student_id=12", "staff", None
        yield "no such source", f"{STAFF}?baseline=other", "staff", None
        yield "of an own student", OWN, "advisor", None
        yield "blocked", STAFF, "staff", lambda: case._plan(BLOCKED)
        yield "blocked, of an own student", OWN, "advisor", None
        yield (
            "starting in the next term",
            f"{STAFF}?baseline=recommended_current_term",
            "staff",
            lambda: save_defaults(1448, 2, 1448, 1),
        )
        yield "finished", STAFF, "staff", self._finish

    def _finish(self) -> None:
        StudentCourse.objects.filter(student_id=SID).delete()
        case._record("passed", *PLAN, *BLOCKED, "PE1")

    def _each(self, language: str = "en", **more):
        for name, address, who, change in self._states():
            if change:
                with live_server_paused(self.server_thread):
                    change()
            yield name, self._open(address, language, who=who, **more)
            self._close()

    def _fits(self, language: str) -> None:
        wrong: list[str] = []
        for name, page in self._each(language):
            for fonts in ("", WIDE_FONTS):
                page.evaluate(fonts)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    where = f"{name}, {width} px, {'wide' if fonts else 'own'} fonts"
                    seen = page.evaluate(LAYOUT)
                    self.assertGreater(seen["lines"], 2, where)
                    wrong += [f"{where}: {one}" for one in seen["problems"]]
                    if width == 1440 and not fonts and page.evaluate(LINES) != 1:
                        wrong.append(f"{where}: the name is broken over lines")
                    if width == 390:
                        sides = page.evaluate(SIDES)
                        wrong += [f"{where}: at the other side: {one}" for one in sides]
                    if width < 400:
                        small = page.evaluate(SMALL_TARGETS)
                        wrong += [f"{where}: too small: {one}" for one in small]
        wrong = [one for one in wrong if not MEANT.search(one)]
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))
        # The three that are refused.
        self.assertEqual(self.trouble, [f"400: {STAFF}", f"404: {START}", f"400: {STAFF}"])

    def test_in_english_nothing_is_cut_at_any_width(self) -> None:
        self._fits("en")

    def test_in_arabic_nothing_is_cut_at_any_width(self) -> None:
        self._fits("ar")

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for name, page in self._each(theme=theme):
                seen = page.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 2, name)
                self.assertEqual(seen["weak"], [], f"{theme}, {name}")
            with live_server_paused(self.server_thread):
                # The states begin again from the first one.
                StudentCourse.objects.filter(student_id=SID).delete()
                case._record("passed", "COE1011", "MATH1021")
                ProgrammeRequirement.objects.filter(course_code__in=BLOCKED).delete()
                case.Course.objects.filter(course_code__in=BLOCKED).delete()
                case.Prerequisite.objects.filter(course_code__in=BLOCKED).delete()
                save_defaults(1448, 1, 1448, 1)

    def test_any_number_of_terms_stands_in_columns_that_can_be_read(self) -> None:
        page = self._open(STAFF)
        found = {}
        for width in (1920, 1440, 1100, 820, 600, 390, 320):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function(SETTLED, arg=width)
            for count in range(1, 15):
                seen = page.evaluate(COLUMNS, count)
                where = f"{count} terms at {width} px: {seen}"
                self.assertTrue(seen["even"] and seen["inside"], where)
                self.assertGreaterEqual(seen["narrowest"], 150 if width > 320 else 140, where)
                # In a narrow column they leave the name of the term its line.
                if seen["narrowest"] < 200 or seen["narrowest"] > 220:
                    self.assertEqual(seen["level"], seen["narrowest"] < 200, where)
                found[width, count] = seen["columns"], seen["last"]
        # Lines of the same length, where the number of terms allows it.
        self.assertEqual([found[1440, n] for n in (4, 5, 6, 8)], [(4, 4), (5, 5), (3, 3), (4, 4)])
        self.assertEqual([found[1920, n] for n in (6, 7, 12)], [(6, 6), (7, 7), (6, 6)])
        self.assertEqual({found[390, n][0] for n in range(2, 15)}, {2})

    def test_the_panel_is_beside_the_terms_or_above_them(self) -> None:
        for language in ("en", "ar"):
            page = self._open(f"{STAFF}?must_have=CSAI391", language)
            panel, terms = page.locator(".ag-side"), page.locator(".ag-main")
            for width in (1440, 1025):
                page.set_viewport_size({"width": width, "height": 700})
                page.wait_for_function(SETTLED, arg=width)
                left, right = panel.bounding_box(), terms.bounding_box()
                if language == "en":
                    left, right = right, left
                self.assertLessEqual(left["x"] + left["width"], right["x"] + 1, width)
                # Each of them scrolls by itself: nothing but the work moves.
                self.assertTrue(page.evaluate("document.scrollingElement.scrollHeight <= 700"))
            for width in (1024, 390):
                page.set_viewport_size({"width": width, "height": 700})
                page.wait_for_function(SETTLED, arg=width)
                above, below = panel.bounding_box(), terms.bounding_box()
                self.assertLessEqual(above["y"] + above["height"], below["y"] + 1, width)
            self._close()
        # Nothing is tried for an own student, and what is not blocked needs no panel.
        self.assertEqual(self._open(OWN, who="advisor").locator(".ag-side").count(), 0)

    def test_a_sheet_of_paper_has_the_forecast_and_no_form(self) -> None:
        for language in ("en", "ar"):
            for chosen in (True, False):
                page = self._open(f"{STAFF}?must_have=CSAI391" if chosen else STAFF, language)
                page.emulate_media(media="print")
                # An upright sheet of A4 within its margins.
                page.set_viewport_size({"width": 718, "height": 1000})
                page.wait_for_function(SETTLED, arg=718)
                self.assertEqual(page.evaluate(LAYOUT)["problems"], [])
                for gone in ("#adminGradMustHave", ".ag-open", ".ag-map", "#agMapTitle"):
                    expect(page.locator(gone)).to_be_hidden()
                expect(page.locator("#agTryTitle")).to_be_visible(visible=chosen)
                expect(page.locator(".ag-term")).to_have_count(4)
                for kept in (".ag-top", ".ag-terms", ".ag-steps"):
                    expect(page.locator(kept)).to_be_visible()
                if chosen:
                    expect(page.locator("#agResult")).to_be_visible()
                    self.assertEqual(self._chosen(page), ["CSAI391"])
                self._close()

    # ── The courses that must be in the first term ──────────────────────────

    def _field(self, page):
        return page.get_by_role("combobox", name="Course code or name")

    def _chosen(self, page) -> list[str]:
        codes = page.locator("#adminGradSelectionStatus li")
        return [row.get_attribute("data-course-code") for row in codes.all()]

    def test_it_finds_the_courses_of_the_plan_and_says_why_one_cannot_be_chosen(self) -> None:
        page = self._open(STAFF)
        field, found = self._field(page), page.get_by_role("option")
        field.click()
        expect(found.locator("strong")).to_have_text(
            ["CSAI391", "ENGL214", "CYBR472", "GS161", "MATH4201", "TRAIN490"]
        )
        field.fill("introduction")
        reasons = [text.split("\n")[-1] for text in found.all_inner_texts()]
        self.assertEqual(
            reasons[6:],
            ["Passed"] * 2 + ["Already in this term"] * 2 + ["An elective, not one course"],
        )
        self.assertEqual(reasons[0], "Plan term 6, 4 hours")
        # One that cannot be chosen: its words stay in the field, which says why.
        field.fill("phys")
        field.press("Enter")
        self.assertEqual(
            field.evaluate("field => field.validationMessage"), "PHYS103: Already in this term"
        )
        expect(field).to_have_value("phys")
        self.assertEqual(self._chosen(page), [])
        field.fill("cyb")
        self.assertEqual(field.evaluate("field => field.validationMessage"), "")
        found.first.click()
        expect(field).to_have_value("")
        self.assertEqual(self._chosen(page), ["CYBR472"])
        expect(page.locator("#adminGradCount")).to_have_text("1 of 10")
        # It is offered only once.
        field.fill("cyb")
        expect(found).to_have_count(0)
        # Codes that were pasted are taken together with the one that is looked for.
        field.fill("gs161; ENGL214, csai")
        field.press("Enter")
        self.assertEqual(self._chosen(page), ["CYBR472", "GS161", "ENGL214", "CSAI391"])
        page.get_by_role("button", name="Remove GS161").click()
        self.assertEqual(self._chosen(page), ["CYBR472", "ENGL214", "CSAI391"])
        expect(field).to_be_focused()
        self.assertEqual(self.trouble, [])

    def test_what_is_typed_is_tried_too_and_never_more_than_ten(self) -> None:
        page = self._open(f"{STAFF}?baseline=registered_timetable&must_have=CSAI391")
        field, run = self._field(page), page.get_by_role("button", name="Run", exact=True)
        self.assertEqual(self._chosen(page), ["CSAI391"])
        before = page.url
        field.fill(", ".join(f"AA{n}" for n in range(100, 110)))
        run.click()
        self.assertEqual(field.evaluate("field => field.validationMessage"), "At most 10 courses.")
        self.assertEqual(page.url, before)
        field.fill("gs161")
        run.click()
        page.wait_for_url("**must_have=GS161*")
        query = parse_qs(urlparse(page.url).query)
        self.assertEqual(
            query, {"baseline": ["registered_timetable"], "must_have": ["CSAI391", "GS161"]}
        )
        expect(page.locator("#agResult")).to_be_visible()
        roles = page.locator("#agStart .ag-course:has(.ag-role) .ag-code")
        expect(roles).to_have_text(["CSAI391", "GS161"])
        page.get_by_role("link", name="Clear").click()
        expect(page.locator("#agResult")).to_have_count(0)
        self.assertEqual(self._chosen(page), [])
        self.assertEqual(self.trouble, [])

    def test_without_scripts_the_field_takes_the_codes(self) -> None:
        page = self._open(STAFF, script=False, viewport=PHONE)
        page.locator("#adminGradMustHave").fill("csai391, GS161")
        page.get_by_role("button", name="Run", exact=True).click()
        expect(page.locator("#agResult")).to_be_visible()
        expect(page.locator("#adminGradMustHave")).to_have_value("CSAI391, GS161")
        self.assertEqual(self._chosen(page), ["CSAI391", "GS161"])
        # Taken out in the field itself.
        expect(page.locator("#adminGradSelectionStatus button").first).to_be_hidden()

    def test_what_stands_in_the_way_is_said_beside_the_terms(self) -> None:
        with live_server_paused(self.server_thread):
            case._plan(BLOCKED)
        for address, who in ((STAFF, "staff"), (OWN, "advisor")):
            page = self._open(address, who=who)
            # Nothing is tried for an own student.
            expect(page.locator("#adminGradScenarioForm")).to_have_count(int(who == "staff"))
            expect(page.locator(".ag-top dd").first).to_have_text("Not known")
            expect(page.locator(".ag-top dd").nth(1)).to_have_text("at least 4 from Term 1, 1448")
            # As many columns, here and in the map, which has room for them.
            expect(page.locator(".ag-term")).to_have_count(4)
            drawn = page.locator(".ag-map")
            expect(drawn.locator(".pg-node")).not_to_have_count(0)
            self.assertTrue(drawn.evaluate("map => map.scrollWidth <= map.clientWidth + 1"))
            blocked = page.locator(".ag-blocked > li")
            expect(page.locator("#agBlockersTitle .n")).to_have_text("2")
            expect(blocked.nth(0)).to_contain_text("Waits for COE499")
            expect(blocked.nth(1).locator(".ag-never")).to_contain_text("never be satisfied")
            expect(blocked.nth(1).locator(".ag-never bdi")).to_have_text("GONE101")
            # Where there is no date, nothing decides it.
            self.assertEqual(page.locator(".ag-steps, [data-decides]").count(), 0)
            self._close()
