// Runs flow cases with the app's own solver.js and kernels.wgsl in Node, on Dawn, the WebGPU of Chromium (npm package "webgpu", found through $DAWN_NODE or node's own search).
// Usage: node tools/t28/gpu.mjs <case.bin> [...]      each case (cfd_host/case.py pack) has head.run = {iterations} | {cap, orders} | {cap} for a transient | {timing: true} for the page's own short measurement; the answer goes to <case>.out
import { createRequire } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const place = process.env.DAWN_NODE ? createRequire(pathToFileURL(join(process.env.DAWN_NODE, "package.json"))).resolve("webgpu") : "webgpu";
const { create, globals } = await import(process.env.DAWN_NODE ? pathToFileURL(place) : place);
Object.assign(globalThis, globals);
const cfd = (f) => import(pathToFileURL(join(root, "app/ui/shell/js/cfd", f)));
const { FlowSolver, iterate, pack, timing, unpack } = await cfd("solver.js"), { Monitor } = await cfd("monitor.js");
const code = readFileSync(join(root, "app/ui/shell/js/cfd/kernels.wgsl"), "utf8");

const gpu = create(process.env.DAWN_BACKEND ? [`backend=${process.env.DAWN_BACKEND}`] : []);
const adapter = await gpu.requestAdapter({ powerPreference: "high-performance" });
if (!adapter) { console.error("no WebGPU adapter"); process.exit(3); }
const adapterName = [adapter.info.vendor, adapter.info.device || adapter.info.architecture, adapter.info.description].filter(Boolean).join(" ").trim();
const device = await adapter.requestDevice({ requiredLimits: { maxStorageBufferBindingSize: adapter.limits.maxStorageBufferBindingSize, maxBufferSize: adapter.limits.maxBufferSize } });
let failed = 0;
device.addEventListener?.("uncapturederror", (e) => { failed++; console.error(`WebGPU: ${e.error.message}`); });
for (const file of process.argv.slice(2)) {
  const { head, arrays } = unpack(new Uint8Array(readFileSync(file)).buffer), run = head.run || {};
  const solver = await FlowSolver.create(device, code, head, arrays), history = [];
  const monitor = run.iterations || solver.unsteady ? null : new Monitor({ max_iterations: run.cap, orders: run.orders });
  if (run.timing) {
    const ms = await timing(solver);
    writeFileSync(`${file}.out`, new Uint8Array(pack({ adapter: adapterName, at: solver.iterations, ms_per_iteration: ms }, { U: await solver.state() })));
    console.log(`${head.name}: ${head.cells} cells, ${ms.toFixed(3)} ms per iteration in a short measurement`);
    solver.destroy();
    continue;
  }
  const got = await iterate(solver, { monitor, cap: run.iterations || run.cap || 200000, every: run.every || 100, blockMs: () => 150,
    on: (s) => { history.push([s.iteration, s.residual, s.thrust, s.mach, s.mass_in, s.mass_out, s.residual_nozzle, s.time]); } });
  const U = await solver.state();
  writeFileSync(`${file}.out`, new Uint8Array(pack({ adapter: adapterName, verdict: got.verdict, at: solver.iterations, seconds: got.seconds, ms_per_iteration: got.ms_per_iteration, bytes: solver.bytes,
    fallen: monitor ? monitor.fallen : null, time: solver.time, history }, { U, ...(solver.turbulent ? { nu: await solver.turbulence() } : {}) })));
  console.log(`${head.name}: ${head.cells} cells, ${solver.iterations} iterations, ${got.verdict}${monitor ? ` ${monitor.fallen.toFixed(2)} orders` : ""}, ${got.seconds.toFixed(1)} s, ${got.ms_per_iteration.toFixed(3)} ms per iteration`);
  solver.destroy();
}
await device.queue.onSubmittedWorkDone();
process.exit(failed ? 1 : 0);
