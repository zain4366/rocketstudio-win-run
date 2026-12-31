// Optimize page (T30; UI_SPEC 5.14 UX-OP1, UX-OP2, UX-OP3; OPT-01, OPT-02, OPT-03, OPT-05; ADR-033). Three tabs, each with its own inputs on the left:
//   Rocket       UX-OP1 what may change (part, input, smallest, largest, on or off), the goal, the limits, how to search, the motors to try;
//                UX-OP2 while it runs: the goal against the rockets flown, the best so far, Cancel (which keeps the best so far);
//                UX-OP3 before and after in numbers and as two side views to one scale, "Apply to design" in one undo step
//   Engine       OPT-03 (optimize_engine.js): best mixture ratio, expansion ratio and chamber pressure of the project's liquid or hybrid engine
//   Sensitivity  OPT-05 (optimize_sens.js): how every number of the flight answers to every input, beside the Monte Carlo's sensitivity (MC-04)
// Every number comes from the sidecar (GET /v1/opt/state, /v1/opt/live): the Optimise module's results. The page computes nothing; the picture only places the sidecar's outlines.
import { h, icon, debounce } from "../dom.js";
import { fmt, onUnits } from "../format.js";
import { pageFrame, setLastAction, doUndo } from "../shell.js";
import { card } from "../components/card.js";
import { combobox, numberInput, segmented } from "../components/inputs.js";
import { emptyState, progress } from "../components/feedback.js";
import { stateBadge, verifyBadge } from "../components/badge.js";
import { openCredibility } from "../components/credibility.js";
import { kpi } from "../components/kpi.js";
import { banner, tabError, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { refresh, onProject } from "../project.js";
import { check, plainField, select } from "./flight_extras.js";
import { clone, errText, figureFrame } from "./sheet.js";
import { beforeAfter, held, historyPlot, kindOf, overlay, put, saveCsv, shown, standing } from "./optimize_common.js";
import { engineTab } from "./optimize_engine.js";
import { sensTab } from "./optimize_sens.js";

const KINDS = { max: "as high as possible", min: "as low as possible", target: "this value" };
const MODULE = { rocket: "opt.rocket", engine: "opt.engine", sensitivity: "opt.gradients" };
const WHAT = { rocket: "Rocket optimiser", engine: "Engine optimiser", sensitivity: "Local sensitivity" };

export function optimizePage(id, p) {
  const TABS = p.tabs, KEY = { Rocket: "rocket", Engine: "engine", Sensitivity: "sensitivity" };
  const S = { st: null, tab: TABS[0], job: null, what: null, live: [], next: 0, info: null, poll: null, error: null };
  const left = Object.fromEntries(TABS.map((t, i) => [t, h("div.inputs-stack", { dataset: { tab: t }, hidden: i !== 0 })]));
  const sheets = Object.fromEntries(TABS.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const frame = pageFrame(id, { tabs: TABS, inputs: h("div", Object.values(left)), results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badges = h("div.state-badges");
  frame.badgeRow.prepend(badges);

  const raw = () => clone((S.st && S.st.inputs) || {});
  /** Store one study's settings; throws what the sidecar says, for the field that was typed in. */
  async function store(part, value, what) {
    S.st = await api.post("/v1/opt/inputs", { inputs: { ...raw(), [part]: value } });
    await refresh();
    setLastAction(what);
    render();
  }
  const tryStore = (part, value, what) => store(part, value, what).catch((e) => { toastError(`${what}: not changed`, e); render(); });
  const running = (part = null) => !!(S.job && !S.job.finished) && (part === null || S.what === part);

  async function load() {
    try { S.st = await api.get("/v1/opt/state"); S.error = null; } catch (e) { S.error = errText(e); }
    if (S.st && S.st.job && !running()) follow(S.st.job);                    // a study that was started before this page was opened
    render();
  }

  // ------------------------------------------------------------------ running a study
  const cancel = () => (running() ? S.job.cancel() : null);
  function startPolling() {
    stopPolling();
    const tick = async () => {
      let v;
      try { v = await api.get(`/v1/opt/live?since=${S.next}`); } catch (_) { return; }
      if (!running()) return;
      if (v.next < S.next) { S.live = []; S.next = 0; return; }
      S.live.push(...v.rows); S.next = v.next; S.info = v;
      renderLive();
    };
    S.poll = setInterval(tick, 500);
    tick();
  }
  function stopPolling() { if (S.poll) clearInterval(S.poll); S.poll = null; }

  async function finish(job, what) {
    await job.done;
    stopPolling();
    S.live = []; S.next = 0; S.info = null;
    await refresh();
    await load();
    setLastAction(`${WHAT[what]}: ${job.state === "done" ? "finished" : job.state}`);
    if (job.state === "failed") toast("error", `${WHAT[what]}: no result`, job.error || {});
    return job;
  }
  async function follow(info) {
    const j = jobs.all().find((x) => x.id === info.job_id);
    if (!j) return;
    S.job = j; S.what = info.what; startPolling(); render(); finish(j, info.what);
  }
  async function run(what) {
    if (running()) { toast("info", "A study is running", { message: "Wait for it, or cancel it" }); return S.job; }
    try {
      const j = await jobs.start("opt.run", { what }, "/v1/opt/run");
      S.job = j; S.what = what; S.live = []; S.next = 0; S.info = null;
      S.st = await api.get("/v1/opt/state");                                // the settings that the run has made are the ones shown from now on
      startPolling();
      render();
      finish(j, what);
      return j;
    } catch (e) { toastError(`${WHAT[what]} did not start`, e); return null; }
  }
  async function apply(what) {
    try {
      await api.post("/v1/opt/apply", { what });
      await refresh();
      await load();
      setLastAction(what === "rocket" ? "The optimised rocket is in the design" : "The optimised engine is in the project");
      toast("success", what === "rocket" ? "Applied to the design" : "Applied to the engine", { message: "Undo takes it back in one step" });
      return true;
    } catch (e) { toastError("Not applied", e); return false; }
  }
  const undo = async () => { await doUndo(); await load(); };

  /** The bar of a running study. */
  function runBar(part) {
    const bar = progress({ label: WHAT[part], onCancel: cancel });
    bar.id = `op-${part}-progress`;
    bar.tick = () => {
      const i = S.info || {}, n = S.live.length;
      const words = part === "sensitivity" ? "" : `${n} ${part === "rocket" ? "rocket" : "engine"}${n === 1 ? "" : "s"} tried · `;
      bar.update({ fraction: S.job ? S.job.fraction : 0, etaS: null, message: `${words}${S.job && S.job.state === "queued" ? "waiting" : i.message || (S.job && S.job.message) || "starting"}` });
    };
    bar.tick();
    return bar;
  }

  // ------------------------------------------------------------------ UX-OP1: the left column of the Rocket tab
  const label = (key) => { const o = S.st.outputs.find((x) => x.id === key); return o ? o.label : key; };
  const kind = (key) => { const o = S.st.outputs.find((x) => x.id === key); return o ? o.kind : "ratio"; };
  const study = () => clone((S.st.inputs && S.st.inputs.rocket) || S.st.rocket.suggested);
  const known = (vid) => S.st.rocket.catalog.find((c) => c.id === vid);
  const H = { vars: h("div", { id: "op-vars" }), goal: h("div", { id: "op-goal" }), limits: h("div", { id: "op-limits" }), how: h("div", { id: "op-how" }) };
  left.Rocket.append(card({ title: "What may change (OPT-01)", id: "op-vars-card", collapsible: false, body: [H.vars] }), card({ title: "Goal", id: "op-goal-card", collapsible: false, body: [H.goal] }),
    card({ title: "What must hold", id: "op-limits-card", collapsible: false, body: [H.limits] }), card({ title: "How to search", id: "op-how-card", collapsible: false, body: [H.how] }));

  /** A cell for a number in the table: no unit of its own. */
  function cell(name, idd, value, k, commit, extra = {}) {
    const f = numberInput({ label: name, id: idd, quantity: kindOf(0, k)[1], kind: kindOf(0, k)[1], value: kindOf(value, k)[0], bare: true, onCommit: (v) => commit(held(v, k)), ...extra });
    f.classList.add("op-cell");
    return f;
  }

  function renderVars() {
    const s = study();
    const set = (rows, what) => store("rocket", { ...study(), variables: rows }, what);
    const rows = s.variables.map((r, i) => {
      const v = known(r.id);
      const name = v ? `${v.part}: ${v.label}` : "A part that is no longer in the rocket";
      const on = h("input", { type: "checkbox", id: `op-var-${i}-on`, checked: !!r.on, "aria-label": `${name} may change` });
      on.addEventListener("change", () => { const q = study(); q.variables[i].on = on.checked; tryStore("rocket", q, `${name} ${on.checked ? "may change" : "stays as it is"}`); });
      const bound = (side, text) => cell(`${name}, ${text}`, `op-var-${i}-${side}`, r[side], v ? v.kind : "ratio", (x) => { const q = study().variables; q[i][side] = x; return set(q, `${name}, ${text}`); });
      return h("tr", { dataset: { variable: r.id, on: r.on ? "1" : "0" } }, h("td", on), h("th", { scope: "row" }, h("label", { for: `op-var-${i}-on` }, v ? [h("span.op-part-name", v.part), h("span", v.label)] : name), v ? h("span.small.muted", "now ", shown(v.value, v.kind)) : null),
        h("td", bound("min", "smallest")), h("td", bound("max", "largest")),
        h("td", h("button.icon-btn", { type: "button", "aria-label": `Remove ${name}`, dataset: { act: "remove" }, onclick: () => tryStore("rocket", { ...study(), variables: study().variables.filter((_, k) => k !== i) }, `${name} removed`) }, icon("trash"))));
    });
    const free = S.st.rocket.catalog.filter((c) => !s.variables.some((r) => r.id === c.id));
    const add = combobox({ label: "Add an input", id: "op-var-add", items: free.map((c) => ({ value: c.id, label: `${c.part}: ${c.label}` })), placeholder: "Search the rocket's inputs",
      onChange: (vid) => { const c = known(vid); tryStore("rocket", { ...study(), variables: [...study().variables, { id: vid, on: true, min: c.min, max: c.max }] }, `${c.part}: ${c.label} may change`); } });
    const n = s.variables.filter((r) => r.on).length;
    put(H.vars, h("table.op-table", { id: "op-vars-table", "aria-label": "Inputs that may change" }, h("thead", h("tr", h("th", { scope: "col" }, h("span.sr-only", "On")), h("th", { scope: "col" }, "Input"), h("th", { scope: "col" }, "Smallest"), h("th", { scope: "col" }, "Largest"), h("td"))),
      h("tbody", rows)), rows.length ? null : h("p.muted.small", "No input is listed: add one below."), add, h("p.small.muted", { id: "op-vars-count" }, `${n} of ${s.variables.length} may change. Tick only what you would really build differently.`));
  }

  function renderGoal() {
    const s = study(), g = s.goal, k = kind(g.key);
    const seg = segmented({ label: "Goal direction", small: true, value: g.kind, options: [["max", "Highest"], ["min", "Lowest"], ["target", "A value"]],
      onChange: (v) => { const now = S.st.rocket.result && S.st.rocket.result.before[g.key]; tryStore("rocket", { ...study(), goal: { key: g.key, kind: v, target: v === "target" ? (Number.isFinite(g.target) ? g.target : Number.isFinite(now) ? now : k === "stability" ? 2 : 1000) : null } }, `Goal: ${label(g.key)} ${KINDS[v]}`); } });
    seg.id = "op-goal-kind";
    put(H.goal, select("What to optimise", "op-goal-key", g.key, S.st.goals.map((q) => [q, label(q)]), (v) => tryStore("rocket", { ...study(), goal: { key: v, kind: g.kind === "target" ? "max" : g.kind, target: null } }, `Goal: ${label(v)}`)),
      h("div.field", h("span.field-label", "Wanted"), seg),
      g.kind === "target" ? numberInput({ label: `${label(g.key)} wanted`, id: "op-goal-target", quantity: k, value: g.target, onCommit: (v) => store("rocket", { ...study(), goal: { ...g, target: v } }, `Goal: ${label(g.key)}`) }) : null);
  }

  function renderLimits() {
    const s = study();
    const rows = s.constraints.map((c, i) => {
      const name = label(c.key), on = h("input", { type: "checkbox", id: `op-lim-${i}-on`, checked: !!c.on, "aria-label": `Keep the limit on ${name}` });
      on.addEventListener("change", () => { const q = study(); q.constraints[i].on = on.checked; tryStore("rocket", q, `Limit on ${name} ${on.checked ? "on" : "off"}`); });
      const side = (key, text) => cell(`${name}, ${text}`, `op-lim-${i}-${key}`, c[key], kind(c.key), (x) => { const q = study(); q.constraints[i][key] = x; return store("rocket", q, `Limit on ${name}`); }, { optional: true, empty: "none" });
      return h("tr", { dataset: { limit: c.key, on: c.on ? "1" : "0" } }, h("td", on), h("th", { scope: "row" }, h("label", { for: `op-lim-${i}-on` }, name), h("span.small.muted.op-unit", { dataset: { kind: kind(c.key) } })), h("td", side("min", "at least")), h("td", side("max", "at most")),
        h("td", h("button.icon-btn", { type: "button", "aria-label": `Remove the limit on ${name}`, dataset: { act: "remove" }, onclick: () => tryStore("rocket", { ...study(), constraints: study().constraints.filter((_, j) => j !== i) }, `Limit on ${name} removed`) }, icon("trash"))));
    });
    for (const u of rows.map((r) => r.querySelector(".op-unit"))) fmt(1, u.dataset.kind).then((r) => { u.textContent = r.unit_text ? `in ${r.unit_text}` : ""; }).catch(() => {});
    const free = S.st.limits.filter((q) => !s.constraints.some((c) => c.key === q));
    put(H.limits, h("table.op-table", { id: "op-limits-table", "aria-label": "Limits that the rocket must keep" }, h("thead", h("tr", h("th", { scope: "col" }, h("span.sr-only", "On")), h("th", { scope: "col" }, "Limit on"), h("th", { scope: "col" }, "At least"), h("th", { scope: "col" }, "At most"), h("td"))), h("tbody", rows)),
      free.length ? select("Add a limit", "op-lim-add", "", [["", "Choose…"], ...free.map((q) => [q, label(q)])], (v) => { if (v) tryStore("rocket", { ...study(), constraints: [...study().constraints, { key: v, on: true, min: null, max: null }] }, `Limit on ${label(v)}`); }) : null);
  }

  const COST = { derivative_free: "Flies one rocket after the other and compares them (COBYQA). Works with every goal and limit.",
    gradient: "Also works out how the flight answers to each input and follows the slope (SLSQP). Needs far fewer rockets, but each takes 20 to 30 times as long as a plain flight, so it pays with many inputs." };
  function renderHow() {
    const s = study(), many = S.st.rocket.motors.length > 1;
    const seg = segmented({ label: "Search method", small: true, value: s.method, options: [["derivative_free", "By trying"], ["gradient", "With exact gradients"]], onChange: (v) => tryStore("rocket", { ...study(), method: v }, v === "gradient" ? "Search with exact gradients" : "Search by trying") });
    seg.id = "op-method";
    const motors = many ? h("fieldset.op-motors", { id: "op-motors" }, h("legend.field-label", "Motors to try"), S.st.rocket.motors.map((m, i) => check(`${m.name}${m.motors.length ? ` (${m.motors.join(", ")})` : ""}`, `op-motor-${i}`, (s.motors || [S.st.rocket.active_motor]).includes(m.id), (on) => {
      const now = new Set(s.motors || [S.st.rocket.active_motor]);
      if (on) now.add(m.id); else now.delete(m.id);
      const list = S.st.rocket.motors.map((q) => q.id).filter((q) => now.has(q));
      tryStore("rocket", { ...study(), motors: list.length ? list : null }, `Motors to try: ${list.length || 1}`);
    }))) : h("p.small.muted", { id: "op-motors" }, "One motor configuration. Add others in the Motor Library to let the optimiser choose between them.");
    const bad = S.st.rocket.ready ? null : S.st.rocket.why.message;
    put(H.how, h("div.field", h("span.field-label", "Method"), seg), h("p.small", { id: "op-method-cost" }, COST[s.method]), h("p.small.muted", "Both find the best rocket near the present one. There can be a better one far from it: run again from another start to look."),
      plainField({ label: many ? "Most flights for each motor" : "Most flights", id: "op-flights", value: s.max_flights, min: 3, max: 2000, onCommit: (v) => tryStore("rocket", { ...study(), max_flights: Math.round(v) }, `Most flights: ${Math.round(v)}`) }), motors,
      h("div.btn-row", h("button.btn.primary", { type: "button", id: "op-run", disabled: running() || !!bad, title: bad || null, onclick: () => run("rocket") }, icon("play"), "Optimise the rocket")));
  }

  // ------------------------------------------------------------------ UX-OP2 and UX-OP3: the sheet of the Rocket tab
  const hist = figureFrame("Goal against the rockets flown (UX-OP2)"), bestFig = figureFrame("Best rocket so far"), pic = figureFrame("Before and after, side view to scale (UX-OP3)"), table = figureFrame("Before and after in numbers (UX-OP3)");
  const R = { state: h("div.op-state", { id: "op-state", "aria-live": "polite" }), kpis: h("div.kpi-row", { id: "op-kpis" }), apply: h("div", { id: "op-apply-row" }), motors: h("div", { id: "op-motors-tried" }), basis: h("div", { id: "op-basis" }),
    pair: h("div.op-pair", hist.el, bestFig.el), empty: h("div", { id: "op-empty" }) };
  const histPlot = historyPlot("op-history", { title: "Goal against the rockets flown", x: "Rocket", y: "Goal", kind: "altitude" });
  hist.body.append(histPlot);
  sheets.Rocket.append(R.empty, R.state, R.kpis, R.apply, pic.el, R.pair, table.el, R.motors, R.basis);
  let bar = null, plotKind = null, plotBox = histPlot;

  /** A plot for the goal at hand: another goal has another axis. */
  function goalPlot(key) {
    if (plotKind === key) return plotBox;
    plotBox.close();
    plotKind = key;
    plotBox = historyPlot("op-history", { title: `${label(key)} of every rocket flown`, x: "Rocket", y: label(key), kind: kind(key) });
    hist.body.replaceChildren(plotBox);
    return plotBox;
  }
  const limitWords = (c) => [c.min !== null && c.min !== undefined ? [" at least ", shown(c.min, kind(c.key))] : null, c.max !== null && c.max !== undefined ? [" at most ", shown(c.max, kind(c.key))] : null];

  function bestCard(row, variables, constraints, goal) {
    if (!row) { put(bestFig.body, h("p.muted", "None yet.")); return; }
    put(bestFig.body, h("dl.inspector-dl.fact-list", { id: "op-best" }, h("dt", label(goal.key)), h("dd", h("strong", shown(row.goal, kind(goal.key)))),
      variables.flatMap((v, i) => { const c = known(v.id) || {}; return [h("dt", `${c.part}: ${c.label}`), h("dd", shown(row.x[i], c.kind))]; }),
      constraints.flatMap((c) => [h("dt", label(c.key), h("span.muted", limitWords(c))), h("dd", shown(row.values[c.key], kind(c.key)))])),
    h("p.small", { id: "op-best-kept" }, row.kept ? "Keeps every limit." : "Misses a limit; the search goes on for one that keeps them all."));
  }

  function renderLive() {
    if (S.tab === "Engine") { ENGINE.live(); return; }
    if (S.tab === "Sensitivity") { SENS.live(); return; }
    if (!running("rocket")) { renderRocket(); return; }
    if (!bar || !bar.isConnected) { bar = runBar("rocket"); put(R.state, bar); }
    bar.tick();
    const s = study(), vs = s.variables.filter((v) => v.on), cs = s.constraints.filter((c) => c.on && (c.min !== null || c.max !== null));
    if (S.live.length) goalPlot(s.goal.key).setRows(S.live).catch(() => {});
    bestCard([...S.live].reverse().find((r) => r.best) || null, vs, cs, s.goal);
  }

  function sections(on) { for (const el of [R.kpis, R.apply, pic.el, table.el, R.motors, R.basis]) el.hidden = !on; }

  function renderRocket() {
    const st = S.st, r = st.rocket.result;
    const live = running("rocket");
    R.pair.hidden = !(live || r);
    put(R.empty, !st.rocket.ready ? emptyState({ iconName: "rocket", text: h("span", h("strong", st.rocket.why.message), st.rocket.why.fix ? `. To go on: ${st.rocket.why.fix}.` : ""), action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; }, secondary: "Motor Library", onSecondary: () => { location.hash = "#/motor-library"; } })
      : !r && !live ? emptyState({ iconName: "target", text: "Nothing has been optimised yet. The settings on the left look for the highest apogee with other fins; change them, then press Optimise the rocket." }) : null);
    if (live) { sections(false); renderLive(); return; }
    bar = null;
    if (!r) { sections(false); put(R.state); return; }
    sections(true);
    const g = r.goal, b = r.best, before = r.before[g.key];
    const words = (t) => `${t.charAt(0).toUpperCase()}${t.slice(1)}.`;
    put(R.state, standing("rocket", st, { run: () => run("rocket"), undo }), r.status === "cancelled" ? banner("info", "Cancelled: the best rocket found until then is kept below.") : null, b && !b.kept ? banner("warning", words(r.message)) : null);
    const stale = st.rocket.status === "outdated";
    frame.results.parentElement.classList.toggle("stale", stale && S.tab === "Rocket");
    if (!b) { put(R.kpis); for (const el of [R.apply, pic.el, table.el, R.motors]) el.hidden = true; put(R.state, banner("error", words(r.message))); goalPlot(g.key).setRows(r.rows).catch(() => {}); bestCard(null); renderBasis(r); return; }
    const cred = st.credibility[MODULE.rocket];
    put(R.kpis, kpi({ label: `${label(g.key)}, best`, value: b.values[g.key], kind: kind(g.key), id: "opt-best", credibility: cred, stale, delta: g.kind === "target" ? null : { baseline: before, better: g.kind === "min" ? "lower" : "higher", label: "before" } }),
      kpi({ label: `${label(g.key)}, ${g.kind === "target" ? "wanted" : "before"}`, value: g.kind === "target" ? g.target : before, kind: kind(g.key), id: "opt-before", stale }),
      kpi({ label: "Rockets flown", value: r.flights, kind: "ratio", id: "opt-flights", stale, numOpts: { sig: Math.max(1, String(r.flights).length) } }),
      kpi({ label: `Limits kept of ${r.constraints.length}`, value: b.limits_kept, kind: "ratio", id: "opt-limits", stale, numOpts: { sig: Math.max(1, String(b.limits_kept).length) } }));
    const can = st.rocket.status === "current" && b.changed.length + (b.motor ? 1 : 0) > 0;
    const why = st.rocket.status === "outdated" ? "The project has changed since this run" : st.rocket.status === "applied" ? "The project has this design already" : "The best rocket is the one the project already has";
    put(R.apply, h("div.btn-row", h("button.btn.primary", { type: "button", id: "op-apply", disabled: !can, title: can ? null : why, onclick: () => apply("rocket") }, icon("check"), "Apply to design"), h("span.muted", { id: "op-apply-note" }, can ? "Puts these numbers into the project. One Undo takes them all back." : `${why}.`)));
    put(pic.body, r.drawing ? overlay(r.drawing) : null);
    goalPlot(g.key).setRows(r.rows).catch(() => {});
    bestCard({ goal: b.values[g.key], x: b.x, values: b.values, kept: b.kept }, r.spec.variables, r.constraints, g);
    bestFig.cap.firstChild.textContent = "Best rocket found";
    const outs = st.outputs.filter((o) => r.before[o.id] !== null && r.before[o.id] !== undefined);
    const c = r.check || {};
    const flown = c.before && c.after && !c.before.error && !c.after.error;
    put(table.body, beforeAfter("op-numbers", "Before and after", ["What changes", ...b.variables.map((v) => [`${v.part}: ${v.label}`, v.before, v.after, v.kind, { variable: v.id, end: v.at_end ? "1" : "0" }]),
      "What the search flew (3-DOF)", ...outs.map((o) => [o.label, r.before[o.id], b.values[o.id], o.kind, { output: o.id }]),
      ...(flown ? [`Flown again as the Flight page does (${c.engine === "6dof" ? "6-DOF" : c.engine})`, ...outs.filter((o) => c.before[o.id] !== undefined && c.after[o.id] !== undefined).map((o) => [o.label, c.before[o.id], c.after[o.id], o.kind, { check: o.id }])] : [])]),
    flown || r.status === "cancelled" ? null : banner("warning", `The Flight page's own flight of these rockets could not be worked out: ${(c.after && c.after.error) || (c.before && c.before.error) || "no result"}.`), limitsNamed(r));
    const shownMotors = r.motors.length > 1;
    R.motors.hidden = !shownMotors;
    if (shownMotors) put(R.motors, h("div.table-scroll", h("table.lq-table", { id: "op-motors-table", "aria-label": "Motors tried" }, h("thead", h("tr", h("th", { scope: "col" }, "Motor configuration"), h("th.right", { scope: "col" }, `Best ${label(g.key).toLowerCase()}`), h("th.right", { scope: "col" }, "Flights"), h("th", { scope: "col" }, "Limits"))),
      h("tbody", r.motors.map((m) => { const q = st.rocket.motors.find((x) => x.id === m.motor) || {}; return h("tr", { dataset: { motor: m.motor, best: m.motor === r.motor ? "1" : "0" } }, h("th", { scope: "row" }, `${q.name || m.motor}${(q.motors || []).length ? ` (${q.motors.join(", ")})` : ""}`, m.motor === r.motor ? h("strong", " best") : null), h("td.right", shown(m.goal, kind(g.key))), h("td.right.mono", String(m.flights)), h("td", m.kept ? "kept" : "missed")); })))));
    renderBasis(r);
  }

  function limitsNamed(r) {
    const b = r.best, at = b.limits.map((c) => `${label(c.key)} is at the ${c.side === "min" ? "smallest" : "largest"} value allowed`), end = b.variables.filter((v) => v.at_end).map((v) => `${v.part}: ${v.label.toLowerCase()} is at the end of its range`);
    return h("p.small", { id: "op-touching" }, at.length + end.length ? `What holds it back: ${[...at, ...end].join("; ")}. A wider range or a looser limit would change the result.` : "Neither a limit nor the end of a range holds this rocket back.");
  }
  function renderBasis(r) {
    const lost = r.rows.filter((q) => q.error).length;
    put(R.basis, h("p.small.muted", { id: "op-basis-text" }, `${r.message.charAt(0).toUpperCase()}${r.message.slice(1)}. ${r.flights} flights${r.gradients ? `, ${r.gradients} of them with their gradients` : ""} in ${r.seconds < 10 ? r.seconds.toFixed(1) : Math.round(r.seconds)} s${lost ? `; ${lost} rockets could not fly and were passed over` : ""}. `
      + "The search flies the app's own 3-DOF model, which is quick; the best rocket is then flown again as the Flight page flies it."),
    h("div.btn-row", h("button.btn.small", { type: "button", id: "op-csv", onclick: () => saveCsv("rocket") }, icon("download"), "Save the history (CSV)")));
  }

  // ------------------------------------------------------------------ the other tabs, and the frame
  const page = { S, frame, store, tryStore, run, cancel, apply, undo, running, runBar, load, put };
  const ENGINE = engineTab({ ...page, left: left.Engine, sheet: sheets.Engine });
  const SENS = sensTab({ ...page, left: left.Sensitivity, sheet: sheets.Sensitivity });

  function renderBadges() {
    const part = KEY[S.tab], v = S.st[part], cred = v.result && S.st.credibility[MODULE[part]];
    put(badges, stateBadge(running(part) ? "solving" : v.status === "none" ? "unsolved" : v.status === "outdated" ? "stale" : "solved"), cred ? verifyBadge(cred.badge, (a) => openCredibility(a, cred)) : null);
  }
  function render() {
    for (const t of TABS) tabError(sheets[t], S.st ? null : S.error);
    if (!S.st) return;
    renderBadges();
    frame.results.parentElement.classList.remove("stale");
    if (S.tab === "Rocket") {
      left.Rocket.classList.toggle("off", !S.st.rocket.ready);
      for (const el of left.Rocket.children) el.hidden = !S.st.rocket.ready;
      if (S.st.rocket.ready) { const f = document.activeElement, fid = f && left.Rocket.contains(f) ? f.id : null; renderVars(); renderGoal(); renderLimits(); renderHow(); if (fid) { const b = document.getElementById(fid); if (b) b.focus({ preventScroll: true }); } }
      renderRocket();
    } else if (S.tab === "Engine") ENGINE.render();
    else SENS.render();
  }
  function show(t) {
    S.tab = t;
    for (const k of TABS) { sheets[k].hidden = k !== t; left[k].hidden = k !== t; }
    render();
  }

  load();
  const reloadSoon = debounce(() => { if (!frame.el.hidden && !running()) load(); }, 200);
  onProject(() => reloadSoon());
  onUnits(() => { if (S.st && !frame.el.hidden) { plotKind = null; render(); } });
  const pg = { el: frame.el, frame, tab: TABS[0], state: S, reload: load, run, cancel, apply,
    onVisible: (on) => { if (on && !running()) load(); },
    get primary() {
      const part = KEY[S.tab], text = { rocket: "Optimise rocket", engine: "Optimise engine", sensitivity: "Work out" }[part], v = S.st && S.st[part];
      if (!v || !v.ready) return { text, disabled: true, reason: v && v.why ? v.why.message : "The project is not read yet" };
      return { text, run: () => run(part) };
    } };
  window.__opt = pg;                     // e2e hook (tools/t30/e2e_T30.cjs); same origin only
  return pg;
}
