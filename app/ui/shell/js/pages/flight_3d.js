// Flight page drawings of T23 (UI_SPEC 5.12 UX-F3; FLT-11, FLT-19):
//   track3dView   the 3-D trajectory to scale (one scale on all three axes) over the ground grid: drag to turn, wheel to zoom; with the
//                 keyboard the arrow keys turn it, + and - zoom, Home goes back. Dropped stages' tracks dashed, events marked
//   timelineBar   the sequence of events as a bar: the phases of the flight end to end, every event with its time, for the whole flight
//                 or up to the apogee (where a flight's first seconds are crowded)
// Both only place the sidecar's numbers (POST /v1/flight/track3d, GET /v1/flight/extras).
import { h, icon, cssVar, announce } from "../dom.js";
import { segmented } from "../components/inputs.js";
import { canvasBox, fmt, PALETTE } from "./flight_draw.js";

const HOME = { az: -35, el: 22, zoom: 1 };
const RAD = Math.PI / 180;

export function track3dView({ id, data, height = 460, view = null }) {
  const A = { ...HOME, ...(view || {}) };
  const top = Math.max(data.top_m, 1), ext = Math.max(data.extent_m, data.ring_step_m, 1);
  const label = `3-D trajectory to scale: top ${fmt(top, 4)} m, farthest point ${fmt(data.extent_m, 4)} m from the pad, ${data.events.length} events${data.parts.length ? `, ${data.parts.length} dropped parts` : ""}. `
    + "Arrow keys turn the view, plus and minus zoom, Home resets it.";
  const box = canvasBox(id, label, height, (ctx, w, hh) => {
    const ca = Math.cos(A.az * RAD), sa = Math.sin(A.az * RAD), ce = Math.cos(A.el * RAD), se = Math.sin(A.el * RAD);
    // x East, y North, z up -> screen: turned about the vertical, then tilted
    const flat = ([x, y, z]) => { const u = x * ca - y * sa, d = x * sa + y * ca; return [u, z * ce + d * se]; };
    // the box around everything decides the scale, so that the flight fills the view at any angle
    const g = Math.min(ext, Math.max(data.extent_m, 0.25 * top)) * 1.05;
    const corners = [-g, g].flatMap((x) => [-g, g].map((y) => flat([x, y, 0]))).concat(data.points.map((p) => flat([p[1], p[2], p[3]])), data.parts.flatMap((q) => q.points.map((p) => flat([p[1], p[2], p[3]]))));
    const xs = corners.map((c) => c[0]), ys = corners.map((c) => c[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const s = Math.min((w - 90) / (x1 - x0 || 1), (hh - 64) / (y1 - y0 || 1)) * A.zoom;
    const cx = w / 2 - (s * (x0 + x1)) / 2, cy = hh / 2 + (s * (y0 + y1)) / 2;
    const P = (p) => { const [u, v] = flat(p); return [cx + u * s, cy - v * s]; };
    const line = (pts, col, lw, dash = []) => { ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash); ctx.beginPath(); pts.forEach((p, i) => { const [a, b] = P(p); if (i) ctx.lineTo(a, b); else ctx.moveTo(a, b); }); ctx.stroke(); ctx.setLineDash([]); };
    // ground: grid lines every ring step, North arrow
    const step = data.ring_step_m, n = Math.max(1, Math.min(20, Math.floor(g / step)));
    const grid = cssVar("--plot-grid"), muted = cssVar("--text-muted"), text = cssVar("--text");
    for (let i = -n; i <= n; i++) { line([[i * step, -n * step, 0], [i * step, n * step, 0]], grid, 1); line([[-n * step, i * step, 0], [n * step, i * step, 0]], grid, 1); }
    line([[0, 0, 0], [0, n * step, 0]], cssVar("--border-strong"), 1.5);
    ctx.fillStyle = muted; ctx.textAlign = "center";
    const N = P([0, n * step * 1.06, 0]), E = P([n * step * 1.06, 0, 0]);
    ctx.fillText("N", N[0], N[1] + 4); ctx.fillText("E", E[0], E[1] + 4);
    ctx.textAlign = "left";
    // height scale at the pad
    line([[0, 0, 0], [0, 0, top]], cssVar("--border-strong"), 1, [2, 3]);
    // shadow on the ground, then the dropped parts, then the flight
    line(data.points.map((p) => [p[1], p[2], 0]), muted, 1, [2, 3]);
    data.parts.forEach((q, k) => { if (q.points.length) line(q.points.map((p) => [p[1], p[2], p[3]]), cssVar(PALETTE[1 + (k % (PALETTE.length - 1))]), 1.5, [7, 4]); });
    line(data.points.map((p) => [p[1], p[2], p[3]]), cssVar("--accent"), 2);
    const placed = [];
    const mark = (at, lab, col) => {
      const [a, b] = P(at);
      ctx.fillStyle = col; ctx.beginPath(); ctx.arc(a, b, 3.5, 0, 2 * Math.PI); ctx.fill();
      const wl = ctx.measureText(lab).width;
      let dy = -6;
      while (placed.some((q) => a + 6 < q[0] + q[2] && q[0] < a + 6 + wl && Math.abs(q[1] - (b + dy)) < 12) && dy > -120) dy -= 13;
      const lx = a + 6 + wl > w - 4 ? a - 6 - wl : a + 6;
      placed.push([lx, b + dy, wl]);
      ctx.fillStyle = text; ctx.fillText(lab, lx, b + dy);
    };
    for (const e of data.events) if (["burnout", "separation", "apogee", "deployment", "landing"].includes(e.kind)) mark(e.at, e.label, text);
    data.parts.forEach((q, k) => { const p = q.points[q.points.length - 1]; if (p) mark([p[1], p[2], p[3]], q.name, cssVar(PALETTE[1 + (k % (PALETTE.length - 1))])); });
    ctx.fillStyle = muted;
    ctx.fillText(`Grid ${fmt(step, 4)} m · top ${fmt(top, 4)} m · same scale on all axes`, 10, hh - 10);
  });
  box.tabIndex = 0;
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", label);
  box.classList.add("fl-orbit");
  const turned = () => { A.el = Math.max(0, Math.min(90, A.el)); A.az = ((A.az + 540) % 360) - 180; A.zoom = Math.max(0.5, Math.min(20, A.zoom)); box.dataset.az = A.az.toFixed(1); box.dataset.el = A.el.toFixed(1); box.dataset.zoom = A.zoom.toFixed(2); box.repaint(); };
  box.dataset.az = A.az.toFixed(1); box.dataset.el = A.el.toFixed(1); box.dataset.zoom = A.zoom.toFixed(2);
  let from = null;
  box.addEventListener("pointerdown", (e) => { from = [e.clientX, e.clientY, A.az, A.el]; box.setPointerCapture(e.pointerId); });
  box.addEventListener("pointermove", (e) => { if (!from) return; A.az = from[2] + (e.clientX - from[0]) * 0.5; A.el = from[3] + (e.clientY - from[1]) * 0.4; turned(); });
  for (const n of ["pointerup", "pointercancel"]) box.addEventListener(n, () => { from = null; });
  box.addEventListener("wheel", (e) => { e.preventDefault(); A.zoom *= e.deltaY > 0 ? 0.85 : 1.18; turned(); }, { passive: false });
  box.addEventListener("keydown", (e) => {
    const k = { ArrowLeft: ["az", -10], ArrowRight: ["az", 10], ArrowUp: ["el", 10], ArrowDown: ["el", -10] }[e.key];
    if (k) A[k[0]] += k[1];
    else if (e.key === "+" || e.key === "=") A.zoom *= 1.25;
    else if (e.key === "-") A.zoom *= 0.8;
    else if (e.key === "Home") Object.assign(A, HOME);
    else return;
    e.preventDefault();
    turned();
    announce(`Turned ${Math.round(A.az)}, tilted ${Math.round(A.el)} degrees, zoom ${A.zoom.toFixed(1)}`);
  });
  box.view = A;
  return box;
}

const PHASE = { rail: "--plot-4", burn: "--warning", coast: "--accent", descent: "--danger", drogue: "--plot-3", main: "--success" };

/** FLT-19. `timeline` as GET /v1/flight/extras gives it: {events, phases, parts, t_end_s}. */
export function timelineBar({ id, timeline }) {
  const el = h("div.fl-timeline", { id });
  const apo = timeline.events.find((e) => e.kind === "apogee");
  let ascent = !!apo && apo.t_s < 0.35 * timeline.t_end_s;
  const host = h("div");
  const sw = segmented({ label: "Part of the flight shown", small: true, value: ascent ? "ascent" : "all", options: [["ascent", "Up to apogee"], ["all", "Whole flight"]], onChange: (v) => { ascent = v === "ascent"; draw(); } });
  sw.id = `${id}-span`;
  function draw() {
    const end = Math.max(ascent && apo ? apo.t_s * 1.06 : timeline.t_end_s, 1e-6);
    const evs = timeline.events.filter((e) => e.t_s <= end);
    const label = `Sequence of events, ${ascent ? "up to the apogee" : "whole flight"}: ${evs.map((e) => `${e.label} ${fmt(e.t_s, 4)} s`).join(", ")}`;
    const L = 12, R = 12, y = 26, bh = 18, row = 14;
    // The labels below the bar, the latest event first: each takes the first row where it ends before the labels already there begin. So no label
    // covers another, and an event's line down to its label passes only labels that begin to the right of it.
    const place = (ctx, w) => {
      const rows = [], out = [];
      for (const e of [...evs].reverse()) {
        const x = L + (e.t_s / end) * (w - L - R), t = `${e.label} ${fmt(e.t_s, 4)} s`, tw = ctx.measureText(t).width;
        const lx = Math.max(L, Math.min(x + 3, w - R - tw));
        let r = rows.findIndex((q) => lx + tw + 8 <= q);
        if (r < 0) r = rows.length;
        rows[r] = lx;
        out.push({ x, t, lx, tw, r, ty: y + bh + row + r * row });
      }
      return out;
    };
    const cv = canvasBox(`${id}-c`, label, (ctx, w) => Math.max(100, y + bh + 8 + row * (1 + Math.max(0, ...place(ctx, w).map((q) => q.r)))), (ctx, w) => {
      const W = w - L - R;
      const px = (t) => L + (t / end) * W;
      const muted = cssVar("--text-muted"), text = cssVar("--text");
      for (const p of timeline.phases) {
        if (p.t0_s >= end) continue;
        const a = px(p.t0_s), b = px(Math.min(p.t1_s, end));
        ctx.fillStyle = cssVar(PHASE[p.kind] || "--border-strong"); ctx.globalAlpha = 0.35; ctx.fillRect(a, y, Math.max(1, b - a), bh); ctx.globalAlpha = 1;
        ctx.strokeStyle = cssVar(PHASE[p.kind] || "--border-strong"); ctx.lineWidth = 1; ctx.strokeRect(a + 0.5, y + 0.5, Math.max(1, b - a) - 1, bh - 1);
        const tw = ctx.measureText(p.label).width;
        if (tw + 8 < b - a) { ctx.fillStyle = text; ctx.fillText(p.label, a + (b - a - tw) / 2, y + 13); }
      }
      const labels = place(ctx, w);
      ctx.strokeStyle = muted; ctx.lineWidth = 1;
      for (const q of labels) { ctx.beginPath(); ctx.moveTo(q.x, y - 5); ctx.lineTo(q.x, q.ty - 4); ctx.stroke(); }
      for (const q of labels) { ctx.clearRect(q.lx - 1, q.ty - 10, q.tw + 2, 13); ctx.fillStyle = text; ctx.fillText(q.t, q.lx, q.ty); }     // a line that would cross a label stops at it
      el.labels = labels.map((q) => ({ text: q.t, left: q.lx, right: q.lx + q.tw, top: q.ty - 10, bottom: q.ty + 3 }));
      ctx.fillStyle = muted; ctx.fillText("0 s", L, 14); ctx.textAlign = "right"; ctx.fillText(`${fmt(end, 3)} s`, w - R, 14); ctx.textAlign = "left";
    });
    host.replaceChildren(cv);
    el.dataset.events = String(evs.length);
  }
  draw();
  el.append(...[h("div.fl-tl-head", apo ? sw : null), host,
    timeline.parts.length ? h("p.muted.small", icon("layers"), ` Dropped: ${timeline.parts.map((p) => `${p.name} at ${fmt(p.t_separation_s, 4)} s, on the ground at ${fmt(p.t_landing_s, 4)} s (estimate)`).join("; ")}.`) : null].filter(Boolean));
  return el;
}
