// The flow inside a solid motor's port on the Solid Motor page (T29; UX-SM5, SOL-09, CFD-03; ADR-032 decision 17): the viewer of Flowfield Studio with the instant's dropdown and a run button. It is the
// same case, the same run and the same result as there, so the two never disagree; everything else (mesh, points, lines, files) is one click away in the Studio.
import { h, icon, digits } from "../dom.js";
import { api } from "../api.js";
import { banner, toastError } from "../components/toast.js";
import { emptyState } from "../components/feedback.js";
import { num } from "../format.js";
import { refresh } from "../project.js";
import { setLastAction } from "../shell.js";
import { openPage } from "../search.js";
import { createViewer, themeInk } from "./viewer.js";
import { drawBar } from "./picture.js";
import * as R from "./run.js";
import { KIND, MAPS, between, caseName, labelBadge, n0, percent, say, span, unitsOf, verdictBadge } from "./quantities.js";
import { caseChange, instantPicker, ownTime } from "../pages/flowfield_cases.js";
import { errText, figureFrame } from "../pages/sheet.js";

const SHOWN = ["mach", "pressure_Pa", "temperature_K", "speed_m_s", "density_kg_m3"];
const HINT = "Point at the flow for its value.";

/** visible(): whether the tab is on the screen. Returns {el, load, show, test}. */
export function createPortView({ visible }) {
  const frame = figureFrame("Flow inside the port", [labelBadge("port-label")], "solid-port-field");
  const S = { page: null, instant: null, t: null, name: "mach", est: null, estError: null, card: undefined, fields: new Map(), stamp: null, units: null, live: false, failed: null, streams: false };
  const top = h("div.port-controls", { id: "port-controls" }), state = h("div", { id: "port-state" }), runHost = h("div", { id: "port-run-state" });
  const view = createViewer({ id: "port-view", on: { hover } }), bar = h("canvas.ff-bar", { id: "port-bar", role: "img", "aria-label": "Colour bar" }), barLabel = h("div.ff-bar-label"), readout = h("div.section-readout.ff-readout", { id: "port-readout" }, h("span.muted", HINT));
  const picker = h("select.text-field", { id: "port-field" });
  picker.addEventListener("change", () => { S.name = picker.value; draw().catch(report); });
  const lines = h("input", { type: "checkbox", id: "port-streamlines" });
  lines.addEventListener("change", () => { S.streams = lines.checked; streams().catch(report); });
  const zoom = (name, text, f) => h("button.icon-btn", { type: "button", "aria-label": text, title: text, onclick: () => view.zoom(f) }, icon(name));
  const tools = h("div.ff-tools", { role: "toolbar", "aria-label": "Picture" }, h("div.field.ff-pick", h("label.field-label", { for: "port-field" }, "Show"), picker), h("label.check", lines, "Streamlines"),
    h("span.ff-zoom", zoom("zoom-in", "Zoom in", 1.4), zoom("zoom-out", "Zoom out", 1 / 1.4), h("button.btn.small", { type: "button", id: "port-fit", onclick: () => view.fit() }, "Everything"), h("button.btn.small", { type: "button", id: "port-fit-nozzle", onclick: () => view.fit("nozzle") }, "Nozzle")));
  const picture = h("div", { id: "port-picture", hidden: true }, tools, view.el, h("div.ff-barrow", barLabel, bar), readout), facts = h("div", { id: "port-facts" }), empty = h("div");
  frame.body.append(top, runHost, state, empty, picture, facts);
  const report = (e) => toastError("The port flow could not be shown", e);

  const result = () => (S.page && S.page.results && S.page.results.case.source === "solid" ? S.page.results : null);
  /** The inputs a run from here would have. */
  const inputs = () => { const i = S.page.inputs || S.page.defaults; return { ...i, ...caseChange(i, "solid"), instant: S.instant, ...(S.instant === "custom" ? { t_burn_s: S.t } : {}) }; };

  // ------------------------------------------------------------------ what is asked for
  function controls() {
    const p = S.page, ready = !!p.solid.instants, going = R.running(), i = p.inputs || p.defaults;
    if (S.instant === null) { S.instant = i.instant || "peak"; S.t = i.t_burn_s ?? null; }
    const choose = (v) => { S.instant = v; if (v === "custom" && S.t === null) S.t = p.solid.instants ? +p.solid.instants.peak.toPrecision(4) : 1; controls(); estimate(); };
    const e = S.est, t = e && e.time, why = going ? "A flow field is being worked out" : S.card === null ? "No graphics card for flow fields: Flowfield Studio can use the processor" : S.estError && ready && p.solid.status === "solved" ? S.estError.message : null;
    const run = h("button.btn.primary", { type: "button", id: "port-run", disabled: why ? true : null, title: why, onclick: start }, icon("play"), "Work out the flow");
    const had = document.activeElement && top.contains(document.activeElement) ? document.activeElement.id : null;
    top.replaceChildren(h("div.ff-place", instantPicker({ page: p, value: S.instant, id: "port-instant", onChange: choose }), S.instant === "custom" ? ownTime({ page: p, value: S.t, id: "port-time", onCommit: (v) => { S.t = v; estimate(); } }) : null),
      h("div.btn-row", run, h("button.btn", { type: "button", id: "port-studio", onclick: () => openPage("flowfield", "Field") }, icon("waves-horizontal"), "Open Flowfield Studio"),
        h("span.small.muted", { id: "port-estimate" }, why && !going ? why : e ? `${n0(e.cells)} cells${t.seconds !== null ? `, ${between(t.low_s, t.high_s)}` : ""}. The mesh is chosen in Flowfield Studio.` : ready ? "Counting the cells" : "The motor is simulated first.")),
      ...(e && e.port && e.port.estimate ? [h("p.small", "This port is not round. It is replaced by a round one of the same area: the mean flow along the port holds, the flow in slots and corners is not shown.")] : []));
    if (had) { const el = document.getElementById(had); if (el) el.focus({ preventScroll: true }); }
  }
  let asked = 0;
  async function estimate() {
    const n = ++asked;
    if (!S.page.solid.instants) { S.est = null; return; }
    if (S.card === undefined) { try { S.card = await R.adapterInfo(); } catch (_) { S.card = null; } }
    try { const e = await api.post("/v1/cfd/estimate", { inputs: inputs(), adapter: S.card || {} }); if (n !== asked) return; S.est = e; S.estError = null; } catch (e) { if (n !== asked) return; S.est = null; S.estError = (e && e.info) || { message: String(e) }; }
    controls();
  }
  async function start() {
    try {
      S.failed = null;
      if (!S.page.inputs) await api.post("/v1/cfd/create", {});
      const i = inputs();
      await api.post("/v1/project/inputs", { module: "cfd", set: { ...caseChange(i, "solid"), instant: S.instant, ...(S.instant === "custom" ? { t_burn_s: S.t } : {}) } });
      await refresh();
      R.start({ solve: S.page.solid.status === "solved" ? null : "solid" });
      setLastAction("Port flow started");
    } catch (e) { report(e); }
  }

  // ------------------------------------------------------------------ what there is
  function hover(cell, x, r) {
    if (cell < 0 || !view.state.values || !S.units) { readout.replaceChildren(h("span.muted", S.live ? "Mach number of the run as it goes on" : HINT)); return; }
    const L = view.state.length, name = S.live ? "mach" : S.name;
    readout.replaceChildren(h("strong", `${label(name)}: `), h("span.mono", { id: "port-hover", dataset: { value: String(view.state.values[cell]) } }, say(S.units[name], view.state.values[cell])), h("span.muted.mono", `  x ${digits(x * L.per_m, 4)} ${L.unit}, r ${digits(Math.abs(r) * L.per_m, 4)} ${L.unit}`));
  }
  const label = (name) => (S.page.choices.fields.find((f) => f.id === name) || {}).label || name;
  function drawBarNow() {
    const r = window.devicePixelRatio || 1, W = Math.round(bar.clientWidth * r), H = Math.round(bar.clientHeight * r), name = S.live ? "mach" : S.name, u = S.units && S.units[name];
    if (!W || !H || !u) return;
    bar.width = W; bar.height = H;
    const [lo, hi] = view.state.range, k = view.state.ratio, L = view.state.box[0], b = { map: MAPS[name], reverse: false, lo: u.a * lo + u.b, hi: u.a * hi + u.b, log: false, label: label(name), unit: u.unit };
    drawBar(bar.getContext("2d"), b, [L, 2 * k, Math.max(50, W - L - Math.round(10 * k))], themeInk(), k);
    barLabel.textContent = `${b.label}${b.unit ? ` (${b.unit})` : ""}${S.live ? ", as the run goes on" : ""}`;
    bar.setAttribute("aria-label", `Colour bar: ${barLabel.textContent} from ${digits(b.lo, 4)} to ${digits(b.hi, 4)}`);
  }
  async function units() { const u = await unitsOf(); S.units = u.fields; view.set({ length: u.length }); }

  let latest = 0;
  async function draw() {
    const v = result(), n = ++latest, name = S.name;
    if (!v || S.live || !visible()) return;
    if (S.stamp !== S.page.solved_utc) {
      const { head, arrays } = await R.getBlock("/v1/cfd/mesh");
      if (n !== latest) return;
      S.stamp = S.page.solved_utc; S.fields.clear();
      view.setMesh({ ...head, nodes: arrays.nodes, there: arrays.there });
      view.set({ streams: null });
    }
    if (!S.fields.has(name)) { const f = await R.getBlock(`/v1/cfd/field?name=${name}`); if (n !== latest) return; S.fields.set(name, f.arrays.q); }
    if (!S.units) await units();
    if (n !== latest || S.live) return;
    const r = v.ranges[name];
    view.setColours(MAPS[name], false);
    view.setValues(S.fields.get(name), false);
    view.set({ range: [r.low, r.high] });
    drawBarNow();
    await streams();
  }
  async function streams() {
    if (!S.streams || S.live || !result()) { view.set({ streams: null }); return; }
    if (!view.state.streams) view.set({ streams: (await api.post("/v1/cfd/streamlines", { count: 10 })).lines });
  }

  function renderFacts() {
    const v = S.live ? null : result();
    if (!v) { facts.replaceChildren(); return; }
    const p = v.port, row = (k, ...x) => [h("dt", k), h("dd.mono", ...x)], cell = (x) => h("td.right.mono", x === null ? "—" : num(x, "mach"));
    facts.replaceChildren(h("div.lq-cap", h("strong", { id: "port-case" }, caseName(v)), verdictBadge(v.convergence, "port-verdict")),
      h("dl.inspector-dl.fact-list", ...row("Pressure at the head end", num(p.head_pressure_Pa, "pressure")), ...row("Total pressure ahead of the nozzle", num(p.nozzle_total_pressure_Pa, "pressure")), ...row("Chamber pressure of the motor", num(p.motor_pressure_Pa, "pressure")),
        ...row("Mass flow", num(p.mdot_kg_s, "mass_flow")), ...row("Flow out less flow in", percent(v.balance.mass))),
      p.core.length ? h("div.ff-scroll", h("table.lq-table", { id: "port-core", "aria-label": "Mach number at the aft end of each segment" }, h("thead", h("tr", ["Aft end of", "Mach number, this flow", "Mach number, one-dimensional", "Core Mach number of the curves"].map((t, k) => h(k ? "th.right" : "th", { scope: "col" }, t)))),
        h("tbody", p.core.map((q) => h("tr", { dataset: { segment: String(q.segment) } }, h("th", { scope: "row" }, `Segment ${q.segment}`), cell(q.mach), cell(q.mach_1d), cell(q.mach_sol15)))))) : null,
      h("p.small.muted", "One-dimensional: the same gas through the same area. The core Mach number of the curves below also counts the gas that the segment's own aft face makes, so the two differ a little. The flow is without friction and does not change the burn rate."),
      ...p.notes.map((t) => h("p.small.muted", t)));
  }

  function renderRun() {
    const r = R.run, j = r.job;
    if (!R.running() || (r.head && r.head.watch !== "port")) { runHost.replaceChildren(...(S.failed ? [banner("error", `${S.failed.message}${S.failed.fix ? `. ${S.failed.fix}` : ""}`)] : R.running() ? [h("p.small.muted", "A flow field is being worked out in Flowfield Studio.")] : [])); return; }
    if (!runHost.querySelector(".ff-run")) runHost.replaceChildren(h("div.sweep-progress.ff-run", h("div.ff-run-row", h("strong", "Working out the flow"), h("span.mono", { id: "port-run-text", "aria-live": "off" }), h("button.btn.small", { type: "button", id: "port-stop", onclick: () => j.stop() }, icon("square"), "Stop and keep")),
      h("div.ff-run-bar", { role: "progressbar", "aria-label": "Port flow", "aria-valuemin": "0", "aria-valuemax": "100", id: "port-run-bar" }, h("span"))));
    const last = r.history[r.history.length - 1], t = R.left(), pct = Math.round(100 * j.fraction), b = runHost.querySelector("#port-run-bar");
    runHost.querySelector("#port-run-text").textContent = last ? `iteration ${n0(last[0])}, residual down ${Math.max(0, r.monitor.fallen).toFixed(1)} powers of ten${t !== null ? `, about ${span(t)} left` : ""}` : j.message;
    runHost.querySelector("#port-stop").disabled = !last;
    b.setAttribute("aria-valuenow", String(pct)); b.firstChild.style.width = `${pct}%`;
  }

  function render() {
    const p = S.page, v = result(), show = !!v || S.live;
    picker.replaceChildren(...SHOWN.map((k) => h("option", { value: k, selected: k === (S.live ? "mach" : S.name) || null }, label(k))));
    picker.disabled = lines.disabled = S.live;
    picture.hidden = !show;
    controls();
    renderRun();
    const other = p.results && !v ? p.results : null;
    state.replaceChildren(...[v && p.status === "stale" && !S.live ? banner("warning", "Inputs or the motor changed since this flow was worked out. The picture shows the old one until you start again.") : null,
      other && !S.live ? h("p.small.muted", { id: "port-replaces" }, `The project keeps one flow field, now of another case (${caseName(other)}). A port flow takes its place.`) : null].filter(Boolean));
    empty.replaceChildren(...(show ? [] : [emptyState({ iconName: "wind", text: p.solid.status === "absent" ? "The flow inside the port needs a motor." : "See how the gas flows from the burning grain through the port to the nozzle at an instant of the burn." })]));
    renderFacts();
  }

  R.onRun((what, r) => {
    if (!S.page) return;
    if (what === "live" && r.head.watch === "port" && visible()) {
      if (!S.live) { S.live = true; view.set({ streams: null }); render(); }
      if (view.state.mesh !== r.geometry) { view.setMesh(r.geometry); view.setColours(MAPS.mach, false); S.stamp = null; }
      const q = R.machOf(r.live, r.head.gamma, r.geometry.there);
      let hi = 0;
      for (let k = 0; k < q.length; k++) if (q[k] > hi) hi = q[k];
      view.setValues(q, false);
      view.set({ range: [0, hi || 1] });
      if (S.units) drawBarNow(); else units().then(drawBarNow).catch(() => {});
    }
    if (what === "end") { S.live = false; S.failed = r.job.state === "failed" ? r.job.error : null; S.dirty = true; if (visible()) load().catch(report); return; }
    if (visible() && (what === "start" || what === "live")) { renderRun(); if (what === "start") controls(); }
  });

  /** Reads the state again and draws it; the picture follows by itself. */
  async function load() {
    S.page = await api.get("/v1/cfd/page");
    S.dirty = false;
    render();
    estimate().catch(() => {});
    draw().catch(report);
  }
  return { el: frame.el, load, view, state: S, redraw: () => { S.units = null; if (S.page) { renderFacts(); draw().catch(report); } },
    /** The tab comes into sight or leaves it: a live picture is read back from the card only while it is seen. */
    show(on) { R.watch("port", on); if (!on) return; if (S.dirty) { load().catch(report); return; } if (S.page) { renderRun(); view.redraw(); draw().catch(report); } } };
}
