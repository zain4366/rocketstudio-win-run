// Export tab of the Rocket Designer (T24; DES-13, STR-07): templates and drawings with a preview (SVG and DXF for cutting, PDF pages at 1:1 for printing),
// meshes (OBJ, STL), and design files other programs read, with a list of what each format could not hold. The sidecar makes every file and writes it into
// the exports folder; the page only asks for it.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { card } from "../components/card.js";
import { segmented } from "../components/inputs.js";
import { toast, toastError } from "../components/toast.js";
import { setLastAction } from "../shell.js";
import { value, keeping } from "./common.js";

const KIND = { fin: "Fin templates", nose: "Nose and tail outlines", wrap: "Marking wraps", rings: "Rings and bulkheads", guide: "Fin placement guides", shroud: "Cone wraps", side: "Side view" };

export function exportsPage(ctx) {
  const el = h("div.rd-page", { id: "rd-exports" });
  const S = { st: null, seq: 0, sel: null, paper: "A4", list: true, units: "mm", up: false, part: null, busy: false };

  async function load() {
    const my = ++S.seq;
    try {
      const st = await api.get("/v1/design/drawings");
      if (my !== S.seq) return;
      S.st = st;
      if (!st.drawings.some((d) => d.id === S.sel)) S.sel = (st.drawings.find((d) => d.kind === "fin") || st.drawings[0] || { id: null }).id;
      if (!st.parts.some((p) => p.id === S.part)) S.part = st.parts.length ? st.parts[0].id : null;
      draw();
    } catch (e) { toastError("The drawings were not made", e); }
  }

  async function save(body, what, hostId) {
    if (S.busy) return null;
    S.busy = true;
    const host = document.getElementById(hostId);
    host.replaceChildren(h("p.muted.small", `Making ${what}…`));
    try {
      const r = await api.post("/v1/design/export", { ...body, save: true });
      const kids = [h("p.small.ok-text", { dataset: { path: r.path, format: body.format } }, `Saved ${r.path} (${Math.max(1, Math.round(r.bytes / 1000)).toLocaleString("en-US")} kB)`)];
      for (const n of [...new Set(r.notes || [])].slice(0, 12)) kids.push(h("p.muted.small", n));
      if (r.report) {
        kids.push(h("h4", "What this format could not hold"), h("ul.rd-report", { id: "rd-report" }, r.report.map((x) => h("li", x.text, x.parts.length ? h("span.muted", ` (${x.parts.slice(0, 8).join(", ")}${x.parts.length > 8 ? ` and ${x.parts.length - 8} more` : ""})`) : null))));
      }
      host.replaceChildren(...kids);
      toast("success", `Saved: ${r.filename}`, { message: r.path });
      setLastAction(`Saved ${r.path}`);
      return r;
    } catch (e) { host.replaceChildren(); toastError(`Not saved: ${what}`, e); return null; } finally { S.busy = false; }
  }

  async function preview() {
    const host = document.getElementById("rd-draw-preview");
    if (!host || !S.sel) return;
    const my = ++S.seq;
    try {
      const d = await api.post("/v1/design/drawings/preview", { id: S.sel });
      if (my !== S.seq || !document.contains(host)) return;
      const im = h("img", { alt: `${d.title}, to scale`, src: `data:image/svg+xml;base64,${btoa(unescape(encodeURIComponent(d.svg)))}` });
      host.replaceChildren(h("div.rd-paper", im), h("p.small", { id: "rd-draw-size" }, h("strong", d.title), " · ", value(d.width_m, "length"), " × ", value(d.height_m, "length"), d.pieces > 1 ? ` · ${d.pieces} pieces` : ""), ...d.notes.map((n) => h("p.muted.small", n)));
    } catch (e) { host.replaceChildren(h("p.muted.small", (e.info && e.info.message) || String(e.message || e))); }
  }

  function draw() {
    const { drawings, parts } = S.st;
    const btn = (id, label, fn, primary) => h(`button.btn${primary ? ".primary" : ""}`, { type: "button", id, onclick: fn }, icon("download"), label);
    const list = h("div.rd-draw-list", { role: "listbox", "aria-label": "Drawings", tabindex: "0", id: "rd-draw-list" });
    let kind = null;
    for (const d of drawings) {
      if (d.kind !== kind) { kind = d.kind; list.append(h("div.rd-draw-kind", { role: "presentation" }, KIND[kind] || kind)); }
      list.append(h("div.rd-draw-item", { role: "option", id: `rd-draw-${d.id.replace(/\W/g, "-")}`, "aria-selected": String(d.id === S.sel), dataset: { id: d.id, kind: d.kind }, onclick: () => choose(d.id) }, d.title));
    }
    const choose = (i) => { S.sel = i; for (const o of list.querySelectorAll("[role=option]")) { const on = o.dataset.id === i; o.setAttribute("aria-selected", String(on)); if (on) { list.setAttribute("aria-activedescendant", o.id); o.scrollIntoView({ block: "nearest" }); } } preview(); };
    list.addEventListener("keydown", (e) => { const k = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (!k) return; e.preventDefault(); const i = drawings.findIndex((d) => d.id === S.sel) + k; if (drawings[i]) choose(drawings[i].id); });
    const paper = segmented({ label: "Paper", small: true, value: S.paper, options: [["A4", "A4"], ["Letter", "Letter"]], onChange: (v) => { S.paper = v; } });
    paper.id = "rd-paper";
    const withList = h("input", { type: "checkbox", id: "rd-pdf-list", checked: S.list });
    withList.addEventListener("change", () => { S.list = withList.checked; });
    const units = segmented({ label: "Units of the OBJ file", small: true, value: S.units, options: [["mm", "mm"], ["cm", "cm"], ["m", "m"], ["in", "in"]], onChange: (v) => { S.units = v; } });
    units.id = "rd-obj-units";
    const up = h("input", { type: "checkbox", id: "rd-obj-up", checked: S.up });
    up.addEventListener("change", () => { S.up = up.checked; });
    const part = h("select.text-field.rd-sel", { id: "rd-stl-part-sel" }, parts.map((p) => h("option", { value: p.id }, p.name)));
    part.value = S.part || "";
    part.addEventListener("change", () => { S.part = part.value; });
    keeping(el, () => el.replaceChildren(
      card({ title: "Templates and drawings", id: "rd-draw-card", collapsible: false, body: [drawings.length ? h("div.rd-draw", list, h("div.rd-draw-preview", { id: "rd-draw-preview" })) : h("p.muted", "Add fins, a nose cone or rings to get templates."),
        h("div.rd-inline", h("span.field-label", "The drawing above"), btn("rd-exp-svg", "SVG", () => save({ format: "svg", drawings: [S.sel] }, "the drawing", "rd-draw-saved")), btn("rd-exp-dxf", "DXF", () => save({ format: "dxf", drawings: [S.sel] }, "the drawing", "rd-draw-saved")),
          btn("rd-exp-pdf1", "PDF", () => save({ format: "pdf", drawings: [S.sel], paper: S.paper }, "the template", "rd-draw-saved"))),
        h("div.rd-inline", h("span.field-label", "All of them"), btn("rd-exp-dxf-all", "DXF", () => save({ format: "dxf" }, "the drawings", "rd-draw-saved")), btn("rd-exp-pdf", "PDF to print", () => save({ format: "pdf", paper: S.paper, parts_list: S.list }, "the templates", "rd-draw-saved"), true),
          paper, h("label.rd-check", withList, "With the parts list")),
        h("p.muted.small", "Print at 100 % (actual size, no fitting to the page), then measure the bar on the page before cutting: it must be 100 mm, or 4 in, long."),
        h("div", { id: "rd-draw-saved", "aria-live": "polite" })] }),
      h("div.rd-cols",
        h("div.rd-col", card({ title: "3-D files", id: "rd-mesh-card", collapsible: false, body: [
          h("div.rd-inline", btn("rd-exp-obj", "OBJ, whole rocket", () => save({ format: "obj", units: S.units, nose_up: S.up }, "the OBJ file", "rd-mesh-saved")), units, h("label.rd-check", up, "Nose up")),
          h("div.rd-inline", h("label.field-label", { for: "rd-stl-part-sel" }, "One part"), part, btn("rd-exp-stl-part", "STL", () => save({ format: "stl_part", ids: [S.part] }, "the part", "rd-mesh-saved"))),
          h("div.rd-inline", btn("rd-exp-stl", "STL, whole rocket", () => save({ format: "stl" }, "the STL file", "rd-mesh-saved")), btn("rd-exp-stl-zip", "STL of every part (zip)", () => save({ format: "stl_zip" }, "the STL files", "rd-mesh-saved"))),
          h("p.muted.small", "STL files are in millimetres, each part standing ready to print. Every surface is closed."), h("div", { id: "rd-mesh-saved", "aria-live": "polite" })] })),
        h("div.rd-col", card({ title: "Design files of other programs", id: "rd-xchg-card", collapsible: false, body: [
          h("div.rd-inline", btn("rd-exp-ork", "OpenRocket (.ork)", () => save({ format: "ork" }, "the OpenRocket file", "rd-xchg-saved")), btn("rd-exp-rkt", "RockSim (.rkt)", () => save({ format: "rkt" }, "the RockSim file", "rd-xchg-saved")), btn("rd-exp-cdx1", "RASAero II (.CDX1)", () => save({ format: "cdx1" }, "the RASAero file", "rd-xchg-saved"))),
          h("div.rd-inline", h("button.btn", { type: "button", id: "rd-imp-file", onclick: () => ctx.importFile() }, icon("file"), "Import .rkt, .CDX1 or .ork…")),
          h("p.muted.small", "An import takes the place of the rocket in this project; Undo brings the old one back."), h("div", { id: "rd-xchg-saved", "aria-live": "polite" })] })))));
    preview();
  }
  return { el, load, S };
}
