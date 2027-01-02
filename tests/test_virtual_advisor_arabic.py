"""The Virtual Advisor page and its endpoints speak Arabic in Arabic mode.

Arabic mode must show no English word of the page's own, and English mode no Arabic
one. What the script writes is read in a browser (test_virtual_advisor_browser.py).
The endpoints keep their English ``error`` and, in Arabic mode only, add
``error_display`` (and ``error_detail``, a Latin technical name) for the page.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from core.services import llm_backend
from core.services import virtual_advisor_copy as copy
from core.services.rbac import (
    ROLE_SUPER_ADMIN,
    ensure_role_groups,
    ensure_scope_schema,
    set_user_scope,
)

pytestmark = pytest.mark.django_db

ROOT = Path(__file__).resolve().parents[1]
VIEWS = ROOT / "core" / "virtual_advisor_views.py"

#: Latin words that belong in the Arabic page: names of programs, and the one question that
#: what reads it knows in English only.
LATIN = ("Find students with 90+ hours and CS323 passed.", "LM Studio", "JavaScript", "CSV")
#: The attributes that are read out, shown, or put into the question.
SPOKEN = ("aria-label", "title", "placeholder", "data-short-placeholder", "data-va-example")


class _Words(HTMLParser):
    """What a reader meets of a piece of markup: its text, and the words in its attributes."""

    def __init__(self, markup: str) -> None:
        super().__init__()
        self.words: list[str] = []
        self.feed(markup)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.words += [value or "" for name, value in attrs if name in SPOKEN]

    def handle_data(self, data: str) -> None:
        # Inside a <script> nobody reads.
        if not self.cdata_elem:
            self.words.append(data)


def _login(client: Client, *, language: str) -> None:
    ensure_role_groups()
    ensure_scope_schema()
    user, _ = User.objects.get_or_create(username=f"va-i18n-{language}")
    user.groups.clear()
    user.groups.add(Group.objects.get(name=ROLE_SUPER_ADMIN))
    set_user_scope(user.id, advisor_id="", departments="")
    client.force_login(user)
    client.cookies["advisor_language"] = language


def _body(html: str) -> str:
    """The page's own markup: from its bar to the script with its addresses."""
    return html[
        html.index('<header class="page-header') : html.index("window.virtualAdvisorConfig")
    ]


def _page(client: Client, language: str) -> str:
    _login(client, language=language)
    response = client.get("/virtual-advisor/")
    assert response.status_code == 200
    return response.content.decode("utf-8")


def test_arabic_page_has_arabic_title_and_no_english_words(client: Client, settings: Any) -> None:
    settings.LOCAL_LLM_BASE_URL, settings.LOCAL_LLM_MODEL = "http://127.0.0.1:1234/v1", ""
    html = _page(client, "ar")
    assert re.search(r"<title>[^<]*المرشد الأكاديمي الافتراضي", html)
    body = _body(html)
    for arabic in (
        "جلسة جديدة",
        "الطالب والأدلة",
        "الأدلة المستخدمة",
        "النموذج المستخدم",
        "الرقم الجامعي",
        'placeholder="اختياري"',
        # A question to start with is put in the box: Arabic in Arabic mode.
        'data-va-example="ما مخاطر تخرج هذا الطالب؟',
    ):
        assert arabic in body, arabic
    read = " ".join(_Words(body.replace(settings.LOCAL_LLM_BASE_URL, "")).words)
    for known in LATIN:
        assert known in read, known
        read = read.replace(known, "")
    assert re.findall(r"[A-Za-z]{2,}", read) == []


def test_english_page_has_its_words_and_no_arabic(client: Client) -> None:
    html = _page(client, "en")
    assert re.search(r"<title>[^<]*Virtual Advisor", html)
    body = _body(html)
    for english in (
        "New session",
        "Student and evidence",
        "Evidence used",
        "Model in use",
        'placeholder="Optional"',
        'id="vaSend" aria-label="Send question"',
        "data-va-example=\"Explain this student's graduation risk using only verified "
        'credits and missing requirements.">Graduation risk</button>',
        'data-va-example="Find students with 90+ hours and CS323 passed.">Find students</button>',
    ):
        assert english in body, english
    assert not re.search(r"[؀-ۿ]", body)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_health_error_has_arabic_only_in_arabic_mode(
    client: Client, monkeypatch: pytest.MonkeyPatch, language: str
) -> None:
    _login(client, language=language)
    health = {
        "ok": False,
        "error_category": "LLMUnavailable",
        "error": "local is not reachable (ConnectionRefusedError).",
        "models": [],
    }
    monkeypatch.setattr("core.virtual_advisor_views.check_local_llm_health", lambda: dict(health))
    data = client.get("/ops/virtual-advisor/health/").json()
    assert data["error"] == health["error"]
    if language == "ar":
        assert data["error_display"] == "تعذّر الوصول إلى خادم النموذج المحلي"
        assert data["error_detail"] == "ConnectionRefusedError"
    else:
        assert "error_display" not in data
        assert "error_detail" not in data


@pytest.mark.parametrize("language", ["ar", "en"])
def test_chat_errors_have_arabic_only_in_arabic_mode(
    client: Client, monkeypatch: pytest.MonkeyPatch, language: str
) -> None:
    _login(client, language=language)
    url = "/ops/virtual-advisor/chat/"

    empty = client.post(url, data=json.dumps({"message": " "}), content_type="application/json")
    assert empty.status_code == 400
    assert empty.json()["error"] == "message is required"
    if language == "ar":
        assert empty.json()["error_display"] == "يُرجى كتابة السؤال."
    else:
        assert "error_display" not in empty.json()

    def unreachable(**_kwargs: object) -> dict:
        raise llm_backend.LLMUnavailable("local is not reachable (ConnectionRefusedError).")

    monkeypatch.setattr("core.virtual_advisor_views.answer_virtual_advisor", unreachable)
    down = client.post(url, data=json.dumps({"message": "hello"}), content_type="application/json")
    assert down.status_code == 503
    payload = down.json()
    assert payload["error"] == "local is not reachable (ConnectionRefusedError)."
    assert payload["source"] == "local_llm"
    if language == "ar":
        assert payload["error_display"] == "تعذّر الوصول إلى خادم النموذج المحلي"
        assert payload["error_detail"] == "ConnectionRefusedError"
    else:
        assert "error_display" not in payload
        assert "error_detail" not in payload


def test_every_message_the_views_write_has_arabic() -> None:
    source = VIEWS.read_text(encoding="utf-8")
    messages = set(re.findall(r'"error": "([^"]+)"', source))
    messages |= {f"{field} must be an integer" for field in ("student_id", "academic_year", "term")}
    assert messages
    assert sorted(m for m in messages if copy.view_error_display(m) is None) == []


def test_every_llm_error_class_has_arabic() -> None:
    def walk(cls: type) -> list[type]:
        return [cls, *(sub for child in cls.__subclasses__() for sub in walk(child))]

    # Every class in llm_backend has its own sentence; a subclass defined elsewhere
    # (e.g. llm_remote_privacy.UnverifiedIdentity) inherits its parent's.
    backend_names = {
        cls.__name__ for cls in walk(llm_backend.LLMError) if cls.__module__ == llm_backend.__name__
    }
    assert sorted(name for name in backend_names if name not in copy.LLM_ERRORS) == []
    mro = ["UnverifiedIdentity", *(c.__name__ for c in llm_backend.LLMPrivacyError.__mro__)]
    assert copy.llm_error_fields(mro, "x")["error_display"] == copy.LLM_ERRORS["LLMPrivacyError"]
    # A reason with no named cause falls back to the class name as the detail.
    assert copy.llm_error_fields(["LLMTimeout"], "local request timed out.") == {
        "error_display": copy.LLM_ERRORS["LLMTimeout"],
        "error_detail": "LLMTimeout",
    }
