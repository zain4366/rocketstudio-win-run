// Nozzle page (T9; UI_SPEC 5.6; UX-N1 to N3; NOZ-01 to NOZ-05). The T6 layout.
//   Contour  shared geometry (throat, exit, half angle: one place in the project, the solid motor
//            when there is one), contour type (cone, Rao parabolic bell from Sutton and Biblarz
//            Table 3-4), the wall to scale and its angle (UX-N1), Mach number and pressure along
//            the axis (quasi-1D), Summerfield and Schmucker separation screening at sea level and
//            chosen altitudes (UX-N2), thrust and Isp against altitude
//   3-D      the solved nozzle turned about its axis, with a section cut (T27; UX-N4, NOZ-05; nozzle_3d.js)
//   Export   the DXF entity list with units and point count, DXF and CSV export (UX-N3), STEP and STL of the solid (T27; NOZ-06)
// T27 adds two contours by the method of characteristics (truncated ideal, minimum length) and the liquid engine as the nozzle's owner:
// throat and exit are then the engine's own and are only shown here.
// Every number comes from rocketstudio.nozzle through GET /v1/nozzle/view (the solved module) or
// POST /v1/nozzle/preview (contour only, while editing). The Summerfield screening is the same
// call the solid motor makes (rocketstudio.nozzle.separation), so it agrees with its warning.
import { h, icon } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, shell, renderTopbar, pageWarnings, runPrimary } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { kpi } from "../components/kpi.js";
import { plot } from "../components/plot.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge, warningBadge, verifyBadge } from "../components/badge.js";
import { openCredibility } from "../components/credibility.js";
import { banner, toastError } from "../components/toast.js";
import { dataTable } from "../components/table.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { format, onUnits } from "../format.js";
import { project, pageState, refresh, STATE_TEXT } from "../project.js";
import { prefs } from "../prefs.js";
import { nozzleSvg, entitySvg } from "./drawing.js";
import { nozzleSolid } from "./nozzle_3d.js";
import { facts } from "./liquid_tabs.js";
import { clone, same, figureFrame, titleBlock, sourceRow, notCheckedBadge, seriesInUnit, exportButton, errText } from "./sheet.js";

const TYPES = [["conical", "Cone"], ["bell", "Parabolic bell (Rao)"], ["tic", "Truncated ideal"], ["moc", "Minimum length"]];
const CONTOUR = { conical: "cone", bell: "parabolic bell", tic: "truncated ideal contour", moc: "minimum-length nozzle" };
const ANGLES = [["table", "From the table"], ["entered", "Entered"]];

export function nozzlePage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = { Contour: h("div.sheet", { dataset: { tab: "Contour" } }), "3-D": null, Export: h("div.sheet", { dataset: { tab: "Export" }, hidden: true }) };
  const solid = {};
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack"), onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);
  const S = { defs: null, view: null, inp: null, hasModule: false, tab: "Contour", preview: null, exp: null, plots: [], seq: 0, perf: { preview_ms: [] } };
  Object.assign(solid, nozzleSolid(S, { openContour: () => frame.setTab(0) }));
  sheets["3-D"] = solid.sheet;
  frame.el.querySelector(".sheet-stack").append(...Object.values(sheets));
  S.solid = solid;
  const owner = () => { const s = S.inp && S.inp.engine && S.inp.engine.source; return s === "solid" || s === "liquid" ? s : "standalone"; };

  // ------------------------------------------------------------------ project writes
  let commitSeq = 0;
  async function commit(what) {
    const seq = ++commitSeq;
    try {
      await api.post("/v1/project/inputs", { module: "nozzle", inputs: S.inp });
      if (seq === commitSeq) { S.hasModule = true; await refresh(); setLastAction(what); }
      return true;
    } catch (e) { toastError("Could not change the input", e); return false; }
  }
  async function setGeometry(key, v, label) {
    try {
      await api.post("/v1/nozzle/geometry", { [key]: v });
      await refresh();
      setLastAction(`${label} changed`);
    } catch (e) { toastError("Could not change the nozzle geometry", e); }
  }

  // ------------------------------------------------------------------ input sheet
  function num(label, obj, key, quantity, extra = {}) {
    return numberInput({ label, quantity, value: obj ? obj[key] : null, inline: true, id: extra.id || `in-noz-${key}`, min: extra.min, max: extra.max,
      units: extra.units, sig: extra.sig, linked: extra.linked, optional: !!extra.optional, auto: extra.auto, empty: extra.empty,
      tip: { definition: extra.tip || `Project input nozzle.${extra.path || key}; stored in SI`, source: extra.source || "project file" },
      onCommit: extra.onCommit || (async (v) => { obj[key] = v; await commit(`${label} changed`); preview(); }) });
  }

  function sourceCard() {
    const v = S.view;
    const src = owner();
    const seg = segmented({ label: "Nozzle on", options: [["solid", "The solid motor"], ["liquid", "The liquid engine"], ["standalone", "Its own (entered gas)"]], value: src, small: true,
      onChange: async (x) => {
        const keep = { contour: S.inp.contour, altitudes_m: S.inp.altitudes_m, curve: S.inp.curve };
        if (x === "liquid") { S.defs = await api.get("/v1/nozzle/defaults"); keep.contour = src === "liquid" ? keep.contour : S.defs.with_engine.contour; }     // starts as the engine's own nozzle
        S.inp = { ...clone({ solid: S.defs.with_motor, liquid: S.defs.with_engine, standalone: S.defs.standalone }[x]), ...clone(keep) };
        if (x === "standalone" && v && v.shared_geometry) S.inp.geometry = { ...S.inp.geometry, ...v.shared_geometry };
        renderInputs();
        await commit(x === "standalone" ? "Nozzle on its own" : `Nozzle takes its gas and geometry from the ${x === "solid" ? "solid motor" : "liquid engine"}`);
        preview();
      } });
    const body = [h("div.field", h("span.field-label", "Source"), seg)];
    if (src === "solid" && v && !v.has_motor) body.push(banner("warning", "The project has no solid motor definition. Define one on the Solid Motor page, or use the nozzle on its own."));
    if (src === "solid" && v && v.motor_status && v.motor_status !== "solved") body.push(h("p.small.muted", `The solid motor is ${STATE_TEXT[v.motor_status] || v.motor_status}; solving the nozzle runs it first.`));
    if (src === "liquid" && v && !v.has_engine) body.push(banner("warning", "The project has no liquid engine. Define one on the Liquid Engine page, or use the nozzle on its own."));
    if (src === "liquid" && v && v.has_engine && v.engine_status !== "solved") body.push(h("p.small.muted", `The liquid engine is ${STATE_TEXT[v.engine_status] || v.engine_status}; solving the nozzle runs it first.`));
    return card({ title: "Gas and operating point", id: "card-noz-source", body });
  }

  function geometryCard() {
    const v = S.view || {};
    const own = v.geometry_owner || { module: "solid" };
    if (owner() === "liquid") {                                             // T27: the engine's result, nothing to enter
      const e = own.module === "liquid" ? v.shared_geometry : null;
      return card({ title: "Geometry", id: "card-noz-geometry", subtitle: "the liquid engine's", body: [
        e ? facts([{ id: "throat", title: "Throat diameter", value: e.throat_diameter_m, kind: "length" }, { id: "exit", title: "Exit diameter", value: e.exit_diameter_m, kind: "length" },
          ...(S.inp.contour && S.inp.contour.type === "conical" ? [{ id: "angle", title: "Cone half angle", value: e.half_angle_rad, kind: "angle" }] : [])], "noz-engine-geometry")
          : h("p.small.muted", "Known once the engine is solved."),
        h("p.small.muted", "They follow from the engine's target and area ratio. ", h("a", { href: "#/liquid", id: "noz-open-engine" }, "Change them on the Liquid Engine page"))] });
    }
    const cur = v.shared_geometry || (S.inp.geometry || {});
    const where = own.module === "solid" ? "solid motor inputs" : "nozzle inputs";
    const shared = `Kept once in the project (${where}): the Solid Motor page, this page and the Propellants loss inputs read the same values, and a change on any of them marks the others stale.`;
    const g = (label, key, q, extra) => num(label, cur, key, q, { ...extra, id: `in-noz-${key}`, tip: shared, source: where,
      linked: own.module === "solid" ? "the solid motor (shared input)" : null,
      onCommit: async (x) => { await setGeometry(key, x, label); preview(); } });
    return card({ title: "Geometry", id: "card-noz-geometry", subtitle: own.module === "solid" ? "shared with the solid motor" : "this nozzle",
      body: [g("Throat diameter", "throat_diameter_m", "length", { min: 1e-4, max: 5 }), g("Exit diameter", "exit_diameter_m", "length", { min: 1e-4, max: 10 }),
        g("Cone half angle", "half_angle_rad", "angle", { min: 0.01, max: 0.785 }), h("p.small.muted", shared)] });
  }

  function contourCard() {
    const c = S.inp.contour = S.inp.contour || clone(S.defs.with_motor.contour);
    const byRays = c.type === "tic" || c.type === "moc";                    // T27: method of characteristics
    const type = segmented({ label: "Contour", options: TYPES, value: c.type, small: true, onChange: async (x) => { c.type = x; renderInputs(); await commit(`Contour: ${CONTOUR[x]}`); preview(); } });
    const body = [h("div.field", h("span.field-label", "Type"), type)];
    if (c.type === "bell") {
      const entered = c.theta_n_rad !== null && c.theta_n_rad !== undefined;
      const mode = segmented({ label: "Bell angles", options: ANGLES, value: entered ? "entered" : "table", small: true, onChange: async (x) => {
        const geo = (S.preview && S.preview.geometry) || {};
        if (x === "entered") { c.theta_n_rad = geo.theta_n_rad || 0.5; c.theta_e_rad = geo.theta_e_rad || 0.15; } else { c.theta_n_rad = null; c.theta_e_rad = null; }
        renderInputs();
        await commit(x === "entered" ? "Bell angles entered" : "Bell angles from the table");
        preview();
      } });
      body.push(num("Length, fraction of a 15° cone", c, "bell_fraction", "ratio", { id: "in-noz-bell_fraction", min: 0.5, max: 1.2, path: "contour.bell_fraction",
        tip: "Bell length over the length of a 15 degree cone with the same throat and exit (0.8 = the usual 80 % bell)" }),
      h("div.field", h("span.field-label", "Angles"), mode));
      if (entered) {
        body.push(num("Angle at the inflection", c, "theta_n_rad", "angle", { id: "in-noz-theta_n_rad", min: 0.05, max: 1.04, path: "contour.theta_n_rad" }),
          num("Exit angle", c, "theta_e_rad", "angle", { id: "in-noz-theta_e_rad", min: 0.01, max: 0.78, path: "contour.theta_e_rad" }));
      }
      const t = S.defs.table;
      body.push(h("p.small.muted", `Angles from ${t.source.split(":")[0]}, tabulated for area ratios ${t.area_ratios.join(", ")} and lengths ${t.length_fractions.map((f) => `${Math.round(100 * f)} %`).join(", ")}; outside that range the nearest tabulated angles are used and the result says so.`));
    }
    if (c.type === "tic") {
      const by = c.tic_design_mach ? "mach" : "length";
      const mode = segmented({ label: "Length from", options: [["length", "A length"], ["mach", "The ideal nozzle's Mach"]], value: by, small: true, onChange: async (x) => {
        const geo = (S.preview && S.preview.geometry) || (S.view && S.view.geometry) || {};
        if (x === "mach") { c.tic_fraction = null; c.tic_design_mach = geo.design_mach || 4; } else { c.tic_design_mach = null; c.tic_fraction = null; }
        renderInputs();
        await commit(x === "mach" ? "Truncated ideal contour by its design Mach number" : "Truncated ideal contour by its length");
        preview();
      } });
      body.push(h("div.field", h("span.field-label", "Given by"), mode), by === "mach"
        ? num("Design Mach number", c, "tic_design_mach", "mach", { id: "in-noz-tic_design_mach", min: 1.01, max: 12, path: "contour.tic_design_mach", tip: "Exit Mach number of the ideal nozzle this one is cut from. Greater: shorter and wider at the exit angle" })
        : num("Length, fraction of a 15° cone", c, "tic_fraction", "ratio", { id: "in-noz-tic_fraction", optional: true, auto: 1, min: 0.5, max: 4, path: "contour.tic_fraction", tip: "Length over the length of a 15 degree cone with the same throat and exit; left empty: 1" }));
    }
    if (byRays) body.push(h("p.small.muted", c.type === "tic" ? "An ideal nozzle for a greater Mach number, cut off at this exit: no shock inside, a small loss for the angle left at the exit."
      : "The shortest wall that ends in parallel flow: it turns at a sharp corner in the throat. Longer than a bell; the exact case to compare with."));
    body.push(num("Upstream throat radius / throat radius", c, "upstream_radius_ratio", "ratio", { id: "in-noz-upstream_radius_ratio", min: 0.1, max: 10, path: "contour.upstream_radius_ratio" }),
      c.type === "moc" ? null : num("Downstream throat radius / throat radius", c, "downstream_radius_ratio", "ratio", { id: "in-noz-downstream_radius_ratio", min: 0.05, max: 10, path: "contour.downstream_radius_ratio" }),
      num("Convergent half angle", c, "convergent_half_angle_rad", "angle", { id: "in-noz-convergent_half_angle_rad", min: 0.087, max: 1.39, path: "contour.convergent_half_angle_rad" }),
      num("Points on the wall", c, "points", "ratio", { id: "in-noz-points", units: ["1"], sig: 3, min: 20, max: 4000, path: "contour.points" }));
    return card({ title: "Contour", id: "card-noz-contour", body: body.filter(Boolean), getValues: () => c });
  }

  function gasCard() {
    if (owner() !== "standalone") return null;
    const gas = S.inp.gas = S.inp.gas || clone(S.defs.standalone.gas);
    return card({ title: "Gas", id: "card-noz-gas", body: [
      num("Ratio of specific heats", gas, "gamma", "ratio", { id: "in-noz-gamma", min: 1.02, max: 1.66, path: "gas.gamma" }),
      num("Chamber pressure", gas, "pc_Pa", "pressure", { id: "in-noz-pc_Pa", min: 1e4, max: 1e8, path: "gas.pc_Pa" }),
      num("Characteristic velocity", gas, "cstar_m_s", "speed", { id: "in-noz-cstar_m_s", min: 100, max: 4000, path: "gas.cstar_m_s" }),
      num("Ambient pressure", gas, "ambient_p_Pa", "pressure", { id: "in-noz-ambient_p_Pa", min: 0, max: 2e5, path: "gas.ambient_p_Pa" }),
      h("p.small.muted", "Constant-gamma ideal nozzle. With a motor in the project, use it as the source instead: its result carries the thermo source."),
    ] });
  }

  function altitudeCard() {
    const alts = S.inp.altitudes_m = S.inp.altitudes_m || [1500, 3000, 10000];
    const curve = S.inp.curve = S.inp.curve || clone(S.defs.with_motor.curve);
    const rows = alts.map((a, i) => {
      const f = num(`Altitude ${i + 1}`, alts, i, "altitude", { id: `in-noz-alt-${i}`, min: 0, max: 200000, path: `altitudes_m.${i}` });
      const del = h("button.icon-btn", { type: "button", "aria-label": `Remove altitude ${i + 1}`, onclick: async () => { alts.splice(i, 1); renderInputs(); await commit("Altitude removed"); } }, icon("x"));
      return h("div.alt-row", f, del);
    });
    const add = h("button.btn.small", { type: "button", id: "noz-add-altitude", disabled: alts.length >= 12 ? true : null,
      onclick: async () => { alts.push(alts.length ? alts[alts.length - 1] + 5000 : 1000); renderInputs(); await commit("Altitude added"); } }, icon("plus"), "Add altitude");
    return card({ title: "Screening altitudes", id: "card-noz-altitudes", body: [h("p.small.muted", "Sea level is always screened; add the altitudes the motor will fire at."),
      ...rows, add, num("Curve up to", curve, "max_altitude_m", "altitude", { id: "in-noz-curve-max", min: 1000, max: 200000, path: "curve.max_altitude_m" })] });
  }

  function renderInputs() {
    if (!S.inp || !S.defs) return;
    inputsHost.replaceChildren(...[sourceCard(), geometryCard(), contourCard(), gasCard(), altitudeCard()].filter(Boolean));
  }

  // ------------------------------------------------------------------ live contour preview (no solve)
  let pvSeq = 0;
  async function preview() {
    const seq = ++pvSeq;
    const t0 = performance.now();
    let pv = null;
    const known = (S.view && S.view.shared_geometry) || (S.inp && S.inp.geometry && S.hasModule);               // T27: nothing to draw from yet, so nothing is asked
    if (known) try { pv = await api.post("/v1/nozzle/preview", {}); } catch (e) { pv = { error: (e && e.info) || { message: String(e) } }; }
    if (seq !== pvSeq) return;
    S.preview = pv;
    S.perf.preview_ms.push(performance.now() - t0);
    drawContour();
  }

  // ------------------------------------------------------------------ Contour results sheet
  const bannerHost = h("div.sheet-banner");
  const KPI = [["area_ratio", "Area ratio", "ratio"], ["exit_mach", "Exit Mach number", "mach"], ["length", "Divergent length", "length"],
    ["cf_vac", "Cf vacuum", "ratio"], ["pe", "Exit pressure, burn average", "pressure"], ["isp_vac", "Isp vacuum", "isp"]];
  const kpis = Object.fromEntries(KPI.map(([k, label, kind]) => [k, kpi({ label, value: null, kind, id: `noz-kpi-${k}` })]));
  const srcHost = h("div.source-host");
  const tableHost = h("div.unverified-host", { id: "noz-table-badge" });
  const contourFig = figureFrame("Wall contour to scale", null, "noz-contour-figure");
  const readout = h("div.section-readout", { "aria-live": "polite" }, h("span.muted", "Point at a station for its position and wall angle."));
  const angleFig = figureFrame("Wall angle and flow along the axis", null, "noz-profile-figure");
  const screenFig = figureFrame("Flow separation screening", null, "noz-screening-figure");
  const mocFig = figureFrame("By the method of characteristics", null, "noz-moc-figure");
  mocFig.el.hidden = true;
  const altFig = figureFrame("Thrust and Isp against altitude", null, "noz-altitude-figure");
  const warnFig = figureFrame("Warnings", null, "noz-warnings");
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheets.Contour.append(bannerHost, h("div.kpi-row.sheet-kpis.kpis-3", Object.values(kpis)), srcHost, tableHost, contourFig.el, mocFig.el, angleFig.el, screenFig.el, altFig.el, warnFig.el, title);

  const byRays = (g) => !!g && (g.type === "tic" || g.type === "moc");
  /** T27: what the method of characteristics says about the wall. */
  function drawMoc(g) {
    mocFig.el.hidden = !byRays(g);
    if (!byRays(g)) return;
    const row = (id, title, value, kind, note) => ({ id, title, value, kind, note });
    mocFig.body.replaceChildren(facts([row("design_mach", g.type === "tic" ? "Mach number of the ideal nozzle it is cut from" : "Mach number at the exit", g.design_mach, "mach"),
      ...(g.type === "tic" ? [row("exit_wall_mach", "Mach number at the exit, on the wall", g.exit_wall_mach, "mach"), row("ideal_length", "Length of that ideal nozzle", g.ideal_length_m, "length")] : []),
      row("length", "Length from the throat", g.length_m, "length"), row("fraction", "Length over a 15° cone's", g.length_fraction, "ratio"),
      row("throat_angle", g.type === "moc" ? "Corner in the throat" : "Angle where the throat arc ends", g.theta_n_rad, "angle"), row("steepest", "Steepest wall angle", g.steepest_angle_rad, "angle"),
      row("exit_angle", "Wall angle at the exit", g.theta_e_rad, "angle"), row("factor", "Thrust kept after divergence", g.divergence ? g.divergence.factor : null, "ratio"),
      row("cf_vac", "Vacuum thrust coefficient of this wall", g.cf_vac, "ratio"), row("gamma", "Isentropic exponent used", g.gamma, "ratio")], "noz-moc-facts"),
      h("p.small.muted", "Constant isentropic exponent, no friction, no boundary layer. The curves below stay quasi-1D."));
  }

  function drawContour() {
    const solved = S.view && S.view.contour && S.view.status !== "absent";
    const src = (S.view && S.view.status === "solved") ? S.view : (S.preview && !S.preview.error ? S.preview : (solved ? S.view : null));
    drawMoc(src && src.geometry);
    if (!src) {
      const e = S.preview && S.preview.error;
      contourFig.body.replaceChildren(e ? banner("warning", `${e.message}${e.fix ? `. Fix: ${e.fix}` : ""}`) : emptyState({ iconName: "cone", text: owner() === "liquid" ? "Solve to draw the nozzle of the liquid engine." : "Enter a throat and an exit diameter to draw the contour.", action: owner() === "liquid" ? "Solve" : null, onAction: () => runPrimary() }));
      return;
    }
    const g = src.geometry;
    const show = async (name, s) => {
      const [x, r, a] = await Promise.all([format({ value: s.x_m, kind: "length" }), format({ value: s.r_m, kind: "length" }), format({ value: s.angle_rad, kind: "angle" })]);
      readout.replaceChildren(h("strong", `${name[0].toUpperCase()}${name.slice(1).replace("_", " ")}: `), h("span.mono", `x ${x.text} from the throat · radius ${r.text} · wall angle ${a.text}`));
    };
    const fromPreview = src === S.preview && !(S.view && S.view.status === "solved");
    contourFig.body.replaceChildren(h("div.drawing-frame", nozzleSvg(src.contour, g, { onStation: show })), readout,
      h("p.small.muted", `${byRays(g) ? `${CONTOUR[g.type][0].toUpperCase()}${CONTOUR[g.type].slice(1)}. ` : g.type === "bell" ? `Parabolic bell, ${Math.round(100 * g.length_fraction)} % of a 15° cone; angles ${g.angles_from || "entered"}.` : "Cone with circular throat arcs."} `
        + `Correction factor for divergence ${g.divergence && g.divergence.factor !== null ? g.divergence.factor.toFixed(4) : "not tabulated"} (${g.divergence ? g.divergence.basis : ""}).`
        + (fromPreview ? " Drawn from the inputs as they are now (not solved yet)." : "")),
      ...((src.warnings || []).length && fromPreview ? [banner("warning", src.warnings.join(" "))] : []));
  }

  function destroyPlots() { for (const p of S.plots) { try { p.destroy(); } catch (_) { /* gone */ } } S.plots = []; }

  async function renderPlots(v) {
    const seq = ++S.seq;
    destroyPlots();
    const X = await seriesInUnit([v.profile.x_m, v.altitude.altitude_m], "length");
    const A = await seriesInUnit([v.contour.wall_angle_rad], "angle");
    const H = await seriesInUnit([v.altitude.altitude_m], "altitude");
    const F = await seriesInUnit([v.altitude.thrust_N, v.altitude.thrust_N.map((t, i) => (v.altitude.summerfield[i] ? t : null))], "thrust");
    const I = await seriesInUnit([v.altitude.isp_s], "isp");
    if (seq !== S.seq) return;
    const xs = { label: "Distance from the throat", unit: X.unit, values: X.arrays[0] };
    const pAngle = plot({ title: "Wall angle", id: "noz-plot-angle", x: xs, y: { label: "Wall angle", unit: A.unit }, series: [{ label: "Wall angle", values: A.arrays[0], role: "current" }],
      height: 180, syncKey: "noz-axis", events: [{ x: 0, label: "Throat" }], filename: "nozzle_wall_angle.csv" });
    const pMach = plot({ title: "Mach number (quasi-1D)", id: "noz-plot-mach", x: xs, y: { label: "Mach number", unit: "" }, series: [{ label: "Mach number", values: v.profile.mach, role: "current" }],
      height: 180, syncKey: "noz-axis", events: [{ x: 0, label: "Throat" }], filename: "nozzle_mach.csv" });
    const pP = plot({ title: "Static over chamber pressure", id: "noz-plot-p", x: xs, y: { label: "p / pc", unit: "", log: true }, series: [{ label: "p / pc", values: v.profile.p_over_pc, role: "current" }],
      height: 180, syncKey: "noz-axis", events: [{ x: 0, label: "Throat" }], filename: "nozzle_pressure.csv" });
    const hx = { label: "Altitude", unit: H.unit, values: H.arrays[0] };
    const pF = plot({ title: "Thrust against altitude", id: "noz-plot-thrust", x: hx, y: { label: "Thrust", unit: F.unit },
      series: [{ label: "Thrust (nozzle flowing full)", values: F.arrays[0], role: "current" }, { label: "Where Summerfield screening flags separation", values: F.arrays[1] }],
      height: 200, syncKey: "noz-alt", filename: "nozzle_thrust_altitude.csv" });
    const pI = plot({ title: "Isp against altitude", id: "noz-plot-isp", x: hx, y: { label: "Specific impulse", unit: I.unit },
      series: [{ label: "Isp", values: I.arrays[0], role: "current" }], height: 200, syncKey: "noz-alt", filename: "nozzle_isp_altitude.csv" });
    S.plots = [pAngle, pMach, pP, pF, pI];
    angleFig.body.replaceChildren(pAngle, pMach, pP, h("p.small.muted", `${v.operating.exit_mach_basis}; gamma ${Number(v.operating.gamma).toPrecision(4)}.`));
    altFig.body.replaceChildren(pF, pI, h("p.small.muted", `${v.altitude.note}. ${v.source === "liquid" ? "At the liquid engine's design point." : `Burn averages of the ${v.source === "solid" ? "solid motor" : "entered gas"}.`}`));
  }

  async function renderScreening(v) {
    const sc = v.screening;
    const labelBtn = (crit) => {
      const lab = sc.labels[crit];
      const cred = (v.credibility || []).find((c) => c.method_id === "nozzle.screening") || null;
      return h("span.screen-label", { dataset: { criterion: crit } }, h("strong", crit === "summerfield" ? "Summerfield" : "Schmucker"), " ",
        h("span.badge.neutral.screening-tag", lab.label), " ", verifyBadge(lab.badge, cred ? (a) => openCredibility(a, { ...cred, reference: lab.source }) : null));
    };
    const rows = await Promise.all(sc.rows.map(async (r) => {
      const [alt, pa] = await Promise.all([format({ value: r.altitude_m, kind: "altitude" }), format({ value: r.pa_Pa, kind: "pressure" })]);
      const flag = (c) => (r.criteria[c].separates ? "likely" : "no");
      return { altitude: r.label || alt.text, pa: pa.text, pe_pa: r.pe_over_pa, pe_min: r.pe_min_over_pa, expansion: r.expansion, summerfield: flag("summerfield"),
        schmucker: `${flag("schmucker")} (${Number(r.criteria.schmucker.p_sep_over_pa).toPrecision(3)})` };
    }));
    const m = sc.motor;
    screenFig.body.replaceChildren(h("div.screen-labels", labelBtn("summerfield"), labelBtn("schmucker")),
      dataTable({ id: "noz-screening-table", label: "Separation screening at sea level and the chosen altitudes", height: 60 + 34 * rows.length, filename: "nozzle_screening.csv",
        columns: [{ key: "altitude", label: "Altitude", width: 90 }, { key: "pa", label: "Ambient", width: 104 }, { key: "pe_pa", label: "pe/pa", numeric: true, sig: 3, width: 84 },
          { key: "pe_min", label: "pe/pa low", numeric: true, sig: 3, width: 106 }, { key: "expansion", label: "Expansion", width: 120 },
          { key: "summerfield", label: "Summerfield", width: 120 }, { key: "schmucker", label: "Schmucker", width: 116 }], rows }),                               // fits the smallest window (T27)
      h("p.small.muted", `Separation from the wall by two criteria: Summerfield flags pe < ${sc.ratio} pa; Schmucker flags pe below its p_sep/pa (in brackets). ${sc.motor ? "pe/pa: mean over the burn, and its lowest. " : ""}Exit pressure used: ${sc.exit_pressure_used}. Both are screening criteria for where separation may start, not a separation model.`),
      m ? h("p.small", { id: "noz-motor-agreement" }, h("strong", "Solid motor: "), `${m.flag ? "separation likely" : "not flagged"} at its ambient pressure; ${m.agrees ? "agrees with" : "DIFFERS from"} the motor's own warning. ${m.note}`) : "");
  }

  function renderTitle() {
    const st = project.status;
    const v = S.view;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Nozzle"], ["State", STATE_TEXT[v ? v.status : "absent"] || "not started"],
      ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"], ["Gas", v && v.thermo_source ? v.thermo_source : "—"],
      ["Credibility", v && v.badge ? v.badge : "—"]]).firstChild);
  }

  function renderContourSheet() {
    const v = S.view;
    bannerHost.replaceChildren();
    if (v.stale) bannerHost.append(banner("warning", "Inputs changed since this result was computed (here, on the Solid Motor page or in the shared geometry). It is dimmed until you solve again.",
      { action: "Why?", onAction: () => openDrawer("warnings", warningsPanel({ warnings: (v.why_stale || []).map((w) => ({ severity: "note", what: w, why: "stale graph" })) })) }));
    if (v.error) bannerHost.append(banner("error", `${v.error.message}${v.error.why ? ` (${v.error.why})` : ""}${v.error.fix ? `. Fix: ${v.error.fix}` : ""}`));
    if (v.engine_note) bannerHost.append(h("div", { id: "noz-engine-note" }, banner("info", v.engine_note)));                                     // T27
    kpis.pe.querySelector(".kpi-label").textContent = v.source === "liquid" ? "Exit pressure" : "Exit pressure, burn average";
    const t = v.table;
    const bell = (S.inp && S.inp.contour && S.inp.contour.type === "bell") || (v.geometry && v.geometry.type === "bell");
    tableHost.replaceChildren(t.verified || !bell ? "" : notCheckedBadge({ item: "rao table", title: "Bell angles table not checked at the printed source",
      note: t.note, credibility: { method_id: "nozzle.contour", badge: "ESTIMATE", reference: t.source, error: {}, tolerance: {}, validated_range: {}, out_of_range: [], verification: [], input_sources: {} } }));
    drawContour();
    if (!v.operating) {
      for (const k of Object.values(kpis)) k.update({ value: null, credibility: undefined, stale: false });
      srcHost.replaceChildren();
      destroyPlots();
      const text = v.status === "absent" ? "Solve to get the Mach number along the nozzle, the separation screening and thrust against altitude."
        : "Mach number, screening and altitude curves appear here after you solve.";
      for (const f of [angleFig, screenFig, altFig]) f.body.replaceChildren(emptyState({ iconName: "chart-line", text }));
      warnFig.body.replaceChildren();
      renderTitle();
      return;
    }
    const cred = (v.credibility || []).find((c) => c.method_id === "nozzle.quasi1d") || (v.credibility || [])[0];
    const o = v.operating, g = v.geometry;
    const val = { area_ratio: g.area_ratio, exit_mach: o.exit_mach, length: g.length_m, cf_vac: o.cf_vac, pe: o.pe_Pa, isp_vac: o.isp_vac_s };
    const calcContext = { ...val, throat_diameter_m: g.throat_diameter_m, exit_diameter_m: g.exit_diameter_m, gamma: o.gamma, cstar: o.cstar_m_s };   // T17
    for (const [k] of KPI) kpis[k].update({ value: val[k], credibility: cred || undefined, stale: !!v.stale, calcContext });
    srcHost.replaceChildren(sourceRow("Gas from", v.thermo_source, v.badge, cred));
    renderPlots(v).catch((e) => angleFig.body.replaceChildren(banner("error", errText(e))));
    renderScreening(v).catch((e) => screenFig.body.replaceChildren(banner("error", errText(e))));
    warnFig.body.replaceChildren((v.warnings || []).length ? h("ul.warn-list", v.warnings.map((w) => h("li", icon("triangle-exclamation-point"), w))) : h("p.small.muted", "No warnings."));
    renderTitle();
  }

  // ------------------------------------------------------------------ Export sheet (UX-N3)
  async function renderExport() {
    let ex;
    try { ex = await api.get("/v1/nozzle/export-preview"); } catch (e) { sheets.Export.replaceChildren(banner("error", errText(e))); return; }
    S.exp = ex;
    if (!ex.entities.length) {
      sheets.Export.replaceChildren(emptyState({ iconName: "file", text: "Solve the nozzle to preview the DXF it will write.", action: "Open Contour", onAction: () => frame.setTab(0) }));
      return;
    }
    const why = ex.status === "stale" ? "The result is stale: solve again to export" : ex.can_export ? null : "Solve the nozzle first";
    const fig = figureFrame("DXF preview: the entities the file will hold", h("span.export-row",
      exportButton({ label: "Nozzle contour (DXF)", route: "/v1/nozzle/export", kind: "dxf", id: "noz-export-dxf", why }),
      exportButton({ label: "Contour points (CSV)", route: "/v1/nozzle/export", kind: "csv", id: "noz-export-csv", why })), "noz-export-figure");
    const st = project.status;
    fig.body.append(...[h("div.drawing-frame", entitySvg(ex.entities, ex.bounds_m, "Nozzle DXF preview")),
      h("dl.inspector-dl.fact-list", { id: "noz-export-facts" }, h("dt", "Units in the file"), h("dd", ex.units === "mm" ? "millimetres" : ex.units),
        h("dt", "Points"), h("dd.mono", String(ex.points)), h("dt", "Entities"), h("dd.mono", String(ex.entities.length)),
        h("dt", "Layers"), h("dd", ex.layers.join(", ")), h("dt", "Content hash"), h("dd.mono.small", ex.hash || "—")),
      h("p.small.muted", ex.note || ""), why ? banner("warning", `${why}.`) : null,
      h("table.title-block", { "aria-label": "Title block" }, titleBlock([["Project", (st && st.name) || "Untitled"], ["Drawing", "Nozzle contour"], ["Units", "mm in the file"],
        ["State", STATE_TEXT[ex.status] || ex.status], ["Revision", st ? `r${st.revision}` : "—"], ["Credibility", "ESTIMATE"]]).firstChild)].filter(Boolean));
    sheets.Export.replaceChildren(fig.el);
    solid.show("Export", sheets.Export);
  }

  // ------------------------------------------------------------------ state
  function renderBadges(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    const stale = (st && ((st.modules.nozzle || {}).why || []).map((w) => ({ severity: "note", what: `nozzle: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))) || [];
    const own = ((S.view && S.view.warnings) || []).map((w) => ({ severity: "warning", what: w, why: "reported by the nozzle solver" }));
    stateRow.append(pageWarnings(id, own.length + stale.length, () => openDrawer("warnings", warningsPanel({ warnings: [...own, ...stale],
      methods: ["Cone, or parabolic bell from Sutton and Biblarz Table 3-4 angles", "Truncated ideal and minimum-length walls by the method of characteristics", "Quasi-1D isentropic flow at constant gamma", "Summerfield and Schmucker separation screening"],
      leftOut: ["boundary layer", "shock position after separation", "2-D flow (Flowfield Studio works it out)"] }))));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale");
  }

  let lastKey = "", lastStart = "";
  async function onState(st) {
    if (!S.defs || !st) return;
    const key = `${st.revision}|${(st.modules.nozzle || {}).status}|${(st.modules.solid || {}).status}|${(st.modules.liquid || {}).status}`;
    if (key !== lastKey) {
      lastKey = key;
      try { S.view = await api.get("/v1/nozzle/view"); } catch (e) { S.view = null; }
      if (!S.view) return;
      let next = S.view.inputs && clone(S.view.inputs);
      if (!next) {                                                            // no nozzle in the project yet: start from what it has, again when that changes (T27)
        if (!S.view.has_motor && S.view.has_engine) S.defs = await api.get("/v1/nozzle/defaults");
        const start = S.view.has_motor ? S.defs.with_motor : S.view.has_engine ? S.defs.with_engine : S.defs.standalone, k = JSON.stringify(start);
        next = S.inp && !S.hasModule && k === lastStart ? S.inp : clone(start);
        lastStart = k;
      }
      S.hasModule = !!S.view.inputs;
      const changed = !same(next, S.inp);
      if (changed) S.inp = next;            // keep the object the cards write into unless the project changed
      if (changed || !inputsHost.children.length) renderInputs();
      else if (!inputsHost.contains(document.activeElement)) renderInputs();   // shared geometry may have changed
      if (S.view.status !== "solved") await preview();
      renderContourSheet();
      if (S.tab === "Export") await renderExport(); else if (S.tab === "3-D") solid.update();
    }
    renderBadges(st);
    renderTopbar();
  }

  function showTab(t) {
    S.tab = t;
    pg.tab = t;
    for (const [n, el] of Object.entries(sheets)) el.hidden = n !== t;
    if (t === "Export") { solid.show(t); renderExport(); } else solid.show(t);
    renderBadges(project.status);
  }

  Object.defineProperty(pg, "primary", { get() {
    if (!S.defs || !S.inp) return { text: "Solve", disabled: true, reason: "The page is loading" };
    const st = pageState(p.modules);
    const text = st === "stale" ? "Solve again" : "Solve";
    if (S.inp.engine && S.inp.engine.source === "solid" && S.view && !S.view.has_motor) return { text, disabled: true, reason: "No solid motor in the project: define one or use the nozzle on its own" };
    if (owner() === "liquid" && S.view && !S.view.has_engine) return { text, disabled: true, reason: "No liquid engine in the project: define one or use the nozzle on its own" };
    const eng = shell.engines.thermo;
    if (eng && eng.state === "starting" && owner() !== "standalone") return { text: "starting…", disabled: true, reason: "Thermochemistry is starting" };
    return { text, run: async () => {
      if (!S.hasModule && !(await commit("Nozzle added to the project"))) throw new Error("the nozzle inputs were not accepted");
      return jobs.start("project.solve", { module: "nozzle" }, "/v1/project/solve");
    } };
  } });

  onUnits(() => { if (S.view && S.view.operating) renderContourSheet(); });
  pg.onState = (st) => { onState(st).catch((e) => toastError("The Nozzle page could not update", e)); };
  pg.onVisible = (on) => { if (on) pg.onState(project.status); };
  pg.ready = api.get("/v1/nozzle/defaults").then((d) => { S.defs = d; pg.onState(project.status); renderTopbar(); })
    .catch((e) => inputsHost.replaceChildren(banner("error", `The nozzle data could not be read: ${errText(e)}`)));
  pg.test = { state: S, reload: () => { lastKey = ""; return onState(project.status); }, preview, renderExport };
  return pg;
}
