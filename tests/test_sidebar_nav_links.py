"""Which links the sidebar draws for which role, pinned.

The nav was restructured so each of its seven sections is a `.nav-grp` with a
`<button class="nav-lbl">` header and a `.nav-grp-items` container, which meant
wrapping groups around `{% if can_* %}` blocks that used to sit flat in the
list. That is the one place in that change where a link can quietly go missing
for a role, or reach one that never had it, and nothing else would notice: the
browser suite loads the sidebar as a super admin.

It caught one. The Insights header's own condition left `can_graduation_planning`
out, which cost nothing while the flags were flat (only a super admin has it,
and a super admin has `can_db_admin` too) but dropped Graduation Planning as
soon as the links moved inside the group.

These render the partial directly, with no database, so they are cheap enough
to pin every role AND every flag combination the template branches on.
"""

from __future__ import annotations

import itertools
import re
from html import unescape
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest
from django.template import Context, Template
from django.test import RequestFactory
from django.utils import translation
from django.utils.html import strip_tags

PARTIAL = "core/templates/core/partials/sidebar.html"


@pytest.fixture(autouse=True)
def _in_english():
    """No request sets the language here, and a page asked for in Arabic by an earlier
    test leaves Arabic on."""
    with translation.override("en"):
        yield


#: Every flag the staff branch of the partial reads.
STAFF_FLAGS = (
    "can_db_admin",
    "can_admin_advisors",
    "can_view_portfolio",
    "can_graduation_planning",
    "can_section_planning",
    "can_exam_timetable",
)

#: Each link, and the flag that has to be on for it to be drawn. None means the
#: staff branch always draws it. In the order the partial draws them.
#: (2027-01-01, the owner's new look: the dashboard has a link, and what waits comes first.)
STAFF_LINKS = (
    ("/#overview", None),
    ("/ops/timetable-requests/", "can_timetable_requests_staff"),
    ("/ops/timetable-feedback/", "can_timetable_feedback_staff"),
    ("/ops/advisor-cases/", "can_advisor_inbox"),
    ("/ops/timetable-demand/", "can_request_demand"),
    ("/ops/section-moves/", "can_section_moves"),
    ("/#student", None),
    ("/virtual-advisor/", None),
    ("/#batch", "can_db_admin"),
    ("/#debug", "can_db_admin"),
    ("/#plan", None),
    ("/#prereq", None),
    ("/#eligibility", "can_db_admin"),
    ("/planner/", None),
    ("/timetable-workspace/", "can_section_planning"),
    ("/section-planning/", "can_section_planning"),
    ("/group-availability/", "can_section_planning"),
    ("/instructor-management/", "can_section_planning"),
    ("/timetable-workspace/graph/", "can_section_planning"),
    ("/#conflictmatrix", "can_db_admin"),
    ("/exam-timetable/", "can_exam_timetable"),
    ("/advisor-portfolio/", "can_view_portfolio"),
    ("/graduation-planning/", "can_graduation_planning"),
    ("/#highpriority", "can_db_admin"),
    ("/#exports", "can_db_admin"),
    ("/audit-explorer/", "can_db_admin"),
    ("/#scrape", "can_db_admin"),
    ("/ops/sections-import/", "can_db_admin"),
    ("/user-management/", "can_admin_advisors"),
    ("/#advisoradmin", "can_admin_advisors"),
    ("/db-admin/", "can_db_admin"),
    ("/ops/open-as-student/", "can_open_as_student"),
)

STUDENT_LINKS = (
    ("/student/", None),
    ("/student/courses/", None),
    ("/student/graduation/", None),
    ("/student/timetable/", None),
    ("/student/timetable-requests/", "can_timetable_requests"),
    ("/student/timetable-feedback/", "can_timetable_feedback"),
    ("/student/advisor/", None),
    # Only in a session that a tester opened.
    ("/ops/open-as-student/", "can_open_as_student"),
)

ANCHOR = re.compile(r'<a[^>]*\bclass="nav-a[^"]*"[^>]*\bhref="([^"]*)"')
#: HTMLParser reports these without an end tag, so they never go on the stack.
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())


class _Nesting(HTMLParser):
    """Where each nav link actually sits, by real nesting.

    A regex cannot answer this: `</div>` says nothing about which element it
    closed, so a link moved out of its group still reads as inside one. A
    mutant that did exactly that survived the regex this replaced.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, frozenset, str | None]] = []
        #: one (group name, is inside that group's items) per link, in order
        self.links: list[tuple[str | None, bool]] = []
        self.groups: dict[str, list[str]] = {}

    def handle_starttag(self, tag, attrs) -> None:
        pairs = dict(attrs)
        classes = frozenset((pairs.get("class") or "").split())
        if "nav-grp" in classes and pairs.get("data-group"):
            self.groups.setdefault(pairs["data-group"], [])
        if "nav-a" in classes:
            group = None
            in_items = False
            for depth, (_, ancestor, name) in enumerate(self.stack):
                if "nav-grp" in ancestor and name:
                    group = name
                if "nav-grp-items" in ancestor and depth:
                    in_items = "nav-grp" in self.stack[depth - 1][1]
            self.links.append((group, in_items))
            if group is not None:
                self.groups.setdefault(group, []).append(pairs.get("href", ""))
        if tag not in VOID:
            self.stack.append((tag, classes, pairs.get("data-group")))

    def handle_startendtag(self, tag, attrs) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack:
            self.stack.pop()

    def handle_endtag(self, tag) -> None:
        for at in range(len(self.stack) - 1, -1, -1):
            if self.stack[at][0] == tag:
                del self.stack[at:]
                return


def _nesting(html: str) -> _Nesting:
    parser = _Nesting()
    parser.feed(html)
    return parser


@pytest.fixture(scope="module")
def partial() -> Template:
    with open(PARTIAL, encoding="utf-8") as handle:
        return Template(handle.read())


class _User:
    is_authenticated = True
    username = "sidebar-links"


def _render(partial: Template, **flags) -> str:
    request = RequestFactory().get("/planner/")
    request.user = _User()
    context = {
        "request": request,
        "user": request.user,
        "timetable_feedback_unread": 0,
        "timetable_feedback_staff_count": 0,
        "timetable_requests_unread": 0,
        "timetable_requests_staff_count": 0,
        "advisor_inbox_waiting": 0,
        "advising_waiting": 0,
    }
    context.update({flag: False for flag in STAFF_FLAGS})
    context["can_timetable_feedback"] = False
    context["can_timetable_feedback_staff"] = False
    context["can_timetable_requests_staff"] = False
    context["can_request_demand"] = False
    context["only_reads_requests"] = False
    context["can_section_moves"] = False
    context["can_advisor_inbox"] = False
    context.update(flags)
    return partial.render(Context(context))


def _hrefs(html: str) -> list[str]:
    return ANCHOR.findall(html)


def _expected(links, flags) -> list[str]:
    return [href for href, flag in links if flag is None or flags.get(flag)]


@pytest.mark.parametrize("role", ["SUPER_ADMIN", "GENERAL_ACADEMIC_ADVISOR", "ADVISOR"])
@pytest.mark.parametrize("feedback", [False, True])
@pytest.mark.parametrize("inbox", [False, True])
@pytest.mark.parametrize("requests", [False, True])
@pytest.mark.parametrize("sums", [False, True])
@pytest.mark.parametrize("moves", [False, True])
def test_a_staff_role_sees_exactly_the_links_its_flags_allow(
    partial, role, feedback, inbox, requests, sums, moves
) -> None:
    """Every combination of the flags the staff branch branches on — not
    only the ones core/sidebar_context.py produces today, so granting a flag to
    another role later cannot silently drop a link."""
    for bits in itertools.product((False, True), repeat=len(STAFF_FLAGS)):
        flags = dict(zip(STAFF_FLAGS, bits, strict=True))
        flags["can_timetable_feedback_staff"] = feedback
        flags["can_timetable_requests_staff"] = requests
        flags["can_request_demand"] = sums
        flags["can_section_moves"] = moves
        flags["can_advisor_inbox"] = inbox
        html = _render(partial, role=role, **flags)
        assert _hrefs(html) == _expected(STAFF_LINKS, flags), (role, flags)


def test_an_advisor_finds_their_own_students_beside_the_dashboard(partial) -> None:
    """Who sees the students they advise and no other has the list of them as a page of their own,
    and not among the reports on a department."""
    html = _render(partial, role="STAFF", can_view_portfolio=True, own_students_only=True)
    assert _hrefs(html)[:2] == ["/#overview", "/advisor-portfolio/"]
    assert _hrefs(html).count("/advisor-portfolio/") == 1
    assert 'data-group="insights"' not in html, "no heading over nothing"
    (link,) = re.findall(r'<a[^>]*href="/advisor-portfolio/"[^>]*>.*?</a>', html, re.S)
    assert strip_tags(link).strip() == "My students"

    html = _render(partial, role="STAFF", can_view_portfolio=True, own_students_only=False)
    assert _nesting(html).groups["insights"] == ["/advisor-portfolio/"]
    assert "My students" not in html


def test_graduation_planning_shows_on_its_own_flag(partial) -> None:
    # The regression the restructure introduced and this file caught: the group
    # wrapper has to be the union of its links' conditions, not the header's
    # old, narrower one.
    html = _render(partial, role="ADVISOR", can_graduation_planning=True)
    assert "/graduation-planning/" in _hrefs(html)
    assert 'data-group="insights"' in html


@pytest.mark.parametrize("tester", [False, True])
@pytest.mark.parametrize("feedback", [False, True])
def test_a_student_sees_only_the_student_portal(partial, feedback, tester) -> None:
    # Every staff flag on: a student still gets the student branch alone.
    flags = {flag: True for flag in STAFF_FLAGS}
    own = {"can_timetable_feedback": feedback, "can_open_as_student": tester}
    html = _render(partial, role="STUDENT", **own, **flags)
    assert _hrefs(html) == _expected(STUDENT_LINKS, own)


def test_a_tester_finds_the_student_pages_in_the_menu(partial) -> None:
    flags = {flag: True for flag in (*STAFF_FLAGS, "can_open_as_student")}
    html = _render(partial, role="SUPER_ADMIN", **flags)
    assert _hrefs(html) == _expected(STAFF_LINKS, flags)


def test_the_exam_committee_sees_only_the_exam_timetable(partial) -> None:
    flags = {flag: True for flag in STAFF_FLAGS}
    html = _render(
        partial,
        role="EXAM_COMMITTEE",
        can_timetable_feedback_staff=True,
        can_timetable_requests_staff=True,
        can_request_demand=True,
        can_section_moves=True,
        can_advisor_inbox=True,
        **flags,
    )
    assert _hrefs(html) == ["/exam-timetable/"]


@pytest.mark.parametrize(
    ("role", "href", "flags"),
    [
        (
            "STUDENT",
            "/student/timetable-requests/",
            {"can_timetable_requests": True, "timetable_requests_unread": 2},
        ),
        (
            "ADVISOR",
            "/ops/timetable-requests/",
            {"can_timetable_requests_staff": True, "timetable_requests_staff_count": 2},
        ),
    ],
)
def test_what_waits_in_the_timetable_requests_is_counted_beside_its_link(
    partial, role, href, flags
) -> None:
    def link(html: str) -> str:
        (found,) = re.findall(rf'<a[^>]*href="{href}"[^>]*>.*?</a>', html, re.S)
        return found

    waiting = link(_render(partial, role=role, **flags))
    # Drawn as a figure, and said in words to who cannot see it.
    assert '<span class="nav-badge" aria-hidden="true">2</span>' in waiting
    assert re.search(r'class="visually-hidden"> \([A-Za-z ]+: 2\)</span>', waiting)
    nothing = {name: value is True for name, value in flags.items()}
    assert "nav-badge" not in link(_render(partial, role=role, **nothing))


def _service(waiting: int = 0, **more) -> dict[str, object]:
    """One student service as ``core.services.extensions.menu`` gives it to the menu."""
    return {
        "key": "training",
        "name": "Training letters",
        "url": "/ops/training/",
        "icon": "M4 4h16",
        "waiting": waiting,
        "active": False,
        **more,
    }


@pytest.mark.parametrize("may_set", [False, True])
@pytest.mark.parametrize("services", [[], [_service()], [_service(), _service(url="/ops/two/")]])
def test_the_services_stand_in_a_section_of_their_own_after_advising(
    partial, services, may_set
) -> None:
    """Whatever extension comes later is in the menu without a change of the menu."""
    flags = {flag: True for flag in STAFF_FLAGS}
    plain = _hrefs(_render(partial, role="SUPER_ADMIN", **flags))
    html = _render(
        partial, role="SUPER_ADMIN", service_links=services, can_extensions=may_set, **flags
    )
    wanted = [one["url"] for one in services] + ["/ops/extensions/"] * may_set
    first = plain.index("/#plan")
    assert _hrefs(html) == plain[:first] + wanted + plain[first:]
    seen = _nesting(html)
    assert seen.groups.get("services", []) == wanted
    assert ('id="nav-lbl-services"' in html) is bool(wanted), "no heading over nothing"


def test_who_only_handles_a_service_finds_it_and_nothing_to_set(partial) -> None:
    html = _render(partial, role="ADVISOR", service_links=[_service(waiting=4)])
    assert "/ops/training/" in _hrefs(html) and "/ops/extensions/" not in _hrefs(html)


def test_a_student_finds_the_services_of_the_department_among_the_own_pages(partial) -> None:
    mine = _service(waiting=2, url="/student/training/", active=True)
    html = _render(partial, role="STUDENT", service_links=[mine], can_extensions=True)
    assert _hrefs(html)[:5] == [
        "/student/",
        "/student/courses/",
        "/student/graduation/",
        "/student/timetable/",
        "/student/training/",
    ]
    assert "/ops/extensions/" not in html and 'data-group="services"' not in html
    (link,) = re.findall(r'<a[^>]*href="/student/training/"[^>]*>.*?</a>', html, re.S)
    assert 'aria-current="page"' in link and 'class="nav-a nav-own nav-link active"' in link
    assert '<span class="nav-badge" aria-hidden="true">2</span>' in link
    assert re.search(r'class="visually-hidden"> \(New: 2\)</span>', link)


@pytest.mark.parametrize(
    ("language", "heading", "link"),
    [
        ("en", "Services (Waiting: 5)", "(Waiting on you: 5)"),
        ("ar", "الخدمات (بانتظار الإجراء: 5)", "(بانتظار إجرائك: 5)"),
    ],
)
def test_what_waits_in_the_services_is_said_on_the_link_and_on_the_heading(
    partial, language, heading, link
) -> None:
    with translation.override(language):
        html = _render(
            partial, role="ADVISOR", service_links=[_service(waiting=5)], services_waiting=5
        )
    said = re.sub(r'<span class="nav-badge" aria-hidden="true">.*?</span>', "", html)
    assert " ".join(strip_tags(_headings(said)["services"]).split()) == heading
    (found,) = re.findall(r'<a[^>]*href="/ops/training/"[^>]*>.*?</a>', said, re.S)
    assert link in " ".join(strip_tags(found).split())


def _headings(html: str) -> dict[str, str]:
    """Each section's heading, by the section's name."""
    return dict(
        re.findall(
            r'<button [^>]*class="nav-lbl" id="nav-lbl-([a-z-]+)"[^>]*>(.*?)</button>', html, re.S
        )
    )


@pytest.mark.parametrize(
    ("language", "words"),
    [("en", "Advising (Waiting: 7)"), ("ar", "الإرشاد (بانتظار الإجراء: 7)")],
)
def test_the_advising_heading_says_how_many_wait_behind_it(partial, language, words) -> None:
    """A closed section hides its links and their numbers: the heading has the sum, for the
    eye and in words. Drawn or not is the stylesheet's business (test_sidebar_nav_browser)."""
    flags = {flag: True for flag in STAFF_FLAGS}
    with translation.override(language):
        html = _render(partial, role="SUPER_ADMIN", advising_waiting=7, **flags)
    headings = _headings(html)
    assert list(headings) == ["advising", "curriculum", "timetabling", "insights", "admin"]
    assert '<span class="nav-badge" aria-hidden="true">7</span>' in headings["advising"]
    # What a screen reader is told: the words without the figure that is hidden from it.
    said = re.sub(
        r'<span class="nav-badge" aria-hidden="true">.*?</span>', "", headings["advising"]
    )
    assert " ".join(strip_tags(said).split()) == words
    # The other sections hide nothing that waits. The phone's button takes the first it finds.
    assert html.count('class="nav-lbl-wait"') == 1


@pytest.mark.parametrize("role", ["SUPER_ADMIN", "GENERAL_ACADEMIC_ADVISOR", "ADVISOR"])
def test_a_heading_with_nothing_behind_it_says_only_its_name(partial, role) -> None:
    flags = {flag: True for flag in STAFF_FLAGS}
    html = _render(partial, role=role, **flags)
    assert "nav-lbl-wait" in html, "the phone's button still asks for it"
    assert 'class="nav-lbl-wait"' not in html
    assert " ".join(strip_tags(_headings(html)["advising"]).split()) == "Advising"


@pytest.mark.parametrize("role", ["STUDENT", "EXAM_COMMITTEE"])
def test_who_has_no_advising_section_is_told_of_nothing_waiting(partial, role) -> None:
    html = _render(partial, role=role, advising_waiting=7)
    assert 'class="nav-lbl-wait"' not in html


@pytest.mark.parametrize(
    ("username", "drawn"),
    [
        ("ali", "ali"),
        ("mohammed_abdullah_alharbi", "mohammed_<wbr>abdullah_<wbr>alharbi"),
        ("s.al-amri@example", "s.<wbr>al-<wbr>amri@<wbr>example"),
        # Written letter by letter, and each one as safely as the whole name was.
        ('a<b>&"c', "a&lt;b&gt;&amp;&quot;c"),
        ("محمد_الحربي", "محمد_<wbr>الحربي"),
    ],
)
def test_a_username_may_go_on_to_a_second_line_after_its_own_signs(
    partial, username, drawn
) -> None:
    user = SimpleNamespace(is_authenticated=True, username=username)
    html = _render(partial, role="ADVISOR", user=user)
    (name,) = re.findall(r'<span class="u-nm">(.*?)</span>', html, re.S)
    assert name == drawn
    # Whoever copies the name gets the name: no space, no hidden hyphen.
    assert unescape(strip_tags(name)) == username


@pytest.mark.parametrize(
    "role", ["SUPER_ADMIN", "GENERAL_ACADEMIC_ADVISOR", "ADVISOR", "STUDENT", "EXAM_COMMITTEE"]
)
def test_every_link_but_ones_own_pages_sits_in_a_named_group(partial, role) -> None:
    """The palette reads each destination's section from its group's header, and the rail
    separates the groups. A person's own pages stand before them, with no heading: the dashboard,
    and everything a student or the exam committee has."""
    flags = {flag: True for flag in STAFF_FLAGS}
    html = _render(
        partial,
        role=role,
        can_timetable_feedback=True,
        can_timetable_feedback_staff=True,
        can_timetable_requests_staff=True,
        can_request_demand=True,
        can_section_moves=True,
        can_advisor_inbox=True,
        **flags,
    )
    seen = _nesting(html)
    hrefs = _hrefs(html)
    own = {
        "STUDENT": _expected(STUDENT_LINKS, {"can_timetable_feedback": True}),
        "EXAM_COMMITTEE": ["/exam-timetable/"],
    }.get(role, ["/#overview"])
    placed = list(zip(hrefs, seen.links, strict=True))
    assert [href for href, (group, _in_items) in placed if group is None] == own
    assert placed[: len(own)] == [(href, (None, False)) for href in own]
    assert all(in_items for _href, (group, in_items) in placed if group is not None)
    for group, links in seen.groups.items():
        assert links, f"{group} has a header and no links"
        assert 'id="nav-lbl-' + group + '"' in html, group
        assert 'aria-labelledby="nav-lbl-' + group + '"' in html, group


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_partial_leaves_no_template_syntax_in_the_page(partial, language) -> None:
    # Django's `{# … #}` comment is one line only; a two-line one renders.
    flags = {flag: True for flag in STAFF_FLAGS}
    with translation.override(language):
        html = _render(
            partial,
            role="SUPER_ADMIN",
            can_timetable_feedback=True,
            can_timetable_feedback_staff=True,
            can_timetable_requests_staff=True,
            timetable_requests_staff_count=3,
            can_request_demand=True,
            can_section_moves=True,
            can_advisor_inbox=True,
            advisor_inbox_waiting=3,
            advising_waiting=6,
            **flags,
        )
    for token in ("{%", "%}", "{{", "}}", "{#", "#}"):
        assert token not in html, token
