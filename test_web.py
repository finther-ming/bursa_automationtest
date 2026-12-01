import json
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import make_qa
import make_qa_other
import run_test
import web_app

assert make_qa_other.quotas(300) == make_qa_other.QUOTA
assert all(sum(make_qa_other.quotas(n).values()) == n for n in (1, 7, 50, 299, 301, 450))

tmp = Path(tempfile.mkdtemp())
run_test.CONFIG_DIR = tmp
web_app.LOGIN_FILE = tmp / "web_login.json"
web_app.DB_FILE = tmp / "web_db.json"
web_app.RESULTS_DIR = tmp / "results"
web_app.RESULTS_DIR.mkdir()
run_name = "qa_other_192.168.100.130_9853_20261201-120000.csv"
shutil.copy(web_app.APP_DIR / "results_9853_other.csv", web_app.RESULTS_DIR / run_name)
web_app.set_password("test-password-1")
items = {it["id"]: it for it in json.load(open(web_app.APP_DIR / "qa_other.json", encoding="utf-8"))}
run_test.ask = lambda base, cfg, q: next(it["answer"] for it in items.values() if it["question"] == q)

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


assert call("/")[0] == 200 and b"Chatbot QA Tool" in call("/")[1]
assert call("/app.js")[0] == 200 and call("/app.css")[0] == 200
assert call("/api/sets")[0] == 401
assert call("/report?name=" + run_name)[0] == 401
assert call("/api/login", {"password": "wrong"})[0] == 401
status, _, headers = call("/api/login", {"password": "test-password-1"})
assert status == 200 and "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
cookie = headers["Set-Cookie"].split(";")[0]

sets = data("/api/sets")
assert {s["name"]: s["count"] for s in sets}["qa_other.json"] == 300
questions = data("/api/set?name=qa_other.json")
assert len(questions) == 300 and "must" not in questions[0]
assert call("/api/set?name=../db.py")[0] == 400
assert call("/api/set?name=qa_missing.json")[0] == 404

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
assert call("/api/run", {"set": "qa_other.json", "host": "a/b", "port": "1"})[0] == 400
assert data("/api/chatbot?port=9999")["saved"] is False
saved = data("/api/chatbot/save", {"host": "127.0.0.1", "port": "9999", "api_key": "secret-key", "agent": "agent_x"})
assert saved == {"saved": True, "agent": "agent_x"}
assert b"secret-key" not in call("/api/chatbot?port=9999")[1]

def wait(job):
    for _ in range(100):
        job = next(j for j in data("/api/jobs") if j["id"] == job["id"])
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError(job)


for bad in ({"count": 0}, {"count": "50"}, {"count": 801}, {}):
    assert call("/api/sets/make", bad)[0] == 400, bad
asked = []
make_qa.build = lambda n, seed: asked.append(("divfex", n)) or [{"id": 0, "question": f"d{i}"} for i in range(n)]
make_qa_other.build = lambda n, seed: asked.append(("other", n)) or [{"id": 0, "question": f"o{i}"} for i in range(n)]


def make(count):
    asked.clear()
    job = wait(data("/api/sets/make", {"count": count}))
    path = web_app.APP_DIR / f"qa_random_{count}.json"
    try:
        assert job["status"] == "finished" and job["results"] == path.name, job
        assert job["log"] == f"Done: {count} random questions saved as {path.name}. Pick it in tab 2.", job
        listed = {s["name"]: (s["label"], s["count"]) for s in data("/api/sets")}
        assert listed[path.name] == ("Random questions", count), listed
        return list(asked), json.loads(path.read_text(encoding="utf-8"))
    finally:
        path.unlink(missing_ok=True)


calls, made = make(5)
assert calls == [("divfex", 2), ("other", 3)], calls
assert [it["id"] for it in made] == [1, 2, 3, 4, 5]
assert sorted(it["question"] for it in made) == ["d0", "d1", "o0", "o1", "o2"]
assert make(1)[0] == [("other", 1)]

job = wait(data("/api/run", {"set": "qa_other.json", "host": "127.0.0.1", "port": "9999", "ids": [1, 2, 3]}))
assert job["status"] == "finished" and job["done"] == 3 and job["passed"] == 3, job
assert len(data("/api/results/view?name=" + job["results"])["rows"]) == 3

data("/api/logout", {})
assert call("/api/sets")[0] == 401
server.shutdown()
print("web_app self-check ok")
