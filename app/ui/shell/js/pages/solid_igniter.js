// Solid Motor, Review tab: the igniter card (SOL-16, T32a). How much charge fills the motor's free volume with gas up to a chosen pressure, the
// published rule of thumb beside it, and what a charge at hand would do. Every number and sentence comes from the sidecar (/v1/solid/igniter); the
// choices are kept in the project, one undo step each. Performance only: the page says nothing about what an igniter is made of.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { fmt } from "../format.js";
import { numberInput } from "../components/inputs.js";
import { banner, toastError } from "../components/toast.js";
import { setLastAction } from "../shell.js";
import { figureFrame } from "./sheet.js";

const G = { unit: "g", sig: 3 };                                               // a charge is weighed in grams everywhere
const put = (el, ...xs) => el.replaceChildren(...xs.filter((x) => x !== null && x !== undefined));
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

export function igniterCard() {
  const frame = figureFrame("Igniter: how much charge", null, "solid-igniter");
  let st = null, seq = 0, shownFor = null;
  const fields = h("div.ig-inputs"), out = h("div.ig-results", { "aria-live": "polite" });
  frame.body.append(fields, out);
  const el = frame.el;
  el.hidden = true;

  const line = (my, ...parts) => {                                      // text with formatted SI values in it: strings or [value, kind, options]
    const s = h("span");
    Promise.all(parts.map((p) => (Array.isArray(p) ? fmt(p[0], p[1], p[2]).then((r) => r.text) : p))).then((t) => { if (my === seq) s.textContent = t.join(""); }).catch(() => { s.textContent = "—"; });
    return s;
  };

  async function choose(patch, what) {
    const next = { ...st.choice, ...patch };
    for (const k of Object.keys(next)) if (next[k] === null) delete next[k];
    if (next.material !== "own") delete next.force_J_kg;
    try { st = await api.post("/v1/solid/igniter", next); setLastAction(what); render(); return true; } catch (e) { toastError("Not changed", e); render(true); return false; }
  }

  function inputs(r) {
    const c = st.choice, mat = h("select.text-field", { id: "ig-material" }, st.materials.map((m) => h("option", { value: m.id, selected: m.id === c.material || null }, m.label)));
    mat.addEventListener("change", () => {
      if (mat.value === "own" && !c.force_J_kg) { shownFor = null; draft(mat); return; }
      choose({ material: mat.value }, "Igniter charge changed");
    });
    const f = (o) => h("div.ch-field", numberInput(o));
    put(fields, h("div.field", h("label.field-label", { for: "ig-material" }, "Charge"), mat), c.material === "own" ? force(c.force_J_kg) : null,
      f({ id: "ig-target", label: "Pressure to reach", quantity: "pressure", value: c.target_Pa ?? null, min: 1e4, max: 1e8, optional: true, auto: r.start_pressure_Pa, onCommit: (v) => choose({ target_Pa: v }, "Igniter: pressure to reach changed") }),
      f({ id: "ig-have", label: "Charge you have", quantity: "mass", unit: "g", value: c.charge_kg ?? null, min: 1e-6, max: 100, optional: true, empty: "none", onCommit: (v) => choose({ charge_kg: v }, "Igniter: charge at hand changed") }));
  }
  const force = (value) => h("div.ch-field", numberInput({ id: "ig-force", label: "Gas force from the datasheet", quantity: "specific_energy", unit: "kJ/kg", value: value ?? null, min: 2e4, max: 2e6, onCommit: (v) => choose({ material: "own", force_J_kg: v }, "Igniter: gas force entered") }));
  /** "From its datasheet" was chosen and no number is known yet: ask for it before anything is worked out. */
  function draft(mat) {
    if (!fields.querySelector("#ig-force")) mat.closest(".field").after(force(null));
    seq += 1;
    out.replaceChildren(h("p.small", { id: "ig-ask" }, "Enter the gas force (also called impetus) that the igniter's datasheet gives. The charge is worked out then."));
    fields.querySelector("#ig-force").focus();
  }

  function results(r) {
    const my = ++seq, pc = r.practice;
    const k = (label, content, sub, id) => h("div.kpi", { role: "group", "aria-label": label, id }, h("div.kpi-label", label), h("div.kpi-value", h("span.num", content)), h("div.kpi-sub.small.muted", sub));
    const warn = banner("warning", `${cap(r.label)}. The cold grain and the walls take heat from the igniter's gas, and this calculation leaves that out.`);
    warn.id = "ig-label";
    put(out, warn,
      h("div.kpi-row.sheet-kpis", k("Charge, by the gas law", line(my, [r.charge_kg, "mass", G]), r.material.label, "ig-charge"),
        k("Free volume", line(my, [r.free_volume_m3, "volume", { unit: "cm3" }]), "ports, gaps and head space at ignition", "ig-volume"),
        k("Pressure to reach", line(my, [r.target_Pa, "pressure"]), r.target_own ? "your own number" : "the burn's own pressure at its start", "ig-pressure"),
        k("Rule of thumb", line(my, [r.rule_kg, "mass", G]), "Sutton and Biblarz, by free volume alone", "ig-rule")),
      r.have ? h("p.small", { id: "ig-have-says" }, line(my, "The ", [r.have.charge_kg, "mass", G], " you have would make ", [r.have.pressure_Pa, "pressure"], `, ${(100 * r.have.of_start).toFixed(0)} % of the burn's pressure at its start.`)) : null,
      r.warnings.length ? h("ul.warn-list", { id: "ig-warnings" }, r.warnings.map((w) => h("li", icon("triangle-exclamation-point"), w))) : null,
      h("p.small", { id: "ig-practice" }, line(my, `In ${pc.motors} published motors the igniter that was used lay between 0.7 and 5 times the gas law's charge. The same shares here: `, [pc.low_kg, "mass", G], " to ", [pc.high_kg, "mass", G],
        `. It was ${pc.rule_low.toFixed(0)} to ${pc.rule_high.toFixed(0)} times the rule of thumb, so take that rule as the least.`)),
      h("p.small.muted.prop-source", h("strong", "Source: "), line(my, "gas law of NASA SP-8051 (1971) for a charge in a closed volume; gas force ", [r.material.force_J_kg, "specific_energy", { unit: "kJ/kg" }], `, ${r.material.source}. `,
        r.material.note ? `${r.material.note} ` : "", "The seven motors: Salama, Belal and Abdalla (2020).")));
  }

  function render(again = false) {
    el.hidden = !(st && st.solved && st.result);
    if (el.hidden) return;
    const key = JSON.stringify([st.choice, st.result.start_pressure_Pa]);
    if (again || key !== shownFor) {
      shownFor = key;
      const id = fields.contains(document.activeElement) ? document.activeElement.id : "";       // the fields are made anew: the one in use gets the focus back
      inputs(st.result);
      if (id && document.getElementById(id)) document.getElementById(id).focus();
    }
    results(st.result);
  }

  return { el, load: async () => { st = await api.get("/v1/solid/igniter"); render(); }, redraw: () => { if (st && st.result) results(st.result); }, get state() { return st; } };
}
