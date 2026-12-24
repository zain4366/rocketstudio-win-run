"""STR-09 (T14): shear pins sized both ways: the joint holds under the drag and coast loads, and the ejection charge
separates it, each with a design factor.

A pin's single-shear strength S (data/recovery/shear_pins.json, with its source) varies with temperature and moisture; the
environmental factors bracket it (Nakka, Appendix G Example 1: 0.74 at 30 C half-damp, 1.38 at -25 C dry). The joint holds
with N pins when N f_min S >= SF_hold F_hold, and the charge separates it when F_eject >= SF_sep N f_max S. So

    N_min = ceil(SF_hold F_hold / (f_min S)),   N_max = floor(F_eject / (SF_sep f_max S))

and the joint is feasible when N_min <= N_max (at least one pin). The count proposed is N_min (the most separation margin);
a joint with no such count is flagged and given no count: a bigger charge (more F_eject) or a different pin is needed.
Design factors default to 2 (Nakka Appendix G: 1.5 to 2 for the main joint, 2 or more for the apogee tether). Friction in
the coupler is left out (it adds to the hold and takes from the separation margin): ground-test every joint.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache

HOLD_FACTOR = 2.0
SEP_FACTOR = 2.0


@lru_cache(maxsize=1)
def _data() -> dict:
    from ..core.appinfo import data_dir
    return json.loads((data_dir() / "recovery" / "shear_pins.json").read_text(encoding="utf-8"))


def load_pins() -> list[dict]:
    """The pin library: [{id, label, single_shear_N, source}]."""
    return [dict(p) for p in _data()["pins"]]


def env_factors() -> tuple[float, float]:
    e = _data()["env_factor"]
    return float(e["min"]), float(e["max"])


def pin(pin_id: str) -> dict | None:
    return next((p for p in load_pins() if p["id"] == pin_id), None)


def size_joint(hold_load_N: float, eject_force_N: float, pin_N: float, f_min: float, f_max: float, hold_factor: float = HOLD_FACTOR,
               sep_factor: float = SEP_FACTOR, count: int | None = None) -> dict:
    """STR-09: pin counts that hold and that separate, and the margins of the count used (`count`, else N_min)."""
    lo, hi = f_min * pin_N, f_max * pin_N
    if lo <= 0 or hi <= 0:
        return {"feasible": False, "count": None, "n_min": None, "n_max": None, "why": "the pin has no strength", "hold_factor": hold_factor,
                "sep_factor": sep_factor, "hold_margin": None, "sep_margin": None}
    n_min = max(1, math.ceil(hold_factor * max(hold_load_N, 0.0) / lo - 1e-12))
    n_max = math.floor(eject_force_N / (sep_factor * hi) + 1e-12)
    feasible = n_min <= n_max
    out = {"n_min": n_min, "n_max": n_max, "hold_factor": hold_factor, "sep_factor": sep_factor, "pin_N": pin_N, "f_min": f_min, "f_max": f_max,
           "hold_load_N": hold_load_N, "eject_force_N": eject_force_N}
    if count is not None:
        n = int(count)
        hold_m = n * lo / hold_load_N if hold_load_N > 0 else math.inf
        sep_m = eject_force_N / (n * hi) if n > 0 else math.inf
        ok = hold_m >= hold_factor and sep_m >= sep_factor
        why = "" if ok else ("too few pins to hold" if hold_m < hold_factor else "too many pins for the charge to separate")
        out.update(feasible=ok, count=n, chosen=True, hold_margin=hold_m, sep_margin=sep_m, why=why, possible=feasible)
        return out
    if not feasible:
        why = (f"no pin count works: holding needs at least {n_min}, the charge separates at most {n_max}; "
               "use a bigger charge, a weaker pin or a longer bay")
        out.update(feasible=False, count=None, chosen=False, hold_margin=None, sep_margin=None, why=why, possible=False)
        return out
    hold_m = n_min * lo / hold_load_N if hold_load_N > 0 else math.inf
    sep_m = eject_force_N / (n_min * hi)
    out.update(feasible=True, count=n_min, chosen=False, hold_margin=hold_m, sep_margin=sep_m, why="", possible=True)
    return out
