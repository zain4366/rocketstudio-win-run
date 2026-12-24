"""SOL-07 / STR-03 (case part): motor case wall check and closure retention screening.

Case wall, at the design pressure p (peak chamber pressure of the hot-grain curve, SOL-11):
  thin wall     hoop stress  sigma_h = p r_i / t   (r_i inner radius, t wall thickness)
                axial stress sigma_a = p r_i / (2 t)   (closed ends carried by the wall)
  thick wall    Lame: sigma_h,max = p (r_o^2 + r_i^2) / (r_o^2 - r_i^2); shown beside the thin-wall
                value and used for the safety factor when t / r_i > 0.1
  safety factors  yield: S_y / sigma_h;  burst: S_u / sigma_h;  burst pressure = S_u t / r_i
  state         "ok" at or above the target (default 2.0), "below-target" under it, "warn" under
                the warning level (default 1.5) (PLAN 8.4). The governing factor is the yield one.
Material strengths are entered with the case (data/materials.json is filled in T11); a
temperature knock-down factor may be given for a hot case.

Retention screening (label ESTIMATE: single-load-path hand formulas, no stress concentration,
no thread or groove detail). Closure force F = p pi D_i^2 / 4.
  radial bolts  bolt shear        tau = F / (n pi d_minor^2 / 4)            vs bolt shear strength
                case bearing      sigma = F / (n d t)                       vs case bearing strength
                case tear-out     tau = F / (n 2 e t)   (e edge distance)   vs case shear strength
                net section       sigma = F / ((pi D_m - n d) t)            vs case yield
  snap ring     ring shear        tau = F / (pi D_i t_ring)                 vs ring shear strength
                groove bearing    sigma = F / (pi (D_i + h) h)   (h groove depth)  vs case bearing strength
                case shear-out    tau = F / (pi (D_i + 2 h) e)   (e groove to case end)  vs case shear strength
Defaults when a strength is not entered: shear = 0.577 x yield (distortion energy), bearing =
1.5 x yield. These are the usual textbook checks for joints loaded in shear (Budynas and
Nisbett, Shigley's Mechanical Engineering Design, chapter on screws and fasteners, joints
loaded in shear: fastener shear, bearing, tear-out, net-section tension); formulas written from
memory of the text, to be checked against it before use beyond screening.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

SF_TARGET = 2.0        # PLAN 8.4
SF_WARN = 1.5
THICK_WALL_RATIO = 0.1
SHEAR_FROM_YIELD = 0.577
BEARING_FROM_YIELD = 1.5
RETENTION_SOURCE = ("Budynas and Nisbett, Shigley's Mechanical Engineering Design, joints loaded in shear (fastener shear, "
                    "bearing, tear-out, net section); written from memory of the text, not yet checked against it")


class CaseError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


def state(sf: float, target: float = SF_TARGET, warn: float = SF_WARN) -> str:
    if sf < warn:
        return "warn"
    return "ok" if sf >= target else "below-target"


def _pos(d: Mapping[str, Any], key: str, field: str, default: float | None = None) -> float:
    v = d.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
        raise CaseError("BAD_VALUE", f"{field}.{key} must be a positive number", field=f"{field}.{key}")
    return float(v)


def _row(name: str, formula: str, stress: float, allow: float, allow_name: str) -> dict[str, Any]:
    return {"name": name, "formula": formula, "stress_Pa": stress, "allowable_Pa": allow, "allowable": allow_name,
            "safety_factor": allow / stress if stress > 0 else math.inf}


def retention(ret: Mapping[str, Any], p: float, Di: float, t: float, Sy: float, Su: float, target: float, warn: float) -> dict:
    """Bolt or snap-ring retention screening at pressure p (see the module text)."""
    kind = ret.get("type")
    F = p * math.pi * Di * Di / 4.0
    shear_case = float(ret.get("case_shear_strength_Pa") or SHEAR_FROM_YIELD * Sy)
    bearing_case = float(ret.get("case_bearing_strength_Pa") or BEARING_FROM_YIELD * Sy)
    assumed = [k for k, given in (("case shear strength = 0.577 x yield", ret.get("case_shear_strength_Pa")),
                                  ("case bearing strength = 1.5 x yield", ret.get("case_bearing_strength_Pa"))) if not given]
    f = "case.retention"
    if kind == "bolts":
        n = ret.get("count")
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            raise CaseError("BAD_VALUE", "retention.count must be a whole number of bolts", field=f + ".count")
        d = _pos(ret, "bolt_diameter_m", f)
        dm = _pos(ret, "bolt_minor_diameter_m", f, default=d)
        e = _pos(ret, "edge_distance_m", f)
        tau_b = _pos(ret, "bolt_shear_strength_Pa", f)
        net = (math.pi * (Di + t) - n * d) * t
        if net <= 0:
            raise CaseError("BAD_VALUE", "the bolt holes remove the whole case section", field=f + ".count")
        checks = [
            _row("bolt shear", "F / (n pi d_minor^2 / 4)", F / (n * math.pi * dm * dm / 4.0), tau_b, "bolt shear strength"),
            _row("case bearing", "F / (n d t)", F / (n * d * t), bearing_case, "case bearing strength"),
            _row("case tear-out", "F / (n 2 e t)", F / (n * 2.0 * e * t), shear_case, "case shear strength"),
            _row("net section", "F / ((pi D_m - n d) t)", F / net, Sy, "case yield strength"),
        ]
    elif kind == "snap_ring":
        tr = _pos(ret, "ring_thickness_m", f)
        h = _pos(ret, "groove_depth_m", f)
        e = _pos(ret, "edge_distance_m", f)
        tau_r = _pos(ret, "ring_shear_strength_Pa", f)
        if h >= t:
            raise CaseError("BAD_VALUE", "the groove is as deep as the case wall", field=f + ".groove_depth_m")
        checks = [
            _row("ring shear", "F / (pi D_i t_ring)", F / (math.pi * Di * tr), tau_r, "ring shear strength"),
            _row("groove bearing", "F / (pi (D_i + h) h)", F / (math.pi * (Di + h) * h), bearing_case, "case bearing strength"),
            _row("case shear-out", "F / (pi (D_i + 2 h) e)", F / (math.pi * (Di + 2.0 * h) * e), shear_case, "case shear strength"),
        ]
    else:
        raise CaseError("BAD_VALUE", "retention.type must be 'bolts' or 'snap_ring'", field=f + ".type")
    for c in checks:
        c["state"] = state(c["safety_factor"], target, warn)
    worst = min(checks, key=lambda c: c["safety_factor"])
    return {"type": kind, "label": "ESTIMATE", "closure_force_N": F, "checks": checks, "governing": worst["name"],
            "safety_factor": worst["safety_factor"], "state": worst["state"], "assumed": assumed, "source": RETENTION_SOURCE}


def check(case: Mapping[str, Any], p: float, pressure_from: str = "hot") -> dict[str, Any]:
    """Case wall check at pressure p (Pa), with retention screening when `case.retention` is given."""
    f = "case"
    Di = _pos(case, "inner_diameter_m", f)
    t = _pos(case, "wall_thickness_m", f)
    k = float(case.get("strength_factor", 1.0) or 1.0)
    if not 0.0 < k <= 1.0:
        raise CaseError("BAD_VALUE", "case.strength_factor must be above 0 and at most 1", field="case.strength_factor")
    Sy = _pos(case, "yield_strength_Pa", f) * k
    Su = _pos(case, "ultimate_strength_Pa", f) * k
    target = float(case.get("sf_target", SF_TARGET))
    warn = float(case.get("sf_warn", SF_WARN))
    ri, ro = 0.5 * Di, 0.5 * Di + t
    hoop_thin = p * ri / t
    hoop_lame = p * (ro * ro + ri * ri) / (ro * ro - ri * ri)
    thick = t / ri > THICK_WALL_RATIO
    hoop = hoop_lame if thick else hoop_thin
    axial = p * ri / (2.0 * t)
    sf_y, sf_u = Sy / hoop, Su / hoop
    out = {
        "design_pressure_Pa": p, "pressure_from": pressure_from, "material": str(case.get("material", "")),
        "inner_radius_m": ri, "wall_thickness_m": t, "wall_model": "thick wall (Lame)" if thick else "thin wall",
        "hoop_stress_Pa": hoop, "hoop_stress_thin_wall_Pa": hoop_thin, "hoop_stress_lame_Pa": hoop_lame,
        "axial_stress_Pa": axial, "von_mises_Pa": math.sqrt(hoop * hoop - hoop * axial + axial * axial),
        "yield_strength_Pa": Sy, "ultimate_strength_Pa": Su, "strength_factor": k,
        "safety_factor_yield": sf_y, "safety_factor_burst": sf_u, "burst_pressure_Pa": Su * t / ri,
        "sf_target": target, "sf_warn": warn, "state": state(sf_y, target, warn),
        "formulas": {"hoop_thin_wall": "p r_i / t", "hoop_lame": "p (r_o^2 + r_i^2) / (r_o^2 - r_i^2)",
                     "axial": "p r_i / (2 t)", "burst_pressure": "S_u t / r_i"},
        "input_sources": {"material strengths": "user input (case)", "design pressure": f"peak chamber pressure, {pressure_from} grain"},
    }
    if case.get("retention"):
        out["retention"] = retention(case["retention"], p, Di, t, Sy, Su, target, warn)
    return out
