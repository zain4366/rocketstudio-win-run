// Diagnostics (QA-03): engine state, local crash log, paths, "Copy diagnostic info". Home and Settings, which this file held until T25, are
// pages/home.js, pages/settings.js and pages/settings_more.js.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { ENGINE_LABELS } from "../nav.js";
import { prefs } from "../prefs.js";
import { card } from "../components/card.js";
import { toast, toastError } from "../components/toast.js";
import { shell, setLastAction } from "../shell.js";

export function diagnosticsPage() {
  const body = h("div.page-pad");
  async function render() {
    let d;
    try { d = await api.get("/v1/diagnostics"); } catch (e) { body.replaceChildren(h("p", "Diagnostics unavailable: ", e.message)); return; }
    let crashes = [];
    try { crashes = (await api.get("/v1/diagnostics/crashes?limit=20")).crashes; } catch (_) { /* shown empty */ }
    const engRows = Object.entries(d.engines).map(([k, e]) => h("tr", h("th", { scope: "row" }, ENGINE_LABELS[k] || k), h("td", e.state),
      h("td.mono", e.ready_after_spawn_s ? `${e.ready_after_spawn_s.toFixed(2)} s` : "—"), h("td", e.error ? `${e.error.message} ${e.error.fix || ""}` : "")));
    engRows.push(h("tr", h("th", { scope: "row" }, "GPU"), h("td", shell.gpu.state), h("td"), h("td", shell.gpu.label)));
    body.replaceChildren(
      h("h1.page-title", "Diagnostics"),
      h("div.hero-row", h("button.btn.primary#copy-diag", { type: "button", onclick: copyDiag }, icon("clipboard"), "Copy diagnostic info"),
        h("button.btn", { type: "button", onclick: render }, icon("rotate-ccw"), "Refresh"),
        h("a.btn", { href: "#/gallery" }, icon("layers"), "UI gallery")),
      card({ title: "Engines", collapsible: false, body: h("table.diag-table", h("thead", h("tr", h("th", "Engine"), h("th", "State"), h("th", "Ready after"), h("th", "Details"))), h("tbody", engRows)) }),
      card({ title: "Local crash log", subtitle: d.paths.crash_log || "in memory", collapsible: false,
        body: crashes.length ? h("ul.cred-list", crashes.slice().reverse().map((c) => h("li", h("span.mono.muted", c.logged_utc), ` ${c.source}: ${c.message}`)))
          : h("p.muted", "No crashes recorded. Crash records stay on this computer.") }),
      card({ title: "Paths", collapsible: false, body: h("dl.inspector-dl", Object.entries(d.paths).flatMap(([k, v]) => [h("dt", k), h("dd.mono", v || "—")])) }),
      card({ title: "Network", collapsible: false, body: h("p", d.network) }));
  }
  async function copyDiag() {
    try {
      const d = await api.get("/v1/diagnostics");
      d.ui = { userAgent: navigator.userAgent, viewport: `${innerWidth}x${innerHeight}`, dpr: devicePixelRatio, gpu: shell.gpu, page: location.hash,
        prefs: { theme: prefs.theme, zoom: prefs.zoom, units: prefs.unit_system }, page_switch_ms: shell.switchSamples.slice(-20) };
      d.crashes = (await api.get("/v1/diagnostics/crashes?limit=20")).crashes;
      const text = JSON.stringify(d, null, 1);
      window.__lastDiagnostic = text;
      try { await navigator.clipboard.writeText(text); } catch (_) { /* fall back to the export */ }
      toast("success", "Diagnostic info copied", { message: "Paste it into a bug report. Nothing was sent anywhere." });
      setLastAction("Diagnostic info copied");
    } catch (e) { toastError("Could not collect diagnostic info", e); }
  }
  return { el: body, copy: copyDiag, onVisible: (on) => on && render() };
}
