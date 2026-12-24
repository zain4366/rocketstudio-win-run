// Floating things: positioning, popovers, menus (UX-C5 overflow menu), tooltips (UX-C15).
// Shadows only on floating things (UI_SPEC 2.3). Esc closes; focus returns to the opener (UX-A2).
import { h, uid, focusables } from "../dom.js";

const layer = () => document.getElementById("overlay-layer") || document.body;

/** Place `el` next to `anchor`, preferring `side`, flipping to stay on screen and never covering
 *  the anchor (UX-C15: never hide the field being edited). */
export function place(el, anchor, side = "bottom", gap = 6) {
  const a = anchor.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  const W = window.innerWidth, H = window.innerHeight;
  const sides = side === "top" ? ["top", "bottom", "right", "left"]
    : side === "right" ? ["right", "left", "bottom", "top"] : side === "left" ? ["left", "right", "bottom", "top"]
      : ["bottom", "top", "right", "left"];
  for (const s of sides) {
    let x, y;
    if (s === "bottom") { x = a.left; y = a.bottom + gap; }
    if (s === "top") { x = a.left; y = a.top - r.height - gap; }
    if (s === "right") { x = a.right + gap; y = a.top; }
    if (s === "left") { x = a.left - r.width - gap; y = a.top; }
    if ((s === "bottom" || s === "top") && x + r.width > W - 8) x = Math.max(8, W - 8 - r.width);
    if ((s === "left" || s === "right") && y + r.height > H - 8) y = Math.max(8, H - 8 - r.height);
    const fits = x >= 4 && y >= 4 && x + r.width <= W - 4 && y + r.height <= H - 4;
    if (fits || s === sides[sides.length - 1]) {
      el.style.left = `${Math.round(Math.max(4, x))}px`;
      el.style.top = `${Math.round(Math.max(4, y))}px`;
      el.dataset.side = s;
      return s;
    }
  }
  return side;
}

let openPop = null;

/** A popover anchored to `anchor`; content is a Node. Returns {el, close}. */
export function popover(anchor, content, { side = "bottom", label = "", role = "dialog", onClose, cls = "" } = {}) {
  closePopover();
  const el = h(`div.popover${cls ? "." + cls : ""}`, { role, "aria-label": label || null, tabindex: "-1" }, content);
  layer().append(el);
  place(el, anchor, side);
  anchor.setAttribute("aria-expanded", "true");
  const close = (refocus = true) => {
    if (!el.isConnected) return;
    el.remove();
    anchor.setAttribute("aria-expanded", "false");
    document.removeEventListener("mousedown", outside, true);
    document.removeEventListener("keydown", key, true);
    if (openPop && openPop.el === el) openPop = null;
    if (refocus && anchor.isConnected) anchor.focus();
    if (onClose) onClose();
  };
  const outside = (e) => { if (!el.contains(e.target) && !anchor.contains(e.target)) close(false); };
  const key = (e) => {
    if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); close(); }
    else if (e.key === "Tab" && role === "dialog") {
      const f = focusables(el);
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    }
  };
  setTimeout(() => document.addEventListener("mousedown", outside, true), 0);
  document.addEventListener("keydown", key, true);
  openPop = { el, close };
  requestAnimationFrame(() => { const f = focusables(el); (f[0] || el).focus(); });
  return openPop;
}

export function closePopover() { if (openPop) openPop.close(false); }

/** Menu (role=menu) with arrow-key navigation. items: [{label, icon?, onSelect, disabled?}] */
export function menu(anchor, items, { label = "Menu", side = "bottom", onClose } = {}) {
  const list = h("div.menu", { role: "menu", "aria-label": label });
  let pop;
  const buttons = items.map((it) => {
    if (it === "-") { list.append(h("div.menu-sep", { role: "separator" })); return null; }
    const b = h("button.menu-item", { role: "menuitem", type: "button", disabled: it.disabled || null,
      title: it.disabled && it.reason ? it.reason : null,
      onclick: () => { pop.close(); it.onSelect && it.onSelect(); } }, it.label);
    list.append(b);
    return b;
  }).filter(Boolean);
  list.addEventListener("keydown", (e) => {
    const i = buttons.indexOf(document.activeElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const en = buttons.filter((b) => !b.disabled);
      const j = en.indexOf(document.activeElement);
      const n = e.key === "ArrowDown" ? (j + 1) % en.length : (j - 1 + en.length) % en.length;
      en[n].focus();
    } else if (e.key === "Home") { e.preventDefault(); buttons[0].focus(); }
    else if (e.key === "End") { e.preventDefault(); buttons[buttons.length - 1].focus(); }
    else if (e.key === "Tab") { e.preventDefault(); pop.close(); }
    void i;
  });
  pop = popover(anchor, list, { side, label, role: "menu", cls: "menu-pop", onClose });
  anchor.setAttribute("aria-haspopup", "menu");
  return pop;
}

// ------------------------------------------------------------------ tooltips (UX-C15)
let tipEl = null;
let tipTimer = null;
let tipAnchor = null;
const TIP_DELAY = 400;

function showTip(anchor) {
  const t = anchor._tip;
  if (!t) return;
  hideTip();
  tipAnchor = anchor;
  const body = typeof t === "function" ? t() : t;
  tipEl = h("div.tooltip", { role: "tooltip", id: anchor._tipId }, body);
  layer().append(tipEl);
  place(tipEl, anchor, anchor._tipSide || "top");
}

function hideTip() {
  clearTimeout(tipTimer);
  if (tipEl) { tipEl.remove(); tipEl = null; tipAnchor = null; }
}

// T16: a tooltip whose anchor left the page (a KPI card re-rendered under the pointer, a page switch) never gets its
// mouseleave: drop it when the anchor is gone or hidden, checked on DOM changes, pointer moves, scrolls and hash changes
const dropOrphanTip = () => { if (tipEl && tipAnchor && (!tipAnchor.isConnected || tipAnchor.closest("[hidden]"))) hideTip(); };
if (typeof document !== "undefined") {
  document.addEventListener("pointermove", dropOrphanTip, { passive: true });
  document.addEventListener("scroll", dropOrphanTip, { passive: true, capture: true });
  addEventListener("hashchange", dropOrphanTip);
  if (typeof MutationObserver !== "undefined") {
    let pending = false;
    new MutationObserver(() => { if (!tipEl || pending) return; pending = true; requestAnimationFrame(() => { pending = false; dropOrphanTip(); }); })
      .observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  }
}

/** Attach a tooltip: content is text, a Node, or a function returning one. 400 ms delay; shown on
 *  hover and on keyboard focus; never over the anchor (placed above, else below). */
export function tooltip(anchor, content, side = "top") {
  anchor._tip = content;
  anchor._tipSide = side;
  anchor._tipId = anchor._tipId || uid("tip");
  anchor.setAttribute("aria-describedby", anchor._tipId);
  if (anchor._tipBound) return anchor;
  anchor._tipBound = true;
  const later = () => { clearTimeout(tipTimer); tipTimer = setTimeout(() => showTip(anchor), TIP_DELAY); };
  anchor.addEventListener("mouseenter", later);
  anchor.addEventListener("focusin", later);
  anchor.addEventListener("mouseleave", hideTip);
  anchor.addEventListener("focusout", hideTip);
  anchor.addEventListener("keydown", (e) => { if (e.key === "Escape" && tipAnchor === anchor) hideTip(); });
  return anchor;
}

/** UX-C15 field tooltip body: definition, symbol, units, valid range, source. */
export function fieldTip({ title, symbol, definition, units, range, source }) {
  return h("div.tip-field",
    h("div.tip-title", title, symbol ? h("span.tip-sym", ` ${symbol}`) : null),
    definition ? h("div", definition) : null,
    units ? h("div.tip-row", h("span", "Units"), h("span.mono", units)) : null,
    range ? h("div.tip-row", h("span", "Valid range"), h("span.mono", range)) : null,
    source ? h("div.tip-row", h("span", "Source"), h("span", source)) : null);
}
