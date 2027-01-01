// The Explorer's Correlogram tab (T31; UX-EX2; EXP-02): up to six numbers of the runs against each other: under the diagonal every pair as points, on it how often each value occurs, above it how closely
// the two go together (Pearson's r). A click on a point opens that run in the inspector, where its design can be restored; a drag around points marks the same runs in every panel.
// The numbers, their units and r come from the sidecar (/v1/explorer/axes, /matrix); the page places them.
import { cssVar, debounce, h, icon } from "../dom.js";
import { card } from "../components/card.js";
import { combobox } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { niceTicks } from "../components/plot.js";
import { cssColor, gradientCanvas } from "../components/colormap.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { fmt, onUnits } from "../format.js";
import { onPrefs } from "../prefs.js";
import { errText, seriesInUnit } from "./sheet.js";
import { put } from "./explorer_runs.js";
import { kindOf } from "./optimize_common.js";

const MOST = 6, NEAR = 9, PLOTS = 7;
const short = (v) => { const a = Math.abs(v); return v === 0 ? "0" : a >= 1e5 || a < 1e-3 ? v.toExponential(1).replace("e+", "e") : String(+v.toPrecision(4)); };

export function matrixTab({ sheet, side, filter, inspector, go, tagRuns }) {
  const S = { axes: null, cols: null, own: false, data: null, shown: [], colour: "module", seq: 0, brush: null, picked: null, at: null, panel: null };
  const count = h("p.ex-count", { id: "cg-count", "aria-live": "polite" });
  const tools = h("div.btn-row.ex-tools", { id: "cg-tools" });
  const base = h("canvas.cg-canvas"), top = h("canvas.cg-canvas.cg-top", { id: "cg-canvas", tabindex: "0", role: "application", "aria-label": "Correlogram", "aria-describedby": "cg-keys" });
  const tip = h("div.cg-tip", { id: "cg-tip", hidden: true });
  const box = h("div.cg-box", { id: "cg-box" }, base, top, tip);
  const legend = h("div.cg-legend", { id: "cg-legend" });
  const state = h("div", { id: "cg-state" });
  const say = h("p.small.muted", { id: "cg-say", "aria-live": "polite" });
  const keys = h("p.small.muted", { id: "cg-keys" }, "Click a point to open its run. Drag around points to mark them everywhere. With the keyboard: arrows go from run to run and from panel to panel, Enter opens the run, Escape lets go.");
  sheet.append(h("div.ex-bar", count, tools), state, h("div", { id: "cg-body" }, legend, box, say, keys));
  const chosen = h("div.cg-chosen", { id: "cg-chosen" }), adder = h("div", { id: "cg-adder" });
  const colourSel = h("select.text-field", { id: "cg-colour", "aria-label": "Colour the points by" });
  colourSel.addEventListener("change", () => { S.colour = colourSel.value; load({ axes: false }); });
  side.append(card({ title: "Numbers", collapsible: false, body: [chosen, adder] }), card({ title: "Colour", collapsible: false, body: [h("div.field", h("label.field-label", { for: "cg-colour" }, "Colour the points by"), colourSel)] }));

  const unavailable = (el) => { put(state, el); document.getElementById("cg-body").hidden = !!el; };
  async function load({ axes = true } = {}) {
    const k = ++S.seq;
    try {
      if (axes || !S.axes) {
        const a = await api.get(`/v1/explorer/axes?${new URLSearchParams(filter.given())}`);
        if (k !== S.seq) return;
        S.axes = a;
        const have = new Set(a.columns.map((c) => c.column));
        S.cols = S.own ? S.cols.filter((c) => have.has(c)) : [];                                   // until someone chooses numbers, those that vary most between the runs on show
        if (!S.cols.length) { S.cols = a.suggested.slice(); S.own = false; }
        if (S.colour !== "module" && S.colour !== "none" && !have.has(S.colour)) S.colour = "module";
      }
      picks();
      if (!S.cols.length) {
        S.data = null;
        put(count); put(tools);
        const e = S.axes.runs ? emptyState({ iconName: "search", text: "Nothing varies between these runs yet.", action: "Clear the filter", onAction: () => filter.set({ q: "", module: "", status: "", project: "", tag: "" }) })
          : emptyState({ iconName: "chart-line", text: "No runs to compare yet. Run a few flights with different designs, then see what goes with what.", action: "Run a flight", onAction: () => go("flight") });
        e.id = "cg-empty";
        unavailable(e);
        return;
      }
      const extra = S.colour !== "module" && S.colour !== "none" && !S.cols.includes(S.colour) ? [S.colour] : [];
      const m = await api.post("/v1/explorer/matrix", { filter: filter.given(), columns: S.cols.length < MOST || !extra.length ? [...S.cols, ...extra].slice(0, MOST) : S.cols });
      const own = extra.length && S.cols.length === MOST ? (await api.post("/v1/explorer/matrix", { filter: filter.given(), columns: extra })) : null;
      const all = own ? [...m.columns, ...own.columns] : m.columns;
      const inU = await Promise.all(all.map(async (c) => (c.kind ? seriesInUnit([c.values.map((v) => kindOf(v, c.kind)[0])], kindOf(1, c.kind)[1]) : { arrays: [c.values], unit: "" })));
      if (k !== S.seq) return;
      const cols = all.map((c, i) => ({ ...c, si: c.values, values: inU[i].arrays[0], unit: inU[i].unit }));
      S.data = { runs: m.runs, modules: m.modules, cols: cols.filter((c) => S.cols.includes(c.column)), colour: cols.find((c) => c.column === S.colour) || null, pairs: m.pairs };
      S.picked = null; S.at = null; S.brush = null;
      unavailable(null);
      drawTools();
      draw();
      if (S.axes.unread) setTimeout(() => { if (k === S.seq && !sheet.hidden) load(); }, 60);
    } catch (e) {
      if (k !== S.seq) return;
      S.data = null;
      put(count); put(tools);
      unavailable(banner("error", errText(e)));
    }
  }

  function picks() {
    const by = new Map(S.axes.columns.map((c) => [c.column, c]));
    put(chosen, S.cols.map((c, i) => h("div.cg-pick", { dataset: { column: c } }, h("span", (by.get(c) || {}).label || c),
      h("button.icon-btn", { type: "button", "aria-label": `Move ${(by.get(c) || {}).label || c} up`, disabled: i === 0 || null, onclick: () => { S.own = true; S.cols.splice(i - 1, 0, S.cols.splice(i, 1)[0]); load({ axes: false }); } }, icon("arrow-up")),
      h("button.icon-btn", { type: "button", "aria-label": `Leave out ${(by.get(c) || {}).label || c}`, disabled: S.cols.length === 1 || null, onclick: () => { S.own = true; S.cols.splice(i, 1); load({ axes: false }); } }, icon("x")))));
    const rest = S.axes.columns.filter((c) => !S.cols.includes(c.column));
    put(adder, S.cols.length < MOST ? combobox({ label: "Add a number", id: "cg-add", placeholder: "Apogee, fin span, …", items: rest.map((c) => ({ value: c.column, label: c.label, hint: c.differs ? c.group.toLowerCase() : "never varies" })),
      onChange: (v) => { S.own = true; S.cols.push(v); load({ axes: false }); } }) : h("p.small.muted", `${MOST} numbers at most. Leave one out to add another.`));
    put(colourSel, h("option", { value: "module" }, "Type of run"), h("option", { value: "none" }, "One colour"),
      h("optgroup", { label: "A number" }, S.axes.columns.filter((c) => c.differs || c.column === S.colour).map((c) => h("option", { value: c.column }, c.label))));
    colourSel.value = S.colour;
  }

  // ------------------------------------------------------------------ the picture
  const Z = () => parseFloat(cssVar("--zoom")) || 1;
  function geometry() {
    const n = S.data.cols.length, k = Z(), W = Math.max(320, box.clientWidth), L = 62 * k, B = 40 * k, gap = 8 * k;
    const w = (W - L - gap * (n - 1) - 2) / n, hh = n === 1 ? Math.min(300 * k, w * 0.5) : Math.max(84 * k, Math.min(w * 0.72, 230 * k));
    return { n, k, W, L, B, gap, w, h: hh, H: hh * n + gap * (n - 1) + B + 2, x: (i) => L + i * (w + gap), y: (j) => 1 + j * (hh + gap) };
  }
  function limits(v) {
    let lo = Infinity, hi = -Infinity;
    for (const x of v) if (Number.isFinite(x)) { if (x < lo) lo = x; if (x > hi) hi = x; }
    if (lo === Infinity) return [0, 1];
    const pad = hi > lo ? 0.06 * (hi - lo) : Math.abs(hi) * 0.05 || 1;
    return [lo - pad, hi + pad];
  }
  const kinds = () => { const n = new Map(); for (const m of S.data.modules) n.set(m, (n.get(m) || 0) + 1); return [...n].sort((a, b) => b[1] - a[1]).map(([m]) => m); };
  function colours() {
    const d = S.data;
    if (S.colour === "none") return { of: () => cssVar("--plot-1") };
    if (S.colour === "module") { const order = kinds(), at = new Map(order.map((m, i) => [m, cssVar(`--plot-${(i % PLOTS) + 1}`)])); return { of: (i) => at.get(d.modules[i]), order, at }; }
    const v = d.colour.values;
    let lo = Infinity, hi = -Infinity;
    for (const x of v) if (Number.isFinite(x)) { lo = Math.min(lo, x); hi = Math.max(hi, x); }
    const none = cssVar("--text-muted"), bins = Array.from({ length: 64 }, (_, i) => cssColor("viridis", i / 63));
    return { of: (i) => (Number.isFinite(v[i]) ? bins[Math.round(63 * (hi > lo ? (v[i] - lo) / (hi - lo) : 0.5))] : none), lo, hi };
  }

  function draw() {
    if (!S.data || sheet.hidden || !box.clientWidth) return;
    const d = S.data, g = geometry(), dpr = window.devicePixelRatio || 1;
    S.g = g;
    for (const c of [base, top]) { c.width = Math.round(g.W * dpr); c.height = Math.round(g.H * dpr); c.style.height = `${g.H}px`; }
    box.style.height = `${g.H}px`;
    const ctx = base.getContext("2d"), font = cssVar("--font-ui") || "sans-serif", mono = cssVar("--font-mono") || "monospace";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const text = cssVar("--text"), muted = cssVar("--text-muted"), line = cssVar("--border"), panel = cssVar("--surface-1");
    const col = colours(), lim = d.cols.map((c) => limits(c.values));
    S.lim = lim;
    S.colours = col;
    S.points = new Map();
    const dim = S.picked;
    /** A long name keeps its end: "Rocket › Fins › span" becomes "Fins › span", then "span". */
    const fit = (s, w) => { while (ctx.measureText(s).width > w && s.includes(" › ")) s = s.slice(s.indexOf(" › ") + 3); if (ctx.measureText(s).width <= w) return s; let t = s; while (t.length > 3 && ctx.measureText(`${t}…`).width > w) t = t.slice(0, -1); return `${t}…`; };
    for (let j = 0; j < g.n; j++) {
      for (let i = 0; i < g.n; i++) {
        const x = g.x(i), y = g.y(j);
        if (i > j) {                                                                  // how closely the two go together
          const p = d.pairs.find((q) => q.a === j && q.b === i) || {};
          ctx.textAlign = "center";
          if (p.r !== null && p.r !== undefined) {
            ctx.fillStyle = cssVar(p.r < 0 ? "--plot-2" : "--plot-1");
            ctx.globalAlpha = 0.06 + 0.2 * Math.abs(p.r);
            ctx.fillRect(x, y, g.w, g.h);
            ctx.globalAlpha = 1;
          } else { ctx.fillStyle = panel; ctx.fillRect(x, y, g.w, g.h); }
          ctx.fillStyle = text;
          ctx.font = `600 ${16 * g.k}px ${mono}`;
          ctx.fillText(p.r === null || p.r === undefined ? "–" : `${p.r < 0 ? "−" : ""}${Math.abs(p.r).toFixed(2)}`, x + g.w / 2, y + g.h / 2 + 2 * g.k);
          ctx.font = `${11 * g.k}px ${font}`;
          ctx.fillStyle = muted;
          ctx.fillText(`${p.runs || 0} runs`, x + g.w / 2, y + g.h / 2 + 18 * g.k);
          continue;
        }
        ctx.fillStyle = panel;
        ctx.fillRect(x, y, g.w, g.h);
        ctx.strokeStyle = line; ctx.lineWidth = 1;
        const [x0, x1] = lim[i], px = (v) => x + ((v - x0) / (x1 - x0)) * g.w;
        const xt = niceTicks(x0, x1, Math.max(2, Math.floor(g.w / (74 * g.k)))).filter((v) => v > x0 && v < x1);
        ctx.beginPath();
        for (const v of xt) { ctx.moveTo(px(v), y); ctx.lineTo(px(v), y + g.h); }
        if (i === j) {
          ctx.stroke();
          histogram(ctx, d.cols[i].values, x0, x1, x, y, g, dim);
          ctx.fillStyle = text; ctx.textAlign = "left"; ctx.font = `600 ${12 * g.k}px ${font}`;
          ctx.fillText(fit(d.cols[i].label, g.w - 12 * g.k), x + 6 * g.k, y + 16 * g.k);
        } else {
          const [y0, y1] = lim[j], py = (v) => y + g.h - ((v - y0) / (y1 - y0)) * g.h;
          const yt = niceTicks(y0, y1, Math.max(2, Math.floor(g.h / (38 * g.k)))).filter((v) => v > y0 && v < y1);
          for (const v of yt) { ctx.moveTo(x, py(v)); ctx.lineTo(x + g.w, py(v)); }
          ctx.stroke();
          const a = d.cols[i].values, b = d.cols[j].values, pts = [], r = (d.runs.length > 800 ? 2 : 3) * g.k;
          const by = new Map();
          for (let q = 0; q < a.length; q++) {
            if (!Number.isFinite(a[q]) || !Number.isFinite(b[q])) continue;
            const X = px(a[q]), Y = py(b[q]);
            pts.push([X, Y, q]);
            const c = dim && !dim.has(q) ? "" : col.of(q);
            if (!by.has(c)) by.set(c, []);
            by.get(c).push([X, Y]);
          }
          S.points.set(`${i},${j}`, pts);
          for (const [c, list] of [...by].sort((u, v) => (u[0] === "" ? -1 : v[0] === "" ? 1 : 0))) {
            ctx.fillStyle = c || line;
            ctx.globalAlpha = c ? 0.85 : 1;
            ctx.beginPath();
            for (const [X, Y] of list) { ctx.moveTo(X + r, Y); ctx.arc(X, Y, r, 0, 2 * Math.PI); }
            ctx.fill();
          }
          ctx.globalAlpha = 1;
          if (i === 0) {
            ctx.font = `${11 * g.k}px ${mono}`; ctx.fillStyle = muted; ctx.textAlign = "right";
            for (const v of yt) if (py(v) > y + 6 * g.k && py(v) < y + g.h - 3 * g.k) ctx.fillText(short(v), x - 5 * g.k, py(v) + 4 * g.k);
            ctx.save(); ctx.translate(11 * g.k, y + g.h / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = "center"; ctx.font = `${11 * g.k}px ${font}`; ctx.fillStyle = text;
            ctx.fillText(fit(axisName(d.cols[j]), g.h), 0, 0); ctx.restore();
          }
        }
        ctx.strokeStyle = cssVar("--border-strong") || line;
        ctx.strokeRect(x + 0.5, y + 0.5, g.w - 1, g.h - 1);
        if (j === g.n - 1) {
          ctx.font = `${11 * g.k}px ${mono}`; ctx.fillStyle = muted; ctx.textAlign = "center";
          for (const v of xt) if (px(v) > x + 12 * g.k && px(v) < x + g.w - 12 * g.k) ctx.fillText(short(v), px(v), y + g.h + 14 * g.k);
          ctx.font = `${11 * g.k}px ${font}`; ctx.fillStyle = text;
          ctx.fillText(fit(axisName(d.cols[i]), g.w), x + g.w / 2, y + g.h + 30 * g.k);
        }
      }
    }
    drawLegend(col);
    drawTop();
  }
  const axisName = (c) => (c.unit ? `${c.label} (${c.unit})` : c.label);

  function histogram(ctx, v, lo, hi, x, y, g, dim) {
    const n = Math.max(8, Math.min(24, Math.round(Math.sqrt(v.length) * 1.5))), all = new Array(n).fill(0), some = new Array(n).fill(0);
    v.forEach((t, i) => { if (!Number.isFinite(t)) return; const b = Math.min(n - 1, Math.floor(((t - lo) / (hi - lo)) * n)); all[b]++; if (!dim || dim.has(i)) some[b]++; });
    const most = Math.max(1, ...all), room = g.h - 26 * g.k, w = g.w / n;
    ctx.fillStyle = cssVar("--border-strong") || cssVar("--border");
    if (dim) all.forEach((c, i) => ctx.fillRect(x + i * w + 1, y + g.h - (c / most) * room, w - 2, (c / most) * room));
    ctx.fillStyle = cssVar("--plot-1");
    some.forEach((c, i) => ctx.fillRect(x + i * w + 1, y + g.h - (c / most) * room, w - 2, (c / most) * room));
  }

  function drawLegend(col) {
    if (S.colour === "module") {
      const word = new Map((filter.modules || []).map((m) => [m.id, m.label]));
      put(legend, col.order.length > 1 ? col.order.map((m) => { const dot = h("span.cg-dot", { "aria-hidden": "true" }); dot.style.background = col.at.get(m); return h("span.small", dot, word.get(m) || m); }) : null);
    } else if (S.colour === "none") put(legend);
    else put(legend, h("span.small", axisName(S.data.colour)), h("span.mono.small", short(col.lo)), gradientCanvas("viridis", false, 140, 10), h("span.mono.small", short(col.hi)));
  }

  /** The run under the pointer or the keyboard in every panel, and the box being dragged. */
  function drawTop() {
    if (!S.data || !S.g) return;                                              // the pointer left before the first picture (T32)
    const g = S.g, dpr = window.devicePixelRatio || 1, ctx = top.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, g.W, g.H);
    if (S.brush && S.brush.x1 !== undefined) {
      ctx.fillStyle = cssVar("--accent"); ctx.globalAlpha = 0.14;
      ctx.fillRect(S.brush.x0, S.brush.y0, S.brush.x1 - S.brush.x0, S.brush.y1 - S.brush.y0);
      ctx.globalAlpha = 1; ctx.strokeStyle = cssVar("--accent");
      ctx.strokeRect(S.brush.x0, S.brush.y0, S.brush.x1 - S.brush.x0, S.brush.y1 - S.brush.y0);
    }
    if (S.at === null) return;
    ctx.strokeStyle = cssVar("--text"); ctx.lineWidth = 2;
    for (const pts of S.points.values()) { const p = pts.find((q) => q[2] === S.at); if (p) { ctx.beginPath(); ctx.arc(p[0], p[1], 6 * g.k, 0, 2 * Math.PI); ctx.stroke(); } }
  }

  // ------------------------------------------------------------------ pointer and keyboard
  const where = (e) => { const r = top.getBoundingClientRect(); return [(e.clientX - r.left) * (S.g.W / r.width), (e.clientY - r.top) * (S.g.H / r.height)]; };
  function panelAt(X, Y) { for (let j = 0; j < S.g.n; j++) for (let i = 0; i < j; i++) if (X >= S.g.x(i) && X <= S.g.x(i) + S.g.w && Y >= S.g.y(j) && Y <= S.g.y(j) + S.g.h) return [i, j]; return null; }
  function nearest(X, Y, reach = NEAR) {
    const p = panelAt(X, Y);
    if (!p) return null;
    let best = null, d2 = (reach * S.g.k) ** 2;
    for (const q of S.points.get(`${p[0]},${p[1]}`) || []) { const e = (q[0] - X) ** 2 + (q[1] - Y) ** 2; if (e <= d2) { d2 = e; best = q; } }
    return best && { i: p[0], j: p[1], x: best[0], y: best[1], q: best[2] };
  }
  let tipSeq = 0;
  async function point(hit) {
    const k = ++tipSeq;
    S.at = hit ? hit.q : null;
    drawTop();
    if (!hit) { tip.hidden = true; top.style.cursor = ""; return; }
    top.style.cursor = "pointer";
    const d = S.data, a = d.cols[hit.i], b = d.cols[hit.j];
    const words = await Promise.all([a, b].map(async (c) => `${c.label}: ${c.kind ? (await fmt(...kindOf(c.si[hit.q], c.kind))).text : short(c.values[hit.q])}`));
    if (k !== tipSeq) return;
    const word = (filter.modules || []).find((m) => m.id === d.modules[hit.q]);
    put(tip, h("strong", `Run ${d.runs[hit.q]}`), h("span", word ? word.label : d.modules[hit.q]), words.map((w) => h("span", w)));
    tip.hidden = false;
    const left = hit.x + 14 + tip.offsetWidth > S.g.W ? hit.x - 14 - tip.offsetWidth : hit.x + 14;
    tip.style.left = `${Math.max(0, left)}px`;
    tip.style.top = `${Math.max(0, Math.min(S.g.H - tip.offsetHeight, hit.y - tip.offsetHeight / 2))}px`;
    say.textContent = `Run ${d.runs[hit.q]}. ${words.join(". ")}.`;
  }
  top.addEventListener("pointermove", (e) => {
    if (!S.data || !S.g) return;                                              // the numbers are there and the first picture is not (T32)
    const [X, Y] = where(e);
    if (S.brush && S.brush.id === e.pointerId) {
      const [i, j] = S.brush.panel, g = S.g, cx = Math.max(g.x(i), Math.min(g.x(i) + g.w, X)), cy = Math.max(g.y(j), Math.min(g.y(j) + g.h, Y));
      if (S.brush.x1 === undefined && Math.hypot(X - S.brush.ax, Y - S.brush.ay) < 5) return;
      Object.assign(S.brush, { x0: Math.min(S.brush.ax, cx), x1: Math.max(S.brush.ax, cx), y0: Math.min(S.brush.ay, cy), y1: Math.max(S.brush.ay, cy) });
      S.at = null; tip.hidden = true;
      drawTop();
      return;
    }
    point(nearest(X, Y));
  });
  top.addEventListener("pointerleave", () => { if (!S.brush && document.activeElement !== top) point(null); else if (!S.brush) tip.hidden = true; });
  top.addEventListener("pointerdown", (e) => {
    if (!S.data || !S.g || e.button !== 0) return;
    const [X, Y] = where(e), p = panelAt(X, Y);
    if (!p) return;
    S.panel = p;
    S.brush = { panel: p, ax: X, ay: Y, id: e.pointerId };
    top.setPointerCapture(e.pointerId);
  });
  top.addEventListener("pointercancel", () => { S.brush = null; if (S.data && S.g) drawTop(); });
  top.addEventListener("pointerup", (e) => {
    const b = S.brush;
    if (!b || b.id !== e.pointerId) return;
    S.brush = null;
    if (b.x1 !== undefined) { mark(b); return; }
    const hit = nearest(b.ax, b.ay);
    if (hit) { point(hit); inspector.show(S.data.runs[hit.q], { focus: false }); } else if (S.picked) letGo();
    drawTop();
  });
  function mark(b) {
    const inside = (S.points.get(`${b.panel[0]},${b.panel[1]}`) || []).filter((p) => p[0] >= b.x0 && p[0] <= b.x1 && p[1] >= b.y0 && p[1] <= b.y1).map((p) => p[2]);
    S.picked = inside.length ? new Set(inside) : null;
    S.at = null;
    drawTools();
    draw();
  }
  function letGo() { S.picked = null; S.at = null; tip.hidden = true; drawTools(); draw(); }
  top.addEventListener("keydown", (e) => {
    if (!S.data || !S.g || S.data.cols.length < 2) return;
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key], other = { ArrowUp: -1, ArrowDown: 1 }[e.key], list = [...S.points.keys()];
    if (step || other || e.key === "Home" || e.key === "End") {
      e.preventDefault();
      let at = list.indexOf((S.panel || []).join(","));
      if (at < 0) at = 0; else if (other) at = (at + other + list.length) % list.length;
      S.panel = list[at].split(",").map(Number);
      const pts = S.points.get(list[at]).filter((p) => !S.picked || S.picked.has(p[2])).sort((a, b) => a[0] - b[0] || a[2] - b[2]);
      if (!pts.length) return;
      let q = pts.findIndex((p) => p[2] === S.at);
      q = e.key === "Home" ? 0 : e.key === "End" ? pts.length - 1 : q < 0 ? 0 : step ? Math.max(0, Math.min(pts.length - 1, q + step)) : q;
      point({ i: S.panel[0], j: S.panel[1], x: pts[q][0], y: pts[q][1], q: pts[q][2] });
    } else if (e.key === "Enter" && S.at !== null) { e.preventDefault(); inspector.show(S.data.runs[S.at]); } else if (e.key === "Escape" && (S.at !== null || S.picked)) { e.preventDefault(); e.stopPropagation(); letGo(); }
  });
  top.addEventListener("blur", () => { S.at = null; tip.hidden = true; if (S.data && S.g) drawTop(); });

  function drawTools() {
    const n = S.data.runs.length;
    count.textContent = `${n} ${n === 1 ? "run" : "runs"}${S.picked ? `, ${S.picked.size} marked` : ""}`;
    put(tools, S.picked ? [h("button.btn.small", { type: "button", id: "cg-tag", onclick: () => tagRuns([...S.picked].map((q) => S.data.runs[q])) }, icon("plus"), "Tag these runs"),
      h("button.btn.small", { type: "button", id: "cg-clear", onclick: letGo }, icon("x"), "Let go")] : null);
  }

  const again = debounce(() => draw(), 60);
  new ResizeObserver(again).observe(box);
  onUnits(() => { if (S.data && !sheet.hidden) load({ axes: false }); else S.stale = true; });
  onPrefs((p, changed) => { if (changed.some((k) => ["theme", "accent", "zoom", "font_size", "density"].includes(k))) setTimeout(draw, 60); });
  return { load, draw, state: S, set: (cols, colour) => { S.own = true; S.cols = cols.slice(0, MOST); if (colour) S.colour = colour; return load({ axes: !S.axes }); }, point: (i, j, q) => { const p = (S.points.get(`${i},${j}`) || []).find((t) => t[2] === q); return p && { x: p[0], y: p[1] }; } };
}
