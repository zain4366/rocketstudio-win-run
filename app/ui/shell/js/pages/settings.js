// Settings (T25; UI_SPEC 5.18 UX-SE1; SET-01 to SET-09): the list of sections with one search box on the left (the same index as the command
// palette, A16), the section on the right with "Reset section"; the settings travel as one file (SET-05). What there is, what each setting may
// hold and its words come from the sidecar (GET /v1/settings, core/settings_file.py); a change is stored at once and the page follows
// (prefs.adopt). Appearance, Units, Solvers and Launch site defaults are drawn here, the other sections in settings_more.js.
import { h, icon, uid } from "../dom.js";
import { api } from "../api.js";
import { PAGES } from "../nav.js";
import { prefs, adopt, onPrefs, themeChoice, themeNow } from "../prefs.js";
import { segmented } from "../components/inputs.js";
import { card } from "../components/card.js";
import { kpi } from "../components/kpi.js";
import { stateBadge } from "../components/badge.js";
import { toast, toastError } from "../components/toast.js";
import { setLastAction, renderTopbar } from "../shell.js";
import { finder, go } from "../search.js";
import { unitTable } from "../format.js";
import * as more from "./settings_more.js";

const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };

/** What the page knows of the settings: rows by key; set() stores and spreads; every control on the page follows its value. */
export const settings = {
  rows: new Map(), controls: new Set(),
  async load() { const r = await api.get("/v1/settings"); this.take(r); return r; },
  take(r) {
    for (const s of r.settings) this.rows.set(s.key, s);
    adopt(r.prefs);
    this.sync();
  },
  sync() { for (const c of [...this.controls]) { if (!c.el.isConnected && c.seen) this.controls.delete(c); else { c.seen = c.seen || c.el.isConnected; c.show(this.value(c.key)); } } },
  value(key) { const s = this.rows.get(key); return s ? s.value : undefined; },
  async set(values, what) {
    try {
      const r = await api.post("/v1/settings/set", { values });
      this.take(r);
      if (what) setLastAction(what);
      return r;
    } catch (e) { toastError("The setting was not changed", e); this.sync(); throw e; }
  },
};

const plain = (v) => (v === null || v === undefined ? "" : String(v));
const words = (s, v) => { const c = (s.choices || []).find(([x]) => String(x) === String(v)); return c ? c[1] : typeof v === "boolean" ? (v ? "on" : "off") : plain(v) || "not set"; };

/** The control of one setting, made from what the sidecar says about it. opts: {id, segmented, label, live} */
export function control(key, opts = {}) {
  const s = settings.rows.get(key), id = opts.id || uid("set"), label = opts.label || s.label;
  const store = (v) => settings.set({ [key]: v }, `${label}: ${words(s, v)}`).catch(() => {});
  let el, show;
  if (s.choices && (opts.segmented || s.choices.length <= 4) && s.choices.every(([v]) => typeof v === "string")) {
    el = segmented({ label, options: s.choices, value: s.value, onChange: store });
    el.id = id;
    show = (v) => el.setValue(v);
  } else if (s.choices) {
    el = h("select.text-field.set-select", { id, "aria-label": label }, s.choices.map(([v, t]) => h("option", { value: String(v) }, t)));
    el.addEventListener("change", () => store(s.choices.find(([v]) => String(v) === el.value)[0]));
    show = (v) => { el.value = String(v); };
  } else if (typeof s.default === "boolean") {
    el = h("input.set-check", { type: "checkbox", id, "aria-label": label });
    el.addEventListener("change", () => store(el.checked));
    show = (v) => { el.checked = !!v; };
  } else if (s.lo !== null && s.lo !== undefined) {
    const f = h("input.num-field", { type: "text", inputmode: "decimal", id, "aria-label": `${label}${s.unit ? ` (${s.unit})` : ""}`, placeholder: s.default === null ? "not set" : String(s.default) });
    f.addEventListener("change", () => {
      const t = f.value.trim().replace(",", "."), v = t === "" ? s.default : Number(t);
      if (v !== null && !Number.isFinite(v)) { toast("error", `${label}: enter a number from ${s.lo} to ${s.hi}`); f.value = plain(settings.value(key)); return; }
      store(v);
    });
    el = h("div.num-input", f, s.unit ? h("span.set-unit.muted", s.unit === "deg" ? "°" : s.unit) : null);
    show = (v) => { if (document.activeElement !== f) f.value = plain(v); };
  } else {
    el = h("input.text-field", { type: "text", id, "aria-label": label, maxlength: "120", placeholder: "not set" });
    el.addEventListener("change", () => store(el.value.trim()));
    show = (v) => { if (document.activeElement !== el) el.value = plain(v); };
  }
  show(s.value);
  settings.controls.add({ key, el, show });
  return el;
}

/** One row: the setting's name, a plain sentence about it, its control. setting: the id the search knows it by (data/help/search.json). */
export function row(setting, title, what, ctl, wide = false) {
  return h(`div.set-row${wide ? ".wide" : ""}`, { dataset: { setting: setting || "" } }, h("div.set-text", h("div.set-title", title), what ? h("div.set-what.small.muted", what) : null), h("div.set-control", ctl));
}
/** The row of one key, all of it from the sidecar's words. */
export function auto(setting, key, opts = {}) {
  const s = settings.rows.get(key);
  const range = s.lo !== null && s.lo !== undefined && !opts.noRange ? ` ${s.lo} to ${s.hi}${s.unit === "deg" ? "°" : s.unit ? ` ${s.unit}` : ""}.` : "";
  return row(setting, opts.title || s.label, `${s.what}${range}`, control(key, opts));
}

// ------------------------------------------------------------------ Appearance (SET-02, UI-02)
const SWATCH = { blue: "#3B82F6", teal: "#14B8A6", violet: "#8B5CF6", orange: "#F97316", green: "#22C55E" };

function accents() {
  const s = settings.rows.get("accent");
  const names = s.choices.map(([v]) => v);
  const el = h("div.swatches", { role: "radiogroup", "aria-label": "Accent colour" });
  const show = (v) => { for (const b of el.children) { const on = b.dataset.accent === v; b.setAttribute("aria-checked", String(on)); b.tabIndex = on ? 0 : -1; } };
  const pick = (v) => settings.set({ accent: v }, `Accent: ${v}`).then(() => { const b = el.querySelector(`[data-accent="${v}"]`); if (b) b.focus(); }).catch(() => {});
  el.append(...s.choices.map(([v, label]) => { const b = h("button.swatch", { type: "button", role: "radio", "aria-label": label, title: label, dataset: { accent: v }, onclick: () => pick(v) }); b.style.background = SWATCH[v]; return b; }));
  el.addEventListener("keydown", (e) => {
    const d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (d) { e.preventDefault(); pick(names[(names.indexOf(settings.value("accent")) + d + names.length) % names.length]); }
  });
  show(s.value);
  settings.controls.add({ key: "accent", el, show });
  return el;
}

/** The theme on a few real parts: a card, the buttons, the badges and two curves in the chosen plot style. */
function preview() {
  const NS = "http://www.w3.org/2000/svg", W = 260, H = 96;
  const plot = document.createElementNS(NS, "svg");
  plot.setAttribute("viewBox", `0 0 ${W} ${H}`);
  plot.setAttribute("class", "prev-plot");
  plot.setAttribute("role", "img");
  plot.setAttribute("aria-label", "Two curves in the chosen plot style");
  const ys = [(x) => 0.86 * Math.sin(Math.PI * Math.min(1, x * 1.15)) ** 0.8, (x) => 0.15 + 0.62 * x ** 1.6];
  const at = (f, i) => [8 + (W - 16) * i / 12, H - 8 - (H - 20) * f(i / 12)];
  function draw() {
    const st = { lines: "normal", grid: true, points: false, ...(prefs.plot_style || {}) }, w = { thin: 0.9, normal: 1.6, thick: 2.6 }[st.lines] || 1.6;
    const kids = [];
    const add = (tag, a) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(a)) e.setAttribute(k, String(v)); kids.push(e); };
    if (st.grid) for (let i = 0; i <= 4; i++) { const y = 8 + (H - 16) * i / 4; add("line", { x1: 8, x2: W - 8, y1: y, y2: y, class: "prev-grid" }); }
    ys.forEach((f, k) => {
      const pts = Array.from({ length: 13 }, (_, i) => at(f, i));
      add("polyline", { points: pts.map((p) => p.join(",")).join(" "), fill: "none", stroke: `var(--plot-${k + 1})`, "stroke-width": w });
      if (st.points) for (const [x, y] of pts) add("circle", { cx: x, cy: y, r: w + 0.9, fill: `var(--plot-${k + 1})` });
    });
    plot.replaceChildren(...kids);
  }
  draw();
  const off = onPrefs((p, changed) => { if (!plot.isConnected) off(); else if (changed.includes("plot_style")) draw(); });
  return h("div.mini-preview", { id: "set-preview", "aria-label": "Preview of the theme" },
    kpi({ label: "Isp vacuum", value: 311.4, kind: "isp" }), h("div.prev-side", h("div.btn-row", h("span.btn.primary", "Solve"), h("span.btn", "Export")), h("div.btn-row", stateBadge("solved"), stateBadge("stale"), stateBadge("failed"))), plot);
}

/** The theme on the screen now, which a Windows contrast theme may have chosen (prefs.js, themeNow); picking one here keeps it. */
function themeRow() {
  const s = settings.rows.get("theme");
  const el = segmented({ label: s.label, options: s.choices, value: themeNow(), onChange: (v) => settings.set(themeChoice(v), `Theme: ${words(s, v)}`).catch(() => {}) });
  el.id = "set-theme";
  settings.controls.add({ key: "theme", el, show: () => el.setValue(themeNow()) });
  return row("theme", s.label, s.what, el, true);
}

const appearance = () => [
  card({ title: "Preview", collapsible: false, body: preview() }),
  card({ title: "Colours", collapsible: false, body: [themeRow(), auto("contrast_follow", "contrast_follow", { id: "set-contrast" }), row("accent", "Accent colour", settings.rows.get("accent").what, accents())] }),
  card({ title: "Size and spacing", collapsible: false, body: [
    row("zoom", "Zoom", settings.rows.get("zoom").what, zoomControl()), auto("font_size", "font_size", { id: "set-font" }), auto("density", "density", { id: "set-density" }), auto("", "sidebar_collapsed"),
    auto("reduce_motion", "reduce_motion", { id: "set-motion" })] }),
  card({ title: "Plots", collapsible: false, body: [auto("plot_style", "plot_style.lines", { id: "set-plot-lines" }), auto("plot_style", "plot_style.grid", { id: "set-plot-grid" }), auto("plot_style", "plot_style.points", { id: "set-plot-points" })] }),
  card({ title: "Language", collapsible: false, body: row("language", "Language", "The app speaks English. Other languages may follow later.", h("select.text-field.set-select", { "aria-label": "Language", disabled: true }, h("option", "English"))) }),
];

function zoomControl() {
  const s = settings.rows.get("zoom"), steps = [0.9, 1, 1.1, 1.2, 1.3, 1.4, 1.5];
  const el = h("select.text-field.set-select", { "aria-label": "UI zoom", id: "set-zoom" }, steps.map((z) => h("option", { value: String(z) }, `${Math.round(z * 100)} %`)));
  const show = (v) => { el.value = String(steps.find((z) => Math.abs(z - v) < 1e-6) ?? ""); };
  el.addEventListener("change", () => settings.set({ zoom: Number(el.value) }, `Zoom ${Math.round(100 * Number(el.value))} %`).catch(() => {}));
  show(s.value);
  settings.controls.add({ key: "zoom", el, show });
  return el;
}

// ------------------------------------------------------------------ Units (SET-01)
function units() {
  const list = h("div.ovr-list", { id: "set-overrides" });
  const draw = async () => {
    const t = await unitTable().catch(() => null);
    if (!t) return;
    const ov = settings.value("unit_overrides") || {}, sys = settings.value("unit_system");
    list.replaceChildren(...t.set_01.map((q) => {
      const qd = t.quantities[q], name = q.replace(/_/g, " ");
      const sel = h("select.unit-select", { "aria-label": `${q} unit` }, h("option", { value: "" }, `system default (${sys === "Imperial" ? qd.imperial_unit : qd.si_unit})`),
        qd.units.map((u) => h("option", { value: u.symbol, selected: ov[q] === u.symbol || null }, u.display || u.symbol)));
      sel.addEventListener("change", () => {
        const next = { ...(settings.value("unit_overrides") || {}) };
        if (sel.value) next[q] = sel.value; else delete next[q];
        settings.set({ unit_overrides: next, unit_system: "Custom" }, `Unit of ${name}: ${sel.value || "system default"}`).catch(() => {});
      });
      return h("div.ovr-row", h("span", name.charAt(0).toUpperCase() + name.slice(1)), sel);
    }));
  };
  settings.controls.add({ key: "unit_overrides", el: list, show: draw });
  draw();
  const example = h("p.small.muted", { id: "set-number-example", "aria-live": "polite" });
  const show = async () => {
    const { fmt } = await import("../format.js");
    const [a, b, c] = await Promise.all([fmt(1234.56789, "apogee"), fmt(0.0123456789, "length"), fmt(0.00012345678, "ratio")]).catch(() => []);
    if (a) example.textContent = `For example: ${a.text} · ${b.text} · ${c.text}`;
  };
  for (const key of ["decimals", "sci_notation", "unit_system", "unit_overrides"]) settings.controls.add({ key, el: example, show });
  show();
  return [card({ title: "Unit system", collapsible: false, body: [auto("unit_system", "unit_system", { segmented: true, id: "set-units" }),
    row("unit_overrides", "Unit of one quantity", "Choosing one here makes the unit system Custom.", list, true)] }),
  card({ title: "Numbers", collapsible: false, body: [auto("decimals", "decimals", { id: "set-decimals" }), auto("sci_notation", "sci_notation", { id: "set-sci" }), example,
    h("p.small.muted", "Files, exports of a project and the engine always keep every digit, in SI units.")] })];
}

// ------------------------------------------------------------------ Solvers (SET-03), Launch site defaults (SET-04)
const NEW_ONLY = "These go into new projects as ordinary inputs, so a project gives the same result on every computer. Projects you have already do not change.";

const solvers = () => [h("p.small.set-lead", NEW_ONLY),
  card({ title: "Thermochemistry", collapsible: false, body: auto("solver.thermo", "solver_defaults.thermo_model", { id: "set-thermo" }) }),
  card({ title: "Flight", collapsible: false, body: ["flight_engine", "flight_rtol", "flight_max_step_s", "flight_max_time_s"].map((k) => auto("solver.flight", `solver_defaults.${k}`, { id: `set-${k}` })) }),
  card({ title: "Monte Carlo", collapsible: false, body: ["mc_runs", "mc_seed"].map((k) => auto("solver.mc", `solver_defaults.${k}`, { id: `set-${k}` })) }),
  card({ title: "Flow field", collapsible: false, body: ["cfd_mesh", "cfd_model", "cfd_iterations", "cfd_orders"].map((k) => auto("solver.cfd", `solver_defaults.${k}`, { id: `set-${k}` })) })];

function launchSite() {
  const keys = [...settings.rows.keys()].filter((k) => k.startsWith("launch_site."));
  const fields = keys.map((key) => {
    const s = settings.rows.get(key), id = `set-site-${key.split(".")[1]}`, unit = s.unit === "deg" ? "°" : s.unit;
    const i = h("input.num-field", { id, type: "text", inputmode: "decimal", value: plain(s.value), placeholder: "not set", "aria-label": `${s.label} (${unit})` });
    settings.controls.add({ key, el: i, show: (v) => { if (document.activeElement !== i) i.value = plain(v); } });
    return { key, s, i, row: row("launch_site", s.label, `${s.what} ${s.lo} to ${s.hi}${unit === "°" ? "°" : ` ${unit}`}. Empty: the app's own default.`, h("div.num-input", i, h("span.set-unit.muted", unit))) };
  });
  const save = async () => {
    const out = {};
    for (const f of fields) {
      const t = f.i.value.trim().replace(",", "."), v = t === "" ? null : Number(t);
      if (v !== null && (!Number.isFinite(v) || v < f.s.lo || v > f.s.hi)) { toast("error", `${f.s.label}: enter ${f.s.lo} to ${f.s.hi}`); f.i.focus(); return; }
      out[f.key] = v;
    }
    await settings.set(out, "Launch-site default saved").catch(() => {});
  };
  // the atmosphere: the standard one, or the table the open project has
  const at = h("div.set-atmosphere"), show = async () => {
    const a = settings.value("atmosphere_default");
    let own = null;
    try { const m = await api.get("/v1/project/module/environment"); own = ((m.inputs || {}).atmosphere || {}).model === "custom" ? m.inputs.atmosphere : null; } catch (_) { /* no environment yet */ }
    at.replaceChildren(h("span", { id: "set-atmosphere" }, a ? `Your table${a.source ? ` (${a.source})` : ""}, ${a.rows.length} heights` : "Standard atmosphere (ISA 1976)"),
      a ? h("button.btn", { type: "button", id: "set-atm-isa", onclick: () => settings.set({ atmosphere_default: null }, "Atmosphere: standard").catch(() => {}) }, "Use the standard atmosphere") : "",
      own ? h("button.btn", { type: "button", id: "set-atm-project", onclick: () => settings.set({ atmosphere_default: own }, "Atmosphere: the open project's table").catch(() => {}) }, "Use the open project's table") : "");
  };
  settings.controls.add({ key: "atmosphere_default", el: at, show });
  show();
  return [h("p.small.set-lead", NEW_ONLY), card({ title: "Launch site", collapsible: false, body: [...fields.map((f) => f.row),
    h("div.btn-row", h("button.btn.primary", { type: "button", id: "set-site-save", onclick: save }, icon("save"), "Save as default"))] }),
  card({ title: "Atmosphere", collapsible: false, body: row("atmosphere_default", "Atmosphere", "A table of your own is read from a CSV file on the Flight page; from there it can become the default.", at) })];
}

// ------------------------------------------------------------------ the page (UX-SE1)
const DRAW = { Appearance: appearance, Units: units, Solvers: solvers, "Launch site defaults": launchSite };
const WHAT = {
  Appearance: "How the window looks.", Units: "What you see. Projects always store SI units.", Solvers: "What new projects start with.", "Launch site defaults": "Where new projects fly from.",
  "Libraries & data folder": "Where your motors, propellants, sites and results are kept.", "Online data": "Off by default. Nothing is sent until you press a Download button.",
  GPU: "The graphics card for drawings and flow fields.", Reports: "What the reports of new projects say and hold.", "Safety checks": "The limits your design is checked against.",
  Plugins: "Your own Python files that take part in a flight. Off by default.", "AI agents": "Lets an AI program on this computer use the app. Off by default.", Shortcuts: "Give any action other keys.",
  Advanced: "Autosave, stored runs, diagnostics and starting again.",
};
const RESET_ID = { "Safety checks": "set-lim-reset", "Launch site defaults": "set-site-reset" };         // the names earlier page runs know

export async function settingsPage(id, p) {
  const tabs = (p || PAGES.settings).tabs;
  const nav = h("nav.settings-nav", { "aria-label": "Settings sections" }), panel = h("div.settings-panel");
  const input = h("input.text-field", { type: "search", id: "set-search", placeholder: "Find a setting", "aria-label": "Search settings and everything else" });
  const results = h("div.settings-found", { hidden: true });
  const f = finder(input, { id: "set-found", limit: 10, empty: false, onGo: (e) => { input.value = ""; f.ask(); results.hidden = true; go(e); } });
  results.append(...f.el);
  input.addEventListener("input", () => { results.hidden = !input.value.trim(); });
  input.addEventListener("keydown", (e) => { if (e.key === "Escape" && input.value) { e.preventDefault(); e.stopPropagation(); input.value = ""; f.ask(); results.hidden = true; } });
  let current = tabs[0], pg = null, fresh = true;           // fresh: drawn a moment ago, by the visit that made the page
  tabs.forEach((s) => nav.append(h("button", { type: "button", onclick: () => show(s) }, s)));

  async function reset(section) {
    try {
      const r = await api.post("/v1/settings/reset", { section });
      settings.take(r);
      setLastAction(`${section}: back to the defaults`);
      toast("success", `${section} reset`, { message: r.changed.length ? `${r.changed.length} setting${r.changed.length > 1 ? "s" : ""} went back to the default.` : "Everything was at its default already." });
      show(section);
      return r;
    } catch (e) { toastError("The section was not reset", e); return null; }
  }

  /** Show a section; focus: a setting's id (data/help/search.json), which is brought into view and gets the focus. */
  function show(name, focus = null) {
    if (!tabs.includes(name)) return;
    current = name;
    if (pg) { pg.tab = name; if (!pg.el.hidden) renderTopbar(); }
    nav.querySelectorAll("button").forEach((b) => b.setAttribute("aria-current", String(b.textContent === name)));
    settings.controls.clear();
    const body = (DRAW[name] || more.DRAW[name])({ show, reset, exportFile, importFile });
    panel.replaceChildren(h("div.settings-head", h("div", h("h2.settings-title", name), h("p.small.muted", WHAT[name])),
      ["Libraries & data folder", "Shortcuts", "Advanced"].includes(name) && name !== "Shortcuts" ? null
        : h("button.btn", { type: "button", id: RESET_ID[name] || "set-reset", onclick: () => reset(name) }, icon("rotate-ccw"), "Reset section")), ...body);
    panel.scrollTop = 0;
    if (focus) bring(focus, name);
  }

  function bring(setting, section, tries = 40) {
    if (current !== section) return;
    const r = panel.querySelector(`[data-setting="${setting}"]`);
    if (!r) { if (tries) setTimeout(() => bring(setting, section, tries - 1), 75); return; }
    panel.querySelectorAll(".set-row.found").forEach((x) => x.classList.remove("found"));
    r.classList.add("found");
    r.scrollIntoView({ block: "center" });
    const c = r.querySelector("input:not([disabled]), select:not([disabled]), button:not([disabled]):not([tabindex='-1'])");
    if (c) c.focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------- the settings file (SET-05)
  async function exportFile() {
    try {
      const r = await api.post("/v1/settings/export", { save: true });
      setLastAction("Settings exported");
      toast("success", "Settings exported", { message: r.path });
      return r;
    } catch (e) { toastError("The settings were not exported", e); return null; }
  }
  const file = h("input", { type: "file", id: "set-import-file", accept: ".json,application/json", hidden: true, "aria-hidden": "true", tabindex: "-1" });
  file.addEventListener("change", async () => {
    const x = file.files[0];
    file.value = "";
    if (!x) return;
    try {
      const r = await api.post("/v1/settings/import", { text: await x.text() });
      settings.take(r);
      show(current);
      setLastAction("Settings imported");
      toast("success", `${r.count} settings read, ${r.changed.length} changed`, { message: `Left as they are, for your safety: ${r.left.map((l) => `${l.title} (${l.on ? "on" : "off"})`).join(", ")}.` });
    } catch (e) { toast("error", "Nothing was imported", { message: errText(e) }); }
  });
  const importFile = () => file.click();

  const el = h("div.settings", h("div.settings-side", h("div.settings-search", icon("search"), input), results, nav,
    h("div.settings-file", h("button.btn", { type: "button", id: "set-export", onclick: exportFile }, icon("download"), "Export settings"),
      h("button.btn", { type: "button", id: "set-import", onclick: importFile }, icon("folder-open"), "Import settings"), file)), panel);
  const wanted = () => { const s = sessionStorage.getItem("rs-settings-section"); sessionStorage.removeItem("rs-settings-section"); return s; };
  await settings.load();
  // the window's own controls (Ctrl and +, the unit pill) change preferences too
  onPrefs((pr, changed) => {
    for (const [key, s] of settings.rows) { const [g, k] = key.split("."); if (changed.includes(g) && g !== "plugins") { const v = k ? (pr[g] || {})[k] : pr[g]; s.value = v === undefined || v === null ? s.default : v; } }
    settings.sync();
  });
  pg = { el, show, tab: current, reset, exportFile, importFile, onVisible: (on) => { if (!on) return; const s = wanted(); if (s) show(s); else if (!fresh) more.visible(current, show); fresh = false; } };
  show(wanted() || current);
  window.__settings = pg;
  return pg;
}
