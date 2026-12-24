// The motor cluster of an inner tube (T24, DES-07): the ready patterns, and a picture seen from behind in which every tube can be dragged (or moved
// with the arrow keys) into a pattern of one's own; spacing, rotation, and the place of the whole cluster beside the axis. The places drawn are the
// engine's (POST /v1/design/cluster/places); a change is one undo step, and the motor configurations light as many motors as there are tubes.
import { h, announce } from "../dom.js";
import { numberInput } from "../components/inputs.js";
import { api } from "../api.js";

export const PATTERNS = [["single", "Single tube"], ["double", "2 side by side"], ["3-row", "3 in a row"], ["3-ring", "Ring of 3"], ["4-line", "4 in a row"], ["4-ring", "Ring of 4"], ["5-ring", "Ring of 5"],
  ["6-row", "2 rows of 3"], ["6-ring", "Ring of 6"], ["7-ring", "Ring of 7"], ["8-ring", "Ring of 8"], ["9-ring", "Ring of 9"], ["custom", "Custom (move the tubes)"]];
const NS = "http://www.w3.org/2000/svg", MAX = 19;
const s = (tag, attrs = {}) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };

/** onCluster({cluster | points | scale | rotation_rad | radial_position_m | radial_direction_rad}) stores a change and resolves when it is made. */
export function clusterEditor(c, { onCluster }) {
  const E = { c, places: null, drag: null, focus: -1, seq: 0 };
  const sel = h("select.text-field.rd-sel", { id: "rd-cluster" }, PATTERNS.map(([v, t]) => h("option", { value: v }, t)));
  sel.value = c.cluster || "single";
  sel.addEventListener("change", () => change({ cluster: sel.value }));
  const svg = s("svg", { class: "rd-cluster-svg", viewBox: "-1 -1 2 2", role: "group", "aria-label": "Motor tubes seen from behind" });
  const note = h("p.muted.small", { id: "rd-cluster-note", "aria-live": "polite" });
  const add = h("button.btn.small", { type: "button", id: "rd-cluster-add", onclick: () => edited([...E.places.offsets, freeSpot()], "Tube added") }, "Add a tube");
  const del = h("button.btn.small", { type: "button", id: "rd-cluster-del", onclick: () => remove(E.focus >= 0 ? E.focus : E.places.offsets.length - 1) }, "Remove a tube");
  const scale = numberInput({ label: "Spacing", quantity: "ratio", value: c.cluster_scale, id: "rd-cluster-scale", inline: true, min: 0.1, max: 20, step: 0.1, onCommit: (v) => change({ scale: v }) });
  const turn = numberInput({ label: "Rotation", quantity: "angle", value: c.cluster_rotation_rad, id: "rd-cluster-turn", inline: true, min: -2 * Math.PI, max: 2 * Math.PI, step: 5, onCommit: (v) => change({ rotation_rad: v }) });
  const rad = numberInput({ label: "Distance from the axis", quantity: "length", value: c.radial_position_m, id: "rd-radial-pos", inline: true, min: 0, max: 5, onCommit: (v) => change({ radial_position_m: v }) });
  const dir = numberInput({ label: "Direction (0° right, 90° up, from behind)", quantity: "angle", value: c.radial_direction_rad, id: "rd-radial-dir", inline: true, min: -2 * Math.PI, max: 2 * Math.PI, step: 15, onCommit: (v) => change({ radial_direction_rad: v }) });
  const el = h("div.card-like.rd-cluster", { id: "rd-cluster-box" }, h("div.field", h("label.field-label", { for: "rd-cluster" }, "Motor cluster"), sel), svg, h("div.rd-cluster-tools", add, del), note, scale, turn, rad, dir);

  async function change(body) { await onCluster({ id: E.c.id, ...body }); }
  /** Places as drawn become the custom pattern itself, so spacing and rotation start again from 1 and 0. */
  function edited(points, said) {
    if (points.length < 1 || points.length > MAX) return;
    announce(said);
    change({ cluster: "custom", points: points.map((p) => p.map((v) => +v.toFixed(5))), scale: 1, rotation_rad: 0 });
  }
  function remove(i) { if (E.places.offsets.length > 1) edited(E.places.offsets.filter((_, k) => k !== i), "Tube removed"); }
  function freeSpot() {                                           // beside the last tube, where no tube is yet
    const r = E.places.tube_radius_m, pts = E.places.offsets, last = pts[pts.length - 1];
    for (let ring = 1; ring < 6; ring++) for (let k = 0; k < 12; k++) {
      const p = [last[0] + 2.1 * r * ring * Math.cos(k * Math.PI / 6), last[1] + 2.1 * r * ring * Math.sin(k * Math.PI / 6)];
      if (pts.every((q) => Math.hypot(p[0] - q[0], p[1] - q[1]) >= 2.05 * r) && Math.hypot(p[0] + E.places.center[0], p[1] + E.places.center[1]) + r <= E.places.inner_radius_m) return p;
    }
    return [last[0] + 2.1 * r, last[1]];
  }

  async function load() {
    const my = ++E.seq;
    try { const p = await api.post("/v1/design/cluster/places", { id: E.c.id }); if (my === E.seq) { E.places = p; draw(); } } catch (_) { note.textContent = ""; }
  }

  function draw() {
    const P = E.places, pts = E.drag ? E.drag.points : P.offsets, R = Math.max(P.inner_radius_m, P.tube_radius_m, ...pts.map((p) => Math.hypot(p[0] + P.center[0], p[1] + P.center[1]) + P.tube_radius_m)) * 1.12 || 1;
    E.R = R;
    svg.setAttribute("viewBox", `${-R} ${-R} ${2 * R} ${2 * R}`);
    const again = E.focus, had = svg.contains(document.activeElement), w = R / 90;
    svg.replaceChildren(s("circle", { r: P.inner_radius_m, class: "rd-cl-body", "stroke-width": 1.6 * w }), s("path", { d: `M${-R} 0H${R}M0 ${-R}V${R}`, class: "rd-cl-axis", "stroke-width": 0.6 * w }));
    pts.forEach((p, i) => {
      const g = s("g", { class: "rd-cl-tube", role: "button", tabindex: "0", "aria-label": `Tube ${i + 1} of ${pts.length}: ${((p[0] + P.center[0]) * 1000).toFixed(1)} mm right, ${((p[1] + P.center[1]) * 1000).toFixed(1)} mm up. Arrow keys move it, Delete removes it.` });
      const x = p[0] + P.center[0], y = -(p[1] + P.center[1]);
      const t = s("text", { x, y, "font-size": Math.min(P.tube_radius_m, R * 0.16), "text-anchor": "middle", "dominant-baseline": "central" });
      t.textContent = String(i + 1);
      g.append(s("circle", { cx: x, cy: y, r: P.tube_radius_m, "stroke-width": 1.6 * w }), t);
      g.addEventListener("focus", () => { E.focus = i; });
      g.addEventListener("keydown", (e) => key(e, i));
      g.addEventListener("pointerdown", (e) => { e.preventDefault(); g.focus(); grab(e, i); });
      svg.append(g);
      if (had && again === i) g.focus();
    });
    del.disabled = pts.length < 2;
    add.disabled = pts.length >= MAX;
    note.textContent = [`${pts.length} motor${pts.length === 1 ? "" : "s"}.`, P.overlap ? "Some tubes run into each other." : "", P.outside ? "Some tubes stand outside the body." : ""].filter(Boolean).join(" ");
    el.classList.toggle("warn", !!(P.overlap || P.outside));
  }

  function at(e) { const r = svg.getBoundingClientRect(), k = 2 * E.R / Math.min(r.width, r.height); return [(e.clientX - r.left - r.width / 2) * k, -(e.clientY - r.top - r.height / 2) * k]; }
  function grab(e, i) {
    const from = at(e), p0 = E.places.offsets[i];
    E.drag = { points: E.places.offsets.map((p) => [...p]), moved: false };
    const R = E.R;
    svg.setPointerCapture(e.pointerId);
    const move = (ev) => { const q = at(ev); E.drag.points[i] = [p0[0] + q[0] - from[0], p0[1] + q[1] - from[1]].map((v) => Math.round(v * 1e4) / 1e4); E.drag.moved = true; E.R = R; draw(); };
    const up = () => {
      svg.removeEventListener("pointermove", move);
      for (const n of ["pointerup", "pointercancel"]) svg.removeEventListener(n, up);
      const d = E.drag;
      E.drag = null;
      if (d && d.moved) edited(d.points, `Tube ${i + 1} moved`); else draw();
    };
    svg.addEventListener("pointermove", move);
    for (const n of ["pointerup", "pointercancel"]) svg.addEventListener(n, up);
  }
  function key(e, i) {
    const a = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (a) { const k = e.shiftKey ? 1e-4 : 1e-3; e.preventDefault(); e.stopPropagation(); edited(E.places.offsets.map((p, j) => (j === i ? [p[0] + a[0] * k, p[1] + a[1] * k] : p)), `Tube ${i + 1} moved`); }
    else if (e.key === "Delete") { e.preventDefault(); e.stopPropagation(); remove(i); }
  }

  function update(next) {
    E.c = next;
    if (document.activeElement !== sel) sel.value = next.cluster || "single";
    for (const [f, v] of [[scale, next.cluster_scale], [turn, next.cluster_rotation_rad], [rad, next.radial_position_m], [dir, next.radial_direction_rad]]) if (document.activeElement !== f.input && !f.input.dataset.dirty) f.setValue(v);
    const key2 = JSON.stringify([next.cluster, next.cluster_points, next.cluster_scale, next.cluster_rotation_rad, next.radial_position_m, next.radial_direction_rad, next.outer_radius_m]);
    if (key2 !== E.key) { E.key = key2; load(); }
  }
  update(c);
  return { el, update };
}
