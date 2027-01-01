"""T32a M1 to M3: the project's own hybrid motor and liquid engine in a flight, against the engines' own results, against the .eng files, and against hand sums of their parts."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/rocketstudio/motors/*.py", "engine/rocketstudio/liquid/export.py", "engine/rocketstudio/hybrid/*.py", "engine/rocketstudio/design/mounts.py",
         "engine/rocketstudio/flight/project_adapter.py", "engine/rocketstudio/flight/fast3dof.py")
EXAMPLE = {"hybrid": "hybrid-n2o-htpb-blowdown", "liquid": "liquid-lox-rp1-pressure-fed"}
EXTRA = {"hybrid": [("Payload", 2.0)], "liquid": [("Payload", 15.0)]}


def rocket(d_m: float, l_m: float, masses: list) -> dict:
    """A plain single-stage rocket round an engine of this size: nose cone, tube, mount, four fins, parachute, masses in the nose."""
    from rocketstudio.design import edit, model
    d = edit.starter()
    R, W = 0.5 * d_m + 0.006, 0.002
    ids = {c["type"]: c["id"] for c, _ in model.walk(d["rocket"])}
    body = ids["body_tube"]

    def put(cid, **kw):
        nonlocal d
        for k, v in kw.items():
            d, _ = edit.apply(d, {"op": "set", "id": cid, "path": k, "value": v})
    put(ids["nose_cone"], length_m=8 * R, aft_radius_m=R, aft_shoulder={"radius": R - W, "length": 2 * R, "thickness": 0.002, "capped": False})
    put(body, length_m=l_m + 1.2, outer_radius_m=R, thickness_m=W)
    mount = next(c["id"] for c, _ in model.walk(d["rocket"]) if c.get("motor_mount"))
    put(mount, length_m=l_m, outer_radius_m=0.5 * d_m + 0.002, thickness_m=0.002)
    fins = next(c["id"] for c, _ in model.walk(d["rocket"]) if "fin" in c["type"])
    put(fins, root_chord_m=4 * R, tip_chord_m=2 * R, span_m=2.6 * R, thickness_m=0.006)
    chute = next(c["id"] for c, _ in model.walk(d["rocket"]) if c["type"] == "parachute")
    put(chute, diameter_m=3.0, deploy={"event": "apogee", "altitude_m": 0.0, "delay_s": 0.0})
    for name, kg in masses:
        d, _ = edit.apply(d, {"op": "add", "type": "mass_component", "parent": body, "fields": {"name": name, "mass_kg": kg, "length_m": 0.2, "radius_m": 0.5 * R}})
    return d


def project(which: str, motor: str | None = None, embedded: dict | None = None):
    """A project with the example's engine in such a rocket; `embedded`: the same engine from its motor file instead."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.motors import own
    doc = json.loads((ROOT / "examples" / f"{EXAMPLE[which]}.rocketstudio").read_text(encoding="utf-8"))
    p = new_project("own engine", created_utc="2026-12-31T00:00:00.000Z")
    p.modules[which] = ModuleData(inputs=copy.deepcopy(doc["modules"][which]["inputs"]))
    out = pipeline.solve(p, which)
    assert p.results[which].status == "solved", out
    key = f"project:{which}"
    m = own.motor(key, {which: p.results[which].values, "_inputs": {which: p.modules[which].inputs}})
    design = rocket(m["diameter_m"], m["length_m"], EXTRA[which])
    mount = {"motor": key, "count": 1, "ejection_delay": "plugged", "ignition_delay_s": 0.0, "name": ""}
    ml = {"motors": {}, "configurations": [{"id": "default", "name": "Default", "stages": [{"name": "Stage 1", "mounts": [mount]}]}], "active": "default"}
    if embedded:
        ml["motors"]["file"], mount["motor"] = embedded, "file"
    p.modules["motor_library"] = ModuleData(inputs=ml)
    p.modules["design"] = ModuleData(inputs=design)
    p.modules["aero"] = ModuleData(inputs={})
    p.modules["environment"] = ModuleData(inputs={"rail": {"length_m": 8.0, "inclination_deg": 90.0, "heading_deg": 0.0}})
    p.modules["recovery"] = ModuleData(inputs={})
    p.modules["flight"] = ModuleData(inputs={"motor": {"source": "motor_library"}})
    return p


def fly(p, engine: str = "6dof") -> dict:
    from rocketstudio.core import pipeline
    p.modules["flight"].inputs = dict(p.modules["flight"].inputs, engine=engine)
    out = pipeline.solve(p, "flight")
    r = p.results["flight"]
    assert r.status == "solved", (r.error, [getattr(x, "error", None) for x in out])
    return r.values


def hand(which: str, v: dict, inp: dict) -> tuple[float, float]:
    """(full, empty) centre of gravity from the engine's front, summed here from the page's numbers."""
    if which == "liquid":
        t, pr, ch = v["tanks"], v["pressurant"], v["chamber"]
        x1 = pr["bottle"]["length_m"]
        x2 = x1 + t["oxidizer"]["length_m"]
        x3 = x2 + t["fuel"]["length_m"]
        at = [x1 / 2, (x1 + x2) / 2, (x2 + x3) / 2, x3 + ch["total_length_m"] / 2]
        full = [pr["bottle"]["mass_kg"] + pr["gas_kg"], t["oxidizer"]["mass_kg"] + t["oxidizer"]["used_kg"] + t["oxidizer"]["residual_kg"],
                t["fuel"]["mass_kg"] + t["fuel"]["used_kg"] + t["fuel"]["residual_kg"], v["dry_mass"]["total_kg"]]
        empty = [full[0], full[1] - t["oxidizer"]["used_kg"], full[2] - t["fuel"]["used_kg"], full[3]]
        return sum(a * b for a, b in zip(full, at)) / sum(full), sum(a * b for a, b in zip(empty, at)) / sum(empty)
    g, nz, hw, n = inp["grain"], inp["nozzle"], inp["hardware"], v["nominal"]
    L, rt = hw["length_m"], nz["throat_diameter_m"] / 2
    nozzle = (g["outer_diameter_m"] / 2 - rt) + (nz["exit_diameter_m"] / 2 - rt) / math.tan(math.pi / 12)
    x_f = L - nozzle - 0.25 * g["length_m"] - 0.5 * g["length_m"]
    lt = v["tank"]["volume_m3"] / (math.pi * hw["outer_diameter_m"] ** 2 / 4)
    fill = v["tank"]["liquid_volume_fraction"]
    x_o = lt * (1 - fill / 2)
    dry, ox, left, fu, burnt = hw["dry_mass_kg"], n["oxidizer_loaded_kg"], n["oxidizer_residual_kg"], n["fuel_loaded_kg"], n["fuel_used_kg"]
    return ((dry * L / 2 + ox * x_o + fu * x_f) / (dry + ox + fu), (dry * L / 2 + left * lt / 2 + (fu - burnt) * x_f) / (dry + left + fu - burnt))


def built(p):
    """The RocketPy objects of the project's flight."""
    from rocketstudio.flight import project_adapter as pa
    from rocketstudio.flight.module import FlightInputs
    r = {k: x.values for k, x in p.results.items()}
    return pa.build(r["design"]["design"], r["motor_library"], r["aero"], r["environment"], FlightInputs.model_validate(p.modules["flight"].inputs))


def engine(which: str) -> dict:
    from rocketstudio.api.t10 import _embed
    from rocketstudio.core import state
    from rocketstudio.hybrid import export as hx
    from rocketstudio.io import eng
    from rocketstudio.liquid import export as lx
    from rocketstudio.motors import own
    from rocketstudio.motors.library import make_record
    p = project(which)
    six = fly(p)
    v, inp = p.results[which].values, p.modules[which].inputs
    three = fly(p, "3dof")
    mot = built(p).motor
    if which == "hybrid":
        cur = v["nominal"]["curves"]
        want = [(t, f) for t, f in zip(cur["t_s"], cur["thrust_amb_N"])]
        it, used, dry = v["nominal"]["total_impulse_Ns"], v["nominal"]["oxidizer_used_kg"] + v["nominal"]["fuel_used_kg"], None
        loaded = v["hardware"]["dry_mass_kg"] + v["nominal"]["oxidizer_loaded_kg"] + v["nominal"]["fuel_loaded_kg"]
        text = hx.to_eng(v)
    else:
        tb, F = v["tanks"]["burn_time_s"], v["engine"]["thrust_N"]
        want = [(0.0, 0.0)] + [(0.05 + (tb - 0.05) * i / 40, F) for i in range(41)] + [(tb + 0.05, 0.0)]
        it = F * tb
        used = v["tanks"]["oxidizer"]["used_kg"] + v["tanks"]["fuel"]["used_kg"]
        loaded = v["tanks"]["mass_kg"] + v["tanks"]["oxidizer"]["loaded_kg"] + v["tanks"]["fuel"]["loaded_kg"] + v["pressurant"]["bottle"]["mass_kg"] + v["pressurant"]["gas_kg"] + v["dry_mass"]["total_kg"]
        text = lx.write(v, "eng")
    dry = loaded - used
    worst = max(abs(float(mot.thrust.get_value_opt(t)) - f) for t, f in want) / max(f for _, f in want)
    rec = make_record(eng.read(text.encode())[0], key="file", origin="user", file=None, licence="own", source={"kind": "file", "text": "own engine"})
    q = project(which, embedded=dict(_embed(rec), licence="app"))
    eng6 = fly(q)
    L = own.motor(f"project:{which}", {which: v, "_inputs": {which: inp}})["length_m"]
    full, empty = hand(which, v, inp)
    before = state.statuses(p)["flight"]
    key = ("grain", "length_m") if which == "hybrid" else ("target", "value")
    changed = copy.deepcopy(inp)
    changed[key[0]][key[1]] *= 1.01
    p.modules[which].inputs = changed
    after = state.statuses(p)["flight"]
    return {"curve_worst_rel": worst, "curve_points": len(want), "impulse_flown_Ns": float(mot.total_impulse), "impulse_engine_Ns": it,
            "dry_mass_flown_kg": float(mot.dry_mass), "dry_mass_engine_kg": dry, "propellant_mass_flown_kg": float(mot.propellant_initial_mass), "propellant_mass_engine_kg": used,
            "flies_6dof": six["engine"] == "6dof" and six["summary"]["apogee_agl_m"] > 100, "flies_3dof": three["engine"] == "3dof" and three["summary"]["apogee_agl_m"] > 100,
            "outdated_after_change": before == "solved" and after == "stale", "apogee_direct_m": six["summary"]["apogee_agl_m"], "apogee_eng_m": eng6["summary"]["apogee_agl_m"],
            "apogee_3dof_m": three["summary"]["apogee_agl_m"], "rail_direct_m_s": six["summary"]["rail_exit_speed_m_s"], "rail_eng_m_s": eng6["summary"]["rail_exit_speed_m_s"],
            "cg_full_m": L - float(mot.center_of_mass.get_value_opt(0.0)), "cg_full_hand_m": full,
            "cg_empty_m": L - float(mot.center_of_mass.get_value_opt(mot.burn_out_time)), "cg_empty_hand_m": empty, "length_m": L}


def measure() -> dict:
    return {w: engine(w) for w in ("hybrid", "liquid")}
