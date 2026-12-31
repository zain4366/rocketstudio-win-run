// Test Data page (T20; UI_SPEC 5.7; UX-TD1 to TD3; TST-01..07). The T6 layout: page header with state, input sheet on the
// left (records, the active record's motor data and processing), results drawing sheet on the right.
//   Import       wizard: drop a CSV -> first 20 rows -> map columns to quantities and units -> tare and time zero -> confirm (UX-TD1)
//   Results      raw against filtered with burn start/end handles you drag (or move with the arrow keys); reduced KPIs (c*, Cf,
//                Cd, O/F, Isp, total impulse, class) with their residuals; cold-flow Cd (TST-06) (UX-TD2)
//   Calibration  model set-up, before/after overlay against the test, fitted parameters with standard errors and 95 %
//                intervals, "Apply to design" (one undo step), "Export as .eng/.rse" (UX-TD3, TST-04, TST-05, TST-07)
//   Erosion      T21 (TST-08): the throat erosion coefficient from the pressure trace and the throat before and after the firing,
//                with its uncertainty; "Apply to motor" (SOL-12, one undo step)
// Every number comes from rocketstudio.testdata through the sidecar (/v1/testdata/*); the page computes none. Reduce is the
// project solve job of the test_data module (stale graph).
import { h } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, renderTopbar, pageWarnings } from "../shell.js";
import { warningsPanel } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { banner, tabError, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { project, pageState, refresh } from "../project.js";
import { clone, errText } from "./sheet.js";
import { importTab } from "./testdata_import.js";
import { resultsTab } from "./testdata_results.js";
import { calibrationTab } from "./testdata_calibration.js";
import { erosionTab } from "./testdata_erosion.js";

export function testDataPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i > 0 })]));
  const resultsHost = h("div.sheet-stack", Object.values(sheets));
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: resultsHost, onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);
  const S = { view: null, tab: p.tabs[0], perf: { preview_ms: [] } };
  const active = () => (S.view && S.view.records || []).find((r) => r.id === S.view.active) || null;
  const result = () => (S.view && S.view.values && S.view.values.records && active()) ? S.view.values.records[active().id] || null : null;

  async function changeRecord(patch, what, coalesce = null) {
    const r = active();
    if (!r) return false;
    try {
      await api.post("/v1/testdata/record", Object.assign({ record_id: r.id }, patch, coalesce ? { coalesce } : {}));
      await refresh();
      setLastAction(what);
      return true;
    } catch (e) { toastError("Could not change the record", e); return false; }
  }

  const ctx = { id, p, S, sheets, frame, active, result, changeRecord, go: (t) => frame.setTab(p.tabs.indexOf(t)), reload: () => load(true) };
  const tabs = { Import: importTab(ctx), Results: resultsTab(ctx), Calibration: calibrationTab(ctx), Erosion: erosionTab(ctx) };   // T21: Erosion (TST-08)

  // ------------------------------------------------------------------ input sheet: records, the record's motor data, processing
  function num(label, obj, key, quantity, onDone, extra = {}) {
    return numberInput({ label, quantity, value: obj[key], inline: true, id: extra.id, min: extra.min, max: extra.max, units: extra.units, sig: extra.sig,
      tip: { definition: extra.tip || `Test record input ${extra.path || key}; stored in SI`, source: "project file" },
      onCommit: async (v) => { if (v === null || v === undefined) delete obj[key]; else obj[key] = v; await onDone(`${label} changed`); } });
  }

  function recordsCard() {
    const recs = (S.view && S.view.records) || [];
    const body = recs.length ? h("ul.record-list", { id: "td-records" }, recs.map((r) => h("li", { dataset: { record: r.id } },
      h("button.btn.small" + (r.id === S.view.active ? ".primary" : ""), { type: "button", "aria-pressed": String(r.id === S.view.active),
        onclick: async () => { try { await api.post("/v1/testdata/active", { record_id: r.id }); await refresh(); } catch (e) { toastError("Could not select the record", e); } } },
      `${r.name} (${r.kind === "cold_flow" ? "cold flow" : "hot fire"}, ${r.rows} rows)`),
      h("button.btn.small.ghost", { type: "button", "aria-label": `Remove ${r.name}`, onclick: async () => {
        try { await api.post("/v1/testdata/remove", { record_id: r.id }); await refresh(); setLastAction(`Record ${r.name} removed`); } catch (e) { toastError("Could not remove the record", e); } } }, "Remove"))))
      : h("p.small.muted", "No record yet: import a CSV on the Import tab.");
    return card({ title: "Test records", id: "card-td-records", body: [body, h("button.btn.small", { type: "button", onclick: () => ctx.go("Import") }, "Import a record")] });
  }

  function motorCard(r) {
    const m = clone(r.motor || {});
    m.injector = m.injector || {};
    const save = (what) => changeRecord({ motor: m }, what);
    return card({ title: "Motor data for the reduction", id: "card-td-motor", subtitle: "What was fired", body: [
      h("p.small.muted", "What the record alone cannot tell: the reduction uses these for Isp, c*, Cf, Cd and O/F (empty: not reduced)."),
      num("Throat diameter", m, "throat_diameter_m", "length", save, { id: "in-td-throat", min: 1e-4, max: 2 }),
      num("Propellant burned", m, "propellant_mass_kg", "mass", save, { id: "in-td-mp", min: 1e-4, max: 1e5, tip: "Weighed before and after (solid: the grain)" }),
      num("Oxidizer used", m, "oxidizer_mass_kg", "mass", save, { id: "in-td-mox", min: 1e-4, max: 1e5 }),
      num("Fuel burned", m, "fuel_mass_kg", "mass", save, { id: "in-td-mf", min: 1e-4, max: 1e5, tip: "Grain weighed before and after (hybrid)" }),
      h("h4.sub", "Injector (for Cd)"),
      num("Injector flow area", m.injector, "area_m2", "area", save, { id: "in-td-inj-area", min: 1e-9, max: 0.01 }),
      num("Liquid density", m.injector, "density_kg_m3", "density", save, { id: "in-td-inj-rho", min: 1, max: 3000 })] });
  }

  function processingCard(r) {
    const st = clone(r.settings || {});
    st.filter = st.filter || {};
    st.burn = st.burn || {};
    st.tare = st.tare || {};
    const save = (what) => changeRecord({ settings: st }, what);
    return card({ title: "Processing", id: "card-td-processing", subtitle: "Zero, scale, filter and burn times", body: [
      h("div.field", h("span.field-label", "Tare"), segmented({ label: "Tare mode", options: [["auto", "Auto"], ["constant", "Before"], ["linear", "Before and after"], ["none", "None"]],
        value: st.tare.mode || "auto", small: true, onChange: (v) => { st.tare.mode = v; save(`Tare: ${v}`); } })),
      h("div.field", h("span.field-label", "Filter"), segmented({ label: "Filter mode", options: [["auto", "Auto (zero phase)"], ["butterworth", "Cutoff"], ["none", "None"]],
        value: st.filter.mode || "auto", small: true, onChange: (v) => { st.filter.mode = v; save(`Filter: ${v}`); } })),
      num("Filter cutoff", st.filter, "cutoff_hz", "frequency", save, { id: "in-td-cutoff", min: 0.1, max: 1e4, tip: "Second-order Butterworth run forward and back (zero phase); auto: sampling rate / 20 within 2-100 Hz" }),
      num("Burn threshold (fraction of peak)", st.burn, "threshold_fraction", "ratio", save, { id: "in-td-threshold", min: 0.005, max: 0.45 }),
      h("label.check", h("input", { type: "checkbox", id: "in-td-despike", checked: st.despike !== false, onchange: (e) => { st.despike = e.target.checked; save(`Despiking ${e.target.checked ? "on" : "off"}`); } }), "Remove spikes (Hampel)")] });
  }

  function renderInputs() {
    const r = active();
    inputsHost.replaceChildren(...[recordsCard(), r && r.kind !== "cold_flow" ? motorCard(r) : null, r ? processingCard(r) : null].filter(Boolean));
  }

  // ------------------------------------------------------------------ state
  function renderBadges(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    const own = ((S.view && S.view.warnings) || []).map((w) => ({ severity: "warning", what: w, why: "reported by the test-data reduction" }));
    const stale = (st && ((st.modules.test_data || {}).why || []).map((w) => ({ severity: "note", what: `test data: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))) || [];
    const warn = [...own, ...stale];
    stateRow.append(pageWarnings(id, warn.length, () => openDrawer("warnings", warningsPanel({ warnings: warn,
      methods: ["Tare, Hampel despiking, zero-phase Butterworth filter, threshold burn detection", "Trapezoid integrals over the burn",
        "Weighted least squares with Student t intervals"],
      leftOut: ["thermal drift of the load cell during the burn beyond a linear tare", "flow-meter dynamics", "tail-off and ignition in the calibration window (left out on purpose)"] }))));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale" && S.tab !== "Import");
  }

  let lastRev = -1;
  async function load(force = false) {
    const st = project.status;
    if (!st) return;
    if (!force && st.revision === lastRev) return;
    lastRev = st.revision;
    S.view = await api.get("/v1/testdata/view");
    renderInputs();
    for (const t of Object.values(tabs)) t.dirty = true;
  }

  async function onState(st) {
    await load();
    renderBadges(st);               // before the tab's own data: Stale must not wait for it
    await showCurrent();
    renderBadges(st);
    renderTopbar();
  }

  async function showCurrent() {
    const t = tabs[S.tab];
    if (!t) return;
    if (t.dirty) {
      t.dirty = false;
      const sheet = sheets[S.tab];
      try { await t.load(); tabError(sheet, null); } catch (e) { t.dirty = true; tabError(sheet, `This tab could not be read: ${errText(e)}`); }
    }
    if (t.onShow) t.onShow();
  }

  function showTab(t) {
    const prev = tabs[S.tab];
    if (prev && prev.onHide) prev.onHide();
    S.tab = t;
    pg.tab = t;
    for (const [name, el] of Object.entries(sheets)) el.hidden = name !== t;
    showCurrent().then(() => renderBadges(project.status)).catch((e) => toastError("The Test Data page could not update", e));
    renderBadges(project.status);
    renderTopbar();
  }

  Object.defineProperty(pg, "primary", { get() {
    if (!S.view) return { text: "Reduce", disabled: true, reason: "The page is loading" };
    if (!(S.view.records || []).length) return { text: "Reduce", disabled: true, reason: "Import a test record first" };
    const again = pageState(p.modules) === "stale" ? " again" : "";
    return { text: `Reduce${S.view.calibration ? " and calibrate" : ""}${again}`, run: () => jobs.start("project.solve", { module: "test_data" }, "/v1/project/solve") };
  } });

  pg.onState = (st) => { onState(st).catch((e) => toastError("The Test Data page could not update", e)); };
  pg.onVisible = (on) => { if (on) pg.onState(project.status); else if (tabs[S.tab] && tabs[S.tab].onHide) tabs[S.tab].onHide(); };
  pg.ready = load(true).then(() => pg.onState(project.status)).catch((e) => inputsHost.replaceChildren(banner("error", `The test data could not be read: ${errText(e)}`)));
  pg.test = { state: S, tabs, reload: () => load(true).then(() => onState(project.status)) };
  return pg;
}
