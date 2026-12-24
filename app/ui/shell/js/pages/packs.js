// Certification & Competition, the tabs of T25: Document packs (UX-CE3; CERT-02, CERT-03), IREC checks (UX-CE4; CERT-09) and FMEA (UX-CE5;
// CERT-10). flyday.js certPage puts them behind its own tabs. What a pack holds and lacks, the guide's points with their verdicts and the
// failure table with its products come from the sidecar (/v1/packs, /v1/irec, /v1/fmea); every edit is one undo step of the project.
import { h, icon } from "../dom.js";
import { api } from "../api.js";
import { fmt } from "../format.js";
import { card } from "../components/card.js";
import { segmented, numberInput } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { banner, toast, toastError } from "../components/toast.js";
import { modal } from "../components/modal.js";
import { contextMenu } from "../components/context_menu.js";
import { plot, closePlots } from "../components/plot.js";
import { setLastAction } from "../shell.js";
import { openPage } from "../search.js";
import { seriesInUnit } from "./sheet.js";
import { project, marksOf } from "../project.js";
import { pluginMarks } from "../components/badge.js";

const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const chip = ([text, ic, tone], extra) => h(`span.badge.${tone}`, extra || {}, icon(ic), h("span", text));

/** Write a report and say where it is. */
async function write(kind, format, what, openIt = false) {
  try {
    const r = await api.post("/v1/reports/export", { kind, format });
    setLastAction(`${what} exported: ${r.name}`);
    toast("success", `${what} exported`, { message: r.path });
    if (openIt && r.id) window.open(`/v1/reports/pdf?id=${r.id}`, "_blank", "noopener");
    return r;
  } catch (e) { toastError(`${what} was not written`, e); return null; }
}
const writeButtons = (kind, what, id) => h("div.btn-row", h("button.btn.primary", { type: "button", id: `${id}-pdf`, onclick: () => write(kind(), "pdf", what()) }, icon("download"), "Export as one PDF"),
  h("button.btn", { type: "button", id: `${id}-html`, onclick: () => write(kind(), "html", what()) }, icon("file-text"), "Export as one HTML file"),
  h("button.btn", { type: "button", id: `${id}-open`, onclick: () => write(kind(), "pdf", what(), true) }, icon("external-link"), "Export and open the PDF"));

// ============================================================================ Document packs (UX-CE3)
const DOC = { ready: ["circle-check", "success"], stale: ["triangle-exclamation-point", "warning"], template: ["info", "info"], missing: ["circle-x", "danger"], not_needed: ["minus", "neutral"] };

export function packsTab(host) {
  let st = null;
  const patch = async (body, what) => { try { st = await api.post("/v1/packs/set", body); if (what) setLastAction(what); render(); } catch (e) { toastError("Not changed", e); render(); } };
  function render() {
    const s = st, chosen = s.documents.filter((d) => d.chosen), missing = chosen.filter((d) => d.status === "missing");
    const pick = segmented({ label: "Pack", options: s.packs.map((p) => [p.id, p.title]), value: s.pack, onChange: (v) => patch({ pack: v }, `Pack: ${v}`) });
    pick.id = "pk-pick";
    const choose = (d, yes) => patch({ docs: { [s.pack]: s.documents.filter((x) => (x.id === d.id ? yes : x.chosen)).map((x) => x.id) } }, `${d.title}: ${yes ? "in the pack" : "left out"}`);
    const goTo = (d) => openPage(d.page, d.tab);
    const rows = s.documents.map((d) => h("tr", { dataset: { doc: d.id, status: d.status } },
      h("td", h("input", { type: "checkbox", id: `pk-doc-${d.id}`, "aria-label": `${d.title} in the pack`, checked: d.chosen || null, onchange: (e) => choose(d, e.target.checked) })),
      h("th", { scope: "row" }, h("label", { for: `pk-doc-${d.id}` }, d.title), h("div.small.muted", d.what)),
      h("td", chip([s.words[d.status], ...DOC[d.status]]), (d.status === "missing" || d.status === "stale") && d.why ? h("div.small.pk-why", d.why) : null),
      h("td", h("div.btn-row", d.status === "missing" || d.status === "stale" ? h("button.btn.small", { type: "button", id: `pk-go-${d.id}`, "aria-label": `Go and make: ${d.title}`, onclick: () => goTo(d) }, icon("arrow-right"), d.status === "stale" ? "Go and solve again" : "Go and make it") : null,
        d.texts.map((t) => { const x = s.texts.find((y) => y.id === t); return h("button.btn.small", { type: "button", id: `pk-text-${t}`, "aria-label": `Edit the text ${x.title}`, onclick: () => edit(t) }, x.edited ? icon("check") : icon("file-text"), x.title); })))));
    put(host, h("div.pk-head", pick, h("p.small.muted", `${s.packs.find((p) => p.id === s.pack).for}. ${s.guidance}`)),
      card({ title: s.title, collapsible: false, id: "pk-card", subtitle: `${chosen.length} of ${s.documents.length} documents chosen${missing.length ? `, ${missing.length} of them cannot be made yet` : ""}`, body: [
        h("table.pk-table", { id: "pk-documents" }, h("thead", h("tr", ["", "Document", "State", ""].map((t) => h("th", { scope: "col" }, t)))), h("tbody", rows)),
        missing.length ? banner("warning", `Still missing: ${missing.map((d) => d.title).join(", ")}. The pack is written without them and says so in its contents.`) : null,
        writeButtons(() => st.kind, () => st.title, "pk-export")] }));
  }
  function edit(id) {
    const t = st.texts.find((x) => x.id === id);
    const area = h("textarea.text-field.pk-area", { id: "pk-area", rows: "14", "aria-label": t.title, maxlength: "8000" });
    area.value = t.text;
    modal({ title: t.title, wide: true, label: `Text ${t.title}`, body: h("div.pk-edit", h("p.small.muted", t.hint), area, h("p.small.muted", t.title.startsWith("Checklist") ? "Each line prints as one step with a box to tick." : "Each line prints as a paragraph.")),
      actions: [...(t.edited ? [{ label: "Back to the template", onClick: () => patch({ texts: { [id]: null } }, `${t.title}: back to the template`) }] : []), { label: "Cancel" },
        { label: "Save the text", primary: true, onClick: () => patch({ texts: { [id]: area.value } }, `${t.title} saved`) }] });
    requestAnimationFrame(() => requestAnimationFrame(() => area.focus()));
  }
  return { load: async () => { st = await api.get("/v1/packs"); render(); }, state: () => st, edit };
}

// ============================================================================ IREC checks (UX-CE4)
const VERDICT = { pass: ["Pass", "circle-check", "success"], fail: ["Fail", "circle-x", "danger"], na: ["Not checked", "circle-question-mark", "neutral"] };
const SUFFIX = { percent: " % of the length", diameters: " diameters" };
const show = async (v, kind) => (v === null || v === undefined ? "—" : SUFFIX[kind] ? `${(await fmt(v, "ratio", { sig: 3 })).text}${SUFFIX[kind]}` : (await fmt(v, kind)).text);

export function irecTab(host) {
  let st = null, seq = 0;
  const graph = h("div", { id: "ir-graph" });
  const setLimit = async (r, x, v) => { try { st = await api.post("/v1/irec/limit", { rule: r.id, field: x.field, value: v }); setLastAction(`${r.title}: limit ${v === null ? "back to the guide's" : "changed"}`); render(); } catch (e) { toastError("The limit was not changed", e); render(); } };
  function limitInput(r, x) {
    const label = `${r.title}, ${x.label}`;
    if (!SUFFIX[x.kind]) return numberInput({ id: `ir-lim-${r.id}-${x.field}`, label, quantity: x.kind === "speed" ? "speed" : "altitude", kind: x.kind, value: x.value, min: 0, max: 1e5, inline: true, onCommit: (v) => setLimit(r, x, v) });
    const f = h("input.num-field", { type: "text", inputmode: "decimal", id: `ir-lim-${r.id}-${x.field}`, "aria-label": label, value: String(x.value) });
    f.addEventListener("change", () => { const v = Number(f.value.trim().replace(",", ".")); if (!f.value.trim() || !Number.isFinite(v)) { toast("error", "Enter a number"); f.value = String(x.value); return; } setLimit(r, x, v); });
    return h("div.num-input", f, h("span.set-unit.muted", SUFFIX[x.kind].trim()));
  }
  function render() {
    const s = st, src = s.source, my = ++seq;
    const rows = s.rows.map((r) => {
      const kind = r.limits.length ? r.limits[0].kind : null, val = h("span.mono", "…");
      const text = r.id === "dual_deployment" ? Promise.resolve(r.value === null ? "—" : `${r.value} events`) : r.id === "static_fire_csv" ? Promise.resolve(r.value === null ? "—" : `${r.value} records`) : kind ? show(r.value, kind) : Promise.resolve("—");
      text.then((t) => { if (my === seq) val.textContent = t; }).catch(() => {});
      return h("tr", { dataset: { rule: r.id, verdict: r.verdict } }, h("th", { scope: "row" }, r.title, h("div.small.muted", `${r.what} · ${src.year}, ${r.section}`), h("details.small", h("summary", "How it is checked"), r.how)),
        h("td", val), h("td.ir-limits", r.limits.length ? r.limits.map((x) => h("div.ir-limit", h("span.small.muted", x.label), limitInput(r, x),
          x.edited ? h("button.btn.small", { type: "button", id: `ir-back-${r.id}-${x.field}`, title: `The guide says ${x.file_value}`, onclick: () => setLimit(r, x, null) }, icon("rotate-ccw"), "The guide's") : null)) : h("span.small.muted", "in the pack")),
        h("td", chip(VERDICT[r.verdict]), r.why ? h("div.small", r.why) : null, r.verdict !== "pass" ? h("button.btn.small", { type: "button", "aria-label": `Open the page for ${r.title}`, onclick: () => openPage(r.page) }, icon("arrow-right"), "Open the page") : null));
    });
    const ready = s.records.filter((x) => x.ready);
    const rec = h("select.unit-select", { id: "ir-record", "aria-label": "Static fire" }, ready.map((x) => h("option", { value: x.id }, x.name || x.id)));
    const marks = marksOf(["flight"]);
    put(host, (() => { const b = banner("warning", s.guidance); b.id = "ir-guidance"; return b; })(), marks.length ? h("div", pluginMarks(marks)) : null,
      s.stale ? banner("warning", "The flight is stale: solve it again before you rely on these verdicts.") : null,
      card({ title: "Checks against the competition's guide", collapsible: false, id: "ir-card", subtitle: `${s.count.pass} pass, ${s.count.fail} fail, ${s.count.na} not checked`, body: [
        h("table.pk-table.ir-table", { id: "ir-rows" }, h("thead", h("tr", ["Point of the guide", "This rocket", "Limit", "Verdict"].map((t) => h("th", { scope: "col" }, t)))), h("tbody", rows)),
        h("p.small.muted", s.note),
        h("p.small", { id: "ir-source" }, `${src.title}, ${src.edition}, in force since ${src.date}, ${src.publisher}. `, h("span.mono.wrap", src.url), " ",
          h("button.icon-btn", { type: "button", "aria-label": "Copy the address of the guide", title: "Copy the address", onclick: () => navigator.clipboard.writeText(src.url).then(() => setLastAction("Address copied")).catch(() => {}) }, icon("copy")))] }),
      card({ title: "Altitude, speed and acceleration up to apogee", subtitle: "The graph the guide asks for; the pack prints it too", collapsible: false, body: graph }),
      card({ title: "Static-fire data", subtitle: "Time in seconds, pressure in pascals, thrust in newtons, as the guide asks", collapsible: false, body: ready.length ? h("div.btn-row", rec, h("button.btn", { type: "button", id: "ir-csv", onclick: async () => {
        try { const r = await api.post("/v1/irec/csv", { record_id: rec.value }); setLastAction("Static-fire CSV exported"); toast("success", `${r.samples} samples exported`, { message: r.path }); } catch (e) { toastError("The CSV was not written", e); }
      } }, icon("download"), "Export the CSV")) : h("p.muted", "The project has no static fire with pressure and thrust. Import one on the Test Data page.") }));
  }
  const VARS = [["altitude", "Altitude above ground", "altitude"], ["speed", "Speed", "speed"], ["acceleration", "Acceleration", "acceleration"]];
  async function drawGraph() {
    const f = (project.status && project.status.modules.flight) || {};
    closePlots(graph);
    if (f.status !== "solved" && f.status !== "stale") { put(graph, emptyState({ iconName: "trending-up", text: "Run the flight to see its ascent.", action: "Open the Flight page", onAction: () => { location.hash = "#/flight"; } })); return; }
    let d;
    try { d = await api.post("/v1/flight/series", { vars: VARS.map(([v]) => v) }); } catch (_) { put(graph, h("p.muted", "This flight has no curves.")); return; }
    const alt = d.vars.altitude, top = alt.reduce((k, v, i) => (v > alt[k] ? i : k), 0), t = d.t.slice(0, top + 1);
    const cut = await Promise.all(VARS.map(([v, , kind]) => seriesInUnit([d.vars[v].slice(0, top + 1)], kind)));
    put(graph, VARS.map(([v, label], i) => plot({ id: `ir-plot-${v}`, title: `${label} up to apogee`, x: { label: "Time", unit: "s", values: t }, y: { label, unit: cut[i].unit, size: 72 }, series: [{ label, values: cut[i].arrays[0], role: "current" }],
      height: 170, syncKey: "ir-ascent", filename: `ascent_${v}.csv` })));
  }
  return { load: async () => { st = await api.get("/v1/irec"); render(); await drawGraph(); }, state: () => st };
}

// ============================================================================ FMEA (UX-CE5)
const TEXTS = [["item", "Item"], ["mode", "What can fail"], ["effect", "Effect"], ["cause", "Cause"], ["control", "What is done about it"], ["action", "Still to do"]];

export function fmeaTab(host) {
  let st = null, sort = "group", hiddenToo = false;
  const patch = async (body, what) => { try { st = await api.post("/v1/fmea/set", body); if (what) setLastAction(what); render(); } catch (e) { toastError("Not changed", e); render(); } };
  const score = (r, k) => {
    const s = h("select.unit-select.fm-score", { "aria-label": `${st.scales[k].title} of: ${r.mode}`, dataset: { score: k } }, Array.from({ length: 10 }, (_, i) => h("option", { value: String(i + 1), selected: r[k] === i + 1 || null }, String(i + 1))));
    s.addEventListener("change", () => patch({ rows: { [r.id]: { [k]: Number(s.value) } } }, `${st.scales[k].title} ${s.value}: ${r.mode}`));
    return s;
  };
  function edit(r) {
    const own = !r || r.from === "user", fields = Object.fromEntries(TEXTS.map(([k, label]) => [k, h("textarea.text-field", { id: `fm-in-${k}`, rows: k === "item" ? "1" : "2", "aria-label": label, maxlength: "400" })]));
    for (const [k, f] of Object.entries(fields)) f.value = (r && r[k]) || "";
    const sub = r ? null : h("select.unit-select", { id: "fm-in-subsystem", "aria-label": "Subsystem" }, st.subsystems.map((x) => h("option", { value: x.id }, x.title)));
    modal({ title: r ? "Edit a failure" : "Add a failure", wide: true, body: h("div.fm-edit", sub ? h("div.field", h("label.field-label", { for: "fm-in-subsystem" }, "Subsystem"), sub) : null, TEXTS.map(([k, label]) => h("div.field", h("label.field-label", { for: `fm-in-${k}` }, label), fields[k]))),
      actions: [...(r && r.edited.length && !own ? [{ label: "Back to the template", onClick: () => patch({ rows: { [r.id]: null } }, "Row back to the template") }] : []), { label: "Cancel" }, { label: r ? "Save" : "Add", primary: true, onClick: () => {
        const v = Object.fromEntries(TEXTS.map(([k]) => [k, fields[k].value.trim()]).filter(([k, t]) => (r ? t !== (r[k] || "") : t)));
        if (r) { if (Object.keys(v).length) patch({ rows: { [r.id]: v } }, "Failure changed"); } else patch({ add: { ...v, subsystem: sub.value } }, "Failure added");
      } }] });
    requestAnimationFrame(() => requestAnimationFrame(() => fields[r ? "item" : "mode"].focus()));
  }
  function render() {
    const s = st, visible = s.rows.filter((r) => hiddenToo || !r.hidden);
    const tr = (r) => contextMenu(h(`tr${r.hidden ? ".fm-hidden" : ""}`, { dataset: { row: r.id, from: r.from } }, h("th", { scope: "row" }, r.item || "—"),
      h("td", r.mode, (r.seeds || []).filter((x) => x.text !== r.mode).map((x) => h("div.small.fm-seed", icon("triangle-exclamation-point"), ` Found by the app: ${x.text}`)), r.edited.length ? h("span.small.muted", " (changed by you)") : null),
      h("td", r.effect || "—"), h("td", r.cause || "—"), h("td", r.control || "—", r.action ? h("div.small", h("b", "To do: "), r.action) : null), ...["s", "o", "d"].map((k) => h("td", score(r, k))), h("td.mono.fm-prio", { dataset: { prio: r.priority } }, String(r.priority)),
      h("td", h("div.btn-row", h("button.icon-btn", { type: "button", title: "Edit", "aria-label": `Edit: ${r.mode}`, onclick: () => edit(r) }, icon("settings")),
        h("button.icon-btn", { type: "button", title: r.from === "user" ? "Remove" : r.hidden ? "Show again" : "Hide", "aria-label": `${r.from === "user" ? "Remove" : r.hidden ? "Show again" : "Hide"}: ${r.mode}`, onclick: () => drop(r) }, icon(r.from === "user" ? "trash" : r.hidden ? "eye" : "eye-off"))))),
    [{ label: "Edit", onSelect: () => edit(r) }, { label: r.from === "user" ? "Remove" : r.hidden ? "Show again" : "Hide", onSelect: () => drop(r) }], r.mode);
    const groups = sort === "group" ? s.subsystems.map((g) => [g.title, visible.filter((r) => r.subsystem === g.id)]).filter(([, l]) => l.length) : [[null, [...visible].sort((a, b) => b.priority - a.priority)]];
    const order = segmented({ label: "Order", small: true, options: [["group", "By subsystem"], ["priority", "Highest first"]], value: sort, onChange: (v) => { sort = v; render(); } });
    order.id = "fm-order";
    put(host, (() => { const b = banner("warning", s.note_long); b.id = "fm-note"; return b; })(),
      card({ title: "Failure modes and effects", collapsible: false, id: "fm-card", subtitle: `${visible.filter((r) => !r.hidden).length} rows, ${s.findings.length} from the app's own checks and warnings`, body: [
        h("div.fm-tools", order, h("button.btn", { type: "button", id: "fm-add", onclick: () => edit(null) }, icon("plus"), "Add a failure"),
          s.hidden ? h("label.check", h("input", { type: "checkbox", id: "fm-hidden", checked: hiddenToo || null, onchange: (e) => { hiddenToo = e.target.checked; render(); } }), `Show the ${s.hidden} hidden`) : null),
        h("p.small.muted", ["s", "o", "d"].map((k) => `${s.scales[k].title}: 1 ${s.scales[k].low}, 10 ${s.scales[k].high}`).join(". "), ". Their product says what to work on first."),
        h("div.fm-scroll", { tabindex: "0", role: "region", "aria-label": "Failure table" }, h("table.pk-table.fm-table", { id: "fm-rows" }, h("thead", h("tr", ["Item", "What can fail", "Effect", "Cause", "What is done about it", "S", "O", "D", "S×O×D", ""].map((t) => h("th", { scope: "col" }, t)))),
          groups.map(([title, list]) => h("tbody", title ? h("tr.fm-group", h("th", { colspan: "10", scope: "rowgroup" }, title)) : null, list.map(tr))))),
        writeButtons(() => "fmea", () => "Failure table", "fm-export")] }));
  }
  const drop = (r) => patch(r.from === "user" ? { remove: r.id } : r.hidden ? { show: r.id } : { hide: r.id }, r.from === "user" ? "Failure removed" : r.hidden ? "Failure shown again" : "Failure hidden");
  return { load: async () => { st = await api.get("/v1/fmea"); render(); }, state: () => st, edit };
}

export const TABS = { "Document packs": packsTab, "IREC checks": irecTab, FMEA: fmeaTab };
