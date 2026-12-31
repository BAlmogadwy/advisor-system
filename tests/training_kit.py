"""A department with training letters, its people and its students, for the tests.

Everything here is invented. The signature is a drawn line on white paper, as a phone sees it.
"""

from __future__ import annotations

import html
import io
import re
from datetime import date, timedelta
from html.parser import HTMLParser
from typing import Any

from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from django.utils.html import strip_tags
from PIL import Image, ImageDraw

from core.models import (
    Course,
    Department,
    DepartmentExtension,
    DepartmentSignature,
    OfficialLetter,
    Prerequisite,
    Programme,
    ProgrammeRequirement,
    ServiceRequest,
    Student,
    StudentCourse,
    allocate_service_reference,
)
from core.services import student_otp
from core.services.access.catalogue import Role
from core.services.access.resolver import resolve
from core.services.access.structure import ensure_structure
from core.services.extensions import files, letters, signatures, switches
from core.services.extensions.people import Actor
from core.services.training import service, setup
from core.services.training.extension import TRAINING
from tests import access_kit

SITE = service.Site("https://letters.example.org", lambda code: f"/check/{code}/")
NAME_AR = "سارة أحمد المثال"


def day(offset: int = 0) -> date:
    return timezone.localdate() + timedelta(days=offset)


def picture(
    width: int = 900, height: int = 420, *, ink: str = "#1b2f7a", shadow: bool = False
) -> bytes:
    """Ink on white paper."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    if shadow:
        for x in range(width):
            tone = 255 - round(110 * x / width)
            draw.line([(x, 0), (x, height)], fill=(tone, tone, tone))
    points = [(width * n // 12, height * (3 if n % 2 else 7) // 10) for n in range(1, 12)]
    draw.line(points, fill=ink, width=9, joint="curve")
    kept = io.BytesIO()
    image.save(kept, format="PNG")
    return kept.getvalue()


def department(code: str = "AIDS") -> Department:
    ensure_structure()
    return Department.objects.get(code=code)


def plans() -> None:
    """The training course of three programmes, with the conditions of the study plan."""
    for program, course, needed in (
        ("AI", "AI490", ["100(HOURS)"]),
        ("DS", "DS490", ["100(HOURS)", "DS331"]),
        ("CS", "CS490", ["111(HOURS)"]),
    ):
        names = {course: "Practical Training", "DS331": "Data Mining 1"}
        for one in [course, *(code for code in needed if code in names)]:
            ProgrammeRequirement.objects.get_or_create(
                program=program,
                course_code=one,
                defaults={"course_name": names[one], "programme_term": 8, "credit_hours": 2},
            )
        for one in needed:
            Prerequisite.objects.get_or_create(
                program=program, course_code=course, prerequisite_course_code=one
            )


def actor(user: User) -> Actor:
    return Actor(user.pk, user.username, resolve(user))


def head(username: str = "head", code: str = "AIDS") -> User:
    return access_kit.person(username, access_kit.role(Role.HEAD, access_kit.department(code)))


def member(username: str = "member", code: str = "AIDS", side: str = "B") -> User:
    return access_kit.person(
        username, access_kit.role(Role.TRAINING_COMMITTEE, access_kit.department(code, side))
    )


def sign(user: User, code: str = "AIDS", **changes: Any) -> Any:
    values: dict[str, Any] = {
        "name": "د. مثال المثال",
        "title": "رئيس القسم",
        "starts_on": day(-1),
        "ends_on": day(300),
        "signature": picture(),
        "stamp": picture(500, 500, ink="#7a1b2f"),
        **changes,
    }
    return signatures.save(actor(user), department(code), **values)


def dates(**changes: str) -> dict[str, str]:
    """A window that is open today, for the summer that is nearest to its last valid day,
    whenever the tests run."""
    until = day(180)
    year = (until - timedelta(days=40)).year - 579
    return {
        "period": f"{year}/3",
        "opens_on": day(-5).isoformat(),
        "closes_on": day(60).isoformat(),
        "valid_until": until.isoformat(),
        **changes,
    }


def next_summer(**changes: str) -> dict[str, str]:
    """The same window, for the summer after that one."""
    year = int(dates()["period"].partition("/")[0]) + 1
    return dates(**{"period": f"{year}/3", "valid_until": day(545).isoformat(), **changes})


def rules(code: str = "AIDS", **changes: str) -> dict[str, str]:
    """The conditions as the page would post them, unchanged."""
    typed: dict[str, str] = {}
    for one in setup.read(department(code)).rules.values():
        typed |= {
            f"{one.programme}-course": one.course,
            f"{one.programme}-hours": str(one.hours),
            f"{one.programme}-needed": ", ".join(one.needed),
            f"{one.programme}-training_hours": str(one.training_hours),
            f"{one.programme}-weeks": str(one.weeks),
            f"{one.programme}-fields": one.fields,
        }
        if one.offered:
            typed[f"{one.programme}-offered"] = "1"
    return {**typed, **changes}


def save(part: str, typed: dict[str, Any], code: str = "AIDS") -> DepartmentExtension:
    where = department(code)
    readers = {
        "dates": lambda _: setup.read_dates(typed),
        "rules": lambda _: setup.read_rules(where, typed),
        "text": lambda _: setup.read_text(typed),
        "work": lambda _: setup.read_work(typed),
    }
    version = switches.row_of(setup.KEY, where).version
    return switches.save_part(setup.KEY, where, part, readers[part], version=version)


def text() -> dict[str, str]:
    return {
        "department_line": "قسم الذكاء الاصطناعي وعلوم البيانات",
        "before": setup.BEFORE,
        "after": setup.AFTER,
    }


def ready(user: User | None = None, code: str = "AIDS", *, on: bool = True, **work: Any) -> User:
    """A department that has done everything, switched on. Gives back its head."""
    plans()
    user = user or head(code=code)
    save("dates", dates(), code)
    save("rules", rules(code), code)
    save("text", text(), code)
    if work:
        save("work", work, code)
    sign(user, code)
    if on:
        where = department(code)
        row = switches.row_of(setup.KEY, where)
        switches.switch(actor(user), TRAINING, where, on=True, version=row.version)
    return user


def student(
    student_id: int = 4400001,
    program: str = "AI",
    section: str = "F",
    *,
    earned: int = 96,
    registered: int = 12,
    name: str = "SARA AHMED EXAMPLE",
    passed: tuple[str, ...] = (),
    studying: tuple[str, ...] = (),
) -> Student:
    found = Student.objects.create(
        student_id=student_id,
        name=name,
        program=program,
        section=section,
        total_earned_credits=earned,
        current_registered_credits=registered,
    )
    for codes, status in ((passed, "passed"), (studying, "studying")):
        for code in codes:
            course, _ = Course.objects.get_or_create(
                course_code=code, defaults={"description": code}
            )
            StudentCourse.objects.create(student=found, course=course, status=status)
    return found


def form(**changes: str) -> dict[str, str]:
    return {"name_ar": NAME_AR, "to": service.ANYBODY, **changes}


def named(organisation: str = "شركة المثال (Example IT Co.)", **changes: str) -> dict[str, str]:
    return form(to=service.NAMED, organisation=organisation, **changes)


def send(student_id: int = 4400001, **typed: str) -> ServiceRequest:
    return service.send(student_id, typed or form(), language="ar", site=SITE)


def row(
    student_id: int, name: str, *, issued: bool = False, programme: str = "AI", side: str = "M"
) -> ServiceRequest:
    """A request as it is kept, for a test that needs one and not the way to it. ``issued``: with
    its letter, whose file is a few bytes."""
    ensure_structure()
    where = Programme.objects.get(code=programme).department
    case = ServiceRequest.objects.create(
        reference=allocate_service_reference(TRAINING.prefix),
        extension=TRAINING.key,
        student_id=student_id,
        department=where,
        programme=programme,
        side=side,
        period="1448/3",
        subject=name,
        asked={"name_ar": name, "to": service.NAMED, "organisation": name},
        facts={"name": name},
        reason=name,
        status="APPROVED" if issued else "WAITING",
        waits_on="" if issued else "COMMITTEE",
    )
    if issued:
        owner, _ = User.objects.get_or_create(username="who-signs")
        kept = [files.keep(kind, files.PDF, b"%PDF-1.7") for kind in ("signature", "letter")]
        OfficialLetter.objects.create(
            number=case.reference,
            check_code=letters.new_code(),
            extension=TRAINING.key,
            request=case,
            student_id=student_id,
            department=where,
            programme=programme,
            side=side,
            addressee=name,
            content={"shown": {"name_ar": name}},
            file=kept[1],
            signature=DepartmentSignature.objects.create(
                department=where,
                owner=owner,
                name="Somebody",
                title="Head",
                starts_on=day(-9),
                ends_on=day(9),
                signature=kept[0],
            ),
            valid_until=day(9),
        )
    return case


def client(user: User, language: str = "en") -> Client:
    """Signed in, reading the site in this language."""
    found = Client(raise_request_exception=False, headers={"accept-language": language})
    found.force_login(user)
    return found


def student_client(student_id: int = 4400001, language: str = "en") -> Client:
    """Signed in as the student, the way the app signs a student in."""
    return client(student_otp.provision_student_user(student_id), language)


def part(answer: Any, where: str) -> str:
    """The markup of the element with this id, with everything inside it."""
    page = re.sub(r"<(script|style)\b.*?</\1>", "", answer.content.decode(), flags=re.S)
    begin = re.search(rf'<(\w+)[^>]*\bid="{re.escape(where)}"[^>]*>', page)
    assert begin, where
    deep = 0
    for one in re.finditer(rf"<(/?){begin[1]}\b[^>]*>", page[begin.start() :]):
        deep += -1 if one[1] else 1
        if not deep:
            return page[begin.start() :][: one.end()]
    raise AssertionError(f"{where} has no end")


def words(answer: Any, where: str = "") -> str:
    """What a page says, without its markup and its scripts; ``where``: only the element with this
    id."""
    page = re.sub(r"<(script|style)\b.*?</\1>", "", answer.content.decode(), flags=re.S)
    return " ".join(html.unescape(strip_tags(part(answer, where) if where else page)).split())


class _Form(HTMLParser):
    """The fields of one form as a browser sends them: nothing for an empty box or a file."""

    def __init__(self, action: str) -> None:
        super().__init__()
        self.action, self.inside, self.found = action, False, False
        self.values: dict[str, str] = {}
        self._area = self._select = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        has = dict(attrs)
        name, value = str(has.get("name") or ""), str(has.get("value") or "")
        if tag == "form":
            self.inside = has.get("action") == self.action
            self.found = self.found or self.inside
        if not self.inside or "disabled" in has:
            return
        if tag == "input" and name and has.get("type") not in ("file", "submit"):
            if has.get("type") not in ("checkbox", "radio") or "checked" in has:
                self.values[name] = value
        elif tag == "textarea":
            self._area, self.values[name] = name, ""
        elif tag == "select":
            self._select = name
        elif tag == "option" and (self._select not in self.values or "selected" in has):
            self.values[self._select] = value

    def handle_data(self, data: str) -> None:
        if self._area:
            self.values[self._area] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self.inside = False
        elif tag == "textarea" and self._area:
            self.values[self._area] = self.values[self._area].replace("\n", "\r\n")
            self._area = ""


def form_on(answer: Any, action: str) -> dict[str, str]:
    """What this page would send to ``action`` if nobody typed anything."""
    form = _Form(action)
    form.feed(answer.content.decode())
    assert form.found, action
    form.values.pop("csrfmiddlewaretoken", None)
    return form.values


def paper(width: int = 794, height: int = 1123) -> bytes:
    """A department's paper: a coloured line on top, one at the foot, and white between them."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, width, height // 9], fill="#1b4f72")
    draw.rectangle([0, height - height // 24, width, height], fill="#1b4f72")
    kept = io.BytesIO()
    image.save(kept, format="PNG")
    return kept.getvalue()
