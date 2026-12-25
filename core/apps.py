from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self) -> None:
        from django.db.backends.signals import connection_created

        def _enable_wal(sender: object, connection: object, **kwargs: object) -> None:
            settings_dict = getattr(connection, "settings_dict", {})
            if getattr(connection, "vendor", None) == "sqlite" and not settings_dict.get(
                "RELEASE_SEED_READ_ONLY"
            ):
                cursor = connection.cursor()  # type: ignore[attr-defined]
                cursor.execute("PRAGMA journal_mode=WAL;")
                cursor.execute("PRAGMA synchronous=NORMAL;")

        connection_created.connect(_enable_wal)

        from django.contrib.auth.signals import user_logged_in

        from core.services.password_change import mark_session_on_login

        user_logged_in.connect(mark_session_on_login, dispatch_uid="core.password_change_required")

        from django.db.models.signals import post_migrate

        from core.services.access.structure import after_migrate

        post_migrate.connect(after_migrate, sender=self, dispatch_uid="core.access_structure")

        from core.services import sign_in_records

        sign_in_records.connect()

        # NOTE: there is deliberately no ProgrammeRequirement cache-invalidation
        # signal here. ``timetable_course_tier.program_count_by_code`` used to be
        # ``lru_cache``d with these signals clearing it, but a process-local cache
        # cannot be invalidated across gunicorn workers: only the worker serving
        # the write cleared, leaving the others computing a different course-tier
        # map for the rest of their lifetime. The function now reads fresh (it
        # runs once per optimise run, not per evaluation), so no invalidation is
        # required. See that function's docstring before reintroducing a cache.
