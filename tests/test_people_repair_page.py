"""The page of one person's names: who gets there, what it shows and what a yes does.

What the two repairs do to the records is in test_people_repair.py.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from core.models import AcademicAdvisor, AuditLog, Person, UserScope
from core.services import people_names
from tests.access_kit import department, keep_superuser, person, role
from tests.test_people_repair import account, advisor, entry, everything, students, teacher

pytestmark = pytest.mark.django_db

OWN = "a-Password-only-for-tests-7"
RASHED, RASHED_PLAIN = "أحمد فهد الراشد", "احمد فهد الراشد"


@pytest.fixture(autouse=True)
def _on(settings):
    settings.ACCESS_ROLES_ENABLED = True
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def boss() -> Client:
    """The superuser's browser; their password is OWN."""
    user = keep_superuser()
    user.set_password(OWN)
    user.save()
    client = Client()
    client.force_login(user)
    return client


def post(client: Client, name: str, one: int, body: Any, **headers: str):
    url = reverse(f"person_{name}", args=[one])
    return client.post(url, json.dumps(body), content_type="application/json", **headers)


def told(client: Client, name: str, one: int, body: dict[str, Any], **headers: str) -> dict:
    answer = post(client, name, one, body, **headers)
    assert answer.status_code == 200, answer.content
    return answer.json()


def records(rows: dict[str, Any]) -> dict[str, Any]:
    """Without the two tables that note a refusal and count a wrong password."""
    notes = ("core.AuditLog", "core.RateLimitBucket")
    return {table: found for table, found in rows.items() if table not in notes}


def page_data(client: Client, one: Person) -> dict[str, Any]:
    page = client.get(reverse("person_names", args=[one.pk])).content.decode()
    found = re.search(r'<script id="pnData" type="application/json">(.*?)</script>', page, re.S)
    assert found
    return json.loads(found[1])


# ── Who gets there ───────────────────────────────────────────────


def test_only_a_superuser_reaches_the_names(boss):
    one, two = advisor("7", RASHED), advisor("9", RASHED_PLAIN)
    bodies = {"search": {"text": "7"}, "same": {"other": two.pk}, "apart": {"names": {}}}
    head = Client()
    head.force_login(person("head", role("head", department("CS"))))
    before = records(everything())
    for client, status in ((head, 403), (Client(), 401)):
        assert client.get(reverse("person_names", args=[one.pk])).status_code == status
        for name, body in bodies.items():
            assert post(client, name, one.pk, body).status_code == status, name
    assert records(everything()) == before


def test_the_page_is_closed_while_the_older_roles_decide(settings, boss):
    one, two = advisor("7", RASHED), advisor("9", RASHED_PLAIN)
    settings.ACCESS_ROLES_ENABLED = False
    assert boss.get(reverse("person_names", args=[one.pk])).status_code == 302
    assert post(boss, "same", one.pk, {"other": two.pk}).status_code == 409


def test_nobody_has_an_unknown_or_an_impossible_number(boss):
    one = advisor("7", RASHED)
    for number in (one.pk + 100, 2**63, 10**30, 0):
        assert boss.get(reverse("person_names", args=[number])).status_code == 404
        assert post(boss, "same", number, {"other": one.pk}).status_code == 404
        assert post(boss, "search", number, {"text": "7"}).status_code in (200, 404)
    for other in (2**63, "7", None, True, 1.5, 0, -1):
        assert post(boss, "same", one.pk, {"other": other}).status_code == 400, other


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        {"names": []},
        {"names": {"x": "somewhere"}},
        {"names": {"x": 1}},
        {"names": {}, "seen": 5},
        {"names": {str(one): "goes" for one in range(201)}},
    ],
)
def test_a_broken_request_to_take_an_entry_apart_changes_nothing(boss, body):
    one = advisor("7", RASHED)
    teacher(RASHED, of=one)
    before = everything()
    assert post(boss, "apart", one.pk, body).status_code == 400
    assert everything() == before


# ── What the page shows ──────────────────────────────────────────


def test_the_page_tells_what_the_person_is_and_every_name(boss):
    one = advisor("7", RASHED)
    students("7", 2)
    people_names.add_spelling(one, "Ahmad Rashed", source="college_page", by="the-superuser")
    account("ahmad", role("advisor"), link="7", of=one)
    page = boss.get(reverse("person_names", args=[one.pk])).content.decode()
    for said in (RASHED, "Advisor no. 7", "2 students", "ahmad", "Student portal"):
        assert said in page
    assert re.search(r"College page\s*<span class=\"pp-by\">agreed by\s*<bdi>the-superuser", page)
    # One record alone cannot be two people.
    assert 'id="pnApart"' not in page
    # The way to the roles, and back from there.
    roles = reverse("person_page", args=[one.user_id])
    assert f'href="{roles}"' in page
    assert f'href="{reverse("person_names", args=[one.pk])}"' in boss.get(roles).content.decode()


def test_a_person_without_an_account_is_opened_from_the_list(boss):
    one = teacher(RASHED)
    page = boss.get(f"{reverse('user_management_page')}?state=person").content.decode()
    assert f'href="{reverse("person_names", args=[one.pk])}"' in page


def test_a_nearly_equal_name_is_offered_at_once(boss):
    one, two = advisor("7", RASHED), teacher(RASHED_PLAIN, "M1")
    entry("Somebody Else")
    assert page_data(boss, one)["alike"] == [
        {"id": two.pk, "name": RASHED_PLAIN, "is": ["Teacher (1 section)"]}
    ]


def test_two_records_can_be_two_people(boss):
    one = advisor("7", RASHED)
    teacher(RASHED, of=one)
    people_names.add_spelling(one, RASHED_PLAIN, source="college_page")
    people_names.add_spelling(one, "A. Rashed", source="portal")
    page = boss.get(reverse("person_names", args=[one.pk])).content.decode()
    choices = re.search(r'<select id="pnPart".*?</select>', page, re.S)
    assert choices
    assert re.findall(r'value="(\w+)">([^<]+)<', choices[0]) == [
        ("teacher", "Teacher (0 sections)")
    ]
    # The name on both records is of both; any other goes by where it came from.
    key = people_names.name_key
    begins = {key(RASHED): "both", key(RASHED_PLAIN): "goes", key("A. Rashed"): "stays"}
    assert page_data(boss, one)["begins"] == {"teacher": begins}


def test_the_search_finds_by_name_username_and_number(boss):
    one = advisor("7", RASHED)
    account("the.other", of=(two := advisor("77", "Omar Beta")))
    people_names.add_spelling(two, "عمر البيتا", source="college_page")

    def found(text: str) -> list[int]:
        return [each["id"] for each in told(boss, "search", one.pk, {"text": text})["people"]]

    for text in ("omar", "OMAR beta", "عمر بيتا", "عُمر", "other", "77", " 77 "):
        assert found(text) == [two.pk], text
    # Not the open one, not by a part of a number, and nothing for nothing.
    for text in (RASHED, "7", "", "   ", "nobody"):
        assert found(text) == [], text
    assert post(boss, "search", one.pk, {"text": 7}).status_code == 400


def test_a_search_that_finds_too_many_says_so(boss):
    one = entry(RASHED)
    for number in range(21):
        entry(f"Same Beta {number:02}")
    answer = told(boss, "search", one.pk, {"text": "beta"})
    assert (len(answer["people"]), answer["more"]) == (20, True)
    answer = told(boss, "search", one.pk, {"text": "beta 07"})
    assert (len(answer["people"]), answer["more"]) == (1, False)


# ── The same person ──────────────────────────────────────────────


def test_the_two_become_one_after_a_preview_and_a_yes(boss):
    one, two = advisor("7", RASHED), advisor("9", RASHED_PLAIN)
    students("9", 3)
    before = everything()
    preview = told(boss, "same", one.pk, {"other": two.pk})
    assert everything() == before
    assert any("students: 3" in line for line in preview["lines"])
    assert preview["warnings"] == ["This cannot be taken back."]
    assert (preview["accounts"], preview["needs_password"]) == ([], False)
    done = told(boss, "same", one.pk, {"other": two.pk, "seen": preview["seen"]})
    assert AcademicAdvisor.objects.get().pk == "7"
    assert Person.objects.get().pk == one.pk
    row = AuditLog.objects.get(action="people.same")
    assert (row.actor_username, row.method) == ("the-superuser", "POST")
    assert b"The two entries are one person now." in boss.get(done["url"]).content


def test_a_yes_to_an_older_preview_is_refused(boss):
    one, two = advisor("7", RASHED), advisor("9", RASHED_PLAIN)
    seen = told(boss, "same", one.pk, {"other": two.pk})["seen"]
    students("9", 1)
    before = everything()
    answer = post(boss, "same", one.pk, {"other": two.pk, "seen": seen})
    assert (answer.status_code, answer.json()["code"]) == (409, "CHANGED_MEANWHILE")
    assert everything() == before


def test_the_account_that_stays_is_chosen_and_a_superusers_needs_the_password(boss):
    one, two = advisor("7", RASHED), teacher(RASHED_PLAIN)
    first = account("first", role("advisor"), role("superuser"), link="7", of=one)
    second = account("second", role("head", department("CS")), of=two)
    preview = told(boss, "same", one.pk, {"other": two.pk})
    assert preview["account"] == first.pk
    assert [(each["id"], each["username"]) for each in preview["accounts"]] == [
        (first.pk, "first"),
        (second.pk, "second"),
    ]
    assert preview["accounts"][1]["roles"] == ["Head of department: CS department"]
    assert not preview["needs_password"]
    body = {"other": two.pk, "account": second.pk}
    preview = told(boss, "same", one.pk, body)
    assert (preview["account"], preview["needs_password"]) == (second.pk, True)
    body["seen"] = preview["seen"]
    before = records(everything())
    for password, code in (("", "PASSWORD_NEEDED"), ("wrong", "PASSWORD_WRONG")):
        answer = post(boss, "same", one.pk, {**body, "password": password})
        assert answer.json()["code"] == code
    assert records(everything()) == before
    told(boss, "same", one.pk, {**body, "password": OWN})
    assert not User.objects.get(pk=first.pk).is_active
    assert Person.objects.get().user_id == second.pk
    assert UserScope.objects.get(user=second).advisor_id == "7"
    for wrong in ("5", 0, 2**63, True):
        assert post(boss, "same", one.pk, {**body, "account": wrong}).status_code == 400


# ── Two people ───────────────────────────────────────────────────


def test_one_entry_becomes_two_after_a_preview_and_a_yes(boss):
    one = advisor("7", RASHED)
    teacher(RASHED, "M1", of=one)
    people_names.add_spelling(one, RASHED_PLAIN, source="portal")
    names = {people_names.name_key(RASHED_PLAIN): "goes"}
    before = everything()
    preview = told(boss, "apart", one.pk, {"part": "teacher", "names": names})
    assert everything() == before
    assert (preview["accounts"], preview["needs_password"]) == ([], False)
    body = {"part": "teacher", "names": names, "seen": preview["seen"]}
    done = told(boss, "apart", one.pk, body)
    made = Person.objects.exclude(pk=one.pk).get()
    assert sorted(made.names.values_list("spelling", flat=True)) == sorted([RASHED, RASHED_PLAIN])
    page = boss.get(done["url"]).content.decode()
    assert f'<a href="{reverse("person_names", args=[made.pk])}"><bdi>{RASHED}</bdi></a>' in page
    # An entry that was taken apart is whole again: the same yes finds nothing to do.
    answer = post(boss, "apart", one.pk, body)
    assert (answer.status_code, answer.json()["code"]) == (409, "NOT_TWO")


def test_a_wrong_number_in_the_address_shows_no_result(boss):
    one = advisor("7", RASHED)
    for made in ("x", "", "-1", "9" * 40, str(2**63), "²"):
        page = boss.get(f"{reverse('person_names', args=[one.pk])}?made={made}")
        assert page.status_code == 200
        assert b"Taken apart" not in page.content


def test_the_answers_come_in_the_readers_language(boss):
    one, two = advisor("7", RASHED), advisor("9", RASHED_PLAIN)
    preview = told(boss, "same", one.pk, {"other": two.pk}, HTTP_ACCEPT_LANGUAGE="ar")
    assert preview["warnings"] == ["لا يمكن التراجع عن هذا."]
    assert not re.search(r"[A-Za-z]", " ".join(preview["lines"]))
    page = boss.get(reverse("person_names", args=[one.pk]), HTTP_ACCEPT_LANGUAGE="ar")
    assert "هل للشخص نفسه سجل آخر؟" in page.content.decode()
