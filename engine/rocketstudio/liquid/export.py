"""LIQ-18 (T32a, ADR-037 decision 7): a liquid engine as a motor file: .eng, .rse and .csv through the SOL-10 writers.

The Liquid page solves one steady operating point; its tanks say how long it lasts. The thrust curve follows from both: a straight rise while the valves open, the rated thrust at the
page's ambient pressure, a straight fall of the same length. Rise and fall together carry the impulse of one of them at full thrust, so the curve's impulse is thrust x burn time and the
propellant used is flow x burn time, as on the page.
"""

from __future__ import annotations

from typing import Any, Mapping

from ..core.appinfo import app_ref

RAMP_S = 0.05                    # opening and closing time of the main valves: own value, of small ball valves
PLATEAU_POINTS = 40
EXPORTS = {"eng": ".eng", "rse": ".rse", "csv": ".csv"}


def curve(thrust: float, burn_time: float) -> tuple[list[float], list[float]]:
    r = min(RAMP_S, burn_time / 4.0)
    n = PLATEAU_POINTS
    return [0.0, *(r + (burn_time - r) * i / n for i in range(n + 1)), burn_time + r], [0.0, *([thrust] * (n + 1)), 0.0]


def as_motor(values: Mapping[str, Any], layout: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The engine laid out as a motor's result (nominal.curves, nominal, hardware), which the writers and the motor configurations read."""
    from ..motors import own
    from ..units import motor_class, motor_designation
    lay = layout or own.liquid_layout(values)
    e, ch, tanks = values["engine"], values["chamber"], values["tanks"]
    F, tb = float(e["thrust_N"]), float(tanks["burn_time_s"])
    t, f = curve(F, tb)
    full, _, empty, _ = own._balance(lay["parts"])
    it, used = F * tb, full - empty
    done, left = 0.0, [used]
    for a, b, fa, fb in zip(t, t[1:], f, f[1:]):
        done += 0.5 * (fa + fb) * (b - a)
        left.append(max(used * (1.0 - done / it), 0.0))
    radii = [tanks["oxidizer"]["radius_m"] + tanks["oxidizer"]["wall_m"], tanks["fuel"]["radius_m"] + tanks["fuel"]["wall_m"], 0.5 * ch["exit_diameter_m"], 0.5 * ch["chamber_diameter_m"]]
    b = (values.get("pressurant") or {}).get("bottle")
    if b:
        radii.append(b["radius_m"] + b["wall_m"])
    pa = float(values["operating"]["ambient_p_Pa"])
    return {"engine": e, "liquid": True, "source": values.get("source", ""), "badge": "ESTIMATE",
            "nominal": {"curves": {"t_s": t, "thrust_amb_N": f, "propellant_mass_kg": left}, "total_impulse_Ns": it, "average_thrust_N": it / t[-1], "peak_thrust_N": F, "burn_time_s": t[-1],
                        "isp_s": e["isp_s"], "throat_area_m2": ch["throat_area_m2"], "exit_area_m2": ch["exit_area_m2"], "ambient_p_Pa": pa,
                        "class": {"letter": motor_class(it), "designation": motor_designation(it, it / t[-1])}},
            "hardware": {"outer_diameter_m": 2.0 * max(radii), "length_m": lay["length_m"], "dry_mass_kg": empty, "propellant_mass_kg": used, "loaded_mass_kg": full, "designation": "",
                         "manufacturer": app_ref()["name"], "dry_mass_from": "tanks, pressurant, engine and what stays in the tanks (rough estimates)"}}


def write(values: Mapping[str, Any], kind: str) -> str:
    from ..solid import export as sol
    return {"eng": sol.to_eng, "rse": sol.to_rse, "csv": sol.to_csv}[kind](as_motor(values))
