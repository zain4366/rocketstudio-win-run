"""filled.py - the project the T32 page run opens on every tab: the two-parachute rocket on its own motor with a hybrid motor and a liquid engine beside it, everything solved, a small Monte Carlo and three finished studies.

A tab with nothing in it has nothing that can be cut off, too pale or without help; this project has something on every page. Used by run_T32.py e2edata, which keeps the result for the code it was made with.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOLVE = ("solid", "thermo", "liquid", "hybrid", "nozzle", "motor_library", "design", "aero", "recovery", "flight", "structures")


def big() -> dict:
    """The rocket of 200 parts and more that T24 turned on the laptop's own graphics (results/T24/laptop_fps.json)."""
    sys.path[:0] = [str(ROOT / "tools" / "t24"), str(ROOT / "engine")]
    import designs
    return designs.big()


def filled(log=print) -> str:
    """The text of the project file."""
    sys.path[:0] = [str(ROOT / "tools" / "t30")]
    import routes
    a = routes.App("t32")
    try:
        p = routes.example("knsb-dual-deploy")
        p.modules["liquid"] = routes.example("liquid-lox-rp1-pressure-fed").modules["liquid"]
        p.modules["hybrid"] = routes.example("hybrid-gox-htpb-regulated").modules["hybrid"]
        a.open(p)
        a.post("/v1/project/inputs", {"module": "structures", "inputs": {}})          # as its page does before the first solve
        for m in SOLVE:
            try:
                j = a.wait(a.post("/v1/project/solve", {"module": m})["job_id"])
                log(m, j["state"], str(j.get("error") or "")[:200])
            except AssertionError as e:                    # a module the project has no inputs for: its page starts with its own
                log(m, "has no inputs", str(e)[:100])
        a.monte_carlo()
        a.rocket(max_flights=30)
        a.study("sensitivity")
        a.engine(engine="liquid", goal="isp_s")
        states = {k: v["status"] for k, v in a.get("/v1/project/status")["modules"].items()}
        log(states)
        if wrong := {k: states.get(k) for k in ("solid", "design", "flight", "structures", "mc", "liquid", "hybrid") if states.get(k) != "solved"}:
            raise RuntimeError(f"not solved: {wrong}")
        return a.text()
    finally:
        a.close()
