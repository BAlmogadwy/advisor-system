"""Setting up training letters: from an untouched department to one whose students can ask.

The forms are sent as the page shows them. Nobody may have to type what the app already knows.
"""

from __future__ import annotations

import io
import re
from datetime import date

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from core.models import (
    AuditLog,
    Department,
    DepartmentExtension,
    DepartmentPaper,
    DepartmentSignature,
    OfficialLetter,
    ServiceRequest,
    Student,
)
from core.services.extensions import letters, signatures, switches
from core.services.training import service, setup
from tests import access_kit
from tests import training_kit as kit

pytestmark = pytest.mark.django_db

SERVICES = "/ops/extensions/"
SETTINGS = "/ops/extensions/training/aids/"


@pytest.fixture(autouse=True)
def _site(settings):
    settings.EXTENSIONS_ENABLED = True
    settings.ACCESS_ROLES_ENABLED = True


def dean(username: str = "dean"):
    return access_kit.person(username, access_kit.role("vice_dean", access_kit.college()))


def where(part: str) -> str:
    return f"{SETTINGS}save/{part}/"


def save(client, part: str, **typed):
    """Press Save under one part, with what the page shows and what is typed over it."""
    shown = kit.form_on(client.get(SETTINGS), where(part))
    return client.post(where(part), {**shown, **typed})


def files(**given: bytes) -> dict[str, SimpleUploadedFile]:
    return {name: SimpleUploadedFile(f"{name}.png", content) for name, content in given.items()}


def row() -> DepartmentExtension:
    return switches.row_of(setup.KEY, kit.department())


def steps(answer) -> dict[str, bool]:
    """The parts that have to be done, and whether each one is."""
    page = answer.content.decode()
    found = re.findall(r'<li( data-done)?><a href="#(\w+)">', page)
    return {part: bool(done) for done, part in found}


def said_above(answer) -> str:
    """The part of the page that "Saved." stands above, or nothing where it stands at the top."""
    after = answer.content.decode().split('id="extNotice"', 1)[1].split("</div></div>", 1)[1]
    found = re.match(r'\s*<(?:section|details) class="side-sec[^"]*" id="(\w+)"', after)
    return found[1] if found else ""


# ── From nothing to on ──────────────────────────────────────────


def test_a_department_is_set_up_with_hardly_any_typing():
    kit.plans()
    head = kit.client(kit.head())
    services = head.get(SERVICES)
    said = kit.words(services, "training-aids")
    for step in (
        "Choose the summer and its dates",
        "Confirm the conditions of each programme",
        "Confirm the text of the letter",
        "Add the signature and the stamp",
    ):
        assert step in said, step
    assert 'data-on="false"' in services.content.decode() and "Switch on" not in said

    page = head.get(SETTINGS)
    assert steps(page) == dict.fromkeys(("dates", "rules", "text", "signature"), False)
    assert head.get(f"{SETTINGS}letter/")["Content-Type"] == "image/png"

    # Each press saves what stands there, and leads to the next part that is not done.
    for part, then in (("dates", "rules"), ("rules", "text"), ("text", "signature")):
        assert save(head, part)["Location"] == f"{SETTINGS}#extNotice"
        assert said_above(head.get(SETTINGS)) == then
    assert steps(head.get(SETTINGS)) == {
        "dates": True,
        "rules": True,
        "text": True,
        "signature": False,
    }
    page = head.get(SETTINGS)
    shown = kit.form_on(page, where("signature"))
    assert shown["starts_on"] == kit.day().isoformat() and shown["title"] == "رئيس القسم"
    assert shown["ends_on"] == kit.form_on(page, where("dates"))["valid_until"]
    answer = save(
        head,
        "signature",
        name="د. مثال المثال",
        **files(signature=kit.picture(shadow=True), stamp=kit.picture(500, 500)),
    )
    # After the last one that is the top of the page, where the way to the switch stands.
    assert answer["Location"] == SETTINGS
    page = head.get(SETTINGS)
    assert "Saved." in kit.words(page, "extNotice") and all(steps(page).values())
    assert said_above(page) == ""
    assert f"{SERVICES}#training-aids" in page.content.decode()

    # Now it can be switched on, and the page says for whom.
    services = head.get(SERVICES)
    assert "Students of AI, DS will see it at once." in kit.words(services)
    switch = reverse("extension_switch", args=["training", "aids"])
    answer = head.post(switch, kit.form_on(services, switch))
    assert answer["Location"] == f"{SERVICES}#training-aids"
    services = head.get(SERVICES)
    assert "It is on now." in kit.words(services, "extNotice")
    assert 'data-on="true"' in services.content.decode() and row().switched_by_username == "head"

    kit.student()
    assert kit.student_client().get("/student/training/").status_code == 200


@pytest.mark.parametrize("language", ["en", "ar"])
def test_every_page_is_whole_before_anything_is_saved(language):
    """What a student sees may be the first thing that a head opens."""
    kit.plans()
    head = kit.client(kit.head(), language)
    for address in (SERVICES, SETTINGS, f"{SETTINGS}as-student/"):
        assert "{" not in kit.words(head.get(address)), address
    closes = kit.form_on(head.get(SETTINGS), where("dates"))["closes_on"]
    assert closes in kit.part(head.get(f"{SETTINGS}as-student/"), "trainingWindow")


@pytest.mark.parametrize("on", [True, False])
def test_a_later_change_is_told_at_its_own_part(on):
    head = kit.client(kit.ready(on=on))
    for press, part, typed in (
        ("text", "text", {}),
        ("work", "work", {"note": "A note"}),
        ("paper", "paper", files(paper=kit.paper())),
        ("paper-end", "paper", {}),
        ("signature-end", "signature", {}),
    ):
        answer = save(head, press, **typed)
        assert answer["Location"] == f"{SETTINGS}#extNotice", press
        page = head.get(SETTINGS)
        assert "Saved." in kit.words(page, "extNotice") and said_above(page) == part, press
    assert 'id="extNotice"' not in head.get(SETTINGS).content.decode(), "it is read once"


def test_a_refusal_is_told_where_the_last_save_was_not_read_yet():
    head = kit.client(kit.ready())
    older = kit.form_on(head.get(SETTINGS), where("text"))
    save(head, "dates")
    answer = head.post(where("text"), older)
    assert "This changed while the page was open" in kit.words(answer, "extProblem")
    assert 'id="extNotice"' not in answer.content.decode()


def test_the_plans_fill_in_the_conditions():
    kit.plans()
    page = kit.client(kit.head()).get(SETTINGS)
    shown = kit.form_on(page, where("rules"))
    assert {name: shown[name] for name in shown if name.startswith("DS-")} == {
        "DS-offered": "1",
        "DS-course": "DS490",
        "DS-hours": "100",
        "DS-needed": "DS331",
        "DS-training_hours": "150",
        "DS-weeks": "8",
        "DS-fields": "",
    }
    # The new plans train later: they are there, and not offered.
    assert "AI2-offered" not in shown and shown["AI2-course"] == "AI492"


# ── The switch ──────────────────────────────────────────────────


def test_it_cannot_be_on_while_something_is_missing():
    head = kit.client(kit.ready(on=False))
    signatures.end(kit.actor(kit.User.objects.get(username="head")), kit.department())
    switch = reverse("extension_switch", args=["training", "aids"])
    answer = head.post(switch, {"on": "1", "version": row().version})
    assert answer.status_code == 302 and not row().is_on
    assert "Something is still missing." in kit.words(head.get(SERVICES), "extNotice")


def test_each_department_says_what_is_left_and_how_many_wait():
    kit.ready()
    kit.student()
    kit.send()
    kit.send(**kit.named())
    page = kit.client(dean()).get(SERVICES)
    mine, other = kit.words(page, "training-aids"), kit.words(page, "training-cs")
    assert "Ready" in mine and "Waiting requests: 2" in mine
    assert "4 things left" in other and "Waiting requests" not in other
    # An answer takes it off the number, whoever gave it.
    case = ServiceRequest.objects.order_by("pk").first()
    service.approve(
        kit.actor(User.objects.get(username="head")),
        case.reference,
        case.version,
        looked_up=False,
        site=kit.SITE,
    )
    page = kit.client(User.objects.get(username="dean")).get(SERVICES)
    assert "Waiting requests: 1" in kit.words(page, "training-aids")


def test_an_older_page_switches_nothing():
    head = kit.client(kit.ready())
    switch = reverse("extension_switch", args=["training", "aids"])
    for version in (str(row().version - 1), "", "x", "9" * 30):
        assert head.post(switch, {"on": "0", "version": version}).status_code == 302
        assert "This changed while the page was open" in kit.words(head.get(SERVICES), "extNotice")
    assert row().is_on
    head.post(switch, {"on": "0", "version": row().version})
    assert not row().is_on
    services = head.get(SERVICES)
    assert "It is off now." in kit.words(services, "extNotice")
    assert "Switched off" in kit.words(services, "training-aids")


def test_off_stops_new_requests_and_loses_none():
    head = kit.client(kit.ready())
    kit.student()
    case = kit.send()
    head.post(
        reverse("extension_switch", args=["training", "aids"]),
        {"on": "0", "version": row().version},
    )
    assert ServiceRequest.objects.get().status == "WAITING"
    page = kit.student_client().get("/student/training/").content.decode()
    assert case.reference in page and 'id="trainingForm-new"' not in page
    answer = head.post(
        reverse("training_request_action", args=[case.reference]),
        {"action": "approve", "version": case.version},
    )
    assert answer.status_code == 302 and OfficialLetter.objects.count() == 1


# ── Who may do what ─────────────────────────────────────────────


def test_a_vice_dean_switches_and_changes_nothing_else():
    kit.ready(on=False)
    client = kit.client(dean())
    services = client.get(SERVICES)
    page = services.content.decode()
    # Every department of the college stands there, each with its own state.
    assert len(re.findall(r'<tr role="row" id="training-\w+"', page)) == 5
    assert SETTINGS + '"' not in page and f"{SETTINGS}#" not in page
    assert client.get(SETTINGS).status_code == 403
    before = row().setup
    for part in (
        "dates",
        "rules",
        "text",
        "work",
        "signature",
        "signature-end",
        "paper",
        "paper-end",
    ):
        assert client.post(where(part), {"version": row().version}).status_code == 403, part
    assert client.post(f"{SETTINGS}draft/", kit.text()).status_code == 403
    assert row().setup == before and DepartmentSignature.objects.filter(ended_at=None).exists()

    switch = reverse("extension_switch", args=["training", "aids"])
    client.post(switch, kit.form_on(services, switch))
    assert row().is_on and row().switched_by_username == "dean"


def test_a_vice_dean_who_is_a_head_elsewhere_sets_up_that_department_only():
    """Two roles are not one wide role."""
    kit.ready()
    both = access_kit.person(
        "both",
        access_kit.role("vice_dean", access_kit.college()),
        access_kit.role("head", access_kit.department("CS")),
    )
    client, before = kit.client(both), row()
    own = SETTINGS.replace("aids", "cs")
    assert client.post(f"{own}save/work/", {"version": "0"})["Location"].startswith(own)
    assert client.get(SETTINGS).status_code == 403
    for part in ("dates", "work", "signature-end", "paper-end"):
        assert client.post(where(part), {"version": before.version}).status_code == 403, part
    assert client.post(f"{SETTINGS}draft/", kit.text()).status_code == 403
    assert row().version == before.version
    assert DepartmentSignature.objects.filter(ended_at=None).exists()


@pytest.mark.parametrize("who", ["committee", "another head", "student", "nobody"])
def test_nobody_else_comes_near_the_settings(who):
    head = kit.ready()
    kit.student()
    version = row().version
    clients = {
        "committee": lambda: kit.client(kit.member()),
        "another head": lambda: kit.client(kit.head("cs-head", "CS")),
        "student": kit.student_client,
        "nobody": lambda: kit.Client(),
    }
    client = clients[who]()
    addresses = [SETTINGS, f"{SETTINGS}letter/", f"{SETTINGS}as-student/"]
    codes = {client.get(address).status_code for address in addresses}
    codes |= {
        client.post(where(part), {**kit.dates(), "version": version}).status_code
        for part in ("dates", "signature", "signature-end", "paper-end")
    }
    codes.add(client.post(f"{SETTINGS}draft/", kit.text()).status_code)
    switch = reverse("extension_switch", args=["training", "aids"])
    codes.add(client.post(switch, {"on": "0", "version": version}).status_code)
    assert codes <= {302, 403, 404}, codes
    assert (row().version, row().is_on) == (version, True)
    assert signatures.state_of(kit.department())[1] == "" and head.pk
    assert not client.get(SERVICES).content.decode().count("training-aids")


def test_a_department_that_does_not_exist_is_not_there():
    client = kit.client(access_kit.keep_superuser())
    for code in ("xx", "AIDS2"):
        assert client.get(f"/ops/extensions/training/{code}/").status_code == 404
        switch = f"/ops/extensions/training/{code}/switch/"
        assert client.post(switch, {"on": "1", "version": "0"}).status_code == 404
    assert client.post("/ops/extensions/other/aids/switch/", {"on": "1"}).status_code == 404
    assert client.post(where("everything"), {"version": "0"}).status_code == 404
    assert client.get(SETTINGS.replace("aids", "AIDS")).status_code == 200


# ── What is typed ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "part, typed, said",
    [
        ("dates", {"closes_on": ""}, "This is needed."),
        ("dates", {"opens_on": "2027-13-45"}, "This is needed."),
        ("dates", {"closes_on": "2020-01-01"}, "The end is before the start."),
        ("dates", {"valid_until": "2020-01-01"}, "Letters would end before the last day"),
        ("dates", {"period": "1448/1"}, "This is needed."),
        ("rules", {"AI-course": "XX999"}, "Not in this study plan."),
        ("rules", {"AI-needed": "AI490, NOPE1"}, "Not in this study plan."),
        ("rules", {"AI-hours": "a lot"}, "Please write a number."),
        ("rules", {"AI-weeks": "0"}, "Please write a number."),
        ("rules", {"AI-fields": "x" * 221}, "This is too long."),
        ("text", {"before": "  .  "}, "This is needed."),
        ("text", {"after": "ن" * 1201}, "This is too long."),
        ("text", {"department_line": "ق" * 121}, "This is too long."),
        ("work", {"note": "x" * 401}, "This is too long."),
    ],
)
def test_a_wrong_value_is_marked_and_what_was_typed_stays(part, typed, said):
    head = kit.client(kit.ready())
    before = row()
    answer = save(head, part, **typed)
    page = answer.content.decode()
    assert answer.status_code == 400
    assert "Please check the marked fields." in kit.words(answer, "extProblem")
    assert said in kit.words(answer, part)
    [(name, value)] = typed.items()
    marked = re.search(rf'<(?:input|textarea|select)[^>]*name="{name}"[^>]*>', page)
    assert marked and 'aria-invalid="true"' in marked[0] and "-wrong" in marked[0]
    if name != "period":  # a list holds nothing but its own values
        assert kit.form_on(answer, where(part))[name] == value
    assert (row().setup, row().version) == (before.setup, before.version)


def test_no_programme_at_all_is_refused():
    head = kit.client(kit.ready())
    shown = kit.form_on(head.get(SETTINGS), where("rules"))
    typed = {name: value for name, value in shown.items() if not name.endswith("-offered")}
    answer = head.post(where("rules"), typed)
    assert answer.status_code == 400
    assert "Choose at least one programme." in kit.words(answer, "rules-offered-wrong")
    boxes = re.findall(r'<input[^>]*-offered"[^>]*>', answer.content.decode())
    marked = 'aria-invalid="true" aria-describedby="rules-offered-wrong"'
    assert boxes and all(marked in one for one in boxes)
    assert row().is_on and row().setup["rules"]["AI"]["offered"]


def test_a_text_that_does_not_fit_on_the_page_is_not_kept():
    head = kit.client(kit.ready())
    before = row().setup["text"]
    long = "\n\n".join(["سطر طويل من نص الخطاب يتكرر حتى لا تتسع له الصفحة."] * 23)
    assert len(long) < 1200
    answer = save(head, "text", before=long, after=long)
    assert answer.status_code >= 400
    assert "does not fit on one page" in kit.words(answer, "extProblem")
    assert row().setup["text"] == before
    assert "سطر طويل" in answer.content.decode(), "what was typed is not lost"


def fill(head) -> None:
    """The longest text the settings take: they have refused one line more."""
    low, high = 1, 64
    while high - low > 1:
        lines = (low + high) // 2
        taken = save(head, "text", after="\n".join(["سطر"] * lines)).status_code == 302
        low, high = (lines, high) if taken else (low, lines)
    assert row().setup["text"]["after"].count("سطر") == low > 5


def test_whatever_text_is_taken_a_letter_can_be_issued_with_it():
    """The longest text, the longest names, and all that only the letter has: one page."""
    user = kit.ready()
    fill(kit.client(user))
    kit.student(name=" ".join(["ABDULRAHMAN"] * 5))
    typed = kit.named(("INTERNATIONAL " * 9)[:119], name_ar=("عبدالرحمن " * 8)[:79].strip())
    case = kit.send(**typed)
    service.approve(kit.actor(user), case.reference, case.version, looked_up=False, site=kit.SITE)
    assert OfficialLetter.objects.get().file.size > 20_000


def test_what_leaves_no_room_for_the_text_is_refused():
    head = kit.client(kit.ready())
    save(head, "paper", **files(paper=kit.paper()))
    save(head, "paper", top="10", bottom="8")
    fill(head)
    signature, paper = signatures.current(kit.department()), signatures.paper_of(kit.department())
    long = {"title": "رئيس قسم " * 17, **files(signature=kit.picture())}
    for part, typed in (("signature", long), ("paper-end", {})):
        answer = save(head, part, **typed)
        assert answer.status_code == 400, part
        assert "does not fit on one page" in kit.words(answer, "extProblem")
        assert "aria-invalid" not in answer.content.decode(), "a marked field would hide the reason"
    assert signatures.current(kit.department()) == signature
    assert signatures.paper_of(kit.department()) == paper


def test_a_long_month_takes_no_room_from_the_text(monkeypatch):
    """What fits today fits on every day: the head of the letter has one height."""
    head = kit.client(kit.ready())
    # It is as long as the line that stands beside the days can be.
    line = "قسم الذكاء الاصطناعي وعلوم البيانات وهندسة البرمجيات والأنظمة الذكية المتقدمة"
    assert save(head, "text", department_line=line).status_code == 302

    def under_the_head(day: date) -> int:
        monkeypatch.setattr("django.utils.timezone.localdate", lambda *_: day)
        with Image.open(io.BytesIO(head.get(f"{SETTINGS}letter/").content)) as letter:
            page = letter.convert("L")
        rows = (page.crop((150, y, page.width - 150, y + 1)) for y in range(page.height))
        return next(y for y, row in enumerate(rows) if max(row.tobytes()) < 235)

    # 2 رجب and 19 جمادى الآخرة
    assert under_the_head(date(2026, 12, 11)) == under_the_head(date(2026, 11, 29))


def test_a_text_is_kept_line_by_line_as_it_was_typed():
    head = kit.client(kit.ready())
    save(head, "text", after="السطر الأول.\r\n\r\nالسطر الثاني، «وفيه» <علامة>.\r\n")
    kept = row().setup["text"]["after"]
    assert kept == "السطر الأول.\n\nالسطر الثاني، «وفيه» <علامة>."
    page = head.get(SETTINGS).content.decode()
    assert "&lt;علامة&gt;" in page and "<علامة>" not in page


def test_an_older_page_saves_nothing():
    head = kit.client(kit.ready())
    before = row()
    answer = head.post(where("work"), {"note": "from yesterday", "version": before.version - 1})
    assert answer.status_code == 409 and "from yesterday" in answer.content.decode()
    assert row().version == before.version and "work" not in row().setup


def test_the_note_of_the_department_stands_on_the_students_page():
    head = kit.client(kit.ready())
    save(head, "work", note="Please bring the paper to room 12.", at_once="1")
    assert row().setup["work"] == {"note": "Please bring the paper to room 12.", "at_once": True}
    kit.student()
    page = kit.student_client().get("/student/training/")
    assert "Please bring the paper to room 12." in kit.words(page)


# ── The signature ───────────────────────────────────────────────


def test_a_signature_is_kept_as_ink_alone():
    head = kit.client(kit.ready(on=False))
    found = signatures.current(kit.department())
    with Image.open(io.BytesIO(bytes(found.signature.content))) as kept:
        assert kept.format == "PNG" and kept.mode == "RGBA"
        assert kept.getchannel("A").getextrema() == (0, 255)
        assert kept.getpixel((0, 0))[3] == 0, "the paper is gone"
    # The page never gives the picture away: only the letter beside it shows it.
    page = head.get(SETTINGS).content.decode()
    assert found.signature.sha256 not in page and "data:image/png" not in page


def test_a_new_date_keeps_the_pictures_that_are_there():
    head = kit.client(kit.ready())
    first = signatures.current(kit.department())
    answer = save(head, "signature", ends_on=kit.day(400).isoformat())
    assert answer.status_code == 302
    second = signatures.current(kit.department())
    assert second.pk != first.pk and second.ends_on == kit.day(400)
    assert (second.signature_id, second.stamp_id) == (first.signature_id, first.stamp_id)
    first.refresh_from_db()
    assert first.ended_at and first.ended_by_username == "head"


@pytest.mark.parametrize(
    "given, said",
    [
        ({}, "Choose a file."),
        ({"signature": b"not a picture"}, "This is not a picture that can be read."),
        ({"signature": b"<svg xmlns='http://www.w3.org/2000/svg'/>"}, "This is not a picture"),
        ({"signature": b""}, "Choose a file."),
        ({"signature": b"\x89PNG" + b"0" * (6 * 1024 * 1024)}, "The file is larger than 6 MB."),
    ],
)
def test_a_file_that_is_no_picture_is_refused(given, said):
    kit.plans()
    head = kit.client(kit.head())
    answer = save(
        head, "signature", name="د. مثال", ends_on=kit.day(9).isoformat(), **files(**given)
    )
    assert answer.status_code == 400 and said in kit.words(answer, "signature")
    assert kit.form_on(answer, where("signature"))["name"] == "د. مثال"
    assert not DepartmentSignature.objects.exists()


@pytest.mark.parametrize(
    "name, stamp, said",
    [
        ("", kit.picture(500, 500), ("Choose this file again.", "Choose this file again.")),
        ("د. مثال", b"no picture", ("Choose this file again.", "This is not a picture")),
        ("", None, ("Choose this file again.", "")),
    ],
)
def test_a_chosen_picture_is_asked_for_again_where_something_else_was_wrong(name, stamp, said):
    """The browser does not keep it: a letter would go out without its stamp."""
    kit.plans()
    head = kit.client(kit.head())
    chosen = {"signature": kit.picture()} | ({"stamp": stamp} if stamp else {})
    answer = save(head, "signature", name=name, **files(**chosen))
    page = answer.content.decode()
    assert answer.status_code == 400 and not DepartmentSignature.objects.exists()
    for field, words in zip(("signature", "stamp"), said, strict=True):
        assert (f'id="sign-{field}-wrong"' in page) == bool(words), field
        assert not words or words in kit.words(answer, f"sign-{field}-wrong"), field


def test_the_last_day_of_a_summer_that_is_over_is_not_suggested():
    kit.ready()
    kept = row()
    kept.setup["dates"]["valid_until"] = kit.day(-1).isoformat()
    kept.save()
    page = kit.client(kit.head("second")).get(SETTINGS)
    assert kit.form_on(page, where("signature"))["ends_on"] == ""


def test_an_empty_sheet_is_no_signature():
    kit.plans()
    head = kit.client(kit.head())
    sheet = io.BytesIO()
    Image.new("RGB", (900, 400), "white").save(sheet, format="PNG")
    typed = {"name": "د. مثال", "ends_on": kit.day(9).isoformat()}
    answer = save(head, "signature", **typed, **files(signature=sheet.getvalue()))
    assert "Nothing was found on the picture." in kit.words(answer, "signature")


def test_one_head_never_signs_with_the_picture_of_another():
    """The next head sees that a signature is there, and adds their own."""
    kit.ready()
    second = kit.client(kit.head("second"))
    page = second.get(SETTINGS)
    assert "د. مثال المثال" in kit.words(page, "signatureNow")
    shown = kit.form_on(page, where("signature"))
    assert shown["name"] == ""
    answer = save(second, "signature", name="د. الثاني", ends_on=kit.day(90).isoformat())
    assert answer.status_code == 400 and "Choose a file." in kit.words(answer, "signature")
    assert signatures.current(kit.department()).owner_username == "head"


def test_a_signature_is_stopped_and_the_letters_keep_it():
    head = kit.client(kit.ready())
    kit.student()
    case = kit.send()
    head.post(
        reverse("training_request_action", args=[case.reference]),
        {"action": "approve", "version": case.version},
    )
    page = head.get(SETTINGS)
    kit.form_on(page, where("signature-end"))
    assert head.post(where("signature-end")).status_code == 302
    assert signatures.current(kit.department()) is None
    letter = OfficialLetter.objects.get()
    assert letter.signature.name == "د. مثال المثال" and letter.withdrawn_at is None
    assert not steps(head.get(SETTINGS))["signature"]


# ── The paper ───────────────────────────────────────────────────


def test_the_paper_of_the_department_is_taken_and_its_room_found():
    head = kit.client(kit.ready())
    letter = head.get(f"{SETTINGS}letter/").content
    assert save(head, "paper", **files(paper=kit.paper())).status_code == 302
    found = signatures.paper_of(kit.department())
    # A ninth of the page is head, a twenty-fourth is foot.
    assert 35 <= found.top_mm <= 42 and 12 <= found.bottom_mm <= 20
    assert head.get(f"{SETTINGS}letter/").content != letter

    assert save(head, "paper", top="50", bottom="30").status_code == 302
    found.refresh_from_db()
    assert (found.top_mm, found.bottom_mm) == (50, 30)
    for typed in ({"top": "5"}, {"top": "x"}, {"top": "119", "bottom": "119"}):
        answer = save(head, "paper", **typed)
        assert answer.status_code == 400 and 'id="paper" open' in answer.content.decode()
    found.refresh_from_db()
    assert (found.top_mm, found.bottom_mm) == (50, 30)

    assert head.post(where("paper-end")).status_code == 302
    assert signatures.paper_of(kit.department()) is None
    assert head.get(f"{SETTINGS}letter/").content == letter


def scan(*pages: Image.Image) -> bytes:
    """The pages as one PDF, as a scanner sends it."""
    kept = io.BytesIO()
    pages[0].save(kept, format="PDF", save_all=True, append_images=pages[1:], resolution=300)
    return kept.getvalue()


def a_page(width: int = 2480, height: int = 3508, *, photo: bool = False) -> Image.Image:
    page = Image.open(io.BytesIO(kit.paper(width, height)))
    if photo:  # a head with as much in it as a photograph has
        page.paste(Image.effect_noise((width, height // 9), 90).convert("RGB"))
    return page


def test_only_the_first_page_of_a_pdf_is_kept_and_nothing_else_of_the_file():
    head = kit.client(kit.ready())
    content = scan(a_page(827, 1169), a_page(photo=True)) + b"%another file"
    assert save(head, "paper", **files(paper=content)).status_code == 302
    kept = signatures.paper_of(kit.department())
    assert kept.file.content_type == "application/pdf" and 35 <= kept.top_mm <= 42
    assert len(content) > 10 * kept.file.size
    assert b"another file" not in bytes(kept.file.content)


def test_a_heavy_scan_is_kept_as_a_picture_that_every_letter_can_carry():
    head = kit.client(kit.ready())
    content = scan(a_page(photo=True))
    assert save(head, "paper", **files(paper=content)).status_code == 302
    kept = signatures.paper_of(kit.department())
    assert kept.file.content_type == "image/jpeg" and 35 <= kept.top_mm <= 42
    assert kept.file.size < 400_000 < len(content)
    with Image.open(io.BytesIO(bytes(kept.file.content))) as page:
        assert page.size == (1654, 2339)
        # The foot is dark as it was, and the middle white.
        assert page.getpixel((800, 2330))[0] < 60 and page.getpixel((800, 1200)) == (255, 255, 255)


@pytest.mark.parametrize(
    "content, said",
    [
        (None, "Choose a file."),
        (b"%PDF-1.7 and nothing more", "This file could not be opened."),
        (kit.paper(1000, 1000), "This is not a whole A4 page."),
        (scan(a_page(1000, 1000)), "This is not a whole A4 page."),
        (scan(a_page(1169, 827)), "This is not a whole A4 page."),
        (b"PK\x03\x04", "This is not a picture that can be read."),
    ],
    ids=["nothing", "broken pdf", "square picture", "square pdf", "lying pdf", "another file"],
)
def test_a_paper_that_cannot_be_used_says_why(content, said):
    head = kit.client(kit.ready())
    given = files(paper=content) if content is not None else {}
    answer = save(head, "paper", **given)
    assert answer.status_code == 400 and said in kit.words(answer, "paper")
    assert not DepartmentPaper.objects.exists()


# ── What it looks like ──────────────────────────────────────────


def test_the_example_is_nobody_and_sends_nothing():
    head = kit.client(kit.ready(on=False))
    for client in (head, kit.client(dean())):
        page = client.get(f"{SETTINGS}as-student/")
        assert "The student is invented" in kit.words(page, "exampleAbout")
        assert "EXAMPLE STUDENT NAME" in kit.words(page)
        # The form can be played with. It leads nowhere, and its button is off.
        form = kit.part(page, "trainingForm-new")
        assert "method=" not in form and "action=" not in form and "csrf" not in form
        assert re.search(r'<button type="submit"[^>]* disabled>', form)
        assert form.count("<button") == 1
        other = client.get(f"{SETTINGS}as-student/", {"programme": "DS"})
        assert re.search(r'href="\?programme=DS" aria-current="page"', other.content.decode())
        assert client.get(f"{SETTINGS}letter/", {"programme": "DS"})["Content-Type"] == "image/png"
    assert not ServiceRequest.objects.exists() and not Student.objects.exists()


def test_only_its_owner_sees_the_signature_on_the_example():
    """The blue line of ``kit.picture`` is on the letter of the head, and on nobody else's."""

    def blue(user) -> int:
        answer = kit.client(user).get(f"{SETTINGS}letter/")
        with Image.open(io.BytesIO(answer.content)) as letter:
            raw = letter.convert("RGB").tobytes()
        points = zip(raw[::3], raw[1::3], raw[2::3], strict=True)
        return sum(1 for red, green, blue in points if blue - red > 60 and blue - green > 40)

    head = kit.ready(on=False)
    assert blue(head) > 100
    assert blue(dean()) == 0
    # The next head signs with a signature of their own.
    assert blue(kit.head("next")) == 0


def test_a_head_of_one_side_sees_it_as_a_student_too():
    kit.ready()
    letters = {}
    for side in ("F", "M"):
        area = access_kit.department("AIDS", side)
        client = kit.client(access_kit.person(f"half-{side}", access_kit.role("head", area)))
        assert f'{SETTINGS}as-student/"' in client.get(SERVICES).content.decode()
        page = client.get(f"{SETTINGS}as-student/")
        assert "EXAMPLE STUDENT NAME" in kit.words(page)
        letters[side] = client.get(f"{SETTINGS}letter/").content
        # What is set is set for both sides.
        assert client.get(SETTINGS).status_code == 403
    # The invented student is one of theirs.
    assert letters["F"] != letters["M"]


# ── The letter while somebody types ─────────────────────────────


def draft(client, settings: str = SETTINGS, **typed):
    """What the page sends while somebody types: the three parts that are printed on the letter."""
    page, shown = client.get(settings), {}
    for part in ("dates", "rules", "text"):
        shown |= kit.form_on(page, f"{settings}save/{part}/")
    return client.post(f"{settings}draft/", {**shown, **typed})


@pytest.fixture
def drawn(monkeypatch) -> list[letters.Body]:
    """The words of every letter that is drawn, the newest last."""
    found, real = [], letters.preview

    def preview(body, *args, **how):
        found.append(body)
        return real(body, *args, **how)

    monkeypatch.setattr(letters, "preview", preview)
    return found


def test_the_letter_shows_what_is_typed_and_none_of_it_is_kept(drawn):
    head = kit.client(kit.ready())
    kept, lines = DepartmentExtension.objects.values().get(), AuditLog.objects.count()
    summer = setup.next_summers()[-1]
    typed = {"before": "كلمات جديدة", "department_line": "قسم جديد", "DS-weeks": "11"}
    answer = draft(head, period=summer, programme="DS", **typed)
    assert (answer.status_code, answer["Content-Type"]) == (200, "image/png")
    letter, facts = drawn[-1], dict(drawn[-1].facts)
    assert letter.before == ("كلمات جديدة",) and letter.heading[-1] == "قسم جديد"
    assert "(DS490)" in facts["مقرر التدريب"] and "11 أسبوعًا" in facts["مدة التدريب"]
    assert f"{setup.year_of(summer)}هـ" in facts["الفترة"]
    assert DepartmentExtension.objects.values().get() == kept
    assert AuditLog.objects.count() == lines
    # Without the name of a programme it is the letter of the first one, as it is with GET.
    for ask, course in (
        (lambda: draft(head), "(AI490)"),
        (lambda: head.get(f"{SETTINGS}letter/"), "(AI490)"),
        (lambda: head.get(f"{SETTINGS}letter/", {"programme": "DS"}), "(DS490)"),
    ):
        assert ask()["Content-Type"] == "image/png"
        assert course in dict(drawn[-1].facts)["مقرر التدريب"]


def test_the_letter_is_not_drawn_where_saving_would_be_refused():
    head = kit.client(kit.ready())
    fill(head)
    longest = row().setup["text"]["after"]
    assert draft(head)["Content-Type"] == "image/png"
    for typed in ({"after": f"{longest}\nسطر"}, {"before": " "}, {"AI-weeks": "some"}):
        answer = draft(head, **typed)
        assert answer.status_code == 400, typed
        assert answer["Content-Type"].startswith("text/html")
    assert head.get(f"{SETTINGS}draft/").status_code == 405


def test_every_department_sees_its_letter_from_the_first_word(drawn):
    """Also one that no programme takes part in yet, and that begins with the words."""
    kit.plans()
    ready = set()
    for one in Department.objects.all():
        head = kit.client(kit.head(f"head-{one.code}", one.code))
        words, own = f"كلمات {one.code}", SETTINGS.replace("aids", one.code.lower())
        assert draft(head, own, before=words)["Content-Type"] == "image/png", one.code
        assert drawn[-1].before == (words,)
        ready.add(bool(setup.read(one).offered))
    assert ready == {True, False}


def test_the_days_of_last_summer_do_not_hide_the_letter():
    """They are not printed before the approval. Whoever changes the text in October sees it."""
    head = kit.client(kit.ready())
    days = {"opens_on": "2020-01-01", "closes_on": "", "valid_until": "2020-08-31"}
    assert draft(head, **days)["Content-Type"] == "image/png"


def test_a_page_with_a_refused_part_has_no_letter_of_what_stands_in_it():
    """Then the script draws it. On any other page the picture is already the right one."""
    head = kit.client(kit.ready())
    assert " data-ext-drawn>" in head.get(SETTINGS).content.decode()
    refused = save(head, "text", before=" ").content.decode()
    assert f'data-ext-preview="{SETTINGS}draft/">' in refused and "data-ext-drawn" not in refused


def test_the_committee_stands_on_the_page_by_name():
    head = kit.client(kit.ready())
    said = kit.words(head.get(SETTINGS), "people")
    assert "Nobody has this role yet." in said
    kit.member("huda")
    kit.member("other", "CS")
    said = kit.words(head.get(SETTINGS), "people")
    assert "huda" in said and "other" not in said


# ── What is kept of it ──────────────────────────────────────────


def test_every_change_is_a_line_in_the_audit_log_without_its_words():
    head = kit.client(kit.ready())
    AuditLog.objects.all().delete()
    save(head, "work", note="A note of the department")
    save(head, "work", note="x" * 401)
    switch = reverse("extension_switch", args=["training", "aids"])
    head.post(switch, {"on": "0", "version": row().version})
    head.post(switch, {"on": "0", "version": "0"})
    lines = AuditLog.objects.exclude(action__startswith="auth").order_by("pk")
    assert [(one.action, one.status) for one in lines] == [
        ("training.settings.work", "success"),
        ("training.settings.work", "deny"),
        ("extensions.switch", "success"),
        ("extensions.switch", "deny"),
    ]
    assert all("AIDS" in one.details_json for one in lines)
    assert not any("A note" in one.details_json or "xxx" in one.details_json for one in lines)


def test_the_switch_of_the_site_hides_everything(settings):
    head = kit.client(kit.ready())
    settings.EXTENSIONS_ENABLED = False
    for address in (SERVICES, SETTINGS, f"{SETTINGS}letter/", f"{SETTINGS}as-student/"):
        assert head.get(address).status_code == 404
    assert head.post(where("dates"), {"version": row().version}).status_code == 404
    assert head.post(f"{SETTINGS}draft/", kit.text()).status_code == 404
    switch = reverse("extension_switch", args=["training", "aids"])
    assert head.post(switch, {"on": "0", "version": row().version}).status_code == 404
    assert row().is_on


def test_the_settings_read_in_arabic_too():
    head = kit.client(kit.ready(), "ar")
    page = head.get(SETTINGS)
    said = kit.words(page)
    for words in ("الصيف والتواريخ", "شروط كل برنامج", "نص الخطاب", "التوقيع والختم", "مكتمل"):
        assert words in said, words
    assert "خدمات الطلاب" in kit.words(head.get(SERVICES))
    assert "كما يراها الطالب" in kit.words(head.get(f"{SETTINGS}as-student/"))
