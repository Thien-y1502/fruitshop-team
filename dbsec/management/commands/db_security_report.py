import os

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from dbsec.grants import compare

VARIABLES = ("version", "require_secure_transport", "tls_version", "local_infile", "sql_mode", "transaction_isolation")


class Command(BaseCommand):
    help = "Print DB security settings and the current account's grants (evidence for DR-03/04/05/09/10)."

    def handle(self, *args, **options):
        if connection.vendor != "mysql":
            self.stdout.write(f"database vendor: {connection.vendor} (report only meaningful on MySQL)")
            return
        with connection.cursor() as cursor:
            cursor.execute("SELECT CURRENT_USER()")
            self.stdout.write(f"current user: {cursor.fetchone()[0]}")
            cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_version'")
            row = cursor.fetchone()
            self.stdout.write(f"connection TLS: {row[1] if row else 'none'}")
            for name in VARIABLES:
                cursor.execute("SHOW VARIABLES LIKE %s", [name])
                row = cursor.fetchone()
                self.stdout.write(f"{name} = {row[1] if row else '-'}")
            cursor.execute("SHOW GRANTS")
            lines = [row[0] for row in cursor.fetchall()]
            cursor.execute("SELECT CURRENT_USER()")
            current_user = cursor.fetchone()[0].split("@")[0]
        for line in lines:
            self.stdout.write(line)
        # Only the runtime account can read its own grants without rights on the mysql schema,
        # so the policy check runs when this report is executed as that account (DR-03/DR-07).
        if current_user != os.environ.get("DB_APP_USER", ""):
            self.stdout.write("policy check skipped: not running as DB_APP_USER")
            return
        db_name = os.environ.get("DB_NAME") or connection.settings_dict["NAME"]
        problems = compare(lines, db_name, connection.introspection.table_names())
        if problems:
            raise CommandError("runtime grants differ from dbsec.privileges: " + "; ".join(problems))
        self.stdout.write("runtime grants match dbsec.privileges (no DDL, no GRANT OPTION, no server-wide rights)")
