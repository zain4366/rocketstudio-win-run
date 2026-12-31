// App shell (UI_SPEC 3): sidebar (UX-S3, A18), top bar (UX-S4, SH-02), status bar (UX-S5, SH-10),
// page layout with splitters and drawer (UX-S6), sub-tabs (UX-S7), responsive rules (UX-S8, A1),
// Simple/Full switch (UX-S9, A3), non-blocking start (UX-S2, A2), router with cached pages
// (UX-PF1 page switch < 150 ms), primary button with progress and Cancel (UX-P6, UX-C12).
import { h, icon, announce, clamp, nextFrame } from "./dom.js";
import { api, reportCrash } from "./api.js";
import { GROUPS, PAGES, visibleIn, orderedPages, ENGINE_LABELS } from "./nav.js";
import { prefs, set as setPrefs, onPrefs, pageLayout, setPageLayout, zoomStep } from "./prefs.js";
import { project, onProject, pageState, STATE_TEXT, setMode, undo, redo, save, openText, marksOf } from "./project.js";
import * as jobs from "./jobs.js";
import { popover, tooltip, menu } from "./components/overlay.js";
import { contextMenu } from "./components/context_menu.js";
import { segmented } from "./components/inputs.js";
import { warningBadge, pluginMarks, VERIFY } from "./components/badge.js";
import { toast, toastError } from "./components/toast.js";
import { modal } from "./components/modal.js";
import { unitTable } from "./format.js";
import { register as registerKeys, cheatSheet, bindings, keysOf } from "./shortcuts.js";
import { openPalette } from "./search.js";
import { loadFields, helpCard } from "./fieldhelp.js";
import { autosaveText, onAutosave, take as takeAutosave } from "./recovery.js";

export const shell = { engines: {}, gpu: { state: "starting", label: "" }, page: null, pages: new Map(), lastAction: "",
  primaryJob: null, switchSamples: [], warnings: [], pageWarn: new Map() };
const COLLAPSE_BELOW = 1440;     // UX-S8

// ------------------------------------------------------------------------ frame
export function buildFrame(root) {
  const sidebar = h("aside.sidebar#sidebar", { "aria-label": "Sidebar" });
  const topbar = h("header.topbar#topbar");
  const main = h("main.main#main", { tabindex: "-1" });
  const statusbar = h("footer.statusbar#statusbar", { "aria-label": "Status bar" });
  const drawerHost = h("div#drawer-host");
  root.replaceChildren(h("a.skip-link", { href: "#main", onclick: (e) => { e.preventDefault(); main.focus(); } }, "Skip to content"),
    h("div.app#app", sidebar, h("div.workspace", topbar, h("div.main-row", main, drawerHost), statusbar)),
    h("div#overlay-layer"));
  renderSidebar();
  renderTopbar();
  renderStatusbar();
  applyResponsive();
  window.addEventListener("resize", applyResponsive);
  onPrefs((p, changed) => {
    if (changed.includes("sidebar_collapsed") || changed.includes("zoom")) applyResponsive();
    if (changed.some((k) => ["unit_system", "unit_overrides"].includes(k))) renderStatusbar();
    if (changed.some((k) => ["unit_system", "shortcuts"].includes(k))) renderTopbar();
    if (changed.includes("gpu")) detectGpu();
  });
  onProject(() => { renderSidebar(); renderTopbar(); renderStatusbar(); updatePageState(); });
  onAutosave(renderStatusbar);
  contextMenu(main, () => pageMenu(), "Page");
}

/** T25 (SH-07): the right-click menu of a page where nothing of its own has one. */
function pageMenu() {
  const st = project.status || {}, info = primaryInfo(), pg = shell.pages.get(shell.page);
  return [
    ...(info && !info.disabled && !(shell.primaryJob && !shell.primaryJob.finished) ? [{ label: info.text, onSelect: () => runPrimary() }, "-"] : []),
    { label: "Undo", disabled: !st.undo, reason: "Nothing to undo", onSelect: () => doUndo() },
    { label: "Redo", disabled: !st.redo, reason: "Nothing to redo", onSelect: () => doRedo() },
    "-",
    ...(pg && pg.frame ? [{ label: "Show or hide the inputs", onSelect: () => pg.frame.toggleInputs() }] : []),
    { label: "Search everything", onSelect: () => openPalette() },
    { label: "Keyboard shortcuts", onSelect: () => cheatSheet() },
    { label: "Guide to this page", onSelect: () => openGuide() },
  ];
}

const withKeys = (label, id) => { const b = bindings.find((x) => x.id === id), k = b && keysOf(b); return k ? `${label} (${k})` : label; };

// ------------------------------------------------------------------------ sidebar
function dotFor(id) {
  const p = PAGES[id];
  const st = pageState(p.modules);
  if (st === null) return null;
  const label = `${p.title} — ${STATE_TEXT[st] || st}`;
  const d = h(`span.state-dot.${st}`, { role: "img", "aria-label": label, title: label, dataset: { state: st } });
  return d;
}

export function renderSidebar() {
  const sb = document.getElementById("sidebar");
  if (!sb) return;
  const mode = (project.status && project.status.mode) || "full";
  const consts = shell.app || {};
  const nav = h("nav.nav", { "aria-label": "Pages" });
  for (const g of GROUPS) {
    const items = g.items.filter((id) => visibleIn(mode, id));
    if (!items.length) continue;
    const list = h("ul.nav-list", { role: "list" });
    for (const id of items) {
      const p = PAGES[id];
      const dot = dotFor(id);
      const a = h("a.nav-item", { href: `#/${id}`, dataset: { page: id }, "aria-current": shell.page === id ? "page" : null,
        "aria-label": dot ? dot.getAttribute("aria-label") : p.title },
      icon(p.icon, "nav"), h("span.nav-label", p.title), dot);
      a.addEventListener("click", () => { if (document.body.classList.contains("sidebar-overlay")) toggleSidebar(false); });
      tooltip(a, () => (dot ? dot.getAttribute("aria-label") : p.title), "right");
      contextMenu(a, () => navMenu(id), p.title);
      list.append(h("li", a));
    }
    nav.append(h("div.nav-group", { role: "group", "aria-label": g.label || "Home" },
      g.label ? h("div.nav-group-label", g.label) : null, list));
  }
  const engines = h("ul.engine-dots", { "aria-label": "Engine status" },
    ["thermo", "flight", "gpu"].map((n) => {
      const st = n === "gpu" ? shell.gpu.state : ((shell.engines[n] || {}).state || "starting");
      const err = n === "gpu" ? shell.gpu.label : (shell.engines[n] && shell.engines[n].error && shell.engines[n].error.message) || "";
      const text = { ready: "ready", error: "unavailable", starting: "starting…", stopped: "stopped" }[st] || st;
      const label = `${ENGINE_LABELS[n]} — ${text}${err ? `: ${err}` : ""}`;
      return h("li", h(`span.engine-dot.${st}`, { role: "img", "aria-label": label, title: label }), h("span.engine-label", { thermo: "Chemistry", flight: "Flight", gpu: "GPU" }[n]));
    }));
  const footer = h("button.footer-card", { type: "button", "aria-label": "All calculations stay on this device. Engine status: open diagnostics",
    onclick: () => { location.hash = "#/diagnostics"; } },
  h("span.footer-note", icon("wifi-off"), h("span", "All calculations stay on this device")), engines);
  const collapseBtn = h("button.icon-btn.sidebar-toggle", { type: "button", "aria-label": "Toggle sidebar (Ctrl+B)",
    onclick: () => toggleSidebar() }, icon(document.body.classList.contains("sidebar-collapsed") ? "chevrons-right" : "chevrons-left"));
  sb.replaceChildren(
    h("div.brand", h("span.logo", { "aria-hidden": "true" }),
      h("div.brand-text", h("div.app-name", consts.name || ""), h("div.app-version.mono", consts.version ? `v${consts.version}` : "")), collapseBtn),
    nav, footer);
}

function navMenu(id) {
  const p = PAGES[id], st = (project.status || {}).modules || {};
  const mods = (p.modules || []).filter((m) => st[m] && st[m].has_solver);
  const need = mods.filter((m) => ["unsolved", "stale"].includes(st[m].status));
  return [{ label: `Open ${p.title}`, onSelect: () => { location.hash = `#/${id}`; } },
    ...(mods.length ? [{ label: "Solve", disabled: !need.length, reason: "Nothing to solve: it is up to date", onSelect: async () => {
      try { followJob(await jobs.start("project.solve", { module: need[0] }, "/v1/project/solve"), `Solve ${p.title}`); } catch (e) { toastError("Could not start", e); }
    } }] : []),
    { label: "Guide to this page", onSelect: () => openGuide(id) }];
}

export function toggleSidebar(force) {
  const narrow = window.innerWidth < COLLAPSE_BELOW;
  if (narrow) {
    const open = force === undefined ? !document.body.classList.contains("sidebar-overlay") : force;
    document.body.classList.toggle("sidebar-overlay", open);
    document.body.classList.toggle("sidebar-collapsed", !open);
  } else {
    setPrefs({ sidebar_collapsed: force === undefined ? !prefs.sidebar_collapsed : !force });
  }
  renderSidebar();
  announce(document.body.classList.contains("sidebar-collapsed") ? "Sidebar collapsed" : "Sidebar expanded");
}

export function applyResponsive() {
  const narrow = window.innerWidth < COLLAPSE_BELOW;
  document.body.classList.toggle("narrow", narrow);
  if (narrow) {
    if (!document.body.classList.contains("sidebar-overlay")) document.body.classList.add("sidebar-collapsed");
  } else {
    document.body.classList.remove("sidebar-overlay");
    document.body.classList.toggle("sidebar-collapsed", !!prefs.sidebar_collapsed);
  }
}

// ------------------------------------------------------------------------ top bar
export function renderTopbar() {
  const tb = document.getElementById("topbar");
  if (!tb) return;
  const st = project.status || { name: "Untitled", dirty: false, undo: 0, redo: 0, mode: "full" };
  const page = PAGES[shell.page] || PAGES.home;
  const pg = shell.pages.get(shell.page);
  const crumb = h("nav.breadcrumb", { "aria-label": "Breadcrumb" },
    h("span.crumb", st.name, st.dirty ? h("span.unsaved-dot", { role: "img", "aria-label": "unsaved changes", title: "Unsaved changes" }) : null),
    h("span.crumb-sep", { "aria-hidden": "true" }, "/"), h("span.crumb", page.title),
    pg && pg.tab ? [h("span.crumb-sep", { "aria-hidden": "true" }, "/"), h("span.crumb", { "aria-current": "page" }, pg.tab)] : null);
  const fileInput = h("input", { type: "file", accept: ".rocketstudio,application/json", hidden: true, "aria-hidden": "true", tabindex: "-1" });
  fileInput.addEventListener("change", async () => {
    const f = fileInput.files[0];
    if (!f) return;
    try { await openText(await f.text(), f.name); setLastAction(`Opened ${f.name}`); } catch (e) { toastError("Could not open the project", e); }
  });
  const tbtn = (ic, label, fn, disabled = false) => {
    const b = h("button.icon-btn.top-btn", { type: "button", "aria-label": label, disabled: disabled || null, onclick: fn }, icon(ic));
    tooltip(b, label, "bottom");
    return b;
  };
  const modeSwitch = segmented({ label: "Simple or Full mode", small: true, options: [["simple", "Simple"], ["full", "Full"]], value: st.mode,
    onChange: async (m) => {
      try {
        await setMode(m);
        setLastAction(`${m === "simple" ? "Simple" : "Full"} mode`);
        if (!visibleIn(m, shell.page) && !PAGES[shell.page].hidden) location.hash = "#/home";
      } catch (e) { toastError("Could not switch mode", e); }
    } });
  modeSwitch.id = "mode-switch";
  const unitPill = h("button.pill.unit-pill#unit-pill", { type: "button", "aria-label": `Unit system ${prefs.unit_system}: change`,
    "aria-haspopup": "dialog", onclick: (e) => unitPopover(e.currentTarget) }, icon("gauge"), h("span", prefs.unit_system));
  const legend = h("button.pill#badge-legend", { type: "button", "aria-label": "Verification badges legend", "aria-haspopup": "dialog",
    onclick: (e) => popover(e.currentTarget, h("div.legend",
      h("h4", "Verification badges"),
      Object.entries(VERIFY).map(([k, [t, i, tone]]) => h("div.legend-row", h(`span.badge.${tone}`, icon(i), t),
        h("span.small", { VERIFIED: "Validated method, every input inside the validated range.",
          ESTIMATE: "Screening correlation or a method without a passing validation case.",
          "OUTSIDE VALIDATED RANGE": "Validated method, but an input is outside the tested range." }[k])))),
    { label: "Verification badges legend" }) }, icon("shield-check"), h("span", "Badges"));
  tb.replaceChildren(
    h("div.top-left", crumb),
    h("div.top-mid",
      tbtn("plus", "New project (wizard)", () => import("./pages/wizard.js").then((m) => m.openWizard())),
      tbtn("folder-open", withKeys("Open project", "open"), () => fileInput.click()),
      tbtn("save", withKeys("Save", "save"), () => doSave(false)),
      tbtn("download", withKeys("Save as", "save_as"), () => doSave(true)),
      h("span.top-sep"),
      tbtn("undo-2", `${withKeys("Undo", "undo")}${st.undo ? "" : ": nothing to undo"}`, () => doUndo(), !st.undo),
      tbtn("redo-2", `${withKeys("Redo", "redo")}${st.redo ? "" : ": nothing to redo"}`, () => doRedo(), !st.redo),
      h("span.top-sep"), Object.assign(tbtn("search", withKeys("Search everything", "palette"), () => openPalette()), { id: "top-search" }),
      h("span.top-sep"), modeSwitch, unitPill, legend, fileInput),
    h("div.top-right", primaryButton()));
}

export async function doUndo() { try { await undo(); setLastAction("Undo"); } catch (e) { toastError("Undo failed", e); } }
export async function doRedo() { try { await redo(); setLastAction("Redo"); } catch (e) { toastError("Redo failed", e); } }

export async function doSave(as) {
  const st = project.status || {};
  if (!as && st.path) {
    try { await save(); setLastAction("Project saved"); toast("success", "Saved", { message: st.path }); } catch (e) { toastError("Save failed", e); }
    return;
  }
  const sep = (st.default_dir || "").includes("\\") ? "\\" : "/";
  const field = h("input.text-field", { type: "text", value: st.path || `${st.default_dir || ""}${sep}${(st.name || "Untitled").replace(/[\\/:*?"<>|]+/g, "_")}.rocketstudio`,
    "aria-label": "File path", spellcheck: "false" });
  modal({ title: "Save project as", body: h("div.field", h("label.field-label", "File path"), field,
    h("p.small.muted", "The project file stores SI values; saving the same project twice gives identical bytes.")),
  actions: [{ label: "Cancel" }, { label: "Save", primary: true, onClick: async () => {
    try { await save(field.value.trim()); setLastAction("Project saved"); toast("success", "Saved", { message: field.value.trim() }); } catch (e) { toastError("Save failed", e); }
  } }] });
}

async function unitPopover(anchor) {
  const t = await unitTable().catch(() => null);
  const ov = { ...(prefs.unit_overrides || {}) };
  const sys = segmented({ label: "Unit system", options: [["SI", "SI"], ["Imperial", "Imperial"], ["Custom", "Custom"]], value: prefs.unit_system,
    onChange: (v) => { setPrefs({ unit_system: v }); setLastAction(`Units: ${v}`); renderTopbar(); } });
  const rows = t ? t.set_01.map((q) => {
    const qd = t.quantities[q];
    const sel = h("select.unit-select", { "aria-label": `${q} unit` }, h("option", { value: "" }, "system default"),
      qd.units.map((u) => h("option", { value: u.symbol, selected: ov[q] === u.symbol || null }, u.display || u.symbol)));
    sel.addEventListener("change", () => {
      if (sel.value) ov[q] = sel.value; else delete ov[q];
      setPrefs({ unit_overrides: { ...ov }, unit_system: "Custom" });
      sys.setValue("Custom");
    });
    return h("div.ovr-row", h("span", q.replace(/_/g, " ")), sel);
  }) : [h("p.muted", "Unit table not available yet.")];
  popover(anchor, h("div.unit-pop", h("h4", "Units"), sys, h("div.small.muted", "Per-quantity overrides (Custom):"), h("div.ovr-list", rows),
    h("p.small.muted", "Values are stored in SI; switching only changes how they are shown.")), { label: "Units" });
}

// ------------------------------------------------------------------------ primary button
function primaryInfo() {
  const p = PAGES[shell.page] || {};
  const pg = shell.pages.get(shell.page);
  if (pg && pg.primary) return pg.primary;          // a page can provide its own (gallery demo job)
  if (!p.primary) return null;
  const st = pageState(p.modules);
  const eng = p.engine && p.engine !== "gpu" ? shell.engines[p.engine] : null;
  if (eng && eng.state !== "ready") return { text: eng.state === "error" ? "unavailable" : "starting…", disabled: true,
    reason: eng.state === "error" ? `${ENGINE_LABELS[p.engine]} is unavailable: see Diagnostics` : `${ENGINE_LABELS[p.engine]} is starting` };
  const solver = (p.modules || []).some((m) => project.status && project.status.modules[m] && project.status.modules[m].has_solver);
  const text = st === "stale" ? "Solve again" : p.primary;
  if (!solver) return { text, disabled: true, reason: `This page is built in ${p.task}` };
  return { text, run: () => jobs.start("project.solve", { module: p.modules[0] }, "/v1/project/solve") };
}

function primaryButton() {
  const info = primaryInfo();
  const wrap = h("div.primary-wrap#primary");
  const job = shell.primaryJob;
  if (job && !job.finished) {
    const pct = Math.round(100 * job.fraction);
    const bar = h("span.pbtn-fill");
    bar.style.width = `${pct}%`;
    wrap.append(h("div.pbtn.running", { role: "progressbar", "aria-label": `${job.label}: ${pct} %`, "aria-valuenow": String(pct), "aria-valuemin": "0", "aria-valuemax": "100" },
      bar, h("span.pbtn-text", `${job.label} ${pct} %`)),
    h("button.btn.cancel-btn", { type: "button", "aria-label": "Cancel (Esc)", onclick: () => job.cancel() }, icon("square"), "Cancel"));
    return wrap;
  }
  if (!info) return wrap;
  const b = h("button.btn.primary.primary-action", { type: "button", disabled: info.disabled || null, "aria-disabled": info.disabled ? "true" : null,
    "aria-keyshortcuts": "Control+Enter" }, icon("play"), info.text);
  if (info.reason) tooltip(b, info.reason, "bottom");
  b.addEventListener("click", () => runPrimary());
  wrap.append(b);
  return wrap;
}

export async function runPrimary() {
  const info = primaryInfo();
  if (!info || info.disabled || !info.run || (shell.primaryJob && !shell.primaryJob.finished)) return;
  try {
    followJob(await info.run(), info.text.replace(/…$/, ""));
  } catch (e) { toastError("Could not start", e); }
}

/** Show a job in the top bar (progress and Cancel in place of the primary button) until it ends; T25: any job, not only the page's own. */
export function followJob(job, label) {
  job.label = label;
  shell.primaryJob = job;
  const t0 = performance.now();
  // UX-P6: progress shows after 300 ms; the button already turns into progress + Cancel
  job.onUpdate((j) => {
    const tb = document.getElementById("primary");
    if (tb) tb.replaceWith(primaryButton());
    if (j.finished) {
      const s = ((performance.now() - t0) / 1000).toFixed(2);
      if (j.state === "done") setLastAction(`${job.label} done in ${s} s`);
      if (j.state === "cancelled") setLastAction(`${job.label} cancelled`);
      if (j.state === "failed") toast("error", `${job.label} failed`, j.error || {});
      import("./project.js").then((m) => m.refresh());
    }
  });
  renderTopbar();
}

export function cancelPrimary() {
  if (shell.primaryJob && !shell.primaryJob.finished) { shell.primaryJob.cancel(); return true; }
  return false;
}

// ------------------------------------------------------------------------ status bar
export function setLastAction(text) {
  shell.lastAction = text;
  renderStatusbar();
  announce(text);
}

// A page's header warning badge, also published to the status bar so both show the same count (T15).
export function pageWarnings(pageId, n, onOpen) {
  const open = onOpen && (() => { onOpen(); drawerPage = drawerKind === "warnings" ? pageId : null; });
  shell.pageWarn.set(pageId, { n, onOpen: open });
  if (shell.page === pageId) {
    renderStatusbar();
    if (drawerKind === "warnings" && drawerPage === pageId) refreshWarnings(open);      // the open panel says what the header says
  }
  return warningBadge(n, open);
}

export function renderStatusbar() {
  const sb = document.getElementById("statusbar");
  if (!sb) return;
  // the status bar counts what the open page's header counts (T15): pages publish their count through pageWarnings
  const pw = shell.pageWarn.get(shell.page);
  const n = pw ? pw.n : shell.warnings.length;
  sb.replaceChildren(
    h("span.sb-item.sb-action", { "aria-live": "polite" }, shell.lastAction || "Ready"),
    h("span.sb-spacer"),
    warningBadge(n, pw && pw.onOpen ? pw.onOpen : () => openDrawer("warnings")),
    h("span.sb-item", { title: "GPU in use" }, icon("cpu"), shell.gpu.label ? shell.gpu.label.slice(0, 40) : "GPU: —"),
    h("span.sb-item", { title: "Units" }, icon("gauge"), `Units ${prefs.unit_system}`),
    h("span.sb-item.sb-autosave", { id: "sb-autosave", title: autosaveText()[1] }, icon("clock"), autosaveText()[0]),
    h("span.sb-item", { title: "Online data is off by default" }, icon("wifi-off"), "Offline"));
}

// ------------------------------------------------------------------------ drawer (UX-S6, UX-C14, UX-C16)
let drawerKind = null, drawerPage = null, keepFocus = false;      // drawerPage: the page whose warnings badge opened the drawer
export const drawerContent = { warnings: null, inspector: null, help: null };

/** The page has new warnings while their panel is open: new text in it, without taking the focus from an input. */
function refreshWarnings(open) {
  if (!open) { closeDrawer(); return; }
  const host = document.getElementById("drawer-host"), top = (host.querySelector(".drawer-body") || {}).scrollTop || 0;
  keepFocus = !host.contains(document.activeElement);
  try { open(); } finally { keepFocus = false; }
  const body = host.querySelector(".drawer-body");
  if (body) body.scrollTop = top;
}

/** Warnings and the inspector belong to the page they were opened on: another page must not show them as its own. */
function leavePageDrawer() {
  if (drawerKind === "warnings" || drawerKind === "inspector") closeDrawer();
  drawerContent.warnings = drawerContent.inspector = null;
}

export function openDrawer(kind, content) {
  if (content) drawerContent[kind] = content;
  const host = document.getElementById("drawer-host");
  if (drawerKind === kind && !content) { closeDrawer(); return; }
  drawerKind = kind;
  drawerPage = null;
  const titles = { warnings: "Warnings and basis", inspector: "Inspector", help: "Help" };
  const body = drawerContent[kind] || h("p.muted", kind === "warnings" ? "No warnings." : "Nothing to show yet.");
  const close = h("button.icon-btn", { type: "button", "aria-label": `Close ${titles[kind]}`, onclick: () => closeDrawer() }, icon("x"));
  const d = h("aside.drawer", { "aria-label": titles[kind], dataset: { kind } }, h("div.drawer-head", h("h3", titles[kind]), close), h("div.drawer-body", body));
  host.replaceChildren(d);
  document.body.classList.add("drawer-open");
  if (!keepFocus) requestAnimationFrame(() => close.focus());
}

export function closeDrawer() {
  const host = document.getElementById("drawer-host");
  host.replaceChildren();
  drawerKind = drawerPage = null;
  document.body.classList.remove("drawer-open");
}

// ------------------------------------------------------------------------ page frame (UX-S6, UX-S7)
/** Standard working page (UX-P1, UX-S6, UX-S7): a page header across the full width (module,
 *  purpose, solve state, layout menu), the sub-tabs under it, then the input sheet on the left and
 *  the results sheet on the right. Returns {el, inputs, results, setTab, tabsEl, badgeRow}. */
export function pageFrame(pageId, { tabs = [], onTab, inputs, results }) {
  const lay = pageLayout(pageId);
  const p = PAGES[pageId] || {};
  const inputCol = h("aside.input-col", { "aria-label": "Inputs" }, inputs);
  const splitter = h("div.splitter", { role: "separator", tabindex: "0", "aria-orientation": "vertical", "aria-label": "Resize the input column",
    "aria-valuemin": "320", "aria-valuemax": "520" });
  const tabsEl = h("div.subtabs", { role: "tablist", "aria-label": `${p.title || "Page"} sub-tabs` });
  const badgeRow = h("div.results-state"), markRow = h("div.page-marks");
  const resultsBody = h("div.results-body", results);
  const resultsCol = h("section.results", { "aria-label": "Results", tabindex: "-1" }, resultsBody);
  const head = h("header.page-head",
    h("div.page-ident", h("span.page-icon", icon(p.icon || "layers", "nav")),
      h("div.page-ident-text", h("h1.page-name", p.title || pageId), p.purpose ? h("p.page-purpose", p.purpose) : null)),
    badgeRow);
  const el = h("div.layout", { dataset: { page: pageId } }, head, h("div.page-tabs", tabsEl),
    h("div.layout-body", inputCol, splitter, resultsCol));
  const z = () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--zoom")) || 1;
  function setWidth(px, persist = true) {
    const w = clamp(px, 320, 520);
    inputCol.style.width = `${w * z()}px`;
    splitter.setAttribute("aria-valuenow", String(Math.round(w)));
    if (persist) setPageLayout(pageId, { input_px: w });
  }
  function setPreset(preset, persist = true) {
    el.dataset.preset = preset;
    if (preset === "plots") setWidth(320, false);
    if (preset === "default") setWidth(pageLayout(pageId).input_px || 380, false);                 // the width stored now, not the one of the start (T32)
    if (persist) setPageLayout(pageId, { preset });
  }
  function setCollapsed(c, persist = true) {
    el.classList.toggle("inputs-collapsed", c);
    inputCol.hidden = c;
    splitter.hidden = c;
    if (persist) setPageLayout(pageId, { input_collapsed: c });
  }
  setWidth(lay.input_px || 380, false);
  if (lay.preset) setPreset(lay.preset, false);
  setCollapsed(!!lay.input_collapsed, false);
  splitter.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    splitter.setPointerCapture(e.pointerId);
    const x0 = e.clientX, w0 = inputCol.getBoundingClientRect().width / z();
    const move = (ev) => setWidth(w0 + (ev.clientX - x0) / z(), false);
    const up = (ev) => { splitter.removeEventListener("pointermove", move); splitter.removeEventListener("pointerup", up); setWidth(w0 + (ev.clientX - x0) / z()); };
    splitter.addEventListener("pointermove", move);
    splitter.addEventListener("pointerup", up);
  });
  splitter.addEventListener("keydown", (e) => {
    const w = +splitter.getAttribute("aria-valuenow");
    if (e.key === "ArrowLeft") { e.preventDefault(); setWidth(w - 16); }
    if (e.key === "ArrowRight") { e.preventDefault(); setWidth(w + 16); }
    if (e.key === "Home") { e.preventDefault(); setWidth(320); }
    if (e.key === "End") { e.preventDefault(); setWidth(520); }
  });
  let current = 0;
  const tabBtns = tabs.map((t, i) => h("button.subtab", { type: "button", role: "tab", id: `${pageId}-tab-${i}`, "aria-selected": String(i === 0), tabindex: i === 0 ? "0" : "-1",
    onclick: () => setTab(i) }, t));
  tabsEl.append(...tabBtns);
  resultsBody.setAttribute("role", tabs.length ? "tabpanel" : "region");
  if (tabs.length) resultsBody.setAttribute("aria-labelledby", `${pageId}-tab-0`);
  tabsEl.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      setTab((current + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length);
      tabBtns[current].focus();
    }
  });
  function setTab(i) {
    if (!tabs.length) return;
    current = (i + tabs.length) % tabs.length;
    tabBtns.forEach((b, k) => { b.setAttribute("aria-selected", String(k === current)); b.tabIndex = k === current ? 0 : -1; });
    resultsBody.setAttribute("aria-labelledby", `${pageId}-tab-${current}`);
    const pg = shell.pages.get(pageId);
    if (pg) pg.tab = tabs[current];
    if (onTab) onTab(current, tabs[current]);
    renderTopbar();
  }
  const layoutMenuBtn = h("button.icon-btn", { type: "button", "aria-label": "Layout presets" }, icon("columns-2"));
  layoutMenuBtn.addEventListener("click", () => menu(layoutMenuBtn, [
    { label: "Default", onSelect: () => { setCollapsed(false); setPreset("default"); } },
    { label: "Plots large", onSelect: () => { setCollapsed(false); setPreset("plots"); } },
    { label: "Inputs only", onSelect: () => { setCollapsed(false); setPreset("inputs"); } },
    "-",
    { label: "Reset layout", onSelect: () => { setPageLayout(pageId, { input_px: 380, preset: "default", input_collapsed: false }); setWidth(380); setPreset("default"); setCollapsed(false); } },
  ], { label: "Layout" }));
  // T32 (HLP-01): the guide of this page, one click from its header
  badgeRow.append(h("button.btn.small.page-guide", { type: "button", "aria-label": `Guide to ${p.title || "this page"}`, onclick: () => openGuide(pageId) }, icon("circle-question-mark"), "Guide"), layoutMenuBtn);
  // T25 (UX-C20): the plugins that had a hand in this page's results, beside the solve state
  const setMarks = (marks) => { if (markRow.dataset.marks !== marks.join("\n")) { markRow.dataset.marks = marks.join("\n"); markRow.replaceChildren(...[pluginMarks(marks)].filter(Boolean)); } };
  head.append(markRow);
  return { el, setMarks, inputs: inputCol, results: resultsBody, setTab, cycleTab: (d) => setTab(current + d), tabsEl, badgeRow,
    toggleInputs: () => setCollapsed(!el.classList.contains("inputs-collapsed")), setPreset, get tab() { return tabs[current]; } };
}

// ------------------------------------------------------------------------ router (UX-PF1)
const factories = {};
export function registerPage(kind, factory) { factories[kind] = factory; }

function updatePageState() {
  const pg = shell.pages.get(shell.page);
  if (pg && pg.onState) pg.onState(project.status);
  if (pg && pg.frame && pg.frame.setMarks) pg.frame.setMarks(marksOf(PAGES[shell.page].modules));
}

const building = new Map();      // pageId -> Promise of a page being built (async factories)
let routeSeq = 0;

export async function route() {
  const id = (location.hash.replace(/^#\/?/, "").split("?")[0] || "home");
  const pageId = PAGES[id] ? id : "home";
  const mode = (project.status && project.status.mode) || "full";
  const t0 = performance.now();
  const seq = ++routeSeq;
  let pg = shell.pages.get(pageId);
  if (!pg) {
    if (!building.has(pageId)) {
      const p = PAGES[pageId];
      const factory = factories[p.kind || "module"];
      building.set(pageId, Promise.resolve().then(() => factory(pageId, p)).catch((e) => {
        reportCrash(e, `page ${pageId}`);
        return { el: h("div.page-error", h("h2", "This page failed to open"), h("p", String(e.message)), h("p", "The error is in the local crash log (Diagnostics).")) };
      }).then((built) => {
        built.el.classList.add("page");
        built.el.dataset.pageId = pageId;
        built.el.hidden = true;
        shell.pages.set(pageId, built);
        document.getElementById("main").append(built.el);
        building.delete(pageId);
        return built;
      }));
    }
    pg = await building.get(pageId);
    if (seq !== routeSeq) return;        // a newer navigation started while this page was built
  }
  for (const [k, other] of shell.pages) {
    const on = k === pageId;
    other.el.hidden = !on;
    if (other.onVisible) other.onVisible(on);
  }
  const prev = shell.page;
  shell.page = pageId;
  if (prev && prev !== pageId) leavePageDrawer();
  renderStatusbar();
  document.title = `${PAGES[pageId].title} · ${(shell.app && shell.app.name) || ""}`;
  document.querySelectorAll(".nav-item").forEach((a) => a.toggleAttribute("aria-current", a.dataset.page === pageId));
  document.querySelectorAll(".nav-item[aria-current]").forEach((a) => a.setAttribute("aria-current", "page"));
  renderTopbar();
  updatePageState();
  if (prev !== pageId) {
    // T25 (UX-H3): when a page was last used, for Home's lanes; kept with the page's layout, nothing on the page waits for it
    setPageLayout(pageId, { used: Date.now() }, { quiet: true });
    await nextFrame();
    await nextFrame();
    const ms = performance.now() - t0;
    shell.switchSamples.push({ page: pageId, ms });
    window.dispatchEvent(new CustomEvent("rs:pageshown", { detail: { page: pageId, ms } }));
  }
  if (!visibleIn(mode, pageId) && !PAGES[pageId].hidden) announce(`${PAGES[pageId].title} is hidden in Simple mode`);
}

// ------------------------------------------------------------------------ engines + GPU (UX-S2)
export async function pollEngines() {
  let delay = 150;
  for (;;) {
    try {
      const s = await api.get("/v1/status");
      shell.status = s;
      shell.app = s.app;
      if (s.autosave) takeAutosave(s.autosave);
      const before = JSON.stringify(Object.fromEntries(Object.entries(shell.engines).map(([k, v]) => [k, v.state])));
      shell.engines = s.engines || {};
      const after = JSON.stringify(Object.fromEntries(Object.entries(shell.engines).map(([k, v]) => [k, v.state])));
      if (before !== after) { renderSidebar(); renderTopbar(); }
      const settled = ["thermo", "flight"].every((n) => ["ready", "error"].includes((shell.engines[n] || {}).state));
      delay = settled ? 2000 : 150;
    } catch (_) { delay = 1000; }
    await new Promise((r) => setTimeout(r, delay));
  }
}

export async function detectGpu() {
  try {
    if (!navigator.gpu) throw new Error("WebGPU is not available in this webview");
    const want = (prefs.gpu || {}).preference;                    // T25 (SET-07): a request; which card answers is the system's choice
    const ad = await navigator.gpu.requestAdapter(want === "high-performance" || want === "low-power" ? { powerPreference: want } : {});
    if (!ad) throw new Error("no WebGPU adapter");
    const info = ad.info || (ad.requestAdapterInfo ? await ad.requestAdapterInfo() : {});
    shell.gpu = { state: "ready", label: [info.vendor, info.description || info.architecture].filter(Boolean).join(" ") || "WebGPU adapter" };
  } catch (e) {
    shell.gpu = { state: "error", label: String(e.message || e) };
  }
  renderSidebar();
  renderStatusbar();
}

// ------------------------------------------------------------------------ keyboard (UX-K1)
export function bindShellKeys() {
  registerKeys([
    { id: "toggle_sidebar", keys: "Ctrl+B", label: "Toggle sidebar", run: () => toggleSidebar() },
    { id: "toggle_inputs", keys: "Ctrl+\\", label: "Toggle input column", run: () => { const pg = shell.pages.get(shell.page); if (pg && pg.frame) pg.frame.toggleInputs(); } },
    { id: "next_tab", keys: "Ctrl+Tab", label: "Next sub-tab", run: () => { const pg = shell.pages.get(shell.page); if (pg && pg.frame) pg.frame.cycleTab(1); } },
    { id: "prev_tab", keys: "Ctrl+Shift+Tab", label: "Previous sub-tab", run: () => { const pg = shell.pages.get(shell.page); if (pg && pg.frame) pg.frame.cycleTab(-1); } },
    { id: "zoom_in", keys: "Ctrl+=", alt: ["Ctrl++"], label: "Zoom in", run: () => setLastAction(`Zoom ${Math.round(100 * zoomStep(1))} %`), global: true },
    { id: "zoom_out", keys: "Ctrl+-", label: "Zoom out", run: () => setLastAction(`Zoom ${Math.round(100 * zoomStep(-1))} %`), global: true },
    { id: "zoom_reset", keys: "Ctrl+0", label: "Reset zoom", run: () => setLastAction(`Zoom ${Math.round(100 * zoomStep(0))} %`), global: true },
    { id: "solve_page", keys: "Ctrl+Enter", label: "Solve / run (primary button)", run: () => runPrimary(), global: true },
    { id: "cancel", keys: "Escape", label: "Cancel running job", run: () => cancelPrimary(), passive: true, fixed: true },
    { id: "new", keys: "Ctrl+N", label: "New project", run: () => import("./pages/wizard.js").then((m) => m.openWizard()), global: true },
    { id: "save", keys: "Ctrl+S", label: "Save", run: () => doSave(false), global: true },
    { id: "save_as", keys: "Ctrl+Shift+S", label: "Save as", run: () => doSave(true), global: true },
    { id: "open", keys: "Ctrl+O", label: "Open", run: () => { const f = document.querySelector('#topbar input[type="file"]'); if (f) f.click(); }, global: true },
    { id: "undo", keys: "Ctrl+Z", label: "Undo", run: () => doUndo(), inField: true },
    { id: "redo", keys: "Ctrl+Y", label: "Redo", run: () => doRedo(), inField: true },
    ...Array.from({ length: 9 }, (_, i) => ({ id: `module_${i + 1}`, keys: `Alt+${i + 1}`, label: i ? `Go to module ${i + 1}` : "Go to module 1 to 9", global: true, fixed: true,
      run: () => { const ids = orderedPages((project.status && project.status.mode) || "full"); if (ids[i]) location.hash = `#/${ids[i]}`; } })),
    { id: "help", keys: "F1", label: "Context help for the focused field", run: () => contextHelp(), global: true },
  ]);
}

/** T32 (HLP-01): the guide of a page in the Help page. */
export function openGuide(pageId = shell.page) { window.__rsGuideFor = pageId; import("./search.js").then((m) => m.openPage("help", "Guide")).catch((e) => toastError("The guide did not open", e)); }

/** F1 (UX-HE1): what the focused field means, with the ways on to the page's guide and its methods. */
async function contextHelp() {
  const el = document.activeElement, page = shell.page;
  try { await loadFields(); } catch (e) { /* the field's own tip still answers */ }
  const help = await helpPages();
  openDrawer("help", helpCard(el, page, { hasGuide: help.guides.has(page), hasMethods: help.methods.has(page),
    guide: (p) => { closeDrawer(); openGuide(p); }, methods: (p) => { window.__rsHelpFor = p; closeDrawer(); location.hash = "#/help"; } }));
}
let helpKnown = null;
/** Which pages have a guide and which a methods page. */
const helpPages = () => helpKnown || (helpKnown = Promise.all([api.get("/v1/help/guide"), api.get("/v1/help/index")])
  .then(([g, ix]) => ({ guides: new Set(g.pages.map((p) => p.page)), methods: new Set(ix.methods.map((m) => m.module)) })).catch(() => { helpKnown = null; return { guides: new Set(), methods: new Set() }; }));
