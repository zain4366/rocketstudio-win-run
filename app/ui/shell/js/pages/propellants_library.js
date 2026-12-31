// Propellants page, Library tab (UX-PR4; PRP-04, PRP-05, PRP-07): searchable list of every
// record, an inspector with properties and source, and the custom propellant and ingredient
// forms. Custom records go to a library file that can be exported, shared and imported.
// Performance data only: the sidecar refuses any formulation or manufacturing field.
import { h, icon, plainWords } from "../dom.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { inspector } from "../components/feedback.js";
import { banner, toast, toastError } from "../components/toast.js";
import { dataTable } from "../components/table.js";
import { confirm } from "../components/modal.js";
import { api } from "../api.js";
import { project, STATE_TEXT } from "../project.js";
import { prefs } from "../prefs.js";
import { setLastAction } from "../shell.js";
import { figureFrame, titleBlock } from "./propellants.js";

const comps = (list) => (list || []).map((c) => (c.fraction !== 1 && c.fraction !== undefined ? `${c.name} (${c.fraction})` : c.name)).join(" + ") || "—";

export function libraryTab({ sheet, getLib, reload, use }) {
  const S = { rows: [], selected: null, table: null };
  const listFig = figureFrame("Propellant library");
  const inspFig = figureFrame("Selected record");
  const ruleHost = h("div.sheet-banner");
  const title = h("table.title-block", { "aria-label": "Title block" });
  sheet.append(ruleHost, listFig.el, inspFig.el, title);

  function allRows(lib) {
    const rows = [];
    for (const l of lib.liquids) rows.push({ id: l.id, name: l.name, kind: `liquid ${l.role}`, oxidizer: l.role === "oxidizer" ? comps(l.components) : "—",
      fuel: l.role === "fuel" ? comps(l.components) : "—", of: null, status: "available", origin: "bundled", source: plainWords(l.source), rec: l, group: "liquid" });
    for (const [g, kind] of [["hybrid_pairs", "hybrid pair"], ["solids", "solid"]]) {
      for (const r of lib[g]) rows.push({ id: r.id, name: r.name, kind, oxidizer: comps(r.oxidizer), fuel: comps(r.fuel), of: r.of_default,
        status: r.status === "unavailable" ? "unavailable" : "available", origin: "bundled", source: plainWords(r.source), rec: { ...r, kind: g === "solids" ? "solid" : "hybrid", bundled: true }, group: g });
    }
    for (const r of lib.custom.propellants) rows.push({ id: r.id, name: r.name, kind: `custom ${r.kind}`, oxidizer: comps(r.oxidizer), fuel: r.reference_performance && !r.cea ? "reference performance" : comps(r.fuel),
      of: r.of_default, status: "available", origin: "custom", source: r.source, rec: { ...r, bundled: false }, group: "custom" });
    for (const i of lib.ingredients) rows.push({ id: i.id, name: i.name, kind: "ingredient", oxidizer: "—", fuel: "—", of: null, status: i.status === "unresolved" ? "unresolved" : "available",
      origin: (lib.custom.ingredients || []).some((c) => c.id === i.id) ? "custom" : "bundled", source: plainWords(i.source), rec: i, group: "ingredient" });
    return rows;
  }

  function renderInspector() {
    const row = S.selected;
    if (!row) { inspFig.body.replaceChildren(inspector({ title: null, props: [] })); return; }
    const r = row.rec;
    const props = [["Id", row.id], ["Kind", row.kind], ["Origin", row.origin]];
    if (row.group === "ingredient") {
      props.push(["Formula", Object.entries(r.formula || {}).map(([k, v]) => `${k}${v === 1 ? "" : v}`).join(" ")],
        ["Enthalpy of formation", r.dHf_kJ_per_mol !== null && r.dHf_kJ_per_mol !== undefined ? `${r.dHf_kJ_per_mol} kJ/mol` : r.dHf_kJ_per_kg !== null && r.dHf_kJ_per_kg !== undefined ? `${r.dHf_kJ_per_kg} kJ/kg` : "unresolved"],
        ["Reference temperature", `${r.T_K} K`], ["Phase", r.phase || "—"]);
      if (r.density_kg_m3) props.push(["Density", `${r.density_kg_m3} kg/m³`]);
    } else if (row.group === "liquid") {
      props.push(["Role", r.role], ["Reactants", comps(r.components)], ["Temperature", r.components.map((c) => `${c.T_K} K`).join(", ")]);
    } else {
      props.push(["Oxidizer", row.oxidizer], ["Fuel", row.fuel], ["Default O/F", String(r.of_default)]);
      if (r.of_range) props.push(["O/F range", `${r.of_range[0]} to ${r.of_range[1]}`]);
      if (r.published) props.push(["Published comparison", `Tc ${r.published.Tc_K} K, c* ${r.published.cstar_m_s} m/s at ${(r.published.pc_Pa / 1e6).toFixed(3)} MPa. ${r.published.citation}`]);
      if (r.reference_performance) props.push(["Reference performance", `Tc ${r.reference_performance.Tc_K} K, M ${r.reference_performance.M_kg_mol} kg/mol, γ ${r.reference_performance.gamma} at ${r.reference_performance.pc_Pa} Pa`]);
    }
    if (row.status !== "available") props.push(["Status", `${row.status}${r.reason ? `: ${r.reason}` : ""}`]);
    if (r.note) props.push(["Note", plainWords(r.note)]);
    props.push(["Source", row.source]);
    const actions = [];
    if (row.group === "solids" || row.group === "custom") actions.push(h("button.btn.small", { type: "button", id: "lib-use", onclick: () => use(r) }, icon("play"), "Use on the Point tab"));
    if (row.origin === "custom") actions.push(h("button.btn.small.danger", { type: "button", id: "lib-remove", onclick: async () => {
      if (!(await confirm({ title: "Remove custom record", message: `Remove ${row.id} from your custom library file?`, confirmLabel: "Remove" }))) return;
      try { await api.post("/v1/propellants/custom/remove", { kind: row.group === "ingredient" ? "ingredient" : "propellant", id: row.id }); S.selected = null; await reload(); render(); setLastAction(`Removed ${row.id}`); }
      catch (e) { toastError("Could not remove the record", e); }
    } }, icon("trash"), "Remove"));
    inspFig.body.replaceChildren(inspector({ title: row.name || row.id, props }), actions.length ? h("div.btn-row", actions) : "");
  }

  function render() {
    const lib = getLib();
    if (!lib) return;
    ruleHost.replaceChildren(banner("info", plainWords(lib.rule)));
    if (lib.custom_problem) ruleHost.append(banner("error", `Your custom library file could not be read: ${lib.custom_problem.message}${lib.custom_problem.why ? ` (${lib.custom_problem.why})` : ""}`));
    S.rows = allRows(lib);
    if (S.selected) S.selected = S.rows.find((r) => r.id === S.selected.id && r.group === S.selected.group) || null;
    const table = dataTable({ id: "lib-table", label: "Propellant library: type in the filter row to search", height: 330, filename: "propellant_library.csv",
      columns: [{ key: "name", label: "Name", width: 250 }, { key: "kind", label: "Kind", width: 130 }, { key: "oxidizer", label: "Oxidizer", width: 150 }, { key: "fuel", label: "Fuel", width: 160 },
        { key: "of", label: "Default O/F", numeric: true, sig: 4, width: 110 }, { key: "status", label: "Status", width: 110 }, { key: "origin", label: "Origin", width: 90 }, { key: "source", label: "Source", width: 640 }],
      rows: S.rows.map(({ rec, group, ...r }) => r) });
    const sync = () => { const sel = table.selectedRows(); if (sel.length) { S.selected = S.rows[sel[sel.length - 1]]; renderInspector(); } };
    table.addEventListener("click", () => setTimeout(sync, 0));
    table.addEventListener("keyup", () => setTimeout(sync, 0));
    S.table = table;
    listFig.body.replaceChildren(table);
    listFig.cap.firstChild.textContent = `Propellant library: ${S.rows.length} records, each with its source`;
    renderInspector();
    const st = project.status;
    title.replaceChildren(titleBlock([["Project", (st && st.name) || "Untitled"], ["Module", "Propellants: library"], ["State", STATE_TEXT.solved ? "reference data" : "—"],
      ["Units", prefs.unit_system], ["Records", `${S.rows.length} (${lib.custom.propellants.length + lib.custom.ingredients.length} custom)`], ["Tables", `${lib.tables.length} embedded`]]));
  }

  // ------------------------------------------------------------------ custom forms (input column)
  const text = (label, id, placeholder = "") => {
    const input = h("input.text-field", { type: "text", id, placeholder, spellcheck: "false", autocomplete: "off" });
    return { el: h("div.field", h("label.field-label", { for: id }, label), input), input };
  };

  function propellantForm() {
    const F = { kind: "solid", Tc_K: 2800, M_kg_mol: 0.025, gamma: 1.2, pc_Pa: 6.894757293168e6, of_default: 2.0, mode: "reactants" };
    const fid = text("Id", "cp-id", "e.g. My KNSB batch"), fname = text("Name", "cp-name"), fox = text("Oxidizer reactant", "cp-ox", "library or NASA CEA name, e.g. KNO3"),
      ffu = text("Fuel reactant", "cp-fuel", "e.g. sorbitol"), fsrc = text("Source (required)", "cp-source", "where the data comes from");
    const msg = h("div.field-msg", { "aria-live": "polite" });
    const n = (label, key, quantity, extra = {}) => numberInput({ label, quantity, value: F[key], inline: true, id: `cp-${key}`, ...extra, onCommit: (v) => { F[key] = v; } });
    const body = h("div.card-fields");
    const kindSeg = segmented({ label: "Kind", options: [["liquid", "Liquid"], ["hybrid", "Hybrid"], ["solid", "Solid"]], value: F.kind, small: true, onChange: (v) => { F.kind = v; } });
    const modeSeg = segmented({ label: "Defined by", options: [["reactants", "Reactants"], ["reference", "Reference performance"]], value: F.mode, small: true, onChange: (v) => { F.mode = v; build(); } });
    const saveBtn = h("button.btn.primary", { type: "button", id: "cp-save" }, icon("save"), "Save to my library");
    function build() {
      const rows = [fid.el, fname.el, h("div.field", h("span.field-label", "Kind"), kindSeg), h("div.field", h("span.field-label", "Defined by"), modeSeg)];
      if (F.mode === "reactants") rows.push(fox.el, ffu.el, n("Default O/F", "of_default", "ratio", { min: 0, max: 100, kind: "of" }));
      else rows.push(n("Chamber temperature", "Tc_K", "temperature", { min: 200, max: 6000 }), n("Molar mass", "M_kg_mol", "molar_mass", { min: 0.001, max: 0.2 }),
        n("γ", "gamma", "ratio", { min: 1.01, max: 1.67 }), n("At chamber pressure", "pc_Pa", "pressure", { min: 1e4, max: 1e8 }));
      rows.push(fsrc.el, msg, saveBtn);
      body.replaceChildren(...rows);
    }
    saveBtn.addEventListener("click", async () => {
      const rec = { id: fid.input.value.trim(), name: fname.input.value.trim() || fid.input.value.trim(), kind: F.kind, source: fsrc.input.value.trim() };
      if (F.mode === "reactants") {
        rec.oxidizer = fox.input.value.trim() ? [{ name: fox.input.value.trim(), fraction: 1.0, T_K: null }] : [];
        rec.fuel = ffu.input.value.trim() ? [{ name: ffu.input.value.trim(), fraction: 1.0, T_K: null }] : [];
        rec.of_default = rec.oxidizer.length ? F.of_default : 0;
      } else rec.reference_performance = { Tc_K: F.Tc_K, M_kg_mol: F.M_kg_mol, gamma: F.gamma, pc_Pa: F.pc_Pa, source: rec.source };
      try {
        const res = await api.post("/v1/propellants/custom", { kind: "propellant", record: rec });
        msg.textContent = "";
        toast("success", "Saved to your library", { message: res.file });
        setLastAction(`Custom propellant ${rec.id} saved`);
        await reload();
        render();
      } catch (e) {
        const info = e.info || {};
        msg.textContent = `${info.message || e.message}${info.field ? ` (${info.field})` : ""}${info.fix ? `. ${info.fix}` : ""}`;
        msg.dataset.error = info.code || "ERROR";
      }
    });
    build();
    return card({ title: "Custom propellant", id: "card-lib-propellant", body });
  }

  function ingredientForm() {
    const F = { dHf: -1000.0, T_K: 298.15 };
    const fid = text("Id", "ci-id", "e.g. xylitol"), fformula = text("Formula", "ci-formula", "e.g. C5 H12 O5"), fsrc = text("Source (required)", "ci-source", "handbook, table, page");
    const fh = numberInput({ label: "Enthalpy of formation, kJ/mol", quantity: "ratio", value: F.dHf, units: ["1"], sig: 6, id: "ci-dhf",
      tip: { definition: "Standard enthalpy of formation at the reference temperature, in kJ per mole of the formula", source: "your source" }, onCommit: (v) => { F.dHf = v; } });
    const msg = h("div.field-msg", { "aria-live": "polite" });
    const saveBtn = h("button.btn", { type: "button", id: "ci-save" }, icon("save"), "Save ingredient");
    saveBtn.addEventListener("click", async () => {
      const formula = {};
      for (const m of fformula.input.value.matchAll(/([A-Z][a-z]?)\s*([0-9.]*)/g)) formula[m[1]] = (formula[m[1]] || 0) + (m[2] ? Number(m[2]) : 1);
      const rec = { id: fid.input.value.trim(), name: fid.input.value.trim(), phase: "solid", formula, T_K: F.T_K, dHf_kJ_per_mol: F.dHf, source: fsrc.input.value.trim() };
      try {
        await api.post("/v1/propellants/custom", { kind: "ingredient", record: rec });
        msg.textContent = "";
        toast("success", "Ingredient saved", { message: rec.id });
        await reload();
        render();
      } catch (e) {
        const info = e.info || {};
        msg.textContent = `${info.message || e.message}${info.field ? ` (${info.field})` : ""}`;
        msg.dataset.error = info.code || "ERROR";
      }
    });
    return card({ title: "Custom ingredient", id: "card-lib-ingredient", collapsed: true, body: [fid.el, fformula.el, fh, fsrc.el, msg, saveBtn] });
  }

  function shareCard() {
    const file = h("input", { type: "file", accept: ".json,application/json", hidden: true, id: "lib-import-file" });
    file.addEventListener("change", async () => {
      const f = file.files && file.files[0];
      if (!f) return;
      try {
        const res = await api.post("/v1/propellants/custom/import", { text: await f.text() });
        toast("success", "Library imported", { message: `${res.imported.propellants} propellants, ${res.imported.ingredients} ingredients` });
        await reload();
        render();
      } catch (e) { toastError("The file was not imported", e); }
      file.value = "";
    });
    const lib = getLib();
    return card({ title: "Share", id: "card-lib-share", body: [
      h("p.small.muted", "Your custom records live in one library file. Export it to give it to someone; import a file you were given. Imports pass the same performance-data-only check."),
      h("div.btn-row",
        h("button.btn", { type: "button", id: "lib-export", onclick: async () => {
          try { const r = await api.post("/v1/propellants/custom/export", {}); toast("success", "Library file exported", { message: r.path }); setLastAction("Custom library exported"); }
          catch (e) { toastError("Export failed", e); }
        } }, icon("download"), "Export library file"),
        h("button.btn", { type: "button", id: "lib-import", onclick: () => file.click() }, icon("folder-open"), "Import…"), file),
      h("p.small.muted.mono.path", lib ? lib.custom_file : "")] });
  }

  return { render, inputCards: () => [propellantForm(), ingredientForm(), shareCard()], state: S };
}
