// API-04 on the page (T25, UX-SE3): the question an AI agent's tool puts to the user before it changes or writes something. The agent server and
// its rules are the sidecar's (api/agent.py); closing the question, or two minutes without an answer, means no.
import { h, icon } from "./dom.js";
import { api, onPush } from "./api.js";
import { modal } from "./components/modal.js";
import { toast } from "./components/toast.js";
import { refresh } from "./project.js";

const subs = new Set();
/** fn() after every call of an agent and every question: Settings, AI agents shows its log anew. */
export const onAgent = (fn) => { subs.add(fn); return () => subs.delete(fn); };
let open = null;            // {id, dlg, done}

async function answer(id, allow) {
  try { await api.post("/v1/agent/answer", { id, allow }); }
  catch (_) { toast("info", "The question had closed already", { message: "The agent was told no." }); }
}

function close() {
  if (!open) return;
  const o = open;
  open = null;
  o.done = true;
  o.dlg.close();
}

function show(q) {
  close();
  const left = h("span.mono"), me = { id: q.id, done: false };
  const tick = () => { const s = Math.max(0, Math.round(q.until - Date.now() / 1000)); left.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  tick();
  const t = setInterval(tick, 500);
  const say = (allow) => { if (!me.done) { me.done = true; open = null; answer(q.id, allow); } };
  me.dlg = modal({ title: "An AI agent asks", label: "Agent question", onClose: () => { clearInterval(t); say(false); },
    body: h("div.agent-ask", { id: "agent-ask", dataset: { tool: q.tool } },
      h("p", h("b", q.client || "An agent"), " wants to do this:"),
      h("p.agent-title", q.title),
      h("ul.agent-lines", (q.lines || []).slice(0, 40).map((x) => h("li.mono", x)), (q.lines || []).length > 40 ? h("li.muted", `and ${q.lines.length - 40} more`) : null),
      h("p.small.muted", icon("clock"), " Without an answer it is refused in ", left, ".")),
    actions: [{ label: "Don't allow", onClick: () => say(false) }, { label: "Allow", primary: true, onClick: () => say(true) }] });
  // the safe answer has the focus: Enter alone allows nothing
  requestAnimationFrame(() => requestAnimationFrame(() => { const b = [...me.dlg.el.querySelectorAll(".modal-actions .btn")][0]; if (b) b.focus(); }));
  open = me;
}

async function look() {
  const s = await api.get("/v1/agent").catch(() => null);
  if (!s) return;
  if (s.question && (!open || open.id !== s.question.id)) show(s.question);
  if (!s.question && open) close();
}

export function start() {
  onPush("agent", (d) => {
    if ("question" in d) look();
    if (d.shown) refresh().then(() => toast("info", "An AI agent's copy is open now", { message: d.shown })).catch(() => {});
    for (const fn of [...subs]) fn(d);
  });
  look();                     // a question that was asked while the page loaded
}
