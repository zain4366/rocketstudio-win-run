// Motor Library, Browse tab: the list (UX-ML2) and the selected motor (UX-ML3). Every number is the
// sidecar's (rocketstudio.motors); the sparkline only scales the points it is given to its box.
import { h, icon, plainWords } from "../dom.js";
import { openDrawer, setLastAction } from "../shell.js";
import { plot } from "../components/plot.js";
import { dataTable } from "../components/table.js";
import { kpi } from "../components/kpi.js";
import { inspector, emptyState } from "../components/feedback.js";
import { stateBadge, verifyBadge, sourceTag } from "../components/badge.js";
import { banner, toast, toastError } from "../components/toast.js";
import { confirm } from "../components/modal.js";
import { menu } from "../components/overlay.js";
import { api } from "../api.js";
import { num } from "../format.js";
import { refresh } from "../project.js";

// 40 rows at a time (about three screens of the list): a list rendered while the page is hidden is laid out the first time
// the page is shown, and 100 rows made that switch the slowest (laptop runs 2 and 3: 171 and 152 ms; traced in the cloud,
// 100 -> 40 rows halves its style and layout time; UX-PF1). Scrolling or arrowing to the end, or "Show more", adds 40 more
const PAGE_ROWS = 40;
const LICENCE_TONE = { PD: "Public Domain", free: "Free usage", other: "Restricted", unknown: "Licence unknown", own: "Your file", app: "Made by this app" };

export function figure(caption, tools = null) {
  const body = h("div.figure-fill");
  const cap = h("figcaption.figure-cap", h("span", caption), tools ? h("span.figure-tools", tools) : null);
  return { el: h("figure.sheet-figure.sheet-figure-auto", cap, body), body, cap };
}

export function spark(points) {
  const n = points.length;
  if (n < 2) return h("span.ml-spark");
  const tmax = points[n - 1][0] || 1;
  let fmax = 0;
  for (const p of points) fmax = Math.max(fmax, p[1]);
  fmax = fmax || 1;
  const d = points.map((p) => `${(100 * p[0] / tmax).toFixed(1)},${(23 - 21 * p[1] / fmax).toFixed(1)}`).join(" ");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 100 24");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("ml-spark");
  const pl = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  pl.setAttribute("points", d);
  svg.append(pl);
  return svg;
}

export function licencePill(cls) {
  return h("span.badge.neutral.ml-licence", { dataset: { licence: cls } }, icon(cls === "PD" || cls === "free" || cls === "app" ? "shield-check" : "lock"),
    h("span", LICENCE_TONE[cls] || cls));
}

/** The class designation ("J 412", PLAN 8.2) as the sidecar gave it, in the KPI style. */
export function classKpi(text, id = null) {
  return h("div.kpi", { role: "group", "aria-label": "Motor class", id }, h("div.kpi-label", "Class"), h("div.kpi-value", h("span.num.ml-class-kpi", text || "—")));
}

export function motorBadges(r) {
  const out = [];
  if (r.state) out.push(stateBadge(r.state));
  if (r.badge) out.push(verifyBadge(r.badge));
  for (const l of r.labels || []) out.push(h("span.badge.info.ml-label", { dataset: { label: l } }, icon("info"), h("span", l)));
  return out;
}

export function browseTab(ctx) {
  const { S, sheets } = ctx;
  const sheet = sheets.Browse;
  const listFig = figure("Motors");
  const detailFig = figure("Selected motor");
  const trayHost = h("div.ml-tray", { id: "ml-tray", "aria-label": "Compare tray" });
  const grid = h("div.ml-browse", h("div.ml-browse-list", listFig.el), h("div.ml-browse-detail", trayHost, detailFig.el));
  sheet.append(grid);
  const t = { dirty: true, shown: PAGE_ROWS, detail: null, plot: null };

  function row(r) {
    const star = h("button.icon-btn.ml-star", { type: "button", "aria-pressed": String(!!r.favourite), "aria-label": `${r.favourite ? "Unstar" : "Star"} ${r.designation}` },
      icon("star"));
    star.addEventListener("click", async (e) => {
      e.stopPropagation();
      try { await api.post("/v1/motors/favourite", { key: r.key, on: !r.favourite }); r.favourite = !r.favourite; star.setAttribute("aria-pressed", String(r.favourite)); }
      catch (err) { toastError("Could not star the motor", err); }
    });
    const dims = h("span.ml-dims", num(r.diameter_m, "length", { sig: 3 }), h("span.muted", num(r.length_m, "length", { sig: 3 })));
    const el = h("div.ml-row", { role: "option", tabindex: "0", dataset: { key: r.key, origin: r.origin }, "aria-selected": String(S.selected === r.key),
      "aria-label": `${r.designation}, class ${r.class_designation || r.class}, ${r.origin_label}` },
    star,
    h("span.ml-name", h("span.ml-desig", r.designation), h("span.ml-maker.muted", r.manufacturer || r.origin_label),
      h("span.ml-tags", r.state ? stateBadge(r.state) : null, r.badge ? verifyBadge(r.badge) : null, r.origin === "thrustcurve" || r.origin === "thrustcurve_bundled" || r.origin === "user" ? licencePill(r.licence) : null)),
    h("span.ml-class.mono", r.class_designation || r.class || "—"),
    dims,
    h("span.ml-num", num(r.total_impulse_Ns, "impulse")),
    h("span.ml-num", num(r.average_thrust_N, "thrust")),
    spark(r.mini));
    el.addEventListener("click", () => select(r.key));
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(r.key); }
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (el.nextElementSibling) el.nextElementSibling.focus();
        else showMore().then(() => { if (el.nextElementSibling) el.nextElementSibling.focus(); });
      }
      if (e.key === "ArrowUp" && el.previousElementSibling) el.previousElementSibling.focus();
    });
    return el;
  }

  function renderList() {
    const q = S.query;
    if (!q) return;
    const head = h("div.ml-row.ml-head", { "aria-hidden": "true" }, h("span"), h("span", "Motor"), h("span", "Class"), h("span", "Diameter, length"),
      h("span.ml-hnum", "Total impulse"), h("span.ml-hnum", "Avg thrust"), h("span", "Curve"));
    const list = h("div.ml-list", { id: "ml-list", role: "listbox", "aria-label": `Motors: ${q.matches} of ${q.total}` });
    list.append(...q.records.slice(0, t.shown).map(row));
    list.addEventListener("scroll", () => {
      if (list.scrollTop + list.clientHeight >= list.scrollHeight - 4 * (list.firstElementChild ? list.firstElementChild.offsetHeight : 40)) showMore();
    }, { passive: true });
    // the sidecar returns 500 rows at a time; "Show more" reveals the loaded ones, then fetches the next
    // rows (offset) so every match can be reached (round 2: 2,000+ downloaded motors hid the generic H/J/M)
    const left = q.matches - t.shown;
    const more = left > 0 ? h("button.btn.small", { type: "button", id: "ml-more", onclick: () => showMore() },
      moreText(q)) : null;
    listFig.cap.firstChild.textContent = `Motors: ${q.matches} of ${q.total} match the filters`;
    listFig.body.replaceChildren(...[q.matches ? h("div.ml-list-wrap", head, list) : emptyState({ iconName: "funnel", text: "No motor matches these filters.",
      action: "Clear filters", onAction: () => document.getElementById("ml-clear").click() }), more].filter(Boolean));
  }

  function moreText(q) { return `Show ${Math.min(PAGE_ROWS, q.matches - t.shown)} more of ${q.matches}`; }

  // the next rows go onto the end of the list as it is (focus and scroll stay where they are); the sidecar's next reply is
  // fetched when the loaded rows run out (offset), so every match can be reached
  let pending = null;
  function showMore() {
    if (pending) return pending;
    const q = S.query;
    if (!q || t.shown >= q.matches) return Promise.resolve();
    pending = (async () => {
      if (t.shown + PAGE_ROWS > q.records.length && q.records.length < q.matches) {
        try {
          const nxt = await api.post("/v1/motors/query", { filters: { ...S.filters, offset: q.records.length } });
          if (S.query === q) q.records.push(...nxt.records);
        } catch (e) {
          toastError("More motors could not be read", e);
        }
      }
      if (S.query !== q) return;
      const from = t.shown;
      t.shown = Math.min(t.shown + PAGE_ROWS, q.records.length);
      const list = document.getElementById("ml-list");
      const btn = document.getElementById("ml-more");
      if (!list || !listFig.body.contains(list)) { renderList(); return; }
      list.append(...q.records.slice(from, t.shown).map(row));
      if (btn) { if (t.shown < q.matches) btn.textContent = moreText(q); else btn.remove(); }
    })().finally(() => { pending = null; });
    return pending;
  }

  function renderTray() {
    trayHost.replaceChildren(...[h("span.field-label", `Compare tray (${S.tray.length} of 6)`),
      ...S.tray.map((k) => {
        const r = (S.query && S.query.records.find((x) => x.key === k)) || { designation: (S.trayNames && S.trayNames[k]) || k };
        return h("span.ml-tray-item", { dataset: { key: k } }, h("span", r.designation),
          h("button.icon-btn", { type: "button", "aria-label": `Remove ${r.designation} from the compare tray`, onclick: () => ctx.tray.remove(k) }, icon("x")));
      }),
      S.tray.length ? h("button.btn.small", { type: "button", id: "ml-open-compare", onclick: () => ctx.go("Compare") }, icon("chart-line"), "Compare") : null].filter(Boolean));
  }

  function openInspector(r) {
    const i = r.inspector;
    const props = [["Origin", i.origin_label || i.origin], ["Licence", `${i.licence_name}: ${i.licence_use}`], ["May be shared", i.may_share ? "yes" : "no"],
      ["Data source", i.data_source || "—"], ["Source", i.source_text || "—"]];
    if (i.info_url) props.push(["ThrustCurve.org page", i.info_url]);
    if (i.downloaded_utc) props.push(["Downloaded", i.downloaded_utc]);
    if (i.thermo_source) props.push(["Thermochemistry", plainWords(i.thermo_source)]);
    if (i.badge) props.push(["Label", i.badge === "ESTIMATE" ? "ESTIMATE (predicted, not a certified motor)" : i.badge]);
    for (const l of i.labels || []) props.push(["Note", l]);
    if (r.file) props.push(["File", `${r.file.name} (${r.file.format}, ${r.file.size} bytes, SHA-256 ${String(r.file.sha256).slice(0, 12)}…)`]);
    if ((r.repairs || []).length) props.push(["Read with repairs", r.repairs.join("; ")]);
    const body = h("div.ml-inspector", { id: "ml-inspector", dataset: { licence: i.licence, source: i.data_source || "" } }, inspector({ title: r.designation, props }));
    openDrawer("inspector", body);
  }

  async function select(key) {
    S.selected = key;
    sheet.querySelectorAll(".ml-row[data-key]").forEach((el) => el.setAttribute("aria-selected", String(el.dataset.key === key)));
    let r;
    try { r = await api.post("/v1/motors/record", { key }); } catch (e) { detailFig.body.replaceChildren(banner("error", `The motor could not be read: ${e.message}`)); return; }
    if (S.selected !== key) return;
    t.detail = r;
    const st = r.stats;
    const kpis = h("div.kpi-row.sheet-kpis",
      classKpi(st.designation), kpi({ label: "Total impulse", value: st.total_impulse_Ns, kind: "impulse", id: "ml-kpi-it", calcContext: st }),
      kpi({ label: "Average thrust", value: st.average_thrust_N, kind: "thrust", id: "ml-kpi-avg", calcContext: st }),
      kpi({ label: "Burn time", value: st.burn_time_s, kind: "time", id: "ml-kpi-burn", calcContext: st }),
      kpi({ label: "Peak thrust", value: st.peak_thrust_N, kind: "thrust", id: "ml-kpi-peak", calcContext: st }));
    if (t.plot && t.plot.destroy) t.plot.destroy();
    const pts = [[0, 0], ...r.points.filter((p) => p[0] > 0)];
    t.plot = plot({ id: "ml-curve", title: `${r.designation}: thrust`, x: { label: "Time", unit: "s", values: pts.map((p) => p[0]) },
      y: { label: "Thrust", unit: "N" }, series: [{ label: r.designation, values: pts.map((p) => p[1]), role: "current" }], height: 240, filename: `${r.designation}_thrust.csv` });
    const table = dataTable({ id: "ml-data", label: `${r.designation} thrust curve points`, height: 180, filename: `${r.designation}.csv`,
      columns: [{ key: "t", label: "Time", unit: "s", numeric: true, sig: 4 }, { key: "f", label: "Thrust", unit: "N", numeric: true, sig: 4 }],
      rows: r.points.map(([tt, ff]) => ({ t: tt, f: ff })) });
    const facts = [["Diameter", num(r.diameter_m, "length")], ["Length", num(r.length_m, "length")], ["Loaded mass", num(r.total_mass_kg, "mass")],
      ["Propellant mass", num(r.propellant_mass_kg, "mass")], ["Delays", r.delays || "—"], ["Propellant", r.propellant || "—"], ["Licence", licencePill(r.licence.class)],
      ["Source", r.inspector.source_text || "—"]];
    if (r.catalogue && r.catalogue.total_impulse_Ns) {
      const d = r.catalogue.impulse_diff_rel;
      facts.push(["Catalogue total impulse", h("span", num(r.catalogue.total_impulse_Ns, "impulse"), d === null || d === undefined ? "" : ` (this file ${d >= 0 ? "+" : ""}${(100 * d).toFixed(1)} %)`)]);
    }
    if (r.thermo_source) facts.push(["Thermochemistry", plainWords(r.thermo_source)]);
    const inTray = S.tray.includes(r.key);
    const actions = h("div.btn-row",
      h("button.btn.primary", { type: "button", id: "ml-use", onclick: (e) => useInFlight(r, e.currentTarget) }, icon("rocket"), "Use in flight"),
      h("button.btn", { type: "button", id: "ml-tray-add", disabled: inTray || null, onclick: (e) => { if (ctx.tray.add(r.key)) e.currentTarget.disabled = true; } },
        icon("plus"), inTray ? "In the compare tray" : "Add to compare"),
      h("button.btn", { type: "button", id: "ml-inspect", onclick: () => openInspector(r) }, icon("info"), "Licence and source"),
      r.origin === "user" ? h("button.btn.danger", { type: "button", id: "ml-remove", onclick: () => remove(r) }, icon("trash"), "Remove") : null);
    detailFig.cap.firstChild.textContent = `${r.designation}${r.manufacturer ? ` (${r.manufacturer})` : ""}`;
    detailFig.body.replaceChildren(h("div.ml-badges", { id: "ml-detail-badges" }, sourceTag(r.inspector.origin_label || r.origin), ...motorBadges(r)),
      kpis, t.plot, actions, h("dl.inspector-dl.ml-facts", facts.flatMap(([k, v]) => [h("dt", k), h("dd", v)])), table);
    t.inspect = () => openInspector(r);
  }

  async function useInFlight(r, anchor) {
    // more than one stage in the configuration in use: ask which stage the motor goes into
    let stage = 0;
    try {
      const c = await api.get("/v1/motors/configs");
      const inp = c.inputs;
      const conf = inp && (inp.configurations.find((x) => x.id === inp.active) || inp.configurations[0]);
      if (conf && conf.stages.length > 1) {
        stage = await new Promise((res) => menu(anchor, conf.stages.map((s, i) => ({ label: `Stage ${i + 1}${s.name ? ` (${s.name})` : ""}`, onSelect: () => res(i) })),
          { label: "Into which stage?" }));
      }
    } catch (_) { stage = 0; }
    try {
      const out = await api.post("/v1/motors/use", { key: r.key, stage });
      await refresh();
      ctx.refreshConfigs();
      setLastAction(`${r.designation} put into configuration "${out.used.configuration}", stage ${out.used.stage + 1}`);
      toast("success", `${r.designation} is in the motor configuration`, { message: "Solve the configurations to update the flight; Configurations shows stages, clusters and delays" });
    } catch (e) { toastError("Could not use the motor", e); }
  }

  async function remove(r) {
    if (!(await confirm({ title: "Remove imported motor", message: `Remove ${r.designation} from the library? Its file is deleted from your data folder.`, confirmLabel: "Remove" }))) return;
    try { await api.post("/v1/motors/remove", { key: r.key }); S.selected = null; detailFig.body.replaceChildren(); await ctx.reload(); }
    catch (e) { toastError("Could not remove the motor", e); }
  }

  return {
    get dirty() { return t.dirty; }, set dirty(v) { t.dirty = v; },
    async load() {
      t.shown = PAGE_ROWS;
      renderList();
      renderTray();
      const keys = (S.query && S.query.records.map((r) => r.key)) || [];
      if (!S.selected || !keys.includes(S.selected)) {
        if (keys.length) await select(keys[0]);
        else detailFig.body.replaceChildren(emptyState({ iconName: "library", text: "Pick a motor from the list to see its curve, data, licence and source." }));
      } else await select(S.selected);
    },
    select, renderTray, state: t,
  };
}
