// Liquid Engine page (T27; UI_SPEC 5.3; UX-L1 to UX-L7; LIQ-01 to LIQ-17). The T6 layout: input cards on the left, a results sheet on the right.
//   Define     operating point, sizing target, chamber, injector, feed, nozzle; the engine cut along its axis, KPIs, how the solve went (UX-L1, L2)
//   Injector   openings of each stream, the face seen from the chamber, checks (UX-L3)
//   Feed       pressure budget from tank or pump to the chamber, tanks, pressurant (UX-L4)
//   Thermal    heat flux along the wall, hot wall and coolant of a jacket: a screening estimate (UX-L5)
//   Cycle      cycle picker, power balance, flow diagram, the five cycles compared (UX-L6)
//   Stability  acoustic modes, chugging with a dead time to try, dry mass (UX-L7)
// Every number comes from rocketstudio.liquid through GET /v1/liquid/page. Solving is the project's solve job of the liquid module.
import { h } from "../dom.js";
import { pageFrame, openDrawer, setLastAction, shell, renderTopbar, pageWarnings } from "../shell.js";
import { warningsPanel } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { banner, tabError, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { onUnits } from "../format.js";
import { project, pageState, refresh } from "../project.js";
import { clone, errText } from "./sheet.js";
import { liquidInputs, defineTab, problem } from "./liquid_define.js";
import { facts, injectorTab, feedTab, thermalTab, cycleTab, stabilityTab } from "./liquid_tabs.js";

/** Inputs without empty fields and empty groups, keys in one order: what is sent, and what is compared. */
function tidy(o) {
  if (o === null || typeof o !== "object" || Array.isArray(o)) return o;
  const out = {};
  for (const k of Object.keys(o).sort()) {
    const v = tidy(o[k]);
    if (v === null || v === undefined || (typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length)) continue;
    out[k] = v;
  }
  return out;
}

export function liquidPage(id, p) {
  const inputsHost = h("div.inputs-stack");
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i > 0 })]));
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => showTab(t) });
  const pg = { el: frame.el, frame, tab: p.tabs[0] };
  const stateRow = h("div.state-badges");
  frame.badgeRow.prepend(stateRow);
  const S = { options: null, start: null, inp: null, hasModule: false, tab: p.tabs[0], page: null };

  let commitSeq = 0;
  async function commit(what) {
    const seq = ++commitSeq;
    try {
      await api.post("/v1/project/inputs", { module: "liquid", inputs: tidy(S.inp) });
      if (seq === commitSeq) { S.hasModule = true; await refresh(); setLastAction(what); }
      return true;
    } catch (e) {
      toastError("Could not change the input", e);
      lastRev = -1;                                                           // the project kept its old inputs: show them again
      await refresh().catch(() => {});
      return false;
    }
  }

  /** The cards of the tab, made again; what had the focus gets it back. */
  function renderInputs() {
    const a = document.activeElement, mine = inputsHost.contains(a);
    const group = mine && a.closest("[role=radiogroup]"), key = group ? [group.getAttribute("aria-label"), a.dataset.value] : null, was = mine ? a.id : "";
    inputsHost.replaceChildren(...inputs.cards(S.tab));
    if (!mine) return;
    const next = key ? [...inputsHost.querySelectorAll("[role=radiogroup]")].filter((g) => g.getAttribute("aria-label") === key[0]).map((g) => g.querySelector("[aria-checked=true]"))[0] : was ? document.getElementById(was) : null;
    if (next) next.focus({ preventScroll: true });
  }

  function openWarnings() {
    const st = project.status, page = S.page || {};
    const own = (page.warnings || []).map((w) => ({ severity: "warning", what: w, why: "reported by the liquid engine solver" }));
    const stale = ((st && (st.modules.liquid || {}).why) || []).map((w) => ({ severity: "note", what: `liquid: ${w}`, why: "the stale graph compares the inputs a result used with the inputs now" }));
    openDrawer("warnings", warningsPanel({ warnings: [...own, ...stale], methods: ["Equilibrium gas from NASA CEA, with entered or default efficiencies", "Orifice, pipe and valve formulas; chamber, injector and feed settled together", "Bartz heat flux, coolant followed along the channels",
      "Pumps and turbine balanced by power: screening, not turbomachinery design", "Acoustic modes and chugging limit in closed form"], leftOut: (page.results && page.results.effects_left_out) || [] }));
  }

  /** The lines above every tab's results: refused, stale or not in the project yet. */
  function notes(host) {
    const page = S.page || {}, e = page.error;
    host.replaceChildren();
    if (e) host.append(banner("error", `${e.message}${e.why ? ` (${e.why})` : ""}${e.fix ? `. Fix: ${e.fix}` : ""}`));
    else if (page.status === "stale") host.append(banner("warning", "The inputs changed since this result was computed. It is dimmed until you solve again.", { action: "Why?", onAction: openWarnings }));
    const solve = page.results && page.results.solve;
    if (solve && !solve.ok) host.append(banner("warning", `${solve.title}: ${solve.text}`));
    if (!S.hasModule) host.append(banner("info", "These are example values, not yet in the project. Edit them or press Solve to add the engine to the project."));
  }

  const ctx = { id, p, S, sheets, commit, frame, inputsHost, notes, openWarnings, facts, renderInputs, tidy, go: (t) => frame.setTab(p.tabs.indexOf(t)) };
  const inputs = ctx.inputs = liquidInputs(ctx);
  const tabs = { Define: defineTab(ctx), Injector: injectorTab(ctx), Feed: feedTab(ctx), Thermal: thermalTab(ctx), Cycle: cycleTab(ctx), Stability: stabilityTab(ctx) };

  function renderBadges(st) {
    const s = pageState(p.modules);
    stateRow.replaceChildren();
    if (s) stateRow.append(stateBadge(s));
    stateRow.append(pageWarnings(id, ((S.page && S.page.warnings) || []).length + ((st && (st.modules.liquid || {}).why) || []).length, openWarnings));
    frame.el.querySelector(".results").classList.toggle("stale", s === "stale");
  }

  let lastRev = -1, lastKey = "";
  async function onState(st) {
    if (!S.options || !st) return;
    const key = `${st.revision}|${(st.modules.liquid || {}).status}`;
    renderBadges(st);                                                         // Stale must not wait for the page's data
    if (st.revision !== lastRev || key !== lastKey) {
      const page = await api.get("/v1/liquid/page");
      if (project.status !== st) return;                                      // a newer state is on its way
      lastRev = st.revision; lastKey = key;
      S.page = page;
      S.hasModule = !!page.inputs;
      const next = page.inputs || (S.inp && !S.hadModule ? S.inp : S.start);
      S.hadModule = S.hasModule;
      const changed = JSON.stringify(tidy(next)) !== JSON.stringify(tidy(S.inp || {}));
      if (changed) S.inp = clone(next);
      if (changed || !inputsHost.querySelector("[data-dirty]")) renderInputs();
      for (const t of Object.values(tabs)) t.dirty = true;
    }
    await showCurrent();
    renderBadges(st);
    renderTopbar();
  }

  async function showCurrent() {
    const name = S.tab, t = tabs[name];
    if (!t || !S.options || !S.inp || !t.dirty) return;
    t.dirty = false;
    try { await t.load(); tabError(sheets[name], null); } catch (e) { t.dirty = true; tabError(sheets[name], `This tab could not be drawn: ${errText(e)}`); }
  }

  function showTab(t) {
    S.tab = t;
    pg.tab = t;
    for (const [name, el] of Object.entries(sheets)) el.hidden = name !== t;
    if (S.inp) renderInputs();
    showCurrent().catch((e) => toastError("The Liquid Engine page could not update", e));
    renderBadges(project.status);
  }

  Object.defineProperty(pg, "primary", { get() {
    const text = pageState(p.modules) === "stale" ? "Solve again" : "Solve";
    if (!S.options || !S.inp) return { text, disabled: true, reason: "The page is loading" };
    const eng = shell.engines.thermo;
    if (eng && eng.state === "starting") return { text: "starting…", disabled: true, reason: "Thermochemistry is starting" };
    const bad = problem(S.inp);
    if (bad) return { text, disabled: true, reason: bad };
    return { text, run: async () => {
      if (!S.hasModule && !(await commit("Liquid engine added to the project"))) throw new Error("the engine was not accepted");
      return jobs.start("project.solve", { module: "liquid" }, "/v1/project/solve");
    } };
  } });

  const fail = (e) => toastError("The Liquid Engine page could not update", e);
  onUnits(() => { for (const t of Object.values(tabs)) t.dirty = true; if (S.inp && !pg.el.hidden) { renderInputs(); showCurrent().catch(fail); } });
  pg.onState = (st) => { onState(st).catch(fail); };
  pg.onVisible = (on) => { if (on) pg.onState(project.status); };
  pg.ready = Promise.all([api.get("/v1/liquid/options"), api.get("/v1/liquid/defaults")])
    .then(([o, d]) => { S.options = o; S.start = d.inputs; pg.onState(project.status); renderTopbar(); })
    .catch((e) => { inputsHost.replaceChildren(banner("error", `The liquid engine data could not be read: ${errText(e)}`)); });
  pg.test = { state: S, tabs, reload: () => { lastRev = -1; return onState(project.status); } };
  return pg;
}
