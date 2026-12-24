// T4 CFD spike: test cases, body-fitted structured grids, boundary conditions and initial states.
// Pure JavaScript (no DOM, no WebGPU) so the same file runs in the WebView2 page and in Node
// (tools/t4/export_case.mjs exports cases to the NumPy reference solver).
//
// Grid layout: nodes (ni+1) x (nj+1), node n = j*(ni+1) + i; cells ni x nj, cell c = j*ni + i.
// i runs downstream (x), j runs from the wall/axis/symmetry line (jmin) to the outer wall (jmax).
// Axisymmetric cases use y = r >= 0 with the axis at jmin.
//
// Boundary condition types (one per side). Params are a vec4 for the GPU.
//   EXTRAP      zero gradient (supersonic outflow, transmissive)
//   WALL        slip wall / symmetry plane / axis: mirror state, normal velocity reflected
//   FIXED       fixed state [rho, u, v, p] (supersonic inflow, far field)
//   STAG        subsonic inflow: stagnation state [p0, rho0, dirx, diry], characteristic (R- from inside)
//   BACKPRESS   subsonic outflow at static pressure [p_b, 0, 0, 0] (extrapolated if supersonic)

export const BC = { EXTRAP: 0, WALL: 1, FIXED: 2, STAG: 3, BACKPRESS: 4 };

// ---------------------------------------------------------------- gas dynamics helpers (1-D)

export function areaRatio(M, g) {
  const t = (2 / (g + 1)) * (1 + 0.5 * (g - 1) * M * M);
  return Math.pow(t, (g + 1) / (2 * (g - 1))) / M;
}

// Mach number for A/A* (bisection on a monotone branch; robust and exact to 1e-14).
export function machFromArea(ar, g, supersonic) {
  if (ar <= 1) return 1;
  let lo = supersonic ? 1 : 1e-9, hi = supersonic ? 50 : 1;
  for (let k = 0; k < 200; k++) {
    const mid = 0.5 * (lo + hi);
    const f = areaRatio(mid, g) - ar;
    // subsonic branch: A/A* falls with M; supersonic branch: rises with M
    if ((f > 0) === supersonic) hi = mid; else lo = mid;
  }
  return 0.5 * (lo + hi);
}

function isentropicState(M, p0, rho0, g) {
  const t = 1 + 0.5 * (g - 1) * M * M;
  const p = p0 * Math.pow(t, -g / (g - 1));
  const rho = rho0 * Math.pow(t, -1 / (g - 1));
  const q = M * Math.sqrt(g * p / rho);
  return { rho, p, q };
}

// Back pressure that puts a normal shock at area ratio As (quasi-1D, inviscid).
export function backPressureForShock(As, Ae, g, p0) {
  const M1 = machFromArea(As, g, true);
  const m2 = (1 + 0.5 * (g - 1) * M1 * M1) / (g * M1 * M1 - 0.5 * (g - 1));
  const M2 = Math.sqrt(m2);
  const r1 = ((g + 1) * M1 * M1) / ((g - 1) * M1 * M1 + 2);
  const r2 = (g + 1) / (2 * g * M1 * M1 - (g - 1));
  const p02p01 = Math.pow(r1, g / (g - 1)) * Math.pow(r2, 1 / (g - 1));
  const Astar2 = 1 / p02p01; // A*_2 / A*_1
  const Me = machFromArea(Ae / Astar2, g, false);
  return { pb: p0 * p02p01 * Math.pow(1 + 0.5 * (g - 1) * Me * Me, -g / (g - 1)), M1, M2, p02p01, Me };
}

// ---------------------------------------------------------------- grid helpers

function newGrid(ni, nj) {
  return { ni, nj, x: new Float64Array((ni + 1) * (nj + 1)), y: new Float64Array((ni + 1) * (nj + 1)) };
}

function prim2cons(rho, u, v, p, g) {
  return [rho, rho * u, rho * v, p / (g - 1) + 0.5 * rho * (u * u + v * v)];
}

// Cell centre of cell (i, j) as the mean of its 4 nodes (initialisation only).
function cellCentre(G, i, j) {
  const n = (ii, jj) => jj * (G.ni + 1) + ii;
  const ids = [n(i, j), n(i + 1, j), n(i + 1, j + 1), n(i, j + 1)];
  let x = 0, y = 0;
  for (const k of ids) { x += G.x[k]; y += G.y[k]; }
  return [x / 4, y / 4];
}

// ---------------------------------------------------------------- cases

// Sod shock tube (Sod 1978): x in [0,1], diaphragm at 0.5, gamma 1.4, t_end 0.2.
function sod(opt) {
  const ni = opt.ni ?? 400, nj = opt.nj ?? 2, g = 1.4;
  const G = newGrid(ni, nj);
  const dx = 1 / ni;
  for (let j = 0; j <= nj; j++) for (let i = 0; i <= ni; i++) {
    G.x[j * (ni + 1) + i] = i * dx; G.y[j * (ni + 1) + i] = j * dx;
  }
  const U = new Float64Array(ni * nj * 4);
  for (let j = 0; j < nj; j++) for (let i = 0; i < ni; i++) {
    const xc = (i + 0.5) * dx;
    const s = xc < 0.5 ? prim2cons(1, 0, 0, 1, g) : prim2cons(0.125, 0, 0, 0.1, g);
    U.set(s, 4 * (j * ni + i));
  }
  const smax = 2.0; // bound on |u| + c over the exact solution (max is 1.925)
  const cfl = 0.5, tEnd = 0.2;
  const steps = Math.ceil(tEnd / (cfl * dx / smax));
  return {
    name: 'sod', mode: 'planar', gamma: g, grid: G, U0: U, steady: false,
    dtGlobal: tEnd / steps, steps, tEnd, cfl,
    bc: { imin: { type: BC.EXTRAP }, imax: { type: BC.EXTRAP }, jmin: { type: BC.WALL }, jmax: { type: BC.WALL } },
    meta: { x0: 0.5, left: [1, 0, 0, 1], right: [0.125, 0, 0, 0.1], dx },
  };
}

// Quasi-1D convergent-divergent nozzle as a planar half-duct: h(x) = 1 + a x^2, x in [x0, x1].
// Symmetry plane at jmin, slip wall at jmax. Throat half-height 1 at x = 0.
function nozzleQ1d(opt, shock) {
  const ni = opt.ni ?? 480, nj = opt.nj ?? 48, g = 1.4;
  const a = 0.004, x0 = -8, x1 = 16;
  const h = (x) => 1 + a * x * x, dh = (x) => 2 * a * x;
  const G = newGrid(ni, nj);
  for (let i = 0; i <= ni; i++) {
    const x = x0 + (x1 - x0) * i / ni;
    for (let j = 0; j <= nj; j++) { const k = j * (ni + 1) + i; G.x[k] = x; G.y[k] = h(x) * j / nj; }
  }
  const p0 = 1, rho0 = 1, Ae = h(x1);
  const U = new Float64Array(ni * nj * 4);
  for (let j = 0; j < nj; j++) for (let i = 0; i < ni; i++) {
    const [xc, yc] = cellCentre(G, i, j);
    // shock case: subsonic branch everywhere, so the exit starts subsonic and the back pressure
    // acts from the first iteration (a supersonic exit would only extrapolate)
    const M = machFromArea(h(xc), g, !shock && xc > 0);
    const s = isentropicState(M, p0, rho0, g);
    const ang = Math.atan((yc / h(xc)) * dh(xc));
    U.set(prim2cons(s.rho, s.q * Math.cos(ang), s.q * Math.sin(ang), s.p, g), 4 * (j * ni + i));
  }
  const bc = { imin: { type: BC.STAG, p: [p0, rho0, 1, 0] }, imax: { type: BC.EXTRAP },
               jmin: { type: BC.WALL }, jmax: { type: BC.WALL } };
  const meta = { a, x0, x1, Ae, Astar: 1, p0, rho0, dx: (x1 - x0) / ni, l_div: x1 };
  if (shock) {
    const As = 1.5;
    const bp = backPressureForShock(As, Ae, g, p0);
    bc.imax = { type: BC.BACKPRESS, p: [bp.pb, 0, 0, 0] };
    Object.assign(meta, { As, xs_ref: Math.sqrt((As - 1) / a), pb: bp.pb, M1: bp.M1 });
  }
  return { name: shock ? 'nozzle_shock' : 'nozzle_q1d', mode: 'planar', gamma: g, grid: G, U0: U,
           steady: true, cfl: 0.5, bc, meta };
}

// Supersonic flow over a wedge (planar): flat wall for x < 0, ramp at theta for x >= 0.
function wedge(opt) {
  const ni = opt.ni ?? 240, nj = opt.nj ?? 120, g = 1.4, M = 2.5, theta = 15 * Math.PI / 180;
  const x0 = -0.5, x1 = 1.5, ytop = 1.6;
  const G = newGrid(ni, nj);
  for (let i = 0; i <= ni; i++) {
    const x = x0 + (x1 - x0) * i / ni;
    const yw = x > 0 ? x * Math.tan(theta) : 0;
    for (let j = 0; j <= nj; j++) { const k = j * (ni + 1) + i; G.x[k] = x; G.y[k] = yw + (ytop - yw) * j / nj; }
  }
  const rho = 1, p = 1 / g, u = M; // c = 1
  const U = new Float64Array(ni * nj * 4);
  const s = prim2cons(rho, u, 0, p, g);
  for (let c = 0; c < ni * nj; c++) U.set(s, 4 * c);
  return { name: 'wedge', mode: 'planar', gamma: g, grid: G, U0: U, steady: true, cfl: 0.5,
           bc: { imin: { type: BC.FIXED, p: [rho, u, 0, p] }, imax: { type: BC.EXTRAP },
                 jmin: { type: BC.WALL }, jmax: { type: BC.FIXED, p: [rho, u, 0, p] } },
           meta: { M, theta_deg: 15, x0, x1, ytop, p1: p, dx: (x1 - x0) / ni } };
}

// 15 deg conical nozzle, axisymmetric. Wall contour: cylinder, 30 deg cone, throat arcs
// (upstream radius 1.5 r_t, downstream 1.0 r_t), 15 deg cone to eps = 10.
// i-lines are straight (vertical) up to the throat and blend into circular arcs centred on the
// cone apex downstream, so the exit line is a spherical cap (needed for the lambda check).
export function conicalContour(opt = {}) {
  const rt = 1, rin = 2, eps = opt.eps ?? 10, ac = 30 * Math.PI / 180, ad = 15 * Math.PI / 180;
  const Ru = 1.5 * rt, Rd = 1.0 * rt, Lcyl = 1.0;
  const re = rt * Math.sqrt(eps);
  // upstream arc centre (0, rt+Ru); tangency with the 30 deg cone
  const xu = -Ru * Math.sin(ac), ru = rt + Ru * (1 - Math.cos(ac));
  const xcone0 = xu - (rin - ru) / Math.tan(ac); // start of the convergent cone (r = rin)
  const xin = xcone0 - Lcyl;
  const xd = Rd * Math.sin(ad), rd = rt + Rd * (1 - Math.cos(ad));
  const xe = xd + (re - rd) / Math.tan(ad);
  const xapex = xd - rd / Math.tan(ad);
  const r = (x) => {
    if (x <= xcone0) return rin;
    if (x <= xu) return rin - (x - xcone0) * Math.tan(ac);
    if (x <= 0) return rt + Ru - Math.sqrt(Math.max(0, Ru * Ru - x * x));
    if (x <= xd) return rt + Rd - Math.sqrt(Math.max(0, Rd * Rd - x * x));
    return rd + (x - xd) * Math.tan(ad);
  };
  const dr = (x) => {
    if (x <= xcone0) return 0;
    if (x <= xu) return -Math.tan(ac);
    if (x <= 0) return x / Math.sqrt(Math.max(1e-300, Ru * Ru - x * x));
    if (x <= xd) return x / Math.sqrt(Math.max(1e-300, Rd * Rd - x * x));
    return Math.tan(ad);
  };
  return { rt, rin, eps, re, ac, ad, Ru, Rd, xin, xcone0, xu, xd, xe, xapex, r, dr };
}

function conical(opt) {
  const ni = opt.ni ?? 320, nj = opt.nj ?? 80, g = 1.2;
  const C = conicalContour(opt);
  const G = newGrid(ni, nj);
  const xb0 = 0, xb1 = 2.0; // blend straight -> apex-centred arcs between these wall stations
  for (let i = 0; i <= ni; i++) {
    const xw = C.xin + (C.xe - C.xin) * i / ni, rw = C.r(xw);
    let w = Math.min(1, Math.max(0, (xw - xb0) / (xb1 - xb0)));
    w = w * w * (3 - 2 * w);
    const R = Math.hypot(xw - C.xapex, rw), phiw = Math.atan2(rw, xw - C.xapex);
    for (let j = 0; j <= nj; j++) {
      const s = j / nj, k = j * (ni + 1) + i;
      const xs = xw, ys = s * rw;
      const xa = C.xapex + R * Math.cos(s * phiw), ya = R * Math.sin(s * phiw);
      G.x[k] = (1 - w) * xs + w * xa; G.y[k] = (1 - w) * ys + w * ya;
    }
    G.y[i] = 0; // axis exactly r = 0
  }
  const p0 = 1, rho0 = 1;
  const U = new Float64Array(ni * nj * 4);
  for (let j = 0; j < nj; j++) for (let i = 0; i < ni; i++) {
    const xw = C.xin + (C.xe - C.xin) * (i + 0.5) / ni, rw = C.r(xw);
    const M = machFromArea((rw / C.rt) ** 2, g, xw > 0);
    const s = isentropicState(M, p0, rho0, g);
    const ang = Math.atan(((j + 0.5) / nj) * C.dr(xw));
    U.set(prim2cons(s.rho, s.q * Math.cos(ang), s.q * Math.sin(ang), s.p, g), 4 * (j * ni + i));
  }
  return { name: 'conical15', mode: 'axi', gamma: g, grid: G, U0: U, steady: true, cfl: 0.5,
           bc: { imin: { type: BC.STAG, p: [p0, rho0, 1, 0] }, imax: { type: BC.EXTRAP },
                 jmin: { type: BC.WALL }, jmax: { type: BC.WALL } },
           meta: { p0, rho0, eps: C.eps, rt: C.rt, re: C.re, xapex: C.xapex, xe: C.xe, alpha_deg: 15,
                   preset: opt.preset ?? null } };
}

export const PRESETS = { '25k': [320, 80], '100k': [640, 160], '200k': [896, 224] };

export function buildCase(name, opt = {}) {
  switch (name) {
    case 'sod': return sod(opt);
    case 'nozzle_q1d': return nozzleQ1d(opt, false);
    case 'nozzle_shock': return nozzleQ1d(opt, true);
    case 'wedge': return wedge(opt);
    case 'conical15': {
      if (opt.preset) { const [ni, nj] = PRESETS[opt.preset]; return conical({ ...opt, ni, nj }); }
      return conical(opt);
    }
    default: throw new Error(`unknown case ${name}`);
  }
}

// ---------------------------------------------------------------- geometry (f64), shared with the GPU

// Returns per-cell [V, srcA] and per-face [nx, ny, S] arrays (Float64Array).
// Planar: V = A, S = length, srcA = 0. Axisymmetric (per radian): V = A * r_centroid,
// S = length * r_mid, srcA = A (radial momentum source p * A keeps a uniform pressure exact).
export function geometry(cs) {
  const { ni, nj, x, y } = cs.grid, axi = cs.mode === 'axi';
  const nd = (i, j) => j * (ni + 1) + i;
  const cell = new Float64Array(ni * nj * 2);
  for (let j = 0; j < nj; j++) for (let i = 0; i < ni; i++) {
    const px = [x[nd(i, j)], x[nd(i + 1, j)], x[nd(i + 1, j + 1)], x[nd(i, j + 1)]];
    const py = [y[nd(i, j)], y[nd(i + 1, j)], y[nd(i + 1, j + 1)], y[nd(i, j + 1)]];
    let A = 0, cy = 0;
    for (let k = 0; k < 4; k++) {
      const k1 = (k + 1) % 4, cr = px[k] * py[k1] - px[k1] * py[k];
      A += cr; cy += (py[k] + py[k1]) * cr;
    }
    A *= 0.5; cy /= 6 * A;
    if (!(A > 0)) throw new Error(`${cs.name}: cell (${i},${j}) has area ${A}`);
    const c = j * ni + i;
    cell[2 * c] = axi ? A * cy : A; cell[2 * c + 1] = axi ? A : 0;
  }
  const faceI = new Float64Array((ni + 1) * nj * 3), faceJ = new Float64Array(ni * (nj + 1) * 3);
  for (let j = 0; j < nj; j++) for (let i = 0; i <= ni; i++) {
    const a = nd(i, j), b = nd(i, j + 1), dx = x[b] - x[a], dy = y[b] - y[a], L = Math.hypot(dx, dy);
    const f = j * (ni + 1) + i;
    faceI[3 * f] = dy / L; faceI[3 * f + 1] = -dx / L; faceI[3 * f + 2] = L * (axi ? 0.5 * (y[a] + y[b]) : 1);
  }
  for (let j = 0; j <= nj; j++) for (let i = 0; i < ni; i++) {
    const a = nd(i, j), b = nd(i + 1, j), dx = x[b] - x[a], dy = y[b] - y[a], L = Math.hypot(dx, dy);
    const f = j * ni + i;
    faceJ[3 * f] = -dy / L; faceJ[3 * f + 1] = dx / L; faceJ[3 * f + 2] = L * (axi ? 0.5 * (y[a] + y[b]) : 1);
  }
  return { cell, faceI, faceJ };
}

// Analytic-case list run by the spike page, and the timing presets.
export const ANALYTIC_CASES = ['sod', 'nozzle_q1d', 'nozzle_shock', 'wedge'];

// Case as plain JSON for the NumPy reference solver (tools/t4/euler_ref.py): same grid, geometry,
// boundary conditions and initial state the GPU uses (f64 values).
export function exportCase(cs) {
  const geo = geometry(cs);
  const arr = (t) => Array.from(t);
  return {
    name: cs.name, mode: cs.mode, gamma: cs.gamma, ni: cs.grid.ni, nj: cs.grid.nj, steady: cs.steady,
    cfl: cs.cfl, dtGlobal: cs.dtGlobal ?? 0, steps: cs.steps ?? 0, bc: cs.bc, meta: cs.meta,
    x: arr(cs.grid.x), y: arr(cs.grid.y), U0: arr(cs.U0), cell: arr(geo.cell), faceI: arr(geo.faceI), faceJ: arr(geo.faceJ),
  };
}
