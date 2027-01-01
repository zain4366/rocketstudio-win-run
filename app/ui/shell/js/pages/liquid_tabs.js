// Liquid Engine, the results of the tabs Injector, Feed, Thermal, Cycle and Stability (T27; UX-L3 to UX-L7). Every table, text and value is the
// sidecar's (GET /v1/liquid/page, POST /v1/liquid/compare and /dead-time); a value carries its kind and is shown in the user's units.
import { h, icon } from "../dom.js";
import { runPrimary } from "../shell.js";
import { numberInput } from "../components/inputs.js";
import { plot } from "../components/plot.js";
import { emptyState } from "../components/feedback.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { exportButton, figureFrame, seriesInUnit, errText } from "./sheet.js";
import { useEngineButton } from "./motor_use.js";
import { cycleSvg, faceSvg, fitted, legend, numbers, shown, texts, waterfallSvg } from "./liquid_drawings.js";

const mark = (ok) => (ok === false ? icon("triangle-exclamation-point", "ctl", "worth a look") : null);

/** Rows {title, value, kind, note?, ok?} as a list; as many columns as fit. */
export const facts = (rows, id = null) => h("dl.lq-facts", { id }, rows.map((r) => h("div", h("dt", r.title), h("dd", { dataset: { row: r.id || "", ...(r.ok === undefined ? {} : { ok: String(r.ok) }) } }, mark(r.ok), shown(r), r.note ? h("span.lq-note", r.note) : null))));

/** Columns and rows of the sidecar as a plain table. */
export function table(columns, rows, { id, label } = {}) {
  return h("div.table-scroll", h("table.lq-table", { id, "aria-label": label }, h("thead", h("tr", columns.map((c) => h(`th${c.kind === "text" ? "" : ".right"}`, { scope: "col" }, c.title)))),
    h("tbody", rows.map((r) => h("tr", { dataset: { row: r.id || r.stream || r.name || "" } }, columns.map((c, i) => h(i ? `td${c.kind === "text" ? "" : ".right"}` : "th", i ? {} : { scope: "row" }, shown({ ...c, value: r[c.key] }))))))));
}

/** The same turned round: one row a quantity, one column for each of the two or three things compared. The first column names them. */
export function across(columns, rows, { id, label } = {}) {
  const [name, ...rest] = columns;
  return h("div.table-scroll", h("table.lq-table", { id, "aria-label": label }, h("thead", h("tr", h("th", { scope: "col" }, name.title), rows.map((r) => h("th.right", { scope: "col", dataset: { column: r.stream || r.name || "" } }, r[name.key])))),
    h("tbody", rest.map((c) => h("tr", { dataset: { row: c.key } }, h("th", { scope: "row" }, c.title), rows.map((r) => h("td.right", shown({ ...c, value: r[c.key] }))))))));
}

const jacket = (text) => (text ? h("div.lq-jacket", banner("warning", text)) : null);
const panel = (title, id, ...body) => h("section.mini-card", { id, "aria-label": title }, h("header.mini-head", h("h3", title)), body);
const screening = (text) => h("span.badge.neutral.lq-screening", icon("info"), h("span", text));

/** A tab: a line of notes on top, then what `fill(results)` gives, or an empty state while the engine is not solved. */
function sheetOf(ctx, name, what, fill, bare = null) {
  const notes = h("div.sheet-banner"), body = h("div.lq-body");
  ctx.sheets[name].append(notes, body);
  let gone = [];
  return { dirty: true, async load() {
    const r = ctx.S.page && ctx.S.page.results;
    ctx.notes(notes);
    const old = gone;
    gone = [];
    const kids = r ? await fill(r, (x) => { gone.push(x); return x; }) : [emptyState({ iconName: "droplet", text: what, action: "Solve", onAction: () => runPrimary() }), ...(bare ? bare() : [])];
    for (const x of old) { try { x.destroy(); } catch (_) { /* gone */ } }
    body.replaceChildren(...kids.filter(Boolean));
  } };
}

// ------------------------------------------------------------------ UX-L3

export function injectorTab(ctx) {
  return sheetOf(ctx, "Injector", "Solve the engine to see its injector: the openings of each stream, the face and the checks.", async (r) => {
    const j = r.injector, face = figureFrame("The face seen from the chamber, to scale", legend([["lq-ox", "Oxidizer"], ["lq-fuel", "Fuel"]]), "liquid-face-figure");
    face.body.append(h("div.drawing-frame.lq-centre", fitted((w) => faceSvg(j.face, w))), h("p.small.muted", j.face.note || ""));
    const list = h("ul.lq-checks", { id: "liquid-injector-checks" }, j.checks.map((c) => h("li", { dataset: { check: c.id, ok: String(c.ok) } }, icon(c.ok ? "circle-check" : "triangle-exclamation-point", "ctl", c.ok ? "passes" : "warning"),
      h("div", h("strong", c.title), ": ", shown(c), h("span.muted", `, wanted ${c.wanted}`), c.ok ? null : h("div.small", c.why)))));
    return [h("div.sheet-cards", panel(`Openings: ${j.title.toLowerCase()}`, "liquid-injector-card", across(j.columns, j.rows, { id: "liquid-injector-table", label: "Openings of each stream" })), panel("Element", "liquid-element-card", facts(j.facts, "liquid-injector-facts"))),
      h("div.lq-pair", face.el, panel(`Checks: ${j.warned ? `${j.warned} to look at` : "all pass"}`, "liquid-checks-card", screening(j.label), list, h("p.small.muted", `Discharge coefficient: ${j.sources.cd}. Pressure drop: ${j.sources.dp}.`)))];
  });
}

// ------------------------------------------------------------------ UX-L4

export function feedTab(ctx) {
  return sheetOf(ctx, "Feed", "Solve the engine to see where the pressure goes between tank and chamber.", async (r) => {
    const f = r.feed, bars = f.streams.flatMap((s) => s.steps.map((p) => ({ value: p.kind === "level" ? p.to_Pa : p.dp_Pa, kind: "pressure" }))), out = await numbers(bars), t = {};
    let k = 0;
    for (const s of f.streams) t[s.stream] = s.steps.map(() => out[k++].text);
    const fig = figureFrame(f.kind === "pump_fed" ? "Pressure budget, pump to chamber" : "Pressure budget, tank to chamber", null, "liquid-feed-figure");
    const ids = [...new Set(f.streams.flatMap((s) => s.steps.filter((p) => p.kind === "loss").map((p) => p.id)))];
    const row = (title, pick, id) => ({ id, title, ...Object.fromEntries(f.streams.map((s) => [s.stream, pick(s)])) });
    const of = (s, id) => s.steps.find((p) => p.id === id);
    const rows = [row(f.streams[0].steps[0].title, (s) => s.supply_Pa, "supply"), ...ids.map((id) => row(`− ${f.streams.map((s) => of(s, id)).find(Boolean).title}`, (s) => (of(s, id) ? of(s, id).dp_Pa : null), id)), row("= Chamber", (s) => s.chamber_Pa, "chamber")];
    if (f.streams.some((s) => s.left_over_Pa > 1)) rows.splice(-1, 0, row("− Left over", (s) => s.left_over_Pa, "left_over"));
    const cols = [{ key: "title", title: "Step", kind: "text" }, ...f.streams.map((s) => ({ key: s.stream, title: s.stream === "fuel" ? "Fuel" : "Oxidizer", kind: "pressure" }))];
    fig.body.append(h("div.drawing-frame", fitted((w) => waterfallSvg(f.streams, t, out[0].unit, w))), jacket(f.jacket_note) || "", table(cols, rows, { id: "liquid-budget-table", label: "Pressure budget of each stream" }));
    const g = f.pressurant, k2 = f.tanks;
    return [panel(f.kind === "pump_fed" ? "Pump outlet pressure needed" : "Tank pressure needed", "liquid-required", facts(f.required)), fig.el, h("div.sheet-cards",
      f.needs_burn_time ? panel("Tanks and pressurant", "liquid-needs-time", h("p.muted", "Enter a burn time in the Tanks card to size the tanks and the pressurant.")) : null,
      ...((k2 && k2.cards) || []).map((c, i) => panel(c.title, `liquid-tank-${i}`, facts(c.rows), h("p.small.muted", c.label))),
      g ? panel(`Pressurant: ${g.gas}, ${g.mode}`, "liquid-pressurant", facts(g.rows), f.end_of_burn ? facts(f.end_of_burn) : null, h("p.small.muted", g.label)) : null,
      r.motor ? flies(ctx, r.motor) : null)];
  });
}

/** The engine with its tanks as a motor: into the flight, and as files for other simulators. */
function flies(ctx, m) {
  const why = ctx.S.page.status === "stale" ? "The result is stale: solve again" : null, file = (kind, label) => exportButton({ label, route: "/v1/liquid/export", kind, id: `liquid-export-${kind}`, why });
  return panel("The engine as a motor", "liquid-motor", facts(m.rows), h("div.export-row", useEngineButton({ key: "project:liquid", name: "This project's liquid engine", id: "liquid-use", why }),
    file("eng", "RASP (.eng)"), file("rse", "RockSim (.rse)"), file("csv", "Thrust curve (.csv)")), h("p.small.muted", m.note));
}

// ------------------------------------------------------------------ UX-L5

export function thermalTab(ctx) {
  return sheetOf(ctx, "Thermal", "Solve the engine to see the heat that flows into its wall.", async (r, keep) => {
    const t = r.thermal, fx = t.flux, j = t.jacket, out = [];
    const cap = (text) => h("span.lq-cap", text, " ", screening(t.label));
    if (fx) {
      const [X, Q, R] = await Promise.all([seriesInUnit([fx.x_m], "length"), seriesInUnit([fx.q_W_m2], "heat_flux"), seriesInUnit([fx.r_m], "length")]);
      const x = { label: "Distance from the throat", unit: X.unit, values: X.arrays[0] }, ev = [{ x: 0, label: "Throat" }], fig = figureFrame("", null, "liquid-flux-figure");
      fig.cap.replaceChildren(cap("Heat flux into the wall along the engine"));
      const a = keep(plot({ title: "Heat flux", id: "liquid-plot-flux", x, y: { label: "Heat flux", unit: Q.unit }, series: [{ label: `Heat flux, ${t.label}`, values: Q.arrays[0], role: "current" }], height: 240, syncKey: "liquid-axis", events: ev, filename: "heat_flux.csv" }));
      const b = keep(plot({ title: "Wall radius", id: "liquid-plot-wall", x, y: { label: "Radius", unit: R.unit }, series: [{ label: "Inside of the wall", values: R.arrays[0], role: "current" }], height: 130, syncKey: "liquid-axis", events: ev, filename: "wall_radius.csv" }));
      fig.body.append(a, b);
      out.push(panel(`Wall: ${t.material}`, "liquid-thermal-facts", facts(t.facts), ...t.notes.map((n) => h("p.small.muted", n))), jacket(t.jacket_note), fig.el);
    }
    if (j) {
      const [X, T, P] = await Promise.all([seriesInUnit([j.x_m], "length"), seriesInUnit([j.wall_hot_K, j.wall_cold_K, j.coolant_K, j.x_m.map(() => t.service_K)], "temperature"), seriesInUnit([j.coolant_Pa], "pressure")]);
      const x = { label: "Distance from the throat", unit: X.unit, values: X.arrays[0] }, ev = [{ x: 0, label: "Throat" }], fig = figureFrame("", null, "liquid-jacket-figure");
      fig.cap.replaceChildren(cap("Wall and coolant along the jacket"));
      fig.body.append(keep(plot({ title: "Wall and coolant temperature", id: "liquid-plot-jacket", x, y: { label: "Temperature", unit: T.unit }, series: [{ label: "Hot side of the wall", values: T.arrays[0], role: "current" }, { label: "Coolant side", values: T.arrays[1] }, { label: "Coolant", values: T.arrays[2] },
        { label: `Good for (${t.material})`, values: T.arrays[3], role: "baseline" }], height: 240, syncKey: "liquid-axis", events: ev, filename: "jacket_temperature.csv" })),
      keep(plot({ title: "Coolant pressure (drop not validated)", id: "liquid-plot-coolant", x, y: { label: "Pressure", unit: P.unit }, series: [{ label: "Coolant pressure, not validated", values: P.arrays[0], role: "current" }], height: 160, syncKey: "liquid-axis", events: ev, filename: "coolant_pressure.csv" })));
      out.push(fig.el);
    }
    if (t.film) out.push(panel("Film along the wall", "liquid-film", facts(t.film)));
    return out;
  });
}

// ------------------------------------------------------------------ UX-L6

export function cycleTab(ctx) {
  const K = { answer: null, of: "" };
  const host = h("div", { id: "liquid-compare" });
  const now = () => JSON.stringify(ctx.tidy(ctx.S.inp));
  function comparison() {
    const fresh = K.answer && K.of === now();
    const b = h("button.btn.small", { type: "button", id: "liquid-compare-run" }, icon("table"), fresh ? "Compare again" : "Compare the five cycles");
    b.addEventListener("click", async () => {
      b.disabled = true;
      b.lastChild.textContent = "Working out five cycles…";
      host.setAttribute("aria-busy", "true");
      const of = now();
      try { K.answer = await api.post("/v1/liquid/compare", { inputs: ctx.tidy(ctx.S.inp) }); K.of = of; K.error = null; } catch (e) { K.answer = null; K.error = errText(e); }
      host.removeAttribute("aria-busy");
      comparison();
    });
    const a = fresh ? K.answer : null;
    host.replaceChildren(panel("The five cycles for this engine", "liquid-compare-card", a ? h("div", screening(a.label)) : null, h("p.small.muted", "Each cycle is balanced for the same engine, or refused with the greatest chamber pressure it could reach. This takes some seconds and stores nothing."), h("div", b),
      K.error && !a ? banner("error", K.error) : null, a ? table(a.columns, a.rows, { id: "liquid-compare-table", label: "The five pump cycles compared" }) : null,
      a ? h("ul.lq-refused", a.rows.filter((x) => !x.ok).map((x) => h("li", { dataset: { cycle: x.id } }, h("strong", `${x.title}: `), `${x.why}.`, x.fix ? ` Fix: ${x.fix}.` : ""))) : null, a ? h("p.small.muted", a.note) : null));
    return host;
  }
  const pumped = () => ctx.S.inp && ctx.S.inp.feed.kind === "pump_fed";
  return sheetOf(ctx, "Cycle", "Solve the engine to see its pumps, its turbine and the power balance.", async (r) => {
    const c = r.cycle;
    if (!c.kind) return [panel("No pump cycle", "liquid-no-cycle", h("p", c.text), h("div", h("button.btn.small", { type: "button", id: "liquid-use-pumps-2", onclick: () => ctx.inputs.feedBy("pump_fed") }, icon("gauge"), "Feed it with pumps")))];
    const d = c.diagram, flat = [...d.nodes.flatMap((n) => n.rows), ...d.pipes.map((p) => p.label || null)], out = await texts(flat);
    let k = 0;
    const t = { nodes: d.nodes.map((n) => n.rows.map((q) => { const s = out[k++]; return q.title ? `${q.title} ${s}` : s; })), pipes: d.pipes.map(() => out[k++]) };
    const fig = figureFrame("", legend([["lq-ox", "Oxidizer"], ["lq-fuel", "Fuel"], ["lq-hot", "Hot gas"], ["lq-shaft", "Shaft or wire"]]), "liquid-cycle-figure");
    fig.cap.firstChild.replaceChildren(h("span.lq-cap", `${c.title} `, h("span.badge.neutral.lq-screening", { id: "liquid-cycle-label" }, icon("info"), h("span", c.label))));
    fig.body.append(h("div.drawing-frame.lq-centre", fitted((w) => cycleSvg(d, t, w), { min: 460 })));
    const bal = h("table.lq-table", { id: "liquid-balance-table", "aria-label": "Power balance of the pump cycle" }, h("thead", h("tr", h("th", { scope: "col" }, "Power"), h("th.right", { scope: "col" }, "Gives (+), takes (−)"))),
      h("tbody", c.balance.map((x) => h("tr", { dataset: { row: x.id, role: x.role } }, h("th", { scope: "row" }, x.title, x.note ? h("span.lq-note", x.note) : null), h("td.right", shown(x))))));
    return [jacket(c.jacket_note), fig.el, h("div.sheet-cards", panel("Power balance", "liquid-balance", h("div.table-scroll", bal)), panel("In numbers", "liquid-cycle-facts", facts(c.facts))), h("div.sheet-cards", panel("Pumps", "liquid-pumps", across(c.pumps.columns, c.pumps.rows, { id: "liquid-pumps-table", label: "Pumps" })),
      c.turbines.rows.length ? panel("Turbine", "liquid-turbines", across(c.turbines.columns, c.turbines.rows, { id: "liquid-turbines-table", label: "Turbines" })) : null), ...c.warnings.map((w) => banner("warning", w)), comparison()];
  }, () => (pumped() ? [comparison()] : []));
}

// ------------------------------------------------------------------ UX-L7

export function stabilityTab(ctx) {
  let tried = null;
  return sheetOf(ctx, "Stability", "Solve the engine to see its acoustic modes, how near it is to chugging and what it may weigh.", async (r) => {
    const s = r.stability, m = r.mass, chug = h("section.mini-card", { id: "liquid-chugging", "aria-label": "Chugging" });
    tried = null;
    function show(c) {
      const tone = c.stable === null ? "neutral" : c.stable ? "success" : "danger";
      const f = numberInput({ label: "Try a combustion dead time", quantity: "time", units: ["ms", "s"], unit: "ms", value: tried ?? c.dead_time_s, inline: true, id: "liquid-try-dead-time", min: 1e-6, max: 1,
        tip: { definition: "Time from injection to burning. Tried on the solved engine; the project does not change until you keep it", source: "entered" }, onCommit: async (v) => {
          try { const a = await api.post("/v1/liquid/dead-time", { dead_time_s: v }); tried = v; show(a.chugging); } catch (e) { toastError("That dead time could not be tried", e); }
        } });
      chug.replaceChildren(...[h("header.mini-head", h("h3", "Chugging"), h(`span.badge.${tone}`, { id: "liquid-chug-verdict", dataset: { stable: String(c.stable) } }, icon(c.stable === null ? "circle-question-mark" : c.stable ? "circle-check" : "circle-x"), h("span", c.verdict))), facts(c.rows, "liquid-chug-facts"), f,
        tried !== null ? h("div.btn-row", h("button.btn.small", { type: "button", id: "liquid-keep-dead-time", onclick: async () => { ctx.S.inp.stability = { ...(ctx.S.inp.stability || {}), dead_time_s: tried }; ctx.renderInputs(); await ctx.commit("Combustion dead time kept"); } }, icon("save"), "Keep it in the project"), h("span.small.muted", "Tried only: not in the project.")) : null].filter(Boolean));
    }
    show(s.chugging);
    return [h("div.lq-screen-row", screening(s.label)), h("div.sheet-cards", panel("Acoustic modes of the chamber", "liquid-modes", table(s.mode_columns, s.modes, { id: "liquid-modes-table", label: "Acoustic modes" })), chug), h("div.sheet-cards",
      panel("Injector stiffness", "liquid-stiffness", facts(s.stiffness)), panel("Feed lines", "liquid-lines", s.lines.length ? facts(s.lines) : null, s.not_checked.length ? h("p.small.muted", `Not checked, no speed of sound: ${s.not_checked.join(" and ")} line${s.not_checked.length > 1 ? "s" : ""}. Enter it in the Stability card.`) : null)),
    ...s.warnings.map((w) => banner("warning", w)), panel("Dry mass", "liquid-mass", h("div", screening(m.label)), table(m.columns, [...m.rows, { id: "total", title: "Total", mass_kg: m.total_kg }], { id: "liquid-mass-table", label: "Dry mass by part" }), h("p.small.muted", m.note))];
  });
}
