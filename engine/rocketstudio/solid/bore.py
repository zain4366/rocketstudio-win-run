"""SOL-15, SOL-14 (T21a; ADR-026; V-SOL-15): what each grain segment does, and the flow down the bore.

`block` turns one solved burn into the result's `by_segment`: for every segment its Kn, its share of the gas, its impulse, its burnout, and at its aft
end the port-to-throat area ratio, the mass flux and the core Mach number against time.

Core Mach number   the subsonic solution M of the isentropic area-Mach relation at
                     A/A* = p A_port / (c* m)
                   m is the gas that passes the segment's aft end: the part of the nozzle's flow that was made up to there; c* the delivered value of
                   that gas. With one propellant this is A_port / A_t divided by the part made up to there, so for the last segment the port-to-throat
                   area ratio itself: the definition of the guideline below. A port that would need A/A* < 1 chokes (M = 1).
                   Given from the end of ignition to the last web burnout; before and after, the flow in the port is not steady.
Guideline          C. E. Rogers, "Erosive Burning Design Criteria for High Power and Experimental/Amateur Solid Rocket Motors", High Power Rocketry 36(1),
                   January 2005: not erosive up to a core Mach number of 0.50; 0.70 is the highest it recommends. The two limits in force are the project's
                   (recovery/limits.py, SET-09); `alert` compares with them when a page is read, so a changed limit makes no result stale.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from . import stack
from .burnback import MotorGeometry

POINTS = 150
SIG = 6
BISECTIONS = 54
GONE = 1e-6                      # a segment is burnt out when this fraction of its web is left (the burn can end inside the last, tiny web step)
SOURCE = ('C. E. Rogers, "Erosive Burning Design Criteria for High Power and Experimental/Amateur Solid Rocket Motors", High Power Rocketry 36(1), '
          "January 2005: not erosive up to core Mach 0.50; 0.70 is the highest it recommends")
GUIDANCE = "guidance, not a rule: follow your club's safety code and test on the ground"
MACH_METHOD = "Isentropic area-Mach relation at the aft end of each segment, from the end of ignition to web burnout"
SHARE_METHOD = ("A segment's share of pressure and thrust is its share of the gas made at that instant; its Kn is its own burning area over the throat area. "
                "It says where the gas comes from, not what the motor would do without the segment")


def area_ratio(M, g):
    """A/A* of the isentropic area-Mach relation."""
    return (1.0 / M) * (2.0 / (g + 1.0) * (1.0 + 0.5 * (g - 1.0) * M * M)) ** ((g + 1.0) / (2.0 * (g - 1.0)))


def core_mach(ratio, g) -> np.ndarray:
    """Subsonic Mach number of the area ratios `ratio` (NaN stays NaN; 1 below an area ratio of 1). Bisection: the relation falls steadily from
    infinity to 1 between Mach 0 and 1."""
    ratio, g = np.broadcast_arrays(np.asarray(ratio, dtype=float), np.asarray(g, dtype=float))
    lo, hi = np.zeros(ratio.shape), np.ones(ratio.shape)
    for _ in range(BISECTIONS):
        mid = 0.5 * (lo + hi)
        above = area_ratio(mid, g) > ratio
        lo, hi = np.where(above, mid, lo), np.where(above, hi, mid)
    return np.where(np.isnan(ratio), np.nan, np.where(ratio <= 1.0, 1.0, 0.5 * (lo + hi)))


def _row(a) -> list:
    return [None if not math.isfinite(x) else float(f"{x:.{SIG}g}") for x in np.asarray(a, dtype=float).tolist()]


def segment_flow(geo: MotorGeometry, res, streams: Sequence[stack.Stream], of_segment: Sequence[int], nozzle) -> dict[str, np.ndarray]:
    """Arrays [segment, instant] of a solved burn, every instant the solver has: burning area, port area, mass flow made, share of the gas, mass flux,
    A/A*, gamma and core Mach at the aft end, plus the web of each stream and the throat area."""
    ch, k_of = res.channels, np.asarray(of_segment)
    t, pc = ch["t_s"], ch["pc_Pa"]
    n = len(t)
    if isinstance(res, stack.StackResult):
        webs, rates, y_all = res.webs, res.rates, res.shares
    else:
        webs, rates, y_all = ch["web_m"][None, :], ch["burn_rate_m_s"][None, :], np.ones((1, n))
    At = ch.get("throat_area_m2", np.full(n, nozzle.At))
    rho = np.array([s.density for s in streams])
    seg_w = webs[k_of]
    ab = np.array([np.interp(x, geo.w, a) for x, a in zip(seg_w, geo.seg_burning_area)])
    ap = np.array([np.interp(x, geo.w, a) for x, a in zip(seg_w, geo.seg_port_area)])
    made = ab * rho[k_of][:, None] * rates[k_of]
    total = made.sum(axis=0)
    share = np.empty_like(made)
    now = np.full(len(k_of), 1.0 / len(k_of))
    for i in range(n):                                   # after the last web is gone the shares of that moment hold
        if total[i] > 0.0:
            now = made[:, i] / total[i]
        share[:, i] = now
    s = res.summary
    steady = (t >= s["t_ignition_s"]) & (t <= s["t_web_burnout_s"]) & (total > 0.0) & (pc > 0.0)
    mix = stack.Mixture(streams, nozzle)
    cs_all = np.array([mix.flow(y_all[:, i])[1] for i in range(n)])
    cum, upto = np.cumsum(made, axis=0), np.cumsum(share, axis=0)
    ratio, gamma = np.full_like(made, np.nan), np.empty_like(made)
    for i in range(len(k_of)):
        _, cs, gamma[i] = stack.local_gas(mix, made[: i + 1], k_of[: i + 1], len(streams), y_all)
        with np.errstate(divide="ignore", invalid="ignore"):
            r = ap[i] / (At * upto[i]) * (cs_all / cs)
        ratio[i] = np.where(steady & (upto[i] > 0.0) & (ap[i] > 0.0), r, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        flux = np.where(ap > 0, cum / ap, np.nan)
        port_throat = ap / At
    return {"t": t, "pc": pc, "At": At, "webs": webs, "steady": steady, "area": ab, "port": ap, "made": made, "share": share, "flux": flux, "port_to_throat": port_throat,
            "area_ratio": ratio, "gamma": gamma, "mach": core_mach(ratio, gamma)}


def block(geo: MotorGeometry, res, streams: Sequence[stack.Stream], of_segment: Sequence[int], nozzle) -> dict[str, Any]:
    """The result's `by_segment` (module text)."""
    f = segment_flow(geo, res, streams, of_segment, nozzle)
    t, share, mach, S = f["t"], f["share"], f["mach"], range(len(of_segment))
    thrust, n = res.channels["thrust_amb_N"], len(t)

    def integ(v: np.ndarray) -> float:
        return float(np.sum(0.5 * (v[1:] + v[:-1]) * np.diff(t)))
    total = res.summary["total_impulse_Ns"]
    kn = f["area"] / f["At"]
    keep = {0, 1, n - 2, n - 1, int(res.channels["pc_Pa"].argmax()), int(np.searchsorted(t, res.summary["t_ignition_s"])),
            int(np.searchsorted(t, res.summary["t_web_burnout_s"])), *np.round(np.linspace(0, n - 1, POINTS)).astype(int).tolist()}
    rows = []
    for i in S:
        tab, k = geo.segments[i], of_segment[i]
        w = f["webs"][k]
        gone = np.flatnonzero(w >= tab.web_burnout * (1.0 - GONE))
        j = int(gone[0]) if gone.size else None
        if j is not None:
            keep |= {j - 1, j}
        rho = streams[k].density
        row = {"segment": i + 1, "propellant": int(k), "propellant_mass_kg": rho * tab.volume0, "unburnt_kg": float(rho * tab.volume(w[-1])), "total_impulse_Ns": integ(thrust * share[i]),
               "t_burnout_s": None if j is None else float(t[j]), "kn_initial": float(kn[i, 0]), "kn_max": float(kn[i].max()), "core": None}
        row["impulse_fraction"] = row["total_impulse_Ns"] / total if total > 0 else 0.0
        if np.any(np.isfinite(mach[i])):
            m = int(np.nanargmax(mach[i]))
            keep.add(m)
            row["core"] = {"mach_max": float(mach[i, m]), "t_s": float(t[m]), "port_to_throat": float(f["port_to_throat"][i, m]), "mass_flux_kg_m2s": float(f["flux"][i, m]),
                           "mach_at_ignition": float(mach[i, int(np.flatnonzero(np.isfinite(mach[i]))[0])])}
        rows.append(row)
    idx = np.array(sorted(i for i in keep if 0 <= i < n))
    props = []
    for k, st in enumerate(streams):
        mine = [i + 1 for i in S if of_segment[i] == k]
        p = {"key": st.key, "name": st.name, "segments": mine, "density_kg_m3": st.density, "propellant_mass_kg": sum(rows[i - 1]["propellant_mass_kg"] for i in mine)}
        if len(streams) > 1:                              # one propellant: the result's own `thermo` and `burn_rate`
            p.update(thermo=st.gas.as_dict(), burn_rate=st.law.as_dict(), combustion_efficiency=st.combustion_efficiency)
        props.append(p)
    steady = np.where(f["steady"], 1.0, np.nan)
    return {"mixed": len(streams) > 1, "propellants": props, "segments": rows,
            "curves": {"t_s": _row(t[idx]), "pc_Pa": _row(f["pc"][idx]), "thrust_amb_N": _row(thrust[idx]), "kn": [_row(kn[i, idx]) for i in S],
                       "share": [_row(share[i, idx]) for i in S], "core_mach": [_row(mach[i, idx]) for i in S],
                       "port_to_throat": [_row((f["port_to_throat"][i] * steady)[idx]) for i in S],
                       "mass_flux_kg_m2s": [_row((f["flux"][i] * steady)[idx]) for i in S], "web_m": [_row(w[idx]) for w in f["webs"]]},
            "methods": {"mach": MACH_METHOD, "shares": SHARE_METHOD, **({"mixture": stack.METHOD} if len(streams) > 1 else {})}}


# ----------------------------------------------------------------------------- the guidance alert (SET-09), when a page is read

LEVELS = ("none", "caution", "strong")
TEXT = {"none": "below the caution level of {warn:g}", "caution": "above the caution level of {warn:g}: erosive burning is possible at the start of the burn",
        "strong": "above the strong warning level of {strong:g}: expect erosive burning, a pressure peak at ignition and a hotter case near the nozzle"}


def _since(t: Sequence[float], m: Sequence[float | None], limit: float) -> list[list[float]]:
    """The spans of time in which the curve is above the limit (straight lines between its points)."""
    out, start, before = [], None, None
    for x, y in zip(t, m):
        if y is None:
            if start is not None:
                out.append([start, before[0]])
            start, before = None, None
            continue
        if y > limit and start is None:
            start = x if before is None or before[1] == y else before[0] + (limit - before[1]) / (y - before[1]) * (x - before[0])
        elif y <= limit and start is not None:
            out.append([start, before[0] + (limit - before[1]) / (y - before[1]) * (x - before[0]) if y != before[1] else x])
            start = None
        before = (x, y)
    if start is not None:
        out.append([start, before[0]])
    return out


def alert(by_segment: Mapping[str, Any] | None, limit: Mapping[str, Any]) -> dict[str, Any]:
    """The core Mach number of every segment against the limits in force ({enabled, warn_above, strong_above})."""
    warn, strong = float(limit["warn_above"]), float(limit["strong_above"])
    out: dict[str, Any] = {"level": "na", "text": "", "segment": None, "t_s": None, "mach": None, "limits": {"warn_above": warn, "strong_above": strong}, "enabled": bool(limit["enabled"]),
                           "segments": [], "source": SOURCE, "guidance": GUIDANCE}
    if not by_segment:
        return dict(out, text="This result was made before the core Mach number was added. Simulate again to see it.", reason="old_result")
    c = by_segment["curves"]
    worst = None
    for i, r in enumerate(by_segment["segments"]):
        core = r.get("core")
        if not core:
            out["segments"].append({"segment": r["segment"], "level": "na", "mach": None, "above": []})
            continue
        m = core["mach_max"]
        lv = "strong" if m > strong else "caution" if m > warn else "none"
        out["segments"].append({"segment": r["segment"], "level": lv if limit["enabled"] else "off", "mach": m, "t_s": core["t_s"], "port_to_throat": core["port_to_throat"],
                                "above": _since(c["t_s"], c["core_mach"][i], warn) if limit["enabled"] else []})
        if worst is None or m > worst[1]["mach_max"]:
            worst = (r["segment"], core, lv)
    if worst is None:
        return dict(out, text="This grain has no port, so there is no core flow.", reason="no_port")
    seg, core, lv = worst
    out.update(segment=seg, t_s=core["t_s"], mach=core["mach_max"], level=lv if limit["enabled"] else "off")
    where = "the core" if len(by_segment["segments"]) == 1 else f"segment {seg}"
    out["text"] = f"The core Mach number reaches {core['mach_max']:.2f} at the aft end of {where}" + (
        ", " + TEXT[lv].format(warn=warn, strong=strong) if limit["enabled"] else ". The check is switched off in the safety limits") + "."
    if limit["enabled"] and lv != "none":
        out["fix"] = f"Widen the core of {where}, shorten the grain, use a slower propellant there, or make the throat smaller (which raises the chamber pressure)"
    return out
