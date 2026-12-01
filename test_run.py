import csv
import json
import os
import shutil
import tempfile
from pathlib import Path

import run_test

here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp())
shutil.copy(here / "qa_all.json", tmp)
os.chdir(tmp)
items = json.load(open("qa_all.json", encoding="utf-8"))[:5]
json.dump(items, open("qa_all.json", "w", encoding="utf-8"))

run_test.CONFIG_DIR = tmp
run_test.save_config("8951", "x", "fake-agent")
calls = []


def fake_ask(base, cfg, q):
    calls.append(q)
    if len(calls) == 2:
        raise RuntimeError("timeout")
    return next(i["answer"] for i in items if i["question"] == q)


run_test.ask = fake_ask
run_test.main()
run_test.main()
assert len(calls) == 6, calls
rows = list({r["id"]: r for r in csv.DictReader(open("results.csv", encoding="utf-8-sig"))}.values())
assert len(rows) == 5 and all(r["auto_pass"] == "True" for r in rows), rows
assert run_test.summary("results.csv")[:2] == (5, 5)

stopped = []
run_test.run("x", {}, items, tmp / "stop.csv", on_result=lambda n, t, r: stopped.append(n), should_stop=lambda: len(stopped) >= 2)
assert stopped == [1, 2] and len(run_test.latest_rows(tmp / "stop.csv")) == 2
print("run_test self-check ok")
