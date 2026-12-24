"""MC-03, MC-05, MC-08 (T16; PLAN 8.9): statistics of the runs, landing ellipses, the launch-field check, convergence and
histograms. NumPy only; every function is deterministic.

table(x)            n, mean, sd (sample, ddof 1), min, max, p5, p50, p95 (NumPy's default linear percentiles)
ellipses(xy)        the landing points' mean and covariance (ddof 1); for each PLAN 8.9 level the ellipse of Mahalanobis radius r:
                      1 sigma r = 1 (39.35 %), 2 sigma r = 2 (86.47 %), 3 sigma r = 3 (98.89 %), 95 % r = 2.4477
                    (a 2-D Gaussian holds the fraction 1 - exp(-r^2/2) inside radius r); semi-axes r sqrt(lambda) along the
                    covariance's eigenvectors, the share of the runs actually inside, and a polygon for drawing
field_fit(poly, mean, cov, r)
                    MC-05: does the ellipse fit inside the field (a simple polygon, metres East and North of the pad)? Exact:
                    whitening x' = L^-1 (x - mean) (cov = L L^T) maps the ellipse onto the circle of radius r about the origin
                    and keeps containment, so it fits when the origin is inside the whitened polygon and every whitened edge is
                    at least r from it. The margin is reported in sigma (whitened units) and as the shortest distance in metres
convergence(x, xy)  MC-08: running mean and sd of apogee and landing distance against the number of runs (in run order)
histogram(x)        bin edges and counts (Freedman-Diaconis width, 10 to 40 bins)
"""

from __future__ import annotations

import math

import numpy as np

LEVELS = (("1sigma", "1σ", 1.0), ("2sigma", "2σ", 2.0), ("3sigma", "3σ", 3.0), ("95", "95 %", 2.4477))
FIELDS = ("mean", "sd", "min", "max", "p5", "p50", "p95")
POLY_N = 96


def _f(x):
    x = float(x)
    return x if math.isfinite(x) else None


def table(values) -> dict:
    """MC-03 statistics table of one output over the runs that gave it (None skipped)."""
    a = np.asarray([v for v in values if v is not None], dtype=float)
    a = a[np.isfinite(a)]
    if a.size == 0:
        return {"n": 0, **{k: None for k in FIELDS}}
    p5, p50, p95 = np.percentile(a, [5.0, 50.0, 95.0])
    return {"n": int(a.size), "mean": _f(np.mean(a)), "sd": _f(np.std(a, ddof=1)) if a.size > 1 else None, "min": _f(np.min(a)),
            "max": _f(np.max(a)), "p5": _f(p5), "p50": _f(p50), "p95": _f(p95)}


def theory(r: float) -> float:
    """Share of a 2-D Gaussian inside Mahalanobis radius r."""
    return 1.0 - math.exp(-r * r / 2.0)


def mean_cov(xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    xy = np.asarray(xy, dtype=float)
    return xy.mean(axis=0), np.cov(xy, rowvar=False, ddof=1)


def mahalanobis2(xy: np.ndarray, mean: np.ndarray, cov: np.ndarray) -> np.ndarray:
    d = np.asarray(xy, dtype=float) - mean
    inv = np.linalg.inv(cov)
    return np.einsum("ij,jk,ik->i", d, inv, d)


def coverage(xy: np.ndarray, r: float, mean=None, cov=None) -> float:
    """Share of the points inside the Mahalanobis radius r of the points' own mean and covariance (or the ones given)."""
    if mean is None or cov is None:
        mean, cov = mean_cov(xy)
    return float(np.mean(mahalanobis2(xy, mean, cov) <= r * r))


def _eig(cov: np.ndarray):
    lam, vec = np.linalg.eigh(cov)                       # ascending; columns are the unit eigenvectors
    return lam[::-1], vec[:, ::-1]


def ellipse_polygon(mean, cov, r: float, n: int = POLY_N) -> list[list[float]]:
    lam, vec = _eig(np.asarray(cov, float))
    th = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    pts = (vec @ (np.sqrt(np.maximum(lam, 0.0))[:, None] * np.vstack([np.cos(th), np.sin(th)]))).T * r + np.asarray(mean, float)
    return [[float(a), float(b)] for a, b in pts]


def ellipses(xy) -> dict | None:
    """MC-03: mean, covariance, and the 1, 2, 3 sigma and 95 % ellipses of the landing points (PLAN 8.9)."""
    xy = np.asarray(xy, dtype=float)
    if xy.ndim != 2 or len(xy) < 3:
        return None
    mean, cov = mean_cov(xy)
    lam, vec = _eig(cov)
    if not (np.all(np.isfinite(cov)) and lam[-1] > 0.0):
        return {"mean": [float(mean[0]), float(mean[1])], "cov": cov.tolist(), "degenerate": True, "ellipses": [],
                "why": "the landing points lie on a line (one direction does not vary): no ellipse"}
    ang = math.degrees(math.atan2(vec[1, 0], vec[0, 0]))     # major axis from East, counter-clockwise
    bearing = (90.0 - ang) % 180.0                            # major axis as a bearing from North (0..180)
    d2 = mahalanobis2(xy, mean, cov)
    out = []
    for key, label, r in LEVELS:
        a, b = r * math.sqrt(lam[0]), r * math.sqrt(lam[1])
        out.append({"key": key, "label": label, "r": r, "theory": theory(r), "inside": float(np.mean(d2 <= r * r)),
                    "semi_major_m": a, "semi_minor_m": b, "area_m2": math.pi * a * b, "polygon": ellipse_polygon(mean, cov, r)})
    return {"mean": [float(mean[0]), float(mean[1])], "cov": [[float(cov[0, 0]), float(cov[0, 1])], [float(cov[1, 0]), float(cov[1, 1])]],
            "eigenvalues": [float(lam[0]), float(lam[1])], "major_axis_deg_from_east": ang, "major_axis_bearing_deg": bearing,
            "n": int(len(xy)), "degenerate": False, "ellipses": out}


# ----------------------------------------------------------------------------- field (MC-05)

def _inside(px: float, py: float, poly: np.ndarray) -> bool:
    """Even-odd rule: is (px, py) inside the polygon (vertices in order, not repeated)?"""
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > py) != (y2 > py):
            xc = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < xc:
                inside = not inside
    return inside


def inside_mask(xy: np.ndarray, poly) -> np.ndarray:
    P = np.asarray(poly, float)
    return np.array([_inside(float(x), float(y), P) for x, y in np.asarray(xy, float)], dtype=bool)


def simple_polygon(poly) -> tuple[bool, str]:
    """A field must be a simple polygon (>= 3 vertices, no zero-length or crossing edges)."""
    P = np.asarray(poly, float)
    if P.ndim != 2 or P.shape[1] != 2 or len(P) < 3 or not np.all(np.isfinite(P)):
        return False, "a field needs at least 3 corners"
    n = len(P)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    for i in range(n):
        if np.allclose(P[i], P[(i + 1) % n]):
            return False, f"corners {i + 1} and {(i + 1) % n + 1} are the same point"
    for i in range(n):
        a, b = P[i], P[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or j == (i + 1) % n:
                continue
            c, d = P[j], P[(j + 1) % n]
            d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
            if (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0) and d1 * d2 < 0 and d3 * d4 < 0:
                return False, f"edges {i + 1} and {j + 1} cross"
    area = 0.5 * sum(P[i][0] * P[(i + 1) % n][1] - P[(i + 1) % n][0] * P[i][1] for i in range(n))
    if abs(area) < 1e-9:
        return False, "the field has no area"
    return True, ""


def _min_dist(Q: np.ndarray, P: np.ndarray) -> float:
    """Shortest distance from any point of Q to any edge of the closed polygon P (vectorised)."""
    A, B = P, np.roll(P, -1, axis=0)
    AB = B - A                                                   # (m, 2)
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-300)
    AQ = Q[:, None, :] - A[None, :, :]                           # (n, m, 2)
    t = np.clip((AQ * AB[None]).sum(axis=2) / L2[None], 0.0, 1.0)
    D = AQ - t[..., None] * AB[None]
    return float(np.sqrt((D * D).sum(axis=2)).min())


def field_fit(poly, mean, cov, r: float) -> dict:
    """MC-05: exact containment of the ellipse of Mahalanobis radius r in the polygon (whitening, see the module text)."""
    mean, cov = np.asarray(mean, float), np.asarray(cov, float)
    L = np.linalg.cholesky(cov)
    Linv = np.linalg.inv(L)
    P = np.asarray(poly, float)
    W = (Linv @ (P - mean).T).T
    o = np.zeros(2)
    center_in = _inside(0.0, 0.0, W)
    dmin = _min_dist(o[None, :], W)
    fits = bool(center_in and dmin >= r)
    # the margin in metres: the shortest distance from the ellipse boundary to an edge, signed (negative: it crosses)
    poly_e = np.asarray(ellipse_polygon(mean, cov, r, 720), float)
    dm = _min_dist(poly_e, P)
    return {"fits": fits, "center_inside": bool(center_in), "margin_sigma": float(dmin - r) if center_in else float(-dmin - r),
            "margin_m": float(dm if fits else -dm)}


def field_fit_dense(poly, mean, cov, r: float, n: int = 20000) -> bool:
    """Independent check of field_fit (verify_T16 M1): the ellipse's boundary sampled at n points all inside the polygon, and
    no polygon corner inside the ellipse (for a simple polygon, the two together mean the ellipse is inside)."""
    P = np.asarray(poly, float)
    E = np.asarray(ellipse_polygon(mean, cov, r, n), float)
    if not all(_inside(float(x), float(y), P) for x, y in E):
        return False
    d2 = mahalanobis2(P, np.asarray(mean, float), np.asarray(cov, float))
    return bool(np.all(d2 >= r * r))


# ----------------------------------------------------------------------------- convergence and histograms (MC-08, MC-03)

def running(values) -> tuple[list, list]:
    """Running mean and sd (ddof 1) after 1..n values (None skipped); Welford's update, with the last point set from table()
    so that it equals the full sample's numbers exactly."""
    a = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    means, sds = [], []
    m, s2 = 0.0, 0.0
    for k, x in enumerate(a, 1):
        d = x - m
        m += d / k
        s2 += d * (x - m)
        means.append(m)
        sds.append(math.sqrt(s2 / (k - 1)) if k > 1 else None)
    if a:
        t = table(a)
        means[-1], sds[-1] = t["mean"], t["sd"]
    return means, sds


def convergence(apogee, distance) -> dict:
    """MC-08: mean and sd of apogee and landing distance against the number of runs, with the standard error of the mean."""
    am, asd = running(apogee)
    dm, dsd = running(distance)
    n = list(range(1, max(len(am), len(dm)) + 1))
    se = lambda sd, k: (sd / math.sqrt(k)) if sd is not None else None  # noqa: E731
    return {"n": n, "apogee_mean": am, "apogee_sd": asd, "apogee_se": [se(s, k) for k, s in enumerate(asd, 1)],
            "distance_mean": dm, "distance_sd": dsd, "distance_se": [se(s, k) for k, s in enumerate(dsd, 1)]}


def histogram(values, bins_min: int = 10, bins_max: int = 40) -> dict | None:
    a = np.asarray([v for v in values if v is not None], dtype=float)
    a = a[np.isfinite(a)]
    if a.size == 0:
        return None
    lo, hi = float(a.min()), float(a.max())
    if hi == lo:
        edges = np.array([lo - 0.5, lo + 0.5]) if lo == 0 else np.array([lo * 0.999, lo * 1.001])
        nb = 1
    else:
        q75, q25 = np.percentile(a, [75.0, 25.0])
        w = 2.0 * (q75 - q25) / a.size ** (1.0 / 3.0)
        nb = int(np.clip(math.ceil((hi - lo) / w) if w > 0 else bins_min, bins_min, bins_max))
        edges = np.linspace(lo, hi, nb + 1)
    counts, edges = np.histogram(a, bins=edges)
    t = table(a)
    return {"edges": [float(e) for e in edges], "counts": [int(c) for c in counts], "n": int(a.size),
            "mean": t["mean"], "sd": t["sd"], "p5": t["p5"], "p50": t["p50"], "p95": t["p95"]}
