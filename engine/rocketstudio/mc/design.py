"""MC-07 (T21; ADR-021 decisions 2-4): Latin hypercube sampling and correlated inputs (Iman-Conover).

A design is the whole set of N runs' draws, computed at once from (the input table, the master seed, N, the sampling, the
correlation matrix) and cached per process, so a run's draws stay a pure function of (case, run index) as T16 requires.

Columns. Every input that is on gives one column per item, in the order sampling.sample draws them: a scalar parameter one
column; a per-layer wind one column per level; a per-device parameter one per device (sorted ids).

Latin hypercube (ADR-021 decision 2). Column c: u_i = (pi_c(i) + v_i) / N, pi_c a permutation of the N strata from a stream
keyed (master, "lhs", c, N) and v_i uniform from run i's own stream (key "lhs|c"). Values by the input's inverse CDF: normal
(ndtri), uniform, custom (cumulative weights). A scale factor must stay above params.SCALE_MIN: instead of T16's redraw the
inverse CDF is truncated, F^-1(F(a) + u (1 - F(a))), so every stratum keeps exactly one sample.

Correlation (ADR-021 decision 3). Iman and Conover (1982): the target is a rank (Spearman) correlation matrix R over scalar
inputs; the van der Waerden scores Phi^-1(j / (N + 1)), permuted per column (seeded), are given exactly the Pearson
correlation 2 sin(pi R / 6) by the Cholesky factors of the target and of the scores' own sample correlation; each input's own
values are then re-ordered to the ranks of its score column. The marginals are untouched (the same values in another order),
so a Latin hypercube stays stratified.

Motor block (ADR-021 decision 6). The motor rows of one calibration are jointly normal with its correlation. Random designs: L z
from each run's own draws (sampling.joint_normal), as without a design. A Latin hypercube: L z would leave each row with a sum of
strata, so the rows keep their own stratified values and are re-ordered to the calibration's correlation (Iman-Conover, as the
user's matrix). A row of the block takes no second correlation from the user's matrix (check_block).
"""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np

from . import params as P
from . import sampling

PSD_EPS = 1e-10
CORR_MAX_INPUTS = 24


class DesignError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "correlation"):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def _gen(master: int, key: str) -> np.random.Generator:
    s = int.from_bytes(hashlib.sha256(f"{sampling.TAG}|{int(master)}|{key}".encode()).digest()[:16], "little")
    return np.random.Generator(np.random.PCG64(s))


# ----------------------------------------------------------------------------- columns

def spec_items(row: dict) -> str | None:
    return (P.SPECS.get(row["id"]) or {}).get("items")


def columns(rows: list[dict], n_layers: int, device_ids: list[str]) -> list[tuple[str, Any, dict]]:
    """[(parameter id, item, row)]: item None (scalar), a level index (per layer) or a device id."""
    out = []
    for r in rows:
        if not r.get("on"):
            continue
        it = spec_items(r)
        if it == "layers" and r.get("mode") == "per_layer":
            out += [(r["id"], k, r) for k in range(max(n_layers, 1))]
        elif it == "devices":
            out += [(r["id"], d, r) for d in sorted(device_ids)]
        else:
            out.append((r["id"], None, r))
    return out


def col_key(pid: str, item: Any) -> str:
    return pid if item is None else f"{pid}[{item}]"


# ----------------------------------------------------------------------------- inverse CDFs

def _ndtri(u):
    from scipy.special import ndtri
    return ndtri(u)


def _ndtr(z):
    from scipy.special import ndtr
    return ndtr(z)


def bounds_of(row: dict) -> tuple[float, float]:
    """The open interval a draw must fall in, in the parameter's own space (factor for scale rows, amount for delta rows)."""
    if row["kind"] == "scale":
        return P.SCALE_MIN, math.inf
    lo, hi = row.get("min_delta"), row.get("max_delta")          # motor rows (MC-06) carry bounds; T16 rows have none
    return (-math.inf if lo is None else float(lo)), (math.inf if hi is None else float(hi))


def ppf(row: dict, u: np.ndarray) -> np.ndarray:
    """The input's (truncated) inverse CDF: u in (0, 1) -> values in the parameter's space."""
    u = np.asarray(u, dtype=float)
    base = 1.0 if row["kind"] == "scale" else 0.0
    lo, hi = bounds_of(row)
    d = row["dist"]
    if d == "normal":
        sd = float(row["sd"])
        if sd <= 0:
            return np.full(u.shape, base)
        za = -math.inf if lo == -math.inf else (lo - base) / sd
        zb = math.inf if hi == math.inf else (hi - base) / sd
        fa = 0.0 if za == -math.inf else float(_ndtr(za))
        fb = 1.0 if zb == math.inf else float(_ndtr(zb))
        return base + sd * _ndtri(fa + u * (fb - fa))
    if d == "uniform":
        hr = float(row["half_range"])
        a, b = base - hr, base + hr
        a2, b2 = max(a, lo), min(b, hi)
        if not (b2 > a2):
            return np.full(u.shape, base)
        return a2 + u * (b2 - a2)
    vals = np.asarray([float(v) for v in row.get("values") or []])
    w = np.asarray([float(x) for x in (row.get("weights") or [1.0] * len(vals))])
    ok = (vals > lo) & (vals < hi) if row["kind"] == "scale" else (vals > lo) & (vals < hi)
    if not ok.any():
        return np.full(u.shape, base)
    vals, w = vals[ok], w[ok]
    cw = np.cumsum(w) / w.sum()
    idx = np.minimum(np.searchsorted(cw, u, side="right"), len(vals) - 1)
    return vals[idx]


def cdf(row: dict, x: np.ndarray) -> np.ndarray:
    """The truncated CDF of a continuous input (normal, uniform), for the value-space stratification test."""
    x = np.asarray(x, dtype=float)
    base = 1.0 if row["kind"] == "scale" else 0.0
    lo, hi = bounds_of(row)
    if row["dist"] == "normal":
        sd = float(row["sd"])
        fa = 0.0 if lo == -math.inf else float(_ndtr((lo - base) / sd))
        fb = 1.0 if hi == math.inf else float(_ndtr((hi - base) / sd))
        return (_ndtr((x - base) / sd) - fa) / (fb - fa)
    hr = float(row["half_range"])
    a2, b2 = max(base - hr, lo), min(base + hr, hi)
    return (x - a2) / (b2 - a2)


# ----------------------------------------------------------------------------- Latin hypercube

def lhs_u(master: int, n: int, keys: list[str]) -> np.ndarray:
    """N x C uniforms, one sample per stratum in every column."""
    u = np.empty((n, len(keys)))
    for c, key in enumerate(keys):
        perm = _gen(master, f"lhs|{key}|{n}").permutation(n)
        jit = np.array([float(sampling.stream(master, i, f"lhs|{key}").random()) for i in range(n)])
        u[:, c] = (perm + jit) / n
    return u


# ----------------------------------------------------------------------------- correlation

def validate(corr: dict | None, cols: list[tuple[str, Any, dict]]) -> tuple[list[str], np.ndarray] | None:
    """The correlation input {ids: [...], matrix: [[...]]} checked (DesignError with MC_CORRELATION_INVALID or
    MC_CORRELATION_NOT_PSD); None when there is none. Only scalar inputs that are on can be correlated."""
    if not corr or not corr.get("ids"):
        return None
    ids = [str(x) for x in corr.get("ids") or []]
    M = corr.get("matrix")
    if len(set(ids)) != len(ids):
        raise DesignError("MC_CORRELATION_INVALID", "an input is named twice in the correlation matrix")
    if len(ids) < 2 or len(ids) > CORR_MAX_INPUTS:
        raise DesignError("MC_CORRELATION_INVALID", f"a correlation matrix needs 2 to {CORR_MAX_INPUTS} inputs ({len(ids)} given)")
    scalar = {pid for pid, it, _ in cols if it is None}
    multi = {pid for pid, it, _ in cols if it is not None}
    for i in ids:
        if i in multi:
            raise DesignError("MC_CORRELATION_INVALID", f"{i} has one value per wind level or device; only single-value inputs can "
                              "be correlated", fix="correlate single-value inputs, or set the wind to one factor (scale)")
        if i not in scalar:
            raise DesignError("MC_CORRELATION_INVALID", f"{i} is not a dispersed input (unknown, or switched off)",
                              fix="switch it on in the table, or take it out of the matrix")
    try:
        A = np.asarray(M, dtype=float)
    except (TypeError, ValueError):
        raise DesignError("MC_CORRELATION_INVALID", "the correlation matrix must hold numbers") from None
    n = len(ids)
    if A.shape != (n, n) or not np.all(np.isfinite(A)):
        raise DesignError("MC_CORRELATION_INVALID", f"the correlation matrix must be {n} x {n} finite numbers")
    if np.any(np.abs(np.diag(A) - 1.0) > 1e-12):
        raise DesignError("MC_CORRELATION_INVALID", "every diagonal entry of a correlation matrix is 1")
    if np.any(np.abs(A - A.T) > 1e-12):
        raise DesignError("MC_CORRELATION_INVALID", "a correlation matrix is symmetric: entry (i, j) must equal (j, i)")
    if np.any(np.abs(A) > 1.0 + 1e-12):
        raise DesignError("MC_CORRELATION_INVALID", "correlations lie between -1 and 1")
    lam = float(np.linalg.eigvalsh(A).min())
    if lam < -PSD_EPS:
        raise DesignError("MC_CORRELATION_NOT_PSD", f"the correlation matrix is not positive semi-definite (smallest eigenvalue "
                          f"{lam:.4g})", why="no set of inputs can have these correlations together",
                          fix="lower the largest correlations, or make them consistent (if A follows B and B follows C, A "
                              "follows C)")
    return ids, A


def check_block(corr: dict | None, block_ids: list[str] | None) -> None:
    """The user's matrix may not name a motor row that already carries its calibration's correlation (MC-06, TST-07)."""
    twice = [i for i in (corr or {}).get("ids") or [] if i in (block_ids or [])]
    if twice:
        raise DesignError("MC_CORRELATION_INVALID", f"{', '.join(twice)}: correlated by the calibration already",
                          why="the motor rows of one calibration are drawn with the correlation of its fit (TST-07); a second one "
                              "would contradict it", fix="take these rows out of the matrix")


def groups(cols: list[tuple[str, Any, dict]], corr: dict | None) -> list[list[str]]:
    """Sensitivity groups: every parameter that is on, those joined by a non-zero correlation merged (ADR-021 decision 1)."""
    pids = []
    for pid, _, _ in cols:
        if pid not in pids:
            pids.append(pid)
    parent = {p: p for p in pids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    if corr and corr.get("ids"):
        ids = list(corr["ids"])
        A = np.asarray(corr["matrix"], dtype=float)
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                if A[i, j] != 0.0 and ids[i] in parent and ids[j] in parent:
                    parent[find(ids[i])] = find(ids[j])
    out: dict[str, list[str]] = {}
    for p in pids:
        out.setdefault(find(p), []).append(p)
    return list(out.values())


def _sqrt_psd(C: np.ndarray) -> np.ndarray:
    try:
        return np.linalg.cholesky(C)
    except np.linalg.LinAlgError:
        w, V = np.linalg.eigh(C)
        return V @ np.diag(np.sqrt(np.clip(w, 0.0, None)))


IC_PASSES = 40          # refinement passes in rank space (ADR-021 decision 3)
IC_TOL = 1e-4


def _arrange(X: np.ndarray, order_src: np.ndarray) -> np.ndarray:
    """Each column of X re-ordered so that its values follow the ranks of order_src's column (the values are kept)."""
    out = np.empty_like(X)
    for c in range(X.shape[1]):
        rk = np.argsort(np.argsort(order_src[:, c], kind="stable"), kind="stable")
        out[:, c] = np.sort(X[:, c], kind="stable")[rk]
    return out


def iman_conover(X: np.ndarray, R: np.ndarray, master: int, tag: str = "ic") -> np.ndarray:
    """Re-order each column of X (N x m) so that its rank correlation follows R (Spearman), the values of every column kept.
    Pass 1 is Iman and Conover's: van der Waerden scores given the Pearson correlation 2 sin(pi R / 6) exactly. The ranks of a finite
    sample do not carry that correlation exactly, so up to IC_PASSES refinement passes repeat the correction in rank space (centred
    ranks, target R itself, shifted by what ties in X take away) and keep the arrangement whose Spearman matrix is closest to R
    (largest absolute difference; deterministic)."""
    n, m = X.shape
    pearson = 2.0 * np.sin(math.pi * R / 6.0)
    np.fill_diagonal(pearson, 1.0)
    s = _ndtri(np.arange(1, n + 1) / (n + 1.0))
    S = np.empty((n, m))
    for c in range(m):
        S[:, c] = s[_gen(master, f"{tag}|{c}|{n}").permutation(n)]
    order = S @ _sqrt_psd(pearson).T
    if n > m + 1:                                        # fewer runs: the scores' own correlation matrix is singular
        try:
            order = S @ np.linalg.inv(_sqrt_psd(np.corrcoef(S, rowvar=False))).T @ _sqrt_psd(pearson).T
        except np.linalg.LinAlgError:
            pass
    best, best_err = None, math.inf
    iu = np.triu_indices(m, 1)
    for _ in range(IC_PASSES + 1):
        Y = _arrange(X, order)
        A = spearman(Y)
        err = float(np.max(np.abs(A[iu] - R[iu]))) if m > 1 else 0.0
        if err < best_err:
            best, best_err = Y, err
        if err < IC_TOL:
            break
        Z = np.column_stack([np.argsort(np.argsort(order[:, c], kind="stable"), kind="stable") for c in range(m)]).astype(float)
        Z -= Z.mean(axis=0)
        Apos = np.corrcoef(Z, rowvar=False)
        target = R + (Apos - A)                          # what ties in X take away, given back to the target
        np.fill_diagonal(target, 1.0)
        if np.any(np.abs(target[iu]) >= 1.0) or float(np.linalg.eigvalsh(target).min()) < -PSD_EPS:
            target = R
        try:
            order = Z @ np.linalg.inv(_sqrt_psd(Apos)).T @ _sqrt_psd(target).T
        except np.linalg.LinAlgError:
            break
    return best


def spearman(X: np.ndarray) -> np.ndarray:
    from scipy.stats import rankdata
    Rk = np.column_stack([rankdata(X[:, c]) for c in range(X.shape[1])])
    return np.corrcoef(Rk, rowvar=False)


# ----------------------------------------------------------------------------- the design matrix

def matrix(rows: list[dict], master: int, n: int, n_layers: int, device_ids: list[str], *, sampling_kind: str = "random",
           corr: dict | None = None, tag: str = "", block: dict | None = None) -> tuple[list[tuple[str, Any, dict]], np.ndarray, np.ndarray | None]:
    """(columns, values N x C, uniforms N x C for LHS) of every run 0..N-1. Random columns are T16's own draws (the run's stream
    per parameter, `tag` prefixing the stream key for the Sobol blocks); LHS columns as in the module text; then the motor rows of one
    calibration (`block`: the case's motor_block) and the user's correlated columns."""
    cols = columns(rows, n_layers, device_ids)
    keys = [col_key(p, it) for p, it, _ in cols]
    V = np.empty((n, len(cols)))
    U = None
    if sampling_kind == "lhs":
        U = lhs_u(master, n, [tag + k for k in keys])
        for c, (_, _, r) in enumerate(cols):
            V[:, c] = ppf(r, U[:, c])
    else:
        for i in range(n):
            s = sampling.sample(rows, master, i, n_layers, device_ids, key_prefix=tag)
            for c, (pid, it, _) in enumerate(cols):
                x = s[pid]
                V[i, c] = float(x if it is None else (x[it] if isinstance(it, int) else x[it]))
    if block:
        bi = [keys.index(i) for i in block["ids"]]
        if sampling_kind == "lhs":
            Rb = (6.0 / math.pi) * np.arcsin(np.clip(np.asarray(block["pearson"], dtype=float), -1.0, 1.0) / 2.0)
            np.fill_diagonal(Rb, 1.0)
            V[:, bi] = iman_conover(V[:, bi], Rb, master, tag=f"{tag}motor-ic")
        else:
            for i in range(n):
                V[i, bi] = sampling.joint_normal(block, V[i, bi])
    check_block(corr, (block or {}).get("ids"))
    chk = validate(corr, cols)
    if chk is not None:
        ids, R = chk
        idx = [keys.index(i) for i in ids]
        V[:, idx] = iman_conover(V[:, idx], R, master, tag=f"{tag}ic")
    return cols, V, U


def to_sample(cols: list[tuple[str, Any, dict]], row: np.ndarray, sensor_seed: int, n_layers: int) -> dict:
    """One design row as sampling.sample's dict."""
    out: dict = {}
    for (pid, it, r), x in zip(cols, row):
        x = float(x)
        if it is None:
            out[pid] = x
        elif isinstance(it, int):
            out.setdefault(pid, [None] * max(n_layers, 1))[it] = x
        else:
            out.setdefault(pid, {})[it] = x
    out["_sensor_seed"] = int(sensor_seed)
    out["_redraws"] = 0
    return out


_CACHE: dict[str, tuple] = {}


def cached(key: str, make):
    v = _CACHE.get(key)
    if v is None:
        v = make()
        while len(_CACHE) >= 4:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = v
    return v
