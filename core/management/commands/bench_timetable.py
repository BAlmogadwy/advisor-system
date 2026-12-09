"""Benchmark the timetable builder (Generate) and optimiser (Optimise Current).

    python manage.py bench_timetable --database C:/copies/bench.sqlite3 \\
        --scenarios 663 --action optimise_current --flags production --repeats 3 --json out.json

Run it on a COPY of the database: it refuses the repository's own ``db.sqlite3``. Each run is
done inside a transaction that is rolled back, so the copy is unchanged afterwards and every
repeat starts from the same stored board. Measurement only; no engine behaviour changes. See
``core/services/timetable_benchmark.py`` for what a row holds and where each number comes from.
``--stage-exact`` also proves each stage's input and output board (slower; the proofs never
reach the engine).

Two modes need no database:

    python manage.py bench_timetable --compare --arm-a "a-*.json" --arm-b "b-*.json"

decides the step-3 pass bar (``core/services/timetable_bench_compare.py``) over the JSON results
of two arms, or with ``--arm-a`` alone reports one arm (the baseline); and

    python manage.py bench_timetable --check-flags server-settings.json [--set KEY=VALUE ...]

lists every ``TIMETABLE_*`` setting the server reads differently from a ``--flags production``
run with the same ``--set`` overrides (the file: the server's effective settings as JSON, or
``KEY=VALUE`` lines), so it proves which overrides make a run read the server's settings.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, connections

from core.services import timetable_bench_compare as bar
from core.services import timetable_benchmark as bench


def _repository_databases() -> list[Path]:
    """The repository's own database files: this checkout's, the settings' default, and the
    main checkout's when this is a git worktree (whose ``.git`` is a file pointing home)."""
    base = Path(settings.BASE_DIR)
    found = [base / "db.sqlite3"]
    name = settings.DATABASES["default"].get("NAME")
    if name:
        found.append(Path(str(name)))
    marker = base / ".git"
    if marker.is_file():
        text = marker.read_text(encoding="utf-8", errors="replace").strip()
        if text.startswith("gitdir:"):
            git_dir = (base / text.split(":", 1)[1].strip()).resolve()  # absolute or relative
            # <main>/.git/worktrees/<name>
            if len(git_dir.parents) >= 3:
                found.append(git_dir.parents[2] / "db.sqlite3")
    return found


#: SQLite's side files of a database ``X``: ``X-wal``, ``X-shm`` (WAL mode), ``X-journal``.
SIDE_FILE_SUFFIXES = ("-wal", "-shm", "-journal")


def _with_side_files(database: Path) -> list[Path]:
    return [database, *(database.with_name(database.name + s) for s in SIDE_FILE_SUFFIXES)]


def point_default_database_at(raw_path: str) -> Path:
    """Aim the default connection at an existing SQLite COPY; refuse the repository's own file
    and its side files (``-wal``, ``-shm``, ``-journal``: part of the live database)."""
    path = Path(raw_path).expanduser()
    if not path.is_file():
        raise CommandError(f"--database {raw_path!r} is not an existing file")
    resolved = path.resolve()
    for protected in _repository_databases():
        for live in _with_side_files(protected):
            if live.exists() and os.path.samefile(resolved, live):
                raise CommandError(
                    "refusing to run on the repository's db.sqlite3: run it on a copy"
                )
    if (resolved.parent / "manage.py").exists() and any(
        resolved.name.casefold() == live.name.casefold()
        for live in _with_side_files(Path("db.sqlite3"))
    ):
        raise CommandError("refusing a db.sqlite3 that sits next to a manage.py: run it on a copy")
    if connection.vendor != "sqlite":
        raise CommandError("only a SQLite copy can be benchmarked (the default database is not)")
    connections["default"].close()
    settings.DATABASES["default"]["NAME"] = str(resolved)
    connections["default"].settings_dict["NAME"] = str(resolved)
    connections["default"].close()
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA database_list")
        attached = [row[2] for row in cursor.fetchall() if row[1] == "main"]
    if not attached or Path(attached[0]).resolve() != resolved:
        raise CommandError(f"the connection is on {attached!r}, not on {str(resolved)!r}")
    return resolved


class Command(BaseCommand):
    help = "Benchmark Generate / Optimise Current on a database COPY (rolled back after each run)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--database", help="path of a SQLite COPY of the database (needed to run anything)"
        )
        parser.add_argument("--scenarios", nargs="*", type=int, default=[], help="scenario ids")
        parser.add_argument(
            "--action",
            choices=[*bench.ALL_ACTIONS, "both"],
            default="optimise_current",
            help="generate = full rebuild from an empty board; optimise_current = improve the board; scheduler_generate = the newer engine, as a comparison row",
        )
        parser.add_argument(
            "--flags",
            choices=["production", "local"],
            default="production",
            help="production = the TIMETABLE_* values in render.yaml; local = this machine's settings",
        )
        parser.add_argument("--set", dest="overrides", action="append", metavar="KEY=VALUE")
        parser.add_argument("--repeats", type=int, default=1)
        parser.add_argument("--seed", type=int, default=1, help="first run seed")
        parser.add_argument(
            "--vary-seed",
            action="store_true",
            help="use seed+repeat for each repeat (default: the same seed, to measure repeatability)",
        )
        parser.add_argument(
            "--max-iterations", type=int, default=bench.DEFAULT_TUNING["max_iterations"]
        )
        parser.add_argument(
            "--max-chain-iterations", type=int, default=bench.DEFAULT_TUNING["max_chain_iterations"]
        )
        parser.add_argument(
            "--cpsat-limit", type=float, default=bench.DEFAULT_TUNING["cpsat_limit"]
        )
        parser.add_argument(
            "--scheduler-seconds", type=float, default=bench.SCHEDULER_TUNING["scheduler_seconds"]
        )
        parser.add_argument(
            "--scheduler-runs", type=int, default=bench.SCHEDULER_TUNING["scheduler_runs"]
        )
        parser.add_argument("--no-chain", action="store_true")
        parser.add_argument("--no-cpsat", action="store_true")
        parser.add_argument(
            "--stage-exact",
            action="store_true",
            help="also prove the exact seat counts of each stage's input and output board",
        )
        parser.add_argument("--json", dest="json_path", help="write the full result as JSON here")
        parser.add_argument("--list", action="store_true", help="list the scenarios and exit")
        parser.add_argument(
            "--compare",
            action="store_true",
            help="decide the step-3 pass bar over --arm-a/--arm-b JSON results (no database)",
        )
        parser.add_argument("--arm-a", nargs="+", default=[], metavar="JSON", help="arm A files")
        parser.add_argument("--arm-b", nargs="+", default=[], metavar="JSON", help="arm B files")
        parser.add_argument(
            "--check-flags",
            metavar="FILE",
            help="compare a server's TIMETABLE_* settings with --flags production and any --set"
            " (no database)",
        )

    def handle(self, *args, **options):
        if options["compare"]:
            self._compare(options)
            return
        if options["check_flags"]:
            self._check_flags(options["check_flags"], options["overrides"])
            return
        if not options["database"]:
            raise CommandError("give --database (a SQLite COPY of the database)")
        database = point_default_database_at(options["database"])
        if options["repeats"] < 1:
            raise CommandError("--repeats must be at least 1")
        if options["list"]:
            self._list_scenarios(database)
            return
        if not options["scenarios"]:
            raise CommandError("give --scenarios ids (or --list to see them)")
        try:
            flags = bench.production_flags() if options["flags"] == "production" else {}
            flags.update(bench.parse_overrides(options["overrides"]))
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        actions = list(bench.ACTIONS) if options["action"] == "both" else [options["action"]]
        tuning = {
            "max_iterations": options["max_iterations"],
            "max_chain_iterations": options["max_chain_iterations"],
            "cpsat_limit": options["cpsat_limit"],
            "scheduler_seconds": options["scheduler_seconds"],
            "scheduler_runs": options["scheduler_runs"],
            "run_chain": not options["no_chain"],
            "run_cpsat": not options["no_cpsat"],
        }
        rows: list[dict] = []
        self.stderr.write(f"database: {database}  flags: {options['flags']} {flags}")
        with bench.flag_scope(flags):
            self.stderr.write(f"effective: {bench.effective_flags()}")
            # Read inside the scope: the settings the runs read, overrides included.
            settings_in_force = bench.effective_settings()
            for scenario_id in options["scenarios"]:
                for action in actions:
                    for repeat in range(1, options["repeats"] + 1):
                        seed = options["seed"] + (repeat - 1 if options["vary_seed"] else 0)
                        row = bench.run_once(
                            scenario_id,
                            action,
                            seed=seed,
                            tuning=tuning,
                            repeat=repeat,
                            stage_exact=options["stage_exact"],
                        )
                        rows.append(row)
                        self.stderr.write(
                            f"scenario {scenario_id} {action} #{repeat}: {row['outcome']}"
                            f" in {row.get('wall_seconds', '-')}s"
                        )
        summary = bench.summarise(rows)
        self.stdout.write(bench.render_table(rows))
        self.stdout.write("")
        self.stdout.write(bench.render_stage_table(summary))
        if options["json_path"]:
            payload = {
                "meta": {
                    "database": str(database),
                    "flags_mode": options["flags"],
                    "flags": flags,
                    "effective_flags": None,
                    "effective_settings": settings_in_force,
                    "build": bench.build_state(),
                    "stage_exact": options["stage_exact"],
                    "tuning": tuning,
                    "python": sys.version.split()[0],
                    "repeats": options["repeats"],
                    "seed": options["seed"],
                    "vary_seed": options["vary_seed"],
                },
                "rows": rows,
                "summary": summary,
            }
            payload["meta"]["effective_flags"] = rows[0]["flags"] if rows else None
            Path(options["json_path"]).write_text(
                json.dumps(payload, indent=2, default=str), encoding="utf-8"
            )
            self.stderr.write(f"wrote {options['json_path']}")

    def _compare(self, options: dict) -> None:
        if not options["arm_a"]:
            raise CommandError("--compare needs --arm-a files (and --arm-b for the bar)")
        try:
            arm_a, meta_a = bar.load_arm(options["arm_a"])
            arm_b, meta_b = bar.load_arm(options["arm_b"]) if options["arm_b"] else ([], [])
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        if options["arm_b"]:
            report = bar.compare(arm_a, arm_b, meta_a, meta_b)
            self.stdout.write(bar.render(report))
        else:
            report = bar.one_arm(arm_a)
            self.stdout.write(bar.render_one_arm(report))
        if options["json_path"]:
            Path(options["json_path"]).write_text(
                json.dumps(report, indent=2, default=str), encoding="utf-8"
            )
            self.stderr.write(f"wrote {options['json_path']}")
        if options["arm_b"] and not report["passed"]:  # a script must not read a FAIL as success
            failed = [name for name, item in report["items"].items() if not item["passed"]]
            raise CommandError(f"the pass bar is not met: {', '.join(failed)}")

    def _check_flags(self, path: str, overrides: list[str] | None) -> None:
        try:
            server = bench.read_settings_dump(Path(path).read_text(encoding="utf-8"))
            extra = bench.parse_overrides(overrides)
        except (OSError, ValueError) as exc:
            raise CommandError(f"--check-flags {path!r}: {exc}") from exc
        if not server:
            raise CommandError(f"--check-flags {path!r} holds no TIMETABLE_* setting")
        mismatches = bench.flag_mismatches(server, bench.bench_production_settings(extra))
        runs = f"--flags production with {len(extra)} --set" if extra else "--flags production"
        self.stdout.write(f"{len(server)} server settings read from {path}")
        for item in mismatches:
            self.stdout.write(
                f"  {item['key']}: server {item['server']!r}, bench {item['bench']!r}"
            )
        if mismatches:
            raise CommandError(
                f"{len(mismatches)} TIMETABLE_* setting(s) differ: {runs} does not reproduce"
                " the server"
            )
        self.stdout.write(f"every TIMETABLE_* setting matches: {runs} reads the server's")

    def _list_scenarios(self, database: Path) -> None:
        from core.models import SectionInstructor, SectionPlacement, TimetableScenario

        self.stdout.write(f"database: {database}")
        for scenario in TimetableScenario.objects.order_by("id"):
            meetings = SectionPlacement.objects.filter(board__scenario_id=scenario.id).count()
            teachers = SectionInstructor.objects.filter(scenario_id=scenario.id).count()
            self.stdout.write(
                f"{scenario.id}\t{scenario.name}\tmeetings={meetings}\tteacher_rows={teachers}"
            )
