"""The life of a planner draft: edit, confirm, generate, choose.

A draft is a selection carried across a navigation. Everything dangerous about it
follows from that one sentence — it arrives by reference, it can be edited between
being confirmed and being acted on, and two tabs can act on it at once.

Three rules hold it together.

**Editing is one function.** Every material change invalidates the confirmation and
the stored alternatives, because both describe inputs that no longer exist. Spread
that invalidation across the endpoints and one of them eventually forgets, which
shows up as a student confirming a harmless rebuild, changing what it contains, and
having the old approval carry.

**Confirmation is server state.** A posted `{"confirmed": true}` is written by
whoever holds the keyboard. A token is issued by the server, stored as a hash,
bound to one student, one draft and one version, used once, and dead the moment the
draft changes.

**Generation is idempotent by version.** The draft is locked, and a second request
for a version that already has a result gets that result rather than a second run
of the solver — otherwise two tabs produce two different sets of timetables and the
student is comparing one while looking at the other.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import replace
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.models import PlannerDraft
from core.services.open_sections import OpenSections
from core.services.real_sections import Term
from core.services.student_helpers import normalize_code
from core.services.student_plan import codes_of, held_rows, held_section_ids, read_plan
from core.services.student_planner import (
    DraftRejected,
    PlannerRequest,
    SaidOnAPage,
    build_student_options,
    validate_draft_selection,
)
from core.services.timetable_snapshots import classify_source

#: Bumped when the SHAPE of a stored generation changes, so an old row is
#: detectable rather than silently misread. 1.1: a held course may move or be
#: dropped, and the held courses no section is on file for are part of the baseline.
#: 1.2: the baseline says which courses are registered and which are only expected.
GENERATION_SCHEMA_VERSION = "1.2"

#: Long enough to read the confirmation and decide; short enough that a token left
#: in a closed tab is not still valid tomorrow.
TOKEN_TTL = timedelta(minutes=15)

#: A draft describes a catalogue. Past this it may describe one that no longer
#: exists, so it dies rather than lingering as a stale suggestion.
DRAFT_TTL = timedelta(hours=24)


def credit_ceiling(term: int) -> int:
    """The most credit hours a suggested timetable may carry.

    `build_plans` treats `max_credits=0` as NO LIMIT, and the request object
    defaults to 0 — so leaving it unset does not mean "use a sensible default", it
    means "unbounded". Naming enough courses produced 22-credit timetables against
    a regulation that stops at 19, on a screen whose whole purpose is to show a
    student what they could register for.

    The number is not invented here. `credit_policy` already owns both figures and
    the reason they differ, including why the summer one is a bound this code may
    apply but not a limit the adviser may quote.
    """
    from core.services.credit_policy import (
        MAIN_TERMS,
        REGULATORY_MAX_CREDITS,
        SUMMER_MAX_CREDITS_BOUND,
    )

    return REGULATORY_MAX_CREDITS if int(term) in MAIN_TERMS else SUMMER_MAX_CREDITS_BOUND


class DraftError(SaidOnAPage):
    """The draft cannot be used this way."""


class DraftExpired(DraftError):
    """Too old to act on."""


class ConfirmationRequired(DraftError):
    """Rebuilding discards the student's own section choices; it must be confirmed."""


class DraftConflict(DraftError):
    """Someone else changed this draft between our read and our write."""


#: Said by every write that finds the plan has moved on.
_CHANGED_ELSEWHERE = (
    "تغيّرت مساحة التخطيط في نافذة أخرى. أعد تحميل الصفحة، ثم حاول مرة أخرى.",
    "The plan was changed in another window. Reload the page and try again.",
)


def _lock(draft: PlannerDraft) -> PlannerDraft:
    """Re-read the row under a lock, inside the caller's transaction.

    `select_for_update` is REAL on PostgreSQL, which is what production runs, and
    silently a no-op on SQLite, which is what the dev database and the whole test
    suite run — Django's compiler nests the "are we in a transaction" check inside
    a `has_select_for_update` feature flag, so the request is discarded without
    error. Every rule that would rest on this lock alone therefore carries a
    conditional UPDATE as well. This is the fast path, not the guarantee.
    """
    return PlannerDraft.objects.select_for_update().get(pk=draft.pk)


def owned_draft(student_id: int, draft_id: Any, *, lock: bool = False) -> PlannerDraft:
    """Fetch a draft this student owns, or 404.

    Ownership is in the filter, as everywhere else in the adviser: fetching by id
    and checking afterwards is one forgotten line away from a leak, and the
    forgotten line looks like working code.
    """
    import uuid as _uuid

    from django.http import Http404

    try:
        parsed = _uuid.UUID(str(draft_id))
    except (ValueError, AttributeError, TypeError):
        raise Http404("No such draft") from None

    rows = PlannerDraft.objects.filter(id=parsed, student_id=int(student_id))
    if lock:
        rows = rows.select_for_update()
    draft = rows.first()
    if draft is None:
        raise Http404("No such draft")
    return draft


def planning_term() -> Term:
    """The term a new draft plans for: the one being planned (`real_sections.planned`)."""
    from core.services import real_sections

    return real_sections.planned()


def _checked_selection(
    student_id: int,
    academic_year: str,
    term: str,
    *,
    course_codes: Any,
    fixed_sections: Any,
    open_courses: Any,
    dropped_courses: Any,
) -> dict[str, Any]:
    """The stored selection, validated against what this student holds right now.

    One spelling per meaning, so that two drafts asking for the same thing are equal:

    * a course to drop is only dropped, whatever else was posted about it;
    * a held course fixed to a section is fixed, not also "any section";
    * a held course fixed to the section it already has is simply kept.

    A code the student does not hold cannot move or be dropped, so it is left out rather
    than refused: a registration can end between the moment a choice was made and now, and
    an answer about a course that is gone would only be in the student's way.
    """
    held = held_section_ids(student_id, academic_year, term)
    codes, pinned = validate_draft_selection(
        student_id,
        course_codes,
        fixed_sections or {},
        academic_year=academic_year,
        term=term,
        held_courses=held,
    )
    dropped = sorted(code for code in codes_of(dropped_courses) if code in held)
    pins = {
        code: section_id
        for code, section_id in pinned.items()
        if code not in dropped and section_id not in held.get(code, ())
    }
    movable = sorted(
        code
        for code in codes_of(open_courses)
        if code in held and code not in dropped and code not in pins
    )
    return {
        "course_codes": codes,
        "fixed_sections": pins,
        "open_courses": movable,
        "dropped_courses": dropped,
    }


def _stored_pins(draft: PlannerDraft, course_codes: Any) -> dict[str, int]:
    """The draft's own pins that still name a course of the plan.

    A pin is left behind when its course is taken off the list, or when the registration it
    was about ends. That is the draft's own past, not a client naming what it may not, so it
    is dropped instead of refused.
    """
    pins = dict(draft.fixed_sections or {})
    if not pins:
        return pins
    known = {*codes_of(course_codes)}
    known |= set(held_section_ids(draft.student_id, draft.academic_year, draft.term))
    return {code: section_id for code, section_id in pins.items() if code in known}


def create_draft(
    *,
    student_id: int,
    course_codes: Any,
    fixed_sections: Any = None,
    keep_current_sections: bool = True,
    source_message: Any = None,
) -> PlannerDraft:
    """Validate a selection and store it. Nothing is trusted from the caller.

    The term is NOT a parameter. It comes from the configured defaults, so no
    caller — chat, screen or otherwise — can plan a student into a term by naming
    one in a payload.
    """
    year, term = planning_term()
    selection = _checked_selection(
        int(student_id),
        year,
        term,
        course_codes=course_codes,
        fixed_sections=fixed_sections,
        open_courses=[],
        dropped_courses=[],
    )
    return PlannerDraft.objects.create(
        student_id=int(student_id),
        academic_year=year,
        term=term,
        **selection,
        keep_current_sections=bool(keep_current_sections),
        source_message=source_message,
        expires_at=timezone.now() + DRAFT_TTL,
    )


def latest_draft(student_id: int) -> PlannerDraft | None:
    """The plan this student is still working on for the planning term, if there is one."""
    year, term = planning_term()
    return (
        PlannerDraft.objects.filter(
            student_id=int(student_id),
            academic_year=year,
            term=term,
            expires_at__gt=timezone.now(),
        )
        .order_by("-created_at")
        .first()
    )


def open_draft(student_id: int) -> PlannerDraft:
    """The plan in progress, or a new one in which nothing has been changed yet.

    A menu item that made a new draft every time threw the student's work away when they
    looked at another page and came back.
    """
    return latest_draft(student_id) or create_draft(student_id=student_id, course_codes=[])


def add_course(student_id: int, course_code: str, section_id: Any = None) -> PlannerDraft:
    """Put one more course into the plan in progress, or start a plan with it. ``section_id`` is
    the section to take it in: then a course the student holds already is not added, but moves.

    A choice in that plan that is no longer possible is left behind. It was made on another
    day, and a refusal about it would answer a question the student is not asking.
    """
    course_code = normalize_code(course_code)
    chosen = {} if section_id is None else _open_section(student_id, course_code, section_id)

    def without(codes: Any) -> list[str]:
        return [code for code in codes_of(codes) if code != course_code]

    for last_try in (False, False, True):
        draft = latest_draft(student_id)
        if draft is None and not chosen:
            return create_draft(student_id=student_id, course_codes=[course_code])
        draft = draft or open_draft(student_id)
        plan = read_plan(draft)
        withdrawn = {item.code for item in plan.refused if item.code in plan.gone}
        codes = [code for code in codes_of(draft.course_codes) if code not in withdrawn]
        pins = _stored_pins(draft, codes)
        moves = bool(chosen) and course_code in plan.held
        try:
            return edit_draft(
                draft,
                course_codes=codes if moves else [*codes, course_code],
                fixed_sections={code: pins[code] for code in pins if code not in plan.gone}
                | chosen,
                open_courses=without(draft.open_courses) if moves else None,
                dropped_courses=without(draft.dropped_courses) if moves else None,
                version=draft.version,
            )
        except DraftConflict:
            # The planner is open in another window and saved a choice in between. The course
            # joins what the plan says now.
            if last_try:
                raise
    raise AssertionError("unreachable")


def _open_section(student_id: int, course_code: str, section_id: Any) -> dict[str, int]:
    """The section of the course that a page's button named, as the choice of it. One that is not
    open to the student, or that nobody offered them, is refused."""
    offered = OpenSections(int(student_id), planning_term()).of({course_code})
    for section in offered.get(course_code, ()):
        if str(section_id) == str(section["id"]):
            return {course_code: section["id"]}
    raise DraftRejected(
        f"هذه الشعبة من {course_code} لم تعد متاحة لك.",
        f"That section of {course_code} is no longer open to you.",
    )


def _without_generation() -> dict[str, Any]:
    """Everything downstream of the inputs. It dies with them."""
    return {
        "rebuild_token_hash": "",
        "rebuild_token_version": 0,
        "rebuild_token_expires_at": None,
        "alternatives": [],
        "generated_inputs": {},
        "generated_version": 0,
        "generated_at": None,
        "generation_schema_version": "",
        "selected_alternative": "",
        "selected_at": None,
    }


def edit_draft(
    draft: PlannerDraft,
    *,
    course_codes: Any = None,
    fixed_sections: Any = None,
    keep_current_sections: bool | None = None,
    open_courses: Any = None,
    dropped_courses: Any = None,
    version: int | None = None,
) -> PlannerDraft:
    """THE only way a draft changes, so invalidation cannot be forgotten.

    A material edit — a course added or removed, a pin set, cleared or moved, a held
    course let go or kept again, or the retain choice flipped — makes both the
    confirmation and the stored alternatives describe inputs that no longer exist. Both go.

    Re-read under a lock and written with an explicit version guard. Editing was
    the one mutator that read, decided and wrote from an unlocked snapshot, and
    that defeats the very property the version exists for: two tabs editing at once
    both computed `version + 1` from version 1, both wrote 2, and the row ended up
    holding one tab's courses at the version number the OTHER tab was displaying.
    The student then confirms what is on their screen, the token binds to version 2,
    the version check passes — and the rebuild runs on a course set they were never
    shown. No token rule can catch that, because nothing about the token was wrong.

    ``version`` is the plan the caller was looking at. The planner posts its whole
    selection, so one made from an older plan would take out whatever was added since,
    in another window or from a course's own page. It is refused; a selection that
    changes nothing is not, because the same save sent twice is no conflict.
    """
    with transaction.atomic():
        locked = _lock(draft)
        _require_live(locked)

        codes = locked.course_codes if course_codes is None else course_codes
        selection = _checked_selection(
            locked.student_id,
            locked.academic_year,
            locked.term,
            course_codes=codes,
            fixed_sections=(
                _stored_pins(locked, codes) if fixed_sections is None else fixed_sections
            ),
            open_courses=locked.open_courses if open_courses is None else open_courses,
            dropped_courses=locked.dropped_courses if dropped_courses is None else dropped_courses,
        )
        keep = (
            locked.keep_current_sections
            if keep_current_sections is None
            else bool(keep_current_sections)
        )

        unchanged = (
            selection["course_codes"] == list(locked.course_codes or [])
            and selection["fixed_sections"] == dict(locked.fixed_sections or {})
            and selection["open_courses"] == list(locked.open_courses or [])
            and selection["dropped_courses"] == list(locked.dropped_courses or [])
            and keep == locked.keep_current_sections
        )
        if unchanged:
            # Not a no-op for politeness: re-posting an unchanged selection must not
            # bump the version, or the screen's own "save" would kill a confirmation
            # the student had just been given.
            return locked
        if version is not None and version != locked.version:
            raise DraftConflict(*_CHANGED_ELSEWHERE)

        updated = PlannerDraft.objects.filter(pk=locked.pk, version=locked.version).update(
            **selection,
            keep_current_sections=keep,
            version=locked.version + 1,
            **_without_generation(),
        )
        if not updated:
            # Another writer moved the version between our read and our write. On a
            # backend with real row locks this cannot happen; on SQLite, where
            # `select_for_update` is silently a no-op, this guard is the whole
            # defence. Refuse rather than overwrite: the caller re-reads and the
            # student is shown what the draft actually says.
            raise DraftConflict(*_CHANGED_ELSEWHERE)
        locked.refresh_from_db()
        return locked


def forget_generation(draft: PlannerDraft) -> None:
    """Take away the timetables of ``draft`` as it was read: one of them names a section or a
    course that is no longer open. The choices stay, and asking for timetables makes new ones;
    without this `generate` would hand the same ones back, because no choice changed."""
    PlannerDraft.objects.filter(
        pk=draft.pk, version=draft.version, generated_version=draft.version
    ).update(version=draft.version + 1, **_without_generation())


# ── confirmation ─────────────────────────────────────────────────


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_rebuild_token(draft: PlannerDraft) -> str:
    """Authorise ONE rebuild of exactly these inputs.

    Only for a draft that is actually rebuilding: keeping the current sections adds
    courses around what the student already has and destroys nothing, so asking them
    to confirm it would be a dialog that teaches them to click through dialogs.
    """
    with transaction.atomic():
        locked = _lock(draft)
        _require_live(locked)
        if locked.keep_current_sections:
            raise DraftError("الاحتفاظ بشُعب الجدول المرجعي لا يتطلب تأكيدًا.")

        raw = secrets.token_urlsafe(32)
        # Guarded on the version it is being bound to: a token must never be issued
        # for inputs that changed between the student reading the warning and the
        # server writing the permission.
        updated = PlannerDraft.objects.filter(pk=locked.pk, version=locked.version).update(
            rebuild_token_hash=_hash(raw),
            rebuild_token_version=locked.version,
            rebuild_token_expires_at=timezone.now() + TOKEN_TTL,
        )
        if not updated:
            raise DraftConflict(*_CHANGED_ELSEWHERE)
        draft.refresh_from_db()
    # Returned once. Only the hash is stored, so a database reader cannot confirm
    # a rebuild on the student's behalf.
    return raw


def _confirmation_is_valid(draft: PlannerDraft, raw: Any) -> bool:
    # Type-checked, not just truth-checked. A JSON body may carry any type, and
    # `_hash` would reach `True.encode` — turning a refusal into a 500. Every
    # non-string is simply not the token.
    if not isinstance(raw, str) or not raw or not draft.rebuild_token_hash:
        return False
    if draft.rebuild_token_version != draft.version:
        return False
    if not draft.rebuild_token_expires_at or draft.rebuild_token_expires_at <= timezone.now():
        return False
    return secrets.compare_digest(draft.rebuild_token_hash, _hash(raw))


# ── generation ───────────────────────────────────────────────────


def generation_fingerprint(
    *,
    version: int,
    academic_year: str,
    term: str,
    course_codes: list[str],
    fixed_sections: dict[str, int],
    keep_current_sections: bool,
    baseline: list[dict[str, Any]],
    open_courses: Any = (),
    dropped_courses: Any = (),
) -> str:
    """A deterministic identity for one set of inputs.

    No timestamps: two identical requests must fingerprint the same, or the value
    answers "when did this run" instead of "what did it run on". The baseline is in
    it because a student whose registrations changed is asking a different question
    with the same words, and the term is in it because it decides what the baseline
    even contains. Whether each held course is registered or only expected is in it too: the
    same section at the same hour becomes something else to ask for once it is registered.
    """
    material = {
        "schema": GENERATION_SCHEMA_VERSION,
        "version": int(version),
        "term": f"{academic_year}/{term}",
        "courses": sorted(course_codes),
        "fixed": {k: int(v) for k, v in sorted(fixed_sections.items())},
        "keep_current_sections": bool(keep_current_sections),
        "open": sorted(open_courses),
        "dropped": sorted(dropped_courses),
        "baseline": sorted(
            f"{m.get('course_code')}|{m.get('section')}|{m.get('day')}|"
            f"{m.get('start_time')}|{m.get('end_time')}|{classify_source(m.get('source'))}"
            for m in baseline
        ),
    }
    return hashlib.sha256(
        json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def generation_is_stale(
    draft: PlannerDraft, *, baseline: list[dict[str, Any]] | None = None
) -> bool:
    """Whether the world moved under a generation that is still being shown.

    The version catches the student changing their own selection. It cannot catch
    the OTHER thing that invalidates a set of timetables: their registrations
    changing. An adviser adds or drops a section, and the stored alternatives were
    built around a baseline that no longer exists — for up to `DRAFT_TTL`, with
    nothing on the screen saying so.

    A seat that is taken or free again since is no such thing: a timetable with a full
    section can still be asked for, and the page marks it.

    This is what the fingerprint was for. It was computed over exactly this
    material, written into `generated_inputs`, and then never compared to anything,
    which made it a value that described the problem instead of detecting it.

    ``baseline`` is the held timetable when the caller has already read it.
    """
    if not draft.has_current_generation:
        return False
    if baseline is None:
        baseline = held_rows(draft.student_id, draft.academic_year, draft.term)
    return _describes_another_registration(draft, baseline)


def _describes_another_registration(draft: PlannerDraft, baseline: list[dict[str, Any]]) -> bool:
    """Whether the stored result was built around other held courses than these."""
    inputs = draft.generated_inputs or {}
    stored = str(inputs.get("fingerprint") or "")
    if not stored:
        # A row from before the fingerprint existed. Unknown is not stale.
        return False
    current = generation_fingerprint(
        version=draft.version,
        academic_year=draft.academic_year,
        term=draft.term,
        course_codes=list(inputs.get("course_codes") or []),
        fixed_sections=dict(inputs.get("fixed_sections") or {}),
        keep_current_sections=bool(inputs.get("keep_current_sections")),
        baseline=baseline,
        open_courses=list(inputs.get("open_courses") or []),
        dropped_courses=list(inputs.get("dropped_courses") or []),
    )
    return current != stored


def _with_the_rest(code: str, tried: dict[str, Any], always: dict[str, Any]) -> dict[str, Any]:
    """Every timetable with a course, of the build that asks for it and of the usual one, and after
    them the usual ones without it that have something they lack: another course in its place, or
    more courses than any of them. What is left out only lacks the course the student asks for."""
    if not tried["alternatives"]:
        return always

    def codes(option: dict[str, Any]) -> set[str]:
        return {course["course_code"] for course in option["courses"]}

    known = {option["key"] for option in tried["alternatives"]}
    usual = [option for option in always["alternatives"] if option["key"] not in known]
    having = [*tried["alternatives"], *(option for option in usual if code in codes(option))]
    lacking = [option for option in usual if not any(codes(option) <= codes(own) for own in having)]
    shown = set().union(*map(codes, [*having, *lacking]))
    return {
        **tried,
        "alternatives": [*having, *lacking],
        "unplaced": [item for item in tried["unplaced"] if item["course_code"] not in shown],
    }


def generate(
    draft: PlannerDraft, *, confirmation: Any = None, with_course: Any = None
) -> PlannerDraft:
    """Produce and persist the alternatives for this draft's current version.

    ``with_course`` is the course a student tries a change of section for: the timetables with it
    come first. The change may make room for either of two courses, and not for both, so those
    with the other one follow. Where none can have it, or it is no course the draft adds, they
    are made as always.

    Idempotent by version: a second request for a version that already has a result
    returns that result rather than running the solver again. Two tabs otherwise
    produce two different sets of timetables, and the student compares one while
    looking at the other. The one exception is a result whose registrations have moved
    since, or that was made without other full sections than there are now: asked for again,
    it is built again, under a new version. Serving it would keep showing timetables around a
    section the student is no longer in, or hide one that has a seat again, with no way out
    but to change a choice they had no wish to change.

    That is enforced by CLAIMING the version with a conditional UPDATE before the
    solver runs, not by the row lock alone — `select_for_update` is real on
    PostgreSQL and silently nothing on SQLite, so a rule resting on it would hold
    in production and merely be hoped for everywhere the tests run. The claim is
    inside the transaction, so a solver failure releases it along with everything
    else, and on SQLite it takes the single write lock at the moment it runs, which
    is what actually serialises two concurrent requests there.

    The confirmation is consumed only once the generation is persisted. Both live in
    the same transaction, so a solver failure rolls back the consumption too and the
    student can retry without asking for permission a second time.
    """
    with transaction.atomic():
        locked = _lock(draft)
        _require_live(locked)

        # From the DRAFT, never the request: see the field comment on the model.
        year, term = locked.academic_year, locked.term
        if not (year.isdigit() and term.isdigit()):
            # `create_draft` always fills these, but the columns carry a blank
            # default, so a fixture, the admin, or any future writer can leave a row
            # that fails `int("")` below — surfacing as a 500 rather than as anything
            # a caller can act on.
            raise DraftError("لم يُحدّد الفصل الدراسي لمساحة التخطيط. افتح أداة التخطيط من جديد.")

        # Recheck current publication/ownership even before returning a cached
        # generation: a mapping can have been withdrawn since it was built.
        selection = _checked_selection(
            locked.student_id,
            year,
            term,
            course_codes=locked.course_codes,
            fixed_sections=_stored_pins(locked, locked.course_codes),
            open_courses=locked.open_courses,
            dropped_courses=locked.dropped_courses,
        )
        # Read once, and used for everything below: the staleness check, the solver and the
        # stored inputs. A second read could be of a different registration, with a scrape
        # landing between the two.
        baseline = held_rows(locked.student_id, year, term)
        plan = read_plan(locked, rows=baseline)
        open_to = OpenSections(locked.student_id, Term(year, term))
        full = plan.full_sections(open_to.of({*selection["course_codes"], *plan.held}))

        if locked.has_current_generation:
            made_without = (locked.generated_inputs or {}).get("without_section_ids") or []
            if list(full) == made_without and not _describes_another_registration(locked, baseline):
                # Someone else already generated this exact version.
                return locked
            moved_on = PlannerDraft.objects.filter(
                pk=locked.pk, version=locked.version, generated_version=locked.version
            ).update(version=locked.version + 1, **_without_generation())
            locked.refresh_from_db()
            if not moved_on:
                return locked

        if not locked.keep_current_sections and not _confirmation_is_valid(locked, confirmation):
            raise ConfirmationRequired(
                "ستُنشئ إعادة البناء جدولًا مقترحًا جديدًا من البداية، بدل الاحتفاظ "
                "بالجدول المرجعي المعروض أعلاه، مع الإبقاء على الشُعب التي ثبّتها "
                "يدويًا. يجب تأكيد هذا الإجراء أولًا."
            )

        # THE claim. One statement, so it is atomic on every backend: whoever moves
        # `generated_version` to this version owns the generation. A loser sees zero
        # rows updated and serves the winner's result rather than running a second
        # solve and overwriting it.
        claimed = PlannerDraft.objects.filter(
            pk=locked.pk, version=locked.version, generated_version__lt=locked.version
        ).update(generated_version=locked.version)
        if not claimed:
            locked.refresh_from_db()
            return locked

        refused = {item.code for item in plan.refused}
        keep = locked.keep_current_sections
        planned = PlannerRequest(
            student_id=locked.student_id,
            year=int(year),
            term=int(term),
            # A course whose prerequisites are not passed is never handed over. It is
            # reported below with what is missing, whoever put it into the draft.
            must_include=(
                plan.added
                if keep
                else tuple(code for code in selection["course_codes"] if code not in refused)
            ),
            held_to_place=plan.movable if keep else (),
            held_section_ids=plan.movable_section_ids,
            keep_current_sections=keep,
            fixed_sections=tuple((plan.pins if keep else selection["fixed_sections"]).items()),
            max_credits=plan.cap,
            # The draft is the student's exact on-screen selection; silently adding
            # removed recommendations back here made the picker impossible to use.
            include_recommendations=False,
            # Without this override the adapter performs a second read of the
            # registrations the draft says it was built around. In keep mode only the
            # courses that stay put are busy time: one that may move, or that is to be
            # dropped, must not block the hours it holds today.
            baseline_override=tuple(plan.kept_rows if keep else baseline),
            # A section with no usable time cannot clash with anything, so the solver
            # preferred it, and the page then said "no clash" about it.
            require_complete_meetings=True,
            suggest_swaps=True,
            without_section_ids=full,
        )
        result = build_student_options(planned)
        tried_for = with_course if with_course in planned.must_include else ""
        if tried_for:
            tried = build_student_options(replace(planned, tried_course=tried_for))
            result = _with_the_rest(tried_for, tried, result)

        locked.alternatives = result["alternatives"]
        locked.generated_inputs = {
            "version": locked.version,
            **selection,
            "keep_current_sections": keep,
            "baseline": baseline,
            "academic_year": year,
            "term": term,
            "unplaced": [
                *(
                    {
                        "course_code": item.code,
                        "reason_code": item.reason_code,
                        "reason": "",
                        "missing": list(item.missing),
                    }
                    for item in plan.refused
                ),
                *result["unplaced"],
            ],
            "swap_suggestions": result.get("swap_suggestions") or [],
            "tried_for": tried_for,
            "without_section_ids": list(full),
            "generated_count": result["generated"],
            "fingerprint": generation_fingerprint(
                version=locked.version,
                academic_year=year,
                term=term,
                keep_current_sections=keep,
                baseline=baseline,
                **selection,
            ),
        }
        locked.generated_at = timezone.now()
        locked.generated_version = locked.version
        locked.generation_schema_version = GENERATION_SCHEMA_VERSION
        # Consumed only now — after the solver returned and the result is about to
        # be committed alongside it.
        locked.rebuild_token_hash = ""
        locked.rebuild_token_version = 0
        locked.rebuild_token_expires_at = None
        locked.save()
        return locked


def select_alternative(draft: PlannerDraft, key: Any) -> PlannerDraft:
    """Record a preference. NOT a registration, and nothing here writes one.

    The key is resolved against the alternatives stored on THIS draft's current
    generation, so a client cannot name a timetable that was never offered — or one
    from a generation the student has since edited away from.

    Locked and version-guarded like every other mutator: read unlocked, the
    membership check and the write straddle a concurrent generation, and the
    preference survives pointing at a timetable that is no longer on offer.
    """
    with transaction.atomic():
        locked = _lock(draft)
        _require_live(locked)
        if not locked.has_current_generation:
            raise DraftError("لا توجد جداول مقترحة معروضة للاختيار منها حاليًا.")

        offered = {str(a.get("key")) for a in locked.alternatives}
        if str(key) not in offered:
            raise DraftError("هذا الجدول ليس ضمن الجداول المقترحة المعروضة حاليًا.")

        updated = PlannerDraft.objects.filter(
            pk=locked.pk, version=locked.version, generated_version=locked.generated_version
        ).update(selected_alternative=str(key), selected_at=timezone.now())
        if not updated:
            raise DraftConflict(
                "تغيّرت الجداول المقترحة أثناء اختيارك. أعد تحميل الصفحة، ثم اختر من جديد."
            )
        locked.refresh_from_db()
        return locked


def _require_live(draft: PlannerDraft) -> None:
    if not draft.is_live:
        raise DraftExpired(
            "انتهت صلاحية مساحة التخطيط. افتح أداة التخطيط من جديد من قائمة "
            "مقرراتك؛ فقد تكون بيانات الشُعب قد تغيّرت منذ فتح المساحة السابقة.",
            "This plan is too old. Open the planner again from the list of your courses: the"
            " sections may have changed since.",
        )


__all__ = [
    "add_course",
    "ConfirmationRequired",
    "DraftConflict",
    "DraftError",
    "DraftExpired",
    "DraftRejected",
    "GENERATION_SCHEMA_VERSION",
    "create_draft",
    "credit_ceiling",
    "edit_draft",
    "generate",
    "generation_fingerprint",
    "generation_is_stale",
    "issue_rebuild_token",
    "latest_draft",
    "open_draft",
    "owned_draft",
    "planning_term",
    "select_alternative",
]
