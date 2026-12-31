"""T31 (UX-EX1, UX-EX2): what a run's numbers are called. Inputs come from the design stored with the run, named as the batch files name them (rocketstudio.batch: `design.Fins.span_m`,
`solid.nozzle.throat_diameter_m`, defaults written in); results come from the run and from the results of other modules that it stood on (a flight has its motor's impulse), named module.path.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ..batch import OUTPUTS, UNITS, unit_of_key
from ..batch import inputs as named_inputs

VERSION = 1                                              # of what stands in the store's columns and numbers: a change here has them worked out again
MAX_TEXT = 60
_SUFFIXES = tuple(s for s, _, _ in UNITS)
RESULTS: dict[str, tuple[str, ...]] = {
    **OUTPUTS,
    "thermo": ("Tc_K", "cstar_m_s", "Isp_vac_s", "gamma", "eps"),
    "hybrid": (*OUTPUTS["hybrid"], "nominal.isp_vac_s", "nominal.of_average"),
    "nozzle": ("geometry.throat_diameter_m", "geometry.exit_diameter_m", "geometry.area_ratio", "geometry.length_m", "operating.isp_vac_s"),
    "design": (*OUTPUTS["design"], "launch.mass_kg"),
    "aero": (*OUTPUTS["aero"], "margin_cal.launch_alpha0", "table.total.cd"),
    "recovery": ("ascent.apogee_m", "descent.main_rate_m_s", "descent.drogue_rate_m_s", "landing.distance_m"),
    "structures": ("worst.max_moment_N_m", "worst.max_axial_N", "worst.q_Pa", "heating.max_recovery_K"),
    "mc": ("stats.apogee_agl_m.mean", "stats.apogee_agl_m.sd", "stats.landing_distance_m.mean", "stats.landing_distance_m.p95", "stats.max_mach.mean", "stats.rail_exit_speed_m_s.mean", "stats.min_stability_margin_cal.mean", "runs_ok"),
}
NAMES = {
    "flight.summary.apogee_agl_m": "Apogee", "flight.summary.max_speed_m_s": "Max speed", "flight.summary.max_mach": "Max Mach", "flight.summary.max_acceleration_m_s2": "Max acceleration", "flight.summary.rail_exit_speed_m_s": "Rail-exit speed",
    "flight.summary.min_stability_margin_cal": "Min stability margin", "flight.summary.max_q_Pa": "Max dynamic pressure", "flight.summary.landing_distance_m": "Landing distance", "flight.summary.flight_time_s": "Flight time",
    "solid.nominal.total_impulse_Ns": "Total impulse", "solid.nominal.burn_time_s": "Burn time", "solid.nominal.pc_max_Pa": "Max chamber pressure", "solid.nominal.average_thrust_N": "Average thrust", "solid.nominal.isp_vac_s": "Specific impulse, vacuum",
    "hybrid.nominal.total_impulse_Ns": "Total impulse", "hybrid.nominal.burn_time_s": "Burn time", "hybrid.nominal.pc_max_Pa": "Max chamber pressure", "hybrid.nominal.average_thrust_N": "Average thrust", "hybrid.nominal.isp_vac_s": "Specific impulse, vacuum",
    "hybrid.nominal.of_average": "Average O/F",
    "liquid.engine.thrust_vac_N": "Thrust, vacuum", "liquid.engine.isp_vac_s": "Specific impulse, vacuum", "liquid.engine.mdot_kg_s": "Mass flow", "liquid.performance.throat_diameter_m": "Throat diameter", "liquid.coupled.pc_Pa": "Chamber pressure",
    "liquid.coupled.of": "O/F", "liquid.cooling.jacket.wall_max_K": "Hottest wall", "liquid.dry_mass.total_kg": "Dry mass",
    "thermo.Tc_K": "Chamber temperature", "thermo.cstar_m_s": "Characteristic velocity", "thermo.Isp_vac_s": "Specific impulse, vacuum", "thermo.gamma": "Isentropic exponent", "thermo.eps": "Expansion ratio",
    "nozzle.geometry.throat_diameter_m": "Throat diameter", "nozzle.geometry.exit_diameter_m": "Exit diameter", "nozzle.geometry.area_ratio": "Expansion ratio", "nozzle.geometry.length_m": "Divergent length", "nozzle.operating.isp_vac_s": "Specific impulse, vacuum",
    "design.length_m": "Length", "design.structure.mass_kg": "Structure mass", "design.launch.mass_kg": "Lift-off mass",
    "aero.cna_alpha0": "Normal-force slope", "aero.cp_x_alpha0_m": "Centre of pressure", "aero.margin_cal.launch_alpha0": "Stability margin", "aero.table.total.cd": "Drag coefficient",
    "recovery.ascent.apogee_m": "Apogee, 3-DOF", "recovery.descent.main_rate_m_s": "Descent rate, main", "recovery.descent.drogue_rate_m_s": "Descent rate, drogue", "recovery.landing.distance_m": "Landing distance",
    "structures.worst.max_moment_N_m": "Largest bending moment", "structures.worst.max_axial_N": "Largest axial load", "structures.worst.q_Pa": "Dynamic pressure there", "structures.heating.max_recovery_K": "Hottest skin air",
    "mc.stats.apogee_agl_m.mean": "Apogee, mean", "mc.stats.apogee_agl_m.sd": "Apogee, 1 sigma", "mc.stats.landing_distance_m.mean": "Landing distance, mean", "mc.stats.landing_distance_m.p95": "Landing distance, 95 %", "mc.stats.max_mach.mean": "Max Mach, mean",
    "mc.stats.rail_exit_speed_m_s.mean": "Rail-exit speed, mean", "mc.stats.min_stability_margin_cal.mean": "Min stability margin, mean", "mc.runs_ok": "Flights that worked",
    "opt.rocket.goal": "Goal, best rocket", "opt.rocket.flights": "Rockets flown", "opt.engine.goal": "Goal, best engine", "opt.engine.flights": "Engines tried",
    "cfd.thrust_N": "Thrust from the field", "cfd.cd": "Drag coefficient from the field", "cfd.exit_mach": "Exit Mach", "cfd.iterations": "Iterations", "cfd.cells": "Cells",
}
SHOWN_RESULTS = 3
# what the table says about a run's inputs, first ones first; a column that a design does not have is left out
KEY_INPUTS: dict[str, tuple[str, ...]] = {
    "thermo": ("thermo.propellants.oxidizer[0].name", "thermo.propellants.fuel[0].name", "thermo.of", "thermo.pc_Pa", "thermo.eps"),
    "solid": ("solid.propellant.name", "solid.segments", "solid.nozzle.throat_diameter_m", "solid.nozzle.exit_diameter_m"),
    "hybrid": ("hybrid.propellant.pair", "hybrid.grain.length_m", "hybrid.nozzle.throat_diameter_m", "hybrid.feed.tank.volume_m3"),
    "liquid": ("liquid.propellant.oxidizer", "liquid.propellant.fuel", "liquid.operating.pc_Pa", "liquid.operating.of", "liquid.target.value"),
    "nozzle": ("nozzle.engine.source", "nozzle.contour.type", "nozzle.contour.bell_fraction"),
    "environment": ("environment.site.elevation_m", "environment.rail.length_m", "environment.rail.inclination_deg", "environment.wind.levels[0].speed_m_s"),
    "flight": ("motor", "flight.engine", "environment.rail.inclination_deg", "environment.wind.levels[0].speed_m_s"),
    "recovery": ("motor", "environment.wind.levels[0].speed_m_s"),
    "structures": ("motor", "structures.gust_m_s"),
    "mc": ("motor", "mc.runs", "mc.seed"),
    "opt": ("motor",),
    "cfd": ("cfd.geometry_source", "cfd.model", "cfd.mesh", "cfd.start"),
    "motor_library": ("motor",),
}
KEY_NAMES = {"motor": "Motor", "solid.segments": "Segments", "thermo.propellants.oxidizer[0].name": "Oxidiser", "thermo.propellants.fuel[0].name": "Fuel", "thermo.of": "O/F", "thermo.pc_Pa": "Chamber pressure", "thermo.eps": "Expansion ratio",
             "solid.propellant.name": "Propellant", "solid.nozzle.throat_diameter_m": "Throat", "solid.nozzle.exit_diameter_m": "Exit", "hybrid.propellant.pair": "Propellants", "hybrid.grain.length_m": "Grain length", "hybrid.nozzle.throat_diameter_m": "Throat",
             "hybrid.feed.tank.volume_m3": "Tank", "liquid.propellant.oxidizer": "Oxidiser", "liquid.propellant.fuel": "Fuel", "liquid.operating.pc_Pa": "Chamber pressure", "liquid.operating.of": "O/F", "liquid.target.value": "Wanted",
             "nozzle.engine.source": "Engine", "nozzle.contour.type": "Contour", "nozzle.contour.bell_fraction": "Bell fraction", "environment.site.elevation_m": "Site elevation", "environment.rail.length_m": "Rail", "environment.rail.inclination_deg": "Rail angle",
             "environment.wind.levels[0].speed_m_s": "Wind at the ground", "flight.engine": "Engine", "structures.gust_m_s": "Gust", "mc.runs": "Flights", "mc.seed": "Seed", "cfd.geometry_source": "Case", "cfd.start": "Start", "cfd.model": "Model", "cfd.mesh": "Mesh"}
WORDS = {"6dof": "6-DOF", "3dof": "3-DOF", "euler": "inviscid", "design": "rocket", "solid": "solid motor"}


def _num(x: Any) -> float | None:
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def pick(values: Any, path: str) -> float | None:
    """The number at a path, None where there is none."""
    for k in path.split("."):
        if not isinstance(values, dict):
            return None
        values = values.get(k)
    return _num(values)


def kind_of(column: str) -> str | None:
    """The display kind of a column, from the unit at the end of its name; None for a plain number."""
    leaf = re.sub(r"\[\d+\]", "", column).split(".")[-1]
    if column.split(".")[0] == "mc" and leaf in ("mean", "sd", "p95"):
        leaf = column.split(".")[-2]
    if re.search(r"isp_(vac_|amb_)?s$", leaf, re.IGNORECASE):
        return "isp"
    if re.search(r"(apogee|altitude|distance|elevation)\w*_m$", leaf):
        return "altitude"                                                    # in metres, as the Flight page shows them
    u = unit_of_key(leaf)
    return ("angle_deg" if u[0] == "deg" else u[1]) if u else None


def of_design(design: dict) -> dict[str, Any]:
    """Every number of a stored design, and the words that name a choice, by column name. Lists of data (curves, tables) are left out."""
    from ..io import project_file
    p = project_file.loads(document(design))
    out: dict[str, Any] = {}
    for r in named_inputs(p):
        v = r["value"]
        if isinstance(v, bool) or v is None or v == "":
            continue
        if isinstance(v, (int, float)) and math.isfinite(v) or isinstance(v, str) and len(v) <= MAX_TEXT:
            out[r["column"]] = v
    if "solid" in p.modules:
        out["solid.segments"] = len(p.modules["solid"].inputs.get("segments") or [])
    return out


def document(design: dict, name: str = "Untitled", created_utc: str = "") -> str:
    """A stored design as a project file without results."""
    import json
    from ..core.appinfo import utc_now
    return json.dumps({"schema_version": design["schema_version"], "project": {"name": name, "created_utc": created_utc or utc_now(), "description": ""}, "settings": {k: v for k, v in design["settings"].items() if v is not None},
                       "modules": {m: {"inputs": v} for m, v in design["modules"].items()}, "results": {}}, ensure_ascii=False)


def of_result(module: str, values: dict | None, upstream: dict | None) -> dict[str, float]:
    """The key results of a run and of the results it stood on."""
    out: dict[str, float] = {}
    for m, v in ((module, values), *((d, x) for d, x in (upstream or {}).items() if d != "_inputs")):
        for path in RESULTS.get(m, ()):
            x = pick(v, path)
            if x is not None:
                out[f"{m}.{path}"] = x
        if m == "opt":
            for part, n in (("rocket", "flights"), ("engine", "points")):
                r = (v or {}).get(part) or {}
                b = r.get("best") or {}
                goal = r.get("goal")
                key = goal.get("key") if isinstance(goal, dict) else goal
                x = _num((b.get("values") or {}).get(key)) if key else None
                if x is not None:
                    out[f"opt.{part}.goal"] = x
                if _num(r.get(n)) is not None:
                    out[f"opt.{part}.flights"] = r[n]
        if m == "cfd":
            out.update(_of_flow(v or {}))
    return out


def _of_flow(v: dict) -> dict[str, float]:
    got = {"thrust_N": pick(v, "exit.thrust_N"), "cd": pick(v, "drag.cd"), "exit_mach": pick(v, "exit.mach"), "iterations": pick(v, "convergence.iterations"), "cells": pick(v, "mesh.cells")}
    return {f"cfd.{k}": x for k, x in got.items() if x is not None}


def motor_of(module: str, values: dict | None, upstream: dict | None) -> str:
    """The motor (or motors) of the configuration that a run used, in words."""
    u = upstream or {}
    for v in ((values or {}).get("configuration"), (u.get("flight") or {}).get("configuration"), ((u.get("design") or {}).get("motors") or {}).get("configuration")):
        if isinstance(v, dict):
            d = [str(x) for x in v.get("designations") or [] if x]
            if d or v.get("name"):
                return " + ".join(dict.fromkeys(d)) or str(v["name"])
    if module == "motor_library":
        cs = (values or {}).get("configurations") or []
        return f"{len(cs)} configuration{'s' if len(cs) != 1 else ''}" if cs else ""
    return ""


def key_inputs(module: str, columns: dict, motor: str) -> list[dict]:
    out = []
    for c in KEY_INPUTS.get(module, ()):
        v = motor if c == "motor" else columns.get(c)
        if v is not None and v != "":
            out.append({"column": c, "label": KEY_NAMES.get(c, label(c)), "value": WORDS.get(v, v) if isinstance(v, str) else v, "kind": None if isinstance(v, str) else kind_of(c)})
    return out


def key_results(module: str, numbers: dict) -> list[dict]:
    """The first numbers of the run's own results, for the table."""
    own = [c for c in numbers if c.split(".")[0] == module]
    return [{"column": c, "label": label(c), "value": numbers[c], "kind": kind_of(c)} for c in own[:SHOWN_RESULTS]]


_PARTS = re.compile(r"([^.\[\]]+)|\[(\d+)\]")
MODULE_WORDS = {"design": "Rocket", "environment": "Launch site", "flight": "Flight", "recovery": "Recovery", "solid": "Solid motor", "hybrid": "Hybrid motor", "liquid": "Liquid engine", "thermo": "Propellants", "nozzle": "Nozzle", "aero": "Aerodynamics",
                "mc": "Monte Carlo", "structures": "Structures", "opt": "Optimise", "cfd": "Flow field", "motor_library": "Motors", "test_data": "Test data"}


def label(column: str) -> str:
    """A column's name for a person: `design.Fins.span_m` is "Rocket › Fins › span"."""
    if column in NAMES:
        m = column.split(".")[0]
        return NAMES[column] if m in ("flight", "mc", "opt") else f"{NAMES[column]} ({MODULE_WORDS.get(m, m).lower()})"
    if column == "solid.segments":
        return "Solid motor › number of segments"
    out = []
    parts = _PARTS.findall(column)
    for k, (name, index) in enumerate(parts):
        if index:
            out[-1] = f"{out[-1]} {int(index) + 1}"
        elif k == 0:
            out.append(MODULE_WORDS.get(name, name))
        else:
            u = unit_of_key(name) if k == len(parts) - 1 or parts[k + 1][1] else None
            leaf = name
            if u:
                leaf = next((name[: -len(s)] for s in _SUFFIXES if name.endswith(s) and len(name) > len(s)), name)
            out.append(leaf.replace("_", " "))
    return " › ".join(out)
