// Outline drawings to scale (T25; HOME-03, UX-H2, UX-H4): the rocket from the side, the motor cut along its axis. The sidecar makes the shapes
// (reports/pictures.py: the same ones the reports print); here they get the theme's colours (css/home.css .pic-*).
import { h } from "../dom.js";

const NS = "http://www.w3.org/2000/svg";
const s = (tag, at, ...kids) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(at)) e.setAttribute(k, String(v)); e.append(...kids); return e; };

/** pic: {title, box: [x0, y0, x1, y1] in metres with y up, shapes: [{kind, d in millimetres with y down}], marks?: [{x, label}], note}. */
export function picture(pic, { label, marks = true } = {}) {
  if (!pic || !pic.shapes || !pic.shapes.length) return null;
  const [x0, y0, x1, y1] = pic.box.map((v) => v * 1000);
  const W = x1 - x0, H = y1 - y0, ms = marks ? pic.marks || [] : [];
  // room around it for the outline; a slender rocket also needs room for the CG and CP signs above and below its axis
  const R = Math.max(0.5 * H, 0.011 * W), pad = 0.01 * W, top = Math.max(pad, ms.length ? 2.4 * R - y1 : 0), low = Math.max(pad, ms.length ? 2.4 * R + y0 : 0);
  const el = s("svg", { class: "pic", viewBox: `${x0 - pad} ${-y1 - top} ${W + 2 * pad} ${H + top + low}`, preserveAspectRatio: "xMidYMid meet", role: "img", "aria-label": label || pic.title });
  el.append(...pic.shapes.map((x) => s("path", { class: `pic-${x.kind}`, d: x.d, "vector-effect": "non-scaling-stroke" })));
  const r = 0.011 * W;
  for (const m of ms) {
    const cx = m.x * 1000, up = m.label === "CG";
    const g = s("g", { class: `pic-mark pic-${m.label.toLowerCase()}` }, s("title", {}));
    g.querySelector("title").textContent = up ? "Centre of gravity" : "Centre of pressure";
    g.append(s("circle", { cx, cy: 0, r, "vector-effect": "non-scaling-stroke" }), up ? s("path", { class: "pic-dot", d: `M${cx} 0V${-r}A${r} ${r} 0 0 1 ${cx + r} 0ZM${cx} 0V${r}A${r} ${r} 0 0 1 ${cx - r} 0Z` })
      : s("circle", { class: "pic-dot", cx, cy: 0, r: 0.35 * r }));
    el.append(g);
  }
  return el;
}

/** The legend of the two signs, for a picture that has them. */
export const markLegend = (pic) => ((pic && pic.marks) || []).map((m) => h(`span.pic-legend.${m.label.toLowerCase()}`, h("span.pic-key", { "aria-hidden": "true" }), m.label));
