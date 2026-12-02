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

import make_qa_llm
import make_qa_other
import run_test
import tool_report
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
assert score("It did not fall; revenue was RM3,785 thousand against RM2,727 thousand.", made["false_premise"][0]["must"])
assert not score("Revenue fell because of weaker demand.", made["false_premise"][0]["must"])
assert score("There was no profit: a loss of RM806 thousand.", made["loss_trap"][0]["must"])
assert not score("A profit of RM806 thousand.", made["loss_trap"][0]["must"])
assert score("I could not find results for that period.", made["not_in_data"][0]["must"])


def key(value, kind="number", multiplier="1"):
    return {"value": value, "type": kind, "multiplier": multiplier}


forms, negative = make_qa_llm.key_forms(key("3,785", "amount", "1000"))
assert {"3785", "3785000", "3.8 million", "3.79 million"} <= set(forms) and not negative
assert make_qa_llm.key_forms(key("(806)", "amount", "1000"))[1]
assert "24 July 2026" in make_qa_llm.key_forms(key("Thursday, 24th July 2026", "date"))[0]
assert make_qa_llm.key_forms(key("10.30 a.m.", "name")) == (["10.30", "10:30"], False)
assert make_qa_llm.key_forms(key("Dato' Sri Lim Kok Wah", "name")) == (["Lim Kok Wah"], False)
assert make_qa_llm.key_forms(key("Messrs SC Lim, Ng & Co Sdn. Bhd.", "name")) == (["SC Lim, Ng & Co"], False)
assert "2.99" in make_qa_llm.key_forms(key("2.9900"))[0] and "2.9900" in make_qa_llm.key_forms(key("2.9900"))[0]
for weak in (key("4"), key("0.00"), key("3.440868845942623"), key("current year to date", "name")):
    assert make_qa_llm.key_forms(weak) == ([], False), weak
assert make_qa_llm.company_core("PACKET ONE NETWORKS (MALAYSIA) SDN. BHD.") == "packet one"
assert make_qa_llm.company_core("THE AYER MOLEK RUBBER COMPANY BERHAD") == "ayer molek"

text = announcement + ("\nNotice of AGM\nThe Annual General Meeting of Acme Berhad will be held on Thursday, 24 July 2026 at "
                       "10.30 a.m.\nChairman: Dato' Sri Lim Kok Wah\nThe Board recommends acquiring Beta Holdings Berhad.\n")
doc = {"id": 7, "company": "ACME BERHAD", "doctype": "bursa_announcement", "file": "a.html", "text": text}


def draft(question, answer, keys, **extra):
    return {"question": question, "answer": answer, "keys": keys, "quote": "", **extra}


agm = draft("When will the annual general meeting of Acme Berhad in 2026 be held?", "On 24 July 2026 at 10.30 a.m.",
            [key("24 July 2026", "date"), key("10.30 a.m.")], quote="will be held on Thursday, 24 July 2026 at 10.30 a.m.")
item, why = make_qa_llm.check(agm, doc, "factual", set())
assert why is None and item["category"] == "Factual" and item["document_id"] == 7 and item["quote"] == agm["quote"], why
assert score("It is on 24/07/2026 at 10:30am.", item["must"]) and not score("It is on 24 July 2026.", item["must"])
chairman = draft("Who chairs Acme Berhad in the 2026 notice?", "Dato' Sri Lim Kok Wah.", [key("Dato' Sri Lim Kok Wah", "name")])
assert score("Datuk Lim Kok Wah", make_qa_llm.check(chairman, doc, "factual", set())[0]["must"])
beta = draft("Which company does the board recommend acquiring, as announced in 2026 for Beta Holdings Berhad?",
             "Beta Holdings Berhad.", [key("Beta Holdings Berhad", "name")])
assert make_qa_llm.check(beta, doc, "factual", set())[1] == "no usable key"
rejected = {
    "does not stand alone": agm | {"question": "When will the meeting in this announcement of Acme Berhad in 2026 be held?"},
    "company not named": agm | {"question": "When will the annual general meeting in 2026 be held?"},
    "no date or period": agm | {"question": "When will the annual general meeting of Acme Berhad be held?"},
    "key not in the document": agm | {"keys": [key("25 July 2026", "date")]},
    "answer misses a key": agm | {"answer": "Soon."},
    "no usable key": draft("Is the annual general meeting of Acme Berhad on 24 July 2026?", "Yes, on 24 July 2026.",
                           [key("24 July 2026", "date"), key("4")]),
    "bad keys": agm | {"keys": []},
}
for reason, bad in rejected.items():
    assert make_qa_llm.check(bad, doc, "factual", set()) == (None, reason), reason
assert make_qa_llm.check(agm, doc, "factual", {make_qa_llm.words(agm["question"])}) == (None, "duplicate")
other = make_qa_llm.check(agm | {"question": "When will Beta Holdings Berhad's buyer hold its 2026 annual general meeting?"},
                          doc, "factual", set())
assert other[1] is None, other

revenue = draft("What was the revenue of Acme Berhad for the quarter ended 31 Mar 2026?", "RM3,785 thousand.",
                [key("3,785", "amount", "1000"), key("31 Mar 2026", "date")])
item, why = make_qa_llm.check(revenue, doc, "financial", set())
assert why is None and len(item["must"]) == 1 and score("about RM3.79 million", item["must"]) and score("RM3,785,000", item["must"])
change = draft("By what percentage did Acme Berhad's revenue change in the quarter ended 31 Mar 2026 against a year earlier?",
               "It rose 38.8%.", [key("38.8")], kind="calculation", inputs=["3,785", "2,727"], operation="percent_change")
item, why = make_qa_llm.check(change, doc, "tricky", set())
assert why is None and item["kind"] == "calculation" and item["must"] == [["38.8", "38.80", "39"]], (why, item)
gap = change | {"answer": "Up RM1,058 thousand.", "keys": [key("1,058", "amount", "1000")], "operation": "difference"}
item, why = make_qa_llm.check(gap, doc, "tricky", set())
assert why is None and score("Revenue was RM1.06 million higher.", item["must"]), why
assert make_qa_llm.check(change | {"answer": "It rose 40.0%."}, doc, "tricky", set())[1] == "answer misses a key"
assert make_qa_llm.check(change | {"inputs": ["9,999", "2,727"]}, doc, "tricky", set())[1] == "calculation does not add up"
assert make_qa_llm.check(change | {"operation": "none"}, doc, "tricky", set())[1] == "calculation does not add up"


class FakeCon:
    def close(self):
        pass


def fake_chat(settings, messages, out_schema=None, max_tokens=1500):
    asked_model.append((settings["model"], out_schema is not None))
    if out_schema:
        return {"items": [rejected["does not stand alone"], agm, chairman]}
    question = messages[-1]["content"].split("QUESTION: ")[1]
    return "On 24 July 2026 at 10.30 a.m." if "annual general meeting" in question else "I could not find that."


asked_model, rule_calls = [], []
make_qa_llm.db.connect = FakeCon
make_qa_llm.chat = fake_chat
make_qa_llm.documents = lambda con, t, seed, n: iter([doc, doc | {"id": 8}])
make_qa_llm.rule_tricky = lambda con, n, seed: rule_calls.append(n) or []
settings = {"url": "http://model.test/v1", "model": "m1"}
progress = []
items, thrown = make_qa_llm.make({"factual": 1}, settings, 5, lambda made, x: progress.append((made, x)))
assert [it["question"] for it in items] == [agm["question"]] and progress[-1] == (1, 1), progress
assert thrown == {"does not stand alone": 1} and asked_model == [("m1", True), ("m1", False)], (thrown, asked_model)
try:
    make_qa_llm.make({"factual": 2, "financial": 0}, settings, 5)
    raise AssertionError("expected too few questions")
except ValueError as e:
    assert str(e) == "Only 1 of the 2 Factual questions passed the checks. Ask for fewer.", e
assert make_qa_llm.make({"factual": 3}, settings, 5, should_stop=lambda: True) == ([], Counter())
try:
    make_qa_llm.make({"tricky": 5}, settings, 5)
    raise AssertionError("expected too few questions")
except ValueError as e:
    assert "of the 5 Challenging and tricky questions" in str(e), e
assert rule_calls == [2], rule_calls

tmp = Path(tempfile.mkdtemp())
run_test.CONFIG_DIR = tmp
web_app.LOGIN_FILE = tmp / "web_login.json"
web_app.DB_FILE = tmp / "web_db.json"
web_app.MODEL_FILE = tmp / "web_model.json"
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
asked = []


def fake_make(counts, settings, seed, progress, should_stop):
    asked.append((counts, settings))
    picked = []
    for t, n in counts.items():
        picked += [dict(it, type=t, category=make_qa_llm.TYPES[t], document_id=it.get("document_id"), quote="a line")
                   for it in other[:n]]
    progress(len(picked), 3)
    return picked, Counter({"duplicate": 3})


make_qa_llm.make = fake_make
opinions = []
make_qa_llm.second_opinion = lambda s, q, e, r: opinions.append(q) or {"verdict": "correct" if len(opinions) % 2 else "wrong", "reason": "r"}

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
assert call("/sources-and-follow-ups?name=" + run_name)[0] == 401
assert call("/api/login", {"password": "wrong"})[0] == 401
status, _, headers = call("/api/login", {"password": "test-password-1"})
assert status == 200 and "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
cookie = headers["Set-Cookie"].split(";")[0]

state = data("/api/state")
assert state["batches"] == [] and data("/api/batches") == []
assert state["types"] == [{"key": "factual", "label": "Factual", "default": 40}, {"key": "financial", "label": "Financial", "default": 40},
                          {"key": "tricky", "label": "Challenging and tricky", "default": 20}]
assert "model" not in state and web_app.load_model_settings() == make_qa_llm.DEFAULT
assert call("/api/model/save", {"url": "http://model.test/v1", "model": "m1"})[0] == 404
web_app.MODEL_FILE.write_text(json.dumps({"url": "http://model.test/v1", "model": "m1"}), encoding="utf-8")

for bad in ({"counts": {"factual": 0}}, {"counts": {"factual": "50"}}, {"counts": {"factual": 801}}, {"counts": {"other": 5}},
            {"counts": {"dates": 2}}, {"counts": {"factual": -1, "tricky": 5}}, {"counts": {"tricky": True}}, {"counts": 5}, {}):
    assert call("/api/batches/make", bad)[0] == 400, bad

job = wait(data("/api/batches/make", {"counts": {"factual": 3, "financial": 2, "tricky": 2}}))
code = job["results"]
folder = web_app.BATCHES_DIR / code
assert job["status"] == "finished" and web_app.BATCH.fullmatch(code) and job["done"] == job["total"] == 7, job
assert job["log"] == f"Done: batch {code} with 7 questions, in {folder}. 3 model questions were thrown away by the checks.", job
assert asked == [({"factual": 3, "financial": 2, "tricky": 2}, {"url": "http://model.test/v1", "model": "m1"})], asked
assert sorted(p.name for p in folder.iterdir()) == ["answers.csv", "questions.csv", "set.json"]
questions_csv, answers_csv = rows(folder / "questions.csv"), rows(folder / "answers.csv")
assert questions_csv[0] == ["id", "category", "question"] and [r[0] for r in questions_csv[1:]] == [str(i) for i in range(1, 8)]
types = ["Factual"] * 3 + ["Financial"] * 2 + ["Challenging and tricky"] * 2
assert [r[1] for r in questions_csv[1:]] == types
assert answers_csv[0] == ["id", "question", "answer", "source", "document_id", "quote"] and len(answers_csv) == 8
assert all(answers[r[1]] == r[2] and r[5] == "a line" for r in answers_csv[1:])
listed = data("/api/batches")
assert listed == [{"code": code, "count": 7, "types": dict(Counter(types)), "folder": str(folder), "made": listed[0]["made"]}]
questions = data("/api/batch?code=" + code)
assert [q["id"] for q in questions] == list(range(1, 8)) and "must" not in questions[0]
status, raw, headers = call(f"/batch-file?code={code}&file=answers.csv")
assert status == 200 and f'filename="{code}_answers.csv"' in headers["Content-Disposition"]
assert raw == (folder / "answers.csv").read_bytes()
assert call(f"/batch-file?code={code}&file=set.json")[0] == 400
assert call(f"/batch-file?code={code}&file=..%2F..%2Fweb_app.py")[0] == 400
assert call("/api/batch?code=..%2Fresults")[0] == 400
assert call("/api/batch?code=B20990101-000000")[0] == 404

second = wait(data("/api/batches/make", {"counts": {"tricky": 2}}))["results"]
assert asked[-1][0] == {"factual": 0, "financial": 0, "tricky": 2} and second != code
assert [q["category"] for q in data("/api/batch?code=" + second)] == ["Challenging and tricky"] * 2
assert [b["code"] for b in data("/api/batches")] == sorted([code, second], reverse=True)
make_qa_llm.make = lambda counts, settings, seed, progress, should_stop: ([], Counter())
empty = wait(data("/api/batches/make", {"counts": {"factual": 1}}))
assert empty["results"] is None and empty["log"] == "Stopped before any question was made.", empty
assert len(data("/api/batches")) == 2

assert data("/api/results")[0]["chatbot"] == "192.168.100.130:9853"
view = data("/api/results/view?name=" + run_name)
assert len(view["rows"]) == 300 and sum(r["auto"] for r in view["rows"]) == 237 and view["rows"][0]["model"] is None
view = data("/api/review", {"name": run_name, "ids": [57], "mark": "correct"})
assert next(r for r in view["rows"] if r["id"] == 57)["verdict"] == "PASS*"
fails = sum(r["verdict"] == "FAIL" for r in view["rows"])
judged = wait(data("/api/second-opinion", {"name": run_name}))
assert judged["status"] == "finished" and judged["done"] == judged["total"] == fails and judged["passed"] == (fails + 1) // 2, judged
view = data("/api/results/view?name=" + run_name)
assert sum(r["model"] is not None for r in view["rows"]) == fails > 50
assert all(r["model"] is None for r in view["rows"] if r["verdict"] != "FAIL")
assert next(r for r in view["rows"] if r["model"])["model"] in ({"verdict": "correct", "reason": "r"}, {"verdict": "wrong", "reason": "r"})
status, raw, _ = call("/api/second-opinion", {"name": run_name})
assert status == 400 and b"No failed answers" in raw
assert call("/api/second-opinion", {"name": "../web_app.py"})[0] == 400
status, raw_report, _ = call("/report?name=" + run_name)
assert status == 200 and b"238/300" in raw_report and b"window.print()" in raw_report
status, raw, headers = call("/download?name=" + run_name)
assert status == 200 and "attachment" in headers["Content-Disposition"] and raw.startswith(b"\xef\xbb\xbfid,")
assert call("/download?name=..%2Fweb_app.py")[0] == 400
assert b"You may also ask" not in raw_report and raw_report.count(b"Source:") == 1
status, raw, headers = call("/sources-and-follow-ups?name=" + run_name)
assert status == 200 and headers["Content-Disposition"].endswith('_sources_and_follow_ups.csv"')
assert raw.startswith(b"\xef\xbb\xbfid,category,question,source,follow_up_question\r\n") and raw.count(b"\r\n") > 100
assert call("/sources-and-follow-ups?name=..%2Fweb_app.py")[0] == 400
reply = "The dividend was **5 sen**.\n\nSource: DIVFEX AR2024.pdf, page 12\n\n**You may also ask:**\n- When was it paid?\n- What was the yield?\n"
assert tool_report.split_reply(reply) == ("The dividend was **5 sen**.", "DIVFEX AR2024.pdf, page 12", ["When was it paid?", "What was the yield?"])
assert tool_report.answer_only(reply) == "The dividend was 5 sen."
assert tool_report.split_reply("No extras here.") == ("No extras here.", "", [])

assert call("/api/run", b"x", ctype="text/plain")[0] == 415
assert call("/api/run", {"batch": code, "host": "a/b", "port": "1"})[0] == 400
assert data("/api/chatbot?port=9999")["saved"] is False
status, raw, _ = call("/api/chatbot/save", {"host": "127.0.0.1", "port": "9999", "api_key": "secret-key"})
assert status == 400 and b"Check key first" in raw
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

make_qa_llm.make = fake_make
made = len(data("/api/batches"))
status, raw, _ = call("/api/batches/make", {"counts": {"factual": 2}, "run": {"host": "127.0.0.1", "port": "9998"}})
assert status == 400 and b"Save an API key and agent for 127.0.0.1:9998 in tab 2 first." in raw
assert call("/api/batches/make", {"counts": {"factual": 2}, "run": "127.0.0.1:9999"})[0] == 400
assert len(data("/api/batches")) == made
both = wait(data("/api/batches/make", {"counts": {"factual": 2, "tricky": 1}, "run": {"host": "127.0.0.1", "port": "9999"}}))
assert both["status"] == "finished" and both["run"] and both["log"].endswith("Asking all of them to 127.0.0.1:9999 now."), both
ran = wait({"id": both["run"]})
assert ran["status"] == "finished" and ran["done"] == ran["total"] == 3, ran
assert ran["results"].startswith(both["results"] + "_127.0.0.1_9999_")
assert len(data("/api/results/view?name=" + ran["results"])["rows"]) == 3
assert "run" not in wait(data("/api/batches/make", {"counts": {"factual": 1}}))

data("/api/logout", {})
assert call("/api/batches")[0] == 401
server.shutdown()
print("web_app self-check ok")
