"""PostgreSQL itself clears the new tables when an exam timetable or an account goes.

Django deletes the rows it knows of, one table after another. After a way back by code
only, the older version does not know these tables, and each such delete would fail at
its commit. SQLite cannot change a foreign key in place, and no server runs on it.
"""

from django.db import migrations

#: Table, column, the table it points at, and what goes with a deleted row.
KEYS = (
    ("exam_run_areas", "run_id", "exam_timetable_runs", "CASCADE"),
    ("role_assignments", "user_id", "auth_user", "CASCADE"),
    ("role_assignments", "granted_by_id", "auth_user", "SET NULL"),
    ("role_assignments", "ended_by_id", "auth_user", "SET NULL"),
    ("role_areas", "assignment_id", "role_assignments", "CASCADE"),
)


def _set(schema_editor, rules):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    quote = connection.ops.quote_name
    for table, column, parent, rule in rules:
        with connection.cursor() as cursor:
            found = connection.introspection.get_constraints(cursor, table)
        names = [
            name for name, one in found.items() if one["foreign_key"] and one["columns"] == [column]
        ]
        for name in names:
            schema_editor.execute(f"ALTER TABLE {quote(table)} DROP CONSTRAINT {quote(name)}")
        schema_editor.execute(
            f"ALTER TABLE {quote(table)} ADD CONSTRAINT {quote(names[0])} "
            f"FOREIGN KEY ({quote(column)}) REFERENCES {quote(parent)} (id) "
            f"{rule} DEFERRABLE INITIALLY DEFERRED"
        )


def forwards(apps, schema_editor):
    _set(schema_editor, [(*key[:3], f"ON DELETE {key[3]}") for key in KEYS])


def backwards(apps, schema_editor):
    _set(schema_editor, [(*key[:3], "") for key in KEYS])


class Migration(migrations.Migration):
    dependencies = [("core", "0094_user_types_data")]

    operations = [migrations.RunPython(forwards, backwards)]
