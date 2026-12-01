import os
import tempfile
from pathlib import Path

import db

os.environ["PGPASSFILE"] = str(Path(tempfile.mkdtemp()) / "pgpass.conf")

pw = "a:b\\c"
line = ":".join(db.escape_pgpass(v) for v in ("10.0.0.5", "5432", "biz", "reader")) + ":" + db.escape_pgpass(pw)
db.pgpass_path().write_text("﻿# comment\nHOST:5432:DBNAME:USER:PASSWORD\n" + line + "\n", encoding="utf-8")

entries = db.pgpass_entries()
assert entries[-1] == ["10.0.0.5", "5432", "biz", "reader", pw], entries
assert db.split_pgpass("h:1:d:u:x\\\\:y") == ["h", "1", "d", "u", "x\\", "y"]

db.save_login("10.0.0.6", "5434", "biz", "reader", "first")
db.save_login("10.0.0.6", "5434", "biz", "reader", "second:pw")
entries = db.pgpass_entries()
assert entries == [["10.0.0.5", "5432", "biz", "reader", pw], ["10.0.0.6", "5434", "biz", "reader", "second:pw"]], entries
assert "HOST:5432:DBNAME" not in db.pgpass_path().read_text(encoding="utf-8")
print("pgpass round-trip ok")
