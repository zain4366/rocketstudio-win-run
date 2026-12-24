// The open project as the sidecar reports it (SH-04 UI side; UX-X1, UX-X4, UX-S9). Solve states
// always come from the T5 stale graph in the sidecar (GET /v1/project/status); the UI only shows
// them. Every edit returns the new status, so dots and badges update in the same round trip.
import { api } from "./api.js";
import { PAGES } from "./nav.js";

export const project = { status: null, busy: false };
const subs = new Set();

export function onProject(fn) { subs.add(fn); if (project.status) fn(project.status); return () => subs.delete(fn); }

function set(st) {
  project.status = st;
  for (const fn of [...subs]) fn(st);
  return st;
}

export const refresh = () => api.get("/v1/project/status").then(set);
export const newProject = (name = "Untitled") => api.post("/v1/project/new", { name }).then(set);
export const openDemo = () => api.post("/v1/project/demo").then(set);
// T18: File > Open Example (SH-09) and Home's recent projects (HOME-02, UX-H4 minimal)
export const openExample = (id) => api.post("/v1/examples/open", { id }).then(set);
export const openRecent = (path) => api.post("/v1/recent/open", { path }).then(set);
export const openPath = (path) => api.post("/v1/project/open", { path }).then(set);
export const openText = (text, filename) => api.post("/v1/project/open", { text, filename }).then(set);
export const save = (path) => api.post("/v1/project/save", path ? { path } : {}).then(set);
export const setInput = (module, path, value) => api.post("/v1/project/inputs", { module, set: { [path]: value } }).then(set);
export const setMode = (mode) => api.post("/v1/project/settings", { mode }).then(set);
export const undo = () => api.post("/v1/project/undo").then(set);
export const redo = () => api.post("/v1/project/redo").then(set);
export const moduleData = (mid) => api.get(`/v1/project/module/${mid}`);

/** Solve state of a page: the worst state of its modules (failed > stale > unsolved > solved). */
const RANK = { failed: 4, stale: 3, unsolved: 2, absent: 1, solved: 0 };
export function pageState(modules) {
  const st = project.status;
  if (!st || !modules || !modules.length) return null;
  let best = null;
  for (const m of modules) {
    const s = (st.modules[m] && st.modules[m].status) || "absent";
    if (best === null || RANK[s] > RANK[best]) best = s;
  }
  return best;
}

/** T25 (FLT-16): the plugin marks of these modules' results, each once ("modified by plugin <name> <hash>"). */
export function marksOf(modules) {
  const st = project.status;
  return [...new Set((modules || []).flatMap((m) => (st && st.modules[m] && st.modules[m].marks) || []))];
}
/** The marks of the open page: they head every CSV that a plot or a table of it writes. */
export function pageMarks() {
  const p = PAGES[location.hash.replace(/^#\/?/, "").split("?")[0]];
  return marksOf(p && p.modules);
}
export const csvHead = () => pageMarks().map((m) => `# ${m}\n`).join("");

export const STATE_TEXT = { solved: "solved", stale: "stale", unsolved: "unsolved", failed: "error", absent: "not started", solving: "solving" };
