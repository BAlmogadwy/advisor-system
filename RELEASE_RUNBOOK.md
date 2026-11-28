# Release Rollback + Backup Runbook

## One-command pre-release snapshot

```powershell
./scripts/pre_release_snapshot.ps1 -Tag "release_candidate"
```

Output example:

```text
SNAPSHOT_OK C:\...\runtime\release_snapshots\release_candidate_YYYYMMDD_HHMMSS
```

This captures:
- `db.sqlite3` (Django auth/session/app state)
- `import_old/database/advisor.db` (advisor data DB, if present)
- `manifest.json`

## Restore from snapshot

```powershell
./scripts/restore_release_snapshot.ps1 -SnapshotDir "C:\...\runtime\release_snapshots\release_candidate_YYYYMMDD_HHMMSS"
```

Output example:

```text
RESTORE_OK C:\...\runtime\release_snapshots\release_candidate_YYYYMMDD_HHMMSS
```

## Release discipline (recommended)
1. Create snapshot.
2. Deploy release.
3. Run smoke checks (`/health`, login, report summary, key exports).
4. If failed, stop app, restore snapshot, rerun smoke checks.

## Academic settings cutover (migration 0082)

1. On the active web instance, sign in and open `/ops/settings/defaults/`. Save the four-value JSON response and pause edits to these settings until the web and worker deployments finish.
2. For the first Render deployment, set `ACADEMIC_DEFAULTS_SEED_JSON` on the web service to that response. On a fresh installation, supply the desired starting terms. For a local or shared-filesystem upgrade, migration 0082 can instead read the existing `SITE_DEFAULTS_PATH` or the project's `site_defaults.json`.
3. The web service applies the migrations. Migration 0082 validates the four values and reads them back before it commits. The new worker's pre-deploy check waits up to ten minutes for the migrations while the previous worker keeps serving. If the check times out, complete the web migration and retry the worker deployment. Compare the new settings endpoint and the worker's `python manage.py shell -c "from core.services.academic_settings import load_defaults; print(load_defaults())"` output with the saved values. The one-time seed variable can then be removed.
4. For a code rollback, export the latest four values from the database-backed endpoint and restore them to each old process's settings file when switching back. Leave migration 0082 applied. If settings change during the rollback, capture the old endpoint's final values and save them through the new settings page on re-upgrade before resuming planner and adviser traffic. The migration runs only once.

## Exam Committee rollback boundary

Before rolling back to code that predates the `EXAM_COMMITTEE` role, deactivate
every account in that group while the current access controls are still running.
Older code treats an unrecognised role as `ADVISOR`, so leaving these accounts
active would remove their exam-only access restriction. Keep them inactive until
the role and its middleware allowlist are restored, then verify their access
before reactivating them. A code-only rollback can leave the additive
`SectionInstructor` table and constraints in place; do not reverse those
migrations or discard imported assignments just to run the previous application.

## Exam timetable background jobs

- **Rollback without a deploy:** set `EXAM_JOBS_ENABLED=false` on the web service
  and restart it. Build, Optimize, Fix and Save then run inside the request as
  they did before ADR-007; the page handles either answer.
- **Changing the `exam_timetable_jobs` table:** while `preDeployCommand` runs
  `migrate`, the previous instance is still serving and may be running a job
  whose progress writer and final save write this table for up to 150 s. Never
  drop or rename one of its columns in the same release that stops using it:
  release the code that no longer reads it first, then drop it in a later one.
  Adding a nullable column is safe in one step.

## Production hosting (OVH VPS) and deploying a release

Since 2026-11-28 production runs on an OVH VPS behind
`https://smartacademicadviser.online/`, not on Render. **A merge to `master`
deploys nothing**: a release is a Docker image built on the VPS and switched in
by hand. `render.yaml` and its validator below are kept only as history.

Layout on the VPS (user `ubuntu`, key-only SSH, passwordless `sudo`): one Docker
Compose project in `~/ovh-migration` with `compose.yaml` plus the overrides
`advisor.production.yaml`, `committee.production.yaml` and
`caddy.production.yaml`. Services: `advisor-web` (gunicorn), `advisor-db`
(PostgreSQL 18), `advisor-retention`, `caddy` (ports 80/443) and the separate
Exam Committee app (`committee-*`), which a planner release never touches.
Runtime settings and feature flags live in `~/ovh-migration/private/*.env` and the
`environment:` block of `advisor.production.yaml` (secrets: never print them).

Before a release, check what production runs (`docker inspect
ovh-migration-advisor-web-1 --format '{{.Config.Image}}'`; the image label
`org.opencontainers.image.revision` is the commit). If it carries commits that are
not in `master`, build the release from `master` **merged with them**, or the
features they provide (for example the student login email provider) break.

1. Locally: `git archive --format=tar -o source.tar <commit> manage.py
   site_defaults.json requirements.txt config core scheduler telegram_gateway
   whatsapp_gateway static policies data/department_courses.csv
   data/department_prerequisites.csv`.
2. On the VPS: make `~/ovh-migration/advisor-<name>-<sha12>.<tag>/context`, copy
   `source.tar` in, `tar -xf source.tar -C context`, copy
   `../advisor/Dockerfile.production` beside it.
3. Build: `sudo docker build -f Dockerfile.production --build-arg
   ADVISOR_REVISION=<sha40> -t ovh-advisor:<name>-<sha40>-<tag> context >
   build.log 2>&1` (static files are collected inside the build).
4. Keep a rollback copy: `cp -p advisor.production.yaml
   private/advisor.production.rollback.<tag>.yaml`, then set
   `advisor-web.image` in `advisor.production.yaml` to the new tag.
5. Switch only the web container: `sudo docker compose -f compose.yaml -f
   advisor.production.yaml -f committee.production.yaml -f caddy.production.yaml
   up -d --no-build --no-deps advisor-web`, wait for `healthy`.
6. Check from outside: `/health/` answers 200 and `/login/` or `/planner/` serve
   the new `global.<hash>.css?v=N`. A release with a migration runs `python
   manage.py migrate` in the new container after a database backup; plan that
   separately.

Rollback: copy the rollback yaml back over `advisor.production.yaml` and repeat
step 5 (the previous image stays on the VPS).

## Production web domains

The Render web service accepts the direct Render hostname plus both custom-domain
forms: `smartacademicadviser.online` and `www.smartacademicadviser.online`.
Keep all three in `DJANGO_ALLOWED_HOSTS` and their HTTPS origins in
`CSRF_TRUSTED_ORIGINS`. These exact values are pinned in `render.yaml` and its
deployment-contract validator so a Blueprint sync cannot restore the old
Render-only configuration. `TELEGRAM_PUBLIC_BASE_URL` intentionally remains the
direct Render origin until Telegram is cut over separately.

## Configure student OTP email with Twilio SendGrid

Student verification email uses SendGrid only. In the Render **web service**:

1. Verify the sender identity in Twilio SendGrid.
2. Set `SENDGRID_API_KEY` and `SENDGRID_FROM_EMAIL` as secret values.
3. Confirm `SENDGRID_FROM_NAME=بوابة الطالب`, then set
   `STUDENT_OTP_SENDGRID_ENABLED=true` and restart the web service.
4. Keep `SENDGRID_TIMEOUT_SECONDS=3`, `STUDENT_OTP_ASYNC_EMAIL=false`, and
   `STUDENT_OTP_RESPONSE_FLOOR_SECONDS=3.5`. Delivery completes synchronously;
   the common response floor reduces the ordinary timing difference between
   registered and unregistered ID responses.
5. With Essentials 50K active, keep `SENDGRID_MAX_SUBMISSIONS=4700` and
   `SENDGRID_SUBMISSION_WINDOW_SECONDS=86400`. This covers up to three requests
   for each of the 1,527 current students plus a small operational reserve. The
   durable allowance is shared by student-login OTPs, WhatsApp link OTPs, and
   manual test messages; submission attempts count before the network call.
   Monitor monthly SendGrid usage before raising it, and update the checked-in
   Render Blueprint and its validator together so the dashboard cannot drift.
6. Run `python manage.py send_test_email --to <operator-controlled-address>`,
   then complete real OTP sign-ins for one `44…@taibahu.edu.sa` student and one
   `tu45/46/47…@taibahu.edu.sa` student. Confirm delivery and successful login
   for both address formats before opening student testing.
7. After those SendGrid checks pass, delete the obsolete Gmail/SMTP variables
   from the existing Render web service: `EMAIL_HOST`, `EMAIL_PORT`,
   `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_TIMEOUT`,
   `EMAIL_BACKEND`, and any old `DEFAULT_FROM_EMAIL`. Render preserves dashboard
   variables omitted from the Blueprint, so this cleanup is manual and must not
   happen before the SendGrid smoke tests succeed.

The daily retention job removes student-login OTP rows 24 hours after they
expire. It reports counts only and never prints student IDs, code hashes,
request-address fingerprints, recipients, or provider receipts.

Do not put the key, sender address, or SendGrid controls on the Telegram worker
or retention cron. The application refuses to start its public production web
process when SendGrid is disabled or either required value is missing. To stop
email safely during an incident, disable the Render web service rather than
enabling Django's console email backend, which could expose OTPs in hosted logs.

## CI required gates
- lint (ruff)
- test (pytest + coverage)
- production deploy preflight (PostgreSQL, migrations, static files, Gunicorn,
  health endpoint, and worker standby)
- security (bandit + pip-audit)

Typecheck (mypy) remains visible but non-blocking while the tracked repository
backlog is reduced. The local commit hook may therefore be skipped with
`SKIP=mypy`; do not suppress the advisory CI job or describe it as clean unless
its report actually has zero errors. Security runs after the lint, advisory
typecheck, test, and production-preflight jobs complete.

## Production-safe timetable delta sync

Never use `loaddata`, `import_release_seed`, `deployment_cutover`, a raw database
copy, or a full seed replacement to synchronize a live production database.
Those paths can erase production-only accounts and runtime state.

The supported workflow is deliberately limited to `academic_year=1448`,
`term=1`, and `source=scraper_timetable`:

1. Freeze separate baseline and target SQLite copies. Neither input may be the
   configured live SQLite database, and neither may have a data-bearing WAL or
   journal sidecar.
2. Export the deterministic restricted-data artifact locally:

   ```powershell
   python manage.py export_timetable_delta <baseline.sqlite3> <target.sqlite3> <delta.json>
   ```

3. Review the SHA-256 sidecar, exclusions, and every operation count. Keep the
   artifact out of Git: it contains student identifiers and timetable links.
4. Immediately before transfer, obtain operator approval for sending that
   restricted artifact to the named production service. Create and verify a
   fresh production logical backup before applying it.
5. Stage the artifact in the production web service without printing its
   contents, then run the default dry-run:

   ```text
   python manage.py import_timetable_delta <delta.json>
   ```

6. Compare the dry-run's artifact SHA, production base-state SHA, and all
   operation counts with the independently reviewed values. Apply only by
   repeating every printed expectation:

   ```text
   python manage.py import_timetable_delta <delta.json> --apply \
     --expect-sha256 <artifact-sha256> \
     --expect-base-state-sha256 <base-state-sha256> \
     --expect-count sections_created=<n> \
     --expect-count sections_updated=<n> \
     --expect-count section_upserts=<n> \
     --expect-count programs_added=<n> \
     --expect-count programs_updated=<n> \
     --expect-count programs_removed=<n> \
     --expect-count meetings_added=<n> \
     --expect-count meetings_updated=<n> \
     --expect-count meetings_removed=<n> \
     --expect-count students_replaced=<n> \
     --expect-count student_term_sections_added=<n> \
     --expect-count student_term_sections_removed=<n>
   ```

The importer takes the shared section-operation guard, a non-blocking PostgreSQL
advisory transaction lock, a bounded write-blocking/read-preserving table-lock
window, and deterministic row locks. Confirm no bulk timetable writer is active
before starting; if a conflicting writer exists, the bounded lock acquisition
fails closed instead of waiting indefinitely. The importer recomputes the
production state under lock, applies everything in one transaction, rebuilds
only derived observed programme memberships, and verifies a zero-pending-operation
target postcondition before commit.

If the shell loses its response after commit, retry the exact same fully pinned
apply command. An exact base can still apply; an exact already-present target
returns `mode=already_applied` with zero writes; every other stale or partial
state fails closed. Never change the original SHA or operation-count expectations
to make a retry pass.

After a successful apply, delete the staged restricted artifact, confirm `/health`
on both production origins, inspect worker/cron health, and record counts only.
Never put student IDs or artifact contents in tickets, logs, commits, or chat.

## Production-safe student delta sync

Publishes the students a local scrape changed (each one's `students` row and its
complete transcript) and nothing else. Accounts, user scopes, timetables, runtime
data and production-only students are never touched, no student is deleted, and
existing course and advisor rows are never changed. See ADR-008.

1. In production (read-only), write the baseline and copy it to the scraping
   machine. It holds student ids and SHA-256 fingerprints only:

   ```text
   python manage.py export_student_baseline <baseline.json>
   ```

2. Locally, if the scrape left advisor names, seed them the way step 6 does:
   back up the database first, then use the terminal or the dashboard button.
   Then freeze a copy of the local database (never the live file; no data-bearing
   WAL or journal) and export:

   ```powershell
   python manage.py export_student_delta <baseline.json> <frozen.sqlite3> <delta.json>
   ```

   It refuses when the core migrations differ, when an in-scope student names an
   advisor id that no advisor row carries, or when nothing changed.
3. Review the printed counts and the SHA-256 sidecar. The artifact holds student
   records: keep it out of Git, obtain operator approval before sending it to
   production, and take a fresh production backup before applying.
4. Dry-run in production and review every count:

   ```text
   python manage.py import_student_delta <delta.json>
   ```

   `students_advisor_without_account` counts touched students whose advisor no
   active account holds: their timetable feedback reaches super admins only.
5. Apply by repeating every printed value:

   ```text
   python manage.py import_student_delta <delta.json> --apply \
     --expect-sha256 <artifact-sha256> \
     --expect-base-state-sha256 <base-state-sha256> \
     --expect-count students_created=<n> \
     --expect-count students_updated=<n> \
     --expect-count student_courses_created=<n> \
     --expect-count student_courses_updated=<n> \
     --expect-count student_courses_deleted=<n> \
     --expect-count courses_created=<n> \
     --expect-count advisors_created=<n> \
     --expect-count students_advisor_changed=<n> \
     --expect-count students_advisor_without_account=<n>
   ```

6. Give the new advisors their sign-ins (the import creates none). Preview first;
   then the operator types the shared first password at a prompt that does not
   echo it (over ssh, use `ssh -t` so the prompt has a terminal):

   ```text
   python manage.py seed_advisors --dry-run
   python manage.py seed_advisors --ask-password
   ```

   Each advisor id that students hold and no ADVISOR account holds (an inactive
   one counts) gets one account, named from the first, second and last name parts
   and held on the profile page until it sets its own password. An id no advisor
   row carries, a row without a usable name and a name two rows share are listed
   with the reason and skipped. Without a terminal `--ask-password` refuses and
   changes nothing.

   The dashboard's Seed Advisors button (Advisor Admin → Advanced) does the same
   from the browser, for a super admin:
   - **Preview seed** shows the dry run and writes nothing.
   - Then type the shared first password twice and press **Seed Advisors**.
   - The page sends back the preview's fingerprint. A seed that would no longer do
     what the preview showed is refused (409), and nothing is written.
   - The button never makes up a password. The typed one must pass the password
     rules before anything is written, and it is never shown, logged or kept.
   - Each new sign-in costs one password hash (about 0.3 s) inside the request,
     so use the terminal for 100 or more new advisors.

Advisors are matched by full name, because each database numbers its own. A name
production does not know gets a new id above every numeric id stored in advisor
rows, students or user scopes, and no account. A stored advisor id changes only
when that student's advisor changes. The local copy is authoritative: a touched
student's advisor becomes the local one even when the student was touched for an
unrelated reason (a new GPA, say), so an advisor reassigned online and not locally
is reverted. Review `students_advisor_changed` before applying. If any touched student changed in production
after the baseline, the import refuses and writes nothing: export a new baseline
and delta. A retry after a lost response returns `mode=already_applied` with zero
writes. Afterwards delete the staged artifact and baseline, confirm `/health/`, and
record counts only.
