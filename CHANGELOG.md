# What changed

The newest week comes first. The number in brackets is the pull request: it holds the details
and how each change was checked. How a change gets online is in
[RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md); why something is the way it is, in
[DECISIONS.md](DECISIONS.md).

## Waiting for the next release

### Reading the students on the live site

- **The students of a file** (#533). On "Read from the portal" a CSV file is chosen, or dropped on the
  page: until now it had to lie in a folder of the computer that reads, and nobody can put one into a
  folder of the live site. At once the page says how many students the file has, how many of them the
  site does not have yet, and how many it has in another program or section. One press then reads exactly
  these, and adds who is new. It stops and goes on beside the list of all students, which stays as it is.
- **A wrong file is refused before anybody is read** (#533). The page names the lines that are wrong and
  says why. `scrape_students --csv` goes by the same rules now: a number without seven digits, a program
  that is not read from the portal or a section other than M and F stops it before anybody is read. It
  also takes files it refused before: with more columns than the three, with a semicolon or a tab
  between them, or saved by Excel on an Arabic Windows. The file that the dashboard makes of a list from
  Oracle leaves out numbers without seven digits, and counts them.

### Services of the departments: training letters

- **The question before the switch is seen whole** (#532). On "Student services" a head with one
  department pressed the switch, and the table cut the question off and slid the department out of
  sight. Since the new look (#520).
- **After every press it is in sight what came of it** (#534). In the settings "Saved." stands right
  above the part that comes next. On a phone both were hidden under the bar of the page, and after the
  last part the button to the switch was out of sight; now the page begins with it. Where something is
  missing or wrong, the page goes to the first marked field and it can be typed in at once: in the
  settings, in the form of a student and in the answer of the committee. Before, it stood at the top
  and the marked field was further down.
- **A chosen picture is not lost without a word** (#534). Where another field was forgotten, the page
  asks for the signature and the stamp again. Before, both were gone and nothing said so, and a letter
  could go out without its stamp. The last day of the signature now starts with the day until which the
  letters are valid, and the stamp says that it is optional.
- **"See it as a student" is whole before the dates are saved** (#534). It shows the suggested ones.
  Before, it said "Letters closed on {day}."

## 2 January 2027

Three releases went online on this day:

- **A0102** (commit `f443a274`, no migration): "Term setup", the page that leads through a new term's
  timetable, with its teachers (#517, #522). Section Planning counts as Generate does (#516), and a
  reading of the portal goes by the letter of a course, not by its old mark (#519).
- **B0102** (commit `84777490`, migrations `0114` and `0115`): the new look of every page
  (#520), the Instructors page on a phone (#523) and the second question to the solver (#524). Reading
  the students on the live site (#521) went along, switched off.
- **C0102** (commit `49a2ee93`, migrations `0116` and `0117`): the department that teaches a course names
  its teachers, once for everybody (#528). Three older faults are repaired (#530), and so are the dots
  under an Arabic name (#527). The lists of sections from the portal (#529) went along, switched off.
  Both portal buttons, this one and the one for the students (#521), were switched on for the owner's
  account at 14:48.

At 15:57 the training letters (#498) were opened to the heads of department: each of them fills in the
settings and switches on their own department. Until then its students see nothing. Since 16:53 an e-mail
tells a student that there is an answer (#499), at most 60 a day.

### A new look for every page

- **Every page is drawn anew from one set of parts** (#520). A white working surface, thin lines in
  place of cards, one green for the main action and for what is chosen, other colours only for a state
  or a clash. What the pages do, who may see them and how anything is worked out has not changed
  (ADR-040). The rules and the parts are in `docs/DESIGN-GUIDE.md`.
- **The work begins at the top of the page** (#520). Explanations stand behind an information sign, and
  a page has one title, one line of filters and one main button. On a computer a pressed row opens
  beside its list; on a phone it opens its page.
- **A student finds everything they asked for on one page, "My requests"** (#520): timetable requests,
  reports and questions about the timetable, questions to the advisor and training letters, each with
  its result on top and the next step under it. The addresses of the two old lists lead there.
- **A phone has the five places a student needs at the foot of the page** (#520).
- **Every page loads about 100 kB less** (#520). The style sheets are a third of what they were.
- **The first page of an advisor shows who waits longest and what for** (#520), the one of a head what
  waits in the department and since when.
- **The menu is in groups and shows each person only what their roles open** (#520). The five large
  tools (timetable workspace, four boards, graph, exam timetable, exam student lists) start with it as
  a narrow strip of icons.
- **A page prints whole** (#520): without menus and buttons, and light also when the screen is dark.
- **Names are easier to read** (#520). A course or a person whose name is stored in capitals, or
  stretched in Arabic, is shown in normal letters. Nothing stored changes.
- **Two fonts are left: Inter and Noto Naskh Arabic** (#520). Until they have come, a computer shows
  letters of the same size in their place, so nothing jumps. Names of courses and people in the other
  language stand on the side of the page they are read from.
- **What was begun is not lost** (#520). An answer or a choice of roles begun beside a list stays when
  another record is saved, for half an hour in the same tab. It goes at the next sign-in, and it never
  covers what a colleague has changed meanwhile: the page says who changed it. The times being edited
  in the workspace stay on the way over "All timetables".
- **A clash in a student's request names the sections that would solve it** (#520). Until now the page
  of the staff did so only where the section asked for was full, closed or gone.
- **Small things that did not work, and do now** (#520): a superuser can make a timetable without a
  side again while the access roles are on, the repair of a whole timetable finds a course by the code
  it shows, the first page counts every open request, also those of another term than the planned one,
  and an advisor with two accounts is always called by the name on the older one.

### Setting up a term, step by step

- **"Term setup", one page for what a department decides before a timetable** (#517, #522). First the
  term, the side and the programmes. Then the courses of the electives, the sections with the most
  students in each, and who teaches them. At the end the Generate window opens, filled in. The page
  keeps nothing of its own: it shows and saves the same values as Section Planning, the timetable
  workspace and the Instructors page (ADR-038).
- **Every elective says who needs it** (#517). Beside each course stands how many of those students can
  take it. The numbers follow the choice before it is saved. "Elective courses" in the timetable
  workspace has the same lists.
- **A limit shows what it does while it is typed** (#517): "3 → 4" sections. Nothing is saved until the
  button is pressed. If somebody else has changed the same number meanwhile, the page says so first.
- **The step of the teachers says how many sections still have nobody** (#522). Beside each teacher of a
  course stands how many of its sections they would get, and next to the courses the weekly hours of
  everybody named. The numbers follow each change before it is saved. They go by the limits that
  Generate goes by. Courses that other departments teach stand apart and do not count as missing a
  teacher.
- **Whoever may look but not change gets the same steps without the fields** (#517).
- **On a phone the buttons of every confirm window are high enough for a finger** (#517).

### The department that teaches a course names its teachers

- **The teachers of a course are named once, for the students of every department** (#528). Until now each
  programme had a list of its own, and the department of the programme filled it in. Now Computer Science
  names who teaches CS111, and each timetable shares its sections out among them, by their times, their
  weekly hours and what fits. Men and women keep separate lists (ADR-042).
- **The other departments see the names** (#528), on the Instructors page and in "Term setup", with the
  department that chose them. A timetable of Information Systems now has the teachers that Computer
  Science named, where it had none.
- **A course of another college keeps a list for each department** (#528), which looks for the teachers of
  its own students.
- **The Instructors page goes by department** (#528): first the courses it teaches, then those of other
  colleges, then those of the other departments. One programme can be shown alone.
- **"Change teacher" in a finished timetable offers a course's own teachers** (#528). Whoever names them
  may still take anybody.
- **Nobody is lost in the change** (#528). Where two programmes had different teachers for a course, all of
  them are on its list now. So a department may find people there whom another one had named, and can
  take them off.
- **Nothing lies over the buttons at the foot of "Term setup" any more** (#528): the heads of its tables
  passed over them, and on a phone with Safari the words that say what is not saved yet.

### Who may teach a course

- **Two people who change the teachers of one course no longer overwrite each other** (#522). The
  second one is told, and nothing of theirs is saved over the other's list. On the Instructors page
  they see the new list; in "Term setup" their own changes stand on it, ready to save (ADR-039).
- **"Assign to N courses" on the Instructors page adds the teacher** (#522). It used to take everybody
  else off these courses without a word.

### How many sections a course gets

- **Section Planning shows the sections that Generate makes** (#516). The two counted differently: 95
  sections for the women of IS and IS2 on the page, 76 in their timetable. Now there is one count
  (ADR-037). Projects, training and the courses numbered 101 never stand on a timetable, so they have
  a number of their own, "Not on the timetable", and come after the total. An elective without a
  course stands in the plan under its own name, as in the timetable. In a new timetable an elective
  has its own hours (until now always three), so one of four hours gets classes of 25, not 40.
- **Both Excel files go along** (#516). The totals are those of the timetable, what is apart has a
  table of its own, and the column "Status" says which rows that is.

### The Instructors page

- **The page can be used on a phone** (#523). It showed four columns there: no teacher of a course
  and no button. Now every row is a card with everything on it, large enough for a finger. The bar
  for the ticked courses stays in sight, and the window to choose a teacher in stands at the top
  and ends where the keyboard begins. On a touch screen of any size the buttons and fields for the
  courses are larger.
- **The window to choose a teacher in stays open while its list is scrolled** (#523), with the wheel
  or the arrow keys: it closed at once. It is whole on the screen now, for the lowest rows too.
- **Ticking a course no longer moves its row** (#523), unless the whole list fits on the screen: the
  bar that comes above them pushed all rows down. On a phone a row that the bar would cover moves
  out from under it. In Arabic that bar runs from the right now.
- **Nothing empty follows the page** (#523). For some programmes it could be scrolled on for several
  screens.
- **The page begins with the side a person works for** (#523). For a head of the women it began with
  the men, and so with a refusal.
- **The courses shown are always those of the chosen programme and side** (#523). On a slow
  connection, after two quick changes, those of the first one could stand there.

### Reading the students on the live site

- **"Read from the portal" needs no scraping computer** (#521). You sign in to the portal in your own
  Chrome. A small helper there fetches the study plan and the timetable of each student, and the page
  stores them as every scrape does: one student, after a look at what is new, or all of them, one after
  the other. It is switched off: nobody finds it until the server's settings name who may use it
  (ADR-041).
- **It stores nothing where that would do harm** (#521): not without a backup of last night, and not
  once the results of a term are out, until the next term is the planning term.
- **An older copy never replaces what was read later on the live site** (#521). Each student has the
  time of the last reading. The files made from the local copy leave out whoever was read later online, and
  a release seed is refused. Files made with the older program have to be made again.

### The lists of sections from the portal

- **One press brings the college's two lists of sections** (#529). On Sections Import *Fetch both lists*
  takes those for men and for women from the portal, in the place of two pages saved by hand. You sign in
  to the portal in your own Chrome, where the small helper of "Read from the portal" fetches them. Then
  each list is previewed and stored as a file is. It takes the next term as soon as the portal has lists
  for it, and until then the running one, and says so. It has the same switch as "Read from the portal",
  and is off (ADR-041).
- **While sections are being stored, the file and the choices beside it stay as they are** (#529). Until
  now another file could be chosen meanwhile, and the page then showed the result beside the wrong name.
- **A teacher's name is not broken into letters in a narrow window** (#529). On Sections Import, in a
  window of some 1,050 pixels, the column of the teachers had no room left.

### What a reading of the portal stores

- **A course passed at the second try is passed at once** (#519). Of a course taken again the portal
  shows the new letter first, and beside it the old mark until the new one is posted. The site went
  by the mark and called such a course failed: 50 courses of 47 students when the results of 1448,
  term 1 began to arrive (seen in a practice copy; nothing online was wrong). Now a passing letter
  is a pass, and the old mark is not shown as the new one.
- **An incomplete course (IC) is not a failed one** (#519). Whatever its mark so far, it has no
  result yet: it is "Studying" while it is in the student's timetable. And whoever has passed a
  course before keeps that while they repeat it.
- **Students with their last academic warning are read too** (#519). The list of who is read from the
  portal left three of them out, although they study like the others.

### The timetable workspace

- **A shortcut of the solver can no longer make "proven best" one too high** (#524). "Best seating",
  the proposed moves and Optimise ask a solver (HiGHS) whether a better seating exists. Its shortcut,
  the presolve, can answer "none" although there is one: 3 times in some 8,300 questions, on copies
  of real timetables with seats taken away. No wrong number on a page is known. But before the best
  number goes up by one, the question is now asked again without the shortcut.

### The four boards

- **The field "Add a teacher by name" is gone** (#530). It had saved nothing since June 2026, when the
  address it wrote to was taken away. Teachers are given on the Instructors page and, in a finished
  timetable, with "Change teacher" in the Timetable Workspace. Where one teacher per section is switched
  off, the line "Teachers" goes with the field. It always said "None" there, while the class times under
  it name whom they have.

### Exam timetable

- **An Arabic name keeps the dots under its last letter** (#527). The name of an opened timetable lost
  them in the bar of the page, on a phone and, where the page is in English, on a computer too.

### The audit log

- **The newest records are checked for changes, not the oldest** (#530). The check takes 2,000 records,
  and it took the first ever written, so a change to a later one was never seen. Now it takes the
  newest, each against the one before it. The page and the first page say which records were checked.

### The reports

- **The address of a report reads the join year as its page does** (#530). In a link kept from before or
  typed by hand, `1445` found nobody, and a word that is no year gave a report on everybody. Now `45`,
  `1445` and several years are read alike, and anything else is refused with a clear message, as the
  pages do at the field.

### For whoever works on the code

- **A page test can tell two buttons apart** (#525). For the comparison of Node, every button of a
  test page was equal to every other, so a test of which one has the keyboard passed with any of
  them. Now an element equals only itself, in all files of `tests/frontend`. All comparisons that
  there were hold.

## 1 January 2027

Four releases went online on this day:

- **A0101** (commit `9b0c6f6e`, migrations `0106` to `0108`): the tick "Avoid late classes", which can
  be used at once, and the training letters. They are switched off: nobody sees anything of them
  until the owner says so.
- **B0101** (commit `c07ff345`, no migration): an advisor keeps their students (#506).
- **C0101** (commit `2e354a8d`, migration `0109`): the recommended courses (#512), the teachers of a
  finished timetable (#510) and the pages of the accounts after a way back (#509).
- **D0101** (commit `2488db84`, migrations `0110` to `0113`), late in the evening: elective lists (#513)
  and section limits (#514) of their own for men and women, and fewer database questions on the
  pages of the planners (#515).

### Recommended courses

- **An elective that is being taken is not asked for again** (#512). A student registers in CS486 to
  meet CS2, "Program Elective II". The record calls CS2 "not taken" until the result is in, so the
  list of recommended courses named it again, this term and the next, and a seat was planned for
  it. Now it is left out, and its hours go to the next course in line. The same holds for free and
  university electives. Everything that goes by that list follows: both planners, the number of
  sections, Generate and the report on too few hours. In the data of 3 December this is 352 students
  for 1448, term 2. The planners say beside the elective which course is being taken for it, in the
  next term too. Once a failed result is read, the elective is asked for again.
- **The "Action Plan" has the same rule** (#512). The page Student Recommender puts that plan
  together by itself, so it went on naming such electives. It calls them "Studying" now, under the
  name of the course: "CS486 (CS2)". The plan as a file says the same.
- **Whoever takes an elective of their next level now stays a regular student** (#512). Nobody asks
  them for it in the next timetable any more, and that must not count as a course they leave out:
  the student groups and the order of seating go by the regular students. In the three newest
  drafts of 1448, term 2, that is three or four students more each. A few numbers of their plan view
  are other ones for it; no class moves.
- **A page of the planners asks the database once which electives are being taken** (#515). It needs
  the answer in up to four places and asked each time. What the pages say is the same.

### The electives of men and women

- **Men and women have elective lists of their own** (#513). The courses of an elective (AI1, IS2 …)
  were the same for both. Now each side has its own list for every term: in Section Planning, in
  the timetables, in the exam timetables, in the reports, in what students are advised to take
  and in their own planner. Each side starts with the list there was. Migrations `0110` and `0111`
  add one table and fill it (ADR-035).
- **One window "Elective courses"** (#513) on both timetable pages, with a switch for men and women.
  Two people who change the same list no longer overwrite each other: the second one is told.
- **A head of the men or of the women may now save the electives of their side** (#513). Before, it
  took a role for both.
- **Generate makes a timetable for the men or for the women, no longer for both at once** (#513).
- **`manage.py term_electives`** (#513) takes the lists that were typed online to the local copy.

### The most students per section

- **Men and women have section limits of their own** (#514). The most students in a section of a
  course was one number for both. Now a programme says it for its men and for its women: in Section
  Planning, where the limits of the chosen section are shown, and in DB Admin's "Programme
  Capacities", where both stand side by side. Each side starts with the number there was. Migrations
  `0112` and `0113` add one table and fill it (ADR-036).
- **The courses chosen for an elective can have a limit too** (#514). Section Planning lists them
  below their elective. Until such a course has a limit of its own, it goes by the one of the
  elective, as before. An elective without a course says so.
- **Reading in a study plan keeps the limits** (#514). "Replace" used to take them away without a
  word. A file with a column `max_capacity` sets them, for men and women alike.

### The timetable workspace

- **A finished timetable keeps its teachers** (#510). Naming the teachers of the next term used to
  change the teachers in the timetables of this term, the published ones too. Now a timetable that is
  published, or of this term or an earlier one while a later term is planned, stays as it is (ADR-034).
  Migration `0109` adds two columns.
- **"Change teacher"** (#510) gives one section of such a timetable another teacher, after it is
  published too. The list has this course's own teachers first and can be searched by any part of a
  name. It points out who has another class at that time or does not teach then; the choice is the
  person's. It shows when somebody else has changed the teacher meanwhile.
- **"Avoid late classes", a tick in the Generate window** (#500). It is off unless staff tick it. With
  it fewer classes on campus start at 15:45 or later. On copies of the data of 1448, term 2,
  55 % of the students had a class at 16:00 or later without it and 27 % with it. Seats come
  first, but students may wait a little longer between classes. The choice stays with the
  timetable, so Optimise and a copy keep to it, and the result says how many late classes are left.
  Without the tick every timetable is built as before. Migration `0108` adds one column.

### Accounts and roles

- **An advisor keeps their students, whatever roles they are given or lose** (#506). Who advises whom
  is what the university's portal says, so only the data from the portal changes it (ADR-033). The
  People page shows the advisor's number and students as a fact; the button "No advisor" is gone,
  and the role Advisor of such an account cannot be switched off or end on a day. An account that is
  nobody's yet chooses from the advisors without an account.
- **Students are not assigned to an advisor by hand any more** (#506). Advisor Admin could do it from
  CSV rows or one by one. Nobody had used either. Creating an advisor and Seed Advisors stay.
- **`manage.py access link`** (#506) corrects, on the server, an account that was given the wrong
  advisor.

### Services of the departments: training letters

Off on the live site until `EXTENSIONS_ENABLED` is set there, and then off in every department
until its head switches it on. Migration `0106` adds nine tables and the role of the training
committee.

- **A student asks for an official training letter on one page** (#498). The page says which
  conditions are met. The letter stands beside the form and follows what is typed. A student can ask
  for one general letter and for letters to companies by name. Where our copy of the record is older
  than the portal, or an exception is needed, the student says so and still sends the request.
- **The training committee approves with one press** (#498). The list opens at what waits, and the
  next request opens by itself. Several letters can be approved together after one look at their
  names. A name is put right on the spot, or the request goes back with a reason. What came back
  can be finished after the last day too. The head sees everything, decides on exceptions and can
  withdraw a letter.
- **The signed letter is a PDF at once** (#498), with the number, both calendars, the signature, the
  stamp and a QR. At `/check/` anybody who holds it sees whether it counts, without an account. An
  e-mail address in the text stays on one line (#503).
- **Each department has its own settings** (#498): the summer and its dates, the conditions, the
  words of the letter, the signature and the paper. Nearly everything is filled in already, and the
  page shows the letter and the student's page as they will look. The letter follows while the head
  types, before anything is saved (#502). A text that would not fit on every student's letter is
  refused at once. The head switches the service on or off, and so can the vice dean.
- **An e-mail can tell a student that there is an answer** (#499). It says what happened and where to
  read it, without a name or a number. Off until `EXTENSIONS_EMAILS_A_DAY` is set, because the
  sign-in codes leave by the same mail service with its 300 e-mails a day. Migration `0107` adds one
  column to a table that is new in this release.
- **What the next services need is there once** (#498): requests, letters, signatures, the menu
  lines and the words, in `core/services/extensions` (ADR-030). What a condition means is behind the
  information sign that all pages share (#504).

### For whoever works on the code

- **Two weak tests are repaired** (#505). The nightly run of 1 January was red because of them, not
  because of the site. One measured a page before its stylesheet was there. The other file kept
  its 568 pages in memory until its end: 4 GB, the limit of Node, and now about 1.

### After a way back to an older release

- **The pages of the accounts go on working** (#509). A release may bring a new role. Until now,
  after a way back to an older one, the list of accounts and the page of whoever held that role
  failed. From this release on, a role that the release does not know gives nothing there, is shown
  by the name it is stored by, and stays on the account.

## 31 December 2026

The teacher's weekly limit is online since release **G1231** (31 December 2026, commit `a3b42036`,
no migration), the planner's one sentence for a plan over the limit of hours since **F1231** (the
same day, commit `a3a34ec3`, no migration), "Build my timetable" on one screen since **E1231** (the
same day, commit `9166cfb6`, no migration), the student's graduation page and the Excel with one
column for each period since **D1231** (the same day, commit `fc37588d`, no migration), the sheets
of teachers for each department since **C1231** (the same day, commit `c1960483`, no migration), the
steps of the student planner since **B1231** (the same day, commit `e3adf98c`, no migration), all
the rest since **A1231**.

### The student's graduation page

- **"When do I graduate?" is one answer** (#490). The page shows the term in which the student
  graduates with the registered courses, how many terms are left, and the courses of every term until
  then. A second plan stands beside it only where the recommended courses end sooner. It marks what to
  add and what to leave out, and every course to add has a section open to the student. A student who
  is registered in nothing, or whose registered courses lead to no end, sees the plan with the
  recommended courses alone. An elective is shown by the courses that the department chose for it.
  The figures, notes, map and switch of the old page are gone; the staff's graduation page keeps them.
- **The forecast counts programme electives by the half of the year** (#490). The registrar files every
  elective under the first free row of the plan, so the number of an open row does not tell when it
  can be taken. Now each half of the year gets as many programme electives as the plan has there
  (ADR-027). 20 students graduate one term sooner in the forecast, nobody later. And a course of
  another college with the same hours, like ENGL113, is no longer counted as a programme elective.
- **Nobody is shown a later graduation than necessary** (#492). The forecast filled one term after the
  other and did not look ahead. So an elective that can wait could take the place of a course that
  runs once a year, and the graduation came a term too late. Now it looks ahead (ADR-028). 73
  students graduate one or two terms sooner in the forecast, nobody later, and all other plans stay
  as they were. The lists of recommended courses did not change. The staff's list "Missing High
  Priority" uses the same forecast, so for 41 students other courses are named as the ones that
  bring the graduation forward.

### The Excel export of a timetable

- **The Excel shows one column for each period of the day** (#491). The sheets of teachers and rooms had
  a column for every start time. So a class at 10:45 and one at 10:50 stood in two columns, and a
  break of ten minutes could look like free hours. Now the classes of one part of the day stand in
  one column, and a class whose time is not the column's prints its own in red. A class that takes
  more than half of two periods is drawn across both, where the second is free. The term sheets
  follow the same rule. It works with any list of times, also for the women's timetables that start
  at 8:30: the periods come from the timetable's own slots. An evening column is there only where
  there is an evening class. A class that was moved off its slot stands where it really is, however
  far that is. In every week pink now means one thing, two classes at the same time: no course has a
  pink colour any more. Times, rooms and teachers did not change, and the screens stay as they were.
- **The Excel export has a sheet of teachers for each department** (#487). The sheet
  "Instructors" stays as it was, with every teacher of the timetable. After it, each department has a
  sheet of its name, with its own teachers and their whole week, also the classes they give to other
  departments. Teachers without a department are on a last sheet, "No department". The file of one
  plan adds only the sheet of its own department. The department is the one on the instructors page;
  while nobody in the timetable has one, nothing is added.

### The student planner

- **Over the limit of hours the page says once what follows from it** (#495). The card of the courses
  says by how many hours the plan is over the limit; that the timetables will leave a course out stands
  only beside "Show timetables".
- **On a computer "Build my timetable" is one screen** (#493). Choosing courses and comparing
  timetables each fit the window, whatever its size: the courses, the week, the timetables, what
  changes, the graduation and the buttons are in sight together, and the page does not scroll. The
  week draws its hours as large as the window allows, and a list that is too long for a small window
  scrolls alone. Rows and buttons are lower for a mouse and stay large for a finger.
- **The courses stand in one column** (#493): the student's own on top, the ones to add under them.
  So the week held now has the rest of the screen, without a press.
- **The page says less** (#493), on a phone too. The three answers about the sections look alike and
  say only their names: "Keep my sections", "Try other sections too", "Choose sections myself". An
  information sign beside each explains it, to a mouse, a finger and the keyboard. The sentence
  about the page and the note on the free seats stand behind such a sign too. The line about the
  student is two facts, the hours registered and the terms to graduation. The card of a timetable no
  longer lists its days and class times, which the week beside it shows, and a course no longer says
  how many sections it has. A course name written all in capitals is read in normal letters.
- **"Build my timetable" is one step at a time: choose courses, compare timetables, send** (#486). Only
  the step the student is at is on screen, and the button for the next thing to do is always in
  sight at the foot of the window. One question is asked for all registered courses: keep my
  sections (as before), or try other sections too. Choosing the section of one course stays, one
  press away. Each timetable is a card: days on campus, the week as a strip, when the last class
  ends and how many sections change; no two cards read the same. A full course leads to asking for
  a seat, and "Add it anyway" keeps the old way. Progress and GPA are no longer shown on this
  page; GPA is on the student's home page. How timetables are made and sent did not change.

The rest is online since release **A1231** (31 December 2026, commit `e6d36a30`, last migration
`0105`). The three switches of the planner for several departments
(`TIMETABLE_SAME_TIME_TEACHERS`, `TIMETABLE_DEPARTMENT_SECTIONS`, `TIMETABLE_GROUP_WEEK`) are off in
the code and **on on the site** since the same morning: where a point below says "switched off", it
says how the code starts, not what the site does.

### The timetable workspace

- **A teacher's weekly limit is obeyed** (#496). "Weekly limit (hours)" on the teachers page was only
  shown. Now the planner never gives a teacher more credit hours than that, with every section
  counted. A section nobody can take inside the limits stays without a teacher. A blank is no limit,
  and no teacher has one today, so nothing changes until numbers are typed. The rules of 15 classes
  a week, 3 a day and the most sections of a course stay.
- **A course is placed on one board only** (#471). Generate put a course on the board of its own term,
  and a second time on an earlier board when most of its students were there. The same section
  then had classes at two times of the week. A timetable that is saved already stays as it is;
  a full rebuild puts it right.
- **Students wait less on a timetable of several departments** (#472). After everybody has a seat, the
  page moves students between the sections of a course so that regular students wait less between
  classes. On a large timetable this step worked for 40 seconds and changed almost nothing. Now it
  takes a few seconds and finds the best answer, or one very close to it: on a copy of timetable
  82, regular students wait about an hour and a half less a week, in the same classes with the
  same seats. Nothing about classes, rooms or teachers changes, and a timetable of one department
  is solved as before.
- **Generate keeps the best of the timetables it finishes** (#473). It makes up to three whole
  timetables, with the English sections split in another way each time, and keeps one. It used to
  keep the first whenever a later one gave a single teacher a longer week, also when the later one
  had a seat for many more students. Now they are ranked: first by the students without a seat in
  a main course of their programme, then by the teachers without a free day and their waiting. The
  students' waiting comes after that, with the seats missing in general courses and a few in
  shared ones.
- **The student groups of a large timetable show far fewer clashes** (#482). A timetable of eight
  programmes has too many possible weeks for the exact choice, so the page let one group after
  another choose and marked clashes that were not needed: 5 of the 47 groups of timetable 82. Now
  the groups exchange their sections, two thousand times, and keep what is better: 1 of 47. The
  programme Excel and split view show the same groups. They are ready in under two seconds instead
  of about five, and the site needs much less memory for them. The other 76 timetables online keep
  exactly the groups they have.
- **Two sections of one course may be at the same time when their teachers differ. Switched off.**
  The planner, the boards, the Move window, Repair and the check before publishing now know who
  has each section. In a course with more than three sections, each two without a name count as
  one teacher's; with three or fewer, a section without a name stays apart from all others. The
  two sections of one teacher stand back to back where the week allows it. A name a person typed
  never changes, and a move by hand is never refused. Nothing on the site changes until
  `TIMETABLE_SAME_TIME_TEACHERS` is set. No migration. The rule is in
  [docs/TIMETABLE-CONSTRAINTS.md](docs/TIMETABLE-CONSTRAINTS.md), section 1.5.
- **Each department opens the sections of its own students. Switched off.** In a timetable of
  several departments Generate counts the students of each department by themselves, with the
  department's own limit. The few left over take free seats in another department's sections; from
  half a section on, one more opens at home. A section's own students get its seats first. The
  boards and lists show the department of a section, the new window "Departments" adds up the
  sections and seats of each one and says where a limit a few seats higher saves a section, and
  Section Planning counts the same way: with no programme chosen, its list of limits names
  each department's own where they differ. Nothing on the site changes until
  `TIMETABLE_DEPARTMENT_SECTIONS` is set, which needs the switch above. Migration `0105` (one new
  table). The rule is in [docs/TIMETABLE-CONSTRAINTS.md](docs/TIMETABLE-CONSTRAINTS.md), section 1.6.
- **A head of department works in a timetable of several departments. Switched off** with the change
  above. Such a timetable was open to a superuser only. Now somebody with a role in one of its
  departments sees all of it: how many students, never which ones. The head and the timetable
  committee of that department move, lock, add and remove its sections and set their limits.
  Generate, Optimise, Repair, publishing and everything else that concerns the whole timetable
  stay with a superuser, and the pages say so.
- **The week is planned group by group. Switched off.** Generate built a week course by course and
  then moved one or two sections at a time. For a timetable of several departments it now also plans
  whole weeks: the regular students of a department and programme who need the same courses
  together, each group with one full week without a clash, and then everybody else. The two
  sections of a teacher stand back to back, and each teacher keeps a free day where the hours
  allow one. The week that is better by the usual ranking is kept, and the result says how many
  groups were planned and which teachers can have no free day. Whoever still has no seat gets one
  when seated students can change section for it. The steps that come after take no student's seat
  to save waiting, and no class's room. A timetable of one department is built as before.
  Built three times on private copies of timetable 82: at most one request of 5,388 had no seat
  (2 to 8 without this switch), regular students waited 36 minutes less a week, irregular ones 23,
  and Generate took a little more than half the time. Nothing on the site changes until
  `TIMETABLE_GROUP_WEEK` is set, which needs the switches above. No migration. The rule is in
  [docs/TIMETABLE-CONSTRAINTS.md](docs/TIMETABLE-CONSTRAINTS.md), section 1.7.
- **The lab of a course is at the hour of its lectures. Switched off** with the same-time rule. A
  new timetable has seven class times for lectures and five for labs. Generate, Optimise, Repair
  and the list of weeks for a section added by hand take the lab at the same place of its own list:
  lectures at 13:00 have their lab at 14:45, and lectures at 16:00 have it at 09:00. With
  `TIMETABLE_SAME_TIME_TEACHERS` set, the lab takes the class time nearest to its lectures. Without
  that rule this would cost a large course its places: no two of its sections may be at one time,
  and there are five lab hours. Where the two lists go together place by place, as in timetable 82,
  nothing differs. A saved timetable does not change. No migration.

## 30 December 2026

All of this is online since release **B1230** (30 December 2026, commit `f680f3d9`, last migration
`0104`). A1230, the first try, stopped by itself before the switch because of the timetable that #474
repairs; the version online did not change then.

### The timetable workspace

- **The Generate window is new, and class times can be saved under a name** (#470). The window shows a
  picture of the day beside the choices. Class times are chosen from a list: the default ones,
  those of the open scenario, and every list somebody saved. A new list starts as a copy, is
  changed row by row, and is there the next time, for everybody who makes timetables. Only the
  person who saved a list, or a person with the college settings, changes or deletes it; a
  timetable already made with it never changes. Migration `0104` (three columns, one rule).
- **The student groups of a very large timetable.** A timetable of eight programmes at once had
  no student groups (#474): the boards said that they could not be chosen, and the Excel per plan
  packed its sheets by time. Such a timetable is now worked out one group after another. Every
  timetable that had its groups keeps exactly the same ones.

## 29 December 2026

All of this is online since release **D1229** (29 December 2026, commit `80c7fb14`, last
migration `0103`). It came in four releases on one day: most of it with A1229, #463 with B1229, #464
with C1229, and #467 and #468 with D1229. The last three brought no migration.

A1229 brought the migrations `0102` (the last day to change registration) and `0103` (the courses
that students need). Two things have still to be done in the site itself, with step 1 of the
[change of term](docs/CHANGE-OF-TERM.md): the two college pages with the seats are uploaded, again
every few days while students register, and a superuser enters that day once the planning term has
moved. Until then students see no free seat, and a request that waits says that the day is not known.

### Signing in

- **Staff sign in with their username or their email** (#468). The sign-in page takes either, with the
  same password; capital letters in the email do not matter. The email is the one on the
  account, which only an administrator sets. Wrong passwords are counted together, whichever of
  the two was typed. An email that two active accounts share opens neither of them, and nobody
  can choose somebody else's email as their own username. Students still sign in with a code.

### The timetable workspace

- **A section can carry any name** (#463), such as the registrar's M26. The program knew only S1,
  S2 and so on. Beside sections with other names it counted as many that do not exist, charged
  teachers for some of them, and a rebuild placed those instead of the real ones. Now "Optimise",
  a rebuild and the list of what is still to be placed use the names that the sections have. A new
  S-number is made only for a course that has fewer sections than planned. A course with the
  ordinary numbers S1, S2, S3 gets the numbers it always got. Two things differ there. A rebuild
  brings back the sections that stood on the boards, and no longer one that was taken off instead.
  And a section that is locked on one board is not placed a second time on another.
- **The timetable workspace is in Arabic on the Arabic page** (#464). What was still English there
  now reads in Arabic, in the words of the split view: the window with the result of a run, the
  tabs of the levels ("المستوى 4"), what the server says about a time, a room or a refusal, the
  suggested moves, the electives, and the card that follows a run. The arrow from before to after
  points to the left. Names a person typed, codes and a program error stay as they are, and the
  English page is unchanged. The words that both workspace pages use stand in one file,
  `static/js/timetable-said.js`.
- **The window "Add course / section" looks like the other windows** (#467), on both workspace
  pages. Its fields stuck out at the side and its buttons had no style. It now has the title with a
  cross, the fields and the buttons of the site, it fits a phone, and its red line shows only when
  something was refused. What can be entered and what is sent are unchanged.
- **An Arabic count follows its word** (#467): "التحذيرات: 1", where it read "1 تحذيرات". Both
  workspace pages put the number first in about 45 places, and the word then had the wrong form for
  most numbers. The English pages are unchanged.

### What a whole college asked for in the trial of 28 December

- **A request says who has it, what comes next and until when** (#457). The student reads the name
  of their advisor or of the department, whether the request was opened, from which day it counts
  as late (three working days), and the last day to change registration. After that day no request
  is taken any more, and the planner says why. "My requests" has a line of its own in the menu.
- **Free seats, and the other sections** (#458). The planner, the page of a course and the page of
  a request show the sections that are open to the student, when they meet, and how many seats are
  free. Timetables are made without full sections, unless the student has or chooses one. Staff
  read beside a request which other sections would do. For students the numbers count for seven days
  after the upload of the college's page. Without them the timetables are those of before.
- **"I need this course"** (#460), on the page of a course that has no section for the student, or
  only full ones. Where the seats are not known, the page asks the student to look in the portal
  first. It registers nobody and keeps no seat. Whoever asked for a course and was told that its
  section is full counts without a press. Heads, general advisors and the vice dean read how many
  students find no seat, by course, programme and side, without names. The home page tells the
  student when there is a free seat.
- **The main figures on the first page** (#455) of heads, general advisors and the vice dean: how
  many students wait, how many of them are in their final term, how many have waited for three
  working days or more, how many seats are short, and how many students find no seat (#460). Each
  number opens what it counts.
- **Electives that a newer plan takes from the older one ask for what comes before them** (#459):
  AI2 from AI, and so CS2, CYP2, DS2 and IS2. The student planner, the checks beside a request,
  "Move students" and the forecast of a planned timetable had let them through.

### The timetable split view (#456)

- **It suggests moves again.** On the tab "Issues", the fix queue and the guided fix for a time
  clash had found nothing on any real timetable since June. They accept a time only when they know
  what it does to the students, and they never asked the server for that. Now they do, once for
  each class. Each suggestion moves one class. They offer no blocked time, and they leave out
  protected and English classes. On a timetable that is published or open to view only they offer
  nothing.
- **"Apply" asks the exact analysis about that very move first.** If the class has not been
  analysed yet, this can take some seconds. When somebody would lose a course, the move is not made
  and the next best time is offered. When there is no answer, or the timetable has changed
  meanwhile, nothing is moved either. The page says why.
- **The page says when a move could not be fully checked.** The analysis cannot judge every move:
  there are too many students, there is no time left, or no room. Such a move is still made, for
  what the server has said it does to the students. A line on the offer says so as soon as the page
  knows it. When the move is made, the message is a warning with the reason, and the same words
  stay above the tabs "Issues" and "Selection" until the timetable changes again. A move that was
  checked has no such note.
- **The guided fix no longer says no too early.** It says "Building a guided fix..." until the
  exact analysis of the class is back, and the fix queue waits for it, too. Then the answer comes,
  also when the analysis failed. A time where the analysis finds that somebody would lose a course
  makes way for the next best one. A class that is pressed meanwhile stays selected.
- **No answer is not a "no" any more.** When the server cannot say what a move does to the
  students, the fix queue and the guided fix say so, and why.
- **Each tab shows its own list.** With slow answers, or when a class was pressed while the side
  panel was closed, a tab could show the list of another one and keep it. A tab now starts with
  "Loading…", and a list is drawn only under its own name.
- **Names are no longer cut on the English page either:** the tabs of the side panel, the numbered
  targets over a table, and the names of the electives. In both languages a long course name on
  the tab "Students" now has a tooltip.

## 21 to 28 December 2026

All of this is online since release **D1228** (28 December 2026, commit `51f72f64`, last
migration `0101`).

The repairs marked #452 were found by a trial with a whole college: 100 students, 12 advisors,
five heads, two general advisors and the vice dean, all made up, at work at the same time on a
private copy with PostgreSQL.

### For students

- **A new planner.** It starts from what is registered, says why a course cannot be added, and
  compares whole timetables with each other (#381, #388).
- **Send a timetable to the advisor.** The student reviews and sends it, the advisor registers it
  in the university portal and answers each change, and the student confirms. On for every
  student (#383, #384, #387, #388).
- **Which section to change so that a course fits.** Where every section of a course clashes, the
  staff planner, the student planner and the AI adviser name the one or two registered sections
  that could change, with the new times and what the week becomes. The planners also say when
  another new course would have to go for it. In the staff planner this replaces "Suggest swaps
  (not available yet)". In both planners one button tries the change. Nothing is registered by
  it, and only the portal shows the seats. "No change helps" is said only when everything was
  looked at. One search does this for every screen, "Move students" included (ADR-020). That page
  now also names a section that might do, where too little is on file to be sure (#429).
- **One look for the week.** The home page, the planner, the requests, "Move students", the staff
  planner, the chat and its Telegram picture show a student's week with one shared drawing.
  Online classes no longer count as a day on campus (#416, #418). A week starts at the hour of its
  first class, and weeks that are compared start together (#420).
- **Only passed courses open others** while the plan is for the running term: in the suggestions on
  the home page and in the AI adviser, as in the planner. The adviser refuses a blocked course that
  the student names, and says why (#421, #422).
- **An elective of the plan is shown as the courses mapped to it**, not as AI1 or DS2: on My
  courses, the plan map and the graduation pages with their Excel file, in the staff planner, the
  dashboard's plan tracker, the group reports, the conflict matrix and their files. Each term goes
  by its own mapping. One that nothing is mapped to yet keeps its own name, as most do in the later
  terms of a forecast. The forecast itself does not change (#427). The AI adviser names the courses
  too (#428).
- **The graduation forecast plans GSE and FE in either term.** It planned them only in the odd
  or even term of the plan, so an elective left over from last term waited a whole year. They
  now take the hours a term has left after the required courses. Programme electives and
  required courses keep the term of the plan. A GS course (GS303) counts for a GSE and not for a
  free elective, wherever a screen names the row a registered course meets. On the local data
  160 of 3,965 students finish one or two terms earlier in the forecast, and one a term later.
  The lists of suggested courses do not change (ADR-022, #434).
- **A shorter academic summary** on the home page: four numbers (#420).
- **Closed sections are not offered.** Whoever is registered in one keeps it (#417).
- **Two courses with one code are told apart** (CS111, CS112, PHYS103), also before anybody has
  registered (#411, #413).
- **Handing a question of the AI adviser to an advisor works.** It failed online every time, and
  nobody saw it: PostgreSQL refuses to lock a row that may be missing, SQLite does not. The tests
  of these cases now run on PostgreSQL, too. No student had met it: the live site had no question
  yet (#452).
- **The page of a course says how many credit hours it requires.** It said "no prerequisites" where
  hours were the only one (#452).
- **The pages in English are in English:** a course's page, the names on the home page, the state of
  a case in the chat, the sign-in page, and why a plan cannot be opened (#452).
- **Sign-in codes** are sent in the background and shared fairly between networks. The page says
  when no code was sent (#377, #380).
- **The AI adviser** answers one question at a time, has a limit for each day, and keeps whole
  weeks within the credit limit (#403).
- **The AI adviser's check no longer holds back correct answers about open sections.** On a copy
  of the data it refused 9 in 10 of the Arabic ones (#429).

### For advisors and heads of department

- **What students ask for.** A new page adds the open timetable requests up. A head of department
  and a general advisor see how many students wait, the department's courses by how many ask for
  them, each section of a course with who wants in, who wants out and the seats short, the
  department's students by advisor, and what stands in the way. The vice dean sees the whole
  college, department by department, and opens any of them. For somebody who only reads requests
  it takes the place of the list in the menu, where nothing ever waits on them. A number that is
  a link opens the very requests it counted, and nothing on the page changes a registration
  (#450).
- **Timetable requests, course by course.** The list has a switch "By student / By course": the
  open requests stand under the section they ask for, the final term and the longest waiting
  first, with what the checks found about each student, how many others want that section and its
  free seats. What a student sent back comes before everything. An advisor also has four figures
  over the list, and three of them open the requests they count (#450).
- **The checks of a request say when a section is full.** They compare the limit with the number
  registered, as the college's page gave them, and say from which day the numbers are. Where a
  number is missing nothing is said of the seats. A request with an answer to every change is not
  called clear any more: the list says that it is not finished yet, or that the student sent it
  back (#450).
- **The page of a case** has words in place of codes, and offers a case only to an advisor who does
  not have it yet. A programme that a role does not reach is refused in Arabic on the Arabic page
  (#452).
- **Move students.** Open a section and see who would gain by leaving it, and why. The page only
  looks; it moves nobody (#409).
- **Advisor portfolio:** sorting, a phone view, and a directory to start from (#368). Every report
  and tool works with the advisor's own students (#376).
- **The menu shows what waits** for the staff, also while it is closed (#395).
- **Recommended courses** are the same everywhere, and only those that a student can take. Only
  students who will come count as demand (#408).
- **Missing High Priority** leaves out students who left for good. A join year can be typed as
  1445 or 45, and the Excel buttons follow the filters (#423).
- **Missing High Priority can show only what shortens graduation.** The filter "Missing other"
  keeps the courses of the other semesters that have an open section for the student and bring
  graduation forward if added to this term's timetable, and says by how many terms. It uses the
  forecast of the student's own graduation page and the sections of the student planner. An
  elective of the plan counts only through the courses mapped to it this term, and is named by
  them. A course that no longer fits in the 19 hours is kept only if it still helps in the place
  of another course, and is marked. The Excel file follows the filter (#426). Every list and the
  Excel file name the courses of an elective, which shows only when the minimum score is set to 0
  (#430).
- **The MRI page is deleted**, with the MRI tab of the Timetable Workspace and every link to them.
  No saved timetable changes, and the conflict lists, the graph and the split view stay. The two
  error pages now use the same Arabic font as the rest of the site (#425).
- **The instructor screens** are limited to the person's own area (#366). With the new roles a
  head of department changes instructors there, and a general advisor only looks at them.

### For timetables

- **The repair panel speaks Arabic on the Arabic page.** In the timetable split view this is "Analyse
  move" with the details of an option, the questions before Approve, Apply and Rollback, and the
  whole-board plan for unresolved students. The reasons and cautions that come from the server are
  said in Arabic, too. What is stored stays English, and codes stay in Latin letters. In both
  languages the number boxes stand two by two in the narrow panel, where their words ran into each
  other, and a course's long key goes on in the next line instead of widening the panel (#445, #446).
- **The rest of the timetable split view speaks Arabic, too.** No English sentence or label is left
  on its Arabic page: the boards and their menus, every tab of the side panel, the fix queue and
  the guided fix, placing a new section, the optimiser's results, the drawer, the windows and the
  notices. What the server says (next actions, publish checks, reasons, refusals) is put into
  Arabic when it is shown; what is stored stays English. Codes stay in Latin letters, and a name
  that a person typed stays as it was typed. A class without a room and a student without a
  programme are said in words. Where the English page cuts a label with dots, the Arabic one shows
  it whole. The English page does not change (#449, #451).
- **Repair in the split view: "Lectures only" works from a lab, too.** "Analyse move" looks for new
  times for the section's lectures and leaves the lab where it is; before, it ended in "Repair
  analysis failed". The times that the board offers for a selected lab are the lab's own, also while
  the panel stands on "Lectures only". Each time on the board now shows the best of its options, and
  before one is applied the question names every class that moves (#442).
- **Rollback of a repair that moved two lectures.** When one lecture had taken the time the other
  one left, Rollback could end in an error and the move stayed. Apply could end the same way (#442).
- **Start one class a few minutes off its slot.** "Change time" (or T) on a class of the timetable
  workspace or its split view gives it another start, alone or with its section's other classes at
  that time. The end moves with it, so the class keeps its length. Before it is saved, the window
  says which classes then clash and how many seats go missing. The class stays in its column with
  its real time on it, and the students' seating, the clashes and the Excel files count on that
  time. It can be locked there. An Optimise first puts back every class that is not, and says how
  many before it starts and when it ends (migration `0099`, ADR-023, #438).
- **Split view shows every class of a cell.** By section number and by programme its tables drew
  one class for each day and time. The others at that time stood nowhere, and nothing said so. Now
  they stand one under the other in their cell, and each is selected, dragged, opened and locked
  like any other. The cell is still blocked once, and a class can be let go anywhere on it. A class
  that no table has a cell for is named above them. On a short screen the last lab times can be
  scrolled to, which they could not before (#439).
- **Student groups.** The programme Excel, the workspace's boards and the split view show each
  level as its groups, one full week each (#369, #371, #372).
- **Repairs.** The analysis really tests its candidates, tries every pair of days, can move two
  sections together, and builds a plan for the whole board. Rollback removes the seating that its
  Apply saved (#360 to #365).
- **Generate** keeps the English morning or afternoon arrangement with the best finished
  timetable (#367).
- **Optimise works on a private copy**, so a stopped job leaves the timetable as it was (#378).
  Each job runs in a process of its own, so the site stays quick meanwhile (#374).
- **Only possible days and times** can be saved. The check before publishing names boards that
  disagree (#406). The Excel shows the right day, time and room of every class (#375, #406).
- **The split view works with the keyboard** and says failures in words (#407). Timetables whose
  teachers have time rules open faster (#373).

### For the administrator

- **The system can hold two terms side by side.** The sections of the next term are loaded beside
  those of the running one and change nothing of it. A change of term is two settings on the DB
  Admin page, weeks apart: first the term that is planned, and when its classes start, the term that
  runs. In between, a student's home page has the week of each term, and the planners, the
  suggestions, "Missing High Priority" and the forecasts are for the next term: they count what is
  being studied as done until its result is in. An exam timetable always reads the students of its
  own term. The AI adviser says which term it speaks of, also while only one is on file, and its
  answer is held against that term before it is sent. The students' registrations go online one
  term at a time. The steps, their order and the way back are in
  [docs/CHANGE-OF-TERM.md](docs/CHANGE-OF-TERM.md) (migrations `0100` and `0101`,
  ADR-024, #440).
- **Sections Import: a report goes under no other term than its own.** The older registrar report is
  stored under the term chosen on the page. Where the report says its term and another one is chosen,
  it is refused before anything is read (#444).
- **Sections Import reads the portal's page of a second term.** The portal prints the term's name
  stretched (الثــــــاني) there, and the page was refused as one that does not say its term (#443).
- **Open the student pages as any student**, without an emailed code, to test the site before the
  term begins. Only for the superusers that `STUDENT_TEST_SIGN_IN_USERS` names; empty, as it is
  by default, the page does not exist. What is saved or sent there is kept in the student's name.
  Empty the setting before real use (#436).
- **Several roles for one person**, each with its own area. Accounts are managed on the People
  page. Switched on online since 25 December (#412).
- **One list of people.** Every name that comes in is compared with it, and a superuser is asked
  when something does not fit (#415).
- **Sections are imported in one place**, the Sections Import page (#414).
- **A proven backup every night**, and a message when something is wrong (#394). Without a fresh
  backup, DB Admin and the section import delete and import nothing (#396).
- **The audit log** also holds staff sign-ins and changes of the term (#402).
- **The same password limits** on every page that checks a password (#379).
- **A content policy** on every page, the Graph page in Arabic, and clear words when a list cannot
  be loaded (#405). Smaller repairs of the accounts list, the reports, the exports and the
  WhatsApp linking (#404).
- **Safari, Firefox and Edge** behave as Chrome does (#370). Arabic page titles keep the dots
  below their letters on a phone (#389).

### For whoever works on the code

- **Tests on GitHub.** A pull request runs the tests it needs; the whole suite runs every night
  and before a release (#382, #386, #390, #397). The browser tests' server answers one request at
  a time (#410).
- **The security check is green**, so red means something new (#385). Every package has its
  version, and type errors can only go down (#400).
- **About 3,000 unused lines are gone** (#401), and so are the older drawings of a student's week
  (#416, #418).
- **One release every evening** for everything that is finished, made with one tool
  ([RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md), "The release tool").
- **The runbook** tells what to do when the caretaker writes (#398, #399).

### Still open

- The next term, 1448/2, is not on file yet. It needs the college's two pages of the portal, men and
  women, then the steps of [docs/CHANGE-OF-TERM.md](docs/CHANGE-OF-TERM.md).
- The registrar's page has to be uploaded on the live Sections Import page. Until then no section
  is marked as closed there.
- The Telegram adviser is built and tested, and switched off online.
- The new week was checked in browsers at phone width, not yet on a real phone. A long page is cut
  after the first sheet when it is printed.
- The older single-role code stays beside the new roles as the way back.
