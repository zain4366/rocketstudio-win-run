// One flow field run in the page (T28; UX-CF1, CFD-07, CFD-08, SET-07; ADR-031): finds the graphics card, fetches the case from the engine, lets solver.js iterate, and hands the finished field
// back, where the engine judges it and stores it. The run belongs to no page element: it goes on while other pages are open. The top bar follows it like any job (shell.js followJob).
import { api, ApiError } from "../api.js";
import { prefs } from "../prefs.js";
import { refresh } from "../project.js";
import * as jobs from "../jobs.js";
import { FlowSolver, iterate, pack, unpack } from "./solver.js";
import { Monitor } from "./monitor.js";

const LIVE_MS = 500, BLOCK_MS = 40, BLOCK_HIDDEN_MS = 150, TIMING_ITERATIONS = 60;
const KERNELS = new URL("./kernels.wgsl", import.meta.url);

const fail = (code, message, why = "", fix = "") => new ApiError({ code, message, why, fix, field: "" }, 0);

/** A request with bytes in the answer or in the body; errors as api.js gives them. */
async function bytes(method, path, body) {
  const opts = { method, cache: "no-store", credentials: "same-origin" };
  if (body !== undefined) { opts.headers = { "Content-Type": body instanceof ArrayBuffer || body instanceof Blob ? "application/octet-stream" : "application/json" }; opts.body = body instanceof ArrayBuffer || body instanceof Blob ? body : JSON.stringify(body); }
  let r;
  try { r = await fetch(path, opts); } catch (e) { throw fail("SIDECAR_UNREACHABLE", "The engine host is not answering", String(e), "Restart the app; see Diagnostics for the logs folder"); }
  const json = (r.headers.get("Content-Type") || "").includes("json");
  if (!r.ok) throw new ApiError(json ? await r.json().catch(() => ({ message: `HTTP ${r.status}` })) : { message: `HTTP ${r.status}` }, r.status);
  return json ? r.json() : r.arrayBuffer();
}
export const getBlock = async (path) => unpack(await bytes("GET", path));
export const postBytes = (path, data) => bytes("POST", path, data);

// ----------------------------------------------------------------------------- the graphics card

let card = null;                                               // {device, info} or a promise of it; asked for again after the device was lost
let code = null;

/** {name, max_buffer_bytes, fallback} of the card that WebGPU gives, without keeping it. Throws with a reason and what to do. */
export async function adapterInfo() { const { info } = await findAdapter(); return info; }

async function findAdapter() {
  if (!navigator.gpu) throw fail("NO_WEBGPU", "This computer cannot run flow fields on its graphics card", "the web view offers no WebGPU", "Update the graphics driver and Microsoft Edge WebView2, or let the processor work out a coarse mesh");
  const want = (prefs.gpu || {}).preference;
  const a = await navigator.gpu.requestAdapter(want === "high-performance" || want === "low-power" ? { powerPreference: want } : {});
  if (!a) throw fail("NO_ADAPTER", "No graphics card answered", "WebGPU found no adapter that it supports", "Update the graphics driver, or let the processor work out a coarse mesh");
  const i = a.info || {};
  const name = [i.vendor, i.device, i.architecture, i.description].filter(Boolean).join(" ").trim() || "WebGPU adapter";
  return { adapter: a, info: { name, vendor: i.vendor || "", max_buffer_bytes: Math.min(a.limits.maxStorageBufferBindingSize, a.limits.maxBufferSize), fallback: !!(i.isFallbackAdapter || a.isFallbackAdapter) } };
}

async function getCard() {
  if (card) return card;
  card = (async () => {
    const { adapter, info } = await findAdapter(), L = adapter.limits;
    const device = await adapter.requestDevice({ requiredLimits: { maxStorageBufferBindingSize: L.maxStorageBufferBindingSize, maxBufferSize: L.maxBufferSize } });
    const c = { device, info, lost: null };
    device.lost.then((l) => { c.lost = l; card = null; });
    if (!code) { const r = await fetch(KERNELS, { credentials: "same-origin" }); if (!r.ok) throw fail("NO_KERNELS", "The flow solver's file is missing", `HTTP ${r.status}`, "Install the app again"); code = await r.text(); }
    return c;
  })();
  try { return await card; } catch (e) { card = null; throw e; }
}
export const forgetCard = () => { card = null; };

const sampleRow = (s) => [s.iteration, s.residual, s.thrust, s.mach, s.mass_in, s.mass_out, s.time];

/** How long one iteration of the project's case takes on this card; the engine keeps it for its estimate. */
export async function measure() {
  if (run.job && !run.job.finished) return false;
  const c = await getCard();
  const { head, arrays } = unpack(await bytes("POST", "/v1/cfd/case", { adapter: c.info, timing: true }));
  if (run.job && !run.job.finished) return false;
  const solver = await FlowSolver.create(c.device, code, head, arrays);
  try {
    let n = 4, ms = Infinity;
    for (let k = 0; k < 6; k++) {                                          // the first blocks build the pipelines and wake the card up: the fastest of the last ones counts
      const t = performance.now();
      await solver.run(n, false);
      const dt = performance.now() - t;
      if (k > 1) ms = Math.min(ms, dt / n);
      n = Math.max(1, Math.min(TIMING_ITERATIONS, Math.round((n * 80) / Math.max(dt, 0.5))));
    }
    await api.post("/v1/cfd/rate", { adapter: c.info, cells: head.cells, model: head.model, plume: head.calm > 0, ms_per_iteration: ms });
  } finally { solver.destroy(); }
  return true;
}

// ----------------------------------------------------------------------------- the run

/** The run the page shows: the job in the top bar, its samples, and what it last drew; `watched` while a page shows it, so that the field is read back only then. subs: called with (what, run) for "start", "sample", "live", "end". */
export const run = { job: null, head: null, geometry: null, history: [], monitor: null, live: null, watched: false, result: null };
const subs = new Set();
export const onRun = (fn) => { subs.add(fn); return () => subs.delete(fn); };
const tell = (what) => { for (const fn of [...subs]) fn(what, run); };
export const running = () => !!run.job && !run.job.finished;

class RunJob {
  constructor() { Object.assign(this, { id: "cfd", kind: "cfd.run", label: "Flow field", state: "running", fraction: 0, message: "Preparing", error: null, result: null, started: performance.now(), keep: false, stopped: false, _subs: new Set() }); }
  onUpdate(fn) { this._subs.add(fn); return () => this._subs.delete(fn); }
  get finished() { return ["done", "failed", "cancelled"].includes(this.state); }
  get elapsed() { return (performance.now() - this.started) / 1000; }
  update(fraction, message) { this.fraction = fraction; this.message = message; for (const fn of [...this._subs]) fn(this); }
  end(state, error = null) { this.state = state; this.error = error; if (state === "done") this.fraction = 1; for (const fn of [...this._subs]) fn(this); }
  /** Cancel: the run ends and leaves nothing. */
  cancel() { if (this.finished) return false; this.stopped = true; return true; }
  /** Stop and keep: what there is goes to the engine, marked as stopped. */
  stop() { if (this.finished) return false; this.keep = this.stopped = true; return true; }
}

/** Seconds left, from the iterations so far; null while there is too little to say. */
export function left() {
  const { job, history: H, head } = run;
  if (!job || H.length < 8 || job.elapsed < 1) return null;
  const f = job.fraction;
  return f > 0.03 && head ? (performance.now() - run.first) / 1000 * (1 - f) / f : null;
}

/** Starts a run of the project's case and gives its job at once. `solveNozzle`: the nozzle is out of date and is solved first. */
export function start({ solveNozzle = false } = {}) {
  if (running()) return run.job;
  const job = new RunJob();
  Object.assign(run, { job, head: null, geometry: null, history: [], monitor: null, live: null, result: null });
  tell("start");
  go(job, solveNozzle).then((page) => { run.result = page; job.result = page; job.end("done"); }).catch((e) => {
    if (e === CANCELLED) job.end("cancelled"); else job.end("failed", (e && e.info) || { message: String((e && e.message) || e) });
  }).finally(() => tell("end"));
  return job;
}
const CANCELLED = Symbol("cancelled");

async function go(job, solveNozzle) {
  const gone = () => { if (job.stopped && !job.keep) throw CANCELLED; };
  if (solveNozzle) {
    job.update(0, "Solving the nozzle");
    const n = await jobs.start("project.solve", { module: "nozzle" }, "/v1/project/solve");
    await n.done;
    const last = n.result && n.result.outcomes && n.result.outcomes[n.result.outcomes.length - 1];
    if (n.state !== "done" || (last && last.status !== "solved")) throw new ApiError(n.error || (last && last.error) || { message: "The nozzle could not be solved", fix: "Look at the Nozzle page" }, 0);
    gone();
    await refresh();
  }
  const c = await getCard();
  job.update(0, "Fetching the case");
  const { head, arrays } = unpack(await bytes("POST", "/v1/cfd/case", { adapter: c.info }));
  gone();
  run.head = head;
  run.geometry = { columns: head.columns, rows: head.rows, wall_row: head.wall_row, exit_column: head.exit_column, nodes: arrays.nodes, there: arrays.there };
  const solver = await FlowSolver.create(c.device, code, head, arrays);
  try {
    const steady = head.t_end == null, cap = head.rules.cap, expected = Math.max(1, Math.min(head.rules.expected, cap));
    const m = run.monitor = steady ? new Monitor({ max_iterations: cap, orders: head.rules.orders }) : null;
    run.first = performance.now();
    let shown = 0;
    const got = await iterate(solver, { monitor: m, cap: steady ? cap : Infinity, stop: () => job.stopped || !!c.lost, blockMs: () => (document.hidden ? BLOCK_HIDDEN_MS : BLOCK_MS),
      on: async (s, sv) => {
        run.history.push(sampleRow(s));
        const f = Math.min(0.99, steady ? Math.max(s.iteration / cap, Math.min(0.95, s.iteration / expected)) : s.time / head.t_end);
        const now = performance.now();
        if (now - shown > LIVE_MS && !document.hidden) {
          shown = now;
          if (run.watched) { run.live = await sv.state(); tell("live"); }
          job.update(f, steady ? `Iteration ${s.iteration.toLocaleString("en-US")}` : `${Math.round(100 * f)} % of the time`);
        }
        tell("sample");
      } });
    if (c.lost) throw fail("CARD_LOST", "The graphics card stopped answering", c.lost.message || "Windows restarts a card that is busy for too long, or its driver was updated", "Start the run again; if it happens again, choose a smaller mesh");
    gone();
    job.update(0.99, "Working out forces");
    const U = await solver.state();
    if (got.verdict === "diverged") throw fail("DIVERGED", "The flow field diverged", `a number stopped being finite after ${solver.iterations} iterations`, "Choose a finer mesh, or the inviscid model");
    const history = new Float32Array(run.history.flat());
    return await postBytes("/v1/cfd/finish", pack({ id: head.id, adapter: c.info.name, seconds: got.seconds, ms_per_iteration: got.ms_per_iteration, bytes: solver.bytes, stopped: job.keep }, { U, history }));
  } finally { solver.destroy(); }
}

/** Mach number in every cell from the conserved quantities of a run that goes on. */
export function machOf(U, gamma, there) {
  const n = U.length / 4, out = new Float32Array(n);
  for (let k = 0; k < n; k++) {
    if (!there[k]) continue;
    const rho = U[4 * k], q2 = (U[4 * k + 1] ** 2 + U[4 * k + 2] ** 2) / (rho * rho), p = (gamma - 1) * (U[4 * k + 3] - 0.5 * rho * q2);
    out[k] = Math.sqrt((q2 * rho) / (gamma * p));
  }
  return out;
}
