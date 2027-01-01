// Help (T17; UI_SPEC 5.19 UX-HE1 core; HLP-01 methods and assumptions for the v0.1 modules, HLP-05 textbook references, HLP-07 UI).
// Offline docs: the methods pages with their equations drawn by KaTeX (vendored, no network), each equation with its references;
// a searchable glossary; About with the app's offline rule and the named network exceptions (EX-01, EX-02) word for word as
// docs/offline.md (PLAN v1.1.1, 8.14). F1 on a page opens its methods page. Content comes from the sidecar (data/help); nothing
// is fetched from anywhere else.
// T18: the Validation tab (HLP-03: every reference case with its source, quantity, reference, our value, our error and its
// tolerance, read from the verify results; the CERT-05 .ork table; FR-T15-01 shown as a known failure; a credibility popover's
// "Open validation page" lands on its case), About's licences (HLP-04: every bundled library, UI package, font, data set and Rust
// crate with its full text; simplekml's LGPL source offer) and the Tutorials tab (HLP-03, one per example, SH-09).
import { h, icon, debounce, plainWords } from "../dom.js";
import { pageFrame, setLastAction } from "../shell.js";
import { card } from "../components/card.js";
import { banner } from "../components/toast.js";
import { api } from "../api.js";
import { renderTex } from "../katex.js";
import { PAGES } from "../nav.js";
import { guideTab } from "./help_guide.js";

const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };
// T32 (HLP-01): the Guide tab (help_guide.js); a methods page for every page that calculates. It is the last tab: the ones before keep their places.

export function helpPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const S = { index: null, page: null, glossary: null, about: null, q: "" };
  const search = h("input.text-field", { id: "help-search", type: "search", placeholder: "Search guides, methods and words", "aria-label": "Search help" });
  const results = h("ul.help-results", { id: "help-results" });
  const toc = h("ul.help-toc", { id: "help-toc", "aria-label": "Methods pages" });
  inputsHost.append(card({ title: "Search", collapsible: false, body: [search, results] }), card({ title: "Methods and assumptions", collapsible: false, body: [toc] }));
  const docHost = h("article.help-doc", { id: "help-doc" });
  sheets.Docs.append(docHost);
  const glossHost = h("div", { id: "help-glossary" });
  sheets.Glossary.append(glossHost);
  const valHost = h("div", { id: "help-validation" });
  sheets.Validation.append(valHost);
  const aboutHost = h("div", { id: "help-about" });
  const licHost = h("div", { id: "help-licences" });
  sheets.About.append(aboutHost, licHost);
  const tutHost = h("div", { id: "help-tutorials" });
  sheets.Tutorials.append(tutHost);
  const guideHost = h("article.help-doc.help-guide", { id: "help-guide" });
  sheets.Guide.append(guideHost);
  const guide = guideTab(guideHost, { openMethods: (m) => { frame.setTab(0); openPage(m); }, openTutorial: (t) => focusTutorial(t) });
  const hasMethods = (m) => !!(S.index && S.index.methods.some((x) => x.module === m));
  const V = { page: null, filter: "" };

  async function openPage(module) {
    try {
      const pgd = await api.get(`/v1/help/page?id=methods/${module}`);
      S.page = module;
      const blocks = pgd.blocks.map((b, i) => {
        if (b.type === "text") return h("p", b.text);
        if (b.type === "equation") {
          const eq = h("div.help-eq", { dataset: { eq: String(i) } });
          renderTex(eq, b.tex, true);
          return h("figure.help-eqfig", eq, b.where ? h("figcaption.small", b.where) : null,
            h("ul.help-refs", (b.references || []).map((r) => h("li.small.muted.help-ref", r))));
        }
        if (b.type === "range") return h("p.help-range", h("strong", "Validated range: "), b.text);
        if (b.type === "list") return h("div", h("strong", b.title || ""), h("ul", b.items.map((x) => h("li", x))));
        return null;
      });
      put(docHost, h("h2", pgd.title), ...blocks, h("div.btn-row", PAGES[module] ? [h("button.btn.small", { type: "button", onclick: () => { location.hash = `#/${module}`; } }, icon("arrow-right"), `Open ${PAGES[module].title}`), h("button.btn.small", { type: "button", onclick: () => openGuide(module) }, icon("circle-question-mark"), "Its guide")] : null));
      toc.querySelectorAll("button").forEach((b) => b.setAttribute("aria-current", b.dataset.module === module ? "page" : "false"));
      setLastAction(`Help: ${pgd.title}`);
      return docHost;
    } catch (e) { put(docHost, banner("error", errText(e))); return null; }
  }

  // Help opens on this landing view: the methods pages draw KaTeX, and laying out a methods page the first time it is shown
  // took 160 ms of a page switch on the laptop (T18 laptop run 1, verify_T6 P1: Help's second visit, after its content had
  // arrived while the page was hidden). A methods page is drawn when it is asked for (a click, F1, Show calculation).
  function renderLanding() {
    S.page = null;
    put(docHost, h("h2", "Methods and assumptions"),
      h("p", "How the app computes each module's numbers: the equations, the assumptions and the textbook references, all offline. Pick a page here; to learn how to use a page, read its guide."),
      h("div.btn-row", h("button.btn", { type: "button", id: "help-guides", onclick: () => { frame.setTab(p.tabs.indexOf("Guide")); guide.open(null); } }, icon("circle-question-mark"), "Guides to every page, the tour and the evaluation")),
      h("ul.help-landing", { id: "help-landing" }, (S.index.methods || []).map((m) => h("li", h("button.link-btn", { type: "button", dataset: { module: m.module }, onclick: () => openPage(m.module) }, m.title)))));
    toc.querySelectorAll("button").forEach((b) => b.setAttribute("aria-current", "false"));
    return docHost;
  }

  function renderToc() {
    put(toc, ...S.index.methods.map((m) => h("li", h("button.link-btn", { type: "button", dataset: { module: m.module }, onclick: () => { frame.setTab(0); openPage(m.module); } }, m.title))));
  }

  // the words of the glossary stand at once; a formula is set when its term comes into sight (all of them in one go kept the tab waiting)
  const tex = new WeakMap();
  const inSight = new IntersectionObserver((rows) => {
    for (const r of rows) if (r.isIntersecting) { inSight.unobserve(r.target); renderTex(r.target, tex.get(r.target), false); }
  }, { rootMargin: "150px" });

  function renderGlossary(filter = "") {
    inSight.disconnect();
    const f = filter.trim().toLowerCase();
    const terms = S.glossary.terms.filter((t) => !f || `${t.term} ${t.name} ${t.text}`.toLowerCase().includes(f));
    put(glossHost, h("p.small.muted", { id: "help-gloss-count" }, `${terms.length} of ${S.glossary.terms.length} terms`),
      h("dl.help-gloss", terms.map((t) => {
        const eq = t.tex ? h("div.help-gloss-eq") : null;
        if (eq) { tex.set(eq, t.tex); inSight.observe(eq); }
        return h("div.help-term", h("dt", { dataset: { term: t.term } }, t.term, t.name && t.name !== t.term ? h("span.muted", ` · ${t.name}`) : null),
          h("dd", h("div", t.text), eq, (t.references || []).length ? h("div.small.muted", (t.references || []).join("; ")) : null));
      })));
  }

  function renderAbout() {
    const a = S.about;
    put(aboutHost, h("h2", `${(a.app || {}).name || ""} ${(a.app || {}).version || ""}`.trim()),
      h("p", a.offline),
      h("h3", "Named network exceptions"),
      h("p", a.exceptions_intro),
      h("table.data-table.help-ex", { id: "help-exceptions", "aria-label": "Named network exceptions" },
        h("thead", h("tr", h("th", "ID"), h("th", "What"), h("th", "Why it is not blocked"), h("th", "Decided"))),
        h("tbody", a.network_exceptions.map((e) => h("tr", { dataset: { ex: e.id } }, h("td.mono", e.id), h("td", e.what.replace(/`/g, "")), h("td", e.why), h("td", plainWords(e.decided)))))),
      h("p.small", a.block_tip));
  }

  // ---------------------------------------------------------------- T18: Validation (HLP-03)
  const STATUS_TONE = { pass: "success", fail: "danger", "known failure": "danger", explained: "warning", reported: "neutral", "not measured": "warning" };
  function renderValidation() {
    const pg = V.page;
    if (!pg) return;
    const f = V.filter.trim().toLowerCase();
    const rows = pg.rows.filter((r) => !f || `${r.case} ${r.title} ${r.quantity} ${r.status}`.toLowerCase().includes(f));
    const byCase = new Map();
    for (const r of rows) { if (!byCase.has(r.case)) byCase.set(r.case, []); byCase.get(r.case).push(r); }
    const search = h("input.text-field", { id: "val-search", type: "search", value: V.filter, placeholder: "Filter by case, quantity or status", "aria-label": "Filter validation cases" });
    search.addEventListener("input", debounce(() => { V.filter = search.value; renderValidation(); const s2 = document.getElementById("val-search"); if (s2) { s2.focus(); s2.setSelectionRange(s2.value.length, s2.value.length); } }, 150));
    const counts = Object.entries(pg.counts || {}).map(([k, n]) => h(`span.badge.${STATUS_TONE[k] || "neutral"}`, `${n} ${k}`));
    put(valHost,
      h("h2", "Validation"),
      h("p", "Every reference case the app is checked against, with its source, the quantity compared, the reference, our value, our error and the tolerance it is judged by. The numbers are read from the verification results; nothing here is typed by hand."),
      h("p.small.muted", pg.note),
      h("div.val-head", search, h("span.val-counts", { id: "val-counts" }, counts)),
      h("div.val-cases", [...byCase.entries()].map(([cid, rs]) => h("section.val-case", { id: `val-case-${cid}`, dataset: { case: cid }, tabindex: "-1", "aria-label": `${rs[0].label}: ${rs[0].title}` },
        h("h3.val-case-h", h("span.mono", rs[0].label), " ", rs[0].title),
        rs[0].source ? h("p.small.muted.val-src", "Source: ", rs[0].source) : null,
        h("table.data-table.val-table", h("thead", h("tr", h("th", "Quantity"), h("th", "Reference"), h("th", "Ours"), h("th.right", "Error"), h("th.right", "Tolerance"), h("th", "Status"))),
          h("tbody", rs.map((r) => h("tr", { dataset: { key: r.key }, class: `val-row ${r.status.replace(/ /g, "-")}` },
            h("td", r.quantity, r.note ? h("div.small.muted", r.note) : null), h("td.mono", String(r.reference)), h("td.mono", String(r.ours)),
            h("td.mono.right.val-err", r.error_text), h("td.mono.right", r.tolerance_text),
            h("td", h(`span.badge.${STATUS_TONE[r.status] || "neutral"}`, r.status))))))))));
  }
  // asked for twice at once (the tab opens and a link wants one case): one answer, one drawing, so the case keeps the focus
  function loadValidation() {
    if (!V.loading) V.loading = (async () => { try { V.page = await api.get("/v1/help/validation"); renderValidation(); } catch (e) { V.loading = null; put(valHost, banner("error", errText(e))); } return V.page; })();
    return V.loading;
  }
  async function focusCase(cid) {
    frame.setTab(2);
    V.filter = "";
    await loadValidation();
    renderValidation();
    if (!cid || cid === "*") { setLastAction("Validation"); return false; }
    const sec = document.getElementById(`val-case-${cid}`) || document.querySelector(`.val-case[data-case="${cid}"]`);
    valHost.querySelectorAll(".val-case.focus").forEach((x) => x.classList.remove("focus"));
    if (sec) { sec.classList.add("focus"); sec.scrollIntoView({ block: "start" }); sec.focus({ preventScroll: true }); setLastAction(`Validation: ${cid}`); }
    else setLastAction(`Validation: no case ${cid}`);
    return !!sec;
  }

  // ---------------------------------------------------------------- T18: About licences (HLP-04)
  const KIND = { python: "Python libraries in the engine service", ui: "Interface libraries", font: "Fonts", data: "Data sets", rust: "Rust crates in the app's window (Tauri)" };
  async function renderLicences() {
    let L;
    try { L = await api.get("/v1/help/licences"); } catch (e) { put(licHost, banner("error", errText(e))); return; }
    S.licences = L;
    const open = async (det, e) => {
      if (det.dataset.loaded) return;
      det.dataset.loaded = "1";
      const body = det.querySelector(".lic-body");
      try {
        const x = await api.get(`/v1/help/licences?name=${encodeURIComponent(e.name)}`);
        put(body, x.source_offer ? h("div.lic-offer", { id: `lic-offer-${e.name}` }, h("strong", "Source offer"), h("p", x.source_offer)) : null,
          h("pre.lic-text", { tabindex: "0", "aria-label": `${e.name} licence text` }, x.text || "(no text)"),
          (x.extra_texts || []).map((t) => [h("h5.small", t.file), h("pre.lic-text", { tabindex: "0" }, t.text)]),
          (x.notices || []).map((t) => [h("h5.small", `Notice: ${t.file}`), h("pre.lic-text", { tabindex: "0" }, t.text)]));
      } catch (err) { put(body, banner("error", errText(err))); }
    };
    const groups = {};
    for (const e of L.entries || []) (groups[e.kind] = groups[e.kind] || []).push(e);
    put(licHost,
      h("h3", "Licences and attributions"),
      h("p", `This app is MIT-licensed. It ships ${(L.entries || []).length} third-party components; each one's full licence text is below and in the licenses folder of the installation.`),
      L.folder_found ? null : banner("warning", "The licences folder of this installation was not found; reinstall the app."),
      Object.entries(KIND).filter(([k]) => groups[k]).map(([k, title]) => h("section.lic-group", { dataset: { kind: k } },
        h("h4", `${title} (${groups[k].length})`),
        h("ul.lic-list", groups[k].map((e) => {
          const det = h("details.lic-item", { dataset: { name: e.name }, id: `lic-${String(e.name).replace(/[^A-Za-z0-9_-]/g, "_")}` },
            h("summary", h("span.lic-name", e.name), h("span.mono.muted", ` ${e.version || ""}`), h("span.muted", ` · ${e.licence || ""}`),
              e.source_offer ? h("span.badge.info", "source offer") : null),
            h("div.lic-body", h("p.muted.small", "Opening…")));
          det.addEventListener("toggle", () => { if (det.open) open(det, e); });
          return h("li", det);
        })))));
  }

  // ---------------------------------------------------------------- T18: Tutorials (HLP-03, SH-09)
  async function renderTutorials() {
    let T;
    try { T = await api.get("/v1/help/tutorials"); } catch (e) { put(tutHost, banner("error", errText(e))); return; }
    S.tutorials = T;
    put(tutHost, h("h2", "Tutorials"), h("p", "One tutorial per example project. Open the example from Home (or here), then follow the steps; every step names the page and what to press."),
      h("div.tut-list", { id: "tut-list" }, (T.tutorials || []).map((t) => h("section.tut", { id: `tut-${t.id}`, tabindex: "-1", "aria-label": t.title, dataset: { tutorial: t.id, example: t.example } },
        h("h3", t.title), h("p.small.muted", t.summary || ""),
        h("button.btn.small", { type: "button", id: `tut-open-${t.example}`, onclick: async () => {
          try { const { openExample } = await import("../project.js"); await openExample(t.example); setLastAction(`Opened the example for ${t.title}`); } catch (e) { put(tutHost, banner("error", errText(e))); }
        } }, icon("folder-open"), "Open this example"),
        h("ol.tut-steps", (t.steps || []).map((st) => h("li", h("button.badge.neutral.badge-btn", { type: "button", dataset: { page: st.page }, "aria-label": `Open ${(PAGES[st.page] || {}).title || st.page}`, onclick: () => { location.hash = `#/${st.page}`; } }, (PAGES[st.page] || {}).title || st.page), " ", st.text, st.keys ? h("kbd.small", ` ${st.keys}`) : null)))))));
  }

  async function doSearch() {
    const q = search.value.trim().toLowerCase();
    S.q = q;
    if (!q) { put(results, ); return; }
    const hits = S.index.search.filter((x) => `${x.title} ${x.text}`.toLowerCase().includes(q)).slice(0, 12);
    put(results, ...(hits.length ? hits.map((x) => h("li", h("button.link-btn", { type: "button", onclick: () => {
      if (x.id.startsWith("methods/")) { frame.setTab(0); openPage(x.id.slice(8)); } else if (x.id.startsWith("guide/")) openGuide(x.id.slice(6)); else { frame.setTab(1); renderGlossary(x.title); }
    } }, x.title))) : [h("li.small.muted", "Nothing found")]));
  }
  search.addEventListener("input", debounce(doSearch, 120));

  let licLoading = null, tutLoading = null;
  function loadLicences() { if (!licLoading) licLoading = renderLicences().catch(() => { licLoading = null; }); return licLoading; }
  function loadTutorials() { if (!tutLoading) tutLoading = renderTutorials().catch(() => { tutLoading = null; }); return tutLoading; }
  function show(t) {
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    if (t === "Validation") loadValidation();
    if (t === "About") loadLicences();
    if (t === "Tutorials") loadTutorials();
    if (t === "Guide" && !guide.state.seq && !window.__rsGuideFor) guide.open(null);
  }
  const openGuide = (page) => { frame.setTab(p.tabs.indexOf("Guide")); return guide.open(page); };
  async function focusTutorial(tid) {
    frame.setTab(p.tabs.indexOf("Tutorials"));
    await loadTutorials();
    const el = document.getElementById(`tut-${tid}`);
    if (el) { el.scrollIntoView({ block: "start" }); el.focus({ preventScroll: true }); }
    return el;
  }

  async function load() {
    try {
      const [ix, gl, ab] = await Promise.all([api.get("/v1/help/index"), api.get("/v1/help/glossary"), api.get("/v1/help/about")]);
      S.index = ix; S.glossary = gl; S.about = ab;
      renderToc();
      renderGlossary();
      renderAbout();
      // the licence list (one entry per bundled component) and the tutorials are built when their tab is first opened
      if (!sheets.About.hidden) loadLicences();
      if (!sheets.Tutorials.hidden) loadTutorials();
      const want = hasMethods(window.__rsHelpFor) ? window.__rsHelpFor : S.page;
      window.__rsHelpFor = null;
      if (want) await openPage(want); else renderLanding();
    } catch (e) { put(docHost, banner("error", errText(e))); }
  }
  load();
  const pg = { el: frame.el, frame, state: S, guide, openGuide, focusTutorial, openPage, renderLanding, renderGlossary, focusCase, loadValidation, loadLicences, loadTutorials, validation: () => V.page,
    onVisible: (on) => {
      if (!on) return;
      if (window.__rsValidationCase) { const c = window.__rsValidationCase; window.__rsValidationCase = null; focusCase(c); return; }
      if (window.__rsGuideFor) { takeGuide(); return; }
      if (window.__rsHelpFor && S.index) { const m = window.__rsHelpFor; window.__rsHelpFor = null; if (hasMethods(m)) { frame.setTab(0); openPage(m); } else openGuide(m); }
    } };
  function takeGuide() { const g = window.__rsGuideFor; window.__rsGuideFor = null; if (g) openGuide(g); }
  if (window.__rsGuideFor) setTimeout(takeGuide, 0);
  if (window.__rsValidationCase) { const c = window.__rsValidationCase; window.__rsValidationCase = null; setTimeout(() => focusCase(c), 0); }
  window.__help = pg;
  return pg;
}
