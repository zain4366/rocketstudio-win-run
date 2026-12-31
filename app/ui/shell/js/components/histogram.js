// A histogram of the sidecar's bins, drawn on a canvas, with a table of its values (T16; its own file since T24a, which shows the score's).
import { h, icon, cssVar } from "../dom.js";
import { onPrefs } from "../prefs.js";
import { dataTable } from "./table.js";

const sig = (v, n = 3) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : String(+Number(v).toPrecision(n)));

/** A histogram of the sidecar's bins (edges, counts) with the mean and the 5th, 50th and 95th percentiles marked. */
export function histogramView({ id, title, unit, hist, height = 210 }) {
  const label = `${title}: ${hist.n} runs; mean ${sig(hist.mean, 4)} ${unit}, 5th to 95th percentile ${sig(hist.p5, 4)} to ${sig(hist.p95, 4)} ${unit}`;
  const c = h("canvas", { role: "img", "aria-label": label });
  const box = h("div.fl-canvas.mc-hist", { id, style: `height:${height}px` }, c);
  const paint = () => {
    const r = window.devicePixelRatio || 1;
    const w = Math.max(160, box.clientWidth || 360);
    c.width = Math.round(w * r); c.height = Math.round(height * r); c.style.width = `${w}px`; c.style.height = `${height}px`;
    const ctx = c.getContext("2d");
    ctx.setTransform(r, 0, 0, r, 0, 0);
    ctx.clearRect(0, 0, w, height);
    ctx.font = `11px ${cssVar("--font-mono") || "monospace"}`;
    const L = 40, R = 10, T = 10, B = 34, W = w - L - R, H = height - T - B;
    const e = hist.edges, n = hist.counts, lo = e[0], hi = e[e.length - 1], cmax = Math.max(1, ...n);
    const px = (x) => L + ((x - lo) / ((hi - lo) || 1)) * W, py = (k) => T + H - (k / cmax) * H;
    ctx.fillStyle = cssVar("--plot-1") || cssVar("--accent");
    n.forEach((k, i) => { const a = px(e[i]), b = px(e[i + 1]); ctx.fillRect(a + 0.5, py(k), Math.max(1, b - a - 1), T + H - py(k)); });
    ctx.strokeStyle = cssVar("--border-strong"); ctx.beginPath(); ctx.moveTo(L, T + H); ctx.lineTo(L + W, T + H); ctx.stroke();
    ctx.fillStyle = cssVar("--text-muted"); ctx.textAlign = "center";
    [lo, (lo + hi) / 2, hi].forEach((x) => { const s = sig(x, 4), half = ctx.measureText(s).width / 2; ctx.fillText(s, Math.min(px(x), w - half - 2), T + H + 14); });   // the last one stays inside
    ctx.fillText(`${title} (${unit})`, L + W / 2, T + H + 28);
    ctx.textAlign = "right"; ctx.fillText(String(cmax), L - 4, T + 10); ctx.fillText("0", L - 4, T + H);
    const mark = (x, col, dash, lab, row) => { if (!Number.isFinite(x)) return;
      ctx.strokeStyle = cssVar("--surface-1"); ctx.lineWidth = 4; ctx.beginPath(); ctx.moveTo(px(x), T); ctx.lineTo(px(x), T + H); ctx.stroke();      // a gap beside the line: it is seen on a bar too
      ctx.strokeStyle = col; ctx.setLineDash(dash); ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(px(x), T); ctx.lineTo(px(x), T + H); ctx.stroke(); ctx.setLineDash([]); ctx.textAlign = "left";
      const wide = ctx.measureText(lab).width + 6, x0 = px(x) + 1 + wide > w ? px(x) - 1 - wide : px(x) + 1;            // the word on the ground of its own, so it can be read before a bar (T32)
      ctx.fillStyle = cssVar("--surface-1"); ctx.fillRect(x0, row, wide, 14); ctx.fillStyle = cssVar("--text"); ctx.fillText(lab, x0 + 3, row + 11); };
    mark(hist.p5, cssVar("--text"), [4, 3], "p5", T + 16);
    mark(hist.p95, cssVar("--text"), [4, 3], "p95", T + 16);
    mark(hist.mean, cssVar("--danger"), [], "mean", T);
    box.dataset.painted = String((+box.dataset.painted || 0) + 1);
  };
  const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => paint()) : null;
  if (ro) ro.observe(box);
  const off = onPrefs((_, ch) => { if (ch.includes("theme") || ch.includes("accent")) paint(); });
  requestAnimationFrame(paint);
  box.dispose = () => { if (ro) ro.disconnect(); off(); };
  const tbl = h("div.mc-hist-table", { hidden: true });
  const btn = h("button.btn.small", { type: "button", onclick: () => {
    tbl.hidden = !tbl.hidden;
    if (!tbl.hidden && !tbl.firstChild) {
      tbl.append(dataTable({ id: `${id}-table`, label: `${title} histogram`, height: 180, filename: `${id}.csv`,
        columns: [{ key: "lo", label: "From", unit, numeric: true, sig: 5 }, { key: "hi", label: "To", unit, numeric: true, sig: 5 }, { key: "n", label: "Runs", numeric: true, int: true }],
        rows: hist.counts.map((k, i) => ({ lo: hist.edges[i], hi: hist.edges[i + 1], n: k })) }));
    }
  } }, icon("table"), "View as table");
  return h("div.mc-hist-wrap", box, h("div.btn-row", btn), tbl);
}
