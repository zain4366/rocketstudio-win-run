// What the pages that show a flow field share (T28, T29): the quantities with their units and first colours, words for a run's end, and texts for sizes and times.
import { h, icon, digits } from "../dom.js";
import { format } from "../format.js";

export const LABEL = "Nonreacting, preliminary";
// value kinds of the quantities (units through the sidecar) and the colours each starts with
export const KIND = { mach: "mach", pressure_Pa: "pressure", density_kg_m3: "density", temperature_K: "temperature", speed_m_s: "speed", axial_velocity_m_s: "speed", radial_velocity_m_s: "speed", pressure_coefficient: "ratio", density_gradient: "ratio", eddy_viscosity_ratio: "ratio" };
export const MAPS = { mach: "viridis", pressure_Pa: "viridis", density_kg_m3: "grey", temperature_K: "magma", speed_m_s: "cividis", axial_velocity_m_s: "diverging", radial_velocity_m_s: "diverging", pressure_coefficient: "diverging", density_gradient: "contrail", eddy_viscosity_ratio: "viridis" };
export const PRESETS = [["draft", "Draft"], ["coarse", "Coarse"], ["medium", "Medium"], ["fine", "Fine"], ["custom", "Own"]];
const N0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });                        // made with the module, which loads ahead: the first one takes 10 ms and more
export const n0 = (x) => N0.format(Math.round(x));
export const megabytes = (b) => (b >= 1e9 ? `${(b / 1e9).toFixed(b >= 1e10 ? 0 : 1)} GB` : `${(b / 1e6).toFixed(b >= 1e8 ? 0 : 1)} MB`);
export const span = (s) => (s < 1 ? "under a second" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
export const between = (a, b) => { const x = span(a), y = span(b), u = / (s|min|h)$/; return x === y ? `about ${x}` : (x.match(u) || [])[1] === (y.match(u) || [])[1] ? `${x.replace(u, "")} to ${y}` : `${x} to ${y}`; };
export const percent = (x) => (x === null || x === undefined ? "—" : `${(100 * x).toFixed(Math.abs(x) < 1e-3 ? 4 : 2)} %`);

const VERDICT = { converged: ["circle-check", "success", "Converged"], floor: ["circle-check", "success", "Converged to the limit of 32-bit numbers"], not_converged: ["triangle-exclamation-point", "warning", "Not converged"], ended: ["circle-check", "success", "Ran to its end"], not_ended: ["triangle-exclamation-point", "warning", "Stopped before its end"], diverged: ["circle-x", "danger", "Diverged"] };
export const verdictBadge = (c, id) => { const [ic, tone, text] = VERDICT[c.verdict] || VERDICT.not_converged; return h(`span.badge.${tone}`, { id: id || null, dataset: { verdict: c.verdict } }, icon(ic), h("span", text)); };
export const labelBadge = (id = null) => h("span.badge.info", { id, title: "One gas that does not react; not combustion CFD, not conjugate heat transfer" }, icon("info"), h("span", LABEL));

/** value in SI -> value in the shown unit, by the two numbers the sidecar gives: {a, b, unit}. */
export async function unitOf(kind) {
  if (kind === "none") return { a: 1, b: 0, unit: "" };
  const [z, o] = await Promise.all([format({ value: 0, kind }), format({ value: 1000, kind })]);
  return { a: (o.value_in_unit - z.value_in_unit) / 1000, b: z.value_in_unit, unit: kind === "ratio" || kind === "mach" ? "" : o.unit_text || o.unit || "" };
}
/** The units of every quantity and of a length, as they are shown now. */
export async function unitsOf() {
  const names = Object.keys(KIND), [length, ...all] = await Promise.all([unitOf("length"), ...names.map((k) => unitOf(KIND[k]))]), out = Object.fromEntries(names.map((k, i) => [k, all[i]]));
  out.density_gradient = { a: 1, b: 0, unit: "" };
  return { fields: out, length: { per_m: length.a, unit: length.unit } };
}
export const say = (u, v) => `${digits(u.a * v + u.b, 4)}${u.unit ? ` ${u.unit}` : ""}`;

/** What the result's case is called: "Port flow, highest pressure"; "Outside of the rocket, Mach 2". */
export function caseName(v) {
  const c = v.case;
  if (c.source === "solid") return `Port flow, ${c.instant === "custom" ? "" : `${c.instant_name.charAt(0).toLowerCase()}${c.instant_name.slice(1)}, `}${digits(c.t_s, 3)} s`;
  if (c.source === "design") return `Outside of the rocket, Mach ${c.mach}`;
  return `${c.name}, ${c.start === "sudden" ? "sudden start" : "steady"}`;
}
