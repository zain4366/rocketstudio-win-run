// Test Data, Import tab (UX-TD1, TST-01): drop a CSV (or choose it) -> the first 20 rows -> map each column to a quantity and a
// unit (gauge pressures get the ambient added) -> tare and time zero -> confirm. POST /v1/testdata/sniff proposes the format and
// the mapping; POST /v1/testdata/import parses it (every malformed file is refused with its own message) and adds the record to
// the project as one undo step.
import { h, icon } from "../dom.js";
import { setLastAction } from "../shell.js";
import { segmented } from "../components/inputs.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { refresh } from "../project.js";
import { errText } from "./sheet.js";

const MAX_TEXT = 50_000_000;

export function importTab(ctx) {
  const { sheets } = ctx;
  const sheet = sheets.Import;
  const W = { text: null, file: "", sniff: null, map: {}, kind: "hot_fire", tare: "auto", tzero: "none", ambient: 101325, name: "" };
  const fileIn = h("input", { type: "file", id: "td-file", accept: ".csv,.txt,.tsv,.dat,text/csv,text/plain", hidden: true });
  const drop = h("div.drop-zone", { id: "td-drop", tabindex: "0", role: "button", "aria-label": "Drop a CSV file here or press Enter to choose one" },
    icon("folder-open"), h("p", "Drop a static-fire, hot-fire or cold-flow CSV here, or ", h("button.link-btn", { type: "button", onclick: () => fileIn.click() }, "choose a file")),
    h("p.small.muted", "Comma, semicolon or tab separated; decimal point or comma; comment lines (#, ;) and units in the header are read. The file stays on this computer."));
  const step2 = h("section.wizard-step", { id: "td-step-preview", "aria-label": "Preview" });
  const step3 = h("section.wizard-step", { id: "td-step-mapping", "aria-label": "Column mapping" });
  const step4 = h("section.wizard-step", { id: "td-step-tare", "aria-label": "Tare and time zero" });
  const msg = h("div.sheet-banner", { "aria-live": "polite" });
  sheet.append(h("h3.sheet-h", "1. File"), drop, fileIn, msg, step2, step3, step4);

  async function take(file) {
    msg.replaceChildren();
    if (!file) return;
    if (file.size > MAX_TEXT) { msg.append(banner("error", `The file is larger than ${MAX_TEXT / 1e6} MB: decimate it first.`)); return; }
    W.text = await file.text();
    W.file = file.name;
    W.name = file.name.replace(/\.[^.]+$/, "");
    await sniff();
  }
  fileIn.addEventListener("change", () => take(fileIn.files && fileIn.files[0]));
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); take(e.dataTransfer.files && e.dataTransfer.files[0]); });

  async function sniff() {
    try { W.sniff = await api.post("/v1/testdata/sniff", { text: W.text }); }
    catch (e) { W.sniff = null; msg.replaceChildren(banner("error", `This file cannot be read: ${errText(e)}`)); step2.replaceChildren(); step3.replaceChildren(); step4.replaceChildren(); return; }
    W.map = {};
    for (const c of W.sniff.columns) if (c.quantity) W.map[c.index] = { quantity: c.quantity, unit: c.unit_from_header || W.sniff.quantities[c.quantity].si, gauge: c.gauge };
    W.kind = W.sniff.columns.some((c) => c.quantity === "dp") ? "cold_flow" : "hot_fire";
    renderPreview();
    renderMapping();
    renderTare();
  }

  function renderPreview() {
    const s = W.sniff;
    const head = h("tr", s.columns.map((c) => h("th", { scope: "col" }, c.name)));
    const rows = s.preview.map((r) => h("tr", r.map((x) => h("td.mono", x))));
    step2.replaceChildren(h("h3.sheet-h", `2. Preview: the first ${s.preview.length} of ${s.rows} rows`),
      h("p.small.muted", `${W.file}: ${s.delimiter === "\t" ? "tab" : s.delimiter === " " ? "space" : `"${s.delimiter}"`} separated, decimal "${s.decimal}", ${s.header ? "header row" : "no header row"}${s.comments.length ? `, ${s.comments.length} comment lines` : ""}.`),
      h("div.table-scroll", { tabindex: "0", "aria-label": "Preview of the first rows" }, h("table.preview-table", { id: "td-preview-table" }, h("thead", head), h("tbody", rows))));
  }

  function renderMapping() {
    const s = W.sniff;
    const qopts = [["", "Not used"], ...Object.entries(s.quantities).map(([q, d]) => [q, d.label])];
    const rows = s.columns.map((c) => {
      const m = W.map[c.index] || { quantity: "", unit: "", gauge: false };
      const qsel = h("select", { id: `td-map-q-${c.index}`, "aria-label": `Quantity of column ${c.name}` }, qopts.map(([v, t]) => h("option", { value: v, selected: v === m.quantity }, t)));
      const usel = h("select", { id: `td-map-u-${c.index}`, "aria-label": `Unit of column ${c.name}`, disabled: !m.quantity });
      const gauge = h("input", { type: "checkbox", id: `td-map-g-${c.index}`, checked: !!m.gauge, disabled: !(m.quantity && s.quantities[m.quantity] && s.quantities[m.quantity].si === "Pa") });
      const fillUnits = () => {
        const q = qsel.value;
        usel.replaceChildren(...(q ? s.quantities[q].units : []).map((u) => h("option", { value: u, selected: u === (W.map[c.index] || {}).unit }, u)));
        usel.disabled = !q;
        gauge.disabled = !(q && s.quantities[q].si === "Pa");
      };
      fillUnits();
      qsel.addEventListener("change", () => {
        const q = qsel.value;
        if (!q) delete W.map[c.index];
        else {
          for (const [k, v] of Object.entries(W.map)) if (v.quantity === q && Number(k) !== c.index) { delete W.map[k]; const o = document.getElementById(`td-map-q-${k}`); if (o) o.value = ""; }
          W.map[c.index] = { quantity: q, unit: c.unit_from_header && s.quantities[q].units.includes(c.unit_from_header) ? c.unit_from_header : s.quantities[q].si, gauge: false };
        }
        fillUnits();
        renderCheck();
      });
      usel.addEventListener("change", () => { if (W.map[c.index]) W.map[c.index].unit = usel.value; });
      gauge.addEventListener("change", () => { if (W.map[c.index]) W.map[c.index].gauge = gauge.checked; });
      return h("tr", h("th", { scope: "row" }, c.name), h("td", qsel), h("td", usel), h("td", h("label.check", gauge, "gauge")));
    });
    const amb = h("input.num-field", { type: "text", id: "td-ambient", value: String(W.ambient), inputmode: "decimal", "aria-label": "Ambient pressure for gauge columns, Pa" });
    amb.addEventListener("change", () => { const v = Number(amb.value); if (Number.isFinite(v) && v >= 0) W.ambient = v; else amb.value = String(W.ambient); });
    step3.replaceChildren(h("h3.sheet-h", "3. Map columns to quantities and units"),
      h("table.mapping-table", { id: "td-mapping" }, h("thead", h("tr", h("th", "Column"), h("th", "Quantity"), h("th", "Unit"), h("th", "Pressure"))), h("tbody", rows)),
      h("div.field.inline", h("label.field-label", { for: "td-ambient" }, "Ambient pressure for gauge columns (Pa)"), amb), h("div#td-map-check.small", { "aria-live": "polite" }));
    renderCheck();
  }

  function renderCheck() {
    const el = document.getElementById("td-map-check");
    if (!el) return;
    const qs = Object.values(W.map).map((m) => m.quantity);
    el.textContent = !qs.includes("time") ? "Map one column to Time." : qs.length < 2 ? "Map at least one measured column (thrust, a pressure or a flow)." : `${qs.length} columns mapped.`;
  }

  function renderTare() {
    const name = h("input.text-field", { type: "text", id: "td-name", value: W.name, "aria-label": "Record name" });
    name.addEventListener("input", () => { W.name = name.value; });
    const go = h("button.btn.primary", { type: "button", id: "td-confirm" }, icon("check"), "Confirm import");
    go.addEventListener("click", confirm);
    step4.replaceChildren(h("h3.sheet-h", "4. Tare, time zero and confirm"),
      h("div.field", h("span.field-label", "Record"), segmented({ label: "Record kind", options: [["hot_fire", "Hot / static fire"], ["cold_flow", "Cold / water flow"]], value: W.kind, small: true, onChange: (v) => { W.kind = v; } })),
      h("div.field", h("span.field-label", "Tare"), segmented({ label: "Tare at import", options: [["auto", "Auto"], ["constant", "Before the burn"], ["linear", "Before and after"], ["none", "None"]], value: W.tare, small: true, onChange: (v) => { W.tare = v; } })),
      h("div.field", h("span.field-label", "Time zero"), segmented({ label: "Time zero", options: [["none", "As in the file"], ["burn_start", "At the burn start"]], value: W.tzero, small: true, onChange: (v) => { W.tzero = v; } })),
      h("div.field.inline", h("label.field-label", { for: "td-name" }, "Name"), name), go,
      h("p.small.muted", "The tare and time zero can be changed later on the Results tab; the import is one undo step."));
  }

  async function confirm() {
    const cols = {};
    const names = W.sniff.columns.map((c) => c.name);
    // by name (the project file then says which column), by position when there is no header or two columns share the name
    const colOf = (i) => (W.sniff.header && names.filter((x) => x === names[i]).length === 1 ? names[i] : i);
    for (const [i, m] of Object.entries(W.map)) cols[m.quantity] = { column: colOf(Number(i)), unit: m.unit, gauge: !!m.gauge };
    const settings = { tare: { mode: W.tare } };
    if (W.tzero === "burn_start") settings.time_zero_s = "burn_start";
    try {
      const r = await api.post("/v1/testdata/import", { text: W.text, file: W.file, name: W.name || W.file, kind: W.kind, settings,
        mapping: { columns: cols, delimiter: W.sniff.delimiter, decimal: W.sniff.decimal, header: W.sniff.header, ambient_Pa: W.ambient } });
      await refresh();
      setLastAction(`Test record ${W.name || W.file} imported (${r.rows} rows)`);
      toast("success", "Record imported", { message: `${r.rows} rows${r.dropped_rows && r.dropped_rows.length ? `, ${r.dropped_rows.length} bad rows skipped` : ""}` });
      await ctx.reload();
      ctx.go("Results");
    } catch (e) { toastError("The record was not imported", e); }
  }

  return { dirty: true, async load() {}, onShow() {}, onHide() {}, wizard: W, sniff, confirm, setText: async (text, file = "record.csv") => { W.text = text; W.file = file; W.name = file.replace(/\.[^.]+$/, ""); await sniff(); } };
}
