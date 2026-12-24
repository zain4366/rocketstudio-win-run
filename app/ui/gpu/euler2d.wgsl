// T4 CFD spike: 2-D finite-volume Euler solver, f32 (PLAN 8.10; production in T28).
// Structured body-fitted grid, planar or axisymmetric (per-radian form, radial source p*A),
// MUSCL reconstruction of primitive variables with the minmod limiter, HLLC flux (Davis wave
// speeds), 2-stage SSP Runge-Kutta, local time stepping (steady) or a global dt (unsteady).
// Mirrors tools/t4/euler_ref.py line by line; cases.js documents layouts and boundary types.
//
// Per iteration the host records: k_dt, k_flux_i, k_flux_j, k_update1, k_flux_i, k_flux_j,
// k_update2 (each dispatch is its own WebGPU synchronisation scope), plus k_reduce when it wants
// the residual. Buffers: U, U0 (vec4 per cell), Fi/Fj (S-weighted face fluxes), geometry.

struct Params {
  ni : u32, nj : u32, axi : u32, use_global_dt : u32,
  gamma : f32, cfl : f32, dt_global : f32, ncell : u32,
  bc_type : vec4<u32>,         // imin, imax, jmin, jmax
  bc_imin : vec4<f32>, bc_imax : vec4<f32>, bc_jmin : vec4<f32>, bc_jmax : vec4<f32>,
};

const BC_EXTRAP : u32 = 0u;
const BC_WALL : u32 = 1u;
const BC_FIXED : u32 = 2u;
const BC_STAG : u32 = 3u;
const BC_BACKPRESS : u32 = 4u;
const WG : u32 = 64u;

@group(0) @binding(0) var<uniform> P : Params;
@group(0) @binding(1) var<storage, read_write> U : array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> U0 : array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> Fi : array<vec4<f32>>;   // (ni+1)*nj, index j*(ni+1)+i
@group(0) @binding(4) var<storage, read_write> Fj : array<vec4<f32>>;   // ni*(nj+1), index j*ni+i
@group(0) @binding(5) var<storage, read> cellGeo : array<vec2<f32>>;    // V, srcA
@group(0) @binding(6) var<storage, read> faceI : array<vec4<f32>>;      // nx, ny, S, 0
@group(0) @binding(7) var<storage, read> faceJ : array<vec4<f32>>;
@group(0) @binding(8) var<storage, read_write> DT : array<f32>;
@group(0) @binding(9) var<storage, read_write> RES : array<f32>;
@group(0) @binding(10) var<storage, read_write> PART : array<f32>;

fn prim(q : vec4<f32>) -> vec4<f32> {
  let rho = q.x;
  let u = q.y / rho;
  let v = q.z / rho;
  let p = (P.gamma - 1.0) * (q.w - 0.5 * rho * (u * u + v * v));
  return vec4<f32>(rho, u, v, p);
}

fn reflect_w(w : vec4<f32>, n : vec2<f32>) -> vec4<f32> {
  let vn = w.y * n.x + w.z * n.y;
  return vec4<f32>(w.x, w.y - 2.0 * vn * n.x, w.z - 2.0 * vn * n.y, w.w);
}

// Ghost state for one side. w0: interior cell next to the boundary, w1: the next one in (only
// used by WALL, which mirrors it into the second ghost layer), n: boundary face unit normal,
// layer: 0 next to the boundary, 1 the outer ghost.
fn ghost(t : u32, prm : vec4<f32>, w0 : vec4<f32>, w1 : vec4<f32>, n : vec2<f32>, layer : u32) -> vec4<f32> {
  let g = P.gamma;
  if (t == BC_WALL) {
    if (layer == 0u) { return reflect_w(w0, n); }
    return reflect_w(w1, n);
  }
  if (t == BC_FIXED) { return prm; }
  if (t == BC_STAG) {
    // Characteristic subsonic inflow (Blazek 2015, sec. 8.5): total enthalpy, entropy and flow
    // direction fixed; the outgoing invariant R- = u_n - 2c/(g-1) comes from the interior.
    let p0 = prm.x;
    let rho0 = prm.y;
    let c0sq = g * p0 / rho0;
    let dn = prm.z * n.x + prm.w * n.y;
    let rm = (w0.y * n.x + w0.z * n.y) - 2.0 * sqrt(g * w0.w / w0.x) / (g - 1.0);
    let qa = 1.0 + 2.0 / ((g - 1.0) * dn * dn);
    let qb = 2.0 * rm / (dn * dn);
    let qc = (g - 1.0) * rm * rm / (2.0 * dn * dn) - c0sq;
    let cb = min((-qb + sqrt(max(qb * qb - 4.0 * qa * qc, 0.0))) / (2.0 * qa), sqrt(c0sq));
    let q = max((rm + 2.0 * cb / (g - 1.0)) / dn, 0.0);
    let pb = p0 * pow(cb * cb / c0sq, g / (g - 1.0));
    let rb = g * pb / (cb * cb);
    return vec4<f32>(rb, q * prm.z, q * prm.w, pb);
  }
  if (t == BC_BACKPRESS) {
    let c = sqrt(g * w0.w / w0.x);
    let mn = (w0.y * n.x + w0.z * n.y) / c;
    if (mn >= 1.0) { return w0; }
    return vec4<f32>(w0.x, w0.y, w0.z, prm.x);
  }
  return w0; // BC_EXTRAP
}

fn cellW(i : u32, j : u32) -> vec4<f32> { return prim(U[j * P.ni + i]); }

// Primitive state of cell index k (may be -2..n+1) along i in row j.
fn wAlongI(k : i32, j : u32) -> vec4<f32> {
  let ni = i32(P.ni);
  if (k >= 0 && k < ni) { return cellW(u32(k), j); }
  if (k < 0) {
    let f = faceI[j * (P.ni + 1u)];
    let w0 = cellW(0u, j);
    let w1 = cellW(min(1u, P.ni - 1u), j);
    return ghost(P.bc_type.x, P.bc_imin, w0, w1, f.xy, u32(-k - 1));
  }
  let f = faceI[j * (P.ni + 1u) + P.ni];
  let w0 = cellW(P.ni - 1u, j);
  let w1 = cellW(max(P.ni, 2u) - 2u, j);
  return ghost(P.bc_type.y, P.bc_imax, w0, w1, f.xy, u32(k - ni));
}

fn wAlongJ(i : u32, k : i32) -> vec4<f32> {
  let nj = i32(P.nj);
  if (k >= 0 && k < nj) { return cellW(i, u32(k)); }
  if (k < 0) {
    let f = faceJ[i];
    let w0 = cellW(i, 0u);
    let w1 = cellW(i, min(1u, P.nj - 1u));
    return ghost(P.bc_type.z, P.bc_jmin, w0, w1, f.xy, u32(-k - 1));
  }
  let f = faceJ[P.nj * P.ni + i];
  let w0 = cellW(i, P.nj - 1u);
  let w1 = cellW(i, max(P.nj, 2u) - 2u);
  return ghost(P.bc_type.w, P.bc_jmax, w0, w1, f.xy, u32(k - nj));
}

fn minmod4(a : vec4<f32>, b : vec4<f32>) -> vec4<f32> {
  return select(vec4<f32>(0.0), sign(a) * min(abs(a), abs(b)), a * b > vec4<f32>(0.0));
}

fn hllc(WL : vec4<f32>, WR : vec4<f32>, n : vec2<f32>) -> vec4<f32> {
  let g = P.gamma;
  let rL = WL.x; let uL = WL.y; let vL = WL.z; let pL = WL.w;
  let rR = WR.x; let uR = WR.y; let vR = WR.z; let pR = WR.w;
  let unL = uL * n.x + vL * n.y;
  let utL = -uL * n.y + vL * n.x;
  let unR = uR * n.x + vR * n.y;
  let utR = -uR * n.y + vR * n.x;
  let cL = sqrt(g * pL / rL);
  let cR = sqrt(g * pR / rR);
  let EL = pL / (g - 1.0) + 0.5 * rL * (uL * uL + vL * vL);
  let ER = pR / (g - 1.0) + 0.5 * rR * (uR * uR + vR * vR);
  let SL = min(unL - cL, unR - cR);
  let SR = max(unL + cL, unR + cR);
  let SM = (pR - pL + rL * unL * (SL - unL) - rR * unR * (SR - unR)) / (rL * (SL - unL) - rR * (SR - unR));
  var Fn : vec4<f32>;
  if (SL >= 0.0) {
    Fn = vec4<f32>(rL * unL, rL * unL * unL + pL, rL * unL * utL, unL * (EL + pL));
  } else if (SR <= 0.0) {
    Fn = vec4<f32>(rR * unR, rR * unR * unR + pR, rR * unR * utR, unR * (ER + pR));
  } else if (SM >= 0.0) {
    let FL = vec4<f32>(rL * unL, rL * unL * unL + pL, rL * unL * utL, unL * (EL + pL));
    let UL = vec4<f32>(rL, rL * unL, rL * utL, EL);
    let f = rL * (SL - unL) / (SL - SM);
    let Us = vec4<f32>(f, f * SM, f * utL, f * (EL / rL + (SM - unL) * (SM + pL / (rL * (SL - unL)))));
    Fn = FL + SL * (Us - UL);
  } else {
    let FR = vec4<f32>(rR * unR, rR * unR * unR + pR, rR * unR * utR, unR * (ER + pR));
    let UR = vec4<f32>(rR, rR * unR, rR * utR, ER);
    let f = rR * (SR - unR) / (SR - SM);
    let Us = vec4<f32>(f, f * SM, f * utR, f * (ER / rR + (SM - unR) * (SM + pR / (rR * (SR - unR)))));
    Fn = FR + SR * (Us - UR);
  }
  return vec4<f32>(Fn.x, Fn.y * n.x - Fn.z * n.y, Fn.y * n.y + Fn.z * n.x, Fn.w);
}

// Face between cells m1 (left) and p0 (right); m2 and p1 are the next cells out.
fn faceFlux(Wm2 : vec4<f32>, Wm1 : vec4<f32>, Wp0 : vec4<f32>, Wp1 : vec4<f32>, f : vec4<f32>) -> vec4<f32> {
  var WL = Wm1 + 0.5 * minmod4(Wm1 - Wm2, Wp0 - Wm1);
  var WR = Wp0 - 0.5 * minmod4(Wp0 - Wm1, Wp1 - Wp0);
  if (WL.x <= 0.0 || WL.w <= 0.0 || WR.x <= 0.0 || WR.w <= 0.0) {
    WL = Wm1;
    WR = Wp0;
  }
  return hllc(WL, WR, f.xy) * f.z;
}

@compute @workgroup_size(WG)
fn k_flux_i(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  let nfi = P.ni + 1u;
  if (id >= nfi * P.nj) { return; }
  let i = i32(id % nfi);
  let j = id / nfi;
  Fi[id] = faceFlux(wAlongI(i - 2, j), wAlongI(i - 1, j), wAlongI(i, j), wAlongI(i + 1, j), faceI[id]);
}

@compute @workgroup_size(WG)
fn k_flux_j(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ni * (P.nj + 1u)) { return; }
  let i = id % P.ni;
  let j = i32(id / P.ni);
  Fj[id] = faceFlux(wAlongJ(i, j - 2), wAlongJ(i, j - 1), wAlongJ(i, j), wAlongJ(i, j + 1), faceJ[id]);
}

fn lam(w : vec4<f32>, c : f32, f : vec4<f32>) -> f32 {
  return (abs(w.y * f.x + w.z * f.y) + c) * f.z;
}

@compute @workgroup_size(WG)
fn k_dt(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ncell) { return; }
  if (P.use_global_dt == 1u) { DT[id] = P.dt_global; return; }
  let i = id % P.ni;
  let j = id / P.ni;
  let w = prim(U[id]);
  let c = sqrt(P.gamma * w.w / w.x);
  let fi = j * (P.ni + 1u) + i;
  let s = lam(w, c, faceI[fi]) + lam(w, c, faceI[fi + 1u]) + lam(w, c, faceJ[id]) + lam(w, c, faceJ[id + P.ni]);
  DT[id] = P.cfl * cellGeo[id].x / (0.5 * s);
}

fn residual(id : u32, q : vec4<f32>) -> vec4<f32> {
  let i = id % P.ni;
  let j = id / P.ni;
  let fi = j * (P.ni + 1u) + i;
  var R = Fi[fi + 1u] - Fi[fi] + Fj[id + P.ni] - Fj[id];
  if (P.axi == 1u) {
    R.z = R.z - prim(q).w * cellGeo[id].y;
  }
  return R;
}

@compute @workgroup_size(WG)
fn k_update1(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ncell) { return; }
  let q = U[id];
  let R = residual(id, q);
  let V = cellGeo[id].x;
  U0[id] = q;
  U[id] = q - (DT[id] / V) * R;
  let r = R.x / V;
  RES[id] = r * r;
}

@compute @workgroup_size(WG)
fn k_update2(@builtin(global_invocation_id) gid : vec3<u32>) {
  let id = gid.x;
  if (id >= P.ncell) { return; }
  let q = U[id];
  let R = residual(id, q);
  let V = cellGeo[id].x;
  U[id] = 0.5 * U0[id] + 0.5 * (q - (DT[id] / V) * R);
}

var<workgroup> partialSum : array<f32, 256>;

@compute @workgroup_size(256)
fn k_reduce(@builtin(global_invocation_id) gid : vec3<u32>, @builtin(local_invocation_id) lid : vec3<u32>,
            @builtin(workgroup_id) wid : vec3<u32>) {
  var s = 0.0;
  if (gid.x < P.ncell) { s = RES[gid.x]; }
  partialSum[lid.x] = s;
  workgroupBarrier();
  var stride = 128u;
  loop {
    if (stride == 0u) { break; }
    if (lid.x < stride) { partialSum[lid.x] = partialSum[lid.x] + partialSum[lid.x + stride]; }
    workgroupBarrier();
    stride = stride / 2u;
  }
  if (lid.x == 0u) { PART[wid.x] = partialSum[0]; }
}
