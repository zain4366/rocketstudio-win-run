// UX-C17 credibility popover (A5; HLP-07; PLAN 8.13). Shows the T5 credibility record of a result
// (rocketstudio.core.credibility.CredibilityRecord) with its method from data/credibility/methods.json:
// verification status and its rule; validation case and measured error vs tolerance; input
// pedigree (source tag of every input); range check; method name and reference.
// Enter on a focused badge opens it, Esc closes (overlay.popover).
import { h, icon, plainWords } from "../dom.js";
import { api } from "../api.js";
import { popover, closePopover } from "./overlay.js";
import { VERIFY } from "./badge.js";

const RULES = {
  VERIFIED: "The method has a validation case passing its tolerance, and every input is inside that case's validated range.",
  ESTIMATE: "Screening correlation, interpolation, or a method without a passing validation case.",
  "OUTSIDE VALIDATED RANGE": "The method is validated, but at least one input is outside the tested range.",
};
// T17 (HLP-07 UI): the offline methods page of a result's method (its module), else of the page the badge is on
const HELP_PAGE = { thermo: "propellants", propellants: "propellants", solid: "solid", liquid: "liquid", hybrid: "hybrid", nozzle: "nozzle", motors: "motor-library", design: "designer",
  aero: "aero", recovery: "structures", structures: "structures", flight: "flight", mc: "monte-carlo", cfd: "flowfield", opt: "optimize", test_data: "test-data", testdata: "test-data", history: "explorer" };
let covers = {}, helpPages = new Set(Object.values(HELP_PAGE));          // T32 (HLP-01): which methods page names a method; every page that has one
function helpPageFor(rec, method) {
  const mod = (method && method.module) || String(rec.method_id || "").split(".")[0];
  if (covers[rec.method_id]) return covers[rec.method_id];
  if (HELP_PAGE[mod]) return HELP_PAGE[mod];
  const here = (location.hash || "").replace(/^#\//, "").split(/[/?]/)[0];
  return helpPages.has(here) ? here : null;
}
let methods = null;

export function loadMethods() {
  if (!methods) methods = Promise.all([api.get("/v1/credibility/methods"), api.get("/v1/help/index").catch(() => null)]).then(([d, ix]) => {
    if (ix) { covers = Object.fromEntries(ix.methods.flatMap((p) => (p.covers || []).map((m) => [m, p.module]))); helpPages = new Set(ix.methods.map((p) => p.module)); }
    return Object.fromEntries(d.methods.map((m) => [m.method_id, m]));
  }).catch(() => ({}));
  return methods;
}

const pct = (x) => (x === null || x === undefined ? "—" : `${(100 * x).toPrecision(2)} %`);

function rangeText(v) {
  if (Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === "number")) return `${v[0]} to ${v[1]}`;
  if (Array.isArray(v)) return v.join(", ");
  return String(v);
}

export function credibilityBody(rec, method) {
  const [label, ic, tone] = VERIFY[rec.badge] || ["Unknown", "circle-question-mark", "neutral"];
  const errs = Object.entries(rec.error || {});
  return h("div.cred",
    h(`div.cred-head.${tone}`, icon(ic), h("strong", label)),
    h("p.cred-rule", RULES[rec.badge] || ""),
    h("dl.cred-dl",
      h("dt", "Method"), h("dd", method ? method.title : (rec.method_title || rec.method_id || "—"), rec.method_id ? h("span.mono.muted", ` (${rec.method_id})`) : null),
      h("dt", "Reference"), h("dd", plainWords(rec.reference || (method && method.reference) || "—")),
      h("dt", "Validation case"), h("dd.mono", rec.validation_case || (rec.badge === "ESTIMATE" ? "none" : "none matches these inputs"))),
    errs.length ? h("table.cred-table", h("caption", "Measured error vs tolerance"),
      h("thead", h("tr", h("th", { scope: "col" }, "Quantity"), h("th.right", { scope: "col" }, "Error"), h("th.right", { scope: "col" }, "Tolerance"), h("th", { scope: "col" }, ""))),
      h("tbody", errs.map(([k, e]) => {
        const tol = (rec.tolerance || {})[k];
        const ok = tol === undefined || e <= tol;
        return h("tr", h("td.mono", k), h("td.mono.right", pct(e)), h("td.mono.right", pct(tol)),
          h("td", h(`span.badge.${ok ? "success" : "danger"}`, icon(ok ? "check" : "x"), ok ? "within" : "over")));
      }))) : null,
    h("div.cred-section", h("div.cred-sub", "Range check"),
      (rec.out_of_range || []).length
        ? h("ul.cred-list", rec.out_of_range.map((r) => h("li.warn-text", icon("triangle-exclamation-point"), r)))
        : Object.keys(rec.validated_range || {}).length
          ? h("ul.cred-list", Object.entries(rec.validated_range).map(([k, v]) => h("li", icon("check"), h("span.mono", k), ` inside ${rangeText(v)}`)))
          : h("p.muted", rec.badge === "ESTIMATE" ? "No validated range (estimate)." : "No range check recorded for this result.")),
    h("div.cred-section", h("div.cred-sub", "Input pedigree"),
      Object.keys(rec.input_sources || {}).length
        ? h("ul.cred-list", Object.entries(rec.input_sources).map(([k, v]) => h("li", h("span.mono", k), " — ", plainWords(v))))
        : h("p.muted", "No input sources recorded.")),
    (rec.verification || []).length ? h("p.small.muted", `Checked in the app's own tests: ${rec.verification.map(plainWords).filter(Boolean).join(", ") || "yes"}`) : null,
    h("div.cred-links",
      helpPageFor(rec, method) ? h("a.link", { href: "#/help", id: "cred-open-methods", dataset: { help: helpPageFor(rec, method) },
        onclick: (e) => { e.preventDefault(); closePopover(); window.__rsHelpFor = helpPageFor(rec, method); location.hash = "#/help"; } }, "Methods and references (offline help)") : null,
      // T18 (HLP-03): lands on the badge's own case on the Validation tab (or the tab itself when no case matches the inputs)
      h("a.link", { href: "#/help", id: "cred-open-validation", dataset: { case: rec.validation_case || "" }, onclick: (e) => {
        e.preventDefault();
        closePopover();                                   // the popover closes without taking the focus back (the case gets it)
        window.__rsValidationCase = rec.validation_case || "*";
        if (location.hash === "#/help" && window.__help) { const c = window.__rsValidationCase; window.__rsValidationCase = null; window.__help.focusCase(c); }
        else location.hash = "#/help";
      } }, "Open validation page")));
}

/** prefix: optional content shown above the record (a "not checked at source" note, T9). */
export async function openCredibility(anchor, rec, prefix = null) {
  const m = (await loadMethods())[rec.method_id];
  const body = prefix ? h("div.cred-wrap", prefix, credibilityBody(rec, m)) : credibilityBody(rec, m);
  return popover(anchor, body, { side: "bottom", label: "Credibility details", cls: "cred-pop" });
}
