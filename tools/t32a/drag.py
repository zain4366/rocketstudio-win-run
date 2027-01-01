"""T32a D1 to D4: ARCAS, thin sections against exact theory, steps, and the curves of before T32a."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from t32a.common import unchanged

ROOT = Path(__file__).resolve().parents[2]
FILES = ("engine/rocketstudio/aero/*.py", "engine/rocketstudio/design/fins.py", "engine/rocketstudio/design/model.py", "validation/cases/V-AERO-02/case.yaml")
IN, FT, G = 0.0254, 0.3048, 1.4


# ---- exact theory of a thin polygon section at no angle of attack: oblique shocks and Prandtl-Meyer fans, surface by surface

def nu(m: float) -> float:
    k = math.sqrt((G + 1) / (G - 1))
    b = math.sqrt(m * m - 1)
    return k * math.atan(b / k) - math.atan(b)


def mach_of(v: float) -> float:
    lo, hi = 1.0 + 1e-12, 60.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if nu(mid) < v else (lo, mid)
    return (lo + hi) / 2


def shock(m: float, th: float) -> tuple[float, float]:
    """Weak oblique shock: (Mach number behind, pressure ratio)."""
    f = lambda b: 2 / math.tan(b) * (m * m * math.sin(b) ** 2 - 1) / (m * m * (G + math.cos(2 * b)) + 2)
    lo = math.asin(1 / m)
    hi = max((lo + (math.pi / 2 - lo) * i / 4000 for i in range(4001)), key=f)
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < math.tan(th) else (lo, mid)
    mn = m * math.sin(lo)
    return math.sqrt((1 + (G - 1) / 2 * mn * mn) / (G * mn * mn - (G - 1) / 2)) / math.sin(lo - th), 1 + 2 * G / (G + 1) * (mn * mn - 1)


def exact_cd(slopes, dx, mach: float) -> float:
    """CD on the chord (chord 1) of a symmetric section whose upper side has these slopes over these lengths."""
    m, p = shock(mach, math.atan(slopes[0]))
    cd, before = 0.0, math.atan(slopes[0])
    for s, d in zip(slopes, dx):
        a = math.atan(s)
        if a < before:                                                          # the surface turns away: a fan
            m2 = mach_of(nu(m) + before - a)
            p *= ((1 + (G - 1) / 2 * m * m) / (1 + (G - 1) / 2 * m2 * m2)) ** (G / (G - 1))
            m, before = m2, a
        cd += 2 * (p - 1) / (G / 2 * mach * mach) * s * d
    return cd


def sections(t: float):
    n = 400
    yield "double wedge", [t, -t], [0.5, 0.5], 4.0
    yield "biconvex", [2 * t * (1 - 2 * (i + 0.5) / n) for i in range(n)], [1 / n] * n, 16 / 3
    yield "bevelled", [t / 2 / 0.2, 0.0, -t / 2 / 0.2], [0.2, 0.6, 0.2], None


def design(section: str, nfin: int = 4) -> dict:
    from rocketstudio.design.model import component
    fins = component("trapezoid_fins", "fins", fin_count=nfin, root_chord_m=0.12, tip_chord_m=0.06, sweep_m=0.05, span_m=0.07, thickness_m=0.004, cross_section=section,
                     position={"method": "bottom", "offset": 0.0})
    tube = component("body_tube", "body", length_m=0.9, outer_radius_m=0.03, children=[fins])
    nose = component("nose_cone", "nose", length_m=0.2, aft_radius_m=0.03)
    return {"schema": 1, "rocket": component("rocket", "r", children=[component("stage", "s", children=[nose, tube])]), "configurations": []}


def curve(d: dict, machs) -> list[float]:
    from rocketstudio.aero import drag as dg, geometry as geo
    m = geo.build(d)
    return [dg.build_up(m, x, dg.isa(0.0), on)["cd"] for x in machs for on in (False, True)]


def digests() -> dict:
    """SHA-256 of drag curves of square and rounded fins: the ten examples' rockets with both sections, and the test rocket."""
    from rocketstudio.design.model import walk
    out, machs = {}, [0.05 * i for i in range(1, 100)]
    todo = [("test", design("square"))]
    for p in sorted((ROOT / "examples").glob("*.rocketstudio")):
        ins = json.loads(p.read_text(encoding="utf-8"))["modules"].get("design")
        if ins:
            todo.append((p.stem, ins["inputs"]))
    for name, d in todo:
        d = d.get("design", d)
        for s in ("square", "rounded"):
            q = json.loads(json.dumps(d))
            for c, *_ in walk(q["rocket"]):
                if "cross_section" in c:
                    c["cross_section"] = s
            v = curve(q, machs)
            for k, on in enumerate(("motor off", "motor on")):
                out[f"{name} {s} {on}"] = hashlib.sha256(json.dumps(v[k::2]).encode()).hexdigest()
    return out


def measure() -> dict:
    import numpy as np
    from rocketstudio.aero import drag as dg, geometry as geo
    from run_T22 import _case, arcas
    c = _case("V-AERO-02")
    m = geo.build(arcas(c))
    ma = np.array(c["mach_altitude_ft"], float).T
    rows = [{"mach": x, "tunnel": v, "ours": dg.build_up(m, x, dg.isa(float(np.interp(x, ma[0], ma[1])) * FT), False, None)["cd"]} for x, v in c["wind_tunnel"]["cd"]]
    wave = [{"section": n, "t_c": t, "mach": x, "ours": dg.wave_cd(t, k or dg.bevel_k(1.0, 0.2), x), "exact": exact_cd(s, d, x)}
            for t in (0.03, 0.045, 0.06) for x in (1.5, 2.0, 3.0, 4.0) for n, s, d, k in sections(t)]
    step = {}
    for s in ("square", "rounded", "airfoil", "bevelled"):
        v = curve(design(s), [0.3 + 0.001 * i for i in range(4700)])
        step[s] = max(abs(b / a - 1) for a, b in zip(v, v[2:]))
    now = digests()
    return {"arcas": rows, "wave": wave, "step": step, "unchanged": unchanged("drag", now)}
