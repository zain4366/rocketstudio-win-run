// Hybrid Motor, Review tab (UX-HY2): what the motor does, from GET /v1/hybrid/review (rocketstudio.hybrid.results). KPI row (each
// opens Show calculation, with its credibility badge), motor class, peak-Pc instant, O/F shift, events, the injector (Dyer with
// SPI and HEM beside it), the HYB-09 flags labelled "guidance — not a safety analysis", stacked time-linked plots (thrust; Pc and
// tank pressure with the liquid run-out marked; O/F; regression rate with the span outside the law's tested range shaded; port
// diameter), the law over its tested range with the run's flux span, and in sizing mode the targets and the proposal with
// "Apply proposal" (POST /v1/hybrid/apply-proposal: one undo step).
import { h, icon } from "../dom.js";
import { openDrawer, setLastAction } from "../shell.js";
import { kpi } from "../components/kpi.js";
import { plot } from "../components/plot.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { verifyBadge } from "../components/badge.js";
import { openCredibility } from "../components/credibility.js";
import { banner, toastError } from "../components/toast.js";
import { dataTable } from "../components/table.js";
import { api } from "../api.js";
import { format, onUnits } from "../format.js";
import { project, refresh, STATE_TEXT } from "../project.js";
import { prefs } from "../prefs.js";
import { figureFrame, titleBlock, factList, seriesInUnit, rateInUnit, errText } from "./sheet.js";
import { HAZARD_LABEL } from "./hybrid.js";

const SYNC = "hybrid-review";
const G0 = 9.80665;
const EVENT_TEXT = { liquid_runout: "liquid run-out", web_burnout: "web burnout", regulator_dropout: "regulator drops out", valve_close: "valve closes",
  bottle_empty: "bottle empty", vapour_end: "vapour exhausted", oxidizer_empty: "oxidizer exhausted" };
// p_tank_Pa is the tank's pressure for the N2O feeds, the regulator's outlet for GOX
const supplyLabel = (v) => (String((v.feed || {}).kind || "").startsWith("n2o") ? "Tank pressure" : "Supply pressure");
const evText = (e) => EVENT_TEXT[e.event] || String(e.event || "event").replace(/_/g, " ");

export function reviewTab(ctx) {
  const { S, sheets } = ctx;
  const R = { view: null, plots: [], seq: 0 };
  const sheet = sheets.Review;
  const bannerHost = h("div.sheet-banner");
  const kpiDefs = [["total_impulse", "Total impulse", "impulse"], ["average_thrust", "Average thrust", "thrust"], ["burn_time", "Burn time", "time"],
    ["pc_max", "Peak chamber pressure", "pressure"], ["isp", "Specific impulse", "isp"], ["of_average", "Average O/F", "of"]];
  // each card keeps one calc object (Show calculation reads it when the number is clicked); render() fills it in place
  const kcalc = Object.fromEntries(kpiDefs.map(([k, label]) => [k, { title: label, formula: "", note: "Simulate the motor first." }]));
  const kpis = Object.fromEntries(kpiDefs.map(([k, label, kind]) => [k, kpi({ label, value: null, kind, id: `hybrid-kpi-${k}`, calc: kcalc[k] })]));
  const kpiRow = h("div.kpi-row.sheet-kpis.kpis-3", Object.values(kpis));
  const srcHost = h("div.source-host");
  const hazHost = h("div.hazard-host", { id: "hybrid-hazards" });
  const cards = h("div.sheet-cards");
  const curves = figureFrame("Burn against time", null, "hybrid-curves");
  const injFig = figureFrame("Injector: Dyer with SPI and HEM beside it", null, "hybrid-injector");
  const lawFig = figureFrame("Regression law over its tested range and the run's flux", null, "hybrid-law-run");
  const targets = figureFrame("Targets and result", null, "hybrid-targets");
  const warnFig = figureFrame("Warnings and notes", null, "hybrid-warnings");
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheet.append(bannerHost, kpiRow, srcHost, hazHost, cards, curves.el, injFig.el, lawFig.el, targets.el, warnFig.el, title);

  const credOf = (id) => ((R.view && R.view.credibility) || []).find((c) => c.method_id === id) || ((R.view && R.view.credibility) || [])[0] || null;
  const infoCard = (id, heading, body, tools = null) => h("section.mini-card", { id, "aria-label": heading }, h("header.mini-head", h("h3", heading), tools), body);

  function calcs(v) {
    const n = v.nominal;
    const mp = (n.oxidizer_used_kg || 0) + (n.fuel_used_kg || 0);
    const ref = ["Sutton and Biblarz, Rocket Propulsion Elements, 9th ed., ch. 3 and 16 (hybrid motors)"];
    return {
      total_impulse: { title: "Total impulse", formula: "I_t = \\int_0^{t_b} F\\,dt", inputs: [{ symbol: "t_b", name: "Burn time", value: n.burn_time_s, kind: "time" },
        { symbol: "F_{max}", name: "Peak thrust", value: n.peak_thrust_N, kind: "thrust" }], result: { symbol: "I_t", name: "Total impulse", value: n.total_impulse_Ns, kind: "impulse" },
        references: ref, note: `Trapezoid over every ${v.solver ? v.solver.dt_s * 1000 : 1} ms step of the burn.` },
      average_thrust: { title: "Average thrust", formula: "\\bar F = I_t / t_b", inputs: [{ symbol: "I_t", name: "Total impulse", value: n.total_impulse_Ns, kind: "impulse" },
        { symbol: "t_b", name: "Burn time", value: n.burn_time_s, kind: "time" }], result: { symbol: "\\bar F", value: n.average_thrust_N, kind: "thrust" }, references: ref },
      burn_time: { title: "Burn time", formula: "t_b:\\ F(t_b) = f_{end} F_{max}\\ \\text{or the feed's end}", inputs: [{ symbol: "F_{max}", name: "Peak thrust", value: n.peak_thrust_N, kind: "thrust" }],
        result: { symbol: "t_b", value: n.burn_time_s, kind: "time" }, references: ref, note: `This burn ended by: ${n.end_reason || "—"}. The end fraction is the solver setting burn_end_fraction (0.02 unless the project changes it).` },
      pc_max: { title: "Peak chamber pressure", formula: "p_c = \\eta_{c^*} c^*(O/F, p_c)\\,(\\dot m_{ox} + \\dot m_f) / A_t", inputs: [{ symbol: "t", name: "At time", value: v.peak_pc_instant.t_s, kind: "time" },
        { symbol: "O/F", name: "O/F there", value: v.peak_pc_instant.of, kind: "of" }, { symbol: "A_t", name: "Throat area", value: n.throat_area_m2, kind: "area" }],
        result: { symbol: "p_{c,max}", value: n.pc_max_Pa, kind: "pressure" }, references: ref },
      isp: { title: "Specific impulse", formula: "I_{sp} = I_t / (g_0\\,m_p)", inputs: [{ symbol: "I_t", name: "Total impulse", value: n.total_impulse_Ns, kind: "impulse" },
        { symbol: "m_p", name: "Propellant burned", value: mp, kind: "mass" }, { symbol: "g_0", name: "Standard gravity", value: G0, kind: "acceleration" }],
        result: { symbol: "I_{sp}", value: n.isp_s, kind: "isp" }, references: ref },
      of_average: { title: "Average O/F", formula: "\\overline{O/F} = m_{ox} / m_f", inputs: [{ symbol: "m_{ox}", name: "Oxidizer used", value: n.oxidizer_used_kg, kind: "mass" },
        { symbol: "m_f", name: "Fuel burned", value: n.fuel_used_kg, kind: "mass" }], result: { symbol: "O/F", value: n.of_average, kind: "of" }, references: ref,
        note: "The O/F shifts through the burn as the port opens; see the O/F shift card." },
    };
  }

  function destroyPlots() { for (const p of R.plots) { try { p.destroy(); } catch (_) { /* gone */ } } R.plots = []; }

  async function renderCurves(v) {
    const seq = ++R.seq;
    destroyPlots();
    const c = v.nominal.curves;
    const evs = v.events || [];
    const T = await seriesInUnit([c.t_s, evs.map((e) => e.t_s), [v.peak_pc_instant.t_s]], "time");
    const F = await seriesInUnit([c.thrust_amb_N, c.thrust_vac_N], "thrust");
    const P = await seriesInUnit([c.pc_Pa, c.p_tank_Pa.map((x) => (x === null ? NaN : x))], "pressure");
    const RR = await rateInUnit([c.regression_rate_m_s]);
    const D = await seriesInUnit([c.port_diameter_m], "length");
    if (seq !== R.seq) return;
    const events = evs.map((e, i) => ({ x: T.arrays[1][i], label: evText(e) })).concat([{ x: T.arrays[2][0], label: "peak Pc" }]);
    const x = { label: "Time", unit: T.unit, values: T.arrays[0] };
    const rc = (v.regression || {}).range_check || {};
    const spans = rc.outside_spans_s || [];
    const outside = c.t_s.map((t, i) => (spans.some((s) => t >= s[0] && t <= s[1]) ? RR.arrays[0][i] : null));
    const hasTank = c.p_tank_Pa.some((p) => p !== null);
    const supply = supplyLabel(v);
    const mk = (o) => plot(Object.assign({ x, height: 170, syncKey: SYNC, events }, o));
    const pl = [
      mk({ title: "Thrust", id: "hybrid-plot-thrust", y: { label: "Thrust", unit: F.unit }, series: [{ label: "Thrust at ambient", values: F.arrays[0], role: "current" }, { label: "Thrust in vacuum", values: F.arrays[1] }], filename: "hybrid_thrust.csv" }),
      mk({ title: hasTank ? `Chamber and ${supply.toLowerCase()}` : "Chamber pressure", id: "hybrid-plot-pressure", y: { label: "Pressure", unit: P.unit },
        series: [{ label: "Chamber pressure", values: P.arrays[0], role: "current" }].concat(hasTank ? [{ label: supply, values: P.arrays[1] }] : []), filename: "hybrid_pressure.csv" }),
      mk({ title: "O/F", id: "hybrid-plot-of", y: { label: "O/F", unit: "" }, series: [{ label: "Mixture ratio O/F", values: c.of, role: "current" }], filename: "hybrid_of.csv" }),
      mk({ title: "Regression rate", id: "hybrid-plot-rate", y: { label: "Regression rate", unit: RR.unit },
        series: [{ label: "Regression rate", values: RR.arrays[0], role: "current" }].concat(spans.length ? [{ label: "Outside the law's tested flux", values: outside, fill: true }] : []), filename: "hybrid_regression.csv" }),
      mk({ title: "Port diameter", id: "hybrid-plot-port", y: { label: "Port diameter", unit: D.unit }, series: [{ label: "Port diameter", values: D.arrays[0], role: "current" }], filename: "hybrid_port.csv" }),
    ];
    R.plots.push(...pl);
    curves.body.replaceChildren(...pl, h("p.small.muted", "The five plots share their cursor and zoom. Markers: ", evs.map(evText).concat(["peak Pc"]).join(", "),
      spans.length ? `. Shaded: the time the oxidizer flux was outside the law's tested range (${rc.range_kg_m2s[0]} to ${rc.range_kg_m2s[1]} kg/(m² s)).` : "."));
    // injector: Dyer, SPI and HEM over the burn
    if (v.injector && c.mdot_dyer_kg_s && c.mdot_dyer_kg_s.some((x2) => x2 !== null)) {
      const M = await seriesInUnit([c.mdot_dyer_kg_s, c.mdot_spi_kg_s, c.mdot_hem_kg_s].map((a) => a.map((q) => (q === null ? NaN : q))), "mass_flow");
      if (seq !== R.seq) return;
      const ip = mk({ title: "Injector mass flow by model", id: "hybrid-plot-injector", y: { label: "Mass flow", unit: M.unit },
        series: [{ label: `Dyer${v.injector.model === "dyer" ? " (flows the motor)" : ""}`, values: M.arrays[0], role: "current" }, { label: "SPI", values: M.arrays[1] }, { label: "HEM", values: M.arrays[2] }],
        filename: "hybrid_injector.csv" });
      R.plots.push(ip);
      const a = v.injector.at_ignition || {};
      injFig.body.replaceChildren(h("div.inj-table", { id: "hybrid-dyer-spi-hem" }, factList([["Dyer at ignition", a.dyer_kg_s, "mass_flow"], ["SPI at ignition", a.spi_kg_s, "mass_flow"],
        ["HEM at ignition", a.hem_kg_s, "mass_flow"], ["Dyer weight kappa", a.kappa, "ratio"], ["Pressure drop at ignition", a.dp_Pa, "pressure"], ["Discharge coefficient", v.injector.cd, "ratio"]])),
      ip, h("p.small.muted", `${v.injector.method || ""}. The motor flows the ${String(v.injector.model).toUpperCase()} value; the others are shown for comparison (HYB-08). Dyer chokes below HEM's critical pressure (FR-T19-01 A).`));
      injFig.el.hidden = false;
    } else if (v.injector) {
      injFig.el.hidden = false;
      injFig.body.replaceChildren(factList([["Model", v.injector.model], ["Discharge coefficient", v.injector.cd, "ratio"], ["Flow area", v.injector.area_m2, "area"]]));
    } else injFig.el.hidden = true;
    // law over its tested range with the run's (Gox, r) path
    const lw = (v.regression || {}).law;
    if (lw) {
      let lc;
      try { lc = await api.post("/v1/hybrid/law_curve", v.regression.custom ? { law: lw } : { law_id: lw.id }); } catch (e) { lc = null; }
      if (seq !== R.seq || !lc) return;
      const rr = await rateInUnit([lc.r_m_s]);
      const run = c.gox_kg_m2s.map((g, i) => [g, c.regression_rate_m_s[i]]).filter((q) => q[0] > 0).sort((p, q) => p[0] - q[0]);
      const rrun = await rateInUnit([run.map((q) => q[1])]);
      if (seq !== R.seq) return;
      // one x axis: the law's points and the run's points merged
      const xsAll = [...new Set(lc.gox_kg_m2s.concat(run.map((q) => q[0])))].sort((p, q) => p - q);
      // each curve on the merged axis: linear between its own points, nothing outside them (a null between two points would break the line)
      const onAxis = (xs, ys) => { let i = 0; return xsAll.map((g) => {
        if (!xs.length || g < xs[0] || g > xs[xs.length - 1]) return null;
        while (i < xs.length - 2 && xs[i + 1] < g) i++;
        const w = xs.length > 1 ? xs[i + 1] - xs[i] : 0;
        return w > 0 ? ys[i] + (ys[i + 1] - ys[i]) * (g - xs[i]) / w : ys[i];
      }); };
      const lp = plot({ title: "Regression rate against oxidizer flux", id: "hybrid-plot-law-run", x: { label: "Oxidizer flux", unit: "kg/(m² s)", values: xsAll },
        y: { label: "Regression rate", unit: rr.unit }, height: 220, filename: "hybrid_law_and_run.csv",
        events: [{ x: lc.range_kg_m2s[0], label: "tested from" }, { x: lc.range_kg_m2s[1], label: "tested to" }],
        series: [{ label: `${lw.id} over its tested range`, values: onAxis(lc.gox_kg_m2s, rr.arrays[0]), role: "current" },
          { label: "This run", values: onAxis(run.map((q) => q[0]), rrun.arrays[0]) }] });
      R.plots.push(lp);
      const rc2 = v.regression.range_check || {};
      lawFig.body.replaceChildren(lp, h("p.small", { id: "hybrid-run-flux-span" }, `Run's flux: ${Number(rc2.gox_run_kg_m2s[0]).toPrecision(3)} to ${Number(rc2.gox_run_kg_m2s[1]).toPrecision(3)} kg/(m² s); `,
        `tested: ${rc2.range_kg_m2s[0]} to ${rc2.range_kg_m2s[1]}. `, h("strong", v.regression.badge)), h("p.small.muted", lw.source));
    }
  }

  function classCard(v) {
    const c = v.nominal.class;
    const cred = credOf("hybrid.regression.single_port");
    return infoCard("hybrid-class-card", "Motor class", [h("div.class-label.mono", { id: "hybrid-class-label" }, c.designation),
      factList([["Total impulse", v.nominal.total_impulse_Ns, "impulse"], ["Total impulse in vacuum", v.nominal.total_impulse_vac_Ns, "impulse"], ["Average thrust", v.nominal.average_thrust_N, "thrust"]])],
    cred ? verifyBadge(cred.badge, (a) => openCredibility(a, cred)) : null);
  }

  function peakCard(v) {
    const pk = v.peak_pc_instant;
    return infoCard("hybrid-peak-card", "Peak chamber pressure instant", [factList([["Time", pk.t_s, "time"], ["Chamber pressure", pk.pc_Pa, "pressure"], ["Thrust", pk.thrust_N, "thrust"],
      ["O/F", pk.of, "of"], [supplyLabel(v), pk.p_tank_Pa, "pressure"], ["Port diameter", pk.port_diameter_m, "length"], ["Oxidizer flux, kg/(m² s)", pk.gox_kg_m2s, "ratio"]])]);
  }

  function ofCard(v) {
    const o = v.of_shift;
    return infoCard("hybrid-of-shift", "O/F shift", [factList([["At ignition", o.start, "of"], ["At the end", o.end, "of"], ["Lowest", o.min, "of"], ["Highest", o.max, "of"],
      ["Average", o.average, "of"], ["At peak Pc", o.at_peak_pc, "of"]]), h("p.small.muted", o.note)]);
  }

  function eventsCard(v) {
    const evs = v.events || [];
    return infoCard("hybrid-events", "Events", evs.length ? h("ul.event-list", evs.map((e) => h("li", h("span", evText(e)), " at ", h("span", { dataset: { si: String(e.t_s) } }, `${Number(e.t_s).toFixed(3)} s`))))
      : h("p.small.muted", "No events during the burn."));
  }

  function proposalCard(v) {
    const z = v.sizing;
    if (!z) return null;
    const pr = z.proposal;
    const btn = h("button.btn.primary", { type: "button", id: "hybrid-apply-proposal" }, icon("check"), "Apply proposal");
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try { await api.post("/v1/hybrid/apply-proposal", {}); await refresh(); setLastAction("Sizing proposal applied (one undo step)"); ctx.go("Define"); }
      catch (e) { toastError("Could not apply the proposal", e); } finally { btn.disabled = false; }
    });
    const rows = [["Port diameter", pr.grain.port_diameter_m, "length"], ["Grain outer diameter", pr.grain.outer_diameter_m, "length"], ["Grain length", pr.grain.length_m, "length"],
      ["Throat diameter", pr.throat_diameter_m, "length"], ["Exit diameter", pr.exit_diameter_m, "length"], ["Expansion ratio", pr.eps, "ratio"]];
    if (pr.tank) rows.push(["Tank volume", pr.tank.volume_m3, "volume"], ["N2O mass", pr.tank.n2o_mass_kg, "mass"]);
    if (pr.injector) rows.push(["Injector area", pr.injector.area_m2, "area"]);
    return infoCard("hybrid-proposal-card", "Proposal", [factList(rows), h("p.small.muted", `${z.converged ? "Every target met within 0.3 %." : "Not every target met: see the table."} ${z.method}. Apply proposal takes it over as the simulated motor (one undo step).`), btn]);
  }

  function renderHazards(v) {
    const hz = v.hazards || { flags: [] };
    const raised = hz.flags.filter((f) => f.raised);
    // a flag without its input is "not checked", never a tick: no MEOP entered, or a storage temperature outside the N2O table
    const n2oTank = String((v.feed || {}).kind || "").startsWith("n2o"), noMeop = !(hz.limits || {}).meop_Pa;
    const unchecked = (f) => (f.raised ? "" : f.id === "HYB09-TANK-MEOP" && noMeop ? "no tank MEOP entered on the Define tab"
      : f.id === "HYB09-FILL-ULLAGE" && n2oTank && f.liquid_fraction_at_storage === null ? "the maximum storage temperature is outside the N2O property table" : "");
    hazHost.replaceChildren(h("section.mini-card.hazard-card", { "aria-label": "N2O hazard flags" },
      h("header.mini-head", h("h3", "N2O hazard flags (HYB-09)"), h("span.badge.warning", { id: "hybrid-hazard-label" }, hz.label || HAZARD_LABEL)),
      h("ul.flag-list", hz.flags.map((f) => h("li", { dataset: { flag: f.id, raised: String(f.raised), checked: String(!unchecked(f)) } }, icon(f.raised ? "triangle-exclamation-point" : unchecked(f) ? "circle-question-mark" : "check"),
        h("strong", ` ${f.id}: `), f.raised ? `${f.condition}; ${f.detail}` : unchecked(f) ? `not checked: ${unchecked(f)}` : `not raised (${f.condition})`))),
      h("p.small.muted", raised.length ? `${raised.length} flag(s) raised. These flags are ${HAZARD_LABEL}.` : `No flag raised. These flags are ${HAZARD_LABEL}.`)));
  }

  function renderTargets(v) {
    const z = v.sizing;
    if (!z) { targets.el.hidden = true; return; }
    targets.el.hidden = false;
    const lab = { average_thrust_N: ["Average thrust", "thrust"], burn_time_s: ["Burn time", "time"], pc_ignition_Pa: ["Pc at ignition", "pressure"], of_average: ["Average O/F", "of"] };
    Promise.all(Object.entries(lab).filter(([k]) => z.targets[k] !== null && z.targets[k] !== undefined || k === "of_average").map(async ([k, [label, kind]]) => {
      const asked = k === "of_average" ? z.of_target_used : z.targets[k];
      const [a, r] = await Promise.all([format({ value: asked, kind }), format({ value: z.achieved[k], kind })]);
      return { target: label, asked: a.text, result: r.text, deviation: z.rel[k] === null ? null : 100 * z.rel[k], note: k === "of_average" ? z.of_from : "" };
    })).then((rows) => targets.body.replaceChildren(dataTable({ id: "hybrid-targets-table", label: "Sizing targets against the simulated proposal", height: 180, filename: "hybrid_targets.csv",
      columns: [{ key: "target", label: "Target", width: 180 }, { key: "asked", label: "Asked", width: 140 }, { key: "result", label: "Result", width: 140 },
        { key: "deviation", label: "Deviation", unit: "%", numeric: true, sig: 3, width: 120 }, { key: "note", label: "Note", width: 260 }], rows }))).catch(() => {});
  }

  function renderWarnings(v) {
    const list = R.view.warnings || [];
    warnFig.body.replaceChildren(list.length ? h("ul.warn-list", list.map((w) => h("li", icon("triangle-exclamation-point"), w))) : h("p.small.muted", "No warnings from the solver."),
      h("button.btn.small", { type: "button", onclick: () => openDrawer("warnings", warningsPanel({ warnings: list.map((w) => ({ severity: "warning", what: w, why: "reported by the hybrid motor solver" })),
        methods: v.methods || [], leftOut: v.effects_left_out || [] })) }, icon("info"), "Warnings and basis"));
  }

  function renderTitle(v) {
    const st = project.status;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Hybrid motor: review"], ["State", STATE_TEXT[R.view ? R.view.status : "absent"] || "not started"],
      ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"], ["Thermo source", v ? v.source : "—"]]).firstChild);
  }

  function render() {
    const rv = R.view;
    bannerHost.replaceChildren();
    const stale = rv.status === "stale";
    if (stale) bannerHost.append(banner("warning", "Inputs changed since this result was computed. It is dimmed until you simulate again.",
      { action: "Why?", onAction: () => openDrawer("warnings", warningsPanel({ warnings: (rv.why || []).map((w) => ({ severity: "note", what: w, why: "stale graph" })) })) }));
    if (rv.error) bannerHost.append(banner("error", `${rv.error.message}${rv.error.fix ? `. Fix: ${rv.error.fix}` : ""}`));
    const v = rv.values;
    if (!v) {
      for (const k of Object.values(kpis)) k.update({ value: null, credibility: undefined, stale: false });
      srcHost.replaceChildren(); hazHost.replaceChildren(); cards.replaceChildren(); destroyPlots();
      injFig.el.hidden = true; targets.el.hidden = true; lawFig.body.replaceChildren(); warnFig.body.replaceChildren();
      curves.body.replaceChildren(emptyState({ iconName: "activity", text: `Thrust, pressures, O/F, regression rate and port diameter appear here after you ${S.inp && S.inp.mode === "sizing" ? "size" : "simulate"} the motor.`,
        action: "Open Define", onAction: () => ctx.go("Define") }));
      renderTitle(null);
      return;
    }
    const n = v.nominal;
    const vals = { total_impulse: n.total_impulse_Ns, average_thrust: n.average_thrust_N, burn_time: n.burn_time_s, pc_max: n.pc_max_Pa, isp: n.isp_s, of_average: n.of_average };
    const cs = calcs(v);
    const cred = credOf("hybrid.regression.single_port");
    for (const [k, card] of Object.entries(kpis)) {
      card.update({ value: vals[k], credibility: cred || undefined, stale });
      for (const key of Object.keys(kcalc[k])) delete kcalc[k][key];
      Object.assign(kcalc[k], cs[k]);
    }
    srcHost.replaceChildren(h("div.source-row", h("span.muted", "Sources"), cred ? verifyBadge(v.regression.badge, (a) => openCredibility(a, cred)) : null, h("span.source-text", v.source)));
    renderHazards(v);
    cards.replaceChildren(...[classCard(v), peakCard(v), ofCard(v), eventsCard(v), proposalCard(v)].filter(Boolean));
    renderCurves(v).catch((e) => curves.body.replaceChildren(banner("error", errText(e))));
    renderTargets(v);
    renderWarnings(v);
    renderTitle(v);
  }

  onUnits(() => { if (R.view && R.view.values && !sheet.hidden) render(); });

  return {
    dirty: true,
    async load() { R.view = S.review || (await api.get("/v1/hybrid/review")); render(); },
    onShow() {},
    onHide() {},
    get view() { return R.view; },
    get plots() { return R.plots; },
  };
}
