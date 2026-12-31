// UX-C12 progress, UX-C13 empty states, UX-C16 warnings panel ("Warnings and basis", SH-05),
// UX-C14 inspector drawer content.
import { h, icon, plainWords, sentences } from "../dom.js";

function fmtTime(s) {
  if (s === null || s === undefined || !Number.isFinite(s)) return "—";
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`;
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.round(s % 60)).padStart(2, "0")} min`;
}

/** UX-C12: determinate bar with %, ETA and iteration count; optional residual mini-plot; Cancel. */
export function progress({ label = "Progress", onCancel, residuals = false } = {}) {
  const bar = h("div.progress-fill");
  const track = h("div.progress-track", { role: "progressbar", "aria-label": label, "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0" }, bar);
  const pct = h("span.mono.progress-pct", "0 %");
  const eta = h("span.mono.progress-eta", "ETA —");
  const iter = h("span.mono.progress-iter", "");
  const msg = h("div.progress-msg.muted", "");
  const cancel = onCancel ? h("button.btn.small", { type: "button", onclick: onCancel }, icon("square"), "Cancel") : null;
  const canvas = residuals ? h("canvas.residual-mini", { width: "240", height: "48", role: "img", "aria-label": "Residual history, log scale" }) : null;
  const el = h("div.progress", track, h("div.progress-row", pct, eta, iter, cancel), msg, canvas);
  const hist = [];
  el.update = ({ fraction = 0, etaS = null, iteration = null, message = "", residual = null, state = "running" } = {}) => {
    const p = Math.round(1000 * Math.max(0, Math.min(1, fraction))) / 10;
    bar.style.width = `${p}%`;
    track.setAttribute("aria-valuenow", String(p));
    pct.textContent = `${p.toFixed(p < 10 ? 1 : 0)} %`;
    eta.textContent = `ETA ${fmtTime(etaS)}`;
    iter.textContent = iteration === null ? "" : `iteration ${iteration}`;
    msg.textContent = message;
    el.dataset.state = state;
    if (cancel) cancel.disabled = state !== "running" && state !== "queued";
    if (canvas && residual !== null && residual > 0) {
      hist.push(Math.log10(residual));
      const ctx = canvas.getContext("2d");
      const W = canvas.width, H = canvas.height;
      ctx.clearRect(0, 0, W, H);
      const lo = Math.min(...hist), hi = Math.max(...hist);
      ctx.strokeStyle = getComputedStyle(el).getPropertyValue("--accent").trim() || "#3B82F6";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      hist.forEach((v, i) => {
        const x = (i / Math.max(1, hist.length - 1)) * (W - 2) + 1;
        const y = H - 2 - ((v - lo) / ((hi - lo) || 1)) * (H - 4);
        if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      });
      ctx.stroke();
    }
  };
  el.update({});
  return el;
}

/** UX-C13 empty state: icon, one line, primary button (UX-P4: no dead ends). */
export function emptyState({ iconName = "info", text, action, onAction, secondary, onSecondary }) {
  return h("div.empty", { role: "note" },
    h("div.empty-icon", icon(iconName, "nav")),
    h("p.empty-text", typeof text === "string" ? sentences(text) : text),
    h("div.empty-actions",
      action ? h("button.btn.primary", { type: "button", onclick: onAction }, action) : null,
      secondary ? h("button.btn", { type: "button", onclick: onSecondary }, secondary) : null));
}

const SEV = { error: ["Errors", "circle-x", "danger"], warning: ["Warnings", "triangle-exclamation-point", "warning"], note: ["Notes", "info", "info"] };

/** UX-C16 / SH-05 "Warnings and basis": grouped by severity; each with what, why, where (click
 *  jumps to the input) and the method's limit that caused it; then the methods used and the
 *  effects left out. */
export function warningsPanel({ warnings = [], methods = [], leftOut = [], onJump } = {}) {
  const groups = Object.entries(SEV).map(([sev, [title, ic, tone]]) => {
    const items = warnings.filter((w) => (w.severity || "warning") === sev);
    if (!items.length) return null;
    return h("section.warn-group", { "aria-label": title },
      h(`h4.warn-head.${tone}`, icon(ic), `${title} (${items.length})`),
      h("ul.warn-list", items.map((w) => h("li.warn-item",
        h("div.warn-what", typeof w.what === "string" ? plainWords(w.what) : w.what),
        w.why ? h("div.warn-why", h("span.muted", "Why: "), w.why) : null,
        w.limit ? h("div.warn-limit", h("span.muted", "Method limit: "), plainWords(w.limit)) : null,
        w.where ? h("button.link-btn", { type: "button", onclick: () => onJump && onJump(w.where) },
          icon("arrow-right"), `Go to ${w.whereLabel || w.where}`) : null))));
  }).filter(Boolean);
  return h("div.warnings-panel",
    groups.length ? groups : h("p.muted", "No warnings."),
    h("section.basis", h("h4", "Methods used"),
      methods.length ? h("ul", methods.map((m) => h("li", plainWords(m)))) : h("p.muted", "—")),
    h("section.basis", h("h4", "Effects left out"),
      leftOut.length ? h("ul", leftOut.map((m) => h("li", plainWords(m)))) : h("p.muted", "—")));
}

/** UX-C14 inspector: properties of the selected thing as a definition list. */
export function inspector({ title, props = [] }) {
  return h("div.inspector", h("h4.inspector-title", title || "Nothing selected"),
    props.length ? h("dl.inspector-dl", props.flatMap(([k, v]) => [h("dt", k), h("dd", typeof v === "string" ? plainWords(v) : v)]))
      : h("p.muted", "Select a component, run or plot point to see its properties."));
}
