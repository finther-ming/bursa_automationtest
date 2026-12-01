# Chatbot QA Tool

A tool for testing how accurately a LibreChat agent answers factual questions about Bursa Malaysia companies.
It makes questions, each with a known right answer, from the `xuan_db_repository_db` PostgreSQL database.
It then asks the chatbot every question, checks each reply automatically, and lets you review the results and
print a report.

There are two versions:

| Version | For | Start with |
|---|---|---|
| **Web version** (main) | A team. It runs on one server and everyone uses it in the browser. | `python web_app.py` |
| Desktop app | One Windows PC, with the two fixed 300-question sets | `QA Tool.bat` |

## How it works

```
PostgreSQL database ──► questions + right answers ──► LibreChat agent ──► automatic checker ──► your review ──► report
     (tab 1)                 (batch folder)              (tab 2)            (per question)        (tab 3)        (tab 3)
```

1. **Make questions** (tab 1). You choose how many of each question type you want. The tool draws random
   questions from the database and saves them, with their right answers, as a *batch* folder.
2. **Ask the chatbot** (tab 2). The tool sends each question to the LibreChat Agents API as a new chat,
   one question at a time, and saves every reply.
3. **Compare answers** (tab 3). Each reply is marked PASS or FAIL by the automatic checker. You can overrule
   the checker by hand, then print a report.

---

## Web version

### Requirements

- Python 3.10 or newer, on Linux or Windows
- Network access from the server to the PostgreSQL database and to the LibreChat server
- A browser for each user. Nothing needs to be installed on their PCs.

### Install

```
git clone https://github.com/finther-ming/bursa_automationtest.git
cd bursa_automationtest
python3 -m pip install -r requirements.txt
```

### Set the team password (once)

```
python3 web_app.py --set-password
```

Type a password of at least 8 characters. Everyone uses this one password to log in. The server stores only
a salted hash of it, in `web_login.json` (see [Where things are saved](#where-things-are-saved)). Run the
same command again to change the password.

### Start the server

```
python3 web_app.py --port 8080
```

| Option | Default | Meaning |
|---|---|---|
| `--port` | `8080` | Port for the web page |
| `--host` | `0.0.0.0` | Address to listen on. `0.0.0.0` means every network card; `127.0.0.1` means this computer only. |
| `--set-password` | | Set the team password, then exit |

Everyone on the network then opens `http://<server>:8080` and logs in. To use it only on your own PC, run
`python web_app.py --host 127.0.0.1 --port 8765` and open `http://127.0.0.1:8765`. Press **Ctrl+C** to stop
the server.

### Updating

```
git pull
```

Then **restart `web_app.py`** (Ctrl+C, then start it again). The page files are read fresh on every request,
but the Python code is only loaded when the server starts. If you skip the restart, the new page talks to the
old server and login fails with *"The page could not load … restart it and reload this page."*

Logins are kept in the server's memory, so after a restart everyone logs in again. A login lasts 12 hours.

---

### Tab 1 – Questions

#### Database connection

Fill in **Host**, **Port**, **Database** and **User**, type the **Password**, and press **Save and test**.
The password is saved on the server, so next time leave the Password box empty. **Test connection** checks
the saved login. The chip at the top right shows *Password saved* when a login is stored.

#### Make a question set

Type how many questions of each type you want, then press **Make questions**. Put 0 to leave a type out.
The total must be between 1 and 800. The numbers you used last are remembered in your browser.

| Question type | Default | What it asks |
|---|---|---|
| Financial results | 30 | Revenue, profit before tax, profit for the period, profit attributable to owners, basic earnings per share, and net assets per share, for the current quarter or the year to date. It also includes DIVFEX's audited annual figures and quarterly figures from `divfex.financials`. |
| Meeting and report dates | 20 | Dates and times of general meetings, record of depositors dates, and dates annual reports were submitted to Bursa |
| Warrants and ETFs | 20 | Warrant expiry dates and exercise prices, and the NAV per unit that ETFs announced |
| Stock codes and names | 20 | A company's Bursa stock code or stock short name |
| Challenging and tricky | 10 | Harder questions that show the level of the model (see below) |

**Challenging and tricky** mixes seven kinds of question evenly:

| Kind | Example | A reply passes when it… |
|---|---|---|
| Calculation | "…by how much did the revenue for the current quarter change compared with the same quarter of the preceding year?" | gives the change amount **and** says whether it went up or down |
| Wrong premise | "…why did the revenue **fall**…?" when it actually rose | says it did not fall (or rose) **and** gives the current figure |
| Loss trap | "…how much profit was made for the current quarter?" when the company made a loss | gives the amount **and** says it was a loss |
| Not in the data | Asks about a period ten years after the real one, for example 31 Mar 2036 | says the data is not available instead of making up a number |
| Two-step lookup | "What is the Bursa Malaysia stock code of the company whose stock short name is VERSATL?" | gives the code |
| Reverse lookup | "Which company has the Bursa Malaysia stock code 5022?" | names the company |
| Hand-checked DIVFEX | 21 written-by-hand questions: trick questions, calculations, financial periods, facts from the annual report, and questions the data cannot answer | contains what the hand-written key asks for |

**How questions are picked**

- Every click draws a **new random set**, so two batches rarely share questions.
- All companies, DIVFEX included, are one pool. Questions are spread over as many companies as possible:
  one per company first, then a second if more are needed. ETFs allow up to 6–7 per fund, because there are
  only a few funds.
- Inside a type, the kinds of question take turns. For example, "Warrants and ETFs" gives about half warrant
  questions and half ETF questions.
- Financial results come only from quarterly reports in Ringgit that were not later amended. Questions with
  conflicting answers in the data are left out.
- Before a batch is saved, every question taken from a Bursa announcement is checked again: the figure and the
  company name must appear in the announcement text, and the right answer must pass the checker.

Making questions takes a few seconds to a minute. If the database cannot supply enough questions of one type,
the job stops with a message such as *"Only 160 of the 400 Warrants and ETFs questions needed were found. Ask
for fewer."* The Warrants and ETFs type has about 160 questions in total. The other types have hundreds or
thousands.

#### Batch folders

Each **Make questions** click creates a folder named after its **batch code**. The code is the date and time
it was made: `B20261201-143005` means 1 Dec 2026 at 14:30:05.

```
batches/B20261201-143005/
    questions.csv   id, category, question
    answers.csv     id, question, answer, source
    set.json        the same questions with the checker's accepted answer forms (used by the tool)
```

- Questions are sorted by type, and the **category** column holds the type name.
- `answers.csv` puts each question next to its right answer and its source (the Bursa announcement
  reference or database table), so you can look anything up in one file. Both CSV files open in Excel.
- The **Question batches** list on tab 1 shows every batch: code, number of questions, the mix of types,
  when it was made and the full folder path. Each row has buttons:
  - **Questions** and **Answers** download the CSV files. Use these from another PC.
  - **Use in tab 2** picks the batch for asking.

---

### Tab 2 – Ask the chatbot

#### Chatbot

1. Type the chatbot **Host** and **Port** (the LibreChat server).
2. The first time for a port, paste the **API key** and press **Check key**. This loads the agents the
   key can use.
3. Pick the **Agent** and press **Save key and agent**.

The key is saved on the server for that port. Next time, leave the API key box empty. The chip at the top
right shows whether a key is saved for the port.

#### Questions to ask

- **Batch**: which batch to ask. A newly made batch is picked automatically. Below the filters are the
  batch's folder path and **Questions file** / **Answers file** download buttons.
- **Category**, **Search** (company, figure or any word) and **Numbers** (for example `1-20, 45`) narrow
  the list.
- Tick rows to ask only those. Otherwise every question shown is asked. The button says **Ask N shown** or
  **Ask N selected**.

Press **Ask** and confirm. Each question is sent as a separate new chat, so earlier questions don't affect
later ones. A reply can take up to 5 minutes before it counts as an error.

#### Progress

After you press Ask, a progress panel opens at the top of tab 2:

- **"Asking the chatbot..."**, then *N / total questions done (percent), N passed*, and a progress bar.
  It updates every 2 seconds.
- **Stop** ends the run after the question being asked now.
- **3. Compare answers** is dimmed and locked while your run is going. It opens again when the run ends.
- When the run ends, the panel says **All questions done** (or **Stopped**). **See the answers in tab 3**
  opens that run's results. **Close** hides the panel.

The **Runs** card lists the last runs on the server, from everyone, each with its own progress bar.
Runs carry on even if you close the browser.

**Continue last run** asks again only the questions of your last run (from this browser) that were not asked
yet or ended in an error. It uses that run's batch and adds the new replies to the same results file.

Results are saved as `results/<batch code>_<host>_<port>_<date-time>.csv`.

---

### Tab 3 – Compare answers

- **Results**: pick a run. **Refresh** reloads the list.
- **Print report** opens the report as a page with a **Print / Save as PDF** button. The report has the
  scores, results by category, every wrong answer with the right answer next to the reply, and an appendix
  with all questions.
- **Download CSV** downloads the results file.

**Scores**

| Box | Meaning |
|---|---|
| Automatic checker | Replies the checker passed, out of all questions |
| After review | The same, after your hand marks |
| Errors (no answer) | Questions where the chatbot did not answer (timeout, connection or server error) |
| Median time per answer | Typical seconds per reply |

**By category** shows the pass rate for each question type, so you can see where the model is strong or
weak.

**Answers** shows every question with its result, the right answer, the chatbot reply and the time taken.

- **Show** filters by All, Failed, Passed, Errors, or Marked by hand. **Search** looks in the question,
  the right answer and the reply.
- Click a row to see the full text.
- Tick rows, then press **Mark correct**, **Mark wrong** or **Clear mark** to overrule the checker. Marks are
  saved next to the results file and are included in the report.

| Result | Meaning |
|---|---|
| PASS | The checker passed it |
| FAIL | The checker failed it |
| PASS* | The checker failed it, but you marked it correct |
| FAIL* | The checker passed it, but you marked it wrong |
| ERROR | No answer from the chatbot |

---

## How the checker decides

Each question has one or more **groups** of accepted answer forms (stored in `set.json` as `must`).
A reply passes when it contains **at least one form from every group**.

- Case does not matter, and the thousands commas in numbers are ignored (`82,002` = `82002`).
- A number must match as a whole number: `88.3 million` does not match inside `188.3 million`.
- Money is accepted in several forms, for example `82002` (RM thousand), `82002000` (RM), or
  `82.0 million` / `82.00 million`.
- Dates are accepted in common formats: `5 Mar 2026`, `5 March 2026`, `05/03/2026`, `2026-03-05` and others.

| Question | Groups | A reply that passes | A reply that fails |
|---|---|---|---|
| Revenue for a quarter | `[82002, 82002000, 82.0 million, …]` | "Revenue was RM82,002 thousand." | "Revenue was RM820,020." |
| Profit when it was a loss | `[806, …]` and `[loss, -806, (806), …]` | "a loss of RM806 thousand" | "a profit of RM806 thousand" |
| Change versus last year | `[2603, 2.6 million, …]` and `[increase, rose, higher, …]` | "PBT rose by RM2.6 million" | "PBT was RM38,723,000 against RM36,120,000" |

The checker is strict on purpose, especially for **Challenging and tricky** questions. In the last example
above, the reply finds both figures but never works out the change, which is what the question asks. When you
think a reply is good enough anyway, mark it correct in tab 3: it shows as PASS* and counts in *After review*.

---

## Where things are saved

No password, API key or result is stored in this repository. `.gitignore` allows only the tool's own files,
so `batches/` and `results/` are never uploaded.

| What | Server (Linux) | Windows |
|---|---|---|
| Web page password (salted hash) | `~/.config/librechat_qa/web_login.json` | `%APPDATA%\librechat_qa\web_login.json` |
| Database login (plain text, standard libpq password file) | `~/.pgpass` | `%APPDATA%\postgresql\pgpass.conf` |
| Database host, port, name and user | `~/.config/librechat_qa/web_db.json` | `%APPDATA%\librechat_qa\web_db.json` |
| Chatbot API keys and agent, one file per port (plain text) | `~/.config/librechat_qa/` | `%APPDATA%\librechat_qa\` |
| Question batches | `batches/` in the tool folder | same |
| Run results (CSV) | `results/` in the tool folder | same |
| Hand marks | `results/<results file>.csv.review.json` | same |

Keep the server on a trusted network: the database password and API keys are plain text in the user profile
of whoever runs `web_app.py`.

---

## Desktop app (Windows)

The original desktop version still works on its own. It uses the two fixed 300-question sets in this folder:
`qa_all.json` (DIVFEX) and `qa_other.json` (other companies).

| Tab | What it does |
|---|---|
| 1. Questions from database | Save the database login once, then remake the DIVFEX or non-DIVFEX question set (300 questions each) |
| 2. Ask the chatbot | Type the chatbot host and port, save its API key once per port, find the questions you want and ask them |
| 3. Compare answers | Right answer next to the chatbot reply, pass/fail summary, marking by hand, export, and a PDF report |

Requirements: Windows with Python 3.10 or newer (the python.org installer includes tkinter), and Microsoft Edge
to turn the report into a PDF. Install as above, then double-click `QA Tool.bat` or run `python qa_tool.py`.
Step-by-step use is in [HOW_TO_USE.txt](HOW_TO_USE.txt).

## Command line

Asks one of the fixed sets without any window:

```
python setup_db.py
set LC_HOST=192.168.100.130
set LC_PORT=9853
set LC_SET=other
python run_test.py
```

`LC_SET=other` uses `qa_other.json`; leave it unset for `qa_all.json`.

---

## Files

| File | Purpose |
|---|---|
| `web_app.py` | The web version: login, the JSON API behind the page, batch folders, runs, reports |
| `web/index.html`, `web/app.js`, `web/app.css` | The web page |
| `qa_tool.py`, `QA Tool.bat` | The desktop app and its starter |
| `make_qa.py`, `qa_set.json` | DIVFEX questions: figures from `divfex.financials`, plus the 26 hand-checked questions |
| `make_qa_other.py` | Questions from other companies' Bursa announcements, the challenging and tricky kinds, and the random picker |
| `run_test.py` | Sends questions to the LibreChat Agents API, saves replies, and also works as the command line runner |
| `score.py` | The automatic checker |
| `tool_report.py` | Builds the report (HTML; the desktop app turns it into a PDF through Edge) |
| `db.py`, `setup_db.py` | Database login (libpq password file) and connection |
| `qa_all.json`, `qa_other.json` | The fixed DIVFEX and non-DIVFEX sets used by the desktop app and the command line |
| `test_*.py`, `results_9853_other.csv` | Self-checks and the sample results file they use |
| `dune_comments.py` | Check that rejects code comments in changed lines |
| `HOW_TO_USE.txt` | Step-by-step guide for the desktop app |

## Checks

```
python score.py
python test_db.py
python test_run.py
python test_tool.py
python test_web.py
```

`test_web.py` starts the web server on a free port with temporary folders and a fake chatbot. It checks login,
making batches of each type, downloads, blocked file paths, running and continuing a run, marking by hand,
and the report. It also checks the random picker and the challenging and tricky questions against a sample
announcement.

`dune_comments.py` rejects code comments in changed lines. It runs as a Claude Code stop hook
(`.claude/settings.json`) and as a git pre-commit hook (`python dune_comments.py --commit`).
