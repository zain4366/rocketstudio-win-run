// What the two tabs of the Flight Computer Bench draw (T30a; UI_SPEC 5.23 UX-HB1 to UX-HB4; bench.js): the timeline with what was planned and what came back, the strip that shows a small difference large,
// the lines of the flight computer, the load of the line, the text fields. Every number comes from the sidecar (GET /v1/bench/state, /v1/bench/live, /v1/bench/last).
import { h, cssVar } from "../dom.js";
import { seriesInUnit } from "./sheet.js";
import { canvasBox, fmt } from "./flight_draw.js";
import { svgEl } from "./drawing.js";
import { pill } from "../components/badge.js";

/** verdict -> [words, icon, tone, colour of its mark] */
export const VERDICTS = {
  on_time: ["on time", "circle-check", "success", "--success"], early: ["too early", "circle-x", "danger", "--danger"], late: ["too late", "circle-x", "danger", "--danger"], missing: ["did not come", "circle-x", "danger", "--danger"],
  unexpected: ["unwanted", "circle-x", "danger", "--danger"], as_wanted: ["none, as wanted", "circle-check", "success", "--success"], no_event: ["not in flight", "info", "neutral", "--text-muted"],
  not_sent: ["not reached", "info", "neutral", "--text-muted"], waiting: ["still to come", "clock", "neutral", "--text-muted"],
};
export const verdictPill = (v, live = false) => { const [t, i, tone] = live && v === "not_sent" ? VERDICTS.waiting : VERDICTS[v] || VERDICTS.waiting; return pill(t, i, tone, { dataset: { verdict: v } }); };

/** Seconds with their sign, as flight computers log them. */
export const seconds = (v, digits = 2) => (Number.isFinite(v) ? `${v < 0 ? "−" : ""}${Math.abs(v).toFixed(digits)} s` : "—");
export const signed = (v, digits = 2) => (Number.isFinite(v) ? `${Math.abs(v) < 0.5 * 10 ** -digits ? "±" : v < 0 ? "−" : "+"}${Math.abs(v).toFixed(digits)} s` : "—");
export const ms = (v) => (Number.isFinite(v) ? `${v < 1 ? v.toFixed(2) : v < 10 ? v.toFixed(1) : Math.round(v)} ms` : "—");
export const whole = (n) => (Number.isFinite(n) ? n.toLocaleString("en-US", { maximumFractionDigits: 0 }) : "—");

/** UX-HB3: the height of the flight, the planned events under it, and below them what came back, on one axis of time. set({curve, flown, planned, rows, from, end, now}) draws it again.
 * T32a: `flown` is the height of the flight that the board made of it; the planned one is then drawn with dashes. */
export function benchTimeline(id) {
  const D = { curve: [], flown: [], unit: "", planned: [], rows: [], from: 0, end: 1, now: null };
  const L = 58, R = 14, TOP = 14, PLOT = 120, ROW = 14, HEAD = 18;
  const x = (t, w) => L + ((t - D.from) / Math.max(1e-6, D.end - D.from)) * (w - L - R);
  // The labels of a lane, the latest event first: each takes the first row where it ends before the labels already there begin, so none covers another.
  const place = (ctx, w, items) => {
    const rows = [];
    return [...items].sort((a, b) => b.t - a.t).map((q) => {
      const at = x(q.t, w), tw = ctx.measureText(q.text).width, lx = Math.max(L, Math.min(at + 3, w - R - tw));
      let r = rows.findIndex((e) => lx + tw + 8 <= e);
      if (r < 0) r = rows.length;
      rows[r] = lx;
      return { ...q, at, tw, lx, r };
    });
  };
  const inside = (t) => t !== null && t >= D.from - 1e-9 && t <= D.end + 1e-9;
  const lanes = (ctx, w) => {
    const plan = place(ctx, w, D.planned.filter((e) => inside(e.t_s)).map((e) => ({ t: e.t_s, text: `${e.label} ${e.t_s.toFixed(2)} s` })));
    const came = place(ctx, w, D.rows.filter((r) => r.landed_s !== null).map((r) => ({ t: Math.max(D.from, Math.min(D.end, r.landed_s)), verdict: r.verdict, text: `${r.event === "none" ? r.by.slice(0, 24) : r.label} ${r.off_s === null ? `${r.landed_s.toFixed(2)} s` : signed(r.off_s)}` })));
    const deep = (q) => ROW * (1 + Math.max(0, ...q.map((k) => k.r)));
    const y1 = TOP + PLOT + HEAD, y2 = y1 + 8 + deep(plan) + HEAD;
    return { plan, came, y1, y2, tall: y2 + 8 + deep(came) + 6 };
  };
  const box = canvasBox(id, "Timeline", (ctx, w) => lanes(ctx, w).tall, (ctx, w) => {
    const q = lanes(ctx, w), muted = cssVar("--text-muted"), text = cssVar("--text"), grid = cssVar("--border"), base = TOP + PLOT;
    const top = Math.max(1e-6, ...D.curve.map((p) => p[1]), ...D.flown.map((p) => p[1])) * 1.06, y = (v) => base - (v / top) * PLOT;
    // height
    ctx.lineWidth = 1; ctx.strokeStyle = grid; ctx.fillStyle = muted; ctx.textAlign = "right";
    const s0 = top / 3, m = 10 ** Math.floor(Math.log10(s0)), step = [1, 2, 5, 10].map((k) => k * m).find((k) => k >= s0) || 10 * m;
    for (let v = 0; v <= top; v += step) { ctx.beginPath(); ctx.moveTo(L, y(v)); ctx.lineTo(w - R, y(v)); ctx.stroke(); ctx.fillText(fmt(v, 4), L - 5, y(v) + 4); }
    ctx.textAlign = "left"; ctx.fillText(D.unit ? `Height, ${D.unit}` : "Height", L + 4, TOP - 3);
    ctx.save(); ctx.beginPath(); ctx.rect(L, 0, w - L - R, base + 1); ctx.clip();
    const path = (pts, dash, color) => {
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.setLineDash(dash); ctx.beginPath();
      pts.forEach((p, i) => { if (i) ctx.lineTo(x(p[0], w), y(p[1])); else { ctx.moveTo(x(D.from, w), y(0)); ctx.lineTo(x(p[0], w), y(p[1])); } });
      ctx.stroke(); ctx.setLineDash([]);
    };
    path(D.curve, D.flown.length ? [6, 5] : [], cssVar(D.flown.length ? "--text-muted" : "--accent"));
    if (D.flown.length) path(D.flown, [], cssVar("--accent"));
    ctx.restore();
    if (D.flown.length) { ctx.textAlign = "right"; ctx.fillStyle = muted; ctx.fillText("dashed: planned", w - R - 2, TOP - 3); ctx.textAlign = "left"; }
    // what may come when
    for (const r of D.rows) if (r.planned_s !== null && r.verdict !== "no_event") {
      const a = x(Math.max(D.from, r.planned_s - r.early_s), w), b = x(Math.min(D.end, r.planned_s + r.late_s), w);
      ctx.fillStyle = cssVar("--success"); ctx.globalAlpha = 0.22; ctx.fillRect(a, q.y2 - 5, Math.max(3, b - a), 10); ctx.globalAlpha = 1;
    }
    const lane = (at, words, items, mark) => {
      ctx.strokeStyle = cssVar("--border-strong"); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(L, at + 0.5); ctx.lineTo(w - R, at + 0.5); ctx.stroke();
      ctx.fillStyle = muted; ctx.textAlign = "right"; words.forEach((t, i) => ctx.fillText(t, L - 5, at + 4 + i * 12)); ctx.textAlign = "left";
      for (const k of items) { ctx.strokeStyle = muted; ctx.beginPath(); ctx.moveTo(k.at, at); ctx.lineTo(k.at, at + 8 + k.r * ROW); ctx.stroke(); }
      for (const k of items) { const ty = at + 8 + ROW - 3 + k.r * ROW; ctx.clearRect(k.lx - 1, ty - 10, k.tw + 2, 13); ctx.fillStyle = text; ctx.fillText(k.text, k.lx, ty); }
      for (const k of items) mark(k.at, at, k);
    };
    lane(q.y1, ["Planned"], q.plan, (a, b) => { ctx.fillStyle = cssVar("--accent"); ctx.fillRect(a - 1.5, b - 5, 3, 10); });
    lane(q.y2, ["Came", "back"], q.came, (a, b, k) => { ctx.fillStyle = cssVar((VERDICTS[k.verdict] || VERDICTS.waiting)[3]); ctx.beginPath(); ctx.moveTo(a, b - 6); ctx.lineTo(a + 5, b); ctx.lineTo(a, b + 6); ctx.lineTo(a - 5, b); ctx.closePath(); ctx.fill(); });
    if (D.now !== null) {
      const a = x(Math.max(D.from, Math.min(D.end, D.now)), w), t = seconds(D.now, 1), tw = ctx.measureText(t).width;
      ctx.strokeStyle = text; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(a, TOP); ctx.lineTo(a, q.y2 + 6); ctx.stroke();
      const lx = Math.min(a + 5, w - R - tw); ctx.clearRect(lx - 2, TOP, tw + 4, 14); ctx.fillStyle = text; ctx.fillText(t, lx, TOP + 11);
    }
    box.firstChild.setAttribute("aria-label", `Timeline from ${seconds(D.from, 0)} to ${seconds(D.end, 0)}. Planned: ${D.planned.filter((e) => inside(e.t_s)).map((e) => `${e.label} at ${e.t_s.toFixed(2)} s`).join(", ")}. Came back: ${
      D.rows.filter((r) => r.landed_s !== null).map((r) => `${r.label} at ${r.landed_s.toFixed(2)} s`).join(", ") || "nothing"}`);
    box.dataset.landed = String(q.came.length); box.dataset.planned = String(q.plan.length); box.dataset.now = D.now === null ? "" : String(D.now);
    box.labels = [...q.plan, ...q.came].map((k) => ({ text: k.text, left: k.lx, right: k.lx + k.tw }));
  });
  let si = [], own = [], seq = 0;
  box.set = async (v) => {
    const { curve, flown, ...rest } = v;
    Object.assign(D, rest);
    if (curve !== undefined || flown !== undefined) {
      const k = ++seq;
      si = curve || si; own = flown || own;
      const u = await seriesInUnit([si.map((p) => p[1]), own.map((p) => p[1])], "altitude");
      if (k !== seq) return;
      D.curve = si.map((p, i) => [p[0], u.arrays[0][i]]); D.flown = own.map((p, i) => [p[0], u.arrays[1][i]]); D.unit = u.unit;
    }
    box.repaint();
  };
  return box;
}

/** Planned in the middle, allowed in green, what came as a mark: a third of a second is a hair on the timeline of a whole flight, here it is seen. */
export function strip(r) {
  const W = 112, H = 18, out = svgEl("svg", { class: "hb-strip", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": r.off_s === null ? `allowed from ${r.early_s} s before to ${r.late_s} s after` : `${signed(r.off_s)}, allowed from ${r.early_s} s before to ${r.late_s} s after` });
  if (r.planned_s === null || r.verdict === "no_event") return h("span.muted", "—");
  const span = 1.35 * Math.max(r.early_s, r.late_s, 0.05), at = (v) => W / 2 + Math.max(-1, Math.min(1, v / span)) * (W / 2 - 6);
  out.append(svgEl("line", { x1: 2, x2: W - 2, y1: H / 2, y2: H / 2, class: "hb-axis" }), svgEl("rect", { x: at(-r.early_s), width: Math.max(2, at(r.late_s) - at(-r.early_s)), y: 4, height: H - 8, class: "hb-allowed" }), svgEl("line", { x1: W / 2, x2: W / 2, y1: 1, y2: H - 1, class: "hb-plan" }));
  if (r.off_s !== null) { const a = at(r.off_s); out.append(svgEl("path", { d: `M${a} 3 l5 6 l-5 6 l-5 -6 z`, class: `hb-mark ${r.verdict === "on_time" ? "good" : "bad"}` })); }
  return out;
}

/** The lines that came back, the newest in view; at most 500 stay in the page (the file has them all). */
export function logView(id) {
  const box = h("div.hb-log.mono", { id, tabindex: "0", role: "log", "aria-label": "Lines from the flight computer" });
  let n = 0;
  box.add = (rows) => {
    if (!rows.length) return;
    const down = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
    if (!n) box.replaceChildren();
    n += rows.length;
    box.append(...rows.map((r) => h("div.hb-line", { dataset: { kind: r.kind } }, h("span.muted.hb-when", r.t_s === null ? "before" : seconds(r.t_s, 3)), h("span", r.text))));
    while (box.childElementCount > 500) box.firstChild.remove();
    if (down) box.scrollTop = box.scrollHeight;
    box.dataset.lines = String(n);
  };
  box.clear = (words) => { n = 0; box.dataset.lines = "0"; box.replaceChildren(h("p.muted.small", words)); };
  box.clear("Nothing yet.");
  return box;
}

/** A line of text to type in. `commit` may throw what the sidecar says: it is written under the field, and the project keeps the old text. */
export function textField({ label, id, value, note = "", placeholder = "", max = 200, commit }) {
  const i = h("input.text-field.mono", { id, type: "text", value: value || "", placeholder, maxlength: String(max), spellcheck: "false", autocomplete: "off", "aria-describedby": `${id}-note` });
  const msg = h("div.field-msg.muted", { id: `${id}-note`, "aria-live": "polite" }, note);
  i.addEventListener("change", async () => {
    try { await commit(i.value); msg.className = "field-msg muted"; msg.textContent = note; i.removeAttribute("aria-invalid"); } catch (e) {
      const d = e.info || { message: e.message };
      msg.className = "field-msg warn-text"; msg.textContent = `${d.message.charAt(0).toUpperCase()}${d.message.slice(1)}${d.fix ? `. ${d.fix}` : ""}`; i.setAttribute("aria-invalid", "true");
    }
  });
  return h("div.field", h("label.field-label", { for: id }, label), i, msg);
}

/** How full the line is (UX-HB2), or why that cannot be said. */
export function loadBar(p, serial) {
  if (!p) return null;
  if (p.why) return h("p.small.warn-text", { id: "hb-load", dataset: { state: "why" } }, `${p.why.message.charAt(0).toUpperCase()}${p.why.message.slice(1)}. ${p.why.fix.charAt(0).toUpperCase()}${p.why.fix.slice(1)}.`);
  const l = p.load, per = `${whole(l.lines_per_s)} lines and ${whole(l.bytes_per_s)} bytes in a second`;
  if (l.percent === null) return h("p.small", { id: "hb-load", dataset: { state: "usb" } }, `${per}. A USB port of the board's own carries that easily.`);
  const state = l.full ? "full" : l.nearly ? "nearly" : "ok";
  return h("div.hb-load", { id: "hb-load", dataset: { state, percent: String(l.percent) } }, h("div.hb-load-track", { role: "img", "aria-label": `${Math.round(l.percent)} % of the line used` }, h(`div.hb-load-fill.${state}`, { style: `width:${Math.min(100, l.percent)}%` })),
    h(`p.small${l.full ? ".err-text" : ""}`, `${Math.round(l.percent)} % of what ${whole(serial.baud)} baud can carry: ${per}.${l.full ? " Too much: choose a higher baud rate, fewer columns or slower sensors." : l.nearly ? " Little is left: a longer line of the flight could arrive late." : ""}`));
}
