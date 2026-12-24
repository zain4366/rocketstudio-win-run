// bundled_check.cjs - MOT-07 (T18; owner's decision 2026-11-28, ADR-010 amendment 2, ADR-018 decision 21): the ThrustCurve.org
// motors shipped in the installed app, read through the app's own routes. Used by e2e_T18.cjs (the laptop's app data) and by
// clean_check.cjs (the owner's clean account). With no download in the user's data folder the snapshot is listed (its count
// equals BUNDLE.json's), a 38 mm H motor from it goes into the L1 example and the flight solves with it, kept in the project as
// ThrustCurve data with its licence class. With a download, the snapshot is hidden (the download is the fresher list): checked
// as such, and the flight part is left to the clean account. Nothing is downloaded: Online data stays as it is.
"use strict";

const BUNDLED = "thrustcurve_bundled";

/** api(method, path, body) -> {status, body}; job(route, body) -> final job state (string) or {state}. */
async function bundledCheck(api, job) {
  const st = (s) => (typeof s === "string" ? s : (s && s.state) || "failed");
  const on = (await api("GET", "/v1/online/status")).body || {};
  const tc = ((on.sources || {}).thrustcurve) || {};
  const b = tc.bundled || null;
  const r = { online_enabled: on.enabled === true, downloaded_files: tc.files || 0, snapshot: b, listed: null, flight: null, errors: [] };
  const q = (await api("POST", "/v1/motors/query", { filters: { origins: [BUNDLED], limit: 1 } })).body || {};
  r.listed = q.matches;
  r.total = q.total;
  if (!b) { r.state = "no snapshot in this build"; return r; }
  if (r.downloaded_files) {
    r.state = "hidden by the user's download";
    r.ok = b.shown === false && q.matches === 0;
    return r;
  }
  r.state = "shown";
  const pick = async (filters) => ((await api("POST", "/v1/motors/query", { filters: { origins: [BUNDLED], limit: 500, ...filters } })).body || {}).records || [];
  let cands = await pick({ class_min: "H", class_max: "H", diameters_mm: [38] });
  if (!cands.length) cands = await pick({ class_min: "H", class_max: "H" });
  if (!cands.length) cands = await pick({});
  cands.sort((x, y) => (x.length_m || 9) - (y.length_m || 9));
  const m = cands[0];
  if (!m) { r.errors.push("no bundled motor to fly"); r.ok = false; return r; }
  r.motor = { key: m.key, designation: m.designation, manufacturer: m.manufacturer, class: m.class, diameter_mm: Math.round((m.diameter_m || 0) * 1000), licence: m.licence };
  const op = await api("POST", "/v1/examples/open", { id: "l1-generic-h" });
  if (op.status !== 200) r.errors.push(`open l1-generic-h ${op.status}`);
  const use = await api("POST", "/v1/motors/use", { key: m.key });
  if (use.status !== 200) r.errors.push(`use ${use.status} ${JSON.stringify(use.body).slice(0, 200)}`);
  const fj = st(await job("/v1/flight/solve", {}));
  const v = ((await api("GET", "/v1/examples/values")).body || {}).values || {};
  const docTxt = ((await api("GET", "/v1/project/document")).body || {}).text || "{}";
  let emb = null;
  try { emb = ((((JSON.parse(docTxt).modules || {}).motor_library || {}).inputs || {}).motors || {})[m.key] || null; } catch (_) { emb = null; }
  r.flight = { job: fj, apogee_agl_m: v["flight.summary.apogee_agl_m"], max_speed_m_s: v["flight.summary.max_speed_m_s"],
    embedded: emb ? { origin: emb.origin, licence: emb.licence, points: (emb.points || []).length } : null };
  r.ok = b.shown === true && q.matches === b.records && fj === "done" && Number.isFinite(r.flight.apogee_agl_m) && r.flight.apogee_agl_m > 0
    && !!emb && emb.origin === "thrustcurve" && emb.licence === m.licence && !r.errors.length;
  return r;
}

module.exports = { bundledCheck, BUNDLED };
