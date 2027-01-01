"""The staff list of timetable requests and the sidebar beside every page, through the real URLs.

The list: who may open it and what each person finds on it; its tabs, search, filter and
pages; what a row and an empty tab say, in both languages; what it costs in queries. The
sidebar: the staff count and link, the student's count, and a count that fails.

Who sees which request and which tab it belongs to are rules of the service, tested in
`test_timetable_request_staff`. Here the rows are mostly made by hand; where the live checks
matter the request is built by the real solver and sent by the real service.
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client, RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from core.models import (
    Student,
    TermSection,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestEvent,
)
from core.services import student_otp
from core.services import timetable_request as requests
from core.services import timetable_request_checks as checks
from core.services import timetable_request_copy as copy
from core.services import timetable_request_staff as service
from core.services import timetable_request_staff_copy as scopy
from core.services.credit_policy import EXPECTED_GRADUATE_STATUS
from core.sidebar_context import get_sidebar_context
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

pytestmark = pytest.mark.django_db

LIST = "/ops/timetable-requests/"
#: A staff page and a student page that have nothing to do with requests: the sidebar alone.
STAFF_PAGE = "/profile/"
STUDENT_PAGE = "/student/courses/"
T = scopy.strings("en")
TA = scopy.strings("ar")
LANGUAGES = ("en", "ar")
#: Every query of the feature names one of its tables.
TABLE = "timetable_request"


@pytest.fixture(autouse=True)
def _switched_on(settings, monkeypatch):
    tr.switch_on(settings)
    tr.moving_clock(monkeypatch)


@pytest.fixture
def people():
    """The made-up plan, its two students (each with an advisor of their own) and the staff."""
    sp.build_world()
    return tr.make_people()


# ── rows made by hand ────────────────────────────────────────────


def student(sid: int, *, advisor_id: str = tr.ADVISOR, **fields) -> None:
    sp.add_student(sid)
    Student.objects.filter(student_id=sid).update(advisor_id=advisor_id, **fields)


def request_row(
    sid: int = sp.SID,
    *,
    status: str = "SUBMITTED",
    term: str = "1",
    told: str = "",
    **fields,
) -> TimetableRequest:
    """A request with one course to register, as cheap as a row can be."""
    if status == "CLOSED":
        fields.setdefault("close_reason", "CONFIRMED")
    case = TimetableRequest.objects.create(
        student_id=sid,
        academic_year="1448",
        term=term,
        status=status,
        held_kind="REGISTERED",
        **fields,
    )
    TimetableRequestChange.objects.create(
        case=case,
        position=1,
        kind="ADD",
        course_code="SP211",
        to_section="M1",
        credits=3,
        told_answer=told,
    )
    return case


def real_request() -> TimetableRequest:
    """Sent by the student: register SP211 and SP212, and move SP202 to make room."""
    return tr.sent_request("SP211", "SP212", any_section=["SP202"])


def age(case: TimetableRequest, days: int) -> None:
    TimetableRequest.objects.filter(pk=case.pk).update(
        created_at=timezone.now() - timedelta(days=days)
    )


# ── reading the page ─────────────────────────────────────────────


def page(client: Client, language: str = "en", url: str = LIST, **query) -> str:
    response = client.get(url, query, headers={"accept-language": language})
    assert response.status_code == 200, response.status_code
    html = response.content.decode()
    assert f'<html lang="{language}"' in html
    return html


def rows(html: str) -> dict[str, str]:
    """Each row of the list by its reference, in the order shown."""
    found = {}
    for row in re.findall(r'<tr role="row" data-ref="TTR-[\d-]+">.*?</tr>', html, re.S):
        found[re.search(r'href="/ops/timetable-requests/(TTR-[\d-]+)/"', row)[1]] = row
    return found


def cells(row: str) -> list[str]:
    """Changes, hours, checks, sent, status."""
    return re.findall(r'<td role="cell"[^>]*>(.*?)</td>', row, re.S)


def words(markup: str) -> str:
    """What the markup reads as."""
    return " ".join(
        re.sub(r"<[^>]+>", " ", re.sub(r"<svg.*?</svg>", "", markup, flags=re.S)).split()
    )


def said(markup: object) -> str:
    """A sentence of the deck as `words` reads it off a page."""
    return words(str(markup))


def hours_of(cell: str) -> list[str]:
    """The hours now and the hours after, each in an isolate of its own."""
    return re.findall(r'<bdi dir="ltr"(?: class="rq-desk")?>(\d+)</bdi>', cell)


def tags(row: str) -> set[str]:
    return set(re.findall(r'data-tag="(\w+)"', row))


def state(cell: str) -> str:
    """The colour of the dot beside what a cell says: "done", "look", "none" for a grey one, and ''
    for a word without a dot."""
    found = re.search(r'class="pill-status ([^"]*)"', cell)
    if not found:
        return ""
    return {"pill-g": "done", "pill-a": "look"}.get(found[1].strip(), "none")


def ticked(html: str) -> dict[str, tuple[str, bool]]:
    """What can be ticked over the list: what it says, and whether it is on."""
    found = re.findall(r'<label class="tick" data-tick="(\w+)">(.*?)</label>', html, re.S)
    return {key: (words(label), " checked" in label) for key, label in found}


def tab_counts(html: str) -> dict[str, int]:
    found = re.findall(
        r'id="ttrTab-(\w+)">[^<]*<span class="ux-tab-count"><bdi dir="ltr">(\d+)', html
    )
    return {key: int(count) for key, count in found}


def current_tabs(html: str) -> list[str]:
    return re.findall(r'aria-current="page" id="ttrTab-(\w+)"', html)


def empty_line(html: str) -> str:
    found = re.search(r'id="ttrEmpty">(.*?)</p>', html, re.S)
    return words(found[1]) if found else ""


def nav_link(html: str, href: str = LIST) -> str:
    """The sidebar's link to ``href``, or ''."""
    found = re.search(rf'<a class="nav-a [^"]*\bnav-link[^"]*" href="{href}".*?</a>', html, re.S)
    return found[0] if found else ""


def badge(link: str) -> int | None:
    found = re.search(r'<span class="nav-badge" aria-hidden="true">(\d+)</span>', link)
    return int(found[1]) if found else None


def feature_queries(captured: CaptureQueriesContext) -> list[str]:
    return [q["sql"] for q in captured if TABLE in q["sql"]]


# ── who gets in ──────────────────────────────────────────────────


def test_only_signed_in_staff_may_open_the_list(people):
    case = request_row()
    anonymous = Client().get(LIST)
    assert anonymous.status_code == 302 and anonymous["Location"].startswith(reverse("login"))
    for client in (sp.student_client(), tr.client_of(people.committee)):
        response = client.get(LIST)
        assert response.status_code == 403
        assert case.reference.encode() not in response.content


def test_the_list_is_only_read_never_cached_and_changes_nothing(people):
    case = real_request()
    before = TimetableRequest.objects.filter(pk=case.pk).values().get()
    events = TimetableRequestEvent.objects.count()
    client = tr.client_of(people.advisor)

    response = client.get(LIST)

    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    assert client.post(LIST).status_code == 405
    assert TimetableRequest.objects.filter(pk=case.pk).values().get() == before
    assert TimetableRequestEvent.objects.count() == events


@pytest.mark.parametrize("language", LANGUAGES)
def test_switched_off_there_is_no_list_no_link_and_no_query(people, settings, language):
    case = request_row(last_student_visible_at=timezone.now())
    settings.TIMETABLE_REQUESTS_ENABLED = False
    deck = scopy.strings(language)
    for user in (people.advisor, people.department, people.admin):
        client = tr.client_of(user)
        with CaptureQueriesContext(connection) as captured:
            response = client.get(LIST, headers={"accept-language": language})
            other = page(client, language, STAFF_PAGE)
        html = response.content.decode()
        assert response.status_code == 404
        # In the app's own shell.
        assert 'id="appSidebar"' in html and str(escape(deck["unavailable_body"])) in html
        assert case.reference not in html
        # (The language switcher posts the address back, so links are looked for, not text.)
        assert f'href="{LIST}' not in html + other
        assert not feature_queries(captured)
    client = sp.student_client()
    with CaptureQueriesContext(connection) as captured:
        html = page(client, language, STUDENT_PAGE)
    assert badge(nav_link(html, reverse("student_timetable_start"))) is None
    assert not feature_queries(captured)


def test_stopping_the_sending_leaves_the_work_on_the_list(people, settings):
    case = request_row()
    settings.TIMETABLE_REQUESTS_ACCEPTING = False
    settings.TIMETABLE_REQUESTS_PROGRAMMES = ("ZZZ",)
    html = page(tr.client_of(people.advisor))
    assert list(rows(html)) == [case.reference] and badge(nav_link(html)) == 1


@pytest.mark.parametrize(
    ("who", "sees"),
    [
        ("advisor", {"mine"}),
        ("other", {"theirs"}),
        ("department", {"mine", "theirs"}),
        ("elsewhere", set()),
        ("admin", {"mine", "theirs"}),
    ],
)
def test_the_list_holds_and_finds_only_what_this_person_may_see(people, who, sees):
    cases = {"mine": request_row(sp.SID), "theirs": request_row(sp.OTHER_SID)}
    client = tr.client_of(getattr(people, who))
    html = page(client, tab="all")
    assert set(rows(html)) == {cases[name].reference for name in sees}
    assert tab_counts(html)["all"] == len(sees)
    for name, case in cases.items():
        expected = [case.reference] if name in sees else []
        for wanted in (case.reference, str(case.student_id), f"SAMPLE {case.student_id}"):
            assert list(rows(page(client, tab="all", q=wanted))) == expected, (who, wanted)


# ── tabs, search, filter, pages ──────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_four_tabs_count_their_requests_and_mark_the_current_one(people, language):
    cases = {
        "action": request_row(term="1"),
        "others": request_row(term="2", status="NEEDS_INFORMATION"),
        "finished": request_row(term="3", status="WITHDRAWN"),
    }
    client = tr.client_of(people.advisor)
    deck = scopy.strings(language)
    for tab in service.TABS:
        html = page(client, language, tab=tab)
        assert tab_counts(html) == {"action": 1, "others": 1, "finished": 1, "all": 3}
        assert current_tabs(html) == [tab]
        for key in service.TABS:
            assert re.search(rf'id="ttrTab-{key}">{escape(deck[f"tab_{key}"])}<', html)
        wanted = {one.reference for one in cases.values()} if tab == "all" else None
        assert set(rows(html)) == (wanted or {cases[tab].reference})
        # Once it is over the column says what came of it, not what the checks say.
        column = {"finished": "col_answer", "all": "col_result"}.get(tab, "col_checks")
        assert f'<th scope="col" role="columnheader">{deck[column]}</th>' in html
        # The order of the two working tabs is explained behind the sign beside the title.
        assert (str(escape(deck["list_foot"])) in html) == (tab in ("action", "others"))


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_department_also_has_the_two_that_are_open_in_one_tab(people, language):
    """What the page that adds the requests up counts, and what its links open."""
    waits = request_row(sp.SID, status="FORWARDED")
    advised = request_row(sp.OTHER_SID)
    over = request_row(sp.SID, term="2", status="FINISHED", told="DONE")
    deck = scopy.strings(language)
    counts = {"action": 1, "others": 1, "open": 2, "finished": 1, "all": 3}
    for user in (people.department, people.admin):
        client = tr.client_of(user)
        html = page(client, language, tab="open")
        assert tab_counts(html) == counts and list(counts) == list(service.DEPARTMENT_TABS)
        assert current_tabs(html) == ["open"] and words(deck["tab_open"]) in words(html)
        assert list(rows(html)) == [waits.reference, advised.reference]
        assert str(escape(deck["list_foot"])) in html and deck["col_checks"] in html
        assert current_tabs(page(client, language)) == ["action"]
        assert over.reference not in html
    # An advisor has no such tab: they do not read of students others advise.
    assert current_tabs(page(tr.client_of(people.advisor), language, tab="open")) == ["action"]


@pytest.mark.parametrize("tab", ["", "ACTION", "Finished", " all", "nonsense", "all\x00"])
def test_an_unknown_tab_is_the_first(people, tab):
    waiting = request_row(term="1")
    request_row(term="2", status="WITHDRAWN")
    html = page(tr.client_of(people.advisor), tab=tab)
    assert current_tabs(html) == ["action"] and list(rows(html)) == [waiting.reference]


def test_search_and_filter_narrow_together_and_every_tab_follows(people):
    """A name shared by two students, one of them in their final term."""
    student(4777101, name="NOUR ALPHA", status=EXPECTED_GRADUATE_STATUS)
    student(4777102, name="NOUR BETA")
    student(4777103, name="SOMEONE ELSE", status=EXPECTED_GRADUATE_STATUS)
    first = request_row(4777101)
    second = request_row(4777102, status="WITHDRAWN")
    third = request_row(4777103)
    client = tr.client_of(people.advisor)

    def found(**query) -> tuple[set[str], dict[str, int]]:
        html = page(client, tab="all", **query)
        return set(rows(html)), tab_counts(html)

    assert found(q="nour") == (
        {first.reference, second.reference},
        {"action": 1, "others": 0, "finished": 1, "all": 2},
    )
    assert found(final="1") == (
        {first.reference, third.reference},
        {"action": 2, "others": 0, "finished": 0, "all": 2},
    )
    assert found(q="nour", final="1") == (
        {first.reference},
        {"action": 1, "others": 0, "finished": 0, "all": 1},
    )

    html = page(client, tab="all", q="nour", final="1")
    for key in service.TABS:
        assert f'href="?tab={key}&amp;q=nour&amp;final=1"' in html
    # The form keeps the tab, and shows what it is narrowed by.
    assert 'name="tab" value="all"' in html and 'value="nour"' in html
    assert ticked(html) == {"final": (T["filter_final"], True)}
    assert re.search(rf'<a [^>]*href="\?tab=all"[^>]*>{T["filter_clear"]}</a>', html)
    assert T["filter_clear"] not in page(client, tab="all")


def test_a_page_holds_twenty_and_its_links_keep_tab_search_and_filter(people):
    made = []
    for n in range(41):
        sid = 4777100 + n
        student(sid, status=EXPECTED_GRADUATE_STATUS)
        made.append(request_row(sid, status="WITHDRAWN"))
    client = tr.client_of(people.advisor)
    query = {"tab": "finished", "q": "sample", "final": "1"}
    kept = "?tab=finished&amp;q=sample&amp;final=1&amp;page="

    pages = [page(client, **query, page=number) for number in (1, 2, 3)]

    assert [len(rows(html)) for html in pages] == [20, 20, 1]
    assert len({ref for html in pages for ref in rows(html)}) == 41
    assert tab_counts(pages[1])["finished"] == 41
    assert f'href="{kept}2" rel="next"' in pages[0] and 'rel="prev"' not in pages[0]
    assert f'href="{kept}1" rel="prev"' in pages[1] and f'href="{kept}3" rel="next"' in pages[1]
    assert 'rel="next"' not in pages[2]
    assert said(scopy.text("page_of", "en", page=2, pages=3)) in words(pages[1])
    # A page that is not a number is the first; one that is not there never breaks the list.
    for odd in ("", "abc", "1.5", "0", "-1", "999", "9" * 5000, "\x00"):
        assert rows(page(client, **query, page=odd)), odd
    assert list(rows(page(client, **query, page="abc"))) == list(rows(pages[0]))
    assert list(rows(page(client, **query, page="999"))) == list(rows(pages[2]))


@pytest.mark.parametrize(
    "typed",
    [
        "{reference}",
        "  {lower}  ",
        "{sid}",
        "PLE 4777",
        "sample {sid}",
    ],
)
def test_a_request_is_found_by_reference_student_number_or_part_of_a_name(people, typed):
    case = request_row(sp.SID)
    request_row(sp.OTHER_SID)
    wanted = typed.format(reference=case.reference, lower=case.reference.lower(), sid=sp.SID)
    found = set(rows(page(tr.client_of(people.admin), tab="all", q=wanted)))
    assert case.reference in found
    assert len(found) == (2 if typed == "PLE 4777" else 1)


@pytest.mark.parametrize(
    "form",
    [
        "ttr {year} {number}",
        "TTR-{year}-{number}",
        "ttr{year}-000{number}",
        " Ttr {year}- {number} ",
    ],
)
def test_a_reference_is_found_as_people_type_it(people, form):
    case, other = request_row(term="1"), request_row(term="2")
    _, year, number = case.reference.split("-")
    wanted = form.format(year=year, number=int(number))
    assert list(rows(page(tr.client_of(people.advisor), q=wanted))) == [case.reference]
    assert other.reference != case.reference


def test_numbers_typed_with_arabic_digits_are_the_same_numbers(people):
    case = request_row()
    client = tr.client_of(people.advisor)
    for wanted in (str(sp.SID), case.reference):
        arabic = "".join(chr(0x660 + int(c)) if c.isdigit() else c for c in wanted)
        assert arabic != wanted
        assert list(rows(page(client, q=arabic))) == [case.reference]


@pytest.mark.parametrize(
    "typed",
    [
        "9" * 40,
        "2147483648",
        "4999999",  # nobody's number
        "%",
        "_",
        "'\"",
        "\\",
        "x" * 500,
        "TTR-2026-" + "9" * 80,
        "²³",
        chr(0x660 + 4) * 40,  # Arabic digits
    ],
)
def test_odd_search_text_finds_nothing_and_breaks_nothing(people, typed):
    request_row()
    client = tr.client_of(people.admin)
    with CaptureQueriesContext(connection) as captured:
        html = page(client, tab="all", q=typed)
    assert not rows(html) and empty_line(html) == T["empty_filtered"]
    assert tab_counts(html) == dict.fromkeys(service.DEPARTMENT_TABS, 0)
    if typed.isascii() and typed.isdigit() and int(typed) > 2**31:
        # PostgreSQL refuses to compare its column with a number it cannot hold.
        assert not [sql for sql in feature_queries(captured) if typed in sql]


@pytest.mark.parametrize("typed", ["%", "_"])
def test_percent_and_underscore_are_searched_as_themselves(people, typed):
    student(4777101, name=f"ODD{typed}NAME")
    odd = request_row(4777101)
    request_row(sp.SID)
    assert list(rows(page(tr.client_of(people.advisor), q=typed))) == [odd.reference]


def test_nothing_but_spaces_and_nul_is_no_search_and_long_text_is_cut(people):
    case = request_row()
    client = tr.client_of(people.advisor)
    for blank in ("   ", "\x00\x00", " \x00 "):
        html = page(client, q=blank)
        assert list(rows(html)) == [case.reference] and T["filter_clear"] not in html
    assert list(rows(page(client, q=f"SAM\x00PLE {sp.SID}"))) == [case.reference]
    assert f'value="{"y" * 100}"' in page(client, q="y" * 500)


def test_what_was_typed_and_what_a_name_holds_are_escaped(people):
    bad = '<img src=x>"'
    Student.objects.filter(student_id=sp.SID).update(name=bad)
    case = request_row(status="IN_REVIEW", handled_by=people.advisor, handled_advisor_id=tr.ADVISOR)
    people.advisor.first_name = "<i>Mal</i>"
    people.advisor.save()
    html = page(tr.client_of(people.admin), tab="all", q=bad)
    assert list(rows(html)) == [case.reference]
    assert "<img src=x>" not in html and "<i>Mal</i>" not in html
    assert f'<span dir="auto">{escape(bad)}</span>' in html
    assert f'value="{escape(bad)}"' in html and "&lt;i&gt;Mal&lt;/i&gt;" in html


# ── a row ────────────────────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_row_says_who_what_how_many_hours_and_that_nothing_stands_in_the_way(people, language):
    case = real_request()
    deck = scopy.strings(language)
    html = page(tr.client_of(people.advisor), language)
    row = rows(html)[case.reference]
    changes, hours, check, sent, status = cells(row)
    # The registrar's capitals are for the eye written like other names.
    assert f'<span dir="auto">Sample {sp.SID}</span>' in row
    assert f'<bdi dir="ltr">{sp.SID}</bdi> · <bdi dir="ltr">{sp.PROGRAM}</bdi>' in row
    section = case.changes.get(course_code="SP211").to_section
    # Of a change of section, the one they want: the one they leave is in the request.
    asked = re.findall(r'data-kd="(\w+)".*?<bdi dir="ltr">(.*?)</bdi>', changes, re.S)
    assert [(kind, words(what)) for kind, what in asked] == [
        ("add", f"SP211 {section}"),
        ("add", "SP212 M1"),
        ("chg", "SP202 M2"),
    ]
    # The kind is in words as well, for whoever does not see the icon.
    for kind, count in (("ADD", 2), ("CHANGE", 1)):
        assert changes.count(f">{escape(copy.kind_label(kind, language))}: </span>") == count
    assert hours_of(hours) == ["8", "14"]
    assert words(hours).startswith(f"8 {deck['hours_to']} 14")
    assert words(check) == deck["all_clear"] and state(check) == "done"
    today = timezone.localdate().isoformat()
    assert f'<time datetime="{today}"' in sent
    assert words(sent) == scopy.ago_text(0, language).capitalize()
    # Everything on this tab waits on the reader. That it is new besides is only heard.
    assert words(status) == scopy.status_label("SUBMITTED", language)
    assert "visually-hidden" in status and state(status) == ""
    assert tags(row) == set()


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_row_says_how_long_ago_it_was_sent(people, language):
    case = request_row()
    client = tr.client_of(people.advisor)
    for days in (1, 2, 5, 12):
        age(case, days)
        sent = cells(rows(page(client, language))[case.reference])[3]
        late = f" {scopy.strings(language)['late']}" if days > 2 else ""
        assert words(sent) == scopy.ago_text(days, language).capitalize() + late


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_row_of_another_term_than_the_page_says_which(people, language):
    """The page is headed by the term being planned; an open request for the term before it
    stays on the list when the planning moves on."""
    of_this, of_another = request_row(), request_row(term="2")
    html = page(tr.client_of(people.advisor), language)
    heading, another = (said(copy.term_text("1448", term, language)) for term in "12")

    assert f'<span class="ph-chip">{copy.term_text("1448", "1", language)}</span>' in html
    sent = {reference: words(cells(row)[3]) for reference, row in rows(html).items()}
    assert sent[of_another.reference].endswith(another)
    assert heading not in sent[of_this.reference]


@pytest.mark.parametrize("language", LANGUAGES)
def test_an_open_row_says_how_many_things_there_are_to_look_at(people, language):
    """Which they are is told where the request opens. Only seats are named: they are the one
    thing somebody else has to give."""
    case = real_request()
    client = tr.client_of(people.advisor)

    def check() -> str:
        return cells(rows(page(client, language))[case.reference])[2]

    TermSection.objects.filter(course_key="SP212").update(
        available_capacity=20, registered_count=20
    )
    assert words(check()) == scopy.seats_short_text(1, language) and state(check()) == "look"
    TermSection.objects.filter(course_key="SP211").delete()
    assert len(checks.check(case).problems) == 2
    assert words(check()) == said(scopy.text("to_check", language, n=copy.bdi(2)))
    assert state(check()) == "look"


def test_a_course_whose_times_are_not_on_file_is_not_called_all_clear(people):
    case = real_request()
    TermSection.objects.get(course_key="SP203").meetings.all().delete()
    check = cells(rows(page(tr.client_of(people.advisor)))[case.reference])[2]
    assert (words(check), state(check)) == ("1 to check", "look")


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_finished_row_counts_the_changes_made_and_the_hours_they_left(people, language):
    """Of 8 hours registered and 14 asked for, the student got 11: SP212 was full."""
    case = real_request()
    assert case.facts["hours"] == 14
    tr.finish(
        case, people.advisor, SP211="DONE", SP212="NOT_POSSIBLE:FULL", SP202="NOT_POSSIBLE:LATER"
    )
    # A registration imported later changes nothing about what a finished row says.
    sp.hold(TermSection.objects.get(course_key="SP211", section="M1"))
    client = tr.client_of(people.advisor)
    cell = cells(rows(page(client, language, tab="finished"))[case.reference])
    assert words(cell[2]) == said(scopy.text("done_of", language, done=1, all=3))
    assert hours_of(cell[1]) == ["8", "11"]
    assert words(cell[4]) == scopy.status_label("FINISHED", language)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_change_that_is_not_possible_is_struck_out_on_its_row(people, language):
    """The hours beside it are without it: by the marks while the request is open, and by what the
    student was told once it is over."""
    case = real_request()
    client, advisor = tr.client_of(people.advisor), tr.staff(people.advisor)
    note = scopy.strings(language)["not_possible"]

    def struck(tab: str) -> list[str]:
        chips = cells(rows(page(client, language, tab=tab))[case.reference])[0]
        found = []
        for chip in re.findall(r"<li.*?</li>", chips, re.S):
            # Said in words too, to whoever does not see the line or cannot hover.
            assert (
                ('data-off="true"' in chip) == (f"({note})" in chip) == (f'title="{note}"' in chip)
            )
            if "data-off" in chip:
                found += re.findall(r'<bdi dir="ltr"><b>(\w+)</b>', chip)
        return found

    def mark(**answers: str) -> None:
        case.refresh_from_db()
        service.save(advisor, case.reference, version=case.version, marks=tr.marks(case, **answers))

    assert struck("action") == []
    mark(SP212="NOT_POSSIBLE:FULL")
    assert struck("action") == struck("all") == ["SP212"]
    # One the student was never told of is no answer of a request they withdrew.
    TimetableRequest.objects.filter(pk=case.pk).update(status="WITHDRAWN")
    assert struck("finished") == []
    TimetableRequest.objects.filter(pk=case.pk).update(status="IN_REVIEW")
    tr.finish(case, people.advisor, SP211="DONE", SP202="DONE")
    assert struck("finished") == ["SP212"]
    # Opened again, it is by the marks as they are now.
    service.change_answers(advisor, case.reference, version=case.version)
    mark(SP212="DONE", SP211="NOT_POSSIBLE:LATER")
    assert struck("action") == ["SP211"]


def test_an_expected_course_is_not_among_the_hours_registered_then(people):
    held = [{"credits": 3, "registered": True}, {"credits": 4, "registered": False}]
    case = request_row(status="CLOSED", held={"courses": held}, facts={"hours": 9})
    hours = cells(rows(page(tr.client_of(people.advisor), tab="all"))[case.reference])[1]
    assert hours_of(hours) == ["3", "9"]


def test_a_withdrawn_request_has_the_hours_that_were_asked_for(people):
    """Answered once, opened again and then withdrawn: no answer counts any more."""
    case = request_row(
        status="WITHDRAWN",
        asked={"courses": [{"code": "SP211", "credits": 3}]},
        facts={"hours": 3},
    )
    case.changes.update(told_answer="NOT_POSSIBLE", told_reason="FULL")
    hours = cells(rows(page(tr.client_of(people.advisor), tab="all"))[case.reference])[1]
    assert hours_of(hours) == ["0", "3"]


def test_a_row_is_done_only_by_what_the_student_was_told(people):
    none_done = request_row(term="1", status="CLOSED", told="")
    none_done.changes.update(answer="DONE")  # marked, never told
    refused = request_row(term="2", status="FINISHED")
    refused.changes.update(told_answer="NOT_POSSIBLE", told_reason="FULL")
    withdrawn = request_row(term="3", status="WITHDRAWN", told="DONE")
    # Marked, and not yet finished: the student has been told nothing.
    working = request_row(term="4", status="IN_REVIEW")
    working.changes.update(answer="DONE")
    html = page(tr.client_of(people.advisor), tab="all")
    check = {reference: cells(row)[2] for reference, row in rows(html).items()}
    assert words(check[none_done.reference]) == "—"
    assert words(check[withdrawn.reference]) == "—"
    assert words(check[refused.reference]) == said(scopy.text("done_of", "en", done=0, all=1))
    assert state(check[refused.reference]) == "none"
    assert words(check[working.reference]) == T["all_marked"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_row_with_an_answer_to_every_change_is_not_called_clear(people, language):
    """Clear is what can be registered now. Of these nothing is left to register, so the numbers
    of the requests that are ready do not hold them either."""
    deck = scopy.strings(language)
    case = real_request()
    client = tr.client_of(people.advisor)

    def verdict() -> tuple[str, bool]:
        cell = cells(rows(page(client, language))[case.reference])[2]
        return words(cell), bool(state(cell))

    def mark(**answers: str) -> None:
        case.refresh_from_db()
        advisor = tr.staff(people.advisor)
        service.save(advisor, case.reference, version=case.version, marks=tr.marks(case, **answers))

    assert verdict() == (deck["all_clear"], True)
    # Some of them: the checks speak for what is left.
    mark(SP211="DONE", SP212="NOT_POSSIBLE:FULL")
    assert verdict() == (deck["all_clear"], True)
    mark(SP211="DONE", SP212="NOT_POSSIBLE:FULL", SP202="DONE")
    # Neither a tick nor a warning.
    assert verdict() == (deck["all_marked"], False)
    tr.finish(case, people.advisor, SP211="DONE", SP212="NOT_POSSIBLE:FULL", SP202="DONE")
    requests.reopen(
        student_id=sp.SID, reference=case.reference, version=case.version, body="It is not there"
    )
    # That it was sent back is said once, beside its state.
    assert verdict() == ("—", False)
    assert tags(rows(page(client, language))[case.reference]) == {"sent_back"}
    # The advisor takes one answer back, to do it again.
    case.refresh_from_db()
    TimetableRequestChange.objects.filter(case=case, course_code="SP211").update(answer="")
    assert verdict() == (deck["all_clear"], True)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_row_names_who_handles_it_when_that_is_somebody_else(people, language):
    case = real_request()
    service.save(
        tr.staff(people.advisor),
        case.reference,
        version=case.version,
        marks=tr.marks(case, SP211="DONE"),
    )
    name = people.advisor.get_full_name()
    by = said(scopy.text("handled_by", language, name=scopy.person(name)))

    own = cells(rows(page(tr.client_of(people.advisor), language))[case.reference])[4]
    assert words(own) == scopy.status_label("IN_REVIEW", language, mine=True)

    seen = cells(rows(page(tr.client_of(people.admin), language, tab="all"))[case.reference])[4]
    assert words(seen) == f"{scopy.status_label('IN_REVIEW', language)} {by}"
    # An Arabic name reads from its own side in an English row, and may break in two lines.
    assert f"<bdi>{name}</bdi>" in seen


@pytest.mark.parametrize(("status", "named"), [("NEEDS_INFORMATION", True), ("FORWARDED", False)])
def test_a_request_that_waits_says_who_has_it_unless_that_is_the_department(people, status, named):
    case = request_row(
        status=status,
        handled_by=people.advisor,
        handled_by_username=people.advisor.username,
        handled_advisor_id=tr.ADVISOR,
    )
    row = rows(page(tr.client_of(people.admin), tab="all"))[case.reference]
    assert (people.advisor.get_full_name() in cells(row)[4]) == named


def test_a_row_does_not_name_a_handler_who_can_no_longer_act_on_it(people):
    """The request is nobody's, and waits on whoever reads the list."""
    case = request_row(
        status="IN_REVIEW",
        handled_by=people.other,
        handled_by_username=people.other.username,
        handled_advisor_id=tr.OTHER_ADVISOR,
    )
    people.other.is_active = False
    people.other.save()
    row = rows(page(tr.client_of(people.advisor)))[case.reference]
    assert people.other.get_full_name() not in cells(row)[4]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_tags_say_final_term_sent_back_and_wrote_since_in_words(people, language):
    deck = scopy.strings(language)
    before, after = timezone.now() - timedelta(hours=1), timezone.now()
    Student.objects.filter(student_id=sp.SID).update(status=EXPECTED_GRADUATE_STATUS)
    # Sending it back is itself writing; only a later message is "wrote since".
    back = request_row(
        term="1", reopened_at=after, last_student_activity_at=after, last_staff_action_at=before
    )
    wrote = request_row(term="2", last_staff_action_at=before, last_student_activity_at=after)
    both = request_row(
        term="3", reopened_at=before, last_staff_action_at=before, last_student_activity_at=after
    )
    answered = request_row(term="4", last_student_activity_at=before, last_staff_action_at=after)
    unread_by_staff = request_row(term="5", last_student_activity_at=after)
    over = request_row(
        term="6",
        status="CLOSED",
        reopened_at=before,
        last_staff_action_at=before,
        last_student_activity_at=after,
    )

    found = rows(page(tr.client_of(people.advisor), language, tab="all"))

    expected = {
        back: {"final_term", "sent_back"},
        wrote: {"final_term", "wrote"},
        both: {"final_term", "sent_back", "wrote"},
        answered: {"final_term"},
        unread_by_staff: {"final_term"},
        over: {"final_term"},
    }
    for case, wanted in expected.items():
        assert tags(found[case.reference]) == wanted, case.term
    for key, label in (
        ("final_term", "final_term"),
        ("sent_back", "sent_back_tag"),
        ("wrote", "wrote"),
    ):
        assert f'data-tag="{key}">{escape(deck[label])}</span>' in found[both.reference]


def test_only_the_department_is_told_a_student_has_no_advisor_account(people):
    Student.objects.filter(student_id=sp.SID).update(advisor_id="Dr. Nobody")
    waiting = request_row(term="1")
    over = request_row(term="2", status="WITHDRAWN")
    routed = request_row(sp.OTHER_SID)
    for user in (people.department, people.admin):
        found = rows(page(tr.client_of(user), tab="all"))
        assert tags(found[waiting.reference]) == {"unrouted"}
        assert not tags(found[over.reference]) and not tags(found[routed.reference])
        assert T["unrouted"] in found[waiting.reference]


def test_a_student_with_no_record_or_no_name_still_has_a_row(people):
    Student.objects.filter(student_id=sp.SID).update(name="")
    nameless = request_row(sp.SID)
    gone = request_row(4777999, program_at_submission="OLDPLAN")
    found = rows(page(tr.client_of(people.admin), tab="all"))
    for case in (nameless, gone):
        assert f">{T['unknown_student']}</a>" in found[case.reference]
    assert '<bdi dir="ltr">OLDPLAN</bdi>' in found[gone.reference]


# ── an empty tab, and the two languages ──────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_an_empty_tab_says_why(people, language):
    client = tr.client_of(people.advisor)
    deck = scopy.strings(language)
    for tab in service.TABS:
        html = page(client, language, tab=tab)
        assert empty_line(html) == deck[f"empty_{tab}"]
        assert 'id="ttrUnreachable"' not in html and 'id="ttrList"' not in html
        # Nothing is added up, and nobody is told that some are late.
        assert ticked(html) == {"final": (deck["filter_final"], False)}
    html = page(tr.client_of(people.department), language, tab="open")
    assert empty_line(html) == deck["empty_open"]
    for narrowed in ({"q": "nobody"}, {"final": "1"}):
        assert empty_line(page(client, language, **narrowed)) == deck["empty_filtered"]


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    ("role", "key"),
    [
        ("ADVISOR", "empty_NO_ADVISOR_ID"),
        ("GENERAL_ACADEMIC_ADVISOR", "empty_NO_DEPARTMENTS"),
    ],
)
def test_an_account_no_request_can_reach_is_told_why(people, role, key, language):
    request_row()
    html = page(tr.client_of(tr.staff_user("ttr-unset", role)), language)
    notice = re.search(r'id="ttrUnreachable" role="status">(.*?)</div>', html, re.S)
    assert words(notice[1]) == words(str(escape(scopy.strings(language)[key])))
    assert not rows(html) and badge(nav_link(html)) is None


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_list_is_whole_in_one_language(people, language):
    """Names, what was typed, codes and numbers aside, not a word of the other language."""
    case = real_request()
    TermSection.objects.filter(course_key__in=["SP211", "SP212"]).delete()
    Student.objects.filter(student_id=sp.SID).update(status=EXPECTED_GRADUATE_STATUS)
    over = request_row(sp.SID, term="2", status="FINISHED", told="DONE")
    age(over, 5)
    TimetableRequest.objects.filter(pk=case.pk).update(
        status="IN_REVIEW", handled_by=people.other, handled_advisor_id=tr.ADVISOR
    )
    html = page(tr.client_of(people.admin), language, tab="all")
    assert set(rows(html)) == {case.reference, over.reference}
    body = re.search(r"<main .*?</main>", html, re.S)[0]
    body = re.sub(r"<svg.*?</svg>", "", body, flags=re.S)
    if language == "ar":
        for isolated in (r"<bdi[^>]*>.*?</bdi>", r'<span dir="auto">.*?</span>'):
            body = re.sub(isolated, "", body, flags=re.S)
        assert not re.findall("[A-Za-z]+", words(body))
    else:
        assert not re.search(f"[{chr(0x600)}-{chr(0x6FF)}]", body)


def test_the_numbers_of_an_answer_count_are_isolated_in_arabic(people):
    case = request_row(status="CLOSED", told="DONE")
    html = page(tr.client_of(people.advisor), "ar", tab="all")
    assert '<bdi dir="ltr">1</bdi>' in cells(rows(html)[case.reference])[2]


def test_a_request_answered_again_is_no_longer_one_the_student_sent_back(people):
    case = tr.sent_request("SP211")
    advisor = tr.client_of(people.advisor)
    tr.finish(case, people.advisor, SP211="DONE")
    requests.reopen(
        student_id=sp.SID,
        reference=case.reference,
        version=case.version,
        body="It is not there",
    )
    assert tags(rows(page(advisor))[case.reference]) == {"sent_back"}
    case.refresh_from_db()
    tr.finish(case, people.advisor, SP211="DONE")
    case.refresh_from_db()
    service.change_answers(tr.staff(people.advisor), case.reference, version=case.version)
    assert tags(rows(page(advisor))[case.reference]) == set()


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_search_box_shows_short_words_and_is_named_by_the_whole_ones(people, language):
    """The field is as narrow as the bar leaves it, and what is cut is what may be typed there."""
    html = page(tr.client_of(people.admin), language)
    label, box = re.search(
        r'<label[^>]*>(?:(?!</label>).)*?<span class="visually-hidden">([^<]*)</span>'
        r'(<input[^>]*id="ttrSearch"[^>]*>)</label>',
        html,
        re.S,
    ).groups()
    deck = scopy.strings(language)
    assert label == deck["filter_search"]
    assert f'placeholder="{deck["filter_placeholder"]}"' in box
    assert len(deck["filter_placeholder"]) < len(deck["filter_search"])


# ── what it costs ────────────────────────────────────────────────


def test_the_list_asks_no_more_for_each_row_than_the_live_checks(people):
    client = tr.client_of(people.department)
    made: list[TimetableRequest] = []

    def beyond_the_checks(count: int) -> int:
        while len(made) < count:
            sid = 4777100 + len(made)
            student(sid, advisor_id="Dr. Nobody")
            made.append(
                request_row(
                    sid,
                    status="IN_REVIEW",
                    handled_by=people.advisor,
                    handled_advisor_id=tr.ADVISOR,
                )
            )
        with CaptureQueriesContext(connection) as whole:
            assert len(rows(page(client, tab="all"))) == count
        cases = list(TimetableRequest.objects.prefetch_related("changes"))
        with CaptureQueriesContext(connection) as live:
            checks.check_many(cases)
        return len(whole) - len(live)

    client.get(LIST)  # the session's own first writes
    assert beyond_the_checks(1) == beyond_the_checks(5) == beyond_the_checks(20)


def test_rows_that_are_over_cost_nothing_each(people):
    client = tr.client_of(people.advisor)
    client.get(LIST)
    costs = []
    made = 0
    for count in (1, 5, 20):
        while made < count:
            student(4777100 + made)
            request_row(4777100 + made, status="FINISHED", told="DONE")
            made += 1
        with CaptureQueriesContext(connection) as captured:
            assert len(rows(page(client, tab="finished"))) == count
        costs.append(len(captured))
    assert len(set(costs)) == 1, costs


# ── the sidebar ──────────────────────────────────────────────────


@pytest.mark.parametrize("language", LANGUAGES)
def test_staff_find_the_list_in_the_sidebar_with_what_waits_on_them(people, language):
    deck = scopy.strings(language)
    request_row(sp.SID, term="1")
    request_row(sp.SID, term="2")
    request_row(sp.SID, term="3", status="FORWARDED")
    request_row(sp.OTHER_SID)
    request_row(sp.OTHER_SID, term="2", status="WITHDRAWN")
    expected = {"advisor": 2, "other": 1, "department": 1, "admin": 1, "elsewhere": None}
    for who, count in expected.items():
        client = tr.client_of(getattr(people, who))
        link = nav_link(page(client, language, STAFF_PAGE))
        assert f'<span class="nav-t">{deck["nav"]}</span>' in link, who
        assert badge(link) == count, who
        if count is None:
            assert "visually-hidden" not in link
        else:
            assert f"({deck['tab_action']}: {count})" in words(link).replace("( ", "("), who
            # The number is the one the first tab of the list shows.
            assert tab_counts(page(client, language))["action"] == count, who


def test_the_count_is_one_query_on_a_page_that_has_nothing_to_do_with_requests(people):
    for term in ("1", "2", "3"):
        request_row(term=term)
    client = tr.client_of(people.advisor)
    with CaptureQueriesContext(connection) as captured:
        page(client, url=STAFF_PAGE)
    [only] = feature_queries(captured)
    assert only.startswith("SELECT COUNT(")


def test_the_link_is_lit_on_the_list_and_on_a_requests_page_only(people):
    case = request_row()
    client = tr.client_of(people.advisor)
    for url in (LIST, f"{LIST}{case.reference}/"):
        link = nav_link(page(client, url=url))
        assert 'class="nav-a nav-link active"' in link and 'aria-current="page"' in link, url
    link = nav_link(page(client, url=STAFF_PAGE))
    assert link and "active" not in link and "aria-current" not in link


@pytest.mark.parametrize(
    ("who", "offered"),
    [
        ("advisor", True),
        ("department", True),
        ("admin", True),
        ("committee", False),
        ("student", False),
    ],
)
def test_the_staff_link_and_count_are_for_staff_only(people, who, offered):
    """The flag itself: a student's sidebar has no staff group to draw a wrong one in."""
    request_row(term="1")
    request_row(term="2", status="FORWARDED")
    user = getattr(people, who, None)
    if user is None:
        user = student_otp.provision_student_user(sp.SID)
    request = RequestFactory().get(STAFF_PAGE)
    request.user = user
    context = get_sidebar_context(request)
    assert context["can_timetable_requests_staff"] is offered
    assert context["timetable_requests_staff_count"] == (1 if offered else 0)
    if who != "student":
        assert context["timetable_requests_unread"] == 0


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_student_is_told_how_many_requests_have_news_until_they_open_them(people, language):
    case = real_request()
    client, other = sp.student_client(), sp.student_client(sp.OTHER_SID)
    new = {"en": "New", "ar": "جديد"}[language]

    def told(who: Client, url: str = STUDENT_PAGE) -> int | None:
        html = page(who, language, url)
        link = nav_link(html, reverse("student_timetable_request_list"))
        assert link
        # One number for one thing: the page that builds a timetable carries none.
        assert badge(nav_link(html, reverse("student_timetable_start"))) is None
        number = badge(link)
        if number is not None:
            assert f"{new}: {number}" in words(link)
        return number

    assert told(client) is None
    tr.finish(case, people.advisor, SP211="DONE", SP212="DONE", SP202="DONE")
    assert told(client) == 1 and told(other) is None
    request_row(term="2", last_student_visible_at=timezone.now())
    assert told(client) == 2
    # Opening one reads it: the count on that very page no longer has it.
    assert told(client, f"/student/timetable-requests/{case.reference}/") == 1
    assert told(client) == 1


def test_numbers_that_fail_leave_the_list_to_work_on(people, monkeypatch, caplog):
    case = real_request()
    client = tr.client_of(people.advisor)
    assert ticked(page(client))["ready"] == ("Ready to register 1", False)

    def broken(*_args, **_more):
        raise RuntimeError("sums failed")

    monkeypatch.setattr("core.services.timetable_request_demand.read", broken)
    html = page(client)
    assert list(rows(html)) == [case.reference]
    assert ticked(html) == {"final": (T["filter_final"], False)}
    assert "sums failed" in caplog.text


def test_a_count_that_fails_never_takes_a_page_down(people, monkeypatch, caplog):
    case = request_row(last_student_visible_at=timezone.now())

    def broken(*_args):
        raise RuntimeError("count failed")

    monkeypatch.setattr(service, "action_count", broken)
    monkeypatch.setattr(requests, "unread_count", broken)
    client = tr.client_of(people.advisor)
    for url in (STAFF_PAGE, LIST):
        html = page(client, url=url)
        assert nav_link(html) and badge(nav_link(html)) is None
    assert list(rows(html)) == [case.reference]
    html = page(sp.student_client(), url=STUDENT_PAGE)
    link = nav_link(html, reverse("student_timetable_start"))
    assert link and badge(link) is None
    assert "count failed" in caplog.text
