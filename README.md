# Chatbot QA Tool

A Windows desktop tool for testing a LibreChat agent with factual questions made from the
`xuan_db_repository_db` PostgreSQL database, then comparing its answers with the right ones.

| Tab | What it does |
|---|---|
| 1. Questions from database | Save the database login once, then make the DIVFEX or non-DIVFEX question set (300 questions each). |
| 2. Ask the chatbot | Type the chatbot host and port, save its API key once per port, find the questions you want (category, search, numbers) and ask them. |
| 3. Compare answers | Right answer next to the chatbot reply, pass/fail summary, mark answers by hand, export, and print a PDF report. |

## Requirements

- Windows with Python 3.10 or newer (the python.org installer includes tkinter)
- Microsoft Edge, used to turn the report into a PDF
- Network access to the PostgreSQL server and to the LibreChat server

This is a desktop app: each user runs it on their own Windows PC. It does not serve a web page on a port.

## Install

```
git clone https://github.com/finther-ming/bursa_automationtest.git
cd bursa_automationtest
python -m pip install -r requirements.txt
```

## Run

Double-click `QA Tool.bat`, or run `python qa_tool.py`. Step-by-step use is in [HOW_TO_USE.txt](HOW_TO_USE.txt).

## Files

| File | Purpose |
|---|---|
| `qa_tool.py` | The desktop app |
| `tool_report.py` | Builds the printable report (HTML, then PDF through Edge) |
| `run_test.py` | Sends questions to the LibreChat Agents API and scores the replies; also a command line runner |
| `score.py` | The automatic checker (a reply passes when it contains the expected figure, date or name) |
| `db.py`, `setup_db.py` | Database login (saved in the standard libpq password file) and connection |
| `make_qa.py`, `qa_set.json` | Makes the DIVFEX set: 26 hand-checked questions plus figures from `divfex.financials` |
| `make_qa_other.py` | Makes the non-DIVFEX set from other companies' Bursa announcements |
| `qa_all.json`, `qa_other.json` | Ready-made DIVFEX and non-DIVFEX question sets |
| `test_*.py`, `results_9853_other.csv` | Self-checks and the results file they use |

Results are written to `results/<question set>_<host>_<port>_<date-time>.csv`, with your hand marks in
`.review.json` and the report in `_report.pdf` next to it.

## Logins

No password or API key is stored in this repository. On each PC they are kept in the Windows user profile,
as plain text:

- database: `%APPDATA%\postgresql\pgpass.conf`
- chatbot API keys (one per port): `%APPDATA%\librechat_qa\`

## Web version (for a server)

```
python3 -m pip install -r requirements.txt
python3 web_app.py --set-password
python3 web_app.py --port 8080
```

Everyone on the network then opens `http://<server>:8080` and logs in with that password. The database
login and API keys are entered once on the page and saved on the server (`~/.pgpass`, `~/.config/librechat_qa/`).
Reports open as a page with a "Print / Save as PDF" button.

In tab 1, type how many questions of each type to make (0 leaves a type out; up to 800 in total):

| Question type | What it asks |
|---|---|
| Financial results | Revenue, profit, earnings per share, net assets |
| Meeting and report dates | General meeting dates and record dates, annual report submission dates |
| Warrants and ETFs | Warrant expiry dates and exercise prices, ETF NAV per unit |
| Stock codes and names | Bursa stock codes and stock short names |
| Challenging and tricky | Change versus the same quarter a year earlier, questions with a wrong premise, "profit" questions where the company made a loss, periods that are not in the data, two-step and reverse stock code lookups, and the hand-checked DIVFEX questions |

All companies, DIVFEX included, are drawn from as one database, spread over as many companies as possible.
Each click draws a new random set and saves it as a batch folder named by its batch code, with the questions
sorted by type:

```
batches/B20261201-143005/
    questions.csv   id, category, question
    answers.csv     id, question, answer, source
    set.json        the same questions with the checker's accepted answers (used by the tool)
```

Open that folder to look up a question and its right answer, or use the Questions / Answers buttons on the page.
In tab 2, pick the batch to ask; results are named after the batch code.
After `git pull`, restart `web_app.py` so the server runs the new code.

## Command line

```
python setup_db.py
set LC_HOST=192.168.100.130
set LC_PORT=9853
set LC_SET=other
python run_test.py
```

`LC_SET=other` uses `qa_other.json`; leave it unset for `qa_all.json`.

## Checks

```
python test_db.py
python test_run.py
python test_tool.py
```

`dune_comments.py` rejects code comments in changed lines. It runs as a Claude Code stop hook
(`.claude/settings.json`) and as a git pre-commit hook (`python dune_comments.py --commit`).
