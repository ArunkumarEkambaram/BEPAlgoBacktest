"use strict";
/* BEP Support Backtest — browser UI. No external libraries. */

const $ = (s) => document.querySelector(s);
const SVG = "http://www.w3.org/2000/svg";
const state = { run: null, sort: { key: null, dir: 1 }, selected: null };

const PARAM_LABELS = {
  require_green: "Signal candle must be green",
  from_above: "BEP tested from above only (ignore a cross up from below)",
  max_signal_gap: "Ignore if close > BEP + (pts)",
  entry_gap: "Enter at next open (or confirmation close) if within BEP + (pts)",
  pullback_threshold: "Else wait for BEP + (pts)",
  wait_candles: "Wait up to (candles after cross)",
  target_points: "Target (pts)",
  sl_buffer: "SL: candle close below BEP − (pts)",
  sl_candle_minutes: "SL candle",
  confirm_entry: "Confirmation entry (buy at next candle's close, only if it closes above BEP)",
  max_sl_points: "Max SL (pts from entry)",
  trail_trigger_points: "Trail to cost at + (pts)",
  trail_on_close: "Cost stop needs candle close",
  max_signal_range: "Ignore if signal candle range > (pts, 0 = off)",
  recheck_with_1min: "Re-check stop-vs-target candles with 1-min data",
  skip_after_max_sl: "After a Max SL hit, skip the next entry on that strike",
  max_trades_per_leg: "Max trades per strike side / day",
  max_trades_per_day: "No. of trades per day (0 = no limit)",
  one_position_at_a_time: "One position at a time (no new order while a trade is running)",
  first_signal_time: "First signal from (candle start)",
  last_signal_time: "No new signals after",
  square_off_time: "Square-off candle",
  lot_size: "Lot size",
  lots: "Lots per trade",
  max_profit_per_day: "Max profit per day, ₹ net (0 = off)",
  max_loss_per_day: "Max loss per day, ₹ net (0 = off)",
  square_off_on_day_limit: "Square off open trades when a daily limit is hit",
  brokerage_per_order: "Brokerage per order (₹)",
  stt_sell_pct: "STT on sell (%)",
  exchange_txn_pct: "Exchange txn charge (%)",
  sebi_fee_per_crore: "SEBI fee (₹ per crore)",
  stamp_duty_buy_pct: "Stamp duty on buy (%)",
  gst_pct: "GST (%)",
};
const PARAM_GROUPS = [
  ["Entry & exit rules", ["max_signal_gap", "max_signal_range", "require_green", "from_above", "confirm_entry", "entry_gap", "pullback_threshold", "wait_candles",
    "target_points", "sl_buffer", "sl_candle_minutes", "max_sl_points", "trail_trigger_points", "trail_on_close",
    "recheck_with_1min", "skip_after_max_sl"]],
  ["Session & daily risk", ["first_signal_time", "last_signal_time", "square_off_time", "max_trades_per_day", "max_trades_per_leg",
    "one_position_at_a_time", "max_profit_per_day", "max_loss_per_day", "square_off_on_day_limit", "lot_size", "lots"]],
  ["Trade charges", ["brokerage_per_order", "stt_sell_pct", "exchange_txn_pct", "sebi_fee_per_crore",
    "stamp_duty_buy_pct", "gst_pct"]],
];
const SELECTS = { sl_candle_minutes: [["5", "5 min"], ["3", "3 min (needs 1-min data)"]] };
const ENTRY_TYPES = { next_open: "next open", pullback: "pullback", confirm_close: "confirmation close" };
const REASONS = { target: "Target", sl_close: "SL (close < BEP−5)", max_sl: "Max SL", trail_sl: "Trail SL (cost)", eod: "EOD", day_limit: "Day limit square-off" };

/* ---------------- dom helpers ---------------- */
function el(tag, attrs = {}, text) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else n.setAttribute(k, v);
  }
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}
function svg(tag, attrs = {}, text) {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text !== undefined) n.textContent = String(text);
  return n;
}
const fmt = (v, d = 2) => (v === null || v === undefined || v === "" ? "–" : Number(v).toFixed(d));
const signed = (v, d = 2) => (v > 0 ? "+" : "") + fmt(v, d);
const inr = (v) => (v < 0 ? "−₹" : "₹") + Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 0 });
const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
function niceTicks(lo, hi, n = 5) {
  const span = hi - lo || 1;
  const step0 = span / n, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) || mag * 10;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}

/* ---------------- tooltip ---------------- */
const tip = $("#tip");
function showTip(evt, rows) {
  tip.replaceChildren();
  for (const [value, label] of rows) {
    const r = el("div");
    r.append(el("span", { class: "tv" }, value), document.createTextNode(" "), el("span", { class: "tl" }, label));
    tip.append(r);
  }
  tip.classList.remove("hidden");
  const pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  if (x + w > innerWidth - 8) x = evt.clientX - w - pad;
  if (y + h > innerHeight - 8) y = evt.clientY - h - pad;
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
const hideTip = () => tip.classList.add("hidden");

/* ---------------- init ---------------- */
async function init() {
  const d = await (await fetch("/api/defaults")).json();
  $("#csv_dir").value = d.csv_dir;
  $("#strike_range").value = d.strike_range;
  if (d.token_in_env) $("#token").placeholder = "using UPSTOX_ACCESS_TOKEN from server";
  const box = $("#params");
  const grouped = new Set(PARAM_GROUPS.flatMap(([, keys]) => keys));
  const groups = [...PARAM_GROUPS, ["Other", Object.keys(d.params).filter((k) => !grouped.has(k))]];
  for (const [title, keys] of groups) {
    const present = keys.filter((k) => k in d.params);
    if (!present.length) continue;
    box.append(el("h3", { class: "pgroup" }, title));
    for (const k of present) addParam(box, k, d.params[k]);
  }
  fillRuleText(d.params);
  updateSourceHint(d);
  $("#reset-btn").addEventListener("click", () => resetForm(d));
  document.querySelectorAll("input[name=source]").forEach((r) =>
    r.addEventListener("change", () => updateSourceHint(d)));
}

function resetForm(d) {
  document.querySelectorAll("#params [data-param]").forEach((i) => {
    const v = d.params[i.name];
    if (i.type === "checkbox") i.checked = v; else i.value = v;
  });
  $("#token").value = "";
  fillRuleText(d.params);
  $("#status").textContent = "Parameters reset to defaults; Upstox token cleared.";
}

function addParam(box, k, v) {
  {
    const lab = el("label", {}, PARAM_LABELS[k] || k);
    let inp;
    if (SELECTS[k]) {
      inp = el("select", { name: k });
      for (const [val, text] of SELECTS[k]) inp.append(el("option", { value: val }, text));
      inp.value = String(v);
    }
    else if (typeof v === "boolean") { inp = el("input", { type: "checkbox", name: k }); inp.checked = v; }
    else if (typeof v === "string") inp = el("input", { type: "time", name: k, value: v });
    else inp = el("input", { type: "number", name: k, value: v, step: "any" });
    inp.dataset.param = "1";
    lab.append(inp);
    box.append(lab);
  }
}

function fillRuleText(p) {
  document.querySelectorAll("[data-p]").forEach((s) => { s.textContent = p[s.dataset.p]; });
}

function updateSourceHint(d) {
  const src = document.querySelector("input[name=source]:checked").value;
  document.querySelectorAll("[data-src]").forEach((n) => n.classList.toggle("hidden", n.dataset.src !== src));
  $("#src-hint").textContent = src === "csv"
    ? `Leave the dates empty to run every day in the folder${d.csv_dates.length ? " (" + d.csv_dates.join(", ") + ")" : ""}. The bundled sample_data is synthetic, made-up prices.`
    : "Weekdays from From to To are run. Strikes are ATM ± N around the NIFTY 09:15 open. Expired contracts need Upstox's expired-instruments access.";
}

/* ---------------- run ---------------- */
$("#run-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, params = {};
  f.querySelectorAll("[data-param]").forEach((i) => { params[i.name] = i.type === "checkbox" ? i.checked : i.value; });
  const body = {
    source: f.source.value, csv_dir: f.csv_dir.value, token: f.token.value,
    from: f.from.value, to: f.to.value, strike_range: f.strike_range.value, params,
  };
  const btn = $("#run-btn"), st = $("#status");
  btn.disabled = true; st.className = ""; st.textContent = "Running backtest…";
  $("#results").style.opacity = 0.5;
  try {
    const res = await fetch("/api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || res.statusText);
    state.run = data; state.selected = null;
    fillRuleText(data.params);
    render();
    st.textContent = `Done: ${data.dates.length} date(s) requested, ${data.per_day.length} with data, ${data.trades.length} trade(s).`
      + (data.errors.length ? ` ${data.errors.length} warning(s), first: ${data.errors[0]}` : "");
    if (!data.per_day.length) st.className = "error";
  } catch (err) {
    st.className = "error"; st.textContent = "Error: " + err.message;
  } finally {
    btn.disabled = false; $("#results").style.opacity = 1;
  }
});

function render() {
  const r = state.run;
  $("#results").classList.remove("hidden");
  $("#leg-card").classList.add("hidden");
  $("#dl-trades").href = `/api/download/${r.run_id}/trades.csv`;
  $("#dl-events").href = `/api/download/${r.run_id}/events.csv`;
  renderTiles(r.summary);
  renderChips(r);
  drawEquity();
  renderDays(r.per_day);
  setupFilters(r);
  renderTrades();
  renderEvents();
  const ec = $("#err-card"), ul = $("#errors");
  ul.replaceChildren(...r.errors.map((e) => el("li", {}, e)));
  ec.classList.toggle("hidden", !r.errors.length);
}

/* ---------------- tiles & chips ---------------- */
function renderTiles(s) {
  const t = [
    ["Net P&L (after charges)", inr(s.net_pnl), cls(s.net_pnl), `gross ${inr(s.gross_pnl)} − charges ${inr(s.charges)}`],
    ["Total points", signed(s.total_points), cls(s.total_points), `${state.run.params.lots} lot(s) × ${state.run.params.lot_size}`],
    ["Trades", s.trades, "", `${s.wins} won · ${s.losses} lost · ${s.breakeven} flat (net)`],
    ["Win rate", fmt(s["win_rate_%"], 1) + "%", "", `${s.positive_days}/${s.days} days net positive`],
    ["Avg win / loss", `${inr(s.avg_win)} / ${inr(s.avg_loss)}`, "", `avg ${inr(s.avg_net_per_trade)} net per trade`],
    ["Profit factor", s.profit_factor === null ? "–" : fmt(s.profit_factor), "", "net wins ÷ net losses"],
    ["Max drawdown", inr(s.max_drawdown), "", "net, peak to trough"],
    ["Days stopped", `${s.days_stopped_max_profit} / ${s.days_stopped_max_loss}`, "", "by max profit / max loss"],
  ];
  $("#tiles").replaceChildren(...t.map(([k, v, c, sub]) => {
    const d = el("div", { class: "tile" });
    d.append(el("div", { class: "k" }, k), el("div", { class: "v " + c }, v), el("div", { class: "s" }, sub));
    return d;
  }));
}

function renderChips(r) {
  const box = $("#chips"); box.replaceChildren();
  const add = (label, obj, names = {}) => {
    const parts = Object.entries(obj).map(([k, v]) => `${names[k] || k} ${v}`);
    if (!parts.length) return;
    const c = el("span", { class: "chip" });
    c.append(el("b", {}, label + ": "), document.createTextNode(parts.join(" · ")));
    box.append(c);
  };
  add("Exits", r.summary.exit_reasons, REASONS);
  add("Entries", r.summary.entry_types, ENTRY_TYPES);
  if (r.summary.rechecked_1m) add("1-min re-check", { trades: r.summary.rechecked_1m });
  add("Signals", r.funnel, { signal: "signals", ignored_from_below: "ignored (crossed from below)", ignored_gap: "ignored (gap)", ignored_range: "ignored (candle range)", no_pullback: "no pullback", opened_below_sl: "opened below SL", not_confirmed: "not confirmed (closed ≤ BEP)", blocked: "blocked (open position or day stopped)", skipped_after_max_sl: "skipped after Max SL", entry: "entries" });
}

/* ---------------- equity line ---------------- */
function drawEquity() {
  const host = $("#equity"); host.replaceChildren();
  const pts = state.run.equity;
  if (!pts.length) { host.append(el("p", { class: "muted" }, "No trades.")); return; }
  const W = host.clientWidth, H = host.clientHeight, m = { l: 76, r: 16, t: 10, b: 28 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const data = [{ n: 0, cum: 0 }, ...pts];
  const lo = Math.min(0, ...data.map((d) => d.cum)), hi = Math.max(0, ...data.map((d) => d.cum));
  const ticks = niceTicks(lo, hi);
  const y0 = Math.min(lo, ticks[0]), y1 = Math.max(hi, ticks[ticks.length - 1]);
  const x = (n) => m.l + (n / pts.length) * iw;
  const y = (v) => m.t + ih - ((v - y0) / (y1 - y0 || 1)) * ih;
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Cumulative net P&L by trade" });
  for (const t of ticks) {
    s.append(svg("line", { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), stroke: t === 0 ? "var(--axis)" : "var(--grid)", "stroke-width": 1 }));
    s.append(svg("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end" }, inr(t)));
  }
  const xt = niceTicks(0, pts.length, Math.min(8, pts.length)).filter((v) => Number.isInteger(v));
  for (const t of xt) s.append(svg("text", { x: x(t), y: H - 8, "text-anchor": "middle" }, t));
  s.append(svg("text", { x: W - m.r, y: H - 8, "text-anchor": "end" }, "trade #"));
  // day boundaries
  pts.forEach((p, i) => {
    if (i && p.date !== pts[i - 1].date)
      s.append(svg("line", { x1: x(i + 0.5) - iw / pts.length / 2, x2: x(i + 0.5) - iw / pts.length / 2, y1: m.t, y2: m.t + ih, stroke: "var(--grid)", "stroke-dasharray": "3 3" }));
  });
  s.append(svg("path", { d: data.map((d, i) => `${i ? "L" : "M"}${x(d.n)},${y(d.cum)}`).join(""), fill: "none", stroke: "var(--series-1)", "stroke-width": 2, "stroke-linejoin": "round" }));
  const last = data[data.length - 1];
  s.append(svg("circle", { cx: x(last.n), cy: y(last.cum), r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2 }));
  // crosshair
  const cross = svg("line", { y1: m.t, y2: m.t + ih, stroke: "var(--axis)", visibility: "hidden" });
  const dot = svg("circle", { r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2, visibility: "hidden" });
  const hit = svg("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" });
  s.append(cross, dot, hit);
  hit.addEventListener("pointermove", (e) => {
    const r = s.getBoundingClientRect();
    const px = (e.clientX - r.left) * (W / r.width);
    const n = Math.max(1, Math.min(pts.length, Math.round(((px - m.l) / iw) * pts.length)));
    const p = pts[n - 1];
    cross.setAttribute("x1", x(n)); cross.setAttribute("x2", x(n)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x(n)); dot.setAttribute("cy", y(p.cum)); dot.setAttribute("visibility", "visible");
    showTip(e, [[inr(p.cum), "cumulative net"], [inr(p.net), `trade #${n} · ${p.label} net`], [signed(p.points) + " pts", "points"], [p.date, `exit ${p.time}`]]);
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); });
  host.append(s);
}

/* ---------------- tables ---------------- */
function table(node, cols, rows, onRow) {
  const thead = el("thead"), hr = el("tr");
  for (const c of cols) {
    const th = el("th", { class: c.left ? "l" : "" }, c.label + (state.sort.key === c.key && node.id === "trades" ? (state.sort.dir > 0 ? " ▲" : " ▼") : ""));
    if (node.id === "trades") th.addEventListener("click", () => {
      state.sort = { key: c.key, dir: state.sort.key === c.key ? -state.sort.dir : 1 };
      renderTrades();
    });
    hr.append(th);
  }
  thead.append(hr);
  const tbody = el("tbody");
  for (const r of rows) {
    const tr = el("tr");
    for (const c of cols) {
      const v = r[c.key];
      const td = el("td", { class: (c.left ? "l " : "") + (c.color ? cls(v) : "") }, c.f ? c.f(v, r) : v);
      tr.append(td);
    }
    if (onRow) { tr.addEventListener("click", () => onRow(r, tr)); if (state.selected === r) tr.classList.add("sel"); }
    tbody.append(tr);
  }
  node.replaceChildren(thead, tbody);
}

function renderDays(rows) {
  table($("#days"), [
    { key: "date", label: "Date", left: true },
    { key: "expiry", label: "Expiry", left: true },
    { key: "underlying_open", label: "NIFTY open", f: (v) => fmt(v) },
    { key: "strikes", label: "Strikes" },
    { key: "trades", label: "Trades" },
    { key: "wins", label: "Wins" },
    { key: "points", label: "Points", f: (v) => signed(v), color: true },
    { key: "gross_pnl", label: "Gross", f: (v) => inr(v), color: true },
    { key: "charges", label: "Charges", f: (v) => inr(v) },
    { key: "net_pnl", label: "Net P&L", f: (v) => inr(v), color: true },
    { key: "stopped", label: "Day stopped", left: true, f: (v) => (!v ? "–" : v.startsWith("max profit") ? "Max profit hit" : "Max loss hit") },
  ], rows);
}

function setupFilters(r) {
  const fill = (sel, vals, names = {}) => {
    const first = sel.options[0];
    sel.replaceChildren(first, ...vals.map((v) => { const o = el("option", { value: v }, names[v] || v); return o; }));
    sel.value = "";
  };
  fill($("#f-date"), [...new Set(r.trades.map((t) => t.date))]);
  fill($("#f-reason"), [...new Set(r.trades.map((t) => t.exit_reason))], REASONS);
  fill($("#f-kind"), [...new Set(r.events.map((e) => e.kind))]);
  $("#f-side").value = "";
}
["#f-date", "#f-side", "#f-reason"].forEach((s) => $(s).addEventListener("change", renderTrades));
$("#f-kind").addEventListener("change", renderEvents);

function renderTrades() {
  const d = $("#f-date").value, sd = $("#f-side").value, rs = $("#f-reason").value;
  let rows = state.run.trades.filter((t) => (!d || t.date === d) && (!sd || t.option_type === sd) && (!rs || t.exit_reason === rs));
  const { key, dir } = state.sort;
  if (key) rows = [...rows].sort((a, b) => (a[key] > b[key] ? dir : a[key] < b[key] ? -dir : 0));
  table($("#trades"), [
    { key: "date", label: "Date", left: true },
    { key: "strike", label: "Strike", f: (v, r) => `${v} ${r.option_type}`, left: true },
    { key: "bep", label: "BEP", f: (v) => fmt(v) },
    { key: "signal_time", label: "Signal", left: true, f: (v, r) => `${v} @ ${fmt(r.signal_close)}` },
    { key: "signal_range", label: "Sig range", f: (v) => fmt(v) },
    { key: "entry_type", label: "Entry type", left: true, f: (v) => ENTRY_TYPES[v] || v },
    { key: "entry_time", label: "Entry", left: true, f: (v, r) => `${v} @ ${fmt(r.entry_price)}` },
    { key: "initial_sl", label: "SL (close)", f: (v) => fmt(v) },
    { key: "hard_sl", label: "Max SL", f: (v) => fmt(v) },
    { key: "target", label: "Target", f: (v) => fmt(v) },
    { key: "exit_time", label: "Exit", left: true, f: (v, r) => `${v} @ ${fmt(r.exit_price)}` },
    { key: "exit_reason", label: "Reason", left: true, f: (v, r) => (REASONS[v] || v) + (r.trailed && v !== "trail_sl" ? " · trailed" : "") + (r.rechecked_1m ? " · 1-min" : "") },
    { key: "points", label: "Points", f: (v) => signed(v), color: true },
    { key: "gross_pnl", label: "Gross", f: (v) => inr(v), color: true },
    { key: "charges", label: "Charges", f: (v) => "₹" + fmt(v) },
    { key: "net_pnl", label: "Net P&L", f: (v) => inr(v), color: true },
  ], rows, (r, tr) => {
    state.selected = r;
    document.querySelectorAll("#trades tr.sel").forEach((n) => n.classList.remove("sel"));
    tr.classList.add("sel");
    openLeg(r.date, r.strike, r.option_type);
  });
}

function renderEvents() {
  const k = $("#f-kind").value;
  const rows = state.run.events.filter((e) => !k || e.kind === k);
  table($("#events"), [
    { key: "date", label: "Date", left: true },
    { key: "time", label: "Time", left: true },
    { key: "strike", label: "Leg", left: true, f: (v, r) => `${v} ${r.option_type}` },
    { key: "kind", label: "Event", left: true },
    { key: "detail", label: "Detail", left: true },
  ], rows.slice(0, 2000), (r) => openLeg(r.date, r.strike, r.option_type));
}

/* ---------------- leg candle chart ---------------- */
let legData = null;
async function openLeg(date, strike, opt) {
  const res = await fetch(`/api/candles/${state.run.run_id}?date=${date}&strike=${strike}&opt=${opt}`);
  if (!res.ok) return;
  legData = await res.json();
  legData.title = `${strike} ${opt} · ${date} · BEP ${fmt(legData.bep)}`;
  $("#leg-title").textContent = legData.title;
  $("#leg-card").classList.remove("hidden");
  drawLeg();
  table($("#leg-events"), [
    { key: "time", label: "Time", left: true },
    { key: "kind", label: "Event", left: true },
    { key: "detail", label: "Detail", left: true },
  ], legData.events);
  $("#leg-card").scrollIntoView({ behavior: "smooth", block: "start" });
}
$("#leg-close").addEventListener("click", () => $("#leg-card").classList.add("hidden"));

function drawLeg() {
  if (!legData) return;
  const host = $("#leg-chart"); host.replaceChildren();
  const { candles, bep, trades } = legData, p = state.run.params;
  if (!candles.length) { host.append(el("p", { class: "muted" }, "No candles.")); return; }
  const W = host.clientWidth, H = host.clientHeight, m = { l: 52, r: 120, t: 10, b: 28 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const levels = [bep, bep - p.sl_buffer, bep + p.pullback_threshold];
  trades.forEach((t) => levels.push(t.entry_price, t.target, t.hard_sl, t.exit_price));
  const lo = Math.min(...candles.map((c) => c.l), ...levels), hi = Math.max(...candles.map((c) => c.h), ...levels);
  const pad = (hi - lo) * 0.04 || 1;
  const y0 = lo - pad, y1 = hi + pad;
  const bw = iw / candles.length;
  const x = (i) => m.l + bw * (i + 0.5);
  const y = (v) => m.t + ih - ((v - y0) / (y1 - y0)) * ih;
  const idx = Object.fromEntries(candles.map((c, i) => [c.t, i]));
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": legData.title });

  for (const t of niceTicks(y0, y1, 6)) {
    s.append(svg("line", { x1: m.l, x2: m.l + iw, y1: y(t), y2: y(t), stroke: "var(--grid)" }));
    s.append(svg("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end" }, t));
  }
  candles.forEach((c, i) => {
    if (c.t.endsWith(":00") || c.t.endsWith(":30"))
      s.append(svg("text", { x: x(i), y: H - 8, "text-anchor": "middle" }, c.t));
  });

  // reference levels across the whole day
  const labels = [];
  const hline = (v, color, dash, label, x1 = m.l, x2 = m.l + iw) => {
    s.append(svg("line", { x1, x2, y1: y(v), y2: y(v), stroke: color, "stroke-width": dash === "solid" ? 2 : 1.5, "stroke-dasharray": dash === "solid" ? "" : dash }));
    labels.push({ y: y(v), text: `${label} ${fmt(v)}`, color });
  };
  hline(bep + p.pullback_threshold, "var(--text-secondary)", "2 3", "BEP+" + p.pullback_threshold);
  hline(bep, "var(--text-primary)", "6 4", "BEP");
  hline(bep - p.sl_buffer, "var(--critical)", "6 4", "SL close <");

  // candles
  const body = Math.max(1, Math.min(10, bw - 2));
  candles.forEach((c, i) => {
    const up = c.c >= c.o, col = up ? "var(--series-1)" : "var(--series-8)";
    s.append(svg("line", { x1: x(i), x2: x(i), y1: y(c.h), y2: y(c.l), stroke: col, "stroke-width": 1 }));
    const top = y(Math.max(c.o, c.c)), h = Math.max(1, Math.abs(y(c.o) - y(c.c)));
    s.append(svg("rect", { x: x(i) - body / 2, y: top, width: body, height: h, fill: col, rx: 1 }));
  });

  // trades: entry / target / max-SL segments, entry & exit markers
  trades.forEach((t, k) => {
    const a = x(idx[t.entry_time] ?? 0) - bw / 2, b = x(idx[t.exit_time] ?? candles.length - 1) + bw / 2;
    const n = trades.length > 1 ? ` #${k + 1}` : "";
    hline(t.entry_price, "var(--series-1)", "solid", "Entry" + n, a, b);
    hline(t.target, "var(--good)", "6 4", "Target" + n, a, b);
    hline(t.hard_sl, "var(--critical)", "2 3", "Max SL" + n, a, b);
    if (t.trailed) hline(t.entry_price + p.trail_trigger_points, "var(--good)", "2 3", "Trail at" + n, a, b);
    const ex = x(idx[t.entry_time] ?? 0), ey = y(t.entry_price);
    s.append(svg("path", { d: `M${ex - 6},${ey + 10} L${ex + 6},${ey + 10} L${ex},${ey + 2} Z`, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 1.5 }));
    const xx = x(idx[t.exit_time] ?? candles.length - 1), xy = y(t.exit_price);
    s.append(svg("circle", { cx: xx, cy: xy, r: 5, fill: t.points >= 0 ? "var(--good)" : "var(--critical)", stroke: "var(--surface-1)", "stroke-width": 2 }));
  });
  const sig = new Set(legData.events.filter((e) => e.kind === "signal" || e.kind === "ignored_gap" || e.kind === "ignored_from_below" || e.kind === "ignored_range" || e.kind === "skipped_after_max_sl").map((e) => e.time));
  candles.forEach((c, i) => { if (sig.has(c.t)) s.append(svg("text", { x: x(i), y: y(c.l) + 14, "text-anchor": "middle", class: "lbl" }, "▲")); });

  // right-edge labels, nudged apart so they never overlap
  labels.sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) if (labels[i].y - labels[i - 1].y < 13) labels[i].y = labels[i - 1].y + 13;
  for (const l of labels) {
    s.append(svg("line", { x1: m.l + iw + 4, x2: m.l + iw + 12, y1: l.y, y2: l.y, stroke: l.color, "stroke-width": 2 }));
    s.append(svg("text", { x: m.l + iw + 16, y: l.y + 4, class: "lbl" }, l.text));
  }

  // hover crosshair
  const cross = svg("rect", { y: m.t, height: ih, width: bw, fill: "var(--wash)", visibility: "hidden" });
  const hit = svg("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" });
  s.insertBefore(cross, s.firstChild);
  s.append(hit);
  hit.addEventListener("pointermove", (e) => {
    const r = s.getBoundingClientRect();
    const i = Math.max(0, Math.min(candles.length - 1, Math.floor(((e.clientX - r.left) * (W / r.width) - m.l) / bw)));
    const c = candles[i];
    cross.setAttribute("x", m.l + bw * i); cross.setAttribute("visibility", "visible");
    const rows = [[c.t, "candle"], [fmt(c.c), `close · O ${fmt(c.o)} H ${fmt(c.h)} L ${fmt(c.l)}`], [signed(c.c - bep), "close vs BEP"]];
    legData.events.filter((ev) => ev.time === c.t).forEach((ev) => rows.push([ev.kind, ev.detail]));
    showTip(e, rows);
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  host.append(s);

  const lg = $("#leg-legend"); lg.replaceChildren();
  const key = (color, text, kind = "") => { const k = el("span", { class: "key" }); const i = el("i", { class: kind }); i.style[kind === "box" ? "background" : "borderColor"] = color; k.append(i, document.createTextNode(text)); lg.append(k); };
  key("var(--series-1)", "Up candle", "box"); key("var(--series-8)", "Down candle", "box");
  key("var(--text-primary)", "BEP", "dash"); key("var(--critical)", "SL / Max SL", "dash");
  key("var(--series-1)", "Entry"); key("var(--good)", "Target", "dash");
  const sk = el("span", { class: "key" }, "▲ signal candle  ● exit"); lg.append(sk);
}

let rz;
addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => { if (state.run) drawEquity(); drawLeg(); }, 150); });
init();
