"""The list of a student's courses in a real browser: its tabs, the field that finds a course, and
the course that opens beside the list.

Nothing is cut or runs off the page at any width, in English and Arabic and in fonts as wide as
CI's; a phone has whole rows to press in place of the panel; and without scripts every group and
every button is there. The student is made up (tests/student_planner_support.py).
"""

from __future__ import annotations

import re

from django.urls import reverse

from core.models import PlannerDraft, Prerequisite
from tests import student_planner_support as sp
from tests.live_server_idle import live_server_paused
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import LAYOUT, PHONE, UNREADABLE, _Browsers, expect

LIST = "/student/courses/"
WIDTHS = (1440, 1100, 820, 390, 360, 320)


class TheListOfTheCoursesTests(_Browsers):
    def setUp(self) -> None:
        super().setUp()
        # A long name and a course many others need, as plans have them.
        for code, name, needs in (
            ("SPL301", "PROBABILITY AND STATISTICS FOR ENGINEERS", "SP211"),
            ("SPL302", "SOFTWARE MODELLING AND ANALYSIS", "SPL301"),
        ):
            sp.add_course(code, name=name)
            Prerequisite.objects.create(
                program=sp.PROGRAM, course_code=code, prerequisite_course_code=needs
            )
        sp.name_elective("SP471")

    def _open(self, language: str = "en", **more):
        page = self._page(sp.SID, language, **more)
        self._go(page, LIST)
        return page

    def _shown(self, page) -> list[str]:
        return page.eval_on_selector_all(
            ".cl-row",
            "(rows) => rows.filter((r) => r.checkVisibility()).map((r) => r.dataset.code)",
        )

    def test_nothing_is_cut_at_any_width(self) -> None:
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                page = self._open(language)
                page.evaluate(fonts)
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    for tab in ("take", "studying", "passed"):
                        where = f"{language}, {width} px, {tab}, {'wide' if fonts else 'own'}"
                        with self.subTest(where):
                            page.locator(f"#clTab-{tab}").click()
                            found = page.evaluate(LAYOUT, "main")
                            self.assertEqual(found["problems"], [], where)
                            self.assertGreater(found["lines"], 8, where)
        self.assertEqual(self.trouble, [])

    def test_on_a_small_laptop_the_name_has_the_most_room(self) -> None:
        for language in ("en", "ar"):
            page = self._open(language, viewport={"width": 1366, "height": 768})
            expect(page.locator("#clSide")).to_be_visible()
            widths = page.eval_on_selector_all(
                ".cl-table thead tr:first-child > th", "(all) => all.map((one) => one.offsetWidth)"
            )
            self.assertEqual(max(widths), widths[1], widths)

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            page = self._open(theme=theme)
            seen = page.evaluate(UNREADABLE)
            self.assertGreater(seen["checked"], 30, theme)
            self.assertEqual(seen["weak"], [], theme)

    def test_a_tab_shows_its_courses_and_the_field_looks_in_all_of_them(self) -> None:
        page = self._open()
        take = self._shown(page)
        self.assertIn("SP211", take)
        self.assertNotIn("SP201", take)
        page.get_by_role("tab", name=re.compile("Studying")).click()
        self.assertEqual(self._shown(page), ["SP201", "SP202", "SP203"])
        # By a word of its name, and by its code however it is typed.
        find = page.get_by_label("Find a course")
        for typed, found in (("probab", ["SPL301"]), ("spl 302", ["SPL302"]), ("SP201", ["SP201"])):
            find.fill(typed)
            self.assertEqual(self._shown(page), found, typed)
        find.fill("nothing like it")
        self.assertEqual(self._shown(page), [])
        expect(page.locator("#clNothing")).to_be_visible()
        # Back to the tab that was open.
        find.fill("")
        self.assertEqual(self._shown(page), ["SP201", "SP202", "SP203"])
        expect(page.locator("#clNothing")).to_be_hidden()
        # Another tab ends the search.
        find.fill("probab")
        page.get_by_role("tab", name=re.compile("To take")).click()
        expect(find).to_have_value("")
        self.assertEqual(self._shown(page), take)

    def test_a_course_opens_beside_the_list_and_its_address_is_kept(self) -> None:
        page = self._open()
        been = page.evaluate("history.length")
        side = page.get_by_role("complementary", name="The chosen course")
        first = self._shown(page)[0]
        expect(side.locator("#cdHeading")).to_contain_text(first)
        page.locator('[data-code="SP302"] .cl-name').click()
        expect(side.locator("#cdHeading")).to_contain_text("SP302")
        expect(side.locator("#cdPrereqs")).to_contain_text("SP211")
        expect(page.locator(".cl-row.selected")).to_have_count(1)
        expect(page.locator('[data-code="SP302"] a')).to_have_attribute("aria-current", "true")
        self.assertTrue(page.url.endswith("?course=SP302"), page.url)
        self.assertEqual(
            page.evaluate("history.length"), been, "the way back leads out of the list"
        )
        # The plan map opens with the same course.
        expect(page.get_by_role("link", name="Plan map")).to_have_attribute(
            "href", re.compile(r"/plan-map/\?course=SP302$")
        )
        # An information sign that came with the course works like any other.
        side.locator('[aria-describedby="cdStatusAbout"]').click()
        expect(
            page.locator(".ux-pop, [role=tooltip]").filter(has_text="prerequisites")
        ).to_be_visible()
        page.keyboard.press("Escape")
        # Read again, the same course is there.
        page.reload()
        expect(side.locator("#cdHeading")).to_contain_text("SP302")
        side.get_by_role("button", name="Close").click()
        expect(side).to_be_hidden()
        expect(page.locator('[data-code="SP302"] a')).to_be_focused()
        self.assertTrue(page.url.endswith(LIST), page.url)
        self.assertEqual(self.trouble, [])

    def test_a_course_whose_page_cannot_be_read_opens_there(self) -> None:
        page = self._open()
        address = reverse("student_course_detail_page", args=["SP302"])
        tries = []

        def once(route):
            tries.append(route.request.url)
            route.abort() if len(tries) == 1 else route.continue_()

        page.route(f"**{address}", once)
        page.locator('[data-code="SP302"] .cl-name').click()
        page.wait_for_url(f"**{address}")
        expect(page.get_by_role("heading", level=1)).to_have_text("SP302")
        self.assertEqual(len(tries), 2)

    def test_the_button_of_a_row_adds_that_course_and_opens_nothing_beside(self) -> None:
        page = self._open()
        page.get_by_role("button", name="Add SP211").click()
        page.wait_for_url("**/student/planner/**")
        with live_server_paused(self.server_thread):
            draft = PlannerDraft.objects.get(student_id=sp.SID)
        self.assertEqual(draft.course_codes, ["SP211"])

    def test_on_a_phone_a_row_leads_to_the_page_of_the_course(self) -> None:
        for language in ("en", "ar"):
            page = self._open(language, viewport=PHONE)
            expect(page.locator("#clSide")).to_be_hidden()
            row = page.locator('[data-code="SP302"]')
            row.scroll_into_view_if_needed()
            # Anywhere on it: at the end of its second line, where its name has ended long ago.
            box = row.bounding_box()
            row.click(position={"x": box["width"] * 0.7, "y": box["height"] - 12})
            page.wait_for_url(f"**{reverse('student_course_detail_page', args=['SP302'])}")
            page.locator(".ph-back").click()
            page.wait_for_url(f"**{LIST}*")
            expect(page.locator('[data-code="SP302"]')).to_be_visible()

    def test_on_a_phone_the_sign_opens_the_field_over_the_bar(self) -> None:
        for language, width in (("en", 390), ("ar", 320)):
            page = self._open(language, viewport={"width": width, "height": 844})
            bar = page.locator(".page-header").bounding_box()
            sign, find = page.locator(".cl-find"), page.locator("#clFind")
            self.assertLessEqual(sign.bounding_box()["width"], 44)
            sign.click()
            expect(find).to_be_focused()
            self.assertGreater(sign.bounding_box()["width"], width * 0.8)
            self.assertEqual(page.locator(".page-header").bounding_box(), bar, "the bar moved")
            find.fill("probab")
            self.assertEqual(self._shown(page), ["SPL301"])
            # While there is a word in it, it stays; empty and left, it is a sign again.
            find.blur()
            self.assertGreater(sign.bounding_box()["width"], width * 0.8)
            self.assertEqual(page.evaluate(LAYOUT, "main")["problems"], [])
            find.fill("")
            find.blur()
            self.assertLessEqual(sign.bounding_box()["width"], 44)

    def test_a_long_title_keeps_its_lines_under_the_field(self) -> None:
        for path, field in ((LIST, "#clFind"), ("/student/plan-map/", "#mapFind")):
            for language in ("en", "ar"):
                with self.subTest(path=path, language=language):
                    page = self._page(sp.SID, language, viewport={"width": 360, "height": 800})
                    self._go(page, path)
                    self._a_long_title_keeps_its_lines(page, field)

    def test_without_scripts_every_group_and_button_is_there(self) -> None:
        for viewport in (None, PHONE):
            page = self._open(script=False, **({"viewport": viewport} if viewport else {}))
            codes = self._shown(page)
            self.assertTrue({"SP211", "SP302", "SP201", "SP101", "SP471"} <= set(codes), codes)
            # The field that only the script can use leaves no empty place in the bar either.
            expect(page.locator(".page-find")).to_be_hidden()
        page = self._open(script=False)
        page.get_by_role("button", name="Add SP211").click()
        page.wait_for_url("**/student/planner/**")
