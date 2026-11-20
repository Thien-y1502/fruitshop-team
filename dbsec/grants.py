"""Compare the runtime account's real MySQL grants with dbsec.privileges (DR-03, DR-07)."""
import re

from .privileges import runtime_grants

GRANT_LINE = re.compile(r"^GRANT (?P<privs>.+?) ON (?P<target>\S+) TO (?P<who>.+)$")
TABLE_TARGET = re.compile(r"^`(?P<db>[^`]+)`\.`(?P<table>[^`]+)`$")


def parse_grants(lines, db_name):
    """Return (per-table privileges, problems) from SHOW GRANTS output."""
    tables, problems = {}, []
    for line in lines:
        match = GRANT_LINE.match(line.strip())
        if not match:
            problems.append("unrecognised grant line")
            continue
        privs = {p.strip().upper() for p in match["privs"].split(",")}
        target = match["target"]
        if "WITH GRANT OPTION" in match["who"].upper():
            problems.append(f"{target}: WITH GRANT OPTION")
        if target == "*.*":
            if privs != {"USAGE"}:
                problems.append("server-wide privileges: " + ", ".join(sorted(privs)))
            continue
        table = TABLE_TARGET.match(target)
        if not table:
            problems.append(f"{target}: database-wide privileges " + ", ".join(sorted(privs)))
            continue
        if table["db"] != db_name:
            problems.append(f"{target}: privileges on another database")
            continue
        tables.setdefault(table["table"], set()).update(privs)
    return tables, problems


def compare(lines, db_name, table_names):
    """Differences between the real grants and the policy, as readable strings (empty = compliant)."""
    current, problems = parse_grants(lines, db_name)
    desired = {table: set(privs) for table, privs in runtime_grants(table_names).items()}
    for table in sorted(set(current) | set(desired)):
        have, want = current.get(table, set()), desired.get(table, set())
        if have - want:
            problems.append(f"{table}: extra " + ", ".join(sorted(have - want)))
        if want - have:
            problems.append(f"{table}: missing " + ", ".join(sorted(want - have)))
    return problems


# Every table-level privilege MySQL knows; whatever the policy does not allow is revoked.
TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "REFERENCES", "INDEX", "ALTER",
                    "CREATE VIEW", "SHOW VIEW", "TRIGGER")


def statements(db_name, table_names, account):
    """SQL that brings the runtime account to the policy without reading other accounts' grants.

    GRANT the allowed privileges on every table first, then REVOKE everything else
    (IF EXISTS, so absent privileges are ignored). The running revision therefore
    never loses a privilege it still needs while the new one rolls out (DL-05).
    """
    grants, revokes = [], [f"REVOKE IF EXISTS ALL PRIVILEGES ON `{db_name}`.* FROM {account} IGNORE UNKNOWN USER"]
    for table, privs in runtime_grants(table_names).items():
        target = f"`{db_name}`.`{table}`"
        grants.append(f"GRANT {', '.join(privs)} ON {target} TO {account}")
        extra = [p for p in TABLE_PRIVILEGES if p not in privs]
        revokes.append(f"REVOKE IF EXISTS {', '.join(extra)}, GRANT OPTION ON {target} FROM {account} IGNORE UNKNOWN USER")
    return grants + revokes
