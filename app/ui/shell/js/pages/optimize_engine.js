// Optimize page, Engine tab (T30; UI_SPEC 5.14; OPT-03): the best mixture ratio, expansion ratio and chamber pressure of the project's liquid or hybrid engine, for specific impulse or for the apogee of the rocket it is in.
// Inputs on the left (which engine, the goal, what may change and how far); on the right the specific impulse against the mixture ratio, the search, before and after in numbers, "Apply to engine" in one undo step. A solid motor
// has no mixture ratio: its throat and exit are inputs of the Rocket tab. Every number comes from the sidecar (rocketstudio.opt.engine_opt): the engine's own page code works each of them out.
import { h, icon } from "../dom.js";
import { fmt } from "../format.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { kpi } from "../components/kpi.js";
import { plot } from "../components/plot.js";
import { banner } from "../components/toast.js";
import { select } from "./flight_extras.js";
import { clone, figureFrame, seriesInUnit } from "./sheet.js";
import { beforeAfter, historyPlot, put, saveCsv, shown, standing } from "./optimize_common.js";

const NAME = { liquid: "Liquid engine", hybrid: "Hybrid motor" };
const PAGE = { liquid: "#/liquid", hybrid: "#/hybrid" };
const COST = { liquid: { isp: "A second or two.", apogee: "Every engine is sized as its page does and flown in the rocket: about a quarter of a minute." },
  hybrid: { isp: "Every motor is sized and burnt as its page does: about a minute.", apogee: "Every motor is sized, burnt and flown in the rocket: one to three minutes." } };

export function engineTab({ S, left, sheet, tryStore, store, run, apply, undo, running, runBar }) {
  const H = { goal: h("div", { id: "op-eng-goal" }), vars: h("div", { id: "op-eng-vars" }), go: h("div", { id: "op-eng-go" }) };
  left.append(card({ title: "Engine and goal (OPT-03)", id: "op-eng-card", collapsible: false, body: [H.goal] }), card({ title: "What may change", id: "op-eng-vars-card", collapsible: false, body: [H.vars] }), card({ title: "Run", id: "op-eng-go-card", collapsible: false, body: [H.go] }));
  const curve = figureFrame("Specific impulse against the mixture ratio"), hist = figureFrame("Goal against the engines tried"), table = figureFrame("Before and after in numbers");
  const R = { empty: h("div", { id: "op-eng-empty" }), state: h("div.op-state", { id: "op-eng-state", "aria-live": "polite" }), kpis: h("div.kpi-row", { id: "op-eng-kpis" }), apply: h("div", { id: "op-eng-apply-row" }), pair: h("div.op-pair", curve.el, hist.el), basis: h("div", { id: "op-eng-basis" }) };
  sheet.append(R.empty, R.state, R.kpis, R.apply, R.pair, table.el, R.basis);
  let bar = null, box = null, boxKey = null, curvePlot = null, curveKey = null;

  const E = () => S.st.engine;
  const goalOf = (gid) => E().goals.find((g) => g.id === gid) || E().goals[0];
  const varOf = (vid) => E().variables.find((v) => v.id === vid);
  const study = () => { const s = clone((S.st.inputs && S.st.inputs.engine) || { goal: "isp_s" }); return { ...s, engine: s.engine || E().kind || null, variables: (s.variables || E().suggested).map(({ id, on, min, max }) => ({ id, on, min, max })) }; };

  function renderInputs() {
    const e = E(), s = study();
    const which = e.kinds.length > 1 ? segmented({ label: "Engine", small: true, value: s.engine, options: e.kinds.map((k) => [k, NAME[k]]), onChange: (v) => tryStore("engine", { ...study(), engine: v, variables: null }, `Engine: ${NAME[v]}`) }) : h("p", { id: "op-eng-which" }, h("strong", NAME[s.engine]), h("span.muted", ` ${e.pair || ""}`));
    put(H.goal, which, select("What to optimise", "op-eng-goal-key", s.goal, e.goals.map((g) => [g.id, g.label]), (v) => tryStore("engine", { ...study(), goal: v, variables: null }, `Engine goal: ${goalOf(v).label}`)),
      h("p.small.muted", s.goal === "apogee_m" ? "The engine is sized for the same thrust and the same propellant burnt, and flown in the place of the rocket's motor." : "The thrust stays as it is; the outside pressure is that of the engine's page."));
    const rows = s.variables.map((r, i) => {
      const v = varOf(r.id), on = h("input", { type: "checkbox", id: `op-eng-${r.id}-on`, checked: !!r.on, "aria-label": `${v.label} may change` });
      on.addEventListener("change", () => { const q = study(); q.variables[i].on = on.checked; tryStore("engine", q, `${v.label} ${on.checked ? "may change" : "stays as it is"}`); });
      const cell = (side, text) => { const f = numberInput({ label: `${v.label}, ${text}`, id: `op-eng-${r.id}-${side}`, quantity: v.kind, value: r[side], bare: true, onCommit: (x) => { const q = study(); q.variables[i][side] = x; return store("engine", q, `${v.label}, ${text}`); } }); f.classList.add("op-cell"); return f; };
      return h("tr", { dataset: { variable: r.id, on: r.on ? "1" : "0" } }, h("td", on), h("th", { scope: "row" }, h("label", { for: `op-eng-${r.id}-on` }, v.label), h("span.small.muted", "now ", shown(e.now[r.id], v.kind))), h("td", cell("min", "smallest")), h("td", cell("max", "largest")));
    });
    put(H.vars, h("table.op-table", { id: "op-eng-vars-table", "aria-label": "Engine inputs that may change" }, h("thead", h("tr", h("th", { scope: "col" }, h("span.sr-only", "On")), h("th", { scope: "col" }, "Input"), h("th", { scope: "col" }, "Smallest"), h("th", { scope: "col" }, "Largest"))), h("tbody", rows)));
    put(H.go, h("p.small.muted", { id: "op-eng-cost" }, COST[s.engine][s.goal === "apogee_m" ? "apogee" : "isp"]), h("div.btn-row", h("button.btn.primary", { type: "button", id: "op-eng-run", disabled: running(), onclick: () => run("engine") }, icon("play"), "Optimise the engine")));
  }

  function goalPlot(gid) {
    if (box && boxKey === gid) return box;
    if (box) box.close();
    const g = goalOf(gid);
    boxKey = gid;
    box = historyPlot("op-eng-history", { title: `${g.label} of every engine tried`, x: "Engine", y: g.kind === "specific_impulse" ? "Specific impulse" : g.label, kind: g.kind });
    hist.body.replaceChildren(box);
    return box;
  }
  async function drawCurve(r) {
    const key = `${r.finished_utc}`;
    if (curveKey === key && curvePlot && curvePlot.isConnected) return;
    curveKey = key;
    curve.el.hidden = !r.curve;
    if (!r.curve) return;
    const u = await seriesInUnit([r.curve.isp], "specific_impulse");
    if (curveKey !== key) return;
    if (curvePlot) curvePlot.destroy();
    curvePlot = plot({ id: "op-eng-curve", title: `Specific impulse against O/F, expansion ratio ${Number(r.best.x.eps).toPrecision(3)}`, x: { label: "Mixture ratio O/F", unit: "", values: r.curve.of }, y: { label: "Specific impulse", unit: u.unit }, height: 260, filename: "isp_against_of.csv",
      series: [{ label: "Specific impulse", values: u.arrays[0], role: "current" }], events: [{ x: r.before.of, label: "before", row: 0 }, { x: r.best.x.of, label: "best", row: 1 }] });
    curve.body.replaceChildren(curvePlot);
  }

  function live() {
    if (!running("engine")) { render(); return; }
    if (!bar || !bar.isConnected) { bar = runBar("engine"); put(R.state, bar); }
    bar.tick();
    if (S.live.length) goalPlot(study().goal).setRows(S.live).catch(() => {});
  }

  function render() {
    const e = E(), r = e.result, on = running("engine");
    for (const el of left.children) el.hidden = !e.ready;
    if (e.ready) { const f = document.activeElement, fid = f && left.contains(f) ? f.id : null; renderInputs(); if (fid) { const b = document.getElementById(fid); if (b) b.focus({ preventScroll: true }); } }
    const go = e.why && e.why.field === "hybrid" ? ["Hybrid Motor", "#/hybrid"] : e.solid ? ["Rocket tab", null] : ["Liquid Engine", "#/liquid"];
    put(R.empty, !e.ready ? emptyState({ iconName: "droplet", text: h("span", h("strong", `${e.why.message.charAt(0).toUpperCase()}${e.why.message.slice(1)}.`), e.why.fix ? ` To go on: ${e.why.fix}.` : ""), action: `Open the ${go[0]}`, onAction: () => { if (go[1]) location.hash = go[1]; else document.getElementById("optimize-tab-0").click(); },
      secondary: e.kinds.length ? null : "Hybrid Motor", onSecondary: () => { location.hash = "#/hybrid"; } })
      : !r && !on ? emptyState({ iconName: "droplet", text: "No engine has been optimised yet. Choose what counts and what may change on the left, then press Optimise the engine." }) : null);
    R.pair.hidden = !(r || on);
    for (const el of [R.kpis, R.apply, table.el, R.basis]) el.hidden = !r || on;
    if (on) { curve.el.hidden = true; live(); return; }
    bar = null;
    if (!r) { put(R.state); return; }
    const g = goalOf(r.goal), flight = r.flight || {}, stale = e.status === "outdated";
    sheet.closest(".results").classList.toggle("stale", stale);
    const a = r.goal === "apogee_m" ? (flight.after || {}).apogee_m : (r.after || {})[r.goal], b = r.goal === "apogee_m" ? (flight.before || {}).apogee_m : r.before[r.goal];
    put(R.state, standing("engine", S.st, { run: () => run("engine"), undo }), r.status === "cancelled" ? banner("info", "Cancelled: the best engine found until then is kept below.") : null, r.after ? null : banner("warning", "No engine of these ranges could be worked out."));
    put(R.kpis, kpi({ label: `${g.label}, best`, value: a, kind: g.kind, id: "opt-engine-best", credibility: S.st.credibility["opt.engine"], stale, delta: Number.isFinite(b) ? { baseline: b, better: "higher", label: "before" } : null }),
      ...["of", "eps", "pc_Pa"].map((k) => kpi({ label: varOf(k).label, value: (r.after || {})[k], kind: varOf(k).kind, id: `opt-engine-${k}`, stale })));
    const can = e.status === "current" && !!r.inputs;
    const why = e.status === "outdated" ? "The project has changed since this run" : e.status === "applied" ? "The project has this engine already" : "This run gave no engine that its page can build";
    put(R.apply, h("div.btn-row", h("button.btn.primary", { type: "button", id: "op-eng-apply", disabled: !can, title: can ? null : why, onclick: () => apply("engine") }, icon("check"), "Apply to engine"), h("span.muted", { id: "op-eng-apply-note" }, can ? `Puts these numbers into the ${NAME[r.engine].toLowerCase()}. One Undo takes them all back.` : `${why}.`),
      h("a.btn", { href: PAGE[r.engine] }, `Open the ${NAME[r.engine].toLowerCase()}`)));
    const outs = e.outputs.filter((o) => r.after && (r.after[o.id] !== null && r.after[o.id] !== undefined)), f = S.st.outputs.filter((o) => flight.before && flight.after && Number.isFinite(flight.before[o.id]) && Number.isFinite(flight.after[o.id]));
    put(table.body, r.after ? beforeAfter("op-eng-numbers", "Engine before and after", ["The engine", ...outs.map((o) => [o.label, r.before[o.id], r.after[o.id], o.kind, { output: o.id }]), ...(f.length ? ["The rocket with it (3-DOF)", ...f.map((o) => [o.label, flight.before[o.id], flight.after[o.id], o.kind, { flight: o.id }])] : [])]) : null,
      r.best && r.best.at_end.length ? h("p.small", { id: "op-eng-touching" }, `At the end of its range: ${r.best.at_end.map((k) => varOf(k).label.toLowerCase()).join(", ")}. A wider range would change the result.`) : null,
      ...(r.notes || []).map((n) => h("p.small.muted.op-note", n)));
    goalPlot(r.goal).setRows(r.rows).catch(() => {});
    drawCurve(r).catch(() => {});
    const amb = h("span");
    fmt(r.ambient_p_Pa, "pressure").then((q) => { amb.textContent = q.text; }).catch(() => {});
    put(R.basis, h("p.small.muted", { id: "op-eng-basis-text" }, `${r.pair}: ${r.points} engines in ${r.seconds < 10 ? r.seconds.toFixed(1) : Math.round(r.seconds)} s, outside pressure `, amb, `. Each has the efficiencies entered on the engine's page.${r.goal === "apogee_m" ? " The search starts from the engine with the best specific impulse." : ""}`),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "op-eng-csv", onclick: () => saveCsv("engine") }, icon("download"), "Save the engines tried (CSV)")));
  }
  return { render, live };
}
