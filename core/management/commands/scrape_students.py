"""Batch-scrape student study plans and timetables from the university portal.

Usage:
    python manage.py scrape_students --csv data/students_list.csv
    python manage.py scrape_students --database-students
    python manage.py scrape_students --csv data/students_list.csv --concurrency 4 --save-html
    python manage.py scrape_students --database-students --year 1448 --term 2

A run reads ONE term: the running one unless it is told to read the next. The portal shows
whichever timetable it has switched to, so a student whose page is of another term is refused and
nothing of theirs is stored. What a student is studying now, and their registered hours, are the
running term's: reading the next one leaves both as they are, and takes the marks and the new
registrations.
"""

from __future__ import annotations

import asyncio
import csv
import logging
import math
import os
import random
import re
import threading
from argparse import ArgumentParser
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from tqdm import tqdm  # type: ignore[import-untyped]

from core.services import real_sections
from core.services.advisor_names import is_numeric_advisor_id
from core.services.scrape_student_source import ScrapeStudentRow, load_database_students
from core.services.section_snapshot_guard import section_snapshot_operation_guard

try:
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    from core.services.portal_scraper import (
        close_browser,
        create_fresh_page_from_context,
        login_to_portal,
        navigate_to_student_study_plan,
        navigate_to_student_timetable,
        safe_page_content,
    )

    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

logger = logging.getLogger(__name__)
BASE_DIR = Path(settings.BASE_DIR)
MIN_PROGRAMME_PLAN_OVERLAP = 0.80
#: The portal answered "no timetable" while two terms are open: it does not say which of them.
EMPTY_NOT_USED = "empty_schedule_of_an_unknown_term"
# The end summary names at most this many unscraped students; the rest are in --debug-dir.
UNSUCCESSFUL_REPORT_LIMIT = 50


class StudentScrapeOutcome(TypedDict):
    student_id: str
    program: str
    ok: bool
    schedule_state: str
    academic_year: str
    term: str
    error: str
    refused: NotRequired[bool]
    advisor_changed: NotRequired[bool]
    advisor_unseeded: NotRequired[bool]


class PortalSessionRecoveryError(RuntimeError):
    """A shared portal session could not be restored for the batch."""


class StudentRefusedError(ValueError):
    """The portal answered, but its answer must not be stored for this request.

    It is deterministic (a study plan that belongs to another programme), so it
    is never retried; the end summary prints the reason.
    """


# ------------------------------------------------------------------
# Utilities
# ------------------------------------------------------------------


def _sid_to_str(student_id: object) -> str:
    try:
        if isinstance(student_id, float) and student_id.is_integer():
            return str(int(student_id))
    except Exception:
        logger.debug("student_id conversion failed for %r", student_id, exc_info=True)
    return str(student_id).strip()


def _elective_scope_for_program(
    outcomes: list[StudentScrapeOutcome],
    program: str,
) -> tuple[list[int], dict[int, tuple[str, str]]]:
    """Build post-processing scope only from attributed successful workers."""
    successful = [
        outcome for outcome in outcomes if outcome["ok"] and outcome["program"] == program
    ]
    student_ids = sorted({int(outcome["student_id"]) for outcome in successful})
    snapshots = {
        int(outcome["student_id"]): (outcome["academic_year"], outcome["term"])
        for outcome in successful
        if outcome["schedule_state"] == "complete_schedule"
        and outcome["academic_year"]
        and outcome["term"]
    }
    return student_ids, snapshots


def term_to_read(year: object, term: object) -> real_sections.Term:
    """The term of this run: the running one, or the next when it is named."""
    if bool(year) != bool(term):
        raise CommandError("--year and --term must be supplied together.")
    try:
        return real_sections.chosen(f"{year}/{term}" if year else "", real_sections.running())
    except ValueError as exc:
        raise CommandError(str(exc)) from exc


def _validate_study_plan(study_data: list[dict]) -> tuple[bool, str]:
    if not study_data:
        return False, "Study plan parsed empty"
    if len(study_data) < 25:
        return False, "Too few courses parsed"
    terms = [c.get("programme_term") for c in study_data if c.get("programme_term") is not None]
    if len(set(terms)) < 3:
        return False, "Too few distinct terms parsed"
    for course in study_data:
        if not course.get("dept") or not course.get("no") or not course.get("description"):
            return False, "Study plan contains an incomplete course row"
        credits = course.get("ue")
        if isinstance(credits, bool) or not isinstance(credits, int) or credits <= 0:
            return False, "Study plan contains invalid course credits"
        programme_term = course.get("programme_term")
        if (
            isinstance(programme_term, bool)
            or not isinstance(programme_term, int)
            or programme_term <= 0
        ):
            return False, "Study plan contains an invalid programme term"
    return True, "OK"


def _require_nonempty_text(data: dict[str, Any], key: str, label: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} could not be parsed")
    return value.strip()


def _require_nonnegative_int(data: dict[str, Any], key: str, label: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    return value


def _validate_student_profile(profile: dict[str, Any], *, expected_student_id: str) -> None:
    """Require every profile field used to overwrite the stored student row."""
    registration_no = _require_nonempty_text(
        profile,
        "registration_no",
        "Study-plan registration number",
    )
    if registration_no != str(expected_student_id).strip():
        raise ValueError(
            f"Study plan belongs to student {registration_no}, not requested student "
            f"{expected_student_id}"
        )
    _require_nonempty_text(profile, "name", "Student name")
    _require_nonempty_text(profile, "nationality", "Student nationality")
    _require_nonempty_text(profile, "status", "Student status")
    _require_nonnegative_int(
        profile,
        "total_registered_credits",
        "Total registered credits",
    )
    _require_nonnegative_int(
        profile,
        "total_earned_credits",
        "Total earned credits",
    )

    if "gpa" not in profile:
        raise ValueError("GPA field is missing from study-plan profile")
    gpa = profile["gpa"]
    if gpa is None:
        return
    if (
        isinstance(gpa, bool)
        or not isinstance(gpa, int | float)
        or not math.isfinite(float(gpa))
        or not 0 <= float(gpa) <= 5
    ):
        raise ValueError("GPA must be a number between 0 and 5")


def _validate_study_plan_for_program(study_data: list[dict], program: str) -> None:
    """Reject an otherwise valid plan that belongs to a different programme."""
    from core.models import ProgrammeRequirement
    from core.services.student_helpers import normalize_code

    normalized_program = str(program or "").strip().upper()
    expected_codes = {
        normalize_code(code)
        for code in ProgrammeRequirement.objects.filter(program=normalized_program).values_list(
            "course_code", flat=True
        )
    }
    # Some deployments scrape a programme before importing its requirement
    # catalogue. Keep the existing workflow available in that case; when a
    # catalogue exists, it is the authoritative programme identity check.
    if not expected_codes:
        return

    parsed_codes = {normalize_code(f"{course['dept']}{course['no']}") for course in study_data}
    matching = parsed_codes & expected_codes
    overlap = len(matching) / len(expected_codes)
    if overlap < MIN_PROGRAMME_PLAN_OVERLAP:
        raise StudentRefusedError(
            f"Study plan does not match CSV programme {normalized_program}: "
            f"only {len(matching)}/{len(expected_codes)} configured requirements matched"
        )


def _parse_and_validate_student_response(
    student_id: str,
    study_html: str,
    timetable_html: str,
    program: str,
    of: real_sections.Term,
) -> dict[str, Any]:
    """Parse every required portal component before the first ORM operation."""
    from core.services.student_helpers import normalize_code
    from core.services.student_parser import (
        parse_student_profile,
        parse_study_plan,
        parse_timetable_info,
    )
    from core.services.student_timetable_ingest import validate_timetable_response

    study_data = parse_study_plan(study_html)
    ok, message = _validate_study_plan(study_data)
    if not ok:
        raise ValueError(message)
    _validate_study_plan_for_program(study_data, program)

    profile = parse_student_profile(study_html)
    _validate_student_profile(profile, expected_student_id=student_id)

    timetable_info = parse_timetable_info(timetable_html)
    validated_timetable = validate_timetable_response(
        timetable_html,
        expected_student_id=student_id,
        expected_registered_credits=timetable_info.get("current_registered_credits"),
        # The study-plan identity was verified immediately above. Chrome and
        # captured production HTML confirm that the timetable service returns
        # its misleading "student number is wrong" page for a real student who
        # has no current summer timetable.
        allow_confirmed_empty=True,
    )
    shown = (validated_timetable["academic_year"], validated_timetable["term"])
    if any(shown) and shown != of:
        raise StudentRefusedError(
            f"The portal shows the timetable of {'/'.join(shown)}, and this run reads {of}"
        )
    current_registered_credits = validated_timetable["current_registered_credits"]
    timetable_info = {
        **timetable_info,
        "current_registered_credits": current_registered_credits,
    }
    hours_of_the_week = {
        normalize_code(f"{row['course_code']}{row['course_number']}"): int(row["credits"])
        for bucket in ("rows", "unscheduled")
        for row in validated_timetable[bucket]
    }
    structured_course_codes = set(hours_of_the_week)
    if (
        not structured_course_codes
        and validated_timetable["schedule_state"] != "confirmed_empty_current_schedule"
    ):
        raise ValueError("Timetable course list parsed empty")

    return {
        "study_data": study_data,
        "profile": profile,
        "timetable_info": timetable_info,
        "current_course_codes": structured_course_codes,
        "hours_of_the_week": hours_of_the_week,
        "validated_timetable": validated_timetable,
    }


# ------------------------------------------------------------------
# Sync student processing (Django ORM — runs in a thread)
# ------------------------------------------------------------------

_db_lock = threading.Lock()


def _the_next_term_is_here() -> bool:
    """Whether it is planned beside the running one, or has its sections on file already."""
    _now, following = real_sections.open_terms()
    return following == real_sections.planned() or following in real_sections.terms_on_file()


def _studied_until_its_result(
    sid: int,
    program: str,
    study_data: list[dict[str, Any]],
    week: Mapping[str, int] | None = None,
) -> tuple[set[str], dict[str, Any]]:
    """What the student still studies of the running term, and the hours of it.

    ``week`` has the courses of the running term with their hours, where the page shows that
    term. Without it the timetable is of another term, and what is on file is asked. The hours are
    then left out as long as no result has come: they are what they were.

    A course being taken shows no letter, and one being taken again shows the mark of the time
    before. So a letter, or another mark, is a result of this term. An elective's is posted under
    the plan's own row for it, so it ends the course outside the plan that is counted for that
    row. What has ended stays ended, though the portal may keep it in the week.
    """
    from core.models import Student, StudentCourse
    from core.services.course_classifier import UNSAT_LETTER_GRADES, parse_course_result
    from core.services.elective_row_filling import courses_of_rows, is_elective_row
    from core.services.student_graduation import _programme_plan_rows, taken_now
    from core.services.student_helpers import normalize_code

    stored = {
        normalize_code(code): (status, grade, mark)
        for code, status, grade, mark in StudentCourse.objects.filter(student_id=sid).values_list(
            "course__course_code", "status", "grade", "mark"
        )
    }
    studied = (
        {code for code, (status, _grade, _mark) in stored.items() if status == "studying"}
        if week is None
        else set(week)
    )
    came: set[str] = set()
    unsat: set[str] = set()
    for course in study_data:
        code = normalize_code(f"{course['dept']} {course['no']}")
        result = parse_course_result(course)
        # With nothing on file to compare it with, a mark alone may be the one of the time before.
        status, letter, mark = stored.get(code, ("", "", result["mark"]))
        new = result["mark"] != mark or (
            result["grade"] and (result["grade"] != letter or code in studied)
        )
        if result["outcome"] and status != "passed" and new:
            (unsat if result["grade"] in UNSAT_LETTER_GRADES else came).add(code)
    if week is None and (not studied or not came | unsat):
        return studied, {}

    plan_rows = _programme_plan_rows(program, None)
    now = taken_now(
        sid,
        program=program,
        plan_rows=plan_rows,
        passed={code for code, (status, *_result) in stored.items() if status == "passed"},
    )
    electives = {
        code for code in came & plan_rows.keys() if is_elective_row(plan_rows[code]["type"])
    }
    over = {
        code.partition("::")[0]
        for code in came | unsat | courses_of_rows(now.filling, electives, plan_rows)
    }
    if week is not None:
        left = studied - over - now.ended
        return left, {"current_registered_credits": sum(week[code] for code in left)}
    hours = sum(one["credits"] for one in now.courses if one["code"].partition("::")[0] in over)
    registered = (
        Student.objects.filter(student_id=sid)
        .values_list("current_registered_credits", flat=True)
        .first()
        or 0
    )
    left = {code for code in studied if code.partition("::")[0] not in over}
    return left, {"current_registered_credits": max(0, registered - hours) if left else 0}


def _process_student(
    student_id: str,
    study_html: str,
    timetable_html: str,
    program: str,
    section: str,
    *,
    of: real_sections.Term,
) -> dict:
    """Parse scraped HTML of the term ``of`` and persist via Django ORM.  Pure sync."""
    from django.db import transaction
    from django.utils import timezone

    from core.models import Course, Student, StudentCourse
    from core.services.advisors import stored_advisor_for_portal_name
    from core.services.course_classifier import classify_courses, parse_course_result
    from core.services.student_helpers import normalize_code
    from core.services.student_sections import clear_student_section_snapshot
    from core.services.student_timetable_ingest import ingest_student_timetable_html

    # ── Parse ──────────────────────────────────────────────────
    parsed = _parse_and_validate_student_response(
        student_id,
        study_html,
        timetable_html,
        program,
        of,
    )
    study_data = parsed["study_data"]
    profile = parsed["profile"]
    tt_info = parsed["timetable_info"]
    current_course_codes = parsed["current_course_codes"]
    validated_timetable = parsed["validated_timetable"]

    # ── Prepare data before acquiring lock ───────────────────
    sid = int(student_id)
    study_plan_codes = {normalize_code(f"{c['dept']} {c['no']}") for c in study_data}
    running = real_sections.running()
    empty = validated_timetable["schedule_state"] == "confirmed_empty_current_schedule"
    # This page is asked of the running term, and the next one is here beside it.
    beside = of == running and _the_next_term_is_here()
    # An empty answer names no term. It may then be the next one's, where the student has not
    # registered yet: the running one keeps all it has.
    not_used = empty and beside

    # ── Serialize all DB writes (SQLite single-writer) ─────
    with _db_lock, transaction.atomic():
        if of != running or not_used:
            # Being studied, and registered for now, is said of the running term, and this page is
            # not about it. Its results are: a course whose result has come is studied no longer.
            current_course_codes, tt_info = _studied_until_its_result(sid, program, study_data)
        elif beside:
            current_course_codes, tt_info = _studied_until_its_result(
                sid, program, study_data, parsed["hours_of_the_week"]
            )
        classification = classify_courses(study_data, current_course_codes)
        defaults = {
            "registration_no": student_id,
            "name": profile.get("name", "Unknown"),
            "nationality": profile.get("nationality", "Unknown"),
            "status": profile.get("status", "Active"),
            "gpa": float(profile["gpa"]) if isinstance(profile["gpa"], int | float) else None,
            "total_registered_credits": profile.get("total_registered_credits")
            if isinstance(profile.get("total_registered_credits"), int)
            else 0,
            "total_earned_credits": profile.get("total_earned_credits")
            if isinstance(profile.get("total_earned_credits"), int)
            else 0,
            "program": program,
            "section": section,
            "portal_read_at": timezone.now(),
        }

        # Always the portal's current advisor (owner 2026-12-03), so a
        # reassignment at the university arrives without wiping advisors. A
        # known name is stored as its advisor's id (seed_advisors numbers them);
        # a page without the advisor row leaves the stored value alone.
        previous_advisor = (
            Student.objects.filter(student_id=sid).values_list("advisor_id", flat=True).first()
            or ""
        )
        if "advisor_name" in parsed["timetable_info"]:
            defaults["advisor_id"] = stored_advisor_for_portal_name(
                parsed["timetable_info"]["advisor_name"],
                previous_advisor,
            )
        hours = tt_info.get("current_registered_credits")
        if tt_info:
            defaults["current_registered_credits"] = hours if isinstance(hours, int) else 0
        stored_advisor = str(defaults.get("advisor_id", previous_advisor))
        advisor_changed = stored_advisor != previous_advisor
        advisor_unseeded = bool(stored_advisor) and not is_numeric_advisor_id(stored_advisor)

        Student.objects.update_or_create(
            student_id=sid,
            defaults=defaults,
        )

        if empty:
            deleted = (
                0
                if not_used
                else clear_student_section_snapshot(sid, academic_year=of.year, term=of.term)[
                    "deleted"
                ]
            )
            bridge_res = {
                "ok": True,
                "schedule_state": EMPTY_NOT_USED
                if not_used
                else "confirmed_empty_current_schedule",
                "academic_year": of.year,
                "term": of.term,
                "parsed_rows": 0,
                "mapped_sections": 0,
                "missing_links": 0,
                "external_courses_created": 0,
                "external_courses": [],
                "deleted_student_section_links": deleted,
            }
        else:
            bridge_res = ingest_student_timetable_html(
                student_id=student_id,
                timetable_html=timetable_html,
                study_plan_codes=study_plan_codes,
                validated_response=validated_timetable,
            )
        existing_result_by_code = {
            normalize_code(code): {
                "status": status,
                "letter": grade,
                "marks": mark,
            }
            for code, status, grade, mark in StudentCourse.objects.filter(
                student_id=sid,
                course__course_code__in=study_plan_codes,
            ).values_list("course__course_code", "status", "grade", "mark")
        }

        for course in study_data:
            code = normalize_code(f"{course['dept']} {course['no']}")
            credit_hours = int(course.get("ue", 0)) if str(course.get("ue", "")).isdigit() else 0

            course_obj, _ = Course.objects.get_or_create(
                course_code=code,
                defaults={
                    "department": course["dept"],
                    "description": course["description"],
                    "credit_hours": credit_hours,
                },
            )

            status = (
                "passed"
                if code in classification["passed"]
                else "studying"
                if code in classification["studying"]
                else "failed"
                if code in classification["failed"]
                else "not_taken"
            )

            course_result = parse_course_result(course)
            is_new = course_result["has_snapshot"]
            previous = existing_result_by_code.get(code)
            if previous and previous["status"] == "passed" and not course_result["outcome"]:
                # Passed before, and now repeated ("incomplete", or withdrawn from again):
                # without a new result nothing is taken back.
                is_new = False
            if previous and not is_new:
                previous_outcome = (
                    previous["status"] if previous["status"] in {"passed", "failed"} else None
                )
                if previous_outcome is None:
                    # During a retake the row status is ``studying`` while its
                    # last settled F/DN/NF result remains stored. If the next
                    # portal response is blank and the course is no longer in
                    # the timetable, recover that outcome from the preserved
                    # atomic result pair instead of demoting it to not_taken.
                    try:
                        previous_outcome = parse_course_result(previous)["outcome"]
                    except ValueError:
                        # Legacy databases may contain free-text values from
                        # before result validation. They are not evidence of a
                        # settled outcome and must not block an otherwise valid
                        # scrape.
                        previous_outcome = None

                if previous_outcome == "passed":
                    status = "passed"
                elif code in current_course_codes:
                    status = "studying"
                elif previous_outcome == "failed":
                    status = "failed"
            course_defaults: dict[str, object] = {
                "programme_term": course.get("programme_term"),
                "status": status,
            }
            if is_new:
                course_defaults["grade"] = course_result["grade"]
                course_defaults["mark"] = course_result["mark"]

            StudentCourse.objects.update_or_create(
                student_id=sid,
                course=course_obj,
                defaults=course_defaults,
            )

        # Reconcile every residual studying row that was not represented by the
        # verified current timetable. This includes external courses, legacy
        # rows misclassified as regular courses, and courses left behind after
        # a programme change. Preserve a settled result when one exists.
        stale_studying_rows = StudentCourse.objects.filter(
            student_id=sid,
            status="studying",
        ).exclude(course__course_code__in=current_course_codes)
        for stale in stale_studying_rows.select_related("course"):
            try:
                stale_outcome = parse_course_result({"letter": stale.grade, "marks": stale.mark})[
                    "outcome"
                ]
            except ValueError:
                stale_outcome = None
            stale.status = stale_outcome or "not_taken"
            stale.save(update_fields=["status"])

    return {
        **bridge_res,
        "advisor_changed": advisor_changed,
        "advisor_unseeded": advisor_unseeded,
    }


# ------------------------------------------------------------------
# Command
# ------------------------------------------------------------------


async def _redactable_page_content(page: Any) -> str:
    """Page HTML, unless the page is an identity provider — then just its host.

    A debug dump is written whenever a student fails, and the page it dumps is
    whatever the worker was parked on. If the session dropped mid-scrape that can
    be a Microsoft or ADFS page, and those carry live secrets in the markup: the
    Entra `$Config` blob holds the flow token, canary and OAuth request context,
    and the ADFS->Entra interstitial holds a signed SAML assertion in a hidden
    `wresult` field. Any of them landing in `data/debug_failures/` is a credential
    on disk, in a directory nobody treats as sensitive.

    So the host decides. Only the portal's own pages are ever written out; anything
    else is reduced to its scheme and host, which is all a debugger needs to know
    ("we ended up at Microsoft") and carries nothing.
    """
    from urllib.parse import urlsplit

    from core.services.portal_scraper import _is_portal_url

    url = str(getattr(page, "url", "") or "")
    if url and not _is_portal_url(url):
        try:
            parsed = urlsplit(url)
            where = f"{parsed.scheme}://{parsed.hostname or '<none>'}"
        except ValueError:
            where = "<unparseable>"
        return "\n".join(
            (
                "<REDACTED_NON_PORTAL_PAGE>",
                f"host: {where}",
                "The scrape ended on a page outside the portal, so its markup was not",
                "saved: identity-provider pages carry flow tokens, OAuth context and",
                "SAML assertions in the HTML.",
                "",
            )
        )
    return await safe_page_content(page)


class Command(BaseCommand):
    help = "Scrape student study plans and timetables from the university portal"
    _shared: dict[str, Any]

    def add_arguments(self, parser: ArgumentParser) -> None:
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument("--csv", help="Path to students_list.csv")
        source.add_argument(
            "--database-students",
            action="store_true",
            help="Scrape the reviewed current-student roster stored in the database",
        )
        parser.add_argument("--expected-database-student-count", type=int)
        parser.add_argument("--expected-database-roster-sha256", default="")
        parser.add_argument("--concurrency", type=int, choices=range(1, 9), default=4)
        parser.add_argument("--save-html", action="store_true")
        parser.add_argument("--max-retries", type=int, default=2)
        parser.add_argument("--debug-dir", default="data/debug_failures")
        parser.add_argument(
            "--year",
            default="",
            metavar="YYYY",
            help="Academic year to read; with --term. Default: the running term.",
        )
        parser.add_argument(
            "--term",
            default="",
            choices=("1", "2", "3"),
            help="Term to read: the running one or the next; with --year.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        concurrency = options.get("concurrency", 4)
        if isinstance(concurrency, bool) or not isinstance(concurrency, int):
            raise CommandError("--concurrency must be an integer between 1 and 8.")
        if concurrency < 1 or concurrency > 8:
            raise CommandError("--concurrency must be between 1 and 8.")
        options["concurrency"] = concurrency
        expected_count = options.get("expected_database_student_count")
        expected_sha256 = str(options.get("expected_database_roster_sha256") or "").strip()
        if not options.get("database_students") and (expected_count is not None or expected_sha256):
            raise CommandError("Database roster expectations require --database-students.")
        if expected_count is not None and expected_count < 1:
            raise CommandError("--expected-database-student-count must be positive.")
        if expected_sha256 and re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None:
            raise CommandError(
                "--expected-database-roster-sha256 must be a lowercase SHA-256 digest."
            )
        options["of"] = term_to_read(options.get("year"), options.get("term"))
        if not HAS_PLAYWRIGHT:
            raise CommandError(
                "playwright is not installed. Install requirements-dev.txt for scraping: "
                "pip install -r requirements-dev.txt"
            )

        # A scraper launched by ``start_batch_scrape`` begins while the launcher
        # still owns the non-blocking transition lock. Waiting here lets the
        # launcher publish the child PID before this process takes ownership for
        # the complete scrape. Direct command invocations use the same guard.
        with section_snapshot_operation_guard(blocking=True) as acquired:
            if not acquired:
                # Blocking acquisition should only fail on an unexpected OS/file
                # lock error. Refuse to write a partial section snapshot.
                raise CommandError(
                    "Could not acquire the section snapshot operation guard; scrape aborted."
                )
            asyncio.run(self._run(options))

    # ──────────────────────────────────────────────────────────
    # Async orchestrator
    # ──────────────────────────────────────────────────────────

    async def _run(self, options: dict[str, Any]) -> None:
        concurrency = options["concurrency"]
        max_retries = options["max_retries"]
        save_html = options["save_html"]
        debug_dir = options["debug_dir"]
        of: real_sections.Term = options["of"]
        running = await sync_to_async(real_sections.running, thread_sensitive=True)()

        if options.get("database_students"):
            students = await sync_to_async(load_database_students, thread_sensitive=True)(
                expected_count=options.get("expected_database_student_count"),
                expected_roster_sha256=str(options.get("expected_database_roster_sha256") or ""),
            )
            source_label = "the reviewed current-student database roster"
        else:
            csv_path = str(options.get("csv") or "").strip()
            if not csv_path:
                raise CommandError(
                    "Choose exactly one student source: --csv or --database-students."
                )
            students = self._read_csv(csv_path)
            source_label = csv_path
        student_word = "student" if len(students) == 1 else "students"
        self.stdout.write(f"Loaded {len(students)} {student_word} from {source_label}")

        os.makedirs(debug_dir, exist_ok=True)
        if save_html:
            os.makedirs("data/raw_html", exist_ok=True)

        # Login
        playwright_obj, browser, page = await login_to_portal()
        self._shared = {
            "playwright": playwright_obj,
            "browser": browser,
            "context": page.context,
            "page": page,
            "session_generation": 0,
        }

        sem = asyncio.Semaphore(concurrency)
        plan_sem = asyncio.Semaphore(3)
        relogin_lock = asyncio.Lock()
        failed_ids: list[str] = []
        outcomes: list[StudentScrapeOutcome] = []
        infrastructure_errors: list[str] = []

        self.stdout.write(
            f"Starting scrape for {len(students)} students, term {of} (concurrency={concurrency})"
        )

        # Dispatch workers
        tasks = [
            asyncio.create_task(
                self._scrape_one(
                    s,
                    sem,
                    plan_sem,
                    relogin_lock,
                    max_retries,
                    save_html,
                    debug_dir,
                    of=of,
                )
            )
            for s in students
        ]

        for fut in tqdm(asyncio.as_completed(tasks), total=len(tasks), desc="Scraping students"):
            try:
                outcome = await fut
                outcomes.append(outcome)
                if not outcome["ok"]:
                    failed_ids.append(outcome["student_id"])
            except Exception as exc:
                logger.error("Task failed: %s", exc)
                infrastructure_errors.append(str(exc))
                # A worker exception that escapes attribution is a shared
                # infrastructure failure. Continuing could write a mixture of
                # pre- and post-recovery snapshots, so stop the batch once.
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                break

        # This file represents the latest run, not cumulative history. Always
        # rewrite it so a successful retry cannot leave stale failure IDs. It is
        # in the --csv input format, so one command retries every student in it.
        fail_path = BASE_DIR / "data" / "failed_scrapes.csv"
        fail_path.parent.mkdir(exist_ok=True)
        rows_by_id = {_sid_to_str(row["student_id"]): row for row in students}
        scraped_ids = {outcome["student_id"] for outcome in outcomes if outcome["ok"]}
        # Every student without a successful outcome, including those a stopped
        # batch never finished, so the retry file is complete.
        unscraped_ids = [sid for sid in rows_by_id if sid not in scraped_ids]
        with fail_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["student_id", "program", "section"])
            for sid in unscraped_ids:
                row = rows_by_id[sid]
                w.writerow([sid, row.get("program", ""), row.get("section", "")])
        unsuccessful = [outcome for outcome in outcomes if not outcome["ok"]]
        not_attempted = len(unscraped_ids) - len(
            {outcome["student_id"] for outcome in unsuccessful}
        )

        await close_browser(playwright_obj, browser)

        # An unassociated task failure means the batch cannot prove which CSV
        # student completed. Never run post-processing against possibly stale
        # rows or report a false success count in that state.
        if infrastructure_errors:
            self._report_unsuccessful(unsuccessful, fail_path, debug_dir, not_attempted)
            raise CommandError(
                "Student scrape infrastructure failed; elective resolution was skipped. "
                f"First error: {infrastructure_errors[0]}"
            )

        # Post-scrape: resolve elective placeholders by cross-referencing
        # timetable courses against unfulfilled plan placeholders.
        # This updates StudentCourse status from "not_taken" to "studying"
        # for placeholder courses (IS1, FE2, GSE1, etc.) when the student's
        # timetable shows they're studying a course that fulfills it.
        from core.services.elective_resolver import resolve_elective_placeholders

        successful_outcomes = [outcome for outcome in outcomes if outcome["ok"]]
        # What is studied now is the running term's, and only its own timetable can tell it.
        resolvable = [
            outcome
            for outcome in successful_outcomes
            if of == running and outcome["schedule_state"] != EMPTY_NOT_USED
        ]
        programs_in_batch = {outcome["program"] for outcome in resolvable if outcome["program"]}
        if resolvable:
            self.stdout.write("Resolving elective placeholders...")
        total_resolved = 0
        total_updates = 0
        for prog in sorted(programs_in_batch):
            if not prog:
                continue
            successful_student_ids, verified_snapshots = _elective_scope_for_program(
                resolvable,
                prog,
            )
            if not successful_student_ids:
                continue
            # Sync ORM work — run in a thread, same as _process_student.
            # Calling it directly on the event-loop thread raises
            # SynchronousOnlyOperation.
            result = await asyncio.to_thread(
                resolve_elective_placeholders,
                prog,
                student_ids=successful_student_ids,
                student_snapshots=verified_snapshots,
            )
            total_resolved += result["resolved_count"]
            total_updates += result["total_updates"]
            if result["resolved_count"] > 0:
                self.stdout.write(
                    f"  {prog}: {result['resolved_count']}/{result['total_students']} "
                    f"students, {result['total_updates']} placeholders resolved"
                )
        self.stdout.write(
            self.style.SUCCESS(
                f"Elective resolver: {total_resolved} students, {total_updates} updates"
            )
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. {len(successful_outcomes)} succeeded, {len(failed_ids)} not scraped."
            )
        )
        left = sum(outcome["schedule_state"] == EMPTY_NOT_USED for outcome in successful_outcomes)
        if left:
            self.stdout.write(
                self.style.WARNING(
                    f"{left} student(s) have no timetable in the portal's answer. It does not say "
                    f"of which term, so what is recorded for them in {of} was left as it is."
                )
            )
        advisor_changed = sum(
            1 for outcome in successful_outcomes if outcome.get("advisor_changed")
        )
        advisor_unseeded = sum(
            1 for outcome in successful_outcomes if outcome.get("advisor_unseeded")
        )
        self.stdout.write(
            f"Advisors: {advisor_changed} student(s) got a new or changed advisor from the portal."
        )
        if advisor_unseeded:
            self.stdout.write(
                self.style.WARNING(
                    f"{advisor_unseeded} student(s) name an advisor this database has no "
                    "record of yet: review `python manage.py seed_advisors --dry-run`, "
                    "then run seed_advisors."
                )
            )
        self._report_unsuccessful(unsuccessful, fail_path, debug_dir, not_attempted)
        if unscraped_ids:
            refused = sum(1 for outcome in unsuccessful if outcome.get("refused"))
            raise CommandError(
                f"Student scrape left {len(unscraped_ids)} student(s) unscraped "
                f"({refused} refused, {len(unscraped_ids) - refused} failed); see {fail_path}."
            )

    def _report_unsuccessful(
        self,
        unsuccessful: list[StudentScrapeOutcome],
        fail_path: Path,
        debug_dir: str,
        not_attempted: int = 0,
    ) -> None:
        """End summary: every student this run did not store, with its reason."""
        if not unsuccessful and not not_attempted:
            return
        refused = sum(1 for outcome in unsuccessful if outcome.get("refused"))
        stopped = f", {not_attempted} not attempted (the batch stopped)" if not_attempted else ""
        self.stdout.write(
            self.style.WARNING(
                f"Not scraped: {len(unsuccessful) + not_attempted} student(s): {refused} refused, "
                f"{len(unsuccessful) - refused} failed{stopped}. Retry them with "
                f"`python manage.py scrape_students --csv {fail_path}` "
                "(correct a refused student's programme first)."
            )
        )
        ordered = sorted(unsuccessful, key=lambda outcome: outcome["student_id"])
        for outcome in ordered[:UNSUCCESSFUL_REPORT_LIMIT]:
            kind = "refused" if outcome.get("refused") else "failed"
            reason = " ".join(str(outcome.get("error") or "no reason recorded").split())
            self.stdout.write(f"  {outcome['student_id']} {kind}: {reason[:300]}")
        hidden = len(ordered) - UNSUCCESSFUL_REPORT_LIMIT
        if hidden > 0:
            self.stdout.write(f"  ... and {hidden} more; every reason is in {debug_dir}")

    # ──────────────────────────────────────────────────────────
    # Per-student async worker
    # ──────────────────────────────────────────────────────────

    async def _scrape_one(
        self,
        student: ScrapeStudentRow,
        sem: asyncio.Semaphore,
        plan_sem: asyncio.Semaphore,
        relogin_lock: asyncio.Lock,
        max_retries: int,
        save_html: bool,
        debug_dir: str,
        *,
        of: real_sections.Term,
    ) -> StudentScrapeOutcome:
        """Return an attributed success/failure outcome for one student."""
        async with sem:
            student_id = _sid_to_str(student["student_id"])
            program = student.get("program", "")
            section = student.get("section", "")
            worker_page = None
            study_html = ""
            timetable_html = ""
            session_generation = int(self._shared.get("session_generation", 0))

            try:
                worker_page = await create_fresh_page_from_context(
                    self._shared["context"],  # type: ignore[arg-type]
                    referer_url=self._worker_referer_url(),
                )
                for attempt in range(1, max_retries + 1):
                    try:
                        async with plan_sem:
                            study_html = await navigate_to_student_study_plan(
                                worker_page,
                                student_id,
                                verbose=False,
                            )

                        timetable_html = await navigate_to_student_timetable(
                            worker_page,
                            student_id,
                            verbose=False,
                        )

                        # Process in thread — pure sync Django ORM
                        bridge_res = await asyncio.to_thread(
                            _process_student,
                            student_id,
                            study_html,
                            timetable_html,
                            program,
                            section,
                            of=of,
                        )
                        logger.info("[TT-LINK] %s: %s", student_id, bridge_res)

                        if save_html:
                            html_dir = BASE_DIR / "data" / "raw_html"
                            (html_dir / f"{student_id}_study.html").write_text(
                                study_html,
                                encoding="utf-8",
                            )
                            (html_dir / f"{student_id}_timetable.html").write_text(
                                timetable_html,
                                encoding="utf-8",
                            )

                        return {
                            "student_id": student_id,
                            "program": str(program or ""),
                            "ok": True,
                            "schedule_state": str(bridge_res.get("schedule_state") or ""),
                            "academic_year": str(bridge_res.get("academic_year") or ""),
                            "term": str(bridge_res.get("term") or ""),
                            "error": "",
                            "refused": False,
                            "advisor_changed": bool(bridge_res.get("advisor_changed")),
                            "advisor_unseeded": bool(bridge_res.get("advisor_unseeded")),
                        }

                    except RuntimeError as exc:
                        if "SESSION_LOGGED_OUT_HTML" in str(exc):
                            # Guarded like the timeout branch below. Without this,
                            # the LAST attempt drove a complete Microsoft + ADFS
                            # sign-in — up to PORTAL_SSO_TIMEOUT_MS, holding the
                            # concurrency semaphore — and then `continue` fell
                            # straight out of the exhausted loop and threw the
                            # session away. A whole handshake, and a sign-in
                            # attempt against the staff account, spent on nothing.
                            if attempt == max_retries:
                                raise
                            session_generation = await self._force_relogin(
                                relogin_lock,
                                observed_generation=session_generation,
                            )
                            if worker_page is not None:
                                try:
                                    await worker_page.close()
                                except Exception:
                                    logger.debug(
                                        "Expired worker page close failed",
                                        exc_info=True,
                                    )
                            worker_page = await create_fresh_page_from_context(
                                self._shared["context"],  # type: ignore[arg-type]
                                referer_url=self._worker_referer_url(),
                            )
                            continue
                        raise

                    except StudentRefusedError:
                        # Asking the portal again returns the same plan.
                        raise

                    except (PlaywrightTimeoutError, ValueError):
                        if attempt == max_retries:
                            raise
                        backoff = min(30, 1.5**attempt) + random.uniform(0, 1.0)
                        await asyncio.sleep(backoff)
                        if worker_page is not None:
                            try:
                                await worker_page.close()
                            except Exception:
                                logger.debug(
                                    "Retry worker page close failed",
                                    exc_info=True,
                                )
                        worker_page = await create_fresh_page_from_context(
                            self._shared["context"],  # type: ignore[arg-type]
                            referer_url=self._worker_referer_url(),
                        )

            except PortalSessionRecoveryError:
                # Session recovery is shared by every worker. Let the
                # orchestrator stop the batch instead of recording the same
                # infrastructure outage against every student.
                raise
            except Exception as exc:
                logger.error("Student %s failed: %s", student_id, exc)
                await self._save_debug(
                    student_id,
                    worker_page,
                    exc,
                    debug_dir,
                    study_html=study_html,
                    timetable_html=timetable_html,
                )
                return {
                    "student_id": student_id,
                    "program": str(program or ""),
                    "ok": False,
                    "schedule_state": "",
                    "academic_year": "",
                    "term": "",
                    "error": str(exc),
                    "refused": isinstance(exc, StudentRefusedError),
                }

            finally:
                if worker_page is not None:
                    try:
                        await worker_page.close()
                    except Exception:
                        logger.debug("Worker page close failed", exc_info=True)

        return {
            "student_id": _sid_to_str(student["student_id"]),
            "program": str(student.get("program", "") or ""),
            "ok": False,
            "schedule_state": "",
            "academic_year": "",
            "term": "",
            "error": "all retries exhausted",
        }

    # ──────────────────────────────────────────────────────────
    # Helpers
    # ──────────────────────────────────────────────────────────

    def _worker_referer_url(self) -> str:
        anchor = self._shared.get("page")
        anchor_url = str(getattr(anchor, "url", "") or "").strip()
        if anchor_url and anchor_url != "about:blank":
            return anchor_url
        return str(settings.PORTAL_LOGIN_URL)

    def _read_csv(self, csv_path: str) -> list[ScrapeStudentRow]:
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            raw_rows = list(reader)
        expected = {"student_id", "program", "section"}
        fieldnames = reader.fieldnames or []
        if len(fieldnames) != len(set(fieldnames)):
            raise RuntimeError("CSV contains duplicate column names")
        actual = set(fieldnames)
        missing = expected - actual
        if missing:
            raise RuntimeError(f"CSV missing columns: {missing}")
        unexpected = actual - expected
        if unexpected:
            raise RuntimeError(f"CSV contains unexpected columns: {unexpected}")

        rows: list[ScrapeStudentRow] = []
        seen_students: dict[str, tuple[str, str, int]] = {}
        for line_number, raw in enumerate(raw_rows, start=2):
            if None in raw:
                raise RuntimeError(f"CSV line {line_number} has too many columns")
            student_id = _sid_to_str(raw.get("student_id", ""))
            program = str(raw.get("program") or "").strip().upper()
            section = str(raw.get("section") or "").strip().upper()
            if not student_id and not program and not section:
                # Oracle/Excel exports can contain explicit `,,` spacer rows.
                # They are not students and must never become portal requests.
                continue
            if not re.fullmatch(r"[0-9]+", student_id):
                raise RuntimeError(
                    f"CSV line {line_number} has an invalid student_id: {student_id!r}"
                )
            if not program or not section:
                raise RuntimeError(f"CSV line {line_number} must include program and section")

            previous = seen_students.get(student_id)
            if previous is not None:
                previous_program, previous_section, previous_line = previous
                if (program, section) != (previous_program, previous_section):
                    raise RuntimeError(
                        f"CSV line {line_number} conflicts with line {previous_line} "
                        f"for student {student_id}"
                    )
                continue
            seen_students[student_id] = (program, section, line_number)
            rows.append(
                {
                    "student_id": student_id,
                    "program": program,
                    "section": section,
                }
            )

        if not rows:
            raise RuntimeError("CSV contains no valid student rows")
        return rows

    async def _force_relogin(
        self,
        lock: asyncio.Lock,
        *,
        observed_generation: int,
    ) -> int:
        async with lock:
            current_generation = int(self._shared.get("session_generation", 0))
            if current_generation != observed_generation:
                return current_generation

            failed_generation = self._shared.get("session_recovery_failed_generation")
            if failed_generation == current_generation:
                failure = str(
                    self._shared.get("session_recovery_error")
                    or "Portal session recovery previously failed"
                )
                raise PortalSessionRecoveryError(failure)

            logger.warning("Session expired — performing re-login")
            previous_anchor = self._shared.get("page")
            page = None
            from core.services.portal_scraper import authenticate_portal_page
            from core.services.portal_session import (
                PortalSessionError,
                page_shows_live_session,
            )

            unattended = bool(getattr(settings, "PORTAL_UNATTENDED_LOGIN", False))

            try:
                page = await self._shared["context"].new_page()  # type: ignore[attr-defined]
                if unattended:
                    await authenticate_portal_page(page)
                else:
                    # A person minted this session, so the scraper cannot mint
                    # another. One re-check, because "session expired" can also be
                    # a transient portal hiccup and the cookies may still be good —
                    # and if they are not, stop the run with the one instruction
                    # that fixes it rather than failing student by student.
                    # Checked on the anchor page we just opened rather than on a
                    # scratch one: the anchor has to end up on the portal anyway.
                    if not await page_shows_live_session(page):
                        raise PortalSessionError(
                            "The saved portal session stopped being accepted part-way "
                            "through the scrape."
                        )
            except Exception as exc:
                failure = str(exc) or exc.__class__.__name__
                self._shared["session_recovery_failed_generation"] = current_generation
                self._shared["session_recovery_error"] = failure
                if page is not None:
                    try:
                        await page.close()
                    except Exception:
                        logger.debug("Failed re-login page close failed", exc_info=True)
                raise PortalSessionRecoveryError(failure) from exc

            assert page is not None
            self._shared["page"] = page
            self._shared["context"] = page.context
            new_generation = current_generation + 1
            self._shared["session_generation"] = new_generation
            self._shared.pop("session_recovery_failed_generation", None)
            self._shared.pop("session_recovery_error", None)
            if previous_anchor is not None and previous_anchor is not page:
                try:
                    await previous_anchor.close()
                except Exception:
                    logger.debug("Previous session anchor close failed", exc_info=True)
            logger.info("Re-login successful")
            return new_generation

    async def _save_debug(
        self,
        student_id: str,
        page: Any,
        exc: Exception,
        debug_dir: str,
        *,
        study_html: str = "",
        timetable_html: str = "",
    ) -> None:
        if page is None:
            html = "<NO_PAGE_CREATED>"
        else:
            try:
                html = await _redactable_page_content(page)
            except Exception:
                html = "<FAILED>"
        debug_path = Path(debug_dir)
        debug_path.mkdir(parents=True, exist_ok=True)
        (debug_path / f"{student_id}_debug.html").write_text(html, encoding="utf-8")
        if study_html:
            (debug_path / f"{student_id}_study.html").write_text(
                study_html,
                encoding="utf-8",
            )
        if timetable_html:
            (debug_path / f"{student_id}_timetable.html").write_text(
                timetable_html,
                encoding="utf-8",
            )
        (debug_path / f"{student_id}_debug.txt").write_text(str(exc), encoding="utf-8")
