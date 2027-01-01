"""Term-scoped elective publication and selection rules.

Each side has a list of its own (``term_electives``), so every question here names the side.

These rules govern new choices. Historical academic evidence has a separate
reader in academic_state and is deliberately not rewritten by this service.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from copy import copy
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Any

from django.db import connection, transaction

from core.models import (
    ElectiveCourse,
    ElectiveMappingScope,
    ProgrammeRequirement,
    TermElective,
)
from core.services.student_helpers import is_elective_slot, normalize_code
from core.services.term_electives import SIDES, offered, replace_rows

#: Lists as somebody is still choosing them, by programme and side: the slot and the catalogue
#: entry of each row (``ElectiveSelection.replacement``).
UnsavedLists = Mapping[tuple[str, str], Sequence[tuple[str, int]]]


@dataclass(frozen=True)
class MappingProblem:
    code: str
    message: str
    row: int | None = None


class ElectiveMappingError(ValueError):
    def __init__(self, problems: list[MappingProblem]) -> None:
        self.problems = problems
        super().__init__("; ".join(problem.message for problem in problems))

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.problems[0].code,
            "error": str(self),
            "errors": [asdict(p) for p in self.problems],
        }


class ElectiveListChanged(ElectiveMappingError):
    """Somebody else has saved the list since the person who is saving it now has read it."""

    def __init__(self) -> None:
        super().__init__(
            [MappingProblem("LIST_CHANGED", "Somebody else has changed this list meanwhile.")]
        )


def programme_variants(program: str) -> tuple[str, ...]:
    """Keep the supported curriculum-version fallback (for example AI2 -> AI)."""
    program = normalize_code(program)
    if program.endswith("2") and len(program) > 1:
        return program, program[:-1]
    return (program,)


def catalogue_electives(program: str, codes: Collection[str]) -> dict[str, ElectiveCourse]:
    """The catalogue's entry of each of those courses for one plan: its own, or else that of the
    plan it is a later version of. AI2 takes the electives of AI, and so what comes before them."""
    variants = programme_variants(program)
    owned: dict[str, dict[str, ElectiveCourse]] = {owner: {} for owner in variants}
    # A few dozen in all, and typed by hand: they are compared as `ElectiveSelection` does.
    for entry in ElectiveCourse.objects.all():
        owner, code = normalize_code(entry.programme), normalize_code(entry.course_code)
        if owner in owned and code in codes:
            owned[owner][code] = entry
    return {code: entry for owner in reversed(variants) for code, entry in owned[owner].items()}


def asked_before(prerequisites_csv: str | None) -> list[str]:
    """What the catalogue asks before an elective: courses, or a number of hours."""
    return [code for part in (prerequisites_csv or "").split(",") if (code := normalize_code(part))]


def prerequisites_of(elective: ElectiveCourse) -> list[str]:
    return asked_before(elective.prerequisites_csv)


def validate_scope(year: Any, term: Any, program: Any) -> tuple[str, int, str]:
    problems = []
    year = str(year).strip() if isinstance(year, str | int) and not isinstance(year, bool) else ""
    term_text = (
        str(term).strip() if isinstance(term, str | int) and not isinstance(term, bool) else ""
    )
    program = normalize_code(program) if isinstance(program, str) else ""
    if len(year) != 4 or not year.isascii() or not year.isdigit():
        problems.append(MappingProblem("BAD_YEAR", "academic_year must contain four digits"))
    if term_text not in {"1", "2", "3"}:
        problems.append(MappingProblem("BAD_TERM", "term must be 1, 2 or 3"))
    if not program:
        problems.append(MappingProblem("BAD_PROGRAMME", "programme is required"))
    if problems:
        raise ElectiveMappingError(problems)
    return year, int(term_text), program


def option_problems(
    program: str, slot_credits: int | None, options: Sequence[Mapping[str, Any]]
) -> list[str]:
    """A missing/zero credit value cannot establish compatibility for a new choice."""
    problems = []
    allowed = programme_variants(program)
    unowned = sorted({o["course_code"] for o in options if not normalize_code(o["programme"])})
    foreign = sorted(
        {
            normalize_code(o["programme"])
            for o in options
            if normalize_code(o["programme"]) and normalize_code(o["programme"]) not in allowed
        }
    )
    if unowned:
        problems.append(f"catalogue entry has no programme: {', '.join(unowned[:3])}")
    if foreign:
        problems.append(f"cross-programme mapping from {', '.join(foreign)}")
    if not slot_credits or slot_credits < 0:
        problems.append("slot credits must be a verified positive integer")
    unknown = sorted(
        {o["course_code"] for o in options if not o["credit_hours"] or o["credit_hours"] < 0}
    )
    if unknown:
        problems.append(
            f"course credits must be a verified positive integer: {', '.join(unknown[:3])}"
        )
    wrong = sorted(
        {
            o["course_code"]
            for o in options
            if slot_credits and o["credit_hours"] and o["credit_hours"] != slot_credits
        }
    )
    if wrong:
        problems.append(f"credit mismatch (slot {slot_credits}h): {', '.join(wrong[:3])}")
    return problems


class ElectiveSelection:
    """One fresh, bounded set of catalogue/requirements/mappings for a request.

    ``side`` is whose list it is, "M" or "F"; "" for a student without a side on file, for
    whom nothing is published. ``unsaved`` lists stand in the place of those on file.

    Canonical matching happens in Python because the legacy TextFields allow
    whitespace and case variants. Never let a dict silently pick one ambiguous
    identity. This is three queries for all slots, rather than three per slot.
    """

    def __init__(
        self,
        program: str,
        year: str,
        term: int | str,
        *,
        side: str,
        unsaved: UnsavedLists | None = None,
    ) -> None:
        self.year, self.term, self.program = validate_scope(year, term, program)
        self.variants = programme_variants(self.program)
        self.unsaved = unsaved or {}
        self.requirements: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in ProgrammeRequirement.objects.values(
            "id",
            "program",
            "course_code",
            "course_name",
            "type",
            "credit_hours",
            "programme_term",
        ):
            if normalize_code(row["program"]) == self.program:
                self.requirements[normalize_code(row["course_code"])].append(row)
        self.catalogue: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
        self.by_id: dict[int, Mapping[str, Any]] = {}
        for course in ElectiveCourse.objects.values(
            "id", "programme", "course_code", "course_name", "credit_hours", "prerequisites_csv"
        ):
            self.by_id[course["id"]] = course
            self.catalogue[
                (normalize_code(course["programme"]), normalize_code(course["course_code"]))
            ].append(course)
        self._read_list(side)

    def _read_list(self, side: str) -> None:
        self.side = side
        self.mappings: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        chosen = {
            owner: self.unsaved[owner, side]
            for owner in self.variants
            if (owner, side) in self.unsaved
        }
        for row in offered(self.year, self.term, side).values(
            "id", "programme", "placeholder_code", "elective_id"
        ):
            owner = normalize_code(row["programme"])
            if owner in self.variants and owner not in chosen:
                self.mappings[normalize_code(row["placeholder_code"])].append(row)
        for owner, pairs in chosen.items():
            for number, (slot, entry) in enumerate(pairs):
                self.mappings[slot].append(
                    {
                        "id": number,
                        "programme": owner,
                        "placeholder_code": slot,
                        "elective_id": entry,
                    }
                )

    def for_side(self, side: str) -> ElectiveSelection:
        """The same plan and catalogue with the list of another side."""
        other = copy(self)
        other._read_list(side)
        return other

    def rows_under(self, owner: str) -> list[Mapping[str, Any]]:
        """The rows that stand under one programme: this very one, whose rows a save replaces,
        or the one it is a later version of."""
        return [
            row
            for rows in self.mappings.values()
            for row in rows
            if normalize_code(row["programme"]) == owner
        ]

    def requirement(self, code: str) -> tuple[Mapping[str, Any] | None, list[str]]:
        rows = self.requirements.get(normalize_code(code), [])
        if len(rows) > 1:
            return None, ["ambiguous canonical placeholder identity"]
        if not rows or not is_elective_slot(rows[0]["type"]):
            return None, ["not an elective slot for this programme"]
        return rows[0], []

    def catalogue_option(self, code: str) -> tuple[Mapping[str, Any] | None, list[str]]:
        code = normalize_code(code)
        for owner in self.variants:
            rows = self.catalogue.get((owner, code), [])
            if len(rows) > 1:
                return None, ["ambiguous canonical catalogue identity"]
            if rows:
                return rows[0], []
        if any(key[1] == code for key in self.catalogue):
            return None, ["course has no compatible catalogue owner"]
        return None, ["course not found in catalogue"]

    def courses(self) -> dict[str, Mapping[str, Any]]:
        """Every course of the catalogue that is this plan's to offer, by its code."""
        codes = sorted({code for owner, code in self.catalogue if owner in self.variants})
        return {
            code: {**option, "course_code": code}
            for code in codes
            if (option := self.catalogue_option(code)[0]) is not None
        }

    def resolve(self, slot: str) -> tuple[str, list[dict[str, Any]], list[str]]:
        slot = normalize_code(slot)
        requirement, problems = self.requirement(slot)
        if requirement is None:
            return (
                (
                    "INVALID_MAPPING"
                    if self.requirements.get(slot) and len(self.requirements[slot]) > 1
                    else "NOT_PUBLISHED"
                ),
                [],
                problems,
            )
        mappings = self.mappings.get(slot, [])
        if not mappings:
            return "NOT_PUBLISHED", [], []
        options = []
        seen: dict[str, tuple[str, int]] = {}
        # Exact-programme publication wins when both it and the base publication
        # name one course; the other base-programme options remain available.
        for mapping in sorted(
            mappings, key=lambda row: (normalize_code(row["programme"]) != self.program, row["id"])
        ):
            option = self.by_id.get(mapping["elective_id"])
            if option is None:
                problems.append("mapping resolves to no course")
                continue
            code = normalize_code(option["course_code"])
            if not code:
                problems.append("catalogue course code is missing")
                continue
            mapping_owner = normalize_code(mapping["programme"])
            if code in seen:
                previous_owner, previous_id = seen[code]
                if previous_owner == mapping_owner and previous_id != option["id"]:
                    problems.append("ambiguous normalized option in one publication")
                continue
            seen[code] = (mapping_owner, option["id"])
            identity = (normalize_code(option["programme"]), code)
            if len(self.catalogue[identity]) != 1:
                problems.append("ambiguous canonical catalogue identity")
            options.append({**option, "course_code": code})
        problems.extend(option_problems(self.program, requirement["credit_hours"], options))
        if problems:
            return "INVALID_MAPPING", [], list(dict.fromkeys(problems))
        return "READY", sorted(options, key=lambda row: row["course_code"]), []

    def replacement(self, mappings: Any) -> list[tuple[str, int]]:
        if not isinstance(mappings, list):
            raise ElectiveMappingError(
                [MappingProblem("BAD_MAPPINGS", "mappings must be an explicit array")]
            )
        if not self.requirements:
            raise ElectiveMappingError(
                [MappingProblem("UNKNOWN_PROGRAMME", "programme has no declared requirements")]
            )
        problems = []
        planned = []
        seen = set()
        for index, row in enumerate(mappings, 1):
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("placeholder_code"), str)
                or not isinstance(row.get("course_code"), str)
            ):
                problems.append(
                    MappingProblem(
                        "BAD_ROW",
                        "each mapping needs placeholder_code and course_code strings",
                        index,
                    )
                )
                continue
            slot, code = normalize_code(row["placeholder_code"]), normalize_code(row["course_code"])
            if not slot or not code:
                problems.append(
                    MappingProblem(
                        "BAD_ROW", "placeholder_code and course_code must be nonempty", index
                    )
                )
                continue
            if (slot, code) in seen:
                problems.append(MappingProblem("DUPLICATE", "duplicate normalized mapping", index))
                continue
            seen.add((slot, code))
            requirement, slot_errors = self.requirement(slot)
            option, course_errors = self.catalogue_option(code)
            errors = slot_errors + course_errors
            if requirement is not None and option is not None:
                errors.extend(option_problems(self.program, requirement["credit_hours"], [option]))
                planned.append((slot, option["id"]))
            problems.extend(
                MappingProblem("INVALID_MAPPING", f"{slot} -> {code}: {error}", index)
                for error in errors
            )
        if problems:
            raise ElectiveMappingError(problems)
        return planned


def _lock_validation_inputs() -> None:
    if connection.vendor == "postgresql":
        # A row lock cannot prevent insertion of a conflicting canonical alias.
        # These infrequent admin replacements hold shared table locks while
        # checking the catalogue: other readers still run, catalogue writers
        # wait until commit. SQLite's configured IMMEDIATE transaction supplies
        # the corresponding writer exclusion.
        tables = ", ".join(
            connection.ops.quote_name(model._meta.db_table)
            for model in (ElectiveCourse, ProgrammeRequirement)
        )
        with connection.cursor() as cursor:
            cursor.execute(f"LOCK TABLE {tables} IN SHARE MODE")


def pairs_in(rows: Iterable[Mapping[str, Any]]) -> list[tuple[str, int]]:
    """The slot and the catalogue entry of each row, in order."""
    return sorted((normalize_code(row["placeholder_code"]), row["elective_id"]) for row in rows)


def list_version(pairs: Iterable[tuple[str, int]]) -> str:
    """Changes with every change of a list. Who reads a list to edit it gets it, and sends it
    back with the edited one."""
    return sha256(repr(sorted(pairs)).encode()).hexdigest()[:16]


def replace_mappings(
    year: Any, term: Any, program: Any, mappings: Any, *, side: str, seen: str
) -> dict[str, Any]:
    """Save the whole list of one side; the other side's stays as it is.

    ``seen`` is the ``list_version`` of the list that was edited. When the list on file is
    another one by now, ``ElectiveListChanged`` is raised and nothing is saved.
    """
    year, term, program = validate_scope(year, term, program)
    if side not in SIDES:
        raise ElectiveMappingError([MappingProblem("BAD_SIDE", "section must be M or F")])
    if not isinstance(mappings, list):
        raise ElectiveMappingError(
            [MappingProblem("BAD_MAPPINGS", "mappings must be an explicit array")]
        )
    with transaction.atomic():
        scope, _ = ElectiveMappingScope.objects.get_or_create(
            academic_year=year, term=term, programme=program
        )
        ElectiveMappingScope.objects.select_for_update().get(pk=scope.pk)
        _lock_validation_inputs()
        selection = ElectiveSelection(program, year, term, side=side)
        planned = selection.replacement(mappings)
        current = selection.rows_under(program)
        old = pairs_in(current)
        unchanged = old == sorted(planned)
        if not unchanged:
            if seen != list_version(old):
                raise ElectiveListChanged
            replace_rows(
                [row["id"] for row in current],
                [
                    TermElective(
                        academic_year=year,
                        term=term,
                        side=side,
                        programme=program,
                        placeholder_code=slot,
                        elective_id=elective_id,
                    )
                    for slot, elective_id in planned
                ],
            )
        from core.services.reporting import clear_aggregate_cache
        from core.services.section_programmes import give_electives_their_sections

        give_electives_their_sections(year, term, program, side=side)
        transaction.on_commit(clear_aggregate_cache)

        def courses(pairs: Iterable[tuple[str, int]]) -> dict[str, list[str]]:
            found: dict[str, list[str]] = {}
            for slot, elective_id in sorted(pairs):
                code = normalize_code(selection.by_id[elective_id]["course_code"])
                found.setdefault(slot, []).append(code)
            return found

        return {
            "ok": True,
            "programme": program,
            "academic_year": year,
            "term": term,
            "section": side,
            "version": list_version(planned),
            "cleared": 0 if unchanged else len(old),
            "created": 0 if unchanged else len(planned),
            "retained": len(planned) if unchanged else 0,
            "total": len(planned),
            "before": courses(old),
            "after": courses(planned),
            "errors": [],
        }
