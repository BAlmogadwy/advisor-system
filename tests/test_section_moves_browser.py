"""The pages about moving a student to another section, in a real browser.

What the other modules cannot see:
* nothing cut, off the page, scrolling sideways or printed over other text, at six widths, in
  English and Arabic, with the normal and with wide fonts; every control big enough for a
  finger; every text readable in light and dark;
* a whole visit, from the list to a student's week and back, with the keyboard alone, and with
  JavaScript switched off;
* on a phone the weeks a day at a time;
* no console error, no failed request and nothing that leaves the machine, in any of the above.

The term, its students and the staff are made up (tests/section_moves_support.py).
"""

from __future__ import annotations

import re

import pytest

from core.models import Student
from core.services import section_moves_copy as copy
from tests import section_moves_support as mv
from tests import test_timetable_request_browser as shared
from tests.live_server_idle import live_server_paused
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

LIST = "/ops/section-moves/"
WIDTHS = (1440, 1100, 820, 390, 360, 320)
PHONES = (390, 360, 320)
# On a phone the ways to give a place and the groups of students are strips that a finger moves.
STRIPS = ("scrolls sideways: ul.mv-ways", "scrolls sideways: nav.ux-tabs.mv-tabs")

# How much of the screen a press on each control takes, from its middle up and down: what a rule
# adds around a small link counts, and what lies over it does not, but for the finger's place round
# a sign of information beside it. A field in its label is pressed by the label; on a phone the
# search that is under way takes the page's whole bar.
SMALL_TARGETS = """() => [...document.querySelectorAll('main :is(a[href], button, input, select)')]
  .filter((node) => node.type !== 'hidden' && node.checkVisibility({ checkVisibilityCSS: true }))
  .filter((node) => !(node.closest('.page-header') && document.querySelector('#mvSearch')?.value))
  .map((node) => (node.matches('input') && node.closest('label')) || node)
  .map((node) => {
    node.scrollIntoView({ block: 'center' });
    const [box] = node.getClientRects();
    const x = box.left + box.width / 2, y = box.top + box.height / 2;
    const hit = (at) => { const top = document.elementFromPoint(x, at); return Boolean(top) && (node.contains(top) || (at !== y && Boolean(top.closest('.ux-info')))); };
    let up = y, down = y;
    if (!hit(y)) return [node, 0];
    while (y - up < 60 && hit(up - 1)) up -= 1;
    while (down - y < 60 && hit(down + 1)) down += 1;
    return [node, down - up + 1];
  })
  .filter(([, height]) => height < 43.5)
  .map(([node, height]) => `${node.id || node.parentElement.className} "${node.textContent.trim().slice(0, 30)}": ${height.toFixed(0)}px`)"""

# A field in a label shows on the label that the keyboard is in it.
FOCUS = shared.FOCUS.replace("|| node;", "|| node.closest('.fb-search') || node;", 1)


class _Browsers(shared._Browsers):
    def setUp(self) -> None:
        self.contexts: list = []
        self.trouble: list[str] = []
        self.world = mv.build_world()
        self.people = mv.make_staff()
        self.m1 = mv.url(self.world.sections["CS901 M1"])
        self.addCleanup(self._close)

    def _pages(self) -> list[tuple[str, str, object]]:
        """Every kind of page, with names and sections as long as they come, and who reads it."""
        with live_server_paused(self.server_thread):
            Student.objects.filter(student_id__in=[mv.GAIN, mv.CLASH, mv.FITS_ANY]).update(
                name="SAMPLE ABDULRAHMAN ABDULMOHSEN ABDULLATIF ALMUTAIRI ALSHAMMARI",
                status="ACTIVE WITH LAST ACADEMIC WARNING",
            )
            # Sixteen sections beside one another.
            for n in range(21, 33):
                row = mv.add_section(
                    f"CS901 M{n}", f"SUN/TUE {n - 13:02}:20-{n - 12:02}:10; THU 19:00-20:40 online"
                )
                mv.add_student(4789100 + n)
                mv.register(4789100 + n, row)
            # And one that meets every day, beside others: more days than its line holds.
            row = mv.add_section("XX901 M3", "SUN/MON/TUE/WED/THU 17:00-18:15 online")
            mv.add_student(4789190)
            mv.register(4789190, row)
        pages = [
            ("the list", LIST),
            ("found", f"{LIST}?q=cs"),
            ("nothing found", f"{LIST}?q=zzz&side=F"),
            ("a student who gains", self.m1),
            ("two changes", f"{self.m1}?limit=25&student={mv.WITH_ONE}"),
            ("a student who loses", f"{self.m1}?group=lose"),
            ("a student who cannot move", f"{self.m1}?group=cannot"),
            ("a place without a move", f"{self.m1}?limit=2&need={mv.FITS_ANY}&all=1"),
            ("no place", f"{self.m1}?limit=9&need={mv.NOTHING}"),
            ("what is typed is wrong", f"{self.m1}?limit=abc&need=12x"),
            ("an online section", mv.url(self.world.sections["XX901 M1"])),
            ("a project", mv.url(self.world.sections["CS999 M1"])),
        ]
        # Some of this section's students are not the head's: they are counted, and not named.
        return [(*page, self.people.admin) for page in pages] + [
            ("students of others", self.m1, self.people.head)
        ]

    def _drawn(self, page) -> None:
        """The weeks are there as pictures, and not in words as well."""
        for week in page.locator("#mvRoot [data-week]").all():
            expect(week.locator(".wk-b").first).to_be_visible()
        expect(page.locator("#mvRoot .wk-days").first).to_be_hidden()

    def _day(self, page):
        """The one day of the weeks that is open on a phone."""
        expect(page.locator("#mvRoot [data-week]").first).to_be_hidden()
        day = page.locator("#mvRoot .wk-day").filter(visible=True)
        expect(day).to_have_count(1)
        return day


class TheLayoutTests(_Browsers):
    def _misfits(self, language: str) -> list[str]:
        pages, found = self._pages(), []
        seats = {who.pk: self._page(who, language) for _name, _path, who in pages}
        for name, path, who in pages:
            page = seats[who.pk]
            page.set_viewport_size(shared.DESK)
            self._go(page, path)
            page.add_style_tag(content=shared.STILL)
            for fonts in ("normal", "wide"):
                if fonts == "wide":
                    page.evaluate(WIDE_FONTS)
                    page.evaluate("document.fonts.ready")
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    page.wait_for_function(SETTLED, arg=width)
                    seen = page.evaluate(shared.LAYOUT)
                    self.assertGreater(seen["lines"], 2, "there was nothing to measure")
                    small = page.evaluate(SMALL_TARGETS) if width in PHONES else []
                    where = f"{language}: {name}, {fonts}, {width}"
                    strips = STRIPS if width in PHONES else ()
                    found += [f"{where}: {p}" for p in seen["problems"] if not p.startswith(strips)]
                    found += [f"{where}: too small: {control}" for control in small]
        self.assertEqual(self.trouble, [])
        return found

    def test_nothing_is_cut_overlaps_or_scrolls_and_a_finger_can_hit_every_control(self):
        wrong = self._misfits("en")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_nothing_is_cut_overlaps_or_scrolls_in_arabic_either(self):
        wrong = self._misfits("ar")
        self.assertEqual(wrong, [], "\n".join(["", *wrong]))

    def test_every_text_can_be_read_in_light_and_dark(self):
        pages, weak = self._pages(), []
        for theme in ("light", "dark"):
            seats = {who.pk: self._page(who, theme=theme) for _name, _path, who in pages}
            for name, path, who in pages:
                page = seats[who.pk]
                self._go(page, path)
                page.add_style_tag(content=shared.STILL)
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), theme)
                seen = page.evaluate(shared.UNREADABLE)
                self.assertGreater(seen["checked"], 8, (theme, name))
                weak += [f"{theme}: {name}: {line}" for line in seen["weak"]]
        self.assertEqual(self.trouble, [])
        self.assertEqual(weak, [], "\n".join(["", *weak]))

    def test_the_limits_field_shows_its_edge_a_wrong_number_and_the_keyboard(self):
        colour = """token => {
          const probe = document.body.appendChild(document.createElement('i'));
          probe.style.color = `var(${token})`;
          const said = getComputedStyle(probe).color;
          probe.remove();
          return said;
        }"""
        for theme in ("light", "dark"):
            page = self._page(self.people.head, theme=theme)
            for limit, token in (("", "--control-edge"), ("abc", "--dot-critical")):
                self._go(page, f"{self.m1}?limit={limit}")
                field = page.locator("#mvLimit")
                for edge in (token, "--teal"):
                    said = page.evaluate(colour, edge)
                    expect(field, (theme, limit, edge)).to_have_css("border-top-color", said)
                    field.focus()
            page.context.close()
        self.assertEqual(self.trouble, [])

    def test_a_section_that_is_gone_is_said_in_one_sentence_with_the_way_back(self):
        found = []
        for language in ("en", "ar"):
            page = self._page(self.people.head, language)
            self._go(page, f"{LIST}999999/")
            page.add_style_tag(content=shared.STILL)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function(SETTLED, arg=width)
                seen = page.evaluate(shared.LAYOUT)["problems"]
                small = page.evaluate(SMALL_TARGETS) if width in PHONES else []
                found += [f"{language}, {width}: {problem}" for problem in seen + small]
            page.locator(".empty-state-action").click()
            page.wait_for_url(f"**{LIST}")
        self.assertEqual(self.trouble, [f"404: {LIST}999999/"] * 2)
        self.assertEqual(found, [], "\n".join(["", *found]))


class AVisitTests(_Browsers):
    def _tab_to(self, page, target: str) -> None:
        for _ in range(90):
            page.keyboard.press("Tab")
            if page.evaluate("() => document.activeElement.id") == target:
                self.assertTrue(page.evaluate(FOCUS)["ring"], f"no sign of it on {target}")
                return
        self.fail(f"{target} cannot be reached with Tab")

    def test_from_the_list_to_a_students_week_and_back_with_the_keyboard_alone(self):
        # Wide enough for the student to stand beside the list.
        page = self._page(self.people.head, viewport={"width": 1440, "height": 900})
        self._go(page, LIST)
        self._tab_to(page, "mvSearch")
        page.keyboard.type("cs901 m11")
        page.keyboard.press("Enter")
        page.wait_for_url(re.compile(r"\?q=cs901"))
        expect(page.locator(".mv-courses .mv-course")).to_have_count(1)
        page.locator(".mv-courses tbody a").first.focus()
        page.keyboard.press("Enter")
        page.wait_for_url(f"**{self.m1}")
        self._drawn(page)
        # From here on the page stays, and only its content changes.
        page.evaluate("window.samePage = true")

        self._tab_to(page, "mvLimit")
        page.keyboard.type("2")
        page.keyboard.press("Tab")
        expect(page.locator(".mv-bar")).to_have_count(4)
        # M2 is full now: the best of them goes to M11, and the next one is chosen.
        chosen = page.locator(".mv-list tbody a").nth(1)
        link, name = chosen.get_attribute("id"), chosen.inner_text()
        self._tab_to(page, link)
        page.keyboard.press("Enter")
        expect(page.locator("#mvCardTitle")).to_have_text(name)
        expect(page.locator("#mvStatus")).to_have_text(name)
        expect(page.locator(f"#{link}")).to_be_focused()
        self._drawn(page)
        page.locator("#mvGroup-cannot").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#mvCardTitle")).to_have_text(f"Sample {mv.CLASH}")
        expect(page.locator("#mvGroup-cannot")).to_be_focused()
        page.go_back()
        expect(page.locator("#mvCardTitle")).to_have_text(name)

        page.locator("#mvNeedField").focus()
        page.keyboard.type(str(mv.FITS_M1))
        page.keyboard.press("Enter")
        expect(page.locator("#mvSay")).to_contain_text("fits only in M1")
        expect(page.locator("#mvStatus")).to_contain_text("fits only in M1")
        page.locator("#mvSay > a").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#mvWaysTitle")).to_be_focused()
        self._drawn(page)
        self.assertTrue(page.evaluate("window.samePage"))
        self.assertEqual(self.trouble, [])

    def test_a_row_is_pressed_anywhere_and_the_number_in_it_can_be_marked(self):
        page = self._page(self.people.head)
        self._go(page, self.m1)
        row = page.locator(".mv-list tbody tr").nth(1)
        asked: list[str] = []
        page.on("request", lambda request: asked.append(request.url))
        row.locator(".mv-id bdi").first.dblclick()
        self.assertIn(str(mv.GAIN), page.evaluate("String(getSelection())"))
        self.assertEqual([url for url in asked if "student=" in url], [])
        expect(page.locator("#mvCardTitle")).to_have_text(f"Sample {mv.WITH_ONE}")
        page.evaluate("getSelection().removeAllRanges()")
        row.locator("td").last.click()
        expect(page.locator("#mvCardTitle")).to_have_text(f"Sample {mv.GAIN}")
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_the_student_comes_into_sight_and_back_returns_to_the_list(self):
        # A list that is longer than a phone.
        mv.more_like(self.world, mv.GAIN, 8)
        page = self._page(self.people.head, "ar", viewport=shared.PHONE)
        self._go(page, f"{self.m1}?all=1")
        before = 120
        page.evaluate("(top) => { document.querySelector('main').scrollTop = top; }", before)
        title = page.locator("#mvCardTitle")
        # Whom it shows stands under the list, out of sight.
        expect(title).not_to_be_in_viewport()
        link = page.locator(".mv-list tbody a").nth(2)
        expect(link).to_be_in_viewport(ratio=1)
        name = link.inner_text()
        link.click()
        expect(title).to_have_text(name)
        expect(title).to_be_in_viewport()
        page.go_back()
        expect(title).to_have_text(f"Sample {mv.WITH_ONE}")
        self.assertAlmostEqual(
            page.evaluate("document.querySelector('main').scrollTop"), before, delta=60
        )
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_the_weeks_are_a_day_at_a_time_or_all_of_them(self):
        found = []
        for language in ("en", "ar"):
            page = self._page(self.people.head, language, viewport=shared.PHONE)
            self._go(page, f"{self.m1}?student={mv.GAIN}")
            page.add_style_tag(content=shared.STILL)
            # Sunday is the first day that the move changes.
            expect(self._day(page)).to_have_attribute("data-day", "SUN")
            buttons = page.locator("#mvCard .wk-daybar .wk-day-b")
            expect(buttons.first).to_have_attribute("aria-pressed", "true")
            buttons.nth(1).click()
            day = self._day(page)
            expect(day).to_have_attribute("data-day", "MON")
            # Now one class, and after the move two.
            expect(day.locator(".mv-beside > div").first.locator(".wk-dc")).to_have_count(1)
            expect(day.locator(".mv-beside > div").last.locator(".wk-dc")).to_have_count(2)
            page.locator("#mvCard .wk-day-all").click()
            for week in page.locator("#mvCard [data-week]").all():
                expect(week.locator(".wk-b").first).to_be_visible()
            for width in PHONES:
                page.set_viewport_size({"width": width, "height": 844})
                page.wait_for_function(SETTLED, arg=width)
                seen = page.evaluate(shared.LAYOUT)["problems"]
                found += [f"{language}, {width}: {p}" for p in seen if not p.startswith(STRIPS)]
        self.assertEqual(self.trouble, [])
        self.assertEqual(found, [], "\n".join(["", *found]))

    def test_on_a_phone_the_day_that_is_open_is_the_first_that_changes(self):
        # Only M11 fits who has these two: from Monday and Wednesday to Thursday, and Sunday stays.
        m2, student = self.world.sections["CS901 M2"], 4789200
        mv.add_student(student)
        mv.register(student, m2, *(self.world.sections[name] for name in ("CS904 M1", "CS908 M1")))
        mv.record(student, "CS801", "passed")
        page = self._page(self.people.head, viewport=shared.PHONE)
        self._go(page, f"{mv.url(m2)}?student={student}")
        days = page.locator("#mvCard .wk-daybar .wk-day-b")
        expect(days.first).to_have_attribute("data-day", "SUN")
        expect(days.first).to_have_attribute("aria-pressed", "false")
        expect(self._day(page)).to_have_attribute("data-day", "MON")
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_the_way_that_is_looked_at_stays_in_sight(self):
        for language in ("en", "ar"):
            page = self._page(self.people.head, language, viewport=shared.PHONE)
            self._go(page, f"{self.m1}?limit=2&need={mv.FITS_ANY}&way=4#mvWays")
            stands = "document.querySelector('main').scrollTop"
            before = page.evaluate(stands)
            self.assertGreater(before, 100)
            for number in (4, 3):
                way = page.locator(f"#mvWay-{number}")
                expect(way).to_have_attribute("aria-current", "true")
                expect(way).to_be_in_viewport(ratio=1)
                expect(self._day(page).locator(".wk-dc").first).to_be_visible()
                # The eye is on the ways, so the page stays where it is.
                self.assertAlmostEqual(page.evaluate(stands), before, delta=2)
                page.locator("#mvWay-3").click()
        self.assertEqual(self.trouble, [])

    def test_the_whole_visit_without_any_script(self):
        page = self._page(self.people.head, script=False)
        apply = copy.strings("en")["apply"]
        self._go(page, LIST)
        page.locator("#mvSearch").fill("signals")
        page.locator("#mvSearch").press("Enter")
        expect(page.locator(".mv-courses .mv-course")).to_have_count(1)
        self._go(page, self.m1)
        # Every day is there in words, since no week is drawn.
        expect(page.locator("#mvCard .wk-day").filter(visible=True)).to_have_count(5)
        expect(page.locator("[data-week]").first).to_be_hidden()
        page.locator("#mvLimit").fill("9")
        page.locator("#mvTop").get_by_role("button", name=apply).click()
        expect(page.locator(".mv-bar")).to_have_count(4)
        page.locator("#mvTo").select_option(label="Only to M3")
        page.locator(".mv-where").get_by_role("button", name=apply).click()
        expect(page.locator("#mvGroup-same .ux-tab-count")).to_have_text("4")
        page.locator("#mvNeedField").fill(str(mv.FITS_M1))
        page.locator("#mvNeedGo").click()
        expect(page.locator("#mvSay")).to_contain_text("fits only in M1")
        expect(page.locator("#mvLimit")).to_have_value("9")
        page.locator("#mvSay > a").click()
        expect(page.locator("#mvWays .wk-day").filter(visible=True)).to_have_count(5)
        self.assertEqual(self.trouble, [])
