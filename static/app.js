/* Swing dashboard page: settings, scanner, backtest, ETF strategies and the TANMOY chart. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const nf0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
  const nf2 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const FIELDS = ["universe", "custom", "source", "csv_dir", "years", "timeframes", "capital", "risk_pct", "max_pos_pct",
    "min_turnover_cr", "min_turnover_etf_cr", "ignore_market"];
  const SAVE = "swing-dash-settings";
  let META = null, SCAN = [], TRADES = [], STATS = [], CATALOG = {};

  // ---------- CSV downloads made in the browser (works the same on the PC and on the website)
  function saveCsv(rows, name) {
    if (!rows || !rows.length) return;
    const cols = Object.keys(rows[0]).filter((k) => k !== "__i" && k !== "info");
    const cell = (v) => { v = v == null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v); return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
    const text = [cols.join(",")].concat(rows.map((r) => cols.map((c) => cell(r[c])).join(","))).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    a.download = `${name}_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a); a.click(); a.parentNode.removeChild(a);
  }
  let ETF_TRADES = [], ETF_NAME = "";

  // ---------- theme
  const setTheme = (t) => { document.documentElement.dataset.theme = t; localStorage.setItem("swing-theme", t); };
  setTheme(localStorage.getItem("swing-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  $("#theme").onclick = () => { setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); CHARTS.forEach((c) => c.ch.draw()); };

  // ---------- tabs
  $$(".tab").forEach((b) => b.onclick = () => {
    $$(".tab").forEach((x) => x.classList.toggle("on", x === b));
    $$(".pane").forEach((p) => p.classList.toggle("on", p.id === "tab-" + b.dataset.tab));
    requestAnimationFrame(() => CHARTS.forEach((c) => c.ch.draw()));
  });

  // ---------- log
  const logEl = $("#log");
  const log = (m) => { logEl.textContent += m + "\n"; logEl.scrollTop = logEl.scrollHeight; };

  // ---------- settings
  function readSettings() {
    const o = {};
    for (const f of FIELDS) { const el = $("#" + f); o[f] = el.type === "checkbox" ? el.checked : el.type === "number" ? +el.value : el.value; }
    o.setups = $$("#setupList input:checked").map((x) => x.value);
    o.refresh = $("#refresh").checked;
    return o;
  }
  function saveSettings() { const o = readSettings(); delete o.refresh; localStorage.setItem(SAVE, JSON.stringify(o)); }
  function applySettings(o) {
    for (const f of FIELDS) { const el = $("#" + f); if (o[f] === undefined) continue; el.type === "checkbox" ? (el.checked = !!o[f]) : (el.value = o[f]); }
    if (o.setups) $$("#setupList input").forEach((x) => x.checked = o.setups.includes(x.value));
    $("#customWrap").hidden = $("#universe").value !== "custom";
    $("#csvWrap").hidden = $("#source").value !== "csv";
  }

  async function init() {
    META = await (await fetch("/api/meta")).json();
    const groups = [];
    META.universes.forEach((u) => { let g = groups.find((x) => x.name === u.group); if (!g) groups.push(g = { name: u.group, items: [] }); g.items.push(u); });
    $("#universe").innerHTML = groups.map((g) => `<optgroup label="${esc(g.name)}">${g.items.map((u) => `<option value="${esc(u.id)}">${esc(u.label)}</option>`).join("")}</optgroup>`).join("");
    const fb = META.firebase || {};
    $("#fbNote").innerHTML = fb.enabled ? `Prices and the day's scan are kept in Firebase (project <b>${esc(fb.project)}</b>), so the same day opens without downloading again.`
      : fb.problem ? `<span class="neg">Firebase is set up but not working: ${esc(fb.problem)}</span>`
      : (META.hosted ? "Firebase is not set up, so each visit downloads prices again. See the README to keep them in Firebase." : "");
    $("#setupList").innerHTML = META.catalog.map((c) => { CATALOG[c.id] = c; return `<label><input type="checkbox" value="${c.id}" data-kind="${c.kind}" checked>${esc(c.name)} <span class="kind">${c.kind === "pattern" ? "pattern" : c.id.toUpperCase()}${c.weekly_only ? ", weekly only" : ""}</span></label>`; }).join("");
    $("#cSetup").innerHTML += META.catalog.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
    $("#etfStrat").innerHTML = Object.entries(META.etf_strategies).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    if (META.hosted) {
      $("#source").innerHTML = '<option value="upstox">Upstox (free, no login)</option>';
      const n = document.createElement("p"); n.className = "muted small";
      n.textContent = `Website version: prices come from Upstox, a big list like Nifty 500 runs in batches of ${META.batch_size || META.max_symbols} (a few minutes)${(META.firebase || {}).enabled ? "" : ", and nothing is kept between visits (downloads go to your browser)"}. For your own CSV files, run it on your PC.`;
      $(".settings .grid").before(n);
    }
    applySettings(META.defaults);
    try { applySettings(JSON.parse(localStorage.getItem(SAVE) || "{}")); } catch (e) { /* ignore */ }
    if (META.hosted) { $("#source").value = "upstox"; $("#csvWrap").hidden = true; }
    $$(".settings input, .settings select, .settings textarea").forEach((el) => el.addEventListener("change", () => {
      $("#customWrap").hidden = $("#universe").value !== "custom"; $("#csvWrap").hidden = $("#source").value !== "csv"; saveSettings();
    }));
    $("#universe").addEventListener("change", () => loadSavedScan(false));
    loadSavedScan(true);
    $$("[data-sel]").forEach((b) => b.onclick = () => { const k = b.dataset.sel; $$("#setupList input").forEach((x) => x.checked = k === "all" || x.dataset.kind === k); saveSettings(); });
  }

  // ---------- jobs
  // One request to the server. On the PC it starts a job and the page polls it; the website answers at once.
  async function callJob(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const text = await r.text();
    let first;
    try { first = JSON.parse(text); } catch (e) { throw new Error(`the server answered ${r.status} ${r.statusText || ""}`.trim() + (r.status === 504 ? " (it took longer than the 5-minute limit)" : "")); }
    if (!r.ok) throw new Error(first.detail || `the server answered ${r.status}`);
    if (first.done) { (first.log || []).forEach(log); if (first.error) throw new Error(first.error); return first.result; }
    const job = first.job;
    let since = 0;
    for (;;) {
      await new Promise((res) => setTimeout(res, 700));
      const j = await (await fetch(`/api/job/${job}?since=${since}`)).json();
      j.log.forEach(log); since = j.next;
      if (j.done) { if (j.error) throw new Error(j.error); return j.result; }
    }
  }

  // The website takes a limited number of symbols per request, so a bigger list (like Nifty 500) is sent in
  // batches, one after another. A batch that fails is tried once more; if it fails again its symbols are listed
  // as failed and the other batches still run. merge() joins the results of the batches into one.
  const fmtTime = (ms) => { const s = Math.round(ms / 1000); return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`; };
  async function runBatches(url, body, btn, verb, merge) {
    const r = await fetch("/api/universe", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ universe: body.universe, custom: body.custom }) });
    const u = await r.json().catch(() => ({}));
    if (!r.ok || !u.symbols) throw new Error(u.detail || `could not get the list of symbols (${r.status})`);
    const all = u.symbols, n = Math.max(1, Math.min(META.batch_size || 100, META.max_symbols || 100));
    if (all.length <= n) return merge([await callJob(url, Object.assign({}, body, { symbols: all }))], []);
    const parts = [];
    for (let i = 0; i < all.length; i += n) parts.push(all.slice(i, i + n));
    log(`${all.length} symbols, so the website runs them in ${parts.length} batches of up to ${n}.`);
    const b = Object.assign({}, body), results = [], failed = [], t0 = Date.now();
    let marketDone = false;
    for (let k = 0; k < parts.length; k++) {
      const label = `${k * n + 1}–${k * n + parts[k].length} of ${all.length}`;
      btn.textContent = `${verb} ${label} ...`; log(`${verb} ${label} ...`);
      let res = null;
      for (let attempt = 1; attempt <= 2 && !res; attempt++) {
        try { res = await callJob(url, Object.assign({}, b, { symbols: parts[k] })); }
        catch (e) { log(`  Batch ${label} failed: ${e.message}.` + (attempt === 1 ? " Trying it once more ..." : " Skipping it.")); }
      }
      if (!res) { failed.push(...parts[k]); continue; }
      results.push(res);
      if (!marketDone) {   // the market rule is decided by the first batch that runs, and kept for the others
        marketDone = true;
        if (!res.market_ok && !b.ignore_market) { b.ignore_market = true; log("  NIFTYBEES could not be loaded, so the market rule is off for every batch."); }
      }
    }
    log(`Finished ${parts.length} batches in ${fmtTime(Date.now() - t0)}.` + (failed.length ? ` ${failed.length} symbols failed: ${failed.join(", ")}` : ""));
    if (!results.length) throw new Error("every batch failed");
    return merge(results, failed);
  }

  async function runJob(url, body, btn, batch) {
    btn.disabled = true; const label = btn.textContent; btn.textContent = "Working ...";
    $(".logbox").open = true; log(`--- ${new Date().toLocaleTimeString()} ${label}`);
    try {
      if (batch && META.hosted) return await runBatches(url, body, btn, batch.verb, batch.merge);
      return await callJob(url, body);
    } catch (e) { log("Error: " + e.message); alert("Something went wrong: " + e.message + "\nSee the log at the bottom."); return null; }
    finally { btn.disabled = false; btn.textContent = label; }
  }

  const firstMarket = (results) => (results.find((x) => x.market_ok) || {}).market_ok || null;
  function mergeScans(results, failed) {
    if (results.length === 1 && !failed.length) return results[0];
    return {
      rows: results.flatMap((x) => x.rows || []), symbols: results.reduce((a, x) => a + (x.symbols || 0), 0),
      last_bar: results.map((x) => x.last_bar).filter(Boolean).sort().pop() || null, market_ok: firstMarket(results), failed,
    };
  }
  // The results table of a backtest, worked out again from the trades of all batches (same sums as the server).
  function statsFromTrades(trades) {
    const order = {}; (META.catalog || []).forEach((c, i) => order[c.id] = i);
    const groups = new Map();
    for (const t of trades) { const k = t.setup + "|" + t.timeframe; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(t); }
    const r1 = (v) => Math.round(v * 10) / 10, r2 = (v) => Math.round(v * 100) / 100;
    const out = [];
    for (const g of groups.values()) {
      const t0 = g[0], closed = g.filter((t) => t.status === "closed"), open = g.length - closed.length;
      const row = { setup: t0.setup, setup_name: t0.setup_name, timeframe: t0.timeframe };
      if (!closed.length) Object.assign(row, { trades: 0, win_rate: null, avg_R: null, total_R: 0, profit_factor: null, max_dd_R: 0, avg_bars: null, open });
      else {
        const r = closed.map((t) => t.R || 0), sum = r.reduce((a, v) => a + v, 0);
        const pos = r.filter((v) => v > 0).reduce((a, v) => a + v, 0), neg = -r.filter((v) => v < 0).reduce((a, v) => a + v, 0);
        let eq = 0, peak = 0, dd = 0;
        closed.slice().sort((a, b) => String(a.exit_date).localeCompare(String(b.exit_date))).forEach((t) => { eq += t.R || 0; peak = Math.max(peak, eq); dd = Math.max(dd, peak - eq); });
        Object.assign(row, { trades: closed.length, win_rate: r1(100 * r.filter((v) => v > 0).length / r.length), avg_R: r2(sum / r.length), total_R: r1(sum),
          profit_factor: neg > 0 ? r2(pos / neg) : null, max_dd_R: r1(dd), avg_bars: r1(closed.reduce((a, t) => a + (t.bars || 0), 0) / closed.length), open });
      }
      row.symbols_traded = new Set(g.map((t) => t.symbol)).size;
      out.push(row);
    }
    const key = (s) => { const base = s.setup.replace(/_trail$/, ""); return (order[base] ?? 999) * 2 + (s.setup.endsWith("_trail") ? 1 : 0); };
    return out.sort((a, b) => key(a) - key(b) || a.timeframe.localeCompare(b.timeframe));
  }
  function mergeBacktests(results, failed) {
    if (results.length === 1 && !failed.length) return results[0];
    const trades = results.flatMap((x) => x.trades || []);
    return { trades, stats: statsFromTrades(trades), symbols: results.reduce((a, x) => a + (x.symbols || 0), 0), failed };
  }

  // ---------- tables
  function table(el, rows, cols, onClick, sortState = {}) {
    const render = () => {
      let rs = rows.slice();
      if (sortState.k) rs.sort((a, b) => { const x = a[sortState.k], y = b[sortState.k]; const c = (x ?? -1e18) > (y ?? -1e18) ? 1 : (x ?? -1e18) < (y ?? -1e18) ? -1 : 0; return sortState.d * c; });
      el.innerHTML = `<thead><tr>${cols.map((c) => `<th class="${c.t ? "t" : ""}" data-k="${c.k}">${esc(c.h)}${sortState.k === c.k ? (sortState.d > 0 ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead>` +
        `<tbody>${rs.map((r) => `<tr data-i="${r.__i}">${cols.map((c) => `<td class="${c.t ? "t" : ""} ${c.cls ? c.cls(r) : ""}">${c.f ? c.f(r[c.k], r) : esc(r[c.k] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody>`;
      $$("th", el).forEach((th) => th.onclick = () => { const k = th.dataset.k; sortState.d = sortState.k === k ? -sortState.d : -1; sortState.k = k; render(); });
      $$("tbody tr", el).forEach((tr) => tr.onclick = () => { $$("tr.sel", el).forEach((x) => x.classList.remove("sel")); tr.classList.add("sel"); onClick && onClick(+tr.dataset.i); });
    };
    render();
  }
  const num = (v) => v == null ? "" : nf2.format(v);
  const int = (v) => v == null ? "" : nf0.format(v);
  const sgn = (v) => v == null ? "" : `<span class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : ""}${nf2.format(v)}</span>`;
  const stTag = (s) => `<span class="st ${s === "BUY NEXT OPEN" ? "st-open" : s === "BUY ABOVE" ? "st-above" : "st-watch"}">${esc(s)}</span>`;

  // ---------- scanner
  function drawScan() {
    const fs = $("#fStatus").value, ft = $("#fTf").value, tx = $("#fText").value.trim().toUpperCase();
    const rows = SCAN.filter((r) => (!fs || r.status === fs) && (!ft || r.timeframe === ft) && (!tx || r.symbol.includes(tx) || (r.setup_name || "").toUpperCase().includes(tx)));
    table($("#scanTable"), rows, [
      { k: "symbol", h: "Symbol", t: 1, f: (v) => `<b>${esc(v)}</b>` }, { k: "timeframe", h: "TF", t: 1 },
      { k: "setup_name", h: "Setup", t: 1 }, { k: "status", h: "Status", t: 1, f: stTag },
      { k: "signal_date", h: "Signal", t: 1 }, { k: "close", h: "Close", f: num }, { k: "entry", h: "Entry", f: num },
      { k: "stop", h: "Stop", f: num }, { k: "target", h: "Target", f: num }, { k: "risk_pct", h: "Risk %", f: num },
      { k: "reward_R", h: "R:R", f: num }, { k: "qty", h: "Qty", f: int }, { k: "position_value", h: "Value ₹", f: int },
      { k: "note", h: "Note", t: 1 },
    ], (i) => openScanRow(i));
    $("#scanEmpty").textContent = SCAN.length ? (rows.length ? "" : "No rows match the filters.") : "No signals on the latest bars. Try more stocks, the other timeframe, or untick the market rule to see what would show.";
  }
  ["#fStatus", "#fTf", "#fText"].forEach((s) => $(s).addEventListener("input", drawScan));

  function showScan(res, savedNote) {
    SCAN = (res.rows || []).map((r, i) => Object.assign(r, { __i: i }));
    const m = res.market_ok;
    $("#mkt").innerHTML = (savedNote ? `<b>${esc(savedNote)}</b> ` : "") + `${res.symbols} symbols, last bar ${esc(res.last_bar || "?")}. ` + (res.failed && res.failed.length ? `<b class="neg">${res.failed.length} symbols failed</b> (listed in the log). ` : "") + (m ? `Market: NIFTYBEES ${nf2.format(m.close)} is <b class="${m.ok ? "pos" : "neg"}">${m.ok ? "above" : "below"}</b> its 50 SMA (${nf2.format(m.sma50)}).` : "");
    $("#dlScan").hidden = !SCAN.length; $("#scanFilters").hidden = !SCAN.length;
    drawScan();
    if (SCAN.length) openScanRow(0);
  }

  // The day's scan of each stock list is saved (in Firebase if it is set up, else on the computer running the
  // server). Opening the page, or picking a list, shows it again while there are no newer end-of-day prices.
  const HINT = $("#scanEmpty").textContent;
  async function loadSavedScan(quiet) {
    const s = readSettings();
    try {
      const r = await fetch("/api/saved_scan/get", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ universe: s.universe, custom: s.custom }) });
      const j = await r.json();
      if (!j.found || !j.current) { if (!quiet) { SCAN = []; $("#mkt").textContent = ""; $("#dlScan").hidden = true; $("#scanFilters").hidden = true; $("#scanTable").innerHTML = ""; $("#scanEmpty").textContent = HINT; } return; }
      const t = new Date(j.saved_at);
      const note = `Today's saved scan from ${t.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}${j.where === "firebase" ? " (Firebase)" : ""}. Press Run scanner to scan again.`;
      log(note);
      showScan(j.result, note);
    } catch (e) { /* no saved scan */ }
  }

  $("#runScan").onclick = async () => {
    const s = readSettings();
    const res = await runJob("/api/scan", s, $("#runScan"), { verb: "Scanning", merge: mergeScans });
    if (!res) return;
    showScan(res);
    fetch("/api/saved_scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ universe: s.universe, custom: s.custom, result: res }) })
      .then((r) => r.json()).then((j) => j.saved && log(j.saved === "firebase" ? "Scan saved in Firebase for the rest of the day." : "Scan saved on this computer for the rest of the day.")).catch(() => {});
  };

  // ---------- charts
  const CHARTS = new Map();
  function makeChart(host) {
    if (CHARTS.has(host.id)) return CHARTS.get(host.id);
    host.appendChild($("#chartTpl").content.cloneNode(true));
    const wrap = $(".tc-wrap", host), canvas = $(".tc-canvas", host), bar = $(".draw-side", host);
    const ch = new window.TanmoyChart(canvas, { readout: $(".tc-readout", host), simple: true, bases: false });
    if (window.TCDraw) ch.drawLayer = new window.TCDraw.Layer(ch, bar, { float: $(".draw-float", host), status: $(".draw-status", host) });
    new ResizeObserver(() => wrap.style.setProperty("--tc-draw-w", bar.offsetWidth + "px")).observe(bar);
    $$("[data-act]", host).forEach((b) => b.onclick = () => {
      const a = b.dataset.act;
      if (a === "zin") ch.zoom(0.8); else if (a === "zout") ch.zoom(1.25); else if (a === "reset") ch.reset(); else if (a === "log") ch.setLog(!ch.log);
    });
    const o = { ch, host };
    CHARTS.set(host.id, o);
    return o;
  }
  async function showChart(host, q, title, sub) {
    const s = readSettings();
    const body = Object.assign({ source: s.source, csv_dir: s.csv_dir, years: s.years }, q);
    if (body.trades) body.trades = TRADES.filter((t) => t.symbol === q.symbol); else delete body.trades;
    const r = await fetch("/api/chart", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) { const m = "Chart: " + ((await r.json().catch(() => ({}))).detail || r.status); log(m); alert(m); return; }
    const data = await r.json();
    const o = makeChart(host);
    $(".c-title", host).textContent = title; $(".c-sub", host).textContent = sub || "";
    o.ch.setData(data);
  }
  function openScanRow(i) {
    const r = SCAN[i]; if (!r) return;
    showChart($("#scanChartHost"), { symbol: r.symbol, tf: r.timeframe, setup: r.setup, level: r },
      `${r.symbol} · ${r.timeframe}`, `${r.setup_name}: ${r.status}, entry ${num(r.entry)}, stop ${num(r.stop)}${r.target != null ? ", target " + num(r.target) : ""}`);
  }
  $("#cGo").onclick = () => {
    const sym = $("#cSym").value.trim().toUpperCase(); if (!sym) return;
    showChart($("#mainChartHost"), { symbol: sym, tf: $("#cTf").value, setup: $("#cSetup").value, trades: $("#cTrades").checked ? 1 : 0 }, `${sym} · ${$("#cTf").value}`,
      $("#cSetup").value ? CATALOG[$("#cSetup").value].name : "");
  };
  $("#cSym").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#cGo").click(); });

  // ---------- backtest
  function drawTrades() {
    const st = $("#fBtSetup").value, tx = $("#fBtText").value.trim().toUpperCase();
    const rows = TRADES.filter((r) => (!st || r.setup + "|" + r.timeframe === st) && (!tx || r.symbol.includes(tx))).slice(0, 3000);
    table($("#tradeTable"), rows, [
      { k: "symbol", h: "Symbol", t: 1, f: (v) => `<b>${esc(v)}</b>` }, { k: "timeframe", h: "TF", t: 1 }, { k: "setup_name", h: "Setup", t: 1 },
      { k: "entry_date", h: "Entry date", t: 1 }, { k: "entry", h: "Entry", f: num }, { k: "stop", h: "Stop", f: num },
      { k: "exit_date", h: "Exit date", t: 1 }, { k: "exit", h: "Exit", f: num }, { k: "R", h: "R", f: sgn },
      { k: "bars", h: "Bars", f: int }, { k: "reason", h: "Exit reason", t: 1 }, { k: "status", h: "Status", t: 1 },
    ], (i) => {
      const t = TRADES[i];
      $$(".tab").find((b) => b.dataset.tab === "chart").click();
      $("#cSym").value = t.symbol; $("#cTf").value = t.timeframe; $("#cSetup").value = t.setup.replace("_trail", ""); $("#cTrades").checked = true;
      showChart($("#mainChartHost"), { symbol: t.symbol, tf: t.timeframe, setup: t.setup, trades: 1 }, `${t.symbol} · ${t.timeframe}`, t.setup_name);
    });
  }
  ["#fBtSetup", "#fBtText"].forEach((s) => $(s).addEventListener("input", drawTrades));
  $("#runBt").onclick = async () => {
    const body = readSettings();
    body.pattern_exits = [$("#exTarget").checked && "target", $("#exTrail").checked && "trail"].filter(Boolean);
    const res = await runJob("/api/backtest", body, $("#runBt"), { verb: "Backtesting", merge: mergeBacktests });
    if (!res) return;
    STATS = res.stats; TRADES = res.trades.map((r, i) => Object.assign(r, { __i: i }));
    table($("#statTable"), STATS.map((r, i) => Object.assign(r, { __i: i })), [
      { k: "setup_name", h: "Setup", t: 1 }, { k: "timeframe", h: "TF", t: 1 }, { k: "trades", h: "Trades", f: int },
      { k: "win_rate", h: "Win %", f: num }, { k: "avg_R", h: "Avg R", f: sgn }, { k: "total_R", h: "Total R", f: sgn },
      { k: "profit_factor", h: "Profit factor", f: num }, { k: "max_dd_R", h: "Max drawdown R", f: num },
      { k: "avg_bars", h: "Avg bars held", f: num }, { k: "open", h: "Still open", f: int }, { k: "symbols_traded", h: "Symbols", f: int },
    ], (i) => { const s = STATS[i]; $("#fBtSetup").value = s.setup + "|" + s.timeframe; drawTrades(); });
    $("#fBtSetup").innerHTML = `<option value="">All</option>` + STATS.map((s) => `<option value="${s.setup}|${s.timeframe}">${esc(s.setup_name)} · ${s.timeframe}</option>`).join("");
    $("#tradesHead").hidden = $("#btFilters").hidden = !TRADES.length;
    $("#dlStats").hidden = $("#dlTrades").hidden = !TRADES.length;
    drawTrades();
  };

  // ---------- ETF strategies
  function drawCurve(eq) {
    const cv = $("#etfCurve"), ctx = cv.getContext("2d"), dpr = devicePixelRatio || 1, W = cv.clientWidth, H = 260;
    cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    const v = eq.v; if (!v.length) return;
    const lo = Math.min(...v), hi = Math.max(...v), css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    const X = (i) => 50 + (i / (v.length - 1 || 1)) * (W - 60), Y = (y) => 10 + (hi - y) / (hi - lo || 1) * (H - 30);
    ctx.font = "11px sans-serif"; ctx.fillStyle = css("--text-3"); ctx.strokeStyle = css("--border");
    for (let k = 0; k <= 4; k++) { const y = lo + (hi - lo) * k / 4; ctx.beginPath(); ctx.moveTo(50, Y(y)); ctx.lineTo(W - 10, Y(y)); ctx.stroke(); ctx.fillText(nf0.format(y / 1000) + "k", 2, Y(y) + 4); }
    ctx.fillText(eq.d[0], 50, H - 4); ctx.fillText(eq.d[eq.d.length - 1], W - 80, H - 4);
    ctx.strokeStyle = css("--blue") || "#2563EB"; ctx.lineWidth = 1.6; ctx.beginPath();
    v.forEach((y, i) => i ? ctx.lineTo(X(i), Y(y)) : ctx.moveTo(X(i), Y(y))); ctx.stroke();
  }
  $("#runEtf").onclick = async () => {
    const body = readSettings(); body.strategy = $("#etfStrat").value;
    const res = await runJob("/api/etf", body, $("#runEtf"));
    if (!res) return;
    const s = res.summary, L = { final_value: "Final value ₹", total_return_pct: "Total return %", cagr_pct: "CAGR %", max_drawdown_pct: "Max drawdown %",
      closed_trades: "Closed trades", open_positions: "Open positions", win_rate_pct: "Win rate %", avg_trade_pct: "Avg trade %", avg_days_held: "Avg days held",
      max_days_held: "Longest hold, days", worst_open_loss_pct: "Worst open loss %", start: "From", end: "To" };
    $("#etfSummary").innerHTML = s.error ? `<p>${esc(s.error)}</p>` : Object.entries(L).filter(([k]) => s[k] != null).map(([k, l]) => `<div class="kpi"><b>${typeof s[k] === "number" ? nf2.format(s[k]) : esc(s[k])}</b><span>${l}</span></div>`).join("") +
      (s.yearly_return_pct ? `<div class="kpi" style="grid-column:1/-1"><span>Return by year %</span><b style="font-size:.9rem">${Object.entries(s.yearly_return_pct).map(([y, v]) => `${y}: ${sgn(v)}`).join(" · ")}</b></div>` : "");
    drawCurve(res.equity);
    const tr = res.trades.map((r, i) => Object.assign(r, { __i: i }));
    const cols = tr.length ? Object.keys(tr[0]).filter((k) => k !== "__i").map((k) => ({ k, h: k.replace(/_/g, " "), t: typeof tr[0][k] === "string", f: typeof tr[0][k] === "number" ? num : null })) : [];
    table($("#etfTrades"), tr, cols, null);
    ETF_TRADES = tr; ETF_NAME = body.strategy; $("#dlEtf").hidden = !tr.length;
  };

  $("#dlScan").onclick = (e) => { e.preventDefault(); saveCsv(SCAN, "scan"); };
  $("#dlStats").onclick = (e) => { e.preventDefault(); saveCsv(STATS, "backtest_results"); };
  $("#dlTrades").onclick = (e) => { e.preventDefault(); saveCsv(TRADES, "backtest_trades"); };
  $("#dlEtf").onclick = (e) => { e.preventDefault(); saveCsv(ETF_TRADES, "etf_" + ETF_NAME); };

  init().catch((e) => log("Could not start: " + e.message));
})();
