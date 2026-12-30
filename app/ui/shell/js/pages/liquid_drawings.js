// Drawings of the Liquid Engine page (T27; UX-L2, L3, L4, L6): the engine cut along its axis with its dimensions, the injector face, the injector
// elements of the picker, the pressure budget as a waterfall and the flow diagram of a pump cycle. The sidecar gives every shape, position and value
// (rocketstudio.liquid.view); here they are only fitted to the frame. Text is drawn at screen size: a drawing is made again when its width changes.
import { h } from "../dom.js";
import { num, format } from "../format.js";
import { prefs } from "../prefs.js";
import { svgEl } from "./drawing.js";

/** Display options of a row or column of the sidecar: a fixed unit, a unit for SI users only, or a whole number. */
export function shownAs(r) {
  if (r.unit) return { unit: r.unit };
  if (r.unit_si && prefs.unit_system === "SI") return { unit: r.unit_si };
  return {};
}

/** The value of a row {value, kind, unit?, unit_si?, whole?} as an element that follows the units. */
export function shown(r) {
  if (r.value === null || r.value === undefined) return h("span.num", { dataset: { si: "" }, "aria-label": "no value" }, "—");
  if (r.kind === "text") return h("span", String(r.value));
  if (r.whole) return h("span.num", { dataset: { si: String(r.value) } }, Math.round(r.value).toLocaleString("en-US"));
  return num(r.value, r.kind, shownAs(r));
}

/** The same values as plain text, for drawings. */
export const texts = (rows) => Promise.all(rows.map((r) => (r === null || r.value === null || r.value === undefined ? "—"
  : r.whole ? Math.round(r.value).toLocaleString("en-US") : format({ value: r.value, kind: r.kind, ...shownAs(r) }).then((x) => x.text).catch(() => "—"))));

/** A value split into its number and its unit, for a drawing that names the unit once. */
export const numbers = (rows) => Promise.all(rows.map((r) => format({ value: r.value, kind: r.kind, sig: 3, ...shownAs(r) }).then((x) => ({ unit: x.unit_text || "", text: x.unit_text && x.text.endsWith(x.unit_text) ? x.text.slice(0, -x.unit_text.length).trim() : x.text }))));

/** A host that draws `draw(width)` at its own width, and again when that changes. */
export function fitted(draw, { min = 260 } = {}) {
  const host = h("div.lq-fit");
  let last = 0;
  const go = () => {
    const w = Math.floor(host.clientWidth);
    if (w < 40 || Math.abs(w - last) < 2) return;
    last = w;
    host.replaceChildren(draw(Math.max(min, w)));
  };
  new ResizeObserver(go).observe(host);
  host.redraw = () => { last = 0; go(); };
  return host;
}

const svg = (w, ht, cls, label) => svgEl("svg", { class: `lq-svg ${cls}`, viewBox: `0 0 ${w} ${ht}`, width: w, height: ht, role: "group", "aria-label": label });
const text = (x, y, t, cls = "", anchor = "middle") => svgEl("text", { x, y, class: `lq-text ${cls}`, "text-anchor": anchor }, String(t));
const line = (x1, y1, x2, y2, cls) => svgEl("line", { x1, y1, x2, y2, class: cls });
const arrow = (x, y, dx, dy, cls, s = 6) => svgEl("polygon", { class: cls, points: `${x},${y} ${x - s * dx - 0.45 * s * dy},${y - s * dy + 0.45 * s * dx} ${x - s * dx + 0.45 * s * dy},${y - s * dy - 0.45 * s * dx}` });
const wide = (t, size = 7) => String(t).length * size;                 // width of a text of 12 px, near enough to place it

// ------------------------------------------------------------------ UX-L2: the engine cut along its axis

/** `d`: results.drawing; `t`: text of each dimension by id. Pointing at a dimension, or going to it with Tab, calls onDim(id or null). */
export function engineSvg(d, t, width, onDim) {
  const [x0, r0, x1, r1] = d.box, left = 64, right = 104, top = 84, below = 34, tall = 300;
  const s = Math.min((width - left - right) / (x1 - x0), tall / (r1 - r0));
  const w = width, hd = (r1 - r0) * s, ht = Math.ceil(top + hd + below);
  const ox = left + 0.5 * (width - left - right - (x1 - x0) * s) - x0 * s, oy = top + r1 * s;
  const X = (x) => ox + x * s, Y = (r) => oy - r * s;
  const el = svg(w, ht, "lq-engine", "Engine cut along its axis, to scale, with its dimensions");
  el.dataset.pxPerM = String(s);
  const poly = (pts, cls) => svgEl("polygon", { class: cls, points: pts.map(([x, r]) => `${X(x).toFixed(2)},${Y(r).toFixed(2)}`).join(" ") });
  el.append(poly([...d.contour, ...d.contour.slice().reverse().map(([x, r]) => [x, -r])], "lq-gas"));
  const cls = { nozzle: "lq-wall", tank: "lq-channel", case: "lq-plate" };
  for (const sh of d.picture.shapes) el.append(poly(sh.pts, cls[sh.kind] || "lq-wall"));
  el.append(line(X(x0) - 8, Y(0), X(x1) + 8, Y(0), "lq-axis"));
  for (const lb of d.labels) {
    if (lb.side === "left") el.append(text(X(x0) - 8, Y(0) - 6, lb.text, "lq-place", "end"));
    else {
      const x = X(lb.at[0]);
      el.append(line(x, Y(0), x, ht - 20, "lq-lead"), text(x, ht - 7, lb.text, "lq-place"));
    }
  }
  const yTop = Y(r1);
  for (const m of d.dimensions) {
    const g = svgEl("g", { class: "lq-dim", "data-dim": m.id, "data-si": m.value_m, tabindex: 0, role: "img", "aria-label": `${m.title}: ${t[m.id]}` });
    const [ax, ar] = m.from, [bx, br] = m.to;
    if (m.along === "r") {
      const out = m.id === "exit_diameter", x = X(ax) + (out ? 22 : 0), ya = Y(ar), yb = Y(br);
      if (out) g.append(line(X(ax) + 2, ya, x + 6, ya, "lq-ext"), line(X(bx) + 2, yb, x + 6, yb, "lq-ext"));
      const big = Math.abs(ya - yb) > 26;
      g.append(line(x, ya, x, yb, "lq-hit"), line(x, ya, x, yb, "lq-dim-line"), arrow(x, ya, 0, 1, "lq-tip"), arrow(x, yb, 0, -1, "lq-tip"),
        text(x + 7, big ? Y(0) - (out ? -4 : 10) : yb - 6, `⌀ ${t[m.id]}`, "lq-dim-text", "start"));
    } else {
      const y = yTop - 16 - 22 * m.row, xa = X(ax), xb = X(bx);
      g.append(line(xa, Y(ar) - 2, xa, y - 5, "lq-ext"), line(xb, Y(br) - 2, xb, y - 5, "lq-ext"), line(xa, y, xb, y, "lq-hit"), line(xa, y, xb, y, "lq-dim-line"),
        arrow(xa, y, -1, 0, "lq-tip"), arrow(xb, y, 1, 0, "lq-tip"));
      if (xb - xa > wide(t[m.id]) + 6) g.append(text(0.5 * (xa + xb), y - 5, t[m.id], "lq-dim-text"));
    }
    g.addEventListener("mouseenter", () => onDim(m.id));
    g.addEventListener("mouseleave", () => onDim(null));
    g.addEventListener("focus", () => onDim(m.id));
    g.addEventListener("blur", () => onDim(null));
    el.append(g);
  }
  return el;
}

// ------------------------------------------------------------------ UX-L3: the injector

const JET = { ox: "lq-ox", fuel: "lq-fuel" };

/** One injector element, cut through its holes: a small picture for the picker, not to scale. */
export function elementDiagram(id) {
  const el = svgEl("svg", { class: "lq-element", viewBox: "0 0 72 48", "aria-hidden": "true" });
  const plate = (gaps) => {                                              // the face plate with its holes left open
    let x = 4;
    for (const [a, b] of [...gaps, [68, 68]]) { if (a > x) el.append(svgEl("rect", { x, y: 6, width: a - x, height: 9, class: "lq-plate" })); x = b; }
  };
  const jet = (x, dx, who, len = 26) => el.append(svgEl("line", { x1: x, y1: 4, x2: x + dx * (len / 26), y2: 15 + len, class: `lq-jet ${JET[who]}` }));
  const fan = (x, y) => el.append(svgEl("path", { d: `M${x} ${y} L${x - 9} 46 L${x + 9} 46 Z`, class: "lq-spray" }));
  if (id === "doublet") { plate([[22, 27], [45, 50]]); fan(36, 27); jet(24, 14, "ox", 14); jet(48, -14, "fuel", 14); } else if (id === "like_doublet") {
    plate([[10, 14], [26, 30], [42, 46], [58, 62]]); fan(20, 27); fan(52, 27); jet(12, 10, "ox", 14); jet(28, -10, "ox", 14); jet(44, 10, "fuel", 14); jet(60, -10, "fuel", 14);
  } else if (id === "triplet") { plate([[16, 20], [34, 38], [52, 56]]); fan(36, 28); jet(18, 21, "ox", 15); jet(36, 0, "fuel", 13); jet(54, -21, "ox", 15); } else if (id === "showerhead") {
    plate([[13, 17], [27, 31], [41, 45], [55, 59]]); jet(15, 0, "ox"); jet(29, 0, "fuel"); jet(43, 0, "ox"); jet(57, 0, "fuel");
  } else if (id === "pintle") {
    plate([[24, 48]]);
    el.append(svgEl("path", { d: "M30 2 H42 V28 L36 33 L30 28 Z", class: "lq-plate" }));
    for (const [x, d] of [[27, -1], [45, 1]]) el.append(svgEl("line", { x1: x, y1: 4, x2: x, y2: 24, class: "lq-jet lq-fuel" }), svgEl("line", { x1: 36, y1: 24, x2: 36 + d * 19, y2: 26, class: "lq-jet lq-ox" }),
      svgEl("path", { d: `M${x} 25 L${x + d * 8} 46 L${x + d * 22} 40 Z`, class: "lq-spray" }));
  } else {
    plate([[25, 47]]);
    el.append(svgEl("rect", { x: 31, y: 2, width: 2.5, height: 15, class: "lq-plate" }), svgEl("rect", { x: 38.5, y: 2, width: 2.5, height: 15, class: "lq-plate" }));
    for (const [a, b] of [[28, 20], [44, 52]]) el.append(svgEl("line", { x1: a, y1: 4, x2: a, y2: 18, class: "lq-jet lq-fuel" }), svgEl("line", { x1: a, y1: 18, x2: b, y2: 42, class: "lq-jet lq-fuel" }));
    el.append(svgEl("path", { d: "M36 3 q3 3 0 6 q-3 3 0 6 L28 42 M36 15 L44 42", class: "lq-jet lq-ox" }));
  }
  return el;
}

/** The injector face seen from the chamber, to scale; an opening smaller than a dot on the screen is drawn as a dot. */
export function faceSvg(f, width) {
  const size = Math.min(width, 360), R = 0.5 * size - 6, s = R / f.radius_m, c = 0.5 * size;
  const el = svg(size, size, "lq-face", "Injector face seen from the chamber, to scale");
  const who = (x) => (x === "fuel" ? "lq-fuel" : "lq-ox");
  el.dataset.pxPerM = String(s);
  el.append(svgEl("circle", { cx: c, cy: c, r: R, class: "lq-faceplate" }));
  for (const r of f.rings_m || []) el.append(svgEl("circle", { cx: c, cy: c, r: r * s, class: "lq-ring" }));
  for (const a of f.annuli) {
    const mid = 0.5 * (a.inner_m + a.outer_m) * s, w = Math.max(1.2, (a.outer_m - a.inner_m) * s);
    el.append(svgEl("circle", { cx: c + a.x_m * s, cy: c - a.y_m * s, r: mid, "stroke-width": w, class: `lq-annulus ${who(a.stream)}` }));
  }
  if (f.pintle_m) el.append(svgEl("circle", { cx: c, cy: c, r: f.pintle_m * s, class: "lq-plate" }));
  for (const o of f.slots || []) {
    const ca = Math.sin(o.angle_rad), sa = Math.cos(o.angle_rad), r = o.radius_m * s, half = Math.max(1, o.half_width_m * s);
    el.append(svgEl("line", { x1: c + ca * (r - 5), y1: c - sa * (r - 5), x2: c + ca * r, y2: c - sa * r, "stroke-width": 2 * half, class: `lq-slot ${who(o.stream)}` }));
  }
  for (const o of f.holes) el.append(svgEl("circle", { cx: (c + o.x_m * s).toFixed(2), cy: (c - o.y_m * s).toFixed(2), r: Math.max(1.1, o.radius_m * s).toFixed(2), class: `lq-hole ${who(o.stream)}` }));
  return el;
}

// ------------------------------------------------------------------ UX-L4: the pressure budget as a waterfall

function wrap(t, chars) {
  const out = [];
  for (const w of String(t).split(" ")) { if (out.length && (out[out.length - 1] + w).length < chars) out[out.length - 1] += ` ${w}`; else out.push(w); }
  return out;
}

/** `streams`: results.feed.streams; `t`: number of every bar, by stream and step, in `unit`. Both streams to one pressure scale. */
export function waterfallSvg(streams, t, unit, width) {
  const beside = width >= 640, tall = 200, top = 40, foot = 62, gap = 28;
  const pw = beside ? (width - gap) / 2 : width, ph = top + tall + foot;
  const el = svg(width, beside ? ph : ph * streams.length, "lq-waterfall", "Pressure budget of each stream from its supply down to the chamber");
  const most = Math.max(...streams.map((s) => s.supply_Pa), ...streams.map((s) => s.chamber_Pa));
  streams.forEach((s, i) => {
    const gx = beside ? i * (pw + gap) : 0, gy = beside ? 0 : i * ph, base = gy + top + tall, n = s.steps.length, slot = pw / n, bw = Math.min(56, slot - 10);
    const Y = (p) => base - (p / most) * tall, who = s.stream === "fuel" ? "lq-fuel" : "lq-ox";
    const g = svgEl("g", { class: "lq-stream", "data-stream": s.stream });
    g.append(text(gx, gy + 14, `${s.stream === "fuel" ? "Fuel" : "Oxidizer"}, ${unit}`, "lq-head", "start"), line(gx, base, gx + pw, base, "lq-base"));
    s.steps.forEach((p, k) => {
      const x = gx + slot * k + 0.5 * (slot - bw), hi = Math.max(p.from_Pa, p.to_Pa), lo = Math.min(p.from_Pa, p.to_Pa), y = Y(hi), ht = Math.max(1.5, Y(lo) - Y(hi));
      const doubt = p.validated === false;
      g.append(svgEl("rect", { x, y, width: bw, height: ht, class: `lq-bar ${who} ${p.kind === "level" ? "lq-level" : "lq-loss"}${doubt ? " lq-doubt" : ""}`, "data-step": p.id, "data-from": p.from_Pa, "data-to": p.to_Pa }));
      if (k + 1 < n) g.append(line(x + bw, Y(p.to_Pa), x + slot, Y(p.to_Pa), "lq-link"));
      const v = `${p.kind === "level" ? "" : "−"}${t[s.stream][k]}`, small = slot < wide(v, 6.8);
      g.append(text(x + 0.5 * bw, y - (small && k % 2 ? 19 : 6), v, "lq-bar-text"));
      wrap(p.title, Math.max(8, Math.floor(slot / 6.4))).forEach((w, q) => g.append(text(x + 0.5 * bw, base + 15 + 13 * q, w, "lq-small")));
      if (doubt) g.append(text(x + 0.5 * bw, base + 15 + 13 * wrap(p.title, Math.max(8, Math.floor(slot / 6.4))).length, "not validated", "lq-small lq-warn"));
    });
    el.append(g);
  });
  return el;
}

// ------------------------------------------------------------------ UX-L6: the flow diagram of a pump cycle

/** `d`: results.cycle.diagram, in units of a grid; `t`: texts of the nodes' rows and of the pipes' labels. */
export function cycleSvg(d, t, width) {
  const u = Math.min(width, 800) / d.w, w = d.w * u, el = svg(w, d.h * u + 6, "lq-cycle", "Flow diagram of the pump cycle");
  const who = { oxidizer: "lq-ox", fuel: "lq-fuel", gas: "lq-hot", shaft: "lq-shaft" };
  d.pipes.forEach((p, i) => {
    const pts = p.points.map(([x, y]) => [x * u, y * u]), [ax, ay] = pts[pts.length - 2], [bx, by] = pts[pts.length - 1], n = Math.hypot(bx - ax, by - ay) || 1;
    el.append(svgEl("polyline", { points: pts.map((q) => q.join(",")).join(" "), class: `lq-pipe ${who[p.stream] || "lq-hot"}` }));
    if (p.stream !== "shaft") el.append(arrow(bx, by, (bx - ax) / n, (by - ay) / n, `lq-pipe-tip ${who[p.stream] || "lq-hot"}`, 9));
    if (p.label) el.append(text(p.at[0] * u, p.at[1] * u, [p.label.title, t.pipes[i]].filter(Boolean).join(" "), "lq-small", "start"));
  });
  d.nodes.forEach((o, i) => {
    const x = o.x * u, y = o.y * u, nw = o.w * u, nh = o.h * u, cx = x + 0.5 * nw, g = svgEl("g", { class: `lq-node lq-node-${o.shape} ${who[o.stream] || ""}`, "data-node": o.id });
    if (o.shape === "tank") g.append(svgEl("rect", { x, y, width: nw, height: nh, rx: 0.5 * nh }));
    else if (o.shape === "chamber") g.append(svgEl("path", { d: `M${x} ${y} H${x + nw} V${y + 0.7 * nh} L${cx + 0.22 * nw} ${y + 0.86 * nh} L${cx + 0.36 * nw} ${y + nh} H${cx - 0.36 * nw} L${cx - 0.22 * nw} ${y + 0.86 * nh} L${x} ${y + 0.7 * nh} Z` }));
    else if (o.shape === "turbine") g.append(svgEl("polygon", { points: `${x},${y + 0.14 * nh} ${x + nw},${y} ${x + nw},${y + nh} ${x},${y + 0.86 * nh}` }));
    else g.append(svgEl("rect", { x, y, width: nw, height: nh, rx: o.shape === "pump" ? 0.32 * nh : 4, "stroke-dasharray": o.shape === "jacket" ? "6 3" : null }));
    const rows = t.nodes[i], lh = Math.min(15, nh / (rows.length + 1.35)), first = y + 0.5 * (nh * (o.shape === "chamber" ? 0.78 : 1) - lh * rows.length) + 4;
    g.append(text(cx, first, o.title, "lq-node-title"));
    rows.forEach((r, k) => g.append(text(cx, first + lh * (k + 1), r, "lq-small")));
    el.append(g);
  });
  return el;
}

/** What the colours of a drawing stand for. items: [[class, text]] */
export const legend = (items) => h("div.lq-legend", items.map(([cls, t]) => h("span.lq-key", h(`i.${cls}`, { "aria-hidden": "true" }), t)));
