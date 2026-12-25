"""PostgreSQL itself empties ``people.user_id`` when an account goes, as in 0095.

After a way back by code only, the older version does not know the table, and deleting an
account would fail at its commit. A step of its own: the foreign keys of a new table are
written only at the end of the migration that makes it.
"""

from django.db import migrations


def _rule(rule):
    def work(apps, schema_editor):
        connection = schema_editor.connection
        if connection.vendor != "postgresql":
            return
        quote = connection.ops.quote_name
        with connection.cursor() as cursor:
            found = connection.introspection.get_constraints(cursor, "people")
        (name,) = [
            name
            for name, one in found.items()
            if one["foreign_key"] and one["columns"] == ["user_id"]
        ]
        schema_editor.execute(f"ALTER TABLE people DROP CONSTRAINT {quote(name)}")
        schema_editor.execute(
            f"ALTER TABLE people ADD CONSTRAINT {quote(name)} FOREIGN KEY (user_id) "
            f"REFERENCES auth_user (id) {rule} DEFERRABLE INITIALLY DEFERRED"
        )

    return work


class Migration(migrations.Migration):
    dependencies = [("core", "0096_people")]

    operations = [migrations.RunPython(_rule("ON DELETE SET NULL"), _rule(""))]
