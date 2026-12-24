// Reports page (T17; UI_SPEC 5.16 UX-RP1, RP2, RP3; RPT-01 solid motor, flight and design review; RPT-06 flight card; EXP-04 design
// diff). The T6 layout: the builder on the left (UX-RP1: report kind, the checklist of sections in the order they print, drag or
// arrow keys to reorder, cover fields, page size), the live preview on the right (UX-RP2: the PDF's pages with thumbnails),
// Export PDF in the top bar and on the page (UX-RP3: vector plots, tables split by row, footer with project, report and page x/y).
// The sidecar builds the PDF (reportlab, ADR-017) from the solved results and returns its document model; the page computes and
// formats nothing. A report that quotes a stale or unsolved module says so and names it (stale propagation).
import { h, icon, debounce } from "../dom.js";
import { pageFrame, setLastAction, pageWarnings, openDrawer } from "../shell.js";
import { card } from "../components/card.js";
import { segmented } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { onProject } from "../project.js";
import { onPrefs } from "../prefs.js";
import { openPage } from "../search.js";
import { renderDoc, thumbnails } from "./report_view.js";

const note = (kind, text, id) => { const b = banner(kind, text); if (id) b.id = id; return b; };   // a banner with an id (e2e)
const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };

export function reportsPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badgeHost = h("div.state-badges");
  frame.badgeRow.prepend(badgeHost);
  const S = { kinds: [], kind: "flight", order: {}, on: {}, cover: { author: "", organisation: "", date: "" }, page_size: "A4", stored: {}, diffWith: "undo:1",
    diffText: null, diffName: "", last: null, seq: 0, building: false, exported: null };

  // ------------------------------------------------------------------ builder (UX-RP1)
  const kindHost = h("div", { id: "rp-kind" });
  const secHost = h("ol.rp-sections", { id: "rp-sections", "aria-label": "Sections, in the order they print" });
  const coverHost = h("div", { id: "rp-cover" });
  const pageHost = h("div", { id: "rp-pagesize" });
  const diffHost = h("div", { id: "rp-diff" });
  const exportBtn = h("button.btn.primary", { type: "button", id: "rp-export", onclick: () => exportPdf() }, icon("download"), "Export PDF");
  const htmlBtn = h("button.btn", { type: "button", id: "rp-export-html", onclick: () => exportAs("html") }, icon("file-text"), "Export HTML");
  const openBtn = h("button.btn", { type: "button", id: "rp-open", disabled: true, onclick: () => openPdf() }, icon("external-link"), "Open PDF");
  const exportNote = h("p.small.muted", { id: "rp-export-note", "aria-live": "polite" });
  inputsHost.append(
    card({ title: "Report", collapsible: false, body: [kindHost] }),
    card({ title: "Sections (drag or Alt+arrow to reorder)", collapsible: false, body: [secHost] }),
    card({ title: "Cover", body: [coverHost] }),
    card({ title: "Page", body: [pageHost] }),
    card({ title: "Design diff: compare with", id: "rp-diff-card", body: [diffHost] }),
    card({ title: "Export", collapsible: false, body: [h("div.btn-row", exportBtn, openBtn, htmlBtn), exportNote,
      h("p.small.muted", "Light theme always; plots as vectors; fonts embedded. The file is written to the app's export folder. The HTML report is one file that opens in any browser without the app and without a network.")] }));

  function kindPicker() {
    const sel = h("select.unit-select.rp-kind-select", { id: "rp-kind-select", "aria-label": "Report kind" },
      S.kinds.map((k) => h("option", { value: k.id, selected: k.id === S.kind || null }, k.title)));
    sel.addEventListener("change", () => { S.kind = sel.value; renderSections(); renderDiff(); rebuild(); });
    put(kindHost, h("div.field", h("label.field-label", { for: "rp-kind-select" }, "Report"), sel));
  }

  function sectionsOf(kind) {
    const k = S.kinds.find((x) => x.id === kind);
    if (!k) return [];
    const all = k.sections.map((s) => s.id), kept = (S.stored[kind] || all).filter((s) => all.includes(s));   // T25: the project's own choice, or the one new projects start with
    if (!S.order[kind]) S.order[kind] = [...kept, ...all.filter((s) => !kept.includes(s))];
    if (!S.on[kind]) S.on[kind] = new Set(kept);
    const byId = Object.fromEntries(k.sections.map((s) => [s.id, s]));
    return S.order[kind].map((sid) => byId[sid]).filter(Boolean);
  }

  function move(kind, i, d) {
    const o = S.order[kind];
    const j = i + d;
    if (j < 0 || j >= o.length) return;
    [o[i], o[j]] = [o[j], o[i]];
    renderSections();
    keepSections();
    rebuild();
    const li = secHost.children[j];
    if (li) li.querySelector("input").focus();
  }

  function renderSections() {
    const list = sectionsOf(S.kind);
    let dragFrom = null;
    put(secHost, ...list.map((s, i) => {
      const cb = h("input", { type: "checkbox", id: `rp-sec-${s.id}`, checked: S.on[S.kind].has(s.id) || null });
      cb.addEventListener("change", () => { if (cb.checked) S.on[S.kind].add(s.id); else S.on[S.kind].delete(s.id); keepSections(); rebuild(); });
      cb.addEventListener("keydown", (e) => { if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); move(S.kind, i, e.key === "ArrowUp" ? -1 : 1); } });
      const li = h("li.rp-sec", { draggable: "true", dataset: { id: s.id } }, h("span.rp-grip", { "aria-hidden": "true" }, icon("grip-vertical")),
        h("label", { for: `rp-sec-${s.id}` }, cb, s.title),
        h("span.rp-sec-move", h("button.icon-btn", { type: "button", "aria-label": `Move ${s.title} up`, disabled: i === 0 || null, onclick: () => move(S.kind, i, -1) }, icon("chevron-up")),
          h("button.icon-btn", { type: "button", "aria-label": `Move ${s.title} down`, disabled: i === list.length - 1 || null, onclick: () => move(S.kind, i, 1) }, icon("chevron-down"))));
      li.addEventListener("dragstart", (e) => { dragFrom = i; e.dataTransfer.effectAllowed = "move"; });
      li.addEventListener("dragover", (e) => { e.preventDefault(); li.classList.add("drop"); });
      li.addEventListener("dragleave", () => li.classList.remove("drop"));
      li.addEventListener("drop", (e) => { e.preventDefault(); li.classList.remove("drop"); if (dragFrom !== null && dragFrom !== i) { const o = S.order[S.kind]; const [x] = o.splice(dragFrom, 1); o.splice(i, 0, x); renderSections(); keepSections(); rebuild(); } });
      return li;
    }));
  }

  /** The chosen sections stay with the project; the full list in its own order is stored as nothing. */
  function keepSections() {
    const k = S.kinds.find((x) => x.id === S.kind), now = sectionsOf(S.kind).map((s) => s.id).filter((s) => S.on[S.kind].has(s));
    if (now.join() === k.sections.map((s) => s.id).join() || !now.length) delete S.stored[S.kind]; else S.stored[S.kind] = now;
    S.saving = api.post("/v1/reports/settings", { sections: S.stored }).catch(() => { /* kept on the page */ });
  }

  function renderCover() {
    const f = (key, label, ph) => {
      const i = h("input.text-field", { id: `rp-cover-${key}`, type: "text", value: S.cover[key] || "", placeholder: ph, "aria-label": label, maxlength: "120" });
      i.addEventListener("change", () => { S.cover[key] = i.value.trim(); saveSettings(); rebuild(); });
      return h("div.field", h("label.field-label", { for: `rp-cover-${key}` }, label), i);
    };
    put(coverHost, f("author", "Author", "your name"), f("organisation", "Organisation", "team, club or school"),
      f("date", "Date on the cover", "today if empty"), h("p.small.muted", "The logo and what new projects start with are in ", h("button.link-btn", { type: "button", id: "rp-to-settings", onclick: () => openPage("settings", "Reports") }, "Settings, Reports"), "."));
  }

  function renderPageSize() {
    put(pageHost, segmented({ label: "Page size", options: [["A4", "A4"], ["Letter", "Letter"]], value: S.page_size,
      onChange: (v) => { S.page_size = v; saveSettings(); rebuild(); } }));
  }

  async function renderDiff() {
    const cardEl = document.getElementById("rp-diff-card") || diffHost.closest(".card");
    if (cardEl) cardEl.hidden = S.kind !== "design_diff";
    if (S.kind !== "design_diff") return;
    let n = 0;
    try { n = (await api.get("/v1/project/status")).undo || 0; } catch (_) { /* none */ }
    const sel = h("select.unit-select", { id: "rp-diff-with", "aria-label": "Compare the current project with" },
      Array.from({ length: Math.min(n, 20) }, (_, i) => h("option", { value: `undo:${i + 1}`, selected: S.diffWith === `undo:${i + 1}` || null }, `Undo checkpoint ${i + 1} (inputs only)`)),
      S.diffText ? h("option", { value: "file", selected: S.diffWith === "file" || null }, `File: ${S.diffName}`) : null);
    sel.addEventListener("change", () => { S.diffWith = sel.value; rebuild(); });
    const file = h("input", { type: "file", id: "rp-diff-file", accept: ".rocketstudio,.json", "aria-label": "Compare with a saved project file" });
    file.addEventListener("change", async () => { const f = file.files[0]; if (!f) return; S.diffText = await f.text(); S.diffName = f.name; S.diffWith = "file"; renderDiff(); rebuild(); });
    put(diffHost, n || S.diffText ? sel : h("p.small.muted", "No earlier version yet: change something, or pick a saved file."),
      h("div.field", h("label.field-label", { for: "rp-diff-file" }, "Or a saved project file"), file),
      h("p.small.muted", "The Design diff page (Explorer) shows the same comparison with overlays."));
  }

  function body() {
    const b = { kind: S.kind, sections: sectionsOf(S.kind).map((s) => s.id).filter((sid) => S.on[S.kind].has(sid)), page_size: S.page_size,
      cover: Object.fromEntries(Object.entries(S.cover).filter(([, v]) => v)) };
    if (S.kind === "design_diff") {
      b.diff = { b: { current: true }, a: S.diffWith === "file" && S.diffText ? { text: S.diffText, name: S.diffName } : { undo: +(S.diffWith.split(":")[1] || 1) } };
    }
    return b;
  }

  function saveSettings() {
    S.saving = api.post("/v1/reports/settings", { cover: Object.fromEntries(Object.entries(S.cover).filter(([, v]) => v)), page_size: S.page_size }).catch(() => { /* kept on the page */ });
    return S.saving;
  }

  // ------------------------------------------------------------------ preview (UX-RP2)
  const statusHost = h("div", { id: "rp-status" });
  const previewHost = h("div.rp-preview", { id: "rp-preview" });
  const thumbHost = h("div", { id: "rp-thumbs" });
  const bigHost = h("div.rp-preview.rp-big", { id: "rp-preview-big" });
  const bigThumbs = h("div");
  sheets.Builder.append(statusHost, h("div.rp-split", thumbHost, previewHost));
  sheets.Preview.append(h("div.rp-split", bigThumbs, bigHost));

  function renderStatus(r) {
    put(badgeHost, );
    const s = r.status || {};
    const st = (s.stale || []).length ? "stale" : (s.unsolved || []).length ? "unsolved" : "solved";
    badgeHost.append(stateBadge(st));
    const warn = [...(s.stale || []).map((m) => ({ severity: "warning", what: `${m.title} is stale: ${(m.why || []).join("; ") || "its inputs changed"}` })),
      ...(s.unsolved || []).map((m) => ({ severity: "note", what: `${m.title} is not solved` }))];
    badgeHost.append(pageWarnings(id, warn.length, () => openDrawer("warnings", warningsPanel({ warnings: warn, methods: ["Reports read the solved results (ADR-017)"] }))));
    put(statusHost, 
      (s.stale || []).length ? note("warning", `Stale: ${(s.stale || []).map((m) => m.title).join(", ")} changed since solved. The report says so on its first page; solve again first.`, "rp-stale") : null,
      h("div.rp-meta.small.muted", { id: "rp-meta" }, `${r.title}: ${r.pages} page${r.pages === 1 ? "" : "s"}, ${(r.doc.numbers || []).length} numbers, built in ${Math.round(r.build_ms)} ms. `,
        h("span", "Quotes: ", (s.quoted || []).map((m, i) => [i ? ", " : "", h(`span.rp-mod.${m.status}`, `${m.title} (${m.status})`)]))));
  }

  function draw(r) {
    const v = renderDoc(r.doc, { id: "rp-pages" });
    put(previewHost, v.el);
    put(thumbHost, thumbnails(v));
    const v2 = renderDoc(r.doc, { id: "rp-pages-big" });
    put(bigHost, v2.el);
    put(bigThumbs, thumbnails(v2));
    pg.view = v;
  }

  async function rebuild() {
    const seq = ++S.seq;
    S.building = true;
    previewHost.classList.add("busy");
    let r;
    try { r = await api.post("/v1/reports/preview", body()); } catch (e) {
      if (seq !== S.seq) return;
      previewHost.classList.remove("busy");
      S.building = false;
      put(previewHost, banner("error", errText(e)));
      return;
    }
    if (seq !== S.seq) return;
    S.last = r;
    S.building = false;
    previewHost.classList.remove("busy");
    openBtn.disabled = false;
    renderStatus(r);
    draw(r);
  }
  const rebuildSoon = debounce(() => { if (!frame.el.hidden) rebuild(); }, 250);

  const exportPdf = () => exportAs("pdf");
  async function exportAs(format) {
    try {
      const r = await api.post("/v1/reports/export", { ...body(), format });
      if (format === "html") {                   // T25 (RPT-05): one file, nothing beside it
        exportNote.textContent = `Saved ${r.name} (one file, ${Math.round(r.bytes / 1024)} kB) in the export folder.`;
        setLastAction(`Report exported: ${r.name}`);
        toast("success", "HTML report exported", { message: r.path });
        return r;
      }
      S.exported = r;
      exportNote.textContent = `Saved ${r.name} (${r.pages} page${r.pages === 1 ? "" : "s"}) in the export folder.`;
      setLastAction(`Report exported: ${r.name}`);
      toast("success", "PDF exported", { message: r.path });
      return r;
    } catch (e) { toastError(`The ${format === "html" ? "HTML report" : "PDF"} was not written`, e); return null; }
  }

  function openPdf() {
    const rid = (S.exported && S.exported.id) || (S.last && S.last.id);
    if (rid) window.open(`/v1/reports/pdf?id=${rid}`, "_blank", "noopener");
  }

  function show(t) {
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
  }

  async function load() {
    try {
      if (!S.kinds.length) S.kinds = (await api.get("/v1/reports/kinds")).kinds;
      const st = (await api.get("/v1/reports/settings")).reports || {};
      S.cover = { author: "", organisation: "", date: "", ...(st.cover || {}) };
      S.page_size = st.page_size || "A4";
      if (JSON.stringify(st.sections || {}) !== JSON.stringify(S.stored)) { S.stored = st.sections || {}; S.order = {}; S.on = {}; }
    } catch (e) { put(previewHost, banner("error", errText(e))); return; }
    kindPicker();
    renderSections();
    renderCover();
    renderPageSize();
    renderDiff();
    rebuild();
  }

  /** T25: the settings lie in the project, so another project, an undo or the settings page can change them behind this page. */
  async function follow() {
    if (!S.kinds.length) return;
    try {
      await S.saving;
      const st = (await api.get("/v1/reports/settings")).reports || {};
      const cover = { author: "", organisation: "", date: "", ...(st.cover || {}) }, size = st.page_size || "A4", stored = st.sections || {};
      if (JSON.stringify([cover.author, cover.organisation, cover.date, size, stored]) !== JSON.stringify([S.cover.author, S.cover.organisation, S.cover.date, S.page_size, S.stored])) {
        if (JSON.stringify(stored) !== JSON.stringify(S.stored)) { S.stored = stored; S.order = {}; S.on = {}; }
        S.cover = cover;
        S.page_size = size;
        renderSections();
        renderCover();
        renderPageSize();
      }
    } catch (_) { /* the preview below says what is wrong */ }
    rebuildSoon();
  }

  sheets.Builder.prepend(h("p.small.muted.rp-hint", "The preview is the PDF: the same numbers on the same pages. Click a page picture to jump to it."));
  previewHost.append(emptyState({ iconName: "file-text", text: "Building the preview…" }));
  load();
  onProject(() => follow());
  onPrefs((pp, changed) => { if (changed.some((k) => ["unit_system", "unit_overrides", "sci_notation", "decimals"].includes(k))) rebuildSoon(); });
  const pg = { el: frame.el, frame, tab: "Builder", state: S, rebuild, exportPdf, exportAs, body, setKind: (k) => { S.kind = k; kindPicker(); renderSections(); renderDiff(); return rebuild(); },
    onVisible: (on) => { if (on) follow(); },
    get primary() { return { text: "Export PDF", run: () => exportPdf().then(() => ({ finished: true, state: "done", fraction: 1, onUpdate: () => {}, cancel: () => {}, done: Promise.resolve() })) }; } };
  window.__reports = pg;                  // e2e hook (tools/t17/e2e_T17.cjs); same origin only
  return pg;
}
