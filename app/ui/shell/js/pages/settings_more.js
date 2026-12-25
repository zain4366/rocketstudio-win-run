// The sections of Settings that are more than rows of controls (T25; ADR-025): libraries and data folder (SET-05), Online data (SET-06), GPU
// (SET-07), Reports (SET-08), Safety checks (SET-09, stored with the open project), Plugins (FLT-16, UX-SE2), AI agents (API-04, UX-SE3),
// Shortcuts (SH-07) and Advanced. Each function gives the elements of its section; the page is settings.js. The sidecar holds and checks
// every value; nothing is computed here.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { prefs } from "../prefs.js";
import { segmented } from "../components/inputs.js";
import { card } from "../components/card.js";
import { progress } from "../components/feedback.js";
import { modal, confirm } from "../components/modal.js";
import { toast, toastError } from "../components/toast.js";
import { shell, setLastAction } from "../shell.js";
import { project, onProject, refresh } from "../project.js";
import { autosaveText, onAutosave, offerRows, autosave, look as lookAutosave } from "../recovery.js";
import { onAgent } from "../agent.js";
import * as keys from "../shortcuts.js";
import { settings, row, auto } from "./settings.js";

const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const facts = (rows, id) => h("dl.inspector-dl", { id: id || null }, rows.flatMap(([k, v]) => [h("dt", k), h("dd", v)]));
const size = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : n >= 1e3 ? `${Math.round(n / 1e3)} kB` : `${n} B`);
const when = (utc) => (utc ? String(utc).replace("T", " ").replace(/(\.\d+)?Z$/, " UTC") : "never");
const copy = (text, what) => navigator.clipboard.writeText(text).then(() => setLastAction(`${what} copied`)).catch(() => toast("info", "The clipboard is not available", { message: text }));
const pathLine = (p) => h("span.set-path", h("span.mono", p), h("button.icon-btn", { type: "button", "aria-label": "Copy the path", title: "Copy the path", onclick: () => copy(p, "Path") }, icon("copy")));

// ------------------------------------------------------------------ Libraries & data folder (SET-05)
function libraries({ exportFile, importFile }) {
  const host = h("div.set-stack", { id: "set-folders" });
  async function render() {
    let r;
    try { r = await api.get("/v1/folders"); } catch (e) { put(host, h("p", "The folders cannot be read: ", e.message)); return; }
    const to = h("input.text-field", { type: "text", id: "set-folder-to", spellcheck: "false", placeholder: "Full path of an empty folder", "aria-label": "New data folder" });
    const move = async () => {
      const t = to.value.trim();
      if (!t) { to.focus(); return; }
      if (!await confirm({ title: "Move the data folder", confirmLabel: "Copy and use it", danger: false, message: `Everything is copied to ${t}. The app uses the new folder from its next start on. The files where they are now stay there until you remove them.` })) return;
      try { const m = await api.post("/v1/folders/move", { folder: t }); setLastAction("Data folder copied"); toast("success", `${m.copied} files copied`, { message: "Restart the app to use the new folder." }); render(); } catch (e) { toastError("The data folder was not moved", e); }
    };
    put(host, card({ title: "Data folder", collapsible: false, body: [
      row("data_folder", "Data folder", "Your libraries, settings and results are here. Project files are where you save them.", r.folder ? pathLine(r.folder) : h("span.muted", "none: this app was started without one"), true),
      r.moved_to ? h("p.small", { id: "set-folder-next" }, icon("info"), " From the next start on the app uses ", h("span.mono", r.moved_to), ".") : null,
      r.folder ? row("", "Move it", "To another disk, for example. An app on a USB stick keeps its data where you say.", h("div.set-move", to, h("button.btn", { type: "button", id: "set-folder-move", onclick: move }, icon("move-horizontal"), "Copy and use"),
        r.moved_to || r.folder !== r.standard ? h("button.btn", { type: "button", id: "set-folder-back", onclick: () => { to.value = r.standard; move(); } }, "Back to the standard folder") : null), true) : null] }),
    card({ title: "What is in it", collapsible: false, body: h("div", { dataset: { setting: "libraries" }, class: "set-row wide" }, h("table.set-table", { id: "set-libraries" },
      h("thead", h("tr", ["Library", "Files", "Size", "Place"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", r.libraries.map((l) => h("tr", { dataset: { library: l.id } }, h("th", { scope: "row" }, l.title), h("td.mono", String(l.files)), h("td.mono", size(l.bytes)), h("td", pathLine(l.path))))))) }),
    card({ title: "Settings file", collapsible: false, body: row("settings_file", "Export and import", "One file with every setting, for another computer or a colleague. An import never turns on Online data, plugins, a plugin's trust or the AI agents' server.",
      h("div.btn-row", h("button.btn", { type: "button", onclick: exportFile }, icon("download"), "Export settings"), h("button.btn", { type: "button", onclick: importFile }, icon("folder-open"), "Import settings"))) }));
  }
  render();
  return [host];
}

// ------------------------------------------------------------------ Online data (SET-06; T10, ADR-003, ADR-010): the master switch (OFF by
// default), the per-source Download button (only while ON), what is cached with its licences, and what was sent
const WEATHER = [["hrrr", "HRRR forecast (USA)"], ["gfs", "GFS forecast (worldwide)"], ["era5", "ERA5 reanalysis (past days)"], ["sounding", "Balloon soundings"], ["terrain", "Terrain height"]];

/** What the installer brought of ThrustCurve.org's database (MOT-07), as the Motor Library says it too. */
function included(b) {
  if (!b || !b.records) return "This copy of the app includes no ThrustCurve.org motors.";
  return `${b.records} ThrustCurve.org motors are included in the app (snapshot ${String(b.snapshot_utc || "").slice(0, 10)}, with ThrustCurve.org's permission); ${b.shown ? "a download replaces them" : "your own download replaces them"}.`;
}

function onlineData() {
  const host = h("div.online-data", { id: "set-online-panel" });
  let jobTimer = null;
  async function render() {
    let s;
    try { s = await api.get("/v1/online/status"); } catch (e) { put(host, h("p", "Online data status unavailable: ", e.message)); return; }
    const sw = segmented({ label: "Online data", options: [["off", "Off"], ["on", "On"]], value: s.enabled ? "on" : "off", onChange: async (v) => {
      try { await api.put("/v1/online/settings", { enabled: v === "on" }); setLastAction(`Online data ${v === "on" ? "on" : "off"}`); } catch (e) { toastError("Could not change Online data", e); }
      render();
    } });
    sw.id = "set-online";
    const tc = s.sources.thrustcurve || {}, wx = WEATHER.map(([k, t]) => [k, t, s.sources[k] || { files: 0, bytes: 0 }]), wxFiles = wx.reduce((n, [, , x]) => n + x.files, 0);
    const lic = Object.entries(tc.licence_counts || {}).map(([k, n]) => `${k} ${n}`).join(", ") || "—";
    const dlBtn = s.enabled ? h("button.btn.primary", { type: "button", id: "set-online-download", onclick: async () => {
      try {
        const r = await api.post("/v1/online/download", { button: "thrustcurve.download" });
        setLastAction("Download started from the button");
        watch(r.job_id);
      } catch (e) { toastError("The download did not start", e); }
    } }, icon("download"), s.buttons["thrustcurve.download"].label) : null;
    const clear = (source, id, files) => h("button.btn", { type: "button", id, disabled: files ? null : true, onclick: async () => {
      try { await api.post("/v1/online/clear-cache", { source }); setLastAction("Downloaded files removed"); render(); } catch (e) { toastError("Could not remove the files", e); }
    } }, icon("trash"), "Remove downloaded files");
    const log = s.net_log || {};
    put(host,
      card({ title: "Online data", collapsible: false, body: [
        row("online", "Online data", s.note, sw),
        h("p.small", s.enabled ? "On: the Download buttons below, in the Motor Library and on the Flight page are shown. Nothing is sent until you press one."
          : "Off: the app sends nothing off this computer, and no Download button is shown.")] }),
      card({ title: "ThrustCurve.org motor files", collapsible: false, body: h("div", { dataset: { setting: "sources" } },
        facts([["Host", s.buttons["thrustcurve.download"].hosts.join(", ")], ["Downloaded files", String(tc.files || 0)], ["Size", size(tc.bytes || 0)], ["Last download", when(tc.last_download_utc)], ["Licences", lic]]),
        h("p.small.muted", "Each file keeps the licence its contributor chose. Public Domain and Free Usage files may be shared under their licence; Other and Unknown are for your own use."),
        h("p.small.muted", { id: "set-online-included" }, included(tc.bundled)),
        h("div.btn-row", dlBtn, clear("thrustcurve", "set-online-clear", tc.files)), h("div#set-online-job")) }),
      card({ title: "Weather and terrain", collapsible: false, body: [h("table.set-table", { id: "set-weather" }, h("thead", h("tr", ["Source", "Host", "Files", "Size", "Last download"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", wx.map(([k, t, x]) => { const b = Object.values(s.buttons).find((y) => y.label && y.hosts && sourceOf(s.buttons, y) === k); return h("tr", { dataset: { source: k } }, h("th", { scope: "row" }, t), h("td.mono", b ? b.hosts.join(", ") : "—"), h("td.mono", String(x.files)), h("td.mono", size(x.bytes || 0)), h("td", when(x.last_download_utc))); }))),
      h("p.small.muted", "A download needs a place and a time, so its buttons are on the Flight page, beside the wind."), h("div.btn-row", h("a.btn", { href: "#/flight" }, icon("trending-up"), "Open the Flight page"), clear("weather", "set-weather-clear", wxFiles))] }),
      card({ title: "What was sent", collapsible: false, body: facts([["Requests", String(log.requests || 0)], ["Hosts", (log.hosts || []).join(", ") || "none"], ["Bytes sent", String(log.bytes_sent || 0)],
        ["Bytes received", String(log.bytes_received || 0)], ["Last request", when(log.last_utc)]], "set-online-log") }));
  }
  const sourceOf = (buttons, b) => { const id = Object.keys(buttons).find((k) => buttons[k] === b) || ""; return id === "terrain.dem" ? "terrain" : id.split(".")[1]; };
  function watch(jobId) {
    clearInterval(jobTimer);
    const bar = progress({ label: "Downloading from ThrustCurve.org", onCancel: () => api.del(`/v1/jobs/${jobId}`).catch(() => {}) });
    const r0 = document.getElementById("set-online-job");
    if (r0) r0.replaceChildren(bar);
    jobTimer = setInterval(async () => {
      try {
        const j = await api.get(`/v1/jobs/${jobId}`);
        bar.update({ fraction: j.progress, message: j.message });
        if (["done", "failed", "cancelled"].includes(j.state)) {
          clearInterval(jobTimer);
          if (j.state === "failed") toast("error", "The download failed; nothing was stored", j.error || {});
          if (j.state === "done") toast("success", "ThrustCurve.org files downloaded", { message: `${j.result.files} files with their licences` });
          render();
        }
      } catch (_) { /* next tick */ }
    }, 500);
  }
  render();
  return [host];
}

// ------------------------------------------------------------------ GPU (SET-07)
function gpu() {
  const table = h("div", { id: "set-gpus" });
  api.get("/v1/gpus").then((r) => put(table, r.gpus.length ? h("table.set-table", h("thead", h("tr", ["Graphics card", "Memory", "Driver"].map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", r.gpus.map((g) => h("tr", h("th", { scope: "row" }, g.name), h("td.mono", g.memory_bytes ? size(g.memory_bytes) : "—"), h("td.mono", g.driver || "—"))))) : h("p.muted", "The system names no graphics card.")))
    .catch((e) => put(table, h("p", e.message)));
  const used = h("p.small", { id: "set-gpu-used" }, `In use now: ${shell.gpu.label || "none"}`);
  settings.controls.add({ key: "gpu.preference", el: used, show: () => setTimeout(() => { used.textContent = `In use now: ${shell.gpu.label || "none"}`; }, 600) });
  return [card({ title: "Graphics card", collapsible: false, body: [auto("gpu", "gpu.preference", { id: "set-gpu", segmented: true }), used, table] }),
    card({ title: "Flow fields", subtitle: "The flow field solver arrives in a later version; this is kept for it", collapsible: false, body: auto("gpu_memory", "gpu.memory_percent", { id: "set-gpu-memory" }) })];
}

// ------------------------------------------------------------------ Reports (SET-08)
const LOGO_BYTES = 500000;

function reports() {
  const logo = h("div.set-logo"), file = h("input", { type: "file", id: "set-logo-file", accept: "image/png,image/jpeg", hidden: true, "aria-hidden": "true", tabindex: "-1" });
  file.addEventListener("change", () => {
    const f = file.files[0];
    file.value = "";
    if (!f) return;
    if (f.size > LOGO_BYTES) { toast("error", "That picture is too large", { message: `A logo has at most ${LOGO_BYTES / 1000} kB; this one has ${size(f.size)}.` }); return; }
    const rd = new FileReader();
    rd.onload = () => settings.set({ "report_defaults.logo": String(rd.result) }, "Logo stored").catch(() => {});
    rd.readAsDataURL(f);
  });
  const show = (v) => put(logo, v ? h("img", { src: v, alt: "Your logo", id: "set-logo-img" }) : h("span.muted.small", "No logo"), h("button.btn", { type: "button", id: "set-logo-pick", onclick: () => file.click() }, icon("image"), "Choose a picture"),
    v ? h("button.btn", { type: "button", id: "set-logo-none", onclick: () => settings.set({ "report_defaults.logo": "" }, "Logo removed").catch(() => {}) }, icon("trash"), "Remove") : null, file);
  settings.controls.add({ key: "report_defaults.logo", el: logo, show });
  show(settings.value("report_defaults.logo"));
  const secs = h("div.set-sections", { id: "set-report-sections" });
  let kinds = [];
  const drawSections = () => {
    const open = new Set([...secs.querySelectorAll("details[open]")].map((d) => d.dataset.kind)), all = settings.value("report_defaults.sections") || {};
    put(secs, kinds.filter((k) => k.sections.length > 1).map((k) => {
      const on = new Set(all[k.id] || k.sections.map((s) => s.id));
      const save = (s, yes) => {
        const next = k.sections.map((x) => x.id).filter((x) => (x === s ? yes : on.has(x))), v = { ...all };
        if (!next.length) { toast("error", "A report needs at least one section"); drawSections(); return; }
        if (next.length === k.sections.length) delete v[k.id]; else v[k.id] = next;
        settings.set({ "report_defaults.sections": v }, `${k.title}: ${next.length} of ${k.sections.length} sections`).catch(() => {});
      };
      return h("details", { dataset: { kind: k.id }, open: open.has(k.id) || null }, h("summary", k.title, h("span.muted.small", ` ${on.size} of ${k.sections.length} sections`)),
        h("div.set-checks", k.sections.map((s) => h("label.check", h("input", { type: "checkbox", id: `set-sec-${k.id}-${s.id}`, checked: on.has(s.id) || null, onchange: (e) => save(s.id, e.target.checked) }), s.title))));
    }));
  };
  settings.controls.add({ key: "report_defaults.sections", el: secs, show: drawSections });
  api.get("/v1/reports/kinds").then((r) => { kinds = r.kinds; drawSections(); }).catch(() => {});
  return [h("p.small.set-lead", "New projects start with these; each project can change them on the Reports page."),
    card({ title: "First page", collapsible: false, body: [auto("report_defaults", "report_defaults.author", { id: "set-report-author" }), auto("report_defaults", "report_defaults.organisation", { id: "set-report-organisation" }),
      row("report_defaults", "Logo", settings.rows.get("report_defaults.logo").what, logo)] }),
    card({ title: "Pages", collapsible: false, body: [auto("report_page", "report_defaults.page_size", { id: "set-report-page" }), row("report_page", "Sections", settings.rows.get("report_defaults.sections").what, secs, true)] })];
}

// ------------------------------------------------------------------ Safety checks
// SET-09 Safety checks (T14): the limits of every safety guideline (PLAN 8.8 defaults), each check on or off, saved with
// the open project (settings.safety, only what differs from the defaults). Structures & Recovery's Safety checks tab and
// the Rocket Designer's stability bar read them. The sidecar checks every value; the page compares nothing.
const LIMIT_FIELDS = {
  stability: [["min_cal", "Warn below", "cal"], ["max_cal", "Warn above", "cal"]], rail_exit: [["min_m_s", "At least", "m/s"]],
  thrust_weight: [["min", "At least", ""]], max_mach: [["warn_above", "Warn above (method change)", ""], ["ceiling", "Your ceiling", ""]],
  max_q: [["max_Pa", "At most", "Pa"]], main_descent: [["min_m_s", "From", "m/s"], ["max_m_s", "To", "m/s"]],
  drogue_descent: [["min_m_s", "From", "m/s"], ["max_m_s", "To", "m/s"]], landing_ke: [["max_J", "At most per part", "J"]],
  main_deploy_speed: [["max_m_s", "At most", "m/s"]], altitude_ceiling: [["max_m", "Site ceiling", "m"]], motor_class: [],
  core_mach: [["warn_above", "Caution above", ""], ["strong_above", "Strong warning above", ""]],       // SOL-15 (T21a): Solid Motor > Port flow
};

function safetyChecks() {
  const host = h("div.safety-limits", { id: "set-safety-panel" });
  let focus = null;                                    // the check whose "Edit limit" was pressed stays marked when the project says something new
  async function patch(body, what) {
    // refresh: pages that read a limit when they are shown (Solid Motor > Port flow, T21a) see that the project changed
    try { const r = await api.post("/v1/safety/limits", body); setLastAction(what); await render(r); await refresh(); }
    catch (e) { toastError("The limit was not changed", e.info || { message: e.message }); render(); }
  }
  async function render(given) {
    let L;
    try { L = given || await api.get("/v1/safety/limits"); } catch (e) { host.replaceChildren(h("p", "Safety limits unavailable: ", e.message)); return; }
    const asked = sessionStorage.getItem("rs-settings-focus");
    sessionStorage.removeItem("rs-settings-focus");
    if (asked) focus = asked;
    const rows = Object.keys(L.defaults).map((cid) => {
      const r = L.resolved[cid];
      const on = h("input", { type: "checkbox", id: `set-lim-${cid}-on`, checked: r.enabled });
      on.addEventListener("change", () => patch({ patch: { [cid]: { enabled: on.checked } } }, `${L.titles[cid]} ${on.checked ? "on" : "off"}`));
      const fields = (LIMIT_FIELDS[cid] || []).map(([f, label, unit]) => {
        const i = h("input.num-field", { id: `set-lim-${cid}-${f}`, type: "text", value: r[f] === null || r[f] === undefined ? "" : String(r[f]),
          placeholder: L.defaults[cid][f] === null ? "not set" : String(L.defaults[cid][f]), "aria-label": `${L.titles[cid]}: ${label}${unit ? ` (${unit})` : ""}` });
        i.addEventListener("change", () => {
          const t = i.value.trim();
          const v = t === "" ? null : Number(t);
          if (v !== null && !Number.isFinite(v)) { toast("error", "Enter a number (or leave it empty: not set)"); i.value = r[f] ?? ""; return; }
          patch({ patch: { [cid]: { [f]: v === null && L.defaults[cid][f] !== null ? L.defaults[cid][f] : v } } }, `${L.titles[cid]}: ${label} ${t || "not set"}`);
        });
        return h("label.inline-field", `${label}${unit ? ` (${unit})` : ""}`, i);
      });
      if (cid === "motor_class") {
        const lev = h("select.text-field", { id: "set-lim-motor_class-level", "aria-label": "Flyer's certification level" },
          h("option", { value: "" }, "Not chosen"), ...L.levels.map((x) => h("option", { value: x }, x === "none" ? "No certification" : x)));
        lev.value = r.level || "";
        lev.addEventListener("change", () => patch({ patch: { motor_class: { level: lev.value || null } } }, `Level ${lev.value || "not chosen"}`));
        const top = h("select.text-field", { id: "set-lim-motor_class-max_class", "aria-label": "Highest motor class" },
          h("option", { value: "" }, "From the level"), ...[...L.classes].map((c) => h("option", { value: c }, c)));
        top.value = r.max_class || "";
        top.addEventListener("change", () => patch({ patch: { motor_class: { max_class: top.value || null } } }, `Highest class ${top.value || "from the level"}`));
        fields.push(h("label.inline-field", "Level", lev), h("label.inline-field", "Highest class", top),
          h("span.muted.small", `By level: ${Object.entries(r.by_level).map(([k, v]) => `${k} ${v}`).join(", ")}. Check your organisation's current rules.`));
      }
      return h(`div.sl-row${focus === cid ? ".focus" : ""}`, { dataset: { check: cid } }, h("label", { for: on.id }, h("b", L.titles[cid])), h("span", on), h("div.sl-fields", fields));
    });
    const at = host.contains(document.activeElement) ? document.activeElement.id : "";
    host.replaceChildren(card({ title: "Safety checks and their limits", collapsible: false, body: h("div", { dataset: { setting: "safety" } },
      h("p.small", `${L.guidance}. The defaults are common guidelines; change them to your club's or competition's limits. `,
        `They are saved with the open project (${(project.status && project.status.name) || "Untitled"}); an empty field means not set.`),
      rows) }));
    const f = asked && host.querySelector(`[data-check="${focus}"] input, [data-check="${focus}"] select`);
    if (f) f.focus();
    else if (at) document.getElementById(at)?.focus({ preventScroll: true });          // the field the user went on to
  }
  render();
  onProject(() => { if (host.isConnected) render(); });
  return [host];
}

// ------------------------------------------------------------------ Plugins (FLT-16, UX-SE2)
const PSTATE = { trusted: ["Trusted", "circle-check", "success"], changed: ["Changed since you trusted it", "triangle-exclamation-point", "warning"], not_trusted: ["Not trusted", "circle-question-mark", "neutral"], refused: ["Cannot be used", "circle-x", "danger"] };

function plugins() {
  const host = h("div.set-stack", { id: "set-plugins" });
  let last = null;
  const act = async (path, body, what) => {
    try { const r = await api.post(`/v1/plugins/${path}`, body); if (what) setLastAction(what); render(r); return r; } catch (e) { toastError("That did not work", e); render(); return null; }
  };
  async function look(f) {
    let t;
    try { t = await api.get(`/v1/plugins/text?name=${encodeURIComponent(f.name)}`); } catch (e) { toastError("The file cannot be read", e); render(); return; }
    const trusted = f.state === "trusted" && f.sha256 === t.sha256;
    modal({ title: f.name, wide: true, label: `Plugin ${f.name}`, body: h("div.plugin-look", { id: "plugin-look", dataset: { sha: t.sha256 } },
      h("p.plugin-warn", icon("triangle-exclamation-point"), h("span", "A plugin runs with your rights: it can read your files. Trust it only if you know what this text does, or who wrote it.")),
      facts([["SHA-256", h("span.mono.wrap", t.sha256)], ["Takes part in", t.hooks.join(", ") || "nothing"], ["Values you can change", Object.entries(t.params).map(([k, v]) => `${k} = ${v}`).join(", ") || "none"], ...(t.problem ? [["Problem", t.problem]] : [])]),
      h("pre.plugin-text.mono", { tabindex: "0", "aria-label": `The text of ${f.name}` }, t.text)),
    actions: [{ label: "Close" }, ...(trusted ? [{ label: "Stop trusting it", onClick: () => act("untrust", { name: f.name }, `${f.name} is no longer trusted`) }]
      : t.problem ? [] : [{ label: "Trust exactly this text", danger: true, onClick: () => act("trust", { name: f.name, sha256: t.sha256 }, `${f.name} is trusted`) }])] });
  }
  async function render(given) {
    let r;
    try { r = given || await api.get("/v1/plugins"); } catch (e) { put(host, h("p", e.message)); return; }
    last = r;
    const sw = segmented({ label: "Plugins", options: [["off", "Off"], ["on", "On"]], value: r.on ? "on" : "off", onChange: (v) => act("enable", { on: v === "on" }, `Plugins ${v}`) });
    sw.id = "set-plugins-on";
    put(host, card({ title: "Python plugins", collapsible: false, body: [
      h("p.plugin-warn", icon("triangle-exclamation-point"), h("span", "A plugin is a program somebody wrote. It runs with your rights and can read your files. The app stops it from connecting to anything, from starting other programs and from writing outside its own folder, but a file written to do harm can get around that. Trust only files you understand.")),
      row("plugins", "Plugins", "With plugins off, a project that uses one does not fly.", sw),
      r.folder ? row("", "Plugins folder", "Put the .py file itself here; links and subfolders are not read.", pathLine(r.folder), true) : null,
      r.output ? row("", "What plugins write", "The only folder a plugin can write to.", pathLine(r.output), true) : null,
      auto("plugins_limit", "plugins.limit_s", { id: "set-plugins-limit" })] }),
    card({ title: "Files", subtitle: r.files.length ? `${r.files.length} in the folder` : "The folder is empty", collapsible: false, body: [
      h("ul.plugin-files", { id: "set-plugin-files" }, r.files.map((f) => {
        const [t, ic, tone] = PSTATE[f.state] || PSTATE.refused;
        return h("li.plugin-file", { dataset: { plugin: f.name, state: f.state } }, h("div.plugin-file-text", h("div.plugin-file-head", h("b.mono", f.name), h(`span.badge.${tone}`, icon(ic), h("span", t)), f.sha256 ? h("span.mono.small.muted", { title: f.sha256 }, f.sha256.slice(0, 12)) : null),
          h("p.small", f.problem || (f.what || "It does not say what it does.").split("\n\n")[0]), f.hooks.length ? h("p.small.muted", `Takes part in: ${f.hooks.join(", ")}`) : null),
        f.state === "refused" ? null : h("div.btn-row", h("button.btn", { type: "button", "aria-label": `Look at ${f.name}`, onclick: () => look(f) }, icon("eye"), f.state === "trusted" ? "Look at it" : "Look at it and trust it"),
          f.state === "trusted" || f.state === "changed" ? h("button.btn", { type: "button", "aria-label": `Stop trusting ${f.name}`, onclick: () => act("untrust", { name: f.name }, `${f.name} is no longer trusted`) }, "Stop trusting") : null));
      })),
      h("div.btn-row", h("button.btn", { type: "button", id: "set-plugins-examples", onclick: async () => { const x = await act("examples", {}, "Example plugins copied"); if (x) toast("success", x.copied.length ? `${x.copied.length} examples copied` : "The examples are in the folder already", { message: "Look at each one before you trust it." }); } }, icon("copy"), "Copy the examples into the folder"),
        h("button.btn", { type: "button", id: "set-plugins-again", onclick: () => render() }, icon("rotate-ccw"), "Read the folder again")),
      h("p.small.muted", "Which plugins take part in a flight is chosen on the Flight page.")] }),
    card({ title: "What a plugin can do", collapsible: false, body: h("dl.plugin-hooks", Object.entries(r.hooks).flatMap(([k, x]) => [h("dt.mono", x.signature), h("dd", x.what, " ", h("span.muted", x.gives), " ", h("span.muted", `Example: ${x.example}`), h("span", { hidden: true }, k))])) }));
  }
  render();
  const again = () => { if (!host.isConnected) { removeEventListener("focus", again); return; } if (last && !document.querySelector(".modal")) render(); };
  addEventListener("focus", again);                    // a file was changed in an editor meanwhile
  return [host];
}

// ------------------------------------------------------------------ AI agents (API-04, UX-SE3)
function agents() {
  const host = h("div.set-stack", { id: "set-agents" });
  let shownKey = false;
  const act = async (path, body, what) => { try { const r = await api.post(`/v1/agent/${path}`, body); setLastAction(what); render(r); } catch (e) { toastError("That did not work", e); render(); } };
  async function render(given) {
    let r;
    try { r = given || await api.get("/v1/agent"); } catch (e) { put(host, h("p", e.message)); return; }
    const sw = segmented({ label: "AI agents", options: [["off", "Off"], ["on", "On"]], value: r.on ? "on" : "off", onChange: (v) => act("switch", { on: v === "on" }, `Server for AI agents ${v}`) });
    sw.id = "set-mcp-on";
    const how = r.on ? JSON.stringify({ mcpServers: { rocket: { type: "http", url: r.url, headers: { Authorization: `Bearer ${shownKey ? r.key : "<key>"}` } } } }, null, 2) : "";
    put(host, card({ title: "Server for AI agents", collapsible: false, body: [
      row("mcp", "Server", "Lets an AI program on this computer open copies of your projects, solve and fly them (Model Context Protocol). It answers this computer only, and closes with the app.", sw),
      r.on ? [row("", "Address", null, h("span.set-path", h("span.mono#set-mcp-url", r.url), h("button.icon-btn", { type: "button", "aria-label": "Copy the address", onclick: () => copy(r.url, "Address") }, icon("copy"))), true),
        row("", "Key", "Every program needs it. Give it only to programs you use yourself.", h("span.set-path", h("span.mono.wrap#set-mcp-key", shownKey ? r.key : "•".repeat(24)),
          h("button.icon-btn", { type: "button", id: "set-mcp-show", "aria-label": shownKey ? "Hide the key" : "Show the key", onclick: () => { shownKey = !shownKey; render(r); } }, icon(shownKey ? "eye-off" : "eye")),
          h("button.icon-btn", { type: "button", "aria-label": "Copy the key", onclick: () => copy(r.key, "Key") }, icon("copy")),
          h("button.btn", { type: "button", id: "set-mcp-newkey", onclick: async () => { if (await confirm({ title: "Make a new key", confirmLabel: "Make a new key", danger: false, message: "Every program that uses the old key is shut out until you give it the new one." })) act("key", {}, "New key made"); } }, icon("rotate-ccw"), "New key")), true),
        h("details.set-how", h("summary", "How to connect a program"), h("p.small", "Programs that speak the Model Context Protocol take an entry like this in their settings:"), h("pre.mono.small", { id: "set-mcp-config" }, how),
          h("button.btn", { type: "button", onclick: () => copy(how.replace("<key>", r.key), "Entry") }, icon("copy"), "Copy the entry with the key"))] : null] }),
    card({ title: "What an agent may do", collapsible: false, body: [h("p.small", "An agent works on its own copies, never on the project in your window. It never gets a propellant's formulation."),
      h("ul.agent-tools", { id: "set-mcp-tools" }, r.tools.map((t) => h("li", { dataset: { tool: t.name } }, icon(t.asks ? "circle-question-mark" : "check"), h("span", t.title), h("span.muted.small", t.asks ? "asks you every time" : "allowed while the server is on"))))] }),
    r.on ? card({ title: "What agents did", subtitle: `${r.calls} calls, ${r.refused} refused at the door`, collapsible: false, body: r.log.length ? h("table.set-table", { id: "set-mcp-log" }, h("thead", h("tr", ["Time", "Tool", "Took", "Result"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", r.log.map((x) => h("tr", h("td.mono", new Date(x.time * 1000).toLocaleTimeString("en-GB")), h("td.mono", x.tool), h("td.mono", `${x.seconds} s`), h("td", x.ok ? "done" : x.message || "refused"))))) : h("p.muted", "Nothing yet.") }) : null);
  }
  render();
  const off = onAgent(() => { if (!host.isConnected) off(); else render(); });
  return [host];
}

// ------------------------------------------------------------------ Shortcuts (SH-07)
function shortcuts({ reset }) {
  const host = h("div.set-stack", { id: "set-shortcuts" });
  const store = (id, v) => { const m = { ...(prefs.shortcuts || {}) }; if (v === null) delete m[id]; else m[id] = v; return settings.set({ shortcuts: m }, "Shortcut changed").catch(() => {}); };
  function render() {
    put(host, card({ title: "Keyboard shortcuts", collapsible: false, body: [
      h("p.small.muted", "Press Change, then the new keys. Esc leaves it as it was. Press ? anywhere for this list."),
      h("table.keys-table.set-keys", { dataset: { setting: "shortcuts" } }, h("thead", h("tr", ["Action", "Keys", ""].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", keys.listed().map((b) => {
          const now = keys.shownKeys(b), own = (prefs.shortcuts || {})[b.id] !== undefined;
          const say = h("kbd", now || "none"), msg = h("span.small.set-key-msg", { role: "status" });
          const change = h("button.btn.small", { type: "button", dataset: { change: b.id }, "aria-label": `Change the keys of: ${b.label}`, onclick: async () => {
            say.textContent = "Press the keys…";
            msg.textContent = "";
            change.disabled = true;
            const k = await keys.capture((t) => { say.textContent = t; });
            change.disabled = false;
            const no = k && keys.refusal(b.id, k);
            if (!k || no) { say.textContent = now || "none"; msg.textContent = no || ""; change.focus(); return; }
            await store(b.id, k === b.keys ? null : k);
            const again = host.querySelector(`[data-change="${b.id}"]`);
            if (again) again.focus();
          } }, "Change");
          return h("tr", { dataset: { action: b.id } }, h("td", b.label), h("td", say, msg), h("td", b.fixed ? h("span.small.muted", "always these") : h("div.btn-row", change,
            now ? h("button.btn.small", { type: "button", "aria-label": `Take away the shortcut of: ${b.label}`, onclick: () => store(b.id, "") }, "None") : null,
            own ? h("button.btn.small", { type: "button", "aria-label": `Give back ${b.keys} to: ${b.label}`, onclick: () => { const no = keys.refusal(b.id, b.keys); if (no) toast("error", no); else store(b.id, null); } }, "Reset") : null)));
        }))),
      h("div.btn-row", h("button.btn", { type: "button", id: "set-reset", onclick: () => reset("Shortcuts") }, icon("rotate-ccw"), "Reset section"))] }));
  }
  render();
  settings.controls.add({ key: "shortcuts", el: host, show: render });
  return [host];
}

// ------------------------------------------------------------------ Advanced
function advanced({ show }) {
  const auto_ = h("div", { id: "set-autosave" }), runs = h("div", { id: "set-runs" });
  const drawAuto = () => { const [t, more] = autosaveText(); put(auto_, h("p", h("b", t), ". ", more), autosave.offers.length ? [h("p.small", "Copies of projects that were not saved when the app closed:"), h("div.offers", offerRows(drawAuto))] : h("p.small.muted", "No copies are waiting.")); };
  drawAuto();
  lookAutosave().then(drawAuto);
  onAutosave(() => { if (auto_.isConnected && !auto_.contains(document.activeElement)) drawAuto(); });
  api.get("/v1/folders").then((r) => { const x = r.libraries.find((l) => l.id === "runs"); put(runs, h("span.mono", x && x.exists ? size(x.bytes) : "none yet")); }).catch(() => {});
  const all = async () => {
    if (!await confirm({ title: "Reset all settings", confirmLabel: "Reset all", message: "Every setting goes back to its default. Online data, plugins and the server for AI agents are switched off. Your libraries, projects and results stay." })) return;
    try {
      const names = [...document.querySelectorAll(".settings-nav button")].map((b) => b.textContent).filter((n) => n !== "Safety checks");       // those limits belong to the open project
      let r = null;
      for (const section of names) r = await api.post("/v1/settings/reset", { section });
      settings.take(r);
      setLastAction("All settings are back to the defaults");
      toast("success", "All settings are back to the defaults");
      show("Advanced");
    } catch (e) { toastError("Not everything was reset", e); }
  };
  return [card({ title: "Autosave", collapsible: false, body: row("autosave", "Autosave", "While a project has unsaved changes, a copy is kept within a minute of each change. Your own file is never touched. If the app closes before you save, the copy is offered at the next start.", auto_, true) }),
    card({ title: "This computer", collapsible: false, body: [
      row("cache", "Stored runs", "Every solve is kept with its inputs, so the same question is answered at once (Explorer & Provenance shows them).", runs),
      row("diagnostics", "Diagnostics", "Engines, logs and what to copy into a bug report.", h("a.btn", { href: "#/diagnostics" }, icon("bug"), "Open diagnostics")),
      row("", "Every part of the interface", "For checking a theme or a text size.", h("a.btn", { href: "#/gallery" }, icon("layers"), "Open the gallery"))] }),
    card({ title: "Start again", collapsible: false, body: row("reset_all", "Reset all settings", "Back to how the app was when you installed it.", h("button.btn.danger", { type: "button", id: "set-reset-all", onclick: all }, icon("rotate-ccw"), "Reset all settings")) })];
}

export const DRAW = { "Libraries & data folder": libraries, "Online data": onlineData, GPU: gpu, Reports: reports, "Safety checks": safetyChecks, Plugins: plugins, "AI agents": agents, Shortcuts: shortcuts, Advanced: advanced };

/** The page is shown again: these sections may have changed elsewhere meanwhile. */
export function visible(section, show) {
  if (["Libraries & data folder", "Online data", "Plugins", "AI agents", "Safety checks"].includes(section)) show(section);
}
