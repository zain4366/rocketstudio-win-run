// Hybrid Motor page (T20; UI_SPEC 5.5; UX-HY1 to HY4; HYB-01..06, HYB-08, HYB-09). The T6 layout as the Solid Motor page: page
// header with state, input sheet on the left, results drawing sheet on the right.
//   Define    mode (simulate / size from targets), propellant pair, regression law picker with the law over its tested flux range
//             and the run's flux band, feed type with schematics, grain, nozzle, tank and injector, targets (UX-HY1)
//   Review    linked plots (thrust; Pc and tank pressure with the liquid run-out; O/F; regression rate with the span outside the
//             law's range shaded; port diameter), burn summary, peak-Pc instant, O/F shift, events, Dyer with SPI and HEM, the
//             HYB-09 flags "guidance — not a safety analysis", the sizing proposal with "Apply proposal" (one undo step) (UX-HY2)
//   Tank      tank schematic with the liquid level and a time slider, temperature and pressure readouts (UX-HY3)
//   Drawings  section and grain drawings with title blocks, DXF and the motor files .eng/.rse/.csv (UX-HY4, HYB-06)
// Every number comes from rocketstudio.hybrid through the sidecar (/v1/hybrid/*); the page computes none. Solving is the project
// solve job of the hybrid module (stale graph, cancellable).
import { h } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, shell, renderTopbar, pageWarnings } from "../shell.js";
import { warningsPanel } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { banner, tabError, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { project, pageState, refresh } from "../project.js";
import { clone, same, errText } from "./sheet.js";
import { defineTab } from "./hybrid_define.js";
import { reviewTab } from "./hybrid_review.js";
import { tankTab } from "./hybrid_tank.js";
import { drawingsTab } from "./hybrid_drawings.js";

export const HAZARD_LABEL = "guidance — not a safety analysis";

export function hybridPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i > 0 })]));
  const resultsHost = h("div.sheet-stack", Object.values(sheets));
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: resultsHost, onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);
  const S = { defs: null, laws: null, inp: null, hasModule: false, tab: p.tabs[0], review: null, warnings: [], perf: { commit_ms: [] } };

  let commitSeq = 0;
  async function commit(what) {
    const seq = ++commitSeq;
    const t0 = performance.now();
    try {
      await api.post("/v1/project/inputs", { module: "hybrid", inputs: S.inp });
      if (seq === commitSeq) { S.hasModule = true; await refresh(); setLastAction(what); }
      S.perf.commit_ms.push(performance.now() - t0);
      return true;
    } catch (e) {
      toastError("Could not change the input", e);
      return false;
    }
  }

  const ctx = { id, p, S, sheets, commit, frame, inputsHost, go: (t) => frame.setTab(p.tabs.indexOf(t)) };
  const tabs = { Define: defineTab(ctx), Review: reviewTab(ctx), Tank: tankTab(ctx), Drawings: drawingsTab(ctx) };

  function renderBadges(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    const stale = (st && ((st.modules.hybrid || {}).why || []).map((w) => ({ severity: "note", what: `hybrid: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))) || [];
    const own = S.warnings.map((w) => ({ severity: "warning", what: w, why: "reported by the hybrid motor solver" }));
    const warn = [...own, ...stale];
    stateRow.append(pageWarnings(id, warn.length, () => openDrawer("warnings", warningsPanel({ warnings: warn,
      methods: ["Regression r = a Gox^n, one circular port (HYB-03)", "Quasi-steady chamber, thermochemistry from the NASA CEA O/F x Pc grid (HYB-04)",
        "Self-pressurising N2O tank in equilibrium, vapour phase after liquid run-out (HYB-02)", "Dyer injector with SPI and HEM beside it (HYB-08)"],
      leftOut: ((S.review && S.review.values && S.review.values.effects_left_out) || []) }))));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale" && S.tab !== "Define");
  }

  let lastRev = -1, lastKey = "";
  async function onState(st) {
    if (!S.defs || !st) return;
    if (st.revision !== lastRev) {
      lastRev = st.revision;
      let rv = null;
      try { rv = await api.get("/v1/hybrid/review"); } catch (_) { rv = null; }
      S.review = rv;
      S.warnings = (rv && rv.warnings) || [];
      const inputs = rv && rv.status !== "absent" ? rv.inputs : null;
      S.hasModule = !!inputs;
      const next = inputs ? clone(inputs) : (S.inp && !S.hasModule ? S.inp : clone(S.defs.simulate.n2o_blowdown));
      if (!same(next, S.inp)) { S.inp = next; tabs.Define.onInputs(); }
    }
    const key = `${st.revision}|${(st.modules.hybrid || {}).status}`;
    if (key !== lastKey) { lastKey = key; for (const t of Object.values(tabs)) t.dirty = true; }
    renderBadges(st);               // before the tab's own data: Stale must not wait for it
    await showCurrent();
    renderBadges(st);
    renderTopbar();
  }

  async function showCurrent() {
    const t = tabs[S.tab];
    if (!t || !S.defs || !S.inp) return;             // a tab pressed while the page still loads: onState shows it with the data
    if (t.dirty) {
      t.dirty = false;
      const sheet = sheets[S.tab];
      try { await t.load(); tabError(sheet, null); } catch (e) { t.dirty = true; tabError(sheet, `This tab could not be read: ${errText(e)}`); }
    }
    if (t.onShow) t.onShow();
  }

  function showTab(t) {
    const prev = tabs[S.tab];
    if (prev && prev.onHide) prev.onHide();
    S.tab = t;
    pg.tab = t;
    for (const [name, el] of Object.entries(sheets)) el.hidden = name !== t;
    showCurrent().then(() => renderBadges(project.status)).catch((e) => toastError("The Hybrid Motor page could not update", e));
    renderBadges(project.status);
    renderTopbar();
  }

  Object.defineProperty(pg, "primary", { get() {
    if (!S.defs || !S.inp) return { text: "Simulate", disabled: true, reason: "The page is loading" };
    const sizing = S.inp.mode === "sizing";
    const again = pageState(p.modules) === "stale" ? " again" : "";
    const text = `${sizing ? "Size" : "Simulate"}${again}`;
    const eng = shell.engines.thermo;
    if (eng && eng.state === "starting") return { text: "starting…", disabled: true, reason: "Thermochemistry is starting" };
    const bad = tabs.Define.problem();
    if (bad) return { text, disabled: true, reason: bad };
    return { text, run: async () => {
      if (!S.hasModule && !(await commit("Hybrid motor added to the project"))) throw new Error("the motor was not accepted");
      return jobs.start("project.solve", { module: "hybrid" }, "/v1/project/solve");
    } };
  } });

  pg.onState = (st) => { onState(st).catch((e) => toastError("The Hybrid Motor page could not update", e)); };
  pg.onVisible = (on) => {
    if (on) pg.onState(project.status);
    else if (tabs[S.tab] && tabs[S.tab].onHide) tabs[S.tab].onHide();
  };
  pg.ready = Promise.all([api.get("/v1/hybrid/defaults"), api.get("/v1/hybrid/laws")])
    .then(([d, laws]) => { S.defs = d; S.laws = laws.laws || []; pg.onState(project.status); renderTopbar(); })
    .catch((e) => { inputsHost.replaceChildren(banner("error", `The hybrid motor data could not be read: ${errText(e)}`)); });
  pg.test = { state: S, tabs, reload: () => { lastRev = -1; lastKey = ""; return onState(project.status); } };
  return pg;
}
