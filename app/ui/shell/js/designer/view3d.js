// 3-D view of the rocket (T24; UX-RD4, DES-08). The meshes and places are the engine's (rocketstudio.design.scene3d, metres); this file draws
// them with WebGL 2: one draw call for all copies of a mesh, whatever their colours, so 200 components stay far inside a frame (UI_SPEC 11.5).
//
// Views      wireframe (edges only), solid (the parts' colours with their edges), realistic (patterns, decals, finish)
// Look       drag turns, Shift+drag or the right button moves, the wheel zooms at the pointer; a click selects. With the keyboard: arrow keys
//            turn, Shift+arrow keys move, + and - zoom, Home fits, 1 to 6 are the cube's faces. The cube's faces and corners are buttons.
// Exploded   body parts part along the axis, what sits on the skin moves outward, what sits inside is lifted out; the slider only sets how far
// Section    a plane along the axis or across it. Fragments in front of it are dropped, and where the picture then shows the inside of a
//            closed mesh, that is the cut material: it is drawn flat and hatched, so no cap has to be built (every mesh is closed, mesh.py)
//
// Frame: x from the nose aft, y to the right and z up as seen from behind. Nothing is drawn unless something changed. Without WebGL 2 the view
// says so and the Side view goes on working.
import { h, icon, cssVar, clamp, announce, nextFrame, SVG_NS } from "../dom.js";
import { segmented } from "../components/inputs.js";
import { tooltip } from "../components/overlay.js";
import { textDecal, cutOutline, triangulate } from "./decals.js";

const RAD = Math.PI / 180, FOV = 26 * RAD, FLOATS = 28, STRIDE = FLOATS * 4;
const FINS = new Set(["trapezoid_fins", "elliptical_fins", "freeform_fins"]);
const ON_SKIN = new Set([...FINS, "tube_fins", "launch_lug", "rail_button", "add_on"]);
const TEXTURE = { none: 0, metal: 1, carbon: 2, wood: 3, cardboard: 4, rings: 5, stripes: 6, checker: 7, spiral: 8 };
const SIZE = { carbon: 0.004, wood: 0.012, cardboard: 0.03 };             // the repeat length of a pattern when the design gives none (else 1/8 of the part)
const GLOSS = { rough: 0.05, unfinished: 0.1, normal: 0.35, smooth: 0.55, optimum: 0.7, polished: 0.9, mirror: 1 };
const HOME = { az: 28, el: 16 };
// the cube's faces: where the camera stands (degrees) to look at each, and the key that goes there
const FACES = [["left", "Left", 0, 0, [0, -1, 0]], ["right", "Right", 180, 0, [0, 1, 0]], ["nose", "Nose", -90, 0, [-1, 0, 0]], ["tail", "Tail", 90, 0, [1, 0, 0]],
  ["top", "Top", 0, 90, [0, 0, 1]], ["bottom", "Under", 0, -90, [0, 0, -1]]];
const LYING = [1, 0, 0, 0, 1, 0, 0, 0, 1], STANDING = [0, 1, 0, 0, 0, -1, -1, 0, 0];         // rows: the camera's own right, back and up axes in the rocket's frame

const VS = `#version 300 es
precision highp float;
layout(location=0) in vec3 a_pos; layout(location=1) in vec3 a_nrm;
layout(location=2) in vec4 i_at; layout(location=3) in vec4 i_col; layout(location=4) in vec4 i_col2; layout(location=5) in vec4 i_left;
layout(location=6) in vec4 i_right; layout(location=7) in vec4 i_out; layout(location=8) in vec4 i_pat;
uniform mat4 u_vp; uniform float u_ex; uniform int u_onlySel;
out vec3 v_w; out vec3 v_n; out vec3 v_l; out vec3 v_ln; flat out vec4 v_col, v_col2, v_left, v_right, v_pat; flat out float v_sel;
void main() {
  float c = cos(i_at.w), s = sin(i_at.w);
  mat3 R = mat3(1.,0.,0., 0.,c,s, 0.,-s,c);
  v_l = a_pos; v_ln = a_nrm; v_w = R * a_pos + i_at.xyz + u_ex * i_out.xyz; v_n = R * a_nrm;
  v_col = i_col; v_col2 = i_col2; v_left = i_left; v_right = i_right; v_pat = i_pat; v_sel = i_out.w;
  gl_Position = (u_onlySel == 1 && v_sel < .5) ? vec4(2.,2.,2.,1.) : u_vp * vec4(v_w, 1.);
}`;
const LIGHT = `
vec3 lit(vec3 base, vec3 n, vec3 v, float gloss, float metal, bool real) {
  vec3 key = normalize(u_right * -.45 + u_up * .75 + u_back * .65), fill = normalize(u_right * .8 + u_up * .1 + u_back * .4);
  float k = max(dot(n, key), 0.), f = max(dot(n, fill), 0.), sky = .5 + .5 * dot(n, u_up);
  vec3 c = base * (real ? .30 + .22 * sky + .55 * k + .13 * f : .42 + .16 * sky + .42 * k + .1 * f);
  if (real) {
    vec3 hv = normalize(key + v), r = reflect(-v, n);
    float fr = pow(1. - max(dot(n, v), 0.), 4.), sp = pow(max(dot(n, hv), 0.), mix(12., 160., gloss));
    float room = smoothstep(-.15, .75, dot(r, u_up)) * .8 + .5 * pow(max(dot(r, key), 0.), 24.);
    c = mix(c, base * (.25 + 1.05 * room), metal * .75) + (sp * mix(.12, .75, gloss) + (fr * .35 + .06) * gloss * room) * mix(vec3(1.), base, metal);
  }
  return c;
}`;
const FS = `#version 300 es
precision highp float;
in vec3 v_w; in vec3 v_n; in vec3 v_l; in vec3 v_ln; flat in vec4 v_col, v_col2, v_left, v_right, v_pat; flat in float v_sel;
uniform vec3 u_eye, u_right, u_up, u_back, u_accent, u_ink; uniform vec4 u_cut; uniform int u_cutOn, u_mode; uniform float u_see, u_px;
out vec4 o;
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f); return mix(mix(hash(i), hash(i + vec2(1,0)), f.x), mix(hash(i + vec2(0,1)), hash(i + vec2(1,1)), f.x), f.y); }
float band(float x) { float w = max(fwidth(x), 1e-5); float t = abs(fract(x) - .5) * 2.; return clamp((t - .5) / (2. * w) + .5, 0., 1.); }
${LIGHT}
void main() {
  if (u_cutOn == 1 && dot(u_cut.xyz, v_w) > u_cut.w) discard;
  vec3 base = v_col.rgb;
  bool fin = v_pat.z > .5;
  if (fin && v_left.w > .5 && v_ln.z > .5) base = v_left.rgb;
  if (fin && v_right.w > .5 && v_ln.z < -.5) base = v_right.rgb;
  if (u_cutOn == 1 && !gl_FrontFacing) {
    float g = fract((gl_FragCoord.x + gl_FragCoord.y) / (9. * u_px));
    vec3 m = mix(base, u_ink, .18);
    o = vec4(mix(m, u_ink, smoothstep(.0, .06, .16 - abs(g - .5)) * .55), 1.);
    if (v_sel > .5) o.rgb = mix(o.rgb, u_accent, .35);
    return;
  }
  bool real = u_mode == 2;
  float metal = 0., gloss = v_pat.w;
  if (real && v_col2.w > .5) {
    int t = int(v_col2.w + .5);
    float size = v_pat.x, th = atan(v_l.z, v_l.y) / 6.2831853, turns = max(1., floor(6.2831853 * v_pat.y / size + .5));
    vec2 q = fin ? vec2(v_l.x, v_l.y) / size : vec2(v_l.x / size, th * turns);        // whole repeats round a body, so no seam shows
    vec3 two = v_col2.rgb;
    if (t == 1) { metal = 1.; gloss = max(gloss, .6); base *= .94 + .12 * noise(vec2(q.x * .6, fin ? q.y * 40. : th * 900.)); }
    else if (t == 2) { vec2 c = fract(q), w = abs(c - .5); float over = mod(floor(q.x) + floor(q.y), 4.) < 2. ? 1. : 0.;
      base = mix(base, two, .35 + .65 * over) * (.72 + .5 * (over > .5 ? 1. - 2. * w.y : 1. - 2. * w.x)); gloss = max(gloss, .75); }
    else if (t == 3) { float g = noise(vec2(q.x * .12, q.y * 2.2)) * 5. + q.y * 1.4; base = mix(base, two, .75 * smoothstep(.25, .85, fract(g)) * (.6 + .4 * noise(q * vec2(.8, 9.)))); }
    else if (t == 4) { base = mix(base, two, .5 * (1. - smoothstep(0., .06, abs(fract(q.x + (fin ? q.y : th)) - .5) * 2.)) + .12 * noise(q * vec2(24., 6.))); gloss *= .5; }
    else if (t == 5) base = mix(base, two, band(q.x));
    else if (t == 6) base = mix(base, two, band(q.y));
    else if (t == 7) { float a = band(q.x * .5), b = band(q.y * .5); base = mix(base, two, a + b - 2. * a * b); }
    else if (t == 8) base = mix(base, two, band(q.x + (fin ? q.y : th * 2.)));
  }
  vec3 n = normalize(v_n) * (gl_FrontFacing ? 1. : -1.), v = normalize(u_eye - v_w);
  if (v_sel > .5) base = mix(base, u_accent, .38);
  o = vec4(lit(base, n, v, gloss, metal, real), v_col.a * (v_pat.z > 1.5 ? u_see : 1.));
}`;
const FS_LINE = `#version 300 es
precision highp float;
in vec3 v_w; flat in vec4 v_col; flat in float v_sel; in vec3 v_n; in vec3 v_l; in vec3 v_ln; flat in vec4 v_col2, v_left, v_right, v_pat;
uniform vec4 u_cut; uniform int u_cutOn, u_mode; uniform vec3 u_accent, u_ink; out vec4 o;
void main() { if (u_cutOn == 1 && dot(u_cut.xyz, v_w) > u_cut.w) discard;
  o = vec4(v_sel > .5 ? u_accent : (u_mode == 0 ? mix(v_col.rgb, u_ink, .45) : mix(v_col.rgb, u_ink, .7)), 1.); }`;
const VS_DECAL = `#version 300 es
precision highp float;
layout(location=0) in vec3 a_pos; layout(location=1) in vec3 a_nrm; layout(location=9) in vec2 a_uv; layout(location=2) in vec4 i_at; layout(location=7) in vec4 i_out;
uniform mat4 u_vp; uniform float u_ex; out vec3 v_w, v_n; out vec2 v_uv; out float v_x;
void main() { float c = cos(i_at.w), s = sin(i_at.w); mat3 R = mat3(1.,0.,0., 0.,c,s, 0.,-s,c); v_x = a_pos.x; v_uv = a_uv; v_n = R * a_nrm;
  v_w = R * a_pos + i_at.xyz + u_ex * i_out.xyz; gl_Position = u_vp * vec4(v_w, 1.); gl_Position.z -= 2e-5 * gl_Position.w; }`;
const FS_DECAL = `#version 300 es
precision highp float;
in vec3 v_w, v_n; in vec2 v_uv; in float v_x; uniform sampler2D u_tex; uniform vec3 u_eye, u_right, u_up, u_back; uniform vec4 u_cut; uniform int u_cutOn; uniform vec3 u_len;
out vec4 o;
${LIGHT}
void main() { if ((u_cutOn == 1 && dot(u_cut.xyz, v_w) > u_cut.w) || v_x < u_len.x || v_x > u_len.y) discard;
  vec4 t = texture(u_tex, v_uv); if (t.a < .02) discard;
  o = vec4(lit(t.rgb / max(t.a, 1e-3), normalize(v_n), normalize(u_eye - v_w), .3, 0., true), t.a * u_len.z); }`;

const hex = (c, d) => { const m = /^#([0-9a-f]{6})$/i.exec(c || ""); if (!m) return d; const n = parseInt(m[1], 16); return [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255]; };
const mix3 = (a, b, t) => [0, 1, 2].map((k) => a[k] + (b[k] - a[k]) * t);
function bytes(b64) { const s = atob(b64), n = s.length, a = new Uint8Array(n); for (let i = 0; i < n; i++) a[i] = s.charCodeAt(i); return a.buffer; }

/**
 * T31 (UX-F5): `layer` makes a view without tools for the launch replay: `paint({w, h, cam, near, far, cut, key, shows})` draws the parts that `shows(component id)`
 * names on nothing (a transparent picture), seen by a camera {eye, right, up, back, f} given in the rocket's own frame.
 * T27: `id` starts every element's id, `what` and `ends` name the thing shown, `plain` leaves out what only a rocket has (exploded view, see-through body). */
export function createView3d({ onSelect, onHover, id: ID = "rd3", what = "rocket", ends = ["Nose", "Tail"], plain = false, layer = false }) {
  const canvas = h("canvas.rd-canvas", { id: `${ID}-canvas`, role: "img", "aria-label": `3-D view of the ${what}` });
  const hover = h("div.rd-hover", { hidden: true, role: "status", "aria-live": "off" });
  const note = h("div.rd3-note", { id: `${ID}-note`, hidden: true });
  const cube = h("div.rd3-cube", { id: `${ID}-cube`, role: "group", "aria-label": "View cube" });
  const wrap = h("div.rd-canvas-wrap.rd3-wrap", { tabindex: "0", id: `${ID}-view`, role: "group",
    "aria-label": "3-D view: arrow keys turn, Shift and arrow keys move, plus and minus zoom, Home fits, 1 to 6 look at a side", "aria-describedby": `${ID}-help` }, canvas, note, hover, cube,
  h("span", { id: `${ID}-help`, hidden: true }, `Drag to turn, drag with Shift or the right button to move, use the wheel to zoom.${plain ? "" : " Click a part to select it."}`));
  const V = { az: HOME.az, el: HOME.el, dist: 1, target: [0, 0, 0], auto: true, mode: "solid", see: 1, explode: 0, up: "lying", cut: { on: "off", at: 0.5, turn: 0, flip: false },
    scene: null, comps: new Map(), sel: new Set(), store: new Map(), groups: [], decals: [], preview: new Map(), w: 0, h: 0, dpr: 1, dirty: true, visible: false, frames: 0,
    stats: { draws: 0, triangles: 0 }, colors: null, lost: false, move: null };
  let gl = null, P = null, inst = null;

  // ------------------------------------------------------------------ WebGL
  function program(vs, fs) {
    const p = gl.createProgram();
    for (const [t, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(t);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s) || "shader");
      gl.attachShader(p, s);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p) || "program");
    const u = {};
    for (let i = 0, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS) || 0; i < n; i++) { const a = gl.getActiveUniform(p, i); u[a.name] = gl.getUniformLocation(p, a.name); }
    return { p, u };
  }
  function start() {
    if (gl || V.failed) return !!gl;
    try {
      gl = canvas.getContext("webgl2", { antialias: true, alpha: layer, powerPreference: "high-performance" });
      if (!gl || gl.isContextLost()) throw new Error("no WebGL 2");            // T32a: lost from the start is how WebKit says "no graphics" (a Mac without a working graphics card)
      P = { part: program(VS, FS), line: program(VS, FS_LINE), decal: program(VS_DECAL, FS_DECAL) };
      inst = gl.createBuffer();
    } catch (e) {
      gl = null;
      V.failed = String(e.message || e);
      note.hidden = false;
      note.textContent = `The 3-D view needs WebGL 2, which this computer's graphics driver does not offer. ${plain ? "The drawing and every export work" : "The Side view, the design aids and every export work"} without it.`;
      return false;
    }
    return true;
  }
  canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); V.lost = true; });
  canvas.addEventListener("webglcontextrestored", () => {
    V.lost = false;
    V.failed = null;
    note.hidden = true;
    gl = null;
    const old = [...V.store.values()];
    start();
    for (const m of old) upload(m);
    rebuild();
    invalidate();
  });

  function upload(m) {
    m.vb = buffer(gl.ARRAY_BUFFER, m.V);
    m.ib = buffer(gl.ELEMENT_ARRAY_BUFFER, m.I);
    m.lb = buffer(gl.ARRAY_BUFFER, m.L);
    m.vao = [vao(m.vb, 24, m.ib), vao(m.vb, 24, m.ib)];
    m.lineVao = vao(m.lb, 12, null);
  }
  function buffer(kind, data) { const b = gl.createBuffer(); gl.bindVertexArray(null); gl.bindBuffer(kind, b); gl.bufferData(kind, data, gl.STATIC_DRAW); return b; }
  function vao(vb, stride, ib) {
    const a = gl.createVertexArray();
    gl.bindVertexArray(a);
    gl.bindBuffer(gl.ARRAY_BUFFER, vb);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, stride, 0);
    if (stride >= 24) { gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, stride, 12); }
    if (stride === 32) { gl.enableVertexAttribArray(9); gl.vertexAttribPointer(9, 2, gl.FLOAT, false, stride, 24); }
    if (ib) gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
    gl.bindVertexArray(null);
    return a;
  }
  function pointInstances(a, first) {
    gl.bindVertexArray(a);
    gl.bindBuffer(gl.ARRAY_BUFFER, inst);
    for (let k = 0; k < 7; k++) { gl.enableVertexAttribArray(2 + k); gl.vertexAttribPointer(2 + k, 4, gl.FLOAT, false, STRIDE, first * STRIDE + 16 * k); gl.vertexAttribDivisor(2 + k, 1); }
  }

  // ------------------------------------------------------------------ scene
  const have = () => [...V.store.keys()];
  function setScene(sc) {
    const other = !V.scene || !sc.parts.some((p) => V.scene.parts.some((q) => q.id === p.id));
    const grew = V.scene && (Math.abs(sc.length_m - V.scene.length_m) > 0.2 * V.scene.length_m || Math.abs(sc.reach_m - V.scene.reach_m) > 0.3 * V.scene.reach_m);
    if (!start()) { V.scene = sc; return; }
    for (const [k, m] of Object.entries(sc.meshes)) {
      if (V.store.has(k)) continue;
      const e = { key: k, V: new Float32Array(bytes(m.v)), I: m.i32 ? new Uint32Array(bytes(m.i)) : new Uint16Array(bytes(m.i)), L: new Float32Array(bytes(m.l)), box: m.box };
      upload(e);
      V.store.set(k, e);
    }
    const used = new Set(sc.keys);
    if (V.store.size > 900) for (const [k, m] of V.store) if (!used.has(k)) { for (const b of [m.vb, m.ib, m.lb]) gl.deleteBuffer(b); for (const a of [...m.vao, m.lineVao]) gl.deleteVertexArray(a); V.store.delete(k); }
    V.scene = sc;
    explodePlan();
    rebuild();
    if (layer) { V.bodyKey = null; V.shows = null; } else if (other || (V.auto && grew) || !V.fitted) fit(); else invalidate();
  }
  /** The design's components by id: colours, patterns, decals and what is hidden (they change without a new scene). */
  function setDesign(compById) { V.comps = compById; V.preview.clear(); if (V.scene && gl) { rebuild(); invalidate(); } }
  /** A colour or an opacity while the user is still choosing it. */
  function previewLook(ids, key, value) {
    for (const i of ids) V.preview.set(i, { ...(V.preview.get(i) || {}), [key]: value });
    if (V.scene && gl) { rebuild(); invalidate(); }
  }
  function setSelection(ids) { V.sel = new Set(ids); if (V.scene && gl) { rebuild(); invalidate(); } }

  function explodePlan() {
    const by = new Map(V.scene.parts.map((p) => [p.id, p])), R = Math.max(V.scene.reach_m, 1e-3), L = Math.max(V.scene.length_m, 1e-3);
    const body = V.scene.parts.filter((p) => p.order !== undefined).map((p) => Math.max(...V.store.get(p.mesh[0]).box.slice(3))).filter((r) => r > 0);
    const r0 = Math.max(0.35 * R, Math.min(R, Math.max(1e-3, ...V.scene.parts.filter((p) => p.order !== undefined).map((p) => V.store.get(p.mesh[0]).box[5]))));
    const gap = body.length > 1 ? Math.min(0.35 * L / (body.length - 1), 0.3 * L) : 0;
    for (const p of V.scene.parts) {
      const up = by.get(p.parent);
      const base = up && up.out ? up.out[0] : [0, 0, 0];
      p.out = p.inst.map(([, y, z, a]) => {
        if (p.order !== undefined) return [p.order * gap, y * 0.9, z * 0.9];
        if (p.type === "motor") return [base[0] + 1.15 * p.length_m, base[1] + y * 0.9, base[2] + z * 0.9];
        if (ON_SKIN.has(p.type)) return [base[0], base[1] + 1.1 * r0 * Math.cos(a), base[2] + 1.1 * r0 * Math.sin(a)];
        if (up && up.type === "inner_tube") return [base[0] - 1.2 * p.length_m, base[1] + y * 0.9, base[2] + z * 0.9];
        return [base[0], base[1] + y * 0.9, base[2] + 2.5 * r0 + z * 0.9];
      });
    }
  }

  // ------------------------------------------------------------------ instances: everything that is not the camera
  function readColors() {
    const rgb = (n, d) => { const c = document.createElement("canvas").getContext("2d", { willReadFrequently: true }); c.fillStyle = d; c.fillStyle = cssVar(n) || d; c.fillRect(0, 0, 1, 1); const q = c.getImageData(0, 0, 1, 1).data; return [q[0] / 255, q[1] / 255, q[2] / 255]; };
    const text = rgb("--text", "#dddddd"), bg = rgb("--surface-1", "#111111");
    V.colors = { bg, text, ink: rgb("--text", "#dddddd"), accent: rgb("--drw-select", cssVar("--accent") || "#3b82f6"), body: mix3(text, bg, 0.22), structure: rgb("--dom-structure", "#c08040"),
      recovery: rgb("--dom-recovery", "#c05080"), motor: rgb("--drw-case", "#d09030"), light: bg[0] + bg[1] + bg[2] > 1.5 };
    if (V.scene && gl) rebuild();
    invalidate();
  }
  const ownLook = (id) => ({ ...((V.comps.get(id) || {}).appearance || {}), ...(V.preview.get(id) || {}) });

  function rebuild() {
    if (!V.colors) { readColors(); return; }
    const C = V.colors, groups = new Map();
    const real = V.mode === "realistic";
    for (const d of V.decals) { gl.deleteBuffer(d.vb); gl.deleteBuffer(d.ib); gl.deleteVertexArray(d.vao); }
    V.decals = [];
    const decals = [];
    V.shown = [];
    for (const p of V.scene.parts) {
      const cid = p.type === "motor" ? p.parent : p.id, c = V.comps.get(cid);
      if (c && c.hidden) continue;
      if (V.shows && !V.shows(cid)) continue;
      const ap = p.type === "motor" ? {} : ownLook(cid), m = V.store.get(p.mesh[0]);
      if (!m) continue;
      const col = hex(ap.color, C[p.kind] || C.body), t = real && !(p.type === "motor") ? TEXTURE[ap.texture] || 0 : p.type === "motor" && real ? 1 : 0;
      const len = Math.max(m.box[3] - m.box[0], 1e-3), size = ap.texture_size_m || SIZE[ap.texture] || len / 8;
      const rRef = Math.max(Math.abs(m.box[4]), Math.abs(m.box[5]), 1e-4), fin = FINS.has(p.type);
      const two = hex(ap.color2, ap.texture === "carbon" ? mix3(col, [0, 0, 0], 0.55) : mix3(col, C.light ? [1, 1, 1] : [0, 0, 0], 0.45));
      const alpha = ap.opacity ?? 1, outside = p.kind === "body" && p.order !== undefined, sees = outside && V.see < 1;
      const gloss = GLOSS[(c || {}).finish] ?? 0.35, sides = ap.sides || {}, sel = V.sel.has(cid) ? 1 : 0;
      const L = hex(sides.left, null), R = hex(sides.right, null);
      const pass = alpha < 0.995 || sees ? 1 : 0;
      if (!groups.has(m.key)) groups.set(m.key, { m, rows: [[], []] });
      const rows = groups.get(m.key).rows[pass];
      p.inst.forEach((i, k) => rows.push([i[0], i[1], i[2], i[3], ...col, alpha, ...two, t, ...(L || col), L ? 1 : 0, ...(R || col), R ? 1 : 0, ...p.out[k], sel, size, rRef, fin ? 1 : outside ? 2 : 0, gloss]));
      V.shown.push({ p, cid, m, alpha: alpha * (sees ? V.see : 1) });
      if (real && ap.decals && ap.decals.length) decals.push({ p, m, ap, alpha });
    }
    let n = 0;
    for (const g of groups.values()) n += g.rows[0].length + g.rows[1].length;
    for (const d of decals) n += d.p.inst.length;
    const data = new Float32Array(Math.max(n, 1) * FLOATS);
    let at = 0;
    V.groups = [];
    for (const g of groups.values()) {
      const e = { m: g.m, first: at, count: [g.rows[0].length, g.rows[1].length] };
      for (const pass of [0, 1]) { if (g.rows[pass].length) e[`at${pass}`] = at; for (const r of g.rows[pass]) { data.set(r, at * FLOATS); at++; } }
      V.groups.push(e);
    }
    const decalAt = decals.map((d) => { const f = at; d.p.inst.forEach((i, k) => { data.set([i[0], i[1], i[2], i[3]], at * FLOATS); data.set(d.p.out[k], at * FLOATS + 20); at++; }); return f; });
    gl.bindVertexArray(null);
    gl.bindBuffer(gl.ARRAY_BUFFER, inst);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
    for (const e of V.groups) {
      for (const pass of [0, 1]) if (e.count[pass]) pointInstances(e.m.vao[pass], e[`at${pass}`]);
      pointInstances(e.m.lineVao, e.first);
    }
    decals.forEach((d, k) => { for (const x of d.ap.decals) addDecal(d, x, decalAt[k]); });
    gl.bindVertexArray(null);
  }

  // ------------------------------------------------------------------ decals: a patch on the skin or on a fin's face, with a picture
  function picture(d) {
    const key = d.kind === "text" ? `t|${d.text}|${d.color}` : `i|${d.image.length}|${d.image.slice(-96)}|${d.color}`;
    V.pics = V.pics || new Map();
    let e = V.pics.get(key);
    if (e && e.gl === gl) return e;
    e = { gl, tex: null, aspect: 1, ready: false };
    V.pics.set(key, e);
    if (V.pics.size > 60) V.pics.delete(V.pics.keys().next().value);
    const put = (src, w, hh) => {
      if (e.gl !== gl || V.lost) return;
      e.aspect = w / hh;
      e.tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, e.tex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src);
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      e.ready = true;
    };
    if (d.kind === "text") { const c = textDecal(d.text, d.color || "#ffffff"); put(c, c.width, c.height); }
    else {
      const im = new Image();
      im.onload = () => { put(im, im.naturalWidth, im.naturalHeight); if (V.scene && gl) { rebuild(); invalidate(); } };
      im.src = d.image;
    }
    return e;
  }

  function addDecal(o, d, first) {
    const pic = picture(d);
    if (!pic.ready) return;
    const { p, m } = o, H = d.size_m / 2, W = H * pic.aspect, ct = Math.cos(d.turn_rad), st = Math.sin(d.turn_rad);
    const v = [], idx = [];
    let lim = [m.box[0], m.box[3]];
    if (p.outline) {
      const xs = p.outline.map((q) => q[0]), ys = p.outline.map((q) => q[1]);
      const cx = Math.min(...xs) + d.at * (Math.max(...xs) - Math.min(...xs)), cy = d.out * Math.max(...ys);
      for (const side of d.side === "both" ? [1, -1] : [d.side === "left" ? 1 : -1]) {
        // the picture's right is aft on the left face and forward on the right one, so that it reads from both sides
        const corner = (a, b) => [cx + side * (a * W * ct - b * H * st), cy + a * W * st + b * H * ct];
        const poly = cutOutline(p.outline, [corner(-1, -1), corner(1, -1), corner(1, 1), corner(-1, 1)]);
        if (poly.length < 3) continue;
        const at = v.length / 8, z = side * (p.thickness_m / 2 + 1e-4);
        for (const [x, y] of poly) {
          const dx = side * (x - cx), dy = y - cy;
          v.push(x, p.root_radius_m + y, z, 0, 0, side, (dx * ct + dy * st) / W / 2 + 0.5, (-dx * st + dy * ct) / H / 2 + 0.5);
        }
        for (const t of triangulate(poly)) idx.push(...(side > 0 ? t : [t[0], t[2], t[1]]).map((k) => k + at));
      }
      lim = [Math.min(...xs) - 1, Math.max(...xs) + 1];
    } else {
      const prof = p.profile || [[m.box[0], m.box[4]], [m.box[3], m.box[4]]];
      const rad = (x) => { if (x <= prof[0][0]) return prof[0][1]; for (let k = 1; k < prof.length; k++) if (x <= prof[k][0]) { const [a, b] = [prof[k - 1], prof[k]]; return a[1] + (b[1] - a[1]) * (x - a[0]) / Math.max(b[0] - a[0], 1e-12); } return prof[prof.length - 1][1]; };
      lim = [prof[0][0], prof[prof.length - 1][0]];
      const cx = lim[0] + d.at * (lim[1] - lim[0]), rc = Math.max(rad(cx), 1e-4), nu = 40, nv = 24;
      for (let j = 0; j <= nv; j++) for (let i = 0; i <= nu; i++) {
        const a = (2 * i / nu - 1) * W, b = (2 * j / nv - 1) * H, x = cx + a * ct - b * st, th = d.angle_rad - (a * st + b * ct) / rc;
        const r = rad(clamp(x, lim[0], lim[1])) + 1.5e-4 + 0.002 * rc;
        v.push(x, r * Math.cos(th), r * Math.sin(th), 0, Math.cos(th), Math.sin(th), i / nu, j / nv);
      }
      for (let j = 0; j < nv; j++) for (let i = 0; i < nu; i++) { const q = j * (nu + 1) + i; idx.push(q, q + 1, q + nu + 2, q, q + nu + 2, q + nu + 1); }
    }
    if (!idx.length) return;
    const e = { tex: pic.tex, vb: buffer(gl.ARRAY_BUFFER, new Float32Array(v)), ib: buffer(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx)), n: idx.length, count: p.inst.length, lim, alpha: o.alpha };
    e.vao = vao(e.vb, 32, e.ib);
    pointInstances(e.vao, first);
    for (const k of [3, 4, 5, 6, 8]) gl.disableVertexAttribArray(k);
    V.decals.push(e);
  }

  // ------------------------------------------------------------------ camera
  const frame3 = () => (V.up === "standing" ? STANDING : LYING);
  const toWorld = (v) => { const B = frame3(); return [0, 1, 2].map((k) => B[k] * v[0] + B[3 + k] * v[1] + B[6 + k] * v[2]); };
  function axes(az = V.az, el = V.el) {
    const a = az * RAD, e = el * RAD, right = [Math.cos(a), Math.sin(a), 0], back = [Math.sin(a) * Math.cos(e), -Math.cos(a) * Math.cos(e), Math.sin(e)];
    const up = [back[1] * right[2] - back[2] * right[1], back[2] * right[0] - back[0] * right[2], back[0] * right[1] - back[1] * right[0]];
    return { right: toWorld(right), up: toWorld(up), back: toWorld(back) };
  }
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const eyeOf = (A) => V.target.map((t, k) => t + A.back[k] * V.dist);

  function boxes() {
    const out = [];
    for (const { p, m } of V.shown || []) p.inst.forEach((i, k) => {
      const c = Math.cos(i[3]), s = Math.sin(i[3]), b = m.box, o = p.out[k];
      for (const x of [b[0], b[3]]) for (const y of [b[1], b[4]]) for (const z of [b[2], b[5]]) out.push([x + i[0] + V.explode * o[0], y * c - z * s + i[1] + V.explode * o[1], y * s + z * c + i[2] + V.explode * o[2]]);
    });
    return out;
  }
  /** Moves the camera so that everything shown fills the picture from the present direction. */
  function fit() {
    if (!V.scene || !V.w) return;
    const pts = boxes();
    if (!pts.length) return;
    const A = axes(), t = Math.tan(FOV / 2) * 0.9, ax = t * V.w / V.h;
    // the smallest cone that holds every point: along right and up the view planes' offsets decide the target and the distance
    const span = (dir, k) => { let hi = -Infinity, lo = Infinity; for (const p of pts) { const u = dot(p, dir), d = dot(p, A.back); hi = Math.max(hi, u + d * k); lo = Math.min(lo, u - d * k); } return [lo, hi]; };
    const [l0, l1] = span(A.right, ax), [u0, u1] = span(A.up, t);
    const cr = (l0 + l1) / 2, cu = (u0 + u1) / 2, eye = Math.max((l1 - l0) / 2 / ax, (u1 - u0) / 2 / t);
    let mid = 0;
    for (const p of pts) mid += dot(p, A.back) / pts.length;
    V.dist = Math.max(eye - mid, 1e-3);
    V.target = [0, 1, 2].map((k) => A.right[k] * cr + A.up[k] * cu + A.back[k] * mid);
    V.auto = true;
    V.fitted = true;
    invalidate();
  }
  function turned(quiet) {
    V.el = clamp(V.el, -90, 90);
    V.az = ((V.az + 540) % 360) - 180;
    drawCube();
    invalidate();
    if (!quiet) announce(`Turned ${Math.round(V.az)}, tilted ${Math.round(V.el)} degrees`);
  }
  function pan(dx, dy) {                                          // pixels
    const k = 2 * V.dist * Math.tan(FOV / 2) / V.h, A = axes();
    V.target = V.target.map((t, i) => t - A.right[i] * dx * k + A.up[i] * dy * k);
    V.auto = false;
    invalidate();
  }
  function zoom(f, px = V.w / 2, py = V.h / 2) {
    const nd = clamp(V.dist / f, 0.002, 1e4), k = 2 * Math.tan(FOV / 2) / V.h, A = axes(), dx = (px - V.w / 2) * k, dy = (V.h / 2 - py) * k;
    V.target = V.target.map((t, i) => t + (A.right[i] * dx + A.up[i] * dy) * (V.dist - nd));
    V.dist = nd;
    V.auto = false;
    invalidate();
  }
  function look(az, el, refit = true) {
    const d = ((az - V.az + 540) % 360) - 180, from = [V.az, V.el], still = matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduced";
    const n = ++V.moveSeq || (V.moveSeq = 1), t0 = performance.now(), ms = still ? 0 : 220;
    const step = () => {
      if (n !== V.moveSeq) return;
      const s = ms ? clamp((performance.now() - t0) / ms, 0, 1) : 1, e = 1 - (1 - s) ** 3;
      V.az = from[0] + d * e;
      V.el = from[1] + (el - from[1]) * e;
      turned(true);
      if (refit) fit();
      if (s < 1) requestAnimationFrame(step);
    };
    step();
  }

  // ------------------------------------------------------------------ view cube (SVG): faces and corners are buttons
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "-50 -50 100 100");
  cube.append(svg);
  const cubeEls = {}, SIDE = { nose: ends[0].toLowerCase(), tail: ends[1].toLowerCase(), bottom: "underside" };
  const el = (tag, attrs, parent = svg) => { const e = document.createElementNS(SVG_NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); parent.append(e); return e; };
  function press(e, fn) { e.addEventListener("click", (ev) => { ev.stopPropagation(); fn(); }); e.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); ev.stopPropagation(); fn(); } }); }
  FACES.forEach(([key, label, az, elv, n], i) => {
    const g = el("g", { class: "rd3-face", role: "button", tabindex: "0", id: `${ID}-face-${key}`, "aria-label": `Look at the ${SIDE[key] || key} (${i + 1})` });
    cubeEls[key] = { g, az, el: elv, n, poly: el("polygon", {}, g), text: el("text", { "text-anchor": "middle", "dominant-baseline": "central" }, g) };
    cubeEls[key].text.textContent = { nose: ends[0], tail: ends[1] }[key] || label;
    press(g, () => { look(az, elv); announce(`Looking at the ${SIDE[key] || key}`); });
  });
  const corners = [];
  for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
    const c = el("circle", { r: 5.5, class: "rd3-corner", role: "button", tabindex: "-1", "aria-label": `Look from the ${x < 0 ? SIDE.nose : SIDE.tail}, ${y < 0 ? "left" : "right"}, ${z < 0 ? "below" : "above"}` });
    corners.push({ c, at: [x, y, z] });
    press(c, () => look(Math.atan2(x, -y) / RAD, z * 28));
  }
  function drawCube() {
    const a = V.az * RAD, e = V.el * RAD, r = [Math.cos(a), Math.sin(a), 0], b = [Math.sin(a) * Math.cos(e), -Math.cos(a) * Math.cos(e), Math.sin(e)];
    const u = [b[1] * r[2] - b[2] * r[1], b[2] * r[0] - b[0] * r[2], b[0] * r[1] - b[1] * r[0]], S = 25;
    const P2 = (p) => [S * dot(p, r), -S * dot(p, u)];
    // standing on its tail, the rocket's axis is the camera's vertical: the cube's faces keep their names and change places
    const back = (p) => (V.up === "standing" ? [p[1], -p[2], -p[0]] : p);
    for (const k of Object.keys(cubeEls)) {
      const f = cubeEls[k], n = back(f.n), seen = dot(n, b);
      f.g.style.display = seen > 0.02 ? "" : "none";
      if (seen <= 0.02) continue;
      const q = Math.abs(n[2]) > 0.5 ? { r: [1, 0, 0], u: [0, n[2] > 0 ? 1 : -1, 0] } : { r: [-n[1], n[0], 0], u: [0, 0, 1] };
      const pt = (s, t) => P2([0, 1, 2].map((i) => n[i] + s * q.r[i] + t * q.u[i]));
      f.poly.setAttribute("points", [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([s, t]) => pt(s, t).map((v) => v.toFixed(2)).join(",")).join(" "));
      const c = P2(n), rx = P2(q.r), ux = P2(q.u);
      f.text.setAttribute("transform", `matrix(${(rx[0] / S).toFixed(4)} ${(rx[1] / S).toFixed(4)} ${(-ux[0] / S).toFixed(4)} ${(-ux[1] / S).toFixed(4)} ${c[0].toFixed(2)} ${c[1].toFixed(2)})`);
      f.g.style.opacity = String(0.55 + 0.45 * seen);
    }
    for (const c of corners) { const p = back(c.at), d = dot(p, b), q = P2(p); c.c.style.display = d > 0.2 ? "" : "none"; c.c.setAttribute("cx", q[0].toFixed(2)); c.c.setAttribute("cy", q[1].toFixed(2)); }
    wrap.dataset.az = V.az.toFixed(1);
    wrap.dataset.el = V.el.toFixed(1);
  }

  // ------------------------------------------------------------------ draw
  function matrix(A, eye) {
    const t = 1 / Math.tan(FOV / 2), far = V.dist + 4 * (V.scene.length_m + V.scene.reach_m) * (1 + V.explode) + 1, near = Math.max(V.dist * 0.02, V.dist - 4 * (V.scene.length_m + V.scene.reach_m) * (1 + V.explode));
    const a = t * V.h / V.w, c = (far + near) / (near - far), d = 2 * far * near / (near - far);
    const R = [A.right, A.up, A.back], T = R.map((q) => -dot(q, eye));
    const m = new Float32Array(16);
    for (let j = 0; j < 3; j++) { m[4 * j] = a * R[0][j]; m[4 * j + 1] = t * R[1][j]; m[4 * j + 2] = c * R[2][j]; m[4 * j + 3] = -R[2][j]; }
    m[12] = a * T[0]; m[13] = t * T[1]; m[14] = c * T[2] + d; m[15] = -T[2];
    return m;
  }
  /** T31: the matrix of a camera from outside (`paint`): its lens `f` counts from the picture's height; `shift` moves the picture's window (a part of a larger picture). */
  function lensMatrix(O) {
    const { cam, near, far } = O, t = cam.f * O.full[1] / O.h, a = cam.f * O.full[1] / O.w, c = (far + near) / (near - far), d = 2 * far * near / (near - far), [sx, sy] = O.shift;
    const m = new Float32Array(16), T = [cam.right, cam.up, cam.back].map((q) => -dot(q, cam.eye));
    for (let j = 0; j < 3; j++) { const b = cam.back[j]; m[4 * j] = a * cam.right[j] - sx * b; m[4 * j + 1] = t * cam.up[j] - sy * b; m[4 * j + 2] = c * b; m[4 * j + 3] = -b; }
    m[12] = a * T[0] - sx * T[2]; m[13] = t * T[1] - sy * T[2]; m[14] = c * T[2] + d; m[15] = -T[2];
    return m;
  }
  /**
   * T31 (UX-F5): the rocket as seen by `cam`, on a transparent picture of w x h points, which is the window at [x, y] of a picture of `full` points. `shows` says which components are on this body;
   * `key` names that choice (the parts are laid out again only when it changes). Returns false when there is nothing to draw with.
   */
  function paint({ cam, w, h: hh, x = 0, y = 0, full = [w, hh], near, far, cut = null, key = "", shows = null }) {
    if (!V.scene || !start() || V.lost) return false;
    if (!V.colors) readColors();
    if (V.w !== w || V.h !== hh || canvas.width !== w || canvas.height !== hh) { V.w = w; V.h = hh; V.dpr = 1; canvas.width = w; canvas.height = hh; }
    if (V.bodyKey !== key) { V.bodyKey = key; V.shows = shows; rebuild(); }
    V.outside = { cam, w, h: hh, near, far, cut, full, shift: [(full[0] - 2 * x - w) / w, -(full[1] - 2 * y - hh) / hh] };
    draw();
    return true;
  }
  /** The plane [n, d]: what lies beyond it (n·p > d) is cut away. */
  function cutPlane() {
    const c = V.cut, s = c.flip ? -1 : 1;
    if (c.on === "across") { const L = V.scene.length_m * (1 + 0) , x = (V.scene.x_min_m || 0) + c.at * (L - (V.scene.x_min_m || 0)); return [s, 0, 0, s * x]; }
    const a = c.turn, n = [0, -Math.cos(a) * s, -Math.sin(a) * s];
    return [...n, s * (1 - 2 * c.at) * -V.scene.reach_m];
  }
  function resize() {
    const r = wrap.getBoundingClientRect();
    if (!r.width || !r.height) return false;
    const d = Math.min(window.devicePixelRatio || 1, 2), w = Math.round(r.width), hh = Math.round(r.height);
    if (w === V.w && hh === V.h && d === V.dpr) return true;
    const first = !V.w;
    V.w = w; V.h = hh; V.dpr = d;
    canvas.width = Math.round(w * d);
    canvas.height = Math.round(hh * d);
    if ((V.auto || first) && V.scene && gl) fit();
    return true;
  }
  function draw() {
    if (!gl || V.lost || !V.scene || !V.w) return;
    const O = V.outside, A = O ? O.cam : axes(), eye = O ? O.cam.eye : eyeOf(A), vp = O ? lensMatrix(O) : matrix(A, eye), C = V.colors, mode = { wireframe: 0, solid: 1, realistic: 2 }[V.mode];
    const cutOn = (O ? O.cut : V.cut.on !== "off") ? 1 : 0, cut = cutOn ? (O ? O.cut : cutPlane()) : [0, 0, 0, 0];
    let draws = 0, tris = 0;
    gl.viewport(0, 0, canvas.width, canvas.height);
    if (layer) gl.clearColor(0, 0, 0, 0); else gl.clearColor(...C.bg, 1);
    gl.depthMask(true);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.disable(gl.BLEND);
    const use = (q) => {
      gl.useProgram(q.p);
      const u = q.u;
      if (u.u_vp) gl.uniformMatrix4fv(u.u_vp, false, vp);
      if (u.u_ex) gl.uniform1f(u.u_ex, V.explode);
      if (u.u_onlySel) gl.uniform1i(u.u_onlySel, 0);
      if (u.u_eye) gl.uniform3fv(u.u_eye, eye);
      if (u.u_right) { gl.uniform3fv(u.u_right, A.right); gl.uniform3fv(u.u_up, A.up); gl.uniform3fv(u.u_back, A.back); }
      if (u.u_cut) { gl.uniform4fv(u.u_cut, cut); gl.uniform1i(u.u_cutOn, cutOn); }
      if (u.u_mode) gl.uniform1i(u.u_mode, mode);
      if (u.u_accent) gl.uniform3fv(u.u_accent, C.accent);
      if (u.u_ink) gl.uniform3fv(u.u_ink, C.ink);
      if (u.u_see) gl.uniform1f(u.u_see, V.see);
      if (u.u_px) gl.uniform1f(u.u_px, V.dpr);
    };
    const parts = (pass) => {
      for (const g of V.groups) {
        if (!g.count[pass]) continue;
        gl.bindVertexArray(g.m.vao[pass]);
        gl.drawElementsInstanced(gl.TRIANGLES, g.m.I.length, g.m.I.BYTES_PER_ELEMENT === 4 ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT, 0, g.count[pass]);
        draws++;
        tris += g.m.I.length / 3 * g.count[pass];
      }
    };
    if (mode > 0) {
      use(P.part);
      gl.enable(gl.POLYGON_OFFSET_FILL);
      gl.polygonOffset(1, 1);
      if (cutOn) gl.disable(gl.CULL_FACE); else { gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK); }
      parts(0);
    }
    gl.disable(gl.POLYGON_OFFSET_FILL);
    const lines = (only) => {
      use(P.line);
      if (only) gl.uniform1i(P.line.u.u_onlySel, 1);
      for (const g of V.groups) { gl.bindVertexArray(g.m.lineVao); gl.drawArraysInstanced(gl.LINES, 0, g.m.L.length / 3, g.count[0] + g.count[1]); draws++; }
    };
    if (mode < 2) lines(false); else if (V.sel.size) lines(true);
    if (mode > 0 && V.groups.some((g) => g.count[1])) {              // see-through parts: their far sides, then their near ones
      use(P.part);
      gl.enable(gl.BLEND);
      gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      gl.enable(gl.CULL_FACE);
      if (cutOn) gl.disable(gl.CULL_FACE);
      else { gl.cullFace(gl.FRONT); parts(1); gl.cullFace(gl.BACK); }
      parts(1);
      gl.depthMask(true);
      gl.disable(gl.BLEND);
    }
    if (V.decals.length) {
      use(P.decal);
      gl.enable(gl.BLEND);
      gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.enable(gl.CULL_FACE);
      gl.cullFace(gl.BACK);
      gl.activeTexture(gl.TEXTURE0);
      gl.uniform1i(P.decal.u.u_tex, 0);
      for (const d of V.decals) {
        gl.bindVertexArray(d.vao);
        gl.bindTexture(gl.TEXTURE_2D, d.tex);
        gl.uniform3f(P.decal.u.u_len, d.lim[0], d.lim[1], d.alpha);
        gl.drawElementsInstanced(gl.TRIANGLES, d.n, gl.UNSIGNED_SHORT, 0, d.count);
        draws++;
        tris += d.n / 3 * d.count;
      }
      gl.disable(gl.BLEND);
    }
    gl.bindVertexArray(null);
    V.stats = { draws, triangles: tris };
    V.frames++;
  }
  let asked = false;
  function invalidate() {
    V.dirty = true;
    if (asked || !V.visible) return;
    asked = true;
    requestAnimationFrame(() => { asked = false; if (V.visible && V.dirty && resize()) { V.dirty = false; draw(); } });
  }
  new ResizeObserver(() => { if (V.visible) { resize(); invalidate(); } }).observe(wrap);

  // ------------------------------------------------------------------ picking: the ray through the pointer against the triangles
  function pick(px, py) {
    if (!V.scene || !V.w) return null;
    const A = axes(), eye = eyeOf(A), k = 2 * Math.tan(FOV / 2) / V.h, x = (px - V.w / 2) * k, y = (V.h / 2 - py) * k;
    const dir = [0, 1, 2].map((i) => A.right[i] * x + A.up[i] * y - A.back[i]);
    const cut = V.cut.on !== "off" ? cutPlane() : null;
    let best = Infinity, hit = null, soft = Infinity, softHit = null;
    for (const s of V.shown || []) {
      const { m, p } = s, b = m.box;
      for (let q = 0; q < p.inst.length; q++) {
        const i = p.inst[q], o = p.out[q], c = Math.cos(i[3]), sn = Math.sin(i[3]);
        const e = [eye[0] - i[0] - V.explode * o[0], eye[1] - i[1] - V.explode * o[1], eye[2] - i[2] - V.explode * o[2]];
        const E = [e[0], e[1] * c + e[2] * sn, e[2] * c - e[1] * sn], D = [dir[0], dir[1] * c + dir[2] * sn, dir[2] * c - dir[1] * sn];
        let t0 = 0, t1 = Infinity;
        for (let a = 0; a < 3 && t0 <= t1; a++) { const inv = 1 / (Math.abs(D[a]) < 1e-15 ? 1e-15 : D[a]), u = (b[a] - 1e-6 - E[a]) * inv, v = (b[a + 3] + 1e-6 - E[a]) * inv; t0 = Math.max(t0, Math.min(u, v)); t1 = Math.min(t1, Math.max(u, v)); }
        const firm = s.alpha >= 0.6;
        if (t0 > t1 || t0 > (firm ? best : soft)) continue;
        const Vx = m.V, I = m.I;
        for (let f = 0; f < I.length; f += 3) {
          const a = I[f] * 6, bb = I[f + 1] * 6, cc = I[f + 2] * 6;
          const x1 = Vx[bb] - Vx[a], y1 = Vx[bb + 1] - Vx[a + 1], z1 = Vx[bb + 2] - Vx[a + 2], x2 = Vx[cc] - Vx[a], y2 = Vx[cc + 1] - Vx[a + 1], z2 = Vx[cc + 2] - Vx[a + 2];
          const hx = D[1] * z2 - D[2] * y2, hy = D[2] * x2 - D[0] * z2, hz = D[0] * y2 - D[1] * x2, det = x1 * hx + y1 * hy + z1 * hz;
          if (Math.abs(det) < 1e-18) continue;
          const sx = E[0] - Vx[a], sy = E[1] - Vx[a + 1], sz = E[2] - Vx[a + 2], u = (sx * hx + sy * hy + sz * hz) / det;
          if (u < 0 || u > 1) continue;
          const qx = sy * z1 - sz * y1, qy = sz * x1 - sx * z1, qz = sx * y1 - sy * x1, w = (D[0] * qx + D[1] * qy + D[2] * qz) / det;
          if (w < 0 || u + w > 1) continue;
          const t = (x2 * qx + y2 * qy + z2 * qz) / det;
          if (t <= 0 || t >= (firm ? best : soft)) continue;
          if (cut && cut[0] * (eye[0] + dir[0] * t) + cut[1] * (eye[1] + dir[1] * t) + cut[2] * (eye[2] + dir[2] * t) > cut[3]) continue;
          if (firm) { best = t; hit = s; } else { soft = t; softHit = s; }
        }
      }
    }
    return hit || softHit;                                        // a see-through part is chosen only where nothing firm lies behind it
  }

  // ------------------------------------------------------------------ pointer and keyboard
  let drag = null;
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    wrap.focus({ preventScroll: true });
    V.moveSeq = (V.moveSeq || 0) + 1;
    drag = { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, moved: false, pan: e.button !== 0 || e.shiftKey, multi: e.ctrlKey || e.metaKey };
    canvas.setPointerCapture(e.pointerId);
    hover.hidden = true;
    e.preventDefault();
  });
  let hoverAt = null;
  canvas.addEventListener("pointermove", (e) => {
    if (drag) {
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) < 4) return;
      drag.moved = true;
      canvas.classList.add("panning");
      drag.x = e.clientX; drag.y = e.clientY;
      if (drag.pan) pan(dx, dy); else { V.az -= dx * 0.4; V.el += dy * 0.35; turned(true); }
      return;
    }
    const r = canvas.getBoundingClientRect(), first = !hoverAt;
    hoverAt = [e.clientX - r.left, e.clientY - r.top];
    if (first) requestAnimationFrame(() => {                      // one look-up per frame, however fast the pointer moves
      const q = hoverAt;
      hoverAt = null;
      if (drag || !q) return;
      const s = pick(q[0], q[1]);
      canvas.classList.toggle("over-part", !!s);
      hover.hidden = !s;
      if (!s) return;
      hover.replaceChildren(onHover(s.p, s.cid));
      const right = q[0] > V.w / 2;                              // on the pointer's side with more room, whatever the name's length
      hover.style.left = right ? "auto" : `${q[0] + 14}px`;
      hover.style.right = right ? `${V.w - q[0] + 10}px` : "auto";
      hover.style.top = `${Math.min(q[1] + 14, V.h - 34)}px`;
    });
  });
  canvas.addEventListener("pointerup", (e) => {
    const d = drag;
    drag = null;
    canvas.classList.remove("panning");
    if (!d || d.moved || d.pan) return;
    const r = canvas.getBoundingClientRect(), s = pick(e.clientX - r.left, e.clientY - r.top);
    if (s) onSelect(s.cid, d.multi);
  });
  canvas.addEventListener("pointercancel", () => { drag = null; canvas.classList.remove("panning"); });
  canvas.addEventListener("pointerleave", () => { hover.hidden = true; });
  canvas.addEventListener("dblclick", () => fit());
  canvas.addEventListener("wheel", (e) => { e.preventDefault(); const r = canvas.getBoundingClientRect(); zoom(Math.exp(-clamp(e.deltaY, -240, 240) * 0.0015), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  wrap.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || (e.target !== wrap && e.target !== canvas)) return;
    const arrow = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (arrow && e.shiftKey) { pan(-arrow[0] * 40, arrow[1] * 40); announce("Moved"); }
    else if (arrow) { V.moveSeq = (V.moveSeq || 0) + 1; V.az += arrow[0] * 10; V.el += arrow[1] * 10; turned(); }
    else if (e.key === "+" || e.key === "=") { zoom(1.25); announce("Closer"); }
    else if (e.key === "-" || e.key === "_") { zoom(0.8); announce("Farther"); }
    else if (e.key === "Home" || e.key === "0") { look(HOME.az, HOME.el); announce(`The whole ${what}`); }
    else if (e.key >= "1" && e.key <= "6") { const f = FACES[+e.key - 1]; look(f[2], f[3]); announce(`Looking at the ${SIDE[f[0]] || f[0]}`); }
    else return;
    e.preventDefault();
  });

  // ------------------------------------------------------------------ tool bar
  const range = (idv, label, min, max, step, value, fn) => {
    const i = h("input", { type: "range", id: idv, min, max, step, value: String(value), "aria-label": label });
    const o = h("output", { for: idv });
    const say = () => { o.textContent = fn(+i.value); };
    i.addEventListener("input", say);
    o.textContent = fn(value, true);
    return { i, o, say };
  };
  const btn = (ic, label, fn, idv) => { const b = h("button.icon-btn", { type: "button", "aria-label": label, id: idv, onclick: fn }, icon(ic)); tooltip(b, label); return b; };
  const modeSeg = segmented({ label: "Drawn as", small: true, value: V.mode, options: [["wireframe", "Wireframe"], ["solid", "Solid"], ["realistic", "Realistic"]], onChange: (v) => setMode(v) });
  modeSeg.id = `${ID}-mode`;
  const ex = range(`${ID}-explode`, "Exploded view (percent)", 0, 100, 1, 0, (v, first) => { V.explode = v / 100; if (!first) { if (V.auto) fit(); else invalidate(); } return `${v} %`; });
  const seg = segmented({ label: "Section cut", small: true, value: "off", options: [["off", "None"], ["along", "Lengthwise"], ["across", "Across"]], onChange: (v) => setCut({ on: v }) });
  seg.id = `${ID}-cut`;
  const cutAt = range(`${ID}-cut-at`, "Position of the cut (percent)", 0, 100, 1, 50, (v, first) => { V.cut.at = v / 100; if (!first) invalidate(); return `${v} %`; });
  const cutTurn = range(`${ID}-cut-turn`, "Turn of the cut about the axis (degrees)", 0, 180, 5, 0, (v, first) => { V.cut.turn = v * RAD; if (!first) invalidate(); return `${v}°`; });
  const cutFlip = btn("move-horizontal", "Cut away the other side", () => setCut({ flip: !V.cut.flip }), `${ID}-cut-flip`);
  const cutBox = h("span.rd3-cutbox", { hidden: true }, h("label.rd-dial", { for: `${ID}-cut-at` }, "At", cutAt.i, cutAt.o), h("label.rd-dial", { for: `${ID}-cut-turn` }, "Turn", cutTurn.i, cutTurn.o), cutFlip);
  const see = h("input", { type: "checkbox", id: `${ID}-see` });
  see.addEventListener("change", () => setSee(see.checked));
  const stand = h("input", { type: "checkbox", id: `${ID}-stand` });
  stand.addEventListener("change", () => { V.up = stand.checked ? "standing" : "lying"; drawCube(); fit(); });
  const bar = h("div.rd-viewbar.rd3-bar", { role: "toolbar", "aria-label": "3-D view" }, modeSeg, plain ? null : h("label.rd-dial", { for: `${ID}-explode` }, "Exploded", ex.i, ex.o), h("span.grow"),
    h("span.rd3-group", btn("zoom-in", "Closer (+)", () => zoom(1.25), `${ID}-zin`), btn("zoom-out", "Farther (-)", () => zoom(0.8), `${ID}-zout`), btn("maximize-2", "Fit (Home)", () => fit(), `${ID}-fit`)),
    h("span.rd3-group", h("span.rd3-label", "Section"), seg), cutBox, plain ? null : h("label.rd-check", see, "See-through body"), h("label.rd-check", stand, `${ends[0]} up`));

  function setMode(m) { V.mode = m; modeSeg.setValue(m); if (V.scene && gl) { rebuild(); invalidate(); } }
  function setSee(on) { V.see = on ? 0.22 : 1; see.checked = on; if (V.scene && gl) { rebuild(); invalidate(); } }
  function setExplode(v) { ex.i.value = String(Math.round(v * 100)); ex.say(); }
  function setCut(c) {
    if (c.at !== undefined) { cutAt.i.value = String(Math.round(c.at * 100)); cutAt.say(); }
    if (c.turn !== undefined) { cutTurn.i.value = String(Math.round(c.turn / RAD)); cutTurn.say(); }
    Object.assign(V.cut, c);
    seg.setValue(V.cut.on);
    cutBox.hidden = V.cut.on === "off";
    cutTurn.i.parentElement.hidden = V.cut.on !== "along";
    invalidate();
  }
  function setVisible(on) { V.visible = on; if (on) { drawCube(); if (resize()) { if (V.scene && !V.fitted) fit(); V.dirty = true; invalidate(); } } else hover.hidden = true; }

  // ------------------------------------------------------------------ measuring (verify_T24 P3 to P5)
  /** The picture as it would be drawn now, read back: [width, height, RGBA bytes from the bottom up]. */
  function pixels() {
    resize();
    draw();
    const w = canvas.width, hh = canvas.height, d = new Uint8Array(w * hh * 4);
    gl.readPixels(0, 0, w, hh, gl.RGBA, gl.UNSIGNED_BYTE, d);
    return [w, hh, d];
  }
  /** Turning frames for `seconds`: the page's own work per frame, and the frames the screen showed. `readback`: one point of every frame is read, so that it is finished before the next one starts, and the
   *  screen is not waited for: how fast the view can be drawn, as view2d.js measures it (T32). */
  async function bench(seconds = 3, readback = false) {
    const work = [], times = [], az = V.az;
    let seen = null, differ = 0;
    const t0 = performance.now();
    while (performance.now() - t0 < seconds * 1000) {
      if (!readback || work.length % 20 === 19) await nextFrame();
      const a = performance.now();
      V.az += 1.5;
      drawCube();
      draw();
      if (readback) gl.readPixels(canvas.width >> 1, canvas.height >> 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
      work.push(performance.now() - a);
      times.push(a);
      if (work.length % 10 === 1) {
        const d = new Uint8Array(4 * 64 * 64);
        gl.readPixels((canvas.width >> 1) - 32, (canvas.height >> 1) - 32, 64, 64, gl.RGBA, gl.UNSIGNED_BYTE, d);
        let s = 0;
        for (let i = 0; i < d.length; i++) s = (s * 31 + d[i]) >>> 0;
        if (seen !== null && s !== seen) differ++;
        seen = s;
      }
    }
    V.az = az;
    turned(true);
    work.sort((a, b) => a - b);
    const gaps = times.slice(1).map((t, i) => t - times[i]).sort((a, b) => a - b), q = (v, f) => v[Math.min(v.length - 1, Math.floor(f * v.length))];
    return { frames: work.length, seconds: (times[times.length - 1] - times[0]) / 1000, fps: (times.length - 1) / ((times[times.length - 1] - times[0]) / 1000), work_ms: q(work, 0.5), work_p95_ms: q(work, 0.95),
      gap_p95_ms: q(gaps, 0.95), draw_calls: V.stats.draws, triangles: V.stats.triangles, frames_differ: differ, width: canvas.width, height: canvas.height,
      renderer: (() => { const x = gl.getExtension("WEBGL_debug_renderer_info"); return x ? gl.getParameter(x.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER); })() };
  }

  drawCube();
  return { el: wrap, bar, canvas, V, paint, setScene, setDesign, setSelection, previewLook, setMode, setSee, setExplode, setCut, setVisible, readColors, fit, look, zoom, pan, pick, have, pixels, bench, invalidate,
    failed: () => V.failed || null };
}
