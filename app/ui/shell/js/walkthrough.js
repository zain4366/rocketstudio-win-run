// Keyboard-walkthrough recorder (T18, verify_T18 W1). Counts every pointer input the window receives (pointer*, mouse*, click with a
// pointer, wheel, contextmenu, touch*) and every key press while it records, and the walkthrough steps in order: open an example,
// solve the motor, the rocket design, the flight, a PDF. It records when the app was started for it (the owner's script sets
// ROCKETSTUDIO_WALKTHROUGH; GET /v1/status says "walkthrough": true) or when the page run starts it (window.__rsWalk.start()).
// The record goes to the sidecar (POST /v1/walkthrough/report), which writes it where the script asked; nothing leaves the computer.
import { api } from "./api.js";

export const STEPS = ["open_example", "solve_motor", "design", "flight", "pdf"];
const POINTER = ["pointerdown", "pointerup", "pointermove", "pointerover", "pointerenter", "pointercancel", "mousedown", "mouseup",
  "mousemove", "wheel", "contextmenu", "touchstart", "touchmove", "touchend", "dblclick"];

const W = { on: false, pointer: 0, keys: 0, steps: [], events: [], pages: [], pdf: null, started: 0, ended: 0, detail: {}, base: null, timer: null };

function stepDone(name, note) {
  const want = STEPS[W.steps.length];
  if (!W.on || W.steps.includes(name) || want !== name) return;
  W.steps.push(name);
  W.events.push({ t_ms: Math.round(performance.now() - W.started), step: name, note: note || "" });
  report();
  window.dispatchEvent(new CustomEvent("rs:walkstep", { detail: { step: name, done: W.steps.slice() } }));
}

function onPointer(e) {
  if (!W.on || !e.isTrusted) return;
  if (e.type === "click" && e.detail === 0) return;          // a click made by Enter or Space on a focused control
  W.pointer += 1;
  W.detail[e.type] = (W.detail[e.type] || 0) + 1;
}

function onClick(e) { onPointer(e); }

function onKey(e) {
  if (W.on && e.isTrusted && e.type === "keydown") W.keys += 1;
}

function onApi(e) {
  const d = e.detail || {};
  if (d.status < 200 || d.status >= 300) return;
  if (d.method === "POST" && d.path === "/v1/examples/open") { W.base = null; stepDone("open_example", d.body && d.body.id); }
  if (d.method === "POST" && /^\/v1\/(reports|flycard)\/export/.test(d.path)) {
    W.pdf = (d.response && (d.response.name || d.response.path)) || "pdf";
    W.pdfPath = (d.response && d.response.path) || null;
    stepDone("pdf", W.pdf);
  }
}

function onPage(e) {
  const p = e.detail && e.detail.page;
  if (!W.on || !p) return;
  W.pages.push(p);
  if (p === "designer" && W.steps.includes("solve_motor")) stepDone("design", "Rocket Designer shown with the solved motor");
}

async function poll() {
  if (!W.on) return;
  try {
    const st = await api.get("/v1/project/status");
    const m = st.modules || {};
    const s = (k) => (m[k] || {}).status;
    if (W.steps.includes("open_example")) {
      if (s("solid") === "solved" || (!m.solid && s("motor_library") === "solved")) stepDone("solve_motor", m.solid ? "solid" : "motor_library");
      if (W.steps.includes("design") && s("flight") === "solved") stepDone("flight", "flight solved");
    }
  } catch (_) { /* next tick */ }
}

async function report() {
  if (!W.on) return;
  W.ended = Date.now();
  try {
    await api.post("/v1/walkthrough/report", { pointer_events: W.pointer, key_events: W.keys, steps_done: W.steps, events: W.events,
      pages: W.pages.slice(-200), pdf: W.pdf, pdf_path: W.pdfPath, started_ms: W.startedEpoch, ended_ms: W.ended, pointer_detail: W.detail });
  } catch (_) { /* the page run reads window.__rsWalk.state() instead */ }
}

export function start() {
  if (W.on) return state();
  Object.assign(W, { on: true, pointer: 0, keys: 0, steps: [], events: [], pages: [], pdf: null, started: performance.now(), startedEpoch: Date.now(), detail: {} });
  for (const t of POINTER) document.addEventListener(t, onPointer, { capture: true, passive: true });
  document.addEventListener("click", onClick, { capture: true, passive: true });
  document.addEventListener("keydown", onKey, { capture: true, passive: true });
  window.addEventListener("rs:api", onApi);
  window.addEventListener("rs:pageshown", onPage);
  W.timer = setInterval(poll, 500);
  const banner = document.createElement("div");
  banner.className = "walk-banner";
  banner.id = "walk-banner";
  banner.setAttribute("role", "status");
  banner.textContent = "Recording a keyboard-only walkthrough: open an example, solve the motor, open the Rocket Designer, run the flight, export a PDF. Keep the mouse off this window.";
  document.body.append(banner);
  window.addEventListener("rs:walkstep", (e) => { banner.textContent = `Recording: ${e.detail.done.length} of ${STEPS.length} steps done (${e.detail.done.join(", ")})${e.detail.done.length === STEPS.length ? ". Done: you may close the app." : ""}`; });
  report();
  return state();
}

export function stop() {
  W.on = false;
  clearInterval(W.timer);
  for (const t of POINTER) document.removeEventListener(t, onPointer, { capture: true });
  document.removeEventListener("click", onClick, { capture: true });
  document.removeEventListener("keydown", onKey, { capture: true });
  window.removeEventListener("rs:api", onApi);
  window.removeEventListener("rs:pageshown", onPage);
  const b = document.getElementById("walk-banner");
  if (b) b.remove();
  return state();
}

export function state() {
  return { on: W.on, pointer_events: W.pointer, key_events: W.keys, steps_done: W.steps.slice(), events: W.events.slice(), pdf: W.pdf, pointer_detail: { ...W.detail } };
}

export async function maybeStart() {
  try { const s = await api.get("/v1/status"); if (s.walkthrough) start(); } catch (_) { /* not recording */ }
}

window.__rsWalk = { start, stop, state, STEPS };
