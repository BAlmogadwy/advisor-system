"""Exam timetables and student lists by role: cases written by hand from the plan.

One timetable of the whole college (men of CS, IS and AI; women of CS2 and IS). What a
person may see is said here as lists of students, and looked for in every answer, inside
the Excel files too.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from html import unescape

import pytest
from django.test import Client
from django.urls import reverse

from core.models import (
    AuditLog,
    ExamTimetableJob,
    ExamTimetableRun,
    ProgrammeRequirement,
    TermSection,
)
from core.services import exam_jobs
from core.services import exam_roster_view as rv
from core.services.academic_settings import save_defaults
from core.services.access import writer
from core.services.access.resolver import pairs_of
from core.services.access.write_guard import AccessRevoked
from tests.access_kit import (
    ACTOR,
    college,
    department,
    exam_run,
    keep_superuser,
    person,
    programme,
    role,
)
from tests.exam_student_export_fixture import (
    ALL_IDS,
    FEMALE_CS2,
    FEMALE_IS,
    MALE_AI,
    MALE_CS,
    MALE_IS,
    NO_COHORT,
    build_population,
    build_saved_run,
    student_name,
)

pytestmark = pytest.mark.django_db

SCOPES = [
    {"kind": "course", "exam": "MATH101"},
    {"kind": "course", "exam": "IS201"},
    {"kind": "room", "slot_index": 0, "room_code": "M-A"},
    {"kind": "room", "slot_index": 0, "room_code": "F-A"},
]


@pytest.fixture(autouse=True)
def _roles_on(settings):
    settings.ACCESS_ROLES_ENABLED = True
    keep_superuser()
    rv.ROSTER_VIEW_CACHE.clear()
    yield
    rv.ROSTER_VIEW_CACHE.clear()


@pytest.fixture
def run():
    build_population()
    return build_saved_run()


def client_of(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def get(client, name, *args, **params):
    return client.get(reverse(name, args=args), params)


def post(client, name, *args, body=None):
    return client.post(
        reverse(name, args=args), json.dumps(body or {}), content_type="application/json"
    )


def text_of(response) -> str:
    """Everything an answer says, with every file inside a workbook or zip opened."""
    body = b"".join(response.streaming_content) if response.streaming else response.content
    parts: list[str] = []

    def unpack(data: bytes) -> None:
        if data[:4] != b"PK\x03\x04":
            parts.append(data.decode("utf-8", "replace"))
            return
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                parts.append(name)
                unpack(archive.read(name))

    unpack(body)
    return "\n".join(parts)


def students_in(text: str) -> set[int]:
    numbers = {int(found) for found in re.findall(r"(?<!\d)\d{7}(?!\d)", text)}
    return {sid for sid in ALL_IDS if sid in numbers or student_name(sid) in text}


def everything_about_students(client, run) -> str:
    """Every answer of the student lists and their Excel file, in one text."""
    answers = [get(client, "exam_roster_index", run.pk)]
    answers += [post(client, "exam_roster_detail", run.pk, body={"scope": s}) for s in SCOPES]
    for query in ("4401", "4402", "testname"):
        answers.append(post(client, "exam_roster_lookup", run.pk, body={"query": query}))
    whole = {"scope": {"kind": "all"}, "language": "en", "one_file_per_group": False}
    answers.append(post(client, "exam_student_export_preflight", run.pk, body=whole))
    answers.append(post(client, "exam_student_export", run.pk, body=whole))
    assert answers[0].status_code == 200 and answers[-1].status_code == 200
    return "\n".join(text_of(answer) for answer in answers)


# ── Student lists: whole timetable, part of it, none of it ───────


def test_the_college_committee_sees_every_student(run):
    committee = client_of(person("exams", role("exam_committee", college())))

    assert students_in(everything_about_students(committee, run)) == set(ALL_IDS)


def test_cs_men_and_is_women_means_exactly_those_students(run):
    """The two areas do not mix: no women of CS, no men of IS."""
    member = person(
        "two-areas", role("exam_committee", department("CS", "M"), department("IS", "F"))
    )

    seen = students_in(everything_about_students(client_of(member), run))

    assert seen == {*MALE_CS, *FEMALE_IS}


def test_a_student_whose_side_nobody_knows_needs_both_sides(run):
    men = client_of(person("cs-men", role("exam_committee", department("CS", "M"))))
    both = client_of(person("cs-both", role("exam_committee", department("CS"))))

    assert NO_COHORT not in students_in(everything_about_students(men, run))
    assert NO_COHORT in students_in(everything_about_students(both, run))


def test_who_opened_the_lists_first_does_not_decide_what_the_next_person_sees(run):
    everything_about_students(client_of(keep_superuser()), run)
    member = client_of(person("ai", role("exam_committee", programme("AI", "M"))))

    assert students_in(everything_about_students(member, run)) == set(MALE_AI)

    everyone = client_of(keep_superuser())
    assert students_in(everything_about_students(everyone, run)) == set(ALL_IDS)


def test_a_student_of_another_department_is_answered_like_no_student_at_all(run):
    member = client_of(person("cs", role("exam_committee", department("CS"))))

    def ask(sid):
        body = post(member, "exam_roster_lookup", run.pk, body={"student_id": sid}).json()
        for own_to_the_answer in ("cached", "audit_ref", "age_seconds"):
            body.pop(own_to_the_answer, None)
        return json.dumps(body).replace(str(sid), "N")

    assert ask(MALE_IS[0]) == ask(4499999)
    assert ask(MALE_CS[0]) != ask(4499999)


def test_the_numbers_shown_count_the_persons_own_students_only(run):
    member = client_of(person("is-women", role("exam_committee", department("IS", "F"))))

    page = get(member, "exam_rosters_page", run=run.pk)
    index = get(member, "exam_roster_index", run.pk).json()

    assert "students of IS and IS2 (women) only" in " ".join(text_of(page).split())
    exams = {exam["code"]: (exam["students"], exam["programs"]) for exam in index["exams"]}
    assert exams == {
        "MATH101": (len(FEMALE_IS), {"IS": len(FEMALE_IS)}),
        "IS201": (len(FEMALE_IS), {"IS": len(FEMALE_IS)}),
    }


def test_an_excel_file_cannot_be_asked_for_somebody_elses_programme(run):
    member = client_of(person("cs", role("exam_committee", department("CS"))))
    body = {"scope": {"kind": "all"}, "language": "en", "programs": ["IS"]}

    assert post(member, "exam_student_export", run.pk, body=body).status_code == 400


def test_nobody_outside_the_timetable_opens_its_lists():
    only_cs = exam_run("CS men", ["CS"], ["M"])
    member = client_of(person("is", role("exam_committee", department("IS"))))

    for response in (
        get(member, "exam_roster_index", only_cs.pk),
        post(member, "exam_roster_detail", only_cs.pk, body={"scope": SCOPES[0]}),
        post(member, "exam_student_export", only_cs.pk, body={"scope": {"kind": "all"}}),
        get(member, "exam_timetable_detail", only_cs.pk),
        get(member, "exam_read_run", only_cs.pk),
        get(member, "exam_department_options", only_cs.pk),
    ):
        assert response.status_code == 403
    page = get(member, "exam_rosters_page", run=only_cs.pk)
    assert "CS men" not in text_of(page)


def test_a_timetable_role_opens_no_student_list(run):
    member = client_of(person("tt", role("timetable_committee", college())))

    assert get(member, "exam_roster_index", run.pk).status_code == 403
    assert get(member, "exam_read_page").status_code == 403


# ── Department files ─────────────────────────────────────────────


def test_a_department_file_holds_the_persons_own_departments(run):
    member = client_of(person("is-women", role("exam_committee", department("IS", "F"))))
    options = get(member, "exam_department_options", run.pk).json()

    assert [one["programs"] for one in options["departments"]] == [["IS"]]
    assert options["genders"] == ["F"]
    # IS women sit MATH101 and IS201: two exams each.
    assert options["departments"][0]["student_sittings"] == 2 * len(FEMALE_IS)

    chosen = options["departments"][0]["id"]
    mine = {"departments": [chosen], "genders": ["F"], "language": "en"}
    assert post(member, "exam_department_export", run.pk, body=mine).status_code == 200
    for foreign in ({"genders": ["M"]}, {"departments": ["cs"]}):
        asked = post(member, "exam_department_export", run.pk, body={**mine, **foreign})
        assert asked.status_code == 400


# ── Looking and changing ─────────────────────────────────────────


def test_a_part_of_a_timetable_is_read_without_numbers_and_changed_by_nobody(run):
    member = client_of(person("ai", role("exam_committee", programme("AI"))))

    page = get(member, "exam_read_run", run.pk)
    said = text_of(page)
    assert page.status_code == 200 and "MATH101" in said and "IS201" not in said
    assert not students_in(said) and "Clashes" not in said
    assert "IS201" in text_of(get(member, "exam_read_run", run.pk, show="all"))

    # The full answer of the builder, its Excel file and every change need all of it.
    assert get(member, "exam_timetable_detail", run.pk).status_code == 403
    assert get(member, "exam_timetable_export", run.pk).status_code == 403
    assert post(member, "exam_timetable_copy", run.pk).status_code == 403
    assert (
        post(member, "exam_timetable_delete", run.pk, body={"confirm": "DELETE"}).status_code == 403
    )
    asked = {"mode": "check_loaded_schedule", "previous_run_id": run.pk, "base_schedule": []}
    assert post(member, "exam_timetable_build", body=asked).status_code == 403
    assert ExamTimetableRun.objects.count() == 1


@pytest.mark.parametrize(
    ("language", "line"),
    [
        ("en", "Exam timetable of term {of}. The running term is {running}."),
        ("ar", "جدول اختبارات الفصل {of}. الفصل الجاري هو {running}."),
    ],
)
def test_a_reader_is_told_when_the_timetable_is_not_of_the_running_term(run, language, line):
    dean = client_of(person("dean", role("vice_dean", college())))
    url = reverse("exam_read_run", args=[run.pk])
    for running, told in ((1, False), (2, True)):
        save_defaults(1448, 2, 1448, running)
        page = text_of(dean.get(url, HTTP_ACCEPT_LANGUAGE=language))
        terms = {"of": "1448/1", "running": f"1448/{running}"}
        terms = {name: f'<bdi dir="ltr">{term}</bdi>' for name, term in terms.items()}
        assert (line.format(**terms) in page) is told
        assert "MATH101" in page, "and the timetable is there either way"


@pytest.mark.parametrize(("language", "word"), [("en", "Term"), ("ar", "الفصل")])
def test_a_reader_sees_in_the_list_which_term_each_timetable_is_of(run, language, word):
    data = json.loads(run.result_json)
    for groups in data["section_enrollment"].values():
        for group in groups:
            group["term"] = "2"
    ExamTimetableRun.objects.create(label="The next one", result_json=json.dumps(data))
    exam_run("Of no term", ["CS"], ["M"])
    dean = client_of(person("dean", role("vice_dean", college())))
    page = text_of(dean.get(reverse("exam_read_page"), HTTP_ACCEPT_LANGUAGE=language))
    assert f'<th scope="col" role="columnheader">{word}</th>' in page
    cells = re.findall(r'<td role="cell" class="rt-term[^>]*>(.*?)</td>', page, re.S)
    terms = [re.findall('<bdi dir="ltr">(.*?)</bdi>', cell) for cell in cells]
    assert terms == [[], ["1448/2"], ["1448/1"]]


@pytest.mark.parametrize(
    ("asked", "answer"),
    [
        ({"programs": ["CS"], "sections": ["M"]}, 200),
        ({"programs": ["CS"], "sections": ["M", "F"]}, 403),
        ({"programs": ["CS"], "sections": []}, 403),
        ({"programs": ["CS", "IS"], "sections": ["M"]}, 403),
        ({"programs": [], "sections": ["M"]}, 403),
        # Says nothing about whom it is for: the page itself asks for it.
        ({}, 400),
    ],
)
def test_a_new_timetable_is_made_for_the_persons_own_students_only(run, asked, answer):
    member = client_of(person("cs-men", role("exam_committee", department("CS", "M"))))

    assert post(member, "exam_timetable_preview_courses", body=asked).status_code == answer


def test_the_vice_dean_reads_all_and_changes_nothing(run):
    dean = client_of(person("dean", role("vice_dean", college())))

    page = get(dean, "exam_read_run", run.pk)
    assert page.status_code == 200 and "Clashes" in text_of(page)
    assert get(dean, "exam_timetable_export", run.pk).status_code == 200
    assert get(dean, "exam_timetable_page").headers["Location"] == reverse("exam_read_page")
    editor = get(dean, "exam_timetable_page", run=run.pk)
    assert editor.headers["Location"] == reverse("exam_read_run", args=[run.pk])
    assert get(dean, "exam_timetable_detail", run.pk).json()["read_url"]
    assert post(dean, "exam_timetable_copy", run.pk).status_code == 403
    assert (
        post(dean, "exam_timetable_delete", run.pk, body={"confirm": "DELETE"}).status_code == 403
    )


def test_a_head_deletes_their_own_departments_timetable_and_no_other():
    own, shared = exam_run("CS", ["CS", "CS2"], ["M", "F"]), exam_run("Both", ["CS", "IS"], ["M"])
    head = client_of(person("head", role("head", department("CS"))))
    committee = client_of(person("committee", role("exam_committee", department("CS"))))
    sure = {"confirm": "DELETE"}

    assert post(committee, "exam_timetable_delete", own.pk, body=sure).status_code == 403
    assert post(head, "exam_timetable_delete", shared.pk, body=sure).status_code == 403
    assert post(head, "exam_timetable_delete", own.pk, body=sure).status_code == 200
    assert list(ExamTimetableRun.objects.values_list("label", flat=True)) == ["Both"]


def test_the_list_names_only_timetables_with_the_persons_students_and_what_they_may_do():
    whole, own = exam_run("College", [], []), exam_run("CS all", ["CS", "CS2"], ["M", "F"])
    exam_run("IS only", ["IS"], ["M"])
    exam_run("Says nothing", [], ["X"])
    head = person("head", role("head", department("CS")))

    rows = {row["id"]: row for row in get(client_of(head), "exam_timetable_list").json()["runs"]}

    assert set(rows) == {whole.pk, own.pk}
    assert rows[own.pk]["can_edit"] and rows[own.pk]["can_delete"]
    assert not rows[whole.pk]["can_edit"] and not rows[whole.pk]["can_delete"]
    assert rows[whole.pk]["read_url"] == reverse("exam_read_run", args=[whole.pk])
    said = text_of(get(client_of(head), "exam_read_page"))
    assert "College" in said and "IS only" not in said and "Says nothing" not in said


def _tabs(page) -> dict[str, str]:
    """The views one page offers of its timetable: each tab's id and address."""
    found = re.findall(r'<a id="(exam\w+Tab)"[^>]*? href="([^"]+)"', text_of(page))
    return {name: unescape(address) for name, address in found}


@pytest.mark.parametrize("reader", ["the vice dean", "a committee of one department"])
def test_the_lists_lead_a_reader_to_no_view_they_cannot_open(run, reader):
    """The builder sends who may not change a timetable to the page that only reads it, and
    that page has no conflict matrix and no setup."""
    held = {
        "the vice dean": role("vice_dean", college()),
        "a committee of one department": role("exam_committee", department("CS")),
    }
    client = client_of(person("reader", held[reader]))
    reading = reverse("exam_read_run", args=[run.pk])
    for view in ("", "&view=matrix", "&view=setup"):
        sent = client.get(f"{reverse('exam_timetable_page')}?run={run.pk}{view}")
        assert sent.headers["Location"] == reading

    tabs = _tabs(get(client, "exam_rosters_page", run=run.pk))

    assert list(tabs) == ["examTimetableTab", "examRosterTab"]
    assert client.get(tabs["examTimetableTab"]).headers["Location"] == reading


def test_the_lists_lead_who_may_change_the_timetable_to_all_its_views(run):
    committee = client_of(person("exams", role("exam_committee", college())))

    tabs = _tabs(get(committee, "exam_rosters_page", run=run.pk))

    assert list(tabs) == ["examTimetableTab", "examRosterTab", "examMatrixTab", "examSetupTab"]
    for address in tabs.values():
        assert committee.get(address).status_code == 200


# ── Work in the background ───────────────────────────────────────


def _job(user, area, **fields) -> ExamTimetableJob:
    return ExamTimetableJob.objects.create(
        kind="build", submitted_by=user, area=area, request_payload={}, **fields
    )


def test_a_finished_job_is_answered_to_those_who_cover_it():
    owner = person("owner", role("exam_committee", department("CS")))
    other = person("other", role("exam_committee", department("IS")))
    saved = exam_run("CS", ["CS"], ["M"])
    job = _job(
        owner,
        [["CS", "M"]],
        status="succeeded",
        response_status=200,
        response_json={"ok": True, "secret": "board"},
        result_run_id=saved.pk,
    )

    assert get(client_of(owner), "exam_timetable_job_result", job.pk).status_code == 200
    for name in ("exam_timetable_job", "exam_timetable_job_result"):
        refused = get(client_of(other), name, job.pk)
        assert refused.status_code == 403 and "secret" not in text_of(refused)
    assert post(client_of(other), "exam_timetable_job_cancel", job.pk).status_code == 403


def test_a_job_saves_nothing_once_its_person_lost_the_role(run, monkeypatch):
    member = person("cs", role("exam_committee", department("CS")))
    job = _job(member, [["CS", "M"], ["CS2", "F"]], status="queued")

    def build(payload, *args, **kwargs):
        """The role ends while the timetable is being built; then the build saves."""
        writer.set_roles(ACTOR, member.pk, ())
        with exam_jobs.transaction.atomic():
            made = exam_run("Too late", ["CS"], ["M"])
            exam_jobs._confirm_submitter(job.pk, frozenset(), made.pk)
        raise AssertionError("saved without the role")

    monkeypatch.setattr("core.exam_views.execute_exam_action", build)
    exam_jobs.run_job(job.pk, threaded=False)
    job.refresh_from_db()

    assert (job.status, job.error_code) == ("failed", "access_changed")
    assert not ExamTimetableRun.objects.filter(label="Too late").exists()


@pytest.mark.parametrize(("was", "saves"), [("CS2", True), ("IS", False)])
def test_a_job_does_not_replace_a_timetable_that_also_was_somebody_elses(was, saves):
    """What it saves is the person's own, but what it writes over was not."""
    member = person("cs", role("exam_committee", department("CS")))
    job, made = _job(member, None, status="running"), exam_run("Newer", ["CS"], ["M"])
    before = pairs_of(["CS", was], "M")
    if saves:
        exam_jobs._confirm_submitter(job.pk, before, made.pk)
    else:
        with pytest.raises(AccessRevoked):
            exam_jobs._confirm_submitter(job.pk, before, made.pk)


# ── What is written down ─────────────────────────────────────────


def test_a_course_that_one_of_the_persons_students_sits_is_theirs_to_read(run):
    """One man of CS also sits IS201."""
    member = client_of(person("cs", role("exam_committee", department("CS"))))

    assert "IS201" in text_of(get(member, "exam_read_run", run.pk))


def test_a_refusal_and_an_opened_list_are_both_in_the_history(run):
    cs = client_of(person("cs", role("exam_committee", department("CS"))))
    post(cs, "exam_roster_detail", run.pk, body={"scope": SCOPES[0]})
    get(cs, "exam_timetable_detail", run.pk)

    rows = list(AuditLog.objects.filter(actor_username="cs").values_list("status", "actor_role"))
    assert ("success", "exam_committee") in rows
    assert any(status != "success" for status, _role in rows)


def test_these_lists_name_the_students_of_the_fixture():
    """The groups above are what the fixture says they are."""
    assert set(ALL_IDS) == {*MALE_CS, *MALE_IS, *MALE_AI, *FEMALE_CS2, *FEMALE_IS, NO_COHORT}


def test_the_reading_page_names_the_two_courses_of_one_code():
    """PHYS103 is PHYSICS in the plan of IS and PHYSICS I in the plan of CS."""
    build_population()
    for program, name, label, arabic in (
        ("IS", "PHYSICS", "M5", "مقدمة في الفيزياء"),
        ("CS", "PHYSICS I", "M4", "فيزياء (1)"),
    ):
        ProgrammeRequirement.objects.filter(program=program, course_code="PHYS103").update(
            course_name=name
        )
        TermSection.objects.filter(course_key="PHYS103", section=label).update(course_name=arabic)
    run = build_saved_run()
    dean = client_of(person("dean-reads", role("vice_dean", college())))

    def names(language):
        dean.cookies["advisor_language"] = language
        days = get(dean, "exam_read_run", run.pk).context["days"]
        return {exam["code"]: exam["name"] for day in days for exam in day["exams"]}

    in_english, in_arabic = names("en"), names("ar")
    assert (in_english["PHYS103 (1)"], in_arabic["PHYS103 (1)"]) == ("PHYSICS", "مقدمة في الفيزياء")
    assert (in_english["PHYS103 (2)"], in_arabic["PHYS103 (2)"]) == ("PHYSICS I", "فيزياء (1)")
