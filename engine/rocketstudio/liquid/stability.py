"""LIQ-12: combustion stability screening for liquid engines and hybrid motors.

Acoustic modes of a closed cylinder    1L = a / (2 L)      1T = 1.8412 a / (pi D)      1R = 3.8317 a / (pi D)
Chugging: one dead time td between injection and burning, one residence time tr of the gas, a feed of constant pressure ahead of the injector:
    1 + s tr + K exp(-s td) = 0        K = sum of (share of the flow) pc / (2 dp)
Below K = 1 (an injector that drops half the chamber pressure) no dead time makes it chug. Above it the answer names the dead time at which it starts; whether this engine
stays below it is said only for a dead time somebody entered: nobody can calculate one for a first design.
Feed lines: quarter waves between an open tank and the injector, compared with the modes and the chugging frequency.
A screen for a first design: no damping, no response of the flame, no baffles. Only a test shows whether an engine burns steadily.
"""

from __future__ import annotations

import cmath
import math
from typing import Any, Mapping, Sequence

from .library import LiquidError

LABEL = "screening"
J1T, J1R = 1.8411837813406593, 3.8317059702075125
GUIDANCE = 0.15                                  # injector drop over chamber pressure below which chugging is likely (NASA SP-125: 0.15 to 0.20)
COUPLING = 0.10                                  # frequencies this close are flagged


def modes(sound_speed: float, diameter: float, length: float) -> dict[str, float]:
    if not (sound_speed > 0 and diameter > 0 and length > 0):
        raise LiquidError("BAD_VALUE", "the acoustic modes need a sound speed, a diameter and a length above zero", field="stability")
    return {"1L": sound_speed / (2.0 * length), "1T": J1T * sound_speed / (math.pi * diameter), "1R": J1R * sound_speed / (math.pi * diameter)}


def gain(pc: float, streams: Sequence[Mapping[str, float]]) -> float:
    """streams: {share, dp_Pa}. How strongly the injected flow answers a change of chamber pressure."""
    return sum(s["share"] * pc / (2.0 * s["dp_Pa"]) for s in streams)


def root(k: float, dead: float, residence: float) -> complex:
    """The least stable root s of 1 + s tr + K exp(-s td) = 0, by Newton's method from several starts."""
    best = complex(-math.inf, 0.0)
    for start in range(1, 9):
        s = complex(0.0, start * math.pi / (4.0 * dead))
        for _ in range(100):
            e = k * cmath.exp(-s * dead)
            f, d = 1.0 + s * residence + e, residence - dead * e
            if d == 0:
                break
            step = f / d
            limit = 1.0 / dead
            if abs(step) > limit:
                step *= limit / abs(step)
            s -= step
            if abs(step) <= 1e-14 * max(abs(s), 1.0 / dead):
                break
        if abs(1.0 + s * residence + k * cmath.exp(-s * dead)) < 1e-9 * (1.0 + k) and s.real > best.real and s.imag >= 0:
            best = s
    return best


def dead_time_limit(k: float, residence: float) -> float:
    """The dead time at which the root crosses to growth; infinite for K <= 1."""
    if k <= 1.0:
        return math.inf
    lo, hi = 1e-4 * residence, residence
    while root(k, hi, residence).real < 0:
        lo, hi = hi, 2.0 * hi
        if hi > 1e5 * residence:
            return math.inf
    while root(k, lo, residence).real > 0:
        lo *= 0.1
    for _ in range(80):
        m = 0.5 * (lo + hi)
        lo, hi = (m, hi) if root(k, m, residence).real < 0 else (lo, m)
        if hi - lo < 1e-12 * hi:
            break
    return 0.5 * (lo + hi)


def screen(sound_speed: float, diameter: float, length: float, pc: float, residence: float, streams: Sequence[Mapping[str, Any]], dead_time: float | None = None, lines: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """streams: {stream, share, dp_Pa}; lines: {stream, length_m, sound_speed_m_s}. No line length, no line check."""
    m = modes(sound_speed, diameter, length)
    k = gain(pc, streams)
    limit = dead_time_limit(k, residence)
    # without an entered dead time: the frequency at the limit
    s = root(k, dead_time or (limit if math.isfinite(limit) else residence), residence)
    chug_hz = s.imag / (2.0 * math.pi) if k > 1.0 or dead_time else None
    stable = True if k <= 1.0 else dead_time < limit if dead_time else None
    warnings = []
    for x in streams:
        if x["dp_Pa"] < GUIDANCE * pc:
            warnings.append(f"The {x['stream']} side of the injector drops {x['dp_Pa'] / pc * 100:.0f} % of the chamber pressure, below the usual {GUIDANCE * 100:.0f} to 20 %: chugging is likely.")
    if stable is False:
        warnings.append(f"Chugging expected at about {chug_hz:.0f} Hz: with a dead time of {dead_time * 1e3:.2g} ms this injector is too soft (limit {limit * 1e3:.2g} ms). A larger injector drop or a longer L* helps.")
    feed = []
    known = {**m, **({"chugging": chug_hz} if k > 1.0 and chug_hz else {})}
    for x in lines or []:
        f = x["sound_speed_m_s"] / (4.0 * x["length_m"])
        near = []
        for name, hz in known.items():
            n = max(1, round((hz / f + 1.0) / 2.0))                        # quarter waves: odd multiples
            h = (2 * n - 1) * f
            if abs(h / hz - 1.0) <= COUPLING and n <= 5:
                near.append({"mode": name, "mode_Hz": hz, "line_Hz": h, "harmonic": 2 * n - 1})
        feed.append({"stream": x["stream"], "length_m": x["length_m"], "sound_speed_m_s": x["sound_speed_m_s"], "quarter_wave_Hz": f, "near": near})
        for q in near:
            warnings.append(f"The {x['stream']} line resonates at {q['line_Hz']:.0f} Hz, within {COUPLING * 100:.0f} % of the {q['mode']} at {q['mode_Hz']:.0f} Hz: change its length.")
    return {"modes_Hz": m, "sound_speed_m_s": sound_speed, "diameter_m": diameter, "length_m": length, "chugging": {"gain": k, "residence_s": residence, "dead_time_s": dead_time, "limit_s": None if math.isinf(limit) else limit, "stable": stable,
            "frequency_Hz": chug_hz, "growth_per_s": s.real if dead_time else None}, "injector": [{"stream": x["stream"], "dp_Pa": x["dp_Pa"], "dp_over_pc": x["dp_Pa"] / pc, "low": x["dp_Pa"] < GUIDANCE * pc} for x in streams], "feed": feed, "warnings": warnings, "label": LABEL}


HYBRID_NOTE = ("The cavity is the port over the grain's length: room before and after the grain is not an input of the hybrid, and lowers the frequencies. The fuel follows the oxidizer with a lag that is not modelled. "
               "The injector's answer uses the formula of a liquid; a two-phase one is stiffer.")
CHOKED = 0.528                                   # oxygen gas: below this pressure ratio the orifice is choked and does not feel the chamber


def screen_hybrid(values: Mapping[str, Any], inputs: Mapping[str, Any], dead_time: float | None = None) -> dict[str, Any]:
    """LIQ-12 for a solved hybrid motor (HYB-05): start, peak pressure and end of the burn. Reads the result, changes nothing."""
    from ..hybrid import grid as hybrid_grid
    c, n, th = values["nominal"]["curves"], values["nominal"], values["thermo"]
    g = hybrid_grid.for_pair(th["pair"])
    kind, L, at = values["feed"]["kind"], float(inputs["grain"]["length_m"]), n["throat_area_m2"]
    burning = [i for i, f in enumerate(c["mdot_fuel_kg_s"]) if f and f > 0 and c["pc_Pa"][i] > 0]
    if not burning:
        raise LiquidError("NOT_BURNING", "this hybrid result has no moment at which it burns", field="stability")
    last = burning[-1]
    if c.get("quality") and n.get("liquid_runout_s") is not None:        # the liquid phase is what an injector is sized for
        last = max((i for i in burning if c["t_s"][i] <= n["liquid_runout_s"]), default=last)
    peak = max(burning, key=lambda i: c["pc_Pa"][i])
    rows = []
    for name, i in (("start", burning[0]), ("peak pressure", peak), ("end of the liquid" if last != burning[-1] else "end", last)):
        pc, of, D = c["pc_Pa"][i], c["of"][i], c["port_diameter_m"][i]
        gas = g.raw(min(max(of, th["of_range"][0]), th["of_range"][1]), min(max(pc, th["pc_range_Pa"][0]), th["pc_range_Pa"][1]))[0]
        T = th["combustion_efficiency"] ** 2 * gas["Tc_K"]
        rt = 8.314462618 / gas["M_kg_mol"] * T
        a = math.sqrt(gas["gamma"] * rt)
        mdot = c["mdot_ox_kg_s"][i] + c["mdot_fuel_kg_s"][i]
        stay = math.pi / 4.0 * D * D * L * pc / rt / mdot
        dp, up = (c.get("injector_dp_Pa") or [None] * (i + 1))[i], c["p_tank_Pa"][i]
        row: dict[str, Any] = {"at": name, "t_s": c["t_s"][i], "pc_Pa": pc, "sound_speed_m_s": a, "diameter_m": D, "length_m": L, "modes_Hz": modes(a, D, L), "chugging": None, "injector": [], "warnings": []}
        if dp and dp > 0:
            share = c["mdot_ox_kg_s"][i] / mdot
            if kind == "gox_regulated" and up and pc / up < CHOKED:
                row["chugging"] = {"gain": 0.0, "residence_s": stay, "dead_time_s": dead_time, "limit_s": None, "stable": True, "frequency_Hz": None, "growth_per_s": None, "note": "choked oxygen orifice: it does not feel the chamber"}
                row["injector"] = [{"stream": "oxidizer", "dp_Pa": dp, "dp_over_pc": dp / pc, "low": False}]
            else:
                s = screen(a, D, L, pc, stay, [{"stream": "oxidizer", "share": share, "dp_Pa": dp}], dead_time)
                row.update({k: s[k] for k in ("chugging", "injector", "warnings")})
        rows.append(row)
    first = rows[0]
    return {**{k: first[k] for k in ("sound_speed_m_s", "diameter_m", "length_m", "modes_Hz", "chugging", "injector")}, "instants": rows, "feed": [], "warnings": list(dict.fromkeys(f"{w} ({r['at']})" for r in rows for w in r["warnings"])), "note": HYBRID_NOTE + ("" if any(r["chugging"] for r in rows) else " This feed has no injector: no chugging check."), "label": LABEL}
