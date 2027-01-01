"""Two repairs of the list of people, for the superuser.

``same``: two entries are one person. ``apart``: one entry is two people. Each does all of its
work in one transaction. A preview does it too and lets none of it stand, so what it says is
what would happen; the yes names the preview it answers (``Outcome.seen``) and is refused when
something has changed since. (Before two teachers are joined, planner jobs that died long ago
are marked as failed, as every change of a timetable does, and the timetables that are finished
keep their teachers. That stands.)
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from django.apps import apps
from django.contrib.auth.models import User
from django.utils import timezone

from core.models import (
    AcademicAdvisor,
    CourseInstructor,
    Instructor,
    InstructorTimeRule,
    Person,
    PersonName,
    PlannerJob,
    SectionInstructor,
    TermSectionMeeting,
    UserScope,
)
from core.services import people_names, real_sections
from core.services.access import people, writer
from core.services.access.resolver import today
from core.services.access.writer import Actor, Role, RoleChangeRefused, RoleSpec
from core.services.course_identity import course_display_code
from core.services.instructor_availability import to_minutes
from core.services.people_names import ACCOUNT, ADVISOR, TEACHER, clean_name, name_key
from core.services.planner_job_runner import reconcile_stale_planner_jobs
from core.services.timetable_kept_teachers import keep_due
from core.services.timetable_pr4_instructor import normalise_instructor

Words = tuple[str, str]  # English, Arabic

#: Every place that keeps the number of an advisor: a table and its column. The number of a
#: record that goes stays in none of them. Not here: ``UserScope``, which only the writer
#: changes, and what the events of a case say of the past.
NUMBERS = (
    ("core.Student", "advisor_id"),
    ("core.AdvisorEscalation", "assigned_adviser_id"),
    ("core.TimetableFeedback", "handled_advisor_id"),
    ("core.TimetableFeedback", "assigned_advisor_id"),
    ("core.TimetableFeedback", "routed_advisor_id"),
    ("core.TimetableRequest", "handled_advisor_id"),
    ("core.TimetableRequest", "routed_advisor_id"),
    ("whatsapp_gateway.WhatsAppUserLink", "advisor_id"),
    ("whatsapp_gateway.WhatsAppOtpChallenge", "resolved_advisor_id"),
)
_CASES = ("core.AdvisorEscalation.", "core.TimetableFeedback.", "core.TimetableRequest.")
#: What a teacher has, and what makes two of those rows the same.
TAUGHT: tuple[tuple[Any, tuple[str, ...]], ...] = (
    (SectionInstructor, ("scenario_id", "academic_year", "term", "course_key", "section")),
    (CourseInstructor, ("program", "course_code", "section")),
    (InstructorTimeRule, ("kind", "day_mask", "start_minute", "end_minute")),
)
#: A teacher's number that is kept without a link: the plans of the second timetable engine.
PLANS = ("scheduler.SchedulerPlacement", "instructor_id")

GOES, STAYS, BOTH = "goes", "stays", "both"
#: Whose name it is by where it came from: where the choice starts, not a rule. Any other
#: source is a teacher's.
_OF = {
    people_names.PORTAL: ADVISOR,
    people_names.ADVISOR_SCREEN: ADVISOR,
    people_names.ACCOUNT: ACCOUNT,
}


@dataclass
class Outcome:
    """What a repair does, in sentences for the superuser."""

    lines: list[Words] = field(default_factory=list)
    warnings: list[Words] = field(default_factory=list)
    #: Where both sign in: the two accounts, and the one that stays.
    accounts: tuple[int, ...] = ()
    account: int | None = None
    needs_password: bool = False
    #: ``apart``: the new entry.
    made: int | None = None

    @property
    def seen(self) -> str:
        told = json.dumps([self.lines, self.warnings, self.account])
        return hashlib.sha256(told.encode()).hexdigest()

    def say(self, english: str, arabic: str) -> None:
        self.lines.append((english, arabic))

    def warn(self, english: str, arabic: str) -> None:
        self.warnings.append((english, arabic))


class _OnlyAPreview(Exception):
    def __init__(self, outcome: Outcome) -> None:
        super().__init__()
        self.outcome = outcome


def _done(work: Callable[[], Outcome], seen: str | None) -> Outcome:
    """Do the work; without ``seen`` nothing of it stands."""

    def whole() -> Outcome:
        outcome = work()
        if seen is None:
            raise _OnlyAPreview(outcome)
        if seen != outcome.seen:
            raise RoleChangeRefused(
                "CHANGED_MEANWHILE",
                "Something about these people has changed. Look at the new preview.",
                "تغيّر شيء عن هؤلاء الأشخاص. راجع المعاينة الجديدة.",
            )
        return outcome

    try:
        return writer.alone(whole, names=True)
    except _OnlyAPreview as preview:
        return preview.outcome


@dataclass
class _Entry:
    person: Person
    advisor: AcademicAdvisor | None
    teacher: Instructor | None

    @classmethod
    def of(cls, person: Person) -> _Entry:
        return cls(
            person,
            AcademicAdvisor.objects.filter(person=person).first(),
            Instructor.objects.filter(person=person).first(),
        )

    @classmethod
    def held(cls, person_id: int) -> _Entry:
        """The entry with its rows, locked."""
        person = Person.objects.select_for_update().filter(pk=person_id).first()
        if person is None:
            raise RoleChangeRefused(
                "NOT_FOUND",
                "This person is not on the list any more.",
                "لم يعد هذا الشخص في القائمة.",
                status=404,
            )
        return cls(
            person,
            AcademicAdvisor.objects.select_for_update().filter(person=person).first(),
            Instructor.objects.select_for_update().filter(person=person).first(),
        )

    def is_a(self) -> set[str]:
        have = {ADVISOR: self.advisor, TEACHER: self.teacher, ACCOUNT: self.person.user_id}
        return {kind for kind, there in have.items() if there is not None}


def _b(text: object) -> str:
    """A name or a number inside a sentence that may run the other way."""
    return f"{chr(0x2068)}{text}{chr(0x2069)}"


def _list(texts: Iterable[object]) -> Words:
    marked = [_b(text) for text in texts]
    return ", ".join(marked), "، ".join(marked)


# ── Two entries are one person ───────────────────────────────────


def same(
    actor: Actor,
    stays_id: int,
    goes_id: int,
    *,
    account: int | None = None,
    seen: str | None = None,
    confirmed: bool = False,
) -> Outcome:
    """The first entry stays and gets all that the second has. ``account``: the one that stays
    where both sign in; the other is switched off."""
    if stays_id == goes_id:
        raise RoleChangeRefused("SAME_ENTRY", "Choose another entry.", "اختر سجلًا آخر.", status=400)
    if Instructor.objects.filter(person_id__in=(stays_id, goes_id)).count() == 2:
        # These two take locks of their own, so before ours.
        reconcile_stale_planner_jobs()
        keep_due()

    def work() -> Outcome:
        stays, goes = _Entry.held(stays_id), _Entry.held(goes_id)
        first, second = stays.is_a(), goes.is_a()
        told = Outcome()
        name, other = _b(stays.person.name), _b(goes.person.name)
        if stays.person.name == goes.person.name:
            told.say(
                f"The two entries {name} become one person.",
                f"يصبح السجلان باسم {name} شخصًا واحدًا.",
            )
        else:
            told.say(
                f"{name} and {other} become one person with the name {name}.",
                f"يصبح {name} و{other} شخصًا واحدًا باسم {name}.",
            )
        _against(stays, goes, told)
        record: dict[str, Any] = {
            "person": stays_id,
            "name": stays.person.name,
            "joined": goes_id,
            "joined_name": goes.person.name,
            "names": _names_go_along(stays, goes, told),
            "teacher": _teachers(stays, goes, told),
            "sign_in": _sign_in(actor, stays, goes, account, confirmed or seen is None, told),
        }
        if goes.person.name_en and not stays.person.name_en:
            Person.objects.filter(pk=stays_id).update(name_en=goes.person.name_en)
        goes.person.delete()
        if _for_good(first, second, _Entry.held(stays_id)):
            told.warn("This cannot be taken back.", "لا يمكن التراجع عن هذا.")
        writer.audit(actor, "people.same", {key: one for key, one in record.items() if one})
        return told

    return _done(work, seen)


def _against(stays: _Entry, goes: _Entry, told: Outcome) -> None:
    """What speaks against one person."""
    if stays.teacher is not None and goes.teacher is not None:
        classes = _at_the_same_time(stays.teacher, goes.teacher)
        if classes is not None:
            first, second = map(_b, classes)
            told.warn(
                f"Look again: {first} and {second} are at the same time, "
                "and each of the two teaches one of them.",
                f"تحقق مرة أخرى: {first} و{second} في وقت واحد، ويدرّس كل منهما واحدة.",
            )
    about = people_names.about({stays.person.pk, goes.person.pk})
    ours, theirs = about[stays.person.pk].sides, about[goes.person.pk].sides
    if ours and theirs and not ours & theirs:
        told.warn(
            "Look again: one of the two has only men, the other only women.",
            "تحقق مرة أخرى: أحدهما لديه طلاب فقط، والآخر طالبات فقط.",
        )


def _for_good(first: set[str], second: set[str], now: _Entry) -> bool:
    """Whether ``apart`` could not make the two entries again: both had a record of one kind,
    one had nothing but names, or the account of one is that of the other's number now."""
    one_number = {ADVISOR, ACCOUNT} <= now.is_a() and not _has_own_account(now)
    mixed = one_number and (ADVISOR in first) != (ACCOUNT in first)
    return bool(first & second) or not first or not second or mixed


def _at_the_same_time(first: Instructor, second: Instructor) -> tuple[str, str] | None:
    """A real class of each of the two that overlap, in one term."""
    classes: list[list[tuple[str, tuple[str, str, str], int, int]]] = []
    for teacher in (first, second):
        held = set(
            real_sections.teachers_of_any_term()
            .filter(instructor=teacher)
            .values_list("academic_year", "term", "course_key", "section")
        )
        rows = TermSectionMeeting.objects.filter(
            term_section__in=real_sections.of_any_term().filter(
                course_key__in={course for _year, _term, course, _section in held}
            )
        ).select_related("term_section")
        found = []
        for row in rows:
            owned = row.term_section
            of = (owned.academic_year, owned.term)
            start, end = to_minutes(row.start_time), to_minutes(row.end_time)
            if (
                (*of, owned.course_key, owned.section) in held
                and start is not None
                and end is not None
            ):
                code = course_display_code(owned.course_key, owned.course_code, owned.course_number)
                found.append((f"{code} {owned.section}", (*of, row.day), start, end))
        classes.append(sorted(found))
    for name, day, start, end in classes[0]:
        for name2, day2, start2, end2 in classes[1]:
            if name != name2 and day == day2 and start < end2 and start2 < end:
                return name, name2
    return None


def _names_go_along(stays: _Entry, goes: _Entry, told: Outcome) -> list[str]:
    """Every name of the entry that goes stays known, also the one on a row of its own."""
    before = set(stays.person.names.values_list("key", flat=True))
    for one in goes.person.names.order_by("pk"):
        people_names.add_spelling(
            stays.person, one.spelling, source=one.source, by=one.confirmed_by
        )
    if goes.advisor is not None:
        people_names.add_spelling(stays.person, goes.advisor.full_name, source=people_names.PORTAL)
    if goes.teacher is not None:
        people_names.add_spelling(
            stays.person, goes.teacher.full_name, source=people_names.TEACHER_SCREEN
        )
    new = stays.person.names.exclude(key__in=before).order_by("pk")
    names = list(new.values_list("spelling", flat=True))
    if names:
        english, arabic = _list(names)
        told.say(f"Also known from now on: {english}.", f"ويُعرف من الآن أيضًا باسم: {arabic}.")
    return names


# ── The teacher records ──────────────────────────────────────────


def _teachers(stays: _Entry, goes: _Entry, told: Outcome) -> dict[str, Any]:
    if goes.teacher is None:
        return {}
    if stays.teacher is None:
        goes.teacher.person = stays.person
        goes.teacher.save(update_fields=["person"])
        told.say(
            "The teacher record belongs to this person from now on.",
            "يصبح سجل الأستاذ لهذا الشخص.",
        )
        return {"id": goes.teacher.pk}
    return _one_teacher(goes.teacher, stays.teacher, told)


def _one_teacher(goes: Instructor, stays: Instructor, told: Outcome) -> dict[str, Any]:
    """All that the first has goes to the second, and the first is deleted."""
    if PlannerJob.objects.filter(
        status__in=(PlannerJob.STATUS_QUEUED, PlannerJob.STATUS_RUNNING)
    ).exists():
        # It writes the teachers it read at its start when it ends.
        raise RoleChangeRefused(
            "PLANNER_BUSY",
            "A timetable is being calculated. Join two teachers when it is finished.",
            "يجري حساب جدول الآن. ادمج الأستاذين بعد انتهائه.",
        )
    real = real_sections.teachers_of_any_term().filter(instructor=goes).count()
    planned = goes.section_links.filter(scenario__isnull=False).count()
    courses, times = goes.course_links.count(), goes.time_rules.count()
    taught = {model.__name__: _moved(model, same_by, goes, stays) for model, same_by in TAUGHT}
    texts = _timetables_show(goes, stays)
    table, column = PLANS
    plans = apps.get_model(table).objects.filter(**{column: goes.pk})
    plans.update(**{column: stays.pk})
    details = {
        name: getattr(goes, name)
        for name in (
            "full_name",
            "full_name_ar",
            "email",
            "employee_no",
            "department",
            "max_weekly_hours",
            "is_active",
        )
    }
    goes_id = goes.pk
    goes.delete()
    for name in ("full_name_ar", "email", "employee_no"):
        setattr(stays, name, getattr(stays, name) or details[name])
    stays.department = _programmes_of_both(stays.department, details["department"])
    if stays.max_weekly_hours is None:
        stays.max_weekly_hours = goes.max_weekly_hours
    stays.is_active = stays.is_active or goes.is_active
    stays.save()
    _say_removed(
        told,
        (f"The teacher record {_b(goes.full_name)}", f"سجل الأستاذ {_b(goes.full_name)}"),
        (_b(stays.full_name), _b(stays.full_name)),
        [
            (real, "real sections", "الشعب الفعلية"),
            (planned, "sections in saved timetables", "شعب في الجداول المحفوظة"),
            (courses, "courses", "المقررات"),
            (times, "rules about times", "قواعد الأوقات"),
            (texts, "names in timetables", "أسماء في الجداول"),
        ],
    )
    return {"from": goes_id, "to": stays.pk, "row": details, "taught": taught, "names": texts}


def _moved(
    model: Any, same_by: tuple[str, ...], goes: Instructor, stays: Instructor
) -> dict[str, list[Any]]:
    """Give the rows of one table to the other teacher. Where both have the same row one of
    them is left: that of the main teacher."""

    def what(row: Any) -> tuple[Any, ...]:
        return tuple(getattr(row, name) for name in same_by)

    own = {what(row): row for row in model.objects.select_for_update().filter(instructor=stays)}
    moved, removed = [], []
    for row in model.objects.select_for_update().filter(instructor=goes).order_by("pk"):
        double = own.get(what(row))
        if double is not None:
            main = getattr(row, "role", "") == "primary" and double.role != "primary"
            less = double if main else row
            removed.append([less.instructor_id, getattr(less, "role", ""), *what(less)])
            less.delete()
            if not main:
                continue
        moved.append(row.pk)
    model.objects.filter(pk__in=moved).update(instructor=stays, updated_at=timezone.now())
    return {"moved": moved, "removed": removed}


def _timetables_show(goes: Instructor, stays: Instructor) -> int:
    """The timetables name a teacher in words, and find the record by them."""
    texts = TermSectionMeeting.objects.exclude(instructor="").values_list("instructor", flat=True)
    spelt = [one for one in texts.distinct() if normalise_instructor(one) == goes.normalised_name]
    rows = TermSectionMeeting.objects.filter(instructor__in=spelt)
    at = ("term_section_id", "day", "start_time", "end_time", "room")
    named = TermSectionMeeting.objects.filter(
        instructor=stays.full_name, term_section__in=rows.values("term_section")
    )
    taken = set(named.values_list(*at))
    ids = []
    for pk, *place in rows.order_by("pk").values_list("pk", *at):
        if tuple(place) in taken:
            # One class that named both: it is one class of one teacher now.
            TermSectionMeeting.objects.filter(pk=pk).delete()
            continue
        taken.add(tuple(place))
        ids.append(pk)
    return TermSectionMeeting.objects.filter(pk__in=ids).update(instructor=stays.full_name)


def _programmes_of_both(first: str, second: str) -> str:
    """The programmes of two records in one text, each once."""
    codes = [one.strip() for one in f"{first},{second}".replace(";", ",").split(",")]
    return ",".join(dict.fromkeys(one for one in codes if one))


def _say_removed(told: Outcome, what: Words, to: Words, had: list[tuple[int, str, str]]) -> None:
    english = [f"{name}: {number}" for number, name, _name in had if number]
    arabic = [f"{name}: {number}" for number, _name, name in had if number]
    told.say(
        f"{what[0]} is removed."
        + (f" What it had goes to {to[0]} ({', '.join(english)})." if english else ""),
        f"يُحذف {what[1]}."
        + (f" وينتقل ما فيه إلى {to[1]} ({'، '.join(arabic)})." if arabic else ""),
    )


# ── The advisor records and the accounts ─────────────────────────


def _sign_in(
    actor: Actor,
    stays: _Entry,
    goes: _Entry,
    wanted: int | None,
    confirmed: bool,
    told: Outcome,
) -> dict[str, Any]:
    """One advisor's number and one account, linked to each other."""
    record: dict[str, Any] = {}
    numbers = {row.advisor_id for row in (stays.advisor, goes.advisor) if row is not None}
    row = stays.advisor or goes.advisor
    number = row.advisor_id if row is not None else ""
    keeps, leaves = _which_account(actor, stays, goes, wanted, numbers, told)
    Person.objects.filter(pk=goes.person.pk).update(user=None)
    Person.objects.filter(pk=stays.person.pk).update(user_id=keeps)
    if goes.advisor is not None and stays.advisor is None:
        goes.advisor.person = stays.person
        goes.advisor.save(update_fields=["person"])
        told.say(
            f"The advisor record no. {_b(number)} belongs to this person from now on.",
            f"يصبح سجل المرشد رقم {_b(number)} لهذا الشخص.",
        )
        record["advisor"] = {"id": number}
    elif goes.advisor is not None and stays.advisor is not None:
        rows = (goes.advisor, stays.advisor)
        record["advisor"] = _one_advisor(actor, *rows, keeps, leaves, told)
    if keeps is not None:
        if keeps == goes.person.user_id and leaves is None:
            told.say(
                f"The account {_b(_username(keeps))} belongs to this person from now on.",
                f"يصبح الحساب {_b(_username(keeps))} لهذا الشخص.",
            )
        gets = _advising(leaves, numbers) if leaves is not None else None
        _linked(actor, keeps, number, numbers, gets, told)
        record["account"] = _username(keeps)
    if leaves is not None and keeps is not None:
        record["switched_off"] = _username(leaves)
        _switched_off(actor, leaves, numbers, User.objects.get(pk=keeps), confirmed, told)
    return record


def _which_account(
    actor: Actor,
    stays: _Entry,
    goes: _Entry,
    wanted: int | None,
    numbers: set[str],
    told: Outcome,
) -> tuple[int | None, int | None]:
    """The account that stays and the one that is switched off."""
    first, second = stays.person.user_id, goes.person.user_id
    if first is None or second is None:
        return (second if first is None else first), None

    def less(user_id: int) -> tuple[bool, bool, bool]:
        """Nobody switches their own account off; then the one that can stay, and that is on."""
        on = User.objects.get(pk=user_id).is_active
        return user_id != actor.user_id, bool(_of_somebody_else(user_id, numbers)), not on

    keeps = min((first, second), key=less) if wanted is None else wanted
    if keeps not in (first, second):
        raise RoleChangeRefused(
            "ACCOUNT_UNKNOWN", "Choose one of the two accounts.", "اختر أحد الحسابين.", status=400
        )
    told.accounts, told.account = (first, second), keeps
    return keeps, second if keeps == first else first


def _username(user_id: int) -> str:
    return User.objects.values_list("username", flat=True).get(pk=user_id)


def _link_of(user_id: int) -> str:
    link = UserScope.objects.filter(user_id=user_id).values_list("advisor_id", flat=True).first()
    return (link or "").strip()


def _of_somebody_else(user_id: int, numbers: set[str]) -> str:
    """The number this account is linked to where it is no number of this person."""
    link = _link_of(user_id)
    if link in {"", *numbers}:
        return ""
    return link if AcademicAdvisor.objects.filter(advisor_id=link).exists() else ""


def _live(roles: Iterable[RoleSpec]) -> list[RoleSpec]:
    return [one for one in roles if one.ends_on is None or one.ends_on >= today()]


def _roles(user_id: int) -> list[RoleSpec]:
    return _live(writer.held_by(User.objects.get(pk=user_id)))


def _advising(user_id: int, numbers: set[str]) -> RoleSpec | None:
    """The Advisor role with which this account sees the students of the person."""
    if _link_of(user_id) not in numbers:
        return None
    return next((one for one in _roles(user_id) if one.role == Role.ADVISOR), None)


def _one_advisor(
    actor: Actor,
    goes: AcademicAdvisor,
    stays: AcademicAdvisor,
    keeps: int | None,
    leaves: int | None,
    told: Outcome,
) -> dict[str, Any]:
    """Whoever has the first number gets the second, and the first is deleted."""
    old, new = goes.advisor_id, stays.advisor_id
    moved: dict[str, list[str]] = {}
    for table, column in NUMBERS:
        rows = apps.get_model(table).objects.filter(**{column: old})
        ids = [str(pk) for pk in rows.order_by("pk").values_list("pk", flat=True)]
        if ids:
            moved[f"{table}.{column}"] = ids
            rows.update(**{column: new})
    linked = UserScope.objects.order_by("user_id")
    if leaves is not None:
        linked = linked.exclude(user_id=leaves)
    too = User.objects.filter(is_active=True, userscope__in=linked.filter(advisor_id=new))
    if keeps is not None:
        too = too.exclude(pk=keeps)
    too_names = [
        user.username
        for user in too.order_by("pk")
        if any(one.role == Role.ADVISOR for one in _roles(user.pk))
    ]
    others = []
    for user_id in list(linked.filter(advisor_id=old).values_list("user_id", flat=True)):
        writer.renumber_advisor(actor, user_id, new)
        others.append(_username(user_id))
    people_names.next_account(new)
    details = {
        name: getattr(goes, name) for name in ("full_name", "email", "department", "created_at")
    }
    goes.delete()
    stays.department = _programmes_of_both(stays.department, details["department"])
    if _made_up(stays.email) and not _made_up(details["email"]):
        stays.email = details["email"]
    stays.save(update_fields=["department", "email"])
    students = len(moved.get("core.Student.advisor_id", []))
    # One case can have the number in two of its columns.
    cases = len({pk for at, ids in moved.items() if at.startswith(_CASES) for pk in ids})
    _say_removed(
        told,
        (f"The advisor record no. {_b(old)}", f"سجل المرشد رقم {_b(old)}"),
        (f"no. {_b(new)}", f"الرقم {_b(new)}"),
        [
            (students, "students", "الطلاب"),
            (cases, "requests and questions", "الطلبات والأسئلة"),
        ],
    )
    if others:
        english, arabic = _list(others)
        told.say(
            f"Linked to no. {_b(new)} instead of {_b(old)}: {english}.",
            f"يُربط بالرقم {_b(new)} بدلًا من {_b(old)}: {arabic}.",
        )
    if too_names:
        english, arabic = _list(too_names)
        told.warn(
            f"Other accounts linked to no. {_b(new)}, which get these students too: {english}.",
            f"حسابات أخرى مرتبطة بالرقم {_b(new)} وتعرض هؤلاء الطلاب أيضًا: {arabic}.",
        )
    return {"from": old, "to": new, "row": details, "moved": moved, "accounts": others}


def _made_up(email: str) -> bool:
    return email.endswith("@placeholder.local")


def _linked(
    actor: Actor, user_id: int, number: str, numbers: set[str], gets: RoleSpec | None, told: Outcome
) -> None:
    """The account sees the students of the person's number, as far as its roles let it."""
    if not number:
        return
    link, name = _link_of(user_id), _b(_username(user_id))
    if other := _of_somebody_else(user_id, numbers):
        raise RoleChangeRefused(
            "LINKED_ELSEWHERE",
            f"The account {name} is linked to advisor no. {_b(other)}, who is somebody else. "
            "Change that on the account's page first.",
            f"الحساب {name} مرتبط بالمرشد رقم {_b(other)}، وهو شخص آخر. "
            "غيّر ذلك في صفحة الحساب أولًا.",
        )
    roles = writer.held_by(User.objects.get(pk=user_id))
    advises = next((one for one in _live(roles) if one.role == Role.ADVISOR), None)
    if advises or gets is None:
        if advises and gets and _longer(gets, advises):
            told.warn(
                f"The role Advisor of {name} ends on {_b(advises.ends_on)}. The other account "
                "had it longer. Change that on the account's page if needed.",
                f"ينتهي دور المرشد للحساب {name} في {_b(advises.ends_on)}، وكان للحساب الآخر "
                "مدة أطول. غيّر ذلك في صفحة الحساب إن لزم.",
            )
        if link != number:
            writer.set_roles(actor, user_id, roles, advisor_id=number)
            told.say(
                f"{name} is linked to advisor no. {_b(number)}.",
                f"يُربط {name} بالمرشد رقم {_b(number)}.",
            )
        if link != number and not advises:
            told.warn(
                f"{name} does not have the role Advisor, so it does not show the students yet.",
                f"لا يحمل {name} دور المرشد، فلا يعرض الطلاب بعد.",
            )
        return
    others = [one for one in roles if one.role != Role.ADVISOR]
    writer.set_roles(actor, user_id, [*others, gets], advisor_id=number)
    told.say(
        f"{name} gets the role Advisor and is linked to advisor no. {_b(number)}.",
        f"يُمنح {name} دور المرشد ويُربط بالمرشد رقم {_b(number)}.",
    )


def _longer(one: RoleSpec, other: RoleSpec) -> bool:
    return other.ends_on is not None and (one.ends_on is None or one.ends_on > other.ends_on)


def _switched_off(
    actor: Actor, user_id: int, numbers: set[str], keeps: User, confirmed: bool, told: Outcome
) -> None:
    user = User.objects.get(pk=user_id)
    roles = _roles(user_id)
    link, other = _link_of(user_id), _of_somebody_else(user_id, numbers)
    name, stays = _b(user.username), _b(keeps.username)
    if link:  # it is nobody's now, and no advisor is to have one that is switched off
        writer.link_advisor(actor, user_id, "")
    if user.is_active:
        told.needs_password = any(one.role == Role.SUPERUSER for one in roles)
        writer.set_active(actor, user_id, False, confirmed=confirmed)
        told.say(
            f"The account {name} is switched off. {stays} stays.",
            f"يُوقف الحساب {name} ويبقى {stays}.",
        )
    else:
        told.say(
            f"The account {name} is switched off already. {stays} stays.",
            f"الحساب {name} موقوف من قبل، ويبقى {stays}.",
        )
    if not keeps.is_active:
        told.warn(
            f"{stays} is switched off too, so this person cannot sign in. Switch it on on its "
            "page if needed.",
            f"الحساب {stays} موقوف أيضًا، فلا يستطيع هذا الشخص الدخول. شغّله من صفحته إن لزم.",
        )
    if other:
        told.warn(
            f"{name} was linked to advisor no. {_b(other)}, who is somebody else, and is not any "
            f"more. Link another account to no. {_b(other)} if that is still needed.",
            f"كان {name} مرتبطًا بالمرشد رقم {_b(other)}، وهو شخص آخر، ولم يعد مرتبطًا به. "
            f"اربط حسابًا آخر بالرقم {_b(other)} إن بقيت الحاجة إليه.",
        )
    told_already = bool(other) or link in numbers
    rest = [one for one in roles if not (told_already and one.role == Role.ADVISOR)]
    if rest:
        english = "; ".join(people.spec_words(one, arabic=False) for one in rest)
        arabic = "؛ ".join(people.spec_words(one, arabic=True) for one in rest)
        told.warn(
            f"{name} also had: {english}. Give it to {stays} if it is still needed.",
            f"كان {name} يحمل أيضًا: {arabic}. امنحه للحساب {stays} إن بقيت الحاجة إليه.",
        )


# ── One entry is two people ──────────────────────────────────────


def _has_own_account(entry: _Entry) -> bool:
    """An account that is not simply the one of the advisor's number."""
    user_id = entry.person.user_id
    if user_id is None:
        return False
    return entry.advisor is None or _link_of(user_id) != entry.advisor.advisor_id


def _present(entry: _Entry) -> list[str]:
    found = {
        ADVISOR: entry.advisor is not None,
        TEACHER: entry.teacher is not None,
        ACCOUNT: _has_own_account(entry),
    }
    return [part for part, there in found.items() if there]


def parts(person: Person) -> list[str]:
    """What of this person can be somebody else: the advisor, with the account of that number;
    the teacher; an account without that number. Of two parts only the second is offered:
    taking the first off would make the same two people."""
    have = _present(_Entry.of(person))
    return have if len(have) > 2 else have[1:]


def begins(person: Person, part: str) -> dict[str, str]:
    """Where the choice for each name starts when ``part`` goes, by its key: a name goes with
    the record it stands on, any other with the record its source speaks of. Where none would
    go (an account has no record with a name), two people have the name of the entry."""
    leaving, staying = _own_keys(_Entry.of(person), part)
    found = {}
    for key, source in person.names.values_list("key", "source"):
        if key in staying:
            found[key] = BOTH if key == leaving else STAYS
        else:
            goes = key == leaving or _OF.get(source, TEACHER) == part
            found[key] = GOES if goes else STAYS
    if set(found.values()) == {STAYS}:
        own = name_key(person.name)
        found[own if own in found else next(iter(found))] = BOTH
    return found


def apart(
    actor: Actor,
    person_id: int,
    part: str,
    choices: Mapping[str, str],
    *,
    seen: str | None = None,
) -> Outcome:
    """``part`` of this entry is somebody else, who gets an entry of their own.

    ``choices``, by the key of a name: ``GOES``, ``STAYS`` or ``BOTH``; without one as it
    ``begins``. The name on a record is where the record is, whatever is chosen.
    """

    def work() -> Outcome:
        entry = _Entry.held(person_id)
        if part not in parts(entry.person):
            raise RoleChangeRefused(
                "NOT_TWO",
                "This entry cannot be taken apart like that. Open the page again.",
                "لا يمكن فصل هذا السجل بهذه الطريقة. افتح الصفحة من جديد.",
            )
        own = _own_names(entry)
        leaving, staying = _own_keys(entry, part)
        start = begins(entry.person, part)
        going, left = [], []
        for one in entry.person.names.order_by("pk"):
            choice = choices.get(one.key) or start[one.key]
            if choice != STAYS or one.key == leaving:
                going.append(one)
            if choice != GOES or one.key in staying:
                left.append(one)
        name = own.pop(part) or (going[0].spelling if going else "")
        remains = next(filter(None, [*own.values(), *(one.spelling for one in left)]), "")
        if not name or not remains:
            raise RoleChangeRefused(
                "NAME_MISSING",
                "Each of the two needs a name. Choose a name that goes and one that stays.",
                "يحتاج كل منهما إلى اسم. اختر اسمًا ينتقل واسمًا يبقى.",
                status=400,
            )
        made = people_names.new_person(name, source="apart", by=actor.username, known=going)
        keys = {one.key for one in left}
        PersonName.objects.filter(person=entry.person).exclude(key__in=keys).delete()
        if name_key(entry.person.name) not in keys:
            entry.person.name = clean_name(remains)
            entry.person.save(update_fields=["name"])
            people_names.add_spelling(entry.person, remains, source="apart", by=actor.username)
        _record_goes(entry, part, made)
        told = Outcome(made=made.pk)
        _describe(entry.person, told, "stays here", "يبقى هنا")
        _describe(made, told, "becomes a person of their own", "يصبح شخصًا مستقلًا")
        told.say(
            "Roles, students and timetables stay as they are.",
            "تبقى الأدوار والطلاب والجداول كما هي.",
        )
        record = {
            "person": person_id,
            "name": entry.person.name,
            "part": part,
            "made": made.pk,
            "made_name": made.name,
            "names_gone": [one.spelling for one in going if one.key not in keys],
            "names_of_both": [one.spelling for one in going if one.key in keys],
        }
        writer.audit(actor, "people.apart", record)
        return told

    return _done(work, seen)


def _own_names(entry: _Entry) -> dict[str, str]:
    """The name that each part has on its own record, "" where it has none."""
    names = {}
    for part in _present(entry):
        if part == ACCOUNT:
            assert entry.person.user_id is not None  # the part is there
            name = User.objects.get(pk=entry.person.user_id).get_full_name()
        else:
            row = entry.advisor if part == ADVISOR else entry.teacher
            name = row.full_name if row is not None else ""
        names[part] = clean_name(name)
    return names


def _own_keys(entry: _Entry, part: str) -> tuple[str, set[str]]:
    """The key of the name on the record that goes, and those on the records that stay."""
    keys = {one: name_key(name) for one, name in _own_names(entry).items()}
    return keys.pop(part), set(keys.values()) - {""}


def _record_goes(entry: _Entry, part: str, made: Person) -> None:
    row = {ADVISOR: entry.advisor, TEACHER: entry.teacher}.get(part)
    if row is not None:
        row.person = made
        row.save(update_fields=["person"])
    else:
        Person.objects.filter(pk=entry.person.pk).update(user=None)
        Person.objects.filter(pk=made.pk).update(user_id=entry.person.user_id)
    if entry.advisor is not None:
        people_names.next_account(entry.advisor.advisor_id)


def _describe(person: Person, told: Outcome, english: str, arabic: str) -> None:
    names = _list(person.names.order_by("pk").values_list("spelling", flat=True))
    user_id = Person.objects.values_list("user_id", flat=True).get(pk=person.pk)
    is_a: list[list[str]] = []
    for in_arabic in (False, True):
        records = people.records([person.pk], arabic=in_arabic).get(person.pk, [])
        words = [f"{one['name']} ({one['places'][0]})" for one in records]
        if user_id is not None:
            account = _b(_username(user_id))
            words.append(f"حساب {account}" if in_arabic else f"account {account}")
        is_a.append(words)
    told.say(
        f"{_b(person.name)} {english}: {', '.join(is_a[0])}. Names: {names[0]}.",
        f"{_b(person.name)} {arabic}: {'، '.join(is_a[1])}. الأسماء: {names[1]}.",
    )
