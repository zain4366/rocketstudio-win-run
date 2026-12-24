"""Hybrid fuel regression (HYB-03; RQ15; ADR-019 decision 4): r = a Gox^n, a law library with tested ranges, custom laws, curves.

Library: data/regression_laws.json (V-HYB-06). Every record: id, name, oxidizer, fuel, a and n as published with their units,
a_si (r in m/s with Gox in kg/(m2 s)), the tested Gox range in kg/(m2 s), the test conditions and a full citation. A custom law
(project inputs) passes the same validation (`validate_law`).

Port model: one circular port of radius R, uniform along the grain length; Gox = mdot_ox / (pi R^2); dR/dt = r; fuel flow
rho_f 2 pi R L r. Closed form for constant oxidizer flow (V-HYB-01): R(t) = [R0^(2n+1) + (2n+1) a (mdot_ox/pi)^n t]^(1/(2n+1)).
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from ..core.appinfo import data_dir

LAW_FIELDS = ("id", "oxidizer", "fuel", "a", "n", "units", "a_si", "gox_min_kg_m2s", "gox_max_kg_m2s", "conditions", "source")
UNITS = {"mm/s, Gox in g/cm2-s": lambda a, n: 1e-3 * a * 10.0 ** (-n),
         "mm/s, Gox in kg/m2-s": lambda a, n: 1e-3 * a,
         "m/s, Gox in kg/m2-s": lambda a, n: a,
         "in/s, Gox in lbm/in2-s": lambda a, n: 0.0254 * a * (1.0 / 703.0696) ** n}
OXIDIZERS = ("N2O", "GOX", "LOX", "H2O2")
CURVE_POINTS = 60


class RegressionError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def _num(rec: Mapping[str, Any], k: str, positive: bool = True) -> float:
    try:
        v = float(rec[k])
    except (KeyError, TypeError, ValueError):
        raise RegressionError("LAW_FIELD", f"law {rec.get('id')!r}: {k} is missing or not a number", field=k) from None
    if not math.isfinite(v) or (positive and v <= 0):
        raise RegressionError("LAW_FIELD", f"law {rec.get('id')!r}: {k} must be a positive finite number", field=k)
    return v


def validate_law(rec: Mapping[str, Any]) -> dict[str, Any]:
    """A law record with every field present and consistent (library and custom laws alike)."""
    if not isinstance(rec, Mapping):
        raise RegressionError("LAW_RECORD", "a regression law must be an object", field="law")
    out = {k: rec.get(k) for k in LAW_FIELDS}
    out["name"] = str(rec.get("name") or rec.get("id") or "")
    for k in ("id", "fuel", "units", "conditions", "source"):
        if not isinstance(rec.get(k), str) or not rec[k].strip():
            raise RegressionError("LAW_FIELD", f"law {rec.get('id')!r}: {k} is required", field=k)
    if rec.get("oxidizer") not in OXIDIZERS:
        raise RegressionError("LAW_FIELD", f"law {rec.get('id')!r}: oxidizer must be one of {', '.join(OXIDIZERS)}", field="oxidizer")
    if len(str(rec["source"]).strip()) < 40:
        raise RegressionError("LAW_SOURCE", f"law {rec['id']!r}: the source must be a full citation (authors, title, where, year)",
                              field="source")
    a, n = _num(rec, "a"), _num(rec, "n")
    if not (0.0 < n < 1.5):
        raise RegressionError("LAW_FIELD", f"law {rec['id']!r}: n = {n} is outside 0 < n < 1.5", field="n")
    conv = UNITS.get(rec["units"])
    if conv is None:
        raise RegressionError("LAW_UNITS", f"law {rec['id']!r}: units {rec['units']!r} unknown", fix="one of: " + "; ".join(UNITS),
                              field="units")
    a_si = conv(a, n)
    if rec.get("a_si") is not None and abs(float(rec["a_si"]) - a_si) > 1e-12 * a_si:
        raise RegressionError("LAW_UNITS", f"law {rec['id']!r}: a_si {rec['a_si']} does not match a and the units ({a_si:.12g})",
                              field="a_si")
    lo, hi = _num(rec, "gox_min_kg_m2s"), _num(rec, "gox_max_kg_m2s")
    if not lo < hi:
        raise RegressionError("LAW_RANGE", f"law {rec['id']!r}: tested range {lo}..{hi} kg/m2s is empty", field="gox_min_kg_m2s")
    out.update(a=a, n=n, a_si=a_si, gox_min_kg_m2s=lo, gox_max_kg_m2s=hi, oxidizer=rec["oxidizer"])
    return out


@lru_cache(maxsize=2)
def _library(path: str) -> tuple[dict, ...]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    recs = tuple(validate_law(r) for r in d.get("records") or [])
    ids = [r["id"] for r in recs]
    if len(set(ids)) != len(ids):
        raise RegressionError("LAW_DUPLICATE", "duplicate law id in data/regression_laws.json")
    return recs


def library(path: str | Path | None = None) -> list[dict]:
    return [dict(r) for r in _library(str(path or data_dir() / "regression_laws.json"))]


def find(law_id: str) -> dict:
    for r in library():
        if r["id"] == law_id:
            return r
    raise RegressionError("UNKNOWN_LAW", f"no regression law {law_id!r} in the library", fix="one of: " + ", ".join(r["id"] for r in library()),
                          field="regression.law_id")


def resolve(spec: Mapping[str, Any]) -> dict:
    """The law a motor uses: {law_id} from the library or {custom: {...}} validated."""
    if spec.get("custom") is not None:
        return dict(validate_law(spec["custom"]), custom=True)
    if spec.get("law_id"):
        return dict(find(str(spec["law_id"])), custom=False)
    raise RegressionError("LAW_SPEC", "give regression.law_id or regression.custom", field="regression")


def rate(law: Mapping[str, Any], gox: float) -> float:
    return law["a_si"] * gox ** law["n"] if gox > 0 else 0.0


def in_range(law: Mapping[str, Any], gox: float) -> bool:
    return law["gox_min_kg_m2s"] <= gox <= law["gox_max_kg_m2s"]


def law_curve(law_id_or_law: str | Mapping[str, Any], points: int = CURVE_POINTS) -> dict[str, Any]:
    """The law over its tested range (log-spaced Gox), as data for T20's plot."""
    law = find(law_id_or_law) if isinstance(law_id_or_law, str) else validate_law(law_id_or_law)
    lo, hi = law["gox_min_kg_m2s"], law["gox_max_kg_m2s"]
    g = [lo * (hi / lo) ** (i / (points - 1)) for i in range(points)]
    return {"id": law["id"], "name": law.get("name"), "oxidizer": law["oxidizer"], "fuel": law["fuel"],
            "gox_kg_m2s": g, "r_m_s": [rate(law, x) for x in g], "range_kg_m2s": [lo, hi], "a_si": law["a_si"], "n": law["n"],
            "source": law["source"], "conditions": law["conditions"]}


def closed_form_radius(law: Mapping[str, Any], R0: float, mdot_ox: float, t: float) -> float:
    n, a = law["n"], law["a_si"]
    k = 2.0 * n + 1.0
    return (R0 ** k + k * a * (mdot_ox / math.pi) ** n * t) ** (1.0 / k)


def closed_form_R0(law: Mapping[str, Any], R_end: float, mdot_ox: float, t: float) -> float | None:
    """Initial radius that reaches R_end after t at constant oxidizer flow (None if impossible)."""
    n, a = law["n"], law["a_si"]
    k = 2.0 * n + 1.0
    v = R_end ** k - k * a * (mdot_ox / math.pi) ** n * t
    return v ** (1.0 / k) if v > 0 else None


class RangeTracker:
    """Where the run's Gox left the law's tested range (W1; PLAN 8.13 OUTSIDE VALIDATED RANGE)."""

    def __init__(self, law: Mapping[str, Any]):
        self.law = law
        self.spans: list[list[float]] = []
        self.gmin, self.gmax = math.inf, 0.0
        self._open: float | None = None
        self._last_t = 0.0

    def add(self, t: float, gox: float) -> None:
        if gox <= 0:
            return
        self.gmin, self.gmax = min(self.gmin, gox), max(self.gmax, gox)
        out = not in_range(self.law, gox)
        if out and self._open is None:
            self._open = t
        elif not out and self._open is not None:
            self.spans.append([self._open, t])
            self._open = None
        self._last_t = t

    def close(self) -> None:
        if self._open is not None:
            self.spans.append([self._open, self._last_t])
            self._open = None

    @property
    def outside(self) -> bool:
        return bool(self.spans)

    def warning(self) -> str | None:
        if not self.outside:
            return None
        lo, hi = self.law["gox_min_kg_m2s"], self.law["gox_max_kg_m2s"]
        spans = ", ".join(f"{a:.3f}-{b:.3f} s" for a, b in self.spans[:4])
        return (f"oxidizer flux {self.gmin:.4g}-{self.gmax:.4g} kg/m2s leaves the tested range of law {self.law['id']} "
                f"({lo:g}-{hi:g} kg/m2s) during {spans}: the regression rate there is an extrapolation (OUTSIDE VALIDATED RANGE)")

    def as_dict(self) -> dict[str, Any]:
        return {"law": self.law["id"], "range_kg_m2s": [self.law["gox_min_kg_m2s"], self.law["gox_max_kg_m2s"]],
                "gox_run_kg_m2s": [self.gmin if math.isfinite(self.gmin) else None, self.gmax or None],
                "outside_spans_s": self.spans, "outside": self.outside}
