// The Record panel (UX-F5, RPT-03), the same one for the launch replay, the burnback and the flow: what is filmed, wide or tall, how large, how long, and the progress with a Cancel button. It stands under
// the picture and does not cover it.
import { h, icon, uid, debounce } from "../dom.js";
import { segmented } from "../components/inputs.js";
import { progress } from "../components/feedback.js";
import { banner, toast } from "../components/toast.js";
import { FORMATS, SIZES, framesOf, probe, record } from "./record.js";

const SECONDS_MAX = 300;

/**
 * o: {id, button (opens the panel), source() -> {what, name, views: {label, options, value} | null, parts: [[key, label]] | null, numbers: true when the HUD can be left out,
 *     film(pick) -> {from, to, seconds}, draw(ctx, w, h, s, pick), begin(), end(), gone() (optional: true when what is filmed is no longer there)}}
 */
export function videoPanel(o) {
  const st = { format: "mp4", shape: "wide", size: "720", fps: 30, view: null, part: null, numbers: true, seconds: null, own: false }, W = { src: null, can: null, job: null, last: null };
  const el = h("section.vid", { id: o.id, hidden: true, "aria-label": "Record a video" });
  const field = (label, control) => { const i = control.id || (control.id = uid("vid")); return h("div.field", h("label.field-label", { for: i }, label), control); };
  const pick = () => ({ view: st.view, part: st.part, numbers: st.numbers });
  const select = (id, options, value, fn) => { const s = h("select.text-field", { id }, options.map(([v, t]) => h("option", { value: v }, t))); s.value = value; s.addEventListener("change", () => fn(s.value)); return s; };
  const seconds = h("input.num-field", { id: `${o.id}-seconds`, type: "number", min: "1", max: String(SECONDS_MAX), step: "1", inputmode: "decimal" });
  seconds.addEventListener("input", () => { const v = parseFloat(seconds.value); st.own = Number.isFinite(v); st.seconds = v; say(); });
  const facts = h("p.small.muted", { id: `${o.id}-facts`, "aria-live": "polite" });
  const preview = h("canvas.vid-preview", { id: `${o.id}-preview`, role: "img", "aria-label": "Preview of the video's first picture" });
  const note = h("div", { id: `${o.id}-note` });
  const goBtn = h("button.btn.primary.small", { type: "button", id: `${o.id}-go`, onclick: () => run() }, icon("video"), h("span", "Record"));
  const goRow = h("div.btn-row", goBtn);
  const bar = progress({ label: "Recording", onCancel: () => stop() });
  bar.hidden = true;
  bar.id = `${o.id}-progress`;
  const result = h("div", { id: `${o.id}-result`, "aria-live": "polite" });
  const form = h("div.vid-form");
  el.append(form, h("div.vid-side", preview, facts), note, goRow, bar, result);

  const valid = () => Number.isFinite(st.seconds) && st.seconds >= 1 && st.seconds <= SECONDS_MAX;
  function say() {
    const f = W.src.film(pick()), [w, hh] = SIZES[st.shape].find((x) => x[0] === st.size)[1];
    if (!st.own) { st.seconds = Math.max(1, Math.round(f.seconds)); seconds.value = String(st.seconds); }
    const n = valid() ? framesOf(st.seconds, st.fps) : 0, rate = n ? (f.to - f.from) / st.seconds : 0;
    seconds.setAttribute("aria-invalid", String(!n));
    facts.textContent = n ? `${n} pictures of ${w} × ${hh}${W.src.rate === false ? "" : Math.abs(rate - 1) < 0.02 ? ", at real speed" : `, ${rate >= 10 ? Math.round(rate) : rate.toFixed(rate < 0.1 ? 3 : 1)}× real speed`}.` : `Enter 1 to ${SECONDS_MAX} seconds.`;
    goBtn.disabled = !n || !!W.job;
    show();
  }
  const show = debounce(() => {
    if (el.hidden || W.job || !W.src || (W.src.gone && W.src.gone())) return;
    const [w, hh] = SIZES[st.shape][0][1], k = st.shape === "wide" ? 0.25 : 0.2, f = W.src.film(pick());
    preview.width = Math.round(w * k * 2); preview.height = Math.round(hh * k * 2);
    preview.style.width = `${Math.round(w * k)}px`;
    try { W.src.draw(preview.getContext("2d", { alpha: false }), preview.width, preview.height, f.from + 0.35 * (f.to - f.from), pick()); } finally { W.src.end(); }
  }, 120);

  function build() {
    const s = W.src, rows = [];
    if (s.views) rows.push(field(s.views.label, select(`${o.id}-view`, s.views.options, st.view, (v) => { st.view = v; st.own = false; say(); })));
    if (s.parts) rows.push(field("Part", select(`${o.id}-part`, s.parts, st.part, (v) => { st.part = v; st.own = false; say(); })));
    const seg = (id, label, options, value, fn) => { const q = segmented({ label, small: true, options, value, onChange: fn }); q.id = id; return h("div.field", h("span.field-label", label), q); };
    rows.push(seg(`${o.id}-format`, "Format", FORMATS, st.format, (v) => { st.format = v; say(); encoders(); }),
      seg(`${o.id}-shape`, "Shape", [["wide", "Wide 16:9"], ["tall", "Tall 9:16"]], st.shape, (v) => { st.shape = v; say(); }),
      seg(`${o.id}-size`, "Size", [["720", "720p"], ["1080", "1080p"]], st.size, (v) => { st.size = v; say(); }),
      seg(`${o.id}-fps`, "Pictures per second", [["30", "30"], ["60", "60"]], String(st.fps), (v) => { st.fps = +v; say(); }),
      field("Length (s)", seconds));
    if (s.numbers) { const c = h("input", { type: "checkbox", id: `${o.id}-numbers`, checked: st.numbers }); c.addEventListener("change", () => { st.numbers = c.checked; say(); }); rows.push(h("label.check", c, "With the numbers")); }
    form.replaceChildren(...rows);
  }
  async function encoders() {
    if (!W.can) W.can = await probe().catch(() => ({ mp4: null, webm: null }));
    const none = !W.can.mp4 && !W.can.webm;
    note.replaceChildren(...[none ? banner("info", "This computer's web view has no video encoder. The pictures are saved as numbered PNG files instead; any video program joins them.")
      : st.format !== "png" && !W.can[st.format] ? banner("info", st.format === "mp4" ? "This computer's web view cannot encode H.264, which MP4 needs. WebM works, and so do PNG pictures." : "This computer's web view cannot encode WebM. MP4 works, and so do PNG pictures.") : null].filter(Boolean));
    for (const b of form.querySelectorAll(`#${o.id}-format button`)) { const v = b.dataset.value, off = v !== "png" && !W.can[v]; b.disabled = off; b.title = off ? "This computer's web view has no encoder for it" : ""; }
    if (st.format !== "png" && !W.can[st.format]) { st.format = W.can.webm ? "webm" : W.can.mp4 ? "mp4" : "png"; form.querySelector(`#${o.id}-format`).setValue(st.format); say(); }
  }
  async function open() {
    W.src = o.source();
    if (!W.src) return;
    if (W.src.views) st.view = W.src.views.options.some((x) => x[0] === W.src.views.value) ? W.src.views.value : W.src.views.options[0][0];
    if (W.src.parts && !W.src.parts.some((x) => x[0] === st.part)) st.part = W.src.parts[0][0];
    st.own = false;
    el.hidden = false;
    o.button.setAttribute("aria-expanded", "true");
    build();
    say();
    await encoders();
  }
  function close() { if (W.job) return; el.hidden = true; o.button.setAttribute("aria-expanded", "false"); }
  function stop() { if (W.job) W.job.stopped = true; }

  /** Records what the panel says (or `over`, for the tests) and returns the result. */
  async function run(over = {}) {
    if (W.job) return null;
    const src = W.src || (W.src = o.source()), p = { ...st, ...over }, film = src.film(p), [w, hh] = over.pixels || SIZES[p.shape].find((x) => x[0] === p.size)[1], frames = framesOf(p.seconds, p.fps), signal = (W.job = { stopped: false }), t0 = performance.now();
    goBtn.disabled = true;
    bar.hidden = false;
    goRow.hidden = true;
    result.replaceChildren();
    bar.update({ fraction: 0, message: "Starting", state: "running" });
    src.begin();
    try {
      const at = (i) => (frames > 1 ? film.from + ((film.to - film.from) * i) / (frames - 1) : film.from);
      const r = await record({ format: p.format, name: src.name, w, h: hh, fps: p.fps, frames, signal, onFrame: over.onFrame, draw: (g, a, b, i) => src.draw(g, a, b, at(i), p),
        onProgress: (i, n, what) => { const s = (performance.now() - t0) / 1000; bar.update({ fraction: i / n, etaS: i > 3 ? (s * (n - i)) / i : null, message: what === "drawing" ? `Picture ${i} of ${n}` : "Writing the file", state: "running" }); } });
      W.last = { ...r, film, fps: p.fps, seconds: p.seconds, width: w, height: hh, at };
      bar.update({ fraction: 1, message: "Done", state: "done" });
      bar.hidden = true;
      result.replaceChildren(banner("success", p.format === "png" ? `${r.files} pictures saved in ${r.path}` : `Video saved: ${r.path}`));
      toast("success", p.format === "png" ? "Pictures saved" : "Video saved", { message: r.path });
      return W.last;
    } catch (e) {
      bar.hidden = true;
      if (e.stopped) { result.replaceChildren(banner("info", "Recording cancelled. Nothing was saved.")); return { cancelled: true }; }
      result.replaceChildren(banner("error", `The video could not be made: ${(e.info && e.info.message) || e.message}${e.info && e.info.fix ? `. Fix: ${e.info.fix}` : ""}`));
      return { error: (e.info && e.info.message) || e.message };
    } finally {
      W.job = null;
      goRow.hidden = false;
      src.end();
      say();
    }
  }
  return { el, open, close, toggle: () => (el.hidden ? open() : close()), run, stop, busy: () => !!W.job, state: st, get last() { return W.last; }, get can() { return W.can; } };
}
