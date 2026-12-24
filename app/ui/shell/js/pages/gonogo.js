// Go/no-go (T23a; UI_SPEC 5.20 UX-GN1; FLT-24): one answer for the field from the weather at hand, the rocket and the launch field. The weather
// is a profile downloaded earlier on the Flight page or the project's own wind; the wind measured at the pad takes the place of the lowest
// level. "Check now" flies the project in it (job flier.field_day); the limits and the clock are judged again without a flight. Everything
// shown comes from GET /v1/flier/field-day; nothing here downloads.
import { h, icon } from "../dom.js";
import { pageFrame, setLastAction, pageWarnings, openDrawer, renderTopbar } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput } from "../components/inputs.js";
import { emptyState, warningsPanel } from "../components/feedback.js";
import { stateBadge } from "../components/badge.js";
import { banner, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import * as jobs from "../jobs.js";
import { onProject, project, refresh } from "../project.js";
import { errText, plainField, select } from "./flight_extras.js";
import { groundView } from "./flight_draw.js";

const VERDICT = { go: ["Go", "circle-check", "success"], caution: ["Caution", "triangle-exclamation-point", "warning"], no_go: ["No-go", "circle-x", "danger"] };
const KIND = { surface_wind: "speed", aloft_wind: "speed", landing: "altitude", ceiling: "apogee", apogee_3sigma: "apogee" };
const badge = (v) => { const [t, i, tone] = VERDICT[v]; return h(`span.badge.${tone}`, { dataset: { verdict: v } }, icon(i), h("span", t)); };
const LEVEL = { "1sigma": "1σ", "2sigma": "2σ", "3sigma": "3σ", 95: "95 %" };

export function goNoGoPage(id, p) {
  const weather = h("div", { id: "gn-weather" }), pad = h("div", { id: "gn-pad" }), limits = h("div", { id: "gn-limits" });
  const sheet = h("div.sheet", { id: "gn-sheet" });
  const frame = pageFrame(id, { tabs: p.tabs, inputs: h("div.inputs-stack", card({ title: "Weather for the launch", collapsible: false, body: [weather] }), card({ title: "Wind at the pad", collapsible: false, body: [pad] }), card({ title: "Limits", body: [limits] })), results: h("div.sheet-stack", sheet) });
  const badges = h("div.state-badges");
  frame.badgeRow.prepend(badges);
  const S = { g: null, job: null, map: null };

  async function put(patch, what) {
    try { S.g = await api.post("/v1/flier/field-day", patch); await refresh(); setLastAction(what); render(); return S.g; } catch (e) { toastError(`${what}: not done`, e); return null; }
  }

  // ------------------------------------------------------------------ left column
  function renderInputs() {
    const g = S.g, s = g.settings, own = g.project_levels ? `This project's wind (${g.project_levels} level${g.project_levels === 1 ? "" : "s"})` : "No wind in this project";
    const when = h("input.text-field", { id: "gn-launch", type: "datetime-local", value: s.launch_utc || "" });
    when.addEventListener("change", () => put({ launch_utc: when.value ? when.value.slice(0, 16) : null }, "Launch time changed"));
    weather.replaceChildren(select("Weather", "gn-profile", s.weather_id, [["", own], ...g.profiles.map((e) => [e.id, `${e.title} ${Number(e.lat).toFixed(2)}°, ${Number(e.lon).toFixed(2)}°, for ${String(e.valid_utc || "").replace("T", " ")} UTC`]), ...(g.missing ? [[s.weather_id, "The chosen download was removed"]] : [])],
      (v) => put({ weather_id: v || null }, "Weather chosen")),
    h("p.small.muted", g.profiles.length ? "Downloaded earlier and used without a connection." : "Nothing downloaded yet. ", g.profiles.length ? " " : null, h("a", { href: "#/flight" }, "Download for a site on the Flight page"), "."),
    h("div.field", h("label.field-label", { for: "gn-launch" }, "Launch time (UTC)"), when), h("p.small.muted", s.launch_utc ? "Empty: now." : `Empty: now, ${g.now_utc.replace("T", " ")} UTC.`));
    const o = s.observed;
    const on = h("input", { type: "checkbox", id: "gn-observed", checked: !!o });
    on.addEventListener("change", () => put({ observed: on.checked ? { speed_m_s: 0, from_deg: 270 } : null }, on.checked ? "Wind at the pad in use" : "Wind at the pad not used"));
    pad.replaceChildren(...[h("label.check", on, "I measured the wind at the pad"), ...(o ? [numberInput({ label: "Wind speed", quantity: "speed", value: o.speed_m_s, id: "gn-obs-speed", min: 0, max: 60, onCommit: (v) => put({ observed: { ...S.g.settings.observed, speed_m_s: v } }, "Wind at the pad changed") }),
      plainField({ label: "Comes from", id: "gn-obs-from", value: o.from_deg, min: 0, max: 360, unit: "°", onCommit: (v) => put({ observed: { ...S.g.settings.observed, from_deg: v } }, "Wind at the pad changed") })]
      : [h("p.small.muted", "With an anemometer reading the check uses it for the wind near the ground.")])]);
    const L = s.limits, R = g.ranges;
    const lim = (key, label, kind) => (kind === "speed" ? numberInput({ label, quantity: "speed", value: L[key], id: `gn-${key}`, min: R[key][0], max: R[key][1], onCommit: (v) => put({ limits: { [key]: v } }, "Limit changed") })
      : plainField({ label, id: `gn-${key}`, value: L[key], min: R[key][0], max: R[key][1], unit: "h", onCommit: (v) => put({ limits: { [key]: v } }, "Limit changed") }));
    limits.replaceChildren(lim("surface_no_go_m_s", "No-go above this wind at the ground", "speed"), lim("surface_caution_m_s", "Caution above", "speed"), lim("aloft_caution_m_s", "Caution above this wind aloft", "speed"),
      lim("valid_h", "Weather may be off the launch by", "h"), lim("age_h", "Weather may be old by", "h"),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "gn-limits-reset", onclick: () => put({ limits: { ...g.defaults } }, "Limits as delivered") }, icon("rotate-ccw"), "As delivered")),
      h("p.small.muted", "20 mph (8.9 m/s) at the ground and 20° of rail are the NAR and Tripoli high-power rules. The others are this app's. The altitude ceiling and the field boundary belong to the launch site."));
  }

  // ------------------------------------------------------------------ the answer
  function value(r) {
    if (r.value === null || r.value === undefined) return h("span.muted", "—");
    if (KIND[r.id]) return num(r.value, KIND[r.id]);
    return r.unit === "h" ? `${r.value.toFixed(1)} h` : r.unit === "km" ? `${Math.round(r.value)} km` : r.unit === "deg" ? `${r.value.toFixed(1)}°` : String(r.value);
  }
  function limit(r) {
    const L = r.limit;
    if (L === null || L === undefined) return h("span.muted", "—");
    if (r.id === "surface_wind") return [num(L.no_go, "speed"), h("div.small.muted", "caution ", num(L.caution, "speed"))];
    if (r.id === "weather_age") return `${L.valid_h} h`;
    if (r.id === "landing") return `${LEVEL[L] || L} ellipse inside`;
    if (r.id === "checks") return "none warns";
    if (r.unit === "km") return `${L} km`;
    return KIND[r.id] ? num(L, KIND[r.id]) : r.unit === "deg" ? `${L}°` : String(L);
  }

  const about = (r) => ({ warnings: r.warnings.map((w) => ({ severity: "warning", what: w })),
    methods: ["The project's flight by the 3-DOF in the weather above", r.map.source === "mc" ? `The landing ellipse of the Monte Carlo's ${r.map.runs} flights` : "The landing ellipse estimated by moving each Monte Carlo parameter by one standard deviation"],
    leftOut: ["gusts and turbulence", "people, vehicles, aircraft and fire danger: look before you launch"] });

  function render() {
    const g = S.g;
    if (!g) return;
    renderInputs();
    const r = g.result, busy = S.job && !S.job.finished;
    badges.replaceChildren(stateBadge(!r ? "unsolved" : g.current ? "solved" : "stale"));
    if (r) badges.append(pageWarnings(id, r.warnings.length, () => openDrawer("warnings", warningsPanel(about(r))))); else pageWarnings(id, 0);
    if (S.map && S.map.dispose) { S.map.dispose(); S.map = null; }
    if (!g.has_rocket) { sheet.replaceChildren(h("div", { id: "gn-empty" }, emptyState({ iconName: "rocket", text: "Build or import a rocket first.", action: "Open the Rocket Designer", onAction: () => { location.hash = "#/designer"; } }))); renderTopbar(); return; }
    if (!r) {
      sheet.replaceChildren(h("div", { id: "gn-empty" }, emptyState({ iconName: "shield-check", text: "Choose the weather and enter the wind you measured, then check. It flies your rocket in that air and holds the result against the field, the ceiling and the wind limits.", action: "Check now", onAction: () => check() })), h("p.small.muted", g.guidance));
      renderTopbar();
      return;
    }
    const [t, ic, tone] = VERDICT[r.verdict];
    const why = r.rows.filter((x) => r.reasons.includes(x.id));
    const kids = [g.current ? null : h("div", { id: "gn-stale" }, banner("warning", "Something changed since this check. Check again before you rely on it.", { action: "Check again", onAction: () => check() })),
      h(`div.gn-verdict.${tone}`, { id: "gn-verdict", role: "status", dataset: { verdict: r.verdict, reasons: r.reasons.join(" "), current: g.current ? "1" : "0" } }, h("span.gn-icon", icon(ic, "nav")), h("div", h("div.gn-word", t),
        r.verdict === "go" ? h("div", { id: "gn-why" }, "Every check below is in order.") : h("ul.gn-reasons", { id: "gn-why" }, why.map((x) => h("li", h("b", x.title), `: ${x.why}`)))), h("p.small.gn-guidance", { id: "gn-guidance" }, r.guidance)),
      h("div.table-scroll.gn-scroll", { tabindex: "0", role: "region", "aria-label": "What was checked" }, h("table.mapping-table.gn-table", { id: "gn-table" }, h("thead", h("tr", h("th", { scope: "col" }, "Check"), h("th", { scope: "col" }, "Result"), h("th.right", { scope: "col" }, "Value"), h("th.right", { scope: "col" }, "Limit"), h("th", { scope: "col" }, "Why"))),
        h("tbody", r.rows.map((x) => h("tr", { dataset: { row: x.id, verdict: x.verdict } }, h("th", { scope: "row" }, x.title, x.source ? h("div.small.muted", x.source) : null), h("td", badge(x.verdict)), h("td.right", value(x)), h("td.right", limit(x)), h("td.gn-why", x.why)))))),
      h("h3.sheet-h", "Where it may land")];
    const m = r.map;
    if (m.landing_m) {
      S.map = groundView({ id: "gn-map", result: null, height: 420, overlay: { ground: m.ground, track: m.track, landing_m: m.landing_m, ellipses: m.ellipses, field: m.field, highlight: m.require, key: `Lines: 1σ, 2σ, 95 %, 3σ ellipses of the landing point${m.field ? " · the field boundary" : ""}` },
        label: `Predicted landing ${Math.round(Math.hypot(...m.landing_m))} m from the pad with its ${LEVEL[m.require]} ellipse${m.field ? " and the field boundary" : ""}, North up` });
      kids.push(S.map, h("p.small.muted", { id: "gn-map-note" }, m.source === "mc" ? `Ellipses from the Monte Carlo's ${m.runs} flights.` : `Ellipses estimated from ${m.runs} quick flights. Run the Monte Carlo in the project's own weather for the full picture.`, m.field ? "" : " Draw the field boundary on the Monte Carlo page."));
    } else kids.push(h("p.muted", "The flight gave no landing point."));
    if (r.flight) kids.push(h("p.small", { id: "gn-flight" }, "Flown in this air: apogee ", num(r.flight.apogee_agl_m, "apogee"), ", rail exit ", num(r.flight.rail_exit_speed_m_s, "speed"), ", landing ", num(r.flight.distance_m, "altitude"), ` away after ${Math.round(r.flight.landing_t_s)} s.`));
    sheet.replaceChildren(...kids.filter(Boolean));
    sheet.classList.toggle("gn-busy", !!busy);
    renderTopbar();
  }

  async function check() {
    try {
      const hd = await jobs.start("flier.field_day", {}, "/v1/flier/field-day/check");
      S.job = hd;
      hd.done.then(async () => { await load(); if (hd.state === "done") setLastAction(`Go/no-go: ${VERDICT[hd.result.verdict][0]}`); else if (hd.state === "failed") toastError("The check failed", { info: hd.error || {} }); });
      return hd;
    } catch (e) { toastError("The check did not start", e); return null; }
  }

  async function load() {
    try { S.g = await api.get("/v1/flier/field-day"); render(); } catch (e) { sheet.replaceChildren(banner("error", errText(e))); }
  }

  let rev = -1, clock = null;
  const pg = { el: frame.el, frame, tab: null, state: S, reload: load, check, put,
    onVisible: (on) => { clearInterval(clock); if (on) { rev = (project.status || {}).revision; load(); clock = setInterval(load, 60000); } } };   // the ages go on while the page is looked at
  Object.defineProperty(pg, "primary", { get() {
    const g = S.g;
    if (!g || !g.has_rocket) return { text: "Check now", disabled: true, reason: "Build or import a rocket first" };
    return { text: "Check now", run: async () => { const hd = await check(); if (!hd) throw new Error("the check did not start"); return hd; } };
  } });
  onProject((st) => { if (!frame.el.hidden && st && st.revision !== rev) { rev = st.revision; load(); } });
  pg.ready = load();
  window.__gonogo = pg;
  return pg;
}
