// 2-D side and back views of the rocket (T13; UX-RD3, DES-08): a retained scene on a canvas. The scene is the
// engine's (rocketstudio.design.scene, metres); this file keeps it as Path2D outlines in world coordinates, rebuilt only
// when the scene or the rotation changes, and draws each frame with one world-to-screen transform: zoom, pan, rotation
// about the axis (dial), rulers in the current length unit, hover (name and mass), click to select, CG and CP markers
// (UX-T3: CG blue circle with a cross, CP red circle with a dot), and a drag handle on the selected fin set's tip
// (span and sweep). Hit-testing uses the same Path2D objects (isPointInPath / isPointInStroke). Nothing is drawn unless
// something changed (UI_SPEC 10, A21). bench() measures throughput for verify_T13 P1 (ADR-013 decision 2).
import { h, icon, cssVar, clamp } from "../dom.js";

const FIN_KINDS = new Set(["trapezoid_fins", "elliptical_fins", "freeform_fins"]);
const RULER = 22;                     // px, top and left rulers

export function createView({ onSelect, onHover, onFinDrag, unit }) {
  const canvas = h("canvas.rd-canvas", { id: "rd-canvas", role: "img", "aria-label": "Side view of the rocket, to scale" });
  const hover = h("div.rd-hover", { hidden: true, role: "status", "aria-live": "off" });
  const wrap = h("div.rd-canvas-wrap", { tabindex: "0", id: "rd-view", "aria-label": "Rocket view: arrow keys pan, plus and minus zoom, 0 fits, "
    + "[ and ] rotate, B toggles the back view", "aria-describedby": "rd-view-help" }, canvas, hover,
  h("span", { id: "rd-view-help", hidden: true }, "Click a part to select it. Drag the round handle at a fin tip to change span and sweep."));
  const ctx = canvas.getContext("2d", { alpha: false });
  const V = { scene: null, sideById: new Map(), backById: new Map(), paths: [], back: false, phi: 0, scale: 100, ox: 0, oy: 0, fitted: false,
    sel: new Set(), hoverId: null, live: null, colors: null, dirty: true, w: 0, h: 0, dpr: 1, pan: null, handle: null, dragging: null,
    unit: unit || { symbol: "mm", factor: 1000 }, frames: 0, visible: true };

  // ------------------------------------------------------------------ scene
  function setScene(sc) {
    const whole = inView() && !V.dragging;                       // before the change: all of it in view, and no handle in the user's hand
    const other = !V.sideById.size || (sc.mode === "full" && !sc.side.some((it) => V.sideById.has(it.id)));      // no part in common: another rocket
    if (sc.mode === "full") {
      V.scene = { ...sc };
      V.sideById = new Map(sc.side.map((it) => [it.id, it]));
      V.backById = new Map(sc.back.map((it) => [it.id, it]));
    } else {
      if (!V.scene) return;
      for (const it of sc.side) V.sideById.set(it.id, it);
      for (const it of sc.back) V.backById.set(it.id, it);
      for (const id of sc.removed || []) { V.sideById.delete(id); V.backById.delete(id); }
      const order = sc.order || [...V.sideById.keys()];
      for (const id of [...V.sideById.keys()]) if (!order.includes(id)) V.sideById.delete(id);
      V.scene = { ...V.scene, ...sc, side: order.map((id) => V.sideById.get(id)).filter(Boolean), back: [...V.backById.values()] };
    }
    rebuild();
    // Fit for another rocket. For the same one, only when all of it was in view and its size changed a lot or it no longer fits (a booster behind
    // the last stage). A user who has zoomed in keeps the zoom, and nothing moves under a handle that is being dragged.
    const L = V.scene.length_m, R = V.scene.span_radius_m, far = (a, b, k) => Math.abs(a - b) > k * Math.max(a, b, 1e-3);
    if (!V.fitted || !V.fitSize || other || (whole && (far(L, V.fitSize[0], 0.25) || far(R, V.fitSize[1], 0.5) || !inView()))) fit();
    invalidate();
  }

  function rebuild() {
    V.paths = [];
    if (!V.scene) return;
    const c = Math.cos(V.phi), s = Math.sin(V.phi);
    if (!V.back) {
      for (const it of V.scene.side) {
        const p = new Path2D();
        for (const sh of it.shapes) {
          for (const [ly, lz] of sh.inst) {
            const off = ly * c - lz * s;
            const pts = sh.poly;
            p.moveTo(pts[0][0], pts[0][1] + off);
            for (let k = 1; k < pts.length; k++) p.lineTo(pts[k][0], pts[k][1] + off);
            p.closePath();
          }
        }
        for (const f of it.fins) {
          const ca = Math.cos(f.ang + V.phi);
          const base = f.ly * c - f.lz * s;
          const o = f.outline;
          p.moveTo(f.x0 + o[0][0], base + (f.r + o[0][1]) * ca);
          for (let k = 1; k < o.length; k++) p.lineTo(f.x0 + o[k][0], base + (f.r + o[k][1]) * ca);
          p.closePath();
        }
        V.paths.push({ id: it.id, kind: it.kind, type: it.type, path: p, hidden: it.hidden, color: it.color, opacity: it.opacity, item: it });
      }
    } else {
      for (const it of V.scene.back) {
        const p = new Path2D();
        for (const [ly, lz, ro, ri] of it.circles) {
          const x = ly * c - lz * s, y = ly * s + lz * c;
          p.moveTo(x + ro, y);
          p.arc(x, y, ro, 0, Math.PI * 2);
          if (ri > 0) { p.moveTo(x + ri, y); p.arc(x, y, ri, 0, Math.PI * 2, true); }
        }
        for (const f of it.fins) {
          const a = f.ang + V.phi, ca = Math.cos(a), sa = Math.sin(a), t = Math.max(f.thickness, 0) / 2;
          const bx = f.ly * c - f.lz * s, by = f.ly * s + f.lz * c;
          const pts = [[f.r, -t], [f.r + f.span, -t], [f.r + f.span, t], [f.r, t]].map(([u, v]) => [bx + u * ca - v * sa, by + u * sa + v * ca]);
          p.moveTo(pts[0][0], pts[0][1]);
          for (let k = 1; k < 4; k++) p.lineTo(pts[k][0], pts[k][1]);
          p.closePath();
        }
        V.paths.push({ id: it.id, kind: it.kind, type: it.type, path: p, hidden: it.hidden, item: it });
      }
      V.paths.sort((a, b) => (a.kind === "body") - (b.kind === "body"));
    }
    findHandle();
  }

  function findHandle() {
    V.handle = null;
    if (V.back || V.sel.size !== 1) return;
    const id = [...V.sel][0];
    const it = V.sideById.get(id);
    if (!it || !FIN_KINDS.has(it.type) || !it.fins.length) return;
    let best = null;
    for (const f of it.fins) { const ca = Math.cos(f.ang + V.phi); if (!best || ca > best.ca) best = { f, ca }; }
    if (best.ca < 0.2) return;                                   // no fin faces the viewer enough to drag
    const o = best.f.outline;
    const span = Math.max(...o.map((p) => p[1]));
    const tip = o.filter((p) => Math.abs(p[1] - span) <= span * 1e-9).sort((a, b) => a[0] - b[0])[0] || o[0];
    V.handle = { id, type: it.type, f: best.f, ca: best.ca, wx: best.f.x0 + tip[0], wy: (best.f.ly * Math.cos(V.phi) - best.f.lz * Math.sin(V.phi)) + (best.f.r + tip[1]) * best.ca,
      tipX: tip[0], span };
  }

  // ------------------------------------------------------------------ transform
  const toScreen = (x, y) => [V.ox + x * V.scale, V.oy - y * V.scale];
  const toWorld = (px, py) => [(px - V.ox) / V.scale, (V.oy - py) / V.scale];

  function inView() {                                          // the whole rocket lies inside the picture
    if (!V.scene || !V.w) return false;
    const R = V.scene.span_radius_m, [x0, y0] = toScreen(V.back ? -R : 0, R), [x1, y1] = toScreen(V.back ? R : V.scene.length_m, -R);
    return x0 >= RULER - 1 && y0 >= RULER - 1 && x1 <= V.w + 1 && y1 <= V.h + 1;
  }

  function fit() {
    if (!V.scene || !V.w) return;
    const pad = 28;
    if (!V.back) {
      const L = Math.max(V.scene.length_m, 1e-3), R = Math.max(V.scene.span_radius_m, 1e-3);
      V.scale = Math.min((V.w - RULER - 2 * pad) / L, (V.h - RULER - 2 * pad) / (2 * R));
      V.ox = RULER + pad + ((V.w - RULER - 2 * pad) - L * V.scale) / 2;
      V.oy = RULER + (V.h - RULER) / 2;
    } else {
      const R = Math.max(V.scene.span_radius_m, 1e-3);
      V.scale = Math.min(V.w - RULER - 2 * pad, V.h - RULER - 2 * pad) / (2 * R);
      V.ox = RULER + (V.w - RULER) / 2;
      V.oy = RULER + (V.h - RULER) / 2;
    }
    V.fitted = true;
    V.fitSize = [V.scene.length_m, V.scene.span_radius_m];
    invalidate();
  }

  function zoomAt(px, py, f) {
    const [wx, wy] = toWorld(px, py);
    V.scale = clamp(V.scale * f, 2, 2e6);
    V.ox = px - wx * V.scale;
    V.oy = py + wy * V.scale;
    findHandle();
    invalidate();
  }

  function resize() {
    const r = wrap.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    if (!r.width || !r.height) return;
    const changed = Math.round(r.width * dpr) !== canvas.width || Math.round(r.height * dpr) !== canvas.height;
    V.w = r.width; V.h = r.height; V.dpr = dpr;
    if (changed) { canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr); }
    if (!V.fitted) fit();
    invalidate();
  }

  // ------------------------------------------------------------------ colours (tokens, re-read on theme change)
  function readColors() {
    V.colors = { bg: cssVar("--surface-1"), grid: cssVar("--plot-grid"), ruler: cssVar("--surface-2"), rulerText: cssVar("--text-muted"),
      text: cssVar("--text"), body: cssVar("--surface-3"), line: cssVar("--text-muted"), structure: cssVar("--dom-structure"),
      recovery: cssVar("--dom-recovery"), sel: cssVar("--drw-select") || cssVar("--accent"), accent: cssVar("--accent"), cg: cssVar("--dom-cg"),
      cp: cssVar("--dom-cp"), motor: cssVar("--drw-case") || cssVar("--warning"), axis: cssVar("--drw-axis") || cssVar("--border-strong"),
      fontUi: cssVar("--font-ui") || "sans-serif", fontMono: cssVar("--font-mono") || "monospace" };
    invalidate();
  }

  // ------------------------------------------------------------------ draw
  function invalidate() {
    V.dirty = true;
    if (!V.raf) V.raf = requestAnimationFrame(() => { V.raf = 0; if (V.dirty && V.visible) draw(); });
  }

  function niceStep(raw) {
    const p = Math.pow(10, Math.floor(Math.log10(raw)));
    const m = raw / p;
    return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p;
  }

  function draw() {
    V.dirty = false;
    V.frames++;
    if (!V.colors) readColors();
    const C = V.colors;
    const d = V.dpr;
    ctx.setTransform(d, 0, 0, d, 0, 0);
    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, V.w, V.h);
    if (!V.scene) return;
    // axis
    ctx.strokeStyle = C.axis;
    ctx.lineWidth = 1;
    ctx.setLineDash([6, 4]);
    ctx.beginPath();
    if (!V.back) { ctx.moveTo(RULER, V.oy); ctx.lineTo(V.w, V.oy); } else { ctx.moveTo(V.ox, RULER); ctx.lineTo(V.ox, V.h); ctx.moveTo(RULER, V.oy); ctx.lineTo(V.w, V.oy); }
    ctx.stroke();
    ctx.setLineDash([]);
    // parts, in world coordinates (y up)
    ctx.setTransform(d * V.scale, 0, 0, -d * V.scale, d * V.ox, d * V.oy);
    const lw = 1.25 / V.scale;
    for (const P of V.paths) {
      if (P.hidden) continue;
      const selected = V.sel.has(P.id), hov = V.hoverId === P.id;
      const k = P.kind;
      ctx.globalAlpha = P.opacity == null ? 1 : P.opacity;
      if (k === "body" || k === "fin" || k === "lug") {
        ctx.fillStyle = P.color || C.body;
        ctx.fill(P.path, "evenodd");
        ctx.strokeStyle = selected ? C.sel : (hov ? C.accent : C.structure || C.line);
        ctx.lineWidth = (selected ? 2.5 : hov ? 2 : 1.25) / V.scale;
        ctx.setLineDash([]);
        ctx.stroke(P.path);
      } else {
        ctx.strokeStyle = selected ? C.sel : hov ? C.accent : (k === "recovery" ? C.recovery : k === "motor" ? C.motor : C.line);
        ctx.lineWidth = (selected ? 2.25 : 1) / V.scale;
        ctx.setLineDash(k === "motor" ? [] : [4 / V.scale, 3 / V.scale]);
        if (k === "motor") { ctx.fillStyle = C.motor; ctx.globalAlpha = 0.35; ctx.fill(P.path); ctx.globalAlpha = 1; }
        ctx.stroke(P.path);
      }
    }
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);
    void lw;
    ctx.setTransform(d, 0, 0, d, 0, 0);
    if (!V.back) drawMarkers(C);
    if (V.handle) {
      const [hx, hy] = toScreen(V.handle.wx, V.handle.wy);
      ctx.fillStyle = C.bg; ctx.strokeStyle = C.sel; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(hx, hy, 6, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    }
    drawRulers(C);
  }

  function drawMarkers(C) {
    const L = V.live;
    if (!L) return;
    const y = V.oy;
    const mark = (x, color, cross) => {
      const [px] = toScreen(x, 0);
      ctx.lineWidth = 2;
      ctx.strokeStyle = color;
      ctx.fillStyle = C.bg;
      ctx.beginPath(); ctx.arc(px, y, 8, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.beginPath();
      if (cross) { ctx.moveTo(px - 8, y); ctx.lineTo(px + 8, y); ctx.moveTo(px, y - 8); ctx.lineTo(px, y + 8); ctx.stroke(); }
      else { ctx.fillStyle = color; ctx.arc(px, y, 2.6, 0, Math.PI * 2); ctx.fill(); }
      ctx.fillStyle = color;
      ctx.font = `600 11px ${C.fontUi}`;
      ctx.textAlign = "center";
      ctx.fillText(cross ? "CG" : "CP", px, y - 13);
    };
    if (Number.isFinite(L.cg_x_m)) mark(L.cg_x_m, C.cg, true);
    if (Number.isFinite(L.cp_x_m)) mark(L.cp_x_m, C.cp, false);
  }

  function drawRulers(C) {
    const f = V.unit.factor;
    ctx.fillStyle = C.ruler;
    ctx.fillRect(0, 0, V.w, RULER);
    ctx.fillRect(0, 0, RULER, V.h);
    ctx.strokeStyle = C.grid;
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(0, RULER + 0.5); ctx.lineTo(V.w, RULER + 0.5); ctx.moveTo(RULER + 0.5, 0); ctx.lineTo(RULER + 0.5, V.h); ctx.stroke();
    ctx.fillStyle = C.rulerText;
    ctx.strokeStyle = C.rulerText;
    ctx.font = `10px ${C.fontMono}`;
    const step = niceStep(70 / (V.scale / f)) ;                      // display units per major tick
    const tick = (wx0, wx1, horiz) => {
      if (!(step > 0) || !Number.isFinite(wx0) || !Number.isFinite(wx1)) return;
      const i0 = Math.ceil(wx0 * f / step), i1 = Math.floor((wx1 * f + 1e-9) / step);
      ctx.beginPath();
      for (let i = i0; i <= i1 && i - i0 < 400; i++) {        // bounded: v = i * step, never an accumulating sum
        const v = i * step;
        const w = v / f;
        if (horiz) {
          const [px] = toScreen(w, 0);
          if (px < RULER) continue;
          ctx.moveTo(px + 0.5, RULER); ctx.lineTo(px + 0.5, RULER - 7);
          ctx.textAlign = "left"; ctx.fillText(fmtTick(v), px + 3, 11);
        } else {
          const [, py] = toScreen(0, w);
          if (py < RULER) continue;
          ctx.moveTo(RULER, py + 0.5); ctx.lineTo(RULER - 7, py + 0.5);
          ctx.save(); ctx.translate(11, py - 3); ctx.rotate(-Math.PI / 2); ctx.textAlign = "left"; ctx.fillText(fmtTick(v), 0, 0); ctx.restore();
        }
      }
      ctx.stroke();
    };
    const [x0] = toWorld(RULER, 0), [x1] = toWorld(V.w, 0);
    tick(x0, x1, true);
    const [, ya] = toWorld(0, V.h), [, yb] = toWorld(0, RULER);
    tick(ya, yb, false);
    ctx.fillStyle = C.rulerText;
    ctx.textAlign = "center";
    ctx.fillText(V.unit.symbol, RULER / 2, 14);
  }

  function fmtTick(v) {
    const r = Math.abs(v) < 1e-9 ? 0 : v;
    return Math.abs(r) >= 1000 || Number.isInteger(r) ? String(Math.round(r)) : String(+r.toPrecision(4));
  }

  // ------------------------------------------------------------------ hit-testing
  function hit(px, py) {
    const d = V.dpr;
    ctx.setTransform(d * V.scale, 0, 0, -d * V.scale, d * V.ox, d * V.oy);
    ctx.lineWidth = 6 / V.scale;
    let found = null;
    for (let i = V.paths.length - 1; i >= 0; i--) {
      const P = V.paths[i];
      if (P.hidden) continue;
      if (ctx.isPointInPath(P.path, px * d, py * d, "evenodd") || ctx.isPointInStroke(P.path, px * d, py * d)) {
        if (!found || (P.kind === "fin" && found.kind !== "fin") || (found.kind === "body" && P.kind !== "body")) found = P;
        if (P.kind === "fin" || P.kind === "lug") break;
      }
    }
    ctx.setTransform(d, 0, 0, d, 0, 0);
    return found;
  }

  function onHandle(px, py) {
    if (!V.handle) return false;
    const [hx, hy] = toScreen(V.handle.wx, V.handle.wy);
    return Math.hypot(px - hx, py - hy) <= 9;
  }

  const local = (e) => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };

  canvas.addEventListener("pointerdown", (e) => {
    const [px, py] = local(e);
    canvas.setPointerCapture(e.pointerId);
    if (e.button === 0 && onHandle(px, py)) {
      V.dragging = { x0: px, y0: py, h: { ...V.handle }, id: V.handle.id, phase: "start" };
      onFinDrag(V.handle.id, null, "start");
      return;
    }
    if (e.button === 1 || e.button === 0) V.pan = { x: px, y: py, ox: V.ox, oy: V.oy, moved: false, button: e.button, ctrl: e.ctrlKey || e.metaKey || e.shiftKey };
  });
  canvas.addEventListener("pointermove", (e) => {
    const [px, py] = local(e);
    if (V.dragging) {
      const D = V.dragging, Hh = D.h;
      const dyw = (D.y0 - py) / V.scale, dxw = (px - D.x0) / V.scale;
      const span = Math.max(1e-4, Hh.span + dyw / Hh.ca);
      const sweep = Hh.tipX + dxw;
      onFinDrag(D.id, { span_m: span, sweep_m: sweep, t_input: e.timeStamp || performance.now() }, "move");
      return;
    }
    if (V.pan) {
      const dx = px - V.pan.x, dy = py - V.pan.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) V.pan.moved = true;
      if (V.pan.moved) { V.ox = V.pan.ox + dx; V.oy = V.pan.oy + dy; canvas.classList.add("panning"); findHandle(); invalidate(); }
      return;
    }
    const overHandle = onHandle(px, py);
    const P = overHandle ? null : hit(px, py);
    canvas.classList.toggle("over-handle", overHandle);
    canvas.classList.toggle("over-part", !!P);
    const id = P ? P.id : null;
    if (id !== V.hoverId) { V.hoverId = id; invalidate(); }
    if (P && P.item) {
      hover.hidden = false;
      hover.replaceChildren(onHover(P.item));
      hover.style.left = `${Math.min(px + 14, V.w - 180)}px`;
      hover.style.top = `${Math.max(py - 30, RULER + 2)}px`;
    } else hover.hidden = true;
  });
  const end = (e) => {
    if (V.dragging) { onFinDrag(V.dragging.id, null, "end"); V.dragging = null; return; }
    if (V.pan) {
      const moved = V.pan.moved, multi = V.pan.ctrl;
      V.pan = null;
      canvas.classList.remove("panning");
      if (!moved && e.type === "pointerup") {
        const [px, py] = local(e);
        const P = hit(px, py);
        onSelect(P ? P.id : null, multi);
      }
    }
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("pointerleave", () => { hover.hidden = true; if (V.hoverId) { V.hoverId = null; invalidate(); } });
  canvas.addEventListener("wheel", (e) => { e.preventDefault(); const [px, py] = local(e); zoomAt(px, py, Math.exp(-e.deltaY * 0.0015)); }, { passive: false });
  wrap.addEventListener("keydown", (e) => {
    if (e.target !== wrap) return;
    const step = 40;
    const k = e.key;
    let used = true;
    if (k === "ArrowLeft") V.ox += step; else if (k === "ArrowRight") V.ox -= step;
    else if (k === "ArrowUp") V.oy += step; else if (k === "ArrowDown") V.oy -= step;
    else if (k === "+" || k === "=") zoomAt(V.w / 2, V.h / 2, 1.25);
    else if (k === "-" || k === "_") zoomAt(V.w / 2, V.h / 2, 0.8);
    else if (k === "0") fit();
    else if (k === "]" || k === "[") setPhi(V.phi + (k === "]" ? 1 : -1) * Math.PI / 12);
    else if (k === "b" || k === "B") setBack(!V.back);
    else used = false;
    if (used) { e.preventDefault(); findHandle(); invalidate(); }
  });

  // ------------------------------------------------------------------ public
  function setPhi(p) { V.phi = ((p % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI); rebuild(); invalidate(); if (V.onPhi) V.onPhi(V.phi); }
  function setBack(b) { V.back = !!b; rebuild(); V.fitted = false; fit(); if (V.onBack) V.onBack(V.back); }
  function setSelection(ids) { V.sel = new Set(ids); findHandle(); invalidate(); }
  function setLive(L) { V.live = L; invalidate(); }
  function setUnit(u) { V.unit = u; invalidate(); }

  /** verify_T13 P1: frames per second with a full redraw of a changed view and a one-pixel read-back per frame (the
   *  GPU must finish each frame before the next starts), for `seconds`; and the display-paced rate over rAF. */
  async function bench(seconds = 3, readback = true) {
    const t0 = performance.now();
    let n = 0, last = null, differ = false;
    const p0 = { ox: V.ox, oy: V.oy, scale: V.scale, phi: V.phi };
    while (performance.now() - t0 < seconds * 1000) {
      const k = n++;
      V.ox = p0.ox + 40 * Math.sin(k / 9);
      V.scale = p0.scale * (1 + 0.15 * Math.sin(k / 13));
      V.phi = (p0.phi + k * 0.03) % (2 * Math.PI);
      V.hoverId = V.paths.length ? V.paths[k % V.paths.length].id : null;
      rebuild();
      draw();
      if (readback) {
        const px = ctx.getImageData((k * 7) % Math.max(1, canvas.width - 1), Math.floor(canvas.height / 2), 1, 1).data;
        const sig = px[0] + px[1] * 256 + px[2] * 65536;
        if (last !== null && sig !== last) differ = true;
        last = sig;
      } else differ = true;
      if (k % 20 === 19) await new Promise((r) => setTimeout(r, 0));     // keep the page alive
    }
    const secs = (performance.now() - t0) / 1000;
    // display-paced rate (rAF), reported beside the throughput, not the threshold
    let m = 0;
    const r0 = performance.now();
    await new Promise((res) => {
      const step = () => { m++; V.phi = (V.phi + 0.03) % (2 * Math.PI); rebuild(); draw(); if (performance.now() - r0 < 1500) requestAnimationFrame(step); else res(); };
      requestAnimationFrame(step);
    });
    const rafFps = m / ((performance.now() - r0) / 1000);
    Object.assign(V, p0, { hoverId: null });
    rebuild();
    invalidate();
    return { fps: n / secs, frames: n, seconds: secs, frames_differ: differ, readback_each_frame: readback, raf_fps: rafFps,
      components: V.scene ? V.scene.components : 0, items: V.paths.length };
  }

  new ResizeObserver(resize).observe(wrap);
  return { el: wrap, canvas, setScene, setSelection, setLive, setUnit, setPhi, setBack, fit, inView, invalidate, readColors, bench, V,
    setVisible: (v) => { V.visible = v; if (v) invalidate(); }, toScreen, hit, handle: () => V.handle && { ...V.handle, screen: toScreen(V.handle.wx, V.handle.wy) } };
}
