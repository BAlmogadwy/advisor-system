"""What the server says to the two timetable workspace pages has its Arabic in the page.

The server answers with English sentences and codes, and stores them so. On the Arabic page
each is shown in Arabic, by its exact text (SERVER_SAID_AR and SERVER_SAID_PATTERNS_AR in
static/js/timetable-said.js, which the split view and the classic page both load). A sentence
reworded or added in a service would come out in English there, and nothing else would notice.
So this test collects from the source what a page can be told, and asks the page. The repair panel's texts are in
tests/test_timetable_repair_arabic.py.

That no other English is left on any screen is what the suites run here check.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest
from django.urls import URLPattern, get_resolver

from core.models import PlannerJob
from core.services.timetable_cross_board_checks import _warning
from core.services.timetable_optimizer_v2 import ALL_STRATEGIES
from core.services.timetable_quality import evaluate_timetable_quality
from core.services.timetable_stage_telemetry import STAGE_KEYS
from tests.repair_panel_support import ROOT, in_node
from tests.server_texts_support import SENTENCE, Speaker, not_arabic, texts

PAGES = (
    "static/js/page-timetable-workspace.js",
    "static/js/page-timetable-workspace-split.js",
    "static/js/timetable-own-time.js",
    "static/js/timetable-teacher-change.js",
    "static/js/timetable-course-editor.js",
    "static/js/timetable-departments.js",
    "core/templates/core/timetable_workspace.html",
    "core/templates/core/timetable_workspace_split.html",
)
SUITES = (
    "tests/frontend/timetable-split-boards-arabic.test.cjs",
    "tests/frontend/timetable-split-panels-arabic.test.cjs",
    "tests/frontend/timetable-classic-arabic.test.cjs",
)

SAMPLES: dict[str, str | tuple[str, ...]] = {
    "label": "Term 2",
    "course_code": "CS112",
    "code": "CS112",
    "english_code": "ENG101",
    "section": "S1",
    "room": "LIB830",
    "instructor": "Dr. X",
    "name": "Dr. X",
    "day": "SUN",
    "start": "09:00",
    "start_time": "09:00",
    "end": "10:15",
    "end_time": "10:15",
    "shape.label": "2 × 100 min",
    "mismatch.shape.label": "2 × 100 min",
    "lengths": "75 + 75",
    "shown": ("4", "unknown"),
}
PAGE = Speaker(says=SENTENCE, samples=SAMPLES)


def _page(samples: dict[str, str | tuple[str, ...]] | None = None, **limits: str) -> Speaker:
    """The page's own speaker, without the functions (`silent`) or names given."""
    sets = {name: frozenset(value.split()) for name, value in limits.items()}
    return PAGE._replace(samples=SAMPLES | (samples or {}), **sets)


#: Views that neither page asks (test_the_pages_never_ask_the_views_left_out).
UNASKED = """
    tw_slot_template_create_view tw_repair_simulate_view tw_repair_run_detail_view
    tw_repair_candidate_detail_view tw_repair_job_submit_view tw_repair_job_recover_stale_view
    tw_repair_job_list_view tw_repair_job_poll_view tw_repair_job_result_view
    tw_repair_job_cancel_view tw_repair_job_retry_view
"""

SPEAKERS = {
    # A label in use and an incomplete pattern: the page says these two by their codes.
    "core/services/timetable_workspace.py": _page(
        {"window['label']": ("Online 1", "Term 2")}, silent="__init__", names="badge slots"
    ),
    "core/services/timetable_quality.py": PAGE,
    "core/services/board_ownership.py": PAGE,
    "core/services/timetable_solver.py": _page(functions="persist_solver_result"),
    "core/services/timetable_section_policy.py": PAGE,
    "core/services/timetable_edit_values.py": _page({"name": ("start", "end")}, silent="not_an_id"),
    "core/services/timetable_own_times.py": PAGE,
    "core/services/timetable_teacher_change.py": _page(silent="_name"),  # "CS112 M2"
    "core/services/timetable_scenario_copy.py": _page(names="suffix"),  # of a name
    "core/services/timetable_meeting_shape.py": _page(names="name"),
    "core/services/timetable_run_seed.py": PAGE,
    "core/services/timetable_mutation_guard.py": PAGE,
    "core/services/request_lanes.py": PAGE,
    "core/services/planner_job_runner.py": _page(
        {
            "reason": ("the server restarted", "the solver was busy"),
            "unstarted": ("the planner process failed", "the server restarted"),
        },
        names="reason unstarted",
        silent="_error_message",
    ),
    # Why a stage was left out stays in the stored result.
    "core/services/timetable_v2_runner.py": _page(
        names="reason", silent="_second_try _english_bundle_tries"
    ),
    "core/services/timetable_optimizer_v2.py": _page(
        {"key[0]": "ENG101::ENGLISH LANGUAGE"}, silent="build_section_states_for_scenario"
    ),
    "core/services/timetable_optimisation_policy.py": _page(
        {"label": ("working days", "idle minutes")}, names="label="
    ),
    "core/services/elective_validation.py": PAGE,
    "core/services/access/write_guard.py": _page(names="share"),  # SQL
    "core/timetable_workspace_views.py": _page(
        # An export that failed and an English section without a pattern are answered in
        # the page's language there.
        names="Content-Disposition EXPORT_FAILED_MESSAGE"
        " student_blockers student_outcomes move_suggestions best_seating",
        # The report of a run opens in a window of its own; of the other three the page
        # says only that they failed (`_quiet`).
        silent=f"{UNASKED} _require_repair_worker _incomplete_english_refusal"
        " tw_repair_run_report_view tw_repair_candidate_approve_view"
        " tw_repair_candidate_apply_view tw_repair_run_rollback_view",
    ),
    # The card of a run asks these itself.
    "core/planner_job_views.py": _page(
        functions="_flag_off_404 _deny_unless_general_advisor planner_job_poll"
        " planner_job_result planner_job_cancel"
    ),
    "core/db_admin_views.py": _page(
        functions="elective_catalogue_list_view elective_mapping_list_view"
        " elective_mapping_set_view elective_placeholders_view"
    ),
    "core/authz.py": PAGE,
    "core/middleware.py": PAGE,
    "scheduler/bridge.py": _page(silent="declared_grid_for"),
    "scheduler/solve.py": _page(
        {"released": "Dr. X, Dr. X"},
        names="because released_because notes=",
        silent="reason_to_discard_gap_pass",
    ),
    "scheduler/intake.py": _page({"gender": "M", "program_set": "['AI', 'DS']"}),
    "scheduler/time_rules.py": _page(
        {"parts": "Dr. X: CS112 S1, CS163 S1; Dr. X: ENG101 S2"}, names="sections"
    ),
}

#: Refusals of a request that is not whole, or that the page or its view stops before.
UNSENT = """
course_code is required
term_section_id and max_students are required.
term_section_id, seen and teacher_id (or back) are required.
board_id and term_section_id are required.
board_id and one to 200 assignments, each a distinct term_section_id, are required.
course_code, course_key, and section_label are required.
Each planned meeting needs day, start_time, and end_time.
7 is not a meeting. Each one needs day, start_time and end_time.
required_meetings must be at least 1.
meetings must be an array containing the complete English section pattern.
placements must be an array of section history snapshots.
mappings must be an explicit array
each mapping needs placeholder_code and course_code strings
Invalid JSON payload
JSON body must be an object
This is no state a class had.
use_programme_default must be true or false.
Send meeting_pattern or use_programme_default, not both.
expected_meeting_pattern goes with use_programme_default.
meeting_pattern is required ("" for the credit default).
slot_config must be an array
board_id, course_code, section_label, and at least one meeting are required
board_id, term_section_id, day, start_time, end_time are required
day, start_time and end_time are required
pattern_id is required
placement_id is required
placement_id must be an integer
blocked_student_ids must be an array
blocked_requests must be an array
day and start are required
day must be one of 7
scope must be day or period
blocked must be true or false
avoid_late_classes must be true or false
gender must be M or F — a snapshot is single-gender (D1)
at least one programme is required
portfolio requires at least one seed
cannot choose from an empty portfolio
idle_band must be nonnegative
confirmation_seconds must be nonnegative
""".strip().splitlines()
#: No text of its own: part of a sentence or of its details, and data.
PARTS = ["section label", "SUN 09:00", "COOPERATIVE TRAINING"]


def _said() -> dict[str, str]:
    said: dict[str, str] = {}
    for path, speaker in SPEAKERS.items():
        said |= texts(path, speaker)
    for text in (*UNSENT, *PARTS):
        assert said.pop(text, None), f"no service says {text!r} any more: take it off the list"
    # The two warnings that compare boards name what they mean in one line.
    checks = "core/services/timetable_cross_board_checks.py"
    for what, one in (
        (
            "section",
            "CS112 S1 (Term 2: SUN 09:00-10:15, TUE 09:00-10:15 / Term 4: SUN 13:00-14:15)",
        ),
        ("meetings", "LIB830 SUN 09:00-10:15 (CS112 S1 on Term 2, CS163 S1 on Term 4 + Term 6)"),
    ):
        heads = [text for text in texts(checks, PAGE) if text.startswith(f"7 {what}")]
        assert heads, f"the warning about {what} was not found in {checks}"
        for head in heads:
            for more in (0, 3):
                warning = _warning("", head, count=7, examples=[], named=[one, one], more=more)
                said[warning.text] = checks
    # A failure of the engine itself, as a run stores it with its last lines.
    for failed in (
        "IncompletePolicyPattern: English section requires a complete weekly pattern",
        "KeyError: 17",
    ):
        said[f"{failed}\n...\n  x"] = "core/services/planner_job_runner.py"
    return said


def test_the_arabic_page_says_in_arabic_what_the_server_says() -> None:
    said = _said()
    assert len(said) > 250, "the server's texts were not found"
    answers = in_node(
        "const { serverSaid } = panel.load('ar'); return given.map(serverSaid);", [*said]
    )
    english = not_arabic(said, answers)
    assert not english, "give each its Arabic in SERVER_SAID_AR, or say why it is not shown"


def test_a_name_is_never_taken_for_a_word_of_the_server() -> None:
    """A board called F is not the women's side: a name in a sentence stays as it is."""
    a_name = re.compile(r"Term 2|Dr\. X")  # as SAMPLES has it
    named = [a_name.sub("Qq", text) for text in _said() if a_name.search(text)]
    assert len(named) > 20, "the sentences with a name in them were not found"
    named.append("Qq: CS112-S1 / CS163-S1")  # a teacher's classes: no word of the server in it
    words = ("Qq", "F", "lab", "morning")
    answers = in_node(
        "const { serverSaid } = panel.load('ar'); return given.map(serverSaid);",
        [text.replace("Qq", word) for word in words for text in named],
    )
    for i, word in enumerate(words):
        said = answers[i * len(named) : (i + 1) * len(named)]
        assert said == [answer.replace("Qq", word) for answer in answers[: len(named)]]


def _codes() -> set[str]:
    """States, stages, ways to build and parts of the quality: codes in small letters."""
    bridge = (ROOT / "scheduler/bridge.py").read_text(encoding="utf-8")
    stages = set(re.findall(r"progress\(\"(\w+)\"\)", bridge))
    assert stages, "the new engine's stages were not found"
    parts = evaluate_timetable_quality([])["components"]
    return {*stages, *STAGE_KEYS, *ALL_STRATEGIES, *parts, "draft", "published"} | {
        value for value, _label in PlannerJob.STATUS_CHOICES
    }


def test_the_arabic_page_says_the_server_s_codes_in_arabic() -> None:
    codes = dict.fromkeys(sorted(_codes()), "a code")
    answers = in_node(
        "const { serverSaid } = panel.load('ar'); return given.map(serverSaid);", [*codes]
    )
    assert not not_arabic(codes, answers)


def test_a_time_s_badge_is_said_in_arabic() -> None:
    badges = {
        text: at
        for path, functions in (
            ("core/services/timetable_workspace.py", frozenset()),
            ("core/services/timetable_move_outcome.py", frozenset({"outcome_badge"})),
        )
        for text, at in texts(path, PAGE._replace(says=r"[A-Z+\d].*", functions=functions)).items()
        if functions or at.endswith(" badge")
    }
    assert {"Least bad", "No change", "+7 clash"} <= badges.keys()
    answers = in_node("const { badge } = panel.load('ar'); return given.map(badge);", [*badges])
    assert not not_arabic(badges, answers)


def test_the_pages_never_ask_the_views_left_out() -> None:
    """The refusals of these views have no Arabic in the pages: they must not ask them."""
    page = "".join((ROOT / path).read_text(encoding="utf-8") for path in PAGES)
    routes = {
        pattern.callback.__name__: str(pattern.pattern)
        for pattern in get_resolver("core.urls").url_patterns
        if isinstance(pattern, URLPattern)
    }
    for view in UNASKED.split():
        address = r"[^/`'\"]+".join(map(re.escape, re.split(r"<[^>]+>", "/" + routes[view])))
        assert not re.search(f"{address}[`'\"?$]", page), f"{view} has no Arabic in the pages"


@pytest.mark.parametrize("suite", SUITES)
def test_no_screen_of_the_arabic_page_is_left_in_english(suite: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("The split page's screens require Node.js")
    result = subprocess.run(
        [node, "--test", "--test-reporter=tap", suite],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    if "Cannot find module 'jsdom'" in result.stdout + result.stderr:
        pytest.skip("The split page's screens require the locked npm ci dependencies")
    assert result.returncode == 0, result.stdout + result.stderr
