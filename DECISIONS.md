# DECISIONS.md

## ADR-001: Delivery workflow
- **Decision:** Use Max-Safety Production Mode (Codex + Gemini + final review pass)
- **Status:** Accepted
- **Date:** 2026-02-12
- **Rationale:** Higher reliability and lower production risk through adversarial review and independent release gate.
- **Addendum (2026-10-15):** the gate is one independent reviewer who reads the change and did
  not write it. Later commits go back to the same reviewer.

## ADR-002: Backend framework
- **Decision:** Django
- **Status:** Accepted
- **Date:** 2026-02-12
- **Rationale:** User-selected framework for this project.

## ADR-003: Promote the V2.1 student adviser in production
- **Decision:** Enable `STUDENT_ADVISOR_V21_ENABLED` in the Render Blueprint while
  retaining the V2 dispatcher as the single-flag rollback target.
- **Status:** Accepted
- **Date:** 2026-09-02
- **Rationale:** The versioned semantic-plan, privacy, rendering, browser, and
  regression gates now cover the human-adviser voice and deterministic grounded
  answers. Keeping V2 enabled preserves an immediate fail-closed rollback path.

## ADR-004: Acquire SQLite write transactions eagerly
- **Decision:** Configure writable SQLite connections with Django's `IMMEDIATE`
  transaction mode and a 30-second busy timeout; leave PostgreSQL and read-only
  frozen fixture connections unchanged.
- **Status:** Accepted
- **Date:** 2026-09-02
- **Rationale:** Local adviser and scraper operations can otherwise form a stale
  read snapshot that cannot be promoted to a writer. Acquiring the SQLite writer
  slot at atomic-block entry makes the configured timeout effective and prevents
  intermittent lock failures without changing production PostgreSQL semantics.

## ADR-005: Synchronize registrar timetable data with a guarded natural-key delta
- **Decision:** Publish local timetable changes through the versioned
  `academic_timetable_delta.v1` export/import workflow. The importer is fixed to
  academic year `1448`, term `1`, and source `scraper_timetable`; it replaces the
  complete registrar-section set only for explicitly named, roster-matched
  students and never deletes global sections.
- **Status:** Accepted
- **Date:** 2026-09-02
- **Rationale:** A production database contains accounts, sessions, conversations,
  planner state, OTPs, and production-only students that do not exist in a local
  SQLite snapshot. Replacing or loading that snapshot would destroy live state.
  A SHA-pinned, count-pinned, natural-key delta can update the intended registrar
  slice atomically while preserving production-only and non-registrar data.
- **Consequences:** The importer fails closed when the production logical state,
  touched-student roster fields, migrations, or expected operation counts differ
  from the frozen baseline. New roster records, roster-field changes, orphan
  sections, empty meeting extracts, and non-registrar relationship changes are
  excluded and require a separate reviewed workflow.
- **Addendum (2026-12-27, one named term):** the workflow is no longer fixed to
  1448/1. A file (now `academic_timetable_delta.v2`) is of the one term that it
  names itself, and everything read, locked, digested, counted or written is of that
  term. Two terms stand online side by side for weeks, so a change of the other one
  neither blocks the file nor is touched. A term that is over takes no file. The
  base is no second SQLite copy any more: production writes it itself, read-only
  (`export_timetable_baseline`), because only production knows what it has. The local
  copy cannot tell a student who dropped everything from one whose page was not
  read, so a file that leaves students without any registration of the term is
  written only when the operator names their number. A section takes the programmes
  of the local copy where production has none of its own for it, and one that the
  file creates brings them. Files of the older version are refused.
- **Addendum (2027-01-02, the later reading stays):** the live site can read students itself
  (ADR-041). So a file leaves out whoever was read there later than in the local copy, and the
  sections of these students stay as they are online. The file is now `academic_timetable_delta.v3`.

## ADR-006: A prerequisite naming a course outside its programme's plan is a defect
- **Decision:** Treat any `Prerequisite` row whose `course_code` or
  `prerequisite_course_code` is absent from that programme's plan — its
  `ProgrammeRequirement` rows plus its `ElectiveCourse` catalogue, excluding
  `N(HOURS)` pseudo-prerequisites — as a data defect.
  `core.services.curriculum_integrity` is the authority; it is surfaced by
  `run_integrity_checks` on the DB-admin screen and by the read-only
  `curriculum_integrity_report` command.
- **Status:** Accepted
- **Date:** 2026-09-06
- **Rationale:** Nothing in the schema ties a prerequisite's codes to the plan it
  governs, so such a row can never be satisfied and blocks its course for every
  student in the programme — silently, because an unsatisfiable prerequisite
  raises nothing and the graduation forecast merely returns no estimate.
  `DS2/MATH471 -> MATH204` cost all 191 DS2 students their forecast and was found
  only by tracing back from the missing number. It was the sole such row in 403.
- **Consequences:** `course_priority.build_program_dependency_graph` deliberately
  retains both endpoints of such a row so importance scoring never drops an edge.
  That tolerance is a scoring decision and is **not** an endorsement; its
  docstring now says so and points here. The check is an audit, not a write-path
  guard: the Oracle plan importer inserts a course's prerequisites immediately
  after its own requirement row, so forward references within one import are
  legitimate and momentary. It is also not wired into CI, where every job runs
  against an empty database and the check would prove nothing; `tests/
  test_curriculum_integrity.py` builds a plan first so it cannot pass vacuously.

## ADR-007: Exam timetable actions run as one-at-a-time background jobs in the web process
- **Decision:** Build, Optimize, Fix and Save of the exam timetable run as an
  `ExamTimetableJob` on a dedicated thread inside the web process, behind
  `EXAM_JOBS_ENABLED`. The page submits (202), polls the job's named stages, and
  fetches the action's own status and body when it ends. One job may be active
  at a time across all users, enforced by a partial unique constraint; a second
  submit is refused (409) with the holder and stage, never queued. The job saves
  its run and marks itself SUCCEEDED in one transaction. A job whose heartbeat
  stops is failed, never retried. CP-SAT work in the process — exam jobs, the
  planner's jobs and, with jobs on, the exam Check — takes turns on one solver
  slot (`core.services.job_runtime`).
- **Status:** Accepted
- **Date:** 2026-09-23
- **Rationale:** The registrar asked to see progress. The actions held a request
  thread for up to two minutes on a 0.5-CPU, 512 MB instance and reported nothing
  until they ended. A worker service would redeploy on the same push, cost a
  second instance, and share the Telegram worker's memory if co-located; a
  progress side-channel would still pin a request thread and lose the build on
  reload. Three reviews (architecture, backend, frontend) chose the in-process
  job and found the traps it must avoid: a thread pool's exit hook starts queued
  work during shutdown, so there is no queue; a progress write from inside the
  evaluation's transaction was invisible until commit, so progress is written
  from its own thread and connection and the read-only evaluation no longer
  opens a transaction; an OOM-killed job leaves its row RUNNING, so staleness is
  judged by heartbeat.
- **Consequences:** `execute_exam_action` is the single implementation both paths
  call, so the synchronous view is a rollback the page cannot tell apart. A job
  survives a deploy only if it finishes within gunicorn's graceful window after
  SIGTERM (~150 s); otherwise the sweep reports it honestly. A second registrar
  waits for the first to finish. Multistart stays synchronous: it persists
  several candidate runs outside one transaction.
- **Rollout (2026-09-23):** jobs are on by default; `EXAM_JOBS_ENABLED=false` in
  the service's environment is the rollback, and the page handles both answers.
  Only a request carrying `X-Exam-Jobs: 1` - the page that can follow a job -
  is answered with one. A tab still running the previous release's script, or
  any other client, has the action run inside its request as before, but it
  now takes turns: 409 `job_in_progress` while a job holds the lane, 503
  `solver_busy` with `Retry-After` while a Check, a job or a planner run holds
  the solver. The previous release's script shows those as the server's English
  error text. The solver
  slot records what holds it, so a turned-away Check or a queued job can say it
  is waiting on a timetable-planner run (twelve to fifteen minutes) rather than
  another exam action. With jobs on, a planner run therefore also holds up the
  exam Check and Save for its whole length: the memory trade this decision
  exists for.

## ADR-008: Publish scraped student records with a guarded student delta
- **Decision:** Publish locally scraped student records (the `students` row and
  the complete transcript) through `academic_student_delta.v2`: a production
  fingerprint baseline, a delta exported from a frozen local copy, and a
  dry-run-first import pinned to the artifact SHA, the base-state digest and every
  count. Advisors are matched by full name.
- **Status:** Accepted
- **Date:** 2026-11-29
- **Rationale:** Scrapes are local (the portal sign-in needs a person, and the
  portal refuses connections from the production server), while production now
  holds online-only work (exam timetables, scenarios, feedback) that
  `import_release_seed` would erase. ADR-005 left roster records and roster-field
  changes to a separate reviewed workflow; this is that workflow. Advisor ids are
  per-database counters (`seed_advisors`), so an id is no cross-database identity;
  the full name is.
- **Consequences:** Production-only students, accounts, user scopes, timetables
  and existing course or advisor rows are never changed, and no student is
  deleted. One touched student changed in production after the baseline blocks
  the whole import. A new advisor gets no account; the dry-run counts the students
  whose advisor no active account holds, and `seed_advisors`, run in production
  after the import, gives each of those advisors one sign-in (ADR-009).
- **Addendum (2027-01-02, the later reading stays):** as in ADR-005. The file is now
  `academic_student_delta.v3`.
- **Addendum (2026-12-25, whose name it is):** an exact full name was not enough.
  One more space in it made a second advisor without a sign-in and moved the
  students there. The file (now v2) also carries the other spellings the local list
  of people has and the sides of the advisor's students, and production's own list
  says who is meant. A name that does not fit is a question for the operator; while
  one is open nothing is written. A file of the older version is refused.
- **Addendum (2026-12-27, two terms side by side):** the student records go before
  the timetable file of a term (ADR-005), which leaves out every student whose
  programme, side or status differs. They can also go on their own while the next
  term is being read: such a read takes the results and leaves what is still being
  studied as it is. Both workflows take their base from production and read a frozen
  local copy.

## ADR-009: Every scrape takes the portal's advisor; seeded advisor accounts set their own password
- **Decision:** `scrape_students` stores the advisor the portal shows on every run.
  A name exactly one advisor row carries is stored as that row's id. An unknown
  name is stored as the name until `seed_advisors` creates its advisor. A blank or
  a placeholder (`null`) means no advisor, and a page without the advisor row
  leaves the stored value alone. `seed_advisors` gives each advisor one account
  (an advisor that already has one keeps it), named after the first, second and
  last transliterated name parts. Every new account must replace the shared first
  password at first sign-in (`UserScope.password_change_required`).
- **Status:** Accepted
- **Date:** 2026-12-03
- **Rationale:** The scraper wrote the advisor only into a blank field, so a
  reassignment at the university never arrived and refreshing advisors took a
  wipe (2026-12-03). The portal prints `null` for a student without an advisor,
  which became an advisor called "null". Re-seeding after a new intake added a
  second account for an advisor who already had one: production reached 590
  advisor accounts for 170 advisors. First-and-second-name usernames collided for
  4 of the 129 advisors in the 2026-12-03 scrape; first, second and last name
  parts give none. The owner chose one shared first password with a forced change
  over per-advisor passwords.
- **Consequences:** Until an account sets a different password, its page requests
  are held on the profile page and every other request answers 403
  `password_change_required`; the flag travels in the session, set at sign-in. A
  name two advisor rows share is never guessed: the scraper keeps the stored
  advisor and `seed_advisors` skips the name until the rows are merged. A
  study plan that belongs to another programme is refused without retries, and
  `data/failed_scrapes.csv` uses the `--csv` input format so one command retries
  every unscraped student.
- **Addendum (2026-12-03, production sign-ins):** a student-delta publish creates
  advisor rows but no accounts, and `seed_advisors` had nothing to do once every
  student held an id. It now also gives one sign-in to every advisor id that
  students hold, that a named advisor row carries and that no ADVISOR account
  holds (an inactive one counts). An id no row carries, a row without a usable name
  and a name two rows share are reported and skipped. `--ask-password` takes the
  shared first password at a prompt that does not echo it, so it lands in no shell
  history on the server, and a given or typed password must pass the site's
  password rules (the ones the profile page applies).
- **Addendum (2026-12-04, the dashboard button):** the Seed Advisors button ran
  the seed at once, with no preview. With `SEED_ADVISOR_PASSWORD` unset, as it is
  locally and in production, it generated a random first password. It printed
  that password into an output box that `d-none` kept hidden, so nobody ever saw
  it.
  - **Now:** it shows the dry run first, and seeds only with the shared first
    password typed twice on the page.
  - **The guard:** the confirm sends back the preview's fingerprint, a SHA-256 of
    the preview's text. `seed_advisors` takes it as the stealth option
    `expect_preview`, which never appears on the command line. A run whose own
    preview differs raises `StalePreviewError` and writes nothing.
  - **The password:** a previewed seed takes it only from the page, never from
    the environment, a prompt or a generated one. The password rules are checked
    before any write. The view is `@sensitive_variables()`, and the password
    appears in no response, audit row or log line.

## ADR-010: One list of people; every name that comes in is compared with it
- **Decision:** `people` holds each real person once, with every spelling of the
  name that is known (`person_names`). An advisor record, a teacher record and an
  account point to their person, who has at most one of each. Whatever brings in a
  name asks `core.services.people_names`: the college page, Seed Advisors, the
  student update, the advisor and the teacher screen, a new account.
  - A name that one person has is that person. A name that nobody has is a new
    person. Where something does not fit (they advise only men and this name teaches
    only women, another department, several people have the name), a superuser is
    asked, and nothing is written for that name before the answer.
  - A nearly equal name is a hint beside a new name, never a match.
  - A person gives no access. That comes from the roles and from the advisor number
    of the account.
- **Status:** Accepted
- **Date:** 2026-12-26
- **Rationale:** One human who advises, teaches and signs in was three rows in three
  tables, and each import compared names in a way of its own. Tried on a copy: a
  second space in one name made a second, empty advisor and moved 28 students to
  them. No source gives a number that is the same everywhere, so the owner chose the
  name, one list, and a question where the name is not enough.
- **Consequences:**
  - An account that is linked to an advisor number is that advisor's. Of several, the
    one the person has stays; when it goes, the next one of the number is theirs,
    unless it is somebody's (`link_account`, `next_account`).
  - Two repairs on the People page, for the superuser: two entries are one person,
    and one entry is two people (`core.services.people_repair`). Each shows first what
    it would do. `NUMBERS` there names every column that keeps an advisor number, and
    a test fails when a new one is missing.
  - Rows older than the list get their person from `people_convert`, once, and again
    after a time on a release that does not know the list (`RELEASE_RUNBOOK.md`,
    "The list of people").
  - Advisor records and the advisor number of an account are only shown in the
    built-in admin pages: a change there would pass the list by.
  - Order of the locks: audit, list of people, access changes, then the rows.
  - The older section files (the Oracle report, the CSV) still bring a teacher as plain
    text beside the times. They do not ask the list yet.

## ADR-011: Production runs on a server of its own, and a merge deploys nothing
- **Decision:** The site runs in Docker on one OVH server with its own PostgreSQL. A release is
  an image built there from one commit of `master` and switched in by hand, on the owner's yes
  (`RELEASE_RUNBOOK.md`). `render.yaml` and its validator stay as history.
- **Status:** Accepted
- **Date:** 2026-11-28
- **Consequences:** Where an older decision or document names Render, read the server. Its
  settings live in files on the server, not in this repository.

## ADR-012: Several roles for one person, each with its own area
- **Decision:** An account holds any number of roles. Each has an area: the college, departments
  or programmes, for men, women or both. What a role may do is one fixed list in the code
  (`core/services/access/catalogue.py`). One table names every address and the ability it needs
  (`core/services/access/routes.py`); an address that is not in it is refused. A save asks again
  in its own transaction.
- **Status:** Accepted; behind `ACCESS_ROLES_ENABLED`, on in production since 2026-12-25
- **Date:** 2026-12-25
- **Rationale:** The system is made ready for the whole college. One person can be an advisor, a
  head of department and a member of a committee at once, and the older single role could not say
  that. A new page that nobody thought of has to be closed, not open.
- **Consequences:** Without the switch the older user groups decide, as before. The older code
  stays as the way back. Each change of the switch needs its command first ("Roles of the staff
  accounts" in the runbook). `tests/access_sweep.py` lists what differs on purpose.

## ADR-013: A student's week is drawn in one place
- **Decision:** `static/js/plan-week.js` and `static/css/plan-week.css` draw the week on every page
  that shows one student's timetable, and in the picture for Telegram. A page has no drawing
  and no style rules of its own for it.
- **Status:** Accepted
- **Date:** 2026-12-26
- **Rationale:** There were several drawings that looked different, and each change had to be made
  in each of them. The owner asked for one that is easy to change.
- **Consequences:** `tests/test_plan_week_guard.py` refuses a second drawing. Only the server says
  whether a class is online; it is never guessed from the hour. An online class takes its time
  in the week and is no day on campus.

## ADR-014: A closed section is offered to nobody
- **Decision:** `TermSection.closed` marks a real section that the registrar closed. The import of
  the registrar's page sets and clears it. No planner, picker or chat answer offers such a
  section. Whoever is registered in it keeps it.
- **Status:** Accepted
- **Date:** 2026-12-26
- **Rationale:** The registrar prints a closed section without times. The planners went on offering
  it with the times it had before.
- **Consequences:** The mark does not travel with the student or the timetable update, so the
  registrar's page has to be uploaded on the live site too. Times, rooms and registrations of a
  closed section stay as they are, and it opens again when the registrar shows a time or a
  student for it.

## ADR-015: A timetable job has a process of its own and works on a private copy
- **Decision:** Generate, Rebuild and Optimise run as `manage.py run_planner_job <job id>`, a child
  of the web process, on private copies of the timetable's tables. The result is published once,
  in the transaction that finishes the job. `TIMETABLE_PLANNER_JOB_SUBPROCESS=false` puts the job
  back on a thread of the web process.
- **Status:** Accepted
- **Date:** 2026-12-24
- **Rationale:** The threads of one Python process take turns, so pages waited while the solver's
  Python code ran. A job that was stopped part-way could leave a half-changed timetable.
- **Consequences:** Exam jobs still run inside the web process (ADR-007). A job runs on after the
  page is closed, and a release waits until none is running.

## ADR-016: DB Admin and the section import need a fresh, proven backup
- **Decision:** Every night the server copies the database, restores the copy into an empty one and
  compares the rows of every table. Only a copy that came back whole counts. When the newest one
  is older than 26 hours, DB Admin and the section import refuse every delete and import.
- **Status:** Accepted
- **Date:** 2026-12-24
- **Rationale:** A backup that was never restored is a hope. The actions that can lose the most have
  to depend on one that was.
- **Consequences:** There is no switch for it: make a backup, and the site accepts it at once. What
  people edit by hand does not ask. The caretaker has to run before a site with this check goes
  live ("Backups and messages" in the runbook).

## ADR-017: A pull request runs the tests it needs, the whole suite runs at night
- **Decision:** `scripts/ci_select_tests.py` chooses the tests for a change; risky files run them
  all. The whole suite runs every night on `master`, and it must have passed for exactly the
  commit that is released.
- **Status:** Accepted
- **Date:** 2026-12-24
- **Rationale:** The whole suite is too long to wait for with every change.
- **Consequences:** The short run finds nearly every mistake, not every one. A red night is repaired
  before anything else, and until then every pull request gets the whole suite.

## ADR-018: A plan of the running term rests on passed courses alone
- **Decision:** `student_plan.current_courses_will_be_done(year, term)` decides whether a course
  that is being studied counts as a met prerequisite. In the running term it does not, and its
  hours do not count either; for a later term they do. The student planner, the suggestions on the
  home page and the AI adviser all ask this function.
- **Status:** Accepted
- **Date:** 2026-12-26
- **Rationale:** The home page suggested courses that the planner then refused, because it counted
  the courses of this term as passed.
- **Consequences:** "My courses", the plan map, the page of a course and the home page's card
  on the course that opens the most show the whole plan, not one term, and still count the courses being studied, on
  purpose. The staff planner opens with the strict rule (for a later term with the relaxed one,
  ADR-024) and keeps its switch, and the staff's reports keep theirs. The staff's chat counts who can take a course (`course_eligibility`) with the
  courses being studied, because it also answers questions about planning sections.

## ADR-019: Finished updates go live together, once every evening
- **Decision:** By day changes are reviewed, tested and merged. In the evening one release takes
  everything that is finished. Only an urgent repair goes live at once. Each release still needs
  the owner's yes.
- **Status:** Accepted
- **Date:** 2026-12-26
- **Rationale:** About fourteen releases in four days, each with nearly two hours of waiting, and
  nobody could merge meanwhile. Ten updates in one release wait as long as one.
- **Consequences:** One tool makes every release. A small change gets a shorter rehearsal; the full
  test, the backup, the questions to the live data and the way back are the same for all.

## ADR-020: One search says which section to change
- **Decision:** `core/services/section_swaps.py` answers, for every screen, which one or two
  sections a student could change so that a course fits, and what the week becomes. The two
  planners and the AI adviser ask it through `core/services/planner_swaps.py`, "Move students"
  through `core/services/section_moves.py`. `core/services/class_week.py` reads the times of a
  week for all of them.
- **Status:** Accepted
- **Date:** 2026-12-26
- **Rationale:** The staff's planner had a switch "Suggest swaps (not available yet)" and
  placeholder text behind it, while "Move students" already had such a search of its own. The
  owner asked for one that every screen gains from.
- **Consequences:** A screen has its own words and buttons, never its own search or its own idea
  of a better week. A project or training, and a course held in two sections, are never asked
  to change. A section is offered only where enough is on file: not with a class at an unknown
  time, nor in place of one whose own times are half known, nor of an elective under the code of
  the plan (AI1), which does not say what course it is. Seats are not known here, so every
  screen sends people to the portal for them. Where nothing makes room beside all the new courses
  of a timetable, the change is named with the ones that go for it: as few as will do, and never a
  required one. "No change makes room" is said only when everything was looked at, no such section
  could have made room, and nothing helps beside what has to stay, which is what the
  student holds and what is required. "Move students" names the course of such a section, for the
  staff to check by hand. One change can make room for either of two courses, and not
  for both: a student who tries it for one sees the timetables with that one first, and then those
  with the other. The chat's sentences about it are in
  `core/services/section_sentences.py`. The check of its answers knows them word for word, as
  lines of their own, and takes anything put differently for a claim like any other.

## ADR-021: An elective of the plan is shown as the courses mapped to it
- **Decision:** `mapped_electives.electives_of_plan` says what an elective of a plan (AI1, DS2) can
  still be for one student in one term: the courses the department has mapped to it for that term.
  Every screen, report, file and answer of the AI adviser names those. A term that nothing is
  mapped for keeps the elective's own name, and the list of one term is never used for another.
- **Status:** Accepted
- **Date:** 2026-12-26
- **Rationale:** Nobody can register in AI1, and a forecast cannot know which course a later term
  will offer.
- **Consequences:** The code of the row stays AI1 inside the reports, the maps and the links; only
  what a person reads changes. A course being taken counts for one elective, by the rule of the
  forecast. "University Elective" and "Free Elective" rows are no placeholders in this sense and
  stay as they are. Neither recommender asks for a row, of any of the three kinds, that a course of
  the running term counts for (`elective_rows_taken`, added 2027-01-01), nor does the dashboard's
  own "Action Plan", and a student without it stays regular. That is an assumption, so the row is
  never called passed for it: it brings no hours and opens no course. The reading that brings a
  failed result ends the course, and the row is asked for again.

## ADR-022: The forecast plans university and free electives in either main term
- **Decision:** In the simulated terms of `student_graduation`, a GSE or FE row may be planned in
  any main term from its own on. It takes only the hours that the courses tied to a term leave
  free. A programme elective keeps the odd or even term of the plan, like a required course
  (counted, not by its number: ADR-027). In
  `elective_row_filling`, a registered GS course is counted for a University Elective row and any
  other course that the department does not list for a Free Elective row, before either takes the
  other kind. A course of another college is counted for a programme elective only where the
  department maps or lists it (added 2026-12-31).
- **Status:** Accepted
- **Date:** 2026-12-27
- **Rationale:** The owner: "GSE and FE but not program electives". In 1448/1, 344 of 1,901
  registrations for these rows were in the other term.
- **Consequences:** The row waits rather than the course: a course pushed out of its term waits two
  terms, a GSE one. Measured against an exact search, the forecast finds the shortest plan for
  3,885 of 3,901 students (3,730 before); ADR-028 finds it for the others too. The
  recommender (`recommender.py`) is untouched, so the lists of suggested courses, and the running
  term of a forecast that starts from them, still name a GSE or FE only in the term of the plan.

## ADR-023: A class can start off its slot, and keeps its column
- **Decision:** A user can start one class at any five-minute step (`timetable_own_times`). Its end
  moves with it, so its length never changes. `start_time` and `end_time` are its real time, as for
  every other class. Two texts beside them, `own_start` and `regular_start`, say which column it
  belongs to: the pages draw it there (the Excel files did, until ADR-026). An optimiser run first
  puts back every such class that no lock keeps.
- **Status:** Accepted
- **Date:** 2026-12-27
- **Rationale:** The owner: the slots stay fixed and the optimiser behaves as before; only the
  students' seating counts on the new time. A column for each odd time would have offered it to
  the optimiser as well.
- **Consequences:** No engine and no seating code reads the two texts; a test lists who may. They
  count only while the class starts at `own_start`, so a move, a drop or an import needs to know
  nothing about them, and the undo of a move gives the class its time again. Whoever asks which
  column of the pages a class is in asks `Columns.times`, never `start_time`. A change is never
  refused for a clash: the window shows it first. A locked class keeps its own time through a run,
  and the engines plan round its real minutes.

## ADR-024: Real sections belong to a term, and a term is changed in two steps
- **Decision:** A real section (one of no draft timetable) and the teacher link of one name the
  term they run in, and the sections of two terms can be on file side by side.
  `core/services/real_sections.py` is the one door to them: every question it answers names a
  term, or says that it means all of them. Two settings say which term is meant. What is
  studied now, registered now and examined goes by the **running** term. What is chosen,
  suggested, planned and forecast goes by the **planning** term. A change of term is therefore two
  changes, weeks apart: the planning term moves when the next term's sections are loaded, the
  running term when its classes start. "Move students" goes by the term whose registrations can still
  change: the planned one from the day the registrar has recorded a registration for it.
- **Status:** Accepted
- **Date:** 2026-12-27
- **Rationale:** The table held the sections of one term and nothing on them said of which. Course
  and label (CS301 M1) come back every term, so loading the next one would have written its times
  over the classes that students are registered in, and in the weeks of their final exams, because
  the registrar opens the next term before the running one is over.
- **Consequences:**
  - For a plan of a later term than the running one, the courses being studied now count as
    done: in the planners, the suggestions, "Missing High Priority" and the graduation forecasts.
    The pages say so and name them. The staff planner and the dashboard open with that rule and keep
    their switch. In the running term only passed courses open others, as before (ADR-018).
  - A read of the students' pages is for one term. A page of another term is refused. The results
    on it are taken whatever the term; what is being studied and the registered hours are taken for the
    running term alone. An empty timetable names no term, so it is not used for the running one
    once the next is planned or has sections on file.
  - A result that comes while the next term is planned ends its course, on a page of either term, so a
    course that was failed is not counted as done by then. The portal shows no letter for a course
    being taken, and the old mark for one being taken again. In December none of the 20,330 courses in
    progress had a letter, 1,058 had an old mark, and all of the 20,329 on file in September had kept
    what they had. So a letter, or another mark, is a result of now. An elective's result is posted
    under the plan's own row: it ends the course outside the plan that `elective_row_filling` counts
    for that row.
  - "Being studied" names no term on the record. After the second change it still means the term
    before for whoever was not read since. Such a student has a course of an earlier term without a
    result, and a page of the new term would show it. None of those courses is counted in the new one.
    A course taken again keeps its old mark and tells nothing. While nothing of the new term is
    registered, it is left out by itself. Two rare cases stay open, as the record cannot tell them
    apart. Whoever is registered in the new term and before it only took courses again has these
    counted until the page is read. And a course left without any result and taken again, with no
    section on file, hides the others that have none.
  - A saved exam timetable stays with the term its students were counted in, and refuses the lists
    of another. A file for publishing holds one term.
  - A teacher is linked to a section of one term, so nobody's hours of one term count in the next.
  - While the next term is planned, the AI adviser reads the weeks of both terms, whichever of the two
    it is asked for, and says which is which. The check of its answers goes by term: a course, a
    section, a time or a number that only the other term has holds an answer back, like an invented
    one. It knows the usual names of a term, and it is there for the plain mix-up: a true answer that
    is held back is the worse mistake. Where an answer leaves the term open, or names it only on a
    line below the course, as on a card, what is on file for either supports it. A term in which
    nobody is registered is answered with the week of the running one, and the answer names that term.
  - `tests/test_real_sections_name_their_term.py` fails for new code that reads real sections, their
    registrations or their teachers past the one door.
  - Migration `0101` cannot be taken back while two terms are on file, nor may an older program run
    on them. Going back means taking the new term out first:
    [docs/CHANGE-OF-TERM.md](docs/CHANGE-OF-TERM.md), which also has the steps of the change.

## ADR-025: A section can carry any name, and one rule names the next ones
- **Decision:** A course's sections are the ones it has in the timetable, whatever they are called.
  `core/services/section_names.py` is the one rule for the names of those that are still to be
  placed. The placers, the teacher step, the rows that both workspace pages read and the refusal of
  a name in use all ask it. The course's own sections come first, in natural order (M2 before
  M10). Only then does it make new ones, with the first S-numbers that no section of the course
  has. A rebuild notes the names on the boards before it empties them, and brings back those
  sections before any other. The same file says how many a board still gets: as many as are
  planned, less those that stand on it, less those that are locked on another board.
- **Status:** Accepted
- **Date:** 2026-12-29
- **Rationale:** The engines took a course's sections for S1 to S<planned>. The registrar calls
  them M26, an imported timetable F3. Beside each course with such names stood as many sections
  that do not exist. Some had a teacher charged for them, so a real one could be left without. A
  rebuild placed the made-up ones and left the real ones empty.
- **Consequences:** For a course whose sections are S1 to Sn, none missing between, a board places
  the numbers it always placed. Two things differ. A rebuild brings back the sections that stood on
  the boards, not the lowest numbers. And a section that is locked on another board is no longer
  placed a second time, at another hour of the week. One that stands on another board without a lock
  is still not counted, as before: the course's own board gets a copy of it or another section, so
  the course can have more on the boards than planned. Counting over the whole timetable would end
  that, but it changes what every rebuild does, and is a decision of its own. The teacher step asks
  the same function as the placers, board by board. So it keeps a teacher free for each section that
  they are going to place, and no longer for every number up to the planned one. It also keeps one
  free for a planned section that only a person can place, because no time is possible for it, or
  because its term has no board and a section of the course already stands on another. Whoever needs
  the name of a section that is not placed yet asks the rule or reads `next_section_labels`, and
  nobody reads a number out of a name.
  `tests/test_section_names.py` fails for new Python code, or a new line of a page's script, that
  makes an S-number. A section that was taken off the boards comes back with the next run while the
  plan still counts it, now under its own name: to leave it out, lower the planned number of its
  course.

## ADR-026: A column of the Excel is a period of the day
- **Decision:** The weeks in the Excel files (terms, rooms, labs, teachers) have one column for each
  period of the day, not one for each start time. `core/services/timetable_export_periods.py` chooses
  the periods from the timetable's own list of times and from the times its classes have, so it
  holds for any list: slots that can follow one another, the used ones first. A class is drawn in the
  period it shares most minutes with, and across the ones beside it of which it takes more than half,
  unless a class it does not meet is there. One that a user started off its slot (ADR-023) goes by
  its real time, too. A class whose time is not its column's prints its own in red. A table gets one
  more column only where one of its own classes needs it: a class that fits no period (an evening
  one), or one of two classes after each other that would stand in one cell.
- **Status:** Accepted
- **Date:** 2026-12-31
- **Rationale:** The owner: classes a few minutes apart must not look far apart. In the sheets of
  teachers and rooms every start time had its column, about twelve of them, so a break of ten
  minutes could be drawn as two empty columns.
- **Consequences:** Two things hold for any list of times, and `tests/test_timetable_export_periods.py`
  tries them on made-up ones. Two classes that one person can attend are in two columns, in their
  order. A column is empty only while at least half of it is free; odd times can break this one, for
  instance by putting one column inside another. In the weeks of every sheet pink means one thing,
  two classes at the same time, so no course has a pink colour. (In the lists beside them it marks a
  course that is not placed, as before.) The pages keep the lecture slots as their columns (ADR-023),
  because a drop takes its time from its column.

## ADR-027: The forecast counts programme electives in each half of the year, not by their number
- **Decision:** In the simulated terms of `student_graduation`, a term takes at most as many
  programme electives as the plan has in the odd or the even half of the year, whichever of them are
  still open. The recommender plans the term first; the electives it left out for their number come
  after it, in the hours that are left. Required courses keep their own term (ADR-022).
- **Status:** Accepted
- **Date:** 2026-12-31
- **Rationale:** The owner's rule is that a programme elective is taken in the odd or even term of
  the plan. The number of an open row does not tell that term, because the registrar posts every
  elective under the first open row. IS463, taken in an odd term, fills IS1 of term 8. IS2 of term 9
  stayed open and waited for the next odd term, and a student already taking the elective of that
  half was told to take "IS2" instead, to finish a term sooner.
- **Consequences:** 20 of 3,914 registered students are shown a graduation one term sooner, and
  nobody a later one; an exact search confirms every date. The recommender is untouched (ADR-022):
  the lists of suggested courses still go by the number.

## ADR-028: The forecast looks ahead where the recommender's plan is longer than it has to be
- **Decision:** `student_graduation` plans term after term with the courses the recommender puts
  first, as before. Then a small search (`fewest_terms.py`) asks whether the same courses can be
  taken in fewer terms, by the rules of ADR-022 and ADR-027, or at all where that plan comes to no
  end. Only if they can is the plan made a second time: the recommender's choice for a term stays
  unless the rest could then not be finished in those terms, and else the nearest choice that allows
  it is planned. A search that gets long gives up, and the recommender's plan stays.
- **Status:** Accepted
- **Date:** 2026-12-31
- **Rationale:** The student's page names the term of the graduation, so a term too many is a wrong
  answer. The recommender ranks the courses of one term and does not look ahead. Two electives could
  fill a term, and a course that runs once a year waited for the next year. 73 of 3,965 students
  were shown a later graduation than their courses allow.
- **Consequences:** An exact solver finds no earlier date for any of the 3,965 students. The 73 end
  one term sooner (67) or two (6), nobody later, and every other plan stayed the same to the last
  course. The recommender is untouched, so its lists do not look ahead: for 17 of the 73 the plan
  has another choice for the coming term than the list. The rules of the forecast now stand in two
  places, `student_graduation` and `fewest_terms`. A rule that is changed in one has to be changed in
  the other; until then the forecast shows the recommender's plan, never one it cannot follow
  itself.

## ADR-029: On a computer the student planner fits the window, whatever its size
- **Decision:** From 880 pixels of page on, each step of the planner is one screen. Its parts stand
  beside each other and share the height of the window, and the page does not scroll. The courses
  are one column, the student's own on top, and the week has the rest. Nothing is written for one
  resolution: a part shows what it has room for, asked of its own place (container queries in
  `page-student-planner.css`, `fit()` in its script). The week draws its hours as low or as high as
  its place (`wk-room` in `plan-week.css`). A list that is longer than its place scrolls alone, and
  the keyboard reaches it. Only a window too low to work in, under about 500 pixels, scrolls as a
  page. A control is about 30 pixels high for a mouse and 44 for a finger. The page says names,
  numbers and actions. What a name means stands behind an information sign beside it.
- **Status:** Accepted
- **Date:** 2026-12-31
- **Rationale:** The page was one column for every device. On the owner's screen, 1680 by 917
  pixels, the first half of the week was in sight and the rest was further down: the online
  classes, what changes, the graduation. Two timetables could not be compared without scrolling.
  Students use every kind of screen, so a layout made for one size would only move the problem. A
  first version set two lists of courses side by side and explained each choice in full. The owner:
  the lists take more than half of the width, and the explanations make the screen hard to read.
- **Consequences:** Every height comes from the window and none from what a part holds. A row that
  asks its content how high it would like to be makes the browser lay out the week again for each
  height it tries: a second, not a few milliseconds, and a test counts that. A new part of a step
  takes its height from the week, so it needs its place in the grid. Someone who reads with larger
  letters, or with letters set further apart, gets the page that runs on where the window has no
  room for them. `tests/sight_support.py` says what is cut, covered or out of the window, in 14
  windows from 1093 by 614 to 3840 by 2020. The words of a sign are in the page for a screen reader,
  and a new explanation goes there, not beside the name. Another page can draw a week that fills
  its place by naming the place `wk-room`.

## ADR-030: Services for students are extensions, and each department switches them on
- **Decision:** What a department does for its students beside courses and timetables is an
  *extension*: one entry in `core/services/extensions/registry.py`, a package of its own with its
  rules, a page for the student, a list for the department and a settings page. The head of
  department or the vice dean switches it on for one department. It can only be on when the
  settings are complete. What every extension needs is written once, in `core/services/extensions`:
  requests with a number, a state and a history, two desks (a committee, and the head for
  exceptions), official letters, the signature, stamp and paper of a department, small files, the
  lines in the menus and the words in both languages.
  Training letters are the first. The student asks on one page, with the letter beside the form as
  it will look. The training committee approves with one press. A missing condition does not end the
  matter: the student says that the university portal shows more, or asks for an exception. A
  request that comes back can be finished after the last day to ask and after the switch too: the
  student does not pay for a slow answer. It ends only with the summer it is for, or when the
  student changes programme: they ask anew from there. The app puts the signature and the stamp on
  a letter at the approval and at no other moment. Every letter has a code and a QR, and `/check/`
  tells anybody who holds it whether it counts.
- **Status:** Accepted
- **Date:** 2026-12-31
- **Rationale:** The owner: students ask for an official training letter and later bring the
  acceptance of a company; the whole process needs managing; each department decides for itself,
  through its head or a higher role; more services will come, so what they share is declared once.
  A signature in an app is safe only when it cannot travel. So its picture is shown to its owner and
  under issued letters, never offered as a file, and it works only while its owner has a role that
  may sign for the department. A letter on paper can be altered; the check page cannot, so it
  repeats what the letter says. The file of an issued letter is kept and never drawn again: a new
  text, name or head changes nothing that is out already. The pages stand in the database beside
  the requests because the nightly backup holds nothing else. One letter is about 80 KB, so a heavy
  scan of the department's paper is kept as a lighter picture. A preview keeps the room of all that
  only a letter has, and a department's text is tried with the longest names: what the settings
  take can always be issued. A department can let the app answer a letter to anybody by itself. It
  does so only for a name that a person has read, and never after a no: then a person looks first.
- **Consequences:** `EXTENSIONS_ENABLED` switches everything on for the site, and every department
  still starts switched off. Off again, nobody can ask, but the check page stays as long as one
  letter exists. Letters and requests are never deleted: `deployment_cutover` keeps them, and
  `import_release_seed` refuses a database that holds anything of these services: a letter, a
  request, a signature, a paper or the settings of a department. The roles decide who sees and does
  what (`training.*`, `extensions.*`, `letters.sign` in the catalogue). With the roles switched off
  only a superuser reaches the department's side. The conditions come from the study plan, and
  `setup.COURSES` names the training course of each programme: a new programme needs its line there.
  The record has the names in English only, so the student types the Arabic one once and the
  committee's approval confirms it. An answer stands on the student's page and on their home page. An
  e-mail that tells of it (`EXTENSIONS_EMAILS_A_DAY`, off at first) is an addition: it names nobody,
  and it takes from the day of the sign-in codes no more than its own limit. A new extension adds its
  entry, its package and its pages, and `tests/test_extensions_guard.py` keeps both sides apart from
  the code that makes timetables.

## ADR-031: A teacher's weekly limit is credit hours, and the planner obeys it
- **Decision:** `Instructor.max_weekly_hours` is a hard rule of both planners. It counts the credit
  hours of every section the teacher holds in one timetable. It comes on top of the 15 classes a
  week, the 3 a day and the most sections of a course. Blank means no limit of the teacher's own. A
  section that no teacher can take inside the limits stays without one. A section a person gave to
  the teacher is kept, also over the limit, and counts. The form takes a whole number from 1 to 40
  or nothing.
- **Status:** Accepted
- **Date:** 2026-12-31
- **Rationale:** The number stood on the teachers page and nothing read it, so a teacher of 8 hours
  could get 15 classes. Credit hours are what the page's load report counts. The hours in class are
  another number: a course of 4 credits is 3 classes, English is 4 classes of 3 hours.
- **Consequences:** A limit works at once on a saved timetable: sections over it show no teacher, or
  another one, until the timetable is optimised again. Each timetable is counted alone. An English
  section counts its credits, not its 12 hours in class; the 15 classes a week and two sections of a
  course still hold there. The load report counts each course once, however many sections it has, so
  its "over" is not the planner's answer.

## ADR-032: Late classes are avoided only where staff ask for it
- **Decision:** The Generate window has the tick "Avoid late classes", off unless staff tick it. It
  is kept with the timetable (`TimetableScenario.avoid_late_classes`), so every later run on it
  avoids them too, and so does a copy. A class is late when it is on campus and starts at 15:45 or
  later. Avoiding it is a wish with a price. The ranking has the students' seats first, so no number
  of late classes makes up for one there; in the planning of whole weeks a seat costs more than all
  the classes of a section. Where the planning of whole weeks is switched on, a timetable of one
  department with the tick is planned group by group too, as only one of several departments was.
  A step of its own then moves what it can of the late classes left
  (`timetable_late_class_moves.py`). `docs/TIMETABLE-CONSTRAINTS.md` §2.5 has the details.
- **Status:** Accepted
- **Date:** 2026-12-31
- **Rationale:** The searches treat all hours of the day alike, so more than half of the students
  have a class that starts late. Closing the late hours, which blocked times can do, left 3 to 10
  requests of a timetable of several departments without a seat. The wish left none. On copies of
  the data of 1448, term 2, 14 % of the classes on campus started at 16:00 or later without it and
  5 % with it, 56 % and 28 % of the students had one, and students waited 17 minutes a week
  longer (9 pairs of timetables of several departments). For one department 13 % and 7 %
  of the classes were late. The owner, asked whether it should hold for every timetable: "Let
  staff choose".
- **Consequences:** Without the tick nothing changes. The choice is made with Generate; for another
  one, generate again. With it a timetable of one department is also built in a new way, without the
  two long searches for seats: the planning has tried their moves at once. It was ready in 4 to 10
  minutes in 23 of 24 builds, where it took 12 to 33 without the tick. In the other build no planned
  week was better, so the run went on as before. On average 0.1 requests a timetable were without a
  seat, against 2.8 without the tick. Whether every timetable of one department should be built so
  is a question of its own. The new scheduler engine does not know the wish and refuses the tick. A
  new step that moves sections has to ask `evaluation_is_better`. It holds the price and two rules:
  no step adds a late class unless it wins a seat, a teacher's first free day or an English gain,
  and none sells a seat to be rid of one.

## ADR-033: Only the university's portal says who advises whom
- **Decision:** Which students an advisor has comes from the portal: through the scrape, the files
  made of it, and Seed Advisors, which gives the portal's names their numbers. No page changes it.
  An account that is an advisor's stays that advisor's and keeps the role Advisor, without a last
  day, whatever other roles it is given or loses. The one writer of roles
  (`core/services/access/writer.py`) sees to that, whichever page, command or repair calls it.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** An advisor was given a second role, and the same save took their number off the
  account. Their students had no advisor here, and nobody was told. The owner: the advisor is the
  real advisor of these students in the university's portal, so we should not change that relation
  at all, only through the scraping. A warning before the save was the other choice.
- **Consequences:** The People page shows whose account it is, and has no button against it. An
  account of nobody is given its advisor once, from those who have no account. A wrong choice is
  corrected on the server, with `manage.py access link`. A new account for the name of an advisor
  works as theirs at once. When two accounts turn out to be one person's, the number goes with the
  person to the account that stays. An account from before this decision can have the number without
  the role; the next save of its roles gives the role back. Advisor Admin does not assign students
  any more, by CSV or one by one; nobody had used it. Django's own page of a student shows the
  advisor and does not change it. An account that is switched off still advises nobody here: the
  requests of the students go to the department. While the roles are switched off
  (`ACCESS_ROLES_ENABLED`) the writer has no say: the older page and `rbac_seed` keep the number
  too, but an account has one role, as before, and the number works when that role is Advisor.
  `rbac_seed --advisor-id` corrects a wrong one then.

## ADR-034: A finished timetable keeps its teachers
- **Decision:** A timetable keeps the teachers it has once it is published, or once its term is
  running or over and a later one is planned. Naming other teachers on the Instructors page, their
  hours, or a change of a study plan does not reach it any more. Its teachers then change in the
  timetable itself, section by section ("Change teacher" in the Timetable Workspace), and that also
  works after it is published. Every other timetable follows the Instructors page, as before. This
  holds with one teacher per section (`TIMETABLE_ONE_TEACHER_PER_SECTION`); without it nothing changes.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** Who may teach a course is said once, for every term, and a timetable worked out its
  teachers from that list each time it was read. So naming the teachers of the next term changed the
  timetables of this one, the published ones too. A list of teachers for each term was the other
  choice. The owner does not want a second copy of these values, and a list that changes little from
  term to term would have to be filled again every term.
- **Consequences:** `core/services/timetable_kept_teachers.py` stores the teachers as the timetable
  shows them at that moment (`SectionInstructor`, source `kept`; migration `0109` adds two columns to the
  timetable). It happens when a timetable is published, when a term is moved, and right before every
  change of what the teachers are picked from; `tests/test_timetable_kept_teachers.py` fails when a new
  writer forgets it. A timetable that was finished before the program could do this keeps what was stored
  for it then, not what the list makes of it now; `manage.py keep_timetable_teachers` names each section
  where the two differ. A term moved by mistake and set back lets the drafts follow the list again. A run on
  a kept draft moves the classes and leaves the teachers, and a run that was under way while its
  timetable began to keep them is thrown away with a sentence that says so. A teacher who leaves stays
  in these timetables until somebody changes the section. A section in two timetables has its teacher
  from its owner and cannot be changed in either. "Change teacher" warns of another class at that time
  and of a time the teacher does not teach, and refuses neither. Undo gives back exactly what was there,
  also a name that is nobody's on the list; the server signs what it gives back, so nobody can write a
  name of their own. An older program reads the stored teachers as named by a person, so going back by
  code alone is safe.

## ADR-035: Men and women have elective lists of their own
- **Decision:** The courses that stand for the electives of a plan are named for each term, each
  programme and each side. Men and women can have the same list, different ones, or one side can have
  none yet. Every screen, report, export and student page goes by the list of the side it is about: a
  student by their own, a timetable and an exam timetable by theirs, a report about both sides by each
  student's. A timetable is generated for one side; "both" is gone there.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** The owner's words: they "mostly tend to have different courses each term". With one
  list for both, a course for the men was offered to the women too, was counted in their section plan,
  and its sections were opened for them. Marking a course as "men only" inside one list was the other
  choice. Every reader would then have to remember the mark, and one that forgets it still works on
  every day on which both sides are the same.
- **Consequences:** The lists are in a new table, `term_electives` (migration `0110`); `0111` gives each
  side the list there was, for every term. One module touches the table
  (`core/services/term_electives.py`), and who asks it names the side: `tests/test_term_electives_one_door.py`
  fails for a reader that goes round it or takes a side for granted, and
  `tests/test_electives_each_side_everywhere.py` reads every page as a man and as a woman with the same
  record. A student whose side is not on file is offered no elective, as they are in no plan. A head of
  the men may save the men's list only; the catalogue, whose courses are not of one side, takes both.
  The window sends the version of the list it shows, and a save on top of somebody else's change is
  refused. The lists are typed once, online, and `manage.py term_electives` takes them to the local copy.
  The table of before stays for one release and is no longer written: an older program after a way
  back shows the lists of the day of the release, and what is typed in it has to be typed again after
  going forward.

## ADR-036: Men and women have section limits of their own
- **Decision:** The most students in a section is a number that a programme says of a course for one
  side: AI can say 30 men and 25 women for CS211. A section plan, a timetable and a build of the new
  scheduler go by the number of the side they are for. A course that stands for an elective can have
  a limit of its own, and goes by the limit of its slot until it has one. Weekly meetings stay one
  value for men and women.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** The owner asked for it. The two sides have rooms, labs and teachers of their own, and
  one number sizes the sections of one side by what fits the other. Two columns in the row of the
  study plan were the other choice. But "replace" takes those rows away when a plan is read from a
  file again, and the limits went with them; and a course that stands for an elective has no row in
  the plan to carry a limit.
- **Consequences:** The limits are in a new table, `section_limits` (migration `0112`); `0113` gives each
  side the number there was. One module touches the table (`core/services/section_limits.py`), and who
  asks it names the side: `tests/test_section_limits_one_door.py` fails for a reader that goes round it.
  An old timetable made for men and women together takes the lower of the two numbers. A limit says
  nothing while its programme does not teach the course, and holds again once it does. Reading in a
  plan leaves the limits as they are, unless the file has a column `max_capacity`: that one sets them
  for both sides. A head of the men may save the limits of the men only. A save that does not say whose
  limit it is, as a page from before the release sends it, is refused. The column
  `programme_requirements.max_capacity` stays for one release and is neither read nor written: an older
  program after a way back has the limits of the day of the release.

## ADR-037: Section Planning shows the sections that Generate makes
- **Decision:** The sections of a plan are counted in one place. Section Planning and Generate ask the
  same two functions what a course is (`section_planning.course_facts`) and how many sections it gets
  (`size_courses`). An elective without a course stands in both under its own name. What is never on a
  timetable (projects, training, the courses numbered 101) keeps its row in Section Planning, and is
  added up apart from the rest.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** The page said 95 sections for the women of IS and IS2 where Generate made 76. It counted
  projects and training, and it left out the electives without a course. Nobody could tell from the two
  numbers whether something was missing. To leave the projects out of the page was the other choice, but
  somebody has to open their sections too, and no other page counts them.
- **Consequences:** The totals of the page and of its Excel file are those of the timetable, so they are
  lower than before; the rest has a number and a table of its own, "Not on the timetable". A row that is
  no course with classes says what it is instead of how full it is. The page reports an elective as
  lost only for students whom none of its courses suits. An elective is in no plan, so its hours are
  the catalogue's: Generate took three for every one of them, and made classes of 40 where a course of
  four hours has 25 at most. No elective had other hours on the day of the change.
  `tests/test_section_planning_sizing.py` makes
  both counts for the same students and compares them course by course, so a rule added to one of them
  alone fails there. Generate reads the data as it is at that moment; the page may be five minutes old.

## ADR-038: One page leads through the setup of a term, and keeps nothing of its own
- **Decision:** "Term setup" leads a department to the Generate window of a term, one side at a time:
  the term and the programmes, the courses of their electives, the sections and the most students in
  each, and who teaches them. The page has no values of its own. It saves through the same addresses as
  Section Planning, the timetable workspace and the Instructors page, with the same rights, and its
  numbers come from the functions that Generate goes by. Only the main button saves. While somebody is
  still choosing courses or teachers, the numbers are those the choice would give.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** The owner asked for clear steps, because these decisions stand on many screens, and for
  the same values, not a copy for the planned term. A draft of the whole setup that is saved once at
  the end was the other choice. Then two answers to one question exist for days, every other screen
  shows the old one, and somebody has to decide whose number wins.
- **Consequences:** The other screens stay, and what is saved in one is there in the other.
  `term_setup_state` only reads. Lists of electives that are not saved yet stand in it for the saved ones
  (`unsaved` in `ElectiveSelection` and `build_planning_demand`), so the page says the same before and after
  the save. What somebody else has saved meanwhile is shown before anything is overwritten. The page
  does not move the planning term: it offers the running term and the next one. It offers only
  programmes with a degree plan, as the Generate window does. What is being set up and the step stand
  in the page's address, so a link, a reload and Back keep the place; unsaved changes hold the page where
  it is. At the end the Generate window opens filled in, for whoever may make the timetable.
  `tests/test_term_setup.py` generates a timetable of the same choice and compares the sections one by one.
  Who may teach a course is said for every term, here as on the Instructors page, and a finished
  timetable keeps its teachers (ADR-034).

## ADR-039: A list of teachers is saved only over the list its author has seen
- **Decision:** Who may teach a course stays one list for every term (ADR-042 says whose). There is one
  way to save it (`save_teacher_lists`): the lists of all courses that somebody has changed, whole,
  all of them or none. Each comes with the version it was read in. When somebody else has saved one of
  them since, nothing is saved, and the answer has those lists as they are now.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** There were three addresses: for the list of one course, to empty one, and to put one
  teacher on many courses, which took everybody else off them. Whoever saved last won, without a word.
  Since a department names the teachers of all its courses on one page (ADR-038), two people at the
  same lists in the same week are nothing unusual. The version is worked out from the list itself. A
  counter in the database was the other choice: it needs a migration, and a list that an import or a
  command writes would keep its old number.
- **Consequences:** `POST /ops/instructors/course-assignments/set/` is the only address left; a page that was
  open before the update is told to reload. A list that is on file already as it is wanted is no
  conflict, whoever saved it. Each list that changed has a row of its own in the audit log, with the
  teachers it had, and without that row nothing is saved. PostgreSQL lets one such save in at a time.
  `core/services/teacher_cover.py` says how many sections stay without a teacher before there is a
  timetable: it shares the sections out within the limits of the timetable's own pick (sections of one
  course, classes of a week, credit hours). It knows no times, so a timetable can leave more of them
  without one.

## ADR-040: One look for every page, made for people who come back
- **Decision:** All pages are drawn anew from one set of parts: a white working surface, thin lines
  instead of cards, one green for the main action and for what is chosen, and other colours for a
  state or a clash only. Explanations stand behind an information sign. Lists open their rows beside
  them. A student has one page, "My requests", for everything that was asked of the university. What
  the pages do, who may see them and how anything is worked out stays as it was. The few places where a
  page says more than before are named in the changelog.
- **Status:** Accepted
- **Date:** 2027-01-01
- **Rationale:** The owner asked for it: the same people use the program every day for years, and the
  pages had grown one by one, with three kinds of buttons, cards inside cards, four fonts, and a
  paragraph under every title. Two other ways were open. A new front end in a framework would have
  meant writing every page's behaviour again and doubling the tests. A second sheet of styles on top
  of the old one would have been quick, and every later change would have had to fight both. So the
  rules were changed in their place, and what nobody used any more was deleted.
- **Consequences:** [docs/DESIGN-GUIDE.md](docs/DESIGN-GUIDE.md) holds the rules and the parts; a new page is
  built from them. The fonts are Inter and Noto Naskh Arabic. The addresses of the pages did not change,
  and the two old lists of a student's requests lead to the new one. Tests that held the old look in
  place were written again; those that hold what a page does were kept.

## ADR-041: Online the portal is read in the Chrome of a person who is signed in to it
- **Decision:** The live site can read the students from the portal without the scraping computer. A
  small helper in Chrome (`core/chrome_helper/`) fetches the study plan and the timetable of one student,
  in the browser of the person who has signed in to the portal there, and the page
  `/ops/portal-helper/` hands them to the site. What is done with them is what every scrape does: the same
  functions check and store them. The same helper brings the college's two lists of sections to Sections
  Import. There a list takes the place of a page that was saved by hand: the same preview, the same
  question and the same import. Both are off until `PORTAL_HELPER_USERS` names an account, and that
  account must be a superuser too.
- **Status:** Accepted
- **Date:** 2027-01-02
- **Rationale:** The portal does not let the server in, and only a person can sign in there. Until now
  that took the scraping computer, its copy of the site and two files carried by hand. To keep a portal
  session on the server was the other choice. The session is a credential, and the portal refuses the
  server with it as well. A program on the computer that sends the files by itself would need a key to
  the live site lying on that computer.
- **Consequences:** Neither the site nor the helper sees a password. The helper asks the portal for three
  pages and no others, and takes links, scripts and fields out of them before they leave the browser.
  It answers only these two pages of the site, on the live address and on a copy on one's own computer.
  Nothing is stored online without a backup of last night. Nor once the results of the running term are
  out, until the next term is the planning term: with one term on file a passed course would stay studied
  (ADR-024). They are out when three students have shown one on the portal. One or two may be odd cases:
  they wait, and the others are read.
  The page reads every student of the site, or those of a CSV file that is handed in there: nobody can put
  a file into a folder of the live site, as on the scraping computer. Students whom the site does not have
  yet come from such a file, which says their program and section.
  Each student has the time of the last reading (`Student.portal_read_at`), on both sites. A file made
  from the local copy, and a release seed, never replaces a later one. There is no way from the live site
  to the local copy: after a reading online the local copy is the older one until the students are read
  there as well. A change of the helper needs a higher `version` in its `manifest.json`: the page
  then asks for the new one.

## ADR-042: The department that teaches a course names its teachers, once for every student
- **Decision:** Who may teach a course is one list for the men and one for the women, for every term and
  for the students of every department. The department that teaches the course names them, and the
  letters of the code say which one that is. The other departments see the names and change nothing. Each
  timetable shares its sections out among the people on the list, whether it is of one department or of
  several. A course of another college, such as MATH101, has a list for each department of ours, which
  looks for the teachers of its own students.
- **Status:** Accepted
- **Date:** 2027-01-02
- **Rationale:** The owner decided it. There was a list for each programme, filled in by the department of
  the programme. So the teachers of CS112 stood in the lists of AI, where CS had not put them, and the
  timetable of IS had no teacher for the course although CS knew who teaches it. The other choice was that
  CS names a teacher for each department. CS would then have to divide its people before a class has a
  time. The timetable does that better: it knows when each of them can teach, how many hours they have
  left and what fits the students.
- **Consequences:** The table `course_teachers` (course, side, whose students, teacher, place, most sections)
  takes the place of `course_instructors`. Migration 0117 copies the lists. Where the programmes had
  different teachers for a course, all of them are on its list, each with the smallest number they had.
  Nothing reads the old table any more. It stays as it was for the way back, and goes with a later release.
  A course is known by its code and its name, for some codes are two courses. Small differences of a name
  between the plans do not make two lists. `core/services/course_teachers.py` is the only module that
  touches the table. To name the teachers of a course takes a role over the whole department that teaches
  it, on that side. Who builds a timetable of another department gives its sections only to people on the
  list ("Change teacher"). A finished timetable keeps its teachers (ADR-034).
  The number beside a teacher and the weekly hours hold within one timetable. Two departments that
  build theirs apart do not see that a teacher has a class in the other one at that time.
  Five courses stand in two plans with a small difference in the name: CS424, IS377, MATH243, MGT324 and
  STAT301. They have one list, but a timetable of both plans still makes two courses of each, so the
  number beside a teacher holds there for each of the two. One spelling in the plans would end that.
