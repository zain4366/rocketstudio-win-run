// Test Data, Erosion tab (T21; TST-08, SOL-12; V-SOL-12): the throat erosion coefficient fitted from a static fire. Set-up: the
// hot-fire record (its chamber-pressure trace over the burn window: the Results tab's handles), the throat diameter measured before
// and after the firing and their measurement uncertainty, the transducer's calibration uncertainty; after Reduce: the coefficient
// with its standard error and 95 % interval (stored as a TST-07 record, read by Monte Carlo, MC-06), Show calculation, the
// credibility popover, and "Apply to motor" (POST /v1/testdata/apply-erosion: the solid motor's throat erosion, ONE undo step).
import { h, icon } from "../dom.js";
import { setLastAction } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { kpi } from "../components/kpi.js";
import { banner, toast, toastError } from "../components/toast.js";
import { dataTable } from "../components/table.js";
import { api } from "../api.js";
import { refresh } from "../project.js";
import { clone, figureFrame } from "./sheet.js";

const CRED = { badge: "ESTIMATE", method_id: "testdata.erosion.pressure", validation_case: "V-SOL-12",
  reference: "openMotor's pressure-linked erosion inverted (V-SOL-12); recovered from synthetic static fires within its 95 % interval",
  verification: ["the app's own check on synthetic static fires"], input_sources: { record: "imported test data", "throat diameters": "user input" } };

export function erosionTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Erosion;
  const bannerHost = h("div.sheet-banner");
  const setupHost = h("div", { id: "td-ero-setup" });
  const resFig = figureFrame("Throat erosion coefficient", null, "td-ero-result");
  const useFig = figureFrame("Use the result", null, "td-ero-use");
  sheet.append(bannerHost, setupHost, resFig.el, useFig.el);
  const E = { z: null };

  function renderSetup() {
    const cur = S.view.erosion || {};
    const z = E.z = Object.assign({ record_id: S.view.active, level: 0.95, pressure_cal_rel: 0 }, clone(cur));
    const hot = (S.view.records || []).filter((r) => r.kind !== "cold_flow");
    if (!hot.some((r) => r.id === z.record_id)) z.record_id = hot.length ? hot[0].id : null;
    const sel = h("select.text-field", { id: "in-td-ero-record", "aria-label": "Hot-fire record" }, hot.map((r) => h("option", { value: r.id }, r.name)));
    sel.value = z.record_id || "";
    sel.addEventListener("change", () => { z.record_id = sel.value; });
    const n = (label, key, q, extra = {}) => numberInput({ label, quantity: q, value: z[key], inline: true, id: `in-td-ero-${key}`, min: extra.min, max: extra.max,
      tip: { definition: extra.tip || `test_data.erosion.${key} (SI)`, source: "project file" }, onCommit: (v) => { z[key] = v; } });
    const save = h("button.btn.primary", { type: "button", id: "td-ero-save" }, icon("check"), "Use this set-up");
    save.addEventListener("click", async () => {
      if (!z.record_id || !z.throat_pre_m || !z.throat_post_m || !z.diameter_sd_m) { toast("error", "Enter the record, both throat diameters and their uncertainty"); return; }
      const body = { record_id: z.record_id, throat_pre_m: z.throat_pre_m, throat_post_m: z.throat_post_m, diameter_sd_m: z.diameter_sd_m,
        pressure_cal_rel: z.pressure_cal_rel || 0, level: z.level || 0.95 };
      try { await api.post("/v1/testdata/erosion", { erosion: body }); await refresh(); setLastAction("Erosion fit set up: press Reduce"); }
      catch (e) { toastError("The erosion set-up was not accepted", e); }
    });
    const off = h("button.btn.small.ghost", { type: "button", id: "td-ero-off", disabled: !S.view.erosion }, "No erosion fit");
    off.addEventListener("click", async () => { try { await api.post("/v1/testdata/erosion", { erosion: null }); await refresh(); } catch (e) { toastError("Could not remove the erosion fit", e); } });
    setupHost.replaceChildren(card({ title: "Erosion fit set-up", id: "card-td-erosion", subtitle: "From two or more firings", body: [
      h("div.field", h("label.field-label", { for: "in-td-ero-record" }, "Hot-fire record (chamber pressure)"), sel),
      h("div.td-erosion-grid",
        n("Throat before the firing", "throat_pre_m", "length", { min: 1e-4, max: 1, tip: "Measured before the firing (pin gauges or a bore micrometer)" }),
        n("Throat after the firing", "throat_post_m", "length", { min: 1e-4, max: 1, tip: "Measured after the firing, at the narrowest section" }),
        n("Diameter measurement uncertainty (1 σ)", "diameter_sd_m", "length", { min: 1e-7, max: 0.01, tip: "One standard uncertainty of each diameter (e.g. the pin-gauge step / √12, or the micrometer's)" }),
        n("Transducer calibration uncertainty (1 σ, fraction)", "pressure_cal_rel", "ratio", { min: 0, max: 0.5, tip: "Relative standard uncertainty of the pressure transducer's calibration (0: not counted)" })),
      h("p.small.muted", "c_e = (D_after − D_before) / (2 ∫Pc dt) over the burn window (the Results tab's handles): openMotor's pressure-linked model inverted. "
        + "Uncertainty from both diameters, the record's noise and the calibration (GUM); 95 % normal interval."),
      h("div.btn-row", save, off)] }));
  }

  function renderResult() {
    const er = S.view.values && S.view.values.erosion;
    if (!er) {
      resFig.body.replaceChildren(emptyState({ iconName: "activity", text: S.view.erosion ? "Press Reduce to fit the erosion coefficient." : "Set up the erosion fit above, then press Reduce." }));
      renderUse(null);
      return;
    }
    const rec = er.parameters[0];
    const calc = { title: "Throat erosion coefficient", formula: "c_e = \\frac{D_{after} - D_{before}}{2 \\int P_c\\,dt}",
      inputs: [{ symbol: "D_{before}", name: "throat before", value: er.throat_pre_m, kind: "length" }, { symbol: "D_{after}", name: "throat after", value: er.throat_post_m, kind: "length" },
        { symbol: "\\int P_c dt", name: `integral over ${er.window_s[0].toFixed(3)}-${er.window_s[1].toFixed(3)} s (Pa s)`, value: er.integral_Pa_s, kind: "ratio" }],
      steps: [{ symbol: "u(c_e)", name: "standard uncertainty (m/(s Pa))", value: rec.std_error, kind: "ratio" }],
      result: { name: "c_e (m/(s Pa))", value: rec.value, kind: "ratio" }, note: `${er.calculation.substituted}. ${er.calculation.uncertainty}.`, references: ["V-SOL-12: openMotor motorlib/motor.py (erosion model)", "least squares over the firings, with their scatter"] };
    const k = kpi({ label: "Erosion coefficient c_e (m/(s·Pa))", value: rec.value, kind: "ratio", id: "td-ero-kpi", calc, credibility: CRED, stale: S.view.status === "stale" });
    const k2 = kpi({ label: "Throat growth", value: er.growth_m, kind: "length", id: "td-ero-growth" });
    const rows = [{ q: "c_e", value: rec.value, se: rec.std_error, lo: rec.ci_low, hi: rec.ci_high, unit: rec.unit }];
    resFig.body.replaceChildren(h("div.kpi-row", k, k2),
      dataTable({ id: "td-ero-table", label: "Fitted erosion coefficient: value, standard error and interval", height: 110, filename: "erosion_coefficient.csv",
        columns: [{ key: "q", label: "Parameter", width: 120 }, { key: "value", label: "Value", numeric: true, sig: 5 }, { key: "se", label: "Standard error", numeric: true, sig: 3 },
          { key: "lo", label: `${Math.round(100 * rec.level)} % low`, numeric: true, sig: 5 }, { key: "hi", label: `${Math.round(100 * rec.level)} % high`, numeric: true, sig: 5 }, { key: "unit", label: "Unit", width: 90 }], rows }),
      h("p.small.muted", { id: "td-ero-note" }, `Over ${er.samples} samples (${er.burn_s.toFixed(3)} s); mean recession ${er.mean_recession_m_s === null ? "—" : (er.mean_recession_m_s * 1e3).toPrecision(3)} mm/s. Stored as a calibration record for Monte Carlo.`),
      ...(er.notes || []).map((t) => banner("warning", t)));
    renderUse(er);
  }

  function renderUse(er) {
    const stale = S.view.status !== "solved";
    const apply = h("button.btn.primary", { type: "button", id: "td-ero-apply", disabled: !er || stale || !(er.value > 0) }, icon("check"), "Apply to motor");
    apply.addEventListener("click", async () => {
      apply.disabled = true;
      try {
        const out = await api.post("/v1/testdata/apply-erosion", {});
        await refresh();
        setLastAction(`Throat erosion applied to the solid motor (one undo step): ${out.rate.toPrecision(4)} m/(s·Pa)`);
        toast("success", "Applied to the motor", { message: "The solid motor's throat now erodes with the fitted coefficient. Undo takes it back." });
      } catch (e) { toastError("Could not apply the erosion", e); } finally { apply.disabled = !er || stale || !(er.value > 0); }
    });
    useFig.body.replaceChildren(h("div.btn-row", apply), h("p.small.muted", "Writes the coefficient into the Solid Motor's nozzle (pressure-linked throat erosion) with its source; one undo step."));
  }

  return {
    dirty: true,
    async load() {
      bannerHost.replaceChildren();
      if (!ctx.active()) { setupHost.replaceChildren(emptyState({ iconName: "activity", text: "Import a hot-fire record with chamber pressure first.", action: "Open Import", onAction: () => ctx.go("Import") }));
        resFig.body.replaceChildren(); useFig.body.replaceChildren(); return; }
      if (S.view.status === "stale") bannerHost.append(banner("warning", "The record or the set-up changed since the last fit: press Reduce again."));
      renderSetup();
      renderResult();
    },
    onShow() {}, onHide() {},
    get setup() { return E.z; },
  };
}
