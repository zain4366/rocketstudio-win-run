// Help > Guide (HLP-01; T32, ADR-036 decision 10): one guide for every page of the app, from data/help/guide.json by way of the sidecar. The list
// follows the sidebar; a guide says what the page is for, how to use it, what its tabs show, what to read first and what it cannot do, and leads on
// to the page itself, its methods and its tutorials. "Guide" in a page's header opens its own (shell.openGuide leaves the page in __rsGuideFor).
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { banner } from "../components/toast.js";
import { GROUPS, PAGES } from "../nav.js";
import { setLastAction } from "../shell.js";
import { openPage } from "../search.js";
import { startTour } from "../guided.js";
import { openEvaluate } from "../evaluate.js";

export function guideTab(host, { openMethods, openTutorial }) {
  const S = { index: null, page: null, seq: 0 };
  const goTo = (id, tab = null) => openPage(id, tab);
  const start = () => h("div.btn-row.guide-start",
    h("button.btn", { type: "button", id: "guide-tour", onclick: () => startTour() }, icon("play"), "Start the tour"),
    h("button.btn", { type: "button", id: "guide-evaluate", onclick: () => openEvaluate() }, icon("clock"), "Evaluate in 15 minutes"));

  function list() {
    S.page = null;
    const what = Object.fromEntries(S.index.pages.map((p) => [p.page, p.what]));
    host.replaceChildren(h("h2", { tabindex: "-1" }, "Guide"),
      h("p", "One guide for every page, all offline. New here? The tour shows where things are in two minutes; the evaluation leads through a whole project, from an example to a finished report."),
      start(),
      ...GROUPS.map((g) => h("section.guide-group", { "aria-label": g.label || "Start" }, h("h3", g.label || "Start"),
        h("ul.guide-list", g.items.filter((id) => what[id]).map((id) => h("li.guide-item",
          h("button.link-btn", { type: "button", dataset: { guide: id }, onclick: () => open(id) }, icon(PAGES[id].icon), PAGES[id].title), h("p.small.muted", what[id])))))));
  }

  const part = (title, ...body) => [h("h3", title), ...body];

  async function open(id) {
    const seq = ++S.seq;
    let g;
    try { if (!S.index) S.index = await api.get("/v1/help/guide"); g = id && PAGES[id] ? await api.get(`/v1/help/guide?page=${encodeURIComponent(id)}`) : null; }
    catch (e) { if (seq === S.seq) host.replaceChildren(banner("error", ((e && e.info) || {}).message || String(e))); return null; }
    if (seq !== S.seq) return null;
    if (!g) { list(); return host; }
    S.page = id;
    const p = PAGES[id], title = h("h2", { tabindex: "-1" }, p.title);
    host.replaceChildren(
      h("div.guide-top", h("button.link-btn", { type: "button", id: "guide-all", onclick: () => { list(); host.querySelector("h2").focus({ preventScroll: true }); } }, icon("chevron-left"), "All guides"),
        id === "help" ? "" : h("button.btn.small", { type: "button", id: "guide-open-page", onclick: () => goTo(id) }, icon("arrow-right"), `Open ${p.title}`)),
      title, h("p.guide-what", g.what),
      ...part("How to use it", h("ol.guide-steps", g.steps.map((s) => h("li", s)))),
      ...(Object.keys(g.tabs || {}).length ? part("What each tab shows", h("dl.guide-tabs", Object.entries(g.tabs).map(([t, s]) => [h("dt", h("button.link-btn", { type: "button", dataset: { tab: t }, onclick: () => goTo(id, t) }, t)), h("dd", s)]))) : []),
      ...part("What to look at first", h("p", g.read)),
      ...part("What it cannot tell you", h("p.guide-limits", g.limits)),
      ...(g.methods.length || g.tutorials.length ? part("Read on", h("ul.guide-on",
        g.methods.map((m) => h("li", h("button.link-btn", { type: "button", dataset: { methods: m.module }, onclick: () => openMethods(m.module) }, icon("file-text"), `Methods: ${m.title}`))),
        g.tutorials.map((t) => h("li", h("button.link-btn", { type: "button", dataset: { tutorial: t.id }, onclick: () => openTutorial(t.id) }, icon("list"), `Tutorial: ${t.title}`))))) : []));
    if (host.closest(".results-body")) host.closest(".results-body").scrollTop = 0;
    if (host.getClientRects().length) title.focus({ preventScroll: true });
    setLastAction(`Guide: ${p.title}`);
    return host;
  }
  return { open, list, state: S };
}
