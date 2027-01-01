"""DES-03: fin planforms, cross-sections, tabs and fillets; area moments for mass and inertia.

Fin-local coordinates: x along the root chord from its leading edge (aft positive), y outward from
the root (span direction). A fin is a flat plate of thickness t; its volume is the planform area
times the cross-section's mean thickness:

  square    t x A
  rounded   leading and trailing edges are half-circles of diameter t: each chordwise section loses
            t^2 (1 - pi/4), so V = t A - t^2 (1 - pi/4) s, with s the span (exact for any planform
            whose section is one chord at each span station)
  airfoil   V = kappa t A, kappa = area of the section / (max thickness x chord): from the imported
            .dat coordinates, or the NACA 4-digit symmetric thickness distribution (NACA Report 460,
            Jacobs, Ward and Pinkerton 1933: y_t = 5 t (0.2969 sqrt x - 0.1260 x - 0.3516 x^2 +
            0.2843 x^3 - 0.1015 x^4)), kappa = 0.68508
  bevelled  (T32a) each edge is ground to a point over the bevel's length b (at most half the local chord): a chordwise section
            loses t b, so V = t (A - integral of min(b, c(y)/2) dy)
  tabs      a rectangle of the tab's length x height below the root (inside the body), same thickness
  fillets   two concave fillets of radius r along the root of each fin: cross-section r^2 (1 - pi/4)
            each, length = root chord, fillet material

Closed forms (verify_T11 A3): trapezoid area (cr + ct)/2 s, centroid x = (cr^2 + cr ct + ct^2 +
sweep (cr + 2 ct)) / (3 (cr + ct)), y = s (cr + 2 ct) / (3 (cr + ct)); half-ellipse area pi cr s / 4,
centroid x = cr/2, y = 4 s / (3 pi); polygons by the shoelace formulas.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

NACA_KAPPA = None   # computed once below


def _naca_kappa(n: int = 20001) -> float:
    x = np.linspace(0.0, 1.0, n)
    yt = 5 * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)  # per unit t
    return float(np.trapezoid(2 * yt, x))


NACA_KAPPA = _naca_kappa()


@dataclass
class Planform:
    """Area moments of a fin planform in fin-local coordinates."""
    area: float
    cx: float            # centroid
    cy: float
    sxx: float           # integral of x^2 dA (about the root leading edge, not the centroid)
    syy: float           # integral of y^2 dA
    sxy: float           # integral of x y dA
    span: float
    root_chord: float
    outline: list        # [[x, y], ...] for drawing and warnings


def polygon(points) -> Planform:
    """DES-03: area moments of a simple polygon (freeform fin), shoelace formulas."""
    p = np.asarray(points, dtype=float)
    x, y = p[:, 0], p[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y1 - x1 * y
    a = cr.sum() / 2.0
    if abs(a) < 1e-300:
        return Planform(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, float(y.max() - y.min()) if len(y) else 0.0, 0.0, p.tolist())
    cx = ((x + x1) * cr).sum() / (6 * a)
    cy = ((y + y1) * cr).sum() / (6 * a)
    sxx = ((x * x + x * x1 + x1 * x1) * cr).sum() / 12.0
    syy = ((y * y + y * y1 + y1 * y1) * cr).sum() / 12.0
    sxy = ((x * y1 + 2 * x * y + 2 * x1 * y1 + x1 * y) * cr).sum() / 24.0
    sgn = 1.0 if a > 0 else -1.0
    root = _root_chord(p)
    return Planform(abs(a), float(cx), float(cy), float(sgn * sxx), float(sgn * syy), float(sgn * sxy),
                    float(y.max()), root, p.tolist())


def _root_chord(p: np.ndarray) -> float:
    on_root = p[np.abs(p[:, 1]) < 1e-12]
    if len(on_root) >= 2:
        return float(on_root[:, 0].max() - on_root[:, 0].min())
    return float(p[:, 0].max() - p[:, 0].min())


def trapezoid(root: float, tip: float, sweep: float, span: float) -> Planform:
    """DES-03: trapezoidal fin (sweep = leading-edge offset of the tip chord)."""
    pts = [[0.0, 0.0], [sweep, span], [sweep + tip, span], [root, 0.0]]
    pl = polygon(pts)
    pl.root_chord = root
    pl.span = span
    return pl


def trapezoid_closed_form(root: float, tip: float, sweep: float, span: float) -> tuple[float, float, float]:
    a = (root + tip) / 2.0 * span
    cx = (root * root + root * tip + tip * tip + sweep * (root + 2 * tip)) / (3 * (root + tip))
    cy = span * (root + 2 * tip) / (3 * (root + tip))
    return a, cx, cy


def elliptical(root: float, span: float, n: int = 721) -> Planform:
    """DES-03: half-ellipse planform; area and centroid exact, second moments exact too."""
    a = math.pi * root * span / 4.0
    cx, cy = root / 2.0, 4.0 * span / (3.0 * math.pi)
    # second moments of a half ellipse x' = x - c/2 in [-c/2, c/2] (semi-axis ax = c/2), y in [0, s]:
    ax = root / 2.0
    sxx_c = math.pi * ax ** 3 * span / 8.0          # integral x'^2 dA
    syy = math.pi * ax * span ** 3 / 8.0            # integral y^2 dA
    sxx = sxx_c + a * cx * cx                       # about the leading edge (x = x' + c/2)
    sxy = a * cx * cy                               # integral x' y dA = 0 by symmetry
    th = np.linspace(0.0, math.pi, n)
    outline = np.column_stack([ax - ax * np.cos(th), span * np.sin(th)]).tolist()
    return Planform(a, cx, cy, sxx, syy, sxy, span, root, outline)


BEVEL_AUTO = 3.0        # bevel over the thickness when the project gives none: a wedge of about 9.5 degrees to each side


def bevel_of(c: dict) -> float:
    """T32a: the bevel's length of a fin component (m), 0 for other sections."""
    if c.get("cross_section") != "bevelled":
        return 0.0
    return float(c.get("bevel_length_m") or 0.0) or BEVEL_AUTO * float(c.get("thickness_m") or 0.0)


def _half_chords(pl: Planform, bevel: float, n: int = 2000) -> float:
    """The integral over the span of min(bevel, half the chord)."""
    p = np.asarray(pl.outline, dtype=float)
    q = np.roll(p, -1, axis=0)
    y = (np.arange(n) + 0.5) * pl.span / n
    chord = np.zeros(n)
    for (x0, y0), (x1, y1) in zip(p, q):
        if y0 == y1:
            continue
        inside = (y >= min(y0, y1)) & (y < max(y0, y1))
        chord[inside] += (1.0 if y1 < y0 else -1.0) * (x0 + (y[inside] - y0) * (x1 - x0) / (y1 - y0))
    return float(np.minimum(bevel, np.abs(chord) / 2.0).sum() * pl.span / n)


def section_volume(pl: Planform, thickness: float, cross_section: str, airfoil_kappa: float | None = None, bevel: float = 0.0) -> float:
    """DES-03: fin volume for the cross-section (see module text)."""
    if cross_section == "square":
        return thickness * pl.area
    if cross_section == "rounded":
        return max(thickness * pl.area - thickness * thickness * (1.0 - math.pi / 4.0) * pl.span, 0.0)
    if cross_section == "airfoil":
        k = airfoil_kappa if airfoil_kappa else NACA_KAPPA
        return k * thickness * pl.area
    if cross_section == "bevelled":
        return max(thickness * (pl.area - _half_chords(pl, bevel)), 0.0)
    raise ValueError(f"unknown cross-section {cross_section!r}")


def fillet_volume(radius: float, root_chord: float) -> float:
    """DES-03: two root fillets of radius r on one fin."""
    return 2.0 * radius * radius * (1.0 - math.pi / 4.0) * root_chord


def tab_rect(tab: dict, root_chord: float) -> tuple[float, float, float, float] | None:
    """DES-03: fin tab as (x0, x1, y0, y1) in fin-local coordinates (below the root, y < 0)."""
    h, length = float(tab.get("height", 0.0)), float(tab.get("length", 0.0))
    if h <= 0 or length <= 0:
        return None
    pos = tab.get("position") or {}
    m, off = pos.get("method", "middle"), float(pos.get("offset", 0.0))
    if m == "top":
        x0 = off
    elif m == "bottom":
        x0 = root_chord - length + off
    else:
        x0 = (root_chord - length) / 2.0 + off
    return (x0, x0 + length, -h, 0.0)


def rect(x0: float, x1: float, y0: float, y1: float) -> Planform:
    return polygon([[x0, y0], [x0, y1], [x1, y1], [x1, y0]])
