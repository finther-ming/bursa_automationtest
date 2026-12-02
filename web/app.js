const $ = (selector) => document.querySelector(selector);

const state = {
  items: [],
  batches: [],
  shown: [],
  picked: new Set(),
  view: null,
  marked: new Set(),
  open: new Set(),
  jobs: new Map(),
  mine: new Set(JSON.parse(localStorage.getItem("qa.mine") || "[]")),
  lastRun: localStorage.getItem("qa.lastRun") || "",
  follow: localStorage.getItem("qa.follow") || "",
  watch: null,
  poll: null,
};

function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...kids.filter((kid) => kid !== null && kid !== undefined && kid !== false));
  return node;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/login") {
    showLogin();
    throw Object.assign(new Error(data.error || "Please log in."), { loggedOut: true });
  }
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function toast(message, kind = "") {
  const box = $("#toast");
  box.textContent = message;
  box.className = `toast clay show ${kind}`;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => box.classList.remove("show"), 4500);
}

function say(id, message, kind = "") {
  const box = $(id);
  box.textContent = message;
  box.className = `result ${kind}`;
}

function chip(id, text, kind) {
  const box = $(id);
  box.textContent = text;
  box.className = `chip ${kind || ""}`;
}

async function busy(button, work, onError = (e) => toast(e.message, "error")) {
  if (button.disabled) return;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    return await work();
  } catch (e) {
    onError(e);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}

function remember() {
  localStorage.setItem("qa.mine", JSON.stringify([...state.mine].slice(-30)));
  localStorage.setItem("qa.lastRun", state.lastRun);
  localStorage.setItem("qa.follow", state.follow);
}

function showLogin() {
  clearInterval(state.poll);
  $("#app-view").hidden = true;
  $("#login-view").hidden = false;
  $("#login-password").focus();
}

function showTab(name, focus = false) {
  if ($(`#tab-${name}`).disabled) return;
  document.querySelectorAll(".tab").forEach((tab) => {
    const on = tab.dataset.panel === name;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
    $(`#panel-${tab.dataset.panel}`).hidden = !on;
    if (on && focus) tab.focus();
  });
  localStorage.setItem("qa.tab", name);
  if (name === "compare") loadResults();
}

async function start() {
  try {
    const s = await api("/api/state");
    $("#login-view").hidden = true;
    $("#app-view").hidden = false;
    fillDb(s.db);
    fillTypes(s.types);
    fillBatches(s.batches);
    $("#bot-host").value = localStorage.getItem("qa.host") || "192.168.100.130";
    $("#bot-port").value = localStorage.getItem("qa.port") || "9853";
    loadBot();
    showTab(localStorage.getItem("qa.tab") || "questions");
    pollJobs();
    clearInterval(state.poll);
    state.poll = setInterval(pollJobs, 2000);
  } catch (e) {
    showLogin();
    if (!e.loggedOut) say("#login-error", `The page could not load (${e.message}). If web_app.py was updated, restart it and reload this page.`, "error");
  }
}

function fillDb(d) {
  $("#db-host").value = d.host || "";
  $("#db-port").value = d.port || "";
  $("#db-database").value = d.database || "";
  $("#db-user").value = d.user || "";
  chip("#db-status", d.saved ? "Password saved" : "No saved password", d.saved ? "ok" : "warn");
}

function dbBody() {
  return {
    host: $("#db-host").value.trim(),
    port: $("#db-port").value.trim(),
    database: $("#db-database").value.trim(),
    user: $("#db-user").value.trim(),
    password: $("#db-password").value,
  };
}

function fillTypes(types) {
  const saved = JSON.parse(localStorage.getItem("qa.counts") || "{}");
  $("#make-types").replaceChildren(...types.map((t) => el("div", { class: "type-row" },
    el("label", { for: `make-${t.key}`, text: t.label }),
    el("input", { id: `make-${t.key}`, type: "number", min: 0, max: 800, step: 1, inputmode: "numeric",
      value: saved[t.key] ?? t.default, "data-type": t.key, "aria-describedby": "make-total" }))));
  updateTotal();
}

function typeCounts() {
  return Object.fromEntries([...document.querySelectorAll("#make-types input")].map((input) => [input.dataset.type, Number(input.value || 0)]));
}

function updateTotal() {
  const total = Object.values(typeCounts()).reduce((a, b) => a + b, 0);
  $("#make-total").textContent = Number.isInteger(total) ? total : "?";
}

function batchFile(code, file, text) {
  return el("a", { class: "btn small", href: `/batch-file?code=${encodeURIComponent(code)}&file=${file}`, text });
}

function fillBatches(batches, pick) {
  state.batches = batches;
  const body = $("#batches-body");
  body.replaceChildren();
  if (!batches.length) body.append(el("tr", {}, el("td", { class: "empty", colspan: 6, text: "No batches yet. Make questions above." })));
  for (const b of batches) {
    body.append(el("tr", {},
      el("td", {}, el("b", { text: b.code })),
      el("td", { class: "num", text: b.count }),
      el("td", { class: "types" }, ...Object.entries(b.types).map(([label, n]) => el("div", { text: `${n}  ${label}` }))),
      el("td", { text: b.made }),
      el("td", { class: "path", text: b.folder }),
      el("td", {}, el("div", { class: "row-actions" },
        batchFile(b.code, "questions.csv", "Questions"),
        batchFile(b.code, "answers.csv", "Answers"),
        el("button", { class: "btn small", type: "button", text: "Use in tab 2", onclick: () => { loadBatch(b.code); showTab("ask"); } })))));
  }
  const select = $("#q-batch");
  const keep = pick || select.value || localStorage.getItem("qa.batch");
  select.replaceChildren(...batches.map((b) => el("option", { value: b.code, text: `${b.code}  |  ${b.count} questions  |  ${b.made}` })));
  if (batches.some((b) => b.code === keep)) select.value = keep;
  showBatchFiles();
  if (select.value && (pick || !state.items.length)) loadBatch(select.value);
}

function showBatchFiles() {
  const b = state.batches.find((x) => x.code === $("#q-batch").value);
  $("#q-batch-files").replaceChildren(...(b ? [
    el("span", { class: "muted small" }, "Folder: ", el("code", { class: "path", text: b.folder })),
    batchFile(b.code, "questions.csv", "Questions file"),
    batchFile(b.code, "answers.csv", "Answers file"),
  ] : [el("span", { class: "muted small", text: "No batch yet. Make questions in tab 1 first." })]));
}

async function loadBatch(code) {
  if (!code) return;
  $("#q-batch").value = code;
  localStorage.setItem("qa.batch", code);
  showBatchFiles();
  state.items = await api(`/api/batch?code=${encodeURIComponent(code)}`);
  state.picked.clear();
  const cats = [...new Set(state.items.map((it) => it.category))].sort();
  $("#q-cat").replaceChildren(el("option", { value: "", text: "All categories" }), ...cats.map((c) => el("option", { value: c, text: c })));
  filterQuestions();
}

function parseIds(text) {
  const ids = new Set();
  for (const part of text.split(/[,\s]+/).filter(Boolean)) {
    const m = part.match(/^(\d+)(?:-(\d+))?$/);
    if (!m) throw new Error("Write numbers like 1-20, 45");
    const a = Number(m[1]);
    const b = Number(m[2] || m[1]);
    for (let i = Math.min(a, b); i <= Math.max(a, b); i += 1) ids.add(i);
  }
  return ids;
}

function filterQuestions() {
  let ids;
  try {
    ids = parseIds($("#q-ids").value);
    $("#q-ids-error").textContent = "";
  } catch (e) {
    $("#q-ids-error").textContent = e.message;
    return;
  }
  const cat = $("#q-cat").value;
  const text = $("#q-search").value.trim().toLowerCase();
  state.shown = state.items.filter((it) => (!cat || it.category === cat)
    && (!ids.size || ids.has(it.id))
    && (!text || `${it.question} ${it.answer}`.toLowerCase().includes(text)));
  const body = $("#q-body");
  body.replaceChildren();
  if (!state.shown.length) body.append(el("tr", {}, el("td", { class: "empty", colspan: 5, text: "No questions match these filters." })));
  for (const it of state.shown) {
    const box = el("input", { type: "checkbox", "aria-label": `Select question ${it.id}`, checked: state.picked.has(it.id) });
    const row = el("tr", { class: `clickable ${state.picked.has(it.id) ? "selected" : ""}` },
      el("td", { class: "check" }, box),
      el("td", { class: "num", text: it.id }),
      el("td", { text: it.category }),
      el("td", { text: it.question }),
      el("td", { text: it.answer }));
    const toggle = (on) => {
      if (on) state.picked.add(it.id); else state.picked.delete(it.id);
      row.classList.toggle("selected", on);
      box.checked = on;
      updateAskButton();
    };
    box.addEventListener("change", () => toggle(box.checked));
    row.addEventListener("click", (e) => { if (e.target !== box) toggle(!state.picked.has(it.id)); });
    body.append(row);
  }
  $("#q-count").textContent = `${state.shown.length} of ${state.items.length} shown`;
  updateAskButton();
}

function chosenIds() {
  return state.picked.size ? [...state.picked] : state.shown.map((it) => it.id);
}

function updateAskButton() {
  const n = chosenIds().length;
  $("#ask-btn").textContent = state.picked.size ? `Ask ${n} selected` : `Ask ${n} shown`;
  $("#ask-btn").disabled = n === 0;
  $("#q-selected").textContent = state.picked.size ? `${state.picked.size} selected` : "Tick rows to ask only those.";
  $("#q-all").checked = state.shown.length > 0 && state.shown.every((it) => state.picked.has(it.id));
  $("#continue-btn").disabled = !state.lastRun;
  $("#continue-btn").title = state.lastRun ? `Continue ${state.lastRun}` : "No earlier run from this browser";
}

function botBody() {
  return { host: $("#bot-host").value.trim(), port: $("#bot-port").value.trim(), api_key: $("#bot-key").value.trim() };
}

function setAgents(agents, pick) {
  $("#bot-agent").replaceChildren(...agents.map((a) => el("option", { value: a, text: a })));
  if (pick && agents.includes(pick)) $("#bot-agent").value = pick;
}

async function loadBot() {
  const { host, port } = botBody();
  localStorage.setItem("qa.host", host);
  localStorage.setItem("qa.port", port);
  if (!port) return;
  try {
    const r = await api(`/api/chatbot?port=${encodeURIComponent(port)}`);
    chip("#bot-status", r.saved ? "Key saved" : "No key for this port", r.saved ? "ok" : "warn");
    setAgents(r.agent ? [r.agent] : [], r.agent);
  } catch (e) {
    chip("#bot-status", e.message, "bad");
  }
}

async function startRun(continueRun) {
  const { host, port } = botBody();
  const ids = chosenIds();
  const what = continueRun ? `the unanswered questions of ${state.lastRun}` : `${ids.length} question(s)`;
  if (!window.confirm(`Ask ${what} to ${host}:${port}?`)) return;
  const job = await api("/api/run", { batch: $("#q-batch").value, host, port, ids, continue: continueRun ? state.lastRun : undefined });
  state.mine.add(job.id);
  state.watch = job.id;
  remember();
  renderProgress(job, true);
  $("#progress").scrollIntoView({ behavior: "smooth", block: "start" });
  pollJobs();
}

async function pollJobs() {
  let jobs;
  try {
    jobs = await api("/api/jobs");
  } catch (e) {
    return;
  }
  for (const job of jobs) {
    const before = state.jobs.get(job.id);
    if (state.mine.has(job.id) && before && before.status === "running" && job.status !== "running") finished(job);
    if (state.mine.has(job.id) && job.kind === "run" && job.results && job.results !== state.lastRun) {
      state.lastRun = job.results;
      remember();
      updateAskButton();
    }
    state.jobs.set(job.id, job);
  }
  renderRuns(jobs);
  const mine = jobs.filter((j) => j.kind === "run" && state.mine.has(j.id));
  const running = mine.find((j) => j.status === "running");
  renderProgress(running || mine.find((j) => j.id === state.watch), Boolean(running));
  renderMake(jobs.find((j) => j.kind === "make" && j.status === "running"));
  renderJudge(jobs.find((j) => j.kind === "judge" && j.status === "running"));
}

function stopButton(job, small) {
  return el("button", {
    class: small ? "btn small" : "btn", type: "button", text: "Stop",
    onclick: (e) => busy(e.currentTarget, () => api("/api/jobs/stop", { id: job.id })),
  });
}

function howLong(seconds) {
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return "less than a minute";
  if (minutes < 60) return `about ${minutes} min`;
  return `about ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

function clockIn(seconds) {
  return new Date(Date.now() + seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function etaText(job, what) {
  if (job.status !== "running") return "";
  if (job.eta == null) return "Working out how long this will take...";
  return `${what} should be done around ${clockIn(job.eta)} (${howLong(job.eta)} left).`;
}

function askingText(job) {
  if (!job.asking) return "";
  if (job.ask_each == null || job.eta == null) return `Then the questions go to ${job.asking}; that time shows once asking starts.`;
  const ask = job.total * job.ask_each;
  return `Asking ${job.asking} should then be done around ${clockIn(job.eta + ask)} (${howLong(ask)} more, going by the last run to that port).`;
}

function renderMake(job) {
  const box = $("#make-progress");
  $("#make-btn").disabled = Boolean(job);
  $("#make-run-btn").disabled = Boolean(job);
  box.hidden = !job;
  if (!job) return;
  const pct = job.total ? Math.round((100 * job.done) / job.total) : 0;
  box.replaceChildren(...[
    el("p", { class: "progress-count" }, el("b", { text: `${job.done} / ${job.total || "?"}` }), ` questions made (${pct}%)`),
    el("div", {
      class: "bar big", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": job.total || 1, "aria-valuenow": job.done,
      "aria-label": "Questions made",
    }, el("span", { style: `width:${pct}%` })),
    el("p", { class: "eta", text: etaText(job, "Making the questions") }),
    askingText(job) ? el("p", { class: "eta", text: askingText(job) }) : null,
    job.log ? el("p", { class: "muted small", text: job.log }) : null,
    el("div", { class: "actions" }, stopButton(job)),
  ].filter(Boolean));
}

function renderJudge(job) {
  $("#r-judge").disabled = Boolean(job);
  if (job) say("#r-judge-status", `The model is checking the failed answers: ${job.done} / ${job.total || "?"} done. ${etaText(job, "The check")}`, "info");
}

function lockCompare(locked) {
  const tab = $("#tab-compare");
  tab.disabled = locked;
  tab.title = locked ? "Opens when the chatbot has answered all the questions" : "";
  if (locked && !$("#panel-compare").hidden) showTab("ask");
}

function renderProgress(job, locked) {
  lockCompare(locked);
  const box = $("#progress");
  box.hidden = !job;
  if (!job) return;
  state.watch = job.id;
  const running = job.status === "running";
  const pct = job.total ? Math.round((100 * job.done) / job.total) : 0;
  const kind = { running: "info", finished: "ok", stopped: "warn", failed: "bad" }[job.status];
  const title = { running: "Asking the chatbot...", finished: "All questions done", stopped: "Stopped", failed: "The run failed" }[job.status];
  box.replaceChildren(...[
    el("div", { class: "card-head" }, el("h2", { text: title }), el("span", { class: `chip ${kind}`, text: job.label })),
    el("p", { class: "progress-count" },
      el("b", { text: `${job.done} / ${job.total || "?"}` }), ` questions done (${pct}%), ${job.passed} passed`),
    el("div", {
      class: "bar big", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": job.total || 1, "aria-valuenow": job.done,
      "aria-label": "Questions done",
    }, el("span", { style: `width:${pct}%` })),
    running ? el("p", { class: "eta", text: etaText(job, "Asking the chatbot") }) : null,
    job.error ? el("p", { class: "error-text", text: job.error }) : null,
    el("div", { class: "actions" },
      running ? stopButton(job) : null,
      !running && job.results ? el("button", {
        class: "btn btn-cta", type: "button", text: "See the answers in tab 3",
        onclick: () => { localStorage.setItem("qa.results", job.results); showTab("compare"); },
      }) : null,
      !running ? el("button", {
        class: "btn btn-ghost", type: "button", text: "Close",
        onclick: () => { state.watch = null; box.hidden = true; },
      }) : null),
  ].filter(Boolean));
}

function finished(job) {
  if (job.kind === "judge") {
    if (state.view && state.view.name === job.results) openResults(job.results);
    if (job.status === "failed") say("#r-judge-status", job.error, "error");
    else say("#r-judge-status", `Done: the model thinks ${job.passed} of the ${job.done} failed answers it checked look correct.`, "ok");
    return;
  }
  if (job.status === "failed") {
    toast(`${job.label}: ${job.error}`, "error");
    if (job.kind === "make") say("#make-result", job.error, "error");
    return;
  }
  if (job.kind === "make") {
    say("#make-result", job.log || "Done.", job.status === "finished" ? "ok" : "info");
    api("/api/batches").then((batches) => fillBatches(batches, job.results));
    if (job.run) {
      state.mine.add(job.run);
      state.follow = job.run;
      remember();
      showTab("ask");
    }
  } else {
    toast(`Finished: ${job.passed}/${job.done} passed. Open it in tab 3.`, "ok");
    if (job.id === state.follow && job.results) {
      state.follow = "";
      remember();
      lockCompare(false);
      localStorage.setItem("qa.results", job.results);
      showTab("compare");
    }
  }
}

function renderRuns(jobs) {
  const list = $("#runs");
  const runs = jobs.filter((j) => j.kind === "run");
  $("#runs-empty").hidden = runs.length > 0;
  list.replaceChildren(...runs.map((job) => {
    const pct = job.total ? Math.round((100 * job.done) / job.total) : 0;
    const kind = { running: "info", finished: "ok", stopped: "warn", failed: "bad" }[job.status];
    return el("li", { class: "run" },
      el("div", { class: "run-top" },
        el("b", { text: job.label }),
        el("span", { class: `chip ${kind}`, text: job.status })),
      el("div", {
        class: "bar", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": job.total || 1, "aria-valuenow": job.done,
        "aria-label": `${job.label} progress`,
      }, el("span", { style: `width:${pct}%` })),
      el("div", { class: "run-meta" },
        el("span", { text: `${job.done}/${job.total || "?"} asked, ${job.passed} passed, started ${job.started}` }),
        job.status === "running" && job.eta != null ? el("span", { text: `done around ${clockIn(job.eta)}` }) : null,
        job.error ? el("span", { class: "error-text", text: job.error }) : null,
        job.status === "running" ? stopButton(job, true) : null,
        job.results && job.status !== "running" ? el("button", {
          class: "btn small btn-blue", type: "button", text: "Open results",
          onclick: () => { localStorage.setItem("qa.results", job.results); showTab("compare"); },
        }) : null));
  }));
}

async function loadResults() {
  const select = $("#r-file");
  const list = await api("/api/results").catch(() => []);
  const want = localStorage.getItem("qa.results") || select.value;
  select.replaceChildren(...list.map((r) => el("option", {
    value: r.name, text: r.chatbot ? `${r.when}  |  ${r.set}  |  ${r.chatbot}` : `${r.when}  |  ${r.name}`,
  })));
  if (!list.length) select.append(el("option", { value: "", text: "No results yet - ask some questions in tab 2" }));
  if (list.some((r) => r.name === want)) select.value = want;
  await openResults(select.value);
}

async function openResults(name) {
  localStorage.setItem("qa.results", name || "");
  if (!$("#r-judge").disabled) say("#r-judge-status", "");
  state.marked.clear();
  state.open.clear();
  state.view = name ? await api(`/api/results/view?name=${encodeURIComponent(name)}`) : null;
  const routes = { "#r-report": "/report", "#r-download": "/download", "#r-extras": "/sources-and-follow-ups" };
  for (const [id, route] of Object.entries(routes)) {
    const link = $(id);
    if (name) {
      link.href = `${route}?name=${encodeURIComponent(name)}`;
      link.removeAttribute("aria-disabled");
    } else {
      link.removeAttribute("href");
      link.setAttribute("aria-disabled", "true");
    }
  }
  renderCompare();
}

const passed = (r) => r.verdict.startsWith("PASS");

function renderCompare() {
  const rows = state.view ? state.view.rows : [];
  const n = rows.length;
  const auto = rows.filter((r) => r.auto).length;
  const final = rows.filter(passed).length;
  const pct = (a) => (n ? ` (${((100 * a) / n).toFixed(1)}%)` : "");
  const secs = rows.map((r) => r.seconds).sort((a, b) => a - b);
  $("#k-auto").textContent = n ? `${auto}/${n}${pct(auto)}` : "-";
  $("#k-final").textContent = n ? `${final}/${n}${pct(final)}` : "-";
  $("#k-errors").textContent = n ? String(rows.filter((r) => r.verdict === "ERROR").length) : "-";
  $("#k-time").textContent = n ? `${secs[Math.floor((secs.length - 1) / 2)].toFixed(1)} s` : "-";

  const cats = new Map();
  for (const r of rows) {
    const c = cats.get(r.category) || { ok: 0, all: 0 };
    c.ok += passed(r) ? 1 : 0;
    c.all += 1;
    cats.set(r.category, c);
  }
  $("#r-cats").replaceChildren(...[...cats.entries()].sort((a, b) => a[1].ok / a[1].all - b[1].ok / b[1].all).map(([name, c]) => {
    const p = Math.round((100 * c.ok) / c.all);
    return el("div", { class: "cat" },
      el("div", { class: "cat-top" }, el("span", { text: name }), el("span", { text: `${c.ok}/${c.all}` })),
      el("div", { class: `bar ${p >= 90 ? "ok" : p >= 70 ? "mid" : "low"}`, role: "img", "aria-label": `${name}: ${p}% correct` },
        el("span", { style: `width:${p}%` })));
  }));

  const show = $("#r-show").value;
  const text = $("#r-search").value.trim().toLowerCase();
  const keep = {
    all: () => true,
    failed: (r) => !passed(r),
    passed,
    errors: (r) => r.verdict === "ERROR",
    marked: (r) => r.marked,
    model: (r) => !passed(r) && r.model && r.model.verdict === "correct",
  }[show];
  const shown = rows.filter((r) => keep(r) && (!text || `${r.question} ${r.expected} ${r.reply}`.toLowerCase().includes(text)));
  $("#r-count").textContent = n ? `${shown.length} of ${n} shown` : "";
  const body = $("#r-body");
  body.replaceChildren();
  if (!shown.length) body.append(el("tr", {}, el("td", { class: "empty", colspan: 9, text: n ? "No answers match these filters." : "Pick a results file above." })));
  for (const r of shown) {
    const kind = r.verdict === "ERROR" ? "warn" : passed(r) ? "ok" : "bad";
    const title = { "PASS*": "Marked correct by hand", "FAIL*": "Marked wrong by hand", ERROR: "No answer came back" }[r.verdict];
    const opinion = r.model ? el("div", { class: "opinion" },
      el("span", {
        class: `chip ${{ correct: "ok", wrong: "bad" }[r.model.verdict] || "warn"}`,
        text: { correct: "Looks correct", wrong: "Looks wrong" }[r.model.verdict] || "Unsure",
      }),
      el("div", { class: "clamp small", text: r.model.reason })) : null;
    const box = el("input", { type: "checkbox", "aria-label": `Select answer ${r.id}`, checked: state.marked.has(r.id) });
    const row = el("tr", {
      class: `clickable ${state.open.has(r.id) ? "open" : ""} ${state.marked.has(r.id) ? "selected" : ""}`,
      tabindex: 0, "aria-expanded": String(state.open.has(r.id)),
    },
    el("td", { class: "check" }, box),
    el("td", { class: "num", text: r.id }),
    el("td", {}, el("span", { class: `chip ${kind}`, text: r.verdict, title })),
    el("td", { text: r.category }),
    el("td", {}, el("div", { class: "clamp", text: r.question })),
    el("td", {}, el("div", { class: "clamp", text: r.expected })),
    el("td", {}, el("div", { class: "clamp", text: r.reply.replace(/\*/g, "") })),
    el("td", {}, opinion),
    el("td", { class: "num", text: r.seconds.toFixed(1) }));
    box.addEventListener("click", (e) => e.stopPropagation());
    box.addEventListener("change", () => {
      if (box.checked) state.marked.add(r.id); else state.marked.delete(r.id);
      row.classList.toggle("selected", box.checked);
      updateBulk();
    });
    const expand = () => {
      if (state.open.has(r.id)) state.open.delete(r.id); else state.open.add(r.id);
      row.classList.toggle("open");
      row.setAttribute("aria-expanded", String(state.open.has(r.id)));
    };
    row.addEventListener("click", expand);
    row.addEventListener("keydown", (e) => {
      if (e.target === row && (e.key === "Enter" || e.key === " ")) {
        e.preventDefault();
        expand();
      }
    });
    body.append(row);
  }
  $("#r-all").checked = shown.length > 0 && shown.every((r) => state.marked.has(r.id));
  state.shownAnswers = shown;
  updateBulk();
}

function updateBulk() {
  $("#bulk").hidden = state.marked.size === 0;
  $("#bulk-count").textContent = `${state.marked.size} selected`;
}

async function mark(button, value) {
  const ids = [...state.marked];
  await busy(button, async () => {
    state.view = await api("/api/review", { name: state.view.name, ids, mark: value || null });
    state.marked.clear();
    renderCompare();
    toast(value ? `Marked ${ids.length} answer(s) ${value}.` : `Cleared the mark on ${ids.length} answer(s).`, "ok");
  });
}

function wire() {
  $("#login-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const button = e.submitter || $("#login-form button");
    busy(button, async () => {
      await api("/api/login", { password: $("#login-password").value });
      $("#login-password").value = "";
      say("#login-error", "");
      await start();
    }, (err) => say("#login-error", err.message, "error"));
  });
  $("#logout").addEventListener("click", async () => {
    await api("/api/logout", {}).catch(() => null);
    showLogin();
  });

  const tabs = [...document.querySelectorAll(".tab")];
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => showTab(tab.dataset.panel));
    tab.addEventListener("keydown", (e) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (step) showTab(tabs[(i + step + tabs.length) % tabs.length].dataset.panel, true);
    });
  });

  $("#db-form").addEventListener("submit", (e) => {
    e.preventDefault();
    busy(e.submitter, async () => {
      say("#db-result", "Connecting...", "info");
      const r = await api("/api/db/save", dbBody());
      $("#db-password").value = "";
      say("#db-result", `Connected: ${r.version.split(" on ")[0]}`, "ok");
      const s = await api("/api/state");
      fillDb(s.db);
    }, (err) => say("#db-result", err.message, "error"));
  });
  $("#db-test").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    say("#db-result", "Connecting...", "info");
    const r = await api("/api/db/test", {});
    say("#db-result", `Connected: ${r.version.split(" on ")[0]}`, "ok");
  }, (err) => say("#db-result", err.message, "error")));

  $("#make-form").addEventListener("submit", (e) => {
    e.preventDefault();
    busy(e.submitter, async () => {
      const counts = typeCounts();
      const bad = [...document.querySelectorAll("#make-types input")].find((input) => !Number.isInteger(Number(input.value || 0))
        || Number(input.value || 0) < 0 || Number(input.value || 0) > Number(input.max));
      if (bad) {
        bad.focus();
        throw new Error(`Type a whole number from 0 to 800 for ${bad.labels[0].textContent}.`);
      }
      const total = Object.values(counts).reduce((a, b) => a + b, 0);
      if (total < 1 || total > 800) throw new Error(`The total must be from 1 to 800 questions (now ${total}).`);
      const run = e.submitter && e.submitter.id === "make-run-btn";
      const { host, port } = botBody();
      if (run && !window.confirm(`Make ${total} questions, then ask all of them to ${host}:${port}?`)) return;
      localStorage.setItem("qa.counts", JSON.stringify(counts));
      const job = await api("/api/batches/make", { counts, run: run ? { host, port } : undefined });
      state.mine.add(job.id);
      remember();
      say("#make-result", "");
      renderMake(job);
      pollJobs();
    }, (err) => say("#make-result", err.message, "error"));
  });

  $("#make-types").addEventListener("input", updateTotal);
  $("#bot-port").addEventListener("change", loadBot);
  $("#bot-host").addEventListener("change", loadBot);
  $("#bot-check").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    say("#bot-result", "Checking the key...", "info");
    const r = await api("/api/chatbot/agents", botBody());
    setAgents(r.agents, $("#bot-agent").value);
    say("#bot-result", r.agents.length ? `Key works - ${r.agents.length} agent(s). Pick one and save.` : "This key can see no agents.", r.agents.length ? "ok" : "error");
  }, (err) => say("#bot-result", err.message, "error")));
  $("#bot-form").addEventListener("submit", (e) => {
    e.preventDefault();
    busy(e.submitter, async () => {
      await api("/api/chatbot/save", { ...botBody(), agent: $("#bot-agent").value });
      $("#bot-key").value = "";
      say("#bot-result", "Saved for this port.", "ok");
      await loadBot();
    }, (err) => say("#bot-result", err.message, "error"));
  });

  $("#q-batch").addEventListener("change", () => loadBatch($("#q-batch").value));
  for (const id of ["#q-cat", "#q-search", "#q-ids"]) $(id).addEventListener("input", filterQuestions);
  $("#q-all").addEventListener("change", () => {
    for (const it of state.shown) {
      if ($("#q-all").checked) state.picked.add(it.id); else state.picked.delete(it.id);
    }
    filterQuestions();
  });
  $("#ask-btn").addEventListener("click", (e) => busy(e.currentTarget, () => startRun(false)));
  $("#continue-btn").addEventListener("click", (e) => busy(e.currentTarget, () => startRun(true)));

  $("#r-file").addEventListener("change", () => openResults($("#r-file").value).catch((err) => toast(err.message, "error")));
  $("#r-refresh").addEventListener("click", (e) => busy(e.currentTarget, loadResults));
  $("#r-show").addEventListener("change", renderCompare);
  $("#r-judge").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    if (!state.view) throw new Error("Pick a results file first.");
    const job = await api("/api/second-opinion", { name: state.view.name });
    state.mine.add(job.id);
    remember();
    renderJudge(job);
    pollJobs();
  }, (err) => say("#r-judge-status", err.message, "error")));
  $("#r-search").addEventListener("input", renderCompare);
  $("#r-all").addEventListener("change", () => {
    for (const r of state.shownAnswers || []) {
      if ($("#r-all").checked) state.marked.add(r.id); else state.marked.delete(r.id);
    }
    renderCompare();
  });
  document.querySelectorAll("#bulk [data-mark]").forEach((button) => {
    button.addEventListener("click", () => mark(button, button.dataset.mark));
  });
}

wire();
start();
