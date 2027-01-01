"""Roles from the server: convert the old roles, look, go back, get back in.

manage.py access plan [--role USERNAME=head]
manage.py access convert [--role USERNAME=head]
manage.py access who [USERNAME]
manage.py access old-groups [--apply]
manage.py access restore-superuser USERNAME
manage.py access link USERNAME NUMBER|none [--apply]
manage.py access move-programme CODE DEPARTMENT [--apply]
manage.py access exam-areas

``convert`` runs ``exam-areas`` too: it reads again whom each saved exam timetable
covers. Older code does not keep that, so run one of them each time the roles are
switched on, also after a time on an older version.
"""

from argparse import ArgumentParser
from typing import Any

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from core.models import AcademicAdvisor, Department, Programme, Student, UserScope
from core.services.access import convert, people, writer
from core.services.access.exam_area import refresh_exam_areas
from core.services.access.resolver import enabled
from core.services.access.writer import RoleChangeRefused
from core.services.rbac import ROLE_SUPER_ADMIN


class Command(BaseCommand):
    help = "Convert, show and repair the roles of staff accounts"

    def add_arguments(self, parser: ArgumentParser) -> None:
        actions = parser.add_subparsers(dest="action", required=True)
        for name in ("plan", "convert"):
            one = actions.add_parser(name)
            one.add_argument("--role", action="append", default=[], metavar="USERNAME=ROLE")
        actions.add_parser("who").add_argument("username", nargs="?")
        actions.add_parser("old-groups").add_argument("--apply", action="store_true")
        actions.add_parser("restore-superuser").add_argument("username")
        link = actions.add_parser("link")
        link.add_argument("username")
        link.add_argument("number")
        link.add_argument("--apply", action="store_true")
        actions.add_parser("exam-areas")
        move = actions.add_parser("move-programme")
        move.add_argument("programme")
        move.add_argument("department")
        move.add_argument("--apply", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            getattr(self, "_" + options["action"].replace("-", "_"))(options)
        except RoleChangeRefused as exc:
            raise CommandError(str(exc)) from exc

    def _lines(self, options: dict[str, Any]) -> list[convert.Line]:
        chosen = {}
        for text in options["role"]:
            username, sign, role = text.partition("=")
            if not sign:
                raise CommandError(f"--role takes USERNAME=ROLE, not {text}")
            chosen[username] = role
        lines = convert.plan(chosen)
        unused = set(chosen) - {line.username for line in lines if line.old.startswith("GENERAL")}
        if unused:
            raise CommandError(f"--role: not a former general advisor: {', '.join(sorted(unused))}")
        for line in lines:
            new = line.new.words() if line.new else "-"
            state = "" if line.active else " (switched off)"
            self.stdout.write(
                f"{line.change:<6} {line.username}{state}: {line.old or 'none'} -> {new}"
                f"{'  # ' + line.note if line.note else ''}"
            )
        return lines

    def _plan(self, options: dict[str, Any]) -> None:
        self._lines(options)

    def _convert(self, options: dict[str, Any]) -> None:
        lines = self._lines(options)
        self.stdout.write(self.style.SUCCESS(f"{convert.apply(lines)} accounts converted"))
        self._exam_areas(options)

    def _exam_areas(self, options: dict[str, Any]) -> None:
        self.stdout.write(f"{refresh_exam_areas()} exam timetables: whom they cover read again")

    def _who(self, options: dict[str, Any]) -> None:
        users = User.objects.order_by("username")
        if options["username"]:
            users = users.filter(username=options["username"])
        for user in users:
            specs = writer.specs_of(user.pk, every=True)
            if specs or user.is_superuser or options["username"]:
                held = "; ".join(spec.words() for spec in specs) or "-"
                emergency = " (emergency superuser)" if user.is_superuser else ""
                self.stdout.write(f"{user.username}{emergency}: {held}")

    def _old_groups(self, options: dict[str, Any]) -> None:
        """Before switching back: no old group wider than the present roles."""
        for user in User.objects.order_by("username"):
            if writer.is_student(user):
                continue
            wanted = writer.old_group_for(user, writer.specs_of(user.pk))
            held = sorted(user.groups.values_list("name", flat=True))
            if user.is_staff and wanted != ROLE_SUPER_ADMIN:
                held.append("Django admin pages")
            if held != ([wanted] if wanted else []):
                self.stdout.write(f"{user.username}: {', '.join(held) or '-'} -> {wanted or '-'}")
                if options["apply"]:
                    writer.mirror_old_group(user, using_roles_now=True)

    def _restore_superuser(self, options: dict[str, Any]) -> None:
        user = User.objects.filter(username=options["username"]).first()
        if user is None:
            raise CommandError(f"No account named {options['username']}")
        writer.restore_superuser(user.pk)
        self.stdout.write(self.style.SUCCESS(f"{user.username} is a superuser again"))

    def _link(self, options: dict[str, Any]) -> None:
        """Whose account it is, where that is wrong: no page takes an advisor's account away
        from them. Which students an advisor has comes from the portal, and stays."""
        if not enabled():
            raise CommandError(
                "The roles are switched off. An account gets its advisor then with: manage.py "
                "rbac_seed USERNAME --role ROLE --advisor-id NUMBER --departments CODES"
            )
        user = User.objects.filter(username=options["username"]).first()
        if user is None:
            raise CommandError(f"No account named {options['username']}")
        links = UserScope.objects.filter(user=user).values_list("advisor_id", flat=True)
        number = "" if options["number"] == "none" else options["number"]
        if number and not AcademicAdvisor.objects.filter(advisor_id=number).exists():
            raise CommandError(f"No advisor has the number {number}")
        was = self._advisor((links.first() or "").strip())
        words = f"{options['username']}: {was} -> {self._advisor(number)}"
        for username in people.also_linked(number, user.pk):
            self.stdout.write(f"linked to the same advisor: {username}")
        if not options["apply"]:
            self.stdout.write(f"{words}. Nothing changed; add --apply to save it.")
            return
        writer.link_advisor(writer.SERVER, user.pk, number)
        self.stdout.write(self.style.SUCCESS(f"{words}. Saved."))

    @staticmethod
    def _advisor(number: str) -> str:
        if not number:
            return "no advisor"
        name = people.advisor_names([number]).get(number, "not on the list")
        students = Student.objects.filter(advisor_id=number).count()
        return f"advisor no. {number} ({name}, students: {students})"

    def _move_programme(self, options: dict[str, Any]) -> None:
        """Access follows the programme, so say first whose access that is."""
        programme = Programme.objects.filter(code=options["programme"]).first()
        department = Department.objects.filter(code=options["department"], is_active=True).first()
        if programme is None or department is None:
            raise CommandError("Unknown programme or department.")
        before = programme.department
        if before == department:
            self.stdout.write(f"{programme.code} is already in {department.code}.")
            return
        for username in writer.whose_access_moves(before, department):
            self.stdout.write(f"access changes: {username}")
        words = f"{programme.code}: {before.code} -> {department.code}"
        if not options["apply"]:
            self.stdout.write(f"{words}. Nothing changed; add --apply to move it.")
            return
        writer.move_programme(writer.SERVER, programme.code, department.code)
        self.stdout.write(self.style.SUCCESS(f"{words}. Moved."))
