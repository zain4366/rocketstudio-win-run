// UX-C11 toasts (bottom-right, stack of 3; success/info leave after 4 s; errors stay until closed,
// A15) and inline banners for warnings that matter. Errors say what, why and how to fix (UX-P4).
import { h, icon, announce, sentences } from "../dom.js";

const ICON = { success: "circle-check", info: "info", warning: "triangle-exclamation-point", error: "circle-x" };
const AUTO_MS = 4000;
const MAX = 3;

function box() {
  let b = document.getElementById("toasts");
  if (!b) {
    b = h("div.toasts#toasts", { "aria-live": "polite", "aria-relevant": "additions" });
    document.body.append(b);
  }
  return b;
}

export function toast(kind, title, info = {}) {
  const lines = [info.message, info.why && `Why: ${info.why}`, info.fix && `Fix: ${info.fix}`].filter(Boolean);
  const close = h("button.icon-btn.toast-close", { type: "button", "aria-label": "Dismiss notification" }, icon("x"));
  const t = h(`div.toast.${kind}`, { role: kind === "error" ? "alert" : "status", dataset: { kind } },
    h("span.toast-icon", icon(ICON[kind] || "info", "ctl", kind)),
    h("div.toast-text", h("div.toast-title", title), lines.map((l) => h("div.toast-line", l))),
    close);
  const remove = () => { t.classList.add("leaving"); setTimeout(() => t.remove(), 160); };
  close.addEventListener("click", remove);
  const b = box();
  b.append(t);
  // keep at most 3: drop the oldest non-error first, errors only when nothing else is left
  while (b.children.length > MAX) {
    const victim = [...b.children].find((c) => c.dataset.kind !== "error") || b.firstElementChild;
    victim.remove();
  }
  if (kind !== "error") setTimeout(remove, AUTO_MS);
  if (kind === "error") announce(`Error: ${title}`);
  return { el: t, close: remove };
}

export const toastError = (title, e) => toast("error", title, (e && e.info) || { message: String(e && e.message || e) });

/** Inline banner for warnings that matter; stays in the page flow. */
export function banner(kind, text, { action, onAction } = {}) {
  return h(`div.banner.${kind}`, { role: kind === "error" ? "alert" : "note" },
    icon(ICON[kind] || "info", "ctl", kind), h("span.banner-text", typeof text === "string" ? sentences(text, false) : text),
    action ? h("button.btn.small", { type: "button", onclick: onAction }, action) : null);
}

/** A tab that could not be read shows only that. Its own parts stay in the page and come back with the next good read (text null). */
export function tabError(sheet, text) {
  const old = sheet.querySelector(":scope > .tab-error");
  if (old) old.remove();
  sheet.classList.toggle("unread", !!text);
  if (!text) return;
  const b = banner("error", text);
  b.classList.add("tab-error");
  sheet.prepend(b);
}
