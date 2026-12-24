// SH-08 on the page (T25, UX-S10): when the last copy of an unsaved project was made (status bar), the question at start when an earlier run
// closed without saving, and one last copy when the window goes. The copying itself is the sidecar's (core/autosave.py).
import { h, icon } from "./dom.js";
import { api } from "./api.js";
import { modal } from "./components/modal.js";
import { toastError } from "./components/toast.js";
import { project, refresh, onProject } from "./project.js";

export const autosave = { on: false, last: null, error: null, offers: [] };
const subs = new Set();
export const onAutosave = (fn) => subs.add(fn);
let asked = false;

const at = (utc, day = false) => {
  const d = new Date(utc);
  return d.toLocaleString("en-GB", { hour: "2-digit", minute: "2-digit", ...(day || d.toDateString() !== new Date().toDateString() ? { day: "numeric", month: "short" } : {}) });
};

/** The status bar's words. */
export function autosaveText() {
  if (!autosave.on) return ["Autosave off", "This app was started without a data folder"];
  if (autosave.error) return ["Autosave failed", autosave.error];
  if (autosave.last) return [`Copy made ${at(autosave.last)}`, "The project has unsaved changes. A copy of it is kept in case the app closes before you save."];
  return ["Autosave on", project.status && project.status.dirty ? "A copy is made within a minute of a change" : "No unsaved changes. A copy is made within a minute of a change."];
}

/** The copy's state, from its own route or from the status that the shell asks for anyway (shell.js pollEngines): no polling of its own. */
export function take(s) {
  const before = JSON.stringify([autosave.on, autosave.last, autosave.error]);
  Object.assign(autosave, { on: s.on, last: s.last_utc, error: s.error });
  if (s.offers) autosave.offers = s.offers;
  if (before !== JSON.stringify([autosave.on, autosave.last, autosave.error])) for (const fn of subs) fn();
}

export const look = () => api.get("/v1/autosave").then(take).catch(() => {});

/** The copies that were left behind, as rows with their three answers (the question at start; Settings, Advanced). */
export function offerRows(onDone = () => {}) {
  return autosave.offers.map((o) => {
    const row = h("div.offer", { dataset: { offer: o.id } },
      h("div.offer-text", h("b", o.name || "Untitled"), h("span.small.muted", `Copy made ${at(o.saved_utc, true)}. ${o.path ? `Project file: ${o.path}` : "The project was never saved to a file."}`),
        o.file_newer ? h("span.small.offer-warn", icon("triangle-exclamation-point"), "The project file was saved after this copy was made: it may hold newer work.") : null),
      h("div.btn-row",
        h("button.btn.primary", { type: "button", onclick: async () => {
          try { await api.post("/v1/autosave/open", { id: o.id }); await refresh(); await look(); onDone("opened", o); } catch (e) { toastError("The copy did not open", e); }
        } }, icon("folder-open"), "Open the copy"),
        h("button.btn", { type: "button", onclick: async () => {
          try { take(await api.post("/v1/autosave/discard", { id: o.id })); row.remove(); onDone("discarded", o); } catch (e) { toastError("The copy was not removed", e); }
        } }, icon("trash"), "Discard")));
    return row;
  });
}

function ask() {
  asked = true;
  const n = autosave.offers.length;
  const dlg = modal({ title: "The app closed without saving", label: "Recovery", body: h("div.recovery", { id: "recovery" },
    h("p", n > 1 ? `Unsaved work of ${n} projects was kept. Opening a copy never changes the project file: save it when you have looked at it.` : "Unsaved work was kept. Opening the copy never changes the project file: save it when you have looked at it."),
    h("div.offers", offerRows((what) => { if (what === "opened" || !autosave.offers.length) dlg.close(); }))),
  actions: [{ label: "Decide later" }] });
}

export function start() {
  look().then(() => { if (autosave.offers.length && !asked) ask(); });
  onProject(() => { setTimeout(look, 300); });
  // the window closes, or goes to sleep behind others: the copy is written now, not at the next tick
  const last = () => { if (project.status && project.status.dirty) fetch("/v1/autosave/write", { method: "POST", keepalive: true, credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {}); };
  window.addEventListener("pagehide", last);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") last(); });
}
