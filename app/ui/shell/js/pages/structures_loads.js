// Structures & Recovery page, the T22 tabs (UI_SPEC 5.11; UX-SR1, UX-SR2; STR-01, STR-02, STR-10, AER-12):
//   Loads       the rocket's outline above the shear, bending-moment and axial-force diagrams on the same x axis; a picker for the
//               instant (the worst one first); stress and margin of every part and fin root; joints; buckling
//   Fin flutter flutter speed and flight speed against altitude for every fin set, the margin shaded, with its verdict
//   Heating     recovery and total temperature along the ascent against the materials' service temperatures (screening)
// and their inputs: the gust and the margins, and the project's own material values. Every number and verdict is the structures
// module's (GET /v1/structures/state, POST /v1/structures/instant); the page computes nothing itself.
import { h, debounce, SVG_NS } from "../dom.js";
import { setLastAction } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { kpi } from "../components/kpi.js";
import { closePlots, plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { refresh } from "../project.js";
import { sig, withU, errText, figure, verdictBadge } from "./structures_common.js";

export const STR_TABS = ["Loads", "Fin flutter", "Heating"];
const SYNC = "st-body";                    // the diagrams along the body share hover and zoom (UX-X2)
const Y_SIZE = 78;                         // one y-axis width for every diagram: the x axes line up with the outline
const PROPS = [["tension_Pa", "Tensile strength", "pressure"], ["compression_Pa", "Compressive strength", "pressure"], ["shear_Pa", "Shear strength", "pressure"],
  ["E_Pa", "Young's modulus", "pressure"], ["G_Pa", "Shear modulus", "pressure"], ["poisson", "Poisson's ratio", "ratio"], ["service_K", "Service temperature", "temperature"]];
const MARGIN_WORD = { pass: "Pass", warn: "Warn", fail: "Fail" };
const verdictText = (r) => (r.verdict ? MARGIN_WORD[r.verdict] || r.verdict : "Not judged");

function outlineSvg(items, joints) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "st-outline");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Side view of the rocket on the diagrams' x axis: ${items.map((i) => i.name).join(", ")}`);
  const rmax = Math.max(1e-3, ...items.flatMap((i) => i.polys.flatMap((p) => p.map((q) => Math.abs(q[1])))));
  let mark = null, last = null;
  function draw(v) {                       // v: {host, left, width, min, max} of the diagrams' plotting area
    last = v;
    const H = svg.clientHeight || 120;
    const left = v.left + (svg.clientWidth ? v.host.getBoundingClientRect().left - svg.getBoundingClientRect().left : 0);
    const sx = v.width / (v.max - v.min);
    const sy = Math.min(sx, (H / 2 - 6) / rmax);
    const X = (x) => left + (x - v.min) * sx, Y = (y) => H / 2 - y * sy;
    svg.dataset.left = String(left);
    svg.dataset.width = String(v.width);
    const els = [];
    const clip = document.createElementNS(SVG_NS, "clipPath");
    clip.id = "st-outline-clip";
    const box = document.createElementNS(SVG_NS, "rect");
    for (const [k, val] of [["x", left], ["y", 0], ["width", v.width], ["height", H]]) box.setAttribute(k, String(val));
    clip.append(box);
    const g = document.createElementNS(SVG_NS, "g");
    g.setAttribute("clip-path", "url(#st-outline-clip)");
    for (const it of items) {
      for (const p of it.polys) {
        const el = document.createElementNS(SVG_NS, "polygon");
        el.setAttribute("points", p.map(([x, y]) => `${X(x).toFixed(1)},${Y(y).toFixed(1)}`).join(" "));
        el.setAttribute("class", `st-${it.kind}`);
        const t = document.createElementNS(SVG_NS, "title");
        t.textContent = it.name;
        el.append(t);
        g.append(el);
      }
    }
    for (const j of joints || []) {
      const ln = document.createElementNS(SVG_NS, "line");
      for (const [k, val] of [["x1", X(j.x_m)], ["x2", X(j.x_m)], ["y1", 2], ["y2", H - 2]]) ln.setAttribute(k, String(val));
      ln.setAttribute("class", "st-joint");
      const t = document.createElementNS(SVG_NS, "title");
      t.textContent = `Joint: ${j.name}`;
      ln.append(t);
      g.append(ln);
    }
    if (mark !== null) {
      const ln = document.createElementNS(SVG_NS, "line");
      for (const [k, val] of [["x1", X(mark)], ["x2", X(mark)], ["y1", 0], ["y2", H]]) ln.setAttribute(k, String(val));
      ln.setAttribute("class", "st-worst-x");
      g.append(ln);
    }
    els.push(clip, g);
    svg.replaceChildren(...els);
  }
  new ResizeObserver(() => { if (last && svg.isConnected && svg.clientWidth) draw(last); }).observe(svg);
  return { el: svg, draw, setMark: (x) => { mark = x; } };
}

export function loadsSheets({ sheets, onState }) {
  const S = { st: null, job: null, pick: null, inst: null, mat: null, seq: 0 };
  const els = { settings: h("div", { id: "st-settings" }), materials: h("div", { id: "st-materials" }) };
  const cards = h("div.inputs-stack", { id: "st-inputs", hidden: true },
    card({ title: "Loads and margins (STR-01, STR-02, STR-10)", id: "st-set-card", collapsible: false, body: [els.settings] }),
    card({ title: "Material values", id: "st-mat-card", collapsible: true, body: [els.materials] }));

  async function store(patch, what) {
    try {
      S.st = await api.post("/v1/structures/inputs", { inputs: { ...(S.st.inputs || {}), ...patch } });
      await refresh();
      setLastAction(what);
      render();
    } catch (e) { toastError(`${what}: not changed`, e.info || { message: e.message }); render(); }
  }

  function renderSettings() {
    const s = S.st.settings;
    const f = (key, label, quantity, min, max, tip) => numberInput({ label, quantity, value: s[key], id: `st-${key}`, min, max, units: quantity === "ratio" ? ["1"] : undefined, tip: { definition: tip },
      onCommit: (v) => (v === s[key] ? null : store({ [key]: v }, `${label} changed`)) });
    els.settings.replaceChildren(...[S.st.inputs_error ? banner("error", `The stored inputs do not validate: ${S.st.inputs_error}`) : null,
      f("gust_m_s", "Sideways gust", "speed", 0, 50, "Added to the flight's own angle of attack at every instant: atan(gust / airspeed), at most 20 degrees together. A design choice, not a standard."),
      f("factor_of_safety", "Factor of safety", "ratio", 1, 10, "On every strength and buckling load: margin = strength / (factor x stress) - 1."),
      f("flutter_warn", "Flutter margin: warn below", "ratio", 0, 5, "Margin = flutter speed / flight speed - 1. Below 0.25 the design is commonly called poor."),
      f("flutter_fail", "Flutter margin: fail below", "ratio", 0, 5, "Below 0.20 the design is commonly called unsafe."),
      f("euler_k", "Column end factor K", "ratio", 0.5, 2, "Effective length of the whole rocket as a column: 1 for both ends pinned (Euler).")].filter(Boolean));
  }

  function renderMaterials() {
    const r = S.st.result;
    const names = r ? r.materials.map((m) => m.name).filter(Boolean) : Object.keys(S.st.materials_own || {});
    if (!names.length) { els.materials.replaceChildren(h("p.muted", "Solve the loads to see the rocket's materials and where their values come from.")); return; }
    if (!names.includes(S.mat)) S.mat = names[0];
    const sel = h("select.text-field", { id: "st-mat", "aria-label": "Material" }, names.map((n) => h("option", { value: n }, n)));
    sel.value = S.mat;
    sel.addEventListener("change", () => { S.mat = sel.value; renderMaterials(); });
    const own = (S.st.materials_own || {})[S.mat] || {};
    const listed = (r && r.materials.find((m) => m.name === S.mat)) || {};
    const put = (key, v) => {
      const all = { ...(S.st.materials_own || {}) };
      const one = { ...own };
      if (v === null) delete one[key]; else one[key] = v;
      if (Object.keys(one).length) all[S.mat] = one; else delete all[S.mat];
      return store({ materials: all }, `${S.mat}: ${PROPS.find((p) => p[0] === key)[1].toLowerCase()} ${v === null ? "back to the listed value" : "set"}`);
    };
    els.materials.replaceChildren(h("div.field", h("label.field-label", { for: "st-mat" }, "Material"), sel),
      ...PROPS.map(([key, label, quantity]) => {
        const got = listed[key];
        const src = own[key] !== undefined && own[key] !== null ? "Your value" : got ? `${(r.sources[got.source] || {}).citation || got.source}${got.note ? `: ${got.note}` : ""}` : "No published value found: enter your own";
        const mine = own[key] !== undefined && own[key] !== null;
        const inp = numberInput({ label, quantity, value: mine ? own[key] : got ? got.value : NaN, id: `st-mat-${key}`, min: 0, units: quantity === "ratio" ? ["1"] : undefined, onCommit: (v) => (Number.isFinite(v) ? put(key, v) : null) });
        return h("div.st-mat-row", { dataset: { prop: key, source: mine ? "yours" : got ? got.source : "none" } }, inp, h("p.muted.small", src),
          mine ? h("button.link-btn", { type: "button", onclick: () => put(key, null) }, "Use the listed value") : null);
      }),
      listed.note ? h("p.muted.small", listed.note) : "");            // not null: replaceChildren writes it out as "null"
  }

  // ------------------------------------------------------------------ Loads (UX-SR1)
  const L = { kpis: h("div.kpi-row", { id: "st-kpis" }), fig: figure("Loads along the body (UX-SR1)"), stress: figure("Stress and margins (STR-01)"),
    joints: figure("Joints and couplers (STR-10)"), buck: figure("Buckling under thrust, drag and bending (STR-10)"), warn: figure("Warnings and basis") };

  function blocked(sheet) {
    const st = S.st;
    if (!st.has_design || !st.has_motor || !st.result) closePlots(sheet);
    if (!st.has_design || !st.has_motor) {
      sheet.replaceChildren(emptyState({ iconName: "rocket", text: `${(st.why || "").replace(/^./, (c) => c.toUpperCase())}. ${st.fix || ""}`, action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } }));
      return true;
    }
    if (!st.result) {
      const e = st.error;
      sheet.replaceChildren(...[e ? banner("error", `Loads failed: ${e.message}${e.fix ? `. ${e.fix}` : ""}`) : null,
        emptyState({ iconName: "layers", text: "Solve to fly the rocket and work out the loads, stresses, buckling, fin flutter and heating along its ascent.", action: "Solve loads", onAction: () => solve() })].filter(Boolean));
      return true;
    }
    return false;
  }
  const staleBanner = () => (S.st.status === "stale" ? banner("warning", `Stale: ${(S.st.why_stale || []).join(", ")}. Solve again for current numbers.`, { action: "Solve again", onAction: () => solve() }) : null);

  const smallest = (rows) => rows.filter((r) => Number.isFinite(r.margin)).sort((a, b) => a.margin - b.margin)[0];

  function rowsOf(src) {
    return [...src.parts.map((p) => ({ ...p, what: "Tube or shell", where: withU(p.x_m, "m from the nose"), compression_MPa: p.compression_Pa / 1e6, tension_MPa: p.tension_Pa / 1e6, shear_MPa: p.shear_Pa / 1e6 })),
      ...src.fins.map((f) => ({ ...f, what: "Fin root", where: "root", moment_N_m: f.root_moment_N_m, axial_N: null, compression_MPa: f.root_stress_Pa / 1e6, tension_MPa: f.root_stress_Pa / 1e6, shear_MPa: (f.root_shear_Pa || 0) / 1e6 }))]
      .map((r) => ({ ...r, result: verdictText(r) }));
  }

  function renderTables(src, title) {
    L.stress.body.replaceChildren(h("p.muted.small", { id: "st-stress-when" }, title),
      dataTable({ id: "st-stress", label: "Stress and margins", height: 240, filename: "stress_margins.csv",
        columns: [{ key: "name", label: "Part", width: 130 }, { key: "result", label: "Result", width: 95 }, { key: "margin", label: "Margin", numeric: true, sig: 3, width: 95 },
          { key: "compression_MPa", label: "Compression", unit: "MPa", numeric: true, sig: 3, width: 175 }, { key: "tension_MPa", label: "Tension", unit: "MPa", numeric: true, sig: 3, width: 145 },
          { key: "shear_MPa", label: "Shear", unit: "MPa", numeric: true, sig: 3, width: 130 }, { key: "t_s", label: "At", unit: "s", numeric: true, sig: 3, width: 85 },
          { key: "where", label: "Where", width: 160 }, { key: "axial_N", label: "Axial", unit: "N", numeric: true, sig: 3, width: 105 }, { key: "moment_N_m", label: "Moment", unit: "N m", numeric: true, sig: 3, width: 145 },
          { key: "what", label: "Section", width: 115 }, { key: "material", label: "Material", width: 220 }, { key: "message", label: "Note", width: 420 }],
        rows: rowsOf(src) }));
    L.joints.body.replaceChildren(src.joints.length ? dataTable({ id: "st-joints", label: "Joint loads", height: 180, filename: "joint_loads.csv",
      columns: [{ key: "name", label: "Joint", width: 200 }, { key: "result", label: "Result", width: 95 }, { key: "margin", label: "Margin", numeric: true, sig: 3, width: 95 },
        { key: "shear_N", label: "Shear", unit: "N", numeric: true, sig: 3, width: 105 }, { key: "moment_N_m", label: "Moment", unit: "N m", numeric: true, sig: 3, width: 145 }, { key: "axial_N", label: "Axial", unit: "N", numeric: true, sig: 3, width: 105 },
        { key: "bending_MPa", label: "Coupler stress", unit: "MPa", numeric: true, sig: 3 }, { key: "x_m", label: "Station", unit: "m", numeric: true, sig: 3, width: 115 }, { key: "t_s", label: "At", unit: "s", numeric: true, sig: 3, width: 85 },
        { key: "held", label: "Held by", width: 200 }, { key: "message", label: "Note", width: 420 }],
      rows: src.joints.map((j) => ({ ...j, bending_MPa: Number.isFinite(j.bending_Pa) ? j.bending_Pa / 1e6 : null, result: verdictText(j), held: j.coupler ? j.coupler.name : "nothing modelled" })) })
      : h("p.muted", "The rocket is one part: it has no joints."));
  }

  function renderBuckling(r) {
    const rows = r.buckling.tubes.map((t) => ({ ...t, result: verdictText(t), notes: (t.notes || []).join("; "), text: [t.message, ...(t.notes || [])].filter(Boolean).join("; "),
      sigma_axial_MPa: Number.isFinite(t.sigma_axial) ? t.sigma_axial / 1e6 : null, sigma_bending_MPa: Number.isFinite(t.sigma_bending) ? t.sigma_bending / 1e6 : null }));
    L.buck.body.replaceChildren(dataTable({ id: "st-buckling", label: "Buckling of the body tubes", height: 180, filename: "buckling.csv",
      columns: [{ key: "name", label: "Tube", width: 130 }, { key: "result", label: "Result", width: 95 }, { key: "margin", label: "Margin", numeric: true, sig: 3, width: 95 }, { key: "ratio", label: "Load ratio", numeric: true, sig: 3, width: 115 },
        { key: "axial_N", label: "Axial", unit: "N", numeric: true, sig: 3, width: 105 }, { key: "axial_critical_N", label: "Axial, critical", unit: "N", numeric: true, sig: 3 },
        { key: "moment_N_m", label: "Moment", unit: "N m", numeric: true, sig: 3 }, { key: "moment_critical_N_m", label: "Moment, critical", unit: "N m", numeric: true, sig: 3 },
        { key: "euler_N", label: "Column (Euler)", unit: "N", numeric: true, sig: 3 }, { key: "text", label: "Note", width: 520 }], rows }),
    h("p.muted.small", `Local buckling: NASA SP-8007 correlation factors with axial load and bending together; column: Euler over the whole length. Factor of safety ${r.inputs.factor_of_safety}.`));
  }

  const outlineHost = h("div.st-outline-host");
  const plots = h("div", { id: "st-diagrams" });
  const pickLabel = h("p.mono.small", { id: "st-pick-label", "aria-live": "polite" });
  const describe = (i) => `${i.label ? `${i.label}: ` : ""}t = ${sig(i.t_s, 4)} s, Mach ${sig(i.mach)}, q = ${sig(i.q_Pa / 1000)} kPa, angle of attack ${sig((i.alpha_rad * 180) / Math.PI)} deg (gust ${sig((i.alpha_gust_rad * 180) / Math.PI)} deg), thrust ${sig(i.thrust_N)} N, drag ${sig(i.drag_N)} N`;

  function renderDiagrams(i, joints) {
    const out = outlineSvg(S.st.outline || [], joints);
    out.setMark(i.max_moment_x_m);
    outlineHost.replaceChildren(out.el);
    const mk = (id, title, label, unit, values, first) => plot({ id, title, x: { label: "Distance from the nose tip", unit: "m", values: i.x_m }, y: { label, unit, size: Y_SIZE },
      series: [{ label, values, role: "current", fill: true }], height: 200, syncKey: SYNC, filename: `${id}.csv`, onView: first ? out.draw : undefined,
      events: id === "st-moment" ? [{ x: i.max_moment_x_m, label: `largest ${sig(i.max_moment_N_m)} N m` }] : [] });
    closePlots(plots);
    plots.replaceChildren(mk("st-shear", "Shear force", "Shear", "N", i.shear_N, true), mk("st-moment", "Bending moment", "Moment", "N m", i.bending_moment_N_m),
      mk("st-axial", "Axial force (compression positive)", "Axial", "N", i.axial_N));
    pickLabel.textContent = describe(i);
  }

  const pick = debounce(async (t) => {
    const seq = ++S.seq;
    try {
      const a = await api.post("/v1/structures/instant", { t_s: t });
      if (seq !== S.seq) return;
      S.inst = a;
      renderDiagrams(a.instant, a.joints);
      renderTables(a, `At ${sig(a.instant.t_s, 4)} s${a.instant.label ? ` (${a.instant.label})` : ""}`);
      renderKpis(a);
    } catch (e) { if (seq === S.seq) toastError("The instant was not worked out", e.info || { message: e.message }); }
  }, 120);

  function showWorst() {
    const r = S.st.result;
    S.seq++;
    S.inst = null;
    S.pick = null;
    renderDiagrams(r.worst, r.joints);
    renderTables(r, "Every row at its own worst instant of the ascent");
    renderKpis(null);
  }

  function renderKpis(a) {
    const r = S.st.result, i = a ? a.instant : r.worst, src = a || r;
    const cred = { badge: r.badge, method_id: "structures.loads", method_title: r.method.name, reference: r.method.references.join("; ") };
    const stale = S.st.status === "stale";
    const low = smallest([...src.parts, ...src.fins, ...src.joints]);
    const c = { t_s: i.t_s, x_m: i.max_moment_x_m, q_Pa: i.q_Pa, alpha_rad: i.alpha_rad, side_force_N: i.side_force_N, thrust_N: i.thrust_N, drag_N: i.drag_N, mass_kg: i.mass_kg, fos: r.inputs.factor_of_safety,
      part: low ? low.name : null };
    L.kpis.replaceChildren(kpi({ label: a ? "Bending moment, largest at this instant" : "Worst bending moment", value: i.max_moment_N_m, kind: "moment", credibility: cred, id: "st-kpi-moment", stale, calcContext: c }),
      kpi({ label: "Largest shear force", value: i.max_shear_N, kind: "force", credibility: cred, id: "st-kpi-shear", stale, calcContext: c }),
      kpi({ label: "Largest axial compression", value: i.max_axial_N, kind: "force", credibility: cred, id: "st-kpi-axial", stale, calcContext: c }),
      kpi({ label: low ? `Smallest strength margin: ${low.name}` : "Smallest strength margin: no strengths known", value: low ? low.margin : null, kind: "ratio", credibility: cred, id: "st-kpi-margin", stale, calcContext: c }));
  }

  function renderLoads() {
    if (blocked(sheets.Loads)) return;
    const r = S.st.result;
    const list = r.instants;
    const iWorst = list.reduce((b, x, k) => (Math.abs(x.t_s - r.worst.t_s) < Math.abs(list[b].t_s - r.worst.t_s) ? k : b), 0);
    const named = list.map((x, k) => [k, x]).filter(([, x]) => x.label);
    const sel = h("select.text-field", { id: "st-event", "aria-label": "Instant of the ascent" }, h("option", { value: "worst" }, `Worst instant (${sig(r.worst.t_s, 4)} s)`),
      named.map(([k, x]) => h("option", { value: String(k) }, `${x.label} (${sig(x.t_s, 4)} s)`)), h("option", { value: "other" }, "Another time (use the slider)"));
    const range = h("input.st-range", { id: "st-instant", type: "range", min: "0", max: String(list.length - 1), step: "1", value: String(iWorst), "aria-label": "Time of the ascent" });
    const speak = () => { const x = list[+range.value]; range.setAttribute("aria-valuetext", `${sig(x.t_s, 4)} s${x.label ? `, ${x.label}` : ""}, largest bending moment ${sig(x.max_moment_N_m)} N m`); };
    const goto = (k) => { range.value = String(k); speak(); if (S.st.status !== "solved") { toast("info", "Solve again to look at another instant"); return; } S.pick = k; pickLabel.textContent = describe(list[k]); pick(list[k].t_s); };
    range.addEventListener("input", () => { const k = +range.value; const n = named.find(([j]) => j === k); sel.value = n ? String(k) : "other"; goto(k); });
    sel.addEventListener("change", () => { if (sel.value === "worst") { range.value = String(iWorst); speak(); showWorst(); } else if (sel.value !== "other") goto(+sel.value); });
    sel.value = "worst";
    speak();
    L.fig.body.replaceChildren(h("div.st-picker", { id: "st-picker" }, h("label.inline-field", "Instant", sel), range), pickLabel, outlineHost, plots,
      h("p.muted.small", "The outline and the three diagrams share one x axis: hover and zoom move them together. The dashed line marks the largest bending moment; the thin lines are the joints."));
    sheets.Loads.replaceChildren(...[staleBanner(), L.kpis, L.fig.el, L.stress.el, L.joints.el, L.buck.el, L.warn.el].filter(Boolean));
    showWorst();
    renderBuckling(r);
    L.warn.body.replaceChildren(warningsPanel({ warnings: (r.warnings || []).map((w) => ({ severity: "warning", what: w })),
      methods: [r.method.loads, r.method.stress, r.method.buckling, ...r.method.references], leftOut: r.method.effects_left_out }));
  }

  // ------------------------------------------------------------------ Fin flutter (UX-SR2)
  function renderFlutter() {
    if (blocked(sheets["Fin flutter"])) return;
    const r = S.st.result, F = r.flutter;
    const figs = F.fins.map((f, k) => {
      const fig = figure(`${f.name}: flutter speed and flight speed (UX-SR2)`);
      fig.el.dataset.fin = f.id;
      if (f.min_margin === null || f.min_margin === undefined) { fig.body.replaceChildren(banner("warning", `No flutter speed: ${f.message}`), h("p.muted.small", "Enter the material's shear modulus in Material values, on the left.")); return fig.el; }
      const limit = f.points.map((p) => p.airspeed_m_s * (1 + F.warn));
      const w = f.worst;
      const kid = (n) => (k > 7 ? null : k ? `st-kpi-${n}-${k}` : `st-kpi-${n}`);          // help/calc.py FINS_MAX
      const cred = { badge: F.outside_range ? "OUTSIDE VALIDATED RANGE" : r.badge, method_id: "structures.flutter", method_title: "Fin flutter (NACA TN 4197)", reference: r.method.references[0], validation_case: "V-STR-01" };
      const ctx = { ...f, points: undefined, t_s: w.t_s, airspeed_m_s: w.airspeed_m_s, flutter_m_s: w.flutter_m_s, mach: w.mach };
      fig.body.replaceChildren(h("div.kpi-row", kpi({ label: "Smallest flutter margin", value: f.min_margin, kind: "ratio", credibility: cred, id: kid("flutter"), stale: S.st.status === "stale", calcContext: ctx }),
        kpi({ label: "Flutter speed there", value: w.flutter_m_s, kind: "speed", id: kid("vf"), stale: S.st.status === "stale", calcContext: ctx }),
        kpi({ label: "Flight speed there", value: w.airspeed_m_s, kind: "speed", id: kid("v"), stale: S.st.status === "stale", calcContext: ctx })),
      h("p", { id: k ? null : "st-flutter-verdict", dataset: { role: "flutter-verdict" } }, verdictBadge(f.verdict), ` The flutter speed is ${f.min_margin >= 0 ? `${sig(100 * f.min_margin)} % above` : `${sig(-100 * f.min_margin)} % below`} the flight speed at ${sig(w.t_s, 4)} s (warn below ${sig(100 * F.warn)} %, fail below ${sig(100 * F.fail)} %).`),
      plot({ id: k ? `st-flutter-${k}` : "st-flutter", title: "Speed against altitude above the site, up to apogee", x: { label: "Altitude", unit: "m", values: F.altitude_m }, y: { label: "Speed", unit: "m/s" },
        series: [{ label: "Flight speed", values: f.points.map((p) => p.airspeed_m_s), role: "current" }, { label: "Flutter speed", values: f.points.map((p) => p.flutter_m_s) }, { label: `Flight speed + ${sig(100 * F.warn)} % (warn)`, values: limit }],
        band: { series: [1, 2], above: "--success", below: "--danger" }, height: 340, filename: `flutter_${k + 1}.csv` }),
      h("p.muted.small", `The margin is shaded against the warning line: green where the flutter speed is more than ${sig(100 * F.warn)} % above the flight speed, red where it is not.`),
      h("dl.inspector-dl", h("dt", "Material"), h("dd", f.material || "none chosen"), h("dt", "Shear modulus"), h("dd.mono", withU(f.shear_modulus_Pa / 1e9, "GPa")), h("dt", "Aspect ratio (one fin)"), h("dd.mono", sig(f.aspect_ratio)),
        h("dt", "Taper ratio"), h("dd.mono", sig(f.taper_ratio)), h("dt", "Thickness / root chord"), h("dd.mono", sig(f.thickness_ratio)), h("dt", "Centre of mass behind the quarter chord"), h("dd.mono", `${sig(f.epsilon)} root chords`),
        f.note ? h("dt", "Note") : null, f.note ? h("dd", f.note) : null));
      return fig.el;
    });
    closePlots(sheets["Fin flutter"]);
    sheets["Fin flutter"].replaceChildren(...[staleBanner(), F.outside_range ? banner("warning", `The flight reaches Mach ${sig(F.max_mach)}: the method was compared with tests up to about Mach ${F.mach_valid}.`) : null,
      ...(figs.length ? figs : [emptyState({ iconName: "info", text: "The rocket has no flat fins: there is nothing to check for flutter.", action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } })]),
      h("p.muted.small", r.method.flutter)].filter(Boolean));
  }

  // ------------------------------------------------------------------ Heating (AER-12)
  function renderHeating() {
    if (blocked(sheets.Heating)) return;
    const r = S.st.result, H = r.heating;
    const cred = { badge: r.badge, method_id: "structures.heating", method_title: "Aerodynamic heating screening", reference: r.method.references[2], validation_case: null };
    const ctx = { t_s: H.max_at_t_s, mach: H.max_at_mach };
    const top = figure("Air temperatures at the surface along the ascent (AER-12)"), tab = figure("Against the materials (AER-12)");
    closePlots(sheets.Heating);
    top.body.replaceChildren(plot({ id: "st-heating", title: "Temperature against time", x: { label: "Time", unit: "s", values: H.points.map((p) => p.t_s) }, y: { label: "Temperature", unit: "K" },
      series: [{ label: "Nose tip (total temperature)", values: H.points.map((p) => p.total_K), role: "current" }, { label: "Behind the leading edge (recovery temperature)", values: H.points.map((p) => p.recovery_K) },
        { label: "Outside air", values: H.points.map((p) => p.T_K) }], height: 320, filename: "heating.csv" }));
    tab.body.replaceChildren(dataTable({ id: "st-heating-table", label: "Heating against service temperatures", height: 200, filename: "heating_parts.csv",
      columns: [{ key: "name", label: "Part", width: 170 }, { key: "where", label: "Where", width: 120 }, { key: "material", label: "Material", width: 220 }, { key: "temperature_K", label: "Air temperature", unit: "K", numeric: true, sig: 4 },
        { key: "limit_K", label: "Service limit", unit: "K", numeric: true, sig: 4 }, { key: "margin_K", label: "Left", unit: "K", numeric: true, sig: 3 }, { key: "result", label: "Result", width: 110 }, { key: "message", label: "Note", width: 420 }],
      rows: H.parts.map((p) => ({ ...p, result: verdictText(p) })) }));
    sheets.Heating.replaceChildren(...[staleBanner(), h("div", { id: "st-heating-label" }, banner("info", `${H.label.replace(/^./, (c) => c.toUpperCase())}. A short flight does not heat a thick wall this far; a long fast one can.`)),
      h("div.kpi-row", kpi({ label: "Largest total temperature (nose tip)", value: H.max_total_K, kind: "temperature", credibility: cred, id: "st-kpi-total", stale: S.st.status === "stale", calcContext: ctx }),
        kpi({ label: "Largest recovery temperature", value: H.max_recovery_K, kind: "temperature", credibility: cred, id: "st-kpi-recovery", stale: S.st.status === "stale", calcContext: ctx })),
      top.el, tab.el, h("p.muted.small", r.method.heating)].filter(Boolean));
  }

  function render() {
    if (!S.st) return;
    renderSettings();
    renderMaterials();
    renderLoads();
    renderFlutter();
    renderHeating();
    onState();
  }

  async function load() {
    try { S.st = await api.get("/v1/structures/state"); } catch (e) { for (const t of STR_TABS) sheets[t].replaceChildren(banner("error", errText(e))); return; }
    render();
  }

  const start = () => jobs.start("project.solve", {}, "/v1/structures/solve").then((j) => { S.job = j; j.done.then(() => refresh().then(load)); return j; });
  async function solve() {
    if (S.job && !S.job.finished) return S.job;
    try {
      const j = await jobs.start("project.solve", {}, "/v1/structures/solve");
      S.job = j;
      await j.done;
      await refresh();
      await load();
      setLastAction(j.state === "done" ? "Loads solved" : `Loads ${j.state}`);
      if (j.state === "failed") toast("error", "Loads failed", j.error || {});
      return j;
    } catch (e) { toastError("Loads did not start", e.info || { message: e.message }); return null; }
  }

  return { state: S, cards, load, solve, start, pick: (t) => pick(t), warnings: () => ((S.st && S.st.result && S.st.result.warnings) || []).length };
}
