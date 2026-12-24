"""Flight case files in our conventions (FLT-01; PLAN 9, ADR-006).

A case lives in a folder (validation/cases/V-FLT-xx/) with `case.yaml` (JSON text, which is
valid YAML, so no YAML library is needed) and the data files it names (thrust curves, drag
tables, weather files). All values SI; angles in degrees in the file.

Vehicle axis (PLAN 9): x along the rocket axis from the nose tip, positive aft. Positions:
  rocket.cg_m                 centre of mass of the rocket without motor
  rocket.fins[].le_root_m     leading edge of the fin root chord
  rocket.tails[].top_m        forward (larger-radius) end of a tail/boat-tail/transition
  rocket.rail_buttons.upper_m, lower_m
  motor.nozzle_m              nozzle exit plane
  motor.*_fwd_of_nozzle_m     distances forward of the nozzle exit (towards the nose)
Launch: inclination from horizontal (90 = vertical), heading clockwise from North.
Wind levels: height above ground level, speed, direction the wind blows FROM (clockwise from N).

Schema (keys marked ? are optional):
{ id, name, kind: "validation"|"analytic"|"set", source?,
  environment: { latitude_deg, longitude_deg, elevation_m, date_utc?: [y, m, d, h],
                 gravity_m_s2?: number (null = RocketPy's latitude/height model),
                 max_expected_height_m?,
                 atmosphere: {model: "standard"}
                           | {model: "layered", levels: [{z_m, wind_speed_m_s, wind_from_deg}]}
                           | {model: "reanalysis", file, dictionary}
                           | {model: "custom_uv", wind_u_asl_m: [[z, u], ...], wind_v_asl_m: [[z, v], ...]} (T23) },
  launch: { rail_length_m, inclination_deg, heading_deg },
  rocket: { radius_m, mass_kg, cg_m, inertia_kg_m2: [I11, I22, I33],
            drag: { power_off: D, power_on: D }   D = {constant} | {mach_cd: [[M, Cd], ...]} | {file},
            nose?: {length_m, kind}, fins?: [{n, span_m, root_chord_m, tip_chord_m, le_root_m,
            sweep_deg?, body_radius_m?, cant_deg?, airfoil?: {file, unit} (T23)}], tails?: [{top_radius_m, bottom_radius_m,
            length_m, top_m}], rail_buttons?: {upper_m, lower_m, angle_deg},
            parachutes?: [{name, cd_s_m2, trigger: "apogee"|altitude_m, sampling_rate_hz, lag_s,
            noise?: [mean, sd, corr]}],
            air_brakes?: {cd_file, sampling_rate_hz, clamp, override_rocket_drag, controller: {kind: "rocketpy_example",
            deploy_above_agl_m, gain_vz, gain_prev_vz2, max_rate_per_s}} (T23, V-FLT-30) },
  motor: { kind: "solid"|"generic", thrust: {file} | {constant_N}, burn_time_s, nozzle_m,
           dry_mass_kg, dry_inertia_kg_m2, dry_cg_fwd_of_nozzle_m, nozzle_radius_m,
           interpolation?: "linear",
           solid: grains {number, separation_m, density_kg_m3, outer_radius_m,
                  initial_inner_radius_m, initial_height_m, cg_fwd_of_nozzle_m}, throat_radius_m
           generic: propellant_mass_kg, chamber_radius_m, chamber_height_m,
                  chamber_cg_fwd_of_nozzle_m } }
"""

from __future__ import annotations

import copy as _copy
import json
import math
from pathlib import Path

import numpy as np


class CaseError(ValueError):
    pass


def load(folder) -> dict:
    """Read <folder>/case.yaml; remember the folder so data files resolve next to it."""
    folder = Path(folder)
    case = json.loads((folder / "case.yaml").read_text(encoding="utf-8"))
    case["_dir"] = str(folder.resolve())
    validate(case)
    return case


def copy(case: dict) -> dict:
    return _copy.deepcopy(case)


def path(case: dict, name: str) -> str:
    """Absolute path of a data file named in a case."""
    return str(Path(case.get("_dir", ".")) / name)


def validate(case: dict) -> None:
    for k in ("id", "environment", "launch", "rocket", "motor"):
        if k not in case:
            raise CaseError(f"{case.get('id', '?')}: missing '{k}'")
    r, m = case["rocket"], case["motor"]
    if m.get("nozzle_m", -1) <= r.get("cg_m", 0):
        raise CaseError(f"{case['id']}: nozzle must be aft of the rocket CG (x from nose tip, positive aft)")
    if m["kind"] not in ("solid", "generic"):
        raise CaseError(f"{case['id']}: motor kind {m['kind']!r}")
    atm = case["environment"]["atmosphere"]["model"]
    if atm not in ("standard", "layered", "reanalysis", "custom_uv"):
        raise CaseError(f"{case['id']}: atmosphere model {atm!r}")


# ---------------------------------------------------------------------------- data files

def read_thrust(case: dict):
    """(t, F) arrays of the motor thrust curve as our own pipeline reads it.

    .eng (RASP): comment lines start with ';', one header line, then 'time thrust' pairs.
    .csv: 'time,thrust' rows, an optional header line. A point (0, 0) is added when the curve
    starts after t = 0. The curve is cut or zero-extended at burn_time_s, which is how the
    motor's burn time is defined in the case (RocketPy does the same with burn_time)."""
    m = case["motor"]
    tb = float(m["burn_time_s"])
    th = m["thrust"]
    if "constant_N" in th:
        return np.array([0.0, tb]), np.array([float(th["constant_N"])] * 2)
    f = path(case, th["file"])
    pts = []
    if f.lower().endswith(".eng"):
        lines = [ln.split(";")[0].strip() for ln in open(f, encoding="utf-8", errors="ignore")]
        lines = [ln for ln in lines if ln]
        for ln in lines[1:]:
            parts = ln.split()
            if len(parts) >= 2:
                pts.append((float(parts[0]), float(parts[1])))
    else:
        for ln in open(f, encoding="utf-8", errors="ignore"):
            parts = [p.strip() for p in ln.replace(";", ",").split(",")]
            try:
                pts.append((float(parts[0]), float(parts[1])))
            except (ValueError, IndexError):
                continue
    pts.sort()
    if pts[0][0] > 0.0:
        pts.insert(0, (0.0, 0.0))
    t = np.array([p[0] for p in pts])
    F = np.array([p[1] for p in pts])
    if t[-1] > tb:
        Fb = float(np.interp(tb, t, F))
        keep = t < tb
        t, F = np.append(t[keep], tb), np.append(F[keep], Fb)
    elif t[-1] < tb:
        t, F = np.append(t, tb), np.append(F, 0.0)
    return t, F


def read_drag(case: dict, which: str):
    """(mach, cd) arrays for 'power_off' or 'power_on'."""
    d = case["rocket"]["drag"][which]
    if "constant" in d:
        return np.array([0.0, 10.0]), np.array([float(d["constant"])] * 2)
    if "mach_cd" in d:
        a = np.array(d["mach_cd"], dtype=float)
        return a[:, 0], a[:, 1]
    rows = []
    for ln in open(path(case, d["file"]), encoding="utf-8", errors="ignore"):
        parts = [p.strip() for p in ln.split(",")]
        try:
            rows.append((float(parts[0]), float(parts[1])))
        except (ValueError, IndexError):
            continue
    a = np.array(sorted(rows))
    return a[:, 0], a[:, 1]


def propellant_mass(case: dict) -> float:
    m = case["motor"]
    if m["kind"] == "generic":
        return float(m["propellant_mass_kg"])
    g = m["grains"]
    return (g["number"] * g["density_kg_m3"] * math.pi
            * (g["outer_radius_m"] ** 2 - g["initial_inner_radius_m"] ** 2) * g["initial_height_m"])


def effective_rail_length(case: dict) -> float:
    """Rail length minus the nozzle-to-upper-button distance (nozzle at the rail start);
    the rocket leaves the rail when its upper button does (same rule as RocketPy)."""
    L = float(case["launch"]["rail_length_m"])
    rb = case["rocket"].get("rail_buttons")
    if not rb:
        return L
    return L - abs(case["motor"]["nozzle_m"] - rb["upper_m"])
