# Changing the term

How the system goes from one term to the next, here from **1448/1 to 1448/2**. Why it works this way
is in ADR-024 of [DECISIONS.md](../DECISIONS.md).

A change of term is two changes, weeks apart. Both are settings on **DB Admin → System Defaults**:

| Setting | What goes by it | Changes when |
|---|---|---|
| **Planning term** | What is chosen, suggested, planned and forecast | the next term's sections are on file |
| **Running term** | What is studied, registered and examined now | the first day of classes |

Between the two, the sections of both terms are on file side by side. Students see both weeks, each
under its own term. What they study now counts as done for the plan of the next term, until its
result says otherwise.

## The dates

From the university's calendar of 1448/1 (`policies/calendar/calendar_1448_t1.yaml`), which says
nothing about 1448/2:

| Day | What |
|---|---|
| 27 December 2026 to 7 January 2027 | final exams |
| 9 January 2027 | the last day for results |
| 10 January 2027 | 1448/1 closes |
| to 16 January 2027 | the break |

Classes of 1448/2 start after the break. **Confirm the day with the owner**: it is the day of step 2.

## Before step 1

1. The program with ADR-024 is online. **Done: release C1228, 28 December 2026.** It had to come while
   1448/1 was the only term on file, because its migration `0100` writes a term on every real section:
   that of its registrations, or the running one where there are none.
2. The page works as before the release. Accept the release. Going back to an older program is
   easy up to here, and not after step 1.
3. A fresh backup, online and locally. The pages of step 1 ask for one.
4. **No student's page is read from the first results on until the planning term has moved** (step 1.4).
   While only one term is here, its timetable alone says what is studied, whatever result has come.
   An elective would then stay studied after its result, and the plans of 1448/2 would count on it once
   more. And once the portal shows 1448/2, a student who has not registered there yet has an empty
   page: it would empty their week of 1448/1. *Read from the portal* on the live site stops by itself
   once three students have shown a result. The commands on the scraping computer do not.

## Step 1: the next term is planned

Do each of these online **and** in the local database, in the same order. The local one is where the
students' pages are read, and it can only register a student in a section it knows.

1. **The sections.** The college's two lists of 1448/2 come from the portal, one for men and one for
   women, and go in on **Sections Import** (`/ops/sections-import/`): read the preview of each, then store
   it. A list says its own term, so nothing has to be chosen here. There are two ways to bring them:
   - **Fetch both lists**, where the Chrome helper is switched on for your account
     ([how](../RELEASE_RUNBOOK.md#reading-the-students-on-the-live-site)). You sign in to the portal, and the
     page shows one list after the other. It takes those of the next term as soon as the portal has them.
     On your own computer, open the local site at `http://helper.localhost:8036` for it: the helper
     answers no other address there.
   - **Two saved pages** (شعب المقررات لكلية). Leave the **department empty** there, then the page holds the
     whole college. In Chrome, save it as "Webpage, HTML Only", and upload it. The same two files serve
     both places.

   The lists may be stored again whenever the portal has more sections or teachers: what is there is
   renewed, and a section that is not on the list stays. The free seats that students read come from the
   lists too, and count for seven days: while students register, store both online again every few days.
2. **Look at the counts** on DB Admin → System Defaults, under "What is on file for each term": the
   sections of 1448/2, and how many have a time. The row of 1448/1 must not have moved.
3. **The electives**, for men and for women (ADR-035). Online, on **Term setup** (`/ops/term-setup/`),
   which offers 1448/2 before the planning term has moved: choose the side, the department and its
   programmes, then the courses of each elective in step 2. Do it once for the men and once for the
   women. Step 3 shows the sections that come of it and takes the most students per section. Leave
   step 4, the teachers, for point 6. It may be done before or after the sections are read in. Until
   then an elective keeps its own name (AI1) in the plans of that side, and no section is offered for it.
   `python manage.py elective_mapping_readiness --year 1448 --term 2 --with-students` lists what is missing.
   They are typed online only. The local database takes them from there, and is asked first what
   would change:

   ```sh
   # on the server
   sudo docker compose exec -T advisor-web python manage.py term_electives export --year 1448 --term 2 > electives.json
   # here, with that file
   python manage.py term_electives take electives.json
   python manage.py term_electives take electives.json --apply
   ```
4. **The planning term** becomes 1448 and 2. The running term stays 1448 and 1. The page shows what
   changes and asks before it saves. From then on the timetables of 1448/1 keep the teachers they
   have (ADR-034).
5. **The last day to change registration.** A superuser enters it on `/ops/settings/registration-day/`,
   after the planning term has moved: the day belongs to the term that is planned, and one that was
   entered for 1448/1 is not shown any more. Without it a request that waits says that the day is not
   known here, and requests are taken without an end.
6. **The teachers of 1448/2** are named after the planning term has moved, in step 4 of **Term setup**,
   which says how many sections still have nobody, or on the Instructors page. Before that, a change
   still reaches the draft timetables of 1448/1. A published one is never reached.
7. **Look at the pages**: a student's home page has the week of 1448/1 and a card for 1448/2; the
   planner offers sections of 1448/2 only; "Missing High Priority" and the staff's graduation page
   name 1448/2. For a registered student "When do I graduate?" has the same term as the day before.
   "Move students" stays with 1448/1 until the first registration of 1448/2 is on file.

### Reading the students between the two steps

The portal shows one timetable for a student. Read one student first to see which term it shows now.
On the live site *Read from the portal* (`/ops/portal-helper/`), where it is switched on, takes the term from
the page itself and stores the students at once: no term to name, and no file to publish. What follows is
for the scraping computer, where a run reads one term
([which term a run reads](STUDENT-SCRAPER-OPERATIONS.md#which-term-a-run-reads)).

- **While it still shows 1448/1**, run it without `--term`, as before. A course whose result has come is
  no longer studied, though it stays registered for the exam lists. The portal may take it out of the
  timetable, and then it leaves those lists too: make the lists of saved timetables before such a run.
- **Once it shows 1448/2**, run it with `--year 1448 --term 2`. It adds the registrations of 1448/2 and
  leaves those of 1448/1 alone. The results on the page are taken: a course passed is passed, and a
  course failed is no longer counted as done by the next term.
- After **9 January** read every student once more, so that the plans of 1448/2 start from the results.

Then publish, in this order: the students
([student delta](../RELEASE_RUNBOOK.md#production-safe-student-delta-sync)), then the registrations of
1448/2 ([timetable delta](../RELEASE_RUNBOOK.md#production-safe-timetable-delta-sync) with
`--year 1448 --term 2`). One file holds one term.

## Step 2: the next term runs

On the first day of classes, or the evening before:

1. **The last exam lists of 1448/1.** Open each saved exam timetable that is still needed and download
   its lists. They stay possible later, but a list refuses when one of its students has left or
   changed programme since.
2. **Locally**, change the running term to 1448 and 2. Read every student. The timetable of 1448/2 now
   says what is being studied.
3. **Online, the same evening**, change the running term to 1448 and 2, then publish the students and
   the registrations of 1448/2. Between the two, a student's courses in progress are still those of
   1448/1, so do not leave a night between them.
4. **Look at the pages**: a student's home page has one week, that of 1448/2; a saved exam timetable of
   1448/1 still opens with its own students; a new one starts with those of 1448/2.

1448/1 stays on file as history. Nothing asks for it to be cleared.

## Going back

**From step 1**, or from step 2 on the same day, before the students were read again: take the new term
out, then set the terms back. Do it with the **new** program and after a backup. Save this as
`way_back.py`:

```python
from django.db import transaction

from core.services import real_sections
from core.services.academic_settings import save_defaults

with transaction.atomic():
    real_sections.links_written_for("1448", "2").delete()
    real_sections.teachers_of_term("1448", "2").delete()
    real_sections.of_term("1448", "2").delete()
    save_defaults(1448, 1, 1448, 1)
print("on file:", ", ".join(map(str, real_sections.terms_on_file())))
```

and run it from the file. Pasted into an open shell, the last block may wait for an empty line and do
nothing:

```
python manage.py shell -c "exec(open('way_back.py').read())"
```

It ends with `on file: 1448/1`. Without that line nothing was changed.

Setting only the planning term back to 1448/1 is enough where the sections of 1448/2 may stay: nothing
offers them then. The drafts of 1448/1 follow the Instructors page again, so look at their teachers
when others were named meanwhile. A teacher chosen in the timetable itself stays. A section set to "to be
decided" there gets a teacher from the list again.

**An older program** may run only after that. While two terms are on file it would mix them, and migration
`0101` refuses to be taken back. The older program works with the sections that are there and with every draft
timetable. But it does not say the term of a section, so the database refuses a page or a student's timetable
that brings a new section, or a new teacher of one, and nothing of it is stored.

**After the students were read in step 2** what they study is that of 1448/2, and going back would need the
backup of before. Repair forward instead.

## The change after this one

The same two steps. Before them, look at two things that name a term by hand: the calendar in
`policies/calendar`, and the checks of the release tool. A summer term has no courses in the plans: while one
is planned, the forecasts keep starting from the running term.
