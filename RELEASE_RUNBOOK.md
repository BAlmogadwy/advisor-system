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

## Changing the term

The steps, their order and the way back are in [docs/CHANGE-OF-TERM.md](docs/CHANGE-OF-TERM.md).
A program from before migration `0100` can run only while one term is on file.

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
deploys nothing.** A release is a Docker image built on the VPS from the tip of
`master` and switched in by hand, only on the owner's yes. `render.yaml` and its
validator are kept as history. Other sections that name Render predate the
move: on the VPS the "web service" is `advisor-web`, and its settings live in
the files listed under "Layout on the VPS". In the commands below, `<...>` is a
placeholder: fill it in before running the command.

### Layout on the VPS

- One Docker Compose project in `~/ovh-migration`. SSH in as `ubuntu` with the
  deploy key only, and pass `-o BatchMode=yes` so that `ssh` never asks for the
  server's password. `docker` needs `sudo`. Below, `ssh <vps>` stands for that
  command.
- Services: `advisor-web` (gunicorn), `advisor-db` (PostgreSQL 18),
  `advisor-retention`, `caddy` (ports 80/443) and the Exam Committee app
  (`committee-*`). A release recreates `advisor-web` only. **Never touch the
  committee app**: its services, files and images.
- Settings and feature flags come from `private/*.env` and the `environment:`
  block of `advisor.production.yaml`. These hold secrets: never print them or
  the rendered compose config, and grep a flag by its name only. A flag change
  (on the owner's yes) is: back up the env file, append the line, then run the
  four-file `up` below. To take a flag out again, delete its own line. The kept copy
  is right only as long as nobody has changed the file since.
- **Switched on by hand on 2 January 2027**: the portal buttons for one account
  (`PORTAL_HELPER_USERS`), the training letters (`EXTENSIONS_ENABLED` and `PUBLIC_SITE_URL`) and
  their e-mails (`EXTENSIONS_EMAILS_A_DAY=60`). The roles, the timetable requests and the switches
  of the planner for several departments are on since December. The Telegram adviser is off.
- The app connects to the `advisor_ovh` database as `advisor_runtime`, which
  reads and writes rows but cannot create or alter tables. `advisor_owner` owns
  the database and its tables.
- Each release has a directory `advisor-master-<sha12>.<TAG>/` (its
  `source.tar`, `context/`, `Dockerfile.production`, `build.log`, scripts and
  their output) and an image `ovh-advisor:master-<sha40>-<TAG>`: for A1209,
  `advisor-master-3b06326d2536.A1209/`. `TAG` is a letter plus the month and
  day, and each one is used once. Backups and rollback files sit in `private/`.

### Every `up` takes the four compose files

`.env` sets no `COMPOSE_FILE`, so a plain `docker compose up` resolves
`advisor-web` to `ovh-advisor:staging` **without** the production env files.
Every `up` passes all four files:

```sh
cd ~/ovh-migration
sudo docker compose -f compose.yaml -f advisor.production.yaml \
  -f committee.production.yaml -f caddy.production.yaml \
  up -d --no-build --no-deps --wait --wait-timeout 240 advisor-web
```

`--wait` returns once the healthcheck (`/health/`) passes, and fails after
240 s. `ps` and `exec` work with a plain `docker compose`: they find the running
container.

### The release tool

All finished updates go live together, once every evening; only an urgent repair goes at once.
One session releases for all. Since 2026-12-26 one tool makes the release. It is not in this
repository: it is on the owner's computer, in `myUniproject-tools/releases/tool/`, and its
`README.md` is the full instruction. From Git Bash:

- `bash release.sh prepare <TAG>`, by day: the scripts, the full test, the image, every check and
  the rehearsal on a copy. It never touches the live site.
- `bash release.sh go <TAG> "<the owner's words>"`, in the evening, only on the owner's yes for
  this very release. It ends with `is live and finished` and writes `OVER.txt`, the mark that
  others may merge and release again.
- `bash release.sh again <TAG>` after a lost connection. **Never start `go` twice.** `again` does not
  repeat the look from outside: compare the served files and pages by hand then.

Before `prepare`, write one check of what is new (`new_check.py`) and what it says on the release
that is online (`new_says.txt`). A change of the database also needs `old_writes.py`: what the
release that is online writes on the changed database. The tool decides whether a change is small; small shortens only
the rehearsal. The tool refuses other packages and another `Dockerfile.production`; new settings in
the env files are not its work either. For those, make the scripts by hand from `masters/`.
**A trial copies only some settings**: those that begin with `TIMETABLE_`, `PLANNER_` or `STUDENT_OTP_`,
and the others that its lists name. Whoever switches on a new one of another name online adds it to the
lists in `rehearse.sh`, `early_ask.sh`, `copy_plan.sh` and `on_a_copy.sh`; otherwise the next version is
tried without it. Real students stand on such a copy, so it has a closed network and a
made-up mail key.

Several finished pull requests can go out with **one** full test: join them into one commit, test that
commit on GitHub, and merge them afterwards. The test counts when the files of `master` are then exactly
those of the tested commit.

What the tool does is described below, also for a release by hand. The tool's own scripts carry no
tag in their names (`prod_deploy.sh`); older ones do (`prod_deploy_<tag>.sh`).

- **Local half**, from Git Bash:
  `bash prod_deploy_<tag>.sh <sha40> <TAG> <running-image>`. It checks that
  the login page serves the `global.css` `?v=` of the release now running,
  that `origin/master` is `<sha40>` (the tool may name a newer `master`: what was merged after
  `prepare` waits for the next evening), that the health page says that the caretaker
  looks, and that the whole suite passed for the commit
  (`scripts/ci_full_run.py`, see "Tests on GitHub" below). It then `git archive`s
  that commit to `source.tar`, copies it into the new release directory, and starts
  the server half there. Last, it checks the site from outside.
- **The server half runs by itself on the server** since 25 December, and the local
  half only follows it. When the connection is lost, follow it again and **never
  start it twice**:
  `bash run_on_server.sh advisor-master-<sha12>.<TAG> again release_<TAG>.out`.
- **Server half**, `prod_release_<tag>.sh`: the steps under "What the server
  half does". Every failure before the switch prints `ABORT: ...` and leaves
  production as it was.

The tool fills these scripts in from its `masters/`: the release's expected `?v=` numbers, migration
plan and checks. When a change takes away on purpose what a check looks for, change that line in
`masters/`, never in the copy for one release.

**Strip carriage returns before `ssh ... sh -s`.** A script saved on Windows
has CRLF line ends, and the server's `sh` stops at once
(`set: Illegal option -`); Git Bash's `bash` fails on them too. For each script:

```sh
tr -d '\r' < prod_release_<tag>.sh > tmp.sh && mv tmp.sh prod_release_<tag>.sh
grep -c $'\r' prod_release_<tag>.sh            # must print 0
ssh <vps> 'sh -n -s' < prod_release_<tag>.sh   # parses only, runs nothing
```

### Before the release

1. The commit is the tip of `master`, or was it at `prepare`, and the owner said yes to deploying it.
   **The whole suite passed for exactly this commit.** The tests of a pull
   request are not enough ("Tests on GitHub" below), and a merge starts none:

   ```sh
   gh workflow run ci.yml --ref master           # about 20 minutes
   python -m scripts.ci_full_run <sha40>         # must say YES
   ```
2. **Rehearse it**: `release.sh prepare` builds the image beside the running site and tries it on
   a copy of the newest backup: the migrations while people work, the changed pages, the way
   back. Nothing of it reaches the live database.
   Every new check has to be seen failing first, on the running release or on a broken copy.
   The newest proven backup has to be less than 20 hours old when the release starts:
   `sudo systemctl start advisor-backup.service` makes one. Keep away from 02:00 and 06:00
   in Madinah, when the backup and the clean-up run.
3. Run the read-only preflight: `ssh <vps> sh -s < preflight_<tag>.sh`. It
   shows the running image with its restarts and health, and **the number of
   `docker build` processes, which must be 0** (`pgrep -fc 'docker build'`).
   It also shows the disk and free memory, the newest release directories,
   that this TAG's backup and rollback yaml do not exist yet, and that the
   previous release's `Dockerfile.production` does. Other operators and Claude
   sessions deploy to the same box: tell them before you start, and wait while
   one of their builds or deploys runs.
4. Note the running image: it is the third argument, the running-image guard.
   The preflight prints it (`running ...`). On the VPS:

   ```sh
   cd ~/ovh-migration
   sudo docker inspect "$(sudo docker compose ps -q advisor-web)" \
     --format '{{.Config.Image}}'
   ```

5. Run `release.sh go`, which starts the local half:
   `bash prod_deploy_<tag>.sh <sha40> <TAG> <running-image>`.

### What the server half does

The script works in `~/ovh-migration` with these names, which the commands
below use:

```sh
cd ~/ovh-migration
F="-f compose.yaml -f advisor.production.yaml -f committee.production.yaml -f caddy.production.yaml"
REL=advisor-master-<sha12>.<TAG>
IMG=ovh-advisor:master-<sha40>-<TAG>
```

1. **Guards.** `$REL/source.tar` exists, and this TAG's backup and rollback
   yaml do not. No `docker build` is running. **The running image is
   `<running-image>`**, so no other deploy happened in between, and the four
   files resolve to that same image. (The script reads `config --format json`
   through `python3` and prints only the image, plus any entrypoint or command
   override: never the whole config.) An existing `$IMG` is reused only if its
   revision label is `<sha40>`.
2. **Backup.** The database container supplies the password, so none is typed.
   Keep the single quotes: `$POSTGRES_PASSWORD` must expand inside the
   container, not on the host.

   ```sh
   DUMP=private/advisor-before-<TAG>.pgdump
   sudo docker exec ovh-migration-advisor-db-1 sh -c \
     'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -w -h 127.0.0.1 -U postgres -d advisor_ovh -Fc' \
     > "$DUMP"
   chmod 600 "$DUMP"
   sudo docker exec -i ovh-migration-advisor-db-1 pg_restore -l < "$DUMP" \
     | grep -c 'TABLE DATA'
   ```

   The count must reach the number of tables, or the release stops. It is 96
   with migrations 0110 and 0112 (94 before them): raise it when a migration adds a table.
3. **Context.** Only what `Dockerfile.production` copies is unpacked from
   `source.tar` into `$REL/context`: `manage.py site_defaults.json
   requirements.txt config core scheduler telegram_gateway whatsapp_gateway
   static policies data/department_courses.csv
   data/department_prerequisites.csv`. Release-specific greps then prove that
   the context holds the change: template `?v=` numbers, new ids, routes and
   functions.
4. **Dockerfile.** `Dockerfile.production` is not in the repository. The script
   copies it, with `sudo cp`, from the newest earlier release directory
   (`ls -1dt advisor-master-*`). Its start command must carry the same gunicorn
   flags as the `web:` line of the `Procfile` (16 threads since F1223).
5. **Build**, with the commit as the image's revision label:

   ```sh
   sudo docker build --network host -f "$REL/Dockerfile.production" \
     --build-arg ADVISOR_REVISION=<sha40> -t "$IMG" "$REL/context" \
     > "$REL/build.log" 2>&1
   ```

   `ARG ADVISOR_REVISION` sits above every `RUN`, so each build downloads the
   apt, pip and Playwright packages again. `--network host` lets it use the
   host's IPv6: on 2026-12-02, IPv4 to `deb.debian.org` timed out half the
   time. The script then checks that the image's
   `org.opencontainers.image.revision` label is `<sha40>`.
6. **Rollback yaml, then the image line.** `sudo cp -p advisor.production.yaml
   private/advisor.production.rollback.<TAG>.yaml`, then `sed` the image line
   to `$IMG` and check that the four files now resolve to it. The old container
   still serves. Until the switch, any exit (an error, `HUP`, `INT` or `TERM`)
   copies the rollback yaml back, and `trap '' PIPE` keeps a dropped `ssh` from
   killing the script.
7. **Migration plan.** `migrate --plan`, in a one-off `advisor-web` container
   of the new image, must list exactly the release's migrations, or say "No
   planned migration operations" for a release without any. Anything else stops
   here, with nothing applied.
8. **Migrations**, for a release that has them: as `advisor_owner`, **before
   the switch** (next section).
9. **Smoke.** A release-specific check in a one-off container of the new image,
   as the runtime role, inside a read-only transaction that is rolled back. The
   changed templates compile, the changed pages render 200 in English and
   Arabic with their new `?v=` numbers and ids, and the new code runs on
   production data. It prints counts and ids only, never anything about a
   person, and must print `SMOKE ok`. It needs 800 MB of free memory.
10. **Switch** with the four-file `up --wait`. If the new container does not
    become healthy, the script copies the rollback yaml back, runs the same `up`
    again and stops.
11. **Verify**: see "After the release".

If a run stops before the switch, run `ssh <vps> 'sh -s' < clear_attempt.sh` in that TAG's folder:
it keeps the dump under another name and removes the copy of the image line. Then move `release_<TAG>.out` away here and start `go` again. A built
image is reused.

### Migrations: as `advisor_owner`, before the switch

`advisor_runtime` has no CREATE on schema `public`, so schema migrations run
through compose's own `advisor-admin` service (profile `maintenance`: the
owner's `DATABASE_URL` and the base env only). A release-local override points
it at the new image:

```sh
# F, REL and IMG as set under "What the server half does"
printf 'services:\n  advisor-admin:\n    image: %s\n' "$IMG" > "$REL/admin.override.yaml"
sudo docker compose $F -f "$REL/admin.override.yaml" --profile maintenance \
  run --rm --no-deps -T advisor-admin python manage.py migrate --noinput < /dev/null
```

Before `migrate`, the script reads the resolved `advisor-admin` config with
`python3` and prints **only** the image and the database user, which must be
`$IMG` and `advisor_owner`: the rendered config holds every secret. Migrating
before the switch keeps the old release serving. An additive change (a new
table, a new nullable column) leaves it untouched, and a failed `migrate` stops
the release with production unchanged. Never drop or rename a column in the
release that stops reading it.

**Trap: AddField drops the database default.** On PostgreSQL, Django's
`AddField` with a `default` fills the existing rows, then DROPS the column's
database default. Code that inserts the model without the new field then fails
NOT NULL: the old release between `migrate` and the switch, and any code
rollback. Migration 0090 (A1203) hit this, because a student's first OTP sign-in
creates a `core_user_scope` row. Right after `migrate`, A1203 ran this as
`advisor_owner` through `advisor-admin`, and checked `information_schema.columns`
for `NO` / `false`:

```sql
ALTER TABLE core_user_scope ALTER COLUMN password_change_required SET DEFAULT false
```

Production keeps that default on purpose: a fresh `migrate` would not create it,
and Django does not compare defaults. The next NOT NULL `AddField` on a model
that old code inserts needs the same step, or `db_default` on the field.

### After the release

The script pair prints all of these, and each must hold:

- `advisor-web` runs `$IMG`, **healthy**, with **0 restarts**, and every
  container is up (8 today):

  ```sh
  id=$(sudo docker compose ps -q advisor-web)
  sudo docker inspect "$id" \
    --format '{{.Config.Image}} restarts={{.RestartCount}} health={{.State.Health.Status}}'
  sudo docker compose ps --format '{{.Service}} {{.State}} {{.Status}}'
  ```

- **0 error lines** in the new container's log:
  `sudo docker logs --since 10m "$id" 2>&1 | grep -ci 'error\|traceback\|exception'`.
  The log has no access lines, so a grep for 5xx proves nothing: check from
  outside.
- The **revision label** is the commit:
  `sudo docker inspect "$id" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'`.
- The template `?v=` numbers inside the container are the release's, and
  `python manage.py showmigrations core` ends with the expected migration.
- From outside: `/health/` and `/login/` answer 200, signed-in pages answer 302
  to the login page, and a new route answers 302 signed out (an unknown path is
  404). The login page's `global.<hash>.css?v=N` stays exactly the same when the
  release leaves `global.css` alone. When the release changes `global.css`, the
  hash moves, and `?v=N` moves only if the release bumps it in `base.html`
  (N1210 and S1210 kept `?v=169`). Each changed static file is
  served exactly as committed: the md5 of the served file matches the one in
  `source.tar`, with CRs and `url()` lines left out, because the static manifest
  rewrites `url()`.
- Shortly after, the read-only `postcheck_<tag>.sh` shows that all this still
  holds (healthy, 0 restarts, 0 error lines, the release's own failure lines at
  0), and the disk use.

Then copy the scripts, their outputs and the deploy log into the release
directory (`release.sh go` puts them into its `kept/`). W1226's server half took 30 minutes,
nearly all of it checks beside the running site. The rehearsal before it comes on top.

### Rollback

Code only, back to the image that ran before this release: the
`<running-image>` it was given, which its log prints as `current`. First check,
on the VPS, that this image still exists: the command below must print the
previous commit. A rollback yaml older than the last prune can point at a
deleted image: rebuild that commit under the same name first.

```sh
cd ~/ovh-migration
sudo docker image inspect <previous-image> \
  --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
```

The rollback itself is the yaml kept in step 6, copied back, and the four-file
`up`:

```sh
sudo cp -p private/advisor.production.rollback.<TAG>.yaml advisor.production.yaml
sudo docker compose -f compose.yaml -f advisor.production.yaml \
  -f committee.production.yaml -f caddy.production.yaml \
  up -d --no-build --no-deps --wait --wait-timeout 240 advisor-web
```

Then run the checks in "After the release": the revision label is now the
previous commit. Migrations stay applied, and the previous release ignores an
additive change, provided the AddField trap above was handled. Restoring the
database from `private/advisor-before-<TAG>.pgdump` throws away every write
since the dump: it is a separate step that needs the owner's yes.

### Roles of the staff accounts

With `ACCESS_ROLES_ENABLED=true` the roles given on the People pages decide what
a staff account opens and saves; without it the older user groups do, exactly as
before. One command prepares each direction. It runs in the web container, and
`plan`, `who` and `old-groups` without `--apply` only show:

```sh
sudo docker compose exec -T advisor-web python manage.py access plan
sudo docker compose exec -T advisor-web python manage.py access convert
```

- **Each time the roles are switched on**, run `access convert` with the new
  release already running and the switch still off, then switch on. Do it again
  when they were on before and an older release ran in between. It gives a role
  to the accounts that never held one, by their older group, and leaves the
  others as they are; a line that `asks` needs a role given by hand. It also
  reads again whom each saved exam timetable covers, which older code does not
  keep: `access exam-areas` does that part alone.
- **Each time they are switched off**, or before a rollback to a release without
  them, run `access old-groups`, read the list, then `access old-groups --apply`:
  no account keeps an older group wider than its present roles.
- **After `import_release_seed`** nobody holds a role: the import empties these
  tables, and the roles are not in its file. Keep the list of `access who`
  from before it and run `access convert`. The older groups it reads are those
  of the database the file was made from, so compare `access who` with the kept
  list: add what is missing and take away what was not there.
- **Nobody can manage the roles any more?** `access restore-superuser USERNAME`.
- **An account is linked to the wrong advisor?** No page takes an advisor's account away
  from them (ADR-033). `access link USERNAME NUMBER`, or `none` for no advisor, says what
  it would change; with `--apply` it does. With the number that the account has already, it
  gives back a missing role Advisor.

### Timetables that keep their teachers

A timetable that is published, or of a term before the planning term that runs or is
over, keeps the teachers it has (ADR-034). Timetables from before migration 0109 get
that from one command, in the web container of the new release. Without `--apply` it
only says what it would do:

```sh
sudo docker compose exec -T advisor-web python manage.py keep_timetable_teachers
```

- **Once after migration 0109**, and **again when an older release ran in between**:
  older code publishes, copies and names teachers without it. A further run says
  `Nothing to do.`
- **Look at the sections it lists.** The list of teachers may have changed since such a
  timetable was finished, and it followed that list until now. What was stored for it
  then stays. A section is listed when its teacher is not the one the pages show now, or
  when its classes say somebody else: `CS101::NAME S1: Dr A (the pages showed Dr B)`. Where
  the other one is right, change that section after `--apply`, in the timetable itself.
- **Its output names staff.** Send it to a file that only you can read, and delete it
  afterwards.
- **Right after the release**, before anybody changes something on the Instructors page, in
  step 4 of Term setup or the terms: then it happens by itself, and without a list.
- **After `import_release_seed`** there is nothing to do: that import leaves no
  timetables behind.

### The elective lists and the section limits of men and women

Migrations 0110 to 0113 give men and women elective lists (ADR-035) and section limits (ADR-036)
of their own. Each side starts with what there was, so nobody sees a change on the day of the
release.

- **After a way back** the older program shows the lists and limits of the day of the release. What
  was saved since stays on file and is there again with the newer program. What is saved in the
  **older** one is not taken over: save it again after going forward. The audit log names every
  limit that was changed (`section_planning.limit_change`).
- **A release seed taken in by the older program** empties the new tables: the import clears every
  table, and an older seed has nothing for these two. After going forward both sides have no
  electives and no limits until they are filled again: the lists in the window or from a file
  (`manage.py term_electives`), the limits on Section Planning.
- **The lists from here to the local copy**: `manage.py term_electives`
  ([the change of term](docs/CHANGE-OF-TERM.md#step-1-the-next-term-is-planned), step 1.3).

### One list of teachers for each course

Migrations 0116 and 0117 give each course one list of teachers for the men and one for the women
(ADR-042). They are made from the lists of the programmes, which stay as they are.

- **Before them**, in the web container of the release that is still running:
  `manage.py keep_timetable_teachers` has to say `Nothing to do.` If it names a timetable, settle that
  first ([as above](#timetables-that-keep-their-teachers)). Otherwise the new lists decide about what is
  still open in it.
- **Where two programmes had different teachers for a course**, all of them are on its list now. Tell the
  department that teaches it: it takes off whom it does not want there.
- **After a way back** the older program goes by the lists of the programmes as they were on the day of
  the release. What was saved since stays on file and is there again with the newer program. What is
  saved in the **older** one is not taken over: save it again after going forward. The audit log names
  every list that was changed (`course_instructor_set`).
- **While the older program runs, join no two teachers** (*People and Roles*). It does not know the new
  lists, and the database refuses to delete somebody who stands there.
- **A release seed taken in by the older program** empties the new table: the import clears every table,
  and an older seed has nothing for this one. After going forward nobody is named for any course until
  the departments have done it again.

### The list of people

Every advisor and every teacher has one person on the list, with the account that is
linked to the advisor (ADR-010). Rows older than the list get their person from one
command. It runs in the web container of the new release, and without `--apply` it
only looks:

```sh
sudo docker compose exec -T advisor-web python manage.py people_convert
```

- **Once after migrations 0096 and 0097**, and **again when an older release ran in
  between**: older code does not know the list. A further run changes nothing.
- **Its output names staff.** Send it to a file that only you can read, and delete
  the file afterwards.
- **`ASK`** lines: somebody has this name already, and something does not fit. Each
  needs an answer, `--same NAME` or `--another NAME`, or `--apply` refuses. In doubt
  answer `--another`: a superuser can join two entries on the People page at any time,
  while two people who were joined have to be taken apart by hand.
- `LEFT OUT`, `ONE NAME, OR NEARLY` and `NOBODY'S ACCOUNT` need no answer. They are worth
  a look.
- `A DEPUTY'S ACCOUNT?` is linked to an advisor while somebody else has it, which is right
  for a deputy. Where an older release gave the advisor this account, take the link away
  and set it again: `access link USERNAME none --apply`, then the same with the number.
- `NOT LINKED TO THE NUMBER` is an advisor's own account that does not show their students.
  Link it on the People page, or with `access link`. Where an older release linked another
  account in its place, give this one the link and take it away again with that command: the
  advisor then has the first account of the number that is nobody's. Look which one that is:
  where it is a deputy's, do with it what the line above says.
- It writes `people`, `person_names` and the column `person_id` of the advisors and
  the teachers. It stops, and undoes everything, before any other statement.
- **After `import_release_seed`** the list is empty, because it is not in that file:
  run the command again, with the same answers. What was joined or taken apart on the
  People page is lost with it, so repeat that as well.
- **Way back:** code only. An older release ignores the two tables and the column.

When a superuser joins two teachers on production's People page, their name inside the
timetables changes with them. Make the same repair in the usual local database: the next
timetable update from there would bring the old name back.

### Services of the departments

Training letters are the first of them (ADR-030). They are on since 2 January 2027, with the e-mails about
answers. Two lines switch them on for the site:

```
EXTENSIONS_ENABLED=true
PUBLIC_SITE_URL=https://<the public address>
```

- **Both lines together.** The address is printed on every letter, with the QR of its check page.
  Without the second line it is the address at which the letter was approved.
- **The roles have to be on.** Without them only a superuser reaches the department's side.
- **That alone changes nothing for a student.** Every department starts switched off. Its head opens
  *Student services*, fills in the settings with a signature and a stamp, and switches it on.
- **`EXTENSIONS_EMAILS_A_DAY=60` is a third line, and the site can do without it.** With it an e-mail tells a
  student that there is an answer, at most that many in 24 hours, and never more than 100. They
  leave by the mail service of the sign-in codes and come out of its 300 a day, so the codes have
  that much less on a day with many answers. Without the line, or with 0, nobody gets one: the
  answer stands on the student's page and on their home page. What finds no room, or is refused by
  the service, goes with the next answer, or when the department opens its list. Where the service
  gave no reply, the e-mail may have arrived and is not sent again. It needs the second line, for
  the link: **without the address the site does not start**, so take this line out before that one.
- **Taking the first line out** stops new requests in every department. Letters that are out can
  still be checked: `/check/` stays as long as there is one.
- **A rollback to a release before migration 0106** takes the check page away, so a company that
  scans a letter finds nothing. Go back that far only when no letter is out, or repair forward.
  Before it, end every *Training committee* role on the page of accounts: the older release does not
  know this role, and its list of accounts fails as soon as it shows somebody who holds it. The own
  page of an account that ever held it still fails there, until the site goes forward again.
  Only a release without #509 is like that. A later one copes with a role it does not know: the
  role gives nothing there, the pages of the accounts show the name it is stored by, and it stays
  on the account whatever is changed beside it.
- **A letter that was only a test** is withdrawn on its page, never deleted.
- **`import_release_seed` refuses a database that holds anything of these services**: a letter, a
  request, a signature, a paper or the settings of a department. Publish with the student delta.

### Reading the students on the live site

*Read from the portal* (`/ops/portal-helper/`, ADR-041) is off until the settings name an account: nobody
finds the page or its entry in the menu. On the live site it is on for one account since 2 January 2027.
One line switches it on, for the accounts it names and nobody else:

```
PORTAL_HELPER_USERS=<user name>
```

- **Only for superusers**, with commas between the names. On another account the line does nothing.
- **The same line puts *Fetch both lists* on Sections Import** (`/ops/sections-import/`). It brings the
  college's lists of sections, for men and for women, in the place of two saved pages. Nothing else is
  different there: the preview, the question before storing, and the backup of last night that it needs.
- **The page says what is missing**: the helper in this Chrome and how to add it, the sign-in at the
  portal, and the next term where it is not the planning term yet.
- **The students of a CSV file** are read on the same page, without the others: what the file needs is in
  [the scraper's guide](docs/STUDENT-SCRAPER-OPERATIONS.md#the-students-of-a-file). The page adds students
  whom the site does not have yet only from a file.
- **Before students are read**, the planning term has to be the next one if results of the running
  term are out ([the change of term](docs/CHANGE-OF-TERM.md#before-step-1)), and there has to be a backup of
  last night. The page stores nothing without them.
- **While it reads, leave the site as it is**: no release, and no import of students or sections. After
  a release in the middle it goes on with who is left.
- **Afterwards the local copy is the older one.** Files made from it leave out who was read later on the
  live site. Read the students there too before the local copy is worked with.
- **New advisors** need their sign-ins as after a student delta: the page says how many there are and
  leads to Advisor Admin.
- **Taking the line out** switches it off again. What was read stays.
- **A rollback to a release before migration 0114** leaves the new tables and the new column where they
  are. The older program does not know who was read later on the live site, so make no file with it. If
  the page was used before, empty `portal_readings` and `portal_results` first: the older program cannot
  delete a student who stands there. They hold how far the last reading came and who has shown a result
  already, and the next reading fills them again. The list of a file (`portal_file_readings`, migration
  0118) is in nobody's way.
- **`import_release_seed` refuses** when a student was read on the live site later than in the seed.

### Disk and pruning

Each release adds an image (a build added about 3.8 GB on 2026-12-03). The
preflight shows `df -h /`, and the caretaker writes from 85% on. Then, and on the
owner's yes, remove old release images (`ovh-advisor:master-*`) by name:

```sh
sudo docker images ovh-advisor --format '{{.Tag}} {{.CreatedSince}} {{.Size}}'
sudo docker rmi ovh-advisor:master-<sha40>-<old-TAG> ...
```

Keep the running image and the two releases before it (the rollback targets).
Leave every other image alone: `ovh-advisor:production-profile`,
`ovh-advisor:staging` (which `advisor-retention` runs), the other `ovh-advisor`
tags and the committee app's images. A plain `docker rmi` refuses an image that
a container uses. Never run `docker system prune`, `docker image prune` or
`docker builder prune`: the committee app shares the daemon and the build cache.
On 2026-12-26, removing nine old images took the disk from 84% to 69%.

## Backups and messages

`ops/` holds three small programs that look after production. They are no part of the site's
image, so a release changes nothing about them. A service outside looks at the site as well.

| Where | What it does | When |
|---|---|---|
| The server | `caretaker.py backup` copies the database, restores the copy into an empty one of the same version and compares the rows of every table. Only a copy that came back whole counts as a backup. | 02:00 in Madinah, `advisor-backup.timer` |
| The server | `caretaker.py watch` looks at the website, its certificate, the containers, the disk, the backups, the timetable jobs, the sign-in emails and the error lines. | Every five minutes, `advisor-watch.timer` |
| The owner's computer | `fetch_backups.py` fetches the new backups and compares their SHA-256. | 02:30, Windows task `Advisor backups` |
| UptimeRobot, in the owner's account there | Two checks read the site's health page from outside, for the case that the server is gone: `Smart Academic Adviser: the site` has to find `"status": "ok"`, `Smart Academic Adviser: its caretaker` has to find `"caretaker": "ok"`. It sends an email when a check fails, and one when it is well again. | Every five minutes; the caretaker's every 30 |
| GitHub | `site_check.py website` looks at the website from outside as well. A red run is an email to the owner. | A few times a day (below), `.github/workflows/website.yml` |
| GitHub | `site_check.py warnings` looks for what can wait for a day: a certificate that was not renewed, a caretaker that has stopped. | A few times a day (below), `.github/workflows/website-warnings.yml` |

- The server writes one message when something is new, one more after each day that it lasts,
  and one when it was gone for half an hour. Five messages in a day leave at once; after that
  the news is gathered and one leaves every hour and a half, because the students' sign-in
  codes come out of the same 300. The messages go straight to Brevo. **If the site changes its
  mail service or gets a second one, `mail()` and `MAILS_A_DAY` in `caretaker.py` have to
  follow.**
- **DB Admin and the section import delete and import nothing without a fresh backup.** The
  caretaker leaves the time of its newest proven backup, and of its last look, in the site's
  table `rate_limit_buckets` (`core/services/caretaker_marks.py` reads them). When that backup
  is older than 26 hours, or there is none, every delete and every import there changes
  nothing and says why (409, `backup_missing`). What people edit by hand (timetables, exam
  runs, elective mappings, seat limits, accounts) does not ask. There is no switch for it:
  make a backup now (below), and the site accepts it at once. So the caretaker has to run
  **before** a site with this check goes live.
- A caretaker that cannot look or cannot write leaves no mark in the site's database, the
  site's health page says `silent`, and UptimeRobot writes the email.
- What it has told lies in the memory of the server. After a restart it tells an open problem
  again, and it says nothing about one that the restart solved.
- Backups lie in `~/ovh-migration/private/nightly` for 30 days, and never fewer than seven:
  a `.pgdump`, a `.json` with its SHA-256 and numbers, and a `-setup.tar.gz` with the server's
  own files and the names of its settings. It holds no secret value. The `.json` is written
  last: a dump without one is not proven.
- The Exam Committee app's database is **not** in it.
- **GitHub's clock cannot be relied on.** The two workflows ask for a run every ten minutes and
  every hour. In December 2026 GitHub started such runs a few times a day, hours late,
  whatever they asked for (<https://github.com/orgs/community/discussions/207346>).
  `gh run list --event schedule` shows the runs that really came.
  Whatever has to be known within hours needs the server's clock or UptimeRobot.
- GitHub stops the timers of a public repository after 60 days without a commit, and writes an
  email before it does: `gh workflow enable website.yml` (and `website-warnings.yml`) starts
  them again.

### When a message arrives

A message says what is wrong, never about which student. Look first: nothing in the second
column changes anything. A step with a star starts, stops or removes something, so it needs the
owner's yes; a backup may always be made. Logs and the words of a job can name a student, so
they stay on the server. On the server, after `cd ~/ovh-migration`:

| The message | Look first | What helps |
|---|---|---|
| The website does not work | `sudo docker ps -a`, then `sudo docker logs --tail 80` of `ovh-migration-advisor-web-1` and of `ovh-migration-caddy-1` | It names a certificate: that line below. Right after a release: "Rollback" above \*. Otherwise the next line. |
| A program is not running, or runs but does not work | the same, for that program | `sudo docker start <name>` \*, or `restart` \*. Restarting the website's program ends a timetable job that runs in it. |
| A program stopped by itself and was started again | the same: its last lines before the stop | Once: nothing. Again and again: the memory (`free -m`), then the code. |
| The certificate was not renewed | `sudo docker logs --since 72h ovh-migration-caddy-1`, the lines with `certificate` | The web server renews it by itself 30 days before the end. The domain has to lead to this server, and ports 80 and 443 have to be open. |
| The disk is 85% full | `df -h /`, `sudo docker system df` | "Disk and pruning" above \* |
| The backup failed, or is missing | `sudo journalctl -u advisor-backup -n 30`, `private/nightly/last-error.txt` | Repair the cause, then make a backup (below). When the last good one is older than 26 hours, DB Admin and the section import delete and import nothing until there is a new one. |
| Your computer has not fetched a backup | `fetch.log` on that computer, and its free disk | Switch it on, sign in, start the task `Advisor backups`. |
| The emails of a day are nearly used, or students cannot sign in | Brevo's own page: today's numbers, the account, the sender's address | The count starts again the next day. A larger allowance is the owner's decision. |
| A job failed, or runs for more than 3 hours | the job's own words, by the number in the message (below) | The person starts it again. If it fails twice: the code. |
| A page ended with an error, or an error | `sudo docker logs --since 24h ovh-migration-advisor-web-1`, around the time of the message. A release begins a new log. | A repair and a release \* |
| Security updates wait for a restart | nothing is broken | `sudo reboot` \* at night, when no job runs (the command below shows it). It stops the exam committee's app as well, so its people have to know. Every program starts again by itself; not tried yet, so look with `status` afterwards. |
| Something could not be checked | `status` (below) says it again, with the reason | |

```sh
sudo docker exec ovh-migration-advisor-web-1 python manage.py shell -c "
from core.models import ExamTimetableJob, PlannerJob, TimetableRepairJob
for kind in (PlannerJob, ExamTimetableJob, TimetableRepairJob):
    for job in kind.objects.filter(status__in=['failed', 'running']).order_by('-finished_at')[:9]:
        words = getattr(job, 'error_message', '') or getattr(job, 'error_code', '')
        print(kind.__name__, str(job.pk)[:8], job.status, job.finished_at, words)"
```

An email from UptimeRobot about `the site`, or from GitHub about `website`, means that the site
does not work, seen from outside. If it lasts, the one about `its caretaker` comes as well, up
to half an hour earlier or later. Open <https://smartacademicadviser.online/health/>:

- **Nothing answers, and the server does not either:** look at its page at the hosting company
  before "The server is gone" below.
- **The server answers, but the page shows an error, nothing, or a warning about the
  certificate:** "The website does not work" in the table above.
- **`"db": "unreachable"`:** the site's program runs, but the database does not answer:
  "A program is not running" in the table above.
- **Everything is well again, and a release was running:** it was the release.

When only `its caretaker` fails and the page says `"status": "ok"`, the site answers.
`silent` means that the caretaker has stopped or cannot write; `unknown` means that it never
looked, or that the site cannot read its mark in the database. GitHub's `website warnings`
tells of a silent caretaker, of an old certificate, and of a health page that shows something
else. For the caretaker:

- `systemctl list-timers 'advisor-*'` shows whether it looks. A stopped timer starts again with
  `sudo systemctl start advisor-watch.timer` \*.
- `sudo journalctl -u advisor-watch -n 50` says what went wrong.

### Install, update, pause

On the owner's yes, from a checkout whose `origin/master` is up to date. The address is needed
the first time only, and never goes into the repository:

```sh
git -c core.autocrlf=false archive origin/master ops | ssh <vps> \
  'rm -rf ops-install && mkdir ops-install && tar x -C ops-install &&
   sudo sh ops-install/ops/install.sh <address>; rm -rf ops-install'
```

The owner's computer keeps its own copy of `fetch_backups.py` outside the checkout. Run it once
by hand, then run `install.sh` again: only now it starts the looks. Then the nightly task:

```powershell
$words = '"<folder>\fetch_backups.py" ubuntu@<server> "<key file>" "<folder for the backups>"'
$run = New-ScheduledTaskAction -Execute "<python folder>\pythonw.exe" -Argument $words
$night = New-ScheduledTaskTrigger -Daily -At "02:30"
$how = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Advisor backups" -Action $run -Trigger $night -Settings $how
```

`fetch.log` in the folder for the backups says how each night went.

```sh
systemctl list-timers 'advisor-*'                        # when was the last look, when is the next
python3 /opt/advisor-caretaker/caretaker.py status       # one look, printed: no message, no memory
sudo journalctl -u advisor-backup -u advisor-watch -n 50 # what they said
sudo systemctl start advisor-backup.service              # a backup now; it waits for the end
sudo systemctl stop advisor-watch.timer                  # pause; `start` goes on
```

A pause longer than half an hour makes UptimeRobot write about `its caretaker`.

What a database program complained about stays in `private/nightly/last-error.txt`, because it
can quote a student's row.

### Go back to a backup

Tried on 2026-12-24 with that day's copy of production, in a throwaway container. On the
server, after `cd ~/ovh-migration`:

```sh
db() { sudo docker exec -i ovh-migration-advisor-db-1 sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" exec "$0" -w -h 127.0.0.1 -U postgres "$@"' "$@"; }
B=private/nightly/advisor-<stamp>.pgdump
```

First bring the backup back **beside** the live database. The site keeps running:

```sh
db createdb -O advisor_owner advisor_restored < /dev/null
db pg_restore --exit-on-error -d advisor_restored < "$B"
```

**One thing was lost.** Look for it with `db psql -d advisor_restored`, then copy only those
rows, on the owner's yes. A whole table that is empty now comes back like this:

```sh
db pg_dump --data-only -t <table> advisor_restored < /dev/null |
  db psql -q -v ON_ERROR_STOP=1 -d advisor_ovh
```

**Everything has to go back.** This throws away every write since the backup, so it needs the
owner's yes. `advisor_ovh_before` keeps the state before it. Nobody may be connected while the
names change, so the site and the caretaker stop for a minute:

```sh
sudo systemctl stop advisor-watch.timer
sudo docker stop ovh-migration-advisor-web-1 ovh-migration-advisor-retention-1
db psql -v ON_ERROR_STOP=1 <<'SQL'
ALTER DATABASE advisor_ovh RENAME TO advisor_ovh_before;
ALTER DATABASE advisor_restored RENAME TO advisor_ovh;
COMMENT ON DATABASE advisor_ovh IS 'ovh-advisor-staging';
REVOKE ALL ON DATABASE advisor_ovh FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE advisor_ovh TO advisor_runtime;
SQL
sudo docker start ovh-migration-advisor-web-1 ovh-migration-advisor-retention-1
python3 /opt/advisor-caretaker/caretaker.py status && sudo systemctl start advisor-watch.timer
```

A backup from before a migration also needs the image of that time, or the migrations again.
When nobody needs them any more: `db dropdb advisor_restored < /dev/null`, and later
`db dropdb advisor_ovh_before < /dev/null`.

### The server is gone

The newest backup and the server's own files are on the owner's computer. The database part
below was tried on 2026-12-24; **a whole new server was not**, so expect to stop and think.

1. A new Ubuntu 24.04 server. Unpack `advisor-<stamp>-setup.tar.gz` into `~/ovh-migration` and
   run `scripts/install-docker-ubuntu.sh`, then `scripts/configure.py`: it makes new passwords
   for the databases.
2. Write the files that `settings-names.txt` names. Their values are nowhere else: a new
   `DJANGO_SECRET_KEY` signs everybody out, the mail key comes from Brevo's page.
3. Start `advisor-db` alone, define `db` as above, and bring the backup back:

   ```sh
   db psql -q -v ON_ERROR_STOP=1 < scripts/advisor-database.sql
   db pg_restore --exit-on-error -d advisor_ovh < advisor-<stamp>.pgdump
   ```

4. Build the image of the commit that was online ("Production hosting" above), start the site,
   and give the domain the new address.
5. Install the caretaker again.

## Clean-up of expired rows

`python manage.py nightly_cleanup` deletes expired planner drafts, student sign-in codes, rate-limit
rows, Telegram tokens and sessions, prints one line for each step and ends with code 1 if one failed
(the others still run).

## Production web domains

The site answers to `smartacademicadviser.online` and `www.smartacademicadviser.online`.
Keep both in `DJANGO_ALLOWED_HOSTS` and their HTTPS origins in `CSRF_TRUSTED_ORIGINS`.
The Telegram adviser is off in production; before it is switched on,
`TELEGRAM_PUBLIC_BASE_URL` has to name this site. The values in `render.yaml` and its
validator are history.

## Limits on password tries

`/login/` and the profile page allow 5 password tries in 5 minutes and 20 in 24
hours for one account from one place, and 1,000 in 24 hours for one account from
all networks together. A place is a browser this person has signed in with
before, otherwise the network. The tries are rows in `rate_limit_buckets`, so a
restart keeps them. A new password, set by an administrator, starts with fresh
counts and is the usual help for one person. To clear every count by hand, run
this in `python manage.py shell`:
`RateLimitBucket.objects.filter(key__startswith="password:").delete()` (from
`core.models`).

## Student sign-in email

`STUDENT_OTP_EMAIL_PROVIDER` chooses who sends the codes: `brevo`, `brevo_ses` (Brevo,
and Amazon SES behind it) or `sendgrid`, which is the default. **Production uses `brevo`.**
It needs `BREVO_API_KEY` and `BREVO_FROM_EMAIL` (or `STUDENT_OTP_FROM_EMAIL`) and sends at
most `BREVO_MAX_SUBMISSIONS` emails in a day, 300 by default and at the most. The caretaker's
messages come out of the same 300 ("Backups and messages" above). Whichever provider sends:

- A sign-in hands its email to a pool of eight threads in the web process and is answered
  without waiting for the provider. When the server stops for a deploy it first sends the
  codes already handed over, for as long as the container's stop grace period lasts
  (Docker's default is 10 s).
- Every sign-in response, for a registered ID or not, lasts at least
  `STUDENT_OTP_BACKGROUND_FLOOR_SECONDS` (default 0.5).
- `STUDENT_OTP_BACKGROUND_DELIVERY=false` makes the request send the email itself; the floor
  is then `STUDENT_OTP_RESPONSE_FLOOR_SECONDS` (default 3.5), which must stay longer than the
  provider takes.
- In production the site refuses to start when a value that the chosen provider needs is
  missing. Never put Django's console email backend in its place, also not during an incident:
  it would write the codes into the logs.
- The daily retention job removes student-login OTP rows 24 hours after they expire. It reports
  counts only and never prints student IDs, code hashes, request-address fingerprints,
  recipients, or provider receipts.

### With Twilio SendGrid

Not in use since the move to the server. These steps were written for Render, where the
"web service" is `advisor-web` today:

1. Verify the sender identity in Twilio SendGrid.
2. Set `SENDGRID_API_KEY` and `SENDGRID_FROM_EMAIL` as secret values.
3. Confirm `SENDGRID_FROM_NAME=بوابة الطالب`, then set
   `STUDENT_OTP_SENDGRID_ENABLED=true` and restart the web service.
4. Keep `SENDGRID_TIMEOUT_SECONDS=3`.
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

Do not put the key, sender address, or SendGrid controls on the Telegram worker
or retention cron.

## Limits on student sign-in codes

Every request for a code counts, whether the ID is registered or not. The limits
are decided before the ID is looked up (`core/services/student_code_limits.py`),
and the page says that no code was sent and what to do. A day is the last 24 hours.

- One ID on one network: one code in 50 seconds and three in 15 minutes, used or not.
- One network: a fifth of the day's emails as codes that nobody has used, or as
  many as its used codes when that is more. A code that was typed correctly gives
  its place back, at most ten a day for one ID.
- The whole site: the daily allowance of the email provider
  (`BREVO_MAX_SUBMISSIONS`, `SENDGRID_MAX_SUBMISSIONS`).
- When the last three deliveries failed, for at least two students, nothing is
  sent for five minutes. Then one delivery tries again.

The warning `Sign-in codes: network <key> is full of unused codes` is logged once a
day for a network that reached its own limit. The key is a keyed hash, not an
address. Students there are told to use another connection, such as mobile data.
When they share a network that many people use, this gives it its places back:

```sh
python manage.py shell -c "
from django.db.models import Value
from django.db.models.functions import Replace
from core.models import RateLimitBucket
old, new = 'student_code:<key>:', 'student_code:freed:'
rows = RateLimitBucket.objects.filter(key__startswith=old)
print(rows.update(key=Replace('key', Value(old), Value(new))), 'places given back')"
```

Never delete these rows instead: their emails stay sent, so the count of the day
has to keep them.

Release a change to these limits on a day on which few sign-in emails were sent:
the count of the day then starts at zero, while the provider keeps its own.

## Tests on GitHub

**A pull request into `master` gets a short test**: the tests that have to do with its
files, all page tests if it changes a page, and the single tests that check the whole
project. `scripts/ci_select_tests.py` chooses them; its rules stand at its top, and the
summary of the run says what was chosen and why. If the change can touch anything
(settings, models, migrations, policies, packages, the tests' own set-up), or if no test
knows a changed file, the whole suite runs.

**The whole suite runs every night** at 02:41 in Madinah on `master`, **and before every
release**. By hand, for `master` or any other branch, it takes about 20 minutes:

```sh
gh workflow run ci.yml --ref master
```

A merge starts no run. The short test finds nearly every mistake, but not every one:

- **The run of the night is red:** a merge of that day brought a mistake that its short
  test did not see. Repair it before anything else. Until a whole run on `master` is
  green again, every pull request gets the whole suite. The same happens if the last one
  is older than 50 hours.
- Then give `scripts/ci_select_tests.py` the rule that was missing, with a test.
- **A test failed by chance:** repeat only the failed part, `gh run rerun <run> --failed`.
- **Before a push**, this says which tests the branch needs, and why:
  `python -m scripts.ci_select_tests --base origin/master`.
- **No run in the night:** GitHub's clock is often hours late and leaves runs out. Start one by
  hand (above) before a release, or when the last one is older than 50 hours. After 60 days
  without a change to the project GitHub stops them. `gh workflow enable ci.yml` brings them
  back.

## CI required gates
- lint (ruff)
- typecheck (mypy; a change may not add type errors to the program)
- test (pytest; the coverage only with the whole suite, where it must reach 85%)
- production deploy preflight (PostgreSQL, migrations, static files, Gunicorn,
  health endpoint, and worker standby)
- security (bandit + pip-audit)

The program still has about 2,000 old type errors, so the typecheck does not ask for
none. It counts them before and after a change, names the new ones and is red when there
are more than before; the tests do not count. See it here first, in about two minutes, with
`python -m scripts.ci_type_errors --base origin/master`. The local commit hook asks for
none at all and may therefore be skipped with `SKIP=mypy`. Security runs after the lint,
test, and production-preflight jobs complete.

When the deploy preflight says "Add these packages to requirements.txt", an update brought
a package along that has no version there yet. Copy the lines it prints into the last part
of that file.

When the step "Dependency audit" of the security job is red, an outside package has a
problem that nobody has dealt with yet: update that package. If no corrected version
can be taken yet, accept the problem for a time in `scripts/ci_dependency_audit.py`,
with a reason and a last day. After that day the check is red again.

## Production-safe timetable delta sync

The portal does not let the server in, so the students' timetables are read on the
scraping computer. This brings them online, **one term at a time**: the sections that the
registrations of the term use, with their times and rooms, and the complete registrations
of every student whose set differs. Nothing of another term is read, compared or changed,
so that one may change online meanwhile. See ADR-005.

Never use `loaddata`, `import_release_seed`, `deployment_cutover`, a raw database
copy, or a full seed replacement for this. They can erase accounts and work that exist
only online.

What else a term needs comes another way:

- **The college's page** brings the sections that nobody is registered in yet, who teaches,
  and which sections are closed. None of that travels in this file. Upload the page on the
  Sections Import page (`/ops/sections-import/`) of each site. On the live site read the
  preview, which names the sections it would close and open again, before storing. It needs
  a fresh backup, like every import there.
- **The student delta** (next section) brings the students and their marks. A student who
  is on one side only, or whose programme, side or status differs, is left out of this
  file, so the records go first. They can also go on their own at any time: reading the
  next term takes the results and leaves what is still being studied as it is.

Where the two sites differ in a section that the file uses, the local copy wins: name,
seats, times, rooms. What it does not know stays as it is online. The programmes of a
section stay too; only a section that has none of its own online takes those of the local
copy.

Students can be read on the live site itself (ADR-041). Whoever was read there later than in the
local copy is left out, and their sections stay as they are online. The command says how many.

### Before the file

**More students of the same term were read.** Send the student delta first if their records
changed too.

**The first registrations of a new term.** The live site takes files of the running term and
of the one after it. A term that is over stays as it was.

1. **Import the college's page of the new term online, before the first file**, and the same
   page into the local site. Without it the file creates the sections itself: only those
   that somebody is in, and without their teachers. The page knows no rooms, and a meeting is
   a time in a room: the first file removes most of the meetings and adds them again with
   their rooms.
2. Read the students for that term. Those who could not be read are in
   `data/failed_scrapes.csv`; the second line tries them again:

   ```powershell
   python manage.py scrape_students --database-students --year 1448 --term 2
   python manage.py scrape_students --csv data/failed_scrapes.csv --year 1448 --term 2
   ```

The registrations of a new term arrive bit by bit. Make a new file each time more were
read: it brings what is not online yet.

### Make the file and apply it

Both cases go the same way. These are the commands for 1448/2; for another term change
`--year` and `--term`, nothing else. The files hold student numbers. On the scraping computer
they go into `outputs/`, which Git ignores. Never put a student number or a piece of a file in
a ticket, a log, a commit or a chat. Step 7 deletes the files: do it too when you stop before
the end.

1. **Write down what is online.** On the server, in `~/ovh-migration`. It only reads the
   database. `--force`, here and in step 3, replaces the file of an earlier try:

   ```sh
   sudo docker compose exec -T advisor-web python manage.py export_timetable_baseline \
     --year 1448 --term 2 --output /tmp/timetable-baseline.json --force
   ```

2. **Copy it to the scraping computer**, in Git Bash there, in the checkout (PowerShell
   changes the bytes). The last line has to give the number that step 1 printed:

   ```sh
   mkdir -p outputs
   ssh <vps> 'cd ovh-migration && sudo docker compose exec -T advisor-web \
     cat /tmp/timetable-baseline.json' > outputs/timetable-baseline.json
   sha256sum outputs/timetable-baseline.json
   ```

3. **Freeze the local database and compare the two.** The copy is a file of its own,
   because the local site goes on changing:

   ```sh
   python -c "import sqlite3; sqlite3.connect('file:db.sqlite3?mode=ro', uri=True).backup(sqlite3.connect('outputs/timetable-copy.sqlite3'))"
   python manage.py export_timetable_delta --year 1448 --term 2 \
     --baseline outputs/timetable-baseline.json --target outputs/timetable-copy.sqlite3 \
     --output outputs/timetable-delta.json --force
   ```

   It says how many registrations, sections and times change, what stays as it is online,
   and why. `Nothing to publish` means that the two have the same: go on with step 7.

   **It stops when the file would leave students without any registration of the term**, and
   says how many. They dropped everything, or their page of this term was not read: the copy
   cannot tell which. Read them again. Only if the number is right, run the command again
   with `--left-with-none <number>`.
4. **Try it.** Make a backup, and get the operator's approval for sending the file. Then
   send it from the scraping computer, in Git Bash:

   ```sh
   ssh <vps> 'cd ovh-migration && sudo docker compose exec -T advisor-web \
     sh -c "umask 077; cat > /tmp/timetable-delta.json"' < outputs/timetable-delta.json
   ```

   And on the server, where the first line makes the backup:

   ```sh
   sudo systemctl start advisor-backup.service
   sudo docker compose exec -T advisor-web python manage.py import_timetable_delta \
     /tmp/timetable-delta.json
   ```

   Nothing is written yet. The first lines have to be those of step 3, and `artifact_sha256`
   the number in `outputs/timetable-delta.json.sha256`.
5. **Apply it** by repeating every printed value:

   ```sh
   sudo docker compose exec -T advisor-web python manage.py import_timetable_delta \
     /tmp/timetable-delta.json --apply \
     --expect-sha256 <artifact_sha256> \
     --expect-base-state-sha256 <base_state_sha256> \
     --expect-count sections_created=<n> \
     --expect-count sections_updated=<n> \
     --expect-count section_upserts=<n> \
     --expect-count programs_added=<n> \
     --expect-count programs_updated=<n> \
     --expect-count meetings_added=<n> \
     --expect-count meetings_updated=<n> \
     --expect-count meetings_removed=<n> \
     --expect-count students_replaced=<n> \
     --expect-count students_left_with_none=<n> \
     --expect-count student_term_sections_added=<n> \
     --expect-count student_term_sections_removed=<n>
   ```

6. **Check.** Make the dry run once more. Now it has to say that what this file changes is in
   place already:

   ```sh
   sudo docker compose exec -T advisor-web python manage.py import_timetable_delta \
     /tmp/timetable-delta.json
   ```

   Confirm `/health/`, and record counts only.
7. **Delete the files**, on the server and on the scraping computer:

   ```sh
   sudo docker compose exec -T advisor-web sh -c 'rm -f /tmp/timetable-*.json*'
   rm -f outputs/timetable-baseline.json outputs/timetable-copy.sqlite3 \
     outputs/timetable-delta.json*
   ```

The import is one transaction. It takes a few seconds; meanwhile nobody can change a
student, a section or a registration, and everybody can read. If anything is not as the file
wants it in the end, nothing is changed.

- **It says that the term is neither as the baseline has it nor as the file wants it:**
  something of this same term changed online after step 1, by an import of the college's
  page, say. Begin again with step 1. Never change a number to make a file pass.
- **It says that students were read from the portal here after the baseline was written:**
  begin again with step 1.
- **The connection broke in step 5:** run the exact same command again. Where the file was
  applied it says `already_applied` and writes nothing; where it was not, it applies it.
- **It says that it could not get the locks:** somebody is importing or changing sections.
  It gives up after five seconds and has changed nothing. Try again when they are done.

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
   advisor id that no advisor row carries, when two local advisors of students
   share one name, or when nothing changed. Whoever was read on the live site
   later than in the local copy is left out (`students_read_later_in_production`).
3. Review the printed counts and the SHA-256 sidecar. The artifact holds student
   records: keep it out of Git, obtain operator approval before sending it to
   production, and take a fresh production backup before applying.
4. Dry-run in production and review every count:

   ```text
   python manage.py import_student_delta <delta.json>
   ```

   `students_advisor_without_account` counts touched students whose advisor no
   active account holds: their timetable feedback reaches super admins only.

   Below the counts it names advisors, and no student:
   - `NEW PERSON`: nobody here has this name. When it adds "nearly the same name",
     compare the two. One person: finish the import, then join the two on
     production's People page (open the new one, "Same person"). From then on both
     spellings are known.
   - `BY ANOTHER NAME`: who is meant has another full name here. Read each of these.
   - `BECOMES AN ADVISOR`: somebody who is already here, a teacher, say.
   - `ASK`: somebody has the name, but something does not fit (they teach only the
     other side, another department, several people have it, or only the teacher
     screen calls them so). There are no counts and `--apply` refuses until every
     such line has its answer: `--same NAME`, `--same NAME=PERSON` with the number
     from the line where several people have the name, or `--another NAME`. A
     second run of an applied file needs the same answers again.
5. Apply by repeating every printed value, and the answers when there were any:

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
     --expect-count people_created=<n> \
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

Advisors are matched by name, because each database numbers its own: production's
list of people says whose name it is, in any spelling it or the file knows. Whoever
is no advisor there yet gets a new id above every numeric id stored in advisor
rows, students or user scopes, and no account. An advisor renamed only online keeps
that name; the students of this advisor are then in every export, and the import
finds nothing to change for them. A stored advisor id changes only
when that student's advisor changes. The local copy is authoritative: a touched
student's advisor becomes the local one even when the student was touched for an
unrelated reason (a new GPA, say), so an advisor reassigned online and not locally
is reverted. Review `students_advisor_changed` before applying. If any touched student changed in production
after the baseline, or was read on the live site since, the import refuses and writes
nothing: export a new baseline and delta. A retry after a lost response returns `mode=already_applied` with zero
writes. Afterwards delete the staged artifact and baseline, confirm `/health/`, and
record counts only.
