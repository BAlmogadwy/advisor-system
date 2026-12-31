"""The per-plan Excel draws each level's student groups (owner, 2026-12-22).

``timetable_student_groups`` counts the groups (``test_timetable_student_groups``);
these tests open the exported file and read it the way the department reads its
hand-made sheets:

* ES1 the sheet: how many groups and why, a week per group and its course box;
* ES2 the cells: a class's own time, evening classes, clashes, another term's
  board, English, the teacher and the room;
* ES3 what is outside the groups, and a search, which hides and never moves;
* ES4 no demand, or groups that cannot be planned: the sheets pack by time.
"""

from __future__ import annotations

import pytest
from django.test import override_settings

from core.models import TermSection, TermSectionMeeting
from core.services import timetable_per_plan_export as per_plan
from tests.student_groups_support import GroupScenario, box, export, lines, weeks
from tests.test_per_plan_export_grouping import _coverage_status, _row, _seat, _sidebar_status

pytestmark = pytest.mark.django_db

PINK, YELLOW, RED = "F4CCCC", "FFF3CD", "F8D7DA"
COURSES = ("CS112", "GS104", "STAT103")


def _fill(cell) -> str:
    return cell.fill.fgColor.rgb[-6:]


def _box_fills(sheet, course: str) -> set[str]:
    """The colours of ``course`` in the groups' boxes (the course list is further right)."""
    at = 2 + len(weeks(sheet)[0].columns)  # after the week and a gap
    found = {_fill(row[at]) for row in sheet.iter_rows() if row[at].value == course}
    assert found, course
    return found


def _term_2() -> tuple[GroupScenario, dict[str, TermSection]]:
    """Eight AI2 and four DS2 regular students of Term 2; CS112 holds 4 a
    section, S1 and S2 mainly for AI2 and S3 for DS2, the rest is shared."""
    fx = GroupScenario(2, programs=("AI2", "DS2"))
    made = fx.course(
        2,
        "CS112",
        {
            "S1": "SUN 09:00-10:15, TUE 09:00-10:15",
            "S2": "SUN 10:30-11:45, TUE 10:30-11:45",
            "S3": "SUN 13:00-14:15, TUE 13:00-14:15",
        },
        limit=4,
        marks={"S1": "AI2", "S2": "AI2", "S3": "DS2"},
    )
    fx.course(2, "STAT103", {"S1": "MON 09:00-10:15, WED 09:00-10:15"})
    fx.course(2, "GS104", {"S1": "MON 19:30-21:10"})
    for program, count in (("AI2", 8), ("DS2", 4)):
        fx.plan(program, 2, "CS112", "STAT103")
        fx.plan(program, 2, "GS104", online=True)
        fx.students(program, 2, count, *COURSES)
    return fx, made


@pytest.fixture(autouse=True)
def _marks_on(settings) -> None:
    settings.TIMETABLE_SECTION_PROGRAMME_PREFERENCE = True


# ── ES1: the sheet ───────────────────────────────────────────────────────────


def test_a_term_sheet_is_the_levels_groups_each_with_its_course_box() -> None:
    fx, _made = _term_2()

    sheet = export(fx.scenario)["AI2"]["Term 2"]

    assert lines(sheet) == [
        "AI2 — Term 2: 2 groups for 8 regular students",
        "Counted on CS112, 4 students a section, together with DS2 Level 2. Each group is "
        "one full week. Its numbers are what the regular students need, not who is seated.",
        "AI2 Level 2-1 — 4 regular students",
        "AI2 Level 2-2 — 4 regular students",
    ]
    first, second = weeks(sheet)
    assert first.heading == "AI2 Level 2-1 — 4 regular students"
    assert first.sections() == {"CS112 S1", "STAT103 S1", "GS104 S1"}
    assert second.heading == "AI2 Level 2-2 — 4 regular students"
    assert second.sections() == {"CS112 S2", "STAT103 S1", "GS104 S1"}
    assert box(sheet, "AI2 Level 2-1") == [
        ("CS112", "S1", 4, None),
        ("GS104", "S1", 4, "AI2 2-2, DS2 2-1"),
        ("STAT103", "S1", 4, "AI2 2-2, DS2 2-1"),
    ]
    assert box(sheet, "AI2 Level 2-2")[0] == ("CS112", "S2", 4, None)


def test_every_programmes_file_shows_its_own_groups() -> None:
    fx, _made = _term_2()
    sheet = export(fx.scenario)["DS2"]["Term 2"]
    assert lines(sheet)[0] == "DS2 — Term 2: 1 group for 4 regular students"
    assert "together with AI2 Level 2" in lines(sheet)[1]
    [week] = weeks(sheet)
    assert week.sections() == {"CS112 S3", "STAT103 S1", "GS104 S1"}
    assert box(sheet, "DS2 Level 2-1") == [
        ("CS112", "S3", 4, None),
        ("GS104", "S1", 4, "AI2 2-1, AI2 2-2"),
        ("STAT103", "S1", 4, "AI2 2-1, AI2 2-2"),
    ]


def test_a_week_and_its_box_are_side_by_side_before_the_course_list() -> None:
    fx, _made = _term_2()
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    [title] = [c for row in sheet.iter_rows() for c in row if c.value == "AI2 Level 2-2"]
    # The box's title is level with the numbers of the week's columns, after a gap.
    periods = weeks(sheet)[1].columns
    assert periods == [
        "09:00-10:15",
        "10:30-11:45",
        "13:00-14:15",
        "14:30-15:45",
        "16:00-17:15",
        "19:30-21:10",
    ]
    assert [cell.value for cell in sheet[title.row][1:8]] == [1, 2, 3, 4, 5, 6, None]
    assert title.column == 1 + len(periods) + 2
    [course_list] = [cell for cell in sheet[1] if cell.value == "Course"]
    assert course_list.column == title.column + 5
    assert set(_sidebar_status(sheet)) >= set(COURSES)
    # Its rows are as tall as the days beside them: the text is in the middle.
    for column in (course_list.column, course_list.column + 1):
        assert sheet.cell(row=3, column=column).alignment.vertical == "center"


def test_a_course_with_no_placed_section_is_in_every_box() -> None:
    fx, _made = _term_2()
    fx.course(2, "CS163", {"S1": ""})
    fx.plan("AI2", 2, "CS163")
    fx.ask("AI2", "CS163")
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    for name in ("AI2 Level 2-1", "AI2 Level 2-2"):
        assert [row[0] for row in box(sheet, name)] == ["CS112", "CS163", "GS104", "STAT103"]
        assert box(sheet, name)[1] == ("CS163", "not placed", 4, None)
    assert _box_fills(sheet, "CS163") == {RED}
    # A search for another course hides it with the rest.
    searched = export(fx.scenario, "AI2 CS112")["AI2"]["Term 2"]
    assert box(searched, "AI2 Level 2-1") == [("CS112", "S1", 4, None)]


def test_a_group_whose_only_course_is_not_placed_is_still_drawn() -> None:
    """Term 10 has electives alone here: half takes DS482, half DS484, which has
    no section yet. The two together set the number of groups."""
    fx = GroupScenario(10, programs=("DS",))
    fx.course(10, "DS482", {"S1": "TUE 09:00-10:15"}, limit=5)
    fx.course(10, "DS484", {"S1": ""}, limit=5)
    fx.plan("DS", 10, "DS1", "DS2")
    fx.elective("DS", "DS1", "DS482")
    fx.elective("DS", "DS2", "DS484")
    for code in ("DS482", "DS484"):
        fx.students("DS", 10, 5, code)
    sheet = export(fx.scenario)["DS"]["Term 10"]
    assert lines(sheet)[:2] == [
        "DS — Term 10: 2 groups for 10 regular students",
        "Counted on its electives together. Each group is one full week. Its numbers are "
        "what the regular students need, not who is seated.",
    ]
    boxes = [box(sheet, f"DS Level 10-{n}") for n in (1, 2)]
    assert sorted(boxes) == [[("DS482", "S1", 5, None)], [("DS484", "not placed", 5, None)]]
    drawn = {rows[0][0]: len(week.cells) for rows, week in zip(boxes, weeks(sheet), strict=True)}
    assert drawn == {"DS482": 1, "DS484": 0}


def test_a_term_with_no_regular_student_says_so() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.course(2, "STAT103", {"S1": "MON 09:00-10:15"})
    fx.plan("AI2", 2, "CS112", "STAT103")
    fx.students("AI2", 2, 5, "CS112")  # none takes the whole term
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    assert lines(sheet) == [
        "AI2 — Term 2: no groups",
        "No regular students in this term, or no course that most of them take.",
        "Other sections for AI2",
        "In no AI2 group. Each cell counts the AI2 students seated there, of all seated.",
    ]
    [week] = weeks(sheet)
    assert week.text() == {
        ("Sunday", 1): "CS112 S1\nAI2: 5 of 5",
        ("Monday", 1): "STAT103 S1\nAI2: 0 of 0",
    }
    [course_list] = [cell for cell in sheet[1] if cell.value == "Course"]
    assert course_list.column == 1 + len(week.columns) + 2  # no boxes to make room for


# ── ES2: the cells ───────────────────────────────────────────────────────────


def test_an_evening_class_has_a_column_of_its_own_at_the_end_of_the_day() -> None:
    """The department draws GS104 there; the 09:00 column would be wrong and
    would look like a clash with the class that is really there."""
    fx, _made = _term_2()
    first = weeks(export(fx.scenario)["AI2"]["Term 2"])[0]
    assert first.columns[-1] == "19:30-21:10"
    assert first.text() == {
        ("Sunday", 1): "CS112 S1",
        ("Tuesday", 1): "CS112 S1",
        ("Monday", 1): "STAT103 S1",
        ("Wednesday", 1): "STAT103 S1",
        ("Monday", 6): "GS104 S1",
    }
    assert PINK not in {_fill(cell) for cell in first.cells.values()}
    assert len({_fill(cell) for cell in first.cells.values()}) == 3  # one colour a course


def test_a_class_is_in_the_period_it_shares_most_minutes_with_or_in_its_own_column() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 10:00-11:40, MON 08:00-08:50, TUE 12:10-12:50"})
    fx.plan("AI2", 2, "CS112")
    fx.students("AI2", 2, 4, "CS112")
    [week] = weeks(export(fx.scenario)["AI2"]["Term 2"])
    assert week.columns[:5] == [
        "08:00-08:50",
        "09:00-10:15",
        "10:30-11:45",
        "12:10-12:50",
        "13:00-14:15",
    ]
    assert week.text() == {
        ("Sunday", 3): "CS112 S1\n10:00-11:40",
        ("Monday", 1): "CS112 S1",
        ("Tuesday", 4): "CS112 S1",
    }


def test_two_classes_at_the_same_time_are_pink_and_named() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS163", {"S1": "SUN 09:00-10:15, TUE 09:00-10:15"})
    fx.course(2, "STAT103", {"S1": "SUN 10:00-11:40, WED 09:00-10:15"})
    fx.plan("AI2", 2, "CS163", "STAT103")
    fx.students("AI2", 2, 4, "CS163", "STAT103")
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    assert lines(sheet)[-1] == (
        "Two classes at the same time: CS163 S1 and STAT103 S1, Sunday 10:00-10:15"
    )
    [week] = weeks(sheet)
    pink = {where for where, cell in week.cells.items() if _fill(cell) == PINK}
    assert pink == {("Sunday", 1), ("Sunday", 2)}


def test_two_evening_classes_after_each_other_are_in_two_columns() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "GS104", {"S1": "SUN 17:40-19:20"})
    fx.course(2, "GS112", {"S1": "SUN 19:30-21:10"})
    fx.plan("AI2", 2, "GS104", "GS112", online=True)
    fx.students("AI2", 2, 4, "GS104", "GS112")
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    [week] = weeks(sheet)
    assert week.columns[-2:] == ["17:40-19:20", "19:30-21:10"]
    assert week.text() == {("Sunday", 6): "GS104 S1", ("Sunday", 7): "GS112 S1"}
    assert PINK not in {_fill(cell) for cell in week.cells.values()}
    assert not [line for line in lines(sheet) if "same time" in line]


def test_the_classes_of_one_cell_are_apart_in_a_row_tall_enough() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS163", {"S1": "SUN 09:00-10:15"})
    fx.course(2, "STAT103", {"S1": "SUN 09:00-10:40"})
    fx.plan("AI2", 2, "CS163", "STAT103")
    fx.students("AI2", 2, 4, "CS163", "STAT103")
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    [week] = weeks(sheet)
    assert week.text() == {("Sunday", 1): "CS163 S1\n---\nSTAT103 S1\n09:00-10:40"}
    [cell] = week.cells.values()
    assert _fill(cell) == PINK
    assert sheet.row_dimensions[cell.row].height >= 4 * 12


def test_a_section_on_another_terms_board_says_which() -> None:
    """DS484 fills a Term 8 slot; half of Term 10 takes it."""
    fx = GroupScenario(8, 10, programs=("DS",))
    fx.course(10, "IS482", {"S1": "MON 09:00-10:15", "S2": "MON 10:30-11:45"}, limit=5)
    fx.course(10, "DS482", {"S1": "TUE 09:00-10:15"})
    made = fx.course(8, "DS484", {"S1": "WED 09:00-10:15"})
    fx.plan("DS", 8, "DS1")
    fx.plan("DS", 10, "IS482", "DS2")
    fx.elective("DS", "DS2", "DS482")
    fx.elective("DS", "DS1", "DS484")
    fx.students("DS", 10, 5, "IS482", "DS482")
    fx.students("DS", 10, 5, "IS482", "DS484")

    book = export(fx.scenario)["DS"]

    drawn = [week for week in weeks(book["Term 10"]) if "DS484 S1 (on T8)" in week.sections()]
    assert [week.text()["Wednesday", 1] for week in drawn] == ["DS484 S1 (on T8)"]
    assert _fill(drawn[0].cells["Wednesday", 1]) == YELLOW
    assert _box_fills(book["Term 10"], "DS484") == {YELLOW}
    assert YELLOW not in _box_fills(book["Term 10"], "DS482")
    # Drawn with the group that takes it, so not once more on the Term 8 sheet.
    assert "Term 8" not in book.sheetnames
    # The same section on the Term 10 board too is one class, in its own place.
    fx.place(10, made["S1"], "WED 09:00-10:15")
    sheet = export(fx.scenario)["DS"]["Term 10"]
    again = [week.text() for week in weeks(sheet)]
    assert [text["Wednesday", 1] for text in again if ("Wednesday", 1) in text] == ["DS484 S1"]
    assert YELLOW not in _box_fills(sheet, "DS484")


def test_english_spans_the_columns_it_covers() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    times = ", ".join(f"{day} 09:00-12:00" for day in ("SUN", "MON", "WED", "THU"))
    fx.course(2, "ENG102", {"S1": times})
    fx.course(2, "CS112", {"S1": "SUN 13:00-14:15"})
    fx.plan("AI2", 2, "ENG102", "CS112")
    fx.students("AI2", 2, 4, "ENG102", "CS112")
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    [week] = weeks(sheet)
    lecture = "ENG102 S1\n09:00–12:00 · continuous lecture · No room required"
    assert week.text() == {
        **{(day, 1): lecture for day in ("Sunday", "Monday", "Wednesday", "Thursday")},
        ("Sunday", 3): "CS112 S1",
    }
    row = week.cells["Sunday", 1].row
    assert f"B{row}:C{row}" in {str(merged) for merged in sheet.merged_cells.ranges}


def test_a_cell_names_the_teacher_then_the_room(monkeypatch) -> None:
    fx = GroupScenario(2, programs=("AI2",))
    made = fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    fx.course(2, "STAT103", {"S1": "MON 09:00-10:15"})
    fx.plan("AI2", 2, "CS112", "STAT103")
    fx.students("AI2", 2, 4, "CS112", "STAT103")
    TermSectionMeeting.objects.create(
        term_section=made["S1"],
        day="SUN",
        start_time="09:00",
        end_time="10:15",
        instructor="Teacher of the meeting",
        room="B12",
    )

    def cells() -> dict:
        return weeks(export(fx.scenario)["AI2"]["Term 2"])[0].text()

    assert cells() == {
        ("Sunday", 1): "CS112 S1\nTeacher of the meeting\nB12",
        ("Monday", 1): "STAT103 S1",
    }
    # One teacher per section: the section's own teacher, TBD when it has none.
    stat = TermSection.objects.get(course_key="STAT103")
    monkeypatch.setattr(
        "core.services.timetable_export.export_section_teachers",
        lambda _id: ({made["S1"].id: "The section's teacher", stat.id: ""}, []),
    )
    assert cells() == {
        ("Sunday", 1): "CS112 S1\nThe section's teacher\nB12",
        ("Monday", 1): "STAT103 S1\nTBD",
    }


def test_a_section_name_is_text_never_a_formula() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"=1+1": "SUN 09:00-10:15"})
    fx.plan("AI2", 2, "CS112")
    fx.students("AI2", 2, 4, "CS112")
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    [cell] = [c for row in sheet.iter_rows() for c in row if c.value == "=1+1"]
    assert cell.data_type == "s"


# ── ES3: outside the groups, and a search ────────────────────────────────────


def test_the_programmes_other_sections_follow_with_their_count(monkeypatch) -> None:
    """S4 seats three AI2 students and is in no group; S5 seats none and is not
    in the file. S1 is a group's section though none of AI2 sits in it: the
    groups are what the regular students need, not who is seated."""
    fx, made = _term_2()
    more = {}
    for label, time in (("S4", "THU 17:30-18:45"), ("S5", "THU 10:30-11:45")):
        more[label] = TermSection.objects.create(
            scenario=fx.scenario,
            course_code="CS112",
            course_number="CS112",
            course_key="CS112",
            course_name="CS112",
            section=label,
            source_tag="tw_auto",
            preferred_programme="CS2",  # mainly for others: no group of ours
        )
        fx.place(2, more[label], time)
    _seat(
        monkeypatch,
        {
            made["S1"]: _row(DS2=4),
            made["S2"]: _row(AI2=4),
            made["S3"]: _row(DS2=4),
            more["S4"]: _row(AI2=3, DS2=2),
            more["S5"]: _row(DS2=4),
        },
    )

    sheet = export(fx.scenario)["AI2"]["Term 2"]

    first, second, other = weeks(sheet)
    assert first.text()["Sunday", 1] == "CS112 S1"
    assert second.text()["Sunday", 2] == "CS112 S2"
    assert other.heading == "Other sections for AI2"
    # Every week of the sheet has the columns that any of them needs.
    assert first.columns == second.columns == other.columns
    assert other.columns[-2:] == ["17:30-18:45", "19:30-21:10"]
    assert other.text() == {("Thursday", 6): "CS112 S4\nAI2: 3 of 5"}
    assert lines(sheet)[-2:] == [
        "Other sections for AI2",
        "In no AI2 group. Each cell counts the AI2 students seated there, of all seated.",
    ]


def test_the_other_sections_are_nobodys_week_so_never_pink(monkeypatch) -> None:
    fx = GroupScenario(2, programs=("AI2",))
    left = fx.course(2, "CS112", {"S1": "SUN 09:00-10:15"})
    right = fx.course(2, "STAT103", {"S1": "SUN 10:00-11:15"})
    fx.course(2, "CS163", {"S1": "MON 09:00-10:15"})
    fx.plan("AI2", 2, "CS112", "STAT103", "CS163")
    fx.students("AI2", 2, 4, "CS112", "STAT103")  # without CS163 nobody is regular
    _seat(monkeypatch, {left["S1"]: _row(AI2=4), right["S1"]: _row(AI2=4)})
    # Both in one drawn week, whatever the packing makes of their times.
    monkeypatch.setattr(
        "core.services.timetable_group_sheet._time_fit_groups",
        lambda options, repeat: [[ts for rows in options.values() for ts, _mask in rows]],
    )
    [week] = weeks(export(fx.scenario)["AI2"]["Term 2"])
    assert week.sections() == {"CS112 S1", "STAT103 S1", "CS163 S1"}
    assert PINK not in {_fill(cell) for cell in week.cells.values()}


def test_a_search_hides_courses_and_never_moves_a_group() -> None:
    fx, _made = _term_2()
    sheet = export(fx.scenario, "AI2 CS112")["AI2"]["Term 2"]
    assert lines(sheet)[0] == "AI2 — Term 2: 2 groups for 8 regular students"
    assert [week.sections() for week in weeks(sheet)] == [{"CS112 S1"}, {"CS112 S2"}]
    assert box(sheet, "AI2 Level 2-1") == [("CS112", "S1", 4, None)]


def test_a_search_for_one_groups_section_shows_that_group_alone(monkeypatch) -> None:
    """SHARED keeps the sections the lens shares between programmes."""
    fx, made = _term_2()
    everyone = {s: {**_row(AI2=4), "shared": False} for s in TermSection.objects.all()}
    everyone[made["S2"]] = {**_row(AI2=2, DS2=2), "shared": True}
    _seat(monkeypatch, everyone)
    sheet = export(fx.scenario, "SHARED AI2")["AI2"]["Term 2"]
    [week] = weeks(sheet)
    assert week.heading == "AI2 Level 2-2 — 4 regular students"
    assert week.sections() == {"CS112 S2"}


def test_a_course_only_the_groups_use_is_placed_not_missing(monkeypatch) -> None:
    """No AI2 student sits in GS104 and the lens gives it to DS2: without the
    groups the file would call it missing, though the groups count on it."""
    fx, _made = _term_2()
    gs104 = TermSection.objects.get(course_key="GS104")
    _seat(monkeypatch, {gs104: _row(plans=("DS2",), DS2=4)})
    book = export(fx.scenario)["AI2"]
    assert "GS104 S1" in weeks(book["Term 2"])[0].sections()
    assert "missing" not in _coverage_status(book)["GS104"].lower()
    assert "missing" not in _sidebar_status(book["Term 2"])["GS104"].lower()
    # A search for another course does not bring it back.
    assert "GS104 S1" not in weeks(export(fx.scenario, "AI2 CS112")["AI2"]["Term 2"])[0].sections()


# ── ES4: no groups to draw ───────────────────────────────────────────────────


def test_a_timetable_with_no_student_demand_packs_by_time() -> None:
    fx = GroupScenario(2, programs=("AI2",))
    fx.course(2, "CS112", {"S1": "SUN 09:00-10:15", "S2": "MON 09:00-10:15"})
    fx.plan("AI2", 2, "CS112")
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    text = " ".join(lines(sheet))
    assert "regular student" not in text and "no groups" not in text
    assert "Group 1" in text and "Group 2" in text


def test_groups_that_cannot_be_planned_never_cost_the_export(monkeypatch, caplog) -> None:
    fx, _made = _term_2()

    def broken(_scenario):
        raise RuntimeError("boom")

    monkeypatch.setattr(per_plan, "scenario_groups", broken)
    sheet = export(fx.scenario)["AI2"]["Term 2"]
    assert not [line for line in lines(sheet) if "regular student" in line]
    assert any("CS112 S1" in str(c.value) for row in sheet.iter_rows() for c in row)
    assert any("student groups" in record.getMessage() for record in caplog.records)


def test_the_groups_are_planned_once_for_every_file(monkeypatch) -> None:
    fx, _made = _term_2()
    real, calls = per_plan.scenario_groups, []

    def spy(scenario):
        calls.append(scenario.id)
        return real(scenario)

    monkeypatch.setattr(per_plan, "scenario_groups", spy)
    assert set(export(fx.scenario)) == {"AI2", "DS2"}
    assert calls == [fx.scenario.id]


@override_settings(TIMETABLE_SECTION_PROGRAMME_PREFERENCE=False)
def test_with_the_marks_off_a_mark_moves_no_group() -> None:
    fx, _made = _term_2()

    def boxes() -> list:
        book = export(fx.scenario)
        return [box(book["AI2"]["Term 2"], f"AI2 Level 2-{n}") for n in (1, 2)]

    marked = boxes()
    TermSection.objects.update(preferred_programme="DS2")
    assert boxes() == marked
