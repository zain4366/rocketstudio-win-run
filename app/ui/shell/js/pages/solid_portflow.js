// Solid Motor, Port flow tab (UX-SM9, T21a, SOL-15): the core Mach number, the port-to-throat ratio and the mass flux at the aft end of every
// segment against time, from GET /v1/solid/port-flow (rocketstudio.solid.bore, stored with the result), and the guidance alert on the core Mach
// number with the project's own limits (Settings > Safety checks). A changed limit is applied when the page is read: the result stays as it is.
// Below them the flow inside the port itself, worked out on the graphics card (UX-SM5, T29; cfd/portview.js). Also here: coreMachCard, which the Review tab shows.
import { h, icon } from "../dom.js";
import { plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { format, onUnits } from "../format.js";
import { project, STATE_TEXT } from "../project.js";
import { prefs } from "../prefs.js";
import { createPortView } from "../cfd/portview.js";
import { figureFrame, titleBlock, sourceRow, seriesInUnit, errText } from "./sheet.js";

const SYNC = "solid-port-flow";
const MOST_CURVES = 8;                                  // the plot palette has eight distinct lines; the table always has every segment
const LEVEL = { none: ["below the limits", "circle-check", "success"], caution: ["caution", "triangle-exclamation-point", "warning"],
  strong: ["strong warning", "circle-x", "danger"], off: ["check switched off", "info", "neutral"], na: ["not available", "circle-question-mark", "neutral"] };

const sentence = (t) => (t ? `${t[0].toUpperCase()}${t.slice(1).replace(/\.$/, "")}.` : "");

export const isRaised = (a) => !!a && (a.level === "caution" || a.level === "strong");

function levelBadge(level) {
  const [text, ic, tone] = LEVEL[level] || LEVEL.na;
  return h(`span.badge.${tone}`, { dataset: { level } }, icon(ic), h("span", text));
}

function limitButton(id) {
  return h("button.btn.small", { type: "button", id, onclick: () => {
    sessionStorage.setItem("rs-settings-section", "Safety checks");
    sessionStorage.setItem("rs-settings-focus", "core_mach");
    location.hash = "#/settings";
  } }, icon("settings"), "Edit the limits");
}

/** The alert as a card: the number, its verdict, what to do, whose guidance it is. `open`: how to reach the Port flow tab (Review only). */
export function coreMachCard(a, { id, open = null } = {}) {
  if (!a) return null;
  const has = a.mach !== null && a.mach !== undefined;
  return h("section.mini-card.core-mach-card", { id, "aria-label": "Core Mach number", dataset: { level: a.level } },
    h("header.mini-head", h("h3", "Core Mach number"), levelBadge(a.level)),
    has ? h("div.class-label.mono", { dataset: { role: "core-mach" } }, a.mach.toFixed(2)) : null,
    h("p.small", { dataset: { role: "core-mach-text" } }, a.text),
    a.fix ? h("p.small", h("strong", "What helps: "), `${a.fix}.`) : null,
    a.reason === "no_port" ? null : h("p.small.muted", { dataset: { role: "limits" } }, a.enabled ? `Limits: caution above ${a.limits.warn_above}, strong warning above ${a.limits.strong_above}. ${sentence(a.guidance)}` : sentence(a.guidance)),
    h("p.small.muted.prop-source", h("strong", "Source: "), sentence(a.source)),
    h("div.btn-row", open ? h("button.btn.small", { type: "button", id: `${id}-open`, onclick: open }, icon("wind"), "Open Port flow") : null, limitButton(`${id}-limits`)));
}

export function portFlowTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets["Port flow"];
  const F = { view: null, plots: [], seq: 0 };
  const bannerHost = h("div.sheet-banner");
  const srcHost = h("div.source-host");
  const cards = h("div.sheet-cards");
  const curves = figureFrame("Flow at the aft end of each segment against time", null, "solid-portflow-curves");
  const table = figureFrame("Highest values by segment", null, "solid-portflow-segments");
  const note = h("div.sheet-note");
  const title = h("table.title-block", { "aria-label": "Title block" });
  const port = createPortView({ visible: () => !sheet.hidden && sheet.isConnected && !!sheet.offsetParent });
  sheet.append(bannerHost, srcHost, cards, port.el, curves.el, table.el, note, title);

  function destroyPlots() { for (const p of F.plots) { try { p.destroy(); } catch (_) { /* gone */ } } F.plots = []; }

  const nameOf = (s) => `Segment ${s.segment}${new Set(F.view.segments.map((x) => x.propellant)).size > 1 ? ` (${s.propellant})` : ""}`;

  async function renderCurves(v) {
    const seq = ++F.seq;
    destroyPlots();
    const flowing = v.segments.map((s, i) => ({ s, i })).filter(({ s }) => s.core);
    // with more segments than lines the ones with the fastest flow are drawn
    const drawn = flowing.slice().sort((a, b) => b.s.core.mach_max - a.s.core.mach_max).slice(0, MOST_CURVES).sort((a, b) => a.i - b.i);
    const T = await seriesInUnit([v.curves.t_s, [v.t_ignition_s, v.t_web_burnout_s]], "time");
    if (seq !== F.seq) return;
    const x = { label: "Time", unit: T.unit, values: T.arrays[0] };
    const events = [{ x: T.arrays[1][0], label: "Ignition ends" }, { x: T.arrays[1][1], label: "Web burnout, tail-off starts" }];
    const lines = (key) => drawn.map(({ s, i }) => ({ label: nameOf(s), values: v.curves[key][i] }));
    const a = v.alert, lim = a.enabled ? [a.limits.warn_above, a.limits.strong_above] : [];
    const targets = lim.length ? [{ y: lim[0], label: `caution above ${lim[0]}` }, { y: lim[1], label: `strong warning above ${lim[1]}` }] : [];
    const mach = plot({ title: "Core Mach number", id: "solid-plot-core-mach", x, y: { label: "Core Mach number", unit: "", include: lim.length ? [0, 1.2 * lim[1]] : [0] }, series: lines("core_mach"),
      height: 260, syncKey: SYNC, events, targets, filename: "motor_core_mach.csv" });
    const ratio = plot({ title: "Port area over throat area", id: "solid-plot-port-ratio", x, y: { label: "Port-to-throat ratio", unit: "" }, series: lines("port_to_throat"),
      height: 200, syncKey: SYNC, events, filename: "motor_port_to_throat.csv" });
    const flux = plot({ title: "Mass flux in the port", id: "solid-plot-mass-flux", x, y: { label: "Mass flux", unit: "kg/(m² s)" }, series: lines("mass_flux_kg_m2s"),
      height: 200, syncKey: SYNC, events, filename: "motor_mass_flux.csv" });
    F.plots = [mach, ratio, flux];
    curves.body.replaceChildren(mach, ratio, flux, h("p.small.muted", "Drawn from the end of ignition to web burnout; before and after, the flow in the port is not steady. The plots share their cursor and zoom.",
      drawn.length < flowing.length ? ` The ${MOST_CURVES} segments with the highest core Mach number are drawn; the table has all ${flowing.length}.` : ""));
  }

  async function renderTable(v) {
    const text = async (x, kind) => (x === null || x === undefined ? "—" : (await format({ value: x, kind })).text);
    const rows = await Promise.all(v.segments.map(async (s) => {
      const c = s.core;
      const spans = await Promise.all((s.above || []).map(async ([a, b]) => `${await text(a, "time")} to ${await text(b, "time")}`));
      return { segment: String(s.segment), propellant: s.propellant, mach: c ? c.mach_max : null, at: await text(c && c.t_s, "time"), ratio: c ? c.port_to_throat : null, flux: c ? c.mass_flux_kg_m2s : null,
        level: c ? (LEVEL[s.level] || LEVEL.na)[0] : "no port", above: spans.join(", ") || "—" };
    }));
    if (F.view !== v) return;
    table.body.replaceChildren(dataTable({ id: "solid-portflow-table", label: "Highest core Mach number of every segment", height: 420, fit: true, filename: "motor_port_flow.csv",
      columns: [{ key: "segment", label: "Segment", width: 100 }, { key: "propellant", label: "Propellant", width: 120 }, { key: "mach", label: "Core Mach", numeric: true, sig: 3, width: 100 },
        { key: "level", label: "Level", width: 110 }, { key: "at", label: "At time", width: 100 }, { key: "ratio", label: "Port-to-throat there", numeric: true, sig: 3, width: 130 },
        { key: "flux", label: "Mass flux there", unit: "kg/(m² s)", numeric: true, sig: 3, width: 130 }, { key: "above", label: "Above the caution level", width: 150 }], rows }));
  }

  function renderTitle(v) {
    const st = project.status;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Solid motor: port flow"], ["State", STATE_TEXT[v.solved ? v.status : "absent"] || "not started"],
      ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"], ["Credibility", v.badge || "—"]]).firstChild);
  }

  function render() {
    const v = F.view;
    destroyPlots();
    bannerHost.replaceChildren();
    if (v.stale) bannerHost.append(banner("warning", "Inputs changed since this result was computed. It is dimmed until you simulate again."));
    renderTitle(v);
    const flows = v.solved && v.segments.some((s) => s.core);
    curves.el.hidden = table.el.hidden = !flows;
    note.replaceChildren(h("p.small.muted", sentence(v.method)));
    srcHost.replaceChildren(v.solved ? sourceRow("Thermo source", v.thermo_source, v.badge, null) : "");
    if (!v.solved) {
      cards.replaceChildren(emptyState({ iconName: "wind", text: `The core Mach number, the port-to-throat ratio and the mass flux of every segment appear here after you ${S.inp && S.inp.mode === "sizing" ? "size" : "simulate"} the motor.`,
        action: "Open Define", onAction: () => ctx.go("Define") }));
      return;
    }
    cards.replaceChildren(coreMachCard(v.alert, { id: "solid-portflow-alert" }));
    if (!flows) return;
    renderCurves(v).catch((e) => curves.body.replaceChildren(banner("error", errText(e))));
    renderTable(v).catch((e) => table.body.replaceChildren(banner("error", errText(e))));
  }

  onUnits(() => { port.redraw(); if (!F.view || !F.view.solved) return; if (sheet.hidden) F.redraw = true; else render(); });

  return {
    dirty: true,
    async load() { F.view = await api.get("/v1/solid/port-flow"); F.redraw = false; render(); await port.load(); },
    onShow() { if (F.redraw) { F.redraw = false; render(); } port.show(true); },                    // the units changed while another tab was open
    onHide() { port.show(false); },
    port,
    get view() { return F.view; },
  };
}
