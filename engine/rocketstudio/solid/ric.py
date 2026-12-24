""".ric import (SOL-02): openMotor motor files read as data.

A .ric file is YAML written by openMotor (GPL-3.0; not bundled, PLAN 4.1; only its file format is
read here). It carries two Python-specific tags, `!!python/tuple` for the version and
`!!python/object/apply:uilib.fileIO.fileTypes` for the file type. The reader is PyYAML's
SafeLoader with those two tags mapped to plain lists; nothing is ever constructed or called,
any other tag is refused (RIC_UNSAFE_TAG), and files with anchors or aliases are refused
(RIC_ALIASES: openMotor does not write them, and they are how YAML bombs are built). Never
raises anything but MotorFileError (QA-02).

Mapping to our solid motor inputs (SI on both sides)
  propellant   density; tabs -> burn-rate ranges (a in m/(s Pa^n), n, pressure limits) and, from
               the tab that holds the highest pressure range, k, t, m -> reference combustion
               values (gamma, K, kg/mol). The properties come through the screening tier of the
               thermo fallback chain and the result is labelled ESTIMATE.
  grains       BATES -> bates; End Burner -> end_burner; Finocyl -> finocyl; Moon Burner -> moon;
               C Grain -> c_slot; X Core -> slotted (4 slots); Rod and Tube -> rod_tube;
               Star Grain and D Grain -> custom outlines with the same port; Custom Grain ->
               custom. inhibitedEnds: Top = forward, Bottom = aft.
               Conical grains and inverted fins have no equivalent here and are refused by name
               (RIC_UNSUPPORTED_GRAIN), never approximated.
  nozzle       throat, exit, divergence half angle, efficiency; the erosion coefficient -> the
               pressure-linked throat erosion (SOL-12, T21). openMotor also applies fixed throat and
               skin-friction factors and an optional slag coefficient: these are not imported and
               the warnings say so.
  config       ambient pressure -> ambient_p_Pa; burnout thrust threshold and map dimension ->
               suggested solver settings (returned beside the inputs, not applied silently).
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from ..io.errors import MotorFileError, decode

MAX_BYTES = 1_000_000
MAX_GRAINS = 64
MAX_TABS = 24
MAX_DEPTH = 32
TUPLE_TAG = "tag:yaml.org,2002:python/tuple"
FILETYPE_TAG = "tag:yaml.org,2002:python/object/apply:uilib.fileIO.fileTypes"
GRAIN_TYPES = ("BATES", "End Burner", "Finocyl", "Moon Burner", "C Grain", "D Grain", "X Core", "Rod and Tube",
               "Star Grain", "Custom Grain")
UNSUPPORTED = {"Conical": "a conical port changes along the grain; the burnback here is for one cross-section per segment"}
DXF_UNITS = {"m": 1.0, "cm": 1e-2, "mm": 1e-3, "in": 0.0254, "ft": 0.3048}
STAR_ARC = 0.025                     # openMotor's star map trims each point this far behind the axis (in grain radii)


def _check_depth(text: str) -> None:
    """Refuse deep flow nesting before PyYAML sees it (3000 levels take PyYAML 2 s to reject;
    openMotor writes at most 4)."""
    depth = deepest = 0
    quote = ""
    for ch in text:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise MotorFileError("RIC_TOO_DEEP", f"the file nests lists more than {MAX_DEPTH} levels deep",
                                     fix="only files saved by openMotor are read")
        elif ch in "]}":
            depth = max(depth - 1, 0)
        elif ch == "\n":
            quote = ""


def _load(text: str) -> Any:
    _check_depth(text)
    try:
        import yaml
    except ImportError:
        raise MotorFileError("YAML_MISSING", "reading .ric files needs the PyYAML package",
                             fix="install the pinned requirements (PyYAML)") from None

    class Loader(yaml.SafeLoader):
        pass

    Loader.add_constructor(TUPLE_TAG, lambda ld, node: ld.construct_sequence(node, deep=True))
    Loader.add_constructor(FILETYPE_TAG, lambda ld, node: ld.construct_sequence(node, deep=True))
    try:
        for tok in yaml.scan(text, Loader=yaml.SafeLoader):
            if isinstance(tok, (yaml.AliasToken, yaml.AnchorToken)):
                raise MotorFileError("RIC_ALIASES", "the file uses YAML anchors or aliases, which openMotor does not write",
                                     fix="open and save the motor in openMotor again")
        return yaml.load(text, Loader=Loader)  # noqa: S506 - a SafeLoader subclass with two data-only tags
    except MotorFileError:
        raise
    except yaml.constructor.ConstructorError as exc:
        raise MotorFileError("RIC_UNSAFE_TAG", "the file holds a YAML tag that is not part of the openMotor format",
                             why=str(exc.problem or exc)[:200], fix="only files saved by openMotor are read") from None
    except yaml.YAMLError as exc:
        raise MotorFileError("RIC_NOT_YAML", "the file is not valid YAML", why=str(exc)[:200]) from None
    except (RecursionError, MemoryError, ValueError, OverflowError) as exc:
        raise MotorFileError("RIC_NOT_YAML", "the file could not be read as YAML", why=type(exc).__name__) from None


def _num(d: Any, key: str, where: str, lo: float | None = None, hi: float | None = None, default: float | None = None) -> float:
    v = d.get(key, default) if isinstance(d, Mapping) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise MotorFileError("RIC_BAD_VALUE", f"{where}: {key} is missing or not a number", field=f"{where}.{key}")
    v = float(v)
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise MotorFileError("RIC_BAD_VALUE", f"{where}: {key} = {v:g} is out of range", field=f"{where}.{key}")
    return v


def _inhibited(props: Mapping[str, Any], where: str) -> dict[str, bool]:
    v = props.get("inhibitedEnds", "Neither")
    table = {"Neither": (False, False), "Top": (True, False), "Bottom": (False, True), "Both": (True, True)}
    if v not in table:
        raise MotorFileError("RIC_BAD_VALUE", f"{where}: inhibitedEnds {str(v)[:20]!r} is not Neither, Top, Bottom or Both")
    return {"forward": table[v][0], "aft": table[v][1]}


def _grain(g: Any, i: int) -> tuple[dict[str, Any], list[str]]:
    where = f"grain {i + 1}"
    if not isinstance(g, Mapping) or not isinstance(g.get("properties"), Mapping):
        raise MotorFileError("RIC_BAD_GRAIN", f"{where}: not a grain record")
    kind, p = g.get("type"), g["properties"]
    notes: list[str] = []
    if kind in UNSUPPORTED:
        raise MotorFileError("RIC_UNSUPPORTED_GRAIN", f"{where}: grain type '{kind}' cannot be represented",
                             why=UNSUPPORTED[kind], fix="replace it by segments with constant cross-section", field=f"grains[{i}]")
    if kind not in GRAIN_TYPES:
        raise MotorFileError("RIC_UNSUPPORTED_GRAIN", f"{where}: unknown grain type '{str(kind)[:40]}'",
                             fix="known types: " + ", ".join(GRAIN_TYPES), field=f"grains[{i}]")
    D = _num(p, "diameter", where, 1e-4, 10.0)
    L = _num(p, "length", where, 1e-4, 100.0)
    R = 0.5 * D
    seg: dict[str, Any] = {"outer_diameter_m": D, "length_m": L}
    if kind == "End Burner":
        seg.update(shape="end_burner", inhibited={})
        return seg, notes
    seg["inhibited"] = _inhibited(p, where)
    if kind == "BATES":
        seg.update(shape="bates", core_diameter_m=_num(p, "coreDiameter", where, 1e-6, D))
    elif kind == "Moon Burner":
        seg.update(shape="moon", core_diameter_m=_num(p, "coreDiameter", where, 1e-6, D),
                   core_offset_m=_num(p, "coreOffset", where, 0.0, D))
    elif kind == "Finocyl":
        if p.get("invertedFins"):
            raise MotorFileError("RIC_UNSUPPORTED_GRAIN", f"{where}: grain type 'Finocyl' with inverted fins cannot be represented",
                                 why="inverted fins add propellant inside the core", field=f"grains[{i}]")
        nf = p.get("numFins")
        if isinstance(nf, bool) or not isinstance(nf, int) or not 0 <= nf <= 64:
            raise MotorFileError("RIC_BAD_VALUE", f"{where}: numFins must be a whole number from 0 to 64")
        if nf == 0:
            seg.update(shape="bates", core_diameter_m=_num(p, "coreDiameter", where, 1e-6, D))
        else:
            seg.update(shape="finocyl", core_diameter_m=_num(p, "coreDiameter", where, 1e-6, D), fins=nf,
                       fin_width_m=_num(p, "finWidth", where, 1e-6, D), fin_length_m=_num(p, "finLength", where, 1e-6, D))
    elif kind == "C Grain":
        seg.update(shape="c_slot", slot_width_m=_num(p, "slotWidth", where, 1e-6, D),
                   slot_offset_m=_num(p, "slotOffset", where, -R, R, default=0.0))
    elif kind == "X Core":
        seg.update(shape="slotted", slots=4, slot_width_m=_num(p, "slotWidth", where, 1e-6, D),
                   slot_length_m=_num(p, "slotLength", where, 1e-6, D), core_diameter_m=0.0)
    elif kind == "Rod and Tube":
        seg.update(shape="rod_tube", core_diameter_m=_num(p, "coreDiameter", where, 1e-6, D),
                   rod_diameter_m=_num(p, "rodDiameter", where, 1e-6, D),
                   support_diameter_m=_num(p, "supportDiameter", where, 0.0, D, default=0.0))
    elif kind == "D Grain":
        x0 = _num(p, "slotOffset", where, -R, R, default=0.0)
        seg.update(shape="custom", polygons=[[[x0, -2.0 * R], [3.0 * R, -2.0 * R], [3.0 * R, 2.0 * R], [x0, 2.0 * R]]])
        notes.append(f"{where}: D grain read as a custom outline (flat port from x = {x0 * 1e3:.2f} mm to the wall)")
    elif kind == "Star Grain":
        n = p.get("numPoints")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 64:
            raise MotorFileError("RIC_BAD_VALUE", f"{where}: numPoints must be a whole number from 1 to 64")
        ln, wd = _num(p, "pointLength", where, 1e-6, D), _num(p, "pointWidth", where, 1e-6, D)
        polys = []
        back = STAR_ARC * R
        for k in range(n):
            a = 2.0 * math.pi * k / n
            c, s = math.cos(a), math.sin(a)
            hw = 0.5 * wd * (1.0 + back / ln)
            local = [(-back, -hw), (ln, 0.0), (-back, hw)]
            polys.append([[u * c - v * s, u * s + v * c] for u, v in local])
        seg.update(shape="custom", polygons=polys)
        notes.append(f"{where}: star grain read as {n} triangular points (custom outlines of the same port)")
    elif kind == "Custom Grain":
        unit = p.get("dxfUnit", "m")
        if unit not in DXF_UNITS:
            raise MotorFileError("RIC_BAD_VALUE", f"{where}: unknown drawing unit {str(unit)[:10]!r}")
        pts = p.get("points")
        if not isinstance(pts, list) or not pts or len(pts) > 64:
            raise MotorFileError("RIC_BAD_GRAIN", f"{where}: custom grain without outlines")
        polys = []
        for poly in pts:
            if not isinstance(poly, list) or not 3 <= len(poly) <= 20000:
                raise MotorFileError("RIC_BAD_GRAIN", f"{where}: an outline needs 3 to 20000 points")
            out = []
            for q in poly:
                if (not isinstance(q, list) or len(q) != 2
                        or any(isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(float(c)) for c in q)):
                    raise MotorFileError("RIC_BAD_GRAIN", f"{where}: outline points must be [x, y] numbers")
                out.append([float(q[0]) * DXF_UNITS[unit], float(q[1]) * DXF_UNITS[unit]])
            polys.append(out)
        seg.update(shape="custom", polygons=polys)
    return seg, notes


def read(data: bytes | str, name: str = "") -> dict[str, Any]:
    """{"inputs": solid motor inputs, "settings": suggested solver settings, "warnings": [...],
    "meta": {...}} from the text of an openMotor .ric file."""
    doc = _load(decode(data, ".ric", MAX_BYTES))
    if not isinstance(doc, Mapping) or not isinstance(doc.get("data"), Mapping):
        raise MotorFileError("RIC_NOT_MOTOR", "this is not an openMotor motor file (no 'data' block)")
    ftype = doc.get("type")
    if isinstance(ftype, list) and ftype and ftype[0] != 3:
        raise MotorFileError("RIC_NOT_MOTOR", "this openMotor file is not a motor (it holds preferences or propellants)")
    d = doc["data"]
    warnings: list[str] = []
    label = f"openMotor file {name}".strip() if name else "openMotor .ric file"

    # --- propellant
    pr = d.get("propellant")
    if not isinstance(pr, Mapping):
        raise MotorFileError("RIC_NO_PROPELLANT", "the motor has no propellant set", fix="choose a propellant in openMotor and save again")
    pname = str(pr.get("name", ""))[:80]
    tabs = pr.get("tabs")
    if tabs is None and "a" in pr:                          # files older than openMotor 0.4: one set of values
        tabs = [dict(pr, minPressure=0.0, maxPressure=1.0342e7)]
        warnings.append("old file without pressure ranges: one burn-rate range from 0 to 10.3 MPa assumed")
    if not isinstance(tabs, list) or not tabs or len(tabs) > MAX_TABS:
        raise MotorFileError("RIC_BAD_PROPELLANT", "the propellant has no burn-rate data")
    ranges, props = [], []
    for j, t in enumerate(tabs):
        w = f"propellant range {j + 1}"
        lo, hi = _num(t, "minPressure", w, 0.0, 1e9), _num(t, "maxPressure", w, 0.0, 1e9)
        if not hi > lo:
            raise MotorFileError("RIC_BAD_PROPELLANT", f"{w}: maximum pressure is not above the minimum")
        ranges.append({"p_min_Pa": lo, "p_max_Pa": hi, "a_m_s_Pa_n": _num(t, "a", w, 1e-30, 1e3), "n": _num(t, "n", w, -0.99, 0.99)})
        props.append((hi, _num(t, "k", w, 1.01, 1.67), _num(t, "t", w, 200.0, 6000.0), _num(t, "m", w, 1.0, 200.0), lo))
    hi, k, T, m, lo = max(props)
    if len({p[1:4] for p in props}) > 1:
        warnings.append(f"gamma, temperature and molar mass differ between pressure ranges in the file; the values of the "
                        f"{lo / 1e6:.3g} to {hi / 1e6:.3g} MPa range are used for the whole burn")
    src = f"{label}, propellant '{pname}' (values entered in openMotor)"
    propellant = {"name": pname, "density_kg_m3": _num(pr, "density", "propellant", 1.0, 30000.0),
                  "reference": {"Tc_K": T, "M_kg_mol": m / 1000.0, "gamma": k, "pc_Pa": 0.5 * (lo + hi) if lo > 0 else hi, "source": src},
                  "burn_rate": {"ranges": sorted(ranges, key=lambda r: r["p_min_Pa"]), "source": src}}

    # --- grains
    grains = d.get("grains")
    if not isinstance(grains, list) or not grains:
        raise MotorFileError("RIC_NO_GRAINS", "the motor has no grains")
    if len(grains) > MAX_GRAINS:
        raise MotorFileError("RIC_BAD_GRAIN", f"more than {MAX_GRAINS} grains")
    segments, types = [], []
    for i, g in enumerate(grains):
        seg, notes = _grain(g, i)
        segments.append(seg)
        types.append(str(g.get("type")))
        warnings += notes

    # --- nozzle
    nz = d.get("nozzle")
    if not isinstance(nz, Mapping):
        raise MotorFileError("RIC_NO_NOZZLE", "the motor has no nozzle")
    throat, exit_ = _num(nz, "throat", "nozzle", 1e-5, 10.0), _num(nz, "exit", "nozzle", 1e-5, 10.0)
    if exit_ < throat:
        raise MotorFileError("RIC_BAD_VALUE", "nozzle: exit diameter is smaller than the throat")
    nozzle = {"throat_diameter_m": throat, "exit_diameter_m": exit_,
              "half_angle_rad": math.radians(_num(nz, "divAngle", "nozzle", 0.0, 45.0, default=15.0)),
              "efficiency": _num(nz, "efficiency", "nozzle", 1e-3, 1.0, default=1.0)}
    v = nz.get("slagCoeff", 0.0)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0:
        warnings.append(f"nozzle slag build-up coefficient ({v:g}) not imported: slag is not modelled here (throat erosion is, SOL-12)")
    v = nz.get("erosionCoeff", 0.0)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0:
        if math.isfinite(float(v)) and 0.0 < float(v) <= 1e-3:
            # SOL-12 (T21): openMotor's coefficient is the pressure model's rate, m/(s Pa) (V-SOL-12)
            nozzle["throat_erosion"] = {"material": "other", "model": "pressure", "rate": float(v),
                                        "source": "openMotor .ric nozzle erosionCoeff (pressure-linked erosion, m/(s Pa))"}
            warnings.append(f"nozzle throat erosion coefficient {float(v):g} m/(s Pa) imported (pressure-linked erosion, SOL-12); "
                            "set the throat material on the Solid Motor page")
        else:
            warnings.append(f"nozzle throat erosion coefficient ({v:g}) not imported: outside 0 to 1e-3 m/(s Pa)")
    warnings.append("openMotor multiplies thrust by fixed throat-length and skin-friction factors as well as the efficiency "
                    "and divergence factors; only the last two are imported, so thrust here is 1 to 3 % higher for the same motor")

    # --- config
    cfg = d.get("config") if isinstance(d.get("config"), Mapping) else {}
    settings: dict[str, Any] = {}
    amb = cfg.get("ambPressure", 101325.0)
    amb = float(amb) if isinstance(amb, (int, float)) and not isinstance(amb, bool) and math.isfinite(float(amb)) and 0 <= amb < 2e5 else 101325.0
    thr = cfg.get("burnoutThrustThres")
    if isinstance(thr, (int, float)) and not isinstance(thr, bool) and 0.1 <= float(thr) <= 50.0:
        settings["burn_end_fraction"] = float(thr) / 100.0
    md = cfg.get("mapDim")
    if isinstance(md, int) and not isinstance(md, bool):
        settings["map_size"] = int(min(max(md, 64), 2048))
    version = doc.get("version")
    inputs = {"mode": "grain", "propellant": propellant, "segments": segments, "nozzle": nozzle, "ambient_p_Pa": amb}
    return {"inputs": inputs, "settings": settings, "warnings": warnings,
            "meta": {"format": "openMotor .ric", "version": ".".join(str(x) for x in version) if isinstance(version, list) else None,
                     "grain_types": types, "propellant": pname}}
