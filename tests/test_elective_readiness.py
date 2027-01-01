"""The gate that decides whether an elective screen may be shown to a programme.

It exists because the answer today is "no, for every programme": 2 of 28 slots are
ready and 2035 student-slot pairs would see an empty screen. A gate that says yes
too easily is worse than no gate, so each condition is tested on its own — a
readiness report that only ever answers "not ready" would pass a naive test while
proving nothing.
"""

from __future__ import annotations

import pytest

from core.management.commands.elective_mapping_readiness import readiness
from core.models import ElectiveCourse, ProgrammeRequirement, Student, TermElective
from tests.electives_support import map_elective

pytestmark = pytest.mark.django_db

PROG = "RDY"


def _slot(code="RE1", credits=3, type_="Program Elective", program=PROG):
    ProgrammeRequirement.objects.update_or_create(
        program=program,
        course_code=code,
        defaults={"programme_term": 7, "credit_hours": credits, "type": type_},
    )


def _option(code="RX401", credits=3, programme=PROG):
    return ElectiveCourse.objects.create(
        course_code=code, course_name=code, credit_hours=credits, programme=programme
    )


#: The term the report defaults to, so the fixtures are published where it looks.
YEAR, TERM = "1448", "1"


def _map(elective, slot="RE1", programme=PROG, year=YEAR, term=TERM, sides="MF"):
    map_elective(
        sides=sides,
        programme=programme,
        placeholder_code=slot,
        elective_id=elective.id,
        academic_year=year,
        term=term,
    )


def _row(program=PROG, slot="RE1", section="M"):
    wanted = (program, section, slot)
    rows = readiness(YEAR, TERM)
    return next(r for r in rows if (r["programme"], r["section"], r["slot"]) == wanted)


@pytest.fixture(autouse=True)
def _a_student():
    Student.objects.update_or_create(
        student_id=970001, defaults={"name": "R", "program": PROG, "section": "M"}
    )


def test_a_mapped_slot_with_an_active_option_is_ready():
    """The positive case. Without it, a gate stuck on "no" would pass every test."""
    _slot()
    _map(_option())
    r = _row()
    assert r["mapping_exists"] and r["active_options"] == 1
    assert r["ready"] is True, r["problems"]
    assert r["students"] == 1


def test_each_side_is_ready_by_its_own_list():
    """The women's list is empty: theirs is the slot somebody still has to fill."""
    _slot()
    _map(_option(), sides="M")
    Student.objects.create(student_id=970002, name="W", program=PROG, section="F")
    assert _row()["ready"] is True
    women = _row(section="F")
    assert (women["ready"], women["mapping_exists"], women["students"]) == (False, False, 1)


def test_an_unmapped_slot_is_not_ready():
    _slot()
    r = _row()
    assert r["mapping_exists"] is False and r["active_options"] == 0
    assert r["ready"] is False


def test_the_schema_forbids_a_mapping_that_points_at_nothing():
    """Written as a Python guard first; the database already does it.

    Deleting the elective cascades the mapping away, so a dangling row cannot
    exist — and the guard could only have been tested by removing the constraint
    that makes it unnecessary. The check is gone from the report; the constraint is
    asserted here so its removal is a failing test rather than a silent regression.
    """
    _slot()
    elective = _option()
    _map(elective)
    assert TermElective.objects.count() == 2
    elective.delete()
    assert TermElective.objects.count() == 0, "the FK stopped cascading"
    assert _row()["mapping_exists"] is False


def test_the_schema_forbids_a_duplicate_mapping():
    """`uq_term_elective` on (year, term, side, programme, placeholder, elective)."""
    from django.db import IntegrityError, transaction

    _slot()
    e = _option()
    _map(e)
    with pytest.raises(IntegrityError), transaction.atomic():
        _map(e)


def test_a_cross_programme_mapping_is_not_ready():
    """Another programme's elective offered under this one's slot."""
    _slot()
    _map(_option(code="OTHER401", programme="SOMEWHERE"))
    r = _row()
    assert r["ready"] is False
    assert any("cross-programme" in p for p in r["problems"])
    # A blank programme is unset, not cross-programme — a known, separate gap.
    TermElective.objects.all().delete()
    _map(_option(code="BLANK401", programme=""))
    assert not any("cross-programme" in p for p in _row()["problems"])


def test_a_credit_mismatch_is_not_ready():
    """A 3-hour slot filled by a 2-hour course does not satisfy the requirement."""
    _slot(credits=3)
    _map(_option(code="SHORT401", credits=2))
    r = _row()
    assert r["ready"] is False
    assert any("credit mismatch" in p for p in r["problems"])


def test_only_program_electives_are_slots():
    """Issue #55 at the gate — no code-shape inference — and the narrower rule.

    `Free Elective` and `University Elective` are declared electives that students
    take as ORDINARY COURSES: 111 have passed `FE1`, 139 `GSE1`. A readiness report
    that counted them reported 28 live slots when there are 12, and the screen told
    a student who had passed `GSE1` that its options were not yet published.
    """
    _slot(code="GS104", type_="Mandatory")
    _slot(code="FE9", type_="Free Elective")
    _slot(code="GSE9", type_="University Elective")
    _slot(code="PE9", type_="Program Elective")
    codes = {r["slot"] for r in readiness(YEAR, TERM) if r["programme"] == PROG}
    assert "PE9" in codes
    for not_a_slot in ("GS104", "FE9", "GSE9"):
        assert not_a_slot not in codes, f"{not_a_slot} was treated as a placeholder"


def test_a_mapping_published_for_another_term_does_not_count():
    """The model is term-scoped and the first version of this report was not.

    Without the filter, a slot mapped for last year reads as ready and the screen
    ships showing options that are not on offer.
    """
    _slot()
    _map(_option(), year="1447", term="2")
    r = _row()
    assert r["mapping_exists"] is False, "a past term's mapping was counted as current"
    assert r["ready"] is False
    assert next(x for x in readiness("1447", "2") if x["slot"] == "RE1")["ready"] is True


def test_the_gate_can_fail_a_build():
    """`--fail-on-unready` is what makes this a gate rather than a report."""
    from django.core.management import call_command

    _slot()  # unmapped
    with pytest.raises(SystemExit):
        call_command(
            "elective_mapping_readiness",
            "--with-students",
            "--fail-on-unready",
            "--year",
            YEAR,
            "--term",
            TERM,
        )

    _map(_option())
    call_command(
        "elective_mapping_readiness",
        "--with-students",
        "--fail-on-unready",
        "--year",
        YEAR,
        "--term",
        TERM,
    )
