from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from copy import deepcopy

from django.db.models import Q, QuerySet

from core.models import (
    Course,
    ElectiveCourse,
    ProgrammeRequirement,
    Student,
    StudentCourse,
    StudentTermSection,
    TermSection,
)
from core.services import real_sections
from core.services.course_identity import (
    SharedCodes,
    planner_course_key,
    programme_course_names,
)
from core.services.elective_validation import programme_variants
from core.services.section_programmes import (
    normalize_section_program,
    reconcile_observed_section_programs,
)
from core.services.student_helpers import normalize_code
from core.services.student_plan import is_online
from core.services.term_electives import SIDES, offered_in_any_term
from core.services.timetable_snapshots import (
    EXPECTED_TIMETABLE_SOURCE_PREFIX,
    REGISTRAR_SOURCES,
    Snapshot,
    SnapshotClass,
    classify_source,
)
from core.services.timetable_snapshots import (
    select as select_snapshot_rows,
)
from core.services.timetable_snapshots import (
    timetable_snapshot_kind as _timetable_snapshot_kind,
)

_ARABIC_LETTER_RE = re.compile(r"[\u0621-\u064a]")
_ARABIC_PLAN_NAME_BY_ENGLISH = {
    "ARTIFICIAL INTELLIGENCE FOR CYBERSECURITY": "الذكاء الاصطناعي للأمن السيبراني",
    "COMPUTER NETWORKS": "شبكات الحاسب",
    "COMPUTING ETHICS AND SOCIETY": "الحوسبة وأخلاقيات المهنة والمجتمع",
    "GRADUATION PROJECT I": "مشروع التخرج (1)",
    "GRADUATION PROJECT II": "مشروع التخرج (2)",
    "INTRO TO PARALLEL COMPUTING": "مقدمة في الحوسبة المتوازية",
    "INTRODUCTION TO PARALLEL COMPUTING": "مقدمة في الحوسبة المتوازية",
    "OPERATING SYSTEMS": "نظم التشغيل",
    "PROGRAM ELECTIVE I": "مقرر اختياري في البرنامج (1)",
    "PROGRAM ELECTIVE COURSE I": "مقرر اختياري في البرنامج (1)",
    "PROGRAM ELECTIVE COURSE II": "مقرر اختياري في البرنامج (2)",
    "PROGRAM ELECTIVE COURSE III": "مقرر اختياري في البرنامج (3)",
}


def arabic_term_section_course_names(
    course_codes: object, *, program: object = ""
) -> dict[str, str]:
    """Return Arabic course names observed in authoritative section data.

    ``Course.description`` is retained as the catalogue's original-language
    value.  Student Arabic pages may prefer this separate map without rewriting
    either table or making an English response lose its English name.  When
    several sections carry spelling variants, the name used by the most sections
    wins; ties are deterministic.

    With the ``program`` of a student, a code is the course in that plan
    (`SharedCodes`): the sections of another one with the same code are left
    aside, and a name known in both languages needs no section at all.
    """
    codes = {
        normalize_code(value)
        for value in (course_codes if isinstance(course_codes, list | tuple | set) else [])
        if normalize_code(value)
    }
    if not codes:
        return {}

    predicate = Q()
    for code in sorted(codes):
        predicate |= Q(course_key__iexact=code)

    sections = real_sections.of_any_term().filter(predicate)
    known: dict[str, str] = {}
    if program:
        shared = SharedCodes(codes)
        sections = sections.exclude(pk__in=shared.others(program))
        known = shared.in_arabic(program)

    candidates: dict[str, Counter[str]] = defaultdict(Counter)
    for raw_code, raw_name in sections.values_list("course_key", "course_name"):
        code = normalize_code(raw_code)
        name = " ".join(str(raw_name or "").split())
        if code in codes and name and _ARABIC_LETTER_RE.search(name):
            candidates[code][name] += 1

    return {
        code: sorted(counts, key=lambda name: (-counts[name], len(name), name))[0]
        for code, counts in candidates.items()
        if counts
    } | known


def prefer_arabic_timetable_course_names(rows: list[dict]) -> list[dict]:
    """Copy timetable rows, preferring Arabic names without mutating stored data.

    A row whose own section has an Arabic name keeps it. What the other sections of its code are
    called may be the name of another course.
    """

    def code_of(row: dict) -> str:
        return normalize_code(row.get("course_key") or row.get("course_code") or "")

    def own(row: dict) -> str:
        return str(row.get("course_name") or "")

    names = arabic_term_section_course_names(
        [code_of(row) for row in rows if not _ARABIC_LETTER_RE.search(own(row))]
    )
    return [
        {
            **row,
            "course_name": own(row)
            if _ARABIC_LETTER_RE.search(own(row))
            else names.get(code_of(row)) or own(row),
        }
        for row in rows
    ]


def prefer_english_timetable_course_names(rows: list[dict], program: object) -> list[dict]:
    """Copy timetable rows for a page in English: the registrar names a section in Arabic.

    The plan of the student comes first, then the course table. That one has a single name for a
    code, so where a code stands for two courses it is not asked. A name nobody has in English
    stays as it is.
    """

    def code_of(row: dict) -> str:
        return normalize_code(row.get("course_key") or row.get("course_code") or "")

    def in_arabic(name: object) -> bool:
        return bool(_ARABIC_LETTER_RE.search(str(name or "")))

    wanted = {code_of(row) for row in rows if in_arabic(row.get("course_name"))} - {""}
    if not wanted:
        return rows
    names = programme_course_names(program, wanted)
    left = wanted - set(names)
    if left:
        shared = SharedCodes(left)
        for raw, name in Course.objects.filter(course_code__in=sorted(left)).values_list(
            "course_code", "description"
        ):
            code = normalize_code(raw)
            if code not in shared:
                names[code] = str(name or "").strip()
    english = {code: name for code, name in names.items() if name and not in_arabic(name)}
    return [
        {**row, "course_name": english.get(code_of(row), row.get("course_name"))}
        if in_arabic(row.get("course_name"))
        else row
        for row in rows
    ]


def prefer_arabic_course_names_in_payload(payload: dict) -> dict:
    """Copy a nested student payload and prefer authoritative Arabic names.

    Graduation and advisor payloads carry course objects at several depths.  A
    recursive presentation adapter keeps their academic calculations untouched
    while applying the same locale rule as timetable rows.
    """
    copied = deepcopy(payload)
    codes: set[str] = set()

    def collect(value: object) -> None:
        if isinstance(value, dict):
            code = normalize_code(value.get("course_code") or value.get("code") or "")
            if code:
                codes.add(code)
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    collect(copied)
    program = str(copied.get("program") or "").strip()
    names = arabic_term_section_course_names(codes, program=program)
    if program:
        for raw_code, raw_name in ProgrammeRequirement.objects.filter(
            program__iexact=program,
            course_code__in=codes,
        ).values_list("course_code", "course_name"):
            code = normalize_code(raw_code)
            plan_name = " ".join(str(raw_name or "").split())
            if not code or code in names or not plan_name:
                continue
            if _ARABIC_LETTER_RE.search(plan_name):
                names[code] = plan_name
                continue
            translated = _ARABIC_PLAN_NAME_BY_ENGLISH.get(plan_name.upper())
            if translated:
                names[code] = translated

    def apply(value: object) -> None:
        if isinstance(value, dict):
            code = normalize_code(value.get("course_code") or value.get("code") or "")
            arabic_name = names.get(code, "")
            if arabic_name:
                if "name" in value:
                    value["name"] = arabic_name
                if "course_name" in value:
                    value["course_name"] = arabic_name
            for child in value.values():
                apply(child)
        elif isinstance(value, list):
            for child in value:
                apply(child)

    apply(copied)
    return copied


def snapshot_class_filter(snapshot_class: SnapshotClass) -> Q:
    """The database predicate matching one provenance class.

    Deliberately mirrors :func:`timetable_snapshots.classify_source` rather than
    re-deriving the rule: a delete that classifies rows differently from the reader
    removes rows a screen is still showing. ``REGISTRAR`` and ``WORKING`` both
    exclude the expected prefix explicitly, so a source that somehow matched both
    lists cannot be caught by two classes at once.

    ``WORKING`` names NULL explicitly. ``source`` is not nullable and no NULL exists
    today, but SQL's ``NOT LIKE`` is NULL — not true — for a NULL column, so a NULL
    row would match no class here while ``classify_source`` calls it WORKING in
    Python. The two rules disagreeing is precisely the state in which a row belongs
    to no writer and is never cleaned up again.
    """
    expected = Q(source__istartswith=EXPECTED_TIMETABLE_SOURCE_PREFIX)
    registrar = Q()
    for value in sorted(REGISTRAR_SOURCES):
        registrar |= Q(source__iexact=value)
    if snapshot_class is SnapshotClass.EXPECTED:
        return expected
    if snapshot_class is SnapshotClass.REGISTRAR:
        return registrar & ~expected
    return Q(source__isnull=True) | (~expected & ~registrar)


def registered_rows(academic_year: str, term: str) -> QuerySet[StudentTermSection]:
    """What the registrar recorded for the term, and nothing else."""
    return real_sections.links_of_term(academic_year, term).filter(
        snapshot_class_filter(SnapshotClass.REGISTRAR)
    )


# Sections at the student's branch are gender-segregated and labelled with a
# leading gender tag, e.g. "M7" and "F3".  "YM*" and "YF*" are NOT alternate
# spellings of those cohorts: they belong to another university branch and must
# never enter this portal's student catalogues or proposals.  A genuinely shared
# label such as "ONLINE" remains available to both cohorts.

OTHER_BRANCH_SECTION_COHORT = "OTHER_BRANCH"


def normalize_section_label(value: object) -> str:
    """One spelling for a section label: trimmed, upper, inner spaces removed.

    Issue #54's three cohort classifiers disagree on " M1" precisely because
    each normalises privately; every comparison of section labels must go
    through here (answer_consistency mirrors this with a local copy plus a
    parity test, to stay import-free of Django).

    Leading zeros are deliberately NOT folded: the audited production F01-F04
    were inventions inside a fully fabricated timetable table - the catalogue's
    98 real labels contain no zero-padded form - so F01 must stay distinct from
    F1 and be flagged by the answer checker, never whitelisted by a fold.
    """
    return "".join(str(value or "").split()).upper()


def is_other_branch_section_label(section_label: object) -> bool:
    """Whether ``section_label`` names the excluded YM/YF branch."""
    label = str(section_label or "").strip().upper()
    return label.startswith(("YM", "YF"))


def section_gender(section_label: str) -> str:
    """Classify the cohort encoded in a section label.

    Returns ``M``/``F`` for this branch, ``OTHER_BRANCH`` for ``YM*``/``YF*``,
    and ``""`` only for genuinely shared labels.  The explicit other-branch
    sentinel is important: several visibility readers intentionally accept
    ``""`` as shared, so collapsing YM/YF to blank would leak those sections.
    """
    s = (section_label or "").strip().upper()
    if is_other_branch_section_label(s):
        return OTHER_BRANCH_SECTION_COHORT
    return s[0] if s[:1] in ("M", "F") else ""


def cohort_of_student_section(value: object) -> str:
    """A student's cohort ('M'/'F') from the value of ``Student.section``, else ''.

    The one reading of a student's recorded gender, for a row already in hand;
    ``student_gender`` applies it to a student id.
    """
    g = str(value or "").strip().upper()
    return g if g in ("M", "F") else ""


def _sits_in(cohort: str, section_label: object) -> bool:
    """Whether a registration in that section is one of this student's side.

    Never in a section of another branch, and in one of the other side only while the student's
    own (``cohort``) is not on file.
    """
    of = section_gender(str(section_label or ""))
    if of == OTHER_BRANCH_SECTION_COHORT:
        return False
    return not (cohort and of and of != cohort)


def sides_on_file(student_ids: Collection[int]) -> dict[int, str]:
    """The side of each of many students, as `student_gender` says it of one."""
    rows = Student.objects.filter(student_id__in=student_ids).values_list("student_id", "section")
    return {student_id: cohort_of_student_section(section) for student_id, section in rows}


def student_gender(student_id: int | str) -> str:
    """Return the student's cohort gender ('M'/'F') from Student.section, else ''."""
    try:
        sid = int(student_id)
    except (TypeError, ValueError):
        return ""
    sec = Student.objects.filter(student_id=sid).values_list("section", flat=True).first()
    return cohort_of_student_section(sec)


class UnknownStudentGender(Exception):
    """Raised when a student's cohort cannot be resolved and must not be guessed."""


def gender_section_filter(gender: str) -> Q:
    """Build a Q() keeping only sections a ``gender`` student may take.

    Keeps the student's own gender sections PLUS genuinely ungendered sections.
    YM/YF rows belong to another branch and are excluded for every caller,
    including a staff catalogue with no student in scope.

    Blank gender means the intentional staff/no-student view and returns every
    local-branch/shared section. An invalid non-blank gender fails closed. Callers
    acting on behalf of a named student must first use
    :func:`student_gender_strict`, which refuses an unresolved student cohort.
    """
    g = (gender or "").strip().upper()
    other_branch = Q(section__istartswith="YM") | Q(section__istartswith="YF")
    if not g:
        return ~other_branch
    if g not in ("M", "F"):
        return Q(pk__in=[])
    gendered = Q(section__istartswith="M") | Q(section__istartswith="F")
    return (Q(section__istartswith=g) | ~gendered) & ~other_branch


def section_is_available_to_student(section: TermSection, *, student_id: int | str) -> bool:
    """Whether this student's cohort may take this section.

    THE canonical per-section answer, and the one every surface must call — the
    planner, the chat hand-off, and whatever comes next. `gender_section_filter`
    answers the same question for a queryset; this answers it for a row, and the
    two deliberately share `section_gender` so they cannot drift apart.

    The rule that must not be re-implemented anywhere else: M/F sections must
    match ``Student.section``, YM/YF sections are always excluded as another
    branch, and a genuinely shared label is open to everyone. Spelling that out
    at a call site would let a later coding change split the surfaces apart.

    Refuses rather than guesses for an unresolvable student, for the same reason
    `student_gender_strict` does: every real section is gendered, so an all-pass
    fallback is not a partial failure but a complete one.
    """
    required = student_gender_strict(student_id)
    student_program = (
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
    )
    in_it = (
        getattr(section, "closed", False)
        and StudentTermSection.objects.filter(
            student_id=student_id, term_section_id=section.pk, source__in=REGISTRAR_SOURCES
        ).exists()
    )
    return section_is_open_to(section, cohort=required, program=student_program, in_it=in_it)


def section_is_open_to(
    section: TermSection,
    *,
    cohort: str,
    program: object,
    shared: SharedCodes | None = None,
    in_it: bool = False,
) -> bool:
    """The rule of `section_is_available_to_student`, for a caller that has read the student
    already and asks of many sections. The section's programme links are read as prefetched, and
    ``shared`` is read once for all of them. Whoever is registered in a closed section
    (``in_it``) keeps it.
    """
    allowed = section_gender(getattr(section, "section", "") or "")
    if allowed and allowed != cohort:
        return False

    # The registrar has closed it: nobody new can be in it.
    if getattr(section, "closed", False) and not in_it:
        return False

    # Scenario-owned sections belong to the planner scenario. Programme links
    # describe only the shared, current global section snapshot.
    if getattr(section, "scenario_id", None) is not None:
        return True

    wanted = normalize_section_program(program)
    if not wanted:
        # A student-scoped request must never degrade to an all-programme
        # catalogue merely because the profile is incomplete.
        return False

    # Known-programme students fail closed: an unassigned global section must
    # not leak into their choices merely because its course code is familiar.
    links = getattr(section, "program_links", None)
    if not links or all(link.program != wanted for link in links.all()):
        return False

    # Nor merely because it was marked for them: the code may be the code of two courses, and
    # this section one of the other.
    shared = shared or SharedCodes([section_course_key(section)])
    return section.pk not in shared.others(wanted)


def student_gender_strict(student_id: int | str) -> str:
    """Return the student's cohort, or raise rather than fall back to all-pass.

    ``student_gender`` returns "" for a student with no ``Student`` row. Feeding
    that "" into ``gender_section_filter`` returns the whole local catalogue, so a
    student whose record is missing would be shown the other cohort's sections.
    (When this rule was written, 722 of the then-3,807 ``StudentTermSection`` ids
    had no ``Student`` row; today's data has none — the guard is why.)

    Use this wherever the query is on behalf of a NAMED student. Keep plain
    ``student_gender`` only for staff browsing with no student in scope, where
    all-pass is the intended behaviour.
    """
    g = student_gender(student_id)
    if g not in ("M", "F"):
        raise UnknownStudentGender(
            f"Cannot resolve the cohort (M/F) for student {student_id}. Refusing to "
            "query sections, because an unresolved cohort would return the other "
            "cohort's sections rather than none."
        )
    return g


def section_course_key(term_section: TermSection) -> str:
    """A section's course code, as the timetable reader derives it.

    The stored key when there is one; otherwise code plus number, unless an
    import wrote the whole code into both fields.
    """
    key = normalize_code(getattr(term_section, "course_key", "") or "")
    if key:
        return key
    code = normalize_code(getattr(term_section, "course_code", "") or "")
    number = normalize_code(getattr(term_section, "course_number", "") or "")
    if code and number and number != code:
        return normalize_code(f"{code}{number}")
    return code or number


#: The name the exam modules import.
_section_course_key = section_course_key


def _names_course(course_key: str, row_identity: str) -> bool:
    """Whether a catalogue row describes the course ``course_key`` stands for.

    Both are ``planner_course_key`` identities of one code. They are the same
    course unless BOTH carry a name and the names differ: a bare key says only
    the code, so there is nothing to tell apart.
    """
    return "::" not in course_key or "::" not in row_identity or course_key == row_identity


def programme_course_credits(program: object, course_keys: Iterable[object]) -> dict[str, int]:
    """Credit hours of each course a student of ``program`` holds a section of.

    The order is the graduation forecast's (``planner_graduation``): the
    student's own plan, then the programme's elective catalogue, then the course
    table. The plan alone is not enough. A course taken against an elective slot
    (AI463 for the slot AI1) or a general-studies elective is in no plan, and the
    plan-only lookup this replaces counted each of those as 0 credit hours.

    A course is CODE::NAME, never the bare code (``course_identity``). So a key
    that carries a name takes its hours only from a row that names the same
    course, and one no row names stays 0: CS112::PROGRAMMING_II is never given
    the hours of CS112::PROGRAMMING_I. A bare key is looked up by its code. The
    plan and the elective catalogue are read for this programme only, where a
    code is one course; the course table holds one row per code, which is why it
    comes last.

    A course the plan names keeps the plan's figure, 0 when the plan records
    none. Every key asked for is in the result; 0 means no source knows the hours.
    """
    keys = {key for key in (normalize_code(raw) for raw in course_keys) if key}
    if not keys:
        return {}
    programme = str(program or "").strip()
    plan: dict[str, tuple[str, int]] = {}
    if programme:
        for code, name, hours in ProgrammeRequirement.objects.filter(
            program__iexact=programme,
        ).values_list("course_code", "course_name", "credit_hours"):
            norm = normalize_code(code)
            if norm:
                plan[norm] = (planner_course_key(norm, name), hours or 0)

    credits: dict[str, int] = {}
    outside_plan: dict[str, list[str]] = defaultdict(list)
    for key in sorted(keys):
        code = key.partition("::")[0]
        in_plan = plan.get(code)
        if in_plan is not None and _names_course(key, in_plan[0]):
            credits[key] = in_plan[1]
        else:
            credits[key] = 0
            outside_plan[code].append(key)
    if not outside_plan:
        return credits

    # Electives first: a list keeps the order, so the programme's own catalogue
    # answers before the one-row-per-code course table does.
    catalogue: dict[str, list[tuple[str, int]]] = defaultdict(list)
    if programme:
        for code, name, hours in ElectiveCourse.objects.filter(
            programme__iexact=programme,
            course_code__in=sorted(outside_plan),
            credit_hours__gt=0,
        ).values_list("course_code", "course_name", "credit_hours"):
            norm = normalize_code(code)
            catalogue[norm].append((planner_course_key(norm, name), int(hours)))
    for code, name, hours in Course.objects.filter(
        course_code__in=sorted(outside_plan),
        credit_hours__gt=0,
    ).values_list("course_code", "description", "credit_hours"):
        norm = normalize_code(code)
        catalogue[norm].append((planner_course_key(norm, name), int(hours)))

    for code, code_keys in outside_plan.items():
        for key in code_keys:
            credits[key] = next(
                (hours for identity, hours in catalogue[code] if _names_course(key, identity)),
                0,
            )
    return credits


def ensure_student_section_schema() -> None:
    # Schema is managed by Django migrations.
    # Keep this function as a compatibility no-op for existing call sites.
    return


def timetable_snapshot_kind(rows: list[dict[str, object]]) -> str:
    """Kept as a re-export so the modules that refuse on ``"mixed"`` keep importing
    it from here. The rule itself lives in ``timetable_snapshots``."""
    return _timetable_snapshot_kind(rows)


def get_student_term_baseline(
    student_id: int | str,
    academic_year: str,
    term: str,
    *,
    snapshot: Snapshot,
) -> list[dict[str, object]]:
    """One student's term, one row per MEETING, restricted to ``snapshot``.

    ``snapshot`` is keyword-only and REQUIRED. A term may now hold an expected plan
    and the registrar's snapshot at the same time, and the two say different things
    about the same student; there is no default that is right for both a screen
    asserting "you are registered in" and a solver asking "when are you busy". A
    call site that has not chosen fails with ``TypeError`` rather than receiving
    whichever set happens to be larger. See ``core.services.timetable_snapshots``.

    The rows are filtered in Python rather than by ``source`` in the query on
    purpose: ``Snapshot.EFFECTIVE`` is a decision about the whole set — registrar
    evidence supersedes a forecast for the same term — and cannot be expressed as a
    row predicate without first knowing which classes the term holds.
    """
    if not isinstance(snapshot, Snapshot):
        raise TypeError(f"snapshot must be a Snapshot, got {snapshot!r}")
    sts_qs = (
        real_sections.links_of_term(academic_year, term)
        .filter(student_id=student_id)
        .select_related("term_section")
        .prefetch_related("term_section__meetings")
    )

    # Student.section is the authoritative local cohort.  Keep the raw foreign-
    # branch rows in storage for audit, but never promote them into a student-
    # facing baseline.  Filtering before ``select_snapshot_rows`` is essential:
    # if the only registrar rows are YM/YF, the student's valid expected snapshot
    # must remain selectable rather than being hidden by unusable registrar data.
    student_profile = (
        Student.objects.filter(student_id=student_id).values("program", "section").first() or {}
    )
    student_program = student_profile.get("program")
    raw_student_cohort = str(student_profile.get("section") or "").strip().upper()
    student_cohort = raw_student_cohort if raw_student_cohort in ("M", "F") else ""

    visible: list[tuple[StudentTermSection, str]] = []
    for sts in sts_qs.order_by(
        "term_section__course_code",
        "term_section__course_number",
        "term_section__section",
    ):
        if _sits_in(student_cohort, sts.term_section.section):
            visible.append((sts, _section_course_key(sts.term_section)))

    # Every reader sums ``credits`` as the student's load, so a course outside the
    # plan must carry its real hours here, not 0.
    credit_map = programme_course_credits(student_program, [key for _sts, key in visible])

    out: list[dict[str, object]] = []
    for sts, course_key_norm in visible:
        ts = sts.term_section
        credits = credit_map.get(course_key_norm, 0)

        meetings_list = sorted(ts.meetings.all(), key=lambda m: (m.day, m.start_time))
        if meetings_list:
            for m in meetings_list:
                out.append(
                    {
                        "course_code": course_key_norm,
                        "course_key": course_key_norm,
                        "course_name": ts.course_name or "",
                        "course_number": "",
                        "section": ts.section or "",
                        "registered_count": ts.registered_count
                        if ts.registered_count is not None
                        else None,
                        "credits": credits,
                        "day": m.day or "",
                        "start_time": m.start_time or "",
                        "end_time": m.end_time or "",
                        "room": m.room or "",
                        "online": is_online(m.building),
                        "instructor": m.instructor or "",
                        "term_section_id": ts.id,
                        "source": sts.source or "mapped",
                    }
                )
        else:
            out.append(
                {
                    "course_code": course_key_norm,
                    "course_key": course_key_norm,
                    "course_name": ts.course_name or "",
                    "course_number": "",
                    "section": ts.section or "",
                    "registered_count": ts.registered_count
                    if ts.registered_count is not None
                    else None,
                    "credits": credits,
                    "day": "",
                    "start_time": "",
                    "end_time": "",
                    "room": "",
                    "online": False,
                    "instructor": "",
                    "term_section_id": ts.id,
                    "source": sts.source or "mapped",
                }
            )
    return [dict(row) for row in select_snapshot_rows(out, snapshot)]


def _registered_before(
    student_ids: Collection[int], running: tuple[str, str]
) -> dict[int, set[str]]:
    """The codes of the courses each student is registered in on file, in an earlier term."""
    year, term = running
    earlier = (
        real_sections.links_of_any_term()
        .filter(snapshot_class_filter(SnapshotClass.REGISTRAR), student_id__in=student_ids)
        .filter(Q(academic_year__lt=year) | Q(academic_year=year, term__lt=term))
        .select_related("term_section")
    )
    found: dict[int, set[str]] = defaultdict(set)
    for link in earlier:
        found[link.student_id].add(section_course_key(link.term_section).partition("::")[0])
    return found


def _of_the_running_term(
    studied: list[StudentCourse], before: Collection[str], *, registered_now: bool
) -> list[StudentCourse]:
    """Of the courses that the record calls studied beside this term's registration, those of now.

    "Studying" names no term. Only a page of the running term sets it, and the first one shows the
    result of every course of the term before. So where a course registered in an earlier term
    (one of ``before``) has none yet, nobody has read the student since the terms changed, and all
    of these courses are of that time.

    A course taken again has its old mark. That is the result of the earlier registration, unless
    nothing is registered now: then the earlier registration is this very try.
    """
    earlier = [sc for sc in studied if normalize_code(sc.course.course_code) in before]
    if any(sc.mark is None and not sc.grade for sc in earlier):
        return []
    return studied if registered_now else [sc for sc in studied if sc not in earlier]


def append_unmapped_studying_courses(
    student_id: int | str,
    baseline: list[dict[str, object]],
    *,
    academic_year: object,
    term: object,
    studying_rows: list[StudentCourse] | None = None,
    student_program: str | None = None,
    credit_map: dict[str, int] | None = None,
    running: tuple[str, str] | None = None,
    before: Collection[str] | None = None,
    offered: Iterable[tuple[str, str, str]] | None = None,
) -> list[dict[str, object]]:
    """Keep registered-course totals honest when section mappings are partial.

    ``baseline`` is of that year and term. Nothing is added to a term that is over or to come:
    what is being studied now is not in it. ``running`` is `real_sections.running`, when the
    caller has asked it. ``before`` (`_registered_before`) and ``offered`` (`_offered_to`, for
    the student's side) are for the caller who asks of many students and has read them once
    (`courses_taken_now`).
    """
    running = running or real_sections.running()
    if (str(academic_year), str(term)) != tuple(running):
        return list(baseline)
    resolved_studying_rows = (
        studying_rows
        if studying_rows is not None
        else list(
            StudentCourse.objects.filter(
                student_id=student_id,
                status__iexact="studying",
            )
            .select_related("course")
            .order_by("course__course_code")
        )
    )
    if not resolved_studying_rows:
        return list(baseline)
    if student_program is None and credit_map is None:
        student_program = (
            Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
        )

    resolved_credit_map: dict[str, int] = dict(credit_map or {})
    if student_program and credit_map is None:
        for code, credits in ProgrammeRequirement.objects.filter(
            program__iexact=student_program,
        ).values_list("course_code", "credit_hours"):
            norm = normalize_code(code)
            if norm:
                resolved_credit_map[norm] = credits or 0

    seen_codes: set[str] = set()
    for row in baseline:
        code = normalize_code(row.get("course_key") or row.get("course_code") or "")
        if code:
            seen_codes.add(code.partition("::")[0])
    registered_now = any(
        classify_source(row.get("source")) is SnapshotClass.REGISTRAR for row in baseline
    )

    out = list(baseline)
    beside: list[StudentCourse] = []
    for sc in resolved_studying_rows:
        code = normalize_code(sc.course.course_code)
        if code and code not in seen_codes:
            seen_codes.add(code)
            beside.append(sc)
    if not beside:
        return out
    if before is None:
        before = _registered_before([int(student_id)], running).get(int(student_id), set())
    appended: list[tuple[Course, str, int]] = []
    for sc in _of_the_running_term(beside, before, registered_now=registered_now):
        code = normalize_code(sc.course.course_code)
        credits = resolved_credit_map.get(code, sc.course.credit_hours or 0)
        appended.append((sc.course, code, int(credits or 0)))

    carried = _slots_carried_by_their_course(
        student_id,
        student_program,
        baseline,
        appended,
        plan_codes=set(resolved_credit_map),
        offered=offered,
    )
    for course, code, credits in appended:
        out.append(
            {
                "course_code": course.course_code or code,
                "course_key": code,
                "course_name": course.description or "",
                "course_number": "",
                "section": "",
                "registered_count": None,
                "credits": 0 if code in carried else credits,
                "day": "",
                "start_time": "",
                "end_time": "",
                "room": "",
                "online": False,
                "instructor": "",
                "term_section_id": None,
                "source": "fallback_studying",
            }
        )

    return out


def _offered_to(side: str) -> list[tuple[str, str, str]]:
    """The programme, the elective of its plan and the course of every mapping of that side.

    Where no side is on file, either side's list may have marked a slot as studying, and the
    course in the timetable is no second registration because of that: both are read.
    """
    return [
        row
        for one in ((side,) if side else SIDES)
        for row in offered_in_any_term(one).values_list(
            "programme", "placeholder_code", "elective__course_code"
        )
    ]


def _slots_carried_by_their_course(
    student_id: int | str,
    student_program: str | None,
    baseline: list[dict[str, object]],
    appended: list[tuple[Course, str, int]],
    *,
    plan_codes: set[str],
    offered: Iterable[tuple[str, str, str]] | None = None,
) -> set[str]:
    """The studying elective slots whose hours a counted course already carries.

    ``elective_resolver`` marks an elective slot of the plan (AI1) as studying
    once the department's mapping names a course in the student's timetable for
    it (AI463). The slot is then how the plan names that course, not a second
    registration. The course carries its own hours, so the slot adds none:
    counting both charged one course twice. A slot keeps the plan's hours only
    when no course mapped to it is counted with hours of its own.

    The mapping is read as the resolver reads it. A second-cohort programme also
    uses its base programme's rows; a course the plan lists as a row of its own
    is that row and never a slot's filler; and one course fills one slot, so two
    studying slots that name the same course do not both lose their hours.
    The mappings of the student's side are read, and those of every term: the
    studying mark carries no term, and the resolver withdraws it when the timetable
    stops backing it.
    """
    if not appended:
        return set()
    programme = student_program or (
        Student.objects.filter(student_id=student_id).values_list("program", flat=True).first()
    )
    if not programme:
        return set()
    variants = set(programme_variants(programme))
    studying = {code for _course, code, _hours in appended}
    mapped: dict[str, set[str]] = defaultdict(set)
    # Matched here, not in the query: these legacy text columns hold case and
    # spacing variants (``elective_validation.ElectiveSelection``). The table is
    # one row per offered elective per term.
    if offered is None:
        offered = _offered_to(student_gender(student_id))
    for owner, slot, elective in offered:
        slot, course = normalize_code(slot), normalize_code(elective)
        if normalize_code(owner) in variants and slot in studying and course not in plan_codes:
            mapped[slot].add(course)
    if not mapped:
        return set()

    counted = {code for _course, code, hours in appended if hours > 0 and code not in mapped}
    for row in baseline:
        hours = row.get("credits")
        if isinstance(hours, int) and hours > 0:
            key = normalize_code(row.get("course_key") or row.get("course_code") or "")
            counted.add(key.partition("::")[0])

    carried: set[str] = set()
    used: set[str] = set()
    for slot in sorted(mapped):
        carrier = next((code for code in sorted(mapped[slot] & counted) if code not in used), None)
        if carrier is not None:
            used.add(carrier)
            carried.add(slot)
    return carried


def courses_taken_now(
    program: str,
    studied: Mapping[int, Collection[str]],
    running: real_sections.Term,
    *,
    sides: Mapping[int, str],
    plan_hours: dict[str, int],
) -> dict[int, dict[str, int]]:
    """The courses of the running term with their hours, for many students in a few questions.

    ``studied`` names the students, all of ``program``, each with the codes that the record calls
    studied; ``sides`` has the side of each (`sides_on_file`); ``plan_hours`` are the hours of the
    plan's courses.

    Of one student `get_student_term_baseline` (``Snapshot.REGISTERED``) says the same, completed
    by `append_unmapped_studying_courses`. What a registration is, and what is added to it, is
    decided by the same functions here. Only the reading is for all the students at once.
    """
    links = (
        real_sections.links_of_term(*running)
        .filter(snapshot_class_filter(SnapshotClass.REGISTRAR), student_id__in=list(studied))
        .select_related("term_section")
    )
    held: dict[int, set[str]] = defaultdict(set)
    for link in links:
        key = section_course_key(link.term_section)
        if key and _sits_in(sides.get(link.student_id, ""), link.term_section.section):
            held[link.student_id].add(key)
    hours = programme_course_credits(program, {key for keys in held.values() for key in keys})
    taken = {sid: {key: hours[key] for key in sorted(keys)} for sid, keys in held.items()}

    # Whoever studies a course that none of their sections is of.
    beside = [
        sid
        for sid, codes in studied.items()
        if set(codes) - {key.partition("::")[0] for key in taken.get(sid, ())}
    ]
    if not beside:
        return taken
    studying_rows: dict[int, list[StudentCourse]] = defaultdict(list)
    for row in (
        StudentCourse.objects.filter(student_id__in=beside, status__iexact="studying")
        .select_related("course")
        .order_by("course__course_code")
    ):
        studying_rows[row.student_id].append(row)
    before = _registered_before(beside, running)
    offered = {side: _offered_to(side) for side in {sides.get(sid, "") for sid in beside}}
    for sid in beside:
        rows = append_unmapped_studying_courses(
            sid,
            [
                {"course_key": key, "credits": credits, "source": "scraper_timetable"}
                for key, credits in taken.get(sid, {}).items()
            ],
            academic_year=running.year,
            term=running.term,
            studying_rows=studying_rows[sid],
            student_program=program,
            credit_map=plan_hours,
            running=running,
            before=before.get(sid, set()),
            offered=offered[sides.get(sid, "")],
        )
        taken[sid] = {
            str(row["course_key"]): int(row["credits"] or 0)  # type: ignore[call-overload]
            for row in rows
        }
    return taken


def get_student_term_registration_summary(
    student_id: int | str,
    academic_year: str,
    term: str,
    *,
    baseline_rows: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Registered credit hours for THE TERM ASKED FOR, and how confident that is.

    Distinct from `virtual_advisor._current_term_registrations`, which reports what the
    student carries NOW: the running term, with the courses only the academic record
    knows of. That is right for adviser chat and wrong for a figure that names a term.
    Calling the private helper for one produced a real mismatch: the card showed
    1447/2's hours under 1448/1's label.

    NO ROWS IS NOT ZERO. With this schema, an empty baseline can mean the student
    registered nothing, or registration has not opened, or the import has not run,
    or section mappings are incomplete — and there is no term-level completeness
    marker to tell them apart. `known=False` lets the screen show «—», which is
    true in all four cases, rather than a zero that is only true in one.

    Credits are counted ONCE PER COURSE. The baseline is one row per MEETING, so
    summing rows would multiply a 3-hour course by its three weekly sessions.
    """
    # A caller that has already applied a student-facing visibility rule (for
    # example the cohort filter on the home timetable) can pass those exact rows.
    # The number and the visible timetable must never be derived from different
    # section sets. ``None`` means "load them"; an explicit empty list remains
    # honest no-evidence, not a request to fetch again.
    rows = (
        get_student_term_baseline(
            student_id,
            str(academic_year),
            str(term),
            # The function is named for registered credit hours and its result is
            # rendered under a label asserting the configured term. An expected plan
            # counted here would report hours the student has not registered.
            snapshot=Snapshot.REGISTERED,
        )
        if baseline_rows is None
        else baseline_rows
    )
    if not rows:
        return {
            "value": None,
            "known": False,
            "course_count": 0,
            "source": "no_term_registration_evidence",
            "academic_year": str(academic_year),
            "term": str(term),
        }

    credits_by_course: dict[str, int] = {}
    for row in rows:
        code = str(row.get("course_key") or row.get("course_code") or "").strip().upper()
        if not code:
            continue
        raw_credits = row.get("credits")
        credits = int(raw_credits) if isinstance(raw_credits, int | float | str) else 0
        credits_by_course.setdefault(code, credits)

    return {
        "value": sum(credits_by_course.values()),
        "known": True,
        "course_count": len(credits_by_course),
        "source": "timetable_sections",
        "academic_year": str(academic_year),
        "term": str(term),
    }


def replace_student_term_sections(
    student_id: int | str,
    academic_year: str,
    term: str,
    term_section_ids: list[int],
    source: str = "manual",
) -> dict[str, int]:
    """Replace this student's links OF ONE TERM, for the provenance class of ``source``.

    A writer may only destroy its own kind, in its own term. That is the whole rule. It lets an
    expected plan and the registrar's snapshot occupy one term together, and it keeps the
    registrations of a term that is over, or still being examined, when the next one is read:
    exam lists, the student's own timetable and every later question about that term rest on them.

    A section runs in one term, so one of another term is refused: its times would be shown under
    a term they do not belong to.

    Before, the scrape branch deleted ``Q(source=<scraper>) | Q(year, term)`` — the
    second half matching EVERY source for the scraped term, so the first scrape of
    a planned term deleted that term's imported plan. It was written deliberately
    ("when their own term is scraped, the same-term branch replaces them") under the
    old one-snapshot-per-term rule. Under the new rule the plan is not superseded by
    being scraped; it is the forecast the registration is compared against, and
    deleting it destroys the comparison the student portal exists to show.

    YM/YF section ids are always discarded because they belong to another branch; the
    returned ``excluded_other_branch`` count makes that decision observable to importers.
    """
    from django.db import transaction

    written_class = classify_source(source)
    requested_section_ids = list(dict.fromkeys(int(section_id) for section_id in term_section_ids))
    elsewhere = (
        real_sections.of_any_term()
        .filter(pk__in=requested_section_ids)
        .exclude(academic_year=str(academic_year), term=str(term))
        .first()
    )
    if elsewhere is not None:
        raise ValueError(f"{elsewhere} is no section of {academic_year}/{term}")
    other_branch_ids = set(
        TermSection.objects.filter(pk__in=requested_section_ids)
        .filter(Q(section__istartswith="YM") | Q(section__istartswith="YF"))
        .values_list("pk", flat=True)
    )
    normalized_section_ids = [
        section_id for section_id in requested_section_ids if section_id not in other_branch_ids
    ]
    with transaction.atomic():
        current_rows = real_sections.links_written_for(academic_year, term).filter(
            snapshot_class_filter(written_class), student_id=student_id
        )
        affected_section_ids = set(current_rows.values_list("term_section_id", flat=True))
        affected_section_ids.update(normalized_section_ids)
        current_rows.delete()

        objs = [
            StudentTermSection(
                student_id=int(student_id),
                academic_year=str(academic_year),
                term=str(term),
                term_section_id=int(sid),
                source=source,
            )
            for sid in normalized_section_ids
        ]
        StudentTermSection.objects.bulk_create(
            objs,
            # Registrar refreshes must never report a row that a uniqueness
            # conflict silently discarded. Legacy/manual planner callers retain
            # their historical ignore-conflicts behaviour outside this path.
            ignore_conflicts=written_class is not SnapshotClass.REGISTRAR,
        )
        reconcile_observed_section_programs(affected_section_ids)

    return {
        "inserted": len(normalized_section_ids),
        "excluded_other_branch": len(other_branch_ids),
    }


def clear_student_section_snapshot(
    student_id: int | str,
    *,
    academic_year: str,
    term: str,
) -> dict[str, int]:
    """Clear one student's REGISTRAR snapshot of one term. The expected plan always survives.

    Called when the portal confirms a verified student has no schedule in the term it was read
    for. Its answer names no term then, so the caller has to; the registrations of every other
    term stay.

    WHAT CHANGED, AND WHY

    This used to ALSO delete the expected plan for an explicitly supplied current
    term, on the reasoning that once that term is current an unregistered plan is
    stale. Under the one-snapshot-per-term rule that was the only way to stop a
    forecast being read as a registration. It is now exactly backwards: "the plan
    said five courses, the registrar recorded none" is the single most useful thing
    the expected-versus-registered comparison can tell a student or an adviser, and
    it is only expressible if the plan is still there to compare against. An empty
    registrar snapshot is now represented by the ABSENCE of registrar rows, which is
    unambiguous, rather than by deleting the other snapshot.

    Shared ``TermSection`` rows, meetings and scenario assignments always remain.
    """
    from django.db import transaction

    from core.services.real_sections import as_term

    with transaction.atomic():
        rows = registered_rows(*as_term(academic_year, term)).filter(student_id=student_id)
        affected_section_ids = set(rows.values_list("term_section_id", flat=True))
        deleted = rows.delete()[0]
        reconcile_observed_section_programs(affected_section_ids)
    return {"deleted": deleted}
