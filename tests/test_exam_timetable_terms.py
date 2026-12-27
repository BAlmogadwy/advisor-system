"""The exams of one term are held while students register for the next.

A new exam timetable is of the running term. A saved one stays of its own: whatever is
done to it reads the students of that term, and answers as it did before the next term
had any. State B: 1448/2 is planned and half of the students are registered in it, while
1448/1 is running. State C: 1448/2 is running.
"""

import json
from copy import deepcopy
from io import BytesIO

import pytest
from django.core.cache import cache
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from core import exam_views, models
from core.models import ExamTimetableRun
from core.services.academic_settings import save_defaults
from core.services.exam_roster_view import ROSTER_VIEW_CACHE
from core.services.exam_run_store import RunTarget, SaveTermChanged, overwrite_run
from core.services.exam_sections import saved_exam_term
from core.services.real_sections import Term, links_of_term
from tests import exam_linked_parity_corpus as corpus
from tests.exam_source_factory import registrations_arrive_for

pytestmark = pytest.mark.django_db

NEXT = Term("1448", "2")
SCOPE = {"programs": ["AI", "CS"], "sections": ["F", "M"]}
#: The course the saved timetable is made without: for Add courses.
LEFT_OUT = "LX108"

both_states = pytest.mark.parametrize("running", [1, 2], ids=["state-b", "state-c"])


def next_term_begins(running):
    """Students are registered for 1448/2, which is planned (1) or running (2)."""
    registrations_arrive_for(NEXT)
    save_defaults(1448, 2, 1448, running)
    # Read again, not remembered: lists are kept for a minute.
    ROSTER_VIEW_CACHE.clear()


@pytest.fixture
def client_(client, django_user_model, monkeypatch):
    monkeypatch.setattr("core.authz._rate_buckets", {})
    cache.clear()
    ROSTER_VIEW_CACHE.clear()
    corpus.create_population(models)
    client.force_login(django_user_model.objects.create_superuser(username="terms-admin"))
    return client


def _ask(client, view, payload=None, *, run=None, status=200, **headers):
    url = reverse(f"exam_{view}", args=[run["run_id"]] if run else [])
    if payload is None:
        response = client.get(url)
    else:
        response = client.post(url, payload, content_type="application/json", **headers)
    assert response.status_code == status, response.content
    if "spreadsheet" in response["Content-Type"]:
        book = load_workbook(BytesIO(b"".join(response)))
        # Two sheets of the student file are about the download: who, when, its reference.
        return {
            sheet.title: list(sheet.iter_rows(values_only=True))
            for sheet in book
            if sheet.title not in ("About", "File info")
        }
    return response.json()


def _request(**changes):
    return {
        "label": "Terms",
        "days": corpus.POPULATION_DAYS,
        "periods": corpus.POPULATION_PERIODS,
        "max_per_day": 2,
        **SCOPE,
        "pinned": [],
        **changes,
    }


def _load_courses(client):
    return _ask(client, "timetable_preview_courses", SCOPE)


def _build(client, *, status=200, **changes):
    payload = _request(assign_rooms=True, **changes)
    return _ask(client, "timetable_build", payload, status=status)


def _on(client, run, mode=None, *, board=None, status=200, headers=None, **changes):
    """Check - or the action ``mode`` - on a saved timetable, as the page that has it open."""
    payload = _request(
        previous_run_id=run["run_id"],
        run_revision=ExamTimetableRun.objects.get(pk=run["run_id"]).revision,
        base_schedule=deepcopy(board or run["schedule"]),
        **changes,
    )
    if mode is None:
        return _ask(client, "timetable_draft_impact", payload, status=status)
    return _ask(
        client, "timetable_build", {**payload, "mode": mode}, status=status, **(headers or {})
    )


def _save(client, run, *, status=200, headers=None, **changes):
    """Check, then Save changes: the timetable is rewritten in place."""
    checked = _on(client, run, **changes)["input_fingerprint"]
    changes["expected_input_fingerprint"] = checked
    return _on(client, run, "save_loaded_changes", status=status, headers=headers, **changes)


@pytest.fixture
def built(client_):
    codes = [row["course_code"] for row in _load_courses(client_)["courses"]]
    return _build(client_, selected_courses=[code for code in codes if code != LEFT_OUT])


@pytest.fixture
def saved(client_, built):
    """The same timetable with a whole day locked: every action has to keep that day."""
    return _save(client_, built, exam_locks=[{"day": built["schedule"][0]["day"]}])


def _dragged(run):
    """The board with one exam, not locked, dragged onto one it shares students with."""
    locked = {lock["day"] for lock in run.get("exam_locks", [])}
    free = {row["course_code"]: row for row in run["schedule"] if row["day"] not in locked}
    there, code = next(
        (free[pair["course_a"]], pair["course_b"])
        for pair in run["conflicts"]
        if {pair["course_a"], pair["course_b"]} <= set(free)
    )
    return [
        {**row, "day": there["day"], "period": there["period"]}
        if row["course_code"] == code
        else row
        for row in run["schedule"]
    ]


def _other_times(client, run, *, status=200):
    last = run["slots"][-1]["day"]
    code = next(row["course_code"] for row in run["schedule"] if row["day"] == last)
    payload = _request(
        previous_run_id=run["run_id"], base_schedule=run["schedule"], course_code=code
    )
    return _ask(client, "timetable_move_options", payload, status=status)


def _add(client, run, **asked):
    added = [{"course_identity": LEFT_OUT}]
    return _on(client, run, "add_courses", added_courses=added, **asked)


#: What is done to a saved timetable, and everything that is read or printed from it.
ACTIONS = {
    "open": lambda client, run: _ask(client, "timetable_detail", run=run),
    "check": lambda client, run: _on(client, run, board=_dragged(run)),
    "save": lambda client, run: _save(client, run, board=_dragged(run)),
    "optimise": lambda client, run: _on(client, run, "optimize_loaded"),
    "fix": lambda client, run: _on(client, run, "minimum_change_repair", board=_dragged(run)),
    "other times": _other_times,
    "courses to add": lambda client, run: _ask(client, "timetable_scope_courses", run=run),
    "add courses": _add,
    "copy": lambda client, run: _ask(
        client, "timetable_copy", {"label": "Copy"}, run=run, status=201
    ),
    "lists": lambda client, run: _ask(client, "roster_index", run=run),
    "list of a course": lambda client, run: _ask(
        client, "roster_detail", {"scope": {"kind": "course", "exam": "LX101"}}, run=run
    ),
    "student file": lambda client, run: _ask(
        client,
        "student_export",
        {"scope": {"kind": "all"}, "language": "en", "one_file_per_group": False},
        run=run,
    ),
    "department file": lambda client, run: _ask(
        client,
        "department_export",
        {"departments": ["ai-ds"], "genders": ["M", "F"], "language": "en"},
        run=run,
    ),
    "printout": lambda client, run: _ask(client, "timetable_export", run=run),
}

AS_A_JOB = {"HTTP_X_EXAM_JOBS": "1"}

#: Which row it is, when it was read, and which term is running by now.
_BESIDE = {"run_id", "run_revision", "running_term", "source_run_id"}
_WHEN = {"saved_at", "created_at", "snapshot_timestamp", "checked_at"}


def _said(value):
    if isinstance(value, dict):
        return {key: _said(item) for key, item in value.items() if key not in _BESIDE | _WHEN}
    return [_said(item) for item in value] if isinstance(value, list) else value


@both_states
@pytest.mark.parametrize("action", ACTIONS)
def test_a_saved_timetable_answers_as_it_did_before_the_next_term(client_, saved, action, running):
    before = ACTIONS[action](client_, saved)
    next_term_begins(running)
    assert _said(ACTIONS[action](client_, saved)) == _said(before)


@both_states
def test_an_action_run_as_a_job_gives_the_same_timetable(client_, saved, settings, running):
    before = ACTIONS["optimise"](client_, saved)
    next_term_begins(running)
    settings.EXAM_JOBS_ENABLED = settings.EXAM_JOBS_RUN_INLINE = True
    job = _on(client_, saved, "optimize_loaded", status=202, headers=AS_A_JOB)["job"]
    answer = client_.get(reverse("exam_timetable_job_result", args=[job["id"]])).json()
    assert (answer["exam_term"], answer["running_term"]) == ("1448/1", f"1448/{running}")
    for part in ("schedule", "section_enrollment", "conflicts", "input_fingerprint"):
        assert answer[part] == before[part]


def test_every_timetable_is_sent_with_its_own_term_and_the_running_one(client_, saved):
    next_term_begins(running=2)
    sent = ("open", "check", "optimise", "fix", "courses to add", "add courses", "copy", "save")
    for action in sent:
        answer = ACTIONS[action](client_, saved)
        terms = (answer["exam_term"], answer["running_term"])
        assert terms == ("1448/1", "1448/2"), action
    # Told to the page, never written into the timetable.
    for stored in ExamTimetableRun.objects.values_list("result_json", flat=True):
        assert not {"exam_term", "running_term"} & set(json.loads(stored))


def test_a_course_that_has_lost_its_students_is_refused_with_the_timetables_term(client_, built):
    """Dropped by everybody in 1448/1; 1448/2 still teaches it."""
    next_term_begins(running=2)
    links_of_term("1448", "1").filter(term_section__course_key="LX101").delete()
    refused = _on(client_, built, status=400)
    assert (refused["code"], refused["unavailable_courses"]) == ("courses_unavailable", ["LX101"])
    assert (refused["exam_term"], refused["running_term"]) == ("1448/1", "1448/2")
    assert "of term 1448/1" in refused["error"] and "Load Courses" not in refused["error"]
    # The Add courses list names it, with the terms its sentence needs.
    listed = ACTIONS["courses to add"](client_, built)
    assert [course["course_code"] for course in listed["missing"]] == ["LX101"]
    assert (listed["exam_term"], listed["running_term"]) == ("1448/1", "1448/2")


# ── a new timetable ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("multistart", [False, True], ids=["build", "multistart"])
def test_a_new_timetable_is_of_the_running_term_while_students_register_for_the_next(
    client_, settings, multistart
):
    settings.TIMETABLE_EXAM_MULTISTART_ENABLED = True

    def build():
        answer = _build(client_, multistart=multistart, n_runs=2)
        return corpus.comparable_report(answer["multistart"]) if multistart else _said(answer)

    courses, timetable = _load_courses(client_), build()
    next_term_begins(running=1)
    assert _load_courses(client_) == courses
    assert courses["term"] == "1448/1"
    assert build() == timetable


def test_a_new_timetable_of_the_next_term_is_built_beside_the_one_that_is_open(client_, saved):
    """State C: the 1448/1 timetable is still open in one tab."""
    checked = _on(client_, saved)
    next_term_begins(running=2)

    courses = _load_courses(client_)
    assert courses["term"] == "1448/2"
    students = {row["course_code"]: row["enrolled_count"] for row in courses["courses"]}
    assert students["NX900"] == 6, "a course of 1448/2 alone"
    new = _build(client_)
    assert (new["exam_term"], new["running_term"]) == ("1448/2", "1448/2")
    stored = json.loads(ExamTimetableRun.objects.get(pk=new["run_id"]).result_json)
    assert saved_exam_term(stored) == NEXT
    assert {
        code: sum(row["student_count"] for row in rows)
        for code, rows in stored["section_enrollment"].items()
    } == students

    assert _said(_on(client_, saved)) == _said(checked)
    assert _on(client_, new)["source_inputs_changed"] is False


@pytest.mark.parametrize("language", ["en", "ar"])
@both_states
def test_the_panel_that_loads_the_courses_names_the_running_term(client_, language, running):
    save_defaults(1448, 2, 1448, running)
    page = client_.get(reverse("exam_timetable_page"), HTTP_ACCEPT_LANGUAGE=language)
    named = f'<bdi id="examCoursesTerm" dir="ltr">1448/{running}</bdi>'
    words = {
        "en": f"actual enrollments of term {named} from imported student timetables.",
        "ar": f"التسجيلات الفعلية للفصل {named} في الجداول الدراسية المستوردة للطلاب.",
    }
    assert words[language] in page.content.decode()


# ── which term each one is of ────────────────────────────────────────────────


def _listed(client):
    return {row["id"]: row["exam_term"] for row in _ask(client, "timetable_list")["runs"]}


def test_the_list_and_the_files_name_the_term_of_each_timetable(client_, built):
    """State C: timetables of two terms stand side by side, on the screen and on paper."""
    next_term_begins(running=2)
    new = _build(client_)
    terms = {built["run_id"]: "1448/1", new["run_id"]: "1448/2"}
    assert _listed(client_) == terms
    for run in (built, new):
        term = terms[run["run_id"]]
        facts = [row[:2] for row in ACTIONS["printout"](client_, run)["QA Summary"]]
        assert ("Term", term) in facts
        department = ACTIONS["department file"](client_, run)
        assert all(rows[1][0].endswith(f" · Term {term}") for rows in department.values())


@pytest.mark.parametrize(
    "board",
    ["{", "{}", '{"section_enrollment": [1]}', '{"section_enrollment": {"LX101": [null]}}'],
)
def test_a_damaged_timetable_is_listed_without_a_term_beside_the_others(client_, built, board):
    damaged = ExamTimetableRun.objects.create(label="Damaged", result_json=board)
    assert _listed(client_) == {damaged.pk: "", built["run_id"]: "1448/1"}
    assert _ask(client_, "timetable_detail", run={"run_id": damaged.pk})["exam_term"] == ""


def test_a_list_reads_a_board_once_for_its_term(client_, built):
    """A board is over a megabyte and a page of the list has ten."""
    assert _listed(client_) == {built["run_id"]: "1448/1"}
    with CaptureQueriesContext(connection) as queries:
        assert _listed(client_) == {built["run_id"]: "1448/1"}
    assert not [query for query in queries if "result_json" in query["sql"]]
    # Another timetable under the number of one that was deleted.
    next_term_begins(running=2)
    new = ExamTimetableRun.objects.get(pk=_build(client_)["run_id"])
    ExamTimetableRun.objects.all().delete()
    ExamTimetableRun.objects.create(pk=built["run_id"], result_json=new.result_json)
    assert _listed(client_) == {built["run_id"]: "1448/2"}


# ── a timetable stays of its term ────────────────────────────────────────────


@pytest.fixture
def lists_of_the_next_term(monkeypatch):
    """However it came about: the students were read from 1448/2."""
    next_term_begins(running=1)
    evaluate = exam_views.evaluate_exam_schedule
    monkeypatch.setattr(
        exam_views, "evaluate_exam_schedule", lambda *, of, **rest: evaluate(of=NEXT, **rest)
    )


def _runs():
    return list(ExamTimetableRun.objects.order_by("pk").values())


MADE_FROM_IT = {
    "save": lambda client, run, **asked: _save(client, run, board=_dragged(run), **asked),
    "optimise": lambda client, run, **asked: _on(client, run, "optimize_loaded", **asked),
    "fix": lambda client, run, **asked: _on(
        client, run, "minimum_change_repair", board=_dragged(run), **asked
    ),
    "add courses": _add,
}


@pytest.mark.parametrize("action", MADE_FROM_IT)
def test_nothing_of_another_term_is_saved_from_a_timetable(
    client_, built, lists_of_the_next_term, action
):
    runs = _runs()
    refused = MADE_FROM_IT[action](client_, built, status=409)
    assert refused["error_code"] == "save_term_changed"
    assert "is of term 1448/1" in refused["error"] and "from term 1448/2" in refused["error"]
    assert _runs() == runs


def test_a_job_that_would_save_another_term_ends_with_the_same_refusal(
    client_, built, lists_of_the_next_term, settings
):
    settings.EXAM_JOBS_ENABLED = settings.EXAM_JOBS_RUN_INLINE = True
    runs = _runs()
    job = MADE_FROM_IT["save"](client_, built, status=202, headers=AS_A_JOB)["job"]
    answer = client_.get(reverse("exam_timetable_job_result", args=[job["id"]]))
    assert (answer.status_code, answer.json()["error_code"]) == (409, "save_term_changed")
    assert _runs() == runs


def test_the_store_never_writes_another_term_over_a_timetable(client_, built):
    next_term_begins(running=2)
    other = ExamTimetableRun.objects.get(pk=_build(client_)["run_id"])
    runs = _runs()
    target = RunTarget(run_id=built["run_id"], revision=built["run_revision"])
    with pytest.raises(SaveTermChanged), transaction.atomic():
        overwrite_run(target, label="Overwritten", result_json=other.result_json)
    assert _runs() == runs


@pytest.mark.parametrize("named", [0, 2], ids=["no-term", "two-terms"])
def test_a_timetable_that_does_not_say_its_term_is_shown_but_not_worked_on(client_, built, named):
    run = ExamTimetableRun.objects.get(pk=built["run_id"])
    stored = json.loads(run.result_json)
    rows = [row for rows in stored["section_enrollment"].values() for row in rows]
    if named:
        rows[0]["term"] = "2"
    else:
        for row in rows:
            row["academic_year"] = row["term"] = ""
    run.result_json = json.dumps(stored)
    run.save(update_fields=["result_json"])

    assert _ask(client_, "timetable_detail", run=built)["exam_term"] == ""
    assert _listed(client_) == {built["run_id"]: ""}
    printout = ACTIONS["printout"](client_, built)
    assert printout["Schedule"]
    assert "Term" not in [row[0] for row in printout["QA Summary"]]
    runs = _runs()
    asked = {"status": 400, "expected_input_fingerprint": built["input_fingerprint"]}
    refusals = [
        _on(client_, built, mode, **asked)
        for mode in (None, "save_loaded_changes", "optimize_loaded", "minimum_change_repair")
    ]
    refusals += [_add(client_, built, status=400), _other_times(client_, built, status=400)]
    # The lists and the student file: not "rebuild and save it", which is refused above.
    course = {"scope": {"kind": "course", "exam": "LX101"}}
    refusals += [
        _ask(client_, view, asked, run=built, status=409)
        for view, asked in (
            ("roster_index", None),
            ("roster_detail", course),
            ("student_export", {**course, "language": "en", "one_file_per_group": False}),
        )
    ]
    for refused in refusals:
        assert refused["code"] == "exam_term_unknown"
        assert "does not say which term it is of" in refused["error"]
    assert _runs() == runs
