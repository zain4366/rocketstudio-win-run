// Video (RPT-03, A12; ADR-034 decisions 16 to 19): pictures drawn one after another, not filmed from the screen, so every frame of the video exists and stands at its own time however slow
// the computer is. The web view's own encoder (WebCodecs) compresses them, Mediabunny (vendor/mediabunny, MPL-2.0) writes the MP4 or WebM file. Where nothing can encode, or on request, the same
// pictures are saved as numbered PNG files. Nothing leaves this computer.
let lib = null;
const muxer = () => (lib = lib || import("../../vendor/mediabunny/mediabunny.min.mjs"));

export const FORMATS = [["mp4", "MP4"], ["webm", "WebM"], ["png", "PNG pictures"]];
// H.264 in MP4 plays everywhere; VP9 in WebM, VP8 where that is missing
const CODECS = { mp4: ["avc"], webm: ["vp9", "vp8"] };
export const SIZES = { wide: [["720", [1280, 720]], ["1080", [1920, 1080]]], tall: [["720", [720, 1280]], ["1080", [1080, 1920]]] };
export const framesOf = (seconds, fps) => Math.max(1, Math.round(seconds * fps));

/** What this web view can encode at that size: {mp4: codec or null, webm: codec or null}. */
export async function probe(w = 1280, h = 720) {
  const out = { mp4: null, webm: null };
  if (typeof VideoEncoder === "undefined") return out;
  const M = await muxer();
  for (const c of Object.keys(CODECS)) for (const codec of CODECS[c]) if (!out[c] && await M.canEncodeVideo(codec, { width: w, height: h, quality: new M.Quality("very-high") }).catch(() => false)) out[c] = codec;
  return out;
}

export class Stopped extends Error { constructor() { super("cancelled"); this.stopped = true; } }

async function post(url, body) {
  const r = await fetch(url, { method: "POST", cache: "no-store", credentials: "same-origin", headers: { "Content-Type": "application/octet-stream" }, body });
  let d = {};
  try { d = await r.json(); } catch (_) { d = { message: `HTTP ${r.status}` }; }
  if (!r.ok) throw Object.assign(new Error(d.message || `HTTP ${r.status}`), { info: d });
  return d;
}
const breathe = () => new Promise((r) => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); r(); }; c.port2.postMessage(0); });

/**
 * o: {format: mp4 | webm | png, name (without extension), w, h, fps, frames, draw(ctx, w, h, i, frames) (picture i), onFrame(i, canvas) (tests), onProgress(done, frames, message), signal {stopped}}.
 * Returns {path, bytes | files, frames, codec, container, seconds_taken}. Throws Stopped when signal.stopped becomes true: nothing is saved then.
 */
export async function record(o) {
  const canvas = document.createElement("canvas"), t0 = performance.now();
  canvas.width = o.w;
  canvas.height = o.h;
  const ctx = canvas.getContext("2d", { alpha: false }), go = o.signal || {};
  let last = performance.now();
  const step = async (i) => {
    if (go.stopped) throw new Stopped();
    await o.draw(ctx, o.w, o.h, i, o.frames);
    if (o.onFrame) await o.onFrame(i, canvas);
  };
  const say = async (i) => { if (performance.now() - last > 40) { if (o.onProgress) o.onProgress(i, o.frames, "drawing"); await breathe(); last = performance.now(); } };
  if (o.format === "png") {
    const s = await (await import("../api.js")).api.post("/v1/video/sequence", { name: o.name, frames: o.frames });
    let keep = false;
    const { api } = await import("../api.js");
    try {
      for (let i = 0; i < o.frames; i++) {
        await step(i);
        const blob = await new Promise((r) => canvas.toBlob(r, "image/png"));
        await post(`/v1/video/frame?id=${s.id}&index=${i}`, blob);
        await say(i + 1);
      }
      keep = true;
    } finally { if (!keep) await api.post("/v1/video/end", { id: s.id, keep: false }).catch(() => {}); }
    const e = await api.post("/v1/video/end", { id: s.id, keep: true });
    return { path: e.path, files: e.files, frames: o.frames, codec: "png", container: "png", seconds_taken: (performance.now() - t0) / 1000 };
  }
  const M = await muxer(), quality = new M.Quality("very-high");
  let codec = null, full = null;
  for (const c of CODECS[o.format]) if (!codec && await M.canEncodeVideo(c, { width: o.w, height: o.h, quality }).catch(() => false)) codec = c;
  if (!codec) throw Object.assign(new Error("no encoder"), { info: { message: `This computer's web view cannot encode ${o.format === "mp4" ? "H.264 for MP4" : "VP9 or VP8 for WebM"}`, fix: "choose another format; PNG pictures always work" } });
  const output = new M.Output({ format: o.format === "mp4" ? new M.Mp4OutputFormat({ fastStart: "in-memory" }) : new M.WebMOutputFormat(), target: new M.BufferTarget() });
  const track = new M.CanvasSource(canvas, { codec, quality, keyFrameInterval: 2, latencyMode: "quality", onEncoderConfig: (c) => { full = c.codec; } });
  output.addVideoTrack(track, { frameRate: o.fps });
  try {
    await output.start();
    for (let i = 0; i < o.frames; i++) {
      await step(i);
      await track.add(i / o.fps, 1 / o.fps);
      await say(i + 1);
    }
    if (o.onProgress) o.onProgress(o.frames, o.frames, "writing the file");
    await output.finalize();
  } catch (e) {
    await output.cancel().catch(() => {});
    throw e;
  }
  if (go.stopped) throw new Stopped();
  const saved = await post(`/v1/video/save?name=${encodeURIComponent(`${o.name}.${o.format}`)}`, output.target.buffer);
  return { ...saved, frames: o.frames, codec: full || codec, container: o.format, seconds_taken: (performance.now() - t0) / 1000 };
}
