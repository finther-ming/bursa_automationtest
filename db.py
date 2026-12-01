import os
import sys
from pathlib import Path

import pg8000.native


def pgpass_path():
    if os.environ.get("PGPASSFILE"):
        return Path(os.environ["PGPASSFILE"])
    if os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "postgresql" / "pgpass.conf"
    return Path.home() / ".pgpass"


def split_pgpass(line):
    fields, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur, esc = cur + ch, False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append(cur)
            cur = ""
        else:
            cur += ch
    return fields + [cur]


def escape_pgpass(value):
    return value.replace("\\", "\\\\").replace(":", "\\:")


def pgpass_entries():
    path = pgpass_path()
    if not path.exists():
        return []
    rows = [split_pgpass(l.strip()) for l in path.read_text(encoding="utf-8-sig").splitlines()
            if l.strip() and not l.lstrip().startswith("#")]
    return [r for r in rows if len(r) == 5]


def save_login(host, port, database, user, password):
    key = ":".join(escape_pgpass(v) for v in (host, port, database, user)) + ":"
    path = pgpass_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    keep = [ln for ln in old if not ln.startswith(("HOST:5432:DBNAME:USER:", key))]
    path.write_text("\n".join(keep + [key + escape_pgpass(password)]) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def connect():
    entries = pgpass_entries()
    last = entries[-1] if entries else ["", "5432", "", "", ""]
    host = os.environ.get("PGHOST", last[0])
    port = os.environ.get("PGPORT", last[1])
    db = os.environ.get("PGDATABASE", last[2])
    user = os.environ.get("PGUSER", last[3])
    password = os.environ.get("PGPASSWORD") or next(
        (e[4] for e in entries if all(f in ("*", v) for f, v in zip(e[:4], (host, port, db, user)))), None)
    if not (host and db and user and password):
        sys.exit("No database login found: run  python setup_db.py  first")
    return pg8000.native.Connection(user, host=host, port=int(port), database=db, password=password, timeout=15)


def dump_schema(con, samples=3):
    tables = con.run(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_type='BASE TABLE' AND table_schema NOT IN ('pg_catalog','information_schema') "
        "ORDER BY 1, 2"
    )
    for schema, table in tables:
        fq = f'"{schema}"."{table}"'
        cols = con.run(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema=:s AND table_name=:t ORDER BY ordinal_position", s=schema, t=table)
        est =con.run("SELECT reltuples::bigint FROM pg_class WHERE oid = to_regclass(:fq)", fq=fq)[0][0]
        print(f"\n== {fq}  (~{est} rows)")
        print("   " + ", ".join(f"{c} {t}" for c, t in cols))
        for row in con.run(f"SELECT * FROM {fq} LIMIT {samples}"):
            print("   ", [str(v)[:60] for v in row])


if __name__ == "__main__":
    con = connect()
    print(con.run("SELECT version()")[0][0])
    dump_schema(con)
    con.close()
