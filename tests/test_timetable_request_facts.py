"""Who has a student's request, what comes next and until when, as the student reads it.

The facts at the top of a request's page while staff have it, for every place it can be in, reached
through the real services on days that are written down; and where it is the student's turn, that
none of them is told. The sentences are written out here in both languages: a page that says the
wrong person has it, or names a day that is not so, is worse than one that says nothing. From when
on a request is late has its own tests (`test_timetable_request_wait`), and so has the page around
the facts (`test_timetable_request_student_views`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from core.models import AcademicAdvisor, Department, Programme, Student, TimetableRequest
from core.services import real_sections, registration_day
from core.services import timetable_request as requests
from core.services import timetable_request_staff as staff_service
from core.services import timetable_request_where as where
from core.services.advisor_names import PLACEHOLDER_ADVISOR_NAMES
from core.services.timetable_request_where import State
from tests import student_planner_support as sp
from tests import timetable_request_support as support
from tests.test_timetable_request_student_views import (
    Screen,
    by_staff,
    mark,
    see,
    url,
)

pytestmark = pytest.mark.django_db

LANGUAGES = ("en", "ar")
MON, TUE, WED, THU = "2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"
FRI = "2027-01-01"
LAST_DAY = date(2027, 1, 14)


class Clock:
    """The time as a test says it. Each reading is a moment after the one before."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = datetime.now(tz=ZoneInfo("Asia/Riyadh"))
        self.set(MON)
        monkeypatch.setattr(timezone, "now", self)

    def set(self, day: str, hour: int = 10) -> None:
        self.at = datetime.fromisoformat(f"{day}T{hour:02d}:00").replace(
            tzinfo=ZoneInfo("Asia/Riyadh")
        )

    def __call__(self) -> datetime:
        self.at += timedelta(milliseconds=1)
        return self.at


@pytest.fixture(name="place")
def _place(settings, monkeypatch) -> SimpleNamespace:
    """A student with an advisor who uses the site, in a programme of a department where somebody
    can answer; the day until which registration can be changed is on file."""
    support.switch_on(settings)
    settings.TIME_ZONE = "Asia/Riyadh"
    clock = Clock(monkeypatch)
    sp.build_world()
    people = support.make_people()
    department = Department.objects.create(
        code="MADEUP", name="Made-up Studies", name_ar="الدراسات الافتراضية"
    )
    Programme.objects.create(code=sp.PROGRAM, name="M", name_ar="M", department=department)
    AcademicAdvisor.objects.create(
        advisor_id=support.ADVISOR, full_name="Omar Sami", email="omar@example.invalid"
    )
    User.objects.filter(pk=people.advisor.pk).update(last_login=clock())
    registration_day.set_day(real_sections.planned(), LAST_DAY)
    people.clock = clock
    return people


def opens(case: TimetableRequest, user: User) -> None:
    staff_service.record_view(support.staff(user), case)


def _sent(p: SimpleNamespace) -> None:
    p.case = support.sent_request("SP211")


def _opened(p: SimpleNamespace) -> None:
    opens(p.case, p.advisor)


def _marked(p: SimpleNamespace) -> None:
    mark(p.case, p.advisor, "DONE")


def _marked_by_the_department(p: SimpleNamespace) -> None:
    mark(p.case, p.department, "DONE")


def _asked(p: SimpleNamespace) -> None:
    by_staff(staff_service.ask, p.case, p.advisor, message="Which one?")


def _replied(p: SimpleNamespace) -> None:
    requests.reply(student_id=sp.SID, reference=p.case.reference, body="This one")


def _passed_on(p: SimpleNamespace) -> None:
    by_staff(staff_service.forward, p.case, p.advisor, note="Between us")


def _given_back(p: SimpleNamespace) -> None:
    by_staff(staff_service.give_back, p.case, p.department, note="Between us")


def _made(p: SimpleNamespace) -> None:
    support.finish(p.case, p.advisor, SP211="DONE")


def _none_made(p: SimpleNamespace) -> None:
    support.finish(p.case, p.advisor, SP211="NOT_POSSIBLE:FULL")


def _sent_back(p: SimpleNamespace) -> None:
    p.case.refresh_from_db()
    requests.reopen(
        student_id=sp.SID, reference=p.case.reference, version=p.case.version, body="Not there"
    )


def _corrected(p: SimpleNamespace) -> None:
    by_staff(staff_service.change_answers, p.case, p.advisor)


def _nothing(p: SimpleNamespace) -> None:
    """The day comes, and nobody does anything."""


# ── what is read ─────────────────────────────────────────────────

ADVISOR = ("Omar Sami, your academic advisor", "لدى Omar Sami، مرشدك الأكاديمي")
DEPARTMENT = ("The department of Made-up Studies", "لدى قسم الدراسات الافتراضية")
UNOPENED = ("Not opened yet.", "لم يُفتح بعد.")
UNOPENED_SINCE = ("Not opened since then.", "لم يُفتح بعد ذلك.")
DEPARTMENT_TOO = (
    "The department of Made-up Studies can answer it too.",
    "ويمكن أن يرد عليه قسم الدراسات الافتراضية أيضًا.",
)
#: What comes next is the same wherever staff have it.
ANSWERS = (
    "The answer to each change, here and on your home page",
    "الرد على كل تغيير، هنا وفي صفحتك الرئيسية",
)
NOT_YET = ("Your registration has not changed yet.", "لم يتغيّر تسجيلك بعد.")
EARLIER = (
    "Until the new answers are ready, you see the earlier ones.",
    "تبقى الردود السابقة معروضة هنا حتى تصدر الردود الجديدة.",
)
# What is done with it until then, behind the sign beside "What comes next".
CHECKED = (
    "Each change is checked, and made in the university portal where it is possible.",
    "يُراجَع كل تغيير، ويُجرى الممكن منها في بوابة الجامعة.",
)
TOGETHER = (
    "The answers to all the changes come together, when the work is finished.",
    "تصل الردود على كل التغييرات معًا عند انتهاء العمل.",
)
THEY_DECIDE = ("The department decides what can be done.", "يقرر القسم ما يمكن إجراؤه.")
AGAIN = ("Your advisor looks at it again.", "يراجعه مرشدك من جديد.")
#: The year is said of a day in another one than today's.
LAST = (
    "The last day to change registration is Thursday 14 January 2027.",
    "آخر يوم للحذف والإضافة هو الخميس 14 يناير 2027.",
)
LAST_THIS_YEAR = (
    "The last day to change registration is Thursday 14 January.",
    "آخر يوم للحذف والإضافة هو الخميس 14 يناير.",
)
UNKNOWN = (
    "The last day to change registration is not on this site yet. The university announces it.",
    "لم يُدرج آخر يوم للحذف والإضافة هنا بعد، وتعلنه الجامعة.",
)


@dataclass(frozen=True)
class Late:
    """From which day a request is late, or since which, and what that means."""

    key: str
    day: tuple[str, str]
    about: tuple[str, str]


def late_from(english: str, arabic: str, *, department: bool = True) -> Late:
    """Before which day an answer is in time, and who could give one from then on."""
    more = (
        (
            ", and the department of Made-up Studies can answer it too",
            "، ويمكن أن يرد عليه قسم الدراسات الافتراضية أيضًا",
        )
        if department
        else ("", "")
    )
    return Late(
        "late_from",
        (english, arabic),
        (
            f"If there is no answer before {english}, the request is listed as late{more[0]}.",
            f"إذا لم يصدر الرد قبل يوم {arabic} فسيُدرج الطلب ضمن الطلبات المتأخرة{more[1]}.",
        ),
    )


#: What came on Monday is late from Thursday, on Tuesday from Sunday, on Wednesday from Monday.
THURSDAY = late_from("Thursday 31 December", "الخميس 31 ديسمبر")
THURSDAY_THEMSELVES = late_from("Thursday 31 December", "الخميس 31 ديسمبر", department=False)
SUNDAY = late_from("Sunday 3 January", "الأحد 3 يناير")
MONDAY = late_from("Monday 4 January 2027", "الاثنين 4 يناير 2027")
NEXT_SUNDAY_THEMSELVES = late_from("Sunday 10 January", "الأحد 10 يناير", department=False)
SINCE_THURSDAY = Late(
    "late_since",
    ("Thursday 31 December", "الخميس 31 ديسمبر"),
    (
        "It has been listed as late since Thursday 31 December.",
        "الطلب مدرج ضمن الطلبات المتأخرة منذ يوم الخميس 31 ديسمبر.",
    ),
)
IS_MADE = ("Does the portal show SP211 M2?", "هل ظهرت SP211 M2 في بوابة الجامعة؟")
IS_CLEAR = ("Is the answer clear?", "هل الرد واضح؟")
UNTIL = (" Until Tuesday 12 January 2027", " حتى الثلاثاء 12 يناير 2027")


@dataclass(frozen=True)
class Scene:
    #: What was done, each thing on its day. The page is read on the last of these days.
    steps: tuple[tuple[str, Callable[[SimpleNamespace], None]], ...]
    #: The lines beside "Who has it" and "What comes next". None where staff do not have it: what
    #: the student can do then stands at the foot of the page.
    who: tuple[tuple[str, str], ...] = ()
    next: tuple[tuple[str, str], ...] = ()
    until_then: tuple[str, str] = ("", "")
    late: Late | None = None
    #: The last day to change registration, in the head of the request.
    last: tuple[str, str] = LAST
    #: What the student is asked about an answer, and until which day they can say it is wrong.
    question: tuple[str, str] = ("", "")


SCENES = {
    "sent": Scene(
        ((MON, _sent),),
        who=(ADVISOR, UNOPENED),
        next=(ANSWERS, NOT_YET),
        until_then=CHECKED,
        late=THURSDAY,
    ),
    "opened": Scene(
        ((MON, _sent), (TUE, _opened), (WED, _opened)),
        who=(ADVISOR, ("Opened on Tuesday 29 December.", "فُتح يوم الثلاثاء 29 ديسمبر.")),
        next=(ANSWERS, NOT_YET),
        until_then=CHECKED,
        late=THURSDAY,
    ),
    "worked on": Scene(
        ((MON, _sent), (TUE, _marked), (WED, _marked)),
        who=(
            ADVISOR,
            (
                "Working on it since Tuesday 29 December.",
                "العمل عليه جارٍ منذ يوم الثلاثاء 29 ديسمبر.",
            ),
        ),
        next=(ANSWERS,),
        until_then=TOGETHER,
        late=THURSDAY,
    ),
    "late": Scene(
        ((MON, _sent), (THU, _nothing)),
        who=(ADVISOR, UNOPENED, DEPARTMENT_TOO),
        next=(ANSWERS, NOT_YET),
        until_then=CHECKED,
        late=SINCE_THURSDAY,
    ),
    "at the weekend": Scene(
        ((TUE, _sent), (FRI, _nothing)),
        who=(ADVISOR, UNOPENED),
        next=(ANSWERS, NOT_YET),
        until_then=CHECKED,
        late=SUNDAY,
        last=LAST_THIS_YEAR,
    ),
    # Nobody is late while the question waits for the student.
    "asked": Scene(((MON, _sent), (TUE, _asked), ("2027-01-05", _nothing)), last=LAST_THIS_YEAR),
    "asked again": Scene(((MON, _sent), (TUE, _asked), (WED, _replied), (THU, _asked))),
    "the student answered": Scene(
        ((MON, _sent), (TUE, _asked), (WED, _replied)),
        who=(
            ADVISOR,
            (
                "You answered the question on Wednesday 30 December.",
                "وصل ردك على السؤال يوم الأربعاء 30 ديسمبر.",
            ),
            UNOPENED_SINCE,
        ),
        next=(ANSWERS,),
        until_then=CHECKED,
        late=MONDAY,
    ),
    "passed on": Scene(
        ((MON, _sent), (TUE, _passed_on)),
        who=(
            DEPARTMENT,
            (
                "Your advisor passed it to them on Tuesday 29 December.",
                "أحاله مرشدك إلى القسم يوم الثلاثاء 29 ديسمبر.",
            ),
        ),
        next=(ANSWERS,),
        until_then=THEY_DECIDE,
        late=THURSDAY_THEMSELVES,
    ),
    "passed on before the student answered": Scene(
        ((MON, _sent), (TUE, _asked), ("2027-01-05", _passed_on), ("2027-01-06", _nothing)),
        who=(
            DEPARTMENT,
            (
                "Your advisor passed it to them on Tuesday 5 January.",
                "أحاله مرشدك إلى القسم يوم الثلاثاء 5 يناير.",
            ),
        ),
        next=(ANSWERS,),
        until_then=THEY_DECIDE,
        # Until then it waited for the student, and nobody was late.
        late=NEXT_SUNDAY_THEMSELVES,
        last=LAST_THIS_YEAR,
    ),
    "the department works on what it was passed": Scene(
        ((MON, _sent), (TUE, _passed_on), (WED, _marked_by_the_department)),
        who=(
            DEPARTMENT,
            (
                "Working on it since Wednesday 30 December.",
                "العمل عليه جارٍ منذ يوم الأربعاء 30 ديسمبر.",
            ),
        ),
        next=(ANSWERS,),
        until_then=TOGETHER,
        late=THURSDAY_THEMSELVES,
    ),
    "the department took it up": Scene(
        ((MON, _sent), (TUE, _marked_by_the_department)),
        who=(
            DEPARTMENT,
            (
                "Working on it since Tuesday 29 December.",
                "العمل عليه جارٍ منذ يوم الثلاثاء 29 ديسمبر.",
            ),
        ),
        next=(ANSWERS,),
        until_then=TOGETHER,
        late=THURSDAY_THEMSELVES,
    ),
    "given back": Scene(
        ((MON, _sent), (TUE, _passed_on), (WED, _given_back)),
        who=(
            ADVISOR,
            (
                "The department gave it back to your advisor on Wednesday 30 December.",
                "أعاده القسم إلى مرشدك يوم الأربعاء 30 ديسمبر.",
            ),
            UNOPENED_SINCE,
        ),
        next=(ANSWERS,),
        until_then=CHECKED,
        # Whoever passes it on or back does not make the student wait from the beginning.
        late=THURSDAY,
    ),
    "given back and opened": Scene(
        ((MON, _sent), (MON, _opened), (TUE, _passed_on), (TUE, _given_back), (WED, _opened)),
        who=(
            ADVISOR,
            (
                "The department gave it back to your advisor on Tuesday 29 December.",
                "أعاده القسم إلى مرشدك يوم الثلاثاء 29 ديسمبر.",
            ),
            (
                "Opened since then, on Wednesday 30 December.",
                "وفُتح بعد ذلك يوم الأربعاء 30 ديسمبر.",
            ),
        ),
        next=(ANSWERS,),
        until_then=CHECKED,
        late=THURSDAY,
    ),
    "answered": Scene(
        ((MON, _sent), (TUE, _made)),
        question=(IS_MADE[0] + UNTIL[0], IS_MADE[1] + UNTIL[1]),
    ),
    "nothing was possible": Scene(
        ((MON, _sent), (TUE, _none_made)),
        question=(IS_CLEAR[0] + UNTIL[0], IS_CLEAR[1] + UNTIL[1]),
    ),
    # A day that is gone is not named as the last one.
    "answered long ago": Scene(
        ((MON, _sent), (TUE, _made), ("2027-01-13", _nothing)),
        last=LAST_THIS_YEAR,
        question=IS_MADE,
    ),
    "sent back": Scene(
        ((MON, _sent), (TUE, _made), (WED, _sent_back)),
        who=(
            ADVISOR,
            (
                "You said on Wednesday 30 December that something is not right.",
                "أُعيد للمراجعة بطلب منك يوم الأربعاء 30 ديسمبر.",
            ),
            UNOPENED_SINCE,
        ),
        next=(ANSWERS, EARLIER),
        until_then=AGAIN,
        late=MONDAY,
    ),
    "being corrected": Scene(
        ((MON, _sent), (TUE, _made), (WED, _corrected)),
        who=(
            ADVISOR,
            (
                "The answers were opened again on Wednesday 30 December to correct them.",
                "يجري تصحيح الردود منذ يوم الأربعاء 30 ديسمبر.",
            ),
        ),
        next=(ANSWERS, EARLIER),
        late=MONDAY,
    ),
}


@dataclass(frozen=True)
class Told:
    """One fact on a page: the lines beside its name, and what stands behind its sign."""

    name: str
    lines: list[str]
    about: str


def said(screen: Screen) -> dict[str, Told]:
    """The facts on a page."""
    found: dict[str, Told] = {}
    facts = screen.id("ttrFacts")
    for part in facts.all("div") if facts else []:
        (name,), (words,) = part.all("dt"), part.all("dd")
        behind = [node for node in name.all("span") if "hidden" in node.attrs]
        under = words.all("small")
        main = words.text(lambda node, under=under: node in under).strip()
        found[str(part.attrs["data-fact"])] = Told(
            name.text(lambda node: node.tag != "bdi").strip(),
            [main, *(line.text() for line in under)],
            behind[0].text() if behind else "",
        )
    return found


def last_day(screen: Screen) -> str:
    """The last day to change registration, as the head of the request says it."""
    lines = screen.id("asked").all(class_="rq-last-day")
    return lines[0].text() if lines else ""


def play(place: SimpleNamespace, *steps: tuple[str, Callable[[Any], None]]) -> TimetableRequest:
    for day, step in steps:
        place.clock.set(day, 10 if day != place.clock.at.date().isoformat() else 14)
        step(place)
    place.case.refresh_from_db()
    return place.case


@pytest.mark.parametrize("name", SCENES)
def test_the_facts_as_the_student_reads_them(place, name):
    scene = SCENES[name]
    case = play(place, *scene.steps)
    for n, language in enumerate(LANGUAGES):
        screen = see(url(case), language)
        facts = said(screen)
        late = [scene.late.key] if scene.late else []
        assert list(facts) == (["who", "next", *late] if scene.who else [])
        for key in ("who", "next") if scene.who else ():
            assert facts[key].lines == [pair[n] for pair in getattr(scene, key)], (key, language)
        if scene.who:
            assert (facts["who"].about, facts["next"].about) == ("", scene.until_then[n])
        if scene.late:
            told = facts[scene.late.key]
            assert (told.lines, told.about) == ([scene.late.day[n]], scene.late.about[n])
        # The list beside it says the same day, for whoever sees both.
        assert last_day(screen) == scene.last[n] == screen.said("ttrLastDay")
        assert screen.said("ttrQuestion") == scene.question[n]


def test_a_late_request_says_since_when_and_one_in_time_from_when(place):
    play(place, (MON, _sent))
    names = ("Late from", "يُعد متأخرًا من"), ("Late since", "متأخر منذ")
    for day, pair in zip((MON, THU), names, strict=True):
        place.clock.set(day, 12)
        for n, language in enumerate(LANGUAGES):
            *_others, late = said(see(url(place.case), language)).values()
            assert late.name == pair[n]


def test_every_place_a_request_can_be_in_has_its_scene():
    """`State.OVER` is told in a sentence instead (`copy.explained`)."""
    reached = {
        "sent": State.WAITING,
        "worked on": State.WORKING,
        "asked": State.ASKED,
        "the student answered": State.REPLIED,
        "passed on": State.PASSED_ON,
        "given back": State.GIVEN_BACK,
        "answered": State.ANSWERED,
        "answered long ago": State.SETTLED,
        "sent back": State.SENT_BACK,
        "being corrected": State.CORRECTING,
    }
    assert set(reached) <= set(SCENES)
    assert set(reached.values()) == set(State) - {State.OVER}


# ── who has it ───────────────────────────────────────────────────


def who(case: TimetableRequest, language: str = "en") -> list[str]:
    return said(see(url(case), language))["who"].lines


def test_what_a_head_of_department_opens_was_not_opened_by_the_advisor(place):
    play(place, (MON, _sent), (TUE, lambda p: opens(p.case, p.department)))
    assert who(place.case) == [ADVISOR[0], UNOPENED[0]]
    # And of the department itself nothing of the kind is told: it is not one person.
    play(place, (TUE, _passed_on), (WED, lambda p: opens(p.case, p.department)))
    assert who(place.case) == [
        DEPARTMENT[0],
        "Your advisor passed it to them on Tuesday 29 December.",
    ]


@pytest.mark.parametrize("step", [_opened, _marked])
def test_what_an_earlier_advisor_did_is_not_told_of_the_one_they_have_now(place, step):
    play(place, (MON, _sent), (TUE, step))
    Student.objects.filter(student_id=sp.SID).update(advisor_id=support.OTHER_ADVISOR)
    facts = said(see(url(place.case)))
    # The new one has no name on file, and never signed in.
    assert facts["who"].lines == ["Your academic advisor", UNOPENED[0], DEPARTMENT_TOO[0]]
    # What the earlier one marked may be in the registration already.
    not_yet = [NOT_YET[0]] if step is _opened else []
    assert facts["next"].lines == [ANSWERS[0], *not_yet]
    opens(place.case, place.other)
    assert who(place.case)[:2] == ["Your academic advisor", "Opened on Tuesday 29 December."]


def test_what_an_earlier_advisor_passed_on_was_not_passed_on_by_the_one_they_have_now(place):
    play(place, (MON, _sent), (TUE, _passed_on))
    Student.objects.filter(student_id=sp.SID).update(advisor_id=support.OTHER_ADVISOR)
    assert who(place.case) == [DEPARTMENT[0], "It was passed to them on Tuesday 29 December."]
    assert who(place.case, "ar") == [DEPARTMENT[1], "أُحيل إلى القسم يوم الثلاثاء 29 ديسمبر."]


def test_an_advisor_who_was_replaced_is_named_nowhere(place):
    play(place, (MON, _sent), (TUE, _made))
    assert "Omar" not in see(url(place.case)).html, "it is the student's turn"
    _sent_back(place)
    assert "Omar Sami" in see(url(place.case)).html
    Student.objects.filter(student_id=sp.SID).update(advisor_id=support.OTHER_ADVISOR)
    assert "Omar" not in see(url(place.case)).html


def test_a_name_that_is_none_is_not_shown(place):
    """An empty one, and what the college's lists write where nobody is known."""
    play(place, (MON, _sent))
    assert PLACEHOLDER_ADVISOR_NAMES
    for name in {"", *(one.title() for one in PLACEHOLDER_ADVISOR_NAMES)}:
        AcademicAdvisor.objects.update(full_name=name)
        assert who(place.case)[0] == "Your academic advisor", name
        assert who(place.case, "ar")[0] == "لدى مرشدك الأكاديمي", name


def test_a_student_whose_advisor_has_no_account_reads_of_their_department(place):
    User.objects.filter(pk=place.advisor.pk).update(is_active=False)
    play(place, (MON, _sent))
    facts = said(see(url(place.case)))
    # Nothing was passed on, and nobody has "not opened" it.
    assert facts["who"].lines == [DEPARTMENT[0]]
    assert facts["next"].lines == [ANSWERS[0], NOT_YET[0]]
    assert facts["late_from"].about == THURSDAY_THEMSELVES.about[0]


def test_given_back_to_an_advisor_who_has_no_account_any_more_it_is_the_departments(place):
    play(place, (MON, _sent), (TUE, _passed_on), (WED, _given_back))
    User.objects.filter(pk=place.advisor.pk).update(is_active=False)
    # "The department gave it back to your advisor" would name somebody who will not see it.
    assert who(place.case) == [DEPARTMENT[0]]


def test_a_programme_of_no_department_is_answered_by_the_department(place):
    Programme.objects.all().delete()
    play(place, (MON, _sent), (TUE, _passed_on))
    assert who(place.case)[0] == "The department" and who(place.case, "ar")[0] == "لدى القسم"


def test_a_correction_the_department_begins_is_with_whoever_answers_next(place):
    """It opened answers the advisor gave: the request is the department's from then on."""
    play(place, (MON, _sent), (TUE, _made))
    by_staff(staff_service.change_answers, place.case, place.department)
    stand = where.stand_of(place.case)
    assert stand.state == State.CORRECTING
    assert who(place.case)[0] == (DEPARTMENT if stand.department else ADVISOR)[0]


# ── the department can answer too ────────────────────────────────


def test_of_an_advisor_who_never_signed_in_only_what_helps_is_told(place):
    """That they never did is nobody's business but the college's."""
    User.objects.filter(pk=place.advisor.pk).update(last_login=None)
    play(place, (MON, _sent))
    facts = said(see(url(place.case)))
    assert facts["who"].lines == [ADVISOR[0], UNOPENED[0], DEPARTMENT_TOO[0]]
    # Said once: not again as what happens when it is late.
    assert facts["late_from"].about == THURSDAY_THEMSELVES.about[0]
    assert "signed" not in see(url(place.case)).html.lower()


@pytest.mark.parametrize("day", [MON, THU], ids=["in time", "late"])
def test_where_nobody_is_in_charge_the_department_is_not_promised(place, day):
    place.department.delete()
    play(place, (MON, _sent), (day, _nothing))
    facts = said(see(url(place.case)))
    page = " ".join(" ".join([*fact.lines, fact.about]) for fact in facts.values())
    assert "can answer it too" not in page
    assert ("late_since" in facts) == (day == THU)


# ── the dates ────────────────────────────────────────────────────


def test_a_day_that_is_not_on_file_is_said_only_to_whoever_waits(place):
    registration_day.take_away()
    play(place, (MON, _sent))
    for n, language in enumerate(LANGUAGES):
        screen = see(url(place.case), language)
        # The list says nothing of it, so the request says it at every width.
        assert screen.said("ttrLastDay") == ""
        (line,) = screen.id("asked").all(class_="rq-last-day")
        assert line.text() == UNKNOWN[n] and "data-alone" in line.attrs
    assert list(said(see(url(place.case)))) == ["who", "next", "late_from"]
    _asked(place)
    assert last_day(see(url(place.case))) == ""
    _replied(place)
    assert last_day(see(url(place.case))) == UNKNOWN[0]
    _made(place)
    assert last_day(see(url(place.case))) == ""


def test_once_the_day_is_over_the_page_says_so_and_the_work_goes_on(place):
    play(place, (MON, _sent), (WED, _asked), ("2027-01-14", _nothing))
    assert last_day(see(url(place.case))) == LAST_THIS_YEAR[0], "the day itself is still a day"
    place.clock.set("2027-01-15", 0)
    over = "The last day to change registration was Thursday 14 January."
    assert last_day(see(url(place.case))) == over
    _replied(place)
    screen = see(url(place.case))
    assert last_day(screen) == over and "late_from" in said(screen)
    _none_made(place)
    # Another timetable is not spoken of: it would be refused.
    screen = see(url(place.case))
    assert screen.said("ttrQuestion").startswith(IS_CLEAR[0])
    assert "another timetable" not in screen.id("asked").text()


def test_of_a_term_that_is_no_longer_planned_neither_late_nor_the_last_day_is_told(place):
    play(place, (MON, _sent), (THU, _nothing))
    TimetableRequest.objects.update(academic_year="1447")
    screen = see(url(place.case))
    facts = said(screen)
    assert list(facts) == ["who", "next"]
    assert facts["who"].lines == [ADVISOR[0], UNOPENED[0]]
    assert facts["next"].lines == [ANSWERS[0], NOT_YET[0]]
    assert last_day(screen) == ""


def test_how_many_messages_are_left_is_said_while_one_is_taken(place):
    play(place, (MON, _sent), (THU, _nothing))
    for n in range(requests.MAX_FOLLOW_UPS):
        screen = see(url(place.case))
        left = f"Messages you can still add: {requests.MAX_FOLLOW_UPS - n}"
        assert left in screen.id("ttrMessageForm").text()
        requests.follow_up(student_id=sp.SID, reference=place.case.reference, body=f"Please {n}")
    screen = see(url(place.case))
    assert screen.id("ttrMessageForm") is None and screen.said("ttrMessageWithheld")
