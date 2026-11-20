import os
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from dbsec.grants import statements

IDENTIFIER = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class Command(BaseCommand):
    help = ("Bring the runtime DB account's table grants to dbsec.privileges (run as the migration account): "
            "grant the allowed privileges first, then revoke everything else.")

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
        sql_statements = statements(db_name, tables, account)
        if dry_run:
            self.stdout.write("\n".join(sql_statements))
            return
        with connection.cursor() as cursor:
            for sql in sql_statements:
                # Identifiers are validated above or come from introspection; privileges from the policy.
                cursor.execute(sql)  # nosec B608
        self.stdout.write(f"{app_user}: grants reset on {len(tables)} tables (verify with db_security_report "
                          "run as the runtime account)")
