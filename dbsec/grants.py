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


def plan(lines, db_name, table_names, account):
    """SQL that moves the real grants to the policy: GRANT what is missing first, then REVOKE extras.

    Granting first means the running revision never loses a privilege it still needs
    while the new revision is being rolled out (DL-05).
    """
    current, _ = parse_grants(lines, db_name)
    desired = {table: set(privs) for table, privs in runtime_grants(table_names).items()}
    grants, revokes = [], []
    for table in sorted(desired):
        missing = desired[table] - current.get(table, set())
        if missing:
            privs = ", ".join(p for p in ("SELECT", "INSERT", "UPDATE", "DELETE") if p in missing)
            grants.append(f"GRANT {privs} ON `{db_name}`.`{table}` TO {account}")
    for table in sorted(current):
        extra = current[table] - desired.get(table, set())
        if extra:
            revokes.append(f"REVOKE {', '.join(sorted(extra))} ON `{db_name}`.`{table}` FROM {account}")
    for line in lines:
        match = GRANT_LINE.match(line.strip())
        if match and match["target"] == f"`{db_name}`.*":
            revokes.append(f"REVOKE ALL PRIVILEGES ON `{db_name}`.* FROM {account}")
        if match and "WITH GRANT OPTION" in match["who"].upper() and match["target"] != "*.*":
            revokes.append(f"REVOKE GRANT OPTION ON {match['target']} FROM {account}")
    return grants + revokes
