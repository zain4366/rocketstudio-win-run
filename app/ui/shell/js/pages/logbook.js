// Flight Logbook (T23a; UI_SPEC 5.20 UX-LB1 to UX-LB3; FLT-23): the real flights of this rocket, kept in its project.
//   Flights                  what was flown: date, site, motor, weather, notes, photos, the prediction of the day and the imported log (UX-LB1)
//   Predicted and measured   the two laid over each other, the difference below (UX-LB2)
//   Drag correction          the drag factor with which the project's own flight reaches the measured apogee; dated, applied only by the user (UX-LB3)
// Every number comes from the sidecar (/v1/flier/logbook/*). A photo is made smaller here before it goes into the project file. Each change
// is one undo step.
import { h, icon } from "../dom.js";
import { pageFrame, setLastAction, renderTopbar } from "../shell.js";
import { card } from "../components/card.js";
import { numberInput, segmented } from "../components/inputs.js";
import { emptyState } from "../components/feedback.js";
import { pluginMarks } from "../components/badge.js";
import { closePlots, plot } from "../components/plot.js";
import { confirm, modal } from "../components/modal.js";
import { banner, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import { num } from "../format.js";
import { onProject, project, refresh } from "../project.js";
import { onOneAxis } from "./flight_compare.js";
import { errText, runJob, select } from "./flight_extras.js";

const VAR = { altitude: ["Altitude AGL", "m"], vz: ["Vertical speed", "m/s"], speed: ["Speed", "m/s"], acceleration: ["Acceleration", "m/s²"] };
const KEYS = [["apogee_agl_m", "Apogee AGL", "apogee"], ["apogee_t_s", "Time of apogee", "time"], ["max_speed_m_s", "Max speed", "speed"]];
const EDGE = 1400;                                   // a photo's longer side, pixels
const signed = (rel) => `${rel > 0 ? "+" : rel < 0 ? "−" : ""}${Math.abs(rel * 100).toFixed(1)} %`;

/** A picture file as a JPEG of at most `limit` bytes, Base64. */
export async function smallPhoto(file, limit) {
  const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
  let k = Math.min(1, EDGE / Math.max(bmp.width, bmp.height)), q = 0.85;
  for (let i = 0; i < 8; i++) {
    const c = h("canvas"), W = Math.max(1, Math.round(bmp.width * k)), H = Math.max(1, Math.round(bmp.height * k));
    c.width = W; c.height = H;
    const g = c.getContext("2d");
    g.fillStyle = "#fff"; g.fillRect(0, 0, W, H); g.drawImage(bmp, 0, 0, W, H);
    const b64 = c.toDataURL("image/jpeg", q).split(",")[1];
    if (b64.length * 0.75 <= limit) return b64;
    k *= 0.8; q = Math.max(0.6, q - 0.06);
  }
  throw new Error("the picture could not be made small enough");
}

export function logbookPage(id, p) {
  const sheets = Object.fromEntries(p.tabs.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const addBody = h("div", { id: "lb-add" }), editBody = h("div", { id: "lb-edit" });
  const editCard = card({ title: "This flight", id: "lb-edit-card", collapsible: false, body: [editBody] });
  const frame = pageFrame(id, { tabs: p.tabs, inputs: h("div.inputs-stack", card({ title: "Add a flight", collapsible: false, body: [addBody] }), editCard), results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const S = { b: null, sel: null, variable: "altitude", whole: false, last: null, seq: 0, photos: new Map(), job: null };
  const jobHost = h("div", { id: "lb-job", "aria-live": "polite" });
  const cur = () => (S.b ? S.b.flights.find((f) => f.id === S.sel) || null : null);

  // ------------------------------------------------------------------ changes
  async function post(path, body, what) {
    try {
      const r = await api.post(`/v1/flier/logbook/${path}`, body);
      S.b = { ...S.b, ...r };
      if (r.id) S.sel = r.id;
      await refresh();
      setLastAction(what);
      render();
      return r;
    } catch (e) { toastError(`${what}: not done`, e); return null; }
  }
  const edit = (patch, what) => post("edit", { id: S.sel, ...patch }, what);
  const add = (prediction) => post("add", { prediction, date: S.b.suggest.date }, "Flight added to the logbook");
  async function remove(f) {
    if (await confirm({ title: "Remove this flight", message: `Remove the flight of ${f.date || "no date"}${f.photos.length ? `, its ${f.photos.length} photo${f.photos.length === 1 ? "" : "s"}` : ""} and its drag correction from the logbook? Undo brings it back. An imported log stays in the project.`, confirmLabel: "Remove" })) await post("remove", { id: f.id }, "Flight removed (Undo brings it back)");
  }

  // ------------------------------------------------------------------ left: add, edit
  function renderAdd() {
    const b = S.b, fl = b.flight, ready = fl.status === "solved" && fl.apogee_agl_m !== null;
    addBody.replaceChildren(h("p.small", { id: "lb-prediction" }, ready ? ["The flight on the Flight page is kept as the prediction: apogee ", num(fl.apogee_agl_m, "apogee"), ` (${fl.engine === "6dof" ? "6-DOF" : "3-DOF"}).`]
      : fl.status === "stale" ? "The flight on the Flight page is out of date. Run it again to keep it as the prediction." : "Run the flight first to keep what it predicts."),
    h("div.btn-row", h("button.btn.primary", { type: "button", id: "lb-add-flight", disabled: !ready, onclick: () => add(true) }, icon("plus"), "Add this flight"),
      h("button.btn", { type: "button", id: "lb-add-bare", onclick: () => add(false) }, "Add without a prediction"),
      ready ? null : h("button.btn", { type: "button", onclick: () => { location.hash = "#/flight"; } }, icon("trending-up"), "Open Flight")));
  }

  function renderEdit() {
    const f = cur();
    editCard.hidden = !f;
    if (!f) return;
    const text = (key, label, extra = {}) => {
      const i = h(extra.area ? "textarea.text-field" : "input.text-field", { id: `lb-${key}`, ...(extra.area ? { rows: "4" } : { type: extra.type || "text" }), maxlength: String(extra.max || 80), placeholder: extra.placeholder || "" });
      i.value = f[key] || "";
      i.addEventListener("change", () => edit({ [key]: i.value }, `${label} changed`));
      return h("div.field", h("label.field-label", { for: `lb-${key}` }, label), i);
    };
    const fileIn = h("input", { type: "file", id: "lb-photo-file", accept: "image/jpeg,image/png,image/webp", multiple: true, hidden: true });
    fileIn.addEventListener("change", () => { const fs = [...(fileIn.files || [])]; fileIn.value = ""; addPhotos(fs); });
    editBody.replaceChildren(text("date", "Date", { type: "date", max: 10 }), text("site", "Launch site"), text("motor", "Motor"), text("weather", "Weather", { max: 200 }),
      select("How it went", "lb-outcome", f.outcome, Object.entries(S.b.outcomes), (v) => edit({ outcome: v }, "Outcome changed")),
      select("Its altimeter log", "lb-log", f.log_id, [["", S.b.logs.length ? "No log" : "No log in this project yet"], ...S.b.logs.map((l) => [l.id, l.name]), ...(f.log_id && !S.b.logs.some((l) => l.id === f.log_id) ? [[f.log_id, "The linked log was removed"]] : [])],
        (v) => edit({ log_id: v || null }, v ? "Log linked" : "Log unlinked")),
      S.b.logs.length ? h("span") : h("p.small.muted", h("a", { href: "#/flight" }, "Import a log on the Flight page, Compare"), "."),
      numberInput({ label: "Measured apogee AGL, when there is no log", quantity: "altitude", kind: "apogee", value: f.typed_apogee_m, id: "lb-apogee", min: 1, max: 200000, onCommit: (v) => edit({ apogee_m: v }, "Measured apogee changed") }),
      text("notes", "Notes", { area: true, max: 4000, placeholder: "What happened, what to change next time" }),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "lb-photo-add", disabled: f.photos.length >= S.b.limits.photos, onclick: () => fileIn.click() }, icon("image"), "Add photos…"), fileIn,
        h("button.btn.small", { type: "button", id: "lb-remove", onclick: () => remove(f) }, icon("trash"), "Remove flight")),
      h("p.small.muted", `Up to ${S.b.limits.photos} photos, made smaller and stored in the project file (${(S.b.photo_bytes / 1e6).toFixed(1)} of ${(S.b.limits.photos_bytes / 1e6).toFixed(0)} MB used).`));
  }

  async function addPhotos(files) {
    const f = cur();
    for (const x of files) {
      let b64 = null;
      try { b64 = await smallPhoto(x, S.b.limits.photo_bytes); } catch (e) { toast("error", `${x.name} is not a picture this app can read`, { message: String(e.message || e) }); continue; }
      if (!await post("photo", { id: f.id, name: x.name.replace(/\.[^.]+$/, ".jpg"), base64: b64 }, "Photo added")) break;
    }
  }

  async function picture(f, q) {
    if (!S.photos.has(q.id)) S.photos.set(q.id, api.post("/v1/flier/logbook/photo/get", { id: f.id, photo: q.id }).then((r) => `data:${r.type};base64,${r.base64}`));
    try { return await S.photos.get(q.id); } catch (e) { S.photos.delete(q.id); throw e; }
  }

  // ------------------------------------------------------------------ UX-LB1 flights
  function renderFlights() {
    const b = S.b, host = sheets.Flights;
    if (!b.flights.length) {
      host.replaceChildren(h("div", { id: "lb-empty" }, emptyState({ iconName: "clipboard", text: "No flight in the logbook yet. Fly the rocket here first, then on the field; add the flight and link its altimeter log to see how close the prediction was." })));
      return;
    }
    const rows = b.flights.map((f) => {
      const pr = f.prediction;
      return h("tr", { dataset: { flight: f.id, selected: f.id === S.sel ? "1" : "0" } }, h("th", { scope: "row" }, h("button.lb-pick", { type: "button", "aria-pressed": String(f.id === S.sel), onclick: () => { S.sel = f.id; render(); } }, f.date || "no date"),
        f.photos.length ? h("span.muted.lb-count", { title: `${f.photos.length} photo${f.photos.length === 1 ? "" : "s"}` }, icon("image"), String(f.photos.length)) : null), h("td", f.motor || "—"), h("td", f.site || "—"),
      h("td.right", pr ? num(pr.summary.apogee_agl_m, "apogee") : h("span.muted", "none")), h("td.right", { title: f.measured.source === "log" ? `from ${f.measured.log_name}` : f.measured.source === "typed" ? "entered by hand" : "" }, num(f.measured.apogee_m, "apogee")),
      h("td.right", f.difference_rel === null ? "—" : signed(f.difference_rel)), h("td", b.outcomes[f.outcome]));
    });
    host.replaceChildren(h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Flights of this rocket" }, h("table.mapping-table.lb-table", { id: "lb-table" }, h("thead", h("tr", ["Date", "Motor", "Site"].map((t) => h("th", { scope: "col" }, t)), ["Predicted apogee", "Measured apogee", "Difference"].map((t) => h("th.right", { scope: "col" }, t)), h("th", { scope: "col" }, "How it went"))), h("tbody", rows))), detail());
  }

  function detail() {
    const f = cur();
    if (!f) return h("span");
    const pr = f.prediction, sm = pr && pr.summary;
    const strip = h("div.lb-photos", { id: "lb-photos" }, f.photos.map((q) => {
      const img = h("img", { alt: q.name, loading: "lazy" });
      picture(f, q).then((u) => { img.src = u; }).catch(() => { img.alt = `${q.name} could not be read`; });
      return h("figure.lb-photo", { dataset: { photo: q.id } }, h("button.lb-photo-open", { type: "button", "aria-label": `Show ${q.name}`, onclick: () => openPhoto(f, q) }, img), h("figcaption", h("span", q.name),
        h("button.icon-btn", { type: "button", "aria-label": `Remove ${q.name}`, onclick: () => post("photo/remove", { id: f.id, photo: q.id }, "Photo removed (Undo brings it back)") }, icon("trash"))));
    }));
    return h("section.lb-detail", { id: "lb-detail", "aria-label": `Flight of ${f.date}` }, h("h3.sheet-h", `Flight of ${f.date || "no date"}`), pr ? pluginMarks(pr.marks) : null,
      f.weather ? h("p", f.weather) : null, f.notes ? h("p.lb-notes", { id: "lb-notes-shown" }, f.notes) : null,
      pr ? h("table.fc-table", { id: "lb-predicted" }, h("tbody", [["Predicted for it", `${pr.engine === "6dof" ? "6-DOF" : "3-DOF"}, ${pr.designations.join(" + ") || "no motor"}`], ["Apogee AGL", num(sm.apogee_agl_m, "apogee")], ["Max speed", num(sm.max_speed_m_s, "speed")],
        ["Rail-exit speed", num(sm.rail_exit_speed_m_s, "speed")], ["Lift-off mass", num(sm.liftoff_mass_kg, "mass")], ["Landing distance", num(sm.landing_distance_m, "altitude")], ...(pr.drag_calibration ? [["Drag correction in it", `× ${pr.drag_calibration.factor.toFixed(3)}`]] : [])]
        .map(([k, v]) => h("tr", h("th", { scope: "row" }, k), h("td", v)))))
        : h("p.muted", "Added without a prediction."),
      f.rocket_changed ? h("p.small.muted", { id: "lb-changed" }, icon("info"), " The rocket has been changed since. The prediction above is the one made for that flight.") : null,
      f.measured.log_missing ? banner("warning", "The log linked to this flight is no longer in the project.") : null,
      f.photos.length ? strip : null,
      h("div.btn-row", h("button.btn", { type: "button", id: "lb-to-overlay", disabled: !f.comparable, onclick: () => frame.setTab(1) }, icon("chart-line"), "Compare with its log"),
        h("button.btn", { type: "button", id: "lb-to-drag", disabled: f.measured.apogee_m === null, onclick: () => frame.setTab(2) }, icon("target"), "Correct the drag")));
  }

  async function openPhoto(f, q) {
    try { const u = await picture(f, q); modal({ title: q.name, wide: true, body: h("img.lb-photo-big", { src: u, alt: q.name }), actions: [{ label: "Close", primary: true }] }); } catch (e) { toastError("The photo could not be read", e); }
  }

  const pickFlight = (label, of) => select(label, `lb-pick-${of}`, S.sel, S.b.flights.map((f) => [f.id, [f.date, f.motor, f.site].filter(Boolean).join(" · ") || "no date"]), (v) => { S.sel = v; render(); });

  // ------------------------------------------------------------------ UX-LB2 predicted and measured
  async function renderOverlay() {
    const host = sheets["Predicted and measured"], f = cur(), my = ++S.seq;
    if (!f) { closePlots(host); host.replaceChildren(emptyState({ iconName: "chart-line", text: "Add a flight first." })); return null; }
    const pick = pickFlight("Flight", "overlay");
    let r;
    try { r = await api.post("/v1/flier/logbook/overlay", { id: f.id }); } catch (e) {
      if (my !== S.seq) return null;
      const i = (e && e.info) || {};
      S.last = null;
      closePlots(host);
      host.replaceChildren(pick, h("div", { id: "lb-no-overlay" }, emptyState({ iconName: "chart-line", text: `${(i.message || "").charAt(0).toUpperCase()}${(i.message || errText(e)).slice(1)}.${i.fix ? ` ${i.fix.charAt(0).toUpperCase()}${i.fix.slice(1)}.` : ""}` })));
      return null;
    }
    if (my !== S.seq) return null;
    S.last = r;
    const have = Object.keys(VAR).filter((v) => r.curves.every((c) => c.vars[v]));
    if (!have.includes(S.variable)) S.variable = have[0] || "altitude";
    const v = S.variable, [lab, unit] = VAR[v];
    const seg = segmented({ label: "Quantity", small: true, value: v, options: have.map((k) => [k, VAR[k][0]]), onChange: (x) => { S.variable = x; renderOverlay(); } });
    const both = Math.min(...r.curves.map((c) => c.vars[v].t[c.vars[v].t.length - 1])), last = Math.max(...r.curves.map((c) => c.vars[v].t[c.vars[v].t.length - 1]));
    const cut = ({ t, v: y }) => { if (S.whole) return { t, v: y }; const n = t.filter((x) => x <= both * 1.1).length; return { t: t.slice(0, n), v: y.slice(0, n) }; };
    const m = onOneAxis(r.curves.map((c) => cut(c.vars[v])));
    const span = last > both * 1.1 ? segmented({ label: "Part of the flight", small: true, value: S.whole ? "whole" : "both", options: [["both", "Where both are known"], ["whole", "Whole flight"]], onChange: (x) => { S.whole = x === "whole"; renderOverlay(); } }) : null;
    const dv = (r.differences[0] || { vars: {} }).vars[v], d = dv ? cut(dv) : null;      // the two plots share their time axis
    closePlots(host);
    host.replaceChildren(...[pick, h("div.btn-row", { id: "lb-overlay-tools" }, seg, span, h("button.btn.small", { type: "button", id: "lb-align", onclick: () => align(f) }, icon("move-horizontal"), "Line up the log's clock")),
      plot({ id: "lb-plot", title: `${lab}: predicted and measured`, x: { label: "Time", unit: "s", values: m.t }, y: { label: lab, unit }, height: 320, filename: "predicted_and_measured.csv", syncKey: "logbook",
        series: r.curves.map((c, i) => ({ label: c.id === r.reference ? "Predicted" : "Measured", values: m.ys[i], role: i ? undefined : "current" })) }),
      d ? plot({ id: "lb-diff", title: `${lab}: measured less predicted`, x: { label: "Time", unit: "s", values: d.t }, y: { label: "Difference", unit }, height: 200, filename: "difference.csv", syncKey: "logbook", series: [{ label: "Difference", values: d.v, role: "current" }] }) : null,
      h("table.mapping-table.lb-table", { id: "lb-key" }, h("thead", h("tr", h("th", { scope: "col" }, ""), KEYS.map(([, t]) => h("th.right", { scope: "col" }, t)))), h("tbody", r.curves.map((c) => h("tr", h("th", { scope: "row" }, c.id === r.reference ? "Predicted" : `Measured (${c.name})`), KEYS.map(([k, , q]) => h("td.right", num(c.key[k], q))))),
        h("tr", h("th", { scope: "row" }, "Difference"), KEYS.map(([k, , q]) => h("td.right", num(r.curves[1].key_difference[k], q)))))),
      h("p.small.muted", "A log's clock starts when the altimeter noticed the launch. Lining it up moves the log, not the prediction.")].filter(Boolean));
    return r;
  }

  async function align(f) {
    try {
      const r = await api.post("/v1/flier/logbook/align", { id: f.id });
      await refresh();
      setLastAction(`Log moved by ${r.offset_s.toFixed(2)} s`);
      await renderOverlay();
      return r;
    } catch (e) { toastError("The log could not be lined up", e); return null; }
  }

  // ------------------------------------------------------------------ UX-LB3 drag correction
  function renderDrag() {
    const host = sheets["Drag correction"], b = S.b, f = cur();
    if (!f) { host.replaceChildren(emptyState({ iconName: "target", text: "Add a flight with a measured apogee first." })); return; }
    const m = f.measured, busy = !!S.job;
    const find = h("button.btn.primary", { type: "button", id: "lb-find-drag", disabled: m.apogee_m === null || busy, onclick: () => findDrag(f) }, icon("target"), "Find the drag that fits");
    const rows = b.calibrations.map((c) => h("tr", { dataset: { correction: c.id, applied: c.applied ? "1" : "0" } }, h("th", { scope: "row" }, c.date || "no date", h("div.small.muted", c.name)),
      h("td.right.mono", { dataset: { factor: String(c.factor) } }, `× ${c.factor.toFixed(3)}`), h("td.right", num(c.predicted_m, "apogee")), h("td.right", num(c.measured_m, "apogee")),
      h("td.right", { dataset: { within: c.within_motor_spread ? "1" : "0" } }, "± ", num(c.motor_spread_m, "apogee")), h("td", c.engine === "6dof" ? "6-DOF" : "3-DOF"),
      h("td", c.applied ? h("span.badge.success", icon("circle-check"), h("span", "In use")) : h("button.btn.small", { type: "button", dataset: { apply: c.id }, onclick: () => post("apply", { id: c.id }, "Drag correction applied: run the flight again") }, icon("check"), "Apply"))));
    const last = b.calibrations.find((c) => c.flight === f.id);
    host.replaceChildren(...[h("p.muted.small", "Finds one factor on the whole drag curve with which this project's own flight reaches the measured apogee, in the weather kept with that flight. It is applied only when you say so, and every flight says it is in use."),
      pickFlight("Flight", "drag"), m.apogee_m === null ? banner("info", "This flight has no measured apogee. Link its log, or enter the apogee on the left.")
        : h("p", { id: "lb-drag-basis" }, "Measured apogee ", num(m.apogee_m, "apogee"), m.source === "log" ? ` from ${m.log_name}.` : ", entered by hand."),
      h("div.btn-row", find, b.applied ? h("button.btn", { type: "button", id: "lb-clear-drag", onclick: () => post("clear", {}, "Drag correction taken off: run the flight again") }, icon("x"), "Fly with the predicted drag") : null), jobHost,
      last && last.within_motor_spread ? h("div", { id: "lb-within" }, banner("info", "This difference is no larger than the usual spread of the motor itself. It says little about the drag; more flights would.")) : null,
      b.applied ? h("p", { id: "lb-applied", dataset: { factor: String(b.applied.factor) } }, icon("circle-check"), ` In use now: drag × ${b.applied.factor.toFixed(3)}${b.applied.date ? `, from the flight of ${b.applied.date}` : ""}.`) : null,
      rows.length ? h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Drag corrections" }, h("table.mapping-table.lb-table", { id: "lb-corrections" }, h("thead", h("tr", h("th", { scope: "col" }, "Flight"), ["Drag", "Predicted", "Measured", "Motor's own spread"].map((t) => h("th.right", { scope: "col" }, t)), ["Engine", ""].map((t) => h("th", { scope: "col" }, t)))), h("tbody", rows)))
        : h("p.muted", { id: "lb-no-corrections" }, "No correction found yet.")].filter(Boolean));
  }

  async function findDrag(f) {
    S.job = runJob(jobHost, { kind: "flier.calibrate", params: { id: f.id }, route: "/v1/flier/logbook/calibrate", label: "Finding the drag that fits" });
    renderDrag();
    const hd = await S.job;
    S.job = null;
    if (hd && hd.state === "failed") { const i = hd.error || {}; S.failed = i; }
    await refresh();
    await load();
    return hd;
  }

  // ------------------------------------------------------------------ the page
  function render() {
    if (!S.b) return;
    if (!cur()) S.sel = S.b.flights.length ? S.b.flights[0].id : null;
    const typing = document.activeElement && editBody.contains(document.activeElement) ? document.activeElement.id : null;
    renderAdd(); renderEdit();
    if (typing) { const el = document.getElementById(typing); if (el) el.focus(); }
    renderFlights();
    if (pg.tab === "Predicted and measured") renderOverlay();
    if (pg.tab === "Drag correction") renderDrag();
  }

  async function load() {
    try { S.b = await api.get("/v1/flier/logbook"); render(); } catch (e) { sheets.Flights.replaceChildren(banner("error", errText(e))); }
    renderTopbar();
  }

  function show(t) {
    pg.tab = t;
    for (const [k, el] of Object.entries(sheets)) el.hidden = k !== t;
    if (S.b && t === "Predicted and measured") renderOverlay();
    if (S.b && t === "Drag correction") renderDrag();
  }

  let rev = -1;
  const pg = { el: frame.el, frame, tab: p.tabs[0], state: S, reload: load, add, edit, findDrag, align, addPhotos, renderOverlay,
    onVisible: (on) => { if (on) { rev = (project.status || {}).revision; load(); } } };
  onProject((st) => { if (!frame.el.hidden && st && st.revision !== rev) { rev = st.revision; load(); } });
  pg.ready = load();
  window.__logbook = pg;
  return pg;
}
