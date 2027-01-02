# MyUniProject — Academic Advising & Timetabling

Django web app for the students, advisors and departments of a college at a Saudi
university: advising, course planning, class timetables and exam timetables, in English
and Arabic. One main Django app (`core/`); SQLite on the machine you work on, PostgreSQL
in production. The site is <https://smartacademicadviser.online>, on a server of its own
since 2026-11-28 (Render is no longer used).

**Where to read on**

| Document | What it holds |
|---|---|
| [CHANGELOG.md](CHANGELOG.md) | What changed, week by week, in plain words |
| [DECISIONS.md](DECISIONS.md) | Why things are the way they are |
| [RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md) | Releases, backups, messages, roles, limits, tests on GitHub |
| [PROJECT_MEMORY.md](PROJECT_MEMORY.md) | The rules behind the timetable builder |
| [docs/](docs/) | One document for each larger part |

## Run locally

```powershell
cd C:\Users\user\myUniproject
.\.venv\Scripts\Activate.ps1
python manage.py runserver 8001
```

Log in as the `superadmin` superuser (credentials are not stored in the repo —
reset with `python manage.py changepassword superadmin` if needed). Set
`DJANGO_DEBUG=true` for the looser build-throttle and verbose error pages.

## Feature areas

For the durable context from the latest timetable-optimisation work, read
[PROJECT_MEMORY.md](PROJECT_MEMORY.md) before changing the timetable builder.

### 1. Advisor portfolio
Per-advisor roster with focus filters (needs attention, risk, zero hours),
student plan matrix, eligible-course recommendations, and CSV export.
Entry: `/advisor-portfolio/`

### 2. Course recommender
Per-student or batch recommendations, weighted by prerequisite chain depth
and credit-shortfall priority. CLI: `python manage.py recommend_student`,
`python manage.py recommend_batch`.

### 3. Timetable Workspace (V2 optimiser)
Section-planning, board-balance, room assignment, and a 5-stage optimiser
(generate → rank → local search → chain search → CP-SAT polish). Two UI
modes: **Optimise Current** (in-place improvements) and **Full Rebuild** (7
strategies from scratch). Entry: `/timetable-workspace/` (JSON API under
`/ops/tw/`).

Saved draft scenarios can be extended from **Required sections → + Course / section**
in both the main workspace and Split view. Choose an existing course to add more
sections, or enter a new course with credits and capacity, then place its sections
using the usual slot picker. Existing placements stay unchanged. Published
scenarios must be copied to a draft first; active planner jobs block additions.

Generate and Optimise prioritise instructor campus working days, then idle
minutes, while protecting hard student coverage and operational constraints.
Optimise Current cannot add a campus day or idle minutes for any instructor,
including during mandatory repairs; an incompatible repair is rolled back. The classic
policy is controlled by `TIMETABLE_INSTRUCTOR_PRIORITY_ENABLED` (default on).
A teacher's weekly limit of hours is a hard rule of both planners. "Avoid late classes" in the
Generate window is a wish: seats come first, and it is off unless staff tick it.
Scheduler Generate tries three seeds by default and reports confirmed student
seating separately from estimated course clashes. The existing student score
format remains stable.
Classic builds finish with a bounded seat/room recovery pass. It reduces soft
unresolved seats and physical room shortages without sacrificing either outcome
or any teacher's achieved days/gaps. Room checks include undersized assigned rooms.
`TIMETABLE_SECONDARY_RECOVERY_ENABLED=false` disables this pass; its default
search allowance is 45 seconds and 12 recovery iterations, followed by gap
polishing within the remaining budget.
See [real-data validation](docs/TIMETABLE-INSTRUCTOR-PRIORITY-VALIDATION.md)
for measured improvements, student trade-offs and remaining room shortages.
The [secondary recovery validation](docs/TIMETABLE-SECONDARY-RECOVERY-VALIDATION.md)
records the follow-up comparisons and stricter individual instructor guarantees.
The workspace also shows canonical instructor/seat/room quality, coordinates
background jobs with manual editing, and restores the saved schedule after
accepted cooperative cancellation. Menus, tabs, history and sibling-view links
are covered by [UI and browser validation](docs/TIMETABLE-UI-VALIDATION.md).

**Course-tier-aware objective** (flag `TIMETABLE_TIERED_OBJECTIVE_ENABLED`,
default **on** as of 2026-07-16). Not all enrolments rank equally — the optimiser ranks
resolution by course tier, derived from the curriculum:

| Tier | Courses | Policy |
|------|---------|--------|
| **T1** | specialised major courses (in ≤ 2 programme plans) | hard — always seated |
| **T2** | shared foundations (`MATH`/`STAT`, or required by > 2 plans) | tolerate ~3 unresolved per course |
| **T3** | gen-ed & free electives (`ENGL`/`GS`/`GSE`/`FE`) | soft — bounded trade vs schedule quality |

Gaps and gen-ed enrolment trade on one axis rather than strict priority:
`student_cost = real_gap_minutes + TIMETABLE_TIERED_SOFT_GAP_BUDGET *
soft_unresolved` (default 120), so a gen-ed course is seated exactly when it
adds fewer than the budget in gap-minutes. Real student gaps are unbundled from
the same-course spread penalty. The policy applies to **both** the scoring and
the per-student seating order. See
[docs/TIERED-OBJECTIVE-DOR.md](docs/TIERED-OBJECTIVE-DOR.md).

Shadow-test it without persisting anything:

```powershell
python manage.py tiered_objective_report 632 --fast --soft-budget 120
```

### 4. Exam timetable
Day×period scheduler with bucket-day rule, gender-separated room packer,
auto-split for oversized sections, invigilator calculator + balancer, and a
9-sheet styled XLSX export (Schedule, M/F variants, Courses, M/F students,
QA, Rooms, Invigilators). Optional thin-conflict relaxation for tiny
courses. Entry: `/exam-timetable/`

### 5. Eligibility & shortfall analysis
Pre-registration tools: credit-shortfall classifier, elective placeholder
resolver, and a multi-sheet eligibility XLSX export with charts and
blocked-course breakdowns.

### 6. The student's own pages
A student signs in with a code sent by email. Home page with the week and the courses,
course details and plan map, graduation forecast, the AI adviser, feedback on the
expected timetable, and the planner: it starts from what is registered and compares whole
timetables. Entry: `/student/`

### 7. Timetable requests
A student sends a timetable from the planner to their advisor, who registers it in the
university portal and answers each change. This site registers nothing itself. Student:
`/student/requests/`, with everything else they asked for; staff: `/ops/timetable-requests/`, by
student or course by course. `/ops/timetable-demand/` adds the open requests up for whoever is in charge of
programmes: a department's courses, sections and advisors, or the whole college. Its main
numbers open their first page. Switched on with `TIMETABLE_REQUESTS_ENABLED` and
`TIMETABLE_REQUESTS_ACCEPTING`.

### 8. Move students
Opens one section and shows which of its students would gain, not notice, lose, or cannot
move, with the week before and after. It reads the registrar's registrations and only looks.
Entry: `/ops/section-moves/`

### 9. People and roles
One account can hold several roles, each with its own area: the college, departments or
programmes, for men, women or both. The one list of what a role may do is
`core/services/access/catalogue.py`; every address and the ability it needs is in
`core/services/access/routes.py`, and an address that is missing there is refused.

| Role | In short |
|---|---|
| Advisor | Own students only |
| General advisor | Works with the students of the chosen programmes and views their timetables |
| Timetable committee | Builds class timetables and section plans |
| Exam committee | Builds exam timetables and their student lists |
| Training committee | Answers the requests for training letters |
| Head of department | Edits everything in the department |
| Vice Dean for Academic Affairs | Views everything in the chosen area; changes only which student services are on |
| Superuser | Everything, users and settings too |

A class timetable of several departments is a superuser's. With `TIMETABLE_DEPARTMENT_SECTIONS`
(off) whoever has a role in one of its departments sees the whole of it: how many students, never
which ones. The roles that build timetables change that department's sections in it.

Entry: `/user-management/`. Switched on with `ACCESS_ROLES_ENABLED`; how to switch it on or
off is in [RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md), "Roles of the staff accounts".

### 10. Sections of the registrar
The registrar's page or file is uploaded on `/ops/sections-import/`, previewed and stored. It
also says which sections are closed: those are offered to nobody, and whoever is registered in
one keeps it.

### 11. Services of the departments
A head of department switches a service on for the students of the department
(`/ops/extensions/`). Training letters are the first. A student asks for an official letter
(`/student/training/`) and sees it as it will look. The training committee approves with one
press (`/ops/training/`), and the head decides on exceptions. The signed PDF is ready at once, and
whoever receives it checks it at `/check/`. An e-mail can tell the student that there is an answer.
Switched on with `EXTENSIONS_ENABLED`; how is in
[RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md), "Services of the departments". What the next service can
use is in `core/services/extensions/`.

### 12. Students from the portal
`manage.py scrape_students` reads study plans and timetables on a computer where somebody is signed
in to the university portal, and two files bring them to the live site. *Read from the portal*
(`/ops/portal-helper/`) reads them on the live site itself, all of them or those of a CSV file,
through a small helper in that person's own Chrome. The same helper fetches the college's lists of
sections for *Sections Import* (`/ops/sections-import/`). Switched on with `PORTAL_HELPER_USERS`; how is in
[RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md), "Reading the students on the live site".

### 13. Setting up a term, and who teaches
*Term setup* (`/ops/term-setup/`) leads a department through what it decides before a timetable, for the
men or for the women: the courses of the electives, the sections with the most students in each, and the
teachers. At the end it opens the Generate window, filled in. It keeps nothing of its own: the same values
stand in Section Planning (`/section-planning/`), the timetable workspace and the Instructors page
(`/instructor-management/`). The department that teaches a course names its teachers, once for the
students of every department. A timetable that is published, or whose term is running or over while a
later one is planned, keeps its teachers; "Change teacher" in the workspace gives one of its sections
another. Why it is so: ADR-034 to ADR-039 and ADR-042 in [DECISIONS.md](DECISIONS.md).

## Key endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Dashboard: recommendations, reports, advisor administration |
| GET | `/advisor-portfolio/` | Advisor portfolio |
| GET | `/student/` | The student's home page |
| GET | `/planner/` | The staff's planner for one student |
| GET | `/exam-timetable/` | Exam timetable builder |
| GET | `/ops/term-setup/` | Term setup: from the electives to the Generate window |
| GET | `/instructor-management/` | Instructors: who may teach a course, their hours and times |
| GET | `/timetable-workspace/` | Timetable workspace (split view: `/split/`) |
| GET | `/health/` | Liveness probe; also says when the server's caretaker has stopped looking |
| GET | `/recommend/<student_id>/?year=1448&semester=0` | Course recs |
| POST | `/parse-and-classify/` | Parse plan + timetable HTML |

## Management commands

```powershell
python manage.py recommend_student 123456 --year 1448 --semester 0
python manage.py recommend_batch --year 1448 --semester 0 --program CS --section M
python manage.py build_exam_timetable --label "demo" --days W1-Sun ...

# Shadow A/B the tiered objective (read-only — runs inside a rolled-back
# transaction, so no placement is persisted). --soft-budget tunes the
# gen-ed-vs-gap trade.
python manage.py tiered_objective_report 632 635 --fast --format json
python manage.py tiered_objective_report 632 --soft-budget 120

# Instructor idle-gap A/B (asserts the student-facing score is unchanged)
python manage.py instructor_gap_report 632

# Who holds which role; what a change of the switch would do (both only look)
python manage.py access who
python manage.py access plan

# Whose account it is, where that is wrong (only looks without --apply)
python manage.py access link USERNAME ADVISOR_NUMBER

# The elective lists of a term, from the live site to the local copy ("take" only looks without --apply)
python manage.py term_electives export --year 1448 --term 2 > electives.json
python manage.py term_electives take electives.json

# Finished timetables whose teachers are not settled yet (only looks without --apply)
python manage.py keep_timetable_teachers

# Advisors and teachers that are not on the list of people yet (only looks without --apply)
python manage.py people_convert
```

## Tests

```powershell
python -m scripts.ci_select_tests --base origin/master  # which tests your branch needs, and why
python -m pytest -q                                  # the whole suite: more than an hour on one machine
python -m pytest tests/test_tiered_objective.py      # tiered objective + tier-aware seating
python -m pytest tests/test_course_tier.py           # course-tier classifier
python -m pytest tests/test_exam_room_assignment.py  # exam room packer
python -m pytest tests/test_exam_timetable.py        # exam scheduler core
```

The tiered objective is **on by default**. The legacy path stays reachable with
`TIMETABLE_TIERED_OBJECTIVE_ENABLED=false`, and the suite still asserts flag-off
**byte-parity** — that path must be identical to pre-feature.

A page test in `tests/frontend/` takes its `assert` from `./page-assert.cjs`: for the `deepEqual`
of Node two different buttons of a page are the same.

GitHub runs the tests that a pull request needs, and the whole suite every night and
before a release: "Tests on GitHub" in [RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md).

## Stack

- Django 5.2.20, Bootstrap 5, vanilla JS (no framework)
- OR-Tools (CP-SAT) for the V2 timetable polisher
- openpyxl for styled multi-sheet XLSX exports (with rich-text colouring)
- Python 3.11; PostgreSQL via `dj-database-url`, SQLite on the machine you work on
- Pre-commit: ruff and bandit are blocking. mypy still finds old errors, so commits use
  `SKIP=mypy`, and GitHub checks that a pull request adds no new ones.

## Deployment

A merge into `master` deploys nothing. One release every evening takes everything that
is finished, on the owner's yes: "The release tool" in [RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md). Static files via WhiteNoise. The documents are no
part of the site, so a change to them needs no release.

The programs in `ops/` look after production: a proven backup every night, a look every five
minutes, and a message when something is wrong ("Backups and messages" in the runbook).

## Design system

Every page is built from one set of parts, in English and Arabic, light and dark: a white working
surface, thin lines in place of cards, and one green for the main action and what is chosen. Read
[docs/DESIGN-GUIDE.md](docs/DESIGN-GUIDE.md) before you make or change a page. The parts and the
names of the colours are in [static/css/global.css](static/css/global.css).

**A student's week is drawn in one place.** `static/js/plan-week.js` draws it and
`static/css/plan-week.css` says what it looks like, on every page that shows one and in the
picture for Telegram. Change it there and it changes everywhere. A page that needs a week
includes `core/templates/core/partials/week_files.html` and has no rules of its own for it;
`tests/test_plan_week_guard.py` refuses a second drawing. The boards of the timetable
workspace and the exam timetable are something else and have their own.

## Security

- The scraper does not hold a portal password. An operator signs in once with
  `manage.py portal_login`; the saved session is reused and is gitignored.
- `.portal_session.json` is a live credential — never copy it to a server. If it
  leaks, sign out of the portal to invalidate it.
- The Chrome helper (`core/chrome_helper/`) works in the browser of the person who signed in. It sees
  no password, asks the portal for two pages only and answers no site but this one.
- The opt-in unattended path (`PORTAL_UNATTENDED_LOGIN`) fails closed when
  Microsoft requires MFA, CAPTCHA, device approval, or any interactive step.
- Rotate any leaked credentials immediately
- Build endpoint throttled (3/2min in production, 20/2min in dev)
