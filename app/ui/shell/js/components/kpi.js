// UX-C6 KPI card: caps label (11 px), big mono number with unit (UX-P2), delta vs baseline or
// target (green better / red worse, with an arrow so colour is not alone, UX-A3), verification
// badge (opens UX-C17), click on the number -> Show calculation (UX-X7).
// UX-C19: "± 1σ" under the number and a tiny histogram on hover when a fresh Monte Carlo result
// exists; hidden (not dimmed) when that result is stale. The sigma and the delta are formatted with the card's own unit options
// (numOpts), so they read in the value's unit (T17 carry-over: the Flight page's Max-Q showed its sigma in MPa under kPa).
import { h, icon } from "../dom.js";
import { num, setNum, fmt } from "../format.js";
import { verifyBadge, pluginMarks } from "./badge.js";
import { openCredibility } from "./credibility.js";
import { showCalculation, showCalculationFor } from "./modal.js";
import { tooltip } from "./overlay.js";
import { contextMenu } from "./context_menu.js";

function histogram(samples, bins = 20) {
  const lo = Math.min(...samples), hi = Math.max(...samples);
  const w = (hi - lo) / bins || 1;
  const counts = new Array(bins).fill(0);
  for (const s of samples) counts[Math.min(bins - 1, Math.floor((s - lo) / w))]++;
  const max = Math.max(...counts);
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${bins * 6} 40`);
  svg.setAttribute("class", "kpi-hist");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Monte Carlo histogram, ${samples.length} runs`);
  counts.forEach((c, i) => {
    const r = document.createElementNS(ns, "rect");
    const ht = max ? (38 * c) / max : 0;
    r.setAttribute("x", String(i * 6 + 0.5));
    r.setAttribute("y", String(40 - ht));
    r.setAttribute("width", "5");
    r.setAttribute("height", String(ht));
    svg.append(r);
  });
  return svg;
}

export function kpi({ label, value, kind, delta, credibility, calc, mc, stale = false, id, numOpts, calcContext, marks } = {}) {
  const valueEl = num(value, kind, numOpts || {});
  // T17 (HLP-02, UX-HE1 core): every KPI card opens Show calculation. A card with an id asks the sidecar for its calculation
  // (POST /v1/help/calc: the module's own result, the inputs it used, the formula and its references); a card may bring its own.
  const auto = !calc && !!id;
  const numBtn = calc || auto
    ? h("button.kpi-value.kpi-calc", { type: "button", "aria-label": `${label}: show calculation`, title: "Show calculation" }, valueEl)
    : h("div.kpi-value", valueEl);
  if (calc) numBtn.addEventListener("click", () => showCalculation(calc));
  const deltaEl = h("div.kpi-delta");
  const sigmaEl = h("div.kpi-sigma");
  const badgeWrap = h("div.kpi-badge");
  const markEl = h("div.kpi-marks");                                  // T25 (UX-C20): under the title, "modified by plugin <name> <hash>"
  const el = h("div.kpi", { role: "group", "aria-label": label, id: id || null, dataset: { kind } },
    h("div.kpi-label", label), markEl, numBtn, deltaEl, sigmaEl, badgeWrap);

  const state = { value, delta, credibility, mc, stale, marks, calcContext: calcContext || null };
  contextMenu(el, () => (Number.isFinite(state.value) ? [
    { label: "Copy the value", onSelect: () => navigator.clipboard.writeText(valueEl.textContent).catch(() => {}) },
    { label: "Copy with every digit (SI)", onSelect: () => navigator.clipboard.writeText(String(state.value)).catch(() => {}) },
    ...(calc || auto ? ["-", { label: "Show calculation", onSelect: () => numBtn.click() }] : []),
    ...(state.credibility ? [{ label: "What it stands on", onSelect: () => openCredibility(el, state.credibility) }] : []),
  ] : null), label);
  if (auto) numBtn.addEventListener("click", () => showCalculationFor(id, { value: state.value, kind, opts: numOpts || null, context: state.calcContext }));
  function render() {
    el.classList.toggle("stale", !!state.stale);
    setNum(valueEl, state.value, kind, numOpts || {});
    // delta vs baseline/target
    deltaEl.replaceChildren();
    const d = state.delta;
    if (d && Number.isFinite(d.baseline) && Number.isFinite(state.value)) {
      const diff = state.value - d.baseline;
      const better = d.better === "lower" ? diff < 0 : diff > 0;
      const same = diff === 0;
      const tone = same ? "neutral" : better ? "better" : "worse";
      const arrow = same ? "minus" : diff > 0 ? "arrow-up" : "arrow-down";
      const txt = h("span.mono");
      fmt(Math.abs(diff), kind, numOpts || {}).then((r) => { txt.textContent = `${diff > 0 ? "+" : diff < 0 ? "−" : ""}${r.text}`; }).catch(() => {});
      deltaEl.append(h(`span.delta.${tone}`, { "aria-label": `${same ? "no change" : better ? "better" : "worse"} than ${d.label || "baseline"}` },
        icon(arrow), txt, h("span.delta-ref", ` vs ${d.label || "baseline"}`)));
    }
    // UX-C19: ± 1σ only when the Monte Carlo result is fresh; hidden (not dimmed) otherwise
    sigmaEl.replaceChildren();
    const m = state.mc;
    sigmaEl.hidden = !(m && m.fresh && Number.isFinite(m.sigma));
    if (!sigmaEl.hidden) {
      const s = h("span.mono");
      fmt(m.sigma, kind, numOpts || {}).then((r) => { s.textContent = `± ${r.text}`; }).catch(() => {});
      const lab = h("span.kpi-sigma-text", { tabindex: "0", "aria-label": `plus or minus one sigma from ${m.samples ? m.samples.length : ""} Monte Carlo runs` }, s, h("span.muted", " 1σ"));
      if (m.samples && m.samples.length) tooltip(lab, () => h("div", h("div.tip-title", `Monte Carlo, ${m.samples.length} runs`), histogram(m.samples)), "bottom");
      sigmaEl.append(lab);
    }
    markEl.replaceChildren(...[pluginMarks(state.marks || (state.credibility && state.credibility.marks), true)].filter(Boolean));
    badgeWrap.replaceChildren();
    if (state.credibility) badgeWrap.append(verifyBadge(state.credibility.badge, (anchor) => openCredibility(anchor, state.credibility)));
  }
  render();
  el.update = (patch) => { Object.assign(state, patch); render(); };
  return el;
}
