// Flowfield Studio, Drag table tab (T29; UX-CF6, CFD-04, CFD-08, AER-04): the body's pressure drag at every Mach number of the last sweep beside the drag build-up's own, part by part, as a file, and
// "Send to Aerodynamics". Every number is the engine's (cfd_host/sweep.py table); which curve the flight uses is chosen on the Aerodynamics page.
import { h, icon } from "../dom.js";
import { emptyState } from "../components/feedback.js";
import { closePlots, plot } from "../components/plot.js";
import { banner } from "../components/toast.js";
import { verdictBadge } from "../cfd/quantities.js";
import { figureFrame } from "./sheet.js";

/** A drag coefficient to four decimals, as drag tables print it; the file has every digit. */
const coefficient = (x) => (x === null || x === undefined ? "—" : (Math.round(x * 1e4) / 1e4 + 0).toFixed(4));

/** The verdict in a table's cell: its two good ends in one word, the whole of it when the pointer rests on it. */
const state = (r) => { const b = verdictBadge(r); if (r.verdict === "floor") { b.title = b.textContent; b.lastChild.textContent = "Converged"; } return b; };

/** sheet: the tab's element; ctx: {page(), live(), saveButton, send(), openField(), chooseSweep()}. Returns {render}. */
export function dragTableSheet(sheet, ctx) {
  const tableFig = figureFrame("Drag against Mach number", null, "cfd-drag-figure"), plotFig = figureFrame("Drag coefficient", null, "cfd-drag-plot-figure"), partFig = figureFrame("Pressure drag by part", null, "cfd-drag-parts-figure");
  const empty = h("div"), top = h("div.sheet-banner"), S = { mach: null };
  sheet.append(empty, top, tableFig.el, plotFig.el, partFig.el);

  function parts(v) {
    const rows = v.sweep, r = rows.find((x) => x.mach === S.mach) || rows.find((x) => x.mach === v.case.mach) || rows[0];
    const sel = h("select.text-field", { id: "cfd-part-mach" }, rows.map((x) => h("option", { value: String(x.mach), selected: x === r || null }, `Mach ${x.mach}`)));
    sel.addEventListener("change", () => { S.mach = +sel.value; parts(v); document.getElementById("cfd-part-mach").focus(); });
    const shown = r.parts.filter((p) => !p.step);
    partFig.body.replaceChildren(h("div.field.ff-pick", h("label.field-label", { for: "cfd-part-mach" }, "At"), sel),
      h("div.ff-scroll", h("table.lq-table", { id: "cfd-parts", "aria-label": "Pressure drag by part" }, h("thead", h("tr", h("th", { scope: "col" }, "Part"), h("th.right", { scope: "col" }, "Pressure drag coefficient"))),
        h("tbody", shown.map((p) => h("tr", { dataset: { part: p.id } }, h("th", { scope: "row" }, p.name), h("td.right.mono", coefficient(p.cd)))), h("tr", { dataset: { part: "sum" } }, h("th", { scope: "row" }, "Sum"), h("td.right.mono", coefficient(r.cd)))))),
      h("p.small.muted", "On the rocket's reference area. A tube has no pressure drag of its own; a boattail can push forwards where the flow turns back to the axis."));
  }

  function render() {
    const page = ctx.page(), v = page && page.results, has = v && v.sweep && !ctx.live(), t = page && page.drag_table;
    for (const f of [tableFig, plotFig, partFig]) f.el.hidden = !has;
    top.replaceChildren();
    closePlots(plotFig.body);
    empty.replaceChildren(...(has ? [] : [emptyState({ iconName: "chart-line", text: ctx.live() ? "The drag table is here when the run has ended." : "A sweep over Mach numbers round the outside of the rocket gives the drag of its body, as a table for Aerodynamics.",
      action: ctx.live() ? "Open Field" : "Choose the outside of the rocket", onAction: ctx.live() ? ctx.openField : ctx.chooseSweep })]));
    if (!has) return;
    if (page.status === "stale") top.append(banner("warning", "Inputs or the rocket changed since this table was worked out. It shows the old one until you start again."));
    const rows = v.sweep, cell = (x) => h("td.right.mono", coefficient(x));
    const send = h("button.btn.primary", { type: "button", id: "cfd-send", disabled: !t.can || t.sent || null, title: t.can ? null : t.why, onclick: ctx.send }, icon("send"), "Send to Aerodynamics");
    tableFig.body.replaceChildren(h("div.ff-scroll", h("table.lq-table.wraps", { id: "cfd-drag-table", "aria-label": "Drag against Mach number" },
      h("thead", h("tr", ["Mach", "Body pressure, this flow", "Body pressure, build-up", "Whole rocket with this flow", "Whole rocket, build-up", "State"].map((x, k) => h(k && k < 5 ? "th.right" : "th", { scope: "col" }, x)))),
      h("tbody", rows.map((r) => h("tr", { dataset: { mach: String(r.mach) } }, h("th.mono", { scope: "row" }, String(r.mach)), cell(r.cd), cell(r.build_up_body_pressure), cell(r.total), cell(r.build_up_total), h("td", state(r))))))),
    h("p.small.muted", "Drag coefficients on the rocket's reference area, motor off. Whole rocket with this flow: the drag build-up with the pressure drag of the body from this flow; friction, base, fins and add-ons stay the build-up's."),
    h("div.btn-row", send, ctx.saveButton("Drag table (CSV)", "cfd-save-table", ctx.save)),
    h("p.small", { id: "cfd-send-state", "aria-live": "polite", dataset: { sent: String(t.sent), used: String(t.used) } }, ...(!t.can ? [`${t.why.charAt(0).toUpperCase()}${t.why.slice(1)}.`] : t.used ? ["This table is in Aerodynamics, and the flight uses it. ", link()] : t.sent ? ["This table is in Aerodynamics. The flight does not use it yet: choose CFD as the source of the drag coefficient there. ", link()]
      : [`${t.machs.length} of ${rows.length} Mach numbers settled and will be sent. The flight changes only when you choose CFD there.`])));
    const x = { label: "Mach number", unit: "", values: rows.map((r) => r.mach) };
    plotFig.body.replaceChildren(plot({ title: "Drag coefficient of the rocket, motor off", id: "cfd-drag-plot", x, y: { label: "Drag coefficient", unit: "", include: [0] }, series: [{ label: "Whole rocket with this flow", values: rows.map((r) => r.total), role: "current" }, { label: "Whole rocket, build-up", values: rows.map((r) => r.build_up_total) },
      { label: "Body pressure, this flow", values: rows.map((r) => r.cd) }, { label: "Body pressure, build-up", values: rows.map((r) => r.build_up_body_pressure) }], height: 300, filename: "drag_table.csv" }));
    parts(v);
  }
  const link = () => h("a", { href: "#/aero" }, "Open Aerodynamics");
  return { render };
}
