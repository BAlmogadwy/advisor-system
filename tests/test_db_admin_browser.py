"""DB Admin in a real browser (db_admin.html, page-db-admin.js).

It opens with the list of what can be done, and each operation opens in its place. What deletes shows
first what would go, then asks for a word to be typed, and another choice takes the preview back.
Nothing is cut at any width, in English and Arabic and in fonts as wide as CI's. The students and
everything about them are made up.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from unittest import mock

from django.contrib.auth.models import User

from core import db_admin_views
from core.models import (
    AcademicSettings,
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services import db_admin_ops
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

PAGE = "/db-admin/"
COMPUTER = {"width": 1440, "height": 900}
WIDTHS = (1440, 1280, 1100, 820, 390, 360, 320)
LONG_COURSE = "SOFTWARE PROJECT MANAGEMENT AND DIGITAL ENTREPRENEURSHIP IN ORGANISATIONS"
LONG_ARABIC = "إدارة مشاريع البرمجيات وريادة الأعمال الرقمية في المؤسسات"
COPY = "db_20270101_094205_123456_deb2f32d.sqlite3"


def oracle_plan() -> bytes:
    """A study plan as the university's system writes it: two levels, and a prerequisite that is not
    in it."""

    def line(kind: str, number: str, arabic: str, english: str, way: str, before: str) -> str:
        needs = f"الساعات و المواد\t0\t{before}" if before else "لايوجد\t0\t"
        return f"{kind}\tحسب\t{number}\t3\t0\t0\t3\tCS\t1\t{arabic}\t{number}\t{english}\t{way}\t{needs}\n"

    here, online = "تعليم حضوري", "تعليم إلكتروني"
    return (
        "كلية: الاختبار\nقسم: الاختبار\nتخصص: علوم الاختبار\n"
        "المستوى: : Level الأول FIRST\n"
        + line("مقرر من الخطة", "101", "مقدمة", "INTRODUCTION", here, "")
        + line("إختياري تخصص", "111", LONG_ARABIC, LONG_COURSE, online, "")
        + "المستوى: : Level الثاني SECOND\n"
        + line("مقرر من الخطة", "201", "الجبر", "LINEAR ALGEBRA", here, "101-3 CS")
        + line("مقرر حر", "211", "مقرر حر", "FREE ELECTIVE", here, "999-3 CS")
    ).encode("windows-1256")


class TheAdministrationOfTheDataTests(_Browsers):
    def _invent(self) -> None:
        made = {"ok": True, "backup_file": COPY, "size_bytes": 73 * 1024**2}
        for place in (db_admin_ops, db_admin_views):
            stand_in = mock.patch.object(place, "create_backup_snapshot", lambda: dict(made))
            stand_in.start()
            self.addCleanup(stand_in.stop)
        now = {"academic_year": 1448, "term": 1, "current_year": 1448, "current_term": 1}
        AcademicSettings.objects.update_or_create(pk=1, defaults=now)
        self.boss = User.objects.create_superuser("dba-boss", password="x")
        for program, code, name, term in (
            ("AI", "CS111", "PROGRAMMING", 1),
            ("AI", "AI212", LONG_COURSE, 3),
            ("AI", "AI331", "MACHINE LEARNING", 5),
            ("CS", "CS111", "PROGRAMMING", 1),
        ):
            ProgrammeRequirement.objects.create(
                program=program,
                course_code=code,
                course_name=name,
                programme_term=term,
                credit_hours=3,
            )
        for before in ("CS111", "CS999"):
            Prerequisite.objects.create(
                program="AI", course_code="AI212", prerequisite_course_code=before
            )
        outside = [
            Course.objects.create(
                course_code=code, description=name, credit_hours=3, is_external=True
            )
            for code, name in (
                ("HIS101", "تاريخ"),
                ("PSY_MANAGEMENT_204", LONG_ARABIC),
                ("ART116", ""),
            )
        ]
        sections = [
            self._section("CS111", "M1", "أساسيات البرمجة", "AI"),
            self._section("CS111", "F1", "أساسيات البرمجة", "AI"),
            self._section("GS103", "M12", LONG_ARABIC, "AI", "CS"),
            self._section("HIS101", "YM1", "تاريخ"),
        ]
        for number, program, side, place in (
            (4400001, "AI", "M", 0),
            (4400002, "AI", "F", 1),
            (4400003, "CS", "M", 2),
        ):
            student = Student.objects.create(student_id=number, program=program, section=side)
            StudentCourse.objects.create(student=student, course=outside[0], status="studying")
            StudentTermSection.objects.create(
                student_id=number,
                academic_year="1448",
                term="1",
                term_section=sections[place],
                source="scraper_timetable",
            )
        for code, name, before in (
            ("AI461", "DATA MINING", "CS372,AI331"),
            ("AI463", LONG_COURSE, "CS372,AI331,MATH243,AI212"),
        ):
            ElectiveCourse.objects.create(
                course_code=code, course_name=name, prerequisites_csv=before, programme="AI"
            )

    def _section(self, course: str, label: str, name: str, *programs: str) -> TermSection:
        code, number = re.fullmatch(r"([A-Z]+)(\d+)", course).groups()
        made = TermSection.objects.create(
            academic_year="1448",
            term="1",
            source_tag="scraper_timetable",
            course_name=name,
            course_code=code,
            course_number=number,
            course_key=f"{course}::{name}",
            section=label,
        )
        for program in programs:
            TermSectionProgram.objects.create(term_section=made, program=program)
        TermSectionMeeting.objects.create(
            term_section=made, day="SUN", start_time="09:00", end_time="10:00", room="101"
        )
        return made

    def _open(self, part: str = "", language: str = "en", viewport: dict = COMPUTER, **more):
        opened = self._page(self.boss, language, viewport=viewport, **more)
        self._go(opened, f"{PAGE}?open={part}" if part else PAGE)
        return opened

    def _said(self, read: Callable[[], object]) -> object:
        """What is on file, read while no request is answered."""
        with live_server_paused(self.server_thread):
            return read()

    # ── each part with everything it can show ──

    def _list(self, opened) -> None:
        expect(opened.locator("#dbaList")).to_be_visible()

    def _plan(self, opened) -> None:
        opened.locator("#iProgram").fill("NEW")
        opened.locator("#iReplace").check()
        opened.locator("#iCsv").fill(
            "course_code,programme_term,credit_hours,max_capacity\nNEW101,1,3,30\nNEW102,2,3,25\n"
        )
        opened.locator("#iImport").click()
        expect(opened.locator("#iOut")).to_have_class(re.compile("has-success"))

    def _oracleplan(self, opened) -> None:
        opened.locator("#oFile").set_input_files(
            {
                "name": "the-study-plan-of-the-program-as-Oracle-writes-it-1448.txt",
                "mimeType": "text/plain",
                "buffer": oracle_plan(),
            }
        )
        opened.locator("#oProgram").fill("AI")
        opened.locator("#oReplace").check()
        opened.locator("#oPreview").click()
        expect(opened.locator("#oTableBody tr")).to_have_count(4)
        expect(opened.locator("#oWarnings")).to_contain_text("CS999")
        opened.locator("#oAddRow").click()

    def _legacy(self, opened) -> None:
        opened.locator("#lReqPath").fill("data/nothing-like-it.csv")
        opened.locator("#lImport").click()
        opened.locator(".dlg-backdrop .btn-confirm").click()
        expect(opened.locator("#lOut")).to_contain_text("nothing-like-it.csv")
        self.assertEqual(self.trouble.pop(), "400: /ops/db/import-legacy-exact/")

    def _externalcourses(self, opened) -> None:
        for place in (0, 2):
            opened.locator("#extBody .ext-chk").nth(place).check()
        expect(opened.locator("#extDeleteSel")).to_be_visible()

    def _capacities(self, opened) -> None:
        opened.locator("#capProgram").fill("AI")
        opened.locator("#capProgram").press("Enter")
        fields = opened.locator("#capBody .cap-input")
        expect(fields).to_have_count(6)
        fields.nth(0).fill("41")
        fields.nth(2).fill("many")
        expect(opened.locator("#capBody .cap-invalid")).to_have_count(1)

    def _defaults(self, opened) -> None:
        expect(opened.locator("#dCurYear")).to_have_value("1448")
        opened.locator("#dCurTerm").select_option("2")
        opened.locator("#dSave").click()
        expect(opened.locator("#dOut")).to_have_class(re.compile("has-error"))

    def _electives(self, opened) -> None:
        expect(opened.locator("#elecCatalogueTable tbody tr")).to_have_count(2)
        opened.locator("#elecImportBtn").click()
        expect(opened.locator("#elecImportResult")).not_to_be_empty()

    def _maintenance(self, opened) -> None:
        opened.locator("#bSnapshot").click()
        expect(opened.locator("#bOut")).to_contain_text(COPY)
        opened.locator("#bIntegrity").click()
        opened.locator("#bBody summary").first.click()
        expect(opened.locator("#bBody")).to_contain_text("CS999")

    def _section_snapshot(self, opened) -> None:
        opened.locator("#ssProgram").select_option("AI")
        opened.locator("#ssPreview").click()
        expect(opened.locator("#ssSampleBody tr")).to_have_count(3)
        expect(opened.locator("#ssSharedNote")).to_be_visible()

    def _students(self, opened) -> None:
        opened.locator("#sPreview").click()
        expect(opened.locator("#sDelete")).to_be_visible()

    def _catalog(self, opened) -> None:
        opened.locator("#pProgram").fill("AI")
        opened.locator("#pPreview").click()
        expect(opened.locator("#pDelete")).to_be_visible()

    def _parts(self) -> dict[str, Callable]:
        return {
            "": self._list,
            "plan": self._plan,
            "oracleplan": self._oracleplan,
            "legacy": self._legacy,
            "externalcourses": self._externalcourses,
            "capacities": self._capacities,
            "defaults": self._defaults,
            "electives": self._electives,
            "maintenance": self._maintenance,
            "section-snapshot": self._section_snapshot,
            "students": self._students,
            "catalog": self._catalog,
        }

    def _nothing_is_cut(self, language: str) -> None:
        wrong: dict[str, list[str]] = {}
        for part, fill in self._parts().items():
            opened = self._open(part, language)
            opened.add_style_tag(content=STILL)
            fill(opened)
            for fonts in ("", WIDE_FONTS):
                opened.evaluate(fonts or "0")
                for width in WIDTHS:
                    where = f"{part or 'list'} {width}px{' wide fonts' if fonts else ''}"
                    opened.set_viewport_size({"width": width, "height": 900})
                    opened.wait_for_function(SETTLED, arg=width)
                    found = opened.evaluate(LAYOUT, "main")
                    self.assertGreater(found["lines"], 4, where)
                    small = opened.evaluate(SMALL_TARGETS, "main") if width < 400 else []
                    if found["problems"] or small:
                        wrong[where] = [*found["problems"], *small]
            opened.close()
        self.assertEqual(wrong, {})
        self.assertEqual(self.trouble, [])

    def test_nothing_is_cut_at_any_width_in_english(self) -> None:
        self._nothing_is_cut("en")

    def test_nothing_is_cut_at_any_width_in_arabic(self) -> None:
        self._nothing_is_cut("ar")

    def test_everything_can_be_read_in_both_themes(self) -> None:
        weak: dict[str, list[str]] = {}
        for theme in ("light", "dark"):
            for part, fill in self._parts().items():
                opened = self._open(part, theme=theme)
                opened.add_style_tag(content=STILL)
                fill(opened)
                seen = opened.evaluate(UNREADABLE)
                self.assertGreater(seen["checked"], 3, part)
                if seen["weak"]:
                    weak[f"{part or 'list'}, {theme}"] = seen["weak"]
                opened.close()
        self.assertEqual(weak, {})
        self.assertEqual(self.trouble, [])

    # ── the list and its parts ──

    def test_one_opens_in_the_place_of_the_list_and_there_is_a_way_back(self) -> None:
        opened = self._open()
        name, listed = opened.locator("h1#dbaName"), opened.locator("#dbaList")
        part, way = opened.locator("#panel-students"), opened.locator("#dbaGo-students")
        expect(name).to_have_text("DB Admin Panel")
        expect(opened.locator("#dbaBack")).to_be_hidden()
        # All of a row is the way in.
        opened.locator("#dbaRow-students").click()
        expect(part).to_be_visible()
        expect(listed).to_be_hidden()
        expect(name).to_have_text("Delete students")
        expect(name).to_be_focused()
        self.assertTrue(opened.url.endswith("?open=students"))
        opened.locator("#sProgram").fill("CS")
        opened.locator("#dbaBack").click()
        expect(listed).to_be_visible()
        expect(way).to_be_focused()
        expect(name).to_have_text("DB Admin Panel")
        self.assertTrue(opened.url.endswith(PAGE))
        # The browser's own ways do the same, and what was typed is still there.
        way.press("Enter")
        expect(part).to_be_visible()
        expect(opened.locator("#sProgram")).to_have_value("CS")
        opened.go_back()
        expect(listed).to_be_visible()
        opened.go_forward()
        expect(part).to_be_visible()
        # From an address that was opened as it is, the way back leads to the list too.
        self._go(opened, f"{PAGE}?open=maintenance")
        expect(opened.locator("#panel-maintenance")).to_be_visible()
        opened.locator("#dbaBack").click()
        expect(listed).to_be_visible()
        opened.locator("#dbaGo-sections").click()
        opened.wait_for_url(re.compile("/ops/sections-import/$"))
        self.assertEqual(self.trouble, [])

    def test_on_a_phone_a_row_is_pressed_anywhere(self) -> None:
        opened = self._open(viewport=PHONE, touch=True)
        opened.locator('[data-op="capacities"]').tap(position={"x": 300, "y": 30})
        expect(opened.locator("#panel-capacities")).to_be_visible()
        opened.locator("#dbaBack").tap()
        expect(opened.locator("#dbaList")).to_be_visible()
        self.assertEqual(self.trouble, [])

    def test_without_scripts_the_list_and_the_addresses_stay(self) -> None:
        opened = self._open(script=False)
        opened.locator("#dbaGo-catalog").click()
        expect(opened.locator("#panel-catalog")).to_be_visible()
        expect(opened.locator("h1")).to_have_text("Delete catalog")
        opened.locator("#dbaBack").click()
        expect(opened.locator("#dbaList")).to_be_visible()
        self.assertEqual(self.trouble, [])

    # ── what deletes ──

    def test_the_sections_go_after_a_preview_and_a_typed_word(self) -> None:
        opened = self._open()
        opened.locator("#dbaGo-section-snapshot").click()
        clear, status = opened.locator("#ssClear"), opened.locator("#ssStatus")
        opened.locator("#ssProgram").select_option("AI")
        opened.locator("#ssPreview").click()
        expect(clear).to_have_text("Clear 2 sections")
        # Another choice takes the preview back.
        opened.locator("#ssGender").select_option("M")
        expect(clear).to_be_hidden()
        expect(status).to_have_text("A choice has changed. Preview again.")
        opened.locator("#ssPreview").click()
        expect(opened.locator("#ssSectionsCount")).to_have_text("1")
        expect(opened.locator("#ssSampleBody tr[data-stays]")).to_have_count(1)
        clear.click()
        question = opened.locator(".dlg-backdrop")
        expect(question).to_contain_text("This cannot be undone.")
        word, yes = question.locator("input"), question.locator(".btn-confirm")
        expect(yes).to_be_disabled()
        word.fill("CLEAR")
        expect(yes).to_be_disabled()
        word.fill("CLEAR 2")
        yes.click()
        expect(status).to_have_text(
            f"Cleared: 1 section, 1 meeting, 1 timetable link. Backup: {COPY}."
        )
        left = self._said(lambda: sorted(TermSection.objects.values_list("course_code", "section")))
        self.assertEqual(left, [("CS", "F1"), ("GS", "M12"), ("HIS", "YM1")])
        # The list has the new number when the reader comes back to it.
        opened.locator("#dbaBack").click()
        row = opened.locator('[data-op="section-snapshot"]')
        expect(row).to_contain_text("3 sections, Term 1, 1448")
        expect(row).to_contain_text("Today")
        self.assertEqual(self.trouble, [])

    def test_students_go_only_by_what_was_previewed_and_typed(self) -> None:
        opened = self._open("students")
        result, red = opened.locator("#sResult"), opened.locator("#sDelete")
        opened.locator("#sProgram").press("Enter")
        expect(red).to_have_text("Delete 3 students")
        red.click()
        question = opened.locator(".dlg-backdrop")
        expect(question).to_contain_text("These are all the students of the system.")
        question.locator(".btn-cancel").click()
        opened.locator("#sProgram").fill("AI")
        expect(result).to_be_hidden()
        opened.locator("#sPreview").click()
        expect(red).to_have_text("Delete 2 students")
        red.click()
        expect(question).to_contain_text("Male and female")
        expect(question).not_to_contain_text("all the students")
        question.locator(".btn-cancel").click()
        opened.locator("#sSection").select_option("F")
        expect(result).to_be_hidden()
        opened.locator("#sPreview").click()
        expect(red).to_have_text("Delete 1 student")
        red.click()
        expect(question).to_contain_text("Female (F)")
        expect(question).not_to_contain_text("all the students")
        question.locator("input").fill("DELETE")
        question.locator(".btn-confirm").click()
        expect(opened.locator("#sOut")).to_have_text(f"Deleted. Backup: {COPY}.")
        expect(red).to_be_hidden()
        self.assertEqual(
            self._said(lambda: sorted(Student.objects.values_list("student_id", flat=True))),
            [4400001, 4400003],
        )
        self.assertEqual(self.trouble, [])

    def test_a_catalog_goes_by_its_own_name(self) -> None:
        opened = self._open("catalog")
        opened.locator("#pProgram").fill("nothing")
        opened.locator("#pProgram").press("Enter")
        expect(opened.locator("#pNone")).to_have_text("No plan has this code")
        opened.locator("#pProgram").fill("AI")
        opened.locator("#pProgram").press("Enter")
        opened.locator("#pDelete").click()
        question = opened.locator(".dlg-backdrop")
        question.locator("input").fill("DELETE CS")
        expect(question.locator(".btn-confirm")).to_be_disabled()
        question.locator("input").fill("DELETE AI")
        question.locator(".btn-confirm").click()
        expect(opened.locator("#pOut")).to_contain_text("The catalog of AI is deleted.")
        self.assertEqual(
            self._said(lambda: [*ProgrammeRequirement.objects.values_list("program", flat=True)]),
            ["CS"],
        )
        self.assertEqual(self.trouble, [])

    def test_the_ticked_courses_go_and_the_others_stay(self) -> None:
        opened = self._open("externalcourses")
        red = opened.locator("#extDeleteSel")
        expect(opened.locator("#extBody tr")).to_have_count(3)
        expect(red).to_be_hidden()
        opened.locator('#extBody tr:has-text("ART116") .ext-chk').check()
        expect(red).to_have_text("Delete 1 course")
        red.click()
        question = opened.locator(".dlg-backdrop")
        question.locator("input").fill("DELETE")
        question.locator(".btn-confirm").click()
        expect(opened.locator("#extOut")).to_contain_text("Deleted: 1 course")
        expect(opened.locator("#extBody tr")).to_have_count(2)
        expect(red).to_be_hidden()
        self.assertEqual(self.trouble, [])

    # ── what writes ──

    def test_a_plan_is_read_looked_over_and_written(self) -> None:
        opened = self._open()
        opened.locator("#dbaGo-oracleplan").click()
        self._oracleplan(opened)
        write = opened.locator("#oImport")
        expect(write).to_have_text("Import 5 courses")
        opened.locator("#oTableBody tr").nth(4).locator(".o-del-row").click()
        opened.locator("#oTableBody tr").nth(3).locator(".o-prereqs").fill("")
        expect(write).to_have_text("Import 4 courses")
        write.click()
        question = opened.locator(".dlg-backdrop")
        expect(question).to_contain_text("The plan on file is replaced.")
        question.locator(".btn-confirm").click()
        expect(opened.locator("#oOut")).to_have_text(
            f"Written into the plan of AI: 4 courses, 1 prerequisite. Backup: {COPY}."
        )
        self.assertEqual(
            self._said(
                lambda: sorted(
                    ProgrammeRequirement.objects.filter(program="AI").values_list(
                        "course_code", flat=True
                    )
                )
            ),
            ["CS101", "CS111", "CS201", "CS211"],
        )
        opened.locator("#dbaBack").click()
        expect(opened.locator('[data-op="oracleplan"]')).to_contain_text(
            "5 courses, 1 prerequisite"
        )
        self.assertEqual(self.trouble, [])

    def test_a_copy_is_made_from_the_bar_of_the_list(self) -> None:
        opened = self._open()
        opened.locator("#bNow").click()
        expect(opened.locator("body")).to_contain_text("The backup is made.")
        opened.locator("#dbaGo-maintenance").click()
        expect(opened.locator("#bNow")).to_be_hidden()
        self.assertEqual(self.trouble, [])
