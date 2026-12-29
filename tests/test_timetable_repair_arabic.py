"""What the repair services say to the split page's panel has its Arabic in the page.

The services answer with codes and English sentences, and store them so. On the Arabic
page the panel says each in Arabic, by its exact text (REPAIR_SAID_AR and
REPAIR_SAID_PATTERNS_AR in static/js/timetable-said.js). A sentence
reworded or added in a service would come out in English there, and nothing else would
notice. So this test collects from the source what the services can say, and asks the page.

A new text counts by itself. One that the panel does not draw is left out by the name it
is given in the answer (NAMES), or by the function that says it (FUNCTIONS). A code in
small letters looks like any key of an answer: it counts where a name of STATES holds it.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

from core.models import (
    TimetableRepairApproval,
    TimetableRepairCandidate,
    TimetableRepairGlobalPlan,
    TimetableRepairGlobalPlanItem,
    TimetableRepairRun,
    TimetableRepairStudentChange,
)
from core.services.timetable_repair_eligibility import (
    GRADUATION_STATUS_MARKERS,
    PROTECTED_STATUS_MARKERS,
    classify_repair_student_policy,
)
from tests.repair_panel_support import ROOT, in_node
from tests.server_texts_support import CODE, SENTENCE, Speaker, not_arabic, texts

#: Parts of the answers that the panel does not draw.
NAMES = frozenset(
    "capacity_policy coverage_notes detail headline mode_summary next_phase notes"
    " operator_action operator_guidance policy search_policy status_text"
    " tier_1 tier_2 tier_3 tier_4 tier_5 tier_6 tier_7"
    " MOVE_SCOPE_SINGLE_SESSION MOVE_SCOPE_ALL_SESSIONS MOVE_SCOPE_LECTURES_ONLY".split()
)
FUNCTIONS = frozenset(
    # Refusals of which the page says only that the action failed
    "__init__ repair_run_report rollback_repair_run"
    " approve_global_repair_plan apply_global_repair_plan rollback_global_repair_plan"
    # The plan shows how many searches failed, and an item's own note
    " _claim_global_plan_step _global_plan_trial_apply"
    # The scan's own choice, the inner steps, and settings
    " _simulation_batch_nonselection_skip _simulation_batch_plan simulate_timetable_repair_scope"
    " _simulation_batch_greedy_selection _run_global_plan_step _release_saved_seating"
    " _repair_planning_scope _repair_candidate_worker_plan _running_under_pytest".split()
)
#: What holds a code in small letters that the panel draws. "strategy" does so in three of
#: some twenty places: the DOM test has those.
STATES = frozenset(
    "status solver_status solver_strategy reason failure_reason skipped_reason name check_name"
    " source sense risk_level priority mobility_policy candidate_loop_mode".split()
)
#: Codes under these names that it does not draw: whose demand was read, why a seating was
#: not written, the last criteria of the rank, and a course that was asked for besides.
SILENT = frozenset(
    "current_assignment_evaluator current_assignment_unresolved explicit_or_scenario_demand"
    " trial_apply candidate_used_persistent_assignment_source persistent_assignments_already_exist"
    " day start_time requested_course_not_selected".split()
)
#: A value of a sentence for which a number does not do.
SAMPLES = {"counts": "3 feasible / 79 candidates"}
PANEL = Speaker(silent=FUNCTIONS, names=NAMES, states=STATES, samples=SAMPLES)
SPEAKERS = {
    "core/services/timetable_repair.py": PANEL,
    "core/services/timetable_repair_h15.py": PANEL,
    # The panel names the reason of a section that does not suit a student by its code.
    "core/services/timetable_repair_eligibility.py": PANEL._replace(says=CODE),
    "core/services/timetable_section_policy.py": PANEL._replace(
        functions=frozenset(
            {"assert_policy_rows", "assert_policy_placement_rows", "assert_pattern_available"}
        )
    ),
    # Why a whole-board plan could not be built.
    "core/timetable_workspace_views.py": PANEL._replace(
        says=SENTENCE,
        functions=frozenset(
            {"tw_repair_global_plan_create_view", "tw_repair_global_plan_advance_view"}
        ),
        states=frozenset(),
    ),
}


def _events() -> Iterator[str]:
    """What the timeline of a run shows: its log and its approvals."""
    for status, _label in TimetableRepairApproval._meta.get_field("status").choices:
        yield f"repair_approval_{status}"
    source = (ROOT / "core/services/timetable_repair.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "_log":
            yield ast.literal_eval(node.args[2])


def _states() -> Iterator[str]:
    """The states a run is stored with, and the groups a student can be in."""
    for status in ("", *PROTECTED_STATUS_MARKERS, *GRADUATION_STATUS_MARKERS):
        yield classify_repair_student_policy(status=status)[0]
    for model, field in (
        (TimetableRepairRun, "status"),
        (TimetableRepairCandidate, "status"),
        (TimetableRepairStudentChange, "change_type"),
        (TimetableRepairApproval, "status"),
        (TimetableRepairGlobalPlan, "status"),
        (TimetableRepairGlobalPlanItem, "status"),
    ):
        yield from (str(value) for value, _label in model._meta.get_field(field).choices)


def test_the_arabic_page_says_in_arabic_what_the_repair_services_say() -> None:
    said = dict.fromkeys([*_events(), *_states()], "a run's timeline or state")
    for path, speaker in SPEAKERS.items():
        said |= {text: at for text, at in texts(path, speaker).items() if text not in SILENT}
    assert len(said) > 300, "the services' texts were not found"
    answers = in_node(
        "const { w } = panel.load('ar'); return given.map(text => w.TimetableSaid.repairSaid(text));",
        [*said],
    )
    english = not_arabic(said, answers)
    assert not english, "give each its Arabic in REPAIR_SAID_AR, or say why it is not drawn"
