"""Vector plots for the reports (RPT-01, UX-RP3: "every plot rendered as vectors"; T17, ADR-017).

One plot spec gives both pictures: a reportlab Drawing for the PDF (lines, text and paths, no raster) and an SVG string for the
live preview (UX-RP2). Axis ticks are chosen once, in the display unit of the user's unit system, and their labels are numbers of
the report's manifest (Formatter.tick), so the PDF and the preview print the same tick texts. Series arrive in SI and are
converted with the scale and offset the UI's formatter gives for their display kind (no unit table of our own).

Light theme always (UI_SPEC 5.16 RP1): white page, dark ink, the light theme's series colours.
"""

from __future__ import annotations

import math
from typing import Any
from xml.sax.saxutils import escape

from .doc import Formatter

# Light-theme ink and series colours (app/ui/shell/css/tokens.css, [data-theme="light"]); baseline grey dashed (UX-DF1)
INK = "#1d2330"
MUTED = "#5b6474"
GRID = "#d9dee7"
SERIES = ("#1f5fd6", "#c4410c", "#127a4a", "#7a3fc2", "#a36b00", "#0f7c8c")
BASELINE = "#8a93a3"
W, H = 480.0, 220.0                     # points (PDF) / px (SVG viewBox)
ML, MR, MT, MB = 56.0, 14.0, 16.0, 40.0


def nice_ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    """Round tick values covering [lo, hi] (1, 2, 2.5, 5 x 10^k steps)."""
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return [0.0, 1.0]
    if hi <= lo:
        hi = lo + (abs(lo) * 0.1 or 1.0)
    raw = (hi - lo) / max(1, n)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(lo / step) * step
    out, v = [], start
    while v <= hi + step * 1e-9 and len(out) < 20:
        out.append(round(v / step) * step)
        v += step
    if out[-1] < hi - step * 1e-9:
        out.append(out[-1] + step)
    return out


def _sig_for(ticks: list[float]) -> int:
    """Enough significant figures that neighbouring ticks print differently."""
    if len(ticks) < 2:
        return 3
    step = abs(ticks[1] - ticks[0]) or 1.0
    big = max(abs(t) for t in ticks) or 1.0
    return max(2, min(6, int(math.floor(math.log10(big))) - int(math.floor(math.log10(step))) + 1))


def build(fmt: Formatter, key: str, title: str, x: dict, y: dict, series: list[dict], *, y2: dict | None = None) -> dict:
    """Plot spec. x/y: {"kind", "label", "opts"?}; series: [{"name", "x": [SI], "y": [SI], "style": "solid"|"dashed", "baseline"?,
    "axis": "y"|"y2"}]. Returns the block data: title, axis labels with units, tick Nums, the drawing and the SVG."""
    xu, xs, xo = fmt.to_si_factor(x["kind"], x.get("opts"))
    yu, ys, yo = fmt.to_si_factor(y["kind"], y.get("opts"))
    pts = []
    for i, s in enumerate(series):
        pts.append([(a * xs + xo, b * ys + yo) for a, b in zip(s["x"], s["y"])
                    if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)])
    allx = [p[0] for s in pts for p in s] or [0.0, 1.0]
    ally = [p[1] for s in pts for p in s] or [0.0, 1.0]
    xt = nice_ticks(min(allx), max(allx))
    yt = nice_ticks(min(0.0, min(ally)) if min(ally) >= 0 else min(ally), max(ally))
    xsig, ysig = _sig_for(xt), _sig_for(yt)
    ticks = {"x": [{"pos": t, "num": fmt.tick(t, f"{key}.xtick{i}", xsig)} for i, t in enumerate(xt)],
             "y": [{"pos": t, "num": fmt.tick(t, f"{key}.ytick{i}", ysig)} for i, t in enumerate(yt)]}
    xl = f"{x['label']}" + (f" ({xu})" if xu else "")
    yl = f"{y['label']}" + (f" ({yu})" if yu else "")
    styled, legend = [], []
    k = 0
    for s, p in zip(series, pts):
        if s.get("baseline"):
            col = BASELINE
        else:
            col = SERIES[k % len(SERIES)]
            k += 1
        name = s["name"]
        if any(ch.isdigit() for ch in str(name)):                 # a digit in a legend is a number of the manifest too
            legend.append(fmt.label(str(name), f"{key}.legend{len(styled)}"))
            name = legend[-1].text
        styled.append({"name": name, "points": p, "color": col, "dashed": s.get("style") == "dashed" or bool(s.get("baseline"))})
    spec = {"key": key, "title": title, "xlabel": xl, "ylabel": yl, "xr": (xt[0], xt[-1]), "yr": (yt[0], yt[-1]),
            "ticks": ticks, "series": styled, "_legend": legend}
    spec["svg"] = svg(spec)
    return spec


def _mapper(spec: dict):
    (x0, x1), (y0, y1) = spec["xr"], spec["yr"]
    pw, ph = W - ML - MR, H - MT - MB

    def mx(v):
        return ML + (v - x0) / ((x1 - x0) or 1.0) * pw

    def my(v):        # SVG: y down
        return MT + (1.0 - (v - y0) / ((y1 - y0) or 1.0)) * ph
    return mx, my, pw, ph


def _decimate(points: list[tuple[float, float]], n: int = 600) -> list[tuple[float, float]]:
    if len(points) <= n:
        return points
    step = len(points) / n
    out = [points[int(i * step)] for i in range(n)]
    out.append(points[-1])
    return out


def svg(spec: dict) -> str:
    """The preview picture: same ticks, labels and lines as the PDF drawing. Tick labels carry data-n (manifest index set by the
    caller through data-key) so the preview can list them as on-screen numbers."""
    mx, my, pw, ph = _mapper(spec)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:g} {H:g}" class="rp-plot" role="img" aria-label="{escape(spec["title"], {chr(34): "&quot;"})}">',
         f'<rect x="0" y="0" width="{W:g}" height="{H:g}" fill="#ffffff"/>']
    for t in spec["ticks"]["x"]:
        X = mx(t["pos"])
        o.append(f'<line x1="{X:.2f}" y1="{MT:g}" x2="{X:.2f}" y2="{MT + ph:.2f}" stroke="{GRID}" stroke-width="0.6"/>')
        o.append(f'<text x="{X:.2f}" y="{MT + ph + 12:.2f}" font-size="8" text-anchor="middle" fill="{MUTED}" class="rn" data-key="{escape(t["num"].key)}">{escape(t["num"].text)}</text>')
    for t in spec["ticks"]["y"]:
        Y = my(t["pos"])
        o.append(f'<line x1="{ML:g}" y1="{Y:.2f}" x2="{ML + pw:.2f}" y2="{Y:.2f}" stroke="{GRID}" stroke-width="0.6"/>')
        o.append(f'<text x="{ML - 4:g}" y="{Y + 3:.2f}" font-size="8" text-anchor="end" fill="{MUTED}" class="rn" data-key="{escape(t["num"].key)}">{escape(t["num"].text)}</text>')
    o.append(f'<rect x="{ML:g}" y="{MT:g}" width="{pw:.2f}" height="{ph:.2f}" fill="none" stroke="{MUTED}" stroke-width="0.8"/>')
    for s in spec["series"]:
        pts = _decimate(s["points"])
        if len(pts) < 2:
            continue
        d = " ".join(f"{mx(a):.2f},{my(b):.2f}" for a, b in pts)
        dash = ' stroke-dasharray="4 3"' if s["dashed"] else ""
        o.append(f'<polyline points="{d}" fill="none" stroke="{s["color"]}" stroke-width="1.4"{dash}/>')
    o.append(f'<text x="{ML + pw / 2:.2f}" y="{H - 8:g}" font-size="9" text-anchor="middle" fill="{INK}">{escape(spec["xlabel"])}</text>')
    o.append(f'<text x="12" y="{MT + ph / 2:.2f}" font-size="9" text-anchor="middle" fill="{INK}" transform="rotate(-90 12 {MT + ph / 2:.2f})">{escape(spec["ylabel"])}</text>')
    lx = ML + 8
    for s in spec["series"]:
        dash = ' stroke-dasharray="4 3"' if s["dashed"] else ""
        o.append(f'<line x1="{lx:.1f}" y1="{MT + 9:g}" x2="{lx + 16:.1f}" y2="{MT + 9:g}" stroke="{s["color"]}" stroke-width="1.6"{dash}/>')
        o.append(f'<text x="{lx + 20:.1f}" y="{MT + 12:g}" font-size="8" fill="{INK}">{escape(s["name"])}</text>')
        lx += 28 + 4.6 * len(s["name"])
    o.append("</svg>")
    return "".join(o)


def drawing(spec: dict, sans: str, mono: str) -> Any:
    """The PDF picture (reportlab.graphics: vector shapes only)."""
    from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String, Group
    from reportlab.lib.colors import HexColor
    mx, my_svg, pw, ph = _mapper(spec)

    def my(v):                           # PDF: y up
        return H - my_svg(v)
    d = Drawing(W, H)
    d.add(Rect(0, 0, W, H, fillColor=HexColor("#ffffff"), strokeColor=None))
    for t in spec["ticks"]["x"]:
        X = mx(t["pos"])
        d.add(Line(X, H - MT, X, H - MT - ph, strokeColor=HexColor(GRID), strokeWidth=0.6))
        d.add(String(X, H - MT - ph - 10, t["num"].text, fontName=mono, fontSize=7, fillColor=HexColor(MUTED), textAnchor="middle"))
    for t in spec["ticks"]["y"]:
        Y = my(t["pos"])
        d.add(Line(ML, Y, ML + pw, Y, strokeColor=HexColor(GRID), strokeWidth=0.6))
        d.add(String(ML - 4, Y - 2.5, t["num"].text, fontName=mono, fontSize=7, fillColor=HexColor(MUTED), textAnchor="end"))
    d.add(Rect(ML, H - MT - ph, pw, ph, fillColor=None, strokeColor=HexColor(MUTED), strokeWidth=0.8))
    for s in spec["series"]:
        pts = _decimate(s["points"])
        if len(pts) < 2:
            continue
        flat = []
        for a, b in pts:
            flat += [mx(a), my(b)]
        d.add(PolyLine(flat, strokeColor=HexColor(s["color"]), strokeWidth=1.4, strokeDashArray=[4, 3] if s["dashed"] else None))
    d.add(String(ML + pw / 2, 6, spec["xlabel"], fontName=sans, fontSize=8, fillColor=HexColor(INK), textAnchor="middle"))
    g = Group(String(0, 0, spec["ylabel"], fontName=sans, fontSize=8, fillColor=HexColor(INK), textAnchor="middle"))
    g.transform = (0, 1, -1, 0, 12, H - MT - ph / 2)
    d.add(g)
    lx = ML + 8
    for s in spec["series"]:
        d.add(Line(lx, H - MT - 9, lx + 16, H - MT - 9, strokeColor=HexColor(s["color"]), strokeWidth=1.6,
                   strokeDashArray=[4, 3] if s["dashed"] else None))
        d.add(String(lx + 20, H - MT - 12, s["name"], fontName=sans, fontSize=7, fillColor=HexColor(INK)))
        lx += 28 + 4.6 * len(s["name"])
    return d
