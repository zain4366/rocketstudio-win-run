// The Appearance tab of the component editor (T13; T24 for DES-08): colour, opacity, surface pattern, a colour for each side of a fin, and decals
// (words or a picture). Colours show in every view while they are being chosen; patterns, sides and decals show in the 3D view. Nothing here changes a
// number: appearance is not part of what a result is computed from.
import { h, icon } from "../dom.js";
import { numberInput } from "../components/inputs.js";
import { toast, toastError } from "../components/toast.js";

const PATTERN = [["none", "Plain"], ["metal", "Metal"], ["carbon", "Carbon weave"], ["wood", "Wood grain"], ["cardboard", "Spiral-wound tube"], ["rings", "Bands around"], ["stripes", "Stripes along"], ["checker", "Checkered"], ["spiral", "Spiral"]];
const FINS = ["trapezoid_fins", "elliptical_fins", "freeform_fins"], SKIN = ["nose_cone", "body_tube", "transition", ...FINS];
const MAX = 8, PICTURE_MAX = 270000;

/** What decides which fields there are; the editor draws the tab anew when it changes. */
export const looksKey = (c) => { const a = c.appearance || {}; return `${a.texture || ""}/${Object.keys(a.sides || {}).join("+")}/${(a.decals || []).map((d) => d.kind[0]).join("")}`; };

export function looksEditor(comps, { onCommand, onPreview = () => {}, onShow = null }) {
  const ids = comps.map((c) => c.id), one = comps.length === 1, look = () => comps[0].appearance || { color: "", opacity: 1 };
  const set = (path, value) => onCommand({ op: "set", ids, path: `appearance.${path}`, value });
  const refs = [];
  const colour = (idv, label, get, path, fallback) => {
    const i = h("input", { type: "color", id: idv, value: get() || fallback, "aria-label": label });
    i.addEventListener("input", () => { if (path === "color" || path === "color2") onPreview(ids, path, i.value); });
    i.addEventListener("change", () => set(path, i.value));
    refs.push(() => { if (document.activeElement !== i) i.value = get() || fallback; });
    return i;
  };
  const el = h("div.rd-ed-panel");
  const a = look();
  const col = colour("rd-colour", "Colour in the views", () => look().color, "color", "#8090a0");
  const op = h("input", { type: "range", min: "0.1", max: "1", step: "0.05", value: String(a.opacity ?? 1), id: "rd-opacity", "aria-label": "Opacity" });
  op.addEventListener("input", () => onPreview(ids, "opacity", parseFloat(op.value)));
  op.addEventListener("change", () => set("opacity", parseFloat(op.value)));
  refs.push(() => { if (document.activeElement !== op) op.value = String(look().opacity ?? 1); });
  el.append(h("div.rd-colour", col, h("label", { for: "rd-colour" }, "Colour"), h("button.btn.small", { type: "button", id: "rd-colour-reset", onclick: () => set("color", "") }, "Default colour")),
    h("label.field-label", { for: "rd-opacity" }, "Opacity"), op);

  // pattern
  const pat = h("select.text-field.rd-sel", { id: "rd-texture" }, PATTERN.map(([v, t]) => h("option", { value: v }, t)));
  pat.value = a.texture || "none";
  pat.addEventListener("change", () => set("texture", pat.value));
  refs.push(() => { if (document.activeElement !== pat) pat.value = look().texture || "none"; });
  el.append(h("div.field", h("label.field-label", { for: "rd-texture" }, "Surface pattern"), pat));
  if (a.texture && a.texture !== "metal") {
    const size = numberInput({ label: "Pattern repeats every", quantity: "length", value: a.texture_size_m ?? NaN, id: "rd-texture-size", inline: true, min: 0.0005, max: 2, onCommit: (v) => set("texture_size_m", v) });
    refs.push(() => { if (document.activeElement !== size.input && !size.input.dataset.dirty) size.setValue(look().texture_size_m ?? NaN); });
    el.append(h("div.rd-colour", colour("rd-colour2", "Second colour", () => look().color2, "color2", "#303840"), h("label", { for: "rd-colour2" }, "Second colour")), size);
  }

  // fin sides
  if (comps.every((c) => FINS.includes(c.type))) {
    const sides = a.sides || {};
    el.append(h("div.field", h("span.field-label", "Sides of the fins (seen from behind, fin pointing up)"), ...["left", "right"].map((k) => {
      const cb = h("input", { type: "checkbox", id: `rd-side-${k}`, checked: !!sides[k] });
      cb.addEventListener("change", () => { const next = { ...(look().sides || {}) }; if (cb.checked) next[k] = next[k] || "#d08a2e"; else delete next[k]; set("sides", next); });
      const pick = h("input", { type: "color", id: `rd-side-${k}-colour`, value: sides[k] || "#d08a2e", disabled: !sides[k], "aria-label": `Colour of the ${k} side` });
      pick.addEventListener("input", () => onPreview(ids, "sides", { ...(look().sides || {}), [k]: pick.value }));
      pick.addEventListener("change", () => set("sides", { ...(look().sides || {}), [k]: pick.value }));
      refs.push(() => { if (document.activeElement !== pick && (look().sides || {})[k]) pick.value = look().sides[k]; });
      return h("div.rd-colour", pick, h("label.rd-check", cb, `Own colour on the ${k}`));
    })));
  }

  // decals
  if (one && SKIN.includes(comps[0].type)) {
    const fin = FINS.includes(comps[0].type), list = () => (look().decals || []).map((d) => ({ ...d }));
    const put = (i, patch) => { const l = list(); l[i] = { ...l[i], ...patch }; set("decals", l); };
    const box = h("div.field", { id: "rd-decals" }, h("span.field-label", "Decals"));
    list().forEach((d, i) => {
      const slider = (key, label, min, max, step, shown) => {
        const r = h("input", { type: "range", min, max, step, value: String(d[key]), id: `rd-decal-${i}-${key}`, "aria-label": label }), o = h("output", shown(d[key]));
        r.addEventListener("input", () => { o.textContent = shown(+r.value); const l = list(); l[i] = { ...l[i], [key]: +r.value }; onPreview(ids, "decals", l); });
        r.addEventListener("change", () => put(i, { [key]: +r.value }));
        refs.push(() => { const v = (look().decals || [])[i]; if (v && document.activeElement !== r) { r.value = String(v[key]); o.textContent = shown(v[key]); } });
        return h("label.rd-decal-row", label, r, o);
      };
      const deg = (v) => `${Math.round(v * 180 / Math.PI)}°`, pc = (v) => `${Math.round(v * 100)} %`;
      const head = h("div.rd-colour", h("strong", d.kind === "text" ? "Words" : d.name || "Picture"), h("span.grow"),
        h("button.icon-btn", { type: "button", "aria-label": `Remove decal ${i + 1}`, id: `rd-decal-${i}-del`, onclick: () => set("decals", list().filter((_, k) => k !== i)) }, icon("trash")));
      const words = d.kind === "text" ? h("div.rd-colour", (() => {
        const t = h("input.text-field", { id: `rd-decal-${i}-text`, value: d.text, maxlength: "48", "aria-label": `Words of decal ${i + 1}` });
        t.addEventListener("change", () => { if (t.value.trim()) put(i, { text: t.value.trim() }); });
        refs.push(() => { const v = (look().decals || [])[i]; if (v && document.activeElement !== t) t.value = v.text; });
        return t;
      })(), (() => { const k = h("input", { type: "color", value: d.color || "#ffffff", id: `rd-decal-${i}-colour`, "aria-label": `Colour of decal ${i + 1}` }); k.addEventListener("change", () => put(i, { color: k.value })); return k; })()) : null;
      const size = numberInput({ label: "Height", quantity: "length", value: d.size_m, id: `rd-decal-${i}-size`, inline: true, min: 0.001, max: 2, onCommit: (v) => put(i, { size_m: v }) });
      refs.push(() => { const v = (look().decals || [])[i]; if (v && document.activeElement !== size.input && !size.input.dataset.dirty) size.setValue(v.size_m); });
      let side = null;
      if (fin) {
        const s = h("select.text-field.rd-sel", { id: `rd-decal-${i}-side`, "aria-label": "Side of the fin" }, [["both", "Both sides"], ["left", "Left side"], ["right", "Right side"]].map(([v, t]) => h("option", { value: v }, t)));
        s.value = d.side || "both";
        s.addEventListener("change", () => put(i, { side: s.value }));
        side = s;
      }
      box.append(h("div.card-like.rd-decal", head, words, size, slider("at", "Along the part", 0, 1, 0.01, pc),
        fin ? slider("out", "Out from the body", 0, 1, 0.01, pc) : slider("angle_rad", "Around the body", -3.1416, 3.1416, 0.0175, deg), slider("turn_rad", "Turned", -3.1416, 3.1416, 0.0175, deg), side));
    });
    const blank = (extra) => ({ at: 0.5, out: 0.45, angle_rad: Math.PI, size_m: 0.02, turn_rad: 0, side: "both", ...extra });
    const full = () => { if (list().length < MAX) return false; toast("info", `A part takes up to ${MAX} decals`); return true; };
    box.append(h("div.rd-colour",
      h("button.btn.small", { type: "button", id: "rd-decal-text", onclick: () => { if (!full()) set("decals", [...list(), blank({ kind: "text", text: "ROCKET", color: "#ffffff" })]); } }, icon("plus"), "Words"),
      h("button.btn.small", { type: "button", id: "rd-decal-image", onclick: () => { if (!full()) picture((p) => set("decals", [...list(), blank({ kind: "image", ...p, color: "" })])); } }, icon("image"), "Picture…")));
    el.append(box);
  }
  el.append(h("p.muted.small", "Patterns, fin sides and decals show in the 3D view, drawn as Realistic. They change no number."),
    onShow ? h("button.btn.small", { type: "button", id: "rd-look-show", onclick: () => onShow() }, "Show in the 3D view") : null);
  return { el, update: (next) => { comps = next; for (const r of refs) r(); } };
}

/** A PNG or JPEG file, made small enough to live in the project file. */
function picture(done) {
  const fi = h("input", { type: "file", accept: "image/png,image/jpeg", hidden: true });
  document.body.append(fi);
  fi.addEventListener("change", async () => {
    const f = fi.files[0];
    fi.remove();
    if (!f) return;
    try { done({ image: await shrink(f), name: f.name.slice(0, 80) }); } catch (e) { toastError("The picture was not added", { message: String(e.message || e), info: { message: `${f.name.slice(0, 60)} could not be read as a picture`, fix: "Choose a PNG or JPEG file." } }); }
  });
  fi.click();
}
export async function shrink(file) {
  const url = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(r.error); r.readAsDataURL(file); });
  const im = new Image();
  await new Promise((ok, no) => { im.onload = ok; im.onerror = () => no(new Error("not a picture")); im.src = url; });
  for (let side = 1024; side >= 64; side /= 2) {
    const k = Math.min(1, side / Math.max(im.naturalWidth, im.naturalHeight)), c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(im.naturalWidth * k));
    c.height = Math.max(1, Math.round(im.naturalHeight * k));
    c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
    const png = c.toDataURL("image/png");
    if (png.length <= PICTURE_MAX) return png;
    if (file.type === "image/jpeg") { const j = c.toDataURL("image/jpeg", 0.85); if (j.length <= PICTURE_MAX) return j; }
  }
  throw new Error("too large");
}
