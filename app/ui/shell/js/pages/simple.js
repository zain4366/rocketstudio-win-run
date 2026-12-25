// Simple flight wizard (T17; CERT-07, UX-S9; UI_SPEC 5.20, 5.21): one page from a kit or an .ork file to a printed flight card,
// for an L1/L2 flyer, in five steps: Rocket -> Stability -> Motor -> Parachute -> Flight card. No second copy of any calculation:
// every step calls the routes the Rocket Designer, Motor Library, Structures & Recovery, Flight and Flight Card pages call, and
// every number shown is that module's own result through the shared formatter (verify_T17 S1 compares them with the module pages).
// This file computes nothing (no Math beyond rounding a list length; verify_T17 S1 scans it).
import { h, icon, debounce } from "../dom.js";
import { pageFrame, setLastAction } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { project, refresh, onProject, setMode } from "../project.js";
import { num } from "../format.js";

const STEPS = [["rocket", "Rocket", "rocket"], ["stability", "Stability", "target"], ["motor", "Motor", "cylinder"], ["parachute", "Parachute", "umbrella"],
  ["flight_card", "Flight card", "clipboard-check"]];
const KIT = [  // the starter rocket's parts and the dimensions a kit's spec sheet gives (component type, field, label, quantity)
  ["body_tube", "outer_radius_m", "Body tube radius", "length"], ["body_tube", "length_m", "Body tube length", "length"],
  ["nose_cone", "length_m", "Nose cone length", "length"], ["trapezoid_fins", "fin_count", "Number of fins", "ratio"],
  ["trapezoid_fins", "root_chord_m", "Fin root chord", "length"], ["trapezoid_fins", "tip_chord_m", "Fin tip chord", "length"],
  ["trapezoid_fins", "span_m", "Fin span", "length"], ["trapezoid_fins", "sweep_m", "Fin sweep", "length"]];
const VERDICTS = { pass: "Pass", warn: "Warn", fail: "Fail", na: "n/a" };
const EVENTS = [["ejection", "Motor ejection charge"], ["apogee", "Apogee (altimeter)"], ["altitude", "Altitude during descent (altimeter)"]];
const note = (kind, text, id) => { const b = banner(kind, text); if (id) b.id = id; return b; };   // a banner with an id (e2e)
const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };

function walk(c, out = []) { out.push(c); for (const x of c.children || []) walk(x, out); return out; }
function sw(id, value, kind, opts) { const el = num(value, kind, opts || {}); el.id = id; return el; }

export function simplePage(id, p) {
  const stepNav = h("ol.sw-steps", { id: "sw-steps", "aria-label": "Steps" });
  const panel = h("div.sheet.sw-panel", { id: "sw-panel" });
  const frame = pageFrame(id, { tabs: [], inputs: h("div.inputs-stack", card({ title: "Steps", collapsible: false, body: [stepNav, h("p.small.muted",
    "Kit or .ork, stability, motor, parachute, flight card. Every number comes from the same modules as the full pages.")] })), results: panel });
  const S = { st: null, step: "rocket", design: null, motors: null, cert: null, busy: false, timing: { started: null } };

  function stepState(k) { return S.st && S.st[k] ? (S.st[k].done ? "done" : S.st.next === k ? "next" : "open") : "open"; }

  function renderNav() {
    put(stepNav, ...STEPS.map(([k, label, ic], i) => h("li", h(`button.sw-step.${stepState(k)}`, { type: "button", id: `sw-step-${k}`, "aria-current": S.step === k ? "step" : null,
      dataset: { state: stepState(k) }, onclick: () => go(k) }, h("span.sw-n", String(i + 1)), icon(ic), h("span", label), stepState(k) === "done" ? icon("check") : null))));
  }

  function go(k) { S.step = k; renderNav(); renderStep(); }

  async function cmd(command, what) {
    try { await api.post("/v1/design/edit", { command }); await refresh(); setLastAction(what); } catch (e) { toastError("Not changed", e); }
  }

  function nextBtn(k) {
    const i = STEPS.findIndex(([x]) => x === k);
    return i < STEPS.length - 1 ? h("button.btn.primary", { type: "button", id: `sw-next-${k}`, onclick: () => go(STEPS[i + 1][0]) }, "Next: ", STEPS[i + 1][1], icon("arrow-right")) : null;
  }

  // ---------------------------------------------------------------- step 1: rocket (kit or .ork)
  async function rocketStep() {
    const st = S.st.rocket;
    const kitBtn = h("button.nw-card", { type: "button", id: "sw-kit", onclick: () => startKit() }, icon("rocket"), h("span.nw-title", "Start from my kit"),
      h("span.nw-text", "A 3-fin sport rocket you size to your kit's spec sheet: tube, nose and fins."));
    const file = h("input", { type: "file", id: "sw-ork-file", accept: ".ork", "aria-label": "OpenRocket .ork file", hidden: true });
    file.addEventListener("change", () => file.files[0] && importOrk(file.files[0]));
    const orkBtn = h("button.nw-card", { type: "button", id: "sw-ork", onclick: () => file.click() }, icon("file"), h("span.nw-title", "Import an .ork file"),
      h("span.nw-text", "Parts, materials, overrides and motor configurations are read; motors found in your library are linked."));
    const out = [h("h2.sw-h", "1. Your rocket"), h("div.nw-grid.sw-choices", kitBtn, orkBtn, file)];
    if (st.done) {
      out.push(h("div.sw-summary", { id: "sw-rocket-summary" }, h("div", h("strong", st.name || "Rocket"), st.source === "ork" ? " (imported)" : " (kit)"),
        h("div", "Length ", sw("sw-length", st.length_m, "length"), ", diameter ", sw("sw-diameter", st.diameter_m, "length"))));
      if (st.source !== "ork") {
        const d = S.design;
        const comps = d ? walk(d.rocket) : [];
        const fields = KIT.map(([type, field, label, q]) => {
          const c = comps.find((x) => x.type === type);
          if (!c) return null;
          const int = field === "fin_count";
          return numberInput({ label, quantity: q, value: c[field], inline: true, id: `sw-kit-${field}`, units: int ? ["1"] : undefined, sig: int ? 1 : undefined,
            min: int ? 3 : 0.001, max: int ? 8 : 5, onCommit: (v) => cmd({ op: "set", ids: [c.id], path: field, value: v }, `${label} changed`) });
        }).filter(Boolean);
        out.push(card({ title: "Kit dimensions", collapsible: false, body: fields }));
      }
      out.push(h("div.btn-row", nextBtn("rocket")));
    }
    return out;
  }

  async function startKit() {
    try {
      if (!(project.status && project.status.modules && project.status.modules.design)) await api.post("/v1/project/new", { name: "My rocket" });
      await setMode("simple");
      await api.post("/v1/design/new", { kind: "starter" });
      S.step = "rocket";
      S.timing.started = S.timing.started || Date.now();
      await refresh();
      setLastAction("Kit rocket started");
      await load();
    } catch (e) { toastError("The rocket was not started", e); }
  }

  async function importOrk(f) {
    try {
      const buf = new Uint8Array(await f.arrayBuffer());
      let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      await setMode("simple");
      await api.post("/v1/design/import", { name: f.name, base64: btoa(bin) });
      S.step = "rocket";
      S.timing.started = S.timing.started || Date.now();
      await refresh();
      setLastAction(`Imported ${f.name}`);
      await load();
    } catch (e) { toastError("The file was not imported", e); }
  }

  // ---------------------------------------------------------------- step 2: stability
  function stabilityStep() {
    const s = S.st.stability;
    const g = s.guide || {};
    const word = s.status === "green" ? "inside the guideline" : s.margin_cal === null || s.margin_cal === undefined ? "not available" : "outside the guideline";
    return [h("h2.sw-h", "2. Stability"),
      h("div.kpi-row", h("div.kpi", h("div.kpi-label", "Stability margin"), h("div.kpi-value", sw("sw-margin", s.margin_cal, "stability"))),
        h("div.kpi", h("div.kpi-label", "CG from the nose"), h("div.kpi-value", sw("sw-cg", s.cg_x_m, "length"))),
        h("div.kpi", h("div.kpi-label", "CP from the nose"), h("div.kpi-value", sw("sw-cp", s.cp_x_m, "length")))),
      note(s.status === "green" ? "success" : "warning", [`The margin is ${word} (`, sw("sw-guide-min", g.min_cal, "stability"), " to ", sw("sw-guide-max", g.max_cal, "stability"),
        s.status === "green" ? ")." : "). Larger fins or nose weight raise it; a longer body helps too."], "sw-stab-banner"),
      s.note ? h("p.small.muted", s.note) : null,
      h("p.small.muted", "These are the Rocket Designer's live numbers; the guideline is in Settings > Safety checks."),
      h("div.btn-row", h("button.btn", { type: "button", onclick: () => { location.hash = "#/designer"; } }, icon("rocket"), "Open the Rocket Designer"), nextBtn("stability"))];
  }

  // ---------------------------------------------------------------- step 3: motor
  async function motorStep() {
    const m = S.st.motor;
    const cert = S.cert || (S.cert = await api.get("/v1/cert/state").catch(() => null));
    const lvl = cert && cert.selection ? cert.selection.level || "" : "";
    const org = cert && cert.selection ? cert.selection.org : null;
    const L = cert && org ? ((cert.organisations.find((o) => o.id === org) || {}).levels || []).find((x) => x.level === lvl) : null;
    const levelPick = segmented({ label: "Your certification flight", options: [["", "No level"], ["L1", "L1"], ["L2", "L2"], ["L3", "L3"]], value: lvl,
      onChange: async (v) => { try { S.cert = await api.post("/v1/cert/select", { org, level: v || null }); S.motors = null; renderStep(); } catch (e) { toastError("Not changed", e); } } });
    if (!S.motors || S.motors.level !== lvl) {
      const filters = { sort: "class", limit: 40 };
      if (L) { filters.class_min = L.min_class; filters.class_max = L.max_class; }
      try { S.motors = { level: lvl, list: (await api.post("/v1/motors/query", { filters })).records }; } catch (e) { S.motors = { level: lvl, list: [], error: errText(e) }; }
    }
    const mount = (m.mount_ids || [])[0];
    const rows = S.motors.list.map((r) => h("tr", { dataset: { key: r.key } }, h("td", r.designation), h("td", r.class_designation || r.class || ""), h("td.right", num(r.total_impulse_Ns, "impulse")),
      h("td.right", num(r.burn_time_s, "time")), h("td", h("button.btn.small", { type: "button", disabled: !mount || null, onclick: () => useMotor(mount, r.key, r.designation) }, "Use"))));
    return [h("h2.sw-h", "3. Motor"), h("div.field", h("span.field-label", "Certification flight (the motor list follows its classes)"), levelPick),
      cert && lvl ? h("p.small.muted", { id: "sw-cert-note" }, `${cert.guidance} ${L ? `${L.level}: classes ${L.min_class} to ${L.max_class}.` : ""}`) : null,
      m.done ? h("div.sw-summary", { id: "sw-motor-summary" }, "In the rocket: ", h("strong", { id: "sw-motor" }, m.designations.join(" + ")), ", total impulse ",
        sw("sw-it", (m.configuration || {}).total_impulse_Ns, "impulse"), ", lift-off mass ", sw("sw-mass", m.mass_kg, "mass"),
        cert && cert.check ? h("span", " · ", cert.check.why) : null) : h("p", "Choose a motor below."),
      !mount ? banner("warning", "The rocket has no motor mount: add one in the Rocket Designer.") : null,
      S.motors.error ? banner("error", S.motors.error) : null,
      h("div.sw-motor-table", h("table.data-table", { id: "sw-motors", "aria-label": "Motors" }, h("thead", h("tr", h("th", "Motor"), h("th", "Class"), h("th.right", "Total impulse"), h("th.right", "Burn time"), h("th", ""))), h("tbody", rows))),
      h("div.btn-row", h("button.btn", { type: "button", onclick: () => { location.hash = "#/motor-library"; } }, icon("library"), "Open the Motor Library"), m.done ? nextBtn("motor") : null)];
  }

  async function useMotor(mount, key, name) {
    try { await api.post("/v1/design/motor", { mount_id: mount, key }); await refresh(); setLastAction(`Motor: ${name}`); S.cert = null; await load(); } catch (e) { toastError("The motor was not put in", e); }
  }

  // ---------------------------------------------------------------- step 4: parachute
  function parachuteStep() {
    const r = S.st.parachute;
    const d = r.devices.reduce((a, b) => (a && (a.diameter_m || 0) >= (b.diameter_m || 0) ? a : b), null);         // the main parachute, not the drogue
    const out = [h("h2.sw-h", "4. Parachute")];
    if (!d) {
      out.push(banner("warning", "The rocket has no parachute: add one in the Rocket Designer."), h("div.btn-row", h("button.btn", { type: "button", onclick: () => { location.hash = "#/designer"; } }, "Open the Rocket Designer")));
      return out;
    }
    const dia = numberInput({ label: "Parachute diameter", quantity: "length", value: d.diameter_m, inline: true, id: "sw-chute-d", min: 0.05, max: 10,
      onCommit: (v) => cmd({ op: "set", ids: [d.id], path: "diameter_m", value: v }, "Parachute diameter changed").then(() => solveRecovery()) });
    const ev = h("select.unit-select", { id: "sw-chute-event", "aria-label": "Deploys at" }, EVENTS.map(([v, t]) => h("option", { value: v, selected: v === d.event || null }, t)));
    ev.addEventListener("change", async () => { try { await api.post("/v1/recovery/deploy", { id: d.id, event: ev.value, altitude_m: ev.value === "altitude" ? 150 : 0, delay_s: 0 }); await refresh(); await solveRecovery(); } catch (e) { toastError("Not changed", e); } });
    out.push(card({ title: d.name || "Parachute", collapsible: false, body: [dia, h("div.field", h("label.field-label", { for: "sw-chute-event" }, "Deploys at"), ev)] }),
      h("div.kpi-row", h("div.kpi", h("div.kpi-label", "Descent rate (main)"), h("div.kpi-value", sw("sw-descent", r.main_descent_m_s, "speed"))),
        h("div.kpi", h("div.kpi-label", "Check"), h("div.kpi-value.small", { id: "sw-descent-verdict" }, r.verdict ? VERDICTS[r.verdict] || r.verdict : r.status === "solved" ? "n/a" : "Solve first"))),
      r.why ? h("p.small.muted", r.why) : null,
      // the recovery's own warnings (a parachute left closed, a fast landing) where the flyer sets the parachute
      (r.warnings || []).length ? note("warning", r.warnings.map((w) => (/[.!?]$/.test(w) ? w : `${w}.`)).join(" "), "sw-chute-warnings") : null,
      h("div.btn-row", h("button.btn", { type: "button", id: "sw-solve-recovery", onclick: () => solveRecovery() }, icon("play"), r.status === "solved" ? "Solve again" : "Solve recovery"), r.done ? nextBtn("parachute") : null));
    return out;
  }

  async function solveRecovery() {
    try { const j = await jobs.start("project.solve", {}, "/v1/recovery/solve"); await j.done; await refresh(); setLastAction(`Recovery ${j.state}`); await load(); return j; } catch (e) { toastError("Recovery did not start", e); return null; }
  }

  // ---------------------------------------------------------------- step 5: flight and card
  function cardStep() {
    const f = S.st.flight_card;
    const inp = (key, label) => {
      const fld = (f.fields || []).find((x) => x.id === key) || {};
      const i = h("input.text-field", { id: `sw-card-${key}`, type: "text", value: fld.status === "ok" ? fld.text : "", "aria-label": label, maxlength: "120" });
      i.addEventListener("change", async () => { try { await api.post("/v1/flycard/fields", { card: { [key === "launch_site" ? "site_name" : key]: i.value.trim() } }); await load(); } catch (e) { toastError("Not saved", e); } });
      return h("div.field", h("label.field-label", { for: `sw-card-${key}` }, label), i);
    };
    return [h("h2.sw-h", "5. Flight and flight card"),
      h("div.kpi-row", h("div.kpi", h("div.kpi-label", "Apogee"), h("div.kpi-value", sw("sw-apogee", f.apogee_agl_m, "apogee"))),
        h("div.kpi", h("div.kpi-label", "Flight"), h("div.kpi-value.small", { id: "sw-flight-status" }, f.flight_status || "not flown"))),
      h("div.btn-row", h("button.btn.primary", { type: "button", id: "sw-fly", onclick: () => fly() }, icon("play"), f.flight_status === "solved" ? "Fly again" : "Fly")),
      card({ title: "On the card", collapsible: false, body: [inp("flyer", "Flyer"), inp("launch_site", "Launch site")] }),
      f.missing.length ? note("info", `Still missing: ${f.missing.join(", ")}.`, "sw-missing") : note("success", "Every field of the card is filled.", "sw-complete"),
      f.stale.length ? banner("warning", `Stale on the card: ${f.stale.join(", ")}. Fly again.`) : null,
      h("div.btn-row", h("button.btn.primary", { type: "button", id: "sw-export", onclick: () => exportCard() }, icon("download"), "Export flight card PDF"),
        h("button.btn", { type: "button", onclick: () => { location.hash = "#/flight-card"; } }, icon("clipboard-check"), "Open the Flight Card")),
      h("p.small.muted", { id: "sw-export-note", "aria-live": "polite" }, S.exported ? `Saved ${S.exported.name} in the export folder.` : "")];
  }

  async function fly() {
    try { const j = await jobs.start("project.solve", {}, "/v1/flight/solve"); await j.done; await refresh(); setLastAction(`Flight ${j.state}`); await load(); return j; } catch (e) { toastError("The flight did not start", e); return null; }
  }

  async function exportCard() {
    try { S.exported = await api.post("/v1/reports/export", { kind: "flight_card" }); setLastAction(`Flight card exported: ${S.exported.name}`); toast("success", "Flight card exported", { message: S.exported.path }); renderStep(); return S.exported; } catch (e) { toastError("Not exported", e); return null; }
  }

  async function renderStep() {
    if (!S.st) return;
    const k = S.step;
    if (k !== "rocket" && !S.st.has_design) { put(panel, emptyState({ iconName: "rocket", text: "Start with your rocket (step 1).", action: "Go to step 1", onAction: () => go("rocket") })); return; }
    const parts = k === "rocket" ? await rocketStep() : k === "stability" ? stabilityStep() : k === "motor" ? await motorStep() : k === "parachute" ? parachuteStep() : cardStep();
    put(panel, ...parts);
  }

  async function load() {
    try {
      const [st, ds] = await Promise.all([api.get("/v1/simple/state"), api.get("/v1/design/state").catch(() => null)]);
      S.st = st;
      S.design = ds && ds.design;
      // another project (new, opened or imported while the wizard was further on): the wizard starts at its first unfinished
      // step. In the same project the flyer's own choice of step stands, even past a step that only warns (a margin under the
      // limit is the flyer's call; T17 laptop run 2: the .ork rocket at 0.85 cal sent every load back to Stability)
      const ps = project.status || {};
      const key = `${ps.name || ""}|${ps.path || ""}`;
      const order = st.steps || [];
      const newDoc = S.docKey !== undefined && (key !== S.docKey || (ps.revision || 0) < (S.docRev || 0));
      if ((S.docKey === undefined || newDoc) && st.next && order.indexOf(S.step) > order.indexOf(st.next)) S.step = st.next;
      S.docKey = key;
      S.docRev = ps.revision || 0;
      renderNav();
      await renderStep();
    } catch (e) { put(panel, banner("error", errText(e))); }
  }

  load();
  const reloadSoon = debounce(() => { if (!frame.el.hidden) load(); }, 300);
  onProject(() => reloadSoon());
  const pg = { el: frame.el, frame, state: S, go, load, startKit, importOrk, useMotor, solveRecovery, fly, exportCard, onVisible: (on) => { if (on) load(); } };
  window.__simple = pg;
  return pg;
}
