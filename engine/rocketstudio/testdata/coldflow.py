"""TST-06: cold-flow / water-flow reduction for an injector discharge coefficient, with its uncertainty (TST-07).

Points (dp_Pa, mdot_kg_s) from a flow bench (entered, or from a record's dp and mdot channels) and the orifice area and liquid
density: mdot = Cd A sqrt(2 rho dp). Flow-meter and transducer errors are a fraction of the reading, so each point gives its own
Cd_i = mdot_i / (A sqrt(2 rho dp_i)) and Cd is their mean; standard error s / sqrt(N) with s the sample standard deviation of the
Cd_i; interval Cd +/- t(1 - (1 - level)/2, N - 1) x SE (ADR-020 decision 6). The least-squares line through the origin is
returned beside it as a cross-check, and the residuals per point (the Calibration tab plots them).
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from .errors import TestDataError
from .process import Prepared

MIN_POINTS = 3
LEVEL = 0.95
METHOD = "mean of the per-point Cd = mdot / (A sqrt(2 rho dp)), standard error s/sqrt(N); Student t interval"


def fit_cd(points: Sequence[Mapping[str, Any]], area_m2: float, density_kg_m3: float, level: float = LEVEL) -> dict[str, Any]:
    from scipy.stats import t as student_t
    for k, v in (("area_m2", area_m2), ("density_kg_m3", density_kg_m3)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise TestDataError("BAD_COLDFLOW", f"{k} must be a positive number", field=f"coldflow.{k}")
    try:
        dp = np.array([float(p["dp_Pa"]) for p in points])
        y = np.array([float(p["mdot_kg_s"]) for p in points])
    except (KeyError, TypeError, ValueError):
        raise TestDataError("BAD_COLDFLOW", "each point needs dp_Pa and mdot_kg_s numbers", field="coldflow.points") from None
    if len(dp) < MIN_POINTS:
        raise TestDataError("TOO_FEW_POINTS", f"{len(dp)} points (at least {MIN_POINTS})", field="coldflow.points")
    if not (np.all(np.isfinite(dp)) and np.all(np.isfinite(y)) and np.all(dp > 0) and np.all(y >= 0)):
        raise TestDataError("BAD_COLDFLOW", "pressure drops must be positive and flows non-negative", field="coldflow.points")
    x = area_m2 * np.sqrt(2.0 * density_kg_m3 * dp)
    cdi = y / x
    n = len(x)
    dof = n - 1
    cd = float(np.mean(cdi))
    se = float(np.std(cdi, ddof=1) / math.sqrt(n))
    tq = float(student_t.ppf(1.0 - (1.0 - level) / 2.0, dof))
    cd_lsq = float(np.sum(x * y) / np.sum(x * x))
    r = y - cd * x
    rec = {"id": "cd", "value": cd, "std_error": se, "ci_low": cd - tq * se, "ci_high": cd + tq * se, "level": level, "unit": "1",
           "method": METHOD, "points": n, "dof": dof, "model": "cd_orifice"}
    return {"parameters": [rec], "residuals": [{"dp_Pa": float(a), "mdot_kg_s": float(b), "fit_kg_s": float(cd * c), "residual_kg_s": float(d)}
                                               for a, b, c, d in zip(dp, y, x, r)],
            "area_m2": float(area_m2), "density_kg_m3": float(density_kg_m3), "rms_kg_s": math.sqrt(float(np.mean(r * r))),
            "cd_least_squares": cd_lsq, "cd_spread": [float(np.min(cdi)), float(np.max(cdi))]}


EDGE = 0.10


def points_from_record(p: Prepared, max_points: int = 400) -> list[dict[str, float]]:
    """Samples of a flow-bench record (dp and mdot channels) inside the flow window, its first and last 10 % left out (valve
    transients), unfiltered: a low-pass filter across a valve step would bias Cd through the square root of dp."""
    for q in ("dp", "mdot"):
        if q not in p.raw:
            raise TestDataError("NO_CHANNEL", f"a cold-flow record needs a {q} channel", field="channels")
    span = p.end_s - p.start_s
    dp, md = p.raw["dp"], p.raw["mdot"]
    m = (p.t >= p.start_s + EDGE * span) & (p.t <= p.end_s - EDGE * span) & (dp > 0) & (md >= 0)
    idx = np.nonzero(m)[0]
    if len(idx) > max_points:
        idx = idx[:: int(math.ceil(len(idx) / max_points))]
    return [{"dp_Pa": float(dp[i]), "mdot_kg_s": float(md[i])} for i in idx]
