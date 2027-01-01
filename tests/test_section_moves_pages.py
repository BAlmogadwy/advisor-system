"""The pages about moving a student to another section, through the real URLs and templates.

Who gets in and whose names each person reads; that nothing is changed by looking, and that
each look is on record; what the list, a section, a group, a student and somebody who needs a
place show; what the links carry on; and that whatever is typed stays text.

The rules underneath and the wording have modules of their own. The students are those of
`section_moves_support`, each there for one answer.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from bs4 import BeautifulSoup
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog, ProgrammeRequirement, Student, StudentTermSection
from core.services import section_moves as moves
from core.services import section_moves_copy as copy
from core.services import student_otp
from core.services.academic_settings import save_defaults
from core.templatetags.icons import ICONS
from tests import section_moves_support as mv
from tests.test_section_moves_words import plain
from tests.test_timetable_request_guard import WRITE
from tests.timetable_request_support import client_of

pytestmark = pytest.mark.django_db

LIST = "/ops/section-moves/"
LANGUAGES = pytest.mark.parametrize("language", ["en", "ar"])
#: Words nobody's page may run, end early or swallow.
HOSTILE = "</script><script>alert(\"x\")</script> & 'q' <b>"


@pytest.fixture
def world() -> SimpleNamespace:
    return mv.build_world()


@pytest.fixture
def people(world) -> SimpleNamespace:
    return mv.make_staff()


@pytest.fixture
def m1(world) -> str:
    """The address of the section that the students of the module are in."""
    return mv.url(world.sections["CS901 M1"])


# ── reading a page ───────────────────────────────────────────────


def read(user, url: str, language: str = "en", *, status: int = 200, **query) -> BeautifulSoup:
    response = client_of(user).get(url, query, headers={"accept-language": language})
    assert response.status_code == status, response.status_code
    page = BeautifulSoup(response.content.decode(), "html.parser")
    assert page.html["lang"] == language
    return page


def words(node) -> str:
    """What is read, with what is only drawn and what waits behind a sign left out."""
    if node is None:
        return ""
    copied = BeautifulSoup(str(node), "html.parser")
    for unseen in copied.select(
        "script, style, svg, [aria-hidden=true], noscript, .ux-info, .ux-info + [hidden]"
    ):
        unseen.decompose()
    for apart in copied.select("li, p, div, h1, h2, h3, th, td, dt, dd, small, option, label, br"):
        apart.insert_before(" ")
        apart.insert_after(" ")
    return " ".join(copied.get_text().split())


def main(page: BeautifulSoup) -> str:
    """What a page says under its bar."""
    return words(page.select_one("#mvRoot, #mvList, .empty-state"))


def behind(page: BeautifulSoup, sign: str) -> str:
    """What is behind a sign of information."""
    assert page.select_one(f".ux-info[aria-describedby={sign}]"), sign
    return words(page.select_one(f"#{sign}"))


def groups(page: BeautifulSoup) -> dict[str, int]:
    return {
        key: int(page.select_one(f"#mvGroup-{key} .ux-tab-count").get_text())
        for key in moves.GROUPS
        if page.select_one(f"#mvGroup-{key}")
    }


def listed(page: BeautifulSoup) -> list[int]:
    """The students in the list, in order."""
    return [int(a["id"].removeprefix("mvStudent-")) for a in page.select(".mv-list tbody th a")]


def cells(page: BeautifulSoup, sid: int) -> list[str]:
    """What the row of a student says of them, after the name and the number."""
    row = page.select_one(f"#mvStudent-{sid}").find_parent("tr")
    return [words(cell) for cell in row.select("td:not(.mv-id)")]


def week(page: BeautifulSoup, key: str) -> list[dict]:
    """The classes the page's script draws."""
    return json.loads(page.select_one(f"script#{key}").string)


def icon(node) -> str:
    """Which icon is drawn there, or "" for none."""
    drawn = node.select_one("svg")
    if drawn is None:
        return ""
    shapes = [str(shape.attrs) for shape in drawn.find_all(True)]
    for name in ("check", "info", "warning"):
        known = BeautifulSoup(ICONS[name], "html.parser").find_all(True)
        if shapes == [str(shape.attrs) for shape in known]:
            return name
    return str(drawn)


def asked_by(link) -> dict[str, str]:
    """What a link asks for: {"limit": "30", ...}."""
    return {key: value for key, (value,) in parse_qs(urlsplit(link["href"]).query).items()}


# ── who gets in ──────────────────────────────────────────────────


def test_only_a_head_of_department_and_the_administrator_may_open_the_pages(people, m1):
    student = student_otp.provision_student_user(mv.GAIN)
    for url in (LIST, m1):
        anonymous = Client().get(url)
        assert anonymous.status_code == 302 and anonymous["Location"].startswith(reverse("login"))
        for nobody in (people.advisor, people.committee, student):
            response = client_of(nobody).get(url)
            assert response.status_code == 403
            assert b"CS901" not in response.content and b"sample" not in response.content.lower()
        for somebody in (people.head, people.admin):
            response = client_of(somebody).get(url)
            assert response.status_code == 200 and "no-store" in response["Cache-Control"]
            assert client_of(somebody).post(url).status_code == 405


def test_looking_changes_nothing_and_each_look_at_a_section_is_on_record(world, people, m1):
    """Every kind of page is opened. The log of who looked is the one thing written."""
    before = list(StudentTermSection.objects.order_by("pk").values())
    client = client_of(people.head)
    student_page = f"{m1}?limit=2&student={mv.WITH_ONE}&way=2&all=1"
    with CaptureQueriesContext(connection) as seen:
        for url in (
            LIST,
            f"{LIST}?q=cs&side=M",
            student_page,
            f"{m1}?group=cannot",
            f"{m1}?limit=9&need={mv.FITS_ANY}&way=2",
            f"{m1}?limit=9&need={mv.FITS_M1}&show=leave",
            f"{m1}?need={mv.OUTSIDE}",
            mv.url(world.sections["CS999 M1"]),
        ):
            assert client.get(url).status_code == 200
    written = {found[1] for query in seen if (found := WRITE.match(query["sql"]))}
    assert written == {"core_audit_log"}
    assert list(StudentTermSection.objects.order_by("pk").values()) == before

    looks = AuditLog.objects.filter(action="section_moves.section_view").order_by("pk")
    assert {look.actor_username for look in looks} == {"mv-head"}
    assert [
        (told["needs_a_place"], told["week_of"])
        for told in (json.loads(look.details_json) for look in looks)
    ] == [
        (None, mv.WITH_ONE),
        (None, mv.CLASH),
        (mv.FITS_ANY, mv.FITS_ANY),
        (mv.FITS_M1, mv.WITH_ONE),
        # A student who is not theirs is not on the page, and so not on record as seen.
        (None, mv.WITH_ONE),
        # And on the page of a project there is nobody.
        (None, None),
    ]
    told = json.loads(looks[0].details_json)
    assert (told["course"], told["section"], m1) == ("CS901", "M1", f"{LIST}{told['section_id']}/")


def test_no_other_code_of_the_app_reads_what_the_pages_work_out():
    """The pages only look, and nothing that builds, seats or publishes a timetable may come to
    rest on them. A new reader is added here by hand."""
    root = Path(__file__).resolve().parents[1]
    named = {
        path.relative_to(root).as_posix()
        for folder in ("core", "scheduler", "config")
        for path in (root / folder).rglob("*.py")
        if re.search(
            r"\bsection_(moves|moves_page|moves_copy|register|move_views)\b",
            path.read_text(encoding="utf-8"),
        )
    }
    assert named == {
        # The first page of an advisor and the page about a student say where a student stands, and
        # since when something waits, in the same words. They read nothing of the moves.
        "core/dashboard_today.py",
        "core/report_views.py",
        "core/section_move_views.py",
        "core/services/access/routes.py",  # their addresses, in the table of all addresses
        "core/services/section_moves.py",
        "core/services/section_moves_copy.py",
        "core/services/section_moves_page.py",
        "core/timetable_request_demand_views.py",  # which term the registered sections are of
        "core/urls.py",
    }


@LANGUAGES
def test_the_link_in_the_menu_is_there_for_who_may_open_the_pages(people, m1, language):
    def link(user, url: str):
        return read(user, url, language).select_one(f'.sidebar a[href="{LIST}"]')

    words_of = {"en": "Move students", "ar": "نقل الطلاب بين الشعب"}[language]
    for user in (people.head, people.admin):
        elsewhere = link(user, "/profile/")
        assert words(elsewhere) == words_of and "active" not in elsewhere["class"]
        for url in (LIST, m1):
            assert "active" in link(user, url)["class"]
            assert link(user, url)["aria-current"] == "page"
    for user in (people.advisor, people.committee):
        assert link(user, "/profile/") is None


# ── the list ─────────────────────────────────────────────────────


#: The rows of the list, without those that name a group of them.
COURSES = ".mv-courses tbody tr:not(.table-group-row)"


def rows(page: BeautifulSoup) -> list[tuple[str, dict[str, int]]]:
    """Each course of the list with its sections and their students."""
    return [
        (
            f"{words(row.select_one('.mv-code'))} {words(row.select_one('.mv-side'))}".strip(),
            {words(a.bdi): int(words(a.span)) for a in row.select(".mv-links a")},
        )
        for row in page.select(COURSES)
    ]


ALL_ROWS = [
    ("CS901 Male", {"M1": 9, "M2": 2, "M3": 1, "M11": 1}),
    ("CS901 Female", {"F1": 1, "F2": 1}),
    ("CS902 Male", {"M1": 5, "M2": 2}),
    ("XX901 Male", {"M1": 1, "M2": 1}),
]


def test_the_list_has_the_courses_with_a_choice_of_sections(world, people):
    """Not CS903 to CS908, with one section each, and not the project."""
    page = read(people.admin, LIST)
    assert rows(page) == ALL_ROWS
    titles = [words(title) for title in page.select(".mv-courses .table-group-row")]
    assert titles == ["Courses of the college", "Courses from outside the college"]
    outside = page.select(".mv-courses tbody")[1]
    assert [words(code) for code in outside.select(".mv-code")] == ["XX901"]
    assert "Only this college's students are counted here" in behind(page, "mvOthersAbout")
    assert [a["href"] for a in page.select(COURSES)[0].select(".mv-links a")] == [
        mv.url(world.sections[f"CS901 {label}"]) for label in ("M1", "M2", "M3", "M11")
    ]


@LANGUAGES
def test_the_list_is_whole_in_one_language(people, language):
    page = read(people.admin, LIST, language)
    said = main(page)
    first = page.select_one(COURSES)
    if language == "ar":
        assert words(first.select_one(".mv-called")) == "أشكال البيانات"
        assert not re.search("[A-Za-z]{3}", re.sub(r"\b(CS|XX)901\b|MVP2?|MVQ", "", said))
    else:
        assert words(first.select_one(".mv-called")) == "Shapes of Data"
        assert not re.search("[\u0621-\u064a]", said)


def test_a_head_of_department_has_the_courses_their_students_take(world, people):
    assert rows(read(people.head, LIST)) == ALL_ROWS
    # An administrator has them all, whatever departments are written on the account.
    admin = mv.staff_user("mv-admin-2", "SUPER_ADMIN", departments="ZZZ")
    assert rows(read(admin, LIST)) == ALL_ROWS
    # OUTSIDE is the one student of that programme.
    only = mv.staff_user("mv-other", "GENERAL_ACADEMIC_ADVISOR", departments=mv.OTHER)
    assert [course for course, _sections in rows(read(only, LIST))] == ["CS901 Male", "CS902 Male"]
    empty = read(people.elsewhere, LIST)
    assert rows(empty) == []
    assert words(empty.select_one("#mvEmpty")) == copy.strings("en")["empty_all"]


@LANGUAGES
def test_a_head_without_a_programme_is_told_why_there_is_nothing(people, m1, language):
    page = read(people.nowhere, LIST, language)
    assert main(page) == copy.strings(language)["empty_NO_DEPARTMENTS"]
    read(people.nowhere, m1, language, status=404)


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("cs901", ["CS901 Male", "CS901 Female"]),
        ("CS 902", ["CS902 Male"]),
        ("  signals ", ["CS902 Male"]),
        # In the language the page is not in, and as people type it.
        ("الاشارات", ["CS902 Male"]),
        ("shapes f2", ["CS901 Female"]),
        ("m11", ["CS901 Male"]),
        ("%", []),
        ("CS999", []),
        ("nothing", []),
        ("\x00", [course for course, _ in ALL_ROWS]),
    ],
)
def test_a_course_is_found_by_code_name_or_section(people, typed, found):
    page = read(people.admin, LIST, q=typed)
    assert [course for course, _sections in rows(page)] == found
    if not found:
        assert words(page.select_one("#mvEmpty p")) == copy.strings("en")["empty_filtered"]
        assert page.select_one("#mvEmpty a")["href"] == "?"


def test_the_tabs_split_the_sides_and_keep_the_search(people):
    page = read(people.admin, LIST, q="CS901", side="F")
    # The side is on the tab, and not in each row as well.
    assert [course for course, _sections in rows(page)] == ["CS901"]
    assert set(rows(page)[0][1]) == {"F1", "F2"}
    tabs = {
        key: (int(page.select_one(f"#mvSide-{key} bdi").get_text()), asked_by(tab))
        for key in ("all", "M", "F")
        if (tab := page.select_one(f"#mvSide-{key}"))
    }
    assert tabs == {
        "all": (2, {"q": "CS901"}),
        "M": (1, {"q": "CS901", "side": "M"}),
        "F": (1, {"q": "CS901", "side": "F"}),
    }
    assert page.select_one("#mvFind input[type=hidden]")["value"] == "F"
    assert asked_by(page.select_one("#mvAll")) == {"side": "F"}
    assert page.select_one("[aria-current=page][id^=mvSide]")["id"] == "mvSide-F"
    assert rows(read(people.admin, LIST, side="X")) == ALL_ROWS


def test_the_list_says_only_what_there_is_to_say(people):
    page = read(people.admin, LIST)
    t = copy.strings("en")
    assert words(page.select_one(".ph-chip")) == plain(copy.term_text(mv.YEAR, mv.TERM, "en"))
    assert behind(page, "mvAbout") == f"{t['list_intro']} {t['not_listed']}"
    assert [len(part.select(".ux-info")) for part in page.select(".mv-courses tbody")] == [0, 1]
    assert not page.select("#mvFind input[type=hidden], #mvAll")
    # Two sections for both sides are not said to be for one of them.
    for label in ("S1", "S2"):
        mv.register(mv.NEW, mv.add_section(f"CS909 {label}", "FRI 08:00-09:00"))
    assert ("CS909", {"S1": 1, "S2": 1}) in rows(read(people.admin, LIST))


def test_two_courses_with_one_code_are_two_rows(world, people):
    """A course is its code and its name: CS112 is two of them."""
    ProgrammeRequirement.objects.create(
        program=mv.OTHER,
        course_code="CS901",
        course_name="GARDENS",
        type="Mandatory",
        programme_term=3,
        credit_hours=3,
    )
    mv.add_student(4789601, mv.OTHER)
    for label in ("M21", "M22"):
        row = mv.add_section(
            f"CS901 {label}",
            "FRI 08:00-09:00",
            course_key="CS901::الحدائق",
            course_name="الحدائق",
        )
        mv.register(4789601, row)

    def names(language: str, typed: str) -> list[str]:
        page = read(people.admin, LIST, language, q=typed, side="M")
        return [words(name) for name in page.select(".mv-called")]

    # Each by the name of its own, and found by it in either language.
    assert names("en", "cs901") == ["Shapes of Data", "Gardens"]
    assert names("ar", "cs901") == ["أشكال البيانات", "الحدائق"]
    assert names("en", "الحدائق") == ["Gardens"] and names("ar", "gardens") == ["الحدائق"]
    page = read(people.admin, LIST, q="cs901", side="M")
    assert [sections for _course, sections in rows(page)] == [
        {"M1": 9, "M2": 2, "M3": 1, "M11": 1},
        {"M21": 1, "M22": 1},
    ]
    anchors = [row["id"] for row in page.select(COURSES)]
    assert len(set(anchors)) == 2
    # Neither is a way out of the other, and each page leads back to its own row.
    page = read(people.admin, mv.url(row))
    assert [words(a) for a in page.select(".mv-sec a")] == ["M21", "M22"]
    assert page.select_one("#mvBack")["href"] == f"{LIST}#{anchors[1]}"


# ── one section ──────────────────────────────────────────────────


@LANGUAGES
def test_a_section_nobody_is_in_says_so_and_no_more(world, people, language):
    empty = mv.add_section("CS901 M4", "THU 12:00-13:00")
    said = {
        main_of(read(people.head, url, language, status=404))
        for url in (mv.url(empty), f"{LIST}987654321/", f"{LIST}{10**25}/")
    }
    assert said == {copy.strings(language)["unavailable_body"]}
    page = read(people.head, mv.url(empty), language, status=404)
    assert page.select_one(".empty-state-action")["href"] == LIST


def main_of(page: BeautifulSoup) -> str:
    return words(page.select_one("#mvUnavailable"))


def test_in_a_term_without_registrations_there_is_nothing(people, m1):
    save_defaults(1449, 1, 1449, 1)
    page = read(people.admin, LIST)
    assert rows(page) == [] and not page.select(".ph-chip")
    assert behind(page, "mvAbout") == copy.strings("en")["list_intro"]
    assert words(page.select_one("#mvEmpty")) == copy.strings("en")["empty_all"]
    read(people.admin, m1, status=404)


def strip(page: BeautifulSoup) -> dict[str, str]:
    """The sections beside one another: {"M1": "Students: 9 of 9 (Full) Sun, Tue ..."}."""
    return {
        words(li.a): words(li).removeprefix(words(li.a)).strip() for li in page.select(".mv-sec")
    }


def test_the_sections_of_the_side_stand_beside_each_other(people, m1):
    page = read(people.head, m1)
    assert words(page.h1) == "CS901 Shapes of Data"
    assert page.title.get_text().startswith("CS901, section M1")
    assert strip(page) == {
        "M1": "9 students Sun, Tue 08:00–09:15 Open to: MVP, MVP2, MVQ",
        "M2": "2 students Mon, Wed 10:00–11:15 Open to: MVP, MVQ",
        "M3": "1 student Sun, Tue 12:00–13:15 Open to: MVP, MVQ",
        "M11": "1 student Thu 08:00–10:30 Open to: MVP, MVQ",
    }
    assert "13 students in 4 sections" in behind(page, "mvAbout")
    (current,) = page.select(".mv-sec a[aria-current]")
    assert words(current) == "M1" and not page.select(".mv-bar")
    # Nothing was typed, so nothing is wrong.
    assert words(page.select_one("#mvLimitHint")) == copy.strings("en")["limit_hint"]
    assert not page.select("[aria-invalid]")
    # What the registrar's import wrote about seats, rooms and teachers is not said here.
    assert not re.search("ROOM-77|TEACHER", str(page))
    assert not re.search(r"\b7[67]\b", main(page))


def test_a_section_says_only_what_there_is_to_say(world, people, m1):
    t = copy.strings("en")
    page = read(people.head, m1)
    chips = [words(chip) for chip in page.select(".ph-chip")]
    assert chips == ["Sun, Tue 08:00–09:15", plain(copy.term_text(mv.YEAR, mv.TERM, "en"))]
    assert behind(page, "mvAbout") == f"13 students in 4 sections. {t['intro']}"
    assert behind(page, "mvNeedHint") == t["need_hint"]
    assert not page.select_one("#mvLimitHint").has_attr("hidden")
    assert not page.select("#mvProblem, #mvNeedClear, #mvSay, #mvWays, [data-full], [data-many]")
    assert [words(li.a) for li in page.select(".mv-sec[data-current]")] == ["M1"]
    # No name on file and open to no programme: nothing is said of either.
    row = mv.add_section("CS950 M1", "SUN 10:00-11:00", course_name="", programmes=())
    mv.register(mv.NEW, row)
    page = read(people.head, mv.url(row))
    assert words(page.h1) == "CS950" and words(page.select_one(".ph-chip")) == "Sun 10:00–11:00"
    assert behind(page, "mvAbout") == f"1 student in 1 section. {t['intro']}"
    assert strip(page) == {"M1": "1 student Sun 10:00–11:00"}


@pytest.mark.parametrize(
    "asked",
    [{}, {"group": "lose"}, {"show": "leave"}, {"student": str(mv.LOSE)}, {"group": HOSTILE}],
)
def test_the_form_carries_what_its_fields_do_not_ask(people, m1, asked):
    page = read(people.head, m1, **asked)
    hidden = {field["name"]: field["value"] for field in page.select("#mvForm input[type=hidden]")}
    assert hidden == {key: "".join(value.split())[:40] for key, value in asked.items()}


def test_many_sections_are_drawn_small(world, people, m1):
    """Their cards have no room for the times then: those of this section stand in the bar."""

    def drawn() -> tuple[int, bool, bool]:
        page = read(people.head, m1)
        many = (page.select_one(part).has_attr("data-many") for part in (".mv-secs", ".mv-when"))
        return (len(page.select(".mv-sec")), *many)

    seen = [drawn()]
    for n in range(21, 26):
        mv.register(mv.NEW, mv.add_section(f"CS901 M{n}", "FRI 08:00-09:00"))
        seen.append(drawn())
    assert seen == [(count, count > 8, count > 8) for count in range(4, 10)]


def test_with_a_limit_the_full_sections_are_marked(people, m1):
    # As an Arabic keyboard types it.
    page = read(people.head, m1, limit=" ٢ ")
    assert {words(li.a): words(li.select_one(".mv-sec-n")) for li in page.select(".mv-sec")} == {
        "M1": "Students: 9 of 2 (Full)",
        "M2": "Students: 2 of 2 (Full)",
        "M3": "Students: 1 of 2",
        "M11": "Students: 1 of 2",
    }
    assert [bar.rect["width"] for bar in page.select(".mv-bar")] == ["100", "100", "50", "50"]
    assert page.select_one("#mvLimitHint").has_attr("hidden")
    assert [words(li.a) for li in page.select(".mv-sec[data-full]")] == ["M1", "M2"]
    # M2 is no way out any more.
    assert cells(page, mv.GAIN)[0] == "CS901 from M1 to M11"


@pytest.mark.parametrize("typed", ["0", "1000", "abc", "-3", "2.5", "²", HOSTILE])
def test_a_limit_that_is_no_number_is_said_and_changes_nothing(people, m1, typed):
    page = read(people.head, m1, limit=typed)
    field = page.select_one("#mvLimit")
    assert field["aria-invalid"] == "true" and field["aria-describedby"] == "mvLimitHint"
    assert words(page.select_one("#mvLimitHint")) == copy.strings("en")["limit_wrong"]
    assert not page.select(".mv-bar") and groups(page) == groups(read(people.head, m1))
    # It is not carried to another page.
    assert not [a for a in page.select("#mvRoot a[href]") if "limit" in a["href"]]


@LANGUAGES
def test_a_project_and_a_section_without_times_say_why_nobody_is_listed(world, people, language):
    project = read(people.head, mv.url(world.sections["CS999 M1"]), language)
    assert words(project.select_one("#mvProblem")) == plain(
        copy.text("tied", language, course="CS999")
    )
    assert not project.select("#mvNeed, #mvWho, #mvWays")
    row = mv.add_section("CS907 M2", "SUN 10:00-11:00")
    mv.register(mv.NEW, row)
    untimed = read(people.head, mv.url(world.sections["CS907 M1"]), language)
    assert words(untimed.select_one("#mvNobody")) == plain(
        copy.text("no_times_here", language, section="M1")
    )
    assert not untimed.select(".mv-list, #mvTo, #mvCard") and untimed.select("#mvNeed")
    # Seen from the section beside it, it is no place to send anybody to.
    beside = read(people.head, mv.url(row), language)
    assert len(strip(beside)) == 2 and beside.select(".mv-list") and not beside.select("#mvTo")


# ── who could leave ──────────────────────────────────────────────


def test_whose_sections_clash_comes_first_of_those_who_cannot_move(people, m1):
    Student.objects.filter(student_id=mv.CLASH).update(name="ZZ LAST BY NAME")
    page = read(people.head, m1, group="cannot")
    assert listed(page) == [mv.CLASH, mv.LAB, mv.ONLY]


def test_a_head_reads_the_names_of_their_own_students_and_the_others_are_counted(people, m1):
    pages = [
        read(people.head, m1, group=group, all="1", student=student)
        for group in moves.GROUPS
        for student in ("", str(mv.OUTSIDE))
    ]
    for page in pages:
        assert str(mv.OUTSIDE) not in re.sub(r'(value|href)="[^"]*"', "", str(page))
    assert {sid for page in pages for sid in listed(page)} == set(mv.OF_THE_HEAD)
    assert groups(pages[0]) == {"gain": 3, "same": 1, "lose": 1, "cannot": 3}
    assert "Checked with each student's real week: 8 students" in behind(pages[0], "mvOrder")
    assert words(pages[0].select_one(".mv-others")) == (
        "Not shown, because they are of other programmes: 1 student"
    )
    everybody = read(people.admin, m1)
    assert groups(everybody) == {"gain": 4, "same": 1, "lose": 1, "cannot": 3}
    assert mv.OUTSIDE in listed(everybody) and not everybody.select(".mv-others")


@LANGUAGES
def test_a_section_with_none_of_their_students_names_nobody(world, people, language):
    page = read(people.elsewhere, mv.url(world.sections["CS901 M1"]), language)
    assert words(page.select_one("#mvNobody")) == plain(
        copy.text("none_of_yours", language, section="M1")
    )
    assert "sample" not in str(page).lower()
    assert not page.select(".mv-list, #mvTo, #mvOrder, #mvWho .ux-tab")
    # How many sit in each section is everybody's to know.
    assert list(strip(page)) == ["M1", "M2", "M3", "M11"]


@pytest.mark.parametrize(
    ("group", "expected"),
    [
        (
            "gain",
            {
                mv.WITH_ONE: [
                    "CS901 from M1 to M2 CS902 from M2 to M1",
                    "Sunday and Tuesday free",
                    "Nothing",
                ],
                mv.GAIN: [
                    "CS901 from M1 to M2",
                    "Sunday and Tuesday free",
                    "Last class ends 11:15, now 09:55",
                ],
                mv.BY_HAND: [
                    "CS901 from M1 to M2",
                    "Sunday and Tuesday free",
                    "Last class ends 11:15, now 09:55",
                ],
            },
        ),
        (
            "same",
            {
                mv.SAME: [
                    "CS901 from M1 to M3",
                    "First class 09:30, now 08:00",
                    "Last class ends 13:15, now 11:45",
                ]
            },
        ),
        (
            # What gets worse comes first here.
            "lose",
            {
                mv.LOSE: [
                    "CS901 from M1 to M11",
                    "1 day more on campus: Thursday",
                    "5 h 30 min less waiting",
                ]
            },
        ),
        (
            # Whose sections clash first: something could still be done about it.
            "cannot",
            {
                mv.CLASH: [
                    "M2 clashes with CS905 M3 clashes with CS904 M11 clashes with CS906",
                ],
                mv.LAB: ["They are in two sections of the course: M1 and M11."],
                mv.ONLY: ["No other section is open to them."],
            },
        ),
    ],
)
def test_each_group_lists_its_students_with_the_reason(people, m1, group, expected):
    page = read(people.head, m1, group=group)
    assert listed(page) == list(expected)
    assert {sid: cells(page, sid) for sid in expected} == expected
    assert page.select_one("[id^=mvGroup][aria-current]")["id"] == f"mvGroup-{group}"
    assert behind(page, "mvOrder").startswith(copy.strings("en")[f"order_{group}"])
    heads = [words(th) for th in page.select(".mv-list thead th")]
    assert heads == ["Student", "Student ID"] + [
        cell["data-label"] for cell in page.select(".mv-list tbody tr")[0].select("td[data-label]")
    ]
    # The first of them is the one whose week is beside the list.
    first = next(iter(expected))
    (current,) = page.select(".mv-list tbody a[aria-current]")
    assert current["id"] == f"mvStudent-{first}"
    assert page.select(".mv-list tr[data-current]") == [current.find_parent("tr")]
    assert words(page.select_one("#mvCardTitle")) == f"Sample {first}"


@pytest.mark.parametrize("group", ["", "GAIN", "nonsense"])
def test_the_page_opens_at_the_best_group_that_has_somebody(world, people, group):
    page = read(people.head, mv.url(world.sections["CS901 M1"]), group=group)
    assert page.select_one("[id^=mvGroup][aria-current]")["id"] == "mvGroup-gain"
    page = read(people.head, mv.url(world.sections["CS901 F1"]), group=group)
    assert groups(page) == {"gain": 0, "same": 1, "lose": 0, "cannot": 0}
    assert page.select_one("[id^=mvGroup][aria-current]")["id"] == "mvGroup-same"
    # An empty one that was asked for is shown as it is.
    page = read(people.head, mv.url(world.sections["CS901 F1"]), group="lose")
    assert words(page.select_one("#mvEmpty")) == copy.strings("en")["group_empty"]
    assert page.select_one("#mvCard") is None


def test_a_long_group_shows_its_best_first_and_the_rest_on_request(world, people, m1):
    # Two over eight are simply shown; from eleven on the rest waits for a press.
    mv.more_like(world, mv.GAIN, 7)
    page = read(people.head, m1)
    assert len(listed(page)) == 10 and not page.select(".mv-more")
    mv.more_like(world, mv.GAIN, 1, first=4789050)
    page = read(people.head, m1)
    assert len(listed(page)) == 8 and listed(page)[0] == mv.WITH_ONE
    assert words(page.select_one(".mv-more span")) == "The best 8 of 11"
    link = page.select_one(".mv-more a")
    assert words(link) == "Show all 11" and asked_by(link) == {"group": "gain", "all": "1"}
    whole = read(people.head, link["href"])
    assert len(listed(whole)) == 11 and listed(whole)[:8] == listed(page)
    assert not whole.select(".mv-more")
    # A student further down brings the whole list, and stays in it.
    last = listed(whole)[-1]
    page = read(people.head, m1, student=last)
    assert listed(page) == listed(whole)
    assert words(page.select_one("#mvCardTitle")) == f"Sample {last}"


def test_the_student_beside_the_list_has_both_weeks_in_pictures_and_numbers(people, m1):
    page = read(people.head, m1, student=mv.WITH_ONE)
    card = page.select_one("#mvCard")
    assert card.select_one("#mvCardTitle a")["href"] == reverse(
        "advisor_portfolio_student_graduation_page", args=[mv.WITH_ONE]
    )

    def drawn(key: str) -> list[tuple]:
        return [
            (c["code"], c["section"], c["day"], c["start"], c["kind"], c["hue"])
            for c in week(page, key)
        ]

    assert drawn("mvNow") == [
        ("CS901", "M1", "SUN", "08:00", "own", 3),
        ("CS901", "M1", "TUE", "08:00", "own", 3),
        ("CS902", "M2", "MON", "10:00", "own", 1),
        ("CS902", "M2", "WED", "10:00", "own", 1),
    ]
    assert drawn("mvAfter") == [
        ("CS901", "M2", "MON", "10:00", "chg", 3),
        ("CS901", "M2", "WED", "10:00", "chg", 3),
        ("CS902", "M1", "MON", "08:40", "chg", 1),
        ("CS902", "M1", "WED", "08:40", "chg", 1),
    ]
    # The same day by day in words, for a phone and for a page without its script.
    assert by_day(card) == {
        "Sunday": ["Now 08:00 09:15 CS901 M1", "After No classes"],
        "Monday": [
            "Now 10:00 11:15 CS902 M2",
            "After 08:40 09:55 CS902 M1 10:00 11:15 CS901 M2",
        ],
        "Tuesday": ["Now 08:00 09:15 CS901 M1", "After No classes"],
        "Wednesday": [
            "Now 10:00 11:15 CS902 M2",
            "After 08:40 09:55 CS902 M1 10:00 11:15 CS901 M2",
        ],
        "Thursday": ["Now No classes", "After No classes"],
    }
    # Each day has its button, with how many classes it has, before and after where that changes.
    assert [words(button) for button in card.select(".wk-daybar button")] == [
        "Sun Now: 1After: 0",
        "Mon Now: 1After: 2",
        "Tue Now: 1After: 0",
        "Wed Now: 1After: 2",
        "Thu 0",
    ]
    assert [words(free) for free in card.select(".mv-week .side-h .n")] == [
        "Free: Thursday",
        "Free: Sunday, Tuesday and Thursday",
    ]
    assert [words(tr) for tr in card.select(".mv-cmp tbody tr")] == [
        "On campus 4 days 2 days (better)",
        "Waiting none 10 min",
        "First class 08:00 08:40 (better)",
        "Last class ends 11:15 11:15",
    ]
    assert [words(li) for li in card.select(".mv-steps li")] == [
        "Nobody has asked them yet, so please ask them first.",
        "Look in the portal for a free seat in CS901 M2 (2 students) and CS902 M1 (5 students).",
        "Make both changes in the portal together, so that the week never clashes.",
    ]


def by_day(part) -> dict[str, list[str]]:
    """The weeks of a part of the page in words: {"Sunday": ["Now 08:00 ...", "After ..."]}."""
    return {
        words(day.h3): [words(week) for week in day.select(".mv-beside > div")]
        for day in part.select(".wk-day")
    }


def opens(page: BeautifulSoup, key: str) -> str | None:
    """The start that the drawn week is told of, in minutes: of all the weeks it is compared with."""
    return page.select_one(f"[data-week={key}]").get("data-opens")


def test_weeks_that_are_compared_start_together(people, m1):
    def first(page: BeautifulSoup, key: str) -> str:
        return min(c["start"] for c in week(page, key) if not c["online"])

    # The week now starts at 08:00, and the week after at 08:40.
    page = read(people.head, m1, student=mv.WITH_ONE)
    assert [first(page, key) for key in ("mvNow", "mvAfter")] == ["08:00", "08:40"]
    assert [opens(page, key) for key in ("mvNow", "mvAfter")] == ["480", "480"]
    # Whichever way to give the place is looked at, the hours stay where they are.
    ways = read(people.head, m1, need=mv.FITS_ANY, limit=2).select(".mv-ways a")
    drawn = [read(people.head, way["href"]) for way in ways]
    starts = [first(each, "mvWeek") for each in drawn]
    hours, minutes = min(starts).split(":")
    assert len(set(starts)) > 1, "or this says nothing"
    assert {opens(each, "mvWeek") for each in drawn} == {str(int(hours) * 60 + int(minutes))}
    # One week alone is compared with nothing.
    assert opens(read(people.head, m1, student=mv.CLASH), "mvNow") is None


def test_the_card_says_only_what_there_is_to_say(world, people, m1):
    t = copy.strings("en")

    def heads(sid: int, **query) -> list[str]:
        card = read(people.admin, m1, student=sid, **query).select_one("#mvCard")
        assert len(card.select("[data-week][data-size=mini]")) == len(card.select("[data-week]"))
        assert not card.select(".alert-chip, .mv-stays")
        return [words(head) for head in card.select(".mv-told h3")]

    assert heads(mv.WITH_ONE) == [t["other_ways"], t["steps_title"]]
    assert heads(mv.SAME, to=world.sections["CS901 M3"].pk) == [t["steps_title"]]
    assert heads(mv.LOSE) == [t["other_ways"]]
    assert heads(mv.LOSE, limit=2) == [] and heads(mv.CLASH) == []


def test_a_student_without_a_name_or_a_programme_is_shown_by_their_number(people, m1):
    def shown(sid: int) -> list[str]:
        page = read(people.admin, m1, student=sid, need=sid + 20, show="leave")
        row = page.select_one(f"#mvStudent-{sid}").find_parent("tr")
        card = page.select_one("#mvCard")
        return [
            f"{words(row.th)} / {words(row.select_one('.mv-id'))}",
            f"{words(card.h2)} / {words(card.select_one('.line-of'))}",
            words(page.select_one("#mvSay strong")),
        ]

    # FITS_M1 is the one who needs a place here.
    assert shown(mv.GAIN) == [f"Sample {mv.GAIN} / {mv.GAIN} MVP"] * 2 + [
        f"Sample {mv.FITS_M1} (MVP) can take CS901 in M1, and nothing else changes."
    ]
    both = Student.objects.filter(student_id__in=(mv.GAIN, mv.FITS_M1))
    both.update(name="")
    assert shown(mv.GAIN) == [f"{mv.GAIN} / {mv.GAIN} MVP"] * 2 + [
        f"{mv.FITS_M1} (MVP) can take CS901 in M1, and nothing else changes."
    ]
    # No section is open to a student of no programme.
    both.update(program="")
    assert shown(mv.GAIN) == [f"{mv.GAIN} / {mv.GAIN}"] * 2 + [
        f"No section of CS901 is open to {mv.FITS_M1}."
    ]


def test_the_numbers_say_better_or_worse_only_where_somebody_would_notice(world, people, m1):
    def compared(sid: int, **query) -> list[str]:
        page = read(people.head, m1, student=sid, **query)
        return [words(tr) for tr in page.select("#mvCard .mv-cmp tbody tr")]

    assert compared(mv.GAIN) == [
        "On campus 4 days 2 days (better)",
        "Waiting none 10 min",
        "First class 08:00 08:40 (better)",
        "Last class ends 09:55 11:15 (worse)",
    ]
    # And as a colour and an icon, for the eye.
    after = read(people.head, m1, student=mv.GAIN).select(".mv-cmp tbody td:last-child")
    assert [(td.get("data-r"), icon(td)) for td in after] == [
        ("up", "check"),
        (None, ""),
        ("up", "check"),
        ("down", "warning"),
    ]
    # Ten minutes later in the morning are not said to be better, and twenty less waiting are.
    row = mv.add_section("CS901 M5", "SUN/TUE 08:10-09:25")
    mv.register(mv.NEW, row)
    assert compared(mv.SAME, to=row.pk) == [
        "On campus 2 days 2 days",
        "Waiting 30 min 10 min (better)",
        "First class 08:00 08:10",
        "Last class ends 11:45 11:45",
    ]
    # What does not change is grey in both weeks.
    page = read(people.head, m1, student=mv.SAME, to=row.pk)
    for key in ("mvNow", "mvAfter"):
        assert {c["code"]: (c["kind"], c["hue"]) for c in week(page, key)} == {
            "CS901": ("chg" if key == "mvAfter" else "own", 3),
            "CS903": ("own", 0),
        }


def test_another_way_for_the_student_is_one_press_away(people, m1):
    page = read(people.head, m1, student=mv.WITH_ONE)
    others = page.select(".mv-else li")
    assert [words(li) for li in others] == [
        "CS901 M1 › M11 3 days on campus · No waiting in the week",
        "CS901 M1 › M3 4 days on campus · No waiting in the week",
    ]
    chosen = read(people.head, others[1].a["href"])
    assert asked_by(others[1].a) == {"student": str(mv.WITH_ONE), "way": "3"}
    assert words(chosen.select_one(".mv-card-h > .mv-chs")) == "CS901 from M1 to M3"
    assert [words(li)[:15] for li in chosen.select(".mv-else li")] == [
        "CS901 M1 › M2, ",
        "CS901 M1 › M11 ",
    ]
    assert "Make the change in the portal." in words(chosen.select_one(".mv-steps"))
    # The list goes on showing the best way, and a number there is no way for is the last one.
    assert cells(chosen, mv.WITH_ONE) == cells(page, mv.WITH_ONE)
    far = read(people.head, m1, student=mv.WITH_ONE, way=99)
    assert words(far.select_one(".mv-card-h > .mv-chs")) == "CS901 from M1 to M3"
    for odd in ("0", "-1", "x", "1"):
        assert week(read(people.head, m1, student=mv.WITH_ONE, way=odd), "mvAfter") == week(
            page, "mvAfter"
        )


def test_who_would_lose_or_cannot_move_gets_no_steps(people, m1):
    loses = read(people.head, m1, group="lose").select_one("#mvCard")
    assert loses.select(".mv-cmp") and not loses.select(".mv-steps")
    page = read(people.head, m1, student=mv.CLASH)
    card = page.select_one("#mvCard")
    assert not card.select(".mv-cmp, .mv-steps, .mv-else, #mvAfter, .mv-chs")
    assert words(card.select_one(".mv-why")) == cells(page, mv.CLASH)[0]
    assert copy.strings("en")["nothing_fits"] in words(card)
    # Over the list, where others have another reason, no reason is given.
    assert behind(page, "mvOrder").startswith(copy.strings("en")["order_cannot"])
    # What is in the way is in colour, and the rest of the week is not.
    hues = {c["code"]: c["hue"] for c in week(page, "mvNow")}
    assert hues == {"CS901": 3, "CS904": 1, "CS905": 1, "CS906": 1}
    assert copy.strings("en")["key_in_the_way"] in card.select_one(".mv-key").get_text()
    alone = read(people.head, m1, student=mv.ONLY).select_one("#mvCard")
    assert not alone.select(".mv-key, .mv-fits, .mv-record")


def test_a_long_list_of_clashes_is_cut_with_a_word_about_the_rest(world, people, m1):
    for n in range(21, 25):
        row = mv.add_section(f"CS901 M{n}", "MON 10:40-11:40")
        mv.register(mv.more_like(world, mv.SEATED, 1, first=4789100 + n)[0], row)
    page = read(people.head, m1, student=mv.CLASH)
    lines = [words(li) for li in page.select("#mvCard .mv-why li")]
    assert len(lines) == 6 and lines[-1] == "and 2 more"
    assert cells(page, mv.CLASH)[0] == " ".join(lines)
    # One over five is simply said.
    StudentTermSection.objects.filter(term_section=row).delete()
    page = read(people.head, m1, student=mv.CLASH)
    assert len(page.select("#mvCard .mv-why li")) == 6
    assert "more" not in words(page.select_one("#mvCard .mv-why"))
    assert len(page.select(".mv-list .mv-why")[0].select("li")) == 6


def test_that_nothing_fits_is_said_only_where_everything_was_compared(world, people, m1):
    def said_beside_it() -> list[str]:
        page = read(people.head, m1, student=mv.CLASH)
        return [words(note) for note in page.select("#mvCard .mv-why ~ .mv-fits")]

    assert said_beside_it() == [copy.strings("en")["nothing_fits"]]
    world.sections["CS901 M11"].meetings.update(start_time="")
    assert said_beside_it() == []


@pytest.fixture
def might(world) -> str:
    """Only CS904 keeps some of them out of M3, and one of its other sections has a class at a
    time that nobody can read. What the pages say of it."""
    row = mv.add_section("CS904 M9", "FRI 08:00-09:00; FRI 10:00-11:00")
    mv.register(mv.SEATED, row)
    row.meetings.filter(start_time="10:00").update(start_time="")
    return "M3 might do if CS904 changes its section, but what is on file is not enough to be sure."


def test_a_section_that_might_do_is_named_where_nothing_does(people, m1, might):
    page = read(people.head, m1, student=mv.CLASH)
    assert cells(page, mv.CLASH)[0].endswith(might)
    card = words(page.select_one("#mvCard"))
    assert might in card and copy.strings("en")["nothing_fits"] not in card
    page = read(people.head, m1, need=mv.NOTHING)
    assert said(page).startswith("What is on file does not say whether Sample")
    assert "M3 clashes with CS904" in said(page) and notes(page) == [might]
    assert page.select_one("#mvSay")["data-kind"] == "info"


@pytest.mark.parametrize(
    ("label", "answer"),
    [
        (
            "M1",
            " does not fit in M1. Only M2 would do, of the sections that could be compared, and",
        ),
        ("M2", " fits only in M2, of the sections that could be compared. It is full, so one"),
        # Of the very section that might do nothing is claimed.
        ("M3", " fits only in M2, of the sections that could be compared. It is full, so one"),
    ],
)
def test_a_section_that_might_do_is_named_beside_one_that_does(world, people, might, label, answer):
    page = read(people.head, mv.url(world.sections[f"CS901 {label}"]), need=mv.FITS_M2, limit=2)
    assert said(page).startswith(f"Sample {mv.FITS_M2} (MVP){answer}") and might in notes(page)


@LANGUAGES
def test_what_cannot_be_checked_here_is_said(people, m1, language):
    page = read(people.head, m1, language, student=mv.BY_HAND)
    row = page.select_one(f"#mvStudent-{mv.BY_HAND}").find_parent("tr")
    assert words(row.select_one(".alert-chip")) == copy.strings(language)["by_hand"]
    assert plain(copy.text("untimed", language, courses="CS907")) in words(
        page.select_one("#mvCard")
    )
    other = page.select_one(f"#mvStudent-{mv.GAIN}").find_parent("tr")
    assert not other.select(".mv-tags")


@LANGUAGES
def test_a_standing_worth_knowing_is_beside_the_name(people, m1, language):
    Student.objects.filter(student_id=mv.GAIN).update(status="ACTIVE WITH ACADEMIC WARNING 2")
    page = read(people.head, m1, language, student=mv.GAIN)
    warning = {"en": "Academic warning 2", "ar": "إنذار أكاديمي 2"}[language]
    row = page.select_one(f"#mvStudent-{mv.GAIN}").find_parent("tr")
    assert [words(tag) for tag in row.select(".alert-chip")] == [warning]
    assert words(page.select_one(".mv-card-h .alert-chip")) == warning


def test_the_students_may_go_to_one_section_only(world, people, m1):
    m3 = world.sections["CS901 M3"]
    page = read(people.head, m1, to=m3.pk)
    assert [words(option) for option in page.select("#mvTo option")] == [
        "To any section",
        "Only to M2",
        "Only to M3",
        "Only to M11",
    ]
    assert words(page.select_one("#mvTo option[selected]")) == "Only to M3"
    assert groups(page) == {"gain": 0, "same": 4, "lose": 0, "cannot": 4}
    assert {cells(page, sid)[0] for sid in listed(page)} == {"CS901 from M1 to M3"}
    # Every link of the list keeps it, and another section starts afresh.
    for a in page.select(".mv-tabs a, .mv-list tbody a, .mv-else a"):
        assert asked_by(a)["to"] == str(m3.pk), a
    assert not [a for a in page.select(".mv-sec a") if "to" in asked_by(a)]
    page = read(people.head, m1, to=m3.pk, student=mv.ONLY)
    assert cells(page, mv.ONLY) == ["M3 is not open to them."]
    # A section of another course, this one itself or no section at all is no choice.
    for odd in (world.sections["CS902 M1"].pk, world.sections["CS901 M1"].pk, "x", 10**25):
        assert not read(people.head, m1, to=odd).select("#mvTo option[selected]")


# ── somebody who needs a place ───────────────────────────────────


def said(page: BeautifulSoup) -> str:
    """The answer with its links, without what it leaves open."""
    say = BeautifulSoup(str(page.select_one("#mvSay")), "html.parser")
    for note in say.select(".mv-open, .mv-record"):
        note.decompose()
    return words(say)


def notes(page: BeautifulSoup) -> list[str]:
    """What the answer leaves open."""
    return [words(note) for note in page.select("#mvSay .mv-open")]


def written(answer: str, programme: str = mv.OWN) -> str:
    """An answer about SAMPLE as the pages write a name, with the programme after it."""
    return answer.replace("SAMPLE", f"Sample ({programme})")


@pytest.mark.parametrize(
    ("sid", "limit", "kind", "answer", "arabic"),
    [
        (
            mv.FITS_ANY,
            2,
            "ok",
            "Nobody has to move. SAMPLE can take CS901 in M11 or M3, where there is a place, and"
            " nothing else changes.",
            "لا حاجة إلى نقل أحد. يمكن تسجيل SAMPLE في CS901 في الشعبة M11 أو M3، وفيها مقعد، دون"
            " تغيير أي مقرر آخر.",
        ),
        (
            mv.CHANGES,
            9,
            "ok",
            "Nobody has to move. SAMPLE can take CS901 in M2, where there is a place, if one of"
            " their other courses changes its section.",
            "لا حاجة إلى نقل أحد. يمكن تسجيل SAMPLE في CS901 في الشعبة M2، وفيها مقعد، إذا تغيّرت"
            " شعبة أحد المقررات الأخرى.",
        ),
        (
            mv.FITS_ANY,
            "",
            "info",
            "SAMPLE can take CS901 in M2, M11, M1 or M3, and nothing else changes. Only the portal"
            " knows whether there is a free seat. If there is none, somebody has to leave.",
            "يمكن تسجيل SAMPLE في CS901 في الشعبة M2، M11، M1 أو M3 دون تغيير أي مقرر آخر. لا"
            " يُعرف وجود مقعد شاغر إلا من البوابة. وإن لم يوجد، فلا بد أن يترك أحد مقعده.",
        ),
        (
            mv.CHANGES,
            "",
            "info",
            "SAMPLE can take CS901 in M2, if one of their other courses changes its section. Only"
            " the portal knows whether there is a free seat. If there is none, somebody has to"
            " leave.",
            "يمكن تسجيل SAMPLE في CS901 في الشعبة M2 إذا تغيّرت شعبة أحد المقررات الأخرى. لا يُعرف"
            " وجود مقعد شاغر إلا من البوابة. وإن لم يوجد، فلا بد أن يترك أحد مقعده.",
        ),
        (
            mv.FITS_M1,
            9,
            "warn",
            "SAMPLE fits only in M1. It is full, so one student has to leave it. See the week with"
            " this place",
            "لا تناسب SAMPLE إلا الشعبة M1. وهي ممتلئة، فلا بد أن يتركها طالب واحد. عرض الأسبوع مع"
            " هذا المقعد",
        ),
        (
            mv.FITS_ANY,
            1,
            "warn",
            "SAMPLE fits only in M11, M3, M2 and M1, and all of them are full. So at least one"
            " student has to leave one of them. See the week with this place",
            "لا تناسب SAMPLE إلا الشعب M11، M3، M2 وM1، وكلها ممتلئة. فلا بد أن يترك طالب واحد"
            " على الأقل إحداها. عرض الأسبوع مع هذا المقعد",
        ),
        (
            # Nine students where seven may sit: a place comes free when the third has left.
            mv.FITS_M1,
            7,
            "warn",
            "SAMPLE fits only in M1. It is full, so 3 students have to leave it. See the week with"
            " this place",
            "لا تناسب SAMPLE إلا الشعبة M1. وهي ممتلئة، فلا بد أن يتركها 3 طلاب. عرض الأسبوع مع"
            " هذا المقعد",
        ),
        (
            mv.FITS_M2,
            1,
            "warn",
            "SAMPLE does not fit in M1. Only M2 would do, and it is full, so 2 students have to"
            " leave it.",
            "الشعبة M1 لا تناسب SAMPLE. لا تناسب إلا M2، وهي ممتلئة، فلا بد أن يتركها طالبان.",
        ),
        (
            mv.FITS_M2,
            2,
            "warn",
            "SAMPLE does not fit in M1. Only M2 would do, and it is full, so one student has to"
            " leave it.",
            "الشعبة M1 لا تناسب SAMPLE. لا تناسب إلا M2، وهي ممتلئة، فلا بد أن يتركها طالب واحد.",
        ),
        (
            mv.CHANGES,
            2,
            "warn",
            "SAMPLE does not fit in M1. Only M2 would do, and it is full, so one student has to"
            " leave it. One of their other courses has to change its section as well.",
            "الشعبة M1 لا تناسب SAMPLE. لا تناسب إلا M2، وهي ممتلئة، فلا بد أن يتركها طالب واحد."
            " ويلزم أيضًا تغيير شعبة أحد المقررات الأخرى.",
        ),
        (
            mv.NOTHING,
            9,
            "warn",
            "No section of CS901 fits the week of SAMPLE. Changing one of their other courses does"
            " not help either, and nor does moving somebody else. M1 clashes with CS908 M2 clashes"
            " with CS905 M3 clashes with CS904 M11 clashes with CS906",
            "لا تناسب أي شعبة من CS901 أسبوع SAMPLE. ولا يفيد تغيير أحد المقررات الأخرى ولا نقل"
            " طالب آخر. M1 تتعارض مع CS908 M2 تتعارض مع CS905 M3 تتعارض مع CS904 M11 تتعارض مع"
            " CS906",
        ),
        (
            mv.SEATED,
            9,
            "ok",
            "SAMPLE has a place in CS901 already, in section M2. See what a move to M1 would do to"
            " their week",
            "لدى SAMPLE مقعد في CS901 بالفعل، في الشعبة M2. عرض أثر الانتقال إلى M1 على الأسبوع",
        ),
        (
            mv.NEW,
            2,
            "ok",
            "Nobody has to move. SAMPLE can take CS901 in M11 or M3, where there is a place, and"
            " nothing else changes.",
            "لا حاجة إلى نقل أحد. يمكن تسجيل SAMPLE في CS901 في الشعبة M11 أو M3، وفيها مقعد، دون"
            " تغيير أي مقرر آخر.",
        ),
    ],
    ids=lambda value: str(value) if isinstance(value, int) else None,
)
def test_who_needs_a_place_gets_a_straight_answer(people, m1, sid, limit, kind, answer, arabic):
    Student.objects.filter(student_id=sid).update(name="SAMPLE")
    page = read(people.head, m1, need=sid, limit=limit)
    assert said(page) == written(answer)
    about = page.select_one("#mvSay")
    assert about["data-kind"] == kind
    # For the eye: a colour and an icon.
    signs = {"ok": ("done", "check"), "info": ("info", "info"), "warn": ("warning", "warning")}
    assert (about["data-tone"], icon(about)) == signs[kind]
    # The name leads to their record.
    who = about.select_one(".page-note-words a")
    assert who["href"] == reverse("advisor_portfolio_student_graduation_page", args=[sid])
    # Only a list of what clashes is a list.
    assert bool(page.select("#mvSay ul")) == (sid == mv.NOTHING)
    assert said(read(people.head, m1, "ar", need=sid, limit=limit)) == written(arabic)


SHY_OF_M1 = 4789701
OF_OWN_2 = 4789702


@pytest.mark.parametrize(
    ("label", "sid", "limit", "unread", "answer", "arabic"),
    [
        (
            "M2",
            mv.FITS_M2,
            2,
            "M3",
            "SAMPLE fits only in M2, of the sections that could be compared. It is full, so one"
            " student has to leave it.",
            "لا تناسب SAMPLE إلا الشعبة M2، من بين الشعب التي أمكنت مقارنتها. وهي ممتلئة، فلا بد أن"
            " يتركها طالب واحد.",
        ),
        (
            "M1",
            mv.FITS_M2,
            2,
            "M3",
            "SAMPLE does not fit in M1. Only M2 would do, of the sections that could be compared,"
            " and it is full, so one student has to leave it.",
            "الشعبة M1 لا تناسب SAMPLE. لا تناسب إلا M2، من بين الشعب التي أمكنت مقارنتها، وهي"
            " ممتلئة، فلا بد أن يتركها طالب واحد.",
        ),
        # Nothing is claimed of the very section that could not be compared.
        (
            "M3",
            mv.FITS_M2,
            2,
            "M3",
            "SAMPLE fits only in M2, of the sections that could be compared. It is full, so one"
            " student has to leave it.",
            "لا تناسب SAMPLE إلا الشعبة M2، من بين الشعب التي أمكنت مقارنتها. وهي ممتلئة، فلا بد أن"
            " يتركها طالب واحد.",
        ),
        (
            "M3",
            SHY_OF_M1,
            1,
            "M3",
            "SAMPLE fits only in M11 and M2, of the sections that could be compared, and all of"
            " them are full. So at least one student has to leave one of them.",
            "لا تناسب SAMPLE إلا الشعب M11 وM2، من بين الشعب التي أمكنت مقارنتها، وكلها ممتلئة. فلا"
            " بد أن يترك طالب واحد على الأقل إحداها.",
        ),
        (
            "M1",
            SHY_OF_M1,
            1,
            "M3",
            "SAMPLE does not fit in M1. Only M11 and M2 would do, of the sections that could be"
            " compared, and all of them are full, so at least one student has to leave one of"
            " them.",
            "الشعبة M1 لا تناسب SAMPLE. لا تناسب إلا M11 وM2، من بين الشعب التي أمكنت مقارنتها،"
            " وكلها ممتلئة، فلا بد أن يترك طالب واحد على الأقل إحداها.",
        ),
        # A section of other programmes is not one that does not fit.
        (
            "M3",
            OF_OWN_2,
            9,
            "",
            "M3 is not open to SAMPLE. Only M1 would do, and it is full, so one student has to"
            " leave it.",
            "الشعبة M3 غير متاحة لـSAMPLE. لا تناسب إلا M1، وهي ممتلئة، فلا بد أن يتركها طالب"
            " واحد.",
        ),
    ],
)
def test_no_more_is_said_than_was_compared(
    world, people, label, sid, limit, unread, answer, arabic
):
    mv.add_student(SHY_OF_M1)
    mv.register(SHY_OF_M1, world.sections["CS908 M1"])
    mv.add_student(OF_OWN_2, mv.OWN_2)
    Student.objects.filter(student_id=sid).update(name="SAMPLE")
    if unread:
        world.sections[f"CS901 {unread}"].meetings.update(start_time="")
    for language, expected in (("en", answer), ("ar", arabic)):
        page = read(
            people.head, mv.url(world.sections[f"CS901 {label}"]), language, need=sid, limit=limit
        )
        assert said(page).startswith(written(expected, mv.OWN_2 if sid == OF_OWN_2 else mv.OWN))


@pytest.mark.parametrize(
    ("limit", "english", "arabic"),
    [
        (
            3,
            "CS901 in M11 or M3, where there is a place, and nothing else changes. If one of their"
            " other courses changes its section, M2 would do too.",
            "CS901 في الشعبة M11 أو M3، وفيها مقعد، دون تغيير أي مقرر آخر. وإذا تغيّرت شعبة أحد"
            " المقررات الأخرى، فيمكن ذلك أيضًا في M2.",
        ),
        (
            "",
            "CS901 in M11, M1 or M3, and nothing else changes. If one of their other courses"
            " changes its section, M2 would do too. Only the portal",
            "CS901 في الشعبة M11، M1 أو M3 دون تغيير أي مقرر آخر. وإذا تغيّرت شعبة أحد المقررات"
            " الأخرى، فيمكن ذلك أيضًا في M2. لا يُعرف",
        ),
    ],
)
def test_a_place_that_costs_a_second_change_is_named_last(
    world, people, m1, limit, english, arabic
):
    mv.register(mv.NEW, world.sections["CS902 M2"])
    assert english in said(read(people.head, m1, need=mv.NEW, limit=limit))
    assert arabic in said(read(people.head, m1, "ar", need=mv.NEW, limit=limit))


def test_a_student_no_section_is_open_to_is_told_with_their_programme(people, m1):
    page = read(people.admin, m1, need=mv.CLOSED)
    assert said(page) == (
        f"No section of CS901 is open to Sample {mv.CLOSED}. Their programme is {mv.NOWHERE}."
    )
    assert notes(page) == ["No course is registered for them this term."]
    assert not page.select("#mvWays") and page.select("#mvWho")


def test_a_student_who_is_not_theirs_is_answered_like_a_number_nobody_has(people, m1):
    """Or the page would tell a head of department who is a student, and in what."""

    def answer(number: int, language: str) -> str:
        page = read(people.head, m1, language, need=number)
        return str(page.main).replace(str(number), "N")

    for language in ("en", "ar"):
        for foreign in (mv.OUTSIDE, mv.CLOSED):
            assert answer(foreign, language) == answer(mv.NOBODY, language)
        assert copy.strings(language)["need_not_yours"] in answer(mv.NOBODY, language)
    # Who may see everybody is told that there is nobody.
    page = read(people.admin, m1, need=mv.NOBODY)
    assert words(page.select_one("#mvNeedError")) == copy.strings("en")["need_unknown"]


@pytest.mark.parametrize(
    ("typed", "key"),
    [
        ("44x", "need_not_number"),
        (HOSTILE, "need_not_number"),
        ("²", "need_not_number"),
        ("0", "need_not_yours"),
        (str(2**31), "need_not_yours"),
        ("9" * 20, "need_not_yours"),
    ],
)
def test_a_number_that_cannot_be_one_is_said_under_the_field(people, m1, typed, key):
    page = read(people.head, m1, need=typed)
    assert words(page.select_one("#mvNeedError")) == copy.strings("en")[key]
    field = page.select_one("#mvNeedField")
    assert field["aria-invalid"] == "true" and field["aria-describedby"] == "mvNeedError"
    assert not page.select("#mvSay, #mvWays") and page.select("#mvWho")


def test_digits_from_an_arabic_keyboard_and_spaces_are_the_same_number(people, m1):
    arabic = "".join(chr(0x0660 + int(digit)) for digit in str(mv.FITS_M1))
    page = read(people.head, m1, need=f" {arabic[:3]} {arabic[3:]} ", limit=9)
    assert said(page).startswith(f"Sample {mv.FITS_M1} (MVP) fits only in M1.")
    assert page.select_one("#mvNeedField")["value"] == str(mv.FITS_M1)


def test_the_record_warns_and_refuses_nothing(people, m1):
    page = read(people.head, m1, need=mv.FITS_ANY, limit=2)
    assert words(page.select_one("#mvRecord")) == (
        "From their record: CS901 needs CS801 passed first"
    )
    assert page.select("#mvWays")
    assert not read(people.head, m1, need=mv.FITS_M1).select("#mvRecord")
    # Nor where the student has the place already.
    mv.record(mv.SEATED, "CS901", "passed")
    assert not read(people.head, m1, need=mv.SEATED).select("#mvRecord")


def test_what_the_answer_leaves_open_is_said_under_it(world, people, m1):
    m3 = mv.url(world.sections["CS901 M3"])
    # LAB sits in M1 and in M11. Whoever comes new may need both, whichever is open here.
    twice = (
        "Some students sit in two sections of CS901, such as a lecture and its lab. Please check"
        " whether both are needed."
    )
    assert notes(read(people.head, m1, need=mv.FITS_ANY)) == [twice]
    assert notes(read(people.head, m3, need=mv.FITS_ANY)) == [twice]
    assert notes(read(people.head, m1, need=mv.NOTHING)) == []
    # Nobody of the women does.
    mv.add_student(4789801, side="F")
    page = read(people.head, mv.url(world.sections["CS901 F1"]), need=4789801)
    assert page.select("#mvWays") and notes(page) == [copy.strings("en")["need_no_registration"]]
    StudentTermSection.objects.filter(
        student_id=mv.LAB, term_section=world.sections["CS901 M1"]
    ).delete()
    assert notes(read(people.head, m1, need=mv.FITS_ANY)) == []
    # A course of theirs, and then a section of this one, without all of its times.
    mv.register(mv.FITS_ANY, world.sections["CS907 M1"])
    by_hand = "Class times are missing or incomplete for CS907. Please check them by hand."
    assert notes(read(people.head, m3, need=mv.FITS_ANY)) == [by_hand]
    world.sections["CS901 M11"].meetings.update(start_time="")
    assert notes(read(people.head, m3, need=mv.FITS_ANY)) == [
        "Not compared, because class times are missing or incomplete: M11",
        by_hand,
    ]
    # Where nothing else would do, nobody can say that nothing fits.
    page = read(people.head, m3, need=mv.NOTHING)
    assert said(page).startswith("What is on file does not say whether Sample")
    assert "M1 clashes with CS908" in said(page)
    assert page.select_one("#mvSay")["data-kind"] == "info"
    # Registered on the other side, they have a place, and one of the two records is wrong.
    mv.register(mv.FITS_M2, world.sections["CS901 F1"])
    page = read(people.head, m1, need=mv.FITS_M2)
    assert "has a place in CS901 already, in section F1" in said(page)
    assert notes(page)[0].startswith("Registered on the other side of the college: CS901 F1.")
    there = read(people.head, page.select_one("#mvSay > a")["href"])
    assert cells(there, mv.FITS_M2)[0].startswith("Registered on the other side of the college")
    row = there.select_one(f"#mvStudent-{mv.FITS_M2}").find_parent("tr")
    assert words(row.select_one(".alert-chip")) == copy.strings("en")["by_hand"]
    # It is the reason there, and is not said a second time as a remark.
    assert words(there.select_one("#mvCard")).count("other side of the college") == 1


def test_who_is_registered_on_the_other_side_only_is_not_said_to_have_nothing(world, people, m1):
    nothing = copy.strings("en")["need_no_registration"]
    assert notes(read(people.head, m1, need=mv.NEW))[1:] == [nothing]
    mv.register(mv.NEW, mv.add_section("CS908 F1", "FRI 08:00-09:00"))
    (note,) = notes(read(people.head, m1, need=mv.NEW))[1:]
    assert note.startswith("Registered on the other side of the college: CS908 F1.")


def test_a_record_without_a_side_is_named_as_the_reason(people, m1):
    Student.objects.filter(student_id=mv.NEW).update(section="")
    assert said(read(people.head, m1, need=mv.NEW)) == (
        f"No section of CS901 is open to Sample {mv.NEW}. Their record does not say whether they"
        " study with the male or the female students."
    )


def test_a_section_of_the_other_course_with_this_code_is_no_place_for_them(world, people, m1):
    """Although it is open to their programme by the links on record."""
    gardens = mv.add_section("CS901 M20", "FRI 08:00-09:00", course_name="الحدائق")
    mv.register(mv.NEW, gardens)
    page = read(people.head, m1, need=mv.FITS_ANY)
    assert "M20" not in main(page) and "M20" not in words(page.select_one(".mv-secs"))
    assert notes(page)[0] == (
        "More than one course has the code CS901 this term. This page is about Shapes of Data, so"
        " please check that this is the one in their plan."
    )
    # Who sits in the other has a place under the code, and is followed there.
    # Who sits in this one is in the right one.
    assert not notes(read(people.head, m1, need=mv.GAIN))
    page = read(people.head, m1, need=mv.NEW)
    assert "has a place in CS901 already, in section M20" in said(page) and notes(page)
    (link,) = page.select("#mvSay > a")
    assert words(link) == "See their week, and where they could go"
    assert link["href"].startswith(mv.url(gardens)) and "to" not in asked_by(link)


def test_the_ways_to_give_the_place_have_their_week(people, m1):
    page = read(people.head, m1, need=mv.CHANGES, limit=9)
    ways = page.select_one("#mvWays")
    assert not page.select("#mvWho") and week(page, "mvWeek")
    assert [
        [words(part) for part in li.select(":scope > span")] for li in ways.select(".mv-ways li")
    ] == [["CS901 in M2", "CS902 changes from M2 to M1", "2 h 25 min waiting in the week"]]
    kinds = {(c["code"], c["section"]): c["kind"] for c in week(page, "mvWeek")}
    assert kinds == {
        ("CS901", "M2"): "new",
        ("CS902", "M1"): "chg",
        ("CS904", "M1"): "own",
        ("CS906", "M1"): "own",
        ("CS908", "M1"): "own",
    }
    # Every course has a colour of its own here.
    hues = {c["code"]: c["hue"] for c in week(page, "mvWeek")}
    assert len(set(hues.values())) == 5 and hues["CS901"] == 3
    assert words(ways.select_one(".mv-for")) == f"Sample {mv.CHANGES} needs CS901 · 3 hours"
    assert words(ways.select_one(".wk-lg h3")) == f"The week of Sample {mv.CHANGES}"
    assert [words(li) for li in ways.select(".mv-changes li")] == [
        "Add CS901 M2 Shapes of Data Mon, Wed 10:00–11:15",
        "Change section CS902 from M2 to M1 Signals Mon, Wed 08:40–09:55",
    ]
    assert words(ways.select_one(".mv-stays")) == "Stays the same: CS904 M1 · CS906 M1 · CS908 M1"
    facts = {words(div.dt): words(div.dd) for div in ways.select("dl.facts > div")}
    # 2 + 2 + 2 + 3 hours registered, and 3 for the course.
    assert facts["Hours"] == "12 hours" and facts["On campus"] == "5 days"
    # Day by day in words, for a phone and for a page without its script: what moves stands out.
    assert by_day(ways)["Monday"] == ["08:40 09:55 CS902 M1 10:00 11:15 CS901 M2"]
    assert len(ways.select(".wk-day[data-day=MON] .mv-moved")) == 2
    assert not ways.select(".wk-day[data-day=THU] .mv-moved")
    # The week is a large one, and plan-week.js draws the key of the marks it has.
    assert not ways.select("[data-week][data-size]")
    assert json.loads(ways.select_one(".wk > .wk-lg")["data-marks"]) == {
        "new": "added",
        "chg": "another section",
        "own": "as registered now",
    }
    # Of somebody without any other course nothing changes, and nothing stays the same.
    page = read(people.head, m1, need=mv.NEW, limit=9)
    assert not page.select("#mvWays .mv-stays")
    assert {c["kind"] for c in week(page, "mvWeek")} == {"new"}


def test_a_way_is_chosen_by_its_number(people, m1):
    page = read(people.head, m1, need=mv.FITS_ANY, limit=2)
    tabs = page.select(".mv-ways a")
    assert [words(tab) for tab in tabs] == [
        f"CS901 in {label}" for label in ("M11", "M3", "M2", "M1")
    ]
    assert [words(li.select_one(".alert-chip")) for li in page.select(".mv-ways li")] == [
        "",
        "",
        "Full",
        "Full",
    ]
    assert tabs[0]["aria-current"] == "true" and "way" not in asked_by(tabs[0])
    assert not page.select("#mvWays .mv-more")
    third = read(people.head, tabs[2]["href"])
    (current,) = third.select(".mv-ways [aria-current]")
    assert current["id"] == "mvWay-3"
    assert third.select(".mv-ways [data-current]") == [current.find_parent("li")]
    assert {c["section"] for c in week(third, "mvWeek") if c["kind"] == "new"} == {"M2"}
    # Beyond the last there is the last.
    last = read(people.head, m1, need=mv.FITS_ANY, limit=2, way=9)
    assert last.select_one(".mv-ways [aria-current]")["id"] == "mvWay-4"


@pytest.mark.parametrize(
    ("limit", "way", "bar", "leaves"),
    [
        (2, 1, f"Sample {mv.FITS_ANY} gets the place, and nobody has to move", "M1"),
        (2, 3, "First, one student has to leave M2", "M2"),
        (1, 3, "First, 2 students have to leave M2", "M2"),
        ("", 1, "Is there a free seat in M2?", "M2"),
    ],
)
def test_the_bar_says_what_has_to_happen_first(world, people, m1, limit, way, bar, leaves):
    page = read(people.head, m1, need=mv.FITS_ANY, limit=limit, way=way, show="ways")
    assert words(page.select_one("#mvBar strong")) == bar
    link = page.select_one("#mvBar a")
    assert words(link) == f"See who could leave {leaves}"
    # The one thing to do is the button that stands out, and only then.
    assert ("btn-primary" in link["class"]) == bar.startswith("First")
    assert link["href"].startswith(mv.url(world.sections[f"CS901 {leaves}"]))
    # There the same student is still the one who needs the place.
    there = read(people.head, link["href"])
    assert there.select("#mvWho") and not there.select("#mvWays")
    assert there.select_one("#mvNeedField")["value"] == str(mv.FITS_ANY)


def test_who_needs_the_place_is_not_one_of_the_students_of_the_section(people, m1):
    page = read(people.head, m1, need=mv.FITS_M1, limit=9)
    assert groups(page) == groups(read(people.head, m1))
    assert "real week: 8 students" in behind(page, "mvOrder")
    assert mv.FITS_M1 not in listed(page)


def test_the_last_step_is_for_who_would_take_this_very_place(people, m1):
    def steps(needs: int) -> list[str]:
        page = read(people.head, m1, need=needs, limit=9, show="leave", student=mv.GAIN)
        return [words(li) for li in page.select(".mv-steps li")]

    assert steps(mv.FITS_M1)[-1].startswith(f"Register Sample {mv.FITS_M1} in CS901 M1 at once")
    # A free place in M1 is of no use to somebody whom only M2 suits.
    assert len(steps(mv.FITS_M2)) == 3 and "Register" not in " ".join(steps(mv.FITS_M2))


def test_the_last_step_counts_who_still_has_to_leave_and_names_the_second_change(world, people, m1):
    def last(url: str, language: str = "en", **query) -> str:
        page = read(people.head, url, language, show="leave", **query)
        return words(page.select(".mv-steps li")[-1])

    # Nine students where eight or seven may sit: when one has left there is no place yet.
    for limit, students in ((8, "1 student"), (7, "2 students")):
        assert last(m1, need=mv.FITS_M1, limit=limit, student=mv.GAIN) == (
            f"Still to leave CS901 M1 before there is a place for Sample {mv.FITS_M1}: {students}."
        )
    m2, asked = mv.url(world.sections["CS901 M2"]), {"need": mv.CHANGES, "limit": 2}
    # A seat in the other course is looked for before anybody leaves.
    page = read(people.head, m2, show="leave", student=mv.M2_TOO, **asked)
    assert words(page.select(".mv-steps li")[1]) == (
        "Look in the portal for a free seat in CS901 M11 (1 student) and CS902 M1 (5 students)."
    )
    assert last(m2, student=mv.M2_TOO, **asked) == (
        f"Change CS902 of Sample {mv.CHANGES} from M2 to M1 and register them in CS901 M2, both at"
        " once, before somebody else takes the seat."
    )
    assert last(m2, "ar", student=mv.M2_TOO, **asked) == (
        f"تغيير CS902 لـSample {mv.CHANGES} من M2 إلى M1 مع التسجيل في CS901 M2 مباشرة، قبل أن"
        " يُشغل المقعد."
    )


def test_many_ways_are_shown_six_at_first(world, people, m1):
    for n in range(21, 25):
        mv.add_student(4789100 + n)
        mv.register(4789100 + n, mv.add_section(f"CS901 M{n}", f"THU {n - 9}:00-{n - 9}:50"))
    page = read(people.head, m1, need=mv.FITS_ANY)
    assert len(page.select(".mv-ways li")) == 6
    link = page.select_one("#mvWays .mv-more a")
    assert words(link) == "Show all 8 ways"
    assert len(read(people.head, link["href"]).select(".mv-ways li")) == 8
    # The seventh was asked for, so it is there to be seen.
    seventh = read(people.head, m1, need=mv.FITS_ANY, way=7)
    assert len(seventh.select(".mv-ways li")) == 8
    assert seventh.select_one(".mv-ways [aria-current]")["id"] == "mvWay-7"


# ── what the links carry on ──────────────────────────────────────


def test_a_link_keeps_what_was_asked_and_drops_what_it_replaces(world, people, m1):
    asked = {"limit": "9", "need": str(mv.FITS_M1)}
    page = read(people.head, m1, **asked, group="same", show="leave", way="2", all="1")
    for section in page.select(".mv-sec a"):
        assert asked_by(section) == asked
    # A list that was opened whole stays whole when one of its students is pressed.
    student = page.select_one(".mv-list tbody a")
    assert asked_by(student) == {**asked, "student": str(mv.SAME), "show": "leave", "all": "1"}
    assert asked_by(page.select_one("#mvGroup-lose")) == {**asked, "group": "lose", "show": "leave"}
    assert asked_by(page.select_one("#mvNeedClear")) == {"limit": "9", "group": "same", "all": "1"}
    (see,) = page.select("#mvSay > a")
    ways = read(people.head, see["href"])
    assert asked_by(see) == {**asked, "show": "ways", "all": "1"} and ways.select("#mvWays")
    # The form carries the student whose week is open, and not the group beside them.
    page = read(people.head, m1, **asked, student=mv.SAME, group="lose")
    hidden = {field["name"]: field["value"] for field in page.select("#mvForm input[type=hidden]")}
    assert hidden == {"student": str(mv.SAME)}
    assert page.select_one("[id^=mvGroup][aria-current]")["id"] == "mvGroup-same"


def test_who_is_seated_is_followed_to_the_section_they_are_in(world, people, m1):
    (link,) = read(people.head, m1, need=mv.SEATED).select("#mvSay > a")
    there = read(people.head, link["href"])
    assert link["href"].startswith(mv.url(world.sections["CS901 M2"]))
    assert words(there.select_one("#mvCardTitle")) == f"Sample {mv.SEATED}"
    assert words(there.select_one("#mvTo option[selected]")) == "Only to M1"
    (link,) = read(people.head, m1, need=mv.GAIN).select("#mvSay > a")
    here = read(people.head, link["href"])
    assert words(here.select_one("#mvCardTitle")) == f"Sample {mv.GAIN}"
    assert words(link) == "See their week, and where they could go"
    # Of two sections it is the one that is open.
    m11 = world.sections["CS901 M11"]
    (link,) = read(people.head, mv.url(m11), need=mv.LAB).select("#mvSay > a")
    assert link["href"].startswith(mv.url(m11))
    # Nobody is asked to go where the class times cannot be read.
    m11.meetings.update(start_time="")
    (link,) = read(people.head, mv.url(m11), need=mv.SEATED).select("#mvSay > a")
    assert link["href"].startswith(mv.url(world.sections["CS901 M2"]))
    assert "to" not in asked_by(link)


# ── typed text, languages and cost ───────────────────────────────


def test_whatever_is_typed_or_on_file_stays_text(world, people, m1):
    Student.objects.filter(student_id__in=[mv.GAIN, mv.FITS_ANY]).update(
        name=HOSTILE, status=HOSTILE
    )
    type(world.sections["CS901 M2"]).objects.filter(course_key="CS902").update(course_name=HOSTILE)
    fields = ("limit", "need", "to", "group", "student", "way", "show", "all")
    for query in (
        {"student": mv.GAIN},
        {"need": mv.FITS_ANY},
        dict.fromkeys(fields, HOSTILE),
    ):
        for language in ("en", "ar"):
            page = read(people.head, m1, language, **query)
            assert not [
                s
                for s in page.find_all("script")
                if "alert" in (s.string or "") and not s.get("type")
            ]
            assert not page.main.select("b") and page.select_one("#mvStatus")
    assert not read(people.admin, LIST, q=HOSTILE).main.select("b")


@LANGUAGES
def test_every_page_is_whole_in_its_language(people, m1, language):
    """Codes, names of students and programmes are the same in both."""
    for query in (
        {},
        {"group": "same", "limit": "2"},
        {"group": "lose"},
        {"group": "cannot"},
        {"need": mv.CHANGES, "limit": "9"},
        {"need": mv.NOTHING, "limit": "x"},
        {"need": mv.FITS_M1, "limit": "9"},
        {"need": "x"},
    ):
        page = read(people.head, m1, language, **query)
        # With what waits behind its signs.
        signs = [
            words(page.select_one(f"#{sign['aria-describedby']}"))
            for sign in page.main.select(".ux-info")
        ]
        assert len(signs) >= 2
        read_out = " ".join([words(page.main), words(page.title), *signs])
        assert "{" not in read_out
        if language == "ar":
            left = re.sub(r"\b(CS\d+|M\d+|MVP2?|MVQ|Sample)\b", "", read_out, flags=re.ASCII)
            assert not re.search("[A-Za-z]{2}", left), re.findall("[A-Za-z ]{2,}", left)
        else:
            assert not re.search("[\u0621-\u064a]", read_out)


def test_more_students_cost_no_more_queries(world, people, m1):
    client = client_of(people.head)

    def cost(url: str) -> int:
        client.get(url)
        with CaptureQueriesContext(connection) as seen:
            assert client.get(url).status_code == 200
        return len(seen)

    urls = (LIST, m1, f"{m1}?need={mv.FITS_ANY}&limit=9&all=1", f"{m1}?group=cannot&all=1")
    before = [cost(url) for url in urls]
    mv.more_like(world, mv.WITH_ONE, 25)
    mv.more_like(world, mv.CLASH, 25, first=4789101)
    assert [cost(url) for url in urls] == before
    assert max(before) <= 50, before


def test_the_page_shows_the_time_it_is_asked_and_nothing_older(people, m1):
    """A registration that came a moment ago is on the next page that is opened."""
    client = client_of(people.head)
    client.get(m1)
    StudentTermSection.objects.filter(student_id=mv.GAIN).update(
        updated_at=timezone.now().isoformat(), term="2"
    )
    page = BeautifulSoup(client.get(m1).content.decode(), "html.parser")
    assert mv.GAIN not in listed(page) and groups(page)["gain"] == 2
