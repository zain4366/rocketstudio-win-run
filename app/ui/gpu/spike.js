// T4 CFD spike driver: runs in the Tauri window (app/gpu-spike) or in headless Chrome (cloud tests).
// 1. Reports both WebGPU adapters (high-performance and low-power): info and limits.
// 2. On the adapter chosen by the run config, runs the analytic cases and the conical-nozzle timing
//    presets, and saves one JSON dump per case through the host (Tauri command save_result).
//
// Run config: window.__T4_CONFIG = { run: 'hp' | 'lp', power: 'high-performance' | 'low-power',
//   cases?: [...], presets?: [...], maxIters?: n (analytic cases, default 50000),
//   presetMaxIters?: n (timing presets, default 200000, to measure the real count past PLAN's 50000),
//   requireVendor?: 'amd' | 'intel' (stop at once on another adapter), caseOpts?: { case: { ni, nj } } }

import { buildCase, exportCase, ANALYTIC_CASES, PRESETS } from './cases.js';
import { EulerSolver, solveCase } from './solver.js';

const cfg = Object.assign({ run: 'hp', power: 'high-performance', cases: ANALYTIC_CASES,
  presets: Object.keys(PRESETS), maxIters: 50000, presetMaxIters: 200000 }, window.__T4_CONFIG || {});
const out = document.getElementById('log');

function invoke(cmd, args) {
  const T = window.__TAURI_INTERNALS__;
  if (T && T.invoke) return T.invoke(cmd, args);
  if (window.__t4host) return window.__t4host(cmd, JSON.stringify(args)); // Playwright binding
  return Promise.resolve(null);
}

function log(msg) {
  const line = `${new Date().toISOString()} [${cfg.run}] ${msg}`;
  out.textContent += line + '\n';
  return invoke('log_line', { line }).catch(() => {});
}

const save = (name, obj) => invoke('save_result', { name: `${cfg.run}_${name}`, body: JSON.stringify(obj) });
const r9 = (a) => Array.from(a, (v) => Number(v.toPrecision(9)));
const r12 = (a) => Array.from(a, (v) => Number(v.toPrecision(12)));

function adapterSummary(a) {
  if (!a) return null;
  const lim = {};
  for (const k in a.limits) { const v = a.limits[k]; if (typeof v === 'number') lim[k] = v; }
  const info = a.info || {};
  return { vendor: info.vendor ?? '', architecture: info.architecture ?? '', device: info.device ?? '',
           description: info.description ?? '', isFallback: !!(info.isFallbackAdapter ?? a.isFallbackAdapter),
           features: [...a.features].sort(), limits: lim };
}

// Exit cap and inlet column of an i-structured grid: node coordinates of the last i-line and the
// last cell column (enough for the conical-nozzle checks on the large presets).
function exitBlock(cs, U) {
  const { ni, nj, x, y } = cs.grid, xs = [], ys = [], u = [];
  for (let j = 0; j <= nj; j++) { const k = j * (ni + 1) + ni; xs.push(x[k]); ys.push(y[k]); }
  for (let j = 0; j < nj; j++) for (let q = 0; q < 4; q++) u.push(U[4 * (j * ni + ni - 1) + q]);
  return { x: r12(xs), y: r12(ys), U: r9(u) };
}

async function runCase(device, wgsl, name, opt, fullFields, maxIters) {
  const cs = buildCase(name, opt);
  if (!cs.steady) await save(`${name}_case`, exportCase(cs)); // input for the f64 CPU reference (K3)
  const solver = new EulerSolver(device, wgsl);
  const msgs = await solver.compileInfo();
  if (msgs.some((m) => m.startsWith('error'))) throw new Error('WGSL: ' + msgs.join('; '));
  solver.setup(cs);
  const label = opt.preset ? `${name} ${opt.preset}` : name;
  await log(`${label}: ${cs.grid.ni} x ${cs.grid.nj} = ${solver.ncell} cells, ${(solver.memBytes / 1e6).toFixed(1)} MB buffers`);
  const tStart = Date.now();
  const r = await solveCase(solver, cs, { maxIters, log: (m) => log(m) });
  const tEnd = Date.now();
  const U = await solver.readU();
  const { fin, fout } = await solver.readFiColumns();
  const dump = {
    run: cfg.run, case: name, name: cs.name, preset: opt.preset ?? null, ni: cs.grid.ni, nj: cs.grid.nj,
    gamma: cs.gamma, mode: cs.mode, steady: cs.steady, cfl: cs.cfl, bc: cs.bc, meta: cs.meta,
    iters: r.iters, status: r.status, total_ms: r.totalMs, ms_per_iter: r.msPerIter, res_hist: r.hist,
    res_max5: r.rmax, res_min: r.rmin ?? null, it_floor: r.itFloor ?? null, ms_floor: r.msFloor ?? null, mem_bytes: solver.memBytes, t_start_ms: tStart, t_end_ms: tEnd,
    FI_in: r9(fin), FI_out: r9(fout), exit: exitBlock(cs, U),
  };
  if (fullFields) { dump.x = r12(cs.grid.x); dump.y = r12(cs.grid.y); dump.U = r9(U); }
  solver.destroy();
  await log(`${label}: ${r.status} after ${r.iters} it, ${(r.totalMs / 1000).toFixed(1)} s` +
            (r.msPerIter ? `, ${r.msPerIter.toFixed(3)} ms/it` : ''));
  await save(opt.preset ? `${name}_${opt.preset}` : name, dump);
  return r;
}

async function main() {
  if (!navigator.gpu) { await log('ERROR navigator.gpu missing (WebGPU not available)'); await invoke('finish', { ok: false }); return; }
  const adapters = {};
  for (const p of ['high-performance', 'low-power']) {
    adapters[p] = adapterSummary(await navigator.gpu.requestAdapter({ powerPreference: p }));
  }
  const adapter = await navigator.gpu.requestAdapter({ powerPreference: cfg.power });
  const chosen = adapterSummary(adapter);
  await save('adapters', { config: cfg, adapters, chosen, userAgent: navigator.userAgent, t_ms: Date.now() });
  if (!adapter) { await log('ERROR no WebGPU adapter'); await invoke('finish', { ok: false }); return; }
  await log(`adapter: ${chosen.vendor} / ${chosen.architecture} / ${chosen.description}`);
  if (cfg.requireVendor && chosen.vendor.toLowerCase() !== cfg.requireVendor) {
    await log(`ERROR adapter vendor ${chosen.vendor}, run needs ${cfg.requireVendor}; stopping`);
    await invoke('finish', { ok: false });
    return;
  }
  const want = ['maxStorageBufferBindingSize', 'maxBufferSize', 'maxStorageBuffersPerShaderStage', 'maxComputeWorkgroupsPerDimension'];
  const requiredLimits = {};
  for (const k of want) if (k in adapter.limits) requiredLimits[k] = adapter.limits[k];
  const device = await adapter.requestDevice({ requiredLimits });
  let lost = null;
  device.lost.then((i) => { lost = i; log(`ERROR device lost: ${i.reason} ${i.message}`); });
  device.addEventListener('uncapturederror', (e) => log(`ERROR uncaptured: ${e.error.message}`));
  const wgsl = await (await fetch('euler2d.wgsl')).text();
  let ok = true;
  const co = cfg.caseOpts || {}; // test hook: per-case grid overrides
  const jobs = [...cfg.cases.map((c) => [c, { ...(co[c] || {}) }, true, cfg.maxIters]),
                ...cfg.presets.map((p) => ['conical15', { preset: p }, p === '25k', cfg.presetMaxIters])];
  for (const [name, opt, full, maxIt] of jobs) {
    try {
      const r = await runCase(device, wgsl, name, opt, full, maxIt);
      if (r.status === 'diverged') ok = false;
    } catch (e) {
      ok = false;
      await log(`ERROR ${name} ${opt.preset ?? ''}: ${e && e.stack ? e.stack : e}`);
    }
    if (lost) { ok = false; break; }
  }
  await log(ok ? 'all cases done' : 'finished with errors');
  await invoke('finish', { ok });
}

main().catch(async (e) => { await log(`ERROR ${e && e.stack ? e.stack : e}`); await invoke('finish', { ok: false }); });
