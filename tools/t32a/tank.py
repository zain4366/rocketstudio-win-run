"""The emptying N2O tank with liquid and vapour apart (HYB-02; verify_T32a T1 to T3; ADR-037 decisions 18 to 20).

T1 is the published test of verify_T19 B1, with its tolerance as it stands there; T2 the model's own bookkeeping and its step; T3 the motors whose tank stays in equilibrium, bit for bit."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

FILES = ("engine/rocketstudio/hybrid/apart.py", "engine/rocketstudio/hybrid/feeds.py", "engine/rocketstudio/hybrid/injector.py", "engine/rocketstudio/hybrid/motor.py", "engine/rocketstudio/hybrid/golden.py",
         "engine/rocketstudio/hybrid/results.py", "validation/cases/V-HYB-05/case.yaml", "tools/t32a/tank.py")
CASE = Path(__file__).resolve().parents[2] / "validation" / "cases" / "V-HYB-05" / "case.yaml"


def digests() -> dict[str, str]:
    """Every stored number of burns whose tank is in equilibrium (or has none), without the run's own clock."""
    from rocketstudio.hybrid import golden, module

    def one(feed: str, change=None) -> str:
        d = golden.demo_motor(feed)
        if change:
            change(d)
        v, w, _ = module.run_simulate(d, {"dt_s": 0.004})
        v["solver"].pop("seconds", None)
        return hashlib.sha256(json.dumps([v, w], sort_keys=True, default=str).encode()).hexdigest()

    def wall(d):
        d["feed"]["tank"]["wall"] = {"mass_kg": 2.0, "cp_J_kgK": 896.0}
        d["feed"]["injector"]["model"] = "spi"

    return {"self-pressurised, Dyer": one("n2o_blowdown"), "self-pressurised, aluminium wall, SPI": one("n2o_blowdown", wall), "helium on top": one("n2o_pressurant"), "regulated oxygen": one("gox_regulated")}


def measure() -> dict:
    from rocketstudio.hybrid import apart, golden
    from .common import unchanged
    c = json.loads(CASE.read_text(encoding="utf-8"))
    i = c["inputs"]
    tank = {"model": i["tank_model"], "inner_diameter_m": i["tank_inner_diameter_m"]}
    end = c["points"][-1]["t_s"] + 0.05
    r = golden.blowdown_compare(c, 0.002)
    old = golden.blowdown_compare(c, 0.005, tank={"model": "equilibrium"})
    a, b = golden.drain(i, 0.002, end, tank), golden.drain(i, 0.001, end, tank)
    half = max(abs(golden._interp(a["series"], p["t_s"]) / golden._interp(b["series"], p["t_s"]) - 1.0) for p in c["points"])
    feed, y = a["feed"], a["y"]
    start = feed.init()
    return {"case": c["id"], "p0_measured_Pa": r["p0_measured_Pa"], "points": r["points"], "burn_time": r["burn_time"],
            "fitted": [], "constants": {"evaporation_factor": feed.factor, "from": apart.EVAPORATION_FACTORS, "cd_vapour": feed.cd_vapour, "surface": [apart.SURFACE_C, apart.SURFACE_N], "wall": [apart.WALL_C, apart.WALL_N]},
            "equilibrium": {"points": old["points"], "burn_time": old["burn_time"]},
            "mass_balance_rel": abs(feed.mass(start, 0.0) - feed.mass(y, 0.0) - a["gone_kg"]) / feed.m0,
            "energy_balance_rel": abs(feed.energy(start) - feed.energy(y) - a["gone_J"]) / abs(a["gone_J"]),
            "half_step_rel": half, "steps_s": [0.002, 0.001], "unchanged": unchanged("tank", digests())}
