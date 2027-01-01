"""SOL-10: motor files from a solved solid motor result (the values stored in the project).

  .eng   RASP engine file with diameter, length, propellant and loaded mass (io/eng.py)
  .rse   RockSim engine file (XML) with the thrust curve, mass and centre of gravity against time
  .csv   every stored channel of the nominal burn, SI, one header row with unit-bearing names
  .dxf   two drawings: "section" (longitudinal section of the grain stack with the nozzle throat
         and exit) and "port" (cross-section of each different segment: case circle and port)
Each text names the app, the thermo source and the ESTIMATE label in its comments. T20 (HYB-06, TST-05): the same writers take a
hybrid result (rocketstudio.hybrid.results, laid out like this one) and a reduced static fire; the comments name which. The .pdf,
.png and burn video of SOL-10 belong to the pages (T9, T17).
"""

from __future__ import annotations

import math
from typing import Any, Mapping
from xml.sax.saxutils import quoteattr

from ..core.appinfo import app_ref
from ..io import dxf_min, eng
from ..io.errors import MotorFileError
from . import burnback, grains

CSV_COMMENT = "#"


def _need(values: Mapping[str, Any]) -> tuple[dict, dict, dict]:
    try:
        nom = values["nominal"]
        return nom, nom["curves"], values["hardware"]
    except (KeyError, TypeError):
        raise MotorFileError("NO_RESULT", "the solid motor has no solved result to export", fix="solve the motor first") from None


def _designation(values: Mapping[str, Any]) -> str:
    hw = values["hardware"]
    if hw.get("designation"):
        return str(hw["designation"])
    c = values["nominal"]["class"]
    return f"{c['letter'].replace('/', '-')}{values['nominal']['average_thrust_N']:.0f}"


def motor_kind(values: Mapping[str, Any]) -> str:
    """'hybrid' for a rocketstudio.hybrid result (HYB-06, T20), 'liquid' for an engine laid out as a motor (T32a), 'measured' for a reduced static fire (TST-05), else 'solid'."""
    if values.get("measured"):
        return "measured"
    if values.get("liquid"):                                               # rocketstudio.liquid.export (T32a)
        return "liquid"
    return "hybrid" if values.get("of_shift") is not None or values.get("feed") is not None else "solid"


def _comments(values: Mapping[str, Any]) -> list[str]:
    a = app_ref()
    nom = values["nominal"]
    kind = motor_kind(values)
    if kind == "measured":
        return [f"{a['name']} {a['version']} measured thrust curve (static fire, reduced: TST-05); MEASURED, not a prediction",
                f"record: {str(values.get('source', ''))[:150]}",
                f"total impulse {nom['total_impulse_Ns']:.1f} N s, burn time {nom['burn_time_s']:.3f} s, class {nom['class']['designation']}",
                f"dry mass: {values['hardware']['dry_mass_from']}"] + (
                [f"curve: {values['curve_points'].get('rule', '')}", f"CG: {values['curve_points'].get('cg_from', '')}"]
                if values.get("curve_points") else [])
    what = {"hybrid": "hybrid motor", "liquid": "liquid engine"}.get(kind, "solid motor")
    stays = _stays(values)
    return [f"{a['name']} {a['version']} {what}, ESTIMATE (predicted, not a certified motor)",
            f"thermo source: {str(values.get('source', ''))[:150]}",
            f"total impulse {nom['total_impulse_Ns']:.1f} N s, burn time {nom['burn_time_s']:.3f} s, class {nom['class']['designation']}",
            f"dry mass: {values['hardware']['dry_mass_from']}"] + (
                [f"propellant mass: what burns; {stays:.3f} kg that stays aboard is part of the empty mass"] if stays > 0 else [])


def _stays(values: Mapping[str, Any]) -> float:
    """T32a (ADR-037 decision 6): oxidizer and fuel of a hybrid that do not burn. A flight takes a motor file's propellant mass off the rocket, so they belong to the empty mass."""
    nom = values["nominal"]
    if motor_kind(values) != "hybrid" or nom.get("oxidizer_used_kg") is None or nom.get("fuel_used_kg") is None:
        return 0.0
    return max(float(values["hardware"]["propellant_mass_kg"]) - float(nom["oxidizer_used_kg"]) - float(nom["fuel_used_kg"]), 0.0)


def eng_motor(values: Mapping[str, Any]) -> dict[str, Any]:
    nom, cur, hw = _need(values)
    return {"designation": _designation(values), "diameter_m": hw["outer_diameter_m"], "length_m": hw["length_m"],
            "delays": "P", "propellant_mass_kg": hw["propellant_mass_kg"] - _stays(values), "total_mass_kg": hw["loaded_mass_kg"],
            "manufacturer": hw.get("manufacturer") or app_ref()["name"],
            "points": _points(values) or eng.reduce_curve(cur["t_s"], cur["thrust_amb_N"]), "comments": _comments(values)}


def _points(values: Mapping[str, Any]) -> list[list[float]] | None:
    """A curve already trimmed and reduced by its producer (TST-09: values["curve_points"]), written as given."""
    cp = values.get("curve_points")
    return [[float(t), float(f)] for t, f in zip(cp["t_s"], cp["thrust_N"])] if cp else None


def to_eng(values: Mapping[str, Any]) -> str:
    return eng.write(eng_motor(values))


def to_rse(values: Mapping[str, Any]) -> str:
    nom, cur, hw = _need(values)
    cp = values.get("curve_points")
    pts = _points(values) or eng.reduce_curve(cur["t_s"], cur["thrust_amb_N"], 100)
    t_all, m_all = cur["t_s"], cur["propellant_mass_kg"]
    stays = _stays(values)
    mp, dry = hw["propellant_mass_kg"] - stays, hw["dry_mass_kg"] + stays

    def mass_at(t: float) -> float:
        # linear interpolation of the stored propellant mass
        if t <= t_all[0]:
            return m_all[0]
        for i in range(1, len(t_all)):
            if t <= t_all[i]:
                s = (t - t_all[i - 1]) / (t_all[i] - t_all[i - 1]) if t_all[i] > t_all[i - 1] else 1.0
                return m_all[i - 1] + s * (m_all[i] - m_all[i - 1])
        return m_all[-1]

    a = app_ref()
    cg = 500.0 * hw["length_m"]
    cgs = [1e3 * x for x in cp["cg_m"]] if cp and cp.get("cg_m") else None       # TST-09: the CG curve, mm from the forward end
    ms = [1e3 * x for x in cp["mass_kg"]] if cp and cp.get("mass_kg") else None
    attrs = [("mfg", hw.get("manufacturer") or a["name"]), ("code", _designation(values)), ("Type", "reloadable"),
             ("dia", f"{hw['outer_diameter_m'] * 1e3:.2f}"), ("len", f"{hw['length_m'] * 1e3:.1f}"),
             ("initWt", f"{(dry + mp) * 1e3:.2f}"), ("propWt", f"{mp * 1e3:.2f}"), ("delays", "P"),
             ("auto-calc-mass", "0"), ("auto-calc-cg", "0" if cgs else "1"), ("avgThrust", f"{nom['average_thrust_N']:.3f}"),
             ("peakThrust", f"{nom['peak_thrust_N']:.3f}"), ("throatDia", f"{2e3 * math.sqrt((nom.get('throat_area_m2') or 0.0) / math.pi):.3f}"),
             ("exitDia", f"{2e3 * math.sqrt((nom.get('exit_area_m2') or 0.0) / math.pi):.3f}"), ("Itot", f"{nom['total_impulse_Ns']:.3f}"),
             ("burn-time", f"{nom['burn_time_s']:.4f}"), ("massFrac", f"{100.0 * mp / (dry + mp):.2f}"),
             ("Isp", f"{nom.get('isp_s') or 0.0:.2f}"), ("tDiv", "10"), ("tStep", "-1."), ("tFix", "1"), ("FDiv", "10"),
             ("FStep", "-1."), ("FFix", "1"), ("mDiv", "10"), ("mStep", "-1."), ("mFix", "1"), ("cgDiv", "10"),
             ("cgStep", "-1."), ("cgFix", "1")]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<engine-database>", " <engine-list>",
             "  <engine " + " ".join(f"{k}={quoteattr(str(v))}" for k, v in attrs) + ">",
             "   <comments>" + " | ".join(_comments(values)).replace("&", "and").replace("<", "(").replace(">", ")") + "</comments>",
             "   <data>",
             f'    <eng-data cg="{(1e3 * cp["cg0_m"]) if cgs else cg:.2f}" f="0.000" m="{mp * 1e3:.3f}" t="0.0000"/>']
    for i, (t, f) in enumerate(pts):
        lines.append(f'    <eng-data cg="{cgs[i] if cgs else cg:.2f}" f="{f:.3f}" '
                     f'm="{(ms[i] if ms else max(mass_at(t) - stays, 0.0) * 1e3):.3f}" t="{t:.4f}"/>')
    lines += ["   </data>", "  </engine>", " </engine-list>", "</engine-database>"]
    return "\n".join(lines) + "\n"


def to_csv(values: Mapping[str, Any]) -> str:
    nom, cur, _ = _need(values)
    names = list(cur)
    lines = [f"{CSV_COMMENT} {c}" for c in _comments(values)]
    tk = nom.get("grain_temperature_K")
    lines.append(f"{CSV_COMMENT} " + (f"nominal grain temperature {tk:g} K; " if tk is not None else "") + "SI units; empty = not defined")
    lines.append(",".join(names))
    for i in range(len(cur["t_s"])):
        lines.append(",".join("" if cur[k][i] is None else repr(float(cur[k][i])) for k in names))
    return "\n".join(lines) + "\n"


def read_csv(text: str) -> dict[str, list]:
    """Channels of a motor .csv written by `to_csv` (for the round-trip check and the CLI)."""
    rows = [ln for ln in text.splitlines() if ln and not ln.startswith(CSV_COMMENT)]
    if len(rows) < 2:
        raise MotorFileError("CSV_EMPTY", "the motor .csv holds no data")
    names = rows[0].split(",")
    out: dict[str, list] = {n: [] for n in names}
    for no, ln in enumerate(rows[1:], 2):
        cells = ln.split(",")
        if len(cells) != len(names):
            raise MotorFileError("CSV_BAD_ROW", f"data row {no} has {len(cells)} cells for {len(names)} columns")
        for n, c in zip(names, cells):
            try:
                out[n].append(None if c == "" else float(c))
            except ValueError:
                raise MotorFileError("CSV_BAD_ROW", f"data row {no}: {c[:20]!r} is not a number") from None
    return out


def section_entities(inputs: Mapping[str, Any]) -> list[tuple]:
    """Longitudinal section: each segment as its outer rectangle with the port (or rod) lines,
    then the throat and exit of the nozzle; x from the forward end, y radial."""
    ents: list[tuple] = []
    x = 0.0
    lay = "SECTION"
    rmax = 0.0
    for seg in inputs["segments"]:
        s = grains.validate(seg)
        R, L = 0.5 * s["outer_diameter_m"], s["length_m"]
        rmax = max(rmax, R)
        ents.append(("polyline", [[x, -R], [x + L, -R], [x + L, R], [x, R]], True, lay))
        radii = []
        if s["shape"] in ("bates", "tubular", "finocyl"):
            radii = [0.5 * s["core_diameter_m"]]
        elif s["shape"] == "rod_tube":
            radii = [0.5 * s["core_diameter_m"], 0.5 * s["rod_diameter_m"]]
        elif s["shape"] == "moon":
            for r in (s["core_offset_m"] + 0.5 * s["core_diameter_m"], s["core_offset_m"] - 0.5 * s["core_diameter_m"]):
                ents.append(("line", x, r, x + L, r, lay))
        elif s["shape"] == "slotted" and s["core_diameter_m"] > 0:
            radii = [0.5 * s["core_diameter_m"]]
        elif s["shape"] == "star":
            radii = [s["valley_radius_m"]]
        for r in radii:
            ents.append(("line", x, r, x + L, r, lay))
            ents.append(("line", x, -r, x + L, -r, lay))
        x += L
    nz = inputs["nozzle"]
    rt, re_ = 0.5 * nz["throat_diameter_m"], 0.5 * nz["exit_diameter_m"]
    conv = max(rmax - rt, 0.0)                                   # 45 degree convergent, for the drawing only
    div = (re_ - rt) / math.tan(nz.get("half_angle_rad", math.radians(15.0))) if nz.get("half_angle_rad", 0.26) > 1e-6 else 0.0
    for sgn in (1.0, -1.0):
        ents.append(("polyline", [[x, sgn * rmax], [x + conv, sgn * rt], [x + conv + div, sgn * re_]], False, "NOZZLE"))
    ents.append(("line", x + conv, -rt, x + conv, rt, "NOZZLE"))
    return ents


def port_entities(inputs: Mapping[str, Any], map_size: int = 256, backend: str = "auto") -> list[tuple]:
    """Cross-sections: for each different segment shape the case circle and the initial port,
    side by side along x."""
    ents: list[tuple] = []
    seen: list[dict] = []
    x0 = 0.0
    for seg in inputs["segments"]:
        s = grains.validate(seg)
        geo = {k: v for k, v in s.items() if k not in ("length_m", "inhibited")}
        if geo in seen:
            continue
        seen.append(geo)
        R = 0.5 * s["outer_diameter_m"]
        cx = x0 + R
        ents.append(("circle", cx, 0.0, R, "CASE"))
        circ = grains.circles(s)
        lines = grains.outline(s)
        if s["shape"] != "end_burner" and not circ and not lines:
            lines = burnback.port_outline(s, map_size)          # the initial port, without fast marching
            for ln in lines:
                closed = len(ln) > 3 and math.dist(ln[0], ln[-1]) < 1e-9
                ents.append(("polyline", [[cx + p[0], p[1]] for p in (ln[:-1] if closed else ln)], closed, "PORT"))
            lines = []
        for c in circ:
            ents.append(("circle", cx + c[0], c[1], c[2], "PORT"))
        for ln in lines:
            ents.append(("polyline", [[cx + p[0], p[1]] for p in ln], True, "PORT"))
        x0 += 2.4 * R
    return ents


def to_dxf(values: Mapping[str, Any], inputs: Mapping[str, Any], map_size: int = 256, backend: str = "auto") -> dict[str, str]:
    """{"section": text, "port": text} (coordinates in mm in the files)."""
    _need(values)
    a = app_ref()
    note = f"{a['name']} {a['version']} solid motor drawing"
    return {"section": dxf_min.write(section_entities(inputs), note + ", longitudinal section"),
            "port": dxf_min.write(port_entities(inputs, map_size, backend), note + ", port cross-sections")}


def write_all(values: Mapping[str, Any], inputs: Mapping[str, Any], folder, stem: str = "motor") -> dict[str, str]:
    """Write every motor file into `folder`; returns {kind: path}."""
    from pathlib import Path
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    texts = {"eng": to_eng(values), "rse": to_rse(values), "csv": to_csv(values)}
    dx = to_dxf(values, inputs)
    paths = {}
    for kind, text in texts.items():
        p = out / f"{stem}.{kind}"
        p.write_text(text, encoding="utf-8", newline="\n")
        paths[kind] = str(p)
    for name, text in dx.items():
        p = out / f"{stem}_{name}.dxf"
        p.write_text(text, encoding="utf-8", newline="\n")
        paths[f"dxf_{name}"] = str(p)
    return paths
