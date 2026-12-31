// The launch replay's state at a time (FLT-12, UX-F5; ADR-034 decisions 10 to 14): where the rocket is, how it points, which stages are
// still on it, what hangs above it and how far the grain has burnt. Everything here is a function of the flight's own samples and the time;
// nothing is stored between calls, so a picture of the screen and a frame of a video at the same time are the same picture.
//
// World frame: x east, y north, z up, metres from the point the flight starts at. Rocket frame: x from the nose tip aft, y and z as in the design.
// At a sample the numbers are the stored ones, bit for bit. Between two samples the rocket flies the curve that leaves the first with the flight's
// velocity there and arrives at the second with the velocity there (placeAt); the other numbers lie on the straight line, and the attitude turns from
// one to the other the short way.

export const add = (a, b, k = 1) => [a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2]];
export const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const len = (a) => Math.hypot(a[0], a[1], a[2]);
export const unit = (a, or = [0, 0, 1]) => { const n = len(a); return n > 1e-12 ? [a[0] / n, a[1] / n, a[2] / n] : or; };
export const lerp = (a, b, f) => a + (b - a) * f;
export const mix = (a, b, f) => [lerp(a[0], b[0], f), lerp(a[1], b[1], f), lerp(a[2], b[2], f)];
export const smooth = (x) => { const s = Math.min(1, Math.max(0, x)); return s * s * (3 - 2 * s); };
const RAD = Math.PI / 180;

/** The last i with xs[i] <= x (0 below the first). */
export function at(xs, x) {
  let lo = 0, hi = xs.length - 1;
  if (!(x > xs[0])) return 0;
  if (x >= xs[hi]) return hi;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (xs[m] <= x) lo = m; else hi = m; }
  return lo;
}
/** ys at x on straight lines between the points, held at both ends (the same rule as the engine's). */
export function line(xs, ys, x) {
  const n = xs.length - 1;
  if (!(x > xs[0])) return ys[0];
  if (x >= xs[n]) return ys[n];
  const i = at(xs, x);
  return x === xs[i] ? ys[i] : ys[i] + (ys[i + 1] - ys[i]) * ((x - xs[i]) / (xs[i + 1] - xs[i]));
}

const AXES = [["x_east", "vx"], ["y_north", "vy"], ["altitude", "vz"]];
/** Where the rocket is at `t`. The solver takes steps of up to 16 s under a parachute, and a straight line over such a step is a metre off the flight's own path; the cubic
    through both samples with their velocities is not (verify_T31 L2). Where a flight has no velocity along an axis, the straight line. */
export function placeAt(R, t) {
  const T = R.t, V = R.V, i = at(T, t);
  if (t === T[i] || i === T.length - 1 || t <= T[0]) return AXES.map(([p]) => V[p][i]);
  const h = T[i + 1] - T[i], s = (t - T[i]) / h, q = 1 - s;
  return AXES.map(([p, v]) => {
    const a = V[p][i], b = V[p][i + 1], u = V[v]?.[i], w = V[v]?.[i + 1];
    if (typeof u !== "number" || typeof w !== "number") return a + (b - a) * s;
    return a + (b - a) * s * s * (3 - 2 * s) + h * s * q * (u * q - w * s);
  });
}
/** The path as it is drawn: the samples, and points of the curve between two samples where the straight line would be seen beside the rocket. */
function pathOf(R) {
  const T = R.t, V = R.V, out = { t: [], x: [], y: [], z: [] };
  const put = (t, p) => { out.t.push(t); out.x.push(p[0]); out.y.push(p[1]); out.z.push(p[2]); };
  for (let i = 0; i < T.length; i++) {
    const a = [V.x_east[i], V.y_north[i], V.altitude[i]];
    put(T[i], a);
    if (i === T.length - 1) break;
    const m = 0.5 * (T[i] + T[i + 1]), off = len(sub(placeAt(R, m), mix(a, [V.x_east[i + 1], V.y_north[i + 1], V.altitude[i + 1]], 0.5)));
    const n = Math.min(64, Math.ceil(Math.sqrt(off / (0.02 * R.L))));
    for (let k = 1; k < n; k++) { const t = T[i] + ((T[i + 1] - T[i]) * k) / n; put(t, placeAt(R, t)); }
  }
  return out;
}

/** `doc` from GET /v1/flight/replay, made ready for stateAt. */
export function prepare(doc) {
  const r = doc.rail || {}, i = (r.inclination_deg ?? 90) * RAD, q = (r.heading_deg ?? 0) * RAD;
  const railDir = [Math.cos(i) * Math.sin(q), Math.cos(i) * Math.cos(q), Math.sin(i)];
  const L = doc.rocket.length_m, V = doc.vars, n = doc.t.length;
  const R = { doc, t: doc.t, end: doc.end_s, V, L, radius: Math.max(doc.rocket.radius_m, 1e-3), railDir, side: [Math.cos(q), -Math.sin(q), 0], railLength: r.length_m || 0, e: null, xref: null };
  R.xref = new Float64Array(n).fill(0.6 * L);
  R.ground = -(L - R.xref[0]) * railDir[2] - 0.02 * L;                       // the ground under the tail of the rocket on its rail
  R.thrustMax = Math.max(1e-9, ...(V.thrust || [0]).map((x) => x || 0));
  // the canopies in the order they open; the last one opened is the nearest to the rocket
  R.canopies = [...doc.deployments].sort((a, b) => a.trigger_t_s - b.trigger_t_s);
  R.hangs = R.canopies.length ? R.canopies[0].trigger_t_s : Infinity;
  R.lit = Math.min(...doc.motors.map((m) => m.t_ignition_s), Infinity);
  R.out = Math.max(...doc.motors.map((m) => m.t_burnout_s), 0);
  let hi = 0, far = 0;
  for (let k = 0; k < n; k++) { hi = Math.max(hi, V.altitude[k]); far = Math.max(far, Math.hypot(V.x_east[k], V.y_north[k])); }
  R.path = pathOf(R);
  R.top = hi;
  R.far = far;
  if (doc.attitude && doc.attitude.same) setAttitude(R, doc.attitude);
  return R;
}

/** The attitude of the same flight flown again (POST /v1/flight/replay/attitude): e0..e3 at the flight's own sample times. */
export function setAttitude(R, a) {
  if (!a || !a.same || a.e[0].length !== R.t.length) return false;
  R.e = a.e;
  const ref = a.x_ref;
  for (let k = 0, j = 0; k < R.t.length; k++) { while (j + 1 < ref.length && R.t[k] > ref[j + 1][0]) j++; R.xref[k] = ref[j][1]; }      // at the instant a stage leaves, the sample is still the whole rocket's
  R.ground = -(R.L - R.xref[0]) * R.railDir[2] - 0.02 * R.L;
  return true;
}

// ------------------------------------------------------------------ directions
/** Rocket frame from the attitude: columns aft, y, z in the world. The attitude's third axis points to the nose. The solver's four numbers have the length 1 to seven digits only; the nose is
 *  worked out of them as the flight works its attitude out, so that the drawn axis is the flight's own (verify_T31 L1), and the other two axes stand square on it. */
function frameOf(a, b, c, d) {
  const nose = unit([2 * (b * d + a * c), 2 * (c * d - a * b), 1 - 2 * (b * b + c * c)]), aft = [-nose[0], -nose[1], -nose[2]], y0 = [1 - 2 * (c * c + d * d), 2 * (b * c + a * d), 2 * (b * d - a * c)];
  const y = unit(add(y0, nose, -dot(y0, nose)));
  return { nose, aft, y, z: cross(aft, y) };
}
/** Rocket frame when only the direction of the nose is known: not rolled, z as near to `side` as it goes. */
export function frameAlong(nose, side) {
  const y0 = add(side, nose, -dot(side, nose)), y = unit(y0, unit(cross(nose, [0, 0, 1]), [1, 0, 0])), aft = [-nose[0], -nose[1], -nose[2]];
  return { nose, aft, y, z: cross(aft, y) };
}
/** The frame turned so that the nose points to `to`, the short way, f of the way. */
function turned(F, to, f) {
  if (f <= 0) return F;
  const c = Math.max(-1, Math.min(1, dot(F.nose, to))), ang = Math.acos(c) * f;
  const k = unit(cross(F.nose, to), F.y), co = Math.cos(ang), si = Math.sin(ang);
  const spin = (v) => add(add(add([0, 0, 0], v, co), cross(k, v), si), k, dot(k, v) * (1 - co));
  const nose = unit(spin(F.nose));
  return { nose, aft: [-nose[0], -nose[1], -nose[2]], y: spin(F.y), z: spin(F.z) };
}
export const point = (F, origin, x, y = 0, z = 0) => [0, 1, 2].map((k) => origin[k] + F.aft[k] * x + F.y[k] * y + F.z[k] * z);

// ------------------------------------------------------------------ the state
function canopiesAt(list, t) {
  const out = [];
  for (const d of list) if (t >= d.trigger_t_s) out.push({ d, open: smooth((t - d.trigger_t_s) / Math.max(d.inflated_t_s - d.trigger_t_s, 0.3)) });
  return out;
}

/** Everything the replay shows at `t` seconds of the flight. */
export function stateAt(R, time) {
  const { t: T, V } = R, t = Math.min(R.end, Math.max(0, time)), i = at(T, t), exact = t === T[i] || i === T.length - 1, f = exact ? 0 : (t - T[i]) / (T[i + 1] - T[i]);
  const g = (k) => { const a = V[k]; if (!a) return null; const p = a[i]; if (exact) return p; const q = a[i + 1]; return p === null || q === null || p === undefined ? null : p + (q - p) * f; };
  const S = { t, i, exact, values: {} };
  for (const k of Object.keys(V)) S.values[k] = g(k);
  const v = S.values, xref = exact ? R.xref[i] : lerp(R.xref[i], R.xref[i + 1], f);
  if (!exact) {
    [v.x_east, v.y_north, v.altitude] = placeAt(R, t);
    if (typeof v.range === "number") v.range = Math.hypot(v.x_east, v.y_north);
  }
  S.at = [v.x_east, v.y_north, v.altitude];
  const vel = [v.vx || 0, v.vy || 0, v.vz || 0];
  S.velocity = vel;
  let F;
  if (R.e) {
    const e = R.e, q0 = [e[0][i], e[1][i], e[2][i], e[3][i]];
    if (exact) F = frameOf(...q0);
    else {
      const q1 = [e[0][i + 1], e[1][i + 1], e[2][i + 1], e[3][i + 1]], s = q0[0] * q1[0] + q0[1] * q1[1] + q0[2] * q1[2] + q0[3] * q1[3] < 0 ? -1 : 1;
      F = frameOf(...q0.map((a, k) => a + (s * q1[k] - a) * f));
    }
  } else F = frameAlong(len(vel) > 1 ? unit(mix(R.railDir, unit(vel), smooth((len(vel) - 1) / 4))) : R.railDir, R.side);
  S.attitudeKnown = !!R.e;
  S.noseUp = Math.atan2(F.nose[2], Math.hypot(F.nose[0], F.nose[1]));                // of the axis that is drawn, before a parachute opens (verify_T31 L1)
  // under a parachute the attitude is not simulated: from the moment it is released the rocket swings under its lines
  S.canopies = canopiesAt(R.canopies, t);
  S.hanging = t >= R.hangs;
  if (S.hanging) F = turned(F, [0, 0, 1], smooth((t - R.hangs) / 1.2));
  S.frame = F;
  S.origin = add(S.at, F.nose, xref);                                         // the nose tip
  S.xref = xref;
  // stages
  const legs = R.doc.legs;
  let leg = 0;
  while (leg + 1 < legs.length && t > legs[leg].t1_s) leg++;
  S.leg = leg;
  S.gone = legs[leg].gone;
  S.parts = R.doc.parts.filter((p) => t > p.t_s).map((p) => partAt(R, p, t));
  // motors
  S.motors = R.doc.motors.map((m) => {
    const part = line(m.left.t, m.left.part, t), burning = t > m.t_ignition_s && t < m.t_burnout_s;
    return { m, part, burning, since: t - m.t_ignition_s, on: R.doc.parts.findIndex((p) => p.components.includes(m.mount) && t > p.t_s) };
  });
  S.thrustPart = Math.max(0, Math.min(1, (v.thrust || 0) / R.thrustMax));
  return S;
}

/** A dropped stage: its calculated path, pointing along it; upright under its own parachute; lying down once it has landed. */
export function partAt(R, p, t) {
  const pos = [line(p.t, p.x_east, t), line(p.t, p.y_north, t), line(p.t, p.altitude, t)], n = p.t.length - 1, i = Math.min(Math.max(at(p.t, t), 0), Math.max(n - 1, 0));
  const dt = n > 0 ? p.t[i + 1] - p.t[i] : 1, vel = n > 0 && dt > 0 ? [(p.x_east[i + 1] - p.x_east[i]) / dt, (p.y_north[i + 1] - p.y_north[i]) / dt, (p.altitude[i + 1] - p.altitude[i]) / dt] : [0, 0, -1];
  const canopies = canopiesAt([...p.deployments].sort((a, b) => a.trigger_t_s - b.trigger_t_s), t);
  let nose = unit(vel);
  if (canopies.length) nose = [0, 0, 1];
  const landed = t >= p.landed_t_s;
  if (landed && !canopies.length) nose = unit([vel[0], vel[1], 0], [1, 0, 0]);
  const F = frameAlong(nose, R.side);
  return { p, at: pos, frame: F, origin: add(pos, F.nose, p.at_x_m), canopies, landed };
}

// ------------------------------------------------------------------ the grain (the engine's segment_at and tube_at: flight/replay.py)
export function segmentAt(g, k, since) {
  const s = g.segments[k], web = line(g.t, g.webs_m[s.web_of], since);
  if (web >= s.web_end_m) return { web, length: 0, port: s.port_m[s.port_m.length - 1], volume: 0 };
  const length = line(s.web_m, s.long_m, web), port = line(s.web_m, s.port_m, web);
  return { web, length, port, volume: (s.area_m2 - Math.PI * port * port) * length };
}
export function tubeAt(g, part) {
  const port = Math.sqrt(Math.max(g.outer_m ** 2 - (part * g.volume_m3) / (Math.PI * g.length_m), 0));
  return { port, volume: Math.PI * (g.outer_m ** 2 - port * port) * g.length_m };
}
/** The propellant of motor `q` (from stateAt) as pieces along the motor: [{x0, x1, port, outer}] in metres from its forward end, with their volume. */
export function grainAt(R, q) {
  const g = R.doc.grains[q.m.grain];
  if (!g) return { pieces: [], volume: 0 };
  if (g.kind === "tube") { const s = tubeAt(g, q.part); return { pieces: s.volume > 0 ? [{ x0: g.x0_m, x1: g.x0_m + g.length_m, port: s.port, outer: g.outer_m }] : [], volume: s.volume }; }
  const pieces = [];
  let volume = 0;
  g.segments.forEach((s, k) => {
    const w = segmentAt(g, k, Math.max(0, q.since));
    volume += w.volume;
    if (!(w.length > 0)) return;
    const gone = s.length_m - w.length * s.squeeze, fore = s.burns_forward && s.burns_aft ? gone / 2 : s.burns_forward ? gone : 0;
    pieces.push({ x0: s.x0_m + fore, x1: s.x0_m + fore + w.length * s.squeeze, port: w.port, outer: s.outer_m });
  });
  return { pieces, volume };
}
