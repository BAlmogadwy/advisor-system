"""
core/services/timetable_per_plan_export.py
Per-plan XLSX export for the Timetable Workspace.

Where ``timetable_export.export_scenario_xlsx`` produces a single workbook
organised by **board nominal_term** (the "as-planned" sittings shared across
programs), this module produces **one workbook per program** organised by
**plan term** (``ProgrammeRequirement.programme_term``).

A scenario whose boards target ``program="DS,AI,AI2,DS2"`` therefore yields
four files (DS / AI / AI2 / DS2).  Each file shows that program's plan
courses laid out under their plan terms, regardless of which board the
planner actually placed them on — so a course like ``AI113`` (DS2 plan
term=5) appearing on the scenario's "Term 3" board still lands in the DS2
file's "Term 5" sheet.

The two outputs are complementary: the planner-facing combined export keeps
the board-as-sitting view, and this per-plan export gives each cohort an
auditable view of their own term-by-term week.

A term sheet shows the level's STUDENT GROUPS, counted the department's way
(owner 2026-12-22, :mod:`timetable_student_groups`): the regular students over
the smallest section limit, each group one week with a section of every course
(drawn by :mod:`timetable_group_sheet`). The groups are the regular students'
demand, never who is seated, so a group may use a section that seats none of
the programme's students.

Who actually sits in each section (owner 2026-10-21) decides the rest of the
file. The seating is the plan lens's, the evaluator with the "mainly for
programme" marks, read once per export (:func:`classify_course_sections`). A
section seating some of the programme's students that none of its groups uses
follows the groups, each cell counting them; one seating none of them, and in
no group, is not in its file.

A timetable that stores no student demand has no groups to count. Its sheets
pack the sections by time (:func:`_time_fit_groups`): a programme's MAIN groups
hold the sections mostly for it, one of every course each, and the sections
mostly for other programmes that still seat some of its students follow in
their own "Other sections with ..." block.

Returns a path to a ``.zip`` archive when the scenario spans multiple
programs, or a single ``.xlsx`` when it spans only one.

Public API
----------
* :func:`export_scenario_per_plan` — main entry point used by the view.
"""

from __future__ import annotations

import logging
import re
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.models import (
    DeliveryBoard,
    ProgrammeRequirement,
    ScenarioSectionBudget,
    SectionPlacement,
    Student,
    TermSectionMeeting,
    TimetableScenario,
)
from core.services.course_identity import display_course_label
from core.services.natural_order import natural_key
from core.services.timetable_autoplace import DEFAULT_LAB_SLOTS, DEFAULT_SLOTS
from core.services.timetable_course_policy import get_course_meeting_policy
from core.services.timetable_demand import load_scenario_course_demands
from core.services.timetable_meeting_shape import shape_for
from core.services.timetable_plan_lens import build_scenario_plan_lens

# The programme roles, their plan terms and the course-key helpers moved to
# timetable_programme_view (6b), one rule for this export and the workspace's
# programme lens. Every moved name is still importable from here.
from core.services.timetable_programme_view import (
    MAIN_SECTION_SHARE as MAIN_SECTION_SHARE,
)
from core.services.timetable_programme_view import (
    ROLE_MAIN,
    ROLE_MIXED,
    ROLE_OTHER,
    ROLE_OUTSIDE,
    SectionSeat,
    _budget_course_key,
    _course_code_from_key,
    _norm,
    _placement_plan_term,
    _requirement_course_key,
    _section_passes_search,
    _term_section_course_key,
    _upper,
    get_scenario_programs,
    programme_context,
    programme_placement_roles,
    scenario_course_keys,
)
from core.services.timetable_programme_view import (
    _classify_placement_term as _classify_placement_term,
)
from core.services.timetable_programme_view import (
    _course_key_from_values as _course_key_from_values,
)
from core.services.timetable_programme_view import _lens_seating as _lens_seating
from core.services.timetable_programme_view import (
    _section_allocated_to_plan as _section_allocated_to_plan,
)
from core.services.timetable_programme_view import (
    _section_matches_plan_filter as _section_matches_plan_filter,
)
from core.services.timetable_programme_view import (
    classify_course_sections as classify_course_sections,
)
from core.services.timetable_programme_view import (
    get_plan_elective_terms as get_plan_elective_terms,
)
from core.services.timetable_programme_view import get_plan_term_map as get_plan_term_map
from core.services.timetable_student_groups import GroupPlan, scenario_groups

logger = logging.getLogger(__name__)

DAY_LABELS = ["SUN", "MON", "TUE", "WED", "THU"]
DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]
DAY_NAME_BY_CODE = dict(zip(DAY_LABELS, DAY_NAMES, strict=True))

COURSE_COLORS = [
    "D4E6F1",
    "D5F5E3",
    "FADBD8",
    "FCF3CF",
    "D7BDE2",
    "A9DFBF",
    "F9E79F",
    "AED6F1",
    "F5CBA7",
    "A3E4D7",
    "E8DAEF",
    "FDEBD0",
    "ABB2B9",
    "A2D9CE",
    "F5B7B1",
    "D6DBDF",
    "ABEBC6",
    "FAD7A0",
    "D2B4DE",
    "AEB6BF",
]


class PerPlanExportRefused(RuntimeError):
    """A refusal the user can act on: its words in English (``str``) and in
    Arabic (``ar``). The export view answers in the page's language; a
    ``RuntimeError`` still, so every caller that caught one still does."""

    def __init__(self, message: str, *, ar: str) -> None:
        super().__init__(message)
        self.ar = ar


def _slugify(value: str) -> str:
    """Filesystem-safe slug for filenames (preserves commas-as-underscores)."""
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return s or "scenario"


@dataclass(frozen=True)
class ExportFilter:
    """Normalized filter passed from the timetable workspace search box."""

    original: str = ""
    program_tokens: frozenset[str] = frozenset()
    text_tokens: tuple[str, ...] = ()
    shared_only: bool = False


def _name_from_key(course_key: str) -> str:
    if "::" not in course_key:
        return _course_code_from_key(course_key)
    return course_key.split("::", 1)[1].replace("_", " ").strip()


def _course_display_name(course_key: str, course_names: dict[str, str]) -> str:
    return (
        course_names.get(course_key)
        or _name_from_key(course_key)
        or _course_code_from_key(course_key)
    )


def _course_search_text(course_key: str, course_names: dict[str, str]) -> str:
    name = _course_display_name(course_key, course_names)
    return " ".join(
        part
        for part in [
            course_key,
            course_key.replace("::", " "),
            _course_code_from_key(course_key),
            name,
            display_course_label(_course_code_from_key(course_key), name),
        ]
        if part
    ).upper()


def _matches_text_tokens(tokens: tuple[str, ...], text: str) -> bool:
    if not tokens:
        return True
    haystack = _upper(text)
    return all(token in haystack for token in tokens)


def _build_export_filter(search: object | None, programs: list[str]) -> ExportFilter:
    raw = _norm(search)
    if not raw:
        return ExportFilter()
    program_set = {_upper(program) for program in programs}
    program_tokens: set[str] = set()
    text_tokens: list[str] = []
    shared_only = False
    for token in re.split(r"\s+", raw.upper()):
        token = token.strip()
        if not token:
            continue
        if token == "SHARED":  # nosec B105 — search-filter sentinel, not a secret
            shared_only = True
        elif token in program_set:
            program_tokens.add(token)
        else:
            text_tokens.append(token)
    return ExportFilter(
        original=raw,
        program_tokens=frozenset(program_tokens),
        text_tokens=tuple(text_tokens),
        shared_only=shared_only,
    )


def _seat_note(seat: SectionSeat | None, program: str) -> str:
    """The last line of a section's cell: who it seats, unless it is main."""
    if seat is None or seat.role == ROLE_MAIN:
        return ""
    count = f"{program}: {seat.programme_count} of {seat.total}"
    return f"mixed · {count}" if seat.role == ROLE_MIXED else count


def _time_fit_groups(
    course_options: dict[str, list[tuple[Any, int]]], *, repeat: bool
) -> list[list[Any]]:
    """Pack each course's sections into groups by least time overlap.

    ``course_options`` maps a course to its ``(representative placement,
    time mask)`` sections in grid order. One group per section of the course
    with the most; the courses with most sections go first, each taking its
    unused section that overlaps the group so far least (the lowest index on a
    tie). With ``repeat`` a course whose sections are all used reuses its least
    overlapping one, so every group holds every course (R3: each main group is
    a complete timetable for the cohort); without it the course sits out.
    """
    count = max((len(options) for options in course_options.values()), default=0)
    order = sorted(course_options, key=lambda code: -len(course_options[code]))
    used: dict[str, set[int]] = defaultdict(set)
    groups: list[list[Any]] = []
    for _ in range(count):
        mask = 0
        group: list[Any] = []
        for code in order:
            options = course_options[code]
            free = [idx for idx in range(len(options)) if idx not in used[code]]
            if not free and repeat:
                free = list(range(len(options)))
            if not free:
                continue
            overlaps = {idx: bin(mask & options[idx][1]).count("1") for idx in free}
            best = min(free, key=overlaps.__getitem__)
            group.append(options[best][0])
            mask |= options[best][1]
            used[code].add(best)
        groups.append(group)
    return groups


def _plan_lens_course_payload(plan_lens: dict[str, Any], course_key: str) -> dict[str, Any] | None:
    """Return the Plan Lens course payload without collapsing duplicate codes."""
    courses = plan_lens.get("courses") or {}
    if course_key in courses and isinstance(courses[course_key], dict):
        return courses[course_key]

    # Legacy fallback only when the visible code is unambiguous. This keeps
    # CS111::PROGRAMMING_I distinct from other CS111 identities.
    code = _course_code_from_key(course_key)
    matches = [
        payload
        for key, payload in courses.items()
        if _course_code_from_key(str(key)) == code and isinstance(payload, dict)
    ]
    return matches[0] if len(matches) == 1 else None


def _plan_lens_program_demand(
    *,
    plan_lens: dict[str, Any],
    course_key: str,
    program: str,
    fallback: int,
) -> int:
    course_lens = _plan_lens_course_payload(plan_lens, course_key)
    if not course_lens:
        return int(fallback or 0)
    plans = course_lens.get("plans") or {}
    program_key = _upper(program)
    for plan, value in plans.items():
        if _upper(plan) == program_key:
            try:
                return int(value or 0)
            except (TypeError, ValueError):
                return 0
    return 0


def _plan_lens_visible_section_count(
    *,
    plan_lens: dict[str, Any],
    course_key: str,
    program: str,
    export_filter: ExportFilter,
    fallback: int,
) -> int:
    """Count sections allocated to this program in the Plan Lens.

    Shared sections count for a program only when that program is one of the
    shared contributors. Unallocated/extra sections are deliberately excluded
    from the per-plan count, because the workbook is meant to read as if the
    scenario were filtered to that plan.
    """
    sections = plan_lens.get("sections") or {}
    if not sections:
        return int(fallback or 0)

    program_key = _upper(program)
    count = 0
    saw_course = False
    for _raw_id, section_lens in sections.items():
        if not isinstance(section_lens, dict):
            continue
        if _norm(section_lens.get("course_key")) != course_key:
            continue
        saw_course = True
        if not _section_passes_search(_raw_id, plan_lens, export_filter.shared_only):
            continue
        filter_plans = {_upper(plan) for plan in section_lens.get("filter_plans") or []}
        if program_key in filter_plans:
            count += 1

    if saw_course:
        return count
    return int(fallback or 0)


def _placement_search_text(
    placement: SectionPlacement,
    course_key: str,
    course_names: dict[str, str],
) -> str:
    section = placement.term_section
    parts = [
        _course_search_text(course_key, course_names),
        getattr(section, "section", ""),
        placement.day,
        placement.start_time,
        placement.end_time,
        placement.room,
    ]
    return " ".join(str(part) for part in parts if part).upper()


def _section_cell_label(section, duplicate_course_codes: set[str]) -> str:
    if not section:
        return "?"
    text = f"{section.course_code} {section.section}"
    if _upper(section.course_code) in duplicate_course_codes and _norm(section.course_name):
        text += f"\n{section.course_name}"
    return text


def _student_groups(scenario: TimetableScenario) -> GroupPlan | None:
    """The timetable's student groups; ``None`` when it stores no student
    demand, or when they cannot be planned (logged): an export never fails for
    its groups, its sheets pack by time instead."""
    try:
        plan = scenario_groups(scenario)
    except Exception:
        logger.exception("The student groups of scenario %s could not be planned", scenario.id)
        return None
    return plan if plan.known else None


def _each_meeting_once(
    placements: list[SectionPlacement], term_num: int, board_terms: dict[int, int]
) -> list[SectionPlacement]:
    """A section placed on two boards meets once: the row of this term's board
    when it has one there. The order given is kept."""
    kept: dict[tuple, int] = {}
    for p in sorted(placements, key=lambda p: board_terms.get(p.board_id) != term_num):
        kept.setdefault((p.term_section_id, _upper(p.day)[:3], p.start_time, p.end_time), p.id)
    ids = set(kept.values())
    return [p for p in placements if p.id in ids]


def export_scenario_per_plan(
    scenario_id: int,
    *,
    search: object | None = None,
) -> tuple[Path, str, bool]:
    """Build per-program XLSX files for a scenario.

    Parameters
    ----------
    scenario_id : int
        The :class:`TimetableScenario` to export.

    Returns
    -------
    (Path, str, bool)
        ``(output_path, suggested_filename, is_zip)``.  ``is_zip`` is
        ``True`` when more than one program was found and files were bundled
        into a zip archive; ``False`` when a single ``.xlsx`` is returned
        directly.

    Raises
    ------
    RuntimeError
        If ``openpyxl`` is not installed; ``PerPlanExportRefused`` (a
        ``RuntimeError``) if no programs are found or the filter matches none.
    TimetableScenario.DoesNotExist
        If the scenario id is invalid.
    """
    try:
        from openpyxl import Workbook  # noqa: F401  (import probe)
    except ImportError as exc:
        raise RuntimeError("openpyxl is required for XLSX export") from exc

    scenario = TimetableScenario.objects.get(id=scenario_id)
    programs = get_scenario_programs(scenario)
    if not programs:
        raise PerPlanExportRefused(
            "Scenario has no boards with a configured program",
            ar="لا توجد في هذا السيناريو لوحة مرتبطة ببرنامج.",
        )

    export_filter = _build_export_filter(search, programs)
    selected_programs = [
        program
        for program in programs
        if not export_filter.program_tokens or _upper(program) in export_filter.program_tokens
    ]
    if not selected_programs:
        raise PerPlanExportRefused(
            "The export filter did not match any scenario program",
            ar="لم يطابق مرشّح التصدير أي برنامج في هذا السيناريو.",
        )

    plan_lens = build_scenario_plan_lens(scenario_id)
    student_groups = _student_groups(scenario)
    from core.services.timetable_export import export_section_teachers

    # One read for every program; the sections it could not name go on each
    # workbook's first sheet (their teachers are missing from its Instructors
    # sheet, which covers the whole scenario).
    teachers, unknown_teachers = export_section_teachers(scenario_id)
    safe_name = _slugify(scenario.name)
    filter_suffix = (
        f"__filtered_{_slugify(export_filter.original)}" if export_filter.original else ""
    )

    course_keys = scenario_course_keys(scenario)

    workbook_paths: list[tuple[str, Path]] = []  # (filename, on-disk path)
    for prog in selected_programs:
        plan_map, elective_terms, elective_fills = programme_context(prog, scenario, course_keys)
        wb_path = _build_program_workbook(
            scenario,
            prog,
            plan_map,
            plan_lens=plan_lens,
            export_filter=export_filter,
            elective_fills=elective_fills,
            elective_terms=elective_terms,
            teachers=teachers,
            unknown_teachers=unknown_teachers,
            student_groups=student_groups,
        )
        filename = f"{_slugify(prog)}.xlsx"
        workbook_paths.append((filename, wb_path))

    if len(workbook_paths) == 1:
        only_filename, only_path = workbook_paths[0]
        return only_path, only_filename, False

    # Bundle into a zip
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    tmp.close()
    zip_path = Path(tmp.name)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for filename, path in workbook_paths:
            zf.write(path, arcname=filename)

    # Clean up individual workbook tempfiles after they're inside the zip
    for _, path in workbook_paths:
        try:
            path.unlink()
        except OSError:
            pass

    suggested = f"{safe_name}{filter_suffix}__per_plan.zip"
    return zip_path, suggested, True


# ── workbook builder ─────────────────────────────────────────────────────────


def _build_program_workbook(
    scenario: TimetableScenario,
    program: str,
    plan_map: dict[str, int],
    *,
    plan_lens: dict[str, Any],
    export_filter: ExportFilter,
    elective_fills: dict[str, list[str]] | None = None,
    elective_terms: dict[str, set[int]] | None = None,
    teachers: dict[int, str] | None = None,
    unknown_teachers: list[dict] | None = None,
    student_groups: GroupPlan | None = None,
) -> Path:
    """Produce one XLSX file for a single program's plan view.

    ``elective_fills`` maps a plan's elective slot to the real courses filling
    it this term and ``elective_terms`` the slot terms each of those courses may
    sit on (see :func:`get_plan_elective_terms`). A slot row is judged against
    its own term; a course is in place on any of its slots' terms.
    ``teachers`` (``timetable_export.section_teacher_texts``, one teacher per
    section only) names each section's teacher in the grid and the Instructors
    sheet; ``unknown_teachers`` (``export_section_teachers``) are the sections
    it prints a dash for, named on a notice sheet put first. ``student_groups``
    are the whole timetable's groups, drawn on this program's term sheets;
    ``None`` packs each sheet's sections by time.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    # ── Styles ───────────────────────────────────────────────────────────
    hdr_fill = PatternFill(start_color="0A8E6E", end_color="0A8E6E", fill_type="solid")
    hdr_font = Font(name="Consolas", size=9, bold=True, color="FFFFFF")
    hdr_align = Alignment(horizontal="center", vertical="center")
    thin_side = Side(style="thin", color="CCCCCC")
    thick_side = Side(style="medium", color="333333")
    thin_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    bold_font = Font(bold=True, size=9)
    normal_font = Font(name="Consolas", size=9)
    center_align = Alignment(horizontal="center", vertical="center")
    conflict_fill = PatternFill(start_color="F4CCCC", end_color="F4CCCC", fill_type="solid")
    board_hdr_fill = PatternFill(start_color="111144", end_color="111144", fill_type="solid")
    board_hdr_font = Font(name="Consolas", size=10, bold=True, color="FFFFFF")
    slot_fill = PatternFill(start_color="E8F5F0", end_color="E8F5F0", fill_type="solid")
    info_hdr_fill = PatternFill(start_color="4056E3", end_color="4056E3", fill_type="solid")
    info_hdr_font = Font(name="Consolas", size=9, bold=True, color="FFFFFF")
    misplaced_fill = PatternFill(start_color="FFF3CD", end_color="FFF3CD", fill_type="solid")
    missing_fill = PatternFill(start_color="F8D7DA", end_color="F8D7DA", fill_type="solid")
    matched_fill = PatternFill(start_color="D4EDDA", end_color="D4EDDA", fill_type="solid")

    course_color_map: dict[str, str] = {}

    def _course_fill(code: str) -> PatternFill:
        if code not in course_color_map:
            idx = len(course_color_map) % len(COURSE_COLORS)
            course_color_map[code] = COURSE_COLORS[idx]
        hex_c = course_color_map[code]
        return PatternFill(start_color=hex_c, end_color=hex_c, fill_type="solid")

    def _apply_outer_border(ws, min_row: int, min_col: int, max_row: int, max_col: int) -> None:
        for r in range(min_row, max_row + 1):
            for c in range(min_col, max_col + 1):
                cell = ws.cell(row=r, column=c)
                ex = cell.border
                cell.border = Border(
                    left=thick_side if c == min_col else ex.left,
                    right=thick_side if c == max_col else ex.right,
                    top=thick_side if r == min_row else ex.top,
                    bottom=thick_side if r == max_row else ex.bottom,
                )

    # ── Data prep ─────────────────────────────────────────────────────────
    slot_config = scenario.slot_config or DEFAULT_SLOTS
    lab_slot_config = scenario.lab_slot_config or DEFAULT_LAB_SLOTS  # noqa: F841

    boards = list(
        DeliveryBoard.objects.filter(scenario=scenario).order_by("display_order", "label")
    )
    board_term_by_id = {b.id: (b.nominal_term or 0) for b in boards}

    placements = list(
        SectionPlacement.objects.filter(board__scenario=scenario)
        .select_related("term_section")
        .order_by("day", "start_time")
    )
    budget_rows = list(ScenarioSectionBudget.objects.filter(scenario=scenario))

    # Build the budget lookup keyed by the same course identity used by the
    # planner, not the display code. This prevents CS111 variants collapsing.
    budget_by_key: dict[str, ScenarioSectionBudget] = {}
    for b in budget_rows:
        key = _budget_course_key(b)
        existing = budget_by_key.get(key)
        plan_term = plan_map.get(key)
        if existing is None:
            budget_by_key[key] = b
        elif plan_term is not None and (b.programme_term or 0) == plan_term:
            budget_by_key[key] = b

    # Course descriptions by planner identity, with code-only catalogue names
    # retained only as a fallback.
    from core.models import Course, TermSection

    course_names_by_code: dict[str, str] = {
        _upper(c.course_code): c.description or c.course_code for c in Course.objects.all()
    }
    course_names: dict[str, str] = {}
    for r in ProgrammeRequirement.objects.filter(program=program):
        key = _requirement_course_key(r)
        course_names[key] = r.course_name or course_names_by_code.get(
            _upper(r.course_code), r.course_code
        )
    for b in budget_rows:
        key = _budget_course_key(b)
        course_names.setdefault(
            key,
            b.course_name or course_names_by_code.get(_upper(b.course_code), b.course_code),
        )
    for ts in TermSection.objects.filter(scenario=scenario):
        key = _term_section_course_key(ts)
        if key:
            course_names.setdefault(
                key,
                ts.course_name or course_names_by_code.get(_upper(ts.course_code), ts.course_code),
            )

    code_keys: dict[str, set[str]] = defaultdict(set)
    for key in set(plan_map) | set(budget_by_key) | set(course_names):
        code_keys[_course_code_from_key(key)].add(key)
    duplicate_course_codes = {code for code, keys in code_keys.items() if len(keys) > 1}

    text_matched_keys = {
        key
        for key in plan_map
        if _matches_text_tokens(export_filter.text_tokens, _course_search_text(key, course_names))
    }

    elective_fills = elective_fills or {}
    elective_terms = elective_terms or {}
    for slot_key, filling_keys in elective_fills.items():
        if slot_key in text_matched_keys:
            text_matched_keys.update(filling_keys)
    searched_keys = frozenset(text_matched_keys)

    # Who sits where decides what the file shows (owner 2026-10-21): each
    # course's sections on each plan-term sheet are classified once, from the
    # lens's seating, before any placement is kept. Per sheet, so an elective
    # on two slot terms is judged on each. SHARED narrows the candidates
    # first; the text search filters what classification shows (below). The
    # one rule the workspace's programme lens reads too.
    programme_roles = programme_placement_roles(
        program,
        placements,
        plan_map=plan_map,
        elective_terms=elective_terms,
        board_terms=board_term_by_id,
        plan_lens=plan_lens,
        shared_only=export_filter.shared_only,
    )
    section_seats = programme_roles.seats

    # Keep the placements of the sections this program's file shows: an
    # in-plan section by who sits in it, an out-of-plan one by the lens's
    # allocation (the audit sheet's list).
    in_plan_placements: list[SectionPlacement] = []
    placement_terms: dict[int, int] = {}
    out_of_plan_codes: set[str] = set()
    course_status: dict[str, str] = {}
    course_board_terms: dict[str, set[int]] = defaultdict(set)
    # A course's status and boards come from its main (or mixed) sections: an
    # other section is mainly another programme's, so its board must not turn
    # the course misplaced (a DS2 section on the T4 board seating two AI2
    # students says nothing about where AI2's CS112 sits). Kept apart, and
    # used only for a course the text search left with other sections alone.
    other_status: dict[str, str] = {}
    other_board_terms: dict[str, set[int]] = defaultdict(set)
    ranking = {"matched": 0, "misplaced": 1, "missing": 2}
    for p in placements:
        ts = p.term_section
        key = _term_section_course_key(ts)
        board_term = board_term_by_id.get(p.board_id)
        placement_matches_text = _matches_text_tokens(
            export_filter.text_tokens,
            _placement_search_text(p, key, course_names),
        )
        plan_term, status = _placement_plan_term(key, board_term, plan_map, elective_terms)
        role = programme_roles.roles.get(p.id)
        if plan_term is None:
            if role != ROLE_OUTSIDE:
                continue
            if not export_filter.text_tokens or placement_matches_text:
                out_of_plan_codes.add(key)
                course_board_terms[key].add(board_term or 0)
            continue
        if role is None:
            continue
        if export_filter.text_tokens and not (placement_matches_text or key in text_matched_keys):
            continue
        text_matched_keys.add(key)
        in_plan_placements.append(p)
        placement_terms[p.id] = plan_term
        is_other = role == ROLE_OTHER
        statuses = other_status if is_other else course_status
        (other_board_terms if is_other else course_board_terms)[key].add(board_term or 0)
        prev = statuses.get(key)
        if prev is None or ranking.get(status, 0) > ranking.get(prev, 0):
            statuses[key] = status
    # The groups' sections, whoever sits in them. A search hides sections, it
    # never moves a group. A course only the groups bring into the file (none
    # of the program's students sit in it) is placed where they use it.
    levels = student_groups.programme(program) if student_groups else {}
    in_a_group = {
        section_id
        for level in levels.values()
        for group in level.groups
        for section_id in group.section_ids
    }
    group_rows: dict[int, list[SectionPlacement]] = defaultdict(list)
    for p in placements:
        if p.term_section_id in in_a_group and _section_passes_search(
            p.term_section_id, plan_lens, export_filter.shared_only
        ):
            group_rows[p.term_section_id].append(p)
    group_status: dict[str, str] = {}
    group_board_terms: dict[str, set[int]] = defaultdict(set)
    for section_id, rows in list(group_rows.items()):
        key = _term_section_course_key(rows[0].term_section)
        if key not in searched_keys and not any(
            _matches_text_tokens(
                export_filter.text_tokens, _placement_search_text(p, key, course_names)
            )
            for p in rows
        ):
            del group_rows[section_id]
            continue
        text_matched_keys.add(key)
        for p in rows:
            board_term = board_term_by_id.get(p.board_id)
            _term, status = _placement_plan_term(key, board_term, plan_map, elective_terms)
            group_board_terms[key].add(board_term or 0)
            if ranking.get(status, 0) >= ranking.get(group_status.get(key, ""), 0):
                group_status[key] = status
    for key, status in group_status.items():
        if key not in course_status:
            course_status[key] = status
            course_board_terms[key].update(group_board_terms[key])
    # Still placed, so never "missing": the course's only shown sections are
    # other ones (the text search kept them and dropped its main sections).
    for key, status in other_status.items():
        if key not in course_status:
            course_status[key] = status
            course_board_terms[key].update(other_board_terms[key])

    for slot_key, filling_keys in elective_fills.items():
        placed_on = {
            t for k in filling_keys if k in course_status for t in course_board_terms.get(k, ())
        }
        if placed_on:
            course_status[slot_key] = (
                "matched" if plan_map.get(slot_key) in placed_on else "misplaced"
            )
            course_board_terms[slot_key].update(placed_on)
        if any(k in text_matched_keys for k in filling_keys):
            text_matched_keys.add(slot_key)

    visible_plan_map = (
        {key: term for key, term in plan_map.items() if key in text_matched_keys}
        if export_filter.text_tokens
        else dict(plan_map)
    )

    # Group filtered placements by plan_term
    by_plan_term: dict[int, list[SectionPlacement]] = defaultdict(list)
    for p in in_plan_placements:
        if _term_section_course_key(p.term_section) in visible_plan_map:
            by_plan_term[placement_terms[p.id]].append(p)

    # ── Build workbook ────────────────────────────────────────────────────
    wb = Workbook()
    wb.remove(wb.active)

    # Cover/audit sheet first
    _write_plan_coverage_sheet(
        wb=wb,
        scenario=scenario,
        program=program,
        plan_map=visible_plan_map,
        course_status=course_status,
        course_board_terms=course_board_terms,
        course_names=course_names,
        budget_by_key=budget_by_key,
        out_of_plan_codes=out_of_plan_codes,
        elective_fills=elective_fills,
        styles=dict(
            hdr_fill=hdr_fill,
            hdr_font=hdr_font,
            hdr_align=hdr_align,
            thin_border=thin_border,
            normal_font=normal_font,
            bold_font=bold_font,
            center_align=center_align,
            matched_fill=matched_fill,
            misplaced_fill=misplaced_fill,
            missing_fill=missing_fill,
            board_hdr_fill=board_hdr_fill,
            board_hdr_font=board_hdr_font,
        ),
        apply_outer_border=_apply_outer_border,
    )

    # What each term sheet draws: its groups' sections, then the program's
    # other ones. A section one of its groups uses is drawn with that group
    # only (DS484 on the T8 board with the T10 groups that take it).
    group_sections = {
        term_num: frozenset(
            section_id
            for group in level.groups
            for section_id in group.section_ids
            if section_id in group_rows
        )
        for term_num, level in levels.items()
    }
    drawn: dict[int, list[SectionPlacement]] = dict(by_plan_term)
    if student_groups is not None:
        for term_num in set(by_plan_term) | set(levels):
            shown = group_sections.get(term_num, frozenset())
            drawn[term_num] = _each_meeting_once(
                [p for p in placements if p.term_section_id in shown]
                + [p for p in by_plan_term[term_num] if p.term_section_id not in in_a_group],
                term_num,
                board_term_by_id,
            )

    # One sheet per plan term with something to draw.
    from core.services.timetable_group_sheet import GroupSheet

    sheet_styles = dict(
        hdr_fill=hdr_fill,
        hdr_font=hdr_font,
        hdr_align=hdr_align,
        thin_border=thin_border,
        bold_font=bold_font,
        normal_font=normal_font,
        center_align=center_align,
        conflict_fill=conflict_fill,
        board_hdr_fill=board_hdr_fill,
        board_hdr_font=board_hdr_font,
        slot_fill=slot_fill,
        info_hdr_fill=info_hdr_fill,
        info_hdr_font=info_hdr_font,
        misplaced_fill=misplaced_fill,
        missing_fill=missing_fill,
    )
    for term_num in sorted(term for term, rows in drawn.items() if rows):
        ws = wb.create_sheet(title=f"Term {term_num}")
        if student_groups is not None:
            sidebar_col = GroupSheet(
                ws=ws,
                program=program,
                term_num=term_num,
                slots=slot_config,
                plan=student_groups,
                level=levels.get(term_num),
                shown=group_sections.get(term_num, frozenset()),
                placements=drawn[term_num],
                course_keys=frozenset(visible_plan_map),
                seats=section_seats.get(term_num, {}),
                board_terms=board_term_by_id,
                course_names=course_names,
                duplicate_course_codes=duplicate_course_codes,
                teachers=teachers,
                styles=sheet_styles,
                course_fill=_course_fill,
                apply_outer_border=_apply_outer_border,
            ).draw()
        else:
            sidebar_col = _render_plan_term_grids(
                ws=ws,
                program=program,
                term_num=term_num,
                plan_map=visible_plan_map,
                elective_terms=elective_terms,
                placements=drawn[term_num],
                slot_config=slot_config,
                course_status=course_status,
                course_board_terms=course_board_terms,
                board_term_by_id=board_term_by_id,
                duplicate_course_codes=duplicate_course_codes,
                styles=sheet_styles,
                course_fill=_course_fill,
                apply_outer_border=_apply_outer_border,
                teachers=teachers,
                section_seats=section_seats.get(term_num, {}),
            )
        _render_term_sidebar(
            ws=ws,
            start_col=sidebar_col,
            scenario=scenario,
            program=program,
            term_num=term_num,
            plan_map=visible_plan_map,
            elective_terms=elective_terms,
            placements=drawn[term_num],
            plan_lens=plan_lens,
            budget_by_key=budget_by_key,
            course_names=course_names,
            course_status=course_status,
            course_board_terms=course_board_terms,
            duplicate_course_codes=duplicate_course_codes,
            export_filter=export_filter,
            styles=sheet_styles,
            course_fill=_course_fill,
            apply_outer_border=_apply_outer_border,
        )

    _render_plan_rooms_sheet(
        wb=wb,
        placements=placements,
        lecture_slots=slot_config,
        lab_slots=scenario.lab_slot_config or DEFAULT_LAB_SLOTS,
        course_fill=_course_fill,
        shaped_course_keys=_shaped_course_keys(budget_by_key),
    )

    # Instructor timetables (each assigned instructor's full weekly grid),
    # mirroring the Rooms sheet. Reuses the single-workbook renderer.
    from core.services.timetable_export import _render_instructors_sheet, write_teacher_notice

    _render_instructors_sheet(wb, scenario, _course_fill, teachers=teachers)
    write_teacher_notice(wb, unknown_teachers or [])

    # Save
    tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    wb.save(tmp.name)
    tmp.close()
    return Path(tmp.name)


# ── per-term sheet renderer ──────────────────────────────────────────────────


def _shaped_course_keys(budget_by_key: dict[str, ScenarioSectionBudget]) -> frozenset[str]:
    """The courses the scenario teaches in a weekly shape of their own (2 x 100 min).

    Keyed by course identity, as ``budget_by_key`` is; read from the budget rows
    already loaded. An English bundle's meeting policy wins over any stored
    shape, as in every engine (``compute_scenario_budget``).
    """
    return frozenset(
        key
        for key, budget in budget_by_key.items()
        if not get_course_meeting_policy(budget.course_code, key)
        and shape_for(budget.meeting_pattern, budget.credit_hours) is not None
    )


def _render_plan_rooms_sheet(
    *,
    wb,
    placements: list[SectionPlacement],
    lecture_slots: list[dict],
    lab_slots: list[dict],
    course_fill,
    shaped_course_keys: frozenset[str] = frozenset(),
) -> None:
    """Add a room-centric schedule sheet to a per-plan workbook.

    A lecture room's table draws the lecture columns only. A course taught in
    a weekly shape of its own (``shaped_course_keys``: two 100-minute meetings)
    has its lectures in lecture rooms at 100-minute column times, so a meeting
    of such a course that starts at no lecture column (10:45 or 16:30 on the
    default grid) is listed in a note under its room's table, never dropped.
    Every other course's meetings are drawn exactly as before.
    """
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from core.models import Room

    roomed_placements = [p for p in placements if _norm(p.room) and _upper(p.room) != "UNASSIGNED"]
    if not roomed_placements:
        return

    used_room_codes = sorted({_norm(p.room) for p in roomed_placements})
    room_info = {
        _norm(room.room_code): room
        for room in Room.objects.filter(room_code__in=used_room_codes).order_by(
            "room_type", "room_code", "section"
        )
    }

    def _room_type(room_code: str) -> str:
        room = room_info.get(room_code)
        return _norm(getattr(room, "room_type", "")) or "lecture"

    lecture_room_codes = [code for code in used_room_codes if _room_type(code).lower() != "lab"]
    lab_room_codes = [code for code in used_room_codes if _room_type(code).lower() == "lab"]

    room_grid: dict[str, dict[tuple[str, str], list[str]]] = defaultdict(lambda: defaultdict(list))
    for p in roomed_placements:
        ts = p.term_section
        label = _section_cell_label(ts, set()) if ts else "Section"
        room_grid[_norm(p.room)][(_upper(p.day)[:3], _norm(p.start_time))].append(label)

    ws = wb.create_sheet(title="Rooms")
    ws.sheet_properties.tabColor = "2E86C1"

    room_hdr_fill = PatternFill(start_color="2E4053", end_color="2E4053", fill_type="solid")
    room_hdr_font = Font(name="Calibri", bold=True, color="FFFFFF", size=9)
    room_cell_font = Font(name="Consolas", size=8.5, bold=True)
    room_border = Border(
        top=Side(style="thin", color="D5D8DC"),
        bottom=Side(style="thin", color="D5D8DC"),
        left=Side(style="thin", color="D5D8DC"),
        right=Side(style="thin", color="D5D8DC"),
    )
    section_fill = PatternFill(start_color="D5F5E3", end_color="D5F5E3", fill_type="solid")
    midday_fill = PatternFill(start_color="D5D8DC", end_color="D5D8DC", fill_type="solid")
    lab_room_fill = PatternFill(start_color="E8F8F5", end_color="E8F8F5", fill_type="solid")
    room_name_fill = PatternFill(start_color="0A8E6E", end_color="0A8E6E", fill_type="solid")
    room_name_font = Font(name="Calibri", bold=True, color="FFFFFF", size=10)

    def _slot_rows(slots: list[dict]) -> list[dict]:
        return [{"start": _norm(s.get("start")), "end": _norm(s.get("end"))} for s in slots]

    lecture_slot_list = _slot_rows(lecture_slots or DEFAULT_SLOTS)
    lab_slot_list = _slot_rows(lab_slots or lecture_slots or DEFAULT_SLOTS)
    widest_slots = max(len(lecture_slot_list), len(lab_slot_list), 1)

    def _section_header(row: int, title: str, slot_count: int) -> int:
        end_col = 1 + max(slot_count, 1)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=end_col)
        cell = ws.cell(row=row, column=1, value=title)
        cell.font = Font(bold=True, size=14)
        cell.fill = section_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        for col in range(2, end_col + 1):
            ws.cell(row=row, column=col).fill = section_fill
        return row + 2

    def _write_room_table(
        row_start: int, room_code: str, slots: list[dict], off_columns: list[str] | tuple = ()
    ) -> int:
        """One room's table; ``off_columns`` ("CODE SECTION Day HH:MM-HH:MM") are
        its meetings that start at no column of ``slots``, listed under it."""
        room = room_info.get(room_code)
        capacity = getattr(room, "capacity", "?") if room else "?"
        is_lab = _room_type(room_code).lower() == "lab"
        row = row_start
        end_col = 1 + max(len(slots), 1)

        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=end_col)
        cell = ws.cell(row=row, column=1, value=f"{room_code} ({capacity})")
        cell.font = room_name_font
        cell.fill = lab_room_fill if is_lab else room_name_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
        for col in range(2, end_col + 1):
            ws.cell(row=row, column=col).fill = lab_room_fill if is_lab else room_name_fill
        row += 1

        ws.cell(row=row, column=1).border = room_border
        for idx, slot in enumerate(slots):
            cell = ws.cell(row=row, column=2 + idx, value=f"{slot['start']}-{slot['end']}")
            cell.font = room_hdr_font
            cell.fill = room_hdr_fill
            cell.alignment = Alignment(horizontal="center")
            cell.border = room_border
        row += 1

        for day_code, day_name in zip(DAY_LABELS, DAY_NAMES, strict=False):
            day_cell = ws.cell(row=row, column=1, value=day_name)
            day_cell.font = Font(bold=True, size=9)
            day_cell.border = room_border
            for idx, slot in enumerate(slots):
                cell = ws.cell(row=row, column=2 + idx)
                cell.border = room_border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                if "11:35" <= slot["start"] <= "12:59":
                    cell.fill = midday_fill
                texts = room_grid.get(room_code, {}).get((day_code, slot["start"]), [])
                if texts:
                    cell.value = "\n".join(texts)
                    cell.font = room_cell_font
                    cell.fill = course_fill(texts[0].split()[0])
                    if len(texts) > 1:
                        cell.fill = PatternFill(
                            start_color="FADBD8", end_color="FADBD8", fill_type="solid"
                        )
            row += 1
        if off_columns:
            # As the term sheets' off-grid note: the room is in use then, so the
            # table alone would read as free.
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=end_col)
            note = ws.cell(row=row, column=1)
            note.value = "Also in this room, outside these time slots: " + "; ".join(off_columns)
            note.data_type = "s"  # a section label is data, never a formula
            note.font = Font(italic=True, size=8, color="C03030")
            note.alignment = Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[row].height = 13 * max(1, -(-len(note.value) // 120))
            row += 1
        return row + 1

    # The cells a lecture room's table reads, and the meetings of a course in a
    # weekly shape of its own that none of them shows (see the docstring).
    lecture_cells = {(day, slot["start"]) for day in DAY_LABELS for slot in lecture_slot_list}
    off_lecture_columns: dict[str, list[str]] = defaultdict(list)
    shaped_meetings = [
        p
        for p in roomed_placements
        if shaped_course_keys
        and _term_section_course_key(p.term_section) in shaped_course_keys
        and (_upper(p.day)[:3], _norm(p.start_time)) not in lecture_cells
    ]
    for p in sorted(
        shaped_meetings,
        key=lambda p: (
            DAY_LABELS.index(_upper(p.day)[:3])
            if _upper(p.day)[:3] in DAY_LABELS
            else len(DAY_LABELS),
            _upper(p.day),
            _norm(p.start_time),
            _upper(p.term_section.course_code),
            natural_key(p.term_section.section),
        ),
    ):
        day = _upper(p.day)[:3]
        text = (
            f"{_section_cell_label(p.term_section, set())} {DAY_NAME_BY_CODE.get(day, day)} "
            f"{_norm(p.start_time)}-{_norm(p.end_time)}"
        )
        if text not in off_lecture_columns[_norm(p.room)]:
            off_lecture_columns[_norm(p.room)].append(text)

    current_row = _section_header(1, "Lectures", len(lecture_slot_list))
    for room_code in lecture_room_codes:
        current_row = _write_room_table(
            current_row, room_code, lecture_slot_list, off_lecture_columns.get(room_code, ())
        )

    if lab_room_codes:
        current_row += 1
        current_row = _section_header(current_row, "Labs", len(lab_slot_list))
        for room_code in lab_room_codes:
            current_row = _write_room_table(current_row, room_code, lab_slot_list)

    ws.column_dimensions["A"].width = 14
    for idx in range(widest_slots):
        ws.column_dimensions[get_column_letter(2 + idx)].width = 15


def _render_plan_term_grids(
    *,
    ws,
    program: str,
    term_num: int,
    plan_map: dict[str, int],
    elective_terms: dict[str, set[int]] | None = None,
    placements: list[SectionPlacement],
    slot_config: list[dict],
    course_status: dict[str, str],
    course_board_terms: dict[str, set[int]],
    board_term_by_id: dict[int, int],
    duplicate_course_codes: set[str],
    styles: dict,
    course_fill,
    apply_outer_border,
    teachers: dict[int, str] | None = None,
    section_seats: dict[int, SectionSeat] | None = None,
) -> int:
    """One plan term's day×slot grids, its sections packed by time (a timetable
    with no student demand, so no groups to count). Returns the sidebar's column.

    ``section_seats`` is each shown section's role in ``program``'s file (see
    :func:`classify_course_sections`): the main groups come first, one section
    of every main course each, then the other sections seating some of its
    students in their own block. A section without an entry draws as main.
    A main cell carries its course's status ("(on T3)"); an other cell its own
    board's, as the course's status never counts other sections.
    """
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Alignment, Font

    from core.services.timetable_export import (
        TEACHER_TBD,
        _english_lecture,
        _merge_english_spans,
    )

    hdr_fill = styles["hdr_fill"]
    hdr_font = styles["hdr_font"]
    hdr_align = styles["hdr_align"]
    thin_border = styles["thin_border"]
    bold_font = styles["bold_font"]
    normal_font = styles["normal_font"]
    center_align = styles["center_align"]
    conflict_fill = styles["conflict_fill"]
    board_hdr_fill = styles["board_hdr_fill"]
    board_hdr_font = styles["board_hdr_font"]
    slot_fill = styles["slot_fill"]
    misplaced_fill = styles["misplaced_fill"]

    num_slots = len(slot_config)

    # ── Header row ────────────────────────────────────────────────────────
    row = 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=1 + num_slots)
    cell = ws.cell(row=row, column=1)
    cell.value = f"{program} — Term {term_num} ({len(placements)} placements)"
    cell.fill = board_hdr_fill
    cell.font = board_hdr_font
    cell.alignment = center_align
    for c in range(1, 2 + num_slots):
        ws.cell(row=row, column=c).fill = board_hdr_fill
    row += 1

    # ── If empty term, render an empty grid + plan-list sidebar ──────────
    # (still useful: shows planned courses with status badges)
    # Build sections-per-course map from this term's placements
    section_all_placements: dict[int, list[SectionPlacement]] = defaultdict(list)
    for p in placements:
        section_all_placements[p.term_section_id].append(p)

    # course_key -> {term_section_id: representative placement}. Keyed by the
    # section, not its label, so two sections sharing a label stay two.
    seen_sections: dict[str, dict[int, SectionPlacement]] = defaultdict(dict)
    for p in placements:
        code = _term_section_course_key(p.term_section) or "?"
        seen_sections[code].setdefault(p.term_section_id, p)

    # Bitmask-based smart group split (clone of timetable_export logic) ──
    from core.services.timetable_workspace import _time_mask

    def _section_bitmask(ts_id: int) -> int:
        mask = 0
        for pp in section_all_placements.get(ts_id, []):
            mask |= _time_mask(pp.day, pp.start_time, pp.end_time)
        return mask

    def _grid_order(item: tuple[int, SectionPlacement]) -> tuple[str, int]:
        ts_id, rep = item
        return ((rep.term_section.section if rep.term_section else "?") or "?", ts_id)

    seats = section_seats or {}
    main_options: dict[str, list[tuple[SectionPlacement, int]]] = {}
    other_options: dict[str, list[tuple[SectionPlacement, int]]] = {}
    for code, secs in seen_sections.items():
        for ts_id, rep in sorted(secs.items(), key=_grid_order):
            seat = seats.get(ts_id)
            options = other_options if seat and seat.role == ROLE_OTHER else main_options
            options.setdefault(code, []).append((rep, _section_bitmask(ts_id)))
    # R3: one main group per main section of the course with most, each a
    # complete timetable (a course short of sections repeats one). R4: the
    # other sections packed the same way after them, each section once.
    main_groups = _time_fit_groups(main_options, repeat=True)
    other_groups = _time_fit_groups(other_options, repeat=False)

    # ── Render each group's grid ─────────────────────────────────────────
    def _tm(t: str) -> int:
        return int(t.split(":")[0]) * 60 + int(t.split(":")[1])

    def _english_span(pp) -> bool:
        """A continuous three-hour English lecture: drawn across every column
        it covers (_merge_english_spans, which spans 180 minutes only), as the
        board export draws it. Any other length keeps the lab-style cell."""
        return _english_lecture(pp) and _tm(pp.end_time) - _tm(pp.start_time) == 180

    def _is_lab_p(pp) -> bool:
        if _english_span(pp):
            return False
        return (_tm(pp.end_time) - _tm(pp.start_time)) > 80

    def _first_covered_slot(pp) -> int | None:
        """The first column an English lecture covers: where its span starts."""
        start, end = _tm(pp.start_time), _tm(pp.end_time)
        for i, slot in enumerate(slot_config):  # noqa: B023
            if _tm(slot["start"]) < end and start < _tm(slot["end"]):
                return i
        return None

    def _best_lecture_slot(pp) -> int:
        lab_s, lab_e = _tm(pp.start_time), _tm(pp.end_time)
        best_idx, best_overlap = 0, -1
        for i, slot in enumerate(slot_config):  # noqa: B023
            s_s, s_e = _tm(slot["start"]), _tm(slot["end"])
            overlap = max(0, min(lab_e, s_e) - max(lab_s, s_s))
            if overlap > best_overlap:
                best_overlap = overlap
                best_idx = i
        return best_idx

    # One meeting read per section and day, however many groups repeat it.
    meetings: dict[tuple[int, str], TermSectionMeeting | None] = {}

    def _meeting(ts: Any, day: str) -> TermSectionMeeting | None:
        if (ts.id, day) not in meetings:
            meetings[(ts.id, day)] = TermSectionMeeting.objects.filter(
                term_section=ts, day=day
            ).first()
        return meetings[(ts.id, day)]

    def _group_heading(row: int, text: str) -> int:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=1 + num_slots)
        gcell = ws.cell(row=row, column=1)
        gcell.value = text
        gcell.font = Font(bold=True, size=9, color="4056E3")
        gcell.alignment = center_align
        return row + 1

    def _draw_grid(row: int, group_placements: list[SectionPlacement]) -> int:
        """Draw one group's day×slot grid from ``row``; return the next row."""
        grid_start_row = row
        # Lectures no column starts at (the columns were edited after they
        # were placed): listed under the grid, never dropped and never a 500.
        off_grid: dict[str, None] = {}
        ws.cell(row=row, column=1).border = thin_border
        for s_idx, _slot in enumerate(slot_config):
            cell = ws.cell(row=row, column=2 + s_idx)
            cell.value = s_idx + 1
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = hdr_align
            cell.border = thin_border
        row += 1
        ws.cell(row=row, column=1).border = thin_border
        for s_idx, slot in enumerate(slot_config):
            cell = ws.cell(row=row, column=2 + s_idx)
            cell.value = f"{slot['start']}-{slot['end']}"
            cell.fill = hdr_fill
            cell.font = Font(name="Consolas", size=8, bold=True, color="FFFFFF")
            cell.alignment = hdr_align
            cell.border = thin_border
        row += 1

        grid: dict[str, dict[str, dict]] = {}
        for day in DAY_LABELS:
            grid[day] = {}
            for slot in slot_config:
                sk = f"{slot['start']}-{slot['end']}"
                grid[day][sk] = {"text": "", "courses": [], "lab_time": "", "misplaced": False}

        for p in group_placements:
            # Who sits here, last in the cell: line 2 stays the teacher (D3).
            seat = seats.get(p.term_section_id)
            note = _seat_note(seat, program)
            # An other section is judged by its own board: the course's status
            # and boards are its main sections' (_build_program_workbook).
            own_board = seat is not None and seat.role == ROLE_OTHER
            ts_placements = section_all_placements.get(p.term_section_id, [])
            for pp in ts_placements:
                day = pp.day.upper()[:3]
                if day not in grid:
                    continue

                is_lab = _is_lab_p(pp)
                english_idx = _first_covered_slot(pp) if _english_span(pp) else None
                if is_lab:
                    idx = _best_lecture_slot(pp)
                    slot_key = f"{slot_config[idx]['start']}-{slot_config[idx]['end']}"
                elif english_idx is not None:
                    slot = slot_config[english_idx]
                    slot_key = f"{slot['start']}-{slot['end']}"
                else:
                    slot_key = f"{pp.start_time}-{pp.end_time}"
                    if slot_key not in grid.get(day, {}):
                        for slot in slot_config:
                            if slot["start"] == pp.start_time:
                                slot_key = f"{slot['start']}-{slot['end']}"
                                break
                    if slot_key not in grid[day]:
                        label = _section_cell_label(pp.term_section, duplicate_course_codes)
                        off_grid[
                            f"{label} {DAY_NAME_BY_CODE.get(day, day)} {pp.start_time}-{pp.end_time}"
                        ] = None
                        continue

                ts = pp.term_section
                code = _term_section_course_key(ts) or "?"
                if own_board:
                    board_term = board_term_by_id.get(pp.board_id)
                    _sheet, own_status = _placement_plan_term(
                        code, board_term, plan_map, elective_terms or {}
                    )
                    is_misplaced = own_status == "misplaced"
                    actual = [board_term or 0]
                else:
                    is_misplaced = course_status.get(code) == "misplaced"
                    actual = sorted(course_board_terms.get(code, set()))
                meeting = _meeting(ts, day)
                instructor = meeting.instructor if meeting else ""
                if teachers is not None and ts.id in teachers:
                    instructor = teachers[ts.id] or TEACHER_TBD
                room = pp.room or (meeting.room if meeting else "")
                text = _section_cell_label(ts, duplicate_course_codes)
                if is_misplaced:
                    # Show the actual board term beside the course code so
                    # the registrar sees AT A GLANCE that the placement is
                    # off-plan — e.g. "AI113 S1 (on T3)".
                    if actual:
                        text += f" (on T{actual[0]})"
                if instructor:
                    text += f"\n{instructor}"
                if room:
                    text += f"\n{room}"
                if note:
                    text += f"\n{note}"

                cd = grid[day][slot_key]
                if cd["text"]:
                    cd["text"] += f"\n---\n{text}"
                else:
                    cd["text"] = text
                cd["courses"].append(code)
                if is_lab:
                    cd["lab_time"] = f"{pp.start_time}-{pp.end_time}"
                if is_misplaced:
                    cd["misplaced"] = True

        for day_code, day_name in zip(DAY_LABELS, DAY_NAMES, strict=False):
            cell = ws.cell(row=row, column=1)
            cell.value = day_name
            cell.font = bold_font
            cell.fill = slot_fill
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="center", vertical="center")

            for s_idx, slot in enumerate(slot_config):
                sk = f"{slot['start']}-{slot['end']}"
                cell = ws.cell(row=row, column=2 + s_idx)
                cd = grid.get(day_code, {}).get(
                    sk, {"text": "", "courses": [], "lab_time": "", "misplaced": False}
                )

                if cd["lab_time"]:
                    normal_if = InlineFont(sz=8.5, rFont="Consolas")
                    red_if = InlineFont(sz=8, rFont="Consolas", b=True, color="C03030")
                    cell.value = CellRichText(
                        TextBlock(normal_if, cd["text"]),
                        TextBlock(red_if, f"\n{cd['lab_time']}"),
                    )
                else:
                    cell.value = cd["text"]
                    cell.font = normal_font

                cell.border = thin_border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

                if len(cd["courses"]) > 1:
                    cell.fill = conflict_fill
                elif len(cd["courses"]) == 1:
                    if cd["misplaced"]:
                        cell.fill = misplaced_fill
                    else:
                        cell.fill = course_fill(cd["courses"][0])

            has_lab_in_row = any(
                grid.get(day_code, {}).get(f"{s['start']}-{s['end']}", {}).get("lab_time")
                for s in slot_config
            )
            if has_lab_in_row:
                ws.row_dimensions[row].height = 42
            # A three-hour English lecture spans every column it covers, and
            # whatever else meets inside it turns the span into a clash.
            _merge_english_spans(
                ws,
                row,
                slot_config,
                [
                    pp
                    for p in group_placements
                    for pp in section_all_placements.get(p.term_section_id, [])
                    if pp.day.upper()[:3] == day_code
                ],
            )
            row += 1

        apply_outer_border(ws, grid_start_row, 1, row - 1, 1 + num_slots)
        if off_grid:
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=1 + num_slots)
            note = ws.cell(row=row, column=1)
            note.value = "Outside this timetable's time slots: " + "; ".join(off_grid)
            note.font = Font(italic=True, size=8, color="C03030")
            note.alignment = Alignment(wrap_text=True, vertical="top")
            # One line per ~120 characters across the merged width, so the list
            # is read, not clipped.
            ws.row_dimensions[row].height = 13 * max(1, -(-len(note.value) // 120))
            row += 1
        return row

    # If no placements, we still draw the empty grid header so the sheet
    # isn't blank. Skip group rendering loop.
    if not placements:
        # Day × slot empty grid
        grid_start_row = row
        ws.cell(row=row, column=1).border = thin_border
        for s_idx, _slot in enumerate(slot_config):
            cell = ws.cell(row=row, column=2 + s_idx)
            cell.value = s_idx + 1
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = hdr_align
            cell.border = thin_border
        row += 1
        ws.cell(row=row, column=1).border = thin_border
        for s_idx, slot in enumerate(slot_config):
            cell = ws.cell(row=row, column=2 + s_idx)
            cell.value = f"{slot['start']}-{slot['end']}"
            cell.fill = hdr_fill
            cell.font = Font(name="Consolas", size=8, bold=True, color="FFFFFF")
            cell.alignment = hdr_align
            cell.border = thin_border
        row += 1
        for _day_code, day_name in zip(DAY_LABELS, DAY_NAMES, strict=False):
            cell = ws.cell(row=row, column=1)
            cell.value = day_name
            cell.font = bold_font
            cell.fill = slot_fill
            cell.border = thin_border
            cell.alignment = center_align
            for s_idx in range(num_slots):
                cc = ws.cell(row=row, column=2 + s_idx)
                cc.border = thin_border
            row += 1
        apply_outer_border(ws, grid_start_row, 1, row - 1, 1 + num_slots)
        # Empty-plan note
        row += 1
        ws.cell(
            row=row, column=1, value="No placements for this plan term in the current scenario."
        ).font = Font(italic=True, color="888888", size=9)
    else:
        # Main groups: headed whenever there is more than one block to tell apart.
        headed = len(main_groups) > 1 or bool(other_groups)
        for group_idx, group_placements in enumerate(main_groups):
            if not group_placements:
                continue
            if group_idx > 0:
                row += 1
            if headed:
                row = _group_heading(
                    row, f"Group {group_idx + 1} — {len(group_placements)} courses"
                )
            row = _draw_grid(row, group_placements)

        # Other sections seating some of this program's students (R4).
        if other_groups:
            if any(main_groups):
                row += 1
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=1 + num_slots)
            cell = ws.cell(row=row, column=1)
            cell.value = f"Other sections with {program} students"
            cell.font = board_hdr_font
            cell.alignment = center_align
            for c in range(1, 2 + num_slots):
                ws.cell(row=row, column=c).fill = board_hdr_fill
            row += 1
            ws.cell(
                row=row,
                column=1,
                value=(
                    "Mainly for other programmes; "
                    f"each cell counts {program} students of all seated."
                ),
            ).font = Font(italic=True, color="888888", size=9)
            row += 1
            for group_idx, group_placements in enumerate(other_groups):
                if group_idx > 0:
                    row += 1
                if len(other_groups) > 1:
                    row = _group_heading(
                        row, f"Other group {group_idx + 1} — {len(group_placements)} courses"
                    )
                row = _draw_grid(row, group_placements)

    from openpyxl.utils import get_column_letter

    ws.column_dimensions["A"].width = 13
    for s_idx in range(num_slots):
        ws.column_dimensions[get_column_letter(2 + s_idx)].width = 18
    return 2 + num_slots + 1  # after slots + 1 gap


def _render_term_sidebar(
    *,
    ws,
    start_col: int,
    scenario: TimetableScenario,
    program: str,
    term_num: int,
    plan_map: dict[str, int],
    elective_terms: dict[str, set[int]] | None = None,
    placements: list[SectionPlacement],
    plan_lens: dict[str, Any],
    budget_by_key: dict[str, ScenarioSectionBudget],
    course_names: dict[str, str],
    course_status: dict[str, str],
    course_board_terms: dict[str, set[int]],
    duplicate_course_codes: set[str],
    export_filter: ExportFilter,
    styles: dict,
    course_fill,
    apply_outer_border,
) -> None:
    """The term's course list from ``start_col``, then its conflict matrix.
    ``placements`` are the ones drawn on the sheet."""
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    hdr_fill = styles["hdr_fill"]
    hdr_align = styles["hdr_align"]
    thin_border = styles["thin_border"]
    normal_font = styles["normal_font"]
    center_align = styles["center_align"]
    info_hdr_fill = styles["info_hdr_fill"]
    info_hdr_font = styles["info_hdr_font"]
    INFO_START_COL = start_col

    # An elective is listed where it has a section; its slots' rows carry the
    # plan view (DS1 at T8 "On T10" when DS482 sits only on the T10 board).
    elective_terms = elective_terms or {}
    keys_on_sheet = {_term_section_course_key(pp.term_section) for pp in placements}
    plan_codes_for_term = sorted(
        code
        for code, t in plan_map.items()
        if (code in keys_on_sheet if code in elective_terms else t == term_num)
    )
    if plan_codes_for_term:
        info_row = 1
        info_headers = ["Course", "Name", "Cr", "Sec.", "Students", "Plan", "Status"]
        for ci, hdr in enumerate(info_headers):
            cell = ws.cell(row=info_row, column=INFO_START_COL + ci)
            cell.value = hdr
            cell.fill = info_hdr_fill
            cell.font = info_hdr_font
            cell.alignment = hdr_align
            cell.border = thin_border
        info_row += 1

        total_sections = 0
        total_students = 0
        for code in plan_codes_for_term:
            budget = budget_by_key.get(code)
            cr = (budget.credit_hours if budget else None) or 0
            global_sections = (budget.planned_sections if budget else 0) or 0
            global_demand = (budget.total_demand if budget else 0) or 0
            planned_sections = _plan_lens_visible_section_count(
                plan_lens=plan_lens,
                course_key=code,
                program=program,
                export_filter=export_filter,
                fallback=global_sections,
            )
            total_demand = _plan_lens_program_demand(
                plan_lens=plan_lens,
                course_key=code,
                program=program,
                fallback=global_demand,
            )
            status = course_status.get(code, "missing")  # not placed at all → missing
            actual_terms = sorted(course_board_terms.get(code, set()))
            status_text = {
                "matched": "OK",
                "misplaced": f"On T{actual_terms[0]}" if actual_terms else "Off-plan",
                "missing": "Missing",
            }.get(status, status)

            c_cell = ws.cell(row=info_row, column=INFO_START_COL, value=_course_code_from_key(code))
            c_cell.font = Font(bold=True, size=9)
            c_cell.border = thin_border
            c_cell.alignment = Alignment(vertical="center")  # its row may be a tall day
            if status == "missing":
                c_cell.fill = styles["missing_fill"]
            elif status == "misplaced":
                c_cell.fill = styles["misplaced_fill"]
            else:
                c_cell.fill = course_fill(code)

            name_cell = ws.cell(
                row=info_row,
                column=INFO_START_COL + 1,
                value=_course_display_name(code, course_names),
            )
            name_cell.font = normal_font
            name_cell.border = thin_border
            name_cell.alignment = Alignment(vertical="center")

            cr_cell = ws.cell(row=info_row, column=INFO_START_COL + 2, value=cr)
            cr_cell.font = normal_font
            cr_cell.border = thin_border
            cr_cell.alignment = center_align

            sec_cell = ws.cell(row=info_row, column=INFO_START_COL + 3, value=planned_sections)
            sec_cell.font = normal_font
            sec_cell.border = thin_border
            sec_cell.alignment = center_align

            students_cell = ws.cell(row=info_row, column=INFO_START_COL + 4, value=total_demand)
            students_cell.font = normal_font
            students_cell.border = thin_border
            students_cell.alignment = center_align

            plan_cell = ws.cell(row=info_row, column=INFO_START_COL + 5, value=f"T{term_num}")
            plan_cell.font = normal_font
            plan_cell.border = thin_border
            plan_cell.alignment = center_align

            st_cell = ws.cell(row=info_row, column=INFO_START_COL + 6, value=status_text)
            st_cell.font = normal_font
            st_cell.border = thin_border
            st_cell.alignment = center_align
            if status == "missing":
                st_cell.fill = styles["missing_fill"]
            elif status == "misplaced":
                st_cell.fill = styles["misplaced_fill"]

            total_sections += planned_sections
            total_students += total_demand
            info_row += 1

        total_cell = ws.cell(row=info_row, column=INFO_START_COL, value="TOTAL")
        total_cell.font = Font(bold=True, size=9)
        total_cell.border = thin_border
        total_cell.alignment = Alignment(vertical="center")
        for ci in range(1, len(info_headers)):
            ws.cell(row=info_row, column=INFO_START_COL + ci).border = thin_border
        ws.cell(row=info_row, column=INFO_START_COL + 3, value=total_sections).font = Font(
            bold=True, size=9
        )
        ws.cell(row=info_row, column=INFO_START_COL + 3).border = thin_border
        ws.cell(row=info_row, column=INFO_START_COL + 3).alignment = center_align
        ws.cell(row=info_row, column=INFO_START_COL + 4, value=total_students).font = Font(
            bold=True, size=9
        )
        ws.cell(row=info_row, column=INFO_START_COL + 4).border = thin_border
        ws.cell(row=info_row, column=INFO_START_COL + 4).alignment = center_align

        apply_outer_border(ws, 1, INFO_START_COL, info_row, INFO_START_COL + 6)

        _write_plan_term_conflict_matrix(
            ws=ws,
            start_row=1,
            start_col=INFO_START_COL + 8,
            scenario=scenario,
            program=program,
            term_num=term_num,
            plan_course_keys=set(plan_codes_for_term),
            course_names=course_names,
            duplicate_course_codes=duplicate_course_codes,
            export_filter=export_filter,
            hdr_fill=hdr_fill,
            thin_border=thin_border,
            center_align=center_align,
        )

    # Sidebar: gap, course, name, cr, sections, students, plan, status
    for ci, w in enumerate([3, 12, 30, 6, 6, 10, 6, 12]):
        ws.column_dimensions[get_column_letter(INFO_START_COL + ci - 1)].width = w


# ── plan-coverage / audit sheet ──────────────────────────────────────────────


def _matrix_course_label(
    course_key: str,
    course_names: dict[str, str],
    duplicate_course_codes: set[str],
) -> str:
    code = _course_code_from_key(course_key)
    if code not in duplicate_course_codes:
        return code
    name = _course_display_name(course_key, course_names)
    short = re.sub(r"\s+", " ", name).strip()
    return f"{code}\n{short[:18]}" if short and short != code else code


def _write_plan_term_conflict_matrix(
    *,
    ws,
    start_row: int,
    start_col: int,
    scenario: TimetableScenario,
    program: str,
    term_num: int,
    plan_course_keys: set[str],
    course_names: dict[str, str],
    duplicate_course_codes: set[str],
    export_filter: ExportFilter,
    hdr_fill,
    thin_border,
    center_align,
) -> None:
    """Render a student conflict matrix for this program/plan term."""
    from openpyxl.styles import Border, Font, PatternFill, Side

    demands = [
        row for row in load_scenario_course_demands(scenario.id) if row.primary_term == term_num
    ]
    student_ids = sorted({int(row.student_id) for row in demands})
    program_by_student = {
        int(student_id): _upper(program_name)
        for student_id, program_name in Student.objects.filter(
            student_id__in=student_ids
        ).values_list("student_id", "program")
    }
    target_program = _upper(program)
    rows = [row for row in demands if program_by_student.get(int(row.student_id)) == target_program]

    course_students: dict[str, set[int]] = defaultdict(set)
    for row in rows:
        course_key = _norm(row.course_key)
        if not course_key:
            continue
        if export_filter.text_tokens and not _matches_text_tokens(
            export_filter.text_tokens,
            _course_search_text(course_key, course_names),
        ):
            continue
        course_students[course_key].add(int(row.student_id))

    courses = sorted(
        course_students.keys(),
        key=lambda key: (
            key not in plan_course_keys,
            _course_code_from_key(key),
            _course_display_name(key, course_names),
        ),
    )
    if not courses:
        ws.cell(
            row=start_row,
            column=start_col,
            value=f"Conflict Matrix - {program} Term {term_num}",
        ).font = Font(bold=True, size=10)
        ws.cell(row=start_row + 1, column=start_col, value="No matching student demand.")
        return

    cross_term_courses = {key for key in courses if key not in plan_course_keys}
    native_count = len(courses) - len(cross_term_courses)

    r = start_row
    ws.cell(
        row=r, column=start_col, value=f"Conflict Matrix - {program} Term {term_num}"
    ).font = Font(bold=True, size=10)
    subtitle = f"{len(rows)} students, {native_count} courses"
    if cross_term_courses:
        subtitle += f" + {len(cross_term_courses)} cross-term (*)"
    ws.cell(row=r + 1, column=start_col, value=subtitle).font = Font(size=8, color="666666")
    r += 3

    sets = [course_students[key] for key in courses]
    matrix = [[0] * len(courses) for _ in courses]
    max_val = 0
    for i in range(len(courses)):
        matrix[i][i] = len(sets[i])
        for j in range(i + 1, len(courses)):
            shared = len(sets[i] & sets[j])
            matrix[i][j] = shared
            matrix[j][i] = shared
            max_val = max(max_val, shared)

    cross_hdr_fill = PatternFill(start_color="4056E3", end_color="4056E3", fill_type="solid")
    diag_fill = PatternFill(start_color="E8F5F0", end_color="E8F5F0", fill_type="solid")
    zero_font = Font(name="Consolas", size=8, color="CCCCCC")
    header_font = Font(name="Consolas", size=8, bold=True, color="FFFFFF")

    ws.cell(row=r, column=start_col).border = thin_border
    for j, key in enumerate(courses):
        cell = ws.cell(row=r, column=start_col + 1 + j)
        label = _matrix_course_label(key, course_names, duplicate_course_codes)
        cell.value = f"*{label}" if key in cross_term_courses else label
        cell.fill = cross_hdr_fill if key in cross_term_courses else hdr_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = thin_border
    r += 1

    for i, key in enumerate(courses):
        cell = ws.cell(row=r, column=start_col)
        label = _matrix_course_label(key, course_names, duplicate_course_codes)
        cell.value = f"*{label}" if key in cross_term_courses else label
        cell.fill = cross_hdr_fill if key in cross_term_courses else hdr_fill
        cell.font = header_font
        cell.border = thin_border

        for j in range(len(courses)):
            val = matrix[i][j]
            data_cell = ws.cell(row=r, column=start_col + 1 + j)
            data_cell.value = val
            data_cell.border = thin_border
            data_cell.alignment = center_align
            if i == j:
                data_cell.fill = diag_fill
                data_cell.font = Font(name="Consolas", size=8, bold=True, color="0A8E6E")
            elif val == 0:
                data_cell.font = zero_font
            elif max_val > 0:
                t = min(val / max_val, 1.0)
                rc = int(200 - 150 * t)
                gc = int(230 - 140 * t)
                bc = int(220 - 10 * t)
                data_cell.fill = PatternFill(
                    start_color=f"{rc:02X}{gc:02X}{bc:02X}",
                    end_color=f"{rc:02X}{gc:02X}{bc:02X}",
                    fill_type="solid",
                )
                data_cell.font = Font(name="Consolas", size=8, bold=True)
        r += 1

    matrix_hdr_row = start_row + 3
    matrix_end_row = r - 1
    matrix_end_col = start_col + len(courses)
    thick = Side(style="medium", color="333333")
    for mr in range(matrix_hdr_row, matrix_end_row + 1):
        for mc in range(start_col, matrix_end_col + 1):
            cl = ws.cell(row=mr, column=mc)
            ex = cl.border
            cl.border = Border(
                left=thick if mc == start_col else ex.left,
                right=thick if mc == matrix_end_col else ex.right,
                top=thick if mr == matrix_hdr_row else ex.top,
                bottom=thick if mr == matrix_end_row else ex.bottom,
            )


def _write_plan_coverage_sheet(
    *,
    wb,
    scenario: TimetableScenario,
    program: str,
    plan_map: dict[str, int],
    course_status: dict[str, str],
    course_board_terms: dict[str, set[int]],
    course_names: dict[str, str],
    budget_by_key: dict[str, ScenarioSectionBudget],
    out_of_plan_codes: set[str],
    styles: dict,
    apply_outer_border,
    elective_fills: dict[str, list[str]] | None = None,
) -> None:
    """Render the leading audit sheet showing plan-vs-actual coverage.

    One row per plan requirement: an elective slot's row names the courses that
    fill it this term, and those courses get no row of their own.
    """
    from openpyxl.styles import Alignment, Font

    ws = wb.create_sheet(title="Plan Coverage")

    hdr_fill = styles["hdr_fill"]
    hdr_font = styles["hdr_font"]
    hdr_align = styles["hdr_align"]
    thin_border = styles["thin_border"]
    bold_font = styles["bold_font"]
    normal_font = styles["normal_font"]
    center_align = styles["center_align"]
    matched_fill = styles["matched_fill"]
    misplaced_fill = styles["misplaced_fill"]
    missing_fill = styles["missing_fill"]
    board_hdr_fill = styles["board_hdr_fill"]
    board_hdr_font = styles["board_hdr_font"]

    # Title block
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=6)
    c = ws.cell(row=1, column=1)
    c.value = f"Plan Coverage — {program}  ·  Scenario: {scenario.name}"
    c.fill = board_hdr_fill
    c.font = board_hdr_font
    c.alignment = Alignment(horizontal="center", vertical="center")
    for col in range(1, 7):
        ws.cell(row=1, column=col).fill = board_hdr_fill

    elective_fills = {
        slot: keys for slot, keys in (elective_fills or {}).items() if slot in plan_map
    }
    filling_keys = {key for keys in elective_fills.values() for key in keys}
    plan_map = {key: term for key, term in plan_map.items() if key not in filling_keys}

    matched_count = sum(1 for code in plan_map if course_status.get(code) == "matched")
    misplaced_count = sum(1 for code in plan_map if course_status.get(code) == "misplaced")
    missing_count = sum(1 for code in plan_map if code not in course_status)
    ws.cell(
        row=2,
        column=1,
        value=(
            f"{matched_count} matched  ·  "
            f"{misplaced_count} misplaced  ·  "
            f"{missing_count} missing  ·  "
            f"{len(out_of_plan_codes)} courses placed but not in this plan"
        ),
    ).font = Font(size=9, color="666666", italic=True)

    # Plan table
    row = 4
    for col_idx, hdr in enumerate(
        ["Plan Term", "Course", "Name", "Credits", "Status", "Placed On"], start=1
    ):
        cell = ws.cell(row=row, column=col_idx)
        cell.value = hdr
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = hdr_align
        cell.border = thin_border
    row += 1

    table_start_row = row
    plan_pairs = sorted(plan_map.items(), key=lambda kv: (kv[1], kv[0]))
    for code, plan_term in plan_pairs:
        if code in course_status:
            status = course_status[code]
        else:
            status = "missing"
        actual = sorted(course_board_terms.get(code, set()))
        if status == "matched":
            placed_on = f"T{plan_term} (matches plan)"
            row_fill = matched_fill
        elif status == "misplaced":
            placed_on = ", ".join(f"T{t}" for t in actual) or "?"
            row_fill = misplaced_fill
        else:
            placed_on = "—"
            row_fill = missing_fill
        fillers = [
            _course_code_from_key(key)
            for key in elective_fills.get(code, ())
            if key in course_status
        ]
        if fillers:
            placed_on = f"via {', '.join(fillers)} · {placed_on}"

        ws.cell(row=row, column=1, value=f"T{plan_term}").alignment = center_align
        ws.cell(row=row, column=2, value=_course_code_from_key(code)).font = bold_font
        ws.cell(
            row=row, column=3, value=_course_display_name(code, course_names)
        ).font = normal_font
        budget = budget_by_key.get(code) or next(
            (budget_by_key[k] for k in elective_fills.get(code, ()) if k in budget_by_key), None
        )
        budget_cred = budget.credit_hours if budget else 0
        ws.cell(row=row, column=4, value=budget_cred or 0).alignment = center_align
        ws.cell(row=row, column=5, value=status).alignment = center_align
        ws.cell(row=row, column=6, value=placed_on).alignment = center_align
        for col in range(1, 7):
            cell = ws.cell(row=row, column=col)
            cell.border = thin_border
            cell.fill = row_fill
        row += 1

    apply_outer_border(ws, table_start_row, 1, row - 1, 6)

    # Out-of-plan section (courses placed in scenario but not part of this plan)
    if out_of_plan_codes:
        row += 2
        ws.cell(
            row=row,
            column=1,
            value=f"Other courses placed in this scenario but not in {program}'s plan",
        ).font = bold_font
        row += 1
        for code in sorted(out_of_plan_codes):
            ws.cell(row=row, column=2, value=_course_code_from_key(code)).font = bold_font
            ws.cell(
                row=row, column=3, value=_course_display_name(code, course_names)
            ).font = normal_font
            row += 1

    ws.column_dimensions["A"].width = 11
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 35
    ws.column_dimensions["D"].width = 9
    ws.column_dimensions["E"].width = 12
    ws.column_dimensions["F"].width = 22
    ws.freeze_panes = "A5"
