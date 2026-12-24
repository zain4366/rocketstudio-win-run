// Flight page, Python plugins (T25; FLT-16, UX-SE2, UX-C20): which of the files the user trusts take part in this flight, their values, and
// what they gave back. Switching plugins on, trusting a file and the time limit are in Settings, Plugins; the project keeps the names, the
// values and the hash of each file, so a flight with a changed file does not run. Everything shown comes from GET /v1/plugins.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { banner, toastError } from "../components/toast.js";
import { setLastAction } from "../shell.js";
import { refresh } from "../project.js";
import { openPage } from "../search.js";

const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const toSettings = (id, text) => h("button.btn", { type: "button", id, onclick: () => openPage("settings", "Plugins") }, icon("settings"), text);

/** The chooser in the left column. */
export function pluginChooser(host) {
  let st = null, seq = 0;
  async function save(rows, what) {
    try { st = await api.post("/v1/plugins/flight", { plugins: rows }); setLastAction(what); render(); await refresh(); } catch (e) { toastError("The plugins of this flight were not changed", e); load(); }
  }
  const rowsNow = () => st.flight.map(({ name, params }) => ({ name, ...(params ? { params } : {}) }));
  function value(f, used, k, dflt) {
    const id = `fl-pl-${f.name.replace(/\W/g, "_")}-${k}`, now = (used.params || {})[k] ?? dflt;
    const commit = (v) => save(rowsNow().map((r) => (r.name === f.name ? { ...r, params: { ...(r.params || {}), [k]: v } } : r)), `${f.name}: ${k} changed`);
    if (typeof dflt === "boolean") return h("label.check", h("input", { type: "checkbox", id, checked: now || null, onchange: (e) => commit(e.target.checked) }), k);
    const i = h("input", { class: typeof dflt === "number" ? "num-field" : "text-field", type: "text", id, value: String(now) }), msg = h("div.field-msg", { "aria-live": "polite" });
    i.addEventListener("change", () => {
      const t = i.value.trim(), v = typeof dflt === "number" ? Number(t.replace(",", ".")) : t;
      if (typeof dflt === "number" && (!t || !Number.isFinite(v))) { msg.className = "field-msg warn-text"; msg.textContent = "Enter a number"; i.setAttribute("aria-invalid", "true"); return; }
      commit(v);
    });
    return h("div.field", h("label.field-label", { for: id }, k), h("div.num-input", i), msg);
  }
  function render() {
    const used = new Map(st.flight.map((r) => [r.name, r])), files = st.files.filter((f) => f.state === "trusted" && f.hooks.length);
    const lost = st.flight.filter((r) => !r.ready);
    if (!st.on) {
      put(host, used.size ? banner("error", `This flight uses ${[...used.keys()].join(", ")}, and plugins are switched off: it does not run until you switch them on or take them out.`) : h("p.small.muted", "Python plugins are off. They let your own code steer the air brakes or change the wind, the drag or the thrust of a flight."),
        h("div.btn-row", toSettings("fl-plugins-settings", "Open Settings, Plugins"), used.size ? h("button.btn", { type: "button", id: "fl-plugins-none", onclick: () => save([], "Plugins taken out of the flight") }, "Fly without plugins") : null));
      return;
    }
    put(host, lost.map((r) => { const b = banner("error", `${r.name} has changed since you trusted it, or is missing. The flight does not run until you trust the new text or take it out.`); b.dataset.plugin = r.name; return b; }),
      files.map((f) => {
        const on = used.get(f.name), id = `fl-pl-${f.name.replace(/\W/g, "_")}`;
        return h("div.fl-plugin", { dataset: { plugin: f.name } }, h("label.check", h("input", { type: "checkbox", id, checked: !!on || null, onchange: (e) => save(e.target.checked ? [...rowsNow(), { name: f.name }] : rowsNow().filter((r) => r.name !== f.name), `${f.name} ${e.target.checked ? "takes part" : "taken out"}`) }), h("b.mono", f.name)),
          h("p.small.muted", (f.what || "").split("\n\n")[0], ` Takes part in: ${f.hooks.join(", ")}.`), on ? h("div.fl-plugin-values", Object.entries(f.params).map(([k, v]) => value(f, on, k, v))) : null);
      }),
      lost.map((r) => h("div.btn-row", h("button.btn", { type: "button", onclick: () => save(rowsNow().filter((x) => x.name !== r.name), `${r.name} taken out`) }, `Take ${r.name} out`))),
      files.length ? h("p.small.muted", "A flight with a plugin says so on every card, badge, export and report.") : h("p.small.muted", "You trust no plugin yet."),
      h("div.btn-row", toSettings("fl-plugins-settings", "Look at the plugins folder")));
  }
  async function load() {
    const my = ++seq;
    try { const r = await api.get("/v1/plugins"); if (my !== seq) return; st = r; render(); } catch (e) { put(host, banner("error", e.message)); }
  }
  return { load, state: () => st };
}

/** What the plugins of a flight gave back, on the Summary tab: their own numbers, their notes and the files they wrote. */
export function pluginResults(list) {
  return (list || []).map((p) => h("div.fl-plugin-out", { dataset: { plugin: p.name } }, h("div", h("b.mono", p.name), h("span.mono.small.muted", { title: p.sha256 }, ` ${p.sha256.slice(0, 12)}`), h("span.small.muted", ` ${Object.entries(p.calls || {}).map(([k, n]) => `${k}: ${n} call${n === 1 ? "" : "s"}`).join(", ")}`)),
    Object.keys(p.results || {}).length ? h("dl.inspector-dl", Object.entries(p.results).flatMap(([k, v]) => [h("dt", k), h("dd.mono", text(v))])) : null,
    (p.log || []).length ? h("details.small", h("summary", `${p.log.length} notes`), h("pre.mono.small", p.log.join("\n"))) : null,
    (p.files || []).length ? h("p.small.muted", `Files written: ${p.files.join(", ")} (Settings, Plugins names the folder)`) : null,
    (p.refused || []).length ? banner("warning", `Stopped from: ${p.refused.map((r) => `${r.what} ${r.detail}`).join("; ")}`) : null));
}
function text(v) {
  if (v && typeof v === "object") return `${text(v.value)}${v.unit ? ` ${v.unit}` : ""}`;
  return typeof v === "number" ? (Math.abs(v) >= 1e6 || (v !== 0 && Math.abs(v) < 1e-3) ? v.toExponential(3) : String(Number(v.toPrecision(5)))) : String(v);
}
