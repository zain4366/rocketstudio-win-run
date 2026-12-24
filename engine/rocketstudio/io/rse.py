"""MOT-02 / QA-02: RockSim engine files (.rse), read. (The writer for our own solved motors is
rocketstudio.solid.export.to_rse, T8.)

Format (XML, one or more engines)
    <engine-database><engine-list>
      <engine mfg="..." code="..." Type="..." dia="mm" len="mm" initWt="g" propWt="g" delays="..."
              avgThrust="N" peakThrust="N" Itot="N s" burn-time="s" ...>
        <comments>...</comments>
        <data><eng-data t="s" f="N" m="g" cg="mm"/> ...</data>
      </engine>
    </engine-list></engine-database>

`read` returns plain data in SI and never raises anything but MotorFileError. The values the file
states about itself (Itot, avgThrust, peakThrust, burn-time) are returned under "stated", never used
in place of the curve. Hardening: size limit, no DTD or entity declarations (refused before parsing),
limits on engines and points, every number finite and within plausible bounds.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import Any

from .errors import MotorFileError, decode

MAX_BYTES = 2_000_000
MAX_ENGINES = 64
MAX_POINTS = 5000
DTD = re.compile(r"<!\s*(DOCTYPE|ENTITY|ELEMENT|ATTLIST)", re.I)
DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)        # the text is decoded already: its declared encoding is not used


def _num(el: ET.Element, key: str, what: str, lo: float = 0.0, hi: float = 1e9, default: float | None = None,
         required: bool = True) -> float | None:
    raw = el.get(key)
    if raw is None or raw.strip() == "":
        if required and default is None:
            raise MotorFileError("RSE_MISSING", f"engine {el.get('code', '?')[:32]}: attribute {key!r} ({what}) is missing")
        return default
    try:
        v = float(raw)
    except ValueError:
        raise MotorFileError("RSE_BAD_NUMBER", f"engine {el.get('code', '?')[:32]}: {what} is not a number ({raw[:20]!r})") from None
    if not math.isfinite(v) or v < lo or v > hi:
        raise MotorFileError("RSE_BAD_NUMBER", f"engine {el.get('code', '?')[:32]}: {what} = {raw[:20]} is not plausible")
    return v


def _text(el: ET.Element, key: str, n: int = 64) -> str:
    return " ".join(str(el.get(key) or "").split())[:n]


def read(data: bytes | str) -> list[dict[str, Any]]:
    """Engines of a RockSim .rse file (SI units)."""
    text = decode(data, ".rse", MAX_BYTES)
    if DTD.search(text):
        raise MotorFileError("RSE_DTD", "the .rse file declares a DTD or entities, which are not accepted",
                             fix="remove the <!DOCTYPE ...> part; RockSim files do not need one")
    try:
        root = ET.fromstring(DECL.sub("", text, count=1).strip().encode("utf-8"))
    except ET.ParseError as exc:
        raise MotorFileError("RSE_BAD_XML", f"the .rse file is not well-formed XML ({str(exc)[:80]})") from None
    except (ValueError, RecursionError, LookupError):
        raise MotorFileError("RSE_BAD_XML", "the .rse file is not well-formed XML") from None
    engines = [e for e in root.iter("engine")]
    if not engines:
        raise MotorFileError("RSE_NO_ENGINE", "no <engine> element in the file")
    if len(engines) > MAX_ENGINES:
        raise MotorFileError("RSE_TOO_MANY", f"more than {MAX_ENGINES} engines in one file")
    out = []
    for e in engines:
        code = _text(e, "code") or "Motor"
        dia = _num(e, "dia", "diameter (mm)", 0.0, 1e5)
        length = _num(e, "len", "length (mm)", 0.0, 1e6)
        if not (dia and dia > 0 and length and length > 0):
            raise MotorFileError("RSE_BAD_HEADER", f"engine {code}: diameter and length must be positive")
        init_g = _num(e, "initWt", "loaded mass (g)", 0.0, 1e7, required=False, default=None)
        prop_g = _num(e, "propWt", "propellant mass (g)", 0.0, 1e7, required=False, default=None)
        if init_g is not None and prop_g is not None and init_g < prop_g:
            raise MotorFileError("RSE_BAD_HEADER", f"engine {code}: loaded mass is below the propellant mass")
        data_el = e.find("data")
        rows = list(data_el.iter("eng-data")) if data_el is not None else []
        if len(rows) > MAX_POINTS:
            raise MotorFileError("RSE_TOO_MANY", f"engine {code}: more than {MAX_POINTS} points")
        pts: list[list[float]] = []
        mass: list[list[float]] = []
        cg: list[list[float]] = []
        repairs: list[str] = []
        for r in rows:
            t = _num(r, "t", "time (s)", 0.0, 1e5)
            f = _num(r, "f", "thrust (N)", 0.0, 1e9)
            if pts and t < pts[-1][0]:
                raise MotorFileError("RSE_BAD_POINT", f"engine {code}: times must not decrease")
            if pts and t == pts[-1][0] and "a step (two points at one time)" not in repairs:
                repairs.append("a step (two points at one time)")
            pts.append([t, f])
            m = _num(r, "m", "mass (g)", 0.0, 1e7, required=False, default=None)
            c = _num(r, "cg", "centre of gravity (mm)", -1e6, 1e6, required=False, default=None)
            if m is not None:
                mass.append([t, m / 1000.0])
            if c is not None:
                cg.append([t, c / 1000.0])
        if len(pts) < 2:
            raise MotorFileError("RSE_NO_DATA", f"engine {code}: fewer than 2 data points")
        if pts[0] == [0.0, 0.0]:
            pts = pts[1:]
            repairs.append("an explicit (0, 0) point: kept as the origin")
        if len(pts) < 2:
            raise MotorFileError("RSE_NO_DATA", f"engine {code}: fewer than 2 data points")
        if pts[-1][1] != 0.0:
            pts.append([pts[-1][0], 0.0])
            repairs.append("the curve did not end at zero thrust: closed at its last time")
        stated = {}
        for key, name, hi in (("Itot", "total_impulse_Ns", 1e8), ("avgThrust", "average_thrust_N", 1e9),
                              ("peakThrust", "peak_thrust_N", 1e9), ("burn-time", "burn_time_s", 1e5)):
            v = _num(e, key, name, 0.0, hi, required=False, default=None)
            if v is not None:
                stated[name] = v
        comments_el = e.find("comments")
        comments = " ".join((comments_el.text or "").split())[:400] if comments_el is not None else ""
        start = [] if pts[0][0] == 0.0 else [[0.0, 0.0]]
        tt = [p[0] for p in start + pts]
        ff = [p[1] for p in start + pts]
        it = sum(0.5 * (ff[i + 1] + ff[i]) * (tt[i + 1] - tt[i]) for i in range(len(tt) - 1))
        if not (it > 0 and math.isfinite(it)):
            raise MotorFileError("RSE_NO_IMPULSE", f"engine {code}: the curve has no impulse")
        out.append({"designation": code, "manufacturer": _text(e, "mfg"), "type": _text(e, "Type", 32),
                    "diameter_m": dia / 1000.0, "length_m": length / 1000.0, "delays": _text(e, "delays"),
                    "total_mass_kg": None if init_g is None else init_g / 1000.0,
                    "propellant_mass_kg": None if prop_g is None else prop_g / 1000.0,
                    "comments": [comments] if comments else [], "points": pts, "mass_kg": mass, "cg_m": cg,
                    "stated": stated, "repairs": repairs, "total_impulse_Ns": it, "burn_time_s": float(tt[-1]),
                    "peak_thrust_N": float(max(ff))})
    return out
