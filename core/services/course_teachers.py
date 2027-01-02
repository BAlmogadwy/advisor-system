"""Who may teach a course: one list for the men and one for the women, for every term (ADR-042).

The department that teaches a course names its teachers, once, whichever department's students sit
in the sections: each timetable shares its sections out among them. A course of another college,
MATH243 say, has a list for each department of ours, which looks for the teachers of its own
students.

Only this module touches the table, and who asks names the side. A list has the teachers in the
order they were named, the main one first, each with the most sections of the course they may have
in one timetable. No number is the general rule.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from functools import cache, cached_property, partial
from hashlib import sha256
from itertools import chain
from typing import Any, NamedTuple

from django.db import connection

from core.models import CourseTeacher, Instructor
from core.services import course_department
from core.services.audit import audited_transaction
from core.services.course_identity import (
    NamedCourse,
    named_courses,
    one_course,
    programmes_serving_course,
)
from core.services.term_electives import SIDES

#: ``(instructor id, the most sections)`` of each teacher, the main one first.
Teachers = tuple[tuple[int, int | None], ...]

#: The highest number of sections a teacher can be given in a list.
MAX_SECTIONS_LIMIT = 99

#: PostgreSQL: the number of the lock that lets one save of such lists in at a time.
_LOCK = int.from_bytes(b"TEACHERS", "big")


class ListKey(NamedTuple):
    """One list of a side: the course (``course_identity.one_course``), and the department whose
    students it is for, "" where that is everybody."""

    course: str
    students_of: str = ""

    @property
    def code(self) -> str:
        return self.course.partition("::")[0]


class TeacherLists:
    """The lists of one side, read once."""

    def __init__(self, side: str) -> None:
        if side not in SIDES:
            raise ValueError(f"Name the side whose teachers are wanted, M or F, not {side!r}")
        #: Everybody who is named in a list, by id.
        self.people: dict[int, Instructor] = {}
        held: dict[ListKey, list[tuple[int, int | None]]] = defaultdict(list)
        for row in (
            CourseTeacher.objects.filter(side=side)
            .select_related("instructor")
            .order_by("course_key", "students_of", "place")
        ):
            self.people[row.instructor_id] = row.instructor
            held[ListKey(row.course_key, row.students_of)].append(
                (row.instructor_id, row.max_sections)
            )
        self._held = {key: tuple(teachers) for key, teachers in held.items()}
        self._of_code: dict[str, list[ListKey]] = defaultdict(list)
        for key in self._held:
            self._of_code[key.code].append(key)

    @cached_property
    def homes(self) -> dict[str, str]:
        return course_department.homes()

    @cached_property
    def _named(self) -> dict[str, dict[str, NamedCourse]]:
        return named_courses()

    def _by_its_name(self, course: str) -> str:
        """A course as a plan or the catalogue names it, where that is the only one by its code.
        A timetable can have an elective by another name, from the registrar's table."""
        of_code = self._named.get(ListKey(course).code, {})
        return course if course in of_code or len(of_code) != 1 else next(iter(of_code))

    def key_of(self, course: object, department: str) -> ListKey:
        """The list a department goes by for a course: the one for everybody when a department of
        ours teaches it, else its own."""
        key = ListKey(self._by_its_name(one_course(course)))
        return key if self.in_charge(key) else key._replace(students_of=department)

    def in_charge(self, key: ListKey) -> str:
        """The department that names the teachers of a list, "" where it is nobody's."""
        return key.students_of or course_department.taught_by(key.code, self.homes)

    def can_be(self, key: ListKey) -> bool:
        """Whether there can be such a list: of a course that a plan or the catalogue has, and
        for everybody's students or for one department's as ``key_of`` has it. One that has
        teachers is there, whatever became of its course."""
        if key in self._held:
            return True
        department = self.in_charge(key)
        known = key.code in self._named and department in self.homes.values()
        return known and key.students_of == self.key_of(key.course, department).students_of

    def about(self, key: ListKey) -> NamedCourse:
        """The name and the credit hours of the course of a list."""
        its = self._named.get(key.code, {}).get(self._by_its_name(key.course))
        return its or NamedCourse(key.course.partition("::")[2].replace("_", " "), None)

    def keys(self) -> list[ListKey]:
        """Every list with a teacher, by course."""
        return sorted(self._held)

    def unused(self, keys: Iterable[ListKey]) -> list[ListKey]:
        """The lists with a teacher that say nothing about any of these courses."""
        used = {one for key in keys for one in self.that_say(key)}
        return [key for key in self.keys() if key not in used]

    def that_say(self, key: ListKey) -> list[ListKey]:
        """The lists that say who teaches a course.

        Mostly that is its own one. Where it has none, those of its code count: the plans may
        call the course by another name by now. But not where they have two courses by that code
        and this is one of them: who was named for PROGRAMMING II is nobody for PROGRAMMING I.
        """
        if key in self._held:
            return [key]
        of_code = [
            one for one in self._of_code.get(key.code, ()) if one.students_of == key.students_of
        ]
        courses = self._named.get(key.code, {}) if of_code else {}
        return [] if key.course in courses and len(courses) > 1 else of_code

    def teachers(self, key: ListKey) -> Teachers:
        """Who may teach a course, as it is saved."""
        return _joined(self._held[one] for one in self.that_say(key))

    def in_timetable(self, programmes: Iterable[str]) -> Callable[[object, object], Teachers]:
        """``(course key, course code)`` -> who may teach a section of it, in a timetable of
        these programmes. A section that has no name goes by every list of its code."""
        # Asked for when it is needed: most timetables do without.
        serving = cache(partial(programmes_serving_course, [one for one in programmes if one]))

        @cache
        def teachers(course_key: object, course_code: object) -> Teachers:
            named = "::" in str(course_key)
            key = ListKey(one_course(course_key if named else course_code))
            of_code = self._of_code.get(key.code)
            if not of_code:
                return ()
            students_of = {"": None}
            if not self.in_charge(key):
                theirs = (self.homes.get(one, "") for one in serving()(course_key))
                students_of = dict.fromkeys(theirs)
            if not named:
                return _joined(self._held[one] for one in of_code if one.students_of in students_of)
            return _joined(self.teachers(key._replace(students_of=one)) for one in students_of)

        return teachers

    def names(self, key: ListKey) -> list[dict[str, str]]:
        """Who may teach a course, for a department that does not choose them."""
        named = (self.people[teacher] for teacher, _most in self.teachers(key))
        return [
            {"full_name": one.full_name, "full_name_ar": one.full_name_ar}
            for one in named
            if one.is_active
        ]

    def to_wire(self, key: ListKey) -> dict[str, Any]:
        """A list as a page gets it, with the ``version`` that goes back with a save of it."""
        teachers = self.teachers(key)
        return {
            "course": key.course,
            "course_code": key.code,
            "students_of": key.students_of,
            "version": list_version(teachers),
            "instructors": [
                {
                    "id": teacher,
                    "full_name": self.people[teacher].full_name,
                    "full_name_ar": self.people[teacher].full_name_ar,
                    "is_active": self.people[teacher].is_active,
                    "max_sections": most,
                }
                for teacher, most in teachers
            ],
        }


def _joined(lists: Iterable[Teachers]) -> Teachers:
    """Several lists as one: everybody once, with the smallest number they have in one of them."""
    found: dict[int, int | None] = {}
    for teacher, most in chain.from_iterable(lists):
        numbers = [one for one in (found.get(teacher), most) if one is not None]
        found[teacher] = min(numbers, default=None)
    return tuple(found.items())


def sides_of(teachers: Collection[int]) -> set[tuple[int, str]]:
    """``(instructor id, side)`` for each side on which one of them is named for a course."""
    named = CourseTeacher.objects.filter(instructor_id__in=teachers)
    return set(named.values_list("instructor_id", "side"))


# ── Saving ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class TeacherList:
    """One list as somebody wants it saved. ``seen`` is the ``list_version`` of the one they
    changed."""

    key: ListKey
    teachers: Teachers
    seen: str


class BadTeacherLists(ValueError):
    """Lists that cannot be read, and why."""


class ListsOfAProgramme(BadTeacherLists):
    """Lists from a page that was open before each course had one. ``text`` is for who has it
    open, in English and in Arabic."""

    text = (
        "This page is from before an update. Reload it.",
        "هذه الصفحة أقدم من آخر تحديث. أعد تحميلها.",
    )


class UnknownTeacher(ValueError):
    """A list names somebody who is not among the instructors."""


class TeacherListsChanged(Exception):
    """Somebody else has saved one of the lists since it was read. ``lists`` has each of those
    as it is now, as a page gets it."""

    def __init__(self, lists: list[dict[str, Any]]) -> None:
        super().__init__("The teachers were changed by somebody else meanwhile.")
        self.lists = lists


def list_version(teachers: Teachers) -> str:
    """Changes with every change of a list. Who reads a list to edit it gets it, and sends it
    back with the edited one."""
    return sha256(repr(tuple(teachers)).encode()).hexdigest()[:16]


def teacher_lists_of(raw: object) -> list[TeacherList]:
    """The lists of a request, to save them or to count with them, each of them once.

    ``[{"course", "students_of", "instructors": [{"id", "max_sections"}], "seen"}]``, the main
    teacher first. Raises ``BadTeacherLists``. Whether there is such a course, and whose it is,
    is for the caller to know.
    """
    if not isinstance(raw, list) or not all(isinstance(one, dict) for one in raw):
        raise BadTeacherLists("lists must be a list of objects")
    if any("program" in one for one in raw):
        raise ListsOfAProgramme("a list is of a course, not of a programme")
    lists: dict[ListKey, TeacherList] = {}
    for one in raw:
        key = ListKey(one_course(one.get("course")), str(one.get("students_of") or ""))
        seen = one.get("seen")
        if not key.course:
            raise BadTeacherLists("course is required")
        if not isinstance(seen, str) or not seen:
            raise BadTeacherLists("seen is required")
        if key in lists:
            raise BadTeacherLists(f"{key.course} is there twice")
        lists[key] = TeacherList(key, _teachers_of(one.get("instructors")), seen)
    return list(lists.values())


def _teachers_of(raw: object) -> Teachers:
    if not isinstance(raw, list):
        raise BadTeacherLists("instructors must be a list")
    found: dict[int, int | None] = {}
    for entry in raw:
        pk = entry.get("id") if isinstance(entry, dict) else None
        # Within what the database can hold as a number: a longer one would not query.
        if not isinstance(pk, int) or isinstance(pk, bool) or not 0 < pk < 2**63:
            raise BadTeacherLists("each instructor needs an integer id")
        found.setdefault(pk, _most_of(pk, entry.get("max_sections")))  # Twice: the first counts.
    return tuple(found.items())


def _most_of(pk: int, value: object) -> int | None:
    """The number beside a teacher: also typed as text, and an empty field is none."""
    if isinstance(value, str):
        text = value.strip()
        value = int(text) if text.isascii() and text.isdigit() and len(text) < 4 else text or None
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_SECTIONS_LIMIT:
        return value
    raise BadTeacherLists(
        f"max_sections for instructor {pk} must be a whole number "
        f"from 1 to {MAX_SECTIONS_LIMIT}, or empty"
    )


def _one_save_at_a_time() -> None:
    """Until the transaction ends. A SQLite transaction already is alone (IMMEDIATE)."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK])


def save_teacher_lists(
    side: str,
    lists: Sequence[TeacherList],
    *,
    record: Callable[[TeacherList, Teachers], object],
) -> TeacherLists:
    """Save these lists of one side, all of them or none. Answers the lists as they are now.

    When somebody else has saved one of them since it was read, ``TeacherListsChanged`` is
    raised and nothing is saved. A list that is on file already as it is wanted stays as it is,
    whoever saved it. ``record`` gets each list that changed with the teachers it had, in the
    same transaction: what it raises undoes the whole save.

    A timetable that is finished keeps the teachers it has (``timetable_kept_teachers``).
    """
    from core.services.timetable_kept_teachers import keep_due

    keep_due()  # It locks timetables, so it comes before the audit lock.
    with audited_transaction():
        _one_save_at_a_time()
        held = TeacherLists(side)
        old = {one.key: held.teachers(one.key) for one in lists}
        changed = [one for one in lists if one.teachers != old[one.key]]
        if others := [one for one in changed if one.seen != list_version(old[one.key])]:
            raise TeacherListsChanged([held.to_wire(one.key) for one in others])
        _know_everybody(changed)
        for one in changed:
            for said in held.that_say(one.key):  # Also one under a name the course had before.
                CourseTeacher.objects.filter(
                    side=side, course_key=said.course, students_of=said.students_of
                ).delete()
            CourseTeacher.objects.bulk_create(
                CourseTeacher(
                    course_key=one.key.course,
                    side=side,
                    students_of=one.key.students_of,
                    instructor_id=teacher,
                    place=place,
                    max_sections=most,
                )
                for place, (teacher, most) in enumerate(one.teachers)
            )
            record(one, old[one.key])
        return TeacherLists(side)


def _know_everybody(lists: Iterable[TeacherList]) -> None:
    named = {teacher for one in lists for teacher, _most in one.teachers}
    known = set(Instructor.objects.filter(pk__in=named).values_list("pk", flat=True))
    if unknown := named - known:
        raise UnknownTeacher(f"Instructor {min(unknown)} not found")


def hand_over(goes: Instructor, stays: Instructor) -> dict[str, list[Any]]:
    """Two records are one teacher: the lists that name the first name the second from now on. A
    list that names both keeps the one named first, with that one's number. The caller's
    transaction. Answers what was ``moved`` and what was ``removed``, for the audit log."""
    _one_save_at_a_time()
    moved, removed = [], []
    for row in CourseTeacher.objects.filter(instructor=goes).order_by("pk"):
        same_list = {"course_key": row.course_key, "side": row.side, "students_of": row.students_of}
        double = CourseTeacher.objects.filter(instructor=stays, **same_list).first()
        if double is not None:
            less = max(row, double, key=lambda one: one.place)
            removed.append([less.instructor_id, less.place, *same_list.values()])
            less.delete()
            if less is row:
                continue
        moved.append(row.pk)
    CourseTeacher.objects.filter(pk__in=moved).update(instructor=stays)
    return {"moved": moved, "removed": removed}
