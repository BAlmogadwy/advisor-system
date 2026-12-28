"""The university's own sections, always those of one named term.

``TermSection`` holds two kinds of row. One with a ``scenario`` belongs to a draft timetable of
the department. One without is REAL: the registrar runs it, students are registered in it, and it
names its term. From the day the next term is planned until the running one is over, the real
sections of two terms stand side by side: CS301 M1 of the one has nothing to do with CS301 M1 of
the other, though the registrar gives both the same label.

So nobody asks for "the real sections". They ask here, and say of which term:

- what a student can choose for a term, or is told about it: that term, usually the one PLANNED;
- what a student sits in today, their exams, who teaches them: the RUNNING term;
- a file being read: the term the file is of;
- a registration, a saved request, a saved exam timetable: the term written on the record.

The ``any_term`` readers are for the few that go by the id of a row, ask what a course is called,
or look after the table itself.
``tests/test_real_sections_name_their_term.py`` keeps every other module to this.
"""

from __future__ import annotations

from typing import NamedTuple

from django.db.models import F, QuerySet

from core.models import SectionInstructor, StudentTermSection, TermSection


class Term(NamedTuple):
    """A year and a term as sections and registrations write them: ("1448", "2")."""

    year: str
    term: str

    def __str__(self) -> str:
        return f"{self.year}/{self.term}"

    @property
    def order(self) -> tuple[int, int]:
        """What comes before what. The text cannot say it once a year has another length."""
        return int(self.year), int(self.term)


def as_term(year: object, term: object) -> Term:
    """The two as they are written on a section. A blank or a word is refused, not guessed."""
    found = Term(str(year or "").strip(), str(term or "").strip())
    if not (found.year.isdecimal() and found.term in ("1", "2", "3")):
        raise ValueError(f"Not a term: {year!r}/{term!r}")
    return found


def named(text: object) -> Term:
    """The term that a text such as 1448/2 names."""
    year, _, term = str(text or "").partition("/")
    return as_term(year, term)


def planned() -> Term:
    """The term being planned."""
    from core.services.academic_settings import load_defaults

    now = load_defaults()
    return Term(str(now["academic_year"]), str(now["term"]))


def running() -> Term:
    """The term that is running: its classes are taught, or its exams held."""
    from core.services.academic_settings import load_defaults

    now = load_defaults()
    return Term(str(now["currentYear"]), str(now["currentTerm"]))


def is_running(year: object, term: object) -> bool:
    """Whether that is the running term. What the academic record says is being studied, and the
    hours it counts for that, belong to this one and to no other."""
    return (str(year), str(term)) == running()


def open_terms() -> tuple[Term, Term]:
    """The two terms whose sections and registrations may be read in: the running one, and the
    next. That is the one being planned or, until the planning moves on, the main term that
    follows: its sections can be here, and looked at, before anybody plans with them. A term
    that is over is history, and nothing is read into it."""
    now, following = running(), planned()
    if following == now:
        year = int(now.year)
        following = Term(str(year), "2") if now.term == "1" else Term(str(year + 1), "1")
    return now, following


def chosen(text: object, default: Term) -> Term:
    """The open term that a form names as "1448/2"; ``default`` where it names none."""
    said = str(text or "").strip()
    now, following = open_terms()
    for one in (now, following):
        if said == str(one):
            return one
    if said:
        raise ValueError(f"{said} is neither the running term ({now}) nor the next ({following}).")
    return default


def of_term(year: object, term: object) -> QuerySet[TermSection]:
    """The real sections of one term."""
    return TermSection.objects.filter(
        scenario__isnull=True, academic_year=str(year), term=str(term)
    )


def of_any_term() -> QuerySet[TermSection]:
    """Every real section, whichever its term. Never to offer, count or look up by label."""
    return TermSection.objects.filter(scenario__isnull=True)


def free_seats(limit: int | None, taken: int | None) -> int | None:
    """The free seats of a section, by its ``available_capacity``, which is its limit, and its
    ``registered_count``. Below zero where more are registered than the limit, and None where the
    college's page did not give both: that is not known, and never 0."""
    return None if limit is None or taken is None else limit - taken


def is_full(limit: int | None, taken: int | None) -> bool:
    """Whether no seat is left. Never where one of the two numbers is not known."""
    left = free_seats(limit, taken)
    return left is not None and left <= 0


def terms_on_file() -> list[Term]:
    """The terms that have real sections here, the newest first."""
    found = of_any_term().values_list("academic_year", "term").distinct()
    return sorted((Term(*one) for one in found), key=lambda one: one.order, reverse=True)


def links_of_term(year: object, term: object) -> QuerySet[StudentTermSection]:
    """Who sits, or is expected, in the real sections of one term.

    The term is written on the link and on the section. A link to a section of another term, as
    planners saved them before sections had one, would show times that are not of this term.
    """
    return StudentTermSection.objects.filter(
        academic_year=str(year),
        term=str(term),
        term_section__scenario__isnull=True,
        term_section__academic_year=str(year),
        term_section__term=str(term),
    )


def links_written_for(year: object, term: object) -> QuerySet[StudentTermSection]:
    """Every link that says it is of this term, whatever section it leads to: what a writer
    replaces, so that nothing hidden is left behind. Whoever shows one asks `links_of_term`."""
    return StudentTermSection.objects.filter(
        academic_year=str(year), term=str(term), term_section__scenario__isnull=True
    )


def links_of_any_term() -> QuerySet[StudentTermSection]:
    """The same for every term, each link with a section of its own term."""
    return StudentTermSection.objects.filter(
        term_section__scenario__isnull=True,
        academic_year=F("term_section__academic_year"),
        term=F("term_section__term"),
    )


def teachers_of_term(year: object, term: object) -> QuerySet[SectionInstructor]:
    """Who teaches the real sections of one term."""
    return SectionInstructor.objects.filter(
        scenario__isnull=True, academic_year=str(year), term=str(term)
    )


def teachers_of_any_term() -> QuerySet[SectionInstructor]:
    """Every teacher link of a real section, whichever its term."""
    return SectionInstructor.objects.filter(scenario__isnull=True)
