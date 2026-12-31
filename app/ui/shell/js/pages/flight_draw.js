// Flight page drawings (T15; UI_SPEC 5.12 UX-F3, UX-F4, 5.22 UX-MP1; A20). Canvas views that place the sidecar's numbers:
//   trajectoryView  altitude against horizontal distance from the pad, both axes to the same scale, events marked
//   groundView      the ground track on an offline grid: range rings (spacing from the sidecar), compass rose, scale bar, North up,
//                   centred on the pad; nominal track, apogee, landing point, failure-mode impact points (6-DOF filled, 3-DOF
//                   open). No map tiles are ever fetched (A20); a user-supplied MBTiles/GeoTIFF background arrives later
//                   T16 (UX-MC3, MC-05): an optional overlay for the Monte Carlo landing map: every run's landing point, the
//                   1/2/3 sigma and 95 % ellipses, the launch-field polygon (and one being drawn: a click adds a corner), the
//                   live points of a running Monte Carlo; the nominal track and failure-mode points come from the overlay too
//   windRose, profileView  small previews of the wind table and the sampled profile (UX-F1 Wind layers)
//   xyPlot          the plot builder's view when X is not time: any variable against any other, events marked on the path
// Colours come from the theme tokens; every canvas has a text alternative (UX-A3) and redraws on resize and theme change.
import { h, cssVar } from "../dom.js";
import { onPrefs } from "../prefs.js";

export const PALETTE = ["--accent", "--plot-1", "--plot-2", "--plot-3", "--plot-4", "--plot-5", "--plot-6"];
const DASHES = [[], [7, 4], [2, 3], [10, 3, 2, 3]];
export const fmt = (v, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : String(+Number(v).toPrecision(n)));

function niceStep(span, n = 6) {
  const s0 = span / n;
  const mag = 10 ** Math.floor(Math.log10(s0 || 1));
  return [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= s0) || 10 * mag;
}

/** A canvas that draws itself with draw(ctx, w, h) at the device pixel ratio, again on resize and on theme change. height: pixels, or
 *  height(ctx, w) for a drawing whose height follows from its width. */
export function canvasBox(id, label, height, draw, cls = "fl-canvas") {
  const c = h("canvas", { role: "img", "aria-label": label });
  const own = typeof height === "function";
  const box = h(`div.${cls}`, { id, style: own ? "" : `height:${height}px` }, c);
  const paint = () => {
    const r = window.devicePixelRatio || 1;
    const w = Math.max(120, box.clientWidth || 480);
    const ctx = c.getContext("2d"), font = `11px ${cssVar("--font-mono") || "monospace"}`;
    ctx.font = font;
    const tall = own ? height(ctx, w) : height;
    if (own) box.style.height = `${tall}px`;
    c.width = Math.round(w * r);
    c.height = Math.round(tall * r);
    c.style.width = `${w}px`;
    c.style.height = `${tall}px`;
    ctx.setTransform(r, 0, 0, r, 0, 0);
    ctx.clearRect(0, 0, w, tall);
    ctx.font = font;
    draw(ctx, w, tall);
    box.dataset.painted = String((+box.dataset.painted || 0) + 1);
  };
  const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => paint()) : null;
  if (ro) ro.observe(box);
  const off = onPrefs((_, changed) => { if (changed.includes("theme") || changed.includes("accent") || changed.includes("zoom")) paint(); });
  requestAnimationFrame(paint);
  box.repaint = paint;
  box.dispose = () => { if (ro) ro.disconnect(); off(); };
  return box;
}

function interp(ts, ys, t) {
  if (!ts || !ts.length) return NaN;
  if (t <= ts[0]) return ys[0];
  if (t >= ts[ts.length - 1]) return ys[ys.length - 1];
  let lo = 0, hi = ts.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (ts[m] <= t) lo = m; else hi = m; }
  const w = (t - ts[lo]) / (ts[hi] - ts[lo] || 1);
  return ys[lo] + w * (ys[hi] - ys[lo]);
}

function axes(ctx, X0, Y0, W, H, xr, yr, xLabel, yLabel) {
  const muted = cssVar("--text-muted"), grid = cssVar("--plot-grid");
  ctx.strokeStyle = grid; ctx.fillStyle = muted; ctx.lineWidth = 1;
  let sx = niceStep(xr[1] - xr[0]);
  const sy = niceStep(yr[1] - yr[0]), wide = ctx.measureText(fmt(xr[1], 4)).width + 10;
  while ((sx / (xr[1] - xr[0])) * W < wide && sx < xr[1] - xr[0]) sx *= 2;          // a narrow plot: fewer labels, none over another
  const px = (x) => X0 + ((x - xr[0]) / (xr[1] - xr[0])) * W;
  const py = (y) => Y0 + H - ((y - yr[0]) / (yr[1] - yr[0])) * H;
  ctx.textAlign = "center";
  for (let x = Math.ceil(xr[0] / sx) * sx; x <= xr[1] + 1e-9; x += sx) {
    ctx.beginPath(); ctx.moveTo(px(x), Y0); ctx.lineTo(px(x), Y0 + H); ctx.stroke();
    ctx.fillText(fmt(x, 4), px(x), Y0 + H + 14);
  }
  ctx.textAlign = "right";
  for (let y = Math.ceil(yr[0] / sy) * sy; y <= yr[1] + 1e-9; y += sy) {
    ctx.beginPath(); ctx.moveTo(X0, py(y)); ctx.lineTo(X0 + W, py(y)); ctx.stroke();
    ctx.fillText(fmt(y, 4), X0 - 4, py(y) + 4);
  }
  ctx.textAlign = "center";
  ctx.fillText(xLabel, Math.max(X0 + W / 2, ctx.measureText(xLabel).width / 2 + 2), Y0 + H + 30);
  ctx.save(); ctx.translate(12, Y0 + H / 2); ctx.rotate(-Math.PI / 2); ctx.fillText(yLabel, 0, 0); ctx.restore();
  ctx.textAlign = "left";
  return { px, py };
}

/** UX-F3: altitude against horizontal distance from the pad, to scale (equal metres per pixel on both axes). */
export function trajectoryView({ id, result, height = 380 }) {
  const tr = result.trajectory;
  const label = `Trajectory to scale: apogee ${fmt(result.summary.apogee_agl_m, 4)} m, landing ${fmt(result.summary.landing_distance_m, 4)} m from the pad`;
  return canvasBox(id, label, height, (ctx, w, hh) => {
    const rng = tr.range.map((v) => (v === null ? NaN : v)), alt = tr.altitude.map((v) => (v === null ? NaN : v));
    const L = 58, R = 16, T = 14, B = 40;
    const W0 = w - L - R, H0 = hh - T - B;
    const xmax = Math.max(1, ...rng.filter(Number.isFinite)), ymax = Math.max(1, ...alt.filter(Number.isFinite));
    const scale = Math.min(W0 / (xmax * 1.08), H0 / (ymax * 1.08));            // m -> px, one scale for both axes
    const W = Math.max(40, xmax * 1.08 * scale), H = Math.max(40, ymax * 1.08 * scale);
    const { px, py } = axes(ctx, L, T + (H0 - H), W, H, [0, xmax * 1.08], [0, ymax * 1.08], "Distance from the pad (m), to scale", "Altitude AGL (m)");
    ctx.strokeStyle = cssVar("--accent"); ctx.lineWidth = 2; ctx.setLineDash([]);
    ctx.beginPath();
    let first = true;
    rng.forEach((x, i) => { if (!Number.isFinite(x) || !Number.isFinite(alt[i])) return; if (first) { ctx.moveTo(px(x), py(alt[i])); first = false; } else ctx.lineTo(px(x), py(alt[i])); });
    ctx.stroke();
    ctx.fillStyle = cssVar("--text");
    const placed = [];
    for (const e of result.events) {
      if (!["apogee", "burnout", "drogue", "main", "intermediate", "landing"].includes(e.kind)) continue;
      const x = interp(tr.t, rng, e.t_s), y = interp(tr.t, alt, e.t_s);
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      const X = px(x), Y = py(y);
      ctx.beginPath(); ctx.arc(X, Y, 3.5, 0, 2 * Math.PI); ctx.fill();
      let dy = -6;                                                   // stack labels of events that fall on one spot
      while (placed.some(([a, b]) => Math.abs(a - X) < 60 && Math.abs(b - (Y + dy)) < 12)) dy -= 13;
      placed.push([X, Y + dy]);
      ctx.fillText(e.label, X + 6, Y + dy);
    }
  });
}

/** UX-MP1 (A20): the ground track on an offline grid with range rings, compass rose and scale bar, centred on the pad.
 *  T16: `overlay` = {ground: {extent_m, ring_step_m}, track, landing_m, apogee_m, failure: [{title, impact_6dof_m, impact_3dof_m}],
 *  points: [[i, x, y]], live: [[i, x, y]], ellipses: [{key, label, polygon}], field: [[x, y]], draft: [[x, y]], highlight}, and
 *  `onPick(x, y)` (metres East, North) for drawing the field. */
export function groundView({ id, result, small = false, height, overlay = null, onPick = null, label: given = null, trackers = [] }) {
  const hgt = height || (small ? 190 : 420);
  const g = result ? result.ground : overlay && overlay.ground ? overlay.ground : { extent_m: 100, ring_step_m: 20 };
  const fm = result && result.failure ? result.failure.modes || [] : [];
  const label = given || (result ? `Ground track, North up: landing ${fmt(result.summary.landing_distance_m, 4)} m at bearing ${fmt(result.summary.landing_bearing_deg)} deg; `
    + `${fm.filter((m) => m["6dof"]).length} failure-mode impact points; range rings every ${fmt(g.ring_step_m)} m${trackers.map((q) => `; ${q.name} landed ${fmt(Math.hypot(...q.landing_m), 4)} m away`).join("")}` : "Launch site: offline grid with range rings");
  let toM = null;
  const box = canvasBox(id, label, hgt, (ctx, w, hh) => {
    const cx = w / 2, cy = hh / 2;
    const ext = Math.max(g.extent_m * 1.15, g.ring_step_m, ...trackers.map((q) => Math.min(Math.hypot(...q.landing_m), 10 * g.extent_m) * 1.15));
    const s = (Math.min(w, hh) / 2 - 14) / ext;                                // m -> px
    const P = (x, y) => [cx + x * s, cy - y * s];
    toM = (px, py) => [(px - cx) / s, (cy - py) / s];
    const muted = cssVar("--text-muted"), grid = cssVar("--plot-grid"), strong = cssVar("--border-strong");
    ctx.strokeStyle = grid; ctx.lineWidth = 1;
    const step = g.ring_step_m;
    for (let x = -Math.floor(ext / step) * step; x <= ext; x += step) {
      ctx.beginPath(); ctx.moveTo(...P(x, -ext)); ctx.lineTo(...P(x, ext)); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(...P(-ext, x)); ctx.lineTo(...P(ext, x)); ctx.stroke();
    }
    ctx.strokeStyle = strong; ctx.fillStyle = muted;
    for (let r = step; r <= ext; r += step) {
      ctx.beginPath(); ctx.arc(cx, cy, r * s, 0, 2 * Math.PI); ctx.stroke();
      if (!small || r === step) ctx.fillText(`${fmt(r, 4)} m`, cx + r * s * Math.SQRT1_2 + 2, cy - r * s * Math.SQRT1_2 - 2);
    }
    // compass rose (North up) and scale bar
    const rx = w - 26, ry = 28;
    ctx.strokeStyle = cssVar("--text"); ctx.fillStyle = cssVar("--text"); ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(rx, ry + 14); ctx.lineTo(rx, ry - 14); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(rx, ry - 16); ctx.lineTo(rx - 5, ry - 6); ctx.lineTo(rx + 5, ry - 6); ctx.closePath(); ctx.fill();
    ctx.textAlign = "center"; ctx.fillText("N", rx, ry + 26); ctx.textAlign = "left";
    const bar = step * s;
    ctx.beginPath(); ctx.moveTo(10, hh - 12); ctx.lineTo(10 + bar, hh - 12); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(10, hh - 16); ctx.lineTo(10, hh - 8); ctx.moveTo(10 + bar, hh - 16); ctx.lineTo(10 + bar, hh - 8); ctx.stroke();
    ctx.fillText(`${fmt(step, 4)} m`, 14 + bar, hh - 9);
    // the pad
    ctx.fillStyle = cssVar("--text"); ctx.beginPath(); ctx.arc(cx, cy, 3, 0, 2 * Math.PI); ctx.fill();
    if (overlay) { drawOverlay(ctx, overlay, P, s, muted); return; }
    if (!result) { ctx.fillStyle = muted; ctx.fillText("Pad", cx + 6, cy - 6); return; }
    const tr = result.trajectory;
    ctx.strokeStyle = cssVar("--accent"); ctx.lineWidth = 2; ctx.beginPath();
    let first = true;
    tr.x_east.forEach((x, i) => { const y = tr.y_north[i]; if (x === null || y === null) return; const [a, b] = P(x, y); if (first) { ctx.moveTo(a, b); first = false; } else ctx.lineTo(a, b); });
    ctx.stroke();
    const pt = (x, y, col, open, lab) => {
      const [a, b] = P(x, y);
      ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(a, b, 4.5, 0, 2 * Math.PI); if (open) ctx.stroke(); else ctx.fill();
      if (lab && !small) { ctx.fillStyle = cssVar("--text"); ctx.fillText(lab, a + 7, b + 4); }
    };
    if (result.apogee_m) pt(result.apogee_m[0], result.apogee_m[1], cssVar("--info"), true, "Apogee");
    pt(result.landing.x_m, result.landing.y_m, cssVar("--success"), false, "Landing");
    fm.forEach((m, k) => {
      const col = cssVar(PALETTE[(k + 1) % PALETTE.length]);
      if (m["6dof"] && m["6dof"].impact_m) pt(m["6dof"].impact_m[0], m["6dof"].impact_m[1], col, false, m.title);
      if (m["3dof"] && m["3dof"].impact_m) pt(m["3dof"].impact_m[0], m["3dof"].impact_m[1], col, true, null);
    });
    trackers.forEach((q) => {                                              // T23 (FLT-22): where a tracker says the rocket really landed
      const [a, b] = P(q.landing_m[0], q.landing_m[1]);
      ctx.strokeStyle = cssVar("--text"); ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(a - 5, b - 5); ctx.lineTo(a + 5, b + 5); ctx.moveTo(a - 5, b + 5); ctx.lineTo(a + 5, b - 5); ctx.stroke();
      if (!small) { ctx.fillStyle = cssVar("--text"); ctx.fillText(`${q.name} (tracker)`, a + 8, b + 4); }
    });
    if (!small && fm.length) { ctx.fillStyle = muted; ctx.fillText("Failure modes: filled = 6-DOF, open = 3-DOF footprint", 10, 16); }
  }, small ? "fl-canvas fl-ground-small" : "fl-canvas");
  if (onPick) {
    box.classList.add("fl-pick");
    box.addEventListener("click", (e) => {
      if (!toM) return;
      const r = box.getBoundingClientRect();
      const [x, y] = toM(e.clientX - r.left, e.clientY - r.top);
      onPick(x, y);
    });
  }
  box.toMetres = (px, py) => (toM ? toM(px, py) : null);
  return box;
}

const ELLIPSE_DASH = { "1sigma": [], "2sigma": [6, 3], "95": [2, 3], "3sigma": [10, 3, 2, 3] };

/** T16 (UX-MC3): the Monte Carlo layers of the landing map, on the same scale as the grid. */
function drawOverlay(ctx, o, P, s, muted) {
  // Labels are placed after all the marks, each in the first free slot near its anchor, so
  // clustered failure-mode points and nested ellipses never print on top of one another.
  const labels = [];
  const label = (text, a, b, side) => labels.push({ text, a, b, side });
  const path = (pts, close) => { ctx.beginPath(); pts.forEach(([x, y], k) => { const [a, b] = P(x, y); if (k) ctx.lineTo(a, b); else ctx.moveTo(a, b); }); if (close) ctx.closePath(); };
  // the launch field (MC-05), drawn first so everything else sits on top
  if (o.field && o.field.length >= 3) {
    path(o.field, true);
    ctx.fillStyle = cssVar("--success-bg") || "rgba(0,160,80,0.08)"; ctx.globalAlpha = 0.5; ctx.fill(); ctx.globalAlpha = 1;
    ctx.strokeStyle = cssVar("--success"); ctx.lineWidth = 2; ctx.setLineDash([]); ctx.stroke();
  }
  if (o.draft && o.draft.length) {
    path(o.draft, false);
    ctx.strokeStyle = cssVar("--warning"); ctx.lineWidth = 2; ctx.setLineDash([5, 4]); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = cssVar("--warning");
    o.draft.forEach(([x, y]) => { const [a, b] = P(x, y); ctx.fillRect(a - 3, b - 3, 6, 6); });
  }
  // the nominal track
  if (o.track && o.track.length) {
    path(o.track, false);
    ctx.strokeStyle = cssVar("--accent"); ctx.lineWidth = 2; ctx.setLineDash([]); ctx.stroke();
  }
  // landing points of the runs (and of a running Monte Carlo)
  const dot = (x, y, r) => { const [a, b] = P(x, y); ctx.beginPath(); ctx.arc(a, b, r, 0, 2 * Math.PI); ctx.fill(); };
  ctx.fillStyle = cssVar("--plot-2"); ctx.globalAlpha = 0.55;
  for (const p of o.points || []) dot(p[1], p[2], 2.2);
  ctx.fillStyle = cssVar("--plot-3"); ctx.globalAlpha = 0.8;
  for (const p of o.live || []) dot(p[1], p[2], 2.6);
  ctx.globalAlpha = 1;
  // ellipses
  for (const e of o.ellipses || []) {
    path(e.polygon, true);
    ctx.strokeStyle = e.key === o.highlight ? cssVar("--danger") : cssVar("--text"); ctx.lineWidth = e.key === o.highlight ? 2.2 : 1.4;
    ctx.setLineDash(ELLIPSE_DASH[e.key] || []); ctx.stroke(); ctx.setLineDash([]);
    const top = e.polygon.reduce((m, q) => (q[1] > m[1] ? q : m), e.polygon[0]);
    const [a, b] = P(top[0], top[1]);
    label(e.label, a, b, "up");
  }
  // nominal landing, apogee and failure-mode impact points (FLT-17)
  const pt = (x, y, col, open, lab) => {
    const [a, b] = P(x, y);
    ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(a, b, 4.5, 0, 2 * Math.PI); if (open) ctx.stroke(); else ctx.fill();
    if (lab) label(lab, a, b, "right");
  };
  if (o.apogee_m && o.apogee_m[0] !== null) pt(o.apogee_m[0], o.apogee_m[1], cssVar("--info"), true, "Apogee");
  if (o.landing_m && o.landing_m[0] !== null) pt(o.landing_m[0], o.landing_m[1], cssVar("--success"), false, "Nominal landing");
  (o.failure || []).forEach((m, k) => {
    const col = cssVar(PALETTE[(k + 1) % PALETTE.length]);
    if (m.impact_6dof_m) pt(m.impact_6dof_m[0], m.impact_6dof_m[1], col, false, m.title);
    if (m.impact_3dof_m) pt(m.impact_3dof_m[0], m.impact_3dof_m[1], col, true, null);
  });
  // keep clear of the range-ring labels the grid has already printed
  const avoid = [];
  const g = o.ground || {};
  if (g.ring_step_m > 0) {
    const [cx, cy] = P(0, 0), ext = Math.max(g.extent_m * 1.15, g.ring_step_m);
    for (let r = g.ring_step_m; r <= ext; r += g.ring_step_m) {
      const t = `${fmt(r, 4)} m`;
      avoid.push({ x: cx + r * s * Math.SQRT1_2 + 2, y: cy - r * s * Math.SQRT1_2 - 13, w: ctx.measureText(t).width + 2, h: 13 });
    }
  }
  placeLabels(ctx, labels, avoid);
  ctx.fillStyle = muted;
  ctx.fillText(o.key || "Dots: landing points of the runs · lines: 1σ, 2σ, 95 %, 3σ ellipses · failure modes: filled 6-DOF, open 3-DOF", 10, 16);
}

/** Greedy label placement: try slots stepping away from the anchor (alternately below and
 *  above, then on the other side) and take the first that overlaps no placed label; a label
 *  moved off its anchor gets a thin leader line. */
function placeLabels(ctx, labels, avoid = []) {
  const H = 13, placed = [...avoid];
  const cw = ctx.canvas.clientWidth || ctx.canvas.width, ch = ctx.canvas.clientHeight || ctx.canvas.height;
  const hit = (r) => r.x < 2 || r.x + r.w > cw - 2 || r.y < 22 || r.y + r.h > ch - 2
    || placed.some((q) => r.x < q.x + q.w && q.x < r.x + r.w && r.y < q.y + q.h && q.y < r.y + r.h);
  for (const L of labels) {
    const w = ctx.measureText(L.text).width + 4;
    const base = L.side === "up" ? [L.a + 4, L.b - 4 - H] : [L.a + 7, L.b - H / 2];
    let best = null;
    for (let k = 0; k < 24 && !best; k++) {
      const step = Math.ceil(k / 2) * (k % 2 ? 1 : -1) * H;
      for (const left of [false, true]) {
        const x = left ? L.a - 7 - w : base[0], y = base[1] + step;
        const r = { x, y, w, h: H };
        if (!hit(r)) { best = r; break; }
      }
    }
    if (!best) best = { x: base[0], y: base[1], w, h: H };
    placed.push(best);
    const cy = best.y + H / 2;
    if (Math.abs(cy - (L.side === "up" ? L.b - 4 - H / 2 : L.b)) > H / 2 || best.x < L.a) {
      ctx.strokeStyle = cssVar("--text-muted") || "#888"; ctx.lineWidth = 0.75; ctx.setLineDash([]);
      ctx.beginPath(); ctx.moveTo(L.a, L.b); ctx.lineTo(best.x < L.a ? best.x + w - 2 : best.x, cy); ctx.stroke();
    }
    ctx.fillStyle = cssVar("--surface-1") || "rgba(0,0,0,0)"; ctx.globalAlpha = 0.75; ctx.fillRect(best.x - 1, best.y, w, H); ctx.globalAlpha = 1;
    ctx.fillStyle = cssVar("--text"); ctx.textBaseline = "middle"; ctx.fillText(L.text, best.x + 1, cy); ctx.textBaseline = "alphabetic";
  }
}

/** UX-F1: wind rose of the table's levels (arrow towards where the wind blows, length by speed). */
export function windRose({ id, levels }) {
  const label = levels.length ? `Wind rose: ${levels.map((l) => `${fmt(l.speed_m_s)} m/s from ${fmt(l.from_deg)} deg at ${fmt(l.height_agl_m)} m`).join("; ")}` : "Wind rose: calm";
  return canvasBox(id, label, 140, (ctx, w, hh) => {
    const cx = Math.min(w, 150) / 2, cy = hh / 2, R = Math.min(cx, cy) - 14;
    ctx.strokeStyle = cssVar("--border-strong"); ctx.fillStyle = cssVar("--text-muted");
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, 2 * Math.PI); ctx.stroke();
    ctx.textAlign = "center"; ctx.fillText("N", cx, cy - R - 3); ctx.textAlign = "left";
    const vmax = Math.max(1, ...levels.map((l) => l.speed_m_s));
    levels.forEach((l, k) => {
      const to = ((l.from_deg + 180) % 360) * Math.PI / 180;
      const len = (l.speed_m_s / vmax) * R;
      ctx.strokeStyle = cssVar(PALETTE[k % PALETTE.length]); ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + Math.sin(to) * len, cy - Math.cos(to) * len); ctx.stroke();
    });
    if (!levels.length) { ctx.fillText("calm", cx - 12, cy + 4); }
  }, "fl-canvas fl-rose");
}

/** UX-F1: wind speed against height above ground (the sampled profile). */
export function profileView({ id, profile }) {
  const hs = profile.height_agl_m, sp = profile.speed_m_s;
  const label = `Wind profile: ${fmt(Math.max(...sp))} m/s at most up to ${fmt(Math.max(...hs), 4)} m`;
  return canvasBox(id, label, 140, (ctx, w, hh) => {
    const L = 44, B = 30, T = 8, R = 8;
    const W = w - L - R, H = hh - T - B;
    const { px, py } = axes(ctx, L, T, W, H, [0, Math.max(1, ...sp) * 1.1], [0, Math.max(1, ...hs)], "Speed (m/s)", "AGL (m)");
    ctx.strokeStyle = cssVar("--accent"); ctx.lineWidth = 2; ctx.beginPath();
    hs.forEach((z, i) => { if (i === 0) ctx.moveTo(px(sp[i]), py(z)); else ctx.lineTo(px(sp[i]), py(z)); });
    ctx.stroke();
  }, "fl-canvas fl-profile");
}

/** UX-F4 with X other than time: each Y series against X along the flight; events marked on the first series' path. */
export function xyPlot({ id, title, x, series, height = 360, marks = [], t = [] }) {
  const label = `${title}. Use the CSV export of the time plot for the values.`;
  const box = canvasBox(`${id}-c`, label, height, (ctx, w, hh) => {
    const L = 64, R = 16, T = 12, B = 42;
    const W = w - L - R, H = hh - T - B;
    const xs = x.values.filter(Number.isFinite), ys = series.flatMap((s) => s.values.filter(Number.isFinite));
    if (!xs.length || !ys.length) return;
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    if (x1 === x0) x1 = x0 + 1;
    if (y1 === y0) y1 = y0 + 1;
    const yLab = series.length === 1 ? `${series[0].label} (${series[0].unit})` : series.map((s) => s.label).join(", ");
    const { px, py } = axes(ctx, L, T, W, H, [x0, x1], [y0, y1], `${x.label}${x.unit ? ` (${x.unit})` : ""}`, yLab);
    series.forEach((s, k) => {
      ctx.strokeStyle = cssVar(PALETTE[k % PALETTE.length]); ctx.setLineDash(DASHES[k % DASHES.length]); ctx.lineWidth = k ? 1.5 : 2;
      ctx.beginPath();
      let first = true;
      s.values.forEach((v, i) => { const xv = x.values[i]; if (!Number.isFinite(v) || !Number.isFinite(xv)) { first = true; return; } if (first) { ctx.moveTo(px(xv), py(v)); first = false; } else ctx.lineTo(px(xv), py(v)); });
      ctx.stroke();
    });
    ctx.setLineDash([]);
    const s0 = series[0];
    marks.forEach((m, k) => {
      const xv = interp(t, x.values, m.t), yv = interp(t, s0.values, m.t);
      if (!Number.isFinite(xv) || !Number.isFinite(yv)) return;
      ctx.fillStyle = m.warning ? cssVar("--warning") : cssVar("--text");
      ctx.beginPath(); ctx.arc(px(xv), py(yv), 3.5, 0, 2 * Math.PI); ctx.fill();
      ctx.fillText(m.label, px(xv) + 5, py(yv) - 5 - (k % 3) * 12);
    });
  });
  const legend = h("div.fl-legend", series.map((s, k) => h("span.fl-legend-item", h("i", { style: `background:${cssVar(PALETTE[k % PALETTE.length])}` }), `${s.label} (${s.unit})`)));
  return { el: h("figure.plot.fl-xy", { id }, h("figcaption.plot-head", h("span.plot-title", title)), box, legend) };
}
