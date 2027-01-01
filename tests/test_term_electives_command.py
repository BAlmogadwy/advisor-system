"""``manage.py term_electives``: the electives typed on the online site, in the local copy."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.models import ElectiveCourse, ProgrammeRequirement, TermElective
from core.services.term_electives import SIDES, offered
from tests.electives_support import map_elective

pytestmark = pytest.mark.django_db


def _course(code: str, name: str = "", programme: str = "AI", **more: object) -> ElectiveCourse:
    return ElectiveCourse.objects.create(
        programme=programme, course_code=code, course_name=name or f"NAME OF {code}", **more
    )


@pytest.fixture(autouse=True)
def plans() -> None:
    for programme, codes in (("AI", ("AI1", "AI2")), ("AI2", ("AI1",)), ("DS", ("DS1",))):
        for code in codes:
            ProgrammeRequirement.objects.create(
                program=programme, course_code=code, type="Program Elective", credit_hours=3
            )


def _map(slot: str, course: ElectiveCourse, sides: str, programme: str = "AI", term: int = 2):
    map_elective(
        sides=sides,
        academic_year="1448",
        term=term,
        programme=programme,
        placeholder_code=slot,
        elective=course,
    )


def _run(*words: str) -> str:
    out = StringIO()
    call_command("term_electives", *words, stdout=out)
    return out.getvalue()


def _lists(term: int = 2) -> list[str]:
    return sorted(
        f"{row.programme} {side} {row.placeholder_code} {row.elective.course_code}"
        for side in SIDES
        for row in offered("1448", term, side).select_related("elective")
    )


ARABIC = "تعلم الآلة"


@pytest.fixture
def exported(tmp_path: Path) -> Path:
    """What the online site has: an own list for the men and for the women of AI, and AI2 with
    a course of the catalogue of AI. Its export stands in a file, and the lists are gone here."""
    first = _course("AI463", "INFORMATION RETRIEVAL", prerequisites_csv="AI201, 80(HOURS)")
    _map("AI1", first, "M")
    _map("AI2", _course("AI411", ARABIC), "F")
    _map("AI1", first, "F", programme="AI2")
    _map("AI1", _course("AI499"), "MF", term=1)
    file = tmp_path / "electives.json"
    file.write_text(_run("export", "--year", "1448", "--term", "2"), encoding="utf-8")
    TermElective.objects.filter(term=2).delete()
    return file


ONLINE = ["AI F AI2 AI411", "AI M AI1 AI463", "AI2 F AI1 AI463"]


def test_the_lists_of_the_file_are_shown_first_and_then_taken(exported: Path) -> None:
    # Here: another list for the men of AI, one for DS, and the catalogue of some time ago.
    ElectiveCourse.objects.filter(course_code="AI463").update(course_name="OLD", credit_hours=2)
    ElectiveCourse.objects.filter(course_code="AI411").delete()
    _map("AI1", _course("AI470"), "M")
    _map("DS1", _course("DS401", programme="DS"), "MF", programme="DS")
    before = _lists()

    shown = _run("take", str(exported))
    assert shown.splitlines() == [
        "catalogue: AI AI463 is changed",
        "catalogue: AI AI411 is new",
        "AI (F): nothing -> AI2 AI411",
        "AI (M): AI1 AI470 -> AI1 AI463",
        "AI2 (F): nothing -> AI1 AI463",
        "DS (F): DS1 DS401 -> nothing",
        "DS (M): DS1 DS401 -> nothing",
        "Nothing was changed. --apply does it.",
    ]
    assert _lists() == before
    assert not ElectiveCourse.objects.filter(course_code="AI411").exists()

    done = _run("take", str(exported), "--apply")
    assert done.splitlines() == [*shown.splitlines()[:-1], "Done."]
    assert _lists() == ONLINE
    assert _lists(term=1) == ["AI F AI1 AI499", "AI M AI1 AI499"], "the other term is as it was"
    course = ElectiveCourse.objects.get(course_code="AI463")
    assert (course.course_name, course.credit_hours) == ("INFORMATION RETRIEVAL", 3)
    assert course.prerequisites_csv == "AI201, 80(HOURS)"
    assert ElectiveCourse.objects.filter(course_code="AI470").exists(), "it stays in the catalogue"

    assert _run("take", str(exported), "--apply").splitlines() == [
        "The lists here are the same already."
    ]


def test_nothing_is_taken_when_one_course_does_not_fit_the_plans_here(exported: Path) -> None:
    ElectiveCourse.objects.filter(course_code="AI411").delete()
    ProgrammeRequirement.objects.filter(program="AI2").update(credit_hours=2)
    with pytest.raises(CommandError, match="Nothing was taken: AI1 -> AI463: credit mismatch"):
        _run("take", str(exported), "--apply")
    assert _lists() == []
    assert not ElectiveCourse.objects.filter(course_code="AI411").exists()


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"academic_year": "1448", "term": 2}'])
def test_another_file_is_refused(tmp_path: Path, text: str) -> None:
    file = tmp_path / "other.json"
    file.write_text(text, encoding="utf-8")
    with pytest.raises(CommandError, match="This is no file of 'export'"):
        _run("take", str(file))


def test_a_file_that_is_not_there_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CommandError, match="This is no file of 'export'"):
        _run("take", str(tmp_path / "nothing.json"))


def test_a_term_without_electives_is_not_exported() -> None:
    """Taken somewhere, it would empty every list of the term there."""
    with pytest.raises(CommandError, match="No programme has electives in 1447/3"):
        _run("export", "--year", "1447", "--term", "3")


def test_the_file_has_no_letter_a_console_could_change(exported: Path) -> None:
    """PowerShell writes what it redirects in an encoding of its own."""
    text = exported.read_text(encoding="utf-8")
    assert text.isascii()
    exported.write_bytes(text.encode("utf-16"))
    ElectiveCourse.objects.filter(course_code="AI411").delete()
    assert "AI (M): nothing -> AI1 AI463" in _run("take", str(exported), "--apply")
    assert ElectiveCourse.objects.get(course_code="AI411").course_name == ARABIC
    assert json.loads(text)["academic_year"] == "1448"
