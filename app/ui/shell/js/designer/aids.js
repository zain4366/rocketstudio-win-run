// Design aids tab of the Rocket Designer (T24, DES-11): size a fin set for a stability margin, lay out a vehicle round a motor, and find motor and vehicle
// together for an apogee. The sidecar works the proposals out and checks them with the same live estimate the strip shows; nothing changes until the user
// takes one, and then it is one undo step. What cannot be reached is refused with the closest that can.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { toastError } from "../components/toast.js";
import { popover } from "../components/overlay.js";
import { setLastAction } from "../shell.js";
import { num } from "../format.js";
import { runJob } from "../pages/flight_extras.js";
import { value, table, cell } from "./common.js";

const cap = (t) => `${t[0].toUpperCase()}${t.slice(1)}${/[.!?]$/.test(t) ? "" : "."}`;
const refusal = (e) => { const i = (e && e.info) || { message: String((e && e.message) || e) }; return h("div.banner.warning", { role: "alert", dataset: { code: i.code || "" } }, icon("triangle-exclamation-point"), h("div", h("strong", cap(i.message || "That did not work")), i.why ? h("div", cap(i.why)) : null, i.fix ? h("div.muted", cap(i.fix)) : null)); };

export function aidsPage(ctx) {
  const el = h("div.rd-page", { id: "rd-aids" });
  const S = { st: null, seq: 0, fin: null, way: "span", target: null, o: {}, motor: null, apogee: 500, classes: "", drawn: false };

  async function load() {
    const my = ++S.seq;
    try {
      const st = await api.get("/v1/design/aids");
      if (my !== S.seq) return;
      const same = S.drawn && S.st && JSON.stringify([S.st.fins, S.st.has_design, S.st.options]) === JSON.stringify([st.fins, st.has_design, st.options]);
      S.st = st;
      const old = document.getElementById("rd-aid-fins-out");
      if (old && old.querySelector("#rd-aid-fins-use:not([disabled])")) old.replaceChildren(h("p.muted.small", "The rocket has changed. Work it out again."));      // the sizes shown were for the rocket before
      if (S.target === null) S.target = st.options.margin_cal;
      if (!st.fins.some((f) => f.id === S.fin)) S.fin = st.fins.length ? st.fins[0].id : null;
      if (!same) draw();
    } catch (e) { toastError("The design aids did not load", e); }
  }

  // ------------------------------------------------------------------ fins
  function finsCard() {
    const { fins, has_design, limits } = S.st, out = h("div", { id: "rd-aid-fins-out", "aria-live": "polite" });
    if (!fins.length) return card({ title: "Fins for a stability margin", id: "rd-aid-fins", collapsible: false, body: [h("p.muted", has_design ? "The rocket has no fins yet. Add a set from the Add component palette." : "Start a rocket first, or let one of the other two aids make one.")] });
    const sel = h("select.text-field.rd-sel", { id: "rd-aid-fin" }, fins.map((f) => h("option", { value: f.id }, `${f.name} (${f.count})${f.locked ? ", locked" : ""}`)));
    sel.value = S.fin;
    sel.addEventListener("change", () => { S.fin = sel.value; });
    const way = segmented({ label: "What changes", small: true, value: S.way, options: [["span", "Only the span"], ["size", "The whole fin, same shape"]], onChange: (v) => { S.way = v; } });
    way.id = "rd-aid-way";
    const go = async () => {
      out.replaceChildren(h("p.muted.small", "Working it out…"));
      try {
        const a = await api.post("/v1/design/aids/fins", { target_cal: S.target, fin_id: S.fin, way: S.way }), use = h("button.btn.primary", { type: "button", id: "rd-aid-fins-use" }, icon("check"), "Use these fins");
        use.addEventListener("click", async () => { use.disabled = true; await ctx.command(a.commands); setLastAction(`Fins sized for ${a.after.margin_cal.toFixed(2)} cal`); out.replaceChildren(h("p.small.ok-text", "Done. Undo brings the old fins back.")); });
        const rows = [["Stability margin", "margin_cal", "stability"], ["Fin span", "span_m", "length"], ["Root chord", "root_chord_m", "length"], ["Lift-off mass", "mass_kg", "mass"], ["Apogee", "apogee_m", "apogee"]].filter(([, k]) => a.after[k] !== undefined && a.after[k] !== null);
        out.replaceChildren(table({ label: "Fins now and proposed", head: ["", { text: "Now", right: true }, { text: "Proposed", right: true }], rows: rows.map(([t, k, q]) => [t, value(a.before[k], q), value(a.after[k], q)]) }), h("div.rd-inline", use));
      } catch (e) { out.replaceChildren(refusal(e)); }
    };
    return card({ title: "Fins for a stability margin", id: "rd-aid-fins", collapsible: false, subtitle: `The project's guideline is ${limits.min_cal} to ${limits.max_cal} calibers`, body: [
      h("div.field.inline", h("label.field-label", { for: "rd-aid-fin" }, "Fin set"), sel),
      numberInput({ label: "Margin wanted", quantity: "stability", value: S.target, id: "rd-aid-target", inline: true, min: -5, max: 20, step: 0.1, onCommit: (v) => { S.target = v; } }),
      h("div.rd-inline", way, h("span.grow"), h("button.btn.primary", { type: "button", id: "rd-aid-fins-go", onclick: go }, "Work it out")), out] });
  }

  // ------------------------------------------------------------------ what both vehicle aids start from
  function options() {
    const d = S.st.options, o = S.o, set = (k) => (v) => { if (v === null || v === d[k]) delete o[k]; else o[k] = v; };
    const numf = (k, label, quantity, min, max, dflt) => numberInput({ label, quantity, value: o[k] ?? (dflt === undefined ? d[k] : dflt), id: `rd-o-${k}`, inline: true, min, max, onCommit: set(k) });
    const pick = (k, label, list) => { const s = h("select.text-field", { id: `rd-o-${k}` }, list.map(([v, t]) => h("option", { value: v }, t))); s.value = String(o[k] ?? d[k] ?? "auto"); s.addEventListener("change", () => set(k)(k === "fin_count" ? +s.value : k === "diameter_m" ? (s.value === "auto" ? null : +s.value) : s.value)); return h("div.field.inline", h("label.field-label", { for: `rd-o-${k}` }, label), s); };
    return card({ title: "What the vehicle must carry and do", id: "rd-aid-options", collapsible: false, subtitle: "Used by both motor aids", body: h("div.rd-fields.two",
      numf("payload_kg", "Payload mass", "mass", 0, 200), numf("payload_length_m", "Payload length", "length", 0, 5), numf("electronics_kg", "Electronics mass", "mass", 0, 50), numf("margin_cal", "Stability margin", "stability", 0.5, 5),
      pick("diameter_m", "Body tube", [["auto", "The slimmest that fits"], ...S.st.diameters_m.map((x) => [String(x), `${(x * 1000).toFixed(1)} mm inside`])]), pick("fin_count", "Fins", [["3", "3"], ["4", "4"], ["6", "6"]]),
      pick("material", "Made of", [["auto", "Paper, or glass fibre when it flies fast"], ["paper", "Paper tubes, plywood fins"], ["glass", "Glass fibre"]]), pick("recovery", "Recovery", [["auto", "One parachute, or two when it flies high"], ["single", "One parachute"], ["dual", "Drogue and main"]]),
      numf("rail_length_m", "Launch rail", "length", 0.3, 30)) });
  }

  function proposal(x, i) {
    const m = x.summary, use = h("button.btn.primary", { type: "button", id: `rd-aid-use-${i}` }, icon("check"), "Use this vehicle");
    use.addEventListener("click", async () => {
      use.disabled = true;
      try { const st = await api.post("/v1/design/aids/apply", { proposal: x.proposal }); await ctx.applied(st, `Vehicle round ${m.motor.designation}`); } catch (e) { use.disabled = false; toastError("The vehicle was not used", e); }
    });
    const ok = (v, t) => h(`span.badge.${v ? "success" : "danger"}`, icon(v ? "circle-check" : "circle-x"), t);
    return h("div.card-like.rd-proposal", { dataset: { motor: m.motor.key, proposal: x.proposal } }, h("div.rd-inline", h("strong", m.motor.designation), h("span.muted", m.motor.manufacturer), h("span.grow"), use),
      h("dl.rd-facts", ...[["Apogee", m.apogee_m, "apogee"], ["Lift-off mass", m.launch_mass_kg, "mass"], ["Length", m.length_m, "length"], ["Diameter", m.diameter_m, "length"], ["Stability", m.margin_cal, "stability"], ["Rail exit", m.rail_exit_m_s, "speed"], ["Fin span", m.span_m, "length"],
        ["Nose weight", m.ballast_kg, "mass"], ["Max Mach", m.max_mach, "mach"]].filter(([t, v]) => !(t === "Nose weight" && !v)).flatMap(([t, v, k]) => [h("dt", t), h("dd", value(v, k))]),
      ...m.parachutes.flatMap((p) => [h("dt", p.name), h("dd", value(p.diameter_m, "length"))])),
      h("div.rd-inline", ok(m.checks.motor_fits, "Motor fits"), ok(m.checks.stable, "Stable"), ok(m.checks.rail_exit_ok, "Leaves the rail fast enough")));
  }

  // ------------------------------------------------------------------ round a motor
  function pickMotor(anchor) {
    const search = h("input.text-field", { "aria-label": "Search motors", placeholder: "Search motors (class, name)", id: "rd-aid-motor-search" }), list = h("div.combo-list", { role: "listbox", "aria-label": "Motors", style: "max-height:300px;overflow:auto", id: "rd-aid-motor-list" });
    let seq = 0;
    const run = async () => {
      const my = ++seq;
      try {
        const r = await api.post("/v1/motors/query", { filters: { text: search.value, limit: 60, sort: "class" } });
        if (my !== seq) return;
        list.replaceChildren(...(r.records.length ? r.records.map((m) => h("button.menu-item", { type: "button", role: "option", dataset: { key: m.key }, onclick: () => { S.motor = { key: m.key, name: `${m.designation} · ${m.manufacturer || m.class || ""}` }; pop.close(); document.getElementById("rd-aid-motor").textContent = S.motor.name; document.getElementById("rd-aid-layout-go").disabled = false; } },
          `${m.designation} · ${(m.stats && m.stats.designation) || m.class || ""} · ${Math.round((m.diameter_m || 0) * 1000)} mm`)) : [h("p.muted.small", "No motor matches. Import .eng or .rse files in the Motor Library.")]));
      } catch (e) { if (my === seq) list.replaceChildren(h("p.muted.small", String((e.info && e.info.message) || e.message || e))); }
    };
    search.addEventListener("input", run);
    const pop = popover(anchor, h("div", { style: "width:340px" }, search, list), { label: "Choose a motor" });
    run().then(() => search.focus());
  }
  function layoutCard() {
    const out = h("div", { id: "rd-aid-layout-out", "aria-live": "polite" });
    const go = async () => { out.replaceChildren(h("p.muted.small", "Working it out…")); try { out.replaceChildren(proposal(await api.post("/v1/design/aids/layout", { motor_key: S.motor.key, options: S.o }), "layout")); } catch (e) { out.replaceChildren(refusal(e)); } };
    return card({ title: "Vehicle round a motor", id: "rd-aid-layout", collapsible: false, body: [
      h("div.rd-inline", h("button.btn", { type: "button", id: "rd-aid-motor-pick", onclick: (e) => pickMotor(e.currentTarget) }, icon("library"), "Choose motor…"), h("span", { id: "rd-aid-motor" }, S.motor ? S.motor.name : h("span.muted", "none chosen")), h("span.grow"),
        h("button.btn.primary", { type: "button", id: "rd-aid-layout-go", disabled: !S.motor, onclick: go }, "Lay it out")), out] });
  }

  // ------------------------------------------------------------------ for an apogee
  function vehicleCard() {
    const out = h("div", { id: "rd-aid-vehicle-out", "aria-live": "polite" }), job = h("div", { id: "rd-aid-vehicle-job" });
    const go = async (b) => {
      b.disabled = true;
      out.replaceChildren();
      const cls = (S.classes.toUpperCase().match(/[A-O]/g) || []), filters = cls.length ? { classes: [...new Set(cls)] } : {};
      const hd = await runJob(job, { kind: "design.vehicle", route: "/v1/design/aids/vehicle", label: "Motor and vehicle", params: { target_m: S.apogee, options: S.o, filters, answers: 3 } });
      b.disabled = false;
      if (!hd) return;
      if (hd.state === "failed") { out.replaceChildren(refusal({ info: hd.error || {} })); return; }
      if (hd.state !== "done" || !hd.result) return;
      out.replaceChildren(h("p.small", `${hd.result.answers.length} of ${hd.result.motors} motors shown, the smallest first:`), ...hd.result.answers.map((x, i) => proposal(x, i)));
    };
    const classes = cell({ id: "rd-aid-classes", label: "Motor classes", v: S.classes, width: "8rem", max_len: 40, onChange: (v) => { S.classes = v; } });
    classes.placeholder = "all, or e.g. H, I";
    return card({ title: "Motor and vehicle for an apogee", id: "rd-aid-vehicle", collapsible: false, subtitle: "From the motors in the Motor Library", body: [
      numberInput({ label: "Apogee wanted", quantity: "altitude", value: S.apogee, id: "rd-aid-apogee", inline: true, min: 20, max: 60000, step: 50, onCommit: (v) => { S.apogee = v; } }),
      h("div.field.inline", h("label.field-label", { for: "rd-aid-classes" }, "Motor classes"), classes),
      h("div.rd-inline", h("span.grow"), h("button.btn.primary", { type: "button", id: "rd-aid-vehicle-go", onclick: (e) => go(e.currentTarget) }, "Find them")), job, out] });
  }

  function draw() {
    S.drawn = true;
    el.replaceChildren(h("div.rd-cols", h("div.rd-col", finsCard(), options()), h("div.rd-col", layoutCard(), vehicleCard())),
      h("p.muted.small", "The two motor aids estimate the flight from this project's launch site, without wind. Fly the result on the Flight page before you build it. A vehicle takes the place of the rocket in this project; Undo brings the old one back."));
  }
  return { el, load, S, num };
}
