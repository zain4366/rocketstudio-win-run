// Test Data, Calibration tab (UX-TD3; TST-04, TST-05, TST-07): the design model and its fixed inputs (filled from the project's
// solid or hybrid motor, GET /v1/testdata/design; every one editable), the parameters to fit, then after Reduce: the model
// before (initial values) and after (fitted) against the test, the fitted parameters with standard errors and 95 % intervals (the
// form Monte Carlo reads, MC-06), "Apply to design" (POST /v1/testdata/apply: one undo step) and "Export as .eng/.rse" of the
// measured curve (POST /v1/testdata/export), trimmed and reduced by TST-09 (POST /v1/testdata/trim previews it: the stated trim rule,
// the point budget, the trimmed curve against the reduced one, impulse and peak kept, the CG curve the .rse carries).
import { h, icon } from "../dom.js";
import { setLastAction } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { plot } from "../components/plot.js";
import { emptyState } from "../components/feedback.js";
import { banner, toast, toastError } from "../components/toast.js";
import { dataTable } from "../components/table.js";
import { api } from "../api.js";
import { refresh } from "../project.js";
import { clone, figureFrame, seriesInUnit, exportButton } from "./sheet.js";

const MODELS = [["solid_bates", "Solid BATES grain"], ["hybrid_single_port", "Hybrid single port"]];
const FIXED = {
  solid_bates: [["segments", "Segments", "ratio"], ["outer_diameter_m", "Grain outer diameter", "length"], ["core_diameter_m", "Core diameter", "length"],
    ["segment_length_m", "Segment length", "length"], ["density_kg_m3", "Propellant density", "density"], ["throat_diameter_m", "Throat diameter", "length"],
    ["cstar_m_s", "Theoretical c*", "speed"], ["cf", "Theoretical Cf", "ratio"]],
  hybrid_single_port: [["port_diameter_m", "Port diameter", "length"], ["outer_diameter_m", "Grain outer diameter", "length"], ["length_m", "Grain length", "length"],
    ["fuel_density_kg_m3", "Fuel density", "density"], ["throat_diameter_m", "Throat diameter", "length"], ["cstar_m_s", "Theoretical c*", "speed"], ["cf", "Theoretical Cf", "ratio"],
    ["mdot_ox_kg_s", "Oxidizer flow (when no flow channel)", "mass_flow"]],
};
const PNAMES = { a: "a (rate coefficient)", n: "n (exponent)", eta_cstar: "c* efficiency", eta_cf: "Cf efficiency" };

export function calibrationTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Calibration;
  const C = { plots: [], setup: null };
  const bannerHost = h("div.sheet-banner");
  const setupHost = h("div.cal-setup", { id: "td-cal-setup" });
  const overlayFig = figureFrame("Model against the test: before and after calibration", null, "td-overlay");
  const paramFig = figureFrame("Fitted parameters with their uncertainty", null, "td-params");
  const outFig = figureFrame("Use the result", null, "td-use");
  const trimFig = figureFrame("Trim and reduce the measured curve", null, "td-trim");
  sheet.append(bannerHost, setupHost, overlayFig.el, paramFig.el, outFig.el, trimFig.el);

  function defaultsFor(model) {
    const d = S.view.design || {};
    const src = model === "solid_bates" ? d.solid : d.hybrid;
    return { record_id: S.view.active, model, fixed: clone((src && src.fixed) || {}), init: clone((src && src.init) || {}), free: ["a", "n", "eta_cstar", "eta_cf"], level: 0.95,
      fuel_mass: {}, target: model === "solid_bates" ? "solid" : "hybrid", note: src ? src.note : "the project has no such motor: enter every value" };
  }

  const recordName = (id) => { const r = (S.view.records || []).find((x) => x.id === id); return r ? r.name : id; };

  /** given: a set-up not stored yet (the other model's defaults, after the model selector); without it, the stored one. */
  function renderSetup(given = null) {
    const cur = S.view.calibration;
    const base = defaultsFor(cur ? cur.model : (S.view.design && S.view.design.hybrid ? "hybrid_single_port" : "solid_bates"));
    // a stored set-up holds only what was sent: the defaults fill the rest (free parameters, level, ...)
    const z = C.setup = given || Object.assign(base, clone(cur || {}));
    z.free = z.free || ["a", "n", "eta_cstar", "eta_cf"];
    z.fixed = z.fixed || {};
    z.init = z.init || {};
    z.record_id = z.record_id || S.view.active;
    for (const k of Object.keys(z.fixed)) if (z.fixed[k] === null || z.fixed[k] === undefined) delete z.fixed[k];
    const seg = segmented({ label: "Design model", options: MODELS, value: z.model, small: true, onChange: (v) => {
      renderSetup(cur && v === cur.model ? null : defaultsFor(v));
      const on = setupHost.querySelector("[role=radio][aria-checked=true]");          // the selector was drawn again: keep the focus on it
      if (on) on.focus();
    } });
    const fixed = FIXED[z.model].map(([key, label, q]) => numberInput({ label, quantity: q, value: z.fixed[key], inline: true, id: `in-td-fix-${key}`,
      tip: { definition: "Held fixed in the fit (from the design when it has one)", source: "test_data.calibration.fixed" },
      onCommit: (v) => { if (v === null || v === undefined) delete z.fixed[key]; else z.fixed[key] = v; } }));
    const frees = ["a", "n", "eta_cstar", "eta_cf"].map((p) => {
      const box = h("input", { type: "checkbox", id: `in-td-free-${p}`, checked: z.free.includes(p) });
      box.addEventListener("change", () => { z.free = ["a", "n", "eta_cstar", "eta_cf"].filter((q) => document.getElementById(`in-td-free-${q}`).checked); });
      return h("label.check", box, PNAMES[p]);
    });
    const fm = z.fuel_mass || (z.fuel_mass = {});
    const extra = z.model === "hybrid_single_port" ? [h("h4.sub", "Fuel weighed before and after (adds one residual)"),
      numberInput({ label: "Fuel burned", quantity: "mass", value: fm.kg, inline: true, id: "in-td-fuel-kg", onCommit: (v) => { fm.kg = v; } }),
      numberInput({ label: "Its standard uncertainty", quantity: "mass", value: fm.sigma_kg, inline: true, id: "in-td-fuel-sigma", onCommit: (v) => { fm.sigma_kg = v; } })] : [];
    const save = h("button.btn.primary", { type: "button", id: "td-cal-save" }, icon("check"), "Use this set-up");
    save.addEventListener("click", async () => {
      const body = { record_id: S.view.active, model: z.model, fixed: z.fixed, init: z.init || {}, free: z.free, level: z.level || 0.95, fuel_mass: fm.kg && fm.sigma_kg ? fm : {}, target: z.target };
      try { await api.post("/v1/testdata/calibration", { calibration: body }); await refresh(); setLastAction("Calibration set up: press Reduce and calibrate"); }
      catch (e) { toastError("The calibration set-up was not accepted", e); }
    });
    const off = h("button.btn.small.ghost", { type: "button", id: "td-cal-off", disabled: !cur }, "No calibration");
    off.addEventListener("click", async () => { try { await api.post("/v1/testdata/calibration", { calibration: null }); await refresh(); } catch (e) { toastError("Could not remove the calibration", e); } });
    setupHost.replaceChildren(card({ title: "Calibration set-up", id: "card-td-calibration", subtitle: "Fit burn rate, c* and nozzle efficiency", body: [
      h("p.small", { id: "td-cal-record" }, `Fits the selected record: ${recordName(S.view.active)}.${cur && cur.record_id !== S.view.active ? ` The stored set-up fits ${recordName(cur.record_id)}; "Use this set-up" changes it to this record.` : ""}`),
      h("div.field", h("span.field-label", "Model"), seg), h("p.small.muted", z.note || "Fixed inputs filled from the project's motor; change any of them."),
      ...fixed, h("div.field", h("span.field-label", "Fit"), h("div.check-row", frees)), ...extra,
      h("p.small.muted", "Weighted least squares on Pc and thrust inside the burn (the first and last 3 % left out); 95 % Student t intervals from the covariance s² (JᵀJ)⁻¹."),
      h("div.btn-row", save, off)] }));
  }

  function destroyPlots() { for (const p of C.plots) { try { p.destroy(); } catch (_) { /* gone */ } } C.plots = []; destroyTrim(); }
  function destroyTrim() { if (C.trimPlot) { try { C.trimPlot.destroy(); } catch (_) { /* gone */ } } C.trimPlot = null; }

  async function renderTrim() {
    destroyTrim();
    const r = ctx.active();
    if (!r || r.kind === "cold_flow") { trimFig.body.replaceChildren(emptyState({ iconName: "activity", text: "Trimming applies to a hot-fire record with a thrust channel." })); return; }
    const ex = clone(r.export || {});
    const on = ex.trim !== false;
    const set = async (key, v, label) => { if (v === null || v === undefined) delete ex[key]; else ex[key] = v; await ctx.changeRecord({ export: ex }, `${label} changed`); };
    const box = h("input", { type: "checkbox", id: "in-td-trim-on", checked: on });
    box.addEventListener("change", () => set("trim", box.checked ? undefined : false, "Trim and reduce"));
    const inputs = [
      numberInput({ label: "Trim threshold (fraction of the peak)", quantity: "ratio", value: ex.trim_fraction ?? 0.05, inline: true, id: "in-td-trim-fraction", min: 0.001, max: 0.5,
        tip: { definition: "Ignition and tail-off are cut where the thrust first rises through, and last falls through, this fraction of the peak (interpolated)", source: "our reduction of the thrust curve" },
        onCommit: (v) => set("trim_fraction", v, "Trim threshold") }),
      numberInput({ label: "Points in the motor file (at most)", quantity: "ratio", value: ex.max_points ?? 32, inline: true, id: "in-td-trim-points", min: 4, max: 1000,
        tip: { definition: "The reduced curve keeps the peak and the total impulse; 32 is the RASP convention", source: "our reduction of the thrust curve" },
        onCommit: (v) => set("max_points", v === null || v === undefined ? v : Math.round(v), "Point budget") }),
      ...[["dry_cg_m", "Dry CG from the forward end"], ["propellant_cg_start_m", "Propellant CG at ignition"], ["propellant_cg_end_m", "Propellant CG at burnout"]]
        .map(([key, label]) => numberInput({ label, quantity: "length", value: ex[key], inline: true, id: `in-td-trim-${key}`,
          tip: { definition: "For the .rse CG curve; half the motor length when not entered (the file says so)", source: "our reduction of the thrust curve" }, onCommit: (v) => set(key, v, label) })),
    ];
    const head = [h("label.check", box, "Trim and reduce the exported curve"), ...inputs];
    if (!on) { trimFig.body.replaceChildren(...head, h("p.small.muted", { id: "td-trim-off" }, "Off: the export writes the curve between the burn handles, reduced without keeping the impulse exactly.")); return; }
    let t;
    try { t = await api.post("/v1/testdata/trim", { record_id: r.id }); }
    catch (e) { trimFig.body.replaceChildren(...head, banner("warning", `No trim preview: ${(e && e.message) || e}`)); return; }
    // the reduced curve as a motor file draws it (straight lines between its points), on the trimmed curve's times (one x axis)
    const rx = t.reduced.t_s, ry = t.reduced.thrust_N;
    const lin = (x) => { let j = 1; while (j < rx.length - 1 && rx[j] < x) j++; const a = rx[j - 1], b = rx[j]; return x >= b ? (j === rx.length - 1 && x > b ? 0 : ry[j]) : ry[j - 1] + (ry[j] - ry[j - 1]) * (x - a) / (b - a); };
    const T1 = await seriesInUnit([t.trimmed.t_s], "time");
    const Y1 = await seriesInUnit([t.trimmed.thrust_N, t.trimmed.t_s.map(lin)], "thrust");
    C.trimPlot = plot({ title: "Trimmed curve and the reduced motor-file curve", id: "td-trim-plot", x: { label: "Time from the trim start", unit: T1.unit, values: T1.arrays[0] },
      y: { label: "Thrust", unit: Y1.unit }, height: 220, filename: "trimmed_and_reduced.csv",
      series: [{ label: `Trimmed (${t.points_trimmed} points)`, values: Y1.arrays[0], role: "current" },
        { label: `Reduced (${t.points_reduced} points)`, values: Y1.arrays[1], role: "baseline" }] });
    const pct = (x) => (Math.abs(x) < 1e-6 ? "< 0.0001 %" : `${(100 * x).toPrecision(2)} %`);
    const kpi = h("p.small", { id: "td-trim-kpis" }, `Cut ${t.cut_before} samples before the start and ${t.cut_after} after the end; ${t.points_in} → ${t.points_trimmed} → ${t.points_reduced} points (budget ${t.max_points}). `
      + `Total impulse ${Number(t.impulse_reduced_Ns).toPrecision(5)} N s vs ${Number(t.impulse_trimmed_Ns).toPrecision(5)} N s trimmed (${pct(t.impulse_rel)}); peak ${pct(t.peak_rel)} off.`);
    trimFig.body.replaceChildren(...head, C.trimPlot, kpi, h("p.small.muted", { id: "td-trim-rule" }, `Rule: ${t.rule}.`),
      h("p.small.muted", { id: "td-trim-cg" }, t.cg ? `CG curve: ${t.cg.cg_m.length} points; ${t.cg.cg_from}.` : "Enter the motor diameter, length and propellant mass above for the masses and the CG curve."));
  }

  async function renderResult() {
    destroyPlots();
    const v = S.view.values;
    const cal = v && v.calibration;
    if (!cal) {
      overlayFig.body.replaceChildren(emptyState({ iconName: "activity", text: S.view.calibration ? "Press Reduce and calibrate to fit the model." : "Set up the calibration above, then press Reduce and calibrate." }));
      paramFig.body.replaceChildren(); renderUse(null);
      return;
    }
    const o = cal.overlay;
    const T = await seriesInUnit([o.t_s], "time");
    for (const [ch, kind, label] of [["pc", "pressure", "Chamber pressure"], ["thrust", "thrust", "Thrust"]]) {
      if (!o[ch]) continue;
      const Y = await seriesInUnit([o[ch].test, o[ch].before, o[ch].after], kind);
      C.plots.push(plot({ title: `${label}: test, model before and after`, id: `td-overlay-${ch}`, x: { label: "Time", unit: T.unit, values: T.arrays[0] }, y: { label, unit: Y.unit },
        height: 220, syncKey: "td-overlay", filename: `calibration_${ch}.csv`,
        series: [{ label: "Test (processed)", values: Y.arrays[0], role: "current" }, { label: "Model before (initial values)", values: Y.arrays[1], role: "baseline" }, { label: "Model after (fitted)", values: Y.arrays[2] }] }));
    }
    overlayFig.body.replaceChildren(...C.plots, h("p.small.muted", `${cal.label}. ${cal.points} residuals, ${cal.dof} degrees of freedom, reduced chi-square ${Number(cal.reduced_chi2).toPrecision(3)}; ${cal.converged ? "converged" : `not converged: ${cal.message}`}.`));
    const rows = cal.parameters.map((p) => ({ parameter: PNAMES[p.id] || p.id, value: p.value, std_error: p.std_error, ci_low: p.ci_low, ci_high: p.ci_high, rel: 100 * (p.ci_high - p.value) / Math.abs(p.value),
      unit: p.unit, initial: p.initial }));
    paramFig.body.replaceChildren(dataTable({ id: "td-param-table", label: "Fitted parameters: value, standard error and 95 % interval", height: 200, filename: "calibrated_parameters.csv",
      columns: [{ key: "parameter", label: "Parameter", width: 155 }, { key: "value", label: "Value", numeric: true, sig: 5, width: 105 }, { key: "std_error", label: "Standard error", numeric: true, sig: 3, width: 130 },
        { key: "ci_low", label: `${Math.round(100 * cal.level)} % low`, numeric: true, sig: 5, width: 104 }, { key: "ci_high", label: `${Math.round(100 * cal.level)} % high`, numeric: true, sig: 5, width: 108 },
        { key: "rel", label: "Half-width", unit: "%", numeric: true, sig: 3, width: 135 }, { key: "initial", label: "Initial", numeric: true, sig: 4, width: 95 }, { key: "unit", label: "Unit", width: 170 }], rows }),
    h("p.small.muted", { id: "td-mc06-note" }, `${rows.some((q) => q.parameter === PNAMES.a) ? `a in ${rows.find((q) => q.parameter === PNAMES.a).unit}; the others have no unit. ` : ""}Stored with the result as value, standard error and interval for Monte Carlo. Held fixed: ${Object.entries(cal.held || {}).map(([k, x]) => `${k} ${Number(x).toPrecision(4)}`).join(", ") || "none"}.`));
    renderUse(cal);
  }

  function renderUse(cal) {
    const r = ctx.active();
    const ex = clone((r && r.export) || {});
    const stale = S.view.status !== "solved";
    const apply = h("button.btn.primary", { type: "button", id: "td-apply", disabled: !cal || stale }, icon("check"), "Apply to design");
    apply.addEventListener("click", async () => {
      apply.disabled = true;
      try {
        const out = await api.post("/v1/testdata/apply", {});
        await refresh();
        setLastAction(`Calibration applied to the ${out.target} motor (one undo step)`);
        toast("success", "Applied to the design", { message: `${out.changed.join(", ")}${out.skipped.length ? `; skipped: ${out.skipped.join("; ")}` : ""}. Undo takes it back.` });
      } catch (e) { toastError("Could not apply the calibration", e); } finally { apply.disabled = !cal || stale; }
    });
    const hw = [["outer_diameter_m", "Motor diameter", "length"], ["length_m", "Motor length", "length"], ["propellant_mass_kg", "Propellant mass", "mass"], ["dry_mass_kg", "Dry mass", "mass"]]
      .map(([key, label, q]) => numberInput({ label, quantity: q, value: ex[key], inline: true, id: `in-td-ex-${key}`,
        onCommit: async (v) => { if (v === null || v === undefined) delete ex[key]; else ex[key] = v; await ctx.changeRecord({ export: ex }, `${label} changed`); } }));
    const why = stale ? "Reduce first (the result is stale or missing)" : (!ex.outer_diameter_m || !ex.length_m) ? "Enter the motor diameter and length" : null;
    outFig.body.replaceChildren(h("div.btn-row", apply), h("p.small.muted", "Writes the fitted efficiencies and the rate law (a custom law with its source and the test's flux span, or burn-rate a and n) into the motor; one undo step."),
      h("h4.sub", "Export the measured curve"), ...hw,
      h("div.export-row", exportButton({ label: "Measured curve (.eng)", route: "/v1/testdata/export", kind: "eng", id: "td-export-eng", why }),
        exportButton({ label: "Measured curve (.rse)", route: "/v1/testdata/export", kind: "rse", id: "td-export-rse", why })),
      h("p.small.muted", "The reduced thrust over the burn, trimmed and reduced as set below, written with the comment 'measured thrust curve' and, in the .rse, the CG curve; the Flight page and other simulators read it."));
    renderTrim();
  }

  return {
    dirty: true,
    async load() {
      bannerHost.replaceChildren();
      if (!ctx.active()) { setupHost.replaceChildren(emptyState({ iconName: "activity", text: "Import a test record first.", action: "Open Import", onAction: () => ctx.go("Import") })); overlayFig.body.replaceChildren(); paramFig.body.replaceChildren(); outFig.body.replaceChildren(); return; }
      if (S.view.status === "stale") bannerHost.append(banner("warning", "The record or the set-up changed since the last calibration: press Reduce and calibrate again."));
      renderSetup();
      await renderResult();
    },
    onShow() {},
    onHide() {},
    get setup() { return C.setup; },
  };
}
