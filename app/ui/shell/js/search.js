// One search over everything (A16, SH-07, UX-SE1; T25): the command palette (Ctrl+K) and the search box of Settings ask the sidecar the same
// question (GET /v1/search: actions, pages and their tabs, settings, parts of the rocket, glossary terms, features by name or number) and go to
// what is chosen. finder() is the list with its keys; go() is the going.
import { h, icon } from "./dom.js";
import { api } from "./api.js";
import { modal } from "./components/modal.js";
import { toast, toastError } from "./components/toast.js";
import { PAGES } from "./nav.js";
import { prefs, set as setPrefs, themeChoice, themeNow, zoomStep } from "./prefs.js";
import { project } from "./project.js";
import * as jobs from "./jobs.js";
import { shell, route, runPrimary, doSave, doUndo, doRedo, toggleSidebar, setLastAction, followJob, openGuide } from "./shell.js";
import { cheatSheet, keysOf, bindings } from "./shortcuts.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Show a page (and one of its tabs) and give it back once it is there. */
export async function openPage(id, tab = null) {
  if (location.hash.replace(/^#\/?/, "").split("?")[0] !== id) location.hash = `#/${id}`;
  await route();
  const pg = shell.pages.get(id);
  if (pg && tab && pg.show && id === "settings") pg.show(tab);
  else if (pg && tab && pg.frame) pg.frame.setTab(Math.max(0, (PAGES[id].tabs || []).indexOf(tab)));
  return pg;
}

async function until(fn, ms = 6000) {
  const end = performance.now() + ms;
  for (;;) { const v = fn(); if (v || performance.now() > end) return v; await sleep(50); }
}

async function reportAs(kind, format) {
  const pg = await openPage("reports", "Builder");
  if (pg && await until(() => pg.state.kinds.length)) { if (kind) await pg.setKind(kind); await pg.exportAs(format); }
}

/** What an action of the index does (data/help/search.json `actions`). */
export const ACTIONS = {
  new: () => import("./pages/wizard.js").then((m) => m.openWizard()),
  open: () => { const f = document.querySelector('#topbar input[type="file"]'); if (f) f.click(); },
  save: () => doSave(false),
  save_as: () => doSave(true),
  undo: () => doUndo(),
  redo: () => doRedo(),
  solve_page: () => runPrimary(),
  solve_all: async () => {
    const mods = Object.values((project.status || {}).modules || {});
    if (!mods.some((m) => m.has_solver && ["unsolved", "stale"].includes(m.status))) { toast("info", "Nothing needs solving", { message: "Every module that has inputs is solved." }); return; }
    followJob(await jobs.start("project.solve", { module: "all" }, "/v1/project/solve"), "Solve everything");
  },
  import_ork: async () => { window.__rsNext = { page: "designer", step: "import" }; const pg = shell.pages.get("designer"); await openPage("designer"); if (pg) await pg.reload(); },
  report_full: () => reportAs("full_review", "pdf"),
  report_html: () => reportAs(null, "html"),
  toggle_units: () => { const v = prefs.unit_system === "Imperial" ? "SI" : "Imperial"; setPrefs({ unit_system: v }); setLastAction(`Units: ${v}`); },
  toggle_theme: () => { const v = { dark: "light", light: "dark", "hc-dark": "hc-light", "hc-light": "hc-dark" }[themeNow()] || "dark"; setPrefs(themeChoice(v)); setLastAction(`Theme: ${v}`); },
  zoom_in: () => setLastAction(`Zoom ${Math.round(100 * zoomStep(1))} %`),
  zoom_out: () => setLastAction(`Zoom ${Math.round(100 * zoomStep(-1))} %`),
  toggle_sidebar: () => toggleSidebar(),
  shortcuts: () => cheatSheet(),
  settings_export: async () => { const pg = await openPage("settings"); if (pg) pg.exportFile(); },
  settings_import: async () => { const pg = await openPage("settings"); if (pg) pg.importFile(); },
  diagnostics: async () => { const pg = await openPage("diagnostics"); if (pg) pg.copy(); },
  // T32 (SH-11, HLP-01)
  guide: () => openGuide(),
  tour: () => import("./guided.js").then((m) => m.startTour()),
  evaluate: () => import("./evaluate.js").then((m) => m.openEvaluate()),
};

/** Go to what an entry of the index stands for. */
export async function go(entry) {
  const g = entry.go || {};
  try {
    if (g.action) return void await ACTIONS[g.action]();
    if (g.guide) return void openGuide(g.guide);
    const pg = await openPage(g.page, g.tab);
    if (g.setting && pg) pg.show(g.tab, g.setting);
    if (g.component && pg && await until(() => pg.state.compById.has(g.component))) pg.open(g.component);
    if (g.term && pg && await until(() => pg.state.glossary)) pg.renderGlossary(g.term);
  } catch (e) { toastError(`${entry.title} did not open`, e); }
  return undefined;
}

const KIND_ICON = { action: "play", setting: "settings", component: "rocket", term: "info", feature: "list", guide: "circle-question-mark" };
export const KIND_NAME = { action: "Action", page: "Page", setting: "Setting", component: "Part", term: "Glossary", feature: "Feature", guide: "Guide" };

function hintOf(e) {
  if (e.kind !== "action") return h("span.palette-hint", e.kind === "page" || e.kind === "setting" ? e.hint : `${KIND_NAME[e.kind]} · ${e.hint}`);
  const b = bindings.find((x) => x.id === e.id), keys = b ? keysOf(b) : "";
  return keys ? h("kbd", keys) : h("span.palette-hint", "Action");
}

/** The list under a search field: the newest question wins, arrows choose, Enter goes, a click goes. {ask(), el, shown()} */
export function finder(input, { id, limit = 14, onGo, empty = true }) {
  const list = h("ul.palette-list", { id: `${id}-list`, role: "listbox", "aria-label": "Found" });
  const none = h("p.small.muted.palette-none", { hidden: true, role: "status" });
  let shown = [], active = 0, asked = null, answered = null, seq = 0;
  Object.entries({ role: "combobox", "aria-expanded": "true", "aria-controls": `${id}-list`, "aria-autocomplete": "list", autocomplete: "off", spellcheck: "false" }).forEach(([k, v]) => input.setAttribute(k, v));
  const query = () => input.value.trim().replace(/^go to\s+/i, "");
  function draw() {
    active = Math.min(active, Math.max(0, shown.length - 1));
    list.replaceChildren(...shown.map((e, k) => h(`li.palette-item${k === active ? ".active" : ""}`, { role: "option", id: `${id}-${k}`, "aria-selected": String(k === active), dataset: { kind: e.kind, id: e.id },
      onmousedown: (ev) => { ev.preventDefault(); pick(k); } }, icon(e.kind === "page" ? (PAGES[e.go.page] || {}).icon || "file" : KIND_ICON[e.kind]), h("span.palette-title", e.title), hintOf(e))));
    if (shown.length) input.setAttribute("aria-activedescendant", `${id}-${active}`); else input.removeAttribute("aria-activedescendant");
    const cur = list.children[active];
    if (cur && list.scrollHeight > list.clientHeight) cur.scrollIntoView({ block: "nearest" });
    none.hidden = !!shown.length || !answered;
    none.textContent = answered ? `Nothing found for "${answered}".` : "";
  }
  function ask() {
    const q = query(), my = ++seq;
    if (!q && !empty) { shown = []; answered = ""; draw(); asked = Promise.resolve(); return asked; }
    asked = api.get(`/v1/search?limit=${limit}&q=${encodeURIComponent(q)}`).then((r) => { if (my === seq) { shown = r.found; answered = q; active = 0; draw(); } }).catch(() => {});
    return asked;
  }
  async function pick(k) {
    if (answered !== query()) { await ask(); k = 0; }                          // Enter was faster than the answer
    const e = shown[k];
    if (e) onGo(e);
  }
  input.addEventListener("input", ask);
  input.addEventListener("keydown", (e) => {
    const n = Math.max(1, shown.length);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); active = (active + (e.key === "ArrowDown" ? 1 : n - 1)) % n; draw(); }
    if (e.key === "Enter") { e.preventDefault(); pick(active); }
  });
  return { ask, el: [list, none], shown: () => shown, active: () => active };
}

export function openPalette() {
  if (document.querySelector(".palette-input")) return;
  const input = h("input.text-field.palette-input", { type: "text", placeholder: "Search pages, actions, settings, parts, terms and features", "aria-label": "Search everything" });
  let dlg;
  const f = finder(input, { id: "palette", onGo: (e) => { dlg.close(); setTimeout(() => go(e), 0); } });
  dlg = modal({ title: "Command palette", body: h("div.palette", input, f.el) });
  f.ask();
  input.focus();
  requestAnimationFrame(() => input.focus());
}
