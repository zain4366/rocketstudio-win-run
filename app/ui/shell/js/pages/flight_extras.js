// Flight page input cards of T23 (UI_SPEC 5.12 UX-F1): the launch-site library with the magnetic declination (FLT-20), the weather and
// terrain download buttons (FLT-02), the turning Earth (FLT-08), air brakes with a control law (FLT-07) and the sensors of the data export
// (FLT-21). Everything shown comes from GET /v1/flight/extras; a download starts only when its button is pressed (ADR-003): the buttons
// are greyed while Online data is off, without a site position, or where a source has no data, and the reason is written under them.
import { h, icon, debounce } from "../dom.js";
import { segmented } from "../components/inputs.js";
import { dataTable } from "../components/table.js";
import { progress } from "../components/feedback.js";
import { confirm, modal } from "../components/modal.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import * as jobs from "../jobs.js";
import { refresh } from "../project.js";
import { setLastAction } from "../shell.js";

export const errText = (e) => { const i = (e && e.info) || e || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };
const err = (what, e) => toastError(what, e && e.info ? e : { message: String((e && e.message) || e) });

/** A plain number field: {label, id, value, min, max, unit, blank (text when empty is allowed), onCommit(v | null)}. */
export function plainField({ label, id, value, min, max, unit = "", blank = null, onCommit }) {
  const i = h("input.num-field", { id, type: "text", inputmode: "decimal", value: value === null || value === undefined ? "" : String(value), placeholder: blank || "" });
  const msg = h("div.field-msg.muted", { "aria-live": "polite" }, `${min} to ${max}${unit ? ` ${unit}` : ""}${blank ? `; empty: ${blank}` : ""}`);
  const rule = msg.textContent;
  i.addEventListener("change", () => {
    const t = i.value.trim().replace(",", ".");
    const v = t === "" ? null : Number(t);
    if ((v === null && blank === null) || (v !== null && !(v >= min && v <= max))) { msg.className = "field-msg warn-text"; msg.textContent = `Enter ${rule}`; i.setAttribute("aria-invalid", "true"); return; }
    msg.className = "field-msg muted"; msg.textContent = rule; i.removeAttribute("aria-invalid");
    onCommit(v);
  });
  return h("div.field", h("label.field-label", { for: id }, unit ? `${label} (${unit})` : label), h("div.num-input", i), msg);
}

export function check(label, id, on, onChange) {
  const c = h("input", { type: "checkbox", id, checked: !!on });
  c.addEventListener("change", () => onChange(c.checked));
  return h("label.check", c, label);
}

export function select(label, id, value, options, onChange) {
  const s = h("select.text-field", { id }, options.map(([v, t]) => h("option", { value: v }, t)));
  s.value = value === null || value === undefined ? "" : String(value);
  s.addEventListener("change", () => onChange(s.value));
  return h("div.field", h("label.field-label", { for: id }, label), s);
}

/** Runs a job with a cancellable progress bar in `host`; resolves the finished handle (or null when it did not start). */
export async function runJob(host, { kind, params = {}, route = null, label }) {
  try {
    const hd = await jobs.start(kind, params, route);
    const bar = progress({ label, onCancel: () => hd.cancel() });
    host.replaceChildren(bar);
    hd.onUpdate((j) => bar.update({ fraction: j.fraction, etaS: j.eta, message: j.message }));
    await hd.done;
    host.replaceChildren();
    if (hd.state === "failed") toast("error", `${label} failed`, hd.error || {});
    setLastAction(`${label}: ${hd.state}`);
    return hd;
  } catch (e) { host.replaceChildren(); err(`${label} did not start`, e); return null; }
}

/** ctx: {st(), x(), reload(), post(path, body, what), putEnv(fn, what), putInputs(patch, what)} of the Flight page. */
export function flightExtras(ctx) {
  const host = { sites: h("div", { id: "fl-sites" }), online: h("div", { id: "fl-online" }), earth: h("div", { id: "fl-earth" }), brakes: h("div", { id: "fl-brakes" }), sensors: h("div", { id: "fl-avionics" }) };
  const job = h("div", { id: "fl-online-job", "aria-live": "polite" });
  const note = h("div", { id: "fl-online-note", "aria-live": "polite" });
  let chosen = "";

  async function act(path, body, what) {
    try { const r = await api.post(path, body); await refresh(); await ctx.reload(); setLastAction(what); return r; } catch (e) { err(`${what}: not done`, e); return null; }
  }

  // ------------------------------------------------------------------ FLT-20 launch sites and declination
  function renderSites() {
    const x = ctx.x(), site = x.site || {};
    const same = (a) => a.latitude_deg === site.latitude_deg && a.longitude_deg === site.longitude_deg;
    const now = x.sites.find((a) => same(a) && (!site.name || a.name === site.name));
    chosen = now ? now.id : x.sites.some((a) => a.id === chosen) ? chosen : "";
    const sel = select("Stored launch sites", "fl-site-list", chosen, [["", x.sites.length ? "Choose a site" : "No stored site yet"], ...x.sites.map((a) => [a.id, a.name])], (v) => {
      chosen = v;
      if (v) act("/v1/flight/sites/use", { id: v }, "Launch site chosen");
    });
    const name = h("input.text-field", { id: "fl-site-name", type: "text", maxlength: "80", value: site.name || (now && now.name) || "", placeholder: "e.g. Club field", "aria-label": "Name of this launch site" });
    const save = h("button.btn.small", { type: "button", id: "fl-site-save", onclick: async () => {
      if (!name.value.trim()) { toast("error", "Give the site a name first"); name.focus(); return; }
      if (site.latitude_deg === null || site.latitude_deg === undefined || site.longitude_deg === null || site.longitude_deg === undefined) { toast("error", "Enter the latitude and longitude first"); return; }
      const old = x.sites.find((a) => a.name === name.value.trim());
      const r = await act("/v1/flight/sites/save", { site: { ...(old ? { id: old.id } : {}), name: name.value.trim(), latitude_deg: site.latitude_deg, longitude_deg: site.longitude_deg, elevation_m: site.elevation_m,
        ceiling_agl_m: site.ceiling_agl_m || null, field_boundary_m: site.field_boundary_m || null } }, "Launch site stored");
      if (r) { chosen = r.site.id; await act("/v1/flight/sites/use", { id: r.site.id }, "Launch site stored"); }
    } }, icon("save"), "Store this site");
    const del = h("button.btn.small", { type: "button", id: "fl-site-remove", disabled: !chosen, onclick: async () => {
      const a = x.sites.find((q) => q.id === chosen);
      if (a && await confirm({ title: "Remove launch site", message: `Remove "${a.name}" from the stored sites? The project keeps its own copy of the position.`, confirmLabel: "Remove" })) { chosen = ""; act("/v1/flight/sites/remove", { id: a.id }, "Launch site removed"); }
    } }, icon("trash"), "Remove");
    const d = x.declination;
    const dec = !d ? h("p.muted.small", { id: "fl-declination" }, "Magnetic declination: enter the latitude and longitude.")
      : d.error ? h("p.warn-text.small", { id: "fl-declination" }, `Magnetic declination: ${d.error}`)
        : h("p.small", { id: "fl-declination", dataset: { deg: String(d.declination_deg) } }, `Magnetic declination ${Math.abs(d.declination_deg).toFixed(1)}° ${d.declination_deg < 0 ? "West" : "East"}: a compass reads ${compass(ctx.st().environment.rail.heading_deg, d.declination_deg)}° when the rail points to the heading set below. `,
          h("span.muted", `${x.magnetic_model.name}, valid ${x.magnetic_model.valid.join(" to ")}.`));
    host.sites.replaceChildren(...[x.sites_error ? banner("warning", errText(x.sites_error)) : null, sel, h("div.field", h("label.field-label", { for: "fl-site-name" }, "Name of this site"), name), h("div.btn-row", save, del), dec,
      h("p.muted.small", "Stored on this computer for every project: position, height, ceiling and field boundary.")].filter(Boolean));
  }
  const compass = (heading, dec) => ((((heading - dec) % 360) + 360) % 360).toFixed(1);

  // ------------------------------------------------------------------ FLT-02 download buttons and what was downloaded
  function renderOnline() {
    const x = ctx.x(), d = x.downloads, site = x.site || {};
    const rows = d.sources.map((s) => h("div.fl-source", { dataset: { source: s.id, ready: s.ready ? "1" : "0" } },
      h("button.btn.small", { type: "button", id: `fl-dl-${s.id}`, disabled: !s.ready, "aria-describedby": `fl-dl-${s.id}-why`, onclick: () => download(s, site) }, icon("download"), s.label),
      h("p.small.muted", { id: `fl-dl-${s.id}-why` }, s.ready ? `${s.about} ${s.size}. From ${s.hosts.join(", ")}.` : d.online ? s.why_not : "Download first: Online data is off.")));
    const list = d.entries.map((e) => (e.error ? h("div.fl-entry", h("span", `${e.id}: ${e.error}`), h("button.btn.small", { type: "button", onclick: () => act("/v1/flight/weather/remove", { id: e.id }, "Download removed") }, icon("trash"), "Remove"))
      : h("div.fl-entry", { dataset: { entry: e.id, source: e.source } }, h("div", h("strong", e.title), h("div.small.muted", [e.valid_utc ? `for ${String(e.valid_utc).replace("T", " ").slice(0, 16)} UTC` : null, `${Number(e.lat).toFixed(3)}, ${Number(e.lon).toFixed(3)}`,
        e.source === "terrain" ? [" · ground ", num(e.elevation_m, "altitude")] : `${e.levels} levels`, e.licence].filter(Boolean).flatMap((q, i) => (i ? [" · ", q] : [q])))),
      h("div.btn-row", h("button.btn.small", { type: "button", dataset: { act: "use" }, onclick: () => apply(e) }, icon("check"), e.source === "terrain" ? "Use this height" : "Use this weather"),
        h("button.icon-btn", { type: "button", "aria-label": `Remove ${e.title}`, onclick: () => act("/v1/flight/weather/remove", { id: e.id }, "Download removed") }, icon("trash"))))));
    host.online.replaceChildren(h("div.field-label", "Download for this site and time"),
      d.online ? h("p.small.muted", "Each button asks its own server once, when you press it. The answer is kept on this computer and used without a connection.")
        : h("p.small.fl-offline", { id: "fl-offline-note" }, icon("wifi-off"), " Online data is off: nothing leaves this computer. ", h("a", { href: "#/settings" }, "Turn it on in Settings, Online data"), " to use these buttons."),
      ...rows, job, note, h("div.field-label", "Downloaded"), ...(list.length ? list : [h("p.small.muted", { id: "fl-no-entries" }, "Nothing downloaded yet.")]));
  }

  async function download(s, site) {
    note.replaceChildren();
    const when = site.date_utc && ["hrrr", "gfs", "era5", "sounding"].includes(s.id) ? { valid_utc: site.date_utc } : {};
    const hd = await runJob(job, { kind: "weather.download", route: "/v1/online/download", label: `Download: ${s.label}`,
      params: { button: s.button, params: { latitude_deg: site.latitude_deg, longitude_deg: site.longitude_deg, elevation_m: site.elevation_m, ...when } } });
    if (hd && hd.state === "failed") note.replaceChildren(banner("error", errText(hd.error || {})));
    await ctx.reload();
    return hd;
  }

  async function apply(e) {
    const r = await act("/v1/flight/weather/apply", { id: e.id }, e.source === "terrain" ? "Ground height set" : `Weather used: ${e.title}`);
    if (r) note.replaceChildren(...(r.warnings || []).map((w) => banner("warning", w)));
  }

  // ------------------------------------------------------------------ FLT-08 Earth, FLT-07 air brakes, FLT-21 sensors
  // Edits wait for each other and each is laid over what the project holds by then: leaving a text box and choosing from a list at once are two edits
  let turn = Promise.resolve();
  const sub = (k, patch, what) => {
    turn = turn.catch(() => null).then(() => { const now = (ctx.st().inputs || {})[k] || {}; return ctx.putInputs({ [k]: { ...now, ...(typeof patch === "function" ? patch(now) : patch) } }, what); });
    return turn;
  };

  function renderEarth() {
    const on = ((ctx.st().inputs || {}).earth || ctx.x().defaults.earth).rotation !== false;
    const lat = (ctx.x().site || {}).latitude_deg;
    host.earth.replaceChildren(h("div.field-label", "Earth"), check("The Earth turns (Coriolis effect)", "fl-earth-rotation", on, (v) => sub("earth", { rotation: v }, v ? "Earth rotation on" : "Earth rotation off")),
      h("p.muted.small", lat === null || lat === undefined ? "It needs the site's latitude; without one the effect is that of the equator." : `At latitude ${lat}°. 6-DOF flights only; the drift is small below a few kilometres.`));
  }

  function renderBrakes() {
    const st = ctx.st(), given = (st.inputs || {}).air_brakes || {}, D = ctx.x().defaults.air_brakes;
    const b = { ...D, ...given, law: { ...D.law, ...(given.law || {}) } };
    const law = (patch, what) => sub("air_brakes", (now) => ({ law: { ...(now.law || {}), ...patch } }), what);
    const put = (k, what = "Air brakes changed") => (v) => sub("air_brakes", { [k]: v }, what);
    const engine = ((st.inputs_resolved || {}).engine || "6dof");
    const r = ctx.x().air_brakes;
    const kids = [h("div.field-label", "Air brakes"), check("Air brakes fitted", "fl-ab-on", b.enabled, (v) => sub("air_brakes", { enabled: v }, v ? "Air brakes on" : "Air brakes off"))];
    if (b.enabled) {
      if (engine !== "6dof") kids.push(banner("warning", "Air brakes fly only in the 6-DOF engine."));
      kids.push(plainField({ label: "Cd added when fully open", id: "fl-ab-cd", value: b.cd_full, min: 0, max: 20, onCommit: put("cd_full") }),
        plainField({ label: "Reference area", id: "fl-ab-area", value: b.reference_area_m2, min: 0.000001, max: 100, unit: "m²", blank: "the rocket's", onCommit: put("reference_area_m2") }),
        plainField({ label: "Fastest change of opening", id: "fl-ab-rate", value: b.max_rate_per_s, min: 0.01, max: 100, unit: "1/s", onCommit: put("max_rate_per_s") }),
        plainField({ label: "Controller rate", id: "fl-ab-hz", value: b.rate_hz, min: 1, max: 200, unit: "Hz", onCommit: put("rate_hz") }),
        plainField({ label: "Stay closed above Mach", id: "fl-ab-mach", value: b.max_mach, min: 0.01, max: 10, blank: "no limit", onCommit: put("max_mach") }),
        select("Control law", "fl-ab-law", b.law.kind, [["target_apogee", "Reach a target apogee"], ["deploy_at", "Open above a height"], ["expression", "Formula"]], (v) => law({ kind: v }, "Control law changed")));
      if (b.law.kind === "target_apogee") kids.push(plainField({ label: "Target apogee AGL", id: "fl-ab-target", value: b.law.target_agl_m, min: 1, max: 200000, unit: "m", blank: "brakes stay closed", onCommit: (v) => law({ target_agl_m: v }, "Target apogee changed") }));
      if (b.law.kind === "deploy_at") kids.push(plainField({ label: "Open above height AGL", id: "fl-ab-alt", value: b.law.altitude_agl_m, min: 0, max: 200000, unit: "m", onCommit: (v) => law({ altitude_agl_m: v }, "Opening height changed") }),
        plainField({ label: "Opening", id: "fl-ab-dep", value: b.law.deployment, min: 0, max: 1, onCommit: (v) => law({ deployment: v }, "Opening changed") }));
      if (b.law.kind === "expression") kids.push(...formula(b.law.expression, law));
      if (r) kids.push(h("p.small", { id: "fl-ab-result" }, `Last flight: opened to ${(100 * r.max_deployment).toFixed(0)} % at most.`));
    }
    kids.push(h("p.muted.small", "Closed until burnout and once the rocket falls. With no target or formula they stay closed."));
    host.brakes.replaceChildren(...kids);
  }

  function formula(text, law) {
    const i = h("input.text-field.mono", { id: "fl-ab-expr", type: "text", maxlength: "300", value: text || "", placeholder: "(apogee - 600*m) / (50*m)" });
    const msg = h("div.field-msg", { id: "fl-ab-expr-msg", "aria-live": "polite" });
    let good = false;
    const test = async () => {
      if (!i.value.trim()) { msg.textContent = ""; good = true; return; }
      try { const r = await api.post("/v1/flight/airbrakes/check", { expression: i.value }); good = r.ok; msg.className = `field-msg ${r.ok ? "ok-text" : "warn-text"}`; msg.textContent = r.ok ? "This formula can be flown." : r.problem; } catch (e) { good = false; msg.textContent = errText(e); }
    };
    i.addEventListener("input", debounce(test, 200));
    i.addEventListener("change", async () => { await test(); if (good) law({ expression: i.value.trim() }, "Formula changed"); });
    return [h("div.field", h("label.field-label", { for: "fl-ab-expr" }, "Opening from 0 to 1"), i, msg),
      h("p.muted.small", "Names: t, altitude, altitude_asl, vz, speed, mach, dynamic_pressure, deployment, apogee (predicted), and the units m, s, Pa.")];
  }

  /** FLT-21: the sensors of the exported file; the settings are the project's, the export flies the solved flight again. */
  function openSensors(anchorHost) {
    sensorsDialog({ title: "Sensor data of this flight", text: "Flies the solved flight again with these sensors on board and writes what they would have logged as a CSV file: to test flight software, or to try a log reader.", action: "Save CSV",
      defaults: ctx.x().defaults.avionics, inputs: ctx.st().inputs || {}, onGo: async (given, changed) => {
        if (changed && !await ctx.putInputs({ avionics: given }, "Export sensors changed")) return;
        const hd = await runJob(anchorHost, { kind: "flight.avionics", params: {}, label: "Sensor data" });
        if (hd && hd.state === "done" && hd.result) anchorHost.replaceChildren(h("p.small.ok-text", { id: "fl-avionics-saved", dataset: { rows: String(hd.result.rows), path: hd.result.path || "" } }, `Saved ${hd.result.rows} rows to ${hd.result.path}.`), ...(hd.result.notes || []).map((n) => h("p.small.muted", n)));
      } });
  }

  function render() {
    if (!ctx.x() || !ctx.st()) return;
    renderSites(); renderOnline(); renderEarth(); renderBrakes();
  }

  return { host, render, openSensors, download, apply };
}

const SENSORS = [["accelerometer", "Accelerometer", "m/s²"], ["gyroscope", "Gyroscope", "rad/s"], ["barometer", "Barometer", "Pa"], ["gnss", "GNSS", "m"]];

/** The sensors on board (FLT-21): the Flight page's export and the bench's stream (T30a) have the same ones. onGo(given, changed): the settings to store, and whether they are other than before. */
export function sensorsDialog({ title, text, action, defaults, inputs, onGo }) {
  const was = inputs.avionics || {}, given = JSON.parse(JSON.stringify(was));
  const c = { ...defaults, ...was, ...Object.fromEntries(SENSORS.map(([k]) => [k, { ...defaults[k], ...(was[k] || {}) }])) };
  const set = (k, f, v) => { if (k) given[k] = { ...(given[k] || {}), [f]: v }; else given[f] = v; };
  const cell = (k, f, lab, lo, hi) => {
    const i = h("input.num-field", { type: "text", inputmode: "decimal", id: `fl-av-${k}-${f}`, value: String(c[k][f]), "aria-label": lab });
    i.addEventListener("change", () => { const v = Number(i.value.replace(",", ".")); if (i.value.trim() !== "" && v >= lo && v <= hi) { set(k, f, v); i.removeAttribute("aria-invalid"); } else { i.setAttribute("aria-invalid", "true"); toast("error", `${lab}: enter ${lo} to ${hi}`); } });
    return h("td", i);
  };
  const rows = SENSORS.map(([k, t, u]) => h("tr", h("th", { scope: "row" }, check(t, `fl-av-${k}-on`, c[k].enabled, (v) => set(k, "enabled", v))), cell(k, "rate_hz", `${t} rate, Hz`, 0.1, k === "gnss" ? 100 : 2000), cell(k, "noise_sd", `${t} noise, ${u}`, 0, 100000),
    cell(k, "bias", `${t} offset, ${u}`, -100000, 100000), cell(k, "resolution", `${t} resolution, ${u}`, 0, 10000), h("td.muted", u)));
  const seed = h("input.num-field", { type: "text", inputmode: "numeric", id: "fl-av-seed", value: String(c.seed), "aria-label": "Noise seed" });
  seed.addEventListener("change", () => { const v = Number(seed.value); if (Number.isInteger(v) && v >= 0 && v < 2 ** 31) set(null, "seed", v); else seed.value = String(c.seed); });
  modal({ title, wide: true, body: [h("p", text),
    h("table.mapping-table", { id: "fl-av-table" }, h("thead", h("tr", ["Sensor", "Rate (Hz)", "Noise (standard deviation)", "Offset", "Resolution", "Unit"].map((t) => h("th", { scope: "col" }, t)))), h("tbody", rows)),
    h("div.field.inline", h("label.field-label", { for: "fl-av-seed" }, "Noise seed (same seed, same file)"), seed)],
  actions: [{ label: "Cancel" }, { label: action, primary: true, onClick: () => onGo(given, JSON.stringify(given) !== JSON.stringify(was)) }] });
}

/** FLT-05: what separated, lit and came down, as a table under the events (staged flights only). */
export function stagingTable(staging) {
  const rows = (staging.burns || []).map((b) => ({ what: `${b.name} burns`, t: b.t_ignition_s, t1: b.t_burnout_s, note: b.designation || "" }))
    .concat((staging.parts || []).map((p) => ({ what: `${p.name} separates`, t: p.t_separation_s, t1: p.landing.t_s, note: `on the ground after ${Number(p.landing.t_s - p.t_separation_s).toFixed(1)} s, ${p.how || "estimate"}` })))
    .sort((a, b) => a.t - b.t);
  return dataTable({ id: "fl-staging", label: "Stages", height: 170, filename: "stages.csv", rows,
    columns: [{ key: "what", label: "Stage", width: 210 }, { key: "t", label: "From", unit: "s", numeric: true, sig: 4 }, { key: "t1", label: "To", unit: "s", numeric: true, sig: 4 }, { key: "note", label: "Note", width: 260 }] });
}
