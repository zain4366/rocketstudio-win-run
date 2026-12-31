// Small helpers shared by the Structures & Recovery page's files (T14, T22).
import { digits, h, icon } from "../dom.js";

const VERDICT = { pass: ["Pass", "circle-check", "success"], warn: ["Warn", "triangle-exclamation-point", "warning"], fail: ["Fail", "circle-x", "danger"],
  na: ["n/a", "circle-question-mark", "neutral"], off: ["Off", "minus", "neutral"] };

export const sig = (v, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : digits(v, n));
export const withU = (v, u, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : `${sig(v, n)} ${u}`);
export const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };

export function figure(caption, tools = null) {
  const body = h("div.figure-fill");
  return { el: h("figure.sheet-figure.sheet-figure-auto", h("figcaption.figure-cap", h("span", caption), tools ? h("span.figure-tools", tools) : null), body), body };
}

export function verdictBadge(v) {
  const [t, i, tone] = VERDICT[v] || VERDICT.na;
  return h(`span.badge.${tone}`, { dataset: { verdict: v } }, icon(i), h("span", t));
}

/** How many safety checks are outside their limit: a page's header counts them with the calculation's own warnings (T32). */
export const missedChecks = (checks) => (checks || []).filter((c) => c.enabled !== false && (c.verdict === "warn" || c.verdict === "fail")).length;
