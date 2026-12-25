// Motor Library page (T10; UI_SPEC 5.8; UX-ML1 to ML3; MOT-01 to MOT-04; SET-06). The T6 layout:
// page header with state, filters on the left (UX-ML1), the results drawing sheet on the right.
//   Browse          the list (UX-ML2: name, class, diameter x length, total impulse, average thrust,
//                   sparkline, star) and the selected motor (UX-ML3: large curve, data table, licence
//                   and source, compare tray, "Use in flight")
//   Finder          every motor that fits the rocket, flown and ranked (T23a, UX-ML4; motor_finder.js), with its own filters on the left
//   Compare         up to 6 curves overlaid through the shared uPlot component (MOT-03)
//   Configurations  the project's motor configurations: stages, clusters, ejection delays including
//                   "plugged" (MOT-04); Solve shows the totals and the class of each cluster
// Every number comes from rocketstudio.motors through the sidecar (/v1/motors/*): the page sorts,
// filters and computes nothing. Import and re-index are cancellable jobs; the download runs only
// from the "Download ThrustCurve database" button, which shows only while Online data is ON.
import { h, icon, debounce } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, renderTopbar, pageWarnings } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { progress, warningsPanel } from "../components/feedback.js";
import { stateBadge, warningBadge } from "../components/badge.js";
import { tabError, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { project, pageState } from "../project.js";
import { browseTab } from "./motor_library_browse.js";
import { compareTab } from "./motor_library_compare.js";
import { configsTab } from "./motor_library_configs.js";
import { finderTab } from "./motor_finder.js";

const DIAMETERS = [13, 18, 24, 29, 38, 54, 75, 98];
const CLASSES = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O"];
const ORIGINS = [["project", "This project"], ["generic", "Generic"], ["user", "Imported"], ["thrustcurve", "ThrustCurve.org"], ["thrustcurve_bundled", "ThrustCurve.org (in the app)"]];
export const TRAY_MAX = 6;
const IMPORT_CHUNK_BYTES = 700000;

export function errText(e) {
  const i = (e && e.info) || {};
  return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`;
}

/** Read files the user picked as Base64 (exact bytes; the sidecar decodes the text itself). */
async function asBase64(file) {
  const buf = new Uint8Array(await file.arrayBuffer());
  let s = "";
  for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  return btoa(s);
}

export function motorLibraryPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i > 0 })]));
  const resultsHost = h("div.sheet-stack", Object.values(sheets));
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: resultsHost, onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);

  const S = { filters: { sort: "class" }, query: null, selected: null, tray: [], online: null, tab: p.tabs[0], job: null, warnings: [],
    perf: { switches: [] } };
  const ctx = { S, sheets, frame, reload: () => reload(), select: (k) => browse.select(k), refreshConfigs: () => configs.load(),
    tray: { add: (k) => trayAdd(k), remove: (k) => trayRemove(k) }, go: (t) => frame.setTab(p.tabs.indexOf(t)) };
  const browse = browseTab(ctx);
  const compare = compareTab(ctx);
  const configs = configsTab(ctx);
  const finder = finderTab(ctx);
  const tabs = { Browse: browse, Finder: finder, Compare: compare, Configurations: configs };

  // ------------------------------------------------------------------ filters (UX-ML1)
  const chipRow = h("div.ml-chips", { role: "group", "aria-label": "Motor diameter" });
  const chips = DIAMETERS.map((d) => {
    const b = h("button.ml-chip", { type: "button", dataset: { dia: String(d) }, "aria-pressed": "false" }, `${d} mm`);
    b.addEventListener("click", () => {
      const on = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", String(on));
      const set = new Set(S.filters.diameters_mm || []);
      (on ? set.add(d) : set.delete(d));
      S.filters.diameters_mm = [...set];
      reload();
    });
    return b;
  });
  chipRow.append(...chips);
  const classSel = (idSel, label, val) => {
    const s = h("select.text-field", { id: idSel, "aria-label": label }, h("option", { value: "" }, "any"), CLASSES.map((c) => h("option", { value: c }, c)));
    s.value = val || "";
    return s;
  };
  const cMin = classSel("ml-class-min", "Lowest impulse class"), cMax = classSel("ml-class-max", "Highest impulse class");
  cMin.addEventListener("change", () => { S.filters.class_min = cMin.value || null; reload(); });
  cMax.addEventListener("change", () => { S.filters.class_max = cMax.value || null; reload(); });
  const search = h("input.text-field", { id: "ml-search", type: "search", placeholder: "Designation, maker or propellant", spellcheck: "false", autocomplete: "off" });
  search.addEventListener("input", debounce(() => { S.filters.text = search.value; reload(); }, 150));
  const manSel = h("select.text-field", { id: "ml-maker", "aria-label": "Manufacturer" });
  manSel.addEventListener("change", () => { S.filters.manufacturers = manSel.value ? [manSel.value] : null; reload(); });
  const propSel = h("select.text-field", { id: "ml-propellant", "aria-label": "Propellant type" });
  propSel.addEventListener("change", () => { S.filters.propellants = propSel.value ? [propSel.value] : null; reload(); });
  const burnMin = numberInput({ label: "Burn time from", quantity: "time", value: null, inline: true, id: "ml-burn-min", min: 0,
    onCommit: (v) => { S.filters.burn_min_s = v; reload(); } });
  const burnMax = numberInput({ label: "Burn time to", quantity: "time", value: null, inline: true, id: "ml-burn-max", min: 0,
    onCommit: (v) => { S.filters.burn_max_s = v; reload(); } });
  const originSeg = segmented({ label: "Show", small: true, value: "all", options: [["all", "All"], ["mine", "My solved motors"], ["fav", "Starred"]],
    onChange: (v) => { S.filters.mine = v === "mine"; S.filters.favourites = v === "fav"; reload(); } });
  originSeg.id = "ml-show";
  const sortSel = h("select.text-field", { id: "ml-sort", "aria-label": "Sort by" },
    [["class", "Class"], ["impulse", "Total impulse"], ["thrust", "Average thrust"], ["burn", "Burn time"], ["diameter", "Diameter"], ["name", "Name"], ["origin", "Source"]]
      .map(([v, t]) => h("option", { value: v }, t)));
  sortSel.addEventListener("change", () => { S.filters.sort = sortSel.value; reload(); });
  const clearBtn = h("button.btn.small", { type: "button", id: "ml-clear", onclick: () => {
    S.filters = { sort: S.filters.sort };
    chips.forEach((b) => b.setAttribute("aria-pressed", "false"));
    cMin.value = cMax.value = manSel.value = propSel.value = search.value = "";
    burnMin.setValue(null); burnMax.setValue(null); originSeg.setValue("all");
    reload();
  } }, icon("x"), "Clear filters");
  const field = (label, el, forId) => h("div.field", h(forId ? "label.field-label" : "span.field-label", forId ? { for: forId } : {}, label), el);
  const filterCard = card({ title: "Filters", id: "ml-filters", collapsible: false, body: [
    field("Search", search, "ml-search"),
    field("Diameter", chipRow),
    h("div.ml-pair", field("Class from", cMin, "ml-class-min"), field("to", cMax, "ml-class-max")),
    field("Manufacturer", manSel, "ml-maker"), field("Propellant", propSel, "ml-propellant"),
    burnMin, burnMax, field("Show", originSeg), field("Sort by", sortSel, "ml-sort"), h("div.btn-row", clearBtn)] });

  // ------------------------------------------------------------------ add motors (import, download)
  const fileIn = h("input", { type: "file", accept: ".eng,.rse", multiple: true, hidden: true, id: "ml-import-file" });
  fileIn.addEventListener("change", () => { const fs = [...(fileIn.files || [])]; fileIn.value = ""; if (fs.length) importFiles(fs); });
  const jobHost = h("div.ml-job", { id: "ml-job" });
  const dlHost = h("div.ml-download", { id: "ml-download-host" });
  const addCard = card({ title: "Add motors", id: "ml-add", collapsible: false, body: [
    h("p.small.muted", "Import .eng (RASP) or .rse (RockSim) files; they are copied into your data folder. Your own solved motor and the generic examples are listed automatically."),
    h("div.btn-row", h("button.btn", { type: "button", id: "ml-import", onclick: () => fileIn.click() }, icon("folder-open"), "Import files…"),
      h("button.btn", { type: "button", id: "ml-reindex", onclick: () => runJob("motors.reindex", "/v1/motors/reindex", {}, "Re-reading the library") }, icon("rotate-ccw"), "Re-index"), fileIn),
    dlHost, jobHost] });
  finder.filterCard.hidden = true;
  inputsHost.append(filterCard, finder.filterCard, addCard);

  function renderDownload() {
    const on = !!(S.online && S.online.enabled);
    const tc = (S.online && S.online.sources && S.online.sources.thrustcurve) || {};
    dlHost.replaceChildren();
    // the ThrustCurve.org snapshot shipped with the app (with ThrustCurve.org's permission): no download needed to fly one
    const b = tc.bundled;
    if (b && b.records) {
      dlHost.append(h("p.small.ml-bundled", { id: "ml-bundled-note" }, icon("check"),
        ` ${b.records} ThrustCurve.org motors are included in the app (snapshot ${String(b.snapshot_utc || "").slice(0, 10)}, with ThrustCurve.org's permission)` +
        (b.shown ? "; each keeps the licence its contributor chose." : "; your own download replaces them.")));
    }
    if (!on) {
      dlHost.append(h("p.small.muted.ml-offline", { id: "ml-offline-note" }, icon("wifi-off"),
        " Online data is off: nothing leaves this computer. Turn it on in Settings > Online data to show the ThrustCurve.org download."));
      return;
    }
    const btn = h("button.btn", { type: "button", id: "ml-download", onclick: () => download() }, icon("download"), "Download ThrustCurve database");
    dlHost.append(h("div.btn-row", btn),
      h("p.small.muted", tc.files ? `${tc.files} files cached, last download ${tc.last_download_utc || "—"}. Each keeps the licence its contributor chose.`
        : "Downloads every ThrustCurve.org motor file (a minute or two; each press refreshes the whole copy), keeps each file's licence and source, and works offline afterwards."));
  }

  // ------------------------------------------------------------------ jobs (cancellable, UX-P6)
  async function runJob(kind, route, body, label) {
    if (S.job && !S.job.finished) { toast("info", "A library job is running", { message: "Wait for it or cancel it first" }); return null; }
    try {
      const hd = await jobs.start(kind, body, route);
      S.job = hd;
      const bar = progress({ label, onCancel: () => hd.cancel() });
      bar.id = "ml-progress";
      jobHost.replaceChildren(bar);
      hd.onUpdate((j) => {
        bar.update({ fraction: j.fraction, etaS: j.eta, message: j.message });
        if (j.finished) {
          jobHost.replaceChildren();
          if (j.state === "done") { setLastAction(`${label}: done`); reload(); }
          if (j.state === "cancelled") setLastAction(`${label}: cancelled, nothing stored`);
          if (j.state === "failed") toast("error", `${label} failed`, j.error || {});
          refreshOnline();
        }
      });
      return hd;
    } catch (e) { toastError(`${label} could not start`, e); return null; }
  }

  async function importFiles(files) {
    let uid = null, chunk = [], size = 0, n = 0;
    const flush = async () => {
      if (!chunk.length) return;
      const r = await api.post("/v1/motors/upload", uid ? { upload_id: uid, files: chunk } : { files: chunk });
      uid = r.upload_id;
      chunk = []; size = 0;
    };
    try {
      for (const f of files) {
        const b64 = await asBase64(f);
        if (size + b64.length > IMPORT_CHUNK_BYTES) await flush();
        chunk.push({ name: f.name, base64: b64 });
        size += b64.length;
        n++;
      }
      await flush();
    } catch (e) { toastError("The files could not be read", e); return null; }
    const hd = await runJob("motors.import", "/v1/motors/import", { upload_id: uid }, `Importing ${n} file${n === 1 ? "" : "s"}`);
    if (hd) hd.done.then((j) => {
      if (j.state === "done" && j.result) {
        const r = j.result;
        toast(r.error_count ? "warning" : "success", `${r.added} motors imported`,
          { message: `${r.files} files, ${r.duplicates} already in the library, ${r.error_count} not readable${r.errors && r.errors[0] ? `: ${r.errors[0].name}: ${r.errors[0].message}` : ""}` });
      }
    });
    return hd;
  }

  async function download() {
    try {
      const r = await api.post("/v1/online/download", { button: "thrustcurve.download" });
      setLastAction("Download started from the button (Online data is on)");
      return attachDownload(r.job_id);
    } catch (e) { toastError("The download did not start", e); return null; }
  }

  function attachDownload(jobId) {
    const bar = progress({ label: "Downloading from ThrustCurve.org", onCancel: () => api.del(`/v1/jobs/${jobId}`).catch(() => {}) });
    bar.id = "ml-progress";
    jobHost.replaceChildren(bar);
    const t = setInterval(async () => {
      try {
        const j = await api.get(`/v1/jobs/${jobId}`);
        bar.update({ fraction: j.progress, message: j.message });
        if (["done", "failed", "cancelled"].includes(j.state)) {
          clearInterval(t);
          jobHost.replaceChildren();
          if (j.state === "done") { toast("success", "ThrustCurve.org files downloaded", { message: `${j.result.files} files with their licences` }); reload(); }
          if (j.state === "failed") toast("error", "The download failed; nothing was stored", j.error || {});
          if (j.state === "cancelled") setLastAction("Download cancelled; nothing was stored");
          refreshOnline();
        }
      } catch (_) { /* next tick */ }
    }, 500);
    return jobId;
  }

  // ------------------------------------------------------------------ data
  let seq = 0;
  async function reload() {
    const my = ++seq;
    try {
      const q = await api.post("/v1/motors/query", { filters: S.filters });
      if (my !== seq) return;
      S.query = q;
      fillSelect(manSel, q.facets.manufacturers, S.filters.manufacturers);
      fillSelect(propSel, q.facets.propellants, S.filters.propellants);
      for (const t of Object.values(tabs)) t.dirty = true;
      await showCurrent();
    } catch (e) {
      tabError(sheets.Browse, `The motor library could not be read: ${errText(e)}`);
    }
  }
  function fillSelect(sel, facet, want) {
    const cur = (want && want[0]) || "";
    sel.replaceChildren(h("option", { value: "" }, "any"), ...Object.entries(facet || {}).map(([k, n]) => h("option", { value: k }, `${k} (${n})`)));
    sel.value = cur;
  }
  async function refreshOnline() {
    try { S.online = await api.get("/v1/online/status"); } catch (_) { S.online = null; }
    renderDownload();
  }

  function trayAdd(key) {
    if (S.tray.includes(key)) return true;
    if (S.tray.length >= TRAY_MAX) { toast("warning", "The compare tray is full", { message: `It holds ${TRAY_MAX} motors`, fix: "Remove one first" }); return false; }
    S.tray.push(key);
    compare.dirty = true;
    // the tray names its motors even when they are not among the rows loaded on screen
    S.trayNames = S.trayNames || {};
    const known = S.query && S.query.records.find((x) => x.key === key);
    if (known) S.trayNames[key] = known.designation;
    else if (!S.trayNames[key]) {
      api.post("/v1/motors/record", { key }).then((r) => { S.trayNames[key] = r.stats.designation; browse.renderTray(); }).catch(() => {});
    }
    browse.renderTray();
    renderTopbar();
    return true;
  }
  function trayRemove(key) {
    S.tray = S.tray.filter((k) => k !== key);
    compare.dirty = true;
    browse.renderTray();
  }

  // ------------------------------------------------------------------ state
  function renderBadges(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    const why = ((st && st.modules.motor_library) || {}).why || [];
    const warn = [...S.warnings.map((w) => ({ severity: "warning", what: w, why: "reported by the motor configurations" })),
      ...why.map((w) => ({ severity: "note", what: `motor configurations: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))];
    stateRow.append(pageWarnings(id, warn.length, () => openDrawer("warnings", warningsPanel({ warnings: warn,
      methods: ["Numbers of every curve by the trapezoid rule from its own points (rocketstudio.motors.curve)", "Class letter: rocketstudio.units.motor_class (PLAN 8.2)",
        "Cluster thrust = count x motor thrust; stage and configuration totals add the clusters"],
      leftOut: ["thrust misalignment and ignition spread within a cluster", "nozzle erosion and temperature effects of library files", "staging (the Flight page flies the stages)"] }))));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale" && S.tab === "Configurations");
  }

  async function showCurrent() {
    const t = tabs[S.tab];
    if (!t) return;
    if (t.dirty) {
      t.dirty = false;
      const sheet = sheets[S.tab];
      try { await t.load(); tabError(sheet, null); } catch (e) { t.dirty = true; tabError(sheet, `This tab could not be read: ${errText(e)}`); }
    }
    if (t.onShow) t.onShow();
  }
  function showTab(t) {
    S.tab = t;
    pg.tab = t;
    for (const [name, el] of Object.entries(sheets)) el.hidden = name !== t;
    filterCard.hidden = t === "Finder";
    finder.filterCard.hidden = t !== "Finder";
    showCurrent().catch((e) => toastError("The Motor Library could not update", e));
    renderBadges(project.status);
    renderTopbar();
  }

  let lastRev = -1;
  pg.onState = (st) => {
    if (!st) return;
    if (st.revision !== lastRev) {
      lastRev = st.revision;
      configs.dirty = true;
      finder.dirty = true;
      reload();
    }
    renderBadges(st);
  };
  pg.onVisible = (on) => { if (on) { pg.onState(project.status); refreshOnline(); } };

  // ------------------------------------------------------------------ primary (MOT-04: solve the configurations)
  Object.defineProperty(pg, "primary", { get() {
    if (S.tab === "Finder") {                                                    // T23a: this tab's own action
      const q = finder.state.q;
      return q && q.to_fly ? { text: "Find motors", run: async () => { const hd = await finder.run(); if (!hd) throw new Error("the finder did not start"); return hd; } }
        : { text: "Find motors", disabled: true, reason: q ? "Every motor of this list has been flown" : "The finder needs a rocket with a motor mount" };
    }
    const st = project.status;
    const has = st && st.modules.motor_library;
    const s = pageState(p.modules);
    const text = s === "stale" ? "Solve again" : "Solve configurations";
    if (!has) return { text, disabled: true, reason: "No motor configuration yet: pick a motor and press Use in flight" };
    return { text, run: () => jobs.start("project.solve", { module: "motor_library" }, "/v1/project/solve") };
  } });

  pg.ready = Promise.all([reload(), refreshOnline()]).then(() => renderTopbar());
  pg.test = { state: S, browse, finder, compare, configs, reload, importFiles, runJob, refreshOnline, trayAdd };
  return pg;
}
