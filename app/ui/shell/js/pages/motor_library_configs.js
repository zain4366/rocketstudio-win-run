// Motor Library, Configurations tab (MOT-04): the project's motor configurations, in one place in the
// project (modules.motor_library.inputs) for the rocket model (T11) and the flight (T15). Stages from
// the first to burn up; a cluster is a count of identical motors in one mount; ejection delay in
// seconds after burnout, "plugged" (no charge) or not set. Edits are validated by the sidecar
// (POST /v1/motors/configs, one undo step each); solving shows the totals and classes it computes.
import { h, icon } from "../dom.js";
import { setLastAction } from "../shell.js";
import { numberInput } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import { refresh } from "../project.js";
import { figure, classKpi, licencePill } from "./motor_library_browse.js";

const OWN = { "project:solid": "This project's solid motor", "project:hybrid": "This project's hybrid motor", "project:liquid": "This project's liquid engine" };
const clone = (x) => JSON.parse(JSON.stringify(x));

export function configsTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Configurations;
  const head = h("div.sheet-banner");
  const fig = figure("Motor configurations");
  sheet.append(head, fig.el);
  const t = { dirty: true, data: null };
  const renderBadgesHook = () => { if (ctx.onWarnings) ctx.onWarnings(); };

  async function save(inputs, what) {
    try {
      t.data = await api.post("/v1/motors/configs", { inputs });
      await refresh();
      setLastAction(what);
      render();
      return true;
    } catch (e) {
      const i = e.info || {};
      head.replaceChildren(banner("error", `${i.message || e.message}${i.fix ? `. ${i.fix}` : ""}`));
      return false;
    }
  }

  function motorName(inputs, key) {
    if (OWN[key]) return OWN[key];
    const m = (inputs.motors || {})[key];
    return m ? `${m.designation}${m.manufacturer ? ` (${m.manufacturer})` : ""}` : key;
  }

  function delayControl(inputs, ci, si, mi, mount) {
    const m = OWN[mount.motor] ? { delays: "P" } : (inputs.motors || {})[mount.motor] || {};
    const listed = String(m.delays || "").split(/[-,/]/).map((x) => x.trim()).filter((x) => x && !Number.isNaN(Number(x)));
    const opts = [["", "not set"], ["plugged", "plugged (no ejection charge)"], ...listed.map((x) => [x, `${x} s`])];
    const cur = mount.ejection_delay === null || mount.ejection_delay === undefined ? "" : String(mount.ejection_delay);
    if (cur && !opts.some(([v]) => v === cur)) opts.push([cur, `${cur} s (not listed by the motor)`]);
    opts.push(["custom", "other…"]);
    const id = `ml-delay-${ci}-${si}-${mi}`;
    const sel = h("select.text-field", { id, "aria-label": "Ejection delay" }, opts.map(([v, txt]) => h("option", { value: v }, txt)));
    sel.value = cur;
    const other = h("div.ml-delay-other", { hidden: true });
    const setDelay = async (v, label) => {
      const next = clone(inputs);
      next.configurations[ci].stages[si].mounts[mi].ejection_delay = v;
      if (!(await save(next, `Ejection delay: ${label}`))) sel.value = cur;
    };
    sel.addEventListener("change", () => {
      const v = sel.value;
      if (v === "custom") {
        other.hidden = false;
        other.replaceChildren(numberInput({ label: "Other delay", quantity: "time", value: listed.length ? Number(listed[0]) : 6, inline: true,
          id: `${id}-other`, min: 0, max: 60, onCommit: (x) => setDelay(x, `${x} s`) }));
        return;
      }
      other.hidden = true;
      setDelay(v === "" ? null : v === "plugged" ? "plugged" : Number(v), v === "" ? "not set" : v === "plugged" ? "plugged" : `${v} s`);
    });
    return h("div.field", h("label.field-label", { for: id }, "Ejection delay"), sel, other);
  }

  function mountRow(inputs, ci, si, mi, mount, solvedMount) {
    const count = numberInput({ label: "Motors in the cluster", quantity: "ratio", units: ["1"], sig: String(mount.count).length, value: mount.count, inline: true, id: `ml-count-${ci}-${si}-${mi}`,
      min: 1, max: 64, onCommit: (v) => {
        const next = clone(inputs);
        next.configurations[ci].stages[si].mounts[mi].count = Math.max(1, Math.round(v || 1));
        save(next, `Cluster of ${Math.round(v || 1)}`);
      } });
    const remove = h("button.icon-btn", { type: "button", "aria-label": "Remove this mount", onclick: () => {
      const next = clone(inputs);
      next.configurations[ci].stages[si].mounts.splice(mi, 1);
      const used = new Set(next.configurations.flatMap((c) => c.stages.flatMap((s) => s.mounts.map((m) => m.motor))));
      next.motors = Object.fromEntries(Object.entries(next.motors || {}).filter(([k]) => used.has(k)));
      save(next, "Mount removed");
    } }, icon("trash"));
    const em = (inputs.motors || {})[mount.motor];
    return h("div.ml-mount", { dataset: { mount: `${ci}-${si}-${mi}` } },
      h("div.ml-mount-head", h("span.ml-desig", motorName(inputs, mount.motor)), em ? licencePill(em.licence) : null, remove),
      count, delayControl(inputs, ci, si, mi, mount),
      solvedMount ? h("div.ml-mount-result", classKpi(solvedMount.class_designation),
        h("span.muted", "cluster total impulse "), num(solvedMount.total_impulse_Ns, "impulse")) : null);
  }

  function render() {
    const d = t.data;
    head.replaceChildren();
    if (!d || !d.inputs) {
      fig.body.replaceChildren(emptyState({ iconName: "rocket", text: "No motor configuration yet. Pick a motor in Browse and press Use in flight; it becomes stage 1 of the default configuration.",
        action: "Open Browse", onAction: () => ctx.go("Browse") }));
      return;
    }
    const inputs = d.inputs;
    S.warnings = d.warnings || [];
    if (d.status === "stale") head.append(banner("warning", `The configurations changed since they were solved (${(d.why || []).join(", ") || "inputs changed"}). Totals are dimmed until you solve again.`));
    if (d.error) head.append(banner("error", `${d.error.message}${d.error.fix ? `. ${d.error.fix}` : ""}`));
    const deps = (d.dependents || []).map((x) => h("span.ml-dep", { dataset: { module: x.module } }, `${x.module}: `, stateBadge(x.status)));
    const solved = d.values || null;
    const blocks = inputs.configurations.map((c, ci) => {
      const sc = solved ? (solved.configurations || []).find((x) => x.id === c.id) : null;
      const stages = c.stages.map((s, si) => {
        const ss = sc ? sc.stages[si] : null;
        return h("section.ml-stage", { dataset: { stage: String(si + 1) } },
          h("h4.ml-stage-title", `Stage ${si + 1}${s.name && s.name !== `Stage ${si + 1}` ? `: ${s.name}` : ""}`, ss && ss.class ? h("span.muted", ` · total `, num(ss.total_impulse_Ns, "impulse"), ` (${ss.class})`) : null),
          ...s.mounts.map((m, mi) => mountRow(inputs, ci, si, mi, m, ss ? ss.mounts[mi] : null)),
          s.mounts.length ? null : h("p.small.muted", "No motor in this stage: select a motor in Browse and press Use in flight."));
      });
      const addStage = h("button.btn.small", { type: "button", id: `ml-add-stage-${ci}`, onclick: () => {
        const next = clone(inputs);
        next.configurations[ci].stages.push({ name: `Stage ${c.stages.length + 1}`, mounts: [] });
        save(next, "Stage added");
      } }, icon("plus"), "Add a stage");
      const active = inputs.active === c.id;
      return h("article.ml-config", { dataset: { config: c.id }, "aria-current": active ? "true" : null },
        h("header.ml-config-head", h("h3", c.name || c.id), active ? h("span.badge.info", icon("check"), h("span", "in use")) : h("button.btn.small", { type: "button",
          onclick: () => { const next = clone(inputs); next.active = c.id; save(next, `Configuration ${c.name || c.id} in use`); } }, "Use this one"),
        sc && sc.class ? h("span.muted", " total ", num(sc.total_impulse_Ns, "impulse"), ` (${sc.class})`) : null),
        ...stages, h("div.btn-row", addStage));
    });
    const addConfig = h("button.btn.small", { type: "button", id: "ml-add-config", onclick: () => {
      const next = clone(inputs);
      let k = next.configurations.length + 1;
      while (next.configurations.some((c) => c.id === `config-${k}`)) k++;
      const src = next.configurations.find((c) => c.id === next.active) || next.configurations[0];
      next.configurations.push({ id: `config-${k}`, name: `Configuration ${k}`, stages: clone(src.stages) });
      save(next, `Configuration ${k} added (a copy of ${src.name || src.id})`);
    } }, icon("plus"), "Add a configuration (copy of the one in use)");
    fig.body.replaceChildren(h("div.ml-configs", { id: "ml-configs" }, ...blocks, h("div.btn-row", addConfig),
      deps.length ? h("div.ml-deps", h("span.field-label", "Uses these configurations"), ...deps) : null));
    renderBadgesHook();
  }

  async function load() {
    t.data = await api.get("/v1/motors/configs");
    render();
  }

  return { get dirty() { return t.dirty; }, set dirty(v) { t.dirty = v; }, load, render, state: t };
}
