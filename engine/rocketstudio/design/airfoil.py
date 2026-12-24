"""DES-03: airfoil cross-sections from .dat files (Selig and Lednicer formats, as published in the UIUC
Airfoil Coordinates Database and written by XFOIL and FoilStudio).

Selig:     a name line, then x y pairs from the trailing edge over the upper surface to the leading
           edge and back along the lower surface.
Lednicer:  a name line, a line "n_upper n_lower" (as floats), then the upper surface from the leading
           edge to the trailing edge, then the lower surface likewise (blank lines between blocks).

The fin uses the section's area coefficient kappa = section area / (max thickness x chord), so the fin
volume is kappa t A for a fin of thickness t and planform area A (fins.section_volume). The file is
read as data: at most 1 MB, 5,000 points, numbers only.
"""

from __future__ import annotations

import math

import numpy as np

MAX_BYTES = 1_000_000
MAX_POINTS = 5000


class AirfoilError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _floats(line: str) -> list[float] | None:
    parts = line.replace(",", " ").split()
    try:
        v = [float(p) for p in parts]
    except ValueError:
        return None
    return v if v and all(math.isfinite(x) for x in v) else None


def parse_dat(data: bytes | str) -> dict:
    """DES-03: parse a .dat airfoil; returns {name, format, upper, lower, kappa, thickness_ratio}."""
    if isinstance(data, bytes):
        if len(data) > MAX_BYTES:
            raise AirfoilError("TOO_LARGE", "airfoil file over 1 MB")
        text = data.decode("utf-8", errors="replace")
    else:
        text = data
    lines = [ln.strip() for ln in text.splitlines()]
    nonblank = [ln for ln in lines if ln]
    if len(nonblank) < 4:
        raise AirfoilError("TOO_SHORT", "an airfoil file needs a name and at least 3 points")
    name = nonblank[0] if _floats(nonblank[0]) is None or len(_floats(nonblank[0]) or []) != 2 else ""
    body = nonblank[1:] if name else nonblank
    first = _floats(body[0])
    rows = []
    fmt = "selig"
    if first and len(first) == 2 and first[0] > 1.5 and first[1] > 1.5 and first[0].is_integer() and first[1].is_integer():
        fmt = "lednicer"
        nu, nl = int(first[0]), int(first[1])
        pts = []
        for ln in body[1:]:
            v = _floats(ln)
            if v is None or len(v) != 2:
                raise AirfoilError("BAD_LINE", f"not an x y pair: {ln[:40]!r}")
            pts.append(v)
        if len(pts) != nu + nl or nu < 2 or nl < 2:
            raise AirfoilError("BAD_COUNTS", f"header says {nu} + {nl} points, file has {len(pts)}")
        upper, lower = np.array(pts[:nu]), np.array(pts[nu:])
    else:
        for ln in body:
            v = _floats(ln)
            if v is None or len(v) != 2:
                raise AirfoilError("BAD_LINE", f"not an x y pair: {ln[:40]!r}")
            rows.append(v)
        p = np.array(rows)
        if len(p) < 3:
            raise AirfoilError("TOO_SHORT", "fewer than 3 points")
        le = int(np.argmin(p[:, 0]))
        upper, lower = p[: le + 1][::-1], p[le:]
    n = len(upper) + len(lower)
    if n > MAX_POINTS:
        raise AirfoilError("TOO_MANY", f"{n} points (at most {MAX_POINTS})")
    for s in (upper, lower):
        if len(s) < 2:
            raise AirfoilError("TOO_SHORT", "a surface has fewer than 2 points")
    x0 = min(upper[:, 0].min(), lower[:, 0].min())
    x1 = max(upper[:, 0].max(), lower[:, 0].max())
    chord = x1 - x0
    if not chord > 0:
        raise AirfoilError("NO_CHORD", "the points have no chord length")
    xs = np.linspace(x0, x1, 2001)

    def interp(s):
        o = np.argsort(s[:, 0], kind="stable")
        return np.interp(xs, s[o, 0], s[o, 1])

    yu, yl = interp(upper), interp(lower)
    if np.mean(yu) < np.mean(yl):
        yu, yl = yl, yu
    th = yu - yl
    tmax = float(th.max())
    if not tmax > 0:
        raise AirfoilError("NO_THICKNESS", "the section has no thickness")
    area = float(np.trapezoid(np.maximum(th, 0.0), xs))
    kappa = area / (tmax * chord)
    if not (0.3 <= kappa <= 1.0):
        raise AirfoilError("NOT_AN_AIRFOIL", f"section area coefficient {kappa:.3f} is not an airfoil's")
    return {"name": name[:80], "format": fmt, "points": n, "thickness_ratio": tmax / chord, "kappa": kappa,
            "upper": upper.tolist(), "lower": lower.tolist()}
