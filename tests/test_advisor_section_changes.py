"""`changes_that_make_room` of the advisor chat's `my_clash_free_sections`, from real rows.

The search is tested in `test_section_swaps` and `test_planner_swaps`. Here: when the chat asks
it, what it says, what may leave for a remote model, what an answer may quote, and the answer
written without a model.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from core.models import ProgrammeRequirement
from core.services import planner_swaps
from core.services.academic_settings import save_defaults
from core.services.answer_consistency import (
    _SECTION_NEAR,
    UNSUPPORTED_ACADEMIC_FACT,
    check_answer,
)
from core.services.llm_remote_privacy import RemoteIdentityMap, project_tool_result_for_remote
from core.services.rbac import ROLE_STUDENT
from core.services.student_advisor_v2 import _safe_section_answer
from core.services.virtual_advisor_capabilities import get_default_registry
from tests.section_moves_support import (
    EXPECTED,
    OTHER,
    OWN,
    REGISTERED,
    TERM,
    YEAR,
    add_section,
    add_student,
    register,
)

pytestmark = pytest.mark.django_db

SID = 4_790_002
TOOL = "my_clash_free_sections"

#: The student is in CS902 M1 and CS903 M1. CS901 M1 meets at the time of CS902 M1.
SECTIONS = {
    "CS901 M1": "SUN 08:00-09:15",
    "CS902 M1": "SUN 08:30-09:45",
    "CS902 M2": "MON 13:00-14:15",
    "CS903 M1": "TUE 08:00-09:15",
    "CS903 M2": "WED 08:00-09:15",
}


@pytest.fixture(autouse=True)
def _a_student_of_this_term() -> None:
    save_defaults(int(YEAR), int(TERM), int(YEAR), int(TERM))
    add_student(SID)


def world(
    changed: dict[str, str] | None = None,
    *,
    held: tuple[str, ...] = ("CS902 M1", "CS903 M1"),
    source: str = REGISTERED,
    names: dict[str, str] | None = None,
) -> None:
    """These sections on file, each course in the student's plan. ``held`` are the student's."""
    rows = {}
    for name, times in {**SECTIONS, **(changed or {})}.items():
        if times is None:
            continue
        code = name.split()[0]
        ProgrammeRequirement.objects.get_or_create(
            program=OWN,
            course_code=code,
            defaults={
                "course_name": f"COURSE {code}",
                "programme_term": 3,
                "credit_hours": 3,
                "type": "Mandatory",
            },
        )
        course_name = (names or {}).get(code, f"مقرر {code}")
        rows[name] = add_section(name, times, course_name=course_name)
    register(SID, *(rows[name] for name in held), source=source)


def ask(*codes: str) -> dict[str, Any]:
    result = get_default_registry().execute(
        TOOL,
        {"course_codes": list(codes)},
        scope={"role": ROLE_STUDENT, "student_id": SID},
        ctx={"academic_year": int(YEAR), "term": int(TERM)},
    )
    assert result["ok"] is True, result
    return result


def room(result: dict[str, Any], code: str) -> dict[str, Any] | None:
    (course,) = [c for c in result["courses"] if c["course_code"] == code]
    return course.get("changes_that_make_room")


ONE_WAY = {
    "searched_to_the_end": True,
    "ways": [
        {
            "section": "M1",
            "meetings": ["SUN 08:00-09:15"],
            "same_times": [],
            "sections_to_change": [
                {
                    "course_code": "CS902",
                    "from_section": "M1",
                    "to_section": "M2",
                    "meetings": ["MON 13:00-14:15"],
                    "same_times": [],
                }
            ],
            "campus_days_now": 2,
            "campus_days_after": 3,
            "waiting_minutes_now": 0,
            "waiting_minutes_after": 0,
        }
    ],
}


@pytest.fixture()
def searches(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The courses of every search that is made."""
    made: list[list[str]] = []
    search = planner_swaps.for_courses

    def counted(asked, **how):
        made.append(sorted(asked))
        return search(asked, **how)

    monkeypatch.setattr(planner_swaps, "for_courses", counted)
    return made


# ---------------------------------------------------------------------------
# What the tool says
# ---------------------------------------------------------------------------


def test_a_new_course_is_told_the_one_change_that_lets_it_in():
    world()
    result = ask("CS901")
    (course,) = result["courses"]
    assert course["status"] == "ALL_CLASH"
    assert course["clash_free"] == []
    assert room(result, "CS901") == ONE_WAY
    assert "changes_that_make_room" in result["note"]


def test_two_courses_to_change_are_both_named_with_the_sections_at_the_same_times():
    world(
        {
            "CS901 M1": "SUN 08:00-09:15; TUE 08:00-09:15",
            "CS901 M5": "SUN 08:00-09:15; TUE 08:00-09:15",
            "CS902 M7": SECTIONS["CS902 M2"],
        }
    )
    (way,) = room(ask("CS901"), "CS901")["ways"]
    assert (way["section"], way["same_times"]) == ("M1", ["M5"])
    assert way["meetings"] == ["SUN 08:00-09:15", "TUE 08:00-09:15"]
    assert [
        (c["course_code"], c["from_section"], c["to_section"], c["same_times"])
        for c in way["sections_to_change"]
    ] == [("CS902", "M1", "M2", ["M7"]), ("CS903", "M1", "M2", [])]


def test_the_days_and_the_waiting_of_a_way_are_those_before_and_after():
    world({"CS903 M1": "SUN 12:00-13:15"})
    (way,) = room(ask("CS901"), "CS901")["ways"]
    # Now two classes on Sunday. After it CS902 is on Monday, and CS901 starts before it did.
    assert (way["campus_days_now"], way["campus_days_after"]) == (1, 2)
    assert (way["waiting_minutes_now"], way["waiting_minutes_after"]) == (135, 165)


def test_where_no_change_helps_that_is_said():
    world({"CS902 M2": "SUN 08:00-09:15"})
    assert room(ask("CS901"), "CS901") == {"searched_to_the_end": True, "ways": []}


def test_a_section_with_unknown_times_leaves_the_question_open():
    world({"CS902 M2": SECTIONS["CS901 M1"], "CS901 M2": ""}, held=("CS902 M1",))
    result = ask("CS901")
    assert result["courses"][0]["status"] == "NOT_DETERMINABLE"
    assert room(result, "CS901") == {"searched_to_the_end": False, "ways": []}


def held_course_world(**how: Any) -> None:
    # M2 of CS902 takes the hours of CS903, which has another section.
    world({"CS902 M2": f"SUN 09:45-10:30; {SECTIONS['CS903 M1']}"}, **how)


def test_a_course_the_student_is_in_names_only_the_other_courses_to_change():
    held_course_world()
    result = ask("CS902")
    (course,) = result["courses"]
    assert course["status"] == "OK"
    assert [s["section"] for s in course["clash_free"]] == ["M1"]
    (way,) = room(result, "CS902")["ways"]
    assert way["section"] == "M2"
    assert way["meetings"] == ["SUN 09:45-10:30", "TUE 08:00-09:15"]
    assert [
        (c["course_code"], c["from_section"], c["to_section"]) for c in way["sections_to_change"]
    ] == [("CS903", "M1", "M2")]


def test_a_course_that_fits_is_not_searched_for(searches, monkeypatch):
    from core.services import planner_builder

    catalogues: list[list[str]] = []
    read = planner_builder._catalog_for_courses

    def counted(year, term, codes, *args, **how):
        catalogues.append(list(codes))
        return read(year, term, codes, *args, **how)

    monkeypatch.setattr(planner_builder, "_catalog_for_courses", counted)
    world({"CS901 M2": "THU 08:00-09:15"})
    # CS901 has a free section, and so has CS903 beside the one the student is in.
    result = ask("CS901", "CS903", "CS999")
    assert all("changes_that_make_room" not in course for course in result["courses"])
    assert searches == []
    assert catalogues == [["CS901", "CS903", "CS999"]]


def test_the_courses_that_need_it_are_searched_for_together(searches):
    world({"CS904 M1": SECTIONS["CS901 M1"], "CS905 M1": "THU 08:00-09:15"})
    result = ask("CS901", "CS904", "CS905")
    assert searches == [["CS901", "CS904"]]
    assert room(result, "CS901")["ways"] and room(result, "CS904")["ways"]
    assert room(result, "CS905") is None


def test_an_expected_plan_is_asked_about_as_a_forecast():
    world(source=EXPECTED)
    result = ask("CS901")
    assert result["baseline_kind"] == "EXPECTED_PLAN"
    assert room(result, "CS901") == ONE_WAY


def test_a_project_the_student_is_in_never_changes():
    world(
        {"CS902 M2": SECTIONS["CS903 M1"]},
        names={"CS902": "مشروع التخرج (1)"},
    )
    result = ask("CS901", "CS902")
    assert room(result, "CS901") == {"searched_to_the_end": True, "ways": []}
    assert room(result, "CS902") is None


def test_a_project_is_known_by_its_name_in_the_plan_too():
    world()
    plan = ProgrammeRequirement.objects.filter(program=OWN, course_code="CS902")
    assert plan.update(course_name="Graduation Project (1)") == 1
    assert room(ask("CS901"), "CS901") == {"searched_to_the_end": True, "ways": []}


def test_a_section_of_another_programme_is_never_named():
    world({"CS902 M2": None})
    add_section("CS902 M2", SECTIONS["CS902 M2"], programmes=(OTHER,))
    assert room(ask("CS901"), "CS901") == {"searched_to_the_end": True, "ways": []}


def test_sections_of_the_other_branch_and_the_other_side_are_never_named():
    # Each of these would let the course in.
    world(
        {
            "CS902 M2": None,
            "CS902 YM2": "MON 08:00-09:15",
            "CS902 F2": "MON 10:00-11:15",
            "CS901 YM1": "THU 08:00-09:15",
        }
    )
    result = ask("CS901")
    assert room(result, "CS901") == {"searched_to_the_end": True, "ways": []}
    assert "YM" not in json.dumps(result)


# ---------------------------------------------------------------------------
# What may leave for a remote model
# ---------------------------------------------------------------------------


def projected(result: dict[str, Any]) -> dict[str, Any]:
    return project_tool_result_for_remote(TOOL, result, RemoteIdentityMap())


def test_every_named_field_of_a_way_reaches_the_model_and_no_other():
    world()
    result = ask("CS901")
    found = result["courses"][0]["changes_that_make_room"]
    way = found["ways"][0]
    change = way["sections_to_change"][0]
    for where in (found, way, change):
        where["student_id"] = SID
        where["room"] = "ROOM-77"
    way["meetings_detail"] = [{"instructor": "TEACHER NAME"}]
    change["meetings"] = [*change["meetings"], {"instructor": "TEACHER NAME"}]
    assert projected(result)["courses"][0]["changes_that_make_room"] == ONE_WAY


def test_a_value_of_the_wrong_kind_does_not_pass():
    world()
    result = ask("CS901")
    way = result["courses"][0]["changes_that_make_room"]["ways"][0]
    way["campus_days_now"] = {"name": "SAMPLE"}
    way["section"] = {"name": "SAMPLE"}
    assert "SAMPLE" not in json.dumps(projected(result)["courses"])


@pytest.mark.parametrize(
    "place",
    ["section", "same_times", "from_section", "to_section", "change_same_times"],
)
def test_a_way_that_names_another_branch_is_dropped(place):
    world()
    result = ask("CS901")
    way = result["courses"][0]["changes_that_make_room"]["ways"][0]
    change = way["sections_to_change"][0]
    if place == "change_same_times":
        change["same_times"] = ["YM9"]
    elif place == "same_times":
        way["same_times"] = ["YM9"]
    elif place == "section":
        way["section"] = "YM9"
    else:
        change[place] = "YM9"
    # With a way taken out, "none" would no longer be true.
    assert projected(result)["courses"][0]["changes_that_make_room"] == {
        "searched_to_the_end": False,
        "ways": [],
    }


def test_an_unfinished_search_stays_unfinished_for_the_model():
    world({"CS902 M2": SECTIONS["CS901 M1"], "CS901 M2": ""}, held=("CS902 M1",))
    found = projected(ask("CS901"))["courses"][0]["changes_that_make_room"]
    assert found == {"searched_to_the_end": False, "ways": []}


# ---------------------------------------------------------------------------
# What an answer may quote
# ---------------------------------------------------------------------------


def violations(answer: str, result: dict[str, Any]) -> list[str]:
    return check_answer(answer, tool_results=[result], question="CS901?", required_tools={TOOL})


#: Two courses have to change, and every section has two classes, as most real ones do.
TWO_CLASSES = {
    "CS901 M1": "SUN 08:00-09:15; TUE 08:00-09:15",
    "CS902 M1": "SUN 08:30-09:45; MON 08:30-09:45",
    "CS902 M2": "MON 13:00-14:15; WED 13:00-14:15",
    "CS903 M1": "TUE 08:00-09:15; THU 08:00-09:15",
    "CS903 M2": "TUE 10:00-11:15; THU 10:00-11:15",
}
MON, THU = "Mon 13:00-14:15, Wed 13:00-14:15", "Tue 10:00-11:15, Thu 10:00-11:15"
AR_MON, AR_THU = (
    "الاثنين 13:00-14:15، الأربعاء 13:00-14:15",
    "الثلاثاء 10:00-11:15، الخميس 10:00-11:15",
)

QUOTED = [
    f"CS901 fits if CS902 changes from section M1 to M2 ({MON}) and CS903 changes from "
    f"section M1 to M2 ({THU}); CS901 would then be in section M1 (Sun 08:00-09:15).",
    f"Move CS902 from M1 to M2 ({MON}) and CS903 from M1 to M2 ({THU}). CS901 section M1 fits.",
    f"Change CS902 section M1 to M2 ({MON}) and CS903 section M1 → M2 ({THU}).",
    f"Swap CS903 section M1 for section M2 ({THU}) and CS902 section M1 for M2 ({MON}).",
    f"يمكن إدراج CS901 إذا تغيّرت شعبة CS902 من M1 إلى M2 ({AR_MON})، وتغيّرت شعبة CS903 من "
    f"M1 إلى M2 ({AR_THU})، ويكون CS901 حينها في الشعبة M1 (الأحد 08:00-09:15).",
    f"انقل CS902 من الشعبة M1 إلى الشعبة M2 ({AR_MON}) وانقل CS903 من M1 إلى M2 ({AR_THU}).",
    f"استبدل في CS902 الشعبة M1 بـ M2 ({AR_MON}) وفي CS903 الشعبة M1 بالشعبة M2 ({AR_THU}).",
    f"CS902 section M1 -> M2 ({MON}) and CS903 section M1 -> section M2 ({THU}).",
    f"غيّر في CS902 الشعبة M1 ← M2 ({AR_MON}) وفي CS903 الشعبة M1 ← الشعبة M2 ({AR_THU}).",
]


@pytest.mark.parametrize("answer", QUOTED)
def test_quoting_a_way_is_not_an_invention(answer):
    world(TWO_CLASSES)
    result = ask("CS901")
    assert len(room(result, "CS901")["ways"][0]["sections_to_change"]) == 2
    assert violations(answer, result) == []


@pytest.mark.parametrize(
    ("answer", "true"),
    [
        # The section and its class stand before the course.
        ("CS901 M1 (Sun 08:00-09:15), then M2 (Mon 13:00-14:15) of CS902.", True),
        ("CS901 M1 (Sun 08:00-09:15), then M2 (Tue 10:00-11:15) of CS902.", False),
        ("The section (M1, Sun 08:00-09:15) of CS901 fits.", True),
        ("The section (M1, Mon 13:00-14:15) of CS901 fits.", False),
        # What follows a comma inside the brackets belongs to the course before them.
        ("CS902 M2 (two classes, Wed 13:00-14:15) and CS903 M2 (Thu 10:00-11:15).", True),
        ("CS902 M2 (two classes, Tue 10:00-11:15) and CS903 M2 (Thu 10:00-11:15).", False),
        # Unless a course of its own stands there.
        ("Two courses (CS901 M5, CS902 M2) fit.", True),
        ("Two courses (CS901 M1, CS902 M5) fit.", False),
        # The classes given are those of the section given up.
        ("CS902 changes from section M1 to section M2 (Mon 13:00-14:15).", True),
        ("CS902 changes from section M1 to section M2 (Sun 08:30-09:45).", False),
        ("غيّر CS902 من الشعبة M1 إلى الشعبة M2 (الاثنين 13:00-14:15).", True),
        ("غيّر CS902 من الشعبة M1 إلى الشعبة M2 (الأحد 08:30-09:45).", False),
    ],
)
def test_a_class_is_read_with_the_course_it_is_said_of(answer, true):
    world({**TWO_CLASSES, "CS901 M5": TWO_CLASSES["CS901 M1"]})
    # Asked about all three, so that every section and every class of them is in a list.
    found = violations(answer, ask("CS901", "CS902", "CS903"))
    assert found == [] if true else UNSUPPORTED_ACADEMIC_FACT in found


def test_the_code_of_a_course_is_not_a_section():
    text = "شعبة CS902 ثم section YM101 ثم الشعبة M1 ثم section F116"
    assert _SECTION_NEAR.findall(text) == ["YM101", "M1", "F116"]


@pytest.mark.parametrize(
    ("heading", "line"),
    [
        (heading, line)
        for heading, *lines in (
            (
                "Your expected timetable:",
                "CS901 fits if CS902 changes from section M1 to M2.",
                "No change of one or two sections makes room for CS901.",
                "The system has 1 recorded sections for CS901.",
                "The system records 1 sections for CS901, but none match.",
                "No section for CS901 is recorded in this system's data.",
            ),
            (
                "الجدول المتوقع:",
                "يمكن إدراج CS901 إذا تغيّرت شعبة CS902 من M1 إلى M2.",
                "يمكن الانتقال إلى شعبة أخرى من CS901.",
                "لا يكفي تغيير شعبة أو شعبتين لإفساح المجال لمقرر CS901.",
                "عدد الشُعب المدرجة للمقرر CS901 في بيانات النظام: 1.",
            ),
        )
        for line in lines
    ],
)
def test_a_line_about_what_is_on_file_is_no_claim_about_the_timetable_above_it(heading, line):
    world(source=EXPECTED)
    result = ask("CS901")
    assert UNSUPPORTED_ACADEMIC_FACT not in violations(f"{heading}\n{line}", result)
    assert UNSUPPORTED_ACADEMIC_FACT in violations(f"{heading}\nCS901 M1.", result)


@pytest.mark.parametrize("answer", QUOTED)
def test_the_classes_of_one_course_are_never_read_as_those_of_another(answer):
    """The same sentences with the classes of the two courses changed about."""
    world(TWO_CLASSES)
    for one, other in ((MON, THU), (AR_MON, AR_THU)):
        answer = answer.replace(one, "#").replace(other, one).replace("#", other)
    assert UNSUPPORTED_ACADEMIC_FACT in violations(answer, ask("CS901"))


@pytest.mark.parametrize(
    "answer",
    [
        # A section that is in no list.
        "CS901 fits if CS902 changes from section M1 to M9.",
        "CS901 fits if CS902 changes from section M8 to M2.",
        # The wrong way round: M2 is not the student's.
        "In your registered timetable CS902 changes from section M2 to M1.",
        "حسب الجدول المسجل: CS902 من M2 إلى M1.",
        # Classes that are not those of the section taken.
        "CS901 fits if CS902 changes from section M1 to M2 (Sun 08:30-09:45).",
        "CS902 section M2 meets Mon 15:00-16:15.",
    ],
)
def test_what_is_in_no_list_is_still_flagged(answer):
    world()
    assert UNSUPPORTED_ACADEMIC_FACT in violations(answer, ask("CS901"))


@pytest.mark.parametrize(
    ("source", "true", "false"),
    [
        (REGISTERED, "registered timetable", "expected timetable"),
        (EXPECTED, "expected timetable", "registered timetable"),
    ],
)
def test_the_section_given_up_is_held_as_the_baseline_says(source, true, false):
    world(source=source)
    result = ask("CS901")
    assert violations(f"CS902 is in section M1 in your {true}.", result) == []
    assert UNSUPPORTED_ACADEMIC_FACT in violations(
        f"CS902 is in section M1 in your {false}.", result
    )
    assert UNSUPPORTED_ACADEMIC_FACT in violations(
        f"In your {false}, CS902 changes from section M1 to M2.", result
    )
    # The section a change would take is in neither timetable.
    assert UNSUPPORTED_ACADEMIC_FACT in violations(
        f"CS902 is in section M2 in your {true}.", result
    )


@pytest.mark.parametrize(
    "answer",
    [
        "In your expected timetable CS902 is in section M2 instead of the expected M1.",
        "In your expected timetable CS901 would then be in section M1.",
        "حسب الجدول المتوقع: CS902 من M1 إلى M2.",
        "حسب الجدول المتوقع: CS902 في الشعبة M2 بدلًا من M1.",
        "حسب الجدول المتوقع: CS901 يكون حينها في الشعبة M1.",
    ],
)
def test_the_words_of_a_change_are_no_claim_about_the_timetable_of_the_student(answer):
    world(source=EXPECTED)
    assert violations(answer, ask("CS901")) == []


def test_a_section_named_only_for_being_at_the_same_times_may_be_quoted():
    world({"CS901 M5": SECTIONS["CS901 M1"], "CS902 M7": SECTIONS["CS902 M2"]})
    result = ask("CS901")
    # Only the way names them: take them out of the other lists.
    result["courses"][0]["clashing"] = []
    assert violations("CS901 section M5 meets Sun 08:00-09:15.", result) == []
    assert violations("CS902 section M7 meets Mon 13:00-14:15.", result) == []


# ---------------------------------------------------------------------------
# The answer written without a model
# ---------------------------------------------------------------------------

SEATS_EN = "Check the seats in the university portal before changing any section."
SEATS_AR = "تحقق من المقاعد في بوابة الجامعة قبل تغيير أي شعبة."


def safe(language: str, result: dict[str, Any]) -> str:
    answer = _safe_section_answer(language, [result])
    assert violations(answer, result) == [], answer
    return answer


@pytest.mark.parametrize(
    ("source", "english", "arabic"),
    [
        (
            REGISTERED,
            "CS901 fits if CS902 changes from section M1 to M2 (Mon 13:00-14:15); "
            "CS901 would then be in section M1 (Sun 08:00-09:15).",
            "يمكن إدراج CS901 إذا تغيّرت شعبة CS902 من M1 إلى M2 (الاثنين 13:00-14:15)، "
            "ويكون CS901 حينها في الشعبة M1 (الأحد 08:00-09:15).",
        ),
        (
            EXPECTED,
            "CS901 fits if CS902 is in section M2 instead of the expected M1 (Mon 13:00-14:15); "
            "CS901 would then be in section M1 (Sun 08:00-09:15).",
            "يمكن إدراج CS901 إذا كان CS902 في الشعبة M2 بدلًا من M1 المتوقعة "
            "(الاثنين 13:00-14:15)، ويكون CS901 حينها في الشعبة M1 (الأحد 08:00-09:15).",
        ),
    ],
)
def test_the_best_way_is_written_in_full(source, english, arabic):
    world(source=source)
    result = ask("CS901")
    for language, sentence, seats in (("English", english, SEATS_EN), ("Arabic", arabic, SEATS_AR)):
        lines = safe(language, result).split("\n")
        assert sentence in lines
        assert seats in lines
        assert "There are other ways as well." not in lines
        assert "وتوجد طرق أخرى كذلك." not in lines


def test_two_changes_the_same_times_and_other_ways_are_written():
    world(
        {
            "CS901 M1": "SUN 08:00-09:15; TUE 08:00-09:15",
            "CS901 M5": "SUN 08:00-09:15; TUE 08:00-09:15",
            "CS902 M7": SECTIONS["CS902 M2"],
        }
    )
    result = ask("CS901")
    way = result["courses"][0]["changes_that_make_room"]["ways"][0]
    worse = {**way, "sections_to_change": way["sections_to_change"][:1], "section": "M5"}
    result["courses"][0]["changes_that_make_room"]["ways"] = [way, worse]
    english = safe("English", result)
    assert (
        "CS901 fits if CS902 changes from section M1 to M2 (or M7 at the same times) "
        "(Mon 13:00-14:15) and CS903 changes from section M1 to M2 (Wed 08:00-09:15); "
        "CS901 would then be in section M1 (or M5 at the same times) "
        "(Sun 08:00-09:15, Tue 08:00-09:15)."
    ) in english
    assert "There are other ways as well." in english
    arabic = safe("Arabic", result)
    assert (
        "من M1 إلى M2 (أو M7 في الأوقات نفسها) (الاثنين 13:00-14:15)، وتغيّرت شعبة CS903 " in arabic
    )
    assert "(الأحد 08:00-09:15، الثلاثاء 08:00-09:15)." in arabic
    assert "وتوجد طرق أخرى كذلك." in arabic


@pytest.mark.parametrize("source", [REGISTERED, EXPECTED])
def test_a_course_the_student_is_in_is_written_as_another_section_of_it(source):
    held_course_world(source=source)
    result = ask("CS902")
    english = safe("English", result)
    assert "Another section of CS902 fits if CS903 " in english
    assert "CS902 would then be in section M2 (Sun 09:45-10:30, Tue 08:00-09:15)." in english
    arabic = safe("Arabic", result)
    assert "يمكن الانتقال إلى شعبة أخرى من CS902 إذا " in arabic


@pytest.mark.parametrize("source", [REGISTERED, EXPECTED])
def test_no_way_is_written_only_when_everything_was_looked_at(source):
    world({"CS902 M2": "SUN 08:00-09:15"}, source=source)
    result = ask("CS901")
    english, arabic = safe("English", result), safe("Arabic", result)
    assert "No change of one or two sections makes room for CS901." in english
    assert "لا يكفي تغيير شعبة أو شعبتين لإفساح المجال لمقرر CS901." in arabic
    assert SEATS_EN not in english and SEATS_AR not in arabic

    result["courses"][0]["changes_that_make_room"]["searched_to_the_end"] = False
    assert "makes room" not in safe("English", result)
    assert "لإفساح المجال" not in safe("Arabic", result)


def test_no_way_for_a_course_the_student_is_in():
    world({"CS902 M2": SECTIONS["CS903 M1"], "CS903 M2": None})
    result = ask("CS902")
    assert "No change of one or two sections makes room for another section of CS902." in safe(
        "English", result
    )
    assert "لإفساح المجال لشعبة أخرى من مقرر CS902." in safe("Arabic", result)


@pytest.mark.parametrize("source", [REGISTERED, EXPECTED])
def test_the_whole_answer_about_several_courses_is_accepted(source):
    """A line about the student's timetable, then lines about what is only on file, and a course
    whose own section stands behind the twenty that are listed."""
    many = {f"CS904 M{number}": "" for number in range(1, 31)}
    world(
        {**TWO_CLASSES, **many, "CS905 F1": "THU 13:00-14:15"},
        held=("CS902 M1", "CS903 M1", "CS904 M30"),
        source=source,
    )
    result = ask("CS904", "CS901", "CS903", "CS905", "CS999")
    listed = [s["section"] for s in result["courses"][0]["indeterminate"]]
    assert len(listed) == 20 and "M30" not in listed
    english, arabic = safe("English", result), safe("Arabic", result)
    assert "Section M30 of CS904" in english and "CS901 fits if CS902 " in english
    assert "الشعبة M30 للمقرر CS904" in arabic and "يمكن إدراج CS901 إذا " in arabic
    for line in ("لا تطابق برنامجك", "لا تظهر للمقرر CS999", SEATS_AR):
        assert line in arabic
    assert SEATS_EN in english


def test_a_course_that_fits_has_no_word_of_changes():
    world({"CS901 M2": "THU 08:00-09:15"})
    result = ask("CS901")
    for language in ("English", "Arabic"):
        answer = safe(language, result)
        assert "fits if" not in answer and "يمكن إدراج" not in answer
        assert SEATS_EN not in answer and SEATS_AR not in answer
