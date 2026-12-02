import json
import random
import re
from collections import Counter
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from itertools import zip_longest

import requests

import db
import make_qa
import make_qa_other
from make_qa import plain
from make_qa_other import date_forms, decimal_forms, field, number
from score import hit, norm, score

DEFAULT = {"url": "http://127.0.0.1:8090/v1", "model": "Qwen/Qwen3-Next-80B-A3B-Instruct-FP8"}
TYPES = {"factual": "Factual", "financial": "Financial", "tricky": "Challenging and tricky"}
FORM = "SUMMARY OF KEY FINANCIAL INFORMATION"
SOURCES = {
    "factual": [("bursa_announcement", False), ("general_announcement", None), ("shareholder_meeting", None)],
    "financial": [("bursa_announcement", True), ("financial_results", None)],
    "tricky": [("bursa_announcement", True), ("financial_results", None)],
}
NOT_THE_COMPANY = ["BURSA MALAYSIA SECURITIES BERHAD", "MALAYSIA SECURITIES BERHAD", "# HOLDINGS BERHAD", "SHAREHOLDERS' FUND"]
TITLES = re.compile(r"^(messrs|mr|mrs|ms|dr|ir|prof|encik|puan|tun|tan sri|dato' sri|dato'|datuk seri|datuk|dato)\.?\s+", re.I)
COMPANY_END = re.compile(r",?\s+(sdn\.?\s*bhd|berhad|bhd|limited|ltd|plc)\.?$", re.I)
MAX_CHARS = 20000
PER_DOC = 2
PER_COMPANY = 2
SYSTEM = "You work with Bursa Malaysia company documents. You use only facts that are written in the document you are given."
VAGUE = re.compile(r"\b(this|the above|the said|said) (announcement|document|report|notice|circular|press release|text|table)\b|\bthe above\b", re.I)
NUM = re.compile(r"\(?-?\d[\d,]*(?:\.\d+)?\)?")
SCALE = {"thousand": 1000, "million": 10 ** 6, "mil": 10 ** 6, "billion": 10 ** 9, "bil": 10 ** 9}
SCALE_WORD = re.compile(r"\b(thousand|million|mil|billion|bil)\b", re.I)
SUFFIX = re.compile(r"\b(berhad|bhd|sdn|limited|ltd|plc|the|holdings?|group|corporation|corp|company|co|inc)\b")
LOSS = ["loss", "negative", "deficit", "-rm"]
NUMERIC = re.compile(r"(RM|MYR|USD|SGD|S\$|\$)?\s*\(?-?\d[\d,]*(\.\d+)?\)?\s*(%|sen|thousand|million|mil|billion|bil|units?|shares?)?\.?", re.I)
TIME = re.compile(r"(\d{1,2})[.:](\d{2})\s*([ap])\.?\s*m\.?", re.I)
RULE_KINDS = ["false_premise", "loss_trap", "not_in_data"]
DATE = re.compile(r"\d{1,2} [A-Za-z]{3,9}\.?,? \d{4}|[A-Za-z]{3,9}\.? \d{1,2}, \d{4}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}-[A-Za-z]{3}-\d{4}")
DATE_FORMATS = ("%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%d %B, %Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y")

KEY = {"type": "object", "properties": {
    "value": {"type": "string"},
    "type": {"type": "string", "enum": ["amount", "number", "date", "name"]},
    "multiplier": {"type": "string", "enum": ["1", "1000", "1000000"]}},
    "required": ["value", "type", "multiplier"]}
DRAFT = {"question": {"type": "string"}, "answer": {"type": "string"}, "keys": {"type": "array", "items": KEY}, "quote": {"type": "string"}}
TRICKY = {"kind": {"type": "string", "enum": ["calculation", "comparison"]},
          "inputs": {"type": "array", "items": {"type": "string"}},
          "operation": {"type": "string", "enum": ["none", "difference", "sum", "percent_change"]}}


def schema(t):
    props = DRAFT | (TRICKY if t == "tricky" else {})
    one = {"type": "object", "properties": props, "required": list(props)}
    return {"type": "object", "properties": {"items": {"type": "array", "items": one}}, "required": ["items"]}


TASK = {
    "factual": "Write 3 factual questions that the document answers, about things like dates, meetings, people, companies, "
               "contracts, prices, quantities and places. Do not ask about revenue, profit or other financial results, and "
               "not about reference numbers, file names, page numbers or addresses.",
    "financial": "Write 3 questions about financial figures in the document, such as revenue, profit or loss before tax, "
                 "profit for the period, earnings per share, dividends or net assets per share. Say which period each "
                 "figure is for (current quarter, year to date or financial year).",
    "tricky": "Write 3 hard questions about the figures in the document that need more than reading one line: at least one "
              "of each kind.\n"
              "- calculation: the reader must work out a change, difference, total or percentage change from figures in the "
              "document. Put the figures used in \"inputs\", copied exactly (for a change or difference: the newer or first "
              "figure, then the older or second figure), set \"operation\" to \"difference\", \"sum\" or \"percent_change\", "
              "and write the result in the answer; the result is the only key. A percentage change has 1 decimal place.\n"
              "- comparison: the reader must compare two figures and say which period or item is higher or lower. The answer "
              "names it and gives its figure, and that figure is the key. Leave \"inputs\" empty and set \"operation\" to \"none\".",
}
RULES = """Rules:
- Each question must make sense to someone who has not seen the document: name the company and the date or financial period it is about. Never write "this announcement", "this document", "this report" or "the above".
- Ask about one fact or one result per question, and do not ask the same thing twice.
- "answer": one short sentence that answers the question from the document.
- "keys": 1 to 3 facts that every correct reply must contain. Each key is one figure, date or short name of at most 6 words, copied exactly as it is written in the document.
  "type" is "amount" for money, "number" for other numbers (shares, percentages, sen, units), "date" for a date, and "name" for anything else.
  "multiplier" is "1000" when the figure sits in a table shown in thousands (RM'000), "1000000" when the table is shown in millions, otherwise "1".
- "quote": the line of the document that holds the main fact, copied exactly."""


def why_failed(e):
    if isinstance(e, requests.HTTPError):
        return f"it answered with error {e.response.status_code}"
    if isinstance(e, requests.Timeout):
        return "it took too long to answer"
    return "nothing answered at that address"


def chat(settings, messages, out_schema=None, max_tokens=1500):
    body = {"model": settings["model"], "temperature": 0.2 if out_schema else 0, "max_tokens": max_tokens, "messages": messages}
    if out_schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": out_schema}}
    try:
        r = requests.post(settings["url"].rstrip("/") + "/chat/completions", json=body, timeout=300)
        r.raise_for_status()
    except requests.RequestException as e:
        raise RuntimeError(f"The question model at {settings['url']} did not answer: {why_failed(e)}.") from e
    content = r.json()["choices"][0]["message"]["content"]
    return json.loads(content) if out_schema else content


def models(settings):
    try:
        r = requests.get(settings["url"].rstrip("/") + "/models", timeout=15)
        r.raise_for_status()
    except requests.RequestException as e:
        raise RuntimeError(f"Could not reach the model at {settings['url']}: {why_failed(e)}.") from e
    return [m["id"] for m in r.json().get("data", [])]


def document_prompt(doc, task):
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"DOCUMENT from {doc['company']} ({doc['doctype']}):\n{doc['text']}\n\n---\n{task}"}]


def words(text):
    return " ".join(re.findall(r"[a-z0-9&]+", text.lower()))


def company_core(company):
    return " ".join(SUFFIX.sub(" ", words(re.sub(r"\(.*?\)", " ", company))).split()[:2])


def parse_date(value):
    s = " ".join(re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", value).replace("Sept ", "Sep ").split())
    m = DATE.search(s)
    s = m.group().rstrip(".") if m else s
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def value_of(text):
    m = NUM.search(text)
    v = number(m.group()) if m else None
    if v is None:
        return None
    scale = SCALE_WORD.search(text[m.end():])
    return v * SCALE[scale.group(1).lower()] if scale else v


def rounded(x, places):
    return str(x.quantize(Decimal(10) ** -places, rounding=ROUND_HALF_UP))


def amount_forms(a, thousands, money):
    forms = {plain(a)}
    if thousands and a >= 1000 and a % 1000 == 0:
        forms.add(plain(a / 1000))
    for div, word in ((10 ** 6, "million"), (10 ** 9, "billion")):
        if a >= div:
            forms |= {f"{rounded(a / div, places)} {word}" for places in (1, 2, 3)}
    if money and a < 10:
        forms.add(f"{plain(a * 100)} sen")
    return forms


def key_forms(key):
    value = " ".join(key["value"].split()).strip(" .\"'")
    time = TIME.fullmatch(value)
    if time:
        return [f"{time.group(1)}.{time.group(2)}", f"{time.group(1)}:{time.group(2)}"], False
    if key["type"] == "date":
        d = parse_date(value)
        return (date_forms(d.strftime("%d %b %Y")) if d else [value]), False
    if key["type"] in ("amount", "number") or NUMERIC.fullmatch(value):
        v = value_of(value)
        if not v:
            return [], False
        written = NUM.search(value).group().strip("()-").replace(",", "")
        if len(re.sub(r"\D", "", plain(abs(v)))) < 2 or len(written.partition(".")[2]) > 4:
            return [], False
        mult = 1 if SCALE_WORD.search(value) else int(key["multiplier"])
        forms = amount_forms(abs(v) * mult, mult == 1000, key["type"] == "amount") | set(decimal_forms(written))
        return sorted(forms), v < 0
    name = COMPANY_END.sub("", TITLES.sub("", TITLES.sub("", value)))
    return ([name] if len(name) >= 3 and name != name.lower() else []), False


def loss_group(forms):
    return LOSS + [f"-{f}" for f in forms] + [f"({f})" for f in forms]


def calculated(draft, text):
    raw = [NUM.search(x) for x in draft.get("inputs") or []]
    vals = [number(m.group()) if m else None for m in raw]
    if len(vals) < 2 or None in vals or not all(v and hit(text, plain(abs(v))) for v in vals):
        return None
    a, b, op = vals[0], vals[1], draft.get("operation")
    if op == "difference" and len(vals) == 2:
        r = a - b
    elif op == "sum":
        r = sum(vals)
    elif op == "percent_change" and len(vals) == 2 and b:
        r = (a - b) / abs(b) * 100
    else:
        return None
    if not r:
        return None
    if op == "percent_change":
        return sorted({rounded(abs(r), places) for places in (0, 1, 2)})
    key = (draft.get("keys") or [{}])[0]
    mult = int(key.get("multiplier", "1"))
    return sorted(amount_forms(abs(r) * mult, mult == 1000, key.get("type") == "amount"))


def find_quote(text, quote, forms):
    if quote.strip() and norm(quote.strip()) in norm(text):
        return " ".join(quote.split())[:300]
    for line in text.split("\n"):
        if any(hit(line, f) for f in forms):
            return " ".join(line.split())[:300]
    return ""


def check(draft, doc, t, seen):
    q = " ".join(draft["question"].split())
    keys = draft["keys"]
    kind = draft.get("kind", "fact") if t == "tricky" else "fact"
    if not 1 <= len(keys) <= 3 or any(not k["value"].strip() or len(k["value"]) > 80 for k in keys):
        return None, "bad keys"
    if VAGUE.search(q):
        return None, "does not stand alone"
    other = re.search(r"([a-z0-9&]+ [a-z0-9&]+) (berhad|bhd|limited|ltd)\b", words(q))
    if company_core(doc["company"]) not in words(q) and not (other and other.group(1) in words(doc["text"])):
        return None, "company not named"
    if not any(y in doc["text"] for y in re.findall(r"\b(?:19|20)\d\d\b", q)):
        return None, "no date or period"
    if kind == "calculation":
        forms = calculated(draft, doc["text"])
        if not forms:
            return None, "calculation does not add up"
        must = [forms]
    else:
        must = []
        for key in keys:
            if t == "financial" and key["type"] not in ("amount", "number"):
                continue
            forms, negative = key_forms(key)
            if forms and not any(hit(doc["text"], f) for f in forms):
                return None, "key not in the document"
            if forms and not any(hit(q, f) for f in forms):
                must.append(forms)
                if negative:
                    must.append(loss_group(forms))
        if not must:
            return None, "no usable key"
    if not score(draft["answer"], must):
        return None, "answer misses a key"
    if words(q) in seen:
        return None, "duplicate"
    return {"type": t, "category": TYPES[t], "kind": kind, "company": doc["company"], "question": q,
            "answer": " ".join(draft["answer"].split()), "must": must,
            "source": f"{doc['doctype']} document_id {doc['id']} ({doc['file']})", "document_id": doc["id"],
            "quote": find_quote(doc["text"], draft.get("quote", ""), must[0])}, None


def documents(con, t, seed, n):
    lists = []
    for doctype, financial in SOURCES[t]:
        cond = "" if financial is None else f"AND position(:form in ch.text) {'>' if financial else '='} 0"
        lists.append(con.run(f"""SELECT d.document_id, d.company, d.document_type, d.file_name FROM divfex.documents d
            JOIN divfex.chunks ch ON ch.document_id = d.document_id AND ch.chunk_index = 0
            WHERE d.belongs_to IN ('other_company', 'divfex') AND d.document_type = :doctype AND d.company IS NOT NULL
              AND d.chunk_count BETWEEN 1 AND 6 AND NOT coalesce(d.is_duplicate_copy, false) AND d.company <> ALL(:bad) {cond}
            ORDER BY md5(d.document_id::text || :seed) LIMIT :n""", doctype=doctype, seed=f"{seed}{t}", n=n * 4 + 20,
                             bad=NOT_THE_COMPANY, **({} if financial is None else {"form": FORM})))
    for doc_id, company, doctype, file in (r for group in zip_longest(*lists) for r in group if r):
        text = con.run("SELECT string_agg(text, E'\\n' ORDER BY chunk_index) FROM divfex.chunks WHERE document_id = :d", d=doc_id)[0][0]
        core = company_core(company)
        if text and core and core in words(text):
            yield {"id": doc_id, "company": company, "doctype": doctype, "file": file, "text": text[:MAX_CHARS]}


def rule_tricky(con, n, seed):
    if not n:
        return []
    hand = [it | {"kind": "hand_checked", "company": "DIVFEX Berhad", "document_id": None, "quote": ""}
            for it in make_qa.hand_checked() if it["category"] != "lookup"]
    random.Random(seed).shuffle(hand)
    rows = con.run("""SELECT d.document_id, ch.text FROM divfex.documents d
        JOIN divfex.chunks ch ON ch.document_id = d.document_id AND ch.chunk_index = 0
        WHERE d.belongs_to = 'other_company' AND d.document_type = 'bursa_announcement' AND position(:form in ch.text) > 0
        ORDER BY md5(d.document_id::text || :seed) LIMIT :n""", form=FORM, seed=str(seed), n=n * 5 + 20)
    pools = {kind: [] for kind in RULE_KINDS}
    for doc_id, text in rows:
        company = field(text, "Company Name")
        for it in make_qa_other.financial_items(doc_id, company, field(text, "Reference Number"), text) if company else []:
            if it["category"] in pools:
                pools[it["category"]].append(it | {"kind": it["category"], "quote": ""})
    out, companies = [], set()
    for it in (it for group in zip_longest(*pools.values(), hand) for it in group if it):
        if len(out) < n and (it["kind"] == "hand_checked" or it["company"] not in companies):
            companies.add(it["company"])
            out.append(it | {"type": "tricky", "category": TYPES["tricky"]})
    return out


def model_items(con, settings, t, n, seed, seen, used, thrown, progress, should_stop):
    got = []
    for doc in documents(con, t, seed, n):
        if len(got) >= n or should_stop():
            break
        core = company_core(doc["company"])
        if used[core] >= PER_COMPANY:
            continue
        try:
            drafts = chat(settings, document_prompt(doc, f"{TASK[t]}\n\n{RULES}"), schema(t))["items"]
        except (ValueError, KeyError, TypeError):
            thrown["bad model output"] += 1
            continue
        taken = 0
        for draft in drafts:
            if taken >= PER_DOC or len(got) >= n or used[core] >= PER_COMPANY:
                break
            try:
                item, why = check(draft, doc, t, seen)
            except (KeyError, TypeError, AttributeError, ValueError):
                item, why = None, "bad model output"
            if item:
                reply = chat(settings, document_prompt(doc, "Answer this question using only the document, in one or two "
                                                            "sentences. Give the exact figures, dates and names."
                                                            f"\nQUESTION: {item['question']}"), max_tokens=400)
                why = None if score(reply, item["must"]) else "the model could not answer it again"
            if why:
                thrown[why] += 1
                continue
            seen.add(words(item["question"]))
            used[core] += 1
            taken += 1
            got.append(item)
            progress(len(got), sum(thrown.values()))
    return got


def make(counts, settings, seed, progress=lambda made, thrown: None, should_stop=lambda: False):
    rng = random.Random(seed)
    items, seen, used, thrown = [], set(), Counter(), Counter()
    con = db.connect()
    try:
        for t, n in counts.items():
            if not n or should_stop():
                continue
            group = rule_tricky(con, 2 * n // 5, seed) if t == "tricky" else []
            done = len(items)
            made = model_items(con, settings, t, n - len(group), seed, seen, used, thrown,
                               lambda k, x: progress(done + len(group) + k, x), should_stop)
            if len(made) < n - len(group) and not should_stop():
                raise ValueError(f"Only {len(made)} of the {n - len(group)} {TYPES[t]} questions passed the checks. Ask for fewer.")
            group += made
            rng.shuffle(group)
            items += group
            progress(len(items), sum(thrown.values()))
    finally:
        con.close()
    return items, thrown


JUDGE = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["correct", "wrong"]}, "reason": {"type": "string"}},
         "required": ["verdict", "reason"]}


def second_opinion(settings, question, expected, reply):
    prompt = f"""You check a chatbot's reply against the right answer.

QUESTION: {question}
RIGHT ANSWER: {expected}
CHATBOT REPLY: {reply[:6000]}

Say "correct" if the reply gives the same key facts as the right answer: the same figures, dates and names. Different wording, figures written another way (RM1.07 million or RM1,066 thousand) and normal rounding are fine, and extra detail is fine if it does not contradict the right answer.
Say "wrong" if a key fact is missing, different or contradicted, or if the reply goes along with a false assumption in the question.
"reason" is one short sentence."""
    return chat(settings, [{"role": "user", "content": prompt}], JUDGE, max_tokens=300)
