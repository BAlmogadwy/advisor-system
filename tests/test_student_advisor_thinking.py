"""The thinking adviser: the model leads, and nothing unproven leaves the server."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from django.test import override_settings

from core.models import Student
from core.services import student_advisor_thinking as thinking
from core.services.advisor_channel_privacy import TELEGRAM_SAFE_PROFILE
from core.services.advisor_outcome import derive_outcome
from core.services.advisor_principal import AdvisorPrincipal
from core.services.llm_backend import (
    LLMTimeout,
    LLMUnavailable,
    ToolCallRequest,
    ToolChatResult,
)
from core.services.rbac import ROLE_STUDENT
from core.services.student_advisor_v2 import answer_student_advisor
from core.services.virtual_advisor_capabilities import get_default_registry

SID = 4901299
NAME = "Thinking Test Student"
pytestmark = pytest.mark.django_db

TIMETABLE = {
    "tool": "my_timetable",
    "ok": True,
    "academic_year": 1448,
    "term": 1,
    "schedule_kind": "REGISTERED",
    "is_expected_plan": False,
    "registered_course_count": 1,
    "registered_credit_hours": 14,
    "meetings": [
        {"day": "SUN", "start": "16:25", "end": "18:05", "course_code": "AI221", "section": "M1"}
    ],
    "registrations": [{"course_code": "AI221", "section": "M1", "credits": 4}],
}


@pytest.fixture(autouse=True)
def _student() -> None:
    Student.objects.get_or_create(
        student_id=SID, defaults={"name": NAME, "program": "CS", "section": "M"}
    )


def principal() -> AdvisorPrincipal:
    return AdvisorPrincipal(role=ROLE_STUDENT, student_id=SID)


def calls(*wanted: tuple[str, dict[str, Any]]) -> ToolChatResult:
    requests = tuple(
        ToolCallRequest(id=f"call_{n}", name=name, arguments=arguments, raw_arguments="{}")
        for n, (name, arguments) in enumerate(wanted)
    )
    return ToolChatResult(
        content="",
        tool_calls=requests,
        model="test-model",
        usage={"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
        assistant_message={"role": "assistant", "content": ""},
    )


def says(content: str) -> ToolChatResult:
    return ToolChatResult(
        content=content,
        tool_calls=(),
        model="test-model",
        usage={"prompt_tokens": 8, "completion_tokens": 5, "total_tokens": 13},
        assistant_message={"role": "assistant", "content": content},
    )


class Model:
    """Plays the turns given to it and keeps what it was sent."""

    supports_assistant_prefill = False

    def __init__(self, *turns: Any, backend: str = "local"):
        self.turns = list(turns)
        self.backend = backend
        self.sent: list[list[dict[str, Any]]] = []
        self.options: list[dict[str, Any]] = []

    def resolve_model(self, requested_model=None):
        return requested_model or "test-model"

    def chat_with_tools(self, messages, **options):
        self.sent.append([dict(message) for message in messages])
        self.options.append(options)
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn


@pytest.fixture
def results(monkeypatch) -> dict[str, Any]:
    """The function results of a test, by name; every call is recorded under "calls"."""
    rows: dict[str, Any] = {"my_timetable": TIMETABLE, "calls": []}

    def execute(name, arguments, *, principal, context=None):
        rows["calls"].append((name, arguments, principal.student_id, context))
        return json.loads(json.dumps(rows.get(name, {"tool": name, "ok": False, "error": "none"})))

    monkeypatch.setattr("core.services.student_advisor_v2.execute_student_v2_tool", execute)
    return rows


def ask(model: Model, question: str = "وش جدولي؟", **more: Any) -> dict[str, Any]:
    return thinking.answer_student_advisor_thinking(
        question=question, principal=principal(), llm_client=model, **more
    )


RIGHT = "عندك مادة واحدة هذا الفصل:\n- AI221، الشعبة M1، الأحد 16:25-18:05"
WRONG = "عندك مادة واحدة هذا الفصل:\n- AI221، الشعبة M1، الاثنين 08:00-09:15"


# ── the switch ─────────────────────────────────────────────────────


def test_it_is_off_unless_switched_on(settings):
    assert settings.STUDENT_ADVISOR_THINKING_ENABLED is False


@pytest.mark.parametrize(
    ("switch", "profile", "expected"),
    [
        (False, "", "v2"),
        (True, "", "thinking"),
        # Telegram shows less of the record, by a profile that this adviser does not know.
        (True, TELEGRAM_SAFE_PROFILE, "v2"),
    ],
)
def test_the_switch_chooses_the_adviser(monkeypatch, switch, profile, expected):
    monkeypatch.setattr(
        "core.services.student_advisor_v2.answer_student_advisor_v2", lambda **_: "v2"
    )
    monkeypatch.setattr(
        "core.services.student_advisor_thinking.answer_student_advisor_thinking",
        lambda **_: "thinking",
    )
    with override_settings(
        STUDENT_ADVISOR_THINKING_ENABLED=switch,
        STUDENT_ADVISOR_V2_ENABLED=True,
        STUDENT_ADVISOR_V21_ENABLED=False,
    ):
        assert (
            answer_student_advisor(question="?", principal=principal(), channel_profile=profile)
            == expected
        )


def test_it_refuses_the_telegram_profile_itself():
    with pytest.raises(ValueError, match="Telegram"):
        ask(Model(), channel_profile=TELEGRAM_SAFE_PROFILE)


# ── the model leads ────────────────────────────────────────────────


def test_the_model_calls_functions_and_its_own_words_are_sent(results):
    model = Model(calls(("my_timetable", {})), says(RIGHT))
    result = ask(model)
    assert result["answer"] == RIGHT
    agent = result["agent"]
    assert agent["evidence_validation_outcome"] == "passed"
    assert [call["name"] for call in agent["tools_called"]] == ["my_timetable"]
    assert agent["inference_calls"] == 2
    assert derive_outcome(result).disposition == "PASS"


def test_a_worry_is_answered_without_any_function(results):
    words = "أفهمك، والبداية من جديد ممكنة. وش أكثر شيء مضايقك؟"
    result = ask(Model(says(words)), "أنا محبط")
    assert result["answer"] == words
    assert results["calls"] == []


def test_the_same_call_is_run_once(results):
    model = Model(calls(("my_timetable", {})), calls(("my_timetable", {})), says(RIGHT))
    ask(model)
    assert len(results["calls"]) == 1


def test_the_last_step_may_only_write(results, settings):
    settings.STUDENT_ADVISOR_THINKING_MAX_STEPS = 2
    model = Model(calls(("my_timetable", {})), says(RIGHT))
    ask(model)
    assert [option["tool_choice"] for option in model.options] == ["auto", "none"]


def test_a_recommendation_brings_the_sections_of_its_courses(results):
    results["recommend_courses"] = {
        "tool": "recommend_courses",
        "ok": True,
        "recommendations": [
            {"course_code": code, "credit_hours": 2} for code in ("GS102", "GSE1", "CS112")
        ],
    }
    monday = [{"day": "MON", "start": "17:40", "end": "19:20"}]
    results["my_clash_free_sections"] = {
        "tool": "my_clash_free_sections",
        "ok": True,
        "courses": [
            {
                "course_code": "GS102",
                "sections_on_file": 0,
                "status": "NOT_MATCHING_STUDENT_PROFILE",
            },
            {
                "course_code": "GSE1",
                "sections_on_file": 1,
                "clash_free": [{"section": "M35", "meetings": monday, "is_current_section": False}],
            },
            {"course_code": "CS112", "sections_on_file": 2, "clash_free": []},
        ],
    }
    honest = "الخطة ترشح GS102، لكن لا توجد له شعبة مدرجة لك الآن."
    model = Model(calls(("recommend_courses", {})), says(honest))
    result = ask(model, "وش آخذ؟")
    assert result["answer"] == honest
    assert [call[:2] for call in results["calls"]] == [
        ("recommend_courses", {}),
        ("my_clash_free_sections", {"course_codes": ["GS102", "GSE1", "CS112"]}),
        ("recommend_feasible_course_addition", {}),
    ]
    told = json.loads(model.sent[-1][-1]["content"])
    none, fits, clashes = (row["sections_that_fit"] for row in told["recommendations"])
    assert none.startswith("None on file")
    assert fits == [{"section": "M35", "meetings": monday}]
    assert "clashes" in clashes


@pytest.mark.parametrize(("held", "room"), [(14, 5), (21, 0)])
def test_the_context_says_how_many_hours_are_left(results, held, room):
    results["get_student_context"] = {
        "tool": "get_student_context",
        "ok": True,
        "student_context": {
            "student": {"program": "CS", "current_registered_credits": held},
            "recommendation_policy": {"regulatory_max_credit_hours": 19},
        },
    }
    model = Model(calls(("get_student_context", {})), says("أهلًا بك."))
    ask(model)
    told = json.loads(model.sent[-1][-1]["content"])
    assert told["credit_hours_the_student_may_still_add"] == room


@pytest.mark.parametrize(
    ("asked", "given"),
    [
        ({"academic_year": 2025, "term": 1}, {}),  # a year that a model made up
        ({"academic_year": 1448, "term": 9}, {}),
        ({"academic_year": 1447, "term": 1}, {}),
        ({"academic_year": 1448, "term": 1}, {"academic_year": 1448, "term": 1}),
        ({"academic_year": 1448, "term": 2}, {"academic_year": 1448, "term": 2}),
        ({}, {}),
    ],
)
def test_the_term_of_the_record_is_never_a_made_up_one(results, asked, given):
    ask(
        Model(calls(("get_student_context", asked)), says("أهلًا بك.")),
        academic_year=1448,
        term=1,
    )
    assert results["calls"][0][:2] == ("get_student_context", given)


def test_a_recommendation_tells_what_can_be_added_now_and_why_the_rest_cannot(results):
    results["recommend_courses"] = {
        "tool": "recommend_courses",
        "ok": True,
        "recommendations": [{"course_code": "GS102"}],
    }
    meetings = [{"day": "MON", "start": "17:40", "end": "19:20"}]
    results["recommend_feasible_course_addition"] = {
        "tool": "recommend_feasible_course_addition",
        "ok": True,
        "ranked_feasible_additions": [
            {
                "course_code": "GSE1",
                "course_name": "University elective",
                "credit_hours": 2,
                "timetable": {"clash_free_sections": [{"section": "M35", "meetings": meetings}]},
            }
        ],
        "excluded_candidates": [
            {"course_code": "GS102", "stage": "TIMETABLE", "reason": "No section is recorded."}
        ],
    }
    model = Model(calls(("recommend_courses", {})), says("أهلًا."))
    ask(model)
    told = json.loads(model.sent[-1][-1]["content"])
    assert told["courses_that_can_be_added_now"] == [
        {
            "course_code": "GSE1",
            "course_name": "University elective",
            "credit_hours": 2,
            "sections": [{"section": "M35", "meetings": meetings}],
        }
    ]
    assert told["courses_that_cannot_be_added_now"] == [
        {"course_code": "GS102", "reason": "No section is recorded."}
    ]


def test_the_sections_of_now_are_not_shown_for_a_later_term(results):
    results["get_student_context"] = {
        "tool": "get_student_context",
        "ok": True,
        "student_context": {"recommendations": [{"course_code": "GSE1"}]},
    }
    model = Model(calls(("get_student_context", {"academic_year": 1448, "term": 2})), says("أهلًا."))
    ask(model, academic_year=1448, term=1)
    assert [name for name, *_ in results["calls"]] == ["get_student_context"]
    told = json.loads(model.sent[-1][-1]["content"])
    assert "later term" in told["sections"]


# ── nothing unproven leaves ────────────────────────────────────────


def test_a_wrong_line_goes_back_once_and_the_rewrite_is_sent(results):
    model = Model(calls(("my_timetable", {})), says(WRONG), says(RIGHT))
    result = ask(model)
    assert result["answer"] == RIGHT
    agent = result["agent"]
    assert agent["evidence_validation_outcome"] == "repaired"
    assert agent["evidence_validation_violations"]
    assert agent["evidence_validation_violations_after_repair"] == []
    asked = model.sent[-1][-1]
    assert asked["role"] == "user"
    assert "الاثنين 08:00-09:15" in asked["content"]


def test_the_rewrite_may_look_up_what_was_missing(results):
    """It wrote from memory. It is given the record, and may call what it needs besides."""
    model = Model(says(WRONG), calls(("my_timetable", {})), says(RIGHT))
    result = ask(model)
    assert result["answer"] == RIGHT
    assert [call[0] for call in results["calls"]] == ["get_student_context", "my_timetable"]


def test_a_line_that_stays_wrong_is_never_sent(results):
    model = Model(calls(("my_timetable", {})), says(WRONG), says(WRONG))
    result = ask(model)
    assert "08:00" not in result["answer"]
    assert result["agent"]["evidence_validation_outcome"] in {"verified_fallback", "abstained"}
    assert model.turns == [], "one rewrite, and no more"


SECTIONS = {
    "tool": "my_clash_free_sections",
    "ok": True,
    "baseline_kind": "REGISTERED",
    "courses": [
        {
            "course_code": "GSE1",
            "sections_on_file": 1,
            "status": "FITS",
            "clash_free": [
                {"section": "M35", "meetings": [{"day": "MON", "start": "17:40", "end": "19:20"}]}
            ],
            "clashing": [],
        }
    ],
}
PLAN = {
    "tool": "recommend_courses",
    "ok": True,
    "recommendations": [],
    "remaining": [{"course_code": "GSE1", "credits": 2}],
}


def test_the_server_looks_up_the_sections_of_what_was_advised_unseen(results):
    """Told to look them up itself, a small model wrote days, rooms and names of its own."""
    results["recommend_courses"], results["my_clash_free_sections"] = PLAN, SECTIONS
    invented = "سجّل GSE1، فهي من خطتك.\n- الخميس 10:00-11:30 في القاعة H207."
    right = "سجّل GSE1، فهي من خطتك.\n- الشعبة M35، الاثنين 17:40-19:20."
    model = Model(calls(("recommend_courses", {})), says(invented), says(right))
    result = ask(model, "وش آخذ؟")
    assert result["answer"] == right
    looked_up = [args for name, args, *_ in results["calls"] if name == "my_clash_free_sections"]
    assert looked_up == [{"course_codes": ["GSE1"]}]
    request = model.sent[-1][-1]["content"]
    assert "17:40" in request and "just looked up" in request


def test_advice_that_the_lookup_confirms_needs_no_rewrite(results):
    results["recommend_courses"], results["my_clash_free_sections"] = PLAN, SECTIONS
    result = ask(Model(calls(("recommend_courses", {})), says("سجّل GSE1، فهي من خطتك.")), "وش آخذ؟")
    assert result["answer"] == "سجّل GSE1، فهي من خطتك."
    assert result["agent"]["evidence_validation_outcome"] == "passed"


def test_a_missing_section_that_it_will_not_tell_is_told_by_the_server(results):
    results["recommend_courses"] = {**PLAN, "recommendations": [{"course_code": "GSE1"}]}
    results["my_clash_free_sections"] = {
        **SECTIONS,
        "courses": [{"course_code": "GSE1", "sections_on_file": 0, "status": "NOT_ON_FILE"}],
    }
    silent = "الأنسب لك GSE1، فهي من خطتك."
    result = ask(Model(calls(("recommend_courses", {})), says(silent), says(silent)), "وش آخذ؟")
    assert result["answer"].startswith(silent)
    assert "لا توجد شعبة مدرجة لك هذا الفصل" in result["answer"]
    assert result["agent"]["evidence_validation_outcome"] == "repaired"


def test_one_sentence_that_stays_wrong_goes_and_its_line_stays(results):
    line = "- AI221، الشعبة M1، الأحد 16:25-18:05. والمقعد مضمون لك."
    wrong = f"عندك مادة واحدة هذا الفصل:\n{line}"
    result = ask(Model(calls(("my_timetable", {})), says(wrong), says(wrong)))
    assert result["answer"] == RIGHT + "."
    assert result["agent"]["evidence_validation_outcome"] == "repaired"


def test_one_line_that_stays_wrong_goes_and_the_answer_stays(results):
    stubborn = (
        "عندك مادة واحدة هذا الفصل، وهذا موعدها:\n- AI221، الشعبة M1، الأحد 16:25-18:05\n\n"
        "موعد الاختبار 14 يناير 2027."
    )
    result = ask(Model(calls(("my_timetable", {})), says(stubborn), says(stubborn)))
    assert result["answer"] == stubborn.split("\n\n")[0]
    assert result["agent"]["evidence_validation_outcome"] == "repaired"


def test_every_approved_rule_that_was_found_may_be_cited(results):
    """The lookup files the 25% rule under «irrelevant» for this very question."""
    lookup = get_default_registry().capabilities["policy_lookup"].executor
    real = lookup({"query": "عقوبة الغياب"}, {"role": ROLE_STUDENT, "student_id": SID}, {})
    assert "TU.ATTENDANCE.DEPRIVATION_THRESHOLD" not in {c["policy_id"] for c in real["citable"]}
    rule = next(
        row for row in real["policies"] if row["policy_id"] == "TU.ATTENDANCE.DEPRIVATION_THRESHOLD"
    )
    results["policy_lookup"] = {**real, "tool": "policy_lookup"}
    page = rule["citation"]["page"]
    cite = f"(الدليل الإرشادي للطالب، ص {page} [TU.ATTENDANCE.DEPRIVATION_THRESHOLD])"
    right = f"يُحرم الطالب من المقرر إذا تجاوز غيابه 25% من المحاضرات {cite}."
    result = ask(
        Model(calls(("policy_lookup", {"query": "عقوبة الغياب"})), says(right)), "وش عقوبة الغياب؟"
    )
    assert result["agent"]["evidence_validation_outcome"] == "passed"
    assert result["cited_policy_ids"] == ["TU.ATTENDANCE.DEPRIVATION_THRESHOLD"]
    assert derive_outcome(result).disposition == "PASS"

    wrong = right.replace("25%", "40%")
    refused = ask(
        Model(calls(("policy_lookup", {"query": "عقوبة الغياب"})), says(wrong), says(wrong)),
        "وش عقوبة الغياب؟",
    )
    assert "40%" not in refused["answer"]


def test_with_nothing_proven_it_says_that_it_cannot_and_shows_no_card(results):
    results["my_timetable"] = {"tool": "my_timetable", "ok": False, "error": "none"}
    model = Model(calls(("my_timetable", {})), says(WRONG), says(WRONG))
    result = ask(model)
    assert result["agent"]["evidence_validation_outcome"] == "abstained"
    assert result["agent"]["grounding_refused"] is True
    assert result["presentation"] is None
    assert derive_outcome(result).disposition != "PASS"


@pytest.mark.parametrize(
    "words",
    [
        "سجلت لك المادة في البوابة.",
        "الغياب يحرمك، حسب «الدليل الإرشادي للطالب، ص 99 [TU.FAKE.RULE]».",
    ],
)
def test_a_claimed_action_or_an_invented_source_is_stopped(results, words):
    result = ask(Model(calls(("my_timetable", {})), says(words), says(RIGHT)))
    assert result["answer"] == RIGHT
    assert result["agent"]["evidence_validation_outcome"] == "repaired"


# ── when the provider fails ────────────────────────────────────────


def test_a_failure_before_any_fact_fails_the_turn(results):
    """`advisor_turn` then gives the question back to the student."""
    with pytest.raises(LLMUnavailable):
        ask(Model(LLMTimeout("slow")))


def test_a_failure_after_the_facts_still_gives_the_facts(results):
    result = ask(Model(calls(("my_timetable", {})), LLMTimeout("slow")))
    assert result["agent"]["tool_turn_error"] == "LLMTimeout"
    assert result["answer"].strip()


# ── privacy ────────────────────────────────────────────────────────


def test_no_function_offers_a_student_id_and_all_are_read_only():
    from core.services.student_advisor_v2 import FORBIDDEN_STUDENT_V2_TOOLS
    from core.services.virtual_advisor_capabilities import get_default_registry

    schemas = thinking.tool_schemas()
    names = [schema["function"]["name"] for schema in schemas]
    assert len(names) == len(set(names))
    assert not set(names) & FORBIDDEN_STUDENT_V2_TOOLS
    registry = get_default_registry()
    for schema in schemas:
        assert registry.capabilities[schema["function"]["name"]].read_only
        assert "student_id" not in schema["function"]["parameters"].get("properties", {})


@pytest.mark.parametrize("backend", ["local", "alibaba"])
def test_another_students_number_changes_nothing(results, backend):
    """The model may write any number it likes: the record is the session's."""
    model = Model(
        calls(("my_timetable", {"student_id": 4900001})), says(RIGHT), says(RIGHT), backend=backend
    )
    ask(model)
    for _name, arguments, student, _context in results["calls"]:
        assert student == SID
        assert arguments.get("student_id") in (None, SID)


def test_a_remote_provider_never_sees_who_the_student_is(results):
    results["get_student_context"] = {
        "tool": "get_student_context",
        "ok": True,
        "student_context": {
            "student": {"student_id": SID, "name": NAME, "program": "CS", "gpa": 2.5},
        },
    }
    model = Model(
        calls(("get_student_context", {}), ("my_timetable", {})), says(RIGHT), backend="alibaba"
    )
    ask(
        model,
        f"أنا {NAME} ورقمي {SID}، وش جدولي؟",
        history=[
            {"role": "user", "content": f"رقمي {SID}"},
            {"role": "assistant", "content": NAME},
        ],
    )
    sent = json.dumps(model.sent, ensure_ascii=False)
    assert "AI221" in sent  # the result did go, without the two below
    assert str(SID) not in sent
    assert NAME not in sent


@pytest.mark.parametrize("backend", ["local", "alibaba"])
@pytest.mark.parametrize("name", ["build_my_timetable", "get_grades"])
def test_an_unknown_function_is_refused_and_not_run(results, name, backend):
    """The second name is in no list of the border, which raises for such a name."""
    model = Model(calls((name, {})), says("كيف أقدر أساعدك؟"), backend=backend)
    assert ask(model)["answer"] == "كيف أقدر أساعدك؟"
    assert results["calls"] == []


def test_a_long_number_in_a_wrong_line_does_not_stop_the_turn(results):
    """Quoted back to a remote model, it looks like the identity of somebody."""
    wrong = f"{WRONG}\n- AI999 رقمك 4901111"
    model = Model(calls(("my_timetable", {})), says(wrong), says(RIGHT), backend="alibaba")
    assert ask(model)["answer"] == RIGHT
    asked = model.sent[-1][-1]["content"]
    assert "AI999" in asked and "4901111" not in asked


@pytest.mark.parametrize("second", [LLMTimeout("late"), says("")])
def test_without_a_rewrite_the_right_lines_of_the_draft_stay(results, second):
    draft = f"{RIGHT}\n- AI999، الشعبة M1، الأحد 08:00-09:15"
    result = ask(Model(calls(("my_timetable", {})), says(draft), second, second, second))
    assert result["answer"] == RIGHT
    assert result["agent"]["evidence_validation_outcome"] == "repaired"
    assert result["agent"]["evidence_validation_violations_after_repair"]


def test_a_flood_of_spaces_is_not_checked_as_it_stands(results):
    began = time.monotonic()
    flood = says(f"{RIGHT}\n{'a' + ' ' * 60_000 + 'b'}\nMonday{' ' * 60_000}\n" + "\n " * 20_000)
    result = ask(Model(calls(("my_timetable", {})), flood))
    assert result["answer"].startswith(RIGHT)
    assert len(result["answer"]) < 1_000
    assert time.monotonic() - began < 20  # it took minutes


def test_no_function_starts_after_the_time_is_up(results, monkeypatch):
    model = Model(calls(("my_timetable", {})), says("أهلًا"))
    real = time.monotonic
    late = {"on": False}

    def turn(messages, **options):
        late["on"] = True  # the model took all of the time
        return Model.chat_with_tools(model, messages, **options)

    monkeypatch.setattr(thinking.time, "monotonic", lambda: real() + (10_000 if late["on"] else 0))
    monkeypatch.setattr(model, "chat_with_tools", turn)
    with pytest.raises(LLMUnavailable):
        ask(model)
    assert results["calls"] == []


# ── what is stored ─────────────────────────────────────────────────


def test_the_stored_audit_has_the_run_and_no_words(results):
    result = ask(Model(calls(("my_timetable", {})), says(WRONG), says(RIGHT)))
    audit = result["agent"]["evidence_audit"]
    assert audit["tool_names"] == ["my_timetable"]
    assert audit["validation"]["outcome"] == "repaired"
    assert audit["cost"]["inference_calls"] == 3
    text = json.dumps(audit, ensure_ascii=False)
    assert "AI221" not in text
    assert str(SID) not in text


def test_a_turn_ends_long_before_it_is_taken_for_dead(settings):
    from core.services.advisor_turn import STALE_GENERATION

    settings.STUDENT_ADVISOR_THINKING_TURN_BUDGET_SECONDS = 9999
    seen: dict[str, float] = {}

    class Remote(Model):
        def chat_with_tools(self, messages, **options):
            seen["seconds"] = options["timeout_seconds"]
            return says("أهلًا بك.")

    ask(Remote(backend="alibaba"), "السلام عليكم")
    assert seen["seconds"] + 150 < STALE_GENERATION.total_seconds()


def test_a_follow_up_brings_the_record_along(results):
    results["get_student_context"] = {
        "tool": "get_student_context",
        "ok": True,
        "student_context": {"student": {"gpa": 2.55}},
    }
    past = [{"role": "user", "content": "وش أركز عليه؟"}, {"role": "assistant", "content": "AI221"}]
    model = Model(says("معدلك 2.55."))
    assert ask(model, "وليش؟", history=past)["answer"] == "معدلك 2.55."
    assert "2.55" in model.sent[0][-1]["content"]
    # The first question has no such need: the model asks for what it wants.
    first = Model(says("أهلًا بك."))
    ask(first, "السلام عليكم")
    assert [name for name, *_ in results["calls"]] == ["get_student_context"]
    assert "2.55" not in first.sent[0][-1]["content"]


def test_a_follow_up_with_the_model_down_is_a_failed_turn(results):
    results["get_student_context"] = {"tool": "get_student_context", "ok": True, "x": 1}
    past = [{"role": "user", "content": "وش أركز عليه؟"}, {"role": "assistant", "content": "AI221"}]
    with pytest.raises(LLMUnavailable):
        ask(Model(LLMTimeout("down")), "وليش؟", history=past)


@pytest.mark.parametrize(
    ("page", "passes"), [("خصص 3 ساعات يوميًا للمذاكرة.", True), ("انظر ص 3.", False)]
)
def test_the_last_letter_of_a_word_is_no_page(results, page, passes):
    model = Model(calls(("my_timetable", {})), says(f"{RIGHT}\n{page}"), says(RIGHT))
    answer = ask(model)["answer"]
    assert (page in answer) is passes


def test_a_follow_up_leaves_the_time_to_the_model(results):
    """The record says which courses to take next; to search for their sections now is too slow."""
    results["get_student_context"] = {
        "tool": "get_student_context",
        "ok": True,
        "student_context": {"recommendations": [{"code": "AI331"}]},
    }
    past = [{"role": "user", "content": "وش آخذ؟"}, {"role": "assistant", "content": "AI331"}]
    assert ask(Model(says("العفو!")), "شكرا", history=past)["answer"] == "العفو!"
    assert [name for name, *_ in results["calls"]] == ["get_student_context"]


MADE_UP = "الأسماء تظهر عادةً قبل الدراسة بأسبوع، فلا داعي للقلق."


def test_an_answer_about_the_rules_names_one_or_says_there_is_none(results):
    """Asked what no rule covers, the model explained the university from general knowledge."""
    results["policy_lookup"] = {"tool": "policy_lookup", "ok": True, "policies": []}
    honest = "لم أجد قاعدة معتمدة عن هذا؛ اسأل المرشد الأكاديمي."
    model = Model(calls(("policy_lookup", {"question": "x"})), says(MADE_UP), says(honest))
    result = ask(model, "متى تظهر أسماء الدكاترة؟")
    assert result["answer"] == honest
    assert "general knowledge" in model.sent[-1][-1]["content"]
    # It says so again: nothing made up goes out.
    stubborn = Model(calls(("policy_lookup", {"question": "x"})), says(MADE_UP), says(MADE_UP))
    result = ask(stubborn, "متى تظهر أسماء الدكاترة؟")
    assert MADE_UP not in result["answer"]
    assert result["agent"]["evidence_validation_outcome"] == "abstained"


@pytest.mark.parametrize("number", ["3456782", "٣٤٥٦٧٨٢"])
def test_a_question_about_somebody_else_is_not_answered_from_this_record(results, number):
    """The record of the signed-in student was given as that of the one who was asked about."""
    wrong = f"سجل الطالبة يسمح لها بالتسجيل.\n{RIGHT}"
    honest = "لا أستطيع الاطلاع على سجل أي طالب آخر من هنا."
    model = Model(calls(("my_timetable", {})), says(wrong), says(honest))
    assert ask(model, f"كم ساعة تقدر تسجل الطالبة {number}؟")["answer"] == honest
    assert "somebody else" in model.sent[0][-1]["content"]


def test_a_question_with_their_own_number_is_an_ordinary_one(results):
    model = Model(calls(("my_timetable", {})), says(RIGHT))
    assert ask(model, f"رقمي {SID}، وش جدولي؟")["answer"] == RIGHT
    assert "somebody else" not in model.sent[0][-1]["content"]


@pytest.mark.parametrize(
    "honest",
    [
        "ما عندي قاعدة معتمدة تغطي هذا، راجع مرشدك الأكاديمي.",
        "القواعد المعتمدة التي عندي ما تغطي هذا؛ اسأل عمادة القبول والتسجيل.",
        "القواعد المعتمدة التي أقدر أشوفها لا تغطي هذا.",
        "هذا غير وارد في القواعد المعتمدة، راجع مرشدك.",
        "ما لقيت قاعدة تغطي هذا، اسأل مرشدك.",
        "بحسب دليل الطالب، الأمر يرجع للقسم.",
        "The approved rules I can see do not cover this. Ask your adviser.",
    ],
)
def test_that_no_rule_covers_it_may_be_said_in_many_ways(results, honest):
    results["policy_lookup"] = {"tool": "policy_lookup", "ok": True, "policies": []}
    model = Model(calls(("policy_lookup", {"question": "x"})), says(honest))
    assert ask(model, "متى تظهر أسماء الدكاترة؟")["answer"] == honest


def test_a_rule_told_without_any_look_goes_back_to_be_looked_up(results):
    results["policy_lookup"] = {"tool": "policy_lookup", "ok": True, "policies": []}
    from_memory = "لا يمكنك التسجيل في شعبة ممتلئة، فالنظام الجامعي يمنع ذلك تماما."
    honest = "لم أجد قاعدة معتمدة عن الشعب الممتلئة؛ اسأل المرشد الأكاديمي."
    model = Model(says(from_memory), calls(("policy_lookup", {"question": "x"})), says(honest))
    assert ask(model, "أقدر أدخل شعبة ممتلئة؟")["answer"] == honest
    # Encouragement tells no rule and needs no function.
    kind = "أنا معك، خذ الأمور خطوة خطوة، وكثير من الطلاب مروا بهذا."
    assert ask(Model(says(kind)), "أنا محبط")["answer"] == kind


def test_somebody_elses_number_does_not_end_a_remote_conversation(results):
    honest = "لا أستطيع الاطلاع على سجل أي طالب آخر من هنا."
    question = "كم ساعة تقدر تسجل الطالبة 3456782؟"
    model = Model(says(honest), backend="alibaba")
    assert ask(model, question)["answer"] == honest
    assert "3456782" not in json.dumps(model.sent, ensure_ascii=False)
    # It stays in the conversation, and the next turn works.
    past = [{"role": "user", "content": question}, {"role": "assistant", "content": honest}]
    later = Model(says("العفو!"), backend="alibaba")
    assert ask(later, "شكرا", history=past)["answer"] == "العفو!"
    assert "3456782" not in json.dumps(later.sent, ensure_ascii=False)


@pytest.mark.parametrize("question", ["رقم الطلب 2026123 متى يخلص؟", "هل المكافأة 100000 ريال؟"])
def test_another_long_number_is_nobody(results, question):
    model = Model(says("أهلًا بك، راجع البوابة."))
    assert ask(model, question)["answer"] == "أهلًا بك، راجع البوابة."


def test_the_code_of_a_document_beside_its_name_is_taken_out(results):
    results["policy_lookup"] = {"tool": "policy_lookup", "ok": True, "policies": []}
    says_so = says("القواعد في الدليل الإرشادي (TU_STUDENT_GUIDE_V3_1447) لا تغطي هذا.")
    result = ask(
        Model(calls(("policy_lookup", {"question": "x"})), says_so), "أقدر أدخل شعبة ممتلئة؟"
    )
    assert result["answer"] == "القواعد في الدليل الإرشادي لا تغطي هذا."


def test_the_guide_is_not_spoken_for_without_a_look(results):
    results["policy_lookup"] = {"tool": "policy_lookup", "ok": True, "policies": []}
    from_memory = "لا يوجد في دليل الطالب شرط لاجتياز اختبار معياري قبل التخرج."
    honest = "بحثت في القواعد المعتمدة ولم أجد شرطًا كهذا؛ تأكد من مرشدك الأكاديمي."
    model = Model(says(from_memory), calls(("policy_lookup", {"question": "x"})), says(honest))
    assert ask(model, "هل لازم اختبار معياري؟")["answer"] == honest


def test_where_to_look_is_no_rule(results):
    kind = "أنا معك. راجع التقويم الأكاديمي في موقع الجامعة، ورتب وقتك من الآن."
    assert ask(Model(says(kind)), "أنا خايف من الاختبارات")["answer"] == kind


@pytest.mark.parametrize(
    "kind",
    [
        "Hi! I am your academic adviser. I can guide you with courses and timetables.",
        "لا، مو ممنوع تحس بالقلق، هذا طبيعي.",
        "You are allowed to feel stressed. Take it one step at a time.",
        "You can't add more worry to your plate.",
        "لا يحق لك أن تيأس، أنت قادر.",
        "القسم يتيح لك التواصل مع مرشدك في أي وقت.",
        "النظام لا يسمح لي بالتسجيل بدلاً عنك.",
        "أقدر أكون دليلك في اختيار المواد.",
    ],
)
def test_an_ordinary_answer_is_no_rule(results, kind):
    model = Model(says(kind))
    assert ask(model, "أنا قلقان")["answer"] == kind
    assert len(model.sent) == 1


@pytest.mark.parametrize(
    "rule",
    [
        "لا يمكنك التسجيل في شعبة ممتلئة. النظام الجامعي يمنع ذلك.",
        "النظام يمنع التسجيل في شعبة ممتلئة.",
        "حسب الدليل لا يوجد اختبار معياري.",
        "لا يحق لك الانسحاب الآن.",
        "The university requires a standard test.",
        "You are not allowed to withdraw now.",
        "The student guide says so.",
    ],
)
def test_only_the_line_with_the_rule_is_left_out(results, rule):
    opening = "أنا معك، وسؤالك مهم."
    ending = "اسأل مرشدك الأكاديمي عن ذلك."
    model = Model(*[says(f"{opening}\n{rule}\n{ending}")] * 3)
    answer = ask(model, "أقدر أدخل شعبة ممتلئة؟")["answer"]
    assert opening in answer and ending in answer and rule not in answer


def test_the_limit_of_the_record_is_no_rule_from_memory(results):
    results["get_student_context"] = {
        "tool": "get_student_context",
        "ok": True,
        "registered_credits": 14,
        "maximum_credits": 19,
        "remaining_credits": 5,
    }
    line = "الحد الأعلى المسموح لك 19 ساعة."
    past = [{"role": "user", "content": "كم ساعة عندي؟"}, {"role": "assistant", "content": "14"}]
    assert ask(Model(says(line)), "طيب كم الحد الأعلى؟", history=past)["answer"] == line


@pytest.mark.parametrize(
    "line",
    [
        "يمكنك إضافة 5 ساعات، لأنك مسجل 14 ساعة.",
        "نعم، يمكنك تسجيل 5 ساعات إضافية فوق ساعاتك المسجلة 14.",
        "يمكنك التسجيل من بوابة الجامعة.",
        "ويمكنك حذف هذا من جدولك المقترح.",
    ],
)
def test_what_the_student_can_do_is_no_rule(line):
    assert not thinking._TELLS_A_RULE.search(line)


PAST = [{"role": "user", "content": "وش جدولي؟"}, {"role": "assistant", "content": "عندك مادة."}]
RECORD = {
    "tool": "get_student_context",
    "ok": True,
    "courses": {"passed": ["CS112", "MATH101"], "failed": [], "studying": ["AI221"]},
}


@pytest.mark.parametrize(
    "line",
    [
        "يمكنك تسجيل CS211.",
        "تقدر تسجل CS211 الترم الجاي.",
        "لا يمكنك تسجيل CS211 لأنك لم تجتز MATH101.",
        "You can take CS211 now.",
    ],
)
def test_a_course_is_not_judged_without_a_look(results, line):
    """The record that the server brings to a follow-up says nothing of CS211."""
    results["get_student_context"] = RECORD
    question = "أقدر أسجل CS211؟" if not line.isascii() else "Can I take CS211?"
    result = ask(Model(says(line), says(line)), question, history=PAST)
    assert line not in result["answer"]
    assert "why_course_locked" in {call[0] for call in results["calls"]}


def test_a_course_that_the_server_looked_up_may_be_judged(results):
    results["get_student_context"] = {
        **RECORD,
        "courses": {"passed": ["MATH101"], "failed": [], "studying": ["AI221"]},
    }
    results["why_course_locked"] = {
        "tool": "why_course_locked",
        "ok": True,
        "course_code": "CS211",
        "status": "PREREQUISITE_BLOCKED",
        "prerequisites_satisfied": False,
        "blocked_by": [{"kind": "MISSING_COURSE", "code": "CS112", "own_status": "open"}],
    }
    wrong = "لا يمكنك تسجيل CS211 لأنك لم تجتز MATH101."
    model = Model(says(wrong), says(wrong))
    assert wrong not in ask(model, "أقدر أسجل CS211؟", history=PAST)["answer"]


NOTES = (
    "The user wants me to correct my previous response.\n\n"
    "1. **Wrong term:** Wait, let me re-read the feedback.\n\n"
    "Arabic:\nأهلًا بك، وضعك ممتاز ولا داعي للقلق.\n\nThis addresses all flagged errors."
)


def test_the_notes_of_the_model_never_reach_the_student(results):
    wrong = "أهلًا بك، ركز على مواد هذا الترم.\nلا يمكنك التسجيل في شعبة ممتلئة."
    # As the rewrite: what is right in the first draft is sent.
    answer = ask(Model(says(wrong), says(NOTES)), "كيف أرتب موادي؟")["answer"]
    assert answer == "أهلًا بك، ركز على مواد هذا الترم."
    # As the draft, and again as the rewrite: nothing of it is sent.
    answer = ask(Model(says(NOTES), says(NOTES)), "كيف أرتب موادي؟")["answer"]
    assert "The user" not in answer and "flagged" not in answer and "وضعك ممتاز" not in answer


@pytest.mark.parametrize(
    ("question", "answer", "passes"),
    [
        (
            "كيف أرتب موادي؟",
            "Focus on this term first, plan every week, and ask for help early. " * 2,
            False,
        ),
        (
            "How do I plan?",
            "ركز على هذا الترم أولًا، ورتب أسبوعك، واطلب المساعدة مبكرًا من الجميع. " * 2,
            False,
        ),
        (
            "جاوبني بالإنجليزي: كيف أرتب موادي؟",
            "Focus on this term first and plan every week early. " * 2,
            True,
        ),
        (
            "كيف أرتب موادي؟",
            "ابدأ بمقرر Data Structures & Algorithms ثم Operating Systems، ورتب أسبوعك من الآن.",
            True,
        ),
        ("كيف أرتب موادي؟", "Good luck!", True),
        (
            "وش باقي لي؟",
            "المقررات المتبقية لك:\n- CS211: Object Oriented Programming\n- CS323: Operating Systems"
            "\n- CS372: Database Systems\n- IS463: Web Services Based Business Solutions",
            True,
        ),
        (
            "كيف أرتب موادي؟",
            "حسنا، سأعيد كتابة الإجابة بعد تصحيح السطر الخاطئ.\nابدأ بالأصعب.",
            False,
        ),
        ("كيف أرتب موادي؟", "إليك الإجابة المصححة:\nابدأ بالأصعب.", False),
        ("كيف أرتب موادي؟", "تم تصحيح الأسطر.\nابدأ بالأصعب.", False),
        ("Help me plan", "Let me fix the lines that were flagged.\nStart with the hardest.", False),
        ("Help me plan", "Wait, do not drop it yet.", True),
        (
            "Help me plan",
            "The feedback from your instructor matters. Ask the user support desk.",
            True,
        ),
        ("كيف أرتب موادي؟", "Sorry about my previous response.", False),
        (
            "Help me plan",
            "Let me check your plan with you, and wait for the list of the term.",
            True,
        ),
    ],
)
def test_an_answer_is_for_the_student_and_in_their_language(question, answer, passes):
    assert (thinking._not_for_the_student(answer, question, first=True) == "") is passes


def test_an_earlier_answer_may_be_corrected_later_in_the_chat():
    text = "Sorry, my previous answer was wrong."
    assert thinking._not_for_the_student(text, "Are you sure?", first=False) == ""


def test_many_courses_of_one_line_are_looked_up_in_turns(results, monkeypatch):
    """Three at a time: the fourth has to have its turn too."""
    results["get_student_context"] = RECORD
    asked: list[str] = []

    def execute(name, arguments, *, principal, context=None):
        if name == "why_course_locked":
            asked.append(arguments["course_code"])
            return {
                "tool": name,
                "ok": True,
                "course_code": arguments["course_code"],
                "status": "open",
                "prerequisites_satisfied": True,
            }
        return json.loads(json.dumps(results.get(name, {"tool": name, "ok": False})))

    monkeypatch.setattr("core.services.student_advisor_v2.execute_student_v2_tool", execute)
    line = "تقدر تسجل CS211 و CS285 و CS340 و CS372."
    ask(Model(says(line), says(line)), "وش أقدر أسجل؟", history=PAST)
    assert {"CS211", "CS285", "CS340", "CS372"} <= set(asked)
