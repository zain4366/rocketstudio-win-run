// The flow solver on the graphics card (T28, T29; CFD-01 to CFD-04; PLAN 8.10, ADR-031, ADR-032). The engine's engine/rocketstudio/cfd_host/flow.py has the same equations with 64-bit numbers.
//
// Finite volumes on one block of cells with empty parts, plane or round per radian: HLLC flux (Davis' wave speeds), MUSCL on density, velocity and pressure with minmod, first order at a face
// whose reconstruction is not positive, two-stage SSP Runge-Kutta. Steady: every cell its own time step. Transient: the smallest one for all, found by k_min1 and k_min2.
//
// One iteration: k_dt, [k_min1, k_min2], flux i, flux j, [k_hoop], update1, flux i, flux j, [k_hoop], update2. Laminar runs take the kv_ versions, which add friction and heat conduction.
// Turbulent: the kt_ versions, and after update2 (and k_calm) k_turb_a, k_turb_b, k_turb_c, which move the model's own quantity nu~ one step on (the engine's cfd_host/turbulence.py; ADR-037).
//
// faceI, faceJ: normal (x, y), size, code. Code 0: between two cells. +k: boundary k with the gas on the lower side, -k: with the gas on the upper side. 99: between empty cells.
// gradI, gradJ (laminar): between cells the two vectors a, b of gradient = a (right - left) + b (difference along the face); at a boundary the distances of the first two cells from it.

struct Params {
  ni : u32, nj : u32, axi : u32, unsteady : u32,
  gamma : f32, cfl : f32, t_end : f32, ncell : u32,
  mu0 : f32, mu_exponent : f32, prandtl : f32, i_exit : u32,
  nj_in : u32, npart : u32, calm : f32, memory : f32,
  calm_from : u32, pad1 : u32, pad2 : u32, pad3 : u32,
  kind : array<vec4<u32>, 8>,
  prm : array<vec4<f32>, 32>,
};

const EXTRAP : u32 = 0u;
const SLIP : u32 = 1u;
const FIXED : u32 = 2u;
const TOTAL : u32 = 3u;
const BACKPRESS : u32 = 4u;
const OPEN : u32 = 5u;
const WALL : u32 = 6u;
const INJECT : u32 = 7u;
const CLOSED : f32 = 99.0;
const SLOW : f32 = 0.5;                                                    // Mach numbers between which the second order fades in behind the nozzle
const FAST : f32 = 1.5;
override MIRROR_LAST : bool = true;                                        // false: walls as in the solver's first version (T4), which let a little gas through a slanted wall

@group(0) @binding(0) var<uniform> P : Params;
@group(0) @binding(1) var<storage, read_write> U : array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> U0 : array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> Fi : array<vec4<f32>>;     // (ni + 1) nj, index j (ni + 1) + i
@group(0) @binding(4) var<storage, read_write> Fj : array<vec4<f32>>;     // ni (nj + 1), index j ni + i
@group(0) @binding(5) var<storage, read> cell : array<vec2<f32>>;         // volume (0: empty), area
@group(0) @binding(6) var<storage, read> faceI : array<vec4<f32>>;
@group(0) @binding(7) var<storage, read> faceJ : array<vec4<f32>>;
@group(0) @binding(8) var<storage, read_write> DR : array<vec2<f32>>;     // time step, square of the residual
@group(0) @binding(9) var<storage, read_write> PART : array<vec2<f32>>;
@group(0) @binding(10) var<storage, read> gradI : array<vec4<f32>>;
@group(0) @binding(11) var<storage, read> gradJ : array<vec4<f32>>;
@group(0) @binding(12) var<storage, read_write> HOOP : array<f32>;
@group(0) @binding(13) var<storage, read_write> CLOCK : array<f32>;       // time, its rest, step, factor of k_scale
@group(0) @binding(14) var<storage, read_write> OUT : array<vec4<f32>>;
@group(0) @binding(15) var<storage, read_write> SLOWLY : array<vec4<f32>>; // the state averaged over the last iterations
@group(0) @binding(16) var<storage, read_write> TURB : array<vec2<f32>>;   // turbulent: nu~, distance from the wall
@group(0) @binding(17) var<storage, read_write> TSUM : array<vec2<f32>>;   // turbulent: what a step brings and what it drains; then the new nu~
@group(0) @binding(18) var<storage, read> SPREAD : array<vec4<f32>>;      // turbulent: for the faces left, right, below, above: the slope across the face for a difference of 1, times the face

fn prim(q : vec4<f32>) -> vec4<f32> {
  let u = q.y / q.x;
  let v = q.z / q.x;
  return vec4<f32>(q.x, u, v, (P.gamma - 1.0) * (q.w - 0.5 * q.x * (u * u + v * v)));
}

fn slot_kind(code : f32) -> u32 {
  let k = u32(abs(code)) - 1u;
  return P.kind[k / 4u][k % 4u];
}
fn slot_prm(code : f32) -> vec4<f32> { return P.prm[u32(abs(code)) - 1u]; }

// Characteristic subsonic inflow (Blazek 2015, section 8.5): total pressure p0, total density r0 and direction e given, the outgoing invariant from inside.
fn drawn_in(p0 : f32, r0 : f32, e : vec2<f32>, w0 : vec4<f32>, n : vec2<f32>) -> vec4<f32> {
  let g = P.gamma;
  let c0sq = g * p0 / r0;
  let dn = -(e.x * n.x + e.y * n.y);
  let rm = -(w0.y * n.x + w0.z * n.y) - 2.0 * sqrt(g * w0.w / w0.x) / (g - 1.0);
  let qa = 1.0 + 2.0 / ((g - 1.0) * dn * dn);
  let qb = 2.0 * rm / (dn * dn);
  let qc = (g - 1.0) * rm * rm / (2.0 * dn * dn) - c0sq;
  let cb = min((-qb + sqrt(max(qb * qb - 4.0 * qa * qc, 0.0))) / (2.0 * qa), sqrt(c0sq));
  let q = max((rm + 2.0 * cb / (g - 1.0)) / dn, 0.0);
  let pb = p0 * pow(cb * cb / c0sq, g / (g - 1.0));
  return vec4<f32>(g * pb / (cb * cb), q * e.x, q * e.y, pb);
}

// State on a burning wall (T29): the mass flow per area prm.x of gas with the total temperature prm.y enters at right angles; the pressure is the flow's. n: unit normal out of the gas.
// The temperature from the total enthalpy: cp t + (prm.x t / p)^2 / 2 = cp prm.y.
fn burning(prm : vec4<f32>, p : f32, n : vec2<f32>) -> vec4<f32> {
  let cp = P.gamma / (P.gamma - 1.0);
  let k = prm.x / p;
  let t = 2.0 * cp * prm.y / (cp + sqrt(cp * cp + 2.0 * cp * prm.y * k * k));
  let q = prm.x * t / p;
  return vec4<f32>(p / t, -q * n.x, -q * n.y, p);
}

fn mirror(w : vec4<f32>, n : vec2<f32>) -> vec4<f32> { return vec4<f32>(w.x, w.yz - 2.0 * dot(w.yz, n) * n, w.w); }

// The state beyond a boundary. w0: the cell next to it, w1: the next one; n: unit normal out of the gas; layer 0 next to the boundary, 1 behind it; inner: asked for by the next face inwards.
fn ghost(code : f32, w0 : vec4<f32>, w1 : vec4<f32>, n : vec2<f32>, layer : u32, inner : bool) -> vec4<f32> {
  let g = P.gamma;
  let t = slot_kind(code);
  let prm = slot_prm(code);
  if (t == EXTRAP) { return w0; }
  if (t == FIXED) { return prm; }
  if (t == SLIP || (t == WALL && !inner)) {
    if (layer == 1u) { return mirror(w1, n); }
    return mirror(w0, n);
  }
  if (t == WALL) { return vec4<f32>(w0.x, 2.0 * prm.x - w0.y, 2.0 * prm.y - w0.z, w0.w); }
  if (t == TOTAL) { return drawn_in(prm.x, prm.y, prm.zw, w0, n); }
  if (t == INJECT) { let w = burning(prm, w0.w, n); return vec4<f32>(w.x, 2.0 * w.y - w0.y, 2.0 * w.z - w0.z, w0.w); }
  let mn = (w0.y * n.x + w0.z * n.y) / sqrt(g * w0.w / w0.x);
  if (mn >= 1.0) { return w0; }
  if (t == BACKPRESS || (prm.z > 0.0 && mn >= 0.0)) { return vec4<f32>(w0.xyz, mix(prm.x, w0.w, prm.z)); }      // prm.z: the share of a pressure wave that is let out
  return vec4<f32>(prm.y, 0.0, 0.0, prm.x);                      // OPEN: ambient gas at rest: waves leave through the Riemann problem and gas is drawn in
}

fn minmod4(a : vec4<f32>, b : vec4<f32>) -> vec4<f32> {
  return select(vec4<f32>(0.0), sign(a) * min(abs(a), abs(b)), a * b > vec4<f32>(0.0));
}

fn hllc(WL : vec4<f32>, WR : vec4<f32>, n : vec2<f32>) -> vec4<f32> {
  let g = P.gamma;
  let unL = WL.y * n.x + WL.z * n.y;
  let utL = -WL.y * n.y + WL.z * n.x;
  let unR = WR.y * n.x + WR.z * n.y;
  let utR = -WR.y * n.y + WR.z * n.x;
  let cL = sqrt(g * WL.w / WL.x);
  let cR = sqrt(g * WR.w / WR.x);
  let EL = WL.w / (g - 1.0) + 0.5 * WL.x * (WL.y * WL.y + WL.z * WL.z);
  let ER = WR.w / (g - 1.0) + 0.5 * WR.x * (WR.y * WR.y + WR.z * WR.z);
  let SL = min(unL - cL, unR - cR);
  let SR = max(unL + cL, unR + cR);
  let SM = (WR.w - WL.w + WL.x * unL * (SL - unL) - WR.x * unR * (SR - unR)) / (WL.x * (SL - unL) - WR.x * (SR - unR));
  var F : vec4<f32>;
  if (SM >= 0.0) {
    F = vec4<f32>(WL.x * unL, WL.x * unL * unL + WL.w, WL.x * unL * utL, unL * (EL + WL.w));
    if (SL < 0.0) {
      let f = WL.x * (SL - unL) / (SL - SM);
      F += SL * (vec4<f32>(f, f * SM, f * utL, f * (EL / WL.x + (SM - unL) * (SM + WL.w / (WL.x * (SL - unL))))) - vec4<f32>(WL.x, WL.x * unL, WL.x * utL, EL));
    }
  } else {
    F = vec4<f32>(WR.x * unR, WR.x * unR * unR + WR.w, WR.x * unR * utR, unR * (ER + WR.w));
    if (SR > 0.0) {
      let f = WR.x * (SR - unR) / (SR - SM);
      F += SR * (vec4<f32>(f, f * SM, f * utR, f * (ER / WR.x + (SM - unR) * (SM + WR.w / (WR.x * (SR - unR))))) - vec4<f32>(WR.x, WR.x * unR, WR.x * utR, ER));
    }
  }
  return vec4<f32>(F.x, F.y * n.x - F.z * n.y, F.y * n.y + F.z * n.x, F.w);
}

// Behind the nozzle the second order fades out where the gas is slow: a jet's edge without friction rolls up and never comes to rest (ADR-031 decision 21).
fn share(w : vec4<f32>, plume : bool) -> f32 {
  if (!plume) { return 1.0; }
  return smoothstep(SLOW, FAST, length(w.yz) / sqrt(P.gamma * w.w / w.x));
}

// Face between the cells m1 (lower side) and p0 (upper side); m2 and p1 are the next ones out.
fn face_flux(m2 : vec4<f32>, m1 : vec4<f32>, p0 : vec4<f32>, p1 : vec4<f32>, f : vec4<f32>, plume : bool) -> vec4<f32> {
  var WL = m1 + 0.5 * share(m1, plume) * minmod4(m1 - m2, p0 - m1);
  var WR = p0 - 0.5 * share(p0, plume) * minmod4(p0 - m1, p1 - p0);
  if (WL.x <= 0.0 || WL.w <= 0.0 || WR.x <= 0.0 || WR.w <= 0.0) { WL = m1; WR = p0; }
  if (MIRROR_LAST && f.w != 0.0) {                                         // at a wall the other side is the exact mirror image, so that nothing passes; a burning wall has its own state on both sides
    let t = slot_kind(f.w);
    if (t == INJECT) {
      if (f.w > 0.0) { WL = burning(slot_prm(f.w), WL.w, f.xy); WR = WL; } else { WR = burning(slot_prm(f.w), WR.w, -f.xy); WL = WR; }
    }
    if (t == SLIP || t == WALL) { if (f.w > 0.0) { WR = mirror(WL, f.xy); } else { WL = mirror(WR, f.xy); } }
  }
  return hllc(WL, WR, f.xy) * f.z;
}

// The flux through a face from the cells and faces around it. id: this face, step: to the next face and the next cell of the same line, lo: the cell on its lower side.
// before, here, after: the faces id - step, id, id + step (outside the block they are never read, because `here` is a boundary there).
struct Line { m2 : vec4<f32>, m1 : vec4<f32>, p0 : vec4<f32>, p1 : vec4<f32> };

fn stencil(c2 : u32, c1 : u32, d0 : u32, d1 : u32, before : vec4<f32>, here : vec4<f32>, after : vec4<f32>) -> Line {
  var L : Line;
  if (here.w == 0.0) {
    L.m1 = prim(U[c1]);
    L.p0 = prim(U[d0]);
    if (before.w == 0.0) { L.m2 = prim(U[c2]); } else { L.m2 = ghost(before.w, L.m1, L.p0, -before.xy, 0u, true); }
    if (after.w == 0.0) { L.p1 = prim(U[d1]); } else { L.p1 = ghost(after.w, L.p0, L.m1, after.xy, 0u, true); }
  } else if (here.w < 0.0) {
    L.p0 = prim(U[d0]);
    if (after.w == 0.0) { L.p1 = prim(U[d1]); } else { L.p1 = ghost(after.w, L.p0, L.p0, after.xy, 0u, true); }
    var w1 = L.p1;
    if (after.w != 0.0) { w1 = L.p0; }
    L.m1 = ghost(here.w, L.p0, w1, -here.xy, 0u, false);
    L.m2 = ghost(here.w, L.p0, w1, -here.xy, 1u, false);
  } else {
    L.m1 = prim(U[c1]);
    if (before.w == 0.0) { L.m2 = prim(U[c2]); } else { L.m2 = ghost(before.w, L.m1, L.m1, -before.xy, 0u, true); }
    var w1 = L.m2;
    if (before.w != 0.0) { w1 = L.m1; }
    L.p0 = ghost(here.w, L.m1, w1, here.xy, 0u, false);
    L.p1 = ghost(here.w, L.m1, w1, here.xy, 1u, false);
  }
  return L;
}

fn line_i(id : u32, i : u32, j : u32) -> Line {
  let c = j * P.ni + i;
  return stencil(c - 2u, c - 1u, c, c + 1u, faceI[max(id, 1u) - 1u], faceI[id], faceI[min(id + 1u, (P.ni + 1u) * P.nj - 1u)]);
}
fn line_j(id : u32) -> Line {
  let c = id;
  return stencil(c - 2u * P.ni, c - P.ni, c, c + P.ni, faceJ[max(id, P.ni) - P.ni], faceJ[id], faceJ[min(id + P.ni, P.ni * (P.nj + 1u) - 1u)]);
}

@compute @workgroup_size(64)
fn k_flux_i(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  let n = P.ni + 1u;
  if (id >= n * P.nj) { return; }
  let f = faceI[id];
  if (f.w == CLOSED) { Fi[id] = vec4<f32>(0.0); return; }
  let L = line_i(id, id % n, id / n);
  Fi[id] = face_flux(L.m2, L.m1, L.p0, L.p1, f, id % n > P.i_exit);
}

@compute @workgroup_size(64)
fn k_flux_j(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ni * (P.nj + 1u)) { return; }
  let f = faceJ[id];
  if (f.w == CLOSED) { Fj[id] = vec4<f32>(0.0); return; }
  let L = line_j(id);
  Fj[id] = face_flux(L.m2, L.m1, L.p0, L.p1, f, id % P.ni >= P.i_exit);
}

// ---------------------------------------------------------------- friction and heat conduction (laminar)

fn mu_of(T : f32) -> f32 { return P.mu0 * pow(T, P.mu_exponent); }
fn uvT(q : vec4<f32>) -> vec3<f32> { let w = prim(q); return vec3<f32>(w.y, w.z, w.w / w.x); }
fn radius(c : u32) -> f32 { return cell[c].x / cell[c].y; }
fn conductivity(mu : f32) -> f32 { return mu * P.gamma / (P.gamma - 1.0) / P.prandtl; }

// What friction and conduction carry through a face between two cells: a, b of `grad`, q1 and q2 the cells, along: the difference along the face; mu, carry: viscosity and conductivity on the face.
fn carried(q1 : vec3<f32>, q2 : vec3<f32>, along : vec3<f32>, G : vec4<f32>, f : vec4<f32>, r : f32, mu : f32, carry : f32) -> vec4<f32> {
  let d = q2 - q1;
  let gx = d * G.x + along * G.z;
  let gy = d * G.y + along * G.w;
  let m = 0.5 * (q1 + q2);
  var div = gx.x + gy.y;
  if (P.axi == 1u) { div += m.y / r; }
  let txx = mu * (2.0 * gx.x - (2.0 / 3.0) * div);
  let tyy = mu * (2.0 * gy.y - (2.0 / 3.0) * div);
  let txy = mu * (gy.x + gx.y);
  let fx = txx * f.x + txy * f.y;
  let fy = txy * f.x + tyy * f.y;
  return vec4<f32>(0.0, fx, fy, m.x * fx + m.y * fy + carry * (gx.z * f.x + gy.z * f.y)) * f.z;
}
fn viscous_inner(q1 : vec3<f32>, q2 : vec3<f32>, along : vec3<f32>, G : vec4<f32>, f : vec4<f32>, r : f32) -> vec4<f32> {
  let mu = mu_of(0.5 * (q1.z + q2.z));
  return carried(q1, q2, along, G, f, r, mu, conductivity(mu));
}

fn wall_slope(x1 : f32, x2 : f32, d1 : f32, d2 : f32) -> f32 {
  if (d2 > 0.0) { return (x1 * d2 / d1 - x2 * d1 / d2) / (d2 - d1); }
  return x1 / d1;
}

fn viscous_wall(q1 : vec3<f32>, q2 : vec3<f32>, G : vec4<f32>, f : vec4<f32>) -> vec4<f32> {
  if (slot_kind(f.w) != WALL) { return vec4<f32>(0.0); }
  let prm = slot_prm(f.w);
  let s = select(-1.0, 1.0, f.w > 0.0);
  let t1 = -(q1.x - prm.x) * f.y + (q1.y - prm.y) * f.x;
  let t2 = -(q2.x - prm.x) * f.y + (q2.y - prm.y) * f.x;
  var T = q1.z;
  if (prm.z > 0.0) { T = prm.z; }
  let mu = mu_of(T);
  let tau = -s * mu * wall_slope(t1, t2, G.x, G.y);
  var heat = 0.0;
  if (prm.z > 0.0) { heat = -s * conductivity(mu) * wall_slope(q1.z - prm.z, q2.z - prm.z, G.x, G.y); }
  let fx = -tau * f.y;
  let fy = tau * f.x;
  return vec4<f32>(0.0, fx, fy, prm.x * fx + prm.y * fy + heat) * f.z;
}

// Differences of velocity and temperature across a cell, up - down and right - left, one-sided at a boundary.
fn across_j(c : u32) -> vec3<f32> {
  var a = c;
  var b = c;
  if (faceJ[c + P.ni].w == 0.0) { a = c + P.ni; }
  if (faceJ[c].w == 0.0) { b = c - P.ni; }
  return uvT(U[a]) - uvT(U[b]);
}
fn across_i(c : u32) -> vec3<f32> {
  let f = c + c / P.ni;
  var a = c;
  var b = c;
  if (faceI[f + 1u].w == 0.0) { a = c + 1u; }
  if (faceI[f].w == 0.0) { b = c - 1u; }
  return uvT(U[a]) - uvT(U[b]);
}

@compute @workgroup_size(64)
fn kv_flux_i(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  let n = P.ni + 1u;
  if (id >= n * P.nj) { return; }
  let f = faceI[id];
  if (f.w == CLOSED) { Fi[id] = vec4<f32>(0.0); return; }
  let i = id % n;
  let j = id / n;
  let L = line_i(id, i, j);
  let c = j * P.ni + i;
  var V : vec4<f32>;
  if (f.w == 0.0) {
    V = viscous_inner(uvT(U[c - 1u]), uvT(U[c]), 0.5 * (across_j(c - 1u) + across_j(c)), gradI[id], f, 0.5 * (radius(c - 1u) + radius(c)));
  } else if (f.w < 0.0) {
    V = viscous_wall(uvT(U[c]), uvT(U[min(c + 1u, P.ncell - 1u)]), gradI[id], f);
  } else {
    V = viscous_wall(uvT(U[c - 1u]), uvT(U[max(c, 2u) - 2u]), gradI[id], f);
  }
  Fi[id] = face_flux(L.m2, L.m1, L.p0, L.p1, f, id % n > P.i_exit) - V;
}

@compute @workgroup_size(64)
fn kv_flux_j(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ni * (P.nj + 1u)) { return; }
  let f = faceJ[id];
  if (f.w == CLOSED) { Fj[id] = vec4<f32>(0.0); return; }
  let L = line_j(id);
  let c = id;
  var V : vec4<f32>;
  if (f.w == 0.0) {
    V = viscous_inner(uvT(U[c - P.ni]), uvT(U[c]), 0.5 * (across_i(c - P.ni) + across_i(c)), gradJ[id], f, 0.5 * (radius(c - P.ni) + radius(c)));
  } else if (f.w < 0.0) {
    V = viscous_wall(uvT(U[c]), uvT(U[min(c + P.ni, P.ncell - 1u)]), gradJ[id], f);
  } else {
    V = viscous_wall(uvT(U[c - P.ni]), uvT(U[max(c, 2u * P.ni) - 2u * P.ni]), gradJ[id], f);
  }
  Fj[id] = face_flux(L.m2, L.m1, L.p0, L.p1, f, id % P.ni >= P.i_exit) - V;
}

// Velocity through a face of cell c, out of the cell: other is the cell behind the face.
fn through(c : u32, other : u32, f : vec4<f32>) -> f32 {
  var v = uvT(U[c]).xy;
  if (f.w == 0.0) { v = 0.5 * (v + uvT(U[other]).xy); }
  else { let t = slot_kind(f.w); if (t == SLIP || t == WALL) { return 0.0; } }
  return dot(v, f.xy) * f.z;
}

@compute @workgroup_size(64)
fn k_hoop(@builtin(global_invocation_id) gid : vec3<u32>) {
  let c = gid.x;
  if (c >= P.ncell) { return; }
  let V = cell[c].x;
  if (V <= 0.0 || P.axi == 0u) { HOOP[c] = 0.0; return; }
  let fi = c + c / P.ni;
  let last = P.ncell - 1u;
  let div = (through(c, min(c + 1u, last), faceI[fi + 1u]) - through(c, max(c, 1u) - 1u, faceI[fi])
    + through(c, min(c + P.ni, last), faceJ[c + P.ni]) - through(c, max(c, P.ni) - P.ni, faceJ[c])) / V;
  let q = uvT(U[c]);
  HOOP[c] = mu_of(q.z) * (2.0 * q.y / radius(c) - (2.0 / 3.0) * div);
}

// ---------------------------------------------------------------- time step and update

@compute @workgroup_size(64)
fn k_dt(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ncell) { return; }
  let V = cell[id].x;
  if (V <= 0.0) { DR[id].x = 1e30; return; }
  let w = prim(U[id]);
  let c = sqrt(P.gamma * w.w / w.x);
  let k = id + id / P.ni;
  let a = faceI[k];
  let b = faceI[k + 1u];
  let d = faceJ[id];
  let e = faceJ[id + P.ni];
  let s = (abs(w.y * a.x + w.z * a.y) + c) * a.z + (abs(w.y * b.x + w.z * b.y) + c) * b.z + (abs(w.y * d.x + w.z * d.y) + c) * d.z + (abs(w.y * e.x + w.z * e.y) + c) * e.z;
  var rate = 0.5 * s;
  if (P.mu0 > 0.0) {
    let nu = max(4.0 / 3.0, P.gamma / P.prandtl) * mu_of(w.w / w.x) / w.x;
    rate += nu * (a.z * a.z + b.z * b.z + d.z * d.z + e.z * e.z) / V;
  }
  DR[id].x = P.cfl * V / rate;
}

fn net(id : u32) -> vec4<f32> {
  let k = id + id / P.ni;
  return Fi[k + 1u] - Fi[k] + Fj[id + P.ni] - Fj[id];
}

fn time_step(id : u32) -> f32 {
  if (P.unsteady == 1u) { return CLOCK[2]; }
  return DR[id].x;
}

fn first(id : u32, hoop : f32) {
  let g = cell[id];
  if (g.x <= 0.0) { DR[id].y = 0.0; return; }
  let q = U[id];
  var R = net(id);
  if (P.axi == 1u) { R.z -= (prim(q).w - hoop) * g.y; }
  U0[id] = q;
  U[id] = q - (time_step(id) / g.x) * R;
  let r = R.x / g.x;
  DR[id].y = r * r;
}

fn second(id : u32, hoop : f32) {
  let g = cell[id];
  if (g.x <= 0.0) { return; }
  let q = U[id];
  var R = net(id);
  if (P.axi == 1u) { R.z -= (prim(q).w - hoop) * g.y; }
  U[id] = 0.5 * U0[id] + 0.5 * (q - (time_step(id) / g.x) * R);
}

@compute @workgroup_size(64)
fn k_update1(@builtin(global_invocation_id) gid : vec3<u32>) { if (gid.x < P.ncell) { first(gid.x, 0.0); } }
@compute @workgroup_size(64)
fn k_update2(@builtin(global_invocation_id) gid : vec3<u32>) { if (gid.x < P.ncell) { second(gid.x, 0.0); } }
@compute @workgroup_size(64)
fn kv_update1(@builtin(global_invocation_id) gid : vec3<u32>) { if (gid.x < P.ncell) { first(gid.x, HOOP[gid.x]); } }
@compute @workgroup_size(64)
fn kv_update2(@builtin(global_invocation_id) gid : vec3<u32>) { if (gid.x < P.ncell) { second(gid.x, HOOP[gid.x]); } }

// ---------------------------------------------------------------- turbulence (Spalart and Allmaras 1992, without the trip; Allmaras, Johnson and Spalart 2012)

const KAPPA : f32 = 0.41;
const CB1 : f32 = 0.1355;
const CB2 : f32 = 0.622;
const SIGMA : f32 = 2.0 / 3.0;
const CW1 : f32 = CB1 / (KAPPA * KAPPA) + (1.0 + CB2) / SIGMA;
const CV1_3 : f32 = 357.911;                                               // 7.1 cubed
const PRANDTL_T : f32 = 0.9;
const NU_IN : f32 = 3.0;                                                   // nu~ over nu of what flows in

fn fv1(chi : f32) -> f32 { let c = chi * chi * chi; return c / (c + CV1_3); }
fn nu_of(w : vec4<f32>) -> f32 { return mu_of(w.w / w.x) / w.x; }
fn eddy(w : vec4<f32>, nu : f32) -> f32 { return w.x * nu * fv1(nu / nu_of(w)); }

// What stands against a flux between two cells with nu~ a and b (c0, c1: over the gas's own), from the first cell to the face and from there to the second: nu~ is a straight line; Gauss' four points.
fn halves(c0 : f32, c1 : f32) -> vec2<f32> {
  let x = c0 + (c1 - c0) * vec4<f32>(0.0694318442029737, 0.3300094782075719, 0.6699905217924281, 0.9305681557970263);
  let c = x * x * x;
  let r = vec4<f32>(0.1739274225687269, 0.3260725774312731, 0.3260725774312731, 0.1739274225687269) / (1.0 + x * c / (c + CV1_3));
  return vec2<f32>(r.x + r.y, r.z + r.w);
}

// u+ at y+ from a smooth wall, as the model itself has it where the shear is constant (Allmaras, Johnson and Spalart 2012, Appendix).
fn law(y : f32) -> f32 {
  let p = y + 8.148221580024245;
  let q = y - 6.9287093849022945;
  return 5.0333908790505579 + 2.5496773539754747 * log(p * p + 55.6529071228069) - 1.3301651588535228 * log(q * q + 55.77320154669673)
    - 3.599459109332379 * atan2(7.4600876082527945, p) - 3.6397531868684494 * atan2(7.468145790401841, q);
}

// Shear at a wall that takes no heat, from the speed along it at the distance y (van Driest's transformed speed): w is the state there.
fn wall_shear(speed : f32, y : f32, w : vec4<f32>) -> f32 {
  let cp = P.gamma / (P.gamma - 1.0);
  let r = pow(P.prandtl, 1.0 / 3.0);
  let tw = w.w / w.x + r * speed * speed / (2.0 * cp);
  let c = sqrt(2.0 * cp * tw / r);
  let u = c * asin(min(speed / c, 1.0));
  let rw = w.w / tw;
  let re = max(rw * u * y / mu_of(tw), 0.01);
  let want = log(re);
  var x = max(0.5 * want, want - 3.0);
  for (var k = 0; k < 5; k++) {
    let yp = exp(x);
    let up = law(yp);
    let chi = KAPPA * yp;
    x -= (log(up) + x - want) / (1.0 + yp / (up * (1.0 + chi * fv1(chi))));
  }
  let ut = u * exp(x) / re;
  return rw * ut * ut;
}

fn viscous_inner_t(c1 : u32, c2 : u32, along : vec3<f32>, G : vec4<f32>, f : vec4<f32>, r : f32) -> vec4<f32> {
  let q1 = uvT(U[c1]);
  let q2 = uvT(U[c2]);
  let mu = mu_of(0.5 * (q1.z + q2.z));
  let over = 0.5 * (U[c1].x + U[c2].x) / mu;
  let h = halves(over * TURB[c1].x, over * TURB[c2].x);
  let e = mu * (1.0 / (h.x + h.y) - 1.0);
  return carried(q1, q2, along, G, f, r, mu + e, conductivity(mu) + e * P.gamma / (P.gamma - 1.0) / PRANDTL_T);
}

fn viscous_wall_t(c : u32, y : f32, f : vec4<f32>) -> vec4<f32> {
  if (slot_kind(f.w) != WALL) { return vec4<f32>(0.0); }
  let prm = slot_prm(f.w);
  let w = prim(U[c]);
  let t1 = -(w.y - prm.x) * f.y + (w.z - prm.y) * f.x;
  let tau = -select(-1.0, 1.0, f.w > 0.0) * sign(t1) * wall_shear(abs(t1), y, w);
  let fx = -tau * f.y;
  let fy = tau * f.x;
  return vec4<f32>(0.0, fx, fy, prm.x * fx + prm.y * fy) * f.z;
}

@compute @workgroup_size(64)
fn kt_flux_i(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  let n = P.ni + 1u;
  if (id >= n * P.nj) { return; }
  let f = faceI[id];
  if (f.w == CLOSED) { Fi[id] = vec4<f32>(0.0); return; }
  let i = id % n;
  let j = id / n;
  let L = line_i(id, i, j);
  let c = j * P.ni + i;
  var V : vec4<f32>;
  if (f.w == 0.0) {
    V = viscous_inner_t(c - 1u, c, 0.5 * (across_j(c - 1u) + across_j(c)), gradI[id], f, 0.5 * (radius(c - 1u) + radius(c)));
  } else {
    V = viscous_wall_t(select(c - 1u, c, f.w < 0.0), gradI[id].x, f);
  }
  Fi[id] = face_flux(L.m2, L.m1, L.p0, L.p1, f, id % n > P.i_exit) - V;
}

@compute @workgroup_size(64)
fn kt_flux_j(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ni * (P.nj + 1u)) { return; }
  let f = faceJ[id];
  if (f.w == CLOSED) { Fj[id] = vec4<f32>(0.0); return; }
  let L = line_j(id);
  let c = id;
  var V : vec4<f32>;
  if (f.w == 0.0) {
    V = viscous_inner_t(c - P.ni, c, 0.5 * (across_i(c - P.ni) + across_i(c)), gradJ[id], f, 0.5 * (radius(c - P.ni) + radius(c)));
  } else {
    V = viscous_wall_t(select(c - P.ni, c, f.w < 0.0), gradJ[id].x, f);
  }
  Fj[id] = face_flux(L.m2, L.m1, L.p0, L.p1, f, id % P.ni >= P.i_exit) - V;
}

@compute @workgroup_size(64)
fn kt_hoop(@builtin(global_invocation_id) gid : vec3<u32>) {
  let c = gid.x;
  if (c >= P.ncell) { return; }
  let V = cell[c].x;
  if (V <= 0.0 || P.axi == 0u) { HOOP[c] = 0.0; return; }
  let fi = c + c / P.ni;
  let last = P.ncell - 1u;
  let div = (through(c, min(c + 1u, last), faceI[fi + 1u]) - through(c, max(c, 1u) - 1u, faceI[fi])
    + through(c, min(c + P.ni, last), faceJ[c + P.ni]) - through(c, max(c, P.ni) - P.ni, faceJ[c])) / V;
  let w = prim(U[c]);
  HOOP[c] = (mu_of(w.w / w.x) + eddy(w, TURB[c].x)) * (2.0 * w.z / radius(c) - (2.0 / 3.0) * div);
}

@compute @workgroup_size(64)
fn kt_dt(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ncell) { return; }
  let V = cell[id].x;
  if (V <= 0.0) { DR[id].x = 1e30; return; }
  let w = prim(U[id]);
  let c = sqrt(P.gamma * w.w / w.x);
  let k = id + id / P.ni;
  let a = faceI[k];
  let b = faceI[k + 1u];
  let d = faceJ[id];
  let e = faceJ[id + P.ni];
  let s = (abs(w.y * a.x + w.z * a.y) + c) * a.z + (abs(w.y * b.x + w.z * b.y) + c) * b.z + (abs(w.y * d.x + w.z * d.y) + c) * d.z + (abs(w.y * e.x + w.z * e.y) + c) * e.z;
  let nu = max(4.0 / 3.0, P.gamma / P.prandtl) * (mu_of(w.w / w.x) + eddy(w, TURB[id].x)) / w.x;
  DR[id].x = P.cfl * V / (0.5 * s + nu * (a.z * a.z + b.z * b.z + d.z * d.z + e.z * e.z) / V);
}

// What one face brings into a cell and what it drains, over the cell's volume: m is the mass flow out of the cell, `slope` the face's number in SPREAD, other the cell behind it.
fn exchange(c : u32, other : u32, inner : bool, m : f32, slope : f32, lam : f32, rho : f32) -> vec2<f32> {
  let pad = TURB[c].x + lam;
  let into = max(-m, 0.0) / rho;
  if (!inner) { return vec2<f32>(into * NU_IN * lam, into); }
  let nb = TURB[other].x;
  let w = into + ((1.0 + CB2) * 0.5 * (pad + nb + nu_of(prim(U[other]))) - CB2 * pad) * slope / SIGMA;
  return vec2<f32>(w * nb, w);
}

// nu~ carried by the flow, first order upstream, and spread by both viscosities; (1 + cb2) div((nu + nu~) grad nu~) - cb2 (nu + nu~) div grad nu~ has only positive shares.
@compute @workgroup_size(64)
fn k_turb_a(@builtin(global_invocation_id) gid : vec3<u32>) {
  let c = gid.x;
  if (c >= P.ncell) { return; }
  let V = cell[c].x;
  if (V <= 0.0) { TSUM[c] = vec2<f32>(0.0); return; }
  let w = prim(U[c]);
  let lam = nu_of(w);
  let k = c + c / P.ni;
  let s = SPREAD[c];                                                       // 0 at a boundary
  let g = exchange(c, max(c, 1u) - 1u, s.x != 0.0, -Fi[k].x, s.x, lam, w.x) + exchange(c, min(c + 1u, P.ncell - 1u), s.y != 0.0, Fi[k + 1u].x, s.y, lam, w.x)
    + exchange(c, max(c, P.ni) - P.ni, s.z != 0.0, -Fj[c].x, s.z, lam, w.x) + exchange(c, min(c + P.ni, P.ncell - 1u), s.w != 0.0, Fj[c + P.ni].x, s.w, lam, w.x);
  TSUM[c] = g / V;
}

// The speed on a face of cell c times the face, along the circulation round the cell; between two cells the same shear stands on both sides of the face.
fn round_face(c : u32, other : u32, f : vec4<f32>, q : vec3<f32>, rho : f32) -> f32 {
  var v = q.xy;
  if (f.w == 0.0) {
    let o = uvT(U[other]);
    let over = 0.5 * (rho + U[other].x) / mu_of(0.5 * (q.z + o.z));
    let h = halves(over * TURB[c].x, over * TURB[other].x);
    v = (v * h.y + o.xy * h.x) / (h.x + h.y);
  } else if (slot_kind(f.w) == WALL) { v = slot_prm(f.w).xy; }
  return (v.y * f.x - v.x * f.y) * f.z;
}

// The largest speed along a wall with friction next to cell c; -1: there is none.
fn along_wall(f : vec4<f32>, q : vec3<f32>) -> f32 {
  if (f.w == 0.0 || f.w == CLOSED || slot_kind(f.w) != WALL) { return -1.0; }
  let prm = slot_prm(f.w);
  return abs(-(q.x - prm.x) * f.y + (q.y - prm.y) * f.x);
}

@compute @workgroup_size(64)
fn k_turb_b(@builtin(global_invocation_id) gid : vec3<u32>) {
  let c = gid.x;
  if (c >= P.ncell) { return; }
  let V = cell[c].x;
  if (V <= 0.0) { TSUM[c] = vec2<f32>(0.0); return; }
  let w = prim(U[c]);
  let q = vec3<f32>(w.y, w.z, w.w / w.x);
  let k = c + c / P.ni;
  let fa = faceI[k];
  let fb = faceI[k + 1u];
  let fd = faceJ[c];
  let fe = faceJ[c + P.ni];
  let d = TURB[c].y;
  let wall = max(max(along_wall(fa, q), along_wall(fb, q)), max(along_wall(fd, q), along_wall(fe, q)));
  if (wall >= 0.0) { TSUM[c].x = KAPPA * d * sqrt(wall_shear(wall, d, w) / w.x); return; }
  let last = P.ncell - 1u;
  var omega = (round_face(c, min(c + 1u, last), fb, q, w.x) - round_face(c, max(c, 1u) - 1u, fa, q, w.x)
    + round_face(c, min(c + P.ni, last), fe, q, w.x) - round_face(c, max(c, P.ni) - P.ni, fd, q, w.x)) / V;
  if (P.axi == 1u) { omega += w.y / radius(c); }
  omega = abs(omega);
  let nu = TURB[c].x;
  let chi = nu / nu_of(w);
  let kd2 = KAPPA * KAPPA * d * d;
  let bar = nu / kd2 * (1.0 - chi / (1.0 + chi * fv1(chi)));
  var shat = omega + bar;
  if (bar < -0.7 * omega) { shat = omega + omega * (0.49 * omega + 0.9 * bar) / (-0.5 * omega - bar); }
  var r = 10.0;
  if (shat > 0.0) { r = min(nu / max(shat * kd2, 1e-30), 10.0); }
  let r2 = r * r;
  let g = r + 0.3 * (r2 * r2 * r2 - r);
  let g2 = g * g;
  let fw = g * pow(65.0 / (g2 * g2 * g2 + 64.0), 1.0 / 6.0);
  let dt = DR[c].x;
  let sum = TSUM[c];
  TSUM[c].x = (nu + dt * (sum.x + CB1 * shat * nu)) / (1.0 + dt * (sum.y + CW1 * fw * nu / (d * d)));
}

@compute @workgroup_size(64)
fn k_turb_c(@builtin(global_invocation_id) gid : vec3<u32>) { if (gid.x < P.ncell) { TURB[gid.x].x = TSUM[gid.x].x; } }

// Selective frequency damping (Akervik et al., Physics of Fluids 18, 068102, 2006; in the split form of Jordi, Cotter and Sherwin, 2014): the flow behind the nozzle is drawn towards its own running
// average. That stops waves which would travel along the jet's edge for ever, and vanishes in a steady flow, which is therefore the one of the equations without it.
@compute @workgroup_size(64)
fn k_calm(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ncell || id % P.ni < P.calm_from || cell[id].x <= 0.0) { return; }
  let q = U[id];
  let a = SLOWLY[id];
  let s = P.calm + 1.0 / P.memory;
  let m = (q / P.memory + P.calm * a) / s;
  let d = (q - a) * exp(-s * DR[id].x) / s;
  U[id] = m + P.calm * d;
  SLOWLY[id] = m - d / P.memory;
}

// Every state times one factor: a port's flow keeps its shape while its pressure is brought to the level at which the throat passes what the wall makes (ADR-032 decision 20).
@compute @workgroup_size(64)
fn k_scale(@builtin(global_invocation_id) gid : vec3<u32>) {
  if (gid.x < P.ncell && cell[gid.x].x > 0.0) { U[gid.x] *= CLOCK[3]; SLOWLY[gid.x] *= CLOCK[3]; }
}

// ---------------------------------------------------------------- sums and smallest values

var<workgroup> acc : array<vec2<f32>, 256>;

fn combine(a : vec2<f32>, b : vec2<f32>, smallest : bool) -> vec2<f32> {
  if (smallest) { return min(a, b); }
  return a + b;
}

fn reduce(l : u32, group : u32, smallest : bool) {
  workgroupBarrier();
  for (var stride = 128u; stride > 0u; stride = stride / 2u) {
    if (l < stride) { acc[l] = combine(acc[l], acc[l + stride], smallest); }
    workgroupBarrier();
  }
  if (l == 0u) { PART[group] = acc[0]; }
}

// Sum of the squared residual: over all cells, and over those inside the nozzle.
@compute @workgroup_size(256)
fn k_sum(@builtin(global_invocation_id) gid : vec3<u32>, @builtin(local_invocation_index) l : u32, @builtin(workgroup_id) w : vec3<u32>) {
  var v = vec2<f32>(0.0);
  if (gid.x < P.ncell) {
    v.x = DR[gid.x].y;
    if (gid.x % P.ni < P.i_exit) { v.y = v.x; }
  }
  acc[l] = v;
  reduce(l, w.x, false);
}

@compute @workgroup_size(256)
fn k_min1(@builtin(global_invocation_id) gid : vec3<u32>, @builtin(local_invocation_index) l : u32, @builtin(workgroup_id) w : vec3<u32>) {
  var v = vec2<f32>(1e30);
  if (gid.x < P.ncell) { v = vec2<f32>(DR[gid.x].x); }
  acc[l] = v;
  reduce(l, w.x, true);
}

// The step for all cells, never past the end; time is summed with the rest that a 32-bit number loses.
@compute @workgroup_size(1)
fn k_min2() {
  var dt = 1e30;
  for (var k = 0u; k < P.npart; k++) { dt = min(dt, PART[k].x); }
  let left = (P.t_end - CLOCK[0]) - CLOCK[1];
  if (dt >= left) {
    CLOCK[2] = max(left, 0.0);
    CLOCK[0] = P.t_end;
    CLOCK[1] = 0.0;
    return;
  }
  CLOCK[2] = dt;
  let y = dt + CLOCK[1];
  let t = CLOCK[0] + y;
  CLOCK[1] = y - (t - CLOCK[0]);
  CLOCK[0] = t;
}

// Fluxes through the inlet and through the exit plane, and the cells just before the exit plane.
@compute @workgroup_size(64)
fn k_gather(@builtin(global_invocation_id) gid : vec3<u32>) {
  let j = gid.x;
  if (j >= P.nj_in) { return; }
  let row = j * (P.ni + 1u);
  OUT[j] = Fi[row];
  OUT[P.nj + j] = Fi[row + P.i_exit];
  OUT[2u * P.nj + j] = U[j * P.ni + P.i_exit - 1u];
}

// Fluxes through the lowest and the highest row of faces: the skin of a body, and the far boundary (T29).
@compute @workgroup_size(64)
fn k_gather_j(@builtin(global_invocation_id) gid : vec3<u32>) {
  let i = gid.x;
  if (i >= P.ni) { return; }
  OUT[3u * P.nj + i] = Fj[i];
  OUT[3u * P.nj + P.ni + i] = Fj[P.nj * P.ni + i];
}
