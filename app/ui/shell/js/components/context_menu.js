// Right-click menus (SH-07, T25). A component says once what its menu holds, contextMenu(el, items); one listener on the document finds the
// innermost one under the pointer. Shift+F10 and the Menu key open the same menu at the focused element (UX-A2). Where nothing is registered,
// and in text fields and on selected text, the window's own menu opens (cut, copy, paste).
import { h } from "../dom.js";
import { menu } from "./overlay.js";

/** items: a list for overlay.js menu(), or a function of the event that returns one (null: not here). */
export function contextMenu(el, items, label = "Menu") {
  el._ctx = { items, label };
  return el;
}

/** Open a menu at the pointer (e.clientX, e.clientY), or beside `at` when there is no pointer. Focus goes back to where it was. */
export function openMenuAt(e, items, label, at = null) {
  const layer = document.getElementById("overlay-layer") || document.body;
  const back = document.activeElement;
  const r = at ? at.getBoundingClientRect() : null;
  const spot = h("span", { "aria-hidden": "true" });
  Object.assign(spot.style, { position: "fixed", left: `${r ? r.left + Math.min(24, r.width) : e.clientX}px`, top: `${r ? r.top + Math.min(24, r.height) : e.clientY}px`, width: "0", height: "0" });
  layer.append(spot);
  return menu(spot, items, { label, onClose: () => {
    spot.remove();
    if (back && back.isConnected && (!document.activeElement || document.activeElement === document.body)) back.focus({ preventScroll: true });
  } });
}

function find(from, e) {
  for (let el = from; el; el = el.parentElement) {
    if (!el._ctx) continue;
    const list = typeof el._ctx.items === "function" ? el._ctx.items(e) : el._ctx.items;
    if (list && list.length) return { el, list, label: el._ctx.label };
  }
  return null;
}

const ownText = (t) => t && t.closest && t.closest("input:not([type=checkbox]):not([type=radio]):not([type=range]), textarea, select, [contenteditable=true], .scrim");

export function installContextMenus() {
  document.addEventListener("contextmenu", (e) => {
    if (e.defaultPrevented || ownText(e.target) || String(getSelection() || "").trim()) return;
    const m = find(e.target, e);
    if (!m) return;
    e.preventDefault();
    openMenuAt(e, m.list, m.label);
  });
  document.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || !((e.shiftKey && e.key === "F10") || e.key === "ContextMenu")) return;
    const t = document.activeElement;
    if (!t || ownText(t)) return;
    const m = find(t, null);
    if (!m) return;
    e.preventDefault();
    openMenuAt(null, m.list, m.label, t === document.body || t.id === "main" ? m.el : t);
  });
}
