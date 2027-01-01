// Flight Computer Bench (T30a; UI_SPEC 5.23 UX-HB1 to UX-HB4; FLT-25; ADR-035). The app plays the sensors of the solved flight to a flight computer in real time, listens to what it answers, and lays its events beside the planned ones.
//   Test    UX-HB1 the connection (loop-back without hardware, or a serial port), what is sent, what must come back;
//           UX-HB3 while it runs: the timeline with every event as it lands, the lines of the flight computer, Cancel;
//           UX-HB4 the verdict of every event, how well the pace was kept, the tests kept in the project
//   Format  UX-HB2 the columns of a line or MAVLink, example lines, how full the line is, the format in words and a receiver in C++
// Every number comes from the sidecar (GET /v1/bench/state, /v1/bench/live); the page computes nothing. A test with a real port asks each time for the word that nothing is connected that can fire.
import { h, icon, debounce } from "../dom.js";
import { onUnits, num } from "../format.js";
import { pageFrame, setLastAction, doUndo, renderTopbar } from "../shell.js";
import { card } from "../components/card.js";
import { combobox, segmented } from "../components/inputs.js";
import { emptyState, progress } from "../components/feedback.js";
import { stateBadge, verifyBadge } from "../components/badge.js";
import { openCredibility } from "../components/credibility.js";
import { banner, tabError, toast, toastError } from "../components/toast.js";
import { api } from "../api.js";
import * as jobs from "../jobs.js";
import { refresh, onProject } from "../project.js";
import { check, plainField, select, sensorsDialog } from "./flight_extras.js";
import { clone, errText, figureFrame } from "./sheet.js";
import { put } from "./optimize_common.js";
import { benchTimeline, loadBar, logView, ms, seconds, signed, strip, textField, verdictPill, whole } from "./bench_parts.js";

const SENSOR = { accelerometer: "Accelerometer", gyroscope: "Gyroscope", barometer: "Barometer", gnss: "GNSS" };
const PLAYER = { practice: "Finds launch, apogee and the parachute heights from the readings it is sent, as a real one does, and prints them.", perfect: "Answers every rule below at the planned moment, in the way the rule asks for. Shows what a test looks like when all goes well.",
  wire: "Sends every line straight back, as a wire from TX to RX does. Tests the way there and back; no event comes." };
const UNIT = { "m/s2": "m/s²", "rad/s": "rad/s", "deg/s": "°/s", deg: "°", "1e-7 deg": "10⁻⁷ °", us: "µs", 1: "no unit" };
const unitText = (u) => UNIT[u] || u;
const WAYS = [["text", "A line of text"], ["pin", "An input pin of the port"], ["actuator", "A MAVLink output"]];
const cap = (t) => `${t.charAt(0).toUpperCase()}${t.slice(1)}`;

export function benchPage(id, p) {
  const TABS = p.tabs;
  const S = { st: null, tab: TABS[0], error: null, running: false, jobId: null, live: null, track: [], next: 0, poll: null, ports: null, port: "", typed: false, word: false, view: null, last: null, name: "" };
  const left = Object.fromEntries(TABS.map((t, i) => [t, h("div.inputs-stack", { dataset: { tab: t }, hidden: i !== 0 })]));
  const sheets = Object.fromEntries(TABS.map((t, i) => [t, h("div.sheet", { dataset: { tab: t }, hidden: i !== 0 })]));
  const frame = pageFrame(id, { tabs: TABS, inputs: h("div", Object.values(left)), results: h("div.sheet-stack", Object.values(sheets)), onTab: (i, t) => show(t) });
  const badges = h("div.state-badges");
  frame.badgeRow.prepend(badges);

  const inputs = () => S.st.inputs;
  /** The settings with this change; throws what the sidecar says, for the field that was typed in. */
  async function store(change, what) {
    S.st = await api.post("/v1/bench/inputs", { inputs: { ...clone(inputs()), rules: S.st.own_rules ? clone(inputs().rules) : null, ...change } });
    await refresh();
    setLastAction(what);
    render();
  }
  const tryStore = (change, what) => store(change, what).catch((e) => { toastError(`${what}: not changed`, e); render(); });
  const setText = (change, what) => store({ text: { ...clone(inputs().text), ...change } }, what);
  const setSerial = (change, what) => store({ serial: { ...clone(inputs().serial), ...change } }, what);
  const soft = (f) => (change, what) => f(change, what).catch((e) => { toastError(`${what}: not changed`, e); render(); });

  async function load() {
    try {
      S.st = await api.get("/v1/bench/state"); S.error = null;
      if (S.st.last && !(S.last && S.last.id === S.st.last.id)) S.last = await api.get("/v1/bench/last");
      if (!S.st.last) S.last = null;
      if (S.view && !S.st.tests.some((t) => t.id === S.view)) S.view = null;
      if (inputs().connection === "port" && !S.ports) await loadPorts();
    } catch (e) { S.error = errText(e); }
    if (S.st && S.st.job && !S.running) follow(S.st.job.job_id);             // a test that was started before this page was opened
    render();
  }
  async function loadPorts(quiet = true) {
    try {
      S.ports = await api.get("/v1/bench/ports");
      const names = S.ports.ports.map((q) => q.name);
      if (!S.port) S.port = names.includes(S.ports.last) ? S.ports.last : names[0] || "";
      if (!quiet) toast("info", names.length ? `${names.length} port${names.length === 1 ? "" : "s"} found` : "No serial port found");
    } catch (e) { S.ports = { ports: [], last: null, error: errText(e) }; }
  }

  // ------------------------------------------------------------------ running a test
  const cancel = () => (S.running && S.jobId ? api.del(`/v1/jobs/${S.jobId}`).catch(() => {}) : null);
  function follow(jobId) {
    Object.assign(S, { running: true, jobId, live: null, next: 0, view: null, track: [] });
    log.clear("Waiting for the first line.");
    const tick = async () => {
      let v;
      try { v = await api.get(`/v1/bench/live?since=${S.next}`); } catch (_) { return; }
      if (!S.running || S.jobId !== jobId) return;
      if (v.job_id !== jobId || v.state === "finished") { finish(jobId); return; }
      S.next = v.next; S.live = v;
      log.add(v.log);
      renderLive();
    };
    clearInterval(S.poll);
    S.poll = setInterval(tick, 200);
    tick();
    render();
  }
  let ended = Promise.resolve();
  function finish(jobId) {
    if (S.jobId !== jobId || !S.running) return;
    clearInterval(S.poll);
    S.running = false; S.live = null; S.track = []; bar = null;
    ended = (async () => {
      const j = await api.get(`/v1/jobs/${jobId}`).catch(() => null);
      await load();
      await refresh().catch(() => {});                                      // the top bar's button is free again
      setLastAction(`Flight computer test: ${j && j.state === "done" ? "finished" : j ? j.state : "ended"}`);
      if (j && j.state === "failed") { S.failed = j.error; toast("error", "The test did not run", j.error || {}); renderTest(); }
    })();
  }
  async function run() {
    if (S.running) { toast("info", "A test is running", { message: "Wait for it, or cancel it" }); return null; }
    S.failed = null;
    const real = inputs().connection === "port";
    try {
      const j = await jobs.start("bench.run", real ? { port: S.port, word: S.word } : {}, "/v1/bench/run");
      S.word = false;                                                        // the word holds for one test
      follow(j.id);
      return j;
    } catch (e) { toastError("The test did not start", e); return null; }
  }
  /** Why no test can start now, in words; null when it can. */
  function hindrance() {
    const st = S.st;
    if (!st) return "The project is not read yet";
    if (st.why) return `${st.why.message}: ${st.why.fix}`;
    if (st.preview.why) return cap(st.preview.why.message);
    if (st.preview.load && st.preview.load.full) return "The stream is more than the line can carry: see the Format tab";
    if (inputs().connection === "port" && !S.port) return "Choose the port first";
    if (inputs().connection === "port" && !S.word) return "Tick first that nothing is connected that can fire";
    return null;
  }

  async function act(route, body, what) {
    try { S.st = await api.post(route, body); await refresh(); setLastAction(what); render(); return true; } catch (e) { toastError(`${what}: not done`, e); return false; }
  }
  async function saveFile(route, body, title) {
    try {
      const f = await api.post(route, body);
      const r = await api.post("/v1/export/save", { filename: f.filename, text: f.text });
      toast("success", title, { message: r.path });
      setLastAction(`Saved ${f.filename}`);
      return r.path;
    } catch (e) { toastError("The file was not saved", e); return null; }
  }

  // ------------------------------------------------------------------ UX-HB1: the left column of the Test tab
  const H = Object.fromEntries(["connect", "send", "back"].map((k) => [k, h("div", { id: `hb-${k}` })]));
  const startRow = h("div.btn-row"), startNote = h("p.small.muted", { id: "hb-start-note", "aria-live": "polite" });
  left.Test.append(card({ title: "Connection", id: "hb-connect-card", collapsible: false, body: [H.connect, startRow, startNote] }), card({ title: "What is sent", id: "hb-send-card", body: [H.send] }), card({ title: "What must come back", id: "hb-back-card", body: [H.back] }));

  /** T32a: the board's own flight, for both kinds of connection. */
  function fliesRow() {
    const on = !!inputs().board_flies, deaf = S.st.unheard || [];
    return h("div", check("The board flies the rocket", "hb-board-flies", on, (v) => tryStore({ board_flies: v }, "The board flies the rocket")),
      h("p.small.muted", { id: "hb-board-flies-note" }, on ? "A parachute opens only when the flight computer says so, and the readings that it gets follow from that. When it says nothing, the rocket comes down without a parachute."
        : "Off: the flight goes as planned, whatever the flight computer says."),
      on && deaf.length ? h("p.small.warn-text", { id: "hb-unheard" }, `No rule listens for ${deaf.join(" and ")}: it cannot open in this test.`) : null);
  }

  function renderStart() {
    const bad = hindrance();
    put(startRow, h("button.btn.primary", { type: "button", id: "hb-run", disabled: S.running || !!bad, title: bad || null, onclick: run }, icon("play"), "Start the test"));
    const end = S.st.end_s, pad = inputs().pad_s;
    startNote.textContent = S.running ? "A test is running." : bad ? `${bad}.` : end === null ? "" : inputs().board_flies ? `Runs in real time until every parachute is open${inputs().stop === "landing" ? " and the rocket has landed" : ""}, or down to the ground.` : `Runs in real time: about ${Math.round(end + pad + 1 + (inputs().connection === "port" ? inputs().settle_s : 0))} seconds.`;
  }

  function renderConnect() {
    const s = inputs(), real = s.connection === "port";
    const seg = segmented({ label: "Connection", small: true, value: s.connection, options: [["loop", "Loop-back"], ["port", "Serial or USB port"]], onChange: async (v) => { if (v === "port") await loadPorts(); S.word = false; tryStore({ connection: v }, v === "port" ? "Connection: serial port" : "Connection: loop-back"); } });
    seg.id = "hb-connection";
    if (!real) {
      put(H.connect, seg, h("p.small.muted", "Without hardware: a flight computer made of software sits at the other end of the line."),
        select("Who answers", "hb-player", s.player, S.st.choices.players.map((q) => [q.id, q.label]), (v) => tryStore({ player: v }, "Who answers")), h("p.small", { id: "hb-player-note" }, `${PLAYER[s.player]}`), fliesRow());
      return;
    }
    const list = (S.ports && S.ports.ports) || [], other = S.typed || (S.port && !list.some((q) => q.name === S.port));
    const words = (q) => `${q.name}${q.description && q.description !== q.name && q.description !== "n/a" ? `: ${q.description.replace(` (${q.name})`, "")}` : ""}`;
    const pick = select("Port", "hb-port", other ? "" : S.port, [...list.map((q) => [q.name, words(q)]), ["", "Type its name…"]], (v) => { S.typed = v === ""; if (v) S.port = v; S.word = false; render(); });
    const word = h("label.check.hb-word", h("input", { type: "checkbox", id: "hb-word", checked: S.word, onchange: (e) => { S.word = e.target.checked; renderStart(); refresh().catch(() => {}); } }), h("span", h("strong", "Nothing is connected that can fire: "), "no igniter, no e-match, no charge. The flight computer switches its outputs in this test as in flight."));
    put(H.connect, seg, pick, other || !list.length ? textField({ label: "Name of the port", id: "hb-port-name", value: S.port, placeholder: "COM5", max: 64, note: "Windows: COM5, for example. The device manager lists them.", commit: (v) => { S.port = v.trim(); S.word = false; renderStart(); } }) : null,
      list.length ? null : h("p.small.warn-text", { id: "hb-no-port" }, S.ports && S.ports.error ? cap(S.ports.error) : "No serial port found. Plug the board in, then look again. Some boards need a driver of their maker first."),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "hb-ports-again", onclick: async () => { await loadPorts(false); render(); } }, icon("search"), "Look again")),
      select("Baud rate", "hb-baud", s.serial.baud, [...new Set([...S.st.choices.baud, s.serial.baud])].sort((a, b) => a - b).map((b) => [b, whole(b)]), (v) => soft(setSerial)({ baud: Number(v) }, "Baud rate")),
      h("details.hb-more", { open: S.more || null, ontoggle: (e) => { S.more = e.target.open; } }, h("summary", "More settings of the port"),
        check("The board has a USB port of its own (the baud rate means nothing there)", "hb-own-usb", s.serial.own_usb, (v) => soft(setSerial)({ own_usb: v }, "USB port of its own")),
        check("Restart the board on opening (DTR and RTS on)", "hb-reset", s.serial.reset, (v) => soft(setSerial)({ reset: v }, "Restart on opening")),
        select("Parity", "hb-parity", s.serial.parity, [["none", "None"], ["even", "Even"], ["odd", "Odd"]], (v) => soft(setSerial)({ parity: v }, "Parity")),
        select("Stop bits", "hb-stop-bits", s.serial.stop_bits, [[1, "1"], [2, "2"]], (v) => soft(setSerial)({ stop_bits: Number(v) }, "Stop bits")),
        plainField({ label: "Pause after opening", id: "hb-settle", value: s.settle_s, min: 0, max: 60, unit: "s", onCommit: (v) => tryStore({ settle_s: v }, "Pause after opening") })),
      fliesRow(), word);
  }

  async function openSensors() {
    try {
      const [x, m] = await Promise.all([api.get("/v1/flight/extras"), api.get("/v1/project/module/flight")]);
      sensorsDialog({ title: "Sensors of the stream", text: "How often each sensor is read, and how good it is. The test flies the solved flight again with them; the flight itself stays as it is. The Flight page exports with the same sensors.", action: "Use these", defaults: x.defaults.avionics,
        inputs: m.inputs || {}, onGo: async (given, changed) => { if (!changed) return; try { await api.post("/v1/project/inputs", { module: "flight", set: { avionics: given } }); await refresh(); await load(); setLastAction("Sensors of the stream changed"); } catch (e) { toastError("The sensors were not changed", e); } } });
    } catch (e) { toastError("The sensors could not be read", e); }
  }

  function renderSend() {
    const s = inputs(), on = S.st.preview.sensors.filter((q) => q.on), noSite = S.st.preview.sensors.some((q) => q.no_site);
    put(H.send, h("p.small", { id: "hb-sensors" }, on.length ? on.map((q) => `${SENSOR[q.id]} ${q.rate_hz} times`).join(", ") + " in a second." : "No sensor is switched on.", noSite ? " No GNSS: the launch site has no position." : ""),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "hb-sensors-open", onclick: openSensors }, icon("activity"), "Sensors…")),
      plainField({ label: "On the pad before ignition", id: "hb-pad", value: s.pad_s, min: 0, max: 300, unit: "s", onCommit: (v) => tryStore({ pad_s: v }, "Time on the pad") }),
      select("Stop", "hb-stop", s.stop, [["after_last", "After the last event to come"], ["landing", "At the landing"]], (v) => tryStore({ stop: v }, "Stop")),
      s.stop === "after_last" ? plainField({ label: "After the last event", id: "hb-stop-after", value: s.stop_after_s, min: 0, max: 600, unit: "s", onCommit: (v) => tryStore({ stop_after_s: v }, "Time after the last event") }) : null,
      textField({ label: "Start when this text comes", id: "hb-wait-for", value: s.wait_for, max: 80, note: "Empty: starts at once.", placeholder: "READY", commit: (v) => store({ wait_for: v.trim() }, "Text to wait for") }),
      s.wait_for ? plainField({ label: "Wait for it", id: "hb-wait-s", value: s.wait_s, min: 1, max: 600, unit: "s", onCommit: (v) => tryStore({ wait_s: v }, "Time to wait") }) : null,
      textField({ label: "Line sent first", id: "hb-send-first", value: s.send_first, max: 200, note: "A command that puts the board in its simulation mode, if it has one. Empty: none.", commit: (v) => store({ send_first: v }, "Line sent first") }));
  }

  // ------------------------------------------------------------------ the rules: what must come back
  const eventName = (key) => { const e = S.st.planned.find((q) => q.key === key); return e ? e.label : key; };
  const setRules = (rules, what) => store({ rules }, what);
  function renderRules() {
    const rules = clone(inputs().rules), st = S.st;
    const change = (i, part, what) => { const q = clone(inputs().rules); Object.assign(q[i], part); return setRules(q, what); };
    const soon = (i, part, what) => change(i, part, what).catch((e) => { toastError(`${what}: not changed`, e); render(); });
    const rows = rules.map((r, i) => {
      const gone = r.event !== "none" && !st.planned.some((e) => e.key === r.event), name = r.event === "none" ? "Must not come" : eventName(r.event);
      const events = [...st.planned.map((e) => [e.key, `${e.label}, ${e.t_s.toFixed(2)} s`]), ...(gone ? [[r.event, `${r.event} (not in this flight)`]] : []), ["none", "Must not come at all"]];
      const field = (el) => { el.classList.add("hb-half"); return el; }, wide = (el) => h("div.hb-wide", el);
      return h("fieldset.hb-rule", { dataset: { rule: r.id, on: r.on ? "1" : "0", way: r.way } }, h("legend.sr-only", `Rule ${i + 1}: ${name}`),
        h("div.hb-rule-head", h("input", { type: "checkbox", id: `hb-rule-${i}-on`, checked: r.on, "aria-label": `Look for ${name}`, onchange: (e) => soon(i, { on: e.target.checked }, `Rule ${i + 1}`) }), h("strong", name), gone ? h("span.small.warn-text", "not in this flight") : null,
          h("button.icon-btn", { type: "button", "aria-label": `Remove rule ${i + 1}: ${name}`, dataset: { act: "remove" }, onclick: () => setRules(clone(inputs().rules).filter((_, k) => k !== i), `Rule ${i + 1} removed`).catch((e) => toastError("Not removed", e)) }, icon("trash"))),
        h("div.hb-rule-grid", wide(select("Event", `hb-rule-${i}-event`, r.event, events, (v) => soon(i, { event: v }, `Event of rule ${i + 1}`))), wide(select("Comes back as", `hb-rule-${i}-way`, r.way, WAYS.filter(([w]) => w === r.way || (w !== "actuator" || inputs().format === "mavlink")), (v) => soon(i, { way: v }, `Way back of rule ${i + 1}`))),
          r.way === "text" ? h("div.hb-wide", textField({ label: "The line contains", id: `hb-rule-${i}-text`, value: r.text, max: 80, note: r.text.includes("{t") ? "The time written in the line counts." : "", commit: (v) => change(i, { text: v }, `Text of rule ${i + 1}`) })) : null,
          r.way === "pin" ? [field(select("Pin", `hb-rule-${i}-pin`, r.pin, st.choices.pins.map((q) => [q.id, q.label]), (v) => soon(i, { pin: v }, `Pin of rule ${i + 1}`))), field(select("It", `hb-rule-${i}-edge`, r.edge, [["on", "goes on"], ["off", "goes off"]], (v) => soon(i, { edge: v }, `Pin of rule ${i + 1}`)))] : null,
          r.way === "actuator" ? [field(plainField({ label: "Output", id: `hb-rule-${i}-channel`, value: r.channel, min: 1, max: 16, onCommit: (v) => soon(i, { channel: Math.round(v) }, `Output of rule ${i + 1}`) })), field(plainField({ label: "Rises above", id: `hb-rule-${i}-above`, value: r.above, min: -1000000, max: 1000000, onCommit: (v) => soon(i, { above: v }, `Threshold of rule ${i + 1}`) }))] : null,
          r.event === "none" ? null : [field(plainField({ label: "Early by at most", id: `hb-rule-${i}-early`, value: r.early_s, min: 0, max: 600, unit: "s", onCommit: (v) => soon(i, { early_s: v }, `Allowed time of rule ${i + 1}`) })), field(plainField({ label: "Late by at most", id: `hb-rule-${i}-late`, value: r.late_s, min: 0, max: 600, unit: "s", onCommit: (v) => soon(i, { late_s: v }, `Allowed time of rule ${i + 1}`) }))]));
    });
    const add = () => {
      const q = clone(inputs().rules), used = new Set(q.map((r) => r.event)), e = st.planned.find((x) => ["apogee", "deployment"].includes(x.kind) && !used.has(x.key)) || st.planned.find((x) => !used.has(x.key));
      let n = q.length + 1; while (q.some((r) => r.id === `rule${n}`)) n += 1;
      setRules([...q, { id: `rule${n}`, event: e ? e.key : "none", text: e ? `EVENT ${e.key.replace(":", "").replace(/_/g, " ").toUpperCase()}` : "ERROR" }], "Rule added").catch((x) => toastError("No rule added", x));
    };
    put(H.back, h("p.small.muted", "One rule for each event that the flight computer must report. ", h("span.mono", "{t_ms}"), " or ", h("span.mono", "{t_s}"), " in a text stands for the time that the computer writes, counted from the first line."), rows, rows.length ? null : h("p.small.muted", "No rule: the lines are only listened to."),
      h("div.btn-row", h("button.btn.small", { type: "button", id: "hb-rule-add", disabled: rules.length >= 30, onclick: add }, icon("plus"), "Add a rule"), st.own_rules ? h("button.btn.small", { type: "button", id: "hb-rules-first", onclick: () => setRules(null, "The first rules again").catch((e) => toastError("Not changed", e)) }, icon("rotate-ccw"), "The app's own rules") : null));
  }

  // ------------------------------------------------------------------ UX-HB3 and UX-HB4: the sheet of the Test tab
  const line = benchTimeline("hb-timeline"), log = logView("hb-log");
  const timeFig = figureFrame("Planned and what came back"), tableFig = figureFrame("Every event"), logFig = figureFrame("Lines from the flight computer"), keptFig = figureFrame("Tests kept in the project");
  timeFig.body.append(line); logFig.body.append(log);
  const R = { empty: h("div", { id: "hb-empty" }), state: h("div.hb-state", { id: "hb-state", "aria-live": "polite" }), acts: h("div", { id: "hb-acts" }), counts: h("div", { id: "hb-counts" }),
    note: h("p.small.muted", { id: "hb-open-loop" }) };
  const MODEL = " The sensor readings are the app's model with the noise that you set, not those of the real part.";
  const flownFig = figureFrame("What became of the flight");
  sheets.Test.append(R.empty, R.state, timeFig.el, tableFig.el, flownFig.el, R.acts, h("div.hb-pair", logFig.el, R.counts), keptFig.el, R.note);
  let bar = null, drawn = null;

  const shownTest = () => (S.view ? S.st.tests.find((t) => t.id === S.view) : S.last);
  function draw(rows, more) {
    const st = S.st, fresh = drawn !== st.curve;
    drawn = st.curve;
    line.set({ ...(fresh ? { curve: st.curve } : {}), planned: st.planned, rows, ...more }).catch(() => {});
  }
  function table(rows, live) {
    if (!rows.length) { put(tableFig.body, h("p.muted", "No rule is on: add one on the left to have events compared.")); return; }
    const how = (r) => (r.way === "text" ? (r.by ? `“${r.by}”` : "a line of text") : r.by || (r.way === "pin" ? "a pin" : "a MAVLink output"));
    put(tableFig.body, h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Every event" }, h("table.lq-table.hb-events", { id: "hb-events", "aria-label": "Every event" },
      h("thead", h("tr", ["Event", "Planned", "Came back", "Difference", "Allowed and found", "Height then", "Verdict"].map((t, i) => h(i > 0 && i < 4 ? "th.right" : "th", { scope: "col" }, t)))),
      h("tbody", rows.map((r) => h("tr", { dataset: { rule: r.rule, verdict: r.verdict, off: r.off_s === null ? "" : String(r.off_s), landed: r.landed_s === null ? "" : String(r.landed_s) } }, h("th", { scope: "row" }, r.label, h("span.small.muted.hb-by", how(r), r.own_time ? "; the time in the line counts" : "", r.repeats ? `; again ${r.repeats} time${r.repeats === 1 ? "" : "s"}` : "")),
        h("td.right.mono", seconds(r.planned_s)), h("td.right.mono", seconds(r.landed_s, 3)), h("td.right.mono", signed(r.off_s, 3)), h("td", strip(r)),
        h("td", Number.isFinite(r.landed_height_m) ? num(r.landed_height_m, "altitude") : h("span.mono", "—")), h("td", verdictPill(r.verdict, live))))))));
  }

  /** T32a: the landing that the board's decisions led to, beside the planned one, and what each parachute did. */
  function flownPanel(t) {
    const f = t && t.flown;
    flownFig.el.hidden = !f;
    if (!f) return;
    const a = f.planned_landing, b = f.landing, n = (v, kind) => (Number.isFinite(v) ? num(v, kind) : h("span.mono", "—"));
    const HOW = { on_pad: "fired on the pad: its charge was gone before the flight", too_late: "fired too late: the rocket was on the ground first", burning: "fired while the motor burned: opened at its burnout here, and a real one would tear" };
    put(flownFig.body, f.ballistic ? banner("error", h("span", "No parachute opened. The rocket came down ballistic and hit the ground at ", n(b.speed_m_s, "speed"), ".")) : f.never.length ? banner("warning", `Did not open: ${f.never.join(", ")}.`) : null,
      h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Landing" }, h("table.lq-table", { id: "hb-flown", "aria-label": "Landing", dataset: { ballistic: f.ballistic ? "1" : "0", time: String(b.t_s), speed: String(b.speed_m_s), distance: String(b.distance_m) } },
        h("thead", h("tr", ["Landing", "With this flight computer", "As planned"].map((x, i) => h(i ? "th.right" : "th", { scope: "col" }, x)))),
        h("tbody", [["Time", h("span.mono", seconds(b.t_s, 1)), h("span.mono", seconds(a.t_s, 1))], ["Speed", n(b.speed_m_s, "speed"), n(a.speed_m_s, "speed")], ["Distance from the pad", n(b.distance_m, "altitude"), n(a.distance_m, "altitude")]]
          .map(([x, y, z]) => h("tr", h("th", { scope: "row" }, x), h("td.right", y), h("td.right", z)))))),
      f.opened.length ? h("ul.small", { id: "hb-opened" }, f.opened.map((o) => h("li", { dataset: { event: o.event, what: o.what, open: String(o.open_s) } }, `${o.name}: signal at ${seconds(o.signal_s)}`, o.open_s === null ? "" : [`, open at ${seconds(o.open_s)} in `, n(o.height_m, "altitude"), " at ", n(o.speed_m_s, "speed")], HOW[o.what] ? h("span.warn-text", `; ${HOW[o.what]}`) : ""))) : null,
      t.state === "cancelled" ? h("p.small.muted", "The test was cancelled: this is the flight as if the computer had done nothing more.") : null);
  }

  function renderLive() {
    if (!S.running) return;
    const v = S.live || { state: "starting", events: [] };
    if (!bar || !bar.isConnected) { bar = progress({ label: "Flight computer test", onCancel: cancel }); bar.id = "hb-progress"; put(R.state, bar); }
    const j = jobs.all().find((x) => x.id === S.jobId);
    const words = v.sent ? `${v.state === "sending" ? `${v.t_s < 0 ? "on the pad" : "in flight"}, ${seconds(v.t_s, 1)}` : v.state} · ${whole(v.sent)} of ${whole(v.of)} lines sent · ${v.echo ? `${whole(v.echo)} came back` : `${whole(v.back)} line${v.back === 1 ? "" : "s"} back`}` : v.state;
    bar.update({ fraction: v.sent ? v.sent / v.of : (j && j.fraction) || 0, etaS: v.sent && v.state === "sending" ? Math.max(0, S.st.end_s - v.t_s) : null, message: cap(words) });
    if (v.flown && Number.isFinite(v.t_s)) S.track.push([v.t_s, v.flown.height_m]);
    draw(v.events || [], { ...(v.flown ? { flown: S.track } : {}), from: -inputs().pad_s, end: Math.max(S.st.end_s, v.flown && Number.isFinite(v.t_s) ? v.t_s : 0), now: Number.isFinite(v.t_s) ? v.t_s : -inputs().pad_s });
    const key = JSON.stringify((v.events || []).map((r) => [r.rule, r.verdict, r.landed_s, r.repeats]));
    if (key !== S.tableKey) { S.tableKey = key; table(v.events || [], true); }
  }

  function counts(t) {
    const q = t.timing || {}, rows = [["Lines sent", `${whole(t.lines)}${t.lines < t.lines_of_the_trace ? ` of ${whole(t.lines_of_the_trace)}` : ""}`], ["Readings", ["accelerometer", "gyroscope", "barometer", "gnss"].filter((k) => (t.samples || {})[k]).map((k) => `${SENSOR[k]} ${whole(t.samples[k])}`).join(", ")],
      ["Came back", t.echo ? `${whole(t.echo.lines)} of its own lines, after ${ms(t.echo.delay_50_ms)}` : t.back ? `${whole(t.back.log_total)} line${t.back.log_total === 1 ? "" : "s"}` : "—"], ["One line is due every", ms(q.period_ms)], ["Half of them left within", ms(q.late_50_ms)], ["99.9 % left within", ms(q.late_999_ms)], ["The latest one", ms(q.late_max_ms)]];
    const fig = figureFrame("How well the pace was kept");
    put(fig.body, h("dl.inspector-dl.fact-list", { id: "hb-timing", dataset: { lines: String(t.lines), kept: String(q.kept) } }, rows.flatMap(([a, b]) => [h("dt", a), h("dd.mono", b)])),
      q.kept === false ? h("p.small.warn-text", "This computer was too busy: some lines left more than one sample late. Close other programs and run it again.") : null);
    put(R.counts, fig.el);
  }

  function verdictBanner(t) {
    const s = t.summary, late = t.events.filter((r) => ["early", "late"].includes(r.verdict)), none = t.events.filter((r) => r.verdict === "missing"), extra = t.events.filter((r) => r.verdict === "unexpected"), names = (q) => q.map((r) => r.label).join(", ");
    if (t.state === "cancelled") return banner("info", `Cancelled at ${seconds(t.until_s, 1)}. What had come back until then is shown.`);
    if (t.echo && t.player === "wire") return banner(t.echo.lines === t.lines ? "success" : "warning", `${whole(t.echo.lines)} of ${whole(t.lines)} lines came back from the wire, half of them within ${ms(t.echo.delay_50_ms)}. A wire reports no event.`);
    if (!s.rules) return banner("info", "The stream was sent; no rule was on.");
    if (s.all_as_planned) return banner("success", `As planned: all ${s.rules} event${s.rules === 1 ? "" : "s"} came inside the time allowed.`);
    if (t.back && t.back.log_total === 0 && !t.echo) return banner("error", `Nothing came back. ${t.connection === "port" ? "Look at the baud rate, at TX and RX, and whether the board prints on this port." : "The computer at the other end was silent."}`);
    return banner("warning", [none.length ? `Did not come: ${names(none)}. ` : "", late.length ? `Outside the time allowed: ${names(late)}. ` : "", extra.length ? `Came, though it must not: ${extra.map((r) => `“${r.by}”`).join(", ")}. ` : "", t.echo ? "The stream's own lines came back: TX and RX are joined, or the board echoes. " : "", `${s.as_planned} of ${s.rules} as planned.`].join("").trim());
  }

  function renderTest() {
    const st = S.st, t = shownTest(), busy = S.running;
    R.note.textContent = (t && !busy ? t.flown : inputs().board_flies) ? `The climb was worked out before the test. From the first parachute on, the flight is what the flight computer made of it: a point under the open parachute in the flight's wind and air.${MODEL}`
      : `The flight was worked out before the test, so nothing that the computer does changes it: a parachute that it fires late does not make this rocket fall longer. The test shows when the computer decides, not what would follow.${MODEL}`;
    flownPanel(busy ? null : t);
    put(R.empty, st.why && !t && !busy ? emptyState({ iconName: "cpu", text: h("span", h("strong", st.why.message), `: ${st.why.why}. To go on: ${st.why.fix}.`), action: "Open the Flight page", onAction: () => { location.hash = "#/flight"; } }) : null);
    timeFig.el.hidden = !st.planned.length && !t;
    for (const el of [tableFig.el, logFig.el, R.counts]) el.hidden = !(t || busy);
    logFig.el.parentElement.hidden = !(t || busy);
    if (busy) { put(R.acts); R.counts.hidden = true; S.tableKey = null; renderLive(); renderKept(); return; }
    bar = null;
    if (!t) {
      put(R.state, S.failed ? banner("error", `${cap(S.failed.message || "the test did not run")}${S.failed.why ? ` (${S.failed.why})` : ""}. ${cap(S.failed.fix || "")}`) : st.why ? null : banner("info", "No test yet. Start one with the loop-back: it needs no hardware and shows what the page does."));
      put(R.acts); draw([], { flown: [], from: -inputs().pad_s, end: st.end_s === null ? 1 : st.end_s, now: null }); renderKept(); return;
    }
    const kept = st.tests.some((q) => q.id === t.id), old = t.outdated !== undefined ? t.outdated : st.last && st.last.outdated;
    put(R.state, S.failed && !S.view ? banner("error", `${cap(S.failed.message || "the test did not run")}. ${cap(S.failed.fix || "")} Below is the test before it.`) : null, S.view ? banner("info", `This is the kept test “${t.name}”.`, { action: S.last ? "Back to the last test" : "Close", onAction: () => { S.view = null; renderTest(); } }) : null,
      old ? banner("warning", "Outdated: the flight has changed since this test, so the planned times below are not those of the present flight.", st.why || hindrance() ? {} : { action: "Test again", onAction: run }) : null, verdictBanner(t));
    draw(t.events, { flown: (t.flown && t.flown.curve) || [], from: t.from_s, end: t.until_s === null ? st.end_s || 1 : Math.max(t.until_s, t.flown && t.flown.curve.length ? t.flown.landing.t_s : 0, ...t.events.map((r) => r.landed_s || 0)), now: null, ...(old && t.planned ? { planned: t.planned } : {}) });
    table(t.events, false);
    counts(t);
    if (t.log) { if (S.logOf !== t.id) { S.logOf = t.id; log.clear("Nothing came back."); log.add(t.log); } } else { S.logOf = null; log.clear("The lines are kept only for the last test."); }
    put(R.acts, h("div.btn-row", kept ? null : [h("input.text-field.hb-name", { type: "text", id: "hb-keep-name", "aria-label": "Name of the test", placeholder: `Test ${st.tests.length + 1}`, maxlength: "80", value: S.name, oninput: (e) => { S.name = e.target.value; } }),
      h("button.btn", { type: "button", id: "hb-keep", onclick: async () => { if (await act("/v1/bench/keep", { name: S.name }, "Test kept in the project")) { S.name = ""; render(); } } }, icon("pin"), "Keep in the project")],
    h("button.btn.small", { type: "button", id: "hb-csv", onclick: () => saveFile("/v1/bench/csv", S.view ? { id: S.view } : {}, "Events saved") }, icon("download"), "Events (CSV)"), S.view ? null : h("button.btn.small", { type: "button", id: "hb-log-save", onclick: () => saveFile("/v1/bench/log", {}, "Lines saved") }, icon("download"), "Lines (text)")));
    renderKept();
  }

  function renderKept() {
    const tests = S.st.tests;
    keptFig.el.hidden = !tests.length;
    if (!tests.length) return;
    const worst = (t) => { const v = t.events.map((r) => r.off_s).filter(Number.isFinite); return v.length ? v.reduce((a, b) => (Math.abs(b) > Math.abs(a) ? b : a)) : null; };
    put(keptFig.body, h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Tests kept in the project" }, h("table.lq-table", { id: "hb-kept", "aria-label": "Tests kept in the project" }, h("thead", h("tr", ["Test", "When", "With", "As planned", "Largest difference", ""].map((t, i) => h(i === 3 || i === 4 ? "th.right" : "th", { scope: "col" }, t || h("span.sr-only", "Actions"))))),
      h("tbody", tests.map((t) => h("tr", { dataset: { test: t.id, outdated: t.outdated ? "1" : "0" } }, h("th", { scope: "row" }, t.name, t.outdated ? h("span.small.warn-text.hb-by", "of another flight") : null), h("td", new Date(t.time * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" })), h("td", t.connection === "port" ? "Serial or USB port" : (S.st.choices.players.find((q) => q.id === t.player) || {}).label || "Loop-back"),
        h("td.right.mono", `${t.summary.as_planned} of ${t.summary.rules}`), h("td.right.mono", signed(worst(t), 3)),
        h("td.hb-kept-acts", h("button.btn.small", { type: "button", dataset: { act: "show" }, "aria-label": `Show ${t.name}`, onclick: () => { S.view = t.id; renderTest(); } }, "Show"), h("button.icon-btn", { type: "button", dataset: { act: "remove" }, "aria-label": `Remove ${t.name}`, onclick: () => act("/v1/bench/remove", { id: t.id }, "Test removed") }, icon("trash")))))))));
  }

  // ------------------------------------------------------------------ UX-HB2: the Format tab
  const F = { kind: h("div", { id: "hb-format" }), cols: h("div", { id: "hb-columns" }), line: h("div", { id: "hb-line" }) };
  const colsCard = card({ title: "Columns of a line", id: "hb-columns-card", collapsible: false, body: [F.cols] }), lineCard = card({ title: "The line", id: "hb-line-card", collapsible: false, body: [F.line] });
  left.Format.append(card({ title: "Format of the stream", id: "hb-format-card", collapsible: false, body: [F.kind] }), colsCard, lineCard);
  const exFig = figureFrame("Example lines"), docFig = figureFrame("The format in words"), codeFig = figureFrame("Example receiver");
  sheets.Format.append(exFig.el, docFig.el, codeFig.el);
  const columnOf = (key) => S.st.choices.columns.find((c) => c.id === key);

  function renderFormatLeft() {
    const s = inputs(), text = s.format === "text";
    const seg = segmented({ label: "Format", small: true, value: s.format, options: [["text", "Text lines"], ["mavlink", "MAVLink"]], onChange: (v) => tryStore({ format: v }, v === "text" ? "Format: text lines" : "Format: MAVLink") });
    seg.id = "hb-format-kind";
    put(F.kind, seg, h("p.small.muted", text ? "One line for each moment at which a sensor is read. For firmware of your own: choose the columns that it reads." : "HIL_SENSOR and HIL_GPS messages with a HEARTBEAT every second (MAVLink 2, common messages), as the PX4 autopilot documents them for hardware in the loop."),
      text ? null : [plainField({ label: "System number of the sender", id: "hb-system", value: s.mavlink.system, min: 1, max: 255, onCommit: (v) => tryStore({ mavlink: { ...s.mavlink, system: Math.round(v) } }, "System number") }), plainField({ label: "Component number of the sender", id: "hb-component", value: s.mavlink.component, min: 1, max: 255, onCommit: (v) => tryStore({ mavlink: { ...s.mavlink, component: Math.round(v) } }, "Component number") })]);
    colsCard.hidden = lineCard.hidden = !text;
    if (!text) return;
    const cols = s.text.columns, set = (list, what) => soft(setText)({ columns: list }, what), swap = (i, j) => { const q = clone(cols); [q[i], q[j]] = [q[j], q[i]]; set(q, "Order of the columns"); };
    const rows = cols.map((c, i) => {
      const d = columnOf(c.key), name = d.label;
      const digits = h("input.num-field", { type: "text", inputmode: "numeric", id: `hb-col-${i}-digits`, value: String(c.digits), "aria-label": `${name}: digits after the point` });
      digits.addEventListener("change", async () => {
        const v = Number(digits.value), q = clone(cols);
        q[i].digits = v;
        try { if (digits.value.trim() === "" || !Number.isInteger(v)) throw new Error("Enter a whole number from 0 to 9"); await setText({ columns: q }, `${name}: digits`); } catch (e) { digits.setAttribute("aria-invalid", "true"); F.msg.textContent = `${name}: ${(e.info && e.info.message) || e.message}`; }
      });
      const btn = (act2, ic, words, off, f) => h("button.icon-btn", { type: "button", dataset: { act: act2 }, "aria-label": `${words}: ${name}`, disabled: off, onclick: f }, icon(ic));
      return h("li.hb-col", { dataset: { column: c.key, unit: c.unit } }, h("span.hb-col-name", `${i + 1}. ${name}`), h("div.hb-col-row", h("select.text-field", { id: `hb-col-${i}-unit`, "aria-label": `${name}: unit`, onchange: (e) => { const q = clone(cols); q[i] = { key: c.key, unit: e.target.value, digits: d.units.find((u) => u.unit === e.target.value).digits }; set(q, `${name}: unit`); } },
        d.units.map((u) => h("option", { value: u.unit, selected: u.unit === c.unit }, unitText(u.unit)))), digits, btn("up", "arrow-up", "Move up", i === 0, () => swap(i, i - 1)), btn("down", "arrow-down", "Move down", i === cols.length - 1, () => swap(i, i + 1)), btn("remove", "trash", "Remove", cols.length === 1, () => set(clone(cols).filter((_, k) => k !== i), `${name} removed`))));
    });
    F.msg = h("div.field-msg.warn-text", { id: "hb-col-msg", "aria-live": "polite" });
    const all = S.st.choices.columns;
    put(F.cols, h("p.small.muted", "Unit, digits after the point, place in the line."), h("ol.hb-cols", rows), F.msg, combobox({ label: "Add a column", id: "hb-col-add", items: all.map((c) => ({ value: c.id, label: c.label })), placeholder: "Search the columns",
      onChange: (key) => { const d = columnOf(key), free = d.units.find((u) => !cols.some((c) => c.key === key && c.unit === u.unit)); if (!free) { toast("info", "That column is in the line with every unit already"); return; } set([...clone(cols), { key, unit: free.unit, digits: free.digits }], `${d.label} added`); } }),
    h("div.btn-row", h("button.btn.small", { type: "button", id: "hb-cols-first", onclick: () => store({ text: {} }, "The first format again").catch((e) => toastError("Not changed", e)) }, icon("rotate-ccw"), "The app's own format")));
    const t = s.text;
    put(F.line, select("Between the columns", "hb-separator", t.separator, [["comma", "Comma"], ["semicolon", "Semicolon"], ["tab", "Tab"], ["space", "Space"]], (v) => soft(setText)({ separator: v }, "Separator")),
      textField({ label: "Word at the start", id: "hb-prefix", value: t.prefix, max: 16, note: "Empty: none.", commit: (v) => setText({ prefix: v.trim() }, "Word at the start") }),
      select("Check value at the end", "hb-check", t.check, [["none", "None"], ["xor", "XOR of the bytes, as NMEA has it"], ["crc16", "CRC-16 (CCITT-FALSE)"]], (v) => soft(setText)({ check: v }, "Check value")), select("End of the line", "hb-end", t.end, [["lf", "LF"], ["crlf", "CR LF"]], (v) => soft(setText)({ end: v }, "End of the line")),
      select("A sensor with nothing new", "hb-missing", t.missing, [["hold", "Repeats its last reading"], ["empty", "Leaves its cells empty"]], (v) => soft(setText)({ missing: v }, "Sensor with nothing new")),
      select("The board's axis that points to the nose", "hb-nose", t.nose_axis, S.st.choices.axes.map((a) => [a, a.replace("-", "−")]), (v) => soft(setText)({ nose_axis: v }, "Axis to the nose")), check("A first line with the names of the columns", "hb-header", t.header, (v) => soft(setText)({ header: v }, "Line with the names")));
  }

  function formatWords() {
    const s = inputs(), t = s.text;
    if (s.format === "mavlink") {
      const rows = [["HEARTBEAT", "every second", "The sender is a ground station (type 6)"], ["HIL_SENSOR", "with every new reading of the accelerometer, gyroscope or barometer", "Acceleration in m/s² and rates in rad/s: x to the nose, y and z across it, right-handed. Pressure in hPa, pressure altitude in m, temperature in °C of the standard atmosphere. The bits of fields_updated say what is new. No magnetometer: its bits stay off"],
        ["HIL_GPS", "with every new GNSS reading", "Latitude and longitude in 10⁻⁷ degrees, height above sea level in mm, speeds in cm/s. Fix type 3"], ["HIL_ACTUATOR_CONTROLS", "read back", "Outputs 1 to 16: a rule waits until one rises above a value"], ["STATUSTEXT", "read back", "Texts of the autopilot: rules look for their words"]];
      return h("div", h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Messages" }, h("table.lq-table.hb-doc", { id: "hb-doc", "aria-label": "Messages" }, h("thead", h("tr", ["Message", "When", "What it holds"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", rows.map((r) => h("tr", h("th", { scope: "row" }, h("span.mono", r[0])), h("td", r[1]), h("td", r[2])))))),
        h("p.small", "MAVLink 2 without a signature. time_usec counts from the first message. It is the time of the reading, not of the sending."));
    }
    const nose = t.nose_axis.replace("-", "−"), what = { clock: "0 in the first line", time: "0 at ignition", line: "one more in every line", fresh: "1 accelerometer + 2 gyroscope + 4 barometer + 8 GNSS" };
    const ends = { none: "Nothing follows the last column.", xor: "After the last column a * and two hexadecimal digits: the exclusive or of every byte between the $ and the *, without both (NMEA 0183).", crc16: "After the last column a * and four hexadecimal digits: CRC-16/CCITT-FALSE (polynomial 1021, start FFFF) of every byte between the $ and the *, without both." };
    return h("div", h("div.table-scroll", { tabindex: "0", role: "region", "aria-label": "Columns" }, h("table.lq-table.hb-doc", { id: "hb-doc", "aria-label": "Columns" }, h("thead", h("tr", ["Place", "What it is", "Unit", "Digits after the point", "Note"].map((x) => h("th", { scope: "col" }, x)))),
      h("tbody", t.columns.map((c, i) => { const d = columnOf(c.key); return h("tr", { dataset: { column: c.key } }, h("td.mono", String(i + 1 + (t.prefix ? 1 : 0))), h("th", { scope: "row" }, d.label), h("td", unitText(c.unit)), h("td.mono", String(c.digits)), h("td", what[c.key] || (d.sensor === "accelerometer" ? "what the sensor feels: +1 g upwards at rest" : d.sensor === "barometer" && c.key === "pressure" ? "static pressure with the sensor's noise" : SENSOR[d.sensor] || ""))); })))),
    h("ul.small.hb-words", h("li", `${t.prefix ? `Every line starts with ${t.prefix}. ` : ""}Between the columns stands a ${t.separator}; the decimal mark is a point; the line ends with ${t.end === "lf" ? "LF (byte 10)" : "CR LF (bytes 13 and 10)"}.`), h("li", ends[t.check].replace(/between the \$ and the \*, without both/, t.prefix.startsWith("$") ? "between the $ and the *, without both" : "before the *")),
      h("li", t.missing === "hold" ? "A sensor with nothing new repeats its last reading; the column “Which sensors are new” tells them apart." : "A sensor with nothing new leaves its cells empty."), h("li", `The board's axis ${nose} points to the nose; the three axes are right-handed. Rates turn by the right-hand rule.`), h("li", "One line is sent for each moment at which at least one sensor is read, at the time of the reading.")));
  }

  let codeSeq = 0;
  async function renderFormat() {
    renderFormatLeft();
    const s = inputs(), v = S.st.preview;
    put(exFig.body, v.lines.length ? h("pre.hb-pre", { id: "hb-lines", tabindex: "0", "aria-label": "Example lines" }, [v.header, ...v.lines].filter((x) => x !== null).join("\n")) : null, loadBar(v, s.serial), v.lines.length ? h("p.small.muted", "Made-up readings at the rates of the sensors, to show the form.") : null);
    put(docFig.body, formatWords());
    const k = ++codeSeq;
    try {
      const e = await api.get("/v1/bench/example");
      if (k !== codeSeq) return;
      const copy = async () => { try { await navigator.clipboard.writeText(e.text); toast("success", "Receiver copied"); } catch (_) { toast("error", "Not copied", { message: "This window may not write to the clipboard", fix: "Mark the text and press Ctrl+C, or save it" }); } };
      put(codeFig.body, h("p.small", s.format === "text" ? "Reads the lines above on an Arduino or a similar board, in C++. It is a start for firmware of your own: put its readings where your sensor drivers put theirs." : "Reads the messages on a board with the MAVLink C headers of the common messages."),
        h("div.btn-row", h("button.btn.small", { type: "button", id: "hb-copy", onclick: copy }, icon("copy"), "Copy"), h("button.btn.small", { type: "button", id: "hb-code-save", onclick: async () => { try { const r = await api.post("/v1/export/save", { filename: "bench_receiver.ino", text: e.text }); toast("success", "Receiver saved", { message: r.path }); } catch (x) { toastError("Not saved", x); } } }, icon("download"), "Save")),
        h("pre.hb-pre.hb-code", { id: "hb-example", tabindex: "0", "aria-label": "Example receiver in C++" }, e.text));
    } catch (e) { if (k === codeSeq) put(codeFig.body, banner("error", errText(e))); }
  }

  // ------------------------------------------------------------------ the frame
  function renderBadges() {
    const t = S.view ? shownTest() : S.st.last, cred = S.st.credibility;
    put(badges, stateBadge(S.running ? "solving" : !t ? "absent" : t.outdated ? "stale" : "solved"), cred ? verifyBadge(cred.badge, (a) => openCredibility(a, cred)) : null);
  }
  /** Draws a part of the left column again without losing the place of the keyboard. */
  function keepFocus(el, f) {
    const a = document.activeElement, fid = a && el.contains(a) ? a.id : null;
    f();
    if (fid) { const b = document.getElementById(fid); if (b && b !== document.activeElement) b.focus({ preventScroll: true }); }
  }
  function render() {
    for (const t of TABS) tabError(sheets[t], S.st ? null : S.error);
    if (!S.st) return;
    const bad = hindrance();                                                 // the top bar has the same button: it is drawn again when a test can start, or no longer
    if (bad !== S.bad && !frame.el.hidden) { S.bad = bad; renderTopbar(); }
    renderBadges();
    if (S.tab === "Test") { keepFocus(left.Test, () => { renderConnect(); renderSend(); renderRules(); renderStart(); }); renderTest(); } else keepFocus(left.Format, renderFormat);
  }
  function show(t) {
    S.tab = t;
    for (const k of TABS) { sheets[k].hidden = k !== t; left[k].hidden = k !== t; }
    render();
  }

  load();
  const reloadSoon = debounce(() => { if (!frame.el.hidden && !S.running) load(); }, 200);
  onProject(() => reloadSoon());
  onUnits(() => { drawn = null; if (S.st && !frame.el.hidden) render(); });
  const pg = { el: frame.el, frame, tab: TABS[0], state: S, reload: load, run, cancel, timeline: line, ended: () => ended, undo: async () => { await doUndo(); await load(); },
    onVisible: (on) => { if (on && !S.running) load(); },
    get primary() { const bad = S.running ? "A test is running" : hindrance(); return bad ? { text: "Start test", disabled: true, reason: bad } : { text: "Start test", run }; } };
  window.__bench = pg;                   // e2e hook (tools/t30a/e2e_T30a.cjs); same origin only
  return pg;
}
