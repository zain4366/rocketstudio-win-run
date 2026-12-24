"""MC-04 (T21; ADR-021 decision 1): variance-based global sensitivity, Sobol first-order and total indices.

Design (Saltelli 2002 / 2010): two independent sample matrices A and B of N base rows, and for every input group g the matrix
A_B^g = A with group g's columns taken from B. N (k + 2) model runs for k groups.

Estimators (Saltelli et al. 2010, Computer Physics Communications 181, 259-270, Table 2 (b) and (f)):
  first order   S_g  = mean( f(B) (f(A_B^g) - f(A)) ) / V          (Saltelli 2010)
  total         ST_g = mean( (f(A) - f(A_B^g))^2 ) / (2 V)          (Jansen 1999)
  V             the variance of f(A) and f(B) pooled (2N values, ddof 1)
The outputs are centred on the pooled mean of f(A) and f(B) first. Sobol indices do not change when a constant is added to f, but the
first-order estimator's scatter grows with mean / sd: an apogee of 1427 m with sd 63 m, N = 128, scattered by about 2 on an index that
lies between 0 and 1; centred, by less than 0.1 (Owen 2013, ACM TOMACS 23(2) 11; SALib's analyze.sobol normalises its outputs too).
Intervals: percentile bootstrap over the base rows (B resamples, one seeded PCG64 stream), level 0.95 by default.
Interactions: with independent groups the variance shares of every group and every combination of groups sum to 1 (Hoeffding-Sobol),
sum(S_g) leaves the combinations out and sum(ST_g) counts each of them at least twice. So their share I is 1 - sum(S_g), and never more
than sum(ST_g) - 1. The second is the one to read at a small N: the total estimator scatters far less than the first-order one.

An input group is one Monte Carlo parameter (a per-layer wind or a per-device parameter is one group with all its items), or the
union of parameters joined by a non-zero correlation (Sobol indices are defined for independent groups; ADR-021 decision 1).

The Ishigami function (V-MC-01) is here too: verify_T21 E1 checks the estimators on it.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any, Sequence

import numpy as np

LEVEL = 0.95
BOOTSTRAP = 1000
ESTIMATORS = ("first order: Saltelli et al. 2010 (Table 2 b); total: Jansen 1999 (Table 2 f); outputs centred on their mean; "
              "percentile bootstrap intervals")
ISHIGAMI_A, ISHIGAMI_B = 7.0, 0.1


def _gen(seed: int, tag: str) -> np.random.Generator:
    s = int.from_bytes(hashlib.sha256(f"rocketstudio-sobol-v1|{int(seed)}|{tag}".encode()).digest()[:16], "little")
    return np.random.Generator(np.random.PCG64(s))


def estimate(fA: Sequence[float], fB: Sequence[float], fAB: Sequence[Sequence[float]]) -> tuple[np.ndarray, np.ndarray, float]:
    """S and ST of each group from the three blocks (rows aligned by base index), centred on the pooled mean. Returns (S, ST, V)."""
    a = np.asarray(fA, dtype=float)
    b = np.asarray(fB, dtype=float)
    c = float(np.mean(np.concatenate([a, b])))
    a, b = a - c, b - c
    ab = np.asarray(fAB, dtype=float).reshape(-1, a.size) - c
    v = float(np.var(np.concatenate([a, b]), ddof=1))
    if not (v > 0.0 and math.isfinite(v)):
        k = ab.shape[0]
        return np.zeros(k), np.zeros(k), 0.0
    s = np.mean(b[None, :] * (ab - a[None, :]), axis=1) / v
    st = 0.5 * np.mean((a[None, :] - ab) ** 2, axis=1) / v
    return s, st, v


def indices(fA, fB, fAB, *, level: float = LEVEL, bootstrap: int = BOOTSTRAP, seed: int = 0) -> dict[str, Any]:
    """S, ST, their percentile bootstrap intervals and V. Rows with a non-finite value in any block are dropped first."""
    a = np.asarray(fA, dtype=float)
    b = np.asarray(fB, dtype=float)
    ab = np.asarray(fAB, dtype=float).reshape(-1, a.size)
    keep = np.isfinite(a) & np.isfinite(b) & np.all(np.isfinite(ab), axis=0)
    dropped = int(a.size - keep.sum())
    a, b, ab = a[keep], b[keep], ab[:, keep]
    n, k = a.size, ab.shape[0]
    if n < 4:
        return {"S": [None] * k, "ST": [None] * k, "S_ci": [[None, None]] * k, "ST_ci": [[None, None]] * k, "sum_S_ci": [None, None],
                "sum_ST_ci": [None, None], "V": None, "N": n, "dropped": dropped, "level": level, "bootstrap": 0}
    s, st, v = estimate(a, b, ab)
    gen = _gen(seed, "bootstrap")
    bs = np.empty((bootstrap, k))
    bst = np.empty((bootstrap, k))
    for r in range(bootstrap):
        idx = gen.integers(0, n, n)
        s_r, st_r, _ = estimate(a[idx], b[idx], ab[:, idx])
        bs[r], bst[r] = s_r, st_r
    lo, hi = 100.0 * (1.0 - level) / 2.0, 100.0 * (1.0 + level) / 2.0
    s_ci = np.percentile(bs, [lo, hi], axis=0).T
    st_ci = np.percentile(bst, [lo, hi], axis=0).T
    sums = {k_: [float(x) for x in np.percentile(m.sum(axis=1), [lo, hi])] for k_, m in (("sum_S_ci", bs), ("sum_ST_ci", bst))}
    return {"S": [float(x) for x in s], "ST": [float(x) for x in st], "S_ci": [[float(x), float(y)] for x, y in s_ci],
            "ST_ci": [[float(x), float(y)] for x, y in st_ci], **sums, "V": v, "N": n, "dropped": dropped, "level": level,
            "bootstrap": int(bootstrap), "estimators": ESTIMATORS}


# ----------------------------------------------------------------------------- Ishigami (V-MC-01)

def ishigami(x: np.ndarray, a: float = ISHIGAMI_A, b: float = ISHIGAMI_B) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return np.sin(x[..., 0]) + a * np.sin(x[..., 1]) ** 2 + b * x[..., 2] ** 4 * np.sin(x[..., 0])


def ishigami_analytic(a: float = ISHIGAMI_A, b: float = ISHIGAMI_B) -> dict[str, Any]:
    pi = math.pi
    v = 0.5 + a * a / 8.0 + b * b * pi ** 8 / 18.0 + b * pi ** 4 / 5.0
    v1 = 0.5 * (1.0 + b * pi ** 4 / 5.0) ** 2
    v2 = a * a / 8.0
    v13 = b * b * pi ** 8 * 8.0 / 225.0
    return {"variance": v, "S": [v1 / v, v2 / v, 0.0], "ST": [(v1 + v13) / v, v2 / v, v13 / v]}


def ishigami_run(n: int, seed: int, *, bootstrap: int = BOOTSTRAP, level: float = LEVEL) -> dict[str, Any]:
    """The Saltelli design on the Ishigami function with N base rows (inputs uniform on [-pi, pi]); the indices."""
    ga, gb = _gen(seed, "ishigami-A"), _gen(seed, "ishigami-B")
    A = ga.uniform(-math.pi, math.pi, (n, 3))
    B = gb.uniform(-math.pi, math.pi, (n, 3))
    fA, fB = ishigami(A), ishigami(B)
    fAB = []
    for g in range(3):
        M = A.copy()
        M[:, g] = B[:, g]
        fAB.append(ishigami(M))
    out = indices(fA, fB, fAB, level=level, bootstrap=bootstrap, seed=seed)
    out["seed"] = int(seed)
    out["evaluations"] = int(n * 5)
    return out


# ----------------------------------------------------------------------------- the Monte Carlo design

def plan(n_base: int, groups: list[str]) -> dict[str, Any]:
    """Index layout of a Sobol run: block 0 = A, block 1 = B, block 2 + g = A_B^g; index = block * N + j."""
    return {"kind": "sobol", "N": int(n_base), "groups": list(groups), "blocks": 2 + len(groups), "runs": int(n_base) * (2 + len(groups))}


def block_of(index: int, n_base: int) -> tuple[int, int]:
    return int(index) // int(n_base), int(index) % int(n_base)


def from_runs(records: dict[int, dict], n_base: int, groups: list[str], outputs: Sequence[str], *, level: float = LEVEL,
              bootstrap: int = BOOTSTRAP, seed: int = 0) -> dict[str, Any]:
    """MC-04: the indices of every output from a Sobol run's records (by index)."""
    k = len(groups)

    def col(block: int, key: str) -> np.ndarray:
        out = np.full(n_base, np.nan)
        for j in range(n_base):
            r = records.get(block * n_base + j)
            if r and r.get("ok"):
                v = (r.get("out") or {}).get(key)
                if v is not None:
                    out[j] = float(v)
        return out

    res: dict[str, Any] = {}
    for o in outputs:
        fA, fB = col(0, o), col(1, o)
        fAB = [col(2 + g, o) for g in range(k)]
        if np.all(np.isnan(fA)):
            continue
        r = indices(fA, fB, fAB, level=level, bootstrap=bootstrap, seed=seed)
        if r.get("V") is None or r["V"] == 0.0:
            res[o] = {"rows": [], "V": r.get("V"), "N": r["N"], "dropped": r["dropped"], "note": "no spread in this output"}
            continue
        rows = [{"input": g, "S": r["S"][i], "ST": r["ST"][i], "S_ci": r["S_ci"][i], "ST_ci": r["ST_ci"][i]} for i, g in enumerate(groups)]
        rows.sort(key=lambda x: (-x["ST"], x["input"]))
        res[o] = {"rows": rows, "V": r["V"], "sd": math.sqrt(r["V"]), "N": r["N"], "dropped": r["dropped"],
                  "sum_S": float(sum(x["S"] for x in rows)), "sum_S_ci": r["sum_S_ci"],
                  "sum_ST": float(sum(x["ST"] for x in rows)), "sum_ST_ci": r["sum_ST_ci"],
                  "interactions_max": min(1.0, max(0.0, r["sum_ST_ci"][1] - 1.0))}
    return res
