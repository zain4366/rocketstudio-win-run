// Budgets tab of the Rocket Designer (T24, DES-14): the vehicle's margins against the project's safety limits, the mass of every subsystem with its
// growth margin against what was allotted to it, the impulse of every burn, and the same numbers as recorded at earlier iterations. All numbers are the
// sidecar's (GET /v1/design/build, the ones the strip shows); the page keeps what is typed. Nothing here makes a result out of date.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { card } from "../components/card.js";
import { numberInput } from "../components/inputs.js";
import { toastError } from "../components/toast.js";
import { verdictBadge } from "../pages/structures_common.js";
import { value, table, today, keeping, cell } from "./common.js";

const KIND = { stability: "stability", rail_exit: "speed", apogee: "apogee", main_descent: "speed", drogue_descent: "speed", max_mach: "mach" };
const limitOf = (r) => { const l = r.limit, k = KIND[r.id], q = (v) => value(v, k || "ratio");
  if (r.id === "apogee") return l.target_m ? [q(l.target_m), ` ± ${+(l.tolerance * 100).toPrecision(3)} %`] : ["no target yet"];
  const lo = Object.entries(l).find(([n, v]) => n.startsWith("min") && Number.isFinite(v)), hi = Object.entries(l).find(([n, v]) => /^(max|warn_above|ceiling)/.test(n) && Number.isFinite(v));
  return lo && hi ? [q(lo[1]), " to ", q(hi[1])] : lo ? ["at least ", q(lo[1])] : hi ? ["at most ", q(hi[1])] : ["—"]; };
const TRACKED = [["mass_kg", "Mass", "mass"], ["cg_x_m", "CG", "length"], ["cp_x_m", "CP", "length"], ["margin_cal", "Stability", "stability"], ["rail_exit_m_s", "Rail exit", "speed"], ["apogee_m", "Apogee", "apogee"],
  ["main_descent_m_s", "Main descent", "speed"], ["drogue_descent_m_s", "Drogue descent", "speed"]];

export function budgetsPage(ctx) {
  const el = h("div.rd-page", { id: "rd-budgets" });
  const S = { st: null, seq: 0, open: false };

  async function load() {
    const my = ++S.seq;
    try { const st = await api.get("/v1/design/build"); if (my === S.seq) { S.st = st; draw(); } } catch (e) { toastError("The budgets were not read", e); }
  }
  async function patch(p) {
    const my = ++S.seq;
    try { const st = await api.post("/v1/design/build/set", { patch: p }); await ctx.saved(st.revision); if (my === S.seq) { S.st = st; draw(); } } catch (e) { toastError("Not stored", e); draw(); }
  }
  const targets = (k, v) => { const t = { ...(S.st.build.targets || {}) }; if (v === null || Number.isNaN(v)) delete t[k]; else t[k] = v; patch({ targets: Object.keys(t).length ? t : null }); };
  const subsystems = (id, k, v) => patch({ subsystems: S.st.mass.rows.map((r) => ({ id: r.id, name: r.name, growth: r.growth, allotted_kg: r.allotted_kg, ...(r.id === id ? { [k]: v } : {}) })) });

  function draw() {
    const { mass, impulse, margins, build } = S.st, t = build.targets || {}, its = build.iterations || [];
    keeping(el, () => el.replaceChildren(h("div.rd-cols.tables",
      h("div.rd-col",
        card({ title: "Margins", id: "rd-margins-card", collapsible: false, subtitle: ["An estimate for this project's launch site, against the limits on the Safety checks tab: ", value(margins.launch.rail_length_m, "length"), ` of rail, ${+margins.launch.inclination_deg.toFixed(1)}° up, `, value(margins.launch.elevation_m, "altitude"), " above sea level, no wind"], body: [
          table({ id: "rd-margins", label: "Margins", head: ["Number", { text: "Now", right: true }, "Wanted", { text: "Room", right: true }, "Verdict"], rows: margins.rows.map((r) => [r.title, value(r.value, KIND[r.id] || "ratio"), h("span", limitOf(r)),
            value(r.margin, KIND[r.id] || "ratio"), h("span", { title: r.why }, verdictBadge(r.verdict))]) }),
          ...margins.rows.filter((r) => r.id === "apogee" && r.grown_m).map((r) => h("p.muted.small", { id: "rd-grown" }, "With every subsystem grown by its margin the apogee is ", value(r.grown_m, "apogee"), ".")),
          h("div.rd-fields", num1("Target apogee", "altitude", t.apogee_m, "rd-t-apogee", (v) => targets("apogee_m", v), 1, 1e6),
            plain("Allowed miss (%)", "rd-t-tol", t.apogee_tolerance ? +(t.apogee_tolerance * 100).toPrecision(6) : null, (v) => targets("apogee_tolerance", v === null ? null : v / 100), 0.1, 100, "5"))] }),
        card({ title: "Impulse of each burn", id: "rd-impulse-card", collapsible: false, body: [impulse.rows.length
          ? table({ id: "rd-impulse", label: "Impulse of each burn", head: ["Burn", "Motors", { text: "Impulse", right: true }, { text: "Propellant", right: true }, { text: "Vehicle at ignition", right: true }, { text: "Ideal speed gain", right: true }],
            rows: impulse.rows.map((r) => [`${r.burn} · ${r.name}`, r.motors.map((m) => `${m.count > 1 ? `${m.count} × ` : ""}${m.designation}`).join(", "), value(r.impulse_Ns, "impulse"), value(r.propellant_kg, "mass"), value(r.mass_kg, "mass"), value(r.dv_m_s, "speed")]),
            foot: [["All burns", impulse.configuration ? impulse.configuration.name : "", value(impulse.impulse_Ns, "impulse"), value(impulse.propellant_kg, "mass"), "", value(impulse.dv_m_s, "speed")]] })
          : h("p.muted", "No motor is chosen yet. Choose one in the editor of a motor mount."),
          h("div.rd-fields", num1("Impulse limit", "impulse", t.impulse_Ns, "rd-t-impulse", (v) => targets("impulse_Ns", v), 0.01, 1e9)),
          impulse.margin_Ns !== null && impulse.margin_Ns !== undefined ? h("p.small", { id: "rd-impulse-margin" }, impulse.margin_Ns >= 0 ? "Left under the limit: " : "Over the limit by ", value(Math.abs(impulse.margin_Ns), "impulse")) : null] })),
      h("div.rd-col",
        card({ title: "Mass of each subsystem", id: "rd-mass-card", collapsible: false, subtitle: mass.with_motor ? "At lift-off, with the motor" : "Without a motor", body: [
          table({ id: "rd-mass", label: "Mass of each subsystem", head: ["Subsystem", { text: "Mass now", right: true }, { text: "Growth (%)", right: true }, { text: "Expected", right: true }, { text: "Allotted", right: true }, { text: "Room", right: true }],
            rows: mass.rows.map((r) => [h("span", { title: r.parts.map((p) => p.name).join(", ") }, `${r.name} (${r.parts.length})`), value(r.mass_kg, "mass"),
              cell({ id: `rd-g-${r.id}`, label: `Growth of ${r.name} in percent`, v: +(r.growth * 100).toPrecision(6), number: true, max: 200, width: "4rem", blank: false, onChange: (v) => subsystems(r.id, "growth", v / 100) }),
              value(r.predicted_kg, "mass"), massCell(r), over(r.margin_kg)]),
            foot: [["All", value(mass.mass_kg, "mass"), "", value(mass.predicted_kg, "mass"), value(mass.target_kg ?? mass.allotted_kg, "mass"), over(mass.margin_kg)]] }),
          h("div.rd-fields", num1("Mass limit of the vehicle", "mass", t.mass_kg, "rd-t-mass", (v) => targets("mass_kg", v), 1e-4, 1e6)),
          details(mass)] })),
      h("div.rd-span",
        card({ title: "Design iterations", id: "rd-iter-card", collapsible: false, subtitle: "The numbers of a day, kept as they were", body: [
          h("div.rd-inline", h("label.field-label", { for: "rd-iter-name" }, "Name"), h("input.text-field", { id: "rd-iter-name", maxlength: "120", placeholder: "e.g. lighter fins" }), h("button.btn.primary", { type: "button", id: "rd-iter-add", onclick: record }, icon("plus"), "Record this design")),
          its.length ? iterations(its) : h("p.muted", "Nothing recorded yet. Record the design before and after a change to see what the change did.")] })))));
  }
  function over(v) { const e = value(v, "mass"); return Number.isFinite(v) && v < 0 ? h("span.warn-text", e) : e; }
  function num1(label, quantity, v, id, on, min, max) {
    const n = numberInput({ label, quantity, value: v ?? NaN, id, inline: true, min, max, onCommit: on });
    const x = Number.isFinite(v) ? h("button.icon-btn", { type: "button", id: `${id}-clear`, "aria-label": `Remove: ${label}`, onclick: () => on(null) }, icon("x")) : null;
    return h("div.rd-clearable", n, x);
  }
  function plain(label, id, v, on, min, max, dflt) { const i = cell({ id, label, v, number: true, min, max, width: "6rem", onChange: on }); i.placeholder = dflt; return h("div.field.inline", h("label.field-label", { for: id }, label), i); }
  function massCell(r) {
    const n = numberInput({ label: `Allotted to ${r.name}`, quantity: "mass", value: r.allotted_kg ?? NaN, id: `rd-a-${r.id}`, min: 0, max: 1e6, onCommit: (v) => subsystems(r.id, "allotted_kg", v) });
    n.classList.add("rd-bare");
    return n;
  }
  function details(mass) {
    const of = S.st.subsystem_of, rows = mass.rows.flatMap((r) => r.parts);
    const d = h("details", { id: "rd-part-of", open: S.open }, h("summary", "Which part belongs to which subsystem"), table({ label: "Subsystem of each part", head: ["Part", { text: "Mass", right: true }, "Subsystem"], rows: rows.map((p) => {
      const cid = p.id.replace(/^motor:/, "");
      if (p.id.startsWith("motor:") || of[cid] === undefined) return [p.name, value(p.mass_kg, "mass"), "Propulsion"];
      const s = h("select.text-field", { id: `rd-of-${cid}`, "aria-label": `Subsystem of ${p.name}` }, mass.rows.map((r) => h("option", { value: r.id }, r.name)));
      s.value = of[cid];
      s.addEventListener("change", () => patch({ part_of: { ...(S.st.build.part_of || {}), [cid]: s.value } }));
      return [p.name, value(p.mass_kg, "mass"), s];
    }) }));
    d.addEventListener("toggle", () => { S.open = d.open; });
    return d;
  }

  async function record() {
    const name = document.getElementById("rd-iter-name").value.trim(), my = ++S.seq;
    try { const st = await api.post("/v1/design/build/record", { date: today(), name }); await ctx.saved(st.revision); if (my === S.seq) { S.st = st; document.getElementById("rd-iter-name").value = ""; draw(); } } catch (e) { toastError("The design was not recorded", e); }
  }
  function iterations(its) {
    const now = its.map((x) => x.numbers);
    const step = (a, b, kind) => (Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) > 1e-9 * Math.max(Math.abs(a), Math.abs(b)) ? h("div.rd-step", a > b ? "+" : "−", value(Math.abs(a - b), kind)) : null);
    return table({ id: "rd-iter", label: "Design iterations", head: ["Iteration", ...TRACKED.map(([, t]) => ({ text: t, right: true })), ""],
      rows: its.map((x, i) => [h("td.rd-wrap", h("div", x.name || x.date), h("div.rd-step", [x.name ? x.date : null, x.motor || "no motor"].filter(Boolean).join(" · "))), ...TRACKED.map(([k, , kind]) => [value(x.numbers[k], kind), i ? step(x.numbers[k], now[i - 1][k], kind) : null]),
        h("button.icon-btn", { type: "button", "aria-label": `Remove the iteration of ${x.date}${x.name ? `, ${x.name}` : ""}`, onclick: () => patch({ iterations: its.length > 1 ? its.filter((_, j) => j !== i) : null }) }, icon("trash"))]).reverse() });
  }
  return { el, load };
}
