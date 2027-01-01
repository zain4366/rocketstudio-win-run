"""DES-08, DES-13, UX-RD4 (T24): the rocket's parts as closed triangle meshes, for the 3-D view and for OBJ and STL files.

The geometry is the one the mass properties use: the same placement (massprops.place), profiles (shapes.Profile), fin outlines
(massprops.fin_planform) and wall rule (inner radius = outer - t sqrt(1 + r'^2)), so what is seen, printed and weighed is one rocket.

Local frame of a part: x along the rocket from the part's front (aft positive), y outward (radial), z tangential; a part on the axis of its
place has its own axis at y = z = 0, a fin its root at y = the body's radius. `placed` turns a local mesh by the instance's angle about x and
moves it to its (x, y, z), exactly the numbers of massprops.Place.

How the shapes are made (every mesh is closed: each edge belongs to two triangles that run through it in opposite directions):
  round parts     one closed profile in the (x, r) half plane, wall, shoulders and shoulder cap in one, turned about the axis. A shoulder
                  that does not touch the wall is a shell of its own, as the mass counts it
  fins            square section: the outline (with its tab) given the thickness; rounded and airfoil sections: lofted through chord
                  sections along the span, the tab a shell of its own; an outline whose chord splits (a notch cut from the tip) is
                  made with a square section and says so (`Part.notes`)
  rings           a flat plate with one hole, or one hole per tube of a clustered mount
  add-ons         the side profile given the width, its foot following the body's curve
  packed parts and motors  plain cylinders, for the view only

A polygon stands for each circle: DETAIL segments. Its volume is smaller than the circle's by 1 - sin(2 pi/n) n/(2 pi): 0.07 % at 96.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import fins as finmod
from . import massprops as mp
from . import model, shapes

DETAIL = {"view": {"round": 48, "axial": 28, "ellipse": 49, "airfoil": 14, "corner": 4},
          "fine": {"round": 96, "axial": 72, "ellipse": 121, "airfoil": 40, "corner": 10}}
CREASE = math.radians(35.0)                 # view normals: faces that meet at more than this keep a sharp edge
MIN_WALL = 0.0005                           # a wall the design gives no thickness is drawn this thick
FLAT_FINS = ("trapezoid_fins", "elliptical_fins", "freeform_fins")
PRINTABLE = ("nose_cone", "body_tube", "transition", "inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block", "launch_lug",
             "rail_button", "add_on", *FLAT_FINS, "tube_fins")


@dataclass
class Mesh:
    """A closed surface: vertices (n, 3) in metres and triangles (m, 3), counter-clockwise seen from outside."""
    v: np.ndarray
    f: np.ndarray


@dataclass
class Part:
    """One component's local meshes and where its instances sit."""
    id: str
    type: str
    name: str
    shells: list[Mesh]
    instances: list                         # [(x, y, z, angle)], massprops.Place
    notes: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- basic operations

def signed_volume(m: Mesh) -> float:
    a, b, c = m.v[m.f[:, 0]], m.v[m.f[:, 1]], m.v[m.f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def _outward(m: Mesh) -> Mesh:
    return m if signed_volume(m) >= 0 else Mesh(m.v, m.f[:, ::-1].copy())


def edge_faults(m: Mesh) -> tuple[int, int]:
    """(open edges, edges used wrongly): in a closed surface every edge is used by exactly two triangles, once in each direction."""
    f = m.f
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    n = int(m.v.shape[0]) + 1
    lo, hi = e.min(axis=1), e.max(axis=1)
    key = lo * n + hi
    sign = np.where(e[:, 0] < e[:, 1], 1, -1)
    uniq, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    bal = np.zeros(len(uniq), dtype=np.int64)
    np.add.at(bal, inv.ravel(), sign)
    return int(np.sum(cnt == 1)), int(np.sum((cnt != 1) & ((cnt != 2) | (bal != 0)))) + int(np.sum(lo == hi))


def placed(m: Mesh, inst) -> Mesh:
    x, y, z, a = inst
    c, s = math.cos(a), math.sin(a)
    v = np.empty_like(m.v)
    v[:, 0] = m.v[:, 0] + x
    v[:, 1] = m.v[:, 1] * c - m.v[:, 2] * s + y
    v[:, 2] = m.v[:, 1] * s + m.v[:, 2] * c + z
    return Mesh(v, m.f)


# ----------------------------------------------------------------------------- bodies of revolution

def _clean_loop(loop) -> np.ndarray:
    """The closed profile without repeated points; r under a nanometre is on the axis."""
    pts: list[tuple[float, float]] = []
    for x, r in loop:
        p = (float(x), 0.0 if r < 1e-9 else float(r))
        if not pts or math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-9:
            pts.append(p)
    while len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-9:
        pts.pop()
    return np.array(pts, dtype=float).reshape(-1, 2)


def revolve(loop, n: int) -> Mesh:
    """The closed profile `loop` [(x, r), ...] turned about the x axis in n steps. An edge on the axis makes no surface."""
    p = _clean_loop(loop)
    k = len(p)
    ang = 2.0 * np.pi * np.arange(n) / n
    ca, sa = np.cos(ang), np.sin(ang)
    verts, first, rows = [], [], 0
    for x, r in p:
        first.append(rows)
        if r == 0.0:
            verts.append(np.array([[x, 0.0, 0.0]]))
            rows += 1
        else:
            verts.append(np.column_stack([np.full(n, x), r * ca, r * sa]))
            rows += n
    i = np.arange(n)
    j = (i + 1) % n
    tris = []
    for a in range(k):
        b = (a + 1) % k
        fa, fb, on_a, on_b = first[a], first[b], p[a, 1] == 0.0, p[b, 1] == 0.0
        if on_a and on_b:
            continue
        if on_a:
            tris.append(np.column_stack([np.full(n, fa), fb + i, fb + j]))
        elif on_b:
            tris.append(np.column_stack([fa + i, np.full(n, fb), fa + j]))
        else:
            tris.append(np.column_stack([fa + i, fb + i, fb + j]))
            tris.append(np.column_stack([fa + i, fb + j, fa + j]))
    return _outward(Mesh(np.concatenate(verts), np.concatenate(tris).astype(np.int64)))


def _wall(c: dict, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(outer, inner) radius of a nose cone or transition at x: the wall of shapes.revolve, normal to the surface."""
    prof = mp.profile(c)
    ro = np.asarray(prof.radius(x), dtype=float)
    t = c["thickness_m"]
    if c.get("filled") or t <= 0:
        return ro, np.zeros_like(ro)
    h = c["length_m"] * 1e-5
    a, b = np.maximum(x - h, 0.0), np.minimum(x + h, c["length_m"])
    slope = (np.asarray(prof.radius(b), dtype=float) - np.asarray(prof.radius(a), dtype=float)) / (b - a)
    return ro, np.maximum(ro - t * np.sqrt(1.0 + slope * slope), 0.0)


def _axial(c: dict, n: int) -> np.ndarray:
    L = c["length_m"]
    if c["shape"] == "conical":
        return np.linspace(0.0, L, 3)
    return shapes.grid(L, n)


def _shoulder_rect(sh: dict | None) -> tuple[float, float, float, float] | None:
    """(length, outer radius, inner radius, cap thickness) of a shoulder, or None."""
    if not sh or sh.get("length", 0) <= 0 or sh.get("radius", 0) <= 0:
        return None
    r, L = sh["radius"], sh["length"]
    t = sh["thickness"] if sh.get("thickness", 0) > 0 else min(MIN_WALL, r * 0.2)
    ri = max(r - t, 0.0)
    cap = min(t, L) if sh.get("capped") and sh.get("thickness", 0) > 0 and ri > 0 else 0.0
    return L, r, ri, cap


def _tube_loop(x0: float, L: float, ro: float, ri: float, cap: float = 0.0, cap_front: bool = False) -> list:
    if ri <= 0:
        return [(x0, 0.0), (x0, ro), (x0 + L, ro), (x0 + L, 0.0)]
    if cap <= 0:
        return [(x0, ro), (x0 + L, ro), (x0 + L, ri), (x0, ri)]
    if cap_front:
        return [(x0, 0.0), (x0, ro), (x0 + L, ro), (x0 + L, ri), (x0 + cap, ri), (x0 + cap, 0.0)]
    return [(x0, ro), (x0 + L, ro), (x0 + L, 0.0), (x0 + L - cap, 0.0), (x0 + L - cap, ri), (x0, ri)]


def body_loops(c: dict, axial: int) -> list[list]:
    """The closed profile(s) of a nose cone or transition with its shoulders."""
    L = c["length_m"]
    x = _axial(c, axial)
    ro, ri = _wall(c, x)
    # where the cavity closes: the inner wall reaches the axis between two samples
    inner: list[tuple[float, float]] = []
    for i in range(len(x)):
        if i and (ri[i] > 0) != (ri[i - 1] > 0):
            lo, hi = (x[i - 1], x[i]) if ri[i] > 0 else (x[i], x[i - 1])       # lo solid, hi hollow
            for _ in range(40):
                mid = 0.5 * (lo + hi)
                if _wall(c, np.array([mid]))[1][0] > 0:
                    hi = mid
                else:
                    lo = mid
            inner.append((hi, 0.0))
        inner.append((float(x[i]), float(ri[i])))
    fore = _shoulder_rect(c["aft_shoulder"] if c["type"] == "nose_cone" and c["flipped"] else c.get("fore_shoulder"))
    aft = _shoulder_rect(None if c["type"] == "nose_cone" and c["flipped"] else c.get("aft_shoulder"))
    loops: list[list] = []

    def joins(sh, r_out: float, r_in: float) -> bool:
        return sh is not None and max(sh[2], r_in) < min(sh[1], r_out) - 1e-7
    loop = [(float(a), float(b)) for a, b in zip(x, ro)]
    if joins(aft, ro[-1], ri[-1]):
        Ls, r, rin, cap = aft
        loop += [(L, r), (L + Ls, r)]
        if rin <= 0:
            loop += [(L + Ls, 0.0), (L, 0.0)] if ri[-1] <= 0 else [(L + Ls, 0.0), (L, 0.0)]
        elif cap > 0:
            loop += [(L + Ls, 0.0), (L + Ls - cap, 0.0), (L + Ls - cap, rin), (L, rin)]
        else:
            loop += [(L + Ls, rin), (L, rin)]
    elif aft is not None:
        loops.append(_tube_loop(L, aft[0], aft[1], aft[2], aft[3]))
    loop += inner[::-1]
    if joins(fore, ro[0], ri[0]):
        Ls, r, rin, cap = fore
        if rin <= 0:
            loop += [(0.0, 0.0), (-Ls, 0.0), (-Ls, r), (0.0, r)]
        elif cap > 0:
            loop += [(0.0, rin), (-Ls + cap, rin), (-Ls + cap, 0.0), (-Ls, 0.0), (-Ls, r), (0.0, r)]
        else:
            loop += [(0.0, rin), (-Ls, rin), (-Ls, r), (0.0, r)]
    elif fore is not None:
        loops.append(_tube_loop(-fore[0], fore[0], fore[1], fore[2], fore[3], cap_front=True))
    return [loop, *loops]


# ----------------------------------------------------------------------------- flat shapes

def _area2(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def _bridge(outer: list[int], hole: list[int], P: np.ndarray) -> list[int]:
    """Join a hole (clockwise) to the outer boundary (counter-clockwise) by a double edge between two points that see each other."""
    m = max(range(len(hole)), key=lambda i: (P[hole[i], 0], P[hole[i], 1]))
    M = P[hole[m]]
    best, bx, k = None, math.inf, len(outer)
    for i in range(k):                                                  # the first outer edge a ray to +x meets
        a, b = P[outer[i]], P[outer[(i + 1) % k]]
        if (a[1] > M[1]) != (b[1] > M[1]) or a[1] == M[1] == b[1]:
            x = max(a[0], b[0]) if a[1] == b[1] else a[0] + (M[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if M[0] <= x < bx:
                bx, best = x, i if a[0] > b[0] else (i + 1) % k
    if best is None:
        raise ValueError("a hole lies outside its plate")
    I, B = np.array([bx, M[1]]), P[outer[best]]
    cand = [best]
    for i in range(k):                                                  # a point inside the triangle hides the far one
        q = P[outer[i]]
        if i != best and _in_triangle(q, M, I, B) and _reflex(outer, i, P):
            cand.append(i)
    pick = min(cand, key=lambda i: (abs(math.atan2(P[outer[i], 1] - M[1], P[outer[i], 0] - M[0])), np.hypot(*(P[outer[i]] - M)))) if len(cand) > 1 else best
    return outer[:pick + 1] + hole[m:] + hole[:m + 1] + outer[pick:]


def _reflex(ring: list[int], i: int, P: np.ndarray) -> bool:
    a, b, c = P[ring[i - 1]], P[ring[i]], P[ring[(i + 1) % len(ring)]]
    return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) < 0


def _in_triangle(q, a, b, c) -> bool:
    s = [(v[0] - u[0]) * (q[1] - u[1]) - (v[1] - u[1]) * (q[0] - u[0]) for u, v in ((a, b), (b, c), (c, a))]
    return all(x >= 0 for x in s) or all(x <= 0 for x in s)


def triangulate(outer, holes=()) -> tuple[np.ndarray, np.ndarray]:
    """A simple polygon with holes as triangles (ear clipping). Returns (points: outer then the holes, triangles counter-clockwise)."""
    rings = [np.asarray(outer, dtype=float)] + [np.asarray(h, dtype=float) for h in holes]
    P = np.concatenate(rings)
    idx, at = [], 0
    for k, r in enumerate(rings):
        i = list(range(at, at + len(r)))
        at += len(r)
        if (_area2(r) > 0) != (k == 0):
            i.reverse()
        idx.append(i)
    ring = idx[0]
    for h in sorted(idx[1:], key=lambda h: -max(P[i, 0] for i in h)):
        ring = _bridge(ring, h, P)
    X, Y = P[:, 0], P[:, 1]
    scale = float(np.ptp(P, axis=0).max()) or 1.0
    tris, ring = [], list(ring)
    guard = 0
    while len(ring) > 3:
        n = len(ring)
        r = np.array(ring)
        a, c = np.roll(r, 1), np.roll(r, -1)
        cr = (X[r] - X[a]) * (Y[c] - Y[r]) - (Y[r] - Y[a]) * (X[c] - X[r])
        reflex = np.unique(r[cr <= 1e-15 * scale * scale])
        rx, ry = X[reflex], Y[reflex]
        done, cut = False, set()
        # every ear of this pass whose neighbours are still there is cut before the angles are looked at again
        order = sorted((i for i in range(n) if cr[i] > 1e-15 * scale * scale), key=lambda i: -cr[i] / max((X[c[i]] - X[a[i]]) ** 2 + (Y[c[i]] - Y[a[i]]) ** 2, 1e-300))
        for i in order:
            if (i - 1) % n in cut or (i + 1) % n in cut or n - len(cut) <= 3:
                continue
            ia, ib, ic = a[i], r[i], c[i]
            s1 = (X[ib] - X[ia]) * (ry - Y[ia]) - (Y[ib] - Y[ia]) * (rx - X[ia])
            s2 = (X[ic] - X[ib]) * (ry - Y[ib]) - (Y[ic] - Y[ib]) * (rx - X[ib])
            s3 = (X[ia] - X[ic]) * (ry - Y[ic]) - (Y[ia] - Y[ic]) * (rx - X[ic])
            inside = (s1 >= 0) & (s2 >= 0) & (s3 >= 0)
            same = ((rx == X[ia]) & (ry == Y[ia])) | ((rx == X[ib]) & (ry == Y[ib])) | ((rx == X[ic]) & (ry == Y[ic]))
            if np.any(inside & ~same):
                continue
            tris.append((ia, ib, ic))
            cut.add(i)
            done = True
        if not done:                                                   # only slivers left: cut the flattest point
            i = int(np.argmin(np.abs(cr)))
            tris.append((a[i], r[i], c[i]))
            cut.add(i)
            guard += 1
            if guard > 4 * len(P):
                raise ValueError("the outline crosses itself")
        ring = [v for k, v in enumerate(ring) if k not in cut]
    tris.append(tuple(ring))
    return P, np.array(tris, dtype=np.int64)


def plate(outer, holes, z0: float, z1: float) -> Mesh:
    """A flat outline with holes between the planes z0 and z1; coordinates (u, v, z)."""
    P, T = triangulate(outer, holes)
    n = len(P)
    v = np.concatenate([np.column_stack([P, np.full(n, z0)]), np.column_stack([P, np.full(n, z1)])])
    tris = [T[:, ::-1], T + n]
    at = 0
    for k, r in enumerate([outer, *holes]):
        m = len(r)
        i = np.arange(m)
        j = (i + 1) % m
        if (_area2(np.asarray(r, dtype=float)) > 0) != (k == 0):
            i, j = j, i
        i, j = i + at, j + at
        tris += [np.column_stack([i, j, j + n]), np.column_stack([i, j + n, i + n])]
        at += m
    return _outward(Mesh(v, np.concatenate(tris)))


def circle(y: float, z: float, r: float, n: int) -> np.ndarray:
    a = 2.0 * np.pi * np.arange(n) / n
    return np.column_stack([y + r * np.cos(a), z + r * np.sin(a)])


def ring_holes(c: dict, parent: dict | None) -> list[tuple[float, float, float]]:
    """The holes [(y, z, r)] of a centering ring: one per tube of a clustered or offset mount beside it, else the one hole the mass uses.

    The mass properties keep one hole of the ring's inner radius (as OpenRocket does); with a cluster the cut ring is what is built."""
    r = c["inner_radius_m"]
    if r <= 0:
        return []
    for s in (parent or {}).get("children", []):
        if s["type"] != "inner_tube" or abs(s["outer_radius_m"] - r) > 1e-9:
            continue
        rp, rd = s.get("radial_position_m", 0.0), s.get("radial_direction_rad", 0.0)
        off = mp.cluster_offsets(s["cluster"], s["outer_radius_m"], s["cluster_scale"], s["cluster_rotation_rad"], s.get("cluster_points"))
        pts = [(rp * math.cos(rd) + y, rp * math.sin(rd) + z) for y, z in off]
        if len(pts) == 1 and math.hypot(*pts[0]) < 1e-9:
            return [(0.0, 0.0, r)]
        clear = all(math.hypot(*p) + r < c["outer_radius_m"] - 1e-5 for p in pts)
        apart = all(math.dist(pts[i], pts[j]) > 2 * r + 1e-5 for i in range(len(pts)) for j in range(i))
        if clear and apart:
            return [(y, z, r) for y, z in pts]
    return [(0.0, 0.0, r)]


# ----------------------------------------------------------------------------- fins

def fin_outline(c: dict, n_ellipse: int = 721, tab: bool = True) -> list[list[float]]:
    """DES-03, STR-07: the outline to cut, in fin-local coordinates (x along the root from its front, y outward), with the tab in it."""
    if c["type"] == "elliptical_fins":
        pts = finmod.elliptical(c["root_chord_m"], c["span_m"], n_ellipse).outline
        pts[0][1] = pts[-1][1] = 0.0
    else:
        pts = [list(p) for p in mp.fin_planform(c).outline]
        if c["type"] == "trapezoid_fins" and c["tip_chord_m"] <= 0:
            pts.pop(2)
    tr = finmod.tab_rect(c.get("tab") or {}, mp.length_of(c)) if tab else None
    if tr and abs(pts[0][1]) < 1e-9 and abs(pts[-1][1]) < 1e-9:
        x0, x1, y0, _ = tr
        pts = pts + [[x1, 0.0], [x1, y0], [x0, y0], [x0, 0.0]] if pts[-1][0] > pts[0][0] else pts + [[x0, 0.0], [x0, y0], [x1, y0], [x1, 0.0]]
    out: list[list[float]] = []
    for p in pts:
        if not out or math.dist(p, out[-1]) > 1e-9:
            out.append([float(p[0]), float(p[1])])
    while len(out) > 3 and math.dist(out[0], out[-1]) <= 1e-9:
        out.pop()
    return out


def _slabs(outline) -> list[tuple[float, float, float, float, float, float]] | None:
    """The outline as slabs of one chord each: [(y0, x_le, x_te, y1, x_le, x_te)], or None when a chord splits."""
    P = np.asarray(outline, dtype=float)
    Q = np.roll(P, -1, axis=0)
    ys = np.unique(np.round(P[:, 1], 10))
    out = []
    for y0, y1 in zip(ys[:-1], ys[1:]):
        if y1 - y0 < 1e-8:
            continue
        hit = []
        for a, b in zip(P, Q):
            lo, hi = min(a[1], b[1]), max(a[1], b[1])
            if lo <= y0 + 1e-9 and hi >= y1 - 1e-9 and hi - lo > 1e-9:
                at = [a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]) for y in (y0, y1)]
                hit.append(at)
        if len(hit) != 2:
            return None
        hit.sort(key=lambda h: h[0] + h[1])
        out.append((float(y0), hit[0][0], hit[1][0], float(y1), hit[0][1], hit[1][1]))
    return out or None


def _section_curves(c: dict, n_air: int, n_corner: int):
    """section(chord) -> (x fractions as distances from the leading edge, upper z, lower z), the ends at z = 0 shared by both faces."""
    t = c["thickness_m"]
    if c["cross_section"] == "rounded":
        ph = np.linspace(0.0, np.pi / 2, n_corner + 1)

        def rounded(ch: float):
            r = min(t / 2, ch / 2)
            le, zz = r * (1 - np.cos(ph)), t / 2 * np.sin(ph)
            if ch - 2 * r > 1e-9 * max(ch, 1e-6):
                x = np.concatenate([le, ch - le[::-1]])
                z = np.concatenate([zz, zz[::-1]])
            else:
                x = np.concatenate([le, ch - le[-2::-1], [ch]])
                z = np.concatenate([zz, zz[-2::-1], [0.0]])
            return x, z, -z
        return rounded
    if c["cross_section"] == "bevelled":
        b0 = finmod.bevel_of({**c, "thickness_m": t})

        def bevelled(ch: float):
            b, top = min(b0, ch / 2), t / 2
            if ch - 2 * b > 1e-9 * max(ch, 1e-6):
                x, z = np.array([0.0, b, ch - b, ch]), np.array([0.0, top, top, 0.0])
            else:
                x, z = np.array([0.0, ch / 2, ch / 2, ch]), np.array([0.0, top, top, 0.0])
            return x, z, -z
        return bevelled
    s = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, n_air + 1)))
    af = c.get("airfoil") or {}
    if isinstance(af, dict) and af.get("upper") and af.get("lower"):
        def curve(pts):
            p = np.asarray(pts, dtype=float)
            o = np.argsort(p[:, 0], kind="stable")
            return p[o, 0], p[o, 1]
        (xu, yu), (xl, yl) = curve(af["upper"]), curve(af["lower"])
        x0, x1 = min(xu.min(), xl.min()), max(xu.max(), xl.max())
        g = x0 + (x1 - x0) * np.linspace(0, 1, 2001)
        tm = float(np.max(np.abs(np.interp(g, xu, yu) - np.interp(g, xl, yl)))) or 1.0
        up, lo = np.interp(x0 + (x1 - x0) * s, xu, yu) * t / tm, np.interp(x0 + (x1 - x0) * s, xl, yl) * t / tm
        if np.mean(up) < np.mean(lo):
            up, lo = lo, up
        up, lo = np.maximum(up, lo + t * 1e-3), lo
    else:                                                              # NACA 4-digit symmetric (fins.py)
        up = 5 * t * (0.2969 * np.sqrt(s) - 0.1260 * s - 0.3516 * s ** 2 + 0.2843 * s ** 3 - 0.1015 * s ** 4)
        lo = -up
    for a in (up, lo):
        a[0] = a[-1] = 0.0
    return lambda ch: (s * ch, up, lo)


def _loft(slabs, section, root: float) -> Mesh:
    """Chord sections joined along the span; the two end sections closed. Local (x, y, z), y the span."""
    cmin = max(min(1e-3 * root, 1e-4), 2e-5)

    def sec(y, a, b):
        if b - a < cmin:
            m = (a + b) / 2
            a, b = m - cmin / 2, m + cmin / 2
        x, up, lo = section(b - a)
        ring = np.concatenate([np.column_stack([a + x, up]), np.column_stack([a + x[-2:0:-1], lo[-2:0:-1]])])
        return np.column_stack([ring[:, 0], np.full(len(ring), y), ring[:, 1]])
    rings = []
    for y0, a0, b0, y1, a1, b1 in slabs:
        first = sec(y0, a0, b0)
        if not rings or np.max(np.abs(first - rings[-1])) > 1e-8:
            rings.append(first)
        rings.append(sec(y1, a1, b1))
    m = len(rings[0])
    k = m // 2                                                        # ring: 0 leading edge, 1..k-1 upper, k trailing edge, k+1.. lower
    v = np.concatenate(rings)
    i = np.arange(m)
    j = (i + 1) % m
    tris = []
    for r in range(len(rings) - 1):
        a, b = r * m, (r + 1) * m
        tris += [np.column_stack([a + i, b + i, b + j]), np.column_stack([a + i, b + j, a + j])]
    for at, flip in ((0, False), ((len(rings) - 1) * m, True)):
        up = at + np.arange(0, k + 1)
        lo = at + np.concatenate([[0], np.arange(m - 1, k, -1), [k]])
        cap = [(up[0], up[1], lo[1]), (up[k - 1], up[k], lo[k - 1])]
        for q in range(1, k - 1):
            cap += [(up[q], up[q + 1], lo[q + 1]), (up[q], lo[q + 1], lo[q])]
        cap = np.array(cap)
        tris.append(cap[:, ::-1] if flip else cap)
    mesh = Mesh(v, np.concatenate(tris))
    return _outward(mesh)


def fin_shells(c: dict, rb: float, d: dict) -> tuple[list[Mesh], list[str]]:
    """One fin: local meshes with the root at y = rb, and what could not be shown."""
    t, notes = c["thickness_m"], []
    if t <= 0:
        t = MIN_WALL
        notes.append("they have no thickness and are made 0.5 mm thick")
    outline = fin_outline(c, d["ellipse"], tab=False)
    if c["cross_section"] != "square":
        slabs = _slabs(outline)
        if slabs is None:
            notes.append(f"the {c['cross_section']} edges are left square: the outline has a notch the rounding cannot follow")
        else:
            shells = [_loft(slabs, _section_curves({**c, "thickness_m": t}, d["airfoil"], d["corner"]), max(mp.length_of(c), 1e-6))]
            tr = finmod.tab_rect(c.get("tab") or {}, mp.length_of(c))
            if tr:
                x0, x1, y0, y1 = tr
                shells.append(plate([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], [], -t / 2, t / 2))
            return [Mesh(m.v + np.array([0.0, rb, 0.0]), m.f) for m in shells], notes
    m = plate(fin_outline(c, d["ellipse"]), [], -t / 2, t / 2)
    return [Mesh(m.v + np.array([0.0, rb, 0.0]), m.f)], notes


# ----------------------------------------------------------------------------- parts

def _turned(m: Mesh, cant: float, x_mid: float) -> Mesh:
    """A fin's cant: turned about the radial line through the middle of its root."""
    if not cant:
        return m
    ca, sa = math.cos(cant), math.sin(cant)
    v = m.v.copy()
    dx = m.v[:, 0] - x_mid
    v[:, 0] = x_mid + dx * ca - m.v[:, 2] * sa
    v[:, 2] = dx * sa + m.v[:, 2] * ca
    return Mesh(v, m.f)


def addon_outline(c: dict) -> list[list[float]]:
    """The side profile of an add-on (x, height above the body), as the 2-D view draws it."""
    L, hh = c["length_m"], c["height_m"]
    nose = min(c["nose_length_m"], L) if c["addon_kind"] in ("camera_shroud", "raceway", "fairing") else 0.0
    tail = min(nose, L - nose) * (1.0 - c["base_fraction"] if c["addon_kind"] == "camera_shroud" else 1.0) if nose > 0 else 0.0
    pts = [[0.0, 0.0], [nose, hh], [L - tail, hh], [L, 0.0]]
    return [p for i, p in enumerate(pts) if i == 0 or math.dist(p, pts[i - 1]) > 1e-9]


def _addon(c: dict, rb: float, d: dict) -> Mesh:
    """The side profile across the width, its foot on the body's curve (a flat foot when it is wider than the body)."""
    w = c["width_m"]
    k = 2 * d["corner"]
    z = np.linspace(-w / 2, w / 2, k + 1)
    foot = np.sqrt(np.maximum(rb * rb - z * z, 0.0)) - rb if rb > w / 2 else np.zeros_like(z)
    prof = addon_outline(c)
    L = c["length_m"]
    # one closed ring per station across the width: along the foot, then back over the top
    xs = np.linspace(0.0, L, 2)
    rings = []
    for zz, yy in zip(z, foot):
        ring = [[x, yy, zz] for x in xs]
        ring += [[p[0], p[1] if 0 < i < len(prof) - 1 else 0.0, zz] for i, p in reversed(list(enumerate(prof)))]
        rings.append(ring)
    R = np.array(rings, dtype=float)
    m = R.shape[1]
    v = R.reshape(-1, 3)
    i, j = np.arange(m), (np.arange(m) + 1) % m
    tris = []
    for r in range(k):
        a, b = r * m, (r + 1) * m
        tris += [np.column_stack([a + i, b + i, b + j]), np.column_stack([a + i, b + j, a + j])]
    _, T = triangulate(R[0][:, :2] - np.array([[0.0, 0.0]])) if _area2(R[0][:, :2]) else (None, np.zeros((0, 3), dtype=np.int64))
    tris += [T, T[:, ::-1] + k * m]
    out = Mesh(v, np.concatenate(tris))
    return _weld(_consistent(out, len(T)))


def _consistent(m: Mesh, _n: int) -> Mesh:
    """End caps and sides of a swept ring run the same way round (the caps are flipped when they do not)."""
    if edge_faults(_weld(m))[1] == 0:
        return m
    f = m.f.copy()
    f[-2 * _n:] = f[-2 * _n:, ::-1]
    return Mesh(m.v, f)


def _weld(m: Mesh, tol: float = 1e-10) -> Mesh:
    """Equal points become one; triangles that lose a side are dropped."""
    key = np.round(m.v / tol).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    f = inv.ravel()[m.f]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    return _outward(Mesh(m.v[first], f))


def _rail_button(c: dict, n: int) -> Mesh:
    """Foot, neck and flange turned about the radial direction, standing on the body (y = 0), the axis at x = outer radius."""
    ro, ri = c["outer_diameter_m"] / 2.0, min(c["inner_diameter_m"], c["outer_diameter_m"]) / 2.0
    hb, hf, h = c["base_height_m"], c["flange_height_m"], c["height_m"]
    if hb + hf >= h or ri <= 0 or ri >= ro:
        loop = [(0.0, 0.0), (0.0, ro), (max(h, hb + hf), ro), (max(h, hb + hf), 0.0)]
    else:
        loop = [(0.0, 0.0), (0.0, ro), (hb, ro), (hb, ri), (h - hf, ri), (h - hf, ro), (h, ro), (h, 0.0)]
        if hb <= 0:
            loop = [(0.0, 0.0), (0.0, ri), *loop[4:]]
        if hf <= 0:
            loop = [*[p for p in loop if p[0] < h], (h, ri), (h, 0.0)]
    m = revolve(loop, n)
    return _outward(Mesh(np.column_stack([m.v[:, 1] + ro, m.v[:, 0], m.v[:, 2]]), m.f))


def shells_of(c: dict, parent: dict | None, x_in_parent: float, detail: str = "fine") -> tuple[list[Mesh], list[str]]:
    """The local meshes of one instance of component `c`, and notes on what they leave out."""
    d = DETAIL[detail]
    n, t = d["round"], c["type"]
    notes: list[str] = []
    if t in ("nose_cone", "transition"):
        if c["length_m"] <= 0:
            return [], ["it has no length"]
        if not c.get("filled") and c["thickness_m"] <= 0:
            notes.append("it has no wall thickness and is made solid")
        return [revolve(lp, n) for lp in body_loops(c, d["axial"])], notes
    if t in ("body_tube", "inner_tube", "tube_coupler", "engine_block", "launch_lug", "tube_fins", "bulkhead", "centering_ring"):
        L, ro = c["length_m"], c["outer_radius_m"]
        if L <= 0 or ro <= 0:
            return [], ["it has no size"]
        if t == "centering_ring":
            holes = ring_holes(c, parent)
            if len(holes) > 1 or (holes and math.hypot(holes[0][0], holes[0][1]) > 1e-9):
                m = plate(circle(0, 0, ro, n), [circle(y, z, r, n // 2) for y, z, r in holes], 0.0, L)
                return [_outward(Mesh(m.v[:, [2, 0, 1]], m.f))], notes
            ri = min(c["inner_radius_m"], ro)
        elif t == "bulkhead" or c.get("filled"):
            ri = 0.0
        else:
            ri = max(ro - c["thickness_m"], 0.0)
        if ri >= ro - 1e-7:
            ri = max(ro - min(MIN_WALL, ro * 0.2), 0.0)
            notes.append("it has no wall thickness and is made 0.5 mm thick")
        m = revolve(_tube_loop(0.0, L, ro, ri), n)
        if t == "tube_fins":
            m = Mesh(m.v + np.array([0.0, (mp.outer_radius_at(parent) if parent else 0.0) + ro, 0.0]), m.f)
        return [m], notes
    if t in FLAT_FINS:
        rb = mp.outer_radius_at(parent, max(x_in_parent, 0.0)) if parent is not None else 0.0
        if mp.fin_planform(c).area <= 0:
            return [], ["it has no area"]
        shells, notes = fin_shells(c, rb, d)
        return [_turned(m, c.get("cant_rad", 0.0), mp.length_of(c) / 2) for m in shells], notes
    if t == "rail_button":
        return ([_rail_button(c, max(n // 2, 16))], notes) if c["outer_diameter_m"] > 0 and c["height_m"] > 0 else ([], ["it has no size"])
    if t == "add_on":
        if min(c["length_m"], c["width_m"], c["height_m"]) <= 0:
            return [], ["it has no size"]
        return [_addon(c, mp.outer_radius_at(parent, max(x_in_parent, 0.0)) if parent is not None else 0.0, d)], notes
    if t in model.PACKED_TYPES:
        r = c.get("packed_radius_m") or (mp.inner_radius(parent) * 0.9 if parent is not None else 0.0)
        L = c["packed_length_m"]
        return ([revolve(_tube_loop(0.0, L, r, 0.0), n)], notes) if r > 0 and L > 0 else ([], ["it has no packed size"])
    return [], notes


def analytic_volume(c: dict, parent: dict | None, x_in_parent: float = 0.0) -> float:
    """The volume of one instance in closed form, or the one the mass properties integrate (no fillets; a ring with the holes it is cut
    with; an add-on from its outline and width). For the checks and the export report."""
    t = c["type"]
    if t in ("nose_cone", "transition"):
        v = shapes.revolve(mp.profile(c).radius, c["length_m"], c["thickness_m"], c["filled"]).volume
        for key in ("fore_shoulder", "aft_shoulder"):
            sh = c.get(key)
            if sh and sh["length"] > 0 and sh["radius"] > 0 and sh["thickness"] > 0:
                r, ri = sh["radius"], max(sh["radius"] - sh["thickness"], 0.0)
                v += math.pi * (r * r - ri * ri) * sh["length"] + (math.pi * ri * ri * min(sh["thickness"], sh["length"]) if sh["capped"] else 0.0)
        return v
    if t in ("body_tube", "inner_tube", "tube_coupler", "engine_block", "launch_lug", "tube_fins", "bulkhead"):
        ri = 0.0 if t == "bulkhead" or c.get("filled") else max(c["outer_radius_m"] - c["thickness_m"], 0.0)
        return math.pi * (c["outer_radius_m"] ** 2 - ri * ri) * c["length_m"]
    if t == "centering_ring":
        return math.pi * (c["outer_radius_m"] ** 2 - sum(r * r for _, _, r in ring_holes(c, parent))) * c["length_m"]
    if t in FLAT_FINS:
        pf = mp.fin_planform(c)
        af = c.get("airfoil")
        v = finmod.section_volume(pf, c["thickness_m"], c["cross_section"], af.get("kappa") if isinstance(af, dict) else None, finmod.bevel_of(c))
        tr = finmod.tab_rect(c.get("tab") or {}, pf.root_chord)
        return v + ((tr[1] - tr[0]) * (tr[3] - tr[2]) * c["thickness_m"] if tr else 0.0)
    if t == "rail_button":
        ro, ri = c["outer_diameter_m"] / 2.0, c["inner_diameter_m"] / 2.0
        flat = c["base_height_m"] + c["flange_height_m"]
        return math.pi * (ro * ro * flat + ri * ri * max(c["height_m"] - flat, 0.0))
    if t == "add_on":
        p, w = np.asarray(addon_outline(c)), c["width_m"]
        rb = mp.outer_radius_at(parent, max(x_in_parent, 0.0)) if parent is not None else 0.0
        seg = w * rb - (w / 2 * math.sqrt(rb * rb - w * w / 4) + rb * rb * math.asin(w / (2 * rb))) if rb > w / 2 else 0.0
        return abs(_area2(p)) / 2 * w + seg * c["length_m"]
    return 0.0


def parts(design: dict, detail: str = "fine", types: tuple[str, ...] = PRINTABLE, ids: set | None = None) -> list[Part]:
    """Every component of the design (normalized) that has a shape, in tree order. `design` is not changed."""
    rocket = model.clone(design["rocket"])
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    out = []
    for c, parent in model.walk(rocket):
        pl = places.get(c["id"])
        if pl is None or c["type"] not in types or (ids is not None and c["id"] not in ids):
            continue
        x_in = pl.instances[0][0] - pl.parent_x if pl.instances else 0.0
        shells, notes = shells_of(c, parent, x_in, detail)
        out.append(Part(c["id"], c["type"], c["name"], shells, list(pl.instances), notes))
    return out


# ----------------------------------------------------------------------------- the 3-D view's payload

def shade(m: Mesh, crease: float = CREASE) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(vertices, normals, triangles) for drawing: points are split where faces meet at a sharp edge, and the edges to draw as lines
    come from `feature_lines`. Normals are weighted by the faces' areas."""
    v, f = m.v, m.f
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    nf = np.cross(b - a, c - a)
    ln = np.linalg.norm(nf, axis=1)
    seen = ln > 1e-16                                      # a sliver without area closes the surface but shows nothing and has no direction
    f, nf, ln = f[seen], nf[seen], ln[seen]
    un = nf / ln[:, None]
    corner_v = f.ravel()
    corner_f = np.repeat(np.arange(len(f)), 3)
    order = np.argsort(corner_v, kind="stable")
    cv, cf = corner_v[order], corner_f[order]
    start = np.flatnonzero(np.r_[True, cv[1:] != cv[:-1]])
    count = np.diff(np.r_[start, len(cv)])
    # all pairs of corners that share a point: sum the neighbours' face normals that are within the crease angle
    grp = np.repeat(np.arange(len(start)), count)
    rep = count[grp]
    left = np.repeat(np.arange(len(cv)), rep)
    off = np.arange(len(left)) - np.repeat(np.cumsum(np.r_[0, rep[:-1]]), rep)
    right = start[grp[left]] + off
    ok = np.einsum("ij,ij->i", un[cf[left]], un[cf[right]]) >= math.cos(crease)
    nn = np.zeros((len(cv), 3))
    np.add.at(nn, left[ok], nf[cf[right[ok]]])
    ll = np.linalg.norm(nn, axis=1)
    nn = np.where(ll[:, None] > 1e-18, nn / np.where(ll > 0, ll, 1.0)[:, None], un[cf])
    key = np.column_stack([cv, np.round(nn * 1e4).astype(np.int64)])
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    idx = np.empty(len(cv), dtype=np.int64)
    idx[order] = inv.ravel()
    return v[cv[first]], nn[first], idx.reshape(-1, 3)


def feature_lines(m: Mesh, angle: float = math.radians(20.0)) -> np.ndarray:
    """The edges (pairs of points, (k, 2, 3)) where the surface turns by more than `angle`: what the wireframe draws besides the rings."""
    v, f = m.v, m.f
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    nf = np.cross(b - a, c - a)
    un = nf / np.maximum(np.linalg.norm(nf, axis=1), 1e-300)[:, None]
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    fi = np.tile(np.arange(len(f)), 3)
    key = e.min(axis=1) * (len(v) + 1) + e.max(axis=1)
    o = np.argsort(key, kind="stable")
    k = key[o]
    same = np.flatnonzero(k[1:] == k[:-1])
    i, j = o[same], o[same + 1]
    sharp = np.einsum("ij,ij->i", un[fi[i]], un[fi[j]]) < math.cos(angle)
    return v[e[i[sharp]]]
