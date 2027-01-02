from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import pytest
from django.core.management.base import CommandError
from pytest import MonkeyPatch

from core.management.commands import scrape_students
from core.management.commands.scrape_students import (
    StudentRefusedError,
    StudentScrapeOutcome,
    _elective_scope_for_program,
)
from core.services import portal_scraper
from core.services.academic_settings import save_defaults
from core.services.real_sections import Term

# A run asks which term is the running one before anything else.
pytestmark = pytest.mark.django_db

THIS_TERM = Term("1448", "1")


def test_read_csv_skips_blank_spacer_rows_and_duplicate_students(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "student_id,program,section\r\n,,\r\n4714604, CS2 , M \r\n,,\r\n4714604,CS2,M\r\n",
        encoding="utf-8",
    )

    rows = scrape_students.Command()._read_csv(str(csv_path))

    assert rows == [{"student_id": "4714604", "program": "CS2", "section": "M"}]


def test_read_csv_rejects_partially_populated_invalid_student(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "student_id,program,section\nnot-an-id,CS2,M\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match=r"students\.csv: Line 2: a student number has 7 digits"):
        scrape_students.Command()._read_csv(str(csv_path))


@pytest.mark.parametrize("student_id", ["٤٧١٤٦٠٤", "¹", "471A604"])
def test_read_csv_rejects_non_ascii_student_id(
    tmp_path: Path,
    student_id: str,
) -> None:
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        f"student_id,program,section\n{student_id},CS2,M\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="a student number has 7 digits"):
        scrape_students.Command()._read_csv(str(csv_path))


def test_read_csv_rejects_missing_program_or_section(tmp_path: Path) -> None:
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "student_id,program,section\n4714604,,M\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="the program is missing"):
        scrape_students.Command()._read_csv(str(csv_path))


def test_read_csv_rejects_conflicting_duplicate_student(tmp_path: Path) -> None:
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "student_id,program,section\n4714604,CS2,M\n4714604,CS,F\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="Line 3: the student of line 2, with another program"):
        scrape_students.Command()._read_csv(str(csv_path))


def test_read_csv_rejects_ambiguous_shape(tmp_path: Path) -> None:
    duplicate_header = tmp_path / "duplicate.csv"
    duplicate_header.write_text(
        "student_id,program,section,program\n4714604,CS2,M,CS\n",
        encoding="utf-8",
    )
    overflow = tmp_path / "overflow.csv"
    overflow.write_text(
        "student_id,program,section\n4714604,CS2,M,unexpected\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="names a column twice: program"):
        scrape_students.Command()._read_csv(str(duplicate_header))
    with pytest.raises(RuntimeError, match="it has more columns than the first line"):
        scrape_students.Command()._read_csv(str(overflow))


def test_read_csv_rejects_file_with_only_blank_spacer_rows(tmp_path: Path) -> None:
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "student_id,program,section\n,,\n,,\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="There is no student in the file"):
        scrape_students.Command()._read_csv(str(csv_path))


def test_handle_holds_blocking_snapshot_guard_for_entire_run(monkeypatch: MonkeyPatch) -> None:
    events: list[str] = []
    guard_owned = False

    @contextmanager
    def fake_guard(*, blocking: bool) -> Iterator[bool]:
        nonlocal guard_owned
        assert blocking is True
        guard_owned = True
        events.append("guard_acquired")
        try:
            yield True
        finally:
            events.append("guard_released")
            guard_owned = False

    async def fake_run(options: dict[str, object]) -> None:
        assert guard_owned is True
        assert options["csv"] == "students.csv"
        events.append("run")

    command = scrape_students.Command()
    monkeypatch.setattr(scrape_students, "HAS_PLAYWRIGHT", True)
    monkeypatch.setattr(scrape_students, "section_snapshot_operation_guard", fake_guard)
    monkeypatch.setattr(command, "_run", fake_run)

    command.handle(csv="students.csv")

    assert events == ["guard_acquired", "run", "guard_released"]


@pytest.mark.parametrize(
    ("academic_year", "term"),
    [("1448", ""), ("", "1")],
)
def test_a_year_and_a_term_are_named_together(
    monkeypatch: MonkeyPatch,
    academic_year: str,
    term: str,
) -> None:
    command = scrape_students.Command()
    monkeypatch.setattr(scrape_students, "HAS_PLAYWRIGHT", False)

    with pytest.raises(CommandError, match="must be supplied together"):
        command.handle(csv="students.csv", year=academic_year, term=term)


@pytest.mark.parametrize(
    ("planning", "said", "read"),
    [
        ((1448, 1), ("", ""), ("1448", "1")),
        ((1448, 1), ("1448", "1"), ("1448", "1")),
        # The next term's page is there before anybody plans with it.
        ((1448, 1), ("1448", "2"), ("1448", "2")),
        ((1448, 2), ("", ""), ("1448", "1")),
        ((1448, 2), ("1448", "2"), ("1448", "2")),
        # A summer term is read once it is the one being planned.
        ((1448, 3), ("1448", "3"), ("1448", "3")),
        ((1448, 1), ("1448", "3"), None),
        ((1448, 2), ("1447", "2"), None),
        ((1448, 2), ("1449", "1"), None),
    ],
)
def test_a_run_reads_the_running_term_unless_it_is_told_to_read_the_next(planning, said, read):
    save_defaults(*planning, 1448, 1)
    if read is None:
        with pytest.raises(CommandError, match="neither the running term"):
            scrape_students.term_to_read(*said)
    else:
        assert scrape_students.term_to_read(*said) == read


def test_handle_refuses_to_run_when_blocking_guard_unexpectedly_fails(
    monkeypatch: MonkeyPatch,
) -> None:
    @contextmanager
    def failed_guard(*, blocking: bool) -> Iterator[bool]:
        assert blocking is True
        yield False

    command = scrape_students.Command()
    run = AsyncMock()
    monkeypatch.setattr(scrape_students, "HAS_PLAYWRIGHT", True)
    monkeypatch.setattr(scrape_students, "section_snapshot_operation_guard", failed_guard)
    monkeypatch.setattr(command, "_run", run)

    with pytest.raises(CommandError, match="section snapshot operation guard"):
        command.handle(csv="students.csv")

    run.assert_not_called()


def test_missing_playwright_fails_before_acquiring_snapshot_guard(
    monkeypatch: MonkeyPatch,
) -> None:
    def unexpected_guard(*, blocking: bool):  # type: ignore[no-untyped-def]
        raise AssertionError("guard must not be entered without Playwright")

    command = scrape_students.Command()
    run = AsyncMock()
    monkeypatch.setattr(scrape_students, "HAS_PLAYWRIGHT", False)
    monkeypatch.setattr(scrape_students, "section_snapshot_operation_guard", unexpected_guard)
    monkeypatch.setattr(command, "_run", run)

    with pytest.raises(CommandError, match="playwright is not installed"):
        command.handle(csv="students.csv")

    run.assert_not_called()


def test_partial_student_failures_make_the_batch_process_fail(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class Page:
        context = object()

    async def login() -> tuple[object, object, Page]:
        return object(), object(), Page()

    command = scrape_students.Command()
    monkeypatch.setattr(scrape_students, "BASE_DIR", tmp_path)
    monkeypatch.setattr(scrape_students, "login_to_portal", login)
    monkeypatch.setattr(scrape_students, "close_browser", AsyncMock())
    monkeypatch.setattr(
        command,
        "_read_csv",
        lambda path: [
            {"student_id": "4000001", "program": "DS", "section": "M"},
            {"student_id": "4000002", "program": "CS2", "section": "F"},
        ],
    )
    outcomes = {
        "4000001": {
            "student_id": "4000001",
            "program": "DS",
            "ok": False,
            "error": "Timetable course list parsed empty",
            "refused": False,
        },
        "4000002": {
            "student_id": "4000002",
            "program": "CS2",
            "ok": False,
            "error": "Study plan does not match CSV programme CS2: only 8/47 configured "
            "requirements matched",
            "refused": True,
        },
    }

    async def scrape_one(student: dict[str, str], *args: object, **kwargs: object) -> object:
        return outcomes[student["student_id"]]

    monkeypatch.setattr(command, "_scrape_one", scrape_one)

    with pytest.raises(CommandError, match=r"2 student\(s\) unscraped \(1 refused, 1 failed\)"):
        asyncio.run(
            command._run(
                {
                    "database_students": False,
                    "csv": "students.csv",
                    "concurrency": 1,
                    "max_retries": 0,
                    "save_html": False,
                    "debug_dir": str(tmp_path / "debug"),
                    "of": THIS_TERM,
                }
            )
        )

    failed_csv = tmp_path / "data" / "failed_scrapes.csv"
    # The --csv input format, so one command retries every unscraped student.
    lines = failed_csv.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "student_id,program,section"
    assert sorted(lines[1:]) == ["4000001,DS,M", "4000002,CS2,F"]
    assert sorted(
        scrape_students.Command()._read_csv(str(failed_csv)), key=lambda row: row["student_id"]
    ) == [
        {"student_id": "4000001", "program": "DS", "section": "M"},
        {"student_id": "4000002", "program": "CS2", "section": "F"},
    ]
    printed = capsys.readouterr().out
    assert "4000001 failed: Timetable course list parsed empty" in printed
    assert (
        "4000002 refused: Study plan does not match CSV programme CS2: only 8/47 configured "
        "requirements matched" in printed
    )


def test_refused_student_is_not_retried(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    study_plan = AsyncMock(return_value="<study plan>")
    monkeypatch.setattr(
        scrape_students, "create_fresh_page_from_context", AsyncMock(return_value=AsyncMock())
    )
    monkeypatch.setattr(scrape_students, "navigate_to_student_study_plan", study_plan)
    monkeypatch.setattr(
        scrape_students, "navigate_to_student_timetable", AsyncMock(return_value="<timetable>")
    )

    def refuse(*args: object, **kwargs: object) -> None:
        raise StudentRefusedError("Study plan does not match CSV programme CS2")

    monkeypatch.setattr(scrape_students, "_process_student", refuse)
    command = scrape_students.Command()
    command._shared = {"context": object(), "page": None}
    monkeypatch.setattr(command, "_save_debug", AsyncMock())

    outcome = asyncio.run(
        command._scrape_one(
            {"student_id": "4000002", "program": "CS2", "section": "F"},
            asyncio.Semaphore(1),
            asyncio.Semaphore(1),
            asyncio.Lock(),
            max_retries=3,
            save_html=False,
            debug_dir=str(tmp_path),
            of=THIS_TERM,
        )
    )

    assert outcome["ok"] is False
    assert outcome["refused"] is True
    assert outcome["error"] == "Study plan does not match CSV programme CS2"
    assert study_plan.await_count == 1


def test_a_stopped_batch_puts_every_unscraped_student_in_the_retry_file(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class Page:
        context = object()

    async def login() -> tuple[object, object, Page]:
        return object(), object(), Page()

    command = scrape_students.Command()
    monkeypatch.setattr(scrape_students, "BASE_DIR", tmp_path)
    monkeypatch.setattr(scrape_students, "login_to_portal", login)
    monkeypatch.setattr(scrape_students, "close_browser", AsyncMock())
    monkeypatch.setattr(
        command,
        "_read_csv",
        lambda path: [
            {"student_id": "4000001", "program": "DS", "section": "M"},
            {"student_id": "4000002", "program": "AI", "section": "F"},
            {"student_id": "4000003", "program": "CS", "section": "M"},
        ],
    )

    async def scrape_one(student: dict[str, str], *args: object, **kwargs: object) -> object:
        student_id = student["student_id"]
        if student_id == "4000001":
            return {
                "student_id": student_id,
                "program": "DS",
                "ok": True,
                "schedule_state": "",
                "academic_year": "",
                "term": "",
                "error": "",
            }
        if student_id == "4000002":
            await asyncio.sleep(0.05)
            raise RuntimeError("shared browser crashed")
        await asyncio.sleep(3600)  # cancelled when the batch stops
        raise AssertionError("unreachable")

    monkeypatch.setattr(command, "_scrape_one", scrape_one)

    with pytest.raises(CommandError, match="infrastructure failed"):
        asyncio.run(
            command._run(
                {
                    "database_students": False,
                    "csv": "students.csv",
                    "concurrency": 1,
                    "max_retries": 0,
                    "save_html": False,
                    "debug_dir": str(tmp_path / "debug"),
                    "of": THIS_TERM,
                }
            )
        )

    assert (tmp_path / "data" / "failed_scrapes.csv").read_text(encoding="utf-8").splitlines() == [
        "student_id,program,section",
        "4000002,AI,F",
        "4000003,CS,M",
    ]
    assert "2 not attempted (the batch stopped)" in capsys.readouterr().out


def test_worker_attributes_failure_when_its_page_cannot_be_created(
    monkeypatch: MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def fail_page_creation(
        context: object,
        *,
        referer_url: str | None = None,
    ) -> None:
        assert referer_url == "https://portal.example/staffLogin.do"
        raise RuntimeError("browser context unavailable")

    class Anchor:
        url = "https://portal.example/staffLogin.do"

    command = scrape_students.Command()
    command._shared = {"context": object(), "page": Anchor()}
    save_debug = AsyncMock()
    monkeypatch.setattr(scrape_students, "create_fresh_page_from_context", fail_page_creation)
    monkeypatch.setattr(command, "_save_debug", save_debug)

    async def run_worker() -> StudentScrapeOutcome:
        return await command._scrape_one(
            {"student_id": "4713672", "program": "AI", "section": "M"},
            asyncio.Semaphore(1),
            asyncio.Semaphore(1),
            asyncio.Lock(),
            max_retries=1,
            save_html=False,
            debug_dir=str(tmp_path),
            of=THIS_TERM,
        )

    outcome = asyncio.run(run_worker())

    assert outcome == {
        "student_id": "4713672",
        "program": "AI",
        "ok": False,
        "schedule_state": "",
        "academic_year": "",
        "term": "",
        "error": "browser context unavailable",
        "refused": False,
    }
    save_debug.assert_awaited_once()


def test_elective_scope_excludes_failures_and_empty_schedule_terms() -> None:
    outcomes: list[StudentScrapeOutcome] = [
        {
            "student_id": "4710001",
            "program": "AI",
            "ok": True,
            "schedule_state": "complete_schedule",
            "academic_year": "1448",
            "term": "1",
            "error": "",
        },
        {
            "student_id": "4710002",
            "program": "AI",
            "ok": True,
            "schedule_state": "confirmed_empty_current_schedule",
            "academic_year": "",
            "term": "",
            "error": "",
        },
        {
            "student_id": "4710003",
            "program": "AI",
            "ok": False,
            "schedule_state": "",
            "academic_year": "",
            "term": "",
            "error": "failed",
        },
    ]

    student_ids, snapshots = _elective_scope_for_program(outcomes, "AI")

    assert student_ids == [4710001, 4710002]
    assert snapshots == {4710001: ("1448", "1")}


def test_relogin_is_coalesced_without_closing_unrelated_workers(
    monkeypatch: MonkeyPatch,
) -> None:
    class FakePage:
        def __init__(self, context: object) -> None:
            self.context = context
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    class FakeContext:
        def __init__(self) -> None:
            self.created = 0
            self.login_page = FakePage(self)

        async def new_page(self) -> FakePage:
            self.created += 1
            return self.login_page

    context = FakeContext()
    old_anchor = FakePage(context)
    unrelated_worker = FakePage(context)
    command = scrape_students.Command()
    command._shared = {
        "context": context,
        "page": old_anchor,
        "session_generation": 0,
    }
    authenticate = AsyncMock()
    monkeypatch.setattr(portal_scraper, "authenticate_portal_page", authenticate)
    # Coalescing is a property of the LOCK and the generation counter, not of how
    # the session is obtained, so it is exercised on the unattended path where the
    # sign-in is a single mockable call. The attended path's own recovery
    # behaviour is covered in tests/test_portal_sso_hardening.py.
    monkeypatch.setattr(scrape_students.settings, "PORTAL_UNATTENDED_LOGIN", True, raising=False)

    async def relogin_twice() -> tuple[int, int]:
        lock = asyncio.Lock()
        first = await command._force_relogin(lock, observed_generation=0)
        second = await command._force_relogin(lock, observed_generation=0)
        return first, second

    assert asyncio.run(relogin_twice()) == (1, 1)
    assert context.created == 1
    assert old_anchor.closed is True
    assert unrelated_worker.closed is False
    assert context.login_page.closed is False
    authenticate.assert_awaited_once_with(context.login_page)


def test_failed_relogin_is_attempted_once_and_closes_candidate_page(
    monkeypatch: MonkeyPatch,
) -> None:
    class FakePage:
        def __init__(self, context: object) -> None:
            self.context = context
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    class FakeContext:
        def __init__(self) -> None:
            self.created = 0
            self.login_page = FakePage(self)

        async def new_page(self) -> FakePage:
            self.created += 1
            return self.login_page

    context = FakeContext()
    command = scrape_students.Command()
    command._shared = {
        "context": context,
        "page": FakePage(context),
        "session_generation": 0,
    }
    authenticate = AsyncMock(side_effect=RuntimeError("SSO callback failed"))
    monkeypatch.setattr(portal_scraper, "authenticate_portal_page", authenticate)
    # Same reasoning as the coalescing test: the retry/cleanup contract is about
    # the lock and the candidate page, not about how the session is obtained.
    monkeypatch.setattr(scrape_students.settings, "PORTAL_UNATTENDED_LOGIN", True, raising=False)

    async def relogin_twice() -> tuple[object, object]:
        lock = asyncio.Lock()
        return cast(
            tuple[object, object],
            await asyncio.gather(
                command._force_relogin(lock, observed_generation=0),
                command._force_relogin(lock, observed_generation=0),
                return_exceptions=True,
            ),
        )

    results = asyncio.run(relogin_twice())

    assert context.created == 1
    assert context.login_page.closed is True
    authenticate.assert_awaited_once_with(context.login_page)
    assert all(isinstance(result, scrape_students.PortalSessionRecoveryError) for result in results)
