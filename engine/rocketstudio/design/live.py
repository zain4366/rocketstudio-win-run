"""DES-09, DES-10, QA-04, UX-RD3, UX-RD7 (T13): the Rocket Designer's live numbers for one design snapshot.

`compute(design, ml_values)` returns what the bottom strip, the CG/CP markers and the stability bar show: mass
with and without motors, CG, CP, CN_alpha, the static margin in calibers and in % of the length (coloured against
the PLAN 8.8 guideline), and the live apogee estimate. Every number comes from the engine functions the other
pages use, called the same way (verify_T13 L1 recomputes them directly):

  mass, CG     rocketstudio.aero.stability.mass_state (massprops: structure + the motors of the active
               configuration at lift-off, rocketstudio.design.mounts.link)
  CP, CN_alpha rocketstudio.aero.barrowman.analyze at Mach 0.3, alpha 0 (the static margin as usually quoted;
               the Aerodynamics page's "launch_alpha0")
  margin       (CP - CG) / reference length; % of length = margin x reference length / length x 100
  apogee       rocketstudio.flight.fast3dof.simulate, attitude "velocity" (ADR-012 decision 10: "pitch" costs
               2.3x and does not fit the 200 ms budget; it stays for explicit runs), with the drag curves
               power off and on from rocketstudio.aero.drag.curve on aero.module.MACH_GRID, the reference area of
               the aero model, the summed thrust of the motors lit at launch, ISA, sea level, and the launch rail of
               LAUNCH below (ADR-013 decision 5)

Quick mode (DES-10, "mass + diameter + Cd only"): stability is n/a (None) and the apogee flies the quick mass plus
the motors, the area of the quick diameter and a constant Cd.

Everything here is an ESTIMATE for the design while it is edited; the Flight page (T15) flies the full model.
"""

from __future__ import annotations

import copy
import math
import time
from typing import Any

from . import inputs as dinputs
from . import model, mounts

LAUNCH = {"rail_length_m": 1.0, "inclination_deg": 90.0, "heading_deg": 0.0, "elevation_m": 0.0}
# UX-RD3 stability bar: the SET-09 limit (PLAN 8.8 by default; T14 made it editable, Settings > Safety checks). The value
# lives in rocketstudio.recovery.limits.DEFAULTS only; the sidecar passes the project's limit as `guide`.
from ..recovery.limits import DEFAULTS as _LIMITS, stability_guide as _guide  # noqa: E402

GUIDE = _guide(_LIMITS)
LIVE_MACH = 0.3
METHOD = {"name": "live estimate (rocketstudio.design.live)",
          "apogee": "own 3-DOF, attitude 'velocity' (gravity turn), RK4 dt 5 ms burn / 20 ms coast (PLAN 8.7)",
          "stability": "extended Barrowman at Mach 0.3, alpha 0 (rocketstudio.aero)",
          "effects_left_out": ["weathercocking (pitch attitude: Flight page)", "wind", "staging and ignition delays",
                               "launch site other than sea level ISA"]}


def stability_status(margin_cal: float | None, guide: dict | None = None) -> str:
    """UX-RD3 bar colour: green inside the SET-09 guideline, amber below its minimum or above its maximum (when the check is
    on), red unstable."""
    g = guide or GUIDE
    if margin_cal is None or not math.isfinite(margin_cal):
        return "na"
    if margin_cal < 0:
        return "red"
    if g.get("enabled", True) and (margin_cal < g["min_cal"] or margin_cal > g["max_cal"]):
        return "amber"
    return "green"


def _quick_motors(ml_values: dict | None) -> dict:
    """Quick mode: every motor lit at launch in the active configuration, whatever its mount (no geometry)."""
    confs = (ml_values or {}).get("configurations") or []
    if not confs:
        return {"thrust": None, "total_kg": 0.0, "propellant_kg": 0.0, "designations": []}
    cid = (ml_values or {}).get("active") or confs[0]["id"]
    conf = next((c for c in confs if c["id"] == cid), confs[0])
    curves, tot, prop, names = [], 0.0, 0.0, []
    for m in ((conf.get("stages") or [{}])[0].get("mounts") or []):
        curves.append(m["thrust_curve"])
        tot += float(m.get("total_mass_kg") or 0.0)
        prop += float(m.get("propellant_mass_kg") or 0.0)
        names.append(m.get("class_designation") or m.get("designation"))
    return {"thrust": mounts._merge_curves(curves) if curves else None, "total_kg": tot, "propellant_kg": prop, "designations": names}


def flight_input(dry_kg: float, prop_kg: float, thrust: list, area: float, machs, cd_off, cd_on, launch: dict = LAUNCH):
    from ..flight.fast3dof import Fast3DofInput
    return Fast3DofInput(dry_mass_kg=dry_kg, propellant_mass_kg=prop_kg, thrust_time_s=[p[0] for p in thrust],
                         thrust_N=[p[1] for p in thrust], reference_area_m2=area, cd_mach=list(machs), cd_power_off=list(cd_off),
                         cd_power_on=list(cd_on), rail_length_m=launch["rail_length_m"], inclination_deg=launch["inclination_deg"],
                         heading_deg=launch["heading_deg"], elevation_m=launch["elevation_m"], attitude="velocity")


def _fly(inp) -> dict:
    from ..flight.fast3dof import simulate
    r = simulate(inp)
    return {"apogee_m": r.apogee_agl_m, "apogee_time_s": r.apogee_time_s, "max_speed_m_s": r.max_speed_m_s, "max_mach": r.max_mach,
            "rail_exit_speed_m_s": r.rail_exit_speed_m_s, "burnout_time_s": r.burnout_time_s, "attitude": inp.attitude}


def compute(design: dict, ml_values: dict | None = None, cancelled=None, launch: dict = LAUNCH, guide: dict | None = None) -> dict[str, Any]:
    """DES-09 / DES-10: the live numbers. `cancelled()` (optional) is checked between stages; when it says True the
    computation stops with None (a newer edit superseded this one). `guide`: the project's SET-09 stability limit
    (rocketstudio.recovery.limits.stability_guide; default PLAN 8.8)."""
    guide = dict(guide or GUIDE)
    t0 = time.perf_counter()
    tm: dict[str, float] = {}

    def lap(k: str) -> bool:
        tm[k] = (time.perf_counter() - t0) * 1000.0
        return bool(cancelled and cancelled())

    out: dict[str, Any] = {"mode": "full", "warnings": [], "method": METHOD, "guide": guide, "launch": dict(launch)}
    quick = dinputs.quick_of(design)
    if quick:
        out["mode"] = "quick"
        qm = _quick_motors(ml_values)
        area = math.pi * quick["diameter_m"] ** 2 / 4
        launch_kg = quick["mass_kg"] + qm["total_kg"]
        out.update(mass={"structure_kg": quick["mass_kg"], "launch_kg": launch_kg, "without_motor_kg": quick["mass_kg"]},
                   cg_x_m=None, cp_x_m=None, cna=None, margin_cal=None, margin_pct_length=None, stability_status="na",
                   length_m=None, diameter_m=quick["diameter_m"], ref_length_m=quick["diameter_m"], badge="ESTIMATE",
                   motor={"designations": qm["designations"]}, stability_note="n/a in quick mode (no geometry)")
        if lap("mass"):
            return None
        if qm["thrust"] is None:
            out["apogee"] = None
            out["apogee_why"] = "choose a motor in the Motor Library (Use in flight)"
        else:
            machs = [0.0, 5.0]
            inp = flight_input(launch_kg - qm["propellant_kg"], qm["propellant_kg"], qm["thrust"], area, machs, [quick["cd"]] * 2,
                               [quick["cd"]] * 2, launch)
            out["apogee"] = _fly(inp)
        lap("apogee")
        out["timing_ms"] = tm
        return out

    from ..aero import barrowman as bm
    from ..aero import drag as dg
    from ..aero import geometry as geo
    from ..aero import stability as st
    from ..aero.module import MACH_GRID, configuration
    stages, cid = configuration(design, None)
    link = mounts.link(design, ml_values)
    motors = link["motors"] or None
    out["warnings"] += link["warnings"]
    # one mass-properties pass for the structure and the lift-off state (massprops.compute: the same functions as
    # aero.stability.mass_state, without a second copy of the design; verify_T13 L1 compares them)
    from . import massprops
    mpr = massprops.compute(model.clone(design), motors, stages)
    s_t = mpr["structure"]
    l_t = mpr.get("launch") or s_t
    struct = {"mass_kg": s_t["mass_kg"], "cg_x_m": s_t["cg_m"][0]}
    launch_ms = {"mass_kg": l_t["mass_kg"], "cg_x_m": l_t["cg_m"][0]}
    if lap("mass"):
        return None
    m = geo.build(design, stages)
    a0 = bm.analyze(m, LIVE_MACH, 0.0)
    if lap("stability"):
        return None
    margin = st.margin(a0["cp_x_m"], launch_ms["cg_x_m"], m.ref_length)
    pct = margin * m.ref_length / m.length * 100.0 if m.length > 0 else float("nan")
    out.update(mass={"structure_kg": struct["mass_kg"], "launch_kg": launch_ms["mass_kg"], "without_motor_kg": struct["mass_kg"]},
               cg_x_m=launch_ms["cg_x_m"], cg_structure_x_m=struct["cg_x_m"], cp_x_m=a0["cp_x_m"], cna=a0["cna"], margin_cal=margin,
               margin_pct_length=pct, stability_status=stability_status(margin, guide), length_m=m.length, diameter_m=m.ref_length,
               ref_length_m=m.ref_length, badge=a0["badge"], configuration=cid,
               motor={"configuration": link["configuration"], "linked": link["linked"], "designations": link["designations"]})
    if not motors:
        out["stability_note"] = "without a motor: pick one in the Motor Library to see the lift-off margin"
    if link["thrust"] is None:
        out["apogee"] = None
        out["apogee_why"] = ("choose a motor: select the motor mount, then Choose motor" if not link["linked"]
                             else "the motors lit at launch have no thrust curve")
        out["timing_ms"] = tm
        return out
    air = dg.isa(launch["elevation_m"])
    mareas = st.motor_base_areas(design, m, motors)
    if mareas:      # both power states in one pass (each equals drag.curve's, ADR-013 decision 20)
        d_off, d_on = dg.curve_pair(m, MACH_GRID, air, mareas)
    else:
        d_off = d_on = dg.curve(m, MACH_GRID, air)
    if lap("drag"):
        return None
    inp = flight_input(launch_ms["mass_kg"] - link["propellant_kg"], link["propellant_kg"], link["thrust"], m.ref_area,
                       MACH_GRID, d_off["cd"], d_on["cd"], launch)
    out["apogee"] = _fly(inp)
    lap("apogee")
    out["timing_ms"] = tm
    return out


def design_of(raw: Any) -> dict:
    """The normalized design (with quick mode) from stored inputs (DesignInputs at the boundary)."""
    return dinputs.validate(copy.deepcopy(raw))
