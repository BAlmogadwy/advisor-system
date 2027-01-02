"""The page "Term setup" as it is used (static/js/page-term-setup.js), in English and Arabic.

The page is the one its view renders. What it is answered is what the real addresses answered
to the same questions, asked here one after the other as somebody works with the page: a
question of the page that is not one of them fails tests/frontend/term-setup.test.cjs. No
browser or server is used. Install the locked development dependencies with ``npm ci`` first.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.authz import _rate_buckets
from core.models import (
    Course,
    ElectiveCourse,
    Instructor,
    ProgrammeRequirement,
    Student,
    TermElective,
)
from core.services.academic_settings import save_defaults
from core.services.reporting import clear_aggregate_cache
from tests.access_kit import college, person, programme, role
from tests.one_teacher_support import instructor
from tests.section_limits_support import limits_on_file, save_limit
from tests.teachers_support import SET_URL, name_teachers, teachers_now
from tests.term_setup_support import MEN, TERM, YEAR, build, in_plan, with_plans
from tests.test_section_planning_sizing import _recommend_each, _students

ROOT = Path(__file__).resolve().parents[1]
SUITE = "tests/frontend/term-setup.test.cjs"
EVERYBODY = "/ops/instructors/list/?picker=1"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_state():
    _rate_buckets.clear()
    clear_aggregate_cache()
    yield
    _rate_buckets.clear()
    clear_aggregate_cache()


class _Told:
    """The questions of one person, each with its real answer."""

    def __init__(self, user: User, language: str) -> None:
        self.client = Client(headers={"accept-language": language})
        self.client.force_login(user)
        self.answers: dict[str, dict[str, Any]] = {}

    def page(self) -> str:
        answer = self.client.get(reverse("term_setup_page"))
        assert answer.status_code == 200
        return answer.content.decode("utf-8")

    def ask(self, name: str, url: str, body: dict | None = None, *, status: int = 200) -> Any:
        assert name not in self.answers
        if body is None:
            answer = self.client.get(url)
        else:
            answer = self.client.post(url, json.dumps(body), content_type="application/json")
        assert answer.status_code == status, (name, answer.content.decode("utf-8"))
        said = answer.json()
        self.answers[name] = {"url": url, "body": body, "status": status, "answer": said}
        return said

    def numbers(
        self,
        name: str,
        *,
        side: str = "M",
        program: str = "AI,AI2",
        status: int = 200,
        teachers: Iterable[dict[str, Any]] = (),
        **lists: Any,
    ) -> Any:
        body = {"year": str(YEAR), "semester": str(TERM), "section": side, "program": program}
        url = reverse("term_setup_state")
        unsaved = {"lists": lists, "teachers": list(teachers)}
        return self.ask(name, url, {**body, **unsaved}, status=status)

    def save_list(self, name: str, seen: str, rows: list[dict], **more: Any) -> Any:
        body = {"academic_year": str(YEAR), "term": str(TERM), "programme": "AI", "section": "M"}
        url = reverse("elective_mapping_set")
        return self.ask(name, url, {**body, "seen": seen, "mappings": rows}, **more)

    def save_limits(self, name: str, limits: dict[str, int | None], **more: Any) -> Any:
        """Look first what a save would change, then save it: ``token`` is the look's."""
        status, token = more.pop("status", 200), more.pop("token", None)
        changes = [
            {"course_code": code, "side": "M", "max_capacity": limit, "all_programmes": False}
            for code, limit in limits.items()
        ]
        body = {"programs": ["AI", "AI2"], "changes": changes, "dry_run": token is None}
        if token is not None:
            body["preview_token"] = token
        return self.ask(name, reverse("section_plan_save_limits"), body, status=status)

    def save_names(self, name: str, lists: list[dict[str, Any]], **more: Any) -> Any:
        return self.ask(name, SET_URL, {"section": "M", "lists": lists}, **more)


def _rows(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"placeholder_code": slot, "course_code": code} for slot, code in pairs]


def _story(boss: _Told, other: _Told) -> None:
    """Somebody sets up the men of AI and AI2, and ``other`` changes things meanwhile."""
    found = boss.numbers("the men")
    boss.numbers("the women", side="F")
    boss.numbers("the men of AI", program="AI")
    boss.numbers("the women of AI2", side="F", program="AI2")
    seen = found["programmes"][0]["lists"]["lists"]["M"]["version"]
    first, both = ("AI1", "AI471"), [("AI3", "AI472"), ("AI3", "AI474")]
    boss.numbers("a course in AI3", AI=_rows(first, both[0]))
    chosen = _rows(first, *both)
    boss.numbers("two courses in AI3", AI=chosen)
    boss.numbers("nothing in AI1", AI=[])
    boss.save_list("the list is saved", seen, chosen)
    after = boss.numbers("the men after the list")

    look = boss.save_limits("a look at AI331", {"AI331": 10})
    boss.save_limits("AI331 is saved", {"AI331": 10}, token=look["preview_token"])
    boss.numbers("the men after the limit")
    look = boss.save_limits("a look at no limit for AI331", {"AI331": None})
    boss.save_limits("AI331 has none", {"AI331": None}, token=look["preview_token"])

    # Meanwhile somebody else saves the list, and a limit of the same course.
    now = after["programmes"][0]["lists"]["lists"]["M"]["version"]
    look = boss.save_limits("a second look at AI331", {"AI331": 10})
    other.save_list("another list", now, _rows(("AI1", "AI474")))
    boss.save_list("the list is another one", now, [*chosen, *_rows(("AI1", "AI472"))], status=409)
    address = f"{reverse('elective_mapping_list')}?academic_year={YEAR}&term={TERM}&programme=AI"
    theirs = boss.ask("the list as it is", address)["lists"]["M"]
    with_mine = _rows(*theirs["own"], ("AI1", "AI472"))
    boss.numbers("AI472 in AI1 of the other list", AI=with_mine)
    boss.numbers("AI472 in AI3 of the other list", AI=_rows(*theirs["own"], both[0]))
    boss.save_list("both lists are saved", theirs["version"], with_mine)
    seen_by_other = other.save_limits("a look of somebody else", {"AI331": 12})
    other.save_limits("another limit", {"AI331": 12}, token=seen_by_other["preview_token"])
    boss.save_limits(
        "the limit is another one", {"AI331": 10}, token=look["preview_token"], status=409
    )
    boss.save_limits("a look at the other limit", {"AI331": 10})
    newest = boss.numbers("the men after somebody else")

    # And a course that is being chosen leaves the catalogue.
    ElectiveCourse.objects.get(course_code="AI473").delete()
    own = newest["programmes"][0]["lists"]["lists"]["M"]["own"]
    boss.numbers("AI473 is no elective any more", AI=_rows(*own, ("AI3", "AI473")), status=400)
    boss.ask("the list without AI473", address)
    boss.numbers("the choice without AI473", AI=_rows(*own))

    # At last the limit of one programme is given to the other too.
    boss.numbers("the men at last")
    look = boss.save_limits("a look at one limit for both", {"MATH205": 35})
    boss.save_limits("one limit for both", {"MATH205": 35}, token=look["preview_token"])
    boss.numbers("the men with one limit for both")


def _staff() -> tuple[int, ...]:
    """Who there is to teach. Amal has 8 hours a week and Carim 12, and Dalal teaches no more."""
    people = []
    for name, arabic, of, most in (
        ("Amal", "أمل", "AI, AI2", 8),
        ("Badr", "بدر", "AI2", None),
        ("Carim", "كريم", "CS", 12),
        ("Dalal", "دلال", "AI", None),
        ("Zaki", "", "Languages", None),
    ):
        one = instructor(f"Dr {name}", active=name != "Dalal")
        more = {"full_name_ar": arabic and f"د. {arabic}", "department": of}
        Instructor.objects.filter(pk=one.pk).update(**more, max_weekly_hours=most)
        people.append(one.pk)
    return tuple(people)


def _changed(
    found: dict[str, Any], *codes: str, add: Iterable[int] = (), drop: Iterable[int] = ()
) -> list[dict[str, Any]]:
    """The lists of some courses in the form in which the page saves them: somebody is added to
    each, or taken off those that name them. ``found`` has them as they are on file."""
    lists = []
    for one in found["teachers"]["courses"]:
        if one["course_code"] not in codes:
            continue
        before = {each["id"]: each["max_sections"] for each in one["instructors"]}
        its = {pk: most for pk, most in before.items() if pk not in drop}
        its |= {pk: None for pk in add if pk not in its}
        if its != before:
            named = [{"id": pk, "max_sections": most} for pk, most in its.items()]
            key = {"course": one["course"], "students_of": one["students_of"]}
            lists.append({**key, "instructors": named, "seen": one["version"]})
    return sorted(lists, key=lambda one: one["course"])


def _the_teachers(boss: _Told, other: _Told, staff: tuple[int, ...]) -> None:
    """Then the teachers of these men are named, and ``other`` names somebody meanwhile."""
    amal, badr, carim, dalal, zaki = staff
    name_teachers("AI", "AI331", "M", [amal, dalal], {amal: 3})
    name_teachers("AI", "MATH205", "M", [zaki])
    found = boss.numbers("the men with teachers")
    boss.ask("everybody", EVERYBODY)
    boss.numbers("Badr for AI331", teachers=_changed(found, "AI331", add=[badr]))
    boss.numbers("nobody for AI331", teachers=_changed(found, "AI331", drop=[amal, dalal]))
    everywhere = _changed(found, "AI331", "AI472", "AI474", add=[badr])
    boss.numbers("Badr for all", teachers=everywhere)
    boss.save_names("the names are saved", everywhere)
    after = boss.numbers("the men after the names")

    # Meanwhile somebody else names Carim for the course from which Amal is being taken.
    without_amal = _changed(after, "AI331", drop=[amal])
    boss.numbers("Amal off AI331", teachers=without_amal)
    other.save_names("another name", _changed(after, "AI331", add=[carim]))
    boss.save_names("the names are others", without_amal, status=409)
    theirs = boss.numbers("the men after another name")
    both = _changed(theirs, "AI331", drop=[amal])
    boss.numbers("Amal off the other names", teachers=both)
    boss.save_names("both names are saved", both)
    boss.numbers("the men after both names")
    assert teachers_now("AI", "AI331") == ((dalal, None), (badr, None), (carim, None))


def _other_departments(
    boss: _Told, monkeypatch: pytest.MonkeyPatch, staff: tuple[int, ...]
) -> None:
    """At last men of IS need AI331 too, and those of AI need two courses that IS teaches."""
    _amal, _badr, carim, _dalal, zaki = staff
    in_plan("IS", "AI331", hours=4)
    in_plan("AI", "IS201")
    in_plan("AI", "IS202")
    theirs = _students("IS", 545000001, 20, section="M")
    wants = dict.fromkeys(MEN, ["AI331", "IS201", "IS202", "MATH205"])
    _recommend_each(monkeypatch, wants | dict.fromkeys(theirs, ["AI331"]), builder=True)
    clear_aggregate_cache()
    name_teachers("IS", "IS201", "M", [carim, zaki])
    boss.numbers("the men beside other departments")


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_page_as_it_is_used(
    language: str, settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules/jsdom/package.json").is_file():
        pytest.skip("the page tests need Node.js and the locked npm ci dependencies")
    settings.ACCESS_ROLES_ENABLED = True
    build(monkeypatch)
    with_plans("DS", "DS2", "CS", "CS2")
    save_defaults(YEAR, TERM, YEAR - 1, 2)
    # Two courses of one code, with other limits in each programme, and somebody with no side.
    later = ProgrammeRequirement.objects.filter(program="AI2", course_code="MATH205")
    later.update(course_name="MATH205 FOR LATER")
    # The catalogue has the electives under a name of its own.
    for code in ("AI471", "AI472"):
        Course.objects.create(course_code=code, description="IN THE CATALOGUE")
    save_limit("AI", "MATH205", 45)
    save_limit("AI2", "MATH205", 35, sides="M")
    Student.objects.create(student_id=541000099, program="AI", section="")

    boss = _Told(User.objects.create_superuser("the.boss"), language)
    head = _Told(
        person("head", role("head", programme("AI", "M"), programme("AI2", "M"))), language
    )
    dean = _Told(person("dean", role("vice_dean", college())), language)
    pages = {"college": boss.page(), "department": head.page()}
    other = _Told(User.objects.create_superuser("somebody.else"), language)
    staff = _staff()
    _story(boss, other)
    _the_teachers(boss, other, staff)
    numbers = dean.numbers("for who may only look")
    dean.save_names("who may only look saves", _changed(numbers, "AI331", add=staff), status=403)
    head.ask("everybody, for a head", EVERYBODY)
    assert limits_on_file()[("AI", "AI331", "M")] == 12
    of_men = TermElective.objects.filter(side="M")
    assert {row.elective.course_code for row in of_men} == {"AI474", "AI472"}
    _other_departments(boss, monkeypatch, staff)

    answers = boss.answers | dean.answers | head.answers
    told = {"language": language, "pages": pages, "answers": answers}
    (tmp_path / "told.json").write_text(json.dumps(told, ensure_ascii=False), encoding="utf-8")
    result = subprocess.run(
        [node, "--test", SUITE],
        cwd=ROOT,
        env={**os.environ, "TERM_SETUP_DIR": str(tmp_path)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
