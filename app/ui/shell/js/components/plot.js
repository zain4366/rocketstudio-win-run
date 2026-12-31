// UX-C10 plot on uPlot (ADR-008, chosen by the A8 benchmark) and UX-C18 "View as table".
// Hover crosshair with every series' value (values formatted by the sidecar, UX-NF1), drag-zoom,
// wheel-zoom, Shift+drag pan, double-click or 0 to reset, legend click toggles a series, log/linear
// y, units on axes, event markers and target lines, plot menu: export PNG (300 dpi equivalent) and
// SVG (vector; report plots always vector, A14) and CSV, copy image (RPT-04), view as table, pin
// values. Plots with the same syncKey share hover and zoom (UX-X2). Keyboard: arrows move the
// cursor, +/- zoom, 0 resets, Enter pins. Baseline = grey dashed, current = accent solid (UI-04,
// UX-T4); other series use the colour-blind-safe palette with line styles (UX-A3).
import { h, icon, uid, cssVar, announce, debounce } from "../dom.js";
import { menu } from "./overlay.js";
import { modal } from "./modal.js";
import { dataTable } from "./table.js";
import { toast } from "./toast.js";
import { api } from "../api.js";
import { onPrefs, prefs } from "../prefs.js";
import { csvHead } from "../project.js";
import { contextMenu } from "./context_menu.js";

const UPLOT_JS = new URL("../../vendor/uplot/uPlot.iife.min.js", import.meta.url).href;
const UPLOT_CSS = new URL("../../vendor/uplot/uPlot.min.css", import.meta.url).href;
let loading = null;

export function loadUplot() {
  if (window.uPlot) return Promise.resolve(window.uPlot);
  if (!loading) {
    loading = new Promise((resolve, reject) => {
      const css = document.createElement("link");
      css.rel = "stylesheet";
      css.href = UPLOT_CSS;
      document.head.append(css);
      const s = document.createElement("script");
      s.src = UPLOT_JS;
      s.onload = () => resolve(window.uPlot);
      s.onerror = () => reject(new Error("uPlot failed to load"));
      document.head.append(s);
    });
  }
  return loading;
}

const DASHES = [[], [7, 4], [2, 3], [10, 3, 2, 3], [4, 4], [1, 3], [12, 4]];
const groups = new Map();      // syncKey -> Set of plot handles (linked zoom)
const EXPORT_DPI = 300;

export function niceTicks(min, max, n = 6) {
  if (!(max > min)) return [min];
  const span = max - min;
  const step0 = span / n;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-9; v += step) out.push(+v.toPrecision(12));
  return out;
}

const zoomNow = () => (parseFloat(cssVar("--zoom")) || 1) * (parseFloat(cssVar("--fs-k")) || 1);

/** Tick labels: plain numbers, scientific notation when the axis spans |x| > 1e6 or < 1e-3
 *  (PLAN 8.2), e.g. "8.0e6", so tick text stays short. */
function tickText(u, vals) {
  const m = Math.max(0, ...vals.map((v) => Math.abs(v || 0)));
  const sci = m >= 1e6 || (m > 0 && m < 1e-3);
  return vals.map((v) => {
    if (v === null || v === undefined) return "";
    if (v === 0) return "0";
    return sci ? v.toExponential(1).replace("e+", "e") : String(+v.toPrecision(6));
  });
}

/** "#RRGGBB" (or "rgb(r, g, b)") with an alpha, for area fills (UX-AE3). */
function withAlpha(c, a) {
  const t = String(c || "").trim();
  const m = /^#([0-9a-f]{6})$/i.exec(t);
  if (m) {
    const n = parseInt(m[1], 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
  }
  const r = /^rgb\((\d+),\s*(\d+),\s*(\d+)\)$/.exec(t);
  return r ? `rgba(${r[1]}, ${r[2]}, ${r[3]}, ${a})` : t;
}

function seriesStyle(s, k) {
  if (s.role === "baseline") return { stroke: cssVar("--baseline"), dash: [6, 4] };
  if (s.role === "current" || k === 0) return { stroke: cssVar("--accent"), dash: [] };
  return { stroke: cssVar(`--plot-${((k - 1) % 7) + 1}`), dash: DASHES[k % DASHES.length] };
}

/**
 * opts: {title, x: {label, unit, values}, y: {label, unit, log?}, series: [{label, values, role?, fill?}],
 *        height, syncKey, events: [{x, label, tone?, row?}], targets: [{y, label}], onHover(idx), id, filename}
 * T21a (UX-SM9): y.include (values that the linear y axis always holds, such as limits drawn as targets).
 * T30: x.int (counts: the marks of the x axis are whole numbers).
 * T22 (UX-SR1, UX-SR2): y.size (a fixed width of the y axis in px, so two plots one above the other share their x axis),
 * band: {series: [i, j], above, below} (shades the area between two series, by their index in `series`: the CSS variable `above` where
 * i lies above j, `below` where it lies under it) and onView({host, left, width, min, max}) (the plotting area inside host and the x range, in CSS px).
 */
export function plot(opts) {
  const id = opts.id || uid("plot");
  const host = h("div.plot-canvas", { tabindex: "0", role: "img",
    "aria-label": `${opts.title}: ${opts.series.map((s) => s.label).join(", ")} vs ${opts.x.label}. Use View as table for the values.` });
  const readout = h("div.plot-pins", { "aria-live": "polite" });
  const menuBtn = h("button.icon-btn", { type: "button", "aria-label": `${opts.title}: plot menu` }, icon("ellipsis"));
  const resetBtn = h("button.icon-btn", { type: "button", "aria-label": "Reset zoom" }, icon("rotate-ccw"));
  const el = h("figure.plot", { id, dataset: { component: "UX-C10" } },
    h("figcaption.plot-head", h("span.plot-title", opts.title), h("span.plot-tools", resetBtn, menuBtn)), host, readout);
  const state = { log: !!(opts.y && opts.y.log), u: null, labels: null, pins: [], xmin: null, xmax: null, destroyed: false };
  const handle = { el, state, opts };
  let xs = opts.x.values;
  state.xmin = xs[0];
  state.xmax = xs[xs.length - 1];

  // UX-NF1 strings for the hover read-out, formatted by the sidecar in the background
  const fmtCache = [];
  async function formatValues() {
    const all = [xs, ...opts.series.map((s) => s.values)];
    for (let si = 0; si < all.length; si++) {
      const arr = all[si];
      const out = new Array(arr.length);
      fmtCache[si] = out;
      for (let a = 0; a < arr.length; a += 4000) {
        const chunk = arr.slice(a, a + 4000);
        try {
          const res = await api.post("/v1/units/format", { items: chunk.map((v) => (Number.isFinite(v) ? { format: "number", value: v, sig: 4, ...(prefs.decimals >= 0 ? { decimals: prefs.decimals } : {}) } : { format: "number", value: 0 })) });
          res.items.forEach((r, k) => { out[a + k] = Number.isFinite(chunk[k]) ? r.text : "—"; });
        } catch (_) { return; }
        if (state.destroyed) return;
      }
    }
  }
  const fmtVal = (si, i, v) => (fmtCache[si] && fmtCache[si][i] !== undefined ? fmtCache[si][i] : v === null || v === undefined ? "—" : "…");

  function build(uPlot) {
    if (state.u) { state.u.destroy(); state.u = null; }
    const W = Math.max(200, host.clientWidth || 600);
    const H = opts.height || 260;
    const font = `${Math.round(11 * (parseFloat(cssVar("--zoom")) || 1) * (parseFloat(cssVar("--fs-k")) || 1))}px ${cssVar("--font-mono") || "monospace"}`;
    const axisColor = cssVar("--text-muted");
    // SET-02 (T25): the plot style of Settings, Appearance
    const look = prefs.plot_style || {}, thick = { thin: 0.6, normal: 1, thick: 1.6 }[look.lines] || 1;
    const ticks = { stroke: cssVar("--border"), width: 1 }, grid = { stroke: cssVar("--plot-grid"), width: 1, show: look.grid !== false };
    const include = (opts.y && opts.y.include) || [];
    const yLabel = opts.y ? `${opts.y.label}${opts.y.unit ? ` (${opts.y.unit})` : ""}` : "";
    const series = [{ label: `${opts.x.label}${opts.x.unit ? ` (${opts.x.unit})` : ""}`, value: (u, v, si, i) => fmtVal(0, i, v) }];
    opts.series.forEach((s, k) => {
      const st = seriesStyle(s, k);
      series.push({ label: s.label, stroke: st.stroke, dash: st.dash, width: thick * (s.role === "current" || k === 0 ? 2 : 1.5),
        fill: s.fill ? withAlpha(st.stroke, 0.32) : undefined,       // T12 (UX-AE3): stacked-area charts fill down to zero
        points: { show: !!look.points, size: 5, width: 1 }, value: (u, v, si, i) => fmtVal(si, i, v) });
    });
    const sync = opts.syncKey ? { key: opts.syncKey } : undefined;
    const uo = {
      width: W, height: H, series, legend: { live: true },
      scales: { x: { time: false }, y: state.log ? { distr: 3 } : include.length ? { auto: true, range: (u, lo, hi) => uPlot.rangeNum(Math.min(lo ?? include[0], ...include), Math.max(hi ?? include[0], ...include), 0.1, true) } : { auto: true } },
      axes: [
        { stroke: axisColor, grid, ticks, font, labelFont: font, label: series[0].label, labelSize: 18, values: tickText, ...(opts.x.int ? { incrs: [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000] } : {}) },
        { stroke: axisColor, grid, ticks, font, labelFont: font, label: yLabel, labelSize: 18, values: tickText,
          // wide enough for the longest tick label, so the axis title never overlaps the numbers: 15 px of tick and gap, 4 px before the title
          size: (u, vals) => (opts.y && opts.y.size) || Math.ceil(19 + 6.9 * zoomNow() * Math.max(3, ...(vals || []).map((v) => String(v).length))) },
      ],
      cursor: { sync, drag: { x: true, y: false, setScale: true }, focus: { prox: 16 } },
      hooks: {
        drawClear: [(u) => drawBand(u)],
        draw: [(u) => { drawMarkers(u); view(u); }],
        setCursor: [(u) => { if (opts.onHover && u.cursor.idx !== null && u.cursor.idx !== undefined) opts.onHover(u.cursor.idx); }],
        setScale: [(u, key) => { if (key === "x") linkZoom(u); }],
      },
    };
    state.u = new uPlot(uo, [xs, ...opts.series.map((s) => s.values)], host);
    if (state.zoom) state.u.setScale("x", state.zoom);
    bindInteractions(state.u);
  }

  function drawBand(u) {
    if (!opts.band) return;
    const { series: [ia, ib], above, below } = opts.band;
    const A = opts.series[ia].values, B = opts.series[ib].values, ctx = u.ctx;
    const X = (x) => u.valToPos(x, "x", true), Y = (y) => u.valToPos(y, "y", true);
    ctx.save();
    ctx.beginPath(); ctx.rect(u.bbox.left, u.bbox.top, u.bbox.width, u.bbox.height); ctx.clip();
    for (const [name, s] of [[above, 1], [below, -1]]) {
      ctx.fillStyle = withAlpha(cssVar(name), 0.22);
      ctx.beginPath();
      for (let i = 0; i + 1 < xs.length; i++) {
        const d0 = s * (A[i] - B[i]), d1 = s * (A[i + 1] - B[i + 1]);
        if (!Number.isFinite(d0) || !Number.isFinite(d1) || (d0 <= 0 && d1 <= 0)) continue;
        const f = d0 > 0 === d1 > 0 ? null : d0 / (d0 - d1);            // where the two lines cross inside this step
        const mid = f === null ? null : [xs[i] + f * (xs[i + 1] - xs[i]), A[i] + f * (A[i + 1] - A[i])];
        const pts = d0 > 0 && d1 > 0 ? [[xs[i], A[i]], [xs[i + 1], A[i + 1]], [xs[i + 1], B[i + 1]], [xs[i], B[i]]]
          : d0 > 0 ? [[xs[i], A[i]], mid, [xs[i], B[i]]] : [mid, [xs[i + 1], A[i + 1]], [xs[i + 1], B[i + 1]]];
        pts.forEach(([x, y], k) => (k ? ctx.lineTo(X(x), Y(y)) : ctx.moveTo(X(x), Y(y))));
        ctx.closePath();
      }
      ctx.fill();
    }
    ctx.restore();
  }

  function view(u) {
    if (!opts.onView) return;
    const r = window.devicePixelRatio || 1;
    opts.onView({ host, left: u.bbox.left / r, width: u.bbox.width / r, min: u.scales.x.min, max: u.scales.x.max });
  }

  function drawMarkers(u) {
    const ctx = u.ctx;
    const r = window.devicePixelRatio || 1;
    ctx.save();
    ctx.font = `${Math.round(11 * r)}px ${cssVar("--font-ui")}`;
    ctx.textAlign = "left";          // uPlot leaves its axis alignment ("right") on the context: labels would sit left of their lines
    ctx.textBaseline = "alphabetic";
    // Event labels are laid out in pixels (T15): each takes the first row where it does not overlap a label already
    // placed, flips to the left of its line at the right edge, and sits on a small plate so curves and ticks stay legible.
    const left = u.bbox.left, right = u.bbox.left + u.bbox.width, pad = 3 * r, lineH = 15 * r, maxRows = 4;
    const rowEnds = [];
    const evs = (opts.events || []).map((ev) => ({ ev, x: Math.round(u.valToPos(ev.x, "x", true)) }))
      .filter((e) => e.x >= left && e.x <= right).sort((a, b) => a.x - b.x);
    for (const { ev, x } of evs) {
      const tone = ev.tone === "warning" ? cssVar("--warning") : cssVar("--text-muted");      // T15 (FLT-15): warnings on plots
      ctx.strokeStyle = tone;
      ctx.setLineDash(ev.tone === "warning" ? [6 * r, 3 * r] : [3 * r, 3 * r]);
      ctx.beginPath(); ctx.moveTo(x, u.bbox.top); ctx.lineTo(x, u.bbox.top + u.bbox.height); ctx.stroke();
      const w = ctx.measureText(ev.label).width + 2 * pad;
      let lx = x + 4 * r;
      if (lx + w > right) lx = Math.max(left, x - 4 * r - w);
      let row = rowEnds.findIndex((end) => end + 4 * r <= lx);
      if (row < 0) row = rowEnds.length < maxRows ? rowEnds.length : rowEnds.indexOf(Math.min(...rowEnds));
      rowEnds[row] = lx + w;
      const ty = u.bbox.top + 4 * r + row * lineH;
      ctx.setLineDash([]);
      ctx.fillStyle = cssVar("--surface-1");
      ctx.globalAlpha = 0.85;
      ctx.fillRect(lx, ty, w, lineH - 2 * r);
      ctx.globalAlpha = 1;
      ctx.fillStyle = tone;
      ctx.fillText(ev.label, lx + pad, ty + 11 * r);
    }
    for (const t of opts.targets || []) {
      const y = Math.round(u.valToPos(t.y, "y", true));
      if (y < u.bbox.top || y > u.bbox.top + u.bbox.height) continue;
      ctx.strokeStyle = cssVar("--warning");
      ctx.setLineDash([8 * r, 4 * r]);
      ctx.beginPath(); ctx.moveTo(u.bbox.left, y); ctx.lineTo(u.bbox.left + u.bbox.width, y); ctx.stroke();
      ctx.fillStyle = cssVar("--warning");
      ctx.fillText(t.label, u.bbox.left + 6 * r, y - 4 * r);
    }
    ctx.restore();
  }

  let linking = false;
  function linkZoom(u) {
    state.zoom = { min: u.scales.x.min, max: u.scales.x.max };
    if (linking || !opts.syncKey) return;
    for (const other of groups.get(opts.syncKey) || []) {
      if (other === handle || !other.state.u) continue;
      other._linking(true);
      other.state.u.setScale("x", { min: state.zoom.min, max: state.zoom.max });
      other._linking(false);
    }
  }
  handle._linking = (v) => { linking = v; };

  function zoomBy(f, center) {
    const u = state.u;
    if (!u) return;
    const { min, max } = u.scales.x;
    const c = center ?? (min + max) / 2;
    u.setScale("x", { min: c - (c - min) * f, max: c + (max - c) * f });
  }
  function reset() { if (state.u) state.u.setScale("x", { min: state.xmin, max: state.xmax }); state.zoom = null; }
  handle.reset = reset;
  handle.zoomBy = zoomBy;

  function bindInteractions(u) {
    const over = u.over;
    over.addEventListener("wheel", (e) => {
      e.preventDefault();
      const c = u.posToVal(u.cursor.left ?? over.clientWidth / 2, "x");
      zoomBy(e.deltaY > 0 ? 1.25 : 0.8, c);
    }, { passive: false });
    over.addEventListener("mousedown", (e) => {
      if (!e.shiftKey) return;
      e.stopImmediatePropagation();
      e.preventDefault();
      const x0 = e.clientX, { min, max } = u.scales.x;
      const per = (max - min) / over.clientWidth;
      const move = (ev) => u.setScale("x", { min: min - (ev.clientX - x0) * per, max: max - (ev.clientX - x0) * per });
      const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", up);
    }, true);
    let down = null;
    over.addEventListener("mousedown", (e) => { down = [e.clientX, e.clientY]; });
    over.addEventListener("mouseup", (e) => {
      if (down && Math.abs(e.clientX - down[0]) < 3 && Math.abs(e.clientY - down[1]) < 3) pin();
      down = null;
    });
  }

  function pin() {
    const u = state.u;
    const i = u && u.cursor.idx;
    if (i === null || i === undefined) return;
    const vals = opts.series.map((s, k) => `${s.label} ${fmtVal(k + 1, i, s.values[i])}`);
    state.pins.push({ i, text: `${opts.x.label} ${fmtVal(0, i, xs[i])}: ${vals.join(" · ")}` });
    renderPins();
    announce(`Pinned ${state.pins[state.pins.length - 1].text}`);
  }
  function renderPins() {
    readout.replaceChildren(...state.pins.map((p, k) => h("div.pin", icon("pin"), h("span.mono", p.text),
      h("button.icon-btn", { type: "button", "aria-label": "Remove pin", onclick: () => { state.pins.splice(k, 1); renderPins(); } }, icon("x")))));
  }

  host.addEventListener("keydown", (e) => {
    const u = state.u;
    if (!u) return;
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      const n = xs.length;
      const cur = u.cursor.idx ?? 0;
      const step = e.shiftKey ? Math.max(1, Math.round(n / 50)) : Math.max(1, Math.round(n / 500));
      const i = Math.max(0, Math.min(n - 1, cur + (e.key === "ArrowRight" ? step : -step)));
      u.setCursor({ left: u.valToPos(xs[i], "x"), top: u.over.clientHeight / 2 });
      announce(`${opts.x.label} ${fmtVal(0, i, xs[i])}; ` + opts.series.map((s, k) => `${s.label} ${fmtVal(k + 1, i, s.values[i])}`).join("; "));
    } else if (e.key === "+" || e.key === "=") { e.preventDefault(); zoomBy(0.8); }
    else if (e.key === "-") { e.preventDefault(); zoomBy(1.25); }
    else if (e.key === "0") { e.preventDefault(); reset(); }
    else if (e.key === "Enter") { e.preventDefault(); pin(); }
  });

  // ------------------------------------------------------------------ export (A14, RPT-04)
  function render(kind, scale = 1) {
    const u = state.u;
    const W = 800, H = 420, L = 72, R = 16, T = 34, B = 48;
    const x0 = u ? u.scales.x.min : state.xmin, x1 = u ? u.scales.x.max : state.xmax;
    const visible = opts.series.map((s, k) => !u || u.series[k + 1].show);
    let y0 = Infinity, y1 = -Infinity;
    opts.series.forEach((s, k) => {
      if (!visible[k]) return;
      for (let i = 0; i < xs.length; i++) if (xs[i] >= x0 && xs[i] <= x1 && Number.isFinite(s.values[i])) { y0 = Math.min(y0, s.values[i]); y1 = Math.max(y1, s.values[i]); }
    });
    for (const y of (!state.log && opts.y && opts.y.include) || []) { y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
    if (!(y1 > y0)) { y0 -= 1; y1 += 1; }
    const pad = (y1 - y0) * 0.05; y0 -= pad; y1 += pad;
    const px = (x) => L + ((x - x0) / (x1 - x0)) * (W - L - R);
    const py = (y) => H - B - ((y - y0) / (y1 - y0)) * (H - T - B);
    const light = { text: "#0F172A", muted: "#475569", grid: "#E2E8F0", bg: "#FFFFFF" };   // exports use the print (light) colours
    const colors = ["#2563EB", "#0072B2", "#A86A00", "#00865F", "#D55E00", "#2C7DB5", "#B05A8C", "#857A00"];
    const styles = opts.series.map((s, k) => (s.role === "baseline" ? { c: "#64748B", d: [6, 4] } : { c: k === 0 || s.role === "current" ? colors[0] : colors[k % 8], d: DASHES[k % DASHES.length] }));
    const xt = niceTicks(x0, x1), yt = niceTicks(y0, y1);
    const step = Math.max(1, Math.floor(xs.length / 4000));
    if (kind === "svg") {
      const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
      const parts = [`<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family="Inter, Segoe UI, sans-serif" font-size="11">`,
        `<rect width="${W}" height="${H}" fill="${light.bg}"/>`, `<text x="${L}" y="20" font-size="13" font-weight="600" fill="${light.text}">${esc(opts.title)}</text>`];
      for (const t of xt) parts.push(`<line x1="${px(t)}" y1="${T}" x2="${px(t)}" y2="${H - B}" stroke="${light.grid}"/><text x="${px(t)}" y="${H - B + 14}" text-anchor="middle" fill="${light.muted}">${t}</text>`);
      for (const t of yt) parts.push(`<line x1="${L}" y1="${py(t)}" x2="${W - R}" y2="${py(t)}" stroke="${light.grid}"/><text x="${L - 6}" y="${py(t) + 4}" text-anchor="end" fill="${light.muted}">${t}</text>`);
      parts.push(`<text x="${(L + W - R) / 2}" y="${H - 10}" text-anchor="middle" fill="${light.text}">${esc(opts.x.label)}${opts.x.unit ? ` (${esc(opts.x.unit)})` : ""}</text>`);
      parts.push(`<text transform="translate(14 ${(T + H - B) / 2}) rotate(-90)" text-anchor="middle" fill="${light.text}">${esc(opts.y ? opts.y.label : "")}${opts.y && opts.y.unit ? ` (${esc(opts.y.unit)})` : ""}</text>`);
      opts.series.forEach((s, k) => {
        if (!visible[k]) return;
        const pts = [];
        for (let i = 0; i < xs.length; i += step) if (xs[i] >= x0 && xs[i] <= x1 && Number.isFinite(s.values[i])) pts.push(`${px(xs[i]).toFixed(2)},${py(s.values[i]).toFixed(2)}`);
        parts.push(`<polyline fill="none" stroke="${styles[k].c}" stroke-width="1.6" ${styles[k].d.length ? `stroke-dasharray="${styles[k].d.join(" ")}"` : ""} points="${pts.join(" ")}"/>`);
        parts.push(`<text x="${W - R - 4}" y="${T + 14 * (k + 1)}" text-anchor="end" fill="${styles[k].c}">${esc(s.label)}</text>`);
      });
      parts.push(`<rect x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="none" stroke="${light.muted}"/></svg>`);
      return parts.join("");
    }
    const c = document.createElement("canvas");
    c.width = Math.round(W * scale); c.height = Math.round(H * scale);
    const g = c.getContext("2d");
    g.scale(scale, scale);
    g.fillStyle = light.bg; g.fillRect(0, 0, W, H);
    g.font = "600 13px Inter, Segoe UI, sans-serif"; g.fillStyle = light.text; g.fillText(opts.title, L, 20);
    g.font = "11px Inter, Segoe UI, sans-serif";
    g.strokeStyle = light.grid; g.fillStyle = light.muted;
    g.textAlign = "center";
    for (const t of xt) { g.beginPath(); g.moveTo(px(t), T); g.lineTo(px(t), H - B); g.stroke(); g.fillText(String(t), px(t), H - B + 14); }
    g.textAlign = "right";
    for (const t of yt) { g.beginPath(); g.moveTo(L, py(t)); g.lineTo(W - R, py(t)); g.stroke(); g.fillText(String(t), L - 6, py(t) + 4); }
    g.textAlign = "center"; g.fillStyle = light.text;
    g.fillText(`${opts.x.label}${opts.x.unit ? ` (${opts.x.unit})` : ""}`, (L + W - R) / 2, H - 10);
    g.save(); g.translate(14, (T + H - B) / 2); g.rotate(-Math.PI / 2);
    g.fillText(`${opts.y ? opts.y.label : ""}${opts.y && opts.y.unit ? ` (${opts.y.unit})` : ""}`, 0, 0); g.restore();
    opts.series.forEach((s, k) => {
      if (!visible[k]) return;
      g.strokeStyle = styles[k].c; g.setLineDash(styles[k].d); g.lineWidth = 1.6; g.beginPath();
      let first = true;
      for (let i = 0; i < xs.length; i += step) {
        if (!(xs[i] >= x0 && xs[i] <= x1 && Number.isFinite(s.values[i]))) continue;
        if (first) { g.moveTo(px(xs[i]), py(s.values[i])); first = false; } else g.lineTo(px(xs[i]), py(s.values[i]));
      }
      g.stroke(); g.setLineDash([]);
      g.textAlign = "right"; g.fillStyle = styles[k].c; g.fillText(s.label, W - R - 4, T + 14 * (k + 1));
    });
    g.strokeStyle = light.muted; g.strokeRect(L, T, W - L - R, H - T - B);
    return c;
  }
  handle.renderSvg = () => render("svg");
  handle.renderPng = () => render("png", EXPORT_DPI / 96);

  const base = (opts.filename || opts.title).replace(/[^A-Za-z0-9 _-]+/g, "").trim().replace(/\s+/g, "_") || "plot";
  async function save(filename, payload) {
    try {
      const r = await api.post("/v1/export/save", { filename, ...payload });
      toast("success", "Exported", { message: r.path });
    } catch (e) { toast("error", "Export failed", e.info || { message: String(e) }); }
  }
  const pngBase64 = () => render("png", EXPORT_DPI / 96).toDataURL("image/png").split(",")[1];
  function csvText() {
    const head = [`${opts.x.label.replace(/\W+/g, "_")}_${(opts.x.unit || "").replace(/\W+/g, "")}`,
      ...opts.series.map((s) => `${s.label.replace(/\W+/g, "_")}_${((opts.y && opts.y.unit) || "").replace(/\W+/g, "")}`)].join(",");
    return csvHead() + [head, ...xs.map((x, i) => [x, ...opts.series.map((s) => s.values[i])].join(","))].join("\n") + "\n";
  }
  handle.csvText = csvText;
  function viewAsTable() {
    const cols = [{ key: "x", label: opts.x.label, unit: opts.x.unit, numeric: true },
      ...opts.series.map((s, k) => ({ key: `s${k}`, label: s.label, unit: opts.y && opts.y.unit, numeric: true }))];
    const rows = xs.map((x, i) => Object.fromEntries([["x", x], ...opts.series.map((s, k) => [`s${k}`, s.values[i]])]));
    modal({ title: `${opts.title}: data`, wide: true, label: `${opts.title} as a table`,
      body: dataTable({ columns: cols, rows, label: `${opts.title} data`, height: 380, filename: `${base}.csv` }),
      actions: [{ label: "Close", primary: true }] });
  }
  handle.viewAsTable = viewAsTable;
  const menuItems = () => [
    { label: "View as table", onSelect: viewAsTable },
    "-",
    { label: "Export PNG (300 dpi)", onSelect: () => save(`${base}.png`, { base64: pngBase64() }) },
    { label: "Export SVG (vector)", onSelect: () => save(`${base}.svg`, { text: render("svg") }) },
    { label: "Export CSV", onSelect: () => save(`${base}.csv`, { text: csvText() }) },
    { label: "Copy image", onSelect: async () => {
      try {
        const blob = await new Promise((r) => render("png", EXPORT_DPI / 96).toBlob(r, "image/png"));
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        toast("success", "Plot copied as an image");
      } catch (e) { toast("error", "Copy failed", { message: String(e.message || e), fix: "Use Export PNG instead" }); }
    } },
    "-",
    { label: state.log ? "Linear y axis" : "Log y axis", onSelect: () => { state.log = !state.log; loadUplot().then(build); } },
    { label: "Pin values at cursor", onSelect: pin },
    { label: "Reset zoom", onSelect: reset },
  ];
  menuBtn.addEventListener("click", () => menu(menuBtn, menuItems(), { label: `${opts.title} plot menu` }));
  contextMenu(el, menuItems, `${opts.title} plot menu`);
  resetBtn.addEventListener("click", reset);

  if (opts.syncKey) {
    if (!groups.has(opts.syncKey)) groups.set(opts.syncKey, new Set());
    groups.get(opts.syncKey).add(handle);
  }
  // A page coming back into view reports its old width: uPlot's setSize redraws even then, and the canvas still holds its
  // picture while hidden, so only a real width change resizes (T18 run 2: redraws on every page switch, UX-PF1)
  const ro = new ResizeObserver(() => {
    const w = host.clientWidth;
    if (state.u && w && w !== state.u.width) state.u.setSize({ width: w, height: opts.height || 260 });
  });
  const offPrefs = onPrefs((p, changed) => { if (changed.some((k) => ["theme", "accent", "zoom", "font_size", "plot_style"].includes(k))) loadUplot().then(build); if (changed.includes("decimals")) formatValues(); });
  el.ready = loadUplot().then((uPlot) => {
    requestAnimationFrame(() => { if (state.destroyed) return; build(uPlot); ro.observe(host); });
    formatValues();
  }).catch((e) => { host.replaceChildren(h("p.muted", `Plot unavailable: ${e.message}`)); });
  el.handle = handle;
  /** T28: other values in the same plot, for a run that goes on: the x values and one array per series. */
  const formatLater = debounce(() => { if (!state.destroyed) formatValues(); }, 700);
  el.setValues = (x, values) => {
    xs = opts.x.values = x;
    opts.series.forEach((s, k) => { s.values = values[k]; });
    state.xmin = x[0]; state.xmax = x[x.length - 1];
    fmtCache.length = 0;
    if (state.u) state.u.setData([xs, ...values], !state.zoom || state.zoom.min <= x[0]);
    formatLater();
  };
  el.destroy = () => {
    if (state.destroyed) return;
    state.destroyed = true;
    ro.disconnect(); offPrefs();
    if (opts.syncKey) groups.get(opts.syncKey).delete(handle);
    if (state.u) state.u.destroy();
  };
  return el;
}

/** Close the plots inside `host` before its content is replaced: a plot that is only taken off the page stays in its sync group and keeps
 *  listening, and every redraw gets slower (T21 found it on Convergence). */
export function closePlots(host) { for (const p of host.querySelectorAll('[data-component="UX-C10"]')) if (p.destroy) p.destroy(); }
