// The flow field picture of Flowfield Studio (T28; UX-CF2, CFD-06). FieldPainter draws one quantity with WebGL 2: two triangles per cell, placed by the vertex shader from a texture with the cells'
// corners, coloured from a texture with the values, so that a new field or a new colour scale costs one upload. drawFrame draws what lies over it on an ordinary canvas: walls, centre line,
// scales, streamlines, the probe. createViewer puts both on the page with mouse and keyboard; picture.js uses the same two for the saved picture.
//
// Places are metres: x along the axis from the throat (round a rocket's body: from the tip of its nose), r from the axis (negative in the mirrored half). A mesh with an `outline` (T29: the port
// of a motor, a rocket's body) brings the lines to draw round its gas; without one they are the mesh's own: a nozzle with its plume.
import { h, cssVar, clamp, announce } from "../dom.js";
import { sample as colourAt } from "../components/colormap.js";

const VS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
uniform sampler2D u_node, u_cell; uniform ivec2 u_n; uniform vec2 u_mid, u_scale;
out float v_q; flat out float v_flat;
const ivec2 K[6] = ivec2[6](ivec2(0,0), ivec2(1,0), ivec2(1,1), ivec2(0,0), ivec2(1,1), ivec2(0,1));
void main() {
  int k = gl_VertexID / 6; ivec2 c = ivec2(k % u_n.x, k / u_n.x);
  float q = texelFetch(u_cell, c, 0).r;
  if (q < -1e37) { gl_Position = vec4(2., 2., 2., 1.); return; }
  ivec2 n = c + K[gl_VertexID % 6];
  vec2 p = texelFetch(u_node, n, 0).rg;
  if (gl_InstanceID == 1) p.y = -p.y;
  float s = 0., w = 0.;                                      // the corner's value: the mean of the cells round it
  for (int a = -1; a < 1; a++) for (int b = -1; b < 1; b++) {
    ivec2 e = n + ivec2(a, b);
    if (e.x < 0 || e.y < 0 || e.x >= u_n.x || e.y >= u_n.y) continue;
    float v = texelFetch(u_cell, e, 0).r;
    if (v > -1e37) { s += v; w += 1.; }
  }
  v_q = s / w; v_flat = q;
  gl_Position = vec4((p - u_mid) * u_scale, 0., 1.);
}`;
const FS = `#version 300 es
precision highp float;
in float v_q; flat in float v_flat; uniform sampler2D u_map; uniform vec2 u_range; uniform int u_smooth; out vec4 o;
void main() {
  float t = clamp(((u_smooth == 1 ? v_q : v_flat) - u_range.x) / (u_range.y - u_range.x), 0., 1.);
  o = vec4(texture(u_map, vec2((t * 255. + .5) / 256., .5)).rgb, 1.);
}`;
const VS_LINES = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D;
uniform sampler2D u_node, u_cell; uniform ivec2 u_n, u_step; uniform vec2 u_mid, u_scale;
bool gas(ivec2 c) { return c.x >= 0 && c.y >= 0 && c.x < u_n.x && c.y < u_n.y && texelFetch(u_cell, c, 0).r > -1e37; }
void main() {
  int s = gl_VertexID / 2, e = gl_VertexID % 2, along = u_n.x * (u_n.y + 1); ivec2 n; bool on;
  if (s < along) { ivec2 a = ivec2(s % u_n.x, s / u_n.x); on = a.y % u_step.y == 0 && (gas(a) || gas(a - ivec2(0, 1))); n = a + ivec2(e, 0); }
  else { s -= along; ivec2 a = ivec2(s % (u_n.x + 1), s / (u_n.x + 1)); on = a.x % u_step.x == 0 && (gas(a) || gas(a - ivec2(1, 0))); n = a + ivec2(0, e); }
  vec2 p = texelFetch(u_node, n, 0).rg;
  if (gl_InstanceID == 1) p.y = -p.y;
  gl_Position = on ? vec4((p - u_mid) * u_scale, 0., 1.) : vec4(2., 2., 2., 1.);
}`;
const FS_LINES = `#version 300 es
precision highp float; uniform vec4 u_colour; out vec4 o; void main() { o = u_colour; }`;
const EMPTY = -3e38;

export class FieldPainter {
  constructor(canvas) {
    this.canvas = canvas;
    performance.mark(`diag painter ${canvas.parentElement && canvas.parentElement.id}`);
    const gl = this.gl = canvas.getContext("webgl2", { alpha: true, antialias: true, premultipliedAlpha: true, powerPreference: "low-power" });
    if (!gl) throw new Error("this web view offers no WebGL 2, which the flow field's picture needs");
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.lost = true; });
    canvas.addEventListener("webglcontextrestored", () => { this.lost = false; this.make(); if (this.last) { this.mesh(this.last.mesh); if (this.last.values) this.field(this.last.values, this.last.log); this.colours(this.last.map, this.last.reverse); } if (this.onRestored) this.onRestored(); });
    this.last = null;
    this.make();
    performance.mark("diag painter made");
  }

  make() {
    const gl = this.gl;
    const program = (vs, fs) => {
      const p = gl.createProgram();
      for (const [type, text] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, text); gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
        gl.attachShader(p, s);
      }
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p));
      const at = {};
      for (let k = 0, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS) || 0; k < n; k++) { const u = gl.getActiveUniform(p, k); at[u.name] = gl.getUniformLocation(p, u.name); }
      return { p, at };
    };
    this.cells = program(VS, FS);
    this.lines = program(VS_LINES, FS_LINES);
    this.vao = gl.createVertexArray();
    const texture = (filter) => { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, filter], [gl.TEXTURE_MAG_FILTER, filter], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v); return t; };
    this.tex = { node: texture(gl.NEAREST), cell: texture(gl.NEAREST), map: texture(gl.LINEAR) };
  }

  /** {columns, rows, nodes: x and r of every corner in metres, there: 1 where a cell holds gas}. */
  mesh(m) {
    const gl = this.gl;
    this.last = { ...(this.last || {}), mesh: m, values: null };
    gl.bindTexture(gl.TEXTURE_2D, this.tex.node);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG32F, m.columns + 1, m.rows + 1, 0, gl.RG, gl.FLOAT, m.nodes);
  }

  /** One value per cell; `log`: the colour scale runs over the powers of ten. */
  field(values, log = false) {
    const gl = this.gl, { mesh: m } = this.last, a = new Float32Array(values.length);
    for (let k = 0; k < a.length; k++) a[k] = !m.there[k] ? EMPTY : log ? Math.log10(Math.max(values[k], 1e-30)) : values[k];
    Object.assign(this.last, { values, log });
    gl.bindTexture(gl.TEXTURE_2D, this.tex.cell);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, m.columns, m.rows, 0, gl.RED, gl.FLOAT, a);
  }

  colours(map, reverse = false) {
    const gl = this.gl, a = new Uint8Array(1024);
    this.last = { ...(this.last || {}), map, reverse };
    for (let k = 0; k < 256; k++) { const c = colourAt(map, k / 255, reverse); a.set([c[0], c[1], c[2], 255], 4 * k); }
    gl.bindTexture(gl.TEXTURE_2D, this.tex.map);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, a);
  }

  /** view: {x, r, scale}: the middle of the picture in metres and its pixels per metre; box: [left, top, width, height] in pixels of the canvas; range: [low, high] of the scale. */
  draw(view, box, { range, mirror = true, smooth = true, lines = null } = {}) {
    const gl = this.gl, m = this.last && this.last.mesh;
    if (this.lost) return;
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.disable(gl.SCISSOR_TEST);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    if (!m || !this.last.values) return;
    const [L, T, W, H] = box.map(Math.round), low = this.last.log ? range.map((v) => Math.log10(Math.max(v, 1e-30))) : range;
    gl.viewport(L, this.canvas.height - T - H, W, H);
    gl.enable(gl.SCISSOR_TEST);
    gl.scissor(L, this.canvas.height - T - H, W, H);
    gl.bindVertexArray(this.vao);
    [this.tex.node, this.tex.cell, this.tex.map].forEach((t, k) => { gl.activeTexture(gl.TEXTURE0 + k); gl.bindTexture(gl.TEXTURE_2D, t); });
    const set = ({ p, at }) => { gl.useProgram(p); gl.uniform1i(at.u_node, 0); gl.uniform1i(at.u_cell, 1); gl.uniform2i(at.u_n, m.columns, m.rows); gl.uniform2f(at.u_mid, view.x, view.r); gl.uniform2f(at.u_scale, (2 * view.scale) / W, (2 * view.scale) / H); };
    set(this.cells);
    gl.uniform1i(this.cells.at.u_map, 2);
    gl.uniform2f(this.cells.at.u_range, low[0], low[1] > low[0] ? low[1] : low[0] + 1e-9);
    gl.uniform1i(this.cells.at.u_smooth, smooth ? 1 : 0);
    gl.disable(gl.BLEND);
    gl.drawArraysInstanced(gl.TRIANGLES, 0, 6 * m.columns * m.rows, mirror ? 2 : 1);
    if (lines) {
      set(this.lines);
      gl.uniform2i(this.lines.at.u_step, lines.step[0], lines.step[1]);
      gl.uniform4fv(this.lines.at.u_colour, lines.colour);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.drawArraysInstanced(gl.LINES, 0, 2 * (m.columns * (m.rows + 1) + (m.columns + 1) * m.rows), mirror ? 2 : 1);
    }
    gl.activeTexture(gl.TEXTURE0);
  }

  destroy() { const x = this.gl.getExtension("WEBGL_lose_context"); if (x) x.loseContext(); }
}

// ----------------------------------------------------------------------------- places and the cell under the pointer

/** [x0, x1, r1]: ends of the domain and its outer radius, metres. */
const extents = new WeakMap();
export function extent(m) {
  if (extents.has(m)) return extents.get(m);
  const w = m.columns + 1, last = 2 * (m.rows * w);
  let r = 0;
  for (let i = 0; i < w; i++) for (let j = m.rows; j >= 0; j--) { const c = Math.min(i, m.columns - 1), row = Math.max(j - 1, 0); if (m.there[row * m.columns + c]) { r = Math.max(r, m.nodes[2 * (j * w + i) + 1]); break; } }
  extents.set(m, [m.nodes[0], m.nodes[last + 2 * m.columns], r]);
  return extents.get(m);
}

/** Index of the cell at a place, or -1 outside the gas. The columns of the mesh are upright, so two searches find it. */
export function cellAt(m, x, r) {
  const w = m.columns + 1, X = (i) => m.nodes[2 * i], y = Math.abs(r);
  if (!(x >= X(0) && x <= X(m.columns))) return -1;
  let a = 0, b = m.columns;
  while (b - a > 1) { const k = (a + b) >> 1; if (X(k) <= x) a = k; else b = k; }
  const f = (x - X(a)) / (X(a + 1) - X(a)), R = (j) => { const k = 2 * (j * w + a) + 1; return m.nodes[k] + f * (m.nodes[k + 2] - m.nodes[k]); };
  if (y > R(m.rows) || y < R(0)) return -1;                                       // outside the mesh, or inside the body the air flows round
  let lo = 0, hi = m.rows;
  while (hi - lo > 1) { const k = (lo + hi) >> 1; if (R(k) <= y) lo = k; else hi = k; }
  const c = lo * m.columns + a;
  return m.there[c] ? c : -1;
}

// ----------------------------------------------------------------------------- what lies over the field

/** Round steps between two numbers: about n of them. */
export function ticks(lo, hi, n) {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const raw = span / Math.max(1, n), p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((k) => k * p).find((s) => s >= raw * 0.999), out = [];
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + 1e-9 * span; k++) out.push(+(k * step).toPrecision(12));
  return out;
}

export const themeInk = () => ({ ink: cssVar("--text"), soft: cssVar("--text-muted"), ground: cssVar("--surface-1"), accent: cssVar("--accent"), warn: cssVar("--warning"), font: cssVar("--font-ui") || "sans-serif" });

/** Walls, centre line, scales, streamlines, probe and line. length: {per_m, unit} of the shown length unit. */
export function drawFrame(ctx, m, view, box, { ink, length, mirror = true, streams = null, probe = null, line = null, mark = null, k = 1 }) {
  const [L, T, W, H] = box, px = (x) => L + W / 2 + (x - view.x) * view.scale, py = (r) => T + H / 2 - (r - view.r) * view.scale;
  const w = m.columns + 1, sides = mirror ? [1, -1] : [1];
  ctx.save();
  ctx.beginPath(); ctx.rect(L, T, W, H); ctx.clip();
  if (streams) {
    ctx.lineWidth = 1.2 * k;
    for (const s of sides) streams.forEach((pts, j) => {
      ctx.beginPath();
      pts.forEach(([x, r], i) => (i ? ctx.lineTo(px(x), py(s * r)) : ctx.moveTo(px(x), py(s * r))));
      ctx.strokeStyle = "rgba(0, 0, 0, .45)"; ctx.lineWidth = 2.4 * k; ctx.stroke();        // dark under light: seen on every colour
      ctx.strokeStyle = "rgba(255, 255, 255, .92)"; ctx.lineWidth = k; ctx.stroke();
      const i = Math.floor(pts.length * [0.3, 0.52, 0.74, 0.92][j % 4]);                       // one arrow head on each line, not all in one place
      if (i > 1) {
        const [ax, ay] = [px(pts[i - 1][0]), py(s * pts[i - 1][1])], [bx, by] = [px(pts[i][0]), py(s * pts[i][1])], t = Math.atan2(by - ay, bx - ax), q = 6 * k;
        ctx.beginPath(); ctx.moveTo(bx + q * Math.cos(t), by + q * Math.sin(t)); ctx.lineTo(bx + q * Math.cos(t + 2.5), by + q * Math.sin(t + 2.5)); ctx.lineTo(bx + q * Math.cos(t - 2.5), by + q * Math.sin(t - 2.5)); ctx.closePath();
        ctx.fillStyle = "#fff"; ctx.strokeStyle = "rgba(0, 0, 0, .7)"; ctx.lineWidth = k; ctx.fill(); ctx.stroke();
      }
    });
  }
  ctx.strokeStyle = ink.ink; ctx.lineWidth = 2.4 * k; ctx.lineJoin = "round";                   // the wall
  if (m.outline) drawOutline(ctx, m.outline, sides, px, py, ink, k);
  else for (const s of sides) {
    ctx.beginPath();
    for (let i = 0; i <= m.exit_column; i++) { const n = 2 * (m.wall_row * w + i); (i ? ctx.lineTo : ctx.moveTo).call(ctx, px(m.nodes[n]), py(s * m.nodes[n + 1])); }
    ctx.stroke();
  }
  ctx.strokeStyle = "rgba(255, 255, 255, .75)"; ctx.lineWidth = k;
  if (mirror) { ctx.setLineDash([12 * k, 4 * k, 2 * k, 4 * k]); ctx.beginPath(); ctx.moveTo(L, py(0)); ctx.lineTo(L + W, py(0)); ctx.stroke(); ctx.setLineDash([]); }
  if (mark) for (const s of sides) {                                                              // where the flow may leave the wall
    const x = px(mark.x_m), y = py(s * mark.r_m), q = 8 * k;
    ctx.beginPath(); ctx.moveTo(x, y - s * 3 * k); ctx.lineTo(x - q * 0.7, y - s * (3 * k + q * 1.4)); ctx.lineTo(x + q * 0.7, y - s * (3 * k + q * 1.4)); ctx.closePath();
    ctx.fillStyle = ink.warn; ctx.strokeStyle = ink.ground; ctx.lineWidth = 1.5 * k; ctx.fill(); ctx.stroke();
  }
  const twice = (path, a, b) => { ctx.lineWidth = b * k + 2 * k; ctx.strokeStyle = "rgba(0, 0, 0, .75)"; path(); ctx.stroke(); ctx.lineWidth = b * k; ctx.strokeStyle = a; path(); ctx.stroke(); };
  if (line) {
    const [a, b] = line;
    twice(() => { ctx.beginPath(); ctx.moveTo(px(a[0]), py(a[1])); ctx.lineTo(px(b[0]), py(b[1])); }, "#fff", 1.6);
    for (const [q, name] of [[a, "A"], [b, "B"]]) { twice(() => { ctx.beginPath(); ctx.arc(px(q[0]), py(q[1]), 4 * k, 0, 7); }, "#fff", 1.6); if (px(q[0]) <= L + W && py(q[1]) >= T) label(name, Math.min(px(q[0]) + 8 * k, L + W - 14 * k), Math.max(py(q[1]) - 8 * k, T + 14 * k)); }
  }
  if (probe) { const x = px(probe[0]), y = py(probe[1]); twice(() => { ctx.beginPath(); ctx.arc(x, y, 6 * k, 0, 7); ctx.moveTo(x - 11 * k, y); ctx.lineTo(x - 3 * k, y); ctx.moveTo(x + 3 * k, y); ctx.lineTo(x + 11 * k, y); ctx.moveTo(x, y - 11 * k); ctx.lineTo(x, y - 3 * k); ctx.moveTo(x, y + 3 * k); ctx.lineTo(x, y + 11 * k); }, "#fff", 1.6); }
  ctx.restore();
  function label(t, x, y) { ctx.font = `600 ${12 * k}px ${ink.font}`; ctx.lineWidth = 3 * k; ctx.strokeStyle = "rgba(0, 0, 0, .75)"; ctx.strokeText(t, x, y); ctx.fillStyle = "#fff"; ctx.fillText(t, x, y); }
  // scales on the left and below
  ctx.save();
  ctx.strokeStyle = ink.soft; ctx.fillStyle = ink.soft; ctx.lineWidth = k;
  ctx.strokeRect(L + 0.5, T + 0.5, W - 1, H - 1);
  ctx.font = `${11 * k}px ${ink.font}`;
  const f = length.per_m, X = (p) => ((p - L - W / 2) / view.scale + view.x) * f, R = (p) => (view.r - (p - T - H / 2) / view.scale) * f, say = (v) => String(+v.toPrecision(6));
  ctx.textAlign = "center"; ctx.textBaseline = "top";
  let last = -1e9;
  for (const v of ticks(X(L), X(L + W), W / (90 * k))) { const p = px(v / f), t = say(v), half = ctx.measureText(t).width / 2; ctx.beginPath(); ctx.moveTo(p, T + H); ctx.lineTo(p, T + H + 4 * k); ctx.stroke(); if (p - half > last + 6 * k && p + half < L + W + 6 * k) { ctx.fillText(t, p, T + H + 6 * k); last = p + half; } }
  ctx.textAlign = "right"; ctx.textBaseline = "middle";
  for (const v of ticks(R(T + H), R(T), H / (48 * k))) { const p = py(v / f); ctx.beginPath(); ctx.moveTo(L - 4 * k, p); ctx.lineTo(L, p); ctx.stroke(); if (p > T + 5 * k && p < T + H - 4 * k) ctx.fillText(say(Math.abs(v)), L - 6 * k, p); }
  ctx.textAlign = "center"; ctx.textBaseline = "bottom";
  ctx.fillText(`Distance from the ${m.watch === "body" ? "nose tip" : "throat"} (${length.unit})`, L + W / 2, T + H + 36 * k);
  ctx.translate(L - 46 * k, T + H / 2); ctx.rotate(-Math.PI / 2); ctx.textBaseline = "top";
  ctx.fillText(`Radius (${length.unit})`, 0, -2 * k);
  ctx.restore();
}

/** The lines round a mesh of T29: {kind: "wall", "grain", "body" or "sting", points: [[x, r], ...]} in metres. Propellant and body are filled, propellant with hatching; the sting behind a body is not part of it: dashed. */
function drawOutline(ctx, outline, sides, px, py, ink, k) {
  for (const s of sides) for (const { kind, points } of outline) {
    const path = (n = points.length) => { ctx.beginPath(); points.slice(0, n).forEach(([x, r], i) => (i ? ctx.lineTo : ctx.moveTo).call(ctx, px(x), py(s * r))); };
    ctx.save();
    ctx.lineWidth = 2.4 * k; ctx.strokeStyle = ink.ink;
    if (kind === "grain" || kind === "body") {
      path(); ctx.closePath();
      ctx.fillStyle = ink.ground; ctx.fill();
      if (kind === "grain") {
        const [a, b] = [points[0], points[2]], [x0, x1] = [px(a[0]), px(b[0])], [y0, y1] = [py(s * a[1]), py(s * b[1])].sort((p, q) => p - q), d = 9 * k, H = y1 - y0;
        ctx.save(); ctx.clip(); ctx.strokeStyle = ink.soft; ctx.lineWidth = k; ctx.beginPath();
        const from = Math.max(x0 - H, -H), to = Math.min(x1, ctx.canvas.width);                    // only the hatching that can be seen
        for (let x = from - ((from % d) + d) % d; x < to; x += d) { ctx.moveTo(x, y1); ctx.lineTo(x + H, y0); }
        ctx.stroke(); ctx.restore();
        ctx.lineWidth = 1.4 * k;
      }
      path(kind === "body" ? points.length - 1 : points.length);                                   // a body: its skin and its base, not the axis
      if (kind === "grain") ctx.closePath();
      ctx.stroke();
    } else {
      if (kind === "sting") { ctx.setLineDash([7 * k, 5 * k]); ctx.lineWidth = 1.4 * k; ctx.strokeStyle = ink.soft; }
      path(); ctx.stroke();
    }
    ctx.restore();
  }
}
export const MARGIN = { left: 52, right: 10, top: 8, bottom: 38 };

/** The view that shows [x0, x1] x [r0, r1] in a box. */
export function fitView([x0, x1, r0, r1], W, H, pad = 1.03) {
  return { x: 0.5 * (x0 + x1), r: 0.5 * (r0 + r1), scale: Math.min(W / ((x1 - x0) * pad), H / ((r1 - r0) * pad)) };
}

/** Every how many lines of the mesh are drawn, so that they stay apart: [columns, rows]. */
export function lineStep(m, view) {
  const w = m.columns + 1, dx = (m.nodes[2 * m.columns] - m.nodes[0]) / m.columns, i = Math.min(m.exit_column, m.columns), top = m.nodes[2 * (m.wall_row * w + i) + 1], dr = top / m.wall_row;
  const step = (d) => { let s = 1; while (s * d * view.scale < 5 && s < 64) s *= 2; return s; };
  return [step(dx), step(dr)];
}

// ----------------------------------------------------------------------------- on the page

/** on: {hover(cell, x, r), probe(x, r), line([a, b]), view()}; everything is redrawn at most once per frame. */
export function createViewer({ id, on }) {
  const gl = h("canvas.ff-field", { "aria-hidden": "true" }), over = h("canvas.ff-over", { id: `${id}-canvas`, tabindex: "0", role: "application", "aria-roledescription": "flow field picture",
    "aria-label": "Flow field. Arrow keys move, plus and minus zoom, 0 shows everything, 1 the nozzle or the body; Enter reads the values in the middle." });
  const el = h("div.ff-view", { id }, gl, over);
  const V = { mesh: null, values: null, view: null, box: [0, 0, 1000, 420], ratio: 1, range: [0, 1], log: false, mirror: true, smooth: true, lines: false, streams: null, probe: null, line: null, mark: null, tool: "probe", length: { per_m: 1000, unit: "mm" }, dirty: false, draws: 0, touched: false };
  let painter = null, broken = null, colours = null;
  /** WebGL starts with the first field, not with the page, and a moment after it: starting it takes a machine without a graphics card up to half a second, and a page or a tab has to open within 0.15 s (UX-PF1). */
  let begun = false;
  function ready() {
    if (!begun) { begun = true; setTimeout(begin, 80); }                                  // the tab first, then its picture
    return painter;
  }
  function begin() {
    try {
      painter = new FieldPainter(gl); painter.onRestored = () => redraw();
      if (V.mesh) painter.mesh(V.mesh);
      if (colours) painter.colours(...colours);
      if (V.mesh && V.values) painter.field(V.values, V.log);
    } catch (e) { painter = null; broken = String(e.message || e); if (on.broken) on.broken(broken); }
    redraw();
  }

  function size() {
    const r = window.devicePixelRatio || 1, W = Math.round(el.clientWidth * r), H = Math.round(el.clientHeight * r);
    if (!W || !H) return false;
    for (const c of [gl, over]) if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    V.ratio = r * (parseFloat(cssVar("--zoom")) || 1);
    const k = V.ratio, box = [Math.round(MARGIN.left * k), Math.round(MARGIN.top * k), W - Math.round((MARGIN.left + MARGIN.right) * k), H - Math.round((MARGIN.top + MARGIN.bottom) * k)];
    const changed = box.some((v, i) => v !== V.box[i]);
    V.box = box;
    if (changed && V.mesh && !V.touched) V.view = first();
    return true;
  }
  const first = () => whole(V.mesh.watch === "body" ? "nozzle" : undefined);            // the air round a body reaches many lengths to the side: the picture begins with the body
  /** The part of a mesh with an outline worth a closer look: a rocket's body with the air next to it, or the nozzle of a motor. */
  const close = (m) => {
    const of = (kind) => (m.outline.find((o) => o.kind === kind) || { points: [] }).points, top = (P) => Math.max(...P.map((q) => q[1]));
    if (m.watch === "body") { const P = of("body"), x1 = Math.max(...P.map((q) => q[0])), R = top(P), r = Math.max(4 * R, 0.16 * x1); return [-0.12 * x1, 1.22 * x1, V.mirror ? -r : 0, r]; }
    const P = of("wall"), R = top(P), t = Math.min(...P.slice(1).map((q) => q[1])), x1 = P[P.length - 1][0], x0 = P.reduce((a, q) => (q[1] >= 0.999 * R ? Math.max(a, q[0]) : a), -Infinity) - 2 * t;
    return [x0, x1, V.mirror ? -R : 0, R];
  };
  const span = (what) => { const [x0, x1, r1] = extent(V.mesh), m = V.mesh, w = m.columns + 1; if (what === "nozzle" && m.outline) return close(m); if (what === "nozzle") { const xe = m.nodes[2 * m.exit_column]; let top = 0; for (let i = 0; i <= m.exit_column; i++) top = Math.max(top, m.nodes[2 * (m.wall_row * w + i) + 1]); return [x0, xe + 0.12 * (xe - x0), V.mirror ? -top : 0, top]; } return [x0, x1, V.mirror ? -r1 : 0, r1]; };
  const whole = (what) => fitView(span(what), V.box[2], V.box[3]);

  function paint() {
    V.dirty = false;
    if (!V.mesh || !el.isConnected || !size() || !V.view) return;
    const ink = themeInk(), ctx = over.getContext("2d");
    if (painter && V.values) painter.draw(V.view, V.box, { range: V.range, mirror: V.mirror, smooth: V.smooth && !V.lines, lines: V.lines ? { step: lineStep(V.mesh, V.view), colour: [0, 0, 0, 0.45] } : null });
    ctx.clearRect(0, 0, over.width, over.height);
    drawFrame(ctx, V.mesh, V.view, V.box, { ink, length: V.length, mirror: V.mirror, streams: V.streams, probe: V.probe, line: V.line, mark: V.mark, k: V.ratio });
    V.draws++;
    if (on.view) on.view();
  }
  function redraw() { if (V.dirty) return; V.dirty = true; requestAnimationFrame(paint); }

  const place = (e) => { const b = over.getBoundingClientRect(), r = over.width / b.width; return toM((e.clientX - b.left) * r, (e.clientY - b.top) * r); };
  const toM = (px, py) => [V.view.x + (px - V.box[0] - V.box[2] / 2) / V.view.scale, V.view.r - (py - V.box[1] - V.box[3] / 2) / V.view.scale];
  const toPx = (x, r) => [V.box[0] + V.box[2] / 2 + (x - V.view.x) * V.view.scale, V.box[1] + V.box[3] / 2 - (r - V.view.r) * V.view.scale];
  function zoom(f, at = null) {
    if (!V.view) return;
    const least = 0.5 * whole().scale, [x, r] = at || [V.view.x, V.view.r], s = clamp(V.view.scale * f, least, 4000 * least), q = V.view.scale / s;
    V.view = { x: x + (V.view.x - x) * q, r: r + (V.view.r - r) * q, scale: s };
    V.touched = true;
    redraw();
  }
  function move(dx, dy) { V.view = { ...V.view, x: V.view.x - dx / V.view.scale, r: V.view.r + dy / V.view.scale }; V.touched = true; redraw(); }
  function fit(what) { if (!V.mesh) return; V.view = whole(what); V.touched = what === "nozzle" || V.mesh.watch === "body"; redraw(); }

  let drag = null;
  over.addEventListener("pointerdown", (e) => {
    if (!V.view || (e.button !== 0 && e.button !== 1)) return;
    over.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, at: place(e), far: false, line: V.tool === "line" && e.button === 0 };
  });
  over.addEventListener("pointermove", (e) => {
    if (!V.view) return;
    const p = place(e);
    if (on.hover) on.hover(V.values ? cellAt(V.mesh, p[0], p[1]) : -1, p[0], p[1]);
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.far && Math.hypot(dx, dy) < 4) return;
    drag.far = true;
    if (drag.line) { V.line = [drag.at, p]; redraw(); return; }
    const r = over.width / over.getBoundingClientRect().width;
    move(dx * r, dy * r);
    Object.assign(drag, { x: e.clientX, y: e.clientY });
  });
  over.addEventListener("pointerup", (e) => {
    const d = drag;
    drag = null;
    if (!d) return;
    if (d.line && d.far) { if (on.line) on.line(V.line); } else if (!d.far && on.probe) on.probe(...place(e));
  });
  over.addEventListener("pointercancel", () => { drag = null; });
  over.addEventListener("pointerleave", () => { if (on.hover) on.hover(-1, null, null); });
  over.addEventListener("wheel", (e) => { if (!V.view) return; e.preventDefault(); zoom(Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0016)), place(e)); }, { passive: false });
  over.addEventListener("dblclick", () => fit(V.mesh && V.mesh.watch === "body" ? "nozzle" : undefined));
  over.addEventListener("keydown", (e) => {
    if (!V.view || e.ctrlKey || e.altKey || e.metaKey) return;
    const s = (e.shiftKey ? 0.4 : 0.1) * V.box[2], act = { ArrowLeft: () => move(s, 0), ArrowRight: () => move(-s, 0), ArrowUp: () => move(0, s), ArrowDown: () => move(0, -s), "+": () => zoom(1.25), "=": () => zoom(1.25), "-": () => zoom(0.8), 0: () => fit(), Home: () => fit(), 1: () => fit("nozzle"),
      Enter: () => on.probe && on.probe(V.view.x, V.view.r) }[e.key];
    if (act) { e.preventDefault(); act(); if ("0+-=1".includes(e.key)) announce(e.key === "0" ? "Everything" : e.key === "1" ? (V.mesh.watch === "body" ? "The body" : "The nozzle") : "Zoom"); }
  });
  const ro = new ResizeObserver(() => redraw());
  ro.observe(el);

  return { el, canvas: over, state: V, redraw, paint, zoom, fit, toPx, toM, get painter() { return painter; }, get broken() { return broken; },
    /** Another mesh; the view starts again from everything, unless it is the same domain. */
    setMesh(m) {
      const a = V.mesh && extent(V.mesh), b = extent(m), like = a && a.every((v, k) => Math.abs(v - b[k]) <= 1e-4 * Math.abs(b[1] - b[0]));
      V.mesh = m; V.values = null;
      if (painter) painter.mesh(m);
      if (!like) { V.touched = false; V.view = null; V.probe = V.line = V.streams = null; }
      size();
      if (!V.view) V.view = first();                                          // also while the picture's tab is not the one shown: a file can be saved from there
      redraw();
    },
    setValues(values, log) { V.values = values; V.log = log; if (ready()) painter.field(values, log); redraw(); },
    setColours(map, reverse) { colours = [map, reverse]; if (painter) painter.colours(map, reverse); redraw(); },
    set(patch) { const mirrored = "mirror" in patch && patch.mirror !== V.mirror; Object.assign(V, patch); if (mirrored && V.mesh && !V.touched && size()) V.view = first(); redraw(); } };
}
