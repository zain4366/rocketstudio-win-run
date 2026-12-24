"""Shared helpers for the T25 tests and tools/t25 (engine stage)."""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace

from t15_helpers import WIND, env_inputs, flight_project, solve_flight, upstream  # noqa: F401  (re-exported)

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "data" / "plugins"


class Ctx:
    """What a job context must have, for a job that runs in the test itself."""

    def __init__(self):
        self.job_id, self.cancelled, self.seen, self._cancel = "test", False, [], []

    def progress(self, f, message=""):
        self.seen.append((float(f), message))

    def on_cancel(self, fn):
        self._cancel.append(fn)

    def check_cancelled(self):
        from rocketstudio.core.jobs import JobCancelled
        if self.cancelled:
            raise JobCancelled(self.job_id)

    def cancel(self):
        self.cancelled = True
        for fn in self._cancel:
            fn()


def user_with(tmp: Path, files: dict[str, str | bytes], *, enabled: bool = True, trust: bool = True, limit_s: float = 10.0):
    """A user's data folder with these plugins in it; the store. A value is the text, or "example" for the shipped file of that name."""
    from rocketstudio.plugins.trust import Store
    s = Store(tmp)
    s.folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        data = (EXAMPLES / name).read_bytes() if text == "example" else text.encode() if isinstance(text, str) else text
        (s.folder / name).write_bytes(data)
        if trust:
            s.trust(name, hashlib.sha256(data).hexdigest())
    if enabled:
        s.set_enabled(True)
    s.set_limit(limit_s)
    return s


def make_link(link: Path, target: Path) -> None:
    """A link in the plugins folder: a symbolic link to a file, or on a Windows without that right a junction to its folder."""
    import os
    import subprocess
    try:
        link.symlink_to(target)
    except OSError:
        if os.name != "nt":
            raise
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target.parent)], check=True, capture_output=True)


def ref(store, name: str, **params) -> dict:
    return {"name": name, "sha256": hashlib.sha256((store.folder / name).read_bytes()).hexdigest(), **({"params": params} if params else {})}


def project_with(rows: list[dict], flight: dict | None = None):
    return flight_project(flight={"failure": {"enabled": False}, **copy.deepcopy(flight or {}), **({"plugins": rows} if rows else {})})


def fly(store, project, ctx=None, module: str = "flight"):
    """The project flown in a plugin worker of its own: (flight values or None, error dict or None, project)."""
    from rocketstudio.api.engines import EngineError
    from rocketstudio.io import project_file
    from rocketstudio.plugins import PluginError, process
    sc = SimpleNamespace(user_dir=store.root, engines=None)
    try:
        r = process.request(sc, ctx or Ctx(), {"document": project_file.dumps(project), "module": module, "store": None})
    except (EngineError, PluginError) as exc:
        return None, exc.as_dict(), None
    bad = next((o["error"] for o in r["outcomes"] if o["status"] == "failed"), None)
    p = project_file.loads(r["document"])
    return (p.results["flight"].values if not bad else None), bad, p


# ================================================================================ projects for reports and packs

def open_example(box, name: str) -> None:
    box.sc.session.open_text((ROOT / "examples" / f"{name}.rocketstudio").read_text(encoding="utf-8"), f"{name}.rocketstudio")


def solve_every(box) -> dict:
    """Solve what the open project holds inputs for, and the loads; {module: state of its solve job}."""
    out = {}
    mods = box.sc.session.status()["modules"]
    if "flight" in mods and "structures" not in mods:
        box.sc.session.set_inputs("structures", inputs={})
    for _ in range(3):                                               # a solve may leave a later module stale
        todo = [m for m, x in box.sc.session.status()["modules"].items() if x["status"] in ("unsolved", "stale") and m not in ("mc", "opt", "cfd", "test_data", "liquid")]
        for m in todo:
            out[m] = box.job("/v1/project/solve", {"module": m}).get("state")
        if not todo:
            break
    return out


def static_fire(box, name: str = "Static fire 1", kn: float = 0.96) -> str:
    """Import the solved motor's own curve, scaled, as a static fire in the competition's file layout; the text."""
    v = box.sc.session.peek("solid", lambda v, *_: {k: list(v["nominal"]["curves"][k]) for k in ("t_s", "pc_Pa", "thrust_amb_N")})
    k = max(1, len(v["t_s"]) // 400)
    text = "\n".join(["Time (sec),Pressure (pascals),Thrust (newtons)", *(f"{t!r},{p * 0.97!r},{f * kn!r}" for t, p, f in zip(v["t_s"][::k], v["pc_Pa"][::k], v["thrust_amb_N"][::k]))]) + "\n"
    st, s = box.req("POST", "/v1/testdata/sniff", {"text": text})
    assert st == 200, s
    st, r = box.req("POST", "/v1/testdata/import", {"text": text, "name": name, "mapping": s["proposed_mapping"], "motor": {"throat_diameter_m": 0.0118, "propellant_mass_kg": 0.7287}})
    assert st == 200, r
    return text


def everything(box, runs: int = 12) -> None:
    """One project with every module of its kind solved: own motor, nozzle, static fire, rocket, flight, loads, Monte Carlo."""
    open_example(box, "knsb-dual-deploy")
    solve_every(box)
    st, d = box.req("GET", "/v1/nozzle/defaults")
    box.sc.session.set_inputs("nozzle", inputs=d["with_motor"])
    assert box.job("/v1/project/solve", {"module": "nozzle"}).get("state") == "done"
    static_fire(box)
    assert box.job("/v1/project/solve", {"module": "test_data"}).get("state") == "done"
    solve_every(box)
    assert box.req("POST", "/v1/mc/inputs", {"inputs": {"runs": runs}})[0] == 200
    j = box.job("/v1/mc/run", {})
    assert j.get("state") == "done", j


# ================================================================================ notebooks

def run_notebook(path: Path) -> dict:
    """Run a notebook's code cells in order, as Jupyter would: {"cells", "error", "names": the variables at the end}."""
    import ast
    import json

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    names: dict = {"__name__": "__main__"}
    cells = [c for c in json.loads(path.read_text(encoding="utf-8"))["cells"] if c["cell_type"] == "code"]
    for i, c in enumerate(cells):
        src = "".join(c["source"])
        try:
            tree = ast.parse(src)
            last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
            exec(compile(tree, f"{path.name}:{i + 1}", "exec"), names)  # noqa: S102 - our own notebooks
            if last is not None:                                          # Jupyter shows the last expression: building its text must work too
                repr(eval(compile(ast.Expression(last.value), f"{path.name}:{i + 1}", "eval"), names))  # noqa: S307
        except Exception as exc:  # noqa: BLE001
            return {"cells": i, "error": f"cell {i + 1}: {type(exc).__name__}: {exc}", "names": names}
        finally:
            plt.close("all")
    return {"cells": len(cells), "error": "", "names": names}


# ================================================================================ an agent

class AgentClient:
    """A client of the agent server, as an AI agent's program is one: the way of 2026-07-28, or an older one with `initialize`."""

    def __init__(self, url: str, key: str, version: str = "2026-07-28", name: str = "test agent"):
        from urllib.parse import urlsplit
        u = urlsplit(url)
        self.host, self.port, self.path, self.key, self.version, self.name, self.n = u.hostname, u.port, u.path, key, version, name, 0

    def post(self, body, headers=None, method="POST", raw: bytes | None = None):
        import http.client
        import json
        c = http.client.HTTPConnection(self.host, self.port, timeout=600)
        data = raw if raw is not None else json.dumps(body).encode()
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": f"Bearer {self.key}", **(headers or {})}
        c.request(method, self.path, body=data if method == "POST" else None, headers={k: v for k, v in h.items() if v is not None})
        r = c.getresponse()
        text = r.read()
        c.close()
        return r.status, json.loads(text) if text else None

    def rpc(self, method: str, params: dict | None = None, **headers):
        self.n += 1
        p = dict(params or {})
        h = {"MCP-Protocol-Version": self.version}
        if self.version == "2026-07-28":
            p["_meta"] = {"io.modelcontextprotocol/protocolVersion": self.version, "io.modelcontextprotocol/clientInfo": {"name": self.name, "version": "1"}, "io.modelcontextprotocol/clientCapabilities": {}}
            h["Mcp-Method"] = method
            if method == "tools/call":
                h["Mcp-Name"] = p.get("name")
        return self.post({"jsonrpc": "2.0", "id": self.n, "method": method, "params": p}, {**h, **headers})

    def call(self, name: str, **args) -> dict:
        """A tool's structured answer; AssertionError with its text when it says no."""
        s, b = self.rpc("tools/call", {"name": name, "arguments": args})
        assert s == 200 and "result" in b, (s, b)
        assert not b["result"]["isError"], b["result"]["content"][0]["text"]
        return b["result"]["structuredContent"]

    def refused(self, name: str, **args) -> str:
        s, b = self.rpc("tools/call", {"name": name, "arguments": args})
        assert s == 200 and b["result"]["isError"], (s, b)
        return b["result"]["content"][0]["text"]
