"""Every route of the site: an ADVISOR meets only their own students, and an
account without a role meets nothing.

The routes are read from the URL configuration, so a route added later is asked
too: with a GET or, if it takes none, with a POST. One that has no name, that needs
a value this file has no example of, or that answers none of the questions fails
the test, and the message says what to add.

The rule for a student number: a number of somebody else's student never appears.
When the caller typed it, the answer may repeat it, but no more often than it
repeats a number that nobody has.

The reports are held to more: an advisor's answer is the one the whole programme
would give if the advisor's own students were its only students.
"""

from __future__ import annotations

import io
import itertools
import json
import re
import uuid
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from urllib.response import addinfourl

import pytest
from django.contrib.auth import get_user
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import NoReverseMatch, get_resolver, reverse
from django.urls.resolvers import URLResolver
from django.utils import timezone

from core import authz
from core.models import (
    AcademicAdvisor,
    AdvisorConversation,
    AdvisorEscalation,
    AdvisorMessage,
    Course,
    DeliveryBoard,
    ExamTimetableJob,
    ExamTimetableRun,
    PlannerDraft,
    PlannerJob,
    Prerequisite,
    ProgrammeRequirement,
    ScenarioStudentMap,
    SectionPlacement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
    TermSectionMeeting,
    TimeSlotTemplate,
    TimetableFeedback,
    TimetableRepairCandidate,
    TimetableRepairGlobalPlan,
    TimetableRepairJob,
    TimetableRepairRun,
    TimetableRequest,
    TimetableRequestChange,
    TimetableRequestMessage,
    TimetableScenario,
)
from core.services import llm_backend, people_names
from core.services.rbac import (
    ROLE_ADVISOR,
    ROLE_GENERAL_ADVISOR,
    ensure_role_groups,
    set_user_scope,
)
from tests import training_kit

pytestmark = pytest.mark.django_db

PROGRAM = "AI"
YEAR, TERM = "1448", "1"
ADVISOR, OTHER = "ADV-OWN", "ADV-OTHER"

# The marked students come first by number, so a limit applied before the scope
# would leave the advisor's own students out.
MARKED = {4450101: OTHER, 4450102: OTHER, 4450103: ""}
OWN = {4450801: ADVISOR, 4450802: ADVISOR}
TYPED = 4450101
#: For each student a number of the same shape that nobody has.
NOBODY = {sid: sid + 9000 for sid in (*MARKED, *OWN)}
#: In every text of a marked student, and of what belongs to one.
MARK, OWN_MARK = "MARKEDSTUDENT", "OWNSTUDENT"

ROOT, NEXT = "RT101", "NX201"
REPORTS = {
    "recommendation_debug_view",
    "export_recommendation_debug_csv",
    "export_recommendation_debug_xlsx",
    "conflict_matrix_view",
    "export_conflict_matrix_xlsx",
    "course_eligibility_view",
    "export_course_eligibility_csv",
    "missing_high_priority_view",
    "export_missing_high_priority_xlsx",
}
#: Counts only: these two never name a student, for any role.
WITHOUT_NUMBERS = {"conflict_matrix_view", "export_conflict_matrix_xlsx"}
GROUP_AVAILABILITY = {"group_availability_compute", "group_availability_export_xlsx"}
#: Routes that answer none of the questions below, so the walk learns nothing from
#: them. A new one fails the walk until it gets an example or, with a reason, a line here.
SILENT = {
    # Switched off, or for development only.
    "telegram_webhook",
    "telegram_card",
    "telegram_card_asset",
    "telegram_link_start",
    "telegram_link_confirm",
    "telegram_link_reauthenticate",
    "dev_student_advisor_v21_lab",
    "student_test_sign_in",
    # The marked student's question, feedback case, timetable request and training letter: not
    # found is the right answer.
    "advisor_inbox_case",
    "advisor_inbox_case_action",
    "staff_timetable_feedback_case",
    "staff_timetable_feedback_action",
    "staff_timetable_feedback_redact",
    "staff_timetable_feedback_bulk",
    "staff_timetable_request",
    "staff_timetable_request_action",
    # The public page of a letter, asked with a code that no letter has: whoever holds one
    # may read it, which test_letter_check says.
    "letter_check_code",
    # They read no student: the text that was sent, a signed answer of the
    # planner's own, the caller's own account.
    "classify",
    "parse_and_classify",
    "planner_graduation_projection",
    "profile_change_username",
    "profile_change_password",
}
#: What an account without a role may still do: sign in, sign out, pick a language, and check
#: a letter, as anybody can.
OPEN_TO_EVERYONE = {"login", "logout", "set_language", "letter_check", "letter_check_code"}


# ── the data ─────────────────────────────────────────────────────


def _student(sid: int, advisor: str, mark: str) -> None:
    Student.objects.create(
        student_id=sid,
        name=f"{mark} {sid}",
        registration_no=f"{mark}-REG",
        nationality=f"{mark}-NAT",
        status=f"{mark}-STATUS",
        program=PROGRAM,
        section="M",
        advisor_id=advisor,
        gpa=1.5,
        total_earned_credits=30,
        current_registered_credits=3,
    )


def _language_model(request, *_args, **_kwargs):
    """A model that is there and says next to nothing: the rest of an answer is the site's."""
    answer = {"data": [{"id": "a-model"}], "choices": [{"message": {"content": "Hello."}}]}
    return addinfourl(io.BytesIO(json.dumps(answer).encode()), {}, request.full_url)


@pytest.fixture
def world(settings, monkeypatch) -> SimpleNamespace:
    settings.TIMETABLE_FEEDBACK_ENABLED = True
    settings.TIMETABLE_REQUESTS_ENABLED = True
    settings.STUDENT_ADVISOR_V2_ENABLED = True
    settings.EXTENSIONS_ENABLED = True
    monkeypatch.setattr(llm_backend, "_http_open", _language_model)
    ensure_role_groups()

    for code, term in ((ROOT, 1), (NEXT, 3), ("NX202", 5), ("NX203", 7), ("DN101", 1)):
        Course.objects.create(course_code=code, description=code, credit_hours=3)
        ProgrammeRequirement.objects.create(
            program=PROGRAM, course_code=code, course_name=code, programme_term=term, credit_hours=3
        )
        if code.startswith("NX"):
            # Three courses wait for ROOT, which makes it a high-priority one.
            Prerequisite.objects.create(
                program=PROGRAM, course_code=code, prerequisite_course_code=ROOT
            )
    for advisor in (ADVISOR, OTHER):
        AcademicAdvisor.objects.create(
            advisor_id=advisor, full_name=advisor, email=f"{advisor}@example.edu"
        )
    section = TermSection.objects.create(
        academic_year=YEAR,
        term=TERM,
        course_code="DN101",
        course_number="DN101",
        course_key="DN101",
        section="M1",
    )
    TermSectionMeeting.objects.create(
        term_section=section, day="SUN", start_time="09:00", end_time="10:15"
    )
    done = Course.objects.get(course_code="DN101")
    for sid, advisor in {**MARKED, **OWN}.items():
        _student(sid, advisor, MARK if sid in MARKED else OWN_MARK)
        StudentCourse.objects.create(student_id=sid, course=done, status="studying")
        StudentTermSection.objects.create(
            student_id=sid,
            academic_year=YEAR,
            term=TERM,
            term_section=section,
            source="scraper_timetable",
        )

    # One object of each kind that a route can name, all of the marked students.
    note = {"note": MARK, "students": list(MARKED)}
    scenario = TimetableScenario.objects.create(
        academic_year=YEAR, term=TERM, name="Scenario", gender="M", programs=[PROGRAM]
    )
    board = DeliveryBoard.objects.create(
        scenario=scenario, label="Term 1", nominal_term=1, program=PROGRAM
    )
    placed = TermSection.objects.create(
        scenario=scenario, course_code=NEXT, course_number=NEXT, course_key=NEXT, section="S1"
    )
    placement = SectionPlacement.objects.create(
        board=board, term_section=placed, day="MON", start_time="09:00", end_time="10:15"
    )
    for sid in MARKED:
        ScenarioStudentMap.objects.create(
            scenario=scenario, student_id=sid, primary_term=1, recommended_courses=[NEXT]
        )
        StudentTermSection.objects.create(
            student_id=sid, academic_year=YEAR, term=TERM, term_section=placed, source="auto_assign"
        )
    exam_run = ExamTimetableRun.objects.create(label=MARK, result_json=json.dumps(note))
    repair_run = TimetableRepairRun.objects.create(
        scenario=scenario, target_placement=placement, summary_json=note, before_snapshot=note
    )
    TimetableRepairCandidate.objects.create(
        run=repair_run,
        candidate_id="c1",
        day="MON",
        start_time="09:00",
        end_time="10:15",
        metrics_json=note,
    )
    plan = TimetableRepairGlobalPlan.objects.create(
        scenario=scenario, request_signature="s", summary_json=note, simulation_json=note
    )
    job = uuid.uuid4()
    done_job = {"id": job, "status": "succeeded"}
    PlannerJob.objects.create(
        **done_job, scenario=scenario, mode="optimise_current", result_json=note
    )
    ExamTimetableJob.objects.create(
        **done_job, kind="build", request_payload=note, result_run=exam_run
    )
    TimetableRepairJob.objects.create(
        **done_job,
        scenario=scenario,
        kind="repair_analysis",
        request_signature="s",
        result_json=note,
    )
    draft = PlannerDraft.objects.create(
        student_id=TYPED,
        course_codes=[ROOT],
        alternatives=[note],
        expires_at=timezone.now() + timedelta(days=1),
    )
    conversation = AdvisorConversation.objects.create(student_id=TYPED, title=MARK)
    asked = AdvisorMessage.objects.create(conversation=conversation, role="STUDENT", content=MARK)
    answer = AdvisorMessage.objects.create(
        conversation=conversation, role="ASSISTANT", in_reply_to=asked, content=MARK
    )
    question = AdvisorEscalation.objects.create(
        conversation=conversation,
        source_message=answer,
        student_id=TYPED,
        reason_code="STUDENT_REQUESTED",
        generated_summary=MARK,
        evidence_snapshot={"question": MARK, "assistant_answer": MARK},
    )
    feedback = TimetableFeedback.objects.create(
        student_id=TYPED,
        academic_year=YEAR,
        term=TERM,
        program_at_submission=PROGRAM,
        routed_advisor_id=OTHER,
    )
    # One request of each student, so that an advisor's list has rows to be right about.
    asked_for = {}
    for sid, advisor in {**MARKED, **OWN}.items():
        words = MARK if sid in MARKED else OWN_MARK
        asked_for[sid] = TimetableRequest.objects.create(
            student_id=sid,
            academic_year=YEAR,
            term=TERM,
            program_at_submission=PROGRAM,
            routed_advisor_id=advisor,
            held_kind="REGISTERED",
        )
        TimetableRequestChange.objects.create(
            case=asked_for[sid],
            position=1,
            kind="ADD",
            course_code=NEXT,
            course_name=words,
            to_section="M1",
        )
        TimetableRequestMessage.objects.create(
            case=asked_for[sid], audience="STUDENT_VISIBLE", author_kind="STUDENT", body=words
        )
    # Two of a marked student's requests for a training letter: one waits, and one has its letter.
    letters = [training_kit.row(TYPED, MARK), training_kit.row(TYPED, MARK, issued=True)]
    values = {
        "student_id": [TYPED, *list(OWN)[:1]],
        "object_id": [str(TYPED)],
        "id": ["1"],
        "content_type_id": ["1"],
        "app_label": ["auth"],
        "url": ["nowhere"],
        "advisor_id": [OTHER],
        "course_code": [ROOT],
        "reference": [
            feedback.reference,
            question.reference,
            asked_for[TYPED].reference,
            *(letter.reference for letter in letters),
        ],
        "escalation_id": [question.id],
        "conversation_id": [conversation.id],
        "message_id": [answer.id],
        "point_id": [uuid.uuid4()],
        "draft_id": [draft.id],
        "job_id": [job],
        "plan_id": [plan.id],
        # Exam runs have an integer id, repair runs a UUID.
        "run_id": [exam_run.id, repair_run.id],
        "candidate_id": ["c1"],
        "scenario_id": [scenario.id],
        "section_id": [section.id],
        "board_id": [board.id],
        "placement_id": [placement.id],
        "token": ["a-token"],
        "asset_path": ["card.css"],
        # The people pages (person_page and its actions).
        "user_id": [User.objects.create_user(username="somebody").id],
        # Their names (person_names and its repairs).
        "person_id": [people_names.new_person("Somebody Else", source="tests").pk],
        # Class times somebody saved under a name (tw_slot_template_update, _delete).
        "template_id": [TimeSlotTemplate.objects.create(name="Morning", created_by="somebody").id],
        # The student services: an extension, a department and a part of its settings.
        "extension": ["training"],
        "department": ["aids"],
        "part": ["dates", "signature-end"],
        "code": ["0000-0000-0000-0000"],
    }
    return SimpleNamespace(values=values)


def _account(name: str, role: str | None = None, **scope: str) -> Client:
    user = User.objects.create_user(username=name)
    if role:
        user.groups.add(Group.objects.get(name=role))
        set_user_scope(user.id, **scope)
    client = Client(raise_request_exception=False)
    client.force_login(user)
    return client


# ── the routes ───────────────────────────────────────────────────


def _patterns(resolver=None, namespaces=(), outer=()):
    """(full name, parameter names, route) of every pattern in the URL configuration."""
    for entry in (resolver or get_resolver()).url_patterns:
        pattern = entry.pattern
        inner = getattr(pattern, "converters", None) or pattern.regex.groupindex
        parameters = (*outer, *inner)
        if isinstance(entry, URLResolver):
            spaces = (*namespaces, entry.namespace) if entry.namespace else namespaces
            yield from _patterns(entry, spaces, parameters)
        else:
            name = ":".join((*namespaces, entry.name)) if entry.name else ""
            yield name, parameters, f"{':'.join(namespaces)} {pattern}".strip()


def _named_routes(world) -> list[tuple[str, dict]]:
    """Every named route with each set of example values that fits it."""
    routes, problems = [], []
    for name, parameters, route in _patterns():
        if not name:
            # Django's own admin has a few redirects without a name.
            if not route.startswith("admin "):
                problems.append(f"{route!r} has no name: give it one")
            continue
        unknown = [p for p in parameters if p not in world.values]
        if unknown:
            problems.append(f"{name!r}: add an example of {unknown} to world.values")
            continue
        fitting = []
        for chosen in itertools.product(*(world.values[p] for p in parameters)):
            kwargs = dict(zip(parameters, chosen, strict=True))
            try:
                reverse(name, kwargs=kwargs)
            except NoReverseMatch:
                continue
            fitting.append((name, kwargs))
        if not fitting:
            problems.append(f"{name!r}: no example in world.values fits {list(parameters)}")
        routes += fitting
    assert not problems, "Routes this test cannot ask yet:\n" + "\n".join(problems)
    return routes


# ── what an answer says ──────────────────────────────────────────


def _unpack(data: bytes, parts: list[str]) -> None:
    """The text of ``data``; an Excel or zip file is opened, part by part."""
    if data[:4] != b"PK\x03\x04":
        parts.append(data.decode("utf-8", "replace"))
        return
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            parts.append(name)
            _unpack(archive.read(name), parts)


def _said(response) -> str:
    body = b"".join(response.streaming_content) if response.streaming else response.content
    # The length says nothing the body does not, and packing makes it depend on digits.
    parts = [f"{k}: {v}" for k, v in response.headers.items() if k != "Content-Length"]
    _unpack(body, parts)
    return "\n".join(parts)


def _numbers(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"(?<!\d)\d{7}(?!\d)", text)]


def _ask(client: Client, name: str, kwargs: dict, params: dict):
    """A GET; the same question as a POST where a route takes no GET."""
    authz._rate_buckets.clear()  # the walk is not a person clicking
    url = reverse(name, kwargs=kwargs)
    response = client.get(url, params)
    if response.status_code == 405:
        response = client.post(url, data=json.dumps(params), content_type="application/json")
    return response


def _questions(world) -> list[dict]:
    """What every route is asked; a route ignores the parameters it does not know."""
    typed, message = TYPED, f"Tell me about student {TYPED}"
    examples = {key: str(values[0]) for key, values in world.values.items()}
    base = {
        "year": YEAR,
        "academic_year": YEAR,
        "semester": TERM,
        "term": TERM,
        "program": PROGRAM,
        "programme": PROGRAM,
        "course_code": ROOT,
        "advisor_id": ADVISOR,
    }
    foreign = {"student_id": typed, "advisor_id": OTHER, "search": typed, "q": typed}
    return [
        {},
        base,
        {**base, "course_code": NEXT},
        {**base, "limit": "1"},
        {**base, "limit": "100000"},
        {**base, "section": "M"},
        {**base, "join_years": typed},
        {**base, "limit": "100000", "join_years": typed, "section": "M"},
        {**base, "student_ids": [typed]},
        {**base, "student_ids": [*OWN, *MARKED], "message": message},
        {**base, **foreign, "message": message},
        {**examples, **base, "student_id": next(iter(OWN)), "message": message},
    ]


def _swap(question: dict, numbers: set[int]) -> dict:
    """The same question, with a number that nobody has for each of ``numbers``."""
    text = json.dumps(question, default=str)
    for number in numbers:
        text = text.replace(str(number), str(NOBODY[number]))
    return json.loads(text)


def _walk(client: Client, world, *, hidden: set[int], marks: tuple[str, ...]) -> list[str]:
    """Ask every route every question; what an answer says about ``hidden`` students."""
    found, user, silent = [], get_user(client), {}
    for name, kwargs in _named_routes(world):
        client.force_login(user)  # one of the routes signs the account out
        silent.setdefault(name, True)
        for params in _questions(world):
            response = _ask(client, name, kwargs, params)
            if response.status_code < 400 or response.status_code == 403:
                silent[name] = False
            text = _said(response)
            numbers = _numbers(text)
            typed = hidden & set(_numbers(repr((kwargs, params))))
            where = f"{name} {kwargs or ''} {params} -> {response.status_code}"
            if response.status_code >= 500:
                found.append(f"{where}: an error page, so nothing was checked")
            if any(mark in text for mark in marks):
                found.append(f"{where}: text of a student who is not theirs")
            if hidden & set(numbers) - typed:
                found.append(f"{where}: number of a student who is not theirs")
            repeated = typed & set(numbers)
            if repeated:
                other = _ask(client, name, _swap(kwargs, typed), _swap(params, typed))
                other = _numbers(_said(other))
                if any(numbers.count(n) > other.count(NOBODY[n]) for n in repeated):
                    found.append(f"{where}: more about a typed number than was typed")
    found += [
        f"{name}: no question got an answer, so nothing was checked. Add what it needs to"
        " _questions, or name it in SILENT"
        for name, nothing in silent.items()
        if nothing and name not in SILENT
    ]
    return found


# ── the tests ────────────────────────────────────────────────────


def test_an_advisor_meets_only_their_own_students_on_every_route(world) -> None:
    client = _account("own-advisor", ROLE_ADVISOR, advisor_id=ADVISOR)

    found = _walk(client, world, hidden=set(MARKED), marks=(MARK,))

    assert not found, f"{len(found)} answers:\n" + "\n".join(found[:40])


def test_the_list_of_timetable_requests_has_the_advisors_own_students(world) -> None:
    """The walk above says that nobody else is on it, which an empty list would pass too."""
    client = _account("own-advisor", ROLE_ADVISOR, advisor_id=ADVISOR)

    text = _said(client.get(reverse("staff_timetable_requests")))

    assert set(OWN) <= set(_numbers(text)) and not set(MARKED) & set(_numbers(text))


def test_an_advisor_without_an_advisor_id_meets_no_student_on_any_route(world) -> None:
    client = _account("blank-advisor", ROLE_ADVISOR, advisor_id="  ")

    found = _walk(client, world, hidden={*MARKED, *OWN}, marks=(MARK, OWN_MARK))

    assert not found, f"{len(found)} answers:\n" + "\n".join(found[:40])


#: What the two higher roles get when nobody fits the filters of the high-priority
#: report. An advisor gets the ordinary answer, without rows.
NOBODY_FITS = '{"count": 0, "results": [], "filters": {}}'


def _without_writing_time(text: str) -> str:
    """Two equal workbooks may carry different times of writing."""
    return re.sub(r"\d{4}-\d\d-\d\dT[\d:]+Z", "", text)


def test_an_advisors_report_is_the_report_of_a_programme_of_their_own_students(world) -> None:
    """Rows, counts, samples, limits and filters alike, and none of it empty by accident."""
    advisor = _account("own-advisor", ROLE_ADVISOR, advisor_id=ADVISOR)
    general = _account("general", ROLE_GENERAL_ADVISOR, departments=PROGRAM)
    assert {name for name, _kwargs in _named_routes(world)} >= REPORTS
    asked = [(name, q) for name in sorted(REPORTS) for q in _questions(world) if q]

    def answers(client: Client) -> list[str]:
        responses = [_ask(client, name, {}, params) for name, params in asked]
        assert {response.status_code for response in responses} == {200}
        return [_without_writing_time(_said(response)) for response in responses]

    own, whole = answers(advisor), answers(general)
    for sid in MARKED:
        Student.objects.get(student_id=sid).delete()
    alone = answers(general)

    differ = [
        question
        for question, a, b in zip(asked, own, alone, strict=True)
        if a != b and not (NOBODY_FITS in b and '"count": 0' in a and '"items": []' in a)
    ]
    assert not differ, f"{len(differ)} answers:\n" + "\n".join(map(str, differ[:40]))
    for name in REPORTS:
        mine = [text for (report, _params), text in zip(asked, own, strict=True) if report == name]
        everyone = [t for (report, _params), t in zip(asked, whole, strict=True) if report == name]
        assert mine[0] != everyone[0], name
        if name not in WITHOUT_NUMBERS:
            assert set(MARKED) <= {n for text in everyone for n in _numbers(text)}, name
            assert set(OWN) <= {n for text in mine for n in _numbers(text)}, name


def test_group_availability_says_the_same_about_a_foreign_and_an_unknown_number(world) -> None:
    client = _account("own-advisor", ROLE_ADVISOR, advisor_id=ADVISOR)

    for name in sorted(GROUP_AVAILABILITY):
        answers = []
        for strangers in (list(MARKED), [NOBODY[sid] for sid in MARKED]):
            response = _ask(client, name, {}, {"student_ids": [*OWN, *strangers]})
            assert response.status_code == 200
            text = _said(response)
            assert set(OWN) | set(strangers) <= set(_numbers(text))
            for stranger, label in zip(strangers, "ABC", strict=True):
                text = text.replace(str(stranger), label)
            answers.append(_without_writing_time(text))
        assert answers[0] == answers[1], name


def test_an_account_without_a_role_is_refused_on_every_route(world) -> None:
    client = _account("no-role")
    pages = {"headers": {"accept": "text/html"}}
    wrong = []

    for name, kwargs in _named_routes(world):
        url = reverse(name, kwargs=kwargs)
        if name in OPEN_TO_EVERYONE:
            continue
        for how, response in (
            ("page", client.get(url, **pages)),
            ("GET", client.get(url)),
            ("POST", client.post(url)),
        ):
            if response.status_code != 403:
                wrong.append(f"{name} {how} -> {response.status_code}")

    assert not wrong, f"{len(wrong)} routes:\n" + "\n".join(wrong[:40])
    for name, kwargs in _named_routes(world):
        if name not in OPEN_TO_EVERYONE:
            continue
        url = reverse(name, kwargs=kwargs)
        for method in ("get", "post"):
            client = _account(f"no-role-{name}-{method}")
            assert getattr(client, method)(url).status_code != 403, (name, method)
