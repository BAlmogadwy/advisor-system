"""The page where sections are imported, in a real browser (sections_import.html).

A file is read before anything is written: what it would change is said section by section, the words
that allow it are typed, and another file or another choice takes the preview back. Nothing is cut
at any width, in English and Arabic and in fonts as wide as CI's. Sections and people are made up.
"""

from __future__ import annotations

import re
import tempfile
from unittest import mock

from django.contrib.auth.models import User
from django.test import override_settings

from core.models import (
    AcademicSettings,
    ProgrammeRequirement,
    SectionInstructor,
    Student,
    TermSection,
    TermSectionProgram,
)
from core.services import db_admin_ops, people_names
from tests.test_college_page import AHMAD, HUDA, bare, page, plan, read, section, times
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

PAGE = "/ops/sections-import/"
COMPUTER = {"width": 1440, "height": 900}
WIDTHS = (1440, 1280, 1100, 820, 390, 360, 320)
NOURA = "نورة عبدالعزيز عبدالرحمن آل للتجربة"
LONG_COURSE = "إدارة مشاريع البرمجيات وريادة الأعمال الرقمية في المؤسسات"
DAYS = ("SUN", "MON", "TUE", "WED", "THU")


def oracle(*sections: tuple[str, str, str, tuple[str, ...]]) -> bytes:
    """The older report: (course name, course, section, its days), all from 09:00 to 10:15."""
    said = []
    for name, course, label, days in sections:
        code, number = re.fullmatch(r"([A-Z]+)(\d+)", course).groups()
        cells = "".join(
            f'<td bgcolor="{"#ff0000" if day in days else "#ffffff"}">&nbsp;</td>' for day in DAYS
        )
        said.append(
            f"<tr><td>إسم المقرر : {name} الرمز : {code} الرقم : {number} الشعبة : {label}"
            " المتاح : 30 المسجلين : 12</td></tr>"
            "<tr><td><table><tr><td>من</td><td>إلى</td></tr>"
            f"<tr><td>09:00</td><td>10:15</td>{cells}<td>172FA004</td></tr></table></td></tr>"
        )
    return f"<html><body><table>{''.join(said)}</table></body></html>".encode()


REPORT = oracle(("Programming", "CS111", "M1", ("SUN", "TUE")), ("Ethics", "GS103", "F7", ("MON",)))


class TheImportOfSectionsTests(_Browsers):
    def _invent(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for one in (
            override_settings(BASE_DIR=folder.name),
            mock.patch.object(
                db_admin_ops,
                "create_backup_snapshot",
                lambda: {"ok": True, "backup_file": "db_test.sqlite3"},
            ),
        ):
            one.__enter__()
            self.addCleanup(one.__exit__, None, None, None)
        AcademicSettings.objects.update_or_create(
            pk=1, defaults={"current_year": 1448, "current_term": 1}
        )
        self.boss = User.objects.create_superuser("si-boss", password="x")
        for program in ("AI", "CS", "DS2"):
            plan(program, "CS111", "أساسيات البرمجة")
        read(
            page(
                section(),
                section("M2", AHMAD, serial="2"),
                section("M3", HUDA, serial="3"),
                section("M4", AHMAD, serial="4"),
                section("M5", HUDA, serial="5"),
            )
        )
        read(page(bare("M5")))
        # Noura advises students of the other side: is the teacher of this page the same person?
        ((_, who),) = people_names.settle(
            [people_names.Incoming(NOURA)], "advisor", source="portal"
        ).people.items()
        people_names.write_advisor("5", NOURA, "n@example.test", "CS", who)
        Student.objects.create(student_id=4400001, program="CS", section="F", advisor_id="5")
        self.noura = who
        #: M1 at another time, M2 with another teacher, M3 closed, M4 not there, M5 open again,
        #: M6 new, and GS491 new and in no plan.
        self.college = page(
            section(sun="", tue="08:00-09:15"),
            section("M2", HUDA, serial="2"),
            bare("M3", "3"),
            section("M5", HUDA, serial="5"),
            section("M6", NOURA, serial="6", registered="3", capacity="25"),
            section("M1", "", serial="7", dept="GS", number="491", course_name=LONG_COURSE),
        )

    def _open(self, language: str = "en", viewport: dict = COMPUTER, **more):
        opened = self._page(self.boss, language, viewport=viewport, **more)
        self._go(opened, PAGE)
        return opened

    def _choose(self, opened, raw: bytes, name: str = "page.html") -> None:
        opened.locator("#oracleFile").set_input_files(
            {"name": name, "mimeType": "text/html", "buffer": raw}
        )

    def _preview(self, opened, raw: bytes, *programs: str) -> None:
        self._choose(opened, raw)
        for program in programs:
            opened.locator(f'.chip-toggle:has([value="{program}"])').click()
        opened.locator("#parseBtn").click()
        expect(opened.locator("#figures")).to_be_visible()

    def _rows(self, opened) -> list[str]:
        """The sections in sight, as "CS111 M1"."""
        return opened.eval_on_selector_all(
            "#tbody tr",
            "(rows) => rows.filter((r) => r.checkVisibility()).map((r) => r.querySelector('th bdi')"
            ".textContent + ' ' + r.querySelector('.si-section bdi').textContent)",
        )

    def _tab(self, opened, name: str) -> None:
        opened.get_by_role("tab", name=re.compile(name)).click()

    def _say(self, opened, words: str) -> None:
        """Press the button that writes, type the words, and agree."""
        opened.locator("#insertBtn").click()
        opened.get_by_role("dialog").get_by_role("textbox").fill(words)
        opened.get_by_role("dialog").get_by_role("button", name=re.compile("^Insert ")).click()

    # ── the college's page ──

    def test_the_colleges_page_is_shown_section_by_section(self) -> None:
        opened = self._open()
        expect(opened.locator("#noPreview")).to_contain_text("No preview yet")
        expect(opened.locator("#insertBtn")).to_be_hidden()
        self._preview(opened, self.college)
        figures = opened.locator("#figures dl > div:not([hidden])").all_inner_texts()
        self.assertEqual(
            [one.replace("\n", " ") for one in figures],
            [
                "Sections 5",
                "New 2",
                "Already here 3",
                "New times 1",
                "New teacher 1",
                "In no study plan 1",
            ],
        )
        expect(opened.locator("#mergeOnly")).to_have_text(
            "1 section here is not on the page and stays as it is."
        )
        # The page says its own term, and needs no programs.
        expect(opened.locator("#oracleOptions")).to_be_hidden()
        expect(opened.locator("#fileFacts")).to_contain_text("Term 1, 1448")
        # One row for a section, whose meetings on two days stand together.
        self.assertEqual(
            self._rows(opened), ["CS111 M1", "CS111 M2", "CS111 M5", "CS111 M6", "GS491 M1"]
        )
        moved = opened.locator("#tbody tr").nth(0)
        expect(moved.locator(".si-times")).to_have_text(
            "Tue 08:00–09:15Wed 10:30–11:45was Sun, Wed 10:30–11:45"
        )
        expect(moved.locator(".si-result")).to_have_text("Changed")
        other = opened.locator("#tbody tr").nth(1)
        expect(other.locator(".si-teacher")).to_have_text(f"{HUDA}was {AHMAD}")
        expect(other.locator(".si-for")).to_have_text("All programs")
        expect(opened.locator("#tbody tr").nth(2).locator(".si-result")).to_have_text("")
        expect(opened.locator("#tbody tr").nth(3).locator(".si-seats")).to_have_text("3 of 25")
        expect(opened.locator("#tbody tr").nth(4).locator(".si-for")).to_have_text("None")
        self.assertEqual(self.trouble, [])

    def test_a_tab_and_the_field_show_some_of_the_sections(self) -> None:
        opened = self._open()
        self._preview(opened, self.college)
        every = self._rows(opened)
        self._tab(opened, "^New")
        self.assertEqual(self._rows(opened), ["CS111 M6", "GS491 M1"])
        self._tab(opened, "^Changed")
        self.assertEqual(self._rows(opened), ["CS111 M1", "CS111 M2"])
        find = opened.get_by_role("searchbox", name="Find by course, section, day, room or teacher")
        # Inside the open tab; every word has to be there, in any order.
        for typed, found in (("m2", ["CS111 M2"]), ("tue 111", ["CS111 M1"]), ("gs491", [])):
            find.fill(typed)
            self.assertEqual(self._rows(opened), found, typed)
        expect(opened.locator("#noRows")).to_be_visible()
        self._tab(opened, "^All")
        self.assertEqual(self._rows(opened), ["GS491 M1"])
        expect(opened.locator("#rowSummary")).to_have_text("1 of 5 sections")
        find.fill("")
        self.assertEqual(self._rows(opened), every)
        # What is no section of the table is looked at in a tab of its own.
        self._tab(opened, "^Closed")
        expect(opened.locator("#closedList li")).to_have_count(1)
        expect(opened.locator("#closedList")).to_contain_text("CS111 M3")
        expect(opened.locator("#rowsBox")).to_be_hidden()
        find.fill("M5")
        expect(opened.locator("#rowsBox")).to_be_visible()
        self.assertEqual(self._rows(opened), ["CS111 M5"])
        self._tab(opened, "^Open again")
        expect(opened.locator("#openedList")).to_contain_text("CS111 M5")

    def test_the_words_are_typed_exactly_and_then_the_sections_are_there(self) -> None:
        opened = self._open()
        self._preview(opened, self.college)
        # The question about a name is one press away, and its answer is sent.
        waiting = opened.get_by_role("button", name="1 name without an answer")
        waiting.click()
        answer = opened.get_by_label(f"Answer for {NOURA}")
        expect(answer).to_be_focused()
        answer.select_option(str(self.noura.pk))
        expect(waiting).to_be_hidden()
        opened.locator("#insertBtn").click()
        agree = opened.get_by_role("dialog").get_by_role("button", name="Insert 5 sections")
        expect(agree).to_be_disabled()
        opened.get_by_role("dialog").get_by_role("button", name="Cancel").click()
        self._say(opened, "import 5")
        expect(
            opened.locator(".ux-toast, .toast, [role=status], [role=alert]")
            .filter(has_text="with the exact letters")
            .first
        ).to_be_visible()
        self.assertEqual(self._db(lambda: TermSection.objects.filter(section="M6").count()), 0)
        self._say(opened, "IMPORT 5")
        done = opened.locator("#statusNote")
        expect(done).to_have_attribute("data-tone", "done")
        expect(done).to_contain_text("Done: 2 new sections and 3 existing ones")
        expect(opened.locator("#insertBtn")).to_be_hidden()
        with_noura = self._db(
            lambda: SectionInstructor.objects.get(section="M6").instructor.person_id
        )
        self.assertEqual(with_noura, self.noura.pk)
        self.assertEqual(
            self._db(times), {("TUE", "08:00", "09:15", ""), ("WED", "10:30", "11:45", "")}
        )
        self.assertEqual(
            set(self._db(lambda: list(TermSection.objects.values_list("section", "closed")))),
            {
                ("M1", False),
                ("M2", False),
                ("M3", True),
                ("M4", False),
                ("M5", False),
                ("M6", False),
            },
        )
        self.assertEqual(self.trouble, [])

    def test_what_changed_meanwhile_is_refused_and_asks_for_a_new_preview(self) -> None:
        opened = self._open()
        self._preview(opened, self.college)
        self._db(lambda: TermSection.objects.filter(section="M2").update(available_capacity=3))
        self._say(opened, "IMPORT 5")
        expect(opened.locator("#statusNote")).to_have_attribute("data-tone", "critical")
        expect(opened.locator("#figures")).to_be_hidden()
        expect(opened.locator("#insertBtn")).to_be_hidden()
        self.assertEqual(self._db(lambda: TermSection.objects.filter(section="M6").count()), 0)

    # ── the older report ──

    def test_an_oracle_report_needs_a_program_and_keeps_the_choice_that_was_shown(self) -> None:
        opened = self._open()
        self._preview(opened, REPORT)
        note = opened.locator("#statusNote")
        expect(note).to_contain_text("choose at least one program")
        expect(opened.locator("#insertBtn")).to_be_disabled()
        # CS111 M1 has its programs from before.
        expect(opened.locator("#unassigned")).to_have_text("Without a program1")
        # A choice takes the preview back: nothing is written that was not shown.
        opened.locator('.chip-toggle:has([value="AI"])').click()
        expect(opened.locator("#figures")).to_be_hidden()
        expect(opened.locator("#insertBtn")).to_be_hidden()
        expect(note).to_contain_text("A choice has changed. Preview again.")
        opened.locator("#parseBtn").click()
        expect(opened.locator("#insertBtn")).to_be_enabled()
        self.assertEqual(self._rows(opened), ["CS111 M1", "GS103 F7"])
        expect(opened.locator("#tbody tr").first.locator(".si-room")).to_have_text("172FA004")
        for change in (
            lambda: opened.get_by_role("switch", name="Department courses").press("Space"),
            lambda: opened.locator("#fileTerm").select_option("1448/2"),
            lambda: opened.get_by_role("button", name="All", exact=True).click(),
            lambda: opened.get_by_role("button", name="Remove the file").click(),
        ):
            change()
            expect(opened.locator("#figures")).to_be_hidden()
            if opened.locator("#oracleFileClear").is_visible():
                opened.locator("#parseBtn").click()
                expect(opened.locator("#figures")).to_be_visible()
        opened.locator("#parseBtn").click()
        expect(note).to_contain_text("Choose a file first.")
        self.assertEqual(self.trouble, [])

    def test_an_oracle_report_is_merged_with_the_programs_that_were_chosen(self) -> None:
        opened = self._open()
        self._preview(opened, REPORT, "AI", "DS2")
        opened.locator("#insertBtn").click()
        asked = opened.get_by_role("dialog")
        expect(asked).to_contain_text("This will merge 2 sections of term 1448/1 for AI, DS2.")
        expect(asked).to_contain_text("nothing is merged without a fresh backup")
        asked.get_by_role("textbox").fill("IMPORT 2")
        asked.get_by_role("textbox").press("Enter")
        expect(opened.locator("#statusNote")).to_contain_text(
            "Merge completed: 2 sections and 3 meetings. Backup: db_test.sqlite3."
        )
        linked = self._db(
            lambda: set(
                TermSectionProgram.objects.filter(term_section__section="F7").values_list(
                    "program", flat=True
                )
            )
        )
        self.assertEqual(linked, {"AI", "DS2"})
        # The sections of the other department stay: nothing is deleted here.
        self.assertTrue(self._db(lambda: TermSection.objects.filter(section="M4").exists()))

    # ── files that are no file of sections ──

    def test_a_file_that_cannot_be_read_says_why(self) -> None:
        opened = self._open()
        note = opened.locator("#statusNote")
        for raw, name, said in (
            (b"x", "sections.pdf", "The file must be a saved page"),
            (b"", "page.html", "The selected file is empty."),
        ):
            self._choose(opened, raw, name)
            expect(note).to_contain_text(said)
            expect(note).to_have_attribute("data-tone", "warning")
        self._choose(opened, b"<html><body>hello</body></html>")
        expect(note).to_have_attribute("data-tone", "quiet")
        opened.locator("#parseBtn").click()
        expect(note).to_have_attribute("data-tone", "critical")
        expect(opened.locator("#noPreview")).to_contain_text("No preview yet")
        # What the server said is there to read, and the dialog gives the keyboard back.
        details = opened.get_by_role("button", name="Technical details")
        details.click()
        expect(opened.get_by_role("dialog").locator("#out")).to_contain_text('"error"')
        opened.keyboard.press("Escape")
        expect(details).to_be_focused()

    def test_half_an_answer_shows_no_preview(self) -> None:
        opened = self._open()
        self._preview(opened, self.college)
        half = {"kind": "college_page", "impact": {"sections_unique": 9}, "preview_rows": [{}]}
        for answer in (
            lambda route: route.abort(),
            lambda route: route.fulfill(json=half),
            lambda route: route.fulfill(status=502, content_type="text/html", body="<h1>Bad</h1>"),
        ):
            opened.unroute_all()
            opened.route("**/ops/sections-import/preview/", answer)
            opened.locator("#parseBtn").click()
            expect(opened.locator("#statusNote")).to_have_attribute("data-tone", "critical")
            expect(opened.locator("#figures")).to_be_hidden()
            expect(opened.locator("#insertBtn")).to_be_hidden()
            expect(opened.locator("#noPreview")).to_contain_text("No preview yet")

    def test_a_file_is_dropped_on_the_box_or_chosen_from_the_keyboard(self) -> None:
        opened = self._open()
        opened.evaluate(
            """() => {
              const data = new DataTransfer();
              data.items.add(new File(['<html></html>'], 'dropped.html', { type: 'text/html' }));
              const box = document.getElementById('siDropzone');
              box.dispatchEvent(new DragEvent('drop', { dataTransfer: data, bubbles: true, cancelable: true }));
            }"""
        )
        expect(opened.locator("#oracleFileName")).to_have_text("dropped.html")
        opened.locator("#oracleFileClear").click()
        expect(opened.locator("#oracleFileName")).to_have_text("Choose a file or drop it here")
        field = opened.locator("#oracleFile")
        expect(field).to_be_focused()
        with opened.expect_file_chooser():
            field.press("Enter")

    # ── how it looks ──

    def _measure(self, opened, width: int, least: int, where: str) -> None:
        opened.set_viewport_size({"width": width, "height": 900})
        opened.wait_for_function(SETTLED, arg=width)
        found = opened.evaluate(LAYOUT, "main")
        # Six tabs are more than a phone has room for: that strip has its own way to scroll.
        strip = "scrolls sideways: div.ux-tabs" if width < 400 else "-"
        self.assertEqual([p for p in found["problems"] if not p.startswith(strip)], [], where)
        self.assertGreater(found["lines"], least, where)
        if width < 400:
            self.assertEqual(opened.evaluate(SMALL_TARGETS, "main"), [], where)

    def test_nothing_is_cut_at_any_width(self) -> None:
        for language in ("en", "ar"):
            for fonts in ("", WIDE_FONTS):
                opened = self._open(language)
                # A finger moves a strip of tabs itself; its arrows are for a mouse.
                opened.add_style_tag(
                    content=STILL + ".ux-overflow-btn { display: none !important; }"
                )
                opened.evaluate(fonts or "0")
                kind = "wide" if fonts else "own"
                for width in WIDTHS:
                    self._measure(opened, width, 15, f"{language}, {width} px, {kind}, no file")
                self._preview(opened, self.college)
                for tab in ("all", "closed", "opened", "names"):
                    opened.locator(f"#tab-{tab}").click()
                    for width in WIDTHS:
                        where = f"{language}, {width} px, {kind}, {tab}"
                        with self.subTest(where):
                            self._measure(opened, width, 15, where)
                self._preview(opened, REPORT)
                for width in WIDTHS:
                    self._measure(opened, width, 30, f"{language}, {width} px, {kind}, report")
        self.assertEqual(self.trouble, [])

    def test_every_text_can_be_read_in_light_and_dark(self) -> None:
        for theme in ("light", "dark"):
            opened = self._open(theme=theme)
            opened.add_style_tag(content=STILL)
            self._preview(opened, REPORT)
            for raw, tab in ((REPORT, ""), (self.college, "all"), (self.college, "names")):
                if tab != "names":
                    self._preview(opened, raw)
                if tab:
                    opened.locator(f"#tab-{tab}").click()
                seen = opened.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 25, (theme, tab))
                self.assertEqual(seen["weak"], [], (theme, tab))

    def test_on_a_phone_the_preview_comes_into_sight_with_its_button(self) -> None:
        for language in ("en", "ar"):
            opened = self._open(language, viewport=PHONE)
            self._preview(opened, self.college)
            expect(opened.locator("#insertBtn")).to_be_in_viewport()
            # Whole, and not under the page's head.
            self.assertGreaterEqual(
                opened.locator("#figures").bounding_box()["y"],
                opened.evaluate(
                    "document.querySelector('.page-header').getBoundingClientRect().bottom"
                )
                - 1,
            )

    def test_only_a_program_of_a_plan_can_be_chosen(self) -> None:
        self._db(
            lambda: (
                ProgrammeRequirement.objects.all().delete(),
                TermSectionProgram.objects.all().delete(),
            )
        )
        opened = self._open()
        expect(opened.locator("#programOptions")).to_contain_text("No program is set up.")
        expect(opened.get_by_role("button", name="All", exact=True)).to_be_disabled()
