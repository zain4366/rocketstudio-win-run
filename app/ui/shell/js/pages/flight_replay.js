// Flight, Replay tab (UX-F5, FLT-12, RPT-03, UX-X2): the whole flight to scale with a player bar, four cameras, a HUD and the motor cut open while it burns, two plots
// linked to the picture, and the video. Every number is the flight's own (GET /v1/flight/replay); the page only draws (replay/state.js, camera.js, draw.js).
import { h, icon, announce } from "../dom.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { onUnits } from "../format.js";
import { onPrefs, prefs } from "../prefs.js";
import { segmented } from "../components/inputs.js";
import { tooltip } from "../components/overlay.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { plot } from "../components/plot.js";
import { createView3d } from "../designer/view3d.js";
import { figureFrame, seriesInUnit, errText } from "./sheet.js";
import { prepare, setAttitude, stateAt, line, at } from "../replay/state.js";
import { MODES, START, cameraAt, film, filmTime, filmSecond, openMotor } from "../replay/camera.js";
import { drawReplay, sectionPicture, readColors } from "../replay/draw.js";
import { createPlayer } from "../replay/player.js";
import { videoPanel } from "../video/dialog.js";

// what the HUD shows: [series, label, kind, decimals]
const HUD = [["altitude", "ALTITUDE", "altitude", 1], ["speed", "SPEED", "speed", 1], ["mach", "MACH", null, 2], ["acceleration", "ACCELERATION", "acceleration", 1], ["attitude", "ATTITUDE", "angle", 1]];
const SAY_SECONDS = 2.2;
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduced";

export function replayTab({ sheet, go, run }) {
  const S = { R: null, key: null, doc: null, view: null, C: null, H: null, F: null, how: { mode: "follow", look: { ...START }, cut: false }, hud: true, seq: 0, job: null, reach: 0, plots: [], shown: null, last: null };
  const notes = h("div.rpl-notes", { id: "rpl-notes" });
  const canvas = h("canvas.rpl-canvas", { id: "rpl-canvas", role: "img", "aria-label": "Launch replay" });
  const stage = h("div.rpl-stage", { id: "rpl-stage", tabindex: "0", role: "group", "aria-label": "Launch replay: Space plays, arrow keys turn the camera, plus and minus zoom, Home turns it back", dataset: { playerKey: "1" } }, canvas);
  const ctx = canvas.getContext("2d", { alpha: false });
  const flightTime = (s) => (S.how.mode === "cinematic" && S.F ? filmTime(S.F, s) : s);
  const player = createPlayer({ id: "rp", what: "launch replay", length: 0, stage, draw: () => draw(), text: (s) => `${flightTime(s).toFixed(2)} s`,
    step: (s, d) => { const T = S.R.t, t = flightTime(s), i = at(T, t), k = d > 0 ? Math.min(T.length - 1, i + 1) : T[i] < t ? i : Math.max(0, i - 1); return toSecond(T[k]); } });
  const toSecond = (t) => (S.how.mode === "cinematic" && S.F ? filmSecond(S.F, t) : t);

  const camera = segmented({ label: "Camera", small: true, value: "follow", options: MODES, onChange: (m) => setMode(m) });
  camera.id = "rpl-camera";
  const cutBtn = h("button.btn.small", { type: "button", id: "rpl-cut", "aria-pressed": "false", onclick: () => setCut(!S.how.cut) }, icon("flame"), "Motor cut open");
  const hudBtn = h("button.btn.small", { type: "button", id: "rpl-hud", "aria-pressed": "true", onclick: () => { S.hud = !S.hud; hudBtn.setAttribute("aria-pressed", String(S.hud)); player.invalidate(); } }, icon("gauge"), "Numbers");
  const home = h("button.icon-btn", { type: "button", id: "rpl-home", "aria-label": "Turn the camera back (Home)", onclick: () => turnBack() }, icon("maximize-2"));
  tooltip(home, "Turn the camera back (Home)");
  const recBtn = h("button.btn.small", { type: "button", id: "rpl-record", "aria-expanded": "false", onclick: () => video.toggle() }, icon("video"), "Record");
  const video = videoPanel({ id: "rpl-video", button: recBtn, source: () => source() });
  const tools = h("div.rpl-tools", camera, cutBtn, hudBtn, home, h("span.grow"), recBtn);
  const said = h("ul.rpl-said.small.muted", { id: "rpl-said" });
  const plots = figureFrame("Altitude and speed (hover: the replay and the motor show the same instant)", null, "rpl-plots");
  const section = h("canvas.rpl-section", { id: "rpl-section", role: "img", "aria-label": "The motor cut lengthwise at the time shown" });
  const sectionSay = h("p.small.muted", { id: "rpl-section-say" });
  const sectionFig = figureFrame("Motor section", null, "rpl-section-fig");
  sectionFig.body.append(section, sectionSay);
  const body = h("div.rpl-body", stage, tools, player.el, video.el, h("div.rpl-linked", plots.el, sectionFig.el), said);
  const none = h("div", { id: "rpl-none" });
  sheet.append(notes, body, none);

  // ------------------------------------------------------------------ the picture
  function resize() {
    const w = Math.round(stage.clientWidth);
    if (!w) return false;
    const hh = Math.round(Math.min(Math.max(320, (w * 9) / 16), Math.max(320, 0.7 * window.innerHeight))), d = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(w * d) || canvas.height !== Math.round(hh * d)) { canvas.width = Math.round(w * d); canvas.height = Math.round(hh * d); canvas.style.height = `${hh}px`; }
    S.u = d;
    return true;
  }
  /** The HUD's cells at a state; `rate` is how fast the film runs against the flight. */
  function hudAt(st, how, s) {
    if (!S.H) return null;
    const cells = [["TIME", st.t.toFixed(2), "s"]];
    for (const [k, label, , digits] of HUD) {
      const q = S.H[k];
      if (!q) continue;
      const v = k === "attitude" && (st.hanging || !st.attitudeKnown) ? null : line(S.R.t, q.values, st.t);
      cells.push([label, v === null || !Number.isFinite(v) ? "—" : v.toFixed(q.top >= 1000 ? 0 : digits).replace(/^-(0(\.0+)?)$/, "$1"), v === null ? "" : q.unit]);
    }
    const e = [...S.doc.events].reverse().find((x) => x.of === "rocket" && st.t >= x.t_s && st.t - x.t_s < SAY_SECONDS && (x.t_s > 0 || st.t > 0));
    let say = e ? e.label : "";
    if (how.mode === "cinematic" && how.film) {
      const a = filmTime(how.film, s - 0.05), b = filmTime(how.film, s + 0.05), rate = (b - a) / 0.1;
      if (rate > 0 && (rate < 0.8 || rate > 1.25)) say = `${say ? `${say} · ` : ""}${rate < 1 ? `slowed to ${rate.toFixed(2)}×` : `${rate < 10 ? rate.toFixed(1) : Math.round(rate)}× faster`}`;
    }
    return { cells, say, name: S.doc.name || "" };
  }
  /** One picture of the flight: the film second `s` of the camera `how`, w x h points, text `u` points per CSS pixel. The screen and the video both come from here. */
  function picture(g, w, hh, how, s, u, withHud) {
    const t = how.mode === "cinematic" ? filmTime(how.film, s) : s, st = stateAt(S.R, t), cam = cameraAt(S.R, st, { ...how, s }, w / hh);
    const out = drawReplay(g, w, hh, S.R, st, cam, { C: S.C, u, view: S.view && !S.view.failed() ? S.view : null, reach: S.reach, hud: withHud ? hudAt(st, how, s) : null });
    return { st, cam, ...out };
  }
  function draw() {
    if (!S.R || !resize()) return;
    if (!S.C) S.C = readColors();
    const how = { ...S.how, film: S.F, still: reduced() };
    S.shown = picture(ctx, canvas.width, canvas.height, how, player.s, S.u, S.hud);
    S.shown.film_s = player.s;
    drawSectionHere(S.shown.st);
    linkPlots(S.shown.st.t);
    if (!player.playing) canvas.setAttribute("aria-label", `Launch replay at ${S.shown.st.t.toFixed(2)} seconds, ${(MODES.find((m) => m[0] === S.how.mode) || [])[1]} camera`);
  }
  function drawSectionHere(st) {
    const q = openMotor(S.R, st) || st.motors[st.motors.length - 1];
    sectionFig.el.hidden = !q;
    if (!q) return;
    const w = Math.round(section.clientWidth * S.u), hh = Math.round(section.clientHeight * S.u);
    if (!w || !hh) return;
    const left = Math.round(q.part * 1000), sig = `${q.m.mount}|${q.burning ? st.t.toFixed(3) : left}|${w}|${hh}|${S.sectionSig || 0}`;
    if (sig === S.sectionWas) return;
    S.sectionWas = sig;
    if (section.width !== w || section.height !== hh) { section.width = w; section.height = hh; }
    sectionPicture(section.getContext("2d"), w, hh, S.R, q, S.C, S.u);
    const text = `${q.m.name}: ${(100 * q.part).toFixed(0)} % of its propellant left`;
    if (sectionSay.textContent !== text) sectionSay.textContent = text;
  }

  // ------------------------------------------------------------------ cameras
  function setMode(m) {
    const t = flightTime(player.s), was = S.how.mode;
    S.how.mode = m;
    camera.setValue(m);
    S.how.look = { ...START };
    cutBtn.disabled = m !== "follow";
    cutBtn.title = m === "follow" ? "" : m === "cinematic" ? "The cinematic camera opens the motor by itself" : "Choose the Follow camera to look into the motor";
    if (m === "cinematic" || was === "cinematic") { player.setLength(m === "cinematic" ? S.F.length : S.R.end); player.seek(m === "cinematic" && t === 0 ? 0 : toSecond(t)); marks(); }
    player.invalidate();
  }
  function setCut(on) { S.how.cut = on; cutBtn.setAttribute("aria-pressed", String(on)); player.invalidate(); }
  function turnBack() { S.how.look = { ...START }; player.invalidate(); announce("The camera is back where it was"); }
  function turn(dy, dp) { const l = S.how.look; l.yaw = ((l.yaw + dy + 540) % 360) - 180; l.pitch = Math.min(85, Math.max(-60, l.pitch + dp)); player.invalidate(); }
  function zoom(f) { S.how.look.zoom = Math.min(40, Math.max(0.08, S.how.look.zoom * f)); player.invalidate(); }
  let drag = null;
  canvas.addEventListener("pointerdown", (e) => { stage.focus({ preventScroll: true }); drag = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); canvas.classList.add("dragging"); e.preventDefault(); });
  canvas.addEventListener("pointermove", (e) => { if (!drag) return; turn(-(e.clientX - drag[0]) * 0.35, (e.clientY - drag[1]) * 0.3); drag = [e.clientX, e.clientY]; });
  for (const k of ["pointerup", "pointercancel"]) canvas.addEventListener(k, () => { drag = null; canvas.classList.remove("dragging"); });
  canvas.addEventListener("wheel", (e) => { if (!e.ctrlKey && document.activeElement !== stage) return; e.preventDefault(); zoom(Math.exp(-Math.max(-240, Math.min(240, e.deltaY)) * 0.0015)); }, { passive: false });
  canvas.addEventListener("dblclick", () => turnBack());
  stage.addEventListener("keydown", (e) => {
    if (e.target !== stage || e.ctrlKey || e.metaKey || e.altKey) return;
    const a = { ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, 6], ArrowDown: [0, -6] }[e.key];
    if (a) turn(...a); else if (e.key === "+" || e.key === "=") zoom(1.25); else if (e.key === "-" || e.key === "_") zoom(0.8); else if (e.key === "Home") turnBack();
    else if (e.key === ",") player.stepBy(-1); else if (e.key === ".") player.stepBy(1); else return;
    e.preventDefault();
  });
  new ResizeObserver(() => { if (player.seen) player.invalidate(); }).observe(stage);

  // ------------------------------------------------------------------ linked plots (UX-X2)
  function linkPlots(t) {
    for (const p of S.plots) {
      const u = p.handle && p.handle.state.u;
      if (!u || p.contains(document.activeElement) || p.matches(":hover")) continue;
      const x = u.valToPos(t, "x");
      let m = p.querySelector(".rpl-now");
      if (!m) { m = h("div.rpl-now", { "aria-hidden": "true" }); u.over.append(m); }
      m.style.transform = `translateX(${x.toFixed(1)}px)`;
      m.hidden = !(x >= 0 && x <= u.over.clientWidth);
    }
  }
  async function makePlots(my) {
    const H = {};
    const T = S.doc.vars;
    await Promise.all(HUD.map(async ([k, , kind]) => {
      if (!T[k]) return;
      const r = kind === null ? { arrays: [T[k]], unit: "" } : await seriesInUnit([T[k]], kind);
      H[k] = { values: r.arrays[0], unit: r.unit === "deg" ? "°" : r.unit, top: Math.max(...r.arrays[0].map((x) => Math.abs(x || 0))) };
    }));
    if (my !== S.seq) return;
    S.H = H;
    for (const p of S.plots) { try { p.destroy(); } catch (_) { /* gone */ } }
    const events = S.doc.events.filter((e) => e.of === "rocket" && ["burnout", "apogee", "separation", "drogue", "main", "landing"].includes(e.kind)).map((e) => ({ x: e.t_s, label: e.label }));
    const one = (k, title, id) => plot({ id, title, x: { label: "Time", unit: "s", values: S.doc.t }, y: { label: title, unit: H[k].unit }, series: [{ label: title, values: H[k].values, role: "current" }], height: 170, syncKey: "flight-replay",
      filename: `replay_${k}.csv`, events: k === "altitude" ? events : [], onHover: (i) => { if (!player.playing && !video.busy()) player.seek(toSecond(S.doc.t[i])); } });
    S.plots = [one("altitude", "Altitude", "rpl-plot-altitude"), one("speed", "Speed", "rpl-plot-speed")];
    plots.body.replaceChildren(...S.plots);
    player.invalidate();
  }
  function marks() {
    const list = S.doc.events.filter((e) => e.of === "rocket").map((e) => ({ s: toSecond(e.t_s), label: `${e.label}, ${e.t_s.toFixed(2)} s` }));
    player.setMarks(list);
  }

  // ------------------------------------------------------------------ the video (RPT-03)
  function source() {
    const cams = [["cinematic", "Cinematic (moving)"], ["ground", "On the ground (fixed place)"], ["follow", "Following"], ["onboard", "On board"]], R = S.R;
    return {
      what: "replay", name: `${S.doc.name || "rocket"} replay`, views: { label: "Camera", options: cams, value: S.how.mode }, numbers: true,
      parts: [["all", "Whole flight"], ["burn", "Lift-off and burn"], ["here", "Ten seconds from the time shown"]],
      /** What a film of this camera and part shows: its natural length and the film second at each moment. */
      film({ view, part }) {
        const cine = view === "cinematic", F = S.F, end = cine ? F.length : R.end, burn = Number.isFinite(R.lit) ? R.out : Math.min(R.end, 5), now = flightTime(player.s);
        const span = part === "burn" ? (cine ? [F.open, F.inside + 1] : [0, Math.min(R.end, 1.6 * burn + 1)]) : part === "here" ? (cine ? [filmSecond(F, now), Math.min(end, filmSecond(F, now) + 10)] : [Math.min(now, Math.max(0, R.end - 10)), Math.min(R.end, Math.max(10, now + 10))]) : [0, end];
        return { from: span[0], to: span[1], seconds: cine ? span[1] - span[0] : part === "all" ? Math.min(30, span[1] - span[0]) : span[1] - span[0] };
      },
      /** Draws film second `s` into a canvas context. */
      draw(g, w, hh, s, { view, numbers }) {
        const same = view === S.how.mode;
        return picture(g, w, hh, { mode: view, look: same ? S.how.look : { ...START }, cut: same && S.how.cut, film: S.F, still: false }, s, Math.min(w, (hh * 16) / 9) / 1280 * (hh > w ? 1.9 : 1), numbers);
      },
      begin() { player.pause(); S.recording = true; }, end() { S.recording = false; player.invalidate(); },
    };
  }

  // ------------------------------------------------------------------ load
  function sayWhat() {
    const d = S.doc, w = d.words, known = d.attitude && d.attitude.same, why = d.attitude && !d.attitude.same ? d.attitude.why : d.refly ? null : d.why_path, rows = [];
    if (known) rows.push(w.attitude_flown);
    else if (why) rows.push(w[why]);
    else if (S.job) rows.push("The rocket is drawn along its path while the same flight is flown again for its attitude.");
    else rows.push(w.attitude_path);
    for (const k of ["canopy", "dropped", "grain_own", "grain_tube"]) if (d.said[k]) rows.push(w[k]);
    if (S.view && S.view.failed()) rows.push("This computer's graphics driver offers no WebGL 2: the rocket is not drawn, everything else is.");
    said.replaceChildren(...rows.map((x) => h("li", x)));
    notes.replaceChildren(...[d.status === "stale" ? banner("warning", "Something in the project has changed since this flight. The replay shows the stored flight; run it again for the present design.", run ? { action: "Run again", onAction: () => run() } : {}) : null].filter(Boolean));
  }
  function empty() {
    body.hidden = true;
    notes.replaceChildren();
    none.replaceChildren(emptyState({ iconName: "play", text: "The launch replay appears here after a flight: the whole flight to scale, with cameras, a HUD and video.", action: "Run flight", onAction: () => (run ? run() : go("Summary")) }));
  }
  async function load() {
    const my = ++S.seq;
    let d;
    try { d = await api.get("/v1/flight/replay"); } catch (e) { if (my === S.seq) { none.replaceChildren(banner("error", errText(e))); body.hidden = true; } return; }
    if (my !== S.seq) return;
    if (d.status === "none") { S.key = null; S.R = null; player.pause(); player.setLength(0); empty(); return; }
    none.replaceChildren();
    body.hidden = false;
    const same = S.key === d.key && S.R;
    S.doc = d;
    if (!same) {
      S.key = d.key;
      S.R = prepare(d);
      S.F = film(S.R);
      player.pause();
      player.setLength(S.how.mode === "cinematic" ? S.F.length : S.R.end);
      player.s = 0;
      S.sectionSig = (S.sectionSig || 0) + 1;
      await makePlots(my);
      if (my !== S.seq) return;
    } else if (d.attitude) setAttitude(S.R, d.attitude);
    marks();
    sayWhat();
    try {
      if (!S.view) S.view = createView3d({ id: "rp3", layer: true, plain: true, onSelect: () => {}, onHover: () => h("span") });
      const [sc, st] = await Promise.all([api.post("/v1/design/scene3d", { have: S.view.have() }), api.get("/v1/design/state")]);
      if (my !== S.seq) return;
      const by = new Map(), walk = (c) => { by.set(c.id, c); for (const k of c.children || []) walk(k); };
      if (st.design) walk(st.design.rocket);
      S.view.V.mode = "realistic";
      S.view.setDesign(by);
      S.view.setScene(sc);
      S.reach = sc.reach_m;
      sayWhat();
    } catch (e) { S.view = null; }                                             // no design to draw any more: marker, path and numbers stay
    player.invalidate();
    if (d.refly && !d.attitude) fetchAttitude(my);
  }
  async function fetchAttitude(my) {
    try {
      S.job = await jobs.start("flight.attitude", {}, "/v1/flight/replay/attitude");
      sayWhat();
      await S.job.done;
      const r = S.job.result;
      S.job = null;
      if (my !== S.seq || !r) { if (my === S.seq) sayWhat(); return; }
      S.doc.attitude = r;
      setAttitude(S.R, r);
      sayWhat();
      player.invalidate();
    } catch (e) { S.job = null; if (my === S.seq) sayWhat(); }                  // stays drawn along its path, and says so
  }

  onPrefs((p, changed) => { if (changed.includes("theme") || changed.includes("reduce_motion")) { S.C = null; S.sectionWas = null; if (S.view && S.view.V.scene) S.view.readColors(); player.invalidate(); } });
  onUnits(() => { if (S.R) makePlots(S.seq).catch(() => {}); });

  return {
    S, player, video, load, setMode, setCut, turn, zoom, picture, source, stateAt: (t) => stateAt(S.R, t), cameraAt: (t, how, a) => cameraAt(S.R, stateAt(S.R, t), { ...S.how, film: S.F, ...how }, a),
    draw, hudAt, get seconds() { return player.length; },
  };
}
