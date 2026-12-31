// Solid Motor, Burnback tab (UX-SM4): the burning fronts the solver stored with the result
// (GET /v1/solid/burnback: values.geometry.contours, 512 x 512 map and 500 web steps for
// fast-marching shapes, exact circles for closed forms), coloured by the time each was reached,
// with the player bar of T31 (play, speed, one front back or on, Space). The animation only redraws stored
// paths: no request and no fast marching per frame. Burning area and Kn against web from the same result.
// T31 (RPT-03): the burn as a video, with the area curve and the numbers.
import { h, icon } from "../dom.js";
import { plot } from "../components/plot.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { segmented } from "../components/inputs.js";
import { gradientCanvas, cssColor, lineRange, rgbOf } from "../components/colormap.js";
import { api } from "../api.js";
import { format, onUnits } from "../format.js";
import { onPrefs } from "../prefs.js";
import { tokenColor } from "./drawing.js";
import { figureFrame, sourceRow, seriesInUnit, errText } from "./sheet.js";
import { createPlayer } from "../replay/player.js";
import { line } from "../replay/state.js";
import { videoPanel } from "../video/dialog.js";

const MAP = "viridis";

export function burnbackTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Burnback;
  const B = { view: null, set: 0, level: 0, part: 0, paths: null, colors: null, size: 0, plots: [], frames: 0, seq: 0, lastDrawn: -1 };

  const bannerHost = h("div.sheet-banner");
  const srcHost = h("div.source-host");
  const canvas = h("canvas.burnback-canvas", { id: "solid-burnback-canvas", role: "img", "aria-label": "Burning fronts of the selected segment, coloured by time" });
  const stage = h("div.burnback-stage", canvas);
  const times = () => { const set = B.view && B.view.sets[B.set]; return set ? set.levels.map((l) => l.t_s) : [0]; };
  const player = createPlayer({ id: "solid-burnback", barId: "solid-burnback-slider", what: "burn", stage, loop: true, stops: times, draw: (s) => { place(s); draw(); }, text: (s) => `${s.toFixed(2)} s`, blocked: () => sheet.hidden });
  const recBtn = h("button.btn.small", { type: "button", id: "solid-burnback-record", "aria-expanded": "false", onclick: () => video.toggle() }, icon("video"), "Record");
  const video = videoPanel({ id: "solid-burnback-video", button: recBtn, source: () => source() });
  const readout = h("div.burnback-readout.mono", { "aria-live": "off" });
  const legend = h("div.burnback-legend");
  const pickHost = h("div.burnback-pick");
  const fronts = figureFrame("Burning fronts", h("span.figure-tools", pickHost), "solid-burnback-figure");
  const plotsFig = figureFrame("Burning area and Kn against web burnt", null, "solid-burnback-plots");
  const note = h("p.small.muted");
  sheet.append(bannerHost, srcHost, fronts.el, plotsFig.el, note);
  fronts.body.append(stage, player.el, h("div.burnback-controls", readout, h("span.grow"), recBtn), legend, video.el);

  /** The part of the colour map whose lines can be seen on the propellant in this theme (UX-A1). */
  const frontSpan = () => lineRange(MAP, rgbOf(tokenColor("--drw-grain")), document.documentElement.dataset.theme.startsWith("hc-") ? 4.5 : 3);

  /** The burn time s: the last stored front that it has reached, and how far it is on the way to the next one. */
  function place(s) {
    const T = times();
    let k = 0;
    while (k + 1 < T.length && T[k + 1] <= s + 1e-12) k++;
    B.level = k;
    B.part = k + 1 < T.length && T[k + 1] > T[k] ? Math.min(1, Math.max(0, (s - T[k]) / (T[k + 1] - T[k]))) : 0;
  }
  const levelTime = (n) => { const T = times(); return T[Math.max(0, Math.min(n, T.length - 1))]; };

  // ------------------------------------------------------------------ geometry -> Path2D (once per set, in outer radii)
  function buildPaths() {
    const set = B.view && B.view.sets[B.set];
    if (!set) { B.paths = null; return; }
    const dpr = window.devicePixelRatio || 1;
    const cssW = Math.max(240, Math.min(fronts.body.clientWidth - 24, 440));
    canvas.style.width = `${cssW}px`;
    canvas.style.height = `${cssW}px`;
    if (canvas.width !== Math.round(cssW * dpr)) { canvas.width = Math.round(cssW * dpr); canvas.height = Math.round(cssW * dpr); }
    B.size = canvas.width;
    const k = 1 / set.outer_radius_m;
    const toPath = (lines) => {
      const p = new Path2D();
      for (const it of lines) {
        if (it.c) { p.moveTo(k * (it.c[0] + it.c[2]), k * it.c[1]); p.arc(k * it.c[0], k * it.c[1], k * it.c[2], 0, 2 * Math.PI); }
        else if (it.p && it.p.length >= 4) {
          p.moveTo(k * it.p[0], k * it.p[1]);
          for (let i = 2; i + 1 < it.p.length; i += 2) p.lineTo(k * it.p[i], k * it.p[i + 1]);
        }
      }
      return p;
    };
    const disc = new Path2D();
    disc.arc(0, 0, 1, 0, 2 * Math.PI);
    const inert = new Path2D();
    if (set.inert_radius_m > 0) inert.arc(0, 0, k * set.inert_radius_m, 0, 2 * Math.PI);
    const tb = B.view.burn_time_s || 1;
    B.paths = { disc, inert, hasInert: set.inert_radius_m > 0, levels: set.levels.map((l) => toPath(l.lines)), dpr };
    const span = frontSpan();
    B.colors = { grain: tokenColor("--drw-grain"), line: tokenColor("--drw-grain-line"), port: tokenColor("--drw-port"), inert: tokenColor("--drw-inert"), back: tokenColor("--surface-1"), text: tokenColor("--text"), muted: tokenColor("--text-muted"),
      accent: tokenColor("--accent"), rule: tokenColor("--border-strong"), levels: set.levels.map((l) => cssColor(MAP, span[0] + (span[1] - span[0]) * Math.min(1, l.t_s / tb))) };
  }

  // ------------------------------------------------------------------ draw one frame (stored paths only)
  /** The section with its fronts up to `level` (and the next one coming, `part` of the way), radius r points about (cx, cy), lines u points wide; of the fronts behind it every `every`-th. */
  function section(g, cx, cy, r, u, level, part, turn = 0, every = 1) {
    const P = B.paths, n = Math.min(level, P.levels.length - 1);
    g.save();
    g.translate(cx, cy);
    g.rotate(turn);
    g.scale(r, -r);
    g.fillStyle = B.colors.grain;
    g.fill(P.disc);
    g.lineWidth = (1.5 * u) / r;
    g.strokeStyle = B.colors.line;
    g.stroke(P.disc);
    if (P.levels.length) { g.fillStyle = B.colors.port; g.fill(P.levels[0], "evenodd"); }                // the port as it was cast is open
    if (P.hasInert) { g.fillStyle = B.colors.inert; g.fill(P.inert); }
    g.lineWidth = (1.2 * u) / r;
    for (let i = 0; i < n; i += every) { g.strokeStyle = B.colors.levels[i]; g.stroke(P.levels[i]); }
    g.lineWidth = (3 * u) / r;
    if (part > 0 && n + 1 < P.levels.length) {
      g.globalAlpha = 1 - 0.6 * part; g.strokeStyle = B.colors.levels[n]; g.stroke(P.levels[n]);
      g.globalAlpha = part; g.strokeStyle = B.colors.levels[n + 1]; g.stroke(P.levels[n + 1]);
    } else { g.strokeStyle = B.colors.levels[n]; g.stroke(P.levels[n]); }
    g.restore();
  }
  function draw() {
    const set = B.view && B.view.sets[B.set], P = B.paths;
    if (!set || !P) return;
    const g = canvas.getContext("2d");
    g.clearRect(0, 0, B.size, B.size);
    section(g, 0.5 * B.size, 0.5 * B.size, 0.5 * B.size - 8 * P.dpr, P.dpr, B.level, B.part);
    const n = Math.min(B.level, P.levels.length - 1);
    B.frames++;
    if (n !== B.lastDrawn) { B.lastDrawn = n; showReadout(n); }
  }

  // ------------------------------------------------------------------ the video (RPT-03)
  const FONT = '"Inter", system-ui, sans-serif';
  /** One picture of the burn at `t` seconds: the section, the burning area over the web with a point on it, and the numbers. */
  function film(g, w, hh, t, { view, numbers }) {
    const set = B.view.sets[B.set], D = B.disp, wide = w > hh, u = Math.min(w, hh) / 720, tb = B.view.burn_time_s || 1, f = Math.min(1, Math.max(0, t / tb)), C = B.colors;
    place(t);
    const level = B.level, part = B.part, web = line(set.levels.map((l) => l.t_s), set.levels.map((l) => l.web_m), t);
    g.save();
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.fillStyle = C.back;
    g.fillRect(0, 0, w, hh);
    const e = f * f * (3 - 2 * f), near = view === "moving" ? 1 + 0.55 * e : 1, turn = view === "moving" ? -0.45 * e : 0;
    const side = wide ? hh : w, cx = wide ? hh / 2 : w / 2, cy = wide ? hh / 2 : 0.46 * w + 40 * u, r = 0.43 * side * near;
    g.save();                                                            // the push-in stays in its own part of the picture
    g.beginPath(); g.rect(wide ? 0 : 0, 0, wide ? hh : w, wide ? hh : 0.95 * w + 40 * u); g.clip();
    // a video keeps colour at half the sharpness of light and dark: thin lines side by side would turn grey, so its lines are stronger and no nearer than 13 points
    const last = set.levels[set.levels.length - 1], apart = (0.43 * side * last.web_m) / set.outer_radius_m / Math.max(1, set.levels.length - 1);
    section(g, cx, cy, r, 2.6 * u, level, part, turn, Math.max(1, Math.ceil((13 * u) / Math.max(apart, 1e-6))));
    g.restore();
    const x0 = wide ? hh + 34 * u : 44 * u, x1 = w - 44 * u, y0 = wide ? 96 * u : 0.95 * w + 110 * u, y1 = numbers ? hh - (wide ? 250 : 290) * u : hh - 80 * u;
    g.textBaseline = "alphabetic"; g.textAlign = "left"; g.fillStyle = C.text; g.font = `600 ${24 * u}px ${FONT}`;
    g.fillText(D.title, x0, y0 - 30 * u);
    const X = D.web, Y = D.area, top = 1.08 * Math.max(...Y), xe = X[X.length - 1] || 1, px = (v) => x0 + ((x1 - x0) * v) / xe, py = (v) => y1 - ((y1 - y0) * v) / top;
    g.strokeStyle = C.rule; g.lineWidth = 1.5 * u; g.beginPath(); g.moveTo(x0, y0); g.lineTo(x0, y1); g.lineTo(x1, y1); g.stroke();
    const at = line(B.view.plots.web_m, X, web), ya = line(X, Y, at);
    const curve = (to) => { g.beginPath(); X.forEach((v, k) => { if (v <= to) { if (k) g.lineTo(px(v), py(Y[k])); else g.moveTo(px(v), py(Y[k])); } }); if (to < xe) g.lineTo(px(to), py(line(X, Y, to))); g.stroke(); };
    g.lineJoin = "round"; g.strokeStyle = C.rule; g.lineWidth = 2.5 * u; curve(xe);
    g.strokeStyle = C.accent; g.lineWidth = 5 * u; curve(at);
    g.fillStyle = C.accent; g.beginPath(); g.arc(px(at), py(ya), 9 * u, 0, 2 * Math.PI); g.fill();
    g.font = `500 ${17 * u}px ${FONT}`; g.fillStyle = C.muted;
    g.fillText(`Burning area (${D.areaUnit}) against web burnt (${D.webUnit})`, x0, y1 + 30 * u);
    if (numbers) {
      const cells = [["TIME", t.toFixed(2), "s"], ["WEB BURNT", at.toFixed(xe < 1 ? 3 : 2), D.webUnit], ["BURNING AREA", ya.toFixed(top < 1 ? 4 : top < 100 ? 1 : 0), D.areaUnit], ["KN", line(X, B.view.plots.kn, at).toFixed(0), ""]], cw = (x1 - x0) / 2;
      cells.forEach(([lab, v, un], k) => {
        const x = x0 + (k % 2) * cw, y = y1 + (wide ? 74 : 90) * u + Math.floor(k / 2) * 84 * u;
        g.fillStyle = C.muted; g.font = `500 ${16 * u}px ${FONT}`; g.fillText(lab, x, y);
        g.fillStyle = C.text; g.font = `600 ${34 * u}px ${FONT}`; g.fillText(v, x, y + 40 * u);
        const vw = g.measureText(v).width; g.fillStyle = C.muted; g.font = `500 ${18 * u}px ${FONT}`; g.fillText(un, x + vw + 6 * u, y + 40 * u);
      });
    }
    g.restore();
  }
  function source() {
    if (!B.view || !B.view.sets.length || !B.disp) return null;
    const tb = B.view.burn_time_s || 1;
    return { what: "burn", name: "motor burn", views: { label: "Camera", options: [["fixed", "Fixed"], ["moving", "Moving in"]], value: "fixed" }, parts: null, numbers: true,
      film: () => ({ from: 0, to: tb, seconds: Math.max(4, Math.min(20, tb)) }), draw: (g, w, hh, s, p) => film(g, w, hh, s, p), begin() { player.pause(); }, end() { place(player.s); player.invalidate(); } };
  }

  // readout texts for every stored level, formatted once per set (nothing is requested while playing)
  async function formatLevels() {
    const set = B.view.sets[B.set];
    const key = `${B.set}|${set.levels.length}`;
    const texts = await Promise.all(set.levels.map(async (l, n) => {
      const [t, w] = await Promise.all([format({ value: l.t_s, kind: "time" }), format({ value: l.web_m, kind: "length" })]);
      return `t = ${t.text} · web burnt ${w.text} · front ${n + 1} of ${set.levels.length}`;
    }));
    B.texts = { key, texts };
    if (B.lastDrawn >= 0) showReadout(B.lastDrawn);
  }

  function showReadout(n) {
    const t = B.texts && B.texts.key === `${B.set}|${B.view.sets[B.set].levels.length}` ? B.texts.texts[n] : null;
    readout.textContent = t || "";
  }

  const stop = () => player.pause();

  // ------------------------------------------------------------------ legend, picker, plots
  async function renderLegend() {
    const tb = B.view.burn_time_s;
    const [a, b] = await Promise.all([format({ value: 0, kind: "time" }), format({ value: tb, kind: "time" })]);
    legend.replaceChildren(h("span.small.muted", "Time the front was reached"), h("span.mono.small", a.text), gradientCanvas(MAP, false, 200, 12, frontSpan()), h("span.mono.small", b.text));
  }

  function renderPicker() {
    const v = B.view;
    pickHost.replaceChildren();
    if (v.sets.length < 2) return;
    const owners = v.sets.map((s, k) => {
      const segs = v.segments.filter((g) => g.contour_set === k).map((g) => g.index + 1);
      return [String(k), `Segment${segs.length > 1 ? "s" : ""} ${segs.join(", ")}${s.propellant ? ` · ${s.propellant}` : ""}`];
    });
    pickHost.append(segmented({ label: "Segment shown", options: owners, value: String(B.set), small: true,
      onChange: (k) => { stop(); B.set = +k; B.level = 0; B.part = 0; B.lastDrawn = -1; player.s = 0; setupSet(); } }));
  }

  function destroyPlots() { for (const p of B.plots) { try { p.destroy(); } catch (_) { /* gone */ } } B.plots = []; }

  async function renderPlots() {
    const seq = ++B.seq;
    destroyPlots();
    const pl = B.view.plots;
    const W = await seriesInUnit([pl.web_m], "length");
    const A = await seriesInUnit([pl.burning_area_m2], "area");
    if (seq !== B.seq) return;
    B.disp = { title: B.title || "Motor burn", web: W.arrays[0], webUnit: W.unit, area: A.arrays[0], areaUnit: A.unit };
    const area = plot({ title: "Burning area", id: "solid-plot-area", x: { label: "Web burnt", unit: W.unit, values: W.arrays[0] }, y: { label: "Burning area", unit: A.unit },
      series: [{ label: "Burning area, all segments", values: A.arrays[0], role: "current" }], height: 200, syncKey: "solid-burnback", filename: "motor_burning_area.csv" });
    const kn = plot({ title: "Kn", id: "solid-plot-kn", x: { label: "Web burnt", unit: W.unit, values: W.arrays[0] }, y: { label: "Kn", unit: "" },
      series: [{ label: "Kn, burning area over throat area", values: pl.kn, role: "current" }], height: 200, syncKey: "solid-burnback", filename: "motor_kn.csv" });
    B.plots = [area, kn];
    plotsFig.body.replaceChildren(area, kn);
  }

  function setupSet() {
    const set = B.view.sets[B.set];
    player.setLength(set.levels[set.levels.length - 1].t_s);
    place(player.s);
    buildPaths();
    B.lastDrawn = -1;
    draw();
    const segs = B.view.segments.filter((g) => g.contour_set === B.set).map((g) => g.index + 1);
    formatLevels().catch(() => {});
    note.textContent = `${B.view.note} Segment${segs.length > 1 ? "s" : ""} ${segs.join(", ")}${set.propellant ? ` (${set.propellant})` : ""}: ${set.method}${set.map_size ? ` (${set.map_size} x ${set.map_size} map, ${set.backend})` : ""}.`;
  }

  function render() {
    const v = B.view;
    stop();
    bannerHost.replaceChildren();
    if (v.stale) bannerHost.append(banner("warning", "Inputs changed since these fronts were computed. They are dimmed until you simulate again."));
    if (!v.sets.length) {
      srcHost.replaceChildren();
      fronts.body.hidden = true;
      plotsFig.el.hidden = true;
      note.textContent = "";
      fronts.el.querySelector(".burnback-empty")?.remove();
      fronts.el.append(h("div.burnback-empty", emptyState({ iconName: "target", text: "The burning fronts appear here after you simulate the motor; the solver stores them with the result.",
        action: "Open Define", onAction: () => ctx.go("Define") })));
      return;
    }
    fronts.el.querySelector(".burnback-empty")?.remove();
    fronts.body.hidden = false;
    plotsFig.el.hidden = false;
    srcHost.replaceChildren(sourceRow("Thermo source", v.thermo_source, v.badge, null));
    B.set = Math.min(B.set, v.sets.length - 1);
    renderPicker();
    setupSet();
    renderLegend().catch(() => {});
    renderPlots().catch((e) => plotsFig.body.replaceChildren(banner("error", errText(e))));
  }

  const ro = new ResizeObserver(() => { if (B.view && B.view.sets.length && !sheet.hidden) { buildPaths(); B.lastDrawn = -1; draw(); } });
  ro.observe(fronts.body);
  onPrefs((pp, changed) => { if (changed.includes("theme") && B.view && B.view.sets.length) { buildPaths(); draw(); } });
  const restate = () => { renderPlots(); renderLegend(); formatLevels().catch(() => {}); B.lastDrawn = -1; draw(); };
  onUnits(() => { if (!B.view || !B.view.sets.length) return; if (sheet.hidden) B.redraw = true; else restate(); });

  return {
    dirty: true,
    async load() {
      B.view = await api.get("/v1/solid/burnback");
      B.redraw = false;
      render();
    },
    onShow() {
      if (!B.view || !B.view.sets.length) return;
      buildPaths();
      if (B.redraw) { B.redraw = false; restate(); }                                // the units changed while another tab was open
      B.lastDrawn = -1;
      draw();
    },
    onHide() { stop(); },
    get view() { return B.view; },
    player, video,
    /** e2e: play for `seconds` and count drawn frames (each frame redraws every stored front up to now). */
    measure(seconds = 3) {
      return new Promise((resolve) => {
        player.pause();
        player.seek(0);
        const f0 = B.frames, levels = new Set(), t0 = performance.now();
        const watch = () => {
          levels.add(B.level);
          if (performance.now() - t0 < seconds * 1000) requestAnimationFrame(watch);
          else {
            const dt = (performance.now() - t0) / 1000;
            player.pause();
            resolve({ fps: (B.frames - f0) / dt, seconds: dt, frames: B.frames - f0, distinct_levels: levels.size, levels_total: (B.view.sets[B.set] || { levels: [] }).levels.length });
          }
        };
        player.play();
        requestAnimationFrame(watch);
      });
    },
    frameHash() { return canvas.toDataURL().length + ":" + canvas.getContext("2d").getImageData(0, 0, B.size, B.size).data.reduce((a, v, i) => (i % 97 ? a : (a * 31 + v) >>> 0), 7); },
    setLevel(n) { stop(); player.seek(levelTime(n)); place(player.s); B.lastDrawn = -1; draw(); },
  };
}
