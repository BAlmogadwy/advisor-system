"""The planner lists the courses mapped to an elective of the plan, never the elective's own code.

The owner (2026-12-26): "it should show the mapped courses not the placeholder itself". The plan
of the board fakes gets five electives: PE1 and PE2 can both be EL71, PE1 can be EL72 (its
prerequisite is missing), nothing is mapped to PE3, the student is registered under the code PE4,
and PE5 is EL75, which they study. The server's part: tests/test_mapped_electives.py.
"""

from __future__ import annotations

import copy

from tests.planner_board_support import (
    BASELINE,
    OVERFLOWS,
    SECTIONS_CATALOG,
    STUDENT_PLAN,
    BuildFake,
    PlannerBoardCase,
    _plan_course,
    _row,
    _section,
    context_for,
    expect,
)

ROW = "#plbAvailList .plb-arow[data-code='{}']"
PLANNED = "#plbPlanList .plb-prow[data-code='{}']"


def _mapped(code: str, status: str = "not_taken", missing: tuple[str, ...] = ()) -> dict:
    return {
        "course_code": code,
        "course_name": f"{code} name",
        "credit_hours": 3,
        "prerequisites": list(missing),
        "status": status,
        "missing_prereqs": list(missing),
        "can_register": status == "not_taken" and not missing,
    }


def _elective(code: str, status: str, *mapped: dict) -> dict:
    row = _plan_course(code, "Program Elective", status, status == "not_taken")
    return {**row, "type": "Program Elective", "electives": list(mapped)}


class ElectiveFake(BuildFake):
    def __init__(self) -> None:
        super().__init__()
        self.plan_payload = copy.deepcopy(STUDENT_PLAN)
        self.plan_payload["terms"][0]["courses"] += [
            _elective("PE1", "not_taken", _mapped("EL71"), _mapped("EL72", missing=("CS351",))),
            _elective("PE2", "not_taken", _mapped("EL71")),
            _elective("PE3", "not_taken"),
            _elective("PE4", "studying", _mapped("EL73"), _mapped("EL74")),
            _elective("PE5", "studying", _mapped("EL75", "studying")),
        ]
        sections = [
            *SECTIONS_CATALOG["sections"],
            _section(71, "EL71", "M1", ["THU"], "13:00", "14:15", 10, 40),
            _section(74, "PE4", "M1", ["THU"], "08:00", "09:15", 10, 40),
        ]
        self.catalog_payload = {**SECTIONS_CATALOG, "sections": sections, "count": len(sections)}
        self.baseline = [
            *BASELINE,
            _row("PE4", "Elective", "M1", 3, "THU", "08:00", "09:15", 74),
        ]

    def _context(self, body):
        payload = context_for(str(body["student_id"]), eligibility_mode=body["eligibility_mode"])
        return 200, {**payload, "baseline": list(self.baseline)}


class PlannerBoardElectivesTests(PlannerBoardCase):
    @staticmethod
    def _codes(page) -> list[str]:
        return page.eval_on_selector_all(
            "#plbAvailList [data-code].plb-arow", "rows => rows.map(r => r.dataset.code)"
        )

    def test_the_mapped_courses_stand_in_for_the_elective(self) -> None:
        fake = ElectiveFake()
        page = self._open(fake)
        self.assertIn("year=1448&term=1", fake.plan_urls[-1])
        for source in ("eligible", "plan"):
            page.select_option("#plbSource", source)
            expect(page.locator(ROW.format("EL71"))).to_have_count(1)
            codes = self._codes(page)
            for code in ("PE1", "PE2", "PE3", "PE5", "EL72", "EL75"):
                self.assertNotIn(code, codes, source)
        self.assertIn("EL71 name", self._text(page, ROW.format("EL71")))
        self.assertIn("Elective PE1, PE2", self._text(page, ROW.format("EL71")))

    def test_what_cannot_be_added_says_why(self) -> None:
        page = self._open(ElectiveFake())
        page.select_option("#plbSource", "plan")
        page.click("#plbFold")
        text = self._text(page, "#plbBlocked")
        self.assertRegex(text, r"EL72.*Missing: CS351")
        self.assertRegex(text, r"PE3.*the department has not named the course yet")
        for code in ("PE1", "PE2", "PE5"):
            self.assertNotIn(code, text)

    def test_a_registration_under_the_electives_code_names_what_it_can_be(self) -> None:
        page = self._open(ElectiveFake())
        self.assertIn("One of: EL73, EL74", self._text(page, PLANNED.format("PE4")))
        page.click(f"{PLANNED.format('PE4')} button[data-act='must']")  # now it can be edited
        expect(page.locator(f"{PLANNED.format('PE4')}[data-reg='edit']")).to_have_count(1)
        self.assertIn("One of: EL73, EL74", self._text(page, PLANNED.format("PE4")))
        self._remove(page, "PE4")
        page.select_option("#plbSource", "eligible")
        self.assertIn("One of: EL73, EL74", self._text(page, ROW.format("PE4")))

    def test_the_build_is_asked_for_the_course(self) -> None:
        fake = ElectiveFake()
        page = self._open(fake)
        self._add(page, "EL71")
        page.click("#plbBuild")
        expect(page.locator("#plbTabs button").first).to_be_visible()
        asked = [c["course_code"] for c in fake.build_bodies[-1]["shortlist"]]
        self.assertIn("EL71", asked)
        self.assertFalse({"PE1", "PE2", "PE3"} & set(asked))

    def test_arabic_and_a_narrow_screen(self) -> None:
        page = self._open(ElectiveFake(), language="ar", font="wide")
        self.assertIn("اختياري PE1، PE2", self._text(page, ROW.format("EL71")))
        self.assertIn("أحد هذه: EL73، EL74", self._text(page, PLANNED.format("PE4")))
        page.select_option("#plbSource", "plan")
        page.click("#plbFold")
        self.assertIn("لم يحدد القسم المقرر بعد", self._text(page, "#plbBlocked"))

        phone = self._open(ElectiveFake(), language="ar", width=390, height=800, font="wide")
        phone.select_option("#plbSource", "plan")
        phone.click("#plbFold")
        self.assertFalse(phone.evaluate(OVERFLOWS))
