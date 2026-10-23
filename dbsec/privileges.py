"""Privilege policy for the runtime database account (DR-03, DR-07).

Every table gets SELECT/INSERT/UPDATE/DELETE unless listed below, so new apps work without
extra steps. Nothing here ever grants DDL, GRANT OPTION or server-wide privileges.
"""
FULL = ("SELECT", "INSERT", "UPDATE", "DELETE")

# history that must never be changed or removed by the application
APPEND_ONLY = {"audit_auditevent", "django_admin_log", "orders_orderitem"}
# rows are kept (deactivate instead of delete)
NO_DELETE = {"auth_user", "orders_order"}
# written only by migrations
READ_ONLY = {"django_migrations", "django_content_type", "auth_permission"}

FORBIDDEN = {"ALL", "CREATE", "ALTER", "DROP", "INDEX", "REFERENCES", "GRANT", "FILE", "PROCESS", "SUPER",
             "CREATE ROUTINE", "ALTER ROUTINE", "TRIGGER", "EXECUTE", "CREATE VIEW", "EVENT", "LOCK TABLES"}


def privileges_for(table: str) -> tuple[str, ...]:
    if table in READ_ONLY:
        return ("SELECT",)
    if table in APPEND_ONLY:
        return ("SELECT", "INSERT")
    if table in NO_DELETE:
        return ("SELECT", "INSERT", "UPDATE")
    return FULL


def runtime_grants(tables) -> dict[str, tuple[str, ...]]:
    grants = {t: privileges_for(t) for t in sorted(tables)}
    for table, privs in grants.items():
        bad = FORBIDDEN.intersection(privs)
        if bad:
            raise ValueError(f"{table}: forbidden privileges {sorted(bad)}")
    return grants
