"""The agent server inside the app (API-04; T25): switching it on and off, the questions to the user, solving on the app's own engines.

It exists only from the user's switch until the switch or the app's end (Sidecar.agent is None otherwise): whether it was on is never kept.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from typing import Any

from ..mcp.protocol import Protocol
from ..mcp.server import AgentServer, Keys
from ..mcp.tools import WAIT_S, Toolbox

INSTRUCTIONS = ("Design and simulate model and high-power rockets. Open a copy of a project with open_project, look at it with project_state and get_inputs, compute with solve and fly, compare with study. All values are in SI units, "
                "as their names say (_m, _kg, _pa). set_inputs, save_project, save_report and show_in_app ask the user in the app's window; wait for the answer. A result that is stale no longer fits its inputs: solve again. The "
                "app gives no propellant formulations and no mixing or casting steps. Results are estimates of simulations: they do not replace a range safety officer's or a mentor's review.")
LOG_KEPT = 50


class _Ctx:
    """What a solve expects of a job, for a solve an agent asked for: stopping the server cancels it."""

    def __init__(self, agent: "Agent"):
        self.job_id = f"agent-{uuid.uuid4().hex[:8]}"
        self._agent = agent

    @property
    def cancelled(self) -> bool:
        return self._agent.stopped.is_set()

    def check_cancelled(self) -> None:
        if self.cancelled:
            from ..core.jobs import JobCancelled
            raise JobCancelled(self.job_id)

    def progress(self, fraction: float, message: str = "") -> None:
        pass

    def on_cancel(self, callback: Any) -> None:
        self._agent.hooks.append(callback)


class _OnDesk:
    """The sidecar as a solve job sees it, with the agent's copy in place of the open project."""

    def __init__(self, sc: Any, desk: Any):
        self._sc, self.session = sc, desk.session
        self.mc_live = self.mc_pool = None                         # its own Monte Carlo workers: a run of the user's on the app's is not disturbed
        self.opt_live = self.opt_worker = None                     # T30: and its own optimiser

    def __getattr__(self, name: str) -> Any:
        return getattr(self._sc, name)


class Agent:
    def __init__(self, sc: Any, wait_s: float = WAIT_S):
        from ..core.appinfo import app_ref
        app = app_ref()
        self.sc, self.wait_s = sc, wait_s
        self.stopped = threading.Event()
        self.hooks: list = []
        self.log: deque = deque(maxlen=LOG_KEPT)
        self.pending: dict | None = None
        self._cond = threading.Condition()
        self.tools = Toolbox(self, self.ask)
        self.server = AgentServer(Protocol(self, app["name"].lower(), app["name"], app["version"], INSTRUCTIONS), Keys(sc.user_dir))

    # -------------------------------------------------------------------------------- on, off, state
    def start(self) -> None:
        self.server.start()

    def stop(self) -> None:
        self.stopped.set()
        with self._cond:
            self._cond.notify_all()
        for h in list(self.hooks):
            try:
                h()
            except Exception:  # noqa: BLE001 - every hook runs
                pass
        self.server.stop()

    def state(self) -> dict:
        with self._cond:
            return {"on": True, "url": self.server.url, "key": self.server.keys.key, "question": dict(self.pending) if self.pending else None, "calls": self.server.calls, "refused": self.server.refused, "log": list(self.log)}

    # -------------------------------------------------------------------------------- the protocol's tools, with a log of what was done
    def list(self) -> list[dict]:
        return self.tools.list()

    def call(self, name: str, args: dict, client: str = "") -> dict:
        t0 = time.time()
        r = self.tools.call(name, args, client)
        with self._cond:
            self.log.appendleft({"tool": name, "time": t0, "seconds": round(time.time() - t0, 2), "ok": not r["isError"], **({"message": r["content"][0]["text"][:200]} if r["isError"] else {})})
        self.sc.hub.push("agent", {"log": True})
        return r

    # -------------------------------------------------------------------------------- the question to the user
    def ask(self, question: dict) -> bool:
        with self._cond:
            q = self.pending = {**question, "id": uuid.uuid4().hex, "until": time.time() + self.wait_s, "wait_s": self.wait_s}
        self.sc.hub.push("agent", {"question": q["id"]})
        end = time.monotonic() + self.wait_s
        with self._cond:
            while "answer" not in q and not self.stopped.is_set() and time.monotonic() < end:
                self._cond.wait(max(0.0, end - time.monotonic()))
            self.pending = None
            yes = q.get("answer") is True and not self.stopped.is_set()
        self.sc.hub.push("agent", {"question": None})
        return yes

    def answer(self, qid: str, allow: bool) -> bool:
        """True when the question was still open."""
        with self._cond:
            if not self.pending or self.pending["id"] != qid or "answer" in self.pending or time.time() > self.pending["until"]:
                return False
            self.pending["answer"] = bool(allow)
            self._cond.notify_all()
            return True

    # -------------------------------------------------------------------------------- what the tools reach (mcp.tools.Toolbox)
    @property
    def export_dir(self) -> Any:
        return self.sc.export_dir

    def current(self) -> tuple[str, str, bool]:
        st = self.sc.session.status()
        return self.sc.session.document(), st["name"], bool(st["dirty"])

    def show(self, text: str, name: str) -> None:
        self.sc.session.open_text(text, name)
        self.sc.hub.push("agent", {"shown": name})

    def desk(self, text: str, name: str) -> Any:
        from ..desk import Desk
        return Desk(text, name, self.sc.user_dir, self.sc.prefs)

    def solve(self, desk: Any, module: str) -> list[dict]:
        """On the app's own engines, as a job of the page's does it (NASA CEA never runs in this process: ADR-002 finding 6)."""
        from ..core.modules import Registry
        from . import t30
        from .t16 import stop
        from .ui_routes import make_solve_job
        reg = Registry.default()
        if module == "all":
            todo = [m for m in reg.topo_order(desk.session.document_copy()) if m in reg and reg.get(m).solver is not None and not reg.get(m).manual]
        else:
            desk.session.check_solvable(module)
            todo = [module]
        out: list[dict] = []
        for m in todo:
            if module == "all" and desk.session.status()["modules"][m]["status"] not in ("unsolved", "stale"):
                continue
            here = _OnDesk(self.sc, desk)
            try:
                out += make_solve_job(here)(_Ctx(self), module=m)["outcomes"]
            finally:
                self.hooks.clear()
                stop(here)
                t30.stop(here)
        return out

    def study(self, desk: Any, cases: list[dict], results: list[str] | None) -> dict:
        ctx = _Ctx(self)
        ctx.on_cancel(lambda: self.sc.engines.interrupt("flight"))
        try:
            return self.sc.engines.request("flight", "study", {"document": desk.session.document(), "cases": cases, "results": results}, timeout=1800.0)
        finally:
            self.hooks.clear()


def state(sc: Any) -> dict:
    a = sc.agent
    if a is not None:
        return a.state()
    return {"on": False, "url": None, "key": None, "question": None, "calls": 0, "refused": 0, "log": []}


def switch(sc: Any, on: bool) -> dict:
    with sc._lock:
        a = sc.agent
        if on and a is None:
            a = Agent(sc)
            a.start()
            sc.agent = a
        elif not on and a is not None:
            sc.agent = None
            a.stop()
    return state(sc)


def new_key(sc: Any) -> dict:
    """A new key: every agent set up with the old one is shut out from now on."""
    keys = sc.agent.server.keys if sc.agent is not None else Keys(sc.user_dir)
    keys.renew()
    return state(sc)
