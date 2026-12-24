// Long jobs (UX-P6, UX-C12, PLAN 9): POST /v1/jobs returns a job id; progress arrives over the
// WebSocket in order; Cancel = DELETE /v1/jobs/<id>. A job handle collects its events and calls
// onUpdate on every one; anything over 300 ms shows progress, anything over 2 s can be cancelled.
import { api, onEvent } from "./api.js";

const handles = new Map();
const early = new Map();       // events that arrive before POST answers with the id

onEvent((ev) => {
  const hd = handles.get(ev.job_id);
  if (hd) hd._event(ev);
  else {
    const arr = early.get(ev.job_id) || [];
    arr.push(ev);
    early.set(ev.job_id, arr.slice(-500));
  }
});

class JobHandle {
  constructor(kind) {
    this.kind = kind;
    this.id = null;
    this.state = "queued";
    this.fraction = 0;
    this.message = "";
    this.events = [];
    this.started = performance.now();
    this.result = null;
    this.error = null;
    this._subs = new Set();
    this.done = new Promise((res) => { this._resolve = res; });
  }

  onUpdate(fn) { this._subs.add(fn); return () => this._subs.delete(fn); }

  _event(ev) {
    if (this.events.length && ev.seq <= this.events[this.events.length - 1].seq) return;   // in order, once
    this.events.push(ev);
    if (ev.type === "progress") { this.fraction = ev.data.fraction; this.message = ev.data.message; }
    if (ev.type === "started") this.state = "running";
    if (["done", "failed", "cancelled"].includes(ev.type)) {
      this.state = ev.type;
      if (ev.type === "failed") this.error = ev.data.error;
      if (ev.type === "done") this.fraction = 1;
      api.get(`/v1/jobs/${this.id}`).then((j) => { this.result = j.result; }).catch(() => {}).finally(() => this._resolve(this));
    }
    for (const fn of [...this._subs]) fn(this, ev);
  }

  get elapsed() { return (performance.now() - this.started) / 1000; }

  /** Seconds left, from progress so far (UX-C12 ETA). */
  get eta() {
    if (!(this.fraction > 0.02) || this.fraction >= 1) return null;
    return this.elapsed * (1 - this.fraction) / this.fraction;
  }

  get finished() { return ["done", "failed", "cancelled"].includes(this.state); }

  async cancel() {
    if (!this.id || this.finished) return false;
    try { await api.del(`/v1/jobs/${this.id}`); return true; } catch (_) { return false; }
  }
}

export async function start(kind, params = {}, route = null) {
  const hd = new JobHandle(kind);
  const res = route ? await api.post(route, params) : await api.post("/v1/jobs", { kind, params });
  hd.id = res.job_id;
  handles.set(hd.id, hd);
  for (const ev of (early.get(hd.id) || []).sort((a, b) => a.seq - b.seq)) hd._event(ev);
  early.delete(hd.id);
  // Polling fallback: if the socket is down, fetch what was missed (same events, same order).
  hd._poll = setInterval(async () => {
    if (hd.finished) { clearInterval(hd._poll); return; }
    const since = hd.events.length ? hd.events[hd.events.length - 1].seq : 0;
    try {
      const r = await api.get(`/v1/jobs/${hd.id}/events?since=${since}`);
      for (const ev of r.events) hd._event(ev);
    } catch (_) { /* next tick */ }
  }, 1000);
  return hd;
}

export const running = () => [...handles.values()].filter((h) => !h.finished);
export const all = () => [...handles.values()];
