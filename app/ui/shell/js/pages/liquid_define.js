// Liquid Engine, the input cards of every tab and the Define tab (T27; UX-L1, UX-L2). Left, on Define: a starting engine, operating point, sizing
// target, chamber, injector with small diagrams, feed system with the table its pressure budget comes from, nozzle. The other tabs show the cards that
// belong to them. Right: the engine cut along its axis with its dimensions, the headline numbers and how the solve went.
// An input that may be left empty says "auto" with the value the last solve took (results.taken). Nothing is calculated here.
import { h, icon } from "../dom.js";
import { renderTopbar, runPrimary } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented, combobox } from "../components/inputs.js";
import { kpi } from "../components/kpi.js";
import { emptyState } from "../components/feedback.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { unitTable, displayUnit } from "../format.js";
import { project, STATE_TEXT } from "../project.js";
import { prefs } from "../prefs.js";
import { clone, figureFrame, titleBlock, sourceRow } from "./sheet.js";
import { engineSvg, elementDiagram, fitted, shown, texts, legend } from "./liquid_drawings.js";

const TARGETS = [["vacuum_thrust", "Thrust", "thrust"], ["mass_flow", "Mass flow", "mass_flow"], ["throat_diameter", "Throat ⌀", "length"], ["injector", "Injector", "area"], ["tank_pressure", "Tank pressure", "pressure"]];
const TARGET_TEXT = { vacuum_thrust: "Vacuum thrust of the chamber.", mass_flow: "Oxidizer and fuel together, through the chamber.", throat_diameter: "The throat you have or can make.",
  injector: "Total area of the oxidizer orifices: an injector you have.", tank_pressure: "Pressure in the oxidizer tank: what is left after line, valve and injector sets the flow." };
const COUNT = { units: ["1"], whole: true };
const PCT = { units: ["pct"] };
const METRES = { quantity: "altitude" };                                      // line lengths in m or ft, not in mm
const JACKET = "The jacket's pressure drop is not validated: do not size a pump or a tank by it.";

const at = (o, path) => path.split(".").reduce((a, k) => (a === null || a === undefined ? undefined : a[k]), o);
function put(o, path, v) {
  const keys = path.split("."), last = keys.pop();
  for (const k of keys) o = o[k] = o[k] || {};
  if (v === null || v === undefined) delete o[last]; else o[last] = v;
}
export const idOf = (path) => `in-liquid-${path.replace(/[._]/g, "-")}`;

/** The input cards; `cards(tab)` gives those of a tab. */
export function liquidInputs(ctx) {
  const { S, commit, go } = ctx;
  const opt = () => S.options;
  const redo = () => ctx.renderInputs();

  /** One number of the engine's inputs by its path. extra.optional: may be left empty. */
  function num(label, path, quantity, extra = {}) {
    return numberInput({ label, quantity: extra.quantity || quantity, value: at(S.inp, path) ?? null, inline: !extra.bare, id: idOf(path), min: extra.min, max: extra.max, units: extra.units, unit: extra.unit, sig: extra.sig, whole: extra.whole, bare: extra.bare, empty: extra.empty,
      optional: !!extra.optional, auto: ((S.page && S.page.results && S.page.results.taken) || {})[path],
      tip: { definition: extra.tip || `Project input liquid.${path}; stored in SI`, source: extra.optional ? "left empty: the app's own value, named in the result" : "project file" },
      onCommit: async (v) => { put(S.inp, path, extra.whole && v !== null ? Math.round(v) : v); if (extra.after) extra.after(v); await commit(`${label} changed`); } });
  }
  const auto = (label, path, quantity, extra = {}) => num(label, path, quantity, { optional: true, ...extra });
  const pick = (label, options, value, change) => h("div.field", h("span.field-label", label), segmented({ label, options, value, small: true, onChange: change }));
  const note = (...t) => h("p.small.muted", ...t);

  /** A table of inputs, one row a quantity, one column a stream. rows: [label, quantity or null, units or null, cell(stream)] */
  function grid(id, label, rows) {
    const unit = (q, units) => {
      const s = h("span.muted");
      if (q) Promise.all([unitTable(), units ? units[0] : displayUnit(q)]).then(([t, u]) => { const d = t.quantities[q].units.find((x) => x.symbol === u), n = d ? d.display ?? u : u; s.textContent = n ? ` (${n})` : ""; }).catch(() => {});
      return s;
    };
    return h("table.lq-grid", { id, "aria-label": label }, h("thead", h("tr", h("td"), h("th", { scope: "col" }, h("i.lq-dot.lq-ox", { "aria-hidden": "true" }), "Oxidizer"), h("th", { scope: "col" }, h("i.lq-dot.lq-fuel", { "aria-hidden": "true" }), "Fuel"))),
      h("tbody", rows.map(([name, q, units, cell]) => h("tr", h("th", { scope: "row" }, name, unit(q, units)), ["oxidizer", "fuel"].map((s) => h("td", cell(s) || h("span.muted", "—")))))));
  }
  const cellOf = (name, path, quantity, extra = {}) => (s) => num(`${name}, ${s}`, path.replace("*", s), quantity, { optional: true, bare: true, ...extra });

  // ---------------------------------------------------------------- Define
  function startCard() {
    return card({ title: "Start from an example", id: "card-liquid-start", collapsed: S.hasModule, body: [
      h("div.lq-starts", opt().presets.map((p) => h("button.btn.small", { type: "button", id: `liquid-start-${p.id}`, onclick: async () => {
        try { S.inp = clone((await api.get(`/v1/liquid/defaults?preset=${encodeURIComponent(p.id)}`)).inputs); } catch (e) { toastError("The example could not be read", e); return; }
        redo();
        await commit(`Started from: ${p.title}`);
      } }, p.title))), note("Replaces every input of this page. Undo brings the old ones back.")] });
  }

  async function takePoint() {
    try {
      const p = await api.post("/v1/liquid/point", {});
      S.inp.propellant = p.propellant;                                        // the storage temperatures belonged to the old propellants
      S.inp.operating = p.operating;
    } catch (e) { toastError("The operating point was not taken over", e); return; }
    redo();
    await commit("Operating point taken from the Propellants page");
  }

  function pointCard() {
    const pr = S.inp.propellant, op = S.inp.operating;
    const item = (role) => opt().propellants.filter((p) => p.role === role).map((p) => ({ value: p.id, label: p.id, hint: p.phase }));
    const choose = (label, role) => combobox({ label, id: `in-liquid-${role}`, value: pr[role], items: item(role), onChange: async (v) => {
      pr[role] = v;
      delete pr[`${role}_T_K`]; delete pr[`${role}_density_kg_m3`];
      redo();
      await commit(`${label}: ${v}`);
    } });
    const known = opt().propellants.filter((p) => p.id === pr.oxidizer || p.id === pr.fuel).filter((p) => p.note);
    const byPressure = op.pe_Pa !== undefined && op.pe_Pa !== null;
    const has = project.status && project.status.modules.thermo;
    return card({ title: "Operating point", id: "card-liquid-point", body: [choose("Oxidizer", "oxidizer"), choose("Fuel", "fuel"), ...known.map((p) => note(`${p.id}: ${p.note}`)),
      num("Chamber pressure", "operating.pc_Pa", "pressure", { min: 1e4, max: 5e7 }), num("Mixture ratio O/F", "operating.of", "ratio", { units: ["1"], min: 0.01, max: 100 }),
      pick("Nozzle exit by", [["eps", "Area ratio"], ["pe_Pa", "Exit pressure"]], byPressure ? "pe_Pa" : "eps", async (k) => {
        const now = await answers();
        if (!now) { redo(); return; }
        delete op.eps; delete op.pe_Pa;
        op[k] = now.exit[k];
        redo();
        await commit(k === "eps" ? "Nozzle exit given by its area ratio" : "Nozzle exit given by its pressure");
      }),
      byPressure ? num("Exit pressure", "operating.pe_Pa", "pressure", { min: 1, max: 5e7 }) : num("Area ratio", "operating.eps", "ratio", { units: ["1"], min: 1.01, max: 400 }),
      num("Ambient pressure", "operating.ambient_p_Pa", "pressure", { min: 0, max: 1e6, tip: "Around the engine: 0 for space" }),
      h("button.btn.small", { type: "button", id: "liquid-take-point", disabled: has ? null : true, title: has ? null : "The Propellants page has no operating point in this project", onclick: takePoint }, icon("flask-conical"), "Take the point of the Propellants page"),
    ] });
  }

  function lossCard() {
    return card({ title: "Efficiencies and stored propellants", id: "card-liquid-losses", collapsed: true, body: [
      auto("c* efficiency", "efficiency.cstar", "ratio", { units: ["1"], min: 0.5, max: 1.02 }), auto("Nozzle efficiency", "efficiency.nozzle", "ratio", { units: ["1"], min: 0.5, max: 1 }),
      pick("Gas in the nozzle", [["shifting", "Shifting"], ["frozen", "Frozen"]], S.inp.propellant.model || "shifting", async (v) => { S.inp.propellant.model = v; await commit(`Nozzle flow: ${v} equilibrium`); }),
      grid("liquid-stored", "Propellants as they are stored", [["Temperature", "temperature", null, cellOf("Temperature", "propellant.*_T_K", "temperature", { min: 10, max: 1000 })],
        ["Density", "density", null, cellOf("Density", "propellant.*_density_kg_m3", "density", { min: 1, max: 3000 })]])] });
  }

  /** The five quantities an engine can be sized from as this engine has them: from the last result, or worked out now. */
  async function answers() {
    const r = S.page && S.page.results;
    if (r && S.page.status === "solved") return r.targets;
    try { return await api.post("/v1/liquid/targets", { inputs: S.inp }); } catch (e) {
      if (r) return r.targets;
      toastError("This engine has no value for it yet", e);
      return null;
    }
  }

  function targetCard() {
    const t = S.inp.target, [, name, q] = TARGETS.find((x) => x[0] === t.kind) || TARGETS[0];
    const seg = segmented({ label: "Size the engine from", options: TARGETS.map(([v, l]) => [v, l]), value: t.kind, small: true, onChange: async (kind) => {
      const now = await answers(), row = now && now.rows.find((r) => r.id === kind);
      if (!row || row.value === null || row.value === undefined) {
        if (row) toastError("The engine cannot be sized from that", { message: `This engine is fed by pumps: ${row.note}.` });
        redo();
        return;
      }
      S.inp.target = { kind, value: row.value };
      redo();
      await commit(`Sized from: ${TARGETS.find((x) => x[0] === kind)[1].toLowerCase()}`);
    } });
    seg.classList.add("lq-wrap");
    const host = h("div", { id: "liquid-target-answers" });
    const rows = S.page && S.page.results && S.page.results.targets.rows;
    if (rows) host.append(ctx.facts(rows.map((r) => ({ ...r, note: r.asked ? "asked" : r.value === null ? r.note : "" }))));
    return card({ title: "Sizing target", id: "card-liquid-target", body: [h("div.field", h("span.field-label", "Size the engine from"), seg), num(name, "target.value", q, { min: 1e-9 }), note(TARGET_TEXT[t.kind]), host] });
  }

  function chamberCard() {
    const r = S.page && S.page.results && S.page.results.chamber;
    return card({ title: "Chamber", id: "card-liquid-chamber", body: [auto("Characteristic length L*", "chamber.lstar_m", "length", { ...METRES, min: 0.05, max: 20 }), auto("Contraction ratio Ac/At", "chamber.contraction_ratio", "ratio", { units: ["1"], min: 1.05, max: 100 }),
      auto("Convergent half angle", "chamber.convergent_half_angle_rad", "angle", { min: 0.0873, max: 1.396 }), r ? note(r.rows[0].note ? `L*: ${r.rows[0].note}` : "") : null].filter(Boolean) });
  }

  function injectorCard(full) {
    const j = S.inp.injector = S.inp.injector || { element: "doublet" };
    const seg = segmented({ label: "Injector element", options: opt().elements.map((e) => [e.id, h("span.lq-pick", elementDiagram(e.id), h("span", e.title))]), value: j.element || "doublet", small: true, onChange: async (v) => {
      j.element = v;
      redo();
      await commit(`Injector element: ${opt().elements.find((e) => e.id === v).title}`);
    } });
    seg.classList.add("lq-picker");
    const body = [seg, h("div.lq-keyrow", legend([["lq-ox", "Oxidizer"], ["lq-fuel", "Fuel"]]))];
    const how = (s) => { const x = j[s] || {}; return x.area_m2 ? "area" : x.orifices ? "holes" : "drop"; };
    const ways = [["drop", "Drop"], ["holes", "Holes"], ["area", "Area"]];
    const got = (s) => S.page && S.page.results && S.page.results.injector.rows.find((r) => r.stream === s);
    const by = (s) => h("select.text-field", { id: idOf(`injector.${s}.by`), "aria-label": `Given by, ${s}`, onchange: async (e) => {
      const x = j[s] = j[s] || {}, r = got(s) || {};
      delete x.area_m2; delete x.orifices; delete x.diameter_m; delete x.dp_over_pc;
      if (e.target.value === "area") x.area_m2 = r.total_area_m2 || 5e-5;
      if (e.target.value === "holes") { x.orifices = r.openings || 24; x.diameter_m = r.diameter_m || 1.5e-3; }
      redo();
      await commit(`Injector, ${s}: given by ${ways.find((w) => w[0] === e.target.value)[1].toLowerCase()}`);
    } }, ways.map(([v, l]) => h("option", { value: v, selected: how(s) === v ? true : null }, l)));
    const only = (kind, cell) => (s) => (how(s) === kind ? cell(s) : null);
    const rows = [["Given by", null, null, by], ["Drop over chamber pressure", "ratio", ["pct"], only("drop", cellOf("Drop over chamber pressure", "injector.*.dp_over_pc", "ratio", { ...PCT, min: 0.001, max: 5 }))]];
    if (how("oxidizer") === "holes" || how("fuel") === "holes") rows.push(["Holes", null, null, only("holes", cellOf("Holes", "injector.*.orifices", "ratio", { ...COUNT, optional: false, min: 1, max: 100000 }))],
      ["Hole diameter", "length", null, only("holes", cellOf("Hole diameter", "injector.*.diameter_m", "length", { optional: false, min: 1e-5, max: 1 }))]);
    if (how("oxidizer") === "area" || how("fuel") === "area") rows.push(["Total area", "area", null, only("area", cellOf("Total area", "injector.*.area_m2", "area", { optional: false, min: 1e-9, max: 10 }))]);
    rows.push(["Discharge coefficient", null, null, cellOf("Discharge coefficient", "injector.*.cd", "ratio", { units: ["1"], min: 0.05, max: 1 })]);
    body.push(grid("liquid-injector-inputs", "Injector, per stream", rows));
    if (full) {
      body.push(auto("Elements", "injector.elements", "ratio", { ...COUNT, min: 1, max: 100000 }));
      if (["doublet", "triplet"].includes(j.element || "doublet")) body.push(auto("Angle between the jets", "injector.impingement_rad", "angle", { min: 0.17, max: 3.1 }));
      if (j.element === "pintle") body.push(auto("Pintle diameter", "injector.pintle_diameter_m", "length", { min: 1e-3, max: 2 }));
      if (j.element === "coaxial_swirl") body.push(auto("Wall of the inner post", "injector.post_wall_m", "length", { min: 1e-5, max: 0.05 }));
    } else body.push(h("button.btn.small", { type: "button", onclick: () => go("Injector") }, icon("arrow-right"), "Holes, face and checks"));
    return card({ title: "Injector", id: "card-liquid-injector", body });
  }

  function feedCard() {
    const f = S.inp.feed = S.inp.feed || { kind: "pressure_fed" };
    const valve = (s) => {
      const x = f[s] || {}, now = x.valve_id || (x.valve_cv ? "cv" : "");
      return h("select.text-field", { id: idOf(`feed.${s}.valve`), "aria-label": `Main valve, ${s}`, onchange: async (e) => {
        const y = f[s] = f[s] || {}, v = e.target.value, old = opt().valves.find((q) => q.id === y.valve_id);
        delete y.valve_id; delete y.valve_cv;
        if (v === "cv") y.valve_cv = old ? old.cv : 1; else if (v) y.valve_id = v;
        redo();
        await commit(`Main valve, ${s}, changed`);
      } }, h("option", { value: "" }, "None"), opt().valves.map((q) => h("option", { value: q.id, selected: q.id === now ? true : null }, q.name.replace(" ball valve", ""))), h("option", { value: "cv", selected: now === "cv" ? true : null }, "By Cv"));
    };
    const rows = [["Line diameter", "length", null, cellOf("Line diameter", "feed.*.line_diameter_m", "length", { min: 1e-4, max: 2 })], ["Line length", "altitude", null, cellOf("Line length", "feed.*.line_length_m", "altitude", { min: 0, max: 1000 })],
      ["Friction factor", null, null, cellOf("Friction factor", "feed.*.friction_factor", "ratio", { units: ["1"], min: 1e-3, max: 1 })], ["Bends and fittings K", null, null, cellOf("Bends and fittings K", "feed.*.fittings_k", "ratio", { units: ["1"], min: 0, max: 1000 })], ["Main valve", null, null, valve]];
    if (["oxidizer", "fuel"].some((s) => (f[s] || {}).valve_cv)) rows.push(["Valve Cv", null, null, (s) => ((f[s] || {}).valve_cv ? cellOf("Valve Cv", "feed.*.valve_cv", "ratio", { units: ["1"], optional: false, min: 1e-4, max: 1e6 })(s) : null)]);
    rows.push(["Other losses", "pressure", null, cellOf("Other losses", "feed.*.extra_dp_Pa", "pressure", { min: 0, max: 1e8, empty: "none" })]);
    return card({ title: "Feed system", id: "card-liquid-feed", body: [pick("Fed by", [["pressure_fed", "Tank pressure"], ["pump_fed", "Pumps"]], f.kind || "pressure_fed", feedBy), grid("liquid-feed-inputs", "What the pressure budget is made of", rows),
      note(`Brackets: what the app takes when a field is left empty. Valves: ball valves of the library, Cv ${opt().valves[0].cv} to ${opt().valves[opt().valves.length - 1].cv}.`)] });
  }

  async function feedBy(kind) {
    S.inp.feed.kind = kind;
    if (kind === "pump_fed" && !S.inp.cycle) S.inp.cycle = { kind: "gas_generator" };
    if (kind === "pump_fed" && S.inp.target.kind === "tank_pressure") {
      const now = await answers(), row = now && now.rows.find((r) => r.id === "vacuum_thrust");
      if (row) S.inp.target = { kind: "vacuum_thrust", value: row.value };
    }
    redo();
    await commit(kind === "pump_fed" ? "Fed by pumps" : "Fed by the tanks' pressure");
    renderTopbar();
  }

  function nozzleCard() {
    const c = S.inp.chamber = S.inp.chamber || {}, bell = (c.nozzle || "bell") === "bell";
    return card({ title: "Nozzle", id: "card-liquid-nozzle", body: [pick("Contour", [["bell", "Bell"], ["conical", "Cone"]], c.nozzle || "bell", async (v) => { c.nozzle = v; redo(); await commit(v === "bell" ? "Nozzle: bell" : "Nozzle: cone"); }),
      bell ? auto("Length, share of a 15° cone", "chamber.bell_fraction", "ratio", { ...PCT, min: 0.5, max: 1.2 }) : auto("Cone half angle", "chamber.nozzle_half_angle_rad", "angle", { min: 0.02, max: 0.785 }),
      note("The Nozzle page takes throat, exit and gas from this engine and adds screening against altitude, ideal contours, the 3-D view and STEP, STL, DXF and CSV files."),
      h("a.btn.small", { href: "#/nozzle", id: "liquid-nozzle-link" }, icon("cone"), "Open the Nozzle page")] });
  }

  // ---------------------------------------------------------------- the other tabs
  function tanksCard() {
    const t = S.inp.tanks = S.inp.tanks || {}, pump = S.inp.feed.kind === "pump_fed";
    return card({ title: "Tanks", id: "card-liquid-tanks", body: [auto("Burn time", "tanks.burn_time_s", "time", { empty: "not given", min: 0.01, max: 1e5, tip: "Sizes tanks and pressurant; left empty, neither is worked out" }), pick("Shape", [["cylinder", "Cylinder"], ["sphere", "Sphere"]], t.shape || "cylinder", async (v) => { t.shape = v; await commit(`Tanks: ${v}`); }),
      combobox({ label: "Material", id: "in-liquid-tank-material", value: t.material || "Aluminum, generic, bulk", items: opt().tank_materials.map((m) => ({ value: m.name, label: m.name, hint: m.strength_Pa ? "" : "no strength listed" })), onChange: async (v) => { t.material = v; await commit("Tank material changed"); } }),
      auto("Safety factor on yield", "tanks.safety_factor", "ratio", { units: ["1"], min: 1, max: 20 }), auto("Radius", "tanks.radius_m", "length", { min: 1e-3, max: 20 }), auto("Wall you have", "tanks.wall_m", "length", { empty: "from strength", min: 1e-5, max: 0.5 }),
      auto("Ullage", "tanks.ullage_fraction", "ratio", { ...PCT, min: 0, max: 0.95 }), auto("Left over at the end", "tanks.residual_fraction", "ratio", { ...PCT, min: 0, max: 0.5 }),
      grid("liquid-tank-pressures", pump ? "Pressure at the pump inlets" : "Pressure of the tanks you have", [[pump ? "Pump inlet pressure" : "Tank pressure you have", "pressure", null, cellOf(pump ? "Pump inlet pressure" : "Tank pressure you have", "tanks.*_Pa", "pressure", { min: 1e3, max: 1e8 })]]),
      note(pump ? "Left empty, the inlets get the vapour pressure and 0.2 MPa." : "Left empty, each tank gets the pressure its budget needs. With a pressure entered, the chamber settles where flow and pressure agree.")] });
  }

  function pressurantCard() {
    const p = S.inp.pressurant = S.inp.pressurant || {}, on = (p.mode || "regulated") === "regulated";
    const body = [pick("Mode", [["regulated", "Regulated"], ["blowdown", "Blowdown"], ["none", "None"]], p.mode || "regulated", async (v) => { p.mode = v; redo(); await commit(`Pressurant: ${v}`); })];
    if (p.mode !== "none") body.push(pick("Gas", [["helium", "Helium"], ["nitrogen", "Nitrogen"]], p.gas || "helium", async (v) => { p.gas = v; await commit(`Pressurant: ${v}`); }),
      pick("Expansion", [["adiabatic", "Adiabatic"], ["isothermal", "Isothermal"]], p.expansion || "adiabatic", async (v) => { p.expansion = v; await commit(`Pressurant expansion: ${v}`); }),
      auto("Gas temperature", "pressurant.temperature_K", "temperature", { min: 50, max: 1000 }));
    if (on) body.push(auto("Bottle pressure", "pressurant.bottle_Pa", "pressure", { min: 1e5, max: 1e8 }), auto("Bottle pressure at the end", "pressurant.bottle_end_Pa", "pressure", { min: 1e4, max: 1e8 }), auto("Spare gas", "pressurant.margin", "ratio", { ...PCT, min: 0, max: 5 }));
    return card({ title: "Pressurant", id: "card-liquid-pressurant", body });
  }

  function coolingCard() {
    const c = S.inp.cooling = S.inp.cooling || { kind: "none" }, regen = c.kind === "regenerative", r = (label, key, q, e) => auto(label, `cooling.regenerative.${key}`, q, e);
    const body = [pick("Wall cooled by", [["none", "Nothing"], ["regenerative", "Fuel in channels"], ["ablative", "Ablative"]], c.kind || "none", async (v) => { c.kind = v; redo(); await commit(`Cooling: ${v}`); }),
      combobox({ label: "Wall material", id: "in-liquid-wall-material", value: c.material || "OFHC copper", items: opt().wall_materials.map((m) => ({ value: m.id, label: m.name })), onChange: async (v) => { c.material = v; await commit("Wall material changed"); } }),
      auto("Wall held at, for the curve", "cooling.wall_K", "temperature", { min: 100, max: 4000 })];
    if (regen) {
      const g = c.regenerative = c.regenerative || {};
      body.push(h("h4.sub", "Channels"), r("Channels", "channels", "ratio", { ...COUNT, min: 3, max: 5000 }), r("Channel height", "height_m", "length", { min: 1e-5, max: 0.1 }), r("Height at the injector", "height_injector_m", "length", { min: 1e-5, max: 0.1 }), r("Height in the nozzle", "height_nozzle_m", "length", { min: 1e-5, max: 0.1 }),
        r("Rib between channels", "rib_m", "length", { min: 1e-5, max: 0.05 }), r("Hot wall thickness", "wall_m", "length", { min: 1e-5, max: 0.05 }), r("Jacket ends at area ratio", "to_area_ratio", "ratio", { units: ["1"], min: 1.01, max: 400 }), r("Roughness", "roughness_m", "length", { units: ["um", "mm", "mil"], min: 0, max: 1e-3 }),
        pick("Fuel enters at", [["counterflow", "The nozzle"], ["coflow", "The injector"]], g.direction || "counterflow", async (v) => { g.direction = v; await commit(`Coolant enters at the ${v === "coflow" ? "injector" : "nozzle"}`); }), note(JACKET));
    }
    if (c.kind === "ablative") body.push(h("h4.sub", "Liner, for the mass"), auto("Thickness", "cooling.ablative.thickness_m", "length", { min: 1e-5, max: 0.5 }), auto("Density", "cooling.ablative.density_kg_m3", "density", { min: 10, max: 3e4 }));
    body.push(h("h4.sub", "Film along the wall"), auto("Fuel in the film, share of all flow", "cooling.film.fraction", "ratio", { ...PCT, min: 0, max: 0.5, empty: "none" }), auto("Enters at, from the throat", "cooling.film.x_m", "length", { min: -20, max: -1e-6, tip: "Minus: before the throat. Left empty: at the injector" }));
    return card({ title: "Cooling", id: "card-liquid-cooling", body });
  }

  function cycleCard() {
    if (S.inp.feed.kind !== "pump_fed") return card({ title: "Pump cycle", id: "card-liquid-cycle", body: [note("This engine is fed by the pressure in its tanks: it has no pumps and no turbine."), h("button.btn.small", { type: "button", id: "liquid-use-pumps", onclick: () => feedBy("pump_fed") }, icon("gauge"), "Feed it with pumps")] });
    const c = S.inp.cycle = S.inp.cycle || { kind: "gas_generator" }, k = c.kind || "gas_generator", f = (label, key, q, e) => auto(label, `cycle.${key}`, q, e);
    const seg = segmented({ label: "Pump cycle", options: opt().cycles.map((x) => [x.id, x.title]), value: k, small: true, onChange: async (v) => { c.kind = v; redo(); await commit(`Pump cycle: ${opt().cycles.find((x) => x.id === v).title}`); } });
    seg.classList.add("lq-wrap");
    const body = [h("div.field", h("span.field-label", "Cycle"), seg)];
    if (k === "staged_combustion") body.push(pick("Preburner runs", [["fuel_rich", "Fuel rich"], ["oxidizer_rich", "Oxidizer rich"]], c.preburner || "fuel_rich", async (v) => { c.preburner = v; redo(); await commit(`Preburner: ${v.replace("_", " ")}`); }));
    if (k === "gas_generator") body.push(pick("Turbines", [["one_turbine", "One"], ["series", "Two in series"]], c.arrangement || "one_turbine", async (v) => { c.arrangement = v; await commit("Turbine arrangement changed"); }));
    if (k !== "electric_pump") body.push(f("Turbine inlet temperature", "turbine_inlet_K", "temperature", { min: 50, max: 3000 }));
    if (k === "gas_generator") body.push(f("Generator pressure", "generator_Pa", "pressure", { min: 1e4, max: 1e8 }));
    if (k === "gas_generator" || k === "expander_bleed") body.push(f("Turbine pressure ratio", "pressure_ratio", "ratio", { units: ["1"], min: 1.01, max: 1000 }), f("Exhaust pressure", "exhaust_Pa", "pressure", { min: 100, max: 1e8 }));
    if (k === "expander") body.push(f("Fuel through the turbine", "turbine_share", "ratio", { ...PCT, min: 0.01, max: 1 }));
    body.push(h("h4.sub", "Efficiencies"), f("Oxidizer pump", "oxidizer_pump_efficiency", "ratio", { ...PCT, min: 0.05, max: 1 }), f("Fuel pump", "fuel_pump_efficiency", "ratio", { ...PCT, min: 0.05, max: 1 }));
    if (k !== "electric_pump") body.push(f("Turbine", "turbine_efficiency", "ratio", { ...PCT, min: 0.05, max: 1 }));
    body.push(f("Bearings and seals", "mechanical_efficiency", "ratio", { ...PCT, min: 0.05, max: 1 }));
    if (k === "electric_pump") body.push(f("Motor and inverter", "electric_efficiency", "ratio", { ...PCT, min: 0.05, max: 1 }), h("h4.sub", "Battery and motor"), f("Battery energy per mass", "battery_specific_energy_J_kg", "specific_energy", { min: 1e3, max: 1e8 }),
      f("Battery power per mass", "battery_specific_power_W_kg", "specific_power", { min: 1, max: 1e6 }), f("Motor power per mass", "motor_specific_power_W_kg", "specific_power", { min: 1, max: 1e6 }));
    return card({ title: "Pump cycle", id: "card-liquid-cycle", body });
  }

  function stabilityCard() {
    return card({ title: "Stability", id: "card-liquid-stability", body: [auto("Combustion dead time", "stability.dead_time_s", "time", { units: ["ms", "s"], unit: "ms", empty: "not given", min: 1e-6, max: 1, tip: "From injection to burning: a few thousandths of a second. Needed to judge chugging" }),
      grid("liquid-sound-speeds", "Speed of sound in the lines", [["Speed of sound in the line", "speed", null, cellOf("Speed of sound in the line", "stability.*_sound_speed_m_s", "speed", { min: 10, max: 10000, empty: "not given" })]]), note("Left empty, a line without a known speed of sound is not checked.")] });
  }

  function massCard() {
    const m = S.inp.mass = S.inp.mass || {}, body = [combobox({ label: "Material of the shell", id: "in-liquid-shell", value: m.shell_material || "347", items: opt().wall_materials.map((x) => ({ value: x.id, label: x.name })), onChange: async (v) => { m.shell_material = v; await commit("Shell material changed"); } }),
      auto("Valves, lines, mounts: share", "mass.accessories_share", "ratio", { ...PCT, min: 0, max: 0.9 })];
    if (S.inp.feed.kind === "pump_fed") body.push(grid("liquid-pump-speeds", "Pump speeds", [["Pump speed", "angular_rate", ["rpm"], cellOf("Pump speed", "mass.*_pump_speed_rad_s", "angular_rate", { units: ["rpm"], min: 1, max: 2e5 })]]));
    return card({ title: "Dry mass", id: "card-liquid-mass", body });
  }

  const CARDS = { Define: () => [startCard(), pointCard(), targetCard(), chamberCard(), injectorCard(false), feedCard(), nozzleCard(), lossCard()], Injector: () => [injectorCard(true)], Feed: () => [feedCard(), tanksCard(), pressurantCard()], Thermal: () => [coolingCard()],
    Cycle: () => [cycleCard()], Stability: () => [stabilityCard(), massCard()] };
  return { cards: (tab) => CARDS[tab](), feedBy };
}

/** Why Solve cannot start, or null. */
export function problem(inp) {
  if (!inp) return "The page is loading";
  if (!(inp.target && inp.target.value > 0)) return "Enter a sizing target";
  return null;
}

// -------------------------------------------------------------------- UX-L2: the results of the Define tab

const KPI_KINDS = { thrust_vac: ["Vacuum thrust", "thrust"], isp_vac: ["Vacuum Isp", "isp"], thrust: ["Thrust at ambient", "thrust"], isp: ["Isp at ambient", "isp"], cstar: ["c*", "cstar"], cf_vac: ["Vacuum Cf", "ratio"], mdot: ["Total flow", "mass_flow"], mdot_ox: ["Oxidizer flow", "mass_flow"], mdot_fuel: ["Fuel flow", "mass_flow"] };

export function defineTab(ctx) {
  const { S, sheets } = ctx;
  const notes = h("div.sheet-banner", { id: "liquid-notes" }), src = h("div.source-host");
  const cards = Object.fromEntries(Object.entries(KPI_KINDS).map(([k, [label, kind]]) => [k, kpi({ label, value: null, kind, id: `liquid-kpi-${k}` })]));
  const fig = figureFrame("Engine cut along its axis, to scale", null, "liquid-drawing-figure");
  const parts = h("div.sheet-cards.lq-cards", { id: "liquid-parts" });
  const sum = h("section.mini-card", { id: "liquid-summary", "aria-label": "How the solve went" });
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheets.Define.append(notes, h("div.kpi-row.sheet-kpis", { id: "liquid-kpis" }, Object.values(cards)), src, fig.el, parts, title);

  async function draw(d) {
    if (!d) { fig.body.replaceChildren(emptyState({ iconName: "droplet", text: "Solve the engine to see it drawn to scale with its dimensions.", action: "Solve", onAction: () => runPrimary() })); return; }
    const rows = d.dimensions.map((m) => ({ value: m.value_m, kind: "length" })), out = await texts(rows), t = Object.fromEntries(d.dimensions.map((m, i) => [m.id, out[i]]));
    const readout = h("div.section-readout", { id: "liquid-readout", "aria-live": "polite" }), idle = () => readout.replaceChildren(h("span.muted", "Point at a dimension to read it."));
    const list = h("dl.lq-facts", { id: "liquid-dimensions" }, d.dimensions.map((m) => h("div", { dataset: { dim: m.id } }, h("dt", m.title), h("dd.mono", { dataset: { si: String(m.value_m) } }, t[m.id]))));
    const point = (id) => {
      const m = id && d.dimensions.find((x) => x.id === id);
      for (const e of fig.body.querySelectorAll("[data-dim]")) e.classList.toggle("on", e.dataset.dim === id);
      if (m) readout.replaceChildren(h("strong", `${m.title}: `), h("span.mono", t[m.id])); else idle();
    };
    for (const e of list.children) { e.addEventListener("mouseenter", () => point(e.dataset.dim)); e.addEventListener("mouseleave", () => point(null)); }
    idle();
    fig.body.replaceChildren(h("div.drawing-frame", fitted((w) => engineSvg(d, t, w, point), { min: 420 })), readout, list, h("p.small.muted", d.note || ""));
  }

  function summary(r) {
    if (!r) { sum.replaceChildren(h("header.mini-head", h("h3", "Solve")), h("p.muted", S.page && S.page.error ? "The last solve gave no engine: the reason is at the top of this page." : "Not solved yet.")); parts.replaceChildren(sum); return; }
    const c = r.chamber, n = r.nozzle, more = (title, id, ...body) => h("section.mini-card", { id, "aria-label": title }, h("header.mini-head", h("h3", title)), body);
    parts.replaceChildren(sum, more("Chamber", "liquid-chamber-facts", ctx.facts(c.rows), c.lstar_note ? h("p.small.muted", `L*: ${c.lstar_note}.`) : null),
      more("Nozzle", "liquid-nozzle-facts", ctx.facts(n.rows), h("p.small", { dataset: { separates: String(n.separates) } }, n.separates ? "At this ambient pressure the flow is likely to leave the wall (screening)." : `At this ambient pressure: ${n.expansion}, no separation expected (screening).`),
        n.angles_from ? h("p.small.muted", `Bell angles: ${n.angles_from}.`) : null));
    const s = r.solve;
    sum.replaceChildren(...[h("header.mini-head", h("h3", "Solve"), h(`span.badge.${s.ok ? "success" : "danger"}`, { id: "liquid-converged", dataset: { state: s.state } }, icon(s.ok ? "circle-check" : "circle-x"), h("span", s.title))),
      s.stale ? h("p.small.lq-stale", { id: "liquid-stale" }, icon("clock"), " Stale: the inputs changed since this solve.") : null, h("p.small", s.text),
      ctx.facts(s.rows), h("p.small", { id: "liquid-warning-count" }, s.warnings ? `${s.warnings} warning${s.warnings === 1 ? "" : "s"}: ` : "No warnings.", s.warnings ? h("button.link-btn", { type: "button", onclick: ctx.openWarnings }, "read them") : null)].filter(Boolean));
  }

  async function load() {
    const p = S.page, r = p && p.results;
    ctx.notes(notes);
    const byId = Object.fromEntries(((r && r.kpis) || []).map((k) => [k.id, k]));
    const cred = p && (p.credibility || []).find((c) => c.method_id === "liquid.performance");
    for (const [k, el] of Object.entries(cards)) {
      el.hidden = !!r && !byId[k];
      el.update({ value: byId[k] ? byId[k].value : null, credibility: byId[k] ? cred || undefined : undefined, stale: !!r && p.status === "stale" });
    }
    src.replaceChildren(r ? sourceRow("Gas from", r.source, cred ? cred.badge : null, cred) : "");
    summary(r);
    const st = project.status;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Drawing", "Liquid engine, section"], ["State", STATE_TEXT[p ? p.status : "absent"] || "not started"], ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"], ["Credibility", r ? "ESTIMATE" : "—"]]).firstChild);
    await draw(r && r.drawing);
  }
  return { dirty: true, load };
}
