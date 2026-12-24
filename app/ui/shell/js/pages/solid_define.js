// Solid Motor, Define tab (UX-SM1, UX-SM2): the input sheet of the motor (mode, propellant and burn
// rate, one card per segment with its live cross-section, nozzle, sizing targets, conditions) and,
// on the results side, the motor section to scale with dimensions on hover and the selected
// segment's port at full size. Previews come from POST /v1/solid/preview (port outlines from the
// engine's grain functions, no fast marching, no solve).
import { h, icon } from "../dom.js";
import { setLastAction, renderTopbar } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented, combobox } from "../components/inputs.js";
import { tooltip } from "../components/overlay.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { project, pageState, STATE_TEXT } from "../project.js";
import { prefs } from "../prefs.js";
import { crossSectionSvg, sectionSvg } from "./drawing.js";
import { clone, figureFrame, titleBlock, errText } from "./sheet.js";
import { erosionBlock } from "./solid_erosion.js";

const MODES = [["grain", "Grain definition"], ["sizing", "Size from targets"]];
const COUNT = { quantity: "ratio", units: ["1"], sig: 3 };

export function defineTab(ctx) {
  const { S, sheets, commit, id } = ctx;
  const inputsHost = ctx.inputsHost;
  const T = { dirty: true, selected: 0, previews: [], previewSeq: [], sectionSeq: 0, section: null };

  // ------------------------------------------------------------------ helpers
  const shapeOf = (sid) => S.defs.shapes.find((s) => s.id === sid) || { fields: [], label: sid, note: "" };

  function num(label, obj, key, quantity, extra = {}) {
    return numberInput({ label, quantity, value: obj[key], inline: true, id: extra.id, min: extra.min, max: extra.max, units: extra.units, sig: extra.sig,
      kind: extra.kind, linked: extra.linked,
      tip: { definition: extra.tip || `Project input solid.${extra.path || key}; stored in SI`, source: extra.source || "project file" },
      // the preview is drawn from the new value at once; the project write follows (UX-SM1 < 50 ms)
      onCommit: async (v) => { obj[key] = v; if (extra.after) extra.after(); await commit(`${label} changed`); } });
  }

  // ------------------------------------------------------------------ cards
  function modeCard() {
    const seg = segmented({ label: "Motor mode", options: MODES, value: S.inp.mode || "grain", small: true, onChange: async (v) => {
      S.inp.mode = v;
      if (v === "sizing" && !S.inp.sizing) S.inp.sizing = clone(S.defs.inputs.sizing);
      if (v === "grain" && !(S.inp.segments || []).length) S.inp.segments = clone(S.defs.inputs.segments);
      if (v === "grain" && !S.inp.nozzle) S.inp.nozzle = clone(S.defs.inputs.nozzle);
      renderInputs();
      await commit(v === "sizing" ? "Switched to sizing from targets" : "Switched to grain definition");
      renderTopbar();
    } });
    const note = S.inp.mode === "sizing"
      ? "The app proposes BATES segments, a throat and an exit diameter that meet the targets, then simulates them. Size runs the solid.size job; the proposal can be taken over as a grain definition from the Review tab."
      : "Simulate runs the solid.simulate job on the segments and nozzle below.";
    return card({ title: "Motor", id: "card-solid-mode", body: [h("div.field", h("span.field-label", "Mode"), seg), h("p.small.muted", note)] });
  }

  function propellantCard() {
    const pr = S.inp.propellant;
    const solids = (S.lib && S.lib.solids) || [];
    const laws = S.defs.burn_rates;
    const brId = (pr.burn_rate || {}).library_id || null;
    const law = laws.find((l) => l.id === brId);
    const body = [
      combobox({ label: "Propellant", id: "in-solid-propellant", value: pr.library_id || null,
        items: solids.map((r) => ({ value: r.id, label: r.name || r.id })),
        onChange: async (v) => {
          const rec = solids.find((r) => r.id === v);
          pr.library_id = v;
          pr.name = v;
          const match = laws.find((l) => l.available && l.id.split(" ")[0] === v);
          pr.burn_rate = match ? { library_id: match.id } : (pr.burn_rate && pr.burn_rate.ranges ? pr.burn_rate : { library_id: null });
          if (rec && rec.of_default) pr.of = null;
          renderInputs();
          await commit("Propellant changed");
        } }),
      num("Density", pr, "density_kg_m3", "density", { id: "in-solid-density", min: 500, max: 5000, path: "propellant.density_kg_m3",
        tip: "Grain density as cast (measured; the theoretical value is an upper bound)" }),
      combobox({ label: "Burn-rate record", id: "in-solid-burnrate", value: brId,
        items: laws.map((l) => ({ value: l.id, label: l.name, hint: l.available ? (l.unverified_ranges ? "not checked" : "") : "unavailable" })),
        onChange: async (v) => {
          const l = laws.find((x) => x.id === v);
          if (l && !l.available) { renderInputs(); return; }
          pr.burn_rate = { library_id: v };
          renderInputs();
          await commit("Burn-rate record changed");
        } }),
    ];
    if (law && !law.available) body.push(banner("warning", `Unavailable: ${law.reason}`));
    if (law && law.unverified_ranges) {
      const b = h("span.badge.warning.not-checked", { tabindex: "0", dataset: { unverified: "burn-rate ranges" } }, icon("triangle-exclamation-point"),
        `${law.unverified_ranges} of ${law.ranges} ranges not checked at source`);
      tooltip(b, law.note || "Written from memory of the source table; compare with the source before relying on the result.", "bottom");
      body.push(h("div.unverified-row", b));
    }
    if (law && law.sigma_p_per_K === null) body.push(h("p.small.muted", "No published temperature sensitivity for this record: the hot and cold runs use the app's assumed value and say so on the Review tab."));
    if (law && law.source) body.push(h("p.small.muted.prop-source", h("strong", "Source: "), law.source));
    return card({ title: "Propellant", id: "card-solid-propellant", body, getValues: () => pr });
  }

  function segmentCard(seg, i) {
    const sh = shapeOf(seg.shape);
    const pick = S.defs.shapes.filter((s) => s.id !== "custom" || seg.shape === "custom");
    const host = h("div.xsec-host", { id: `solid-xsec-${i}` });
    const msg = h("div.field-msg.xsec-msg", { "aria-live": "polite" });
    const fid = (k) => `in-seg-${i}-${k}`;
    const after = () => { preview(i); section(); };
    const fields = [
      combobox({ label: "Grain shape", id: fid("shape"), value: seg.shape, items: pick.map((s) => ({ value: s.id, label: s.label })),
        onChange: async (v) => {
          const ns = shapeOf(v);
          const keep = { shape: v, outer_diameter_m: seg.outer_diameter_m, length_m: seg.length_m, inhibited: {} };
          for (const f of ns.fields) keep[f.key] = f.default;
          S.inp.segments[i] = keep;
          renderInputs();
          await commit(`Segment ${i + 1}: shape ${ns.label}`);
        } }),
      h("p.small.muted", sh.note),
      num("Outer diameter", seg, "outer_diameter_m", "length", { id: fid("outer_diameter_m"), min: 1e-3, max: 2, after, path: `segments.${i}.outer_diameter_m` }),
      num("Length", seg, "length_m", "length", { id: fid("length_m"), min: 1e-3, max: 10, after, path: `segments.${i}.length_m` }),
      ...sh.fields.map((f) => (f.quantity === "count"
        ? num(f.label, seg, f.key, "ratio", { ...COUNT, id: fid(f.key), min: 1, max: 32, after, path: `segments.${i}.${f.key}` })
        : num(f.label, seg, f.key, f.quantity, { id: fid(f.key), min: 0, max: 2, after, path: `segments.${i}.${f.key}` }))),
    ];
    seg.inhibited = seg.inhibited || {};
    const eff = (T.previews[i] && T.previews[i].inhibited) || {};
    const box = (key, label) => {
      const inp = h("input", { type: "checkbox", id: fid(`inhibit-${key}`) });
      inp.checked = seg.inhibited[key] === undefined || seg.inhibited[key] === null ? !!eff[key] : !!seg.inhibited[key];
      inp.addEventListener("change", async () => { seg.inhibited[key] = inp.checked; after(); await commit(`Segment ${i + 1}: ${label.toLowerCase()} ${inp.checked ? "inhibited" : "burning"}`); });
      return h("label.check", { for: inp.id }, inp, label);
    };
    fields.push(h("div.field", h("span.field-label", "Inhibited"), h("div.check-row", box("forward", "Forward end"), box("aft", "Aft end"), box("port", "Port"))));
    const actions = [
      { label: "Duplicate segment", onSelect: async () => { S.inp.segments.splice(i + 1, 0, clone(seg)); renderInputs(); await commit(`Segment ${i + 1} duplicated`); } },
      { label: "Move forward", onSelect: async () => { if (i > 0) { const a = S.inp.segments; [a[i - 1], a[i]] = [a[i], a[i - 1]]; renderInputs(); await commit(`Segment ${i + 1} moved forward`); } } },
      { label: "Move aft", onSelect: async () => { const a = S.inp.segments; if (i < a.length - 1) { [a[i + 1], a[i]] = [a[i], a[i + 1]]; renderInputs(); await commit(`Segment ${i + 1} moved aft`); } } },
    ];
    if (S.inp.segments.length > 1) actions.push({ label: "Remove segment", onSelect: async () => { S.inp.segments.splice(i, 1); T.selected = 0; renderInputs(); await commit(`Segment ${i + 1} removed`); } });
    const c = card({ title: `Segment ${i + 1}`, subtitle: sh.label, id: `card-seg-${i}`, actions, getValues: () => seg,
      body: [h("div.seg-layout", h("div.seg-fields", fields), h("div.seg-preview", host, msg))] });
    c.classList.add("seg-card");
    c.dataset.segment = String(i);
    c.addEventListener("focusin", () => select(i, false));
    return c;
  }

  function addSegmentButton() {
    return h("button.btn.add-seg", { type: "button", id: "solid-add-segment", onclick: async () => {
      const last = S.inp.segments[S.inp.segments.length - 1];
      S.inp.segments.push(last ? clone(last) : clone(S.defs.inputs.segments[0]));
      T.selected = S.inp.segments.length - 1;
      renderInputs();
      await commit("Segment added");
    } }, icon("plus"), "Add segment");
  }

  function nozzleCard() {
    S.inp.nozzle = S.inp.nozzle || clone(S.defs.inputs.nozzle);
    const nz = S.inp.nozzle;
    const after = () => section();
    const shared = "Shared with the Nozzle page and the Propellants loss inputs; a change here marks them stale.";
    return card({ title: "Nozzle", id: "card-solid-nozzle", subtitle: "throat, exit, half angle", body: [
      num("Throat diameter", nz, "throat_diameter_m", "length", { id: "in-solid-nozzle-throat_diameter_m", min: 1e-4, max: 2, after, path: "nozzle.throat_diameter_m", tip: shared }),
      num("Exit diameter", nz, "exit_diameter_m", "length", { id: "in-solid-nozzle-exit_diameter_m", min: 1e-4, max: 5, after, path: "nozzle.exit_diameter_m", tip: shared }),
      num("Divergent half angle", nz, "half_angle_rad", "angle", { id: "in-solid-nozzle-half_angle_rad", min: 0, max: 0.785, after, path: "nozzle.half_angle_rad",
        tip: "Conical half angle; the motor uses the divergence factor (1 + cos a)/2. The Nozzle page draws the contour and can use a bell." }),
      num("Nozzle efficiency", nz, "efficiency", "ratio", { id: "in-solid-nozzle-efficiency", min: 0.5, max: 1, path: "nozzle.efficiency",
        tip: "Multiplies the thrust coefficient for losses not modelled (1 = none)" }),
      ...erosionBlock(nz, commit, () => renderInputs()),                          // SOL-12 (T21)
      h("p.small.muted", "The contour, Mach number along the nozzle, separation screening and DXF are on the Nozzle page."),
      h("button.btn.small", { type: "button", onclick: () => { location.hash = "#/nozzle"; } }, icon("cone"), "Open the Nozzle page"),
    ] });
  }

  function sizingCard() {
    S.inp.sizing = S.inp.sizing || clone(S.defs.inputs.sizing);
    const sz = S.inp.sizing;
    const f = (label, key, q, extra = {}) => num(label, sz, key, q, { id: `in-solid-sizing-${key}`, path: `sizing.${key}`, ...extra });
    return card({ title: "Targets", id: "card-solid-sizing", body: [
      f("Total impulse", "total_impulse_Ns", "impulse", { min: 1, max: 1e7 }),
      f("Burn time", "burn_time_s", "time", { min: 0.05, max: 100 }),
      f("Highest chamber pressure", "max_pc_Pa", "pressure", { min: 2e5, max: 3e7, tip: "Limit for the hot-grain peak pressure" }),
      f("Grain outer diameter", "grain_od_m", "length", { min: 5e-3, max: 2 }),
      f("Pressure margin", "pressure_margin", "ratio", { min: 0, max: 0.8, tip: "Nominal peak aimed at (1 - margin) x the limit, before the hot check" }),
      f("Least port-to-throat ratio", "min_port_to_throat", "ratio", { min: 1, max: 10 }),
      f("Most segments", "max_segments", "ratio", { ...COUNT, min: 1, max: 40 }),
    ] });
  }

  function conditionsCard() {
    S.inp.grain_temperature = S.inp.grain_temperature || { nominal_K: 293.0, delta_K: 25.0 };
    const gt = S.inp.grain_temperature;
    return card({ title: "Conditions", id: "card-solid-conditions", collapsed: true, body: [
      num("Ambient pressure", S.inp, "ambient_p_Pa", "pressure", { id: "in-solid-ambient_p_Pa", min: 0, max: 2e5 }),
      num("Grain temperature", gt, "nominal_K", "temperature", { id: "in-solid-grain-T", min: 200, max: 360, path: "grain_temperature.nominal_K" }),
      num("Hot and cold offset", gt, "delta_K", "temperature_delta", { id: "in-solid-grain-dT", min: 0, max: 80, path: "grain_temperature.delta_K",
        tip: "The Review tab shows runs at the grain temperature plus and minus this offset" }),
    ] });
  }

  // ------------------------------------------------------------------ input sheet
  function renderInputs() {
    if (!S.inp || S.kind !== "motor") return;
    const cards = [modeCard(), propellantCard()];
    if (S.inp.mode === "sizing") cards.push(sizingCard());
    else {
      S.inp.segments = S.inp.segments || [];
      S.inp.segments.forEach((seg, i) => cards.push(segmentCard(seg, i)));
      cards.push(addSegmentButton(), nozzleCard());
    }
    cards.push(conditionsCard());
    inputsHost.replaceChildren(...cards);
    if (S.inp.mode !== "sizing") S.inp.segments.forEach((_, i) => preview(i));
    section();
  }

  // When the project changes (undo, another page, a solve): rebuild the sheet unless the user is
  // typing in it; values under the cursor are never replaced (UX-P5).
  // Called when the project's motor changed from outside this sheet (undo, another page, a sizing
  // proposal taken over): the cards are rebuilt so they write into the new inputs. The sheet's own
  // edits keep the same object and do not come here.
  function onInputs() { renderInputs(); }

  // ------------------------------------------------------------------ live previews
  async function preview(i) {
    const seg = S.inp.segments[i];
    if (!seg) return;
    const seq = (T.previewSeq[i] = (T.previewSeq[i] || 0) + 1);
    const t0 = performance.now();
    let pv;
    try { pv = await api.post("/v1/solid/preview", { segment: seg }); } catch (e) { pv = { error: (e && e.info) || { message: String(e) } }; }
    if (seq !== T.previewSeq[i]) return;
    T.previews[i] = pv;
    const host = document.getElementById(`solid-xsec-${i}`);
    if (!host) return;
    host.replaceChildren(crossSectionSvg(pv, { small: true }));
    const msg = host.parentElement.querySelector(".xsec-msg");
    if (msg) msg.textContent = pv.error ? `${pv.error.message}${pv.error.fix ? `. ${pv.error.fix}` : ""}` : pv.note || "";
    if (msg) msg.classList.toggle("error", !!pv.error);
    S.perf.preview_ms.push(performance.now() - t0);
    S.perf.last_preview = { segment: i, shape: seg.shape, at: performance.now() };
    if (S.perf.preview_ms.length > 200) S.perf.preview_ms.shift();
    if (i === T.selected) renderBig();
    renderTopbar();
  }

  // ------------------------------------------------------------------ results sheet (Define)
  const bannerHost = h("div.sheet-banner");
  const secFig = figureFrame("Motor section to scale", null, "solid-section-figure");
  const bigFig = figureFrame("Port of the selected segment", null, "solid-port-figure");
  const notes = h("div.sheet-note");
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheets.Define.append(bannerHost, secFig.el, bigFig.el, notes, title);

  function select(i, scroll = true) {
    if (T.selected === i && !scroll) return;
    T.selected = i;
    for (const el of inputsHost.querySelectorAll(".seg-card")) el.classList.toggle("selected", +el.dataset.segment === i);
    if (scroll) {
      const c = document.getElementById(`card-seg-${i}`);
      if (c) { c.scrollIntoView({ block: "nearest" }); const f = c.querySelector("input"); if (f) f.focus({ preventScroll: true }); }
    }
    drawSection();
    renderBig();
  }

  function renderBig() {
    const pv = T.previews[T.selected];
    if (S.inp && S.inp.mode === "sizing") {
      bigFig.body.replaceChildren(h("p.small.muted", "In sizing mode the segments are proposed by the app: they appear on the Review tab after Size."));
      return;
    }
    if (!pv) { bigFig.body.replaceChildren(h("p.small.muted", "…")); return; }
    bigFig.cap.firstChild.textContent = `Port of segment ${T.selected + 1}${pv.shape ? `: ${shapeOf(pv.shape).label}` : ""}`;
    bigFig.body.replaceChildren(h("div.xsec-big", crossSectionSvg(pv)),
      pv.error ? banner("error", `${pv.error.message}${pv.error.fix ? `. Fix: ${pv.error.fix}` : ""}`) : "",
      h("p.small.muted", "Grain in the propellant colour, port open, inhibited faces outlined; drawn from the engine's grain functions without solving."));
  }

  async function section() {
    if (!S.inp) return;
    const seq = ++T.sectionSeq;
    if (S.inp.mode === "sizing") { T.section = null; drawSection(); return; }
    let sec;
    try { sec = await api.post("/v1/solid/preview", { inputs: S.inp }); } catch (e) { sec = { parts: [], errors: [{ message: errText(e) }] }; }
    if (seq !== T.sectionSeq) return;
    T.section = sec;
    drawSection();
  }

  function drawSection() {
    const sec = T.section;
    if (!sec || !sec.parts || !sec.parts.length) {
      secFig.body.replaceChildren(h("p.small.muted", S.inp && S.inp.mode === "sizing"
        ? "Sizing mode: the section of the proposed motor is drawn on the Drawings tab after Size." : "Add a segment to see the section."));
      return;
    }
    const v = sectionSvg(sec, { onPick: (part) => { if (part.kind === "segment") select(part.index); else if (part.kind === "nozzle") document.getElementById("in-solid-nozzle-throat_diameter_m")?.focus(); }, selected: T.selected });
    const errs = (sec.errors || []).map((e) => banner("error", `Segment ${e.segment === undefined ? "?" : e.segment + 1}: ${e.message}${e.fix ? `. Fix: ${e.fix}` : ""}`));
    secFig.body.replaceChildren(v.el, ...errs);
  }

  function renderBanner() {
    bannerHost.replaceChildren();
    const s = pageState(ctx.p.modules);
    if (s === "stale") bannerHost.append(banner("warning", "The inputs changed since the last run: the Review, Burnback and Drawings tabs show the old result, dimmed, until you simulate again."));
    if (!S.hasModule) bannerHost.append(banner("info", "These are example values, not yet in the project. Edit them or press Simulate to add the motor to the project."));
  }

  function renderTitle() {
    const st = project.status;
    const s = pageState(ctx.p.modules);
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Solid motor: definition"],
      ["State", STATE_TEXT[s] || "not started"], ["Units", prefs.unit_system], ["Revision", st ? `r${st.revision}${st.dirty ? ", unsaved" : ""}` : "—"],
      ["Segments", S.inp && S.inp.mode !== "sizing" ? String((S.inp.segments || []).length) : "proposed by sizing"]]).firstChild);
    notes.replaceChildren(h("p.small.muted", "Units in the file are SI. Every dimension is a project input; the drawing is to scale and redrawn as you type."));
  }

  // ------------------------------------------------------------------ tab protocol
  const tab = {
    dirty: true,
    renderInputs,
    onInputs,
    load: async () => { renderBanner(); renderTitle(); },
    onShow: () => { renderBanner(); renderTitle(); if (!inputsHost.children.length) renderInputs(); },
    problem() {
      if (!S.inp) return "The page is loading";
      if (S.inp.mode === "sizing") return S.inp.sizing ? null : "Enter the sizing targets";
      if (!(S.inp.segments || []).length) return "Add a segment";
      if (!S.inp.nozzle) return "Enter the nozzle";
      const bad = T.previews.findIndex((pv, i) => i < S.inp.segments.length && pv && pv.error);
      if (bad >= 0) return `Segment ${bad + 1}: ${T.previews[bad].error.message}`;
      const law = S.defs.burn_rates.find((l) => l.id === ((S.inp.propellant.burn_rate || {}).library_id));
      if (law && !law.available) return `Burn-rate record unavailable: ${law.reason}`;
      if (!(S.inp.propellant.burn_rate || {}).library_id && !(S.inp.propellant.burn_rate || {}).ranges) return "Choose a burn-rate record";
      return null;
    },
    select,
    get previews() { return T.previews; },
    get section() { return T.section; },
  };
  void id; void setLastAction;
  return tab;
}
