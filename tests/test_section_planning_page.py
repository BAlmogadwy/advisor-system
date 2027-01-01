"""The Section Planning page as its view renders it, in English and in Arabic.

The markup the server writes (the scope form, labels, tabs, the status
line) is read with an HTML parser; what the page script draws is covered by
tests/frontend/section-planning.test.cjs, and the layout in Chromium by
tests/test_section_planning_browser.py.
"""

from __future__ import annotations

import pytest
from bs4 import BeautifulSoup
from django.contrib.auth.models import Group, User
from django.test import Client

from core.services.rbac import (
    ROLE_GENERAL_ADVISOR,
    ensure_role_groups,
    ensure_scope_schema,
    set_user_scope,
)

pytestmark = pytest.mark.django_db


def _page(client: Client, language: str) -> BeautifulSoup:
    ensure_role_groups()
    ensure_scope_schema()
    user, _ = User.objects.get_or_create(username="sp-page")
    user.groups.clear()
    user.groups.add(Group.objects.get(name=ROLE_GENERAL_ADVISOR))
    set_user_scope(user.id, advisor_id="", departments="")
    client.force_login(user)
    response = client.get("/section-planning/", HTTP_ACCEPT_LANGUAGE=language)
    assert response.status_code == 200
    soup = BeautifulSoup(response.content.decode("utf-8"), "html.parser")
    assert soup.html["lang"] == language
    return soup


@pytest.mark.parametrize("language", ["en", "ar"])
def test_scope_fields_are_a_form_whose_only_submit_is_generate(
    client: Client, language: str
) -> None:
    soup = _page(client, language)
    form = soup.find("form", id="spScopeForm")
    assert form is not None
    assert form.has_attr("novalidate"), "the page's own messages, not the browser's bubbles"
    fields = [field["id"] for field in form.find_all(["input", "select"])]
    assert fields == [
        "spProgram",
        "spSemester",
        "spYear",
        "spSectionM",
        "spSectionF",
        "spCapLocal4",
        "spCapLocalOther",
        "spCapExternal",
    ]
    buttons = {button.get("id", "info"): button["type"] for button in form.find_all("button")}
    assert buttons == {"info": "button", "spGenerate": "submit", "spReset": "button"}
    # Enter submits through the form's first submit button, which must be Generate;
    # the seat limits and their Save are never inside it.
    assert form.find(id="spAdvSaveDb") is None
    assert form.find(id="spAdvPanel") is None
    assert form.find(id="spMeetSaveDb") is None
    assert form.find(id="spMeetPanel") is None


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_section_is_a_required_choice_of_one_with_nothing_chosen(
    client: Client, language: str
) -> None:
    """One section per plan: Male (M) or Female (F), native radios, none checked."""
    soup = _page(client, language)
    group = soup.find(id="spSectionGroup")
    assert group.find_parent("form")["id"] == "spScopeForm"
    assert group["role"] == "radiogroup"
    assert group["aria-required"] == "true"
    assert soup.find(id=group["aria-labelledby"]).get_text(strip=True) == (
        "الطلاب" if language == "ar" else "Students"
    )
    message = soup.find(id=group["aria-describedby"])
    assert message.get("role") == "alert" and message.get_text(strip=True) == ""
    radios = group.find_all("input")
    assert [(r["type"], r["name"], r["value"]) for r in radios] == [
        ("radio", "spSection", "M"),
        ("radio", "spSection", "F"),
    ]
    assert not any(r.has_attr("checked") for r in radios), "nothing chosen on a first visit"
    # The group says it is required (aria-required). A native `required` on
    # the radios would make a browser report both as invalid on a first visit,
    # before any Generate: the error is the page's, and only after a try.
    assert not any(r.has_attr("required") or r.has_attr("aria-invalid") for r in radios)
    assert not group.has_attr("aria-invalid")
    labels = [soup.find("label", attrs={"for": r["id"]}).get_text(" ", strip=True) for r in radios]
    assert labels == (["طلاب", "طالبات"] if language == "ar" else ["Male", "Female"])
    # The old promise that both are planned, and summed, is gone from the page.
    text = soup.get_text(" ", strip=True)
    assert "M + F" not in text and "Total sections" not in text and "مجموع الشعب" not in text


@pytest.mark.parametrize("language", ["en", "ar"])
def test_every_field_has_its_label_and_the_page_its_own_rules(
    client: Client, language: str
) -> None:
    soup = _page(client, language)
    for field_id in (
        "spProgram",
        "spSemester",
        "spYear",
        "spCapLocal4",
        "spCapLocalOther",
        "spCapExternal",
        "spDeptFilter",
        "spAdvSearch",
    ):
        field = soup.find(id=field_id)
        label = soup.find("label", attrs={"for": field_id}) or field.find_parent("label")
        assert label is not None and label.get_text(strip=True), field_id
        # Each takes the room its place gives it, never the shared compact width.
        assert "form-control-compact" not in field.get("class", []), field_id
    for part in ("spScopeForm", "spPane"):
        assert soup.find(id=part).find_parent(class_="sp-page") is not None, part
    sheets = [link["href"] for link in soup.find_all("link", rel="stylesheet")]
    assert sum("page-section-planning" in href for href in sheets) == 1, sheets


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_term_is_one_of_three_and_opens_on_the_planning_term(
    client: Client, language: str
) -> None:
    soup = _page(client, language)
    terms = soup.find(id="spSemester").find_all("option")
    word = "الفصل" if language == "ar" else "Term"
    assert [(o["value"], o.get_text(strip=True)) for o in terms] == [
        (str(n), f"{word} {n}") for n in (1, 2, 3)
    ]
    response = client.get("/section-planning/", HTTP_ACCEPT_LANGUAGE=language)
    chosen = [option["value"] for option in terms if option.has_attr("selected")]
    assert chosen == [str(response.context["default_term"])]
    assert soup.find(id="spYear")["value"] == str(response.context["default_year"])


@pytest.mark.parametrize("language", ["en", "ar"])
def test_tabs_and_status_carry_their_names_states_and_roles(client: Client, language: str) -> None:
    soup = _page(client, language)
    tabs = soup.find(id="spTabs")
    assert tabs["role"] == "tablist" and tabs["aria-label"]
    for tab_id, panel_id, en, ar in (
        ("spTabCourses", "spCourses", "Courses", "المقررات"),
        ("spTabDepartments", "spDepartments", "Departments", "الأقسام"),
        ("spTabPrograms", "spMultiPrograms", "Programs", "البرامج"),
        ("spToggleAdv", "spAdvPanel", "Limits", "الحدود"),
        ("spToggleMeet", "spMeetPanel", "Weekly meetings", "اللقاءات الأسبوعية"),
    ):
        tab, panel = soup.find(id=tab_id), soup.find(id=panel_id)
        assert tab.find_parent(id="spTabs") is tabs, tab_id
        assert (tab.name, tab["type"], tab["role"]) == ("button", "button", "tab"), tab_id
        assert tab["aria-controls"] == panel_id
        assert tab.get_text(strip=True) == (ar if language == "ar" else en)
        assert (panel["role"], panel["aria-labelledby"]) == ("tabpanel", tab_id)
        first = tab_id == "spTabCourses"
        assert tab["aria-selected"] == str(first).lower(), tab_id
        assert panel.has_attr("hidden") is not first, panel_id
    # Only a plan has departments and programs.
    assert [tab["id"] for tab in tabs.find_all("button") if tab.has_attr("hidden")] == [
        "spTabDepartments",
        "spTabPrograms",
    ]
    status = soup.find(id="spStatus")
    assert status.get("role") == "status"
    assert status.get("aria-live") == "polite"
    # In the page from the start (empty), so its first message is read out.
    assert "d-none" not in status.get("class", [])
    assert status.get_text(strip=True) == ""


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_two_files_wait_for_a_plan(client: Client, language: str) -> None:
    soup = _page(client, language)
    for button_id, en, ar in (
        ("spExport", "Export", "تصدير"),
        ("spExportRosters", "Export rosters", "تصدير القوائم"),
    ):
        button = soup.find(id=button_id)
        assert button.has_attr("disabled"), button_id
        assert button.get_text(strip=True) == (ar if language == "ar" else en)
    nothing = soup.find(id="spNone")
    assert not nothing.has_attr("hidden") and soup.find(id="spResults")["class"][-1] == "d-none"
    assert nothing.get_text(strip=True) == (
        "لا توجد خطة بعد" if language == "ar" else "No plan yet"
    )


@pytest.mark.parametrize("language", ["en", "ar"])
def test_what_is_explained_stands_behind_its_sign_in_the_pages_language(
    client: Client, language: str
) -> None:
    """Each ⓘ of the page names words that are there, and that say what the page cannot show."""
    soup = _page(client, language)
    words = {
        "spProgramAbout": ("Left empty", "إذا تُرك الحقل"),
        "spSizesAbout": ("without a limit of its own", "ليس له حد خاص به"),
        "spAdvAbout": ("Nothing is saved until", "ولا يُحفظ شيء إلا بعد"),
        "spMeetNote": ("Saved scenarios keep their own", "تحتفظ السيناريوهات المحفوظة"),
    }
    for note_id, (en, ar) in words.items():
        sign = soup.find("button", class_="ux-info", attrs={"aria-describedby": note_id})
        assert sign is not None, note_id
        assert (ar if language == "ar" else en) in soup.find(id=note_id).get_text(" ", strip=True)
