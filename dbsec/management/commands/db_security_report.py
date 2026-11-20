import os
import re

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
            for (grant,) in cursor.fetchall():
                self.stdout.write(grant)
        app_user = os.environ.get("DB_APP_USER", "")
        if not app_user:
            return
        if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", app_user):
            raise CommandError("DB_APP_USER must be a plain identifier")
        with connection.cursor() as cursor:
            cursor.execute("SHOW GRANTS FOR %s@'%%'", [app_user])
            lines = [row[0] for row in cursor.fetchall()]
        self.stdout.write(f"runtime account {app_user}:")
        for line in lines:
            self.stdout.write("  " + line)
        db_name = os.environ.get("DB_NAME") or connection.settings_dict["NAME"]
        problems = compare(lines, db_name, connection.introspection.table_names())
        if problems:
            raise CommandError("runtime grants differ from dbsec.privileges: " + "; ".join(problems))
        self.stdout.write("runtime grants match dbsec.privileges (no DDL, no GRANT OPTION, no server-wide rights)")
