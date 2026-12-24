// Flight page, Compare tab (UI_SPEC 5.12 UX-F7; FLT-13, FLT-22): lay flights over each other: the flight on this page, rows of the
// simulation table and real altimeter logs; the difference from the chosen reference below. The log wizard reads the known altimeters by
// itself and asks which column is what for any other file; two files of one flight (a slow and a fast one) are joined; a tracker's GPX or
// KML track gives the real landing point on the ground track. Every number comes from POST /v1/flight/compare and /v1/flight/logs/*.
import { h, icon } from "../dom.js";
import { segmented } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { plot } from "../components/plot.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import { refresh } from "../project.js";
import { setLastAction } from "../shell.js";
import { check, errText, plainField, select } from "./flight_extras.js";

const VAR = { altitude: ["Altitude AGL", "m"], vz: ["Vertical speed", "m/s"], speed: ["Speed", "m/s"], acceleration: ["Acceleration", "m/s²"], mach: ["Mach number", ""] };
const PART = 700_000, MAX_FILE = 50_000_000;
const KEYS = [["apogee_agl_m", "Apogee AGL", "apogee"], ["apogee_t_s", "Time of apogee", "time"], ["max_speed_m_s", "Max speed", "speed"]];

/** The curves on one time axis: every curve's own times, each curve read linearly between its samples and empty outside them. */
export function onOneAxis(curves, points = 1500) {
  const lo = Math.min(...curves.map((c) => c.t[0])), hi = Math.max(...curves.map((c) => c.t[c.t.length - 1]));
  const base = curves[0].t.filter((t) => t >= lo && t <= hi);
  const n = Math.min(points, Math.max(300, base.length));
  const ts = [...new Set([...(base.length <= points ? base : []), ...Array.from({ length: n }, (_, i) => lo + ((hi - lo) * i) / (n - 1))])].sort((a, b) => a - b);
  return { t: ts, ys: curves.map((c) => { let k = 0; return ts.map((t) => {
    if (t < c.t[0] || t > c.t[c.t.length - 1]) return null;
    while (k < c.t.length - 2 && c.t[k + 1] < t) k++;
    const a = c.v[k], b = c.v[Math.min(k + 1, c.t.length - 1)], d = c.t[Math.min(k + 1, c.t.length - 1)] - c.t[k];
    if (a === null || b === null || a === undefined || b === undefined) return null;
    return d > 0 ? a + ((b - a) * (t - c.t[k])) / d : a;
  }); }) };
}

function base64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export function compareTab(sheet, ctx) {
  const S = { on: new Set(["flight"]), ref: null, variable: "altitude", last: null, seq: 0 };
  const W = { id: null, files: [], preview: {}, maps: {}, title: "", offset: null };
  const list = h("div", { id: "fl-cmp-list" }), out = h("div", { id: "fl-cmp-out" }), wizard = h("section.wizard-step", { id: "fl-log-wizard", "aria-label": "Import a flight log" }), logs = h("div", { id: "fl-log-list" });
  sheet.append(h("h3.sheet-h", "Flights to compare"), list, out, h("h3.sheet-h", "Real flight logs"), logs, wizard);

  // ------------------------------------------------------------------ which flights
  function items() {
    const x = ctx.x(), st = ctx.st();
    const rows = x.simulations.rows.filter((r) => r.result && r.result.summary).map((r) => ({ key: `row:${r.id}`, kind: "row", id: r.id, name: r.name, note: r.status === "outdated" ? "outdated" : "simulation" }));
    const real = x.logs.filter((l) => l.kind === "log").map((l) => ({ key: `log:${l.id}`, kind: "log", id: l.id, name: l.name, note: `real log, ${l.maker}`, offset_s: l.offset_s }));
    return [...(st.result ? [{ key: "flight", kind: "flight", name: "The flight on this page", note: st.status === "stale" ? "stale" : "simulation" }] : []), ...rows, ...real];
  }

  function renderList() {
    const all = items();
    for (const k of [...S.on]) if (!all.some((i) => i.key === k)) S.on.delete(k);
    if (!S.on.has(S.ref)) S.ref = [...S.on][0] || null;
    if (!all.length) { list.replaceChildren(h("p.muted", "Nothing to compare yet: run the flight, fly rows of the Simulations table, or import a real log below.")); return; }
    list.replaceChildren(h("table.mapping-table", { id: "fl-cmp-items" }, h("thead", h("tr", ["Show", "Reference", "Kind"].map((t) => h("th", { scope: "col" }, t)))), h("tbody", all.map((i) => {
      const ref = h("input", { type: "radio", name: "fl-cmp-ref", id: `fl-cmp-ref-${i.key}`, checked: S.ref === i.key, disabled: !S.on.has(i.key), "aria-label": `${i.name} is the reference` });
      ref.addEventListener("change", () => { S.ref = i.key; draw(); });
      return h("tr", { dataset: { item: i.key } }, h("td", check(i.name, `fl-cmp-on-${i.key}`, S.on.has(i.key), (v) => { if (v) S.on.add(i.key); else S.on.delete(i.key); renderList(); draw(); })), h("td", ref), h("td.muted", i.note));
    }))), segVar());
  }
  function segVar() {
    const g = segmented({ label: "Quantity compared", value: S.variable, small: true, options: Object.entries(VAR).map(([k, [t]]) => [k, t]), onChange: (v) => { S.variable = v; draw(); } });
    g.id = "fl-cmp-var";
    return h("div.field", h("span.field-label", "Quantity"), g);
  }

  async function draw() {
    const all = items().filter((i) => S.on.has(i.key));
    const seq = ++S.seq;
    if (all.length < 2) { S.last = null; out.replaceChildren(h("p.muted", { id: "fl-cmp-need" }, "Tick at least two flights.")); return null; }
    const ref = Math.max(0, all.findIndex((i) => i.key === S.ref));
    let r;
    try { r = await api.post("/v1/flight/compare", { items: all.map((i) => ({ kind: i.kind, ...(i.id ? { id: i.id } : {}) })), reference: ref }); } catch (e) { if (seq === S.seq) out.replaceChildren(banner("error", errText(e))); return null; }
    if (seq !== S.seq) return null;
    S.last = r;
    const v = S.variable, [lab, unit] = VAR[v];
    const with_ = r.curves.filter((c) => c.vars[v]);
    const base = r.curves.find((c) => c.id === r.reference);
    const kids = [];
    if (with_.length < 2) kids.push(banner("info", `Fewer than two of these flights hold ${lab.toLowerCase()}.`));
    if (with_.length) {
      const first = [...with_].sort((a, b) => (b.id === r.reference) - (a.id === r.reference));
      const m = onOneAxis(first.map((c) => c.vars[v]));
      kids.push(plot({ id: "fl-cmp-plot", title: `${lab}, ${first.length} flights`, x: { label: "Time", unit: "s", values: m.t }, y: { label: lab, unit }, height: 320, filename: "compare.csv", syncKey: "flight-compare", series: first.map((c, k) => ({ label: c.name, values: m.ys[k], role: k === 0 ? "current" : undefined })) }));
    }
    const diff = r.differences.filter((d) => d.vars[v]);
    if (diff.length) {
      const m = onOneAxis(diff.map((d) => d.vars[v]));
      const name = (id) => (r.curves.find((c) => c.id === id) || {}).name;
      kids.push(plot({ id: "fl-cmp-diff", title: `${lab}: difference from ${base.name}`, x: { label: "Time", unit: "s", values: m.t }, y: { label: "Difference", unit }, height: 220, filename: "difference.csv", syncKey: "flight-compare", series: diff.map((d, k) => ({ label: name(d.id), values: m.ys[k], role: k === 0 ? "current" : undefined })) }));
    }
    const dv = (d) => (d && d.vars[v] ? d.vars[v] : null);
    kids.push(h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Key numbers compared" }, h("table.mapping-table", { id: "fl-cmp-table" }, h("thead", h("tr", h("th", { scope: "col" }, "Flight"), KEYS.map(([, t]) => h("th", { scope: "col" }, t)), h("th", { scope: "col" }, "Apogee against the reference"), h("th", { scope: "col" }, `Largest difference in ${lab.toLowerCase()}`))),
      h("tbody", r.curves.map((c) => { const d = dv(r.differences.find((q) => q.id === c.id)); return h("tr", { dataset: { curve: c.id } }, h("th", { scope: "row" }, c.name, c.id === r.reference ? h("span.muted", " (reference)") : null), KEYS.map(([k, , kind]) => h("td.right", num(c.key[k], kind))),
        h("td.right", c.id === r.reference ? "—" : num(c.key_difference.apogee_agl_m, "apogee")), h("td.right.mono", d ? `${Number(d.max_abs).toPrecision(3)} ${unit} at ${Number(d.at_s).toFixed(1)} s` : "—")); })))));
    out.replaceChildren(...kids);
    return r;
  }

  // ------------------------------------------------------------------ logs in the project
  function renderLogs() {
    const all = ctx.x().logs;
    logs.replaceChildren(...(all.length ? all.map((l) => h("div.fl-entry", { dataset: { log: l.id, kind: l.kind } }, h("div", h("strong", l.name), h("div.small.muted", l.kind === "track" ? [`tracker track, ${l.points_read} positions`, l.landing_m ? ["; landed ", num(Math.hypot(...l.landing_m), "altitude"), " from the pad"] : null]
      : [`${l.maker}, ${l.rows_read} rows`, l.summary && l.summary.max_height_m !== undefined ? ["; highest point ", num(l.summary.max_height_m, "apogee")] : null, l.merged ? "; two files joined" : null]), (l.notes || []).map((n) => h("div.small.muted", n))),
    h("div.btn-row", l.kind === "log" ? [plainField({ label: "Added to its clock", id: `fl-log-off-${l.id}`, value: Math.round((l.offset_s || 0) * 1000) / 1000, min: -3600, max: 3600, unit: "s", onCommit: (v) => shift(l, v) }), h("button.btn.small", { type: "button", dataset: { act: "align" }, onclick: () => align(l) }, icon("move-horizontal"), "Line up with the reference")] : null,
      h("button.icon-btn", { type: "button", "aria-label": `Remove ${l.name}`, onclick: () => remove(l) }, icon("trash"))))) : [h("p.muted.small", "No log in this project yet.")]));
  }
  async function done(what) { await refresh(); await ctx.reload(); setLastAction(what); }
  async function remove(l) { try { await api.post("/v1/flight/logs/remove", { id: l.id }); await done("Log removed (Undo brings it back)"); } catch (e) { toastError("The log was not removed", e); } }
  async function shift(l, v) { try { await api.post("/v1/flight/logs/offset", { id: l.id, offset_s: v }); await done("Log moved in time"); draw(); } catch (e) { toastError("The log was not moved", e); } }
  async function align(l) {
    const all = items(), ref = all.find((i) => i.key === S.ref && i.key !== `log:${l.id}`) || all.find((i) => i.kind !== "log");
    if (!ref) { toast("error", "Nothing to line it up with", { message: "Run the flight first, or choose another reference" }); return null; }
    try {
      const r = await api.post("/v1/flight/compare/align", { reference: { kind: ref.kind, ...(ref.id ? { id: ref.id } : {}) }, log: l.id });
      S.on.add(`log:${l.id}`); S.on.add(ref.key);
      await done(`Log moved by ${r.offset_s.toFixed(2)} s to fit ${ref.name}`);
      renderList(); await draw();
      return r;
    } catch (e) { toastError("The log could not be lined up", e); return null; }
  }

  // ------------------------------------------------------------------ UX-F7: the log wizard
  const fileIn = h("input", { type: "file", id: "fl-log-file", accept: ".csv,.txt,.tsv,.eeprom,.log,.pf2,.gpx,.kml", multiple: true, hidden: true });
  const drop = h("div.drop-zone", { id: "fl-log-drop", tabindex: "0", role: "button", "aria-label": "Drop a flight log here or press Enter to choose one" }, icon("folder-open"),
    h("p", "Drop an altimeter log or a tracker's GPX or KML track here, or press to choose"), h("p.small.muted", "Any separator, decimal point or comma, with or without column names. Two files of one flight can be chosen together. Files stay on this computer."));
  const steps = h("div", { id: "fl-log-steps", "aria-live": "polite" });
  wizard.append(drop, fileIn, steps);
  drop.addEventListener("click", () => fileIn.click());
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); take([...((e.dataTransfer || {}).files || [])]); });
  fileIn.addEventListener("change", () => { const f = [...(fileIn.files || [])]; fileIn.value = ""; take(f); });

  async function take(files) {
    if (!files.length) return;
    if (files.length > 2) { toast("error", "Choose one file, or the two files of one flight"); return; }
    if (files.some((f) => f.size > MAX_FILE)) { toast("error", `A file is larger than ${MAX_FILE / 1e6} MB`); return; }
    Object.assign(W, { id: null, files: files.map((f) => f.name), preview: {}, maps: {}, title: files[0].name.replace(/\.[^.]+$/, ""), offset: null });
    steps.replaceChildren(h("p.muted", "Reading…"));
    try {
      for (const f of files) {
        const b = new Uint8Array(await f.arrayBuffer());
        for (let i = 0; i < Math.max(1, b.length); i += PART) W.id = (await api.post("/v1/flight/logs/upload", { ...(W.id ? { upload_id: W.id } : {}), name: f.name, base64: base64(b.subarray(i, i + PART)) })).upload_id;
      }
      for (const n of W.files) await look(n);
      renderWizard();
    } catch (e) { steps.replaceChildren(banner("error", `This file cannot be read: ${errText(e)}`)); }
  }
  async function look(name) {
    W.preview[name] = await api.post("/v1/flight/logs/preview", { upload_id: W.id, name, ...(W.maps[name] ? { mapping: W.maps[name] } : {}) });
    const p = W.preview[name];
    if (p.kind === "log" && !p.read && !W.maps[name]) W.maps[name] = { columns: p.table.columns.filter((c) => c.quantity).map((c) => ({ index: c.index, quantity: c.quantity, unit: c.unit || p.table.units[c.quantity][0] })) };
  }

  function mappingTable(name, k) {
    const t = W.preview[name].table, M = W.maps[name];
    const put = (i, q, unit) => { M.columns = M.columns.filter((c) => c.index !== i && c.quantity !== q); if (q) M.columns.push({ index: i, quantity: q, unit: unit || t.units[q][0] }); renderWizard(); };
    return [h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": `First rows of ${name}` }, h("table.preview-table", h("thead", h("tr", t.columns.map((c) => h("th", { scope: "col" }, c.name)))), h("tbody", t.rows.slice(0, 6).map((r) => h("tr", r.map((v) => h("td.mono", v))))))),
      h("table.mapping-table", { id: `fl-log-map-${k}` }, h("thead", h("tr", ["Column", "Holds", "Unit"].map((q) => h("th", { scope: "col" }, q)))), h("tbody", t.columns.map((c) => {
        const m = M.columns.find((q) => q.index === c.index);
        const q = h("select", { id: `fl-log-q-${k}-${c.index}`, "aria-label": `What ${c.name} holds` }, h("option", { value: "" }, "Not used"), Object.entries(t.quantities).map(([v, l]) => h("option", { value: v }, l)));
        q.value = m ? m.quantity : "";
        q.addEventListener("change", () => put(c.index, q.value));
        const u = h("select", { id: `fl-log-u-${k}-${c.index}`, "aria-label": `Unit of ${c.name}`, disabled: !m }, (m ? t.units[m.quantity] : []).map((v) => h("option", { value: v }, v)));
        if (m) u.value = m.unit;
        u.addEventListener("change", () => put(c.index, m.quantity, u.value));
        return h("tr", h("th", { scope: "row" }, c.name), h("td", q), h("td", u));
      }))), h("div.btn-row", h("button.btn", { type: "button", id: `fl-log-try-${k}`, onclick: async () => { try { await look(name); } catch (e) { toastError("Not readable this way", e); } renderWizard(); } }, icon("search"), "Read it this way"))];
  }

  function renderWizard() {
    const kids = [];
    W.files.forEach((n, k) => {
      const p = W.preview[n];
      kids.push(h("h4", n));
      if (p.kind === "track") { kids.push(h("p", { id: "fl-log-track" }, `A tracker's ${p.format} track with ${p.points} positions; the last one is ${p.landing.lat.toFixed(5)}, ${p.landing.lon.toFixed(5)}.`)); return; }
      const r = p.read;
      if (r) {
        const tr = r.traces.height_m || r.traces.altitude_m || Object.values(r.traces)[0];
        kids.push(h("p.ok-text", { id: `fl-log-read-${k}`, dataset: { maker: r.maker } }, icon("check"), ` ${r.maker}: ${r.rows_read} of ${r.rows_in_file} rows read; ${Object.keys(r.traces).length} traces${r.summary.max_height_m !== undefined && r.summary.max_height_m !== null ? `; highest point ${r.summary.max_height_m.toFixed(1)} m` : ""}.`), ...(r.notes || []).map((q) => h("p.small.muted", q)));
        if (tr) kids.push(plot({ id: `fl-log-plot-${k}`, title: "Height in this file", x: { label: "Time", unit: "s", values: tr.t }, y: { label: "Height", unit: "m" }, height: 160, series: [{ label: "Height", values: tr.v, role: "current" }] }));
        if (!W.maps[n]) { kids.push(h("div.btn-row", h("button.btn.small", { type: "button", id: `fl-log-manual-${k}`, onclick: () => { W.maps[n] = { columns: p.table.columns.filter((c) => c.quantity).map((c) => ({ index: c.index, quantity: c.quantity, unit: c.unit || p.table.units[c.quantity][0] })) }; renderWizard(); } }, "Choose the columns myself"))); return; }
      } else kids.push(banner("info", `${p.problem ? errText(p.problem) : "Not recognised"}`));
      if (W.maps[n]) kids.push(...mappingTable(n, k));
    });
    const ready = W.files.every((n) => W.preview[n].kind === "track" || W.preview[n].read);
    const title = h("input.text-field", { id: "fl-log-title", type: "text", maxlength: "80", value: W.title });
    title.addEventListener("input", () => { W.title = title.value; });
    kids.push(h("div.field", h("label.field-label", { for: "fl-log-title" }, "Name in this project"), title),
      ...(W.files.length === 2 ? [plainField({ label: "Second file starts later by", id: "fl-log-gap", value: W.offset, min: -3600, max: 3600, unit: "s", blank: "found from the traces", onCommit: (v) => { W.offset = v; } })] : []),
      h("div.btn-row", h("button.btn.primary", { type: "button", id: "fl-log-import", disabled: !ready, onclick: () => importLog() }, icon("check"), "Import"), h("button.btn", { type: "button", id: "fl-log-cancel", onclick: () => { W.files = []; steps.replaceChildren(); } }, "Cancel")));
    steps.replaceChildren(...kids);
  }

  async function importLog() {
    try {
      const r = await api.post("/v1/flight/logs/import", { upload_id: W.id, names: W.files, mappings: Object.fromEntries(Object.entries(W.maps).filter(([n]) => W.files.includes(n))), title: W.title.trim(), ...(W.offset === null ? {} : { offset_s: W.offset }) });
      W.files = [];
      steps.replaceChildren();
      if (r.log.kind === "log") S.on.add(`log:${r.log.id}`);
      await done(`Log imported: ${r.log.name}`);
      return r;
    } catch (e) { toastError("The log was not imported", e); return null; }
  }

  function render() {
    if (!ctx.x() || !ctx.st()) return;
    renderList(); renderLogs();
    if (ctx.visible()) draw();
    if (!items().length && !ctx.x().logs.length) out.replaceChildren(emptyState({ iconName: "columns-2", text: "Two flights are needed: fly rows of the Simulations table, or import the log of a real flight.", action: "Open Simulations", onAction: () => ctx.open("Simulations") }));
  }
  /** From the Simulations tab: show exactly these. */
  function show(list_) { S.on = new Set(list_.map((i) => (i.kind === "flight" ? "flight" : `${i.kind}:${i.id}`))); S.ref = [...S.on][0]; render(); return draw(); }

  return { render, draw, show, take, align, importLog, state: S, wizard: W };
}
