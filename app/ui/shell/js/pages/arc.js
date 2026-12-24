// Certification & Competition, tab "Rocketry Challenge" (UX-CE6; CERT-08, T24a): the American Rocketry Challenge's rules of one season with
// their year and address, each checked against the rocket; the eggs; the score of the simulated flight and of the Monte Carlo runs; the sheet
// of the flights flown. Limits, verdicts, readings and points come from the sidecar (/v1/arc); every edit is one undo step of the project.
// The Challenge counts feet and seconds, so the score stays in them whatever units the app shows.
import { h, icon, SVG_NS } from "../dom.js";
import { api } from "../api.js";
import { fmt } from "../format.js";
import { refresh } from "../project.js";
import { card } from "../components/card.js";
import { segmented, numberInput } from "../components/inputs.js";
import { banner, toast, toastError } from "../components/toast.js";
import { modal } from "../components/modal.js";
import { dataTable } from "../components/table.js";
import { setLastAction } from "../shell.js";
import { openPage } from "../search.js";
import { histogramView } from "../components/histogram.js";

const put = (el, ...xs) => el.replaceChildren(...xs.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false));
const chip = ([text, ic, tone]) => h(`span.badge.${tone}`, icon(ic), h("span", text));
const VERDICT = { pass: ["Pass", "circle-check", "success"], fail: ["Fail", "circle-x", "danger"], na: ["Not checked", "circle-question-mark", "neutral"], hand: ["Check by hand", "clipboard", "neutral"] };
const KINDS = [["qualification", "Qualification"], ["practice", "Practice"], ["finals", "Finals"]];
const SI = { mass: "mass", length: "length", impulse: "impulse" };
const UNIT = { feet: "ft", seconds: "s", points: "points", count: "" };
const plain = (v, digits = 2) => (v === null || v === undefined ? "—" : String(+Number(v).toFixed(digits)));
const withUnit = (v, kind) => `${plain(v)}${UNIT[kind] ? ` ${UNIT[kind]}` : ""}`;
const show = async (v, kind) => (SI[kind] ? (await fmt(v, kind)).text : withUnit(v, kind));

/** Every run of the Monte Carlo as a point: the altimeter's height against the time, with the goal and the time window. */
function targetPlot(m, goal, win) {
  const W = 460, H = 250, L = 46, R = 12, T = 12, B = 36, xs = m.runs.map((r) => r[0]), ys = m.runs.map((r) => r[1]);
  const span = (a, extra) => { const lo = Math.min(...a, ...extra), hi = Math.max(...a, ...extra), pad = 0.05 * ((hi - lo) || 1); return [lo - pad, hi + pad]; };
  const [x0, x1] = span(xs, [goal]), [y0, y1] = span(ys, win), px = (x) => L + ((x - x0) / (x1 - x0)) * (W - L - R), py = (y) => H - B - ((y - y0) / (y1 - y0)) * (H - T - B);
  const s = (name, attrs, text) => { const e = document.createElementNS(SVG_NS, name); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v)); if (text !== undefined) e.textContent = text; return e; };
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", class: "arc-target", "aria-label": `${m.n} runs: altimeter ${plain(m.reading.p5)} to ${plain(m.reading.p95)} ft for nine of ten, goal ${plain(goal)} ft; time ${plain(m.time.p5)} to ${plain(m.time.p95)} s, window ${plain(win[0])} to ${plain(win[1])} s` });
  svg.append(s("rect", { class: "arc-window", x: L, y: py(win[1]), width: W - L - R, height: Math.max(1, py(win[0]) - py(win[1])) }), s("line", { class: "arc-goal", x1: px(goal), x2: px(goal), y1: T, y2: H - B }));
  for (const [x, y] of m.runs) svg.append(s("circle", { class: "arc-run", cx: px(x).toFixed(1), cy: py(y).toFixed(1), r: 2.2 }));
  svg.append(s("line", { class: "arc-axis", x1: L, x2: W - R, y1: H - B, y2: H - B }), s("line", { class: "arc-axis", x1: L, x2: L, y1: T, y2: H - B }));
  for (const [x, anchor] of [[Math.min(...xs), "start"], [Math.max(...xs), "end"]]) svg.append(s("text", { x: px(x), y: H - B + 14, "text-anchor": anchor }, plain(x)));
  for (const y of win) svg.append(s("text", { x: L - 5, y: py(y) + 4, "text-anchor": "end" }, plain(y)));
  svg.append(s("text", { x: (L + W - R) / 2, y: H - 6, "text-anchor": "middle" }, "Altimeter reading (ft)"), s("text", { x: 11, y: (T + H - B) / 2, "text-anchor": "middle", transform: `rotate(-90 11 ${(T + H - B) / 2})` }, "Time (s)"));
  return h("div.arc-target-box", svg, h("p.small.muted", `Each point is one run. Line: the goal of ${plain(goal)} ft. Band: ${plain(win[0])} to ${plain(win[1])} s, where the time costs nothing.`));
}

export function arcTab(host) {
  let st = null, seq = 0, tableOn = false;
  const patch = async (body, what, path = "/v1/arc/set") => {
    try { st = await api.post(path, body); setLastAction(what); render(); if (path !== "/v1/arc/set") refresh(); return true; } catch (e) { toastError("Not changed", e); render(); return false; }
  };
  const textNode = (promise, my) => { const el = h("span.mono", "…"); promise.then((t) => { if (my === seq) el.textContent = t; }).catch(() => { el.textContent = "—"; }); return el; };

  function limitInput(r, x) {
    const label = `${r.title}, ${x.label}`, id = `arc-lim-${r.id}-${x.field}`, set = (v) => patch({ limit: { rule: r.id, field: x.field, value: v } }, `${r.title}: limit ${v === null ? "back to the rules'" : "changed"}`);
    let input;
    if (SI[x.kind]) input = numberInput({ id, label, quantity: SI[x.kind], kind: x.kind, value: x.value, inline: true, onCommit: set });
    else {
      const f = h("input.num-field", { type: "text", inputmode: "decimal", id, "aria-label": label, value: plain(x.value, 6) });
      f.addEventListener("change", () => { const v = Number(f.value.trim().replace(",", ".")); if (!f.value.trim() || !Number.isFinite(v)) { toast("error", "Enter a number"); f.value = plain(x.value, 6); return; } set(v); });
      input = h("div.num-input", f, UNIT[x.kind] ? h("span.set-unit.muted", UNIT[x.kind]) : null);
    }
    return h("div.ir-limit", h("span.small.muted", x.label), input, x.edited ? h("button.btn.small", { type: "button", id: `arc-back-${r.id}-${x.field}`, title: `The rules say ${plain(x.file_value, 6)}${SI[x.kind] ? " (SI units)" : ""}`, onclick: () => set(null) }, icon("rotate-ccw"), "The rules'") : null);
  }
  const ruleHead = (r) => h("th", { scope: "row" }, r.title, h("div.small.muted", `${r.what} · ${st.source.year}, ${r.section}`), r.how ? h("details.small", h("summary", "How it is checked"), r.how) : null);

  function rulesCard(my) {
    const s = st, src = s.source, count = s.count;
    const rows = s.rows.map((r) => h("tr", { dataset: { rule: r.id, verdict: r.verdict } }, ruleHead(r),
      h("td", r.values.length ? textNode(Promise.all(r.values.map((v) => show(v.value, v.kind))).then((t) => t.join(" × ")), my) : "—"),
      h("td.ir-limits", r.limits.length ? r.limits.map((x) => limitInput(r, x)) : "—"),
      h("td", chip(VERDICT[r.verdict]), r.why ? h("div.small.arc-why", r.why) : null, r.page && r.verdict !== "pass" ? h("button.btn.small", { type: "button", "aria-label": `Open the page for ${r.title}`, onclick: () => openPage(r.page, r.tab) }, icon("arrow-right"), "Open the page") : null)));
    const year = h("input.num-field.arc-year", { type: "text", inputmode: "numeric", id: "arc-year", "aria-label": "Year of the rules", value: String(src.year) });
    year.addEventListener("change", () => patch({ year: Number.parseInt(year.value, 10) || 0 }, "Year of the rules changed"));
    return card({ title: "This rocket against the rules", collapsible: false, id: "arc-card", subtitle: `${count.pass} pass, ${count.fail} fail, ${count.na} not checked, ${count.hand} to check by hand`, body: [
      h("table.pk-table.ir-table", { id: "arc-rows" }, h("thead", h("tr", ["Rule", "This rocket", "Limit", "Verdict"].map((t) => h("th", { scope: "col" }, t)))), h("tbody", rows)),
      h("div.arc-source", { id: "arc-source" }, h("p.small", `${src.title}, ${src.edition}, dated ${src.date}, ${src.publisher}. Read on ${s.read}. `, h("span.mono.wrap", { id: "arc-url" }, src.url), " ",
        h("button.icon-btn", { type: "button", "aria-label": "Copy the address of the rules", title: "Copy the address", onclick: () => navigator.clipboard.writeText(src.url).then(() => setLastAction("Address copied")).catch(() => {}) }, icon("copy"))),
      h("div.ir-limit", h("label.small", { for: "arc-year" }, "Year of the rules"), year, src.own_year || src.changed ? h("button.btn.small", { type: "button", id: "arc-reset", onclick: () => patch({ reset: true }, "The rules file's limits again") }, icon("rotate-ccw"), `All as in the ${src.file_year} rules`) : null,
        src.own_year || src.changed ? h("span.small.muted", { id: "arc-own" }, `${src.own_year ? "Year entered by you. " : ""}${src.changed ? `${src.changed} limit${src.changed > 1 ? "s" : ""} changed by you.` : ""}`) : null),
      h("p.small.muted", "For another season, enter its year and change the limits that differ; the project keeps them."))] });
  }

  function eggsCard() {
    const e = st.eggs, sel = h("select.text-field", { id: "arc-egg-place", "aria-label": "Tube for the eggs" }, e.places.map((p) => h("option", { value: p.id }, p.name)));
    let mass = null;
    const input = numberInput({ id: "arc-egg-mass", label: "Mass of one egg", quantity: "mass", value: e.mass_kg, min: e.min_kg, max: e.max_kg, onCommit: (v) => { mass = v; } });
    const ready = e.aboard < e.wanted && e.places.length > 0;
    return card({ title: "Eggs", collapsible: false, id: "arc-eggs", subtitle: `${e.aboard} of ${e.wanted} on board`, body: ready
      ? [h("div.arc-egg-row", h("div.field", h("label.field-label", { for: "arc-egg-place" }, "Tube"), sel), input,
        h("button.btn.primary", { type: "button", id: "arc-egg-add", onclick: () => patch({ place: sel.value, ...(mass === null ? {} : { mass_kg: mass }) }, "Eggs added to the design", "/v1/arc/eggs") }, icon("plus"), `Add ${e.wanted - e.aboard} egg${e.wanted - e.aboard > 1 ? "s" : ""}`)), h("p.small.muted", e.note)]
      : h("p.muted", `${e.why.charAt(0).toUpperCase()}${e.why.slice(1)}.`) });
  }

  function goalRow() {
    const s = st, seg = segmented({ label: "Goal", options: [["qualification", "Qualification"], ["finals", "Finals"]], value: s.event, onChange: (v) => patch({ event: v }, v === "finals" ? "Goal of the finals" : "Goal of the qualification flights") });
    seg.id = "arc-event";
    const range = s.scoring.find((r) => r.id === "finals_goal").limits.map((x) => x.value);
    const f = h("input.num-field", { type: "text", inputmode: "decimal", id: "arc-finals-goal", "aria-label": "Goal announced for this finals flight, in feet", value: plain(s.goal_ft) });
    f.addEventListener("change", () => patch({ finals_goal_ft: f.value.trim() ? Number(f.value.trim().replace(",", ".")) : null }, "Finals goal changed"));
    return h("div.arc-goal-row", seg, s.event === "finals" ? h("div.num-input", f, h("span.set-unit.muted", "ft")) : h("span.mono", { id: "arc-goal" }, `${plain(s.goal_ft)} ft`),
      s.event === "finals" ? h("span.small.muted", s.goal_entered ? "Each finals flight has its own goal." : `Not announced yet: the middle of ${plain(range[0])} to ${plain(range[1])} ft. Each finals flight has its own goal.`) : null);
  }

  function scoreCard() {
    const s = st, f = s.flight, m = s.spread, win = s.scoring.find((r) => r.id === "duration").limits.map((x) => x.value);
    const tile = (label, value, id, sub) => h("div.kpi", { role: "group", "aria-label": label, id }, h("div.kpi-label", label), h("div.kpi-value", h("span.num", value)), sub ? h("div.kpi-sub.small.muted", sub) : null);
    const go = (x, text) => h("button.btn", { type: "button", id: x.page === "flight" ? "arc-go-flight" : "arc-go-mc", onclick: () => openPage(x.page) }, icon("arrow-right"), text);
    const one = f.reading_ft === undefined ? h("div.arc-need", { id: "arc-need-flight" }, h("p.muted", "Fly the rocket on the Flight page to see its score."), go(f, "Open the Flight page"))
      : h("div", { id: "arc-flight" }, f.status === "stale" ? banner("warning", "The flight is stale: run it again before you rely on this score.") : null,
        h("div.kpi-row.sheet-kpis", tile("Score of the simulated flight", plain(f.points), "arc-score", f.points === null ? f.why : "points, fewer is better"),
          tile("Altimeter would show", `${plain(f.reading_ft)} ft`, "arc-reading", `${plain(f.altitude_points)} points for height`), tile("Time in the air", `${plain(f.time_s)} s`, "arc-time", `${plain(f.time_points)} points for time`)),
        h("p.small.muted", "The altimeter turns air pressure into height for a standard day, so on a warm day it shows less than the true height."));
    const pct = (v) => (v === null ? "—" : `${Math.round(100 * v)} %`);
    const many = !m.n ? h("div.arc-need", { id: "arc-need-mc" }, h("p.muted", "Run the Monte Carlo to see how the score spreads from flight to flight."), go(m, "Open the Monte Carlo page"))
      : h("div", { id: "arc-spread" }, m.status === "stale" ? banner("warning", "The Monte Carlo is stale: run it again before you rely on these numbers.") : null,
        h("div.kpi-row.sheet-kpis", tile("Middle score", plain(m.points.p50), "arc-p50", `half of ${m.n} runs are better`), tile("Mean score", plain(m.points.mean), "arc-mean", `${plain(m.altitude_points.mean)} height, ${plain(m.time_points.mean)} time`),
          tile(`Best ${m.best.counted} of ${m.best.flown} flights`, plain(m.best.expected), "arc-best", "expected sum"), tile("Inside the time window", pct(m.in_time), "arc-intime", `${pct(m.too_short)} too short, ${pct(m.too_long)} too long`)),
        h("div.arc-plots", targetPlot(m, s.goal_ft, win), histogramView({ id: "arc-hist", title: "Score", unit: "points", hist: m.histogram })),
        h("div.btn-row", h("button.btn.small", { type: "button", id: "arc-runs-table", "aria-expanded": String(tableOn), onclick: () => { tableOn = !tableOn; render(); } }, icon("table"), tableOn ? "Hide the runs" : "Runs as a table")),
        tableOn ? dataTable({ id: "arc-runs", label: "Runs", height: 200, filename: "challenge_scores.csv", columns: [{ key: "r", label: "Altimeter", unit: "ft", numeric: true, sig: 4 }, { key: "t", label: "Time", unit: "s", numeric: true, sig: 4 }, { key: "p", label: "Score", numeric: true, sig: 4 }],
          rows: m.runs.map(([r, t, p]) => ({ r, t, p })) }) : null);
    return card({ title: "Score", collapsible: false, id: "arc-score-card", subtitle: "Points for height and time; fewer is better", body: [goalRow(), one, many,
      h("details", { id: "arc-scoring" }, h("summary", "How the score is counted"), h("table.pk-table", h("tbody", s.scoring.map((r) => h("tr", { dataset: { rule: r.id } }, ruleHead(r), h("td.ir-limits", r.limits.map((x) => limitInput(r, x))))))))] });
  }

  function flightModal(row) {
    const val = row || { date: "", kind: "qualification", reading_ft: null, times_s: [null, null], eggs_ok: true, note: "" };
    const text = (id, v, label, extra = {}) => { const f = h("input.text-field", { type: "text", id, "aria-label": label, ...extra }); f.value = v === null || v === undefined ? "" : String(v); return f; };
    const kind = h("select.text-field", { id: "arc-f-kind", "aria-label": "Kind of flight" }, KINDS.map(([k, t]) => h("option", { value: k, selected: val.kind === k || null }, t)));
    const date = text("arc-f-date", val.date, "Date", { placeholder: "2027-03-14", maxlength: "10" }), read = text("arc-f-reading", val.reading_ft, "Altimeter reading in feet", { inputmode: "decimal" });
    const t1 = text("arc-f-t1", val.times_s[0], "First stopwatch in seconds", { inputmode: "decimal" }), t2 = text("arc-f-t2", val.times_s[1], "Second stopwatch in seconds", { inputmode: "decimal" });
    const goal = text("arc-f-goal", row && row.kind === "finals" ? row.goal_ft : null, "Goal of this finals flight in feet", { inputmode: "decimal" }), note = text("arc-f-note", val.note, "Note", { maxlength: "200" });
    const eggs = h("input", { type: "checkbox", id: "arc-f-eggs", checked: val.eggs_ok || null }), out = h("p.arc-f-score", { id: "arc-f-score", "aria-live": "polite" });
    const numOf = (f) => { const v = f.value.trim().replace(",", "."); return v === "" ? null : Number(v); };
    const body = () => ({ date: date.value.trim(), kind: kind.value, reading_ft: numOf(read), times_s: [numOf(t1), numOf(t2)], eggs_ok: eggs.checked, note: note.value.trim(), goal_ft: kind.value === "finals" ? numOf(goal) : null });
    const goalField = h("div.field", h("label.field-label", { for: "arc-f-goal" }, "Goal announced (ft)"), goal);
    let n = 0;
    const live = async () => {
      goalField.hidden = kind.value !== "finals";
      const my = ++n, b = body(), qualGoal = st.scoring.find((r) => r.id === "altitude_goal").limits[0].value;
      try { const r = await api.post("/v1/arc/score", { reading_ft: b.reading_ft, times_s: b.times_s, eggs_ok: b.eggs_ok, goal_ft: b.goal_ft ?? (b.kind === "finals" ? null : qualGoal) }); if (my === n) out.textContent = r.points === null ? `No score yet: ${r.why}.` : `Score: ${plain(r.points)} points (${plain(r.altitude_points)} for height, ${plain(r.time_points)} for time).`; } catch (e) { if (my === n) out.textContent = ((e && e.info) || {}).message || "Check the numbers."; }
    };
    for (const f of [read, t1, t2, goal]) f.addEventListener("input", live);
    for (const f of [kind, eggs]) f.addEventListener("change", live);
    const field = (label, f, id) => h("div.field", h("label.field-label", { for: id }, label), f);
    modal({ title: row ? "Edit a flight" : "Add a flight", label: "Flight of the Rocketry Challenge", body: h("div.arc-flight-form", field("Kind", kind, "arc-f-kind"), field("Date", date, "arc-f-date"), field("Altimeter (ft)", read, "arc-f-reading"), field("Stopwatch 1 (s)", t1, "arc-f-t1"),
      field("Stopwatch 2 (s)", t2, "arc-f-t2"), goalField, field("Note", note, "arc-f-note"), h("label.check", eggs, "All eggs whole"), out),
    actions: [{ label: "Cancel" }, { label: row ? "Save" : "Add", primary: true, onClick: () => patch(row ? { flight: { id: row.id, ...body() } } : { add_flight: body() }, row ? "Flight changed" : "Flight added") }] });
    live();
    requestAnimationFrame(() => requestAnimationFrame(() => (row ? kind : date).focus()));
  }

  function sheetCard() {
    const s = st.sheet, q = s.qualification, f = s.finals;
    const rows = s.rows.map((r, i) => h("tr", { dataset: { flight: r.id, points: r.points === null ? "" : String(r.points) } }, h("th", { scope: "row" }, r.date || `Flight ${i + 1}`, r.note ? h("div.small.muted", r.note) : null), h("td", (KINDS.find(([k]) => k === r.kind) || [])[1], r.kind === "finals" ? h("div.small.muted", `goal ${plain(r.goal_ft)} ft`) : null),
      h("td.mono", withUnit(r.reading_ft, "feet")), h("td.mono", withUnit(r.mean_time_s, "seconds")), h("td", r.points === null ? h("span.small", `No score: ${r.why}`) : h("b.mono", plain(r.points))),
      h("td", h("div.btn-row", h("button.icon-btn", { type: "button", title: "Edit", "aria-label": `Edit flight ${i + 1}`, onclick: () => flightModal(r) }, icon("settings")), h("button.icon-btn", { type: "button", title: "Remove", "aria-label": `Remove flight ${i + 1}`, onclick: () => patch({ remove_flight: r.id }, "Flight removed") }, icon("trash"))))));
    return card({ title: "Flights flown", collapsible: false, id: "arc-sheet", subtitle: `${q.flown} of ${q.at_most} qualification flights entered, the best ${q.counted} count`, body: [
      rows.length ? h("table.pk-table", { id: "arc-flights" }, h("thead", h("tr", ["Flight", "Kind", "Altimeter", "Mean time", "Score", ""].map((t) => h("th", { scope: "col" }, t)))), h("tbody", rows)) : h("p.muted", "Enter what the altimeter and the two stopwatches showed; the score follows the rules."),
      q.sum !== null ? h("p", { id: "arc-best-sum" }, `Best ${q.counted} qualification flights: `, h("b.mono", plain(q.sum)), " points.") : null, f.sum !== null ? h("p", { id: "arc-finals-sum" }, "Finals flights together: ", h("b.mono", plain(f.sum)), " points.") : null,
      h("button.btn", { type: "button", id: "arc-flight-add", onclick: () => flightModal(null) }, icon("plus"), "Add a flight")] });
  }

  function render() {
    const my = ++seq, open = host.querySelector("#arc-scoring") && host.querySelector("#arc-scoring").open;
    for (const x of host.querySelectorAll(".mc-hist")) if (x.dispose) x.dispose();
    const b = banner("warning", st.guidance);
    b.id = "arc-guidance";
    put(host, b, h("p.small.muted", { id: "arc-note" }, st.note), scoreCard(), rulesCard(my), eggsCard(), sheetCard());
    if (open) host.querySelector("#arc-scoring").open = true;
  }
  return { load: async () => { st = await api.get("/v1/arc"); render(); }, state: () => st, flightModal };
}
