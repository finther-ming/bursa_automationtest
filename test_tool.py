import csv
import shutil
import tempfile
import tkinter as tk
from pathlib import Path

import qa_tool
import run_test
import tool_report

assert qa_tool.parse_ids("1-3, 7 9") == {1, 2, 3, 7, 9}
assert qa_tool.parse_ids("") == set()

tmp = Path(tempfile.mkdtemp())
run_test.CONFIG_DIR = tmp
qa_tool.SETTINGS = tmp / "settings.json"
results = tmp / "results.csv"
shutil.copy(qa_tool.APP_DIR / "results_9853_other.csv", results)

root = tk.Tk()
root.withdraw()
app = qa_tool.App(root)
app.load_set(qa_tool.APP_DIR / "qa_other.json")
assert len(app.items) == 300 and len(app.shown) == 300
app.ids.set("1-5, 200")
assert [it["id"] for it in app.shown] == [1, 2, 3, 4, 5, 200], [it["id"] for it in app.shown]
app.ids.set("")
app.cat.set("stock_code")
assert len(app.shown) == 20
app.cat.set("All")
app.search.set("airasia")
assert len(app.shown) >= 1 and all("airasia" in (it["question"] + it["answer"]).lower() for it in app.shown)
app.search.set("")

app.open_results(results)
assert app.cmp_summary.get().startswith("Checker: 237/300"), app.cmp_summary.get()
app.show.set("Failed")
assert len(app.ctree.get_children()) == 63
assert "reply" in app.ctree["columns"] and app.ctree.heading("expected")["text"] == "Right answer"
assert app.ctree.item("57")["values"][5].startswith("The ABF Malaysia Bond Index Fund")
app.ctree.selection_set("57")
app.show_detail()
assert "RIGHT ANSWER" in app.detail.get("1.0", "end") and "CHATBOT REPLY" in app.detail.get("1.0", "end")
app.mark("correct")
assert "After your marks: 238/300" in app.cmp_summary.get(), app.cmp_summary.get()
assert qa_tool.review_path(results).exists() and qa_tool.load_review(results) == {57: "correct"}
app.show.set("Marked by me")
assert app.ctree.get_children() == ("57",)
assert app.ctree.item("57")["values"][1] == "PASS*"
verdicts = {r["id"]: qa_tool.verdict(r, app.review) for r in app.rows}
html = tool_report.build_html(app.rows, verdicts, results)
assert "238/300" in html and "Wrong answers (62)" in html and "Chatbot reply" in html and html.count("PASS*") >= 2
assert "http://192.168.100.130:9853" in tool_report.run_info("results/qa_all_192.168.100.130_9853_20261201-103327.csv")
out = tool_report.write_report(app.rows, verdicts, results)
assert out.suffix == ".pdf" and out.stat().st_size > 50000, out
app.ctree.selection_set("57")
app.mark(None)
assert qa_tool.load_review(results) == {}

run_test.save_config("9853", "secret", "agent_x")
app.port.set("9853")
app.show_saved_key()
assert "agent_x" in app.key_status.get() and "secret" not in app.key_status.get()
name = qa_tool.results_name(app.set_path.get(), "192.168.100.130", "9853")
assert name.parent.name == "results" and name.name.startswith("qa_other_192.168.100.130_9853_")
app.close()

rows = list(csv.DictReader(open(results, encoding="utf-8-sig")))
assert len({r["id"] for r in rows}) == 300
print("qa_tool self-check ok")
