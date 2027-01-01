// The launch replay's cameras (UX-F5): fixed on the ground, following, on the rocket, and the cinematic flight from the whole path into the
// burning motor. A camera is a point with three directions and a lens; it is a function of the replay's state, never of the last frame.
import { add, sub, dot, cross, len, unit, lerp, mix, smooth, point, stateAt, line } from "./state.js";

export const MODES = [["ground", "Ground"], ["follow", "Follow"], ["onboard", "On board"], ["cinematic", "Cinematic"]];
const RAD = Math.PI / 180, UP = [0, 0, 1];
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
export const lens = (deg) => 1 / Math.tan((deg * RAD) / 2);
export const START = { yaw: 52, pitch: 7, zoom: 1 };

/** A camera at `eye` that looks along `dir`; `up` says which way is up in the picture. */
export function looking(eye, dir, up, f) {
  const back = unit([-dir[0], -dir[1], -dir[2]]);
  let right = cross(up, back);
  if (len(right) < 1e-6) right = cross([0, 1, 0], back);
  right = unit(right);
  return { eye, right, up: cross(back, right), back, f };
}
/** Pixels per metre at distance z in a picture h pixels high. */
export const scaleAt = (cam, h, z) => (cam.f * h) / 2 / z;
/** A point of the world in the picture: [x, y, distance in front of the camera]. */
export function project(cam, w, h, p) {
  const v = sub(p, cam.eye), z = -dot(v, cam.back), s = scaleAt(cam, h, z);
  return [w / 2 + dot(v, cam.right) * s, h / 2 - dot(v, cam.up) * s, z];
}

const horizontal = (R, yaw) => { const a = Math.atan2(R.railDir[0], R.railDir[1]) + yaw * RAD; return [Math.sin(a), Math.cos(a), 0]; };
const backOf = (R, look) => { const h = horizontal(R, look.yaw + 90), p = clamp(look.pitch, -89, 89) * RAD; return [h[0] * Math.cos(p), h[1] * Math.cos(p), Math.sin(p)]; };
const orbit = (o) => looking(add(o.target, o.back, o.dist), [-o.back[0], -o.back[1], -o.back[2]], o.up || UP, o.f);

/** The distance at which `tall` metres (across the picture's height) and `wide` metres fill `part` of the picture. */
const fit = (tall, wide, aspect, f, part) => Math.max((tall * f) / 2, (wide * f) / 2 / aspect) / part;

// ------------------------------------------------------------------ the shots
/** How much hangs above the rocket: the length of lines and canopies. */
export function hangingLength(S) {
  let up = 0;
  for (const c of S.canopies) up = Math.max(up, (c.d.kind === "streamer" ? c.d.lines_m : c.d.lines_m + 0.35 * c.d.diameter_m) * c.open);
  return S.canopies.length > 1 ? up * 1.5 : up;
}

function followShot(R, S, look, aspect) {
  const f = lens(38), back = backOf(R, look), above = hangingLength(S), tail = R.L, top = tail + above;
  const lift = S.frame.nose, leaning = Math.sqrt(Math.max(0, 1 - lift[2] ** 2)), tall = top * Math.max(Math.abs(lift[2]), 0.3), wide = Math.max(top * leaning, 2.2 * R.L * 0.3);
  const mid = point(S.frame, S.origin, tail / 2 - above / 2);
  return { target: mid, back, dist: fit(tall, wide, aspect, f, 0.52) / look.zoom, f, cut: 0 };
}

/** The motor cut open: which one, and the camera square to its axis on the side the user looks from. */
export function openMotor(R, S) {
  const lit = S.motors.filter((q) => q.on < 0 && !S.gone.includes(q.m.mount));
  return lit.find((q) => q.burning) || lit.find((q) => S.t < q.m.t_ignition_s) || lit[lit.length - 1] || null;
}
function motorShot(R, S, look, aspect) {
  const q = openMotor(R, S);
  if (!q) return null;
  const m = q.m, f = lens(34), b = backOf(R, look), a = S.frame.aft, back = unit(add(b, a, -dot(b, a)), S.frame.z);
  const target = point(S.frame, S.origin, m.x0_m + 0.55 * m.length_m, m.y_m, m.z_m), v = Math.abs(a[2]);
  return { target, back, dist: fit(1.45 * m.length_m * Math.max(v, 0.25), 1.45 * m.length_m * Math.sqrt(Math.max(0, 1 - v * v)) + 2.4 * m.diameter_m, aspect, f, 0.9) / look.zoom, f, cut: 1, motor: q };
}

function pathShot(R, look, aspect) {
  const V = R.V, b = backOf(R, { ...look, pitch: Math.max(look.pitch, 6) }), right = unit(cross(UP, b)), up = cross(b, right);
  let r0 = Infinity, r1 = -Infinity, u0 = Infinity, u1 = -Infinity;
  const step = Math.max(1, Math.floor(R.t.length / 200));
  for (let k = 0; k < R.t.length; k += step) { const p = [V.x_east[k], V.y_north[k], V.altitude[k]], r = dot(p, right), u = dot(p, up); r0 = Math.min(r0, r); r1 = Math.max(r1, r); u0 = Math.min(u0, u); u1 = Math.max(u1, u); }
  u0 -= 0.24 * Math.max(u1 - u0, 4 * R.L);                                                              // room for the numbers under it
  const f = lens(38), c = add(add([0, 0, 0], right, (r0 + r1) / 2), up, (u0 + u1) / 2);
  return { target: c, back: b, dist: fit(Math.max(u1 - u0, 4 * R.L), Math.max(r1 - r0, R.L), aspect, f, 0.78) / look.zoom, f, cut: 0 };
}

/** From one shot to another: the distance changes by equal factors, and what the camera looks at keeps its place in the picture. */
function between(a, b, w) {
  if (w <= 0 || !b) return a;
  if (w >= 1 || !a) return b;
  const d = Math.exp(lerp(Math.log(a.dist), Math.log(b.dist), w)), k = Math.abs(a.dist - b.dist) > 1e-9 * a.dist ? (a.dist - d) / (a.dist - b.dist) : w;
  return { target: mix(a.target, b.target, k), back: unit(mix(a.back, b.back, w)), dist: d, f: lerp(a.f, b.f, w), cut: smooth((lerp(a.cut, b.cut, w) - 0.55) / 0.4), motor: b.motor || a.motor };
}

// ------------------------------------------------------------------ the cinematic timeline: film seconds to flight seconds
/** The film's parts: [name, seconds]; the burn is slowed down, the long descent is hurried. */
export function film(R) {
  const lit = Number.isFinite(R.lit) ? R.lit : 0, first = R.doc.motors.filter((m) => m.t_ignition_s === lit), out = first.length ? Math.max(...first.map((m) => m.t_burnout_s)) : 0;
  const ap = (R.doc.events.find((e) => e.kind === "apogee" && e.of === "rocket") || {}).t_s ?? R.end;
  const has = first.length > 0, knots = [[0, 0], [2.2, 0], [4.2, 0]];
  let s = 4.2;
  const go = (sec, t) => { if (t > knots[knots.length - 1][1] || sec) { s += sec; knots.push([s, Math.max(t, knots[knots.length - 1][1])]); } };
  if (has) { go(1.6, lit); go(4.5, lerp(lit, out, 0.62)); go(1.6, out); }
  const inside = s;
  if (ap > out) go(clamp(1.6 * Math.log2(1 + ap - out), 3, 7), ap);
  const top = s, fall = R.end - ap;
  if (fall > 0) { const hang = Math.min(0.25 * fall, Math.max(4, (R.canopies.length ? R.canopies[0].inflated_t_s - ap : 0) + 3)); go(4, ap + hang); go(clamp(1.3 * Math.log2(1 + fall), 3, 7), R.end - Math.min(3, 0.05 * fall)); go(2, R.end); }
  go(1.2, R.end);
  return { s: knots.map((k) => k[0]), t: knots.map((k) => k[1]), length: s, has, inside, top, open: has ? 4.2 : 0 };
}
export const filmTime = (F, s) => line(F.s, F.t, s);
/** The film second at which a flight time is shown (the last one, where the film stands still). */
export function filmSecond(F, t) {
  for (let i = F.t.length - 1; i > 0; i--) if (t >= F.t[i - 1] && F.t[i] > F.t[i - 1]) return Math.min(F.s[i], F.s[i - 1] + ((t - F.t[i - 1]) / (F.t[i] - F.t[i - 1])) * (F.s[i] - F.s[i - 1]));
  return 0;
}

function cinematic(R, S, look, aspect, F, s, still) {
  const ramp = (a, b) => (still ? (s >= (a + b) / 2 ? 1 : 0) : smooth((s - a) / (b - a)));
  const slow = { ...look, yaw: look.yaw + (still ? 0 : 0.9 * Math.min(s, F.top)) }, whole = pathShot(R, look, aspect), near = followShot(R, S, slow, aspect);
  let shot = between(whole, near, ramp(1.2, 3.4));
  if (F.has) { const m = motorShot(R, S, slow, aspect); if (m) shot = between(shot, m, ramp(3.2, F.open + 0.4) * (1 - ramp(F.inside - 1.8, F.inside + 0.6))); }
  if (!still) shot = { ...shot, dist: shot.dist * (1 + 0.5 * smooth((s - F.inside) / 3) * (1 - smooth((s - F.top) / 2))) };
  return shot;
}

// ------------------------------------------------------------------ the camera of a mode
/**
 * how: {mode, look: {yaw, pitch, zoom}, cut (the motor cut open), film, s (film second), still}. Returns a camera with cut (0..1), motor, and what it shows.
 */
export function cameraAt(R, S, how, aspect) {
  const { mode, look } = how;
  if (mode === "onboard") {
    // beside the body, a third of the way down, looking aft along the skin with the body at the edge of the picture
    const a = look.yaw - START.yaw, c = Math.cos(a * RAD), q = Math.sin(a * RAD), r = 2.6 * R.radius + 0.03 * R.L, out = add(add([0, 0, 0], S.frame.y, c), S.frame.z, q);
    const eye = add(point(S.frame, S.origin, 0.28 * R.L), out, r), dir = unit(add(S.frame.aft, out, 0.10 - (look.pitch - START.pitch) * 0.01));
    return { ...looking(eye, dir, out, lens(72) * clamp(look.zoom, 0.6, 4)), mode, cut: 0 };
  }
  if (mode === "ground") {
    // a tripod beside the pad: it turns to keep the rocket in the picture, and its lens narrows as the rocket goes away
    const d = Math.max(9 * R.L, Math.min(0.12 * R.top, 60 * R.L)), eye = add([0, 0, R.ground + Math.max(1.6, 0.35 * R.L)], horizontal(R, look.yaw + 90), d);
    const above = hangingLength(S), mid = point(S.frame, S.origin, R.L / 2 - above / 2), off = sub(mid, eye), far = len(off);
    const near = (0.27 * 2 * d) / (R.L * 1.0), f = Math.min(near * (far / d) ** 0.85, 1.9 * far / (R.L + above)) * look.zoom;
    const aim = unit(off), tilt = (look.pitch - START.pitch) * 0.02 / f, side = unit(cross(aim, UP), [1, 0, 0]);
    return { ...looking(eye, unit(add(aim, cross(side, aim), tilt)), UP, f), mode, cut: 0, target: mid };
  }
  let shot;
  if (mode === "cinematic") shot = cinematic(R, S, look, aspect, how.film, how.s, how.still);
  else shot = how.cut ? motorShot(R, S, look, aspect) || followShot(R, S, look, aspect) : followShot(R, S, look, aspect);
  // never below the ground
  const low = R.ground + 0.06 * R.L - (shot.target[2] + shot.back[2] * shot.dist);
  if (low > 0 && shot.dist > 0) shot = { ...shot, back: unit([shot.back[0], shot.back[1], Math.min(0.98, shot.back[2] + low / shot.dist)]) };
  return { ...orbit(shot), mode, cut: shot.cut, motor: shot.motor, target: shot.target, dist: shot.dist };
}
export { stateAt };
