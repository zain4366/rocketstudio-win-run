// Talks only to the sidecar's own origin (ADR-003): JSON over HTTP, job events over a WebSocket.
// Errors keep the sidecar shape {code, message, why, fix, field} (PLAN 9).

export class ApiError extends Error {
  constructor(info, status) {
    super(info.message || `HTTP ${status}`);
    this.info = info;
    this.status = status;
  }
}

async function call(method, path, body) {
  const opts = { method, cache: "no-store", credentials: "same-origin" };
  if (body !== undefined) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch(path, opts);
  } catch (e) {
    throw new ApiError({ code: "SIDECAR_UNREACHABLE", message: "The engine host is not answering",
      why: String(e), fix: "Restart the app; see Diagnostics for the logs folder" }, 0);
  }
  let data = null;
  try { data = await r.json(); } catch (_) { data = { code: "BAD_RESPONSE", message: `HTTP ${r.status}` }; }
  // T18: the walkthrough recorder (walkthrough.js) follows the app's own requests (which example opened, which PDF exported)
  if (method !== "GET") {
    try { window.dispatchEvent(new CustomEvent("rs:api", { detail: { method, path: path.split("?")[0], status: r.status, body, response: r.ok ? data : null } })); } catch (_) { /* no listener */ }
  }
  if (!r.ok) throw new ApiError(data || {}, r.status);
  return data;
}

export const api = {
  get: (p) => call("GET", p),
  post: (p, b = {}) => call("POST", p, b),
  put: (p, b = {}) => call("PUT", p, b),
  del: (p) => call("DELETE", p),
};

// ------------------------------------------------------------------ WebSocket event stream
const listeners = new Set();
const pushes = new Map();          // kind -> [fn]
export function onPush(kind, fn) { pushes.set(kind, [...(pushes.get(kind) || []), fn]); connect(); }
let ws = null;
let lastSeq = 0;
let retry = 250;
export const wsState = { connected: false, opened: 0 };

export function onEvent(fn) {
  listeners.add(fn);
  connect();
  return () => listeners.delete(fn);
}

function connect() {
  if (ws) return;
  const url = `ws://${location.host}/v1/ws?since=${lastSeq}`;
  ws = new WebSocket(url);
  ws.onopen = () => { wsState.connected = true; wsState.opened += 1; retry = 250; };
  ws.onmessage = (m) => {
    let msg;
    try { msg = JSON.parse(m.data); } catch (_) { return; }
    if (msg.type === "job" && msg.event) {
      lastSeq = Math.max(lastSeq, msg.event.seq);
      for (const fn of [...listeners]) {
        try { fn(msg.event); } catch (e) { reportCrash(e, "job event listener"); }
      }
    }
    // T25: something the page must know now that is no job (the question of an AI agent); it is not sent again after a reconnect
    if (msg.type === "push") for (const fn of pushes.get(msg.kind) || []) { try { fn(msg.data || {}); } catch (e) { reportCrash(e, "push listener"); } }
  };
  ws.onclose = () => {
    wsState.connected = false;
    ws = null;
    setTimeout(connect, retry);
    retry = Math.min(retry * 2, 4000);
  };
  ws.onerror = () => {};
}

// ------------------------------------------------------------------ crash log (QA-03)
let crashCount = 0;
export function reportCrash(err, where = "") {
  if (crashCount++ > 50) return;          // never flood the local log
  const e = err instanceof Error ? err : new Error(String(err && err.message || err));
  call("POST", "/v1/diagnostics/crash", {
    source: "ui", message: `${e.name}: ${e.message}`, stack: String(e.stack || ""),
    url: location.hash || "/", detail: where, time: new Date().toISOString(),
  }).catch(() => {});
}
