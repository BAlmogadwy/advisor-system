"""One list of people: every name that comes in is compared with it here.

A name comes from the student portal, from the college's page of sections, or from somebody
who types it. ``check`` says whose name it is, and ``settle`` gives each name its person:
the one who already has it, or a new one. Nothing else makes a ``Person``; where the list is
wrong about somebody, ``people_repair`` puts it right.

Three answers are possible:

- ``KNOWN``: one person has this spelling and nothing speaks against them;
- ``QUESTION``: somebody has it, but they may be another person: they advise only men and this
  name teaches only women, say, or two people have the same name. Never decided alone;
- ``NEW``: nobody has it.

"Is it the same person?" is asked only when somebody would get a new KIND of row: a teacher who
is found again as a teacher is never asked about. A spelling that is only nearly the same is a
hint beside a new name (``Found.similar``), never a match.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, TypeVar, cast

from django.db import connection, transaction

from core.models import (
    AcademicAdvisor,
    CourseInstructor,
    Instructor,
    Person,
    PersonName,
    Programme,
    Student,
    UserScope,
)
from core.services import real_sections
from core.services.advisor_names import clean_advisor_name, is_numeric_advisor_id
from core.services.student_sections import cohort_of_student_section, section_gender
from core.services.timetable_pr4_instructor import normalise_instructor

TEACHER, ADVISOR, ACCOUNT = "teacher", "advisor", "account"
KNOWN, QUESTION, NEW = "known", "question", "new"
#: The answer to a question that says: nobody of those, somebody else with the same name.
ANOTHER = "another"
#: Sources of a spelling that other rules ask for by name.
PORTAL, ADVISOR_SCREEN, TEACHER_SCREEN = "portal", "advisor_screen", "teacher_screen"

_TATWEEL = chr(0x640)
#: Letters that are written in more than one way: hamza on alef, ta marbuta, final ya.
_LOOSE = str.maketrans(
    {
        chr(0x622): chr(0x627),
        chr(0x623): chr(0x627),
        chr(0x625): chr(0x627),
        chr(0x671): chr(0x627),
        chr(0x629): chr(0x647),
        chr(0x649): chr(0x64A),
    }
)
_ARTICLE = re.compile(rf"(?:(?<=\s)|^){chr(0x627)}{chr(0x644)}")
#: PostgreSQL: the number of the lock that lets one change of the list in at a time.
_LOCK = 7_206_140_096


def clean_name(raw: object) -> str:
    """The name as it is stored: no invisible characters, single spaces, "" for no name."""
    text = unicodedata.normalize("NFKC", str(raw if raw is not None else ""))
    text = "".join(
        " " if one.isspace() else one
        for one in text
        if one.isspace() or unicodedata.category(one) not in {"Cf", "Cc"}
    )
    text = clean_advisor_name(text)
    return text if _fold(text) else ""


def name_key(raw: object) -> str:
    """What two spellings of one name share. Marks and the lengthening stroke do not count."""
    return _fold(clean_name(raw))


def _fold(name: str) -> str:
    text = unicodedata.normalize("NFD", name.replace(_TATWEEL, "").casefold())
    # Only the vowel marks go. A hamza is a letter: with and without it are two spellings.
    text = "".join(one for one in text if not 0x64B <= ord(one) <= 0x652)
    return " ".join(unicodedata.normalize("NFC", text).split())


def _loose(key: str) -> str:
    return _ARTICLE.sub("", key.translate(_LOOSE)).replace(" ", "")


@dataclass(frozen=True)
class Incoming:
    """A name with what its source tells about the person; empty = the source does not say."""

    name: str
    sides: frozenset[str] = frozenset()
    #: Programme codes: compared by the department they belong to.
    programmes: frozenset[str] = frozenset()
    #: What else its source calls this person. It counts when nobody has the name itself, or
    #: only somebody who is not of the asked kind yet.
    spellings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Candidate:
    """Somebody who already has the name."""

    person_id: int
    name: str
    teaches: bool
    advises: bool
    signs_in: bool
    sides: frozenset[str]
    programmes: frozenset[str]

    def has(self, kind: str) -> bool:
        return {TEACHER: self.teaches, ADVISOR: self.advises, ACCOUNT: self.signs_in}[kind]


@dataclass(frozen=True)
class Found:
    """What the list says about one incoming name."""

    name: str
    key: str
    status: str
    person_id: int | None = None
    candidates: tuple[Candidate, ...] = ()
    #: The row of the asked kind with this name that is older than the list: no person yet.
    old_row: AcademicAdvisor | Instructor | None = None
    similar: tuple[str, ...] = ()
    #: Why it is a question: "side", "department", "several", "screen" (only the teacher
    #: screen has the name), or where a screen asks for reasons of its own "taken"
    #: (``rename``) and "account" (``seed_advisors``).
    why: str = ""


@dataclass
class Settled:
    people: dict[str, Person] = field(default_factory=dict)
    #: Questions without an answer: these names got nobody.
    open: list[Found] = field(default_factory=list)
    made: int = 0


class NameUsed(Exception):
    """A second teacher cannot have the full name of the first (the timetable finds them by it)."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(
            f"There already is a teacher called {name}. "
            "Add something that tells the two apart, such as the department."
        )


# ── Asking ───────────────────────────────────────────────────────


def check(incoming: Iterable[Incoming], kind: str, *, unseen: bool = False) -> dict[str, Found]:
    """What the list says about each name, by its key. Writes nothing.

    ``unseen``: whoever has the name only on the teacher screen is asked about
    (``_people_named``).
    """
    found = _compared(incoming, kind, unseen=unseen)
    _old_rows(found, kind)
    _hints(found)
    return found


def _compared(incoming: Iterable[Incoming], kind: str, *, unseen: bool = False) -> dict[str, Found]:
    """``check`` with the people alone: without the rows that have no person yet."""
    wanted: dict[str, Incoming] = {}
    for one in incoming:
        key = name_key(one.name)
        if not key:
            continue
        before = wanted.get(key)
        if before is not None:
            sides, programmes = before.sides | one.sides, before.programmes | one.programmes
            spellings = before.spellings + one.spellings
            one = Incoming(before.name, sides, programmes, spellings)
        wanted[key] = one
    if not wanted:
        return {}
    others = {key: {name_key(text) for text in one.spellings} - {""} for key, one in wanted.items()}
    every = {*wanted, *(key for keys in others.values() for key in keys)}
    named = _people_named(every)
    sure = _people_named(every, unseen=True) if unseen else named
    people = about({one for ids in named.values() for one in ids})
    department_of = _departments()
    found: dict[str, Found] = {}
    for key, one in wanted.items():
        name = clean_name(one.name)
        ids, also = named.get(key, set()), set()
        if not any(people[pk].has(kind) for pk in ids):
            also = {pk for at in others[key] for pk in named.get(at, ())}
            if ids:
                also = {pk for pk in also if people[pk].has(kind)}
        candidates = tuple(people[pk] for pk in sorted(ids | also))
        if also and len(candidates) > 1:
            found[key] = Found(name, key, QUESTION, None, candidates, why="several")
            continue
        found[key] = _judge(name, key, one, kind, candidates, department_of)
        who = found[key].person_id
        if who is not None and all(who not in sure.get(at, ()) for at in {key, *others[key]}):
            found[key] = Found(name, key, QUESTION, None, candidates, why="screen")
    return found


def _people_named(keys: Collection[str], *, unseen: bool = False) -> dict[str, set[int]]:
    """Who has each name: in a spelling on file or on their own row. A row counts also when
    whoever wrote it did not tell the list.

    ``unseen``: nobody looks at the answer, as in a scrape. What only the teacher screen
    knows does not count then: a head of department writes there, and what they write must
    not hand out students by itself.
    """
    named: dict[str, set[int]] = defaultdict(set)
    spelled = PersonName.objects.filter(key__in=keys)
    if unseen:
        spelled = spelled.exclude(source=TEACHER_SCREEN)
    for key, person_id in spelled.values_list("key", "person_id"):
        named[key].add(person_id)
    for model in (AcademicAdvisor,) if unseen else (AcademicAdvisor, Instructor):
        rows = model.objects.filter(person__isnull=False).values_list("full_name", "person_id")
        for full_name, person_id in rows:
            key = name_key(full_name)
            if key in keys:
                named[key].add(person_id)
    return named


def _judge(
    name: str,
    key: str,
    one: Incoming,
    kind: str,
    candidates: tuple[Candidate, ...],
    department_of: Mapping[str, str],
) -> Found:
    if not candidates:
        return Found(name, key, NEW)
    same_kind = [who for who in candidates if who.has(kind)]
    if len(same_kind) == 1:
        return Found(name, key, KNOWN, same_kind[0].person_id, candidates)
    if len(candidates) > 1:
        return Found(name, key, QUESTION, None, candidates, why="several")
    who = candidates[0]
    if one.sides and who.sides and not one.sides & who.sides:
        return Found(name, key, QUESTION, None, candidates, why="side")
    here = {department_of.get(code, code) for code in one.programmes}
    there = {department_of.get(code, code) for code in who.programmes}
    if here and there and not here & there:
        return Found(name, key, QUESTION, None, candidates, why="department")
    return Found(name, key, KNOWN, who.person_id, candidates)


def _departments() -> dict[str, str]:
    return dict(Programme.objects.values_list("code", "department__code"))


def programmes_in(text: object) -> frozenset[str]:
    """The programme codes a department text names: "IS, is2" is IS and IS2."""
    return frozenset(re.findall(r"[A-Z0-9]+", str(text or "").upper()))


def about(ids: set[int]) -> dict[int, Candidate]:
    """What the system knows of these people."""
    if not ids:
        return {}
    people = Person.objects.filter(pk__in=ids).select_related("advisor", "teacher")
    rows = {one.pk: one for one in people}
    sides = _sides(
        {one.advisor.advisor_id: one.pk for one in rows.values() if hasattr(one, "advisor")},
        {one.teacher.pk: one.pk for one in rows.values() if hasattr(one, "teacher")},
    )
    return {
        pk: Candidate(
            person_id=pk,
            name=one.name,
            teaches=hasattr(one, "teacher"),
            advises=hasattr(one, "advisor"),
            signs_in=one.user_id is not None,
            sides=sides[pk],
            programmes=(
                (programmes_in(one.advisor.department) if hasattr(one, "advisor") else frozenset())
                | (
                    programmes_in(one.teacher.department)
                    if hasattr(one, "teacher")
                    else frozenset()
                )
            ),
        )
        for pk, one in rows.items()
    }


def _sides(advisors: Mapping[str, int], teachers: Mapping[int, int]) -> dict[int, frozenset[str]]:
    """Men, women or both: whom these advisors (by number) and teachers (by id) have. The
    result goes by the number each of them is mapped to."""
    sides: dict[int, set[str]] = {one: set() for one in (*advisors.values(), *teachers.values())}
    for advisor_id, side in (
        Student.objects.filter(advisor_id__in=advisors).values_list("advisor_id", "section")
    ).distinct():
        sides[advisors[advisor_id]].add(cohort_of_student_section(side))
    for teacher_id, label in (
        real_sections.teachers_of_any_term().filter(instructor_id__in=teachers)
    ).values_list("instructor_id", "section"):
        sides[teachers[teacher_id]].add(section_gender(label))
    for teacher_id, side in (
        CourseInstructor.objects.filter(instructor_id__in=teachers)
    ).values_list("instructor_id", "section"):
        sides[teachers[teacher_id]].add(cohort_of_student_section(side))
    return defaultdict(frozenset, {pk: frozenset(have & {"M", "F"}) for pk, have in sides.items()})


Row = TypeVar("Row", bound=AcademicAdvisor | Instructor)


def older_rows(model: type[Row]) -> list[Row]:
    """The rows older than the list that still need a person (``people_convert`` gives them
    one). A row without a name is nobody, and an advisor row that still carries a name as its
    number is no advisor yet."""
    rows = [
        row
        for row in model.objects.filter(person__isnull=True).order_by("pk")
        if name_key(row.full_name)
        and (model is Instructor or is_numeric_advisor_id(str(row.pk).strip()))
    ]
    return cast("list[Row]", rows)


def _old_rows(found: dict[str, Found], kind: str) -> None:
    """A row of the asked kind that is older than the list is known by its own name.

    Its person is the one ``_judge`` found. Where that is a question it is not asked for the
    row's sake: the row stays somebody of its own.
    """
    keys = [key for key, one in found.items() if not any(who.has(kind) for who in one.candidates)]
    if not keys or kind == ACCOUNT:
        return
    by_key: dict[str, list[AcademicAdvisor | Instructor]] = defaultdict(list)
    model: type[AcademicAdvisor | Instructor] = Instructor if kind == TEACHER else AcademicAdvisor
    for row in older_rows(model):
        by_key[name_key(row.full_name)].append(row)
    for key in keys:
        rows = by_key.get(key, [])
        if len(rows) == 1:
            found[key] = replace(found[key], status=KNOWN, old_row=rows[0], why="")
        elif rows:
            found[key] = replace(found[key], status=QUESTION, person_id=None, why="several")


def _hints(found: dict[str, Found]) -> None:
    keys = [key for key, one in found.items() if one.status == NEW]
    if not keys:
        return
    near: dict[str, set[str]] = defaultdict(set)
    for key, spelling in PersonName.objects.values_list("key", "spelling"):
        near[_loose(key)].add(spelling)
    for key in keys:
        similar = near.get(_loose(key))
        if similar:
            found[key] = replace(found[key], similar=tuple(sorted(similar)))


def describe(found: Found) -> dict[str, Any]:
    """A question about a name, in the shape the screens ask it."""
    return {
        "key": found.key,
        "name": found.name,
        "why": found.why,
        "people": [
            {
                "id": who.person_id,
                "name": who.name,
                "teaches": who.teaches,
                "advises": who.advises,
                "signs_in": who.signs_in,
                "sides": sorted(who.sides),
                "programmes": sorted(who.programmes),
            }
            for who in found.candidates
        ],
    }


def who_has_it(people: Iterable[Candidate]) -> str:
    """The people of a question in one line, for a command."""
    return "; ".join(
        f"{who.name} (person {who.person_id}, {'/'.join(sorted(who.sides)) or 'side unknown'})"
        for who in people
    )


def asked_line(found: Found, who: str = "") -> str:
    """The question in one line, for a command. ``who`` they are, in its own words."""
    return (
        f"ASK: {found.name} - the name is already here ({found.why}): "
        f"{who or who_has_it(found.candidates)}. The same person?"
    )


def typed_answers(
    questions: Iterable[Found], same: Iterable[str], another: Iterable[str]
) -> tuple[dict[str, str], str]:
    """The answers of a command, for ``settle``: the names that are the person who has them
    (``NAME=12`` where several have it) and those that are another person. Beside them, what
    is wrong with one that answers no question: nobody should think it counted.
    """
    asked = {one.key: one for one in questions}
    answers: dict[str, str] = {}
    wrong = ""
    for text, answer in [*((one, "") for one in same), *((one, ANOTHER) for one in another)]:
        name, _, number = text.partition("=")
        one = asked.get(name_key(name))
        if one is None or one.key in answers:
            wrong = f"No question is open about this name: {name}"
            continue
        people = [str(who.person_id) for who in one.candidates]
        answer = answer or number.strip() or (people[0] if len(people) == 1 else "")
        if answer not in {ANOTHER, *people}:
            wrong = f"Say which person, as {name}=NUMBER: {who_has_it(one.candidates)}"
            continue
        answers[one.key] = answer
    return answers, wrong


# ── Writing ──────────────────────────────────────────────────────


def hold_the_list() -> None:
    """One change of the list at a time, until the transaction ends.

    A SQLite transaction already is alone (``transaction_mode`` IMMEDIATE).
    """
    assert connection.in_atomic_block
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK])


@transaction.atomic
def settle(
    incoming: Iterable[Incoming],
    kind: str,
    *,
    source: str,
    by: str = "",
    answers: Mapping[str, str] | None = None,
    unseen: bool = False,
) -> Settled:
    """The person of each name. A name nobody has gets a new person.

    ``answers`` holds, by key, the reply to a question: the number of one of the people it
    named, or ``ANOTHER``. A question without a usable answer stays open. The list is read
    again here, so an answer to something that has changed since is not used.
    """
    hold_the_list()
    answers = answers or {}
    settled = Settled()
    for key, found in check(incoming, kind, unseen=unseen).items():
        answer, person_id = str(answers.get(key, "")), found.person_id
        if answer == ANOTHER:
            person_id = None
        elif found.status == QUESTION:
            if answer not in {str(who.person_id) for who in found.candidates}:
                settled.open.append(found)
                continue
            person_id = int(answer)
        row = found.old_row
        if person_id is None:
            person = new_person(row.full_name if row else found.name, source=source, by=by)
            settled.made += 1
        else:
            person = Person.objects.get(pk=person_id)
        if row is not None and not type(row).objects.filter(person=person).exists():
            # Else the person has a row by now, under another of their names: that one is used.
            _link(row, person)
        add_spelling(person, found.name, source=source, by=by)
        settled.people[key] = person
    return settled


def new_person(name: str, *, source: str, by: str = "", known: Iterable[PersonName] = ()) -> Person:
    """A new entry. ``known``: spellings of somebody else that are theirs as well."""
    person = Person.objects.create(name=clean_name(name), created_from=source)
    for one in known:
        add_spelling(person, one.spelling, source=one.source, by=one.confirmed_by)
    add_spelling(person, name, source=source, by=by)
    return person


def add_spelling(person: Person, spelling: str, *, source: str, by: str = "") -> None:
    key = name_key(spelling)
    if not key:
        return
    one, made = PersonName.objects.get_or_create(
        person=person,
        key=key,
        defaults={"spelling": clean_name(spelling), "source": source, "confirmed_by": by},
    )
    if not made and one.source == TEACHER_SCREEN and source in {PORTAL, ADVISOR_SCREEN}:
        # The superuser has now said so as well (``advisor_ids_named``).
        one.source, one.confirmed_by = source, by
        one.save(update_fields=["source", "confirmed_by"])


def _link(row: AcademicAdvisor | Instructor, person: Person) -> None:
    """The row is this person's from now on, and with an advisor's row its login."""
    row.person = person
    row.save(update_fields=["person"])
    if isinstance(row, AcademicAdvisor):
        next_account(row.advisor_id)


def told_by(row: AcademicAdvisor | Instructor) -> Incoming:
    """What a row says about its person."""
    if isinstance(row, Instructor):
        sides = _sides({}, {row.pk: 0})[0]
    else:
        sides = _sides({row.pk: 0}, {})[0]
    return Incoming(row.full_name, sides, programmes_in(row.department))


@transaction.atomic
def person_of_row(
    row: AcademicAdvisor | Instructor, *, source: str, answer: str | None = None
) -> Person:
    """The person of a row. One that is older than the list gets them now by its own name, as
    a new row would.

    Where that is a question and nobody can be asked (``answer`` is None), the row stays
    somebody of its own. Else it is asked (``NameAsked``) until ``answer`` is one of the people
    it names or ``ANOTHER``.
    """
    if row.person is None:
        hold_the_list()
        kind = TEACHER if isinstance(row, Instructor) else ADVISOR
        person_id = None
        for key, one in _compared([told_by(row)], kind).items():
            # Whoever has a row of this kind is somebody else with the same name.
            free = {who.person_id for who in one.candidates if not who.has(kind)}
            rows = [other for other in older_rows(type(row)) if name_key(other.full_name) == key]
            if len(rows) > 1 or len(one.candidates) > 1:
                one = replace(one, status=QUESTION, person_id=None, why="several")
            if answer is not None and answer in map(str, free):
                person_id = int(answer)
            elif one.person_id in free:
                person_id = one.person_id
            elif free and answer == "":
                raise NameAsked(one, free)
        person = None if person_id is None else Person.objects.filter(pk=person_id).first()
        person = person or new_person(row.full_name, source=source)
        _link(row, person)
        add_spelling(person, row.full_name, source=source)
    assert row.person is not None
    return row.person


@transaction.atomic
def teacher_of(person: Person, **details: object) -> tuple[Instructor, bool]:
    """The person's teacher row, and whether it was made now. ``details`` fill a new row.

    No two teachers have one full name: the timetable finds them by it. A typed one that
    another teacher has is refused (``NameUsed``). A page cannot be asked for another name, so
    there the person gets a number behind the name, which the teacher screen can change.
    """
    row = Instructor.objects.filter(person=person).first()
    if row is not None:
        return row, False
    typed = str(details.pop("full_name", ""))
    name = typed or person.name
    row = Instructor.objects.filter(normalised_name=normalise_instructor(name)).first()
    if row is not None and row.person_id is None:
        _link(row, person)  # older than the list, under another spelling of this person
        return row, False
    if row is not None:
        if typed:
            raise NameUsed(name)
        name = person.name = _with_a_number(name)
        person.save(update_fields=["name"])
    normalised = normalise_instructor(name)
    assert normalised is not None  # a person has a name
    return (
        Instructor.objects.create(
            person=person, full_name=name, normalised_name=normalised, **details
        ),
        True,
    )


def _with_a_number(name: str) -> str:
    number = 2
    while Instructor.objects.filter(
        normalised_name=normalise_instructor(f"{name} ({number})")
    ).exists():
        number += 1
    return f"{name} ({number})"


@transaction.atomic
def write_advisor(
    advisor_id: str, full_name: str, email: str, department: str, person: Person | None = None
) -> AcademicAdvisor:
    """Create or change the advisor row with this number.

    ``person`` is given by whoever has checked the name; a row never moves to another person.
    """
    row, _made = AcademicAdvisor.objects.update_or_create(
        advisor_id=advisor_id,
        defaults={"full_name": full_name, "email": email, "department": department},
    )
    if person is not None and row.person_id is None:
        _link(row, person)
    return row


def link_account(user_id: int, advisor_id: str) -> None:
    """An account was linked to this advisor number ("" = to none): the person follows.

    A person has one account at most: with a second one the first stays.
    """
    person = Person.objects.filter(advisor__advisor_id=advisor_id).first() if advisor_id else None
    gets = person if person is not None and person.user_id is None else None
    before = Person.objects.filter(user_id=user_id).first()
    if before is not None and before != person:
        row = AcademicAdvisor.objects.filter(person=before).first()
        if row is not None or gets is not None:
            Person.objects.filter(pk=before.pk).update(user=None)
        if row is not None:
            next_account(row.advisor_id, gone=user_id)
        elif gets is not None and not hasattr(before, "teacher"):
            # Known until now only as somebody who signs in: the link says who that is.
            for one in before.names.all():
                add_spelling(gets, one.spelling, source=one.source, by=one.confirmed_by)
            before.delete()
    if gets is not None:
        Person.objects.filter(pk=gets.pk).update(user_id=user_id)


def next_account(advisor_id: str, *, gone: int | None = None) -> None:
    """An advisor without an account has the first one of their number, now that ``gone`` is not
    theirs. Not one that is somebody's: here nobody is asked whether the two are one."""
    logins = UserScope.objects.filter(advisor_id=advisor_id, user__person__isnull=True)
    if gone is not None:
        logins = logins.exclude(user_id=gone)
    login = logins.order_by("user_id").first()
    if login is not None:
        link_account(login.user_id, advisor_id)


class NameAsked(Exception):
    """A typed name belongs to somebody already, and only a person can say who is meant.

    ``free``: who of them may be meant. The others already have what is being made.
    """

    def __init__(self, found: Found, free: Iterable[int] = (), *, hidden: bool = False) -> None:
        self.found, self.free, self.hidden = found, frozenset(free), hidden
        if hidden:
            self.text = (
                "This name is already in use. The superuser decides whether it is the same person.",
                "هذا الاسم مستعمل. يقرّر مدير النظام هل هو الشخص نفسه.",
            )
        elif self.free:
            self.text = (
                "Somebody already has this name. Say whether it is the same person, then save.",
                "هذا الاسم موجود. حدّد هل هو الشخص نفسه ثم احفظ.",
            )
        else:
            self.text = (
                'This person is already here. Choose "another person" only if somebody else '
                "has the same name.",
                "هذا الشخص موجود. اختر «شخص آخر» فقط إن كان لشخص غيره الاسم نفسه.",
            )
        super().__init__(self.text[0])

    @property
    def code(self) -> str:
        return "NAME_IN_USE" if self.hidden else "NAME_QUESTION"

    def question(self) -> dict[str, Any] | None:
        """For the screen; whoever may not see the people of the name gets none."""
        if self.hidden:
            return None
        asked = describe(self.found)
        for who in asked["people"]:
            who["same_allowed"] = who["id"] in self.free
        return asked


Sees = Callable[[Candidate], bool]


def _hidden(found: Found, sees: Sees | None) -> bool:
    return sees is not None and not all(sees(who) for who in found.candidates)


@transaction.atomic
def typed(
    name: str,
    kind: str,
    *,
    source: str,
    by: str,
    answer: str = "",
    programmes: frozenset[str] = frozenset(),
    sees: Sees | None = None,
) -> Person:
    """The person of a name typed for a NEW row of this kind, or ``NameAsked``.

    ``answer`` is the reply to the question of the try before. Whoever already has a row of
    this kind cannot be meant: a second one is for somebody else with the same name. ``sees``
    says whom the writer may see: a name of somebody else is the superuser's to decide,
    whatever the answer, and nothing is told about them.
    """
    hold_the_list()
    ((_key, found),) = check([Incoming(name, programmes=programmes)], kind).items()
    if _hidden(found, sees):
        raise NameAsked(found, hidden=True)
    free = {str(who.person_id): who.person_id for who in found.candidates if not who.has(kind)}
    here = found.old_row is not None or len(free) < len(found.candidates)
    if answer in free:
        person = Person.objects.get(pk=free[answer])
    elif answer == ANOTHER or found.status == NEW:
        return new_person(name, source=source, by=by)
    elif found.status == KNOWN and found.person_id is not None and not here:
        person = Person.objects.get(pk=found.person_id)
    else:
        raise NameAsked(found, free.values())
    add_spelling(person, name, source=source, by=by)
    return person


@transaction.atomic
def rename(
    person: Person, name: str, *, source: str, by: str, answer: str = "", sees: Sees | None = None
) -> None:
    """Another spelling for a person we have. Both are known from then on."""
    hold_the_list()
    key = name_key(name)
    others = _people_named({key}).get(key, set())
    if others and person.pk not in others:
        candidates = tuple(about(others).values())
        found = Found(clean_name(name), key, QUESTION, None, candidates, why="taken")
        hidden = _hidden(found, sees)
        if hidden or answer != ANOTHER:
            raise NameAsked(found, hidden=hidden)
    add_spelling(person, name, source=source, by=by)


# ── Reading ──────────────────────────────────────────────────────


def called(text: str) -> set[int]:
    """The people with this text in a name, however it is written: with or without a hamza, an
    article, vowel marks or spaces."""
    part = _loose(name_key(text))
    spelled = PersonName.objects.values_list("key", "person_id")
    return {person_id for key, person_id in spelled if part and part in _loose(key)}


def alike(person: Person) -> set[int]:
    """The others with nearly the same name (a hint, as in ``Found.similar``)."""
    own = {_loose(key) for key in person.names.values_list("key", flat=True)}
    spelled = PersonName.objects.exclude(person=person).values_list("key", "person_id")
    return {person_id for key, person_id in spelled if _loose(key) in own}


def namesakes() -> list[tuple[int, ...]]:
    """The people who have one name, or nearly (as in ``alike``)."""
    groups: dict[str, set[int]] = defaultdict(set)
    for key, person_id in PersonName.objects.values_list("key", "person_id"):
        groups[_loose(key)].add(person_id)
    return sorted({tuple(sorted(ids)) for ids in groups.values() if len(ids) > 1})


def advisor_ids_named(name: object, *, unseen: bool = False) -> list[str]:
    """The numbered advisors who have this name, on their row or in any spelling on file
    (``unseen``: ``_people_named``)."""
    key = name_key(name)
    if not key:
        return []
    people = _people_named({key}, unseen=unseen).get(key, set())
    rows = AcademicAdvisor.objects.values_list("advisor_id", "full_name", "person_id")
    ids = {
        advisor_id.strip()
        for advisor_id, full_name, person_id in rows
        if person_id in people or name_key(full_name) == key
    }
    return sorted(one for one in ids if is_numeric_advisor_id(one))
