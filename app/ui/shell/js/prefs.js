// UI preferences (UX-T1 theme, UX-T2 accent, UX-T7 zoom, UX-T8 density, reduce motion, units,
// layout per page). Stored by the sidecar (GET/PUT /v1/prefs): the UI's origin has a new random
// port every launch, so browser storage would forget them.
import { api } from "./api.js";

export const THEMES = [["dark", "Dark"], ["light", "Light"], ["hc-dark", "High contrast dark"], ["hc-light", "High contrast light"]];
export const ACCENTS = [["blue", "Blue"], ["teal", "Teal"], ["violet", "Violet"], ["orange", "Orange"], ["green", "Green"]];
export const ZOOMS = [0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5];

const DEFAULTS = { theme: "dark", accent: "blue", zoom: 1.0, density: "comfortable", reduce_motion: false,
  unit_system: "SI", unit_overrides: {}, sci_notation: true, sidebar_collapsed: false, layout: {}, recent: [] };

export const prefs = { ...DEFAULTS };
const subs = new Set();
let pending = {};
let timer = null;

export function onPrefs(fn) { subs.add(fn); return () => subs.delete(fn); }

export function apply() {
  const r = document.documentElement;
  r.dataset.theme = prefs.theme;
  r.dataset.accent = prefs.accent;
  r.dataset.density = prefs.density;
  r.dataset.motion = prefs.reduce_motion ? "reduced" : "full";
  r.style.setProperty("--zoom", String(prefs.zoom));
}

export async function load() {
  try {
    Object.assign(prefs, await api.get("/v1/prefs"));
  } catch (_) { /* defaults; the shell must still open (UX-S2) */ }
  apply();
  return prefs;
}

/** Change preferences now (live, no restart: UX-T1) and save them shortly after. */
export function set(patch, { save = true } = {}) {
  const changed = Object.keys(patch).filter((k) => JSON.stringify(prefs[k]) !== JSON.stringify(patch[k]));
  if (patch.layout) patch = { ...patch, layout: { ...prefs.layout, ...patch.layout } };
  Object.assign(prefs, patch);
  apply();
  if (save) {
    pending = { ...pending, ...patch };
    clearTimeout(timer);
    timer = setTimeout(flush, 250);
  }
  if (changed.length) for (const fn of [...subs]) fn(prefs, changed);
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

export function setPageLayout(pageId, patch) {
  set({ layout: { [pageId]: { ...pageLayout(pageId), ...patch } } });
}
