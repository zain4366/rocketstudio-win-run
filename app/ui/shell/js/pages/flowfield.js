// Flowfield Studio (T28, T29; UI_SPEC 5.15; UX-CF1 to CF4, CF6; CFD-01 to CFD-04, CFD-06 to CFD-11, SOL-09, SET-07). The T6 layout. Three cases: the project's nozzle with its plume, the gas in
// the bore of its solid motor, the air round the rocket's body (flowfield_cases.js has what is asked for the last two).
//   Field       one quantity in colour, to scale, with streamlines, mesh, mirror image, a point and a line to read values from; along the port or the body the pressure
//   Residuals   how the run went and when it ended, thrust and Mach number or the drag along it, forces part by part, where a nozzle's flow may leave the wall, one-dimensional flow beside it
//   Drag table  a sweep over Mach numbers as a table for Aerodynamics (flowfield_table.js)
//   Export      picture, VTK file, values along a line
// The graphics card works the flow out inside this page (cfd/run.js, cfd/solver.js); every number shown beside the picture is the engine's (api/t28.py, api/t29.py), worked out once more from the
// finished field. Without a graphics card the engine's own solver takes meshes up to the coarse one.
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
import { KIND, LABEL, MAPS, PRESETS, between, caseName, labelBadge, megabytes, n0, percent, say as sayIn, span, unitsOf, verdictBadge } from "../cfd/quantities.js";
import { SOURCE, bodyInputs, caseChange, portInputs, sourceLine, sourceState } from "./flowfield_cases.js";
import { dragTableSheet } from "./flowfield_table.js";
import { startTab } from "./flowfield_start.js";

const MODELS = [["euler", "Inviscid"], ["laminar", "Laminar"], ["turbulent", "Turbulent"]];
const MODEL_SAYS = {
  euler: "Without friction: quick, and right for shocks and for most of the thrust.",
  laminar: "With friction and heat conduction, without turbulence. A real motor's boundary layer is turbulent and thicker.",
  turbulent: "With friction, heat conduction and turbulence (Spalart-Allmaras, with a wall law). For the steady flow only. Takes more time and memory for every cell.",
};

export function flowfieldPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = Object.fromEntries(p.tabs.map((t, k) => [t, h("div.sheet", { dataset: { tab: t }, hidden: k > 0 })]));
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);
  const S = { page: null, inp: null, tab: "Field", est: null, estError: null, card: undefined, cardError: null, where: null, name: "mach", looks: {}, fields: new Map(), stamp: null, unit: {}, streams: null, probe: null, line: null, live: false, plots: null, picture: null, point: null, measured: new Set(), perf: {} };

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
  const isCase = (name) => S.inp.geometry_source === name, shows = () => (S.page && S.page.results ? S.page.results.case.source : null);          // what is asked for, and what the last result is
  const source = () => sourceState(S.page, S.inp.geometry_source);

  // ------------------------------------------------------------------ inputs (UX-CF1)
  function caseCard() {
    const c = S.page.choices, z = S.page.nozzle, now = S.inp.geometry_source;
    const list = h("div.ff-cases", { role: "radiogroup", "aria-label": "Case", id: "cfd-cases" }, c.sources.map((s) => h("label.ff-case", { class: s.available ? "" : "off" },
      h("input", { type: "radio", name: "cfd-case", value: s.id, checked: s.id === S.inp.geometry_source || null, disabled: !s.available || null, "aria-describedby": s.why ? `cfd-why-${s.id}` : null, onchange: () => set(caseChange(S.inp, s.id), `Case: ${s.label}`) }),
      h("span", h("span.ff-case-name", s.label), s.why ? h("span.ff-case-why", { id: `cfd-why-${s.id}` }, s.why) : null))));
    if (now !== "nozzle") {
      const more = now === "solid" ? portInputs({ page: S.page, inp: S.inp, est: S.est, set }) : bodyInputs({ page: S.page, inp: S.inp, set });
      return card({ title: "Case", id: "card-cfd-case", body: [list, sourceLine(S.page, now), ...more] });
    }
    const contour = { conical: "Cone", bell: "Bell", tic: "Truncated ideal contour", moc: "Minimum-length contour" }[z.contour], from = { solid: "the solid motor's gas", liquid: "the liquid engine's gas", standalone: "the gas entered on the Nozzle page" }[z.source];
    const source = h("p.small", { id: "cfd-source" }, z.contour ? `${contour}, ${from}. ` : "There is no solved nozzle yet. ", h("a", { href: "#/nozzle" }, "Open the Nozzle page"));
    const out = [list, source, choice("Region", "domain", [["nozzle_plume", "Nozzle and plume"], ["nozzle", "Nozzle alone"]]), choice("Flow", "start", [["steady", "Steady"], ["sudden", "Sudden start"]], { onChange: (v) => (v === "sudden" && S.inp.model === "turbulent" ? set({ start: v, model: "laminar" }, "Flow: Sudden start, laminar") : set({ start: v }, `Flow: ${v === "sudden" ? "Sudden start" : "Steady"}`)) })];
    if (S.inp.start === "sudden") out.push(number("Follow it for", "t_end_s", "time", { optional: true, auto: S.est && S.est.t_end_s ? S.est.t_end_s : undefined, min: 1e-7, max: 60, unit: "ms", says: "Time after the start at which the run ends; left empty: until the flow has settled" }),
      says("From ambient gas at rest, with chamber conditions at the inlet from the first instant. A real ignition is slower."));
    return card({ title: "Case", id: "card-cfd-case", body: out });
  }

  function conditionsCard() {
    const i = S.inp, z = S.page.nozzle;
    if (isCase("design")) return null;
    if (isCase("solid")) return card({ title: "Conditions", id: "card-cfd-conditions", body: [gasChoice(), i.gas === "own" ? number("Molar mass", "molar_mass_kg_mol", "molar_mass", { min: 0.002, max: 0.2 }) : null,
      says("The burning wall gives the mass flow and the temperature of the propellant's gas; the pressure comes from the flow through the throat. The flow does not change the burn rate.")].filter(Boolean) });
    const own = (key, fallback) => (v) => set({ [key.choice]: v, ...(v === key.on && i[key.value] == null ? { [key.value]: fallback } : {}) }, `${key.label} changed`);
    const chamber = { choice: "chamber", on: "own", value: "pc_Pa", label: "Chamber pressure" }, ambient = (v) => set({ ambient: v, ...(v === "altitude" && i.altitude_m == null ? { altitude_m: 0 } : {}), ...(v === "own" && i.ambient_p_Pa == null ? { ambient_p_Pa: z.ambient_p_Pa ?? 101325 } : {}) }, "Surroundings changed");
    return card({ title: "Conditions", id: "card-cfd-conditions", body: [
      choice("Chamber pressure", "chamber", [["average", "Average"], ["highest", "Highest"], ["own", "Own"]], { onChange: own(chamber, z.pc_Pa || 3e6) }),
      i.chamber === "own" ? number("Pressure", "pc_Pa", "pressure", { min: 1e3, max: 1e9 }) : says("From the engine: ", num(i.chamber === "highest" ? z.pc_max_Pa : z.pc_Pa, "pressure"), "."),
      choice("Surroundings", "ambient", [["engine", "The engine's"], ["altitude", "Altitude"], ["own", "Own"]], { onChange: ambient }),
      i.ambient === "altitude" ? number("Altitude", "altitude_m", "altitude", { min: 0, max: 100000 }) : i.ambient === "own" ? number("Ambient pressure", "ambient_p_Pa", "pressure", { min: 0, max: 1e8 }) : says("The pressure the engine was worked out for: ", num(z.ambient_p_Pa, "pressure"), "."),
      number("Ambient temperature", "ambient_T_K", "temperature", { min: 100, max: 1000 }),
      gasChoice(),
      i.gas === "own" ? number("Molar mass", "molar_mass_kg_mol", "molar_mass", { min: 0.002, max: 0.2 }) : null,
      i.domain === "nozzle_plume" ? number("Plume length, exit diameters", "plume_length_d", "ratio", { units: ["1"], optional: true, min: 2, max: 40, says: "How far behind the exit the plume is followed; left empty: 6, and longer when the jet needs it" }) : null].filter(Boolean) });
  }

  const gasChoice = () => choice("Molar mass of the gas", "gas", [["engine", "The engine's"], ["own", "Own"]], { onChange: (v) => set({ gas: v, ...(v === "own" && S.inp.molar_mass_kg_mol == null ? { molar_mass_kg_mol: 0.024 } : {}) }, "Molar mass changed") });

  function meshCard() {
    const c = S.page.choices;
    const presets = choice("Mesh", "mesh", PRESETS, { onChange: (v) => set({ mesh: v, ...(v === "custom" && S.inp.cells == null ? { cells: (S.est && S.est.cells) || c.presets.medium } : {}) }, `Mesh: ${PRESETS.find(([k]) => k === v)[1]}`) });
    return card({ title: "Mesh", id: "card-cfd-mesh", body: [presets, S.inp.mesh === "custom" ? number("Cells", "cells", "ratio", { units: ["1"], whole: true, sig: 7, min: c.cells[0], max: c.cells[1] }) : null, h("div", { id: "cfd-estimate", "aria-live": "polite" })].filter(Boolean) });
  }

  function solverCard() {
    const c = S.page.choices;
    const where = segmented({ label: "Worked out by", options: [["gpu", "Graphics card"], ["cpu", "Processor"]], value: byCard() ? "gpu" : "cpu", small: true, onChange: (v) => { S.where = v; renderEstimate(); renderInputs(); renderTopbar(); } });
    where.id = "in-cfd-where";
    return card({ title: "Solver", id: "card-cfd-solver", body: [
      isCase("nozzle") ? choice("Model", "model", MODELS, { onChange: (v) => (v === "turbulent" && S.inp.start === "sudden" ? set({ model: v, start: "steady" }, "Model: Turbulent, steady flow") : set({ model: v }, `Model: ${MODELS.find(([k]) => k === v)[1]}`)) }) : null,
      says(isCase("solid") ? "Inviscid and steady: friction in a port is small beside the momentum the entering gas takes up." : isCase("design") ? "Inviscid and steady: the drag table takes the friction from the drag build-up." : MODEL_SAYS[S.inp.model]),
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
    inputsHost.replaceChildren(...[caseCard(), conditionsCard(), meshCard(), solverCard(), cardCard()].filter(Boolean));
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
    if (!S.inp) return;                                                       // the card answered before the project was read: onState asks again
    if (!source().ready) { S.est = null; S.estError = null; renderEstimate(); renderTopbar(); return; }          // nothing to lay a mesh in yet
    const had = S.est && S.est.port;
    try { const e = await api.post("/v1/cfd/estimate", { inputs: S.inp, adapter: S.card || {} }); if (n !== asked) return; S.est = e; S.estError = null; } catch (e) { if (n !== asked) return; S.est = null; S.estError = (e && e.info) || { message: String(e) }; }
    renderEstimate();
    if (isCase("solid") && JSON.stringify(had || null) !== JSON.stringify((S.est && S.est.port) || null)) renderInputs();          // the motor's own numbers at the instant stand among the inputs
    renderTopbar();
    const host = document.getElementById("cfd-adapter");
    if (host && S.card) host.replaceChildren(...cardName());
    measure();
  }, 60);
  /** One short measurement when this card has not worked on a flow of this kind and about this size yet. It ends when the page is left, so that no other page waits for the card, and starts again when the page is back. */
  async function measure() {
    const e = S.est, key = e && S.card && `${S.card.name}|${e.cells}|${S.inp.model}|${S.inp.geometry_source}|${S.inp.domain}`;
    if (!e || !S.card || S.card.fallback === "never" || !byCard() || e.time.measured_near || !e.memory.fits || !S.page.inputs || frame.el.hidden || S.measured.has(key) || R.running()) return;
    S.measured.add(key);
    try { const r = await R.measure(() => frame.el.hidden); if (r === null) { S.measured.delete(key); if (!frame.el.hidden) measure(); } else if (r) estimate(); } catch (_) { /* the estimate stays without a time; a run says what is wrong */ }
  }
  function renderEstimate() {
    const host = inputsHost.querySelector("#cfd-estimate");
    if (!host) return;
    if (S.estError) { host.replaceChildren(banner("warning", `${S.estError.message}${S.estError.fix ? `. ${S.estError.fix.charAt(0).toUpperCase()}${S.estError.fix.slice(1)}` : ""}`)); return; }
    const e = S.est;
    if (!e) { host.replaceChildren(says(source().ready ? "Counting the cells" : isCase("solid") ? "Cells, memory and time appear when the motor has been simulated. Start CFD does that first." : isCase("design") ? "Cells, memory and time appear when there is a rocket." : "Cells, memory and time appear when the nozzle has been solved. Start CFD solves it first.")); return; }
    const m = e.memory, t = e.time, row = (key, k, v) => [h("dt", k), h("dd.mono", { dataset: { est: key } }, v)];
    const time = !byCard() ? (e.cpu_possible ? between(t.cpu_seconds / 2, t.cpu_seconds * 2) : "too large for the processor") : t.seconds === null ? (S.card ? "being measured" : "—") : between(t.low_s, t.high_s);
    host.replaceChildren(h("dl.inspector-dl.ff-estimate", ...row("cells", "Cells", `${n0(e.cells)} (${e.columns} × ${e.rows})`), ...row("memory", "Memory", megabytes(m.bytes)), ...row("limit", "Limit", m.limit_bytes ? `${megabytes(m.limit_bytes)} (${m.percent} %)` : "not known"),
      ...(e.time_points > 1 ? row("points", "Mach numbers", String(e.time_points)) : []), ...row("time", "Time", time), ...row("iterations", "Iterations", `about ${n0(+digits(t.iterations, 2))}`)),
    ...(!m.fits && byCard() ? [h("div", { id: "cfd-too-large" }, banner("error", `This mesh needs ${megabytes(m.bytes)}, more than the limit. The largest that fits has about ${n0(m.largest_cells || 0)} cells.`))] : []),
    ...(!byCard() && !e.cpu_possible ? [banner("warning", `The processor takes meshes up to ${n0(S.page.choices.cpu_cells)} cells: choose Coarse or Draft.`)] : []));
  }

  // ------------------------------------------------------------------ Field sheet (UX-CF2)
  const bannerHost = h("div.sheet-banner"), runHost = h("div", { id: "cfd-run" });
  const KPI = { cells: ["Cells", "ratio"], orders: ["Residual drop, powers of ten", "mach"], mach: ["Exit Mach number", "mach"], thrust: ["Thrust", "thrust"], isp: ["Specific impulse", "isp"], core: ["Highest Mach number in the port", "mach"], head: ["Pressure at the head end", "pressure"], mdot: ["Mass flow", "mass_flow"],
    at: ["Mach number shown", "mach"], cd: ["Pressure drag coefficient of the body", "ratio"], points: ["Mach numbers settled", "ratio"] };
  const WHOLE = { sig: 1 };                                                                                  // as many figures as the count has
  const KPI_OF = { nozzle: ["cells", "orders", "mach", "thrust", "isp"], solid: ["cells", "orders", "core", "head", "mdot"], design: ["cells", "orders", "at", "cd", "points"] };
  const kpis = Object.fromEntries(Object.entries(KPI).map(([k, [label, kind]]) => [k, kpi({ label, value: null, kind, id: `cfd-kpi-${k}`, numOpts: k === "points" ? WHOLE : undefined })]));
  /** The numbers above the picture, by the case of the result. */
  function kpiValues(v) {
    const c = v.convergence, all = { cells: v.mesh.cells, orders: c.orders };
    if (v.case.source === "solid") return { ...all, core: Math.max(...v.port.core.map((q) => q.mach), 0), head: v.port.head_pressure_Pa, mdot: v.port.mdot_kg_s };
    if (v.case.source === "design") return { ...all, at: v.case.mach, cd: v.body.cd, points: v.sweep.filter((q) => q.converged).length };
    return { ...all, mach: v.exit.mach, thrust: v.exit.thrust_N, isp: v.exit.isp_s };
  }
  const picker = h("select.text-field", { id: "cfd-field", "aria-label": "Quantity shown" });
  const check = (key, text, on, act) => { const b = h("input", { type: "checkbox", id: `cfd-${key}`, checked: on || null }); b.addEventListener("change", () => act(b.checked)); return h("label.check", b, text); };
  const tool = segmented({ label: "Pointer", options: [["probe", "Point"], ["line", "Line"]], value: "probe", small: true, onChange: (v) => { view.set({ tool: v }); readout.replaceChildren(h("span.muted", v === "line" ? "Drag a line across the flow; the values along it appear below." : HINT)); } });
  tool.id = "cfd-tool";
  const iconBtn = (key, name, text, act) => h("button.icon-btn", { type: "button", id: `cfd-${key}`, "aria-label": text, title: text, onclick: act }, icon(name));
  const HINT = "Point at the flow for its value; a click reads every quantity there.";
  const readout = h("div.section-readout.ff-readout", { id: "cfd-readout" }, h("span.muted", HINT));
  const view = createViewer({ id: "cfd-view", on: { hover, probe: readPoint, line: readLine, broken: () => note() } });
  const bar = h("canvas.ff-bar", { id: "cfd-bar", role: "img", "aria-label": "Colour bar" });
  const barLabel = h("div.ff-bar-label", { id: "cfd-bar-label" });
  const tools = h("div.ff-tools", { role: "toolbar", "aria-label": "Picture" }, h("div.field.ff-pick", h("label.field-label", { for: "cfd-field" }, "Show"), picker), tool,
    check("streamlines", "Streamlines", false, showStreams), check("mesh", "Mesh", false, (v) => { view.set({ lines: v }); note(); }), check("mirror", "Mirror image", true, (v) => view.set({ mirror: v })),
    h("span.ff-zoom", iconBtn("zoom-in", "zoom-in", "Zoom in", () => view.zoom(1.4)), iconBtn("zoom-out", "zoom-out", "Zoom out", () => view.zoom(1 / 1.4)), h("button.btn.small", { type: "button", id: "cfd-fit", onclick: () => view.fit() }, "Everything"), h("button.btn.small", { type: "button", id: "cfd-fit-nozzle", onclick: () => view.fit("nozzle") }, "Nozzle")));
  const colours = h("div", { id: "flow-colours" });
  const fieldFig = figureFrame("Flow field to scale", [labelBadge("cfd-label")], "cfd-field-figure");
  const viewNote = h("span.small.muted", { id: "cfd-view-note" });
  /** A sudden start in time (T31, UX-CF5): the player under the picture. */
  const start = startTab({ view, name: () => S.name, log: (name) => about(name).scale === "log", range: (name) => range(name), bar: () => barOf(), scale: () => { drawBarNow(); renderColours(); }, final: (name) => S.fields.get(name),
    results: () => (S.page && !S.live ? S.page.results : null), lost: () => R.run.frames_lost, shown: (k, playing) => { S.at = k; if (!playing) placesAgain(); } });
  const placesAgain = debounce(() => { if (start.player.playing || S.live) return; if (S.probe) readPoint(S.probe.x, S.probe.r); if (S.line) readLine([S.line.a, S.line.b]); }, 200);
  fieldFig.body.append(tools, view.el, h("div.ff-barrow", barLabel, bar), start.el, readout, viewNote);
  const pointFig = figureFrame("Values at a point", null, "cfd-point-figure"), lineFig = figureFrame("Values along a line", null, "cfd-line-figure"), colourFig = figureFrame("Colours", null, "cfd-colour-figure");
  colourFig.body.append(colours);
  const alongFig = figureFrame("Along the body", null, "cfd-along-figure");
  const emptyHost = h("div", { id: "cfd-empty" });
  sheets.Field.append(bannerHost, runHost, h("div.kpi-row.sheet-kpis", { id: "cfd-kpis" }, KPI_OF.nozzle.map((k) => kpis[k])), emptyHost, fieldFig.el, alongFig.el, h("div.ff-pair", pointFig.el, colourFig.el), lineFig.el);

  const look = (name = S.name) => (S.looks[name] = S.looks[name] || { map: MAPS[name] || "viridis", reverse: false, locked: false, lo: null, hi: null });
  const about = (name = S.name) => (S.page ? S.page.choices.fields.find((f) => f.id === name) : null) || { id: name, label: name, unit: "", scale: "linear" };
  const shownUnit = (name) => S.unit[name] || { a: 1, b: 0, unit: about(name).unit };
  const say = (name, v) => sayIn(shownUnit(name), v);
  async function units() {
    const u = await unitsOf();
    Object.assign(S.unit, u.fields);
    view.set({ length: u.length });
  }

  function hover(cell, x, r) {
    if (cell < 0 || !view.state.values) { readout.replaceChildren(h("span.muted", S.live ? "Mach number of the run as it goes on" : HINT)); return; }
    const L = view.state.length, q = view.state.values[cell];
    readout.replaceChildren(h("strong", `${about(S.live ? "mach" : S.name).label}: `), h("span.mono", { id: "cfd-hover", dataset: { value: String(q), cell: String(cell) } }, say(S.live ? "mach" : S.name, q)), h("span.muted.mono", `  x ${digits(x * L.per_m, 4)} ${L.unit}, r ${digits(Math.abs(r) * L.per_m, 4)} ${L.unit}`));
  }

  function range(name = S.name) {
    const g = look(name), r = S.live ? liveRange() : start.range(name) || (S.page.results && S.page.results.ranges[name]) || { min: 0, max: 1, low: 0, high: 1 };
    if (g.locked && !S.live && g.lo !== null) return [g.lo, g.hi];
    let [lo, hi] = [r.low, r.high];
    if (COLORMAPS[g.map].kind === "diverging" && lo < 0 && hi > 0) { const m = Math.max(-lo, hi); [lo, hi] = [-m, m]; }          // white stands for zero
    return about(name).scale === "log" ? [Math.max(lo, hi * 1e-6), hi] : [lo, hi];
  }
  function liveRange() { const v = view.state.values, t = view.state.mesh && view.state.mesh.there; let hi = 0, lo = Infinity; if (v) for (let k = 0; k < v.length; k++) if (t[k]) { if (v[k] > hi) hi = v[k]; if (v[k] < lo) lo = v[k]; } return { low: view.state.mesh && view.state.mesh.watch === "body" && lo < hi ? lo : 0, high: hi || 1 }; }          // round a body the differences are small beside the air's own speed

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
    if (!S.page.choices.fields.some((f) => f.id === name)) S.name = name = "mach";                    // a quantity that only a turbulent flow has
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
    view.setValues(start.values(name) || S.fields.get(name), log);
    view.set({ range: range(name), mark: leaves(v) });
    drawBarNow();
    note();
    S.perf.field_ms = performance.now() - t0;
    start.update(v).then(() => (start.state.F ? start.changed() : null)).catch((e) => toastError("The start cannot be played", e));
  }
  /** The first place where a criterion lets the flow leave the wall, for the sign on the wall. */
  const leaves = (v) => { if (v.case.source !== "nozzle") return null; const r = (v.screening || []).find((x) => x.separates); if (!r) return null; const m = v.mesh.spec, L = v.mesh.throat_radius_m, i = m.x.findIndex((x) => x * L >= r.x_m - 1e-9); return i < 0 ? null : { x_m: r.x_m, r_m: m.wall[Math.min(i, m.wall.length - 1)] * L }; };
  function note() {
    const s = view.state, out = [];
    if (view.broken) out.push(`No picture: ${view.broken}.`);
    if (s.mark && !S.live) out.push("The orange sign on the wall marks where the flow is likely to leave it.");
    const v = S.page && S.page.results;
    if (v && !S.live && v.case.source === "design" && v.sweep.length + v.lost_machs.length > 1) out.push(`The flow at Mach ${v.case.mach}, the ${v.convergence.converged ? "highest Mach number that settled" : "last point of the sweep"}. One field is kept; the Drag table has every Mach number.`);
    if (v && !S.live && v.case.source === "design") out.push("The dashed line goes on straight behind the base: there is no wake in a flow without friction, and base drag comes from the build-up.");
    if (v && !S.live && v.case.source === "solid" && v.port.estimate) out.push("Estimate: a port that is not round is drawn as a round one of the same area.");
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

  const origin = () => (shows() === "design" ? "nose tip" : "throat");
  // ---- a point (UX-CF2)
  async function readPoint(x, r) {
    if (S.live || !S.page || !S.page.results) return;
    try {
      const d = await api.post("/v1/cfd/probe", { x_m: x, r_m: r, frame: start.frame() });
      S.probe = { x, r, d };
      view.set({ probe: [x, r] });
      renderPoint();
    } catch (e) { toastError("Could not read the values", e); }
  }
  function renderPoint() {
    const q = S.probe || { x: null, r: null, d: null };
    const at = (key, label2, kind) => numberInput({ label: label2, quantity: "length", kind: "length", value: q[key], inline: true, optional: true, empty: "—", id: `in-cfd-probe-${key}`, onCommit: (v) => { if (v === null) return; const n = { x: q.x ?? 0, r: q.r ?? 0, [key]: v }; readPoint(n.x, n.r); } });
    const has = q.d && q.d.inside;
    pointFig.body.replaceChildren(h("div.ff-place", at("x", `Distance from the ${origin()}`), at("r", "Radius")),
      q.d && !has ? h("p.small.muted", { id: "cfd-probe-values" }, "Outside the flow.") : has ? h("div", { id: "cfd-probe-values" }, facts(S.page.choices.fields.map((f) => ({ id: f.id, title: f.label, value: q.d.values[f.id], kind: KIND[f.id] })), "cfd-probe-facts")) : says("Click into the picture, or enter a place. With the keyboard: move the picture with the arrow keys, Enter reads its middle."));
  }

  // ---- a line
  async function readLine([a, b]) {
    if (S.live || !S.page || !S.page.results) return;
    try {
      const d = await api.post("/v1/cfd/line", { from: a, to: b, points: 300, frame: start.frame() });
      S.line = { a, b, d };
      view.set({ line: [a, b] });
      await renderLine();
    } catch (e) { toastError("Could not read the values along the line", e); }
  }
  async function renderLine() {
    const q = S.line, rx = q ? null : S.page && S.page.results ? defaultLine() : [[0, 0], [1, 0]], A = q ? q.a : rx[0], B = q ? q.b : rx[1];
    const at = (key, label2, end, k) => numberInput({ label: label2, quantity: "length", value: (end === "a" ? A : B)[k], inline: true, id: `in-cfd-line-${key}`, onCommit: (v) => { const a = [...A], b = [...B]; (end === "a" ? a : b)[k] = v; readLine([a, b]); } });
    const inputs = h("div.ff-place", at("ax", `A: distance from the ${origin()}`, "a", 0), at("ar", "A: radius", "a", 1), at("bx", `B: distance from the ${origin()}`, "b", 0), at("br", "B: radius", "b", 1));
    closePlots(lineFig.body);
    if (!q) { lineFig.body.replaceChildren(inputs, h("div.btn-row", h("button.btn.small", { type: "button", id: "cfd-line-axis", onclick: () => readLine(defaultLine()) }, shows() === "design" ? "Beside the body" : "Along the axis"), says("Or choose Line above and drag one across the picture."))); return; }
    const name = S.name, u = shownUnit(name), L = view.state.length, v = q.d.fields[name];
    const pl = plot({ title: `${about(name).label} from A to B`, id: "cfd-line-plot", x: { label: "Distance from A", unit: L.unit, values: q.d.distance_m.map((x) => x * L.per_m) }, y: { label: about(name).label, unit: u.unit, log: about(name).scale === "log" }, series: [{ label: about(name).label, values: v.map((x) => (x === null ? null : u.a * x + u.b)), role: "current" }], height: 220, filename: "flow_field_line.csv" });
    lineFig.body.replaceChildren(inputs, pl, h("div.btn-row", saveButton("Every quantity along this line (CSV)", "cfd-save-line", () => api.post("/v1/cfd/line", { from: q.a, to: q.b, points: 300, save: true, frame: start.frame() })), h("button.btn.small", { type: "button", id: "cfd-line-axis", onclick: () => readLine(defaultLine()) }, shows() === "design" ? "Beside the body" : "Along the axis")));
  }
  const defaultLine = () => { const m = view.state.mesh; if (!m) return [[0, 0], [0.1, 0]]; if (shows() === "design") { const L = S.page.results.body.length_m, R = 1.5 * S.page.results.body.diameter_m; return [[-0.1 * L, R], [1.15 * L, R]]; } const [x0, x1] = extent(m); return [[x0, 0], [x1, 0]]; };

  // ---- along the port or the body (T29)
  let alongSeq = 0;
  async function renderAlong(v) {
    const n = ++alongSeq, src = v.case.source;
    alongFig.el.hidden = src === "nozzle";
    if (src === "nozzle") return;
    alongFig.el.querySelector("figcaption > span").textContent = src === "solid" ? "Along the port" : "Along the body";
    const L = view.state.length, u = shownUnit("pressure_Pa"), q = src === "solid" ? v.port.along : v.lines.skin, x = { label: `Distance from the ${origin()}`, unit: L.unit, values: q.x_m.map((a) => a * L.per_m) };
    if (n !== alongSeq) return;
    closePlots(alongFig.body);
    alongFig.body.replaceChildren(...(src === "solid" ? [
      plot({ title: "Mean pressure in the port", id: "cfd-along-pressure", x, y: { label: "Pressure", unit: u.unit }, series: [{ label: "Mean pressure", values: q.pressure_Pa.map((a) => u.a * a + u.b), role: "current" }], height: 190, syncKey: "cfd-along", filename: "port_pressure.csv" }),
      plot({ title: "Mean Mach number in the port", id: "cfd-along-mach", x, y: { label: "Mach number", unit: "" }, series: [{ label: "Mean Mach number", values: q.mach, role: "current" }], height: 190, syncKey: "cfd-along", filename: "port_mach.csv" })]
      : [plot({ title: `Pressure coefficient on the body at Mach ${v.case.mach}`, id: "cfd-along-cp", x, y: { label: "Pressure coefficient", unit: "" }, series: [{ label: "Pressure coefficient", values: q.cp, role: "current" }], height: 220, filename: "body_pressure.csv" }), says("Zero: the pressure of the air far ahead. Above zero the air pushes on the body, below it pulls.")]));
  }

  // ------------------------------------------------------------------ Residuals sheet (UX-CF4, CFD-07, CFD-10)
  const convFig = figureFrame("Convergence", null, "cfd-convergence"), resFig = figureFrame("Residual", null, "cfd-residual-figure"), intFig = figureFrame("Thrust and Mach number during the run", null, "cfd-integral-figure"),
    forceFig = figureFrame("Forces", null, "cfd-forces-figure"), screenFig = figureFrame("Flow separation screening", null, "cfd-screening-figure"), compareFig = figureFrame("Beside one-dimensional flow", null, "cfd-compare-figure"), warnFig = figureFrame("Warnings", null, "cfd-warnings"),
    resEmpty = h("div"), title = h("table.title-block", { "aria-label": "Title block" });
  const resultFigs = [convFig, forceFig, screenFig, compareFig, warnFig];
  sheets.Residuals.append(resEmpty, convFig.el, resFig.el, intFig.el, forceFig.el, compareFig.el, screenFig.el, warnFig.el, title);

  /** The curves of a run in shown units, by its case. H: iteration, residual and what this case has beside it. */
  async function curves(H) {
    const out = { x: H.iteration, list: [["residual", "Residual of the density", "Residual", "", H.residual.map((v) => (v > 0 ? v : null)), true]] };
    if (H.cd) out.list.push(["cd", "Drag coefficient of the body", "Drag coefficient", "", H.cd]);
    else if (H.source === "solid") out.list.push(["flow", "Gas that leaves over gas that is made", "Out over in", "", H.mass_out_kg_s.map((v, k) => v / H.mass_in_kg_s[k])], ["mach", "Mach number at the end of the mesh", "Mach number", "", H.mach]);
    else { const t = await seriesInUnit([H.thrust_N], "thrust"); out.list.push(["thrust", "Thrust", "Thrust", t.unit, t.arrays[0]], ["mach", "Mach number at the exit", "Mach number", "", H.mach]); }
    return out;
  }
  async function drawCurves(H, live) {
    const c = await curves(H), key = c.list.map((q) => `${q[0]}${q[3]}`).join();
    if (S.plots && S.plots.key === key && S.plots.list[0].isConnected) { S.plots.list.forEach((pl, k) => pl.setValues(c.x, [c.list[k][4]])); S.plots.live = live; return; }
    closePlots(resFig.body); closePlots(intFig.body);
    const made = c.list.map(([k, text, label, unit, values, log]) => plot({ title: text, id: `cfd-plot-${k}`, x: { label: "Iteration", unit: "", values: c.x }, y: { label, unit, log: !!log }, series: [{ label, values, role: "current" }], height: log ? 230 : 180, syncKey: "cfd-run", filename: `flow_field_${k}.csv` }));
    S.plots = { key, live, list: made };
    resFig.body.replaceChildren(made[0]);
    intFig.body.replaceChildren(...made.slice(1));
    intFig.el.querySelector("figcaption > span").textContent = H.cd ? "Drag during the run" : H.source === "solid" ? "Flow during the run" : "Thrust and Mach number during the run";
  }
  function liveHistory() {
    const H = R.run.history, head = R.run.head, s = head.meta, rows = H.length > 600 ? H.filter((_, k) => k % Math.ceil(H.length / 600) === 0 || k === H.length - 1) : H, out = { iteration: rows.map((r) => r[0]), residual: rows.map((r) => r[1]) };
    if (head.watch === "body") return { ...out, cd: rows.map((r) => R.dragOf(head, r[2])) };
    if (head.watch === "port") return { ...out, source: "solid", mass_in_kg_s: rows.map((r) => r[4]), mass_out_kg_s: rows.map((r) => r[5]), mach: rows.map((r) => r[3]) };
    const u = 2 * Math.PI * s.scale.pressure_Pa * s.scale.length_m ** 2, pa = Math.PI * s.exit_radius ** 2 * s.ambient_p * s.scale.pressure_Pa * s.scale.length_m ** 2;
    return { ...out, thrust_N: rows.map((r) => r[2] * u - pa), mach: rows.map((r) => r[3]) };
  }
  /** Which Mach number of a sweep the curves are of. */
  const pointHost = h("div.ff-place", { id: "cfd-history-point", hidden: true });
  resFig.el.insertBefore(pointHost, resFig.body);
  function storedHistory(v) {
    const list = v.histories || [];
    pointHost.hidden = list.length < 2;
    if (list.length < 2) return { ...v.convergence.history, source: v.case.source };
    const k = Math.max(0, list.findIndex((q) => q.mach === (S.point ?? v.case.mach))), sel = h("select.text-field", { id: "cfd-history-mach" }, list.map((q, j) => h("option", { value: String(j), selected: j === k || null }, `Mach ${q.mach}`)));
    sel.addEventListener("change", () => { S.point = list[+sel.value].mach; drawCurves({ ...list[+sel.value].history, source: "design" }, false).catch(() => {}); });
    pointHost.replaceChildren(h("div.field.ff-pick", h("label.field-label", { for: "cfd-history-mach" }, "Curves of"), sel));
    return { ...list[k].history, source: "design" };
  }

  const cred = (method) => ((S.page && S.page.credibility) || []).find((c) => c.method_id === method);
  const credOf = () => cred({ solid: "cfd.port", design: "cfd.body" }[shows()] || "cfd.euler") || cred("cfd.euler");
  const table = (idd, head, rows, foot = null) => h("div.ff-scroll", h("table.lq-table", { id: idd }, h("thead", h("tr", head.map((t, k) => h(k ? "th.right" : "th", { scope: "col" }, t)))), h("tbody", rows)), foot);
  function renderResiduals() {
    const v = S.page && S.page.results;
    for (const f of resultFigs) f.el.hidden = !v;
    const src = shows();
    if (v) { screenFig.el.hidden = src !== "nozzle"; compareFig.el.hidden = src === "design"; forceFig.el.hidden = src === "design"; }
    title.hidden = !v;
    const live = S.live && R.run.head && R.run.history.length > 2;
    resFig.el.hidden = intFig.el.hidden = !v && !live;
    resEmpty.replaceChildren(...(!v && !live ? [emptyState({ iconName: "chart-line", text: "The residual, the forces and the screening appear here when a flow field runs.", action: "Open Field", onAction: () => frame.setTab(0) })] : []));
    if (live) { pointHost.hidden = true; drawCurves(liveHistory(), true).catch(() => {}); }
    if (!v) return;
    const c = v.convergence;
    if (!live) drawCurves(storedHistory(v), false).catch((e) => resFig.body.replaceChildren(banner("error", errText(e))));
    const row = (id2, t, value, kind) => ({ id: id2, title: t, value, kind }), pct = percent;
    const e = credOf();
    convFig.body.replaceChildren(h("div.lq-cap", verdictBadge(c, "cfd-verdict"), verifyBadge(v.badge, e ? (a) => openCredibility(a, e) : null), labelBadge()),
      facts([row("iterations", "Iterations", c.iterations, "ratio"), ...(c.orders !== null ? [row("orders", "Residual fell by, powers of ten", c.orders, "mach")] : []), ...(c.time_reached_s !== null ? [row("time", "Time followed", c.time_reached_s, "time")] : []), row("seconds", "Run time", v.solver.seconds, "time"), row("cells", "Cells", v.mesh.cells, "ratio")], "cfd-convergence-facts"),
      h("dl.inspector-dl.fact-list", h("dt", v.balance.steady ? "Flow out less flow in" : "Flow out less flow in, at the end"), h("dd.mono", { id: "cfd-mass-balance" }, pct(v.balance.mass)), ...(v.balance.force === null ? [] : [h("dt", src === "solid" ? "Forces on the walls less the momentum that leaves" : "Forces on the walls less thrust at the exit"), h("dd.mono", { id: "cfd-force-balance" }, pct(v.balance.force))]), h("dt", "Worked out by"), h("dd", { id: "cfd-solver" }, v.solver.adapter ? `${v.solver.name}: ${v.solver.adapter}` : v.solver.name)));
    const f = v.forces, flow = (x, k) => h("td.right.mono", num(x, k));
    if (src === "solid") forceFig.body.replaceChildren(table("cfd-forces", ["Part", "Axial force"], f.rows.map((r) => h("tr", { dataset: { row: r.id } }, h("th", { scope: "row" }, r.part), flow(r.axial_N, "force")))), says("Of the gas on the walls inside the motor; forward is positive. The mesh ends a short way behind the throat, so the sum is not the motor's thrust."));
    else if (src === "nozzle") forceFig.body.replaceChildren(table("cfd-forces", ["Part", "Axial force", "Normal force", "Pitching moment"], f.rows.map((r) => h("tr", { dataset: { row: r.id } }, h("th", { scope: "row" }, r.part), flow(r.axial_N, "force"), flow(r.normal_N, "force"), flow(r.moment_Nm, "moment")))),
      h("dl.inspector-dl.fact-list", h("dt", "Pitch damping"), h("dd.mono", num(f.pitch_damping_Nms, "ratio"), " N·m·s")), says(`Forward is positive; moments about the ${f.moment_about}. ${f.note}`));
    if (src !== "design") compareFig.body.replaceChildren(table("cfd-compare", ["Quantity", "Flow field", "One-dimensional", "Difference"], v.compare.map((r) => h("tr", { dataset: { row: r.id } }, h("th", { scope: "row" }, r.label), flow(r.flow, kindOf(r.id)), flow(r.one_dimensional, kindOf(r.id)), h("td.right.mono", r.difference === null ? "—" : `${r.difference > 0 ? "+" : ""}${(100 * r.difference).toFixed(2)} %`)))),
      says(src === "solid" ? `One-dimensional: the motor's own simulation, and in each port the Mach number of the same gas through the same area. The core Mach number on the Solid Motor page also counts the gas from the segment's aft face: ${v.port.core.map((q) => (q.mach_sol15 === null ? "—" : digits(q.mach_sol15, 3))).join(", ")}.` : "One-dimensional: the same gas through the same areas, with the contour's factor for divergence."));
    const s = cred("nozzle.screening");
    if (src === "nozzle") screenFig.body.replaceChildren(table("cfd-screening", ["Place", "Mach number", "Pressure over ambient", "Verdict"], v.screening.map((r) => h("tr", { dataset: { row: r.where } }, h("th", { scope: "row" }, r.label), flow(r.mach, "mach"), flow(r.pressure_over_ambient, "ratio"),
      h("td.right", r.separates ? h("span.badge.warning", icon("triangle-exclamation-point"), h("span", "Separation likely")) : h("span.badge.success", icon("circle-check"), h("span", "Attached")))))),
    h("div.lq-cap", verifyBadge("ESTIMATE", s ? (a) => openCredibility(a, s) : null), says("Summerfield and Schmucker, with the wall pressure of this flow field. The picture itself always shows a nozzle that flows full.")));
    const w = S.page.warnings || [];
    warnFig.body.replaceChildren(w.length ? h("ul.warn-list", w.map((t) => h("li", icon("triangle-exclamation-point"), t))) : says("No warnings."));
    title.replaceChildren(titleBlock([["Project", (project.status && project.status.name) || "Untitled"], ["Case", caseName(v)], ["Model", v.case.model_name], ["Mesh", `${n0(v.mesh.cells)} cells`], ["Credibility", `${v.badge}, ${LABEL.toLowerCase()}`]]).firstChild);
  }
  const KINDS = { mdot_kg_s: "mass_flow", mach: "mach", pressure_Pa: "pressure", thrust_vac_N: "thrust", thrust_N: "thrust", nozzle_total_pressure_Pa: "pressure" };
  const kindOf = (id2) => KINDS[id2] || (id2.startsWith("core_mach_") ? "mach" : "ratio");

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
    const [pa, pc] = await Promise.all([format({ value: v.case.ambient_p_Pa ?? v.gas.p0_Pa, kind: "pressure" }), format({ value: v.gas.p0_Pa, kind: "pressure" })]), ink = themeInk();
    const text = captions(v, about(name).label, { ambient: pa.text, chamber: pc.text, at: start.moment() });
    const out = savedPicture({ s: view.state, values: start.values(name) || S.fields.get(name), bar: barOf(), text, project: (project.status && project.status.name) || "", font: ink.font });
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
    files.body.append(h("ul.ff-files", line(saveButton("Flow field (VTK)", "cfd-save-vtk", () => api.post("/v1/cfd/vtk", { frame: start.frame() })), "Every cell with every quantity, in SI units, for ParaView or VisIt."),
      line(saveButton("Values along a line (CSV)", "cfd-save-csv", () => api.post("/v1/cfd/line", { from: a[0], to: a[1], points: 500, save: true, frame: start.frame() })), q ? "Along the line of the Field tab, 500 points, SI units." : `${shows() === "design" ? "Beside the body" : "Along the axis"}, 500 points, SI units. Draw a line on the Field tab to take another one.`)),
    ...(v.sweep ? [h("ul.ff-files", line(saveButton("Drag table (CSV)", "cfd-save-table-2", () => api.post("/v1/cfd/table", {})), "Every Mach number of the sweep with the drag of every part."))] : []),
    says("Every picture carries its case, solver, model, mesh and iterations, the colour bar with its unit, and the words nonreacting and preliminary." + (v.case.start === "sudden" ? ` Of a sudden start: the frame the Field tab shows${start.moment() ? `, ${digits(start.moment().time_s * 1000, 4)} ms after the start` : ", now the end of the run"}. Its video and image sequence: Record on the Field tab.` : "")));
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
    const many = r.head && r.head.machs && r.head.machs.length > 1 ? r.head.machs.length : 0;
    runHost.querySelector("#cfd-run-what").textContent = last ? (sudden ? "Following the start" : many ? `Mach ${r.head.mach} (${r.head.point + 1} of ${many})` : "Working out the flow") : j.message;
    if (many) runPoints(r.points);
    runHost.querySelector("#cfd-run-text").textContent = last ? `iteration ${n0(last[0])}, ${sudden ? `${(last[6] * r.head.meta.scale.time_s * 1000).toPrecision(3)} ms` : `residual down ${Math.max(0, r.monitor.fallen).toFixed(1)} powers of ten`}${t !== null ? `, about ${span(t)} left` : ""}` : "";
    runHost.querySelector("#cfd-stop").disabled = !last;
    const b = runHost.querySelector("#cfd-run-bar");
    b.setAttribute("aria-valuenow", String(pct)); b.firstChild.style.width = `${pct}%`;
  }
  /** The finished Mach numbers of a sweep that goes on. */
  function runPoints(points) {
    const box = runHost.querySelector(".ff-run");
    let list = box.querySelector("#cfd-run-points");
    if (!points.length || (list && list.children.length === points.length)) return;
    if (!list) box.append(list = h("ul.ff-points", { id: "cfd-run-points", "aria-label": "Finished Mach numbers" }));
    list.replaceChildren(...points.map((q) => h("li", { dataset: { mach: String(q.mach) } }, h("strong", `Mach ${q.mach}`), h("span.mono", q.verdict === "diverged" ? "diverged" : `drag ${digits(q.cd, 3)}${["converged", "floor"].includes(q.verdict) ? "" : ", not settled"}`))));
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
      S.point = null;
      const done = r.job.state === "done";
      refresh().then(async () => { await load(); S.stamp = null; S.probe = S.line = null; view.set({ probe: null, line: null }); await renderAll(); if (done) { const c = S.page.results && S.page.results.convergence; const w = S.page.results && S.page.results.sweep; if (w && w.length > 1) setLastAction(`Flow field: ${w.filter((q) => q.converged).length} of ${w.length} Mach numbers settled`); else if (c) setLastAction(`Flow field: ${c.words} after ${n0(c.iterations)} iterations`); } estimate(); }).catch((e) => toastError("Could not show the flow field", e));
    }
    if (!frame.el.hidden) renderRun();
  });

  // ------------------------------------------------------------------ everything together
  function renderField() {
    const v = S.page && S.page.results, show = !!v || S.live, stale = S.page && S.page.status === "stale";
    picker.replaceChildren(...(S.page ? S.page.choices.fields.map((f) => h("option", { value: f.id, selected: f.id === (S.live ? "mach" : S.name) || null }, f.label)) : []));
    picker.disabled = S.live;
    bannerHost.replaceChildren(...[S.page && S.page.error ? banner("error", errText({ info: S.page.error })) : null, stale && !S.live ? banner("warning", `Inputs or the ${SOURCE[shows() || "nozzle"].what} changed since this flow field was worked out. The picture shows the old one until you start again.`) : null].filter(Boolean));
    bannerHost.firstChild && stale && (bannerHost.lastChild.id = "cfd-stale");
    fieldFig.el.hidden = !show;
    for (const f of [pointFig, colourFig, lineFig]) f.el.hidden = !v || S.live;
    if (!v || S.live) alongFig.el.hidden = true;
    document.getElementById("cfd-fit-nozzle") && (document.getElementById("cfd-fit-nozzle").textContent = (S.live && R.run.head ? R.run.head.watch === "body" : shows() === "design") ? "Body" : "Nozzle");
    pointFig.el.parentElement.hidden = !v || S.live;
    document.getElementById("cfd-kpis") && (document.getElementById("cfd-kpis").hidden = !v || S.live);
    const c = v && v.convergence, e = v && credOf(), val = v ? kpiValues(v) : {}, names = KPI_OF[shows() || "nozzle"], row = document.getElementById("cfd-kpis");
    if (row && row.dataset.of !== names.join()) { row.dataset.of = names.join(); row.replaceChildren(...names.map((k) => kpis[k])); }
    if (names.includes("points") && v) WHOLE.sig = String(val.points).length;
    for (const k of names) kpis[k].update({ value: v ? val[k] : null, credibility: v && !["cells", "orders", "at", "points"].includes(k) ? e || undefined : undefined, stale: !!stale });
    kpis.orders.hidden = !!v && c.orders === null;
    const say2 = S.page && SOURCE[S.inp.geometry_source], src = S.page && source(), none = src && !src.ready && ["absent", "failed"].includes(src.status);
    emptyHost.replaceChildren(...(show || !S.page ? [] : [emptyState(none ? { iconName: say2.icon, text: src.status === "failed" ? say2.failed : say2.none, action: say2.open, onAction: () => { location.hash = say2.href; } }
      : { iconName: say2.icon, text: say2.start, action: "Start CFD", onAction: () => runPrimary() })]));
  }
  async function renderAll() {
    renderField();
    renderRun();
    renderBadges(project.status);
    if (S.page.results && !S.live && S.tab === "Field") {
      await showField();
      if (!S.page.results || S.live) return;                                   // another project was opened, or a run began, while the field came: the redraw of that has the page now
      renderColours(); await renderAlong(S.page.results); renderPoint(); await renderLine();
    }
    if (S.tab === "Residuals") renderResiduals();
    if (S.tab === "Drag table") drag.render();
    if (S.tab === "Export") await renderExport();
    renderTopbar();
  }
  const drag = dragTableSheet(sheets["Drag table"], { page: () => S.page, live: () => S.live, saveButton, save: () => api.post("/v1/cfd/table", {}), openField: () => frame.setTab(0),
    chooseSweep: async () => { await set(caseChange(S.inp, "design"), "Case: outside of the rocket"); frame.setTab(0); },
    send: async () => {
      try {
        const got = await api.post("/v1/cfd/send", {});
        await refresh();
        await load();
        drag.render();
        const n = got.sent.machs.length, out = got.sent.left_out_points.length;
        toast("success", "Sent to Aerodynamics", { message: `${n} Mach numbers${out ? `, ${out} left out because they did not settle` : ""}. ${got.used_by_the_flight ? "The flight uses this table." : "Choose CFD there to fly with it."}` });
        setLastAction("Drag table sent to Aerodynamics");
      } catch (e) { toastError("The drag table was not sent", e); }
    } });
  picker.addEventListener("change", async () => { S.name = picker.value; try { await showField(); renderColours(); renderPoint(); if (S.line) await renderLine(); } catch (e) { toastError("Could not show this quantity", e); } });

  function renderBadges(st) {
    const s = pageState(p.modules), v = S.page && S.page.results;
    stateRow.replaceChildren(...[s ? stateBadge(R.running() ? "solving" : s) : null, v && !S.live ? verdictBadge(v.convergence, "cfd-badge") : null].filter(Boolean));
    const why = (st && ((st.modules.cfd || {}).why || []).map((w) => ({ severity: "note", what: `flow field: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))) || [];
    const own = ((S.page && v && S.page.warnings) || []).map((w) => ({ severity: "warning", what: w, why: "reported with the flow field" }));
    stateRow.append(pageWarnings(id, own.length + why.length, () => openDrawer("warnings", warningsPanel({ warnings: [...own, ...why], methods: ["Finite volumes, second order, HLLC flux, on a mesh fitted to the walls", "Convergence: residual, force, Mach number and flow", ...(shows() === "solid" ? ["Port: gas enters from the burning wall with the motor's own mass flow and temperature"] : shows() === "design" ? ["Body: the active stages' outline on the axis, with a straight sting behind the base"] : ["Separation: Summerfield and Schmucker"])],
      leftOut: shows() === "solid" ? ["erosive burning and any other effect of the flow on the burn rate", "slots and corners of a port that is not round", "friction and turbulence", "particles", "heat into the wall"] : shows() === "design" ? ["fins, lugs, buttons, pods and boosters", "angle of attack", "friction and turbulence", "the wake behind the base", "the motor's jet"]
        : ["combustion and reactions in the plume", "turbulence", "mixing with air", "heat into the wall", "particles"] }))));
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
    const mod = (m) => (st.modules[m] || {}).status, key = `${st.revision}|${mod("cfd")}|${mod("nozzle")}|${mod("solid")}|${mod("liquid")}|${mod("design")}|${mod("aero")}`;
    if (key !== lastKey) {
      lastKey = key;
      const inputsAre = () => JSON.stringify([S.inp, S.page && [S.page.nozzle, S.page.solid, S.page.design, S.page.choices.sources]]), before = inputsAre();
      await load();
      if (inputsAre() !== before || !inputsHost.children.length) renderInputs();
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
    const src = source(), say2 = SOURCE[S.inp.geometry_source];
    if (!src.ready && src.status === "absent") return say2.refuse;
    if (src.status === "failed") return say2.broken;
    if (!src.ready && src.error) return src.error.message;
    if (S.estError && src.status === "solved" && !["NO_NOZZLE", "NO_MOTOR"].includes(S.estError.code)) return S.estError.message;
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
      if (byCard()) return R.start({ solve: source().status !== "solved" ? SOURCE[S.inp.geometry_source].module : null });
      return jobs.start("project.solve", { module: "cfd" }, "/v1/project/solve");
    } };
  } });

  onUnits(() => { if (!S.page) return; units().then(() => renderAll()).catch(() => {}); });
  onPrefs((x, changed) => { if (changed.some((k) => ["theme", "accent", "zoom", "font_size"].includes(k))) { view.redraw(); requestAnimationFrame(drawBarNow); } if (changed.includes("gpu")) flush().then(() => findCard(true)); });
  new ResizeObserver(() => { if (!frame.el.hidden && view.state.mesh) drawBarNow(); }).observe(bar.parentElement);
  const report = (e) => toastError("Flowfield Studio could not update", e);
  let seen = false;
  pg.onState = (st) => { onState(st).catch(report); };
  pg.onVisible = (on) => { R.watch("studio", on); if (!on) return; pg.onState(project.status); if (!seen) { seen = true; units().then(() => { view.redraw(); drawBarNow(); }).catch(() => {}); findCard(); } else { view.redraw(); renderRun(); measure(); } };
  pg.test = { state: S, view, run: R, findCard, reload: () => { lastKey = ""; return onState(project.status); }, showField, makePicture, readPoint, readLine, estimate, cellAt, start };
  return pg;
}
