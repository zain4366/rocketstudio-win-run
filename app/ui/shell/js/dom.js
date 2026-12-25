// Small DOM helpers shared by every component. No framework, no build step (ADR-008 notes).
import { ICONS } from "../vendor/lucide/icons.js";

let uidN = 0;
export const SVG_NS = "http://www.w3.org/2000/svg";
export const uid = (p = "rs") => `${p}-${++uidN}`;

/** h("button.btn.primary", {onclick, "aria-label": ...}, children...) */
export function h(spec, attrs, ...children) {
  const m = /^([a-z0-9-]+)?((?:[.#][\w-]+)*)$/i.exec(spec) || [];
  const el = document.createElement(m[1] || "div");
  for (const part of (m[2] || "").match(/[.#][\w-]+/g) || []) {
    if (part[0] === ".") el.classList.add(part.slice(1));
    else el.id = part.slice(1);
  }
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    children.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "class") el.classList.add(...String(v).split(/\s+/).filter(Boolean));
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k === "text") el.textContent = v;
    else if (k === "value") el.value = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, String(v));
  }
  // No browser autofill or history suggestions on any field (offline rule, ADR-003).
  if ((el.tagName === "INPUT" || el.tagName === "TEXTAREA") && !el.hasAttribute("autocomplete")) el.setAttribute("autocomplete", "off");
  append(el, children);
  return el;
}

export function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** Lucide icon as inline SVG (stroke 1.75; 16 px in controls, 20 px in the sidebar, UI_SPEC 2.3).
 *  Each icon's markup is parsed once and cloned afterwards (start-up time, UX-S2). */
const iconCache = new Map();
function iconTemplate(name) {
  let t = iconCache.get(name);
  if (!t) {
    t = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    t.setAttribute("viewBox", "0 0 24 24");
    t.setAttribute("fill", "none");
    t.setAttribute("stroke", "currentColor");
    t.setAttribute("stroke-width", "1.75");
    t.setAttribute("stroke-linecap", "round");
    t.setAttribute("stroke-linejoin", "round");
    t.innerHTML = ICONS[name] || ICONS["circle-question-mark"];
    iconCache.set(name, t);
  }
  return t;
}

export function icon(name, size = "ctl", label = null) {
  const svg = iconTemplate(name).cloneNode(true);
  svg.classList.add("icon", `icon-${size}`);
  if (label) { svg.setAttribute("role", "img"); svg.setAttribute("aria-label", label); }
  else svg.setAttribute("aria-hidden", "true");
  return svg;
}

export const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

export function debounce(fn, ms) {
  let t = null;
  const d = (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  d.flush = (...a) => { clearTimeout(t); fn(...a); };
  return d;
}

let live = null;
/** Polite screen-reader announcement (UX-A4). */
export function announce(text) {
  if (!live) {
    live = h("div.sr-only", { "aria-live": "polite", role: "status" });
    document.body.append(live);
  }
  live.textContent = "";
  requestAnimationFrame(() => { live.textContent = text; });
}

export function cssVar(name, el = document.documentElement) {
  return getComputedStyle(el).getPropertyValue(name).trim();
}

/** The engine's reasons ("the project has no rocket yet", "import a file") joined with full stops, as sentences; `first`: the start of the text too. */
export const sentences = (text, first = true) => String(text).trim().replace(/([^.]\. +)([a-z])/g, (m, a, b, i, all) => (/\b(e\.g|i\.e|cf|vs)\. +$/.test(all.slice(0, i + a.length)) ? m : a + b.toUpperCase()))
  .replace(/^[a-z]/, (c) => (first ? c.toUpperCase() : c));

/** v to n significant digits as people write it: 1620, not 1.62e+3 (a very small number keeps its power of ten). */
export const digits = (v, n = 3) => { const s = Number(v).toPrecision(n); return s.includes("e+") ? String(+s) : s; };

export const nextFrame = () => new Promise((r) => requestAnimationFrame(() => r()));

/** Focusable descendants in DOM order (for focus traps and roving focus). */
export function focusables(root) {
  return [...root.querySelectorAll(
    'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
  )].filter((e) => e.offsetParent !== null || e === document.activeElement);
}

export function download(filename, text) {
  // RPT-04: the webview has no download handler, so files are saved by the sidecar (export route)
  return import("./api.js").then(({ api }) => api.post("/v1/export/save", { filename, text }));
}
