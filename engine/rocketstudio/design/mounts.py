"""DES-05, MOT-04 (T13; ADR-011 decision 8): the rocket's motor mounts linked to the project's motor configurations.

modules.motor_library holds the configurations (T10): stages from the bottom (first to burn) up, each with mounts
{motor, count, ejection_delay, ignition_delay_s, name}. A mount's `name` is the id of the design component that
holds the motor (an inner tube or body tube with a motor mount). `link` turns the active configuration into what
rocketstudio.design.massprops and the live 3-DOF take:

  motors   {mount component id: {launch_mass_kg, burnout_mass_kg, length_m, launch_cg_m, burnout_cg_m, diameter_m}}
           per motor (massprops places one per mount instance and cluster tube); the CG of a motor is at half
           its length, loaded and empty (the usual assumption when a file gives no CG; ADR-013 decision 4)
  thrust   the summed thrust curve of the motors lit at launch (the first stage), and their propellant mass

A mount with an empty name links to the rocket's only motor mount when there is exactly one (what "Use in
flight" in the Motor Library creates); a name that is no component id is warned and left out.
"""

from __future__ import annotations

from typing import Any

from . import model


def mount_components(design: dict) -> list[dict]:
    """Components that hold a motor (DES-06 motor mounts), depth first."""
    return [c for c, _ in model.walk(design["rocket"]) if c.get("motor_mount") is not None]


def _placements(design: dict) -> dict:
    from .massprops import place, resolve_auto
    r = model.clone(design["rocket"])
    resolve_auto(r)
    return place(r)


def _instances(places: dict, cid: str) -> int:
    pl = places.get(cid)
    return len(pl.instances) if pl else 0


def solved_configurations(ml_inputs: Any, solid_values: dict | None = None, own: dict | None = None) -> dict:
    """The motor_library module's solved values for its inputs (the pipeline's solver, run here so the live
    numbers need no solve; raises ModuleError / pydantic ValidationError as the pipeline would). `own` (T32a): the solved values of
    the project's own engines by module, with "_inputs"."""
    from ..motors.module import MotorLibraryInputs, solve
    m = ml_inputs if isinstance(ml_inputs, MotorLibraryInputs) else MotorLibraryInputs.model_validate(ml_inputs or {})
    up = {**(own or {}), **({"solid": solid_values} if solid_values else {})}
    return solve(m, up, {}, None).values


def _merge_curves(curves: list[list[list[float]]]) -> list[list[float]]:
    ts = sorted({float(p[0]) for c in curves for p in c})
    import numpy as np
    tot = np.zeros(len(ts))
    for c in curves:
        t = np.array([p[0] for p in c], float)
        f = np.array([p[1] for p in c], float)
        tot += np.interp(ts, t, f, left=0.0, right=0.0)
    return [[a, float(b)] for a, b in zip(ts, tot)]


def link(design: dict, ml_values: dict | None, config_id: str | None = None) -> dict:
    """The active (or named) configuration's motors on the rocket's mounts, the launch thrust, and warnings."""
    out: dict[str, Any] = {"configuration": None, "motors": {}, "thrust": None, "propellant_kg": 0.0, "linked": [],
                           "warnings": [], "designations": []}
    confs = (ml_values or {}).get("configurations") or []
    if not confs:
        return out
    cid = config_id or (ml_values or {}).get("active") or confs[0]["id"]
    conf = next((c for c in confs if c["id"] == cid), None)
    if conf is None:
        out["warnings"].append(f"motor configuration {cid!r} does not exist")
        return out
    out["configuration"] = {"id": conf["id"], "name": conf.get("name") or conf["id"], "class": conf.get("class"),
                            "total_impulse_Ns": conf.get("total_impulse_Ns")}
    mounts = {c["id"]: c for c in mount_components(design)}
    curves, prop = [], 0.0
    places: dict | None = None
    for si, st in enumerate(conf.get("stages") or []):
        for m in st.get("mounts") or []:
            name = (m.get("name") or "").strip()
            target = name if name in mounts else None
            if not name and len(mounts) == 1:
                target = next(iter(mounts))
            if target is None:
                out["warnings"].append(f"{conf.get('name') or conf['id']}, stage {si + 1}: mount "
                                       f"{repr(name) if name else '(unnamed)'} is no motor mount of this rocket"
                                       + ("" if mounts else " (the rocket has no motor mount: set one on an inner tube)")
                                       + "; its motor is left out of mass, stability and apogee")
                continue
            n = max(int(m.get("count") or 1), 1)
            if m.get("total_mass_kg") is None:
                out["warnings"].append(f"{m.get('designation')}: the motor file gives no mass; it is left out of mass and apogee")
                continue
            tot, pm = float(m["total_mass_kg"]) / n, float(m.get("propellant_mass_kg") or 0.0) / n
            L = float(m["length_m"])
            if places is None:
                places = _placements(design)
            inst = _instances(places, target)
            if inst and inst != n:
                out["warnings"].append(f"{m.get('designation')}: the configuration lights {n} in {mounts[target].get('name')!r}, "
                                       f"which holds {inst}: mass uses {inst}, thrust {n}")
            known = m.get("cg_full_m") is not None                     # T32a: the project's hybrid or liquid engine
            out["motors"][target] = {"launch_mass_kg": tot, "burnout_mass_kg": max(tot - pm, 0.0), "length_m": L,
                                     "launch_cg_m": float(m["cg_full_m"]) if known else L / 2,
                                     "burnout_cg_m": float(m["cg_empty_m"]) if known else L / 2, "diameter_m": float(m["diameter_m"])}
            out["linked"].append({"mount_id": target, "mount_name": mounts[target].get("name"), "designation": m.get("designation"),
                                  "class_designation": m.get("class_designation"), "count": n, "stage": si + 1})
            out["designations"].append(m.get("class_designation") or m.get("designation"))
            if si == 0:
                curves.append(m["thrust_curve"] if "thrust_curve" in m else [])
                prop += float(m.get("propellant_mass_kg") or 0.0)
            if (m.get("ignition_delay_s") or 0) > 0:
                out["warnings"].append(f"{m.get('designation')}: ignition delay is not flown by the live estimate (Flight, T15)")
        if si > 0 and st.get("mounts"):
            out["warnings"].append("upper stages are carried as mass only by the live apogee estimate; staging is flown on the "
                                   "Flight page (T15, T23)")
    curves = [c for c in curves if c]
    if curves:
        out["thrust"] = _merge_curves(curves)
        out["propellant_kg"] = prop
    return out


def library_lookup(lib: Any) -> Any:
    """lookup(manufacturer, designation) over the T10 motor library for the .ork import (DES-13): the best record by
    designation (and manufacturer when given), or None."""
    def norm(s: str) -> str:
        return "".join(ch for ch in (s or "").upper() if ch.isalnum())

    def lookup(manufacturer: str, designation: str) -> dict | None:
        want, man = norm(designation), norm(manufacturer)
        if not want:
            return None
        try:
            rows = lib.records()
        except Exception:      # noqa: BLE001 - an unreadable library means "not found", never a failed import
            return None
        hits = [r for r in rows if norm(r.get("designation")) == want]
        if man:
            exact = [r for r in hits if norm(r.get("manufacturer")) == man or man in norm(r.get("manufacturer"))]
            hits = exact or hits
        return hits[0] if hits else None
    return lookup
