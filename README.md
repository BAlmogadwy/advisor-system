# MyUniProject — Academic Advising & Timetabling

Django web app for academic advisors at a Saudi university. Single Django app
(`core/`); SQLite locally, PostgreSQL on Render. The production custom domain is
[smartacademicadviser.online](https://smartacademicadviser.online); the direct
[Render origin](https://advisor-system-v9zs.onrender.com) remains available.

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
Entry: `/`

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

## Key endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Advisor portfolio dashboard |
| GET | `/exam-timetable/` | Exam timetable builder |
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

GitHub runs the tests that a pull request needs, and the whole suite every night and
before a release: "Tests on GitHub" in [RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md).

## Stack

- Django 5.2.20, Bootstrap 5, vanilla JS (no framework)
- OR-Tools (CP-SAT) for the V2 timetable polisher
- openpyxl for styled multi-sheet XLSX exports (with rich-text colouring)
- PostgreSQL on Render via `dj-database-url`
- Pre-commit: ruff and bandit are blocking; mypy is currently advisory while the
  repository-wide typing backlog is reduced, so commits use `SKIP=mypy` and CI
  still publishes the full type-check report.

## Deployment

Auto-deploys from `master` on push to GitHub. Render runs migrations as part
of the build. PostgreSQL on Render's Starter plan. Static files via
WhiteNoise; no S3/GCS yet.

## Design system

Glassmorphic + neumorphic cards on a Deep Navy dark theme. CSS variables in
[static/css/global.css](static/css/global.css). All pages standardised on
the `advisor-block` card pattern. RTL-aware (Arabic + English).

## Security

- The scraper does not hold a portal password. An operator signs in once with
  `manage.py portal_login`; the saved session is reused and is gitignored.
- `.portal_session.json` is a live credential — never copy it to a server. If it
  leaks, sign out of the portal to invalidate it.
- The opt-in unattended path (`PORTAL_UNATTENDED_LOGIN`) fails closed when
  Microsoft requires MFA, CAPTCHA, device approval, or any interactive step.
- Rotate any leaked credentials immediately
- `import_old/config/settings.py` is a historical reference only
- Build endpoint throttled (3/2min in production, 20/2min in dev)
