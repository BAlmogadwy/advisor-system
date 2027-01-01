# Current adviser and elective safeguards

These rules apply to the current implementation. Retired branches and historical
stashes are not installation steps or dependencies.

## Elective publication

Men and women have lists of their own (ADR-035). `POST /ops/electives/mapping/set/`
replaces the list of one programme, one term and one side (`section`, M or F), and
leaves the other side's as it is. Who may edit electives for that programme and that
side can publish; with the roles switched off, only a super-admin. A request must
explicitly supply a `mappings` array: omitting it is an error; an explicit empty array
clears the named list.

The request also says which list was edited (`seen`, the version that
`GET /ops/electives/mapping/` gave). When somebody else has changed that list
meanwhile, nothing is saved and the answer is HTTP 409 (`LIST_CHANGED`). A page that
was opened before this release names neither: HTTP 400 (`PAGE_TOO_OLD`), reload it.

Every row is validated before deletion. The slot must be a declared programme
elective, and each option must have an unambiguous canonical identity, compatible
programme ownership, and verified positive credits matching the slot. Invalid or
duplicate rows reject the complete request with HTTP 400 and structured errors.
No partially accepted replacement is reported as success.

Migration `0069_elective_mapping_scope` creates a stable row for locking the lists
of a programme and term, both sides' together, also where there is no list yet. It
changes no academic records. Concurrent replacements are serialized, and the second
one for the same side is refused because its list is no longer the one on file.
PostgreSQL catalogue/requirement locks protect validation from concurrent edits or
alias insertion. Cache invalidation and success auditing happen after commit.

The concurrency tests require PostgreSQL. SQLite passing does not prove locking:

```sh
REQUIRE_POSTGRES_TESTS=1 pytest tests/test_elective_mapping_concurrency.py
```

Run this against a disposable test database. The dedicated CI PostgreSQL job
includes these cases and rejects a run that silently skips them.

## New selections and historical evidence

Readiness, displayed options, adviser elective resolution and planner allowed
courses share the `elective_validation` service. New selections use the requested
planning year/term and the student's own side, and reject missing owners, wrong
owners, incompatible or unverified credits, and ambiguous normalized catalogue
identities. Invalid slots withhold their actionable options. Nobody can plan a course
that only the other side has.

Course lists, Section Planning, timetable drafts, the scheduler's intake and the
credit-shortfall report follow one rule on top of it (`core/services/elective_slots.py`).
The courses a student can take come first. A published slot without a course for the
student leaves its hours to the next course. A slot with no valid publication stands
under its own name in Section Planning, in a timetable draft and in the shortfall report,
in the hours the courses leave. So a student has the same courses in Section Planning and in
a draft, and both size them with the same function (`section_planning.size_courses`).

Supported versioned-programme fallback remains available, including AI2 to AI,
with exact-programme precedence. Historical academic evidence and earned-credit
recognition use their existing reader. Passed/studying placeholder handling is
preserved. A planner draft is not university registration; a saved draft must be
revalidated when edited or generated after publication changes.

Before deploying stricter validation, inventory existing mappings read-only. Fix
catalogue ownership only from approved source data. Do not infer ownership from
an arbitrary mapping or delete academic history to make validation pass.

## Policy evidence and availability

V2 must enforce governing policy evidence and an allowed governing citation on
its final answer, including when retrieval succeeds. A nonempty retrieval result,
a background citation, or `policy_required=true` by itself is insufficient.
Supported legacy routes preserve the policy obligation when the topic store is
unavailable. Citation-validation failure must not silently accept a candidate.

Credit-policy evidence failures produce an explicit unavailable/refused outcome;
unsupported regulatory credit figures must not leak through prose or evidence
payloads. Independently verified academic facts can still be presented alongside
the policy limitation.

V2.1 continues to obtain its policy obligation from the typed semantic plan.
Application defaults enable V2 and disable V2.1 when variables are absent;
production enables both (checked 2026-12-26). Verify actual deployment flags when
testing the release and the V2 rollback path.

The semantic planning contract in `evals/advisor/v21_semantic_plan_cases.yaml`
includes implicit registration permissions, calendar questions, mixed requests,
and negative cases involving prerequisite unlocking or ordinary UI actions.
Deterministic contract/replay tests validate the evaluation machinery and typed
constraints. They do not measure live planner accuracy. A live provider run must
record its model, bounded requests, transport errors and results separately;
authentication failure is an unavailable measurement, never a passing score.

## Fair use of the adviser

A student gets one answer at a time: a second question is refused while the first is being
written. In 24 hours one student has 40 questions and all students together 3,000
(`ADVISOR_DAILY_QUESTIONS`, `ADVISOR_DAILY_QUESTIONS_ALL`). A question that gets no answer is
given back. A timetable from the chat keeps the whole week within the credit limit of the term,
and no closed section is offered in it.

## Teachers of finished timetables

Who may teach a course is one list for every term. With one teacher per section a
timetable that is published, or whose term is running or over while a later one is
planned, keeps the teachers it has: naming others for the next term does not reach it
(ADR-034). Each writer of that list, of a teacher's hours and free times, and of the
study plans settles these timetables first, and a test finds a writer that does not. A
teacher's free times stay one list too: a change is checked against finished timetables
as well, and shows there as a warning, never as another teacher.

A list of teachers is saved with the version it was read in. When somebody else has saved
it meanwhile, nothing is saved and the answer is HTTP 409 (`STALE`) with the list as it is
now (ADR-039).

## Instructor compaction

Instructor compaction remains disabled by default. Every protected feasibility
metric must independently stay the same or improve; fewer high-risk unresolved
students cannot compensate for more clashes or other unresolved demand. Existing
reserve and student-gap protections still apply, and both lecture/lab candidates
use the approved physical-slot filter.

Synthetic replay tests cover real student demand and persistence without changing
instructor assignments. Enabling the feature still requires a separate review and
representative scenario evidence.
