import argparse
import csv
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import Counter
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import db
import make_qa_llm
import run_test
import tool_report

APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
RESULTS_DIR = APP_DIR / "results"
BATCHES_DIR = APP_DIR / "batches"
LOGIN_FILE = run_test.CONFIG_DIR / "web_login.json"
DB_FILE = run_test.CONFIG_DIR / "web_db.json"
MODEL_FILE = run_test.CONFIG_DIR / "web_model.json"
SESSION_SECONDS = 12 * 3600
MAX_QUESTIONS = 800
QUESTION_TYPES = {"factual": 40, "financial": 40, "tricky": 20}
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css")}
HOST = re.compile(r"[A-Za-z0-9.-]{1,253}")
BATCH = re.compile(r"B\d{8}-\d{6}(-\d{1,3})?")
BATCH_FILES = {"questions.csv", "answers.csv"}
RESULTS_NAME = re.compile(r"[A-Za-z0-9_.-]+\.csv")
PRINT_BAR = ('<div class="noprint" style="position:sticky;top:0;background:#fff;padding:8px 0;margin-bottom:8px;'
             'border-bottom:1px solid #d0d7e2"><button onclick="window.print()" style="font-size:12pt;padding:6px 14px;'
             'cursor:pointer">Print / Save as PDF</button></div><style>@media print{.noprint{display:none}}</style>')

sessions = {}
jobs = {}
review_lock = threading.Lock()
make_lock = threading.Lock()
judge_lock = threading.Lock()


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000).hex()


def set_password(password):
    salt = secrets.token_bytes(16)
    LOGIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOGIN_FILE.write_text(json.dumps({"salt": salt.hex(), "hash": hash_password(password, salt)}), encoding="utf-8")
    os.chmod(LOGIN_FILE, 0o600)


def check_password(password):
    data = json.loads(LOGIN_FILE.read_text(encoding="utf-8"))
    return hmac.compare_digest(hash_password(password, bytes.fromhex(data["salt"])), data["hash"])


def load_db_settings():
    if DB_FILE.exists():
        return json.loads(DB_FILE.read_text(encoding="utf-8"))
    last = (db.pgpass_entries() or [["", "5434", "xuan_db_repository_db", "", ""]])[-1]
    return dict(zip(("host", "port", "database", "user"), last[:4]))


def apply_db(settings):
    for env, key in (("PGHOST", "host"), ("PGPORT", "port"), ("PGDATABASE", "database"), ("PGUSER", "user")):
        os.environ[env] = str(settings.get(key, ""))


def db_password_saved(s):
    want = (s.get("host", ""), str(s.get("port", "")), s.get("database", ""), s.get("user", ""))
    return any(all(f in ("*", v) for f, v in zip(e[:4], want)) for e in db.pgpass_entries())


def load_model_settings():
    saved = json.loads(MODEL_FILE.read_text(encoding="utf-8")) if MODEL_FILE.exists() else {}
    return make_qa_llm.DEFAULT | saved


def check_model(b):
    url = str(b.get("url") or "").strip().rstrip("/")
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not HOST.fullmatch(parts.hostname or "") or parts.query or parts.fragment:
        raise ValueError("The model address must look like http://127.0.0.1:8090/v1.")
    model = str(b.get("model") or "").strip()
    if not 0 < len(model) <= 200:
        raise ValueError("Fill in the model name.")
    return {"url": url, "model": model}


def check_host(value):
    value = str(value or "").strip()
    if not HOST.fullmatch(value):
        raise ValueError("Host must be a name or IP address, e.g. 192.168.100.130.")
    return value


def check_port(value):
    value = str(value or "").strip()
    if not value.isdigit() or not 0 < int(value) < 65536:
        raise ValueError("Port must be a number from 1 to 65535.")
    return value


def safe_file(folder, name, pattern):
    name = str(name or "")
    if not pattern.fullmatch(name):
        raise ValueError("Unknown file name.")
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not path.exists():
        raise FileNotFoundError(f"{name} was not found.")
    return path


def batch_dir(code):
    code = str(code or "")
    if not BATCH.fullmatch(code):
        raise ValueError("Unknown batch code.")
    folder = BATCHES_DIR / code
    if not (folder / "set.json").exists():
        raise FileNotFoundError(f"Batch {code} was not found.")
    return folder


def batch_items(folder):
    return json.loads((folder / "set.json").read_text(encoding="utf-8"))


def results_file(name):
    return safe_file(RESULTS_DIR, name, RESULTS_NAME)


def opinions_path(results):
    return Path(f"{results}.model.json")


def load_opinions(results):
    path = opinions_path(results)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def public(job):
    return {k: v for k, v in job.items() if k != "stop"}


def start_job(kind, label, work):
    job = {"id": secrets.token_hex(4), "kind": kind, "label": label, "status": "running", "done": 0, "total": 0,
           "passed": 0, "results": None, "error": None, "log": "", "started": time.strftime("%d %b %H:%M"),
           "stop": threading.Event()}
    jobs[job["id"]] = job

    def target():
        try:
            work(job)
            job["status"] = "stopped" if job["stop"].is_set() and job["done"] < job["total"] else "finished"
        except BaseException as e:
            job["status"], job["error"] = "failed", str(e) or type(e).__name__

    threading.Thread(target=target, daemon=True).start()
    return job


def view(path):
    rows = sorted(run_test.latest_rows(path), key=lambda r: int(r["id"]))
    review, opinions = run_test.load_review(path), load_opinions(path)
    return {"name": path.name, "rows": [
        {"id": int(r["id"]), "category": r["category"], "question": r["question"], "expected": r["expected"],
         "reply": r["reply"], "seconds": float(r["seconds"] or 0), "auto": r["auto_pass"] == "True",
         "verdict": run_test.verdict(r, review), "marked": int(r["id"]) in review, "model": opinions.get(r["id"])} for r in rows]}


def api_state(h, q, b):
    s = load_db_settings()
    types = [{"key": t, "label": make_qa_llm.TYPES[t], "default": default} for t, default in QUESTION_TYPES.items()]
    return {"db": {**s, "saved": db_password_saved(s)}, "batches": api_batches(h, q, b), "types": types,
            "model": load_model_settings()}


def api_db_save(h, q, b):
    s = {"host": check_host(b.get("host")), "port": check_port(b.get("port")),
         "database": str(b.get("database", "")).strip(), "user": str(b.get("user", "")).strip()}
    if not (s["database"] and s["user"]):
        raise ValueError("Fill in the database name and user.")
    if b.get("password"):
        db.save_login(s["host"], s["port"], s["database"], s["user"], str(b["password"]))
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    DB_FILE.write_text(json.dumps(s), encoding="utf-8")
    apply_db(s)
    return api_db_test(h, q, b)


def api_db_test(h, q, b):
    con = db.connect()
    try:
        return {"version": con.run("SELECT version()")[0][0]}
    finally:
        con.close()


def write_csv(path, columns, items):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(columns)
        w.writerows([it.get(c) for c in columns] for it in items)


def api_model_test(h, q, b):
    settings = check_model(b) if b.get("url") else load_model_settings()
    names = make_qa_llm.models(settings)
    if settings["model"] not in names:
        raise ValueError(f"The model server answers, but it has no model named {settings['model']}. It has: {', '.join(names) or 'none'}.")
    return {"model": settings["model"]}


def api_model_save(h, q, b):
    settings = check_model(b)
    MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    MODEL_FILE.write_text(json.dumps(settings), encoding="utf-8")
    return api_model_test(h, q, settings)


def save_batch(items):
    for i, it in enumerate(items, 1):
        it["id"] = i
    stamp = time.strftime("B%Y%m%d-%H%M%S")
    code, n = stamp, 1
    while (BATCHES_DIR / code).exists():
        n += 1
        code = f"{stamp}-{n}"
    folder = BATCHES_DIR / code
    folder.mkdir(parents=True)
    write_csv(folder / "questions.csv", ["id", "category", "question"], items)
    write_csv(folder / "answers.csv", ["id", "question", "answer", "source", "document_id", "quote"], items)
    (folder / "set.json").write_text(json.dumps(items, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return folder


def api_make(h, q, b):
    raw = b.get("counts")
    if not isinstance(raw, dict) or not set(raw) <= set(QUESTION_TYPES):
        raise ValueError("Give the number of questions for each question type.")
    counts = {t: raw.get(t, 0) for t in QUESTION_TYPES}
    if any(type(n) is not int or n < 0 for n in counts.values()):
        raise ValueError("Each number of questions must be a whole number, 0 or more.")
    total = sum(counts.values())
    if not 1 <= total <= MAX_QUESTIONS:
        raise ValueError(f"The total must be from 1 to {MAX_QUESTIONS} questions.")
    run = b.get("run")
    if run is not None and not isinstance(run, dict):
        raise ValueError("Give the chatbot host and port to ask the questions to.")
    chatbot = chatbot_config(run) if run else None
    if make_lock.locked():
        raise ValueError("Questions are already being made. Please wait for that to finish.")
    settings = load_model_settings()

    def work(job):
        with make_lock:
            job["total"] = total

            def progress(made, thrown):
                job["done"], job["log"] = made, f"{thrown} thrown away by the checks"

            items, thrown = make_qa_llm.make(counts, settings, secrets.randbits(32), progress, job["stop"].is_set)
            job["done"] = len(items)
            if not items:
                job["log"] = "Stopped before any question was made."
                return
            folder = save_batch(items)
            done = "Done" if len(items) == total else f"Stopped with {len(items)} of {total}"
            job["results"] = folder.name
            job["log"] = (f"{done}: batch {folder.name} with {len(items)} questions, in {folder}. "
                          f"{sum(thrown.values())} model questions were thrown away by the checks.")
            if chatbot and not job["stop"].is_set():
                host, port, cfg = chatbot
                job["run"] = start_run(host, port, cfg, batch_items(folder), new_results(folder, host, port))["id"]
                job["log"] += f" Asking all of them to {host}:{port} now."

    return public(start_job("make", f"Make {total} questions", work))


def api_batches(h, q, b):
    out = []
    folders = sorted(BATCHES_DIR.iterdir(), reverse=True) if BATCHES_DIR.exists() else []
    for folder in folders:
        if BATCH.fullmatch(folder.name) and (folder / "set.json").exists():
            items = batch_items(folder)
            out.append({"code": folder.name, "count": len(items), "types": Counter(it["category"] for it in items), "folder": str(folder),
                        "made": time.strftime("%d %b %Y %H:%M", time.localtime((folder / "set.json").stat().st_mtime))})
    return out


def api_batch(h, q, b):
    return [{k: it[k] for k in ("id", "category", "question", "answer")} for it in batch_items(batch_dir(q.get("code")))]


def page_batch_file(h, q, b):
    folder, name = batch_dir(q.get("code")), str(q.get("file") or "")
    if name not in BATCH_FILES:
        raise ValueError("Unknown file name.")
    return 200, (folder / name).read_bytes(), "text/csv", [("Content-Disposition", f'attachment; filename="{folder.name}_{name}"')]


def api_chatbot(h, q, b):
    cfg = run_test.load_config(check_port(q.get("port")))
    return {"saved": bool(cfg), "agent": cfg["model"] if cfg else ""}


def chatbot_key(b):
    port = check_port(b.get("port"))
    key = str(b.get("api_key") or "").strip() or (run_test.load_config(port) or {}).get("api_key", "")
    if not key:
        raise ValueError("Paste the API key for this port first.")
    return port, key


def api_agents(h, q, b):
    port, key = chatbot_key(b)
    return {"agents": run_test.list_agents(run_test.base_url(check_host(b.get("host")), port), key)}


def api_chatbot_save(h, q, b):
    port, key = chatbot_key(b)
    if not b.get("agent"):
        raise ValueError("Press Check key first, then pick an agent.")
    run_test.save_config(port, key, str(b["agent"]))
    return api_chatbot(h, {"port": port}, b)


def chatbot_config(b):
    host, port = check_host(b.get("host")), check_port(b.get("port"))
    cfg = run_test.load_config(port)
    if not cfg:
        raise ValueError(f"Save an API key and agent for {host}:{port} in tab 2 first.")
    return host, port, cfg


def new_results(folder, host, port):
    return RESULTS_DIR / f"{folder.name}_{host}_{port}_{time.strftime('%Y%m%d-%H%M%S')}.csv"


def start_run(host, port, cfg, chosen, path):
    base = run_test.base_url(host, port)

    def work(job):
        job["total"], job["results"] = len(chosen), path.name

        def on_result(n, total, row):
            job["done"], job["passed"] = n, job["passed"] + bool(row["auto_pass"])

        run_test.run(base, cfg, chosen, path, on_result, job["stop"].is_set)

    return start_job("run", f"{len(chosen)} question(s) to {host}:{port} ({cfg['model']})", work)


def api_run(h, q, b):
    host, port, cfg = chatbot_config(b)
    ids = {int(i) for i in b.get("ids") or []}
    if b.get("continue"):
        path = results_file(b["continue"])
        m = tool_report.RUN_NAME.match(path.stem)
        folder, done = batch_dir(m["set"] if m else ""), run_test.answered(path)
        chosen = [it for it in batch_items(folder) if (not ids or it["id"] in ids) and it["id"] not in done]
    else:
        folder = batch_dir(b.get("batch"))
        chosen = [it for it in batch_items(folder) if not ids or it["id"] in ids]
        path = new_results(folder, host, port)
    if not chosen:
        raise ValueError("No questions left to ask.")
    return public(start_run(host, port, cfg, chosen, path))


def api_jobs(h, q, b):
    return [public(j) for j in list(jobs.values())[::-1][:20]]


def api_stop(h, q, b):
    jobs[str(b.get("id"))]["stop"].set()
    return {"ok": True}


def api_results(h, q, b):
    RESULTS_DIR.mkdir(exist_ok=True)
    out = []
    for path in sorted(RESULTS_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True):
        m = tool_report.RUN_NAME.match(path.stem)
        out.append({"name": path.name, "set": m["set"] if m else "", "chatbot": f"{m['host']}:{m['port']}" if m else "",
                    "when": time.strftime("%d %b %Y %H:%M", time.localtime(path.stat().st_mtime))})
    return out


def api_view(h, q, b):
    return view(results_file(q.get("name")))


def api_review(h, q, b):
    path = results_file(b.get("name"))
    mark = b.get("mark")
    if mark not in ("correct", "wrong", None):
        raise ValueError("Mark must be correct, wrong or empty.")
    with review_lock:
        review = run_test.load_review(path)
        for i in b.get("ids") or []:
            if mark:
                review[int(i)] = mark
            else:
                review.pop(int(i), None)
        run_test.save_review(path, review)
    return view(path)


def api_second_opinion(h, q, b):
    path = results_file(b.get("name"))
    if judge_lock.locked():
        raise ValueError("The model is already checking answers. Please wait for that to finish.")
    review, opinions = run_test.load_review(path), load_opinions(path)
    todo = [r for r in run_test.latest_rows(path) if run_test.verdict(r, review) == "FAIL" and r["id"] not in opinions]
    if not todo:
        raise ValueError("No failed answers are left for the model to check.")
    settings = load_model_settings()

    def work(job):
        with judge_lock:
            job["total"], job["results"] = len(todo), path.name
            for n, r in enumerate(todo, 1):
                if job["stop"].is_set():
                    break
                try:
                    opinion = make_qa_llm.second_opinion(settings, r["question"], r["expected"], r["reply"])
                    opinion = {"verdict": opinion["verdict"], "reason": str(opinion["reason"])}
                except (ValueError, KeyError, TypeError):
                    opinion = {"verdict": "unsure", "reason": "The model gave no clear answer."}
                with review_lock:
                    saved = load_opinions(path)
                    saved[r["id"]] = opinion
                    opinions_path(path).write_text(json.dumps(saved, indent=1), encoding="utf-8")
                job["done"], job["passed"] = n, job["passed"] + (opinion["verdict"] == "correct")

    return public(start_job("judge", f"Second opinion on {len(todo)} FAIL(s)", work))


def page_report(h, q, b):
    path = results_file(q.get("name"))
    rows, review = run_test.latest_rows(path), run_test.load_review(path)
    html = tool_report.build_html(rows, {r["id"]: run_test.verdict(r, review) for r in rows}, path)
    return 200, html.replace("<body>", "<body>" + PRINT_BAR, 1), "text/html"


def page_download(h, q, b):
    path = results_file(q.get("name"))
    return 200, path.read_bytes(), "text/csv", [("Content-Disposition", f'attachment; filename="{path.name}"')]


ROUTES = {
    ("GET", "/api/state"): api_state,
    ("POST", "/api/db/save"): api_db_save,
    ("POST", "/api/db/test"): api_db_test,
    ("POST", "/api/batches/make"): api_make,
    ("GET", "/api/batches"): api_batches,
    ("GET", "/api/batch"): api_batch,
    ("GET", "/batch-file"): page_batch_file,
    ("GET", "/api/chatbot"): api_chatbot,
    ("POST", "/api/chatbot/agents"): api_agents,
    ("POST", "/api/chatbot/save"): api_chatbot_save,
    ("POST", "/api/run"): api_run,
    ("GET", "/api/jobs"): api_jobs,
    ("POST", "/api/jobs/stop"): api_stop,
    ("GET", "/api/results"): api_results,
    ("GET", "/api/results/view"): api_view,
    ("POST", "/api/review"): api_review,
    ("POST", "/api/second-opinion"): api_second_opinion,
    ("POST", "/api/model/save"): api_model_save,
    ("POST", "/api/model/test"): api_model_test,
    ("GET", "/report"): page_report,
    ("GET", "/download"): page_download,
}


class Handler(BaseHTTPRequestHandler):
    server_version = "ChatbotQATool"

    def send(self, code, body, ctype="application/json", headers=()):
        if isinstance(body, bytes):
            data = body
        else:
            data = (json.dumps(body) if ctype == "application/json" else body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def token(self):
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return jar["qa_session"].value if "qa_session" in jar else ""

    def authed(self):
        return sessions.get(self.token(), 0) > time.time()

    def json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ValueError("Request too large.")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def route(self, method):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if method == "GET" and url.path in STATIC:
                name, ctype = STATIC[url.path]
                return self.send(200, (WEB_DIR / name).read_bytes(), ctype)
            if method == "POST" and self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self.send(415, {"error": "Send JSON."})
            if (method, url.path) == ("POST", "/api/login"):
                return self.login()
            if (method, url.path) == ("POST", "/api/logout"):
                sessions.pop(self.token(), None)
                return self.send(200, {"ok": True}, headers=[("Set-Cookie", "qa_session=; Max-Age=0; Path=/")])
            if not self.authed():
                return self.send(401, {"error": "Please log in."})
            handler = ROUTES.get((method, url.path))
            if not handler:
                return self.send(404, {"error": "Not found."})
            out = handler(self, query, self.json_body() if method == "POST" else {})
            return self.send(*out) if isinstance(out, tuple) else self.send(200, out)
        except (ValueError, KeyError) as e:
            return self.send(400, {"error": str(e).strip("'") or "Bad request."})
        except FileNotFoundError as e:
            return self.send(404, {"error": str(e)})
        except BaseException as e:
            return self.send(500, {"error": str(e) or type(e).__name__})

    def login(self):
        if not check_password(str(self.json_body().get("password", ""))):
            return self.send(401, {"error": "Wrong password."})
        token = secrets.token_urlsafe(32)
        sessions[token] = time.time() + SESSION_SECONDS
        return self.send(200, {"ok": True}, headers=[
            ("Set-Cookie", f"qa_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_SECONDS}")])


def make_server(host, port):
    os.chdir(APP_DIR)
    RESULTS_DIR.mkdir(exist_ok=True)
    apply_db(load_db_settings())
    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description="Chatbot QA Tool - web version")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--set-password", action="store_true", help="set the password for the web page, then exit")
    args = parser.parse_args()
    if args.set_password:
        password = os.environ.get("QA_TOOL_PASSWORD") or getpass.getpass("New password for the web page: ")
        if len(password) < 8:
            raise SystemExit("Use at least 8 characters.")
        set_password(password)
        print(f"Password saved in {LOGIN_FILE}")
        return
    if not LOGIN_FILE.exists():
        raise SystemExit("Set a password first:  python web_app.py --set-password")
    server = make_server(args.host, args.port)
    print(f"Chatbot QA Tool running on http://{args.host}:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
