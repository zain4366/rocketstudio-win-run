// Fly Day pages (T17; UI_SPEC 5.20, A4): Certification & Competition (UX-CE1 level and organisation picker with the motor-class
// check, UX-CE2 checklist; CERT-01) and Flight Card (UX-FC1; RPT-06). Rules come from the dated, sourced rules file
// (data/rules/cert_rules.json, PLAN C9) through the sidecar; every answer says it is guidance, and a level's classes can be edited
// (risk table: wrong safety guidance taken as authoritative). The card's values come from the solved project; a field that cannot be
// filled says "Missing: ..." and what to do; a value whose module is stale is marked. The pages compute nothing.
import { h, icon, debounce } from "../dom.js";
import { pageFrame, setLastAction, pageWarnings, openDrawer } from "../shell.js";
import { card } from "../components/card.js";
import { segmented } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { kpi } from "../components/kpi.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { onProject } from "../project.js";
import { renderDoc, thumbnails } from "./report_view.js";
import { openPage } from "../search.js";
import { TABS as PACK_TABS } from "./packs.js";
import { arcTab } from "./arc.js";

const note = (kind, text, id) => { const b = banner(kind, text); if (id) b.id = id; return b; };   // a banner with an id (e2e)
const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const errText = (e) => { const i = (e && e.info) || {}; return `${i.message || (e && e.message) || e}${i.fix ? `. ${i.fix}` : ""}`; };
const CLASSES = "ABCDEFGHIJKLMNOP".split("");
const STATUS = { done: ["Done", "circle-check", "success"], ready: ["Ready to export", "file-text", "info"], warning: ["Warning", "triangle-exclamation-point", "warning"],
  failed: ["Not met", "circle-x", "danger"], open: ["Open", "circle-question-mark", "neutral"], manual: ["Tick when done", "clipboard", "neutral"],
  stale: ["Stale", "triangle-exclamation-point", "warning"] };
const VERDICT = { pass: ["Certification motor for this level", "circle-check", "success"], below: ["Below this level", "triangle-exclamation-point", "warning"],
  above: ["Above this level", "triangle-exclamation-point", "warning"] };

const DOCS = [["Flight card", "What the range safety officer reads and signs", "flight-card", null], ["Design review", "The rocket, its flight and its checks", "reports", "Builder"],
  ["Checks against the competition's guide", "IREC: each point with its limit and a verdict", "certification", "IREC checks"],
  ["Checks against the Rocketry Challenge rules", "American Rocketry Challenge: the season's rules, the eggs and the score", "certification", "Rocketry Challenge"], ["Ejection charges and vent holes", "Black powder, shear pins and vents, with lines for the ground tests", "structures", "Charge & vents"], ["Failure modes and effects", "What can fail and what is done about it", "certification", "FMEA"],
  ["Document packs", "Level 1, 2 and 3 and the competition pack: the documents you choose in one PDF with a cover and contents", "certification", "Document packs"]];

function chip([text, ic, tone]) { return h(`span.badge.${tone}`, icon(ic), h("span", text)); }
function figure(caption) { const body = h("div.figure-fill"); return { el: h("figure.sheet-figure.sheet-figure-auto", h("figcaption.figure-cap", h("span", caption)), body), body }; }

// ============================================================================ Certification (UX-CE1, UX-CE2)
export function certPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badgeHost = h("div.state-badges");
  frame.badgeRow.prepend(badgeHost);
  const S = { st: null };
  const guideHost = h("div", { id: "cert-guide" });
  const pickHost = h("div", { id: "cert-pick" });
  const limHost = h("div", { id: "cert-limits" });
  const srcHost = h("div", { id: "cert-source" });
  inputsHost.append(guideHost, card({ title: "Organisation and level (CE1)", collapsible: false, body: [pickHost] }),
    card({ title: "Class limits for this level (editable)", body: [limHost] }), card({ title: "Rules file", body: [srcHost] }));
  const kpis = h("div.kpi-row.sheet-kpis", { id: "cert-kpis" });
  const checkFig = figure("Motor class against the level (CERT-01)");
  const listFig = figure("What this level usually needs (CE2)");
  sheets.Level.append(kpis, checkFig.el);
  sheets.Checklist.append(listFig.el);
  // T25: the documents one by one (each on its own page) and the packs that bind them (UX-CE3 to CE5, packs.js)
  sheets.Documents.append(card({ title: "Documents for this flight", collapsible: false, body: h("ul.cert-docs", { id: "cert-docs" }, DOCS.map(([title, what, page, tab]) => h("li.cert-item", h("div.cert-item-text", h("div", title), h("div.small.muted", what)),
    h("button.btn.small", { type: "button", onclick: () => openPage(page, tab) }, icon("arrow-right"), "Open")))) }));
  const more = Object.fromEntries(Object.entries({ ...PACK_TABS, "Rocketry Challenge": arcTab }).filter(([t]) => sheets[t]).map(([t, make]) => [t, make(sheets[t])]));
  const loadMore = (t) => { if (more[t]) more[t].load().catch((e) => put(sheets[t], banner("error", errText(e)))); };

  async function post(path, body, what) {
    try { S.st = await api.post(path, body); render(); setLastAction(what); } catch (e) { toastError("Not changed", e); }
  }

  function render() {
    const st = S.st;
    if (!st) return;
    put(guideHost, note("warning", st.guidance, "cert-banner"));
    const org = st.organisations.find((o) => o.id === st.selection.org) || st.organisations[0];
    const orgSel = h("select.unit-select", { id: "cert-org", "aria-label": "Organisation" }, st.organisations.map((o) => h("option", { value: o.id, selected: o.id === org.id || null }, `${o.name} (${o.id})`)));
    orgSel.addEventListener("change", () => post("/v1/cert/select", { org: orgSel.value, level: st.selection.level || null }, `Organisation: ${orgSel.value}`));
    const lv = segmented({ label: "Level", options: [["", "None"], ...org.levels.map((l) => [l.level, l.level])], value: st.selection.level || "",
      onChange: (v) => post("/v1/cert/select", { org: org.id, level: v || null }, v ? `Level ${v}` : "No level") });
    const L = org.levels.find((x) => x.level === st.selection.level);
    put(pickHost, h("div.field", h("label.field-label", { for: "cert-org" }, "Organisation"), orgSel), h("div.field", h("span.field-label", "Level"), lv),
      L ? h("div.cert-rule", { id: "cert-rule" }, h("p", L.rule), h("p.small.muted", `Read ${L.date} from ${L.source}`)) : h("p.small.muted", "Choose a level to check the motor and list what it usually needs."));
    if (L) {
      const sel = (key, val, label) => {
        const s = h("select.unit-select", { id: `cert-${key}`, "aria-label": label }, CLASSES.map((c) => h("option", { value: c, selected: c === val || null }, c)));
        s.addEventListener("change", () => post("/v1/cert/limits", { org: org.id, level: L.level, [key]: s.value }, `${label}: ${s.value}`));
        return h("div.field", h("label.field-label", { for: `cert-${key}` }, label), s);
      };
      const edited = Object.keys(L.edited || {}).length;
      put(limHost, sel("min_class", L.min_class, "Lowest class"), sel("max_class", L.max_class, "Highest class"),
        h("p.small.muted", edited ? `Edited by you (the rules file says ${L.file_min_class} to ${L.file_max_class}); stored in this project.` : `As the rules file says (${L.file_min_class} to ${L.file_max_class}).`),
        edited ? h("button.btn.small", { type: "button", id: "cert-limits-reset", onclick: () => post("/v1/cert/limits", { org: org.id, level: L.level, min_class: L.file_min_class, max_class: L.file_max_class }, "Class limits reset") }, icon("rotate-ccw"), "Use the rules file") : null);
    } else put(limHost, h("p.small.muted", "Choose a level first."));
    put(srcHost, h("p.small", `Dated ${st.rules.date}.`), h("p.small.muted", st.rules.source), h("p.small.muted", "Edit data/rules/cert_rules.json (each entry needs a date and a source) or the class limits here."));
    // KPIs
    const ch = st.check;
    put(kpis, 
      kpi({ label: "Total impulse", value: st.motor.total_impulse_Ns, kind: "impulse", id: "cert-kpi-it" }),
      h("div.kpi", { role: "group", "aria-label": "Motor class", id: "cert-kpi-class" }, h("div.kpi-label", "Motor class"), h("div.kpi-value", h("span.num", (ch && ch.motor_class) || st.motor.class || "—"))),
      kpi({ label: "Stability margin", value: st.margin_cal, kind: "stability", id: "cert-kpi-margin" }),
      kpi({ label: "Checklist items done", value: st.checklist.length ? st.done : null, kind: "ratio", id: "cert-kpi-checks", numOpts: { sig: Math.max(1, String(st.done).length) }, calcContext: { items: st.checklist.length } }));
    put(checkFig.body, ch ? h("div.cert-check", { id: "cert-check", dataset: { verdict: ch.verdict } }, chip(VERDICT[ch.verdict]), h("p", ch.why), h("p.small", ch.rule),
      h("p.small.muted", `${st.guidance} Rule read ${ch.date} from ${ch.source}.`))
      : emptyState({ iconName: "badge-check", text: st.selection.level ? "Put a motor in the rocket (Rocket Designer or Motor Library) to check its class." : "Choose your organisation and level on the left.",
        action: st.selection.level ? "Open the Rocket Designer" : null, onAction: () => { location.hash = "#/designer"; } }));
    put(listFig.body, st.checklist.length ? h("ul.cert-list", { id: "cert-checklist" }, st.checklist.map((it) => {
      const tick = it.check === "manual" ? h("input", { type: "checkbox", id: `cert-item-${it.id}`, checked: it.status === "done" || null, "aria-label": `${it.text}: done` }) : null;
      if (tick) tick.addEventListener("change", () => post("/v1/cert/item", { id: it.id, done: tick.checked }, `${it.text}: ${tick.checked ? "done" : "open"}`));
      return h("li.cert-item", { dataset: { status: it.status, id: it.id } }, tick, h("div.cert-item-text", h("div", it.text), h("div.small.muted", it.why)),
        chip(STATUS[it.status] || STATUS.open), it.page ? h("button.btn.small", { type: "button", onclick: () => { location.hash = `#/${it.page}`; } }, icon("arrow-right"), "Open") : null);
    }), h("p.small.muted", st.guidance)) : emptyState({ iconName: "clipboard-check", text: "Choose a level to see what it usually needs." }));
    put(badgeHost, pageWarnings(id, st.open && st.selection.level ? st.open : 0, () => { frame.setTab(1); }));
  }

  async function load() {
    try { S.st = await api.get("/v1/cert/state"); render(); } catch (e) { put(guideHost, banner("error", errText(e))); }
  }
  function show(t) { for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t; loadMore(t); }
  load();
  const reloadSoon = debounce(() => { if (!frame.el.hidden) { load(); if (!sheets[pg.tab] || !sheets[pg.tab].contains(document.activeElement) || document.activeElement.tagName !== "TEXTAREA") loadMore(pg.tab); } }, 250);
  onProject(() => reloadSoon());
  const pg = { el: frame.el, frame, tab: "Level", state: S, reload: load, more, select: (org, level) => post("/v1/cert/select", { org, level }, "Level chosen"),
    onVisible: (on) => { if (on) { load(); loadMore(pg.tab); } } };
  window.__cert = pg;
  return pg;
}

// ============================================================================ Flight Card (UX-FC1, RPT-06)
const CARD_INPUTS = [["flyer", "Flyer", "name on the card"], ["member_number", "Member number", "organisation number"], ["date", "Date", "today if empty"],
  ["site_name", "Launch site", "site or club field"]];

export function cardPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const inputsHost = h("div.inputs-stack");
  const frame = pageFrame(id, { tabs: p.tabs, inputs: inputsHost, results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badgeHost = h("div.state-badges");
  frame.badgeRow.prepend(badgeHost);
  const S = { st: null, exported: null };
  const fieldsHost = h("div", { id: "fc-inputs" });
  const overHost = h("div", { id: "fc-overrides" });
  const exportNote = h("p.small.muted", { id: "fc-export-note", "aria-live": "polite" });
  inputsHost.append(card({ title: "On the card", collapsible: false, body: [fieldsHost] }),
    card({ title: "Edit a field by hand", body: [overHost] }),
    card({ title: "Print", collapsible: false, body: [h("div.btn-row", h("button.btn.primary", { type: "button", id: "fc-export", onclick: () => exportCard() }, icon("download"), "Export PDF"),
      h("button.btn", { type: "button", id: "fc-open", onclick: () => openPdf() }, icon("external-link"), "Open PDF")), exportNote,
    h("p.small.muted", "Print preview in the light theme always. Sign-off boxes for the flyer and the RSO/LCO.")] }));
  const bannerHost = h("div", { id: "fc-banner" });
  const kpis = h("div.kpi-row.sheet-kpis", { id: "fc-kpis" });
  const table = h("div", { id: "fc-fields" });
  sheets.Card.append(bannerHost, kpis, table);
  const prevHost = h("div.rp-preview.rp-big", { id: "fc-preview" });
  const prevThumbs = h("div");
  sheets["Print preview"].append(h("div.rp-split", prevThumbs, prevHost));

  async function save(card, what) {
    try { S.st = await api.post("/v1/flycard/fields", { card }); render(); setLastAction(what); } catch (e) { toastError("Not saved", e); }
  }

  function render() {
    const st = S.st;
    if (!st) return;
    const c = st.card || {};
    put(fieldsHost, ...CARD_INPUTS.map(([key, label, ph]) => {
      const i = h("input.text-field", { id: `fc-in-${key}`, type: "text", value: c[key] || "", placeholder: ph, "aria-label": label, maxlength: "120" });
      i.addEventListener("change", () => save({ [key]: i.value.trim() }, `${label} ${i.value.trim() ? "set" : "cleared"}`));
      return h("div.field", h("label.field-label", { for: `fc-in-${key}` }, label), i);
    }), h("p.small.muted", st.cert && st.cert.level ? `Certification: ${st.cert.level} (${st.cert.org}), from the Certification page.` : "Choose your level on the Certification page."));
    const ov = c.overrides || {};
    const pick = h("select.unit-select", { id: "fc-ov-field", "aria-label": "Field" }, st.fields.filter((f) => f.status !== "signoff").map((f) => h("option", { value: f.id }, f.label)));
    const txt = h("input.text-field", { id: "fc-ov-text", type: "text", placeholder: "text to print instead", "aria-label": "Text to print", maxlength: "160" });
    put(overHost, h("div.field", h("label.field-label", { for: "fc-ov-field" }, "Field"), pick), h("div.field", h("label.field-label", { for: "fc-ov-text" }, "Text"), txt),
      h("button.btn.small", { type: "button", id: "fc-ov-set", onclick: () => { if (txt.value.trim()) save({ overrides: { ...ov, [pick.value]: txt.value.trim() } }, "Field entered by hand"); } }, icon("check"), "Use this text"),
      Object.keys(ov).length ? h("ul.fc-ov-list", Object.entries(ov).map(([k, v]) => h("li", h("span", `${(st.fields.find((f) => f.id === k) || {}).label || k}: ${v}`),
        h("button.icon-btn", { type: "button", "aria-label": `Remove the hand entry for ${k}`, onclick: () => { const o = { ...ov }; delete o[k]; save({ overrides: o }, "Hand entry removed"); } }, icon("x"))))) : null,
      h("p.small.muted", "Hand entries print as typed and are marked \"entered by hand\": they are not from the solved project."));
    const s = st.status || {};
    put(bannerHost, 
      (s.stale || []).length ? note("warning", `Stale: ${s.stale.map((m) => m.title).join(", ")} changed after these values were solved. Fields that read it are marked (stale).`, "fc-stale") : null,
      st.missing.length ? note("info", `Missing on the card: ${st.missing.join(", ")}. Each says what to do.`, "fc-missing") : null);
    const val = (fid) => st.fields.find((f) => f.id === fid) || {};
    put(kpis, 
      kpi({ label: "Total impulse", value: S.nums.it, kind: "impulse", id: "fc-kpi-it" }),
      kpi({ label: "Lift-off mass", value: S.nums.mass, kind: "mass", id: "fc-kpi-mass" }),
      kpi({ label: "Stability margin", value: S.nums.margin, kind: "stability", id: "fc-kpi-margin" }),
      kpi({ label: "Apogee", value: S.nums.apogee, kind: "apogee", id: "fc-kpi-apogee" }),
      kpi({ label: "Rail-exit speed", value: S.nums.rail, kind: "speed", id: "fc-kpi-rail" }));
    put(table, h("table.fc-table", { "aria-label": "Flight card fields" }, h("tbody", st.fields.filter((f) => f.status !== "signoff").map((f) =>
      h("tr", { dataset: { field: f.id, status: f.status, stale: f.stale ? "1" : "" } }, h("th", { scope: "row" }, f.label),
        h(`td${f.status === "missing" ? ".fc-missing" : ""}`, f.status === "missing" ? [icon("triangle-exclamation-point"), " ", f.flag] : f.text))))),
    h("div.fc-sign", st.fields.filter((f) => f.status === "signoff").map((f) => h("div.fc-sign-box", h("div", f.label), h("div.small.muted", "Sign at the pad")))));
    const v = renderDoc(st.doc, { id: "fc-pages" });
    put(prevHost, v.el);
    put(prevThumbs, thumbnails(v));
    pg.view = v;
    put(badgeHost, stateBadge((s.stale || []).length ? "stale" : st.missing.length ? "unsolved" : "solved"),
      pageWarnings(id, st.missing.length + (s.stale || []).length, () => openDrawer("warnings", warningsPanel({ warnings: [...st.missing.map((m) => ({ severity: "note", what: `Missing: ${m}` })),
        ...(s.stale || []).map((m) => ({ severity: "warning", what: `${m.title} is stale` }))] }))));
  }

  async function load() {
    try {
      // the live numbers only when the project has a rocket (no request that can only answer "no design")
      const ps = await api.get("/v1/project/status");
      const hasDesign = !!(ps.modules || {}).design;
      const [st, live, fl] = await Promise.all([api.get("/v1/flycard/state"), hasDesign ? api.post("/v1/design/live", {}).catch(() => ({})) : Promise.resolve({}),
        api.get("/v1/flight/state").catch(() => ({}))]);
      const sm = ((fl && fl.result) || {}).summary || {};
      S.nums = { it: (((live || {}).motor || {}).configuration || {}).total_impulse_Ns ?? null, mass: ((live || {}).mass || {}).launch_kg ?? null,
        margin: (live || {}).margin_cal ?? null, apogee: sm.apogee_agl_m ?? null, rail: sm.rail_exit_speed_m_s ?? null };
      S.st = st;
      render();
    } catch (e) { put(bannerHost, banner("error", errText(e))); }
  }

  async function exportCard() {
    try {
      const r = await api.post("/v1/reports/export", { kind: "flight_card" });
      S.exported = r;
      exportNote.textContent = `Saved ${r.name} in the export folder.`;
      setLastAction(`Flight card exported: ${r.name}`);
      toast("success", "Flight card exported", { message: r.path });
      return r;
    } catch (e) { toastError("The flight card was not written", e); return null; }
  }
  function openPdf() { const rid = (S.exported && S.exported.id) || (S.st && S.st.id); if (rid) window.open(`/v1/reports/pdf?id=${rid}`, "_blank", "noopener"); }
  function show(t) { for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t; }
  S.nums = {};
  load();
  const reloadSoon = debounce(() => { if (!frame.el.hidden) load(); }, 250);
  onProject(() => reloadSoon());
  const pg = { el: frame.el, frame, tab: "Card", state: S, reload: load, exportCard, save, onVisible: (on) => { if (on) load(); } };
  window.__flightcard = pg;
  return pg;
}
