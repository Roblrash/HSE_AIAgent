"use strict";

const el = (id) => document.getElementById(id);
const state = { session: localStorage.getItem("session"), view: "dialog", after: 0, runs: "", disabled: [],
  report: "", pending: false, jobs: {}, poll: false, paint: 0 };
const names = {
  run_started: "Запуск", run_completed: "Ответ", skills_discovered: "Каталог скиллов", skill_loaded: "Скилл",
  skill_selection: "Выбор скилла",
  skill_error: "Ошибка скилла", tool_call: "Вызов", tool_result: "Результат", tool_denied: "Запрет policy",
  mcp_discovered: "Инструмент MCP", mcp_call: "Вызов MCP", mcp_result: "Результат MCP", mcp_error: "Ошибка MCP",
  model_request: "Запрос модели", usage: "Токены", error: "Ошибка",
  confirmation_requested: "Подтверждение", confirmation_decided: "Решение",
  market_check: "Проверка каталога", market_check_finished: "Каталог проверен", market_news: "Новые скиллы",
  market_update_available: "Новая версия", market_installed: "Установлен скилл", market_candidate: "Кандидат",
  market_update_decided: "Решение по обновлению", market_rollback: "Откат", market_update_error: "Ошибка обновления"
};

function tag(name, text, classes) {
  const element = document.createElement(name);
  if (text !== undefined) element.textContent = text;
  if (classes) element.className = classes;
  return element;
}

function button(label, action, classes) {
  const control = tag("button", label, classes);
  control.type = "button";
  control.addEventListener("click", () => task(action, control));
  return control;
}

function showError(message) {
  el("notice").textContent = message;
  el("notice").hidden = !message;
}

async function request(path, data) {
  const options = data === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
  };
  const response = await fetch("/api/" + path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || response.statusText);
  return payload;
}

async function task(fn, control) {
  if (control) control.disabled = true;
  showError("");
  try {
    await fn();
  } catch (error) {
    showError(error.message);
  } finally {
    if (control) control.disabled = false;
  }
}

function query(path, params) {
  return path + "?" + new URLSearchParams(params).toString();
}

function fillView(view) {
  state.view = view;
  el("activity-toggle").hidden = view !== "dialog";
  for (const panel of document.querySelectorAll(".view")) panel.hidden = panel.id !== view;
  for (const link of document.querySelectorAll("[data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (view === "settings") return loadSettings();
  if (view === "doctor") return showDoctor();
  if (view === "eval") return loadReports();
}

function setActivity(open) {
  el("activity").hidden = !open;
  el("dialog").classList.toggle("has-inspector", open);
  el("activity-toggle").setAttribute("aria-expanded", String(open));
}

function showConnection(status) {
  const label = el("connection");
  label.dataset.status = status.online ? "online" : "offline";
  label.textContent = status.online ? status.model : "Модель недоступна";
  label.title = status.help || "Модель доступна";
  el("model-banner").hidden = status.online;
  el("model-hint").textContent = status.help || "";
  if (status.workspace) el("workspace-path").textContent = status.workspace;
}

async function checkConnection() {
  showConnection(await request("model"));
}

async function loadSessions() {
  const list = await request("sessions");
  if (!list.length) {
    el("sessions").replaceChildren(tag("p", "Диалогов пока нет"));
    return;
  }
  el("sessions").replaceChildren(...list.map(({id, title}) => {
    const control = button(title, () => openSession(id));
    control.title = title;
    if (state.session === id) control.setAttribute("aria-current", "page");
    return control;
  }));
}

async function openSession(id) {
  state.paint++;
  state.session = id;
  state.after = 0;
  state.runs = "";
  if (id) localStorage.setItem("session", id);
  else localStorage.removeItem("session");
  el("session-id").textContent = "";
  el("session-id").title = id || "";
  el("welcome").hidden = Boolean(id);
  document.querySelector(".conversation").classList.toggle("is-new", !id);
  document.querySelector(".conversation-head").hidden = !id;
  setActivity(Boolean(id) && matchMedia("(min-width: 1081px)").matches);
  el("timeline").replaceChildren(tag("p", "События появятся после первого запроса.", "empty"));
  el("messages").replaceChildren(...(id ? [tag("p", "Загружаем историю…", "empty")] : []));
  await fillView("dialog");
  await Promise.all([loadSessions(), loadSession()]);
}

function entry(item) {
  const data = item.data || {};
  const block = tag("details");
  const time = new Date(item.time).toLocaleTimeString("ru-RU", {hour12: false});
  const description = data.name || (data.server ? data.server + (data.tool ? "/" + data.tool : "") : "");
  if (["model_request", "usage", "skills_discovered", "mcp_discovered"].includes(item.type)) {
    block.classList.add("technical");
  }
  const result = item.type === "tool_result" || item.type === "mcp_result" ? data.result : null;
  block.append(tag("summary", [time, names[item.type] || item.type, description].filter(Boolean).join(" · ")),
    ...(result?.error ? [tag("p", result.error, "empty")] : []), tag("pre", JSON.stringify(item, null, 2)));
  return block;
}

function metric(label, value) {
  const cell = tag("div", undefined, "metric");
  cell.append(tag("span", label), tag("strong", String(value)));
  return cell;
}

function count(items) {
  return Object.values(items || {}).reduce((total, item) => total + item, 0);
}

function tokens(n) {
  if (!n || n.availability === "unknown") return "unknown";
  return n.total.toLocaleString("ru-RU") + (n.availability === "partial" ? " (часть)" : "");
}

function stats(target, data) {
  const usage = data?.usage || {};
  target.replaceChildren(metric("Входные токены", tokens(usage.input_tokens)),
    metric("Выходные токены", tokens(usage.output_tokens)), metric("Вызовы инструментов", count(data?.tools)),
    metric("Вызовы MCP", count(data?.mcp)), metric("Скиллы", count(data?.skills)), metric("Запросы к модели", usage.requests || 0));
}

function message(author, text, user) {
  const item = tag("article", undefined, user ? "turn user" : "turn");
  item.append(tag("small", author), tag("p", text));
  return item;
}

function renderRuns(runs) {
  const encoded = JSON.stringify(runs);
  if (encoded === state.runs) return;
  state.runs = encoded;
  el("session-id").textContent = "Запросов · " + runs.length;
  const messages = [];
  for (const run of runs) {
    messages.push(message("Вы", run.task || "Запрос", true));
    if (run.final) messages.push(message("Агент", run.final));
    else if (run.confirmation || run.plan) {
      const approval = run.confirmation;
      const block = message("Нужно подтверждение", approval ? approval.name : "Выполнение плана");
      block.classList.add("approval");
      const actions = tag("div", undefined, "controls");
      const reason = tag("input");
      reason.placeholder = "Причина отказа";
      reason.setAttribute("aria-label", "Причина отказа");
      const decide = async (approve) => {
        await request("decision", {run_id: run.run_id, call_id: approval?.id, approve, reason: reason.value});
        await loadSession();
      };
      actions.append(button("Разрешить", () => decide(true), "primary"), button("Отклонить", () => decide(false)), reason);
      block.append(tag("pre", JSON.stringify(approval ? approval.arguments : run.plan, null, 2)), actions);
      messages.push(block);
    } else if (run.error) {
      const block = message("Ошибка", run.error);
      if (run.status === "model_error") block.append(button("Повторить", async () => {
        await request("resume", {run_id: run.run_id});
        await loadSession();
      }));
      messages.push(block);
    } else if (run.status === "running" || run.status === "model_inflight") {
      messages.push(message("Агент", "Выполняет запрос…"));
    } else messages.push(message("Статус запуска", run.status));
  }
  if (messages.length) {
    const list = el("messages");
    const viewport = list.parentElement;
    const following = viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 25;
    list.replaceChildren(...messages);
    if (following) viewport.scrollTop = viewport.scrollHeight;
  }
}

async function loadSession() {
  if (!state.session) {
    stats(el("stats"));
    return;
  }
  const version = state.paint;
  const data = await request(query("session", {id: state.session, after: state.after}));
  if (version !== state.paint) return;
  const follow = el("timeline").scrollHeight - el("timeline").scrollTop - el("timeline").clientHeight < 30;
  if (data.event_total >= state.after) {
    const offset = data.event_total - data.events.length;
    if (data.events.length && state.after === 0) el("timeline").replaceChildren();
    el("timeline").append(...data.events.slice(Math.max(0, state.after - offset)).map(entry));
    state.after = data.event_total;
  }
  if (follow) el("timeline").scrollTop = el("timeline").scrollHeight;
  renderRuns(data.runs);
  stats(el("stats"), data.statistics);
}

async function loadSettings() {
  const data = await request("settings");
  const {settings, market} = data;
  el("model-name").value = settings.model?.name || "";
  el("model-base").value = settings.model?.base_url || "";
  el("mode").value = settings.mode || "safe";
  el("skills-enabled").checked = settings.skills_enabled;
  state.disabled = [...settings.disabled_skills];
  const choices = data.skills.map((skill) => {
    const label = tag("label", undefined, "check");
    const input = tag("input");
    input.type = "checkbox";
    input.checked = !state.disabled.includes(skill.name);
    input.addEventListener("change", () => {
      state.disabled = state.disabled.filter((name) => name !== skill.name);
      if (!input.checked) state.disabled.push(skill.name);
    });
    label.append(input, document.createTextNode(skill.name));
    const row = tag("div", undefined, "panel-row");
    row.append(label, tag("p", skill.description));
    return row;
  });
  el("skill-list").replaceChildren(...choices, ...data.skill_errors.map((e) => tag("p", e.name + " · " + e.error)));
  el("mcp-config").value = JSON.stringify(settings.mcp_servers, null, 2);
  el("market-source").value = settings.market.source;
  el("market-enabled").checked = settings.market.enabled;
  el("auto-update").checked = settings.market.auto_update;
  renderMarket(data);
  renderCatalogue(Object.values(market.catalog).filter((item) => !market.installed[item.name]));
}

function row(head, text) {
  const box = tag("div", undefined, "panel-row");
  box.append(tag("strong", head));
  if (text) box.append(tag("p", text));
  return box;
}

function renderCatalogue(items) {
  el("market-catalog").replaceChildren(...items.map((item) => {
    const block = row(item.name + " · " + item.version, item.description);
    block.append(button("Установить", async () => {
      await request("market/install", {name: item.name});
      await loadSettings();
    }));
    return block;
  }));
}

function renderMarket(data) {
  const market = data.market;
  el("market-status").textContent = market.news.length ? "Новинки · " + market.news.join(", ") : "Новых упоминаний пока нет";
  el("market-installed").replaceChildren(...Object.entries(market.installed).map(([name, record]) => {
    const item = record.active;
    const block = row(name + " · установлена " + item.version, item.source + " / " + item.revision);
    if (record.previous) block.append(button("Откатить до " + record.previous.version, async () => {
      await request("market/rollback", {name});
      await loadSettings();
    }));
    return block;
  }));
  el("market-updates").replaceChildren(...market.updates.map((item) => {
    const labels = {candidate: "Проверяется", accepted: "Принято", rejected: "Отклонено", rolled_back: "Откачено", error: "Ошибка"};
    const block = row(labels[item.status] + " · " + item.name + " " + item.old.version + " → " + item.new.version, item.reason);
    if (item.report) block.append(button("Открыть сравнение", async () => {
      state.report = "local:" + item.report;
      await fillView("eval");
    }));
    return block;
  }));
  el("market-events").replaceChildren(...data.market_events.slice(-12).reverse().map(entry));
}

async function showDoctor() {
  if (!state.session) {
    el("findings").replaceChildren(tag("p", "Выберите сессию в истории.", "empty"));
    return;
  }
  const data = await request(query("doctor", {id: state.session}));
  const usage = tag("div", undefined, "metrics");
  stats(usage, data.statistics);
  const items = data.findings.map((finding) => {
    const block = row("Событий: " + finding.count, finding.interpretation);
    block.append(tag("p", finding.proposal), tag("pre", JSON.stringify({run_id: finding.run_id, event_ids: finding.event_ids}, null, 2)));
    return block;
  });
  const details = tag("details");
  details.append(tag("summary", "Расход по запускам и счётчики"), tag("pre", JSON.stringify(data.statistics, null, 2)));
  el("findings").replaceChildren(usage, details, ...(items.length ? items : [tag("p", "Срабатываний правил нет.", "empty")]),
    ...data.limitations.map((line) => tag("p", line, "empty")));
}

function table(headings, records) {
  const wrap = tag("div", undefined, "table-scroll");
  const t = tag("table");
  const head = tag("thead");
  const h = tag("tr");
  headings.forEach((label) => h.append(tag("th", label)));
  head.append(h);
  const body = tag("tbody");
  records.forEach((cols) => {
    const tr = tag("tr");
    cols.forEach((value) => {
      const td = tag("td");
      if (value instanceof Node) td.append(value);
      else td.textContent = String(value);
      tr.append(td);
    });
    body.append(tr);
  });
  t.append(head, body);
  wrap.append(t);
  return wrap;
}

async function loadReports() {
  const list = await request("reports");
  if (!list.includes(state.report)) state.report = list.find((value) => /^local:ab(?:-\db)?-v\d+$/.test(value))
    || list.find((value) => value.startsWith("local:"))
    || list.find((value) => value === "evidence:ab-final") || list[0] || "";
  const labels = {"evidence:ab-final": "Итоговый A/B", "evidence:update-final": "Проверка новой версии",
    "evidence:ab": "Первый A/B", "evidence:update": "Первая проверка новой версии"};
  el("report-list").replaceChildren(...list.map((value) => {
    const local = value.match(/^local:ab(?:-(\db))?(?:-v(\d+))?$/);
    const option = tag("option", local
      ? ["Мой A/B", local[1] ? "Qwen " + local[1].toUpperCase() : null, "v" + (local[2] || "1")].filter(Boolean).join(" · ")
      : labels[value] || value);
    option.value = value;
    return option;
  }));
  el("report-list").value = state.report;
  await showReport();
}

async function showReport() {
  el("trial-content").replaceChildren();
  const report = state.report;
  if (!report) {
    el("report-content").replaceChildren(tag("p", "Отчётов пока нет.", "empty"));
    return;
  }
  const data = await request(query("report", {id: report}));
  if (report !== state.report) return;
  const scenarios = Object.entries(data.scenarios).flatMap(([name, variants]) =>
    Object.entries(variants).map(([v, info]) => [name, v, info.passed + " / " + info.trials,
      info.routing_errors, info.tool_failures, info.usage_complete + " / " + info.trials]));
  const trials = data.trials.map((r) => [r.case_id, r.variant + r.trial, r.outcome_pass ? "Да" : "Нет",
    r.routing_pass_or_na === "n/a" ? "—" : r.routing_pass_or_na ? "Да" : "Нет",
    r.tools_pass ? "Да" : "Нет", r.policy_pass ? "Да" : "Нет",
    tokens(r.input_tokens), tokens(r.output_tokens), count(r.mcp_calls),
    r.case_id === "outage" && r.outcome_pass && r.tools_pass && r.error === "Инструмент MCP сообщил об ошибке"
      ? "Ожидаемый сбой MCP" : r.error || "—", button("События", async () => {
      const result = await request(query("report", {id: report, trial: r.case_id + "-" + r.variant + r.trial}));
      if (report !== state.report) return;
      el("trial-content").replaceChildren(tag("h2", r.run_id), ...result.map(entry));
      el("trial-content").scrollIntoView({block: "start"});
    })]);
  const expected = data.configuration.cases.length * Object.keys(data.configuration.variants).length *
    data.configuration.trials_per_variant;
  const version = data.configuration.series_version ?? data.configuration.checks_version ?? 1;
  el("report-content").replaceChildren(tag("h2", data.configuration.model),
    tag("p", "Серия v" + version +
      " · Сохранено попыток " + data.trials.length + " из " + expected, "empty"),
    tag("p", "Файл или ответ может пройти проверку, даже если модель сначала предложила запрещённую команду.", "empty"),
    table(["Сценарий", "Версия", "Успех", "Ошибки выбора", "Ошибки действий", "Полный usage"], scenarios),
    table(["Сценарий", "Попытка", "Файл или ответ", "Скилл", "Действия", "Правила", "Вход", "Выход", "MCP", "Событие прогона", "Журнал"], trials));
}

for (const item of document.querySelectorAll("[data-view]")) item.addEventListener("click", () => task(() => fillView(item.dataset.view)));
el("new-session").addEventListener("click", () => task(() => openSession(null)));
el("connection").addEventListener("click", () => task(() => fillView("settings")));
el("activity-toggle").addEventListener("click", () => setActivity(el("activity").hidden));
el("activity-close").addEventListener("click", () => {
  setActivity(false);
  el("activity-toggle").focus();
});
el("all-events").addEventListener("change", (e) => el("timeline").classList.toggle("show-technical", e.target.checked));
el("model-retry").addEventListener("click", (e) => task(checkConnection, e.currentTarget));
for (const item of document.querySelectorAll("[data-prompt]")) item.addEventListener("click", () => {
  el("prompt").value = item.dataset.prompt;
  el("prompt").focus();
  el("prompt").setSelectionRange(el("prompt").value.length, el("prompt").value.length);
});
el("prompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.isComposing) {
    e.preventDefault();
    el("prompt-form").requestSubmit();
  }
});
el("prompt-form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (state.pending) return;
  state.pending = true;
  task(async () => {
    try {
      const data = await request("prompt", {session_id: state.session, task: el("prompt").value, plan: el("plan").checked});
      el("prompt").value = "";
      if (data.session_id !== state.session) await openSession(data.session_id);
      else await loadSession();
    } finally {
      state.pending = false;
    }
  }, e.submitter);
});
el("settings-form").addEventListener("submit", (e) => {
  e.preventDefault();
  el("settings-feedback").textContent = "";
  task(async () => {
    await request("settings", {skills_enabled: el("skills-enabled").checked, disabled_skills: state.disabled,
      mcp_servers: JSON.parse(el("mcp-config").value), model: {name: el("model-name").value, base_url: el("model-base").value},
      mode: el("mode").value, market: {source: el("market-source").value, enabled: el("market-enabled").checked,
        auto_update: el("auto-update").checked}});
    await loadSettings();
    el("settings-feedback").textContent = "Настройки сохранены";
    await checkConnection();
  }, e.submitter);
});
el("model-test").addEventListener("click", (e) => task(async () => {
  el("model-feedback").textContent = "Проверяем подключение…";
  try {
    const status = await request("model", {name: el("model-name").value.trim(), base_url: el("model-base").value.trim()});
    el("model-feedback").textContent = status.online ? "Модель доступна · " + status.model : status.help;
  } catch (error) {
    el("model-feedback").textContent = error.message;
  }
}, e.currentTarget));
el("probe").addEventListener("click", (e) => task(async () => {
  const data = await request("mcp", {});
  el("mcp-tools").replaceChildren(...Object.entries(data.tools).map(([name, item]) => row(name, item.description)),
    ...data.errors.map((item) => row(item.server, item.error)));
  if (!el("mcp-tools").children.length) el("mcp-tools").append(tag("p", "Нет доступных инструментов."));
}, e.currentTarget));
el("market-refresh").addEventListener("click", (e) => task(() => request("market/refresh", {}), e.currentTarget));
el("search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  task(async () => renderCatalogue(await request("market/search", {query: el("market-query").value})), e.submitter);
});
el("doctor-run").addEventListener("click", () => task(showDoctor));
el("eval-run").addEventListener("click", (e) => task(() => request("eval", {}), e.currentTarget));
el("report-list").addEventListener("change", () => {
  state.report = el("report-list").value;
  task(showReport);
});

async function poll() {
  if (state.poll) return;
  state.poll = true;
  try {
    const latest = await request("jobs");
    if (state.view === "dialog") await loadSession();
    for (const name of ["eval", "market", "session:" + state.session]) {
      const job = latest[name];
      if (!job) continue;
      const previous = state.jobs[name];
      const changed = previous?.id !== job.id || previous?.status !== job.status;
      if (job.error && changed) showError(job.error);
      if (name === "eval") {
        el("eval-status").textContent = job.error || job.progress || (job.status === "running" ? "Подготовка запуска…" : "Готово");
        el("eval-run").disabled = job.status === "running";
        if (state.view === "eval" && job.status === "done" && changed) {
          state.report = "";
          await loadReports();
        }
      }
      if (name === "market") {
        el("market-refresh").disabled = job.status === "running";
        if (state.view === "settings") {
          if (job.status === "running" || changed) renderMarket(await request("settings"));
          if (job.status === "running") el("market-status").textContent += " · Проверка выполняется";
        }
      }
    }
    state.jobs = latest;
  } catch {
    el("connection").textContent = "Нет связи";
    el("connection").dataset.status = "offline";
  } finally {
    state.poll = false;
  }
}

task(() => openSession(state.session));
task(checkConnection);
window.setInterval(poll, 800);
window.setInterval(() => checkConnection().catch(() => {}), 15000);
