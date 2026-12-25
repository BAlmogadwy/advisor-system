"""A pull request runs only the tests it needs: what is chosen, and when it has to be all."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

import pytest
from django.urls import URLPattern, URLResolver, get_resolver

from scripts import ci_full_run
from scripts import ci_select_tests as select

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# ── A small project ──────────────────────────────────────────────────────────

SMALL = {
    "config/settings.py": """
import os

DEBUG = True
TIMETABLE_LIMIT = int(os.environ.get("TIMETABLE_LIMIT", "5"))
EXAM_ROOMS = 3
STUDENT_FORGOTTEN = 1
STUDENT_MAIL = "none"
if STUDENT_MAIL == "none":
    EMAIL_BACKEND = "dummy"
""",
    "config/urls.py": """
from django.urls import include, path

urlpatterns = [
    path("gate/", include("gateway.urls")),
    path("", include("core.urls")),
]
""",
    "core/urls.py": """
from django.contrib.auth.decorators import login_required
from django.urls import path, re_path

from . import board_views
from .room_views import room_list, room_page

urlpatterns = [
    path("boards/<int:pk>/", login_required(board_views.board), name="board_page"),
    path(
        "rooms/",
        room_list,
        name="room_list",
    ),
    path("rooms/<str:code>/", room_page, name="room_page"),
    path("rooms/<str:code>/secret/", room_page, name="room_secret"),
    path("rooms/<str:code>/plan/", room_page),
    re_path(r"^letters/(?P<number>L-[0-9]{4,})/$", board_views.letter),
]
""",
    "core/board_views.py": """
from .services import seats

def board(request, pk):
    if not pk:
        return redirect("/rooms/A-1/secret/")
    return render(request, "core/board.html", {"seats": seats.count(pk)})
""",
    "core/room_views.py": """
from core.services.rooms import free

def room_list(request):
    return free()

def room_page(request, code):
    return free(code)
""",
    "core/services/seats.py": """
from django.conf import settings

from core.services.deep import depth

def count(pk):
    return settings.TIMETABLE_LIMIT + depth()
""",
    "core/services/deep.py": "def depth():\n    return 0\n",
    "core/services/rooms.py": '"""See docs/ROOMS.md."""\n\ndef free(code=None):\n    return []\n',
    "docs/ROOMS.md": "",
    "core/services/scraper.py": "from playwright.sync_api import sync_playwright\n",
    "core/services/rules/__init__.py": "from .limits import limit\n",
    "core/services/rules/limits.py": "limit = 1\n",
    "core/services/unknown.py": "",
    "core/management/commands/import_rooms.py": "from core.services import rooms\n",
    "core/templates/core/base.html": '{% include "core/parts/menu.html" %}',
    "core/templates/core/parts/menu.html": '<link href="/static/css/menu.css?v=3">',
    "core/templates/core/board.html": """
{% extends "core/base.html" %}<script src="/static/js/board.js?v=3"></script>
""",
    "static/js/board.js": 'fetch("/rooms/A-1/secret/")',
    "gateway/urls.py": """
from django.urls import path

from .views import hook

urlpatterns = [path("hook/", hook, name="hook")]
""",
    "gateway/views.py": "def hook(request):\n    pass\n",
    "tests/support.py": "from core.services import seats\n",
    "tests/seats.json": "",
    "tests/browser.py": "from playwright.sync_api import sync_playwright\ndef open_it(): ...\n",
    "tests/frontend/board.test.cjs": 'require("../../static/js/board.js"); require("./dom")',
    "tests/frontend/dom.cjs": "",
    # Every test file has one way to be about something.
    "tests/test_imports_seats.py": "from core.services.seats import count\n",
    "tests/test_imports_plain.py": "import core.services.seats\n",
    "tests/test_imports_later.py": "def test_it():\n    from core.services import seats\n",
    "tests/test_by_support.py": "from tests import support\n",
    "tests/test_patches_rooms.py": 'patch("core.services.rooms.Room.free")\n',
    "tests/test_speaks_of_rooms.py": '"""All about core/services/rooms.py."""\n',
    "tests/test_by_file_list.py": 'for name in ("rooms", "x"):\n    read(f"core/services/{name}.py")\n',
    "tests/test_by_module_list.py": 'NAMES = ["rooms"]\nload(f"core.services.{NAMES[0]}")\n',
    "tests/test_command.py": 'call_command("import_rooms")\n',
    "tests/test_board_address.py": 'client.get(f"/boards/{pk}/?all=1")\n',
    "tests/test_board_name.py": 'reverse("board_page", args=[1])\n',
    "tests/test_room_address.py": 'client.get("/rooms/A-1/")\n',
    "tests/test_room_by_kind.py": 'for kind in KINDS:\n    client.get(f"/{kind}/")\n',
    "tests/test_letter_address.py": 'client.get("/letters/L-2026/")\n',
    "tests/test_hook_address.py": 'client.post("/gate/hook/")\n',
    "tests/test_limit.py": "def test_it(settings):\n    settings.TIMETABLE_LIMIT = 1\n",
    "tests/test_exam_rooms.py": "@override_settings(EXAM_ROOMS=1)\ndef test_it():\n    pass\n",
    "tests/test_golden.py": 'json.loads((HERE / "seats.json").read_text())\n',
    "tests/test_template.py": 'render_to_string("core/board.html")\n',
    "tests/test_in_browser.py": "from tests.browser import open_it\n",
    "tests/test_in_node.py": 'for name in ["board"]:\n    run(["node", name + ".test.cjs"])\n',
    "tests/test_document.py": 'assert "code" in read("docs/ROOMS.md")\n',
    # These are about none of the others.
    "tests/test_scraper.py": "from core.services import scraper\n",
    "tests/test_limits.py": "from core.services.rules import limit\n",
    "tests/test_names_urls.py": 'NAMES = ["config.settings", "core.urls"]\n',
    "tests/test_quiet.py": 'def test_it():\n    assert f"{a}/{b}/" + "" != "rooms"\n',
}
SEATS = {"imports_seats", "imports_plain", "imports_later", "by_support"}
BOARD_PAGE = {"board_address", "board_name"}
BOARD_VIEWS = BOARD_PAGE | {"letter_address"}
ROOMS = {"patches_rooms", "speaks_of_rooms", "by_file_list", "by_module_list"}
ROOM_VIEWS = {"room_address", "room_by_kind"}
ON_A_PAGE = {"in_browser", "in_node"}


def _choose(
    changed: Iterable[str],
    new: dict[str, str] | None = None,
    old: dict[str, str] | None = None,
    gone: Iterable[str] = (),
) -> select.Choice:
    texts = SMALL | (new or {})
    read = {path: select.facts(path, text) for path, text in texts.items()}
    urls = {path: text for path, text in texts.items() if path.endswith("/urls.py")}
    project = select.Project({*texts, *gone}, read, urls)
    return select.choose(list(changed), project, SMALL | (old or {}), texts, set(gone))


def _names(choice: select.Choice) -> set[str]:
    assert not choice.everything, choice.everything
    return {re.sub(r"tests/test_(\w+)\.py", r"\1", path) for path in choice.files}


@pytest.mark.parametrize(
    ("changed", "chosen"),
    [
        # The changed test itself, and one that is new.
        ("tests/test_quiet.py", {"quiet"}),
        # Imported (also inside a function, also by a helper), or on a page that uses it.
        ("core/services/seats.py", SEATS | BOARD_VIEWS),
        # Two steps away: seats.py uses it, the board uses seats.py.
        ("core/services/deep.py", SEATS),
        # Named with its module or with its file; used by a page; used by a command.
        ("core/services/rooms.py", ROOMS | ROOM_VIEWS | {"command"}),
        ("core/management/commands/import_rooms.py", {"command"}),
        # Asked for by address or by name; behind login_required; in another urls.py. What
        # a view gives to a page is seen only on the page.
        ("core/board_views.py", BOARD_VIEWS | ON_A_PAGE | {"names_urls"}),
        ("core/room_views.py", ROOM_VIEWS | ON_A_PAGE | {"names_urls"}),
        ("gateway/views.py", {"hook_address"} | ON_A_PAGE),
        # A page needs all that open one, and those that name it or show it.
        ("core/templates/core/board.html", ON_A_PAGE | BOARD_VIEWS | {"template"}),
        ("static/js/board.js", ON_A_PAGE | {"template"}),
        ("static/img/new.png", ON_A_PAGE),
        # A suite for Node needs its own test only, and what it shares with others too.
        ("tests/frontend/board.test.cjs", {"in_node"}),
        ("tests/frontend/dom.cjs", {"in_node"}),
        ("tests/support.py", {"by_support"}),
        ("tests/seats.json", {"golden"}),
        ("core/services/scraper.py", {"scraper"}),
        # Handed on by the folder it is in.
        ("core/services/rules/limits.py", {"limits"}),
        # A program only speaks of a document, a test may read it.
        ("docs/ROOMS.md", {"document"}),
        ("README.md", set()),
    ],
)
def test_a_change_gets_the_tests_that_have_to_do_with_it(changed, chosen) -> None:
    assert _names(_choose([changed])) == chosen


MENU = "core/templates/core/parts/menu.html"
MENU_WITH_A_NEW_STYLE = SMALL[MENU].replace("?v=3", "?v=14")


def test_a_part_of_a_page_gets_the_tests_of_every_page_that_shows_it() -> None:
    longer = {MENU: SMALL[MENU] + "One more"}
    assert _names(_choose([MENU], longer)) == ON_A_PAGE | BOARD_VIEWS | {"template"}

    # The page is the same, only the file of its style has changed.
    assert _names(_choose([MENU], {MENU: MENU_WITH_A_NEW_STYLE})) == ON_A_PAGE


def test_several_changes_get_the_tests_of_each_with_a_reason() -> None:
    command = "core/management/commands/import_rooms.py"
    choice = _choose(["core/services/rooms.py", "README.md", "tests/test_golden.py", command])

    assert _names(choice) == ROOMS | ROOM_VIEWS | {"command", "golden"}
    assert choice.files["tests/test_command.py"] == "core/services/rooms.py"
    assert choice.files["tests/test_golden.py"] == "tests/test_golden.py"


@pytest.mark.parametrize(
    "changed",
    [
        ".github/workflows/ci.yml",
        ".python-version",
        "config/urls.py",
        "config/wsgi.py",
        "core/__init__.py",
        "core/apps.py",
        "core/middleware.py",
        "core/migrations/0093_more.py",
        "core/models.py",
        "gateway/models.py",
        "manage.py",
        "package-lock.json",
        "package.json",
        "policies/leave/excuses.yaml",
        "pyproject.toml",
        "requirements-dev.txt",
        "requirements.txt",
        "scripts/ci_full_run.py",
        "scripts/ci_select_tests.py",
        "scripts/ci_test_parts.py",
        "scripts/ci_test_seconds.json",
        "tests/conftest.py",
    ],
)
def test_what_can_change_anything_gets_the_whole_suite(changed) -> None:
    choice = _choose(["tests/test_quiet.py", changed])
    assert choice.everything == [f"{changed} can change the result of any test"]


def test_the_helpers_of_the_set_up_that_all_tests_share_get_the_whole_suite() -> None:
    new = {
        "tests/conftest.py": """
'''What test_quiet.py says of it is no part of it.'''
from core.services import seats
from tests import server
""",
        "tests/server.py": "from tests.clock import now\n",
        "tests/clock.py": "",
        "tests/test_server.py": "from tests import server\n",
    }
    for changed in ("tests/server.py", "tests/clock.py"):
        choice = _choose([changed], new)
        assert choice.everything == [f"{changed} can change the result of any test"]
    # The set-up only uses these: they get their own tests, as ever.
    assert _names(_choose(["tests/test_quiet.py"], new)) == {"quiet"}
    assert _names(_choose(["core/services/seats.py"], new)) == SEATS | BOARD_VIEWS


@pytest.mark.parametrize("changed", ["core/services/unknown.py", "data/new.yaml", "Dockerfile"])
def test_a_file_that_no_test_knows_gets_the_whole_suite(changed) -> None:
    choice = _choose(["tests/test_quiet.py", changed])
    assert choice.everything == [f"{changed} is known to no test"]


def test_a_deleted_file_gets_the_tests_that_still_need_it() -> None:
    # seats.py still asks for the first one. The other two leave nothing behind.
    texts = {path: text for path, text in SMALL.items() if path != "core/services/deep.py"}
    gone = ["core/services/deep.py", "core/services/old.py", "tests/test_old.py"]
    read = {path: select.facts(path, text) for path, text in texts.items()}
    urls = {path: text for path, text in texts.items() if path.endswith("/urls.py")}
    project = select.Project({*texts, *gone}, read, urls)

    assert _names(select.choose(gone, project, {}, {}, set(gone))) == SEATS


# ── The two long lists ───────────────────────────────────────────────────────

SETTINGS = SMALL["config/settings.py"]
URLS = SMALL["core/urls.py"]


@pytest.mark.parametrize(
    ("before", "after", "chosen"),
    [
        # Read by seats.py and set by a test; set by a decorator.
        ('"TIMETABLE_LIMIT", "5"', '"TIMETABLE_LIMIT", "6"', SEATS | BOARD_VIEWS | {"limit"}),
        ("EXAM_ROOMS = 3", "EXAM_ROOMS = 4", {"exam_rooms"}),
        ("DEBUG = True", "# About the next one.\n\nDEBUG = True", set()),
    ],
)
def test_a_changed_setting_gets_the_tests_that_read_it(before, after, chosen) -> None:
    changed = SETTINGS.replace(before, after)
    assert changed != SETTINGS
    assert _names(_choose([select.SETTINGS], {select.SETTINGS: changed})) == chosen


def test_a_removed_setting_gets_the_tests_that_still_read_it() -> None:
    changed = SETTINGS.replace("EXAM_ROOMS = 3\n", "").replace("STUDENT_FORGOTTEN = 1\n", "")
    assert _names(_choose([select.SETTINGS], {select.SETTINGS: changed})) == {"exam_rooms"}


@pytest.mark.parametrize(
    ("before", "after", "words"),
    [
        ("DEBUG = True", "DEBUG = False", "changes DEBUG"),
        ("DEBUG = True\n", "", "changes DEBUG"),
        ("EXAM_ROOMS = 3", "EXAM_ROOMS = DEBUG = 3", "changes DEBUG, EXAM_ROOMS"),
        ("EXAM_ROOMS = 3", "if DEBUG:\n    os.chdir('/')\nEXAM_ROOMS = 3", "more than settings"),
        ("import os", "import os.path", "more than settings"),
        ("STUDENT_FORGOTTEN = 1", "STUDENT_FORGOTTEN = 2", "STUDENT_FORGOTTEN, known to no test"),
        ('STUDENT_MAIL = "none"', 'STUDENT_MAIL = "some"', "STUDENT_MAIL, read by other settings"),
        ('    EMAIL_BACKEND = "dummy"', '    EMAIL_BACKEND = "real"', "changes EMAIL_BACKEND"),
    ],
)
def test_a_setting_that_others_read_gets_the_whole_suite(before, after, words) -> None:
    changed = SETTINGS.replace(before, after)
    assert changed != SETTINGS
    (reason,) = _choose([select.SETTINGS], {select.SETTINGS: changed}).everything
    assert words in reason


@pytest.mark.parametrize(
    ("before", "after", "chosen"),
    [
        ("login_required(board_views.board)", "board_views.board", BOARD_PAGE | ON_A_PAGE),
        ('"rooms/<str:code>/"', '"rooms/<slug:code>/"', {"room_address"} | ON_A_PAGE),
        ('        name="room_list",', '        name="all_rooms",', {"room_by_kind"} | ON_A_PAGE),
        ("L-[0-9]{4,}", "L-[0-9]{4}", {"letter_address"} | ON_A_PAGE),
        # Under its old name and address somebody still asks for it.
        (
            '    path("boards/<int:pk>/", login_required(board_views.board), name="board_page"),\n',
            "",
            BOARD_PAGE | ON_A_PAGE,
        ),
        ("from .room_views import room_list, room_page", "from .room_views import *", set()),
    ],
)
def test_a_changed_page_gets_the_tests_that_ask_for_it(before, after, chosen) -> None:
    changed = URLS.replace(before, after)
    assert changed != URLS
    assert _names(_choose(["core/urls.py"], {"core/urls.py": changed})) == chosen


@pytest.mark.parametrize(
    ("before", "after", "words"),
    [
        ("/secret/", "/hidden/", "changes /rooms/*/hidden/, known to no test"),
        ("/plan/", "/map/", "changes /rooms/*/map/, known to no test"),
        ("urlpatterns = [", "handler404 = room_page\nurlpatterns = [", "more than its list"),
    ],
)
def test_a_page_that_nobody_asks_for_gets_the_whole_suite(before, after, words) -> None:
    changed = URLS.replace(before, after)
    assert changed != URLS
    (reason,) = _choose(["core/urls.py"], {"core/urls.py": changed}).everything
    assert words in reason


# ── The rules for the whole project ──────────────────────────────────────────


@pytest.mark.parametrize(
    "walk",
    [
        'ROOT.rglob("*.py")',
        'ROOT.glob("*.css")',
        "ROOT.iterdir()",
        "os.walk(ROOT)",
        "pkgutil.walk_packages(core.__path__)",
        'git("ls-files")',
        'run(["git", "grep", "x"])',
        "get_resolver()",
        "core.urls.urlpatterns",
        "apps.get_models()",
        "get_commands()",
    ],
)
def test_a_test_that_walks_through_the_project_is_a_rule(walk) -> None:
    text = f"def test_it():\n    assert {walk}\n\ndef test_other(): ...\n"
    assert select.facts("tests/test_a.py", text).rules == {"test_it"}


def test_every_change_gets_the_tests_that_check_the_whole_project() -> None:
    new = {
        "tests/test_rules.py": """
import pytest

def _files():
    return sorted(ROOT.rglob("*.py"))

@pytest.fixture
def sources():
    return [path.read_text() for path in _files()]

def test_by_a_fixture(sources): ...
def test_by_a_function():
    assert _files()
@pytest.mark.parametrize("path", _files())
def test_each(path): ...
def test_nothing_of_that(): ...

class TestPages:
    def test_every_page(self):
        assert get_resolver()
    def test_one_page(self): ...
""",
        "tests/test_loads_all.py": 'FILES = list(ROOT.glob("*.css"))\n\ndef test_one(): ...\n',
        # A script does it for them, or something in tests/.
        "scripts/check_all.py": 'FILES = git("ls-files")\n',
        "tests/test_check_all.py": 'run("scripts/check_all.py")\n',
        "tests/walker.py": 'def files():\n    return ROOT.rglob("*")\n',
        "tests/between.py": "from tests.walker import files\n",
        "tests/test_by_walker.py": "from tests.between import files\n",
        # A program with a folder of its own is no rule, and a test does not lend its rules.
        "core/services/uploads.py": "def test_like(folder):\n    return folder.iterdir()\n",
        "tests/test_uploads.py": "from core.services import uploads\nfrom tests import test_rules\n",
    }

    for changed in ("README.md", "tests/test_quiet.py", "core/services/seats.py"):
        assert _choose([changed], new).rules == [
            "tests/test_by_walker.py::*",
            "tests/test_check_all.py::*",
            "tests/test_loads_all.py::*",
            "tests/test_rules.py::test_by_a_fixture",
            "tests/test_rules.py::test_by_a_function",
            "tests/test_rules.py::test_each",
            "tests/test_rules.py::test_every_page",
        ]


# ── This project ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def this_project() -> select.Project:
    listed = select.git("ls-files", "-z").split("\0")[:-1]
    paths = [path for path in listed if (PROJECT_ROOT / path).is_file()]
    texts = {
        path: (PROJECT_ROOT / path).read_text(encoding="utf-8")
        for path in paths
        if path.endswith(select.READABLE)
    }
    urls = {path: text for path, text in texts.items() if select.matches(path, select.URLS)}
    return select.Project(paths, {p: select.facts(p, t) for p, t in texts.items()}, urls)


def test_every_page_of_this_project_is_found_with_its_view(this_project) -> None:
    def pages(patterns, before="/"):
        for entry in patterns:
            address = str(entry.pattern).strip("^$")
            shape = before + re.sub(r"\(\?P<[^()]*\)|<[^>]*>", "*", address)
            if isinstance(entry, URLResolver):
                yield from pages(entry.url_patterns, shape)
            elif isinstance(entry, URLPattern):
                yield (shape, entry.name or ""), entry.callback.__module__

    django = {
        page: module.replace(".", "/") + ".py"
        for page, module in pages(get_resolver().url_patterns)
        if not page[0].startswith(("/admin/", "/i18n/"))
    }
    read = {(page.shape, page.name): page.modules for page in this_project.pages}

    assert django.keys() == read.keys()
    assert len(read) > 250
    for page, view in django.items():
        # The file with the view, or one that only hands it on.
        found = read[page]
        assert view in found.union(*(this_project.uses[file] for file in found)), page


def test_every_kind_of_program_file_in_this_project_is_read(this_project) -> None:
    programs = {".py", ".html", ".js", ".cjs", ".mjs", ".jsx", ".ts", ".tsx", ".css", ".scss"}
    assert {Path(path).suffix for path in this_project.paths} & programs <= set(select.READABLE)


def test_the_tests_of_this_project_are_known_as_what_they_are(this_project) -> None:
    on_disk = {
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in (PROJECT_ROOT / "tests").rglob("test_*.py")
    }
    assert set(this_project.tests) >= {
        path for path in on_disk if path in this_project.facts.keys()
    }
    for page_test in ("timetable_workspace_frame_browser", "html_sinks_frontend"):
        assert f"tests/test_{page_test}.py" in this_project.page_tests
    assert "tests/test_planner_draft_lifecycle.py" not in this_project.page_tests
    assert 90 < len(this_project.page_tests) < len(this_project.tests) / 3
    for rule in ("every_route_scope", "design_contrast_lint"):
        assert this_project.rules_of(f"tests/test_{rule}.py")
    # They start a script that lists all files.
    for rule in ("source_hygiene", "css_collision_gate"):
        assert this_project.rules_of(f"tests/test_{rule}.py") == {"*"}


def test_the_set_up_of_the_tests_of_this_project_is_known(this_project) -> None:
    helpers = {"tests/browser_isolation.py", "tests/live_server_idle.py"}
    assert this_project.set_up >= {"tests/conftest.py", *helpers}
    assert not any(map(select.is_test, this_project.set_up))


@pytest.mark.parametrize(
    ("changed", "test"),
    [
        # Mistakes of the past, each found by the test beside it.
        ("static/css/global.css", "planner_board_registered_rows_browser"),
        ("core/services/timetable_mutation_guard.py", "tw_room_audit"),
        ("core/services/advisors.py", "filter_bar_fit_browser"),
        ("core/services/planner_graduation.py", "planner_board_graduation_browser"),
        # A page behind login_required(role_required(...)(...)).
        ("core/advisor_inbox_views.py", "advisor_inbox"),
        ("core/services/student_code_limits.py", "student_login"),
        ("tests/frontend/exam-timetable.test.cjs", "exam_frontend_interactions"),
        # They look at whole pages, as the server sends them.
        ("core/templates/core/base.html", "staff_scope"),
        ("core/templates/core/partials/sidebar.html", "role_matrix_e2e"),
    ],
)
def test_a_change_in_this_project_gets_the_test_that_finds_its_mistakes(
    this_project, changed, test
) -> None:
    choice = select.choose([changed], this_project, {}, {changed: "something new"})
    assert choice.everything == []
    assert f"tests/test_{test}.py" in choice.files


# ── From the version control to the workflow ─────────────────────────────────


@pytest.fixture
def repository(tmp_path, monkeypatch) -> Path:
    """`SMALL`, with a branch that is merged as GitHub does it for a pull request."""

    def git(*arguments: str) -> None:
        who = ["-c", "user.name=T", "-c", "user.email=t@example.invalid"]
        subprocess.run(  # noqa: S603
            ["git", *who, *arguments],  # noqa: S607
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    def write(path: str, text: str) -> None:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")

    git("init", "-b", "master")
    for path, text in SMALL.items():
        write(path, text)
    write("core/services/old.py", "")
    write("core/services/forgotten.py", "")
    write("tests/test_needs_old.py", "from core.services import old\n")
    write("tests/test_walks.py", "def test_walk():\n    ROOT.iterdir()\n")
    git("add", ".")
    git("commit", "-m", "before")
    git("checkout", "-b", "change")
    write("core/services/rooms.py", "def free(code=None):\n    return [code]\n")
    write(select.SETTINGS, SETTINGS.replace("EXAM_ROOMS = 3", "EXAM_ROOMS = 4"))
    write(MENU, MENU_WITH_A_NEW_STYLE)
    write("static/css/menu.css", ".menu { color: navy }")
    write("tests/test_größe.py", "")
    for name in ("old", "forgotten"):
        (tmp_path / f"core/services/{name}.py").unlink()
    git("add", "-A")
    git("commit", "-m", "the change")
    git("checkout", "master")
    write("tests/test_quiet.py", "")
    write("core/services/seats.py", "")
    git("commit", "-am", "meanwhile on master")
    git("merge", "--no-ff", "-m", "merge", "change")
    monkeypatch.setattr(select, "ROOT", tmp_path)
    return tmp_path


CHANGE = {
    MENU,
    "static/css/menu.css",
    "config/settings.py",
    "core/services/forgotten.py",
    "core/services/old.py",
    "core/services/rooms.py",
    "tests/test_größe.py",
}
NEEDED = ROOMS | ROOM_VIEWS | ON_A_PAGE | {"command", "exam_rooms", "größe", "needs_old"}


def test_the_change_is_that_of_the_pull_request_and_not_of_master(repository) -> None:
    changed, choice = select.choose_since("HEAD^1")

    assert set(changed) == CHANGE
    assert _names(choice) == NEEDED


def test_on_a_branch_only_its_own_changes_count(repository) -> None:
    # `master` went on since: seats.py and test_quiet.py. And some work is not committed yet:
    # a file is gone, and there is a new list of pages.
    subprocess.run(["git", "checkout", "change"], cwd=repository, check=True)  # noqa: S603, S607
    (repository / "core/services/deep.py").unlink()
    (repository / "extra").mkdir()
    (repository / "extra/urls.py").write_text(
        'from core.board_views import board\nurlpatterns = [path("boards/1/", board)]\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "extra/urls.py"], cwd=repository, check=True)  # noqa: S603, S607

    changed, choice = select.choose_since("master^1")

    assert set(changed) == CHANGE | {"core/services/deep.py", "extra/urls.py"}
    assert _names(choice) == NEEDED | SEATS | {"board_address"}


def test_a_file_that_cannot_be_read_gets_the_whole_suite(repository) -> None:
    (repository / "core/services/seats.py").write_text("def broken(:\n", encoding="utf-8")
    _, choice = select.choose_since("HEAD^1")
    assert choice.everything == ["core/services/seats.py cannot be read"]


@pytest.fixture
def on_github(tmp_path_factory, monkeypatch):
    """Run the command as the workflow does; what it hands over, and its summary."""
    folder = tmp_path_factory.mktemp("github")
    monkeypatch.setenv("GITHUB_OUTPUT", str(folder / "output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(folder / "summary"))

    def run(event: str, problem: str) -> tuple[dict, list[int], str]:
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
        monkeypatch.setattr(ci_full_run, "problem_on_master", lambda: problem)
        assert select.main(["--base", "HEAD^1"]) == 0
        lines = (folder / "output").read_text(encoding="utf-8").splitlines()
        given = dict(line.split("=", 1) for line in lines)
        assert list(given) == ["selection", "parts"]
        summary = (folder / "summary").read_text(encoding="utf-8")
        return json.loads(given["selection"]), json.loads(given["parts"]), summary

    return run


def test_a_pull_request_hands_over_what_it_needs(repository, on_github) -> None:
    selection, parts, summary = on_github("pull_request", "")

    assert selection["everything"] is False
    assert selection["files"] == sorted(f"tests/test_{name}.py" for name in NEEDED)
    assert selection["rules"] == ["tests/test_walks.py::test_walk"]
    # Nobody has measured these twelve files, so each counts as 20 seconds of the 240 a
    # machine takes, and the one test besides is a little too much for it.
    assert parts == [1, 2]
    assert "- changed files: 7\n- test files that have to do with them: 12\n" in summary
    assert "\n  - 7 for core/services/rooms.py\n" in summary
    assert "- single tests that check the whole project: 1\n" in summary


def test_on_your_own_computer_it_prints_every_test_with_its_reason(
    repository, monkeypatch, capsys
) -> None:
    for name in ("GITHUB_EVENT_NAME", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ci_full_run, "problem_on_master", None)

    assert select.main(["--base", "HEAD^1"]) == 0

    printed = capsys.readouterr().out.splitlines()
    assert "tests/test_command.py  (core/services/rooms.py)" in printed
    assert "tests/test_exam_rooms.py  (config/settings.py)" in printed
    assert printed[len(NEEDED)] == (
        "A short test. The whole suite runs every night and before a release."
    )


def test_a_pull_request_gets_the_whole_suite_while_master_is_in_doubt(
    repository, on_github
) -> None:
    selection, parts, summary = on_github("pull_request", "the last full run is red")

    assert selection["everything"] is True
    assert parts == list(range(1, 11))
    assert "The whole suite runs, because:\n- the last full run is red" in summary


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch", "push"])
def test_every_other_run_gets_the_whole_suite(on_github, monkeypatch, event) -> None:
    # There is no change to look at, and what `master` was does not matter.
    monkeypatch.setattr(select, "choose_since", None)
    selection, parts, _ = on_github(event, "the last full run is red")

    assert selection == {"everything": True, "files": [], "rules": []}
    assert parts == list(range(1, 11))


def test_more_to_do_needs_more_machines_up_to_ten() -> None:
    known = {
        "files": {"tests/test_a.py": 200.0, "tests/test_b.py": 30.0, "tests/test_c.py": 90.0},
        "tests": {
            "tests/test_a.py::test_slow": 100.0,
            "tests/test_b.py::T::test_rule[x::y]": 40.0,
            "tests/test_b.py::T::test_rule[z]": 50.0,
            "tests/test_b.py::test_other": 1000.0,
        },
    }

    def seconds(files: Iterable[str], rules: Iterable[str] = ()) -> float:
        choice = select.Choice(files=dict.fromkeys(files, ""), rules=list(rules))
        return select.expected_seconds(choice, known)

    assert seconds(["tests/test_a.py"]) == 300
    assert seconds([], ["tests/test_b.py::test_rule"]) == 90.5
    assert seconds([], ["tests/test_c.py::*"]) == 90
    # Once, although it is chosen twice.
    assert seconds(["tests/test_b.py"], ["tests/test_b.py::test_rule"]) == 1120
    assert seconds(["tests/test_new.py"]) == select.UNKNOWN_FILE_SECONDS
    assert [select.machines(x) for x in (0, 1, 240, 241, 2400, 2401, float("inf"))] == [
        1, 1, 1, 2, 10, 10, 10,
    ]  # fmt: skip
