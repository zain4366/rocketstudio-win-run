// Hybrid Motor, Drawings tab (UX-HY4 as SM6; HYB-06): the motor section and the grain cross-section as the DXF files hold them
// (GET /v1/hybrid/drawings: entity lists from rocketstudio.hybrid.export, own DXF writer), each with a title block; DXF export
// and the motor files .eng, .rse and .csv through the SOL-10 writers (their comments say hybrid). Exports need a current result.
import { h, icon } from "../dom.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { entitySvg, drawingTitleBlock } from "./drawing.js";
import { figureFrame, exportButton } from "./sheet.js";
import { useEngineButton } from "./motor_use.js";

export function drawingsTab(ctx) {
  const { sheets } = ctx;
  const sheet = sheets.Drawings;
  const D = { view: null };
  const why = (v) => (v.stale ? "The result is stale: simulate again to export" : !v.can_export ? "Simulate the motor first" : null);

  function render() {
    const v = D.view;
    const items = [];
    if (v.stale) items.push(banner("warning", "Inputs changed since the last run. The drawings show the inputs as they are now; exports wait for a new result."));
    if (!v.drawings.length) {
      items.push(emptyState({ iconName: "file", text: v.note || "Drawings need a grain and a nozzle.", action: "Open Define", onAction: () => ctx.go("Define") }));
      sheet.replaceChildren(...items);
      return;
    }
    const block = why(v);
    for (const d of v.drawings) {
      const fig = figureFrame(d.title, exportButton({ label: `${d.title} (DXF)`, route: "/v1/hybrid/export", kind: d.export_kind, id: `hybrid-export-${d.export_kind}`, why: block }), `hybrid-drawing-${d.id}`);
      fig.body.append(h("div.drawing-frame", entitySvg(d.entities, d.bounds_m, `${d.title}, drawn from the DXF entity list`)),
        h("div.drawing-meta", drawingTitleBlock(d.title_block), h("p.small.muted", `${d.entities.length} entities, ${d.points} points, layers ${d.layers.join(", ")}. Millimetres in the file.`)));
      items.push(fig.el);
    }
    const files = figureFrame("Motor files", null, "hybrid-files");
    files.body.append(h("div.export-row", v.files.map((f) => exportButton({ label: f.label, route: "/v1/hybrid/export", kind: f.kind, id: `hybrid-export-${f.kind}`, why: block })),
      useEngineButton({ key: "project:hybrid", name: "This project's hybrid motor", id: "hybrid-use", why: block })),
      h("p.small.muted", "Use in flight puts this motor into the motor configuration: the flight then follows every change made here."),
      h("p.small.muted", "RASP .eng and RockSim .rse carry the thrust curve for flight simulators (the Flight page reads them); the .csv holds every channel in SI. Written as the Solid Motor page writes them; their comments name the motor hybrid. The result is ESTIMATE."),
      block ? h("p.small.muted", icon("info"), ` ${block}.`) : "");            // not null: the browser's append writes it out as "null"
    items.push(files.el);
    sheet.replaceChildren(...items);
  }

  return { dirty: true, async load() { D.view = await api.get("/v1/hybrid/drawings"); render(); }, onShow() {}, onHide() {}, get view() { return D.view; } };
}
