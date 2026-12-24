// Solid Motor, Burnback tab (UX-SM4): the burning fronts the solver stored with the result
// (GET /v1/solid/burnback: values.geometry.contours, 512 x 512 map and 500 web steps for
// fast-marching shapes, exact circles for closed forms), coloured by the time each was reached,
// with a slider and Play. The animation only redraws stored paths: no request and no fast
// marching per frame. Burning area and Kn against web from the same result.
import { h, icon } from "../dom.js";
import { plot } from "../components/plot.js";
import { emptyState } from "../components/feedback.js";
import { banner } from "../components/toast.js";
import { segmented } from "../components/inputs.js";
import { gradientCanvas, cssColor } from "../components/colormap.js";
import { api } from "../api.js";
import { format, onUnits } from "../format.js";
import { onPrefs } from "../prefs.js";
import { tokenColor } from "./drawing.js";
import { figureFrame, sourceRow, seriesInUnit, errText } from "./sheet.js";

const MAP = "viridis";
const PLAY_SECONDS = 4.0;

export function burnbackTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Burnback;
  const B = { view: null, set: 0, level: 0, playing: false, raf: 0, paths: null, colors: null, size: 0, plots: [], frames: 0, seq: 0, lastDrawn: -1 };

  const bannerHost = h("div.sheet-banner");
  const srcHost = h("div.source-host");
  const canvas = h("canvas.burnback-canvas", { id: "solid-burnback-canvas", role: "img", "aria-label": "Burning fronts of the selected segment, coloured by time" });
  const slider = h("input.burnback-slider", { type: "range", min: "0", max: "0", step: "1", value: "0", id: "solid-burnback-slider", "aria-label": "Burn time shown" });
  const playBtn = h("button.btn.small", { type: "button", id: "solid-burnback-play", "aria-pressed": "false" }, icon("play"), "Play");
  const readout = h("div.burnback-readout.mono", { "aria-live": "off" });
  const legend = h("div.burnback-legend");
  const pickHost = h("div.burnback-pick");
  const fronts = figureFrame("Burning fronts", h("span.figure-tools", pickHost), "solid-burnback-figure");
  const plotsFig = figureFrame("Burning area and Kn against web burnt", null, "solid-burnback-plots");
  const note = h("p.small.muted");
  sheet.append(bannerHost, srcHost, fronts.el, plotsFig.el, note);
  fronts.body.append(h("div.burnback-stage", canvas), h("div.burnback-controls", playBtn, slider, readout), legend);

  slider.addEventListener("input", () => { stop(); B.level = +slider.value; draw(); });
  playBtn.addEventListener("click", () => (B.playing ? stop() : play()));

  // ------------------------------------------------------------------ geometry -> Path2D (once per resize)
  function buildPaths() {
    const set = B.view && B.view.sets[B.set];
    if (!set) { B.paths = null; return; }
    const dpr = window.devicePixelRatio || 1;
    const cssW = Math.max(240, Math.min(fronts.body.clientWidth - 24, 440));
    canvas.style.width = `${cssW}px`;
    canvas.style.height = `${cssW}px`;
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssW * dpr);
    B.size = canvas.width;
    const R = set.outer_radius_m;
    const k = (0.5 * B.size - 8 * dpr) / R;
    const cx = 0.5 * B.size, cy = 0.5 * B.size;
    const toPath = (lines) => {
      const p = new Path2D();
      for (const it of lines) {
        if (it.c) { p.moveTo(cx + k * (it.c[0] + it.c[2]), cy - k * it.c[1]); p.arc(cx + k * it.c[0], cy - k * it.c[1], k * it.c[2], 0, 2 * Math.PI); }
        else if (it.p && it.p.length >= 4) {
          p.moveTo(cx + k * it.p[0], cy - k * it.p[1]);
          for (let i = 2; i + 1 < it.p.length; i += 2) p.lineTo(cx + k * it.p[i], cy - k * it.p[i + 1]);
        }
      }
      return p;
    };
    const disc = new Path2D();
    disc.arc(cx, cy, k * R, 0, 2 * Math.PI);
    const inert = new Path2D();
    if (set.inert_radius_m > 0) inert.arc(cx, cy, k * set.inert_radius_m, 0, 2 * Math.PI);
    const tb = B.view.burn_time_s || 1;
    B.paths = { disc, inert, hasInert: set.inert_radius_m > 0, levels: set.levels.map((l) => toPath(l.lines)), dpr };
    B.colors = { grain: tokenColor("--drw-grain"), line: tokenColor("--drw-grain-line"), port: tokenColor("--drw-port"), inert: tokenColor("--drw-inert"),
      levels: set.levels.map((l) => cssColor(MAP, Math.min(1, l.t_s / tb))) };
  }

  // ------------------------------------------------------------------ draw one frame (stored paths only)
  function draw() {
    const set = B.view && B.view.sets[B.set];
    const P = B.paths;
    if (!set || !P) return;
    const g = canvas.getContext("2d");
    g.clearRect(0, 0, B.size, B.size);
    g.fillStyle = B.colors.grain;
    g.fill(P.disc);
    g.lineWidth = 1.5 * P.dpr;
    g.strokeStyle = B.colors.line;
    g.stroke(P.disc);
    if (P.hasInert) { g.fillStyle = B.colors.inert; g.fill(P.inert); }
    const n = Math.min(B.level, P.levels.length - 1);
    g.lineWidth = 1.2 * P.dpr;
    for (let i = 0; i < n; i++) { g.strokeStyle = B.colors.levels[i]; g.stroke(P.levels[i]); }
    g.lineWidth = 3 * P.dpr;
    g.strokeStyle = B.colors.levels[n];
    g.stroke(P.levels[n]);
    B.frames++;
    if (n !== B.lastDrawn) { B.lastDrawn = n; slider.value = String(n); showReadout(n); }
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

  function play() {
    const set = B.view && B.view.sets[B.set];
    if (!set) return;
    B.playing = true;
    playBtn.setAttribute("aria-pressed", "true");
    playBtn.replaceChildren(icon("square"), "Pause");
    const nLev = set.levels.length;
    const t0 = performance.now() - (B.level / Math.max(1, nLev - 1)) * PLAY_SECONDS * 1000;
    const step = (now) => {
      if (!B.playing) return;
      const f = ((now - t0) / (PLAY_SECONDS * 1000)) % 1;
      B.level = Math.round(f * (nLev - 1));
      draw();
      B.raf = requestAnimationFrame(step);
    };
    B.raf = requestAnimationFrame(step);
  }

  function stop() {
    if (!B.playing) return;
    B.playing = false;
    cancelAnimationFrame(B.raf);
    playBtn.setAttribute("aria-pressed", "false");
    playBtn.replaceChildren(icon("play"), "Play");
  }

  // ------------------------------------------------------------------ legend, picker, plots
  async function renderLegend() {
    const tb = B.view.burn_time_s;
    const [a, b] = await Promise.all([format({ value: 0, kind: "time" }), format({ value: tb, kind: "time" })]);
    legend.replaceChildren(h("span.small.muted", "Time the front was reached"), h("span.mono.small", a.text), gradientCanvas(MAP, false, 200, 12), h("span.mono.small", b.text));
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
      onChange: (k) => { stop(); B.set = +k; B.level = 0; B.lastDrawn = -1; setupSet(); } }));
  }

  function destroyPlots() { for (const p of B.plots) { try { p.destroy(); } catch (_) { /* gone */ } } B.plots = []; }

  async function renderPlots() {
    const seq = ++B.seq;
    destroyPlots();
    const pl = B.view.plots;
    const W = await seriesInUnit([pl.web_m], "length");
    const A = await seriesInUnit([pl.burning_area_m2], "area");
    if (seq !== B.seq) return;
    const area = plot({ title: "Burning area", id: "solid-plot-area", x: { label: "Web burnt", unit: W.unit, values: W.arrays[0] }, y: { label: "Burning area", unit: A.unit },
      series: [{ label: "Burning area, all segments", values: A.arrays[0], role: "current" }], height: 200, syncKey: "solid-burnback", filename: "motor_burning_area.csv" });
    const kn = plot({ title: "Kn", id: "solid-plot-kn", x: { label: "Web burnt", unit: W.unit, values: W.arrays[0] }, y: { label: "Kn", unit: "" },
      series: [{ label: "Kn, burning area over throat area", values: pl.kn, role: "current" }], height: 200, syncKey: "solid-burnback", filename: "motor_kn.csv" });
    B.plots = [area, kn];
    plotsFig.body.replaceChildren(area, kn);
  }

  function setupSet() {
    const set = B.view.sets[B.set];
    slider.max = String(set.levels.length - 1);
    B.level = Math.min(B.level, set.levels.length - 1);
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
    /** e2e: play for `seconds` and count drawn frames (each frame redraws every stored front up to now). */
    measure(seconds = 3) {
      return new Promise((resolve) => {
        stop();
        B.level = 0;
        const f0 = B.frames, levels = new Set(), t0 = performance.now();
        const watch = () => {
          levels.add(B.level);
          if (performance.now() - t0 < seconds * 1000) requestAnimationFrame(watch);
          else {
            const dt = (performance.now() - t0) / 1000;
            stop();
            resolve({ fps: (B.frames - f0) / dt, seconds: dt, frames: B.frames - f0, distinct_levels: levels.size, levels_total: (B.view.sets[B.set] || { levels: [] }).levels.length });
          }
        };
        play();
        requestAnimationFrame(watch);
      });
    },
    frameHash() { return canvas.toDataURL().length + ":" + canvas.getContext("2d").getImageData(0, 0, B.size, B.size).data.reduce((a, v, i) => (i % 97 ? a : (a * 31 + v) >>> 0), 7); },
    setLevel(n) { stop(); B.level = n; B.lastDrawn = -1; draw(); },
  };
}
