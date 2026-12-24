// Aerodynamics page, the T22 parts (UI_SPEC 5.10; UX-AE2, AER-04, AER-09, AER-10, AER-11, AER-13):
//   importCard   read a RASAero II or CSV table (Cd, CN_alpha, CP against Mach); a bad file is refused with its line and column
//   High angle   CN and CP against the angle of attack (body lift after Jorgensen), beside the linear method
//   Roll and wind  roll rate from a fin misalignment, with the pitch frequency it must not meet, and the weathercocking angle
//   addonTable   the add-on parts' drag with what each coefficient is valid for
// Every number comes from /v1/aero/*: the page computes nothing.
import { h, icon, debounce } from "../dom.js";
import { setLastAction } from "../shell.js";
import { emptyState } from "../components/feedback.js";
import { numberInput } from "../components/inputs.js";
import { kpi } from "../components/kpi.js";
import { closePlots, plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { refresh } from "../project.js";
import { sig, errText, figure } from "./structures_common.js";

const MAX_FILE = 4e6;
const DEG = 180 / Math.PI;

async function toBase64(file) {
  const b = new Uint8Array(await file.arrayBuffer());
  let s = "";
  for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768));
  return btoa(s);
}

/** AER-04: the import box of the sources card. onState(state) is called with the page's new state. */
export function importBox(onState) {
  const msg = h("div", { id: "aero-import-msg", "aria-live": "polite" });
  const file = h("input", { type: "file", id: "aero-import-file", accept: ".csv,.txt,.tsv,.dat,text/csv,text/plain", hidden: true });
  const info = h("div", { id: "aero-import-info" });
  const pickBtn = h("button.btn", { type: "button", id: "aero-import", onclick: () => file.click() }, icon("folder-open"), "Import a table…");
  const el = h("div.aero-import", info, h("div.btn-row", pickBtn), file, msg,
    h("p.muted.small", "RASAero II export or any CSV with a Mach column and Cd, CN_alpha (1/rad) or CP. Importing alone changes no number: choose the table above to fly with it."));
  async function take(f) {
    msg.replaceChildren();
    if (!f) return;
    if (f.size > MAX_FILE) { msg.append(banner("error", "The file is larger than 4 MB: keep the Mach, Cd, CN_alpha and CP columns only.")); return; }
    try {
      const st = await api.post("/v1/aero/import", { name: f.name, base64: await toBase64(f) });
      onState(st);
      await refresh();
      setLastAction(`Imported ${st.imported.name}: ${st.imported.rows} Mach numbers`);
    } catch (e) { msg.replaceChildren(h("div", { dataset: { code: (e.info || {}).code || "" } }, banner("error", `Not imported. ${errText(e)}`))); }
  }
  file.addEventListener("change", () => { const f = file.files[0]; file.value = ""; take(f); });
  function render(st) {
    const t = st.imported;
    if (!t) { info.replaceChildren(); return; }
    const has = [t.cd ? "Cd" : null, t.cd_power_on ? "Cd with the motor burning" : null, t.cna ? "CN_alpha" : null, t.cp_x_m ? "CP" : null].filter(Boolean).join(", ");
    info.replaceChildren(h("p", { id: "aero-import-name" }, h("strong", t.name), ` ${t.rows} Mach numbers from ${sig(t.mach[0])} to ${sig(t.mach[t.mach.length - 1])}: ${has}.`),
      ...(t.notes || []).map((n) => h("p.muted.small", n)),
      h("button.btn.small", { type: "button", id: "aero-import-clear", onclick: async () => {
        try { onState(await api.post("/v1/aero/import/clear", {})); await refresh(); setLastAction("Imported table removed"); } catch (e) { toastError("The table was not removed", e.info || { message: e.message }); }
      } }, icon("trash"), "Remove"));
  }
  return { el, render, take };
}

/** The add-on parts' rows of the component table (AER-13), null without one. */
export function addonTable(rows) {
  const add = rows.filter((r) => r.type === "add_on");
  if (!add.length) return null;
  return h("div", { id: "aero-addons" }, h("h4", "Add-on parts (AER-13)"), dataTable({ id: "aero-addon-table", label: "Drag of the add-on parts", height: 150, filename: "aero_addons.csv",
    columns: [{ key: "name", label: "Part", width: 170 }, { key: "cd", label: "CD", numeric: true, sig: 3 }, { key: "badge", label: "Badge", width: 130 }, { key: "note", label: "What the coefficient is valid for", width: 640 }], rows: add }));
}

export function extensionSheets({ sheets, page }) {
  const X = { alpha_max: 30, angle_deg: 0.5, high: null, roll: null, seqH: 0, seqR: 0 };
  const cred = (r, id, title, ref) => ({ badge: r.badge, method_id: id, method_title: title, reference: ref });

  // ------------------------------------------------------------------ High angle (AER-09)
  const hi = { ctl: h("div.aero-sweep-controls", { id: "aero-high-controls" }), kpis: h("div.kpi-row"), cp: figure("Centre of pressure against angle of attack (AER-09)"), cn: figure("Normal force against angle of attack (AER-09)"), note: h("div") };
  const maxIn = h("input.num-field", { id: "aero-high-max", type: "text", value: "30", "aria-label": "Largest angle of attack (deg)" });
  maxIn.addEventListener("change", () => { const v = parseFloat(maxIn.value); if (Number.isFinite(v) && v >= 1 && v <= 60) { X.alpha_max = v; loadHigh(); } else maxIn.value = String(X.alpha_max); });
  hi.ctl.append(h("label.inline-field", "Up to (deg)", maxIn), h("p.muted.small", { id: "aero-high-mach" }));

  async function loadHigh() {
    const seq = ++X.seqH;
    let r;
    try { r = await api.post("/v1/aero/high-alpha", { configuration: page.configuration, mach: page.cond.mach, alpha_max_deg: X.alpha_max, step_deg: X.alpha_max > 30 ? 2 : 1 }); }
    catch (e) { if (seq === X.seqH) sheets["High angle"].replaceChildren(banner("error", `The high-angle estimate failed: ${errText(e)}`)); return; }
    if (seq !== X.seqH) return;
    X.high = r;
    sheets["High angle"].replaceChildren(hi.ctl, hi.kpis, hi.cp.el, hi.cn.el, hi.note);
    hi.ctl.querySelector("#aero-high-mach").textContent = `At Mach ${sig(r.mach)} (the page's Mach slider).`;
    const n = r.alpha_deg.length - 1;
    const c = cred(r, "aero.high_alpha", "Body lift at high angle of attack", r.method);
    const ctx = { mach: r.mach, alpha_deg: r.alpha_deg[n], cp_linear_m: r.cp_linear_m, cna_linear: r.cna_linear, eta: r.eta, cp_x_m: r.cp_x_m[n], cn: r.cn[n] };
    hi.kpis.replaceChildren(kpi({ label: `CP from the nose tip at ${sig(r.alpha_deg[n])} deg`, value: r.cp_x_m[n], kind: "length", credibility: c, id: "aero-kpi-cp-high", calcContext: ctx }),
      kpi({ label: "CP at small angles", value: r.cp_linear_m, kind: "length", credibility: c, id: "aero-kpi-cp-small", calcContext: ctx }),
      kpi({ label: `CN at ${sig(r.alpha_deg[n])} deg`, value: r.cn[n], kind: "ratio", credibility: c, id: "aero-kpi-cn-high", calcContext: ctx }));
    const x = { label: "Angle of attack", unit: "deg", values: r.alpha_deg };
    closePlots(hi.cp.body); closePlots(hi.cn.body);
    hi.cp.body.replaceChildren(plot({ id: "aero-cp-alpha", title: `Centre of pressure at Mach ${sig(r.mach)}`, x, y: { label: "CP from the nose tip", unit: "m" }, height: 300, filename: "aero_cp_alpha.csv",
      series: [{ label: "With nonlinear body lift", values: r.cp_x_m, role: "current" }, { label: "Linear method (small angles)", values: r.alpha_deg.map(() => r.cp_linear_m), role: "baseline" }] }));
    hi.cn.body.replaceChildren(plot({ id: "aero-cn-alpha", title: `Normal-force coefficient at Mach ${sig(r.mach)}`, x, y: { label: "CN", unit: "" }, height: 280, filename: "aero_cn_alpha.csv",
      series: [{ label: "Whole rocket", values: r.cn, role: "current" }, { label: "Body alone", values: r.body.map((b) => b.cn) }, { label: "Fins", values: r.fins_cn }, { label: "Linear method", values: r.cn_linear, role: "baseline" }] }));
    hi.note.replaceChildren(...(r.warnings || []).map((w) => banner("warning", w.message)), h("p.muted.small", `${r.method}. The flight itself uses the linear method with its own body-lift term; this plot shows how far the CP moves forward in a strong gust.`));
  }

  // ------------------------------------------------------------------ Roll and wind (AER-10, AER-11)
  const rw = { ctl: h("div.st-roll-controls"), kpis: h("div.kpi-row"), roll: figure("Roll rate from a fin misalignment (AER-10)"), wc: figure("Weathercocking against rail-exit speed (AER-11)") };
  const angleIn = numberInput({ label: "Fin misalignment", quantity: "angle", value: X.angle_deg / DEG, id: "aero-mis-angle", min: 0, max: 10 / DEG,
    tip: { definition: "The angle by which every fin is turned the same way: the worst case of a building tolerance. 0.5 deg is a careful home build." },
    onCommit: (v) => { X.angle_deg = v * DEG; loadRoll(); } });
  rw.ctl.append(angleIn);

  async function loadRoll() {
    const seq = ++X.seqR;
    let r;
    try { r = await api.post("/v1/aero/roll-wind", { configuration: page.configuration, angle_deg: X.angle_deg, altitude_m: page.cond.altitude_m }); }
    catch (e) { if (seq === X.seqR) sheets["Roll and wind"].replaceChildren(banner("error", `The estimate failed: ${errText(e)}`)); return; }
    if (seq !== X.seqR) return;
    X.roll = r;
    const m = r.misalignment, w = r.weathercock;
    sheets["Roll and wind"].replaceChildren(rw.ctl, rw.kpis, rw.roll.el, rw.wc.el);
    const last = m.rows[m.rows.length - 1];
    const c = cred(m, "aero.misalignment", "Roll from a fin misalignment", "Niskanen 2013, eqs. 3.62 to 3.71");
    const cw = cred(w, "aero.weathercock", "Weathercocking angle", "tan(angle) = wind / rail-exit speed");
    rw.kpis.replaceChildren(...[last ? kpi({ label: "Roll rate at the top speed plotted", value: last.roll_rate_rad_s, kind: "angular_rate", credibility: c, id: "aero-kpi-roll", calcContext: { angle_deg: m.angle_deg, speed_m_s: last.speed_m_s, mach: last.mach } }) : null,
      w.own ? kpi({ label: "Weathercocking angle of this flight", value: w.own.angle_deg / DEG, kind: "angle", credibility: cw, id: "aero-kpi-weathercock", stale: r.flight_status === "stale", calcContext: { ...w.own } }) : null].filter(Boolean));
    closePlots(rw.roll.body); closePlots(rw.wc.body);
    if (!m.rows.length) rw.roll.body.replaceChildren(emptyState({ iconName: "info", text: ((m.warnings || [])[0] || {}).message || "The rocket has no flat fins: a misalignment cannot roll it.", action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } }));
    else {
      const rate = (key) => m.rows.map((x) => x[key] * DEG);          // deg/s, the unit of the card above
      const series = [{ label: `Roll rate, ${sig(m.angle_deg)} deg on every fin`, values: rate("roll_rate_rad_s"), role: "current" }];
      if (m.rows[0].pitch_launch_rad_s !== undefined) series.push({ label: "Pitch frequency, at lift-off", values: rate("pitch_launch_rad_s") });
      if (m.rows[0].pitch_burnout_rad_s !== undefined) series.push({ label: "Pitch frequency, burnt out", values: rate("pitch_burnout_rad_s") });
      if (m.rows.some((x) => x.own_cant_rad_s)) series.push({ label: "Roll rate of the designed cant", values: rate("own_cant_rad_s"), role: "baseline" });
      rw.roll.body.replaceChildren(plot({ id: "aero-roll-plot", title: "Steady roll rate against airspeed", x: { label: "Airspeed", unit: "m/s", values: m.rows.map((x) => x.speed_m_s) }, y: { label: "Rate", unit: "deg/s" }, series, height: 320, filename: "aero_misalignment.csv",
        events: (m.resonance.crossings || []).map((x) => ({ x: x.speed_m_s, label: "roll meets pitch", tone: "warning" })) }),
      h("p", { id: "aero-roll-verdict" }, m.resonance.judged ? (m.resonance.crossings.length ? "The roll rate meets the pitch frequency: the rocket can cone there (roll-pitch resonance)." : "The roll rate stays away from the pitch frequency over the plotted speeds: no roll-pitch resonance.")
        : "Choose a motor to see whether the roll rate meets the pitch frequency."),
      ...(m.warnings || []).map((x) => banner("warning", x.message)), h("p.muted.small", m.assumption));
    }
    rw.wc.body.replaceChildren(plot({ id: "aero-weathercock", title: "How far the rocket turns into the wind as it leaves the rail", x: { label: "Rail-exit speed", unit: "m/s", values: w.speeds_m_s }, y: { label: "Angle", unit: "deg" },
      series: w.winds_m_s.map((wind) => ({ label: `Wind ${sig(wind)} m/s`, values: w.rows.filter((x) => x.wind_m_s === wind).map((x) => x.angle_deg) })), height: 300, filename: "aero_weathercock.csv",
      events: w.own ? [{ x: w.own.speed_m_s, label: `this rocket: ${sig(w.own.angle_deg)} deg in ${sig(w.own.wind_m_s)} m/s` }] : [] }),
    h("p.muted.small", { id: "aero-weathercock-own" }, w.own ? `This project's last flight leaves the rail at ${sig(w.own.speed_m_s)} m/s in a ${sig(w.own.wind_m_s)} m/s wind.` : "Fly the rocket once to see its own rail-exit speed here."), h("p.muted.small", w.assumption));
  }

  const update = debounce((tab) => { if (tab === "High angle") loadHigh(); else if (tab === "Roll and wind") loadRoll(); }, 60);
  return { state: X, update, loadHigh, loadRoll };
}
