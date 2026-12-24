"""FLT-11 (T23): the flight as a KML 2.2 file: the track in space, the ground track, the pad, the events and where each part lands.

Positions are WGS84 through rocketstudio.flight.geodesy from the pad's latitude and longitude; heights are absolute, above sea level (KML's
altitudeMode absolute), with 9 digits of a degree and 3 of a metre. Element order follows the OGC 2.2 schema (12-147r2 keeps it), which orders
Feature elements before Geometry. Nothing here downloads anything, and the file names no icon or picture on the web, so opening it does not
either (UX-MP1): the map around it is the viewer's.
"""

from __future__ import annotations

import math
from typing import Any
from xml.sax.saxutils import escape

from ..core.appinfo import app_ref
from ..plugins import marks_of
from . import geodesy

NS = "http://www.opengis.net/kml/2.2"
POINTS_MAX = 2000
STYLES = {"track": ("ff2f6fed", 3), "ground": ("990f0f0f", 2), "part": ("ff808080", 2)}


class KmlError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def _text(s: Any) -> str:
    """Escaped, without the control characters XML 1.0 does not allow."""
    return escape("".join(c for c in str(s) if c in "\t\n" or ord(c) >= 32))


def _thin(n: int, keep: int = POINTS_MAX) -> list[int]:
    if n <= keep:
        return list(range(n))
    return sorted({round(i * (n - 1) / (keep - 1)) for i in range(keep)})


def positions(values: dict) -> dict:
    """{"track": [(lat, lon, height above sea level, t)], "events": [...], "parts": [...], "pad": (lat, lon, z)} of a solved flight."""
    site = (values.get("environment") or {}).get("site") or {}
    lat0, lon0, elev = site.get("latitude_deg"), site.get("longitude_deg"), float((values.get("environment") or {}).get("elevation_m") or 0.0)
    if lat0 is None or lon0 is None:
        raise KmlError("NO_SITE_POSITION", "the launch site has no latitude and longitude", "a map file needs the pad's position", "enter them under Launch site, or pick a stored site",
                       "environment.site.latitude_deg")
    s = values.get("series") or {}
    v = s.get("vars") or {}
    if not s.get("t") or not all(k in v for k in ("x_east", "y_north", "altitude")):
        raise KmlError("NO_TRACK", "the flight has no track", "", "run the flight", "flight")
    place = lambda e, n, h: (*geodesy.offset(float(lat0), float(lon0), float(e), float(n)), float(h) + elev)  # noqa: E731
    rows = [(t, e, n, h) for t, e, n, h in zip(s["t"], v["x_east"], v["y_north"], v["altitude"]) if None not in (t, e, n, h)]
    track = [(*place(e, n, h), t) for t, e, n, h in (rows[i] for i in _thin(len(rows)))]

    def at(t):
        lo = max((r for r in rows if r[0] <= t), key=lambda r: r[0], default=rows[0])
        hi = min((r for r in rows if r[0] >= t), key=lambda r: r[0], default=rows[-1])
        f = 0.0 if hi[0] == lo[0] else (t - lo[0]) / (hi[0] - lo[0])
        return tuple(a + f * (b - a) for a, b in zip(lo[1:], hi[1:]))
    events = [{"label": e["label"], "kind": e["kind"], "t_s": e["t_s"], "at": place(*at(e["t_s"]))} for e in values.get("events") or []
              if e.get("kind") in ("apogee", "separation", "drogue", "main", "intermediate", "landing")]
    parts = []
    for p in (values.get("staging") or {}).get("parts") or []:
        tr = p["track"]
        k = _thin(len(tr["t_s"]), 500)
        parts.append({"name": p["name"], "track": [place(tr["x_m"][i], tr["y_m"][i], tr["z_agl_m"][i]) for i in k],
                      "landing": place(p["landing"]["x_m"], p["landing"]["y_m"], 0.0), "t_s": p["landing"]["t_s"]})
    return {"pad": (float(lat0), float(lon0), elev), "track": track, "events": events, "parts": parts}


def _c(p) -> str:
    return f"{p[1]:.9f},{p[0]:.9f},{p[2]:.3f}"


def _line(name: str, style: str, pts: list, mode: str) -> str:
    tess = "<tessellate>1</tessellate>" if mode == "clampToGround" else ""
    return (f"<Placemark><name>{_text(name)}</name><styleUrl>#{style}</styleUrl><LineString>{tess}<altitudeMode>{mode}</altitudeMode>"
            f"<coordinates>{' '.join(_c(p) for p in pts)}</coordinates></LineString></Placemark>")


def _point(name: str, note: str, p, mode: str = "absolute") -> str:
    return (f"<Placemark><name>{_text(name)}</name><description>{_text(note)}</description><Point><altitudeMode>{mode}</altitudeMode>"
            f"<coordinates>{_c(p)}</coordinates></Point></Placemark>")


def write(values: dict, title: str = "Flight") -> str:
    """The KML text of a solved flight."""
    d = positions(values)
    elev = d["pad"][2]
    out = ['<?xml version="1.0" encoding="UTF-8"?>', f'<kml xmlns="{NS}">', "<Document>", f"<name>{_text(title)}</name>",
           f"<description>Simulated flight ({_text(app_ref()['name'])}). Heights are above sea level; the ground is taken as flat at the pad's height."
           + "".join(f" {_text(m[0].upper() + m[1:])}." for m in marks_of(values)) + "</description>"]                    # T25 (FLT-16)
    out += [f'<Style id="{k}"><LineStyle><color>{c}</color><width>{w}</width></LineStyle></Style>' for k, (c, w) in STYLES.items()]
    out.append(_point("Launch pad", f"{elev:.0f} m above sea level", d["pad"]))
    out.append(_line("Flight", "track", [p[:3] for p in d["track"]], "absolute"))
    out.append(_line("Ground track", "ground", [(p[0], p[1], 0.0) for p in d["track"]], "clampToGround"))
    for e in d["events"]:
        out.append(_point(e["label"], f"t = {e['t_s']:.2f} s, {e['at'][2] - elev:.0f} m above the pad", e["at"]))
    for p in d["parts"]:
        out.append(_line(p["name"], "part", p["track"], "absolute"))
        out.append(_point(f"{p['name']} lands", f"t = {p['t_s']:.1f} s; tumbling or its own recovery device (estimate)", p["landing"]))
    return "\n".join([*out, "</Document>", "</kml>"]) + "\n"


def read_back(text: str) -> list[list[tuple[float, float, float]]]:
    """Every coordinates element as (lat, lon, height): the check that the file says what the flight did."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text.encode("utf-8"))
    out = []
    for el in root.iter(f"{{{NS}}}coordinates"):
        out.append([(float(c[1]), float(c[0]), float(c[2])) for c in (x.split(",") for x in (el.text or "").split())])
    return out


def read_back_error(values: dict, text: str) -> tuple[float, float]:
    """(largest difference in degrees, in metres of height) between the file's flight line and the flight itself."""
    want, got = positions(values)["track"], read_back(text)[1]
    if len(want) != len(got):
        return math.inf, math.inf
    return (max(max(abs(a[0] - b[0]), abs(a[1] - b[1])) for a, b in zip(want, got)), max(abs(a[2] - b[2]) for a, b in zip(want, got)))
