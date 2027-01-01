// The flow solver's host on WebGPU (T28, T29; CFD-01 to CFD-04; ADR-031, ADR-032): makes the arrays of a case, runs iterations, reads the residual, the fluxes at inlet and exit, and the field.
// The kernels are kernels.wgsl. No page in here: tools/t28/gpu.mjs runs the same file in Node.

const WG = 64;
export const KERNELS = ["k_dt", "k_flux_i", "k_flux_j", "k_update1", "k_update2", "k_sum", "k_min1", "k_min2", "k_gather"];
export const KERNELS_LAMINAR = ["k_dt", "kv_flux_i", "kv_flux_j", "k_hoop", "kv_update1", "kv_update2", "k_sum", "k_min1", "k_min2", "k_gather"];
export const KERNELS_TURBULENT = ["kt_dt", "kt_flux_i", "kt_flux_j", "kt_hoop", "kv_update1", "kv_update2", "k_turb_a", "k_turb_b", "k_turb_c", "k_sum", "k_gather"];
const USES = {
  k_dt: [0, 1, 5, 6, 7, 8], k_flux_i: [0, 1, 3, 6], k_flux_j: [0, 1, 4, 7], kv_flux_i: [0, 1, 3, 5, 6, 7, 10], kv_flux_j: [0, 1, 4, 5, 6, 7, 11], k_hoop: [0, 1, 5, 6, 7, 12],
  k_update1: [0, 1, 2, 3, 4, 5, 8, 13], k_update2: [0, 1, 2, 3, 4, 5, 8, 13], kv_update1: [0, 1, 2, 3, 4, 5, 8, 12, 13], kv_update2: [0, 1, 2, 3, 4, 5, 8, 12, 13],
  k_sum: [0, 8, 9], k_min1: [0, 8, 9], k_min2: [0, 9, 13], k_gather: [0, 1, 3, 14], k_calm: [0, 1, 5, 8, 15], k_scale: [0, 1, 5, 13, 15], k_gather_j: [0, 4, 14],
  kt_dt: [0, 1, 5, 6, 7, 8, 16], kt_flux_i: [0, 1, 3, 5, 6, 7, 10, 16], kt_flux_j: [0, 1, 4, 5, 6, 7, 11, 16], kt_hoop: [0, 1, 5, 6, 7, 12, 16],
  k_turb_a: [0, 1, 3, 4, 5, 16, 17, 18], k_turb_b: [0, 1, 5, 6, 7, 8, 16, 17], k_turb_c: [0, 16, 17],
};
const PARAMS = 720, SLOTS = 32;                       // bytes of Params in kernels.wgsl; boundaries of a case

/** A case or a field as one block of bytes: length of the head, the head as JSON, then 32-bit numbers. The engine writes and reads the same (cfd_host/case.py). */
export function unpack(buffer) {
  const n = new DataView(buffer).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, n)));
  const at = 4 + n + ((4 - (n % 4)) % 4), arrays = {};
  for (const [k, [first, count]] of Object.entries(head.arrays)) arrays[k] = new Float32Array(buffer, at + 4 * first, count);
  return { head, arrays };
}

export function pack(head, arrays) {
  let first = 0;
  const where = {};
  for (const [k, a] of Object.entries(arrays)) { where[k] = [first, a.length]; first += a.length; }
  const text = new TextEncoder().encode(JSON.stringify({ ...head, arrays: where }));
  const at = 4 + text.length + ((4 - (text.length % 4)) % 4), out = new ArrayBuffer(at + 4 * first);
  new DataView(out).setUint32(0, text.length, true);
  new Uint8Array(out, 4).set(text);
  for (const [k, a] of Object.entries(arrays)) new Float32Array(out, at + 4 * where[k][0], a.length).set(a);
  return out;
}

export class FlowSolver {
  /** head, arrays: from unpack. together: how many kernels compile at a time. The web view's own drawing needs a worker of the same pool: with all of them busy the whole window stands still, for over a second
   *  on a machine without a graphics card (ADR-032, 32). left(): true ends it, null then. Throws when the kernels do not compile or the card has no room. */
  static async create(device, code, head, arrays, { together = Math.max(1, ((globalThis.navigator || {}).hardwareConcurrency || 4) - 2), left = () => false } = {}) {
    const s = new FlowSolver(device, head);
    device.pushErrorScope("validation");
    device.pushErrorScope("out-of-memory");
    const module = device.createShaderModule({ code });
    const info = await module.getCompilationInfo();
    const bad = info.messages.filter((m) => m.type === "error");
    if (bad.length) throw new Error(`the flow kernels do not compile: line ${bad[0].lineNum}: ${bad[0].message}`);
    s.names = [...(s.turbulent ? KERNELS_TURBULENT : head.mu0 > 0 ? KERNELS_LAMINAR : KERNELS), ...(s.calm ? ["k_calm"] : []), ...(s.port ? ["k_scale"] : []), ...(s.body ? ["k_gather_j"] : [])];
    const todo = [...s.names], made = {};
    const some = async () => { for (let name = todo.shift(); name && !left(); name = todo.shift()) made[name] = await device.createComputePipelineAsync({ layout: "auto", compute: { module, entryPoint: name, ...(head.mirror_first ? { constants: { MIRROR_LAST: 0 } } : {}) } }); };
    await Promise.all(Array.from({ length: Math.min(together, todo.length) }, some));
    if (Object.keys(made).length < s.names.length) { await device.popErrorScope(); await device.popErrorScope(); return null; }
    s.pipes = made;
    s.arrays(arrays);
    const memory = await device.popErrorScope(), other = await device.popErrorScope();
    if (memory) { s.destroy(); throw Object.assign(new Error("the graphics card has no room for this mesh"), { code: "OUT_OF_MEMORY" }); }
    if (other) { s.destroy(); throw new Error(other.message); }
    return s;
  }

  constructor(device, head) {
    Object.assign(this, { device, head, ni: head.ni, nj: head.nj, ncell: head.ni * head.nj, laminar: head.mu0 > 0, turbulent: !!head.turbulent, unsteady: head.t_end != null, calm: head.t_end == null && head.calm > 0, port: head.watch === "port", body: head.watch === "body", buffers: [], iterations: 0, time: 0 });
  }

  buf(size, usage, data) {
    const b = this.device.createBuffer({ size: Math.max(16, Math.ceil(size / 16) * 16), usage, mappedAtCreation: !!data });
    if (data) { new data.constructor(b.getMappedRange()).set(data); b.unmap(); }
    this.buffers.push(b);
    return b;
  }

  arrays(a) {
    const S = GPUBufferUsage.STORAGE, FROM = GPUBufferUsage.COPY_SRC, TO = GPUBufferUsage.COPY_DST, READ = GPUBufferUsage.MAP_READ;
    const { ni, nj, ncell } = this, nfi = (ni + 1) * nj, nfj = ni * (nj + 1);
    this.nPart = Math.ceil(ncell / 256);
    this.params = this.buf(PARAMS, GPUBufferUsage.UNIFORM | (this.body ? TO : 0), this.numbers());
    this.U = this.buf(16 * ncell, S | FROM | (this.body ? TO : 0), a.U);
    this.outBytes = 48 * nj + (this.body ? 32 * ni : 0);
    this.OUT = this.buf(this.outBytes, S | FROM);
    this.PART = this.buf(8 * this.nPart, S | FROM);
    this.CLOCK = this.buf(16, S | FROM | (this.port ? TO : 0));
    const all = [this.params, this.U, this.buf(16 * ncell, S), this.buf(16 * nfi, S), this.buf(16 * nfj, S), this.buf(8 * ncell, S, a.cell), this.buf(16 * nfi, S, a.faceI), this.buf(16 * nfj, S, a.faceJ),
      this.buf(8 * ncell, S), this.PART, null, null, null, this.CLOCK, this.OUT, this.calm || this.port ? this.buf(16 * ncell, S, a.U) : null];
    if (this.laminar) { all[10] = this.buf(16 * nfi, S, a.gradI); all[11] = this.buf(16 * nfj, S, a.gradJ); all[12] = this.buf(4 * ncell, S); }
    if (this.turbulent) { all[16] = this.TURB = this.buf(8 * ncell, S | FROM, a.turb); all[17] = this.buf(8 * ncell, S); all[18] = this.buf(16 * ncell, S, a.spread); }
    this.sample = this.buf(8 * this.nPart + this.outBytes + 16, READ | TO);
    this.field = this.buf(16 * ncell, READ | TO);
    this.bytes = this.buffers.reduce((s, b) => s + b.size, 0);
    this.binds = Object.fromEntries(this.names.map((n) => [n, this.device.createBindGroup({ layout: this.pipes[n].getBindGroupLayout(0), entries: USES[n].map((k) => ({ binding: k, resource: { buffer: all[k] } })) })]));
    this.groups = { cell: Math.ceil(ncell / WG), fi: Math.ceil(nfi / WG), fj: Math.ceil(nfj / WG) };
  }

  /** The numbers of the case as kernels.wgsl's Params has them. */
  numbers() {
    const { head } = this, raw = new ArrayBuffer(PARAMS), u = new Uint32Array(raw), f = new Float32Array(raw);
    u.set([this.ni, this.nj, head.axi ? 1 : 0, this.unsteady ? 1 : 0], 0);
    f.set([head.gamma, head.cfl, head.t_end ?? 0], 4); u[7] = this.ncell;
    f.set([head.mu0, head.mu_exponent, head.prandtl], 8); u[11] = head.i_exit;
    u[12] = head.nj_in; u[13] = this.nPart; f[14] = head.calm ?? 0; f[15] = head.memory ?? 1;
    u[16] = head.calm_from ?? head.i_exit;
    head.slots.forEach((s, k) => { u[20 + k] = s.kind; f.set(s.p, 20 + SLOTS + 4 * k); });
    return u;
  }

  /** The next Mach number of a sweep: the same mesh and arrays, other boundaries, another state to start from. head: the same case's head with its numbers changed; U: the state of every cell. */
  restart(head, U) {
    if (!this.body || head.ni !== this.ni || head.nj !== this.nj || U.length !== 4 * this.ncell) throw new Error("another mesh needs another solver");
    this.head = head;
    this.iterations = 0; this.time = 0;
    this.device.queue.writeBuffer(this.params, 0, this.numbers());
    this.device.queue.writeBuffer(this.U, 0, U);
  }

  encode(enc, n) {
    const pass = enc.beginComputePass(), { cell, fi, fj } = this.groups;
    const go = (name, count) => { pass.setPipeline(this.pipes[name]); pass.setBindGroup(0, this.binds[name]); pass.dispatchWorkgroups(count); };
    const v = this.laminar ? "kv" : "k", f = this.turbulent ? "kt" : v, hoop = this.turbulent ? "kt_hoop" : "k_hoop", dt = this.turbulent ? "kt_dt" : "k_dt";
    for (let k = 0; k < n; k++) {
      go(dt, cell);
      if (this.unsteady) { go("k_min1", this.nPart); go("k_min2", 1); }
      for (const last of ["update1", "update2"]) {
        go(`${f}_flux_i`, fi); go(`${f}_flux_j`, fj);
        if (this.laminar) go(hoop, cell);
        go(`${v}_${last}`, cell);
      }
      if (this.calm) go("k_calm", cell);
      if (this.turbulent) { go("k_turb_a", cell); go("k_turb_b", cell); go("k_turb_c", cell); }
    }
    return { pass, go };
  }

  /** n iterations. With `sample` the state of the last one: residual (all cells; nozzle), flows through inlet and exit plane, thrust and mean Mach number there, time. */
  async run(n, sample = true) {
    const enc = this.device.createCommandEncoder(), { pass, go } = this.encode(enc, n);
    if (sample) { go("k_sum", this.nPart); go("k_gather", Math.ceil(this.head.nj_in / WG)); if (this.body) go("k_gather_j", Math.ceil(this.ni / WG)); }
    pass.end();
    const a = 8 * this.nPart, b = this.outBytes;
    if (sample) {
      enc.copyBufferToBuffer(this.PART, 0, this.sample, 0, a);
      enc.copyBufferToBuffer(this.OUT, 0, this.sample, a, b);
      enc.copyBufferToBuffer(this.CLOCK, 0, this.sample, a + b, 16);
    }
    this.device.queue.submit([enc.finish()]);
    this.iterations += n;
    if (!sample) { await this.device.queue.onSubmittedWorkDone(); return null; }
    await this.sample.mapAsync(GPUMapMode.READ, 0, a + b + 16);
    const x = new Float32Array(this.sample.getMappedRange(0, a + b + 16)).slice();
    this.sample.unmap();
    return this.read(x);
  }

  read(x) {
    let all = 0, inside = 0, massIn = 0, massOut = 0, thrust = 0, weighted = 0, weight = 0;
    for (let k = 0; k < this.nPart; k++) { all += x[2 * k]; inside += x[2 * k + 1]; }
    const at = 2 * this.nPart, g = this.head.gamma, nj = this.nj;
    for (let j = 0; j < this.head.nj_in; j++) {
      massIn += x[at + 4 * j];
      const e = at + 4 * (nj + j), c = at + 4 * (2 * nj + j), m = x[e];
      massOut += m; thrust += x[e + 1];
      const rho = x[c], q2 = (x[c + 1] ** 2 + x[c + 2] ** 2) / rho ** 2, p = (g - 1) * (x[c + 3] - 0.5 * rho * q2);
      weighted += m * Math.sqrt(q2 * rho / (g * p)); weight += m;
    }
    if (this.port) massIn = this.head.mass_in;                                   // what the burning walls let in, exactly
    if (this.body) {                                                             // the skin's pressure force, and what leaves through the far boundary
      const low = at + 12 * nj, high = low + 4 * this.ni, [first, last] = this.head.body;
      thrust = 0;
      for (let i = first; i < last; i++) thrust -= x[low + 4 * i + 1];
      for (let i = 0; i < this.ni; i++) massOut += x[high + 4 * i];
    }
    const clock = at + this.outBytes / 4, cells = this.head.cells, within = this.head.cells_nozzle || cells;
    this.time = this.unsteady ? x[clock] : 0;
    return { iteration: this.iterations, residual: Math.sqrt(all / cells), residual_nozzle: Math.sqrt(inside / within), mass_in: massIn, mass_out: massOut, thrust, mach: weighted / weight, time: this.time,
      done: this.unsteady && x[clock] >= Math.fround(this.head.t_end) };
  }

  /** Every state times k (a port: see k_scale). */
  scale(k) {
    this.device.queue.writeBuffer(this.CLOCK, 12, new Float32Array([k]));
    const enc = this.device.createCommandEncoder(), pass = enc.beginComputePass();
    pass.setPipeline(this.pipes.k_scale); pass.setBindGroup(0, this.binds.k_scale); pass.dispatchWorkgroups(this.groups.cell);
    pass.end();
    this.device.queue.submit([enc.finish()]);
  }

  /** [time, step] of a transient, without anything else of a sample. */
  async clock() {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.CLOCK, 0, this.sample, 0, 16);
    this.device.queue.submit([enc.finish()]);
    await this.sample.mapAsync(GPUMapMode.READ, 0, 16);
    const x = new Float32Array(this.sample.getMappedRange(0, 16)).slice();
    this.sample.unmap();
    return [this.time = x[0], x[2]];
  }

  /** The state of every cell: density, momentum, energy. */
  async state() {
    const enc = this.device.createCommandEncoder();
    enc.copyBufferToBuffer(this.U, 0, this.field, 0, 16 * this.ncell);
    this.device.queue.submit([enc.finish()]);
    await this.field.mapAsync(GPUMapMode.READ);
    const out = new Float32Array(this.field.getMappedRange()).slice();
    this.field.unmap();
    return out;
  }

  /** nu~ of every cell of a turbulent flow. */
  async turbulence() {
    const enc = this.device.createCommandEncoder(), n = 8 * this.ncell;
    enc.copyBufferToBuffer(this.TURB, 0, this.field, 0, n);
    this.device.queue.submit([enc.finish()]);
    await this.field.mapAsync(GPUMapMode.READ, 0, n);
    const out = new Float32Array(this.field.getMappedRange(0, n)).filter((_, k) => k % 2 === 0);
    this.field.unmap();
    return out;
  }

  destroy() { for (const b of this.buffers) b.destroy(); this.buffers = []; }
}

/** Lets the page work between two blocks. A message, not a timer: timers of a window that is not in front run once a second. */
const channel = new MessageChannel(), waiting = [];
channel.port1.onmessage = () => waiting.shift()();
const pause = () => new Promise((r) => { waiting.push(r); channel.port2.postMessage(0); });

/** Milliseconds per iteration from a moment's work, for the estimate before a run. The first blocks build the pipelines and wake the card up; the middle of the next five counts, each read back at its end as in a run. left(): true ends it, null then. */
export async function timing(solver, { most = 60, left = () => false } = {}) {
  let n = 4;
  const ms = [];
  for (let k = 0; k < 7; k++) {
    if (left()) return null;
    const t = performance.now();
    await solver.run(n, true);
    const dt = performance.now() - t;
    if (k > 1) ms.push(dt / n);
    n = Math.max(1, Math.min(most, Math.round((n * 80) / Math.max(dt, 0.5))));
  }
  return ms.sort((a, b) => a - b)[2];
}

/** Brings a port's pressure to where the throat passes what the walls make: after every `every` iterations the factor for every state, else 0. The numbers come with the case; the engine's cfd_host/port.py Level is the same. */
export class Level {
  constructor({ every, part, most, least }) { Object.assign(this, { every, part, most, least, sum: 0, n: 0 }); }
  add({ iteration, mass_in, mass_out }) {
    if (iteration < 100) return 0;
    this.sum += mass_out / mass_in; this.n++;
    if (iteration % this.every) return 0;
    const mean = this.sum / this.n;
    this.sum = this.n = 0;
    return mean > 0 && Math.abs(1 / mean - 1) > this.least ? 1 + Math.max(-this.most, Math.min(this.most, this.part * (1 / mean - 1))) : 0;
  }
}

/** Iterates until the monitor has a verdict (a transient: until its time is reached), in blocks short enough that Windows' watchdog and the page itself never wait for the card.
 *  on(sample, solver): after every sample; may be asynchronous. stop(): true ends the run. blockMs(): how long one block may take. keep (cfd/frames.js Recorder): looks at the state when keep.due iterations have run; it
 *  only cuts blocks shorter, so the run is the same with and without it. Returns {verdict, stopped, seconds, ms_per_iteration}. */
export async function iterate(solver, { monitor, every = 100, cap = 200000, on = () => {}, stop = () => false, blockMs = () => 40, keep = null }) {
  const t0 = performance.now();
  let block = 1, warm = null, stopped = false, last = null;
  const level = solver.port && solver.head.level ? new Level(solver.head.level) : null;
  const end = (verdict) => {
    const now = performance.now(), ms = warm && solver.iterations > warm[0] ? (now - warm[1]) / (solver.iterations - warm[0]) : (now - t0) / Math.max(1, solver.iterations);
    return { verdict, stopped, last, seconds: (now - t0) / 1000, ms_per_iteration: ms };
  };
  const take = async (n) => {
    last = await solver.run(n, true);
    await on(last, solver);
    const v = monitor ? monitor.add(last) : null, k = level && !v ? level.add(last) : 0;
    if (k) solver.scale(k);
    if (keep && !last.done) await keep.after(solver, n);
    return v;
  };
  for (let k = 0; k < 5; k++) { const v = await take(1); if (v || last.done) return end(v || "ended"); }
  while (solver.iterations < cap) {
    const next = Math.min(cap, (Math.floor(solver.iterations / every) + 1) * every);
    while (next - solver.iterations > Math.min(block, keep ? keep.due : block)) {
      const t = performance.now(), n = Math.min(block, keep ? keep.due : block);
      await solver.run(n, false);
      const dt = Math.max(0.5, performance.now() - t);
      if (keep) await keep.after(solver, n);
      if (n === block) block = Math.max(1, Math.min(every, Math.round(block * Math.min(2, Math.max(0.25, blockMs() / dt)))));
      if (stop()) { stopped = true; break; }
    }
    const t = performance.now(), n = stopped ? 1 : next - solver.iterations;
    const v = await take(n);
    if (n === block) block = Math.max(1, Math.min(every, Math.round(block * Math.min(2, Math.max(0.25, blockMs() / Math.max(0.5, performance.now() - t))))));
    if (!warm && solver.iterations >= 300) warm = [solver.iterations, performance.now()];
    if (last.done) return end("ended");
    if (v) return end(v);
    if (stopped || stop()) { stopped = true; return end("not_converged"); }
    await pause();
  }
  return end(solver.unsteady ? "not_ended" : "not_converged");
}
