"""SOL-04, SOL-11: burn-rate laws. r = a p^n by pressure range, with the temperature
sensitivity of burn rate at constant pressure, sigma_p:

    r(p, T) = a_i p^(n_i) exp(sigma_p (T - T_ref))        for p_min_i <= p < p_max_i   (SI: m/s, Pa)

Below the lowest range the lowest range is used, above the highest the highest, and the result
says so (the law is then outside its data). pi_K = sigma_p / (1 - n) is the sensitivity of
chamber pressure at constant Kn (Sutton and Biblarz, Rocket Propulsion Elements, the section on
burning rate relation with temperature: definitions of sigma_p and pi_K).

Laws are library data (T7 carry-over): data/propellants/burn_rates.json holds performance data
only, each record with a source, under the PRP-07 guard of rocketstudio.propellants.library. A
project may also carry its own ranges (measured or from a supplier), with a source text.

Quasi-steady pressure for a given X = Kn rho c* exp(sigma_p dT): each range gives
p_i = (X a_i)^(1 / (1 - n_i)); the answer is the p_i that lies in its own range (R. Nakka,
"Solid Rocket Motor Theory - Chamber Pressure", worked example 8, does exactly this by hand).
With several self-consistent ranges (a plateau or mesa law) the one nearest the previous pressure
is taken; with none (a law that is not continuous across a range boundary) the nearest range
boundary is used and the result is flagged.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..core.appinfo import data_dir

SCHEMA = "rocketstudio.burn-rates/1"
FILE = "burn_rates.json"
T_REF_DEFAULT_K = 293.0
MAX_RANGES = 24


class BurnRateError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


@dataclass(frozen=True)
class Range:
    p_min: float
    p_max: float
    a: float          # m/s/Pa^n
    n: float


@dataclass
class BurnRateLaw:
    ranges: tuple[Range, ...]
    sigma_p: float = 0.0            # 1/K
    T_ref: float = T_REF_DEFAULT_K
    source: str = ""
    law_id: str = ""
    sigma_given: bool = False
    notes: list[str] = field(default_factory=list)
    verified: tuple = ()            # per range: checked against the source text (library records); empty for entered laws

    def index(self, p: float) -> int:
        for i, r in enumerate(self.ranges):
            if r.p_min <= p < r.p_max:
                return i
        return 0 if p < self.ranges[0].p_min else len(self.ranges) - 1

    def in_data(self, p: float) -> bool:
        return self.ranges[0].p_min <= p <= self.ranges[-1].p_max

    def temperature_factor(self, T: float) -> float:
        return math.exp(self.sigma_p * (T - self.T_ref))

    def rate(self, p: float, T: float | None = None) -> float:
        if p <= 0.0:
            return 0.0
        r = self.ranges[self.index(p)]
        return r.a * p ** r.n * (1.0 if T is None else self.temperature_factor(T))

    def exponent(self, p: float) -> float:
        return self.ranges[self.index(p)].n

    def pi_k(self, p: float) -> float:
        return self.sigma_p / (1.0 - self.exponent(p))

    def steady_pressure(self, x: float, p_prev: float | None = None) -> tuple[float, int, bool]:
        """Pressure with p = x a p^n, x = Kn rho c* exp(sigma_p dT). Returns (p, range index,
        consistent): consistent is False when no range contains its own solution."""
        if x <= 0.0:
            return 0.0, 0, True
        last = len(self.ranges) - 1
        cands: list[tuple[float, int]] = []
        best: tuple[float, float, int] | None = None
        for i, r in enumerate(self.ranges):
            p = (x * r.a) ** (1.0 / (1.0 - r.n))
            lo = 0.0 if i == 0 else r.p_min
            hi = math.inf if i == last else r.p_max
            if lo <= p < hi:
                cands.append((p, i))
            else:
                bound = r.p_min if p < r.p_min else r.p_max
                miss = abs(math.log(max(p, 1e-300) / bound))
                if best is None or miss < best[0]:
                    best = (miss, bound, i)
        if cands:
            if p_prev is not None and p_prev > 0 and len(cands) > 1:
                p, i = min(cands, key=lambda c: abs(math.log(c[0] / p_prev)))
            else:
                p, i = min(cands)
            return p, i, True
        assert best is not None
        return best[1], best[2], False

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.law_id, "source": self.source, "sigma_p_per_K": self.sigma_p if self.sigma_given else None,
                "T_ref_K": self.T_ref,
                "ranges": [{"p_min_Pa": r.p_min, "p_max_Pa": r.p_max, "a_m_s_Pa_n": r.a, "n": r.n,
                            "verified": self.verified[i] if i < len(self.verified) else None}
                           for i, r in enumerate(self.ranges)]}


def _num(x: Any, field_: str, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
        raise BurnRateError("BAD_VALUE", f"{field_} must be a finite number", field=field_)
    v = float(x)
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise BurnRateError("BAD_VALUE", f"{field_} = {v:g} is outside {lo:g} to {hi:g}", field=field_)
    return v


def make_law(ranges: Sequence[Mapping[str, Any]], *, sigma_p: float | None = None, T_ref: float | None = None,
             source: str = "", law_id: str = "", field_: str = "propellant.burn_rate") -> BurnRateLaw:
    """Validated law from range records {p_min_Pa, p_max_Pa, a_m_s_Pa_n, n}."""
    if not isinstance(ranges, (list, tuple)) or not ranges:
        raise BurnRateError("MISSING_FIELD", "the burn-rate law needs at least one pressure range", field=f"{field_}.ranges")
    if len(ranges) > MAX_RANGES:
        raise BurnRateError("BAD_VALUE", f"at most {MAX_RANGES} pressure ranges", field=f"{field_}.ranges")
    out = []
    for i, r in enumerate(ranges):
        if not isinstance(r, Mapping):
            raise BurnRateError("BAD_VALUE", "a pressure range must be an object", field=f"{field_}.ranges[{i}]")
        f = f"{field_}.ranges[{i}]"
        rng = Range(_num(r.get("p_min_Pa"), f + ".p_min_Pa", 0.0, 1e9), _num(r.get("p_max_Pa"), f + ".p_max_Pa", 0.0, 1e9),
                    _num(r.get("a_m_s_Pa_n"), f + ".a_m_s_Pa_n", 1e-30, 1e3), _num(r.get("n"), f + ".n", -0.99, 0.99))
        if not rng.p_max > rng.p_min:
            raise BurnRateError("BAD_VALUE", "p_max_Pa must be above p_min_Pa", field=f + ".p_max_Pa")
        out.append(rng)
    out.sort(key=lambda r: r.p_min)
    notes = []
    for a, b in zip(out, out[1:]):
        if b.p_min < a.p_max * (1 - 1e-9):
            raise BurnRateError("RANGES_OVERLAP", f"pressure ranges overlap at {b.p_min:g} Pa", field=f"{field_}.ranges")
        if b.p_min > a.p_max * (1 + 1e-9):
            notes.append(f"burn-rate law has a gap between {a.p_max:.4g} and {b.p_min:.4g} Pa")
    sig = 0.0 if sigma_p is None else _num(sigma_p, f"{field_}.sigma_p_per_K", -0.05, 0.05)
    tref = T_REF_DEFAULT_K if T_ref is None else _num(T_ref, f"{field_}.T_ref_K", 100.0, 500.0)
    return BurnRateLaw(tuple(out), sig, tref, str(source or ""), str(law_id or ""), sigma_p is not None, notes)


@lru_cache(maxsize=4)
def _library(path: str) -> dict[str, dict]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    from ..propellants.library import LibraryError, prp07_violations
    v = prp07_violations(doc)
    if v:
        raise LibraryError("PRP07", "the burn-rate library holds a field that is not performance data", why=v[0])
    return {r["id"]: r for r in doc.get("burn_rates", [])}


def library(path: str | Path | None = None) -> dict[str, dict]:
    """Bundled burn-rate records by id (PRP-07 guard applied on load)."""
    return _library(str(path or data_dir() / "propellants" / FILE))


def from_library(law_id: str, sigma_p: float | None = None, T_ref: float | None = None) -> BurnRateLaw:
    rec = library().get(law_id)
    if rec is None:
        raise BurnRateError("UNKNOWN_BURN_RATE", f"no burn-rate record {law_id!r} in the library",
                            fix="one of: " + ", ".join(sorted(library())), field="propellant.burn_rate.library_id")
    if rec.get("status") == "unavailable":
        raise BurnRateError("BURN_RATE_UNAVAILABLE", f"the library has no burn-rate law for {rec.get('name', law_id)}",
                            why=str(rec.get("reason", "")), fix="enter measured or supplier values (a, n by pressure range) "
                            "with their source", field="propellant.burn_rate")
    law = make_law(rec["ranges"], sigma_p=sigma_p if sigma_p is not None else rec.get("sigma_p_per_K"),
                   T_ref=T_ref if T_ref is not None else rec.get("T_ref_K"), source=str(rec.get("source", "")), law_id=law_id)
    law.verified = tuple(bool(r.get("verified")) for r in rec["ranges"])
    unverified = sum(1 for r in rec["ranges"] if not r.get("verified"))
    if unverified:
        law.notes.append(f"burn-rate record {law_id}: {unverified} of {len(rec['ranges'])} pressure ranges are not yet "
                         "checked against the source table")
    return law
