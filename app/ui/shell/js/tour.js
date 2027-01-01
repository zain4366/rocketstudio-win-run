// Offline tour (T6, verify_T6 O1 part b; UI_SPEC 11.8). With ROCKETSTUDIO_TOUR set, the app drives
// itself through every page, the gallery and the main interactions for at least 100 s, then writes
// a report through the sidecar. It runs in the shipped configuration (no remote-debugging port)
// while tools\offline_check.ps1 captures every network event of the app's processes.
import { api } from "./api.js";
import { orderedPages } from "./nav.js";
import * as project from "./project.js";
import * as jobs from "./jobs.js";

const MIN_S = 100;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function go(id) {
  return new Promise((resolve) => {
    if (location.hash === `#/${id}`) { resolve(); return; }
    const done = () => resolve();
    addEventListener("rs:pageshown", done, { once: true });
    setTimeout(done, 3000);
    location.hash = `#/${id}`;
  });
}

async function galleryActions(log) {
  try {
    const j = await jobs.start("demo.steps", { steps: 20, dt: 0.05 });
    await sleep(400);
    await j.cancel();
    await Promise.race([j.done, sleep(3000)]);
    log.push(`demo job ${j.state}`);
  } catch (e) { log.push(`demo job failed: ${e.message}`); }
  const badge = document.querySelector("#g-cred .badge-btn");
  if (badge) { badge.click(); await sleep(500); document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); }
  const plot = document.getElementById("g-plot-thrust");
  if (plot && plot.handle) { plot.handle.viewAsTable(); await sleep(600); document.querySelectorAll(".scrim").forEach((s) => s.remove()); }
}

// T7: a propellant solve and an Isp-map sweep (worker processes, the vendored heat-map library),
// so the capture also covers the Propellants page doing its work.
async function propellantActions(log, errors) {
  try {
    const pg = window.__rs.shell.pages.get("propellants");
    if (!pg || !pg.test) { log.push("propellant page not built"); return; }
    await pg.ready;
    await api.post("/v1/project/inputs", { module: "thermo", inputs: pg.test.state.inp });
    await project.refresh();
    const sj = await jobs.start("project.solve", { module: "thermo" }, "/v1/project/solve");
    await Promise.race([sj.done, sleep(60000)]);
    log.push(`propellant solve ${sj.state}`);
    await project.refresh();
    pg.frame.setTab(1);
    Object.assign(pg.test.sweeps.cfg, { kind: "map", n_of: 21, n_pc: 12 });
    const wj = await pg.test.sweeps.start();
    await Promise.race([wj.done, sleep(120000)]);
    log.push(`propellant sweep ${wj.state}`);
    await sleep(2500);
    pg.frame.setTab(2);
    await sleep(700);
    pg.frame.setTab(0);
  } catch (e) { errors.push(`propellants: ${e.message}`); }
}

// T10 (verify_T10 O1): with Online data OFF the Motor Library is used and its Download route is
// tried; it must answer ONLINE_OFF, and rocketstudio.net must have logged no request.
async function motorLibraryActions(log, errors, rep) {
  try {
    const st = await api.get("/v1/online/status");
    rep.online_enabled_at_start = st.enabled;
    rep.net_requests_at_start = st.net_log.requests;
    try {
      await api.post("/v1/online/download", { button: "thrustcurve.download" });
      rep.download_attempt = { status: 202, code: "STARTED" };
    } catch (e) { rep.download_attempt = { status: e.status, code: (e.info || {}).code }; }
    const pg = window.__rs.shell.pages.get("motor-library");
    if (pg && pg.test) {
      await pg.ready;
      const q = pg.test.state.query;
      for (const r of ((q && q.records) || []).slice(0, 3)) pg.test.trayAdd(r.key);
      pg.frame.setTab(1);
      await sleep(1200);
      pg.frame.setTab(2);
      await sleep(800);
      pg.frame.setTab(0);
    }
    log.push(`motor library: download attempt ${rep.download_attempt && rep.download_attempt.code}`);
  } catch (e) { errors.push(`motor library: ${e.message}`); }
}

// T10 download stage (ROCKETSTUDIO_TOUR_KIND=download; verify_T10 O2, L1): Settings > Online data ON
// by its switch, then the Motor Library's "Download ThrustCurve database" button is pressed (the
// button's own handler), the job is followed to its end, and the switch is turned OFF again.
async function downloadTour() {
  const t0 = performance.now();
  const rep = { kind: "download", errors: [], steps: [] };
  const step = (s) => rep.steps.push([Date.now(), s]);
  const clickWhen = async (sel, ms = 20000) => {
    const end = performance.now() + ms;
    while (performance.now() < end) { const el = document.querySelector(sel); if (el && !el.disabled) { el.click(); return true; } await sleep(200); }
    return false;
  };
  const settingsSection = async () => {
    await go("settings");
    await sleep(500);
    const b = [...document.querySelectorAll(".settings-nav button")].find((x) => x.textContent === "Online data");
    if (b) b.click();
    await sleep(800);
  };
  try {
    rep.online_enabled_before = (await api.get("/v1/online/status")).enabled;
    await settingsSection();
    rep.switch_on_clicked = await clickWhen('#set-online [data-value="on"]');
    await sleep(800);
    rep.online_enabled_during = (await api.get("/v1/online/status")).enabled;
    step("online data on");
    await go("motor-library");
    const pg = window.__rs.shell.pages.get("motor-library");
    if (pg) { await pg.ready; await pg.test.refreshOnline(); }
    rep.button_pressed = await clickWhen("#ml-download");
    step("download button pressed");
    const end = performance.now() + 30 * 60 * 1000;
    let last = null;
    let misses = 0;
    while (performance.now() < end) {
      await sleep(2000);
      try {
        last = (await api.get("/v1/online/status")).last_download;
        misses = 0;
      } catch (e) {                      // recorded (verify_T10 O2 fails on any), but the job is still followed
        rep.errors.push(`status poll: ${e.message || e}`);
        if (++misses >= 5) throw e;
        continue;
      }
      if (last && ["done", "failed", "cancelled"].includes(last.state)) break;
    }
    rep.download = last;
    step(`download ${last && last.state}`);
    await sleep(1500);
    if (pg) { await pg.test.reload(); }
    await settingsSection();
    await clickWhen('#set-online [data-value="off"]');
    await sleep(800);
    const st = await api.get("/v1/online/status");
    rep.online_enabled_after = st.enabled;
    rep.net_log = st.net_log;
    rep.cache = st.sources.thrustcurve;
    step("online data off");
  } catch (e) { rep.errors.push(String(e.message || e)); }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

// T14 (ROCKETSTUDIO_TOUR_KIND=structures; verify_T14 N1): the shipped app builds the starter rocket with the bundled
// generic motor and a wind table, solves recovery on the Structures & Recovery page, opens every tab, edits a deployment,
// opens Settings > Safety checks, changes a limit and resets it, for at least 60 s, while tools\offline_check.ps1 captures.
async function structuresTour() {
  const t0 = performance.now();
  const rep = { kind: "structures", errors: [], steps: [], pages: [] };
  const step = (x) => rep.steps.push([Date.now(), x]);
  try {
    await project.newProject("T14 offline tour");
    await api.post("/v1/project/settings", { mode: "full" });
    const st = await api.post("/v1/design/new", { kind: "starter" });
    await api.post("/v1/design/motor", { mount_id: st.mounts[0].id, key: "generic:generic-h" });
    await api.post("/v1/recovery/environment", { inputs: { wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 }, { height_agl_m: 500, speed_m_s: 8, from_deg: 250 }] } } });
    await project.refresh();
    step("rocket, motor, wind");
    await go("structures");
    rep.pages.push("structures");
    const pg = window.__structures;
    if (!pg) throw new Error("Structures & Recovery page not built");
    const j = await pg.solve();
    rep.recovery_status = (await api.get("/v1/recovery/state")).status;
    step(`recovery ${j && j.state}`);
    const devs = (await api.get("/v1/recovery/state")).devices;
    if (devs.length) await api.post("/v1/recovery/deploy", { id: devs[0].id, event: "apogee", altitude_m: 0, delay_s: 1 });
    await pg.solve();
    rep.recovery_status = (await api.get("/v1/recovery/state")).status;
    let k = 0;
    while ((performance.now() - t0) / 1000 < 60) {
      pg.frame.setTab(k % 4);
      await sleep(700);
      k += 1;
    }
    await go("settings");
    rep.pages.push("settings");
    const b = [...document.querySelectorAll(".settings-nav button")].find((x) => x.textContent === "Safety checks");
    if (b) b.click();
    await sleep(800);
    await api.post("/v1/safety/limits", { patch: { rail_exit: { min_m_s: 20 } } });
    await sleep(500);
    await api.post("/v1/safety/limits", { reset: true });
    await go("designer");
    rep.pages.push("designer");
    await sleep(1500);
    await go("structures");
    await sleep(1000);
    step("done");
  } catch (e) { rep.errors.push(String(e.message || e)); }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  rep.external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { rep.net_requests = (await api.get("/v1/online/status")).net_log.requests; } catch (_) { rep.net_requests = null; }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

// T15 (ROCKETSTUDIO_TOUR_KIND=flight; verify_T15 N2): the shipped app builds the starter rocket with the bundled generic motor and a
// wind table, runs the flight with RocketPy (the flight engine worker) on the Flight page, opens every tab, plots a preset and an
// expression, and opens Settings > Launch site defaults; the capture proves no packet left the computer.
async function flightTour() {
  const t0 = performance.now();
  const rep = { kind: "flight", errors: [], steps: [], pages: [] };
  const step = (x) => rep.steps.push([Date.now(), x]);
  try {
    await project.newProject("T15 offline tour");
    await api.post("/v1/project/settings", { mode: "full" });
    const st = await api.post("/v1/design/new", { kind: "starter" });
    await api.post("/v1/design/motor", { mount_id: st.mounts[0].id, key: "generic:generic-h" });
    await api.post("/v1/flight/environment", { inputs: { site: { elevation_m: 300, latitude_deg: 40.0, longitude_deg: -105.0, date_utc: "2026-06-01T15:00" },
      rail: { length_m: 2.0, inclination_deg: 87.0, heading_deg: 0.0 },
      wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 }, { height_agl_m: 500, speed_m_s: 8, from_deg: 250 }] } } });
    await project.refresh();
    step("rocket, motor, site, wind");
    await go("flight");
    rep.pages.push("flight");
    const pg = window.__flight;
    if (!pg) throw new Error("Flight page not built");
    const j = await pg.solve();
    rep.flight_status = (await api.get("/v1/flight/state")).status;
    step(`flight ${j && j.state}`);
    let k = 0;
    while ((performance.now() - t0) / 1000 < 60) {
      pg.frame.setTab(k % 3);
      if (k % 3 === 2) { await sleep(300); await pg.drawPlot(); }
      await sleep(900);
      k += 1;
    }
    await api.post("/v1/flight/expression", { expr: "0.5 * density * airspeed**2" });
    await go("settings");
    rep.pages.push("settings");
    const b = [...document.querySelectorAll(".settings-nav button")].find((x) => x.textContent === "Launch site defaults");
    if (b) b.click();
    await sleep(800);
    await go("flight");
    await sleep(1000);
    step("done");
  } catch (e) { rep.errors.push(String(e.message || e)); }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  rep.external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { rep.net_requests = (await api.get("/v1/online/status")).net_log.requests; } catch (_) { rep.net_requests = null; }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

// T16 (ROCKETSTUDIO_TOUR_KIND=mc; verify_T16 N2): the shipped app builds the starter rocket with the bundled generic motor and a
// wind table, runs a 60-run Monte Carlo on the Monte Carlo page (the flight is flown first, then the runs in the warm worker
// pool), opens every tab, toggles the map extent and opens the Flight page (UX-C19 ± 1σ); the capture proves no packet left.
async function mcTour() {
  const t0 = performance.now();
  const rep = { kind: "mc", errors: [], steps: [], pages: [] };
  const step = (x) => rep.steps.push([Date.now(), x]);
  try {
    await project.newProject("T16 offline tour");
    await api.post("/v1/project/settings", { mode: "full" });
    const st = await api.post("/v1/design/new", { kind: "starter" });
    await api.post("/v1/design/motor", { mount_id: st.mounts[0].id, key: "generic:generic-h" });
    await api.post("/v1/flight/environment", { inputs: { site: { elevation_m: 300, latitude_deg: 40.0, longitude_deg: -105.0, date_utc: "2026-06-01T15:00" },
      rail: { length_m: 2.0, inclination_deg: 87.0, heading_deg: 0.0 },
      wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 }, { height_agl_m: 500, speed_m_s: 8, from_deg: 250 }] } } });
    await api.post("/v1/mc/inputs", { inputs: { runs: 60 } });
    await project.refresh();
    step("rocket, motor, site, wind, 60 runs");
    await go("monte-carlo");
    rep.pages.push("monte-carlo");
    const pg = window.__mc;
    if (!pg) throw new Error("Monte Carlo page not built");
    await sleep(800);
    const j = await pg.run(false);
    const s = await api.get("/v1/mc/state");
    rep.mc_status = s.status;
    rep.mc_runs = s.result ? s.result.runs_ok : 0;
    step(`monte carlo ${j && j.state}, ${rep.mc_runs} runs`);
    let k = 0;
    while ((performance.now() - t0) / 1000 < 60 || k < 5) {
      pg.frame.setTab(k % 5);
      if (k % 5 === 0) { const b = document.querySelector(`#mc-map-fit [data-value="${k % 2 ? "all" : "landing"}"]`); if (b) b.click(); }
      await sleep(900);
      k += 1;
    }
    await go("flight");
    rep.pages.push("flight");
    await sleep(1500);
    await go("monte-carlo");
    await sleep(800);
    step("done");
  } catch (e) { rep.errors.push(String(e.message || e)); }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  rep.external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { rep.net_requests = (await api.get("/v1/online/status")).net_log.requests; } catch (_) { rep.net_requests = null; }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

// T17 (ROCKETSTUDIO_TOUR_KIND=t17; verify_T17 N2): the shipped app builds the starter rocket with the bundled generic motor and a wind
// table, flies it, then opens every new page (Reports with every report kind built and two PDFs exported, the Simple flight wizard,
// Certification with a level chosen, the Flight Card with its PDF, Explorer > Design diff, Help with its methods pages, glossary and
// About) for at least 60 s; the capture proves no packet left the computer (KaTeX, fonts and PDFs are all local).
async function t17Tour() {
  const t0 = performance.now();
  const rep = { kind: "t17", errors: [], steps: [], pages: [], pdf_exported: 0 };
  const step = (x) => rep.steps.push([Date.now(), x]);
  try {
    await project.newProject("T17 offline tour");
    await api.post("/v1/project/settings", { mode: "full" });
    const st = await api.post("/v1/design/new", { kind: "starter" });
    await api.post("/v1/design/motor", { mount_id: st.mounts[0].id, key: "generic:generic-h" });
    await api.post("/v1/flight/environment", { inputs: { site: { elevation_m: 300, latitude_deg: 40.0, longitude_deg: -105.0 },
      rail: { length_m: 2.0, inclination_deg: 87.0, heading_deg: 0.0 }, wind: { levels: [{ height_agl_m: 0, speed_m_s: 3, from_deg: 270 }] } } });
    const fj = await jobs.start("project.solve", {}, "/v1/flight/solve");
    await Promise.race([fj.done, sleep(120000)]);
    await project.refresh();
    step(`flight ${fj.state}`);
    await go("reports");
    rep.pages.push("reports");
    const rp = window.__reports;
    if (!rp) throw new Error("Reports page not built");
    for (const k of ["solid_motor", "flight", "design_review", "flight_card", "design_diff"]) { await rp.setKind(k); await sleep(700); }
    await rp.setKind("flight");
    if (await rp.exportPdf()) rep.pdf_exported += 1;
    rp.frame.setTab(1);
    await sleep(900);
    await go("simple");
    rep.pages.push("simple");
    await sleep(1200);
    if (window.__simple) { for (const k of ["rocket", "stability", "motor", "parachute", "flight_card"]) { window.__simple.go(k); await sleep(700); } }
    await go("certification");
    rep.pages.push("certification");
    if (window.__cert) { await window.__cert.select("NAR", "L1"); window.__cert.frame.setTab(1); await sleep(800); window.__cert.frame.setTab(0); }
    await go("flight-card");
    rep.pages.push("flight-card");
    if (window.__flightcard) { await window.__flightcard.save({ flyer: "Tour flyer", site_name: "Tour field" }, "tour"); if (await window.__flightcard.exportCard()) rep.pdf_exported += 1; window.__flightcard.frame.setTab(1); await sleep(900); }
    await go("explorer");
    rep.pages.push("explorer");
    await sleep(1200);
    await go("help");
    rep.pages.push("help");
    const hp = window.__help;
    let k = 0;
    while ((performance.now() - t0) / 1000 < 60 || k < 6) {
      if (hp) { hp.frame.setTab(k % 4); if (k % 4 === 0) await hp.openPage(["flight", "aero", "solid", "monte-carlo"][k % 4 === 0 ? (k / 4) % 4 : 0]); }
      await sleep(900);
      k += 1;
    }
    await go("flight");
    rep.pages.push("flight");
    const kb = document.querySelector("#fl-kpi-apogee button.kpi-calc");
    if (kb) { kb.click(); await sleep(1500); document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); }
    await go("reports");
    await sleep(800);
    step("done");
  } catch (e) { rep.errors.push(String(e.message || e)); }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  rep.external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { rep.net_requests = (await api.get("/v1/online/status")).net_log.requests; } catch (_) { rep.net_requests = null; }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

// T18 (ROCKETSTUDIO_TOUR_KIND=t18; verify_T18 N1, the full offline check of v0.1): the shipped app opens the KNSB example from Home's
// examples list, solves the motor, opens the Rocket Designer, runs the flight and exports a PDF (the walkthrough path), then visits
// every page of the sidebar, Settings and Diagnostics, the Help tabs (validation, About with a licence text opened, tutorials)
// for at least 90 s; the capture proves no packet left the computer outside the named WebView2 exceptions.
async function t18Tour() {
  const t0 = performance.now();
  const rep = { kind: "t18", errors: [], steps: [], pages: [], pdf_exported: 0, example_opened: false, solved: false, walkthrough: false };
  const step = (x) => rep.steps.push([Date.now(), x]);
  try {
    await go("home");
    rep.pages.push("home");
    await sleep(1500);
    if (window.__home) await window.__home.reload();
    const card = document.getElementById("home-ex-knsb-dual-deploy");
    if (card) { card.click(); await sleep(1200); } else await project.openExample("knsb-dual-deploy");
    await project.refresh();
    rep.example_opened = /KNSB/.test((project.project.status || {}).name || "");
    step(`example opened ${rep.example_opened}`);
    const sj = await jobs.start("project.solve", { module: "solid", force: true }, "/v1/project/solve");
    await Promise.race([sj.done, sleep(180000)]);
    await go("designer");
    rep.pages.push("designer");
    await sleep(1500);
    const fj = await jobs.start("project.solve", {}, "/v1/flight/solve");
    await Promise.race([fj.done, sleep(180000)]);
    await project.refresh();
    rep.solved = sj.state === "done" && fj.state === "done";
    step(`solid ${sj.state}, flight ${fj.state}`);
    await go("reports");
    rep.pages.push("reports");
    await sleep(1200);
    if (window.__reports) { await window.__reports.setKind("flight"); if (await window.__reports.exportPdf()) rep.pdf_exported += 1; }
    rep.walkthrough = rep.example_opened && rep.solved && rep.pdf_exported > 0;
    step(`pdf ${rep.pdf_exported}`);
    const ids = [...orderedPages("full"), "settings", "diagnostics"];
    let round = 0;
    while ((performance.now() - t0) / 1000 < 90 || round === 0) {
      for (const id of ids) {
        await go(id);
        if (!rep.pages.includes(id)) rep.pages.push(id);
        await sleep(round ? 300 : 700);
        if (round === 0 && id === "help" && window.__help) {
          for (let k = 0; k < 5; k++) { window.__help.frame.setTab(k); await sleep(900); }
          await window.__help.focusCase("V-FLT-03");
          await sleep(800);
          const det = document.querySelector("#help-licences details.lic-item");
          if (det) { window.__help.frame.setTab(3); det.open = true; await sleep(1200); }
        }
      }
      round += 1;
    }
    step("done");
  } catch (e) { rep.errors.push(String(e.message || e)); }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  rep.external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { rep.net_requests = (await api.get("/v1/online/status")).net_log.requests; } catch (_) { rep.net_requests = null; }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

// T23 (ROCKETSTUDIO_TOUR_KIND=t23; verify_T23 O1): the shipped app opens the three-stage example, flies it, turns the 3-D view, saves the map
// file, flies one row of the simulations table and lays it over the flight, shows the download buttons (Online data off: none can be
// pressed) and opens the Rocket Designer, for >= 60 s
async function t23Tour() {
  const t0 = performance.now();
  const rep = { kind: "t23", errors: [], steps: [], pages: [] };
  const step = (x) => rep.steps.push([Date.now(), x]);
  try {
    await api.post("/v1/examples/open", { id: "three-stage-model" });
    await project.refresh();
    step("three-stage example opened");
    await go("flight");
    rep.pages.push("flight");
    const pg = window.__flight;
    if (!pg) throw new Error("Flight page not built");
    const j = await pg.solve();
    rep.flight_status = (await api.get("/v1/flight/state")).status;
    step(`flight ${j && j.state}`);
    pg.goTab("Trajectory");
    await sleep(600);
    const d3 = document.querySelector("#fl-traj-view [data-value='3d']");
    if (d3) d3.click();
    await sleep(1200);
    const kml = await api.post("/v1/export/save", await api.post("/v1/flight/kml", {}));
    step(`map file ${kml && kml.path ? "saved" : "not saved"}`);
    pg.goTab("Simulations");
    await sleep(500);
    await pg.sims.putRows([{ id: "tour", name: "Tour, fast estimate", changes: { flight: { engine: "3dof" } } }], "Tour row");
    const s = await Promise.race([pg.sims.run(["tour"]), sleep(180000)]);
    step(`table row ${s && s.state}`);
    pg.goTab("Compare");
    await sleep(500);
    await pg.compare.show([{ kind: "flight" }, { kind: "row", id: "tour" }]);
    const tabs = ["Summary", "Trajectory", "Simulations", "Compare"];
    let k = 0;
    while ((performance.now() - t0) / 1000 < 60 || k < 8) {
      pg.goTab(tabs[k % tabs.length]);
      const on = document.getElementById("fl-online");
      if (on && k % tabs.length === 0) on.scrollIntoView({ block: "center" });
      await sleep(1100);
      k += 1;
    }
    await go("designer");
    rep.pages.push("designer");
    await sleep(1500);
    await go("flight");
    await sleep(800);
    step("done");
  } catch (e) { rep.errors.push(String((e.info && e.info.message) || e.message || e)); }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  rep.external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { rep.net_requests = (await api.get("/v1/online/status")).net_log.requests; } catch (_) { rep.net_requests = null; }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

// T25 (ROCKETSTUDIO_TOUR_KIND=t25; verify_T25 O1): the shipped app solves an example, trusts the plugin that lies in its folder (one that
// tries to reach other computers) and flies with it, switches the agent server on, writes the HTML report and the combined review, and shows
// Home, every Settings section, the new Certification tabs and every page, for >= 60 s
async function t25Tour() {
  const t0 = performance.now();
  const rep = { kind: "t25", errors: [], steps: [], pages: [], refused: [], agent_on: false, html: false, review: false, bench: null };
  const step = (x) => rep.steps.push([Date.now(), x]);
  const click = async (sel, name, ms) => {
    const b = [...document.querySelectorAll(sel)].find((x) => x.textContent.trim() === name && x.offsetParent);
    if (!b) throw new Error(`no ${name}`);
    b.click();
    await sleep(ms);
  };
  try {
    await api.post("/v1/examples/open", { id: "knsb-dual-deploy" });
    await project.refresh();
    const all = await jobs.start("project.solve", { module: "all" }, "/v1/project/solve");
    await Promise.race([all.done, sleep(300000)]);
    step(`example solved: ${all.state}`);
    // T30a (FLT-25): a test of the flight computer bench in the loop-back, to apogee; its process opens no connection either
    await api.post("/v1/bench/inputs", { inputs: { pad_s: 2, stop_after_s: 1, rules: [{ id: "apogee", event: "apogee", way: "text", text: "EVENT APOGEE" }] } });
    await go("bench");
    await window.__bench.reload();
    await window.__bench.run();
    for (let i = 0; i < 480 && window.__bench.state.running; i++) await sleep(250);
    await window.__bench.ended();
    const bt = window.__bench.state.last || {};
    rep.bench = { state: bt.state || null, lines: bt.lines || 0, events: (bt.events || []).map((x) => x.verdict) };
    step(`bench: ${rep.bench.state}, ${rep.bench.lines} lines, ${rep.bench.events.join(" ")}`);
    const list = await api.post("/v1/plugins/enable", { on: true });
    for (const f of list.files) await api.post("/v1/plugins/trust", { name: f.name, sha256: f.sha256 });
    await api.post("/v1/plugins/flight", { plugins: list.files.map((f) => ({ name: f.name })) });
    const fj = await jobs.start("project.solve", { module: "flight", force: true }, "/v1/project/solve");
    await Promise.race([fj.done, sleep(180000)]);
    await project.refresh();
    rep.refused = (((await api.get("/v1/flight/state")).result || {}).plugins || []).flatMap((x) => (x.refused || []).map((r) => r.what));
    step(`flight with ${list.files.length} plugin(s): ${fj.state}, ${rep.refused.length} tries refused`);
    rep.agent_on = (await api.post("/v1/agent/switch", { on: true })).on === true;
    step(`agent server on: ${rep.agent_on}`);
    rep.html = /\.html$/.test((await api.post("/v1/reports/export", { kind: "flight", format: "html" })).path || "");
    rep.review = /\.pdf$/.test((await api.post("/v1/reports/export", { kind: "full_review" })).path || "");
    await go("settings");
    for (const b of [...document.querySelectorAll(".settings-nav button")].map((x) => x.textContent.trim())) await click(".settings-nav button", b, 700);
    await go("certification");
    await sleep(800);
    for (const t of ["Document packs", "FMEA", "IREC checks"]) await click("[role=tab]", t, 1500);
    step("settings and certification shown");
    const ids = [...orderedPages("full"), "diagnostics"];
    let round = 0;
    while ((performance.now() - t0) / 1000 < 60 || round === 0) {
      for (const id of ids) {
        await go(id);
        if (!rep.pages.includes(id)) rep.pages.push(id);
        await sleep(round ? 300 : 900);
      }
      round += 1;
    }
    await api.post("/v1/agent/switch", { on: false });
    step("done");
  } catch (e) { rep.errors.push(String((e.info && e.info.message) || e.message || e)); }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  rep.external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { rep.net_requests = (await api.get("/v1/online/status")).net_log.requests; } catch (_) { rep.net_requests = null; }
  rep.duration_s = (performance.now() - t0) / 1000;
  await api.post("/v1/tour/report", rep);
}

export async function tour() {
  let kind = "pages";
  try { kind = (await api.get("/v1/status")).tour_kind || "pages"; } catch (_) { /* pages */ }
  if (kind === "download") return downloadTour();
  if (kind === "structures") return structuresTour();
  if (kind === "flight") return flightTour();
  if (kind === "mc") return mcTour();
  if (kind === "t17") return t17Tour();
  if (kind === "t18") return t18Tour();
  if (kind === "t23") return t23Tour();
  if (kind === "t25") return t25Tour();
  const t0 = performance.now();
  const visited = new Set();
  const errors = [];
  const log = [];
  const timeline = [];   // [epoch ms, step] of the first round, to line up with the capture's events
  const mark = (step) => timeline.push([Date.now(), step]);
  mark("tour start");
  addEventListener("error", (e) => errors.push(String(e.message)));
  try { await project.openDemo(); } catch (e) { errors.push(`demo project: ${e.message}`); }
  const ids = [...orderedPages("full"), "settings", "diagnostics", "gallery"];
  const lib = {};
  let rounds = 0;
  while ((performance.now() - t0) / 1000 < MIN_S || rounds === 0) {
    for (const id of ids) {
      await go(id);
      if (!rounds) mark(id);
      visited.add(id);
      await sleep(rounds ? 400 : 900);
      if (rounds === 0 && id === "gallery") { await galleryActions(log); mark("gallery actions done"); }
      if (rounds === 0 && id === "propellants") { await propellantActions(log, errors); mark("propellant actions done"); }
      if (rounds === 0 && id === "motor-library") { await motorLibraryActions(log, errors, lib); mark("motor library actions done"); }
      if (rounds === 0 && id === "solid") {
        try { await project.setInput("solid", "throat_diameter_m", 0.014); await project.undo(); log.push("solid edit + undo"); } catch (e) { errors.push(`edit: ${e.message}`); }
      }
    }
    rounds += 1;
    mark(`round ${rounds} done`);
  }
  const res = performance.getEntriesByType("resource").map((r) => r.name);
  const external = res.filter((u) => { try { return new URL(u).origin !== location.origin; } catch (_) { return false; } });
  try { lib.net_requests = (await api.get("/v1/online/status")).net_log.requests - (lib.net_requests_at_start || 0); } catch (_) { lib.net_requests = null; }
  await api.post("/v1/tour/report", { pages_visited: visited.size, pages: [...visited], rounds,
    duration_s: (performance.now() - t0) / 1000, errors, actions: log, resources: res.length, external, timeline_epoch_ms: timeline,
    online_enabled_at_start: lib.online_enabled_at_start, download_attempt: lib.download_attempt, net_requests: lib.net_requests });
}
