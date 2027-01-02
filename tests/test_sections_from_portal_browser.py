"""The college's two lists of sections, fetched from the portal (sections-from-portal.js).

First the whole way: the real helper in a real Chromium, this site, and an imitation of the portal.
Then how the part looks, where the helper's answers are made up. Sections and people are invented.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any
from unittest import mock

from django.contrib.auth.models import User
from django.test import override_settings

from core.models import TermSection
from core.portal_helper_views import HELPER
from core.services import db_admin_ops
from core.services.academic_settings import save_defaults
from tests.imitation_portal import SECTIONS, STAFF
from tests.live_server_idle import live_server_paused
from tests.portal_helper_support import (
    IN_A_HURRY,
    SIGNING_IN,
    PortalHelperBrowser,
    changed,
    expect,
)
from tests.test_college_page import AHMAD, HUDA, head, plan, section
from tests.test_college_page import page as college_page
from tests.test_student_planner_browser import SETTLED, WIDE_FONTS
from tests.test_timetable_request_browser import (
    LAYOUT,
    SMALL_TARGETS,
    STILL,
    UNREADABLE,
    _Browsers,
)

PAGE = "/ops/sections-import/"
MEN = [section("M1"), section("M2", AHMAD, serial="2")]
WOMEN = [section("F1", HUDA)]
NO_LIST = "The portal gave no list of sections. Try again later, or choose a page that you saved."
#: The buttons that look like the next one to press.
GREEN = "main .btn-primary:visible"


def _needs_a_folder(test: Any) -> None:
    """The page keeps what it previewed in the folder of the site, and a backup is made before it
    writes: both of their own here."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    for one in (
        override_settings(BASE_DIR=folder.name),
        mock.patch.object(db_admin_ops, "create_backup_snapshot", lambda: {"ok": True}),
    ):
        one.__enter__()
        test.addCleanup(one.__exit__, None, None, None)


#: A file carried over this point, and dropped there: does the page keep the browser from opening it?
DROPS = """([x, y]) => ['dragover', 'drop'].map(kind => {
  const one = new DragEvent(kind, { bubbles: true, cancelable: true });
  document.elementFromPoint(x, y).dispatchEvent(one);
  return one.defaultPrevented;
})"""


class SectionsFromThePortalTests(PortalHelperBrowser):
    def setUp(self) -> None:
        super().setUp()
        _needs_a_folder(self)
        plan("CS", "CS111", "أساسيات البرمجة")
        # 1448/2 is being planned, and 1448/1 is running.
        self.portal.lists = {"1448/2 M": MEN, "1448/2 F": WOMEN}

    def _hurried(self, folder: str) -> Path:
        return changed(folder, "portal.js", *IN_A_HURRY)

    def _open_it(self, helper: Path | None = HELPER, language: str = "en") -> Any:
        return self._open(helper, language, PAGE)

    def _fetch(self, page: Any, name: str = "Fetch both lists") -> None:
        page.get_by_role("button", name=name).click()

    def _fetch_and_sign_in(self, page: Any) -> Any:
        tab = self._portal_tab(page, "Fetch both lists")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        return tab

    def _said(self, page: Any, words: str) -> None:
        expect(page.locator("#siPortalSaid")).to_have_text(words, timeout=20_000)

    def _shows(self, page: Any, name: str, *sections: str) -> None:
        """The preview of this list, by the name that stands in the place of the file."""
        expect(page.locator("#oracleFileName")).to_have_text(re.compile(name), timeout=20_000)
        expect(page.locator("#figures")).to_be_visible(timeout=20_000)
        expect(page.locator("#tbody .si-section > bdi")).to_have_text(list(sections))

    def _side(self, page: Any, name: str) -> Any:
        return page.locator("#siLists button", has_text=re.compile(f"^{name}"))

    def _insert(self, page: Any, count: int) -> None:
        page.locator("#insertBtn").click()
        asked = page.get_by_role("dialog").get_by_role("textbox")
        asked.fill(f"IMPORT {count}")
        asked.press("Enter")
        expect(page.locator("#statusNote")).to_contain_text("Done: ")

    def _green(self, page: Any) -> list[str]:
        return page.locator(GREEN).all_inner_texts()

    def _here(self) -> set[tuple[str, str, str]]:
        with live_server_paused(self.server_thread):
            return set(TermSection.objects.values_list("academic_year", "term", "section"))

    def _posts(self) -> list[str]:
        return [one.partition(".do ")[2] for one in self.portal.asked if one.startswith("POST")]

    # ── the whole way ──

    def test_one_press_brings_both_lists_and_each_is_looked_at_before_it_is_written(self) -> None:
        page = self._open_it()
        self.assertEqual(self._green(page), ["Fetch both lists"])
        tab = self._portal_tab(page, "Fetch both lists")
        expect(page.locator("#siPortalSaid")).to_contain_text("Sign in there, in its own tab.")
        # Whoever closed that tab by mistake can press again.
        expect(page.locator("#siFetch")).to_be_enabled()
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        # It goes on by itself, with the men.
        self._shows(page, "^Men .*1448-2.html$", "M1", "M2")
        expect(page.locator("#fileFacts")).to_contain_text("Term 2, 1448")
        self._said(page, "")
        self.assertEqual(self._green(page), ["Insert 2 sections"])
        self.assertEqual(self._here(), set())
        handed_in = page.evaluate("document.getElementById('oracleFile').files[0].text()")
        self.assertIn("أساسيات البرمجة", handed_in)
        for secret in (STAFF, *self.portal.sessions, "jsessionid", "href", "<script", "<input"):
            self.assertNotIn(secret, handed_in)

        self._insert(page, 2)
        men = {("1448", "2", "M1"), ("1448", "2", "M2")}
        self.assertEqual(self._here(), men)
        self.assertEqual(self._green(page), ["Show the women’s list"])
        page.get_by_role("button", name="Show the women’s list").click()
        self._shows(page, "^Women .*1448-2.html$", "F1")
        self.assertEqual(self._green(page), ["Insert 1 section"])
        self._insert(page, 1)
        self.assertEqual(self._here(), {*men, ("1448", "2", "F1")})
        # Nothing is left to do, and the page shows that both are in.
        self.assertEqual(self._green(page), [])
        for name in ("Men inserted", "Women inserted"):
            expect(page.get_by_role("button", name=name, exact=True)).to_be_visible()

        # One reading of each, and nothing else of the portal but its sign-in and the empty form.
        self.assertEqual(self._posts(), ["1448/2 M", "1448/2 F"])
        forms = {f"GET {SECTIONS} preEx"}
        self.assertEqual(
            {one for one in self.portal.asked if one.startswith("GET")} - forms, SIGNING_IN
        )
        self.assertEqual(self.trouble, [])

    def test_either_list_can_be_looked_at_and_previewed_again(self) -> None:
        page = self._open_it()
        self._fetch_and_sign_in(page)
        self._shows(page, "^Men ", "M1", "M2")
        men, women = (self._side(page, name) for name in ("Men", "Women"))
        women.click()
        self._shows(page, "^Women ", "F1")
        for one, pressed in ((men, "false"), (women, "true")):
            expect(one).to_have_attribute("aria-pressed", pressed)
        self._insert(page, 1)
        self.assertEqual(self._green(page), ["Show the men’s list"])
        # The same list once more: the button that writes is back, and is the only green one.
        page.get_by_role("button", name="Preview again").click()
        expect(page.locator("#insertBtn")).to_be_visible()
        self.assertEqual(self._green(page), ["Insert 1 section"])
        # The portal is asked again only on a press of its own.
        self.assertEqual(self._posts(), ["1448/2 M", "1448/2 F"])
        self.portal.lists["1448/2 M"] = [*MEN, section("M3", serial="3")]
        self._fetch(page, "Fetch again")
        self._shows(page, "^Men ", "M1", "M2", "M3")
        expect(page.locator(".si-written:visible")).to_have_count(0)
        self.assertEqual(self.trouble, [])

    def test_while_a_list_is_written_it_stays_the_one_that_is_shown(self) -> None:
        page = self._open_it()
        self._fetch_and_sign_in(page)
        self._shows(page, "^Men ", "M1", "M2")
        held: list[Any] = []
        page.route("**/ops/sections-import/insert/", lambda route: held.append(route))
        page.locator("#insertBtn").click()
        asked = page.get_by_role("dialog").get_by_role("textbox")
        asked.fill("IMPORT 2")
        asked.press("Enter")
        self._until(lambda: held)
        expect(page.get_by_role("dialog")).to_be_hidden()
        women = self._side(page, "Women").bounding_box()
        page.mouse.click(women["x"] + women["width"] / 2, women["y"] + women["height"] / 2)
        page.wait_for_timeout(500)
        self._shows(page, "^Men ", "M1", "M2")
        # Nor does the browser open a file that is dropped there: that would leave the page.
        place = page.locator("#siDropzone").bounding_box()
        middle = [place["x"] + place["width"] / 2, place["y"] + place["height"] / 2]
        self.assertEqual(page.evaluate(DROPS, middle), [True, True])
        held.pop().continue_()
        expect(page.locator("#statusNote")).to_contain_text("Done: ")
        self._side(page, "Women").click()
        self._shows(page, "^Women ", "F1")

    # ── what the portal has ──

    def test_while_the_next_term_has_no_lists_those_of_the_running_one_come(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.portal.lists = {"1448/1 M": MEN, "1448/1 F": WOMEN}
            page = self._open_it(self._hurried(folder))
            self._fetch_and_sign_in(page)
            self._shows(page, "^Men .*1448-1.html$", "M1", "M2")
            expect(page.locator("#fileFacts")).to_contain_text("Term 1, 1448")
            self._said(
                page,
                "The portal gave no lists of term 2, 1448, so these are of term 1, 1448.",
            )
            self.assertEqual(list(dict.fromkeys(self._posts())), [
                "1448/2 M", "1448/2 F", "1448/1 M", "1448/1 F",
            ])  # fmt: skip

    def test_one_side_alone_is_taken_and_the_other_named(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            helper = self._hurried(folder)
            for side, shown, other in (("M", "^Men ", "Women"), ("F", "^Women ", "Men")):
                rows = MEN[:1] if side == "M" else WOMEN
                self.portal.lists = {f"1448/2 {side}": rows}
                page = self._open_it(helper)
                self._fetch_and_sign_in(page)
                self._shows(page, shown, f"{side}1")
                self._said(page, f"The portal gave no list for {other.lower()}.")
                expect(self._side(page, other)).to_be_disabled()
                self._insert(page, 1)
                self.assertEqual(self._green(page), [])
                # An older term is not asked for where the next one has a list.
                self.assertEqual(
                    {one.split()[0] for one in self._posts()}, {"1448/2"}, self._posts()
                )
                self._close()
                self.portal.asked.clear()

    def test_without_any_list_it_says_so_and_can_be_asked_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.portal.lists = {}
            page = self._open_it(self._hurried(folder))
            self._fetch_and_sign_in(page)
            self._said(page, NO_LIST)
            expect(page.locator("#siLists")).to_be_hidden()
            expect(page.locator("#figures")).to_be_hidden()
            self.assertEqual(self._green(page), ["Fetch both lists"])
            self.portal.lists = {"1448/2 M": MEN, "1448/2 F": WOMEN}
            self._fetch(page)
            self._shows(page, "^Men ", "M1", "M2")
            self._said(page, "")

    # ── what goes wrong ──

    def test_one_list_without_the_other_is_not_taken_when_the_portal_gives_no_answer(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._open_it(self._hurried(folder))
            self.portal.silent = [f"POST {SECTIONS} 1448/2 F"] * 3
            self._fetch_and_sign_in(page)
            self._said(page, "The portal did not answer in time. Try again in a minute.")
            self.assertEqual(self.portal.silent, [])
            expect(page.locator("#siLists")).to_be_hidden()
            expect(page.locator("#oracleFileName")).to_have_text("Choose a file or drop it here")
            self.assertEqual(self._green(page), ["Fetch both lists"])
            # Once more, and it does.
            self._fetch(page)
            self._shows(page, "^Men ", "M1", "M2")

    def test_another_list_than_the_one_that_was_asked_for_is_not_taken(self) -> None:
        unknown = "The portal showed a page that the helper does not know."
        self.portal.lists = {**self.portal.lists, "1448/1 M": MEN}
        page = self._open_it()
        for self.portal.instead in ({"1448/2 M": "1448/2 F"}, {"1448/2 M": "1448/1 M"}):
            if self.portal.sessions:
                self._fetch(page)
            else:
                self._fetch_and_sign_in(page)
            self._said(page, unknown)
            expect(page.locator("#siLists")).to_be_hidden()
            page.evaluate("document.getElementById('siPortalSaid').textContent = ''")
        # A form is filled in only where the portal sends it to this page.
        self.portal.instead = {}
        self.portal.lists_from = "changeMarks.do"
        before = len(self._posts())
        self._fetch(page)
        self._said(page, unknown)
        self.assertEqual(len(self._posts()), before)
        # And nothing is asked for but a list of a term and a side.
        for odd in (
            {"year": "1448", "term": "2", "side": "X"},
            {"year": "1448", "term": "4", "side": "M"},
            {"year": "2026", "term": "2", "side": "M"},
            {},
        ):
            answer = page.evaluate("(odd) => window.PortalHelper.ask('sections', odd)", odd)
            self.assertEqual(answer, {"ok": False, "why": "helper"}, odd)
        # How it stands at the portal is asked with a form that the helper knows.
        self.portal.asked.clear()
        page.evaluate("window.PortalHelper.ask('state', { kind: 'constructor' })")
        self.assertEqual(self.portal.asked, ["GET studentStudyPlanEnquiryEng.do preEx"])

    def test_an_answer_that_never_comes_is_asked_for_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = self._open_it(self._hurried(folder))
            self.portal.silent = [f"POST {SECTIONS} 1448/2 M", f"POST {SECTIONS} 1448/2 F"]
            self._fetch_and_sign_in(page)
            self._shows(page, "^Men ", "M1", "M2")
            self.assertEqual(self.portal.silent, [])
            self.assertEqual(self._posts(), ["1448/2 M"] * 2 + ["1448/2 F"] * 2)

    def test_whose_session_is_over_signs_in_again_and_it_goes_on(self) -> None:
        page = self._open_it()
        tab = self._fetch_and_sign_in(page)
        self._shows(page, "^Men ", "M1", "M2")
        self.portal.sign_out_everybody()
        self._fetch(page, "Fetch again")
        # The old lists are gone at once: nothing can be inserted that is not asked for any more.
        expect(page.locator("#insertBtn")).to_be_hidden()
        expect(page.locator("#siPortalSaid")).to_contain_text("Sign in there, in its own tab.")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        self._shows(page, "^Men ", "M1", "M2")
        self.assertEqual(len(page.context.pages), 2)

    def test_a_second_press_takes_the_place_of_one_that_still_waits(self) -> None:
        page = self._open_it()
        tab = self._portal_tab(page, "Fetch both lists")
        expect(page.locator("#siPortalSaid")).to_contain_text("Sign in there")
        self._fetch(page)
        expect(page.locator("#siPortalSaid")).to_contain_text("Sign in there")
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        self._shows(page, "^Men ", "M1", "M2")
        # The first press would have looked again by now.
        page.wait_for_timeout(4500)
        self.assertEqual(self._posts(), ["1448/2 M", "1448/2 F"])
        self.assertEqual(len(page.context.pages), 2)

    def test_whoever_signs_in_very_late_is_noticed_on_coming_back(self) -> None:
        """After ten minutes the portal is asked no more, until the person is back on the page."""
        page = self._open_it()
        words = (HELPER.parents[1] / "static/js/sections-from-portal.js").read_text(
            encoding="utf-8"
        )
        self.assertEqual(words.count("LOOKS = 300"), 1)
        one_look = words.replace("LOOKS = 300", "LOOKS = 1")
        page.route(
            "**/js/sections-from-portal*",
            lambda route: route.fulfill(body=one_look, content_type="text/javascript"),
        )
        page.reload()
        tab = self._fetch_and_sign_in(page)
        self._until(lambda: tab.url.endswith("staffWelcomePage.do"))
        page.wait_for_timeout(4500)
        expect(page.locator("#siPortalSaid")).to_contain_text("Sign in there")
        self.assertEqual(self._posts(), [])
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self._shows(page, "^Men ", "M1", "M2")

    def test_a_closed_tab_is_said_and_opened_again(self) -> None:
        page = self._open_it()
        self._portal_tab(page, "Fetch both lists").close()
        self._said(page, "The portal’s tab is closed. Press the button again.")
        self.assertEqual(self._green(page), ["Fetch both lists"])
        self._fetch_and_sign_in(page)
        self._shows(page, "^Men ", "M1", "M2")

    def test_a_file_chosen_by_hand_is_not_replaced_by_a_list_that_comes_late(self) -> None:
        page = self._open_it()
        tab = self._portal_tab(page, "Fetch both lists")
        expect(page.locator("#siPortalSaid")).to_contain_text("Sign in there")
        mine = college_page(section("M7"), header=head(term="الثاني"))
        page.locator("#oracleFile").set_input_files(
            {"name": "mine.html", "mimeType": "text/html", "buffer": mine}
        )
        self._said(page, "")
        self.assertEqual(self._green(page), ["Preview"])
        tab.locator("#signIn").click()
        tab.locator("#yes").click()
        self._until(lambda: tab.url.endswith("staffWelcomePage.do"))
        page.wait_for_timeout(4500)
        expect(page.locator("#oracleFileName")).to_have_text("mine.html")
        self.assertEqual(self._posts(), [])
        # A list that is there gives way to a file, and its button to "Preview".
        self._fetch(page)
        self._shows(page, "^Men ", "M1", "M2")
        page.locator("#oracleFile").set_input_files(
            {"name": "mine.html", "mimeType": "text/html", "buffer": mine}
        )
        page.locator("#parseBtn").click()
        self._shows(page, "^mine.html$", "M7")
        self._insert(page, 1)
        self.assertEqual(self._green(page), [])
        expect(page.locator(".si-written:visible")).to_have_count(0)

    def test_without_the_helper_or_with_an_old_one_it_says_where_to_get_it(self) -> None:
        version = json.loads((HELPER / "manifest.json").read_text(encoding="utf-8"))["version"]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            old = changed(folder, "manifest.json", (f'"{version}"', '"0.9"'))
            for helper in (None, old):
                page = self._open_it(helper)
                self._fetch(page)
                self._said(page, "This Chrome has no helper for this page, or an old one.")
                page.get_by_role("link", name="Add or update the helper").click()
                expect(page).to_have_url(re.compile("/ops/portal-helper/$"))
                self.assertEqual(self.portal.asked, [])
                self._close()


#: The helper, as the page hears it. ``answers`` has what it says to each question: by its name, or
#: by its name with the term and the side. Without ``here`` it is not in this Chrome.
HELPER_SAYS = """({ here, answers }) => {
  const from = 'student-pages-helper';
  const say = (words) => window.postMessage({ from, ...words }, location.origin);
  window.addEventListener('message', ({ data }) => {
    if (data?.to !== from) return;
    const { id, ask, year, term, side } = data;
    say({ id, answer: answers[`${ask} ${year}/${term} ${side}`] || answers[ask] || { ok: true } });
  });
  if (here) document.addEventListener('DOMContentLoaded', () =>
    setTimeout(() => say({ hello: document.getElementById('siPortal').dataset.version }), 50));
}"""
_NONE = {"ok": False, "why": "no_list"}


def _list(side: str, *rows: str, term: str = "الثاني") -> dict[str, Any]:
    return {"ok": True, "html": college_page(*rows, header=head(side, term=term)).decode()}


#: What the part can show, from its first look to its longest sentences.
STATES: dict[str, dict[str, Any]] = {
    "nothing pressed yet": {},
    "no helper": {"here": False, "says": "This Chrome has no helper"},
    "signing in": {
        "answers": {"sections": {"why": "signed_out"}, "state": {"state": "elsewhere"}},
        "says": "If that tab stays empty",
    },
    "the portal is closed": {
        "answers": {"sections": {"why": "closed"}, "state": {"state": "closed"}},
        "says": "tab is closed",
    },
    "no answer": {"answers": {"sections": {"why": "slow"}}, "says": "did not answer in time"},
    "no list": {"answers": {"sections": _NONE}, "says": "gave no list of sections"},
    "an older term, and one side": {
        "answers": {
            "sections": _NONE,
            "sections 1448/1 M": _list("M", *MEN, term="الأول"),
        },
        "says": "so these are of term 1, 1448. The portal gave no list for women.",
    },
    "both lists": {
        "answers": {
            "sections 1448/2 M": _list("M", *MEN),
            "sections 1448/2 F": _list("F", *WOMEN),
        },
        "both written": True,
    },
}


@override_settings(PORTAL_HELPER_USERS=frozenset({"si-boss"}))
class HowThePartLooksTests(_Browsers):
    def _invent(self) -> None:
        _needs_a_folder(self)
        save_defaults(1448, 2, 1448, 1)
        plan("CS", "CS111", "أساسيات البرمجة")
        self.boss = User.objects.create_superuser("si-boss", password="x")

    def _open(self, state: str, language: str = "en", **look: Any) -> Any:
        what = STATES[state]
        page = self._page(self.boss, language, **look)
        says = {"here": what.get("here", True), "answers": what.get("answers", {})}
        page.add_init_script(f"({HELPER_SAYS})({json.dumps(says)})")
        self._go(page, PAGE)
        page.add_style_tag(content=STILL + ".ux-overflow-btn { display: none !important; }")
        if state == "nothing pressed yet":
            return page
        page.locator("#siFetch").click()
        if "says" in what and language == "en":
            expect(page.locator("#siPortalSaid")).to_contain_text(what["says"])
        elif "says" in what:
            expect(page.locator("#siPortalSaid")).not_to_have_text(re.compile("^$|جارٍ"))
        if any(answer.get("html") for answer in says["answers"].values()):
            expect(page.locator("#figures")).to_be_visible(timeout=20_000)
        if what.get("both written"):
            # As if both had been inserted: the sign stands beside each name.
            page.evaluate(
                "for (const one of document.querySelectorAll('.si-written')) one.hidden = false"
            )
        return page

    def test_nothing_is_cut_at_any_width(self) -> None:
        for language in ("en", "ar"):
            for state in STATES:
                page = self._open(state, language)
                for fonts in ("own", "wide"):
                    if fonts == "wide":
                        page.evaluate(WIDE_FONTS)
                    for width in (1440, 1100, 1025, 820, 390, 320):
                        where = f"{language}, {state}, {fonts} letters, {width} px"
                        with self.subTest(where):
                            page.set_viewport_size({"width": width, "height": 900})
                            page.wait_for_function(SETTLED, arg=width)
                            seen = page.evaluate(LAYOUT, "main")
                            strip = "scrolls sideways: div.ux-tabs" if width < 400 else "-"
                            bad = [one for one in seen["problems"] if not one.startswith(strip)]
                            self.assertEqual(bad, [], where)
                            self.assertGreater(seen["lines"], 15, where)
                            if width < 400:
                                self.assertEqual(page.evaluate(SMALL_TARGETS, "main"), [], where)
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            for state in ("no helper", "an older term, and one side", "both lists"):
                seen = self._open(state, theme=theme).evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 15, (theme, state))
                self.assertEqual(seen["weak"], [], (theme, state))

    def test_on_the_arabic_page_every_word_is_arabic(self) -> None:
        """But for the name of Chrome. And the numbers of a list's name stand in their order."""
        for state in STATES:
            page = self._open(state, "ar")
            words = page.locator("#siPortal").inner_text()
            self.assertEqual(
                set(re.findall("[A-Za-z]{2,}", words)) - {"Chrome"}, set(), (state, words)
            )
        expect(page.locator("#siLists button")).to_have_text(
            [re.compile("طلاب"), re.compile("طالبات")]
        )
        # Read from left to right, as the name of a file is, whatever stands before it.
        at = page.evaluate("""() => {
          const text = document.getElementById('oracleFileName').firstChild;
          const place = (sign) => { const range = document.createRange();
            range.setStart(text, text.data.indexOf(sign));
            range.setEnd(text, text.data.indexOf(sign) + sign.length);
            return range.getBoundingClientRect().left; };
          return [place('1448'), place('-2'), place('.html')];
        }""")
        self.assertEqual(at, sorted(at))


def test_the_imitated_helper_speaks_as_the_real_one() -> None:
    assert "'student-pages-helper'" in (HELPER / "site.js").read_text(encoding="utf-8")
