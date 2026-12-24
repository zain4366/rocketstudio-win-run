// SOL-12 (T21): the throat erosion input of the Solid Motor's nozzle card (rocketstudio.solid.erosion; V-SOL-12). Off by default
// (no erosion: the motor is solved exactly as before). On: the throat insert's material, the model (openMotor's pressure-linked
// coefficient, d(D_t)/dt = 2 c_e Pc, or a constant recession rate) and its rate, which the user enters or the Test Data page's
// Erosion tab fits from a static fire (TST-08, "Apply to motor": one undo step). Kn, Pc and thrust follow the eroding throat.
import { h } from "../dom.js";
import { numberInput, segmented } from "../components/inputs.js";
import { toast } from "../components/toast.js";

const MATERIALS = [["graphite", "Graphite"], ["phenolic", "Phenolic"], ["steel", "Steel"], ["aluminium", "Aluminium"], ["copper", "Copper"],
  ["ceramic", "Ceramic"], ["other", "Other"]];
const shown = (v) => (v ? String(+Number(v).toPrecision(6)) : "0");          // the field's text; the project keeps every digit until a new rate is typed
const MODELS = [["pressure", "Pressure-linked (openMotor)"], ["constant", "Constant rate"]];

export function erosionBlock(nz, commit, rerender) {
  const te = nz.throat_erosion;
  const box = h("input", { type: "checkbox", id: "in-solid-erosion-on", checked: !!te, "aria-label": "Throat erodes (SOL-12)" });
  box.addEventListener("change", async () => {
    if (box.checked) nz.throat_erosion = { material: "graphite", model: "pressure", rate: 0, source: "" };
    else delete nz.throat_erosion;
    await commit(box.checked ? "Throat erosion on (enter its rate)" : "Throat erosion off");
    if (rerender) rerender();
  });
  const out = [h("h4.sub", "Throat erosion (SOL-12)"), h("label.check", box, "The throat erodes during the burn")];
  if (!te) {
    out.push(h("p.small.muted", "Off: the throat keeps its diameter (the motor is solved as before)."));
    return out;
  }
  const mat = h("select.text-field", { id: "in-solid-erosion-material", "aria-label": "Throat insert material" }, MATERIALS.map(([v, l]) => h("option", { value: v }, l)));
  mat.value = te.material || "graphite";
  mat.addEventListener("change", async () => { te.material = mat.value; await commit(`Throat material: ${mat.value}`); });
  const model = segmented({ label: "Erosion model", small: true, value: te.model || "pressure", options: MODELS, onChange: async (v) => {
    te.model = v; te.rate = 0; te.source = ""; await commit(`Erosion model: ${v}`); if (rerender) rerender(); } });
  model.id = "in-solid-erosion-model";
  // what follows from the rate, brought up to date in place: drawing the card again would take the focus from the next field
  const note = h("p.small.muted", { id: "in-solid-erosion-note" }), src = h("p.small.mono", { id: "in-solid-erosion-source" });
  const show = () => {
    note.textContent = te.rate > 0 ? "Kn, chamber pressure and thrust follow the eroding throat; the area ratio falls as it grows (Review shows the throat over the burn)."
      : "Rate 0: no erosion yet. Enter the rate for this material, or fit it from a static fire: Test Data > Erosion.";
    src.textContent = te.source ? `Source: ${te.source}` : ""; src.hidden = !te.source;
  };
  // a rate typed here is no longer the static fire's
  const setRate = async (v, what) => { if (v !== te.rate) te.source = ""; te.rate = v; show(); await commit(what); };
  show();
  let rate;
  if ((te.model || "pressure") === "constant") {
    rate = numberInput({ label: "Recession rate (radial)", quantity: "speed", value: te.rate, inline: true, id: "in-solid-erosion-rate", min: 0, max: 1e-3,
      tip: { definition: "Radial recession of the throat surface; the diameter grows at twice this rate. Project input solid.nozzle.throat_erosion.rate (m/s)", source: "project file" },
      onCommit: (v) => setRate(v || 0, "Erosion rate changed") });
  } else {
    const i = h("input.num-field", { id: "in-solid-erosion-rate", type: "text", inputmode: "decimal", value: shown(te.rate),
      "aria-label": "Erosion coefficient c_e in m/(s Pa)" });
    i.addEventListener("change", async () => {
      const v = parseFloat(i.value);
      if (!Number.isFinite(v) || v < 0 || v > 1e-3) { toast("error", "Erosion coefficient: enter 0 to 1e-3 m/(s·Pa)"); i.value = shown(te.rate); return; }
      await setRate(v, `Erosion coefficient ${shown(v)} m/(s·Pa)`);
    });
    rate = h("div.field", h("label.field-label", { for: "in-solid-erosion-rate" }, "Erosion coefficient c_e"), h("div.num-input.te-rate", i, h("span.unit-text", "m/(s·Pa)")),
      h("div.field-msg.muted", "The throat surface recedes at c_e × Pc (openMotor's coefficient; a .ric file's erosionCoeff is this)."));
  }
  out.push(h("div.field", h("label.field-label", { for: "in-solid-erosion-material" }, "Throat insert"), mat),
    h("div.field", h("span.field-label", "Model"), model), rate,
    src, note,
    h("button.btn.small", { type: "button", id: "in-solid-erosion-fit", onclick: () => { location.hash = "#/test-data"; } }, "Fit it from a static fire"));
  return out.filter(Boolean);
}
