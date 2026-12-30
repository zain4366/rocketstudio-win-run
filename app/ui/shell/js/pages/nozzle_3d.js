// The nozzle as a solid, on the Nozzle page (T27; UX-N4, NOZ-05, NOZ-06): one card says what the solid is and saves it as STEP or STL, and the 3-D tab
// shows the same solid turned about its axis, with a section cut. Shape, sizes and volume are the sidecar's (POST /v1/nozzle/scene, nozzle/solid.py);
// the view is the Rocket Designer's (designer/view3d.js).
import { h } from "../dom.js";
import { api } from "../api.js";
import { numberInput, segmented } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { createView3d } from "../designer/view3d.js";
import { onUnits } from "../format.js";
import { figureFrame, exportButton, errText } from "./sheet.js";
import { facts } from "./liquid_tabs.js";

const KIND = [["gas", "Inside, as one body"], ["wall", "Wall"]];
const SAYS = { gas: "The space the gas flows through: to cut the nozzle out of a block, or for a flow calculation.", wall: "A shell of one thickness around that space. No strength or heat calculation stands behind it." };

/** `S`: the Nozzle page's state (S.view). Returns the sheet of the 3-D tab and the card both tabs use. */
export function nozzleSolid(S, { openContour }) {
  const O = { solid: "gas", wall_m: null, chamber: false, chamber_length_m: null };
  const T = { key: "", seq: 0, last: null, ms: 0, on: false };
  const card = h("section.mini-card.nz-solid", { id: "noz-solid", "aria-label": "The nozzle as a solid" });
  const sheet = h("div.sheet", { dataset: { tab: "3-D" }, hidden: true });
  const msg = h("div.sheet-banner", { id: "noz-3d-message" });
  let view = null, fig = null, sizes = null;

  const chamber = () => (S.view && S.view.chamber) || { length_m: null, from: "" };
  const need = () => (O.solid === "wall" && !O.wall_m ? "enter the wall thickness" : O.chamber && !O.chamber_length_m && !chamber().length_m ? "enter the chamber's length" : null);
  const asked = () => ({ solid: O.solid, ...(O.solid === "wall" ? { wall_m: O.wall_m } : {}), ...(O.chamber ? { chamber: true, ...(O.chamber_length_m ? { chamber_length_m: O.chamber_length_m } : {}) } : {}) });
  const why = () => (!S.view || !S.view.geometry ? "Solve the nozzle first" : S.view.stale ? "The result is out of date: solve again to save" : need() ? `First ${need()}` : null);

  function renderCard() {
    const has = document.activeElement && card.contains(document.activeElement) ? document.activeElement.id : null;
    const c = chamber();
    const box = h("input", { type: "checkbox", id: "noz-solid-chamber" });
    box.checked = O.chamber;
    box.addEventListener("change", () => { O.chamber = box.checked; changed(); });
    const kind = segmented({ label: "Solid", options: KIND, value: O.solid, small: true, onChange: (v) => { O.solid = v; changed(); } });
    kind.id = "noz-solid-kind";
    card.replaceChildren(...[h("header.mini-head", h("h3", "The nozzle as a solid")),
      h("div.nz-solid-row", kind,
        O.solid === "wall" ? numberInput({ label: "Wall thickness", quantity: "length", value: O.wall_m, optional: true, empty: "needed", inline: true, id: "in-noz-wall", min: 1e-5, max: 1, sig: 4,
          tip: { definition: "One thickness all along the nozzle, measured square to the inner wall", source: "your entry; not part of the project" }, onCommit: (v) => { O.wall_m = v; changed(); } }) : null,
        h("label.rd-check", box, "With the chamber"),
        O.chamber ? numberInput({ label: "Chamber length", quantity: "length", value: O.chamber_length_m, optional: true, auto: c.length_m ?? undefined, empty: "needed", inline: true, id: "in-noz-chamber", min: 1e-4, max: 100, sig: 4,
          tip: { definition: "Straight cylinder in front of the nozzle", source: c.length_m ? c.from : "your entry; not part of the project" }, onCommit: (v) => { O.chamber_length_m = v; changed(); } }) : null),
      h("p.small.muted", `${SAYS[O.solid]}${O.chamber && c.length_m && !O.chamber_length_m ? ` Chamber: ${c.from}.` : ""}`),
      h("div.btn-row", exportButton({ label: "Solid (STEP, for CAD)", route: "/v1/nozzle/export", kind: "step", id: "noz-export-step", why: why(), more: asked }),
        exportButton({ label: "Solid (STL, for printing)", route: "/v1/nozzle/export", kind: "stl", id: "noz-export-stl", why: why(), more: asked }),
        h("span.small.muted", { id: "noz-solid-why" }, why() ? `${why()}.` : "Both files are in millimetres."))].filter(Boolean));
    if (has) { const e = document.getElementById(has); if (e) e.focus({ preventScroll: true }); }
  }
  function changed() { renderCard(); if (T.on) draw(); }

  function build() {
    if (view) return;
    view = createView3d({ id: "nz3", what: "nozzle", ends: ["Inlet", "Exit"], plain: true, onSelect: () => {}, onHover: () => h("strong", "Nozzle") });
    view.setDesign(new Map([["nozzle", { finish: "smooth", appearance: { texture: "metal" } }]]));
    sizes = h("div", { id: "noz-3d-facts" });
    fig = figureFrame("The nozzle in 3-D, to scale", null, "noz-3d-figure");
    fig.body.append(view.bar, view.el, sizes);
    sheet.append(msg, card, fig.el);
  }

  async function draw() {
    build();
    const n = ++T.seq, t0 = performance.now(), v = S.view;
    if (!v || !v.geometry) { fig.el.hidden = true; msg.replaceChildren(emptyState({ iconName: "cone", text: "Solve the nozzle to see it in 3-D.", action: "Open Contour", onAction: openContour })); return; }
    if (need()) { msg.replaceChildren(banner("info", `To see this solid, ${need()}.`)); return; }
    let d;
    try { d = await api.post("/v1/nozzle/scene", { ...asked(), have: view.have() }); } catch (e) { if (n === T.seq) { msg.replaceChildren(banner("warning", errText(e))); fig.el.hidden = !T.last; } return; }
    if (n !== T.seq) return;
    msg.replaceChildren(...(d.stale ? [banner("warning", "This is the last solved nozzle: inputs changed since. Solve again to see the new one.")] : []));
    fig.el.hidden = false;
    T.last = d;
    view.setVisible(T.on);
    view.readColors();
    view.setScene(d.scene);
    T.ms = performance.now() - t0;
    const m = d.dimensions, row = (id, title, value, kind = "length") => (Number.isFinite(value) ? { id, title, value, kind } : null);
    sizes.replaceChildren(facts([row("length", "Length", m.length_m), row("throat", "Throat diameter", m.throat_diameter_m), row("exit", "Exit diameter", m.exit_diameter_m), row("largest", "Largest diameter", m.largest_diameter_m),
      row("wall", "Wall thickness", m.wall_m || NaN), row("volume", d.options.what === "wall" ? "Volume of the wall" : "Volume inside", d.volume_m3, "volume")].filter(Boolean)));
  }

  onUnits(() => { if (T.on) draw(); });
  return { sheet, card, T, O, view: () => view,
    /** The card stands on the 3-D and the Export tab; the view works only while its tab is open. */
    show(tab, host) {
      T.on = tab === "3-D";
      if (tab === "3-D") { build(); sheet.insertBefore(card, fig.el); renderCard(); draw(); } else if (view) view.setVisible(false);
      if (host) { host.append(card); renderCard(); }
    },
    update() { if (card.isConnected) renderCard(); if (T.on) draw(); } };
}
