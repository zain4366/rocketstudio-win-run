// Structures & Recovery page (T14; UI_SPEC 5.11; UX-SR3, UX-SR4; STR-04, 05, 06, 08, 09, 11, 12, 13; SET-09). The T6 layout:
// launch site, wind table, deployment events and bays on the left; six result sheets on the right:
//   Loads, Fin flutter, Heating   UX-SR1, SR2 (T22: STR-01, STR-02, STR-10, AER-12): structures_loads.js, the structures module
//   Recovery            UX-SR3: event timeline bar (lift-off, burnout, apogee, drogue, main, landing), descent-rate readouts,
//                       parachute sizing calculator card, ejection-charge estimate cards with the ground-test note, opening
//                       shock, drift layer by layer, landing energy per part, warnings and basis
//   Safety checks       UX-SR4: a card per guideline with value, limit, pass/warn and a link to edit the limit in Settings
//   Charge & vents      UX-SR5 (T24a: STR-14): charges.js, the ejection-charge, shear-pin and vent-hole calculator
// Every number is the recovery module's solved result (POST /v1/recovery/solve, the T5 pipeline) or the sizing route; the
// verdicts come from the sidecar with the project's limits. The page computes and compares nothing itself.
import { h, icon, debounce, plainWords } from "../dom.js";
import { pageFrame, setLastAction, renderTopbar, shell, pageWarnings } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { verifyBadge, warningBadge, stateBadge } from "../components/badge.js";
import { kpi } from "../components/kpi.js";
import { closePlots, plot } from "../components/plot.js";
import { dataTable, editableTable } from "../components/table.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { inYourUnits } from "../format.js";
import { refresh, onProject } from "../project.js";
import { sig, withU, errText, figure, missedChecks, verdictBadge } from "./structures_common.js";
import { loadsSheets, STR_TABS } from "./structures_loads.js";
import { chargesTab, CHARGE_TAB } from "./charges.js";

export { verdictBadge };

const EVENTS = [["apogee", "Apogee"], ["altitude", "Altitude during descent"], ["launch", "Timer after lift-off"],
  ["accelerometer", "Accelerometer (integrated velocity reaches zero)"], ["ejection", "Motor ejection charge"], ["never", "Never"]];
const MARK = { launch: "Lift-off", rail_exit: "Rail exit", burnout: "Burnout", apogee: "Apogee", drogue: "Drogue", main: "Main",
  intermediate: "Deploy", landing: "Landing" };

function limitText(c) {
  const L = c.limit || {};
  const f = (k, u) => (L[k] === null || L[k] === undefined ? null : `${L[k]}${u ? ` ${u}` : ""}`);
  switch (c.id) {
    case "stability": return `${f("min_cal")} to ${f("max_cal", "cal")}`;
    case "main_descent": case "drogue_descent": return `${f("min_m_s")} to ${f("max_m_s", "m/s")}`;
    case "rail_exit": return `at least ${f("min_m_s", "m/s")}`;
    case "thrust_weight": return `at least ${f("min")}`;
    case "max_mach": return `warn above ${f("warn_above")}${L.ceiling !== null && L.ceiling !== undefined ? `; ceiling ${L.ceiling}` : ""}`;
    case "max_q": return L.max_Pa === null || L.max_Pa === undefined ? "not set" : `at most ${f("max_Pa", "Pa")}`;
    case "landing_ke": return `at most ${f("max_J", "J")} per part`;
    case "main_deploy_speed": return `at most ${f("max_m_s", "m/s")}`;
    case "altitude_ceiling": return L.max_m === null || L.max_m === undefined ? "not set" : `at most ${f("max_m", "m")}`;
    case "motor_class": return L.max_class ? `up to ${L.max_class}${L.level ? ` (${L.level})` : ""}` : "choose your level";
    default: return JSON.stringify(L);
  }
}

function valueText(c) {
  const v = c.value;
  if (Array.isArray(v)) return v.length ? v.map((x) => sig(x)).join(" · ") + ` ${c.unit}` : "—";
  if (typeof v === "string") return v;
  return v === null || v === undefined ? "—" : `${sig(v, c.unit === "Pa" ? 4 : 3)}${c.unit ? ` ${c.unit}` : ""}`;
}

export function structuresPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 2 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badgeHost = h("div.state-badges");
  frame.badgeRow.prepend(badgeHost);
  const S = { st: null, tab: "Recovery", job: null, ms: null, size: null };

  const str = loadsSheets({ sheets, onState: () => { if (S.st) renderBadges(); } });
  const onStr = () => STR_TABS.includes(S.tab);
  const chg = chargesTab(sheets[CHARGE_TAB]);
  const loadCharges = () => chg.load().catch((e) => sheets[CHARGE_TAB].replaceChildren(banner("error", errText(e))));

  // ------------------------------------------------------------------ left column
  const envHost = h("div", { id: "sr-env" });
  const devHost = h("div", { id: "sr-devices" });
  const bayHost = h("div", { id: "sr-bays" });
  const recInputs = h("div.inputs-stack", { id: "sr-inputs" });
  inputsHost.append(recInputs, str.cards, chg.cards);
  recInputs.append(
    card({ title: "Launch site and wind", id: "sr-env-card", collapsible: false, body: [envHost] }),
    card({ title: "Deployment events", id: "sr-dev-card", collapsible: false, body: [devHost] }),
    card({ title: "Bays: charges and shear pins", id: "sr-bay-card", collapsible: true, body: [bayHost] }));

  async function post(path, body, what) {
    try {
      S.st = await api.post(path, body);
      await refresh();
      setLastAction(what);
      render();
      return true;
    } catch (e) { toastError(`${what}: not changed`, e.info || { message: e.message }); return false; }
  }

  function renderEnv() {
    const st = S.st;
    const env = st.environment;
    const raw = st.environment_inputs || {};
    const put = (patch) => post("/v1/recovery/environment", { inputs: { ...raw, ...patch(raw) } }, "Launch site changed");
    const elev = numberInput({ label: "Site elevation", quantity: "altitude", value: env.site.elevation_m, id: "sr-elev", min: -500, max: 9000,
      onCommit: (v) => put(() => ({ site: { ...(raw.site || {}), elevation_m: v } })) });
    const rail = numberInput({ label: "Rail length", quantity: "length", value: env.rail.length_m, id: "sr-rail", min: 0, max: 30,
      onCommit: (v) => put(() => ({ rail: { ...(raw.rail || {}), length_m: v } })) });
    const deg = (label, key, idd, lo, hi) => {
      const i = h("input.num-field", { id: idd, type: "text", value: String(env.rail[key]), "aria-label": label });
      i.addEventListener("change", () => { const v = parseFloat(i.value); if (Number.isFinite(v)) put(() => ({ rail: { ...(raw.rail || {}), [key]: v } })); });
      return h("div.field", h("label.field-label", { for: idd }, `${label} (deg)`), i, h("div.field-msg.muted", `${lo} to ${hi}`));
    };
    const rows = env.wind.levels.map((x) => ({ height_agl_m: x.height_agl_m, speed_m_s: x.speed_m_s, from_deg: x.from_deg }));
    const commitWind = debounce((rs) => put(() => ({ wind: { levels: rs.map((r) => ({ height_agl_m: +r.height_agl_m, speed_m_s: +r.speed_m_s, from_deg: +r.from_deg })) } })), 400);
    const wt = editableTable({ id: "sr-wind", label: "Wind table: levels above ground", rows,
      columns: [{ key: "height_agl_m", label: "Height AGL", unit: "m", numeric: true, validate: (v) => (v < 0 ? "0 or more" : "") },
        { key: "speed_m_s", label: "Speed", unit: "m/s", numeric: true, validate: (v) => (v < 0 || v > 100 ? "0 to 100" : "") },
        { key: "from_deg", label: "From", unit: "deg", numeric: true, validate: (v) => (v < 0 || v > 360 ? "0 to 360" : "") }],
      onChange: (rs) => commitWind(rs) });
    envHost.replaceChildren(...[elev, rail, deg("Rail inclination", "inclination_deg", "sr-incl", 30, 90), deg("Rail heading", "heading_deg", "sr-head", 0, 360),
      h("div.field-label", "Wind table (direction it blows from; linear between levels, held outside)"), wt,
      st.environment_error ? banner("error", `The stored environment does not validate: ${st.environment_error}`) : null,
      h("p.muted.small", "Shared with the Flight page: one site, rail and wind for every module.")].filter(Boolean));
  }

  function renderDevices() {
    const st = S.st;
    const cfgSel = h("select.text-field", { id: "sr-config", "aria-label": "Motor configuration" },
      (st.configurations.length ? st.configurations : [{ id: "", name: "No motor configuration" }]).map((c) => h("option", { value: c.id || "" }, c.name)));
    cfgSel.value = st.configuration || "";
    cfgSel.addEventListener("change", () => post("/v1/recovery/inputs", { inputs: { ...(st.inputs || {}), configuration: cfgSel.value || null } }, "Configuration changed"));
    const rows = st.devices.map((d) => {
      const ev = h("select.text-field", { id: `sr-ev-${d.id}`, "aria-label": `${d.name}: deploys at` }, EVENTS.map(([v, l]) => h("option", { value: v }, l)));
      ev.value = EVENTS.some(([v]) => v === d.event) ? d.event : "never";
      const alt = h("input.num-field", { id: `sr-alt-${d.id}`, type: "text", value: String(d.altitude_m), "aria-label": `${d.name}: altitude (m)` });
      const del = h("input.num-field", { id: `sr-delay-${d.id}`, type: "text", value: String(d.delay_s), "aria-label": `${d.name}: delay (s)` });
      const scope = h("select.text-field", { id: `sr-scope-${d.id}`, "aria-label": `${d.name}: applies to` },
        h("option", { value: "cfg" }, "This configuration"), h("option", { value: "all" }, "Every configuration"));
      scope.value = d.per_configuration ? "cfg" : "all";
      const commit = () => {
        const a = parseFloat(alt.value), dl = parseFloat(del.value);
        if (!Number.isFinite(a) || !Number.isFinite(dl)) { toast("error", "Enter numbers for altitude and delay"); return; }
        post("/v1/recovery/deploy", { id: d.id, event: ev.value, altitude_m: a, delay_s: dl, configuration: scope.value === "cfg" ? st.configuration : null },
          `${d.name}: ${ev.selectedOptions[0].textContent}`);
      };
      for (const el of [ev, alt, del, scope]) el.addEventListener("change", commit);
      alt.disabled = ev.value !== "altitude";
      return h("fieldset.sr-device", { dataset: { device: d.id } }, h("legend.field-label", `${d.name} (${d.kind}, Cd ${sig(d.cd)}${d.cd_source && d.cd_source !== "set" ? `, ${d.cd_source}` : ""})`),
        h("div.sr-grid", h("label", { for: ev.id }, "Deploys at"), ev, h("label", { for: alt.id }, "Altitude AGL (m)"), alt,
          h("label", { for: del.id }, "Delay (s)"), del, h("label", { for: scope.id }, "Applies to"), scope));
    });
    devHost.replaceChildren(h("div.field", h("label.field-label", { for: "sr-config" }, "Motor configuration"), cfgSel),
      ...(rows.length ? rows : [h("p.muted", "No parachute or streamer in the rocket: add one in the Rocket Designer.")]));
  }

  function renderBays() {
    const st = S.st;
    const r = st.result;
    const inp = st.inputs || {};
    const pins = st.pins || [];
    const joints = (r && r.joints) || [];
    if (!joints.length) { bayHost.replaceChildren(h("p.muted", "Solve to see the bays (the body tubes that hold a parachute or streamer).")); return; }
    bayHost.replaceChildren(...joints.map((j) => {
      const ji = (inp.joints || {})[j.tube_id] || {};
      const pinSel = h("select.text-field", { id: `sr-pin-${j.tube_id}`, "aria-label": `${j.name}: shear pin` },
        pins.map((p_) => h("option", { value: p_.id }, p_.label)), h("option", { value: "custom" }, "Custom pin (enter its strength)"));
      pinSel.value = (ji.pins && ji.pins.pin_id) || "nylon-4-40";
      const strength = h("input.num-field", { id: `sr-pinN-${j.tube_id}`, type: "text", value: ji.pins && ji.pins.strength_N ? String(ji.pins.strength_N) : "",
        placeholder: "N, single shear", "aria-label": `${j.name}: custom pin strength (N)` });
      const count = h("input.num-field", { id: `sr-pinn-${j.tube_id}`, type: "text", value: ji.pins && ji.pins.count ? String(ji.pins.count) : "",
        placeholder: "auto", "aria-label": `${j.name}: pins used` });
      const press = h("input.num-field", { id: `sr-p-${j.tube_id}`, type: "text", value: ji.charge && ji.charge.pressure_Pa ? String(ji.charge.pressure_Pa) : "",
        placeholder: `${Math.round(j.charge.pressure_Pa)} (default)`, "aria-label": `${j.name}: target pressure (Pa)` });
      const commit = () => {
        const n = parseInt(count.value, 10), s = parseFloat(strength.value), pr = parseFloat(press.value);
        const nj = { ...ji, pins: { pin_id: pinSel.value, ...(Number.isFinite(s) && s > 0 ? { strength_N: s } : {}), ...(Number.isFinite(n) && n > 0 ? { count: n } : {}) },
          charge: { ...(ji.charge || {}), ...(Number.isFinite(pr) && pr > 0 ? { pressure_Pa: pr } : {}) } };
        if (!(Number.isFinite(pr) && pr > 0)) delete nj.charge.pressure_Pa;
        if (!Object.keys(nj.charge).length) delete nj.charge;
        post("/v1/recovery/inputs", { inputs: { ...inp, joints: { ...(inp.joints || {}), [j.tube_id]: nj } } }, `${j.name}: bay changed`);
      };
      for (const el of [pinSel, strength, count, press]) el.addEventListener("change", commit);
      return h("fieldset.sr-device", { dataset: { joint: j.tube_id } }, h("legend.field-label", `${j.name} (holds ${j.device_names.join(", ")})`),
        h("div.sr-grid", h("label", { for: pinSel.id }, "Shear pin"), pinSel, h("label", { for: strength.id }, "Custom strength (N)"), strength,
          h("label", { for: count.id }, "Pins used"), count, h("label", { for: press.id }, "Target pressure (Pa)"), press));
    }), h("p.muted.small", `Pin strengths are bracketed by x${st.pin_factors.min} (warm, damp) and x${st.pin_factors.max} (cold, dry) for holding and separating.`));
  }

  // ------------------------------------------------------------------ Recovery sheet
  const rec = { kpis: h("div.kpi-row", { id: "sr-kpis" }), timeline: figure("Event timeline"), rates: figure("Descent rates and landing"),
    sizing: figure("Parachute sizing for a target descent rate"), charges: figure("Ejection charges and shear pins: estimate — ground-test it"),
    opening: figure("Opening shock, Knacke method"), drift: figure("Drift layer by layer"), warn: figure("Warnings and basis") };
  const safety = { head: h("div", { id: "sr-safety-head" }), list: h("div.sr-checks", { id: "sr-checks" }) };
  sheets["Safety checks"].append(safety.head, safety.list);

  function renderTimeline(r) {
    // events evenly spaced in time order (an ascent of seconds and a descent of minutes do not share one linear scale);
    // the time between two events is written on the segment between them
    const tl = r.events.timeline;
    const n = Math.max(1, tl.length - 1);
    const bar = h("div.sr-tl-track", { role: "img", "aria-label": `Flight events: ${tl.map((e) => `${MARK[e.kind] || e.label} at ${sig(e.t_s)} s`).join(", ")}` });
    tl.forEach((e, i) => {
      const left = (i / n) * 100;
      if (i > 0) bar.append(h("span.sr-tl-gap", { style: `left:${((i - 0.5) / n) * 100}%` }, `+${sig(e.t_s - tl[i - 1].t_s, 2)} s`));
      bar.append(h("div.sr-tl-mark", { style: `left:${left}%`, dataset: { kind: e.kind } },
        h("span.sr-tl-dot"), h("span.sr-tl-label", h("b", e.kind === "drogue" || e.kind === "main" ? `${MARK[e.kind]}: ${e.label}` : (MARK[e.kind] || e.label)),
          h("span.mono", `${sig(e.t_s)} s`), e.altitude_agl_m !== null && e.altitude_agl_m !== undefined ? h("span.mono", `${sig(e.altitude_agl_m)} m`) : null)));
    });
    rec.timeline.body.replaceChildren(h("div.sr-tl", { id: "sr-timeline" }, bar),
      h("p.muted.small", `${r.deployment === "dual" ? "Dual deployment" : r.deployment === "single" ? "Single deployment" : "No deployment"}; configuration ${r.configuration.name || r.configuration.id || "—"} (${(r.configuration.designations || []).join(" + ") || "—"}).`));
  }

  function renderRates(r) {
    const d = r.descent, L = r.landing;
    rec.rates.body.replaceChildren(h("dl.inspector-dl", { id: "sr-rates" },
      h("dt", "Under the drogue"), h("dd.mono", { id: "sr-rate-drogue" }, withU(d.drogue_rate_m_s, "m/s")),
      h("dt", "Under the main (at landing)"), h("dd.mono", { id: "sr-rate-main" }, withU(d.main_rate_m_s, "m/s")),
      h("dt", "Descent from apogee"), h("dd.mono", withU(d.descent_time_s, "s")),
      h("dt", "Landing"), h("dd.mono", { id: "sr-landing" }, L.distance_m < 0.01 ? "at the pad (no wind, vertical rail)" : `${withU(L.distance_m, "m")} from the pad, bearing ${sig(L.bearing_deg)} deg`)),
    dataTable({ id: "sr-parts", label: "Landing energy per part", height: 160, filename: "landing_energy.csv",
      columns: [{ key: "name", label: "Part", width: 220 }, { key: "mass_kg", label: "Mass", unit: "kg", numeric: true, sig: 4 },
        { key: "landing_speed_m_s", label: "Speed", unit: "m/s", numeric: true, sig: 3 }, { key: "ke_J", label: "Kinetic energy", unit: "J", numeric: true, sig: 3 }],
      rows: L.parts }));
  }

  function renderSizing() {
    const r = S.st.result;
    const lim = S.st.limits.main_descent;
    const z = S.size || { rate_m_s: (lim.min_m_s + lim.max_m_s) / 2, cd: 0.8, edited: {} };
    if (!z.edited.mass_kg) z.mass_kg = r ? r.descent_mass_kg : 1.0;                  // the descending mass until the user types one
    if (!z.edited.altitude_m) z.altitude_m = S.st.environment.site.elevation_m;
    S.size = z;
    const out = h("div", { id: "sr-size-out" });
    const f = (key, label) => {
      const i = h("input.num-field", { id: `sr-size-${key}`, type: "text", value: String(+Number(z[key]).toPrecision(6)), "aria-label": label });
      i.addEventListener("change", () => { const v = parseFloat(i.value); if (Number.isFinite(v)) { z[key] = v; z.edited[key] = true; runSize(); } });
      return h("label.inline-field", label, i);
    };
    async function runSize() {
      try {
        const s = await api.post("/v1/recovery/size", { mass_kg: z.mass_kg, rate_m_s: z.rate_m_s, cd: z.cd, altitude_m: z.altitude_m });
        out.replaceChildren(h("dl.inspector-dl", h("dt", "Nominal diameter"), h("dd.mono", { id: "sr-size-d" }, withU(s.diameter_m, "m", 4)),
          h("dt", "Drag area Cd S"), h("dd.mono", withU(s.cda_m2, "m²", 4)), h("dt", "Air density"), h("dd.mono", withU(s.rho_kg_m3, "kg/m³", 4)),
          h("dt", "Main-descent guideline"), h("dd", verdictBadge(s.verdict), h("span.muted", ` ${s.why}`))), h("p.muted.small", s.method));
      } catch (e) { out.replaceChildren(banner("error", errText(e))); }
    }
    rec.sizing.body.replaceChildren(h("div.aero-sweep-controls", f("mass_kg", "Mass (kg)"), f("rate_m_s", "Target rate (m/s)"), f("cd", "Cd"), f("altitude_m", "Altitude (m)")), out);
    runSize();
  }

  function renderCharges(r) {
    rec.charges.body.replaceChildren(banner("warning", `${r.charge_label}: the ideal-gas estimate leaves out heat loss, leaks and the volume the parachute takes.`),
      ...r.joints.map((j) => {
        const c = j.charge, pn = j.pins;
        return h("div.sr-charge", { dataset: { joint: j.tube_id } }, h("h4", `${j.name} (${j.device_names.join(", ")})`),
          h("dl.inspector-dl", h("dt", "Bay"), h("dd.mono", `${sig(j.bay_diameter_m * 1000)} mm x ${sig(j.bay_length_m * 1000)} mm, ${sig(c.volume_m3 * 1e6)} cm³`),
            h("dt", "Pressure rise"), h("dd.mono", `${sig(c.pressure_Pa / 1000)} kPa (${sig(c.pressure_psi)} psi), ${sig(c.force_N)} N on the bulkhead`),
            h("dt", "Black powder"), h("dd.mono", { dataset: { charge: "bp" } }, `${sig(c.bp_g)} g`),
            h("dt", "CO₂"), h("dd.mono", `${sig(c.co2_g)} g${c.co2_cartridge_g ? ` (a ${c.co2_cartridge_g} g cartridge)` : " (more than the largest common cartridge)"}`),
            h("dt", "Hold load"), h("dd.mono", `${sig(j.hold_load_N)} N (drag separation ${sig(j.drag_separation_N)} N; drogue opening ${sig(j.drogue_inertia_N)} N)`),
            h("dt", `Pins: ${pn.pin_label}`), h("dd", pn.feasible ? h("span.mono", `${pn.count} pins: holds x${sig(pn.hold_margin)}, separates x${sig(pn.sep_margin)} (need x${pn.hold_factor}, x${pn.sep_factor}); ${pn.n_min} to ${pn.n_max} work`)
              : h("span.warn-text", pn.why || "no pin count works"))),
          h("p.muted.small", c.label));
      }));
  }

  function renderOpening(r) {
    rec.opening.body.replaceChildren(dataTable({ id: "sr-opening", label: "Opening shock", height: 170, filename: "opening_shock.csv",
      columns: [{ key: "name", label: "Device", width: 150 }, { key: "role", label: "Role", width: 90 }, { key: "speed_m_s", label: "Speed", unit: "m/s", numeric: true, sig: 3 },
        { key: "q_Pa", label: "q", unit: "Pa", numeric: true, sig: 3 }, { key: "fill_time_s", label: "Fill time", unit: "s", numeric: true, sig: 3 },
        { key: "x1", label: "X1", numeric: true, sig: 3 }, { key: "force_N", label: "Opening force", unit: "N", numeric: true, sig: 3 },
        { key: "decel_g", label: "Deceleration", unit: "g", numeric: true, sig: 3 }], rows: r.opening }),
    h("p.muted.small", r.method.opening));
  }

  function renderDrift(r) {
    const dr = r.drift;
    const lay = dr.layers.map((L) => ({ layer: `${sig(L.from_m)} to ${L.to_m === null ? "top" : sig(L.to_m)} m`, time_s: L.time_s, east_m: L.drift_m[0], north_m: L.drift_m[1] }));
    const tr = r.descent.trajectory;
    closePlots(rec.drift.body);
    rec.drift.body.replaceChildren(
      h("dl.inspector-dl", { id: "sr-drift" }, h("dt", "Wind drift (east, north)"), h("dd.mono", `${sig(dr.wind_drift_m[0])} m, ${sig(dr.wind_drift_m[1])} m`),
        h("dt", "Carry from apogee speed"), h("dd.mono", `${sig(dr.carry_m[0])} m, ${sig(dr.carry_m[1])} m`),
        h("dt", "Apogee offset"), h("dd.mono", `${sig(dr.apogee_offset_m[0])} m, ${sig(dr.apogee_offset_m[1])} m`)),
      dataTable({ id: "sr-layers", label: "Drift per wind layer", height: 150, filename: "drift_layers.csv",
        columns: [{ key: "layer", label: "Layer (AGL)", width: 160 }, { key: "time_s", label: "Time in it", unit: "s", numeric: true, sig: 3 },
          { key: "east_m", label: "East", unit: "m", numeric: true, sig: 3 }, { key: "north_m", label: "North", unit: "m", numeric: true, sig: 3 }], rows: lay }),
      plot({ id: "sr-descent-plot", title: "Altitude against time from apogee", x: { label: "Time", unit: "s", values: tr.t_s },
        y: { label: "Altitude AGL", unit: "m" }, series: [{ label: "Descent", values: tr.z_agl_m, role: "current" }], height: 240, filename: "descent.csv",
        events: r.events.devices.filter((d) => d.status === "deployed" && d.phase === "descent").map((d) => ({ x: d.t_s, label: d.name })) }));
  }

  function renderRecovery() {
    const st = S.st, r = st.result;
    if (!st.has_design || st.has_motor === false) {
      sheets.Recovery.replaceChildren(emptyState({ iconName: "rocket", text: `${st.why}. ${st.fix || ""}`, action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } }));
      return;
    }
    if (!r) {
      const err = st.error;
      sheets.Recovery.replaceChildren(...[err ? banner("error", `Recovery failed: ${err.message}${err.fix ? `. ${err.fix}` : ""}`) : null,
        emptyState({ iconName: "umbrella", text: "Solve to fly the rocket to apogee and down: deployment speeds, descent rates, drift, charges and the safety checks.",
          action: "Solve recovery", onAction: () => solve() }), rec.sizing.el].filter(Boolean));
      renderSizing();
      return;
    }
    const a = r.ascent;
    rec.kpis.replaceChildren(
      kpi({ label: "Apogee (AGL)", value: a.apogee_m, kind: "apogee", credibility: { badge: r.badge }, id: "sr-kpi-apogee", stale: st.status === "stale" }),
      kpi({ label: "Drogue descent", value: r.descent.drogue_rate_m_s, kind: "speed", id: "sr-kpi-drogue", stale: st.status === "stale" }),
      kpi({ label: "Main descent", value: r.descent.main_rate_m_s, kind: "speed", id: "sr-kpi-main", stale: st.status === "stale" }),
      kpi({ label: "Main deploys at", value: r.measures.main_deploy_m_s, kind: "speed", id: "sr-kpi-deploy", stale: st.status === "stale" }));
    sheets.Recovery.replaceChildren(...[st.status === "stale" ? banner("warning", `Stale: ${(st.why_stale || []).join(", ")}. Solve again for current numbers.`, { action: "Solve again", onAction: () => solve() }) : null,
      rec.kpis, rec.timeline.el, rec.rates.el, rec.sizing.el, rec.charges.el, rec.opening.el, rec.drift.el, rec.warn.el].filter(Boolean));
    renderTimeline(r);
    renderRates(r);
    renderSizing();
    renderCharges(r);
    renderOpening(r);
    renderDrift(r);
    rec.warn.body.replaceChildren(warningsPanel({ warnings: (r.warnings || []).map((w) => ({ severity: "warning", what: w })),
      methods: [r.method.ascent, r.method.descent, r.method.drift, r.method.opening, r.method.charge, r.method.pins], leftOut: r.method.effects_left_out }));
  }

  function renderSafety() {
    const st = S.st;
    const sm = st.checks_summary;
    safety.head.replaceChildren(banner("info", `${st.guidance}. These are common guidelines, not rules.`),
      h("p.sr-check-sum", { id: "sr-check-summary" }, `${sm.passed} pass · ${sm.warnings} warn · ${sm.not_applicable} n/a · ${sm.off} off`,
        st.status === "stale" ? h("span.warn-text", " (values from a stale result)") : null),
      h("div.btn-row", h("button.btn", { type: "button", id: "sr-edit-limits", onclick: () => openLimits() }, icon("settings"), "Edit limits in Settings")));
    safety.list.replaceChildren(...st.checks.map((c) => h(`article.sr-check.${c.verdict}`, { dataset: { check: c.id, verdict: c.verdict } },
      h("header.sr-check-head", h("h4", c.title), verdictBadge(c.verdict)),
      h("dl.inspector-dl", h("dt", "Value"), h("dd.mono", { dataset: { role: "value" } }, inYourUnits(valueText(c))), h("dt", "Limit"), h("dd.mono", { dataset: { role: "limit" } }, inYourUnits(limitText(c)))),
      h("p.small", inYourUnits(plainWords(c.why))),
      h("footer.sr-check-foot", h("span.muted.small", c.guidance), h("button.link-btn", { type: "button", onclick: () => openLimits(c.id) }, "Edit limit")))));
  }

  function openLimits(checkId) {
    sessionStorage.setItem("rs-settings-section", "Safety checks");
    if (checkId) sessionStorage.setItem("rs-settings-focus", checkId);
    location.hash = "#/settings";
  }

  function renderBadges() {
    const st = onStr() ? str.state.st : S.st;              // the badges are the open tab's module's (T22)
    const r = st && st.result;
    badgeHost.replaceChildren(stateBadge(st ? (st.status === "absent" ? "unsolved" : st.status) : "unsolved"),
      ...(r ? [verifyBadge(r.badge), pageWarnings(id, (r.warnings || []).length + (onStr() ? 0 : missedChecks(S.st.checks)), () => { if (!onStr()) frame.setTab((r.warnings || []).length ? 2 : p.tabs.indexOf("Safety checks")); else if (S.tab !== "Loads") frame.setTab(0); })] : (pageWarnings(id, 0), [])));
  }

  function render() {
    if (!S.st) return;
    if (shell.page === "structures") renderTopbar();       // the primary action's text and state follow the result
    renderBadges();
    if (S.st.has_design) { renderEnv(); renderDevices(); renderBays(); }
    else { envHost.replaceChildren(h("p.muted", "No rocket yet.")); devHost.replaceChildren(); bayHost.replaceChildren(); }
    renderRecovery();
    renderSafety();
  }

  async function load() {
    str.load();
    if (S.tab === CHARGE_TAB) loadCharges();
    const t0 = performance.now();
    try { S.st = await api.get("/v1/recovery/state"); } catch (e) { sheets.Recovery.replaceChildren(banner("error", errText(e))); return; }
    S.ms = performance.now() - t0;
    render();
  }

  async function solve() {
    if (S.job && !S.job.finished) return S.job;
    try {
      const j = await jobs.start("project.solve", {}, "/v1/recovery/solve");
      S.job = j;
      await j.done;
      await refresh();
      await load();
      setLastAction(j.state === "done" ? "Recovery solved" : `Recovery ${j.state}`);
      if (j.state === "failed") toast("error", "Recovery failed", j.error || {});
      return j;
    } catch (e) { toastError("Recovery did not start", e.info || { message: e.message }); return null; }
  }

  function show(t) {
    S.tab = t;
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    recInputs.hidden = onStr() || t === CHARGE_TAB;
    str.cards.hidden = !onStr();
    chg.cards.hidden = t !== CHARGE_TAB;
    if (t === CHARGE_TAB) loadCharges();
    if (S.st) { renderBadges(); if (shell.page === "structures") renderTopbar(); }
  }

  frame.setTab(2);
  load();
  const reloadSoon = debounce(() => { if (!frame.el.hidden) load(); }, 200);
  onProject(() => reloadSoon());
  const pg = { el: frame.el, frame, tab: "Recovery", state: S, reload: load, solve, loads: str, charges: chg, onVisible: (on) => { if (on) load(); },
    // the top bar's primary action: solve the open tab's module (it creates the inputs that are missing the first time)
    get primary() {
      const st = onStr() ? str.state.st : S.st;
      if (!st || !st.has_design) return { text: "Solve", disabled: true, reason: "The project has no rocket yet: build or import one first" };
      if (st.has_motor === false) return { text: "Solve", disabled: true, reason: "The rocket has no motor: choose one in the Rocket Designer" };
      return { text: st.status === "stale" ? "Solve again" : "Solve",
        run: () => (onStr() ? str.start() : jobs.start("project.solve", {}, "/v1/recovery/solve").then((j) => { S.job = j; j.done.then(() => refresh().then(load)); return j; })) };
    } };
  window.__structures = pg;                // e2e hook (tools/t14/e2e_T14.cjs); same origin only
  return pg;
}
