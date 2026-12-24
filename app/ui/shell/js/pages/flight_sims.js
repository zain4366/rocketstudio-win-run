// Flight page, Simulations tab (UI_SPEC 5.12 UX-F6; FLT-14): one row per motor, wind and site combination of the open rocket, each with its
// status (not run, up to date, outdated, aborted) and results. Run all, run selected, compare selected, CSV. A row holds only what differs
// from the project (POST /v1/flight/simulations/rows); flying it gives the same numbers as making those changes and pressing Run flight.
import { h, icon } from "../dom.js";
import { emptyState } from "../components/feedback.js";
import { modal } from "../components/modal.js";
import { toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import { refresh } from "../project.js";
import { setLastAction } from "../shell.js";
import { plainField, runJob, select, check } from "./flight_extras.js";

export const STATUS = { not_run: ["Not run", "circle-question-mark", "neutral"], up_to_date: ["Up to date", "circle-check", "success"], outdated: ["Outdated", "triangle-exclamation-point", "warning"], aborted: ["Aborted", "circle-x", "danger"] };
const COLS = [["apogee_agl_m", "Apogee AGL", "apogee"], ["max_speed_m_s", "Max speed", "speed"], ["rail_exit_speed_m_s", "Rail exit", "speed"], ["min_margin_cal", "Min margin", "stability"], ["landing_distance_m", "Landing distance", "altitude"],
  ["impact_speed_m_s", "Landing speed", "speed"], ["flight_time_s", "Flight time", "time"]];
const clone = (x) => JSON.parse(JSON.stringify(x));
const uid = () => (crypto.randomUUID ? crypto.randomUUID() : `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`);
const siteChange = (a) => ({ name: a.name, latitude_deg: a.latitude_deg, longitude_deg: a.longitude_deg, elevation_m: a.elevation_m, ...(a.ceiling_agl_m ? { ceiling_agl_m: a.ceiling_agl_m } : {}), ...(a.field_boundary_m ? { field_boundary_m: a.field_boundary_m } : {}) });

export function simulationsTab(sheet, ctx) {
  const picked = new Set();
  const jobHost = h("div", { id: "fl-sim-job", "aria-live": "polite" });
  const tools = h("div.btn-row", { id: "fl-sim-tools" });
  const body = h("div", { id: "fl-sim-body" });
  sheet.append(h("p.muted.small", "One row per combination of motor, wind and launch site. A row flies the rocket as it is in the project, with only the row's own changes and without the failure modes."), tools, jobHost, body);
  let running = null;

  const rowsOf = () => ((ctx.x() || {}).simulations || { rows: [] }).rows;
  const bare = (r) => ({ id: r.id, name: r.name, changes: r.changes || {} });
  const confName = (id) => ((ctx.st().configurations || []).find((c) => c.id === id) || {}).name || id;

  /** What a row changes, in words. */
  function words(ch) {
    const f = ch.flight || {}, e = ch.environment || {}, out = [];
    if (f.configuration) out.push(confName(f.configuration));
    if (f.engine) out.push(f.engine === "6dof" ? "6-DOF" : "3-DOF");
    if (e.wind && e.wind.levels) out.push(e.wind.levels.length === 0 ? "no wind" : e.wind.levels.length === 1 ? `wind ${e.wind.levels[0].speed_m_s} m/s from ${e.wind.levels[0].from_deg}°` : `${e.wind.levels.length} wind levels`);
    if (e.site) out.push(e.site.name || (e.site.elevation_m !== undefined ? `site at ${e.site.elevation_m} m` : "other site"));
    if (e.rail) out.push([e.rail.length_m !== undefined ? `rail ${e.rail.length_m} m` : null, e.rail.inclination_deg !== undefined ? `${e.rail.inclination_deg}° up` : null, e.rail.heading_deg !== undefined ? `heading ${e.rail.heading_deg}°` : null].filter(Boolean).join(", "));
    return out.join(" · ") || "as in the project";
  }

  async function putRows(rows, what) {
    try {
      const r = await api.post("/v1/flight/simulations/rows", { rows: rows.map(bare) });
      ctx.x().simulations.rows = r.rows;
      for (const id of [...picked]) if (!r.rows.some((x) => x.id === id)) picked.delete(id);
      await refresh();
      setLastAction(what);
      render();
      return true;
    } catch (e) { toastError(`${what}: not done`, e); return false; }
  }

  async function run(ids) {
    if (running) { toast("info", "The table is already running"); return null; }
    running = runJob(jobHost, { kind: "flight.simulations", params: { ids: ids || null }, label: ids ? `Fly ${ids.length} row${ids.length === 1 ? "" : "s"}` : "Fly every row that is not up to date" });
    renderTools();
    const hd = await running;
    running = null;
    await refresh();
    await ctx.reload();
    return hd;
  }

  async function csv() {
    try { const r = await api.post("/v1/flight/simulations/csv", {}); const s = await api.post("/v1/export/save", r); toast("success", "Table saved", { message: s.path }); setLastAction(`Table saved: ${s.path}`); return r; } catch (e) { toastError("The table was not saved", e); return null; }
  }

  // ------------------------------------------------------------------ one row, or a set of combinations
  function edit(row) {
    const ch = clone((row && row.changes) || {}), f = ch.flight || {}, e = ch.environment || {};
    const levels = (e.wind || {}).levels;
    const V = { name: row ? row.name : "", conf: f.configuration || "", engine: f.engine || "", speed: levels && levels.length <= 1 ? (levels.length ? levels[0].speed_m_s : 0) : null, from: levels && levels.length === 1 ? levels[0].from_deg : null,
      site: "", rail: (e.rail || {}).length_m ?? null, incl: (e.rail || {}).inclination_deg ?? null, head: (e.rail || {}).heading_deg ?? null };
    const sites = ctx.x().sites;
    const kept = e.site ? sites.find((a) => a.name === e.site.name && a.latitude_deg === e.site.latitude_deg) : null;
    V.site = kept ? kept.id : e.site ? "keep" : "";
    const name = h("input.text-field", { id: "fl-sim-name", type: "text", maxlength: "80", value: V.name, placeholder: "made from the changes when empty" });
    const err = h("div", { "aria-live": "polite" });
    modal({ title: row ? "Change this row" : "Add a row", body: h("div.fl-sim-form", h("div.field", h("label.field-label", { for: "fl-sim-name" }, "Name"), name),
      select("Motor configuration", "fl-sim-conf", V.conf, [["", "as in the project"], ...(ctx.st().configurations || []).map((c) => [c.id, c.name])], (v) => { V.conf = v; }),
      select("Launch site", "fl-sim-site", V.site, [["", "as in the project"], ...(V.site === "keep" ? [["keep", e.site.name || "this row's own"]] : []), ...sites.map((a) => [a.id, a.name])], (v) => { V.site = v; }),
      plainField({ label: "Wind speed", id: "fl-sim-wind", value: V.speed, min: 0, max: 100, unit: "m/s", blank: levels && levels.length > 1 ? `${levels.length} levels kept` : "as in the project", onCommit: (v) => { V.speed = v; } }),
      plainField({ label: "Wind from", id: "fl-sim-from", value: V.from, min: 0, max: 360, unit: "°", blank: "270", onCommit: (v) => { V.from = v; } }),
      plainField({ label: "Rail length", id: "fl-sim-rail", value: V.rail, min: 0.1, max: 30, unit: "m", blank: "as in the project", onCommit: (v) => { V.rail = v; } }),
      plainField({ label: "Rail inclination", id: "fl-sim-incl", value: V.incl, min: 30, max: 90, unit: "°", blank: "as in the project", onCommit: (v) => { V.incl = v; } }),
      plainField({ label: "Rail heading", id: "fl-sim-head", value: V.head, min: 0, max: 360, unit: "°", blank: "as in the project", onCommit: (v) => { V.head = v; } }),
      select("Engine", "fl-sim-engine", V.engine, [["", "as in the project"], ["6dof", "6-DOF"], ["3dof", "3-DOF (fast estimate)"]], (v) => { V.engine = v; }), err),
    actions: [{ label: "Cancel" }, { label: row ? "Keep changes" : "Add row", primary: true, onClick: () => {
      const F = { ...f }, E = { ...e };
      const put = (o, k, v) => { if (v === "" || v === null || v === undefined) delete o[k]; else o[k] = v; };
      put(F, "configuration", V.conf); put(F, "engine", V.engine);
      if (V.speed !== null) E.wind = { levels: V.speed === 0 ? [] : [{ height_agl_m: 0, speed_m_s: V.speed, from_deg: V.from ?? 270 }] };
      else if (!(levels && levels.length > 1)) delete E.wind;
      if (V.site !== "keep") put(E, "site", V.site ? siteChange(sites.find((a) => a.id === V.site)) : null);
      const R = { ...(E.rail || {}) };
      put(R, "length_m", V.rail); put(R, "inclination_deg", V.incl); put(R, "heading_deg", V.head);
      put(E, "rail", Object.keys(R).length ? R : null);
      const changes = { ...(Object.keys(F).length ? { flight: F } : {}), ...(Object.keys(E).length ? { environment: E } : {}) };
      const out = { id: row ? row.id : uid(), name: name.value.trim() || words(changes).slice(0, 80), changes };
      putRows(row ? rowsOf().map((r) => (r.id === row.id ? out : r)) : [...rowsOf(), out], row ? "Row changed" : "Row added");
    } }] });
  }

  function combine() {
    const confs = ctx.st().configurations || [], sites = ctx.x().sites;
    const C = new Set(confs.length === 1 ? [confs[0].id] : []), P = new Set();
    const winds = h("input.text-field", { id: "fl-combo-winds", type: "text", placeholder: "e.g. 0, 3, 6", "aria-describedby": "fl-combo-help" });
    let from = 270;
    modal({ title: "Add combinations", body: h("div.fl-sim-form",
      h("fieldset.fl-set", h("legend", "Motor configurations"), confs.map((c) => check(c.name, `fl-combo-c-${c.id}`, C.has(c.id), (v) => { if (v) C.add(c.id); else C.delete(c.id); }))),
      h("div.field", h("label.field-label", { for: "fl-combo-winds" }, "Wind speeds (m/s)"), winds, h("div.field-msg.muted", { id: "fl-combo-help" }, "Separate them with commas; empty: the project's wind")),
      plainField({ label: "Wind from", id: "fl-combo-from", value: 270, min: 0, max: 360, unit: "°", onCommit: (v) => { from = v; } }),
      h("fieldset.fl-set", h("legend", "Launch sites"), sites.length ? sites.map((a) => check(a.name, `fl-combo-s-${a.id}`, false, (v) => { if (v) P.add(a.id); else P.delete(a.id); })) : h("p.muted.small", "No stored site: the project's is used."))),
    actions: [{ label: "Cancel" }, { label: "Add rows", primary: true, onClick: () => {
      const ws = winds.value.split(/[,;\s]+/).filter(Boolean).map(Number);
      if (ws.some((w) => !(w >= 0 && w <= 100))) { toast("error", "Wind speeds: numbers from 0 to 100"); return; }
      const rows = [];
      for (const c of C.size ? C : [null]) for (const w of ws.length ? ws : [null]) for (const s of P.size ? P : [null]) {
        const E = { ...(w === null ? {} : { wind: { levels: w === 0 ? [] : [{ height_agl_m: 0, speed_m_s: w, from_deg: from }] } }), ...(s ? { site: siteChange(sites.find((a) => a.id === s)) } : {}) };
        const changes = { ...(c ? { flight: { configuration: c } } : {}), ...(Object.keys(E).length ? { environment: E } : {}) };
        rows.push({ id: uid(), name: words(changes).slice(0, 80), changes });
      }
      if (rowsOf().length + rows.length > 200) { toast("error", "The table takes up to 200 rows"); return; }
      putRows([...rowsOf(), ...rows], `${rows.length} row${rows.length === 1 ? "" : "s"} added`);
    } }] });
  }

  // ------------------------------------------------------------------ the sheet
  function renderTools() {
    const rows = rowsOf(), n = picked.size, busy = !!running;
    const can = [...picked].filter((id) => { const r = rows.find((x) => x.id === id); return r && r.result && r.result.summary; }).length;
    tools.replaceChildren(h("button.btn", { type: "button", id: "fl-sim-add", onclick: () => edit(null) }, icon("plus"), "Add row"),
      h("button.btn", { type: "button", id: "fl-sim-combine", onclick: combine }, icon("table"), "Add combinations"),
      h("button.btn.primary", { type: "button", id: "fl-sim-run-all", disabled: busy || !rows.some((r) => r.status !== "up_to_date"), onclick: () => run(null) }, icon("play"), "Run all"),
      h("button.btn", { type: "button", id: "fl-sim-run-selected", disabled: busy || !n, onclick: () => run([...picked]) }, icon("play"), `Run selected (${n})`),
      h("button.btn", { type: "button", id: "fl-sim-compare", disabled: can < 2, title: can < 2 ? "Tick two rows that have results" : null, onclick: () => ctx.compare([...picked].filter((id) => rows.find((r) => r.id === id && r.result && r.result.summary)).map((id) => ({ kind: "row", id }))) }, icon("columns-2"), "Compare selected"),
      h("button.btn", { type: "button", id: "fl-sim-csv", disabled: !rows.length, onclick: csv }, icon("download"), "Export CSV"));
  }

  function render() {
    if (!ctx.x() || !ctx.st()) return;
    renderTools();
    const rows = rowsOf();
    if (!rows.length) {
      body.replaceChildren(emptyState({ iconName: "table", text: "No simulations yet. Add a row for each motor, wind or launch site you want to compare; the project itself stays as it is.", action: "Add row", onAction: () => edit(null), secondary: "Add combinations", onSecondary: combine }));
      return;
    }
    const all = h("input", { type: "checkbox", id: "fl-sim-all", "aria-label": "Select every row", checked: rows.every((r) => picked.has(r.id)) });
    all.addEventListener("change", () => { for (const r of rows) if (all.checked) picked.add(r.id); else picked.delete(r.id); render(); });
    const line = (r) => {
      const [t, ic, tone] = STATUS[r.status], sm = (r.result || {}).summary, er = (r.result || {}).error;
      const c = h("input", { type: "checkbox", id: `fl-sim-pick-${r.id}`, "aria-label": `Select ${r.name}`, checked: picked.has(r.id) });
      c.addEventListener("change", () => { if (c.checked) picked.add(r.id); else picked.delete(r.id); renderTools(); });
      return h("tr", { dataset: { row: r.id, status: r.status } }, h("td", c), h("th", { scope: "row" }, r.name, h("div.small.muted", words(r.changes || {}))),
        h("td", h(`span.badge.${tone}`, { dataset: { status: r.status } }, icon(ic), h("span", t)), er ? h("div.small.warn-text", `${er.message}${er.fix ? `. ${er.fix}` : ""}`) : null),
        COLS.map(([k, , kind]) => h("td.right", sm ? num(sm[k], kind) : "—")),
        h("td", h("div.fl-row-tools", h("button.icon-btn", { type: "button", "aria-label": `Run ${r.name}`, disabled: !!running, onclick: () => run([r.id]) }, icon("play")), h("button.icon-btn", { type: "button", "aria-label": `Change ${r.name}`, onclick: () => edit(r) }, icon("settings")),
          h("button.icon-btn", { type: "button", "aria-label": `Copy ${r.name}`, onclick: () => putRows([...rows, { id: uid(), name: `${r.name.slice(0, 73)} (copy)`, changes: r.changes || {} }], "Row copied") }, icon("copy")),
          h("button.icon-btn", { type: "button", "aria-label": `Delete ${r.name}`, onclick: () => putRows(rows.filter((x) => x.id !== r.id), "Row deleted (Undo brings it back)") }, icon("trash")))));
    };
    body.replaceChildren(h("div.table-scroll.fl-sim-scroll", { tabindex: "0", role: "region", "aria-label": "Simulations" }, h("table.fl-sim-table", { id: "fl-sim-table" },
      h("thead", h("tr", h("th", all), h("th", { scope: "col" }, "Name"), h("th", { scope: "col" }, "Status"), COLS.map(([, t]) => h("th.right", { scope: "col" }, t)), h("th", { scope: "col" }, "Actions"))), h("tbody", rows.map(line)))));
  }

  return { render, run, csv, edit, combine, putRows, picked, words };
}
