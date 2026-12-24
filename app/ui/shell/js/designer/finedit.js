// Freeform fin editor (T13, UX-RD8): a point table and the outline on a grid with draggable points (snap to the grid),
// import from CSV or SVG (parsed by the sidecar, /v1/design/fin_import), an image underneath to trace over (kept in
// this window only, never saved or sent), and scale to fit a root chord. Points are fin-local metres: x along the
// root from its leading edge, y outward; the root runs along y = 0. Every change is one command "set points"; a drag
// is one undo step (coalesce key).
import { h, icon, uid } from "../dom.js";
import { api } from "../api.js";
import { numberInput } from "../components/inputs.js";
import { toast, toastError } from "../components/toast.js";
import { cssVar } from "../dom.js";

export function finEditor(comp, onCommand) {
  const F = { pts: comp.points.map((p) => p.slice()), sel: -1, snap: true, grid: 0.005, img: null, drag: null, key: null, scale: 1, ox: 0, oy: 0 };
  const canvas = h("canvas.rd-fin-canvas", { role: "img", "aria-label": "Fin outline: points can be dragged; use the table to type them" });
  const wrap = h("div.rd-fin-canvas-wrap", { tabindex: "0", id: "rd-fin-canvas", "aria-label": "Fin outline editor: arrow keys move the selected point, "
    + "Insert adds a point after it, Delete removes it, Tab to the table to type values" }, canvas);
  const table = h("table.rd-fin-table", { id: "rd-fin-table" });
  const snapCb = h("input", { type: "checkbox", checked: true, id: "rd-fin-snap" });
  snapCb.addEventListener("change", () => { F.snap = snapCb.checked; });
  const fileIn = h("input", { type: "file", hidden: true, accept: ".csv,.txt,.svg", "aria-hidden": "true", tabindex: "-1" });
  const imgIn = h("input", { type: "file", hidden: true, accept: "image/png,image/jpeg", "aria-hidden": "true", tabindex: "-1" });
  const chord = () => Math.max(...F.pts.map((p) => p[0])) - Math.min(...F.pts.map((p) => p[0]));
  const scaleTo = numberInput({ label: "Scale to root chord", quantity: "length", value: chord(), id: "rd-fin-scale", inline: true, min: 0.001, max: 5,
    onCommit: (v) => { const c = chord(); if (c > 0 && v > 0) commit(F.pts.map(([x, y]) => [x * v / c, y * v / c])); } });
  const tools = h("div.rd-fin-tools",
    h("label.rd-check", snapCb, "Snap to grid"),
    h("button.btn", { type: "button", id: "rd-fin-import", onclick: () => fileIn.click() }, icon("file"), "Import CSV or SVG…"),
    h("button.btn", { type: "button", id: "rd-fin-image", onclick: () => imgIn.click() }, icon("image"), "Trace over an image…"),
    h("button.btn", { type: "button", id: "rd-fin-add", onclick: () => insert(F.sel < 0 ? F.pts.length - 2 : F.sel) }, icon("plus"), "Add point"),
    h("button.btn", { type: "button", id: "rd-fin-del", onclick: () => remove(F.sel) }, icon("trash"), "Remove point"));
  const el = h("div.rd-fin", { id: "rd-fin" }, h("div.field-label", "Fin outline (UX-RD8)"), wrap, tools, scaleTo, table, fileIn, imgIn);

  function commit(pts, coalesce = null) {
    F.pts = pts.map((p) => [+p[0], +p[1]]);
    draw();
    fillTable();
    onCommand({ op: "set", ids: [comp.id], path: "points", value: F.pts }, coalesce ? { coalesce } : {});
  }

  // ------------------------------------------------------------------ table
  function fillTable() {
    const rows = F.pts.map((p, i) => {
      const mk = (k) => {
        const inp = h("input", { value: String(+(p[k] * 1000).toPrecision(6)), "aria-label": `Point ${i + 1} ${k ? "y" : "x"} (mm)`, inputmode: "decimal" });
        inp.addEventListener("focus", () => { F.sel = i; draw(); markRow(); });
        inp.addEventListener("change", () => {
          const v = parseFloat(inp.value);
          if (!Number.isFinite(v)) { inp.value = String(+(p[k] * 1000).toPrecision(6)); return; }
          const next = F.pts.map((q) => q.slice());
          next[i][k] = k === 1 ? Math.max(0, v / 1000) : v / 1000;
          commit(next);
        });
        return inp;
      };
      return h("tr", { class: i === F.sel ? "sel" : null }, h("td.muted", String(i + 1)), h("td", mk(0)), h("td", mk(1)));
    });
    table.replaceChildren(h("thead", h("tr", h("th", "#"), h("th", "x (mm)"), h("th", "y (mm)"))), h("tbody", rows));
  }
  function markRow() { [...table.querySelectorAll("tbody tr")].forEach((r, i) => r.classList.toggle("sel", i === F.sel)); }

  function insert(i) {
    if (i < 0 || i >= F.pts.length) i = F.pts.length - 2;
    const a = F.pts[i], b = F.pts[(i + 1) % F.pts.length];
    const next = F.pts.map((q) => q.slice());
    next.splice(i + 1, 0, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]);
    F.sel = i + 1;
    commit(next);
  }
  function remove(i) {
    if (i < 0 || F.pts.length <= 3) { toast("info", "A fin needs at least 3 points"); return; }
    const next = F.pts.filter((_, k) => k !== i);
    F.sel = Math.min(i, next.length - 1);
    commit(next);
  }

  // ------------------------------------------------------------------ canvas
  function layout() {
    const r = wrap.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    if (!r.width) return false;
    canvas.width = Math.round(r.width * dpr);
    canvas.height = Math.round(r.height * dpr);
    const xs = F.pts.map((p) => p[0]), ys = F.pts.map((p) => p[1]);
    const w = Math.max(Math.max(...xs) - Math.min(0, ...xs), 1e-3) * 1.3, hh = Math.max(Math.max(...ys), 1e-3) * 1.3;
    F.scale = Math.min((r.width - 30) / w, (r.height - 24) / hh);
    F.ox = 15 - Math.min(0, ...xs) * F.scale;
    F.oy = r.height - 12;
    F.dpr = dpr;
    return true;
  }
  const S = (x, y) => [F.ox + x * F.scale, F.oy - y * F.scale];
  const W = (px, py) => [(px - F.ox) / F.scale, (F.oy - py) / F.scale];

  function draw() {
    if (!canvas.isConnected || !layout()) return;
    const ctx = canvas.getContext("2d");
    const d = F.dpr;
    ctx.setTransform(d, 0, 0, d, 0, 0);
    const r = wrap.getBoundingClientRect();
    ctx.fillStyle = cssVar("--surface-2");
    ctx.fillRect(0, 0, r.width, r.height);
    if (F.img) {
      ctx.globalAlpha = 0.45;
      const [x0, y0] = S(0, F.img.h_m);
      ctx.drawImage(F.img.bmp, x0, y0, F.img.w_m * F.scale, F.img.h_m * F.scale);
      ctx.globalAlpha = 1;
    }
    ctx.strokeStyle = cssVar("--border");
    ctx.lineWidth = 1;
    ctx.beginPath();
    const g = F.grid * F.scale;
    if (g > 4 && Number.isFinite(g)) {
      const x0 = ((F.ox % g) + g) % g, y0 = ((F.oy % g) + g) % g;
      for (let i = 0; x0 + i * g < r.width && i < 600; i++) { const x = x0 + i * g; ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, r.height); }
      for (let i = 0; y0 + i * g < r.height && i < 600; i++) { const y = y0 + i * g; ctx.moveTo(0, y + 0.5); ctx.lineTo(r.width, y + 0.5); }
    }
    ctx.stroke();
    ctx.strokeStyle = cssVar("--drw-axis") || cssVar("--text-muted");
    ctx.beginPath(); ctx.moveTo(0, F.oy + 0.5); ctx.lineTo(r.width, F.oy + 0.5); ctx.stroke();
    ctx.beginPath();
    F.pts.forEach((p, i) => { const [x, y] = S(p[0], p[1]); if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); });
    ctx.closePath();
    ctx.fillStyle = cssVar("--surface-3");
    ctx.fill();
    ctx.strokeStyle = cssVar("--text");
    ctx.lineWidth = 1.5;
    ctx.stroke();
    F.pts.forEach((p, i) => {
      const [x, y] = S(p[0], p[1]);
      ctx.beginPath(); ctx.arc(x, y, i === F.sel ? 6 : 4, 0, Math.PI * 2);
      ctx.fillStyle = i === F.sel ? cssVar("--accent") : cssVar("--surface-1");
      ctx.fill(); ctx.strokeStyle = cssVar("--accent"); ctx.stroke();
    });
  }

  const local = (e) => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const snap = (v) => (F.snap ? Math.round(v / F.grid) * F.grid : v);
  canvas.addEventListener("pointerdown", (e) => {
    const [px, py] = local(e);
    let best = -1, bd = 10;
    F.pts.forEach((p, i) => { const [x, y] = S(p[0], p[1]); const dd = Math.hypot(px - x, py - y); if (dd < bd) { bd = dd; best = i; } });
    F.sel = best;
    markRow();
    draw();
    if (best >= 0) { canvas.setPointerCapture(e.pointerId); F.drag = { i: best, key: uid("fin-drag") }; }
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!F.drag) return;
    const [px, py] = local(e);
    const [x, y] = W(px, py);
    const next = F.pts.map((q) => q.slice());
    next[F.drag.i] = [snap(x), Math.max(0, snap(y))];
    commit(next, F.drag.key);
  });
  const up = () => { F.drag = null; };
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", up);
  wrap.addEventListener("keydown", (e) => {
    if (e.target !== wrap) return;
    if (F.sel < 0 && /^Arrow/.test(e.key)) F.sel = 0;
    const st = (e.shiftKey ? 10 : 1) * F.grid / 5;
    const mv = { ArrowLeft: [-st, 0], ArrowRight: [st, 0], ArrowUp: [0, st], ArrowDown: [0, -st] }[e.key];
    if (mv) {
      e.preventDefault();
      const next = F.pts.map((q) => q.slice());
      next[F.sel] = [next[F.sel][0] + mv[0], Math.max(0, next[F.sel][1] + mv[1])];
      commit(next, `fin-key-${F.sel}`);
    } else if (e.key === "Insert") { e.preventDefault(); insert(F.sel); }
    else if (e.key === "Delete") { e.preventDefault(); remove(F.sel); }
    else if (e.key === "Tab" && !e.shiftKey) { /* to the table */ }
    else if (e.key === "PageDown" || e.key === "PageUp") { e.preventDefault(); F.sel = (F.sel + (e.key === "PageDown" ? 1 : F.pts.length - 1)) % F.pts.length; markRow(); draw(); }
  });

  // ------------------------------------------------------------------ imports
  fileIn.addEventListener("change", async () => {
    const f = fileIn.files[0];
    fileIn.value = "";
    if (!f) return;
    try {
      const text = await f.text();
      const fmt = /\.svg$/i.test(f.name) || /<svg/i.test(text) ? "svg" : "csv";
      const r = await api.post("/v1/design/fin_import", { format: fmt, text, unit: "mm" });
      commit(r.points);
      toast("success", "Fin outline imported", { message: `${f.name}: ${r.points.length} points (file units read as mm)` });
    } catch (e) { toastError("The outline was not imported", e); }
  });
  imgIn.addEventListener("change", async () => {
    const f = imgIn.files[0];
    imgIn.value = "";
    if (!f) return;
    try {
      const bmp = await createImageBitmap(f);
      const c = chord() || 0.1;
      F.img = { bmp, w_m: c * 1.2, h_m: c * 1.2 * bmp.height / bmp.width };
      draw();
      toast("info", "Image placed under the outline", { message: "Drag the points onto the fin's corners; the image stays in this window only." });
    } catch (e) { toastError("The image could not be read", e); }
  });

  fillTable();
  requestAnimationFrame(draw);
  new ResizeObserver(() => draw()).observe(wrap);
  el.screenOf = (i) => { const r = canvas.getBoundingClientRect(); const [x, y] = S(F.pts[i][0], F.pts[i][1]); return [r.left + x, r.top + y]; };   // e2e hook
  el.update = (c) => { if (!F.drag && JSON.stringify(c.points) !== JSON.stringify(F.pts)) { F.pts = c.points.map((p) => p.slice()); fillTable(); draw(); } };
  return el;
}
