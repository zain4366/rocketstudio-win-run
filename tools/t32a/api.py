"""T32a A1: the new routes asked the way the page asks them: the development sidecar with its own engine processes and its own data folder, over HTTP. Each feature gives True or a text that says what was wrong."""

from __future__ import annotations

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/rocketstudio/api/*.py", "engine/rocketstudio/motors/own.py", "engine/rocketstudio/liquid/export.py", "engine/rocketstudio/bench/*.py", "engine/rocketstudio/solid/igniter.py", "engine/rocketstudio/design/ork_write.py",
         "engine/rocketstudio/mc/runner.py")


def _app(name: str):
    import importlib.util
    spec = importlib.util.spec_from_file_location("t30_routes", ROOT / "tools" / "t30" / "routes.py")          # the sidecar of its own that T30's checks use
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.App(name)


def _own(a, which: str):
    """The project of M1 to M3 with its engine solved; the motor is put in by the route of the button."""
    from t32a import own_engines
    p = own_engines.project(which)
    p.modules["motor_library"].inputs = {"motors": {}, "configurations": [], "active": None}
    a.open(p)
    a.solve(which)
    used = a.post("/v1/motors/use", {"key": f"project:{which}", "stage": 0})["used"]
    r = a.solve("flight")["values"]
    conf = a.module("motor_library")["inputs"]["configurations"][0]["stages"][0]["mounts"][0]["motor"]
    fresh = a.module("flight")["status"]
    inp = a.module(which)["inputs"]
    spot, key = (inp["grain"], "length_m") if which == "hybrid" else (inp["tanks"], "burn_time_s")
    spot[key] *= 1.01
    a.post("/v1/project/inputs", {"module": which, "inputs": inp})
    after = a.module("flight")["status"]
    ok = conf == f"project:{which}" and used["stage"] == 0 and r["summary"]["apogee_agl_m"] > 50 and fresh == "solved" and after == "stale"
    return True if ok else str({"motor": conf, "used": used, "apogee": r["summary"]["apogee_agl_m"], "fresh": fresh, "after": after})


def own_hybrid(a):
    return _own(a, "hybrid")


def own_liquid(a):
    return _own(a, "liquid")


def _liquid_file(a, kind: str):
    a.open("liquid-lox-rp1-pressure-fed")
    early = a.refused("/v1/liquid/export", {"kind": kind})
    a.solve("liquid")
    v = a.module("liquid")["result"]["values"]
    text = Path(a.post("/v1/liquid/export", {"kind": kind})["path"]).read_text(encoding="utf-8")
    from rocketstudio.io import eng, rse
    m = (eng if kind == "eng" else rse).read(text)[0]
    t, f = [p[0] for p in m["points"]], [p[1] for p in m["points"]]
    it = sum((f[i] + f[i + 1]) / 2 * (t[i + 1] - t[i]) for i in range(len(t) - 1))
    want = v["engine"]["thrust_N"] * v["tanks"]["burn_time_s"]
    return True if early.get("code") == "NOT_SOLVED" and abs(it / want - 1) < 0.005 else str((early, it, want))


def liquid_eng(a):
    return _liquid_file(a, "eng")


def liquid_rse(a):
    return _liquid_file(a, "rse")


def bench_loop(a):
    a.open("l1-generic-h")
    a.solve("flight")
    a.post("/v1/bench/inputs", {"inputs": {"player": "perfect", "board_flies": True, "pad_s": 1.0, "stop_after_s": 1.0}})
    j = a.wait(a.post("/v1/bench/run", {})["job_id"])
    t = a.get("/v1/bench/last")
    t = t.get("test") or t
    f = t["flown"]
    ok = j["state"] == "done" and f["opened"] and not f["never"] and not f["ballistic"] and abs(f["landing"]["speed_m_s"] / f["planned_landing"]["speed_m_s"] - 1) < 0.02
    return True if ok else str({"job": j["state"], "flown": {k: f[k] for k in ("opened", "never", "ballistic", "landing", "planned_landing")}})[:900]


def mc_plugins(a):
    a.open("l1-generic-h")
    a.post("/v1/plugins/examples")
    a.post("/v1/plugins/enable", {"on": True})
    f = next(x for x in a.get("/v1/plugins")["files"] if x["name"] == "sea_breeze.py")
    a.post("/v1/plugins/trust", {"name": f["name"], "sha256": f["sha256"]})
    a.post("/v1/plugins/flight", {"plugins": [{"name": f["name"]}]})
    a.solve("flight")
    a.post("/v1/project/inputs", {"module": "mc", "inputs": {"runs": 10}})
    j = a.wait(a.post("/v1/mc/run")["job_id"])
    r = a.module("mc")["result"]
    marks = str(r.get("credibility", "")) + str(r["values"].get("plugins", "")) + str(r.get("warnings", ""))
    a.post("/v1/plugins/enable", {"on": False})
    a.post("/v1/project/inputs", {"module": "mc", "inputs": {"runs": 11}})
    no = a.wait(a.post("/v1/mc/run")["job_id"])                                      # switched off: the job ends before anything flies, and says why
    ok = (j["state"] == "done" and r["status"] == "solved" and "sea_breeze.py" in marks and f["sha256"][:8] in marks
          and no["state"] == "failed" and no["error"]["code"].startswith("PLUGIN") and bool(no["error"]["fix"]))
    return True if ok else str({"job": j.get("error") or j["state"], "marks": marks[:300], "refused": {k: no.get(k) for k in ("state", "error")}})


def igniter(a):
    a.open("knsb-dual-deploy")
    unsolved = a.get("/v1/solid/igniter")
    a.solve("solid")
    r = a.get("/v1/solid/igniter")
    kept = a.post("/v1/solid/igniter", {"charge_kg": 0.001})
    again = a.get("/v1/solid/igniter")
    a.post("/v1/project/undo")
    back = a.get("/v1/solid/igniter")
    ok = unsolved["solved"] is False and unsolved["result"] is None and r["result"]["charge_kg"] > 0 and kept["choice"]["charge_kg"] == again["choice"]["charge_kg"] == 0.001 and not back["choice"].get("charge_kg")
    return True if ok else str((unsolved["solved"], r["result"], kept["choice"], back["choice"]))[:600]


def igniter_bad_input_said(a):
    a.open("knsb-dual-deploy")
    a.solve("solid")
    said = [a.refused("/v1/solid/igniter", b) for b in ({"material": "no such powder"}, {"charge_kg": -1.0}, {"material": "own"})]
    ok = [s["field"] for s in said] == ["material", "charge_kg", "force_J_kg"] and all(s["code"] and len(s["message"]) > 20 for s in said)
    return True if ok else str(said)[:600]


def ork_export(a):
    a.open("l2-generic-j")
    a.solve("aero")
    before = a.post("/v1/design/live", {})
    r = a.post("/v1/design/export", {"format": "ork"})
    raw = base64.b64decode(r["base64"])
    a.post("/v1/design/import", {"name": "back.ork", "base64": base64.b64encode(raw).decode("ascii")})
    after = a.post("/v1/design/live", {})
    ok = raw[:2] == b"PK" and r.get("report") is not None and all(abs(after[k] / before[k] - 1) < 1e-9 for k in ("length_m", "cp_x_m"))
    return True if ok else str({k: r[k] for k in r if k != "text"})[:600]


FEATURES = {f.__name__: f for f in (own_hybrid, own_liquid, liquid_eng, liquid_rse, bench_loop, mc_plugins, igniter, igniter_bad_input_said, ork_export)}


def measure(names=None) -> dict:
    out: dict = {}
    a = _app("t32a")
    try:
        for n in names or FEATURES:
            try:
                out[n] = FEATURES[n](a)
            except Exception as e:  # noqa: BLE001 - what went wrong is the answer
                out[n] = f"{type(e).__name__}: {e}"[:900]
            print(f"  {n}: {'ok' if out[n] is True else out[n]}", flush=True)
    finally:
        a.close()
    return out


if __name__ == "__main__":
    sys.path[:] = [str(ROOT / "engine"), str(ROOT / "tools"), *(p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent)]      # not this folder: its rocketpy.py would hide the library
    measure(sys.argv[1:])
