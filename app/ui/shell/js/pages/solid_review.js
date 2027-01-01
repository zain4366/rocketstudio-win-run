// Solid Motor, Review tab (UX-SM3): what the motor does, from GET /v1/solid/review (built by
// rocketstudio.solid.view from the solver's result). KPI row with credibility badges (motor
// results are ESTIMATE as a whole in v0.1), thermo source, the motor class card, the
// peak-pressure card, thrust and chamber pressure against time (linked cursors, event markers,
// hot and cold grain), targets table in sizing mode, items not checked at source, warnings. T21a: the
// core Mach card (SOL-15) and, for a motor whose segments burn different propellants, each segment's
// share of the mass, impulse, pressure, thrust and Kn (UX-SM8, SOL-14). T32a: the igniter card (SOL-16, solid_igniter.js).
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
import { coreMachCard } from "./solid_portflow.js";
import { igniterCard } from "./solid_igniter.js";
import { figureFrame, titleBlock, sourceRow, notCheckedBadge, factList, seriesInUnit, errText } from "./sheet.js";

const SYNC = "solid-review";

export function reviewTab(ctx) {
  const { S, sheets } = ctx;
  const R = { view: null, plots: [], seq: 0, segPlots: [], segSeq: 0 };
  const sheet = sheets.Review;

  const bannerHost = h("div.sheet-banner");
  const kpiDefs = [["total_impulse", "Total impulse", "impulse"], ["average_thrust", "Average thrust", "thrust"], ["burn_time", "Burn time", "time"],
    ["pc_max", "Peak chamber pressure", "pressure"], ["isp", "Specific impulse", "isp"], ["propellant_mass", "Propellant mass", "mass"]];
  const kpis = Object.fromEntries(kpiDefs.map(([k, label, kind]) => [k, kpi({ label, value: null, kind, id: `solid-kpi-${k}` })]));
  const kpiRow = h("div.kpi-row.sheet-kpis.kpis-3", Object.values(kpis));
  const srcHost = h("div.source-host");
  const unverHost = h("div.unverified-host", { id: "solid-unverified" });
  const cards = h("div.sheet-cards");
  const curves = figureFrame("Thrust and chamber pressure against time", null, "solid-curves");
  const bySeg = figureFrame("Share of each segment", null, "solid-by-segment");
  const targets = figureFrame("Targets and result", null, "solid-targets");
  const igniter = igniterCard();
  const warnFig = figureFrame("Warnings and notes", null, "solid-warnings");
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheet.append(bannerHost, kpiRow, srcHost, unverHost, cards, curves.el, bySeg.el, targets.el, igniter.el, warnFig.el, title);

  const credOf = (v) => (v.credibility || [])[0] || null;

  function infoCard(id, heading, body, tools = null) {
    return h("section.mini-card", { id, "aria-label": heading }, h("header.mini-head", h("h3", heading), tools), body);
  }

  function classCard(v) {
    const c = v.class;
    const cred = credOf(v);
    const label = h("div.class-label.mono", { id: "solid-class-label" }, c.designation);
    return infoCard("solid-class-card", "Motor class", [label,
      factList([["Total impulse", c.total_impulse_Ns, "impulse"], ["Average thrust", c.average_thrust_N, "thrust"]]),
      h("p.small.muted", c.note)],
    cred ? verifyBadge(cred.badge, (a) => openCredibility(a, cred)) : null);
  }

  function peakCard(v) {
    const pk = v.peak;
    return infoCard("solid-peak-card", "Peak chamber pressure", [
      h("div.class-label.mono", { id: "solid-peak-value" }, h("span", { dataset: { si: String(pk.pc_Pa) } }, "…")),
      factList([["At time", pk.t_s, "time"], ["Burn rate there", pk.burn_rate_m_s, "speed"], ["Kn there", pk.kn, "kn"], ["Thrust there", pk.thrust_N, "thrust"],
        ["Kn at ignition", pk.kn_initial, "kn"], ["Highest Kn", pk.kn_max, "kn"], ["Port-to-throat area, start", pk.port_to_throat_initial, "ratio"],
        ["Highest port mass flux, kg/(m² s)", pk.mass_flux_max_kg_m2s, "ratio"]]),
      h("p.small.muted", "A port-to-throat ratio near 1 means the port chokes: see the erosive screening.")]);
  }

  function temperatureCard(v) {
    const t = v.temperature;
    if (!t) return null;
    return infoCard("solid-temperature-card", "Grain temperature", [
      factList([["Nominal", t.T_nominal_K, "temperature"], ["Offset for hot and cold", t.delta_K, "temperature_delta"],
        ["Peak pressure, hot", t.peak_pc_Pa.hot, "pressure"], ["Peak pressure, nominal", t.peak_pc_Pa.nominal, "pressure"], ["Peak pressure, cold", t.peak_pc_Pa.cold, "pressure"]]),
      h("p.small.muted", `${t.sigma_p_per_K === null || t.sigma_p_per_K === undefined ? "No temperature sensitivity of the burn rate is given" : `Temperature sensitivity of burn rate ${+Number(t.sigma_p_per_K).toPrecision(4)} 1/K${t.sigma_p_source ? ` (${t.sigma_p_source})` : ""}`}. The case check uses the ${t.case_check_uses} run.`)]);
  }

  function screeningCard(v) {
    const rows = [];
    const er = v.erosive;
    if (er) rows.push(h("p.small", h("strong", "Erosive burning (screening): "), er.status === "screened"
      ? `highest ratio ${er.max_ratio === null ? "—" : Number(er.max_ratio).toPrecision(3)}; chamber pressure is not corrected for it.`
      : `not screened: ${er.reason || er.status}.`));
    const sep = v.separation;
    if (sep) rows.push(h("p.small", { id: "solid-separation-note" }, h("strong", "Flow separation (Summerfield screening): "),
      sep.flag ? `likely: exit pressure falls to ${Number(sep.pe_over_pa_min).toPrecision(3)} of ambient, below ${sep.criterion_pe_over_pa}.`
        : `not flagged (exit pressure stays above ${sep.criterion_pe_over_pa} of ambient).`,
      " ", h("a.link", { href: "#/nozzle" }, "Nozzle page")));
    const cs = v.case;
    if (cs) rows.push(h("p.small", h("strong", "Case: "), cs.summary || (cs.sf_burst !== undefined ? `burst safety factor ${Number(cs.sf_burst).toPrecision(3)}` : "checked")));
    if (!rows.length) return null;
    return infoCard("solid-screening-card", "Screening", rows, h("span.badge.neutral", "ESTIMATE"));
  }

  function proposalCard(v) {
    const pr = v.proposal;
    if (!pr) return null;
    const btn = h("button.btn.primary", { type: "button", id: "solid-apply-proposal" }, icon("check"), "Use as grain definition");
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try { await api.post("/v1/solid/apply-proposal", {}); await refresh(); setLastAction("Sizing proposal taken over as the grain definition"); ctx.go("Define"); }
      catch (e) { toastError("Could not use the proposal", e); } finally { btn.disabled = false; }
    });
    return infoCard("solid-proposal-card", "Proposal", [
      factList([["Grain", pr.grain_type], ["Segments", String(pr.segments)], ["Segment length", pr.segment_length_m, "length"], ["Core diameter", pr.core_diameter_m, "length"],
        ["Throat diameter", pr.throat_diameter_m, "length"], ["Exit diameter", pr.exit_diameter_m, "length"]]),
      h("p.small.muted", `${pr.all_met ? "All targets met." : "Not all targets met: see the table."} ${pr.method || ""}`), btn]);
  }

  function destroyPlots() { for (const p of R.plots) { try { p.destroy(); } catch (_) { /* gone */ } } R.plots = []; }

  async function renderCurves(v) {
    const seq = ++R.seq;
    destroyPlots();
    const c = v.curves;
    const hot = c.hot && c.hot.on_nominal_t, cold = c.cold && c.cold.on_nominal_t;
    const T = await seriesInUnit([c.t_s, v.events.map((e) => e.t_s)], "time");
    const F = await seriesInUnit([c.thrust_amb_N, c.thrust_vac_N, hot ? hot.thrust_amb_N : [], cold ? cold.thrust_amb_N : []], "thrust");
    const P = await seriesInUnit([c.pc_Pa, hot ? hot.pc_Pa : [], cold ? cold.pc_Pa : []], "pressure");
    if (seq !== R.seq) return;
    const events = v.events.map((e, i) => ({ x: T.arrays[1][i], label: e.label }));
    // same series order as the pressure plot, so hot and cold keep their colours across both
    const fs = [{ label: "Thrust at ambient", values: F.arrays[0], role: "current" }];
    if (hot) fs.push({ label: `Hot grain (${c.hot.grain_temperature_K} K)`, values: F.arrays[2] });
    if (cold) fs.push({ label: `Cold grain (${c.cold.grain_temperature_K} K)`, values: F.arrays[3] });
    fs.push({ label: "Thrust in vacuum", values: F.arrays[1] });
    const ps = [{ label: "Chamber pressure", values: P.arrays[0], role: "current" }];
    if (hot) ps.push({ label: `Hot grain (${c.hot.grain_temperature_K} K)`, values: P.arrays[1] });
    if (cold) ps.push({ label: `Cold grain (${c.cold.grain_temperature_K} K)`, values: P.arrays[2] });
    const thrust = plot({ title: "Thrust", id: "solid-plot-thrust", x: { label: "Time", unit: T.unit, values: T.arrays[0] }, y: { label: "Thrust", unit: F.unit },
      series: fs, height: 240, syncKey: SYNC, events, filename: "motor_thrust.csv" });
    const pc = plot({ title: "Chamber pressure", id: "solid-plot-pc", x: { label: "Time", unit: T.unit, values: T.arrays[0] }, y: { label: "Chamber pressure", unit: P.unit },
      series: ps, height: 240, syncKey: SYNC, events, filename: "motor_pressure.csv" });
    R.plots = [thrust, pc];
    const tail = [c.cold, c.hot].filter((x) => x && x.on_nominal_t && x.on_nominal_t.beyond_end);
    curves.body.replaceChildren(thrust, pc, h("p.small.muted", "The two plots share their cursor and zoom (drag across one to zoom both). Markers: end of ignition, peak pressure, web burnout.",
      tail.length ? ` The ${tail.map((x) => `${x.grain_temperature_K} K`).join(" and ")} run burns past the end of this axis; its full curve is in the CSV export.` : ""));
  }

  function destroySegmentPlots() { for (const p of R.segPlots) { try { p.destroy(); } catch (_) { /* gone */ } } R.segPlots = []; }

  /** UX-SM8: where the pressure, thrust and Kn of a motor of several propellants come from. Every number is the engine's. */
  async function renderSegments(v) {
    const seq = ++R.segSeq;
    const b = v.by_segment;
    destroySegmentPlots();
    bySeg.el.hidden = !(b && b.mixed);
    if (bySeg.el.hidden) { bySeg.body.replaceChildren(); return; }
    const text = async (x, kind) => (x === null || x === undefined ? "—" : (await format({ value: x, kind })).text);
    const rows = await Promise.all(b.segments.map(async (s) => ({ segment: String(s.segment), propellant: s.propellant, mass: await text(s.propellant_mass_kg, "mass"), mass_pct: 100 * s.mass_fraction,
      impulse: await text(s.total_impulse_Ns, "impulse"), impulse_pct: 100 * s.impulse_fraction, burnout: await text(s.t_burnout_s, "time"), kn0: s.kn_initial, kn: s.kn_max, mach: s.core_mach_max })));
    const T = await seriesInUnit([b.curves.t_s], "time");
    const P = await seriesInUnit(b.curves.pc_Pa, "pressure");
    if (seq !== R.segSeq) return;
    const x = { label: "Time", unit: T.unit, values: T.arrays[0] };
    const name = (s) => `Segment ${s.segment} (${s.propellant})`;
    const pc = plot({ title: "Share of the chamber pressure", id: "solid-plot-seg-pc", x, y: { label: "Chamber pressure", unit: P.unit }, series: b.segments.map((s, i) => ({ label: name(s), values: P.arrays[i] })),
      height: 220, syncKey: SYNC, filename: "motor_pressure_by_segment.csv" });
    const kn = plot({ title: "Kn of each segment", id: "solid-plot-seg-kn", x, y: { label: "Kn", unit: "" }, series: b.segments.map((s, i) => ({ label: name(s), values: b.curves.kn[i] })),
      height: 220, syncKey: SYNC, filename: "motor_kn_by_segment.csv" });
    R.segPlots = [pc, kn];
    bySeg.body.replaceChildren(dataTable({ id: "solid-segments-table", label: "Share of each segment in the motor", height: Math.min(360, 96 + 32 * rows.length), filename: "motor_by_segment.csv",
      columns: [{ key: "segment", label: "Segment", width: 110 }, { key: "propellant", label: "Propellant", width: 170 }, { key: "mass", label: "Propellant mass", width: 150 },
        { key: "mass_pct", label: "Of the mass", unit: "%", numeric: true, sig: 3, width: 150 }, { key: "impulse", label: "Total impulse", width: 140 }, { key: "impulse_pct", label: "Of the impulse", unit: "%", numeric: true, sig: 3, width: 160 },
        { key: "burnout", label: "Burns out at", width: 130 }, { key: "kn0", label: "Kn at ignition", numeric: true, sig: 4, width: 150 }, { key: "kn", label: "Highest Kn", numeric: true, sig: 4, width: 140 },
        { key: "mach", label: "Core Mach", numeric: true, sig: 3, width: 130 }], rows }),
    pc, kn, h("p.small.muted", b.method), b.mixture ? h("p.small.muted", b.mixture) : "");
  }

  function renderTargets(v) {
    if (!v.targets) { targets.el.hidden = true; return; }
    targets.el.hidden = false;
    const STATE = { met: "met", close: "close (within 10 %)", missed: "missed" };
    Promise.all(v.targets.map(async (t) => {
      const [a, r] = await Promise.all([format({ value: t.asked, kind: t.quantity }), format({ value: t.result, kind: t.quantity })]);
      return { target: t.label, asked: a.text, result: r.text, deviation: 100 * t.deviation, state: STATE[t.state] || t.state, note: t.note || "" };
    })).then((rows) => {
      targets.body.replaceChildren(dataTable({ id: "solid-targets-table", label: "Sizing targets against the simulated result", height: 200, filename: "motor_targets.csv",
        columns: [{ key: "target", label: "Target", width: 210 }, { key: "asked", label: "Asked", width: 150 }, { key: "result", label: "Result", width: 150 },
          { key: "deviation", label: "Deviation", unit: "%", numeric: true, sig: 3, width: 130 }, { key: "state", label: "State", width: 170 }, { key: "note", label: "Note", width: 360 }], rows }));
    }).catch(() => {});
  }

  function renderWarnings(v) {
    const list = (v.warnings || []).concat(v.notes || []);
    warnFig.body.replaceChildren(list.length
      ? h("ul.warn-list", list.map((w) => h("li", icon("triangle-exclamation-point"), w)))
      : h("p.small.muted", "No warnings from the solver."),
    h("button.btn.small", { type: "button", onclick: () => openDrawer("warnings", warningsPanel({ warnings: list.map((w) => ({ severity: "warning", what: w, why: "reported by the solid motor solver" })),
      methods: ["Quasi-steady 0-D chamber, burn rate a p^n by pressure range", "Ideal nozzle with the divergence factor and the entered efficiency"],
      leftOut: ["the core Mach number is one-dimensional; the Port flow tab can work out the flow itself", "erosive burning correction (screening only)", "nozzle erosion"] })) }, icon("info"), "Warnings and basis"));
  }

  function renderTitle(v) {
    const st = project.status;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Solid motor: review"], ["State", STATE_TEXT[v ? v.status : "absent"] || "not started"],
      ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"],
      ["Thermo source", v && v.thermo_source ? v.thermo_source : "—"], ["Credibility", v && v.badge ? v.badge : "—"]]).firstChild);
  }

  function render(v) {
    bannerHost.replaceChildren();
    const stale = v.status === "stale";
    if (stale) bannerHost.append(banner("warning", "Inputs changed since this result was computed. It is dimmed until you simulate again.",
      { action: "Why?", onAction: () => openDrawer("warnings", warningsPanel({ warnings: (v.why_stale || []).map((w) => ({ severity: "note", what: w, why: "stale graph" })) })) }));
    if (v.error) bannerHost.append(banner("error", `${v.error.message}${v.error.why ? ` (${v.error.why})` : ""}${v.error.fix ? `. Fix: ${v.error.fix}` : ""}`));
    if (!v.kpis.length) {
      for (const k of Object.values(kpis)) k.update({ value: null, credibility: undefined, stale: false });
      srcHost.replaceChildren(); unverHost.replaceChildren(); cards.replaceChildren();
      destroyPlots();
      destroySegmentPlots();
      bySeg.el.hidden = true;
      curves.body.replaceChildren(emptyState({ iconName: "activity", text: `Thrust and chamber pressure appear here after you ${S.inp && S.inp.mode === "sizing" ? "size" : "simulate"} the motor.`,
        action: "Open Define", onAction: () => ctx.go("Define") }));
      targets.el.hidden = true;
      warnFig.body.replaceChildren();
      renderTitle(v);
      return;
    }
    const cred = credOf(v);
    for (const item of v.kpis) if (kpis[item.id]) kpis[item.id].update({ value: item.value, credibility: cred || undefined, stale });
    srcHost.replaceChildren(sourceRow("Thermo source", v.thermo_source, v.badge, cred, v.source_kind),
      v.thermo_note ? h("p.small.muted", v.thermo_note) : "");
    unverHost.replaceChildren(...(v.unverified || []).map(notCheckedBadge));
    cards.replaceChildren(...[classCard(v), peakCard(v), proposalCard(v), temperatureCard(v), coreMachCard(v.core_mach, { id: "solid-core-mach-card", open: () => ctx.go("Port flow") }), screeningCard(v)].filter(Boolean));
    const pkEl = cards.querySelector("#solid-peak-value span");
    if (pkEl) format({ value: v.peak.pc_Pa, kind: "pressure" }).then((r) => { pkEl.textContent = r.text; }).catch(() => {});
    renderCurves(v).catch((e) => curves.body.replaceChildren(banner("error", errText(e))));
    renderSegments(v).catch((e) => bySeg.body.replaceChildren(banner("error", errText(e))));
    renderTargets(v);
    renderWarnings(v);
    renderTitle(v);
  }

  onUnits(() => { if (!R.view || !R.view.kpis.length) return; if (sheet.hidden) R.redraw = true; else { render(R.view); igniter.redraw(); } });

  return {
    igniter,
    dirty: true,
    async load() {
      R.view = (S.reviewP && (await S.reviewP)) || (await api.get("/v1/solid/review"));
      S.warnings = R.view.warnings || [];
      R.redraw = false;
      render(R.view);
      await igniter.load();
    },
    onShow() { if (R.redraw) { R.redraw = false; render(R.view); igniter.redraw(); } },             // the units changed while another tab was open
    onHide() {},
    get view() { return R.view; },
  };
}
