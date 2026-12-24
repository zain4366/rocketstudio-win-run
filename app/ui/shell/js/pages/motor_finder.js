// Motor Library, Finder tab (T23a; UI_SPEC 5.8 UX-ML4; MOT-05): every motor of the library that fits the rocket's motor mount, flown and
// ranked by apogee, rail-exit speed, thrust-to-weight, Mach number and recommended delay. The flights are made by the job flier.finder on
// this computer (POST /v1/flier/finder/run) and kept in memory; the list, its filters and its order come from POST /v1/flier/finder, so the
// page computes nothing. While the job runs the list fills up. Nothing here reaches the network.
import { h, icon, debounce } from "../dom.js";
import { numberInput } from "../components/inputs.js";
import { progress, emptyState } from "../components/feedback.js";
import { card } from "../components/card.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import * as jobs from "../jobs.js";
import { refresh } from "../project.js";
import { setLastAction, renderTopbar } from "../shell.js";

const CLASSES = "ABCDEFGHIJKLMNO".split("");
const PAGE = 100;
const COLS = [["apogee_agl_m", "Apogee AGL", "apogee"], ["rail_exit_speed_m_s", "Rail exit", "speed"], ["thrust_weight", "Thrust /\u00a0weight", "ratio"], ["max_mach", "Max Mach", "mach"], ["delay_s", "Delay", "time"]];
const cap = (t) => `${t.charAt(0).toUpperCase()}${t.slice(1)}`;
const errText = (e) => { const i = (e && e.info) || {}; return `${cap(String(i.message || (e && e.message) || e))}.${i.fix ? ` ${cap(i.fix)}.` : ""}`; };
const mm = (m) => String(Math.round(m * 1000));

export function finderTab(ctx) {
  const sheet = ctx.sheets.Finder;
  const S = { q: null, filters: {}, mount: null, longest: null, everyFile: false, sort: "apogee_agl_m", descending: null, limit: PAGE, job: null, seq: 0, error: null };
  const body = () => ({ mount: S.mount, longest_m: S.longest, every_file: S.everyFile, filters: S.filters });

  // ------------------------------------------------------------------ the filters (left column, in place of the browse filters)
  const field = (label, el, forId, note = null) => h("div.field", h(forId ? "label.field-label" : "span.field-label", forId ? { for: forId } : {}, label), el, note);
  const change = () => { S.limit = PAGE; load(); };
  const mountSel = h("select.text-field", { id: "mf-mount" });
  mountSel.addEventListener("change", () => { S.mount = mountSel.value; S.longest = null; change(); });
  const mountField = field("Motor mount", mountSel, "mf-mount");
  const mountNote = h("p.small.muted", { id: "mf-mount-note" });
  const longHost = h("div", { id: "mf-longest-host" });
  const classSel = (id, label, key) => {
    const s = h("select.text-field", { id, "aria-label": label }, h("option", { value: "" }, "any"), CLASSES.map((c) => h("option", { value: c }, c)));
    s.addEventListener("change", () => { S.filters[key] = s.value || null; change(); });
    return s;
  };
  const cMin = classSel("mf-class-min", "Lowest impulse class", "class_min"), cMax = classSel("mf-class-max", "Highest impulse class", "class_max");
  const tick = (id, label, set) => { const c = h("input", { type: "checkbox", id }); c.addEventListener("change", () => { set(c.checked); change(); }); return h("label.check", c, label); };
  const certified = tick("mf-certified", "Certified motors only", (v) => { S.filters.certified = v; });
  const orgSel = h("select.text-field", { id: "mf-org" });
  orgSel.addEventListener("change", () => { S.filters.cert_org = orgSel.value || null; change(); });
  const avSel = h("select.text-field", { id: "mf-availability" });
  avSel.addEventListener("change", () => { S.filters.availability = avSel.value ? avSel.value.split("+") : null; change(); });
  const manSel = h("select.text-field", { id: "mf-maker" });
  manSel.addEventListener("change", () => { S.filters.manufacturer = manSel.value ? [manSel.value] : null; change(); });
  const same = tick("mf-same", "No adapter: the mount's own diameter", (v) => { S.filters.same_diameter = v; });
  const checks = tick("mf-checks", "Only flights that pass every safety check", (v) => { S.filters.checks_pass = v; });
  const every = tick("mf-every", "Every file of a motor, not only the certification one", (v) => { S.everyFile = v; });
  const search = h("input.text-field", { id: "mf-search", type: "search", placeholder: "Designation or maker", spellcheck: "false", autocomplete: "off" });
  search.addEventListener("input", debounce(() => { S.filters.text = search.value; change(); }, 200));
  const clear = h("button.btn.small", { type: "button", id: "mf-clear", onclick: () => {
    S.filters = {}; S.everyFile = false;
    for (const s of [cMin, cMax, orgSel, avSel, manSel, search]) s.value = "";
    for (const c of filterCard.querySelectorAll('input[type="checkbox"]')) c.checked = false;
    change();
  } }, icon("x"), "Clear filters");
  const filterCard = card({ title: "Find a motor for this rocket", id: "mf-filters", collapsible: false, body: [
    mountField, mountNote, longHost, field("Search", search, "mf-search"),
    h("div.ml-pair", field("Class from", cMin, "mf-class-min"), field("to", cMax, "mf-class-max")),
    certified, field("Certified by", orgSel, "mf-org"), field("Availability", avSel, "mf-availability"), field("Manufacturer", manSel, "mf-maker"),
    same, checks, every, h("div.btn-row", clear)] });

  function fillFilters() {
    const q = S.q, ch = q.choices;
    const fill = (sel, any, opts, want) => { sel.replaceChildren(h("option", { value: "" }, any), ...opts.map(([v, t]) => h("option", { value: v }, t))); sel.value = want || ""; };
    mountSel.replaceChildren(...q.mounts.map((m) => h("option", { value: m.id }, `${m.name}: ${(m.bore_m * 1000).toFixed(0)} mm${m.count > 1 ? `, ${m.count} motors` : ""}`)));
    mountSel.value = q.mount;
    mountField.hidden = q.mounts.length < 2;
    const m = q.mounts.find((x) => x.id === q.mount);
    mountNote.textContent = `${m.name}: ${m.count > 1 ? `${m.count} motors, ` : ""}up to ${(m.bore_m * 1000).toFixed(1)} mm wide.${m.note ? ` ${m.note.charAt(0).toUpperCase()}${m.note.slice(1)}.` : ""}`;
    longHost.replaceChildren(numberInput({ label: "Longest motor", quantity: "length", value: q.longest_m, id: "mf-longest", min: 0.02, max: 10, onCommit: (v) => { S.longest = v; change(); } }));
    fill(orgSel, "any organisation", Object.entries(ch.cert_org).map(([k, n]) => [k, `${k} (${n})`]), S.filters.cert_org);
    const av = ch.availability, T = ch.availability_titles, both = (av.regular || 0) + (av.occasional || 0);
    fill(avSel, "any", [...(both && av.occasional ? [["regular+occasional", `Can be bought (${both})`]] : []), ...Object.entries(T).filter(([k]) => av[k]).map(([k, t]) => [k, `${t} (${av[k]})`])], (S.filters.availability || []).join("+"));
    fill(manSel, "any", Object.entries(ch.manufacturer).map(([k, n]) => [k, `${k} (${n})`]), (S.filters.manufacturer || [])[0]);
  }

  // ------------------------------------------------------------------ the list
  const intro = h("p.muted.small", "Flies every motor that fits with this rocket, its launch site, rail and wind, and ranks them. Quick 3-DOF estimates; the Flight page flies the one you choose in full.");
  const tools = h("div.btn-row", { id: "mf-tools" });
  const jobHost = h("div", { id: "mf-job", "aria-live": "polite" });
  const summary = h("p.small", { id: "mf-summary", "aria-live": "polite" });
  const notes = h("div", { id: "mf-notes" });
  const listHost = h("div", { id: "mf-list" });
  sheet.replaceChildren(intro, tools, jobHost, summary, notes, listHost);

  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

  function render() {
    const q = S.q, busy = S.job && !S.job.finished;
    notes.replaceChildren();
    if (S.error || !q) {
      tools.replaceChildren(); summary.textContent = "";
      const i = (S.error && S.error.info) || {};
      listHost.replaceChildren(h("div", { id: "mf-empty" }, emptyState({ iconName: "rocket", text: S.error ? errText(S.error) : "Reading the library…",
        action: ["NO_ROCKET", "NO_MOUNT"].includes(i.code) ? "Open the Rocket Designer" : null, onAction: () => { location.hash = "#/designer"; } })));
      return;
    }
    tools.replaceChildren(h("button.btn.primary", { type: "button", id: "mf-run", disabled: busy || !q.to_fly, onclick: () => run() }, icon("play"), q.flown ? (q.to_fly ? `Fly ${plural(q.to_fly, "more motor")}` : "Every motor flown") : `Find motors (${q.wanted})`),
      h("button.btn", { type: "button", id: "mf-csv", disabled: !q.matches, onclick: () => csv() }, icon("table"), "Save as CSV"));
    const lo = q.left_out, out = [[lo.diameter, "too wide"], [lo.length, "too long"], [lo.mass, "without masses in their file"], [lo.other_files, "further files of a listed motor"]].filter(([n]) => n);
    summary.textContent = `${plural(q.fitting, "motor")} of ${q.library} ${q.fitting === 1 ? "fits" : "fit"}; ${q.matches} listed${q.to_fly ? `, ${q.to_fly} not flown yet` : ""}${out.length ? `. Left out: ${out.map(([n, t]) => `${n} ${t}`).join(", ")}` : ""}.`;
    summary.dataset.matches = String(q.matches); summary.dataset.toFly = String(q.to_fly); summary.dataset.fitting = String(q.fitting);
    if (q.corrected) notes.append(banner("info", `Flown with the drag correction × ${q.corrected.factor.toFixed(3)} of the logbook.`));
    if (q.lag && q.lag.lag_s) notes.append(h("p.small.muted", `Delays allow for the ${q.lag.lag_s} s that ${q.lag.device} takes after the charge.`));
    if (!q.rows.length) {
      listHost.replaceChildren(h("div", { id: "mf-empty" }, emptyState({ iconName: "search", text: q.wanted === 0 ? "No motor of the library fits this mount and these filters." : q.to_fly ? "Not flown yet. Press Find motors: a hundred motors take a few seconds." : "No flown motor passes these filters.",
        action: q.wanted === 0 || !q.to_fly ? "Clear the filters" : null, onAction: () => clear.click() })));
      return;
    }
    const head = (key, label) => {
      const on = q.sort === key, down = on && isDown();
      const b = h("button.mf-sort", { type: "button", dataset: { sort: key }, onclick: () => { if (S.sort === key) S.descending = !isDown(); else { S.sort = key; S.descending = null; } load(); } }, label, icon(on ? (down ? "arrow-down" : "arrow-up") : "arrow-up-down"));
      return h(`th${key === "name" ? "" : ".right"}`, { scope: "col", "aria-sort": on ? (down ? "descending" : "ascending") : "none" }, b);
    };
    listHost.replaceChildren(h("div.table-scroll.mf-scroll", { tabindex: "0", role: "region", "aria-label": "Motors that fit, ranked" }, h("table.mapping-table.mf-table", { id: "mf-table" },
      h("thead", h("tr", head("name", "Motor"), COLS.map(([k, t]) => head(k, t)), h("th", { scope: "col" }, "Safety checks"), h("th", { scope: "col" }, h("span.sr-only", "Use")))),
      h("tbody", q.rows.map((r) => row(r))))),
    q.matches > q.rows.length ? h("div.btn-row", h("button.btn", { type: "button", id: "mf-more", onclick: () => { S.limit += PAGE; load(); } }, icon("chevron-down"), `Show ${Math.min(PAGE, q.matches - q.rows.length)} more of ${q.matches}`)) : h("span"));
  }
  const isDown = () => (S.descending === null ? S.sort !== "name" : S.descending);

  function row(r) {
    const now = (S.q.mounts.find((m) => m.id === S.q.mount) || {}).motor;
    const inRocket = now && now.key === r.key;
    const facts = [r.class_designation, `${mm(r.diameter_m)} × ${mm(r.length_m)} mm`, r.count > 1 ? `${r.count} of them` : null, r.adapter ? "needs an adapter" : null, r.certified === false && r.origin !== "generic" ? "not certified" : null,
      r.availability === "OOP" ? "out of production" : null].filter(Boolean);
    const name = h("th", { scope: "row" }, h("div", r.designation, inRocket ? h("span.badge.info", icon("check"), h("span", "in the rocket")) : null), h("div.small.muted", [r.manufacturer, ...facts].filter(Boolean).join(" · ")));
    if (r.error) return h("tr", { dataset: { motor: r.key, error: r.error.code } }, name, h("td.muted", { colspan: String(COLS.length + 2) }, r.error.message));
    const bad = (r.checks || []).filter((c) => c.verdict === "warn");
    return h("tr", { dataset: { motor: r.key, name: r.designation } }, name,
      COLS.map(([k, , kind]) => (k === "delay_s" ? h("td.right", { title: r.delay.text, dataset: { col: k } }, r.delay_s === null ? h("span.muted", r.delay.plugged ? "plugged" : "—") : h("span.mf-delay", r.delay.warning ? icon("triangle-exclamation-point", "ctl", "warning") : null, num(r.delay_s, "time")),
        h("div.small.muted", "ideal ", num(r.delay.ideal_s, "time", { sig: 3 }))) : h("td.right", { dataset: { col: k } }, num(r[k], kind), k === "max_mach" ? h("div.small.muted", num(r.max_speed_m_s, "speed")) : null))),
      h("td.mf-checks", { dataset: { col: "checks", pass: r.checks_pass ? "1" : "0" }, title: bad.map((c) => `${c.title}: ${c.why}`).join("\n") }, r.checks_pass ? h("span.badge.success", icon("circle-check"), h("span", "Pass")) : h("span.badge.warning", icon("triangle-exclamation-point"), h("span", bad.map((c) => SHORT[c.id] || c.title).join(", ")))),
      h("td", h("button.btn.small", { type: "button", dataset: { use: r.key }, disabled: inRocket, "aria-label": `Use ${r.designation}`, onclick: () => use(r) }, icon("rocket"), "Use")));
  }
  const SHORT = { stability: "Stability", rail_exit: "Rail exit", thrust_weight: "Thrust / weight", max_mach: "Mach", altitude_ceiling: "Ceiling", motor_class: "Motor class" };

  // ------------------------------------------------------------------ doing
  async function load() {
    const my = ++S.seq;
    try {
      const q = await api.post("/v1/flier/finder", { ...body(), sort: S.sort, descending: S.descending, limit: S.limit });
      if (my !== S.seq) return null;
      S.q = q; S.error = null; S.mount = q.mount;
      fillFilters();
    } catch (e) { if (my !== S.seq) return null; S.q = null; S.error = e; }
    render();
    renderTopbar();
    return S.q;
  }

  /** Starts the job; the list fills while it runs. Returns the handle. */
  async function run() {
    if (S.job && !S.job.finished) return S.job;
    try {
      const hd = await jobs.start("flier.finder", body(), "/v1/flier/finder/run");
      S.job = hd;
      const bar = progress({ label: "Flying the motors that fit", onCancel: () => hd.cancel() });
      bar.id = "mf-progress";
      jobHost.replaceChildren(bar);
      render();
      let shown = performance.now(), busy = false;
      hd.onUpdate(async (j) => {
        bar.update({ fraction: j.fraction, etaS: j.eta, message: j.message });
        if (!j.finished && !busy && performance.now() - shown > 1200) { busy = true; await load(); busy = false; shown = performance.now(); }
        if (j.finished) {
          jobHost.replaceChildren();
          if (j.state === "failed") toast("error", "The motors were not flown", j.error || {});
          await load();
          setLastAction(j.state === "done" ? `Motor finder: ${(j.result || {}).flown} motors flown` : `Motor finder ${j.state}; what was flown is kept`);
        }
      });
      return hd;
    } catch (e) { toastError("The finder did not start", e); return null; }
  }

  async function use(r) {
    try {
      const u = (await api.post("/v1/flier/finder/use", { key: r.key, mount: S.q.mount })).used;
      await refresh();
      const d = u.ejection_delay;
      toast("success", `${u.designation} is in the rocket`, { message: `${typeof d === "number" ? `With a ${d} s delay. ` : ""}Run the flight for the full result. Undo brings the old motor back.` });
      setLastAction(`Motor changed to ${u.designation}`);
      await load();
      return u;
    } catch (e) { toastError("The motor was not changed", e); return null; }
  }

  async function csv() {
    try {
      const r = await api.post("/v1/flier/finder/csv", { ...body(), sort: S.sort, descending: S.descending });
      const s = await api.post("/v1/export/save", r);
      toast("success", "List saved", { message: s.path });
      setLastAction(`Motor list saved: ${s.path}`);
      return { ...r, path: s.path };
    } catch (e) { toastError("The list was not saved", e); return null; }
  }

  return { load, run, use, csv, filterCard, state: S, dirty: true };
}
