"""What a timetable request never touches.

A request is words and answers between a student and their advisor. No code that builds,
improves, seats or publishes a timetable knows that requests exist, and the whole life of one
writes to its own tables alone: the registration, the sections and the plan stay as they are.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.db import connection
from django.template.loader import render_to_string
from django.test.utils import CaptureQueriesContext
from django.utils import translation

from core.models import TimetableRequest
from core.services import timetable_request as requests
from core.services import timetable_request_staff as staff_service
from core.services.timetable_request_page import KIND_ICON
from tests import student_planner_support as sp
from tests import timetable_request_support as tr

ROOT = Path(__file__).resolve().parents[1]
#: Everything that may name a request: its own modules, the pages that show one, the menu's
#: counts, the allowances, and the command that replaces the database for a release. The pages
#: about moving a student (section_moves) say a change in the words of a request, and check the
#: student's record by the same rules. They read no request. Neither does the repair of two
#: entries for one advisor (people_repair): it gives their requests the number that stays.
READERS = {
    # The cases sent to an adviser say how long one has waited in the same words, and read no request.
    "core/advisor_inbox_views.py",
    "core/management/commands/deployment_cutover.py",
    "core/migrations/0092_timetable_requests.py",
    # Its name alone: the migration after it.
    "core/migrations/0093_user_types.py",
    # What waits today, on the first page of whoever is in charge. It only reads.
    "core/dashboard_today.py",
    # The panel of the terms shows the last day to change registration, in the students' words, and
    # the page that sets it does too.
    "core/db_admin_views.py",
    "core/models.py",
    # A student's list of everything they asked for, and the page of a question. They only read.
    "core/my_requests_views.py",
    "core/planner_draft_views.py",
    "core/registration_day_views.py",
    # Who was told that the section is full needs the course still, and the sums give a free seat to
    # an open request first. They only read requests, and the courses that students need have a guard
    # of their own (`test_course_needs_guard`).
    "core/services/course_need_page.py",
    "core/services/course_need_sums.py",
    "core/services/course_needs.py",
    # Which of an advisor's students wait for an answer, and since when. It only reads.
    "core/services/advisor_students.py",
    # Which other sections go with the week of a request. It only reads one.
    "core/services/course_sections.py",
    # The addresses of the staff pages, with the role each one needs.
    "core/services/access/routes.py",
    # It has the same way to write a term and a pair of sentences, and reads no request.
    "core/services/graduation_page.py",
    "core/services/people_repair.py",
    "core/services/rate_limit.py",
    "core/services/section_moves.py",
    "core/services/section_moves_copy.py",
    "core/services/section_moves_page.py",
    "core/services/student_asks.py",
    # The list of a student's courses says a class time in the same words, and reads no request.
    "core/services/student_course_list.py",
    "core/services/timetable_request.py",
    "core/services/timetable_request_checks.py",
    "core/services/timetable_request_copy.py",
    # What the requests ask for, added up for a head of department and the college. It reads the
    # registrar's sections and writes nothing; no code that makes a timetable reads it.
    "core/services/timetable_request_demand.py",
    "core/services/timetable_request_demand_copy.py",
    "core/services/timetable_request_demand_page.py",
    # Who has a request, since when it waits, and what a student is told of both.
    "core/services/timetable_request_facts.py",
    "core/services/timetable_request_page.py",
    "core/services/timetable_request_staff.py",
    "core/services/timetable_request_staff_copy.py",
    "core/services/timetable_request_wait.py",
    "core/services/timetable_request_where.py",
    # A training letter names its course by the same two sources, and reads no request.
    "core/services/training/paper.py",
    "core/sidebar_context.py",
    # The pages about the expected timetable name a student in the same words, and read no request.
    "core/staff_timetable_feedback_views.py",
    "core/staff_timetable_request_views.py",
    "core/student_auth_views.py",
    "core/student_timetable_request_views.py",
    "core/timetable_request_demand_views.py",
    "core/urls.py",
    # The first page of whoever is in charge shows the main numbers of the sums.
    "core/views.py",
}
#: The tables a request may write to, the student's allowances among them.
OWN_TABLES = {
    "rate_limit_buckets",
    "timetable_request_changes",
    "timetable_request_counters",
    "timetable_request_events",
    "timetable_request_messages",
    "timetable_requests",
}
WRITE = re.compile(r'^\s*(?:INSERT INTO|UPDATE|DELETE FROM)\s+"?(\w+)', re.IGNORECASE)


def test_no_code_that_makes_a_timetable_knows_of_requests():
    """A new reader is added here by hand, after asking whether it may be one."""
    named = {
        path.relative_to(ROOT).as_posix()
        for folder in ("core", "scheduler", "config")
        for path in (ROOT / folder).rglob("*.py")
        if re.search(r"TimetableRequest|timetable_request", path.read_text(encoding="utf-8"))
    }
    assert named == READERS


@pytest.mark.django_db
def test_the_whole_life_of_a_request_writes_to_its_own_tables_alone(settings):
    """Sent, asked about, marked, passed on and back, answered, sent back, corrected, confirmed;
    then another one withdrawn."""
    tr.switch_on(settings)
    sp.build_world()
    people = tr.make_people()
    page, body = tr.plan("SP211", any_section=["SP202"], drop=["SP203"])
    option = tr.option_with(body, SP211="")
    advisor, department = tr.staff(people.advisor), tr.staff(people.department)

    def act(action, who, **more):
        case.refresh_from_db()
        action(who, case.reference, version=case.version, **more)

    def say(action, **more):
        action(student_id=sp.SID, reference=case.reference, **more)

    def shown():
        case.refresh_from_db()
        return case.version

    with CaptureQueriesContext(connection) as seen:
        case = tr.send(page, body, option, note="Please keep my mornings free.")
        done = tr.marks(case, **dict.fromkeys(tr.answers_of(case), "DONE"))
        staff_service.record_view(advisor, case)
        act(staff_service.ask, advisor, marks={}, message="Is Sunday fine?")
        say(requests.reply, body="Yes.")
        act(staff_service.save, advisor, marks=done)
        act(staff_service.forward, advisor, marks={}, note="Full: may it be opened?")
        say(requests.follow_up, body="Thank you.")
        act(staff_service.give_back, department, marks={}, note="Opened.")
        act(staff_service.finish, advisor, marks=done)
        say(requests.reopen, version=shown(), body="It is not there.")
        act(staff_service.finish, advisor, marks=done, message="It is now.")
        act(staff_service.change_answers, advisor)
        act(staff_service.finish, advisor, marks=done)
        case.refresh_from_db()
        requests.mark_seen(case)
        say(requests.confirm, version=shown())
        case = tr.send(page, body, option)
        say(requests.withdraw)

    assert list(
        TimetableRequest.objects.order_by("reference").values_list("status", flat=True)
    ) == [
        "CLOSED",
        "WITHDRAWN",
    ]
    written = {found[1] for query in seen.captured_queries if (found := WRITE.match(query["sql"]))}
    assert written == OWN_TABLES


@pytest.mark.parametrize("language", ["en", "ar"])
def test_an_icon_is_as_thick_in_both_languages(language):
    """Arabic writes 2.6 as 2,6. No browser reads that as a width, and the line gets thin."""
    with translation.override(language):
        icon = render_to_string("core/partials/stp_icon.html", {"name": "check", "weight": 2.6})
    assert 'stroke-width="2.6"' in icon


def test_the_server_draws_the_icons_the_planner_draws():
    """The same icon must not look one way in the planner and another on a request."""
    script = (ROOT / "static/js/plan-week.js").read_text(encoding="utf-8")
    block = script[script.index("const PATHS = {") :]
    planner = dict(re.findall(r"(\w+): '([^']+)'", block[: block.index("};")]))
    template = (ROOT / "core/templates/core/partials/stp_icon.html").read_text(encoding="utf-8")
    server = dict(re.findall(r"name == '(\w+)' %}([^{]+){%", template))
    assert len(server) == template.count("name == '") > 10
    assert server == {name: planner[name] for name in server}
    # An icon it does not know would be drawn as nothing.
    asked = set(KIND_ICON.values())
    for path in (ROOT / "core/templates").rglob("*.html"):
        page = path.read_text(encoding="utf-8")
        asked.update(re.findall(r'stp_icon\.html" with name="(\w+)"', page))
    assert len(asked) > 5
    assert asked <= set(server)
