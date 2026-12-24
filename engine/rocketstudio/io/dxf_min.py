"""Minimal ASCII DXF reader and writer for port outlines and motor drawings (SOL-02 custom
ports from DXF; SOL-10 section and port drawings). Our own small code, standard library only:
it reads the 2-D entities a port outline is drawn with and writes R12-style files every CAD
program opens. (ezdxf, cleared in T0, arrives with the nozzle contour work in T9.)

Reader: LINE, CIRCLE, ARC, LWPOLYLINE and POLYLINE/VERTEX (bulges become arcs), in the ENTITIES
section; $INSUNITS gives the unit (1 inch, 2 foot, 4 mm, 5 cm, 6 m; none: the `unit` argument,
millimetres by default). Other entities are counted and named in the warnings, never guessed.
`port_polygons` turns the result into closed outlines in metres: closed polylines and circles
directly, loose lines and arcs chained end to end when they close. Never raises anything but
MotorFileError (QA-02).

Writer: `write(entities)` with ("line", x1, y1, x2, y2), ("circle", cx, cy, r),
("polyline", [[x, y], ...], closed), ("text", x, y, height, words) (T24; the reader counts text as another entity), each with a layer name; coordinates in metres, written in
millimetres with 6 decimals ($INSUNITS 4), so a re-read returns them within 1e-9 m.
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from .errors import MotorFileError, decode

MAX_BYTES = 5_000_000
MAX_ENTITIES = 5000
MAX_VERTICES = 20000
ARC_STEP = math.radians(2.0)
UNITS = {0: None, 1: 0.0254, 2: 0.3048, 4: 1e-3, 5: 1e-2, 6: 1.0}
UNIT_NAMES = {"mm": 1e-3, "cm": 1e-2, "m": 1.0, "in": 0.0254, "ft": 0.3048}
JOIN_TOL = 1e-6          # m: end points closer than this are the same point


def _pairs(text: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    if lines and lines[0].startswith("AutoCAD Binary DXF"):
        raise MotorFileError("DXF_BINARY", "binary DXF files are not supported", fix="save the drawing as ASCII DXF")
    if len(lines) < 4:
        raise MotorFileError("DXF_EMPTY", "the DXF file holds no entities")
    out = []
    for i in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[i].strip())
        except ValueError:
            raise MotorFileError("DXF_BAD_CODE", f"line {i + 1}: expected a group code, found {lines[i].strip()[:20]!r}") from None
        out.append((code, lines[i + 1].strip()))
    return out


def _num(v: str, what: str) -> float:
    try:
        x = float(v)
    except ValueError:
        raise MotorFileError("DXF_BAD_NUMBER", f"{what} is not a number ({v[:20]!r})") from None
    if not math.isfinite(x) or abs(x) > 1e9:
        raise MotorFileError("DXF_BAD_NUMBER", f"{what} is not a usable number")
    return x


def _arc_points(cx, cy, r, a0, a1) -> list[list[float]]:
    """Points along a counter-clockwise arc from angle a0 to a1 (radians)."""
    while a1 <= a0:
        a1 += 2.0 * math.pi
    n = max(2, int(math.ceil((a1 - a0) / ARC_STEP)))
    return [[cx + r * math.cos(a0 + (a1 - a0) * k / n), cy + r * math.sin(a0 + (a1 - a0) * k / n)] for k in range(n + 1)]


def _bulge_points(p, q, bulge) -> list[list[float]]:
    """Points after p up to and including q along the arc with this bulge (tan of a quarter of
    the included angle, positive counter-clockwise)."""
    if abs(bulge) < 1e-12:
        return [list(q)]
    dx, dy = q[0] - p[0], q[1] - p[1]
    chord = math.hypot(dx, dy)
    if chord == 0:
        return [list(q)]
    theta = 4.0 * math.atan(bulge)
    r = chord / (2.0 * math.sin(abs(theta) / 2.0))
    mx, my = 0.5 * (p[0] + q[0]), 0.5 * (p[1] + q[1])
    h = math.sqrt(max(r * r - 0.25 * chord * chord, 0.0))
    sgn = 1.0 if bulge > 0 else -1.0
    if abs(theta) > math.pi:
        h = -h
    cx, cy = mx - sgn * h * dy / chord, my + sgn * h * dx / chord
    a0 = math.atan2(p[1] - cy, p[0] - cx)
    n = max(2, int(math.ceil(abs(theta) / ARC_STEP)))
    return [[cx + r * math.cos(a0 + theta * k / n), cy + r * math.sin(a0 + theta * k / n)] for k in range(1, n)] + [list(q)]


def read(data: bytes | str, unit: str = "mm") -> dict[str, Any]:
    """Entities of an ASCII DXF file, in metres: {"polylines": [{"points", "closed", "layer"}],
    "circles": [{"centre", "radius", "layer"}], "unit_m", "warnings"}."""
    if unit not in UNIT_NAMES:
        raise MotorFileError("DXF_BAD_UNIT", f"unknown unit {unit!r}", fix=", ".join(UNIT_NAMES))
    pairs = _pairs(decode(data, "DXF", MAX_BYTES))
    scale = None
    for i, (c, v) in enumerate(pairs[:-1]):
        if c == 9 and v == "$INSUNITS" and pairs[i + 1][0] == 70:
            try:
                scale = UNITS.get(int(pairs[i + 1][1]))
            except ValueError:
                scale = None
            break
    warnings = []
    if scale is None:
        scale = UNIT_NAMES[unit]
        warnings.append(f"the file does not state its unit; {unit} assumed")
    # entities: from "0 SECTION / 2 ENTITIES" to "0 ENDSEC"
    start = next((i + 2 for i in range(len(pairs) - 1) if pairs[i] == (0, "SECTION") and pairs[i + 1] == (2, "ENTITIES")), None)
    if start is None:
        raise MotorFileError("DXF_NO_ENTITIES", "the DXF file has no ENTITIES section")
    ents: list[list[tuple[int, str]]] = []
    for c, v in pairs[start:]:
        if c == 0:
            if v == "ENDSEC":
                break
            if len(ents) >= MAX_ENTITIES * 40:
                raise MotorFileError("DXF_TOO_LARGE", "too many entities in the DXF file")
            ents.append([(0, v)])
        elif ents:
            ents[-1].append((c, v))
    polylines, circles, skipped = [], [], {}
    open_poly: dict | None = None
    n_ent = 0

    def get(e, code, default=None):
        return next((v for c, v in e if c == code), default)

    for e in ents:
        kind = e[0][1]
        layer = str(get(e, 8, "0"))[:64]
        if kind == "VERTEX":
            if open_poly is not None:
                if len(open_poly["raw"]) >= MAX_VERTICES:
                    raise MotorFileError("DXF_TOO_LARGE", f"a polyline has more than {MAX_VERTICES} vertices")
                open_poly["raw"].append((_num(get(e, 10, "0"), "vertex x"), _num(get(e, 20, "0"), "vertex y"),
                                         _num(get(e, 42, "0"), "bulge")))
            continue
        if kind == "SEQEND":
            if open_poly is not None:
                polylines.append(open_poly)
                open_poly = None
            continue
        n_ent += 1
        if n_ent > MAX_ENTITIES:
            raise MotorFileError("DXF_TOO_LARGE", f"more than {MAX_ENTITIES} entities in the DXF file")
        if kind == "LINE":
            polylines.append({"raw": [(_num(get(e, 10, "0"), "line x"), _num(get(e, 20, "0"), "line y"), 0.0),
                                      (_num(get(e, 11, "0"), "line x"), _num(get(e, 21, "0"), "line y"), 0.0)],
                              "closed": False, "layer": layer})
        elif kind == "CIRCLE":
            r = _num(get(e, 40, "0"), "circle radius")
            if r <= 0:
                raise MotorFileError("DXF_BAD_NUMBER", "a circle has no radius")
            circles.append({"centre": [_num(get(e, 10, "0"), "circle x") * scale, _num(get(e, 20, "0"), "circle y") * scale],
                            "radius": r * scale, "layer": layer})
        elif kind == "ARC":
            r = _num(get(e, 40, "0"), "arc radius")
            if r <= 0:
                raise MotorFileError("DXF_BAD_NUMBER", "an arc has no radius")
            pts = _arc_points(_num(get(e, 10, "0"), "arc x"), _num(get(e, 20, "0"), "arc y"), r,
                              math.radians(_num(get(e, 50, "0"), "arc angle")), math.radians(_num(get(e, 51, "0"), "arc angle")))
            polylines.append({"raw": [(x, y, 0.0) for x, y in pts], "closed": False, "layer": layer})
        elif kind == "LWPOLYLINE":
            raw, x = [], None
            for c, v in e:
                if c == 10:
                    x = _num(v, "vertex x")
                elif c == 20 and x is not None:
                    if len(raw) >= MAX_VERTICES:
                        raise MotorFileError("DXF_TOO_LARGE", f"a polyline has more than {MAX_VERTICES} vertices")
                    raw.append([x, _num(v, "vertex y"), 0.0])
                    x = None
                elif c == 42 and raw:
                    raw[-1][2] = _num(v, "bulge")
            flags = int(_num(get(e, 70, "0"), "polyline flags"))
            polylines.append({"raw": [tuple(p) for p in raw], "closed": bool(flags & 1), "layer": layer})
        elif kind == "POLYLINE":
            flags = int(_num(get(e, 70, "0"), "polyline flags"))
            open_poly = {"raw": [], "closed": bool(flags & 1), "layer": layer}
        else:
            skipped[kind[:32]] = skipped.get(kind[:32], 0) + 1
    if open_poly is not None:
        polylines.append(open_poly)
    out_polys = []
    for p in polylines:
        raw = p.pop("raw")
        if len(raw) < 2:
            continue
        pts = [[raw[0][0], raw[0][1]]]
        seq = raw + ([raw[0]] if p["closed"] else [])
        for a, b in zip(seq, seq[1:]):
            pts += _bulge_points((a[0], a[1]), (b[0], b[1]), a[2])
        if p["closed"] and len(pts) > 1:
            pts.pop()                                   # the closing point repeats the first
        if len(pts) > MAX_VERTICES:
            raise MotorFileError("DXF_TOO_LARGE", f"a polyline has more than {MAX_VERTICES} points after its arcs are drawn")
        p["points"] = [[x * scale, y * scale] for x, y in pts]
        out_polys.append(p)
    if skipped:
        warnings.append("not read: " + ", ".join(f"{n} {k}" for k, n in sorted(skipped.items())))
    return {"polylines": out_polys, "circles": circles, "unit_m": scale, "warnings": warnings}


def port_polygons(doc: dict[str, Any], circle_points: int = 180) -> tuple[list[list[list[float]]], list[str]]:
    """Closed outlines (metres) of a read DXF: closed polylines, circles, and open pieces chained
    end to end when they close. Open pieces that do not close are named in the warnings."""
    polys: list[list[list[float]]] = []
    warnings = list(doc.get("warnings") or [])
    for c in doc.get("circles") or []:
        cx, cy = c["centre"]
        polys.append([[cx + c["radius"] * math.cos(2 * math.pi * k / circle_points),
                       cy + c["radius"] * math.sin(2 * math.pi * k / circle_points)] for k in range(circle_points)])
    loose = []
    for p in doc.get("polylines") or []:
        pts = p["points"]
        if p["closed"] and len(pts) >= 3:
            polys.append(pts)
        elif len(pts) >= 3 and math.dist(pts[0], pts[-1]) <= JOIN_TOL:
            polys.append(pts[:-1])
        elif len(pts) >= 2:
            loose.append([list(q) for q in pts])
    # chain loose pieces
    while loose:
        chain = loose.pop()
        grown = True
        while grown and math.dist(chain[0], chain[-1]) > JOIN_TOL:
            grown = False
            for i, piece in enumerate(loose):
                if math.dist(chain[-1], piece[0]) <= JOIN_TOL:
                    chain += piece[1:]
                elif math.dist(chain[-1], piece[-1]) <= JOIN_TOL:
                    chain += piece[-2::-1]
                elif math.dist(chain[0], piece[-1]) <= JOIN_TOL:
                    chain = piece[:-1] + chain
                elif math.dist(chain[0], piece[0]) <= JOIN_TOL:
                    chain = piece[:0:-1] + chain
                else:
                    continue
                loose.pop(i)
                grown = True
                break
        if len(chain) >= 4 and math.dist(chain[0], chain[-1]) <= JOIN_TOL:
            polys.append(chain[:-1])
        else:
            warnings.append(f"an open outline of {len(chain)} points was left out (its ends do not meet)")
    if not polys:
        raise MotorFileError("DXF_NO_OUTLINE", "no closed outline found in the DXF file",
                             why="; ".join(warnings)[:300], fix="draw the port as closed polylines or circles")
    return polys, warnings


def write(entities: Sequence[tuple], comment: str = "") -> str:
    """R12-style ASCII DXF text; coordinates in metres in, millimetres in the file."""
    out: list[str] = []

    def g(code: int, value: Any) -> None:
        out.append(str(code))
        out.append(value if isinstance(value, str) else f"{value * 1000.0:.6f}")

    def gi(code: int, value: int) -> None:
        out.append(str(code))
        out.append(str(int(value)))

    if comment:
        g(999, comment[:200].replace("\n", " "))
    g(0, "SECTION"); g(2, "HEADER"); g(9, "$ACADVER"); g(1, "AC1009"); g(9, "$INSUNITS"); gi(70, 4); g(0, "ENDSEC")
    g(0, "SECTION"); g(2, "ENTITIES")
    for ent in entities:
        kind, layer = ent[0], str(ent[-1])[:31] or "0"
        if kind == "line":
            g(0, "LINE"); g(8, layer); g(10, ent[1]); g(20, ent[2]); g(11, ent[3]); g(21, ent[4])
        elif kind == "circle":
            g(0, "CIRCLE"); g(8, layer); g(10, ent[1]); g(20, ent[2]); g(40, ent[3])
        elif kind == "polyline":
            pts, closed = ent[1], bool(ent[2])
            g(0, "POLYLINE"); g(8, layer); gi(66, 1); gi(70, 1 if closed else 0)
            for x, y in pts:
                g(0, "VERTEX"); g(8, layer); g(10, float(x)); g(20, float(y))
            g(0, "SEQEND")
        elif kind == "text":
            g(0, "TEXT"); g(8, layer); g(10, ent[1]); g(20, ent[2]); g(40, ent[3])
            g(1, "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in str(ent[4]))[:200] or " ")
        else:
            raise MotorFileError("DXF_BAD_ENTITY", f"cannot write entity {kind!r}")
    g(0, "ENDSEC"); g(0, "EOF")
    return "\n".join(out) + "\n"
