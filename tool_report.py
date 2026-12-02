import csv
import io
import os
import re
import statistics
import subprocess
import tempfile
import time
from datetime import datetime
from html import escape as e
from pathlib import Path

CSS = """@page { size: A4; margin: 16mm 14mm; }
body { font-family: Calibri, Arial, sans-serif; font-size: 10.5pt; color: #1d1d1f; line-height: 1.4; }
h1 { font-size: 22pt; margin: 0 0 4px; color: #12355b; }
h2 { font-size: 14pt; color: #12355b; border-bottom: 2px solid #12355b; padding-bottom: 3px; margin-top: 22px; }
h3 { font-size: 11.5pt; margin: 14px 0 4px; }
.sub { color: #555; margin-bottom: 14px; }
.kpis { display: flex; gap: 10px; margin: 12px 0; }
.kpi { flex: 1; border: 1px solid #d0d7e2; border-radius: 6px; padding: 8px 10px; background: #f6f8fb; }
.kpi b { display: block; font-size: 18pt; color: #12355b; }
.kpi span { font-size: 9pt; color: #444; }
table { border-collapse: collapse; width: 100%; margin: 6px 0 10px; page-break-inside: auto; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #d0d7e2; padding: 4px 6px; vertical-align: top; text-align: left; }
th { background: #12355b; color: #fff; font-weight: 600; }
td.n { text-align: right; white-space: nowrap; }
.small { font-size: 8.5pt; color: #333; }
.bar { width: 120px; height: 9px; background: #e6e9ef; border-radius: 4px; overflow: hidden; }
.bar span { display: block; height: 100%; }
tr.bad td:nth-child(2) { color: #b3261e; font-weight: 700; }
tr.ok td:nth-child(2) { color: #1f7a4d; font-weight: 700; }
.appendix table { font-size: 8.5pt; }
.note { background: #fff8e5; border-left: 4px solid #c98a00; padding: 6px 10px; margin: 8px 0; }
.good { background: #eaf6ef; border-left: 4px solid #1f7a4d; padding: 6px 10px; margin: 8px 0; }
ul { margin: 4px 0 8px 18px; padding: 0; } li { margin: 2px 0; }
.pb { page-break-before: always; }"""
EDGE = [Path(os.environ.get(v, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")]
RUN_NAME = re.compile(r"(?P<set>.+)_(?P<host>[^_]+)_(?P<port>\d+)_(?P<stamp>\d{8}-\d{6})$")
WIDE = 'style="table-layout:fixed"'
FOLLOW_UPS = re.compile(r"\**[ \t]*You may also ask[ \t]*:?[ \t]*\**[ \t]*:?", re.I)
SOURCE = re.compile(r"(?m)^[ \t]*\**[ \t]*Sources?[ \t]*\**[ \t]*:\**[ \t]*")
EXTRAS_COLUMNS = ["id", "category", "question", "source", "follow_up_question"]


def pct(a, b):
    return 100 * a / b


def bar(p):
    colour = "#1f7a4d" if p >= 90 else "#c98a00" if p >= 70 else "#b3261e"
    return f'<div class="bar"><span style="width:{p:.0f}%;background:{colour}"></span></div>'


def plain_reply(text):
    return " ".join(text.replace("*", "").split())


def split_reply(text):
    body, *rest = FOLLOW_UPS.split(text, maxsplit=1)
    starts = list(SOURCE.finditer(body))
    source = plain_reply(body[starts[-1].end():]) if starts else ""
    body = body[:starts[-1].start()] if starts else body
    asks = [line.strip(" \t-*•") for line in (rest[0] if rest else "").splitlines()]
    return body.strip(), source, [a for a in asks if a]


def answer_only(text):
    return plain_reply(split_reply(text)[0])


def extras_csv(rows):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(EXTRAS_COLUMNS)
    for r in sorted(rows, key=lambda r: int(r["id"])):
        _, source, asks = split_reply(r["reply"])
        w.writerows([r["id"], r["category"], r["question"], source, ask] for ask in asks or ([""] if source else []))
    return "﻿" + out.getvalue()


def extras_name(results):
    return Path(results).stem + "_sources_and_follow_ups.csv"


def run_info(results):
    path = Path(results)
    m = RUN_NAME.match(path.stem)
    if m:
        when = datetime.strptime(m["stamp"], "%Y%m%d-%H%M%S").strftime("%d %B %Y, %H:%M")
        return f"Run on {when} against the chatbot at http://{m['host']}:{m['port']}, questions from {m['set']}.json."
    when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%d %B %Y, %H:%M")
    return f"Results file {path.name}, last changed {when}."


def build_html(rows, verdicts, results):
    rows = sorted(rows, key=lambda r: int(r["id"]))
    n = len(rows)
    auto = sum(r["auto_pass"] == "True" for r in rows)
    final = sum(verdicts[r["id"]].startswith("PASS") for r in rows)
    errors = sum(verdicts[r["id"]] == "ERROR" for r in rows)
    marked = sum(verdicts[r["id"]].endswith("*") for r in rows)
    secs = [float(r["seconds"]) for r in rows] or [0]
    h = [f"<!doctype html><html><head><meta charset=\"utf-8\"><title>Chatbot test report</title>\n<style>\n{CSS}\n"
         "td.reply { font-size: 8.5pt; }\n</style></head><body>"]
    h.append(f"<h1>Chatbot Accuracy Test - {n} questions</h1>")
    h.append(f'<div class="sub">{e(run_info(results))} Results file: <b>{e(Path(results).name)}</b>.</div>')
    h.append(f"""<div class="kpis">
<div class="kpi"><b>{auto}/{n} ({pct(auto, max(n, 1)):.1f}%)</b><span>marked correct by the automatic checker</span></div>
<div class="kpi"><b>{final}/{n} ({pct(final, max(n, 1)):.1f}%)</b><span>correct after review ({marked} answer(s) marked by hand)</span></div>
<div class="kpi"><b>{errors}</b><span>questions that ended in an error (no answer)</span></div>
<div class="kpi"><b>{statistics.median(secs):.1f} s</b><span>median time per answer</span></div>
</div>""")

    cats = {}
    for r in rows:
        c = cats.setdefault(r["category"], [0, 0, 0])
        c[0] += r["auto_pass"] == "True"
        c[1] += verdicts[r["id"]].startswith("PASS")
        c[2] += 1
    h.append("<h2>1. Results by category</h2>")
    h.append("<table><tr><th>Category</th><th>Correct</th><th>Checker</th><th>After review</th><th></th></tr>")
    for name, (a, f, t) in sorted(cats.items(), key=lambda kv: -kv[1][1] / kv[1][2]):
        h.append(f"<tr><td>{e(name)}</td><td class=n>{f}/{t}</td><td class=n>{pct(a, t):.0f}%</td>"
                 f"<td class=n>{pct(f, t):.0f}%</td><td>{bar(pct(f, t))}</td></tr>")
    h.append(f"<tr><td><b>All</b></td><td class=n><b>{final}/{n}</b></td><td class=n>{pct(auto, max(n, 1)):.0f}%</td>"
             f"<td class=n>{pct(final, max(n, 1)):.0f}%</td><td>{bar(pct(final, max(n, 1)))}</td></tr></table>")

    wrong = [r for r in rows if not verdicts[r["id"]].startswith("PASS")]
    h.append(f"<h2>2. Wrong answers ({len(wrong)})</h2>")
    if wrong:
        h.append(f"<table {WIDE}><tr><th style=\"width:5%\">#</th><th style=\"width:7%\">Result</th><th style=\"width:28%\">Question</th>"
                 "<th style=\"width:22%\">Right answer</th><th style=\"width:38%\">Chatbot reply</th></tr>")
        for r in wrong:
            h.append(f"<tr class=bad><td>{r['id']}</td><td>{verdicts[r['id']]}</td><td>{e(r['question'])}</td>"
                     f"<td>{e(r['expected'])}</td><td class=reply>{e(answer_only(r['reply']))}</td></tr>")
        h.append("</table>")
    else:
        h.append("<p>None - every answer is correct.</p>")

    h.append(f'<h2 class="pb">Appendix - all {n} questions</h2>')
    h.append(f"<table {WIDE}><tr><th style=\"width:4%\">#</th><th style=\"width:7%\">Result</th><th style=\"width:27%\">Question</th>"
             "<th style=\"width:20%\">Right answer</th><th style=\"width:36%\">Chatbot reply</th><th style=\"width:6%\">Time (s)</th></tr>")
    for r in rows:
        v = verdicts[r["id"]]
        h.append(f"<tr class={'ok' if v.startswith('PASS') else 'bad'}><td>{r['id']}</td><td>{v}</td><td>{e(r['question'])}</td>"
                 f"<td>{e(r['expected'])}</td><td class=reply>{e(answer_only(r['reply']))}</td><td class=n>{r['seconds']}</td></tr>")
    h.append("</table>")
    h.append('<p class="small">PASS* = the checker said wrong, marked correct by hand. FAIL* = the checker said right, '
             'marked wrong by hand. ERROR = no answer came back.</p></body></html>')
    return "\n".join(h)


def to_pdf(html):
    edge = next((p for p in EDGE if p.exists()), None)
    if not edge:
        return None
    html, pdf, start = Path(html).resolve(), Path(html).resolve().with_suffix(".pdf"), time.time()
    subprocess.run([str(edge), "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--user-data-dir={Path(tempfile.gettempdir()) / 'qa_tool_edge'}", f"--print-to-pdf={pdf}", html.as_uri()],
                   timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    written = lambda: pdf.exists() and pdf.stat().st_mtime >= start - 1
    deadline = time.time() + 30
    while not written() and time.time() < deadline:
        time.sleep(0.5)
    return pdf if written() else None


def write_report(rows, verdicts, results):
    html = Path(results).with_name(Path(results).stem + "_report.html")
    html.write_text(build_html(rows, verdicts, results), encoding="utf-8")
    html.with_name(extras_name(results)).write_text(extras_csv(rows), encoding="utf-8", newline="")
    return to_pdf(html) or html
