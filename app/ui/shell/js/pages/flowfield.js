// Flowfield Studio (T28; UI_SPEC 5.15; UX-CF1 to CF4, CF6; CFD-01, CFD-02, CFD-06 to CFD-11, SET-07). The T6 layout.
//   Field      the flow of the project's nozzle and its plume: one quantity in colour, to scale, with streamlines, mesh, mirror image, a point and a line to read values from
//   Residuals  how the run went and when it ended, thrust and Mach number along it, forces part by part, where the flow may leave the wall, one-dimensional flow beside it
//   Export     picture, VTK file, values along a line
// The graphics card works the flow out inside this page (cfd/run.js, cfd/solver.js); every number shown beside the picture is the engine's (api/t28.py), worked out once more from the finished field.
// Without a graphics card the engine's own solver takes meshes up to the coarse one. Port flow and the outside of the rocket are named in the case list and are not built yet.
import { h, icon, debounce, digits } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, renderTopbar, pageWarnings, runPrimary, shell } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { kpi } from "../components/kpi.js";
import { plot, closePlots } from "../components/plot.js";
import { COLORMAPS, colormapPicker } from "../components/colormap.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge, warningBadge, verifyBadge } from "../components/badge.js";
import { openCredibility } from "../components/credibility.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { format, num, onUnits } from "../format.js";
import { onPrefs, flush } from "../prefs.js";
import { project, pageState, refresh } from "../project.js";
import { facts } from "./liquid_tabs.js";
import { figureFrame, titleBlock, seriesInUnit, errText } from "./sheet.js";
import { createViewer, cellAt, extent, themeInk } from "../cfd/viewer.js";
import { captions, drawBar, savedPicture } from "../cfd/picture.js";
import * as R from "../cfd/run.js";

const LABEL = "Nonreacting, preliminary";
// value kinds of the quantities (units through the sidecar) and the colours each starts with
const KIND = { mach: "mach", pressure_Pa: "pressure", density_kg_m3: "density", temperature_K: "temperature", speed_m_s: "speed", axial_velocity_m_s: "speed", radial_velocity_m_s: "speed", pressure_coefficient: "ratio", density_gradient: "ratio" };
const MAPS = { mach: "viridis", pressure_Pa: "viridis", density_kg_m3: "grey", temperature_K: "magma", speed_m_s: "cividis", axial_velocity_m_s: "diverging", radial_velocity_m_s: "diverging", pressure_coefficient: "diverging", density_gradient: "contrail" };
const PRESETS = [["draft", "Draft"], ["coarse", "Coarse"], ["medium", "Medium"], ["fine", "Fine"], ["custom", "Own"]];
const N0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }), n0 = (x) => N0.format(Math.round(x));      // made with the module, which loads ahead: the first one takes 10 ms and more
const megabytes = (b) => (b >= 1e9 ? `${(b / 1e9).toFixed(b >= 1e10 ? 0 : 1)} GB` : `${(b / 1e6).toFixed(b >= 1e8 ? 0 : 1)} MB`);
const span = (s) => (s < 1 ? "under a second" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const between = (a, b) => { const x = span(a), y = span(b), u = / (s|min|h)$/; return x === y ? `about ${x}` : (x.match(u) || [])[1] === (y.match(u) || [])[1] ? `${x.replace(u, "")} to ${y}` : `${x} to ${y}`; };

export function flowfieldPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = { Field: h("div.sheet", { dataset: { tab: "Field" } }), Residuals: h("div.sheet", { dataset: { tab: "Residuals" }, hidden: true }), Export: h("div.sheet", { dataset: { tab: "Export" }, hidden: true }) };
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);
  const S = { page: null, inp: null, tab: "Field", est: null, estError: null, card: undefined, cardError: null, where: null, name: "mach", looks: {}, fields: new Map(), stamp: null, unit: {}, streams: null, probe: null, line: null, live: false, plots: null, livePlots: null, picture: null, measured: new Set(), perf: {} };

  // ------------------------------------------------------------------ project writes
  let writes = Promise.resolve();
  function set(patch, what) {
    writes = writes.then(async () => {
      try {
        if (!S.page.inputs) await api.post("/v1/cfd/create", {});
        await api.post("/v1/project/inputs", { module: "cfd", set: patch });
        await refresh();
        setLastAction(what);
      } catch (e) { toastError("Could not change the input", e); await load(); renderInputs(); }
    });
    return writes;
  }
  const number = (label, key, quantity, extra = {}) => numberInput({ label, quantity, value: S.inp[key] ?? null, inline: true, id: `in-cfd-${key}`, ...extra,
    tip: { definition: extra.says || label, source: "project file" }, onCommit: (v) => set({ [key]: v }, `${label} changed`) });
  const choice = (label, key, options, extra = {}) => { const g = segmented({ label, options, value: S.inp[key], small: true, onChange: (v) => (extra.onChange ? extra.onChange(v) : set({ [key]: v }, `${label}: ${options.find(([k]) => k === v)[1]}`)) }); g.id = `in-cfd-${key}`; return h("div.field", h("span.field-label", label), g); };
  const says = (...t) => h("p.small.muted", ...t);

  // ------------------------------------------------------------------ inputs (UX-CF1)
  function caseCard() {
    const c = S.page.choices, z = S.page.nozzle;
    const list = h("div.ff-cases", { role: "radiogroup", "aria-label": "Case", id: "cfd-cases" }, c.sources.map((s) => h("label.ff-case", { class: s.available ? "" : "off" },
      h("input", { type: "radio", name: "cfd-case", value: s.id, checked: s.id === S.inp.geometry_source || null, disabled: !s.available || null, "aria-describedby": s.why ? `cfd-why-${s.id}` : null }),
      h("span", h("span.ff-case-name", s.label), s.why ? h("span.ff-case-why", { id: `cfd-why-${s.id}` }, s.why) : null))));
    const contour = { conical: "Cone", bell: "Bell", tic: "Truncated ideal contour", moc: "Minimum-length contour" }[z.contour], from = { solid: "the solid motor's gas", liquid: "the liquid engine's gas", standalone: "the gas entered on the Nozzle page" }[z.source];
    const source = h("p.small", { id: "cfd-source" }, z.contour ? `${contour}, ${from}. ` : "There is no solved nozzle yet. ", h("a", { href: "#/nozzle" }, "Open the Nozzle page"));
    const out = [list, source, choice("Region", "domain", [["nozzle_plume", "Nozzle and plume"], ["nozzle", "Nozzle alone"]]), choice("Flow", "start", [["steady", "Steady"], ["sudden", "Sudden start"]])];
    if (S.inp.start === "sudden") out.push(number("Follow it for", "t_end_s", "time", { optional: true, auto: S.est && S.est.t_end_s ? S.est.t_end_s : undefined, min: 1e-7, max: 60, unit: "ms", says: "Time after the start at which the run ends; left empty: until the flow has settled" }),
      says("From ambient gas at rest, with chamber conditions at the inlet from the first instant. A real ignition is slower."));
    return card({ title: "Case", id: "card-cfd-case", body: out });
  }

  function conditionsCard() {
    const i = S.inp, z = S.page.nozzle;
    const own = (key, fallback) => (v) => set({ [key.choice]: v, ...(v === key.on && i[key.value] == null ? { [key.value]: fallback } : {}) }, `${key.label} changed`);
    const chamber = { choice: "chamber", on: "own", value: "pc_Pa", label: "Chamber pressure" }, ambient = (v) => set({ ambient: v, ...(v === "altitude" && i.altitude_m == null ? { altitude_m: 0 } : {}), ...(v === "own" && i.ambient_p_Pa == null ? { ambient_p_Pa: z.ambient_p_Pa ?? 101325 } : {}) }, "Surroundings changed");
    return card({ title: "Conditions", id: "card-cfd-conditions", body: [
      choice("Chamber pressure", "chamber", [["average", "Average"], ["highest", "Highest"], ["own", "Own"]], { onChange: own(chamber, z.pc_Pa || 3e6) }),
      i.chamber === "own" ? number("Pressure", "pc_Pa", "pressure", { min: 1e3, max: 1e9 }) : says("From the engine: ", num(i.chamber === "highest" ? z.pc_max_Pa : z.pc_Pa, "pressure"), "."),
      choice("Surroundings", "ambient", [["engine", "The engine's"], ["altitude", "Altitude"], ["own", "Own"]], { onChange: ambient }),
      i.ambient === "altitude" ? number("Altitude", "altitude_m", "altitude", { min: 0, max: 100000 }) : i.ambient === "own" ? number("Ambient pressure", "ambient_p_Pa", "pressure", { min: 0, max: 1e8 }) : says("The pressure the engine was worked out for: ", num(z.ambient_p_Pa, "pressure"), "."),
      number("Ambient temperature", "ambient_T_K", "temperature", { min: 100, max: 1000 }),
      choice("Molar mass of the gas", "gas", [["engine", "The engine's"], ["own", "Own"]], { onChange: (v) => set({ gas: v, ...(v === "own" && i.molar_mass_kg_mol == null ? { molar_mass_kg_mol: 0.024 } : {}) }, "Molar mass changed") }),
      i.gas === "own" ? number("Molar mass", "molar_mass_kg_mol", "molar_mass", { min: 0.002, max: 0.2 }) : null,
      i.domain === "nozzle_plume" ? number("Plume length, exit diameters", "plume_length_d", "ratio", { units: ["1"], optional: true, min: 2, max: 40, says: "How far behind the exit the plume is followed; left empty: 6, and longer when the jet needs it" }) : null].filter(Boolean) });
  }

  function meshCard() {
    const c = S.page.choices;
    const presets = choice("Mesh", "mesh", PRESETS, { onChange: (v) => set({ mesh: v, ...(v === "custom" && S.inp.cells == null ? { cells: (S.est && S.est.cells) || c.presets.medium } : {}) }, `Mesh: ${PRESETS.find(([k]) => k === v)[1]}`) });
    return card({ title: "Mesh", id: "card-cfd-mesh", body: [presets, S.inp.mesh === "custom" ? number("Cells", "cells", "ratio", { units: ["1"], whole: true, sig: 7, min: c.cells[0], max: c.cells[1] }) : null, h("div", { id: "cfd-estimate", "aria-live": "polite" })].filter(Boolean) });
  }

  function solverCard() {
    const c = S.page.choices, laminar = S.inp.model === "laminar";
    const where = segmented({ label: "Worked out by", options: [["gpu", "Graphics card"], ["cpu", "Processor"]], value: byCard() ? "gpu" : "cpu", small: true, onChange: (v) => { S.where = v; renderEstimate(); renderInputs(); renderTopbar(); } });
    where.id = "in-cfd-where";
    return card({ title: "Solver", id: "card-cfd-solver", body: [
      choice("Model", "model", [["euler", "Inviscid"], ["laminar", "Laminar"]]),
      says(laminar ? "With friction and heat conduction, without turbulence. A real motor's boundary layer is turbulent and thicker." : "Without friction. Turbulent flow is not part of this version."),
      S.inp.start === "steady" ? number("Most iterations", "max_iterations", "ratio", { units: ["1"], whole: true, sig: 7, min: 100, max: 200000, says: "A steady run ends here at the latest, as not converged" }) : null,
      S.inp.start === "steady" ? number("Residual falls by, powers of ten", "orders", "ratio", { units: ["1"], sig: 2, min: 4, max: 8, says: "The run has converged when the residual has fallen this far. It also ends when the residual no longer falls and thrust, Mach number and flow stand still" }) : null,
      h("div.field", h("span.field-label", "Worked out by"), where),
      byCard() ? null : says(`The processor takes meshes up to ${n0(c.cpu_cells)} cells and is far slower.`)].filter(Boolean) });
  }

  function cardCard() {
    const body = [h("p", { id: "cfd-adapter" }, S.card === undefined ? "Looking for the graphics card" : S.card ? cardName() : "No graphics card for flow fields")];
    if (S.cardError) body.push(h("div", { id: "cfd-no-adapter" }, banner("warning", errText(S.cardError)), h("button.btn.small", { type: "button", onclick: () => findCard(true) }, "Look again")));
    else if (S.card && S.card.fallback) body.push(banner("warning", "This is a software renderer, not a graphics card: runs take very long. Update the graphics driver."));
    body.push(h("details.ff-help", { id: "cfd-adapter-help" }, h("summary", "How to choose another graphics card"),
      h("p", "Windows decides which card this app gets. On a computer with two cards it is often the slower, power-saving one. To change that:"),
      h("ol", h("li", "Open Windows Settings, System, Display, Graphics."), h("li", "Choose Microsoft Edge WebView2 in the list. If it is not there, add the desktop app ", h("strong", "msedgewebview2.exe"), " from C:\\Program Files (x86)\\Microsoft\\EdgeWebView\\Application, in the folder of its version."), h("li", "Options: High performance. Save."), h("li", "Start this app again. The name above then shows the other card.")),
      h("p.muted", "The app never changes this setting itself. Memory limit: ", h("a", { href: "#/settings?tab=GPU" }, "Settings, GPU"), ".")));
    return card({ title: "Graphics card", id: "card-cfd-gpu", body });
  }

  /** The card as Windows calls it where the driver list tells, with the name the browser gives beside it. */
  function cardName() {
    const m = S.est && S.est.memory.card, known = m && m.bytes && !/smallest/.test(m.from) ? m.from : null;
    return known && known !== S.card.name ? [h("strong", known), h("span.small.muted", ` ${S.card.name}`)] : [h("strong", S.card.name)];
  }

  function renderInputs() {
    if (!S.page || !S.inp) return;
    const has = document.activeElement && inputsHost.contains(document.activeElement) ? document.activeElement : null, key = has && (has.id || (has.closest(".segmented") || {}).id), open = !!inputsHost.querySelector("#cfd-adapter-help[open]");
    inputsHost.replaceChildren(caseCard(), conditionsCard(), meshCard(), solverCard(), cardCard());
    if (open) inputsHost.querySelector("#cfd-adapter-help").open = true;
    renderEstimate();
    if (key) { const e = document.getElementById(key), f = e && (e.matches(".segmented") ? e.querySelector('[aria-checked="true"]') : e); if (f) f.focus({ preventScroll: true }); }
  }

  // ------------------------------------------------------------------ the card, memory and time before a run (CFD-08, SET-07)
  const byCard = () => (S.where ? S.where === "gpu" : !!S.card || S.card === undefined);
  async function findCard(again = false) {
    if (again) { R.forgetCard(); S.card = undefined; S.cardError = null; renderInputs(); }
    try { S.card = await R.adapterInfo(); S.cardError = null; } catch (e) { S.card = null; S.cardError = e; }
    renderInputs();
    estimate();
    renderTopbar();
  }
  let asked = 0;
  const estimate = debounce(async () => {
    const n = ++asked;
    if (S.page.nozzle.contour === null) { S.est = null; S.estError = null; renderEstimate(); renderTopbar(); return; }          // nothing to lay a mesh in yet
    try { const e = await api.post("/v1/cfd/estimate", { inputs: S.inp, adapter: S.card || {} }); if (n !== asked) return; S.est = e; S.estError = null; } catch (e) { if (n !== asked) return; S.est = null; S.estError = (e && e.info) || { message: String(e) }; }
    renderEstimate();
    renderTopbar();
    const host = document.getElementById("cfd-adapter");
    if (host && S.card) host.replaceChildren(...cardName());
    measure();
  }, 60);
  /** One short measurement when this card has not worked on a flow of this kind and about this size yet. */
  async function measure() {
    const e = S.est, key = e && S.card && `${S.card.name}|${e.cells}|${S.inp.model}|${S.inp.domain}`;
    if (!e || !S.card || S.card.fallback === "never" || !byCard() || e.time.measured_near || !e.memory.fits || !S.page.inputs || frame.el.hidden || S.measured.has(key) || R.running()) return;
    S.measured.add(key);
    try { if (await R.measure()) estimate(); } catch (_) { /* the estimate stays without a time; a run says what is wrong */ }
  }
  function renderEstimate() {
    const host = inputsHost.querySelector("#cfd-estimate");
    if (!host) return;
    if (S.estError) { host.replaceChildren(banner("warning", `${S.estError.message}${S.estError.fix ? `. ${S.estError.fix.charAt(0).toUpperCase()}${S.estError.fix.slice(1)}` : ""}`)); return; }
    const e = S.est;
    if (!e) { host.replaceChildren(says(S.page.nozzle.contour === null ? "Cells, memory and time appear when the nozzle has been solved. Start CFD solves it first." : "Counting the cells")); return; }
    const m = e.memory, t = e.time, row = (key, k, v) => [h("dt", k), h("dd.mono", { dataset: { est: key } }, v)];
    const time = !byCard() ? (e.cpu_possible ? between(t.cpu_seconds / 2, t.cpu_seconds * 2) : "too large for the processor") : t.seconds === null ? (S.card ? "being measured" : "—") : between(t.low_s, t.high_s);
    host.replaceChildren(h("dl.inspector-dl.ff-estimate", ...row("cells", "Cells", `${n0(e.cells)} (${e.columns} × ${e.rows})`), ...row("memory", "Memory", megabytes(m.bytes)), ...row("limit", "Limit", m.limit_bytes ? `${megabytes(m.limit_bytes)} (${m.percent} %)` : "not known"),
      ...row("time", "Time", time), ...row("iterations", "Iterations", `about ${n0(+digits(t.iterations, 2))}`)),
    ...(!m.fits && byCard() ? [h("div", { id: "cfd-too-large" }, banner("error", `This mesh needs ${megabytes(m.bytes)}, more than the limit. The largest that fits has about ${n0(m.largest_cells || 0)} cells.`))] : []),
    ...(!byCard() && !e.cpu_possible ? [banner("warning", `The processor takes meshes up to ${n0(S.page.choices.cpu_cells)} cells: choose Coarse or Draft.`)] : []));
  }

  // ------------------------------------------------------------------ Field sheet (UX-CF2)
  const bannerHost = h("div.sheet-banner"), runHost = h("div", { id: "cfd-run" });
  const KPI = [["cells", "Cells", "ratio"], ["orders", "Residual drop, powers of ten", "mach"], ["mach", "Exit Mach number", "mach"], ["thrust", "Thrust", "thrust"], ["isp", "Specific impulse", "isp"]];
  const kpis = Object.fromEntries(KPI.map(([k, label, kind]) => [k, kpi({ label, value: null, kind, id: `cfd-kpi-${k}` })]));
  const picker = h("select.text-field", { id: "cfd-field", "aria-label": "Quantity shown" });
  const check = (key, text, on, act) => { const b = h("input", { type: "checkbox", id: `cfd-${key}`, checked: on || null }); b.addEventListener("change", () => act(b.checked)); return h("label.check", b, text); };
  const tool = segmented({ label: "Pointer", options: [["probe", "Point"], ["line", "Line"]], value: "probe", small: true, onChange: (v) => { view.set({ tool: v }); readout.replaceChildren(h("span.muted", v === "line" ? "Drag a line across the flow; the values along it appear below." : HINT)); } });
  tool.id = "cfd-tool";
  const iconBtn = (key, name, text, act) => h("button.icon-btn", { type: "button", id: `cfd-${key}`, "aria-label": text, title: text, onclick: act }, icon(name));
  const HINT = "Point at the flow for its value; a click reads every quantity there.";
  const readout = h("div.section-readout.ff-readout", { id: "cfd-readout" }, h("span.muted", HINT));
  const view = createViewer({ id: "cfd-view", on: { hover, probe: readPoint, line: readLine } });
  const bar = h("canvas.ff-bar", { id: "cfd-bar", role: "img", "aria-label": "Colour bar" });
  const barLabel = h("div.ff-bar-label", { id: "cfd-bar-label" });
  const tools = h("div.ff-tools", { role: "toolbar", "aria-label": "Picture" }, h("div.field.ff-pick", h("label.field-label", { for: "cfd-field" }, "Show"), picker), tool,
    check("streamlines", "Streamlines", false, showStreams), check("mesh", "Mesh", false, (v) => { view.set({ lines: v }); note(); }), check("mirror", "Mirror image", true, (v) => view.set({ mirror: v })),
    h("span.ff-zoom", iconBtn("zoom-in", "zoom-in", "Zoom in", () => view.zoom(1.4)), iconBtn("zoom-out", "zoom-out", "Zoom out", () => view.zoom(1 / 1.4)), h("button.btn.small", { type: "button", id: "cfd-fit", onclick: () => view.fit() }, "Everything"), h("button.btn.small", { type: "button", id: "cfd-fit-nozzle", onclick: () => view.fit("nozzle") }, "Nozzle")));
  const colours = h("div", { id: "flow-colours" });
  const label = h("span.badge.info", { id: "cfd-label", title: "One gas that does not react; not combustion CFD, not conjugate heat transfer" }, icon("info"), h("span", LABEL));
  const fieldFig = figureFrame("Flow field to scale", [label], "cfd-field-figure");
  const viewNote = h("span.small.muted", { id: "cfd-view-note" });
  fieldFig.body.append(tools, view.el, h("div.ff-barrow", barLabel, bar), readout, viewNote);
  const pointFig = figureFrame("Values at a point", null, "cfd-point-figure"), lineFig = figureFrame("Values along a line", null, "cfd-line-figure"), colourFig = figureFrame("Colours", null, "cfd-colour-figure");
  colourFig.body.append(colours);
  const emptyHost = h("div", { id: "cfd-empty" });
  sheets.Field.append(bannerHost, runHost, h("div.kpi-row.sheet-kpis", { id: "cfd-kpis" }, Object.values(kpis)), emptyHost, fieldFig.el, h("div.ff-pair", pointFig.el, colourFig.el), lineFig.el);

  const look = (name = S.name) => (S.looks[name] = S.looks[name] || { map: MAPS[name] || "viridis", reverse: false, locked: false, lo: null, hi: null });
  const about = (name = S.name) => (S.page ? S.page.choices.fields.find((f) => f.id === name) : null) || { id: name, label: name, unit: "", scale: "linear" };
  /** value in SI -> value in the shown unit, by the two numbers the sidecar gives: {a, b, unit}. */
  async function unitOf(kind) {
    if (kind === "none") return { a: 1, b: 0, unit: "" };
    const [z, o] = await Promise.all([format({ value: 0, kind }), format({ value: 1000, kind })]);
    return { a: (o.value_in_unit - z.value_in_unit) / 1000, b: z.value_in_unit, unit: kind === "ratio" || kind === "mach" ? "" : o.unit_text || o.unit || "" };
  }
  const shownUnit = (name) => S.unit[name] || { a: 1, b: 0, unit: about(name).unit };
  const say = (name, v) => { const u = shownUnit(name), x = u.a * v + u.b; return `${digits(x, 4)}${u.unit ? ` ${u.unit}` : ""}`; };
  async function units() {
    const len = await unitOf("length");
    for (const name of Object.keys(KIND)) S.unit[name] = await unitOf(KIND[name]);
    if (S.unit.density_gradient) S.unit.density_gradient = { a: 1, b: 0, unit: "" };
    view.set({ length: { per_m: len.a, unit: len.unit } });
  }

  function hover(cell, x, r) {
    if (cell < 0 || !view.state.values) { readout.replaceChildren(h("span.muted", S.live ? "Mach number of the run as it goes on" : HINT)); return; }
    const L = view.state.length, q = view.state.values[cell];
    readout.replaceChildren(h("strong", `${about(S.live ? "mach" : S.name).label}: `), h("span.mono", { id: "cfd-hover", dataset: { value: String(q), cell: String(cell) } }, say(S.live ? "mach" : S.name, q)), h("span.muted.mono", `  x ${digits(x * L.per_m, 4)} ${L.unit}, r ${digits(Math.abs(r) * L.per_m, 4)} ${L.unit}`));
  }

  function range(name = S.name) {
    const g = look(name), r = S.live ? liveRange() : (S.page.results && S.page.results.ranges[name]) || { min: 0, max: 1, low: 0, high: 1 };
    if (g.locked && !S.live && g.lo !== null) return [g.lo, g.hi];
    let [lo, hi] = [r.low, r.high];
    if (COLORMAPS[g.map].kind === "diverging" && lo < 0 && hi > 0) { const m = Math.max(-lo, hi); [lo, hi] = [-m, m]; }          // white stands for zero
    return about(name).scale === "log" ? [Math.max(lo, hi * 1e-6), hi] : [lo, hi];
  }
  function liveRange() { const v = view.state.values, t = view.state.mesh && view.state.mesh.there; let hi = 0; if (v) for (let k = 0; k < v.length; k++) if (t[k] && v[k] > hi) hi = v[k]; return { low: 0, high: hi || 1 }; }

  function drawBarNow() {
    const r = (window.devicePixelRatio || 1), W = Math.round(bar.clientWidth * r), H = Math.round(bar.clientHeight * r);
    if (!W || !H) return;
    bar.width = W; bar.height = H;
    const b = barOf(), k = view.state.ratio, L = view.state.box[0];
    drawBar(bar.getContext("2d"), b, [L, 2 * k, Math.max(50, W - L - Math.round(10 * k))], themeInk(), k);
    const text = `${b.label}${b.unit ? ` (${b.unit})` : ""} from ${digits(b.lo, 4)} to ${digits(b.hi, 4)}`;
    bar.setAttribute("aria-label", `Colour bar: ${text}`);
    barLabel.textContent = `${b.label}${b.unit ? ` (${b.unit})` : ""}${S.live ? ", as the run goes on" : ""}`;
  }
  function barOf() {
    const name = S.live ? "mach" : S.name, g = look(name), u = shownUnit(name), [lo, hi] = view.state.range;
    return { map: g.map, reverse: g.reverse, lo: u.a * lo + u.b, hi: u.a * hi + u.b, log: view.state.log, label: about(name).label, unit: u.unit };
  }

  const latest = { field: 0 };
  /** Fetches (once per result) and draws the chosen quantity. */
  async function showField(name = S.name) {
    const n = ++latest.field, v = S.page && S.page.results, t0 = performance.now();
    if (!v || S.live) return;
    if (S.stamp !== S.page.solved_utc) {
      const { head, arrays } = await R.getBlock("/v1/cfd/mesh");
      if (n !== latest.field) return;
      S.stamp = S.page.solved_utc; S.fields.clear(); S.streams = null;
      view.setMesh({ ...head, nodes: arrays.nodes, there: arrays.there });
      view.set({ streams: null });
      if (document.getElementById("cfd-streamlines").checked) showStreams(true);
    }
    if (!S.fields.has(name)) { const f = await R.getBlock(`/v1/cfd/field?name=${name}`); if (n !== latest.field) return; S.fields.set(name, f.arrays.q); }
    if (!Object.keys(S.unit).length) await units();
    if (n !== latest.field || S.live) return;
    const g = look(name), log = about(name).scale === "log";
    view.setColours(g.map, g.reverse);
    view.setValues(S.fields.get(name), log);
    view.set({ range: range(name), mark: leaves(v) });
    drawBarNow();
    note();
    S.perf.field_ms = performance.now() - t0;
  }
  /** The first place where a criterion lets the flow leave the wall, for the sign on the wall. */
  const leaves = (v) => { const r = (v.screening || []).find((x) => x.separates); if (!r) return null; const m = v.mesh.spec, L = v.mesh.throat_radius_m, i = m.x.findIndex((x) => x * L >= r.x_m - 1e-9); return i < 0 ? null : { x_m: r.x_m, r_m: m.wall[Math.min(i, m.wall.length - 1)] * L }; };
  function note() {
    const s = view.state, out = [];
    if (view.broken) out.push(`No picture: ${view.broken}.`);
    if (s.mark && !S.live) out.push("The orange sign on the wall marks where the flow is likely to leave it.");
    if (s.lines && s.mesh && s.view) out.push("Mesh: lines that would run into each other are left out; zoom in to see all.");
    viewNote.textContent = out.join(" ");
  }

  async function showStreams(on) {
    if (!on) { view.set({ streams: null }); return; }
    if (S.live || !S.page.results) return;
    try { S.streams = S.streams || (await api.post("/v1/cfd/streamlines", { count: 8 })).lines; view.set({ streams: S.streams }); } catch (e) { document.getElementById("cfd-streamlines").checked = false; toastError("No streamlines", e); }
  }

  function renderColours() {
    const name = S.name, g = look(name), u = shownUnit(name), [lo, hi] = g.locked && g.lo !== null ? [g.lo, g.hi] : range(name), shown = (v) => +digits(u.a * v + u.b, 3), back = (v) => (v - u.b) / u.a;
    colours.replaceChildren(colormapPicker({ id: "cfd-cmap", value: g.map, reverse: g.reverse, locked: g.locked, min: shown(lo), max: shown(hi), unit: u.unit, onChange: (s) => {
      const was = g.locked;
      Object.assign(g, { map: s.value, reverse: s.reverse, locked: s.locked && s.max > s.min, lo: back(s.min), hi: back(s.max) });
      if (s.locked && !(s.max > s.min)) toast("warning", "The range was not taken", { message: "The upper end must be greater than the lower one" });
      view.setColours(g.map, g.reverse); view.set({ range: range(name) }); drawBarNow();
      if (was !== g.locked && !g.locked) renderColours();
    } }), says(COLORMAPS[g.map].kind === "diverging" ? "White stands for zero." : "Without a locked range the scale leaves out the half percent of cells at each end."));
  }

  // ---- a point (UX-CF2)
  async function readPoint(x, r) {
    if (S.live || !S.page || !S.page.results) return;
    try {
      const d = await api.post("/v1/cfd/probe", { x_m: x, r_m: r });
      S.probe = { x, r, d };
      view.set({ probe: [x, r] });
      renderPoint();
    } catch (e) { toastError("Could not read the values", e); }
  }
  function renderPoint() {
    const q = S.probe || { x: null, r: null, d: null };
    const at = (key, label2, kind) => numberInput({ label: label2, quantity: "length", kind: "length", value: q[key], inline: true, optional: true, empty: "—", id: `in-cfd-probe-${key}`, onCommit: (v) => { if (v === null) return; const n = { x: q.x ?? 0, r: q.r ?? 0, [key]: v }; readPoint(n.x, n.r); } });
    const has = q.d && q.d.inside;
    pointFig.body.replaceChildren(h("div.ff-place", at("x", "Distance from the throat"), at("r", "Radius")),
      q.d && !has ? h("p.small.muted", { id: "cfd-probe-values" }, "Outside the flow.") : has ? h("div", { id: "cfd-probe-values" }, facts(S.page.choices.fields.map((f) => ({ id: f.id, title: f.label, value: q.d.values[f.id], kind: KIND[f.id] })), "cfd-probe-facts")) : says("Click into the picture, or enter a place. With the keyboard: move the picture with the arrow keys, Enter reads its middle."));
  }

  // ---- a line
  async function readLine([a, b]) {
    if (S.live || !S.page || !S.page.results) return;
    try {
      const d = await api.post("/v1/cfd/line", { from: a, to: b, points: 300 });
      S.line = { a, b, d };
      view.set({ line: [a, b] });
      await renderLine();
    } catch (e) { toastError("Could not read the values along the line", e); }
  }
  async function renderLine() {
    const q = S.line, rx = q ? null : S.page && S.page.results ? defaultLine() : [[0, 0], [1, 0]], A = q ? q.a : rx[0], B = q ? q.b : rx[1];
    const at = (key, label2, end, k) => numberInput({ label: label2, quantity: "length", value: (end === "a" ? A : B)[k], inline: true, id: `in-cfd-line-${key}`, onCommit: (v) => { const a = [...A], b = [...B]; (end === "a" ? a : b)[k] = v; readLine([a, b]); } });
    const inputs = h("div.ff-place", at("ax", "A: distance from the throat", "a", 0), at("ar", "A: radius", "a", 1), at("bx", "B: distance from the throat", "b", 0), at("br", "B: radius", "b", 1));
    closePlots(lineFig.body);
    if (!q) { lineFig.body.replaceChildren(inputs, h("div.btn-row", h("button.btn.small", { type: "button", id: "cfd-line-axis", onclick: () => readLine(defaultLine()) }, "Along the axis"), says("Or choose Line above and drag one across the picture."))); return; }
    const name = S.name, u = shownUnit(name), L = view.state.length, v = q.d.fields[name];
    const pl = plot({ title: `${about(name).label} from A to B`, id: "cfd-line-plot", x: { label: "Distance from A", unit: L.unit, values: q.d.distance_m.map((x) => x * L.per_m) }, y: { label: about(name).label, unit: u.unit, log: about(name).scale === "log" }, series: [{ label: about(name).label, values: v.map((x) => (x === null ? null : u.a * x + u.b)), role: "current" }], height: 220, filename: "flow_field_line.csv" });
    lineFig.body.replaceChildren(inputs, pl, h("div.btn-row", saveButton("Every quantity along this line (CSV)", "cfd-save-line", () => api.post("/v1/cfd/line", { from: q.a, to: q.b, points: 300, save: true })), h("button.btn.small", { type: "button", id: "cfd-line-axis", onclick: () => readLine(defaultLine()) }, "Along the axis")));
  }
  const defaultLine = () => { const m = view.state.mesh; if (!m) return [[0, 0], [0.1, 0]]; const [x0, x1] = extent(m); return [[x0, 0], [x1, 0]]; };

  // ------------------------------------------------------------------ Residuals sheet (UX-CF4, CFD-07, CFD-10)
  const convFig = figureFrame("Convergence", null, "cfd-convergence"), resFig = figureFrame("Residual", null, "cfd-residual-figure"), intFig = figureFrame("Thrust and Mach number during the run", null, "cfd-integral-figure"),
    forceFig = figureFrame("Forces", null, "cfd-forces-figure"), screenFig = figureFrame("Flow separation screening", null, "cfd-screening-figure"), compareFig = figureFrame("Beside one-dimensional flow", null, "cfd-compare-figure"), warnFig = figureFrame("Warnings", null, "cfd-warnings"),
    resEmpty = h("div"), title = h("table.title-block", { "aria-label": "Title block" });
  const resultFigs = [convFig, forceFig, screenFig, compareFig, warnFig];
  sheets.Residuals.append(resEmpty, convFig.el, resFig.el, intFig.el, forceFig.el, compareFig.el, screenFig.el, warnFig.el, title);

  const VERDICT = { converged: ["circle-check", "success", "Converged"], floor: ["circle-check", "success", "Converged to the limit of 32-bit numbers"], not_converged: ["triangle-exclamation-point", "warning", "Not converged"], ended: ["circle-check", "success", "Ran to its end"], not_ended: ["triangle-exclamation-point", "warning", "Stopped before its end"] };
  const verdictBadge = (c, id2) => { const [ic, tone, text] = VERDICT[c.verdict] || VERDICT.not_converged; return h(`span.badge.${tone}`, { id: id2, dataset: { verdict: c.verdict } }, icon(ic), h("span", text)); };

  /** The four series of a run in shown units; H: rows [iteration, residual, thrust, mach]. */
  async function curves(H) {
    const [T] = (await seriesInUnit([H.thrust_N], "thrust").then((r) => [{ v: r.arrays[0], unit: r.unit }]));
    return { x: H.iteration, residual: H.residual.map((v) => (v > 0 ? v : null)), thrust: T.v, unit: T.unit, mach: H.mach };
  }
  async function drawCurves(H, live) {
    const c = await curves(H), key = `${c.unit}`;
    if (S.plots && S.plots.key === key && S.plots.res.isConnected) { S.plots.res.setValues(c.x, [c.residual]); S.plots.thrust.setValues(c.x, [c.thrust]); S.plots.mach.setValues(c.x, [c.mach]); S.plots.live = live; return; }
    closePlots(resFig.body); closePlots(intFig.body);
    const x = { label: "Iteration", unit: "", values: c.x };
    S.plots = { key, live, res: plot({ title: "Residual of the density", id: "cfd-plot-residual", x, y: { label: "Residual", unit: "", log: true }, series: [{ label: "Residual", values: c.residual, role: "current" }], height: 230, syncKey: "cfd-run", filename: "flow_field_residual.csv" }),
      thrust: plot({ title: "Thrust", id: "cfd-plot-thrust", x, y: { label: "Thrust", unit: c.unit }, series: [{ label: "Thrust", values: c.thrust, role: "current" }], height: 180, syncKey: "cfd-run", filename: "flow_field_thrust.csv" }),
      mach: plot({ title: "Mach number at the exit", id: "cfd-plot-mach", x, y: { label: "Mach number", unit: "" }, series: [{ label: "Mach number", values: c.mach, role: "current" }], height: 180, syncKey: "cfd-run", filename: "flow_field_mach.csv" }) };
    resFig.body.replaceChildren(S.plots.res);
    intFig.body.replaceChildren(S.plots.thrust, S.plots.mach);
  }
  function liveHistory() {
    const H = R.run.history, s = R.run.head.meta, rows = H.length > 600 ? H.filter((_, k) => k % Math.ceil(H.length / 600) === 0 || k === H.length - 1) : H;
    const u = 2 * Math.PI * s.scale.pressure_Pa * s.scale.length_m ** 2, pa = Math.PI * s.exit_radius ** 2 * s.ambient_p * s.scale.pressure_Pa * s.scale.length_m ** 2;
    return { iteration: rows.map((r) => r[0]), residual: rows.map((r) => r[1]), thrust_N: rows.map((r) => r[2] * u - pa), mach: rows.map((r) => r[3]) };
  }

  const cred = (method) => ((S.page && S.page.credibility) || []).find((c) => c.method_id === method);
  const table = (idd, head, rows, foot = null) => h("div.ff-scroll", h("table.lq-table", { id: idd }, h("thead", h("tr", head.map((t, k) => h(k ? "th.right" : "th", { scope: "col" }, t)))), h("tbody", rows)), foot);
  function renderResiduals() {
    const v = S.page && S.page.results;
    for (const f of resultFigs) f.el.hidden = !v;
    title.hidden = !v;
    const live = S.live && R.run.head && R.run.history.length > 2;
    resFig.el.hidden = intFig.el.hidden = !v && !live;
    resEmpty.replaceChildren(...(!v && !live ? [emptyState({ iconName: "chart-line", text: "The residual, the forces and the screening appear here when a flow field runs.", action: "Open Field", onAction: () => frame.setTab(0) })] : []));
    if (live) drawCurves(liveHistory(), true).catch(() => {});
    if (!v) return;
    const c = v.convergence;
    if (!live) drawCurves(c.history, false).catch((e) => resFig.body.replaceChildren(banner("error", errText(e))));
    const row = (id2, t, value, kind) => ({ id: id2, title: t, value, kind }), pct = (x) => (x === null || x === undefined ? "—" : `${(100 * x).toFixed(Math.abs(x) < 1e-3 ? 4 : 2)} %`);
    const e = cred("cfd.euler");
    convFig.body.replaceChildren(h("div.lq-cap", verdictBadge(c, "cfd-verdict"), verifyBadge(v.badge, e ? (a) => openCredibility(a, e) : null), h("span.badge.info", icon("info"), h("span", LABEL))),
      facts([row("iterations", "Iterations", c.iterations, "ratio"), ...(c.orders !== null ? [row("orders", "Residual fell by, powers of ten", c.orders, "mach")] : []), ...(c.time_reached_s !== null ? [row("time", "Time followed", c.time_reached_s, "time")] : []), row("seconds", "Run time", v.solver.seconds, "time"), row("cells", "Cells", v.mesh.cells, "ratio")], "cfd-convergence-facts"),
      h("dl.inspector-dl.fact-list", h("dt", v.balance.steady ? "Flow out less flow in" : "Flow out less flow in, at the end"), h("dd.mono", { id: "cfd-mass-balance" }, pct(v.balance.mass)), h("dt", "Forces on the walls less thrust at the exit"), h("dd.mono", { id: "cfd-force-balance" }, pct(v.balance.force)), h("dt", "Worked out by"), h("dd", { id: "cfd-solver" }, v.solver.adapter ? `${v.solver.name}: ${v.solver.adapter}` : v.solver.name)));
    const f = v.forces, flow = (x, k) => h("td.right.mono", num(x, k));
    forceFig.body.replaceChildren(table("cfd-forces", ["Part", "Axial force", "Normal force", "Pitching moment"], f.rows.map((r) => h("tr", { dataset: { row: r.id } }, h("th", { scope: "row" }, r.part), flow(r.axial_N, "force"), flow(r.normal_N, "force"), flow(r.moment_Nm, "moment")))),
      h("dl.inspector-dl.fact-list", h("dt", "Pitch damping"), h("dd.mono", num(f.pitch_damping_Nms, "ratio"), " N·m·s")), says(`Forward is positive; moments about the ${f.moment_about}. ${f.note}`));
    compareFig.body.replaceChildren(table("cfd-compare", ["Quantity", "Flow field", "One-dimensional", "Difference"], v.compare.map((r) => h("tr", { dataset: { row: r.id } }, h("th", { scope: "row" }, r.label), flow(r.flow, KINDS[r.id]), flow(r.one_dimensional, KINDS[r.id]), h("td.right.mono", r.difference === null ? "—" : `${r.difference > 0 ? "+" : ""}${(100 * r.difference).toFixed(2)} %`)))),
      says("One-dimensional: the same gas through the same areas, with the contour's factor for divergence."));
    const s = cred("nozzle.screening");
    screenFig.body.replaceChildren(table("cfd-screening", ["Place", "Mach number", "Pressure over ambient", "Verdict"], v.screening.map((r) => h("tr", { dataset: { row: r.where } }, h("th", { scope: "row" }, r.label), flow(r.mach, "mach"), flow(r.pressure_over_ambient, "ratio"),
      h("td.right", r.separates ? h("span.badge.warning", icon("triangle-exclamation-point"), h("span", "Separation likely")) : h("span.badge.success", icon("circle-check"), h("span", "Attached")))))),
    h("div.lq-cap", verifyBadge("ESTIMATE", s ? (a) => openCredibility(a, s) : null), says("Summerfield and Schmucker, with the wall pressure of this flow field. The picture itself always shows a nozzle that flows full.")));
    const w = S.page.warnings || [];
    warnFig.body.replaceChildren(w.length ? h("ul.warn-list", w.map((t) => h("li", icon("triangle-exclamation-point"), t))) : says("No warnings."));
    title.replaceChildren(titleBlock([["Project", (project.status && project.status.name) || "Untitled"], ["Case", `${v.case.name}, ${v.case.start === "sudden" ? "sudden start" : "steady"}`], ["Model", v.case.model_name], ["Mesh", `${n0(v.mesh.cells)} cells`], ["Credibility", `${v.badge}, ${LABEL.toLowerCase()}`]]).firstChild);
  }
  const KINDS = { mdot_kg_s: "mass_flow", mach: "mach", pressure_Pa: "pressure", thrust_vac_N: "thrust", thrust_N: "thrust" };

  // ------------------------------------------------------------------ Export sheet (UX-CF6, UX-CF3)
  function saveButton(text, idd, act, why = null) {
    const b = h("button.btn.small.export-btn", { type: "button", id: idd, disabled: why ? true : null, title: why || null }, icon("download"), text);
    b.addEventListener("click", async () => { b.disabled = true; try { const r = await act(); toast("success", "Saved", { message: r.path }); setLastAction(`Saved ${r.path.split(/[\\/]/).pop()}`); S.saved = r; } catch (e) { toastError("Could not save", e); } finally { b.disabled = !!why; } });
    return b;
  }
  async function makePicture(name = S.name) {
    const v = S.page.results, was = S.name;
    if (name !== was) { S.name = name; picker.value = name; }
    await showField(name);
    const [pa, pc] = await Promise.all([format({ value: v.case.ambient_p_Pa, kind: "pressure" }), format({ value: v.gas.p0_Pa, kind: "pressure" })]), ink = themeInk();
    const text = captions(v, about(name).label, { ambient: pa.text, chamber: pc.text });
    const out = savedPicture({ s: view.state, values: S.fields.get(name), bar: barOf(), text, project: (project.status && project.status.name) || "", font: ink.font });
    S.picture = out.facts;
    return out;
  }
  let previewSeq = 0;
  async function renderExport() {
    const v = S.page && S.page.results, n = ++previewSeq;
    if (!v || S.live) { sheets.Export.replaceChildren(emptyState({ iconName: "file", text: S.live ? "The files can be saved when the run has ended." : "Run a flow field to save its picture and its numbers.", action: "Open Field", onAction: () => frame.setTab(0) })); return; }
    const pic = h("div.ff-preview", { id: "cfd-picture" }), q = S.line, a = q ? [q.a, q.b] : defaultLine();
    const picFig = figureFrame("Picture", h("span.export-row", saveButton("Picture (PNG)", "cfd-save-png", async () => { const out = await makePicture(); return R.postBytes(`/v1/cfd/picture?name=${S.name}`, await out.blob()); })), "cfd-picture-figure");
    picFig.body.append(says(`${about().label}, the part of the flow the Field tab shows. Another quantity or part: choose it there.`), pic);
    const files = figureFrame("Files", null, "cfd-files-figure"), line = (b, t) => h("li", b, h("span.small.muted", t));
    files.body.append(h("ul.ff-files", line(saveButton("Flow field (VTK)", "cfd-save-vtk", () => api.post("/v1/cfd/vtk", {})), "Every cell with every quantity, in SI units, for ParaView or VisIt."),
      line(saveButton("Values along a line (CSV)", "cfd-save-csv", () => api.post("/v1/cfd/line", { from: a[0], to: a[1], points: 500, save: true })), q ? "Along the line of the Field tab, 500 points, SI units." : "Along the axis, 500 points, SI units. Draw a line on the Field tab to take another one.")),
    says("Every picture carries its case, solver, model, mesh and iterations, the colour bar with its unit, and the words nonreacting and preliminary. Films of a sudden start are not part of this version."));
    sheets.Export.replaceChildren(...[S.page.status === "stale" ? banner("warning", "Inputs changed since this flow field was worked out. The files show the old one.") : null, picFig.el, files.el].filter(Boolean));
    await new Promise((done) => setTimeout(done, 60));                                             // the tab first, then its picture
    if (n !== previewSeq) return;
    try { const out = await makePicture(); if (n !== previewSeq) return; out.canvas.setAttribute("role", "img"); out.canvas.setAttribute("aria-label", `${out.facts.header.case}: ${about().label}`); pic.replaceChildren(out.canvas); } catch (e) { pic.replaceChildren(banner("error", errText(e))); }
  }

  // ------------------------------------------------------------------ the run
  function renderRun() {
    const r = R.run, j = r.job;
    if (!R.running()) { runHost.replaceChildren(...(S.failed ? [banner("error", `${S.failed.message}${S.failed.why ? ` (${S.failed.why})` : ""}${S.failed.fix ? `. ${S.failed.fix}` : ""}`)] : [])); return; }
    if (!runHost.querySelector(".ff-run")) {
      runHost.replaceChildren(h("div.sweep-progress.ff-run", h("div.ff-run-row", h("strong", { id: "cfd-run-what" }), h("span.mono", { id: "cfd-run-text", "aria-live": "off" }), h("button.btn.small", { type: "button", id: "cfd-stop", onclick: () => { j.stop(); setLastAction("Stopping; what there is will be kept"); } }, icon("square"), "Stop and keep")),
        h("div.ff-run-bar", { role: "progressbar", "aria-label": "Flow field", "aria-valuemin": "0", "aria-valuemax": "100", id: "cfd-run-bar" }, h("span"))));
    }
    const last = r.history[r.history.length - 1], sudden = r.head && r.head.t_end != null, t = R.left(), pct = Math.round(100 * j.fraction);
    runHost.querySelector("#cfd-run-what").textContent = last ? (sudden ? "Following the start" : "Working out the flow") : j.message;
    runHost.querySelector("#cfd-run-text").textContent = last ? `iteration ${n0(last[0])}, ${sudden ? `${(last[6] * r.head.meta.scale.time_s * 1000).toPrecision(3)} ms` : `residual down ${Math.max(0, r.monitor.fallen).toFixed(1)} powers of ten`}${t !== null ? `, about ${span(t)} left` : ""}` : "";
    runHost.querySelector("#cfd-stop").disabled = !last;
    const b = runHost.querySelector("#cfd-run-bar");
    b.setAttribute("aria-valuenow", String(pct)); b.firstChild.style.width = `${pct}%`;
  }
  let plotted = 0;
  R.onRun((what, r) => {
    if (what === "start") { S.failed = null; S.live = false; note(); renderBadges(project.status); }
    if (what === "live" && r.geometry) {
      if (frame.el.hidden) return;
      if (!S.live) { S.live = true; view.set({ streams: null, probe: null, line: null, mark: null }); renderField(); }
      if (view.state.mesh !== r.geometry) { view.setMesh(r.geometry); const g = look("mach"); view.setColours(g.map, g.reverse); S.stamp = null; }
      view.setValues(R.machOf(r.live, r.head.gamma, r.geometry.there), false);
      view.set({ range: range("mach") });
      if (S.tab === "Field") drawBarNow();
      const now = performance.now();
      if (S.tab === "Residuals" && now - plotted > 1500) { plotted = now; if (r.history.length > 3) renderResiduals(); }
    }
    if (what === "sample" && r.history.length % 5 !== 0) return;
    if (what === "end") {
      S.live = false;
      if (r.job.state === "failed") S.failed = r.job.error;
      const done = r.job.state === "done";
      refresh().then(async () => { await load(); S.stamp = null; S.probe = S.line = null; view.set({ probe: null, line: null }); await renderAll(); if (done) { const c = S.page.results && S.page.results.convergence; if (c) setLastAction(`Flow field: ${c.words} after ${n0(c.iterations)} iterations`); } estimate(); }).catch((e) => toastError("Could not show the flow field", e));
    }
    if (!frame.el.hidden) renderRun();
  });

  // ------------------------------------------------------------------ everything together
  function renderField() {
    const v = S.page && S.page.results, show = !!v || S.live, stale = S.page && S.page.status === "stale";
    picker.replaceChildren(...(S.page ? S.page.choices.fields.map((f) => h("option", { value: f.id, selected: f.id === (S.live ? "mach" : S.name) || null }, f.label)) : []));
    picker.disabled = S.live;
    bannerHost.replaceChildren(...[S.page && S.page.error ? banner("error", errText({ info: S.page.error })) : null, stale && !S.live ? banner("warning", "Inputs or the nozzle changed since this flow field was worked out. The picture shows the old one until you start again.") : null].filter(Boolean));
    bannerHost.firstChild && stale && (bannerHost.lastChild.id = "cfd-stale");
    fieldFig.el.hidden = !show;
    for (const f of [pointFig, colourFig, lineFig]) f.el.hidden = !v || S.live;
    pointFig.el.parentElement.hidden = !v || S.live;
    document.getElementById("cfd-kpis") && (document.getElementById("cfd-kpis").hidden = !v || S.live);
    const c = v && v.convergence, e = cred("cfd.euler");
    const val = v ? { cells: v.mesh.cells, orders: c.orders, mach: v.exit.mach, thrust: v.exit.thrust_N, isp: v.exit.isp_s } : {};
    for (const [k] of KPI) kpis[k].update({ value: v ? val[k] : null, credibility: v && !["cells", "orders"].includes(k) ? e || undefined : undefined, stale: !!stale });
    kpis.orders.hidden = !!v && c.orders === null;
    const none = S.page && S.page.nozzle.contour === null && ["absent", "failed"].includes(S.page.nozzle.status);
    emptyHost.replaceChildren(...(show || !S.page ? [] : [emptyState(none ? { iconName: "waves-horizontal", text: S.page.nozzle.status === "failed" ? "A flow field starts from the project's nozzle, and that could not be solved." : "A flow field starts from the project's nozzle, and there is none yet.", action: "Open the Nozzle page", onAction: () => { location.hash = "#/nozzle"; } }
      : { iconName: "waves-horizontal", text: "Start CFD to see the flow through the nozzle and in the plume. The mesh, the memory it takes and the time are on the left.", action: "Start CFD", onAction: () => runPrimary() })]));
  }
  async function renderAll() {
    renderField();
    renderRun();
    renderBadges(project.status);
    if (S.page.results && !S.live) { if (S.tab === "Field") { await showField(); renderColours(); renderPoint(); await renderLine(); } }
    if (S.tab === "Residuals") renderResiduals();
    if (S.tab === "Export") await renderExport();
    renderTopbar();
  }
  picker.addEventListener("change", async () => { S.name = picker.value; try { await showField(); renderColours(); renderPoint(); if (S.line) await renderLine(); } catch (e) { toastError("Could not show this quantity", e); } });

  function renderBadges(st) {
    const s = pageState(p.modules), v = S.page && S.page.results;
    stateRow.replaceChildren(...[s ? stateBadge(R.running() ? "solving" : s) : null, v && !S.live ? verdictBadge(v.convergence, "cfd-badge") : null].filter(Boolean));
    const why = (st && ((st.modules.cfd || {}).why || []).map((w) => ({ severity: "note", what: `flow field: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))) || [];
    const own = ((S.page && v && S.page.warnings) || []).map((w) => ({ severity: "warning", what: w, why: "reported with the flow field" }));
    stateRow.append(pageWarnings(id, own.length + why.length, () => openDrawer("warnings", warningsPanel({ warnings: [...own, ...why], methods: ["Finite volumes, second order, HLLC flux, on a mesh fitted to the contour", "Convergence: residual, thrust, Mach number and flow", "Separation: Summerfield and Schmucker"],
      leftOut: ["combustion and reactions in the plume", "turbulence", "mixing with air", "heat into the wall", "particles"] }))));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale" && !S.live);
  }

  async function load() {
    S.page = await api.get("/v1/cfd/page");
    S.inp = S.page.inputs || S.page.defaults;
    return S.page;
  }

  let lastKey = "";
  async function onState(st) {
    if (!st) return;
    const mod = (m) => (st.modules[m] || {}).status, key = `${st.revision}|${mod("cfd")}|${mod("nozzle")}|${mod("solid")}|${mod("liquid")}`;
    if (key !== lastKey) {
      lastKey = key;
      const before = JSON.stringify([S.inp, S.page && S.page.nozzle]);
      await load();
      if (JSON.stringify([S.inp, S.page.nozzle]) !== before || !inputsHost.children.length) renderInputs();
      estimate();
      await renderAll();
    }
    renderBadges(st);
    renderTopbar();
  }

  function showTab(t) {
    S.tab = t;
    pg.tab = t;
    for (const [n, el] of Object.entries(sheets)) el.hidden = n !== t;
    if (S.page) renderAll().catch((e) => toastError("Could not show this tab", e));
  }

  /** What stands in the way of a run, for the button. */
  function refusal() {
    if (!S.page) return "The page is loading";
    if (R.running()) return "A flow field is being worked out";
    const z = S.page.nozzle;
    if (z.contour === null && z.status === "absent") return "The project has no nozzle yet: set it up on the Nozzle page";
    if (z.status === "failed") return "The project's nozzle could not be solved: see the Nozzle page";
    if (S.estError && S.estError.code !== "NO_NOZZLE") return S.estError.message;
    if (byCard()) { if (S.card === undefined) return "Looking for the graphics card"; if (!S.card) return "No graphics card for flow fields: choose Processor under Solver"; if (S.est && !S.est.memory.fits) return "This mesh needs more memory than the limit"; return null; }
    return S.est && !S.est.cpu_possible ? "Too many cells for the processor: choose Coarse or Draft" : null;
  }
  Object.defineProperty(pg, "primary", { get() {
    const st = pageState(p.modules), text = st === "stale" ? "Start CFD again" : "Start CFD", why = refusal();
    if (why) return { text, disabled: true, reason: why };
    return { text, run: async () => {
      await writes;
      S.failed = null;
      if (!S.page.inputs) { await api.post("/v1/cfd/create", {}); await refresh(); await load(); }
      if (byCard()) return R.start({ solveNozzle: S.page.nozzle.status !== "solved" });
      return jobs.start("project.solve", { module: "cfd" }, "/v1/project/solve");
    } };
  } });

  onUnits(() => { if (!S.page) return; units().then(() => renderAll()).catch(() => {}); });
  onPrefs((x, changed) => { if (changed.some((k) => ["theme", "accent", "zoom", "font_size"].includes(k))) { view.redraw(); requestAnimationFrame(drawBarNow); } if (changed.includes("gpu")) flush().then(() => findCard(true)); });
  new ResizeObserver(() => { if (!frame.el.hidden && view.state.mesh) drawBarNow(); }).observe(bar.parentElement);
  const report = (e) => toastError("Flowfield Studio could not update", e);
  let seen = false;
  pg.onState = (st) => { onState(st).catch(report); };
  pg.onVisible = (on) => { R.run.watched = on; if (!on) return; pg.onState(project.status); if (!seen) { seen = true; units().then(() => { view.redraw(); drawBarNow(); }).catch(() => {}); findCard(); } else { view.redraw(); renderRun(); measure(); } };
  pg.test = { state: S, view, run: R, findCard, reload: () => { lastKey = ""; return onState(project.status); }, showField, makePicture, readPoint, readLine, estimate, cellAt };
  return pg;
}
