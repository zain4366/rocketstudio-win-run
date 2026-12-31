// "Evaluate in 15 minutes" (SH-11; T32, ADR-036 decisions 9 and 10): ten steps of real work on an example, in a strip between the page and the status
// bar, so it covers nothing. A step is ticked by the app's own state (TESTS), never by a button. What is done and whether the strip is open are
// preferences (`tour`), so it goes on after a restart. The steps and what they promise are data/help/evaluate.json; a check solves the numbers again.
import { h, icon, announce } from "./dom.js";
import { api } from "./api.js";
import { PAGES } from "./nav.js";
import { prefs } from "./prefs.js";
import { project, onProject } from "./project.js";
import { shell } from "./shell.js";
import { guidedSteps, remember } from "./guided.js";
import { toastError } from "./components/toast.js";

const E = { data: null, el: null, at: 0, list: false, timer: null, off: [], fins: null, revision: -1 };
const doneIds = () => (prefs.tour && prefs.tour.done) || [];
const isDone = (id) => doneIds().includes(id);
const mod = (m) => ((project.status && project.status.modules[m]) || {}).status;
const tabOf = (id) => { const pg = shell.page === id && shell.pages.get(id); return pg ? pg.tab : null; };
const ours = () => !!project.status && project.status.name === E.data.example_title;

/** What the app must say for a step to be done. */
const TESTS = {
  example: () => ours() && !!project.status.modules.design,
  flown: () => ours() && mod("flight") === "solved",
  replay: () => tabOf("flight") === "Replay" && (document.getElementById("rpl-play") || { getAttribute() {} }).getAttribute("aria-pressed") === "true",
  fins: () => ours() && E.fins !== null && E.data.fins.span_m !== E.fins,
  flown_again: () => isDone("change") && mod("flight") === "solved",
  motor: () => { const pg = shell.page === "motor-library" && shell.pages.get("motor-library"); const s = pg && pg.test.state; return !!s && s.selected === E.data.motor.key && /generic/i.test(s.filters.text || ""); },
  checks: () => tabOf("structures") === "Safety checks" && ours(),
  spread: () => mod("mc") === "solved",
  report: () => /^Report exported/.test(shell.lastAction || "") && shell.page === "reports",
  validation: () => tabOf("help") === "Validation",
};

/** The span of the fins now; asked once for each state of the project. */
async function readFins() {
  const st = project.status;
  if (!st || st.revision === E.revision || isDone("change") || !ours()) return;
  E.revision = st.revision;
  try {
    const d = (await api.get("/v1/project/module/design")).inputs, look = (c) => (c.id === E.data.fins.id ? c : (c.children || []).map(look).find(Boolean));
    const f = d && look(d.rocket);
    E.fins = f ? f.span_m : null;
  } catch (_) { /* asked again with the next change */ }
}

async function check() {
  if (!E.el) return;
  await readFins();
  const fresh = E.data.evaluate.filter((s, i) => !isDone(s.id) && i <= E.at && TESTS[s.done]()).map((s) => s.id);
  if (!fresh.length) { draw(); return; }
  remember({ done: [...doneIds(), ...fresh] });
  const s = E.data.evaluate[E.at];
  if (fresh.includes(s.id)) announce(`Step ${E.at + 1} is done. ${s.check}`);
  draw();
}

const nextOpen = (from = 0) => { const L = E.data.evaluate; for (let k = 0; k < L.length; k++) { const i = (from + k) % L.length; if (!isDone(L[i].id)) return i; } return -1; };

export async function openEvaluate({ quiet = false } = {}) {
  try { E.data = await guidedSteps(); } catch (e) { if (!quiet) toastError("The evaluation could not start", e); return null; }
  remember({ open: true });
  if (!E.el) {
    E.el = h("section.eval-strip", { id: "evaluate", "aria-label": "Evaluate in 15 minutes" });
    document.getElementById("statusbar").before(E.el);
    E.off = [onProject(() => check())];
    E.timer = setInterval(check, 500);
  }
  const n = nextOpen();
  E.at = n < 0 ? E.data.evaluate.length - 1 : n;
  E.sig = null;
  draw();
  if (!quiet) { const b = E.el.querySelector(".btn.primary"); if (b) b.focus(); }
  return E;
}

export function closeEvaluate(refocus = true) {
  if (!E.el) return;
  clearInterval(E.timer);
  for (const f of E.off) f();
  E.el.remove();
  E.el = null;
  remember({ open: false });
  if (refocus) document.getElementById("main").focus();
}

/** At the start of the app: the strip comes back when it was left open. */
export const resumeEvaluate = () => (prefs.tour && prefs.tour.open ? openEvaluate({ quiet: true }) : Promise.resolve(null));

export function startAgain() {
  remember({ done: [] });
  E.at = 0;
  E.fins = null;
  E.revision = -1;
  E.sig = null;
  draw();
}

const here = (s) => shell.page === s.page && (!s.tab || tabOf(s.page) === s.tab);
async function goThere(s) { try { const m = await import("./search.js"); await m.openPage(s.page, s.tab || null); draw(); } catch (e) { toastError("The page did not open", e); } }

function draw() {
  if (!E.el) return;
  const L = E.data.evaluate, s = L[E.at], done = isDone(s.id), n = L.filter((x) => isDone(x.id)).length, all = n === L.length, at = here(s);
  const sig = [E.at, E.list, at, doneIds().join()].join("|");
  if (E.sig === sig) return;
  E.sig = sig;
  const had = document.activeElement && E.el.contains(document.activeElement) ? document.activeElement.id : null;
  const step = (i) => { E.at = i; draw(); const f = E.el.querySelector("#eval-next, #eval-go"); if (f) f.focus(); };
  const btn = (id, cls, label, fn, attrs = {}) => h(`button.btn.small${cls}`, { type: "button", id, onclick: fn, ...attrs }, label);
  const following = nextOpen(E.at + 1);
  E.el.dataset.step = s.id;
  E.el.dataset.done = String(done);
  E.el.replaceChildren(...[
    h("div.eval-row",
      h("div.eval-count", h("span.eval-name", "Evaluate in 15 minutes"), h("span.mono", `${E.at + 1} / ${L.length}`), h("progress.eval-bar", { max: L.length, value: n, "aria-label": `${n} of ${L.length} steps done` })),
      h("div.eval-text", h("h3.eval-title", done ? h("span.badge.success", icon("circle-check"), "Done") : null, s.title), h("p", done ? s.check : s.text)),
      h("div.eval-actions",
        !done && !at ? btn("eval-go", ".primary", `Open ${PAGES[s.page].title}${s.tab ? ` > ${s.tab}` : ""}`, () => goThere(s)) : null,
        all && done ? btn("eval-finish", ".primary", "Finish", () => closeEvaluate()) : done ? btn("eval-next", ".primary", "Next step", () => step(following)) : btn("eval-skip", "", "Skip", () => step((E.at + 1) % L.length)),
        btn("eval-list", "", "All steps", () => { E.list = !E.list; draw(); }, { "aria-expanded": String(E.list), "aria-controls": "eval-steps" }),
        h("button.icon-btn", { type: "button", id: "eval-close", "aria-label": "Close; Help brings it back", title: "Close; Help brings it back", onclick: () => closeEvaluate() }, icon("x")))),
    E.list ? h("div.eval-more", h("ol.eval-steps", { id: "eval-steps" }, L.map((x, i) => h("li", h("button.eval-step", { type: "button", "aria-current": i === E.at ? "step" : null, dataset: { step: x.id, done: String(isDone(x.id)) }, onclick: () => step(i) },
      icon(isDone(x.id) ? "circle-check" : "chevron-right"), h("span", `${i + 1}. ${x.title}`), isDone(x.id) ? h("span.small.muted", "done") : null)))), btn("eval-again", "", "Start again", () => startAgain())) : null].filter(Boolean));
  if (had) { const f = document.getElementById(had) || E.el.querySelector(".btn.primary"); if (f) f.focus(); }
}

export const evaluateState = () => ({ open: !!E.el, at: E.data ? E.data.evaluate[E.at].id : null, done: doneIds() });
