"""The advising chat while the next term is planned beside the running one.

"Now" is the running term and "next term" the planned one. The states A, B and C, and the small
made-up plan with its sections, are those of `advisor_two_terms_support`.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.models import Course, Prerequisite, StudentCourse, TermSection
from core.services import answer_consistency, real_sections, student_otp, student_sections
from core.services.academic_settings import save_defaults
from core.services.advisor_presentations import graduation_presentation_from_tool_results
from core.services.advisor_principal import AdvisorPrincipal
from core.services.answer_consistency import check_answer
from core.services.llm_remote_privacy import RemoteIdentityMap, project_tool_result_for_remote
from core.services.rbac import ROLE_STUDENT, ROLE_SUPER_ADMIN
from core.services.student_advisor_v2 import _safe_v21_planned_answer, answer_student_advisor_v2
from core.services.student_advisor_v21 import answer_student_advisor_v21
from core.services.student_advisor_v21_synthesis import joined_answer_blocks
from core.services.student_graduation import RECOMMENDED_CURRENT_TERM, REGISTERED_TIMETABLE
from core.services.timetable_request_copy import term_text
from core.services.virtual_advisor import (
    _two_terms_prompt,
    answer_virtual_advisor,
    studied_in_an_earlier_term,
)
from core.services.virtual_advisor_capabilities import get_default_registry
from tests.advisor_two_terms_support import (
    BOTH,
    NOW_ONLY,
    PLAN,
    PROGRAMME,
    ask,
    build_world,
    in_state,
    labels,
)
from tests.section_moves_support import add_section, record, register
from tests.test_student_advisor_v2 import FakeClient, _answer_turn, _tool_turn
from tests.test_student_advisor_v21 import ScriptedClient, _planner_turn
from tests.test_student_advisor_v21_synthesis import _main_term_load_policy
from tests.test_virtual_advisor_agent_loop import FakeToolClient, _tool_call
from tests.test_virtual_advisor_agent_loop import _tool_turn as _staff_turn

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def world() -> dict[str, TermSection]:
    return build_world()


def principal(sid: int = BOTH) -> AdvisorPrincipal:
    return AdvisorPrincipal(role=ROLE_STUDENT, student_id=sid)


def said(language: str, result: dict) -> str:
    """The answer that the server writes from it, which has to hold against the evidence."""
    text, supported, _style = _safe_v21_planned_answer(
        language, [result], "", planned_tools=(result["tool"],)
    )
    assert supported
    assert refused(text, result) == []
    return text


def refused(
    answer: str, result: dict, *beside: dict, question: str = "", whole: bool = True
) -> list[str]:
    """What the check of a finished answer has against this one: ``whole`` when the question was
    for this very result, which has to be told then."""
    return check_answer(
        answer,
        tool_results=[result, *beside],
        question=question,
        required_tools=(result["tool"],) if whole else (),
        known_course_codes=frozenset(PLAN),
    )


# ---------------------------------------------------------------------------
# What the model is told about the terms
# ---------------------------------------------------------------------------

QUESTION = "Thank you for the help."


def student_chat() -> str:
    client = FakeClient(_answer_turn("You are welcome."))
    answer_student_advisor_v2(question=QUESTION, principal=principal(), llm_client=client)
    return client.messages[0][-1]["content"].split("verified_policy_evidence")[0]


def student_chat_v21() -> str:
    client = ScriptedClient(_planner_turn("direct"))
    answer_student_advisor_v21(question=QUESTION, principal=principal(), llm_client=client)
    return client.calls[0]["messages"][-1]["content"]


def staff_chat() -> str:
    client = FakeToolClient([_staff_turn((), "You are welcome.")])
    answer_virtual_advisor(question=QUESTION, principal=principal(), client=client)
    # The record of the student comes before it.
    return client.tool_messages_seen[0][-1]["content"].split("\n\n", 1)[1]


def staff_chat_without_tools() -> str:
    client = FakeToolClient([], reject_tools=True, plain_answers=["You are welcome."])
    answer_virtual_advisor(question=QUESTION, principal=principal(), client=client)
    return client.chat_calls[0][-1]["content"].split("\n\n", 1)[1]


#: Word for word the prompts that the recorded evaluation was run with.
RECORDED = {
    student_chat: (
        "answer_language: English\n"
        "answer_style: Plain English\n"
        "configured_planning_term_hijri: 1448/1\n"
        "graduation_system_current_term_hijri: 1448/1\n"
        "Use this configured term unless the student explicitly asks about another. Graduation "
        "scenarios use graduation_system_current_term_hijri and the typed "
        "planning_baseline_kind; do not substitute the planning/import term. "
        "Do not ask for a Gregorian year.\n"
        f"student_question: {QUESTION}\n"
    ),
    student_chat_v21: (
        "configured_planning_term_hijri: 1448/1\n"
        "prior_verified_artifact_available: False\n"
        "prior_verified_artifact: {}\n"
        f"student_question: {QUESTION}"
    ),
    staff_chat: f"answer_language: English\n\nlatest_question:\n{QUESTION}",
    staff_chat_without_tools: f"answer_language: English\n\nlatest_question:\n{QUESTION}",
}


@pytest.mark.parametrize("prompt", RECORDED)
def test_the_prompt_names_two_terms_only_while_two_are_open(prompt):
    in_state("A")
    assert prompt() == RECORDED[prompt]
    in_state("C")
    assert prompt() == RECORDED[prompt].replace("1448/1", "1448/2")

    in_state("B")
    lines = _two_terms_prompt(1448, 2)
    assert lines.startswith("running_term_hijri: 1448/1; term_being_planned_hijri: 1448/2.\n")
    assert lines.count("\n") == 3
    message = prompt()
    assert message.count(lines) == 1
    assert message.replace(lines, "") == RECORDED[prompt].replace("1448/1", "1448/2")


def test_state_c_a_chat_of_the_staff_about_the_term_that_is_over_is_no_plan():
    in_state("C")
    assert _two_terms_prompt(1448, 1) == ""
    week = ask("my_timetable", chat_term=1)
    assert (week["academic_year"], week["term"], labels(week)) == (1448, 1, {"M11", "M12"})
    assert "planned_term" not in week
    assert "1448/1 is not the running term, which is 1448/2: nothing here is" in week["note"]


def test_what_a_model_gets_with_a_result_names_both_terms_while_two_are_open():
    told = {
        "recommend_courses": (
            "All of it is about 1448/2, not the running term 1448/1: already_in_current_timetable "
            "and current_registered_credit_hours are the registrations of 1448/2."
        ),
        "my_timetable": (
            "This is the running term, 1448/1: what the student sits in now, and with whom. "
            "planned_term is their week in 1448/2, the term being planned."
        ),
        **dict.fromkeys(
            ("my_progress", "my_plan_by_term", "why_course_locked"),
            "This is about 1448/2, a later term than the running one (1448/1): what is being "
            "studied now counts as passed by then.",
        ),
    }

    def notes() -> dict[str, str]:
        results = {
            tool: ask(tool, **({"course_code": "TW201"} if tool == "why_course_locked" else {}))
            for tool in told
        }
        return {tool: row.get("note") or row["explanation"] for tool, row in results.items()}

    in_state("B")
    for tool, note in notes().items():
        assert told[tool] in note, tool
    planned = ask("my_timetable")["planned_term"]
    assert "1448/2 is not the running term, which is 1448/1: nothing here is" in planned["note"]
    for state in "AC":
        in_state(state)
        for tool, note in notes().items():
            assert "1448" not in note, tool


# ---------------------------------------------------------------------------
# The week of now, and the week of the next term
# ---------------------------------------------------------------------------

#: What the answer opens a week with, or says when the term has none on file.
WEEK = {
    "English": "The verified registered timetable for {}",
    "Arabic": "الجدول المسجّل فعليًا {}",
}
NONE_ON_FILE = {
    "English": "No registration is on file for {} yet.",
    "Arabic": "لا يوجد في بياناتنا بعد تسجيل {}.",
}
NOW_AND_NEXT = {
    "English": ("the running term (1448/1)", "the term being planned (1448/2)"),
    "Arabic": ("للفصل الحالي (1448/1)", "للفصل الذي يجري التخطيط له (1448/2)"),
}
LANGUAGES = ("English", "Arabic")


@pytest.mark.parametrize("sid", [BOTH, NOW_ONLY])
def test_state_a_the_timetable_is_one_week(sid):
    in_state("A")
    week = ask("my_timetable", sid)
    assert (week["academic_year"], week["term"]) == (1448, 1)
    assert "planned_term" not in week
    assert labels(week) == {"M11", "M12"}
    assert "running" not in week["note"]


def test_state_b_the_timetable_gives_the_two_terms_apart():
    in_state("B")
    week = ask("my_timetable")
    planned = week.pop("planned_term")
    assert (week["academic_year"], week["term"], labels(week)) == (1448, 1, {"M11", "M12"})
    assert (planned["academic_year"], planned["term"], labels(planned)) == (1448, 2, {"M24"})
    # Each has its own totals.
    assert (week["registered_credit_hours"], planned["registered_credit_hours"]) == (6, 3)


#: The one being planned, which the prompt tells the model to use, the running one, and others
#: that nobody is registered in.
NAMED = [{"academic_year": 1448, "term": 2}, {"term": 2}, {"term": 1}, {"term": 3}]
NAMED += [{"academic_year": 1447}, {"academic_year": 1449, "term": 1}]


@pytest.mark.parametrize("named", NAMED)
def test_state_b_both_weeks_are_given_whichever_term_is_named(named):
    in_state("B")
    assert ask("my_timetable", **named) == ask("my_timetable")

    client = FakeClient(_tool_turn("my_timetable", named), *[_answer_turn("-")] * 3)
    reply = answer_student_advisor_v2(
        question="What is my timetable?", principal=principal(), llm_client=client
    )
    places = [reply["answer"].index(text) for text in ("1448/1", "M11", "1448/2", "M24")]
    assert places == sorted(places)


@pytest.mark.parametrize("named", NAMED)
def test_with_one_term_on_file_the_timetable_is_the_one_there_is(named):
    """As before a section had a term. The answer says of which term it is."""
    in_state("A")
    real_sections.links_of_term(1448, 2).delete()
    week = ask("my_timetable", **named)
    assert week == ask("my_timetable")
    assert labels(week) == {"M11", "M12"}
    assert "registered timetable for 1448/1 contains 2 courses" in said("English", week)
    assert "الجدول المسجّل فعليًا للفصل 1448/1 يحتوي على 2 مقررات" in said("Arabic", week)


def test_state_c_the_term_that_is_over_is_answered_alone_where_it_is_asked_for():
    in_state("C")
    now = ask("my_timetable")
    assert labels(now) == {"M24"}
    # By its name, and in a chat of the staff about it.
    for week in (ask("my_timetable", term=1), ask("my_timetable", chat_term=1)):
        assert (week["academic_year"], week["term"], labels(week)) == (1448, 1, {"M11", "M12"})
        assert week["running_term"] == "1448/2" and "planned_term" not in week
        sent = project_tool_result_for_remote("my_timetable", week, RemoteIdentityMap())
        assert sent["running_term"] == "1448/2"
    assert ask("my_timetable", chat_term=1, term=2) == now

    real_sections.links_of_term(1448, 1).delete()
    assert ask("my_timetable", term=1) == ask("my_timetable", chat_term=1) == now


def test_after_another_change_the_terms_before_can_still_be_asked_for():
    """1449/1 is being planned, and then running. 1448/1 and 1448/2 stay on file."""
    over, running, planned = (1448, 1, {"M11", "M12"}), (1448, 2, {"M24"}), (1449, 1, set())

    def told(**named) -> list[tuple]:
        week = ask("my_timetable", **named)
        weeks = [week, week.pop("planned_term")] if "planned_term" in week else [week]
        return [(each["academic_year"], each["term"], labels(each["meetings"])) for each in weeks]

    save_defaults(1449, 1, 1448, 2)
    assert told() == told(academic_year=1449) == [running, planned]
    assert told(academic_year=1448, term=1) == [over]
    # Without a term beside it, the year that is running says «now».
    assert told(academic_year=1448) == [running, planned]

    save_defaults(1449, 1, 1449, 1)
    assert told() == [planned]
    assert told(academic_year=1448) == [over]
    assert told(academic_year=1448, term=2) == [running]


def test_state_b_a_chat_without_a_term_tells_the_week_of_now():
    in_state("B")
    scope = {"role": ROLE_STUDENT, "student_id": BOTH}
    week = get_default_registry().execute("my_timetable", {}, scope=scope, ctx={})
    assert labels(week) == {"M11", "M12"} and "planned_term" not in week


def test_state_b_a_week_that_has_to_be_reviewed_is_told_alone(monkeypatch):
    in_state("B")
    monkeypatch.setattr(student_sections, "timetable_snapshot_kind", lambda rows: "mixed")
    week = ask("my_timetable")
    assert (week["ok"], week["baseline_kind"]) == (False, "MIXED_REVIEW_REQUIRED")
    assert "planned_term" not in week


@pytest.mark.parametrize("language", LANGUAGES)
def test_state_b_the_answer_says_which_week_is_of_which_term(language):
    in_state("B")
    now, following = (WEEK[language].format(term) for term in NOW_AND_NEXT[language])
    answer = said(language, ask("my_timetable"))
    places = [answer.index(text) for text in (now, "M11", "M12", following, "M24")]
    assert places == sorted(places)

    now, following = NOW_AND_NEXT[language]
    answer = said(language, ask("my_timetable", NOW_ONLY))
    assert answer.index(WEEK[language].format(now)) < answer.index("M11")
    assert answer.index("M12") < answer.index(NONE_ON_FILE[language].format(following))


@pytest.mark.parametrize("question", ["What is my timetable?", "ما هو جدولي؟"])
def test_state_b_a_whole_turn_tells_both_weeks(question):
    """The planner of V2.1 cannot name a term, and does not have to."""
    in_state("B")
    plan = _planner_turn("execute", [{"capability": "my_timetable", "arguments": {}}])
    reply = answer_student_advisor_v21(
        question=question, principal=principal(), llm_client=ScriptedClient(plan)
    )
    assert reply["agent"]["evidence_validation_outcome"] == "passed"
    places = [reply["answer"].index(text) for text in ("1448/1", "M11", "1448/2", "M24")]
    assert places == sorted(places)


#: Now: TW102 M11 on Sunday 08:00 and TW103 M12, 6 hours. Next: TW203 M24 on Tuesday 10:00, 3.
TRUE = [
    "You are registered in TW102 and TW103, 6 credit hours.",
    "You are registered in TW102 and TW103. In 1448/2 you are registered in TW203.",
    "In 1448/2 you are registered in TW203, 3 credit hours.",
    "Next term you are registered in TW203 section M24, Tuesday 10:00-11:15.",
    "You are registered in TW203, section M24, Tuesday 10:00-11:15, in the next term.",
    # Both terms in one sentence, each named before what it has or behind it.
    "Now you have TW102 section M11 and TW103 section M12, and next term TW203 section M24.",
    "TW102 (M11), TW103 (M12) now and TW203 (M24) in the second term.",
    "You are registered in TW102 (M11) and TW103 (M12), and next term in TW203 (M24).",
    "TW102 and TW103 are registered now, 6 credit hours, and 3 credit hours in 1448/2.",
    "| 1448/2 | TW203 | M24 |\n| 1448/1 | TW102 | M11 |\n| 1448/1 | TW103 | M12 |",
    "## 1448/1\n\n- TW102, section M11, Sunday 08:00-09:15\n- TW103, section M12\n\n"
    "## 1448/2\n\n- TW203, section M24, Tuesday 10:00-11:15",
    # «This term» is the one of now, or the one that was just named.
    "This term you have TW102 (M11) and TW103 (M12), and next term TW203 (M24).",
    "In 1448/2 one course is registered. In this term you have TW203 (M24).",
    "أنت مسجل في TW102 وTW103 بإجمالي 6 ساعات، وفي الفصل القادم أنت مسجل في TW203 الشعبة M24.",
    "في الفصل الحالي TW102 الشعبة M11 وTW103 الشعبة M12، وفي الفصل الدراسي الثاني TW203 "
    "الشعبة M24 يوم الثلاثاء 10:00-11:15.",
    "في ١٤٤٨/٢ أنت مسجل في TW203 بمجموع 3 ساعات.",
    "أنت مسجل في TW203 الشعبة M24 يوم الثلاثاء، وذلك في الترم الجاي.",
    # A name goes back over the list that it ends, and no further.
    "You are registered now in TW102 and TW103, and in TW203 next term.",
    "TW203 is registered for 1448/2. TW102 and TW103 are what you study now.",
    "TW203 is in section M24, on Tuesday 10:00-11:15, and it is in 1448/2.",
    "أنت مسجل الآن في TW102 وTW103، وTW203 هو ما تدرسه الفصل القادم.",
    "يوم الثلاثاء الساعة 10:00 عندك TW203، لكنها في الفصل 1448/2 مو الحالي.",
    "TW203 is registered for you in 1448/2, not in this term.",
    "Is TW203 this term? No. It is in 1448/2, section M24.",
    "You are registered in TW102 and TW103, and that is all until next term.",
    "You have TW102 and TW103, and in 1448/2, TW203.",
    "For 1448/2, you are currently registered in TW203 section M24.",
    "TW102, this term, TW103, this term, TW203, next term.",
    "TW203, next term, TW102, this term, now TW103.",
    "This term TW102 and TW103, and TW203, next term.",
    "This term, TW102 and TW103, next term, TW203.",
    "Now TW102 and TW103, TW203 next term.",
    "الآن، TW102 وTW103، وTW203 للفصل القادم.",
    # A table can have a row for each term, or a column.
    "| | This term | Next term |\n|---|---|---|\n| Courses | TW102, TW103 | TW203 |\n"
    "| Sections | M11, M12 | M24 |\n| Credit hours | 6 | 3 |\n| Days | Sunday, Monday | Tuesday |\n"
    "| Needs | TW103 opens TW203 | TW102 and TW103 passed |",
    "| | Current | Next |\n|---|---|---|\n| TW102 | ✓ | |\n| TW103 | ✓ | — |\n| TW203 | — | ✓ |",
    "| Current term | Next term |\n|---|---|\n| TW102 | TW203 |\n| TW103 | |",
    # A line that has its term beside it says nothing of the lines below it.
    "- TW203 (next term)\n- TW102\n- TW103",
    "- TW203 — Tuesday, next term\n- TW102 — Sunday\n- TW103 — Monday",
    "- TW102\n- TW103\n- TW203 — next term",
    "- TW203\n  (next term)\n- TW102\n- TW103",
    "Your next schedule has TW203. You sit in TW102 and TW103 now.",
    "في جدولك الجديد TW203، وتدرس الآن TW102 وTW103.",
    # A table for each term, one that has a column for each course, and what stands below them.
    "| Day | Now |\n|---|---|\n| Sunday | TW102 |\n| Monday | TW103 |\n| Tuesday | — |\n\n"
    "| Day | Next term |\n|---|---|\n| Sunday | — |\n| Tuesday | TW203 |",
    "| | This term | Next term |\n|---|---|---|\n| Sunday | TW102 | — |\n| Monday | TW103 | — |\n"
    "| Tuesday | — | TW203 |\n| Wednesday | — | — |",
    "| | TW102 | TW103 | TW203 |\n|---|---|---|---|\n| Term | now | now | next |\n"
    "| Section | M11 | M12 | M24 |",
    "| This term | Next term |\n|---|---|\n| TW102, TW103 | TW203 |\n\n"
    "TW203 has section M24, and TW102 has section M11.",
    "**Next term:** TW203\n\nTW102 and TW103 are the courses that you have to pass first.",
    "Your registered courses:\n\n| | TW102 | TW103 | TW203 |\n|---|---|---|---|\n"
    "| Term | now | now | next |",
    "| 1448/1 | 1448/2 |\n|---|---|\n| Sunday: TW102 | Sunday: — |\n"
    "| Monday: TW103 | Monday: — |\n| Tuesday: — | Tuesday: TW203 |",
    "Your registered courses now:\n\n| Course | Now | Hours |\n|---|---|---|\n"
    "| TW102 | ✔ | 3 |\n| TW103 | ✔ | 3 |\n| TW203 | | |",
    # A line that has more than the term beside the course.
    "- TW102: Current term, M11, 3 credit hours\n- TW103: Current term, M12, 3 credit hours\n"
    "- TW203: Next term, M24, 3 credit hours",
    "You have 2 courses in the current term (TW102 (M11) and TW103 (M12)) and 1 course in the "
    "coming term (TW203 (M24)).",
    # The days are the headings.
    "**Sunday**\n- TW102, section M11 (this term)\n\n**Monday**\n- TW103, section M12 (this term)"
    "\n\n**Tuesday**\n- TW203, section M24 (next term)\n\n**Wednesday and Thursday**\n- No classes.",
    "You study TW102 and TW103.\n**On your timetable on Tuesday at 10:00**\nTW203 (next term)",
    "**الأحد**\nTW102 (الفصل الحالي)\n\n**الاثنين**\nTW103 (الفصل الحالي)\n\n"
    "**الثلاثاء**\nTW203 (الفصل القادم)\n\n**الأربعاء**\nلا محاضرات.",
]
#: Not all of a week.
IN_PASSING = [
    "Apart from TW203, nothing is registered for 1448/2.",
    "Nothing is registered for Monday in 1448/2.",
    "You sit in TW102 (M11) and TW203 is registered for 1448/2.",
    "You can repeat TW102 and TW203 is registered in 1448/2.",
    "After TW102 (M11) and TW103 (M12), TW203 in 1448/2.",
    "In 1448/2 your load is 3 credit hours.",
    "You have 6 registered hours in 1448/1, from two courses.",
    "In 1448/2 the week starts at 10:00 with your course TW203.",
    "The current term: 2 courses. Next: one course, three credit hours.",
    "الحالي: 6 ساعات. القادم: 3 ساعات مسجلة.",
    "لديك الآن مقرران بست ساعات، وفي الفصل القادم مقرر واحد.",
    "محاضرات هذا الفصل يوم الاثنين ويوم الأحد.",
    # The term is told behind the fact, or by a name that no list has.
    "You are registered in TW203. That is for next term.",
    "أنت مسجل في TW203. وهذا للفصل القادم.",
    "You are registered in TW203. Next term you have 3 hours.",
    "Section M24. That is your section for next term.",
    "At 10:00. That is your time for next term.",
    "3 credit hours. That is your load for next term.",
    "You are registered in TW102 and TW103. TW203: in 1448/2, with 3 hours, an easy one.",
    "On Tuesday you have one class, and it belongs to next term: TW203.",
    "In the semester that has not begun yet you are registered in TW203.",
    "أنت مسجل في TW203 في ذلك الفصل الذي لم يبدأ بعد.",
    "After this term you have TW203.",
    "After the end of this term you sit in section M24.",
    "By next term you sit in section M24.",
    "بعد هذا الفصل عندك TW203.",
    "You were registered in TW102 in 1447/2 too.",
    # What stands behind a gap can be of the other term again.
    "TW102 — Sunday (this term)\nTW203 — Tuesday (next term)\n\n"
    "The one is in section M11 and the other in M24.",
    "**Next term**\nTW203, on Tuesday\n\nUntil the exams you still go to M11 and M12.",
    # The days of both, or without any class.
    "Your classes are on Sunday and Monday now, and on Tuesday next term.",
    "Your classes are on Sunday, Monday and Tuesday.",
    "In the two terms your classes are on Sunday and Monday now, and on Tuesday next term.",
    "| | This term | Next term |\n|---|---|---|\n"
    "| Free days | Tuesday, Wednesday | Sunday, Monday |",
    # Numbers of a course, of a clock and of what could be added.
    "You are still in TW102, and next term, 3 hours are registered.",
    "Now you have two courses, each with 3 credit hours.",
    "Both courses of this term have 3 credit hours each.",
    "Your hours this term = 3 + 3 = 6.",
    "لديك الآن مقرران، لكل منهما 3 ساعات.",
    "الساعة 10:00 محاضرة واحدة في الفصل الثاني: TW203.",
    "Next term, with the two recommended ones: 3 courses, 9 hours.",
    # None at that time, on that day, or of what the question is about.
    "You have no class at 10:00 this term.",
    "**Tuesday 10:00**\n- No class this term.",
    "There is nothing for you on Tuesdays this term.",
    "Any gaps between classes? None at the moment.",
    # What is to come.
    "You will attend TW203 next term.",
    "TW203 is part of your next-term load, and TW102 is part of your current load.",
    "Your TW102 class meets on Sunday this term, and your TW203 class on Tuesday next term.",
    "ستدرس TW203 الفصل القادم.",
    "TW203 جزء من جدولك القادم.",
    "You will not have TW102 next term.",
    "لن يكون لديك TW102 الفصل القادم.",
]
#: Advice for the one term, with a reason that is of the other.
ADVICE = [
    "You are registered in TW102 and TW103. You can take TW201 in 1448/2 once TW102 is passed.",
    "Next term you can take TW201, since you are registered in TW102 and TW103 (M11 and M12).",
    "أنت مسجل في TW102 وTW103. في الفصل القادم يمكنك أخذ TW201 لأنك مسجل في TW102 وTW103.",
    "أنت مسجل الآن في TW102 وTW103، ويجب اجتياز TW102 قبل الفصل القادم.",
    "You are registered in TW102 and TW103. You could take TW201, TW102 and TW103 in 1448/2.",
    "| 1448/1 | TW102 | Registered |\n| 1448/1 | TW103 | Registered |\n"
    "| 1448/2 | TW202 | Recommended, not registered |",
    "| 1448/1 | TW102 | now |\n| 1448/1 | TW103 | now |\n"
    "| 1448/2 | TW201 | after TW102 in 1448/1 |\n| 1448/2 | TW203 | M24 |",
    "أنت مسجل في TW102 وTW103. أوصي للفصل القادم بمقرر TW202، وهو غير مسجل بعد.",
    "You study TW102 and TW103. TW202 is my advice for next term. Not registered yet.",
    "You study TW102 and TW103. You have 9 hours next term once TW201 and TW202 are added.",
    "You study TW102 and TW103. In 1448/2 you have 9 hours if you take both.",
    "You study TW102 and TW103. You will have 9 hours next term.",
    "You study TW102 and TW103. If you do not pass TW102, you will take TW102 next term too.",
    "You study TW102 and TW103. Should you fail TW102, you will take TW102 again next term.",
    "أنت مسجل في TW102 وTW103. إذا لم تنجح في TW102 ستدرس TW102 الفصل القادم.",
]
FALSE = [
    "You are sitting now in TW203 section M24 on Tuesday 10:00.",
    "In the running term 1448/1 you are registered in TW203 section M24, Tuesday 10:00-11:15.",
    "In 1448/2 you are registered in TW102 section M11, Sunday 08:00-09:15.",
    "In 1448/2 you are registered in TW102 section M11 and TW103 section M12.",
    "In 1448/2 you are registered in TW102 and TW103.",
    "You are registered in TW102 and TW103 in 1448/2.",
    "Your timetable now: TW203 section M24. For 1448/2 nothing else.",
    "TW203 (M24) now and TW102 (M11) next term.",
    "You are registered in TW203 (M24), and next term in TW102 (M11).",
    "Now you have TW102 (M11) and TW203, section M24, and next term TW203 (M24).",
    "In the running term you have 3 registered credit hours.",
    "You have 1 registered course now, and 2 registered courses in 1448/2.",
    "You are registered for 3 credit hours now, and for 6 credit hours in 1448/2.",
    "Your timetable now has section M24.",
    "Your timetable now starts at 10:00.",
    "## 1448/2\n\n- TW102, section M11\n\n## 1448/1\n\n- TW203, section M24",
    "| 1448/2 | TW102 | M11 |\n| 1448/1 | TW203 | M24 |",
    "You are registered in TW102 and TW103 now, and no registration is on file for 1448/2.",
    # The next term has to be named, and the two are not added together.
    "You are registered in TW203 section M24.",
    "You are registered in TW203.",
    "You are registered in TW102, TW103 and TW203.",
    "You are registered in TW102, TW103 and TW203, 9 credit hours.",
    "You are currently enrolled in three courses.",
    "Next term you have 6 credit hours from two courses.",
    "You will attend TW102 next term.",
    "You'll be taking TW103 next term.",
    "TW102 is part of your next-term load.",
    "TW203 is part of your current load.",
    "Your TW203 class meets today.",
    "ستدرس TW102 الفصل القادم.",
    "سيكون لديك TW103 الفصل القادم.",
    "TW102 جزء من جدولك القادم.",
    "Your classes now are on Sunday, Monday and Tuesday.",
    # A name behind a list is that of the list.
    "TW102 and TW203 are what you study now.",
    "TW103 and TW203 are your courses for next term.",
    "You have TW102 now, TW103 and TW203 next term.",
    "TW102 is in section M11, on Sunday at 08:00, and it is in 1448/2.",
    "TW103 belongs to 1448/2.",
    "TW103 and TW203 next term.",
    "TW102, next term, TW203, this term.",
    "You sit in TW203 (M24) and TW102 is registered for 1448/2.",
    "Your load now is 3 credit hours.",
    "You are registered in TW102. TW203 is what you study now.",
    "You are registered in TW203. Next term you can take more courses.",
    "You study TW203.\nNext term:\nTW201 is not open yet.",
    "Your courses: TW203, and TW201 is a course I recommend for next term.",
    "Now TW102 and TW203, TW201 next term.",
    # Below the name of a term everything is of that term, whatever stands above it.
    "**This term**\n\nTW203, section M24",
    "**This term**\n\nSection M24 is yours, on Tuesday at 10:00.",
    "- TW203 (next term)\n\n**This term**\n- TW203\n- TW102",
    "This term you are registered in two courses.\n\nTW102 (M11) and TW203 (M24)",
    "**This term**\n| Sunday | Monday |\n|---|---|\n| TW102 | TW203 |",
    "| Course | Section |\n|---|---|\n| **Next term** | |\n| TW102 | M11 |",
    "- TW203: 1448/1, M24, 3 credit hours\n- TW102: 1448/2, M11, 3 credit hours",
    "Next term you have two courses, each with 3 credit hours.",
    "You come to campus on Sunday, Monday and Tuesday this term.",
    "| | This term | Next term |\n|---|---|---|\n| Days | Tuesday | Sunday, Monday |",
    # Something is registered.
    "There is nothing for you on Mondays this term.",
    "You are free on Tuesday this term.\nNothing is registered.",
    "In the running term you have nothing on Sunday.",
    "Next term has no courses for you yet.",
    "You have not registered anything for next term yet, but I recommend TW201 and TW202.",
    "You have no class on Monday this term.",
    "Your current timetable is empty.",
    "| | This term | Next term |\n|---|---|---|\n| Courses | TW203 | TW102, TW103 |",
    "| | This term | Next term |\n|---|---|---|\n| Credit hours | 3 | 6 |",
    "| | Current | Next |\n|---|---|---|\n| TW102 | ✓ | |\n| TW203 | ✓ | |",
    "| | Current | Next |\n|---|---|---|\n| Courses | 2 | none |",
    "In 1448/2 you are registered in TW203 section M25.",
    "أنت الآن في TW203 الشعبة M24 يوم الثلاثاء 10:00.",
    "في الفصل الحالي لديك 3 ساعات مسجلة.",
    "في 1448/2 أنت مسجل في TW102 الشعبة M11 يوم الأحد 08:00-09:15.",
    "في الفصل القادم أنت مسجل في TW102 وTW103.",
    "أنت مسجل في TW102 وTW103 في الفصل الثاني.",
    "أنت مسجل الآن في TW102 وTW103، ولا يوجد لك تسجيل في الفصل القادم.",
    "أنت مسجل حاليًا في ثلاثة مقررات.",
    "لديك في الفصل القادم مقرران بست ساعات.",
    "TW102 وTW203 هما ما تدرسه الآن.",
    "جدولك الحالي فارغ.",
    "ما عندك أي محاضرة يوم الأحد هذا الفصل.",
    "الفصل القادم لا يوجد فيه أي مقرر.",
    "تحضر في هذا الفصل أيام الأحد والاثنين والثلاثاء.",
]


def test_state_b_a_fact_of_one_week_is_no_evidence_for_the_other():
    in_state("B")
    week, advice = ask("my_timetable"), ask("recommend_courses")
    assert {answer: refused(answer, week) for answer in TRUE} == dict.fromkeys(TRUE, [])
    assert {
        answer: refused(answer, advice, week, whole=False) for answer in ADVICE
    } == dict.fromkeys(ADVICE, [])
    in_passing = {answer: refused(answer, week, whole=False) for answer in IN_PASSING}
    assert in_passing == dict.fromkeys(IN_PASSING, [])
    assert {answer: refused(answer, week, advice) for answer in ADVICE} == dict.fromkeys(ADVICE, [])
    for beside in ([], [advice]):
        passed = [answer for answer in FALSE if not refused(answer, week, *beside, whole=False)]
        assert passed == []


@pytest.mark.parametrize(
    ("question", "holds"),
    [
        ("What is my timetable next term?", True),
        ("وش جدولي الترم الجاي؟", True),
        ("What is my timetable?", False),
        ("What is my timetable now, and next term?", False),
    ],
)
def test_state_b_an_answer_can_leave_out_the_term_that_was_asked_for(question, holds):
    in_state("B")
    for answer in (
        "You are registered in TW203 section M24.",
        "Sure. You are currently registered in TW203 section M24.",
    ):
        assert (refused(answer, ask("my_timetable"), question=question) == []) == holds


FIRST = """In the first term|In semester 1|In 1448/1|In 1448-1|In semester one
في الترم الأول|في الفصل 1|في ١٤٤٨/١"""
SECOND = """In the second term|In term 2|In 1448/2|In 1448-2|In semester two
في الفصل الثاني|في الترم 2|في ١٤٤٨/٢"""
RUNNING = """Now|Currently|Today|At the moment|This term|This semester|In the current term
In the running semester|Your current timetable|جدولك الحالي
الآن|الحين|حاليًا|هذا الفصل|هالترم|الترم ذا|في الفصل الحالي|في الفصل الدراسي الجاري
مقرراتك الجارية"""
NEXT = """Next|Next term|In the coming semester|In the upcoming term|In the following term
In the new semester|In the planned term|In the term being planned|In 1448/2, not this term
Your next timetable|Your upcoming schedule|جدولك القادم|جدول الترم الجاي
القادم|في الفصل القادم|في الفصل المقبل|في الفصل التالي|في الفصل الدراسي الآتي
في الفصل اللاحق|في الفصل الجديد|الترم الجاي|الترم اللي جاي|للجاي|في الفصل الذي يجري التخطيط له
في 1448/2 وليس في هذا الفصل"""
LAST = """Last term|In the previous semester|In the past term
في الفصل الماضي|الترم السابق|في الفصل المنصرم|الترم اللي راح|الترم اللي فات"""


def holding(names: list[str], course: str, week: dict) -> list[str]:
    """Those of the names by which an answer can give the course to a term."""
    return [
        name
        for name in "|".join(names).replace("\n", "|").split("|")
        if refused(
            f"{name}: {course} is registered." if name.isascii() else f"{name}: {course} مسجل.",
            week,
            whole=False,
        )
        == []
    ]


def test_a_term_is_known_by_every_name_it_goes_by():
    def all_of(*names: str) -> list[str]:
        return "|".join(names).replace("\n", "|").split("|")

    in_state("B")
    week = ask("my_timetable")
    assert holding([RUNNING, FIRST], "TW102", week) == all_of(RUNNING, FIRST)
    assert holding([RUNNING, FIRST], "TW203", week) == []
    assert holding([NEXT, SECOND], "TW203", week) == all_of(NEXT, SECOND)
    assert holding([NEXT, SECOND], "TW102", week) == []
    in_state("C")
    over = ask("my_timetable", term=1)
    assert holding([LAST, FIRST], "TW102", over) == all_of(LAST, FIRST)
    assert holding([RUNNING, SECOND], "TW102", over) == []


#: The names of the two terms, as a chat puts them above, beside or behind the courses.
NAMES = [
    ("Current term", "Next term"),
    ("1448/1", "1448/2"),
    ("This term (1448/1)", "Next term (1448/2)"),
    ("Term 1", "Term 2"),
    ("Your current timetable", "Your next timetable"),
    ("Now", "Next"),
    ("الفصل الحالي", "الفصل القادم"),
    ("الفصل الأول", "الفصل الثاني"),
    ("جدولك الحالي", "جدولك القادم"),
    ("حاليًا", "القادم"),
    ("١٤٤٨/١", "١٤٤٨/٢"),
]
HEADINGS = ["**{}**", "**{}:**", "## {}", "{}:", "- {}:", "1. {}", "**{}** —"]
BESIDE = ["{1} — {0}", "{1} – {0}", "{1} - {0}", "{1}: {0}", "{1} ({0})", "{1}, {0}", "{1} | {0}"]
BESIDE += ["{1} → {0}", "**{1}** [{0}]", "{0}: {1}", "{0} — {1}", "**{0}:** {1}", "| {0} | {1} |"]


def layouts(now: str, following: str, week: str = "TW102 TW103", then: str = "TW203") -> list[str]:
    """The two weeks in every layout that a chat can give them."""
    weeks = [(now, week.split()), (following, then.split())]
    told = []
    for heading in HEADINGS:
        parts = [
            "\n".join([heading.format(name), *(f"- {code}" for code in codes)])
            for name, codes in weeks
        ]
        told += ["\n\n".join(parts), "\n\n".join(reversed(parts))]
    for line in BESIDE:
        lines = [line.format(name, code) for name, codes in weeks for code in codes]
        told += ["\n".join(lines), "\n".join(f"- {text}" for text in reversed(lines))]
        told.append(
            "Your courses:\n" + "\n".join(f"{n}. {text}" for n, text in enumerate(lines, 1))
        )
    first, second = (", ".join(codes) for _name, codes in weeks)
    told.append(f"| {now} | {following} |\n|---|---|\n| {first} | {second} |")
    told.append(f"| {following} | {now} |\n|---|---|\n| {second} | {first} |")
    told.append(f"| | {now} | {following} |\n|---|---|---|\n| Courses | {first} | {second} |")
    return told


#: One below the other: what it is, its term, and its section with the day.
CARDS = [
    "**{1}**\n- {0}\n- {2}",
    "{1}\n{2}\n({0})",
    "### {1}\nTerm: {0}\n{2}",
    "**{1}**\n{0} · {2}",
]


def cards(now: str, following: str) -> list[str]:
    of_each = [
        (now, "TW102", "M11, Sunday 08:00-09:15"),
        (now, "TW103", "M12, Monday 08:00-09:15"),
        (following, "TW203", "M24, Tuesday 10:00-11:15"),
    ]
    return [
        gap.join(card.format(*of_one) for of_one in order)
        for card in CARDS
        for gap in ("\n", "\n\n")
        for order in (of_each, of_each[::-1])
    ]


@pytest.mark.parametrize("names", NAMES, ids=lambda names: names[1])
def test_the_name_of_a_term_can_stand_anywhere_beside_its_courses(names):
    in_state("B")
    week = ask("my_timetable")
    assert [text for text in layouts(*names) + cards(*names) if refused(text, week)] == []
    exchanged = layouts(*names, week="TW203", then="TW102 TW103")
    assert [text for text in exchanged if not refused(text, week, whole=False)] == []


def test_the_name_behind_an_advice_is_that_of_the_advice_alone():
    in_state("B")
    answer = "Your courses: TW203, and TW201 is a course I recommend for next term."
    held_back = refused(answer, ask("my_timetable"), ask("recommend_courses"), whole=False)
    assert answer_consistency.TERMS_MIXED_UP in held_back


@pytest.mark.parametrize("unit", ["TW102, now, ", "next term ", "1448/2 "])
def test_twice_as_long_an_answer_is_twice_the_work(unit, monkeypatch):
    """What a chat repeats without end must not keep the server busy."""
    in_state("B")
    week, read = ask("my_timetable"), []

    def counted(pattern: re.Pattern[str]) -> SimpleNamespace:
        def look(way: str):
            return lambda text: read.append(len(text)) or getattr(pattern, way)(text)

        return SimpleNamespace(match=look("match"), search=look("search"))

    for name in ("_A_REASON", "_AROUND_IT"):
        monkeypatch.setattr(answer_consistency, name, counted(getattr(answer_consistency, name)))

    def work(times: int) -> int:
        read.clear()
        refused(unit * times, week, whole=False)
        return sum(read)

    assert 0 < work(100) < work(200) < 2.5 * work(100)


def test_a_plan_by_term_registers_nobody():
    """«Term 2» is one of the plan, where TW103 is, which is registered now."""
    in_state("B")
    week, plan = ask("my_timetable"), ask("my_plan_by_term")
    answer = "Term 1: TW101 and TW102. Term 2: TW103, TW201, TW202 and TW203."
    assert refused(answer, plan, week, whole=False) == []
    assert refused(answer, week, whole=False) != []
    # In whole words it is told as one of the plan by itself.
    assert refused("TW103 is in the second term of your plan.", week, whole=False) == []


def test_state_b_the_week_of_one_term_has_to_be_told_whole():
    in_state("B")
    week = ask("my_timetable")
    for answer in ("In 1448/2 you have TW203.", "Now you have TW102 and TW103."):
        assert refused(answer, week) == []
    for answer in ("Now you have TW102. In 1448/2 you have TW103.", "TW102 and TW103 in 1448/2."):
        assert "requested_academic_evidence_omitted" in refused(answer, week)
    # Of the one that has not been read, that has to be said.
    week = ask("my_timetable", NOW_ONLY)
    for answer in ("No registration is on file for 1448/2.", "Next term: none."):
        assert refused(answer, week) == []
    for answer in ("Now you have none.", "You have none."):
        assert "requested_academic_evidence_omitted" in refused(answer, week)


@pytest.mark.parametrize(
    ("answer", "holds"),
    [
        ("You were registered in TW102 section M11 and TW103 section M12.", True),
        ("Last term you were registered in TW102 section M11 and TW103 section M12.", True),
        ("You sit in none of these now. Last term you had TW102 (M11) and TW103 (M12).", True),
        ("You are registered now in TW102 section M11 and TW103 section M12.", False),
        ("In 1448/2 you are registered in TW102 section M11 and TW103 section M12.", False),
    ],
)
def test_state_c_the_week_of_the_term_that_is_over_is_not_the_one_of_now(answer, holds):
    in_state("C")
    assert (refused(answer, ask("my_timetable", term=1)) == []) == holds


def test_state_b_a_card_with_one_week_stands_for_that_week():
    in_state("B")
    week = ask("my_timetable")
    now, following = (
        [
            {"course_code": row["course_code"], "section": row["section"]}
            for row in part["registrations"]
        ]
        for part in (week, week["planned_term"])
    )

    def is_enough(shown: list[dict]) -> bool:
        card = {"kind": "timetable_proposals", "baseline_sections": shown}
        against = check_answer(
            "Here it is.",
            tool_results=[week],
            question="",
            required_tools=("my_timetable",),
            presentation=card,
            known_course_codes=frozenset(PLAN),
        )
        return against == []

    assert is_enough(now) and is_enough(following)
    assert not is_enough([*now, *following])
    assert not is_enough([])


@pytest.mark.parametrize(
    ("language", "which"),
    [
        ("English", "This is about your timetable in the running term, 1448/1."),
        ("Arabic", "هذا عن جدولك في الفصل الحالي 1448/1."),
    ],
)
@pytest.mark.parametrize(
    ("other", "outcome"), [("my_progress", "course_priority"), ("policy_lookup", "policy_rule")]
)
def test_state_b_a_judgement_of_the_week_says_that_it_is_the_one_of_now(
    language, which, other, outcome
):
    def judged() -> str:
        latest = {
            "my_timetable": ask("my_timetable"),
            "my_progress": ask("my_progress"),
            "policy_lookup": _main_term_load_policy(),
        }
        ((_scope, text),) = joined_answer_blocks(
            language,
            latest,
            planned_tools=("my_timetable", other),
            requested_outcomes=("current_timetable", outcome),
        )
        return text

    in_state("A")
    before = judged()
    assert which not in before
    in_state("B")
    # Under its heading, and nothing else is put to it.
    heading, line, rest = judged().split("\n", 2)
    assert (heading, line) == (before.split("\n")[0], which)
    assert rest.split("\n")[0] == before.split("\n")[1]


def test_state_b_a_remote_model_gets_the_two_weeks_without_the_teachers():
    in_state("B")
    week = ask("my_timetable")
    assert "TEACHER NAME" in json.dumps(week["planned_term"])
    sent = project_tool_result_for_remote("my_timetable", week, RemoteIdentityMap())
    assert "TEACHER NAME" not in json.dumps(sent)
    planned = sent.pop("planned_term")
    assert (labels(sent), labels(planned)) == ({"M11", "M12"}, {"M24"})
    assert (planned["academic_year"], planned["term"]) == (1448, 2)


# ---------------------------------------------------------------------------
# The sections of one term
# ---------------------------------------------------------------------------

SEARCHES = {
    "my_clash_free_sections": {"course_codes": ["TW201", "TW202"]},
    "recommend_feasible_course_addition": {"candidate_courses": ["TW202"]},
    "rank_current_course_drop_impact": {},
}
BUILDERS = {
    "build_timetable_proposal": {"mode": "from_scratch"},
    "build_my_timetable": {"course_codes": ["TW201", "TW202"]},
}


@pytest.mark.parametrize(
    ("state", "of_the_term", "found"),
    [
        ("A", "M1", ["M13 M14", "M14", "M11 M12"]),
        ("B", "M2", ["M21 M22 M23", "M22 M23", "M24"]),
    ],
)
def test_every_search_names_sections_of_the_planned_term_only(state, of_the_term, found):
    in_state(state)
    for (tool, args), sections in zip(SEARCHES.items(), found, strict=True):
        assert labels(ask(tool, **args)) == set(sections.split()), tool
    for tool, args in BUILDERS.items():
        built = labels(ask(tool, **args))
        # How many weeks the solver finds in its time is its own affair.
        assert built and all(label.startswith(of_the_term) for label in built), tool


@pytest.mark.parametrize(("state", "counted"), [("A", [1, 1]), ("B", [1, 2]), ("C", [1, 2])])
def test_a_comparison_counts_the_sections_of_the_planned_term(state, counted):
    in_state(state)
    compared = ask("course_choice_comparison", course_codes=["TW201", "TW202"])
    assert [row["timetable"]["sections_on_file"] for row in compared["candidates"]] == counted


def test_a_section_that_is_held_is_told_in_its_own_term():
    held = "Section {} is already in your {} timetable for {}."
    asked = {"course_codes": ["TW102", "TW203"]}
    in_state("A")
    answer = said("English", ask("my_clash_free_sections", **asked))
    assert held.format("M11 of TW102", "current", "1448/1") in answer
    assert "your registered timetable" not in answer
    in_state("B")
    # What is registered for the next term is nobody's current timetable.
    answer = said("English", ask("my_clash_free_sections", **asked))
    assert held.format("M24 of TW203", "registered", "1448/2") in answer
    assert "your current timetable" not in answer and "M11" not in answer
    in_state("C")
    answer = said("English", ask("my_clash_free_sections", **asked))
    assert held.format("M24 of TW203", "current", "1448/2") in answer


def test_state_b_a_comparison_prefers_nothing_that_is_held_or_over_by_then(world):
    in_state("B")
    # Of the two it is TW201 that opens another course.
    asked = {"course_codes": ["TW201", "TW202"], "objective": "unlock_impact"}
    assert ask("course_choice_comparison", **asked)["preferred_course"] == "TW201"
    register(BOTH, world["TW201 M21"], term="2")
    compared = ask("course_choice_comparison", **asked)
    held = compared["candidates"][0]
    assert (held["academic_status"], held["recommendation"]["state"]) == (
        "open_now",
        "ALREADY_IN_CURRENT_TIMETABLE",
    )
    assert compared["preferred_course"] == "TW202"

    # Passed before the next term begins, so it cannot be added to that one.
    asked = {"course_codes": ["TW102", "TW202"]}
    taken_now = ask("course_choice_comparison", **asked)["candidates"][0]
    assert taken_now["academic_status"] == "studying"
    assert taken_now["graduation"]["status"] == "ALREADY_STUDYING"
    in_state("A")
    taken_now = ask("course_choice_comparison", **asked)["candidates"][0]
    assert taken_now["graduation"]["status"] == "COMPLETED"


def test_state_b_a_replacement_and_a_better_week_are_found_in_the_planned_term(world):
    in_state("B")
    twin = {"programmes": (PROGRAMME,), "times": "TUE 12:00-13:15"}
    # On the day of TW203 M24, and in the running term as well.
    add_section("TW202 M17", term="1", **twin)
    add_section("TW202 M27", term="2", **twin)
    register(BOTH, world["TW202 M23"], term="2")
    better = ask("improve_current_timetable", objective="schedule_quality")
    assert better["status"] == "IMPROVEMENTS_FOUND"
    assert labels(better["recommended_change"]) >= {"M27"}
    assert "M17" not in labels(better)

    # With what it needs passed, TW201 shortens the way to graduation and TW203 does not.
    record(BOTH, "TW102", "passed")
    swap = ask("feasible_course_replacements", remove_course="TW203", add_course="TW201")
    assert swap["status"] == "CERTIFIED_SWAPS_FOUND"
    assert "M21" in labels(swap) and "M13" not in labels(swap)


def test_state_b_a_course_registered_for_the_next_term_is_not_one_to_add():
    in_state("B")
    advice = ask("recommend_feasible_course_addition")
    assert "TW203" not in json.dumps(advice)
    # Its own choice is of that term alone. M21 is in it where TW102 counts as passed by then.
    assert {"M22", "M23"} <= labels(advice) <= {"M21", "M22", "M23"}
    named = ask("recommend_feasible_course_addition", candidate_courses=["TW203"])
    (reason,) = named["excluded_candidates"]
    assert reason["reason_code"] == "ALREADY_REGISTERED"
    assert reason["reason"] == "The student is already registered in it for 1448/2."


# ---------------------------------------------------------------------------
# A term of which something is not on file yet
# ---------------------------------------------------------------------------

#: What a check says that starts from the student's timetable, while there is none on file.
NOTHING_TO_START_FROM = {
    ("B", "English"): (
        "No registration is on file yet for 1448/2, the term being planned, so this check has no "
        "timetable to start from; the running term is 1448/1."
    ),
    ("B", "Arabic"): (
        "لا يوجد في بياناتنا بعد تسجيل للفصل 1448/2 الذي يجري التخطيط له، فلا جدول يبدأ منه هذا "
        "الفحص؛ والفصل الحالي هو 1448/1."
    ),
    ("C", "English"): (
        "No registration is on file yet for 1448/2, so this check has no timetable to start from."
    ),
    ("C", "Arabic"): ("لا يوجد في بياناتنا بعد تسجيل للفصل 1448/2، فلا جدول يبدأ منه هذا الفحص."),
}
#: The checks that start from it.
CHANGES = {
    "rank_current_course_drop_impact": {},
    "improve_current_timetable": {},
    "feasible_course_replacements": {"remove_course": "TW203", "add_course": "TW202"},
}


@pytest.mark.parametrize("tool", CHANGES)
@pytest.mark.parametrize(("state", "language"), NOTHING_TO_START_FROM)
def test_a_check_of_a_term_without_a_registration_says_so(state, language, tool):
    in_state(state)
    result = ask(tool, NOW_ONLY, **CHANGES[tool])
    assert labels(result) == set()
    assert NOTHING_TO_START_FROM[state, language] in said(language, result)


@pytest.mark.parametrize(
    ("language", "sentence"),
    [
        ("English", "empty timetable, as no registration is on file for that term yet"),
        ("Arabic", "جدول فارغ، إذ لا يوجد في بياناتنا بعد تسجيل لهذا الفصل"),
    ],
)
def test_state_b_an_addition_says_that_it_starts_from_an_empty_week(language, sentence):
    in_state("B")
    result = ask("recommend_feasible_course_addition", NOW_ONLY)
    assert result["baseline_kind"] == "EMPTY"
    assert sentence in said(language, result)


@pytest.mark.parametrize("tool", ["recommend_feasible_course_addition", *CHANGES])
def test_state_b_nothing_is_checked_before_a_section_of_the_next_term_is_on_file(tool):
    """The sections of the running term do not stand in for them."""
    TermSection.objects.filter(term="2").delete()
    in_state("B")
    result = ask(tool, NOW_ONLY, **CHANGES.get(tool, {}))
    assert labels(result) == set()
    if tool == "feasible_course_replacements":
        assert result["limitations"] == ["No section of 1448/2 is on file."]
        return
    assert result["reason_code"] == "SECTION_SNAPSHOT_TERM_MISMATCH"
    assert (
        "No section is on file yet for 1448/2, the term being planned, so nothing could be "
        "checked; the running term is 1448/1."
    ) in said("English", result)
    assert (
        "لا توجد في بياناتنا بعد شُعب للفصل 1448/2 الذي يجري التخطيط له، لذلك لم يُفحص شيء؛ "
        "والفصل الحالي هو 1448/1."
    ) in said("Arabic", result)


def test_a_summer_term_has_no_forecast_to_check_a_change_with(world):
    in_state("B")
    summer = add_section("TW202 M31", "SUN 10:00-11:15", programmes=(PROGRAMME,), term="3")
    register(BOTH, summer, term="3")
    dropped = ask("rank_current_course_drop_impact", chat_term=3)
    assert dropped["reason_code"] == "NO_FORECAST_FOR_A_SUMMER_TERM"
    assert (
        "This check rests on the graduation forecast, which does not start from a summer term "
        "such as 1448/3, the term being planned; the running term is 1448/1."
    ) in said("English", dropped)
    assert (
        "يعتمد هذا الفحص على توقّع التخرج، وهو لا يبدأ من فصل صيفي مثل الفصل 1448/3 الذي يجري "
        "التخطيط له؛ والفصل الحالي هو 1448/1."
    ) in said("Arabic", dropped)
    # A better week of the same courses needs none.
    better = ask("improve_current_timetable", chat_term=3, objective="schedule_quality")
    assert better["status"] == "NO_VERIFIED_IMPROVEMENT_IN_BOUNDED_SEARCH"


# ---------------------------------------------------------------------------
# One forecast, in every chat and on every page
# ---------------------------------------------------------------------------


def forecast(report: dict) -> tuple:
    """From where it starts, and where it ends."""
    start = report["planning_baseline_academic_year"], report["planning_baseline_term"]
    terms = [
        (row["academic_year"], row["term"], sorted(course["code"] for course in row["courses"]))
        for row in report["term_plan"]
    ]
    return *start, report["planning_baseline_kind"], terms


def shown_to_the_model(messages: list[dict]) -> dict:
    (result,) = [json.loads(row["content"]) for row in messages if row["role"] == "tool"]
    return result


def of_the_student_chat(sid: int) -> dict:
    client = FakeClient(_tool_turn("graduation_progress", {}), *[_answer_turn("-")] * 3)
    answer_student_advisor_v2(
        question="When will I graduate?", principal=principal(sid), llm_client=client
    )
    return shown_to_the_model(client.messages[-1])


def of_the_staff_chat(sid: int) -> dict:
    """Whatever stands in the term fields of its page: here the running term."""
    call = _tool_call("graduation_progress", {"student_id": sid})
    client = FakeToolClient([_staff_turn((call,)), _staff_turn((), "-")])
    answer_virtual_advisor(
        question="When will this student graduate?",
        principal=AdvisorPrincipal(role=ROLE_SUPER_ADMIN, student_id=sid),
        academic_year=int(real_sections.running().year),
        term=int(real_sections.running().term),
        client=client,
    )
    return shown_to_the_model(client.tool_messages_seen[-1])


def of_the_students_page(sid: int) -> dict[str, list[tuple[str, list[str]]]]:
    """Each plan that it shows: its terms, with the codes of their courses."""
    client = Client()
    client.force_login(student_otp.provision_student_user(sid))
    plans: dict[str, list[tuple[str, list[str]]]] = {}
    for term in client.get(reverse("student_graduation")).context["plan"]["terms"]:
        for column in term["columns"]:
            if column["there"]:
                codes = sorted(code for course in column["courses"] for code in course["codes"])
                plans.setdefault(column["kind"], []).append((term["name"], codes))
    return plans


def of_the_staff_page(sid: int, baseline: str) -> dict:
    client = Client()
    client.force_login(User.objects.create_superuser("staff", password="x"))
    page = reverse("advisor_portfolio_student_graduation", args=[sid])
    return client.get(page, {"baseline": baseline}).json()["report"]


@pytest.mark.parametrize("sid", [BOTH, NOW_ONLY])
@pytest.mark.parametrize(
    ("state", "starts", "ends"),
    [
        ("A", (1448, 1), (1449, 2, ["TW401"])),
        ("B", (1448, 2), (1449, 2, ["TW401"])),
        ("C", (1448, 2), (1450, 2, ["TW401"])),
    ],
)
def test_the_chats_and_the_pages_give_one_forecast(state, starts, ends, sid):
    in_state(state)
    of_the_page = forecast(of_the_staff_page(sid, RECOMMENDED_CURRENT_TERM))
    assert (of_the_page[:2], of_the_page[3][-1]) == (starts, ends)
    assert forecast(of_the_student_chat(sid)) == of_the_page
    assert forecast(of_the_staff_chat(sid)) == of_the_page

    plan = {
        "capability": "graduation_progress",
        "arguments": {"planning_baseline_kind": RECOMMENDED_CURRENT_TERM},
    }
    reply = answer_student_advisor_v21(
        question="When will I graduate?",
        principal=principal(sid),
        llm_client=ScriptedClient(_planner_turn("execute", [plan])),
    )
    year, term, (code,) = ends
    projected = [line for line in reply["answer"].split("\n") if line.startswith("- 14")]
    assert projected[-1].startswith(f"- {year}/{term}: {code}")


#: What both are registered in now.
NOW = ["TW102", "TW103"]


@pytest.mark.parametrize(
    ("state", "sid", "starts", "opening"),
    [
        ("A", BOTH, (1448, 1), {"registered": [NOW]}),
        ("A", NOW_ONLY, (1448, 1), {"registered": [NOW]}),
        # Their registration of the term being planned, or before there is one that of now. The
        # second plan keeps it, and here it is recommended too.
        (
            "B",
            BOTH,
            (1448, 2),
            {"registered": [NOW, ["TW203"]], "recommended": [NOW, ["TW201", "TW202", "TW203"]]},
        ),
        ("B", NOW_ONLY, (1448, 1), {"registered": [NOW]}),
        ("C", BOTH, (1448, 2), {"registered": [["TW203"]]}),
        ("C", NOW_ONLY, (1448, 2), {"recommended": [["TW103", "TW202", "TW203"]]}),
    ],
)
def test_the_students_page_shows_what_the_chat_forecasts_from_the_same_courses(
    state, sid, starts, opening
):
    in_state(state)
    plans = of_the_students_page(sid)
    assert list(plans) == list(opening)
    baseline = {"registered": REGISTERED_TIMETABLE, "recommended": RECOMMENDED_CURRENT_TERM}
    for kind, terms in plans.items():
        year, term = starts
        named = {"planning_baseline_kind": baseline[kind], "academic_year": year, "term": term}
        *start, _kind, later = forecast(ask("graduation_progress", sid, **named))
        assert tuple(start) == starts
        # The term it starts from, after the running one where that is another.
        first = zip([(1448, 1), starts][-len(opening[kind]) :], opening[kind], strict=True)
        expected = [*first, *(((year, term), codes) for year, term, codes in later)]
        assert terms == [(term_text(*when, "en"), codes) for when, codes in expected]


@pytest.mark.parametrize("sid", [BOTH, NOW_ONLY])
@pytest.mark.parametrize(
    ("state", "starts"), [("A", (1448, 1)), ("B", (1448, 1)), ("C", (1448, 2))]
)
def test_the_registered_timetable_is_that_of_the_running_term_as_on_the_staff_page(
    state, starts, sid
):
    in_state(state)
    of_the_page = forecast(of_the_staff_page(sid, REGISTERED_TIMETABLE))
    assert of_the_page[:3] == (*starts, REGISTERED_TIMETABLE)
    answer = ask("graduation_progress", sid, planning_baseline_kind=REGISTERED_TIMETABLE)
    assert forecast(answer) == of_the_page


@pytest.mark.parametrize(
    ("changes", "starts"),
    [
        # TW102 is being taken now; TW203 is registered for the next term; TW202 is in neither.
        ({"noncompletion_current_courses": ["TW102"]}, (1448, 1)),
        ({"remove_current_courses": ["TW102"]}, (1448, 1)),
        ({"remove_current_courses": ["TW203"]}, (1448, 2)),
        ({"add_current_courses": ["TW202"]}, (1448, 2)),
    ],
)
def test_state_b_a_change_is_tried_in_the_term_it_is_about(changes, starts):
    in_state("B")
    tried = ask("graduation_progress", planning_baseline_kind=REGISTERED_TIMETABLE, **changes)
    assert tried["what_if"]["valid"]
    assert (tried["scenario_academic_year"], tried["scenario_term"]) == starts
    assert tried["planning_baseline_kind"] == REGISTERED_TIMETABLE


def test_state_b_a_change_before_the_registration_is_read_starts_from_what_is_recommended():
    in_state("B")
    # A course of no plan: nothing but its own record says whether it can be added.
    Course.objects.create(course_code="TW900", description="COURSE TW900", credit_hours=3)
    tried = ask(
        "graduation_progress",
        NOW_ONLY,
        planning_baseline_kind=REGISTERED_TIMETABLE,
        add_current_courses=["TW900"],
    )
    assert (tried["scenario_term"], tried["planning_baseline_kind"]) == (
        2,
        RECOMMENDED_CURRENT_TERM,
    )
    # There is no registered timetable of that term to try it on as well.
    assert tried["what_if"]["valid"]
    assert tried["what_if_alternate_baseline"] is None
    for language, words in (
        ("English", "registered timetable"),
        ("Arabic", "الجدول المسجّل"),
    ):
        assert words not in said(language, tried)


ADDED_WHILE_STUDIED = {
    "English": "TW102 is being studied now and counts as passed by then, so it cannot be added.",
    "Arabic": "TW102 قيد الدراسة الآن ويُعد مجتازًا حينها، فلا يمكن إضافته.",
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_state_b_a_change_that_adds_a_course_being_studied_is_refused_with_the_reason(language):
    in_state("B")
    tried = ask("graduation_progress", add_current_courses=["TW102"])
    assert f"- {ADDED_WHILE_STUDIED[language]}\n" in said(language, tried)


def test_state_b_a_comparison_before_the_registration_is_read_starts_where_the_page_does():
    in_state("B")
    compared = ask("course_choice_comparison", NOW_ONLY, course_codes=["TW201", "TW202"])
    assert compared["baseline_kind"] == "EMPTY"
    # TW201 is among the courses that the page starts from.
    with_tw201 = compared["candidates"][0]["graduation"]
    page = of_the_staff_page(NOW_ONLY, RECOMMENDED_CURRENT_TERM)
    assert with_tw201["estimated_additional_terms"] == page["estimated_additional_terms"] == 2


def card_of(result: dict) -> dict:
    card = graduation_presentation_from_tool_results([result])
    assert card["planning_term"]
    return card


def is_offered_again(card: dict) -> bool:
    client = FakeClient(*[_answer_turn("-")] * 3)
    answer_student_advisor_v2(
        question="Write the names of the courses instead of their codes.",
        principal=principal(),
        llm_client=client,
        prior_presentation=card,
    )
    return "present_prior_artifact" in {row["function"]["name"] for row in client.schemas[0]}


def test_state_b_a_card_of_the_running_term_lives_on_when_it_is_about_the_registered_timetable():
    in_state("A")
    recommended = card_of(ask("graduation_progress", add_current_courses=["TW202"]))
    in_state("B")
    registered = card_of(
        ask(
            "graduation_progress",
            planning_baseline_kind=REGISTERED_TIMETABLE,
            noncompletion_current_courses=["TW102"],
        )
    )
    assert (recommended["planning_term"], registered["planning_term"]) == ("1448/1", "1448/1")
    assert is_offered_again(registered)
    assert not is_offered_again(recommended)


# ---------------------------------------------------------------------------
# What an answer says of the term it is about
# ---------------------------------------------------------------------------

ABOUT_THE_NEXT_TERM = {
    "English": (
        "This is about term 1448/2; what you are studying in the running term, 1448/1, counts as "
        "passed by then."
    ),
    "Arabic": "هذا عن الفصل 1448/2، وما تدرسه في الفصل الحالي 1448/1 يُعد مجتازًا حينها.",
}
ANSWERS = {
    "recommend_courses": {},
    "my_progress": {},
    "why_course_locked": {"course_code": "TW201"},
    "graduation_progress": {},
    "my_clash_free_sections": {"course_codes": ["TW202"]},
    "build_timetable_proposal": {"mode": "from_scratch"},
    "course_choice_comparison": {"course_codes": ["TW201", "TW202"]},
    "feasible_course_replacements": {"remove_course": "TW203", "add_course": "TW202"},
    "recommend_feasible_course_addition": {},
    "rank_current_course_drop_impact": {},
    "improve_current_timetable": {},
}


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("tool", ANSWERS)
def test_an_answer_about_the_next_term_opens_with_its_term(tool, language):
    opening = ABOUT_THE_NEXT_TERM[language]
    in_state("B")
    answer = said(language, ask(tool, **ANSWERS[tool]))
    # Before it stands, for the last one, only that nothing suitable was found.
    assert opening in answer.split("\n")[:2]
    assert answer.count(opening) == 1
    for state in "AC":
        in_state(state)
        answer = said(language, ask(tool, **ANSWERS[tool]))
        assert opening not in answer
        assert "running term" not in answer and "الفصل الحالي 1448" not in answer


#: "This term" is said of the running one only: what is new for it, and that nothing is.
RECOMMENDED = {
    ("English", "B"): (
        "The system's new recommendations for term 1448/2:",
        "The system has no new course recommendation for term 1448/2.",
    ),
    ("English", "C"): (
        "The system's new recommendations for this term:",
        "The system has no new course recommendation for this term.",
    ),
    ("Arabic", "B"): (
        "توصية النظام الجديدة للفصل 1448/2:",
        "لا توجد توصية جديدة من النظام للفصل 1448/2.",
    ),
    ("Arabic", "C"): (
        "توصية النظام الجديدة لهذا الفصل:",
        "لا توجد توصية جديدة من النظام لهذا الفصل.",
    ),
}


@pytest.mark.parametrize(("language", "state"), RECOMMENDED)
def test_a_recommendation_names_a_term_that_is_not_the_running_one(world, language, state):
    in_state(state)
    new, nothing_new = RECOMMENDED[language, state]
    assert new in said(language, ask("recommend_courses")).split("\n")
    for name in ("TW201 M21", "TW202 M23"):
        register(BOTH, world[name], term="2")
    assert nothing_new in said(language, ask("recommend_courses")).split("\n")


@pytest.mark.parametrize(
    ("language", "sentence"),
    [
        (
            "English",
            "Prerequisites are checked for term 1448/2: what you are studying in the running "
            "term, 1448/1, counts as passed by then.",
        ),
        (
            "Arabic",
            "المتطلبات السابقة محسوبة للفصل 1448/2: ما تدرسه في الفصل الحالي 1448/1 يُعد مجتازًا "
            "حينها.",
        ),
    ],
)
def test_the_plan_says_for_which_term_its_prerequisites_are_checked(language, sentence):
    in_state("B")
    assert sentence in said(language, ask("my_plan_by_term"))
    for state in "AC":
        in_state(state)
        assert sentence not in said(language, ask("my_plan_by_term"))


@pytest.mark.parametrize(
    ("language", "in_a", "in_b"),
    [
        (
            "English",
            "including the actual registered timetable (1448/1)",
            "including the actual registered timetable for term 1448/1",
        ),
        (
            "Arabic",
            "الجدول المسجّل فعليًا (1448/1)",
            "الجدول المسجّل فعليًا للفصل 1448/1",
        ),
    ],
)
def test_state_b_a_forecast_from_the_registered_timetable_names_its_term(language, in_a, in_b):
    asked = {"planning_baseline_kind": REGISTERED_TIMETABLE}
    in_state("A")
    assert in_a in said(language, ask("graduation_progress", **asked))
    in_state("B")
    answer = said(language, ask("graduation_progress", **asked))
    assert in_b in answer
    # It is about the running term.
    assert ABOUT_THE_NEXT_TERM[language] not in answer


@pytest.mark.parametrize(
    ("language", "goes_on", "sentence"),
    [
        (
            "English",
            "0 additional terms, or 1 ",
            "The plan is complete once the courses you are studying now are passed",
        ),
        (
            "Arabic",
            ": 0. والإجمالي ",
            "تكتمل الخطة باجتياز المقررات التي تدرسها الآن",
        ),
    ],
)
def test_state_b_a_plan_that_ends_with_the_running_term_says_so(language, goes_on, sentence):
    def answer(*left: str) -> tuple[int, int, str]:
        for code in ("TW201", "TW202", "TW203", "TW301", "TW401"):
            record(NOW_ONLY, code, "not_taken" if code in left else "passed")
        result = ask("graduation_progress", NOW_ONLY)
        first = len(result["planning_baseline_courses_assumed_passed"])
        return first, result["estimated_additional_terms"], said(language, result)

    in_state("B")
    # TW301 waits for a first term: 1448/2 starts with nothing, and it is not the end.
    assert (started := answer("TW301"))[:2] == (0, 1) and sentence not in started[2]
    assert (started := answer("TW203"))[:2] == (1, 0) and sentence not in started[2]
    assert goes_on in started[2]
    assert (started := answer())[:2] == (0, 0) and f"{sentence}." in started[2]
    # With everything on record, nothing that is studied now is waited for.
    StudentCourse.objects.filter(student_id=NOW_ONLY).update(status="passed")
    assert sentence not in said(language, ask("graduation_progress", NOW_ONLY))


@pytest.fixture
def waits_a_term() -> int:
    """TW201 and what needs it are left, both of the second terms: 1449/1 has nothing for them."""
    in_state("C")
    Prerequisite.objects.filter(course_code="TW401").update(prerequisite_course_code="TW201")
    StudentCourse.objects.filter(student_id=NOW_ONLY).exclude(
        course__course_code__in=("TW201", "TW401")
    ).update(status="passed")
    return NOW_ONLY


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_term_without_a_course_is_told(waits_a_term, language):
    """`said` holds it against the evidence: a 0 behind the Arabic word for courses counts them."""
    result = ask("graduation_progress", waits_a_term)
    assert [row["course_codes"] for row in result["term_plan"]] == [[], ["TW401"]]
    answer = said(language, result)
    assert answer.index("1449/1: ") < answer.index("1449/2: TW401")


@pytest.mark.parametrize("question", ["When am I expected to graduate?", "متى أتوقع أن أتخرج؟"])
def test_a_whole_turn_tells_a_term_without_a_course(waits_a_term, question):
    asked = {"planning_baseline_kind": RECOMMENDED_CURRENT_TERM}
    plan = _planner_turn("execute", [{"capability": "graduation_progress", "arguments": asked}])
    reply = answer_student_advisor_v21(
        question=question, principal=principal(waits_a_term), llm_client=ScriptedClient(plan)
    )
    assert reply["agent"]["evidence_validation_outcome"] == "passed"
    assert "1449/2: TW401" in reply["answer"]


def test_state_b_a_change_is_told_with_the_term_it_is_tried_in():
    asked = {
        "planning_baseline_kind": REGISTERED_TIMETABLE,
        "noncompletion_current_courses": ["TW102"],
    }
    in_state("A")
    answer = said("English", ask("graduation_progress", **asked))
    assert "on the actual registered timetable, not completing TW102 this term delays" in answer
    in_state("B")
    answer = said("English", ask("graduation_progress", **asked))
    assert (
        "on the actual registered timetable for term 1448/1, not completing TW102 in 1448/1 delays"
    ) in answer
    arabic = said("Arabic", ask("graduation_progress", **asked))
    assert "وفق الجدول المسجّل فعليًا للفصل 1448/1، عدم اجتياز TW102" in arabic

    both = ask(
        "graduation_progress",
        planning_baseline_kind=REGISTERED_TIMETABLE,
        remove_current_courses=["TW203"],
    )
    assert both["what_if_alternate_baseline"]
    answer, arabic = said("English", both), said("Arabic", both)
    assert "on the system's recommended courses for term 1448/2 it does not" in answer
    assert "وفق مقررات الفصل 1448/2 الموصى بها من النظام" in arabic
    assert "current-term" not in answer and "الفصل الحالي الموصى بها" not in arabic


def test_state_b_what_is_registered_for_the_next_term_is_not_studied_now():
    in_state("B")
    lock = ask("why_course_locked", course_code="TW203")
    assert (lock["status"], lock["registered_evidence_course_codes"]) == (
        "PREREQUISITES_SATISFIED",
        [],
    )
    assert ask("why_course_locked", course_code="TW102")["status"] == "studying"
    assert ask("my_progress")["registered_requirement_course_codes"] == ["TW102", "TW103"]
    assert ask("my_plan_by_term")["registered_requirement_course_codes"] == ["TW102", "TW103"]
    in_state("C")
    assert ask("why_course_locked", course_code="TW203")["status"] == "studying"
    assert ask("my_progress")["registered_requirement_course_codes"] == ["TW203"]


def test_state_b_a_result_ends_a_course_whose_registration_stays_on_file():
    def standing(code: str) -> tuple[bool, bool, str, str, str]:
        evidence = ask("get_student_context")["student_context"]["course_evidence"]
        progress, plan = ask("my_progress"), ask("my_plan_by_term")
        compared = ask("course_choice_comparison", course_codes=[code, "TW202"])
        return (
            code in {row["course_code"] for row in evidence["remaining_requirements"]},
            code in progress["registered_requirement_course_codes"],
            ask("why_course_locked", course_code=code)["status"],
            next(
                c["status"] for t in plan["terms"] for c in t["courses"] if c["course_code"] == code
            ),
            compared["candidates"][0]["academic_status"],
        )

    in_state("B")
    assert standing("TW102") == (False, True, "studying", "studying", "studying")
    assert ask("why_course_locked", course_code="TW201")["status"] == "PREREQUISITES_SATISFIED"
    record(BOTH, "TW102", "failed")
    assert standing("TW102") == (True, False, "PREREQUISITES_SATISFIED", "failed", "open_now")
    assert ask("why_course_locked", course_code="TW201")["status"] == "PREREQUISITE_BLOCKED"
    assert "M11" in labels(ask("my_timetable")) & labels(ask("get_student_context"))
    record(BOTH, "TW102", "passed")
    assert standing("TW102") == (False, False, "passed", "passed", "passed")
    # With one term open, a course that was failed before is registered in again.
    for state, code in (("A", "TW102"), ("C", "TW203")):
        record(BOTH, code, "failed")
        in_state(state)
        assert standing(code) == (False, True, "studying", "studying", "studying")


# ---------------------------------------------------------------------------
# State C: the new term has begun, and the student has not been read in it yet
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_state_c_the_timetable_that_was_not_read_yet_is_not_the_old_one(language):
    in_state("C")
    week = ask("my_timetable", NOW_ONLY)
    assert (week["academic_year"], week["term"], labels(week)) == (1448, 2, set())
    assert "planned_term" not in week
    assert week["note"].startswith("No registration is on file for 1448/2 yet: ")
    answer = said(language, week)
    of_that_term = {"English": "1448/2", "Arabic": "للفصل 1448/2"}[language]
    assert answer.startswith(NONE_ON_FILE[language].format(of_that_term))
    assert "1448/1" not in answer
    # The old week can still be asked for by its term.
    assert labels(ask("my_timetable", NOW_ONLY, academic_year=1448, term=1)) == {"M11", "M12"}


def registrations_shown(sid: int) -> tuple[dict, dict]:
    """What the context of the student says of them: here, and to a remote model."""
    context = ask("get_student_context", sid)
    sent = project_tool_result_for_remote("get_student_context", context, RemoteIdentityMap())
    here, there = (
        row["student_context"]["course_evidence"]["current_term_registrations"]
        for row in (context, sent)
    )
    return here, there


def test_state_c_the_record_says_that_its_marks_are_of_an_earlier_term():
    marks = (
        "The record still marks TW102, TW103 as being studied: taken in an earlier term, with no "
        "result on file yet. Say that, and never that they are being studied now. "
        "current_registered_credits is of that term."
    )
    for state in "AB":
        in_state(state)
        for shown in registrations_shown(NOW_ONLY):
            assert labels(shown) == {"M11", "M12"} and "note" not in shown
    in_state("C")
    for shown in registrations_shown(NOW_ONLY):
        assert shown["registrations"] == []
        assert shown["note"].startswith("No registration is on file for 1448/2 yet: ")
        assert marks in shown["note"]


#: The words for a course being studied, and for one whose result has not been read.
MARKED = {
    ("why_course_locked", "TW201"): (
        "Being studied now and not passed yet: TW102.",
        "قيد الدراسة الآن ولم تُجتز بعد: TW102.",
        "Taken in an earlier term, with no result on file yet: TW102.",
        "دُرست في فصل سابق ولم تصل نتيجتها بعد: TW102.",
    ),
    ("why_course_locked", "TW102"): (
        "is recorded as being studied and still must be passed.",
        "مسجّل كمقرر قيد الدراسة، ويظل اجتيازه مطلوبًا.",
        "was taken in an earlier term; its result is not on file yet.",
        "دُرس في فصل سابق، ولم تصل نتيجته بعد.",
    ),
    ("course_choice_comparison", "TW102"): (
        "being studied now",
        "قيد الدراسة في سجلك",
        "taken in an earlier term, with no result on file yet",
        "دُرس في فصل سابق ولم تصل نتيجته بعد",
    ),
}


@pytest.mark.parametrize(("tool", "code"), MARKED)
def test_state_c_a_course_of_the_term_before_is_not_studied_now(tool, code):
    asked = {
        "why_course_locked": {"course_code": code},
        "course_choice_comparison": {"course_codes": [code, "TW202"]},
    }[tool]
    now_en, now_ar, before_en, before_ar = MARKED[tool, code]
    in_state("A")
    result = ask(tool, NOW_ONLY, **asked)
    assert "studied_in_an_earlier_term" not in result
    assert now_en in said("English", result) and now_ar in said("Arabic", result)
    in_state("C")
    result = ask(tool, NOW_ONLY, **asked)
    english, arabic = said("English", result), said("Arabic", result)
    assert before_en in english and before_ar in arabic
    assert now_en not in english and now_ar not in arabic


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("my_progress", {}),
        ("my_plan_by_term", {}),
        ("why_course_locked", {"course_code": "TW102"}),
        ("why_course_locked", {"course_code": "TW201"}),
        ("course_choice_comparison", {"course_codes": ["TW102", "TW202"]}),
    ],
)
def test_state_c_a_remote_model_is_told_what_is_of_the_term_before(tool, args):
    in_state("C")
    result = ask(tool, NOW_ONLY, **args)
    sent = json.dumps(project_tool_result_for_remote(tool, result, RemoteIdentityMap()))
    assert "marks TW102, TW103 as being studied: taken in an earlier term" in sent
    assert "never that they are being studied now" in sent


def test_state_c_the_progress_and_the_plan_say_it_too():
    before = "was taken in an earlier term and has no result on file yet"
    lines = {
        "English": (
            "Shown as studying, but taken in an earlier term, with no result on file yet: "
            "TW102, TW103."
        ),
        "Arabic": (
            "مقررات تظهر «قيد الدراسة»، لكنها دُرست في فصل سابق ولم تصل نتيجتها بعد: TW102، TW103."
        ),
    }

    def told() -> tuple[bool, bool, bool]:
        progress, plan = ask("my_progress", NOW_ONLY), ask("my_plan_by_term", NOW_ONLY)
        sent = project_tool_result_for_remote("my_plan_by_term", plan, RemoteIdentityMap())
        return (
            f"needs TW102, which {before}" in progress["prerequisite_blocked"][0]["why"],
            "never that they are being studied now" in sent.get("studying_note", ""),
            all(line in said(language, plan) for language, line in lines.items()),
        )

    in_state("A")
    assert told() == (False, False, False)
    in_state("C")
    assert told() == (True, True, True)


@pytest.mark.parametrize("sid", [BOTH, NOW_ONLY])
def test_state_c_what_is_studied_now_is_what_is_registered_now(sid):
    """Course by course: TW201 needs one that is marked on the record and one that is not."""
    Prerequisite.objects.create(
        program=PROGRAMME, course_code="TW201", prerequisite_course_code="TW203"
    )
    in_state("C")
    shown, _sent = registrations_shown(sid)
    now = {row["course_code"] for row in shown["registrations"]}
    before = {"TW102", "TW103"} - now
    assert ("TW203" in now) == (sid == BOTH)
    assert {code for code in PLAN if code in shown.get("note", "")} == before

    for code in ("TW102", "TW103", "TW203"):
        result = ask("why_course_locked", sid, course_code=code)
        assert ("was taken in an earlier term" in said("English", result)) == (code in before)
        assert (result["explanation"] == "Being studied now; must still be passed.") == (
            code in now
        )
    compared = said(
        "English", ask("course_choice_comparison", sid, course_codes=["TW102", "TW203"])
    )
    assert compared.count("being studied now") == len({"TW102", "TW203"} & now)
    assert compared.count("taken in an earlier term") == len({"TW102"} & before)

    progress = ask("my_progress", sid)
    (why,) = [
        " and ".join(row["why"])
        for row in progress["prerequisite_blocked"]
        if row["code"] == "TW201"
    ]
    for code in ("TW102", "TW203"):
        assert (f"{code}, which is being studied now" in why) == (code in now)
        assert (f"{code}, which was taken in an earlier term" in why) == (code in before)
    locked = ask("why_course_locked", sid, course_code="TW201")
    for note in (progress["note"], locked["explanation"]):
        assert ("as being studied: taken in an earlier term" in note) == bool(before)
    needed = said("English", locked)
    of_now = ", ".join(sorted({"TW102", "TW203"} & now))
    assert (f"Being studied now and not passed yet: {of_now}." in needed) == bool(of_now)
    assert ("with no result on file yet: TW102." in needed) == ("TW102" in before)


def test_state_c_a_section_that_carries_the_name_of_its_course_is_of_now(world):
    in_state("C")
    for code, status in (("TW102", "passed"), ("TW103", "passed"), ("TW203", "studying")):
        record(BOTH, code, status)
    TermSection.objects.filter(pk=world["TW203 M24"].pk).update(course_key="TW203::COURSE_TW203")
    assert studied_in_an_earlier_term(BOTH) == []
