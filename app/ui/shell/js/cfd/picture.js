// The colour bar of the flow field and the picture the app saves (T28; UX-CF3, CFD-09, CFD-11): every saved picture says above what it shows and how it was worked out, has the colour bar with its
// unit, and says below that it is preliminary and without reactions. Drawn on white in one size, whatever the window and the theme are.
import { sample as colourAt } from "../components/colormap.js";
import { FieldPainter, MARGIN, drawFrame, lineStep, ticks } from "./viewer.js";
import { caseName } from "./quantities.js";

const PRINT = { ink: "#14181d", soft: "#4a5460", ground: "#ffffff", accent: "#1257a8", warn: "#9a5b00" };
const WIDTH = 1920, SCALE = 1.5;

/** Numbers on a colour bar: [{at: 0 ... 1, text}] for the range [lo, hi] in the shown unit; `log`: powers of ten with 2 and 5 between them. */
export function barTicks(lo, hi, log, n = 7) {
  const say = (v) => { const a = Math.abs(v); return a !== 0 && (a >= 1e6 || a < 1e-3) ? v.toExponential(0).replace("e+", "e") : String(+v.toPrecision(5)); };
  if (!log) return ticks(lo, hi, n).map((v) => ({ at: (v - lo) / (hi - lo || 1), text: say(v) }));
  const a = Math.log10(lo), b = Math.log10(hi), out = [], fine = b - a < 3 ? [1, 2, 5] : [1], step = Math.max(1, Math.ceil((b - a) / 8));
  if (b - a < 0.6) return ticks(lo, hi, n).map((v) => ({ at: (Math.log10(v) - a) / (b - a || 1), text: say(v) }));
  for (let e = Math.floor(a); e <= Math.ceil(b); e += step) for (const f of fine) { const v = f * 10 ** e; if (v >= lo * 0.9999 && v <= hi * 1.0001) out.push({ at: (Math.log10(v) - a) / (b - a), text: say(v) }); }
  return out;
}

/** bar: {map, reverse, lo, hi (in the shown unit), log, label, unit}; box: [left, top, width] of the strip in pixels. Returns the numbers written. */
export function drawBar(ctx, bar, [L, T, W], ink, k = 1) {
  const H = 14 * k, n = Math.max(2, Math.round(W));
  for (let x = 0; x < n; x++) { const [r, g, b] = colourAt(bar.map, x / (n - 1), bar.reverse); ctx.fillStyle = `rgb(${r}, ${g}, ${b})`; ctx.fillRect(L + x, T, 1.5, H); }
  ctx.strokeStyle = ink.soft; ctx.lineWidth = k; ctx.strokeRect(L + 0.5, T + 0.5, W - 1, H - 1);
  ctx.fillStyle = ink.ink; ctx.font = `${11 * k}px ${ink.font}`; ctx.textBaseline = "top"; ctx.textAlign = "center";
  let last = -1e9;
  const out = [];
  for (const t of barTicks(bar.lo, bar.hi, bar.log, W / (90 * k))) {
    const x = L + t.at * W, half = ctx.measureText(t.text).width / 2;
    ctx.beginPath(); ctx.moveTo(x, T + H); ctx.lineTo(x, T + H + 4 * k); ctx.stroke();
    if (x - half < last + 8 * k) continue;
    ctx.fillText(t.text, x, T + H + 6 * k); last = x + half; out.push(t.text);
  }
  return out;
}

/** What stands above and below a picture. v: the engine's result (GET /v1/cfd/page results); at: {iteration, time_s} of a frame of a sudden start, null for the end of the run. */
export function captions(v, field, { ambient, chamber, at = null }) {
  const c = at ? { iterations: at.iteration, time_reached_s: at.time_s } : v.convergence, sudden = v.case.start === "sudden", n = (x) => x.toLocaleString("en-US");
  const iterations = sudden ? `${n(c.iterations)} iterations, ${(c.time_reached_s * 1000).toPrecision(4)} ms after the start` : `${n(c.iterations)} iterations, ${c.words}`;
  const own = { solid: () => ({ name: caseName(v), text: `Chamber ${chamber}, isentropic exponent ${v.gas.gamma.toPrecision(4)}${v.port.estimate ? ", port replaced by a round one of the same area" : ""}` }),
    design: () => ({ name: caseName(v), text: `Air at ${ambient}, isentropic exponent ${v.gas.gamma.toPrecision(4)}, angle of attack 0°${v.body.left_out.length ? `, without ${v.body.left_out.join(", ").toLowerCase()}` : ""}` }) }[v.case.source];
  const header = { case: own ? own().name : `${v.case.name}, ${v.case.contour === "tic" ? "truncated ideal contour" : v.case.contour === "moc" ? "minimum-length contour" : `${v.case.contour} contour`}${sudden ? ", sudden start" : ""}`, solver: v.solver.id === "webgpu" ? "2-D flow solver on the graphics card" : "2-D flow solver on the processor",
    model: v.case.model_name, cells: `${n(v.mesh.cells)} cells`, iterations };
  return { title: field, header, conditions: own ? own().text : `Chamber ${chamber}, ambient ${ambient}, isentropic exponent ${v.gas.gamma.toPrecision(4)}`, footer: v.label.charAt(0).toUpperCase() + v.label.slice(1) + "." };
}

/** The picture as it is saved. s: the viewer's state (viewer.js), bar as drawBar takes it, text from captions(), project: its name. Returns {canvas, blob() for the PNG, facts}. */
export function savedPicture({ s, values, bar, text, project = "", font = "sans-serif" }) {
  const ink = { ...PRINT, font }, k = SCALE, M = { left: MARGIN.left * k, right: 24 * k, top: 92 * k, bottom: MARGIN.bottom * k }, W = WIDTH - M.left - M.right - 12 * k;
  const H = Math.round(Math.min(1.1 * W, Math.max(0.28 * W, (W * s.box[3]) / s.box[2]))), low = 96 * k, height = Math.round(M.top + H + M.bottom + low);
  const box = [Math.round(M.left + 6 * k), Math.round(M.top), Math.round(W), H], view = { ...s.view, scale: s.view.scale * Math.min(W / s.box[2], H / s.box[3]) };
  const canvas = document.createElement("canvas"), field = document.createElement("canvas");
  canvas.width = field.width = WIDTH; canvas.height = field.height = height;
  const ctx = canvas.getContext("2d"), painter = new FieldPainter(field);
  try {
    ctx.fillStyle = PRINT.ground; ctx.fillRect(0, 0, WIDTH, height);
    painter.mesh(s.mesh); painter.field(values, s.log); painter.colours(bar.map, bar.reverse);
    painter.draw(view, box, { range: s.range, mirror: s.mirror, smooth: s.smooth && !s.lines, lines: s.lines ? { step: lineStep(s.mesh, { scale: view.scale / k }), colour: [0, 0, 0, 0.45] } : null });
    ctx.drawImage(field, 0, 0);                                            // in the same task as the draw: the field's canvas is not kept
  } finally { painter.destroy(); }
  drawFrame(ctx, s.mesh, view, box, { ink, length: s.length, mirror: s.mirror, streams: s.streams, probe: s.probe, line: s.line, mark: s.mark, k });
  const L = box[0];
  ctx.textAlign = "left"; ctx.textBaseline = "alphabetic"; ctx.fillStyle = ink.ink;
  const fit = (t, x, y, size, weight = 400, room = WIDTH - 2 * L) => { let q = size * k; do { ctx.font = `${weight} ${q}px ${font}`; q *= 0.96; } while (ctx.measureText(t).width > room && q > 7 * k); ctx.fillText(t, x, y); };
  fit(`${text.title}: ${text.header.case}`, L, 28 * k, 19, 600);
  ctx.fillStyle = ink.soft;
  fit([text.header.solver, text.header.model, text.header.cells, text.header.iterations].join("  ·  "), L, 51 * k, 13);
  fit(text.conditions, L, 71 * k, 13);
  const at = Math.round(M.top + H + M.bottom + 12 * k);
  ctx.fillStyle = ink.ink; ctx.font = `600 ${12 * k}px ${font}`; ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
  ctx.fillText(`${bar.label}${bar.unit ? ` (${bar.unit})` : ""}`, L, at + 4 * k);
  const numbers = drawBar(ctx, bar, [L, at + 12 * k, W], ink, k);
  ctx.textBaseline = "alphabetic"; ctx.textAlign = "left"; ctx.fillStyle = ink.ink;
  const base = height - 14 * k, date = new Date().toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }), right = [project, date].filter(Boolean).join("  ·  ");
  ctx.font = `600 ${13 * k}px ${font}`; ctx.fillText(text.footer, L, base);
  ctx.textAlign = "right"; ctx.fillStyle = ink.soft; ctx.font = `400 ${12 * k}px ${font}`; ctx.fillText(right, L + W, base);
  return { canvas, blob: () => new Promise((r) => canvas.toBlob(r, "image/png")), facts: { width: WIDTH, height, header: text.header, footer: text.footer, colour_bar_unit: bar.unit || "no unit", colour_bar_ticks: numbers.length,
    places: { header: [L, 8 * k, W, 68 * k], footer: [L, base - 14 * k, W, 18 * k], colour_bar: [L, at + 12 * k, W, 32 * k], field: box } } };
}
