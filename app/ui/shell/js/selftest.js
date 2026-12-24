// T2 launch self-test (ROCKETSTUDIO_SELFTEST, tools/packaging/launch_T2.ps1; verify_T2 K1, K2, K5,
// K6): wait until both engines settle, run the LOX/RP-1 point and the RocketPy Calisto example
// through the same routes the T2 buttons used, then a fresh-solver CEA solve, and report.
import { api } from "./api.js";
import { shell } from "./shell.js";

const THERMO_CASE = {
  propellants: { fuel: [["RP-1", 1, 298.15]], oxidizer: [["O2(L)", 1, 90.17]] },
  of: 2.6, pc: 7.0e6, eps: 20.0, model: "shifting",
};

const settled = () => ["thermo", "flight"].every((n) => ["ready", "error"].includes(((shell.engines || {})[n] || {}).state));

// Where the page's start-up time goes (ms after timeOrigin), for the K1 breakdown in the report.
function phases() {
  const out = { ...(shell.timing || {}) };
  const nav = performance.getEntriesByType("navigation")[0];
  if (nav) {
    for (const k of ["redirectEnd", "responseStart", "responseEnd", "domInteractive", "domContentLoadedEventEnd", "loadEventEnd"]) out[k] = nav[k];
    out.redirect_count = nav.redirectCount;
  }
  for (const p of performance.getEntriesByType("paint")) out[p.name] = p.startTime;
  const res = performance.getEntriesByType("resource");
  out.resources = res.length;
  out.resources_last_end = res.reduce((m, r) => Math.max(m, r.responseEnd), 0);
  for (const k of Object.keys(out)) if (typeof out[k] === "number") out[k] = Math.round(out[k] * 10) / 10;
  return out;
}

export async function selftest(shellVisibleMs) {
  const t0 = Date.now();
  while (!settled() && Date.now() - t0 < 120000) await new Promise((r) => setTimeout(r, 100));
  const rep = { ui_results: {}, ui_errors: [], ui_timing: { time_origin_epoch_ms: performance.timeOrigin, shell_visible_epoch_ms: shellVisibleMs,
    engines_settled_epoch_ms: Date.now(), phases_ms: phases() } };
  try {
    const r = await api.post("/v1/thermo/rocket", THERMO_CASE);
    rep.ui_results.thermo = { ok: true, summary: r.summary, request_s: r.request_s, cea_data_dir: r.cea_data_dir, warnings: r.warnings };
  } catch (e) {
    rep.ui_results.thermo = { ok: false, error: e.info || { message: String(e) } };
  }
  try {
    const r = await api.post("/v1/flight/calisto_example", {});
    const ok = Number.isFinite(r.apogee_m) && r.apogee_m > 0 && Number.isFinite(r.max_speed_m_s);
    rep.ui_results.flight = { ok, result: r, request_s: r.request_s };
  } catch (e) {
    rep.ui_results.flight = { ok: false, error: e.info || { message: String(e) } };
  }
  try {
    const ref = await api.post("/v1/thermo/rocket", { ...THERMO_CASE, fresh: true });
    rep.cea_reference = { summary: ref.summary, cea_data_dir: ref.cea_data_dir, fresh: ref.fresh };
  } catch (e) {
    rep.ui_errors.push(e.info || { message: String(e) });
  }
  rep.ui_timing.done_epoch_ms = Date.now();
  await api.post("/v1/selftest/report", rep);
}
