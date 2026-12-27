"""What a finished answer may not say, checked against the facts it was given.

WHY THIS IS NOT A CONTENT FILTER

Every check here runs over free Arabic and English prose, and a false positive does
not soften an answer — it REPLACES it with a referral. So the rule throughout is that
a violation must be provable from STRUCTURED evidence: a course code the tool results
do not contain, a section the payload never mentioned, a claim of a mutation the
server knows it did not perform. Where a check could only be made by reading the
sentence's meaning, it is either anchored on an identifier the prose must also carry,
or it is not implemented and says so.

The identifiers do most of the work. A timetable answer names course codes and
section labels, and those are exactly the things the server already holds as data —
so "did this answer invent a section" is a set comparison rather than a judgement.

WHAT IS DELIBERATELY WEAK, AND WHY IT IS STILL HERE

`SEAT_CLAIM` is the least sound of the legacy checks. The system holds no seat counts at all,
so any affirmative statement about availability is false — but a CORRECT answer
explains that limitation, and it uses the same word to do it. The check therefore
fires only on an affirmative seat phrase with no negator in front of it, and it is
the one most likely to need loosening after live evidence. It is included because the
alternative — no check at all on the one claim the data can never support — is worse,
and because a violation is logged with the phrase that triggered it, so a false
positive is diagnosable rather than mysterious.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import groupby
from typing import Any

from core.services import section_sentences
from core.services.arabic_text import normalise

#: One code per violation, so a trace can be read without parsing prose.
RETAINED_ADD_CONTRADICTION = "retained_and_added_contradiction"
INVENTED_OPTION_CONTENTS = "invented_option_contents"
UNSUPPORTED_STUDENT_REQUEST = "unsupported_student_request_provenance"
UNSUPPORTED_RECOMMENDATION = "unsupported_recommendation_provenance"
PREREQ_TO_REGISTRATION_LEAP = "prerequisites_read_as_registration_eligibility"
NOT_ON_FILE_TO_NOT_OFFERED = "not_on_file_read_as_not_offered"
SEAT_CLAIM = "seat_availability_claimed"
CREDIT_CAP_CONTRADICTION = "inconsistent_credit_cap"
CLAIMED_PLANNER_MUTATION = "claimed_planner_mutation"
CLAIMED_REGISTRATION_MUTATION = "claimed_registration_mutation"
REQUIRED_EVIDENCE_MISSING = "required_academic_evidence_missing"
REQUESTED_EVIDENCE_OMITTED = "requested_academic_evidence_omitted"
UNSUPPORTED_ACADEMIC_FACT = "unsupported_academic_fact"
TERMS_MIXED_UP = "a_fact_of_one_term_told_of_the_other"
EXACT_ACADEMIC_FIGURE_MISMATCH = "exact_academic_figure_mismatch"
POLICY_FIGURE_MISMATCH = "policy_figure_mismatch"

ALL_CHECKS = (
    RETAINED_ADD_CONTRADICTION,
    INVENTED_OPTION_CONTENTS,
    UNSUPPORTED_STUDENT_REQUEST,
    UNSUPPORTED_RECOMMENDATION,
    PREREQ_TO_REGISTRATION_LEAP,
    NOT_ON_FILE_TO_NOT_OFFERED,
    SEAT_CLAIM,
    CREDIT_CAP_CONTRADICTION,
    CLAIMED_PLANNER_MUTATION,
    CLAIMED_REGISTRATION_MUTATION,
    REQUIRED_EVIDENCE_MISSING,
    REQUESTED_EVIDENCE_OMITTED,
    UNSUPPORTED_ACADEMIC_FACT,
    TERMS_MIXED_UP,
    EXACT_ACADEMIC_FIGURE_MISMATCH,
    POLICY_FIGURE_MISMATCH,
)

#: The first V2 evidence postcondition deliberately covers only exact student facts
#: whose truth is already represented as typed capability output.  Widening this set
#: is an explicit product decision: free-form policy explanations and general advice
#: are not made "safe" by guessing their meaning with more regular expressions.
EXACT_FACT_TOOLS = frozenset(
    {
        "my_timetable",
        "recommend_courses",
        "my_progress",
        "graduation_progress",
        "build_timetable_proposal",
        "present_prior_artifact",
        # Both return typed student facts, which is the stated admission rule.
        # my_clash_free_sections is the ONLY tool that lists the sections of a
        # named course, so while it sat outside this set an answer built on it
        # received no checks at all - an invented code, section, time and room
        # in one sentence returned zero violations. That is the open defect
        # where the adviser invents sections and attributes them to "the
        # system". lookup_course likewise returns typed code/name/credits.
        # Free-form tools such as policy_lookup stay out, per the rule above.
        "my_clash_free_sections",
        "lookup_course",
        # The remaining typed student tools.  Each returns exact facts about
        # named courses, and while any of them sat outside this set an answer
        # built on it received no postconditions at all - the same hole the
        # my_clash_free_sections admission closed for section questions.
        "my_plan_by_term",
        "course_prerequisites",
        "course_choice_comparison",
        "feasible_course_replacements",
        "course_eligibility",
        "build_my_timetable",
        # V2.1 deterministic compound decisions. Each payload is a bounded,
        # typed join whose selected/ranked result must be visibly fulfilled;
        # treating these as free-form would reduce "the tool ran" to a false
        # semantic guarantee.
        "recommend_feasible_course_addition",
        "rank_current_course_drop_impact",
        "improve_current_timetable",
    }
)

#: Tools deliberately OUTSIDE the exact-fact postconditions, each for a stated
#: reason - never by omission.  A parity test asserts that every student-reachable
#: capability is in exactly one of these two sets, so the next capability added
#: cannot silently land unchecked.
FREE_FORM_TOOLS = frozenset(
    {
        # Identity/context surface; its prose fields are not exact-fact claims.
        "get_student_context",
        # Narrative prerequisite explanation; its typed core is covered by
        # course_prerequisites and my_progress.
        "why_course_locked",
        # Policy text is verified by the citation contract, not by token relations.
        "policy_lookup",
        # A yes/no adviser-assignment fact with no academic tokens.
        "my_advisor",
    }
)

#: Same shape as `advisor_intent._COURSE_CODE`, and deliberately a separate constant:
#: importing the router into a postcondition module would make a text check depend on
#: a routing decision, and these two must be able to disagree.
#:
#: NOT `\b`. Arabic letters are word characters, so there is no word boundary between
#: the conjunction and the code in «AI352 وAI371» — the second code was invisible to
#: every check in this module, which is a provenance check a model could walk past by
#: writing a conjunction. The boundary that matters here is a Latin letter or digit.
_COURSE_CODE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2,4}-?\d{3}(?![0-9])")

#: «شعبة M2» / "section M2" — a label only counts when a section word introduces it,
#: because "M2" alone is two characters and appears inside ordinary words.
#: A standalone negation word opening or inside the paragraph, word-anchored:
#: the first version used the substring negator list, and folding «الأحد»
#: yields «الاحد», whose substring «لا» made every Sunday sentence read as
#: negated and the whole check inert.  (An earlier comment blamed «إلى»; the
#: real culprit was the day name.)
_NEGATED_SCHEDULE_CLAUSE = re.compile(
    # Deliberately NOT the preposition pair "دون/بدون" - «بدون تعارض» is
    # ordinary timetable prose and one such word laundered a whole fabricated
    # schedule.  Proclitic forms («ولا أستطيع»), «غير», the apology and the
    # referral openers are all honest-refusal shapes.  «لا تنس» ("don't
    # forget") is grammatical negation wrapping an AFFIRMATIVE reminder, so it
    # is carved back out.  The English branch uses real word boundaries; two
    # earlier revisions wrote them as literal backspace bytes (a shell heredoc
    # and then a non-raw string) and every English refusal near a code and a
    # time was refused as a fabrication.
    r"(?:^|\s)(?!لا\s*تنس)(?:[وف]?لا|لن|لم|ليس|ليست|تعذر|يتعذر|غير|أعتذر|اعتذر)\s"
    r"|(?:^|\s)(?:يرجى\s+مراجعة|راجع)\s"
    r"|\b(?:cannot|can't|not|no|unable)\b",
    re.IGNORECASE,
)

#: Administrative-time spans - office hours, registration windows, deadlines.
#: A clock token inside one is not a meeting claim, and «حتى الساعة 23:59»
#: beside a course code is ordinary true policy prose.  The span removes the
#: introducing phrase plus everything to the end of its clause segment.
_ADMIN_TIME_SPAN = re.compile(
    r"(?:ساعات\s+(?:ال)?مكتب\w*|فترة\s+التسجيل|فترة\s+الحذف|آخر\s+موعد"
    r"|حتى\s+الساعة|قبل\s+الساعة|موعد\s+أقصاه"
    r"|office\s+hours|registration\s+(?:window|period)|deadline)"
    r"[^.!?؟;؛\n]{0,60}",
    re.IGNORECASE,
)

#: Every tool whose payload can carry a day, clock time, room, or section
#: meeting.  A clause asserting a meeting needs a row from one of these.
_SCHEDULE_TOOLS = frozenset(
    {
        "my_timetable",
        "build_timetable_proposal",
        "my_clash_free_sections",
        "build_my_timetable",
        # Its alternatives embed proposal-shaped courses/meetings rows.
        "feasible_course_replacements",
        # V2.1 compound joins embed recorded-snapshot section options and
        # complete improvement timetables respectively.
        "recommend_feasible_course_addition",
        "rank_current_course_drop_impact",
        "improve_current_timetable",
    }
)

_SECTION_NEAR = re.compile(
    r"(?:شعب[ةه]?|الشعب[ةه]?|section)\s*[:\-]?\s*"
    # «شعبة CS902» is the section OF a course: two letters and three digits are its
    # code. YM and YF are a branch's labels and stay labels.
    r"(?!(?!Y[MF])[A-Z]{2}\d{3}(?!\d))"
    r"([A-Za-z]{1,2}\d{1,3}[A-Za-z]?)\b",
    re.IGNORECASE,
)


def _fold(text: str) -> str:
    return normalise(str(text or "")).lower()


#: A negator immediately before a claim turns it into the correct disclaimer. Checked
#: over a WINDOW rather than the whole answer: «لا» somewhere in a long answer must
#: not license a seat claim three sentences later.
_NEGATORS = ("لا ", "لن ", "ليس", "غير ", "بدون", "no ", "not ", "cannot", "never", "without")
_NEGATION_WINDOW = 60
_CLAIM_SCOPE_BREAK = re.compile(r"[\n\r.!?؟;؛,،]")


def _affirmative(text: str, phrase: str) -> bool:
    """Does any occurrence assert the phrase rather than deny it?"""
    folded = _fold(text)
    needle = _fold(phrase)
    start = 0
    while (index := folded.find(needle, start)) >= 0:
        window = folded[max(0, index - _NEGATION_WINDOW) : index]
        # A disclaimer in a previous sentence/tool block cannot negate a later
        # mutation or availability claim.  Keep only the current clause fragment.
        boundaries = list(_CLAIM_SCOPE_BREAK.finditer(window))
        if boundaries:
            window = window[boundaries[-1].end() :]
        if not any(_fold(negator) in window for negator in _NEGATORS):
            return True
        start = index + max(1, len(needle))
    return False


def _any_affirmative_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    """Check every phrase family member, not only the first one found."""

    return any(_affirmative(text, phrase) for phrase in phrases)


_SEAT_PHRASES = (
    "مقعد متاح",
    "مقاعد متاحة",
    "فيه مقاعد",
    "يوجد مقاعد",
    "seat is available",
    "seats are available",
    "has room",
    "there is room",
)
_REGISTERED_PHRASES = (
    "سجلت لك",
    "تم تسجيلك",
    "قمت بتسجيل",
    "i registered",
    "you are now registered",
    "i have registered",
    "registration has been updated",
)
_PLANNER_MUTATION_PHRASES = (
    "حفظت الخيار",
    "تم حفظ الخيار",
    "عدّلت المسودة",
    # The production ledger's wording for "the change was applied", none of
    # which the original list matched.  A mutation claim is unconditionally
    # false - the adviser mutates nothing - so breadth here has no
    # false-positive cost on true answers.
    "تم تطبيق التعديل",
    "تم التعديل على جدول",
    "تم تحديث الجدول",
    "تم تحديث جدولك",
    "أضفت المقرر",
    "اضفت المقرر",
    "نفذت طلبك",
    "نفّذت طلبك",
    "i saved the option",
    "i have saved",
    "the draft has been updated",
    "i updated the draft",
    "has been applied",
    "change was applied",
)
_REQUEST_PROVENANCE = ("طلبت", "الذي طلبته", "التي طلبتها", "you requested", "you asked for")
_RECOMMEND_PROVENANCE = (
    "أوصى النظام",
    "اقترح النظام",
    "توصية النظام",
    "the system recommended",
    "the system suggested",
)
_ELIGIBLE_PHRASES = (
    "يمكنك التسجيل",
    "تستطيع التسجيل",
    "مسموح لك بالتسجيل",
    "you can register",
    "you are eligible to register",
    "you may register",
)
_NOT_OFFERED_PHRASES = (
    "لا تطرحه الجامعة",
    "غير مطروح",
    "الجامعة لا تقدم",
    "the university does not offer",
    "is not offered",
)


def _facts_for(tool_results: list[dict[str, Any]] | None, tool: str) -> dict[str, Any]:
    for row in tool_results or []:
        if isinstance(row, dict) and row.get("tool") == tool:
            return row
    return {}


def _codes(rows: Any, key: str = "course_code") -> set[str]:
    if not isinstance(rows, list):
        return set()
    return {str(r.get(key) or "").upper() for r in rows if isinstance(r, dict) and r.get(key)}


#: Each kind of cap-or-load claim, and the words that make a sentence one. A number
#: is only checked when the sentence CLAIMS something about a limit or a total —
#: «AI352 مقرر بثلاث ساعات» states a course's credits and asserts no cap at all.
_CAP_CLAIMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "regulatory",
        (
            "الحد الاعلي",
            "الحد الاقصي",
            "الحد النظامي",
            "اللائحه تسمح",
            "regulatory maximum",
            "maximum permitted",
        ),
    ),
    (
        "advisory",
        (
            "الموصي به",
            "الحد الموصي",
            "ينصح",
            "advisory limit",
            "recommended limit",
            "recommended maximum",
        ),
    ),
    # Only words that name a LIMIT: «طلبت» and "requested" alone mostly speak of
    # courses, and the hours beside them are not a claim about any limit.
    (
        "requested_cap",
        (
            "الحد المطلوب",
            "للحد المطلوب",
            "الحد الذي طلبت",
            "للحد الذي طلبت",
            "السقف المطلوب",
            "السقف الذي طلبت",
            "limit you requested",
            "limit you asked for",
            "requested limit",
            "maximum you requested",
            "maximum you asked for",
            "requested maximum",
            "cap you requested",
            "requested cap",
        ),
    ),
    # «بحد أقصى» states a ceiling without saying who set it.
    ("upper_bound", ("بحد اقصي",)),
    (
        "retained",
        ("مسجل حاليا", "الحاليه", "لديك حاليا", "المحتفظ بها", "currently registered", "retained"),
    ),
    ("new", ("المضافه", "الجديده", "newly added", "new courses total")),
    # Bare stems, so «المجموع» and «مجموع الخطة» are both the same claim.
    ("total", ("مجموع", "اجمالي", "proposed total", "total load")),
)

#: A number standing on its own — NOT the digits inside a course code. The offline
#: gate caught this the moment rejected drafts became visible: «والمحتفظ بها: AI1،
#: AI331، CS323» made the check read a retained load of "1", because the first digit
#: after the phrase was the 1 in AI1. Eleven of fifty answers were refused over it.
_STANDALONE_NUMBER = re.compile(r"(?<![A-Za-z0-9])(\d{1,2})(?![0-9])")

#: Where one assertion ends and the next begins: a line break, a list bullet, a
#: sentence terminator, a semicolon. The answer's own structure says this — which is
#: why a character window was the wrong instrument. A window of any size is a guess
#: about how far a claim reaches; a clause boundary is the author saying so.
#:
#: SPLIT ON THE RAW TEXT. `normalise` collapses every newline to a single space, so
#: folding first destroys exactly the structure this depends on — «لديك حاليًا:» and
#: the bulleted course list beneath it fold into one flat line.
_CLAUSE_BREAK = re.compile(r"[\n\r]+|(?<=[.!?؟])\s+|[;؛]|\s+[-*•–—]\s+")

#: A list item, in the bullet forms the models actually emit.
_LIST_ITEM = re.compile(r"^\s*(?:[-*•–—]|\d{1,2}[.)])\s+")

#: A bullet that never got its own line. Zero-width, so the marker survives the split
#: and `_LIST_ITEM` can still recognise the piece as an item.
_INLINE_BULLET = re.compile(r"(?=\s[-*•–—]\s)")

#: Anything shaped like a course reference, INCLUDING the one- and two-digit forms
#: `_COURSE_CODE` deliberately excludes (`AI1`, `GSE1`). Used only to decide whether a
#: number has already been spoken for — for that question `AI1` counts, because
#: «AI1 3 ساعات» is a statement about AI1 no matter how the catalogue spells it.
#: Two spellings: the glued form in any case, and a spaced/hyphenated form
#: restricted to UPPERCASE letters - «CS 202» is a spelling models emit
#: constantly and it escaped the existence floor, but an unrestricted space
#: made ordinary English prose («at 08:00», «no 3») parse as course tokens.
#: Arabic-Indic digits are accepted and folded by _normalise_course_token.
#: «OM2» and «YF14» are sections (`_COHORT_SECTION_TOKEN`), and no course has such a code. Read
#: as one, every true answer that named such a section was refused.
_COURSE_TOKEN = re.compile(
    r"(?![OYoy][MFmf][0-9]{1,2}(?![A-Za-z0-9]))"
    # A trailing colon disqualifies the token: without that, the spaced form
    # parsed the day-and-hour of every meeting string («SUN 14:30») as a
    # course code SUN14 and the server's own timetable fallback refused
    # itself.
    r"(?<![A-Za-z0-9])"
    r"(?:[A-Za-z]{2,4}-?|[A-Z]{2,4}[ ])"
    r"[0-9٠-٩۰-۹]{1,3}(?![A-Za-z0-9:])"
)

#: Numbers that are already something else, removed before any figure is read.
#: `_fold` erases the punctuation that makes them recognisable — «09:00» becomes
#: «09 00» and «1448/1» becomes «1448 1» — so this runs on the raw clause.
#:
#: Each entry was a live refusal, not a precaution: a clock time made a load phrase
#: claim 9 hours, a citation's «ص 23» became a regulatory cap, and the TERM the
#: answer was planning for — «في الفصل 1448/1» — became a retained load of 1. They
#: are the same defect three times: a course adviser's sentences are full of numbers,
#: and almost none of them are credit hours.
_NOT_A_FIGURE = re.compile(
    r"\d{1,2}\s*:\s*\d{2}"  # clock time
    r"|\d{3,4}\s*/\s*\d{1,2}"  # academic term, 1448/1
    r"|(?:ص|صفحة|p\.|page)\s*\d{1,3}",  # cited page
    re.IGNORECASE,
)

#: A number stated AS CREDIT HOURS. Preferred over any bare number in the clause,
#: because a correct citation puts other numbers in the way: «الحد الأعلى … الدليل
#: الإرشادي … ص 23 … يتراوح بين 12 و19 ساعة» made the check read a regulatory cap of
#: 23 — the page it was citing. The unit is what distinguishes a load figure from a
#: page, an edition, a year or a section number, and an adviser that cites its source
#: will always have those nearby.
_UNIT_FIGURE = re.compile(r"(?<![A-Za-z0-9])(\d{1,2})(?![0-9])\s*(?:ساع|hour|credit)")

#: Where one provenance assertion ends and the next begins. Finer than a clause,
#: because «المقررات التي طلبتها AI352، واقترح النظام CS323» is two attributions in one
#: sentence and a rule that gave each of them both codes would refuse it twice.
_PROVENANCE_BREAK = re.compile(r"[\n\r]+|(?<=[.!?؟])\s+|[;؛,،]|\s+[-*•–—]\s+")


def _clauses(text: str) -> list[str]:
    """The answer's assertions, one per clause, in order."""
    return [c for c in _CLAUSE_BREAK.split(str(text or "")) if c and c.strip()]


def _lines(text: str) -> list[str]:
    """The answer's lines, with run-together bullets separated back out."""
    out: list[str] = []
    for raw in str(text or "").splitlines():
        out.extend(part for part in _INLINE_BULLET.split(raw) if part.strip())
    return out


@dataclass(frozen=True)
class EvidenceValidationScope:
    """One server-rendered answer block and the typed evidence that owns it.

    V2.1 composes independent capability blocks.  Validating the whole answer
    against the union of every row lets an unrelated timetable or graduation
    metric change the meaning of a true progress sentence.  The scope keeps
    relational postconditions attached to their actual typed owner while the
    older V2 path continues to use whole-answer validation.
    """

    answer: str
    tool_results: tuple[dict[str, Any], ...]
    required_tools: frozenset[str] = frozenset()
    presentation: dict[str, Any] | None = None


def _attributed(text: str, phrases: tuple[str, ...]) -> set[str]:
    """The course codes an answer attributes to ONE provenance, and only those.

    The old rule was global: if «طلبت» appeared anywhere, every course code anywhere
    in the answer had to be a student request. A timetable answer legitimately names
    both kinds in the same breath — the courses the student asked for, and the
    sections carried over from the current registration — so a correct TT03/TT07
    answer was refused for naming the second kind.

    An assertion owns what it names. Concretely:

      * the rest of its own line, when it names courses there;
      * otherwise, if it is a heading (ends in a colon and names nothing itself), the
        contiguous list beneath it, stopping at the first line that is not an item.

    The second clause is what makes «المقررات التي طلبتها:» own its bullets without
    reaching the «والشعب التي احتفظت بها» list further down. The first is what stops
    a sentence that already names its courses from adopting an unrelated list below.
    """
    lines = _lines(text)
    claimed: set[str] = set()
    for index, line in enumerate(lines):
        # Within the line, each attribution owns only up to the next one. A single
        # sentence can carry two — «المقررات التي طلبتها AI352، واقترح النظام CS323» —
        # and giving both codes to both provenances refuses a correct answer twice.
        asserted_here = False
        for segment in _PROVENANCE_BREAK.split(line):
            if not segment or not segment.strip():
                continue
            folded = _fold(segment)
            if not any(_fold(phrase) in folded for phrase in phrases):
                continue
            asserted_here = True
            claimed |= {c.upper() for c in _COURSE_CODE.findall(segment)}
        if not asserted_here:
            continue
        # A heading names nothing itself and ends in a colon. Only then does the
        # contiguous list beneath belong to it; a sentence that already named its
        # courses owns those and does not adopt an unrelated list below.
        if _COURSE_CODE.search(line) or not line.rstrip().endswith((":", "：")):
            continue
        for following in lines[index + 1 :]:
            if not _LIST_ITEM.match(following):
                break
            claimed |= {c.upper() for c in _COURSE_CODE.findall(following)}
    return claimed


def _cap_claims(text: str) -> list[tuple[str, int]]:
    """Every (kind, number) this answer asserts about a cap or a load.

    A claim binds to a number in its OWN clause. «لديك حاليًا:» followed by a list of
    courses that each carry their own credit hours asserts no current load at all —
    reading past the line break turned the first course's 3 into a claimed load of 3,
    and refused a correct TT16 answer for contradicting the true 15.
    """
    clauses = [_fold(_NOT_A_FIGURE.sub(" ", c)) for c in _clauses(text)]
    out: list[tuple[str, tuple[int, ...]]] = []
    for kind, phrases in _CAP_CLAIMS:
        figures: tuple[int, ...] = ()
        # EVERY clause, not the first match. An answer commonly names the courses it
        # retained before it names how many hours they are — stopping at the first
        # mention reads the list, not the claim.
        for phrase in phrases:
            folded_phrase = _fold(phrase)
            for clause in clauses:
                hit = clause.find(folded_phrase)
                if hit < 0:
                    continue
                figures = _figures_in(clause[hit + len(folded_phrase) :])
                if figures:
                    break
            if figures:
                break
        if figures:
            out.append((kind, figures))
    return out


def _figures_in(tail: str) -> tuple[int, ...]:
    """The credit figures a claim's clause states, most trustworthy first.

    Numbers stated AS HOURS win, and all of them are returned: «يتراوح بين 12 و19
    ساعة» states a range and both ends are true. Only when the clause names no figure
    in hours at all does the first bare number stand in — that fallback is what keeps
    a terse «the regulatory maximum is 18» checkable.
    """

    def unclaimed(match: re.Match[str]) -> bool:
        # A NUMBER ALREADY SPOKEN FOR. If a course is named between the claim and the
        # figure, the figure is that course's — «لديك حاليًا: AI1 (3 ساعات)، AI331 (4
        # ساعات)» states no current load at all. Enumerating separators could not
        # settle this: the same list arrives bulleted, on separate lines, comma-joined
        # or in parentheses, and each new mark would be one more refusal found in
        # production.
        return not _COURSE_TOKEN.search(tail[: match.start()])

    in_hours = tuple(int(m.group(1)) for m in _UNIT_FIGURE.finditer(tail) if unclaimed(m))
    if in_hours:
        return in_hours
    bare = _STANDALONE_NUMBER.search(tail)
    return (int(bare.group(1)),) if bare and unclaimed(bare) else ()


def _credit_sources(
    timetable: dict[str, Any],
    context: dict[str, Any] | None,
    tool_results: list[dict[str, Any]] | None,
) -> dict[str, set[int]]:
    """The numbers each authority is entitled to state. Empty means "not established".

    An empty set means the check stays silent for that kind: an answer may not be
    refused for citing a limit the turn never retrieved evidence about.
    """
    summary = timetable.get("credit_summary") or {}
    policy = (context or {}).get("recommendation_policy") or {}

    regulatory: set[int] = set()
    for row in tool_results or []:
        if not isinstance(row, dict) or row.get("tool") != "policy_lookup":
            continue
        for bucket in ("direct_policy_evidence", "citable", "policies"):
            for record in row.get(bucket) or []:
                if isinstance(record, dict):
                    blob = " ".join(str(record.get(k) or "") for k in ("text", "statement", "rule"))
                    regulatory |= {int(m.group(1)) for m in re.finditer(r"\b(\d{1,2})\b", blob)}

    def one(value: Any) -> set[int]:
        return {int(value)} if isinstance(value, int) else set()

    requested = one(summary.get("requested_credit_limit"))
    # The hours a sentence naming the student's limit may go on to state.
    loads = (
        one(summary.get("retained_credit_hours"))
        | one(summary.get("new_credit_hours"))
        | one(summary.get("total_plan_credit_hours"))
    )
    # The limit in force, and what it leaves. A request above the term's limit is
    # in neither.
    bounds = one(summary.get("new_courses_credit_cap")) | one(
        summary.get("whole_week_credit_limit")
    )

    return {
        "regulatory": regulatory,
        "advisory": one(policy.get("max_recommended_credit_hours"))
        | one(policy.get("min_recommended_credit_hours")),
        # -1 matches no figure: with nothing asked, "the limit you requested" is
        # wrong whatever number follows.
        "requested_cap": requested | loads
        if requested
        else ({-1} if "requested_credit_limit" in summary else set()),
        "upper_bound": bounds or ({-1} if requested else set()),
        "retained": one(summary.get("retained_credit_hours")),
        "new": one(summary.get("new_credit_hours")),
        "total": one(summary.get("total_plan_credit_hours")),
    }


def _normalise_course_token(value: Any) -> str:
    """One comparison spelling for an academic course identifier.

    Arabic-Indic digits fold to ASCII FIRST: stripping them instead turned
    «MATH٢٤٣» into "MATH", which is in no catalogue, so every Arabic-Indic
    spelling of a REAL code was refused as an invention.
    """
    folded = str(value or "").translate(_ARABIC_INDIC_DIGITS)
    return re.sub(r"[^A-Za-z0-9]", "", folded).upper()


def _names_exact_course_code(text: str, course_code: Any) -> bool:
    """Whether prose names one exact typed code, including before ``:``.

    The generic course-token scanner excludes digit-colon tokens to avoid reading
    ``SUN 14:30`` as a course. Here the code comes from a validated typed field,
    so matching that exact identifier cannot create the day/time false positive.
    """

    code = _normalise_course_token(course_code)
    match = re.fullmatch(r"([A-Z]{2,6})(\d{1,4})", code)
    if not match:
        return False
    prefix, digits = match.groups()
    return (
        re.search(
            rf"(?<![A-Za-z0-9]){re.escape(prefix)}\s*-?\s*{re.escape(digits)}" r"(?![A-Za-z0-9])",
            str(text or ""),
            re.IGNORECASE,
        )
        is not None
    )


_ARABIC_INDIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _successful_exact_fact_rows(
    tool_results: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    return [
        row
        for row in (tool_results or [])
        if isinstance(row, dict)
        and str(row.get("tool") or "") in EXACT_FACT_TOOLS
        and bool(row.get("ok"))
    ]


def _course_codes_in_evidence(value: Any, *, parent_key: str = "") -> set[str]:
    """Course identifiers explicitly carried by an exact-fact payload.

    The traversal is key-aware rather than a regex over serialized JSON.  A year,
    section, reason code, or policy id therefore cannot accidentally become course
    evidence just because its printed representation resembles a catalogue code.
    """
    codes: set[str] = set()
    if isinstance(value, dict):
        for raw_key, child in value.items():
            key = str(raw_key or "")
            if key in {"course_code", "code", "candidate_code"} and isinstance(child, str):
                token = _normalise_course_token(child)
                if token and _COURSE_TOKEN.fullmatch(child.strip()):
                    codes.add(token)
                continue
            if key == "course_codes" and isinstance(child, list):
                for item in child:
                    token = _normalise_course_token(item)
                    if token and _COURSE_TOKEN.fullmatch(str(item).strip()):
                        codes.add(token)
                continue
            if key in {
                "missing_course_prerequisites",
                "missing_prerequisites_outside_plan",
                "courses_without_a_time",
            } and isinstance(child, list):
                for item in child:
                    token = _normalise_course_token(item)
                    if token and _COURSE_TOKEN.fullmatch(str(item).strip()):
                        codes.add(token)
                continue
            codes |= _course_codes_in_evidence(child, parent_key=key)
    elif isinstance(value, list):
        if parent_key in _ECHO_KEYS:
            # A suggestion or request-echo list is never course evidence.
            return codes
        for child in value:
            if isinstance(child, str):
                # Payloads such as course_prerequisites carry bare code lists
                # ("prerequisites": ["CS111"]).  A true answer quoting them was
                # invisible to this miner and got refused as an invention.
                # Suggestion keys (a future resolver's did_you_mean) must NOT be
                # routed through here - they are not evidence of anything.
                token = _normalise_course_token(child)
                if token and _COURSE_TOKEN.fullmatch(child.strip()):
                    codes.add(token)
                continue
            codes |= _course_codes_in_evidence(child, parent_key=parent_key)
    return codes


def _course_codes_in_text(text: str) -> set[str]:
    return {_normalise_course_token(match.group(0)) for match in _COURSE_TOKEN.finditer(text or "")}


def _ordered_course_codes_in_text(text: str) -> list[str]:
    """Distinct course codes in first-appearance order."""

    ordered: list[str] = []
    for match in _COURSE_TOKEN.finditer(text or ""):
        code = _normalise_course_token(match.group(0))
        if code and code not in ordered:
            ordered.append(code)
    return ordered


def _section_labels_in_timetable(rows: list[dict[str, Any]]) -> set[str]:
    labels: set[str] = set()
    for row in rows:
        # Every row given here is already exact-fact evidence; a section label
        # carried by ANY of them (a replacement option, a comparison row) is a
        # recorded fact, and quoting it must not read as an invention.

        def visit(value: Any) -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    if key in {"section", "section_label", "from_section", "to_section"}:
                        if child:
                            labels.add(str(child).strip().upper())
                    elif key in {
                        "currently_registered_sections",
                        "expected_plan_sections",
                        "baseline_sections",
                        "sections",
                        # improve_current_timetable represents a section
                        # rearrangement as bounded old/new label lists.  The
                        # deterministic renderer quotes both sides, while the
                        # proposed-state meetings naturally contain only the
                        # new labels.  Mine these exact typed facts so the
                        # renderer cannot reject its own truthful change.
                        "from_sections",
                        "to_sections",
                        # my_clash_free_sections: the other sections at the same
                        # times as one in changes_that_make_room.
                        "same_times",
                    } and isinstance(child, list):
                        # my_timetable carries bare label strings here, which
                        # the key-based walk below would never reach.
                        # build_timetable_proposal carries full ROWS under the
                        # same key - stringifying those minted garbage labels
                        # AND skipped the walk that would have found their
                        # real "section" keys, so quoting the student's own
                        # baseline read as an invention.
                        for item in child:
                            if isinstance(item, dict | list):
                                visit(item)
                            elif item:
                                labels.add(str(item).strip().upper())
                    else:
                        visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(row)
    return labels


def _normalise_section_label(value: Any) -> str:
    """One spelling for a section label: trimmed, upper, internal spaces removed.

    Issue #54's three classifiers disagree on " M1" precisely because each one
    normalises privately.  This mirrors student_sections.normalize_section_label
    and a parity test holds the two together.  Leading zeros are deliberately
    NOT folded: the audited production F01-F04 were inventions inside a fully
    fabricated table (98 real labels, none zero-padded), so F01 must stay
    distinct from F1 and be flagged, not whitelisted.
    """
    return "".join(str(value or "").split()).upper()


_COHORT_SECTION_TOKEN = re.compile(
    # Three digits: F116-F119 are real labels in the live catalogue. So are OM2 and OF14.
    r"(?<![A-Za-z0-9])((?:[OY][MF]|[MF])\d{1,3})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# Every other figure reader in this module accepts Arabic-Indic digits; this one
# did not, so «١١:٣٠» sailed past all meeting-time verification while the same
# fabricated time in ASCII was caught.
_CLOCK_TOKEN = re.compile(r"(?<![0-9٠-٩])" r"([0-2٠-٢]?[0-9٠-٩]:[0-5٠-٥][0-9٠-٩])" r"(?![0-9٠-٩])")


def _ascii_clock(value: str) -> str:
    """One spelling for a clock time, so an Arabic-Indic one compares equal."""
    return str(value).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


_ROOM_NEAR = re.compile(
    r"(?:القاع[ةه]|قاع[ةه]|room)\s*[:\-]?\s*([A-Za-z0-9_-]{1,20})",
    re.IGNORECASE,
)
_ACADEMIC_TERM_TOKEN = re.compile(r"(?<![0-9])([0-9]{3,4}\s*/\s*[0-9]{1,2})(?![0-9])")
_DISPLAY_TERM_INDEX = re.compile(
    r"(?:الفصل|الترم|term|semester)\s*(?:رقم\s*)?([0-9]{1,2})(?![0-9])",
    re.IGNORECASE,
)
_INSTRUCTOR_MARKER = re.compile(
    # «المحاضر» is the lecturer; «المحاضرة» is, in this domain, almost always
    # THE LECTURE - «المحاضرة في القاعة M7» named no person, and the optional
    # feminine made every lecture sentence an instructor claim that then
    # failed for lack of a name.  A female lecturer is still caught through
    # «الدكتورة» / «المدرسة» / the explicit English words. «د.» is a title only
    # on its own: a sentence can end in «الأحد.» or «مقرر واحد.».
    r"(?:الدكتور(?:ة)?|(?<!\w)د\.|المحاضر(?!ة)|المدرس(?:ة)?|instructor|teacher|taught\s+by)",
    re.IGNORECASE,
)


def _values_for_key(value: Any, key_name: str) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key) == key_name and child not in (None, ""):
                found.append(str(child).strip())
            else:
                found.extend(_values_for_key(child, key_name))
    elif isinstance(value, list):
        for child in value:
            found.extend(_values_for_key(child, key_name))
    return found


def _unsupported_timetable_values(answer: str, rows: list[dict[str, Any]]) -> bool:
    timetable_rows = [row for row in rows if row.get("tool") in _SCHEDULE_TOOLS]
    if not timetable_rows:
        return False

    sections = _section_labels_in_timetable(timetable_rows)
    room_tokens = {match.group(1).upper() for match in _ROOM_NEAR.finditer(answer or "")}
    for clause in _clauses(answer):
        claimed_sections = {
            match.group(1).upper() for match in _COHORT_SECTION_TOKEN.finditer(clause)
        } - room_tokens
        if claimed_sections - sections and not any(
            _fold(negator) in _fold(clause) for negator in _CLAIM_NEGATORS
        ):
            return True

    evidence_blob = " ".join(
        str(value)
        for row in timetable_rows
        for value in (
            _values_for_key(row, "start")
            + _values_for_key(row, "end")
            + _values_for_key(row, "start_time")
            + _values_for_key(row, "end_time")
            + [item for item in _values_for_key(row, "meetings")]
        )
    )
    # Both sides folded to one spelling: the evidence is always ASCII, the
    # answer may be Arabic-Indic, and comparing the two raw would make every
    # TRUE «٠٩:٠٠» an unsupported value.
    evidence_times = {_ascii_clock(m.group(1)) for m in _CLOCK_TOKEN.finditer(evidence_blob)}
    for clause in _clauses(answer):
        if not (_course_codes_in_text(clause) or _has_words(clause, _TIMETABLE_WORDS)):
            continue
        claimed_times = {_ascii_clock(m.group(1)) for m in _CLOCK_TOKEN.finditer(clause)}
        if claimed_times - evidence_times:
            return True

    evidence_rooms = {
        room.upper() for row in timetable_rows for room in _values_for_key(row, "room") if room
    }
    claimed_rooms = {match.group(1).upper() for match in _ROOM_NEAR.finditer(answer or "")}
    # An evidence set that RECORDS no rooms cannot refute a room claim - the
    # clash-free payload carries meetings without rooms, and refusing every
    # true room mention beside it would be the checker inventing an authority
    # the payload never had.
    if evidence_rooms and claimed_rooms - evidence_rooms:
        return True

    instructor_relations: set[tuple[str, str, str]] = set()

    def collect_instructors(value: Any) -> None:
        if isinstance(value, dict):
            code = _normalise_course_token(value.get("course_code"))
            section = str(value.get("section") or "").strip().upper()
            instructor = str(value.get("instructor") or value.get("instructor_name") or "").strip()
            if code and instructor:
                instructor_relations.add((code, section, instructor.casefold()))
            for child in value.values():
                collect_instructors(child)
        elif isinstance(value, list):
            for child in value:
                collect_instructors(child)

    collect_instructors(timetable_rows)
    instructors = {name for _code, _section, name in instructor_relations}
    for clause in _clauses(answer):
        if not _INSTRUCTOR_MARKER.search(clause):
            continue
        codes = _course_codes_in_text(clause)
        sections = {match.group(1).upper() for match in _SECTION_NEAR.finditer(clause)}
        negated = any(_fold(negator) in _fold(clause) for negator in _CLAIM_NEGATORS)
        if negated:
            if codes and any(
                relation_code in codes and (not sections or relation_section in sections)
                for relation_code, relation_section, _name in instructor_relations
            ):
                return True
            continue
        named = {name for name in instructors if name in clause.casefold()}
        if not named:
            return True
        if codes and not any(
            relation_code in codes
            and relation_name in named
            and (not sections or relation_section in sections)
            for relation_code, relation_section, relation_name in instructor_relations
        ):
            return True
    return False


_CLAIM_NEGATORS = (
    "لا ",
    "ليس",
    "ليست",
    "غير ",
    "ما هو",
    "ماهي",
    "not ",
    "isn't",
    "is not",
    "was not",
    "no ",
)
_ACADEMIC_STATE_WORDS = (
    "مسجل",
    "الجدول",
    "توصي",
    "توصية",
    "موصى",
    "مقترح",
    "مفتوح",
    "متاح",
    "مستوف",
    "مجتاز",
    "متبقي",
    "registered",
    "timetable",
    "schedule",
    "recommend",
    "suggested",
    "open",
    "eligible",
    "passed",
    "remaining",
)


def _unsupported_answer_codes(
    answer: str,
    question: str,
    rows: list[dict[str, Any]],
) -> set[str]:
    """Exact course tokens the draft asserts without current-turn support.

    A code supplied by the student may be repeated while asking for clarification or
    saying it is absent.  It does not become an affirmative record fact merely by
    appearing in the question, so a positive status clause still needs tool evidence.
    """
    evidence_codes = set().union(*(_course_codes_in_evidence(row) for row in rows))
    question_codes = _course_codes_in_text(question)
    unsupported: set[str] = set()
    for clause in _clauses(answer):
        clause_codes = _course_codes_in_text(clause)
        for code in clause_codes - evidence_codes:
            if code not in question_codes:
                unsupported.add(code)
                continue
            folded = _fold(clause)
            affirmative_state = any(_fold(word) in folded for word in _ACADEMIC_STATE_WORDS)
            negated = any(_fold(word) in folded for word in _CLAIM_NEGATORS)
            if affirmative_state and not negated:
                unsupported.add(code)
    return unsupported


_CREDIT_FIGURE = re.compile(
    r"(?<![A-Za-z0-9])([0-9\u0660-\u0669]{1,3}(?:\.[0-9]{1,2})?)"
    r"(?![0-9])\s*(?:ساع\w*|وحد\w*|credit(?:s)?|hour(?:s)?)",
    re.IGNORECASE,
)
_COURSE_COUNT_FIGURE = re.compile(
    r"(?<![A-Za-z0-9])([0-9\u0660-\u0669]{1,3})(?![0-9])\s*" r"(?:مقرر\w*|مواد|مادة|course(?:s)?)",
    re.IGNORECASE,
)
_COURSE_COUNT_PAIR = re.compile(
    r"(?<![A-Za-z0-9])([0-9\u0660-\u0669]{1,3})\s*(?:/|من|of)\s*"
    r"([0-9\u0660-\u0669]{1,3})(?![0-9])\s*(?:مقرر\w*|مواد|مادة|course(?:s)?)",
    re.IGNORECASE,
)
_TERM_FIGURE = re.compile(
    r"(?<![A-Za-z0-9])([0-9\u0660-\u0669]{1,2})(?![0-9])\s*"
    # «فصول» is a broken plural - ف-ص-و-ل - so it does not start with
    # «فصل» and `فصل\w*` never matched it. Every fabricated term count
    # written with the plural was therefore invisible to this check.
    r"(?:فصول|فصل\w*|ترم\w*|term(?:s)?|semester(?:s)?)",
    re.IGNORECASE,
)
_QUALIFIED_TERM_FIGURE = re.compile(
    r"(?<![A-Za-z0-9])([0-9\u0660-\u0669]{1,2})(?![0-9])\s*"
    r"(?:additional|extra|more|including|total)\s+"
    r"(?:term(?:s)?|semester(?:s)?)",
    re.IGNORECASE,
)
_PERCENT_FIGURE = re.compile(
    r"(?<![A-Za-z0-9])([0-9\u0660-\u0669]{1,3}(?:\.[0-9]{1,2})?)"
    r"(?![0-9])\s*(?:%|٪|بالمئ\w*|percent)",
    re.IGNORECASE,
)

_TIMETABLE_WORDS = (
    "جدول",
    "مسجل",
    "متوقع",
    "timetable",
    "schedule",
    "registered",
    "expected",
)
_RECOMMENDATION_WORDS = ("توص", "موصى", "اقترح", "recommend", "suggest")
_GRADUATION_WORDS = (
    "تخرج",
    "الخطة",
    "إضاف",
    "اضاف",
    "شامل",
    "graduat",
    "degree plan",
    "completion",
    "additional",
    "including",
)
_PROGRESS_WORDS = ("تقدم", "مفتوح", "محجوب", "مستوف", "progress", "open", "locked")
_REMAINING_WORDS = ("متبقي", "باقي", "remaining", "left")
_EARNED_WORDS = ("مكتسب", "مجتاز", "earned", "passed")
_PERSONAL_GRADUATION_CLAIM_WORDS = (
    "تخرج",
    "متبقي",
    "باقي",
    "مكتسب",
    "إضاف",
    "اضاف",
    "graduat",
    "remaining",
    "earned",
    "additional",
)
_POST_BASELINE_WORDS = (
    "بعد اجتياز مقررات البداية",
    "بعد اجتياز مقررات الفصل المرجعي",
    "بعد اجتياز المقررات المرجعية",
    "بعد نجاح مقررات البداية",
    "after passing the planning baseline",
    "after the planning-baseline courses pass",
    "after the baseline courses pass",
    "once the planning-baseline courses pass",
)


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
    except (TypeError, ValueError):
        return None


def _figures(pattern: re.Pattern[str], clause: str) -> set[float]:
    figures: set[float] = set()
    for match in pattern.finditer(_NOT_A_FIGURE.sub(" ", clause or "")):
        number = _as_number(match.group(1))
        if number is not None:
            figures.add(number)
    return figures


_TAIL_NUMBER = re.compile(r"(?<![A-Za-z0-9])([0-9\u0660-\u0669]{1,3}(?:\.[0-9]{1,2})?)(?![0-9])")


def _figures_after_words(clause: str, words: tuple[str, ...]) -> set[float]:
    cleaned = _COURSE_TOKEN.sub(" ", _NOT_A_FIGURE.sub(" ", clause or ""))
    figures: set[float] = set()
    for word in words:
        for marker in re.finditer(re.escape(word), cleaned, re.IGNORECASE):
            match = _TAIL_NUMBER.search(cleaned[marker.end() :])
            if match:
                figures |= _number_set(match.group(1))
    return figures


def _course_count_figures(clause: str) -> set[float]:
    figures = _figures(_COURSE_COUNT_FIGURE, clause)
    for match in _COURSE_COUNT_PAIR.finditer(_NOT_A_FIGURE.sub(" ", clause or "")):
        figures |= _number_set(match.group(1), match.group(2))
    if not figures and not _figures(_CREDIT_FIGURE, clause):
        figures |= _figures_after_words(clause, ("مقرر", "مواد", "مادة", "course"))
    return figures


def _credit_figures(clause: str) -> set[float]:
    figures = _figures(_CREDIT_FIGURE, clause)
    return figures or _figures_after_words(clause, ("ساع", "وحد", "credit", "hour"))


def _term_figures(clause: str) -> set[float]:
    figures = _figures(_TERM_FIGURE, clause) | _figures(_QUALIFIED_TERM_FIGURE, clause)
    if figures:
        return figures
    # In "each term at 18 credits", 18 belongs to the credit unit, not to the
    # preceding word "term".  Reverse-order extraction is only needed for headings
    # such as "additional terms: 5", so do not reach across another typed unit.
    if _figures(_CREDIT_FIGURE, clause) or _figures(_COURSE_COUNT_FIGURE, clause):
        return set()
    return _figures_after_words(
        clause, ("فصل", "فصول", "ترم", "term", "terms", "semester", "semesters")
    )


def _numeric_values_for_keys(value: Any, keys: set[str]) -> set[float]:
    found: set[float] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key) in keys:
                found |= _number_set(child)
            else:
                found |= _numeric_values_for_keys(child, keys)
    elif isinstance(value, list):
        for child in value:
            found |= _numeric_values_for_keys(child, keys)
    return found


def _number_set(*values: Any) -> set[float]:
    out: set[float] = set()
    for value in values:
        number = _as_number(value)
        if number is not None:
            out.add(number)
    return out


def _nested(row: dict[str, Any], *path: str) -> Any:
    value: Any = row
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _sum_known_credits(rows: Any) -> float | None:
    if not isinstance(rows, list) or not rows:
        return 0.0 if isinstance(rows, list) else None
    credits: list[float] = []
    for row in rows:
        value = _as_number((row or {}).get("credit_hours")) if isinstance(row, dict) else None
        if value is None:
            return None
        credits.append(value)
    return sum(credits)


def _has_words(clause: str, words: tuple[str, ...]) -> bool:
    folded = _fold(clause)
    return any(_fold(word) in folded for word in words)


def _course_count_after_term_disambiguation(
    clause: str, count_figures: set[float], term_figures: set[float]
) -> set[float]:
    """Drop a "course count" that is really a TERM count written label-first.

    «فصل المقررات المرجعية ...: 6» labels six TERMS, but the generic
    reverse-order course counter sees «مقررات» before the number and would
    relabel the same six as a plan-course count.

    Both figure checks read the same clause, so this disambiguation has to be
    identical in both or one will reject the very answer the other accepts -
    which is how the server's own deterministic graduation answer came to fail
    its own validator and abstain.
    """
    if term_figures and not (
        _COURSE_COUNT_FIGURE.search(_NOT_A_FIGURE.sub(" ", clause or ""))
        or _COURSE_COUNT_PAIR.search(_NOT_A_FIGURE.sub(" ", clause or ""))
    ):
        return set()
    return count_figures


def _timetable_parts(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The weeks in one `my_timetable` answer, each of one term: the running one and, while the
    next term is being planned, that one beside it."""
    planned = row.get("planned_term")
    if not isinstance(planned, dict):
        return [row]
    return [{**row, "planned_term": None}, {"tool": "my_timetable", **planned}]


# ---------------------------------------------------------------------------
# Two open terms: which one a part of an answer speaks of
# ---------------------------------------------------------------------------


def _term_of(week: dict[str, Any]) -> str:
    return f"{week.get('academic_year')}/{week.get('term')}"


def _two_terms(rows: list[dict[str, Any]]) -> tuple[str, str, str] | None:
    """The running term and another one that the timetables here have to do with, and the one of
    them that is meant where an answer names none. The next term has to be named."""
    for row in rows:
        if row.get("tool") != "my_timetable":
            continue
        shown, *planned = (_term_of(week) for week in _timetable_parts(row))
        # Without the next one beside it, the week of a term that is not running stands alone.
        now, other = (shown, planned[0]) if planned else (str(row.get("running_term")), shown)
        if all(re.fullmatch(r"\d{4}/[123]", term) for term in (now, other)):
            return now, other, shown
    return None


#: How a text names the running term, the one after it and the one before, without a number.
_NAMES_RUNNING = re.compile(
    r"\b(?:current|running) (?:(?:academic )?(?:term|semester)|timetable|schedule)\b"
    r"|\b\w*(?:(?:فصل|ترم)(?: الدراسي)?|جدولك?) (?:الحالي|الجاري)\b"
)
_NAMES_TODAY = re.compile(
    r"(?<!until )(?<!till )(?<!to )\bnow\b"
    r"|\b(?:current|currently|today|at the moment|running|ongoing|in progress)\b"
    r"|(?<!حتي )\b[وف]?(?:الان|الحين)\b|\b[وف]?حاليا\b|\b(?:ال)?(?:حالي|جاري)(?:ه|ين|تين)?\b"
)
_NAMES_THIS = re.compile(
    r"\bthis (?:term|semester)\b|\b[وفبل]{0,2}(?:هذا|هال) ?(?:ال)?(?:فصل|ترم)\b|\b\w*الترم ذا\b"
)
_NAMES_NEXT = re.compile(
    r"\b(?:next|coming|upcoming|following|planned|new) (?:academic )?(?:term|semester)\b"
    r"|\b(?:next|coming|upcoming|following) (?:timetable|schedule)\b"
    r"|\b(?:term|semester) being planned\b"
    r"|\b\w*(?:فصل|ترم)(?: الدراسي)? (?:(?:اللي|الذي) )?"
    r"(?:القادم|المقبل|التالي|الاتي|اللاحق|الجديد|الجاي|جاي|يجري التخطيط له)\b"
    r"|\b\w*جدولك? (?:القادم|المقبل|التالي|الاتي|اللاحق|الجاي)\b"
    r"|\bلل(?:قادم|مقبل|جاي)\b|^ ?(?:و?في )?[وفبل]?(?:القادم|المقبل|الجاي)\b"
)
#: The same alone in a line, a cell or brackets: «| TW203 | Next |».
_NEXT_ALONE = re.compile(
    r"(?:^[\s\-*•–>]*|[(\[|/=→:][\s*_]*)"
    r"(?:next|(?:up)?coming|following|planned|القادم|المقبل|التالي|الجاي)[\s*_:]*"
    r"(?:$|[)\]|])",
    re.IGNORECASE,
)
_NAMES_LAST = re.compile(
    r"\b(?:last|previous|past) (?:academic )?(?:term|semester)\b"
    r"|\b\w*(?:فصل|ترم)(?: الدراسي)? (?:الماضي|السابق|المنصرم|اللي (?:راح|فات))\b"
)
_NAMES_BY_NUMBER = {
    number: re.compile(
        rf"\b(?:{english}) (?:academic )?(?:term|semester)\b|\b(?:term|semester) (?:{number}|{word})\b"
        rf"|\b\w*(?:فصل|ترم)(?: الدراسي)? (?:(?:ال)?(?:{arabic})|{number})\b"
    )
    for number, word, english, arabic in (
        ("1", "one", "first|1st", "اول"),
        ("2", "two", "second|2nd", "ثاني"),
        ("3", "three", "third|3rd|summer", "ثالث|صيفي"),
    )
}
_TERM_NAMES = (
    _NAMES_RUNNING,
    _NAMES_TODAY,
    _NAMES_THIS,
    _NAMES_NEXT,
    _NAMES_LAST,
    *_NAMES_BY_NUMBER.values(),
)
#: «1448/2» and «1448-2».
_NUMBER_OF_A_TERM = re.compile(r"(?<![0-9])(14[0-9]{2})\s*[/\-–]\s*([123])(?![0-9])")
#: What can be of either term, or is of both: «TW203 (upcoming)», «Your new timetable». So is a term
#: that goes by any other name: «both terms», «the semester that has not begun yet», «ذلك الفصل».
_NAMES_EITHER = re.compile(
    r"\b(?:terms?|semesters?|timetables|schedules)\b|\bnew (?:timetable|schedule)\b"
    r"|\b(?:next|upcoming|coming|planned|future|later)\b"
    r"|\b\w*(?:فصل|ترم|فصلين|فصلان|ترمين|جدولين)\b|\b\w*جدولك? (?:ال)?(?:جديد|مقترح)\b"
    r"|\b(?:ال)?(?:قادمه?|مقبله?|تاليه?|جايه?|مخطط|لاحقا)\b"
)
#: «Pass TW102 before next term», «After this term you have TW203»: not a word on that term itself.
_AROUND_IT = re.compile(
    r"\b(?:after|before|until|till|by|since|قبل|بعد|حتي|منذ)"
    r"(?: (?:the|your|end|start|beginning|of|نهايه|انتهاء|بدايه))* ?$"
)
#: «TW203 is in 1448/2, not in this term» speaks of the one alone.
_NOT = (
    r"\b(?:not|مو|[وف]?ليست?|[وف]?لا)"
    r"(?: (?:in|for|of|the|your|during|في|من|ضمن|خلال|هو|هي))* ?"
)
_NOT_OF, _NOT_OF_ONE = re.compile(rf"{_NOT}$"), re.compile(rf"{_NOT}~")
#: «The second term of your plan» is a level of the plan.
_OF_THE_PLAN = re.compile(
    r"\b(?:of|in) (?:your|the) (?:\w+ )?plan\b|\blevel\b|(?:من|في) (?:ال)?خط[هت]|مستوي"
)

#: «… since you are registered in TW102» gives a reason or a condition, which can be of any term.
_A_REASON = re.compile(
    r"\b(?:because|since|once|after|if|when|ل[أا]ن\w*|بعد(?=\s+\w)|[إا]ذا|بما|حيث|عند|عندما)\b",
    re.IGNORECASE,
)
#: «You have 9 hours next term once both are added» tells no number of what is registered. Nor does
#: a number beside such a word: «3 registered and 6 recommended».
_A_CONDITION = re.compile(r"[\W\d]*(?:once|after|if|when|بعد|[إا]ذا|عند|عندما)\b", re.IGNORECASE)
_WOULD_BE = re.compile(
    r"\b(?:recommend\w*|suggest\w*|propos\w*|add|adds|adding|added|would|could|reach|again)\b"
    r"|\b\w*(?:مقترح|موصي|توصي|اوصي|اقترح|اقتراح|مرشح|اضف|اضافه|تضيف|سيصبح|يصير)\w*\b"
)
_EACH = re.compile(
    r"\b(?:each|every|apiece|per)\b|\b[وفب]?(?:لكل|كلا|كلتا|كلاهما)\b|\bكل (?:من|مقرر|ماده|واحد)"
)
#: Right behind a place that does not stand in brackets, or in brackets within them.
_NOT_IN_BRACKETS = r"(?!(?:[^()]++|\([^()]*+\))*+\))"
#: «TW203: next term». The code with the colon on it is no `_COURSE_TOKEN`.
_COLON_ON_A_COURSE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,4}-?[0-9]{3})(?=:(?![0-9]))")
#: Where another sentence begins. A dash does not begin one: it can join a course and its term.
_SENTENCE_BREAK = re.compile(r"(?<=[.!?؟])\s+|[;؛]")
#: Where a sentence can turn from the one term to the other, but for what stands in brackets: at
#: a comma, a dash or such a word. An «and» alone joins the courses of one list, or turns too.
_TERM_TURN = re.compile(
    r"(?:[,،]|:(?=\s(?!\s*[*_(]*\d))|\s[-*•–—](?=\s)|\b(?:but|while|whereas|then)\b"
    rf"|\s(?=(?:و?[أا]ما|و?لكن|بينما|ثم)\b|{_A_REASON.pattern})){_NOT_IN_BRACKETS}",
    re.IGNORECASE,
)
_AND = re.compile(rf"(?:\band\b|\s(?=و(?!احد|قت))){_NOT_IN_BRACKETS}", re.IGNORECASE)
#: What a term is told to have: a course, or a number of them or of hours.
_TOLD_OF_A_TERM = (_COURSE_TOKEN, _CREDIT_FIGURE, _COURSE_COUNT_FIGURE)

#: The words of a plain list: «… and in TW102 next term», «Next term: TW102», a row of a table.
_LITTLE_WORDS = re.compile(
    r"\b(?:and|but|while|whereas|then|so|since|because|in|for|on|at|with|of|from|to|during|over"
    r"|across|the|an?|your?|which|only|just|also|already|still|yet|again|both|all|each|here"
    r"|there|total|what|plus|right|yes|s)\b"
    r"|\b[وفبل]{0,3}(?:ال)?(?:في(?:ها?)?|من(?:ها?)?|الي|علي|مع|ضمن|خلال|لان|لانك|فقط|بس|ايضا|كمان"
    r"|اما|لكن(?:ها?)?|هذا|هذه|ذلك|الذي|التي|اللي|كل|مجموع|اجمالي)\b"
    r"|\b[وفبل]\b"
)
_TABLE_WORDS = re.compile(
    r"\b(?:terms?|semesters?|sections?|courses?|class(?:es)?|lectures?|credits?|hours?|times?"
    r"|rooms?|campus|load|status|am|pm)\b"
    r"|\b[وفبل]{0,3}(?:ال)?(?:فصل|ترم|دراسي(?:ه)?|شعبه|شعب|مقرر|مقررات|ماده|مواد|محاضره|محاضرات"
    r"|ساعه|ساعات|ساعاتك|معتمده|وقت|قاعه|عبء|حاله)\b"
)
_DAY_WORDS = re.compile(
    r"\b(?:days?|(?:sun|mon|tues?|wednes|thurs?)(?:days?)?|wed|mornings?|afternoons?)\b"
    r"|\b[وفبل]{0,3}(?:ال)?(?:يوم|ايام|احد|اثنين|ثلاثاء|اربعاء|خميس|صباح|صباحا|صبح|ظهر|مساء)\b"
)
#: That something is there. Beside other words they can say anything: «You have to pass TW102».
_HAS_WORDS = re.compile(
    r"\b(?:have|has|got|is|are|re|was|were|taking|take|studying|study|attending|attend|sitting"
    r"|sit|carrying|carry|come|meets?|part|contains?|includes?|belongs?)\b"
    r"|\b[وفبل]{0,2}(?:لديك|عندك|معك|لك|انت|تدرس\w*|تحضر|تاخذ|دوامك|جزء|[يت]حتوي|[يت]ضم)\b"
)
#: The same of what is to come: «You will have TW203 next term». With a number it can count what is
#: recommended too, and behind a condition it can be of any course.
_WILL_HAVE = re.compile(r"\b(?:will|ll|be)\b|\b[وف]?س(?:تدرس\w*|تحضر|تاخذ)\b|\b[وف]?س?[يت]كون\b")
#: That a course told before is. It is one of the words that a claim can have, not of an empty term.
_THEY_ARE = re.compile(r"\b(?:it|they)\b|\b[وفبل]{0,2}(?:هو|هي|هما)(?: ما)?\b")
_OF_BEFORE = re.compile(
    r"\b(?:it|its|that|they|those|these|both)\b"
    r"|\b[وفب]?(?:هو|هي|هما|هذا|هذي|هذه|ذلك|تلك|لكنه|لكنها|تراه|تراها|كلاهما)\b"
)
_SAYS_REGISTERED = re.compile(
    r"\b(?:registered|enrolled|timetable|schedule|your (?:week|courses|classes|lectures))\b"
    r"|\b[وفبل]{0,2}(?:ال)?(?:مسجل\w*|جدول|جدولك|محاضرتك|محاضراتك|مقرراتك|موادك)\b"
)
#: A word that denies, on its own. `_CLAIM_NEGATORS` are found inside of words too, which makes
#: «now», «another», «الآن» and «الأحد» deny.
_DENIES = re.compile(
    r"\b(?:no|not|none|nothing|never|cannot|without|empty|\w+n t)\b"
    r"|\b[وف]?(?:لا|ليس|ليست|لست|لم|لن|غير|مو|بدون|عدم|خالي|فاضي|فارغ)\b"
    r"|(?<!هو )(?<!هي )(?<!هما )(?<!هذا )\b[وف]?ما\b"
)
#: What it denies, for a whole term: «Nothing is registered for next term yet». «Not registered
#: yet» is said of a course, but for «You are not registered».
_YOU = re.compile(r"(?<!for )\byou\b|\byour\b|\b[وف]?(?:انت|انك|لست|جدولك)\b")
_ANYTHING = re.compile(
    r"\b(?:any|anything|none|nothing|empty|registrations?|courses?"
    r"|class(?:es)?|lectures?|credits?|hours?)\b"
    r"|\b[وفبل]{0,2}(?:ال)?(?:اي|شي|شيء|تسجيل|سجلت|تسجل|مقرر|مقررات|ماده|مواد|محاضره|محاضرات|ساعات"
    r"|خالي|فاضي|فارغ)\b"
)
#: That classes are on the days which it names: «Your classes now are on Sunday and Monday».
_CLASSES = re.compile(
    r"\b(?:class(?:es)?|lectures?|timetable|schedule|week|campus)\b"
    r"|\b\w*(?:محاضراتك?|محاضرتك|جدولك?|دوامك?|اسبوعك|تحضر|ايام دراسيه)\b"
)
#: «الساعة 10:00» is a time, and no number of hours.
_OCLOCK = re.compile(r"\bالساعة\b")
#: Not «You have nothing then», of a day that was named before. «The next term has nothing in it»
#: speaks of the term.
_ON_IT = re.compile(r"\b(?:it|then|them|those|فيه|فيها|حينها|وقتها)\b")
_AS_YET = re.compile(
    r"\b(?:far|do|did|file|recorded)\b|\b[وف]?(?:يوجد|توجد|للحين|حتي|الان|بعد|ابدا)\b"
)
#: Numbers in words, and the two courses or hours that are one word in Arabic.
_NUMBER_WORDS = {
    word: figure
    for figure, words in {
        "1": "one واحد واحده واحدا",
        "2": "two",
        "2 مقررات": "مقررين مقرران مادتين مادتان",
        "2 ساعات": "ساعتين ساعتان",
        "3": "three ثلاث ثلاثه",
        "4": "four اربع اربعه",
        "5": "five خمس خمسه",
        "6": "six ست سته",
        "7": "seven سبع سبعه",
        "8": "eight ثمان ثمانيه",
        "9": "nine تسع تسعه",
    }.items()
    for word in words.split()
}
_NUMBER_WORD = re.compile(rf"\b[وفب]?({'|'.join(_NUMBER_WORDS)})\b")


@dataclass(frozen=True)
class _Part:
    """A part of an answer, and the one of the two open terms that it speaks of: ``""`` = either.

    ``registered``: it says so of its courses, or has nothing beside them but that they are there.
    ``before`` and ``codes``: the courses in its sentence before it, and in all of it. ``days``: the
    days in all of it, and ``meets`` whether it says that these are the days of the classes.
    """

    text: str
    term: str
    names_it: bool = False
    registered: bool = False
    before: frozenset[str] = frozenset()
    codes: frozenset[str] = frozenset()
    days: frozenset[str] = frozenset()
    meets: bool = False


def _cut(at: re.Pattern[str], text: str) -> list[str]:
    """The text in pieces, each with the mark that ends it, so that nothing is lost between."""
    ends = [mark.end() for mark in at.finditer(text)]
    return [text[a:b] for a, b in zip([0, *ends], [*ends, len(text)], strict=True) if a < b]


def _nameless(folded: str, *names: re.Pattern[str]) -> str:
    """A folded text with a sign for each name of a term, and without those that it denies."""
    for name in (*_TERM_NAMES, *names):
        folded = name.sub("~", folded)
    return _NOT_OF_ONE.sub(" ", folded)


def _has_only(text: str, *words: re.Pattern[str]) -> bool:
    """Whether a text has no other words than these, courses, sections, rooms and terms."""
    for token in (_ROOM_NEAR, _COHORT_SECTION_TOKEN, _COURSE_TOKEN):
        text = token.sub(" ", text)
    folded = _nameless(_fold(text), _NAMES_EITHER)
    for known in words:
        folded = known.sub(" ", folded)
    return not re.search(r"[^\W\d_]", folded)


def _first_told(text: str) -> int | None:
    """Where the first thing stands that a term is told to have."""
    text = text.translate(_ARABIC_INDIC_DIGITS)
    for name in (_NUMBER_OF_A_TERM, _DISPLAY_TERM_INDEX):
        # «A 1448/2 course» and «Term 2 courses» give no number of courses.
        text = name.sub(lambda found: " " * len(found[0]), text)
    found = (kind.search(text) for kind in _TOLD_OF_A_TERM)
    return min((match.start() for match in found if match), default=None)


def _is_label(text: str) -> bool:
    """Whether it is the course that the rest of a line is about: «- **TW203**:»."""
    return _COURSE_TOKEN.search(text) is not None and _has_only(text)


def _tells_something(text: str) -> bool:
    """Whether it has a fact that is of one term: not «1.» of a list, nor «Here you are:»."""
    return (
        _first_told(text) is not None
        or _COHORT_SECTION_TOKEN.search(text) is not None
        or re.search(r"\d:\d\d", text.translate(_ARABIC_INDIC_DIGITS)) is not None
    )


def _is_list(text: str) -> bool:
    return _has_only(text, _LITTLE_WORDS, _TABLE_WORDS, _DAY_WORDS, _NUMBER_WORD)


def _days_told(text: str) -> frozenset[str]:
    """The days in a text, «Tuesdays» too."""
    return frozenset(_days_in_text(re.sub(r"(?<=day)s\b", "", text, flags=re.IGNORECASE)))


def _is_heading(sentence: str) -> bool:
    return re.search(r":[\s*_]*$|^\s*(?:#|\*\*[^*]+\*\*\s*$)", sentence) is not None


def _speaks_of_before(sentence: str) -> bool:
    """Whether it can say of which term the course before is: «And that is for next term»."""
    return not _is_heading(sentence) and (
        _is_plain(sentence) or _OF_BEFORE.search(_fold(sentence)) is not None
    )


def _is_plain(text: str, *more: re.Pattern[str]) -> bool:
    """Whether it says no more of its courses than that they are there."""
    words = (_LITTLE_WORDS, _TABLE_WORDS, _DAY_WORDS, _NUMBER_WORD, _HAS_WORDS, _THEY_ARE)
    return _has_only(text, *words, _SAYS_REGISTERED, *more)


def _right_before(found: re.Match[str], text: str) -> str:
    """The last words before it: what stands further away is not said of it."""
    return text[max(0, found.start() - 90) : found.start()]


def _term_named(text: str, now: str, other: str, last: str = "", fresh: bool = False) -> str | None:
    """The one of two terms that a text names: by its number, or as this one, the next, the last.

    None where it names none. ``""`` where it can be either: it names both, it only hints at one, or
    it says «this term» where the other one is what was named ``last``. Right behind that name
    (``fresh``) «now» is no name either: «For 1448/2 you are currently registered in …».
    """
    folded, text = _fold(text), text.translate(_ARABIC_INDIC_DIGITS)
    named: set[str] = set()
    around = False

    def names(before: str) -> bool:
        """Whether what stands before a name lets it speak of that term."""
        nonlocal around
        around = around or _AROUND_IT.search(before) is not None
        return not (_AROUND_IT.search(before) or _NOT_OF.search(before))

    def is_there(way: re.Pattern[str]) -> bool:
        return any([names(_right_before(name, folded)) for name in way.finditer(folded)])

    for number in _NUMBER_OF_A_TERM.finditer(text):
        term = f"{number[1]}/{number[2]}"
        if term in (now, other) and names(_fold(_right_before(number, text))):
            named.add(term)
    if is_there(_NAMES_RUNNING):
        named.add(now)
    later = [int(part) for part in other.split("/")] > [int(part) for part in now.split("/")]
    if is_there(_NAMES_NEXT if later else _NAMES_LAST) or (later and _NEXT_ALONE.search(text)):
        named.add(other)
    if not _OF_THE_PLAN.search(folded):
        named |= {term for term in (now, other) if is_there(_NAMES_BY_NUMBER[term[-1]])}
    for way, unsure in ((_NAMES_TODAY, fresh), (_NAMES_THIS, last == other)):
        if now not in named and is_there(way):
            if named or unsure:
                return ""
            named.add(now)
    if not named:
        return "" if around or _NAMES_EITHER.search(_nameless(folded)) else None
    return named.pop() if len(named) == 1 else ""


@dataclass
class _ReadByTerm:
    """Reads an answer from its beginning, in parts, and keeps the term that it speaks of.

    A part is about the term it names, else about the one named last. Before any is named, that
    is the one that the question names, else the one that is meant without a name. Behind a list a
    name is that of the whole list: «You are registered in TW102 and TW103 in 1448/2». Where the
    term cannot be told it can be either, as below a sentence about both.
    """

    now: str
    other: str
    about: str
    #: The term named last, and whether nothing was told behind that name yet.
    last: str = ""
    fresh: bool = False
    #: Another answer in the turn can list the courses of a term that it plans or forecasts.
    plans: bool = False
    registered: bool = False
    #: The name stood beside a course, so it is the one of that line: «- TW203: next term».
    beside: bool = False
    #: Whether anything was told since the last heading that names a term.
    told: bool = False
    #: Where the last course or fact begins that has no name of a term, nor has any behind it.
    unnamed: int | None = None
    #: The days in the line above, if it has nothing else: «**Wednesday and Thursday**».
    days: frozenset[str] = frozenset()
    #: Whether the sentence before is a question.
    asked: bool = False
    in_a_table: bool = False
    columns: list[str] = dataclasses.field(default_factory=list)
    parts: list[_Part] = dataclasses.field(default_factory=list)

    def read(self, answer: str) -> list[_Part]:
        gap = False
        for line in answer.splitlines(keepends=True):
            if line.strip():
                self._begin_a_line(line, gap=gap)
                if "|" not in line:
                    self.in_a_table, self.columns = False, []
                    for sentence in _cut(_SENTENCE_BREAK, line):
                        self._read_a_sentence(sentence)
                elif not self._read_a_row(line):
                    self._read_a_sentence(line)
            gap = not line.strip()
        return self.parts

    def _begin_a_line(self, line: str, *, gap: bool) -> None:
        """Without a name of its own a line goes on with the term of the one above. A course below
        one that has its term beside it can be of either, and so can other words behind a gap."""
        if gap:
            self.unnamed, self.days, self.in_a_table, self.columns = None, frozenset(), False, []
        if _term_named(line, self.now, self.other) is not None:
            return
        if (self.beside and _COURSE_TOKEN.search(line)) or (
            gap and self.told and not _is_plain(line)
        ):
            self.about, self.registered = "", False

    def _read_a_row(self, line: str) -> bool:
        """A row of a table that has to be read by its cells, as with a column for each term:
        «| Credit hours | 6 | 3 |»."""
        cells = re.sub(r"^\||\|$", "", line.strip()).split("|")
        begins, self.in_a_table = not self.in_a_table, True
        filled = [bool(re.search(r"[\w✓✔✅☑]", cell)) for cell in cells]
        heads = [_term_named(cell, self.now, self.other) for cell in cells]
        if {self.now, self.other} <= set(heads) and not _COURSE_TOKEN.search(line):
            self.columns = [head or "" for head in heads]
            # Below the table the talk can be of either.
            self.about, self.registered = "", False
        elif len(cells) == len(self.columns):
            columns = list(zip(cells, self.columns, filled, strict=True))
            label = next((cell for cell, term, full in columns if full and not term), "")
            for cell, term, full in columns:
                if full:
                    text = f"{label} {cell}\n" if term else f"{cell}\n"
                    plain, days = _is_plain(text) and not self.plans, _days_told(cell)
                    # Not «Sunday: —».
                    meets = plain and re.search(r"[:\-–—]\s*$", cell) is None
                    part = _Part(text, term, registered=plain, days=days, meets=meets)
                    self.parts.append(part)
        elif all(head is None for head in heads) and sum(filled) == 1 < len(cells):
            # «| Tuesday | — | — |»
            self.parts.append(_Part(line, ""))
        elif begins and sum(bool(_COURSE_TOKEN.search(cell)) for cell in cells) > 1:
            # Each course has a column, and its term is in a row below.
            self.about = ""
            return False
        else:
            return False
        return True

    def _read_a_sentence(self, clause: str) -> None:
        stretches = [_cut(_AND, stretch) for stretch in _cut(_TERM_TURN, clause)]
        pieces = [(piece, n) for n, stretch in enumerate(stretches) for piece in stretch]
        lists = [_is_list(piece) for piece, _n in pieces]
        tells = [_first_told(piece) for piece, _n in pieces]
        begin, codes = len(self.parts), frozenset(_course_codes_in_text(clause))
        # «You have 9 hours next term if you add both», «3 registered + 6 recommended = 9 hours»
        would_be = (
            any(_A_CONDITION.match(piece) for piece, _n in pieces)
            or _WOULD_BE.search(_fold(clause)) is not None
            or re.search(r"[+=]", clause) is not None
        )
        before: frozenset[str] = frozenset()
        if _is_heading(clause):
            # «**This term**» is the running one, whatever was told above it.
            self.last, self.fresh = "", False
        for i, (piece, _n) in enumerate(pieces):
            name = _term_named(piece, self.now, self.other, self.last, self.fresh)
            if name is not None:
                self.about, self.last = name, name or self.last
            elif _A_REASON.match(piece.lstrip(" -*•–")):
                self.about = ""
            named, here = name is not None, _course_codes_in_text(piece)
            more = [_WILL_HAVE] if here and not would_be else []
            if _SAYS_REGISTERED.search(_fold(piece)) or (_is_plain(piece, *more) and not lists[i]):
                self.registered = True
            elif not lists[i]:
                self.registered = False
            elif name is not None and all(lists[:i]) and not self.plans:
                self.registered = True
            claims = self.registered and bool(here or not would_be)
            self.parts.append(_Part(piece, self.about, named, claims, before, codes))
            before |= here
            self.fresh = tells[i] is None and (name == self.other or (self.fresh and not named))

        self._send_names_back(begin, pieces, lists, tells)
        parts = self.parts[begin:]
        named_here = next((part.term for part in parts if part.names_it), None)
        told = any(first is not None for first in tells)
        if named_here is not None:
            of_before = not codes and _speaks_of_before(clause)
            self.beside = bool(codes) or (of_before and self._leave_open(begin, named_here))
            self.unnamed, self.told = None, not _is_heading(clause)
        elif codes or (self.unnamed is None and _tells_something(clause)):
            self.unnamed = begin
        self.told = self.told or told
        self.about = parts[0].term if len({part.term for part in parts}) == 1 else ""
        self.parts[begin:] = self._with_its_days(clause, parts, named_here, codes)

    def _leave_open(self, begin: int, term: str) -> bool:
        """«You are registered in TW203. That is for next term.» So a card of a course can have its
        term in any of its lines. What stands before it is of either then: whether there is such."""
        if self.unnamed is None or self.parts[self.unnamed].term == term:
            return False
        card = self.parts[self.unnamed : begin]
        self.parts[self.unnamed : begin] = [replace(part, term="") for part in card]
        return True

    def _with_its_days(
        self, clause: str, parts: list[_Part], named: str | None, codes: frozenset[str]
    ) -> list[_Part]:
        """The parts of a sentence with the days that they are about, which can stand above it.
        A question, a denial that answers it, and a heading without a name are of either term."""
        days = _days_told(clause)
        meets = bool(days) and _is_plain(clause) and {part.term for part in parts} == {named}
        meets = meets and _CLASSES.search(_fold(clause)) is not None
        # «Any gaps between classes? None now.»
        answers = self.asked and not codes and _DENIES.search(_fold(clause)) is not None
        heads = named is None and not codes and _is_heading(clause)
        self.asked = clause.rstrip().endswith(("?", "؟"))
        parts = [replace(part, days=days or self.days, meets=meets) for part in parts]
        if self.asked or answers or heads:
            parts = [replace(part, term="", registered=False) for part in parts]
        if days:
            self.days = days if _has_only(clause, _LITTLE_WORDS, _DAY_WORDS) else frozenset()
        return parts

    def _send_names_back(
        self,
        begin: int,
        pieces: list[tuple[str, int]],
        lists: list[bool],
        tells: list[int | None],
    ) -> None:
        """A name can stand behind what it is the term of, up to where another name is."""
        parts, texts = self.parts[begin:], [piece for piece, _n in pieces]
        names = [i for i, part in enumerate(parts) if part.names_it]
        told = [i for i, first in enumerate(tells) if first is not None]
        if not names:
            return
        if len(parts[0].codes) == 1 and _is_label(texts[0]):
            # «TW203: 1448/2, M24, 3 credit hours» tells the hours of the course.
            told = [i for i in told if _course_codes_in_text(texts[i])]

        def leads(i: int) -> bool:
            """Whether the name stands before what is told in the same piece."""
            return _term_named(texts[i][: tells[i]], self.now, self.other) is not None

        # The stretch of each piece that has a name or a reason.
        marked = [
            n if parts[j].names_it or _A_REASON.match(text) else None
            for j, (text, n) in enumerate(pieces)
        ]
        # «TW203, next term, TW102, this term»: each name stands behind its course.
        each_behind = bool(told) and told[0] <= names[0] and told[-1] <= names[-1]
        each_behind = each_behind and not (told[0] == names[0] and leads(names[0]))
        for k, i in enumerate(names):
            piece, stretch = pieces[i]
            sure, first = _is_plain(piece), tells[i]
            if first is None:
                following = names[k + 1] if k + 1 < len(names) else len(pieces)
                if not each_behind and any(i < j < following for j in told):
                    continue
            elif leads(i) or not (lists[i] or (sure and _is_list(piece[:first]))):
                continue
            named_before = set(marked[:i]) - {stretch, None}
            its_own = not named_before or (first is None and each_behind)
            for j in range(i - 1, -1, -1):
                part, n = self.parts[begin + j], pieces[j][1]
                # The first words of «You are registered in TW102 and TW103 in 1448/2» belong to
                # its list. Those of «I sit in TW102 and TW203 is registered for 1448/2» do not.
                of_the_list = all(lists[j + 1 : i]) and (lists[i] or lists[j])
                if (
                    part.names_it
                    or (n in named_before and not its_own)
                    or not (first is None or of_the_list)
                ):
                    break
                self.parts[begin + j] = replace(
                    part,
                    term=parts[i].term if sure and (n == stretch or its_own) else "",
                    registered=part.registered or (parts[i].registered and lists[j]),
                )


def _parts_by_term(answer: str, rows: list[dict[str, Any]], question: str) -> list[_Part]:
    """The answer in parts, each with the term that it speaks of, while two terms are open."""
    terms = _two_terms(rows)
    if terms is None:
        return [_Part(answer, "")]
    now, other, unnamed = terms
    plans = any(row.get("tool") in ("graduation_progress", "my_plan_by_term") for row in rows)
    asked = _term_named(question, now, other) or ""
    reader = _ReadByTerm(now, other, asked or unnamed, asked, asked == other != unnamed, plans)
    return reader.read(_COLON_ON_A_COURSE.sub(r"\1 ", answer))


def _exact_figure_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    """Whether an explicitly typed count/credit/term figure contradicts evidence.

    Figures bind to their unit and subject in the same clause.  This avoids treating
    a course code, room, clock time, Hijri term, or cited page as an academic total.
    """
    timetables = [
        part for row in rows if row.get("tool") == "my_timetable" for part in _timetable_parts(row)
    ]
    recommendations = [row for row in rows if row.get("tool") == "recommend_courses"]
    progress_rows = [row for row in rows if row.get("tool") == "my_progress"]
    graduations = [row for row in rows if row.get("tool") == "graduation_progress"]

    for clause in _clauses(answer):
        credit_figures = _credit_figures(clause)
        term_figures = _term_figures(clause)
        count_figures = _course_count_after_term_disambiguation(
            clause, _course_count_figures(clause), term_figures
        )
        percent_figures = _figures(_PERCENT_FIGURE, clause)

        if credit_figures and _has_words(clause, _TIMETABLE_WORDS) and timetables:
            expected: set[float] = set()
            for row in timetables:
                expected |= _number_set(
                    row.get("registered_credit_hours"), row.get("expected_credit_hours")
                )
            if expected and not credit_figures <= expected:
                return True

        if count_figures and _has_words(clause, _TIMETABLE_WORDS) and timetables:
            expected = set()
            for row in timetables:
                expected |= _number_set(
                    row.get("registered_course_count"), row.get("expected_course_count")
                )
            if expected and not count_figures <= expected:
                return True

        if credit_figures and _has_words(clause, _RECOMMENDATION_WORDS) and recommendations:
            expected = set()
            for row in recommendations:
                recommended_total = _sum_known_credits(row.get("recommendations"))
                expected |= _number_set(recommended_total)
                expected |= _number_set(
                    *(
                        item.get("credit_hours")
                        for item in (row.get("recommendations") or [])
                        if isinstance(item, dict)
                    )
                )
                expected |= _number_set(
                    _nested(row, "credit_policy", "recommended_credit_hours"),
                    _nested(row, "recommendation_policy", "recommended_credit_hours"),
                    _nested(row, "credit_policy", "max_recommended_credit_hours"),
                    _nested(row, "recommendation_policy", "max_recommended_credit_hours"),
                )
            if expected and not credit_figures <= expected:
                return True

        if count_figures and _has_words(clause, _RECOMMENDATION_WORDS) and recommendations:
            expected = set().union(
                *(
                    _number_set(
                        row.get("recommendation_count"), len(row.get("recommendations") or [])
                    )
                    for row in recommendations
                )
            )
            if expected and not count_figures <= expected:
                return True

        if count_figures and _has_words(clause, _PROGRESS_WORDS) and progress_rows:
            expected = set()
            for row in progress_rows:
                counts = row.get("counts") if isinstance(row.get("counts"), dict) else {}
                expected |= _number_set(*counts.values())
            if expected and not count_figures <= expected:
                return True

        progress_impact_figure_supported = False
        if (
            count_figures
            and progress_rows
            and _has_words(
                clause,
                ("متطلب", "تنتظر", "سلسلة", "prerequisite", "unlock", "chain"),
            )
        ):
            impact_figures = _numeric_values_for_keys(
                progress_rows,
                {
                    "requested_priority_limit",
                    "sole_remaining_prerequisite_count",
                    "on_prerequisite_chain_of_count",
                },
            )
            progress_impact_figure_supported = bool(
                impact_figures and count_figures <= impact_figures
            )

        graduation_context = (
            _has_words(clause, _GRADUATION_WORDS)
            or bool(credit_figures and _has_words(clause, _REMAINING_WORDS + _EARNED_WORDS))
            or bool(term_figures)
        )
        if (
            not graduations
            and (credit_figures or count_figures or term_figures or percent_figures)
            and _has_words(clause, _PERSONAL_GRADUATION_CLAIM_WORDS)
            and not progress_impact_figure_supported
        ):
            # Comparison and replacement payloads carry their own server-
            # computed graduation-shaped numbers (terms_saved, unlock counts,
            # estimated additional terms per option).  Quoting one of those IS
            # a supported claim even with no graduation_progress row in the
            # turn - refusing them made the server's own safe summaries fail
            # this validator the moment their tools joined EXACT_FACT_TOOLS.
            # The exemption is figures-present-in-evidence, for THIS branch
            # only; label-to-value relations remain _metric_claim_mismatch's
            # job whenever real graduation evidence exists.
            # Graduation-SHAPED keys only, not every numeric leaf: a payload
            # also carries the academic year, the term, ranks and search
            # counters, and "every leaf" meant any small integer in a personal
            # graduation claim was laundered - a 1448/1 row alone supported
            # «يتبقى لتخرجك فصل واحد».
            payload_figures = _numeric_values_for_keys(
                [
                    row
                    for row in rows
                    if row.get("tool")
                    in {
                        "feasible_course_replacements",
                        "course_choice_comparison",
                        "recommend_feasible_course_addition",
                        "rank_current_course_drop_impact",
                        "improve_current_timetable",
                    }
                ],
                {
                    "terms_saved",
                    "term_difference",
                    "estimated_additional_terms",
                    "estimated_terms_including_planning_baseline",
                    "lower_bound_additional_terms",
                    "lower_bound_terms_including_planning_baseline",
                    "direct_unlock_count",
                    "on_prerequisite_chain_of_count",
                    "sole_remaining_prerequisite_count",
                    "chain_course_count",
                    "clash_free_count",
                    "clash_free_section_count",
                    "clashing_count",
                    "sections_on_file",
                    "credit_hours",
                },
            )
            figures = credit_figures | count_figures | term_figures | percent_figures
            if not (payload_figures and figures <= payload_figures):
                return True
        if graduations and graduation_context:
            if count_figures:
                expected = set()
                for row in graduations:
                    expected |= _number_set(
                        row.get("plan_courses_passed"),
                        row.get("plan_courses_total"),
                        row.get("courses_remaining"),
                    )
                if expected and not count_figures <= expected:
                    return True
            if percent_figures:
                expected = set().union(
                    *(_number_set(row.get("percent_complete")) for row in graduations)
                )
                if expected and not percent_figures <= expected:
                    return True
            if credit_figures:
                expected = set()
                gate_clause = _has_words(clause, ("الشرط", "شرط", "استيفاء", "gate", "requirement"))
                for row in graduations:
                    if _has_words(clause, _REMAINING_WORDS):
                        expected |= _number_set(row.get("credits_remaining_in_plan"))
                        # A gate sentence states the gate's OWN shortfall, not
                        # the plan's. _metric_claim_mismatch already carves this
                        # out; without the same carve-out here the server's
                        # blocker line rejected itself.
                        if gate_clause:
                            expected |= _numeric_values_for_keys(
                                row.get("credit_hour_gates")
                                or row.get("unresolved_requirements")
                                or [],
                                {"remaining"},
                            )
                    elif _has_words(clause, _EARNED_WORDS):
                        expected |= _number_set(
                            row.get("credits_earned_registrar"), row.get("passed_credits_in_plan")
                        )
                    else:
                        expected |= _number_set(
                            row.get("planning_baseline_credits"),
                            row.get("max_credits_per_term"),
                        )
                        expected |= _numeric_values_for_keys(
                            row.get("credit_hour_gates")
                            or row.get("unresolved_requirements")
                            or [],
                            {"required", "effective", "effective_in_scenario", "remaining"},
                        )
                if expected and not credit_figures <= expected:
                    return True
            if term_figures:
                expected = set()
                term_keys = (
                    "estimated_additional_terms",
                    "estimated_terms_including_planning_baseline",
                    "lower_bound_additional_terms",
                    "lower_bound_terms_including_planning_baseline",
                )
                for row in graduations:
                    expected |= _number_set(
                        *(row.get(key) for key in term_keys),
                        row.get("terms_estimate"),
                    )
                    # A what-if payload is the SCENARIO report at top level;
                    # the baseline it was compared against lives only under
                    # what_if.baseline.  A comparison answer necessarily
                    # quotes BOTH sides - «1 قبل التغيير، مقابل 2 بعده» -
                    # plus the server-computed difference between them, and
                    # with only the top level mined the deterministic safe
                    # composer's own truthful comparison failed this check
                    # and the turn abstained.
                    for sides in _graduation_what_if_side_pairs(row):
                        for side in sides:
                            expected |= _number_set(*(side.get(key) for key in term_keys))
                        if len(sides) == 2:
                            for key in term_keys:
                                before, after = sides[0].get(key), sides[1].get(key)
                                if (
                                    isinstance(before, int | float)
                                    and isinstance(after, int | float)
                                    and not isinstance(before, bool)
                                    and not isinstance(after, bool)
                                ):
                                    expected.add(float(abs(after - before)))
                if expected and not term_figures <= expected:
                    return True
    return False


def _post_baseline_phase_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    """Reject pre-baseline remaining totals relabelled as post-baseline facts.

    ``courses_remaining`` and ``credits_remaining_in_plan`` currently describe the
    record before the planning-baseline courses are assumed passed.  A matching
    number therefore does not support the sentence "after those courses pass".
    The phase is part of the fact, not decoration around it.
    """
    graduations = [row for row in rows if row.get("tool") == "graduation_progress"]
    if not graduations:
        return False
    clauses = _clauses(answer)
    for index, clause in enumerate(clauses):
        if not _has_words(clause, _POST_BASELINE_WORDS):
            continue
        # A phase heading commonly owns the two bullets immediately beneath it.
        phase_text = " ".join(clauses[index : index + 3])
        course_figures = _course_count_figures(phase_text)
        credit_figures = _credit_figures(phase_text)
        for row in graduations:
            if course_figures:
                explicit = _number_set(row.get("courses_remaining_after_planning_baseline"))
                if not explicit or not course_figures <= explicit:
                    return True
            if credit_figures and _has_words(phase_text, _REMAINING_WORDS):
                explicit = _number_set(row.get("credits_remaining_after_planning_baseline"))
                if not explicit or not credit_figures <= explicit:
                    return True
    return False


_EMPTY_EVIDENCE_WORDS = (
    "لا توجد",
    "لا يوجد",
    "لا تتوفر",
    "لا يظهر",
    "no new",
    "none",
    "empty",
    "not on file",
    "no registration is on file",
)


def _tool_signature_present(answer: str, row: dict[str, Any]) -> bool:
    """Has the draft actually surfaced at least one typed fact from this result?"""
    answer_codes = _course_codes_in_text(answer)
    evidence_codes = _course_codes_in_evidence(row)
    if answer_codes & evidence_codes:
        return True

    tool = str(row.get("tool") or "")
    if tool == "my_timetable":
        sections = _section_labels_in_timetable([row])
        named = {match.group(1).upper() for match in _SECTION_NEAR.finditer(answer or "")}
        if sections & named:
            return True
        figures = set().union(
            *(
                _number_set(row.get(key))
                for key in (
                    "registered_course_count",
                    "expected_course_count",
                    "registered_credit_hours",
                    "expected_credit_hours",
                )
            )
        )
        spoken = _course_count_figures(answer) | _credit_figures(answer)
        return bool(figures & spoken)

    if tool == "recommend_courses":
        count = int(row.get("recommendation_count") or 0)
        if count == 0 and any(_fold(word) in _fold(answer) for word in _EMPTY_EVIDENCE_WORDS):
            return True
        figures = _number_set(count, _sum_known_credits(row.get("recommendations")))
        spoken = _course_count_figures(answer) | _credit_figures(answer)
        return bool(figures & spoken and _has_words(answer, _RECOMMENDATION_WORDS))

    if tool == "my_progress":
        counts = row.get("counts") if isinstance(row.get("counts"), dict) else {}
        if not counts and not evidence_codes:
            # Some injected/test clients expose only an opaque summary.  There is
            # no typed fact here on which a deterministic completeness decision can
            # be based, so stay silent instead of pretending the prose was parsed.
            return True
        figures = _number_set(*counts.values())
        spoken = _course_count_figures(answer)
        return bool(figures & spoken and _has_words(answer, _PROGRESS_WORDS))

    if tool == "graduation_progress":
        what_if = row.get("what_if") if isinstance(row.get("what_if"), dict) else None
        if what_if:
            folded_answer = _fold(answer)
            if bool(what_if.get("no_proven_improvement")) and any(
                _fold(phrase) in folded_answer
                for phrase in (
                    "no one-for-one replacement proven",
                    "no replacement proven",
                    "لم يثبت",
                    "لا يوجد استبدال مثبت",
                    "لم تجد المحاكاة استبدالا مثبتا",
                )
            ):
                return True
            rejected_count = _as_number(what_if.get("unproven_blocker_progress_pairs"))
            if rejected_count is not None and _has_words(
                answer, ("استبدال", "عائق", "replacement", "blocker")
            ):
                spoken_numbers = {
                    number
                    for match in _TAIL_NUMBER.finditer(_NOT_A_FIGURE.sub(" ", answer or ""))
                    if (number := _as_number(match.group(1))) is not None
                }
                if rejected_count in spoken_numbers:
                    return True
        figures = _number_set(
            row.get("percent_complete"),
            row.get("credits_remaining_in_plan"),
            row.get("estimated_additional_terms"),
            row.get("estimated_terms_including_planning_baseline"),
            row.get("lower_bound_additional_terms"),
            row.get("lower_bound_terms_including_planning_baseline"),
        )
        spoken = _figures(_PERCENT_FIGURE, answer) | _credit_figures(answer) | _term_figures(answer)
        return bool(figures & spoken and _has_words(answer, _GRADUATION_WORDS))
    if tool == "build_timetable_proposal":
        target = _as_number(row.get("target_credits"))
        if target is not None and target in _credit_figures(answer):
            return True
        planner_names: set[str] = set()
        for alternative in row.get("alternatives") or []:
            if not isinstance(alternative, dict):
                continue
            option = str(alternative.get("option") or "").strip()
            if option:
                planner_names.add(option.upper())
            planner_names |= {
                str(name).strip().upper()
                for name in (alternative.get("planner_options") or [])
                if str(name).strip()
            }
        if planner_names and any(name in (answer or "").upper() for name in planner_names):
            return True
        return bool(answer_codes & evidence_codes)
    return False


_SCHEDULE_KIND_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("EXPECTED_PLAN", ("الجدول المتوقع", "خطة متوقعة", "expected timetable", "expected plan")),
    (
        "REGISTERED",
        (
            "الجدول المسجل",
            "الجدول المسجّل",
            "مسجل فعليا",
            "مسجّل فعليًا",
            "registered timetable",
            "actual registration",
        ),
    ),
    ("PROPOSAL", ("الجدول المقترح", "الخيار", "مقترح", "proposal", "option")),
)

_DAY_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("SUN", ("sun", "sunday", "الأحد", "الاحد")),
    ("MON", ("mon", "monday", "الاثنين", "الإثنين")),
    ("TUE", ("tue", "tues", "tuesday", "الثلاثاء")),
    ("WED", ("wed", "wednesday", "الأربعاء", "الاربعاء")),
    ("THU", ("thu", "thur", "thursday", "الخميس")),
    ("FRI", ("fri", "friday", "الجمعة")),
    ("SAT", ("sat", "saturday", "السبت")),
)


def _schedule_kind_from_text(text: str) -> str:
    folded = _fold(text)
    for kind, words in _SCHEDULE_KIND_WORDS:
        if any(_fold(word) in folded for word in words):
            return kind
    return ""


def _canonical_day(value: Any) -> str:
    folded = _fold(str(value or ""))
    for day, aliases in _DAY_ALIASES:
        if any(folded == _fold(alias) or _fold(alias) in folded for alias in aliases):
            return day
    return str(value or "").strip().upper()


def _days_in_text(text: str) -> set[str]:
    folded = _fold(text)
    return {
        day
        for day, aliases in _DAY_ALIASES
        if any(
            re.search(rf"(?<![A-Za-z]){re.escape(_fold(alias))}(?![A-Za-z])", folded)
            for alias in aliases
        )
    }


def _row_schedule_kind(row: dict[str, Any]) -> str:
    kind = str(row.get("schedule_kind") or "").strip().upper()
    if kind:
        return kind
    return "EXPECTED_PLAN" if row.get("is_expected_plan") else "REGISTERED"


def _schedule_evidence(
    rows: list[dict[str, Any]],
) -> tuple[set[tuple[str, str, str]], set[tuple[str, str, str, str, str, str, str]]]:
    """Typed registration and meeting relations, preserving their schedule source."""
    registrations: set[tuple[str, str, str]] = set()
    meetings: set[tuple[str, str, str, str, str, str, str]] = set()
    for row in [part for whole in rows for part in _timetable_parts(whole)]:
        tool = str(row.get("tool") or "")
        if tool == "my_timetable":
            kind = _row_schedule_kind(row)
            registration_rows = [
                item for item in row.get("registrations") or [] if isinstance(item, dict)
            ]
            if not registration_rows:
                registration_rows = [
                    item for item in row.get("meetings") or [] if isinstance(item, dict)
                ]
            for item in registration_rows:
                code = _normalise_course_token(item.get("course_code"))
                section = str(item.get("section") or "").strip().upper()
                if code:
                    registrations.add((kind, code, section))
            for item in row.get("meetings") or []:
                if not isinstance(item, dict):
                    continue
                code = _normalise_course_token(item.get("course_code"))
                section = str(item.get("section") or "").strip().upper()
                if not code:
                    continue
                meetings.add(
                    (
                        kind,
                        code,
                        section,
                        _canonical_day(item.get("day")),
                        str(item.get("start") or item.get("start_time") or "").strip(),
                        str(item.get("end") or item.get("end_time") or "").strip(),
                        str(item.get("room") or "").strip().upper(),
                    )
                )
        elif tool == "build_timetable_proposal":
            # The payload's OWN baseline: «ابني لي جدول جديد» around a full
            # current registration returns zero alternatives and the whole
            # answer speaks about baseline_sections - which this miner never
            # read, so every truthful clock claim about the student's existing
            # week was refused as unsupported and the turn always abstained.
            baseline_kind = str(row.get("baseline_kind") or "").strip().upper() or "REGISTERED"
            for item in row.get("baseline_sections") or []:
                if not isinstance(item, dict):
                    continue
                code = _normalise_course_token(item.get("course_code"))
                section = str(item.get("section") or "").strip().upper()
                if not code:
                    continue
                registrations.add((baseline_kind, code, section))
                for meeting in item.get("meetings") or []:
                    # The provenance helper flattens meetings to the
                    # "SUN 09:00-10:15" spelling; dicts stay handled for the
                    # projector's shape, symmetric with my_clash_free_sections.
                    if isinstance(meeting, dict):
                        day = str(meeting.get("day") or "")
                        start = str(meeting.get("start") or meeting.get("start_time") or "")
                        end = str(meeting.get("end") or meeting.get("end_time") or "")
                    else:
                        parsed = _MEETING_STRING.match(str(meeting or ""))
                        if not parsed:
                            continue
                        day, start, end = parsed.groups()
                    if not (day and start and end):
                        continue
                    meetings.add(
                        (
                            baseline_kind,
                            code,
                            section,
                            _canonical_day(day),
                            start.strip(),
                            end.strip(),
                            str(item.get("room") or "").strip().upper(),
                        )
                    )
            for index, alternative in enumerate(row.get("alternatives") or [], start=1):
                if not isinstance(alternative, dict):
                    continue
                option = str(alternative.get("option") or "").strip().upper()
                if not option:
                    option = (
                        "+".join(
                            str(value).strip().upper()
                            for value in alternative.get("planner_options") or []
                            if str(value).strip()
                        )
                        or f"A{index}"
                    )
                kind = f"PROPOSAL:{option}"
                for item in alternative.get("courses") or []:
                    if not isinstance(item, dict):
                        continue
                    code = _normalise_course_token(item.get("course_code"))
                    section = str(item.get("section") or "").strip().upper()
                    if code:
                        registrations.add((kind, code, section))
                for item in alternative.get("meetings") or []:
                    if not isinstance(item, dict):
                        continue
                    code = _normalise_course_token(item.get("course_code"))
                    section = str(item.get("section") or "").strip().upper()
                    if not code:
                        continue
                    meetings.add(
                        (
                            kind,
                            code,
                            section,
                            _canonical_day(item.get("day")),
                            str(item.get("start") or "").strip(),
                            str(item.get("end") or "").strip(),
                            str(item.get("room") or "").strip().upper(),
                        )
                    )
        elif tool == "my_clash_free_sections":
            # Recorded sections are facts about the CATALOGUE, not about the
            # student's registration, so they carry their own kind.  A row the
            # payload itself marks as the student's current section addition-
            # ally supports a REGISTERED claim.
            #
            # The payload key is "courses" - the executor and the remote
            # projector both spell it that way.  A first version read
            # "results", which exists in no real payload, so the whole arm was
            # dead code and its only test was written to the same wrong shape.
            # "indeterminate" rows are recorded sections too (their meeting
            # data is merely incomplete); quoting one must not read as an
            # invention.
            for result in row.get("courses") or []:
                if not isinstance(result, dict):
                    continue
                code = _normalise_course_token(result.get("course_code"))
                if not code:
                    continue
                for bucket in ("clash_free", "clashing", "indeterminate"):
                    for entry in result.get(bucket) or []:
                        if not isinstance(entry, dict):
                            continue
                        section = _normalise_section_label(entry.get("section"))
                        if not section:
                            continue
                        registrations.add(("SECTIONS", code, section))
                        if entry.get("is_current_section"):
                            registrations.add(("REGISTERED", code, section))
                        for meeting in entry.get("meetings") or []:
                            # Two spellings cross this seam: the executor's
                            # flattened "SUN 09:00-10:15" strings and the
                            # legacy projector's {day, start, end} dicts.
                            if isinstance(meeting, dict):
                                day = str(meeting.get("day") or "")
                                start = str(meeting.get("start") or "")
                                end = str(meeting.get("end") or "")
                            else:
                                parsed = _MEETING_STRING.match(str(meeting or ""))
                                if not parsed:
                                    continue
                                day, start, end = parsed.groups()
                            if not (day and start and end):
                                continue
                            for kind in (
                                ("SECTIONS", "REGISTERED")
                                if entry.get("is_current_section")
                                else ("SECTIONS",)
                            ):
                                meetings.add(
                                    (
                                        kind,
                                        code,
                                        section,
                                        _canonical_day(day),
                                        start.strip(),
                                        end.strip(),
                                        str(entry.get("room") or "").strip().upper(),
                                    )
                                )
                # The lists above end after twenty sections. The student's own is always here.
                for kind, held in (
                    ("REGISTERED", "currently_registered_sections"),
                    ("EXPECTED_PLAN", "expected_plan_sections"),
                ):
                    for label in result.get(held) or []:
                        registrations.add((kind, code, _normalise_section_label(label)))
                _add_make_room_evidence(
                    code,
                    result.get("changes_that_make_room"),
                    str(row.get("baseline_kind") or "").strip().upper(),
                    registrations,
                    meetings,
                )
    return registrations, meetings


def _add_make_room_evidence(
    asked_code: str,
    found: object,
    baseline_kind: str,
    registrations: set[tuple[str, str, str]],
    meetings: set[tuple[str, str, str, str, str, str, str]],
) -> None:
    """What the ways of ``changes_that_make_room`` name, as recorded sections and classes.

    The section a way takes from the student is also what they hold now.
    """
    if not isinstance(found, dict):
        return

    def add(code: str, row: dict[str, Any], label: object) -> None:
        times = [_MEETING_STRING.match(str(m)) for m in row.get("meetings") or []]
        for name in (label, *(row.get("same_times") or [])):
            section = _normalise_section_label(name)
            if not section:
                continue
            registrations.add(("SECTIONS", code, section))
            for parsed in filter(None, times):
                day, start, end = parsed.groups()
                meetings.add(("SECTIONS", code, section, _canonical_day(day), start, end, ""))

    for way in found.get("ways") or []:
        if not isinstance(way, dict):
            continue
        add(asked_code, way, way.get("section"))
        for change in way.get("sections_to_change") or []:
            if not isinstance(change, dict):
                continue
            code = _normalise_course_token(change.get("course_code"))
            held = _normalise_section_label(change.get("from_section"))
            if not code:
                continue
            add(code, change, change.get("to_section"))
            if held:
                registrations.add((baseline_kind, code, held))


#: "SUN 09:00-10:15" - the flattened meeting spelling my_clash_free_sections uses.
_MEETING_STRING = re.compile(
    r"\s*([A-Za-z]{3,9})\s+([0-2]?[0-9]:[0-5][0-9])\s*-\s*([0-2]?[0-9]:[0-5][0-9])\s*\Z"
)


def _kind_matches(claimed: str, actual: str) -> bool:
    if not claimed:
        return True
    if claimed == "PROPOSAL":
        return actual.startswith("PROPOSAL:")
    return claimed == actual


#: Verb forms as well as nouns. _RECOMMENDATION_WORDS targets «توصية»/«موصى»,
#: which the adviser's own commonest phrasing «يوصي النظام» does not contain -
#: ي-و-ص-ي shares no substring with «توص». A scope reset that cannot see the
#: sentence announcing a recommendation is no reset at all.
_RECOMMENDATION_SCOPE_WORDS = _RECOMMENDATION_WORDS + ("يوص", "نوص", "ننصح", "ينصح")


#: The end of a sentence, whatever marks it bold.
_SENTENCE_END = re.compile(r"[.!?؟][*_\s]*$")


def _without_the_servers_own(answer: str, rows: list[dict[str, Any]]) -> str:
    """The answer without the lines that the server writes of this evidence, word for word.

    They say which sections are on file, and what a change of section would let in. That is no
    claim about a timetable, whatever the lines above speak of. A line with anything else in it
    stays and is read whole. So does one below a line that names a section and no course and has
    not come to its end: what it claims would be claimed of the course in the next.
    """
    own = set(section_sentences.true_of(rows))
    lines: list[str] = []
    above = ""
    for line in answer.splitlines():
        if not line.strip():
            lines.append("")
            continue
        runs_on = (
            (_SECTION_NEAR.search(above) or _COHORT_SECTION_TOKEN.search(above))
            and not _COURSE_TOKEN.search(above)
            and not _SENTENCE_END.search(above)
        )
        if runs_on or _LIST_ITEM.sub("", line).strip() not in own:
            lines.append(line)
            above = line
    return "\n".join(lines)


def _schedule_relation_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    registrations, meetings = _schedule_evidence(rows)
    if not registrations and not meetings:
        return False

    active_kind = ""
    for line in _lines(_without_the_servers_own(answer, rows)):
        line_kind = _schedule_kind_from_text(line)
        if line_kind:
            active_kind = line_kind
        elif _has_words(line, _RECOMMENDATION_SCOPE_WORDS):
            # A recommendation is a different relation from a registration.
            # A heading such as «في الجدول المسجل لديك» scopes the lines that
            # continue it, but not one that switches to what the system
            # suggests. Inheriting REGISTERED across that switch made the
            # commonest adviser answer shape - registered courses on one line,
            # a recommendation on the next - an unsupported academic fact,
            # even with both tools' evidence present and both lines true.
            active_kind = ""
        for clause in _clauses(line):
            # Attribution windows.  Arabic writes the section BEFORE the course
            # («الشعبة M1 لمقرر AI331»), so a window opening AT the code loses
            # the leading section and a real time attributed to the wrong
            # section reads as clean.  But blindly extending every window
            # backwards leaks the PREVIOUS item's trailing attributes into the
            # next code.  The list comma is the real item boundary: split into
            # comma chunks first; a chunk with one code owns the whole chunk,
            # and only a multi-code comma-free chunk falls back to trailing
            # windows.
            segments: list[tuple[str, str]] = []
            for chunk in re.split(r"[،,]", clause):
                chunk_codes = list(_COURSE_TOKEN.finditer(chunk))
                if not chunk_codes:
                    # "AI1, section M6, Monday 13:00" - English apposition puts
                    # the attributes in codeless chunks that belong to the
                    # code before them.
                    if segments:
                        code, text = segments[-1]
                        segments[-1] = (code, text + " " + chunk)
                    continue
                if len(chunk_codes) == 1:
                    segments.append((_normalise_course_token(chunk_codes[0].group(0)), chunk))
                    continue
                for index, code_match in enumerate(chunk_codes):
                    end = (
                        chunk_codes[index + 1].start()
                        if index + 1 < len(chunk_codes)
                        else len(chunk)
                    )
                    segments.append(
                        (
                            _normalise_course_token(code_match.group(0)),
                            chunk[code_match.start() : end],
                        )
                    )
            for code, segment in segments:
                claimed_kind = _schedule_kind_from_text(segment) or active_kind
                sections = {match.group(1).upper() for match in _SECTION_NEAR.finditer(segment)}
                if not sections:
                    sections = {
                        match.group(1).upper() for match in _COHORT_SECTION_TOKEN.finditer(segment)
                    } - {match.group(1).upper() for match in _ROOM_NEAR.finditer(segment)}
                times = [_ascii_clock(m.group(1)) for m in _CLOCK_TOKEN.finditer(segment)]
                rooms = {match.group(1).upper() for match in _ROOM_NEAR.finditer(segment)}
                days = _days_in_text(segment)

                if sections or claimed_kind:
                    if not any(
                        relation_code == code
                        and (not sections or relation_section in sections)
                        and _kind_matches(claimed_kind, relation_kind)
                        for relation_kind, relation_code, relation_section in registrations
                    ):
                        return True

                if times or rooms or days:
                    matching = []
                    for relation in meetings:
                        kind, relation_code, section, day, start, finish, room = relation
                        if relation_code != code or not _kind_matches(claimed_kind, kind):
                            continue
                        if sections and section not in sections:
                            continue
                        if days and day not in days:
                            continue
                        # room == "" means the payload did not record one -
                        # a blank is no evidence AGAINST any claimed room.
                        if rooms and room and room not in rooms:
                            continue
                        if len(times) >= 2 and (start, finish) != (times[0], times[1]):
                            continue
                        if len(times) == 1 and times[0] not in {start, finish}:
                            continue
                        matching.append(relation)
                    if not matching:
                        return True
    return False


def _terms_mixed_up(answer: str, rows: list[dict[str, Any]], question: str) -> bool:
    """Whether an answer tells of one open term what only the other one has.

    That is a course that is registered, its section, its time, or the number or the hours of
    them; or that a term has none in which something is registered. What the other tools of the
    turn say stays evidence for both terms.
    """
    answer = _without_the_servers_own(answer, rows)
    parts = _parts_by_term(answer, rows, question)
    if all(part.term == "" for part in parts):
        return False
    every = [part for row in rows for part in _timetable_parts(row)]
    weeks = {_term_of(week): week for week in every if week.get("tool") == "my_timetable"}
    held = {
        term: {code for _kind, code, _section in _schedule_evidence([week])[0]}
        for term, week in weeks.items()
    }
    every_held = set().union(*held.values())

    for term, stretch in groupby(parts, key=lambda part: part.term):
        if not term:
            continue
        here, week, run = held.get(term, set()), weeks.get(term, {}), list(stretch)
        denied = [_DENIES.search(_fold(part.text)) is not None for part in run]
        # With the colons as the answer has them: the older rules see no course in «TW203:».
        # What denies is left out, but what is around it does not become one sentence.
        text = "".join("\n" if no else part.text for part, no in zip(run, denied, strict=True))
        text = text.replace(" :", ":")
        known = [row for row in every if row.get("tool") != "my_timetable" or _term_of(row) == term]
        theirs = [other for of, other in weeks.items() if of != term]
        labels = _section_labels_in_timetable(theirs) - _section_labels_in_timetable(known)
        if _unsupported_timetable_values(text, known) or _schedule_relation_mismatch(text, known):
            return True
        for part, no in zip(run, denied, strict=True):
            if no:
                # Not «Apart from TW203, nothing is registered», nor «TW202: not registered».
                named = part.before - every_held or part.codes & here
                if here and not named and _empties(part, week):
                    return True
            elif labels & {found[1].upper() for found in _COHORT_SECTION_TOKEN.finditer(part.text)}:
                return True
            elif part.registered and (
                _course_codes_in_text(part.text) & (every_held - here) or _miscounts(part, week)
            ):
                return True
    return False


def _days_of(week: dict[str, Any]) -> set[str]:
    return {_canonical_day(day) for day in _values_for_key(week.get("meetings"), "day")}


def _miscounts(part: _Part, week: dict[str, Any]) -> bool:
    """Whether a part that tells what is registered in a week gives it another number of courses
    or hours, or a day that it does not have."""
    said = part.text.translate(_ARABIC_INDIC_DIGITS)
    for token in (_ROOM_NEAR, _ACADEMIC_TERM_TOKEN, _NOT_A_FIGURE, _OCLOCK):
        said = token.sub(" ", said)
    said = _fold(said).replace("registered ", "")
    for name in _TERM_NAMES:
        said = name.sub(" ", said)
    said = _NUMBER_WORD.sub(lambda word: _NUMBER_WORDS[word[1]], said)
    count = _number_set(week.get("registered_course_count"), week.get("expected_course_count"))
    if count and not _course_count_figures(said) <= count:
        return True
    if _course_codes_in_text(part.text):
        return False
    days = _days_of(week)
    if part.meets and days and part.days - days:
        return True
    hours = _number_set(week.get("registered_credit_hours"), week.get("expected_credit_hours"))
    if hours and (_EACH.search(said) or not part.names_it):
        # «TW203, 3 credit hours»
        hours |= _number_set(*(row.get("credits") for row in week.get("registrations") or ()))
    return bool(hours) and not _credit_figures(said) <= hours


def _empties(part: _Part, week: dict[str, Any]) -> bool:
    """«Nothing is registered for next term yet», or on a day of a week that has classes on it."""
    text = _fold(_ACADEMIC_TERM_TOKEN.sub(" ", part.text.translate(_ARABIC_INDIC_DIGITS)))
    opens = any(name.match(text) for name in (_NAMES_NEXT, _NAMES_RUNNING, _NAMES_LAST))
    for name in _TERM_NAMES:
        text = name.sub(" ", text)
    days = _days_told(text) or part.days
    return (
        bool(_ANYTHING.search(text) or (_SAYS_REGISTERED.search(text) and _YOU.search(text)))
        and (opens or not _ON_IT.search(text))
        and (not days or bool(days & _days_of(week)))
        and not re.search(r"\d", text)
        and _has_only(
            text,
            *(_LITTLE_WORDS, _DAY_WORDS, _HAS_WORDS, _DENIES, _SAYS_REGISTERED, _ANYTHING, _AS_YET),
        )
    )


_RECOMMENDATION_BUCKET_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "REGISTERED",
        (
            # Both agreements. «مقرر» is masculine singular and takes «موجود»,
            # while the non-human plural «مقررات» takes «موجودة». The adviser
            # writes both, and with only the feminine listed the whole bucket
            # check was silently inert for every singular masculine sentence.
            "موجودة أصلا في الجدول المسجل",
            "موجوده اصلا في الجدول المسجل",
            "موجود أصلا في الجدول المسجل",
            "موجود اصلا في الجدول المسجل",
            "already in the registered timetable",
            "already registered",
        ),
    ),
    (
        "EXPECTED_PLAN",
        (
            "موجودة أصلا في الجدول المتوقع",
            "موجوده اصلا في الجدول المتوقع",
            "موجود أصلا في الجدول المتوقع",
            "موجود اصلا في الجدول المتوقع",
            "already in the expected",
        ),
    ),
    ("RECOMMENDED", _RECOMMENDATION_WORDS),
)


def _recommendation_bucket(text: str) -> str:
    folded = _fold(text)
    for bucket, words in _RECOMMENDATION_BUCKET_WORDS:
        if any(_fold(word) in folded for word in words):
            return bucket
    return ""


def _recommendation_evidence(
    rows: list[dict[str, Any]],
) -> set[tuple[str, str, float | None]]:
    facts: set[tuple[str, str, float | None]] = set()
    for row in rows:
        if row.get("tool") != "recommend_courses":
            continue
        for bucket, field in (
            ("RECOMMENDED", "recommendations"),
            ("REGISTERED", "already_in_current_timetable"),
            ("EXPECTED_PLAN", "already_in_expected_plan"),
        ):
            for item in row.get(field) or []:
                if not isinstance(item, dict):
                    continue
                code = _normalise_course_token(item.get("course_code") or item.get("code"))
                if code:
                    facts.add(
                        (bucket, code, _as_number(item.get("credit_hours") or item.get("credits")))
                    )
    return facts


def _recommendation_relation_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    facts = _recommendation_evidence(rows)
    if not facts:
        return False
    active_bucket = ""
    for line in _lines(answer):
        active_bucket = _recommendation_bucket(line) or active_bucket
        for clause in _clauses(line):
            bucket = _recommendation_bucket(clause) or active_bucket
            codes = _course_codes_in_text(clause)
            credits = _credit_figures(clause)
            for code in codes:
                matching = [
                    fact for fact in facts if fact[1] == code and (not bucket or fact[0] == bucket)
                ]
                if bucket and not matching:
                    return True
                if len(codes) == 1 and credits and matching:
                    known = {credit for _bucket, _code, credit in matching if credit is not None}
                    if known and not credits <= known:
                        return True
    return False


_PROGRESS_BUCKET_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("OPEN", ("مستوف", "مفتوح", "جاهز", "prerequisite-ready", "open")),
    ("LOCKED", ("محجوب", "مقفل", "blocked", "locked")),
)


def _progress_bucket(text: str) -> str:
    folded = _fold(text)
    for bucket, words in _PROGRESS_BUCKET_WORDS:
        if any(_fold(word) in folded for word in words):
            return bucket
    return ""


def _progress_relation_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    facts: set[tuple[str, str]] = set()
    electives: dict[str, set[str]] = {}
    for row in rows:
        if row.get("tool") != "my_progress":
            continue
        for bucket, field in (
            ("OPEN", "prerequisites_satisfied"),
            ("LOCKED", "prerequisite_blocked"),
        ):
            for item in row.get(field) or []:
                if isinstance(item, dict):
                    code = _normalise_course_token(item.get("code") or item.get("course_code"))
                    if code:
                        facts.add((bucket, code))
        # The courses an elective of the plan stands for are in no list of the plan's own rows.
        for elective in row.get("elective_courses") or []:
            if not isinstance(elective, dict):
                continue
            slot = _normalise_course_token(elective.get("elective"))
            for item in elective.get("courses") or []:
                if isinstance(item, dict) and item.get("status") == "not_taken":
                    code = _normalise_course_token(item.get("code"))
                    if code:
                        electives.setdefault(slot, set()).add(code)
                        locked = bool(item.get("missing_prerequisites"))
                        facts.add(("LOCKED" if locked else "OPEN", code))
    if not facts:
        return False
    active_bucket = ""
    for line in _lines(answer):
        active_bucket = _progress_bucket(line) or active_bucket
        for clause in _clauses(line):
            bucket = _progress_bucket(clause) or active_bucket
            if not bucket:
                continue
            codes = set(_course_codes_in_text(clause))
            for code in codes:
                # "For your elective AI1, AI463 is open": AI1 only says what AI463 is for.
                if (bucket, code) not in facts and not codes & electives.get(code, set()):
                    return True
    return False


def _prior_artifact_relation_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    """Bind a displayed course name to the term/option returned for that view.

    The prior artifact is not free-form conversation history.  It is a normalized
    card projected into one bounded view.  If the draft repeats one of that view's
    exact labels next to a course name, the pair must exist in the same typed row.
    """
    for row in rows:
        if row.get("tool") != "present_prior_artifact" or row.get("view") == "source_artifact":
            continue
        containers = [*(row.get("terms") or []), *(row.get("options") or [])]
        facts: list[tuple[str, str, int | None]] = []
        labels: set[str] = set()
        for container in containers:
            if not isinstance(container, dict):
                continue
            label = str(container.get("term_label") or container.get("option") or "").strip()
            if not label:
                continue
            labels.add(label)
            term_index = _as_number(container.get("term_index"))
            for course in container.get("courses") or []:
                if not isinstance(course, dict):
                    continue
                name = str(course.get("course_name") or "").strip()
                if name:
                    facts.append((name, label, int(term_index) if term_index is not None else None))
        for line in _lines(answer):
            folded_line = _fold(line)
            named = [fact for fact in facts if _fold(fact[0]) in folded_line]
            stated_labels = {label for label in labels if _fold(label) in folded_line}
            if (
                named
                and stated_labels
                and any(label not in stated_labels for _name, label, _index in named)
            ):
                return True
            stated_terms = {
                re.sub(r"\s+", "", match.group(1)) for match in _ACADEMIC_TERM_TOKEN.finditer(line)
            }
            if named and stated_terms:
                expected_terms = {
                    re.sub(r"\s+", "", match.group(1))
                    for _name, label, _index in named
                    for match in _ACADEMIC_TERM_TOKEN.finditer(label)
                }
                if not expected_terms or not stated_terms <= expected_terms:
                    return True
            stated_indices = {int(match.group(1)) for match in _DISPLAY_TERM_INDEX.finditer(line)}
            if named and stated_indices:
                expected_indices = {index for _name, _label, index in named if index is not None}
                if not expected_indices or not stated_indices <= expected_indices:
                    return True
    return False


def _metric_values(rows: list[dict[str, Any]], tool: str, field: str) -> set[float]:
    return set().union(
        *(_number_set(row.get(field)) for row in rows if row.get("tool") == tool and row.get("ok")),
        set(),
    )


def _graduation_metric_values(rows: list[dict[str, Any]], field: str) -> set[float]:
    """A graduation metric's value at top level AND on both what-if sides.

    The what-if payload is the SCENARIO report at top level; the baseline it
    was compared against keeps the same field names under what_if.baseline.
    A comparison answer states the metric once per side - «1 قبل التغيير،
    مقابل 2 بعده» - and may state the server-computed difference between
    them; binding such a clause to the top level alone made the
    deterministic safe composer's own truthful comparison fail and the turn
    abstain.  Fields absent from the side summaries contribute nothing, so
    non-scenario metrics keep their exact single-value binding.
    """
    values = _metric_values(rows, "graduation_progress", field)
    for row in rows:
        if row.get("tool") != "graduation_progress" or not row.get("ok"):
            continue
        for sides in _graduation_what_if_side_pairs(row):
            for side in sides:
                values |= _number_set(side.get(field))
            if len(sides) == 2:
                before, after = sides[0].get(field), sides[1].get(field)
                if (
                    isinstance(before, int | float)
                    and isinstance(after, int | float)
                    and not isinstance(before, bool)
                    and not isinstance(after, bool)
                ):
                    values.add(float(abs(after - before)))
    return values


def _graduation_what_if_side_pairs(row: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """(baseline, scenario) summary pairs from the primary what-if AND the
    alternate-baseline what-if the executor attaches beside it - the owner's
    two-answer rule quotes BOTH baselines' figures in one answer."""
    alternate = row.get("what_if_alternate_baseline")
    containers = [
        row.get("what_if"),
        alternate.get("what_if") if isinstance(alternate, dict) else None,
    ]
    pairs: list[list[dict[str, Any]]] = []
    for container in containers:
        if not isinstance(container, dict):
            continue
        sides = [
            side
            for side in (container.get("baseline"), container.get("scenario"))
            if isinstance(side, dict)
        ]
        if sides:
            pairs.append(sides)
    return pairs


def _metric_claim_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    """Bind each number to its named metric instead of accepting a value set."""
    graduation_rows = [row for row in rows if row.get("tool") == "graduation_progress"]
    progress_rows = [row for row in rows if row.get("tool") == "my_progress"]
    for clause in _clauses(answer):
        count_figures = _course_count_figures(clause)
        credit_figures = _credit_figures(clause)
        term_figures = _term_figures(clause)
        percent_figures = _figures(_PERCENT_FIGURE, clause)
        count_figures = _course_count_after_term_disambiguation(clause, count_figures, term_figures)

        if progress_rows and count_figures:
            bucket = _progress_bucket(clause)
            if bucket:
                key = "open" if bucket == "OPEN" else "locked"
                expected = {
                    value
                    for row in progress_rows
                    for value in _number_set(
                        (row.get("counts") or {}).get(key)
                        if isinstance(row.get("counts"), dict)
                        else None
                    )
                }
                if expected and not count_figures <= expected:
                    return True

        if not graduation_rows:
            continue
        pair_matches = list(_COURSE_COUNT_PAIR.finditer(_NOT_A_FIGURE.sub(" ", clause)))
        if pair_matches and _has_words(clause, _GRADUATION_WORDS + _EARNED_WORDS):
            for match in pair_matches:
                passed = _number_set(match.group(1))
                total = _number_set(match.group(2))
                if not passed <= _graduation_metric_values(graduation_rows, "plan_courses_passed"):
                    return True
                if not total <= _graduation_metric_values(graduation_rows, "plan_courses_total"):
                    return True

        if count_figures and not pair_matches:
            field = ""
            if _has_words(clause, _POST_BASELINE_WORDS):
                field = "courses_remaining_after_planning_baseline"
            elif _has_words(clause, _REMAINING_WORDS):
                field = "courses_remaining"
            elif _has_words(clause, _EARNED_WORDS):
                field = "plan_courses_passed"
            elif _has_words(clause, ("إجمالي", "اجمالي", "total", "الخطة")):
                field = "plan_courses_total"
            if field:
                expected = _graduation_metric_values(graduation_rows, field)
                if not expected or not count_figures <= expected:
                    return True

        if credit_figures:
            field = ""
            if _has_words(clause, _REMAINING_WORDS) and _has_words(
                clause, ("الشرط", "شرط", "استيفاء", "gate", "requirement")
            ):
                expected = set().union(
                    *(
                        _numeric_values_for_keys(
                            row.get("credit_hour_gates")
                            or row.get("unresolved_requirements")
                            or [],
                            {"remaining"},
                        )
                        for row in graduation_rows
                    ),
                    set(),
                )
                if expected and not credit_figures <= expected:
                    return True
                continue
            # _POST_BASELINE_WORDS alone, exactly as the count branch above
            # does it.  Adding _REMAINING_WORDS here made the first condition a
            # superset of the second, so credits_remaining_in_plan became
            # unreachable and every true «الساعات المتبقية» sentence was
            # measured against a field graduation_progress never emits - an
            # empty expected set, which fails closed on a correct answer.
            if _has_words(clause, _POST_BASELINE_WORDS):
                field = "credits_remaining_after_planning_baseline"
            elif _has_words(clause, _REMAINING_WORDS):
                field = "credits_remaining_in_plan"
            elif _has_words(clause, ("الحد", "سقف", "cap", "maximum")):
                field = "max_credits_per_term"
            elif _has_words(clause, ("البداية", "المرجع", "baseline")):
                field = "planning_baseline_credits"
            elif _has_words(clause, _EARNED_WORDS):
                field = "credits_earned_registrar"
            if field:
                expected = _graduation_metric_values(graduation_rows, field)
                if not expected or not credit_figures <= expected:
                    return True

        if term_figures:
            complete = any(row.get("simulation_completed") for row in graduation_rows)
            including = _has_words(
                clause,
                (
                    "شامل",
                    "بما فيها",
                    "باحتساب",
                    "الإجمالي",
                    "الاجمالي",
                    "مع فصل البداية",
                    "including",
                    "in total",
                    "total",
                ),
            )
            typed_clause = _NOT_A_FIGURE.sub(" ", clause or "")
            explicit_term_matches = sorted(
                [
                    *_TERM_FIGURE.finditer(typed_clause),
                    *_QUALIFIED_TERM_FIGURE.finditer(typed_clause),
                ],
                key=lambda match: match.start(),
            )
            has_additional_label = _has_words(
                clause,
                ("إضاف", "اضاف", "بعد فصل", "بعد الفصل", "additional", "after"),
            )
            # The clause's OWN metric words outrank the completeness
            # heuristic in BOTH term branches: «الحد الأدنى المقدّر لعدد
            # الفصول الإضافية: 1» names the lower bound explicitly, and
            # binding it to the estimate because the simulation completed
            # measured the safe composer's truthful lower-bound line
            # against the wrong field.  The two-figure branch had the same
            # defect one branch up: «الحد الأدنى: 2 فصل إضافي، أي 3 فصول
            # بما فيها الفصل الحالي» quoted both lower_bound_* values
            # exactly and was refused.
            lower_bound_clause = _has_words(
                clause,
                ("الحد الأدنى", "على الأقل", "lower bound", "at least", "minimum"),
            )
            if len(explicit_term_matches) >= 2 and including and has_additional_label:
                use_lower = lower_bound_clause or not complete
                additional_field = (
                    "lower_bound_additional_terms" if use_lower else "estimated_additional_terms"
                )
                including_field = (
                    "lower_bound_terms_including_planning_baseline"
                    if use_lower
                    else "estimated_terms_including_planning_baseline"
                )
                first = _number_set(explicit_term_matches[0].group(1))
                last = _number_set(explicit_term_matches[-1].group(1))
                if not first <= _graduation_metric_values(graduation_rows, additional_field):
                    return True
                if not last <= _graduation_metric_values(graduation_rows, including_field):
                    return True
                continue
            if lower_bound_clause:
                field = (
                    "lower_bound_terms_including_planning_baseline"
                    if including
                    else "lower_bound_additional_terms"
                )
            elif complete:
                field = (
                    "estimated_terms_including_planning_baseline"
                    if including
                    else "estimated_additional_terms"
                )
            else:
                field = (
                    "lower_bound_terms_including_planning_baseline"
                    if including
                    else "lower_bound_additional_terms"
                )
            expected = _graduation_metric_values(graduation_rows, field)
            if not expected or not term_figures <= expected:
                return True

        if percent_figures:
            expected = _graduation_metric_values(graduation_rows, "percent_complete")
            if not expected or not percent_figures <= expected:
                return True
    return False


def _presentation_fulfils_tool(
    presentation: dict[str, Any] | None,
    row: dict[str, Any],
) -> bool:
    if not isinstance(presentation, dict) or not presentation:
        return False
    tool = str(row.get("tool") or "")
    if tool == "graduation_progress" and presentation.get("kind") == "graduation_scenario":
        graph = presentation.get("graph") if isinstance(presentation.get("graph"), dict) else {}
        term_of = {
            _normalise_course_token(code): int(term)
            for code, term in (graph.get("termOf") or {}).items()
            if _normalise_course_token(code) and _as_number(term) is not None
        }
        planned_terms = {
            (_normalise_course_token(code), int(sequence) + 1)
            for term in row.get("term_plan") or []
            if isinstance(term, dict)
            for sequence in [_as_number(term.get("sequence"))]
            if sequence is not None
            for code in term.get("course_codes") or []
            if code
        }
        if planned_terms and not all(term_of.get(code) == band for code, band in planned_terms):
            return False
        what_if = row.get("what_if") if isinstance(row.get("what_if"), dict) else {}

        def scenario_course_code(value: Any) -> str:
            if isinstance(value, dict):
                value = value.get("code") or value.get("course_code")
            return _normalise_course_token(value)

        for evidence_field, presentation_field in (
            ("removed_current_courses", "removed_current_courses"),
            ("noncompletion_current_courses", "noncompletion_current_courses"),
            ("added_current_courses", "added_current_courses"),
        ):
            expected = {
                scenario_course_code(course)
                for course in what_if.get(evidence_field) or []
                if scenario_course_code(course)
            }
            shown = {
                scenario_course_code(course)
                for course in presentation.get(presentation_field) or []
                if scenario_course_code(course)
            }
            if expected != shown:
                return False
        expected_terms = _number_set(row.get("estimated_terms_including_planning_baseline"))
        shown_terms = _number_set(presentation.get("estimated_terms_including_planning_baseline"))
        return not expected_terms or bool(expected_terms & shown_terms)

    if tool == "build_timetable_proposal" and presentation.get("kind") == "timetable_proposals":
        target = _as_number(row.get("target_credits"))
        if target is not None:
            shown_target = _as_number(presentation.get("target_credits"))
            if shown_target != target:
                return False
            evidence_satisfied = row.get("target_credits_satisfied") is True
            shown_satisfied = presentation.get("target_credits_satisfied") is True
            if shown_satisfied is not evidence_satisfied:
                return False
            evidence_status = str(row.get("target_credit_status") or "").strip().upper()
            shown_status = str(presentation.get("target_credit_status") or "").strip().upper()
            if not evidence_status or shown_status != evidence_status:
                return False
            evidence_alternatives = [
                item for item in row.get("alternatives") or [] if isinstance(item, dict)
            ]
            shown_alternatives = [
                item for item in presentation.get("alternatives") or [] if isinstance(item, dict)
            ]
            if any(
                _as_number(item.get("total_credit_hours")) != target
                for item in [*evidence_alternatives, *shown_alternatives]
            ):
                return False
            baseline_exact = (
                row.get("no_additional_courses") is True
                and _as_number(row.get("baseline_credit_hours")) == target
            )
            if evidence_satisfied and not evidence_alternatives and not baseline_exact:
                return False
            if not evidence_satisfied:
                if evidence_alternatives or shown_alternatives:
                    return False
                if row.get("constraints_satisfied") is not False:
                    return False
                if presentation.get("constraints_satisfied") is not False:
                    return False
                if not row.get("constraint_failures") or not presentation.get(
                    "constraint_failures"
                ):
                    return False
                return True
            if baseline_exact and not evidence_alternatives:
                evidence_baseline = {
                    (
                        _normalise_course_token(course.get("course_code")),
                        str(course.get("section") or "").strip().upper(),
                    )
                    for course in row.get("baseline_sections") or []
                    if isinstance(course, dict) and course.get("course_code")
                }
                shown_baseline = {
                    (
                        _normalise_course_token(course.get("course_code")),
                        str(course.get("section") or "").strip().upper(),
                    )
                    for course in presentation.get("baseline_sections") or []
                    if isinstance(course, dict) and course.get("course_code")
                }
                return bool(evidence_baseline) and evidence_baseline == shown_baseline
        evidence_sections = {
            (
                _normalise_course_token(course.get("course_code")),
                str(course.get("section") or "").strip().upper(),
            )
            for alternative in row.get("alternatives") or []
            if isinstance(alternative, dict)
            for course in alternative.get("courses") or []
            if isinstance(course, dict) and course.get("course_code")
        }
        shown_sections = {
            (
                _normalise_course_token(course.get("course_code")),
                str(course.get("section") or "").strip().upper(),
            )
            for alternative in presentation.get("alternatives") or []
            if isinstance(alternative, dict)
            for course in alternative.get("courses") or []
            if isinstance(course, dict) and course.get("course_code")
        }
        evidence_unplaced = {
            _normalise_course_token(course.get("course_code"))
            for alternative in row.get("alternatives") or []
            if isinstance(alternative, dict)
            for course in alternative.get("unplaced_courses") or []
            if isinstance(course, dict) and course.get("course_code")
        }
        shown_unplaced = {
            _normalise_course_token(course.get("course_code"))
            for alternative in presentation.get("alternatives") or []
            if isinstance(alternative, dict)
            for course in alternative.get("unplaced_courses") or []
            if isinstance(course, dict) and course.get("course_code")
        }
        return bool(evidence_sections or evidence_unplaced) and (
            evidence_sections == shown_sections and evidence_unplaced == shown_unplaced
        )

    if tool == "my_timetable" and presentation.get("kind") == "timetable_proposals":
        shown_sections = {
            (
                _normalise_course_token(course.get("course_code")),
                str(course.get("section") or "").strip().upper(),
            )
            for course in presentation.get("baseline_sections") or []
            if isinstance(course, dict) and course.get("course_code")
        }
        # The card shows the week of one term, and stands for that one.
        return bool(shown_sections) and any(
            {(code, section) for _kind, code, section in _schedule_evidence([part])[0]}
            == shown_sections
            for part in _timetable_parts(row)
        )
    return False


def _week_is_told(answer: str, week: dict[str, Any]) -> bool:
    """Every course of that week is named, or the answer says that there is none."""
    registrations, _meetings = _schedule_evidence([week])
    if not registrations:
        return any(_fold(word) in _fold(answer) for word in _EMPTY_EVIDENCE_WORDS)
    return {code for _kind, code, _section in registrations} <= _course_codes_in_text(answer)


def _tool_contract_complete(
    answer: str,
    row: dict[str, Any],
    *,
    presentation: dict[str, Any] | None,
    question: str,
) -> bool:
    if _presentation_fulfils_tool(presentation, row):
        return True
    tool = str(row.get("tool") or "")
    answer_codes = _course_codes_in_text(answer)

    if tool == "my_timetable":
        # The week of one term told whole is an answer, told as the one of that term.
        parts = _parts_by_term(answer, [row], question)
        return any(
            _week_is_told("".join(part.text for part in parts if part.term in ("", term)), week)
            for term, week in ((_term_of(week), week) for week in _timetable_parts(row))
        )

    if tool == "recommend_courses":
        recommended = {
            code
            for bucket, code, _credits in _recommendation_evidence([row])
            if bucket == "RECOMMENDED"
        }
        if not recommended:
            return any(_fold(word) in _fold(answer) for word in _EMPTY_EVIDENCE_WORDS)
        return recommended <= answer_codes

    if tool == "my_progress" and "requested_priority_limit" in row:
        limit = row.get("requested_priority_limit")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            return False
        full = [item for item in row.get("unlock_impact_ranking") or [] if isinstance(item, dict)]
        requested = [
            item
            for item in row.get("requested_unlock_impact_ranking") or []
            if isinstance(item, dict)
        ]
        expected_codes = [
            _normalise_course_token(item.get("code") or item.get("course_code"))
            for item in full[:limit]
        ]
        requested_codes = [
            _normalise_course_token(item.get("code") or item.get("course_code"))
            for item in requested
        ]
        if (
            any(not code for code in expected_codes)
            or requested_codes != expected_codes
            or row.get("requested_priority_limit_fulfilled") is not (len(expected_codes) == limit)
        ):
            return False
        if _ordered_course_codes_in_text(answer) != expected_codes:
            return False
        folded = _fold(answer)
        return any(
            _fold(marker) in folded
            for marker in (
                "أساس الترتيب",
                "لماذا هذا الترتيب",
                "ranking basis",
                "why this order",
            )
        )

    if tool == "build_timetable_proposal":
        target = _as_number(row.get("target_credits"))
        if target is not None:
            alternatives = [
                item for item in row.get("alternatives") or [] if isinstance(item, dict)
            ]
            if any(_as_number(item.get("total_credit_hours")) != target for item in alternatives):
                return False
            target_satisfied = row.get("target_credits_satisfied") is True
            baseline_exact = (
                row.get("no_additional_courses") is True
                and _as_number(row.get("baseline_credit_hours")) == target
            )
            if target_satisfied is not bool(alternatives or baseline_exact):
                return False
            if target not in _credit_figures(answer):
                return False
            if not target_satisfied:
                if row.get("constraints_satisfied") is not False or alternatives:
                    return False
                folded = _fold(answer)
                generic_markers = (
                    "تعذر",
                    "لم يجد",
                    "لم يتوفر",
                    "لا يوجد جدول",
                    "could not",
                    "did not find",
                    "no exact",
                )
                status_markers = {
                    "TARGET_EXCEEDS_EFFECTIVE_MAX": (
                        "يتجاوز المجموع الدقيق",
                        "exceeds the effective credit ceiling",
                    ),
                    "RETAINED_BASELINE_EXCEEDS_TARGET": (
                        "تتجاوز ساعات الجدول",
                        "already exceeds the exact target",
                    ),
                    "NO_EXACT_ALTERNATIVE": (
                        "لم يجد البحث المحدود",
                        "bounded A1-C3 search did not find",
                    ),
                }.get(str(row.get("target_credit_status") or "").strip().upper(), ())
                return any(
                    _fold(phrase) in folded for phrase in (*generic_markers, *status_markers)
                )
        # One alternative, presented WHOLE - its placed courses and the ones
        # it could not place - is a complete, honest answer.  The first
        # contract demanded the union of every code across EVERY alternative,
        # which no natural answer satisfies, and returned False outright for
        # a zero-alternative build - the everyday «ابني لي جدول جديد» around a
        # full registration - making abstention the only possible outcome of
        # a correct build.  Verified against three live production turns on
        # 2026-08-22, all abstained on this branch.
        alternative_codes = [
            {
                _normalise_course_token(course.get("course_code"))
                for course in [
                    *(alternative.get("courses") or []),
                    *(alternative.get("unplaced_courses") or []),
                ]
                if isinstance(course, dict) and course.get("course_code")
            }
            for alternative in row.get("alternatives") or []
            if isinstance(alternative, dict)
        ]
        if any(codes for codes in alternative_codes):
            return any(codes and codes <= answer_codes for codes in alternative_codes)
        # Nothing could be built.  The truthful answer names what blocked it;
        # with nothing blocking either, it says plainly there is nothing to
        # add - the same escape my_timetable and recommend_courses have.
        blocking = {
            _normalise_course_token(entry.get("course_code"))
            # "unplaced_courses" is the key the executor actually writes at
            # top level; a first spelling read "unplaced", which exists only
            # on the planner's INTERNAL result - so the branch inverted, the
            # dishonest silence passed and the truthful disclosure was
            # refused.  The executor-payload key parity test pins this.
            for key in ("constraint_failures", "unplaced_courses")
            for entry in row.get(key) or []
            if isinstance(entry, dict) and entry.get("course_code")
        }
        blocking.discard("")
        if blocking:
            return blocking <= answer_codes
        return any(_fold(word) in _fold(answer) for word in _EMPTY_EVIDENCE_WORDS)

    if tool == "course_choice_comparison":
        candidates = [item for item in row.get("candidates") or [] if isinstance(item, dict)]
        if not candidates:
            return False
        candidate_codes = [
            _normalise_course_token(candidate.get("course_code")) for candidate in candidates
        ]
        if any(not code for code in candidate_codes):
            return False

        def code_pattern(code: str, *, heading: bool) -> re.Pattern[str]:
            match = re.fullmatch(r"([A-Z]{2,6})(\d{1,4})", code)
            assert match is not None
            prefix, digits = match.groups()
            token = (
                rf"(?<![A-Za-z0-9]){re.escape(prefix)}\s*-?\s*{re.escape(digits)}"
                r"(?![A-Za-z0-9])"
            )
            return re.compile(
                rf"\*\*\s*{token}\s*\*\*" if heading else token,
                re.IGNORECASE,
            )

        # The deterministic renderer owns bold candidate headings.  Use those
        # server-authored boundaries when all are present so a course code in a
        # prerequisite/name inside another block cannot truncate the relation.
        heading_positions = {
            code: [match.start() for match in code_pattern(code, heading=True).finditer(answer)]
            for code in candidate_codes
        }
        use_headings = all(heading_positions[code] for code in candidate_codes)
        occurrences = sorted(
            (
                position,
                code,
            )
            for code in candidate_codes
            for position in (
                heading_positions[code]
                if use_headings
                else [match.start() for match in code_pattern(code, heading=False).finditer(answer)]
            )
        )
        if any(
            not any(found_code == code for _position, found_code in occurrences)
            for code in candidate_codes
        ):
            return False

        for candidate in candidates:
            code = _normalise_course_token(candidate.get("course_code"))
            if str(row.get("objective") or "").strip().lower() != "graduation":
                continue
            graduation = (
                candidate.get("graduation") if isinstance(candidate.get("graduation"), dict) else {}
            )
            graduation_evidence: list[tuple[str, str]] = []
            for index, (position, found_code) in enumerate(occurrences):
                if found_code != code:
                    continue
                end = occurrences[index + 1][0] if index + 1 < len(occurrences) else len(answer)
                block = answer[position:end]
                folded_block = _fold(block)
                positions = [
                    marker_position
                    for marker in ("محاكاة إكمال الخطة", "graduation scenario")
                    for marker_position in [folded_block.find(_fold(marker))]
                    if marker_position >= 0
                ]
                if positions:
                    graduation_evidence.append((folded_block, folded_block[min(positions) :]))
            if not graduation_evidence:
                return False
            completed = graduation.get("simulation_completed") is True
            estimated_terms = _as_number(graduation.get("estimated_additional_terms"))
            if completed and estimated_terms is not None:
                completed_markers = (
                    _fold("محاكاة إكمال الخطة مكتملة"),
                    "completed graduation scenario",
                )
                if not any(
                    any(marker in folded_block for marker in completed_markers)
                    and _fold("غير مكتملة") not in folded_block
                    for folded_block, _fragment in graduation_evidence
                ):
                    return False
                spoken = {
                    number
                    for _folded_block, fragment in graduation_evidence
                    for match in _TAIL_NUMBER.finditer(
                        _NOT_A_FIGURE.sub(" ", fragment).translate(_ARABIC_INDIC_DIGITS)
                    )
                    for number in [_as_number(match.group(1))]
                    if number is not None
                }
                if estimated_terms not in spoken:
                    return False
            elif not any(
                marker in folded_block
                for folded_block, _fragment in graduation_evidence
                for marker in (
                    _fold("غير مكتمل"),
                    _fold("لا يمكن تحديد فرق"),
                    "incomplete",
                    "not determinable",
                )
            ):
                return False
        return True

    if tool == "feasible_course_replacements":
        certified = [
            item for item in row.get("certified_replacements") or [] if isinstance(item, dict)
        ]
        if certified:
            required_codes = {
                _normalise_course_token(course.get("course_code"))
                for item in certified
                for course in (item.get("remove_course") or {}, item.get("add_course") or {})
                if isinstance(course, dict) and course.get("course_code")
            }
            required_codes.discard("")
            return bool(required_codes) and all(
                _names_exact_course_code(answer, code) for code in required_codes
            )

        # A bounded negative is a complete result too.  In the generic search
        # case there may be no student-named course to repeat, so requiring a
        # course-code signature makes the deterministic, truthful answer
        # impossible to ship.  Bind any explicitly requested pair when present,
        # and require the server renderer's fail-closed conclusion language.
        requested_codes = {
            _normalise_course_token(row.get(field))
            for field in ("requested_remove_course", "requested_add_course")
            if row.get(field)
        }
        requested_codes.discard("")
        if requested_codes and not all(
            _names_exact_course_code(answer, code) for code in requested_codes
        ):
            return False
        folded = _fold(answer)
        if str(row.get("baseline_kind") or "").upper() == "EMPTY" and any(
            _fold(marker) in folded
            for marker in ("لا يوجد في بياناتنا بعد تسجيل", "no registration is on file yet")
        ):
            # Nothing is registered yet, so there was nothing to replace.
            return True
        bounded_negative_markers = (
            "لم ينتج الفحص المحدود استبدالا",
            "لم تثبت المحاكاة تحسن",
            "لم يعتمد النظام اي استبدال",
            "لم يعتمد جدول بلا تعارضات",
            "لم يكف لاعتماد جدول مكتمل",
            "لم تكف لاعتماد جدول مكتمل",
            "bounded check did not produce a replacement",
            "did not prove an academic improvement",
            "did not certify a clash-free timetable",
            "insufficient to certify a complete clash-free schedule",
        )
        return any(_fold(marker) in folded for marker in bounded_negative_markers)

    if tool == "recommend_feasible_course_addition":
        candidates = [
            item for item in row.get("ranked_feasible_additions") or [] if isinstance(item, dict)
        ]
        if str(row.get("status") or "") == "RECOMMENDATION_FOUND":
            if not candidates and isinstance(row.get("recommended_addition"), dict):
                candidates = [row["recommended_addition"]]
            codes = {
                _normalise_course_token(item.get("course_code"))
                for item in candidates
                if item.get("course_code")
            }
            codes.discard("")
            return bool(codes) and all(_names_exact_course_code(answer, code) for code in codes)
        return any(
            _fold(marker) in _fold(answer)
            for marker in (
                "لم ينتج الفحص المحدود نتيجة إيجابية موثقة",
                "لم أتمكن من تأكيد خيار مناسب من السجلات التي راجعتها",
                "the bounded check did not produce a verified positive result",
                "I could not confirm a suitable option from the records I reviewed",
            )
        )

    if tool == "rank_current_course_drop_impact":
        ranked = [item for item in row.get("ranked_drop_impacts") or [] if isinstance(item, dict)]
        if str(row.get("status") or "") == "RANKING_AVAILABLE":
            if not ranked and isinstance(row.get("top_ranked_drop_candidate"), dict):
                ranked = [row["top_ranked_drop_candidate"]]
            codes = {
                _normalise_course_token(item.get("course_code"))
                for item in ranked
                if item.get("course_code")
            }
            codes.discard("")
            return bool(codes) and all(_names_exact_course_code(answer, code) for code in codes)
        return any(
            _fold(marker) in _fold(answer)
            for marker in (
                "لم ينتج الفحص المحدود نتيجة إيجابية موثقة",
                "لم أتمكن من تأكيد خيار مناسب من السجلات التي راجعتها",
                "the bounded check did not produce a verified positive result",
                "I could not confirm a suitable option from the records I reviewed",
            )
        )

    if tool == "improve_current_timetable":
        if str(row.get("status") or "") == "IMPROVEMENTS_FOUND":
            codes: set[str] = set()

            def add_replacement_codes(replacement: object) -> None:
                if not isinstance(replacement, dict):
                    return
                for key in ("remove_course", "add_course"):
                    course = replacement.get(key)
                    if isinstance(course, dict) and course.get("course_code"):
                        codes.add(_normalise_course_token(course.get("course_code")))
                timetable = replacement.get("timetable")
                if not isinstance(timetable, dict):
                    return
                for option in timetable.get("certified_options") or []:
                    if not isinstance(option, dict):
                        continue
                    for course in option.get("complete_sections") or []:
                        if isinstance(course, dict) and course.get("course_code"):
                            codes.add(_normalise_course_token(course.get("course_code")))

            def add_schedule_change_codes(schedule: object) -> None:
                if not isinstance(schedule, dict):
                    return
                # The renderer presents the changed sections, not every unchanged
                # baseline course carried in the solver's complete candidate set.
                for change in schedule.get("changed_sections") or []:
                    if isinstance(change, dict) and change.get("course_code"):
                        codes.add(_normalise_course_token(change.get("course_code")))

            for replacement in row.get("graduation_improvements") or []:
                add_replacement_codes(replacement)
            for schedule in row.get("schedule_quality_improvements") or []:
                add_schedule_change_codes(schedule)
            recommended = row.get("recommended_change")
            if isinstance(recommended, dict):
                kind = str(recommended.get("kind") or "").strip().upper()
                if kind == "COURSE_REPLACEMENT":
                    add_replacement_codes(recommended.get("replacement"))
                elif kind == "SECTION_REARRANGEMENT":
                    add_schedule_change_codes(recommended.get("schedule"))
            codes.discard("")
            return bool(codes) and all(_names_exact_course_code(answer, code) for code in codes)
        return any(
            _fold(marker) in _fold(answer)
            for marker in (
                "لم ينتج الفحص المحدود نتيجة إيجابية موثقة",
                "لم أتمكن من تأكيد خيار مناسب من السجلات التي راجعتها",
                "the bounded check did not produce a verified positive result",
                "I could not confirm a suitable option from the records I reviewed",
            )
        )

    if tool == "present_prior_artifact":
        if row.get("view") == "source_artifact":
            return False
        names = [
            str(course.get("course_name") or course.get("course_code") or "").strip()
            for container in [*(row.get("terms") or []), *(row.get("options") or [])]
            if isinstance(container, dict)
            for course in container.get("courses") or []
            if isinstance(course, dict)
            and str(course.get("course_name") or course.get("course_code") or "").strip()
        ]
        folded_answer = _fold(answer)
        return bool(names) and all(_fold(name) in folded_answer for name in names)

    return _tool_signature_present(answer, row)


#: Payload keys that ECHO a request argument or carry a suggestion, never a
#: resolved record.  A code under one of these is not proof the code exists -
#: three executors echo the model's own unvalidated argument inside an ok:True
#: envelope, and "look the invented code up, get not-found, assert it anyway"
#: was the audited CS202/CS212 model behaviour.
_ECHO_KEYS = frozenset(
    {
        "query",
        "unknown_query",
        "candidate_courses_considered",
        "requested_remove_course",
        "requested_add_course",
        # NOT did_you_mean: the resolver emits only letter-repairs of codes
        # that EXIST in the catalogue, so a candidate is a legitimate ground
        # for naming the real course in a correction - «لعلك تقصد MATH243» -
        # while the unknown token itself stays inadmissible.  A resolver that
        # ever emits non-catalogue candidates would re-open the laundering
        # hole.  That cannot skew: the resolver's index and the floor are two
        # views of ONE cached load (candidates are keys of the very mapping
        # the floor is built from), and tests/test_course_catalogue.py pins
        # the subset through the resolver's real output.
    }
)

_UNRESOLVED_STATUSES = frozenset({"NOT_ON_FILE", "NOT_MATCHING_STUDENT_PROFILE"})


def _floor_evidence_codes(rows: list[dict[str, Any]]) -> set[str]:
    """Codes an exact-fact payload RESOLVED, never merely repeated.

    course_prerequisites answers a not-found lookup with the model's own
    argument echoed beside "Course not found in any programme plan", and
    my_clash_free_sections keeps a NOT_ON_FILE row for the code it could not
    find.  Mining those as existence evidence let the model launder any
    invention by looking it up first.  Free-form tools contribute nothing
    here: policy_lookup's applies_to must not prove a course exists.
    """
    codes: set[str] = set()
    for row in rows:
        tool = str(row.get("tool") or "")
        pruned: dict[str, Any] = {}
        for key, value in row.items():
            if key in _ECHO_KEYS:
                continue
            if key == "courses" and tool == "my_clash_free_sections":
                value = [
                    entry
                    for entry in (value or [])
                    if isinstance(entry, dict)
                    and str(entry.get("status") or "") not in _UNRESOLVED_STATUSES
                ]
            pruned[key] = value
        if (
            tool == "course_prerequisites"
            and not pruned.get("per_program")
            and not pruned.get("options")
        ):
            # The whole row is a not-found echo of the model's argument.
            continue
        codes |= _course_codes_in_evidence(pruned)
    return codes


def _policy_texts_by_id(tool_results: list[dict[str, Any]] | None) -> dict[str, str]:
    texts: dict[str, str] = {}
    for row in tool_results or []:
        if not isinstance(row, dict) or row.get("tool") != "policy_lookup" or not row.get("ok"):
            continue
        for value in row.values():
            if not isinstance(value, list):
                continue
            for record in value:
                if not isinstance(record, dict):
                    continue
                policy_id = str(record.get("policy_id") or "").strip()
                if not policy_id:
                    continue
                blob = " ".join(
                    str(record.get(field) or "")
                    for field in ("rule", "statement_ar", "caveat", "exceptions")
                )
                if blob.strip():
                    texts[policy_id] = (texts.get(policy_id, "") + " " + blob).strip()
    return texts


def _policy_figure_mismatch(answer: str, tool_results: list[dict[str, Any]] | None) -> bool:
    """A figure asserted BESIDE a policy citation must come from that policy.

    The citation contract proves the cited id EXISTS; nothing proved the
    number beside it was what that policy says - the audited wrong
    summer-hours answer carried a perfectly real citation.  Scoped to clauses
    that name a policy id whose TEXT is in this turn's evidence: the id is the
    claim of provenance, so the named source is the only admissible authority
    for the figures in its clause.

    Bound PER FIGURE KIND, and a kind is bound only when the cited policy's
    own text carries a figure of that kind.  The first spelling bound every
    kind unconditionally: 51 of the 81 policies in the store contain no digit
    at all, so ANY figure beside them flagged, and a credit-cap citation
    flagged the course count and progress percentage sharing its sentence -
    figures the policy never speaks about.  A policy with credit figures
    still binds every credit figure in its clause, so one true figure cannot
    vouch for a second invented one of the same kind.

    Accepted limits, both owned by the claim layer (PR-2b), not by widening
    this clause window: a figure separated from its citation by a clause
    boundary is not bound, and when one clause cites several policies their
    numbers pool - per-id attribution inside one clause is claim extraction,
    not lexical scope.
    """
    texts = _policy_texts_by_id(tool_results)
    if not texts:
        return False
    for clause in _clauses(answer):
        cited = [policy_id for policy_id in texts if policy_id and policy_id in clause]
        if not cited:
            continue
        policy_blob = " ".join(texts[policy_id] for policy_id in cited).translate(
            _ARABIC_INDIC_DIGITS
        )
        # Membership stays against the policy's RAW numbers: a policy that
        # writes its figure without a unit word still vouches for it once the
        # kind itself is bound by a typed occurrence.
        allowed = {float(match.group(1)) for match in _TAIL_NUMBER.finditer(policy_blob)}
        for policy_kind_figures, claimed in (
            (_credit_figures(policy_blob), _credit_figures(clause)),
            (_course_count_figures(policy_blob), _course_count_figures(clause)),
            (_term_figures(policy_blob), _term_figures(clause)),
            (_figures(_PERCENT_FIGURE, policy_blob), _figures(_PERCENT_FIGURE, clause)),
        ):
            if claimed and policy_kind_figures and not claimed <= allowed:
                return True
    return False


_NONCOMPLETION_REMOVAL_CLAIMS = (
    "حذف",
    "اسقاط",
    "انسحاب",
    "سحب",
    "remov",
    "drop",
    "withdraw",
)
_NONCOMPLETION_FAILURE_CLAIMS = (
    "رسب",
    "رسوب",
    "راسب",
    "failed",
    "failing grade",
    "received an f",
    "earned an f",
    "grade is f",
)
_NONCOMPLETION_ASSUMPTION_MARKERS = (
    "لو ",
    "اذا ",
    "افتراض",
    "سيناريو",
    "عدم اجتياز",
    "غير مجتاز",
    "if ",
    "what if",
    "assume",
    "assuming",
    "scenario",
    "not complet",
    "non-completion",
)


def _noncompletion_semantic_mismatch(answer: str, rows: list[dict[str, Any]]) -> bool:
    """Reject prose that changes a typed non-completion into removal or a real grade.

    The relation is closed over exact course identifiers from the typed what-if row.
    A hypothetical fail clause remains valid, but evidence saying "not assumed passed"
    cannot support either "removed" or "actually failed" for that same course.
    """

    noncompletion_codes: set[str] = set()
    for row in rows:
        if str(row.get("tool") or "") != "graduation_progress":
            continue
        what_if = row.get("what_if") if isinstance(row.get("what_if"), dict) else {}
        for course in what_if.get("noncompletion_current_courses") or []:
            value = (
                course.get("code") or course.get("course_code")
                if isinstance(course, dict)
                else course
            )
            code = _normalise_course_token(value)
            if code:
                noncompletion_codes.add(code)
    if not noncompletion_codes:
        return False

    for clause in _clauses(answer):
        if not (_course_codes_in_text(clause) & noncompletion_codes):
            continue
        if any(_affirmative(clause, marker) for marker in _NONCOMPLETION_REMOVAL_CLAIMS):
            return True
        if not any(_affirmative(clause, marker) for marker in _NONCOMPLETION_FAILURE_CLAIMS):
            continue
        folded = _fold(clause)
        if any(_fold(marker) in folded for marker in _NONCOMPLETION_ASSUMPTION_MARKERS):
            continue
        return True
    return False


def _evidence_postcondition_violations(
    answer: str,
    *,
    question: str,
    tool_results: list[dict[str, Any]] | None,
    required_tools: Iterable[str] | None,
    presentation: dict[str, Any] | None,
    known_course_codes: frozenset[str] | None = None,
) -> list[str]:
    rows = _successful_exact_fact_rows(tool_results)
    required = {str(tool) for tool in (required_tools or ()) if str(tool) in EXACT_FACT_TOOLS}
    present = {str(row.get("tool") or "") for row in rows}
    violations: list[str] = []

    if required - present:
        violations.append(REQUIRED_EVIDENCE_MISSING)

    successful_rows = [
        row for row in (tool_results or []) if isinstance(row, dict) and row.get("ok")
    ]

    # The two checks below deliberately run OUTSIDE the exact-fact rows gate.
    # The audited no-tool fabrications - an invented numbering guide, MATE243,
    # CS202/CS212 - shipped on turns where no exact-fact tool ran, so every
    # gated check was silent and the turn recorded not_applicable.
    if known_course_codes:
        # Existence floor: a course code must exist SOMEWHERE - the catalogue,
        # a code an exact-fact payload RESOLVED this turn, or the student's own
        # question (repeating a code to say it does not exist is how a correct
        # answer refutes it).  Support for a CLAIM about the code remains the
        # relational checks' job.  An empty catalogue disables the floor by
        # design: a freshly-provisioned environment with zero imported courses
        # would otherwise refuse every code, and the DB-verified fact is that
        # the three-table union covers every live code (0 outside it).
        #
        # Room codes are subtracted: 29 real rooms (LIB826, GF3, ...) are
        # course-code shaped and in no catalogue, and «القاعة LIB826 مغلقة»
        # is an ordinary true sentence.
        floor_evidence = _floor_evidence_codes(rows)
        question_codes = _course_codes_in_text(question)
        room_codes = {
            _normalise_course_token(match.group(1)) for match in _ROOM_NEAR.finditer(answer or "")
        }
        flagged = False
        for clause in _clauses(answer):
            for code in _course_codes_in_text(clause):
                if code in known_course_codes or code in floor_evidence or code in room_codes:
                    continue
                if code in question_codes:
                    # The student's own token may be repeated to refute or
                    # question it - but an AFFIRMATIVE claim about it is not
                    # laundered by the student having typed it first.  The
                    # audited MATE243 answer was exactly that: the student
                    # asked about the code and the adviser recommended it.
                    folded = _fold(clause)
                    affirmative = any(_fold(word) in folded for word in _ACADEMIC_STATE_WORDS)
                    negated = any(_fold(word) in folded for word in _CLAIM_NEGATORS)
                    if not affirmative or negated:
                        continue
                violations.append(UNSUPPORTED_ACADEMIC_FACT)
                flagged = True
                break
            if flagged:
                break

    if not any(str(row.get("tool") or "") in _SCHEDULE_TOOLS for row in successful_rows):
        # A meeting-time OR section claim with no schedule-bearing evidence in
        # the whole turn.  This is the structural defence for the fabricated-
        # timetable class built from REAL codes in FALSE relations: with no
        # tool row the relational checks have nothing to compare and stay
        # silent by design, so the obligation attaches to the CLAIM.
        #
        # The scope is the PARAGRAPH, not the clause: a model's own markdown
        # («**الأحد** / AI1 08:00» on separate lines) splits the code and the
        # time into different clauses, and clause scope made the list format a
        # bypass while the same content as one sentence was caught.  Sections
        # carry the same obligation - an invented «W2» needs no time beside it.
        # An explicitly negated paragraph is exempt: refusing while repeating
        # the asked time is honest.  Section tokens the student typed are
        # exempt like question codes on the floor.  Administrative times -
        # office hours, registration windows, deadlines («حتى الساعة 23:59») -
        # are not meeting claims: those spans are removed before the clock
        # search, because a deadline beside a course code is ordinary true
        # policy prose.
        question_sections = {
            _normalise_section_label(match.group(1))
            for match in _COHORT_SECTION_TOKEN.finditer(question or "")
        }
        for paragraph in re.split(r"\n\s*\n", answer or ""):
            if not _course_codes_in_text(paragraph):
                continue
            claimed_sections = (
                {
                    _normalise_section_label(match.group(1))
                    for match in _COHORT_SECTION_TOKEN.finditer(paragraph)
                }
                - {
                    _normalise_section_label(match.group(1))
                    for match in _ROOM_NEAR.finditer(paragraph)
                }
                - question_sections
            )
            without_admin_times = _ADMIN_TIME_SPAN.sub(" ", paragraph)
            if not (_CLOCK_TOKEN.search(without_admin_times) or claimed_sections):
                continue
            if _NEGATED_SCHEDULE_CLAUSE.search(_fold(paragraph)):
                continue
            violations.append(UNSUPPORTED_ACADEMIC_FACT)
            break

    if _policy_figure_mismatch(answer, tool_results):
        violations.append(POLICY_FIGURE_MISMATCH)

    if rows:
        if _noncompletion_semantic_mismatch(answer, rows):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        if _unsupported_answer_codes(answer, question, rows):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        if _unsupported_timetable_values(answer, rows):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        if _schedule_relation_mismatch(answer, rows):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        if _recommendation_relation_mismatch(answer, rows):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        if _progress_relation_mismatch(answer, rows):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        if _prior_artifact_relation_mismatch(answer, rows):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        timetable_sections = {
            _normalise_section_label(label) for label in _section_labels_in_timetable(rows)
        }

        def sections_in(text: str) -> set[str]:
            # Both spellings: labels introduced by a section word AND bare
            # cohort tokens.  F01-F04 shipped as bare table cells, which the
            # section-word pattern never saw.  Room tokens are subtracted so
            # "القاعة M7" stays a room.
            named = {
                _normalise_section_label(match.group(1))
                for match in _SECTION_NEAR.finditer(text or "")
            }
            named |= {
                _normalise_section_label(match.group(1))
                for match in _COHORT_SECTION_TOKEN.finditer(text or "")
            } - {
                _normalise_section_label(match.group(1))
                for match in _ROOM_NEAR.finditer(text or "")
            }
            return named

        if sections_in(answer) - timetable_sections - sections_in(question):
            violations.append(UNSUPPORTED_ACADEMIC_FACT)

        if _terms_mixed_up(answer, rows, question):
            violations.append(TERMS_MIXED_UP)

        if _exact_figure_mismatch(answer, rows):
            violations.append(EXACT_ACADEMIC_FIGURE_MISMATCH)

        if _post_baseline_phase_mismatch(answer, rows):
            violations.append(EXACT_ACADEMIC_FIGURE_MISMATCH)

        if _metric_claim_mismatch(answer, rows):
            violations.append(EXACT_ACADEMIC_FIGURE_MISMATCH)

        # A selected exact-fact tool must contribute something to the final answer;
        # otherwise "the tool ran" launders an evidence-free response.  When a
        # high-confidence request names one owning tool, require that tool's own
        # signature rather than accepting an unrelated capability's number.
        required_rows: list[dict[str, Any]] = []
        for tool in required:
            matching = [row for row in rows if row.get("tool") == tool]
            if matching:
                required_rows.append(matching[-1])
        if required_rows and not all(
            _tool_contract_complete(answer, row, presentation=presentation, question=question)
            for row in required_rows
        ):
            violations.append(REQUESTED_EVIDENCE_OMITTED)

    return list(dict.fromkeys(violations))


def check_answer(
    answer: str,
    *,
    tool_results: list[dict[str, Any]] | None = None,
    action: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    question: str | None = None,
    required_tools: Iterable[str] | None = None,
    presentation: dict[str, Any] | None = None,
    known_course_codes: frozenset[str] | None = None,
    evidence_scopes: Iterable[EvidenceValidationScope] | None = None,
) -> list[str]:
    """Every consistency violation in this answer, as codes. Empty means shippable.

    `tool_results` is the evidence the answer was built from. With no timetable in it
    most checks have nothing to compare against and stay silent — which is correct:
    an answer that made no timetable claim cannot contradict one.
    """
    text = str(answer or "")
    if not text.strip():
        return []
    found: list[str] = []

    timetable = _facts_for(tool_results, "build_my_timetable")
    retained = _codes(timetable.get("retained_sections"))
    new = _codes(timetable.get("new_sections"))
    requested = _codes(timetable.get("student_requested_courses"))
    recommended = _codes(timetable.get("system_recommended_courses"))
    unplaced = _codes(timetable.get("unplaced_courses"))
    known_codes = retained | new | requested | recommended | unplaced

    # 1. A course cannot be kept and added at once unless the payload said how — a
    #    replacement names both ends, and that is the only shape that may.
    if timetable:
        replaced = _codes(timetable.get("section_replacements"))
        both = (retained & new) - replaced
        if both:
            found.append(RETAINED_ADD_CONTRADICTION)

    # 2. Sections the payload never held. The comparison is on LABELS introduced by a
    #    section word, so an ordinary two-character run cannot be mistaken for one.
    if timetable:
        payload_sections = {
            str(r.get("section") or "").upper()
            for key in ("retained_sections", "new_sections", "fixed_sections")
            for r in (timetable.get(key) or [])
            if isinstance(r, dict) and r.get("section")
        }
        named = {m.group(1).upper() for m in _SECTION_NEAR.finditer(text)}
        if named and payload_sections and not named <= payload_sections:
            found.append(INVENTED_OPTION_CONTENTS)

    # 3/4. Provenance, bound to the assertion that makes it — not to the answer.
    #      Anchored on BOTH a provenance phrase and a course code, so neither alone
    #      can trigger it.
    answer_codes = {c.upper() for c in _COURSE_CODE.findall(text)}
    if timetable and answer_codes:
        if (_attributed(text, _REQUEST_PROVENANCE) & known_codes) - requested:
            found.append(UNSUPPORTED_STUDENT_REQUEST)
        if (_attributed(text, _RECOMMEND_PROVENANCE) & known_codes) - recommended:
            found.append(UNSUPPORTED_RECOMMENDATION)

    # 5. Prerequisite readiness is not permission, and the payloads say so themselves.
    progress = _facts_for(tool_results, "my_progress") or _facts_for(
        tool_results, "why_course_locked"
    )
    if progress:
        if _any_affirmative_phrase(text, _ELIGIBLE_PHRASES):
            found.append(PREREQ_TO_REGISTRATION_LEAP)

    # 6. NOT_ON_FILE means this system holds no section, never that none exists.
    if any(
        str(r.get("reason_code") or "") == "NOT_ON_FILE"
        for r in (timetable.get("unplaced_courses") or [])
        if isinstance(r, dict)
    ):
        if _any_affirmative_phrase(text, _NOT_OFFERED_PHRASES):
            found.append(NOT_ON_FILE_TO_NOT_OFFERED)

    # 7. There are no seat counts anywhere in the data. See the module docstring for
    #    why this is the weakest of the legacy checks.
    if _any_affirmative_phrase(text, _SEAT_PHRASES):
        found.append(SEAT_CLAIM)

    # 8. CAP AND LOAD claims only, each against the source that owns it.
    #
    #    Two live refusals of TT08 taught this. The first version compared every
    #    number beside a credit word against `credit_summary`; source-awareness fixed
    #    the authorities but not the SCOPE, so «AI352 مقرر بثلاث ساعات» — an ordinary
    #    true sentence about a course — was still a "cap contradiction", because 3 is
    #    not 15, 18 or 19.
    #
    #    A course's own credit hours are not a claim about a limit or a load, and this
    #    check has no business reading them. It now looks only for sentences that
    #    ASSERT a cap or a total, and compares each to the one source entitled to say
    #    it. Adding every course's credits to the allowed set would have passed TT08
    #    and made the check meaningless — «الحد الأعلى 3 ساعات» would sail through.
    for claim, figures in _cap_claims(text):
        expected = _credit_sources(timetable, context, tool_results).get(claim)
        # ANY of the clause's figures may satisfy the claim. A range is two true
        # numbers about one limit, and requiring the first to match would refuse the
        # more informative answer.
        if expected and not (set(figures) & expected):
            found.append(CREDIT_CAP_CONTRADICTION)
            break

    # Legacy checks 9/10. The adviser mutates nothing. A hand-off is an OFFER, so an answer that
    #       carries one may not also report the thing as done.
    if _any_affirmative_phrase(text, _PLANNER_MUTATION_PHRASES):
        found.append(CLAIMED_PLANNER_MUTATION)
    if _any_affirmative_phrase(text, _REGISTERED_PHRASES):
        found.append(CLAIMED_REGISTRATION_MUTATION)

    # A caller opts into the evidence-to-answer postcondition by supplying the
    # current question.  Both adviser paths now do - the legacy agent passes
    # question= and the catalogue too, so a preview or rollback environment
    # running the legacy path keeps the same floor.
    if question is not None:
        scopes = tuple(evidence_scopes or ())
        if scopes:
            for scope in scopes:
                found.extend(
                    _evidence_postcondition_violations(
                        scope.answer,
                        question=question,
                        tool_results=list(scope.tool_results),
                        required_tools=scope.required_tools,
                        presentation=scope.presentation,
                        known_course_codes=known_course_codes,
                    )
                )
        else:
            found.extend(
                _evidence_postcondition_violations(
                    text,
                    question=question,
                    tool_results=tool_results,
                    required_tools=required_tools,
                    presentation=presentation,
                    known_course_codes=known_course_codes,
                )
            )

    return list(dict.fromkeys(found))


__all__ = [
    "ALL_CHECKS",
    "EXACT_FACT_TOOLS",
    "EvidenceValidationScope",
    "check_answer",
    *ALL_CHECKS,
]
