import contextlib
import csv
import importlib
import io
import json
import os
import queue
import re
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import db
import run_test
import tool_report

APP_DIR = Path(__file__).resolve().parent
HEADINGS = {"expected": "Right answer", "reply": "Chatbot reply"}
SETTINGS = run_test.CONFIG_DIR / "qa_tool_settings.json"
SETS = {"DIVFEX questions (300)": ("make_qa", "qa_all.json"),
        "Non-DIVFEX questions (300)": ("make_qa_other", "qa_other.json")}
NEEDED = {"id", "category", "question", "answer", "must"}


def load_settings():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def parse_ids(text):
    ids = set()
    for part in re.split(r"[,\s]+", text.strip()):
        if part:
            a, _, b = part.partition("-")
            ids.update(range(int(a), int(b or a) + 1))
    return ids


def review_path(results):
    return Path(f"{results}.review.json")


def load_review(results):
    path = review_path(results)
    return {int(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()} if path.exists() else {}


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


def results_name(set_path, host, port):
    return APP_DIR / "results" / f"{Path(set_path).stem}_{host}_{port}_{time.strftime('%Y%m%d-%H%M%S')}.csv"


class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.settings = load_settings()
        self.items, self.by_id, self.shown = [], {}, []
        self.results = None
        self.rows, self.review, self.compare_path = [], {}, None
        self.stop = threading.Event()
        self.busy = False
        root.title("Chatbot QA Tool")
        root.geometry("1180x780")
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        self.build_db_tab()
        self.build_ask_tab()
        self.build_compare_tab()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.pump)
        self.show_saved_key()
        if Path(self.set_path.get()).exists():
            self.load_set(self.set_path.get(), quiet=True)

    def pump(self):
        while True:
            try:
                fn = self.q.get_nowait()
            except queue.Empty:
                break
            fn()
        self.root.after(100, self.pump)

    def background(self, work, done=None):
        if self.busy:
            messagebox.showinfo("Busy", "Please wait for the current task to finish.")
            return
        self.busy = True

        def target():
            try:
                result = work()
                if done:
                    self.q.put(lambda: done(result))
            except BaseException as e:
                msg = str(e) or type(e).__name__
                self.q.put(lambda: messagebox.showerror("Problem", msg))
            finally:
                self.q.put(lambda: setattr(self, "busy", False))

        threading.Thread(target=target, daemon=True).start()

    def write(self, widget, text, replace=False):
        widget.configure(state="normal")
        if replace:
            widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.see("end")
        widget.configure(state="disabled")

    def make_tree(self, parent, cols, height=12):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c for c, _ in cols], show="headings", height=height, selectmode="extended")
        for c, w in cols:
            tree.heading(c, text=HEADINGS.get(c, c.capitalize()))
            tree.column(c, width=w, stretch=c in ("question", "expected", "reply"))
        bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        tree.tag_configure("bad", foreground="#b3261e")
        tree.tag_configure("ok", foreground="#1f7a4d")
        return tree

    def build_db_tab(self):
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="1. Questions from database")
        last = (db.pgpass_entries() or [["192.168.100.130", "5434", "xuan_db_repository_db", "divfex_admin", ""]])[-1]
        self.db_vars = [tk.StringVar(value=v) for v in last[:4]]
        self.db_pw = tk.StringVar()
        box = ttk.LabelFrame(tab, text="Database login - saved on this PC, so the password is typed only once", padding=8)
        box.pack(fill="x")
        for col, (label, var) in enumerate(zip(("Host", "Port", "Database", "User"), self.db_vars)):
            ttk.Label(box, text=label).grid(row=0, column=col * 2, sticky="w", padx=(0, 4))
            ttk.Entry(box, textvariable=var, width=7 if label == "Port" else 24).grid(row=0, column=col * 2 + 1, padx=(0, 12))
        ttk.Label(box, text="Password").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(box, textvariable=self.db_pw, show="•", width=24).grid(row=1, column=1, pady=(8, 0))
        ttk.Label(box, text="only when it is new or changed").grid(row=1, column=2, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Button(box, text="Save login", command=self.save_db_login).grid(row=1, column=5, pady=(8, 0))
        ttk.Button(box, text="Test connection", command=self.test_db).grid(row=1, column=6, padx=6, pady=(8, 0))
        gen = ttk.LabelFrame(tab, text="Make a question set from the database", padding=8)
        gen.pack(fill="x", pady=10)
        self.set_kind = tk.StringVar(value=list(SETS)[1])
        for i, name in enumerate(SETS):
            ttk.Radiobutton(gen, text=name, value=name, variable=self.set_kind).grid(row=0, column=i, padx=(0, 16), sticky="w")
        ttk.Button(gen, text="Make questions", command=self.make_questions).grid(row=0, column=2, padx=8)
        ttk.Button(gen, text="Open folder", command=lambda: os.startfile(APP_DIR)).grid(row=0, column=3)
        self.db_log = tk.Text(tab, height=20, wrap="word", state="disabled")
        self.db_log.pack(fill="both", expand=True)

    def use_db_fields(self):
        for name, var in zip(("PGHOST", "PGPORT", "PGDATABASE", "PGUSER"), self.db_vars):
            os.environ[name] = var.get().strip()

    def save_db_login(self):
        host, port, database, user = (v.get().strip() for v in self.db_vars)
        if not (host and port and database and user and self.db_pw.get()):
            messagebox.showwarning("Missing", "Fill in host, port, database, user and password.")
            return
        path = db.save_login(host, port, database, user, self.db_pw.get())
        self.db_pw.set("")
        self.write(self.db_log, f"Login saved in {path}\n")
        self.test_db()

    def test_db(self):
        def work():
            con = db.connect()
            try:
                return con.run("SELECT version()")[0][0]
            finally:
                con.close()

        self.use_db_fields()
        self.write(self.db_log, "Connecting...\n")
        self.background(work, lambda v: self.write(self.db_log, f"Connected OK: {v}\n"))

    def make_questions(self):
        module, out = SETS[self.set_kind.get()]
        self.use_db_fields()

        def work():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                importlib.import_module(module).main()
            return buf.getvalue()

        def done(log):
            self.write(self.db_log, log + f"Saved {out} (used by tab 2) and its questions_/answers_ CSV files in {APP_DIR}\n")
            self.set_path.set(str(APP_DIR / out))
            self.load_set(self.set_path.get(), quiet=True)

        self.write(self.db_log, f"Making {self.set_kind.get()} - this takes about a minute...\n")
        self.background(work, done)

    def build_ask_tab(self):
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="2. Ask the chatbot")
        s = self.settings
        self.host = tk.StringVar(value=s.get("host", "192.168.100.130"))
        self.port = tk.StringVar(value=s.get("port", "9853"))
        self.key, self.agent, self.key_status = tk.StringVar(), tk.StringVar(), tk.StringVar()
        bot = ttk.LabelFrame(tab, text="Chatbot - the API key is saved per port, so it is pasted only once", padding=8)
        bot.pack(fill="x")
        ttk.Label(bot, text="Host").grid(row=0, column=0, sticky="w")
        ttk.Entry(bot, textvariable=self.host, width=18).grid(row=0, column=1, padx=(4, 12))
        ttk.Label(bot, text="Port").grid(row=0, column=2, sticky="w")
        port_entry = ttk.Entry(bot, textvariable=self.port, width=7)
        port_entry.grid(row=0, column=3, padx=(4, 12))
        port_entry.bind("<FocusOut>", lambda e: self.show_saved_key())
        ttk.Label(bot, textvariable=self.key_status, foreground="#12355b").grid(row=0, column=4, columnspan=4, sticky="w")
        ttk.Label(bot, text="API key").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(bot, textvariable=self.key, show="•", width=34).grid(row=1, column=1, columnspan=3, sticky="we", padx=(4, 12), pady=(8, 0))
        ttk.Button(bot, text="Check key / load agents", command=self.load_agents).grid(row=1, column=4, pady=(8, 0))
        ttk.Label(bot, text="Agent").grid(row=1, column=5, padx=(12, 4), pady=(8, 0))
        self.agent_box = ttk.Combobox(bot, textvariable=self.agent, width=30, state="readonly")
        self.agent_box.grid(row=1, column=6, pady=(8, 0))
        ttk.Button(bot, text="Save key + agent", command=self.save_key).grid(row=1, column=7, padx=6, pady=(8, 0))

        qs = ttk.LabelFrame(tab, text="Questions to ask", padding=8)
        qs.pack(fill="both", expand=True, pady=8)
        self.set_path = tk.StringVar(value=s.get("set_path", str(APP_DIR / "qa_other.json")))
        top = ttk.Frame(qs)
        top.pack(fill="x")
        ttk.Label(top, text="Question file").pack(side="left")
        ttk.Entry(top, textvariable=self.set_path, width=80).pack(side="left", padx=4)
        ttk.Button(top, text="Browse...", command=self.browse_set).pack(side="left")
        flt = ttk.Frame(qs)
        flt.pack(fill="x", pady=6)
        self.cat, self.search, self.ids, self.count = tk.StringVar(value="All"), tk.StringVar(), tk.StringVar(), tk.StringVar()
        ttk.Label(flt, text="Category").pack(side="left")
        self.cat_box = ttk.Combobox(flt, textvariable=self.cat, width=22, state="readonly")
        self.cat_box.pack(side="left", padx=(4, 12))
        ttk.Label(flt, text="Search").pack(side="left")
        ttk.Entry(flt, textvariable=self.search, width=28).pack(side="left", padx=(4, 12))
        ttk.Label(flt, text="Numbers (e.g. 1-20, 45)").pack(side="left")
        ttk.Entry(flt, textvariable=self.ids, width=16).pack(side="left", padx=4)
        ttk.Label(flt, textvariable=self.count).pack(side="right")
        for v in (self.cat, self.search, self.ids):
            v.trace_add("write", lambda *a: self.filter_questions())
        self.qtree = self.make_tree(qs, (("id", 50), ("category", 150), ("question", 900)))

        run = ttk.Frame(tab)
        run.pack(fill="x")
        ttk.Button(run, text="Ask shown questions (or only the selected rows)", command=lambda: self.start_run(False)).pack(side="left")
        ttk.Button(run, text="Continue last run", command=lambda: self.start_run(True)).pack(side="left", padx=6)
        ttk.Button(run, text="Stop", command=self.stop.set).pack(side="left")
        self.progress = ttk.Progressbar(run, length=220)
        self.progress.pack(side="left", padx=10)
        self.run_status = tk.StringVar()
        ttk.Label(run, textvariable=self.run_status).pack(side="left")

    def port_value(self):
        return self.port.get().strip()

    def show_saved_key(self):
        cfg = run_test.load_config(self.port_value())
        if cfg:
            self.agent.set(cfg["model"])
            self.agent_box.configure(values=[cfg["model"]])
            self.key_status.set(f"Saved key for port {self.port_value()} - agent {cfg['model']}")
        else:
            self.key_status.set(f"No saved key for port {self.port_value()} yet: paste it, load agents, save")

    def current_key(self):
        cfg = run_test.load_config(self.port_value())
        return self.key.get().strip() or (cfg or {}).get("api_key", "")

    def load_agents(self):
        key = self.current_key()
        if not key:
            messagebox.showwarning("No key", "Paste the API key for this port first.")
            return
        base = run_test.base_url(self.host.get().strip(), self.port_value())

        def done(agents):
            if not agents:
                messagebox.showwarning("No agents", "This key can see no agents.")
                return
            self.agent_box.configure(values=agents)
            if self.agent.get() not in agents:
                self.agent.set(agents[0])
            self.key_status.set(f"Key works - {len(agents)} agent(s). Pick one and press Save.")

        self.background(lambda: run_test.list_agents(base, key), done)

    def save_key(self):
        key = self.current_key()
        if not (key and self.agent.get()):
            messagebox.showwarning("Missing", "Paste the key, press 'Check key / load agents' and pick an agent.")
            return
        run_test.save_config(self.port_value(), key, self.agent.get())
        self.key.set("")
        self.show_saved_key()
        self.save_settings()

    def browse_set(self):
        path = filedialog.askopenfilename(initialdir=APP_DIR, filetypes=[("Question sets", "*.json")])
        if path:
            self.load_set(path)

    def load_set(self, path, quiet=False):
        try:
            items = json.load(open(path, encoding="utf-8"))
            if not isinstance(items, list) or not items or any(not NEEDED <= set(it) for it in items):
                raise ValueError("needs id, category, question, answer and must for every question")
        except (OSError, ValueError) as e:
            if not quiet:
                messagebox.showerror("Not a question set", f"{Path(path).name}: {e}.\nUse a qa_*.json file made in tab 1.")
            return
        self.set_path.set(str(path))
        self.items, self.by_id = items, {it["id"]: it for it in items}
        self.cat_box.configure(values=["All"] + sorted({it["category"] for it in items}))
        self.cat.set("All")
        self.filter_questions()

    def filter_questions(self):
        try:
            ids = parse_ids(self.ids.get())
        except ValueError:
            self.count.set("Numbers: write them like 1-20, 45")
            return
        text = self.search.get().strip().lower()
        self.shown = [it for it in self.items if self.cat.get() in ("All", it["category"]) and (not ids or it["id"] in ids)
                      and (text in it["question"].lower() or text in it["answer"].lower())]
        self.qtree.delete(*self.qtree.get_children())
        for it in self.shown:
            self.qtree.insert("", "end", iid=str(it["id"]), values=(it["id"], it["category"], it["question"]))
        self.count.set(f"{len(self.shown)} of {len(self.items)} shown")

    def start_run(self, continue_last):
        host, port = self.host.get().strip(), self.port_value()
        cfg = run_test.load_config(port)
        if not cfg:
            messagebox.showwarning("No key", "Save an API key and agent for this port first.")
            return
        chosen = [self.by_id[int(i)] for i in self.qtree.selection()] or self.shown
        if continue_last:
            if not self.results or not Path(self.results).exists():
                messagebox.showinfo("Nothing to continue", "Run some questions first, or open a results file in tab 3.")
                return
            done = run_test.answered(self.results)
            chosen = [it for it in chosen if it["id"] not in done]
            path = Path(self.results)
        else:
            path = results_name(self.set_path.get(), host, port)
        if not chosen:
            messagebox.showinfo("Nothing to ask", "No questions left to ask with these filters.")
            return
        if not messagebox.askyesno("Ask the chatbot", f"Ask {len(chosen)} question(s) to {host}:{port}\n"
                                   f"agent {cfg['model']}?\n\nAnswers are saved in results\\{path.name}"):
            return
        self.results = path
        self.stop.clear()
        self.progress.configure(maximum=len(chosen), value=0)
        self.save_settings()
        base = run_test.base_url(host, port)
        passed = [0]

        def on_result(n, total, row):
            passed[0] += bool(row["auto_pass"])
            msg = f"{n}/{total} asked, {passed[0]} passed - last #{row['id']} {'PASS' if row['auto_pass'] else 'FAIL'}"
            self.q.put(lambda: (self.progress.configure(value=n), self.run_status.set(msg)))

        def done(_):
            self.run_status.set(self.run_status.get() + (" - stopped" if self.stop.is_set() else " - finished"))
            self.open_results(path)
            self.nb.select(2)

        self.run_status.set("Asking...")
        self.background(lambda: run_test.run(base, cfg, chosen, path, on_result, self.stop.is_set), done)

    def build_compare_tab(self):
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="3. Compare answers")
        top = ttk.Frame(tab)
        top.pack(fill="x")
        ttk.Button(top, text="Open results file...", command=self.browse_results).pack(side="left")
        self.cmp_file = tk.StringVar(value="No results file open")
        ttk.Label(top, textvariable=self.cmp_file).pack(side="left", padx=8)
        ttk.Button(top, text="Print report (PDF)", command=self.print_report).pack(side="right")
        ttk.Button(top, text="Open in Excel", command=self.open_excel).pack(side="right", padx=6)
        ttk.Button(top, text="Export shown rows...", command=self.export_rows).pack(side="right")
        self.cmp_summary, self.cmp_cats = tk.StringVar(), tk.StringVar()
        ttk.Label(tab, textvariable=self.cmp_summary, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(8, 0))
        ttk.Label(tab, textvariable=self.cmp_cats, wraplength=1120).pack(anchor="w")
        flt = ttk.Frame(tab)
        flt.pack(fill="x", pady=6)
        self.show, self.cmp_search = tk.StringVar(value="All"), tk.StringVar()
        ttk.Label(flt, text="Show").pack(side="left")
        ttk.Combobox(flt, textvariable=self.show, values=["All", "Failed", "Passed", "Errors", "Marked by me"],
                     state="readonly", width=14).pack(side="left", padx=(4, 12))
        ttk.Label(flt, text="Search").pack(side="left")
        ttk.Entry(flt, textvariable=self.cmp_search, width=30).pack(side="left", padx=4)
        ttk.Button(flt, text="Clear mark", command=lambda: self.mark(None)).pack(side="right")
        ttk.Button(flt, text="Mark wrong", command=lambda: self.mark("wrong")).pack(side="right", padx=4)
        ttk.Button(flt, text="Mark correct", command=lambda: self.mark("correct")).pack(side="right")
        for v in (self.show, self.cmp_search):
            v.trace_add("write", lambda *a: self.fill_compare())
        pane = ttk.PanedWindow(tab, orient="vertical")
        pane.pack(fill="both", expand=True)
        upper, lower = ttk.Frame(pane), ttk.Frame(pane)
        pane.add(upper, weight=3)
        pane.add(lower, weight=2)
        self.ctree = self.make_tree(upper, (("id", 45), ("result", 60), ("category", 120), ("question", 380),
                                            ("expected", 280), ("reply", 380), ("seconds", 60)))
        self.ctree.bind("<<TreeviewSelect>>", lambda e: self.show_detail())
        self.detail = tk.Text(lower, wrap="word", height=10, state="disabled")
        self.detail.pack(fill="both", expand=True)
        ttk.Label(tab, text="PASS* = checker said wrong, you marked it correct.   FAIL* = checker said right, you marked it wrong.").pack(anchor="w")

    def browse_results(self):
        path = filedialog.askopenfilename(initialdir=APP_DIR / "results" if (APP_DIR / "results").exists() else APP_DIR,
                                          filetypes=[("Results", "*.csv")])
        if path:
            self.open_results(path)

    def open_results(self, path):
        rows = run_test.latest_rows(path)
        if rows and not set(run_test.FIELDS) <= set(rows[0]):
            messagebox.showerror("Not a results file", "Pick a results CSV written by this tool.")
            return
        self.compare_path, self.results = Path(path), Path(path)
        self.rows, self.review = sorted(rows, key=lambda r: int(r["id"])), load_review(path)
        self.cmp_file.set(str(path))
        self.fill_compare()

    def fill_compare(self):
        verdicts = {r["id"]: verdict(r, self.review) for r in self.rows}
        n = len(self.rows)
        auto = sum(r["auto_pass"] == "True" for r in self.rows)
        final = sum(v.startswith("PASS") for v in verdicts.values())
        errors = sum(v == "ERROR" for v in verdicts.values())
        self.cmp_summary.set(f"Checker: {auto}/{n} passed ({100 * auto / max(n, 1):.1f}%)    After your marks: "
                             f"{final}/{n} ({100 * final / max(n, 1):.1f}%)    Errors: {errors}" if n else "")
        cats = {}
        for r in self.rows:
            c = cats.setdefault(r["category"], [0, 0])
            c[0] += verdicts[r["id"]].startswith("PASS")
            c[1] += 1
        self.cmp_cats.set("    ".join(f"{k}: {p}/{t}" for k, (p, t) in sorted(cats.items())))
        show, text = self.show.get(), self.cmp_search.get().strip().lower()
        keep = {"All": lambda v, r: True, "Failed": lambda v, r: not v.startswith("PASS"), "Passed": lambda v, r: v.startswith("PASS"),
                "Errors": lambda v, r: v == "ERROR", "Marked by me": lambda v, r: int(r["id"]) in self.review}[show]
        self.ctree.delete(*self.ctree.get_children())
        for r in self.rows:
            v = verdicts[r["id"]]
            if keep(v, r) and (not text or text in (r["question"] + r["expected"] + r["reply"]).lower()):
                self.ctree.insert("", "end", iid=r["id"], tags=("ok" if v.startswith("PASS") else "bad",),
                                  values=(r["id"], v, r["category"], r["question"], r["expected"],
                                          " ".join(r["reply"].replace("*", "").split()), r["seconds"]))

    def show_detail(self):
        sel = self.ctree.selection()
        if not sel:
            return
        r = next(r for r in self.rows if r["id"] == sel[0])
        self.write(self.detail, f"#{r['id']}   {verdict(r, self.review)}   ({r['category']}, {r['seconds']} s)\n\n"
                                f"QUESTION\n{r['question']}\n\nRIGHT ANSWER\n{r['expected']}\n\nCHATBOT REPLY\n{r['reply']}\n", replace=True)

    def mark(self, value):
        sel = self.ctree.selection()
        if not self.compare_path or not sel:
            messagebox.showinfo("Select rows", "Select one or more answers first.")
            return
        for i in sel:
            if value:
                self.review[int(i)] = value
            else:
                self.review.pop(int(i), None)
        review_path(self.compare_path).write_text(json.dumps(self.review, indent=1), encoding="utf-8")
        self.fill_compare()
        for i in sel:
            if self.ctree.exists(i):
                self.ctree.selection_add(i)

    def export_rows(self):
        if not self.rows:
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialdir=APP_DIR, filetypes=[("CSV", "*.csv")])
        if not path:
            return
        by_id = {r["id"]: r for r in self.rows}
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["id", "result", "category", "question", "expected", "reply", "seconds"])
            for i in self.ctree.get_children():
                r = by_id[i]
                w.writerow([r["id"], verdict(r, self.review), r["category"], r["question"], r["expected"], r["reply"], r["seconds"]])

    def print_report(self):
        if not self.rows:
            messagebox.showinfo("No results", "Open a results file first.")
            return
        rows, path = list(self.rows), self.compare_path
        verdicts = {r["id"]: verdict(r, self.review) for r in rows}

        def done(out):
            self.cmp_file.set(f"{path}    report: {out.name}")
            os.startfile(out)

        self.cmp_file.set(f"{path}    making the report...")
        self.background(lambda: tool_report.write_report(rows, verdicts, path), done)

    def open_excel(self):
        if self.compare_path and self.compare_path.exists():
            os.startfile(self.compare_path)

    def save_settings(self):
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps({"host": self.host.get().strip(), "port": self.port_value(),
                                        "set_path": self.set_path.get()}), encoding="utf-8")

    def close(self):
        self.stop.set()
        self.save_settings()
        self.root.destroy()


def main():
    os.chdir(APP_DIR)
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
