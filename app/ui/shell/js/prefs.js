// UI preferences (UX-T1 theme, UX-T2 accent, UX-T7 zoom, UX-T8 density, reduce motion, units,
// layout per page). Stored by the sidecar (GET/PUT /v1/prefs): the UI's origin has a new random
// port every launch, so browser storage would forget them.
import { api } from "./api.js";

export const THEMES = [["dark", "Dark"], ["light", "Light"], ["hc-dark", "High contrast dark"], ["hc-light", "High contrast light"]];
export const ACCENTS = [["blue", "Blue"], ["teal", "Teal"], ["violet", "Violet"], ["orange", "Orange"], ["green", "Green"]];
export const ZOOMS = [0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5];

const DEFAULTS = { theme: "dark", contrast_follow: true, accent: "blue", zoom: 1.0, density: "comfortable", reduce_motion: false,
  unit_system: "SI", unit_overrides: {}, sci_notation: true, sidebar_collapsed: false, layout: {}, recent: [], tour: {},
  decimals: -1, font_size: "normal", plot_style: {}, shortcuts: {}, gpu: {} };           // T25 (SET-01, SET-02, UI-02, SH-07, SET-07)
/** T25 (UI-02): how much larger than normal the text is; the rows of tables and forms grow with it (css/tokens.css --fs-k). */
export const FONT_SIZES = { small: 0.92, normal: 1, large: 1.12, larger: 1.25 };

export const prefs = { ...DEFAULTS };
/** True once the sidecar has sent the preferences: until then a page must not act on a missing answer (T32). */
export let stored = false;
const subs = new Set();
let pending = {};
let timer = null;

export function onPrefs(fn) { subs.add(fn); return () => subs.delete(fn); }

// T32 (UI-01, ADR-036 decision 5): Windows' contrast themes. While one is on, the app shows its own high-contrast theme, dark or light as Windows is, until the user picks a theme here.
const asks = (q) => typeof matchMedia === "function" && matchMedia(q).matches;
export const contrastTheme = () => (asks("(forced-colors: active)") || asks("(prefers-contrast: more)") ? (asks("(prefers-color-scheme: light)") ? "hc-light" : "hc-dark") : null);
/** The theme on the screen now; prefs.theme is the one the user chose for Windows' ordinary colours. */
export const themeNow = () => (prefs.contrast_follow && contrastTheme()) || prefs.theme;
/** What to store when the user picks a theme: their choice stays, also beside a contrast theme. */
export const themeChoice = (theme) => ({ theme, ...(contrastTheme() ? { contrast_follow: false } : {}) });
if (typeof matchMedia === "function") for (const q of ["(forced-colors: active)", "(prefers-contrast: more)", "(prefers-color-scheme: light)"]) {
  matchMedia(q).addEventListener("change", () => { if (document.documentElement.dataset.theme !== themeNow()) { apply(); for (const fn of [...subs]) fn(prefs, ["theme"]); } });
}

export function apply() {
  const r = document.documentElement;
  r.dataset.theme = themeNow();
  r.dataset.accent = prefs.accent;
  r.dataset.density = prefs.density;
  r.dataset.motion = prefs.reduce_motion ? "reduced" : "full";
  r.style.setProperty("--zoom", String(prefs.zoom));
  r.style.setProperty("--fs-k", String(FONT_SIZES[prefs.font_size] || 1));
}

/** T25: preferences as the sidecar has just stored them (Settings, an import): the page follows without saving them again. */
export function adopt(p) {
  const changed = Object.keys(p).filter((k) => JSON.stringify(prefs[k]) !== JSON.stringify(p[k]));
  Object.assign(prefs, p);
  if (!changed.length) return;
  if (changed.includes("contrast_follow") && !changed.includes("theme")) changed.push("theme");
  apply();
  for (const fn of [...subs]) fn(prefs, changed);
}

export async function load() {
  try {
    Object.assign(prefs, await api.get("/v1/prefs"));
    stored = true;
  } catch (_) { /* defaults; the shell must still open (UX-S2) */ }
  apply();
  return prefs;
}

/** Change preferences now (live, no restart: UX-T1) and save them shortly after. quiet: nothing on the page depends on it. */
export function set(patch, { save = true, quiet = false } = {}) {
  const changed = Object.keys(patch).filter((k) => JSON.stringify(prefs[k]) !== JSON.stringify(patch[k]));
  if (patch.layout) patch = { ...patch, layout: { ...prefs.layout, ...patch.layout } };
  Object.assign(prefs, patch);
  if (changed.includes("contrast_follow") && !changed.includes("theme")) changed.push("theme");
  if (!quiet) apply();
  if (save) {
    pending = { ...pending, ...patch };
    clearTimeout(timer);
    timer = setTimeout(flush, 250);
  }
  if (changed.length && !quiet) for (const fn of [...subs]) fn(prefs, changed);
}

export async function flush() {
  clearTimeout(timer);
  const p = pending;
  pending = {};
  if (!Object.keys(p).length) return;
  try { await api.put("/v1/prefs", p); } catch (_) { /* kept in memory for this session */ }
}

export function zoomStep(dir) {
  const i = ZOOMS.findIndex((z) => Math.abs(z - prefs.zoom) < 1e-6);
  const j = dir === 0 ? ZOOMS.indexOf(1.0) : Math.min(ZOOMS.length - 1, Math.max(0, (i < 0 ? 1 : i) + dir));
  set({ zoom: ZOOMS[j] });
  return ZOOMS[j];
}

export function pageLayout(pageId) {
  return prefs.layout[pageId] || {};
}

export function setPageLayout(pageId, patch, opts) {
  set({ layout: { [pageId]: { ...pageLayout(pageId), ...patch } } }, opts);
}
