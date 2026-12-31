// The Explorer's Runs tab (T31; UX-EX1; EXP-01, EXP-02, EXP-03): the history of every solve, flight, Monte Carlo, flow and study as a table with filters, search, order and tags, and one run in
// detail in the inspector: what went in, what came out, the versions, how its design differs from the project now, "Restore this design" (one step to undo) and "Run again".
// The sidecar chooses, sorts and counts (GET /v1/explorer/runs, /run); the page only shows its answers.
import { debounce, h, icon } from "../dom.js";
import { openDrawer, setLastAction, followJob, shell } from "../shell.js";
import { card } from "../components/card.js";
import { emptyState } from "../components/feedback.js";
import { confirm, modal } from "../components/modal.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { refresh, project, undo } from "../project.js";
import { num } from "../format.js";
import { prefs } from "../prefs.js";
import { errText } from "./sheet.js";
import { kindOf } from "./optimize_common.js";

export const PAGE = 50;
export const put = (el, ...k) => el.replaceChildren(...k.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const STATUS_WORD = { solved: "solved", failed: "failed" };
const VERSION_WORD = { app: "App", git: "Code", python: "Python", rocketpy: "Flight engine", cea: "Thermochemistry", numpy: "NumPy", scipy: "SciPy", coolprop: "Fluid properties" };          // About names the libraries behind them

/** "31 Dec 2026, 19:54" in the computer's own time. */
export const when = (utc) => { const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(utc) ? utc : `${utc}Z`); return Number.isNaN(+d) ? String(utc)
  : d.toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }); };
const opts = (c) => (/max_q/.test(c.column || "") && prefs.unit_system === "SI" ? { overrides: { pressure: "kPa" } } : {});         // as the Flight page (ADR-015)
/** One number of a run as the table and the inspector show it. */
export const shownValue = (c) => (typeof c.value === "string" ? h("span", c.value) : c.value === null || c.value === undefined ? h("span.muted", "—") : typeof c.value === "boolean" ? h("span", c.value ? "yes" : "no")
  : c.kind ? num(...kindOf(c.value, c.kind), opts(c)) : h("span.mono", { dataset: { si: String(c.value) } }, Number.isInteger(c.value) ? String(c.value) : String(+c.value.toPrecision(6))));
const facts = (cells) => h("span.ex-facts", cells.map((c) => h("span.ex-fact", { dataset: { column: c.column } }, h("span.muted", `${c.label} `), shownValue(c))));

/** The filter both tabs share: {q, module, status, project, tag}. `changed` runs after every change. */
export function filterCard(changed) {
  const F = { q: "", module: "", status: "", project: "", tag: "" };
  const el = { q: h("input.text-field", { id: "ex-q", type: "search", placeholder: "Motor, project, tag or #12", "aria-label": "Search the runs", autocomplete: "off", spellcheck: "false" }) };
  const list = { module: "Type", status: "Result", project: "Project", tag: "Tag" };
  for (const [k, label] of Object.entries(list)) {
    el[k] = h("select.text-field", { id: `ex-${k}`, "aria-label": label });
    el[k].addEventListener("change", () => { F[k] = el[k].value; changed(); });
  }
  const soon = debounce(() => { if (F.q !== el.q.value.trim()) { F.q = el.q.value.trim(); changed(); } }, 220);
  el.q.addEventListener("input", soon);
  const clear = h("button.btn.small", { type: "button", id: "ex-clear", onclick: () => set({ q: "", module: "", status: "", project: "", tag: "" }) }, icon("x"), "Clear");
  const row = (k) => h("div.field", h("label.field-label", { for: `ex-${k}` }, k === "q" ? "Search" : list[k]), el[k]);
  const body = h("div.ex-filter", { id: "ex-filter" }, row("q"), h("div.op-pair", row("module"), row("status")), h("div.op-pair", row("project"), row("tag")), h("div.btn-row", clear));
  const options = (k, items, all) => { put(el[k], h("option", { value: "" }, all), items.map(([v, t]) => h("option", { value: v }, t))); if (F[k] && !items.some(([v]) => v === F[k])) el[k].append(h("option", { value: F[k] }, F[k]));
    el[k].value = F[k]; };
  function fill(t) {
    options("module", t.modules.map((m) => [m.id, `${m.label} (${m.runs})`]), "Every type");
    options("status", Object.entries(STATUS_WORD), "Every result");
    options("project", t.projects.map((x) => [x, x]), "Every project");
    options("tag", t.tags.map((x) => [x.tag, `${x.tag} (${x.runs})`]), "Every tag");
    clear.disabled = !active();
  }
  function set(p) { Object.assign(F, p); el.q.value = F.q; for (const k of Object.keys(list)) { if (F[k] && ![...el[k].options].some((o) => o.value === F[k])) el[k].append(h("option", { value: F[k] }, F[k])); el[k].value = F[k]; } changed(); }
  const active = () => Object.values(F).some(Boolean);
  return { el: card({ title: "Find runs", collapsible: false, body: [body] }), F, fill, set, active, given: () => Object.fromEntries(Object.entries(F).filter(([, v]) => v)) };
}

const query = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v !== null && v !== undefined)).toString();

/** One run in the inspector (both tabs open it), and what can be done with it. `changed(what)` runs when the history or the project changed. */
export function runInspector(changed) {
  let open = null, seq = 0;
  const act = { busy: false };

  async function show(id, { focus = true } = {}) {
    const k = ++seq;
    let r;
    try { r = await api.get(`/v1/explorer/run?id=${id}`); } catch (e) { toastError(`Run ${id} was not read`, e); return null; }
    if (k !== seq) return null;
    open = r;
    const a = document.activeElement;
    openDrawer("inspector", render(r));
    if (!focus && a && a.isConnected) requestAnimationFrame(() => requestAnimationFrame(() => a.focus({ preventScroll: true })));
    return r;
  }

  function render(r) {
    const again = r.rerun.how === "here";
    const say = h("div.ex-said", { id: "ex-said", "aria-live": "polite" });
    const restoreBtn = h("button.btn.primary", { type: "button", id: "ex-restore", disabled: r.same_design || null, onclick: () => restore(r) }, icon("rotate-ccw"), r.whole ? "Restore this design" : "Put its inputs back");
    const againBtn = h("button.btn", { type: "button", id: "ex-rerun", onclick: () => (again ? rerun(r, say) : go(r.rerun.page)) }, icon(again ? "refresh-cw" : "external-link"), again ? "Run again" : "Open its page");
    const dl = (id, cells) => h("dl.inspector-dl.ex-dl", { id }, cells.flatMap((c) => [h("dt", c.label), h("dd", shownValue(c))]));
    const long = (id, title, cells, open_) => (cells.length ? h("details.ex-part", { open: open_ || null }, h("summary", `${title} (${cells.length})`), dl(id, cells)) : null);
    const own = (c) => ({ ...c, label: c.label.replace(`${r.type} › `, "") });
    return h("div.inspector.ex-inspector", { id: "ex-inspector", dataset: { run: r.id } },
      h("h4.inspector-title", `${r.type}, run ${r.id}`),
      h("p.small.muted", `${when(r.created_utc)} · ${r.project || "no project name"}${r.duration_s !== null ? " · took " : ""}`, r.duration_s !== null ? num(r.duration_s, "time", { sig: 3 }) : null, r.kind === "rerun" ? " · a run again" : ""),
      r.error ? banner("error", `${r.error.message}${r.error.fix ? `. ${r.error.fix}` : ""}`) : null,
      h("div.btn-row", restoreBtn, againBtn),
      r.same_design ? h("p.small.muted", { id: "ex-same" }, "This is the design in the project now.") : null,
      again ? null : h("p.small.muted", { id: "ex-onpage" }, r.rerun.why),
      r.whole ? null : h("p.small.muted", { id: "ex-partial" }, `Made before the history kept whole designs. Only the inputs of ${r.type.toLowerCase()} can come back.`),
      say, tagEditor(r),
      r.same_design ? null : h("details.ex-part", { open: r.differences.length <= 12 || null }, h("summary", { id: "ex-diff-head" }, `Differs from the project now (${r.differences.length})`),
        r.differences.length ? h("table.ex-changes", { id: "ex-diff", "aria-label": "Inputs of this run that differ from the project now" }, h("thead", h("tr", h("th", { scope: "col" }, "Input"), h("th.right", { scope: "col" }, "This run"), h("th.right", { scope: "col" }, "Now"))),
          h("tbody", r.differences.slice(0, 60).map((d) => h("tr", { dataset: { column: d.column } }, h("th", { scope: "row" }, d.label), h("td.right", shownValue(d)), h("td.right", shownValue({ ...d, value: d.now })))))) : h("p.small.muted", "Only in data that has no single number, such as a curve or a table."),
        r.differences.length > 60 ? h("p.small.muted", `and ${r.differences.length - 60} more`) : null),
      long("ex-results", "Results", r.results.map(own), true), long("ex-inputs", "Inputs", r.inputs.map(own), false),
      r.warnings.length ? h("details.ex-part", h("summary", `Warnings (${r.warnings.length})`), h("ul.small", r.warnings.map((w) => h("li", w.message || String(w))))) : null,
      h("details.ex-part", { open: true }, h("summary", "Versions"), h("dl.inspector-dl.ex-dl", { id: "ex-versions" }, Object.entries(r.versions).flatMap(([k, v]) => [h("dt", VERSION_WORD[k] || k), h("dd.mono", String(v))]))));
  }

  function tagEditor(r) {
    const box = h("div.ex-tags", { id: "ex-tags" });
    const list = h("datalist", { id: "ex-tag-known" });
    const inp = h("input.text-field", { id: "ex-tag-new", type: "text", maxlength: "60", placeholder: "Add a tag", "aria-label": "Add a tag to this run", list: "ex-tag-known", autocomplete: "off" });
    const set = async (add, remove) => {
      try {
        const v = await api.post("/v1/explorer/tags", { runs: [r.id], add, remove });
        r.tags = v.tags[r.id] || [];
        draw();
        setLastAction(add.length ? `Tagged run ${r.id}: ${add[0]}` : `Tag removed from run ${r.id}: ${remove[0]}`);
        changed("tags");
        inp.focus();
      } catch (e) { toastError("The tag was not changed", e); }
    };
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && inp.value.trim()) { e.preventDefault(); const t = inp.value; inp.value = ""; set([t], []); } });
    const draw = () => put(box, r.tags.map((t) => h("span.ex-tag", t, h("button.icon-btn", { type: "button", "aria-label": `Remove the tag ${t}`, onclick: () => set([], [t]) }, icon("x")))), inp, list);
    draw();
    return box;
  }

  /** The stored design into the project; asks first when the run is from another project, or when unsaved work would go. */
  async function restore(r) {
    let into = "project";
    if (r.whole && !r.same_project) {
      into = await new Promise((resolve) => {
        let v = null;
        modal({ title: "This run is from another project", onClose: () => resolve(v),
          body: h("div", { id: "ex-other" }, h("p", `Run ${r.id} was made in “${r.project || "Untitled"}”. The open project is “${(project.status || {}).name || "Untitled"}”.`),
            h("p.muted", "Into the open project takes one step to undo. A new project replaces the one that is open.")),
          actions: [{ label: "Cancel" }, { label: "Open as a new project", onClick: () => { v = "new"; } }, { label: "Put it into the open project", primary: true, onClick: () => { v = "project"; } }] });
      });
      if (!into) return null;
      if (into === "new" && project.status && project.status.dirty
        && !await confirm({ title: "Leave unsaved changes?", message: "The open project has changes that are not saved. Opening the run as a new project drops them.", confirmLabel: "Open without saving" })) return null;
    }
    try {
      const v = await api.post("/v1/explorer/restore", { run: r.id, into });
      await refresh();
      const back = v.brought_back || [];
      const lines = v.into === "new" ? "Opened as a new project. Save it to keep it." : !v.changed ? "The project has this design already." : back.length ? `${back.length} ${back.length === 1 ? "result" : "results"} came back from the history. Undo takes it all back.` : "Undo takes it back.";
      toast("success", v.whole ? `The design of run ${r.id} is in the project` : `The inputs of run ${r.id} are in the project`, { message: lines });
      setLastAction(`Restored run ${r.id}`);
      changed("project");
      if (open && open.id === r.id) await show(r.id, { focus: false });
      const said = document.getElementById("ex-said");
      if (said && v.changed && v.into !== "new") put(said, banner("success", lines, { action: "Undo", onAction: async () => { await undo(); setLastAction("Undo"); changed("project"); await show(r.id, { focus: false }); } }));
      return v;
    } catch (e) { toastError(`Run ${r.id} was not restored`, e); return null; }
  }

  /** The stored inputs once more through today's engines (EXP-03). */
  async function rerun(r, say) {
    if (act.busy) return null;
    act.busy = true;
    try {
      const job = await jobs.start("explorer.rerun", { run: r.id }, "/v1/explorer/rerun");
      if (!shell.primaryJob || shell.primaryJob.finished) followJob(job, `Run ${r.id} again`);
      put(say, h("p.small.muted", "Running again with the stored inputs…"));
      await job.done;
      if (job.state !== "done") throw Object.assign(new Error((job.error || {}).message || job.state), { info: job.error, cancelled: job.state === "cancelled" });
      const v = job.result;
      const news = v.identical ? "The same numbers again." : v.engines_changed ? "Other numbers than before: the versions have changed since." : "Other numbers than before, with the same versions.";
      changed("runs");
      const said = document.getElementById("ex-said");
      if (said) put(said, banner(v.identical ? "success" : "warning", `${news} Kept as run ${v.run_id}.`, { action: `Open run ${v.run_id}`, onAction: () => show(v.run_id) }));
      return v;
    } catch (e) {
      const said = document.getElementById("ex-said");
      if (said) put(said, (e && e.cancelled) ? h("p.small.muted", "Cancelled.") : banner("error", errText(e)));
      return null;
    } finally { act.busy = false; }
  }
  const go = (page) => { location.hash = `#/${page}`; };
  return { show, restore, rerun, get run() { return open; }, forget: () => { open = null; } };
}

export function runsTab({ sheet, side, filter, inspector, go }) {
  const S = { t: null, rows: [], sort: "date", down: true, picked: new Set(), last: null, seq: 0 };
  const count = h("p.ex-count", { id: "ex-count", "aria-live": "polite" });
  const tools = h("div.btn-row.ex-tools", { id: "ex-tools" });
  const body = h("div", { id: "ex-body" });
  const more = h("div.btn-row", { id: "ex-more-row" });
  sheet.append(h("div.ex-bar", count, tools), body, more);
  const sortSel = h("select.text-field", { id: "ex-sort", "aria-label": "Order the runs by" });
  const dirBtn = h("button.btn.small", { type: "button", id: "ex-dir", onclick: () => { S.down = !S.down; load(); } });
  sortSel.addEventListener("change", () => { S.sort = sortSel.value; S.down = S.sort !== "module" && S.sort !== "project"; load(); });
  const csvBtn = h("button.btn", { type: "button", id: "ex-csv", onclick: () => csv() }, icon("download"), "Save the runs as CSV");
  side.append(card({ title: "Order", collapsible: false, body: [h("div.field", h("label.field-label", { for: "ex-sort" }, "Order by"), sortSel), h("div.btn-row", dirBtn)] }),
    card({ title: "Take it elsewhere", collapsible: false, body: [h("div.btn-row", csvBtn), h("p.small.muted", "The runs on show, one per line, with their inputs and results in SI units.")] }));

  const given = () => ({ ...filter.given(), sort: S.sort, down: S.down ? 1 : 0 });
  async function load({ keep = false } = {}) {
    const k = ++S.seq;
    let t;
    try { t = await api.get(`/v1/explorer/runs?${query({ ...given(), limit: keep ? Math.min(200, Math.max(PAGE, S.rows.length)) : PAGE })}`); } catch (e) {
      if (k !== S.seq) return;
      S.rows = [];
      put(body, banner("error", errText(e)));
      put(more); put(tools); put(count);
      return;
    }
    if (k !== S.seq) return;
    S.t = t;
    S.rows = t.rows;
    S.picked = new Set([...S.picked].filter((i) => keep && t.rows.some((r) => r.id === i)));
    filter.fill(t);
    render();
    if (t.unread) setTimeout(() => { if (k === S.seq && sheet.isConnected && !sheet.hidden) load({ keep: true }); }, 60);                   // a long history from before T31 is read in steps
  }
  async function next() {
    const k = S.seq;
    try {
      const t = await api.get(`/v1/explorer/runs?${query({ ...given(), limit: PAGE, offset: S.rows.length })}`);
      if (k !== S.seq) return;
      const have = new Set(S.rows.map((r) => r.id)), first = S.rows.length;
      S.rows.push(...t.rows.filter((r) => !have.has(r.id)));
      S.t = { ...t, rows: S.rows };
      render();
      const b = body.querySelectorAll("button.ex-open")[first];
      if (b) b.focus();
    } catch (e) { toastError("No more runs were read", e); }
  }

  function sorts() {
    const cols = new Map();
    if (filter.F.module) for (const r of S.rows) for (const c of r.results) cols.set(c.column, c.label);
    const all = [["date", "Date"], ["module", "Type"], ["project", "Project"], ["duration", "Time it took"], ...[...cols]];
    if (!all.some(([v]) => v === S.sort)) all.push([S.sort, S.sort]);
    put(sortSel, all.map(([v, t]) => h("option", { value: v }, t)));
    sortSel.value = S.sort;
    put(dirBtn, icon(S.down ? "arrow-down" : "arrow-up"), S.sort === "date" ? (S.down ? "Newest first" : "Oldest first") : S.sort === "module" || S.sort === "project" ? (S.down ? "Z to A" : "A to Z") : S.down ? "Largest first" : "Smallest first");
  }

  function head(label, key) {
    const on = S.sort === key;
    return h("th", { scope: "col", "aria-sort": on ? (S.down ? "descending" : "ascending") : "none" }, h("button.th-btn", { type: "button", dataset: { sort: key }, onclick: () => {
      if (on) S.down = !S.down; else { S.sort = key; S.down = key === "date"; }
      load();
      const again = () => { const b = body.querySelector(`button[data-sort="${key}"]`); if (b) b.focus(); };
      setTimeout(again, 120);
    } }, h("span", label), icon(on ? (S.down ? "arrow-down" : "arrow-up") : "arrow-up-down")));
  }

  function render() {
    const t = S.t;
    csvBtn.disabled = !t.total;
    sorts();
    if (!t.count) {
      put(count); put(tools); put(more);
      put(body, emptyState({ iconName: "archive", text: "No runs yet. Every solve, flight, Monte Carlo and flow is kept here with its inputs and versions.", action: "Run a flight", onAction: () => go("flight") }));
      body.firstChild.id = "ex-empty";
      return;
    }
    count.textContent = `${t.total === t.count ? `${t.count} ${t.count === 1 ? "run" : "runs"}` : `${t.total} of ${t.count} runs`}${t.unread ? ` · reading ${t.unread === 1000 ? "1000 or more" : t.unread} older ones` : ""}`;
    drawTools();
    if (!t.total) {
      put(more);
      put(body, emptyState({ iconName: "search", text: "No run fits the filter.", action: "Clear the filter", onAction: () => filter.set({ q: "", module: "", status: "", project: "", tag: "" }) }));
      body.firstChild.id = "ex-none";
      return;
    }
    const all = h("input", { type: "checkbox", id: "ex-all", "aria-label": "Choose every run in the table", checked: S.rows.every((r) => S.picked.has(r.id)) || null });
    all.addEventListener("change", () => { S.picked = new Set(all.checked ? S.rows.map((r) => r.id) : []); render(); document.getElementById("ex-all").focus(); });
    const now = inspector.run && inspector.run.id;
    put(body, h("div.table-scroll.ex-scroll", { tabindex: "0", role: "region", "aria-label": "Runs" }, h("table.ex-table", { id: "ex-table", "aria-label": "Runs", "aria-rowcount": String(t.total) },
      h("thead", h("tr", h("th", { scope: "col" }, all), head("Date", "date"), head("Type", "module"), h("th", { scope: "col" }, "Key inputs"), h("th", { scope: "col" }, "Key results"), head("Project", "project"), h("th", { scope: "col" }, "Versions"))),
      h("tbody", S.rows.map((r) => row(r, now))))));
    put(more, S.rows.length < t.total ? h("button.btn", { type: "button", id: "ex-more", onclick: () => next() }, icon("chevron-down"), `Show ${Math.min(PAGE, t.total - S.rows.length)} more`) : null,
      S.rows.length < t.total ? h("span.small.muted", `${S.rows.length} of ${t.total} shown`) : null);
  }

  function row(r, now) {
    const box = h("input", { type: "checkbox", "aria-label": `Choose run ${r.id}`, checked: S.picked.has(r.id) || null, dataset: { pick: r.id } });
    box.addEventListener("click", (e) => {
      if (e.shiftKey && S.last !== null) { const ids = S.rows.map((x) => x.id), [a, b] = [ids.indexOf(S.last), ids.indexOf(r.id)].sort((x, y) => x - y); if (a >= 0) for (const i of ids.slice(a, b + 1)) if (box.checked) S.picked.add(i); else S.picked.delete(i); }
      if (box.checked) S.picked.add(r.id); else S.picked.delete(r.id);
      S.last = r.id;
      if (e.shiftKey) render(); else drawTools();
    });
    const v = r.versions, engine = Object.entries(v).filter(([k]) => !["app", "python", "git", "numpy", "scipy", "pydantic"].includes(k)).map(([k, x]) => `${VERSION_WORD[k] || k} ${x}`);
    const tr = h("tr", { dataset: { run: r.id, module: r.module, status: r.status }, "aria-current": r.id === now ? "true" : null },
      h("td", box),
      h("td.ex-when", h("button.ex-open", { type: "button", "aria-label": `Open run ${r.id}: ${r.type}, ${when(r.created_utc)}`, onclick: () => open(r.id) }, when(r.created_utc)), h("span.small.muted", `#${r.id}${r.kind === "rerun" ? " · run again" : ""}`)),
      h("td", h("span", r.type), r.status === "failed" ? h("span.pill.error", icon("circle-x"), "failed") : null, r.tags.length ? h("span.ex-rowtags", r.tags.map((t) => h("button.ex-tag", { type: "button", "aria-label": `Show the runs tagged ${t}`, onclick: (e) => { e.stopPropagation(); filter.set({ tag: t }); } }, t))) : null),
      h("td", facts(r.inputs), h("span.small.muted.ex-narrow", [r.project, v.app && `App ${v.app}`, ...engine].filter(Boolean).join(", "))), h("td", r.error ? h("span.small.ex-error", r.error) : facts(r.results)),
      h("td", h("span", r.project || "—")), h("td.small", h("span", v.app ? `App ${v.app}` : "—"), engine.length ? h("span.muted", engine.join(", ")) : null));
    tr.addEventListener("click", (e) => { if (!e.target.closest("button, input, a")) open(r.id); });
    return tr;
  }

  async function open(id) {
    const r = await inspector.show(id);
    if (!r) return null;
    for (const tr of body.querySelectorAll("tr[data-run]")) if (+tr.dataset.run === id) tr.setAttribute("aria-current", "true"); else tr.removeAttribute("aria-current");
    return r;
  }

  function drawTools() {
    const n = S.picked.size;
    put(tools, n ? [h("span.small", { id: "ex-picked" }, `${n} chosen`), h("button.btn.small", { type: "button", id: "ex-tag-many", onclick: () => tagMany() }, icon("plus"), "Tag"),
      h("button.btn.small.danger", { type: "button", id: "ex-delete", onclick: () => remove() }, icon("trash"), "Delete")] : null);
    const all = document.getElementById("ex-all");
    if (all) all.checked = S.rows.length > 0 && S.rows.every((r) => S.picked.has(r.id));
  }
  function tagMany(runs = [...S.picked]) {
    const inp = h("input.text-field", { id: "ex-tag-many-name", type: "text", maxlength: "60", "aria-label": "Tag" });
    const m = modal({ title: `Tag ${runs.length} ${runs.length === 1 ? "run" : "runs"}`, body: h("div.field", h("label.field-label", { for: "ex-tag-many-name" }, "Tag"), inp),
      actions: [{ label: "Cancel" }, { label: "Add the tag", primary: true, close: false, onClick: async () => {
        try { await api.post("/v1/explorer/tags", { runs, add: [inp.value], remove: [] }); m.close(); setLastAction(`Tagged ${runs.length} runs: ${inp.value.trim()}`); filter.set({}); } catch (e) { toastError("The tag was not added", e); }
      } }] });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); m.el.querySelector(".btn.primary").click(); } });
    requestAnimationFrame(() => requestAnimationFrame(() => inp.focus()));
  }
  async function remove() {
    const runs = [...S.picked], n = runs.length;
    if (!await confirm({ title: `Delete ${n} ${n === 1 ? "run" : "runs"}?`, message: `The ${n === 1 ? "run leaves" : "runs leave"} the history for good, with the design, the results and the pictures of a sudden start kept there. The project itself does not change.`, confirmLabel: "Delete" })) return null;
    try {
      const v = await api.post("/v1/explorer/delete", { runs });
      S.picked.clear();
      if (inspector.run && runs.includes(inspector.run.id)) { inspector.forget(); openDrawer("inspector", h("p.muted", "That run was deleted.")); }
      setLastAction(`Deleted ${v.deleted} runs`);
      toast("success", `${v.deleted} ${v.deleted === 1 ? "run" : "runs"} deleted`);
      await load({ keep: true });
      return v;
    } catch (e) { toastError("Nothing was deleted", e); return null; }
  }
  async function csv() {
    try {
      const f = await api.post("/v1/explorer/csv", { filter: filter.given() });
      const r = await api.post("/v1/export/save", { filename: f.filename, text: f.text });
      toast("success", "Runs saved", { message: r.path });
      setLastAction(`Saved ${f.filename}`);
      return r;
    } catch (e) { toastError("The runs were not saved", e); return null; }
  }
  return { load, open, next, remove, csv, tagMany, state: S };
}
