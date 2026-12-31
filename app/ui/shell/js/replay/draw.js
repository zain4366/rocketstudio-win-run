// The launch replay's picture (FLT-12, UX-F5; ADR-034 decision 13): sky, ground, rail, path, smoke, flame, parachutes and the HUD on a 2-D canvas, with the
// Rocket Designer's own 3-D view as the rocket in the middle. All of it is to scale with one camera. The rocket is never enlarged: where it
// would be shorter than MARKER points it is a marker with its name. drawReplay(ctx, w, h, ...) is a function of its arguments only, so a video
// frame and the screen at the same time, camera and size are the same picture.
import { add, sub, dot, cross, len, unit, lerp, smooth, at, placeAt, point, grainAt } from "./state.js";
import { project, scaleAt } from "./camera.js";

export const MARKER = 14;                                      // points: shorter rockets are drawn as a marker
const TAU = 2 * Math.PI, PUFFS = 42, PUFF_LIFE = 7;
const FONT = '"Inter", system-ui, sans-serif';

// ------------------------------------------------------------------ colours (tokens, read once per theme)
const probe = () => { const c = document.createElement("canvas"); c.width = c.height = 1; return c.getContext("2d", { willReadFrequently: true }); };
export function readColors() {
  const g = probe(), el = document.createElement("span");
  el.style.display = "none";
  document.body.append(el);
  const rgb = (token) => { el.style.color = `var(${token})`; g.clearRect(0, 0, 1, 1); g.fillStyle = getComputedStyle(el).color; g.fillRect(0, 0, 1, 1); const d = g.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2]]; };
  const C = {};
  for (const [k, t] of Object.entries({ top: "--sky-top", low: "--sky-low", ground: "--sky-ground", grid: "--sky-grid", smoke: "--sky-smoke", core: "--flame-core", mid: "--flame-mid", edge: "--flame-edge", text: "--text", muted: "--text-muted",
    panel: "--surface-1", path: "--accent", rest: "--text-muted", rail: "--text-muted", canopy: "--dom-recovery", grain: "--drw-grain", grainLine: "--drw-grain-line", metal: "--drw-case", metalLine: "--drw-case-line", nozzle: "--drw-nozzle",
    port: "--drw-port" })) C[k] = rgb(t);
  el.remove();
  return C;
}
const css = (c, a = 1) => `rgba(${c[0]}, ${c[1]}, ${c[2]}, ${a})`;
const hexed = (s) => { const m = /^#([0-9a-f]{6})$/i.exec(s || ""); if (!m) return null; const n = parseInt(m[1], 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
const blend = (a, b, f) => [0, 1, 2].map((k) => Math.round(a[k] + (b[k] - a[k]) * f));

// ------------------------------------------------------------------ sky and ground
function backdrop(ctx, w, h, cam, R, C) {
  const s = (cam.f * h) / 2, d = -cam.back[2], a = cam.right[2], b = cam.up[2];
  // a point of the picture (X right, Y up, from the middle, in units of the lens) sees the ground where a X + b Y + d < 0
  const g = Math.hypot(a, b) || 1e-9, off = (-d / g) * s, nx = a / g, ny = b / g;                      // the horizon: nx X + ny Y = off
  const cx = w / 2, cy = h / 2, hx = cx + nx * off, hy = cy - ny * off, span = Math.max(h, w) * 1.1;
  const sky = ctx.createLinearGradient(hx, hy, hx + nx * span, hy - ny * span);
  sky.addColorStop(0, css(C.low));
  sky.addColorStop(1, css(C.top));
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, w, h);
  if (cam.eye[2] <= R.ground) return;
  const big = 4 * (w + h) + Math.abs(off), tx = ny, ty = nx;                                            // along the horizon in picture axes (y down)
  const near = ctx.createLinearGradient(hx, hy, hx - nx * span, hy + ny * span), back = blend(C.ground, C.low, 0.55);
  near.addColorStop(0, css(back));
  near.addColorStop(0.35, css(C.ground));
  near.addColorStop(1, css(C.ground));
  ctx.fillStyle = near;
  ctx.beginPath();
  ctx.moveTo(hx - tx * big, hy - ty * big);
  ctx.lineTo(hx + tx * big, hy + ty * big);
  ctx.lineTo(hx + tx * big - nx * 2 * big, hy + ty * big + ny * 2 * big);
  ctx.lineTo(hx - tx * big - nx * 2 * big, hy - ty * big + ny * 2 * big);
  ctx.closePath();
  ctx.fill();
}

/** Both ends of a line of the picture brought to the frame (a little outside it), or false when none of it is inside. Lines that run far out of the picture cost much time and show nothing. */
function framed(a, b, w, h, m = 8) {
  let t0 = 0, t1 = 1;
  const dx = b[0] - a[0], dy = b[1] - a[1];
  for (const [p, q] of [[-dx, a[0] + m], [dx, w + m - a[0]], [-dy, a[1] + m], [dy, h + m - a[1]]]) {
    if (p === 0) { if (q < 0) return false; continue; }
    const r = q / p;
    if (p < 0) { if (r > t1) return false; if (r > t0) t0 = r; } else { if (r < t0) return false; if (r < t1) t1 = r; }
  }
  return [a[0] + t0 * dx, a[1] + t0 * dy, a[0] + t1 * dx, a[1] + t1 * dy, t0 > 0];
}
/** A straight line of the world, cut where it passes behind the camera and at the frame. */
function segment(ctx, cam, w, h, a, b, near) {
  const za = -dot(sub(a, cam.eye), cam.back), zb = -dot(sub(b, cam.eye), cam.back);
  if (za < near && zb < near) return false;
  let p = a, q = b;
  if (za < near) p = add(a, sub(b, a), (near - za) / (zb - za));
  if (zb < near) q = add(b, sub(a, b), (near - zb) / (za - zb));
  const f = framed(project(cam, w, h, p), project(cam, w, h, q), w, h);
  if (!f) return false;
  ctx.moveTo(f[0], f[1]);
  ctx.lineTo(f[2], f[3]);
  return true;
}

function grid(ctx, w, h, cam, R, C, u) {
  const high = cam.eye[2] - R.ground;
  if (!(high > 0)) return;
  // where the middle of the picture meets the ground, not further away than 6 camera heights and the rocket
  const d = [-cam.back[0], -cam.back[1], -cam.back[2]], reach = cam.dist || len(sub(cam.target || cam.eye, cam.eye)) || high;
  const go = d[2] < -0.02 ? Math.min(high / -d[2], 1.5 * reach + 6 * high) : Math.min(reach, 6 * high + R.L * 8), c = add(cam.eye, d, go);
  const step = 10 ** Math.floor(Math.log10(Math.max(high, 0.35 * go) * 0.9));
  const near = 0.02 * high;
  ctx.lineWidth = Math.max(1, u);
  for (const [k, alpha, n] of [[1, 0.3, 14], [10, 0.5, 7]]) {
    const st = step * k, x0 = Math.round(c[0] / st) * st, y0 = Math.round(c[1] / st) * st, far = n * st;
    ctx.strokeStyle = css(C.grid, alpha);
    const one = (a, b) => { ctx.beginPath(); if (segment(ctx, cam, w, h, a, b, near)) ctx.stroke(); };     // line by line: one path with all of them costs several times as much
    for (let i = -n; i <= n; i++) { one([x0 + i * st, y0 - far, R.ground], [x0 + i * st, y0 + far, R.ground]); one([x0 - far, y0 + i * st, R.ground], [x0 + far, y0 + i * st, R.ground]); }
  }
}

// ------------------------------------------------------------------ path, rail, smoke
function track(ctx, cam, w, h, xs, ys, zs, from, to, near, last) {
  let was = null, pen = false;
  const one = (p, end) => {
    const q = project(cam, w, h, p);
    if (q[2] < near) { was = null; pen = false; return; }
    if (!was) { was = q; return; }
    if (!end && Math.abs(q[0] - was[0]) + Math.abs(q[1] - was[1]) < 1.2) return;                        // shorter than a point
    const f = framed(was, q, w, h);
    if (f) { if (!pen || f[4]) ctx.moveTo(f[0], f[1]); ctx.lineTo(f[2], f[3]); }
    pen = !!f;
    was = q;
  };
  for (let i = from; i <= to; i++) one([xs[i], ys[i], zs[i]], i === to && !last);
  if (last) one(last, true);
}

function paths(ctx, w, h, R, S, cam, C, u) {
  const P = R.path, near = 0.05 * R.L, n = P.t.length - 1, i = at(P.t, S.t);
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.strokeStyle = css(C.rest, 0.5);
  ctx.lineWidth = 1.2 * u;
  ctx.beginPath();
  track(ctx, cam, w, h, P.x, P.y, P.z, i, n, near, null);
  for (const p of S.parts) track(ctx, cam, w, h, p.p.x_east, p.p.y_north, p.p.altitude, 0, at(p.p.t, S.t), near, p.at);
  ctx.stroke();
  if (cam.mode === "onboard") return;
  ctx.strokeStyle = css(C.path, 0.9);
  ctx.lineWidth = 2.2 * u;
  ctx.beginPath();
  track(ctx, cam, w, h, P.x, P.y, P.z, 0, i, near, S.at);
  ctx.stroke();
}

/** Foot and top of the launch rail: it stands on the ground, beside the rocket. */
export function railLine(R) {
  const foot = add([R.side[0] * 1.25 * R.radius, R.side[1] * 1.25 * R.radius, 0], R.railDir, (R.ground) / R.railDir[2]);
  return [foot, add(foot, R.railDir, R.railLength)];
}
function rail(ctx, w, h, R, cam, C, u) {
  if (!(R.railLength > 0)) return;
  const [a, b] = railLine(R), mid = project(cam, w, h, add(a, sub(b, a), 0.5));
  if (mid[2] < 0.05 * R.L) return;
  ctx.strokeStyle = css(C.rail);
  ctx.lineCap = "butt";
  ctx.lineWidth = Math.max(1.4 * u, scaleAt(cam, h, mid[2]) * 0.35 * R.radius);
  ctx.beginPath();
  if (segment(ctx, cam, w, h, a, b, 0.05 * R.L)) ctx.stroke();
}

/** The trail that the burning motor leaves: a ribbon along the nozzle's path, wider and thinner with its age, and the cloud on the pad. A drawing: nothing of it is calculated. */
function smoke(ctx, w, h, R, S, cam, C) {
  const end = Math.min(S.t, R.out), start = Math.max(R.lit, S.t - PUFF_LIFE);
  if (!(end > start)) return;
  const place = (t) => placeAt(R, t), tail = R.L - R.xref[0] + 2 * R.radius, grown = (age) => R.radius * (1 + 6 * (1 - Math.exp(-age * 1.4)));
  const pts = [], n = PUFFS;
  for (let k = 0; k <= n; k++) {                                                                        // closer together where the smoke is young
    const t = end - (end - start) * (k / n) ** 2.2, a = place(t), dir = unit(sub(place(Math.min(R.end, t + 0.02)), a), R.railDir), p = add(a, dir, -tail), age = S.t - t, r = grown(age);
    const q = project(cam, w, h, [p[0], p[1], Math.max(p[2], R.ground + 0.5 * r)]);
    if (q[2] < 2 * r) { if (pts.length) break; continue; }
    pts.push({ x: q[0], y: q[1], r: scaleAt(cam, h, q[2]) * r, a: (1 - age / PUFF_LIFE) ** 1.6 });
  }
  if (pts.length > 2) {
    const a = pts[0], b = pts[pts.length - 1], fade = ctx.createLinearGradient(a.x, a.y, b.x, b.y), l = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    let at0 = -1;
    for (let k = 0; k < pts.length; k += 7) { const f = Math.min(1, Math.max(0, ((pts[k].x - a.x) * (b.x - a.x) + (pts[k].y - a.y) * (b.y - a.y)) / l / l)); if (f > at0) { fade.addColorStop(f, css(C.smoke, 0.2 * pts[k].a)); at0 = f; } }
    ctx.fillStyle = l < 2 ? css(C.smoke, 0.2 * a.a) : fade;
    for (const wide of [1.25, 0.9, 0.5]) {
      const left = [], right = [];
      pts.forEach((p, k) => { const o = pts[Math.min(k + 1, pts.length - 1)], m = pts[Math.max(k - 1, 0)], dx = o.x - m.x, dy = o.y - m.y, d = Math.hypot(dx, dy) || 1; left.push([p.x - (dy / d) * p.r * wide, p.y + (dx / d) * p.r * wide]); right.push([p.x + (dy / d) * p.r * wide, p.y - (dx / d) * p.r * wide]); });
      ctx.beginPath();
      left.forEach((p, k) => (k ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
      for (const p of right.reverse()) ctx.lineTo(p[0], p[1]);
      ctx.closePath();
      ctx.fill();
    }
  }
  const age = S.t - R.lit, life = 9;                                                                    // the cloud on the pad
  if (age <= 0 || age >= life) return;
  const [foot] = railLine(R), grow = 1 - Math.exp(-age * 0.9);
  ctx.fillStyle = css(C.smoke);
  for (let k = 0; k < 16; k++) {
    const turn = k * 2.399963, far = (0.12 + 0.5 * ((k * 0.618034) % 1)) * R.L * grow * 1.3, r = (0.07 + 0.09 * ((k * 0.381966) % 1)) * R.L * (0.35 + grow);
    const q = project(cam, w, h, [foot[0] + far * Math.cos(turn), foot[1] + far * Math.sin(turn), R.ground + 0.8 * r]);
    if (q[2] < 2 * r) continue;
    const px = scaleAt(cam, h, q[2]) * r;
    if (px < 0.7 || q[0] < -px || q[0] > w + px || q[1] < -px || q[1] > h + px) continue;
    ctx.globalAlpha = 0.24 * smooth(age / 0.25) * (1 - age / life) ** 1.5;
    ctx.beginPath(); ctx.arc(q[0], q[1], px, 0, TAU); ctx.fill();
  }
  ctx.globalAlpha = 1;
}

function flame(ctx, w, h, R, S, cam, C, F, origin, q) {
  if (!q.burning) return;
  const m = q.m, g = R.doc.grains[m.grain], re = g ? g.nozzle.exit_m : 0.25 * m.diameter_m, push = q.on < 0 ? 0.35 + 0.65 * S.thrustPart : 0.6;
  const shake = 1 + 0.07 * Math.sin(S.t * 211) + 0.05 * Math.sin(S.t * 347 + 1), long = 22 * re * push * shake;
  const base = point(F, origin, m.x0_m + m.length_m, m.y_m, m.z_m), a = project(cam, w, h, base), b = project(cam, w, h, add(base, F.aft, long));
  if (a[2] < 0.02 * R.L || b[2] < 0.02 * R.L) return;
  const ra = scaleAt(cam, h, a[2]) * re, rb = scaleAt(cam, h, b[2]) * re, dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy);
  ctx.save();
  ctx.translate(a[0], a[1]);
  if (l < 1.5 * ra) {                                                                                   // seen from behind: a disc of light
    const r = 1.6 * ra, glow = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
    glow.addColorStop(0, css(C.core)); glow.addColorStop(0.5, css(C.mid, 0.9)); glow.addColorStop(1, css(C.edge, 0));
    ctx.fillStyle = glow;
    ctx.beginPath(); ctx.arc(0, 0, r, 0, TAU); ctx.fill();
    ctx.restore();
    return;
  }
  ctx.rotate(Math.atan2(dy, dx));
  for (const [k, wide, stops] of [[1, 1.5, [[0, C.mid, 0.95], [0.4, C.edge, 0.75], [1, C.edge, 0]]], [0.5, 0.95, [[0, C.core, 1], [0.6, C.core, 0.9], [1, C.mid, 0]]]]) {
    const L = l * k, fill = ctx.createLinearGradient(0, 0, L, 0);
    for (const [at0, c, al] of stops) fill.addColorStop(at0, css(c, al));
    ctx.fillStyle = fill;
    ctx.beginPath();
    ctx.moveTo(0, -ra * Math.min(1, wide));
    ctx.bezierCurveTo(L * 0.18, -wide * 1.35 * Math.max(ra, rb), L * 0.6, -wide * rb, L, 0);
    ctx.bezierCurveTo(L * 0.6, wide * rb, L * 0.18, wide * 1.35 * Math.max(ra, rb), 0, ra * Math.min(1, wide));
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();
}

// ------------------------------------------------------------------ parachutes
/** Each canopy with the middle of its skirt, its radius and where its lines meet: the cloth laid flat has the parachute's diameter (radius of the dome = diameter / pi). */
export function domes(S, F, origin, list) {
  const out = [];
  let foot = origin;
  for (const c of [...list].reverse()) {                                                               // the last one opened hangs nearest to the rocket
    const d = c.d, r = d.diameter_m / Math.PI, up = [0, 0, 1];
    if (d.kind === "streamer") { out.push({ ...c, foot, top: add(foot, up, d.lines_m * c.open) }); continue; }
    const skirt = add(foot, up, Math.sqrt(Math.max(d.lines_m ** 2 - (r * c.open) ** 2, 0.04 * d.lines_m ** 2)) * (0.25 + 0.75 * c.open));
    out.push({ ...c, foot, skirt, r });
    foot = add(skirt, up, r);
  }
  return out;
}
const GORES = 12, RINGS = 4;
function parachutes(ctx, w, h, cam, C, u, list) {
  for (const c of list) {
    const col = hexed(c.d.color) || C.canopy, other = blend(col, [255, 255, 255], 0.55), z0 = project(cam, w, h, c.foot);
    if (c.top) {
      const q = project(cam, w, h, c.top);
      if (z0[2] <= 0 || q[2] <= 0) continue;
      ctx.strokeStyle = css(col); ctx.lineWidth = Math.max(1.5 * u, scaleAt(cam, h, z0[2]) * c.d.diameter_m);
      ctx.beginPath(); ctx.moveTo(z0[0], z0[1]);
      ctx.bezierCurveTo(lerp(z0[0], q[0], 0.3) + ctx.lineWidth, lerp(z0[1], q[1], 0.3), lerp(z0[0], q[0], 0.7) - ctx.lineWidth, lerp(z0[1], q[1], 0.7), q[0], q[1]); ctx.stroke();
      continue;
    }
    const open = Math.max(0.08, c.open), mid = project(cam, w, h, c.skirt);
    if (mid[2] <= 0.2 * c.r) continue;
    if (scaleAt(cam, h, mid[2]) * c.r < 1.2) continue;
    const ring = (k) => { const e = (k / RINGS) * (Math.PI / 2), rr = c.r * open * Math.cos(e), z = c.r * (2 - open) * Math.sin(e); return Array.from({ length: GORES + 1 }, (_, j) => { const a = (j / GORES) * TAU; return project(cam, w, h, [c.skirt[0] + rr * Math.cos(a), c.skirt[1] + rr * Math.sin(a), c.skirt[2] + z]); }); };
    const rings = Array.from({ length: RINGS + 1 }, (_, k) => ring(k));
    ctx.strokeStyle = css(C.rail, 0.8);
    ctx.lineWidth = Math.max(0.6 * u, scaleAt(cam, h, mid[2]) * 0.0025);
    ctx.beginPath();
    if (z0[2] > 0) for (let j = 0; j < GORES; j++) { ctx.moveTo(z0[0], z0[1]); ctx.lineTo(rings[0][j][0], rings[0][j][1]); }
    ctx.stroke();
    const order = Array.from({ length: GORES }, (_, j) => j).sort((a, b) => rings[0][b][2] + rings[0][b + 1][2] - rings[0][a][2] - rings[0][a + 1][2]);
    order.forEach((j, n) => {
      ctx.fillStyle = css(blend(j % 2 ? col : other, [0, 0, 0], n < GORES / 2 ? 0.3 : 0.12 * Math.abs(n / GORES - 0.9)));
      ctx.beginPath();
      ctx.moveTo(rings[0][j][0], rings[0][j][1]);
      for (let k = 1; k <= RINGS; k++) ctx.lineTo(rings[k][j][0], rings[k][j][1]);
      for (let k = RINGS; k >= 0; k--) ctx.lineTo(rings[k][j + 1][0], rings[k][j + 1][1]);
      ctx.closePath();
      ctx.fill();
    });
  }
}

// ------------------------------------------------------------------ the motor cut open
/**
 * Motor `q` (from stateAt) cut lengthwise: case, grain as it is left, hot gas, nozzle. `map(x, r)` puts a point of the section (x aft from the motor's forward end, r to one side, metres)
 * into the picture. The same drawing stands in the replay's picture and beside the plots.
 */
export function drawSection(ctx, R, q, map, C, u, { flicker = 0 } = {}) {
  const m = q.m, g = R.doc.grains[m.grain], L = m.length_m, ro = m.diameter_m / 2, wall = 0.06 * m.diameter_m;
  const poly = (pts) => { ctx.beginPath(); pts.forEach(([x, r], k) => { const p = map(x, r); if (k) ctx.lineTo(p[0], p[1]); else ctx.moveTo(p[0], p[1]); }); ctx.closePath(); };
  const both = (pts, fill, stroke, width = 1) => { for (const s of [1, -1]) { poly(pts.map(([x, r]) => [x, s * r])); if (fill) { ctx.fillStyle = fill; ctx.fill(); } if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width * u; ctx.stroke(); } } };
  const n = g.nozzle, hot = q.burning, { pieces } = grainAt(R, q);
  ctx.lineJoin = "round";
  // what is inside: gas while it burns, empty before and after
  const a = map(0, 0), b = map(L, 0);
  const inside = ctx.createLinearGradient(a[0], a[1], b[0], b[1]);
  if (hot) { inside.addColorStop(0, css(C.edge)); inside.addColorStop(0.5, css(blend(C.mid, C.edge, 0.3 + 0.1 * flicker))); inside.addColorStop(1, css(C.mid)); } else { inside.addColorStop(0, css(C.port)); inside.addColorStop(1, css(C.port)); }
  poly([[0, ro - wall], [n.x_inlet_m, ro - wall], [n.x_throat_m, n.throat_m], [L, n.exit_m], [L, -n.exit_m], [n.x_throat_m, -n.throat_m], [n.x_inlet_m, -(ro - wall)], [0, -(ro - wall)]]);
  ctx.fillStyle = inside;
  ctx.fill();
  if (hot) {                                                                                            // brighter towards the throat
    const core = Math.min(n.throat_m * 1.6, ro - wall);
    poly([[0.08 * L, 0], [n.x_inlet_m, core], [n.x_throat_m, 0.8 * n.throat_m], [L, 0.8 * n.exit_m], [L, -0.8 * n.exit_m], [n.x_throat_m, -0.8 * n.throat_m], [n.x_inlet_m, -core]]);
    ctx.fillStyle = css(C.core, 0.75);
    ctx.fill();
  }
  for (const p of pieces) {
    both([[p.x0, p.port], [p.x1, p.port], [p.x1, p.outer], [p.x0, p.outer]], css(C.grain), css(C.grainLine), 1);
    if (hot) {                                                                                          // the burning surface
      ctx.strokeStyle = css(C.core); ctx.lineWidth = 2.4 * u;
      for (const s of [1, -1]) { ctx.beginPath(); const c0 = map(p.x0, s * p.port), c1 = map(p.x1, s * p.port); ctx.moveTo(c0[0], c0[1]); ctx.lineTo(c1[0], c1[1]); ctx.stroke(); }
    }
  }
  both([[0, ro - wall], [n.x_throat_m, ro - wall], [n.x_throat_m, ro], [0, ro]], css(C.metal), css(C.metalLine));
  both([[0, 0], [wall, 0], [wall, ro - wall], [0, ro - wall]], css(C.metal), null);
  both([[n.x_inlet_m, Math.min(n.inlet_m, ro - wall)], [n.x_throat_m, n.throat_m], [L, n.exit_m], [L, Math.min(ro, n.exit_m + wall)], [n.x_throat_m, ro - wall], [n.x_inlet_m, ro - wall]], css(C.nozzle), css(C.metalLine));
}

/** The section by itself, forward end on the left, filling w x h points. */
export function sectionPicture(ctx, w, h, R, q, C, u) {
  ctx.clearRect(0, 0, w, h);
  if (!q || !R.doc.grains[q.m.grain]) return;
  const m = q.m, k = Math.min((0.86 * w) / m.length_m, (0.8 * h) / m.diameter_m), x0 = 0.45 * (w - k * m.length_m), y0 = h / 2;
  drawSection(ctx, R, q, (x, r) => [x0 + k * x, y0 - k * r], C, u);
}

// ------------------------------------------------------------------ the rocket and what fell off
function bodies(R, S) {
  const out = [{ key: `s${S.leg}`, frame: S.frame, origin: S.origin, at: S.at, name: R.doc.name || "Rocket", main: true, shows: S.gone.length ? ((g) => (id) => !g.has(id))(new Set(S.gone)) : () => true, canopies: S.canopies, motors: S.motors.filter((q) => q.on < 0), length: R.L }];
  S.parts.forEach((p) => out.push({ key: `p${p.p.id}`, frame: p.frame, origin: p.origin, at: p.at, name: p.p.count > 1 ? `${p.p.name} (${p.p.count})` : p.p.name, shows: ((g) => (id) => g.has(id))(new Set(p.p.components)), canopies: p.canopies, motors: S.motors.filter((q) => q.on >= 0 && R.doc.parts[q.on].id === p.p.id), length: R.L }));
  return out;
}

const GL_STEP = 64;
function body(ctx, w, h, R, S, cam, C, u, view, b, cache) {
  const F = b.frame, inn = (v) => [dot(v, F.aft), dot(v, F.y), dot(v, F.z)], e = sub(cam.eye, b.origin);
  const c = { eye: inn(e), right: inn(cam.right), up: inn(cam.up), back: inn(cam.back), f: cam.f };
  // the window of the picture that holds the body: the corners of a box around it (all of the picture when the camera is inside the box)
  const r = 1.02 * (cache.reach || 4 * R.radius), L = b.length;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, near = Infinity, far = 0;
  for (const x of [-0.02 * L, 1.06 * L]) for (const y of [-r, r]) for (const z of [-r, r]) {
    const q = project(cam, w, h, point(F, b.origin, x, y, z));
    near = Math.min(near, q[2]); far = Math.max(far, q[2]);
    if (q[2] > 0) { x0 = Math.min(x0, q[0]); x1 = Math.max(x1, q[0]); y0 = Math.min(y0, q[1]); y1 = Math.max(y1, q[1]); }
  }
  if (far <= 0) return;
  if (near <= 0.02 * L) { x0 = 0; y0 = 0; x1 = w; y1 = h; }
  x0 = Math.max(0, Math.floor(x0) - 2); y0 = Math.max(0, Math.floor(y0) - 2); x1 = Math.min(w, Math.ceil(x1) + 2); y1 = Math.min(h, Math.ceil(y1) + 2);
  if (x1 <= x0 || y1 <= y0) return;
  const up = (n, top) => Math.min(top, Math.ceil(n / GL_STEP) * GL_STEP), gw = up(x1 - x0, Math.ceil(w)), gh = up(y1 - y0, Math.ceil(h));
  x0 = Math.min(x0, Math.max(0, w - gw)); y0 = Math.min(y0, Math.max(0, h - gh));
  let cut = null;
  const q = b.main && cam.cut > 0 && cam.motor;
  if (q) { const n = unit([0, c.back[1], c.back[2]], [0, 0, 1]), d = n[1] * q.m.y_m + n[2] * q.m.z_m; cut = [0, n[1], n[2], d + (1 - cam.cut) * (r + Math.abs(d))]; }
  if (view.paint({ cam: c, w: gw, h: gh, x: x0, y: y0, full: [w, h], near: Math.max(near * 0.98, 0.004 * L), far: far * 1.02 + 0.01 * L, cut, key: b.key, shows: b.shows })) ctx.drawImage(view.canvas, x0, y0);
}

/** The cut motor's section on the cut plane, where the camera looks at it. */
function openSection(ctx, w, h, R, S, cam, C, u) {
  const q = cam.motor, F = S.frame, m = q.m;
  if (!R.doc.grains[m.grain]) return;
  const across = unit(cross(F.aft, unit(add(cam.back, F.aft, -dot(cam.back, F.aft)), F.z))), o = point(F, S.origin, m.x0_m, m.y_m, m.z_m);
  ctx.save();
  ctx.globalAlpha = smooth((cam.cut - 0.75) / 0.25);
  drawSection(ctx, R, q, (x, r) => project(cam, w, h, add(add(o, F.aft, x), across, r)), C, u, { flicker: Math.sin(S.t * 97) });
  ctx.restore();
}

function marker(ctx, w, h, cam, C, u, b) {
  const p = project(cam, w, h, b.at);
  if (p[2] <= 0) return;
  ctx.strokeStyle = css(b.main ? C.path : C.rest);
  ctx.lineWidth = 2 * u;
  ctx.beginPath(); ctx.arc(p[0], p[1], 7 * u, 0, TAU); ctx.stroke();
  ctx.fillStyle = css(b.main ? C.path : C.rest);
  ctx.beginPath(); ctx.arc(p[0], p[1], 2.4 * u, 0, TAU); ctx.fill();
  label(ctx, w, C, u, b.name, p[0] + 12 * u, p[1]);
}
function label(ctx, w, C, u, text, x, y) {
  ctx.font = `500 ${13 * u}px ${FONT}`;
  ctx.textBaseline = "middle";
  const wide = ctx.measureText(text).width, left = x + wide + 8 * u > w ? x - wide - 24 * u : x;
  ctx.fillStyle = css(C.panel, 0.72);
  round(ctx, left - 5 * u, y - 10 * u, wide + 10 * u, 20 * u, 4 * u);
  ctx.fill();
  ctx.fillStyle = css(C.text);
  ctx.textAlign = "left";
  ctx.fillText(text, left, y + 0.5 * u);
}
function round(ctx, x, y, w, h, r) { ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(x, y, w, h, r); else ctx.rect(x, y, w, h); }

// ------------------------------------------------------------------ HUD
/** cells: [[label, value, unit]]; say: a caption for the middle of the top, or ""; name: top left. */
function hud(ctx, w, h, C, u, { cells, say, name }) {
  const wide = w >= 1.15 * h, per = wide ? cells.length : 3, rows = Math.ceil(cells.length / per), pad = 14 * u, W = Math.min(w - 2 * pad, (wide ? 168 : 150) * per * u), cw = W / per, ch = 54 * u;
  const k = Math.min(1, cw / (132 * u)), x0 = (w - W) / 2, y0 = h - pad - rows * ch;
  ctx.fillStyle = css(C.panel, 0.78);
  round(ctx, x0, y0, W, rows * ch, 8 * u);
  ctx.fill();
  ctx.textAlign = "left";
  ctx.textBaseline = "alphabetic";
  cells.forEach(([lab, value, un], i) => {
    const x = x0 + (i % per) * cw + 12 * u * k, y = y0 + Math.floor(i / per) * ch;
    ctx.fillStyle = css(C.muted);
    ctx.font = `500 ${11.5 * u * k}px ${FONT}`;
    ctx.fillText(lab, x, y + 18 * u);
    ctx.fillStyle = css(C.text);
    ctx.font = `600 ${20 * u * k}px ${FONT}`;
    ctx.fillText(value, x, y + 42 * u);
    if (un) { const vw = ctx.measureText(value).width; ctx.font = `500 ${12.5 * u * k}px ${FONT}`; ctx.fillStyle = css(C.muted); ctx.fillText(un, x + vw + 4 * u, y + 42 * u); }
  });
  if (name) label(ctx, w, C, u, name, pad + 5 * u, pad + 10 * u);
  if (say) {
    ctx.font = `600 ${17 * u}px ${FONT}`;
    const tw = ctx.measureText(say).width, y = wide ? pad + 14 * u : pad + 44 * u;
    ctx.fillStyle = css(C.panel, 0.78);
    round(ctx, (w - tw) / 2 - 14 * u, y - 16 * u, tw + 28 * u, 32 * u, 16 * u);
    ctx.fill();
    ctx.fillStyle = css(C.text);
    ctx.textBaseline = "middle";
    ctx.fillText(say, (w - tw) / 2, y + 0.5 * u);
  }
}

// ------------------------------------------------------------------ the picture
/** opts: {C (readColors), u (points per CSS pixel of the text), view (3-D view as a layer, or null), reach (the parts' largest distance from the axis, m), hud: {cells, say, name} | null}. Returns what was drawn, for the tests. */
export function drawReplay(ctx, w, h, R, S, cam, opts) {
  const { C, u, view } = opts, near = 0.02 * R.L;
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  backdrop(ctx, w, h, cam, R, C);
  grid(ctx, w, h, cam, R, C, u);
  paths(ctx, w, h, R, S, cam, C, u);
  rail(ctx, w, h, R, cam, C, u);
  smoke(ctx, w, h, R, S, cam, C);
  const out = { bodies: [] }, list = bodies(R, S).map((b) => {
    const mid = project(cam, w, h, point(b.frame, b.origin, b.length / 2)), px = mid[2] > 0 ? scaleAt(cam, h, mid[2]) * b.length : 0;
    return { ...b, mid, px, domes: domes(S, b.frame, b.origin, b.canopies) };
  }).sort((a, b) => b.mid[2] - a.mid[2]);
  for (const b of list) {
    const inside = cam.mode === "onboard" && b.main, small = !inside && b.px < MARKER;
    const flames = () => { for (const q of b.motors) flame(ctx, w, h, R, S, cam, C, b.frame, b.origin, q); };
    if (b.domes.length) parachutes(ctx, w, h, cam, C, u, b.domes);
    out.bodies.push({ name: b.name, px: b.px, marker: small });
    if (small) { if (b.mid[2] > near) { flames(); marker(ctx, w, h, cam, C, u, b); } continue; }
    if (b.mid[2] <= -b.length) continue;
    const behind = project(cam, w, h, point(b.frame, b.origin, b.length))[2] > project(cam, w, h, b.origin)[2];
    if (behind) flames();
    if (view) body(ctx, w, h, R, S, cam, C, u, view, b, { reach: opts.reach });
    if (b.main && cam.motor && cam.cut > 0.75) openSection(ctx, w, h, R, S, cam, C, u);
    if (!behind) flames();
  }
  if (opts.hud) hud(ctx, w, h, C, u, opts.hud);
  ctx.restore();
  return out;
}
