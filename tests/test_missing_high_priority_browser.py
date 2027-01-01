"""The filters of the Missing High Priority screen, in a real page."""

from __future__ import annotations

import os
from urllib.parse import parse_qs, urlsplit

# Playwright's synchronous API uses a greenlet loop; the ORM work here is only setup.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

import pytest  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.contrib.staticfiles.testing import StaticLiveServerTestCase  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from core.models import (  # noqa: E402
    Course,
    ElectiveCourse,
    Prerequisite,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    TermSection,
    TermSectionMeeting,
    TermSectionProgram,
)
from core.services.academic_settings import save_defaults  # noqa: E402
from tests.electives_support import map_elective

pytestmark = pytest.mark.django_db(transaction=True)


class MissingHighPriorityScreenTests(StaticLiveServerTestCase):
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

    def _open(self, language: str = "en"):
        user = User.objects.create_superuser("hp-browser", "hp@example.test", "unused")
        client = Client()
        client.force_login(user)
        context = self.browser.new_context()
        self.addCleanup(context.close)
        cookies = {
            settings.SESSION_COOKIE_NAME: client.cookies[settings.SESSION_COOKIE_NAME].value,
            settings.LANGUAGE_COOKIE_NAME: language,
        }
        context.add_cookies(
            [{"name": n, "value": v, "url": self.live_server_url} for n, v in cookies.items()]
        )
        page = context.new_page()
        page.goto(f"{self.live_server_url}{reverse('dashboard')}#highpriority")
        # The last thing the script does to this panel when it loads.
        page.wait_for_function(
            "() => document.getElementById('hpXlsx').getAttribute('href') !== '#'"
        )
        page.locator("#hpRun").wait_for(state="visible")
        page.fill("#hpYear", "1448")
        page.select_option("#hpSemester", "1")
        return page

    def _programme(self, *names: str) -> None:
        """A plan of its own for each, so that the list of programmes has it."""
        for name in names:
            ProgrammeRequirement.objects.create(
                program=name, course_code="A1", course_name="A1", programme_term=1,
                credit_hours=3, type="Mandatory",
            )  # fmt: skip

    def _note(self, page) -> str:
        return page.locator("#highpriority .db-note").inner_text()

    def _asked(self, page, button: str) -> dict[str, list[str]]:
        href = page.locator(button).get_attribute("href")
        assert urlsplit(href).path == "/export/missing-high-priority.xlsx"
        return parse_qs(urlsplit(href).query)

    def test_excel_asks_for_what_the_filters_say_without_running_the_report(self) -> None:
        self._programme("CS", "IS")
        page = self._open()
        page.select_option("#hpProgram", "CS")
        page.click("#hpSettings summary")
        page.fill("#hpJoin", "1445")
        page.select_option("#hpSemester", "2")
        page.locator("#hpSection").get_by_text("Women", exact=True).click()

        for button in ("#hpXlsx", "#exHighPriorityXlsx"):
            asked = self._asked(page, button)
            assert asked["program"] == ["CS"], button
            # Of 1445 are the students whose number begins with 45.
            assert asked["join_years"] == ["45"], button
            assert (asked["semester"], asked["section"]) == (["2"], ["F"]), button

        # A value set with no event, as a browser does that brings a form back. The field
        # left first: leaving it in the click below would send one.
        page.locator("#hpSemester").blur()
        page.evaluate("() => { document.getElementById('hpProgram').value = 'IS'; }")
        with page.expect_request("**/export/missing-high-priority.xlsx?*") as sent:
            page.click("#hpXlsx")
        assert parse_qs(urlsplit(sent.value.url).query)["program"] == ["IS"]

    def test_the_button_of_the_settings_counts_those_that_are_changed(self) -> None:
        page = self._open()
        count = page.locator("#hpChanged")
        assert count.is_hidden()

        page.click("#hpSettings summary")
        changes = {
            "#hpJoin": ("44, 45", ""),
            "#hpDiscount": ("half_power_d", "1_over_d"),
            "#hpStudying": ("true", "false"),
            "#hpMinScore": ("3", "2"),
            "#hpTopK": ("5", "10"),
        }
        for field, (changed, back) in changes.items():
            put = page.select_option if field in ("#hpDiscount", "#hpStudying") else page.fill
            put(field, changed)
            assert count.inner_text() == "1", field
            put(field, back)
            assert count.is_hidden(), field
        page.fill("#hpTopK", "5")
        page.fill("#hpMinScore", "")  # the server takes its default for an empty box
        page.select_option("#hpStudying", "true")
        assert count.inner_text() == "2"

    def _a_wrong_join_year_is_explained(self, language: str, words: str) -> None:
        page = self._open(language)
        asked: list[str] = []
        page.on("request", lambda r: "missing-high-priority" in r.url and asked.append(r.url))
        note = page.locator("#highpriority .db-note")
        for typed in ("abc", "2024", "45, \u0662\u0660\u0662\u0664"):
            page.locator("#hpSettings").evaluate("(one) => { one.open = true; }")
            page.fill("#hpJoin", typed)
            assert note.is_hidden(), typed
            # The press closes the settings; the field that is wrong opens them again, and what is
            # said stands over it: under the bar they would cover it on a phone.
            page.click("#hpRun")
            assert words in note.inner_text(), typed
            assert page.locator("#hpSettings .db-note").count() == 1, typed
            assert page.evaluate("document.activeElement.id") == "hpJoin", typed
        # The file is refused as the report is, in the same words at the same field.
        page.locator("#hpSettings").evaluate("(one) => { one.open = false; }")
        page.click("#hpXlsx")
        page.wait_for_timeout(200)
        assert asked == []
        assert words in note.inner_text()
        assert page.evaluate("document.activeElement.id") == "hpJoin"

        # Digits of any keyboard are digits, as they are for the server.
        page.fill("#hpJoin", "\u06f1\u06f4\u06f4\u06f5")
        with page.expect_response("**/report/missing-high-priority/?*") as answer:
            page.click("#hpRun")
        assert answer.value.status == 200
        assert parse_qs(urlsplit(answer.value.url).query)["join_years"] == ["45"]
        assert page.locator("#hpSettings").get_attribute("open") is None

    def test_a_wrong_join_year_is_explained_and_nothing_is_asked(self) -> None:
        self._a_wrong_join_year_is_explained("en", "like 45 or 1445")

    def test_a_wrong_join_year_is_explained_in_arabic(self) -> None:
        self._a_wrong_join_year_is_explained("ar", "45 أو 1445")

    def test_the_faster_decay_is_called_faster(self) -> None:
        page = self._open()
        name = page.locator("#hpDiscount option[value=half_power_d]").text_content()
        assert name == "Faster decay"

    # ── the filter "Missing other: Shortens graduation" ──

    def _seed_students(self) -> None:
        """In 1448/1: X2 brings graduation forward, Y2 does not. The second student is full.
        Both courses have an open section. The third student has an elective left, and Q7 is
        mapped to it."""
        held = {f"R3{n}": (3, None) for n in range(6)}
        plan = {"X2": (2, None), "X4": (4, "X2"), "Y2": (2, None), "Y5": (5, "Y2")}
        for code, (term, before) in {**held, **plan}.items():
            Course.objects.create(course_code=code, description=code, credit_hours=3)
            ProgrammeRequirement.objects.create(
                program="GAIN", course_code=code, course_name=code, programme_term=term,
                credit_hours=3, type="Mandatory",
            )  # fmt: skip
            if before:
                Prerequisite.objects.create(
                    program="GAIN", course_code=code, prerequisite_course_code=before
                )
        ProgrammeRequirement.objects.create(
            program="ELEC", course_code="R30", course_name="R30", programme_term=3,
            credit_hours=3, type="Mandatory",
        )  # fmt: skip
        ProgrammeRequirement.objects.create(
            program="ELEC", course_code="E2", course_name="E2", programme_term=2,
            credit_hours=3, type="Program Elective",
        )  # fmt: skip
        map_elective(
            academic_year="1448", term=1, programme="ELEC", placeholder_code="E2",
            elective=ElectiveCourse.objects.create(
                programme="ELEC", course_code="Q7", course_name="Q7", credit_hours=3
            ),
        )  # fmt: skip
        for code, program in (("X2", "GAIN"), ("Y2", "GAIN"), ("Q7", "ELEC")):
            section = TermSection.objects.create(
                academic_year="1448",
                term="1",
                course_code=code,
                course_number=code,
                course_key=code,
                section="M1",
            )
            TermSectionProgram.objects.create(term_section=section, program=program)
            TermSectionMeeting.objects.create(
                term_section=section, day="SUN", start_time="08:00", end_time="09:15"
            )
        for student_id, program, studying in (
            (4700001, "GAIN", ["R30"]),
            (4700002, "GAIN", list(held)),
            (4700003, "ELEC", ["R30"]),
        ):
            student = Student.objects.create(
                student_id=student_id, name="One", program=program, section="M", status="ACTIVE"
            )
            for code in studying:
                StudentCourse.objects.create(
                    student=student, course=Course.objects.get(course_code=code), status="studying"
                )

    def _others(self, page, value: str) -> dict[str, str]:
        page.click(f"#hpOther label:has([value={value}])")
        with page.expect_response("**/report/missing-high-priority/?*") as answer:
            page.click("#hpRun")
        assert answer.value.status == 200
        page.locator("#hpRun:not([aria-busy])").wait_for()
        rows = page.locator("#hpTable tbody tr").all()
        return {
            row.locator(".hp-id").inner_text(): " ".join(
                row.locator("td").nth(5).inner_text().split()
            )
            for row in rows
        }

    def _only_what_shortens_graduation(
        self, language: str, sooner: str, swap: str, elective: str
    ) -> None:
        save_defaults(1448, 1, 1448, 1)
        self._seed_students()
        page = self._open(language)
        page.click("#hpSettings summary")
        page.fill("#hpMinScore", "0")

        both = "X2 1.00 Y2 1.00"
        assert self._others(page, "all") == {
            "4700001": both, "4700002": both, "4700003": f"Q7 0.00 {elective} E2"
        }  # fmt: skip
        assert self._others(page, "sooner") == {
            "4700001": f"X2 1.00 {sooner}",
            "4700002": f"X2 1.00 {sooner} {swap}",
            "4700003": f"Q7 0.00 {elective} E2 {sooner}",
        }
        # What the choice means, with the most hours a student may take, is behind its sign.
        assert "19" in page.locator("#hpOtherInfo").text_content()
        for button in ("#hpXlsx", "#exHighPriorityXlsx"):
            assert self._asked(page, button)["missing_other"] == ["sooner"], button

    def test_only_what_shortens_graduation(self) -> None:
        self._only_what_shortens_graduation(
            "en", "1 term sooner", "timetable full: in place of another course", "elective"
        )

    def test_only_what_shortens_graduation_in_arabic(self) -> None:
        self._only_what_shortens_graduation(
            "ar",
            "\u0623\u0628\u0643\u0631 \u0628\u0641\u0635\u0644",
            "\u0627\u0644\u062c\u062f\u0648\u0644 \u0645\u0645\u062a\u0644\u0626: "
            "\u0628\u062f\u0644\u064b\u0627 \u0645\u0646 \u0645\u0642\u0631\u0631 "
            "\u0622\u062e\u0631",
            "\u0627\u0644\u0645\u0642\u0631\u0631 "
            "\u0627\u0644\u0627\u062e\u062a\u064a\u0627\u0631\u064a",
        )

    def test_graduation_in_another_term_is_explained_and_nothing_is_asked(self) -> None:
        save_defaults(1448, 1, 1448, 1)
        page = self._open()
        asked: list[str] = []
        page.on("request", lambda r: "missing-high-priority" in r.url and asked.append(r.url))
        page.select_option("#hpSemester", "2")
        page.click("#hpOther label:has([value=sooner])")
        page.click("#hpRun")
        assert "Choose Term 1, 1448." in self._note(page)
        page.click("#hpXlsx")
        page.wait_for_timeout(200)
        assert asked == []

        page.click("#hpOther label:has([value=all])")
        assert page.locator("#highpriority .db-note").is_hidden()
        with page.expect_response("**/report/missing-high-priority/?*") as answer:
            page.click("#hpRun")
        assert answer.value.status == 200

    def _two_terms_can_be_asked_about(self, language: str, words: str) -> None:
        save_defaults(1448, 2, 1448, 1)
        page = self._open(language)
        page.click("#hpOther label:has([value=sooner])")
        for semester in ("1", "2"):
            page.select_option("#hpSemester", semester)
            with page.expect_response("**/report/missing-high-priority/?*") as answer:
                page.click("#hpRun")
            assert answer.value.status == 200, semester
            page.locator("#hpRun:not([aria-busy])").wait_for()
        page.fill("#hpYear", "1449")
        page.click("#hpRun")
        assert words in self._note(page)

    def test_while_the_next_term_is_planned_both_can_be_asked_about(self) -> None:
        self._two_terms_can_be_asked_about("en", "Choose Term 1, 1448, or Term 2, 1448.")

    def test_while_the_next_term_is_planned_both_can_be_asked_about_in_arabic(self) -> None:
        year, term, either = "السنة", "الفصل", "أو"
        self._two_terms_can_be_asked_about(
            "ar", f"{year} 1448، {term} 1، {either} {year} 1448، {term} 2."
        )
