// Aerodynamics page (T12; UI_SPEC 5.10; UX-AE1 to AE3; AER-01 to 03, 05 to 08). The T6 layout: page
// header with the verification badge and warnings, the condition and the flight's sources on the left,
// five result sheets on the right:
//   Components      (UX-AE1) CN_alpha, CP and CD of every component at the chosen Mach, alpha and roll rate
//                   (sliders), with the rocket's totals, margins, dynamic stability and the warnings
//   Sweep           (UX-AE2) any coefficient against Mach, alpha or roll rate, exported as CSV; the source the
//                   flight uses for each curve (built-in estimate, an imported table (AER-04, T22), or the body's pressure
//                   drag from Flowfield Studio (T29))
//   Drag breakdown  (UX-AE3) friction, pressure and base drag stacked against Mach, power off or on, with
//                   the subsonic / transonic (ESTIMATE) / supersonic regions marked
//   High angle      (AER-09, T22) CP and CN against the angle of attack (aero_extensions.js)
//   Roll and wind   (AER-10, AER-11, T22) roll from a fin misalignment, weathercocking (aero_extensions.js)
// Every number comes from rocketstudio.aero through the sidecar (/v1/aero/*): the page computes nothing.
import { digits, h, icon, debounce } from "../dom.js";
import { pageFrame, setLastAction, pageWarnings } from "../shell.js";
import { card } from "../components/card.js";
import { sliderPair, segmented, numberInput } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { verifyBadge, warningBadge } from "../components/badge.js";
import { kpi } from "../components/kpi.js";
import { closePlots, plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { refresh, onProject } from "../project.js";
import { importBox, addonTable, extensionSheets } from "./aero_extensions.js";

const COEFFS = [["cna", "CN_alpha", "1/rad"], ["cp_x_m", "CP from the nose tip", "m"], ["cd", "CD (power off)", ""],
  ["cd_power_on", "CD (power on)", ""], ["cn", "CN", ""], ["roll_forcing", "Roll forcing coefficient", ""],
  ["roll_damping", "Roll damping coefficient", ""]];
const VARS = [["mach", "Mach", "", 0.05, 2.0], ["alpha", "Angle of attack", "deg", 0, 15], ["roll_rate", "Roll rate", "rad/s", 0, 100]];

function figure(caption, tools = null) {
  const body = h("div.figure-fill");
  return { el: h("figure.sheet-figure.sheet-figure-auto", h("figcaption.figure-cap", h("span", caption), tools ? h("span.figure-tools", tools) : null), body), body };
}

const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };

export function aeroPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i > 0 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badgeHost = h("div.state-badges");
  frame.badgeRow.prepend(badgeHost);
  const S = { cond: { mach: 0.3, alpha_deg: 0, roll_rate: 0, crosswind_m_s: 0, altitude_m: 0 }, configuration: null, state: null,
    result: null, sweep: { variable: "mach", start: 0.05, stop: 2.0, points: 40, coeff: "cd", rows: null, csv: null }, power: "off", tab: p.tabs[0] };

  // ------------------------------------------------------------------ inputs: condition, configuration, sources
  const run = debounce(() => analyze(), 150);
  const setC = (k) => (v) => { S.cond[k] = v; run(); };
  const machS = sliderPair({ label: "Mach number", min: 0.05, max: 3, step: 0.01, value: 0.3, id: "aero-mach", onInput: setC("mach") });
  const alphaS = sliderPair({ label: "Angle of attack", min: 0, max: 20, step: 0.5, value: 0, unit: "deg", id: "aero-alpha", onInput: (v, raw) => { S.cond.alpha_deg = raw; run(); } });
  const rollS = sliderPair({ label: "Roll rate", min: 0, max: 200, step: 1, value: 0, unit: "rad/s", id: "aero-roll", onInput: (v, raw) => { S.cond.roll_rate = raw; run(); } });
  const windS = sliderPair({ label: "Crosswind (wind-induced angle)", min: 0, max: 15, step: 0.5, value: 0, unit: "m/s", id: "aero-wind", onInput: (v, raw) => { S.cond.crosswind_m_s = raw; run(); } });
  const altIn = numberInput({ label: "Altitude", quantity: "altitude", value: 0, id: "aero-alt", min: -500, max: 20000, onCommit: (v) => { S.cond.altitude_m = v || 0; run(); } });
  const cfgSel = h("select.text-field", { id: "aero-config", "aria-label": "Flight configuration" });
  cfgSel.addEventListener("change", () => { S.configuration = cfgSel.value || null; run(); });
  const field = (label, el, forId) => h("div.field", h("label.field-label", { for: forId }, label), el);
  const srcHost = h("div", { id: "aero-sources" });
  const imp = importBox((st) => { S.state = st; renderSources(st); S.sweep.rows ? runSweep() : drawSweep(); });
  inputsHost.append(
    card({ title: "Flight condition", id: "aero-condition", collapsible: false, body: [machS, alphaS, rollS, windS, altIn] }),
    card({ title: "Configuration", id: "aero-configuration", collapsible: false, body: [field("Flight configuration", cfgSel, "aero-config"),
      h("p.muted.small", "Stages that fly in the configuration; margins use its motors when the project gives their masses.")] }),
    card({ title: "Source used by flight (UX-AE2)", id: "aero-source-card", collapsible: false, body: [srcHost, imp.el] }));

  function renderSources(st) {
    imp.render(st);
    const focused = srcHost.contains(document.activeElement) ? document.activeElement.id : null;   // the redraw keeps the keyboard's place
    srcHost.replaceChildren(...["cd", "cna"].map((curve) => {
      const name = curve === "cd" ? "Drag coefficient" : "Normal force (CN_alpha, CP)";
      return h("fieldset.aero-src", h("legend.field-label", name), ...st.sources.map((s) => {
        const rid = `aero-src-${curve}-${s.id}`;
        const has = s.available && (!s.curves || s.curves[curve]);
        const r = h("input", { type: "radio", name: `aero-src-${curve}`, id: rid, value: s.id, disabled: !has, checked: st.flight_source[curve] === s.id });
        r.addEventListener("change", async () => {
          try { S.state = await api.post("/v1/aero/source", { ...st.flight_source, [curve]: s.id }); renderSources(S.state); await refresh(); setLastAction(`Flight uses ${s.label} for ${name}`); }
          catch (e) { toastError("The source was not changed", e.info || { message: e.message }); renderSources(st); }
        });
        const why = !has && s.why && s.why[curve];                             // T29: why the flow field cannot give this curve yet, or ever
        if (why) r.setAttribute("aria-describedby", `${rid}-why`);
        return [h("div.radio-row", r, h("label", { for: rid }, s.available && !has && !why ? `${s.label} (no such column)` : s.label)), why ? h("p.muted.small.aero-why", { id: `${rid}-why` }, `Not available: ${why}.`) : null];
      }).flat().filter(Boolean));
    }), ...flowNote(st));
    if (focused) document.getElementById(focused)?.focus();
  }

  /** T29 (AER-04): what the drag table from Flowfield Studio holds, and a warning when the rocket's outside is another one now. */
  function flowNote(st) {
    const f = st.cfd;
    if (!f) return [];
    return [h("p.muted.small", { id: "aero-cfd-note" }, `From Flowfield Studio: the body's pressure drag at ${f.rows} Mach numbers (${digits(f.mach[0], 3)} to ${digits(f.mach[f.rows - 1], 3)}) in place of the build-up's own; friction, fins, base and lugs stay the build-up's. Outside that range the end values are held. `, h("a", { href: "#/flowfield" }, "Open Flowfield Studio")),
      f.other_shape ? banner("warning", "The rocket's outside changed since this drag table was worked out. Run the sweep again in Flowfield Studio and send it here.") : null].filter(Boolean);
  }

  // ------------------------------------------------------------------ sheets
  const empty = (sheet, st) => sheet.replaceChildren(emptyState({ iconName: "rocket", text: `${st.why || "The project has no rocket yet"}. ${st.fix || ""}`,
    action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } }));
  const comp = { kpis: h("div.kpi-row", { id: "aero-kpis" }), table: figure("Components (UX-AE1)"), dyn: figure("Stability"), warn: figure("Warnings and basis") };
  sheets.Components.append(comp.kpis, comp.table.el, comp.dyn.el, comp.warn.el);
  const sw = { controls: h("div.aero-sweep-controls", { id: "aero-sweep-controls" }), fig: figure("Sweep (UX-AE2)"), host: h("div") };
  sheets.Sweep.append(sw.controls, sw.fig.el);
  const dr = { fig: figure("Drag breakdown against Mach (UX-AE3)") };
  sheets["Drag breakdown"].append(dr.fig.el);

  function renderBadges() {
    const r = S.result;
    badgeHost.replaceChildren(...(r ? [verifyBadge(r.badge), pageWarnings(id, (r.warnings || []).length, () => frame.setTab(0))] : (pageWarnings(id, 0), [])));
  }

  function renderComponents() {
    const r = S.result;
    if (!r) return;
    const t = r.table;
    // T17 HLP-07 UI: the method's name and references for the credibility popover
    const cred = { badge: r.badge, method_id: "aero.barrowman", method_title: (r.method || {}).name, reference: ((r.method || {}).references || []).join("; ") || undefined };
    comp.kpis.replaceChildren(
      kpi({ label: "CN_alpha (1/rad)", value: r.cna, kind: "ratio", credibility: cred, id: "aero-kpi-cna" }),
      kpi({ label: "CP from the nose tip", value: r.cp_x_m, kind: "length", credibility: cred, id: "aero-kpi-cp" }),
      kpi({ label: S.cond.alpha_deg ? `Stability margin at launch, ${S.cond.alpha_deg} deg` : "Stability margin at launch", value: r.margin_cal.launch, kind: "stability", credibility: cred, id: "aero-kpi-margin" }),
      kpi({ label: `CD at Mach ${S.cond.mach}`, value: t.total.cd, kind: "ratio", credibility: { badge: S.cond.mach >= 0.8 ? "ESTIMATE" : r.badge }, id: "aero-kpi-cd" }));
    comp.table.body.replaceChildren(dataTable({ id: "aero-table", label: "Component analysis", height: 300, filename: "aero_components.csv",
      columns: [{ key: "name", label: "Component", width: 190 }, { key: "type", label: "Type", width: 130 },
        { key: "cna", label: "CN_alpha", unit: "1/rad", numeric: true, sig: 4 }, { key: "cp_x_m", label: "CP", unit: "m", numeric: true, sig: 4 },
        { key: "cd", label: "CD", numeric: true, sig: 3 }, { key: "cd_friction", label: "Friction", numeric: true, sig: 3 },
        { key: "cd_pressure", label: "Pressure", numeric: true, sig: 3 }, { key: "cd_base", label: "Base", numeric: true, sig: 3 },
        { key: "roll_forcing", label: "Roll forcing", numeric: true, sig: 3 }, { key: "roll_damping", label: "Roll damping", numeric: true, sig: 3 },
        { key: "badge", label: "Badge", width: 150 }],
      rows: t.rows.map((x) => ({ ...x, badge: x.badge })) }));
    const d = r.dynamic;
    const lines = [["Margin at burnout", r.margin_cal.burnout, "cal"], ["Static margin at launch, alpha 0", r.margin_cal.launch_alpha0, "cal"],
      ["Natural frequency (pitch)", d.omega_n_rad_s, "rad/s"],
      ["Damping ratio (pitch)", d.damping_ratio, ""], ["Reynolds number", t.reynolds, ""]];
    if (r.through_burn) lines.push(["Lowest margin through the burn", r.through_burn.min_margin_cal, "cal"]);
    if (r.wind) lines.push([`Margin at the wind angle (${r.wind.alpha_deg.toFixed(1)} deg)`, r.wind.margin_cal, "cal"]);
    comp.dyn.body.replaceChildren(h("dl.inspector-dl", { id: "aero-stability" }, ...lines.flatMap(([k, v, u]) =>
      [h("dt", k), h("dd.mono", v === null || v === undefined ? "—" : `${digits(v)}${u ? ` ${u}` : ""}`)])),
    r.mass.with_motors ? "" : h("p.muted.small", "No motor masses in the project for this configuration: margins are for the rocket without its motor (motors are linked to mounts in T13)."));
    const ws = (r.warnings || []).map((w) => ({ severity: w.code && w.code.startsWith("ESTIMATE") ? "note" : "warning", what: w.message, why: w.code }));
    comp.warn.body.replaceChildren(warningsPanel({ warnings: ws, methods: r.method.references, leftOut: r.method.effects_left_out }));
  }

  function renderSweepControls() {
    const varSeg = segmented({ label: "Sweep variable", small: true, value: S.sweep.variable, options: VARS.map(([v, l]) => [v, l]),
      onChange: (v) => { const d = VARS.find((x) => x[0] === v); Object.assign(S.sweep, { variable: v, start: d[3], stop: d[4] }); renderSweepControls(); } });
    varSeg.id = "aero-sweep-var";
    const coeff = h("select.text-field", { id: "aero-sweep-coeff", "aria-label": "Coefficient" }, COEFFS.map(([k, l]) => h("option", { value: k }, l)));
    coeff.value = S.sweep.coeff;
    coeff.addEventListener("change", () => { S.sweep.coeff = coeff.value; drawSweep(); });
    const num = (k, label) => { const i = h("input.num-field", { id: `aero-sweep-${k}`, type: "text", value: String(S.sweep[k]), "aria-label": label });
      i.addEventListener("change", () => { const v = parseFloat(i.value); if (Number.isFinite(v)) S.sweep[k] = v; else i.value = String(S.sweep[k]); }); return h("label.inline-field", label, i); };
    const runBtn = h("button.btn.primary", { type: "button", id: "aero-sweep-run", onclick: () => runSweep() }, icon("play"), "Run sweep");
    const csvBtn = h("button.btn", { type: "button", id: "aero-sweep-csv", disabled: !S.sweep.csv, onclick: () => exportCsv() }, icon("download"), "Export CSV");
    sw.controls.replaceChildren(varSeg, num("start", "From"), num("stop", "To"), num("points", "Points"), h("label.inline-field", "Coefficient", coeff), runBtn, csvBtn);
  }

  async function runSweep() {
    try {
      const r = await api.post("/v1/aero/sweep", { variable: S.sweep.variable, start: S.sweep.start, stop: S.sweep.stop, points: S.sweep.points,
        configuration: S.configuration, mach: S.cond.mach, alpha_deg: S.cond.alpha_deg, roll_rate: S.cond.roll_rate, altitude_m: S.cond.altitude_m });
      S.sweep.rows = r.rows;
      S.sweep.csv = r.csv;
      S.sweep.overlays = r.overlays || [];
      renderSweepControls();
      drawSweep();
      setLastAction(`Sweep of ${r.rows.length} points against ${S.sweep.variable}`);
    } catch (e) { sw.fig.body.replaceChildren(banner("error", `The sweep failed: ${errText(e)}`)); }
  }

  function drawSweep() {
    const rows = S.sweep.rows;
    closePlots(sw.fig.body);
    if (!rows) { sw.fig.body.replaceChildren(emptyState({ iconName: "chart-line", text: "Choose a variable and a range, then run the sweep.", action: "Run sweep", onAction: runSweep })); return; }
    const v = VARS.find((x) => x[0] === S.sweep.variable);
    const xKey = { mach: "mach", alpha: "alpha_deg", roll_rate: "roll_rate" }[v[0]];
    const c = COEFFS.find((x) => x[0] === S.sweep.coeff);
    // UX-AE2 (T22): every source that has this curve, on one plot; the flight's own choice is named under it
    const over = (S.sweep.overlays || []).filter((o) => Array.isArray(o[c[0]]));
    const fs = (S.state || {}).flight_source || {}, curve = c[0].startsWith("cd") ? "cd" : ["cna", "cp_x_m"].includes(c[0]) ? "cna" : null;
    const label = (id_) => (((S.state || {}).sources || []).find((s) => s.id === id_) || {}).label || id_;
    sw.fig.body.replaceChildren(...[plot({ id: "aero-sweep-plot", title: `${c[1]} against ${v[1].toLowerCase()}${over.length ? "" : " (built-in estimate)"}`, x: { label: v[1], unit: v[2], values: rows.map((r) => r[xKey]) },
      y: { label: c[1], unit: c[2] }, series: [{ label: "Built-in estimate", values: rows.map((r) => r[c[0]]), role: "current" }, ...over.map((o) => ({ label: o.label, values: o[c[0]] }))], height: 340, filename: `aero_${v[0]}.csv`,
      events: v[0] === "mach" ? [{ x: 0.8, label: "transonic (ESTIMATE)" }, { x: 1.2, label: "supersonic" }] : [] }),
    curve ? h("p.muted.small", { id: "aero-sweep-used" }, `The flight uses: ${label(fs[curve])}.`) : null].filter(Boolean));
  }

  async function exportCsv() {
    if (!S.sweep.csv) return;
    try {
      const r = await api.post("/v1/export/save", { filename: `aero_sweep_${S.sweep.variable}.csv`, text: S.sweep.csv });
      toast("success", "Sweep exported", { message: r.path || r.file || "saved" });
      setLastAction("Exported the sweep as CSV");
    } catch (e) { toastError("The CSV was not saved", e.info || { message: e.message }); }
  }

  function renderDrag() {
    const r = S.result;
    if (!r) return;
    const d = S.power === "on" ? r.drag.power_on : r.drag.power_off;
    const fp = d.friction.map((f, i) => f + d.pressure[i]);
    const seg = segmented({ label: "Motor", small: true, value: S.power, options: [["off", "Power off (coasting)"], ["on", "Power on (motor burning)"]],
      onChange: (v) => { S.power = v; renderDrag(); } });
    seg.id = "aero-power";
    closePlots(dr.fig.body);
    dr.fig.body.replaceChildren(seg, plot({ id: "aero-drag-plot", title: `Drag build-up, power ${S.power} (stacked: friction, + pressure, + base)`,
      x: { label: "Mach", unit: "", values: d.mach }, y: { label: "CD", unit: "" },
      series: [{ label: "Friction + pressure + base (total)", values: d.cd, fill: true }, { label: "Friction + pressure", values: fp, fill: true },
        { label: "Friction", values: d.friction, fill: true }], height: 360, filename: `aero_drag_power_${S.power}.csv`,
      events: [{ x: 0.8, label: "transonic: ESTIMATE" }, { x: 1.2, label: "supersonic: ESTIMATE" }] }),
    h("p.muted.small", { id: "aero-drag-note" }, "Protuberances (launch lugs, rail buttons) are in the pressure part. Power on: the burning motors' exit area is taken off the base (Niskanen 2013 p. 50)."),
    ...[addonTable(r.table.rows)].filter(Boolean));
  }

  const ext = extensionSheets({ sheets, page: S });

  // ------------------------------------------------------------------ data flow
  async function load() {
    try { S.state = await api.get("/v1/aero/state"); } catch (e) { sheets.Components.replaceChildren(banner("error", errText(e))); return; }
    const st = S.state;
    if (!st.has_design) { for (const sh of Object.values(sheets)) empty(sh, st); badgeHost.replaceChildren(); srcHost.replaceChildren(); S.result = null; return; }
    sheets.Components.replaceChildren(comp.kpis, comp.table.el, comp.dyn.el, comp.warn.el);
    sheets.Sweep.replaceChildren(sw.controls, sw.fig.el);
    sheets["Drag breakdown"].replaceChildren(dr.fig.el);
    cfgSel.replaceChildren(...(st.configurations.length ? st.configurations : [{ id: "", name: "All stages" }]).map((c) => h("option", { value: c.id || "" }, `${c.name}${c.default ? " (default)" : ""}`)));
    const def = st.configurations.find((c) => c.default);
    if (!S.configuration && def) S.configuration = def.id;
    if (S.configuration) cfgSel.value = S.configuration;
    renderSources(st);
    renderSweepControls();
    if (S.sweep.rows) await runSweep(); else drawSweep();                      // the project moved on: the curves follow it
    await analyze();
  }

  async function analyze() {
    if (!S.state || !S.state.has_design) return;
    try {
      const t0 = performance.now();
      S.result = await api.post("/v1/aero/analyze", { configuration: S.configuration, ...S.cond });
      S.ms = performance.now() - t0;
    } catch (e) { sheets.Components.prepend(banner("error", `The analysis failed: ${errText(e)}`)); return; }
    renderBadges();
    renderComponents();
    renderDrag();
    ext.update(S.tab);
  }

  function show(t) {
    S.tab = t;
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    if (S.state && S.state.has_design) ext.update(t);
  }

  load();
  // T17: the page follows the project (a design edited elsewhere, a project opened): it analyses again when the project's
  // revision moved, on the next show if it is hidden, so its numbers are the report's (verify_T17 R2)
  S.rev = null;
  const followProject = (st) => { const r = st && st.revision; if (r === S.rev) return; S.rev = r; if (!frame.el.hidden) reloadSoon(); else S.dirty = true; };
  const reloadSoon = debounce(() => { S.dirty = false; load(); }, 200);
  onProject(followProject);
  const pg = { el: frame.el, frame, tab: p.tabs[0], state: S, reload: load, ext, importFile: imp.take, onVisible: (on) => { if (on && S.dirty) reloadSoon(); } };
  window.__aero = pg;                       // e2e hook (tools/t12/e2e_T12.cjs); same origin only
  return pg;
}
