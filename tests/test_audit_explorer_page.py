"""The log of actions on its page (core.audit_views, core.services.audit_page): what a record says in
words, the list the server filters and turns over, one record by itself, and the chain.

The records are made up, each sealed with the one before it as the site seals them.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.utils.html import strip_tags

from core import audit_views
from core.models import AuditLog
from core.services import dashboard_command_center
from core.services.audit import (
    _compute_entry_hash,
    _compute_legacy_entry_hash,
    validate_hash_chain,
)
from core.services.audit_page import by_day, code, in_words, role_in_words, status_in_words
from core.services.rbac import ROLE_GENERAL_ADVISOR, ensure_role_groups

pytestmark = pytest.mark.django_db

PAGE = "/audit-explorer/"


def record(
    stamp: str = "2026-12-31T09:15:04+00:00", *, seal: Any = _compute_entry_hash, **said: Any
) -> AuditLog:
    """One more record at the end of the chain. What is not a field is one of its details."""
    row = {
        "ts_utc": stamp,
        "actor_username": "sara",
        "actor_role": "head",
        "action": "training.view",
        "endpoint": "/ops/training/",
        "method": "GET",
        "status": "allow",
        "error_text": "",
    }
    row |= {name: said.pop(name) for name in list(said) if name in row}
    row["details_json"] = json.dumps(said, ensure_ascii=False)
    before = AuditLog.objects.order_by("-id").values_list("entry_hash", flat=True).first()
    sealed = {"prev_hash": before or "GENESIS"}
    return AuditLog.objects.create(**row, **sealed, entry_hash=seal(**row, **sealed))


def many(count: int, **said: Any) -> list[int]:
    """So many records, a minute apart: their numbers, the newest first."""
    made = [
        record(f"2026-12-30T{one // 60:02}:{one % 60:02}:00+00:00", **said).id
        for one in range(count)
    ]
    return made[::-1]


@pytest.fixture
def boss() -> Client:
    client = Client()
    client.force_login(User.objects.create_superuser("audit-boss", password="x"))
    return client


def words(client: Client, address: str = PAGE, language: str = "en") -> str:
    """The page as it reads, without the menu."""
    answer = client.get(address, HTTP_ACCEPT_LANGUAGE=language)
    assert answer.status_code == 200, address
    page = answer.content.decode()
    main = page[page.index("<main") : page.index("</main>")] if "<main" in page else page
    return " ".join(html.unescape(strip_tags(main)).split())


def listed(client: Client, address: str) -> list[int]:
    page = client.get(address).content.decode()
    return [int(one) for one in re.findall(r'data-ref="(\d+)"', page)]


def links(client: Client, address: str, part: str) -> list[str]:
    page = client.get(address).content.decode()
    inside = page[page.index(part) :]
    return [html.unescape(one) for one in re.findall(r'href="([^"]*)"', inside)]


def shown(**said: Any) -> dict[str, Any]:
    details = said.pop("details", {})
    row = {
        "id": 7,
        "ts_utc": "2026-12-31T22:30:05+00:00",
        "actor_username": "sara",
        "actor_role": "head",
        "action": "training.view",
        "endpoint": "/ops/training/",
        "method": "GET",
        "status": "allow",
        "details": details,
        "error_text": "",
        "prev_hash": "",
        "entry_hash": "",
    }
    return in_words({**row, **said}, arabic=said.pop("arabic", False))


# ── a record in words ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("status", "english", "arabic", "refused"),
    [
        ("success", "Success", "ناجح", False),
        ("allow", "Allowed", "مسموح", False),
        ("deny", "Refused", "مرفوض", True),
        ("error", "Error", "خطأ", True),
        ("critical", "Critical", "حرج", True),
        ("queued", "queued", "queued", False),
    ],
)
def test_a_state_in_words(status: str, english: str, arabic: str, refused: bool) -> None:
    assert status_in_words(status, arabic=False) == english
    assert status_in_words(status, arabic=True) == arabic
    assert shown(status=status)["refused"] is refused


@pytest.mark.parametrize(
    ("role", "english", "arabic"),
    [
        ("head", "Head of department", "رئيس القسم"),
        ("head+advisor", "Head of department, Advisor", "رئيس القسم، مرشد أكاديمي"),
        ("SUPER_ADMIN", "Super admin", "مدير النظام"),
        ("SYSTEM", "System", "النظام"),
        ("night-watch", "night-watch", "night-watch"),
        ("", "", ""),
    ],
)
def test_a_role_in_words(role: str, english: str, arabic: str) -> None:
    assert role_in_words(role, arabic=False) == english
    assert role_in_words(role, arabic=True) == arabic


def test_the_time_of_a_record_is_utc_and_so_is_its_day() -> None:
    """At that moment it is the next year already in Madinah."""
    said = shown()
    assert (said["weekday"], said["day"], said["clock"]) == (
        "Thursday 31 December 2026",
        "31 December 2026",
        "22:30:05",
    )
    assert shown(ts_utc="2027-01-01T01:30:05+03:00")["clock"] == "22:30:05"
    assert shown(ts_utc="long ago")["day"] == "long ago"


def test_what_the_row_of_a_record_says_of_its_details() -> None:
    assert shown(details={"actor_user": 3, "student_id": 4400001, "program": "AI"})["what"] == (
        "student 4400001"
    )
    assert shown(details={"reference": "TTR-2027-00049"})["what"] == "TTR-2027-00049"
    assert shown(details={"note": "a" * 41, "term": "1448/1"})["what"] == "term 1448/1"
    assert shown(details={"actor_user_id": 3, "reason_code": "NO_ROLE"})["what"] == ""


def test_the_details_of_a_record() -> None:
    said = shown(
        details={
            "reason_code": "PROGRAM_SCOPE_MISSING",
            "programs": ["AI", "CS"],
            "backup": {"ok": True, "size_bytes": 7},
            "changes": [{"from": "M1", "to": "م2"}],
            "nothing": "",
            "rows": 0,
        }
    )
    assert said["reason"] == "Program scope missing"
    assert said["facts"] == [
        ("programs", "AI, CS"),
        ("backup", "ok: true, size_bytes: 7"),
        ("changes", '[{"from": "M1", "to": "م2"}]'),
        ("rows", "0"),
    ]
    assert shown(details=["AI", "CS"])["facts"] == [("details", "AI, CS")]


def test_a_code_may_go_on_after_its_marks_and_is_never_markup() -> None:
    assert code("tw.placement_move") == "tw.<wbr>placement_<wbr>move"
    assert code("sara") == "sara"
    assert code("<b>.x") == "&lt;b&gt;.<wbr>x"


def test_the_days_keep_the_order_of_the_records() -> None:
    rows = [{"weekday": one, "id": n} for n, one in enumerate("aabba")]
    assert [(day["name"], len(day["records"])) for day in by_day(rows)] == [
        ("a", 2),
        ("b", 2),
        ("a", 1),
    ]


# ── the list ─────────────────────────────────────────────────────


def test_the_list_says_who_did_what_and_when(boss: Client) -> None:
    record(reference="TRN-2027-00007")
    record(actor_username="omar", actor_role="", action="access.refused", status="deny")
    for address in (PAGE, PAGE + "?view=timeline"):
        said = words(boss, address)
        assert "Thursday 31 December 2026" in said
        assert "09:15:04" in said
        assert "Head of department" in said
        assert "TRN-2027-00007" in said
        assert "Refused" in said
        arabic = words(boss, address, "ar")
        assert "رئيس القسم" in arabic
        assert "مرفوض" in arabic


@pytest.mark.parametrize(
    ("page", "pages", "said"),
    [
        (1, 1, [1]),
        (2, 3, [1, 2, 3]),
        (1, 4, [1, 0, 4]),
        (3, 20, [1, 0, 3, 0, 20]),
        (20, 20, [1, 0, 20]),
    ],
)
def test_the_numbers_of_the_pages(page: int, pages: int, said: list[int]) -> None:
    assert audit_views._numbers(page, pages) == said


def test_the_pages_keep_what_was_asked(boss: Client) -> None:
    made = many(60)
    many(3, actor_username="omar")
    asked = PAGE + "?user=sara&size=25"
    assert listed(boss, asked) == made[:25]
    assert listed(boss, asked + "&page=2") == made[25:50]
    assert listed(boss, asked + "&page=3") == made[50:]
    assert listed(boss, asked + "&page=99") == made[50:], "the last page there is"
    assert "26–50 of 60" in words(boss, asked + "&page=2")
    assert links(boss, asked + "&page=2", 'id="auditPages"')[:5] == [
        "?user=sara&size=25",
        "?user=sara&size=25",
        "?user=sara&size=25&page=2",
        "?user=sara&size=25&page=3",
        "?user=sara&size=25&page=3",
    ]
    # Another choice begins at the first page; the other view stays at the same one.
    assert "?size=25" in links(boss, asked + "&page=2", 'id="auditFind"')
    assert "?user=sara&size=25&view=timeline&page=2" in links(
        boss, asked + "&page=2", 'class="ux-seg audit-view"'
    )


def test_the_newest_so_many_are_read(boss: Client) -> None:
    made = many(30)
    assert listed(boss, PAGE + "?limit=27&size=25") == made[:25]
    said = words(boss, PAGE + "?limit=27&size=25&page=2")
    assert "26–27 of the newest 27" in said
    assert listed(boss, PAGE + "?size=7&limit=x") == made, "a size or a number nobody offers"
    assert "30 records" in words(boss)


def test_the_filters(boss: Client) -> None:
    early = record("2026-12-01T08:00:00+00:00")
    refused = record("2026-12-20T08:00:00+00:00", status="deny", action="access.refused")
    late = record("2026-12-30T08:00:00+00:00", actor_username="omar")
    assert listed(boss, PAGE) == [late.id, refused.id, early.id]
    assert listed(boss, PAGE + "?user=omar") == [late.id]
    assert listed(boss, PAGE + "?status=deny") == [refused.id]
    assert listed(boss, PAGE + "?action=training.view") == [late.id, early.id]
    assert listed(boss, PAGE + "?from=2026-12-10T00:00&to=2026-12-25T00:00") == [refused.id]
    nothing = words(boss, PAGE + "?user=nobody")
    assert "No records found" in nothing
    assert "Clear the filters" in nothing


def test_what_is_set_stands_over_the_list_and_can_be_taken_off(boss: Client) -> None:
    record()
    address = PAGE + "?user=sara&from=2026-12-10T08:30&size=100"
    assert "From 10 December 2026 08:30 UTC" in words(boss, address)
    assert links(boss, address, 'id="auditTimes"')[0] == "?user=sara&size=100"
    page = boss.get(address).content.decode()
    clear = re.search(r'<a class="btn btn-ghost audit-clear" href="([^"]*)"', page)
    assert clear and html.unescape(clear[1]) == "?size=100"
    assert "audit-clear" not in boss.get(PAGE + "?size=100").content.decode()
    # A time nobody can read is shown as it was written, and a state nobody knows stays chosen.
    odd = boss.get(PAGE + "?from=soon&status=queued").content.decode()
    assert "From soon UTC" in " ".join(strip_tags(odd).split())
    assert '<option value="queued" selected>queued</option>' in odd


def test_the_file_takes_the_same_records(boss: Client) -> None:
    record(actor_username="omar")
    mine = record()
    page = boss.get(PAGE + "?user=sara&view=timeline&size=25").content.decode()
    address = re.search(r'id="auditExport" href="([^"]*)"', page)
    assert address
    assert html.unescape(address[1]) == "/ops/audit/export.csv?user=sara&limit=200"
    rows = boss.get(html.unescape(address[1])).content.decode("utf-8-sig").splitlines()
    assert [one.split(",")[0] for one in rows[1:]] == [str(mine.id)]


# ── one record ───────────────────────────────────────────────────


def test_one_record_by_itself_and_beside_the_list(boss: Client) -> None:
    record()
    one = record(student_id=4400001, error_text="No such section", method="POST")
    (address,) = {
        at
        for at in links(boss, PAGE + "?user=sara&page=1", 'id="auditTable"')
        if f"={one.id}" in at
    }
    assert address == f"?user=sara&record={one.id}"
    page = boss.get(PAGE + address).content.decode()
    said = words(boss, PAGE + address)
    for word in (f"Record {one.id}", "POST /ops/training/", "4400001", "No such section"):
        assert word in said, word
    assert one.entry_hash in said
    assert one.prev_hash in said
    back = re.search(r'class="ph-back" href="([^"]*)"', page)
    assert back and html.unescape(back[1]) == "?user=sara"
    part = boss.get(PAGE + address + "&beside=1").content.decode()
    assert "data-beside-part" in part
    assert "<html" not in part
    assert one.entry_hash in part


def test_a_record_that_is_not_there(boss: Client) -> None:
    for number in ("999999", "-4", "9" * 30):
        assert boss.get(f"{PAGE}?record={number}").status_code == 404, number
    assert boss.get(PAGE + "?record=x").status_code == 200, "no number: the list"


def test_the_log_is_for_the_administrator_of_the_site() -> None:
    one = record()
    ensure_role_groups()
    user = User.objects.create_user("audit-general", password="x")
    user.groups.add(Group.objects.get(name=ROLE_GENERAL_ADVISOR))
    other = Client()
    other.force_login(user)
    for address in (PAGE, f"{PAGE}?record={one.id}", f"{PAGE}?record={one.id}&beside=1"):
        answer = other.get(address)
        assert answer.status_code == 403, address
        assert one.entry_hash not in answer.content.decode()


# ── the chain ────────────────────────────────────────────────────


def whole(client: Client, address: str = PAGE, language: str = "en") -> str:
    """All the words of the page: what stands behind a sign is over the list."""
    page = client.get(address, HTTP_ACCEPT_LANGUAGE=language).content.decode()
    return " ".join(html.unescape(strip_tags(page)).split())


def test_a_whole_chain(boss: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    many(3)
    for most in (2000, 3):
        monkeypatch.setattr(audit_views, "CHECKED", most)
        said = whole(boss)
        assert "Chain unbroken, 3 records" in said
        assert "All 3 records were checked." in said
        assert "فُحصت كل السجلات، وعددها 3." in whole(boss, language="ar")
    monkeypatch.setattr(audit_views, "CHECKED", 2)
    said = whole(boss)
    assert "Chain unbroken, 2 records" in said
    assert "Only the newest 2 records were checked." in said
    assert "فُحصت أحدث السجلات فقط، وعددها 2." in whole(boss, language="ar")


def test_the_newest_records_are_the_ones_checked(
    boss: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    newest, *_, oldest = many(6)
    monkeypatch.setattr(audit_views, "CHECKED", 3)
    AuditLog.objects.filter(pk=oldest).update(actor_username="nobody")
    assert "Only the newest 3 records were checked." in whole(boss)
    AuditLog.objects.filter(pk=newest).update(actor_username="nobody")
    assert f"These do not fit: {newest}" in words(boss)
    data = boss.get("/ops/audit/explorer/").json()["chain"]
    assert (data["ok"], data["checked"], data["invalid_ids"]) == (False, 3, [newest])


def test_the_first_of_them_is_checked_against_the_one_before_it() -> None:
    made = many(6)
    AuditLog.objects.filter(pk=made[3]).delete()
    assert validate_hash_chain(limit=3)["invalid_ids"] == [made[2]]
    after = validate_hash_chain(limit=2)
    assert (after["ok"], after["checked"], after["part"]) == (True, 2, True)


def test_the_check_asks_once_and_writes_nothing(django_assert_num_queries: Any) -> None:
    many(5)
    before = list(AuditLog.objects.order_by("id").values())
    with django_assert_num_queries(1) as asked:
        validate_hash_chain(limit=3)
    assert asked.captured_queries[0]["sql"].startswith("SELECT")
    assert list(AuditLog.objects.order_by("id").values()) == before


def test_the_old_seal_counts_among_the_oldest_records_alone() -> None:
    """It needs no key, so whoever can write to the table can make one."""
    for _ in range(3):
        record(seal=_compute_legacy_entry_hash)
    last = [record().id for _ in range(2)][-1]
    for limit, old in ((9, 3), (5, 3), (4, 2), (3, 1), (2, 0)):
        chain = validate_hash_chain(limit=limit)
        assert (chain["ok"], chain["legacy_count"], chain["hmac_count"]) == (True, old, 2), limit
    forged = record(seal=_compute_legacy_entry_hash).id
    for limit in (9, 2, 1):
        assert validate_hash_chain(limit=limit)["invalid_ids"] == [forged], limit
    AuditLog.objects.filter(pk=last).update(actor_username="nobody")
    assert validate_hash_chain(limit=1)["invalid_ids"] == [forged]
    # Nor does it count where more of them follow than are checked.
    more = [record(seal=_compute_legacy_entry_hash).id for _ in range(3)]
    assert validate_hash_chain(limit=2)["invalid_ids"] == more[1:]


def test_the_first_page_says_which_records_were_checked(
    boss: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    many(3)
    said = whole(boss, "/")
    assert "No entry was changed after it was written. 3 HMAC entries, 0 older ones." in said
    assert "لم يتغير أي سجل بعد كتابته. سجلات HMAC: 3،" in whole(boss, "/", "ar")
    two = lambda limit: validate_hash_chain(limit=2)  # noqa: E731
    monkeypatch.setattr(dashboard_command_center, "validate_hash_chain", two)
    said = whole(boss, "/")
    assert "None of the newest entries was changed after it was written. 2 HMAC entries" in said
    assert "لم يتغير أي سجل من أحدث السجلات بعد كتابته. سجلات HMAC: 2،" in whole(boss, "/", "ar")


def test_a_broken_chain_names_the_records_that_do_not_fit(boss: Client) -> None:
    *_, changed, _first = many(5)
    AuditLog.objects.filter(pk=changed).update(actor_username="nobody")
    address = PAGE + "?user=sara"
    page = boss.get(address).content.decode()
    said = words(boss, address)
    assert "The chain is broken." in said
    assert "Chain unbroken" not in " ".join(strip_tags(page).split())
    assert f"These do not fit: {changed}" in said
    assert links(boss, address, 'data-tone="critical"')[0] == f"?user=sara&record={changed}"
    assert "السلسلة منقطعة." in words(boss, address, "ar")


def test_a_record_that_was_removed_is_missed_at_the_next_one(boss: Client) -> None:
    made = many(14)
    AuditLog.objects.filter(pk=made[7]).delete()
    assert f"These do not fit: {made[6]}" in words(boss)
    AuditLog.objects.filter(pk__in=made[:12]).update(entry_hash="0" * 64)
    said = words(boss)
    assert said.count("…") == 1, "ten are named, and that there are more"
