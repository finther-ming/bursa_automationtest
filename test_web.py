import csv
import json
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

import make_qa
import make_qa_other
import run_test
import web_app
from score import score

pool = [{"category": "a", "company": f"A{i}", "question": f"a{i}"} for i in range(10)]
pool += [{"category": "b", "company": f"B{i}", "question": f"b{i}"} for i in range(3)]
pool += [{"category": "c", "company": "C", "question": f"c{i}"} for i in range(5)]
assert Counter(c["category"] for c in make_qa_other.pick(pool, [("AB", ["a", "b"], 6)], 1)) == {"a": 3, "b": 3}
assert Counter(c["category"] for c in make_qa_other.pick(pool, [("AB", ["a", "b"], 12)], 1)) == {"a": 9, "b": 3}
assert len(make_qa_other.pick(pool, [("C", ["c"], 2)], 1)) == 2
for groups in ([("AB", ["a", "b"], 14)], [("C", ["c"], 3)]):
    try:
        make_qa_other.pick(pool, groups, 1)
        raise AssertionError(groups)
    except SystemExit as e:
        assert str(e).startswith("Only ") and groups[0][0] in str(e), e

announcement = "\n".join(["", "Company Name", "ACME BERHAD", "Financial Year End", "30 Jun 2026", "Quarter", "3 Qtr",
                          "for the financial period ended", "31 Mar 2026", "have not been audited", "Currency: Malaysian Ringgit (MYR)",
                          "SUMMARY OF KEY FINANCIAL INFORMATION", "Revenue", "3,785", "2,727", "5,868", "5,238",
                          "Profit/(loss) before tax", "921", "1,365", "5,559", "2,129",
                          "Profit/(loss) for the period", "(806)", "1,866", "5,235", "2,529"])
made = {}
for it in make_qa_other.financial_items(1, "ACME BERHAD", "REF1", announcement):
    made.setdefault(it["category"], []).append(it)
    assert score(it["answer"], it["must"]), it
assert {k: len(v) for k, v in made.items()} == {"financial_results": 6, "compare_quarters": 2, "false_premise": 1, "loss_trap": 1, "not_in_data": 1}
revenue, profit = made["compare_quarters"]
assert score("Revenue rose by RM1.06 million year on year.", revenue["must"])
assert not score("Revenue fell by RM1,058 thousand.", revenue["must"]) and not score("Revenue rose by RM3,785 thousand.", revenue["must"])
assert score("Profit before tax decreased by RM444 thousand.", profit["must"])
assert "why did the revenue fall" in made["false_premise"][0]["question"]
assert score("It did not fall; revenue was RM3,785 thousand against RM2,727 thousand.", made["false_premise"][0]["must"])
assert not score("Revenue fell because of weaker demand.", made["false_premise"][0]["must"])
assert score("There was no profit: a loss of RM806 thousand.", made["loss_trap"][0]["must"])
assert not score("A profit of RM806 thousand.", made["loss_trap"][0]["must"])
assert "31 Mar 2036" in made["not_in_data"][0]["question"]
assert score("I could not find results for that period.", made["not_in_data"][0]["must"])
assert not score("Revenue was RM3,785 thousand.", made["not_in_data"][0]["must"])

tmp = Path(tempfile.mkdtemp())
run_test.CONFIG_DIR = tmp
web_app.LOGIN_FILE = tmp / "web_login.json"
web_app.DB_FILE = tmp / "web_db.json"
web_app.RESULTS_DIR = tmp / "results"
web_app.BATCHES_DIR = tmp / "batches"
web_app.RESULTS_DIR.mkdir()
run_name = "qa_other_192.168.100.130_9853_20261201-120000.csv"
shutil.copy(web_app.APP_DIR / "results_9853_other.csv", web_app.RESULTS_DIR / run_name)
web_app.set_password("test-password-1")
divfex = json.load(open(web_app.APP_DIR / "qa_all.json", encoding="utf-8"))
other = json.load(open(web_app.APP_DIR / "qa_other.json", encoding="utf-8"))
answers = {it["question"]: it["answer"] for it in divfex + other}
run_test.ask = lambda base, cfg, q: answers[q]
asked, extras = [], []
make_qa.generated = lambda: [dict(it) for it in divfex if it["category"].startswith("financials")]
make_qa.hand_checked = lambda: [dict(it) for it in divfex if not it["category"].startswith("financials")]
make_qa_other.build = lambda groups, seed, extra: asked.append(groups) or extras.append(extra) or [
    dict(it) for _, cats, n in groups for it in [x for x in other + list(extra) if x["category"] in cats][:n]]

server = web_app.make_server("127.0.0.1", 0)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_address[1]}"
cookie = ""


def call(path, body=None, ctype="application/json"):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    req = urllib.request.Request(base + path, data=data, method="GET" if body is None else "POST")
    if body is not None:
        req.add_header("Content-Type", ctype)
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, raw, r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def data(path, body=None):
    status, raw, _ = call(path, body)
    assert status == 200, (path, status, raw[:200])
    return json.loads(raw)


def wait(job):
    for _ in range(100):
        job = next(j for j in data("/api/jobs") if j["id"] == job["id"])
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError(job)


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


assert call("/")[0] == 200 and b"Chatbot QA Tool" in call("/")[1]
assert call("/app.js")[0] == 200 and call("/app.css")[0] == 200
assert call("/api/batches")[0] == 401
assert call("/report?name=" + run_name)[0] == 401
assert call("/api/login", {"password": "wrong"})[0] == 401
status, _, headers = call("/api/login", {"password": "test-password-1"})
assert status == 200 and "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
cookie = headers["Set-Cookie"].split(";")[0]

state = data("/api/state")
assert state["batches"] == [] and data("/api/batches") == []
assert state["types"][-1] == {"key": "challenging", "label": "Challenging and tricky", "default": 10}
assert [t["key"] for t in state["types"]] == list(web_app.QUESTION_TYPES)
for bad in ({"counts": {"financial": 0}}, {"counts": {"financial": "50"}}, {"counts": {"financial": 801}}, {"counts": {"other": 5}},
            {"counts": {"checked": 2}}, {"counts": {"financial": -1, "dates": 5}}, {"counts": {"dates": True}}, {"counts": 5}, {}):
    assert call("/api/batches/make", bad)[0] == 400, bad

job = wait(data("/api/batches/make", {"counts": {"financial": 3, "dates": 2, "warrants": 0, "stocks": 1, "challenging": 1}}))
code = job["results"]
folder = web_app.BATCHES_DIR / code
assert job["status"] == "finished" and web_app.BATCH.fullmatch(code), job
assert job["log"] == f"Done: batch {code} with 7 questions, in {folder}", job
tricky = web_app.QUESTION_TYPES["challenging"][2]
assert asked == [[("Financial results", ["financial_results"], 3),
                  ("Meeting and report dates", ["annual_report_date", "general_meeting"], 2),
                  ("Stock codes and names", ["stock_code", "stock_name"], 1), ("Challenging and tricky", tricky, 1)]], asked
assert Counter(it["category"] for it in extras[0]) == {"financial_results": 274, "hand_checked": 21}
assert all(it["company"] == "DIVFEX Berhad" and it["document_id"] is None for it in extras[0])
assert sorted(p.name for p in folder.iterdir()) == ["answers.csv", "questions.csv", "set.json"]
questions_csv, answers_csv = rows(folder / "questions.csv"), rows(folder / "answers.csv")
assert questions_csv[0] == ["id", "category", "question"] and [r[0] for r in questions_csv[1:]] == [str(i) for i in range(1, 8)]
types = ["Financial results"] * 3 + ["Meeting and report dates"] * 2 + ["Stock codes and names", "Challenging and tricky"]
assert [r[1] for r in questions_csv[1:]] == types
assert answers_csv[0] == ["id", "question", "answer", "source"] and len(answers_csv) == 8
assert all(answers[r[1]] == r[2] for r in answers_csv[1:])
listed = data("/api/batches")
assert listed == [{"code": code, "count": 7, "types": dict(Counter(types)), "folder": str(folder), "made": listed[0]["made"]}]
assert list(listed[0]["types"]) == list(dict.fromkeys(types))
questions = data("/api/batch?code=" + code)
assert [q["id"] for q in questions] == list(range(1, 8)) and "must" not in questions[0]
status, raw, headers = call(f"/batch-file?code={code}&file=answers.csv")
assert status == 200 and f'filename="{code}_answers.csv"' in headers["Content-Disposition"]
assert raw == (folder / "answers.csv").read_bytes()
assert call(f"/batch-file?code={code}&file=set.json")[0] == 400
assert call(f"/batch-file?code={code}&file=..%2F..%2Fweb_app.py")[0] == 400
assert call("/api/batch?code=..%2Fresults")[0] == 400
assert call("/api/batch?code=B20990101-000000")[0] == 404

asked.clear()
second = wait(data("/api/batches/make", {"counts": {"challenging": 2}}))["results"]
assert asked == [[("Challenging and tricky", tricky, 2)]] and second != code
assert [q["category"] for q in data("/api/batch?code=" + second)] == ["Challenging and tricky"] * 2
assert [b["code"] for b in data("/api/batches")] == sorted([code, second], reverse=True)

assert data("/api/results")[0]["chatbot"] == "192.168.100.130:9853"
view = data("/api/results/view?name=" + run_name)
assert len(view["rows"]) == 300 and sum(r["auto"] for r in view["rows"]) == 237
view = data("/api/review", {"name": run_name, "ids": [57], "mark": "correct"})
assert next(r for r in view["rows"] if r["id"] == 57)["verdict"] == "PASS*"
status, raw, _ = call("/report?name=" + run_name)
assert status == 200 and b"238/300" in raw and b"window.print()" in raw
status, raw, headers = call("/download?name=" + run_name)
assert status == 200 and "attachment" in headers["Content-Disposition"] and raw.startswith(b"\xef\xbb\xbfid,")
assert call("/download?name=..%2Fweb_app.py")[0] == 400

assert call("/api/run", b"x", ctype="text/plain")[0] == 415
assert call("/api/run", {"batch": code, "host": "a/b", "port": "1"})[0] == 400
assert data("/api/chatbot?port=9999")["saved"] is False
saved = data("/api/chatbot/save", {"host": "127.0.0.1", "port": "9999", "api_key": "secret-key", "agent": "agent_x"})
assert saved == {"saved": True, "agent": "agent_x"}
assert b"secret-key" not in call("/api/chatbot?port=9999")[1]

job = wait(data("/api/run", {"batch": code, "host": "127.0.0.1", "port": "9999", "ids": [1, 2, 3]}))
assert job["status"] == "finished" and job["done"] == 3 and job["passed"] == 3, job
assert job["results"].startswith(code + "_127.0.0.1_9999_")
assert data("/api/results")[0]["set"] == code
assert len(data("/api/results/view?name=" + job["results"])["rows"]) == 3
rest = wait(data("/api/run", {"batch": second, "host": "127.0.0.1", "port": "9999", "continue": job["results"]}))
assert rest["status"] == "finished" and rest["done"] == 4 and rest["results"] == job["results"], rest
assert len(data("/api/results/view?name=" + job["results"])["rows"]) == 7

data("/api/logout", {})
assert call("/api/batches")[0] == 401
server.shutdown()
print("web_app self-check ok")
