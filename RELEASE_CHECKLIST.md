# RELEASE_CHECKLIST.md

The short list. How each step is done stands in [RELEASE_RUNBOOK.md](RELEASE_RUNBOOK.md),
"Production hosting (OVH VPS) and deploying a release".

## Pre-Release
- [ ] Every pull request in it was read by an independent reviewer
- [ ] It is this evening's release for everything that is finished, or an urgent repair
- [ ] The owner said yes to this release
- [ ] The whole suite passed for exactly this commit: `python -m scripts.ci_full_run <sha40>` says YES
- [ ] The security check is green
- [ ] The migrations only add, so that the running release and a way back still work
- [ ] The release's checks were seen to fail on the running release or on a broken copy
- [ ] The rehearsal on a copy of the live data was good: `release.sh prepare` ended with `PREPARED`
- [ ] The health page says `"status": "ok"` and `"caretaker": "ok"`; the newest proven backup is less than 20 hours old
- [ ] Nobody else releases, and no timetable, exam or repair job runs

## Curriculum data (release seed)
A data-fixing migration does NOT protect the online database. `import_release_seed`
flushes the target and reloads `core.prerequisite` wholesale from the seed, and a
rebuilt online database migrates against empty curriculum tables — so a migration
that corrects a curriculum row no-ops there, is recorded as applied, and never runs
again. Online correctness comes from the seed, not the migration.
- [ ] Curriculum data fixes applied to the LOCAL database before exporting a seed
- [ ] `python manage.py curriculum_integrity_report` clean locally before `export_release_seed`
- [ ] `curriculum_integrity_report` (or the DB-admin integrity panel) clean on the target after import

## Release
- [ ] The local half ran to its end; after a lost connection it was followed, never started twice
- [ ] The checks from outside and `postcheck_<tag>.sh` are as expected
- [ ] The way back is written down: the rollback yaml, and that the previous image is still there

## Post-Release
- [ ] `release.sh go` ended with `is live and finished`, and `OVER.txt` is there
- [ ] The disk is below 85%
- [ ] CHANGELOG.md says what changed; DECISIONS.md if a decision was made
- [ ] The runbook corrected where the release showed it to be wrong
