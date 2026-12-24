// Motor Library, Compare tab (MOT-03, UX-ML3 compare tray): up to 6 curves on one time base, drawn
// through the shared uPlot component, with the numbers of each motor beside it. The time base and
// the interpolation are the sidecar's (POST /v1/motors/compare).
import { h, icon } from "../dom.js";
import { plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { figure } from "./motor_library_browse.js";

export function compareTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Compare;
  const fig = figure("Thrust curves overlaid");
  const tableFig = figure("Numbers of each motor");
  sheet.append(fig.el, tableFig.el);
  const t = { dirty: true, plot: null, series: 0 };

  async function load() {
    if (t.plot && t.plot.destroy) t.plot.destroy();
    t.plot = null;
    t.series = 0;
    if (!S.tray.length) {
      fig.body.replaceChildren(emptyState({ iconName: "chart-line", text: "The compare tray is empty. Add up to 6 motors from Browse (Add to compare).",
        action: "Open Browse", onAction: () => ctx.go("Browse") }));
      tableFig.body.replaceChildren();
      return;
    }
    let c;
    try { c = await api.post("/v1/motors/compare", { keys: S.tray }); } catch (e) { fig.body.replaceChildren(banner("error", `The curves could not be read: ${e.message}`)); return; }
    t.series = c.series.length;
    t.plot = plot({ id: "ml-compare-plot", title: `Thrust: ${c.series.length} motor${c.series.length === 1 ? "" : "s"}`, x: { label: "Time", unit: "s", values: c.t_s },
      y: { label: "Thrust", unit: "N" }, series: c.series.map((s, k) => ({ label: s.label, values: s.thrust_N, role: k === 0 ? "current" : undefined })),
      height: 340, filename: "motor_compare.csv" });
    fig.body.replaceChildren(t.plot, h("div.btn-row", h("button.btn.small", { type: "button", id: "ml-tray-clear", onclick: () => { S.tray.splice(0); t.dirty = true; load(); ctx.select(S.selected); } },
      icon("x"), "Empty the tray")));
    tableFig.body.replaceChildren(dataTable({ id: "ml-compare-table", label: "Compared motors", height: 260, filename: "motor_compare_numbers.csv",
      columns: [{ key: "label", label: "Motor", width: 200 }, { key: "cls", label: "Class", width: 110 }, { key: "it", label: "Total impulse", unit: "N s", numeric: true, sig: 4 },
        { key: "avg", label: "Average thrust", unit: "N", numeric: true, sig: 4 }, { key: "peak", label: "Peak thrust", unit: "N", numeric: true, sig: 4 },
        { key: "tb", label: "Burn time", unit: "s", numeric: true, sig: 4 }],
      rows: c.series.map((s) => ({ label: s.designation, cls: s.stats.designation || s.stats.class || "", it: s.stats.total_impulse_Ns,
        avg: s.stats.average_thrust_N, peak: s.stats.peak_thrust_N, tb: s.stats.burn_time_s })) }));
  }

  return { get dirty() { return t.dirty; }, set dirty(v) { t.dirty = v; }, load, state: t };
}
