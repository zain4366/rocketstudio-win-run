// Solid Motor, Drawings tab (UX-SM6): the motor section and the port cross-sections as the DXF
// files will hold them (GET /v1/solid/drawings: entity lists built by rocketstudio.solid.export,
// own minimal DXF writer, ADR-009), each with a title block; export to DXF, and the motor files
// (.eng, .rse, .csv) from rocketstudio.solid.export. Exports need a current (not stale) result.
import { h, icon } from "../dom.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { entitySvg, drawingTitleBlock } from "./drawing.js";
import { figureFrame, exportButton } from "./sheet.js";


export function drawingsTab(ctx) {
  const { sheets } = ctx;
  const sheet = sheets.Drawings;
  const D = { view: null };

  function why(v) {
    if (v.stale) return "The result is stale: simulate again to export";
    if (!v.can_export) return "Simulate the motor first";
    return null;
  }

  function render() {
    const v = D.view;
    const items = [];
    if (v.stale) items.push(banner("warning", "Inputs changed since the last run. The drawings show the inputs as they are now; exports wait for a new result."));
    if (v.error) items.push(banner("error", `${v.error.message}${v.error.fix ? `. Fix: ${v.error.fix}` : ""}`));
    if (!v.drawings.length) {
      items.push(emptyState({ iconName: "file", text: v.note || "Drawings need a grain definition.", action: "Open Define", onAction: () => ctx.go("Define") }));
      sheet.replaceChildren(...items);
      return;
    }
    const block = why(v);
    for (const d of v.drawings) {
      const fig = figureFrame(d.title, exportButton({ label: `${d.title} (DXF)`, route: "/v1/solid/export", kind: d.export_kind, id: `solid-export-${d.export_kind}`, why: block }),
        `solid-drawing-${d.id}`);
      fig.body.append(h("div.drawing-frame", entitySvg(d.entities, d.bounds_m, `${d.title}, drawn from the DXF entity list`)),
        h("div.drawing-meta", drawingTitleBlock(d.title_block),
          h("p.small.muted", `${d.entities.length} entities, ${d.points} points, layers ${d.layers.join(", ")}. Millimetres in the file.`)));
      items.push(fig.el);
    }
    const files = figureFrame("Motor files", null, "solid-files");
    files.body.append(h("div.export-row", v.files.map((f) => exportButton({ label: f.label, route: "/v1/solid/export", kind: f.kind, id: `solid-export-${f.kind}`, why: block }))),
      h("p.small.muted", "RASP .eng and RockSim .rse carry the thrust curve for flight simulators; the .csv holds the curves in SI columns. All are written by the engine; the result is ESTIMATE."),
      block ? h("p.small.muted", icon("info"), ` ${block}.`) : "");
    items.push(files.el);
    sheet.replaceChildren(...items);
  }

  return {
    dirty: true,
    async load() { D.view = await api.get("/v1/solid/drawings"); render(); },
    onShow() {},
    onHide() {},
    get view() { return D.view; },
  };
}
