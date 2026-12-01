import csv
import json
import random

import db

TOTAL = 300

PHRASE = {
    "current_quarter": "for the quarter {label}",
    "same_quarter_last_year": "for the comparative quarter one year earlier ({label})",
    "year_to_date": "for the year-to-date period {label}",
    "last_year_to_date": "for the comparative year-to-date period one year earlier ({label})",
    "as_at_quarter_end": "{label}",
    "as_at_last_financial_year_end": "{label}",
}


def plain(d):
    return format(d.normalize(), "f")


def fmt(v, unit):
    if unit == "RM thousand":
        if v < 0:
            return f"-RM{-v:,.0f} thousand (a loss of RM{-v * 1000:,.0f})"
        return f"RM{v:,.0f} thousand (RM{v * 1000:,.0f})"
    if unit == "RM":
        return f"RM{v}"
    return f"{v} {unit}"


SIGNED = {"profit_before_tax", "profit_for_period", "profit_attributable", "earnings_per_share",
          "operating_profit", "gross_profit", "total_comprehensive_income"}


def must_for(v, unit, metric):
    if metric not in SIGNED:
        v = abs(v)
    a = abs(v)
    if a == 0:
        return [["0", "0.00", "nil", "zero", "no dividend", "none", "not declare", "did not declare"]]
    if unit == "RM thousand":
        alts = [plain(a), plain(a * 1000)]
        if a >= 1000:
            alts += [f"{a / 1000:.1f} million", f"{a / 1000:.2f} million"]
    elif unit == "RM":
        alts = [plain(a), str(a), f"{plain(a * 100)} sen"]
    else:
        alts = [plain(a), str(a)]
    groups = [sorted(set(alts))]
    if v < 0:
        groups.append(["loss", *(f"-{x}" for x in groups[0]), *(f"({x})" for x in groups[0]), "negative", "deficit", "-rm"])
    return groups


def lower_first(s):
    return s[0].lower() + s[1:]


def question(r):
    year, quarter, name, ptype, label, amended = r["financial_year"], r["quarter"], lower_first(r["metric_name"]), r["period_type"], r["period_label"], r["from_amended_report"]
    if quarter == "FY":
        if label.startswith("as at"):
            return f"According to DIVFEX Berhad's audited annual figures, what was its {name} {label}?"
        return f"According to DIVFEX Berhad's audited annual figures, what was its {name} for FY{year}, i.e. {label}?"
    src = f"{'amended ' if amended else ''}{quarter} FY{year} quarterly announcement (unaudited)"
    return f"In DIVFEX Berhad's {src}, what was the {name} {PHRASE[ptype].format(label=label)}?"


def generated():
    con = db.connect()
    cols = ["financial_year", "quarter", "metric", "metric_name", "period_type", "period_label", "value", "unit",
            "from_amended_report", "source"]
    rows = [dict(zip(cols, r)) for r in con.run(f"SELECT {', '.join(cols)} FROM divfex.financials ORDER BY id")]
    rows = [r for r in rows if r["value"] != 0 or r["metric"] == "dividend_per_share"]
    con.close()
    by_q = {}
    for r in rows:
        by_q.setdefault(question(r), []).append(r)
    out = []
    for q, rs in by_q.items():
        if len({(r["value"], r["unit"]) for r in rs}) > 1:
            continue
        r = rs[0]
        v = r["value"] if r["metric"] in SIGNED else abs(r["value"])
        out.append({
            "category": "financials_" + ("annual" if r["quarter"] == "FY" else "quarterly"),
            "question": q,
            "answer": f"{fmt(v, r['unit'])}, {r['period_label']}.",
            "must": must_for(r["value"], r["unit"], r["metric"]),
            "source": f"divfex.financials: {r['source']}",
        })
    return out


def hand_checked():
    return [{k: v for k, v in h.items() if k != "id"} for h in json.load(open("qa_set.json", encoding="utf-8"))]


def build(total=TOTAL, seed=42):
    hand = hand_checked()
    gen = generated()
    if total > len(hand) + len(gen):
        raise SystemExit(f"The database has {len(hand) + len(gen)} DIVFEX questions. Ask for that many or fewer.")
    keep = min(len(hand), round(len(hand) * total / TOTAL))
    hand = [hand[i] for i in sorted(random.Random(seed).sample(range(len(hand)), keep))]
    picked = random.Random(seed).sample(gen, total - len(hand))
    picked.sort(key=lambda x: x["question"])
    items = hand + picked
    for i, it in enumerate(items, 1):
        it["id"] = i

    from score import score
    bad = [it["id"] for it in items if not score(it["answer"], it["must"])]
    assert not bad, f"answers failing their own key: {bad}"
    return items


def main():
    items = build()
    json.dump(items, open("qa_all.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)
    with open("questions_divfex.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "category", "question"])
        w.writerows([it["id"], it["category"], it["question"]] for it in items)
    with open("answers_divfex.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "answer", "source"])
        w.writerows([it["id"], it["answer"], it["source"]] for it in items)
    cats = {}
    for it in items:
        cats[it["category"]] = cats.get(it["category"], 0) + 1
    print(f"{len(items)} questions saved as qa_all.json:", cats)


if __name__ == "__main__":
    main()
