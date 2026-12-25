"""One list of people: every name that comes in is compared with it here.

A name comes from the student portal, from the college's page of sections, or from somebody
who types it. ``check`` says whose name it is, and ``settle`` gives each name its person:
the one who already has it, or a new one. Nothing else makes a ``Person``.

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
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from django.db import connection, transaction

from core.models import (
    AcademicAdvisor,
    CourseInstructor,
    Instructor,
    Person,
    PersonName,
    Programme,
    SectionInstructor,
    Student,
    UserScope,
)
from core.services.advisor_names import clean_advisor_name, is_numeric_advisor_id
from core.services.student_sections import cohort_of_student_section, section_gender
from core.services.timetable_pr4_instructor import normalise_instructor

TEACHER, ADVISOR, ACCOUNT = "teacher", "advisor", "account"
KNOWN, QUESTION, NEW = "known", "question", "new"
#: The answer to a question that says: nobody of those, somebody else with the same name.
ANOTHER = "another"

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
    return clean_advisor_name(text)


def name_key(raw: object) -> str:
    """What two spellings of one name share. Marks and the lengthening stroke do not count."""
    text = unicodedata.normalize("NFD", clean_name(raw).replace(_TATWEEL, "").casefold())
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
    #: Known by a row that is older than the list and still has no person.
    old_row: AcademicAdvisor | Instructor | None = None
    similar: tuple[str, ...] = ()
    #: Why it is a question: "side", "department" or "several".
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


def check(incoming: Iterable[Incoming], kind: str) -> dict[str, Found]:
    """What the list says about each name, by its key. Writes nothing."""
    wanted: dict[str, Incoming] = {}
    for one in incoming:
        key = name_key(one.name)
        if not key:
            continue
        before = wanted.get(key)
        if before is not None:
            sides, programmes = before.sides | one.sides, before.programmes | one.programmes
            one = Incoming(before.name, sides, programmes)
        wanted[key] = one
    if not wanted:
        return {}
    by_key: dict[str, list[int]] = defaultdict(list)
    for key, person_id in (
        PersonName.objects.filter(key__in=wanted)
        .order_by("person_id")
        .values_list("key", "person_id")
    ):
        by_key[key].append(person_id)
    people = _candidates({one for ids in by_key.values() for one in ids})
    department_of = _departments()
    found: dict[str, Found] = {}
    for key, one in wanted.items():
        name = clean_name(one.name)
        candidates = tuple(people[pk] for pk in by_key.get(key, ()))
        found[key] = _judge(name, key, one, kind, candidates, department_of)
    unknown = [key for key, one in found.items() if one.status == NEW]
    _old_rows(found, unknown, kind)
    _hints(found, [key for key in unknown if found[key].status == NEW])
    return found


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


def _candidates(ids: set[int]) -> dict[int, Candidate]:
    if not ids:
        return {}
    people = Person.objects.filter(pk__in=ids).select_related("advisor", "teacher")
    rows = {one.pk: one for one in people}
    advisors = {one.advisor.advisor_id: one.pk for one in rows.values() if hasattr(one, "advisor")}
    teachers = {one.teacher.pk: one.pk for one in rows.values() if hasattr(one, "teacher")}
    sides: dict[int, set[str]] = defaultdict(set)
    for advisor_id, side in (
        Student.objects.filter(advisor_id__in=advisors).values_list("advisor_id", "section")
    ).distinct():
        sides[advisors[advisor_id]].add(cohort_of_student_section(side))
    for teacher_id, label in (
        SectionInstructor.objects.filter(instructor_id__in=teachers, scenario__isnull=True)
    ).values_list("instructor_id", "section"):
        sides[teachers[teacher_id]].add(section_gender(label))
    for teacher_id, side in (
        CourseInstructor.objects.filter(instructor_id__in=teachers)
    ).values_list("instructor_id", "section"):
        sides[teachers[teacher_id]].add(cohort_of_student_section(side))
    return {
        pk: Candidate(
            person_id=pk,
            name=one.name,
            teaches=hasattr(one, "teacher"),
            advises=hasattr(one, "advisor"),
            signs_in=one.user_id is not None,
            sides=frozenset(sides[pk] & {"M", "F"}),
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


def _old_rows(found: dict[str, Found], keys: list[str], kind: str) -> None:
    """A row of the same kind that is older than the list is known by its own name."""
    if not keys or kind == ACCOUNT:
        return
    model = Instructor if kind == TEACHER else AcademicAdvisor
    by_key: dict[str, list[AcademicAdvisor | Instructor]] = defaultdict(list)
    for row in model.objects.filter(person__isnull=True):
        # An advisor row that still carries a name as its number is no advisor yet.
        if kind == TEACHER or is_numeric_advisor_id(row.pk.strip()):
            by_key[name_key(row.full_name)].append(row)
    for key in keys:
        rows = by_key.get(key, [])
        if len(rows) == 1:
            found[key] = Found(found[key].name, key, KNOWN, old_row=rows[0])
        elif rows:
            found[key] = Found(found[key].name, key, QUESTION, why="several")


def _hints(found: dict[str, Found], keys: list[str]) -> None:
    if not keys:
        return
    near: dict[str, set[str]] = defaultdict(set)
    for key, spelling in PersonName.objects.values_list("key", "spelling"):
        near[_loose(key)].add(spelling)
    for key in keys:
        similar = near.get(_loose(key))
        if similar:
            found[key] = Found(found[key].name, key, NEW, similar=tuple(sorted(similar)))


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
) -> Settled:
    """The person of each name. A name nobody has gets a new person.

    ``answers`` holds, by key, the reply to a question: the number of one of the people it
    named, or ``ANOTHER``. A question without a usable answer stays open. The list is read
    again here, so an answer to something that has changed since is not used.
    """
    hold_the_list()
    answers = answers or {}
    settled = Settled()
    for key, found in check(incoming, kind).items():
        person_id = found.person_id
        if found.status == QUESTION:
            answer = str(answers.get(key, ""))
            allowed = {str(who.person_id): who.person_id for who in found.candidates}
            if answer in allowed:
                person_id = allowed[answer]
            elif answer != ANOTHER:
                settled.open.append(found)
                continue
        elif found.status == KNOWN and answers.get(key) == ANOTHER:
            # Whoever types a name can say that it is another person after all.
            person_id = None
            found = Found(found.name, key, NEW)
        if found.old_row is not None:
            person = person_of_row(found.old_row, source=source)
            settled.made += 1
        elif person_id is None:
            person = Person.objects.create(name=found.name, created_from=source)
            settled.made += 1
        else:
            person = Person.objects.get(pk=person_id)
        add_spelling(person, found.name, source=source, by=by)
        settled.people[key] = person
    return settled


def add_spelling(person: Person, spelling: str, *, source: str, by: str = "") -> None:
    PersonName.objects.get_or_create(
        person=person,
        key=name_key(spelling),
        defaults={"spelling": clean_name(spelling), "source": source, "confirmed_by": by},
    )


def person_of_row(row: AcademicAdvisor | Instructor, *, source: str) -> Person:
    """The person of a row, made when the row is older than the list."""
    if row.person is None:
        person = Person.objects.create(name=clean_name(row.full_name), created_from=source)
        add_spelling(person, row.full_name, source=source)
        row.person = person
        row.save(update_fields=["person"])
    return row.person


@transaction.atomic
def teacher_of(person: Person, **details: object) -> tuple[Instructor, bool]:
    """The person's teacher row, and whether it was made now. ``details`` fill a new row."""
    row = Instructor.objects.filter(person=person).first()
    if row is not None:
        return row, False
    name = str(details.pop("full_name", "") or person.name)
    normalised = normalise_instructor(name)
    if Instructor.objects.filter(normalised_name=normalised).exists():
        raise NameUsed(name)
    return (
        Instructor.objects.create(
            person=person, full_name=name, normalised_name=normalised, **details
        ),
        True,
    )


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
        row.person = person
        row.save(update_fields=["person"])
        linked = UserScope.objects.filter(advisor_id=advisor_id).order_by("user_id").first()
        if linked is not None:
            link_account(linked.user_id, advisor_id)
    return row


def link_account(user_id: int, advisor_id: str) -> None:
    """An account was linked to this advisor number ("" = to none): the person follows.

    A person has one account at most: with a second one the first stays.
    """
    person = Person.objects.filter(advisor__advisor_id=advisor_id).first() if advisor_id else None
    held = Person.objects.filter(user_id=user_id, advisor__isnull=False)
    if person is not None:
        held = held.exclude(pk=person.pk)
    held.update(user=None)
    if person is None or person.user_id is not None:
        return
    before = Person.objects.filter(user_id=user_id).first()
    if before is not None:
        before.user = None
        before.save(update_fields=["user"])
        if not hasattr(before, "teacher"):
            # Known until now only as somebody who signs in: the link says who that is.
            for one in before.names.all():
                add_spelling(person, one.spelling, source=one.source, by=one.confirmed_by)
            before.delete()
    Person.objects.filter(pk=person.pk).update(user_id=user_id)


class NameAsked(Exception):
    """A typed name belongs to somebody already, and only a person can say who is meant."""

    def __init__(self, found: Found, *, same_allowed: bool = True, hidden: bool = False) -> None:
        self.found, self.same_allowed, self.hidden = found, same_allowed, hidden
        if hidden:
            self.text = (
                "This name is already in use. The superuser decides whether it is the same person.",
                "هذا الاسم مستعمل. يقرّر مدير النظام هل هو الشخص نفسه.",
            )
        elif same_allowed:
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
        return {**describe(self.found), "same_allowed": self.same_allowed}


Sees = Callable[[Candidate], bool]


def _ask(found: Found, sees: Sees | None, *, same_allowed: bool) -> NameAsked:
    hidden = sees is not None and not all(sees(who) for who in found.candidates)
    return NameAsked(found, same_allowed=same_allowed, hidden=hidden)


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

    ``answer`` is the reply to the question of the try before. ``sees`` says whom the writer may
    see: a name of somebody else is the superuser's to decide, and nothing is told about them.
    """
    hold_the_list()
    one = Incoming(name, programmes=programmes)
    ((key, found),) = check([one], kind).items()
    here = found.old_row is not None or any(
        who.person_id == found.person_id and who.has(kind) for who in found.candidates
    )
    if here and answer != ANOTHER:
        raise _ask(found, sees, same_allowed=False)
    if sees is not None and not all(sees(who) for who in found.candidates):
        raise _ask(found, sees, same_allowed=False)
    settled = settle([one], kind, source=source, by=by, answers={key: answer} if answer else None)
    if key not in settled.people:
        raise _ask(found, sees, same_allowed=True)
    return settled.people[key]


@transaction.atomic
def rename(
    person: Person, name: str, *, source: str, by: str, answer: str = "", sees: Sees | None = None
) -> None:
    """Another spelling for a person we have. Both are known from then on."""
    hold_the_list()
    key = name_key(name)
    if person.names.filter(key=key).exists():
        return
    others = set(
        PersonName.objects.filter(key=key)
        .exclude(person=person)
        .values_list("person_id", flat=True)
    )
    if others and answer != ANOTHER:
        candidates = tuple(_candidates(others).values())
        found = Found(clean_name(name), key, QUESTION, None, candidates, why="taken")
        raise _ask(found, sees, same_allowed=False)
    add_spelling(person, name, source=source, by=by)


def would_ask(name: str, kind: str, *, answer: str = "") -> NameAsked | None:
    """The question ``typed`` would ask now, if any. Writes nothing."""
    try:
        with transaction.atomic():
            typed(name, kind, source="", by="", answer=answer)
            transaction.set_rollback(True)
    except NameAsked as asked:
        return asked
    return None


@transaction.atomic
def give_account(name: str, user_id: int, *, by: str, answer: str = "") -> Person:
    """The person whose new account this is."""
    person = typed(name, ACCOUNT, source="account", by=by, answer=answer)
    person.user_id = user_id
    person.save(update_fields=["user"])
    return person


# ── Reading ──────────────────────────────────────────────────────


def advisor_ids_named(name: object) -> list[str]:
    """The numbered advisors who have this name in any spelling on file."""
    key = name_key(name)
    if not key:
        return []
    ids = set(
        AcademicAdvisor.objects.filter(person__names__key=key).values_list("advisor_id", flat=True)
    )
    ids |= {
        advisor_id
        for advisor_id, full_name in AcademicAdvisor.objects.filter(
            person__isnull=True
        ).values_list("advisor_id", "full_name")
        if name_key(full_name) == key
    }
    return sorted(one.strip() for one in ids if is_numeric_advisor_id(one.strip()))
