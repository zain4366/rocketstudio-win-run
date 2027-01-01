// Flowfield Studio, the two cases of T29 (UX-CF1, UX-SM5; CFD-03, CFD-04, SOL-09; ADR-032): the gas in the bore of the project's solid motor at an instant of the burn, and the air round the rocket's
// body at one Mach number or many. What the page asks and says of them; the burn instant's picker is the Port flow tab's too.
import { h } from "../dom.js";
import { numberInput, segmented } from "../components/inputs.js";
import { format, num } from "../format.js";

const says = (...t) => h("p.small.muted", ...t);

/** What a case is made from: the module, where it is set up, and the words for it. */
export const SOURCE = {
  nozzle: { module: "nozzle", href: "#/nozzle", open: "Open the Nozzle page", what: "nozzle", icon: "waves-horizontal",
    start: "Start CFD to see the flow through the nozzle and in the plume. The mesh, the memory it takes and the time are on the left.",
    none: "A flow field starts from the project's nozzle, and there is none yet.", failed: "A flow field starts from the project's nozzle, and that could not be solved.", refuse: "The project has no nozzle yet: set it up on the Nozzle page", broken: "The project's nozzle could not be solved: see the Nozzle page" },
  solid: { module: "solid", href: "#/solid", open: "Open the Solid Motor page", what: "solid motor", icon: "wind",
    start: "Start CFD to see the gas flow from the burning grain to the nozzle at the chosen instant.",
    none: "Port flow starts from the project's solid motor, and there is none yet.", failed: "Port flow starts from the project's solid motor, and that could not be simulated.", refuse: "The project has no solid motor yet: set it up on the Solid Motor page", broken: "The project's solid motor could not be simulated: see the Solid Motor page" },
  design: { module: "design", href: "#/designer", open: "Open the Rocket Designer", what: "rocket", icon: "rocket",
    start: "Start CFD to see the air flow round the rocket's body. Several Mach numbers give a drag table for Aerodynamics.",
    none: "The flow round the outside starts from the project's rocket, and there is none yet.", failed: "The flow round the outside starts from the project's rocket, and its body cannot be used.", refuse: "The project has no rocket yet: build one on the Rocket Designer page", broken: "The rocket's body cannot be used: see the Rocket Designer page" },
};

/** {status, ready}: the state of the case's source in the project, and whether a mesh can be laid already. */
export function sourceState(page, name) {
  const s = page[name] || {};
  return { status: s.status, error: s.error, ready: name === "nozzle" ? s.contour !== null && s.contour !== undefined : name === "solid" ? !!s.instants : !!s.length_m };
}

/** The dropdown of UX-SM5: start, highest pressure, end, own time, with the times of this motor. onChange(instant). */
export function instantPicker({ page, value, id, onChange }) {
  const names = page.choices.instants, times = page.solid.instants || {}, sel = h("select.text-field", { id }, Object.entries(names).map(([k, text]) => h("option", { value: k, selected: k === value || null }, text)));
  sel.addEventListener("change", () => onChange(sel.value));
  for (const o of sel.options) if (times[o.value] !== undefined) format({ value: times[o.value], kind: "time" }).then((r) => { o.textContent = `${names[o.value]} (${r.text})`; }).catch(() => {});
  return h("div.field", h("label.field-label", { for: id }, "Instant of the burn"), sel);
}

/** The own time beside it, only for "Own time". */
export function ownTime({ page, value, id, onCommit }) {
  const t = page.solid.instants;
  return numberInput({ label: "Time in the burn", quantity: "time", value, inline: true, id, ...(t ? { min: t.from, max: t.to } : { min: 0 }), tip: { definition: "Time since ignition at which the flow in the port is worked out", source: "project file" }, onCommit });
}

/** What the change of the case writes: the two new ones are without friction and steady. */
export function caseChange(inp, id) {
  if (id === "nozzle") return { geometry_source: id };
  return { geometry_source: id, model: "euler", start: "steady", ...(id === "solid" ? { instant: inp.instant || "peak" } : {}) };
}

/** Below the case list. */
export function sourceLine(page, name) {
  const s = SOURCE[name], q = page[name] || {}, link = h("a", { href: s.href }, s.open);
  if (name === "solid") return h("p.small", { id: "cfd-source" }, q.instants ? [`${q.segments} segment${q.segments === 1 ? "" : "s"}, highest pressure `, num(q.peak_pressure_Pa, "pressure"), ". "] : q.status === "absent" ? "There is no solid motor yet. " : "The motor has not been simulated yet: Start CFD does that first. ", link);
  if (name === "design") return h("p.small", { id: "cfd-source" }, q.length_m ? [`${q.name || "Rocket"}, `, num(q.length_m, "length"), " long, ", num(q.diameter_m, "length"), " across. "] : q.error ? `${q.error.message}. ` : "There is no rocket yet. ", link);
  return null;
}

/** Inputs of the port: instant, and the space between the segments that the motor does not say. */
export function portInputs({ page, inp, est, set }) {
  const p = est && est.port;
  return [instantPicker({ page, value: inp.instant || "peak", id: "in-cfd-instant", onChange: (v) => set({ instant: v, ...(v === "custom" && inp.t_burn_s == null ? { t_burn_s: +(page.solid.instants ? page.solid.instants.peak : 1).toPrecision(4) } : {}) }, `Instant: ${page.choices.instants[v]}`) }),
    inp.instant === "custom" ? ownTime({ page, value: inp.t_burn_s ?? null, id: "in-cfd-t_burn_s", onCommit: (v) => set({ t_burn_s: v }, "Time in the burn changed") }) : null,
    p ? h("p.small.muted", { id: "cfd-port-state" }, "From the motor at this instant: ", num(p.motor_pressure_Pa, "pressure"), ", ", num(p.mass_flow_kg_s, "mass_flow"), ".") : null,
    numberInput({ label: "Gap between segments", quantity: "length", value: inp.gap_m ?? null, inline: true, optional: true, auto: p ? p.gap_m : undefined, min: 0, max: 1, id: "in-cfd-gap_m",
      tip: { definition: "Space between two segments, which the motor's inputs do not have; left empty: 3 % of the grain's diameter", source: "project file" }, onCommit: (v) => set({ gap_m: v }, "Gap changed") }),
    p && p.estimate ? h("p.small", { id: "cfd-port-estimate" }, "This port is not round. It is replaced by a round one of the same area: the mean flow along the port holds, the flow in slots and corners is not shown.") : null].filter(Boolean);
}

/** A list of Mach numbers as text: "0.4, 0.7, 1.1". Returns the numbers, or a sentence that says what is wrong. */
export function readMachs(text, [lo, hi], most) {
  const parts = String(text).split(/[\s,;]+/).filter(Boolean), out = [];
  if (!parts.length) return "Enter at least one Mach number";
  for (const p of parts) { const v = Number(p); if (!Number.isFinite(v)) return `${p} is not a number: write 0.4, 0.8, 1.2`; if (v < lo || v > hi) return `Mach ${p} is outside ${lo} to ${hi}`; out.push(v); }
  const list = [...new Set(out.map((v) => +v.toFixed(4)))].sort((a, b) => a - b);
  return list.length > most ? `${list.length} Mach numbers: a sweep has up to ${most}` : list;
}

/** Inputs of the air round the body. */
export function bodyInputs({ page, inp, set }) {
  const c = page.choices, list = inp.machs || c.machs, one = list.length === 1, d = page.design || {};
  const how = segmented({ label: "Mach numbers", options: [["one", "One"], ["sweep", "Sweep"]], value: one ? "one" : "sweep", small: true,
    onChange: (v) => set({ machs: v === "one" ? [list[Math.floor(list.length / 2)]] : null }, v === "one" ? "One Mach number" : "A sweep over Mach numbers") });
  how.id = "in-cfd-machs-how";
  const msg = h("div.field-msg", { id: "in-cfd-machs-msg", "aria-live": "polite" });
  const text = h("input.text-field", { id: "in-cfd-machs", type: "text", value: list.join(", "), autocomplete: "off", spellcheck: "false", "aria-describedby": "in-cfd-machs-msg" });
  const field = h("div.field", h("label.field-label", { for: "in-cfd-machs" }, one ? "Mach number" : "List"), text, msg);
  const take = () => {
    const got = readMachs(text.value, c.mach_range, one ? 1 : c.machs_max);
    field.classList.toggle("invalid", typeof got === "string");
    text.setAttribute("aria-invalid", String(typeof got === "string"));
    msg.textContent = typeof got === "string" ? got : "";
    if (typeof got !== "string" && JSON.stringify(got) !== JSON.stringify(list)) set({ machs: got }, got.length === 1 ? `Mach ${got[0]}` : `${got.length} Mach numbers`);
  };
  text.addEventListener("change", take);
  return [h("div.field", h("span.field-label", "Mach numbers"), how), field,
    numberInput({ label: "Altitude of the air", quantity: "altitude", value: inp.altitude_m ?? null, inline: true, optional: true, auto: 0, min: 0, max: 100000, id: "in-cfd-altitude_m",
      tip: { definition: "Height of the standard atmosphere the body flies in; it sets pressure and temperature, and the friction in the drag table", source: "project file" }, onCommit: (v) => set({ altitude_m: v }, "Altitude changed") }),
    h("p.small.muted", { id: "cfd-no-angle" }, "Angle of attack: 0°. The flow is worked out round the axis, and at an angle it is not round. The normal force stays with the Aerodynamics page."),
    (d.left_out || []).length ? h("p.small.muted", { id: "cfd-left-out" }, `Not in the flow: ${d.left_out.join(", ")}. Their drag comes from the drag build-up.`) : null,
    list.some((m) => m >= 0.95 && m <= 1.05) ? says(`Between Mach 0.95 and 1.05 the results are the least certain.`) : null].filter(Boolean);
}
