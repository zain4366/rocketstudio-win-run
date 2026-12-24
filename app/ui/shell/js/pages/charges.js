// Structures & Recovery, tab "Charge & vents" (UX-SR5; STR-14, T24a): the black powder that opens each bay, whether its shear pins hold in
// flight and let go, and the vent holes of the altimeter bay. Every bay starts from the rocket's own tubes; the user can enter other numbers or
// add a bay. Grams, forces, verdicts and holes come from the sidecar (/v1/charges); every edit is one undo step of the project.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { fmt } from "../format.js";
import { refresh } from "../project.js";
import { card } from "../components/card.js";
import { numberInput } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { banner, toastError } from "../components/toast.js";
import { modal } from "../components/modal.js";
import { setLastAction } from "../shell.js";
import { openPage } from "../search.js";
import { figure } from "./structures_common.js";

export const CHARGE_TAB = "Charge & vents";
const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const VERDICT = { ok: ["Holds and lets go", "circle-check", "success"], two_pins_at_least: ["Too few pins", "triangle-exclamation-point", "warning"], too_few_pins: ["Too few pins", "circle-x", "danger"],
  too_many_pins: ["Too many pins", "circle-x", "danger"], no_count_works: ["No count works", "circle-x", "danger"], charge_too_small: ["Charge too small", "circle-x", "danger"] };
const LIMITED = { pressure: "the usual pressure for small tubes", force: "the most force on the bulkheads", own: "your own pressure" };
const KPA = { overrides: { pressure: "kPa" } }, G = { unit: "g" };                 // powder is weighed in grams everywhere
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

export function chargesTab(sheet) {
  let st = null, seq = 0;
  const cards = h("div.inputs-stack", { id: "ch-inputs" });
  const patch = async (body, what) => { try { st = await api.post("/v1/charges/set", body); setLastAction(what); render(); return true; } catch (e) { toastError("Not changed", e); render(); return false; } };
  /** Text with formatted SI values in it: parts are strings or [value, kind, options]. */
  const line = (...parts) => {
    const my = seq, el = h("span");
    Promise.all(parts.map((p) => (Array.isArray(p) ? fmt(p[0], p[1], p[2]).then((r) => r.text) : p))).then((t) => { if (my === seq) el.textContent = t.join(""); }).catch(() => { el.textContent = "—"; });
    return el;
  };

  // ------------------------------------------------------------------ inputs, one card per bay
  function bayCard(b) {
    const own = b.source === "own", id = (k) => `ch-${k}-${b.key}`;
    const set = (values, what) => patch({ bay: b.key, values }, `${b.name}: ${what}`);
    const back = (k) => (!own && b.entered[k] !== undefined && b.entered[k] !== null ? h("button.link-btn.small", { type: "button", id: id(`back-${k}`), onclick: () => set({ [k]: null }, "the rocket's own number") }, icon("rotate-ccw"), "The rocket's") : null);
    const input = (k, label, quantity, value, lo, hi, extra = {}) => h("div.ch-field", numberInput({ id: id(k), label, quantity, value, min: lo, max: hi, inline: true, ...extra, onCommit: (v) => set({ [k]: v }, `${label.toLowerCase()} changed`) }), back(k));
    const pin = h("select.text-field", { id: id("pin"), "aria-label": `${b.name}: shear pin` }, st.pins.map((p) => h("option", { value: p.id, selected: b.pins && b.pins.pin_id === p.id || null }, p.label)));
    pin.addEventListener("change", () => set({ pin_id: pin.value }, "shear pin changed"));
    const count = h("select.text-field", { id: id("count"), "aria-label": `${b.name}: number of pins` }, h("option", { value: "" }, "The fewest that hold"), Array.from({ length: 12 }, (_, i) => h("option", { value: String(i + 1), selected: b.pins && b.pins.chosen && b.pins.count === i + 1 || null }, String(i + 1))));
    count.addEventListener("change", () => set({ count: count.value ? Number(count.value) : null }, "number of pins changed"));
    const pid = b.pins ? b.pins.pin_id : null, ownPressure = b.entered.pressure_Pa !== undefined;
    const reset = Object.keys(b.entered).some((k) => !own || !["diameter_m", "length_m"].includes(k));
    return card({ title: b.name, id: `ch-bay-${b.key}`, collapsible: false, subtitle: own ? "Your own bay" : `Holds ${b.devices.join(", ")}`, body: h("fieldset.ch-bay", { dataset: { bay: b.key } }, h("legend.sr-only", b.name),
      input("diameter_m", "Inside diameter", "length", b.diameter_m, 0.005, 5), input("length_m", "Length the gas fills", "length", b.length_m, 0.005, 20),
      input("taken_m3", "Volume of packed parts", "volume", b.taken_m3, 0, 100), h("div.ch-field", numberInput({ id: id("pressure_Pa"), label: "Pressure to reach", quantity: "pressure", value: b.pressure_Pa, min: 1000, max: 2e6, inline: true, onCommit: (v) => set({ pressure_Pa: v }, "pressure changed") }),
        ownPressure ? h("button.link-btn.small", { type: "button", id: id("back-pressure_Pa"), onclick: () => set({ pressure_Pa: null }, "the rule's pressure") }, icon("rotate-ccw"), "The rule's") : null),
      h("div.sr-grid", h("label", { for: pin.id }, "Shear pin"), pin, pid === "none" ? null : [h("label", { for: count.id }, "Pins"), count]),
      pid === "custom" ? input("strength_N", "One pin shears at", "force", b.pins.pin_N, 0.1, 1e5) : null,
      h("div.btn-row", own ? h("button.btn.small", { type: "button", id: id("remove"), onclick: () => patch({ remove: b.key }, "Bay removed") }, icon("trash"), "Remove this bay") : null,
        reset ? h("button.btn.small", { type: "button", id: id("reset"), onclick: () => patch({ bay: b.key, values: null }, `${b.name}: entries cleared`) }, icon("rotate-ccw"), "Clear my entries") : null)) });
  }
  function addBay() {
    const v = { diameter_m: null, length_m: null }, name = h("input.text-field", { type: "text", id: "ch-new-name", maxlength: "60", "aria-label": "Name of the bay", placeholder: "Drogue bay" });
    const f = (k, label) => numberInput({ id: `ch-new-${k}`, label, quantity: "length", value: null, min: 0.005, max: k === "length_m" ? 20 : 5, onCommit: (x) => { v[k] = x; } });
    modal({ title: "Add a bay of your own", body: h("div.arc-flight-form", h("div.field", h("label.field-label", { for: "ch-new-name" }, "Name"), name), f("diameter_m", "Inside diameter"), f("length_m", "Length the gas fills")),
      actions: [{ label: "Cancel" }, { label: "Add", primary: true, onClick: () => patch({ add: { ...(name.value.trim() ? { name: name.value.trim() } : {}), ...v } }, "Bay added") }] });
    requestAnimationFrame(() => requestAnimationFrame(() => name.focus()));
  }
  function ventCard() {
    const v = st.vents, set = (values, what) => patch({ vents: values }, what);
    const sel = h("select.text-field", { id: "ch-vent-bay", "aria-label": "Altimeter bay" }, v.bays.map((b) => h("option", { value: b.key, selected: v.bay === b.key || null }, `${b.name}${b.altimeter ? " (holds an altimeter)" : ""}`)), h("option", { value: "own", selected: v.bay === "own" || null }, "Your own numbers"));
    sel.addEventListener("change", () => set(sel.value === "own" ? { bay: "own", ...(v.diameter_m ? { diameter_m: v.diameter_m, length_m: v.length_m } : {}) } : { bay: sel.value }, "Altimeter bay changed"));
    const ports = h("select.text-field", { id: "ch-vent-ports", "aria-label": "Number of holes" }, [1, 2, 3, 4, 5, 6, 8].map((n) => h("option", { value: String(n), selected: v.ports === n || null }, String(n))));
    ports.addEventListener("change", () => set({ ports: Number(ports.value) }, "Number of holes changed"));
    const len = (k, label, hi) => h("div.ch-field", numberInput({ id: `ch-vent-${k}`, label, quantity: "length", value: v[k], min: 0.005, max: hi, inline: true, onCommit: (x) => set({ [k]: x }, `${label} changed`) }));
    return card({ title: "Altimeter bay: vent holes", id: "ch-vents-in", collapsible: false, body: [h("div.sr-grid", h("label", { for: sel.id }, "Bay"), sel, h("label", { for: ports.id }, "Holes"), ports), len("diameter_m", "Inside diameter", 5), len("length_m", "Length", 20)] });
  }

  // ------------------------------------------------------------------ results
  function bayResult(b) {
    const f = figure(`${b.name}: ejection charge`);
    f.el.dataset.bay = b.key;
    if (b.bp_g === null) { put(f.body, banner("error", `${cap(b.error.message)}. ${cap(b.error.fix || "")}`)); return f.el; }
    const p = b.pins, v = VERDICT[p.verdict], motor = b.fired_by.length && b.fired_by.every((x) => x === "motor");
    const kpiOf = (label, content, sub, id) => h("div.kpi", { role: "group", "aria-label": label, id }, h("div.kpi-label", label), h("div.kpi-value", h("span.num", content)), h("div.kpi-sub.small.muted", sub));
    const same = b.same_as_recovery;
    put(f.body, h("div.kpi-row.sheet-kpis", kpiOf("Black powder", line([b.bp_g / 1000, "mass", G]), st.label, `ch-bp-${b.key}`), kpiOf("Pressure", line([b.pressure_Pa, "pressure", KPA]), LIMITED[b.limited_by], `ch-p-${b.key}`),
      kpiOf("Push on the bulkhead", line([b.force_N, "force"]), line([b.free_length_m, "length"], " of free tube"), `ch-f-${b.key}`)),
    h("div.ch-pins", { id: `ch-verdict-${b.key}`, dataset: { verdict: p.verdict || "none" } }, v ? h(`span.badge.${v[2]}`, icon(v[1]), h("span", v[0])) : h("span.badge.neutral", icon("minus"), h("span", "Pins not checked")),
      p.count !== null ? h("span", `${p.count} × ${p.pin}`) : h("span", cap(p.pin)), p.why ? h("p.small", `${cap(p.why)}.`) : null,
      p.verdict === "ok" ? h("p.small.muted", line("All pins together shear at ", [p.shear_all_N, "force"], " at most, with the safety factor; the charge pushes with ", [b.force_N, "force"], `. ${p.n_min === p.n_max ? `Only ${p.n_min} pins work` : `${p.n_min} to ${p.n_max} pins work`}.`)) : null,
      p.pressure_needed_Pa ? h("p.small", { id: `ch-need-${b.key}` }, line(`${p.count ?? p.n_min} pins of this kind need `, [p.pressure_needed_Pa, "pressure", KPA], ".")) : null,
      p.verdict && !p.hold_known ? h("p.small.muted", "The load on this joint in flight is known once the Recovery is solved; until then only the opening is checked.") : null),
    h("p.small", { id: `ch-tests-${b.key}` }, line(`In ${b.tests.count} published ground tests the charge that opened the rocket was more than the calculated one. The same shares here: `, [b.tests.low_g / 1000, "mass", G], " to ", [b.tests.high_g / 1000, "mass", G], ".")),
    motor ? h("p.small.muted", "This bay is opened by the motor's own ejection charge; the number shows what the bay needs.") : null,
    b.source === "design" ? h("div.btn-row", h("button.btn", { type: "button", id: `ch-use-${b.key}`, disabled: same === true || null, onclick: async () => {
      try { st = await api.post("/v1/charges/use", { bay: b.key }); setLastAction(`${b.name}: charge used in Recovery`); render(); refresh(); } catch (e) { toastError("Not used", e); }
    } }, icon(same === true ? "check" : "arrow-right"), same === true ? "Recovery uses this" : "Use in Recovery"), same === false ? h("span.small.muted", line("Recovery has ", [b.recovery.bp_g / 1000, "mass", G], ".")) : null) : null);
    return f.el;
  }
  function ventResult() {
    const v = st.vents, r = v.result, f = figure(`Vent holes: ${v.name}`);
    f.el.id = "ch-vents";
    if (!r) { put(f.body, h("p.muted", "Choose the bay that holds the altimeter, or enter its size.")); return f.el; }
    put(f.body, h("table.pk-table", { id: "ch-vent-table" }, h("thead", h("tr", ["Rule", `Each of ${r.ports} hole${r.ports > 1 ? "s" : ""}`, "Drill to take", "Where it comes from"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", r.methods.map((m) => h("tr", { dataset: { method: m.id } }, h("th", { scope: "row" }, m.title, h("div.small.muted", cap(m.what))), h("td.mono", line([m.hole_m, "length"])), h("td", `${m.drill.inch} in or ${m.drill.mm} mm`), h("td.small", `${m.source.author}, ${m.source.title}. `, h("span.mono.wrap", m.source.url)))))),
    h("p.small", r.place), r.ports < 3 ? banner("info", r.ports_note) : null, h("p.small.muted", `${cap(st.label)}: a test in a vacuum jar or on the first flight shows whether the altimeter sees the pressure.`));
    return f.el;
  }
  function sources() {
    const f = figure("Method and sources"), s = st.sources, line_ = (what, x) => h("li.small", `${what}: ${x.author}, ${x.title}. `, h("span.mono.wrap", x.url));
    f.el.id = "ch-sources";
    put(f.body, h("p.small", `${cap(st.rule.what)}. ${cap(st.rule.constants)}. The heat lost to the tube, leaks and damp powder are left out.`),
      h("ul.ch-sources", line_("Charge", s.charge), line_("Pins", s.pins_at_least), line_("Ground tests", s.ground_tests)), h("p.small.muted", `Read on ${st.read}.`),
      h("div.btn-row", h("button.btn", { type: "button", id: "ch-to-pack", onclick: () => openPage("certification", "Document packs") }, icon("file-text"), "In the level 3 package"), h("span.small.muted", "The package prints these numbers with empty lines for the ground tests.")));
    return f.el;
  }

  function render() {
    seq += 1;
    const b = banner("warning", `${cap(st.label)}. Fly only with a charge that has opened this rocket on the ground, tested with the powder, pins and packing you will fly.`);
    b.id = "ch-label";
    put(cards, st.bays.map(bayCard), h("button.btn", { type: "button", id: "ch-add", disabled: st.own_left < 1 || null, onclick: addBay }, icon("plus"), "Add a bay of your own"), ventCard());
    put(sheet, b, st.bays.length ? st.bays.map(bayResult) : emptyState({ iconName: "umbrella", text: st.has_design ? "The rocket has no parachute or streamer, so it has no bay to open. Add one in the Rocket Designer, or enter a bay of your own." : "Build a rocket first, or enter a bay of your own.",
      action: "Open the Rocket Designer", onAction: () => openPage("designer") }), ventResult(), sources());
  }
  return { cards, load: async () => { st = await api.get("/v1/charges"); render(); }, state: () => st };
}
