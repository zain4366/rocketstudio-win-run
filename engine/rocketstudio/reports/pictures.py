"""Outline drawings to scale: the rocket from the side and the motor cut along its axis (HOME-03, UX-H1, UX-H2, CERT-02; T25, ADR-025).

One picture is {title, box, shapes, width_m, height_m, note, svg}: shapes are {kind, d, pts, closed} in metres, x from the nose tip (or the
motor's forward end) aft, y up. The app's pages draw `shapes` themselves in the theme's colours (js/components/picture.js); reports print them
in the light theme, as vectors, through svg() and drawing(). Everything is read from the project's inputs: nothing is solved here.

    rocket(design, motors)     the side view (rocketstudio.design.scene, the same outlines as the Rocket Designer)
    solid(inputs)              case, grain segments with their cores, nozzle, of the project's solid motor
    hybrid(inputs)             tank, grain and nozzle of the project's hybrid motor
    liquid(values)             injector, chamber, jacket and nozzle of the project's liquid engine, from its result
    catalogue(diameter, length)  the outline of a motor from a library, which gives no more than these two
"""

from __future__ import annotations

import math
from typing import Any
from xml.sax.saxutils import escape

INK, MUTED = "#1d2330", "#5b6474"
FILL = {"body": "#e8edf6", "fin": "#cfdaf0", "internal": None, "recovery": None, "mass": None, "lug": "#cfdaf0", "motor": "#f3d9c9", "case": "#d9dee7", "grain": "#d9b48a",
        "nozzle": "#9aa3b2", "tank": "#dbe9f7", "outline": "#e8edf6"}
STROKE = {"internal": MUTED, "recovery": MUTED, "mass": MUTED}
W, H_MAX, PAD = 480.0, 170.0, 8.0            # points in the PDF, units of the SVG's view box
ORDER = {"motor": 1, "internal": 2, "recovery": 3, "mass": 3, "fin": 5, "lug": 5, "body": 0}


def _shape(kind: str, pts: list, closed: bool = True) -> dict:
    p = [[round(float(x), 6), round(float(y), 6)] for x, y in pts]
    return {"kind": kind, "pts": p, "closed": closed}


def _finish(title: str, shapes: list[dict], note: str = "") -> dict | None:
    shapes = [s for s in shapes if len(s["pts"]) >= 2 and all(math.isfinite(v) for p in s["pts"] for v in p)]
    if not shapes:
        return None
    xs, ys = [p[0] for s in shapes for p in s["pts"]], [p[1] for s in shapes for p in s["pts"]]
    box = [min(xs), min(ys), max(xs), max(ys)]
    if box[2] - box[0] <= 0 or box[3] - box[1] <= 0:
        return None
    for s in shapes:                                                    # the page sets this as the path's d, in millimetres with y down
        s["d"] = "M" + "L".join(f"{p[0] * 1000:g} {-p[1] * 1000:g}" for p in s["pts"]) + ("Z" if s["closed"] else "")
    return {"title": title, "box": box, "width_m": box[2] - box[0], "height_m": box[3] - box[1], "shapes": shapes, "note": note}


# ================================================================================ the rocket

def rocket(design: dict | None, motors: dict | None = None, marks: dict | None = None) -> dict | None:
    """The side view of a design document ({rocket: ...}); marks: {"cg": x, "cp": x} in metres from the nose tip."""
    if not design:
        return None
    from ..design import scene
    sc = scene.build(design, motors)
    shapes = []
    for it in sorted((x for x in sc["side"] if not x["hidden"]), key=lambda x: ORDER.get(x["kind"], 4)):
        for sh in it["shapes"]:
            if sh.get("role") == "shoulder" or it["kind"] == "mass" and (it["x0"] < 0 or it["x1"] > sc["length_m"]):
                continue                                                 # an imported mass may be larger than the rocket it stands for
            seen = set()
            for ly, _lz in sh["inst"]:
                if round(ly, 6) not in seen:                             # parts behind one another are drawn once
                    seen.add(round(ly, 6))
                    shapes.append(_shape(it["kind"], [[x, y + ly] for x, y in sh["poly"]]))
        for f in it["fins"]:
            c = math.cos(f["ang"])
            if abs(c) > 1e-6:                                            # a fin seen edge-on is a line on the body
                shapes.append(_shape("fin", [[f["x0"] + x, f["ly"] + (f["r"] + y) * c] for x, y in f["outline"]]))
    out = _finish("Side view", shapes)
    if out is not None:
        out["marks"] = [{"x": float(v), "label": k.upper()} for k, v in (marks or {}).items() if isinstance(v, (int, float)) and math.isfinite(v)]
    return out


# ================================================================================ motors

def _nozzle(x: float, r_case: float, rt: float, re: float, beta: float) -> tuple[list[dict], float]:
    """Both halves of a conical nozzle whose converging part starts at x; the drawing's converging angle is 45 degrees."""
    beta = beta if 0.03 < beta < 1.4 else math.radians(15)
    xt = x + max(r_case - rt, 0.0)
    xe = xt + max(re - rt, 0.0) / math.tan(beta)
    wall = max(0.12 * r_case, 0.0005)
    half = [[x, r_case], [xt, rt], [xe, re], [xe, min(re + wall, max(r_case, re + wall))], [xt, r_case], [x, r_case]]
    return [_shape("nozzle", half), _shape("nozzle", [[a, -b] for a, b in half])], xe


def _grain(x: float, L: float, ro: float, rc: float) -> list[dict]:
    if rc <= 0:
        return [_shape("grain", [[x, -ro], [x + L, -ro], [x + L, ro], [x, ro]])]
    return [_shape("grain", [[x, rc], [x + L, rc], [x + L, ro], [x, ro]]), _shape("grain", [[x, -rc], [x + L, -rc], [x + L, -ro], [x, -ro]])]


def _f(d: Any, k: str) -> float:
    v = (d or {}).get(k)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 0.0


def solid(inputs: dict | None) -> dict | None:
    """The project's own solid motor. The core of a grain that is not round is drawn as wide as its widest opening."""
    segs = (inputs or {}).get("segments") or []
    noz, hw = (inputs or {}).get("nozzle") or {}, (inputs or {}).get("hardware") or {}
    if not segs:
        return None
    ro = max((_f(s, "outer_diameter_m") for s in segs), default=0.0) / 2
    if ro <= 0:
        return None
    x, gap, shapes, only_round = 0.0, 0.0015, [], True
    for s in segs:
        L, r = _f(s, "length_m"), _f(s, "outer_diameter_m") / 2
        core = _f(s, "core_diameter_m") / 2 or max(_f(s, "tip_radius_m"), 0.0)
        shape = s.get("shape") or "bates"
        if shape in ("end_burner", "end-burner"):
            core = 0.0
        elif shape != "bates":
            only_round = False
            core = min(core + _f(s, "fin_length_m") + _f(s, "slot_length_m"), 0.95 * r)
        shapes += _grain(x, L, r, min(core, 0.98 * r))
        x += L + gap
    end = x - gap
    rt, re = _f(noz, "throat_diameter_m") / 2, _f(noz, "exit_diameter_m") / 2
    rc = max(_f(hw, "outer_diameter_m") / 2, ro * 1.06)
    parts, xe = _nozzle(end + 0.004, ro, rt, re, _f(noz, "half_angle_rad")) if rt > 0 and re > 0 else ([], end)
    fore = min(0.0, -0.05 * end, xe - _f(hw, "length_m")) if _f(hw, "length_m") > 0 else -0.05 * end
    x1 = min(xe, end + 0.004 + max(ro - rt, 0.0)) if parts else end
    case = [_shape("case", [[fore, s * ro], [x1, s * ro], [x1, s * rc], [fore, s * rc]]) for s in (1, -1)]
    head = _shape("case", [[fore, -rc], [fore - 0.25 * rc, -rc], [fore - 0.25 * rc, rc], [fore, rc]])
    return _finish("Motor section", [*case, head, *shapes, *parts], "" if only_round else "Cores that are not round are drawn as wide as their widest opening.")


def hybrid(inputs: dict | None) -> dict | None:
    g, noz, feed = ((inputs or {}).get(k) or {} for k in ("grain", "nozzle", "feed"))
    ro, rc, L = _f(g, "outer_diameter_m") / 2, _f(g, "port_diameter_m") / 2, _f(g, "length_m")
    rt, re = _f(noz, "throat_diameter_m") / 2, _f(noz, "exit_diameter_m") / 2
    if min(ro, rc, L, rt, re) <= 0:
        return None
    ch = 0.6 * ro                                                       # room before and after the grain: drawn, not an input
    parts, xe = _nozzle(L + 2 * ch, ro, rt, re, _f(noz, "half_angle_rad"))
    rcase = 1.08 * ro
    case = [_shape("case", [[0, s * ro], [L + 2 * ch + (ro - rt), s * ro], [L + 2 * ch + (ro - rt), s * rcase], [0, s * rcase]]) for s in (1, -1)]
    head = _shape("case", [[-0.2 * ro, -rcase], [0, -rcase], [0, rcase], [-0.2 * ro, rcase]])
    shapes = [*case, head, *_grain(ch, L, ro, rc), *parts]
    V = _f(feed.get("tank"), "volume_m3")
    if V > 0:
        Lt, x1 = V / (math.pi * ro ** 2), -0.6 * ro
        shapes.append(_shape("tank", [[x1 - Lt, -ro], [x1, -ro], [x1, ro], [x1 - Lt, ro]]))
        shapes.append(_shape("case", [[x1, 0.08 * ro], [-0.2 * ro, 0.08 * ro], [-0.2 * ro, -0.08 * ro], [x1, -0.08 * ro]]))
    return _finish("Motor section", shapes, "The tank is drawn as wide as the grain, with its volume." if V > 0 else "")


def liquid(values: dict | None) -> dict | None:
    """LIQ-04 (T26): the engine cut along its axis. The wall's contour is the engine's; the thickness of its wall is drawn, except a jacket's, which is to scale."""
    c, ch, j = (values or {}).get("contour") or {}, (values or {}).get("chamber") or {}, ((values or {}).get("cooling") or {}).get("jacket") or {}
    xs, rs = c.get("x_m") or [], c.get("r_m") or []
    if len(xs) < 2 or len(xs) != len(rs):
        return None
    rc = _f(ch, "chamber_diameter_m") / 2 or max(rs)
    x0, wall = xs[0], 0.06 * rc
    g = j.get("geometry") or {}
    lo, hi = sorted((_f(g, "x_from_m"), _f(g, "x_to_m")))
    t, h = _f(g, "wall_m"), _f(g, "height_m")
    shapes = []
    for s in (1, -1):
        inner = [[x - x0, s * r] for x, r in zip(xs, rs)]
        if g:                                                           # liner and channels over the cooled length, the plain wall over the rest
            k = next((i for i in range(1, len(xs)) if xs[i] >= hi), len(xs) - 1)
            end = (hi, rs[k - 1] + (rs[k] - rs[k - 1]) * (hi - xs[k - 1]) / (xs[k] - xs[k - 1]))
            cooled = [(x - x0, r) for x, r in [*((x, r) for x, r in zip(xs, rs) if lo - 1e-9 <= x < hi), end]]
            if len(cooled) > 1:
                shapes.append(_shape("tank", [[x, s * r] for x, r in cooled] + [[x, s * (r + t + h)] for x, r in reversed(cooled)]))
            rest = [(x - x0, r) for x, r in [end, *((x, r) for x, r in zip(xs, rs) if x > hi)]]
            if len(rest) > 1:
                shapes.append(_shape("nozzle", [[x, s * r] for x, r in rest] + [[x, s * (r + wall)] for x, r in reversed(rest)]))
        else:
            shapes.append(_shape("nozzle", inner + [[x, s * (abs(y) + wall)] for x, y in reversed(inner)]))
    top = rc + max(t + h, wall)
    plate = max(_f((values or {}).get("dry_mass"), "injector_plate_m"), 0.02 * rc)
    shapes.append(_shape("case", [[-2.0 * plate, -top], [0, -top], [0, top], [-2.0 * plate, top]]))
    return _finish("Engine section", shapes, "Wall thickness outside the cooling jacket is drawn, not calculated." if g else "Wall thickness is drawn, not calculated.")


def catalogue(diameter_m: Any, length_m: Any) -> dict | None:
    r, L = _f({"v": diameter_m}, "v") / 2, _f({"v": length_m}, "v")
    if r <= 0 or L <= 0:
        return None
    noz = [_shape("nozzle", [[L, 0.35 * r], [L + 0.5 * r, 0.6 * r], [L + 0.5 * r, -0.6 * r], [L, -0.35 * r]])]
    return _finish("Motor outline", [_shape("outline", [[0, -r], [L, -r], [L, r], [0, r]]), *noz],
                   "A library motor gives its diameter and length only; its inside is not drawn.")


def motor_of(inputs_of: Any, configuration: dict | None) -> dict | None:
    """The section of the motor the project flies: its own solid or hybrid motor, or the outline of the first library motor.
    inputs_of(module) gives a module's stored inputs."""
    mounts = [m for s in (configuration or {}).get("stages") or [] for m in s.get("mounts") or [] if m.get("motor")]
    own = [str(m["motor"]) for m in mounts if str(m["motor"]).startswith("project:")]
    if own or not mounts:
        for mid, fn in (("solid", solid), ("hybrid", hybrid)):
            if not own or f"project:{mid}" in own:
                p = fn(inputs_of(mid))
                if p is not None:
                    return p
    return next((p for p in (catalogue(m.get("diameter_m"), m.get("length_m")) for m in mounts) if p is not None), None)


# ================================================================================ printed: SVG and reportlab

def _place(pic: dict):
    x0, y0, x1, y1 = pic["box"]
    k = min((W - 2 * PAD) / (x1 - x0), (H_MAX - 2 * PAD) / (y1 - y0))
    head = 14.0 if pic.get("marks") else 0.0
    h = (y1 - y0) * k + 2 * PAD + 2 * head
    ox = (W - (x1 - x0) * k) / 2
    return k, h, lambda x: ox + (x - x0) * k, lambda y: PAD + head + (y - y0) * k


def spec(pic: dict, title: str | None = None) -> dict:
    """The block of a report: the picture with its print-ready SVG."""
    out = {**pic, "title": title or pic["title"]}
    out["svg"] = svg(out)
    return out


def svg(pic: dict) -> str:
    k, h, X, Y = _place(pic)
    o = [f'<svg viewBox="0 0 {W:g} {h:.1f}" class="rp-plot" role="img" aria-label="{escape(pic["title"], {chr(34): "&quot;"})}">',
         f'<rect x="0" y="0" width="{W:g}" height="{h:.1f}" fill="#ffffff"/>']
    for s in pic["shapes"]:
        pts = " ".join(f"{X(x):.2f},{h - Y(y):.2f}" for x, y in s["pts"])
        dash = ' stroke-dasharray="3 2"' if s["kind"] in STROKE else ""
        o.append(f'<{"polygon" if s["closed"] else "polyline"} points="{pts}" fill="{FILL.get(s["kind"]) or "none"}" stroke="{STROKE.get(s["kind"], INK)}" stroke-width="0.7"{dash}/>')
    for i, m in enumerate(pic.get("marks") or []):
        x, up = X(m["x"]), i % 2 == 0
        o.append(f'<line x1="{x:.2f}" y1="{12 if up else h - 12:.2f}" x2="{x:.2f}" y2="{h - Y(0):.2f}" stroke="{INK}" stroke-width="0.9"/>')
        o.append(f'<circle cx="{x:.2f}" cy="{h - Y(0):.2f}" r="3" fill="{INK if up else "#ffffff"}" stroke="{INK}" stroke-width="1"/>')
        o.append(f'<text x="{x:.2f}" y="{9 if up else h - 3:.2f}" font-size="8" text-anchor="middle" fill="{INK}">{escape(m["label"])}</text>')
    return "".join([*o, "</svg>"])


def drawing(pic: dict, sans_bold: str) -> Any:
    from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, PolyLine, Rect, String
    from reportlab.lib.colors import HexColor
    k, h, X, Y = _place(pic)
    d = Drawing(W, h)
    d.add(Rect(0, 0, W, h, fillColor=HexColor("#ffffff"), strokeColor=None))
    for s in pic["shapes"]:
        flat = [v for x, y in s["pts"] for v in (X(x), Y(y))]
        fill, stroke = FILL.get(s["kind"]), HexColor(STROKE.get(s["kind"], INK))
        if s["closed"]:
            d.add(Polygon(flat, fillColor=HexColor(fill) if fill else None, strokeColor=stroke, strokeWidth=0.7, strokeDashArray=[3, 2] if s["kind"] in STROKE else None))
        else:
            d.add(PolyLine(flat, strokeColor=stroke, strokeWidth=0.7))
    for i, m in enumerate(pic.get("marks") or []):
        x, up = X(m["x"]), i % 2 == 0
        d.add(Line(x, h - 12 if up else 12, x, Y(0), strokeColor=HexColor(INK), strokeWidth=0.9))
        d.add(Circle(x, Y(0), 3, fillColor=HexColor(INK if up else "#ffffff"), strokeColor=HexColor(INK), strokeWidth=1))
        d.add(String(x, h - 9 if up else 3, m["label"], fontName=sans_bold, fontSize=8, fillColor=HexColor(INK), textAnchor="middle"))
    return d
