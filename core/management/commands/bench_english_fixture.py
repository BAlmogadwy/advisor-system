"""Build the English access incident on a database COPY, for the timetable benchmark.

    python manage.py bench_english_fixture --database C:/copies/inc.sqlite3 \\
        --from 666 --shape incident [--rename ENG101] [--name NAME] [--replace]

Run it on a COPY of the database: it refuses the repository's own ``db.sqlite3`` with the
refusal ``bench_timetable`` uses (``point_default_database_at``, the same function). Inside that
copy it copies scenario ``--from`` with the project's own scenario copy
(``copy_timetable_scenario``) and turns the COPY into the shape of production scenario 63's
incident (``docs/ENGLISH-ACCESS-DOR.md`` A.9); the ``--from`` scenario is never changed:

* ENG102: two sections of 50 seats (budget 2 x 50), S1 and S2, both on the PM bundle
  (SUN/MON/WED/THU 13:00-16:00); every other ENG102 section is removed;
* STAT103: two sections of 50 seats (budget 2 x 50) with ONE teacher (a department pin on S1
  and S2), S1 on MON/WED 16:00-17:15 and S2 on MON/WED 14:45-16:00, inside the English window;
  every other STAT103 section is removed, and so is every teacher row of STAT103 and of the
  removed sections. Each new meeting keeps its section's room where the room is free at that
  day and time in the scenario, else that meeting is left unroomed.

``--rename ENG101`` then renames every ENG102 value of the copy's rows to ENG101 (code, planner
key and course name): sections, budget, teacher rows and the demand
(``ScenarioStudentCourseRequest``, the rows ``load_scenario_course_demands`` reads, and the
``ScenarioStudentMap`` lists), so the same incident can be measured under the other English
code. A value is renamed when it IS one of those three, in any case (JSON keys and values
included); a value that only mentions ENG102 (free text) is not. The copy is checked
afterwards and the command refuses, writing nothing, if any value still names ENG102 (any
case), any course key still decodes to it, or a section's code columns still spell it split
in two (``ENG`` / ``102``). The scenario row itself (its name and notes) is a label, not
course data, and is left as it is.

It prints the new scenario's id (``bench_timetable --scenarios`` takes integers) and, on
stderr, the incident board's English access measure (V, B). It refuses a target name that
exists already unless ``--replace``, which deletes that scenario first (never ``--from``).
Everything is written in one transaction: a refusal half-way leaves the copy as it was.
"""

from __future__ import annotations

import json
import re
from typing import Any

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import models, transaction

from core.management.commands import bench_timetable

INCIDENT_ENGLISH = "ENG102"
INCIDENT_CO_COURSE = "STAT103"
INCIDENT_SEATS = 50
INCIDENT_LABELS = ("S1", "S2")
#: ENG102's two sections, both on the policy's PM bundle.
ENGLISH_PM = tuple((day, "13:00", "16:00") for day in ("SUN", "MON", "WED", "THU"))
#: STAT103 S1 beside either English bundle (class N), S2 inside the PM one (class A).
CO_COURSE_TIMES = {
    "S1": (("MON", "16:00", "17:15"), ("WED", "16:00", "17:15")),
    "S2": (("MON", "14:45", "16:00"), ("WED", "14:45", "16:00")),
}
TEACHER_NAME = "BENCH STAT103 ONE TEACHER"
SHAPES = ("incident",)


def _minutes(text: str) -> int:
    hours, minutes = str(text).split(":")[:2]
    return int(hours) * 60 + int(minutes)


def _code_pattern(code: str) -> re.Pattern:
    """``code`` as a whole course code: ENG102 in ``ENG102::X`` or ``ENG102_S1``, never in
    ``ENG1020``."""
    return re.compile(rf"(?<![A-Z0-9]){re.escape(code)}(?![A-Z0-9])", re.IGNORECASE)


def scenario_tables() -> list[tuple[type[models.Model], str]]:
    """Every table of a scenario's course data, as ``(model, filter path to the scenario id)``:
    every model with a foreign key to the scenario, and every model hanging off one of its
    boards or sections. Read from the models, so a table added later is covered. The scenario
    row itself is not one of them."""
    from core.models import DeliveryBoard, TermSection, TimetableScenario

    owners = {TimetableScenario: "", DeliveryBoard: "__scenario", TermSection: "__scenario"}
    found: dict[type[models.Model], str] = {}
    for model in apps.get_models():
        for field in model._meta.concrete_fields:
            related = getattr(field, "related_model", None)
            if isinstance(field, models.ForeignKey) and related in owners:
                found.setdefault(model, f"{field.name}{owners[related]}")
    return sorted(found.items(), key=lambda item: item[0]._meta.label)


def _value_fields(model: type[models.Model]) -> list[models.Field]:
    return [
        field
        for field in model._meta.concrete_fields
        if not field.primary_key and not isinstance(field, models.ForeignKey)
    ]


def rows_naming(scenario_id: int, code: str) -> list[str]:
    """``model#pk.field`` of every value of the scenario's course data that names ``code``."""
    pattern = _code_pattern(code)
    hits: list[str] = []
    for model, path in scenario_tables():
        fields = _value_fields(model)
        for row in model.objects.filter(**{path: scenario_id}).order_by("pk"):
            for field in fields:
                value = getattr(row, field.attname)
                if isinstance(value, dict | list):
                    value = json.dumps(value)
                if isinstance(value, str) and pattern.search(value):
                    hits.append(f"{model.__name__}#{row.pk}.{field.name}")
    return hits


def _renamed(value: Any, mapping: dict[str, str]) -> Any:
    """``value`` with every string that equals a key of ``mapping`` whatever its case
    replaced, inside JSON too (dict keys included). ``mapping``'s keys are casefolded. The
    replacement keeps an all-upper or all-lower value's case (``eng102`` -> ``eng101``);
    a mixed-case value takes the replacement as given. A string that only CONTAINS a key is
    left alone (the self-check after the rename refuses it)."""
    if isinstance(value, str):
        new = mapping.get(value.casefold())
        if new is None:
            return value
        if value.isupper():
            return new.upper()
        if value.islower():
            return new.lower()
        return new
    if isinstance(value, list):
        return [_renamed(item, mapping) for item in value]
    if isinstance(value, dict):
        return {_renamed(k, mapping): _renamed(v, mapping) for k, v in value.items()}
    return value


def split_code_rows(scenario_id: int, code: str) -> list[str]:
    """``TermSection#pk`` of every section of the scenario whose code COLUMNS, read without
    its planner key, spell ``code``, also when they split it in two (``course_code`` ENG,
    ``course_number`` 102: no single value names the code, so :func:`rows_naming` cannot see
    it, and a renamed key would leave the row half renamed)."""
    from core.models import TermSection
    from core.services.course_identity import course_display_code

    return [
        f"TermSection#{pk}"
        for pk, raw, number in TermSection.objects.filter(scenario_id=scenario_id)
        .order_by("pk")
        .values_list("pk", "course_code", "course_number")
        if course_display_code("", raw, number) == code
    ]


def course_key_with_code(scenario_id: int, code: str) -> str:
    """The one planner course key of the scenario whose registrar code is ``code``."""
    keys = course_keys_with_code(scenario_id, code)
    if len(keys) != 1:
        raise CommandError(
            f"the incident needs exactly one {code} course in the scenario, found {sorted(keys)}"
        )
    return next(iter(keys))


def course_keys_with_code(scenario_id: int, code: str) -> set[str]:
    """Every planner course key of the scenario's budgets and sections whose registrar code
    (``course_display_code``, however the row splits it) is ``code``."""
    from core.models import ScenarioSectionBudget, TermSection
    from core.services.course_identity import course_display_code

    keys = {
        key
        for key, raw in ScenarioSectionBudget.objects.filter(scenario_id=scenario_id).values_list(
            "course_key", "course_code"
        )
        if course_display_code(key, raw) == code
    }
    keys |= {
        key
        for key, raw, number in TermSection.objects.filter(scenario_id=scenario_id).values_list(
            "course_key", "course_code", "course_number"
        )
        if course_display_code(key, raw, number) == code
    }
    return keys


def measure(scenario_id: int) -> dict[str, Any]:
    """The English access report of the scenario's stored board and its demand rows."""
    from core.services.timetable_demand import load_scenario_course_demands
    from core.services.timetable_english_access import EnglishDemand, english_access_report
    from core.services.timetable_optimizer_v2 import build_section_states_for_scenario

    return english_access_report(
        build_section_states_for_scenario(scenario_id),
        EnglishDemand.from_demand_rows(load_scenario_course_demands(scenario_id)),
    )


class Command(BaseCommand):
    help = "Copy a scenario inside a database COPY and shape the copy into the English incident."

    def add_arguments(self, parser):
        parser.add_argument(
            "--database", required=True, help="path of a SQLite COPY of the database"
        )
        parser.add_argument(
            "--from", dest="from_scenario", type=int, required=True, help="scenario id to copy"
        )
        parser.add_argument("--shape", choices=SHAPES, required=True)
        parser.add_argument(
            "--rename", metavar="CODE", help="rename every ENG102 value of the copy (ENG101)"
        )
        parser.add_argument("--name", help="name of the new scenario (default: from the shape)")
        parser.add_argument(
            "--replace",
            action="store_true",
            help="delete a scenario of the same name, year and term first (never --from)",
        )

    def handle(self, *args, **options):
        database = bench_timetable.point_default_database_at(options["database"])
        from core.models import TimetableScenario
        from core.services.timetable_mutation_guard import ScenarioPlannerBusy
        from core.services.timetable_scenario_copy import (
            ScenarioCopyError,
            copy_timetable_scenario,
        )

        source = TimetableScenario.objects.filter(pk=options["from_scenario"]).first()
        if source is None:
            raise CommandError(f"--from {options['from_scenario']}: no such scenario")
        rename = self._rename_target(options.get("rename"))
        name = options.get("name") or (
            f"bench {options['shape']}{'' if rename is None else ' ' + rename}"
            f" from scenario {source.pk}"
        )
        with transaction.atomic():
            self._clear_target(source, name, replace=options["replace"])
            try:
                copied = copy_timetable_scenario(
                    source.pk, name=name, created_by="bench_english_fixture"
                ).scenario
            except (ScenarioCopyError, ScenarioPlannerBusy) as exc:
                raise CommandError(f"copying scenario {source.pk}: {exc}") from exc
            self._shape_incident(copied.pk)
            if rename is not None:
                self._rename(copied.pk, INCIDENT_ENGLISH, rename)
        try:
            report = measure(copied.pk)
            shown = (
                f"V={report['violations']} B={report['blocked_students']} pairs="
                f"{[(p['english'], p['course'], p['shortfall']) for p in report['pairs']]}"
            )
        except Exception as exc:  # the copy is built; only its measure could not be read
            shown = f"measure failed: {type(exc).__name__}: {exc}"
        self.stderr.write(
            f"database: {database}\nscenario {copied.pk} {copied.name!r} (copy of {source.pk},"
            f" shape {options['shape']}{'' if rename is None else ', ' + rename}): {shown}"
        )
        self.stdout.write(str(copied.pk))

    # ── options ──────────────────────────────────────────────────────────

    @staticmethod
    def _rename_target(code: str | None) -> str | None:
        if code is None:
            return None
        from core.services.timetable_english_access import is_english_course

        code = code.strip().upper()
        if code == INCIDENT_ENGLISH or not is_english_course(code):
            raise CommandError(
                f"--rename {code!r}: give the other intensive English course"
                f" (not {INCIDENT_ENGLISH})"
            )
        return code

    @staticmethod
    def _clear_target(source, name: str, *, replace: bool) -> None:
        from core.models import TimetableScenario

        existing = TimetableScenario.objects.filter(
            academic_year=source.academic_year, term=source.term, name=name
        ).first()
        if existing is None:
            return
        if existing.pk == source.pk:
            raise CommandError(f"the target name {name!r} is the --from scenario's own name")
        if not replace:
            raise CommandError(
                f"scenario {existing.pk} is already named {name!r}: give --replace to rebuild it"
            )
        existing.delete()

    # ── the incident ─────────────────────────────────────────────────────

    def _shape_incident(self, scenario_id: int) -> None:
        from core.models import Instructor, ScenarioSectionBudget, SectionInstructor
        from core.services.timetable_pr4_instructor import normalise_instructor

        english = course_key_with_code(scenario_id, INCIDENT_ENGLISH)
        co_course = course_key_with_code(scenario_id, INCIDENT_CO_COURSE)
        for key in (english, co_course):
            budget = ScenarioSectionBudget.objects.filter(scenario_id=scenario_id, course_key=key)
            if budget.count() != 1:
                raise CommandError(f"the incident needs one budget row for {key!r}")
            budget.update(planned_sections=len(INCIDENT_LABELS), max_per_section=INCIDENT_SEATS)
        english_sections = self._two_sections(scenario_id, english)
        co_sections = self._two_sections(scenario_id, co_course)
        for ts in english_sections.values():
            self._place(scenario_id, ts, ENGLISH_PM, room="")  # English needs no room
        for label, ts in co_sections.items():
            self._place(scenario_id, ts, CO_COURSE_TIMES[label], room=None)
        teacher, _ = Instructor.objects.get_or_create(
            normalised_name=normalise_instructor(TEACHER_NAME),
            defaults={"full_name": TEACHER_NAME, "department": "STAT"},
        )
        SectionInstructor.objects.filter(
            scenario_id=scenario_id, course_key__iexact=co_course.strip()
        ).delete()
        for label in INCIDENT_LABELS:
            SectionInstructor.objects.create(
                scenario_id=scenario_id,
                course_key=co_course.strip().upper(),
                section=label,
                instructor=teacher,
                role="primary",
                source="department",
            )

    @staticmethod
    def _two_sections(scenario_id: int, course_key: str) -> dict[str, Any]:
        """S1 and S2 of the course; every other section of it (and its teacher rows) goes."""
        from core.models import SectionInstructor, TermSection

        sections = {
            ts.section: ts
            for ts in TermSection.objects.filter(scenario_id=scenario_id, course_key=course_key)
        }
        missing = [label for label in INCIDENT_LABELS if label not in sections]
        if missing:
            raise CommandError(f"{course_key!r} has no section {', '.join(missing)} to shape")
        extra = sorted(label for label in sections if label not in INCIDENT_LABELS)
        if extra:
            TermSection.objects.filter(pk__in=[sections[label].pk for label in extra]).delete()
            SectionInstructor.objects.filter(
                scenario_id=scenario_id,
                course_key__iexact=course_key.strip(),
                section__in=[label.strip().upper() for label in extra],
            ).delete()
        return {label: sections[label] for label in INCIDENT_LABELS}

    @staticmethod
    def _place(scenario_id: int, ts, meetings, *, room: str | None) -> None:
        """Put ``ts`` at ``meetings`` on every board it stands on (else on its course's boards).

        ``room=None``: keep the section's own room where it is free at the new time in the
        scenario, else leave it unroomed."""
        from core.models import SectionPlacement, TermSectionMeeting

        placed = SectionPlacement.objects.filter(term_section=ts)
        boards = sorted(set(placed.values_list("board_id", flat=True)))
        if not boards:
            boards = sorted(
                set(
                    SectionPlacement.objects.filter(
                        board__scenario_id=scenario_id, term_section__course_key=ts.course_key
                    ).values_list("board_id", flat=True)
                )
            )
        if not boards:
            raise CommandError(f"{ts.course_key!r} is not placed on any board of the scenario")
        own_room = next((r for r in placed.values_list("room", flat=True) if r), "")
        teacher_text = next(
            (
                name
                for name in TermSectionMeeting.objects.filter(term_section=ts)
                .order_by("pk")
                .values_list("instructor", flat=True)
                if name
            ),
            "",
        )
        placed.delete()
        TermSectionMeeting.objects.filter(term_section=ts).delete()
        for day, start, end in meetings:
            where = room
            if where is None:
                busy = SectionPlacement.objects.filter(
                    board__scenario_id=scenario_id, room=own_room, day=day
                ).values_list("start_time", "end_time")
                free = not any(
                    _minutes(other_start) < _minutes(end) and _minutes(start) < _minutes(other_end)
                    for other_start, other_end in busy
                )
                where = own_room if own_room and free else ""
            for board_id in boards:
                SectionPlacement.objects.create(
                    board_id=board_id,
                    term_section=ts,
                    day=day,
                    start_time=start,
                    end_time=end,
                    room=where,
                    is_locked=False,
                )
            TermSectionMeeting.objects.create(
                term_section=ts,
                day=day,
                start_time=start,
                end_time=end,
                room=where,
                instructor=teacher_text,
            )

    # ── the rename ───────────────────────────────────────────────────────

    @staticmethod
    def _rename(scenario_id: int, old_code: str, new_code: str) -> None:
        from core.models import Course, TermSection
        from core.services.course_identity import planner_course_key

        already = rows_naming(scenario_id, new_code)
        if already:
            raise CommandError(
                f"the copy already names {new_code} ({len(already)} values, e.g. {already[:3]})"
            )
        old_key = course_key_with_code(scenario_id, old_code)
        old_name = next(
            (
                name
                for name in TermSection.objects.filter(
                    scenario_id=scenario_id, course_key=old_key
                ).values_list("course_name", flat=True)
                if name and name != old_key
            ),
            "",
        )
        catalogue = (
            Course.objects.filter(course_code=new_code)
            .values_list("description", flat=True)
            .first()
        )
        new_name = catalogue or old_name
        if "::" not in old_key:
            new_key = new_code
        elif catalogue:
            new_key = planner_course_key(new_code, catalogue)
        else:
            new_key = f"{new_code}::{old_key.split('::', 1)[1]}"
        mapping = {old_key.casefold(): new_key, old_code.casefold(): new_code}
        if old_name:
            mapping[old_name.casefold()] = new_name
        for model, path in scenario_tables():
            fields = _value_fields(model)
            for row in model.objects.filter(**{path: scenario_id}).order_by("pk"):
                changes = {}
                for field in fields:
                    value = getattr(row, field.attname)
                    new = _renamed(value, mapping)
                    if new != value:
                        changes[field.attname] = new
                if changes:
                    model.objects.filter(pk=row.pk).update(**changes)
        left = rows_naming(scenario_id, old_code)
        still = sorted(course_keys_with_code(scenario_id, old_code))
        split = split_code_rows(scenario_id, old_code)  # a code split over two columns
        if left or still or split:
            raise CommandError(
                f"the copy still names {old_code} after the rename: {left[:5]} {still} {split[:5]}"
            )
