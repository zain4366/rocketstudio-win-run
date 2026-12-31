// Solid Motor page (T9, T21a; UI_SPEC 5.4; UX-SM1 to SM4, SM6 to SM9; SOL-*). The T6 layout: page header with
// state, input sheet on the left, results drawing sheet on the right.
//   Define     propellants (one, or one per segment: UX-SM7, T21a), segment cards with a live cross-section each (UX-SM1), motor section to scale with
//              dimensions on hover (UX-SM2), grain definition or sizing targets
//   Review     KPI row, class card, peak-pressure card, linked thrust and chamber-pressure plots
//              with event markers, targets table in sizing mode, labels and warnings (UX-SM3)
//   Burnback   the burning fronts the solver stored, coloured by time, slider and play; burning
//              area and Kn against web (UX-SM4)
//   Port flow  core Mach number, port-to-throat ratio and mass flux of every segment, with the core
//              Mach alert (UX-SM9, T21a); the flow inside the port (UX-SM5, T29)
//   Drawings   section and port drawings with title blocks, DXF and motor-file export (UX-SM6)
// Every motor number comes from rocketstudio.solid through the sidecar (GET /v1/solid/*); the
// page computes none. Simulate and Size are the cancellable jobs solid.simulate and solid.size.
// A project whose solid inputs are not a motor definition (the gallery demo keeps a placeholder)
// is shown with the generic input sheet, as before T9.
import { h, icon } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, shell, renderTopbar, pageWarnings } from "../shell.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge, warningBadge } from "../components/badge.js";
import { banner, tabError, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { project, pageState, moduleData, refresh } from "../project.js";
import { genericInputSheet } from "./module.js";
import { clone, same, errText } from "./sheet.js";
import { defineTab } from "./solid_define.js";
import { reviewTab } from "./solid_review.js";
import { burnbackTab } from "./solid_burnback.js";
import { drawingsTab } from "./solid_drawings.js";
import { isRaised, portFlowTab } from "./solid_portflow.js";

const isMotor = (inp) => !!(inp && typeof inp === "object" && inp.propellant && typeof inp.propellant === "object");

export function solidPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i > 0 })]));
  const resultsHost = h("div.sheet-stack", Object.values(sheets));
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: resultsHost, onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);

  // S.kind: "motor" (a motor definition, in the project or about to be), "placeholder" (inputs of another form)
  const S = { defs: null, lib: null, inp: null, kind: "motor", hasModule: false, tab: p.tabs[0], warnings: [], perf: { preview_ms: [] } };
  const generic = genericInputSheet(id, p, inputsHost);

  let commitSeq = 0;
  async function commit(what) {
    const seq = ++commitSeq;
    try {
      await api.post("/v1/project/inputs", { module: "solid", inputs: S.inp });
      if (seq === commitSeq) { S.hasModule = true; await refresh(); setLastAction(what); }
      return true;
    } catch (e) {
      toastError("Could not change the input", e);
      return false;
    }
  }

  const ctx = { id, p, S, sheets, commit, frame, inputsHost, go: (t) => frame.setTab(p.tabs.indexOf(t)) };
  const define = defineTab(ctx);
  const review = reviewTab(ctx);
  const burnback = burnbackTab(ctx);
  const drawings = drawingsTab(ctx);
  const portflow = portFlowTab(ctx);
  const tabs = { Define: define, Review: review, Burnback: burnback, "Port flow": portflow, Drawings: drawings };

  // ------------------------------------------------------------------ state
  function renderBadges(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    const stale = (st && ((st.modules.solid || {}).why || []).map((w) => ({ severity: "note", what: `solid: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }))) || [];
    const own = (S.kind === "motor" ? S.warnings : []).map((w) => ({ severity: "warning", what: w, why: "reported by the solid motor solver" }));
    const core = S.kind === "motor" && isRaised(S.coreMach) ? [{ severity: "warning", what: S.coreMach.text, why: `${S.coreMach.guidance}; the Port flow tab shows it over the burn` }] : [];
    const warn = [...own, ...core, ...stale];
    stateRow.append(pageWarnings(id, warn.length, () => openDrawer("warnings", warningsPanel({ warnings: warn,
      methods: ["Quasi-steady internal ballistics with burn rate a p^n by pressure range (rocketstudio.solid)",
        "Burnback: closed forms where they exist, else a fast-marching map", "Solve states from the stale graph (input hashes)"],
      leftOut: ["the core Mach number is one-dimensional; the Port flow tab can work out the flow itself", "erosive burning correction (screening only)", "ignition transient detail", "nozzle erosion with time"] }))));
    // Define shows the inputs as they are now, so it is never dimmed; the result tabs are.
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale" && (S.kind === "placeholder" || S.tab !== "Define"));
  }

  function renderPlaceholder(st) {
    const s = pageState(p.modules);
    sheets.Define.replaceChildren(
      s === "stale" ? banner("warning", "Inputs changed since these results were computed. They are dimmed until you solve again.") : "",
      emptyState({ iconName: p.icon, text: "This project keeps solid motor inputs that are not a motor definition (a placeholder from the demo project). Start a motor definition to use the Solid Motor page; the placeholder is replaced and one Undo brings it back.",
        action: "Start a motor definition", onAction: async () => {
          S.inp = clone(S.defs.inputs);
          S.kind = "motor";
          if (await commit("Motor definition started from the example")) define.renderInputs();
        } }));
    for (const t of ["Review", "Burnback", "Port flow", "Drawings"]) {
      sheets[t].replaceChildren(emptyState({ iconName: p.icon, text: "No motor definition in this project yet.", action: "Open Define", onAction: () => ctx.go("Define") }));
    }
    generic.render();
  }

  let lastRev = -1, lastKey = "";
  async function onState(st) {
    if (!S.defs || !st) return;
    if (st.revision !== lastRev) {
      lastRev = st.revision;
      let inputs = null;
      if (st.modules.solid && st.modules.solid.status !== "absent") {
        try { inputs = (await moduleData("solid")).inputs; } catch (_) { inputs = null; }
      }
      const was = S.kind;
      if (inputs && !isMotor(inputs)) {
        S.kind = "placeholder";
        S.hasModule = true;
        S.inp = null;
        if (was !== "placeholder") { generic.reset(); inputsHost.replaceChildren(); }
      } else {
        S.kind = "motor";
        S.hasModule = !!inputs;
        const next = inputs ? clone(inputs) : (S.inp && !S.hasModule ? S.inp : clone(S.defs.inputs));
        const changed = !same(next, S.inp);
        // keep the object the input cards write into unless the project really changed
        if (changed) S.inp = next;
        if (was === "placeholder") generic.reset();
        if (changed || was === "placeholder") define.onInputs();
      }
    }
    if (S.kind === "placeholder") { renderPlaceholder(st); renderBadges(st); return; }
    const key = `${st.revision}|${(st.modules.solid || {}).status}`;
    if (key !== lastKey) {
      lastKey = key;
      for (const t of Object.values(tabs)) t.dirty = true;
      // the header's warning count, whichever tab is open (the Review tab reuses this answer)
      S.reviewP = api.get("/v1/solid/review").catch(() => null);
      S.reviewP.then((v) => { if (v && S.reviewP) { S.warnings = v.warnings || []; S.coreMach = v.core_mach; renderBadges(project.status); } });
    }
    await showCurrent(st);
    renderBadges(st);
    renderTopbar();
  }

  async function showCurrent(st) {
    const t = tabs[S.tab];
    if (!t || S.kind !== "motor") return;
    if (t.dirty) {
      t.dirty = false;
      const sheet = sheets[S.tab];
      try { await t.load(st); tabError(sheet, null); } catch (e) { t.dirty = true; tabError(sheet, `This tab could not be read: ${errText(e)}`); }
    }
    if (t.onShow) t.onShow();
  }

  function showTab(t) {
    const prev = tabs[S.tab];
    if (prev && prev.onHide) prev.onHide();
    S.tab = t;
    pg.tab = t;
    for (const [name, el] of Object.entries(sheets)) el.hidden = name !== t;
    showCurrent(project.status).then(() => renderBadges(project.status)).catch((e) => toastError("The Solid Motor page could not update", e));
    renderBadges(project.status);
    renderTopbar();
  }

  // ------------------------------------------------------------------ primary action (Simulate / Size)
  Object.defineProperty(pg, "primary", { get() {
    if (S.kind === "placeholder") return undefined;               // the shell's own Solve, as before T9
    if (!S.defs || !S.inp) return { text: "Simulate", disabled: true, reason: "The page is loading" };
    const sizing = S.inp.mode === "sizing";
    const st = pageState(p.modules);
    const again = st === "stale" ? " again" : "";
    const text = `${sizing ? "Size" : "Simulate"}${again}`;
    const eng = shell.engines.thermo;
    if (eng && eng.state === "starting") return { text: "starting…", disabled: true, reason: "Thermochemistry is starting" };
    const bad = define.problem();
    if (bad) return { text, disabled: true, reason: bad };
    return { text, run: async () => {
      if (!S.hasModule && !(await commit("Motor definition added to the project"))) throw new Error("the motor definition was not accepted");
      return jobs.start(sizing ? "solid.size" : "solid.simulate", {});
    } };
  } });

  pg.onState = (st) => { onState(st).catch((e) => toastError("The Solid Motor page could not update", e)); };
  pg.onVisible = (on) => {
    if (on) pg.onState(project.status);
    else if (tabs[S.tab] && tabs[S.tab].onHide) tabs[S.tab].onHide();
  };
  pg.ready = Promise.all([api.get("/v1/solid/defaults"), api.get("/v1/propellants/library").catch(() => null)])
    .then(([d, lib]) => { S.defs = d; S.lib = lib; pg.onState(project.status); renderTopbar(); })
    .catch((e) => { inputsHost.replaceChildren(banner("error", `The solid motor data could not be read: ${errText(e)}`)); });
  // test hooks for the end-to-end run (same origin only)
  pg.test = { state: S, define, review, burnback, portflow, drawings, reload: () => { lastKey = ""; return onState(project.status); } };
  return pg;
}
