// The player bar (UX-F5, UX-CF5, UX-SM4): play, pause, one step, a bar to scrub with, 0.25x to 8x. It keeps the time and asks for pictures; it draws none.
// A21: a picture that nobody sees is not drawn. On a hidden tab, in a hidden window or scrolled out of sight the clock stands still and goes on when the
// picture is back; while nothing plays, a picture is drawn only when something in it changed.
import { h, icon, clamp, announce } from "../dom.js";
import { segmented } from "../components/inputs.js";
import { tooltip } from "../components/overlay.js";

export const SPEEDS = [0.25, 0.5, 1, 2, 4, 8];
const players = new Set();
const CONTROLS = "button, input, select, textarea, a, summary, [role=button], [role=tab], [role=radio], [role=slider], [role=menuitem], [contenteditable]";

/** The Space key (shortcuts.js): plays or pauses the player on the page, unless a control has the focus and Space is that control's own key. */
export function spaceKey() {
  const p = [...players].find((q) => q.seen && q.ready());
  if (!p || document.querySelector(".scrim, dialog[open]")) return false;
  const f = document.activeElement;
  if (f && f !== document.body && f.matches(CONTROLS) && !f.closest("[data-player-key]")) return false;
  p.toggle();
  return true;
}

/** The next of the stops after s (d > 0), or the last one before it. */
export function near(stops, s, d) {
  if (d > 0) return stops.find((x) => x > s + 1e-9) ?? stops[stops.length - 1];
  return [...stops].reverse().find((x) => x < s - 1e-9) ?? stops[0];
}

/** Calls fn(true or false) as `el` comes into sight or leaves it (another tab, another page, scrolled away, a hidden window). */
export function watchSeen(el, fn) {
  let on = false, seen = null;
  const say = () => { const now = on && document.visibilityState !== "hidden"; if (now !== seen) { seen = now; fn(now); } };
  new IntersectionObserver((list) => { on = list[list.length - 1].isIntersecting; say(); }, { threshold: 0.02 }).observe(el);
  document.addEventListener("visibilitychange", say);
}

/**
 * o: {id, what, length (s), stage (the element that must be in sight), draw(s, playing) (one picture), text(s) (what the time reads), step(s, dir) (the next place to stop at), loop,
 *     barId, stops: () => [s, …] (the bar moves over these places only; default: anywhere)}
 */
export function createPlayer(o) {
  const P = { s: 0, length: o.length || 0, speed: 1, playing: false, seen: false, frames: 0, wanted: false, raf: 0, base: 0, from: 0, marks: [] };
  const btn = (ic, label, id, fn) => { const b = h("button.icon-btn", { type: "button", id, "aria-label": label, onclick: fn }, icon(ic)); tooltip(b, label); return b; };
  const playBtn = h("button.btn.small.pl-play", { type: "button", id: `${o.id}-play`, "aria-pressed": "false", onclick: () => P.toggle() }, icon("play"), h("span", "Play"));
  const bar = h("input.pl-bar", { type: "range", min: "0", max: "1", step: "any", value: "0", id: o.barId || `${o.id}-bar`, "aria-label": `Time in the ${o.what}` });
  const ticks = h("div.pl-ticks", { "aria-hidden": "true" });
  const readout = h("output.pl-time.mono", { id: `${o.id}-time`, for: bar.id });
  const jump = h("select.text-field.pl-jump", { id: `${o.id}-jump`, "aria-label": "Go to an event", hidden: true });
  const speed = segmented({ label: "Speed", small: true, value: "1", options: SPEEDS.map((v) => [String(v), `${v}×`]), onChange: (v) => P.setSpeed(+v) });
  speed.id = `${o.id}-speed`;
  const el = h("div.pl", { id: o.id, role: "group", "aria-label": `Player of the ${o.what}` },
    h("span.pl-keys", btn("skip-back", "One step back", `${o.id}-back`, () => P.stepBy(-1)), playBtn, btn("skip-forward", "One step on", `${o.id}-next`, () => P.stepBy(1))),
    h("div.pl-track", ticks, bar), readout, jump, speed);

  const show = () => {
    const f = P.length > 0 ? P.s / P.length : 0;
    const stops = o.stops && o.stops();
    if (stops) { let k = 0; while (k + 1 < stops.length && stops[k + 1] <= P.s + 1e-12) k++; bar.step = "1"; bar.max = String(Math.max(0, stops.length - 1)); bar.value = String(k); } else bar.value = String(f);
    bar.style.setProperty("--at", `${(100 * f).toFixed(3)}%`);
    const text = o.text ? o.text(P.s) : "";
    if (readout.textContent !== text) { readout.textContent = text; bar.setAttribute("aria-valuetext", text); }
  };
  function picture() { P.wanted = false; show(); o.draw(P.s, P.playing); P.frames++; }
  function loop(now) {
    P.raf = 0;
    if (!P.seen) return;
    if (P.playing) {
      let s = P.from + ((now - P.base) / 1000) * P.speed;
      if (s >= P.length) {
        if (o.loop && P.length > 0) { s %= P.length; P.from = s; P.base = now; } else { P.s = P.length; P.playing = false; state(); picture(); return; }
      }
      P.s = Math.max(0, s);
      picture();
      ask();
    } else if (P.wanted) picture();
  }
  function ask() { if (!P.raf && P.seen) P.raf = requestAnimationFrame(loop); }
  /** From here on the clock counts from the present place. */
  function rebase() { P.base = performance.now(); P.from = P.s; }
  function state() {
    playBtn.setAttribute("aria-pressed", String(P.playing));
    playBtn.replaceChildren(icon(P.playing ? "pause" : "play"), h("span", P.playing ? "Pause" : "Play"));
    if (o.onState) o.onState(P.playing);
  }
  Object.assign(P, {
    el, bar, ready: () => P.length > 0 && !el.hidden && !(o.blocked && o.blocked()),
    /** Draw the picture once more (something in it changed). */
    invalidate() { P.wanted = true; ask(); },
    play() { if (P.playing || !(P.length > 0)) return; if (P.s >= P.length) P.s = 0; P.playing = true; rebase(); state(); ask(); },
    pause() { if (!P.playing) return; P.playing = false; state(); P.invalidate(); },
    toggle() { if (P.playing) P.pause(); else P.play(); },
    seek(s) { P.s = clamp(s, 0, P.length); rebase(); show(); P.invalidate(); },
    setSpeed(v) { P.s = P.playing && P.seen ? clamp(P.from + ((performance.now() - P.base) / 1000) * P.speed, 0, P.length) : P.s; P.speed = v; rebase(); speed.setValue(String(v)); },
    stepBy(d) { P.pause(); P.seek(o.step ? o.step(P.s, d) : o.stops ? near(o.stops(), P.s, d) : P.s + (d * P.length) / 100); },
    setLength(v) { P.length = v; P.s = clamp(P.s, 0, v); rebase(); show(); },
    setMarks(list) {
      P.marks = list;
      const n = P.length || 1;
      ticks.replaceChildren(...list.map((m) => h("i", { title: m.label, style: `left:${((100 * m.s) / n).toFixed(3)}%` })));
      jump.hidden = !list.length;
      jump.replaceChildren(h("option", { value: "" }, "Go to…"), ...list.map((m, k) => h("option", { value: String(k) }, m.label)));
    },
  });
  bar.addEventListener("input", () => { const stops = o.stops && o.stops(); P.pause(); P.seek(stops ? stops[+bar.value] : +bar.value * P.length); });
  bar.addEventListener("keydown", (e) => {
    const d = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
    if (d) P.stepBy(d); else if (e.key === "PageUp" || e.key === "PageDown") { P.pause(); P.seek(P.s + (e.key === "PageUp" ? 0.1 : -0.1) * P.length); }
    else if (e.key === "Home") { P.pause(); P.seek(0); } else if (e.key === "End") { P.pause(); P.seek(P.length); } else if (e.key === " ") P.toggle(); else return;
    e.preventDefault();
  });
  jump.addEventListener("change", () => { const m = P.marks[+jump.value]; if (jump.value !== "" && m) { P.pause(); P.seek(m.s); announce(m.label); } jump.value = ""; });
  watchSeen(o.stage, (on) => { if (!on && P.playing) P.s = clamp(P.from + ((performance.now() - P.base) / 1000) * P.speed, 0, P.length); P.seen = on; rebase(); if (on) { P.wanted = true; ask(); } else if (P.raf) { cancelAnimationFrame(P.raf); P.raf = 0; } if (o.onSeen) o.onSeen(on); });
  players.add(P);
  return P;
}
