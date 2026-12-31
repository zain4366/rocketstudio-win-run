// The first-run tour (SH-11; T32, ADR-036 decisions 7 and 8): offered once on Home, never in the way; again from Help and the command palette.
// Each step (data/help/evaluate.json `tour`) stands beside the thing it speaks of. The page stays usable while it runs; Esc or End ends it and the
// focus goes back to where it was. The answer is a preference (`tour`), so it is not asked again after an update.
import { h, icon, announce } from "./dom.js";
import { api } from "./api.js";
import { prefs, set as setPrefs } from "./prefs.js";
import { place } from "./components/overlay.js";
import { toastError } from "./components/toast.js";

const LATE_MS = 4000;                   // how long a step waits for its page
let steps = null, run = null;

/** Remember an answer or a step without losing the rest of the preference. */
export const remember = (patch) => { setPrefs({ tour: { ...prefs.tour, ...patch } }, { quiet: true }); window.dispatchEvent(new CustomEvent("rs:tour")); };          // Home takes its offer away
export const answered = () => !!(prefs.tour && prefs.tour.answer);
export async function guidedSteps() { return steps || (steps = await api.get("/v1/help/evaluate")); }

const onScreen = (el) => { if (!el || !el.isConnected) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth; };
const find = (step) => [...document.querySelectorAll(step.target)].find((x) => x.getClientRects().length && !x.closest("[hidden]")) || null;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function startTour() {
  if (run) end(false);
  let data;
  try { data = (await guidedSteps()).tour; } catch (e) { toastError("The tour could not start", e); return null; }
  const back = document.activeElement;
  const ring = h("div.tour-ring", { "aria-hidden": "true", hidden: true });
  const card = h("section.popover.tour-card", { id: "tour-card", role: "dialog", "aria-modal": "false", "aria-labelledby": "tour-title", "aria-describedby": "tour-text", tabindex: "-1" });
  document.getElementById("overlay-layer").append(ring, card);
  run = { data, at: 0, ring, card, back, seq: 0, target: null };
  run.key = (e) => {
    if (e.key === "Escape" && !document.querySelector(".modal, .popover:not(.tour-card)")) { e.stopPropagation(); e.preventDefault(); end(true); }
    if (card.contains(document.activeElement) && (e.key === "ArrowRight" || e.key === "ArrowLeft")) { e.preventDefault(); go(run.at + (e.key === "ArrowRight" ? 1 : -1)); }
  };
  document.addEventListener("keydown", run.key, true);
  run.follow = setInterval(follow, 200);
  window.addEventListener("resize", follow);
  await go(0);
  return run;
}

export function end(refocus = true, answer = "tour") {
  if (!run) return;
  const r = run;
  run = null;
  clearInterval(r.follow);
  window.removeEventListener("resize", follow);
  document.removeEventListener("keydown", r.key, true);
  r.ring.remove();
  r.card.remove();
  remember({ answer });
  if (refocus) (r.back && r.back.isConnected && r.back !== document.body && r.back.offsetParent !== null ? r.back : document.getElementById("main")).focus();
}

/** The ring round the target and the card beside it, wherever the page has moved to. */
function follow() {
  if (!run) return;
  if (!onScreen(run.target)) run.target = find(run.data[run.at]) || run.target;        // the top bar and the status bar are drawn anew now and then
  const { ring, card, target } = run, on = onScreen(target);
  ring.hidden = !on;
  if (!on) { card.style.left = `${Math.max(8, innerWidth - card.offsetWidth - 16)}px`; card.style.top = `${Math.max(8, innerHeight - card.offsetHeight - 48)}px`; return; }
  const r = target.getBoundingClientRect(), key = [r.left, r.top, r.width, r.height, innerWidth, innerHeight, card.offsetHeight, card.offsetWidth].map(Math.round).join();
  if (run.key_ === key) return;
  run.key_ = key;
  Object.assign(ring.style, { left: `${r.left - 4}px`, top: `${r.top - 4}px`, width: `${r.width + 8}px`, height: `${r.height + 8}px` });
  place(card, target, run.data[run.at].side || "bottom", 12);
}

async function go(i) {
  if (!run) return;
  const n = run.data.length;
  if (i < 0 || i >= n) return;
  const step = run.data[i], my = ++run.seq;
  run.at = i;
  if (location.hash.replace(/^#\/?/, "").split("?")[0] !== step.page) location.hash = `#/${step.page}`;
  const until = performance.now() + LATE_MS;
  let t = null;
  while (run && my === run.seq && performance.now() < until) {
    t = find(step);
    if (t) break;
    await sleep(50);
  }
  if (!run || my !== run.seq) return;
  if (t && !t.closest("#topbar, #statusbar")) t.scrollIntoView({ block: "nearest", inline: "nearest" });
  run.target = t;
  run.key_ = "";
  draw(step, i, n);
  follow();
}

function draw(step, i, n) {
  const last = i === n - 1;
  const btn = (id, cls, label, fn) => h(`button.btn${cls}`, { type: "button", id, onclick: fn }, label);
  const next = last ? btn("tour-evaluate", ".primary", "Evaluate in 15 minutes", async () => { end(false, "tour"); const m = await import("./evaluate.js"); m.openEvaluate(); })
    : btn("tour-next", ".primary", "Next", () => go(i + 1));
  run.card.dataset.step = step.id;
  run.card.replaceChildren(
    h("div.tour-head", h("span.tour-count.mono", `${i + 1} / ${n}`), h("button.icon-btn", { type: "button", id: "tour-end", "aria-label": "End the tour (Esc)", onclick: () => end(true) }, icon("x"))),
    h("h3.tour-title", { id: "tour-title" }, step.title),
    h("p.tour-text", { id: "tour-text" }, step.text),
    h("div.tour-foot", i ? btn("tour-back", "", "Back", () => go(i - 1)) : btn("tour-stop", "", "Not now", () => end(true)), h("span.grow"), last ? btn("tour-done", "", "Done", () => end(true)) : null, next));
  announce(`${step.title}. ${step.text}`);
  requestAnimationFrame(() => { if (run && next.isConnected) next.focus({ preventScroll: true }); });
}

export const tourState = () => (run ? { step: run.data[run.at].id, target: run.target, card: run.card, ring: run.ring } : null);

/** The offer on Home, as a part of the page: nothing is covered and nothing waits for an answer. */
export function offer() {
  const el = h("section.welcome", { id: "home-welcome", "aria-labelledby": "welcome-h" },
    h("div.welcome-text", h("h2.home-h", { id: "welcome-h" }, "New here?"), h("p.small", "Eight short steps show you round. Or see a rocket opened, changed, flown and checked in about 15 minutes. Both are in Help too.")),
    h("div.welcome-actions",
      h("button.btn.primary", { type: "button", id: "welcome-tour", onclick: () => startTour() }, "Show me around"),
      h("button.btn", { type: "button", id: "welcome-evaluate", onclick: async () => { remember({ answer: "evaluate" }); (await import("./evaluate.js")).openEvaluate(); } }, "Evaluate in 15 minutes"),
      h("button.btn", { type: "button", id: "welcome-no", onclick: () => { remember({ answer: "no" }); announce("The tour is in Help when you want it."); document.getElementById("main").focus(); } }, "No, thank you")));
  return el;
}
