// Hybrid Motor, Define tab (UX-HY1): mode, targets card (sizing), propellant pair, regression-law picker (law, flux range,
// source; the law plotted over its tested flux range with the run's flux band over it), feed type picker with schematic
// diagrams, tank and injector, grain and nozzle cards, conditions and HYB-09 guidance limits. On the results side: the law
// plot, the feed schematic and the motor section from GET /v1/hybrid/drawings (drawn from the inputs, no solve).
import { h, icon } from "../dom.js";
import { renderTopbar } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented, combobox } from "../components/inputs.js";
import { plot } from "../components/plot.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { project, pageState, STATE_TEXT } from "../project.js";
import { prefs } from "../prefs.js";
import { entitySvg, svgEl } from "./drawing.js";
import { clone, figureFrame, titleBlock, rateInUnit, errText } from "./sheet.js";

const MODES = [["simulate", "Simulate a motor"], ["sizing", "Size from targets"]];
const FEEDS = [["n2o_blowdown", "N2O blowdown"], ["n2o_pressurant", "N2O + pressurant"], ["gox_regulated", "Regulated GOX"], ["constant", "Constant flow"]];
const FEED_TEXT = {
  n2o_blowdown: "Self-pressurising nitrous oxide: the tank's own vapour pressure drives the liquid through the injector; after the liquid runs out the vapour flows.",
  n2o_pressurant: "Liquid N2O topped by helium (regulated or blowdown): the burn ends at liquid run-out.",
  gox_regulated: "Gaseous oxygen from a bottle through a regulator: a compressible orifice feeds the chamber.",
  constant: "A fixed oxidizer flow for a set time: the closed-form check case (V-HYB-01).",
};
const COUNT = { quantity: "ratio", units: ["1"], sig: 3 };

export function feedSchematic(kind) {
  const W = 360, H = 120;
  const svg = svgEl("svg", { class: "feed-schematic", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Schematic of the ${kind} feed` });
  const box = (x, y, w, ht, label, cls = "") => [svgEl("rect", { x, y, width: w, height: ht, rx: 6, class: `sch-part ${cls}` }),
    svgEl("text", { x: x + w / 2, y: y + ht + 14, "text-anchor": "middle", class: "sch-label" }, label)];
  const line = (x1, y1, x2, y2) => svgEl("line", { x1, y1, x2, y2, class: "sch-line" });
  const parts = [];
  if (kind === "gox_regulated") {
    parts.push(...box(10, 20, 50, 70, "GOX bottle"), line(60, 55, 95, 55), svgEl("circle", { cx: 110, cy: 55, r: 14, class: "sch-part" }),
      svgEl("text", { x: 110, y: 87, "text-anchor": "middle", class: "sch-label" }, "regulator"), line(124, 55, 160, 55));
  } else if (kind === "constant") {
    parts.push(svgEl("text", { x: 40, y: 58, "text-anchor": "middle", class: "sch-label" }, "fixed flow"), line(70, 55, 160, 55));
  } else {
    if (kind === "n2o_pressurant") parts.push(...box(10, 4, 50, 24, "helium"), line(35, 28, 35, 36));
    parts.push(svgEl("rect", { x: 10, y: 36, width: 50, height: 60, rx: 8, class: "sch-part" }),
      svgEl("rect", { x: 11, y: 62, width: 48, height: 33, class: "sch-liquid" }),
      svgEl("text", { x: 35, y: 112, "text-anchor": "middle", class: "sch-label" }, "N2O tank"), line(60, 80, 160, 80), line(160, 80, 160, 55));
  }
  parts.push(svgEl("rect", { x: 160, y: 40, width: 8, height: 30, class: "sch-part" }),
    svgEl("text", { x: 164, y: 28, "text-anchor": "middle", class: "sch-label" }, "injector"),
    ...box(170, 35, 120, 40, "fuel grain, port"), svgEl("line", { x1: 172, y1: 55, x2: 288, y2: 55, class: "sch-port" }),
    svgEl("polygon", { points: "290,35 315,50 315,60 290,75", class: "sch-part" }), svgEl("polygon", { points: "315,50 350,38 350,72 315,60", class: "sch-part" }),
    svgEl("text", { x: 330, y: 92, "text-anchor": "middle", class: "sch-label" }, "nozzle"));
  svg.append(...parts);
  return svg;
}

export function defineTab(ctx) {
  const { S, sheets, commit, inputsHost } = ctx;
  const T = { lawSeq: 0, secSeq: 0, plots: [] };

  function num(label, obj, key, quantity, extra = {}) {
    return numberInput({ label, quantity, value: obj[key], inline: true, id: extra.id, min: extra.min, max: extra.max, units: extra.units, sig: extra.sig,
      kind: extra.kind, tip: { definition: extra.tip || `Project input hybrid.${extra.path || key}; stored in SI`, source: extra.source || "project file" },
      onCommit: async (v) => { obj[key] = v; if (extra.after) extra.after(); await commit(`${label} changed`); } });
  }
  const law = () => (S.laws || []).find((l) => l.id === (S.inp.regression || {}).law_id) || null;

  function modeCard() {
    const seg = segmented({ label: "Motor mode", options: MODES, value: S.inp.mode || "simulate", small: true, onChange: async (v) => {
      S.inp.mode = v;
      if (v === "sizing" && !S.inp.sizing) S.inp.sizing = clone((S.defs.sizing[S.inp.feed.kind] || S.defs.sizing.n2o_blowdown).sizing);
      if (v === "simulate" && !S.inp.grain) { const d = S.defs.simulate[S.inp.feed.kind] || S.defs.simulate.n2o_blowdown; S.inp.grain = clone(d.grain); S.inp.nozzle = clone(d.nozzle); }
      renderInputs();
      await commit(v === "sizing" ? "Switched to sizing from targets" : "Switched to simulating the motor");
      renderTopbar();
    } });
    return card({ title: "Motor", id: "card-hybrid-mode", body: [h("div.field", h("span.field-label", "Mode"), seg),
      h("p.small.muted", S.inp.mode === "sizing" ? "Size proposes the grain, throat, expansion ratio, tank and injector that meet the targets, then simulates them; the Review tab can take the proposal over (Apply proposal)."
        : "Simulate runs the burn of the motor below.")] });
  }

  // the O/F span of the selected pair's thermochemistry grid (hybrid.grid OF_MIN, OF_MAX)
  const ofRange = () => (S.defs.of_ranges || {})[S.inp.propellant.pair] || [0.5, 20];

  function propellantCard() {
    const pr = S.inp.propellant;
    const pairs = S.defs.pairs || [];
    const withGrid = new Set(S.defs.pairs_with_grid || []);
    return card({ title: "Propellant", id: "card-hybrid-propellant", body: [
      combobox({ label: "Oxidizer / fuel pair", id: "in-hybrid-pair", value: pr.pair,
        items: pairs.map((x) => ({ value: x, label: x, hint: withGrid.has(x) ? "" : "no grid shipped" })),
        onChange: async (v) => { pr.pair = v; renderInputs(); await commit("Propellant pair changed"); } }),
      withGrid.has(pr.pair) ? h("p.small.muted", { id: "hybrid-grid-range" }, `NASA CEA data for O/F ${ofRange()[0]} to ${ofRange()[1]}. Outside it the nearest value is used, with a warning.`) : banner("warning", `No thermochemistry grid is shipped for ${pr.pair}: the motor cannot be simulated with it.`),
      num("Fuel density", pr, "fuel_density_kg_m3", "density", { id: "in-hybrid-fuel_density", min: 300, max: 3000, path: "propellant.fuel_density_kg_m3" }),
      num("Combustion (c*) efficiency", pr, "combustion_efficiency", "ratio", { id: "in-hybrid-eta_c", min: 0.5, max: 1.05, path: "propellant.combustion_efficiency",
        tip: "Multiplies the grid's c*; Test Data calibrates it" }),
    ] });
  }

  function lawCard() {
    const rg = S.inp.regression;
    const l = law();
    const body = [combobox({ label: "Regression law", id: "in-hybrid-law", value: rg.law_id || null,
      items: (S.laws || []).map((x) => ({ value: x.id, label: `${x.id}: ${x.fuel} / ${x.oxidizer}`, hint: `Gox ${x.gox_min_kg_m2s}-${x.gox_max_kg_m2s} kg/(m² s)` })),
      onChange: async (v) => { S.inp.regression = { law_id: v }; renderInputs(); drawLaw(); await commit("Regression law changed"); } })];
    if (rg.custom) body.push(h("p.small", h("strong", "Custom law: "), `${rg.custom.id} (a ${rg.custom.a}, n ${rg.custom.n}, ${rg.custom.units}); ${rg.custom.source}`));
    if (l) {
      body.push(h("p.small", { id: "hybrid-law-facts" }, `r = a Gox^n with a = ${l.a} (${l.units}), n = ${l.n}; tested ${l.gox_min_kg_m2s} to ${l.gox_max_kg_m2s} kg/(m² s).`),
        h("p.small.muted", h("strong", "Conditions: "), l.conditions), h("p.small.muted.prop-source", h("strong", "Source: "), l.source));
      const feedOx = (S.inp.feed || {}).oxidizer || (S.inp.propellant.pair || "").split("/")[0];
      if (feedOx && l.oxidizer !== feedOx) body.push(banner("warning", `This law was measured with ${l.oxidizer}; the motor burns ${feedOx}. The regression result is an ESTIMATE.`));
    }
    return card({ title: "Regression law", id: "card-hybrid-law", subtitle: "How fast the grain burns away", body });
  }

  const apart = (f) => f.kind === "n2o_blowdown" && !!f.tank && f.tank.model === "liquid_vapour_apart";

  /** Which model the emptying tank follows, and the diameter that the better one needs. */
  function tankModelRows(f, t, p) {
    const on = apart(f);
    const rows = [h("div.field", { id: "hybrid-tank-model" }, h("span.field-label", "Tank model"), segmented({ label: "Tank model", options: [["liquid_vapour_apart", "Liquid and vapour apart"], ["equilibrium", "In balance"]],
      value: on ? "liquid_vapour_apart" : "equilibrium", small: true, onChange: async (v) => {
        if (v === "equilibrium") delete t.model;
        else {
          t.model = v;
          if (!t.inner_diameter_m) t.inner_diameter_m = Math.round(1000 * Math.cbrt((4 * t.volume_m3) / (5 * Math.PI))) / 1000;       // five diameters tall, until the real one is entered
        }
        renderInputs();
        await commit(v === "equilibrium" ? "Tank: liquid and vapour in balance" : "Tank: liquid and vapour apart");
      } }))];
    if (on) rows.push(num("Tank inner diameter", t, "inner_diameter_m", "length", { id: "in-hybrid-tank-diameter", min: 0.01, max: 2, path: p("tank", "inner_diameter_m"), tip: "The liquid's surface sets how fast it evaporates" }));
    rows.push(h("p.small.muted", { id: "hybrid-tank-model-note" }, on
      ? "Evaporation takes time, so the pressure first drops and the liquid stays warmer than the vapour. Within 10 % of a published test of a 35 litre tank, from the first instant to the last of the vapour."
      : "The liquid boils as fast as the pressure asks. Simpler, and up to 35 % too high in pressure in the same published test, most of it after the liquid has run out."));
    return rows;
  }

  function feedCard() {
    const f = S.inp.feed;
    const seg = segmented({ label: "Feed type", options: FEEDS, value: f.kind, small: true, onChange: async (v) => {
      const d = S.defs.simulate[v];
      S.inp.feed = clone(d.feed);
      if (v === "gox_regulated" && !S.inp.propellant.pair.startsWith("GOX")) S.inp.propellant.pair = d.propellant.pair;
      if (v !== "gox_regulated" && S.inp.propellant.pair.startsWith("GOX")) S.inp.propellant.pair = d.propellant.pair;
      renderInputs();
      await commit(`Feed: ${FEEDS.find((x) => x[0] === v)[1]}`);
    } });
    const rows = [h("div.field", h("span.field-label", "Feed"), seg), h("p.small.muted", FEED_TEXT[f.kind]), h("div.feed-schematic-host", feedSchematic(f.kind))];
    const p = (o, k) => `feed.${o ? `${o}.` : ""}${k}`;
    if (f.kind === "constant") {
      rows.push(num("Oxidizer flow", f, "mdot_kg_s", "mass_flow", { id: "in-hybrid-mdot", min: 1e-4, max: 100, path: p(null, "mdot_kg_s") }),
        num("Duration", f, "duration_s", "time", { id: "in-hybrid-duration", min: 0.05, max: 200, path: p(null, "duration_s") }));
    }
    if (f.tank) {
      const t = f.tank;
      rows.push(h("h4.sub", "Tank"), num("Tank volume", t, "volume_m3", "volume", { id: "in-hybrid-tank-volume", min: 1e-5, max: 2, path: p("tank", "volume_m3") }),
        num("Tank temperature", t, "temperature_K", "temperature", { id: "in-hybrid-tank-T", min: 230, max: 309, path: p("tank", "temperature_K"),
          tip: "Saturated N2O at this temperature (CoolProp); 309.5 K is the critical point" }));
      if (t.fill_fraction !== undefined && t.fill_fraction !== null) rows.push(num("Fill (liquid volume fraction)", t, "fill_fraction", "ratio", { id: "in-hybrid-tank-fill", min: 0.05, max: 0.99, path: p("tank", "fill_fraction") }));
      else rows.push(num("N2O mass", t, "n2o_mass_kg", "mass", { id: "in-hybrid-tank-mass", min: 0.01, max: 1000, path: p("tank", "n2o_mass_kg") }));
      if (f.kind === "n2o_blowdown") rows.push(...tankModelRows(f, t, p));
    }
    if (f.pressurant) {
      const q = f.pressurant;
      rows.push(h("h4.sub", "Pressurant"), h("div.field", h("span.field-label", "Mode"), segmented({ label: "Pressurant mode", options: [["regulated", "Regulated"], ["blowdown", "Blowdown"]], value: q.mode || "regulated", small: true,
        onChange: async (v) => { q.mode = v; await commit("Pressurant mode changed"); } })),
      num("Pressurant pressure", q, "pressure_Pa", "pressure", { id: "in-hybrid-press-p", min: 1e5, max: 3e7, path: p("pressurant", "pressure_Pa") }));
    }
    if (f.regulator) {
      rows.push(h("h4.sub", "Regulator and bottle"), num("Regulated pressure", f.regulator, "pressure_Pa", "pressure", { id: "in-hybrid-reg-p", min: 1e5, max: 3e7, path: p("regulator", "pressure_Pa") }));
      if (f.bottle) rows.push(num("Bottle volume", f.bottle, "volume_m3", "volume", { id: "in-hybrid-bottle-V", min: 1e-4, max: 1, path: p("bottle", "volume_m3") }),
        num("Bottle pressure", f.bottle, "pressure_Pa", "pressure", { id: "in-hybrid-bottle-p", min: 1e5, max: 4e7, path: p("bottle", "pressure_Pa") }));
    }
    if (f.injector) {
      const j = f.injector;
      rows.push(h("h4.sub", "Injector"), num("Discharge coefficient", j, "cd", "ratio", { id: "in-hybrid-inj-cd", min: 0.1, max: 1, path: p("injector", "cd"), tip: "SPI discharge coefficient; a cold-flow test gives it (Test Data)" }));
      if (j.holes !== undefined && j.holes !== null) rows.push(num("Holes", j, "holes", "ratio", { ...COUNT, id: "in-hybrid-inj-holes", min: 1, max: 200, path: p("injector", "holes") }),
        num("Hole diameter", j, "hole_diameter_m", "length", { id: "in-hybrid-inj-d", min: 1e-4, max: 0.05, path: p("injector", "hole_diameter_m") }));
      else rows.push(num("Flow area", j, "area_m2", "area", { id: "in-hybrid-inj-area", min: 1e-8, max: 0.01, path: p("injector", "area_m2") }));
      if (apart(f)) {
        if (!j.cd_vapour) j.cd_vapour = S.defs.cd_vapour;
        rows.push(num("Discharge coefficient of the vapour", j, "cd_vapour", "ratio", { id: "in-hybrid-inj-cd-vapour", min: 0.1, max: 1, path: p("injector", "cd_vapour"),
          tip: "After the liquid only vapour flows, and vapour does not boil in the hole. A gas through a square-edged hole: about 0.84 (Perry 1949)" }));
      }
      if (f.kind.startsWith("n2o")) rows.push(h("div.field", h("span.field-label", "Model"), segmented({ label: "Injector model", options: [["dyer", "Dyer"], ["hem", "HEM"], ["spi", "SPI"]], value: j.model || "dyer", small: true,
        onChange: async (v) => { j.model = v; await commit(`Injector model ${v.toUpperCase()}`); } })), h("p.small.muted", "Dyer (non-homogeneous non-equilibrium) flows the motor; SPI and HEM are always shown beside it on the Review tab."));
    }
    return card({ title: "Feed", id: "card-hybrid-feed", subtitle: "Tank, valve and lines", body: rows });
  }

  function grainCard() {
    S.inp.grain = S.inp.grain || clone(S.defs.simulate.n2o_blowdown.grain);
    const g = S.inp.grain;
    const after = () => section();
    return card({ title: "Fuel grain", id: "card-hybrid-grain", subtitle: "one circular port", body: [
      num("Port diameter", g, "port_diameter_m", "length", { id: "in-hybrid-port", min: 1e-3, max: 2, after, path: "grain.port_diameter_m" }),
      num("Outer diameter", g, "outer_diameter_m", "length", { id: "in-hybrid-od", min: 2e-3, max: 2, after, path: "grain.outer_diameter_m" }),
      num("Length", g, "length_m", "length", { id: "in-hybrid-length", min: 1e-2, max: 10, after, path: "grain.length_m" })] });
  }

  function nozzleCard() {
    S.inp.nozzle = S.inp.nozzle || clone(S.defs.simulate.n2o_blowdown.nozzle);
    const n = S.inp.nozzle;
    const after = () => section();
    return card({ title: "Nozzle", id: "card-hybrid-nozzle", body: [
      num("Throat diameter", n, "throat_diameter_m", "length", { id: "in-hybrid-throat", min: 1e-4, max: 2, after, path: "nozzle.throat_diameter_m" }),
      num("Exit diameter", n, "exit_diameter_m", "length", { id: "in-hybrid-exit", min: 1e-4, max: 5, after, path: "nozzle.exit_diameter_m" }),
      num("Nozzle (Cf) efficiency", n, "efficiency", "ratio", { id: "in-hybrid-eta_f", min: 0.5, max: 1, path: "nozzle.efficiency", tip: "Multiplies the thrust coefficient; Test Data calibrates it" })] });
  }

  function sizingCard() {
    S.inp.sizing = S.inp.sizing || clone((S.defs.sizing[S.inp.feed.kind] || S.defs.sizing.n2o_blowdown).sizing);
    const z = S.inp.sizing;
    const f = (label, key, q, extra = {}) => num(label, z, key, q, { id: `in-hybrid-sizing-${key}`, path: `sizing.${key}`, ...extra });
    return card({ title: "Targets", id: "card-hybrid-sizing", subtitle: "A motor from its targets", body: [
      f("Average thrust", "average_thrust_N", "thrust", { min: 1, max: 1e6 }), f("Burn time", "burn_time_s", "time", { min: 0.2, max: 200 }),
      f("Chamber pressure at ignition", "pc_ignition_Pa", "pressure", { min: 2e5, max: 2e7 }),
      f("Average O/F (optional)", "of_average", "ratio", { min: ofRange()[0], max: ofRange()[1], tip: "Empty: the pair's library default" }),
      f("Grain outer diameter (optional)", "grain_od_m", "length", { min: 5e-3, max: 2 })] });
  }

  function conditionsCard() {
    S.inp.hazard_limits = S.inp.hazard_limits || {};
    const hz = S.inp.hazard_limits;
    return card({ title: "Conditions and guidance limits", id: "card-hybrid-conditions", collapsed: true, body: [
      num("Ambient pressure", S.inp, "ambient_p_Pa", "pressure", { id: "in-hybrid-ambient", min: 0, max: 2e5 }),
      h("p.small.muted", "The nitrous oxide hazard flags use these limits (empty: the app's defaults). They are guidance — not a safety analysis."),
      num("Near-critical tank temperature", hz, "near_critical_K", "temperature", { id: "in-hybrid-hz-crit", min: 251, max: 309.5, path: "hazard_limits.near_critical_K" }),
      num("Tank MEOP", hz, "meop_Pa", "pressure", { id: "in-hybrid-hz-meop", min: 1e5, max: 4e7, path: "hazard_limits.meop_Pa" }),
      num("Least injector pressure drop (fraction of Pc)", hz, "min_injector_dp_fraction", "ratio", { id: "in-hybrid-hz-dp", min: 0, max: 2, path: "hazard_limits.min_injector_dp_fraction" })] });
  }

  function renderInputs() {
    if (!S.inp) return;
    const cards = [modeCard(), propellantCard(), lawCard(), feedCard()];
    if (S.inp.mode === "sizing") cards.push(sizingCard());
    else cards.push(grainCard(), nozzleCard());
    cards.push(conditionsCard());
    inputsHost.replaceChildren(...cards);
    section();
    drawLaw();
  }

  // ------------------------------------------------------------------ results side
  const bannerHost = h("div.sheet-banner");
  const lawFig = figureFrame("Regression law over its tested flux range", null, "hybrid-law-figure");
  const feedFig = figureFrame("Feed system", null, "hybrid-feed-figure");
  const secFig = figureFrame("Motor section to scale", null, "hybrid-section-figure");
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheets.Define.append(bannerHost, lawFig.el, feedFig.el, secFig.el, title);

  function destroyPlots() { for (const p of T.plots) { try { p.destroy(); } catch (_) { /* gone */ } } T.plots = []; }

  async function drawLaw() {
    const seq = ++T.lawSeq;
    const rg = S.inp && S.inp.regression;
    if (!rg) return;
    let c;
    try { c = await api.post("/v1/hybrid/law_curve", rg.law_id ? { law_id: rg.law_id } : { law: rg.custom }); }
    catch (e) { lawFig.body.replaceChildren(banner("error", errText(e))); return; }
    if (seq !== T.lawSeq) return;
    const rv = S.review && S.review.values;
    const rc = rv && rv.regression && rv.regression.range_check;
    const band = rc && rc.gox_run_kg_m2s && rc.gox_run_kg_m2s[0] !== null ? rc.gox_run_kg_m2s : null;
    const R = await rateInUnit([c.r_m_s]);
    if (seq !== T.lawSeq) return;
    destroyPlots();
    // the axis reaches the run's lowest and highest flux when they lie outside the tested range: their markers must be seen
    const lo = band && band[0] < c.gox_kg_m2s[0] ? [band[0]] : [], hi = band && band[1] > c.gox_kg_m2s[c.gox_kg_m2s.length - 1] ? [band[1]] : [];
    const xs = [...lo, ...c.gox_kg_m2s, ...hi];
    const series = [{ label: `${c.id} over its tested range`, values: [...lo.map(() => null), ...R.arrays[0], ...hi.map(() => null)], role: "current" }];
    const events = band ? [{ x: band[0], label: "run: lowest flux" }, { x: band[1], label: "run: highest flux" }] : [];
    const pl = plot({ title: "Regression rate against oxidizer flux", id: "hybrid-plot-law", x: { label: "Oxidizer flux", unit: "kg/(m² s)", values: xs },
      y: { label: "Regression rate", unit: R.unit }, series, height: 220, events, filename: "regression_law.csv" });
    T.plots.push(pl);
    lawFig.body.replaceChildren(pl, h("p.small.muted", { id: "hybrid-flux-band" }, band
      ? `The run's flux spans ${band[0].toPrecision(3)} to ${band[1].toPrecision(3)} kg/(m² s) (markers); the law was tested at ${c.range_kg_m2s[0]} to ${c.range_kg_m2s[1]}.${rc.outside ? " Part of the burn is outside it: OUTSIDE VALIDATED RANGE." : ""}`
      : "Simulate to see the run's flux band over the law's tested range."));
  }

  async function section() {
    const seq = ++T.secSeq;
    feedFig.body.replaceChildren(feedSchematic(S.inp.feed.kind), h("p.small.muted", FEED_TEXT[S.inp.feed.kind]));
    let d;
    try { d = await api.get("/v1/hybrid/drawings"); } catch (e) { d = { drawings: [], note: errText(e) }; }
    if (seq !== T.secSeq) return;
    const sec = (d.drawings || []).find((x) => x.id === "section");
    secFig.body.replaceChildren(sec ? h("div.drawing-frame", entitySvg(sec.entities, sec.bounds_m, "Hybrid motor section, drawn from the inputs"))
      : h("p.small.muted", S.inp.mode === "sizing" ? "Sizing mode: the section of the proposed motor is drawn after Size." : (d.note || "Add the motor to the project to see its section.")));
  }

  function renderBanner() {
    bannerHost.replaceChildren();
    if (pageState(ctx.p.modules) === "stale") bannerHost.append(banner("warning", "The inputs changed since the last run: Review, Tank and Drawings show the old result, dimmed, until you simulate again."));
    if (!S.hasModule) bannerHost.append(banner("info", "These are example values, not yet in the project. Edit them or press Simulate to add the motor to the project."));
  }

  function renderTitle() {
    const st = project.status;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Hybrid motor: definition"],
      ["State", STATE_TEXT[pageState(ctx.p.modules)] || "not started"], ["Units", prefs.unit_system], ["Feed", (FEEDS.find((x) => x[0] === S.inp.feed.kind) || [0, "—"])[1]],
      ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"]]).firstChild);
  }

  return {
    dirty: true,
    renderInputs,
    onInputs() { renderInputs(); },
    load: async () => { renderBanner(); renderTitle(); drawLaw(); },
    onShow: () => { renderBanner(); renderTitle(); if (!inputsHost.children.length) renderInputs(); },
    problem() {
      if (!S.inp) return "The page is loading";
      if (!(S.defs.pairs_with_grid || []).includes(S.inp.propellant.pair)) return `No thermochemistry grid for ${S.inp.propellant.pair}`;
      if (!S.inp.regression || (!S.inp.regression.law_id && !S.inp.regression.custom)) return "Choose a regression law";
      if (S.inp.mode === "sizing") return S.inp.sizing ? null : "Enter the sizing targets";
      const g = S.inp.grain || {};
      if (!(g.port_diameter_m < g.outer_diameter_m)) return "The port must be smaller than the grain's outer diameter";
      if (!S.inp.nozzle || !(S.inp.nozzle.exit_diameter_m > S.inp.nozzle.throat_diameter_m)) return "The nozzle exit must be larger than its throat";
      return null;
    },
    get plots() { return T.plots; },
  };
}
void icon;
