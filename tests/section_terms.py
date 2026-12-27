"""What a section of a test says of its term.

A real section, one the registrar runs, names its term; one of a draft timetable has none of its
own, its timetable has it. The database refuses it any other way.
"""

from __future__ import annotations

from core.models import TermSection


def in_term(section: TermSection, year: str, term: str) -> TermSection:
    """The same class in another term: a section of its own, at the same times and for the same
    programmes. Asked for twice, it is the one made the first time."""
    there = TermSection.objects.filter(
        scenario=None,
        academic_year=year,
        term=term,
        course_key=section.course_key,
        section=section.section,
    ).first()
    if there is not None:
        return there
    twin = TermSection.objects.get(pk=section.pk)
    twin.pk, twin.academic_year, twin.term = None, year, term
    twin._state.adding = True
    twin.save()
    for rows in (list(section.meetings.all()), list(section.program_links.all())):
        for row in rows:
            row.pk, row.term_section = None, twin
            row._state.adding = True
        type(rows[0]).objects.bulk_create(rows) if rows else None
    return twin


def offer_again(year: str, term: str) -> None:
    """The registrar's list of another term has every class that is on file now."""
    for section in list(TermSection.objects.filter(scenario=None)):
        in_term(section, year, term)


def term_of(scenario: object, year: str = "1448", term: str = "1") -> dict[str, str]:
    """``TermSection.objects.create(scenario=scenario, **term_of(scenario), ...)``"""
    return {} if scenario is not None else {"academic_year": year, "term": term}


#: ``section.scenario = draft``: the real section becomes a row of a draft timetable.
NO_TERM = {"academic_year": "", "term": ""}
