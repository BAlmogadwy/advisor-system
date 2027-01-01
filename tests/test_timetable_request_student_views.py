"""What a student opens and posts about a timetable they send, through the real addresses.

Sending from the planner (its JSON), the page of one request in every state it can be in, the
withdrawal's question, the banner on the home page and the count in the sidebar. The rules
underneath have their own tests (test_timetable_request_send, _student and _staff); here is what
the pages make of them: only what would be taken is offered or spoken of, a refusal is said where it
belongs and loses nothing the student typed, a button pressed twice ends well, whoever answers is
named as who it is, both languages are whole, and what staff write among themselves is on no student
address at all.

Every state is reached through the real services, over the made-up plan of student_planner_support.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta
from html.parser import HTMLParser
from types import SimpleNamespace
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import get_resolver, resolve, reverse
from django.utils import timezone

from core import student_auth_views
from core.models import (
    Course,
    PlannerDraft,
    ProgrammeRequirement,
    Student,
    StudentTermSection,
    TermSection,
    TimetableFeedback,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestMessage,
    UserScope,
)
from core.services import course_sections, rate_limit, student_asks
from core.services import timetable_request as requests
from core.services import timetable_request_copy as copy
from core.services import timetable_request_page as drawing
from core.services import timetable_request_staff as staff_service
from core.services import timetable_request_staff_copy as scopy
from core.services import timetable_request_where as where
from core.services.rbac import ROLE_ADVISOR, ROLE_GENERAL_ADVISOR
from core.services.readable_names import course_name
from tests import student_planner_support as sp
from tests import timetable_request_support as support

pytestmark = pytest.mark.django_db

LANGUAGES = ("en", "ar")
ACTIONS = ("reply", "follow_up", "withdraw", "confirm", "reopen")
#: Each action's address.
ROUTE = {
    "reply": "student_timetable_request_reply",
    "follow_up": "student_timetable_request_message",
    "withdraw": "student_timetable_request_withdraw",
    "confirm": "student_timetable_request_confirm",
    "reopen": "student_timetable_request_problem",
}
#: What the student says of the answers: their forms name the version of the page.
OF_THE_ANSWERS = ("confirm", "reopen")
#: The text field of each action that has one.
FIELD = {"reply": "ttrReply", "follow_up": "ttrMessage", "reopen": "ttrProblem"}
#: Everything a student asked for (`test_my_requests`), and the list of these alone there used to be.
LIST, OLD_LIST = "/student/requests/", "/student/timetable-requests/"
NOBODYS = "TTR-2026-99999"


@pytest.fixture(autouse=True)
def _switches(settings, monkeypatch):
    support.switch_on(settings)
    support.moving_clock(monkeypatch)
    # The hourly limit has its own tests; here one student does more than that.
    monkeypatch.setitem(rate_limit.LIMITS, rate_limit.TIMETABLE_REQUEST_REPLY, (100, 3600))


# ── reading a page ───────────────────────────────────────────────

_VOID = {"area", "br", "col", "hr", "img", "input", "link", "meta", "source", "wbr"}


class Node:
    def __init__(self, tag: str, attrs: Mapping[str, str | None], parent: Node | None) -> None:
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.children: list[Node | str] = []

    def walk(self) -> Iterator[Node]:
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def all(self, tag: str = "", **attrs: str) -> list[Node]:
        """The elements inside with this tag and these attributes (``class_`` is one of them)."""
        found = []
        for node in self.walk():
            classes = (node.attrs.get("class") or "").split()
            if (not tag or node.tag == tag) and all(
                value in classes if name == "class_" else node.attrs.get(name) == value
                for name, value in attrs.items()
            ):
                found.append(node)
        return found

    def text(self, skip: Callable[[Node], bool] = lambda node: False) -> str:
        """What is read, a line break as a newline and other white space as one space."""
        parts = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(re.sub(r"[ \t\r\n]+", " ", child))
            elif child.tag == "br":
                parts.append("\n")
            elif child.tag not in {"script", "style"} and not skip(child):
                parts.append(child.text(skip))
        return "".join(parts)


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = self.at = Node("", {}, None)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, dict(attrs), self.at)
        self.at.children.append(node)
        if tag not in _VOID:
            self.at = node

    def handle_endtag(self, tag: str) -> None:
        node: Node | None = self.at
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.at = node.parent

    def handle_data(self, data: str) -> None:
        self.at.children.append(data)


class Screen:
    """One answer of the server, as a person reads it."""

    def __init__(self, response: Any) -> None:
        self.response, self.status = response, response.status_code
        self.html = response.content.decode()
        reader = _Reader()
        reader.feed(self.html)
        self.root = reader.root

    def id(self, name: str) -> Node | None:
        found = self.root.all(id=name)
        assert len(found) < 2, f"two elements are called {name}"
        return found[0] if found else None

    def said(self, name: str) -> str:
        """The words of the element called ``name``, '' when it is not there."""
        node = self.id(name)
        return node.text().strip() if node else ""

    @property
    def content(self) -> list[Node]:
        """The page without its frame: its bar and what is below it. Of the page of one request
        its name and what stands beside the list (`test_my_requests` reads the list)."""
        opened = self.opened
        bar = self.root.all("h1") if opened else self.root.all(class_="page-header")
        body = opened or self.id("stpRoot") or self.id("main-content")
        assert bar and body is not None
        return [*bar, body]

    @property
    def opened(self) -> Node | None:
        """What stands beside the list of everything the student asked for, if something does."""
        beside = self.id("asked")
        return None if beside is None or "hidden" in beside.attrs else beside

    @property
    def heading(self) -> str:
        """Where the request stands, in the words its page opens with."""
        return self.said("ttrTitle")

    @property
    def case_status(self) -> str:
        """The same as the service's code."""
        (head,) = self.opened.all("header") if self.opened else []
        return str(head.attrs["data-status"])

    @property
    def changes(self) -> dict[str, Node]:
        """The rows of what was asked for, by their course."""
        rows = self.opened.all("li") if self.opened else []
        return {str(row.attrs["data-change"]): row for row in rows if "data-change" in row.attrs}

    @property
    def answers(self) -> dict[str, str]:
        """What came of each change, as its row says it: "wait", "done" or "no"."""
        return {code: str(row.attrs["data-answer"]) for code, row in self.changes.items()}

    @property
    def language(self) -> str:
        return str(self.root.all("html")[0].attrs["lang"])

    @property
    def badge(self) -> str:
        """The number beside the link to the student's requests in the sidebar."""
        links = self.root.all("a", href=LIST, class_="nav-link")
        badges = [badge for link in links for badge in link.all(class_="nav-badge")]
        return badges[0].text() if badges else ""

    def fact(self, key: str) -> str:
        """What the page says of one of its facts, without the lines under it; '' where it does
        not tell it."""
        facts = self.id("ttrFacts")
        found = facts.all("div", **{"data-fact": key}) if facts else []
        return found[0].all("dd")[0].text(lambda node: node.tag == "small").strip() if found else ""


def plain(sentence: object) -> str:
    """A sentence of the copy deck as it is read on a page."""
    reader = _Reader()
    reader.feed(str(sentence))
    return reader.root.text()


def in_language(language: str) -> dict[str, dict[str, str]]:
    return {"headers": {"accept-language": language}}


def action_of(form: Node) -> str:
    """What the form posts to does, by the service's name."""
    route = resolve(str(form.attrs["action"])).url_name
    return next((action for action, name in ROUTE.items() if name == route), "")


def url(case: TimetableRequest | str, action: str = "") -> str:
    reference = case if isinstance(case, str) else case.reference
    return reverse(ROUTE.get(action, "student_timetable_request"), args=[reference])


def see(address: str, language: str = "en", *, client: Client | None = None) -> Screen:
    return Screen((client or sp.student_client()).get(address, **in_language(language)))


def press(
    case: TimetableRequest | str,
    action: str,
    body: str | None = None,
    language: str = "en",
    *,
    client: Client | None = None,
    version: object = None,
) -> Screen:
    """The student presses the button of ``action``, with ``body`` typed beside it, on the page as
    it is now or as it was at ``version``."""
    data = {} if body is None else {"body": body}
    if action in OF_THE_ANSWERS and isinstance(case, TimetableRequest):
        now = TimetableRequest.objects.values_list("version", flat=True).get(pk=case.pk)
        data["version"] = str(version or now)
    client = client or sp.student_client()
    return Screen(client.post(url(case, action), data, **in_language(language)))


def offered(screen: Screen, case: TimetableRequest) -> set[str]:
    """The actions the page has a form for, or, for the withdrawal, a link to its question."""
    root = screen.opened
    assert root is not None
    forms = {form.attrs["action"] for form in root.all("form", method="post")}
    links = {link.attrs["href"] for link in root.all("a")}
    return {action for action in ACTIONS if url(case, action) in forms | links}


def stored() -> list[Any]:
    """Everything the feature has written, to see that nothing was."""
    return [
        list(model.objects.order_by("pk").values())
        for model in (TimetableRequest, TimetableRequestChange, TimetableRequestMessage)
    ]


# ── the student, and every state of a request ────────────────────


def begin(kind: str = "registered") -> SimpleNamespace:
    """The world with a student who holds this kind of timetable, and the staff."""
    if kind == "both":
        world = sp.build_world(held=sp.HELD[:2])
        sp.hold(world.sections["SP203", "M1"], source=sp.FORECAST)
    else:
        sources = {"registered": sp.REGISTERED, "expected": sp.FORECAST, "nothing": None}
        world = sp.build_world(source=sources[kind])
    people = support.make_people()
    people.world = world
    return people


def sent(kind: str = "registered", note: str = "") -> TimetableRequest:
    """What a student with this kind of timetable sends."""
    if kind == "registered":
        # One of each kind: a course more, another section, a course less.
        return support.sent_request("SP212", note=note, any_section=["SP202"], drop=["SP203"])
    return support.sent_request("SP211", note=note)


def by_staff(action: Callable[..., Any], case: TimetableRequest, user: User, **more: Any) -> None:
    case.refresh_from_db()
    if action is not staff_service.change_answers:
        more.setdefault("marks", {})
    action(support.staff(user), case.reference, version=case.version, **more)
    case.refresh_from_db()


def mark(case: TimetableRequest, user: User, answer: str, *, only: int | None = None) -> None:
    codes = [change.course_code for change in case.changes.all()][:only]
    marks = support.marks(case, **dict.fromkeys(codes, answer))
    by_staff(staff_service.save, case, user, marks=marks)


def _reviewed(case, people):
    mark(case, people.advisor, "DONE", only=1)


def _asked(case, people):
    by_staff(staff_service.ask, case, people.advisor, message="Which one?")


def _asked_after_a_change(case, people):
    _reviewed(case, people)
    _asked(case, people)


def _forwarded(case, people):
    by_staff(staff_service.forward, case, people.advisor, note="Between us")


def _all_made(case, people):
    mark(case, people.advisor, "DONE")
    by_staff(staff_service.finish, case, people.advisor)


def _none_made(case, people):
    mark(case, people.advisor, "NOT_POSSIBLE:FULL")
    by_staff(staff_service.finish, case, people.advisor)


def _out_of_time(case, people):
    _all_made(case, people)
    long_ago = timezone.now() - timedelta(days=14, seconds=1)
    TimetableRequest.objects.filter(pk=case.pk).update(finished_at=long_ago)


def _said_wrong(case, body):
    requests.reopen(student_id=sp.SID, reference=case.reference, version=case.version, body=body)


def _sent_back(case, people):
    _all_made(case, people)
    _said_wrong(case, "Not there")


def _being_corrected(case, people):
    _all_made(case, people)
    by_staff(staff_service.change_answers, case, people.advisor)
    mark(case, people.advisor, "NOT_POSSIBLE:LATER")


def _five_messages(case, people):
    for n in range(requests.MAX_FOLLOW_UPS):
        requests.follow_up(student_id=sp.SID, reference=case.reference, body=f"And this {n}")


def _confirmed(case, people):
    _none_made(case, people)
    requests.confirm(student_id=sp.SID, reference=case.reference, version=case.version)


def _replaced(case, people):
    _all_made(case, people)
    support.sent_request("SP211")


def _withdrawn(case, people):
    requests.withdraw(student_id=sp.SID, reference=case.reference)


@dataclass(frozen=True)
class State:
    """How a request gets there, and what its page then has."""

    reach: Callable[[TimetableRequest, SimpleNamespace], None]
    offers: frozenset[str]
    #: The words of the filled buttons, by their keys. Of two one is the button of a form that the
    #: script keeps behind another press (data-at="foot"), so a person sees one at a time.
    filled: tuple[str, ...]
    #: What came of each change: "wait" too where no answer is shown.
    answers: str = "wait"


def _state(reach, offers, filled="", answers="wait") -> State:
    return State(reach, frozenset(offers.split()), tuple(filled.split()), answers)


STATES = {
    "sent": _state(lambda case, people: None, "follow_up withdraw", "message_send"),
    "reviewed": _state(_reviewed, "follow_up", "message_send"),
    "asked": _state(_asked, "reply withdraw", "reply_send"),
    "asked after a change": _state(_asked_after_a_change, "reply", "reply_send"),
    "forwarded": _state(_forwarded, "follow_up", "message_send"),
    "five messages": _state(_five_messages, "withdraw"),
    "all made": _state(_all_made, "confirm reopen", "check_send check_yes", "done"),
    "none made": _state(_none_made, "confirm reopen", "build_another check_send", "no"),
    "out of time": _state(_out_of_time, "confirm", "check_yes", "done"),
    "sent back": _state(_sent_back, "follow_up", "message_send", "done"),
    "being corrected": _state(_being_corrected, "follow_up", "message_send", "done"),
    "confirmed": _state(_confirmed, "", "build_another", "no"),
    "replaced": _state(_replaced, "", "", "done"),
    "withdrawn": _state(_withdrawn, "", "build_another"),
}
#: Where staff have the request: who has it, what comes next and when it is late are told.
WITH_STAFF = ("sent", "reviewed", "forwarded", "five messages", "sent back", "being corrected")
#: Done already, so a second press is answered as the first was, though no page offers it.
AGAIN = {("withdrawn", "withdraw"), ("confirmed", "confirm")}
KINDS = ("registered", "expected", "nothing", "both")
ONE_OF_EACH_STATUS = (
    "sent",
    "reviewed",
    "asked",
    "forwarded",
    "all made",
    "confirmed",
    "withdrawn",
)


def request_in(state: str, kind: str = "registered") -> tuple[TimetableRequest, SimpleNamespace]:
    people = begin(kind)
    case = sent(kind)
    STATES[state].reach(case, people)
    case.refresh_from_db()
    return case, people


# ── the page of a request, in every state ────────────────────────


@pytest.mark.parametrize(
    ("state", "kind"),
    [
        *((state, "registered") for state in STATES),
        # Each status once more for each other kind of timetable a student can hold.
        *((state, kind) for kind in KINDS[1:] for state in ONE_OF_EACH_STATUS),
    ],
)
def test_a_page_offers_exactly_what_would_be_taken(state, kind):
    case, _people = request_in(state, kind)
    expected = STATES[state]
    for language in LANGUAGES:
        screen = see(url(case), language)
        words = copy.strings(language)
        root = screen.opened
        assert (screen.status, screen.case_status) == (200, case.status)
        assert offered(screen, case) == expected.offers
        filled = [node.text().strip() for node in root.all(class_="btn-primary")]
        assert filled == [words[key] for key in expected.filled]
        # Every form can be posted without a script: it has its token and a button of its own, which
        # may stand outside of it.
        buttons = root.all("button", type="submit")
        for form in root.all("form"):
            assert form.all("input", name="csrfmiddlewaretoken")
            name = form.attrs.get("id")
            assert form.all("button", type="submit") or [
                one for one in buttons if name and one.attrs.get("form") == name
            ]

        changes = list(case.changes.all())
        stand = where.stand_of(case)
        assert stand.department == (state == "forwarded")
        assert screen.heading == copy.headline(case, changes, language, stand=stand)
        explained = copy.explained(case, language, can_send=True)
        assert explained == screen.said("ttrExplained")
        # What is over is explained in a sentence; the facts are told of one that staff have, and
        # the student is asked about one that is answered.
        assert bool(explained) == (state in {"confirmed", "replaced", "withdrawn"})
        told = [node.attrs["data-fact"] for node in root.all("div") if "data-fact" in node.attrs]
        assert told == (["who", "next", "late_from"] if state in WITH_STAFF else [])
        assert bool(screen.said("ttrQuestion")) == ("confirm" in expected.offers)

        assert screen.answers == {change.course_code: expected.answers for change in changes}
        # Each row says what came of it, in the words the staff read before they finish.
        said = {row["code"]: row["said"] for row in drawing.told_rows(changes, language)}
        for code, row in screen.changes.items():
            read = [node.text() for node in row.all(class_="pill-status")]
            assert read == ([] if expected.answers == "wait" else [said[code]])

    for action in ACTIONS:
        assert (requests.student_refusal(case, action) is None) == (action in expected.offers)
        with transaction.atomic():
            status = press(case, action, "Words").status
            transaction.set_rollback(True)
        taken = action in expected.offers or (state, action) in AGAIN
        assert status == (302 if taken else 409), action


def _is_isolated(node: Node) -> bool:
    return node.tag == "bdi" and node.attrs.get("dir") == "ltr"


def _is_a_name(node: Node) -> bool:
    """The name of a course, which may have an English one alone, and the letter of a student."""
    return (node.attrs.get("class") or "") in {"rq-name", "avatar"}


def _is_a_day(node: Node) -> bool:
    """A day or a moment, whose figures stand between Arabic words or after them."""
    return node.tag == "time" and not re.search(r"[A-Za-z]", node.text())


def _spoken(node: Node) -> str:
    """The words only a screen reader has."""
    return " ".join(
        str(inner.attrs.get(name) or "")
        for inner in node.walk()
        for name in ("aria-label", "title", "placeholder", "alt")
    )


@pytest.mark.parametrize(
    ("state", "kind"), [*((state, "registered") for state in STATES), ("sent", "both")]
)
def test_a_page_is_whole_in_its_language_and_isolates_codes_and_times(state, kind):
    case, _people = request_in(state, kind)
    addresses = [url(case), url(case, "withdraw"), url(NOBODYS)]
    for address in addresses:
        english, arabic = see(address, "en"), see(address, "ar")
        assert (english.language, arabic.language) == ("en", "ar")
        for part in english.content:
            assert not re.search(r"[\u0600-\u06ff]", part.text(_is_a_name) + _spoken(part))
        for part in arabic.content:
            # Whatever Latin letter or time of day is left stands in the middle of Arabic.
            left = _spoken(part) + part.text(
                lambda node: _is_isolated(node) or _is_a_name(node) or _is_a_day(node)
            )
            for typed in ("Which one?", "And this", "Not there"):
                left = left.replace(typed, "")
            assert not re.search(r"[A-Za-z]|\d:\d|\d-\d", left), left


@pytest.mark.parametrize(
    ("state", "field"), [("sent", "ttrMessage"), ("asked", "ttrReply"), ("all made", "ttrProblem")]
)
def test_the_numbers_of_a_hint_are_isolated_on_an_arabic_page(state, field):
    case, _people = request_in(state)
    screen = see(url(case), "ar")
    described = [screen.id(name) for name in screen.id(field).attrs["aria-describedby"].split()]
    assert str(requests.STUDENT_TEXT_MAX_CHARS) in " ".join(hint.text() for hint in described)
    for hint in described:
        assert not re.search(r"\d", hint.text(_is_isolated)), hint.text()


#: What a row says that is not the request's own: the seats and the other sections, as of today.
TODAYS = ("rq-seats", "rq-others")


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("kind", KINDS)
def test_what_was_asked_is_drawn_from_the_request_and_not_from_todays_sections(kind, language):
    begin(kind)
    case = sent(kind)
    first = see(url(case), language)
    # The next import takes every section and registration away.
    StudentTermSection.objects.all().delete()
    TermSection.objects.all().delete()
    screen = see(url(case), language)

    def without_today(page: Screen) -> list[str]:
        """What was asked for, without what is known of a section today."""
        return [
            " ".join(row.text(lambda node: node.attrs.get("class") in TODAYS).split())
            for row in page.changes.values()
        ]

    assert without_today(screen) == without_today(first)
    wanted = [change for change in case.changes.all() if change.kind != "DROP"]
    gone = plain(course_sections.text("gone", language))
    today = screen.id("ttrAsked").all(class_="rq-seats")
    assert [node.text() for node in today] == [gone] * len(wanted)

    words = copy.strings(language)
    expected = {c["code"] for c in case.held["courses"] if not c["registered"]}
    changes = list(case.changes.all())
    assert list(screen.changes) == [change.course_code for change in changes]
    for row, change in zip(screen.changes.values(), changes, strict=True):
        read = row.text()
        name = change.course_name_ar if language == "ar" else change.course_name
        assert name and course_name(name) in read
        assert change.course_code in read
        assert copy.kind_label(change.kind, language) in read
        assert change.to_section in read and change.from_section in read
        # A course that is only expected says so; it is never called registered.
        assert (words["as_expected"] in read) == (change.course_code in expected)
        if change.kind == "CHANGE":
            hidden = " ".join(node.text() for node in row.all(class_="visually-hidden"))
            assert plain(
                copy.text("from_to", language, old=change.from_section, new=change.to_section)
            ) in (hidden)
    changed = {change.course_code for change in changes}
    stays = screen.said("ttrStays")
    for course in case.asked["courses"]:
        assert (course["code"] in stays) == (course["code"] not in changed)
    drawn = json.loads("".join(map(str, screen.id("ttrWeek").children)))
    assert {item["code"] for item in drawn} == {m["code"] for m in case.asked["meetings"]}
    assert screen.said("ttrWeekTitle").startswith(words["week_asked"])


def test_the_week_after_the_answers_leaves_out_what_was_not_possible_and_so_does_graduation():
    people = begin()
    case = sent()
    assert see(url(case)).id("ttrGraduation") is not None
    support.finish(
        case,
        people.advisor,
        SP212="NOT_POSSIBLE:FULL",
        SP202="NOT_POSSIBLE:FULL",
        SP203="DONE",
    )
    screen = see(url(case))
    assert screen.said("ttrWeekTitle").startswith(copy.strings("en")["week_after"])
    lines = {line.all("bdi")[0].text() for line in screen.id("ttrWeekLines").all("li")}
    assert lines == {"SP201 M1", "SP202 M1"}
    # The forecast was for the timetable asked for, which is not the one they got.
    assert screen.id("ttrGraduation") is None


def test_a_withdrawn_request_shows_no_answers_in_its_week():
    """Answered, sent back by the student, asked about, and then withdrawn."""
    case, people = request_in("none made", "nothing")
    _said_wrong(case, "Please look again")
    _asked(case, people)
    _withdrawn(case, people)
    screen = see(url(case))
    assert set(screen.answers.values()) == {"wait"}
    assert not screen.opened.all(class_="pill-status")
    assert screen.said("ttrWeekTitle").startswith(copy.strings("en")["week_asked"])


@pytest.mark.parametrize(("state", "comes_first"), [("asked", True), ("sent back", False)])
def test_a_question_comes_before_what_was_asked_and_a_message_after_it(state, comes_first):
    """With the place to answer it, or to write in."""
    html = see(url(request_in(state)[0])).html
    asked = html.index("data-change=")
    for name in ("ttrMessages", "ttrActions"):
        assert (html.index(f'id="{name}"') < asked) == comes_first, name


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("state", "code", "place"),
    [
        ("five messages", "TOO_MANY_FOLLOW_UPS", "ttrMessageWithheld"),
        ("out of time", "REOPEN_WINDOW_PASSED", "ttrProblemWithheld"),
    ],
)
def test_where_a_form_is_withheld_the_page_says_why(state, code, place, language):
    case, _people = request_in(state)
    screen = see(url(case), language)
    assert screen.said(place) == plain(copy.refusal(code, language, can_send=True))
    # A day that is gone is not named as the last one.
    if case.finished_at:
        changes = list(case.changes.all())
        assert screen.said("ttrQuestion") == plain(copy.check_question(changes, language))


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("state", "asked", "key"),
    [
        (
            "all made",
            ("Does the portal show these changes?", "هل ظهرت هذه التغييرات في بوابة الجامعة؟"),
            "check_yes",
        ),
        ("none made", ("Is the answer clear?", "هل الرد واضح؟"), "none_yes"),
    ],
)
def test_a_finished_request_says_until_when_a_problem_can_be_said(state, asked, key, language):
    case, _people = request_in(state)
    until = copy.day_html(timezone.localdate(case.finished_at + timedelta(days=14)), language)
    screen = see(url(case), language)
    question = asked[LANGUAGES.index(language)]
    said = plain(copy.text("check_until", language, day=until))
    assert screen.said("ttrQuestion") == f"{question} {said}"
    (yes,) = screen.id("ttrCheck").all("button")
    assert yes.text() == copy.strings(language)[key]
    # Whoever hears the page knows what "Yes" answers.
    assert yes.attrs["aria-describedby"] == "ttrQuestion"


@pytest.mark.parametrize(
    ("made", "asked"),
    [
        ({"SP212": "DONE"}, "Does the portal show SP212 M1?"),
        ({"SP202": "DONE"}, "Does the portal show SP202 M2?"),
        ({"SP203": "DONE"}, "Does the portal show this change?"),
        ({"SP212": "DONE", "SP203": "DONE"}, "Does the portal show these changes?"),
        ({}, "Is the answer clear?"),
    ],
)
def test_the_student_is_asked_about_what_was_made_by_its_name_where_it_is_one(made, asked):
    """A course that was dropped has no section to look for."""
    people = begin()
    case = sent()
    marks = dict.fromkeys(("SP212", "SP202", "SP203"), "NOT_POSSIBLE:FULL") | made
    support.finish(case, people.advisor, **marks)
    assert see(url(case)).said("ttrQuestion").startswith(asked)


def test_a_request_of_another_term_says_so_and_offers_no_other_while_one_is_open():
    people = begin()
    old = support.sent_request("SP211")
    support.finish(old, people.advisor, SP211="DONE")
    TimetableRequest.objects.filter(pk=old.pk).update(academic_year="1447")
    new = support.sent_request("SP211")
    words = copy.strings("en")

    assert see(url(new)).id("ttrOtherTerm") is None
    screen = see(url(old))
    (term,) = screen.opened.all(class_="asked-term")
    assert term.text().startswith(f"Term {sp.TERM}, 1447")
    assert screen.said("ttrOtherTerm") == words["other_term"]
    # Another one is open, so building one to send is not offered.
    assert words["build_another"] not in screen.opened.text()


def test_a_request_open_for_another_term_does_not_stand_in_the_way():
    people = begin()
    old = support.sent_request("SP211")
    TimetableRequest.objects.filter(pk=old.pk).update(academic_year="1447")
    case = support.sent_request("SP211")
    _withdrawn(case, people)
    said = " ".join(part.text() for part in see(url(case)).content)
    assert copy.SEND_ANOTHER[0] in said and copy.strings("en")["build_another"] in said


# ── opening it ───────────────────────────────────────────────────


@pytest.mark.parametrize("state", ["asked", "all made"])
def test_opening_a_request_makes_it_read_before_the_sidebar_beside_it_counts(state):
    case, _people = request_in(state)
    home = reverse("student_home")
    assert see(home).badge == "1"
    assert see(url(case)).badge == ""
    case.refresh_from_db()
    assert not requests.has_unread(case)
    assert see(home).badge == ""


def test_only_the_opened_request_stops_counting():
    people = begin()
    old = support.sent_request("SP211")
    support.finish(old, people.advisor, SP211="DONE")
    new = support.sent_request("SP211")
    _asked(new, people)
    assert see(url(new)).badge == "1"
    assert see(url(old)).badge == ""


def test_opening_changes_nothing_but_that_it_was_seen():
    case, _people = request_in("asked")
    before = stored()
    see(url(case))
    see(url(case, "withdraw"))
    sp.student_client().get(LIST)
    before[0][0]["student_seen_at"] = case.last_student_visible_at
    assert stored() == before


# ── each action ──────────────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("action", "state", "notice", "status"),
    [
        ("reply", "asked", "REPLY_SENT", "IN_REVIEW"),
        ("follow_up", "sent", "MESSAGE_SENT", "SUBMITTED"),
        ("withdraw", "sent", "WITHDRAWN", "WITHDRAWN"),
        ("confirm", "all made", "CONFIRMED", "CLOSED"),
        ("reopen", "all made", "REOPENED", "IN_REVIEW"),
    ],
)
def test_an_action_that_is_taken_comes_back_with_a_notice_shown_once(
    action, state, notice, status, language
):
    case, _people = request_in(state)
    client = sp.student_client()
    pressed = press(case, action, "One\r\ntwo", language, client=client)
    assert (pressed.status, pressed.response["Location"]) == (302, url(case))
    case.refresh_from_db()
    assert case.status == status
    if action in FIELD:
        # A browser's line break is one character, as the page counted it.
        assert case.messages.filter(author_kind="STUDENT").get().body == "One\ntwo"
    said = plain(copy.notice(notice, language, reference=case.reference, department=False))
    assert see(url(case), language, client=client).said("ttfNotice") == said
    assert see(url(case), language, client=client).id("ttfNotice") is None


@pytest.mark.parametrize(
    ("action", "state"),
    [
        ("reply", "asked"),
        ("follow_up", "sent"),
        ("withdraw", "sent"),
        ("confirm", "all made"),
        ("reopen", "all made"),
    ],
)
def test_a_double_click_ends_on_a_page_that_says_it_was_done(action, state):
    """The form is posted twice from one page, and the browser shows only the second answer."""
    case, _people = request_in(state)
    client, shown = sp.student_client(), case.version
    first = press(case, action, "Words", client=client, version=shown)
    after = stored()
    second = press(case, action, "Words", client=client, version=shown)
    assert (first.status, second.status) == (302, 302)
    assert stored() == after
    screen = see(url(case), client=client)
    assert screen.said("ttfNotice") and screen.id("ttfErrors") is None


def _version_named_by(screen: Screen, action: str) -> str:
    """What the form of ``action`` posts beside what the student typed."""
    (form,) = [form for form in screen.root.all("form") if action_of(form) == action]
    (field,) = form.all("input", type="hidden", name="version")
    return str(field.attrs["value"])


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("action", OF_THE_ANSWERS)
def test_answers_that_changed_under_an_open_page_are_shown_before_anything_is_said_of_them(
    action, language
):
    """The advisor corrects the answers while the student reads the old ones."""
    case, people = request_in("all made")
    shown = _version_named_by(see(url(case), language), action)
    by_staff(staff_service.change_answers, case, people.advisor)
    _none_made(case, people)
    before = stored()
    screen = press(case, action, "It is not there", language, version=shown)
    assert screen.status == 409
    assert plain(copy.refusal("ANSWERS_CHANGED", language)) in screen.said("ttfErrors")
    assert list(screen.answers.values()) == ["no"] * 3
    if action == "reopen":
        assert screen.said("ttrProblem") == "It is not there"
    before[0][0]["student_seen_at"] = case.last_student_visible_at
    assert stored() == before
    # Read again, it can be said: the page names the answers it shows.
    now = _version_named_by(screen, action)
    assert press(case, action, "It is not there", language, version=now).status == 302


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("action", "state"), [("reply", "asked"), ("follow_up", "sent"), ("reopen", "all made")]
)
def test_words_that_cannot_be_kept_are_refused_at_their_field_and_still_there(
    action, state, language
):
    case, _people = request_in(state)
    before = stored()
    for body, code in (
        (" \u200f ", "BODY_REQUIRED"),
        ("x" * 1001, "BODY_TOO_LONG"),
        ("bad" + chr(1), "BODY_INVALID"),
    ):
        screen = press(case, action, body, language)
        sentence = plain(copy.refusal(code, language))
        assert screen.status == 400 and screen.language == language
        assert sentence in screen.said("ttfErrors")
        field = screen.id(FIELD[action])
        assert field.attrs["aria-invalid"] == "true" and field.attrs["dir"] == "auto"
        described = [screen.said(name) for name in field.attrs["aria-describedby"].split()]
        assert sentence in described
        assert "".join(map(str, field.children)) == body
    before[0][0]["student_seen_at"] = case.last_student_visible_at
    assert stored() == before


def test_a_refusal_draws_the_request_as_it_is_now_and_moves_the_words_to_the_field_it_has(
    monkeypatch,
):
    """The advisor finishes between the page's reading of the request and the service's."""
    case, people = request_in("sent")
    take = requests.follow_up

    def too_late(**asked):
        _all_made(case, people)
        return take(**asked)

    monkeypatch.setattr(requests, "follow_up", too_late)
    screen = press(case, "follow_up", "Is it done?")
    assert screen.status == 409
    assert plain(copy.refusal("NOT_ALLOWED", "en")) in screen.said("ttfErrors")
    assert screen.case_status == "FINISHED"
    assert screen.said("ttrProblem") == "Is it done?"
    assert "aria-invalid" not in screen.id("ttrProblem").attrs
    # The answers are on this page, so it was seen.
    assert screen.badge == ""


@pytest.mark.parametrize(
    ("state", "action"),
    [("five messages", "follow_up"), ("out of time", "reopen"), ("withdrawn", "reply")],
)
def test_the_words_typed_are_kept_where_the_page_has_no_field_for_them_now(state, action):
    """A page that stood open while the fifth message, the last day or a withdrawal passed."""
    case, _people = request_in(state)
    screen = press(case, action, "Words that took <b>a while</b>\nto write")
    assert screen.status == 409
    (kept,) = screen.id("ttrUnsent").all(class_="rq-words")
    assert kept.text() == "Words that took <b>a while</b>\n\nto write".replace("\n\n", "\n")
    assert not screen.root.all("textarea")


def test_text_refused_in_a_field_the_page_no_longer_has_is_refused_at_the_one_it_has():
    """A reply that is too long, to a question the advisor has taken back."""
    case, _people = request_in("sent")
    too_long = "x" * (requests.STUDENT_TEXT_MAX_CHARS + 1)
    screen = press(case, "reply", too_long)
    assert screen.status == 400
    field = screen.id("ttrMessage")
    assert field.text().strip() == too_long
    assert field.attrs["aria-invalid"] == "true"
    said = screen.id(field.attrs["aria-describedby"].split()[-1]).text()
    assert said == plain(copy.refusal("BODY_TOO_LONG", "en"))
    assert screen.id("ttrUnsent") is None


@pytest.mark.parametrize("action", ["reply", "follow_up", "confirm", "reopen"])
def test_the_address_of_a_press_opens_the_request_when_it_is_only_asked_for(action):
    """As when the language is changed on the page a refused press came back with."""
    case, _people = request_in("all made")
    before = stored()
    response = sp.student_client().get(url(case, action))
    assert (response.status_code, response.url) == (302, url(case))
    assert stored() == before


def test_too_many_writes_say_how_long_to_wait_and_keep_the_words(monkeypatch):
    case, _people = request_in("sent")
    monkeypatch.setitem(rate_limit.LIMITS, rate_limit.TIMETABLE_REQUEST_REPLY, (1, 3600))
    assert press(case, "follow_up", "First").status == 302
    screen = press(case, "follow_up", "Second")
    wait = int(screen.response["Retry-After"])
    assert screen.status == 429 and wait > 0
    sentence = plain(copy.refusal("RATE_LIMITED", "en", retry_after=wait))
    assert sentence in screen.said("ttfErrors")
    assert screen.said("ttrMessage") == "Second"
    assert case.messages.count() == 1


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("state", "key"), [("sent", "withdraw_body"), ("asked", "withdraw_instead")]
)
def test_whoever_asked_a_question_is_not_said_to_have_not_started(state, key, language):
    case, _people = request_in(state)
    screen = see(url(case), language)
    words = copy.strings(language)
    sentence = copy.text(key, language, **copy.who(False, language))
    assert screen.said("ttrWithdrawAbout") == f"{plain(sentence)} {words['withdraw_then']}"
    # It stands beside the link it is about.
    link, about = screen.id("ttrWithdraw"), screen.id("ttrWithdrawAbout")
    assert link.parent is about.parent and link.attrs["href"] == url(case, "withdraw")


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_withdrawal_asks_first_on_a_page_of_its_own(language):
    case, people = request_in("sent")
    before = stored()
    words = copy.strings(language)
    screen = see(url(case, "withdraw"), language)
    root = screen.opened
    assert screen.status == 200 and stored() == before
    asked = copy.text("confirm_body", language, **copy.who(False, language))
    assert screen.said("ttrConfirmBody") == plain(asked)
    (form,) = root.all("form")
    assert (form.attrs["method"], form.attrs["action"]) == ("post", url(case, "withdraw"))
    assert [button.text() for button in form.all("button")] == [words["confirm_yes"]]
    (keep,) = root.all("a")
    assert (keep.attrs["href"], keep.text()) == (url(case), words["confirm_keep"])

    # Once the advisor has begun there is no question, but the request with the reason.
    _reviewed(case, people)
    screen = see(url(case, "withdraw"), language)
    assert screen.status == 409 and screen.id("ttrConfirmBody") is None
    assert plain(copy.refusal("ALREADY_STARTED", language)) in screen.said("ttfErrors")
    assert screen.id("ttrAsked") is not None


# ── sending from the planner ─────────────────────────────────────


class Sending:
    """A plan with its timetables on screen, and the button that sends one."""

    def __init__(self, *add: str, **choices: Any) -> None:
        self.page, self.body = support.plan(*add, **choices)
        self.client = self.page.client
        self.address = reverse("planner_draft_send", args=[self.page.draft_id])
        self.payload = {
            "option": support.option_with(self.body, **dict.fromkeys(add, ""))["key"],
            "version": self.body["draft"]["version"],
            "note": "",
        }

    def post(self, raw: Any = None, *, language: str = "en", client=None, **changes: Any) -> Any:
        if raw is None:
            raw = json.dumps({**self.payload, **changes})
        return (client or self.client).post(
            self.address, data=raw, content_type="application/json", **in_language(language)
        )


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_timetable_that_is_sent_answers_with_its_page_which_says_so_once(language):
    begin()
    sending = Sending("SP211")
    # What the browser says of the student or the week is not read.
    response = sending.post(
        language=language, note="One\r\ntwo", student_id=sp.OTHER_SID, courses=["SP999"]
    )
    case = TimetableRequest.objects.get()
    assert response.status_code == 201
    assert response.json() == {"reference": case.reference, "url": url(case)}
    assert (case.student_id, case.submitted_language) == (sp.SID, language)
    assert [change.course_code for change in case.changes.all()] == ["SP211"]
    assert case.messages.get().body == "One\ntwo"
    said = plain(copy.notice("SENT", language, reference=case.reference, department=False))
    assert see(url(case), language, client=sending.client).said("ttfNotice") == said
    assert see(url(case), language, client=sending.client).id("ttfNotice") is None


def test_the_notice_of_a_sending_is_not_said_of_another_request():
    """The answer to the press was lost on its way, and the student opens an older request."""
    people = begin()
    old = support.sent_request("SP211")
    _withdrawn(old, people)
    sending = Sending("SP211")
    assert sending.post().status_code == 201
    assert see(url(old), client=sending.client).id("ttfNotice") is None


def _wrong_bodies(good: Mapping[str, Any]) -> dict[str, Any]:
    def but(**changes: Any) -> str:
        return json.dumps({**good, **changes})

    return {
        "not JSON": "option=1",
        "not text": b"\xff\xfe",
        "empty": "",
        "a list": json.dumps([good]),
        "null": "null",
        "true as a version": but(version=True),
        "a version in quotes": but(version=str(good["version"])),
        "a version with a point": but(version=float(good["version"])),
        "no version": json.dumps({"option": good["option"]}),
        "no option": json.dumps({"version": good["version"]}),
        "an option that is a number": but(option=1),
        "an option that is a list": but(option=[good["option"]]),
        "a note that is a number": but(note=5),
        "a note that is a list": but(note=["Hello"]),
    }


def test_a_body_of_the_wrong_shape_is_a_400_and_nothing_is_sent():
    begin()
    sending = Sending("SP211")
    for name, raw in _wrong_bodies(sending.payload).items():
        response = sending.post(raw)
        assert (response.status_code, response["Content-Type"]) == (400, "application/json"), name
        assert response.json()["error"], name
    assert not TimetableRequest.objects.exists()
    # No note is as good as an empty one.
    assert sending.post(note=None).status_code == 201


def test_a_body_nested_too_deep_is_a_400_like_any_other_that_cannot_be_read():
    begin()
    sending = Sending("SP211")
    sending.client.raise_request_exception = False
    assert sending.post("[" * 100_000).status_code == 400


def _already_open(sending, settings):
    assert sending.post().status_code == 201


def _five_sent(sending, settings):
    for _ in range(5):
        reference = sending.post().json()["reference"]
        requests.withdraw(student_id=sp.SID, reference=reference)


REFUSALS: dict[str, tuple[int, Callable[..., Any], dict[str, Any]]] = {
    "NOT_ACCEPTING": (
        409,
        lambda sending, settings: support.switch_on(settings, TIMETABLE_REQUESTS_ACCEPTING=False),
        {},
    ),
    "ALREADY_OPEN": (409, _already_open, {}),
    "PLAN_EXPIRED": (
        410,
        lambda sending, settings: PlannerDraft.objects.update(expires_at=timezone.now()),
        {},
    ),
    "PLAN_CHANGED": (409, lambda sending, settings: None, {"option": "made-up"}),
    "REGISTRATION_CHANGED": (
        409,
        lambda sending, settings: StudentTermSection.objects.filter(
            term_section__course_key="SP203"
        ).delete(),
        {},
    ),
    "COURSE_NOT_OPEN": (409, lambda sending, settings: sp.record("SP211", "passed"), {}),
    "SECTION_CHANGED": (
        409,
        lambda sending, settings: TermSection.objects.filter(course_key="SP211").delete(),
        {},
    ),
    "RATE_LIMITED": (429, _five_sent, {}),
    "BODY_TOO_LONG": (400, lambda sending, settings: None, {"note": "x" * 1001}),
    "BODY_INVALID": (400, lambda sending, settings: None, {"note": "bad" + chr(1)}),
}


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("code", REFUSALS)
def test_a_refused_sending_says_why_in_the_pages_language(code, language, settings):
    begin()
    sending = Sending("SP211")
    status, happens, changes = REFUSALS[code]
    happens(sending, settings)
    before = stored()
    client = sp.student_client()
    response = sending.post(language=language, client=client, **changes)
    reply = response.json()
    assert (response.status_code, reply["code"]) == (status, code)
    about = {"course": "SP211"} if code in {"COURSE_NOT_OPEN", "SECTION_CHANGED"} else {}
    if code == "ALREADY_OPEN":
        case = TimetableRequest.objects.get()
        assert reply["url"] == url(case)
        about = {"reference": case.reference}
    else:
        assert "url" not in reply
    if code == "RATE_LIMITED":
        about = {"retry_after": int(response["Retry-After"])}
        assert about["retry_after"] > 0
    assert reply["error"] == copy.refusal_text(code, language, **about)
    assert "<" not in reply["error"]
    assert stored() == before
    # Nothing was done, so no page says that something was.
    assert "messages" not in client.cookies and "_messages" not in client.session


def test_a_registered_week_kept_as_it_is_is_refused_as_changing_nothing():
    begin()
    sending = Sending(any_section=["SP202"])
    same = next(
        option["key"]
        for option in sending.page.draft.alternatives
        if {(c["course_code"], c["section"]) for c in option["courses"]} == set(sp.HELD)
    )
    response = sending.post(option=same)
    assert (response.status_code, response.json()["code"]) == (409, "NOTHING_CHANGES")


# ── who may ──────────────────────────────────────────────────────


def _anonymised(screen: Screen, reference: str) -> str:
    """A page without what differs from one answer to the next: its tokens and its address."""
    html = re.sub(r'(name="csrfmiddlewaretoken" value=")[^"]+', r"\1", screen.html)
    return html.replace(reference, "REFERENCE")


@pytest.mark.parametrize("language", LANGUAGES)
def test_another_students_request_reads_like_one_that_does_not_exist(language):
    people = begin()
    theirs = support.sent_request("SP211", sid=sp.OTHER_SID, note="Private words")
    support.finish(theirs, people.other, SP211="DONE")
    before = stored()
    client = sp.student_client()
    visits: list[tuple[str, str]] = [("get", ""), ("get", "withdraw")]
    visits += [("post", action) for action in ACTIONS]
    for method, action in visits:
        screens = {
            reference: Screen(
                getattr(client, method)(
                    url(reference, action), {"body": "Words"}, **in_language(language)
                )
            )
            for reference in (theirs.reference, NOBODYS, "not-a-reference")
        }
        assert {screen.status for screen in screens.values()} == {404}
        bodies = {_anonymised(screen, reference) for reference, screen in screens.items()}
        assert len(bodies) == 1, (method, action)
        screen = screens[theirs.reference]
        assert screen.language == language and screen.id("appSidebar") is not None
        assert screen.said("asksGone") == plain(copy.refusal("CASE_NOT_FOUND", language))
    assert stored() == before


def test_a_plan_that_is_not_the_students_is_not_found():
    begin()
    sending = Sending("SP211")
    other = sp.student_client(sp.OTHER_SID)
    theirs = sending.post(client=other)
    for unknown in ("00000000-0000-4000-8000-000000000000", "not-an-id"):
        sending.address = reverse("planner_draft_send", args=[unknown])
        response = sending.post(client=other)
        assert (theirs.status_code, response.status_code) == (404, 404)
        assert response.content == theirs.content
    assert not TimetableRequest.objects.exists()


def _addresses(case: TimetableRequest) -> list[tuple[str, str]]:
    """Every address of the pages with a method it takes."""
    return [
        ("get", OLD_LIST),
        ("get", url(case)),
        ("get", url(case, "withdraw")),
        *(("post", url(case, action)) for action in ACTIONS),
    ]


def test_only_a_signed_in_student_with_a_record_gets_in():
    case, people = request_in("asked")
    sending = Sending("SP211")
    before = stored()
    unlinked = sp.student_client(sp.OTHER_SID)
    UserScope.objects.filter(user__username=str(sp.OTHER_SID)).update(student_id=None)
    staff = support.client_of(people.advisor)
    for method, address in _addresses(case):
        response = getattr(Client(), method)(address)
        assert response.status_code == 302
        assert response["Location"].startswith(reverse("student_login"))
        response = getattr(staff, method)(address)
        assert (response.status_code, response["Location"]) == (302, reverse("dashboard"))
        assert getattr(unlinked, method)(address).status_code == 409
    # The planner's script reads the answer, not a page.
    for client in (staff, unlinked):
        response = sending.post(client=client)
        assert (response.status_code, response["Content-Type"]) == (403, "application/json")
    assert sending.post(client=Client())["Location"].startswith(reverse("student_login"))
    assert stored() == before


def test_a_post_without_the_pages_token_changes_nothing():
    case, _people = request_in("asked")
    sending = Sending("SP211")
    before = stored()
    client = sp.student_client(enforce_csrf_checks=True)
    for action in ACTIONS:
        assert press(case, action, "Words", client=client).status == 403
    assert sending.post(client=client).status_code == 403
    assert stored() == before
    form = see(url(case), client=client).id("ttrReplyForm")
    (token,) = form.all("input", name="csrfmiddlewaretoken")
    data = {"body": "Words", "csrfmiddlewaretoken": token.attrs["value"]}
    assert client.post(url(case, "reply"), data).status_code == 302


def test_nothing_of_a_request_is_ever_cached():
    case, _people = request_in("asked")
    client = sp.student_client()
    sending = Sending("SP211")
    answers = [
        client.get(LIST),
        client.get(url(case)),
        client.get(url(case, "withdraw")),
        client.get(url(NOBODYS)),
        client.post(url(case, "confirm")),
        client.post(url(case, "reply"), {"body": "Words"}),
        sending.post("{"),
        sending.post(),
        sending.post(client=sp.student_client(sp.OTHER_SID), version=True),
    ]
    assert [a.status_code for a in answers] == [200, 200, 200, 404, 409, 302, 400, 409, 400]
    assert all("no-store" in answer["Cache-Control"] for answer in answers)


# ── the switches ─────────────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_switched_off_the_feature_is_nowhere_and_nothing_can_be_written(language, settings):
    case, _people = request_in("asked")
    # The questions to the advisor stand in the same list, which stays for them.
    settings.STUDENT_ADVISOR_V2_ENABLED = False
    sending = Sending("SP211")
    home = reverse("student_home")
    planner = reverse("student_planner_page", args=[sending.page.draft_id])
    on = see(home, language)
    assert on.badge and on.id("student-home-request-banner") is not None
    on = see(planner, language)
    assert on.root.all("a", href=LIST) and on.id("stpSend") is not None

    support.switch_on(settings, TIMETABLE_REQUESTS_ENABLED=False)
    before = stored()
    client = sp.student_client()
    for method, address in _addresses(case):
        screen = Screen(getattr(client, method)(address, **in_language(language)))
        assert screen.status == 404 and screen.language == language
        assert screen.id("appSidebar") is not None and screen.badge == ""
        why = copy.strings(language)["unavailable_body"]
        if address == OLD_LIST:
            why = str(student_asks.text("gone_body", language))
        assert screen.said("asksGone") == why
    assert sending.post(language=language).json()["code"] == "NOT_ACCEPTING"

    with CaptureQueriesContext(connection) as asked:
        for address in (home, planner):
            off = see(address, language, client=client)
            assert off.status == 200 and off.badge == ""
            links = [str(a.attrs.get("href") or "") for a in off.root.all("a")]
            assert not [one for one in links if one.startswith((LIST, OLD_LIST))]
            assert off.id("student-home-request-banner") is None and off.id("stpSend") is None
        assert sending.page.read()["request"] is None
    assert not [query["sql"] for query in asked if "timetable_request" in query["sql"]]
    assert stored() == before


@pytest.mark.parametrize(
    "switch", [{"TIMETABLE_REQUESTS_ACCEPTING": False}, {"TIMETABLE_REQUESTS_PROGRAMMES": ("ZZZ",)}]
)
def test_with_sending_closed_what_was_sent_goes_on(switch, settings):
    case, _people = request_in("asked")
    sending = Sending("SP211")
    support.switch_on(settings, **switch)
    assert sending.page.read()["request"]["accepting"] is False
    assert sending.post().json()["code"] == "NOT_ACCEPTING"
    screen = see(url(case))
    assert screen.status == 200 and offered(screen, case) == STATES["asked"].offers
    assert press(case, "reply", "Words").status == 302


#: Where a request is over, or can be taken back, the page says what the student can do then.
SPEAKS_OF_ANOTHER = ("sent", "withdrawn", "confirmed", "none made", "out of time")
#: In the words of the deck, where it is not that another can be sent.
IN_THESE = {"sent": "withdraw_then", "none made": "build_another"}


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("state", SPEAKS_OF_ANOTHER)
def test_another_timetable_is_spoken_of_only_where_it_could_be_sent(state, language, settings):
    case, _people = request_in(state)
    words = copy.strings(language)
    other = copy.SEND_ANOTHER[LANGUAGES.index(language)]
    another = words[IN_THESE[state]] if state in IN_THESE else other

    def speaks_of_it() -> bool:
        return any(another in part.text() for part in see(url(case), language).content)

    assert speaks_of_it()
    for closed in (
        {"TIMETABLE_REQUESTS_ACCEPTING": False},
        {"TIMETABLE_REQUESTS_PROGRAMMES": ("ZZZ",)},
    ):
        support.switch_on(settings, **closed)
        assert not speaks_of_it(), closed
    support.switch_on(settings)
    if state in ("withdrawn", "confirmed"):
        support.sent_request("SP211")
        assert not speaks_of_it(), "another one is open"


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_planner_opens_with_sending_only_for_a_student_who_can_send(language, settings):
    begin()
    sending = Sending("SP211")
    address = reverse("student_planner_page", args=[sending.page.draft_id])

    def intro() -> str:
        """What the page says of itself, behind the sign beside its title."""
        return see(address, language).said("stpSayPage")

    send = {"en": "send the one you want", "ar": "إرسال الأنسب"}[language]
    assert send in intro() and copy.WHO[False][LANGUAGES.index(language)] in intro()
    for closed in (
        {"TIMETABLE_REQUESTS_ACCEPTING": False},
        {"TIMETABLE_REQUESTS_PROGRAMMES": ("ZZZ",)},
        {"TIMETABLE_REQUESTS_ENABLED": False},
    ):
        support.switch_on(settings, **closed)
        assert send not in intro(), closed
        assert copy.WHO[False][LANGUAGES.index(language)] not in intro(), closed


# ── who answers ──────────────────────────────────────────────────

#: A word that names each of the two, and what the student wrote, which is not the page's.
NAMED = {"en": ("advisor", "department"), "ar": ("مرشد", "القسم")}
#: The heading of a request that is being worked on, by whether the department has it.
ON_IT = {
    False: {"en": "Your advisor is on it", "ar": "يعمل مرشدك على طلبك"},
    True: {"en": "The department is on it", "ar": "يعمل القسم على طلبك"},
}


def _named_in(said: str, language: str) -> tuple[bool, bool]:
    """Whether the words speak of an advisor, and whether of the department."""
    advisor, department = (word in said.lower() for word in NAMED[language])
    return advisor, department


def _names(screen: Screen, language: str) -> tuple[bool, bool]:
    """The same of a whole page."""
    return _named_in(" ".join(p.text() + _spoken(p) for p in screen.content), language)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_student_no_advisor_can_see_reads_of_the_department_from_beginning_to_end(language):
    """The staff list has no advisor, or one with no account here: 69 students in 2026."""
    people = begin()
    Student.objects.filter(student_id=sp.SID).update(advisor_id="")
    sending = Sending("SP211")
    planner = reverse("student_planner_page", args=[sending.page.draft_id])
    screen = see(planner, language)
    assert _names(screen, language) == (False, True)
    who = copy.WHO[True][LANGUAGES.index(language)]
    assert screen.id("stpRoot").attrs["data-who"] == who
    button = {"en": "Send to the department", "ar": "إرسال إلى القسم"}[language]
    assert screen.said("stpSendGo") == button
    assert sending.post(language=language).status_code == 201
    case = TimetableRequest.objects.get()
    assert _names(see(url(case), language, client=sending.client), language) == (False, True)
    assert _names(see(url(case, "withdraw"), language), language) == (False, True)
    draft = reverse("planner_draft_detail", args=[sending.page.draft_id])
    read = sending.client.get(draft, **in_language(language)).json()
    title = read["request"]["latest"]["title"]
    assert title == {"en": "Waiting for the department", "ar": "بانتظار القسم"}[language]
    assert {"en": "is with the department.", "ar": "لدى القسم."}[language] in _banner(
        language
    ).text()

    # Whoever acts for the department stands where the advisor would.
    acting = SimpleNamespace(advisor=people.department)
    for state in ("reviewed", "asked", "all made", "sent back", "confirmed"):
        with transaction.atomic():
            case.refresh_from_db()
            STATES[state].reach(case, acting)
            assert not _names(see(url(case), language), language)[0], state
            transaction.set_rollback(True)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_student_with_an_advisor_reads_of_them_until_the_department_has_the_request(language):
    people = begin()
    sending = Sending("SP211")
    planner = reverse("student_planner_page", args=[sending.page.draft_id])
    screen = see(planner, language)
    assert _names(screen, language) == (True, False)
    assert screen.id("stpRoot").attrs["data-who"] == copy.WHO[False][LANGUAGES.index(language)]
    button = {"en": "Send to my advisor", "ar": "إرسال إلى مرشدي"}[language]
    assert screen.said("stpSendGo") == button
    sending.post()
    case = TimetableRequest.objects.get()
    screen = see(url(case), language)
    assert _named_in(screen.fact("who"), language) == (True, False)
    assert _names(see(url(case, "withdraw"), language), language) == (True, False)
    # The department takes up what waited, with the first answer it marks.
    mark(case, people.department, "DONE")
    screen = see(url(case), language)
    assert screen.heading == ON_IT[True][language]
    assert _named_in(screen.fact("who"), language) == (False, True)
    # Pressed on a page from before that.
    refused = press(case, "withdraw", language=language)
    assert refused.status == 409 and _names(refused, language) == (False, True)


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("before", ["forwarded", "sent"])
def test_what_the_department_answered_is_looked_at_again_by_the_advisor_and_the_page_says_so(
    before, language
):
    """Whether the advisor passed it on or the department took it up by itself."""
    case, people = request_in(before)
    _all_made(case, SimpleNamespace(advisor=people.department))
    client = sp.student_client()
    assert press(case, "reopen", "Not there", language, client=client).status == 302
    screen = see(url(case), language, client=client)
    for said in (screen.said("ttfNotice"), screen.fact("who")):
        assert _named_in(said, language) == (True, False)
    assert case in staff_service.in_tab(support.staff(people.advisor), "action")


# ── the home page ────────────────────────────────────────────────


def _banner(language: str = "en") -> Node | None:
    return see(reverse("student_home"), language).id("student-home-request-banner")


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_home_page_leads_with_a_question_then_an_answer_not_opened_then_what_is_open(language):
    people = begin()
    assert _banner(language) is None
    answered = support.sent_request("SP211")
    support.finish(answered, people.advisor, SP211="DONE")
    TimetableRequest.objects.filter(pk=answered.pk).update(academic_year="1447")
    asked = support.sent_request("SP211")
    _asked(asked, people)
    # The answer is the newer of the two, and the question still comes first.
    TimetableRequest.objects.filter(pk=answered.pk).update(updated_at=timezone.now())

    def answer_and_read() -> None:
        support.finish(asked, people.advisor, SP211="DONE")
        see(url(asked))

    words = copy.strings(language)
    for case, kind, then in (
        (asked, "question", lambda: press(asked, "reply", "Words")),
        (answered, "answer", lambda: see(url(answered))),
        (asked, "open", answer_and_read),
    ):
        banner = _banner(language)
        assert banner.attrs["data-kind"] == kind
        assert words[f"banner_{kind}_title"] in banner.text()
        case.refresh_from_db()
        more = {"place": copy.text("with_advisor", language)} if kind == "open" else {}
        body = copy.text(f"banner_{kind}_body", language, reference=case.reference, **more)
        assert plain(body) in banner.text()
        assert [a.attrs["href"] for a in banner.all("a")] == [url(case)]
        # A question waits until it is answered, not until it is opened.
        see(url(asked))
        assert _banner(language).attrs["data-kind"] == kind
        then()
    assert _banner(language) is None


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("state", "status"),
    [
        (
            "sent",
            (
                "is with your academic advisor. Not opened yet.",
                "الآن لدى مرشدك الأكاديمي. لم يُفتح بعد.",
            ),
        ),
        (
            "reviewed",
            (
                "is with your academic advisor. Working on it since",
                "الآن لدى مرشدك الأكاديمي. العمل عليه جارٍ منذ يوم",
            ),
        ),
        (
            "forwarded",
            (
                "is with the department. Your advisor passed it to them on",
                "الآن لدى القسم. أحاله مرشدك إلى القسم يوم",
            ),
        ),
        (
            "sent back",
            (
                "is with your academic advisor. You said on",
                "الآن لدى مرشدك الأكاديمي. أُعيد للمراجعة بطلب منك يوم",
            ),
        ),
    ],
)
def test_while_somebody_else_has_the_request_the_home_page_says_where_it_stands(
    state, status, language
):
    case, _people = request_in(state)
    banner = _banner(language)
    assert banner.attrs["data-kind"] == "open"
    assert status[LANGUAGES.index(language)] in banner.text() and case.reference in banner.text()
    (link,) = banner.all("a")
    # Nothing is asked of them here: the link is there, and does not call.
    assert link.attrs["href"] == url(case) and not banner.all(class_="btn-primary")
    # One of a term that is over is among their requests, not on the home page.
    TimetableRequest.objects.filter(pk=case.pk).update(academic_year="1447")
    assert _banner(language) is None


def test_a_student_who_sent_a_timetable_is_not_told_that_none_was_prepared(settings):
    """The card asks them to tell their advisor what they need, which they have just done."""
    people = begin("nothing")
    settings.TIMETABLE_FEEDBACK_ENABLED = settings.TIMETABLE_FEEDBACK_ACCEPTING = True

    def card() -> Node | None:
        return see(reverse("student_home")).id("student-home-feedback-no-forecast")

    assert card() is not None
    case = sent("nothing")
    assert card() is None
    support.finish(case, people.advisor, SP211="NOT_POSSIBLE:FULL")
    assert card() is None, "the answer is not read yet"
    see(url(case))
    assert card() is not None


@pytest.mark.parametrize("broken", ["banner", "count"])
def test_a_failure_of_the_feature_never_takes_the_home_page_down(broken, monkeypatch):
    request_in("asked")

    def fails(*args, **kwargs):
        raise RuntimeError("made to fail")

    if broken == "banner":
        monkeypatch.setattr(student_auth_views, "home_request_entry", fails)
    else:
        monkeypatch.setattr(requests, "unread_count", fails)
    screen = see(reverse("student_home"))
    assert screen.status == 200 and screen.id("student-home-summary") is not None
    assert (screen.id("student-home-request-banner") is None) == (broken == "banner")
    assert (screen.badge == "") == (broken == "count")


@pytest.mark.parametrize(
    ("state", "order", "waits"),
    [("asked", ["request", "feedback"], 2), ("sent", ["feedback", "request"], 1)],
)
def test_what_waits_for_the_student_comes_first_and_on_its_tint(state, order, waits, settings):
    """The feedback has a question that waits for the student, and the request may have one."""
    request_in(state)
    settings.TIMETABLE_FEEDBACK_ENABLED = True
    TimetableFeedback.objects.create(
        student_id=sp.SID, academic_year=sp.YEAR, term=sp.TERM, status="NEEDS_INFORMATION"
    )
    screen = see(reverse("student_home"))
    names = [f"student-home-{name}-banner" for name in order]
    notes = [node for node in screen.root.walk() if node.attrs.get("id") in names]
    assert [note.attrs["id"] for note in notes] == names
    assert [note.attrs.get("data-tone", "") for note in notes] == ["info"] * waits + [""] * (
        2 - waits
    )
    # The page's one filled button stays where it always is, in the bar.
    (filled,) = screen.root.all(class_="btn-primary")
    assert filled.attrs["href"] == reverse("student_timetable_start")


# ── what must never reach a student ──────────────────────────────

#: Whoever and whatever is behind the counter, in words found nowhere else.
SECRETS = SimpleNamespace(
    advisor=("Quillonia", "Zebrowhite", "qz-advisor-login", "77310042"),
    head=("Vandermaple", "Oxblood", "vm-head-login", ""),
    notes=("Forwarding remark kestrel", "Giving back remark osprey", "Second remark merlin"),
)
SENTINELS = [word for word in (*SECRETS.advisor, *SECRETS.head, *SECRETS.notes) if word]


def _named_staff() -> SimpleNamespace:
    def person(names: tuple[str, str, str, str], role: str, **scope: str) -> User:
        first, last, username, _ = names
        user = support.staff_user(username, role, **scope)
        user.first_name, user.last_name = first, last
        user.email = f"{username}@example.test"
        user.save()
        return user

    advisor_id = SECRETS.advisor[3]
    Student.objects.filter(student_id=sp.SID).update(advisor_id=advisor_id)
    return SimpleNamespace(
        advisor=person(SECRETS.advisor, ROLE_ADVISOR, advisor_id=advisor_id),
        head=person(SECRETS.head, ROLE_GENERAL_ADVISOR, departments=sp.PROGRAM),
    )


def _student_addresses(case: TimetableRequest, draft_id: str) -> list[str]:
    """Every address under /student/ that needs no more than this request and this plan, so one
    added later is looked at too."""
    found = [url(case), url(case, "withdraw")]
    for name in ("student_planner_page", "planner_draft_detail"):
        found.append(reverse(name, args=[draft_id]))
    for pattern in get_resolver("core.urls").url_patterns:
        route = str(pattern.pattern)
        if route.startswith("student/") and "<" not in route:
            found.append(f"/{route}")
    assert len(found) > 12
    return found


def _everything_a_student_can_read(case: TimetableRequest, page: Any) -> dict[str, str]:
    """Each address and what it answers, in both languages, refused pages and posts included."""
    client = sp.student_client()
    read = {}
    for language in LANGUAGES:
        for address in _student_addresses(case, page.draft_id):
            response = client.get(address, follow=True, **in_language(language))
            read[f"{language} {address}"] = response.content.decode()
        for action in ACTIONS:
            with transaction.atomic():
                read[f"{language} {action}"] = press(case, action, "Words", language).html
                transaction.set_rollback(True)
        with transaction.atomic():
            for name in ("planner_draft_generate", "planner_draft_send"):
                response = client.post(
                    reverse(name, args=[page.draft_id]),
                    json.dumps({"option": "1", "version": page.draft.version}),
                    content_type="application/json",
                    **in_language(language),
                )
                assert response["Content-Type"] == "application/json"
                read[f"{language} {name}"] = response.content.decode()
            transaction.set_rollback(True)
    return read


def _through_everything() -> tuple[TimetableRequest, SimpleNamespace, Any]:
    """Asked, answered by the student, forwarded, given back, finished, sent back, finished again
    by the department, opened again, marked otherwise and forwarded once more."""
    sp.build_world()
    people = _named_staff()
    case = sent(note="My own words")
    mark(case, people.advisor, "DONE", only=1)
    by_staff(staff_service.ask, case, people.advisor, message="A question for you")
    requests.reply(student_id=sp.SID, reference=case.reference, body="My reply")
    by_staff(staff_service.forward, case, people.advisor, note=SECRETS.notes[0])
    by_staff(staff_service.give_back, case, people.head, note=SECRETS.notes[1])
    support.finish(case, people.advisor, SP212="DONE", SP202="DONE", SP203="NOT_POSSIBLE:FULL")
    _said_wrong(case, "Still wrong")
    by_staff(staff_service.finish, case, people.head, message="From the department")
    by_staff(staff_service.change_answers, case, people.advisor)
    marks = support.marks(
        case, SP212="NOT_POSSIBLE:LATER", SP202="NOT_POSSIBLE:PORTAL_REFUSED", SP203="DONE"
    )
    by_staff(staff_service.save, case, people.advisor, marks=marks)
    by_staff(staff_service.forward, case, people.advisor, note=SECRETS.notes[2])
    page, _body = support.plan("SP211")
    return case, people, page


def test_no_student_address_names_staff_or_shows_a_staff_note_or_a_mark_not_told():
    case, people, page = _through_everything()
    # They are all there to be leaked: the department's own page has them.
    staff_page = support.client_of(people.head).get(
        reverse("staff_timetable_request", args=[case.reference]), **in_language("en")
    )
    behind = staff_page.content.decode()
    assert all(note in behind for note in SECRETS.notes)
    assert SECRETS.advisor[0] in behind or SECRETS.advisor[2] in behind

    untold = [
        str(value)
        for reason in ("LATER", "PORTAL_REFUSED")
        for value in (*copy.REASON[reason], *scopy.REASON[reason], f'"{reason}"')
    ]
    for address, text in _everything_a_student_can_read(case, page).items():
        found = [word for word in (*SENTINELS, *untold) if word.lower() in text.lower()]
        assert not found, (address, found)

    screen = see(url(case))
    assert screen.answers == {"SP212": "done", "SP202": "done", "SP203": "no"}
    assert copy.reason_label("FULL", "en") in screen.changes["SP203"].text()
    thread = [node.text() for node in screen.id("ttrThread").all(class_="talk-words")]
    assert thread == [
        "My own words",
        "A question for you",
        "My reply",
        "Still wrong",
        "From the department",
    ]
    # Whoever wrote is the advisor, the department or the student, and nothing closer.
    authors = {node.all("b")[0].text() for node in screen.id("ttrThread").all(class_="talk-by")}
    assert authors == {copy.author_label(k, "en") for k in ("STUDENT", "ADVISOR", "DEPARTMENT")}


def test_a_mark_made_while_the_advisor_works_changes_nothing_a_student_can_read():
    """Not only its reason: no count, no headline, no badge, no week."""
    case, people = request_in("being corrected")
    page, _body = support.plan("SP211")
    # Whoever makes a mark has signed in.
    support.client_of(people.advisor)

    def read() -> dict[str, str]:
        token = r'(name="csrfmiddlewaretoken" value=")[^"]+'
        everything = _everything_a_student_can_read(case, page)
        return {name: re.sub(token, r"\1", text) for name, text in everything.items()}

    read()  # The first visit makes it read.
    before = read()
    for answer in ("DONE", "NOT_POSSIBLE:OTHER", ""):
        mark(case, people.advisor, answer)
    support.client_of(people.advisor).get(reverse("staff_timetable_request", args=[case.reference]))
    after = read()
    assert [name for name in before if before[name] != after[name]] == []


# ── what people typed ────────────────────────────────────────────

NASTY = "<script>alert(\"1\")</script> & 'x' </textarea>\u200f\u202eend"


@pytest.mark.parametrize("language", LANGUAGES)
def test_names_labels_and_messages_are_shown_as_text(language):
    people = begin()
    label = "M<b>\"'&"
    Course.objects.filter(course_code="SP211").update(description=NASTY)
    ProgrammeRequirement.objects.filter(course_code="SP211").update(course_name=NASTY)
    TermSection.objects.filter(course_key="SP211", section="M2").delete()
    TermSection.objects.filter(course_key="SP211").update(course_name=NASTY, section=label)
    case = support.sent_request("SP211", note=f"{NASTY}\n\nlast line")
    by_staff(staff_service.ask, case, people.advisor, message=f"{NASTY}\nand this")
    assert case.changes.get().course_name == NASTY and case.changes.get().to_section == label

    refused = press(case, "reply", NASTY + "x" * 1000, language)
    for screen in (see(url(case), language), refused):
        assert "<script>alert" not in screen.html
        # A label can hold the mark that makes words bold, and nothing here is bold by it.
        assert "M<b>" not in screen.html
        row = screen.changes["SP211"]
        (name,) = row.all(class_="rq-name")
        assert name.text() == NASTY and name.attrs["dir"] == "auto"
        assert f"SP211 {label}" in [node.text() for node in row.all("bdi", dir="ltr")]
        written = screen.id("ttrThread").all(class_="talk-words")
        assert [node.text() for node in written] == [f"{NASTY}\n\nlast line", f"{NASTY}\nand this"]
        assert {node.attrs["dir"] for node in written} == {"auto"}
        drawn = json.loads("".join(map(str, screen.id("ttrWeek").children)))
        assert {(c["name"], c["section"]) for c in drawn if c["code"] == "SP211"} == {
            (NASTY, label)
        }
    typed = "".join(map(str, refused.id("ttrReply").children))
    assert typed == NASTY + "x" * 1000
