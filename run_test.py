import csv
import getpass
import json
import os
import sys
import time
from pathlib import Path

import requests

from score import score

CONFIG_DIR = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "librechat_qa"
FIELDS = ["id", "category", "question", "expected", "reply", "auto_pass", "seconds"]


def base_url(host, port):
    return f"http://{host}:{port}/api/agents/v1"


def config_path(port):
    return CONFIG_DIR / f"config{'' if str(port) == '8951' else f'_{port}'}.json"


def load_config(port):
    path = config_path(port)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def save_config(port, api_key, model):
    path = config_path(port)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"api_key": api_key, "model": model}), encoding="utf-8")
    os.chmod(path, 0o600)


def list_agents(base, api_key):
    r = requests.get(f"{base}/models", headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Key rejected by LibreChat ({r.status_code}): {r.text[:200]}")
    return [m["id"] for m in r.json().get("data", [])]


def ask(base, cfg, question):
    r = requests.post(f"{base}/chat/completions", timeout=300,
                      headers={"Authorization": f"Bearer {cfg['api_key']}"},
                      json={"model": cfg["model"], "stream": False,
                            "messages": [{"role": "user", "content": question}]})
    r.raise_for_status()
    if "text/event-stream" in r.headers.get("Content-Type", ""):
        parts = []
        for line in r.text.splitlines():
            if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]"):
                delta = json.loads(line[5:])["choices"][0].get("delta", {})
                parts.append(delta.get("content") or "")
        return "".join(parts)
    return r.json()["choices"][0]["message"]["content"]


def latest_rows(results):
    if not Path(results).exists():
        return []
    with open(results, encoding="utf-8-sig") as f:
        return list({r["id"]: r for r in csv.DictReader(f)}.values())


def answered(results):
    return {int(r["id"]) for r in latest_rows(results) if not r["reply"].startswith("ERROR")}


def run(base, cfg, items, results, on_result=None, should_stop=lambda: False):
    results = Path(results)
    results.parent.mkdir(parents=True, exist_ok=True)
    new_file = not results.exists()
    with open(results, "a", newline="", encoding="utf-8-sig" if new_file else "utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        if new_file:
            w.writeheader()
        for n, it in enumerate(items, 1):
            if should_stop():
                break
            t = time.time()
            try:
                reply = ask(base, cfg, it["question"])
                ok = score(reply, it["must"])
            except Exception as e:
                reply, ok = f"ERROR: {e}", False
            row = {"id": it["id"], "category": it["category"], "question": it["question"],
                   "expected": it["answer"], "reply": reply, "auto_pass": ok, "seconds": round(time.time() - t, 1)}
            w.writerow(row)
            f.flush()
            if on_result:
                on_result(n, len(items), row)


def review_path(results):
    return Path(f"{results}.review.json")


def load_review(results):
    path = review_path(results)
    return {int(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()} if path.exists() else {}


def save_review(results, review):
    review_path(results).write_text(json.dumps(review, indent=1), encoding="utf-8")


def verdict(row, review):
    if row["reply"].startswith("ERROR"):
        return "ERROR"
    auto = row["auto_pass"] == "True"
    mark = review.get(int(row["id"]))
    if mark == "correct":
        return "PASS" if auto else "PASS*"
    if mark == "wrong":
        return "FAIL*" if auto else "FAIL"
    return "PASS" if auto else "FAIL"


def summary(results):
    rows = latest_rows(results)
    cats = {}
    for r in rows:
        c = cats.setdefault(r["category"], [0, 0])
        c[0] += r["auto_pass"] == "True"
        c[1] += 1
    return sum(c[0] for c in cats.values()), len(rows), cats


def setup(base, port):
    key = getpass.getpass("LibreChat API key (hidden as you type): ").strip()
    try:
        agents = list_agents(base, key)
    except RuntimeError as e:
        sys.exit(str(e))
    if not agents:
        sys.exit("This key can see no agents. Share the agent with your account or create one first.")
    for i, a in enumerate(agents, 1):
        print(f"  {i}. {a}")
    pick = input(f"Which agent to test? [1-{len(agents)}, default 1]: ").strip() or "1"
    save_config(port, key, agents[int(pick) - 1])
    return load_config(port)


def main():
    host, port = os.environ.get("LC_HOST", "192.168.68.66"), os.environ.get("LC_PORT", "8951")
    question_set = os.environ.get("LC_SET", "")
    base = base_url(host, port)
    results = Path(f"results{'' if port == '8951' else f'_{port}'}{'_' + question_set if question_set else ''}.csv")
    cfg = load_config(port)
    if "--reset" in sys.argv or not cfg:
        cfg = setup(base, port)
    print(f"Testing agent: {cfg['model']}")
    items = json.load(open(f"qa_{question_set or 'all'}.json", encoding="utf-8"))
    done = answered(results)
    todo = [it for it in items if it["id"] not in done]
    print(f"{len(done)} already answered, {len(todo)} to go")
    run(base, cfg, todo, results, on_result=lambda n, total, row: print(
        f"[{n}/{total}] #{row['id']} {'PASS' if row['auto_pass'] else 'FAIL'} {row['seconds']}s  {row['question'][:70]}"))
    passed, total, cats = summary(results)
    print(f"\nPASSED {passed}/{total} ({100 * passed / max(total, 1):.1f}%)")
    for name, (p, n) in sorted(cats.items()):
        print(f"  {name:22} {p}/{n}")


if __name__ == "__main__":
    main()
