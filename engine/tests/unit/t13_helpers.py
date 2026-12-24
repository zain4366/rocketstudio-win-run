"""Shared helpers for the T13 tests and tools/run_T13.py (engine stage): motor configurations with the bundled generic
motors, the 200-component fixture, an independent composition of the live numbers (verify_T13 L1), and a 100-step
edit sequence of every kind (verify_T13 R1, E1)."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GEN = ROOT / "data" / "motors" / "generic"
BIG = ROOT / "tools" / "t13" / "big_rocket.json"


def generic_motor(key: str = "generic-h") -> dict:
    from rocketstudio.io import eng
    m = eng.read((GEN / f"{key}.eng").read_bytes())[0]
    return {"designation": m["designation"], "manufacturer": "Generic", "diameter_m": m["diameter_m"], "length_m": m["length_m"],
            "total_mass_kg": m["total_mass_kg"], "propellant_mass_kg": m["propellant_mass_kg"], "delays": m.get("delays", ""),
            "points": m["points"], "origin": "generic", "licence": "app", "source": "bundled generic motor (T10)"}


def ml_inputs(design: dict, keys=("generic-h",), names: list | None = None) -> dict:
    """modules.motor_library inputs: one configuration, stage 1, a mount per motor key named by the rocket's mount ids
    (or `names`)."""
    from rocketstudio.design import mounts
    ids = [c["id"] for c in mounts.mount_components(design)]
    names = names if names is not None else ids
    mm = [{"motor": k, "count": 1, "name": n} for k, n in zip(keys, names)]
    return {"motors": {k: generic_motor(k) for k in keys}, "configurations": [{"id": "c1", "name": "Default", "stages": [{"name": "Stage 1", "mounts": mm}]}],
            "active": "c1"}


def big() -> dict:
    return json.loads(BIG.read_text(encoding="utf-8"))["design"]


def two_stage() -> dict:
    """A small two-stage rocket of our own (sustainer and booster)."""
    from rocketstudio.design import edit
    d = edit.starter()
    d, info = edit.apply(d, {"op": "add", "type": "stage", "fields": {"name": "Booster"}})
    sid = info["id"]
    d, _ = edit.apply(d, {"op": "add", "type": "transition", "parent": sid, "fields": {"fore_radius_m": 0.0275, "aft_radius_m": 0.0275, "length_m": 0.03}})
    d, i = edit.apply(d, {"op": "add", "type": "body_tube", "parent": sid, "fields": {"outer_radius_m": 0.0275, "length_m": 0.4}})
    d, _ = edit.apply(d, {"op": "add", "type": "trapezoid_fins", "parent": i["id"], "fields": {"root_chord_m": 0.15, "tip_chord_m": 0.07,
                                                                                               "sweep_m": 0.08, "span_m": 0.1}})
    return d


def reference_live(design: dict, ml_vals: dict | None) -> dict:
    """The live numbers composed independently from the engine functions (verify_T13 L1): massprops.compute for the
    lift-off mass and CG, aero.module.analyze for CP, CN_alpha and the alpha-0 launch margin and its drag curves, and
    fast3dof.simulate on inputs built here."""
    from rocketstudio.aero import module as am
    from rocketstudio.design import massprops, mounts
    from rocketstudio.flight.fast3dof import Fast3DofInput, simulate
    link = mounts.link(design, ml_vals) if ml_vals else {"motors": {}, "thrust": None, "propellant_kg": 0.0}
    motors = link["motors"] or None
    mp = massprops.compute(copy.deepcopy(design), motors)
    a = am.analyze(design, None, motors, 0.3, 0.0)
    mass = (mp.get("launch") or mp["structure"])["mass_kg"]
    cg = (mp.get("launch") or mp["structure"])["cg_m"][0]
    out = {"mass_kg": mass, "cg_x_m": cg, "cp_x_m": a["cp_x_alpha0_m"], "cna": a["cna_alpha0"], "margin_cal": a["margin_cal"]["launch_alpha0"],
           "margin_pct_length": a["margin_cal"]["launch_alpha0"] * a["ref_length_m"] / a["length_m"] * 100.0, "apogee_m": None}
    if link.get("thrust"):
        th = link["thrust"]
        inp = Fast3DofInput(dry_mass_kg=mass - link["propellant_kg"], propellant_mass_kg=link["propellant_kg"], thrust_time_s=[p[0] for p in th],
                            thrust_N=[p[1] for p in th], reference_area_m2=a["ref_area_m2"], cd_mach=list(am.MACH_GRID),
                            cd_power_off=a["drag"]["power_off"]["cd"], cd_power_on=a["drag"]["power_on"]["cd"], rail_length_m=1.0,
                            inclination_deg=90.0, heading_deg=0.0, elevation_m=0.0, attitude="velocity")
        out["apogee_m"] = simulate(inp).apogee_agl_m
    return out


def live_values(r: dict) -> dict:
    return {"mass_kg": r["mass"]["launch_kg"], "cg_x_m": r["cg_x_m"], "cp_x_m": r["cp_x_m"], "cna": r["cna"], "margin_cal": r["margin_cal"],
            "margin_pct_length": r["margin_pct_length"], "apogee_m": (r.get("apogee") or {}).get("apogee_m")}


def rel(a, b) -> float:
    if a is None and b is None:
        return 0.0
    if a is None or b is None:
        return math.inf
    return abs(a - b) / max(abs(b), 1e-300) if b != 0 else abs(a)


# ----------------------------------------------------------------------------- 100-step edit sequence

def _ids(d: dict, t: str | None = None) -> list[str]:
    from rocketstudio.design import model
    return [c["id"] for c, p in model.walk(d["rocket"]) if p is not None and (t is None or c["type"] == t)]


def edit_steps(n: int = 100):
    """A generator of undo steps for a design: each step is (kind, [commands], coalesce key or None). Kinds rotate
    through add, set, set_multi, move, reorder, duplicate, paste, hide, lock, quick, drag, delete. `send` the current
    design into it to get the next step."""
    from rocketstudio.design import edit
    kinds = ("add", "set", "set_multi", "move", "reorder", "duplicate", "paste", "hide", "lock", "quick", "drag", "delete")
    d = yield None
    for i in range(n):
        k = kinds[i % len(kinds)]
        tubes = _ids(d, "body_tube")
        fins = _ids(d, "trapezoid_fins")
        if k == "add":
            cmds = [{"op": "add", "type": "mass_component", "parent": tubes[0], "fields": {"mass_kg": 0.005 + 0.001 * i}}]
        elif k == "set":
            cmds = [{"op": "set", "ids": [tubes[0]], "path": "length_m", "value": 0.9 + 0.001 * i}]
        elif k == "set_multi":
            masses = _ids(d, "mass_component")[:3] or tubes[:1]
            path = "mass_kg" if masses != tubes[:1] else "thickness_m"
            cmds = [{"op": "set", "ids": masses, "path": path, "value": 0.002 + 0.0001 * i}]
        elif k == "move":
            m = _ids(d, "mass_component")
            target = _ids(d, "inner_tube")[0] if i % 2 else tubes[0]
            cmds = [{"op": "move", "ids": m[-1:], "parent": target}] if m else [{"op": "set", "ids": [tubes[0]], "path": "name", "value": f"Tube {i}"}]
        elif k == "reorder":
            cmds = [{"op": "reorder", "id": _ids(d, "parachute")[0], "delta": -1 if i % 2 else 1}]
        elif k == "duplicate":
            m = _ids(d, "mass_component")
            cmds = [{"op": "duplicate", "ids": m[:1]}] if m else [{"op": "add", "type": "bulkhead", "parent": tubes[0]}]
        elif k == "paste":
            items = edit.copy_items(d, fins[:1])
            for it in items:
                it["position"] = {"method": "top", "offset": 0.02}
            cmds = [{"op": "paste", "items": items, "parent": tubes[0]}]
        elif k == "hide":
            cmds = [{"op": "hide", "ids": [fins[0]], "value": i % 2 == 0}]
        elif k == "lock":
            cmds = [{"op": "lock", "ids": [_ids(d, "nose_cone")[0]], "value": i % 2 == 0}]
        elif k == "quick":
            cmds = [{"op": "quick", "fields": {"enabled": i % 2 == 0, "mass_kg": 0.5 + 0.01 * i}}]
        elif k == "drag":
            fid = _ids(d, "trapezoid_fins")[0]
            yield_steps = [{"op": "set", "ids": [fid], "path": "span_m", "value": 0.08 + 0.0005 * j} for j in range(30)]
            d = yield (k, yield_steps, f"drag-{i}")
            continue
        else:
            m = _ids(d, "mass_component") or _ids(d, "bulkhead")
            cmds = [{"op": "delete", "ids": m[-1:]}] if m else [{"op": "set", "ids": [tubes[0]], "path": "name", "value": f"Tube {i}"}]
        d = yield (k, cmds, None)
