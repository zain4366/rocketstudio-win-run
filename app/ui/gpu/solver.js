// T4 CFD spike: WebGPU host for euler2d.wgsl. One EulerSolver per case run.
// Records whole iterations into one compute pass (7 dispatches each), submits in blocks sized to
// stay well under the Windows GPU watchdog (TDR, 2 s), and reads the residual every `monitor`
// iterations through a small partial-sum buffer.

import { geometry } from './cases.js';

const WG = 64;
const WG_REDUCE = 256;

export class EulerSolver {
  constructor(device, wgsl) {
    this.device = device;
    this.module = device.createShaderModule({ code: wgsl });
    this.pipes = {};
    for (const ep of ['k_dt', 'k_flux_i', 'k_flux_j', 'k_update1', 'k_update2', 'k_reduce']) {
      this.pipes[ep] = device.createComputePipeline({ layout: 'auto', compute: { module: this.module, entryPoint: ep } });
    }
    this.buffers = [];
  }

  async compileInfo() {
    const info = await this.module.getCompilationInfo();
    return info.messages.map((m) => `${m.type} ${m.lineNum}:${m.linePos} ${m.message}`);
  }

  buf(size, usage, data) {
    const b = this.device.createBuffer({ size: Math.max(16, Math.ceil(size / 16) * 16), usage, mappedAtCreation: !!data });
    if (data) { new data.constructor(b.getMappedRange()).set(data); b.unmap(); }
    this.buffers.push(b);
    return b;
  }

  setup(cs) {
    const dev = this.device, S = GPUBufferUsage.STORAGE, CS = GPUBufferUsage.COPY_SRC, CD = GPUBufferUsage.COPY_DST;
    const { ni, nj } = cs.grid;
    this.cs = cs; this.ni = ni; this.nj = nj; this.ncell = ni * nj;
    const geo = geometry(cs);
    const f32 = (a) => Float32Array.from(a);
    const pad4 = (a3, n) => { const o = new Float32Array(4 * n); for (let k = 0; k < n; k++) { o[4 * k] = a3[3 * k]; o[4 * k + 1] = a3[3 * k + 1]; o[4 * k + 2] = a3[3 * k + 2]; } return o; };
    const nfi = (ni + 1) * nj, nfj = ni * (nj + 1);
    // uniform Params (layout in euler2d.wgsl): 8 scalars, vec4<u32>, 4 x vec4<f32>
    const pb = new ArrayBuffer(112), pu = new Uint32Array(pb), pf = new Float32Array(pb);
    pu[0] = ni; pu[1] = nj; pu[2] = cs.mode === 'axi' ? 1 : 0; pu[3] = cs.steady ? 0 : 1;
    pf[4] = cs.gamma; pf[5] = cs.cfl; pf[6] = cs.dtGlobal ?? 0; pu[7] = this.ncell;
    const sides = ['imin', 'imax', 'jmin', 'jmax'];
    sides.forEach((s, k) => {
      pu[8 + k] = cs.bc[s].type;
      const p = cs.bc[s].p ?? [0, 0, 0, 0];
      for (let q = 0; q < 4; q++) pf[12 + 4 * k + q] = p[q];
    });
    this.params = this.buf(112, GPUBufferUsage.UNIFORM | CD, new Uint32Array(pb));
    this.U = this.buf(16 * this.ncell, S | CS | CD, f32(cs.U0));
    this.U0 = this.buf(16 * this.ncell, S);
    this.Fi = this.buf(16 * nfi, S | CS);
    this.Fj = this.buf(16 * nfj, S);
    this.cellGeo = this.buf(8 * this.ncell, S, f32(geo.cell));
    this.faceI = this.buf(16 * nfi, S, pad4(geo.faceI, nfi));
    this.faceJ = this.buf(16 * nfj, S, pad4(geo.faceJ, nfj));
    this.DT = this.buf(4 * this.ncell, S);
    this.RES = this.buf(4 * this.ncell, S);
    this.nPart = Math.ceil(this.ncell / WG_REDUCE);
    this.PART = this.buf(4 * this.nPart, S | CS);
    this.partRead = this.buf(4 * this.nPart, GPUBufferUsage.MAP_READ | CD);
    this.memBytes = this.buffers.reduce((a, b) => a + b.size, 0) - this.partRead.size; // GPU-side buffers only
    const all = { 0: this.params, 1: this.U, 2: this.U0, 3: this.Fi, 4: this.Fj, 5: this.cellGeo, 6: this.faceI,
                  7: this.faceJ, 8: this.DT, 9: this.RES, 10: this.PART };
    const used = { k_dt: [0, 1, 5, 6, 7, 8], k_flux_i: [0, 1, 3, 6], k_flux_j: [0, 1, 4, 7],
                   k_update1: [0, 1, 2, 3, 4, 5, 8, 9], k_update2: [0, 1, 2, 3, 4, 5, 8], k_reduce: [0, 9, 10] };
    this.bg = {};
    for (const [ep, ids] of Object.entries(used)) {
      this.bg[ep] = dev.createBindGroup({ layout: this.pipes[ep].getBindGroupLayout(0),
        entries: ids.map((b) => ({ binding: b, resource: { buffer: all[b] } })) });
    }
    this.groups = { cell: Math.ceil(this.ncell / WG), fi: Math.ceil(nfi / WG), fj: Math.ceil(nfj / WG) };
    this.iter = 0;
  }

  encodeIters(enc, n, reduce) {
    const pass = enc.beginComputePass();
    const d = (ep, g) => { pass.setPipeline(this.pipes[ep]); pass.setBindGroup(0, this.bg[ep]); pass.dispatchWorkgroups(g); };
    const { cell, fi, fj } = this.groups;
    for (let k = 0; k < n; k++) {
      d('k_dt', cell);
      d('k_flux_i', fi); d('k_flux_j', fj); d('k_update1', cell);
      d('k_flux_i', fi); d('k_flux_j', fj); d('k_update2', cell);
    }
    if (reduce) d('k_reduce', this.nPart);
    pass.end();
  }

  // Run n iterations; if withResidual, return the RMS density residual of the last iteration.
  async run(n, withResidual) {
    const enc = this.device.createCommandEncoder();
    this.encodeIters(enc, n, withResidual);
    if (withResidual) enc.copyBufferToBuffer(this.PART, 0, this.partRead, 0, 4 * this.nPart);
    this.device.queue.submit([enc.finish()]);
    this.iter += n;
    if (!withResidual) { await this.device.queue.onSubmittedWorkDone(); return null; }
    await this.partRead.mapAsync(GPUMapMode.READ);
    const a = new Float32Array(this.partRead.getMappedRange());
    let s = 0;
    for (let k = 0; k < this.nPart; k++) s += a[k];
    this.partRead.unmap();
    return Math.sqrt(s / this.ncell);
  }

  async read(buffer, bytes) {
    const st = this.device.createBuffer({ size: bytes, usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST });
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(buffer, 0, st, 0, bytes);
    this.device.queue.submit([enc.finish()]);
    await st.mapAsync(GPUMapMode.READ);
    const out = new Float32Array(st.getMappedRange()).slice();
    st.unmap(); st.destroy();
    return out;
  }

  async readU() { return this.read(this.U, 16 * this.ncell); }

  // S-weighted fluxes on the first and last i-face of every row (from the last flux evaluation).
  async readFiColumns() {
    const all = await this.read(this.Fi, 16 * (this.ni + 1) * this.nj);
    const fin = [], fout = [];
    for (let j = 0; j < this.nj; j++) {
      const a = 4 * (j * (this.ni + 1)), b = 4 * (j * (this.ni + 1) + this.ni);
      for (let q = 0; q < 4; q++) { fin.push(all[a + q]); fout.push(all[b + q]); }
    }
    return { fin, fout };
  }

  destroy() { for (const b of this.buffers) b.destroy(); this.buffers = []; }
}

// Drive one case to completion. Steady: until the density residual has dropped `orders` below its
// largest value in the first 5 iterations ('converged'), or it stops falling ('stalled': no 10 %
// improvement for max(5000, min(half the iterations so far, 20000)); f32 round-off sets a floor),
// or maxIters. ms/iteration = wall time per iteration after iteration 500 (residual reads included).
// Unsteady: exactly cs.steps iterations. Block size adapts so one submission takes ~targetMs.
// hist entries: [iteration, residual, ms since start].
export async function solveCase(solver, cs, opt = {}) {
  const maxIters = opt.maxIters ?? 50000, orders = opt.orders ?? 4, monitor = opt.monitor ?? 100;
  const targetMs = opt.targetMs ?? 150, log = opt.log ?? (() => {});
  const hist = [];
  const t0 = performance.now();
  let rmax = 0, block = 5, status = 'max_iters';
  if (!cs.steady) {
    let left = cs.steps;
    while (left > 0) { const n = Math.min(left, 20); await solver.run(n, false); left -= n; }
    const ms = performance.now() - t0;
    return { iters: cs.steps, totalMs: ms, hist, rmax: null, status: 'done', msPerIter: ms / cs.steps };
  }
  for (let k = 0; k < 5; k++) { // first 5 iterations one by one: normalisation of the residual
    const r = await solver.run(1, true);
    if (!Number.isFinite(r)) return { iters: solver.iter, totalMs: performance.now() - t0, hist, rmax, status: 'diverged' };
    rmax = Math.max(rmax, r);
  }
  hist.push([solver.iter, rmax, performance.now() - t0]);
  let rMark = rmax, itMark = solver.iter, tMark = performance.now() - t0, rmin = rmax;
  outer: while (solver.iter < maxIters) {
    const nextMon = Math.min(maxIters, (Math.floor(solver.iter / monitor) + 1) * monitor);
    while (solver.iter < nextMon) {
      const n = Math.min(block, nextMon - solver.iter);
      const last = solver.iter + n >= nextMon;
      const tb = performance.now();
      const r = await solver.run(n, last);
      const dt = performance.now() - tb;
      if (!last) {
        block = Math.max(1, Math.min(monitor, Math.round(block * Math.min(2, targetMs / Math.max(dt, 1)))));
        continue;
      }
      const tNow = performance.now() - t0;
      hist.push([solver.iter, r, tNow]);
      if (!Number.isFinite(r)) { status = 'diverged'; break outer; }
      rmin = Math.min(rmin, r);
      if (r < 0.9 * rMark) { rMark = r; itMark = solver.iter; tMark = tNow; }
      if (r <= rmax * Math.pow(10, -orders)) { status = 'converged'; itMark = solver.iter; tMark = tNow; break outer; }
      if (solver.iter - itMark >= Math.max(5000, Math.min(0.5 * itMark, 20000))) { status = 'stalled'; break outer; }
      if (solver.iter % 2000 === 0) log(`${cs.name} it ${solver.iter} res ${(r / rmax).toExponential(2)} block ${block}`);
    }
  }
  // throughput after warm-up (pipeline creation, GPU clocks): first history point at >= 500 iterations
  const a = hist.find((e) => e[0] >= 500), b = hist[hist.length - 1];
  const msPerIter = a && b[0] > a[0] ? (b[2] - a[2]) / (b[0] - a[0]) : null;
  return { iters: solver.iter, totalMs: performance.now() - t0, hist, rmax, rmin, status,
           itFloor: itMark, msFloor: tMark, msPerIter };
}
