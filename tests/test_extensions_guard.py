"""What the student services never touch, and what their shared parts never name.

A training letter is words, answers and one paper between a student and their department. No code
that builds, improves, seats or publishes a timetable knows of it, and the whole life of one writes
to its own tables alone. And the parts that every extension shares name no extension, so that the
next one is one more line in the registry.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import OfficialLetter, ServiceRequest
from core.services.academic_settings import load_defaults
from core.services.extensions import signatures, switches
from core.services.training import service, setup
from core.services.training.extension import TRAINING
from tests import training_kit as kit

ROOT = Path(__file__).resolve().parents[1]
S = ServiceRequest.Status

#: The two packages, whose own files may name everything of theirs.
OWN = ("core/services/extensions/", "core/services/training/")
#: Everything else that may: the pages, the menu, the home pages of a student and of staff, the list
#: of what a student asked for, the one way a day is said (the months are theirs), and the two
#: commands that empty a database and leave the letters alone.
READERS = {
    "core/dashboard_today.py",
    "core/extension_pages.py",
    "core/extension_views.py",
    "core/letter_check_views.py",
    "core/management/commands/deployment_cutover.py",
    "core/management/commands/import_release_seed.py",
    "core/migrations/0106_student_extensions.py",
    "core/models.py",
    "core/services/days_said.py",
    "core/services/student_asks.py",
    "core/sidebar_context.py",
    "core/student_auth_views.py",
    "core/training_settings_views.py",
    "core/training_staff_views.py",
    "core/training_student_views.py",
}
NAMES = re.compile(
    r"ServiceRequest|ServiceCounter|StoredFile|OfficialLetter|StudentArabicName"
    r"|DepartmentExtension|DepartmentSignature|DepartmentPaper"
    r"|services\.(?:extensions|training)\b|services import (?:extensions|training)\b"
)
#: The tables a letter may write to, the student's allowances among them.
OWN_TABLES = {
    "department_extensions",
    "department_papers",
    "department_signatures",
    "official_letters",
    "rate_limit_buckets",
    "service_counters",
    "service_request_events",
    "service_requests",
    "stored_files",
    "student_arabic_names",
}
WRITE = re.compile(r'^\s*(?:INSERT INTO|UPDATE|DELETE FROM)\s+"?(\w+)', re.IGNORECASE)


def _python(folder: str) -> list[Path]:
    return sorted((ROOT / folder).rglob("*.py"))


def test_no_code_that_makes_a_timetable_knows_of_the_student_services():
    """A new reader is added here by hand, after asking whether it may be one."""
    named = {
        path.relative_to(ROOT).as_posix()
        for folder in ("core", "scheduler", "config")
        for path in _python(folder)
        if NAMES.search(path.read_text(encoding="utf-8"))
    }
    assert {one for one in named if not one.startswith(OWN)} == READERS


def test_the_shared_parts_name_no_extension():
    """Only the registry knows which extensions there are."""
    shared = [*_python("core/services/extensions"), ROOT / "core/extension_pages.py"]
    shared += [ROOT / "core/extension_views.py", ROOT / "core/letter_check_views.py"]
    named = {
        path.name
        for path in shared
        if re.search(r"^\s*(?:from|import) .*training", path.read_text(encoding="utf-8"), re.M)
    }
    assert named == {"registry.py"}
    templates = ROOT / "core/templates/core"
    pages = [*templates.glob("partials/ext_*.html"), templates / "extensions.html"]
    assert len(pages) > 6
    assert not [one.name for one in pages if "training" in one.read_text(encoding="utf-8")]


@pytest.mark.django_db
def test_the_whole_life_of_a_letter_writes_to_its_own_tables_alone(settings):
    """Set up and switched on; sent, corrected, sent back, sent again, approved, withdrawn; then
    one that is refused and one that is cancelled."""
    settings.EXTENSIONS_ENABLED = settings.ACCESS_ROLES_ENABLED = True
    kit.student()
    kit.plans()
    head = kit.head()
    member = kit.actor(kit.member())
    who, where = kit.actor(head), kit.department()
    # The first reader of the college's settings makes their row, where no migration has made it.
    load_defaults()

    def act(what, **more):
        case.refresh_from_db()
        return what(member, case.reference, case.version, **more)

    with CaptureQueriesContext(connection) as seen:
        kit.save("dates", kit.dates())
        kit.save("rules", kit.rules())
        kit.save("text", kit.text())
        kit.save("work", {"note": "x"})
        kit.sign(head)
        signatures.save_paper(who, where, kit.paper())
        signatures.end_paper(who, where)
        switches.switch(
            who, TRAINING, where, on=True, version=switches.row_of(setup.KEY, where).version
        )
        case = kit.send(**kit.named())
        act(service.correct, typed={"name_ar": "سارة علي المثال", "organisation": "شركة أخرى"})
        act(service.answer, status=S.SENT_BACK, code="name", note="")
        case.refresh_from_db()
        service.send_again(case.student_id, case.reference, case.version, kit.named())
        act(service.approve, looked_up=False, site=kit.SITE)
        act(service.withdraw, reason="wrong company")
        case = kit.send()
        act(service.answer, status=S.REFUSED, code="other", note="not this year")
        case = kit.send(**kit.named("شركة ثالثة"))
        service.cancel(case.student_id, case.reference, case.version)

    states = ServiceRequest.objects.order_by("reference").values_list("status", flat=True)
    assert list(states) == [S.APPROVED, S.REFUSED, S.CANCELLED]
    assert OfficialLetter.objects.get().withdrawn_by_username == "member"
    written = {found[1] for query in seen.captured_queries if (found := WRITE.match(query["sql"]))}
    assert written == OWN_TABLES
