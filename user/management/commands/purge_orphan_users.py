"""List (default) or delete login users that no account points at any more."""

from django.core.management.base import BaseCommand

from user.models import orphan_users


class Command(BaseCommand):
    help = "Show orphaned logins that keep usernames taken; --delete removes them."

    def add_arguments(self, parser):
        parser.add_argument("--delete", action="store_true", help="Actually delete them.")

    def handle(self, *args, **options):
        users = list(orphan_users().order_by("username"))
        for user in users:
            self.stdout.write(f"{user.pk}\t{user.username}")
        if options["delete"]:
            for user in users:
                user.delete()
            self.stdout.write(self.style.SUCCESS(f"Deleted {len(users)} orphaned user(s)."))
        else:
            self.stdout.write(f"{len(users)} orphaned user(s). Re-run with --delete to remove.")
