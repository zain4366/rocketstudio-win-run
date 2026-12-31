// Flight page (T15; UI_SPEC 5.12 UX-F1, F2, F3, F4, F8; 5.22 UX-MP1; FLT-01..04, 06, 09, 10, 11, 15, 17, 18; SET-04). The T6 layout:
// input cards on the left (UX-F1): Motor · Launch site (with the small ground view, UX-MP1) · Rail · Atmosphere · Wind layers ·
// Recovery events · Advanced; result sheets on the right:
//   Summary      UX-F2 summary cards coloured by the safety checks (FLT-09; T16 UX-C19: "± 1σ" and a hover histogram from a
//                fresh Monte Carlo result, hidden when it is stale), the ceiling check (FLT-18, with the Monte Carlo 3σ apogee), events, failure modes
//                (FLT-17) and the warnings and basis panel (UX-F8, FLT-15)
//   Trajectory   UX-F3 altitude against range to scale with the events, and the ground track on the offline grid with range
//                rings, compass and scale bar (UX-MP1, A20: no map tiles), failure-mode impact points
//   Plots        UX-F4 plot builder: X and up to 4 Y from a searchable, categorised list, presets, expressions with a live syntax
//                and unit check; events and warnings marked on the plots (FLT-15)
//   Replay       UX-F5: the launch replay with its player, cameras and video (T31: flight_replay.js)
//   Simulations  UX-F6 (T23, flight_sims.js): a row per motor, wind and site combination
//   Compare      UX-F7 (T23, flight_compare.js): flights and real logs over each other, their difference, the log wizard
// T23 adds the event bar and the stages to Summary, the 3-D view, KML and sensor files to Trajectory (flight_3d.js) and the cards of
// flight_extras.js on the left: stored launch sites, declination, downloads, Earth rotation, air brakes.
// Every number comes from the sidecar (GET /v1/flight/state, POST /v1/flight/series and /expression): the flight module's
// solved result, its warnings and verdicts evaluated against the project's limits. The page computes nothing; the drawings
// only place the sidecar's numbers.
import { digits, h, icon, debounce, cssVar } from "../dom.js";
import { pageFrame, setLastAction, renderTopbar, shell, pageWarnings } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { verifyBadge, warningBadge, stateBadge } from "../components/badge.js";
import { kpi } from "../components/kpi.js";
import { plot } from "../components/plot.js";
import { dataTable, editableTable } from "../components/table.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { refresh, onProject } from "../project.js";
import { verdictBadge } from "./structures.js";
import { groundView, profileView, trajectoryView, windRose, xyPlot } from "./flight_draw.js";
import { timelineBar, track3dView } from "./flight_3d.js";
import { flightExtras, stagingTable } from "./flight_extras.js";
import { simulationsTab } from "./flight_sims.js";
import { compareTab } from "./flight_compare.js";
import { replayTab } from "./flight_replay.js";
import { pluginChooser, pluginResults } from "./flight_plugins.js";
import { delayCard } from "./flight_delay.js";
import { prefs } from "../prefs.js";

const sig = (v, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : digits(v, n));
const withU = (v, u, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : `${sig(v, n)} ${u}`);
const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };
const EVENT_LABEL = { apogee: "Apogee", altitude: "Altitude during descent", launch: "Timer after lift-off", accelerometer: "Accelerometer",
  ejection: "Motor ejection charge", never: "Never", lowerstageseparation: "Stage separation" };

function figure(caption, tools = null) {
  const body = h("div.figure-fill");
  return { el: h("figure.sheet-figure.sheet-figure-auto", h("figcaption.figure-cap", h("span", caption), tools ? h("span.figure-tools", tools) : null), body), body };
}

// Dynamic pressure reads in kPa in SI (the pressure quantity's SI default is MPa, chosen for chamber pressures); Imperial keeps
// psi and a Custom system keeps the user's own pressure unit (ADR-015).
function qUnit() {
  return prefs.unit_system === "SI" ? { overrides: { pressure: "kPa" } } : {};
}

function degField(label, value, idd, lo, hi, onCommit, help) {
  const i = h("input.num-field", { id: idd, type: "text", inputmode: "decimal", autocomplete: "off", value: value === null || value === undefined ? "" : String(value),
    "aria-label": label, placeholder: help || "" });
  i.addEventListener("change", () => {
    const t = i.value.trim();
    if (t === "") { onCommit(null); return; }
    const v = parseFloat(t);
    if (!Number.isFinite(v) || v < lo || v > hi) { toast("error", `${label}: enter ${lo} to ${hi}`); return; }
    onCommit(v);
  });
  return h("div.field", h("label.field-label", { for: idd }, label), h("div.num-input", i), h("div.field-msg.muted", `${lo} to ${hi}`));
}

export function flightPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badgeHost = h("div.state-badges");
  frame.badgeRow.prepend(badgeHost);
  const S = { st: null, x: null, view3d: "side", orbit: null, tab: "Summary", job: null, ms: null, plotSel: { x: "t", y: ["altitude", "vz"], exprs: [] }, plotData: null, bench: null };


  // ------------------------------------------------------------------ left column (UX-F1)
  const H = { motor: h("div", { id: "fl-motor" }), site: h("div", { id: "fl-site" }), rail: h("div", { id: "fl-rail" }), atm: h("div", { id: "fl-atm" }),
    wind: h("div", { id: "fl-wind" }), rec: h("div", { id: "fl-rec" }), adv: h("div", { id: "fl-adv" }), plug: h("div", { id: "fl-plug" }) };
  inputsHost.append(
    card({ title: "Motor (FLT-04)", id: "fl-motor-card", collapsible: false, body: [H.motor] }),
    card({ title: "Launch site (FLT-03, UX-MP1)", id: "fl-site-card", collapsible: false, body: [H.site] }),
    card({ title: "Rail", id: "fl-rail-card", collapsible: false, body: [H.rail] }),
    card({ title: "Atmosphere (FLT-02)", id: "fl-atm-card", collapsible: true, body: [H.atm] }),
    card({ title: "Wind layers", id: "fl-wind-card", collapsible: true, body: [H.wind] }),
    card({ title: "Recovery events (FLT-06)", id: "fl-rec-card", collapsible: true, body: [H.rec] }),
    card({ title: "Advanced", id: "fl-adv-card", collapsible: true, collapsed: true, body: [H.adv] }),
    card({ title: "Python plugins (FLT-16)", id: "fl-plug-card", collapsible: true, collapsed: true, body: [H.plug] }));   // T25
  const plugins = pluginChooser(H.plug);

  async function post(path, body, what) {
    try {
      S.st = await api.post(path, body);
      await loadExtras();
      await refresh();
      setLastAction(what);
      render();
      return true;
    } catch (e) { toastError(`${what}: not changed`, e.info || { message: e.message }); return false; }
  }
  const envRaw = () => (S.st && S.st.environment_inputs) || {};
  const putEnv = (fn, what) => { const raw = envRaw(); return post("/v1/flight/environment", { inputs: { ...raw, ...fn(raw) } }, what); };
  const putInputs = (patch, what) => post("/v1/flight/inputs", { inputs: { ...(S.st.inputs || {}), ...patch } }, what);
  const X = flightExtras({ st: () => S.st, x: () => S.x, reload: () => load(), putEnv, putInputs });
  const goTab = (t) => frame.setTab(p.tabs.indexOf(t));
  const shared = { st: () => S.st, x: () => S.x, reload: () => load(), visible: () => S.tab === "Compare" && !frame.el.hidden, open: goTab, compare: (items) => { goTab("Compare"); return cmp.show(items); } };
  const sims = simulationsTab(sheets.Simulations, shared);
  const cmp = compareTab(sheets.Compare, shared);
  const replay = replayTab({ sheet: sheets.Replay, go: goTab, run: () => solve() });       // T31

  function renderMotor() {
    const st = S.st, r = st.result;
    const sel = h("select.text-field", { id: "fl-config", "aria-label": "Motor configuration" },
      (st.configurations.length ? st.configurations : [{ id: "", name: "No motor configuration" }]).map((c) => h("option", { value: c.id || "" }, c.name)));
    sel.value = st.configuration || "";
    sel.addEventListener("change", () => putInputs({ configuration: sel.value || null }, "Configuration changed"));
    const cfg = r && r.configuration;
    H.motor.replaceChildren(...[h("div.field", h("label.field-label", { for: "fl-config" }, "Motor configuration"), sel),
      cfg ? h("p.mono.small", { id: "fl-motor-name" }, `${(cfg.designations || []).join(" + ") || "—"}${cfg.class ? ` · class ${cfg.class}` : ""}`) : null,
      h("p.muted.small", "From the project's solid motor, the motor library or a motor file: the motor configurations decide."),
      h("div.btn-row", h("button.btn", { type: "button", id: "fl-choose-motor", onclick: () => { location.hash = "#/designer"; } }, icon("rocket"), "Choose motor"),
        h("button.btn", { type: "button", onclick: () => { location.hash = "#/motor-library"; } }, icon("library"), "Motor Library"))].filter(Boolean));
  }

  function renderSite() {
    const env = S.st.environment, site = env.site;
    const put = (k) => (v) => putEnv((raw) => ({ site: { ...(raw.site || {}), [k]: v } }), "Launch site changed");
    const elev = numberInput({ label: "Elevation", quantity: "altitude", value: site.elevation_m, id: "fl-elev", min: -500, max: 9000, onCommit: put("elevation_m") });
    const date = h("input.text-field", { id: "fl-date", type: "datetime-local", value: site.date_utc || "", "aria-label": "Launch date and time (UTC)" });
    date.addEventListener("change", () => put("date_utc")(date.value ? date.value.slice(0, 16) : null));
    const r = S.st.result;
    const gv = groundView({ id: "fl-site-ground", small: true, result: r, theme: cssVar, trackers: trackers() });
    H.site.replaceChildren(X.host.sites, degField("Latitude (deg)", site.latitude_deg, "fl-lat", -90, 90, put("latitude_deg"), "not set"),
      degField("Longitude (deg)", site.longitude_deg, "fl-lon", -180, 180, put("longitude_deg"), "not set"), elev,
      h("div.field", h("label.field-label", { for: "fl-date" }, "Date and time (UTC)"), date),
      degField("Altitude ceiling AGL (m)", site.ceiling_agl_m, "fl-ceil-in", 1, 200000, put("ceiling_agl_m"), "site waiver (optional)"),
      h("div.field-label", "Ground view (offline grid)"), gv,
      h("p.muted.small", "No map tiles are downloaded. A background map from your own MBTiles or GeoTIFF file arrives with the map import."));
  }

  function renderRail() {
    const rail = S.st.environment.rail;
    const put = (k) => (v) => (v === null ? null : putEnv((raw) => ({ rail: { ...(raw.rail || {}), [k]: v } }), "Rail changed"));
    H.rail.replaceChildren(numberInput({ label: "Rail length", quantity: "length", value: rail.length_m, id: "fl-rail-len", min: 0, max: 30, onCommit: put("length_m") }),
      degField("Inclination (deg, 90 = vertical)", rail.inclination_deg, "fl-incl", 30, 90, put("inclination_deg")),
      degField("Heading (deg from North)", rail.heading_deg, "fl-head", 0, 360, put("heading_deg")),
      h("p.muted.small", "Shared with Structures & Recovery: one site, rail and wind for every module."));
  }

  function renderAtm() {
    const a = S.st.environment.atmosphere;
    const file = h("input", { type: "file", accept: ".csv,.txt", id: "fl-atm-file", hidden: true });
    const status = h("div", { id: "fl-atm-status" });
    file.addEventListener("change", async () => {
      const f = file.files && file.files[0];
      if (!f) return;
      const text = await f.text();
      try {
        const r = await api.post("/v1/flight/atmosphere", { text, name: f.name, apply: true });
        await load();
        await refresh();
        setLastAction(`Custom atmosphere ${f.name}: ${r.rows} rows${r.wind_levels ? `, ${r.wind_levels} wind levels` : ""}`);
      } catch (e) { status.replaceChildren(banner("error", errText(e))); }
    });
    const model = segmented({ label: "Atmosphere model", value: a.model, options: [["isa", "ISA 1976"], ["custom", "Custom CSV"]],
      onChange: (v) => {
        if (v === "isa") putEnv(() => ({ atmosphere: { model: "isa" } }), "Atmosphere: ISA");
        else file.click();
      } });
    model.id = "fl-atm-model";
    H.atm.replaceChildren(h("div.field-label", "Model"), model, file, a.model === "custom"
      ? h("p.mono.small", { id: "fl-atm-src" }, `${(a.rows || []).length} rows from ${a.source || "a CSV"}: ${sig(a.rows[0].altitude_asl_m, 4)} to ${sig(a.rows[a.rows.length - 1].altitude_asl_m, 4)} m above sea level`)
      : h("p.muted.small", "US Standard Atmosphere 1976 (PLAN 8.1)."),
    h("div.btn-row", h("button.btn.small", { type: "button", id: "fl-atm-import", onclick: () => file.click() }, icon("file"), "Import CSV")),
    h("p.muted.small", "CSV columns (units in the header): altitude_asl_m or height_agl_m, pressure_Pa or pressure_hPa, temperature_K or temperature_C; optional wind_speed_m_s, wind_from_deg (they fill the wind table)."),
    status, X.host.online);
  }

  function renderWind() {
    const env = S.st.environment;
    const rows = env.wind.levels.map((x) => ({ height_agl_m: x.height_agl_m, speed_m_s: x.speed_m_s, from_deg: x.from_deg }));
    const commit = debounce((rs) => putEnv(() => ({ wind: { levels: rs.map((r) => ({ height_agl_m: +r.height_agl_m, speed_m_s: +r.speed_m_s, from_deg: +r.from_deg })) } }), "Wind changed"), 400);
    const wt = editableTable({ id: "fl-wind-table", label: "Wind layers above ground", rows,
      columns: [{ key: "height_agl_m", label: "Height AGL", unit: "m", numeric: true, validate: (v) => (v < 0 ? "0 or more" : "") },
        { key: "speed_m_s", label: "Speed", unit: "m/s", numeric: true, validate: (v) => (v < 0 || v > 100 ? "0 to 100" : "") },
        { key: "from_deg", label: "From", unit: "deg", numeric: true, validate: (v) => (v < 0 || v > 360 ? "0 to 360" : "") }],
      onChange: (rs) => commit(rs) });
    H.wind.replaceChildren(wt, h("div.fl-wind-previews", windRose({ id: "fl-wind-rose", levels: env.wind.levels }), profileView({ id: "fl-wind-profile", profile: env.profile })),
      h("p.muted.small", "Direction it blows from, clockwise from North; linear in east and north between levels, held outside."));
  }

  function renderRec() {
    const devs = S.st.devices || [];
    H.rec.replaceChildren(devs.length ? dataTable({ id: "fl-devices", label: "Recovery devices", height: 220, filename: "devices.csv", fit: true,
      columns: [{ key: "name", label: "Device", width: 124 }, { key: "event_label", label: "Deploys at", width: 108 }, { key: "altitude_m", label: "Altitude", unit: "m", numeric: true, sig: 3, width: 100 },
        { key: "delay_s", label: "Delay", unit: "s", numeric: true, sig: 3, width: 76 }, { key: "cda_m2", label: "Cd S", unit: "m²", numeric: true, sig: 3, width: 85 }],
      rows: devs.map((d) => ({ ...d, event_label: EVENT_LABEL[d.event] || d.event })) }) : h("p.muted", "No parachute or streamer: the flight is ballistic. Add one in the Rocket Designer."),
    h("div.btn-row", h("button.btn.small", { type: "button", id: "fl-edit-events", onclick: () => { location.hash = "#/structures"; } }, icon("umbrella"), "Edit deployments")),
    h("p.muted.small", "Triggers flown as functions: apogee, altitude (barometric, with the sensor noise set in Advanced), timer, motor ejection, accelerometer."));
  }

  function renderAdv() {
    const st = S.st, ri = st.inputs_resolved || {};
    const I = st.inputs || {};
    const sub = (k, patch, what) => putInputs({ [k]: { ...(I[k] || {}), ...patch } }, what);
    const engine = segmented({ label: "Flight engine", value: ri.engine || "6dof", options: [["6dof", "6-DOF"], ["3dof", "3-DOF (fast estimate)"]],
      onChange: (v) => putInputs({ engine: v }, `Engine: ${v}`) });
    engine.id = "fl-engine";
    const num = (label, idd, val, lo, hi, on) => degField(label, val, idd, lo, hi, on);
    const drag = h("select.text-field", { id: "fl-drag-src", "aria-label": "Drag" }, h("option", { value: "aero" }, "From Aerodynamics (power off and on)"),
      h("option", { value: "constant" }, "Constant Cd"));
    drag.value = (ri.drag || {}).source === "table" ? "aero" : (ri.drag || {}).source || "aero";
    drag.addEventListener("change", () => {
      if (drag.value === "aero") putInputs({ drag: {} }, "Drag from Aerodynamics");
      else putInputs({ drag: { source: "constant", cd: (ri.drag || {}).cd || 0.5 } }, "Constant Cd");
    });
    const modes = ["no_parachute", "drogue_only", "main_at_apogee", "motor_failure", "early_deployment"];
    const on = new Set((ri.failure || {}).modes || modes);
    const boxes = modes.map((m) => {
      const c = h("input", { type: "checkbox", id: `fl-fm-${m}`, checked: on.has(m) });
      c.addEventListener("change", () => { const s = new Set(on); if (c.checked) s.add(m); else s.delete(m); sub("failure", { modes: modes.filter((x) => s.has(x)) }, "Failure modes changed"); });
      return h("label.check", c, (st.failure_titles || {})[m] || m);
    });
    H.adv.replaceChildren(...[h("div.field-label", "Flight engine"), engine, X.host.earth, X.host.brakes,
      num("Relative tolerance", "fl-rtol", (ri.integrator || {}).rtol, 1e-10, 1e-3, (v) => sub("integrator", { rtol: v }, "Tolerance changed")),
      num("Maximum time (s)", "fl-tmax", (ri.integrator || {}).max_time_s, 1, 7200, (v) => sub("integrator", { max_time_s: v }, "Maximum time changed")),
      num("Maximum time step (s)", "fl-dtmax", (ri.integrator || {}).max_step_s, 0.0001, 10, (v) => sub("integrator", { max_step_s: v }, "Time step changed")),
      h("div.field", h("label.field-label", { for: "fl-drag-src" }, "Drag"), drag),
      (ri.drag || {}).source === "constant" ? num("Cd", "fl-cd", ri.drag.cd, 0.01, 5, (v) => putInputs({ drag: { source: "constant", cd: v } }, "Cd changed")) : null,
      h("div.field-label", "Sensors (deployment electronics)"),
      num("Sampling rate (Hz)", "fl-rate", (ri.sensors || {}).sampling_rate_hz, 1, 2000, (v) => sub("sensors", { sampling_rate_hz: v }, "Sampling rate changed")),
      num("Pressure noise, standard deviation (Pa)", "fl-noise", (ri.sensors || {}).noise_sd_Pa, 0, 5000, (v) => sub("sensors", { noise_sd_Pa: v }, "Sensor noise changed")),
      num("Noise seed", "fl-seed", (ri.sensors || {}).seed, 0, 2147483647, (v) => sub("sensors", { seed: Math.round(v) }, "Seed changed")),
      degField("Gravity (m/s², blank = latitude model)", st.environment.site.gravity_m_s2, "fl-grav", 9.7, 9.9,
        (v) => putEnv((raw) => ({ site: { ...(raw.site || {}), gravity_m_s2: v } }), "Earth model changed")),
      h("div.field-label", "Failure modes (FLT-17)"), h("div.fl-checks", boxes),
      num("Motor failure at (s; blank = half the burn)", "fl-tfail", (ri.failure || {}).motor_fail_t_s, 0.001, 600, (v) => sub("failure", { motor_fail_t_s: v }, "Motor-failure time changed")),
      num("Early deployment at (s; blank = burnout)", "fl-tearly", (ri.failure || {}).early_deploy_t_s, 0, 600, (v) => sub("failure", { early_deploy_t_s: v }, "Early-deployment time changed")),
      h("p.muted.small", "The sensors above trigger the parachutes. The sensors of the exported data file are set under Trajectory, Sensor data.")].filter(Boolean));
  }

  // ------------------------------------------------------------------ Summary sheet (UX-F2, F8; FLT-09, 15, 17, 18)
  const sum = { kpis: h("div.kpi-row.fl-kpis", { id: "fl-kpis" }), ceiling: figure("Altitude ceiling (FLT-18)"), timeline: figure("Sequence of events (FLT-19)"), delay: delayCard(), events: figure("Events"),
    failure: figure("Failure modes: impact points (FLT-17)"), plug: figure("Python plugins in this flight (FLT-16)"), warn: figure("Warnings and basis (UX-F8)") };

  function verdictOf(cid) {
    const c = (S.st.cards || []).find((x) => x.id === cid);
    return c ? c.verdict : null;
  }

  function card9(label, value, kind, id, cid, extra, numOpts) {
    // UX-C19: the Monte Carlo's sigma and runs of this card's quantity, only while that result is fresh (hidden, not dimmed, otherwise)
    const m = S.st.mc && S.st.mc.fresh ? (S.st.mc.cards || {})[id.replace("fl-kpi-", "")] : null;
    const mc = m ? { fresh: true, sigma: m.sigma, samples: m.samples } : null;
    const el = kpi({ label, value, kind, id, numOpts, mc, stale: S.st.status === "stale", credibility: S.st.credibility || { badge: S.st.result.badge } });
    if (m) el.dataset.sigma = String(m.sigma);
    const v = cid ? verdictOf(cid) : null;
    if (v) { el.classList.add(`verdict-${v}`); el.dataset.verdict = v; el.append(h("div.kpi-verdict", verdictBadge(v))); }
    if (extra) el.append(h("div.kpi-extra.mono.small", extra));
    return el;
  }

  function dragNote(r) {                                                             // T23a (FLT-23): the prediction carries a correction the user applied
    const c = r.flown_inputs && r.flown_inputs.drag_calibration;
    return c ? h("div", { id: "fl-drag-note" }, banner("info", `Flown with the drag correction × ${c.factor.toFixed(3)}${c.date ? ` from the flight of ${c.date}` : ""}.`, { action: "Open the logbook", onAction: () => { location.hash = "#/logbook"; } })) : null;
  }

  function renderSummary() {
    const st = S.st, r = st.result, sm = r.summary;
    sum.kpis.replaceChildren(
      card9("Apogee (AGL)", sm.apogee_agl_m, "apogee", "fl-kpi-apogee", "altitude_ceiling", `at ${sig(sm.apogee_t_s)} s`),
      card9("Max speed", sm.max_speed_m_s, "speed", "fl-kpi-vmax", "max_mach", `Mach ${sig(sm.max_mach)}`),
      card9("Max acceleration", sm.max_acceleration_m_s2, "acceleration", "fl-kpi-accel", null, "during the ascent"),
      card9("Rail-exit speed", sm.rail_exit_speed_m_s, "speed", "fl-kpi-rail", "rail_exit"),
      card9("Min stability margin", sm.min_stability_margin_cal, "stability", "fl-kpi-margin", "stability", "rail exit to apogee"),
      card9("Max-Q", sm.max_q_Pa, "pressure", "fl-kpi-maxq", "max_q", `at ${sig(sm.max_q_t_s)} s`, qUnit()),
      card9("Landing distance", sm.landing_distance_m, "altitude", "fl-kpi-landing", null, `bearing ${sig(sm.landing_bearing_deg)} deg`),
      card9("Descent rate (main)", sm.main_descent_m_s, "speed", "fl-kpi-descent", "main_descent", sm.drogue_descent_m_s ? `drogue ${sig(sm.drogue_descent_m_s)} m/s` : null),
      card9("Flight time", sm.flight_time_s, "time", "fl-kpi-time", null, `lift-off ${sig(sm.liftoff_mass_kg, 4)} kg`));
    const c = st.ceiling;
    sum.ceiling.body.replaceChildren(h("dl.inspector-dl", { id: "fl-ceiling" }, h("dt", "Ceiling"), h("dd.mono", c.ceiling_m === null || c.ceiling_m === undefined ? "not set" : `${sig(c.ceiling_m, 4)} m AGL (${c.source === "site" ? "site" : "Safety checks limit"})`),
      h("dt", "Nominal apogee"), h("dd.mono", withU(c.apogee_m, "m", 4)), h("dt", "Verdict"), h("dd", verdictBadge(c.verdict), h("span.muted", ` ${c.why}`)),
      h("dt", "Monte Carlo 3σ"), h("dd", { id: "fl-ceiling-mc" }, c.mc_verdict ? verdictBadge(c.mc_verdict) : null, h("span.muted", ` ${c.mc_3sigma}`))),
    h("p.muted.small", c.guidance));
    sum.events.body.replaceChildren(dataTable({ id: "fl-events", label: "Flight events", height: 220, filename: "flight_events.csv",
      columns: [{ key: "label", label: "Event", width: 190 }, { key: "t_s", label: "Time", unit: "s", numeric: true, sig: 4 }, { key: "altitude_agl_m", label: "Altitude AGL", unit: "m", numeric: true, sig: 4 }],
      rows: r.events }));
    const stages = S.x && S.x.staging;
    if (stages) sum.events.body.append(h("div.field-label", "Stages"), stagingTable(stages), h("p.muted.small", "Dropped stages are followed to the ground as separate falling bodies: an estimate."));
    sum.plug.el.hidden = !(r.plugins || []).length;                                   // T25
    sum.plug.body.replaceChildren(...pluginResults(r.plugins));
    sum.timeline.el.hidden = !(S.x && S.x.timeline);
    if (S.x && S.x.timeline) sum.timeline.body.replaceChildren(timelineBar({ id: "fl-timeline", timeline: S.x.timeline }));
    const fm = (r.failure && r.failure.modes) || [];
    const rows = fm.map((m) => ({ title: m.title, what: m.applies === false ? m.why : m.what,
      d6: m["6dof"] && m["6dof"].distance_m, b6: m["6dof"] && m["6dof"].bearing_deg, v6: m["6dof"] && m["6dof"].impact_speed_m_s,
      d3: m["3dof"] && m["3dof"].distance_m, v3: m["3dof"] && m["3dof"].impact_speed_m_s }));
    sum.failure.body.replaceChildren(...[fm.length ? dataTable({ id: "fl-failure", label: "Failure modes", height: 210, filename: "failure_modes.csv",
      columns: [{ key: "title", label: "Mode", width: 150 }, { key: "d6", label: "Impact distance", unit: "m", numeric: true, sig: 4 }, { key: "b6", label: "Bearing", unit: "deg", numeric: true, sig: 3 },
        { key: "v6", label: "Impact speed", unit: "m/s", numeric: true, sig: 3 }, { key: "d3", label: "3-DOF distance", unit: "m", numeric: true, sig: 4 },
        { key: "v3", label: "3-DOF speed", unit: "m/s", numeric: true, sig: 3 }, { key: "what", label: "What fails", width: 260 }], rows })
      : h("p.muted", r.failure ? r.failure.note : "Failure modes are switched off (Advanced)."),
    fm.length ? h("p.muted.small", `${r.failure.note}. Impact points are drawn on the ground track (Trajectory).`) : null].filter(Boolean));
    const warns = (st.warnings || []).map((w) => ({ severity: "warning", what: `t = ${sig(w.t_s)} s: ${w.message}` }));
    sum.warn.body.replaceChildren(warningsPanel({ warnings: warns.concat((r.warnings || []).map((w) => ({ severity: "info", what: w }))),
      methods: [r.method.name, r.method.integrator, ...(r.method.inputs || [])], leftOut: r.method.effects_left_out }),
    h("p.muted.small", `${st.guidance}. Engine ${r.engine === "6dof" ? `6-DOF${r.rocketpy_version ? ` (${r.rocketpy_version})` : ""}` : "3-DOF (estimate)"}; ${sig(r.run_s, 2)} s.`));
  }

  // ------------------------------------------------------------------ Trajectory sheet (UX-F3, UX-MP1)
  const traj = { side: figure("Altitude against range, to scale (UX-F3)"), ground: figure("Ground track: offline grid with range rings (UX-MP1)") };
  sheets.Trajectory.append(traj.side.el, traj.ground.el);

  traj.host = h("div", { id: "fl-traj-host" });
  traj.job = h("div", { id: "fl-traj-job", "aria-live": "polite" });
  const env0 = () => S.st.environment.site;
  const trackers = () => ((S.x && S.x.logs) || []).filter((l) => l.kind === "track" && l.landing_m).map((l) => ({ name: l.name, landing_m: l.landing_m }));

  async function draw3d() {
    const r = S.st && S.st.result;
    if (!r) return;
    if (S.view3d === "side") { traj.host.replaceChildren(trajectoryView({ id: "fl-traj-side", result: r })); return; }
    try {
      const d = await api.post("/v1/flight/track3d", {});
      if (S.view3d !== "3d") return;
      const v = track3dView({ id: "fl-traj-3d", data: d, view: S.orbit });
      S.orbit = v.view;                                    // the angles stay when the flight is run again
      traj.host.replaceChildren(v, h("p.muted.small", "Drag to turn, wheel to zoom; arrow keys, + and −, Home. The dotted line is the track on the ground."));
    } catch (e) { traj.host.replaceChildren(banner("error", errText(e))); }
  }

  async function saveKml() {
    try {
      const k = await api.post("/v1/flight/kml", {});
      const s = await api.post("/v1/export/save", k);
      traj.job.replaceChildren(h("p.small.ok-text", { id: "fl-kml-saved", dataset: { path: s.path } }, `Saved ${s.path}. Map programs that read KML files open it.`));
      setLastAction(`Map file saved: ${s.path}`);
    } catch (e) { toastError("The map file was not saved", e); }
  }

  function renderTrajectory() {
    const r = S.st.result;
    const sw = segmented({ label: "Trajectory view", small: true, value: S.view3d, options: [["side", "Side view"], ["3d", "3-D view"]], onChange: (v) => { S.view3d = v; draw3d(); } });
    sw.id = "fl-traj-view";
    const fresh = S.st.status === "solved", siteSet = env0().latitude_deg !== null && env0().latitude_deg !== undefined && env0().longitude_deg !== null && env0().longitude_deg !== undefined;
    const kmlWhy = !fresh ? "Run the flight again first" : siteSet ? null : "Enter the site's latitude and longitude first";
    const avWhy = !fresh ? "Run the flight again first" : r.engine === "6dof" ? null : "Sensor data needs a 6-DOF flight";
    traj.side.body.replaceChildren(...[sw, traj.host, h("div.btn-row", h("button.btn.small", { type: "button", id: "fl-kml", disabled: !!kmlWhy, title: kmlWhy, onclick: saveKml }, icon("download"), "Save map file (KML)"),
      h("button.btn.small", { type: "button", id: "fl-avionics-open", disabled: !!avWhy, title: avWhy, onclick: () => X.openSensors(traj.job) }, icon("activity"), "Sensor data")), kmlWhy || avWhy ? h("p.muted.small", [kmlWhy ? `Map file: ${kmlWhy.toLowerCase()}. ` : "", avWhy ? `Sensor data: ${avWhy.toLowerCase()}.` : ""]) : null, traj.job].filter(Boolean));
    draw3d();
    traj.ground.body.replaceChildren(groundView({ id: "fl-traj-ground", result: r, trackers: trackers() }), h("p.muted.small", r.ground.background_note));
  }

  // ------------------------------------------------------------------ Plots sheet (UX-F4, FLT-10, FLT-15)
  const pl = { controls: h("div.fl-plot-controls", { id: "fl-plot-controls" }), host: h("div", { id: "fl-plot-host" }), expr: h("div", { id: "fl-expr" }) };
  sheets.Plots.append(pl.controls, pl.expr, pl.host);

  function varSelect(idd, value, label, allowNone) {
    const r = S.st.result;
    const q = h("input.text-field.fl-var-search", { type: "search", placeholder: "Search variables", "aria-label": `${label}: search`, id: `${idd}-q` });
    const sel = h("select.text-field", { id: idd, "aria-label": label });
    const fill = () => {
      const t = q.value.trim().toLowerCase();
      const cats = r.categories || [];
      const opts = [allowNone ? h("option", { value: "" }, "—") : null];
      for (const cName of cats) {
        const vs = r.catalogue.filter((c) => c.category === cName && c.available && (!t || c.label.toLowerCase().includes(t) || c.id.includes(t)));
        if (vs.length) opts.push(h("optgroup", { label: cName }, vs.map((c) => h("option", { value: c.id }, `${c.label} (${c.unit})`))));
      }
      for (const e of S.plotSel.exprs) opts.push(h("option", { value: `expr:${e}` }, `ƒ ${e}`));
      sel.replaceChildren(...opts.filter(Boolean));
      sel.value = value || "";
    };
    q.addEventListener("input", fill);
    fill();
    return { el: h("div.fl-var", h("label.field-label", { for: idd }, label), q, sel), sel };
  }

  function renderPlotControls() {
    const r = S.st.result;
    const presets = Object.entries(r.presets).map(([k, p_]) => h("button.btn.small", { type: "button", dataset: { preset: k },
      onclick: () => { S.plotSel = { ...S.plotSel, x: p_.x, y: [...p_.y] }; renderPlotControls(); drawPlot(); } }, p_.label));
    const xs = varSelect("fl-x", S.plotSel.x, "X", false);
    xs.sel.addEventListener("change", () => { S.plotSel.x = xs.sel.value; drawPlot(); });
    const ys = [0, 1, 2, 3].map((i) => {
      const s = varSelect(`fl-y${i}`, S.plotSel.y[i] || "", `Y${i + 1}`, i > 0);
      s.sel.addEventListener("change", () => { const y = [...S.plotSel.y]; y[i] = s.sel.value; S.plotSel.y = y.filter(Boolean); drawPlot(); });
      return s.el;
    });
    pl.controls.replaceChildren(h("div.btn-row.fl-presets", { role: "group", "aria-label": "Plot presets" }, presets), h("div.fl-var-row", xs.el, ...ys));
    renderExpr();
  }

  function renderExpr() {
    const inp = h("input.text-field.mono", { id: "fl-expr-input", type: "text", placeholder: "e.g. 0.5 * density * airspeed**2", "aria-label": "Expression" });
    const msg = h("div.field-msg", { id: "fl-expr-msg", "aria-live": "polite" });
    const check = debounce(async () => {
      const t = inp.value.trim();
      if (!t) { msg.replaceChildren(); return; }
      try {
        const r = await api.post("/v1/flight/expression", { expr: t });
        msg.className = `field-msg ${r.ok ? "ok-text" : "warn-text"}`;
        msg.textContent = r.ok ? `Unit: ${r.unit}` : `${r.error}${Number.isInteger(r.position) ? ` (at character ${r.position + 1})` : ""}`;
        msg.dataset.ok = r.ok ? "1" : "0";
      } catch (e) { msg.textContent = errText(e); }
    }, 150);
    inp.addEventListener("input", check);
    const add = h("button.btn.small", { type: "button", id: "fl-expr-add", onclick: () => {
      const t = inp.value.trim();
      if (!t || msg.dataset.ok !== "1") { toast("error", "Fix the expression first"); return; }
      if (!S.plotSel.exprs.includes(t)) S.plotSel.exprs.push(t);
      S.plotSel.y = [...S.plotSel.y.slice(0, 3), `expr:${t}`];
      renderPlotControls();
      drawPlot();
    } }, icon("plus"), "Plot it");
    pl.expr.replaceChildren(h("div.field.fl-expr-field", h("label.field-label", { for: "fl-expr-input" }, "Custom variable (expression)"), h("div.fl-expr-line", inp, add), msg,
      h("div.muted.small", "Variables by id, numbers, + − * / **, sqrt, abs, exp, log, sin, cos, tan, asin, acos, atan, atan2, hypot, min, max, deg, ddt, integral; constants pi, e, g0.")));
  }

  async function drawPlot() {
    const r = S.st.result;
    const sel = S.plotSel;
    const vars = [sel.x, ...sel.y].filter((v) => v && !v.startsWith("expr:") && v !== "t");
    const exprs = sel.y.filter((v) => v && v.startsWith("expr:")).map((v) => v.slice(5));
    let d;
    try { d = await api.post("/v1/flight/series", { vars: [...new Set(vars)], expressions: exprs }); } catch (e) { pl.host.replaceChildren(banner("error", errText(e))); return; }
    S.plotData = d;
    const lab = (v) => { if (v === "t") return ["Time", "s"]; const c = r.catalogue.find((x) => x.id === v); return c ? [c.label, c.unit] : [v, ""]; };
    const valuesOf = (v) => {
      if (v === "t") return d.t;
      if (v.startsWith("expr:")) { const e = d.expressions.find((x) => x.expr === v.slice(5)); return e && e.ok ? e.values : null; }
      return d.vars[v];
    };
    const unitOf = (v) => { if (v.startsWith("expr:")) { const e = d.expressions.find((x) => x.expr === v.slice(5)); return e ? e.unit : ""; } return lab(v)[1]; };
    const ys = sel.y.filter(Boolean).map((v) => ({ v, label: v.startsWith("expr:") ? v.slice(5) : lab(v)[0], unit: unitOf(v), values: (valuesOf(v) || []).map((x) => (x === null ? NaN : x)) }));
    const bad = d.expressions.filter((e) => !e.ok);
    const units = [...new Set(ys.map((y) => y.unit))];
    const yLab = ys.length === 1 ? ys[0].label : (units.length === 1 ? ys.map((y) => y.label).join(", ") : "Value (units in the legend)");
    // the events worth a line on a plot (lift-off, rail exit, max-Q and the trigger instants crowd the first seconds) and every warning
    const markers = (S.st.markers || []).filter((m) => m.type === "warning" || ["burnout", "apogee", "drogue", "main", "intermediate", "landing"].includes(m.kind));
    // the plot lays the labels out itself (components/plot.js: no overlaps, flipped at the right edge)
    const events = markers.map((m) => ({ x: m.t_s, label: m.type === "warning" ? `⚠ ${m.kind.replace(/_/g, " ")}` : m.label,
      tone: m.type === "warning" ? "warning" : "event" }));
    const notes = [bad.length ? banner("error", bad.map((e) => `${e.expr}: ${e.error}`).join("; ")) : null,
      units.length > 1 ? h("p.muted.small", `Units differ (${units.join(", ")}): the axis is shared; read each series in its own unit.`) : null].filter(Boolean);
    let fig;
    if (sel.x === "t") {
      fig = plot({ id: "fl-plot", title: `${yLab} against time`, x: { label: "Time", unit: "s", values: d.t }, y: { label: yLab, unit: units.length === 1 ? units[0] : "" },
        series: ys.map((y, k) => ({ label: `${y.label} (${y.unit})`, values: y.values, role: k === 0 ? "current" : undefined })), height: 360, filename: "flight_plot.csv", events, syncKey: "flight" });
    } else {
      const xv = (valuesOf(sel.x) || []).map((x) => (x === null ? NaN : x));
      const [xl, xu] = lab(sel.x);
      fig = xyPlot({ id: "fl-plot", title: `${yLab} against ${xl}`, x: { label: xl, unit: xu, values: xv }, series: ys, height: 360,
        marks: markers.map((m) => ({ t: m.t_s, label: m.type === "warning" ? `⚠ ${m.kind.replace(/_/g, " ")}` : m.label, warning: m.type === "warning" })), t: d.t });
    }
    pl.host.replaceChildren(...notes, fig.el && !(fig instanceof Element) ? fig.el : fig, h("p.muted.small", "Events and warnings are marked with their times (warnings dashed, in the warning colour)."));
  }

  /** e2e (verify_T15 G1): redraw a plot of n points through the page's plot component and measure frames per second. */
  async function benchPlot(n = 10000, frames = 90) {
    const x = Array.from({ length: n }, (_, i) => i / 100);
    const y = x.map((v) => Math.sin(v) * 100 + v);
    const p_ = plot({ id: "fl-bench", title: "Benchmark (10,000 points)", x: { label: "Time", unit: "s", values: x }, y: { label: "y", unit: "m" },
      series: [{ label: "y", values: y, role: "current" }], height: 300 });
    pl.host.append(p_);
    try { await p_.ready; } catch (_) { /* measured as 0 fps below */ }
    for (let k = 0; k < 40 && !p_.handle.state.u; k++) await new Promise((r) => setTimeout(r, 50));
    const u = p_.handle.state.u;
    if (!u) return { fps: 0, points: n };
    const span = x[n - 1];
    const t0 = performance.now();
    for (let k = 0; k < frames; k++) {
      await new Promise((r) => requestAnimationFrame(r));
      const a = (k % 30) / 60 * span;
      u.setScale("x", { min: a, max: a + span / 2 });
    }
    const dt = (performance.now() - t0) / 1000;
    if (p_.destroy) p_.destroy();
    p_.remove();
    return { fps: frames / dt, points: n, frames };
  }

  // ------------------------------------------------------------------ frame
  function renderResults() {
    const st = S.st, r = st.result;
    if (!st.has_design || st.has_motor === false) {
      const e = emptyState({ iconName: "rocket", text: `${st.why}. ${st.fix || ""}`, action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } });
      for (const t of ["Summary", "Trajectory", "Plots"]) sheets[t].replaceChildren(t === "Summary" ? e : emptyState({ iconName: "rocket", text: st.why }));
      return;
    }
    if (!r) {
      const err = st.error;
      sheets.Summary.replaceChildren(...[err ? banner("error", `The flight failed: ${err.message}${err.fix ? `. ${err.fix.charAt(0).toUpperCase()}${err.fix.slice(1).replace(/\.$/, "")}.` : ""}`) : null,
        emptyState({ iconName: "trending-up", text: "Run the flight: the six-degree-of-freedom flight from the rail to landing, the failure modes, and the checks.",
          action: "Run flight", onAction: () => solve() })].filter(Boolean));
      sheets.Trajectory.replaceChildren(traj.side.el, traj.ground.el);
      traj.side.body.replaceChildren(h("p.muted", "Run the flight to draw the trajectory."));
      traj.ground.body.replaceChildren(groundView({ id: "fl-traj-ground", result: null }));
      pl.controls.replaceChildren();
      pl.expr.replaceChildren();
      pl.host.replaceChildren(h("p.muted", "Run the flight to plot its variables."));
      sheets.Plots.replaceChildren(pl.controls, pl.expr, pl.host);
      return;
    }
    sheets.Trajectory.replaceChildren(traj.side.el, traj.ground.el);
    sheets.Plots.replaceChildren(pl.controls, pl.expr, pl.host);
    sheets.Summary.replaceChildren(...[st.status === "stale" ? banner("warning", `Stale: ${(st.why_stale || []).join(", ")}. Run the flight again for current numbers.`, { action: "Run again", onAction: () => solve() }) : null,
      dragNote(r), h("p.muted.small", { id: "fl-guidance" }, `Card colours: ${st.guidance}.`), sum.kpis, sum.timeline.el, sum.delay.el, sum.ceiling.el, sum.events.el, sum.failure.el, sum.plug.el, sum.warn.el].filter(Boolean));
    renderSummary();
    sum.delay.load();
    renderTrajectory();
    renderPlotControls();
    if (S.tab === "Plots") drawPlot();
  }

  function renderBadges() {
    const st = S.st;
    const r = st && st.result;
    badgeHost.replaceChildren(stateBadge(st ? (st.status === "absent" ? "unsolved" : st.status) : "unsolved"),
      ...(r ? [verifyBadge(r.badge), pageWarnings(id, (st.warnings || []).length + (r.warnings || []).length, () => frame.setTab(0))] : (pageWarnings(id, 0), [])));
  }

  function render() {
    if (!S.st) return;
    if (shell.page === "flight") renderTopbar();
    renderBadges();
    if (S.st.has_design) plugins.load();
    if (S.st.has_design) { renderMotor(); renderSite(); renderRail(); renderAtm(); renderWind(); renderRec(); renderAdv(); }
    else for (const k of Object.keys(H)) H[k].replaceChildren(k === "motor" ? h("p.muted", "No rocket yet.") : h("span"));
    if (S.st.has_design && S.x) X.render();
    renderResults();
    if (S.x) { sims.render(); cmp.render(); }
    if (S.tab === "Replay") replay.load();
  }

  async function loadExtras() {
    try { S.x = await api.get("/v1/flight/extras"); } catch (e) { S.x = null; toastError("Part of this page could not be loaded", e); }
  }

  async function load() {
    const t0 = performance.now();
    try { [S.st] = await Promise.all([api.get("/v1/flight/state"), loadExtras()]); } catch (e) { sheets.Summary.replaceChildren(banner("error", errText(e))); return; }
    S.ms = performance.now() - t0;
    render();
  }

  async function solve() {
    if (S.job && !S.job.finished) return S.job;
    try {
      const j = await jobs.start("project.solve", {}, "/v1/flight/solve");
      S.job = j;
      await j.done;
      await refresh();
      await load();
      setLastAction(j.state !== "done" ? `Flight ${j.state}` : S.st && S.st.result ? "Flight flown" : "The flight failed");   // the job can end well with a flight that did not
      if (j.state === "failed") toast("error", "The flight failed", j.error || {});
      return j;
    } catch (e) { toastError("The flight did not start", e.info || { message: e.message }); return null; }
  }

  function show(t) {
    S.tab = t;
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    if (t === "Plots" && S.st && S.st.result) drawPlot();
    if (t === "Compare" && S.x) cmp.draw();
    if (t === "Replay") replay.load();
  }

  load();
  const reloadSoon = debounce(() => { if (!frame.el.hidden) load(); }, 200);
  onProject(() => reloadSoon());
  const pg = { el: frame.el, frame, tab: "Summary", state: S, reload: load, solve, benchPlot, drawPlot, extras: X, sims, compare: cmp, replay, plugins, goTab, onVisible: (on) => { if (on) load(); },
    // the top bar's primary action: run the flight (creates the missing inputs the first time; the site from SET-04)
    get primary() {
      const st = S.st;
      if (!st || !st.has_design) return { text: "Run flight", disabled: true, reason: "The project has no rocket yet: build or import one first" };
      if (st.has_motor === false) return { text: "Run flight", disabled: true, reason: "The rocket has no motor: choose one in the Rocket Designer" };
      return { text: st.status === "stale" ? "Run again" : "Run flight",
        run: () => jobs.start("project.solve", {}, "/v1/flight/solve").then((j) => { S.job = j; j.done.then(() => refresh().then(load)); return j; }) };
    } };
  window.__flight = pg;                     // e2e hook (tools/t15/e2e_T15.cjs); same origin only
  return pg;
}
