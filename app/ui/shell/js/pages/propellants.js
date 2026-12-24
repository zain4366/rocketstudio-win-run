// Propellants page (T7; UI_SPEC 5.2; PRP-01 to PRP-08) in the T6 layout: page header with state,
// grouped input sheet on the left, results drawing sheet on the right (KPI row, figure frames,
// title block). Built from the shared components only (C1 inputs, C3 segmented, C4 combobox,
// C5 cards, C6 KPIs, C7 badges, C8 tables, C10 plots, C12 progress, C13 empty states,
// C14 inspector, C17 credibility).
//   Point    UX-PR1 pair pickers, O/F, Pc, exit condition; UX-PR2 KPI row, chamber/throat/exit
//            table, species (top 15, the rest on request), data-source tag; PRP-08 loss build-up
//   Sweeps   UX-PR3 O/F and Pc sweeps as jobs, optimum O/F marker, Isp(O/F, Pc) heat map
//   Library  UX-PR4 searchable list, inspector with properties and source, custom records
// Every number is formatted by the sidecar (UX-NF1); the page computes nothing.
import { h, icon } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, shell, renderTopbar, pageWarnings } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented, combobox } from "../components/inputs.js";
import { kpi } from "../components/kpi.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge, warningBadge, verifyBadge, sourceTag } from "../components/badge.js";
import { banner, toastError } from "../components/toast.js";
import { dataTable } from "../components/table.js";
import { openCredibility } from "../components/credibility.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { format, onUnits } from "../format.js";
import { project, pageState, moduleData, refresh, STATE_TEXT } from "../project.js";
import { prefs, onPrefs, pageLayout, setPageLayout } from "../prefs.js";
import { sweepsTab } from "./propellants_sweeps.js";
import { libraryTab } from "./propellants_library.js";

const PAGE = "propellants";
const SEA_LEVEL = 101325.0;
export const SOURCE_TAG = { cea: "NASA data", table: "Embedded table", screening: "Screening correlation" };
const MODELS = [["shifting", "Shifting"], ["frozen_chamber", "Frozen (chamber)"], ["frozen_throat", "Frozen (throat)"]];
const FAMILIES = [["liquid", "Liquid"], ["hybrid", "Hybrid"], ["solid", "Solid"], ["custom", "Custom"]];
const LOSS_DEFAULTS = { half_angle_rad: 0.2617993877991494, throat_diameter_m: 0.025, throat_diameter_mean_m: 0.025, time_s: 1.0, lstar_m: 1.0,
  condensed_mol_per_100g: -1, isp_frozen_s: 0 };

// T8: with a solid motor in the project these loss inputs are the motor's own (project data,
// GET /v1/propellants/loss-inputs); the page shows them read-only and keeps no copy in its layout.
const PROJECT_LOSS_KEYS = ["half_angle_rad", "throat_diameter_m", "throat_diameter_mean_m", "time_s", "lstar_m"];

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const names = (comps) => (comps || []).map((c) => [c.name, c.fraction, c.T_K]);
const clone = (x) => JSON.parse(JSON.stringify(x));

/** A figure frame of the results sheet (T6 layout): caption bar and a body. */
export function figureFrame(caption, tools = null) {
  const body = h("div.figure-fill");
  const cap = h("figcaption.figure-cap", h("span", caption), tools ? h("span.figure-tools", tools) : null);
  return { el: h("figure.sheet-figure.sheet-figure-auto", cap, body), body, cap };
}

/** Title block of a sheet (T6 layout): rows of [label, value]. */
export function titleBlock(rows) {
  return h("tbody", rows.map(([k, v]) => h("tr", h("th", { scope: "row" }, k), h("td", v))));
}

/** Source tag + verification badge + the source's own words (UX-PR4, PRP-06). */
export function sourceRow(src, cred) {
  if (!src) return h("div.source-row");
  const kind = src.kind || "cea";
  const badge = src.badge || (cred && cred.badge) || null;
  return h("div.source-row", { dataset: { sourceKind: kind } },
    h("span.muted", "Data source"), sourceTag(SOURCE_TAG[kind] || kind),
    badge ? verifyBadge(badge, cred ? (a) => openCredibility(a, cred) : null) : null,
    h("span.source-text", src.label || "", src.detail ? h("span.muted", ` (${src.detail})`) : null));
}

// T17 Show calculation: the loss build-up's numbers as the calculation's inputs (HLP-02)
const lossCtx = (out) => ({ ideal_isp_s: out.ideal.Isp_vac_s, delivered_isp_s: out.delivered.Isp_vac_s, total_fraction: out.total_fraction });

export function propellantsPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const pointSheet = h("div.sheet", { dataset: { tab: "Point" } });
  const sweepSheet = h("div.sheet", { dataset: { tab: "Sweeps" }, hidden: true });
  const librarySheet = h("div.sheet", { dataset: { tab: "Library" }, hidden: true });
  const resultsHost = h("div.sheet-stack", pointSheet, sweepSheet, librarySheet);
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: resultsHost, onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);

  const S = { lib: null, inp: null, hasModule: false, view: null, viewKey: "", losses: null, tab: "Point", showTrace: false,
    lossInputs: { ...LOSS_DEFAULTS, ...(pageLayout(PAGE).losses || {}) }, lossFrom: { from: "page" } };

  // ------------------------------------------------------------------ library and inputs
  function defaults() {
    const ld = S.lib.liquid_defaults;
    const comp = Object.fromEntries(S.lib.liquids.map((l) => [l.id, l.components]));
    return { propellants: { fuel: clone(comp["RP-1"]), oxidizer: clone(comp.LOX) }, of: ld.pairs["LOX|RP-1"].of_default,
      pc_Pa: ld.pc_default_Pa, eps: ld.eps_default, pe_Pa: null, model: S.lib.model_default || "shifting", ambient_p_Pa: SEA_LEVEL, options: {} };
  }

  function identify() {
    const pr = S.inp.propellants;
    const key = (r) => [names(r.fuel), names(r.oxidizer || [])];
    const mine = [names(pr.fuel), names(pr.oxidizer)];
    for (const [fam, list] of [["solid", S.lib.solids], ["custom", S.lib.custom.propellants]]) {
      const r = list.find((x) => same(key(x), mine));
      if (r) return { family: fam, record: r };
    }
    const liq = (role, comps) => S.lib.liquids.find((l) => l.role === role && same(names(l.components), names(comps)));
    const ox = liq("oxidizer", pr.oxidizer), fu = liq("fuel", pr.fuel);
    if (ox && fu) return { family: "liquid", ox: ox.id, fuel: fu.id };
    const hf = hybridFuels().find((f) => same(names(f.components), names(pr.fuel)));
    if (ox && hf) return { family: "hybrid", ox: ox.id, fuel: hf.id, record: S.lib.hybrid_pairs.find((x) => same(key(x), mine)) };
    return { family: "custom", record: null };
  }

  function hybridFuels() {
    const seen = new Map();
    for (const r of S.lib.hybrid_pairs) {
      const idf = r.fuel[0].name;
      if (!seen.has(idf)) seen.set(idf, { id: idf, components: r.fuel, unavailable: r.status === "unavailable" ? r.reason : null });
    }
    return [...seen.values()];
  }

  let commitSeq = 0;
  async function commit(what) {
    const seq = ++commitSeq;
    try {
      await api.post("/v1/project/inputs", { module: "thermo", inputs: S.inp });
      if (seq === commitSeq) { S.hasModule = true; await refresh(); setLastAction(what); }
    } catch (e) { toastError("Could not change the input", e); }
  }

  function pick(sel) {
    const ld = S.lib.liquid_defaults;
    const comp = Object.fromEntries(S.lib.liquids.map((l) => [l.id, l.components]));
    const inp = S.inp;
    const applyRecord = (r) => {
      inp.propellants = { fuel: clone(r.fuel), oxidizer: clone(r.oxidizer || []) };
      inp.of = r.of_default;
      if (r.pc_default_Pa) inp.pc_Pa = r.pc_default_Pa;
      if (r.eps_default && inp.eps !== null) inp.eps = r.eps_default;
    };
    if (sel.family === "solid" || sel.family === "custom") {
      if (!sel.record) return;
      applyRecord(sel.record);
    } else if (sel.family === "liquid") {
      inp.propellants = { fuel: clone(comp[sel.fuel]), oxidizer: clone(comp[sel.ox]) };
      const d = ld.pairs[`${sel.ox}|${sel.fuel}`];
      if (d) inp.of = d.of_default;
      if (sel.familyChanged) { inp.pc_Pa = ld.pc_default_Pa; if (inp.eps !== null) inp.eps = ld.eps_default; }
    } else {
      const fuel = hybridFuels().find((f) => f.id === sel.fuel);
      const rec = S.lib.hybrid_pairs.find((r) => r.fuel[0].name === sel.fuel && same(names(r.oxidizer), names(comp[sel.ox])));
      if (rec) applyRecord(rec);
      else inp.propellants = { fuel: clone(fuel.components), oxidizer: clone(comp[sel.ox]) };
    }
    renderInputs();
    commit("Propellant changed");
  }

  // ------------------------------------------------------------------ input sheet
  const fields = {};
  function num(label, key, quantity, extra = {}) {
    const f = numberInput({ label, quantity, value: S.inp[key], inline: true, id: `in-prop-${key}`,
      tip: { definition: extra.tip || `Project input thermo.${key}; stored in SI`, source: "project file" }, ...extra,
      onCommit: async (v) => { S.inp[key] = v; await commit(`${label} changed`); } });
    fields[key] = f;
    return f;
  }

  function propellantCard(shownArg) {
    const who = identify();
    const fam = who.family;
    const famSeg = segmented({ label: "Propellant type", options: FAMILIES, value: fam, small: true, onChange: (v) => {
      const first = { liquid: () => ({ family: "liquid", ox: "LOX", fuel: "RP-1", familyChanged: true }),
        hybrid: () => ({ family: "hybrid", ox: "N2O", fuel: hybridFuels()[0].id }),
        solid: () => ({ family: "solid", record: S.lib.solids[0] }),
        custom: () => ({ family: "custom", record: S.lib.custom.propellants[0] || null }) }[v]();
      if (v === "custom" && !first.record) { renderInputs("custom"); return; }
      pick(first);
    } });
    const body = [h("div.field", h("span.field-label", "Type"), famSeg)];
    const shown = shownArg || fam;
    if (shown !== fam) famSeg.setValue(shown);
    const note = [];
    if (shown === "liquid" || shown === "hybrid") {
      const oxItems = S.lib.liquids.filter((l) => l.role === "oxidizer" && (shown === "liquid" ? l.phase === "liquid" || l.id === "N2O" : true))
        .map((l) => ({ value: l.id, label: `${l.id} · ${l.name}` }));
      const fuItems = shown === "liquid" ? S.lib.liquids.filter((l) => l.role === "fuel").map((l) => ({ value: l.id, label: `${l.id} · ${l.name}` }))
        : hybridFuels().map((f) => ({ value: f.id, label: f.id, hint: f.unavailable ? "unavailable" : "" }));
      body.push(combobox({ label: "Oxidizer", items: oxItems, value: who.ox, id: "in-prop-oxidizer", onChange: (v) => pick({ family: shown, ox: v, fuel: who.fuel || fuItems[0].value }) }),
        combobox({ label: "Fuel", items: fuItems, value: who.fuel, id: "in-prop-fuel", onChange: (v) => pick({ family: shown, ox: who.ox || oxItems[0].value, fuel: v }) }));
      if (who.record && who.record.status === "unavailable") note.push(banner("warning", `Unavailable: ${who.record.reason}`));
    } else {
      const list = shown === "solid" ? S.lib.solids : S.lib.custom.propellants;
      if (!list.length) {
        note.push(h("p.small.muted", "No custom propellants yet. Add one in the Library tab; it is saved to a library file you can share."));
      } else {
        body.push(combobox({ label: shown === "solid" ? "Solid propellant" : "Custom propellant", items: list.map((r) => ({ value: r.id, label: r.name || r.id })),
          value: who.record ? who.record.id : null, id: "in-prop-solid", onChange: (v) => pick({ family: shown, record: list.find((r) => r.id === v) }) }));
      }
      if (who.record && who.record.note) note.push(h("p.small.muted", who.record.note));
    }
    const src = who.record ? who.record.source : null;
    if (src) note.push(h("p.small.muted.prop-source", h("strong", "Source: "), src));
    return card({ title: "Propellant selection", id: "card-prop-pair", body: [...body, ...note], getValues: () => S.inp.propellants });
  }

  function operatingCard() {
    const hasOx = S.inp.propellants.oxidizer.length > 0;
    const byEps = S.inp.eps !== null && S.inp.eps !== undefined;
    const exitSeg = segmented({ label: "Exit condition", options: [["eps", "Area ratio"], ["pe", "Exit pressure"]], value: byEps ? "eps" : "pe", small: true,
      onChange: (v) => {
        if (v === "eps") { S.inp.eps = (S.view && S.view.performance && S.view.performance.eps) || 20; S.inp.pe_Pa = null; }
        else { S.inp.pe_Pa = (S.view && S.view.performance && S.view.performance.pe_Pa) || SEA_LEVEL; S.inp.eps = null; }
        renderInputs();
        commit("Exit condition changed");
      } });
    const modelSeg = segmented({ label: "Flow model", options: MODELS, value: S.inp.model, small: true,
      onChange: (v) => { S.inp.model = v; commit("Flow model changed"); } });
    const body = [
      hasOx ? num("Mixture ratio O/F", "of", "ratio", { min: 0, max: 100, kind: "of", tip: "Oxidizer mass over fuel mass" }) : h("p.small.muted", "One reactant: no mixture ratio."),
      num("Chamber pressure", "pc_Pa", "pressure", { min: 1e4, max: 1e8 }),
      h("div.field.inline", h("span.field-label", "Exit condition"), exitSeg),
      byEps ? num("Area ratio Ae/At", "eps", "ratio", { min: 1, max: 1000, tip: "Nozzle exit area over throat area" })
        : num("Exit pressure", "pe_Pa", "pressure", { min: 1, max: 1e7 }),
      num("Ambient pressure", "ambient_p_Pa", "pressure", { min: 0, max: 2e5, tip: "For Isp at ambient; sea-level Isp is always shown in the KPI row" }),
      h("div.field", h("span.field-label", "Flow model"), modelSeg),
    ];
    return card({ title: "Operating point", id: "card-prop-point", body, getValues: () => S.inp, onReset: () => { S.inp = defaults(); renderInputs(); commit("Inputs reset"); } });
  }

  function lossCard() {
    const L = S.lossInputs;
    const fromProject = S.lossFrom.from === "project";
    const f = (label, key, quantity, extra = {}) => {
      if (fromProject && PROJECT_LOSS_KEYS.includes(key)) {
        const el = numberInput({ label, quantity, value: S.lossFrom[key], inline: true, id: `in-loss-${key}`, ...extra,
          linked: "the solid motor of this project", tip: { definition: extra.tip || label, source: "solid motor (project inputs and result)" },
          onCommit: () => {} });
        const field = el.querySelector("input.num-field");
        if (field) { field.readOnly = true; field.setAttribute("aria-readonly", "true"); }
        return el;
      }
      return numberInput({ label, quantity, value: L[key], inline: true, id: `in-loss-${key}`, ...extra,
        tip: { definition: extra.tip || label, source: "loss build-up input (kept with this page's layout)" },
        onCommit: (v) => { L[key] = v; setPageLayout(PAGE, { losses: pageOwned(L) }); renderLosses(); } });
    };
    const note = fromProject ? h("p.small.muted", S.lossFrom.time_s == null
      ? "Throat, half-angle, burn time and L* come from the solid motor of this project. Solve the motor to fill burn time and L*."
      : `Throat, half-angle, burn time and L* come from the solid motor of this project${S.lossFrom.stale ? " (its result is stale)" : ""}.`) : null;
    const xiAuto = S.view && S.view.losses_hint ? S.view.losses_hint.condensed_mol_per_100g : null;
    return card({ title: "Delivered performance inputs", id: "card-prop-losses", collapsed: true, body: [
      f("Nozzle half-angle", "half_angle_rad", "angle", { min: 0, max: 0.785, tip: "Conical exit half-angle for the divergence factor (1 + cos a)/2" }),
      f("Throat diameter", "throat_diameter_m", "length", { min: 1e-4, max: 10 }),
      f("Mean throat diameter", "throat_diameter_mean_m", "length", { min: 1e-4, max: 10, tip: "Burn-averaged throat diameter; equal to the throat diameter when it does not erode" }),
      f("Time from ignition", "time_s", "time", { min: 0, max: 1e4, tip: "Boundary-layer correlation: the wall is colder early in the burn" }),
      f("Characteristic length L*", "lstar_m", "length", { min: 0, max: 1000, tip: "Chamber volume over throat area; sets the particle size estimate" }),
      f("Frozen-flow Isp vacuum", "isp_frozen_s", "specific_impulse", { kind: "isp", min: 0, max: 1000, tip: "For the kinetic loss; 0 = not given (the loss is then left out and the table says so)" }),
      note,
      h("p.small.muted", xiAuto === null || xiAuto === undefined ? "Condensed products: not available from this data source; the two-phase loss is taken as 0."
        : "Condensed products for the two-phase loss are taken from the solved chamber composition."),
    ], onReset: () => { S.lossInputs = { ...LOSS_DEFAULTS }; setPageLayout(PAGE, { losses: pageOwned(S.lossInputs) }); renderInputs(); renderLosses(); } });
  }

  /** The loss inputs the page keeps in its layout: all of them without a solid motor, else only its own. */
  function pageOwned(L) {
    if (S.lossFrom.from !== "project") return L;
    const out = { ...L };
    for (const k of PROJECT_LOSS_KEYS) delete out[k];
    return out;
  }

  async function loadLossFrom() {
    let li;
    try { li = await api.get("/v1/propellants/loss-inputs"); } catch (e) { li = { from: "page" }; }
    const changed = !same(li, S.lossFrom);
    S.lossFrom = li || { from: "page" };
    return changed;
  }

  const sweeps = sweepsTab({ sheet: sweepSheet, getInputs: () => S.inp, getLib: () => S.lib, onChange: () => renderTopbar() });
  const library = libraryTab({ sheet: librarySheet, getLib: () => S.lib, reload: async () => { await loadLibrary(); renderInputs(); },
    use: (rec) => { frame.setTab(0); pick({ family: rec.kind === "solid" && rec.bundled ? "solid" : "custom", record: rec }); } });

  function renderInputs(showFamily) {
    if (!S.lib || !S.inp) return;
    for (const k of Object.keys(fields)) delete fields[k];
    const cards = [];
    if (S.tab === "Library") cards.push(...library.inputCards());
    else {
      cards.push(typeof showFamily === "string" ? propellantCard(showFamily) : propellantCard(), operatingCard());
      if (S.tab === "Sweeps") cards.push(sweeps.inputCard());
      else cards.push(lossCard());
    }
    inputsHost.replaceChildren(...cards);
  }

  // ------------------------------------------------------------------ Point results sheet
  const KPI = [["cstar", "Characteristic velocity", "cstar"], ["Tc", "Chamber temperature", "temperature"], ["Isp_vac", "Isp vacuum", "isp"],
    ["Isp_sl", "Isp sea level", "isp"], ["gamma", "Isentropic exponent", "ratio"], ["M", "Molar mass", "molar_mass"]];
  const kpis = Object.fromEntries(KPI.map(([kid, label, kind]) => [kid, kpi({ label, value: null, kind, id: `prop-kpi-${kid}` })]));
  const kpiRow = h("div.kpi-row.sheet-kpis.kpis-3", Object.values(kpis));
  const bannerHost = h("div.sheet-banner");
  const srcHost = h("div.source-host");
  const stations = figureFrame("Chamber, throat and exit");
  const speciesBtn = h("button.btn.small", { type: "button", id: "prop-trace-toggle" }, "Show trace species");
  const species = figureFrame("Species mole fractions", speciesBtn);
  const lossMethods = h("button.btn.small", { type: "button", id: "prop-loss-methods" }, icon("info"), "Methods and sources");
  const lossFig = figureFrame("Delivered performance: loss build-up", lossMethods);
  const title = h("table.title-block", { "aria-label": "Title block" });
  pointSheet.append(bannerHost, kpiRow, srcHost, stations.el, species.el, lossFig.el, title);
  speciesBtn.addEventListener("click", () => { S.showTrace = !S.showTrace; renderSpecies(); });
  lossMethods.addEventListener("click", () => {
    const L = S.losses;
    openDrawer("warnings", warningsPanel({
      warnings: ((L && L.warnings) || []).map((w) => ({ severity: "note", what: w, why: "loss build-up" })),
      methods: L ? L.rows.map((r) => `${r.title} (${r.label}): ${r.method}. Source: ${r.citation}${r.verified ? "" : ` ${r.transcription}`}`) : [],
      leftOut: L ? L.left_out : [] }));
  });

  async function inUnit(value, kind) {
    if (value === null || value === undefined) return { v: null, unit: "" };
    if (kind === "number") { const r = await format({ format: "number", value, sig: 4 }); return { v: r.text, unit: "" }; }
    const r = await format({ value, kind });
    return { v: r.text, unit: r.unit_text || r.unit || "" };
  }

  let stationSeq = 0;
  async function renderStations() {
    const seq = ++stationSeq;
    const st = S.view && S.view.stations;
    if (!st) { stations.body.replaceChildren(emptyState({ iconName: p.icon, text: "The chamber, throat and exit table appears here after you solve." })); return; }
    const rows = await Promise.all(st.rows.map(async (r) => {
      const cells = await Promise.all(r.values.map((v) => inUnit(v, r.kind)));
      const show = (c) => (c.v === null || c.v === undefined ? "—" : r.unit ? `${c.v} ${r.unit}` : c.v);
      return { property: r.label, chamber: show(cells[0]), throat: show(cells[1]), exit: show(cells[2]) };
    }));
    if (seq !== stationSeq) return;
    stations.body.replaceChildren(dataTable({ id: "prop-stations", label: "Chamber, throat and exit properties", height: 300, filename: "propellant_stations.csv",
      columns: [{ key: "property", label: "Property", width: 220 }, { key: "chamber", label: "Chamber", width: 200 }, { key: "throat", label: "Throat", width: 200 },
        { key: "exit", label: "Exit", width: 200 }], rows }));
  }

  function renderSpecies() {
    const sp = (S.view && S.view.species) || [];
    speciesBtn.hidden = !sp.some((s) => s.trace);
    speciesBtn.textContent = S.showTrace ? "Show top species only" : `Show trace species (${sp.filter((s) => s.trace).length})`;
    speciesBtn.setAttribute("aria-pressed", String(S.showTrace));
    if (!sp.length) {
      species.body.replaceChildren(emptyState({ iconName: "flask-conical", text: S.view && S.view.source && S.view.source.kind !== "cea"
        ? "Species are not available from this data source (they need the equilibrium solver)."
        : "Species mole fractions appear here after you solve." }));
      return;
    }
    const rows = sp.filter((s) => S.showTrace || !s.trace).map((s) => ({ species: s.name, chamber: s.chamber, throat: s.throat, exit: s.exit }));
    species.body.replaceChildren(dataTable({ id: "prop-species", label: `Species mole fractions (${rows.length} of ${sp.length})`, height: 280, filename: "propellant_species.csv",
      columns: [{ key: "species", label: "Species", width: 190 }, { key: "chamber", label: "Chamber", unit: "mol/mol", numeric: true, sig: 4 },
        { key: "throat", label: "Throat", unit: "mol/mol", numeric: true, sig: 4 }, { key: "exit", label: "Exit", unit: "mol/mol", numeric: true, sig: 4 }], rows }));
  }

  let lossSeq = 0;
  async function renderLosses() {
    const seq = ++lossSeq;
    if (!S.view || !S.view.kpis.length) {
      S.losses = null;
      lossFig.body.replaceChildren(emptyState({ iconName: "trending-up", text: "Ideal and delivered Isp appear side by side here after you solve." }));
      return;
    }
    const L = S.lossInputs;
    const xi = L.condensed_mol_per_100g >= 0 ? L.condensed_mol_per_100g : ((S.view.losses_hint || {}).condensed_mol_per_100g || 0);
    const inputs = { divergence: { half_angle_rad: L.half_angle_rad },
      boundary_layer: { throat_diameter_m: L.throat_diameter_m, time_s: L.time_s },
      kinetic: { isp_frozen_s: L.isp_frozen_s > 0 ? L.isp_frozen_s : null },
      two_phase: { condensed_mol_per_100g: xi, lstar_m: L.lstar_m, throat_diameter_m: L.throat_diameter_m },
      erosion: { throat_diameter_m: L.throat_diameter_m, throat_diameter_mean_m: Math.max(L.throat_diameter_m, L.throat_diameter_mean_m) } };
    let out;
    try { out = await api.post("/v1/propellants/losses", { inputs }); } catch (e) {
      if (seq === lossSeq) lossFig.body.replaceChildren(banner("error", `${(e.info && e.info.message) || e.message}${e.info && e.info.fix ? `. ${e.info.fix}` : ""}`));
      return;
    }
    if (seq !== lossSeq) return;
    S.losses = out;
    const rows = out.rows.map((r) => ({ loss: r.title, label: r.label, pct: 100 * r.fraction, disp: r.dIsp_s, method: r.method, source: r.citation }));
    const pair = h("div.kpi-row.sheet-kpis.loss-kpis",
      kpi({ label: "Isp vacuum, ideal", value: out.ideal.Isp_vac_s, kind: "isp", id: "prop-kpi-ideal", calcContext: lossCtx(out) }),
      kpi({ label: "Isp vacuum, delivered", value: out.delivered.Isp_vac_s, kind: "isp", id: "prop-kpi-delivered", credibility: out.credibility, calcContext: lossCtx(out),
        delta: { baseline: out.ideal.Isp_vac_s, better: "higher", label: "ideal" } }),
      kpi({ label: "Isp sea level, delivered", value: out.delivered.Isp_sl_s, kind: "isp", id: "prop-kpi-delivered-sl", credibility: out.credibility, calcContext: lossCtx(out) }),
      kpi({ label: "Total loss, % of ideal", value: 100 * out.total_fraction, kind: "ratio", id: "prop-kpi-loss", calcContext: lossCtx(out) }));
    lossFig.body.replaceChildren(pair,
      dataTable({ id: "prop-losses", label: "Loss build-up, fractions of ideal vacuum Isp", height: 230, filename: "propellant_losses.csv",
        columns: [{ key: "loss", label: "Loss", width: 170 }, { key: "label", label: "Label", width: 110 }, { key: "pct", label: "Loss", unit: "%", numeric: true, sig: 3, width: 120 },
          { key: "disp", label: "ΔIsp", unit: "s", numeric: true, sig: 3, width: 120 }, { key: "method", label: "Method", width: 420 }, { key: "source", label: "Source", width: 520 }], rows }),
      h("p.small.muted", `${out.basis}. Correlation rows are estimates fitted to solid motors; left out: ${out.left_out.join(", ")}.`));
  }

  function renderTitle(st, s) {
    const src = S.view && S.view.source;
    const prov = (S.view && S.view.provenance) || {};
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Propellants: point"], ["State", STATE_TEXT[s] || "not started"],
      ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"],
      ["Data source", src ? (SOURCE_TAG[src.kind] || src.kind) : "—"],
      ["Solver", prov.engines && prov.engines["NASA CEA"] ? `NASA CEA ${prov.engines["NASA CEA"]}` : "NASA CEA, else tables, else screening"]]));
  }

  async function loadView(st, force = false) {
    const key = st ? `${st.revision}|${(st.modules.thermo || {}).status}` : "";
    if (!force && key === S.viewKey) return;
    S.viewKey = key;
    try { S.view = await api.get("/v1/propellants/point"); } catch (e) { S.view = null; }
    if (S.viewKey !== key) return;
    const v = S.view;
    const s = pageState(p.modules);
    for (const [kid] of KPI) {
      const item = v && v.kpis.find((k) => k.id === kid);
      kpis[kid].update({ value: item ? item.value : null, credibility: v && v.credibility ? v.credibility : undefined, stale: s === "stale",
        calcContext: { pc_Pa: S.inp && S.inp.pc_Pa, of: S.inp && S.inp.of, area_ratio: S.inp && S.inp.eps } });   // T17 Show calculation
    }
    srcHost.replaceChildren(sourceRow(v && v.source, v && v.credibility));
    bannerHost.replaceChildren();
    if (s === "stale") bannerHost.append(banner("warning", "Inputs changed since these results were computed. They are dimmed until you solve again."));
    if (v && v.status === "failed" && v.error) {
      bannerHost.append(banner("error", `${v.error.message}${v.error.why ? ` (${v.error.why})` : ""}${v.error.fix ? `. Fix: ${v.error.fix}` : ""}`));
    }
    if (v && v.source && v.source.kind !== "cea") {
      bannerHost.append(banner("info", `Estimate: this result comes from ${v.source.kind === "table" ? "an embedded table" : "a screening correlation"}, not from the equilibrium solver.`));
    }
    await renderStations();
    renderSpecies();
    if (await loadLossFrom()) renderInputs();
    await renderLosses();
    renderTitle(st, s);
    renderBadges(st);
  }

  function renderBadges(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    const stale = (st && ((st.modules.thermo || {}).why || []).map((w) => ({ severity: "note", what: `thermo: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))) || [];
    const own = ((S.view && S.view.warnings) || []).map((w) => ({ severity: "warning", what: w, why: "reported by the data source" }));
    const warn = [...own, ...stale];
    stateRow.append(pageWarnings(id, warn.length, () => openDrawer("warnings", warningsPanel({ warnings: warn,
      methods: [S.view && S.view.source ? `Data source: ${S.view.source.label}` : "NASA CEA (Gordon & McBride, NASA RP-1311), else embedded tables, else a screening estimate (PRP-06)",
        "Solve states from the stale graph (input hashes)"],
      leftOut: ["combustion efficiency", "finite-rate chemistry", "nozzle contour (see the loss build-up for delivered performance)"] }))));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale" && S.tab === "Point");
  }

  // ------------------------------------------------------------------ tabs, primary action, state
  function showTab(t) {
    S.tab = t;
    for (const el of [pointSheet, sweepSheet, librarySheet]) el.hidden = el.dataset.tab !== t;
    renderInputs();
    if (t === "Sweeps") sweeps.onShow();
    if (t === "Library") library.render();
    renderBadges(project.status);
  }

  Object.defineProperty(pg, "primary", { get() {
    if (!S.lib || !S.inp) return { text: "Solve", disabled: true, reason: "The propellant library is loading" };
    const eng = shell.engines.thermo;
    const starting = eng && eng.state === "starting";
    if (S.tab === "Library") return { text: "Solve", disabled: true, reason: "Open the Point or Sweeps tab to compute" };
    if (starting) return { text: "starting…", disabled: true, reason: "Thermochemistry is starting" };
    const before = async () => { if (!S.hasModule) { await api.post("/v1/project/inputs", { module: "thermo", inputs: S.inp }); S.hasModule = true; await refresh(); } };
    if (S.tab === "Sweeps") return { text: "Run sweep", run: async () => { await before(); return sweeps.start(); } };
    const st = pageState(p.modules);
    return { text: st === "stale" ? "Solve again" : "Solve",
      run: async () => { await before(); return jobs.start("project.solve", { module: "thermo" }, "/v1/project/solve"); } };
  } });

  async function loadLibrary() {
    S.lib = await api.get("/v1/propellants/library");
  }

  let lastRev = -1;
  async function onState(st) {
    if (!S.lib) return;
    if (st && st.revision !== lastRev) {
      lastRev = st.revision;
      let inputs = null;
      if (st.modules.thermo && st.modules.thermo.status !== "absent") {
        try { inputs = (await moduleData("thermo")).inputs; } catch (_) { inputs = null; }
      }
      S.hasModule = !!(inputs && inputs.propellants);
      const next = S.hasModule ? { ...defaults(), ...clone(inputs) } : defaults();
      const focusInside = inputsHost.contains(document.activeElement);
      const shapeSame = S.inp && same(S.inp.propellants, next.propellants) && (S.inp.eps === null) === (next.eps === null);
      S.inp = next;
      if (shapeSame && focusInside) {
        // same sheet: update values in place, never under the user's cursor (UX-P5)
        for (const [k, f] of Object.entries(fields)) if (!f.contains(document.activeElement) && f.getValue() !== S.inp[k]) f.setValue(S.inp[k]);
      } else renderInputs();
    }
    await loadView(st);
    renderBadges(st);
  }

  pg.onState = (st) => { onState(st).catch((e) => toastError("The Propellants page could not update", e)); };
  pg.onVisible = (on) => { if (on) pg.onState(project.status); };
  onUnits(() => { renderStations(); });
  onPrefs((pp, changed) => { if (changed.includes("unit_system")) renderTitle(project.status, pageState(p.modules)); });
  pg.ready = loadLibrary().then(() => { S.inp = S.inp || defaults(); renderInputs(); library.render(); pg.onState(project.status); renderTopbar(); })
    .catch((e) => { inputsHost.replaceChildren(banner("error", `The propellant library could not be read: ${(e.info && e.info.message) || e.message}`)); });
  renderStations();
  renderSpecies();
  renderLosses();
  renderTitle(project.status, pageState(p.modules));
  // test hooks for the end-to-end run (same origin only)
  pg.test = { state: S, sweeps, library, reloadView: () => loadView(project.status, true) };
  return pg;
}
