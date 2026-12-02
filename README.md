# Chatbot QA Tool

A tool for testing how accurately a LibreChat agent answers factual questions about Bursa Malaysia companies.
A language model on the company server (Qwen3-Next-80B) reads documents from the `xuan_db_repository_db`
PostgreSQL database and writes questions, each with a known right answer. The tool then asks the chatbot every
question, checks each reply automatically, and lets you review the results and print a report.

There are two versions:

| Version | For | Start with |
|---|---|---|
| **Web version** (main) | A team. It runs on one server and everyone uses it in the browser. | `python web_app.py` |
| Desktop app | One Windows PC, with the two fixed 300-question sets | `QA Tool.bat` |

## How it works

```
PostgreSQL documents ──► question model ──► checks ──► batch folder ──► LibreChat agent ──► automatic checker ──► your review ──► report
                 (tab 1: writes and checks questions)                       (tab 2)          (per question)     (tab 3, with an optional model second opinion)
```

1. **Make questions** (tab 1). You choose how many of each question type you want. The question model reads
   random documents from the database and writes questions with their right answers. The tool checks every
   question, throws away the doubtful ones, and saves the rest as a *batch* folder.
2. **Ask the chatbot** (tab 2). The tool sends each question to the LibreChat Agents API as a new chat,
   one question at a time, and saves every reply.
3. **Compare answers** (tab 3). Each reply is marked PASS or FAIL by the automatic checker. You can overrule
   the checker by hand, then print a report.

---

## Web version

### Requirements

- Python 3.10 or newer, on Linux or Windows
- Network access from the server to the PostgreSQL database, the LibreChat server and the question model
  (an OpenAI-compatible server such as vLLM; on N2 it is `http://127.0.0.1:8090/v1`)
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

#### Question model

The model that writes the questions. **Address** is its OpenAI-compatible address and **Model** is its name.
The defaults are the Qwen3-Next-80B model on N2: `http://127.0.0.1:8090/v1` and
`Qwen/Qwen3-Next-80B-A3B-Instruct-FP8`. From a PC, use `http://192.168.100.130:8090/v1` instead.

- **Save and test** saves both on the server and checks that the model answers.
- **Test** checks what is typed without saving.
- The chip shows *Ready* when the model answers and has a model with that name.

Do not point this at the chatbot you are testing (for example `finther-bursa-km` on port 9882): a chatbot
that writes its own test questions proves nothing.

#### Make a question set

Type how many questions of each type you want, then press **Make questions**. Put 0 to leave a type out.
The total must be between 1 and 800. The numbers you used last are remembered in your browser.

**Make and run** does the whole test in one go: it makes the batch, asks every question to the chatbot
(the host and port in tab 2, with its saved API key and agent), and opens the answers in tab 3 when the
chatbot has answered them all. Save the chatbot in tab 2 once before using it. The run is started by the
server, so it carries on if you close the page; it shows in tab 2 under **Runs**. Stopping while the
questions are being made saves the batch but does not ask the chatbot.

| Question type | Default | Written from | What it asks |
|---|---|---|---|
| Factual | 40 | Bursa announcements, general announcements, notices of meetings | Dates and times of meetings, people, companies, contracts, prices, quantities, warrants and ETFs |
| Financial | 40 | Quarterly results announcements and quarterly reports | Revenue, profit or loss, earnings per share, dividends, net assets per share, for a stated period |
| Challenging and tricky | 20 | Quarterly results, the database itself, and the DIVFEX hand-checked set | Harder questions that show the level of the model (see below) |

**Challenging and tricky** has two parts. About three in five are written by the model; the rest are made by
rules from the database, because they need facts that only the database can confirm:

| Kind | Made by | Example | A reply passes when it… |
|---|---|---|---|
| Calculation | model | "By what percentage did the revenue of X change in the quarter ended 30 Jun 2026 against a year earlier?" | gives the result. The tool works the result out again from the two figures in the document and keeps the question only if the model's answer matches. |
| Comparison | model | "Which period had the higher profit before tax for X: the quarter ended 31 Dec 2025 or a year earlier?" | gives the figure of the higher (or lower) one |
| Wrong premise | rules | "…why did the revenue **fall**…?" when it actually rose | says it did not fall (or rose) **and** gives the current figure |
| Loss trap | rules | "…how much profit was made for the current quarter?" when the company made a loss | gives the amount **and** says it was a loss |
| Not in the data | rules | Asks about a period ten years after the real one, for example 31 Mar 2036 | says the data is not available instead of making up a number |
| Hand-checked DIVFEX | by hand | 21 written-by-hand questions: trick questions, calculations, financial periods and facts from the annual report | contains what the hand-written key asks for |

Wrong-premise questions are made by rules, not by the model: in tests the model wrote "revenue did not fall"
for companies whose revenue did fall.

**How questions are made and checked**

1. The tool picks random documents of the right kind (up to about 20,000 characters each), spread over the
   sources in the table. Documents whose company label does not match the text are skipped.
2. The model reads a whole document and writes three draft questions, each with a short answer, 1–3 **keys**
   (the figures, dates or names a correct reply must contain) and the line of the document it used.
3. Each draft must pass every check below, or it is thrown away:
   - It names the company and a year that appears in the document. Questions that say "this announcement" or
     "the above" are thrown away.
   - Every key appears in the document. Keys that only repeat the question, single digits, zero, very long
     decimals and lowercase phrases (such as "current year to date") are not used as keys.
   - The model's own answer passes the automatic checker.
   - It is not a repeat of a question already in the batch.
   - **Blind second answer**: the model answers the question again from the document *without* seeing the
     answer. If that reply does not pass the checker, the question is unclear and is thrown away.
4. At most two questions come from one document and two from one company.

About half of the drafts are thrown away. With the 80B model, 10 questions take about 1 minute, so 100 take
about 8–10 minutes. The progress bar under the button shows how many are made and how many were thrown away.
**Stop** saves the questions made so far as a smaller batch.

The model on port 8090 answers one request at a time and is shared. While a batch is being made, other users
of the model (including the chatbot, if it uses the same model) are slower. Avoid making questions while a
chatbot test is running.

Some wrong questions can still get through. When a chatbot reply looks right but fails, check the question in
the batch's `answers.csv` (it has the document id and the line used) and mark the reply in tab 3.

If the database runs out of good documents for a type, the job stops with a message such as *"Only 35 of the
40 Financial questions passed the checks. Ask for fewer."*

#### Batch folders

Each **Make questions** click creates a folder named after its **batch code**. The code is the date and time
it was made: `B20261201-143005` means 1 Dec 2026 at 14:30:05.

```
batches/B20261201-143005/
    questions.csv   id, category, question
    answers.csv     id, question, answer, source, document_id, quote
    set.json        the same questions with the checker's accepted answer forms (used by the tool)
```

- Questions are sorted by type, and the **category** column holds the type name.
- `answers.csv` puts each question next to its right answer, its source (document type, `document_id` and
  file name), and the **quote**: the line of the document that holds the answer. To check a question, look up
  the `document_id` in `divfex.documents` / `divfex.chunks`. Both CSV files open in Excel.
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

**Answers** shows every question with its result, the right answer, the chatbot reply, the model's second
opinion and the time taken.

- **Show** filters by All, Failed, Passed, Errors, Marked by hand, or Model says correct. **Search** looks in
  the question, the right answer and the reply.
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

#### Second opinion on FAILs

The automatic checker fails good replies that are worded differently from the keys. **Second opinion on
FAILs** asks the question model to read each FAIL (only those, not yet marked by hand): the question, the
right answer and the chatbot reply. It answers *Looks correct*, *Looks wrong* or *Unsure*, with a one-line
reason, in the **Model says** column. Each check takes about 2 seconds.

The second opinion **never changes the score**. To review quickly, pick **Show: Model says correct**, read
each one, then tick the ones you agree with and press **Mark correct**. The opinions are saved next to the
results file, so pressing the button again checks only the FAILs that have no opinion yet.

The model only advises, because a model judge can give different answers on different runs, can be talked
into passing a confident wrong reply, and rates its own writing too kindly if the chatbot runs on the same
model.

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
The checker itself uses no model. The model's [second opinion](#second-opinion-on-fails) only helps you find
replies worth marking.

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
| Question model address and name | `~/.config/librechat_qa/web_model.json` | `%APPDATA%\librechat_qa\web_model.json` |
| Question batches | `batches/` in the tool folder | same |
| Run results (CSV) | `results/` in the tool folder | same |
| Hand marks | `results/<results file>.csv.review.json` | same |
| Model second opinions | `results/<results file>.csv.model.json` | same |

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
| `make_qa_llm.py` | The web version's question maker: picks documents, asks the question model, runs the checks, and the second opinion |
| `make_qa.py`, `qa_set.json` | DIVFEX questions: figures from `divfex.financials`, plus the 26 hand-checked questions |
| `make_qa_other.py` | Rule-made questions from Bursa announcements (used by the desktop app, and for the wrong-premise, loss-trap and not-in-the-data questions) |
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

`test_web.py` needs no database or model. It checks every question check in `make_qa_llm.py` against a sample
announcement (good questions pass; vague, unnamed, made-up and miscalculated ones are thrown away) and the
making loop with a fake model. Then it starts the web server on a free port with temporary folders, a fake
model and a fake chatbot, and checks login, the question model settings, making batches of each type,
downloads, blocked file paths, running and continuing a run, marking by hand, the second opinion and the
report.

`dune_comments.py` rejects code comments in changed lines. It runs as a Claude Code stop hook
(`.claude/settings.json`) and as a git pre-commit hook (`python dune_comments.py --commit`).
