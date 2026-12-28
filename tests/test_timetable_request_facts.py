"""Who has a student's request, what comes next and until when, as the student reads it.

The three facts at the top of a request's page, for every place a request can be in, reached
through the real services on days that are written down. The sentences are written out here in both
languages: a page that says the wrong person has it, or names a day that is not so, is worse than
one that says nothing. From when on a request is late has its own tests
(`test_timetable_request_wait`), and so has the page around the facts
(`test_timetable_request_student_views`).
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
from django.db import connection
from django.test.utils import CaptureQueriesContext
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
    LIST,
    Node,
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
YOU = ("You", "لديك")
UNOPENED = ("Not opened yet.", "لم يُفتح بعد.")
UNOPENED_SINCE = ("Not opened since then.", "لم يُفتح بعد ذلك.")
CHECKED = (
    "Each change is checked, and made in the university portal where it is possible. The answer"
    " appears here and on your home page.",
    "يُراجَع كل تغيير، ويُجرى الممكن منها في بوابة الجامعة، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
)
NOT_YET = ("Your registration has not changed yet.", "لم يتغيّر تسجيلك بعد.")
TOGETHER = (
    "The answers to all the changes come together, when the work is finished.",
    "تصل الردود على كل التغييرات معًا عند انتهاء العمل.",
)
GOES_ON = (
    "Your advisor goes on with it. The answer appears here and on your home page.",
    "يتابع مرشدك العمل على الطلب، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
)
EARLIER = (
    "Until the new answers are ready, you see the earlier ones.",
    "تبقى الردود السابقة معروضة هنا حتى تصدر الردود الجديدة.",
)
DEPARTMENT_TOO = (
    "The department of Made-up Studies can answer it too.",
    "ويمكن أن يرد عليه قسم الدراسات الافتراضية أيضًا.",
)
LAST = (
    "The last day to change registration is Thursday 2027-01-14.",
    "آخر يوم للحذف والإضافة هو الخميس 2027-01-14.",
)
UNKNOWN = (
    "The last day to change registration is not on this site yet. The university announces it.",
    "لم يُدرج آخر يوم للحذف والإضافة هنا بعد، وتعلنه الجامعة.",
)


def due(english: str, arabic: str, *, department: bool = True) -> tuple[str, str]:
    """Before which day an answer is in time, and who could give one from then on."""
    more = (
        (
            ", and the department of Made-up Studies can answer it too",
            "، ويمكن أن يرد عليه قسم الدراسات الافتراضية أيضًا",
        )
        if department
        else ("", "")
    )
    return (
        f"If there is no answer before {english}, the request is listed as late{more[0]}.",
        f"إذا لم يصدر الرد قبل يوم {arabic} فسيُدرج الطلب ضمن الطلبات المتأخرة{more[1]}.",
    )


#: What came on Monday is late from Thursday, on Tuesday from Sunday, on Wednesday from Monday.
THURSDAY = due("Thursday 2026-12-31", "الخميس 2026-12-31")
THURSDAY_THEMSELVES = due("Thursday 2026-12-31", "الخميس 2026-12-31", department=False)
SUNDAY = due("Sunday 2027-01-03", "الأحد 2027-01-03")
MONDAY = due("Monday 2027-01-04", "الاثنين 2027-01-04")
NEXT_SUNDAY_THEMSELVES = due("Sunday 2027-01-10", "الأحد 2027-01-10", department=False)
UNTIL = (
    "A problem can be reported until Tuesday 2027-01-12.",
    "يمكن الإبلاغ عن أي خطأ حتى يوم الثلاثاء 2027-01-12.",
)


@dataclass(frozen=True)
class Scene:
    #: What was done, each thing on its day. The page is read on the last of these days.
    steps: tuple[tuple[str, Callable[[SimpleNamespace], None]], ...]
    who: tuple[tuple[str, str], ...]
    next: tuple[tuple[str, str], ...]
    dates: tuple[tuple[str, str], ...]


SCENES = {
    "sent": Scene(
        ((MON, _sent),),
        who=(ADVISOR, UNOPENED),
        next=(CHECKED, NOT_YET),
        dates=(THURSDAY, LAST),
    ),
    "opened": Scene(
        ((MON, _sent), (TUE, _opened), (WED, _opened)),
        who=(ADVISOR, ("Opened on Tuesday 2026-12-29.", "فُتح يوم الثلاثاء 2026-12-29.")),
        next=(CHECKED, NOT_YET),
        dates=(THURSDAY, LAST),
    ),
    "worked on": Scene(
        ((MON, _sent), (TUE, _marked), (WED, _marked)),
        who=(
            ADVISOR,
            (
                "Working on it since Tuesday 2026-12-29.",
                "العمل عليه جارٍ منذ يوم الثلاثاء 2026-12-29.",
            ),
        ),
        next=(TOGETHER,),
        dates=(THURSDAY, LAST),
    ),
    "late": Scene(
        ((MON, _sent), (THU, _nothing)),
        who=(ADVISOR, UNOPENED),
        next=(CHECKED, NOT_YET, DEPARTMENT_TOO),
        dates=(
            (
                "It has been listed as late since Thursday 2026-12-31.",
                "الطلب مدرج ضمن الطلبات المتأخرة منذ يوم الخميس 2026-12-31.",
            ),
            ("You can write a message below.", "يمكنك كتابة رسالة أدناه."),
            LAST,
        ),
    ),
    "at the weekend": Scene(
        ((TUE, _sent), (FRI, _nothing)),
        who=(ADVISOR, UNOPENED),
        next=(CHECKED, NOT_YET),
        dates=(SUNDAY, LAST),
    ),
    "asked": Scene(
        ((MON, _sent), (TUE, _asked), ("2027-01-05", _nothing)),
        who=(
            YOU,
            ("A question was asked on Tuesday 2026-12-29.", "وصلك سؤال يوم الثلاثاء 2026-12-29."),
        ),
        next=(
            (
                "Please answer it below. Then your advisor goes on with the work.",
                "يُرجى الرد عليه أدناه، ثم يتابع مرشدك العمل على الطلب.",
            ),
        ),
        dates=(LAST,),
    ),
    "asked again": Scene(
        ((MON, _sent), (TUE, _asked), (WED, _replied), (THU, _asked)),
        who=(
            YOU,
            ("A question was asked on Thursday 2026-12-31.", "وصلك سؤال يوم الخميس 2026-12-31."),
        ),
        next=(
            (
                "Please answer it below. Then your advisor goes on with the work.",
                "يُرجى الرد عليه أدناه، ثم يتابع مرشدك العمل على الطلب.",
            ),
        ),
        dates=(LAST,),
    ),
    "the student answered": Scene(
        ((MON, _sent), (TUE, _asked), (WED, _replied)),
        who=(
            ADVISOR,
            (
                "You answered the question on Wednesday 2026-12-30.",
                "وصل ردك على السؤال يوم الأربعاء 2026-12-30.",
            ),
            UNOPENED_SINCE,
        ),
        next=(GOES_ON,),
        dates=(MONDAY, LAST),
    ),
    "passed on": Scene(
        ((MON, _sent), (TUE, _passed_on)),
        who=(
            DEPARTMENT,
            (
                "Your advisor passed it to them on Tuesday 2026-12-29.",
                "أحاله مرشدك إلى القسم يوم الثلاثاء 2026-12-29.",
            ),
        ),
        next=(
            (
                "The department decides what can be done. The answer appears here and on your home"
                " page.",
                "يقرر القسم ما يمكن إجراؤه، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
            ),
        ),
        dates=(THURSDAY_THEMSELVES, LAST),
    ),
    "passed on before the student answered": Scene(
        ((MON, _sent), (TUE, _asked), ("2027-01-05", _passed_on), ("2027-01-06", _nothing)),
        who=(
            DEPARTMENT,
            (
                "Your advisor passed it to them on Tuesday 2027-01-05.",
                "أحاله مرشدك إلى القسم يوم الثلاثاء 2027-01-05.",
            ),
        ),
        next=(
            (
                "The department decides what can be done. The answer appears here and on your home"
                " page.",
                "يقرر القسم ما يمكن إجراؤه، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
            ),
        ),
        # Until then it waited for the student, and nobody was late.
        dates=(NEXT_SUNDAY_THEMSELVES, LAST),
    ),
    "the department works on what it was passed": Scene(
        ((MON, _sent), (TUE, _passed_on), (WED, _marked_by_the_department)),
        who=(
            DEPARTMENT,
            (
                "Working on it since Wednesday 2026-12-30.",
                "العمل عليه جارٍ منذ يوم الأربعاء 2026-12-30.",
            ),
        ),
        next=(TOGETHER,),
        dates=(THURSDAY_THEMSELVES, LAST),
    ),
    "the department took it up": Scene(
        ((MON, _sent), (TUE, _marked_by_the_department)),
        who=(
            DEPARTMENT,
            (
                "Working on it since Tuesday 2026-12-29.",
                "العمل عليه جارٍ منذ يوم الثلاثاء 2026-12-29.",
            ),
        ),
        next=(TOGETHER,),
        dates=(THURSDAY_THEMSELVES, LAST),
    ),
    "given back": Scene(
        ((MON, _sent), (TUE, _passed_on), (WED, _given_back)),
        who=(
            ADVISOR,
            (
                "The department gave it back to your advisor on Wednesday 2026-12-30.",
                "أعاده القسم إلى مرشدك يوم الأربعاء 2026-12-30.",
            ),
            UNOPENED_SINCE,
        ),
        next=(GOES_ON,),
        # Whoever passes it on or back does not make the student wait from the beginning.
        dates=(THURSDAY, LAST),
    ),
    "given back and opened": Scene(
        ((MON, _sent), (MON, _opened), (TUE, _passed_on), (TUE, _given_back), (WED, _opened)),
        who=(
            ADVISOR,
            (
                "The department gave it back to your advisor on Tuesday 2026-12-29.",
                "أعاده القسم إلى مرشدك يوم الثلاثاء 2026-12-29.",
            ),
            (
                "Opened since then, on Wednesday 2026-12-30.",
                "وفُتح بعد ذلك يوم الأربعاء 2026-12-30.",
            ),
        ),
        next=(GOES_ON,),
        dates=(THURSDAY, LAST),
    ),
    "answered": Scene(
        ((MON, _sent), (TUE, _made)),
        who=(YOU, ("The answer came on Tuesday 2026-12-29.", "وصل الرد يوم الثلاثاء 2026-12-29.")),
        next=(
            (
                "Please check your timetable in the university portal, then say below whether it is"
                " right.",
                "يُرجى التحقق من جدولك في بوابة الجامعة، ثم تأكيد النتيجة أدناه.",
            ),
        ),
        dates=(UNTIL, LAST),
    ),
    "nothing was possible": Scene(
        ((MON, _sent), (TUE, _none_made)),
        who=(YOU, ("The answer came on Tuesday 2026-12-29.", "وصل الرد يوم الثلاثاء 2026-12-29.")),
        next=(
            ("The reason is beside each change.", "السبب موضح بجانب كل تغيير."),
            (
                "If something is not right, you can say so below.",
                "وإذا وُجد خطأ فيمكن الإبلاغ عنه أدناه.",
            ),
            ("You can send another timetable.", "ويمكن إرسال جدول آخر."),
        ),
        dates=(UNTIL, LAST),
    ),
    "answered long ago": Scene(
        ((MON, _sent), (TUE, _made), ("2027-01-13", _nothing)),
        who=(
            ("Nobody", "انتهى العمل عليه"),
            ("It was answered on Tuesday 2026-12-29.", "وصل الرد يوم الثلاثاء 2026-12-29."),
        ),
        next=(
            (
                "If your timetable in the university portal is right, please say so below.",
                "إذا كان جدولك في بوابة الجامعة صحيحًا فيُرجى تأكيد ذلك أدناه.",
            ),
        ),
        dates=(LAST,),
    ),
    "sent back": Scene(
        ((MON, _sent), (TUE, _made), (WED, _sent_back)),
        who=(
            ADVISOR,
            (
                "You said on Wednesday 2026-12-30 that something is not right.",
                "أُعيد للمراجعة بطلب منك يوم الأربعاء 2026-12-30.",
            ),
            UNOPENED_SINCE,
        ),
        next=(
            (
                "Your advisor looks at it again. The answer appears here and on your home page.",
                "يراجعه مرشدك من جديد، ثم يظهر الرد هنا وفي صفحتك الرئيسية.",
            ),
            EARLIER,
        ),
        dates=(MONDAY, LAST),
    ),
    "being corrected": Scene(
        ((MON, _sent), (TUE, _made), (WED, _corrected)),
        who=(
            ADVISOR,
            (
                "The answers were opened again on Wednesday 2026-12-30 to correct them.",
                "يجري تصحيح الردود منذ يوم الأربعاء 2026-12-30.",
            ),
        ),
        next=(EARLIER,),
        dates=(MONDAY, LAST),
    ),
}


def said(screen: Screen) -> dict[str, list[str]]:
    """The facts on a page, each as the lines it is read in."""
    found = {}
    for part in screen.id("ttrFacts").all("div"):
        (words,) = part.all("dd")
        lines = [line.text() for line in words.children if isinstance(line, Node)]
        found[str(part.attrs["data-fact"])] = lines
    return found


def play(place: SimpleNamespace, *steps: tuple[str, Callable[[Any], None]]) -> TimetableRequest:
    for day, step in steps:
        place.clock.set(day, 10 if day != place.clock.at.date().isoformat() else 14)
        step(place)
    place.case.refresh_from_db()
    return place.case


@pytest.mark.parametrize("name", SCENES)
def test_the_three_facts_as_the_student_reads_them(place, name):
    scene = SCENES[name]
    case = play(place, *scene.steps)
    for n, language in enumerate(LANGUAGES):
        facts = said(see(url(case), language))
        for key in ("who", "next", "dates"):
            assert facts[key] == [pair[n] for pair in getattr(scene, key)], (key, language)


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
    return said(see(url(case), language))["who"]


def test_what_a_head_of_department_opens_was_not_opened_by_the_advisor(place):
    play(place, (MON, _sent), (TUE, lambda p: opens(p.case, p.department)))
    assert who(place.case) == [ADVISOR[0], UNOPENED[0]]
    # And of the department itself nothing of the kind is told: it is not one person.
    play(place, (TUE, _passed_on), (WED, lambda p: opens(p.case, p.department)))
    assert who(place.case) == [
        DEPARTMENT[0],
        "Your advisor passed it to them on Tuesday 2026-12-29.",
    ]


@pytest.mark.parametrize("step", [_opened, _marked])
def test_what_an_earlier_advisor_did_is_not_told_of_the_one_they_have_now(place, step):
    play(place, (MON, _sent), (TUE, step))
    Student.objects.filter(student_id=sp.SID).update(advisor_id=support.OTHER_ADVISOR)
    facts = said(see(url(place.case)))
    # The new one has no name on file.
    assert facts["who"] == ["Your academic advisor", UNOPENED[0]]
    # What the earlier one marked may be in the registration already.
    not_yet = [NOT_YET[0]] if step is _opened else []
    assert facts["next"] == [CHECKED[0], *not_yet, DEPARTMENT_TOO[0]]
    opens(place.case, place.other)
    assert who(place.case) == ["Your academic advisor", "Opened on Tuesday 2026-12-29."]


def test_what_an_earlier_advisor_passed_on_was_not_passed_on_by_the_one_they_have_now(place):
    play(place, (MON, _sent), (TUE, _passed_on))
    Student.objects.filter(student_id=sp.SID).update(advisor_id=support.OTHER_ADVISOR)
    assert who(place.case) == [DEPARTMENT[0], "It was passed to them on Tuesday 2026-12-29."]
    assert who(place.case, "ar") == [DEPARTMENT[1], "أُحيل إلى القسم يوم الثلاثاء 2026-12-29."]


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
    assert facts["who"] == [DEPARTMENT[0]]
    assert facts["next"] == [CHECKED[0], NOT_YET[0]]
    assert facts["dates"] == [THURSDAY_THEMSELVES[0], LAST[0]]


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
    assert facts["who"] == [ADVISOR[0], UNOPENED[0]]
    assert facts["next"] == [CHECKED[0], NOT_YET[0], DEPARTMENT_TOO[0]]
    # Said once: not again as what happens when it is late.
    assert facts["dates"] == [THURSDAY_THEMSELVES[0], LAST[0]]
    assert "signed" not in see(url(place.case)).html.lower()


@pytest.mark.parametrize("day", [MON, THU], ids=["in time", "late"])
def test_where_nobody_is_in_charge_the_department_is_not_promised(place, day):
    place.department.delete()
    play(place, (MON, _sent), (day, _nothing))
    page = " ".join(" ".join(lines) for lines in said(see(url(place.case))).values())
    assert "can answer it too" not in page
    assert ("listed as late since" in page) == (day == THU)


# ── the dates ────────────────────────────────────────────────────


def dates(case: TimetableRequest) -> list[str]:
    return said(see(url(case))).get("dates", [])


def test_a_day_that_is_not_on_file_is_said_only_to_whoever_waits(place):
    registration_day.take_away()
    play(place, (MON, _sent))
    assert dates(place.case) == [THURSDAY[0], UNKNOWN[0]]
    _asked(place)
    assert dates(place.case) == ["The work waits for your answer."]
    _replied(place)
    _made(place)
    assert dates(place.case) == ["A problem can be reported until Monday 2027-01-11."]


def test_once_the_day_is_over_the_page_says_so_and_the_work_goes_on(place):
    play(place, (MON, _sent), (WED, _asked), ("2027-01-14", _nothing))
    assert dates(place.case) == [LAST[0]], "the day itself is still a day"
    place.clock.set("2027-01-15", 0)
    over = "The last day to change registration was Thursday 2027-01-14."
    assert dates(place.case) == [over]
    _replied(place)
    assert dates(place.case)[-1] == over
    _none_made(place)
    # Another timetable is not spoken of: it would be refused.
    assert "You can send another timetable." not in said(see(url(place.case)))["next"]


def test_of_a_term_that_is_no_longer_planned_neither_late_nor_the_last_day_is_told(place):
    play(place, (MON, _sent), (THU, _nothing))
    TimetableRequest.objects.update(academic_year="1447")
    facts = said(see(url(place.case)))
    assert facts["who"] == [ADVISOR[0], UNOPENED[0]]
    assert facts["next"] == [CHECKED[0], NOT_YET[0]] and "dates" not in facts


def test_a_message_is_offered_only_while_one_is_taken(place):
    play(place, (MON, _sent), (THU, _nothing))
    offer = "You can write a message below."
    assert offer in dates(place.case)
    for n in range(requests.MAX_FOLLOW_UPS):
        requests.follow_up(student_id=sp.SID, reference=place.case.reference, body=f"Please {n}")
    assert offer not in dates(place.case) and dates(place.case)[0].startswith("It has been listed")


# ── what it costs ────────────────────────────────────────────────


def test_it_costs_the_same_for_one_request_and_for_several(place):
    play(place, (MON, _sent))
    client = sp.student_client()

    def asked() -> int:
        see(LIST, client=client)
        with CaptureQueriesContext(connection) as queries:
            assert see(LIST, client=client).status == 200
        return len(queries)

    one = asked()
    for year in ("1440", "1441", "1442", "1443"):
        TimetableRequest.objects.filter(academic_year=sp.YEAR).update(academic_year=year)
        place.case = support.sent_request("SP211")
        opens(place.case, place.advisor)
        if year > "1441":
            _marked(place)
    assert len(see(LIST, client=client).id("ttrRequests").all("li")) == 5
    assert asked() == one
