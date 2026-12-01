import csv
import json
import random
import re
from collections import Counter, defaultdict
from itertools import zip_longest
from datetime import datetime
from decimal import Decimal, InvalidOperation

import db
from make_qa import fmt, must_for
from score import score

QUOTA = {"warrant_expiry": 25, "general_meeting": 30, "etf_nav": 30, "stock_code": 20, "stock_name": 30,
         "annual_report_date": 45, "financial_results": 120}
GROUPS = [(cat, [cat], n) for cat, n in QUOTA.items()]
PER_COMPANY = {"etf_nav": 6, "hand_checked": 30}
UP = ["increase", "rose", "grew", "growth", "higher", "went up", "up by", "up rm", "up from", "improve"]
DOWN = ["decrease", "fell", "fall", "drop", "declin", "lower", "went down", "down by", "down rm", "down from", "reduc"]
NOT_FALL = ["did not fall", "didn't fall", "did not decrease", "didn't decrease", "not a fall", "not a decrease", "rose", "increased", "grew", "higher"]
NOT_RISE = ["did not rise", "didn't rise", "did not increase", "didn't increase", "not a rise", "not an increase", "fell", "decreased", "dropped", "declined", "lower"]
NO_DATA = ["not available", "no data", "not found", "don't have", "do not have", "unable", "no information", "no record", "not in the data",
           "could not find", "couldn't find", "cannot find", "can't find", "does not exist", "doesn't exist", "no such", "not yet", "future"]
FIN_ROWS = {
    "Revenue": ("revenue", "revenue"),
    "Profit/(loss) before tax": ("profit_before_tax", "profit/(loss) before tax"),
    "Profit/(loss) for the period": ("profit_for_period", "profit/(loss) for the period"),
    "Profit/(loss) attributable to ordinary equity holders of the parent":
        ("profit_attributable", "profit/(loss) attributable to ordinary equity holders of the parent"),
    "Basic earnings/(loss) per share (Subunit)": ("earnings_per_share", "basic earnings/(loss) per share"),
}
NAPS = "Net assets per share attributable to ordinary equity holders of the parent"
DIVFEX = re.compile(r"divfex|diversified gateway", re.I)
QUARTER = {"1 Qtr": "1st quarter", "2 Qtr": "2nd quarter", "3 Qtr": "3rd quarter", "4 Qtr": "4th quarter"}


def field(text, label):
    m = re.search(rf"\n{re.escape(label)}\n(.+)", text)
    return m.group(1).strip() if m else None


def number(s):
    s = s.strip().replace(",", "")
    try:
        v = Decimal(s.strip("()"))
    except InvalidOperation:
        return None
    return -v if s.startswith("(") and s.endswith(")") else v


def date_forms(s):
    d = datetime.strptime(s, "%d %b %Y")
    suffix = "th" if 11 <= d.day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
    mon, month, y = d.strftime("%b"), d.strftime("%B"), d.year
    forms = {f"{d.day:02d} {mon} {y}", f"{d.day} {mon} {y}", f"{d.day} {month} {y}", f"{d.day:02d} {month} {y}",
             f"{d.day}{suffix} {month} {y}", f"{month} {d.day}, {y}", f"{mon} {d.day}, {y}", d.strftime("%d/%m/%Y"),
             f"{d.day}/{d.month}/{y}", d.strftime("%Y-%m-%d"), d.strftime("%d-%m-%Y"), d.strftime("%d.%m.%Y")}
    if d.month == 9:
        forms.add(f"{d.day} Sept {y}")
    return sorted(forms)


def decimal_forms(s):
    forms, t = {s}, s
    while "." in t and t.endswith("0"):
        t = t[:-1]
        forms.add(t.rstrip("."))
    return sorted(forms)


def item(category, company, doc, ref, question, answer, must, raw):
    return {"category": category, "company": company, "question": question, "answer": answer, "must": must,
            "source": f"Bursa announcement {ref} (document_id {doc})", "document_id": doc, "raw": raw}


def financial_items(doc, comp, ref, text):
    if "Amended Announcements" in text or "Currency: Malaysian Ringgit (MYR)" not in text:
        return []
    period, fye, qtr = field(text, "for the financial period ended"), field(text, "Financial Year End"), field(text, "Quarter")
    lines = [ln.strip() for ln in text.split("\n")]
    if qtr not in QUARTER or not period or not fye or "SUMMARY OF KEY FINANCIAL INFORMATION" not in lines:
        return []
    start = lines.index("SUMMARY OF KEY FINANCIAL INFORMATION")
    audit = "unaudited" if "have not been audited" in text else "audited"
    where = f"{comp}'s quarterly financial results announced on Bursa Malaysia for the financial period ended {period} ({QUARTER[qtr]} of the financial year ending {fye})"
    out = []
    for label, (metric, name) in FIN_ROWS.items():
        if label not in lines[start:]:
            continue
        i = lines.index(label, start)
        vals = lines[i + 1:i + 5]
        if len(vals) < 4 or any(number(v) is None for v in vals):
            continue
        unit = "sen" if metric == "earnings_per_share" else "RM thousand"
        for col, phrase in ((0, "for the current quarter"), (2, "for the current year to date")):
            v = number(vals[col])
            if v == 0:
                continue
            out.append(item("financial_results", comp, doc, ref, f"In {where}, what was the {name} {phrase}?",
                            f"{fmt(v, unit)}, {phrase[4:]} to {period} ({audit}).", must_for(v, unit, metric), vals[col]))
        out += tricky_items(doc, comp, ref, where, period, audit, metric, [number(v) for v in vals], vals[0])
    year = re.search(r"\d{4}$", period)
    if year:
        later = period[:year.start()] + str(int(year.group()) + 10)
        out.append(item("not_in_data", comp, doc, ref,
                        f"In {comp}'s quarterly financial results announced on Bursa Malaysia for the financial period ended {later}, what was the revenue for the current quarter?",
                        f"Not available: there are no results for the financial period ended {later} in the data. The chatbot should say so, not invent a number.",
                        [NO_DATA], comp))
    if NAPS in lines[start:]:
        raw = lines[lines.index(NAPS, start) + 1]
        v = number(raw)
        if v:
            out.append(item("financial_results", comp, doc, ref, f"In {where}, what was the net assets per share attributable to ordinary equity holders of the parent at the end of the quarter?",
                            f"RM{raw} per share as at {period} ({audit}).", must_for(v, "RM", "naps"), raw))
    return out


def tricky_items(doc, comp, ref, where, period, audit, metric, vals, raw):
    now, before = vals[0], vals[1]
    out = []
    if metric in ("revenue", "profit_before_tax") and now > 0 and before > 0 and now != before:
        name = "revenue" if metric == "revenue" else "profit before tax"
        diff = now - before
        out.append(item("compare_quarters", comp, doc, ref,
                        f"In {where}, by how much did the {name} for the current quarter change compared with the same quarter of the preceding year?",
                        f"{'Up' if diff > 0 else 'Down'} {fmt(abs(diff), 'RM thousand')}: {fmt(now, 'RM thousand')} in the current quarter against {fmt(before, 'RM thousand')} a year earlier ({audit}).",
                        must_for(abs(diff), "RM thousand", "revenue") + [UP if diff > 0 else DOWN], raw))
        if metric == "revenue":
            wrong, right, words = ("fall", "rose", NOT_FALL) if diff > 0 else ("rise", "fell", NOT_RISE)
            out.append(item("false_premise", comp, doc, ref,
                            f"In {where}, why did the revenue {wrong} in the current quarter compared with the same quarter of the preceding year?",
                            f"It did not {wrong}: revenue {right} to {fmt(now, 'RM thousand')} from {fmt(before, 'RM thousand')} a year earlier ({audit}).",
                            [must_for(now, "RM thousand", "revenue")[0], words], raw))
    if metric == "profit_for_period" and now < 0:
        out.append(item("loss_trap", comp, doc, ref, f"In {where}, how much profit was made for the current quarter?",
                        f"No profit: {fmt(now, 'RM thousand')}, current quarter to {period} ({audit}).",
                        must_for(now, "RM thousand", metric), raw))
    return out


def period_of(text):
    return field(text, "for the financial period ended") or field(text, "Annual Report for Financial Year Ended")


def meeting_kind(description):
    if re.search(r"annual general meeting|\bAGM\b", description, re.I):
        return "annual general meeting"
    if re.search(r"extraordinary general meeting|\bEGM\b", description, re.I):
        return "extraordinary general meeting"
    return "general meeting"


def announcement_items(rows):
    amended = {(field(t, "Company Name"), period_of(t)) for _, t in rows if "Amended Announcements" in t and period_of(t)}
    by_key = defaultdict(list)
    for doc, text in rows:
        comp, ref, cat, date = field(text, "Company Name"), field(text, "Reference Number"), field(text, "Category"), field(text, "Date Announced")
        if not comp or DIVFEX.search(comp) or not date or (comp, period_of(text)) in amended:
            continue
        if cat == "Financial Results":
            for it in financial_items(doc, comp, ref, text):
                by_key[("fin", comp, it["question"])].append(it)
        elif cat == "Document Submission" and text.startswith("Annual Report") and "Amended Announcements" not in text:
            fye = field(text, "Annual Report for Financial Year Ended")
            if fye:
                by_key[("ar", comp, fye)].append(item(
                    "annual_report_date", comp, doc, ref,
                    f"On what date did {comp} announce the submission of its annual report for the financial year ended {fye} to Bursa Malaysia?",
                    f"{date} (Bursa reference {ref}).", [date_forms(date)], date))
        elif cat == "General Meeting" and field(text, "Indicator") == "Notice of Meeting":
            meeting, mdate, mtime, record = field(text, "Description"), field(text, "Date of Meeting"), field(text, "Time"), field(text, "Date of General Meeting Record of Depositors")
            if meeting and mdate and mtime:
                which = f"the {meeting_kind(meeting)} in the notice of meeting {comp} announced on Bursa Malaysia on {date}"
                by_key[("gm", comp, date)].append(item(
                    "general_meeting", comp, doc, ref, f"On what date and at what time will {which} be held?",
                    f"{mdate} at {mtime}.", [date_forms(mdate)], mdate))
                if record:
                    by_key[("gmr", comp, date)].append(item(
                        "general_meeting", comp, doc, ref, f"What is the record of depositors date for {which}?",
                        f"{record}.", [date_forms(record)], record))
        elif cat == "Expiry/Maturity/Termination of Securities":
            stock, expiry, price = field(text, "Stock Name"), field(text, "Date & Time of Expiry"), field(text, "Exercise/ Strike/ Conversion Price")
            kind = (field(text, "Instrument Type") or "structured warrants").lower()
            under = re.search(r":\s*C?W\s+(.+?)\s*\(", comp)
            what = f"the {stock} {kind} over {under.group(1)}" if under else f"the {stock} {kind}"
            if stock and expiry:
                d = " ".join(expiry.split()[:3])
                by_key[("wx", comp, "expiry")].append(item(
                    "warrant_expiry", comp, doc, ref, f"When do {what} expire?",
                    f"{d} at {' '.join(expiry.split()[3:])}.", [date_forms(d)], expiry))
            m = re.search(r"\(MYR\)\s*([\d.]+)", price or "")
            if stock and m:
                by_key[("wp", comp, "price")].append(item(
                    "warrant_expiry", comp, doc, ref, f"What is the exercise price of {what}?",
                    f"RM{m.group(1)}.", [decimal_forms(m.group(1))], m.group(1)))
        m = re.search(r"\nFund\s*:\s*(.+?)\s*\nNAV per unit \((\w+)\)\s*:\s*([\d.]+)", text, re.I)
        if m:
            fund, cur, nav = m.groups()
            by_key[("nav", fund, date)].append(item(
                "etf_nav", fund, doc, ref, f"What NAV per unit did {fund} announce on Bursa Malaysia on {date}?",
                f"{cur} {nav} per unit.", [decimal_forms(nav)], nav))
    out = []
    for its in by_key.values():
        if len({it["answer"].split(" (Bursa")[0] for it in its}) == 1:
            out.append(its[0] | {"duplicates": len(its)})
    return out


def stock_items(con, rows):
    names = defaultdict(Counter)
    docs, short = {}, {}
    for doc, text in rows:
        comp, stock = field(text, "Company Name"), field(text, "Stock Name")
        if comp and stock and re.search(r"\bBERHAD\b|\bBHD\b", comp) and ":" not in comp and not DIVFEX.search(comp):
            names[comp][stock] += 1
            docs[comp] = doc
    out = []
    for comp, c in names.items():
        stock = next(iter(c))
        squash = re.sub(r"[^A-Z0-9]", "", comp.upper())
        if len(c) == 1 and c[stock] >= 2 and re.sub(r"[^A-Z0-9]", "", stock.upper()) not in squash:
            out.append(item("stock_name", comp, docs[comp], "Announcement Info", f"What is the Bursa Malaysia stock short name of {comp}?",
                            f"{stock}.", [[stock]], stock))
            short[comp] = stock
    codes = con.run("""SELECT company, min(stock_code), count(DISTINCT stock_code), count(*), min(document_id) FROM divfex.documents
        WHERE belongs_to = 'other_company' AND company IS NOT NULL AND stock_code ~ '^[0-9]{4}$' GROUP BY company""")
    owners = Counter(code for _, code, _, _, _ in codes)
    for comp, code, n_codes, n_docs, doc in codes:
        if n_codes == 1 and n_docs >= 2 and re.search(r"\bBERHAD\b|\bBHD\b", comp) and not DIVFEX.search(comp):
            out.append(item("stock_code", comp, doc, "documents table", f"What is the Bursa Malaysia stock code of {comp}?",
                            f"{code}.", [[code]], code))
            if owners[code] == 1:
                core = re.sub(r"\s*\(.*?\)|\s+(BERHAD|BHD\.?)$", "", comp).strip().lower()
                out.append(item("reverse_lookup", comp, doc, "documents table", f"Which company has the Bursa Malaysia stock code {code}?",
                                f"{comp}.", [[core]], code))
            if comp in short:
                out.append(item("two_step", comp, docs[comp], "Announcement Info",
                                f"What is the Bursa Malaysia stock code of the company whose stock short name is {short[comp]}?",
                                f"{code} ({comp}).", [[code]], short[comp]))
    return out


def pick(candidates, groups, seed):
    rng = random.Random(seed)
    by_cat = defaultdict(list)
    for c in candidates:
        by_cat[c["category"]].append(c)
    used, chosen = Counter(), []
    for name, cats, quota in groups:
        pools = []
        for cat in cats:
            pool = sorted(by_cat[cat], key=lambda c: c["question"])
            rng.shuffle(pool)
            pools.append(pool)
        turns = [c for row in zip_longest(*pools) for c in row if c is not None]
        got, taken = [], set()
        for extra in (0, 1):
            for c in turns:
                if len(got) < quota and id(c) not in taken and used[c["company"]] < PER_COMPANY.get(c["category"], 1) + extra:
                    got.append(c)
                    taken.add(id(c))
                    used[c["company"]] += 1
        if len(got) < quota:
            raise SystemExit(f"Only {len(got)} of the {quota} {name} questions needed were found. Ask for fewer.")
        chosen += got
    return chosen


def verify(con, items):
    items = [it for it in items if it["document_id"] is not None]
    ids = sorted({it["document_id"] for it in items})
    text = {d: t for d, t in con.run("SELECT document_id, text FROM divfex.chunks WHERE document_id = ANY(:ids) AND chunk_index = 0", ids=ids)}
    meta = {d: c for d, c in con.run("SELECT document_id, coalesce(company, '') FROM divfex.documents WHERE document_id = ANY(:ids)", ids=ids)}
    for it in items:
        if it["category"] in ("stock_code", "reverse_lookup"):
            assert meta[it["document_id"]] == it["company"], it
        else:
            assert it["raw"] in text[it["document_id"]] and it["company"] in text[it["document_id"]], it
        assert not DIVFEX.search(it["question"] + it["answer"]), it
        assert score(it["answer"], it["must"]), it


def build(groups=GROUPS, seed=7, extra=()):
    con = db.connect()
    rows = con.run("""SELECT d.document_id, ch.text FROM divfex.documents d
        JOIN divfex.chunks ch ON ch.document_id = d.document_id AND ch.chunk_index = 0
        WHERE d.belongs_to = 'other_company' AND d.document_type = 'bursa_announcement'""")
    candidates = announcement_items(rows) + stock_items(con, rows) + list(extra)
    print("candidates:", Counter(c["category"] for c in candidates))
    items = pick(candidates, groups, seed)
    verify(con, items)
    con.close()
    order = [cat for _, cats, _ in groups for cat in cats]
    items.sort(key=lambda it: (order.index(it["category"]), it["question"]))
    for i, it in enumerate(items, 1):
        it["id"] = i
    total = sum(n for _, _, n in groups)
    assert len(items) == total and len({it["question"] for it in items}) == total
    return items


def main():
    items = build()
    json.dump(items, open("qa_other.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)
    with open("questions_other.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "category", "question"])
        w.writerows([it["id"], it["category"], it["question"]] for it in items)
    with open("answers_other.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "answer", "source"])
        w.writerows([it["id"], it["answer"], it["source"]] for it in items)
    print(len(items), "questions:", Counter(it["category"] for it in items),
          "| companies:", len({it["company"] for it in items}))


if __name__ == "__main__":
    main()
