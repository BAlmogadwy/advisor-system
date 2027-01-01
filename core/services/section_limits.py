"""
core/services/section_limits.py
The seat limits: the most students a section of a course may have (``SectionLimit``).

A limit is what ONE programme says for ONE side: AI plans CS211 with 30 men a
section and with 35 women (ADR-036). Only this module touches the table, and who
asks names the side, so a reader that forgets it fails at once and never sizes
the women by the men's number.

``saved_limits`` is the one reader. ``save_limits`` is the write path of two
screens, each through its own thin view: Section Planning
(``section_plan_views.section_plan_save_limits_view``) and DB Admin's
"Programme Capacities" panel (``db_admin_views.db_save_programme_limits_view``,
super admins only, one loaded programme, never widened). The third writer is the
plan import, for a file that has limits in it (``write_imported``).

A save writes only the programmes on screen and the side each change names; from
Section Planning one course may be widened, explicitly, to every programme that
teaches it. Nothing is written without a preview: the caller first asks for the
exact limits that would change (course, programme, side, old -> new), shows
them, and then commits with the token of that preview. If anything moved in
between, the commit is refused rather than writing something nobody saw.

Every changed row is recorded with ``record_audit_event`` inside the same
transaction as the write, so a failed audit write rolls the save back: the
change and its record exist together or not at all. The rows of both screens
are alike (same action, same details) apart from their ``source``. That
transaction is an ``audited_transaction``: it commits while holding the process
audit lock, so another request's audit row can neither deadlock with it nor
fork the chain.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from itertools import product
from typing import Any

from django.db import models

from core.models import ElectiveCourse, ProgrammeRequirement, SectionLimit
from core.services.audit import AuditUnavailable, audited_transaction, record_audit_event
from core.services.course_identity import normalize_course_name
from core.services.elective_validation import programme_variants
from core.services.student_helpers import is_elective_slot, normalize_code
from core.services.term_electives import SIDES

logger = logging.getLogger(__name__)

LIMIT_MIN = 1
LIMIT_MAX = 500
MAX_CHANGES = 300
MAX_PROGRAMS = 20
AUDIT_ACTION = "section_planning.limit_change"

SCOPE_PROGRAMMES = "programmes"
SCOPE_ALL = "all_programmes"

#: Where a save came from, recorded on each of its audit rows.
SOURCE_SECTION_PLANNING = "section_planning"
SOURCE_DB_ADMIN = "db_admin"


class LimitRequestError(ValueError):
    """A refused request, with a stable code the page translates."""

    def __init__(self, code: str, message: str, *, status: int = 400, **fields: Any) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.fields = fields

    def as_dict(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self), **self.fields}


class LimitConflict(RuntimeError):
    """A limit is no longer the one the confirmed preview showed."""


@dataclass(frozen=True)
class LimitChange:
    """One requested change: a course's new limit for one side (``None`` removes it)."""

    course_code: str
    side: str
    max_capacity: int | None
    all_programmes: bool


@dataclass(frozen=True)
class PlannedWrite:
    """One limit that WILL change, and exactly how."""

    program: str
    course_code: str
    side: str
    old: int | None
    new: int | None
    scope: str
    course_name: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "course_code": self.course_code,
            "course_name": self.course_name,
            "program": self.program,
            "side": self.side,
            "old": self.old,
            "new": self.new,
            "scope": self.scope,
        }


def _limits(
    programmes: Iterable[str], codes: Iterable[str], sides: Collection[str]
) -> models.QuerySet[SectionLimit]:
    if not sides or not set(sides) <= set(SIDES):
        raise ValueError(f"Name the side whose limits are wanted, M or F, not {sides!r}")
    return SectionLimit.objects.filter(
        programme__in=set(programmes), course_code__in=set(codes), side__in=set(sides)
    )


def _held(
    programmes: Iterable[str], codes: Iterable[str], sides: Collection[str]
) -> dict[tuple[str, str], int]:
    """The lowest number in the table for each programme and course code."""
    lowest: dict[tuple[str, str], int] = {}
    rows = _limits(programmes, codes, sides)
    for programme, code, limit in rows.values_list("programme", "course_code", "max_students"):
        lowest[programme, code] = min(limit, lowest.get((programme, code), limit))
    return lowest


def saved_limits(
    programmes: Iterable[str], codes: Iterable[str], *, sides: Collection[str]
) -> dict[tuple[str, str], int]:
    """What these programmes say of the courses they teach, by programme and course code.

    ``sides`` is the side that is planned. Both are named only for what is about both: an old
    timetable made for men and women together is sized by the lower of the two numbers.

    A limit outlives its course's place in the plan, so a plan that is taken in anew finds its
    limits again. Until the programme teaches the course it says nothing.
    """
    held = _held(programmes, codes, sides)
    taught = teaches(code for _programme, code in held) if held else {}
    return {key: limit for key, limit in held.items() if key[0] in taught.get(key[1], ())}


def limits_of_programme(programme: str) -> list[dict[str, Any]]:
    """The courses of one programme and what it says of each, for its men and for its women.

    The courses of its study plan, and after them the electives that have a limit of their own:
    the plan names only their slots, so a list of the plan alone would hide those limits.
    """
    fields = ("course_code", "course_name", "credit_hours")
    plan = ProgrammeRequirement.objects.filter(program=programme).order_by("course_code")
    rows: list[dict[str, Any]] = list(plan.values(*fields))
    planned = {normalize_code(row["course_code"]) for row in rows}
    held = SectionLimit.objects.filter(programme=programme).values_list("course_code", flat=True)
    left = {code for code, names in teaches(set(held) - planned).items() if programme in names}
    catalogue = list(ElectiveCourse.objects.order_by("course_code").values("programme", *fields))
    for owner in programme_variants(programme):
        for entry in catalogue:
            code = normalize_code(entry["course_code"])
            if code in left and normalize_code(entry["programme"]) == owner:
                left.remove(code)
                rows.append({field: entry[field] for field in fields})
    codes = [normalize_code(row["course_code"]) for row in rows]
    limits = {side: saved_limits([programme], codes, sides=(side,)) for side in SIDES}
    for row, code in zip(rows, codes, strict=True):
        row["limits"] = {side: limits[side].get((programme, code)) for side in SIDES}
    return rows


def teaches(codes: Iterable[str]) -> dict[str, dict[str, str]]:
    """Course code -> the programmes that teach it, each with its own name for the course.

    A programme teaches what its study plan names, and what its catalogue has for the plan's
    electives: AI463 has no row in the plan of AI, and a limit of its own all the same.
    """
    wanted = set(codes)
    found: dict[str, dict[str, str]] = defaultdict(dict)
    with_electives = set()
    for program, code, name, kind in ProgrammeRequirement.objects.values_list(
        "program", "course_code", "course_name", "type"
    ):
        if is_elective_slot(kind):
            with_electives.add(program)
        if (norm := normalize_code(code)) in wanted:
            found[norm][program] = str(name or "").strip()
    catalogue: dict[str, dict[str, str]] = defaultdict(dict)
    for entry in ElectiveCourse.objects.all():
        if (norm := normalize_code(entry.course_code)) in wanted:
            catalogue[normalize_code(entry.programme)][norm] = str(entry.course_name or "").strip()
    for program in with_electives:
        # A later version of a plan (AI2) takes the electives of the one before it.
        for owner in programme_variants(program):
            for code, name in catalogue.get(owner, {}).items():
                found[code].setdefault(program, name)
    return dict(found)


def _limit_value(raw: object, course_code: str) -> int | None:
    if raw is None:
        return None
    # bool is an int in Python; a checkbox value must never become a seat limit.
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise LimitRequestError(
            "invalid_limit",
            f"The limit for {course_code} must be a whole number from {LIMIT_MIN} to {LIMIT_MAX}.",
            course_code=course_code,
        )
    if not LIMIT_MIN <= raw <= LIMIT_MAX:
        raise LimitRequestError(
            "invalid_limit",
            f"The limit for {course_code} must be a whole number from {LIMIT_MIN} to {LIMIT_MAX}.",
            course_code=course_code,
        )
    return raw


def known_programmes() -> dict[str, str]:
    """Normalised programme code -> the spelling stored on its requirement rows."""
    stored: dict[str, str] = {}
    for program in ProgrammeRequirement.objects.values_list("program", flat=True).distinct():
        norm = normalize_code(program)
        if norm:
            stored.setdefault(norm, str(program))
    return stored


def parse_limit_request(
    body: object, *, one_programme: bool = False
) -> tuple[list[str], list[LimitChange]]:
    """Validate a save request; returns (programmes on screen, requested changes).

    ``one_programme`` is DB Admin's shape: exactly one programme (the one its
    rows were loaded for) and no change widened to every programme.
    """
    if not isinstance(body, dict):
        raise LimitRequestError("invalid_json", "The request body must be a JSON object.")

    raw_programs = body.get("programs")
    if not isinstance(raw_programs, list) or not raw_programs:
        raise LimitRequestError(
            "programs_required", "Choose a programme first: limits are saved per programme."
        )
    if len(raw_programs) > (1 if one_programme else MAX_PROGRAMS):
        raise LimitRequestError("programs_required", "Too many programmes in one save.")
    stored = known_programmes()
    programs: list[str] = []
    for raw in raw_programs:
        norm = normalize_code(raw) if isinstance(raw, str) else ""
        if not norm or norm not in stored:
            raise LimitRequestError(
                "unknown_program", f"Unknown programme: {raw}.", program=str(raw)
            )
        if stored[norm] not in programs:
            programs.append(stored[norm])

    raw_changes = body.get("changes")
    if not isinstance(raw_changes, list) or not raw_changes:
        raise LimitRequestError("changes_required", "There is nothing to save.")
    if len(raw_changes) > MAX_CHANGES:
        raise LimitRequestError(
            "too_many_changes",
            f"Save at most {MAX_CHANGES} courses at a time.",
            max=MAX_CHANGES,
        )
    changes: list[LimitChange] = []
    seen: set[tuple[str, str]] = set()
    for raw in raw_changes:
        if not isinstance(raw, dict) or not isinstance(raw.get("course_code"), str):
            raise LimitRequestError("invalid_course", "A change is missing its course code.")
        code = normalize_code(raw["course_code"])
        if not code:
            raise LimitRequestError("invalid_course", "A change is missing its course code.")
        side = raw.get("side")
        if side not in SIDES:
            # A page from before men and women had limits of their own sends none.
            raise LimitRequestError(
                "side_required",
                f"Say whose limit it is for {code}, M (men) or F (women). Load the page again.",
                course_code=code,
            )
        if (code, side) in seen:
            raise LimitRequestError(
                "duplicate_course", f"{code} appears twice in one save.", course_code=code
            )
        seen.add((code, side))
        if "max_capacity" not in raw:
            raise LimitRequestError(
                "invalid_limit",
                f"The limit for {code} must be a whole number from {LIMIT_MIN} to {LIMIT_MAX}.",
                course_code=code,
            )
        all_programmes = raw.get("all_programmes", False)
        if not isinstance(all_programmes, bool):
            raise LimitRequestError(
                "invalid_scope",
                f"The scope for {code} must be true or false.",
                course_code=code,
            )
        if all_programmes and one_programme:
            raise LimitRequestError(
                "invalid_scope",
                f"{code} can only be saved for the programme that was loaded.",
                course_code=code,
            )
        changes.append(
            LimitChange(
                course_code=code,
                side=side,
                max_capacity=_limit_value(raw.get("max_capacity"), code),
                all_programmes=all_programmes,
            )
        )
    return programs, changes


def plan_limit_writes(
    programs: list[str], changes: Iterable[LimitChange]
) -> tuple[list[PlannedWrite], int]:
    """The limits that would change, and how many of those asked for already match.

    Scope is the programmes on screen. A change flagged ``all_programmes``
    widens THAT course to every programme that teaches it, and only that one:
    a programme that has another course under the same code (AI492 is a
    graduation project in AI and co-op training in AI2) is left alone. A course
    the programmes on screen do not teach is refused: the page only offers
    courses it shows, so anything else is a stale or forged request. Each
    planned write carries the programme's own course name, so the confirmation
    shows what it is about.
    """
    changes = list(changes)
    taught = teaches(change.course_code for change in changes)
    teachers = {program for names in taught.values() for program in names}
    held = {side: _held(teachers, taught, (side,)) for side in {c.side for c in changes}}
    on_screen = set(programs)
    writes: list[PlannedWrite] = []
    unchanged = 0
    for change in changes:
        code = change.course_code
        names = taught.get(code, {})
        shown = {program: name for program, name in names.items() if program in on_screen}
        if not shown:
            raise LimitRequestError(
                "course_not_in_programmes",
                f"{code} is not taught by {', '.join(programs)}.",
                course_code=code,
            )
        targets = shown
        if change.all_programmes:
            targets = {p: name for p, name in names.items() if _same_course(code, name, shown)}
        for program, name in targets.items():
            old = held[change.side].get((program, code))
            if old == change.max_capacity:
                unchanged += 1
                continue
            writes.append(
                PlannedWrite(
                    program=program,
                    course_code=code,
                    side=change.side,
                    old=old,
                    new=change.max_capacity,
                    scope=SCOPE_ALL if change.all_programmes else SCOPE_PROGRAMMES,
                    course_name=name,
                )
            )
    writes.sort(key=lambda w: (w.course_code, w.program, SIDES.index(w.side)))
    return writes, unchanged


def _same_course(code: str, name: str, shown: Mapping[str, str]) -> bool:
    """Is it the course a programme on screen teaches under the same code?

    Same code and same name (``planner_course_key``'s reading of a name). One
    with no name cannot be told apart, so it counts as the same course; the
    confirmation still names every one.
    """
    mine = _name_of(code, name)
    others = {_name_of(code, other) for other in shown.values()}
    return not mine or "" in others or mine in others


def _name_of(code: str, name: str) -> str:
    """A course name as ``planner_course_key`` reads it ("" when it is only the code)."""
    read = normalize_course_name(name)
    return "" if read == code else read


def preview_token(programs: list[str], writes: Iterable[PlannedWrite]) -> str:
    """A fingerprint of exactly what a preview showed; the commit must match it."""
    canonical = json.dumps(
        {
            "programs": sorted(programs),
            "writes": [[w.program, w.course_code, w.side, w.old, w.new, w.scope] for w in writes],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def apply_limit_writes(
    writes: list[PlannedWrite],
    *,
    audit: Callable[[PlannedWrite, int, int], object],
) -> None:
    """Write every planned limit and its audit record, all or nothing.

    Each write is conditional on the limit still being the previewed one, so a
    concurrent change raises ``LimitConflict`` instead of being overwritten.
    ``audit`` runs inside the same transaction after each write; whatever it
    raises rolls every one of this save back. The transaction holds the
    process audit lock until it has committed (``audited_transaction``).
    """
    total = len(writes)
    with audited_transaction():
        for position, write in enumerate(writes, 1):
            if not _write(write.program, write.course_code, write.side, write.old, write.new):
                raise LimitConflict(
                    f"{write.program} {write.course_code} changed after it was reviewed."
                )
            audit(write, position, total)


def _write(program: str, code: str, side: str, old: int | None, new: int | None) -> bool:
    """Put ``new`` in the place of ``old``; no row is no limit. False when it is not ``old``."""
    if old is None:
        _row, created = SectionLimit.objects.get_or_create(
            programme=program, course_code=code, side=side, defaults={"max_students": new}
        )
        return created
    held = _limits([program], [code], (side,)).filter(max_students=old)
    return (held.delete()[0] if new is None else held.update(max_students=new)) == 1


def limit_in_a_file(text: object, course_code: str) -> int | None:
    """A limit as a plan file has it: a number, or nothing. Any other word is refused."""
    typed = str(text or "").strip()
    return _limit_value(int(typed) if typed.isdecimal() else typed or None, course_code)


def write_imported(program: str, limits: Mapping[str, int | None]) -> list[dict[str, Any]]:
    """The limits that came in a plan file, each for men and for women; answers what changed.

    What the file says holds, whatever was saved before. Part of the import's own transaction,
    whose audit record has the answer.
    """
    changed = []
    held = {side: _held([program], limits, (side,)) for side in SIDES}
    # Row by row in the order of a save, so that an import and a save never wait for each other.
    for code, side in product(sorted(limits), SIDES):
        old, new = held[side].get((program, code)), limits[code]
        if old == new:
            continue
        if new is None:
            _limits([program], [code], (side,)).delete()
        else:
            SectionLimit.objects.update_or_create(
                programme=program,
                course_code=code,
                side=side,
                defaults={"max_students": new},
            )
        changed.append({"course_code": code, "side": side, "old": old, "new": new})
    return changed


@dataclass(frozen=True)
class LimitSaveContext:
    """Who saves, and from where: every audit row of the save records it."""

    actor_username: str
    actor_role: str
    endpoint: str
    method: str
    source: str


@dataclass(frozen=True)
class LimitSaveResult:
    """The answer to one preview or commit: an HTTP status and its JSON body."""

    status: int
    body: dict[str, Any]


def save_limits(
    body: object, context: LimitSaveContext, *, one_programme: bool = False
) -> LimitSaveResult:
    """Preview, or commit, one save request. The whole write path of both screens.

    Request body::

        {
          "programs": ["AI"],                       # the programmes on screen
          "changes": [                              # each for the men or for the women
            {"course_code": "AI491", "side": "M", "max_capacity": 6},
            {"course_code": "CS211", "side": "M", "max_capacity": 30, "all_programmes": true},
            {"course_code": "CS323", "side": "F", "max_capacity": null}   # remove the limit
          ],
          "dry_run": true,                          # preview: nothing is written
          "preview_token": "…"                      # commit: the token of that preview
        }

    A preview answers the exact limits that would change (course, programme,
    side, old -> new, scope). A commit is refused (409 ``preview_stale``) unless its
    token matches what the same request would change now, so the user always
    confirmed exactly what is written. Every changed row is audited in the same
    transaction; if the audit write fails nothing is saved (503).
    """
    try:
        programs, changes = parse_limit_request(body, one_programme=one_programme)
        writes, unchanged = plan_limit_writes(programs, changes)
    except LimitRequestError as exc:
        return LimitSaveResult(exc.status, exc.as_dict())
    assert isinstance(body, dict)  # parse_limit_request refused anything else

    token = preview_token(programs, writes)
    preview = {
        "programs": programs,
        "changes": [write.as_dict() for write in writes],
        "unchanged": unchanged,
        "preview_token": token,
    }
    if body.get("dry_run") is True:
        return LimitSaveResult(200, {"ok": True, "dry_run": True, **preview})

    if body.get("preview_token") != token:
        return LimitSaveResult(
            409,
            {
                "ok": False,
                "code": "preview_stale",
                "error": "The saved limits changed since they were reviewed. Review them again.",
                **preview,
            },
        )

    def _audit(write: PlannedWrite, position: int, total: int) -> None:
        record_audit_event(
            actor_username=context.actor_username,
            actor_role=context.actor_role,
            action=AUDIT_ACTION,
            endpoint=context.endpoint,
            method=context.method,
            status="success",
            details={
                **write.as_dict(),
                "programs_on_screen": programs,
                "batch": token[:16],
                "position": position,
                "of": total,
                "source": context.source,
            },
        )

    try:
        apply_limit_writes(writes, audit=_audit)
    except LimitConflict:
        return LimitSaveResult(
            409,
            {
                "ok": False,
                "code": "limit_changed",
                "error": "A limit changed while saving. Nothing was saved; review again.",
            },
        )
    except AuditUnavailable:
        return LimitSaveResult(
            503,
            {
                "ok": False,
                "code": "audit_unavailable",
                "error": "Couldn't record the change in the audit log, so nothing was saved.",
            },
        )

    logger.info(
        "save_limits: source=%s user=%s programs=%s changed=%d unchanged=%d batch=%s",
        context.source,
        context.actor_username,
        programs,
        len(writes),
        unchanged,
        token[:16],
    )
    return LimitSaveResult(
        200,
        {
            "ok": True,
            "dry_run": False,
            "programs": programs,
            "changed": [write.as_dict() for write in writes],
            "changed_count": len(writes),
            "unchanged": unchanged,
        },
    )
