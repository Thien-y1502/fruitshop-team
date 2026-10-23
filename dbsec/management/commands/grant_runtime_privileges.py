import os
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from dbsec.privileges import runtime_grants

IDENTIFIER = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class Command(BaseCommand):
    help = "Reset table-level grants of the runtime DB account from dbsec.privileges (run as the migration account)."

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
        statements = [f"REVOKE IF EXISTS ALL PRIVILEGES ON `{db_name}`.* FROM {account} IGNORE UNKNOWN USER"]
        for table, privs in runtime_grants(connection.introspection.table_names()).items():
            statements.append(f"REVOKE IF EXISTS ALL PRIVILEGES ON `{db_name}`.`{table}` FROM {account} IGNORE UNKNOWN USER")
            statements.append(f"GRANT {', '.join(privs)} ON `{db_name}`.`{table}` TO {account}")

        if dry_run:
            self.stdout.write("\n".join(statements))
            return
        with connection.cursor() as cursor:
            for sql in statements:
                cursor.execute(sql)  # nosec B608
        self.stdout.write(f"{app_user}: grants reset on {len(statements) // 2} tables")
