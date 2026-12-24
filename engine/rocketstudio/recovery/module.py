"""STR-04, STR-05, STR-06, STR-08, STR-09, STR-11, STR-12, STR-13 (T14): the recovery module's solver (module id "recovery";
project inputs = modules.recovery.inputs through RecoveryInputs).

`compute(design, ml_values, aero_values, env_values, inputs)` flies the rocket of the design result with the motors of the
active motor configuration and gives everything the Recovery and Safety checks tabs show:

  ascent     the own 3-DOF (rocketstudio.flight.fast3dof, attitude "velocity", as the Rocket Designer's live strip; ADR-012
             decision 10) with the environment's site, rail and wind table and the drag curves of the aero result: apogee,
             burnout, rail-exit speed, max speed, Mach and dynamic pressure (max-Q from the trajectory, inertial speed),
             thrust-to-weight (average thrust over the burn / lift-off weight, ADR-014 decision 5), motor class, the
             static margin of the aero result (lift-off, alpha 0), and the accelerometer altimeter's velocity estimate
  devices    every parachute and streamer with its drag area (parachute: Cd on pi D^2/4, automatic Cd 0.8; streamer: the
             Niskanen correlation unless a Cd is set) and its deployment for the configuration (deploy_by_config, else deploy)
  events     rocketstudio.recovery.events: deployment times, altitudes and speeds, the descent from apogee and the drift
             layer by layer; single or dual deployment; the event timeline (launch, rail exit, burnout, apogee, deployments,
             landing)
  opening    Knacke opening force and fill time per canopy (rocketstudio.recovery.opening)
  joints     one per bay (the body tube that holds a parachute or streamer; it separates at its front): ejection charge
             (rocketstudio.recovery.charge, labelled "estimate — ground-test it") and shear pins both ways
             (rocketstudio.recovery.shearpins) against the drag separation at burnout and the drogue's opening
  parts      the rocket split at the joints: mass at burnout of each part, landing kinetic energy (STR-13)
  cords      shock cords: snatch energy and, with the cord's rating, the shortest cord (rocketstudio.recovery.opening)
  measures   what the safety checks compare (rocketstudio.recovery.safety; the verdicts are evaluated when read)

Registered in core.modules.PROVIDERS (T14) with RecoveryInputs; it depends on design, motor_library, aero and environment
(core.modules.DECLARED), so a design, motor or environment change marks it Stale, and flight depends on it.
"""

from __future__ import annotations

import bisect
import copy
import math
from typing import Any, Literal

import numpy as np
from pydantic import ConfigDict, Field

from ..design.inputs import AsGiven
from . import charge, descent, events, opening, shearpins

MODULE_ID = "recovery"
DEFAULT_PRESSURE_PA = 15.0 * charge.PSI         # a common starting point for a charge (ADR-014 decision 6); ground-test it
BADGE = "ESTIMATE"
METHOD = {
    "name": "recovery and safety (rocketstudio.recovery)",
    "ascent": "own 3-DOF, attitude 'velocity' (gravity turn), RK4 5 ms burn / 20 ms coast (PLAN 8.7), with the environment's wind",
    "descent": "point mass from apogee in the wind table's wind, RK4 10 ms / 50 ms, events located inside the step; body drag "
               "until a device opens, then the open devices' drag areas",
    "drift": "wind drift integrated through the multi-level wind table and booked per layer (STR-12), plus the carry from "
             "the apogee's horizontal speed",
    "opening": opening.METHOD,
    "charge": charge.METHOD,
    "pins": "both ways: hold with the lowest strength (x0.74), separate with the highest (x1.38), design factors 2 (Nakka App. G)",
    "references": ["Knacke, Parachute Recovery Systems Design Manual, NWC TP 6575 (1991)",
                   "Niskanen, OpenRocket technical documentation 13.05 (2013), App. C (streamers)",
                   "Nakka, Appendices G and H (2024): nylon screws, ejection charge"],
    "effects_left_out": ["parachute inflation during the descent (drag area opens at once; the fill time is used for the opening "
                         "force only)", "body drag under a canopy (faster, conservative descent)", "pendulum and glide",
                         "staging and separate descent of stages", "the flight after a deployment during the ascent",
                         "weathercocking on the ascent (attitude 'velocity')", "Monte Carlo spread (T16)"],
}


class PinInputs(AsGiven):
    model_config = ConfigDict(extra="forbid")
    pin_id: str = Field("nylon-4-40", max_length=40, description="a pin of data/recovery/shear_pins.json, or 'custom'")
    strength_N: float | None = Field(None, gt=0, le=1e5, description="custom pin: single-shear strength (N)")
    count: int | None = Field(None, ge=1, le=64, description="pins used (None: the sizing proposes the count)")


class ChargeInputs(AsGiven):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["bp", "co2"] = "bp"
    pressure_Pa: float | None = Field(None, gt=0, le=2e6, description="target pressure rise in the bay")
    bp_g: float | None = Field(None, gt=0, le=100.0, description="charge used (black powder, g): the pressure follows from it")


class JointInputs(AsGiven):
    model_config = ConfigDict(extra="forbid")
    pins: PinInputs = Field(default_factory=PinInputs)
    hold_factor: float = Field(shearpins.HOLD_FACTOR, ge=1.0, le=10.0)
    sep_factor: float = Field(shearpins.SEP_FACTOR, ge=1.0, le=10.0)
    charge: ChargeInputs = Field(default_factory=ChargeInputs)
    bay_length_m: float | None = Field(None, gt=0, le=20.0)
    bay_diameter_m: float | None = Field(None, gt=0, le=5.0)


class CordInputs(AsGiven):
    model_config = ConfigDict(extra="forbid")
    breaking_N: float | None = Field(None, gt=0, le=1e7, description="the cord's breaking strength (datasheet)")
    elongation: float | None = Field(None, gt=0, le=2.0, description="elongation at break (0.2 = 20 %)")
    factor: float = Field(2.0, ge=1.0, le=10.0)


class RecoveryInputs(AsGiven):
    """STR-04..STR-13: modules.recovery.inputs. Devices and their deployments live in the design (parachute and streamer
    components, deploy and deploy_by_config); here: which motor configuration, and per bay (keyed by the id of the body
    tube that holds the device) the pins and the charge, per shock cord its rating."""
    model_config = ConfigDict(extra="forbid")
    configuration: str | None = Field(None, max_length=64)
    joints: dict[str, JointInputs] = Field(default_factory=dict)
    cords: dict[str, CordInputs] = Field(default_factory=dict)
    fill_n: float = Field(opening.FILL_N_STANDARD, gt=0, le=40.0, description="Knacke fill constant (4.0 standard porosity)")
    cx: float = Field(opening.CX_SOLID_FLAT, gt=0, le=5.0, description="opening-force coefficient")


# ----------------------------------------------------------------------------------------------- helpers

def _walk(c: dict, parent: dict | None = None):
    yield c, parent
    for k in c.get("children", []):
        yield from _walk(k, c)


def _finite(x: Any) -> Any:
    if isinstance(x, float):
        return float(x) if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    if isinstance(x, np.generic):
        return _finite(x.item())
    return x


def _surface_density(mat: dict | None) -> float | None:
    if isinstance(mat, dict) and mat.get("type") == "surface" and (mat.get("density") or 0) > 0:
        return float(mat["density"])
    return None


def devices_of(design: dict, config_id: str | None, rows: dict | None) -> list[dict]:
    """STR-04: the rocket's parachutes and streamers with their drag areas and the deployment for the configuration
    (deploy_by_config[config] when the design has one, else deploy; the .ork deploy fields land in these)."""
    out = []
    for c, parent in _walk(design["rocket"]):
        if c["type"] not in ("parachute", "streamer"):
            continue
        by = c.get("deploy_by_config") or {}
        per = bool(config_id) and config_id in by
        dep = dict(by[config_id]) if per else dict(c.get("deploy") or {})
        d = {"id": c["id"], "name": c.get("name") or c["type"], "kind": c["type"], "parent_id": parent["id"] if parent else None,
             "parent_type": parent["type"] if parent else None, "event": dep.get("event", "ejection"),
             "altitude_m": float(dep.get("altitude_m", 0.0) or 0.0), "delay_s": float(dep.get("delay_s", 0.0) or 0.0), "per_configuration": per}
        if c["type"] == "parachute":
            cd = descent.PARACHUTE_CD_AUTO if c.get("cd_auto", True) else float(c.get("cd") or 0.0)
            d.update(diameter_m=float(c.get("diameter_m") or 0.0), cd=cd, cda_m2=descent.parachute_cda(float(c.get("diameter_m") or 0.0), cd),
                     cd_source="automatic (flat circular canopy)" if c.get("cd_auto", True) else "set", badge=BADGE,
                     method="parachute: Cd on the nominal area pi D^2 / 4")
        else:
            L, W = float(c.get("strip_length_m") or 0.0), float(c.get("strip_width_m") or 0.0)
            if c.get("cd_auto", True) or not c.get("cd"):
                cd = descent.streamer_cd(L, W, _surface_density(c.get("material")))
                src = "correlation (Niskanen 2013, App. C)"
            else:
                cd, src = float(c["cd"]), "set"
            d.update(diameter_m=None, strip_length_m=L, strip_width_m=W, cd=cd, cda_m2=cd * L * W, cd_source=src, badge=BADGE,
                     method=descent.STREAMER_METHOD)
        r = (rows or {}).get(c["id"])
        d["x_m"] = (r["x_front_m"] + 0.5 * r["length_m"]) if r else None
        out.append(d)
    return out


def _class_letter(total_ns: float) -> str | None:
    bounds = (2.5, 5, 10, 20, 40, 80, 160, 320, 640, 1280, 2560, 5120, 10240, 20480, 40960)     # PLAN 8.2
    if not total_ns or total_ns <= 0:
        return None
    i = bisect.bisect_left(bounds, total_ns)
    return "ABCDEFGHIJKLMNO"[i] if i < len(bounds) else "O+"


def _accel_estimate(traj: dict, g: float) -> tuple[np.ndarray, np.ndarray]:
    """The single-axis accelerometer altimeter's velocity estimate along the ascent: it integrates (a_axis - g) as if the
    flight were vertical. With the specific force along the path a_axis = dV/dt + g sin(gamma), v_est = V(t) - g
    integral(1 - sin gamma) dt."""
    t = np.asarray(traj["t_s"], float)
    z = np.asarray(traj["z_m"], float)
    V = np.asarray(traj["speed_m_s"], float)
    dz = np.gradient(z, t) if len(t) > 2 else np.zeros_like(t)
    sg = np.where(V > 1e-9, np.clip(dz / np.maximum(V, 1e-9), -1.0, 1.0), 1.0)
    integ = np.concatenate([[0.0], np.cumsum(0.5 * ((1 - sg[1:]) + (1 - sg[:-1])) * np.diff(t))])
    return t, V - g * integ


def _interp(t: float, ts, ys) -> float:
    return float(np.interp(t, ts, ys))


# ----------------------------------------------------------------------------------------------- compute

_CAPTURE: dict | None = None      # tools/run_T14.py (verify_T14 E1): the 3-DOF input of the last compute, to recheck it


def capture_ascent_input(on: bool = True) -> dict | None:
    """Keep the 3-DOF input of the next computes (a dict filled with "ascent_input"), for independent rechecks."""
    global _CAPTURE
    _CAPTURE = {} if on else None
    return _CAPTURE

def compute(design: dict, ml_values: dict | None, aero_values: dict | None, env_values: dict | None, inputs: Any) -> dict:
    """STR-04..STR-13: the recovery values for the design (normalized), the motor configurations' solved values, the aero
    result (None: computed here the same way), the environment's resolved values and the recovery inputs."""
    from ..core.modules import ModuleError
    from ..design import massprops, mounts
    from ..design.live import flight_input
    from ..flight import environment
    from ..flight.atmosphere import G0
    from ..flight.fast3dof import simulate

    inp = inputs if isinstance(inputs, RecoveryInputs) else RecoveryInputs.model_validate(inputs or {})
    warnings: list[str] = []
    ml = copy.deepcopy(ml_values) if ml_values else None
    if ml and inp.configuration:
        if any(c.get("id") == inp.configuration for c in ml.get("configurations") or []):
            ml["active"] = inp.configuration
        else:
            warnings.append(f"motor configuration {inp.configuration!r} not found: the active one is flown")
    link = mounts.link(design, ml) if ml else None
    if not link or not link.get("thrust"):
        raise ModuleError("NO_MOTOR", "the rocket has no motor to fly", "recovery flies the rocket to apogee to find the "
                          "deployment speeds and the descent", "choose a motor: select the motor mount in the Rocket Designer, then "
                          "Choose motor (or Use in flight in the Motor Library)", "motor_library")
    warnings += link.get("warnings") or []
    cfg = link["configuration"] or {}
    cfg_id = cfg.get("id")
    motors = link["motors"] or None
    mp = massprops.compute(copy.deepcopy(design), motors)
    launch, burnout, struct = mp.get("launch") or mp["structure"], mp.get("burnout") or mp["structure"], mp["structure"]
    rows = {r["id"]: r for r in mp["components"]}
    if aero_values is None:
        from ..aero import module as am
        aero_values = am.analyze(design, None, motors, 0.3, 0.0)
    machs = list(aero_values["drag"]["power_off"]["mach"])
    cd_off = list(aero_values["drag"]["power_off"]["cd"])
    cd_on = list(aero_values["drag"]["power_on"]["cd"])
    aref = float(aero_values["ref_area_m2"])
    env = env_values or environment.resolve({})
    prof = environment.profile_of(env)
    elev = float(env["site"]["elevation_m"])
    rail = env["rail"]
    launch_cfg = {"rail_length_m": rail["length_m"], "inclination_deg": rail["inclination_deg"], "heading_deg": rail["heading_deg"],
                  "elevation_m": elev}

    # ---------------------------------------------------------------- ascent (own 3-DOF)
    fin = flight_input(launch["mass_kg"] - link["propellant_kg"], link["propellant_kg"], link["thrust"], aref, machs, cd_off, cd_on, launch_cfg)
    fin.atmosphere = prof.layered()
    if _CAPTURE is not None:
        _CAPTURE["ascent_input"] = fin
    try:
        asc = simulate(fin, keep_trajectory=True)
    except RuntimeError as exc:
        raise ModuleError("ASCENT_FAILED", str(exc), "the 3-DOF could not fly the rocket to apogee",
                          "check the motor's thrust against the lift-off mass", "motor_library") from None
    tr = asc.trajectory
    ts, zs, vs = np.asarray(tr["t_s"]), np.asarray(tr["z_m"]), np.asarray(tr["speed_m_s"])
    rho_tr = np.array([prof.at(float(z))[2] for z in zs])
    q_tr = 0.5 * rho_tr * vs * vs
    iq = int(np.argmax(q_tr))
    th = np.asarray(link["thrust"], float)
    impulse = float(np.trapezoid(th[:, 1], th[:, 0])) if hasattr(np, "trapezoid") else float(np.trapz(th[:, 1], th[:, 0]))
    t_burn = float(th[-1, 0]) if len(th) else 0.0
    avg_thrust = impulse / t_burn if t_burn > 0 else 0.0
    tw = avg_thrust / (launch["mass_kg"] * G0)
    margin = ((aero_values.get("margin_cal") or {}).get("launch_alpha0"))
    tacc, vest = _accel_estimate(tr, G0)
    acc_cross = None
    for k in range(1, len(tacc)):
        if tacc[k] > asc.burnout_time_s and vest[k - 1] > 0 >= vest[k]:
            f = vest[k - 1] / (vest[k - 1] - vest[k])
            acc_cross = float(tacc[k - 1] + f * (tacc[k] - tacc[k - 1]))
            break
    if acc_cross is None and len(vest) and vest[-1] <= 0.0:
        acc_cross = float(tacc[-1])
    ascent = {"apogee_m": asc.apogee_agl_m, "apogee_asl_m": asc.apogee_asl_m, "apogee_time_s": asc.apogee_time_s, "apogee_x_m": asc.apogee_x_m,
              "apogee_y_m": asc.apogee_y_m, "burnout_time_s": asc.burnout_time_s, "burnout_altitude_m": asc.burnout_altitude_agl_m,
              "burnout_speed_m_s": asc.burnout_speed_m_s, "rail_exit_speed_m_s": asc.rail_exit_speed_m_s, "rail_exit_time_s": asc.rail_exit_time_s,
              "max_speed_m_s": asc.max_speed_m_s, "max_mach": asc.max_mach, "max_q_Pa": float(q_tr[iq]), "max_q_time_s": float(ts[iq]),
              "thrust_weight": tw, "average_thrust_N": avg_thrust, "total_impulse_Ns": impulse, "burn_time_s": t_burn,
              "launch_mass_kg": launch["mass_kg"], "burnout_mass_kg": burnout["mass_kg"], "margin_cal": margin,
              "motor_class": cfg.get("class") or _class_letter(impulse), "designations": link.get("designations") or [],
              "accel_cross_t_s": acc_cross, "accel_v_est_apogee_m_s": float(vest[-1]) if len(vest) else None,
              "trajectory": {"t_s": ts[:: max(1, len(ts) // 300)].tolist(), "z_agl_m": (zs[:: max(1, len(ts) // 300)] - elev).tolist()}}

    # ---------------------------------------------------------------- devices and their triggers
    devs = devices_of(design, cfg_id, rows)
    ej = None
    for st in (next((c for c in (ml or {}).get("configurations") or [] if c.get("id") == cfg_id), {}) or {}).get("stages") or []:
        for m in st.get("mounts") or []:
            d = m.get("ejection_delay")
            if isinstance(d, (int, float)) and not isinstance(d, bool):
                ej = float(d)
                break
        break
    active, opened, pre = [], [], []
    for d in devs:
        ev = d["event"]
        if ev == "never":
            d["status"] = "never"
            continue
        if ev == "lowerstageseparation":
            d["status"] = "unsupported"
            warnings.append(f"{d['name']}: deployment at stage separation is not modelled before T23 (staging); it is left closed")
            continue
        if ev == "ejection":
            if ej is None:
                d["status"] = "no ejection charge"
                warnings.append(f"{d['name']}: deploys at the motor's ejection charge, but the configuration's motor has no ejection "
                                "delay (plugged or not set); it is left closed")
                continue
            d["t_trigger_s"] = asc.burnout_time_s + ej
        elif ev == "launch":
            d["t_trigger_s"] = 0.0
        elif ev == "accelerometer" and acc_cross is not None:
            d["t_trigger_s"] = acc_cross
        tdep = (d["t_trigger_s"] + d["delay_s"]) if d.get("t_trigger_s") is not None else None
        if tdep is not None and tdep < asc.apogee_time_s:
            sp = _interp(tdep, ts, vs)
            z = _interp(tdep, ts, zs)
            rho = prof.at(z)[2]
            d.update(status="deployed", phase="ascent", t_s=tdep, altitude_agl_m=z - elev, speed_m_s=sp, q_Pa=0.5 * rho * sp * sp, rho_kg_m3=rho)
            warnings.append(f"{d['name']} deploys during the ascent, before apogee, at {sp:.0f} m/s (t = {tdep:.2f} s): high opening load; "
                            "the flight after it is not modelled here")
            opened.append(d)
            pre.append(d)
        else:
            active.append(d)
    # ---------------------------------------------------------------- descent from apogee
    hx, hy = asc.apogee_x_m, asc.apogee_y_m
    vh = float(vs[-1]) if len(vs) else 0.0
    rr = math.hypot(hx, hy)
    if rr > 1e-6:
        ux, uy = hx / rr, hy / rr
    else:
        hd = math.radians(rail["heading_deg"])
        ux, uy = math.sin(hd), math.cos(hd)
    start = {"t_s": asc.apogee_time_s, "x_m": hx, "y_m": hy, "z_asl_m": asc.apogee_asl_m, "vx": vh * ux, "vy": vh * uy, "vz": 0.0,
             "v_est": float(vest[-1]) if len(vest) else 0.0}
    m_desc = burnout["mass_kg"]

    def body_cda(mach: float) -> float:
        return float(np.interp(mach, machs, cd_off)) * aref

    levels = [x["height_agl_m"] for x in env["wind"]["levels"]] or [0.0]
    dsc = events.descend(start, m_desc, active, body_cda, prof, elev, levels, opened=opened)
    warnings += dsc["notes"]
    byid = {x["id"]: x for x in dsc["deployments"]}
    for d in active:
        r = byid.get(d["id"])
        if r:
            d.update(status="deployed", phase="descent", t_s=r["t_s"], altitude_agl_m=r["altitude_agl_m"], speed_m_s=r["speed_m_s"],
                     q_Pa=r["q_Pa"], rho_kg_m3=r["rho_kg_m3"])
        else:
            d["status"] = "did not deploy"
    deployed = sorted([d for d in devs if d.get("status") == "deployed"], key=lambda d: d["t_s"])
    kind = "none" if not deployed else ("single" if len(deployed) == 1 else "dual")
    for d in devs:
        d["role"] = None
    if deployed:
        deployed[-1]["role"] = "main"
        if len(deployed) > 1:
            deployed[0]["role"] = "drogue"
            for d in deployed[1:-1]:
                d["role"] = "intermediate"
    main = deployed[-1] if deployed else None
    drogue = deployed[0] if len(deployed) > 1 else None
    land = dsc["landing"]
    main_rate = land["vertical_m_s"] if deployed else None
    drogue_rate = None
    if drogue is not None and main is not None:
        drogue_rate = dsc["rate_before_m_s"].get(main["id"]) if main.get("phase") == "descent" else None
    if not deployed:
        warnings.append("no parachute or streamer opens: the rocket falls ballistically")

    # ---------------------------------------------------------------- opening shock
    opening_rows = []
    for d in deployed:
        v, rho = d["speed_m_s"], d["rho_kg_m3"]
        if d["kind"] == "parachute" and d.get("diameter_m"):
            o = opening.shock(d["cda_m2"], m_desc, v, rho, d["diameter_m"], inp.fill_n, opening.GROWTH_N_SOLID, inp.cx)
        else:
            q = 0.5 * rho * v * v
            o = {"q_Pa": q, "fill_time_s": None, "fill_n": None, "growth_n": None, "cx": 1.0, "ballistic_A": None, "x1": 1.0,
                 "force_N": d["cda_m2"] * q, "decel_g": d["cda_m2"] * q / (m_desc * G0)}
        opening_rows.append({"id": d["id"], "name": d["name"], "kind": d["kind"], "role": d["role"], "diameter_m": d.get("diameter_m"),
                             "speed_m_s": v, "altitude_agl_m": d["altitude_agl_m"], "mass_kg": m_desc, "badge": BADGE, **o})
    open_by_id = {o["id"]: o for o in opening_rows}

    # ---------------------------------------------------------------- joints and parts
    pins_lib = {p["id"]: p for p in shearpins.load_pins()}
    fmin, fmax = shearpins.env_factors()
    bays: dict[str, dict] = {}
    for d in devs:
        pid = d.get("parent_id")
        if pid and pid in rows and d.get("parent_type") in ("body_tube", "inner_tube", "tube_coupler", "nose_cone", "transition"):
            bays.setdefault(pid, {"tube_id": pid, "devices": []})["devices"].append(d)
    comp_by_id = {c["id"]: c for c, _ in _walk(design["rocket"])}
    joints = []
    for pid, b in bays.items():
        tube, row = comp_by_id[pid], rows[pid]
        r_out = float(tube.get("outer_radius_m") or tube.get("aft_radius_m") or 0.0)
        th_ = float(tube.get("thickness_m") or 0.0)
        ji = inp.joints.get(pid) or JointInputs()
        dia = ji.bay_diameter_m or max(2.0 * (r_out - th_), 1e-4)
        length = ji.bay_length_m or float(row["length_m"])
        joints.append({"tube_id": pid, "name": tube.get("name") or "bay", "x_m": float(row["x_front_m"]), "bay_diameter_m": dia,
                       "bay_length_m": length, "devices": [x["id"] for x in b["devices"]], "device_names": [x["name"] for x in b["devices"]],
                       "inputs": ji})
    joints.sort(key=lambda j: j["x_m"])
    cuts = sorted({j["x_m"] for j in joints if j["x_m"] > 0})
    L_total = float(mp["length_m"])
    edges = [0.0] + cuts + [max(L_total, cuts[-1] if cuts else 0.0)]
    parts = [{"x_from_m": edges[i], "x_to_m": edges[i + 1], "mass_kg": 0.0, "names": []} for i in range(len(edges) - 1)]

    def part_of(x: float) -> int:
        return max(0, min(len(parts) - 1, bisect.bisect_right(cuts, x)))

    own_sum = 0.0
    for c in mp["components"]:
        mk = float(c["own_mass_kg"] or 0.0)
        own_sum += mk
        xc = c.get("own_cg_x_m")
        if xc is None or not math.isfinite(float(xc)):
            xc = float(c["x_front_m"]) + 0.5 * float(c["length_m"])
        p = parts[part_of(float(xc))]
        p["mass_kg"] += mk
        if c["type"] in ("nose_cone", "body_tube", "transition") and c.get("name"):
            p["names"].append(c["name"])
    motor_mass = burnout["mass_kg"] - struct["mass_kg"]
    if motor_mass > 0:
        xm = (burnout["mass_kg"] * burnout["cg_m"][0] - sum(float(c["own_mass_kg"] or 0) * float(c["own_cg_x_m"] or 0) for c in mp["components"])) / motor_mass \
            if abs(own_sum - struct["mass_kg"]) < 1e-9 else burnout["cg_m"][0]
        parts[part_of(xm)]["mass_kg"] += motor_mass
    resid = burnout["mass_kg"] - sum(p["mass_kg"] for p in parts)
    if resid:
        parts[part_of(float(struct["cg_m"][0]))]["mass_kg"] += resid               # overrides covering a subtree
    v_land = land["vertical_m_s"]
    for i, p in enumerate(parts):
        p["name"] = " + ".join(p["names"]) or f"part {chr(ord('A') + i)}"
        p["ke_J"] = 0.5 * p["mass_kg"] * v_land * v_land
        p["landing_speed_m_s"] = v_land

    # drag split at burnout (Mach of the aero table's condition gives the split; ADR-014 decision 6)
    a_bo = prof.at(asc.burnout_altitude_agl_m + elev)
    mach_bo = asc.burnout_speed_m_s / a_bo[3] if a_bo[3] > 0 else 0.0
    d_total = 0.5 * a_bo[2] * asc.burnout_speed_m_s ** 2 * float(np.interp(mach_bo, machs, cd_off)) * aref
    trows = (aero_values.get("table") or {}).get("rows") or []
    cd_sum = sum(float(r.get("cd") or 0.0) for r in trows) or 1.0
    m_tot = burnout["mass_kg"]
    a_dec = d_total / m_tot if m_tot > 0 else 0.0
    drogue_open = open_by_id.get(drogue["id"]) if drogue else None
    jout = []
    for j in joints:
        ji: JointInputs = j.pop("inputs")
        xj = j["x_m"]
        m_fwd = sum(p["mass_kg"] for p in parts if p["x_to_m"] <= xj + 1e-12)
        cd_fwd = sum(float(r.get("cd") or 0.0) for r in trows if r.get("id") in rows and
                     rows[r["id"]]["x_front_m"] + 0.5 * rows[r["id"]]["length_m"] < xj)
        d_fwd = d_total * cd_fwd / cd_sum
        f_drag = max(0.0, m_fwd * a_dec - d_fwd)
        f_inertia = 0.0
        if drogue_open and drogue["id"] not in j["devices"] and drogue.get("x_m") is not None:
            m_other = m_fwd if drogue["x_m"] > xj else m_tot - m_fwd
            f_inertia = drogue_open["force_N"] * m_other / m_tot
        hold = max(f_drag, f_inertia)
        area = charge.area(j["bay_diameter_m"])
        vol = area * j["bay_length_m"]
        if ji.charge.bp_g is not None:
            p_target = ji.charge.bp_g / 1000.0 * charge.R_BP * charge.T_BP / vol
        else:
            p_target = ji.charge.pressure_Pa or DEFAULT_PRESSURE_PA
        ch = charge.size(j["bay_diameter_m"], j["bay_length_m"], p_target)
        ch["kind"] = ji.charge.kind
        pin = pins_lib.get(ji.pins.pin_id)
        pin_n = ji.pins.strength_N if ji.pins.strength_N else (pin["single_shear_N"] if pin else None)
        if pin_n:
            sz = shearpins.size_joint(hold, ch["force_N"], pin_n, fmin, fmax, ji.hold_factor, ji.sep_factor, ji.pins.count)
        else:
            sz = {"feasible": False, "count": None, "why": f"unknown pin {ji.pins.pin_id!r}: choose one or enter its strength"}
        sz.update(pin_id=ji.pins.pin_id, pin_label=(pin or {}).get("label", "custom pin"), pin_source=(pin or {}).get("source", "entered"))
        if not sz.get("feasible") and ji.pins.count is not None:
            warnings.append(f"{j['name']}: {ji.pins.count} pins: {sz.get('why')}")       # a count the user chose that fails
        jout.append({**j, "hold_load_N": hold, "drag_separation_N": f_drag, "drogue_inertia_N": f_inertia, "charge": ch, "pins": sz,
                     "label": charge.LABEL})

    # shock cords
    cords = []
    for c, parent in _walk(design["rocket"]):
        if c["type"] != "shock_cord":
            continue
        pid = parent["id"] if parent else None
        dv = next((d for d in deployed if d.get("parent_id") == pid), main)
        v = (dv or {}).get("speed_m_s") or 0.0
        e = 0.5 * m_desc * v * v
        ci = inp.cords.get(c["id"]) or CordInputs()
        row = {"id": c["id"], "name": c.get("name") or "shock cord", "length_m": float(c.get("cord_length_m") or 0.0), "device": (dv or {}).get("name"),
               "speed_m_s": v, "energy_J": e, "breaking_N": ci.breaking_N, "elongation": ci.elongation, "factor": ci.factor, "badge": BADGE}
        if ci.breaking_N and ci.elongation:
            lmin = opening.cord_min_length(e, ci.breaking_N, ci.elongation, ci.factor)
            peak = opening.cord_peak_force(e, ci.breaking_N, ci.elongation, row["length_m"]) if row["length_m"] > 0 else math.inf
            row.update(min_length_m=lmin, peak_force_N=peak, ok=row["length_m"] >= lmin)
            if row["length_m"] < lmin:
                warnings.append(f"{row['name']}: {row['length_m']:.2f} m is shorter than the {lmin:.2f} m that keeps its peak force under "
                                f"its rating / {ci.factor:g}")
        else:
            row.update(min_length_m=None, peak_force_N=None, ok=None, why="enter the cord's breaking strength and elongation (datasheet)")
        cords.append(row)

    # ---------------------------------------------------------------- timeline, drift, measures
    tl = [{"kind": "launch", "t_s": 0.0, "altitude_agl_m": 0.0, "label": "Lift-off"}]
    if math.isfinite(asc.rail_exit_time_s):
        tl.append({"kind": "rail_exit", "t_s": asc.rail_exit_time_s, "altitude_agl_m": None, "label": "Rail exit"})
    tl.append({"kind": "burnout", "t_s": asc.burnout_time_s, "altitude_agl_m": asc.burnout_altitude_agl_m, "label": "Burnout"})
    tl.append({"kind": "apogee", "t_s": asc.apogee_time_s, "altitude_agl_m": asc.apogee_agl_m, "label": "Apogee"})
    for d in deployed:
        tl.append({"kind": d["role"] or "deploy", "t_s": d["t_s"], "altitude_agl_m": d["altitude_agl_m"], "label": d["name"], "id": d["id"]})
    tl.append({"kind": "landing", "t_s": land["t_s"], "altitude_agl_m": 0.0, "label": "Landing"})
    tl.sort(key=lambda e: e["t_s"])
    dist = math.hypot(land["x_m"], land["y_m"])
    bearing = math.degrees(math.atan2(land["x_m"], land["y_m"])) % 360.0 if dist > 0 else 0.0
    measures = {"margin_cal": margin, "rail_exit_m_s": asc.rail_exit_speed_m_s, "thrust_weight": tw, "max_mach": asc.max_mach,
                "max_q_Pa": float(q_tr[iq]), "main_descent_m_s": main_rate, "drogue_descent_m_s": drogue_rate,
                "landing_ke_J": [p["ke_J"] for p in parts], "landing_parts": [p["name"] for p in parts],
                "main_deploy_m_s": main["speed_m_s"] if main else None, "apogee_m": asc.apogee_agl_m, "motor_class": ascent["motor_class"]}
    dtraj = dsc["trajectory"]
    step = max(1, len(dtraj["t_s"]) // 400)
    out = {
        "configuration": {"id": cfg_id, "name": cfg.get("name"), "class": cfg.get("class"), "designations": link.get("designations") or []},
        "ascent": ascent, "devices": devs, "deployment": kind,
        "events": {"devices": [{"id": d["id"], "name": d["name"], "role": d.get("role"), "event": d["event"], "t_s": d.get("t_s"),
                                "altitude_agl_m": d.get("altitude_agl_m"), "speed_m_s": d.get("speed_m_s"), "phase": d.get("phase"),
                                "status": d.get("status")} for d in devs], "timeline": tl},
        "descent": {"drogue_rate_m_s": drogue_rate, "main_rate_m_s": main_rate, "descent_time_s": dsc["descent_time_s"],
                    "trajectory": {k: v[::step] for k, v in dtraj.items()}},
        "drift": {"wind_drift_m": dsc["wind_drift_m"], "carry_m": dsc["carry_m"], "layers": dsc["layers"],
                  "apogee_offset_m": [hx, hy]},
        "landing": {"x_m": land["x_m"], "y_m": land["y_m"], "distance_m": dist, "bearing_deg": bearing, "vertical_m_s": v_land,
                    "speed_m_s": land["speed_m_s"], "t_s": land["t_s"], "parts": parts},
        "descent_mass_kg": m_desc, "opening": opening_rows, "joints": jout, "cords": cords, "measures": measures,
        "environment": {"elevation_m": elev, "rail": rail, "wind_levels": env["wind"]["levels"]},
        "warnings": warnings, "method": METHOD, "badge": BADGE, "charge_label": charge.LABEL,
    }
    return _finite(out)


def solve(inputs: Any, upstream: dict, settings: dict, ctx: Any):
    """STR-04..STR-13 through the pipeline: design, motor configurations, aero and environment from their results."""
    from ..core.modules import ModuleError, SolverOutput
    from ..flight import environment
    dv = upstream.get("design") or {}
    design = dv.get("design")
    if not isinstance(design, dict):
        raise ModuleError("NO_DESIGN_RESULT", "the design result carries no rocket", fix="solve the design again", field="design")
    env = upstream.get("environment") or environment.resolve({})
    inp = inputs if isinstance(inputs, RecoveryInputs) else RecoveryInputs.model_validate(inputs or {})
    v = compute(design, upstream.get("motor_library"), upstream.get("aero"), env, inp)
    return SolverOutput(values=v, warnings=list(v.get("warnings") or []))


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, RecoveryInputs, None, task="T14")
