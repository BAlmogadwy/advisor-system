# Student scraper operations

The super-admin dashboard supports two explicit student sources:

- **Current database students** builds a reviewed roster directly from the
  `Student` table. No CSV upload is required.
- **CSV file** preserves the existing `data/students_list.csv` workflow. On the live site nobody can
  put a file into that folder: [choose it on the page](#the-students-of-a-file).

## Signing in: you do it, once

The staff portal starts at
`https://eas.taibahu.edu.sa/TaibahReg/staffLogin.do?ex=preLogin` and delegates
authentication to the university's Microsoft Entra tenant, which for a
`taibahu.edu.sa` account hands off to the federated host `tufs.taibahu.edu.sa`.

**The scraper does not sign in. You do.**

```
.venv/Scripts/python.exe manage.py portal_login
```

A real browser window opens on the portal's sign-in page. Complete the whole
sign-in yourself — Microsoft, the university page, MFA, "stay signed in",
whatever the tenant asks. When an authenticated portal page appears the session is
captured, replayed once from a fresh browser to prove it actually works, and
written to `.portal_session.json`. Every later scrape starts from that state and
types nothing.

### Why it works this way

An unattended sign-in has to hold the staff password in `.env`, and it cannot
answer MFA, consent, device compliance or a Conditional Access interrupt — it must
refuse those, not automate around them. It is also the design where an automated
mis-step becomes a failed sign-in counted by Entra smart lockout and ADFS extranet
lockout. Signing in yourself removes all of that: no password is stored, no
credential is ever submitted by the machine, and a tenant that enforces MFA is
satisfied once by a person.

### The session file is a credential

`.portal_session.json` signs you in as that staff account until it expires.
It is gitignored and written owner-only where the platform supports it. **Do not
copy it to a server.** If it leaks, sign out of the portal to invalidate it and
mint a new one.

### When it expires

Sessions do not last forever, and the portal can drop one at any time. The
scraper checks by USING it — cookie expiry says when a cookie stops being sent,
not whether the portal still honours the session — and stops the whole run with
one instruction rather than failing student by student:

```
The saved portal session is no longer accepted by the portal.
Run:  .venv/Scripts/python.exe manage.py portal_login
```

Sign in again and re-run the scrape.

### Scrapes are local now

`portal_login` needs a screen, so it cannot run on the server or from the web
dashboard. Roster scrapes therefore run on a machine where you can sign in. The
portal also refuses connections from the production server (checked
2026-11-29), so a server-side scrape is not possible even with a session.

To publish a local scrape to production without replacing its database, use the
student delta (`export_student_baseline`, `export_student_delta`,
`import_student_delta`): see "Production-safe student delta sync" in
`RELEASE_RUNBOOK.md`.

It carries students and transcripts, never sections. The registrations go online after it in a
file of their own, one term at a time: "Production-safe timetable delta sync" in the same runbook.
Which sections the registrar has closed is known from the registrar's page alone: upload it on
the Sections Import page of each site, the local one and the live one.

### Or read them on the live site, through Chrome

*Read from the portal* (`/ops/portal-helper/`, ADR-041) needs no scraping computer. You sign in to the
portal in your own Chrome, and a small helper there fetches the two pages of each student and hands them
to the site, which stores them as a scrape does. The page shows one student before anything is saved,
or reads all of them, one after the other: on a copy of the site 3,900 students took 45 minutes. It may
be stopped, and goes on with who is left. The list is that of **Current database students**.

It is off until the server's settings name an account: "Reading the students on the live site" in
`RELEASE_RUNBOOK.md`. The same page on a copy of the site on your own computer needs the address
`http://helper.localhost:8036`, the only other one that the helper answers. So does *Fetch both lists* on
Sections Import, which brings the college's lists of sections in the same way.

#### The students of a file

The same page reads the students of a CSV file, and nobody else. Its first line names the columns
`student_id`, `program` and `section`, in any order; other columns are not read. Choose the file on the
page or drop it there. At once the page says how many students it has, how many of them the site does
not have yet, and how many the site has in another program or section. Or it names the lines that are
wrong, and then reads none of them: correct the file and choose it again.

Nothing is read before you press *Read these students*. Students who are not on the site yet are added,
with the program and the section that the file says. Whoever is on the site gets these two from the file
as well. This list stands beside the one of all students: each stops and goes on by itself. The next
file takes the place of the last one.

`scrape_students --csv` takes the same files, and refuses a file for the same lines before it signs in.

#### Which copy is the later one

Each site has its own reading. Who was read later on the live site is left out of the files that come from
the local copy, and the local copy learns nothing of it: read the students there too before you work
with it.

### Advisors: what a scrape stores, and what comes next

Every scrape stores the advisor the portal shows (ADR-009):

- a name exactly one advisor has, in any spelling on the list of people, is stored
  as that advisor's id;
- an unknown name is stored as the name, until `seed_advisors` creates its
  advisor;
- a blank or a placeholder (`null`, `none`, `-`, `nan`, `n/a`) means no advisor;
- a page without the advisor row leaves the stored value alone;
- a name two advisors share is never guessed: the stored value stays.

After a scrape that brought new advisors:

1. **Locally**, back up the database, then seed. Preview with
   `seed_advisors --dry-run` and seed with `seed_advisors --ask-password` in a
   terminal. Or open Advisor Admin on the dashboard, “Add advisors from student data”:
   **Preview**, type the shared first password twice, then **Add advisors**.
2. **Publish the students** with the student delta. It compares every advisor's name
   with production's list of people, asks where one does not fit, and creates the
   new advisor rows in production, but never accounts.
3. **In production**, give those advisors their sign-ins the same way: a dry run,
   then `--ask-password` over `ssh -t`, or the button on the live site.

Each advisor gets one sign-in, and an advisor that already has one keeps it. A
new sign-in is named from the first, second and last name parts and starts with
the shared first password. It is held on the profile page until the advisor sets
their own password.

The button refuses, writing nothing, when the data changed after its preview.
It never makes up a password. Each new sign-in costs about a third of a second
inside one request, so seed 100 or more new advisors from the terminal.

### The unattended path is still there, switched off

`PORTAL_UNATTENDED_LOGIN=true` makes the scraper drive Entra itself with
`PORTAL_ADMIN_USERNAME` (the full UPN) and `PORTAL_ADMIN_PASSWORD`. It is tested
and maintained, and it is the right answer for an account the university has
approved for unattended use — a service account with MFA exempted by policy. It
is the wrong answer for a human staff account, which is why it is off by default.

### Checking the login chain without signing in

```
.venv/Scripts/python.exe scripts/probe_portal_sso.py
```

Every automated test of the SSO flow drives a fake page, so the suite stays green
while the real portal renames a button — which is exactly how the previous
`teachers_login.jsp` login kept passing its tests after the portal had moved. The
probe walks the real chain as far as it can without authenticating: the pre-login
page, the freshly keyed `authLogin` link, and the Microsoft page that link lands
on. It reports which of the scraper's own selectors match, and checks that
`PORTAL_ADMIN_USERNAME` has the UPN shape Entra needs.

It never fills a credential field, never submits a form, never reads the
password, and prints host names and match counts only — no dynamic key, OAuth
state, nonce, or page content. Exit code 0 means the chain matches; 1 means the
scraper cannot sign in as configured, and says which check failed.

Run it first after any portal change, tenant policy change, or failed scrape. The
half it cannot reach — username submit, home-realm discovery to
`tufs.taibahu.edu.sa`, the ADFS credential form, the callback — needs a real
sign-in, which is what the single-student scrape below is for.

### After minting a session, or after a policy change

Run a controlled single-student scrape before a full roster: a one-row
`students_list.csv` passed with `--csv`. CI and browser acceptance tests use
mocked SSO states and never send live Microsoft credentials.

## Current-student scope

Database mode includes a row only when all of these conditions hold:

- the student ID is exactly seven digits;
- the programme is one of `AI`, `AI2`, `COE`, `COE2`, `CS`, `CS2`, `CYP`,
  `CYP2`, `DS`, `DS2`, `IS`, or `IS2`;
- the section is `M` or `F`; and
- the normalized status is `ACTIVE`, `ACTIVE WITH ACADEMIC WARNING 1`,
  `ACTIVE WITH ACADEMIC WARNING 2`, `GRADUATION EXPECTED`,
  `FAIL IN LAST TERM`, or `VISITOR TO ANOTHER UNIVERSITY`.

Terminal, inactive, unknown-status, non-production, and fixture records remain
in the local database but are never sent to the university portal. The
dashboard shows the eligible and excluded counts before Start is enabled.
Malformed records that otherwise fall inside the reviewed scope block the
entire run instead of being silently skipped.

## Which term a run reads

A run reads one term: the running one, or the next when it is named. On the dashboard's
scraping panel it is the field **Term**; on the command line `--year 1448 --term 2`. Any other
term is refused.

The portal shows one timetable for a student and says on it of which term it is. A page of
another term than the run's is *refused*, and nothing of it is written. So one student who is read first
shows whether the portal has moved on to the next term already.

| What the page says | A run of the running term | A run of the next term |
|---|---|---|
| Results of the study plan | written | written, and a course whose result has come is no longer studied |
| Courses being studied, registered hours | written; with the next term here, less the courses that have a result | left as they are, less the same courses: they are the running term's |
| The registered sections | those of the running term | those of the next term, beside the running one's |
| No timetable at all | while only one term is open: the student has none. With the next one here: not used, because the page does not say of which term it is | the student has none in the next term |

The next term is *here* once it is planned, or its sections are on file. A result is told by its letter,
which the portal never shows for a course being taken, or by another mark than the one on file. A course
that was passed long ago counts as one with a result, also when it is taken again: nobody did that in
December 2026.

The last lines of a run say how many empty pages were not used. `docs/CHANGE-OF-TERM.md` has the days on
which each term is read.

## Snapshot approval

The roster summary issues a short-lived signed approval. Start recomputes the
roster and refuses the operation if either its count or SHA-256 fingerprint has
changed. The child command reloads the database roster and verifies the same
contract again before portal login. The fingerprint is retained only in the
private runtime state; status and history responses redact it.

## Run and stop safety

- Start and Stop are super-admin-only, CSRF-protected POST operations.
- Concurrency is restricted to 1–8.
- A section-snapshot lock prevents scraper and snapshot-clear operations from
  overlapping.
- The launched scraper owns a separate process group. Stop waits for confirmed
  termination and escalates from graceful termination when required; it never
  records `stopped` merely because a signal was sent.
- A non-zero command exit, including any per-student failures, is recorded as a
  failed run. Unscraped students remain in `data/failed_scrapes.csv`, written in
  the `--csv` input format (`student_id,program,section`), so
  `scrape_students --csv data/failed_scrapes.csv` retries them. The command's
  output ends with each one as *refused* (a deterministic answer, such as a study
  plan that belongs to another programme: correct the programme first; it is
  never retried) or *failed*, with its reason.
- Launch, rejection, stop, and service failures are centrally audited. Audit
  details never include roster fingerprints, approval tokens, or student
  identifiers, and successful start events omit the CSV path.

Do not deploy or restart the web service during a scrape. If the web worker is
restarted while a child remains alive, the dashboard marks its control handle
as unavailable and refuses to signal an unverified PID. Restart the service or
container to clean up that orphan before starting another run.

The implementation and browser acceptance tests intercept or mock the process
and portal boundaries. They do not perform a live university-portal scrape.
