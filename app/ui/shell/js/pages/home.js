// Home (T25; UI_SPEC 5.1; HOME-01, 02, 03): hero with the version of every engine and "Offline ready" (UX-H1); the project strip: headline numbers,
// the rocket from the side and the motor in section, each with its solve state (UX-H2); the workflow lanes with the time each page was last
// used (UX-H3); recent projects and examples with their pictures (UX-H4). Numbers, states and drawings come from the sidecar (GET /v1/home).
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { PAGES, ENGINE_LABELS, visibleIn } from "../nav.js";
import { onPrefs, pageLayout } from "../prefs.js";
import { kpi } from "../components/kpi.js";
import { picture, markLegend } from "../components/picture.js";
import { contextMenu } from "../components/context_menu.js";
import { toast, toastError } from "../components/toast.js";
import { shell, setLastAction } from "../shell.js";
import * as prefState from "../prefs.js";
import { answered, offer } from "../guided.js";
import { project, onProject, openDemo, openExample, openRecent, pageState, STATE_TEXT } from "../project.js";

// The order is real: a motor feeds the rocket, the rocket feeds the flight, the flight feeds fly day, and a change upstream marks
// everything after it Stale.
const LANES = [
  ["Propulsion", "Make or pick the motor", ["propellants", "solid", "hybrid", "liquid", "nozzle", "test-data", "motor-library"]],
  ["Vehicle", "Build the rocket around it", ["designer", "aero", "structures"]],
  ["Flight", "Fly it, many times", ["flight", "monte-carlo", "optimize"]],
  ["Fly day", "Get it signed off", ["certification", "flight-card"]],
];
const MORE = ["flowfield", "reports", "explorer"];
const SHORT = {
  propellants: "Isp, c* and flame temperature", liquid: "Chamber, injector, feed, pump cycles", solid: "Grains, ballistics, burnback",
  hybrid: "Regression law and blowdown feed", nozzle: "Contour, 3-D and CAD export", "test-data": "Reduce and calibrate static fires",
  "motor-library": "Commercial and your own motors", designer: "Components, CG, CP, stability", aero: "Normal force and drag",
  structures: "Loads, flutter, recovery", flight: "Rail to landing, 6-DOF", "monte-carlo": "Dispersion and landing ellipses",
  optimize: "Vehicle and motor optimisation", certification: "Level rules, competition checks, packs", "flight-card": "Pre-launch card for the RSO",
  flowfield: "2-D CFD on the GPU", reports: "PDF and HTML reports", explorer: "Runs, provenance, design diff",
};
const KPIS = [["impulse", "Total impulse"], ["isp", "Isp (average)"], ["apogee", "Apogee"], ["margin", "Stability margin"], ["landing", "Landing distance"]];
const stateText = (st) => (st === "absent" ? "not started" : STATE_TEXT[st] || st);
const stateDot = (st, text = stateText(st)) => h(`span.lane-state.${st || "none"}`, h("span.lane-dot", { "aria-hidden": "true" }), text);

/** "used 5 min ago": when a page was last opened on this computer. */
function usedText(id) {
  const t = pageLayout(id).used;
  if (!t) return null;
  const min = Math.floor((Date.now() - t) / 60000), d = new Date(t);
  if (min < 1) return "used just now";
  if (min < 60) return `used ${min} min ago`;
  if (d.toDateString() === new Date().toDateString()) return `used at ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
  return `used ${d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}`;
}

function laneRow(id, mode) {
  const p = PAGES[id];
  if (!visibleIn(mode, id)) return null;
  const st = pageState(p.modules), used = usedText(id);
  return h("a.lane-item", { href: `#/${id}`, dataset: { page: id }, "aria-label": `${p.title} — ${st ? stateText(st) : "no solver"}${used ? `, ${used}` : ""}` },
    h("span.lane-icon", icon(p.icon, "nav")),
    h("span.lane-text", h("span.lane-title", p.title), h("span.lane-purpose", SHORT[id] || "")),
    h("span.lane-right", stateDot(st || "none", st ? stateText(st) : "no solver"), used ? h("span.lane-used", used) : null));
}

/** Give an element new children only when `sig` changed: what has the focus keeps it. */
function redraw(el, sig, make) {
  const s = JSON.stringify(sig);
  if (el._sig === s) return;
  el._sig = s;
  el.replaceChildren(...make().flat(Infinity).filter(Boolean));
}

export function homePage() {
  const name = h("h1.project-name", "Untitled"), meta = h("div.project-meta"), engines = h("ul.engine-list", { "aria-label": "Engines" });
  const cards = Object.fromEntries(KPIS.map(([k, label]) => [k, kpi({ label, value: null, kind: { impulse: "impulse", isp: "isp", margin: "stability" }[k] || "apogee" })]));
  for (const [k, c] of Object.entries(cards)) c.dataset.kpi = k;
  const hero = h("div.home-hero", { id: "home-hero" });
  const current = h("div.home-current", { id: "home-current", "aria-label": "Current rocket and motor" });
  const recentList = h("ul.home-recent", { id: "home-recent", "aria-label": "Recent projects" });
  const exGrid = h("div.ex-grid", { id: "home-examples", role: "list", "aria-label": "Examples" });
  const lanes = h("ol.lanes", { id: "home-lanes", "aria-label": "Workflow" }), more = h("div.more-row");
  let examples = null, recents = null, strip = null, asked = -1;
  const pics = new Map();                                // "example:<id>" / "recent:<path>|<time>" -> svg or null; drawn once

  // ------------------------------------------------------------------ examples and recent projects
  async function openEx(x) {
    try {
      await openExample(x.id);
      setLastAction(`Opened the example ${x.title}`);
      toast("success", "Example opened", { message: "Inputs only: press Solve on a page (Ctrl+Enter) to solve it. Help > Tutorials walks you through it." });
      const has = (m) => (x.modules || []).includes(m);
      location.hash = `#/${has("solid") ? "solid" : has("design") ? "designer" : ["hybrid", "liquid"].find(has) || "designer"}`;       // T27: a project of a motor alone opens on it
    } catch (e) { toastError("Could not open the example", e); }
  }
  async function openRec(r) {
    try { await openRecent(r.path); setLastAction(`Opened ${r.name}`); loadLists(); } catch (e) { toastError("Could not open the project", e); }
  }
  const frameOf = (key) => h("span.ex-pic", { "aria-hidden": "true", dataset: { pic: key } }, pics.get(key) ? pics.get(key).cloneNode(true) : null);
  /** The pictures arrive one after the other when the page has nothing else to do. */
  async function loadPictures() {
    const want = [...(examples || []).map((x) => [`example:${x.id}`, `example=${encodeURIComponent(x.id)}`]),
      ...(recents || []).filter((r) => r.exists).map((r) => [`recent:${r.path}|${r.time_utc}`, `recent=${encodeURIComponent(r.path)}`])].filter(([k]) => !pics.has(k));
    for (const [key, q] of want) {
      if (pics.has(key)) continue;
      pics.set(key, null);
      try { pics.set(key, picture((await api.get(`/v1/home/picture?${q}`)).picture, { marks: false })); } catch (_) { /* no picture */ }
      for (const f of el.querySelectorAll("[data-pic]")) if (f.dataset.pic === key && pics.get(key)) f.replaceChildren(pics.get(key).cloneNode(true));
    }
  }
  async function loadLists() {
    try { examples = (await api.get("/v1/examples")).examples; } catch (_) { examples = []; }
    try { recents = (await api.get("/v1/recent")).recent; } catch (_) { recents = []; }
    renderLists();
    loadPictures();
  }
  function renderLists() {
    redraw(exGrid, examples, () => (examples && examples.length ? examples.map((x) => contextMenu(h("button.ex-card", { type: "button", role: "listitem", id: `home-ex-${x.id}`, dataset: { example: x.id },
      "aria-label": `Open example: ${x.title} (${x.difficulty}, ${x.level})`, onclick: () => openEx(x) },
      frameOf(`example:${x.id}`),
      h("span.ex-head", h("span.ex-title", x.title), h(`span.badge.neutral.ex-diff.${x.difficulty}`, x.difficulty)),
      h("span.ex-desc", x.description),
      h("span.ex-meta", h("span", `Level ${x.level}`), h("span", x.motor || ""), (x.third_party || []).length ? h("span.muted", "Includes cited data (see its tutorial)") : null)),
    [{ label: "Open", onSelect: () => openEx(x) }, { label: "Show its tutorial", onSelect: () => { location.hash = "#/help"; import("../search.js").then((m) => m.openPage("help", "Tutorials")); } }], x.title))
      : [h("p.muted", "No examples found in this installation.")]));
    const rs = (recents || []).filter((r) => r.exists);
    redraw(recentList, rs, () => (rs.length ? rs.map((r, i) => h("li", contextMenu(h("button.link-btn.recent-item", { type: "button", id: `home-recent-${i}`, dataset: { path: r.path },
      title: r.path, onclick: () => openRec(r) }, frameOf(`recent:${r.path}|${r.time_utc}`),
    h("span.recent-text", h("span.recent-name", r.name), h("span.recent-path.muted.mono", r.path), h("span.recent-time.muted", (r.time_utc || "").replace("T", " ").replace("Z", " UTC")))),
    [{ label: "Open", onSelect: () => openRec(r) }, { label: "Copy the path", onSelect: () => navigator.clipboard.writeText(r.path).catch(() => {}) }], r.name)))
      : [h("li.muted", "No recent projects yet. Projects you open from a file or save appear here.")]));
  }

  const welcome = h("div", { id: "home-offer" });            // T32 (SH-11): the tour, offered until it is answered
  const el = h("div.home",
    hero,
    welcome,
    h("section.project-strip", { "aria-label": "Project" },
      h("div.project-head",
        h("div.project-ident", name, meta),
        h("div.project-actions",
          h("button.btn", { type: "button", id: "home-new", onclick: () => import("./wizard.js").then((m) => m.openWizard()).catch((e) => toastError("Could not open the wizard", e)) }, icon("plus"), "New project…"),
          h("button.btn", { type: "button", id: "home-open", onclick: () => { const f = document.querySelector('#topbar input[type="file"]'); if (f) f.click(); } }, icon("folder-open"), "Open…"),
          h("button.btn.primary", { type: "button", onclick: () => openDemo().then(() => setLastAction("Opened the gallery demo project")).catch((e) => toastError("Could not open the demo", e)) }, icon("rocket"), "Open the demo project"))),
      h("div.kpi-row.home-kpis", { id: "home-kpis" }, Object.values(cards)), current, engines),
    h("div.home-two",
      h("section.home-sec", { "aria-labelledby": "home-ex-h" }, h("h2.home-h#home-ex-h", "Examples"),
        h("p.small.muted", "Ready-to-solve projects with a tutorial each (Help > Tutorials). They open as new, unsaved projects."), exGrid),
      h("section.home-sec", { "aria-labelledby": "home-recent-h" }, h("h2.home-h#home-recent-h", "Recent projects"), recentList)),
    h("h2.home-h", "Workflow"),
    lanes,
    h("h2.home-h", "Also here"),
    more);

  // ------------------------------------------------------------------ the project strip (UX-H2)
  /** Ask for the strip once for each state of the project; the newest answer counts. */
  async function loadStrip() {
    const st = project.status;
    if (!st) return;
    const key = JSON.stringify([st.revision, Object.values(st.modules).map((m) => m.status)]);
    if (asked === key) return;
    asked = key;
    try {
      const r = await api.get("/v1/home");
      if (asked !== key) return;
      strip = r;
      for (const k of r.kpis) {
        const c = cards[k.id];
        c.update({ value: k.value, stale: k.state === "stale", marks: k.marks || null });
        c.querySelector(".kpi-label").textContent = k.class ? `${k.label} · class ${k.class}` : k.label;
        contextMenu(c, () => [...(Number.isFinite(k.value) ? [{ label: "Copy the value", onSelect: () => navigator.clipboard.writeText(c.querySelector(".kpi-value").textContent).catch(() => {}) }] : []),
          { label: `Open ${PAGES[k.page].title}`, onSelect: () => { location.hash = `#/${k.page}`; } }], k.label);
      }
      render();
    } catch (_) { asked = -1; }
  }

  function currentItems(mods, st) {
    const item = (cls, label, page, state, text, pic) => {
      const drawn = picture(pic, { label: `${pic ? pic.title : ""} of ${text}` });
      return h(`a.home-cur-item.${cls}`, { href: `#/${page}`, "aria-label": `${label}: ${text}, ${stateText(state)}` },
        h("span.cur-head", h("span.muted.small", label), stateDot(state)),
        h("span.cur-name", text),
        cls === "cur-flight" ? null : h("span.cur-pic", drawn || h("span.muted.small", state === "absent" ? "Nothing to draw yet" : "This cannot be drawn yet")),
        drawn ? h("span.cur-note.muted", markLegend(pic), pic.note || null) : null);
    };
    const s = strip || {}, m = s.motor || {};
    const motorPage = m.page || (mods.solid ? "solid" : "motor-library");
    const motorState = m.state || pageState(mods.solid ? ["solid"] : ["motor_library"]) || "absent";
    const motorText = (m.names || []).filter((x) => !/^project:/.test(x)).join(", ") || (motorPage === "solid" ? "own solid motor" : motorPage === "hybrid" ? "own hybrid motor" : motorPage === "liquid" ? "own liquid engine" : mods.motor_library ? "library motor" : "no motor yet");
    return [item("cur-rocket", "Rocket", "designer", pageState(["design"]) || "absent", mods.design ? (st.name || "Rocket") : "no rocket yet", s.rocket && s.rocket.picture),
      item("cur-motor", "Motor", motorPage, motorState, motorText, m.picture),
      item("cur-flight", "Flight", "flight", pageState(["flight"]) || "absent", mods.flight ? "flight set up" : "not set up")];
  }

  function render() {
    const ask = prefState.stored && !answered();
    if (ask !== !!welcome.firstChild) welcome.replaceChildren(...(ask ? [offer()] : []));
    const st = project.status, mode = (st && st.mode) || "full", mods = (st && st.modules) || {};
    name.textContent = (st && st.name) || "Untitled";
    redraw(meta, st ? [st.path, st.dirty, mode, st.revision] : null, () => (st ? [["File", st.path || "not saved yet"], ["Changes", st.dirty ? "unsaved" : "saved"],
      ["Mode", mode === "simple" ? "Simple" : "Full"], ["Revision", String(st.revision)]] : [["Project", "starting"]])
      .map(([k, v]) => h("span.meta-item", h("span.meta-k", k), h("span.meta-v", v))));
    const th = shell.engines.thermo || {}, fl = shell.engines.flight || {}, app = shell.app || {};
    const ver = { thermo: th.info && th.info.cea_version && `NASA CEA ${th.info.cea_version}`, flight: fl.info && fl.info.rocketpy && `RocketPy ${fl.info.rocketpy}` };
    const says = (e) => (e.state === "error" ? "unavailable" : e.state === "ready" ? "ready" : "starting…");
    redraw(engines, [th.state, fl.state, ver], () => [...["thermo", "flight"].map((n) => {
      const e = shell.engines[n] || {};
      return h(`li.engine-item.${e.state || "starting"}`, h("span.lane-dot", { "aria-hidden": "true" }), `${ENGINE_LABELS[n]}${ver[n] ? ` (${ver[n]})` : ""}: ${says(e)}`);
    }), h("li.engine-item.ready", h("span.lane-dot", { "aria-hidden": "true" }), "Nothing leaves this computer")]);
    const badge = (label, v) => h("span.ver-badge", h("span.muted", label), h("span.mono", v || "…"));
    redraw(hero, [app.name, app.version, ver, th.state, fl.state], () => [
      h("div.hero-text", h("h1.hero-name", app.name || document.title || ""), h("p.hero-sub", "Design, solve and fly rockets on this computer: motors, rocket, aerodynamics, recovery, flight and fly-day paperwork.")),
      h("div.hero-badges", { id: "home-badges" }, badge("App", app.version), badge("Thermochemistry", ver.thermo || says(th)), badge("Flight", ver.flight || says(fl)), badge("Own solvers", app.version),
        h("span.pill.success#home-offline", { title: "The app computes everything here; nothing is sent off this computer (Help > About)" }, icon("shield-check"), "Offline ready"))]);
    const states = Object.entries(mods).map(([k, m]) => [k, m.status]);
    redraw(current, [st && st.name, states, strip], () => currentItems(mods, st || {}));
    const used = Object.keys(PAGES).map(usedText);
    redraw(lanes, [mode, states, used], () => LANES.map(([title, sub, ids], i) => {
      const rows = ids.map((id) => laneRow(id, mode)).filter(Boolean);
      return rows.length ? h("li.lane", h("div.lane-head", h("span.lane-num", String(i + 1)), h("div", h("h3.lane-name", title), h("p.lane-sub", sub))), h("div.lane-list", rows)) : null;
    }));
    redraw(more, [mode, states, used], () => MORE.map((id) => laneRow(id, mode)));
  }

  render();
  loadLists();
  const shown = () => el.isConnected && !el.closest("[hidden]");
  onProject(() => { render(); if (shown()) loadStrip(); });
  onPrefs((p, changed) => { if (changed.includes("zoom")) render(); });
  window.addEventListener("rs:tour", () => { if (project.status) render(); });                    // the tour was answered: its offer goes (T32)
  setInterval(() => { if (shown()) render(); }, 1500);                       // the engines' states arrive without an event
  const pg = { el, onVisible: (on) => { if (on) { render(); loadLists(); loadStrip(); } }, reload: loadLists, state: () => ({ examples, recents, strip }) };
  window.__home = pg;
  return pg;
}
