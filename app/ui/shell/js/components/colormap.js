// UX-T5 field colormaps (CFD, burnback, heat maps): perceptually uniform (viridis, magma, cividis),
// diverging blue-white-red (pressure, Cp), grey for log density, and our own high-contrast map for
// shocks, "Contrail". Picker with reverse toggle and min/max lock. Stops are sampled from the
// published maps (viridis/magma: van der Walt & Smith, matplotlib, CC0; cividis: Nuñez et al. 2018).
import { h, uid } from "../dom.js";

export const COLORMAPS = {
  viridis: { label: "Viridis", kind: "sequential", stops: ["#440154", "#472d7b", "#3b528b", "#2c728e", "#21918c", "#28ae80", "#5ec962", "#addc30", "#fde725"] },
  magma: { label: "Magma", kind: "sequential", stops: ["#000004", "#1c1044", "#4f127b", "#812581", "#b5367a", "#e55964", "#fb8761", "#fec287", "#fcfdbf"] },
  cividis: { label: "Cividis", kind: "sequential", stops: ["#00224e", "#123570", "#3b496c", "#575d6d", "#707173", "#8a8678", "#a59c74", "#c3b369", "#fee838"] },
  diverging: { label: "Blue–white–red (pressure, Cp)", kind: "diverging", stops: ["#2166ac", "#67a9cf", "#d1e5f0", "#f7f7f7", "#fddbc7", "#ef8a62", "#b2182b"] },
  grey: { label: "Grey (log density)", kind: "sequential", stops: ["#000000", "#ffffff"] },
  contrail: { label: "Contrail (high-contrast shocks)", kind: "cyclic-contrast", stops: ["#000000", "#1a1a6e", "#0057ff", "#00d4ff", "#ffffff", "#ffe100", "#ff5a00", "#b00000"] },
};

const hex = (s) => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16));

/** Colour at t in [0, 1] as [r, g, b] (linear interpolation between stops). */
export function sample(name, t, reverse = false) {
  const st = (COLORMAPS[name] || COLORMAPS.viridis).stops;
  let x = Math.min(1, Math.max(0, reverse ? 1 - t : t)) * (st.length - 1);
  const i = Math.min(st.length - 2, Math.floor(x));
  x -= i;
  const a = hex(st[i]), b = hex(st[i + 1]);
  return a.map((v, k) => Math.round(v + (b[k] - v) * x));
}

/** The same colour as a CSS colour string (for canvas strokes and SVG). */
export function cssColor(name, t, reverse = false) {
  const [r, g, b] = sample(name, t, reverse);
  return `rgb(${r}, ${g}, ${b})`;
}

const light = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };

/** A computed CSS colour, "rgb(1, 2, 3)" or "color(srgb 0.1 0.2 0.3)" (what color-mix gives), as [r, g, b] from 0 to 255. */
export function rgbOf(css) { const v = (String(css).match(/[\d.]+(?:e-?\d+)?/g) || []).slice(0, 3).map(Number); return v.length < 3 ? [0, 0, 0] : String(css).startsWith("color(") ? v.map((x) => x * 255) : v; }

/** T32 (UX-A1): the longest part [from, to] of a map in which thin lines still stand out from their ground ([r, g, b]) by `need`:1. A map runs from near black to near white, so on every ground one end of
 *  it cannot be seen as a line. Lines and their legend both use this part. */
export function lineRange(name, ground, need = 3) {
  const g = light(ground), N = 200, ok = Array.from({ length: N + 1 }, (_, i) => { const c = light(sample(name, i / N)); return (Math.max(c, g) + 0.05) / (Math.min(c, g) + 0.05) >= need; });
  let best = [0, N], from = -1, size = 0;
  for (let i = 0; i <= N + 1; i++) { if (ok[i] && from < 0) from = i; if (!ok[i] && from >= 0) { if (i - from > size) { size = i - from; best = [from, i - 1]; } from = -1; } }
  return [best[0] / N, best[1] / N];
}

export function gradientCanvas(name, reverse = false, w = 240, hgt = 14, [from, to] = [0, 1]) {
  const c = h("canvas.cmap-bar", { width: String(w), height: String(hgt), role: "img", "aria-label": `${(COLORMAPS[name] || {}).label} colour scale${reverse ? ", reversed" : ""}` });
  const g = c.getContext("2d");
  for (let x = 0; x < w; x++) {
    const [r, gg, b] = sample(name, from + (to - from) * x / (w - 1), reverse);
    g.fillStyle = `rgb(${r},${gg},${b})`;
    g.fillRect(x, 0, 1, hgt);
  }
  return c;
}

/** Picker: colormap select, live preview, reverse toggle, min/max with lock (UX-T5). */
export function colormapPicker({ value = "viridis", reverse = false, min = 0, max = 1, locked = false, unit = "", onChange, id: given } = {}) {
  const id = given || uid("cmap");
  const state = { value, reverse, min, max, locked };
  const sel = h("select.text-field.cmap-select", { id: `${id}-sel`, "aria-label": "Colormap" },
    Object.entries(COLORMAPS).map(([k, m]) => h("option", { value: k, selected: k === value || null }, m.label)));
  const rev = h("input", { type: "checkbox", id: `${id}-rev`, checked: reverse || null });
  const lock = h("input", { type: "checkbox", id: `${id}-lock`, checked: locked || null });
  const lo = h("input.text-field.cmap-num", { type: "text", inputmode: "decimal", value: String(min), "aria-label": `Colour scale minimum${unit ? ` (${unit})` : ""}`, disabled: !locked || null });
  const hi = h("input.text-field.cmap-num", { type: "text", inputmode: "decimal", value: String(max), "aria-label": `Colour scale maximum${unit ? ` (${unit})` : ""}`, disabled: !locked || null });
  const preview = h("div.cmap-preview");
  const el = h("div.cmap-picker", { id, dataset: { component: "UX-T5" } },
    h("div.field", h("label.field-label", { for: `${id}-sel` }, "Colormap"), sel), preview,
    h("div.cmap-row", h("label.check", rev, "Reverse"), h("label.check", lock, "Lock range"), lo, h("span.muted", "to"), hi, unit ? h("span.unit-text", unit) : null));
  const fire = () => { if (onChange) onChange({ ...state }); };
  const draw = () => preview.replaceChildren(gradientCanvas(state.value, state.reverse));
  sel.addEventListener("change", () => { state.value = sel.value; draw(); fire(); });
  rev.addEventListener("change", () => { state.reverse = rev.checked; draw(); fire(); });
  lock.addEventListener("change", () => { state.locked = lock.checked; lo.disabled = hi.disabled = !lock.checked; fire(); });
  const num = (inp, key) => inp.addEventListener("change", () => {
    const v = Number(inp.value);
    if (Number.isFinite(v)) { state[key] = v; fire(); } else inp.value = String(state[key]);
  });
  num(lo, "min"); num(hi, "max");
  draw();
  el.getState = () => ({ ...state });
  return el;
}
