from django.core.management.base import BaseCommand
from django.db import connection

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
