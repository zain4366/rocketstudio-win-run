// UX-C7 badges and pills: solve state, verification, warning count, source tag. Colour never
// carries meaning alone (UX-A3): every badge has an icon and text.
import { h, icon } from "../dom.js";

const STATE = {
  unsolved: ["Unsolved", "circle-question-mark", "neutral"],
  solving: ["Solving", "clock", "info"],
  solved: ["Solved", "circle-check", "success"],
  stale: ["Stale", "triangle-exclamation-point", "warning"],
  failed: ["Failed", "circle-x", "danger"],
  absent: ["Not started", "circle-question-mark", "neutral"],
};
export const VERIFY = {
  VERIFIED: ["Verified", "shield-check", "success"],
  ESTIMATE: ["Estimate", "sigma", "info"],
  "OUTSIDE VALIDATED RANGE": ["Outside validated range", "triangle-exclamation-point", "warning"],
};

export function pill(text, ic, tone, extra = {}) {
  return h(`span.badge.${tone}`, extra, icon(ic), h("span", text));
}

export const stateBadge = (state) => {
  const [t, i, tone] = STATE[state] || STATE.unsolved;
  return pill(t, i, tone, { dataset: { state }, "aria-label": `Solve state: ${t}` });
};

/** Verification badge; a button when onOpen is given (opens the credibility popover, UX-C17). */
export function verifyBadge(badge, onOpen) {
  const [t, i, tone] = VERIFY[badge] || ["Unknown", "circle-question-mark", "neutral"];
  if (!onOpen) return pill(t, i, tone, { dataset: { badge } });
  const b = h(`button.badge.${tone}.badge-btn`, { type: "button", dataset: { badge },
    "aria-label": `${t}: open credibility details`, "aria-haspopup": "dialog", onclick: (e) => onOpen(e.currentTarget) },
  icon(i), h("span", t));
  return b;
}

export function warningBadge(n, onOpen) {
  const text = `${n} warning${n === 1 ? "" : "s"}`;
  if (!onOpen) return pill(text, "triangle-exclamation-point", n ? "warning" : "neutral");
  return h(`button.badge.${n ? "warning" : "neutral"}.badge-btn`, { type: "button", "aria-label": `${text}: open warnings panel`,
    onclick: onOpen }, icon("triangle-exclamation-point"), h("span", text));
}

/** T25 (FLT-16, UX-C20): "modified by plugin <name> <hash>" for each mark of a result; null when no plugin had a hand in it. */
export function pluginMarks(marks, small = false) {
  if (!marks || !marks.length) return null;
  return h(`span.plugin-marks${small ? ".small" : ""}`, marks.map((m) => pill(m, "triangle-exclamation-point", "warning", { dataset: { plugin: m }, title: `${m}: a Python plugin changed this result` })));
}

export const sourceTag = (text) => pill(text, "file", "neutral", { dataset: { source: text } });
