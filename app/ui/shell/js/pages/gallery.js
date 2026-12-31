// Hidden UI gallery (UI_SPEC 4 and 11.2): every shared component, UX-C1..C19, in the current theme,
// plus the cross-module frameworks (UX-X1..X7). Reached at #/gallery, from Diagnostics or the
// command palette. Plot and table data here are illustrative, not solved results.
import { h, icon, announce } from "../dom.js";
import { api } from "../api.js";
import { numberInput, sliderPair, segmented, combobox } from "../components/inputs.js";
import { card } from "../components/card.js";
import { kpi } from "../components/kpi.js";
import { stateBadge, verifyBadge, warningBadge, sourceTag } from "../components/badge.js";
import { dataTable, editableTable } from "../components/table.js";
import { plot } from "../components/plot.js";
import { toast, banner } from "../components/toast.js";
import { modal, confirm, showCalculation } from "../components/modal.js";
import { progress, emptyState, warningsPanel, inspector } from "../components/feedback.js";
import { tooltip, fieldTip } from "../components/overlay.js";
import { colormapPicker } from "../components/colormap.js";
import { openCredibility, loadMethods } from "../components/credibility.js";
import { num, fmt } from "../format.js";
import { openDrawer, setLastAction, renderTopbar, shell } from "../shell.js";
import { cheatSheet } from "../shortcuts.js";
import { openPalette } from "../search.js";
import * as jobs from "../jobs.js";
import { project, onProject, openDemo, setInput, pageState, STATE_TEXT } from "../project.js";
import { set as setPrefs, themeChoice, themeNow, THEMES } from "../prefs.js";

function section(id, title, ...content) {
  return h("section.gallery-section", { dataset: { galleryId: id }, "aria-labelledby": `g-${id}` },
    h("h2", { id: `g-${id}` }, h("span.gallery-id", id), title), ...content);
}

// Illustrative curves (a BATES-like thrust trace); deterministic so screenshots compare.
function series(n) {
  const t = new Array(n), F = new Array(n), Fb = new Array(n), pc = new Array(n), m = new Array(n), a = new Array(n);
  let mass = 1.25;
  for (let i = 0; i < n; i++) {
    const x = (2.2 * i) / (n - 1);
    t[i] = x;
    const rise = 1 - Math.exp(-x / 0.04);
    const tail = x < 1.7 ? 1 : Math.exp(-(x - 1.7) / 0.08);
    const prog = 0.9 + 0.25 * Math.sin(Math.PI * Math.min(1, x / 1.7));
    F[i] = 420 * rise * tail * prog + 3 * Math.sin(37 * x);
    Fb[i] = 400 * rise * (x < 1.8 ? 1 : Math.exp(-(x - 1.8) / 0.1)) * (0.95 + 0.15 * Math.sin(Math.PI * Math.min(1, x / 1.8)));
    pc[i] = F[i] * 1.6e4 + 1.0e5;
    mass -= (F[i] / 2100) * (2.2 / (n - 1));
    m[i] = Math.max(0.35, mass);
    a[i] = F[i] / (m[i] + 2.4) - 9.80665;
  }
  return { t, F, Fb, pc, m, a };
}

export function galleryPage() {
  const el = h("div.gallery", { "aria-label": "UI gallery" });
  const pg = { el, primary: null };
  const S = series(2000);
  const cleanup = [];

  // ---- header: theme, accent, density (screenshots switch theme from here as well)
  const themeSel = segmented({ label: "Gallery theme", options: THEMES, value: themeNow(), onChange: (v) => setPrefs(themeChoice(v)) });
  el.append(h("header", h("h1.page-title", "UI gallery"),
    h("p.muted", "Every shared component in the current theme. Hidden page: open it from Diagnostics or the command palette (Ctrl+K). Data here is illustrative."),
    h("div.gallery-row", themeSel,
      h("button.btn", { type: "button", onclick: () => cheatSheet() }, icon("keyboard"), "Shortcuts (?)"),
      h("button.btn", { type: "button", onclick: () => openPalette() }, icon("search"), "Command palette (Ctrl+K)"))));

  // ---- UX-C1 number inputs + state demo (UI_SPEC 11.6 UI side)
  const throat = numberInput({ label: "Throat diameter (demo project: solid)", quantity: "length", value: 0.0125, id: "g-throat",
    min: 0.001, max: 0.2, vmin: 0.005, vmax: 0.05, step: 0.1,
    tip: { symbol: "Dt", definition: "Diameter of the nozzle throat", source: "T5 stale-test pipeline" },
    onCommit: async (v) => {
      if (!project.status || !project.status.modules.solid) await openDemo();
      await setInput("solid", "throat_diameter_m", v);
      setLastAction("solid.throat_diameter_m changed");
    } });
  const pc = numberInput({ label: "Chamber pressure", quantity: "pressure", value: 7.0e6, id: "g-pc", min: 1e5, max: 3e7, vmin: 2e6, vmax: 2e7, step: 0.1,
    tip: { symbol: "pc", definition: "Stagnation pressure in the combustion chamber", source: "user" } });
  const linked = numberInput({ label: "Exit diameter", quantity: "length", value: 0.0559, id: "g-de", linked: "throat diameter and area ratio" });
  const stateList = h("ul.cred-list#g-states");
  const renderStates = (st) => {
    stateList.replaceChildren(...["solid", "design", "aero", "recovery", "flight", "mc", "structures"].map((m) => {
      const s = st && st.modules[m] ? st.modules[m].status : "absent";
      return h("li", { dataset: { module: m, state: s } }, stateBadge(s), h("span.mono", ` ${m}`));
    }));
  };
  cleanup.push(onProject(renderStates));
  el.append(section("UX-C1", "Number input with units",
    h("div.gallery-row",
      h("div.gallery-col", throat, pc, linked,
        h("p.small.muted", "Type a value with any unit (\"4 in\", \"2 in + 5 mm\", \"300 psi\"); arrows step, Shift ×10; the wheel changes the value only while focused.")),
      h("div.gallery-col", card({ title: "State demo (UX-X1)", subtitle: "T5 stale graph through the sidecar", collapsible: false, body: [
        h("div.gallery-row", h("button.btn#g-open-demo", { type: "button", onclick: async () => { await openDemo(); setLastAction("Opened the gallery demo project"); } }, icon("folder-open"), "Open demo project"),
          h("button.btn", { type: "button", onclick: () => import("../shell.js").then((m) => m.doUndo()) }, icon("undo-2"), "Undo")),
        stateList, h("p.small.muted", "Changing the throat marks the solid motor and everything downstream Stale (sidebar dots, badges); Undo restores Solved.")] })))));

  // ---- UX-C2 slider pair, UX-C3 segmented, UX-C4 combobox
  el.append(section("UX-C2", "Slider + input pair", h("div.gallery-row", h("div.gallery-col",
    sliderPair({ label: "Launch rail angle", min: 0, max: 20, step: 0.5, value: 5, unit: "deg", quantity: "angle", id: "g-rail",
      onInput: (si, v) => announce(`Rail angle ${v} degrees`) }),
    sliderPair({ label: "Expansion efficiency", min: 0.8, max: 1, step: 0.005, value: 0.98, id: "g-eff" })))));
  el.append(section("UX-C3", "Segmented control", h("div.gallery-row",
    segmented({ label: "Solid motor mode", options: [["sizing", "Sizing"], ["grain", "Grain definition"]], value: "sizing" }),
    segmented({ label: "Flow model", options: [["frozen", "Frozen"], ["equilibrium", "Equilibrium"]], value: "equilibrium" }))));
  const props = ["APCP (AP/HTPB/Al)", "KNSB (KNO3/sorbitol)", "KNSU (KNO3/sucrose)", "LOX / RP-1", "LOX / LH2", "N2O / HTPB", "N2O / paraffin", "N2O / ABS", "GOX / PMMA", "H2O2 / RP-1", "N2O4 / MMH", "LOX / methane"]
    .map((l, i) => ({ value: `p${i}`, label: l, hint: i < 3 ? "solid" : i > 4 && i < 9 ? "hybrid" : "liquid" }));
  el.append(section("UX-C4", "Select / combobox with search", h("div.gallery-row", h("div.gallery-col",
    combobox({ label: "Propellant", items: props, value: "p3", recent: ["p1", "p5"], id: "g-prop", onChange: (v) => setLastAction(`Propellant ${props.find((p) => p.value === v).label}`) })))));

  // ---- UX-C5 card
  const cardVals = { burn_rate_coeff: 5.13e-5, burn_rate_exp: 0.222 };
  el.append(section("UX-C5", "Card", h("div.gallery-row", h("div.gallery-col",
    card({ title: "Propellant", subtitle: "KNSB, Nakka 2001 law", help: fieldTip({ title: "Propellant card", definition: "Choose the propellant and its burn-rate law.", source: "Help: methods" }),
      body: [h("p.small", "Card body. Collapse with the chevron; the menu offers reset, copy and paste of the values.")],
      onReset: () => toast("info", "Values reset to defaults"), getValues: () => cardVals, setValues: (v) => Object.assign(cardVals, v) }),
    card({ title: "Collapsed card", collapsed: true, body: h("p", "Hidden content") })))));

  // ---- UX-C6 KPIs, UX-C19 uncertainty, UX-C17 credibility
  const kpis = h("div.kpi-row");
  const rng = (() => { let s = 7; return () => { s = (s * 16807) % 2147483647; return s / 2147483647; }; })();
  const samples = Array.from({ length: 500 }, () => 1840 + 42 * Math.sqrt(-2 * Math.log(rng())) * Math.cos(2 * Math.PI * rng()));
  const calc = { title: "Characteristic velocity", formula: "c^* = \\frac{p_c A_t}{\\dot m}",       // TeX since T17 (KaTeX)
    inputs: [{ symbol: "p_c", name: "Chamber pressure", value: 7.0e6, kind: "pressure" }, { symbol: "A_t", name: "Throat area", value: 1.2272e-4, kind: "area" },
      { symbol: "\\dot m", name: "Mass flow", value: 0.4972, kind: "mass_flow" }],
    steps: [{ symbol: "p_c A_t", name: "Throat force term", value: 859.0, kind: "force" }],
    result: { symbol: "c^*", name: "Characteristic velocity", value: 1727.7, kind: "cstar" }, reference: "Sutton & Biblarz, Rocket Propulsion Elements, eq. 3-32 (illustrative numbers)" };
  loadMethods().then((methods) => {
    const m = Object.values(methods)[0];
    const v = m && m.validation.find((x) => x.passed);
    const verified = m && v ? { method_id: m.method_id, badge: "VERIFIED", validation_case: v.case_id, reference: v.reference, error: v.error, tolerance: v.tolerance,
      validated_range: v.range, verification: m.verification, input_sources: { propellants: "library (data/propellants)", of: "user", pc_Pa: "user", eps: "user" } } : null;
    const outside = verified ? { ...verified, badge: "OUTSIDE VALIDATED RANGE", validation_case: null, out_of_range: ["pc_Pa 2.5e+07 outside validated [2e+06, 2e+07]"] } : null;
    const estimate = { method_id: "aero.barrowman", badge: "ESTIMATE", reference: "Barrowman 1967 (planned, T12)", input_sources: { fins: "user" } };
    const motorKpi = kpi({ label: "Motor class", value: null, kind: "thrust", id: "g-kpi-motor" });
    // UX-NF1: class letter + average thrust big ("J 412"), total impulse beside it
    fmt(null, null, { format: "motor", impulse: 1032, thrust: 412.4 }).then((r) => {
      const m = /^(\S+ \S+)\s*\((.*)\)$/.exec(r.text);
      motorKpi.querySelector(".num").textContent = m ? m[1] : r.text;
      motorKpi.querySelector(".kpi-delta").replaceChildren(h("span.kpi-sub", m ? m[2] : ""));
    }).catch(() => {});
    kpis.replaceChildren(
      kpi({ label: "Isp vacuum", value: 311.4, kind: "isp", delta: { baseline: 305.2, better: "higher", label: "baseline" }, credibility: verified, calc, id: "g-kpi-isp" }),
      kpi({ label: "Chamber temperature", value: 3561.2, kind: "temperature", delta: { baseline: 3540, better: "lower", label: "target" }, credibility: outside, id: "g-kpi-tc" }),
      kpi({ label: "Apogee", value: 1843.0, kind: "apogee", mc: { fresh: true, sigma: 42.1, samples }, credibility: estimate, id: "g-kpi-apogee" }),
      kpi({ label: "Apogee (MC stale)", value: 1843.0, kind: "apogee", mc: { fresh: false, sigma: 42.1, samples }, id: "g-kpi-apogee-stale" }),
      motorKpi);
    credRow.replaceChildren(...[verified, outside, estimate].filter(Boolean).map((r) => verifyBadge(r.badge, (a) => openCredibility(a, r))));
  });
  const credRow = h("div.gallery-row#g-cred");
  el.append(section("UX-C6", "KPI cards", kpis, h("p.small.muted", "Click a number for Show calculation (UX-X7); click a badge for its credibility details (UX-C17).")));

  // ---- UX-C7 badges
  el.append(section("UX-C7", "Badges and pills", h("div.gallery-row",
    ...["unsolved", "solving", "solved", "stale", "failed"].map(stateBadge),
    verifyBadge("VERIFIED"), verifyBadge("ESTIMATE"), verifyBadge("OUTSIDE VALIDATED RANGE"),
    warningBadge(0), warningBadge(3), sourceTag("NASA data"), sourceTag("Screening correlation"), sourceTag("User data"))));

  // ---- UX-C10 plots (4 linked), UX-C8 table linked to hover, UX-C18 view as table
  const tableRows = Array.from({ length: 10000 }, (_, i) => {
    const k = Math.floor((i * (S.t.length - 1)) / 9999);
    return { i, t: S.t[k], F: S.F[k], pc: S.pc[k] / 1e6, m: S.m[k], tag: i % 7 === 0 ? "event" : "" };
  });
  const table = dataTable({ id: "g-table", label: "Illustrative motor trace, 10,000 rows", height: 300, filename: "gallery_trace.csv",
    columns: [{ key: "i", label: "#", numeric: true, int: true, width: 80 }, { key: "t", label: "Time", unit: "s", numeric: true }, { key: "F", label: "Thrust", unit: "N", numeric: true },
      { key: "pc", label: "Chamber pressure", unit: "MPa", numeric: true }, { key: "m", label: "Mass", unit: "kg", numeric: true }, { key: "tag", label: "Note" }],
    rows: tableRows });
  const hover = (idx) => table.highlight(Math.round((idx * 9999) / (S.t.length - 1)));
  const plots = [
    plot({ id: "g-plot-thrust", title: "Thrust", x: { label: "Time", unit: "s", values: S.t }, y: { label: "Thrust", unit: "N" },
      series: [{ label: "Current", values: S.F, role: "current" }, { label: "Baseline", values: S.Fb, role: "baseline" }],
      events: [{ x: 0.04, label: "ignition" }, { x: 1.7, label: "tail-off" }], targets: [{ y: 412, label: "target 412 N" }], syncKey: "gallery", onHover: hover, height: 220 }),
    plot({ id: "g-plot-pc", title: "Chamber pressure", x: { label: "Time", unit: "s", values: S.t }, y: { label: "Pressure", unit: "Pa" },
      series: [{ label: "pc", values: S.pc, role: "current" }], syncKey: "gallery", onHover: hover, height: 220 }),
    plot({ id: "g-plot-mass", title: "Vehicle mass", x: { label: "Time", unit: "s", values: S.t }, y: { label: "Mass", unit: "kg" },
      series: [{ label: "Propellant", values: S.m }], syncKey: "gallery", onHover: hover, height: 220 }),
    plot({ id: "g-plot-acc", title: "Acceleration", x: { label: "Time", unit: "s", values: S.t }, y: { label: "Acceleration", unit: "m/s²" },
      series: [{ label: "Axial", values: S.a }], syncKey: "gallery", onHover: hover, height: 220 }),
  ];
  cleanup.push(() => plots.forEach((p) => p.destroy()));
  el.append(section("UX-C10", "Plots (4 linked; UX-X2 linked hover)", h("div.plots-grid", plots),
    h("p.small.muted", "Drag to zoom, wheel to zoom, Shift+drag to pan, double-click or 0 to reset, click to pin; the plot menu exports PNG, SVG, CSV.")));
  el.append(section("UX-C8", "Data table (10,000 rows, virtual scrolling)", table));
  el.append(section("UX-C18", "View as table", h("div.gallery-row",
    h("button.btn#g-view-table", { type: "button", onclick: () => plots[0].handle.viewAsTable() }, icon("table"), "View thrust plot as table"))));

  // ---- UX-C9 editable table
  el.append(section("UX-C9", "Editable table", editableTable({ id: "g-etable", label: "Wind layers",
    columns: [{ key: "alt", label: "Altitude AGL", unit: "m", numeric: true, validate: (v) => (v < 0 ? "Altitude cannot be negative" : "") },
      { key: "speed", label: "Speed", unit: "m/s", numeric: true, validate: (v) => (v < 0 || v > 80 ? "Speed must be 0 to 80 m/s" : "") },
      { key: "dir", label: "From", unit: "deg", numeric: true, validate: (v) => (v < 0 || v >= 360 ? "Direction must be 0 to 359°" : "") }],
    rows: [{ alt: 0, speed: 3, dir: 270 }, { alt: 300, speed: 6, dir: 280 }, { alt: 1000, speed: 11, dir: 290 }] })));

  // ---- UX-C11 toasts, banners, modals
  el.append(section("UX-C11", "Toasts, banners and modals", h("div.gallery-row",
    h("button.btn#g-toast-success", { type: "button", onclick: () => toast("success", "Report exported", { message: "Saved to Downloads" }) }, "Success toast"),
    h("button.btn", { type: "button", onclick: () => toast("info", "Solved in 0.42 s") }, "Info toast"),
    h("button.btn#g-toast-error", { type: "button", onclick: () => toast("error", "Thermochemistry failed", { message: "CEA did not converge", why: "O/F 30 is outside the products' range", fix: "Use O/F below 8" }) }, "Error toast (stays)"),
    h("button.btn#g-confirm", { type: "button", onclick: async () => { const ok = await confirm({ title: "Delete component", message: "Delete the fin set? This can be undone with Ctrl+Z.", confirmLabel: "Delete" }); setLastAction(ok ? "Deleted (demo)" : "Kept"); } }, "Confirm (destructive)")),
  banner("warning", "Mach number above 0.8: the drag model is outside its validated range.", { action: "Why?", onAction: () => openDrawer("warnings", warnPanel()) })));

  // ---- UX-C12 progress (job demo; UX-P6)
  const prog = progress({ label: "Demo job", residuals: true, onCancel: () => current && current.cancel() });
  prog.id = "g-progress";
  let current = null;
  async function startDemo(steps = 40, dt = 0.1) {
    if (current && !current.finished) return current;
    current = await jobs.start("demo.steps", { steps, dt });
    prog.dataset.jobId = current.id;
    let it = 0;
    current.onUpdate((j, ev) => {
      if (ev.type === "progress") it += 1;
      prog.update({ fraction: j.fraction, etaS: j.eta, iteration: it, message: j.message || j.state, residual: 10 ** (-it / 8), state: j.state });
      if (j.finished) setLastAction(`Demo job ${j.state}`);
    });
    return current;
  }
  pg.primary = { text: "Run demo job", run: () => startDemo(40, 0.1) };
  el.append(section("UX-C12", "Progress", h("div.gallery-col",
    h("div.gallery-row", h("button.btn#g-start-job", { type: "button", onclick: () => startDemo(40, 0.1) }, icon("play"), "Start demo job")), prog)));

  // ---- UX-C13 empty state, UX-C14 inspector, UX-C15 tooltips, UX-C16 warnings, UX-C17 credibility, UX-C19
  el.append(section("UX-C13", "Empty state", emptyState({ iconName: "rocket", text: "No motor defined yet. Define a motor first, then run the flight.",
    action: "Define your motor first →", onAction: () => { location.hash = "#/solid"; }, secondary: "Open example", onSecondary: () => toast("info", "Examples arrive in T18 (SH-09)") })));
  el.append(section("UX-C14", "Inspector drawer", h("div.gallery-row",
    h("button.btn#g-inspector", { type: "button", onclick: () => openDrawer("inspector", inspector({ title: "Fin set (illustrative)",
      props: [["Root chord", num(0.12, "length")], ["Tip chord", num(0.05, "length")], ["Span", num(0.09, "length")], ["Mass", num(0.084, "mass")], ["Material", "G10 fibreglass"]] })) },
    icon("panel-right"), "Open inspector"))));
  const tipBtn = h("button.btn#g-tip", { type: "button" }, icon("info"), "Hover or focus me");
  tooltip(tipBtn, fieldTip({ title: "Throat diameter", symbol: "Dt", definition: "Diameter of the nozzle throat.", units: "mm", range: "1 to 200 mm", source: "user" }));
  el.append(section("UX-C15", "Tooltips", h("div.gallery-row", tipBtn, h("span.small.muted", "400 ms delay; placed above the field, below when there is no room; never over the field."))));
  const warnPanel = () => warningsPanel({ warnings: [
    { severity: "error", what: "Throat larger than the port", why: "the port must be larger than the throat for choked flow", where: "g-throat", whereLabel: "Throat diameter", limit: "0-D ballistics assume a port-to-throat ratio above 1" },
    { severity: "warning", what: "Above Mach 0.8", why: "transonic drag is interpolated", where: "g-pc", whereLabel: "Chamber pressure", limit: "drag build-up validated below Mach 0.8" },
    { severity: "note", what: "Erosive burning not modelled", why: "port Mach number is low", limit: "Lenoir–Robillard off" }],
  methods: ["NASA CEA (shifting equilibrium)", "Barrowman stability"], leftOut: ["Two-phase flow losses", "Nozzle erosion"],
  onJump: (id) => { const f = document.getElementById(id); if (f) { f.focus(); f.scrollIntoView({ block: "center" }); } } });
  el.append(section("UX-C16", "Warnings panel (Warnings and basis, SH-05)", h("div.gallery-row", h("div.gallery-col", warnPanel()),
    h("button.btn#g-warnings", { type: "button", onclick: () => openDrawer("warnings", warnPanel()) }, icon("triangle-exclamation-point"), "Open in the drawer"))));
  el.append(section("UX-C17", "Credibility popover", credRow, h("p.small.muted", "Enter on a focused badge opens it; Esc closes.")));
  const sigmaKpi = kpi({ label: "Landing distance", value: 412.0, kind: "altitude", mc: { fresh: true, sigma: 61.5, samples: Array.from({ length: 300 }, (_, i) => 412 + 61.5 * Math.sin(i * 1.7) * Math.cos(i * 0.31)) }, id: "g-kpi-sigma" });
  el.append(section("UX-C19", "Uncertainty on KPIs", h("div.gallery-row", sigmaKpi,
    h("button.btn#g-mc-stale", { type: "button", onclick: (e) => { const st = e.currentTarget.dataset.stale === "1"; e.currentTarget.dataset.stale = st ? "0" : "1"; sigmaKpi.update({ mc: { fresh: st, sigma: 61.5, samples: [] } }); e.currentTarget.textContent = st ? "Mark Monte Carlo stale" : "Mark Monte Carlo fresh"; } }, "Mark Monte Carlo stale")),
  h("p.small.muted", "± 1σ shows only while a fresh Monte Carlo result exists; it is hidden, not dimmed, when stale.")));

  // ---- UX-T5 field colormaps (picker with reverse and range lock)
  el.append(section("UX-T5", "Field colormaps", h("div.gallery-row", colormapPicker({ id: "g-cmap", value: "viridis", min: 0.2, max: 4.5, unit: "Mach",
    onChange: (st) => setLastAction(`Colormap ${st.value}${st.reverse ? ", reversed" : ""}${st.locked ? `, locked ${st.min} to ${st.max}` : ""}`) }),
  h("div.gallery-col", h("p.small.muted", "Perceptually uniform maps for magnitudes, blue–white–red for signed quantities, grey for log density, and Contrail for shock structure. Lock fixes the range across frames.")))));

  // ---- cross-module frameworks
  el.append(section("UX-X", "Cross-module frameworks (UX-X1..X7)", h("div.gallery-row",
    h("button.btn#g-show-calc", { type: "button", onclick: () => showCalculation(calc) }, icon("sigma"), "Show calculation"),
    ...["Use in flight", "Send to Aerodynamics", "Open in CFD", "Add to report"].map((t) => h("button.btn", { type: "button", onclick: () => toast("info", `${t}: wired in the module tasks (UX-X3)`) }, icon("send"), t))),
  h("p.small.muted", "X1 stale flow: the state demo above. X2 linked hover: the four plots and the table. X4 undo/redo: the top bar (100 steps, through the sidecar). X5 units: the unit pill. X6 copy/paste: card menus and tables.")));

  pg.onVisible = (on) => { if (on) renderTopbar(); };
  pg.destroy = () => cleanup.forEach((f) => f());
  return pg;
}
