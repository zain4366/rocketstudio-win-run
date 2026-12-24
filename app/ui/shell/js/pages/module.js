// Module pages until their task builds them (UX-P4: no dead ends). Each shows the standard frame
// (UX-P1 inputs left, results right; UX-S6, UX-S7) with its UI_SPEC 5 sub-tabs and:
//   input sheet   the project's inputs for the page's modules as compact label/value rows (UX-C1),
//                 grouped, with readable names, so state changes can be made from the page itself
//   results sheet the page's headline numbers (UX-P2; "—" until solved), its main figure frame with
//                 the next step, and a title block (project, module, state, units, revision)
// Solve states come from the T5 stale graph (UX-X1: Stale badge, values dimmed, "Solve again").
import { h, icon } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, pageWarnings } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput } from "../components/inputs.js";
import { kpi } from "../components/kpi.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge, warningBadge } from "../components/badge.js";
import { banner, toastError } from "../components/toast.js";
import { project, pageState, setInput, moduleData, openDemo, STATE_TEXT } from "../project.js";
import { prefs, onPrefs } from "../prefs.js";

// Quantity from the SI suffix of an input name (PLAN 9 data formats: units in names)
const SUFFIX = [["_m_s", "speed"], ["_Pa", "pressure"], ["_Ns", "impulse"], ["_kg", "mass"], ["_K", "temperature"],
  ["_N", "thrust"], ["_s", "time"], ["_m", "length"], ["_rad", "angle"]];
export const quantityOfKey = (k) => (SUFFIX.find(([s]) => k.endsWith(s)) || [null, "ratio"])[1];

const MODULE_LABEL = { thermo: "Propellant point", solid: "Motor", hybrid: "Motor", liquid: "Engine", nozzle: "Nozzle",
  design: "Rocket", aero: "Aerodynamics", recovery: "Recovery", structures: "Structure", flight: "Flight", mc: "Monte Carlo",
  cfd: "Case", opt: "Optimiser", test_data: "Test", motor_library: "Library" };

/** "throat_diameter_m" -> "Throat diameter"; "core_m" -> "Core" (unit suffix dropped: the unit is shown beside the value) */
export function humanize(key) {
  const suf = SUFFIX.find(([s]) => key.endsWith(s));
  const base = (suf ? key.slice(0, -suf[0].length) : key).replace(/_/g, " ").trim();
  return base ? base[0].toUpperCase() + base.slice(1) : key;
}

function leaves(obj, prefix = "") {
  const out = [];
  for (const [k, v] of Object.entries(obj || {})) {
    const p = prefix ? `${prefix}.${k}` : k;
    if (typeof v === "number") out.push([p, v]);
    else if (v && typeof v === "object" && !Array.isArray(v)) out.push(...leaves(v, p));
  }
  return out;
}

/** The generic input sheet: the project's numeric inputs of the page's modules as label/value rows
 *  (UX-C1). Also used by a built page while the project holds inputs it cannot edit as its own
 *  form (the gallery demo keeps placeholder inputs for some modules). Returns {render, reset}. */
export function genericInputSheet(id, p, inputsHost) {
  const fieldMap = new Map();
  let shape = "";
  async function renderInputs() {
    const mods = (p.modules || []).filter((m) => project.status && project.status.modules[m]);
    const datas = [];
    for (const m of mods) {
      try { datas.push([m, await moduleData(m)]); } catch (_) { /* module vanished */ }
    }
    const newShape = JSON.stringify(datas.map(([m, d]) => [m, leaves(d.inputs).map(([k]) => k)]));
    if (newShape === shape && fieldMap.size) {
      // same inputs: update values in place, never under the user's cursor (keeps focus, UX-P5)
      for (const [m, d] of datas) {
        for (const [path, v] of leaves(d.inputs)) {
          const f = fieldMap.get(`${m}|${path}`);
          if (f && !f.contains(document.activeElement) && f.getValue() !== v) f.setValue(v);
        }
      }
      return;
    }
    shape = newShape;
    fieldMap.clear();
    inputsHost.replaceChildren();
    const withInputs = datas.filter(([, d]) => leaves(d.inputs).length);
    if (!withInputs.length) {
      inputsHost.append(h("div.sheet-note",
        h("p", datas.length ? `This project has a ${p.title.toLowerCase()} entry with no numeric inputs yet.`
          : `No ${p.title.toLowerCase()} in this project yet. Its input sheet arrives in ${p.task}.`),
        h("button.btn", { type: "button", onclick: () => openDemo().then(() => setLastAction("Opened the gallery demo project")).catch((e) => toastError("Could not open the demo", e)) },
          icon("folder-open"), "Open the demo project")));
      return;
    }
    for (const [m, data] of withInputs) {
      // one section per group of inputs (top-level numbers first, then each nested object)
      const groups = new Map();
      for (const [path, v] of leaves(data.inputs)) {
        const parts = path.split(".");
        const g = parts.length > 1 ? humanize(parts[0]) : (MODULE_LABEL[m] || humanize(m));
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g).push([path, v]);
      }
      for (const [g, items] of groups) {
        const fields = items.map(([path, v]) => {
          const leaf = path.split(".").pop();
          const int = Number.isInteger(v) && quantityOfKey(leaf) === "ratio";
          const f = numberInput({
            label: humanize(leaf), quantity: quantityOfKey(leaf), value: v, inline: true, sig: int ? Math.max(1, String(Math.abs(v)).length) : undefined, units: int ? ["1"] : undefined,
            id: `in-${id}-${m}-${path.replace(/\W/g, "_")}`,
            tip: { definition: `Project input ${m}.${path}; the file stores it in SI`, source: "project file" },
            onCommit: async (val) => { try { await setInput(m, path, val); setLastAction(`${humanize(leaf)} changed`); } catch (e) { toastError("Could not change the input", e); } },
          });
          fieldMap.set(`${m}|${path}`, f);
          return f;
        });
        inputsHost.append(card({ title: g, body: fields, getValues: () => data.inputs }));
      }
    }
  }
  return { render: renderInputs, reset: () => { shape = ""; fieldMap.clear(); } };
}

export function modulePage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const resultsHost = h("div.sheet");
  const frame = pageFrame(id, { tabs: p.tabs || [], inputs: inputsHost, results: resultsHost });
  const pg = { el: frame.el, frame, tab: (p.tabs || [])[0] || null };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);
  let lastRev = -1;
  const sheet = genericInputSheet(id, p, inputsHost);
  const renderInputs = sheet.render;

  // ------------------------------------------------------------------ results sheet
  const kpis = (p.kpis || []).map((label) => kpi({ label, value: null, kind: "ratio" }));
  const kpiRow = h("div.kpi-row.sheet-kpis", kpis);
  const figBody = h("div.figure-body");
  const figure = h("figure.sheet-figure", h("figcaption.figure-cap", h("span", p.figure || "Results")), figBody);
  const titleBlock = h("table.title-block", { "aria-label": "Title block" });
  const bannerHost = h("div.sheet-banner");
  resultsHost.append(bannerHost, kpiRow, figure, titleBlock);

  function renderTitleBlock(st, s) {
    const rows = [["Project", (st && st.name) || "Untitled"], ["Module", p.title], ["State", STATE_TEXT[s] || "not started"],
      ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"], ["Solver", p.task ? `arrives in ${p.task}` : "—"]];
    titleBlock.replaceChildren(h("tbody", rows.map(([k, v]) => h("tr", h("th", { scope: "row" }, k), h("td", v)))));
  }

  function render(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    const warn = (st && (p.modules || []).flatMap((m) => ((st.modules[m] || {}).why || []).map((w) => ({ severity: "note", what: `${m}: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" })))) || [];
    stateRow.append(pageWarnings(id, warn.length, () => openDrawer("warnings", warningsPanel({ warnings: warn,
      methods: ["Solve states from the T5 stale graph (input hashes)"], leftOut: [`${p.title} solver (built in ${p.task})`] }))));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale");
    kpis.forEach((k) => k.update({ stale: s === "stale" }));
    bannerHost.replaceChildren();
    if (s === "stale") {
      bannerHost.append(banner("warning", "Inputs changed since these results were computed. They are dimmed until you solve again.",
        { action: "Why?", onAction: () => openDrawer("warnings", warningsPanel({ warnings: warn })) }));
    }
    const hasResult = s === "solved" || s === "stale";
    figBody.replaceChildren(emptyState({ iconName: p.icon,
      text: hasResult ? `The project holds a ${s} ${p.title.toLowerCase()} result. Its plots are drawn here once the ${p.task} page is built.`
        : `${p.figure || "Results"} appear here after you solve. The solver for this page arrives in ${p.task}.`,
      action: hasResult ? null : "Open the demo project", onAction: () => openDemo().then(() => setLastAction("Opened the gallery demo project")).catch((e) => toastError("Could not open the demo", e)),
      secondary: "Read how it works", onSecondary: () => { location.hash = "#/help"; } }));
    renderTitleBlock(st, s);
    if (st && st.revision !== lastRev) { lastRev = st.revision; renderInputs(); }
  }
  onPrefs((pp, changed) => { if (changed.includes("unit_system")) renderTitleBlock(project.status, pageState(p.modules)); });
  pg.onState = render;
  pg.onVisible = (on) => { if (on) render(project.status); };
  return pg;
}
