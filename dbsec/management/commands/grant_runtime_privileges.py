import os
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection

from dbsec.grants import compare, plan

IDENTIFIER = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class Command(BaseCommand):
    help = ("Bring the runtime DB account's table grants to dbsec.privileges (run as the migration account): "
            "grant what is missing first, then revoke extras, then verify.")

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="print the SQL instead of running it")

    def handle(self, *args, dry_run=False, **options):
        app_user = os.environ.get("DB_APP_USER", "")
        db_name = os.environ.get("DB_NAME") or connection.settings_dict["NAME"]
        if not IDENTIFIER.match(app_user) or not IDENTIFIER.match(str(db_name)):
            raise CommandError("DB_APP_USER and the database name must be plain identifiers")
        if not dry_run and connection.vendor != "mysql":
            raise CommandError("grants apply to MySQL only (use --dry-run elsewhere)")

        account = f"'{app_user}'@'%'"
        tables = connection.introspection.table_names()
        current = self.current_grants(account) if connection.vendor == "mysql" else []
        statements = plan(current, db_name, tables, account)

        if dry_run:
            self.stdout.write("\n".join(statements))
            return
        with connection.cursor() as cursor:
            for sql in statements:
                # Identifiers are validated above or come from introspection; privileges from the policy.
                cursor.execute(sql)  # nosec B608
        problems = compare(self.current_grants(account), db_name, tables)
        if problems:
            raise CommandError("runtime grants still differ from policy: " + "; ".join(problems))
        self.stdout.write(f"{app_user}: {len(statements)} grant changes, {len(tables)} tables match the policy")

    @staticmethod
    def current_grants(account):
        with connection.cursor() as cursor:
            try:
                # The account name was validated as a plain identifier above.
                cursor.execute("SHOW GRANTS FOR " + account)  # nosec B608
            except DatabaseError:
                return []  # account has no grants yet
            return [row[0] for row in cursor.fetchall()]
