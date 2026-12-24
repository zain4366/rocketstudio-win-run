// Home (minimal until T25: hero with engine versions and "Offline ready" (UX-H1), the project strip with the rocket and motor and
// their solve state (UX-H2, HOME-03 minimal), workflow lanes (UX-H3), recent projects and the examples gallery (UX-H4, HOME-02;
// T18 SH-09)), Settings (Appearance and Units sections for T6:
// UX-T1, T2, T7, T8, reduce motion, SET-01 units; the rest arrives in T25) and Diagnostics (QA-03:
// engine state, local crash log, "Copy diagnostic info").
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { PAGES, GROUPS, ENGINE_LABELS, visibleIn } from "../nav.js";
import { prefs, set as setPrefs, THEMES, ACCENTS, ZOOMS, onPrefs } from "../prefs.js";
import { segmented } from "../components/inputs.js";
import { card } from "../components/card.js";
import { emptyState, progress } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { toast, toastError } from "../components/toast.js";
import { kpi } from "../components/kpi.js";
import { shell, setLastAction } from "../shell.js";
import { project, onProject, openDemo, newProject, openExample, openRecent, pageState as pageStateOf, STATE_TEXT } from "../project.js";
import { unitTable } from "../format.js";

// Home (UX-H1..H3 layout; filled in T25): the project strip with the headline numbers, then the
// workflow in pipeline order. The order is real: a motor feeds the rocket, the rocket feeds the
// flight, the flight feeds fly day, and a change upstream marks everything after it Stale.
const LANES = [
  ["Propulsion", "Make or pick the motor", ["propellants", "solid", "hybrid", "liquid", "nozzle", "test-data", "motor-library"]],
  ["Vehicle", "Build the rocket around it", ["designer", "aero", "structures"]],
  ["Flight", "Fly it, many times", ["flight", "monte-carlo", "optimize"]],
  ["Fly day", "Get it signed off", ["certification", "flight-card"]],
];
const MORE = ["flowfield", "reports", "explorer"];
const SHORT = {
  propellants: "Isp, c* and flame temperature", liquid: "Pressure-fed engine sizing", solid: "Grains, ballistics, burnback",
  hybrid: "Regression law and blowdown feed", nozzle: "Contour and export", "test-data": "Reduce and calibrate static fires",
  "motor-library": "Commercial and your own motors", designer: "Components, CG, CP, stability", aero: "Normal force and drag",
  structures: "Loads, flutter, recovery", flight: "Rail to landing, 6-DOF", "monte-carlo": "Dispersion and landing ellipses",
  optimize: "Vehicle and motor optimisation", certification: "Level rules and checklist", "flight-card": "Pre-launch card for the RSO",
  flowfield: "2-D CFD on the GPU", reports: "PDF design reports", explorer: "Runs, provenance, design diff",
};
const HEADLINE = [["Total impulse", "solid"], ["Isp vacuum", "propellants"], ["Apogee", "flight"], ["Stability margin", "designer"], ["Landing distance", "monte-carlo"]];

function laneRow(id, mode) {
  const p = PAGES[id];
  if (!visibleIn(mode, id)) return null;
  const st = pageStateOf(p.modules);
  const stText = st ? (STATE_TEXT[st] || st) : "no solver";
  return h("a.lane-item", { href: `#/${id}`, "aria-label": `${p.title} — ${stText}` },
    h("span.lane-icon", icon(p.icon, "nav")),
    h("span.lane-text", h("span.lane-title", p.title), h("span.lane-purpose", SHORT[id] || "")),
    h(`span.lane-state.${st || "none"}`, h("span.lane-dot", { "aria-hidden": "true" }), stText));
}

export function homePage() {
  const name = h("h1.project-name", "Untitled");
  const meta = h("div.project-meta");
  const engines = h("ul.engine-list", { "aria-label": "Engines" });
  const headline = h("div.kpi-row.home-kpis", HEADLINE.map(([label]) => kpi({ label, value: null, kind: "ratio" })));
  const lanes = h("ol.lanes", { "aria-label": "Workflow" });
  const more = h("div.more-row");
  const hero = h("div.home-hero", { id: "home-hero" });
  const current = h("div.home-current", { id: "home-current", "aria-label": "Current rocket and motor" });
  const recentList = h("ul.home-recent", { id: "home-recent", "aria-label": "Recent projects" });
  const exGrid = h("div.ex-grid", { id: "home-examples", role: "list", "aria-label": "Examples" });
  let examples = null;
  let recents = null;
  async function openEx(x) {
    try {
      await openExample(x.id);
      setLastAction(`Opened the example ${x.title}`);
      toast("success", "Example opened", { message: "Inputs only: press Solve on a page (Ctrl+Enter) to solve it. Help > Tutorials walks you through it." });
      location.hash = `#/${x.modules && x.modules.includes("solid") ? "solid" : "designer"}`;
    } catch (e) { toastError("Could not open the example", e); }
  }
  async function loadLists() {
    try { examples = (await api.get("/v1/examples")).examples; } catch (_) { examples = []; }
    try { recents = (await api.get("/v1/recent")).recent; } catch (_) { recents = []; }
    renderLists();
  }
  function renderLists() {
    exGrid.replaceChildren(...(examples || []).map((x) => h("button.ex-card", { type: "button", role: "listitem", id: `home-ex-${x.id}`, dataset: { example: x.id },
      "aria-label": `Open example: ${x.title} (${x.difficulty}, ${x.level})`, onclick: () => openEx(x) },
      h("span.ex-head", h("span.ex-title", x.title), h(`span.badge.neutral.ex-diff.${x.difficulty}`, x.difficulty)),
      h("span.ex-desc", x.description),
      h("span.ex-meta", h("span", `Level ${x.level}`), h("span", x.motor || ""), (x.third_party || []).length ? h("span.muted", "Includes cited data (see its tutorial)") : null))));
    if (!examples || !examples.length) exGrid.replaceChildren(h("p.muted", "No examples found in this installation."));
    const rs = (recents || []).filter((r) => r.exists);
    recentList.replaceChildren(...(rs.length ? rs.map((r, i) => h("li", h("button.link-btn.recent-item", { type: "button", id: `home-recent-${i}`, dataset: { path: r.path },
      title: r.path, onclick: async () => {
        try { await openRecent(r.path); setLastAction(`Opened ${r.name}`); loadLists(); } catch (e) { toastError("Could not open the project", e); }
      } }, icon("file-text"), h("span.recent-name", r.name), h("span.recent-path.muted.mono", r.path), h("span.recent-time.muted", (r.time_utc || "").replace("T", " ").replace("Z", " UTC")))))
      : [h("li.muted", "No recent projects yet. Projects you open from a file or save appear here.")]));
  }
  const el = h("div.home",
    hero,
    h("section.project-strip", { "aria-label": "Project" },
      h("div.project-head",
        h("div.project-ident", name, meta),
        h("div.project-actions",
          h("button.btn", { type: "button", id: "home-new", onclick: () => import("./wizard.js").then((m) => m.openWizard()).catch((e) => toastError("Could not open the wizard", e)) }, icon("plus"), "New project…"),
          h("button.btn", { type: "button", onclick: () => { const f = document.querySelector('#topbar input[type="file"]'); if (f) f.click(); } }, icon("folder-open"), "Open…"),
          h("button.btn.primary", { type: "button", onclick: () => openDemo().then(() => setLastAction("Opened the gallery demo project")).catch((e) => toastError("Could not open the demo", e)) }, icon("rocket"), "Open the demo project"))),
      headline, current, engines),
    h("div.home-two",
      h("section.home-sec", { "aria-labelledby": "home-ex-h" }, h("h2.home-h#home-ex-h", "Examples"),
        h("p.small.muted", "Ready-to-solve projects with a tutorial each (Help > Tutorials). They open as new, unsaved projects."), exGrid),
      h("section.home-sec", { "aria-labelledby": "home-recent-h" }, h("h2.home-h#home-recent-h", "Recent projects"), recentList)),
    h("h2.home-h", "Workflow"),
    lanes,
    h("h2.home-h", "Also here"),
    more);
  function render() {
    const st = project.status;
    const mode = (st && st.mode) || "full";
    name.textContent = (st && st.name) || "Untitled";
    meta.replaceChildren(...(st ? [["File", st.path || "not saved yet"], ["Changes", st.dirty ? "unsaved" : "saved"],
      ["Mode", mode === "simple" ? "Simple" : "Full"], ["Revision", String(st.revision)]] : [["Project", "starting"]])
      .map(([k, v]) => h("span.meta-item", h("span.meta-k", k), h("span.meta-v", v))));
    engines.replaceChildren(...["thermo", "flight"].map((n) => {
      const e = shell.engines[n] || {};
      const v = n === "thermo" ? (e.info && e.info.cea_version && `NASA CEA ${e.info.cea_version}`) : (e.info && e.info.rocketpy && `RocketPy ${e.info.rocketpy}`);
      const state = e.state === "ready" ? "ready" : e.state === "error" ? "unavailable" : "starting…";
      return h(`li.engine-item.${e.state || "starting"}`, h("span.lane-dot", { "aria-hidden": "true" }), `${ENGINE_LABELS[n]}${v ? ` (${v})` : ""}: ${state}`);
    }), h("li.engine-item.ready", h("span.lane-dot", { "aria-hidden": "true" }), "Nothing leaves this computer"));
    const app = (shell.app || {});
    const badge = (label, v) => h("span.ver-badge", h("span.muted", label), h("span.mono", v || "…"));
    const th = shell.engines.thermo || {}, fl = shell.engines.flight || {};
    const stateText = (e) => (e.state === "error" ? "unavailable" : e.state === "ready" ? "ready" : "starting…");
    hero.replaceChildren(h("div.hero-text", h("h1.hero-name", app.name || document.title || ""), h("p.hero-sub", "Design, solve and fly rockets on this computer: motors, rocket, aerodynamics, recovery, flight and fly-day paperwork.")),
      h("div.hero-badges", { id: "home-badges" }, badge("App", app.version), badge("Thermochemistry", th.info && th.info.cea_version ? `NASA CEA ${th.info.cea_version}` : stateText(th)),
        badge("Flight", fl.info && fl.info.rocketpy ? `RocketPy ${fl.info.rocketpy}` : stateText(fl)), badge("Own solvers", app.version),
        h("span.pill.success#home-offline", { title: "The app computes everything here; nothing is sent off this computer (Help > About)" }, icon("shield-check"), "Offline ready")));
    const mods = (st && st.modules) || {};
    const cur = (label, page, modsOf, text) => {
      const s2 = pageStateOf(modsOf) || "absent";
      return h("a.home-cur-item", { href: `#/${page}`, "aria-label": `${label}: ${text}, ${STATE_TEXT[s2] || s2}` }, h("span.muted.small", label), h("span", text),
        h(`span.lane-state.${s2}`, h("span.lane-dot", { "aria-hidden": "true" }), STATE_TEXT[s2] || (s2 === "absent" ? "not started" : s2)));
    };
    current.replaceChildren(
      cur("Rocket", "designer", ["design"], mods.design ? (st.name || "Rocket") : "no rocket yet"),
      cur("Motor", mods.solid ? "solid" : "motor-library", mods.solid ? ["solid"] : ["motor_library"], mods.solid ? "own solid motor" : (mods.motor_library ? "library motor" : "no motor yet")),
      cur("Flight", "flight", ["flight"], mods.flight ? "flight set up" : "not set up"));
    lanes.replaceChildren(...LANES.map(([title, sub, ids], i) => {
      const rows = ids.map((id) => laneRow(id, mode)).filter(Boolean);
      if (!rows.length) return null;
      return h("li.lane", h("div.lane-head", h("span.lane-num", String(i + 1)), h("div", h("h3.lane-name", title), h("p.lane-sub", sub))), h("div.lane-list", rows));
    }).filter(Boolean));
    more.replaceChildren(...MORE.map((id) => laneRow(id, mode)).filter(Boolean));
  }
  render();
  loadLists();
  onProject(render);
  const t = setInterval(() => { if (el.isConnected && !el.closest("[hidden]")) render(); }, 1500);
  void t;
  const pg = { el, onVisible: (on) => { if (on) { render(); loadLists(); } }, reload: loadLists, state: () => ({ examples, recents }) };
  window.__home = pg;
  return pg;
}

// SET-06 Online data (T10; ADR-003, ADR-010): the master switch (OFF by default), the per-source
// Download button (only while ON), what is cached with its licences, and what was sent.
function onlineData() {
  const host = h("div.online-data", { id: "set-online-panel" });
  let jobTimer = null;
  async function render() {
    let s;
    try { s = await api.get("/v1/online/status"); } catch (e) { host.replaceChildren(h("p", "Online data status unavailable: ", e.message)); return; }
    const sw = segmented({ label: "Online data", options: [["off", "Off"], ["on", "On"]], value: s.enabled ? "on" : "off", onChange: async (v) => {
      try { await api.put("/v1/online/settings", { enabled: v === "on" }); setLastAction(`Online data ${v === "on" ? "on" : "off"}`); } catch (e) { toastError("Could not change Online data", e); }
      render();
    } });
    sw.id = "set-online";
    const tc = s.sources.thrustcurve || {};
    const lic = Object.entries(tc.licence_counts || {}).map(([k, n]) => `${k} ${n}`).join(", ") || "—";
    const dlBtn = s.enabled ? h("button.btn.primary", { type: "button", id: "set-online-download", onclick: async () => {
      try {
        const r = await api.post("/v1/online/download", { button: "thrustcurve.download" });
        setLastAction("Download started from the button");
        watch(r.job_id);
      } catch (e) { toastError("The download did not start", e); }
    } }, icon("download"), s.buttons["thrustcurve.download"].label) : null;
    const clearBtn = h("button.btn", { type: "button", id: "set-online-clear", disabled: tc.files ? null : true, onclick: async () => {
      try { await api.post("/v1/online/clear-cache", { source: "thrustcurve" }); setLastAction("Downloaded files removed"); render(); } catch (e) { toastError("Could not remove the files", e); }
    } }, icon("trash"), "Remove downloaded files");
    const log = s.net_log || {};
    const jobRow = h("div#set-online-job");
    host.replaceChildren(
      card({ title: "Online data", collapsible: false, body: [
        h("div.field", h("span.field-label", "Master switch (SET-06)"), sw),
        h("p.small.muted", s.note),
        h("p.small", s.enabled ? "On: the Download buttons below and in the Motor Library are shown. Nothing is sent until you press one."
          : "Off: the app sends nothing off this computer, and no Download button is shown.")] }),
      card({ title: "ThrustCurve.org motor files", collapsible: false, body: [
        h("dl.inspector-dl", [["Host", s.buttons["thrustcurve.download"].hosts.join(", ")], ["Files cached", String(tc.files || 0)], ["Size", `${((tc.bytes || 0) / 1e6).toFixed(2)} MB`],
          ["Last download", tc.last_download_utc || "never"], ["Licences", lic], ["Decision", s.buttons["thrustcurve.download"].adr]].flatMap(([k, v]) => [h("dt", k), h("dd", v)])),
        h("p.small.muted", "Each file keeps the licence its contributor chose. Public Domain and Free Usage files may be shared under their licence; Other and Unknown are for your own use. Nothing is bundled with the app."),
        h("div.btn-row", dlBtn, clearBtn), jobRow] }),
      card({ title: "What was sent", collapsible: false, body: h("dl.inspector-dl", { id: "set-online-log" },
        [["Requests", String(log.requests || 0)], ["Hosts", (log.hosts || []).join(", ") || "none"], ["Bytes sent", String(log.bytes_sent || 0)],
          ["Bytes received", String(log.bytes_received || 0)], ["Last request", log.last_utc || "—"]].flatMap(([k, v]) => [h("dt", k), h("dd", v)])) }));
  }
  function watch(jobId) {
    clearInterval(jobTimer);
    const bar = progress({ label: "Downloading from ThrustCurve.org", onCancel: () => api.del(`/v1/jobs/${jobId}`).catch(() => {}) });
    const row = document.getElementById("set-online-job");
    if (row) row.replaceChildren(bar);
    jobTimer = setInterval(async () => {
      try {
        const j = await api.get(`/v1/jobs/${jobId}`);
        bar.update({ fraction: j.progress, message: j.message });
        if (["done", "failed", "cancelled"].includes(j.state)) {
          clearInterval(jobTimer);
          if (j.state === "failed") toast("error", "The download failed; nothing was stored", j.error || {});
          if (j.state === "done") toast("success", "ThrustCurve.org files downloaded", { message: `${j.result.files} files with their licences` });
          render();
        }
      } catch (_) { /* next tick */ }
    }, 500);
  }
  render();
  return [host];
}

// SET-09 Safety checks (T14): the limits of every safety guideline (PLAN 8.8 defaults), each check on or off, saved with
// the open project (settings.safety, only what differs from the defaults). Structures & Recovery's Safety checks tab and
// the Rocket Designer's stability bar read them. The sidecar checks every value; the page compares nothing.
const LIMIT_FIELDS = {
  stability: [["min_cal", "Warn below", "cal"], ["max_cal", "Warn above", "cal"]], rail_exit: [["min_m_s", "At least", "m/s"]],
  thrust_weight: [["min", "At least", ""]], max_mach: [["warn_above", "Warn above (method change)", ""], ["ceiling", "Your ceiling", ""]],
  max_q: [["max_Pa", "At most", "Pa"]], main_descent: [["min_m_s", "From", "m/s"], ["max_m_s", "To", "m/s"]],
  drogue_descent: [["min_m_s", "From", "m/s"], ["max_m_s", "To", "m/s"]], landing_ke: [["max_J", "At most per part", "J"]],
  main_deploy_speed: [["max_m_s", "At most", "m/s"]], altitude_ceiling: [["max_m", "Site ceiling", "m"]], motor_class: [],
};

function safetyChecks() {
  const host = h("div.safety-limits", { id: "set-safety-panel" });
  async function patch(body, what) {
    try { const r = await api.post("/v1/safety/limits", body); setLastAction(what); render(r); }
    catch (e) { toastError("The limit was not changed", e.info || { message: e.message }); render(); }
  }
  async function render(given) {
    let L;
    try { L = given || await api.get("/v1/safety/limits"); } catch (e) { host.replaceChildren(h("p", "Safety limits unavailable: ", e.message)); return; }
    const focus = sessionStorage.getItem("rs-settings-focus");
    sessionStorage.removeItem("rs-settings-focus");
    const rows = Object.keys(L.defaults).map((cid) => {
      const r = L.resolved[cid];
      const on = h("input", { type: "checkbox", id: `set-lim-${cid}-on`, checked: r.enabled });
      on.addEventListener("change", () => patch({ patch: { [cid]: { enabled: on.checked } } }, `${L.titles[cid]} ${on.checked ? "on" : "off"}`));
      const fields = (LIMIT_FIELDS[cid] || []).map(([f, label, unit]) => {
        const i = h("input.num-field", { id: `set-lim-${cid}-${f}`, type: "text", value: r[f] === null || r[f] === undefined ? "" : String(r[f]),
          placeholder: L.defaults[cid][f] === null ? "not set" : String(L.defaults[cid][f]), "aria-label": `${L.titles[cid]}: ${label}${unit ? ` (${unit})` : ""}` });
        i.addEventListener("change", () => {
          const t = i.value.trim();
          const v = t === "" ? null : Number(t);
          if (v !== null && !Number.isFinite(v)) { toast("error", "Enter a number (or leave it empty: not set)"); i.value = r[f] ?? ""; return; }
          patch({ patch: { [cid]: { [f]: v === null && L.defaults[cid][f] !== null ? L.defaults[cid][f] : v } } }, `${L.titles[cid]}: ${label} ${t || "not set"}`);
        });
        return h("label.inline-field", `${label}${unit ? ` (${unit})` : ""}`, i);
      });
      if (cid === "motor_class") {
        const lev = h("select.text-field", { id: "set-lim-motor_class-level", "aria-label": "Flyer's certification level" },
          h("option", { value: "" }, "Not chosen"), ...L.levels.map((x) => h("option", { value: x }, x === "none" ? "No certification" : x)));
        lev.value = r.level || "";
        lev.addEventListener("change", () => patch({ patch: { motor_class: { level: lev.value || null } } }, `Level ${lev.value || "not chosen"}`));
        const top = h("select.text-field", { id: "set-lim-motor_class-max_class", "aria-label": "Highest motor class" },
          h("option", { value: "" }, "From the level"), ...[...L.classes].map((c) => h("option", { value: c }, c)));
        top.value = r.max_class || "";
        top.addEventListener("change", () => patch({ patch: { motor_class: { max_class: top.value || null } } }, `Highest class ${top.value || "from the level"}`));
        fields.push(h("label.inline-field", "Level", lev), h("label.inline-field", "Highest class", top),
          h("span.muted.small", `By level: ${Object.entries(r.by_level).map(([k, v]) => `${k} ${v}`).join(", ")}. Check your organisation's current rules.`));
      }
      return h(`div.sl-row${focus === cid ? ".focus" : ""}`, { dataset: { check: cid } }, h("label", { for: on.id }, h("b", L.titles[cid])), h("span", on), h("div.sl-fields", fields));
    });
    host.replaceChildren(card({ title: "Safety checks (SET-09)", collapsible: false, body: [
      h("p.small", `${L.guidance}. Defaults are PLAN 8.8's common guidelines; change them to your club's or competition's limits. `,
        "They are saved with the open project; an empty field means not set (the check shows n/a)."),
      ...rows,
      h("div.btn-row", h("button.btn", { type: "button", id: "set-lim-reset", onclick: () => patch({ reset: true }, "Safety limits reset to the defaults") },
        icon("rotate-ccw"), "Reset section"))] }));
    const f = focus && host.querySelector(`[data-check="${focus}"] input, [data-check="${focus}"] select`);
    if (f) f.focus();
  }
  render();
  onProject(() => { if (host.isConnected) render(); });
  return [host];
}

// SET-04 Launch site defaults (T15): the site and rail a new project's launch environment starts from (a user preference, kept by
// the sidecar: GET/POST /v1/flight/site_default). The open project keeps its own site (Flight page, Structures & Recovery).
const SITE_FIELDS = [["elevation_m", "Elevation (m above sea level)", -500, 9000], ["latitude_deg", "Latitude (deg)", -90, 90],
  ["longitude_deg", "Longitude (deg)", -180, 180], ["rail_length_m", "Rail length (m)", 0, 30], ["inclination_deg", "Rail inclination (deg, 90 = vertical)", 30, 90],
  ["heading_deg", "Rail heading (deg from North)", 0, 360]];

function launchSite() {
  const host = h("div.site-defaults", { id: "set-site-panel" });
  async function render(given) {
    let r;
    try { r = given || await api.get("/v1/flight/site_default"); } catch (e) { host.replaceChildren(h("p", "Launch-site default unavailable: ", e.message)); return; }
    const d = r.default || {};
    const inputs = SITE_FIELDS.map(([k, label, lo, hi]) => {
      const i = h("input.num-field", { id: `set-site-${k}`, type: "text", value: d[k] === undefined || d[k] === null ? "" : String(d[k]), placeholder: "not set",
        "aria-label": label });
      return { k, lo, hi, i, el: h("div.field", h("label.field-label", { for: i.id }, label), h("div.num-input", i), h("div.field-msg.muted", `${lo} to ${hi}; blank = the app's default`)) };
    });
    const save = async () => {
      const out = {};
      for (const f of inputs) {
        const t = f.i.value.trim();
        if (!t) continue;
        const v = parseFloat(t);
        if (!Number.isFinite(v) || v < f.lo || v > f.hi) { toast("error", `${f.k}: enter ${f.lo} to ${f.hi}`); return; }
        out[f.k] = v;
      }
      try { const res = await api.post("/v1/flight/site_default", { default: out }); setLastAction("Launch-site default saved"); render(res); }
      catch (e) { toast("error", "Launch-site default not saved", e.info || { message: e.message }); }
    };
    host.replaceChildren(card({ title: "Launch site defaults (SET-04)", collapsible: false, body: [
      h("p.muted", r.note ? r.note.charAt(0).toUpperCase() + r.note.slice(1) : ""), ...inputs.map((f) => f.el), h("p.muted.small", "Atmosphere: ISA 1976 (custom CSV atmospheres are set per project on the Flight page)."),
      h("div.btn-row", h("button.btn.primary", { type: "button", id: "set-site-save", onclick: save }, icon("save"), "Save default"),
        h("button.btn", { type: "button", id: "set-site-reset", onclick: async () => { const res = await api.post("/v1/flight/site_default", { default: null }); setLastAction("Launch-site default cleared"); render(res); } },
          icon("rotate-ccw"), "Reset section"))] }));
  }
  render();
  return [host];
}

export function settingsPage() {
  const sections = ["Appearance", "Units", "Solvers", "Launch site defaults", "Libraries & data folder", "Online data", "GPU", "Reports", "Safety checks", "Shortcuts", "Advanced"];
  const panel = h("div.settings-panel");
  const nav = h("nav.settings-nav", { "aria-label": "Settings sections" });
  let current = "Appearance";
  function show(name) {
    current = name;
    nav.querySelectorAll("button").forEach((b) => b.setAttribute("aria-current", String(b.textContent === name)));
    panel.replaceChildren(...(name === "Appearance" ? appearance() : name === "Units" ? units() : name === "Online data" ? onlineData()
      : name === "Safety checks" ? safetyChecks() : name === "Launch site defaults" ? launchSite() : [card({ title: name, collapsible: false,
        body: h("p.muted", "This section arrives with the full Settings page (T25, SET-01..SET-09).") })]));
  }
  sections.forEach((s) => nav.append(h("button", { type: "button", onclick: () => show(s) }, s)));
  const el = h("div.settings", nav, panel);
  const wanted = () => { const s = sessionStorage.getItem("rs-settings-section"); sessionStorage.removeItem("rs-settings-section"); return s; };
  show(wanted() || current);
  onPrefs(() => { if (current === "Units") show("Units"); });
  return { el, show, onVisible: (on) => { if (!on) return; const s = wanted(); if (s) show(s); } };
}

function appearance() {
  const theme = segmented({ label: "Theme", options: THEMES, value: prefs.theme, onChange: (v) => { setPrefs({ theme: v }); setLastAction(`Theme: ${v}`); } });
  theme.id = "set-theme";
  const sw = h("div.swatches", { role: "radiogroup", "aria-label": "Accent colour" });
  const swatches = ACCENTS.map(([v, label]) => {
    const b = h("button.swatch", { type: "button", role: "radio", "aria-label": label, "aria-checked": String(prefs.accent === v), tabindex: prefs.accent === v ? "0" : "-1", dataset: { accent: v } });
    b.addEventListener("click", () => pick(v));
    return b;
  });
  const colours = { blue: "#3B82F6", teal: "#14B8A6", violet: "#8B5CF6", orange: "#F97316", green: "#22C55E" };
  swatches.forEach((b) => { b.style.background = colours[b.dataset.accent]; });
  function pick(v) {
    setPrefs({ accent: v }); setLastAction(`Accent: ${v}`);
    swatches.forEach((b) => { const on = b.dataset.accent === v; b.setAttribute("aria-checked", String(on)); b.tabIndex = on ? 0 : -1; if (on) b.focus(); });
  }
  sw.addEventListener("keydown", (e) => {
    const i = ACCENTS.findIndex(([v]) => v === prefs.accent);
    if (e.key === "ArrowRight" || e.key === "ArrowDown") { e.preventDefault(); pick(ACCENTS[(i + 1) % ACCENTS.length][0]); }
    if (e.key === "ArrowLeft" || e.key === "ArrowUp") { e.preventDefault(); pick(ACCENTS[(i - 1 + ACCENTS.length) % ACCENTS.length][0]); }
  });
  sw.append(...swatches);
  const zoom = h("select.text-field", { "aria-label": "UI zoom", id: "set-zoom" }, ZOOMS.map((z) => h("option", { value: String(z), selected: Math.abs(z - prefs.zoom) < 1e-6 || null }, `${Math.round(z * 100)} %`)));
  zoom.style.width = "auto";
  zoom.addEventListener("change", () => setPrefs({ zoom: parseFloat(zoom.value) }));
  const density = segmented({ label: "Density", options: [["comfortable", "Comfortable"], ["compact", "Compact"]], value: prefs.density, onChange: (v) => setPrefs({ density: v }) });
  const motion = h("input", { type: "checkbox", id: "set-motion", checked: prefs.reduce_motion || null });
  motion.addEventListener("change", () => setPrefs({ reduce_motion: motion.checked }));
  const preview = h("div.mini-preview", { "aria-label": "Theme preview" },
    kpi({ label: "Isp vacuum", value: 311.4, kind: "isp" }), h("button.btn.primary", { type: "button", tabindex: "-1" }, "Solve"), stateBadge("solved"), stateBadge("stale"));
  return [card({ title: "Appearance", collapsible: false, body: [
    h("div.field", h("span.field-label", "Theme (switches live)"), theme),
    h("div.field", h("span.field-label", "Accent colour"), sw),
    h("div.field", h("label.field-label", { for: "set-zoom" }, "UI zoom (Ctrl + / Ctrl − / Ctrl 0)"), zoom),
    h("div.field", h("span.field-label", "Density"), density),
    h("label.check", motion, "Reduce motion (also follows the Windows setting)"),
    h("div.field", h("span.field-label", "Preview"), preview)] })];
}

function units() {
  const sys = segmented({ label: "Unit system", options: [["SI", "SI"], ["Imperial", "Imperial"], ["Custom", "Custom"]], value: prefs.unit_system, onChange: (v) => setPrefs({ unit_system: v }) });
  const sci = h("input", { type: "checkbox", checked: prefs.sci_notation !== false || null });
  sci.addEventListener("change", () => setPrefs({ sci_notation: sci.checked }));
  const list = h("div.ovr-list");
  unitTable().then((t) => {
    list.replaceChildren(...t.set_01.map((q) => {
      const qd = t.quantities[q];
      const sel = h("select.unit-select", { "aria-label": `${q} unit` }, h("option", { value: "" }, `system default (${prefs.unit_system === "Imperial" ? qd.imperial_unit : qd.si_unit})`),
        qd.units.map((u) => h("option", { value: u.symbol, selected: (prefs.unit_overrides || {})[q] === u.symbol || null }, u.display || u.symbol)));
      sel.addEventListener("change", () => {
        const ov = { ...(prefs.unit_overrides || {}) };
        if (sel.value) ov[q] = sel.value; else delete ov[q];
        setPrefs({ unit_overrides: ov, unit_system: "Custom" });
      });
      return h("div.ovr-row", h("span", q.replace(/_/g, " ")), sel);
    }));
  }).catch(() => {});
  return [card({ title: "Units", collapsible: false, body: [h("div.field", h("span.field-label", "Unit system (SET-01)"), sys),
    h("label.check", sci, "Scientific notation below 1e-3 and above 1e6"),
    h("div.field", h("span.field-label", "Per-quantity overrides (Custom)"), list),
    h("p.small.muted", "Files always store SI; switching only changes what is shown (UX-X5).")] })];
}

export function diagnosticsPage() {
  const body = h("div.page-pad");
  async function render() {
    let d;
    try { d = await api.get("/v1/diagnostics"); } catch (e) { body.replaceChildren(h("p", "Diagnostics unavailable: ", e.message)); return; }
    let crashes = [];
    try { crashes = (await api.get("/v1/diagnostics/crashes?limit=20")).crashes; } catch (_) { /* shown empty */ }
    const engRows = Object.entries(d.engines).map(([k, e]) => h("tr", h("th", { scope: "row" }, ENGINE_LABELS[k] || k), h("td", e.state),
      h("td.mono", e.ready_after_spawn_s ? `${e.ready_after_spawn_s.toFixed(2)} s` : "—"), h("td", e.error ? `${e.error.message} ${e.error.fix || ""}` : "")));
    engRows.push(h("tr", h("th", { scope: "row" }, "GPU"), h("td", shell.gpu.state), h("td"), h("td", shell.gpu.label)));
    body.replaceChildren(
      h("h1.page-title", "Diagnostics"),
      h("div.hero-row", h("button.btn.primary#copy-diag", { type: "button", onclick: copyDiag }, icon("clipboard"), "Copy diagnostic info"),
        h("button.btn", { type: "button", onclick: render }, icon("rotate-ccw"), "Refresh"),
        h("a.btn", { href: "#/gallery" }, icon("layers"), "UI gallery")),
      card({ title: "Engines", collapsible: false, body: h("table.diag-table", h("thead", h("tr", h("th", "Engine"), h("th", "State"), h("th", "Ready after"), h("th", "Details"))), h("tbody", engRows)) }),
      card({ title: "Local crash log", subtitle: d.paths.crash_log || "in memory", collapsible: false,
        body: crashes.length ? h("ul.cred-list", crashes.slice().reverse().map((c) => h("li", h("span.mono.muted", c.logged_utc), ` ${c.source}: ${c.message}`)))
          : h("p.muted", "No crashes recorded. Crash records stay on this computer.") }),
      card({ title: "Paths", collapsible: false, body: h("dl.inspector-dl", Object.entries(d.paths).flatMap(([k, v]) => [h("dt", k), h("dd.mono", v || "—")])) }),
      card({ title: "Network", collapsible: false, body: h("p", d.network) }));
  }
  async function copyDiag() {
    try {
      const d = await api.get("/v1/diagnostics");
      d.ui = { userAgent: navigator.userAgent, viewport: `${innerWidth}x${innerHeight}`, dpr: devicePixelRatio, gpu: shell.gpu, page: location.hash,
        prefs: { theme: prefs.theme, zoom: prefs.zoom, units: prefs.unit_system }, page_switch_ms: shell.switchSamples.slice(-20) };
      d.crashes = (await api.get("/v1/diagnostics/crashes?limit=20")).crashes;
      const text = JSON.stringify(d, null, 1);
      window.__lastDiagnostic = text;
      try { await navigator.clipboard.writeText(text); } catch (_) { /* fall back to the export */ }
      toast("success", "Diagnostic info copied", { message: "Paste it into a bug report. Nothing was sent anywhere." });
      setLastAction("Diagnostic info copied");
    } catch (e) { toastError("Could not collect diagnostic info", e); }
  }
  return { el: body, onVisible: (on) => on && render() };
}
