// Flowfield Studio: a sudden start in time (T31; CFD-09, UX-CF5, RPT-03): the player under the picture, with the number of the shown frame and its physical time, and the video or the image sequence
// of it. The frames are states that the solver reached, never a mix of two; the engine works every quantity out from them (cfd/frames.js, api/t31_frames.py).
import { h, icon, digits, clamp } from "../dom.js";
import { createPlayer } from "../replay/player.js";
import { videoPanel } from "../video/dialog.js";
import { Frames } from "../cfd/frames.js";
import { FieldPainter, drawFrame, extent, fitView, themeInk } from "../cfd/viewer.js";
import { drawBar } from "../cfd/picture.js";
import { getBytes } from "../cfd/run.js";
import { api } from "../api.js";
import { project } from "../project.js";
import { errText } from "./sheet.js";

const RATE = 30;                                                                     // stored frames shown in a second at speed 1
const ms = (t) => `${digits(t * 1000, 4)} ms`;

/** o: {view (cfd/viewer.js), name() (the quantity shown), log(name), final(name) (its values at the end of the run), bar() (the colour bar as drawBar takes it), shown(k) (another frame is in the picture), results()} */
export function startTab(o) {
  const T = { F: null, k: null, used: false, scaled: null, id: null, drawn: null, why: "", part: 0 };
  const last = () => (T.F ? T.F.count - 1 : 0), clampK = (k) => clamp(k, 0, last()), kOf = (s) => clampK(Math.floor(s * RATE + 1e-6));
  let stops = [0];
  const player = createPlayer({ id: "cfd-start", what: "start", length: 0, stage: o.view.el, stops: () => stops, blocked: () => el.hidden || !ready(),
    draw: (s) => put(kOf(s)), text: (s) => (T.F ? `frame ${kOf(s) + 1} of ${T.F.count}, ${ms(T.F.times[kOf(s)])}` : "") });
  const recBtn = h("button.btn.small", { type: "button", id: "cfd-start-record", "aria-expanded": "false", onclick: () => video.toggle() }, icon("video"), "Record");
  const note = h("p.small.muted", { id: "cfd-start-note", "aria-live": "polite" });
  const video = videoPanel({ id: "cfd-start-video", button: recBtn, source });
  const row = h("div.ff-start-row", player.el, recBtn);
  const el = h("div.ff-start", { id: "cfd-start-host", hidden: true }, row, video.el, note);
  const ready = () => !!T.F && T.F.has(o.name());
  const gone = () => !T.F || !o.results();                                               // another project was opened while the recorder was on show

  /** Frame k into the picture. The last one is the finished field itself, in full. */
  function put(k) {
    if (!ready()) return;
    const name = o.name(), s = T.F.set(name);
    if (T.drawn && T.drawn[0] === k && T.drawn[1] === name) return;
    if (k !== last()) T.used = true;
    if (!T.used) return;                                                             // still at the end, as it was opened: nothing to change
    T.drawn = [k, name];
    T.k = k === last() ? null : k;
    o.view.setValues(k === last() ? o.final(name) || s.q[k] : s.q[k], o.log(name));
    o.view.set({ range: o.range(name) });
    o.view.paint();
    if (T.scaled !== name) { T.scaled = name; o.scale(); }
    o.shown(T.k, player.playing);
  }

  function say() {
    const v = o.results(), sudden = v && v.case.start === "sudden";
    el.hidden = !sudden;
    if (!sudden) return;
    const has = !!T.F;
    row.hidden = !has;
    if (!has) { video.close(); video.el.hidden = true; }
    player.el.toggleAttribute("inert", !ready());
    recBtn.disabled = !ready();
    const slow = has ? (T.F.times[last()] - T.F.times[0]) / (last() / RATE) : 0;
    note.textContent = T.why ? T.why : !has ? "" : !ready() ? `Loading the frames${T.part ? `, ${Math.round(100 * T.part)} %` : ""}` : `At 1× a second shows ${ms(slow)} of the start. Every frame is a state the solver reached; the colours mean the same in all of them.`;
  }

  /** The shown result has changed. */
  async function update(v) {
    const id = v && v.frames ? v.frames.id : null;
    if (id && id === T.id) { say(); return; }
    Object.assign(T, { F: null, k: null, used: false, scaled: null, id, drawn: null, why: "", part: 0 });
    player.pause();
    player.setLength(0);
    const sudden = v && v.case.start === "sudden";
    if (sudden && !id) T.why = o.lost() ? `The frames in time were not kept: ${o.lost()}.` : "This start has no frames in time. Start it again to play it.";
    say();
    if (!id) return;
    const a = await api.get("/v1/cfd/frames");
    if (T.id !== id) return;
    if (!a.here) { T.why = `This start cannot be played here: ${a.why}.`; say(); return; }
    T.F = new Frames(a, getBytes);
    stops = a.times_s.map((_, k) => k / RATE);
    player.setLength(last() / RATE);
    player.seek(player.length);
    await fetchName();
  }
  /** Another quantity: its frames, then the same moment again. */
  async function fetchName() {
    const F = T.F, name = o.name();
    if (!F || F.has(name)) { again(); return; }
    T.part = 0;
    say();
    try { await F.load(name, (p) => { T.part = p; if (F === T.F) say(); }); } catch (e) { if (F === T.F) { T.why = `The frames cannot be read: ${errText(e)}`; T.F = null; say(); } return; }
    if (F === T.F && F.has(o.name())) again();
  }
  function again() { say(); T.drawn = null; if (T.used) put(kOf(player.s)); }

  // ------------------------------------------------------------------ the video (RPT-03, CFD-09)
  const film = { canvas: null, painter: null, at: null };
  function close() { if (film.painter) film.painter.destroy(); Object.assign(film, { canvas: null, painter: null, at: null }); }
  function painterFor(w, hh, bar) {
    if (!film.painter || film.canvas.width !== w || film.canvas.height !== hh) {
      close();
      film.canvas = h("canvas"); film.canvas.width = w; film.canvas.height = hh;
      film.painter = new FieldPainter(film.canvas);
      film.painter.mesh(o.view.state.mesh);
      film.painter.colours(bar.map, bar.reverse);
    }
    return film.painter;
  }
  const mix = (a, b, f) => a + (b - a) * f;
  /** The camera: all of the flow, what the Field tab shows, or a slow way from the first to the second. */
  function camera(what, f, W, H) {
    const s = o.view.state, [x0, x1, r1] = extent(s.mesh), all = fitView([x0, x1, s.mirror ? -r1 : 0, r1], W, H, 1.02);
    const seen = s.touched ? { ...s.view, scale: s.view.scale * Math.min(W / s.box[2], H / s.box[3]) } : fitView(o.view.span("nozzle"), W, H, 1.5);
    if (what === "whole") return all;
    if (what === "shown") return s.touched ? seen : all;
    const e = f * f * (3 - 2 * f), scale = all.scale * (seen.scale / all.scale) ** e, w = Math.abs(1 / seen.scale - 1 / all.scale) > 1e-12 ? (1 / scale - 1 / all.scale) / (1 / seen.scale - 1 / all.scale) : e;
    return { x: mix(all.x, seen.x, w), r: mix(all.r, seen.r, w), scale };                     // straight towards the place, not past it
  }
  /** One picture of w × hh pixels: frame k. What every saved picture says stands on it too (UX-CF3, CFD-11). */
  function draw(g, w, hh, s, { view }) {
    if (gone()) throw new Error("the flow field is no longer there");
    const k = clampK(Math.round(s)), name = o.name(), set = T.F.set(name), v = o.results(), m = o.view.state.mesh, st = o.view.state, wide = w > hh, u = Math.min(w, hh) / 720, ink = { ...themeInk() }, bar = o.bar(), font = ink.font;
    g.save();
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.fillStyle = ink.ground; g.fillRect(0, 0, w, hh);
    const L = Math.round(74 * u), W = Math.round(w - L - 30 * u), top = Math.round((wide ? 92 : 176) * u), low = Math.round((wide ? 158 : 210) * u), room = hh - top - low, [x0, x1, r1] = extent(m), H = Math.round(wide ? room : Math.min(room, view === "whole" ? Math.max(0.6 * W, (1.2 * (st.mirror ? 2 : 1) * r1 * W) / (x1 - x0)) : 1.25 * W)), T0 = Math.round(top + (room - H) * 0.35);
    const box = [L, T0, W, H], cam = camera(view, last() ? k / last() : 0, W, H), p = painterFor(w, hh, bar);
    if (film.at !== `${name}|${k}`) { p.field(set.q[k], st.log); film.at = `${name}|${k}`; }
    p.draw(cam, box, { range: o.range(name), mirror: st.mirror, smooth: st.smooth });
    g.drawImage(film.canvas, 0, 0);                                                           // in the same task as the draw: its canvas is not kept
    drawFrame(g, m, cam, box, { ink, length: st.length, mirror: st.mirror, k: 1.35 * u });
    const text = (t, x, y, size, weight = 400, colour = ink.ink, align = "left") => { g.font = `${weight} ${size * u}px ${font}`; g.fillStyle = colour; g.textAlign = align; g.textBaseline = "alphabetic"; g.fillText(t, x, y); };
    const fit = (t, x, y, size, room2, weight, colour) => { let q = size; do { g.font = `${weight} ${q * u}px ${font}`; q *= 0.95; } while (g.measureText(t).width > room2 && q > 9); text(t, x, y, q / 0.95, weight, colour); };
    const time = ms(T.F.times[k]), right = L + W;
    text(time, right, (wide ? 48 : 60) * u, 34, 600, ink.ink, "right");
    text(`frame ${k + 1} of ${T.F.count}`, right, (wide ? 74 : 88) * u, 16, 400, ink.soft, "right");
    fit(`${bar.label.replace(/ *\(.*/, "")} in a sudden start`, L, (wide ? 42 : 60) * u, 27, W - 250 * u, 600, ink.ink);
    fit(`${v.case.name}, ${v.case.model_name}, ${v.mesh.cells.toLocaleString("en-US")} cells`, L, (wide ? 70 : 88) * u, 16, W - 250 * u, 400, ink.soft);
    const y = hh - (wide ? 100 : 128) * u;
    text(`${bar.label}${bar.unit ? ` (${bar.unit})` : ""}`, L, y, 16, 600);
    drawBar(g, bar, [L, y + 12 * u, W], ink, 1.35 * u);
    const foot = v.label.charAt(0).toUpperCase() + v.label.slice(1) + ".", name2 = (project.status && project.status.name) || "";
    fit(foot, L, hh - 14 * u, 15, wide ? 0.72 * W : W, 600, ink.ink);
    if (wide) text(name2, right, hh - 14 * u, 15, 400, ink.soft, "right");
    g.restore();
  }
  function source() {
    if (!ready()) return null;
    T.used = true;                                                                       // from here on the colours cover every frame, in the picture as in the video
    T.drawn = null;
    put(kOf(player.s));
    const what = o.bar().label.replace(/ *\(.*/, "").toLowerCase();
    return { what: "start", name: `${(project.status && project.status.name) || "project"} start ${what}`, parts: null, numbers: false, rate: false, gone,
      views: { label: "Camera", options: [["moving", "Moving in"], ["whole", "Fixed, all of the flow"], ["shown", "Fixed, as in the picture above"]], value: "moving" },
      film: () => (T.F ? { from: 0, to: last(), seconds: Math.max(1, Math.round(T.F.count / RATE)) } : { from: 0, to: 0, seconds: 1 }), draw, begin() { player.pause(); }, end() { close(); player.invalidate(); } };
  }

  return { el, player, video, update, changed: fetchName, state: T, source,
    /** The frame in the picture; undefined for the end of the run, which is the result itself. */
    frame: () => (T.k === null ? undefined : T.k),
    /** {iteration, time_s} of that frame. */
    moment: () => (T.k === null ? null : { iteration: T.F.iterations[T.k], time_s: T.F.times[T.k] }),
    /** The colours' range for all frames, once the player was used. */
    range: (name) => (T.used && T.F && T.F.has(name) ? T.F.set(name) : null),
    values: (name) => (T.k !== null && T.F && T.F.has(name) ? T.F.set(name).q[T.k] : null),
    draw };
}
