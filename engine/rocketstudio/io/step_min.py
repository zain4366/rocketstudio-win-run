"""NOZ-06 (T27): a small writer for STEP files (ISO 10303-21, application protocol 214) of one solid of revolution. Our own code, standard library only, like the
DXF writer (dxf_min.py): a CAD kernel would add 100 MB or more to the app for this one file.

The solid is its closed profile in the (x, r) half plane, turned about the x axis. The profile is a list of segments, each starting where the one before ends, run
so that the material lies on the right hand (clockwise with x to the right and r up); a run along the axis itself is left out. Lengths in metres, written in
millimetres. Segments:

    ("line",   (x0, r0), (x1, r1))                              a cylinder, a cone, or a flat ring or disc
    ("arc",    (x0, r0), (x1, r1), (xc, rc), radius)            the short arc between the points: part of a ring surface (torus)
    ("spline", (x0, r0), (x1, r1), degree, poles, knots, mults) a B-spline curve: a general surface of revolution

Topology: the circle of every profile point off the axis is two half circles, so no face closes on itself; a flat segment is one face, any other two. Nothing in
the file depends on the day, the computer or its folders: the same nozzle gives the same bytes. The time stamp that the format demands is a fixed one.
"""

from __future__ import annotations

import math
from typing import Any, Sequence

MM = 1000.0
STAMP = "2000-01-01T00:00:00"                 # the format asks for a time; a real one would make every file differ
ON_AXIS = 1e-12


class StepError(ValueError):
    pass


def _text(s: str) -> str:
    """A string of the file: ASCII, quotes doubled."""
    return "".join(c if 32 <= ord(c) < 127 else "_" for c in str(s)).replace("\\", "\\\\").replace("'", "''")[:200]


def _real(v: float) -> str:
    v = float(v)
    if not math.isfinite(v):
        raise StepError("a coordinate is not a number")
    if abs(v) < 1e-13:
        return "0."
    s = f"{v:.15g}"
    if "e" in s:
        m, e = s.split("e")
        return f"{m if '.' in m else m + '.'}E{int(e)}"
    return s if "." in s else s + "."


class _File:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self._dirs: dict[tuple, int] = {}
        self._points: dict[tuple, int] = {}

    def add(self, text: str) -> int:
        self.lines.append(text)
        return len(self.lines)

    def direction(self, x: float, y: float, z: float) -> int:
        k = (_real(x), _real(y), _real(z))
        if k not in self._dirs:
            self._dirs[k] = self.add(f"DIRECTION('',({','.join(k)}))")
        return self._dirs[k]

    def point(self, x: float, y: float, z: float) -> int:
        """Metres."""
        k = (_real(x * MM), _real(y * MM), _real(z * MM))
        if k not in self._points:
            self._points[k] = self.add(f"CARTESIAN_POINT('',({','.join(k)}))")
        return self._points[k]

    def placement(self, x: float, y: float, axis: tuple, ref: tuple) -> int:
        return self.add(f"AXIS2_PLACEMENT_3D('',#{self.point(x, y, 0.0)},#{self.direction(*axis)},#{self.direction(*ref)})")


def _ids(items: Sequence[int]) -> str:
    return ",".join(f"#{i}" for i in items)


def _curve(f: _File, seg: tuple, side: float) -> tuple[int, bool]:
    """The profile's curve in the half plane at y > 0 (side 1) or y < 0 (side -1): (its number, does it run from the segment's start to its end)."""
    kind, (x0, r0), (x1, r1) = seg[0], seg[1], seg[2]
    if kind == "line":
        d = math.hypot(x1 - x0, r1 - r0)
        v = f.add(f"VECTOR('',#{f.direction((x1 - x0) / d, side * (r1 - r0) / d, 0.0)},{_real(1.0)})")
        return f.add(f"LINE('',#{f.point(x0, side * r0, 0.0)},#{v})"), True
    if kind == "arc":
        (xc, rc), rad = seg[3], seg[4]
        turn = (x0 - xc) * (r1 - rc) - (r0 - rc) * (x1 - xc)          # > 0: counter-clockwise from start to end with x right and r up
        z = 1.0 if turn * side > 0 else -1.0
        a = f.placement(xc, side * rc, (0.0, 0.0, z), (1.0, 0.0, 0.0))
        return f.add(f"CIRCLE('',#{a},{_real(rad * MM)})"), True
    if kind == "spline":
        _, _, _, degree, poles, knots, mults = seg
        p = [f.point(x, side * r, 0.0) for x, r in poles]
        return f.add(f"B_SPLINE_CURVE_WITH_KNOTS('',{int(degree)},({_ids(p)}),.UNSPECIFIED.,.F.,.F.,({','.join(str(int(m)) for m in mults)}),({','.join(_real(k) for k in knots)}),.UNSPECIFIED.)"), True
    raise StepError(f"unknown segment {kind!r}")


def _surface(f: _File, seg: tuple) -> tuple[int, bool]:
    """(surface, does its own normal point out of the solid) of a segment that is not flat."""
    kind, (x0, r0), (x1, r1) = seg[0], seg[1], seg[2]
    X, Y = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    if kind == "line":
        if abs(r1 - r0) <= 1e-12 * max(r0, r1):
            return f.add(f"CYLINDRICAL_SURFACE('',#{f.placement(min(x0, x1), 0.0, X, Y)},{_real(r0 * MM)})"), x1 > x0
        xs, rs = (x0, r0) if r0 < r1 else (x1, r1)                     # placed at the narrow end, opening along its axis
        opens = (x1 - x0) * (r1 - r0) > 0
        half = math.atan2(abs(r1 - r0), abs(x1 - x0))
        a = f.placement(xs, 0.0, (1.0 if opens else -1.0, 0.0, 0.0), Y)
        return f.add(f"CONICAL_SURFACE('',#{a},{_real(rs * MM)},{_real(half)})"), x1 > x0
    if kind == "arc":
        (xc, rc), rad = seg[3], seg[4]
        mx, mr = 0.5 * (x0 + x1) - xc, 0.5 * (r0 + r1) - rc            # from the centre towards the arc
        outward = mx * -(r1 - r0) + mr * (x1 - x0)                     # against the side the material is not on
        if not rc > rad * 1.0001:                                      # a ring that would cut through itself: the same surface, written as the arc turned about the axis
            c, _ = _curve(f, seg, 1.0)
            return f.add(f"SURFACE_OF_REVOLUTION('',#{c},#{f.add(f'AXIS1_PLACEMENT({chr(39)}{chr(39)},#{f.point(0.0, 0.0, 0.0)},#{f.direction(*X)})')})"), True
        return f.add(f"TOROIDAL_SURFACE('',#{f.placement(xc, 0.0, X, Y)},{_real(rc * MM)},{_real(rad * MM)})"), outward > 0
    c, _ = _curve(f, seg, 1.0)
    axis = f.add(f"AXIS1_PLACEMENT('',#{f.point(0.0, 0.0, 0.0)},#{f.direction(*X)})")
    return f.add(f"SURFACE_OF_REVOLUTION('',#{c},#{axis})"), True


def revolved(profile: Sequence[tuple], *, name: str, description: str = "", program: str = "") -> str:
    """The STEP text of the solid whose profile this is."""
    segs = list(profile)
    if len(segs) < 3:
        raise StepError("a profile needs three segments")
    for a, b in zip(segs, segs[1:] + segs[:1]):
        gap = math.hypot(a[2][0] - b[1][0], a[2][1] - b[1][1])
        if gap > 1e-9 and not (a[2][1] <= ON_AXIS and b[1][1] <= ON_AXIS):
            raise StepError(f"the profile is not closed: a gap of {gap * MM:.3g} mm")
    f = _File()
    X, Y = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    rings: dict[tuple, dict[str, Any]] = {}

    def ring(p: tuple) -> dict[str, Any] | None:
        """The circle of a profile point as two half circles, A from y > 0 over z > 0 to y < 0, B back."""
        x, r = p
        if r <= ON_AXIS:
            return None
        k = (round(x, 11), round(r, 11))
        if k not in rings:
            c = f.add(f"CIRCLE('',#{f.placement(x, 0.0, X, Y)},{_real(r * MM)})")
            v = [f.add(f"VERTEX_POINT('',#{f.point(x, s * r, 0.0)})") for s in (1.0, -1.0)]
            rings[k] = {"v": v, "A": f.add(f"EDGE_CURVE('',#{v[0]},#{v[1]},#{c},.T.)"), "B": f.add(f"EDGE_CURVE('',#{v[1]},#{v[0]},#{c},.T.)")}
        return rings[k]

    def loop(edges: list[tuple[int, bool]]) -> int:
        o = [f.add(f"ORIENTED_EDGE('',*,*,#{e},{'.T.' if ahead else '.F.'})") for e, ahead in edges]
        return f.add(f"EDGE_LOOP('',({_ids(o)}))")

    faces: list[int] = []
    for s in segs:
        (x0, r0), (x1, r1) = s[1], s[2]
        if r0 <= ON_AXIS and r1 <= ON_AXIS:
            continue
        a, b = ring(s[1]), ring(s[2])
        if s[0] == "line" and abs(x1 - x0) <= 1e-12 * max(r0, r1):              # flat: towards -x going outwards, towards +x going inwards
            ahead = r1 < r0
            pl = f.add(f"PLANE('',#{f.placement(x0, 0.0, (1.0 if ahead else -1.0, 0.0, 0.0), Y)})")
            outer, inner = (a, b) if r0 > r1 else (b, a)
            bounds = [f.add(f"FACE_OUTER_BOUND('',#{loop([(outer['A'], True), (outer['B'], True)] if ahead else [(outer['B'], False), (outer['A'], False)])},.T.)")]
            if inner is not None:
                bounds.append(f.add(f"FACE_BOUND('',#{loop([(inner['B'], False), (inner['A'], False)] if ahead else [(inner['A'], True), (inner['B'], True)])},.T.)"))
            faces.append(f.add(f"ADVANCED_FACE('',({_ids(bounds)}),#{pl},.T.)"))
            continue
        if a is None or b is None:
            raise StepError("a sloped segment may not end on the axis")
        side = []
        for i, sgn in enumerate((1.0, -1.0)):
            c, ahead = _curve(f, s, sgn)
            side.append(f.add(f"EDGE_CURVE('',#{a['v'][i]},#{b['v'][i]},#{c},{'.T.' if ahead else '.F.'})"))
        sf, out = _surface(f, s)
        for half, first, last in (("A", 1, 0), ("B", 0, 1)):
            lp = loop([(a[half], True), (side[first], True), (b[half], False), (side[last], False)])
            faces.append(f.add(f"ADVANCED_FACE('',(#{f.add(f'FACE_OUTER_BOUND({chr(39)}{chr(39)},#{lp},.T.)')}),#{sf},{'.T.' if out else '.F.'})"))
    title = _text(name) or "nozzle"
    solid = f.add(f"MANIFOLD_SOLID_BREP('{title}',#{f.add(f'CLOSED_SHELL({chr(39)}{chr(39)},({_ids(faces)}))')})")
    mm = f.add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    rad = f.add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    ster = f.add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    tol = f.add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-7),#{mm},'distance_accuracy_value','confusion accuracy')")
    ctx = f.add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{tol}))GLOBAL_UNIT_ASSIGNED_CONTEXT((#{mm},#{rad},#{ster}))REPRESENTATION_CONTEXT('Context #1','3D Context with UNIT and UNCERTAINTY'))")
    origin = f.add(f"AXIS2_PLACEMENT_3D('',#{f.point(0.0, 0.0, 0.0)},#{f.direction(0.0, 0.0, 1.0)},#{f.direction(1.0, 0.0, 0.0)})")
    shape = f.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('{title}',(#{origin},#{solid}),#{ctx})")
    app = f.add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    f.add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app})")
    product = f.add(f"PRODUCT('{title}','{title}','{_text(description)}',(#{f.add(f'PRODUCT_CONTEXT({chr(39)}{chr(39)},#{app},{chr(39)}mechanical{chr(39)})')}))")
    form = f.add(f"PRODUCT_DEFINITION_FORMATION('','',#{product})")
    d = f.add(f"PRODUCT_DEFINITION('design','',#{form},#{f.add(f'PRODUCT_DEFINITION_CONTEXT({chr(39)}part definition{chr(39)},#{app},{chr(39)}design{chr(39)})')})")
    f.add(f"SHAPE_DEFINITION_REPRESENTATION(#{f.add(f'PRODUCT_DEFINITION_SHAPE({chr(39)}{chr(39)},{chr(39)}{chr(39)},#{d})')},#{shape})")
    f.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{product}))")
    head = ["ISO-10303-21;", "HEADER;", f"FILE_DESCRIPTION(('{_text(description)}'),'2;1');", f"FILE_NAME('{title}','{STAMP}',(''),(''),'{_text(program)}','{_text(program)}','');",
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", "ENDSEC;", "DATA;"]
    return "\n".join(head + [f"#{i} = {t};" for i, t in enumerate(f.lines, 1)] + ["ENDSEC;", "END-ISO-10303-21;"]) + "\n"
