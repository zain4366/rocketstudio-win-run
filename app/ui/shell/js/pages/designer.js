// Rocket Designer page (T13, T24; UI_SPEC 5.9; UX-RD1, RD2, RD3, RD4, RD6, RD7, RD8; DES-07, DES-08, DES-09, DES-10, DES-11, DES-13..16, STR-07;
// QA-04; CERT-07 Simple-mode path). The T6 layout: input column on the left (input level: full layout or quick mode, the Add palette,
// the component tree), the 2-D or 3-D view in the middle with the stability bar under it, the component editor on the right,
// and the bottom strip that is always visible. Sub-tabs: Side view · 3D view · Design aids · Budgets · Parts & build · Export · Photo studio (backlog).
//
// The page computes nothing: every edit goes to the sidecar as a command (/v1/design/edit), which stores it (undo,
// 100 steps; a drag is one step) and answers with the changed scene items and the live numbers. Live numbers are
// "newest request wins": one request in flight and at most one waiting; a waiting drag step is replaced by the next
// one, so the numbers on screen follow the pointer with at most one computation of delay (QA-04, ADR-013 decision 3).
import { h, icon, announce, uid, nextFrame } from "../dom.js";
import { showCalculationFor } from "../components/modal.js";
import { pageFrame, setLastAction, openDrawer, pageWarnings, shell } from "../shell.js";
import { card } from "../components/card.js";
import { segmented, numberInput } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { banner, toast, toastError } from "../components/toast.js";
import { popover, tooltip } from "../components/overlay.js";
import { verifyBadge } from "../components/badge.js";
import { api } from "../api.js";
import { refresh, project } from "../project.js";
import { format, setNum, onUnits, displayUnit } from "../format.js";
import { onPrefs, prefs } from "../prefs.js";
import { createTree } from "../designer/tree.js";
import { createView } from "../designer/view2d.js";
import { createView3d } from "../designer/view3d.js";
import { aidsPage } from "../designer/aids.js";
import { budgetsPage } from "../designer/budgets.js";
import { partsPage } from "../designer/parts.js";
import { exportsPage } from "../designer/exports.js";
import { createEditor } from "../designer/editor.js";
import { glyph, TYPE_LABEL } from "../designer/glyphs.js";

// where each type may sit (rocketstudio.design.model.PARENTS), for drag feedback in the tree; the sidecar decides
const INSIDE = ["body_tube", "inner_tube", "tube_coupler", "nose_cone", "transition"];
const SURFACE = ["body_tube", "nose_cone", "transition", "inner_tube"];
const PARENTS = { stage: ["rocket"], booster: ["stage", "body_tube", "nose_cone", "transition", "inner_tube"],
  pod_set: ["body_tube", "nose_cone", "transition", "stage", "inner_tube"], nose_cone: ["stage", "booster", "pod_set"],
  transition: ["stage", "booster", "pod_set"], body_tube: ["stage", "booster", "pod_set"] };
for (const t of ["inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block", "parachute", "streamer", "shock_cord", "mass_component"]) PARENTS[t] = INSIDE;
for (const t of ["launch_lug", "rail_button", "add_on", "trapezoid_fins", "elliptical_fins", "freeform_fins", "tube_fins"]) PARENTS[t] = SURFACE;
const canHold = (pt, t) => (PARENTS[t] || []).includes(pt);

const errText = (e) => { const i = (e && e.info) || {}; return [i.message || (e && e.message) || String(e), i.fix].filter(Boolean).join(". "); };

// T17: the strip's numbers and where Show calculation finds them in the live answer (kind for the formatter, value getter)
const STRIP_CALC = {
  length: ["length", (L) => L.length_m], diameter: ["length", (L) => L.diameter_m], mass: ["mass", (L) => (L.mass || {}).launch_kg],
  mass0: ["mass", (L) => (L.mass || {}).without_motor_kg], cg: ["length", (L) => L.cg_x_m], cp: ["length", (L) => L.cp_x_m],
  margin: ["stability", (L) => L.margin_cal], apogee: ["apogee", (L) => (L.apogee || {}).apogee_m],
};

export function designerPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i > 0 })]));
  const left = h("div.rd-left", { id: "rd-left" });
  const frame = pageFrame(id, { tabs: p.tabs, inputs: left, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const S = { design: null, revision: -1, sel: [], mounts: [], palette: [], live: null, scene: null, seq: 0, shownSeq: -1, inflight: null, pending: null,
    queue: Promise.resolve(), clipboard: null, unit: { symbol: "mm", factor: 1000 }, next: null, configs: [], busyEdits: 0,
    perf: { samples: [], drag: null, engineWorst: null }, compById: new Map(), parentOf: new Map(), tab: p.tabs[0], loadSeq: 0 };

  // ------------------------------------------------------------------ left column: input level (DES-10), palette (RD2), tree (RD1)
  const levelSeg = segmented({ label: "Flight inputs", small: true, value: "full", options: [["full", "Full layout"], ["quick", "Quick: mass, diameter, Cd"]],
    onChange: (v) => command({ op: "quick", fields: { enabled: v === "quick" } }) });
  levelSeg.id = "rd-level";
  const quickHost = h("div", { id: "rd-quick" });
  const levelCard = card({ title: "Flight inputs", id: "rd-level-card", collapsible: false, body: [levelSeg, quickHost] });
  const palHost = h("div.rd-palette", { id: "rd-palette", role: "toolbar", "aria-label": "Add component" });
  const why = h("div.rd-why", { id: "rd-pal-why", "aria-live": "polite" });
  const palCard = card({ title: "Add component", id: "rd-pal-card", collapsible: true, body: [palHost, why] });
  const tree = createTree({
    onSelect: (ids) => setSelection(ids, "tree"),
    onCommand: (c) => command(c),
    onContext: (action, ids, cid) => { if (action === "edit") { const f = document.querySelector("#rd-editor input, #rd-editor select"); if (f) f.focus(); announce(`${ids.length} parts are selected: a change in the editor goes to all of them`); return; } if (action === "add-child") { setSelection([cid], "tree"); const b = palHost.querySelector(".rd-pbtn:not([aria-disabled=true])"); if (b) b.focus(); announce("Choose what to add from the Add component palette"); } },
    canHold, onCopy: (ids) => copy(ids), onPaste: (pid) => paste(pid),
  });
  const treeTools = h("div.rd-tree-tools",
    tbtn("copy", "Duplicate (Ctrl+D)", () => S.sel.length && command({ op: "duplicate", ids: S.sel }), "rd-dup"),
    tbtn("trash", "Delete (Delete)", () => S.sel.length && command({ op: "delete", ids: S.sel }), "rd-del"),
    tbtn("arrow-up", "Move up (Alt+Up)", () => S.sel.length === 1 && command({ op: "reorder", id: S.sel[0], delta: -1 }), "rd-up"),
    tbtn("arrow-down", "Move down (Alt+Down)", () => S.sel.length === 1 && command({ op: "reorder", id: S.sel[0], delta: 1 }), "rd-down"));
  const treeCard = card({ title: "Components", id: "rd-tree-card", collapsible: false, body: [treeTools, tree.el] });
  treeCard.classList.add("rd-tree-card");
  left.append(levelCard, palCard, treeCard);

  function tbtn(ic, label, fn, idv) {
    const b = h("button.icon-btn", { type: "button", "aria-label": label, id: idv, onclick: fn }, icon(ic));
    tooltip(b, label);
    return b;
  }

  // ------------------------------------------------------------------ centre: view (RD3), stability bar, editor (RD6), strip (RD7)
  const view = createView({
    onSelect: (cid, multi) => { if (!cid) return; setSelection(multi ? (S.sel.includes(cid) ? S.sel.filter((x) => x !== cid) : [...S.sel, cid]) : [cid], "view"); },
    onHover: (it) => hoverText(it),
    onFinDrag: (cid, v, phase) => finDrag(cid, v, phase),
    unit: S.unit,
  });
  const backSeg = segmented({ label: "View", small: true, value: "side", options: [["side", "Side"], ["back", "Back"]], onChange: (v) => view.setBack(v === "back") });
  backSeg.id = "rd-viewseg";
  const dial = h("input", { type: "range", min: "0", max: "360", step: "1", value: "0", id: "rd-dial", "aria-label": "Rotate about the axis (degrees)" });
  const dialOut = h("output", { for: "rd-dial" }, "0°");
  dial.addEventListener("input", () => { view.setPhi(+dial.value * Math.PI / 180); dialOut.textContent = `${dial.value}°`; });
  view.V.onPhi = (phi) => { const d = Math.round(phi * 180 / Math.PI) % 360; dial.value = String(d); dialOut.textContent = `${d}°`; };
  view.V.onBack = (b) => backSeg.setValue(b ? "back" : "side");
  const viewbar = h("div.rd-viewbar", backSeg, h("label.rd-dial", { for: "rd-dial" }, "Rotate", dial, dialOut), h("span.grow"),
    tbtn("zoom-in", "Zoom in (+)", () => zoomBy(1.25), "rd-zin"),
    tbtn("zoom-out", "Zoom out (-)", () => zoomBy(0.8), "rd-zout"),
    tbtn("maximize-2", "Fit (0)", () => view.fit(), "rd-fit"));
  function zoomBy(f) { view.V.scale *= f; view.V.ox = view.V.w / 2 - (view.V.w / 2 - view.V.ox) * f; view.V.oy = view.V.h / 2 - (view.V.h / 2 - view.V.oy) * f; view.invalidate(); }
  const stab = { mark: h("div.rd-stab-mark", { hidden: true }), value: h("div.rd-stab-value", { id: "rd-stab-value", "aria-live": "polite" }, "—") };
  const ZMAX = 4;
  const zone = (a, b, cls) => h(`div.rd-stab-zone.${cls}`, { style: `left:${(a / ZMAX) * 100}%;width:${((b - a) / ZMAX) * 100}%` });
  // UX-RD3 zones from the project's SET-09 stability limit (the live answer's guide; T14), never from numbers written here
  stab.track = h("div.rd-stab-track", { "aria-hidden": "true" }, stab.mark);
  const stabBar = h("div.rd-stab", { id: "rd-stab", role: "group", "aria-label": "Stability margin against the guideline" },
    h("span.rd-stab-label", "Stability"), stab.track, stab.value);
  function drawZones(g) {
    if (!g || stab.gkey === `${g.min_cal}/${g.max_cal}`) return;
    stab.gkey = `${g.min_cal}/${g.max_cal}`;
    const lo = Math.max(0, Math.min(ZMAX, g.min_cal)), hi = Math.max(lo, Math.min(ZMAX, g.max_cal));
    stab.track.replaceChildren(zone(0, lo, "low"), zone(lo, hi, "ok"), zone(hi, ZMAX, "low"), stab.mark);
    stabBar.setAttribute("aria-label", `Stability margin against the guideline (${g.min_cal} to ${g.max_cal} calibers)`);
  }
  const editor = createEditor({ onCommand: (c, o) => command(c, o), onMotorPick: (mid, anchor) => pickMotor(mid, anchor), kpiOf: (cs) => kpiOf(cs),
    onCluster: (b) => cluster(b), onPreview: (ids, k, v) => { if (view3) view3.previewLook(ids, k, v); }, onShow: () => { openTab("3D view"); make3d().setMode("realistic"); },
    isTop: (cid) => { const st = ((S.design && S.design.rocket.children) || []).filter((c) => c.type === "stage"); return !!st.length && st[0].id === cid; } });
  editor.parentOf = (cid) => S.parentOf.get(cid);
  const strip = {};
  const stripEl = h("div.rd-strip", { id: "rd-strip", role: "region", "aria-label": "Rocket totals and live estimate" },
    ...[["length", "Length"], ["diameter", "Diameter"], ["mass", "Lift-off mass"], ["mass0", "Without motor"], ["cg", "CG"], ["cp", "CP"],
      ["margin", "Stability margin"], ["apogee", "Apogee (live estimate)"], ["motor", "Motor"], ["warnings", "Warnings"]].map(([k, label]) => {
      strip[k] = h("span.rd-strip-value", { id: `rd-strip-${k}` }, "—");
      // T17 (HLP-02, UX-HE1 core): every number of the strip opens Show calculation, as every KPI card does
      const calcBtn = STRIP_CALC[k] ? h("button.icon-btn.rd-strip-calc", { type: "button", "aria-label": `${label}: show calculation`, title: "Show calculation",
        onclick: () => { const L = S.live || {}; const [kind, get] = STRIP_CALC[k]; showCalculationFor(`rd-strip-${k}`, { value: get(L), kind }); } }, icon("sigma")) : null;
      return h("div.rd-strip-item", { dataset: STRIP_CALC[k] ? { k, kpi: `rd-strip-${k}` } : { k } }, h("span.rd-strip-label", label), strip[k], calcBtn);
    }), (strip.busy = h("span.rd-strip-busy", { "aria-live": "off" })));
  const viewcol = h("div.rd-viewcol", viewbar, view.el, stabBar);
  const main = h("div.rd-main", viewcol, editor.el);
  const body = h("div.rd-body", { id: "rd-body" }, main, stripEl);
  const emptyHost = h("div", { id: "rd-empty" });
  const bannerHost = h("div", { id: "rd-banner" });
  sheets["Side view"].append(bannerHost, emptyHost, body);
  // T24: the 3-D view stands in the same place as the side view, with the editor, the stability bar and the strip; the other tabs keep the strip
  let view3 = null;
  const ctx = { command: (c, o) => command(c, o), has: (cid) => S.compById.has(cid), open: (cid) => { openTab("Side view"); setSelection([cid], "edit"); },
    importFile: () => importFile(), saved: async (rev) => { S.revision = rev; refresh().catch(() => {}); },
    applied: async (st, said) => { await refresh(); applyState(st); await load(); setLastAction(said); toast("success", said, { message: "Undo brings the old rocket back." }); } };
  const pages = { "Design aids": aidsPage(ctx), Budgets: budgetsPage(ctx), "Parts & build": partsPage(ctx), Export: exportsPage(ctx) };
  for (const [t, q] of Object.entries(pages)) sheets[t].append(q.el);
  sheets["Photo studio"].append(emptyState({ iconName: "image", text: "Photo studio (UX-RD5) is in the backlog: visual polish with no engineering value for v1 (PLAN 15)." }));
  const badgeHost = h("div.state-badges", { id: "rd-badges" });
  frame.badgeRow.prepend(badgeHost);

  // ------------------------------------------------------------------ data flow
  async function loadUnit() {
    try {
      const sym = await displayUnit("length");
      const r = await format({ value: 1, kind: "length", unit: sym });
      S.unit = { symbol: r.unit_text || sym, factor: r.value_in_unit };
      view.setUnit(S.unit);
    } catch (_) { /* keep mm */ }
  }

  async function load() {
    // newest load wins: the project can change several times in a row (wizard: new project, mode, rocket), and an
    // older load that finishes last must not show an older state
    const my = ++S.loadSeq;
    changed();
    let st;
    try { st = await api.get("/v1/design/state"); } catch (e) { bannerHost.replaceChildren(banner("error", `The rocket could not be read: ${errText(e)}`)); return; }
    if (my !== S.loadSeq) return;
    applyState(st);
    if (!st.has_design) return;
    try {
      const sc = await api.post("/v1/design/scene", {});
      if (my !== S.loadSeq) return;
      view.setScene(sc);
      S.scene = sc;
      changed();
    } catch (e) { bannerHost.replaceChildren(banner("error", errText(e))); }
    await requestLive();
    if (my !== S.loadSeq) return;
    const n = window.__rsNext;
    if (n && n.page === "designer" && !frame.el.hidden) { window.__rsNext = null; nextStep(n.step); }
  }

  function applyState(st) {
    S.revision = st.revision;
    S.mounts = st.mounts || [];
    S.configs = st.configurations || [];
    // the "Next step" line belongs to its rocket: gone when the step is done or another project is open
    const flown = S.nextMount && !S.mounts.some((m) => m.id === S.nextMount && m.motor);
    if ((S.next === "motor" && !S.mounts.some((m) => !m.motor)) || (S.next === "stability" && flown)) { S.next = null; bannerHost.replaceChildren(); }
    if (!st.has_design) {
      S.design = null;
      S.warnKey = null;
      pageWarnings(id, 0);
      body.hidden = true;
      emptyHost.replaceChildren(emptyState({ iconName: "rocket", text: "This project has no rocket yet. Start from the starter rocket (nose cone, body tube with a 38 mm motor mount, fins, parachute), from an empty rocket, or import a design file (.ork, .rkt or .CDX1).",
        action: "Start from the starter rocket", onAction: () => start("starter"), secondary: "Start an empty rocket", onSecondary: () => start("empty") }),
      h("div.empty-actions", h("button.btn", { type: "button", id: "rd-import", onclick: () => importFile() }, icon("file"), "Import a design file…"),
        h("button.btn", { type: "button", id: "rd-wizard", onclick: () => import("./wizard.js").then((m) => m.openWizard()) }, icon("plus"), "New-project wizard…")));
      emptyHost.hidden = false;
      renderPalette(st.palette || []);
      tree.render(null, [], []);
      renderBadges();
      arrange();
      return;
    }
    emptyHost.hidden = true;
    body.hidden = false;
    S.design = st.design;           // arrange() shows the empty state for a project without a rocket: it must know the new one
    arrange();
    setDesign(st.design);
    renderPalette(st.palette || []);
    refreshPalette();
  }

  function setDesign(d) {
    S.design = d;
    S.compById.clear();
    S.parentOf.clear();
    const walk = (c, p) => { S.compById.set(c.id, c); S.parentOf.set(c.id, p); for (const k of c.children || []) walk(k, c.id); };
    walk(d.rocket, null);
    S.sel = S.sel.filter((x) => S.compById.has(x));
    tree.render(d, S.sel, S.mounts);
    editor.render(S.sel.map((x) => S.compById.get(x)), S.mounts);
    renderQuick();
    if (view3) view3.setDesign(S.compById);
  }

  // ------------------------------------------------------------------ 3-D view and the table pages (T24)
  function make3d() {
    if (view3) return view3;
    view3 = createView3d({ onSelect: (cid, multi) => setSelection(multi ? (S.sel.includes(cid) ? S.sel.filter((x) => x !== cid) : [...S.sel, cid]) : [cid], "view"),
      onHover: (part, cid) => (part.type === "motor" ? h("span", h("strong", "Motor"), " · ", ((S.live || {}).motor || {}).designations ? S.live.motor.designations.join(" + ") : "") : hoverText(view.V.sideById.get(cid) || part)) });
    view3.setDesign(S.compById);
    view3.setSelection(S.sel);
    viewcol.insertBefore(view3.bar, stabBar);
    viewcol.insertBefore(view3.el, stabBar);
    window.__designer.view3 = view3;
    return view3;
  }
  // what a tab shows is fetched when it is open and something changed: one request at a time, the last state wins
  const stale = new Set(["3D view", ...Object.keys(pages)]), busy = new Set();
  function changed() { for (const t of ["3D view", ...Object.keys(pages)]) stale.add(t); freshen(); }
  async function freshen() {
    const t = S.tab;
    if (!stale.has(t) || busy.has(t) || frame.el.hidden) return;
    if (t !== "Design aids" && !S.design) return;
    stale.delete(t);
    busy.add(t);
    try {
      if (t === "3D view") { const v = make3d(); v.setScene(await api.post("/v1/design/scene3d", { have: v.have() })); } else await pages[t].load();
    } catch (e) { if (S.design) toastError(`${t} was not brought up to date`, e); } finally { busy.delete(t); }
    if (stale.has(t) && S.tab === t) freshen();
  }
  const openTab = (t) => frame.setTab(p.tabs.indexOf(t));
  /** Puts the shared pieces (banner, empty state, view with editor, strip) where the open tab needs them. */
  function arrange() {
    const t = S.tab, sheet = sheets[t], views = t === "Side view" || t === "3D view", page = pages[t];
    if (t === "Photo studio") return;
    if (page) {
      sheet.prepend(bannerHost, emptyHost);
      sheet.append(stripEl);
      emptyHost.hidden = !!S.design || t === "Design aids";
      page.el.hidden = !S.design && t !== "Design aids";
      stripEl.hidden = !S.design;
      return;
    }
    if (views) {
      const three = t === "3D view";
      if (stripEl.parentElement !== body) body.append(stripEl);
      stripEl.hidden = false;
      sheet.append(bannerHost, emptyHost, body);
      emptyHost.hidden = !!S.design;
      viewbar.hidden = view.el.hidden = three;
      if (three) make3d();
      if (view3) view3.bar.hidden = view3.el.hidden = !three;
    }
  }

  // DES-07: a cluster and the motors that light in it are one step
  async function cluster(b) {
    try {
      const r = await api.post("/v1/design/cluster", b);
      S.revision = r.revision;
      await refresh();
      await load();
      setLastAction(r.configurations_changed ? `Cluster of ${r.motors}; the motor configurations follow` : `Cluster of ${r.motors}`);
    } catch (e) { toastError("The cluster was not changed", e); await reloadQuiet(); }
  }

  async function start(kind) {
    try {
      const st = await api.post("/v1/design/new", { kind });
      await refresh();
      applyState(st);
      await load();
      setLastAction(kind === "empty" ? "Started an empty rocket" : "Started from the starter rocket");
      tree.focus();
    } catch (e) { toastError("The rocket was not created", e); }
  }

  // ------------------------------------------------------------------ commands (UX-X4) with live numbers (QA-04)
  /** One edit (or a list applied as one edit). opts: {coalesce, light, measure: "drag"|"mass", t_input}. */
  function command(cmd, opts = {}) {
    const t_input = opts.t_input || performance.now();
    const body = { ...(Array.isArray(cmd) ? { commands: cmd } : { command: cmd }), live: true, scene: "diff", design: !opts.light, fmt: fmtSpec() };
    if (opts.coalesce) body.coalesce = opts.coalesce;
    const job = { body, t_input, measure: opts.measure || null, seq: ++S.seq, opts };
    body.seq = job.seq;
    if (opts.coalesce) {                                        // a drag: latest wins, one in flight
      const prev = S.pending;
      S.pending = job;
      if (prev) job.carried = [prev, ...(prev.carried || [])];
      pump();
      return Promise.resolve();
    }
    S.queue = S.queue.then(() => send(job));
    return S.queue;
  }

  function pump() {
    if (S.inflight || !S.pending) return;
    const job = S.pending;
    S.pending = null;
    S.inflight = job;
    send(job).finally(() => { S.inflight = null; pump(); });
  }

  async function send(job) {
    S.busyEdits++;
    strip.busy.textContent = "updating…";
    try {
      const r = await api.post("/v1/design/edit", job.body);
      S.revision = r.revision;
      if (r.design) setDesign(r.design);
      else for (const c of job.body.commands || [job.body.command]) if (c && c.op === "set") patchLocal(c, !!job.opts.coalesce);
      if (r.scene) { view.setScene(r.scene); }
      if (r.info && r.info.select && r.info.op !== "set" && r.info.op !== "hide" && r.info.op !== "lock") setSelection(r.info.select, "edit");
      else view.setSelection(S.sel);
      if (r.live) await showLive(r.live, job);
      if (r.info && r.info.op && !job.opts.coalesce) setLastAction(describe(job.body));
      // during a drag only the edit and its numbers travel; the palette, the project status (undo count, dirty dot)
      // and the editor fields follow once the pointer rests (QA-04: nothing competes with the drag's requests)
      if (job.opts.coalesce) afterDrag();
      else { refreshPalette(); refresh().catch(() => {}); changed(); }
    } catch (e) {
      toast("error", "That edit was not made", (e && e.info) || { message: String(e.message || e) });
      if (job.measure) S.perf.errors = (S.perf.errors || 0) + 1;
      await reloadQuiet();
    } finally {
      S.busyEdits--;
      if (!S.busyEdits) strip.busy.textContent = "";
    }
  }

  let dragTimer = 0;
  function afterDrag() {
    clearTimeout(dragTimer);
    dragTimer = setTimeout(() => {
      if (S.pending || S.inflight) { afterDrag(); return; }
      editor.update(S.sel.map((x) => S.compById.get(x)).filter(Boolean));
      refreshPalette();
      refresh().catch(() => {});
      changed();
    }, 150);
  }

  function patchLocal(cmd, quiet = false) {
    for (const cid of cmd.ids || []) {
      const c = S.compById.get(cid);
      if (!c) continue;
      const parts = cmd.path.split(".");
      let o = c;
      for (const k of parts.slice(0, -1)) o = o[k] = o[k] || {};
      o[parts[parts.length - 1]] = cmd.value;
    }
    if (!quiet) editor.update(S.sel.map((x) => S.compById.get(x)).filter(Boolean));
  }

  function describe(b) {
    const c = b.command || (b.commands || [])[0] || {};
    const what = { add: "Added", delete: "Deleted", move: "Moved", reorder: "Reordered", duplicate: "Duplicated", paste: "Pasted", set: "Changed",
      hide: "Changed visibility of", lock: "Changed lock of", quick: "Changed the flight inputs", preset: "Applied a preset to" }[c.op] || "Edited";
    const field = (p) => ({ "overrides.mass_kg": "the mass override", "overrides.cg_m": "the CG override", "overrides.cd": "the Cd override",
      "appearance.color": "the colour", "appearance.opacity": "the opacity", "appearance.texture": "the surface pattern", "appearance.sides": "the fin sides", "appearance.decals": "the decals", comment: "the notes", "position.offset": "the position", "position.method": "the position reference",
      points: "the fin outline", motor_mount: "the motor mount" }[p] || `the ${p.split(".").pop().replace(/_(m|kg|rad|s)$/, "").replace(/_/g, " ")}`);
    return c.op === "add" ? `${what} ${TYPE_LABEL[c.type] || c.type}` : c.op === "set" ? `${what} ${field(c.path)}` : what;
  }

  // the page's unit system: the live answer comes back with its numbers formatted (no second round trip, QA-04)
  function fmtSpec() {
    return { system: prefs.unit_system === "Imperial" ? "Imperial" : "SI", overrides: prefs.unit_system === "Custom" ? (prefs.unit_overrides || {}) : {},
      sci: prefs.sci_notation !== false, ...(prefs.decimals >= 0 ? { decimals: prefs.decimals } : {}) };
  }

  function requestLive() {
    const seq = ++S.seq;
    return api.post("/v1/design/live", { seq, fmt: fmtSpec() }).then((L) => showLive(L, { seq, t_input: performance.now() })).catch(() => {});
  }

  async function showLive(L, job) {
    if (!L || L.superseded || L.error) {
      if (L && L.error) { strip.warnings.textContent = L.error.message; S.warnKey = null; }
      return;
    }
    if (L.seq != null && L.seq < S.shownSeq) return;         // an older answer never replaces newer numbers
    S.shownSeq = L.seq != null ? L.seq : S.shownSeq;
    S.live = L;
    if (L.engine_ms != null) S.perf.engineWorst = Math.max(S.perf.engineWorst || 0, L.engine_ms);
    view.setLive(L);
    await renderLive(L);
    await nextFrame();                                        // painted
    const t = performance.now();
    const done = [job, ...(job.carried || [])].filter((j) => j && j.measure && !j.recorded);
    for (const j of done) { j.recorded = true; S.perf.samples.push({ measure: j.measure, ms: t - j.t_input, seq: j.seq, shown: L.seq }); }
  }

  async function renderLive(L) {
    const quick = L.mode === "quick";
    const T = L.text || {};
    const set = (k, v, kind) => (v == null || !Number.isFinite(v) ? (strip[k].textContent = "n/a") : T[k] ? (strip[k].textContent = T[k]) : setNum(strip[k], v, kind));
    await Promise.all([
      set("length", L.length_m, "length"), set("diameter", L.diameter_m, "length"), set("mass", L.mass && L.mass.launch_kg, "mass"),
      set("mass0", L.mass && L.mass.without_motor_kg, "mass"), set("cg", L.cg_x_m, "length"), set("cp", L.cp_x_m, "length"),
    ]);
    strip.margin.dataset.raw = L.margin_cal == null ? "" : String(L.margin_cal);
    strip.apogee.dataset.raw = L.apogee ? String(L.apogee.apogee_m) : "";
    strip.margin.dataset.seq = String(L.seq ?? "");
    if (L.margin_cal == null) { strip.margin.textContent = quick ? "n/a (quick mode)" : "n/a"; }
    else if (T.margin && T.margin_pct) strip.margin.textContent = `${T.margin} · ${T.margin_pct} %`;   // T17: the shared formatter
    else strip.margin.textContent = `${L.margin_cal.toFixed(2)} cal · ${L.margin_pct_length.toFixed(1)} %`;
    if (L.apogee) { if (T.apogee) strip.apogee.textContent = T.apogee; else await setNum(strip.apogee, L.apogee.apogee_m, "apogee"); }
    else strip.apogee.textContent = `— ${L.apogee_why || ""}`.trim();
    strip.motor.textContent = (L.motor && L.motor.designations && L.motor.designations.length) ? L.motor.designations.join(" + ") : "none";
    // the strip, the status bar and an open warnings panel say the same; written only when the warnings changed (a drag asks many times a second)
    const nw = (L.warnings || []).length, warnKey = JSON.stringify([L.warnings, L.method]);
    if (warnKey !== S.warnKey) {
      S.warnKey = warnKey;
      const open = () => openDrawer("warnings", warningsPanel({ warnings: (L.warnings || []).map((w) => ({ severity: "warning", what: w })), methods: [L.method.name, L.method.apogee, L.method.stability], leftOut: L.method.effects_left_out }));
      pageWarnings(id, nw, open);
      strip.warnings.replaceChildren(nw ? h("button.link-btn", { type: "button", id: "rd-warn-btn", onclick: () => shell.pageWarn.get(id).onOpen() }, `${nw}`) : "0");
    }
    strip.warnings.parentElement.classList.toggle("warn", nw > 0);
    // stability bar (UX-RD3: calibers and % of length, coloured against the SET-09 guideline)
    drawZones(L.guide);
    stab.value.dataset.status = L.stability_status;
    if (L.margin_cal == null) { stab.value.textContent = quick ? "n/a in quick mode (no geometry)" : `n/a ${L.stability_note || ""}`; stab.mark.hidden = true; }
    else {
      const g = L.guide || {};
      const word = { green: "within the guideline", amber: L.margin_cal < g.min_cal ? `below the ${g.min_cal} cal guideline` : `above ${g.max_cal} cal (over-stable)`,
        red: "unstable: CP ahead of CG" }[L.stability_status] || "";
      stab.value.textContent = `${L.margin_cal.toFixed(2)} cal · ${L.margin_pct_length.toFixed(1)} % of length · ${word}`;
      stab.mark.hidden = false;
      stab.mark.style.left = `${Math.max(0, Math.min(ZMAX, L.margin_cal)) / ZMAX * 100}%`;
    }
    renderBadges(L);
    if (!S.inflight && !S.pending) editor.update(S.sel.map((x) => S.compById.get(x)).filter(Boolean));
  }

  function renderBadges(L) {
    badgeHost.replaceChildren(...(L ? [verifyBadge(L.badge || "ESTIMATE"), h("span.badge.neutral", { title: L.method.apogee }, "Live estimate")] : []));
  }

  async function reloadQuiet() { try { applyState(await api.get("/v1/design/state")); view.setScene(await api.post("/v1/design/scene", {})); await requestLive(); } catch (_) { /* shown on next load */ } }

  // ------------------------------------------------------------------ selection, palette
  function setSelection(ids, from) {
    S.sel = ids.filter((x) => S.compById.has(x));
    if (from !== "tree") tree.select(S.sel);
    view.setSelection(S.sel);
    if (view3) view3.setSelection(S.sel);
    editor.render(S.sel.map((x) => S.compById.get(x)), S.mounts);
    refreshPalette();
  }

  let palSeq = 0;
  async function refreshPalette() {
    if (!S.design) return;
    const my = ++palSeq;
    try {
      const r = await api.post("/v1/design/palette", { selected: S.sel[0] || null });
      if (my === palSeq) renderPalette(r.buttons);
    } catch (_) { /* keep the last palette */ }
  }

  function renderPalette(buttons) {
    S.palette = buttons;
    const focusKey = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.key;
    const groups = [...new Set(buttons.map((b) => b.group))];
    palHost.replaceChildren(...groups.map((g) => h("div.rd-pgroup", h("span.rd-pgroup-label", g),
      h("div.rd-pbtns", buttons.filter((b) => b.group === g).map((b) => {
        const btn = h("button.rd-pbtn", { type: "button", id: `rd-add-${b.key}`, dataset: { key: b.key }, "aria-label": `Add ${b.label}${b.enabled ? "" : `: ${b.reason}`}`,
          "aria-disabled": String(!b.enabled), onclick: () => add(b) }, glyph(b.key));
        tooltip(btn, b.enabled ? `Add ${b.label}` : `${b.label}: ${b.reason}`);
        btn.addEventListener("focus", () => { why.textContent = b.enabled ? `${b.label}: Enter adds it${b.parent && S.compById.get(b.parent) ? ` to ${S.compById.get(b.parent).name}` : ""}` : `${b.label} is unavailable: ${b.reason}`; });
        btn.addEventListener("mouseenter", () => { why.textContent = b.enabled ? "" : `${b.label}: ${b.reason}`; });
        return btn;
      })))));
    if (focusKey) { const again = palHost.querySelector(`[data-key="${focusKey}"]`); if (again) again.focus(); }
  }

  async function add(b) {
    if (!b.enabled) { why.textContent = `${b.label} is unavailable: ${b.reason}`; announce(why.textContent); return; }
    await command({ op: "add", type: b.key, parent: b.parent });
    announce(`Added ${b.label}`);
  }

  // ------------------------------------------------------------------ clipboard (UX-X6)
  async function copy(ids) {
    try {
      const r = await api.post("/v1/design/copy", { ids });
      S.clipboard = r.items;
      setLastAction(`Copied ${ids.length} part${ids.length > 1 ? "s" : ""}`);
      if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(JSON.stringify({ rocketstudio_components: r.items })).catch(() => {});
    } catch (e) { toastError("Nothing was copied", e); }
  }
  async function paste(pid) {
    let items = S.clipboard;
    if (!items && navigator.clipboard && navigator.clipboard.readText) {
      try { const t = JSON.parse(await navigator.clipboard.readText()); items = t.rocketstudio_components; } catch (_) { /* nothing usable */ }
    }
    if (!items) { toast("info", "Nothing to paste", { message: "Copy a part first (Ctrl+C)." }); return; }
    const target = S.compById.get(pid);
    const into = target && items.every((it) => canHold(target.type, it.type)) ? pid : S.parentOf.get(pid);
    command({ op: "paste", items, parent: into || pid });
  }

  // ------------------------------------------------------------------ view helpers
  function hoverText(it) {
    const mass = h("span.num", "…");
    if (Number.isFinite(it.mass_kg)) setNum(mass, it.mass_kg, "mass");
    return h("span", h("strong", it.name), " · ", TYPE_LABEL[it.type] || it.type, " · ", mass);
  }

  function kpiOf(cs) {
    if (cs.length !== 1 || !S.scene) return {};
    const it = view.V.sideById.get(cs[0].id);
    if (!it) return {};
    return { mass: it.mass_kg, length: it.x1 - it.x0, cg: it.cg_x_m, x0: it.x0 };
  }

  // fin drag in the view: span and sweep, one undo step, numbers live (QA-04)
  function finDrag(cid, v, phase) {
    if (phase === "start") { S.perf.drag = { key: uid("drag"), steps: 0 }; return; }
    if (phase === "end") { S.perf.drag = null; return; }
    const c = S.compById.get(cid);
    if (!c || !S.perf.drag) return;
    const cmds = [{ op: "set", ids: [cid], path: "span_m", value: +v.span_m.toFixed(6) }];
    if (c.type === "trapezoid_fins") cmds.push({ op: "set", ids: [cid], path: "sweep_m", value: +v.sweep_m.toFixed(6) });
    S.perf.drag.steps++;
    command(cmds.length === 1 ? cmds[0] : cmds, { coalesce: S.perf.drag.key, light: true, measure: "drag", t_input: v.t_input });
  }

  // ------------------------------------------------------------------ quick mode (DES-10)
  function renderQuick() {
    const q = (S.design && S.design.quick) || null;
    const on = !!(q && q.enabled);
    levelSeg.setValue(on ? "quick" : "full");
    if (!on) { quickHost.replaceChildren(h("p.rd-quick-note", "Stability and the live apogee come from the full component layout.")); return; }
    quickHost.replaceChildren(
      numberInput({ label: "Lift-off mass without motor", quantity: "mass", value: q.mass_kg, id: "rd-q-mass", inline: true, min: 1e-3, max: 1e5,
        onCommit: (v) => command({ op: "quick", fields: { mass_kg: v } }, { measure: "mass" }) }),
      numberInput({ label: "Reference diameter", quantity: "length", value: q.diameter_m, id: "rd-q-dia", inline: true, min: 1e-3, max: 5,
        onCommit: (v) => command({ op: "quick", fields: { diameter_m: v } }) }),
      numberInput({ label: "Drag coefficient", quantity: "ratio", value: q.cd, id: "rd-q-cd", inline: true, min: 0.01, max: 5,
        onCommit: (v) => command({ op: "quick", fields: { cd: v } }) }),
      h("p.rd-quick-note", "Quick mode flies this mass, diameter and Cd with the configuration's motor; stability shows n/a."));
  }

  // ------------------------------------------------------------------ motor (CERT-07 path)
  async function pickMotor(mountId, anchor) {
    const search = h("input.text-field", { "aria-label": "Search motors", placeholder: "Search motors (class, name)", id: "rd-motor-search" });
    const list = h("div.combo-list", { role: "listbox", "aria-label": "Motors", style: "max-height:300px;overflow:auto", id: "rd-motor-list" });
    // motors that fit the mount first (its inner diameter), as a motor chooser does; the box widens the list
    const mc = S.compById.get(mountId) || {};
    const fitMm = mc.outer_radius_m > 0 ? Math.round(2000 * (mc.outer_radius_m - (mc.thickness_m || 0)) * 10) / 10 : null;
    const fit = h("input", { type: "checkbox", id: "rd-motor-fit", checked: !!fitMm, disabled: !fitMm });
    const fitRow = h("label.rd-check", fit, fitMm ? `Only motors that fit this mount (${fitMm} mm)` : "The mount has no inner diameter yet");
    const count = h("p.muted.small", { id: "rd-motor-count" });
    let seq = 0;
    const run = async () => {
      const my = ++seq;
      try {
        const filters = { text: search.value, limit: 60, sort: "class" };
        if (fit.checked && fitMm) filters.diameters_mm = [fitMm];
        const r = await api.post("/v1/motors/query", { filters });
        if (my !== seq) return;                       // a newer search is on its way
        count.textContent = r.matches > r.records.length ? `Showing ${r.records.length} of ${r.matches}: type to narrow the list` : `${r.matches} motor${r.matches === 1 ? "" : "s"}`;
        list.replaceChildren(...r.records.map((m) => h("button.menu-item", { type: "button", role: "option", dataset: { key: m.key },
          onclick: async () => {
            pop.close();
            try {
              const st = await api.post("/v1/design/motor", { mount_id: mountId, key: m.key });
              const guided = S.next === "motor";
              applyState(st);
              view.setScene(await api.post("/v1/design/scene", {}));
              await requestLive();
              await refresh();
              setLastAction(`Motor ${m.designation} in the mount`);
              if (guided) { S.next = "stability"; S.nextMount = mountId; bannerHost.replaceChildren(banner("info", "Next: check the stability margin under the view, then fly it on the Flight page.")); }
            } catch (e) { toastError("The motor was not set", e); }
          } }, `${m.designation} · ${(m.stats && m.stats.designation) || m.class || ""} · ${Math.round((m.diameter_m || 0) * 1000)} mm`)));
        if (!r.records.length) list.replaceChildren(h("p.muted.small", fit.checked && fitMm ? `No motor of ${fitMm} mm matches. Clear "Only motors that fit" or import .eng or .rse files in the Motor Library.` : "No motor matches. Import .eng or .rse files in the Motor Library."));
      } catch (e) { if (my === seq) list.replaceChildren(h("p.muted.small", errText(e))); }
    };
    search.addEventListener("input", run);
    fit.addEventListener("change", run);
    const pop = popover(anchor, h("div", { style: "width:340px" }, search, fitRow, count, list), { label: "Choose a motor" });
    await run();
    search.focus();
  }

  // ------------------------------------------------------------------ design files of other programs (DES-13 through the sidecar)
  function importFile() {
    const fi = h("input", { type: "file", accept: ".ork,.rkt,.CDX1,.cdx1", hidden: true });
    document.body.append(fi);
    fi.addEventListener("change", async () => {
      const f = fi.files[0];
      fi.remove();
      if (!f) return;
      if (f.size > 760000) { toast("error", `${f.name} is too large to import`, { message: `${Math.round(f.size / 1000)} kB; up to 760 kB (design files are usually under 200 kB).`, fix: "Remove large decal images from the file, then import it again." }); return; }
      try {
        const buf = new Uint8Array(await f.arrayBuffer());
        let bin = "";
        for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
        const st = await api.post("/v1/design/import", { name: f.name, base64: btoa(bin) });
        await refresh();
        applyState(st);
        await load();
        const w = (st.import && st.import.warnings) || [];
        S.imported = w;
        toast(w.length ? "info" : "success", `Imported ${f.name}`, { message: w.length ? `${w.length} notes: ${w.slice(0, 2).join("; ")}` : "Every part was read." });
        if (w.length) bannerHost.replaceChildren(banner("info", `${f.name}: ${w.length} note${w.length > 1 ? "s" : ""} on what was read differently.`, { action: "Show them", onAction: () => openDrawer("inspector", h("div", { id: "rd-import-notes" }, h("h3", "Notes of the import"), h("ul.rd-report", w.map((x) => h("li", x))))) }));
        setLastAction(`Imported ${f.name}`);
      } catch (e) { toastError("The design file was not imported", e); }
    });
    fi.click();
  }

  // ------------------------------------------------------------------ page lifecycle
  function show(t) {
    S.tab = t;
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    arrange();
    seen(true);
    freshen();
  }
  function seen(on) {
    view.setVisible(on && S.tab === "Side view");
    if (view3) view3.setVisible(on && S.tab === "3D view" && !!S.design);
  }

  document.addEventListener("keydown", (e) => {
    if (frame.el.hidden || !S.design) return;
    const inView = view.el.contains(document.activeElement) || (view3 && view3.el.contains(document.activeElement));
    if (inView && e.key === "Delete" && S.sel.length) { e.preventDefault(); command({ op: "delete", ids: S.sel }); }
    if (inView && (e.ctrlKey || e.metaKey) && (e.key === "d" || e.key === "D") && S.sel.length) { e.preventDefault(); command({ op: "duplicate", ids: S.sel }); }
  });
  onUnits(() => { loadUnit(); if (S.design) requestLive(); });
  onPrefs(() => { view.readColors(); if (view3) view3.readColors(); loadUnit(); });

  const pg = { el: frame.el, frame, tab: p.tabs[0], state: S, reload: load, open: ctx.open,
    onState: (st) => { if (st && st.revision !== S.revision && !S.inflight && !S.busyEdits) { S.revision = st.revision; load(); } },
    onVisible: (v) => { seen(v); if (v) freshen(); if (v && window.__rsNext && window.__rsNext.page === "designer") load(); } };

  function nextStep(step) {
    S.next = step;
    if (step === "motor") {
      const m = S.mounts[0];
      if (m) setSelection([m.id], "edit");
      bannerHost.replaceChildren(banner("info", "Next step: choose a motor for the motor mount (Choose motor… in the editor on the right)."));
      setTimeout(() => { const b = document.getElementById("rd-choose-motor"); if (b) { b.classList.add("rd-next"); b.focus(); } }, 300);
    } else if (step === "import") { importFile(); }
  }

  window.__designer = { S, view3, pages, freshen, changed, view, tree, editor, command, load, requestLive, nextStep, bench: (s, rb) => view.bench(s, rb), start };
  loadUnit();
  load();
  return pg;
}
