"""RocketPy 6-DOF adapter (FLT-01; ADR-006, ADR-003). T3 stub: case file in, results out.

Converts a case in our conventions (cases.py, PLAN 9) into RocketPy objects and runs the
flight. RocketPy is imported lazily so the rest of the package works without it.

Conversions (RQ7, recorded in ADR-006; the same in rocketpy==1.14.0):
* Rocket axis: our x from the nose tip, positive aft == RocketPy coordinate_system_orientation
  "nose_to_tail" with the origin at the nose tip. Positions pass through unchanged.
* Motor axis: RocketPy "nozzle_to_combustion_chamber" with nozzle_position 0, so the motor
  origin is its nozzle exit; distances forward of the nozzle are positive. The motor is added
  at our nozzle_m. RocketPy combines the two axes (Rocket.add_motor uses rocket._csys * motor._csys).
* Inertial frame: RocketPy x East, y North, z altitude above sea level (z = elevation on the
  rail at t = 0). We report AGL = z - elevation.
* Launch: inclination from horizontal and heading clockwise from North pass through unchanged.
* Wind: our levels give speed and the direction it blows FROM; RocketPy custom_atmosphere takes
  wind_u (East) and wind_v (North) air-velocity components against height ASL.
* Time: t = 0 at ignition (motor burn_time starts at 0).

The adapter only gives RocketPy local files (ADR-003 rule 5) and never calls its plotting.
`NetworkGuard` blocks and counts any outbound connection attempt while a flight runs.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass
from importlib.metadata import version as _dist_version

import numpy as np

from . import atmosphere as _atm
from . import cases as _cases
from . import fast3dof as _f3

# ------------------------------------------------------------------------------ network guard


class NetworkBlocked(ConnectionError):
    """Raised by NetworkGuard for any connection to a non-loopback address."""


def _loopback(host) -> bool:
    h = str(host[0] if isinstance(host, tuple) else host)
    return h in ("localhost", "::1") or h.startswith("127.") or h.startswith("/")


class NetworkGuard:
    """Context manager: blocks and counts outbound socket connections and DNS lookups (ADR-003).

    Patches socket.socket.connect / connect_ex, socket.create_connection and
    socket.getaddrinfo for non-loopback hosts. Evidence for verify_T3 F10."""

    def __init__(self):
        self.attempts = 0
        self.examples: list[str] = []

    def _hit(self, what):
        self.attempts += 1
        if len(self.examples) < 5:
            self.examples.append(str(what))
        raise NetworkBlocked(f"outbound network access blocked: {what}")

    def __enter__(self):
        self._orig = (socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
                      socket.getaddrinfo)
        guard = self
        oc, ocx, occ, ogai = self._orig

        def connect(sock, addr):
            if not _loopback(addr):
                guard._hit(("connect", addr))
            return oc(sock, addr)

        def connect_ex(sock, addr):
            if not _loopback(addr):
                guard._hit(("connect_ex", addr))
            return ocx(sock, addr)

        def create_connection(addr, *a, **k):
            if not _loopback(addr):
                guard._hit(("create_connection", addr))
            return occ(addr, *a, **k)

        def getaddrinfo(host, *a, **k):
            if host is not None and not _loopback(host):
                guard._hit(("getaddrinfo", host))
            return ogai(host, *a, **k)

        socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
        socket.create_connection, socket.getaddrinfo = create_connection, getaddrinfo
        return self

    def __exit__(self, *exc):
        (socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
         socket.getaddrinfo) = self._orig
        return False


# ------------------------------------------------------------------------------ build and run

def seed_noise(rocket, seed: int) -> None:
    """T32a: every parachute of RocketPy 1.14 draws its pressure noise from a generator of its own, started from nowhere; 1.13 drew from
    NumPy's global one. Each gets the flight's seed and its number, so that a flight with sensor noise repeats."""
    for k, p in enumerate(rocket.parachutes):
        p._set_noise_seed([int(seed), k])


def rocketpy_version() -> str:
    """Installed distribution version; 'unpackaged' for a source checkout without metadata
    (cloud development only; the laptop venv always has metadata, checked by verify_T3 F1)."""
    try:
        return _dist_version("rocketpy")
    except Exception:  # noqa: BLE001 - PackageNotFoundError
        return "unpackaged"


def source_tag() -> str:
    return f"RocketPy {rocketpy_version()}"


@dataclass
class Built:
    environment: object
    motor: object
    rocket: object
    flight_kwargs: dict


def _drag(case, which):
    d = case["rocket"]["drag"][which]
    if "constant" in d:
        return float(d["constant"])
    if "file" in d:
        return _cases.path(case, d["file"])
    return [tuple(p) for p in d["mach_cd"]]


def build_environment(case):
    from rocketpy import Environment
    e = case["environment"]
    kw = dict(latitude=e["latitude_deg"], longitude=e["longitude_deg"], elevation=e["elevation_m"])
    if e.get("date_utc"):
        kw["date"] = tuple(e["date_utc"])
    if e.get("gravity_m_s2") is not None:
        kw["gravity"] = e["gravity_m_s2"]
    if e.get("max_expected_height_m"):
        kw["max_expected_height"] = e["max_expected_height_m"]
    env = Environment(**kw)
    atm = e["atmosphere"]
    if atm["model"] == "standard":
        env.set_atmospheric_model(type="standard_atmosphere")
    elif atm["model"] == "layered":
        lv = sorted(atm["levels"], key=lambda d: d["z_m"])
        z = [e["elevation_m"] + d["z_m"] for d in lv]
        uv = [_atm.wind_uv(d["wind_speed_m_s"], d["wind_from_deg"]) for d in lv]
        env.set_atmospheric_model(type="custom_atmosphere", pressure=None, temperature=None,
                                  wind_u=[(zz, u) for zz, (u, _) in zip(z, uv)],
                                  wind_v=[(zz, v) for zz, (_, v) in zip(z, uv)])
    elif atm["model"] == "custom_uv":                    # T23 (V-FLT-30): wind components against height above sea level, as published
        env.set_atmospheric_model(type="custom_atmosphere", pressure=None, temperature=None, wind_u=[tuple(p) for p in atm["wind_u_asl_m"]],
                                  wind_v=[tuple(p) for p in atm["wind_v_asl_m"]])
    elif atm["model"] == "reanalysis":
        env.set_atmospheric_model(type="Reanalysis", file=_cases.path(case, atm["file"]),
                                  dictionary=atm.get("dictionary", "ECMWF"))
    if e.get("max_expected_height_m"):
        env.max_expected_height = e["max_expected_height_m"]
    return env


def build_motor(case):
    m = case["motor"]
    th = m["thrust"]
    src = float(th["constant_N"]) if "constant_N" in th else _cases.path(case, th["file"])
    common = dict(thrust_source=src, burn_time=m["burn_time_s"], dry_mass=m["dry_mass_kg"],
                  dry_inertia=tuple(m["dry_inertia_kg_m2"]), nozzle_radius=m["nozzle_radius_m"],
                  nozzle_position=0, interpolation_method=m.get("interpolation", "linear"),
                  coordinate_system_orientation="nozzle_to_combustion_chamber")
    if m["kind"] == "solid":
        from rocketpy import SolidMotor
        g = m["grains"]
        return SolidMotor(center_of_dry_mass_position=m["dry_cg_fwd_of_nozzle_m"],
                          grains_center_of_mass_position=g["cg_fwd_of_nozzle_m"],
                          grain_number=g["number"], grain_separation=g["separation_m"],
                          grain_density=g["density_kg_m3"], grain_outer_radius=g["outer_radius_m"],
                          grain_initial_inner_radius=g["initial_inner_radius_m"],
                          grain_initial_height=g["initial_height_m"],
                          throat_radius=m["throat_radius_m"], **common)
    from rocketpy import GenericMotor
    return GenericMotor(chamber_radius=m["chamber_radius_m"], chamber_height=m["chamber_height_m"],
                        chamber_position=m["chamber_cg_fwd_of_nozzle_m"],
                        propellant_initial_mass=m["propellant_mass_kg"],
                        center_of_dry_mass_position=m["dry_cg_fwd_of_nozzle_m"], **common)


def build_rocket(case, motor):
    from rocketpy import Rocket
    r = case["rocket"]
    rocket = Rocket(radius=r["radius_m"], mass=r["mass_kg"], inertia=tuple(r["inertia_kg_m2"]),
                    power_off_drag=_drag(case, "power_off"), power_on_drag=_drag(case, "power_on"),
                    center_of_mass_without_motor=r["cg_m"], coordinate_system_orientation="nose_to_tail")
    rb = r.get("rail_buttons")
    if rb:
        rocket.set_rail_buttons(rb["upper_m"], rb["lower_m"], rb.get("angle_deg", 45))
    rocket.add_motor(motor, position=case["motor"]["nozzle_m"])
    if r.get("nose"):
        rocket.add_nose(length=r["nose"]["length_m"], kind=r["nose"]["kind"], position=0.0)
    for f in r.get("fins", []):
        kw = dict(span=f["span_m"], root_chord=f["root_chord_m"], tip_chord=f["tip_chord_m"],
                  position=f["le_root_m"])
        if f.get("sweep_deg") is not None:
            kw["sweep_angle"] = f["sweep_deg"]
        if f.get("body_radius_m") is not None:
            kw["radius"] = f["body_radius_m"]
        if f.get("cant_deg"):
            kw["cant_angle"] = f["cant_deg"]
        if f.get("airfoil"):
            kw["airfoil"] = (_cases.path(case, f["airfoil"]["file"]), f["airfoil"]["unit"])
        rocket.add_trapezoidal_fins(f["n"], **kw)
    for t in r.get("tails", []):
        rocket.add_tail(top_radius=t["top_radius_m"], bottom_radius=t["bottom_radius_m"],
                        length=t["length_m"], position=t["top_m"])
    for p in r.get("parachutes", []):
        rocket.add_parachute(p["name"], cd_s=p["cd_s_m2"], trigger=p["trigger"],
                             sampling_rate=p.get("sampling_rate_hz", 100), lag=p.get("lag_s", 0.0),
                             noise=tuple(p.get("noise", (0, 0, 0))))
    seed_noise(rocket, 42)
    return rocket


def _example_brakes(case, rocket) -> None:
    """T23 (V-FLT-30): the air brakes of RocketPy's published example with its own control law: closed until burnout and below a height; then
    the deployment grows by gain_vz x vz + gain_prev_vz2 x (the vertical speed one step before)^2, no faster than max_rate_per_s."""
    ab = case["rocket"]["air_brakes"]
    c = ab["controller"]
    if c["kind"] != "rocketpy_example":
        raise _cases.CaseError(f"{case['id']}: unknown air-brake controller {c['kind']!r}")
    burnout, elev = float(case["motor"]["burn_time_s"]), float(case["environment"]["elevation_m"])

    def law(time, rate, state, history, observed, brakes):
        z, vz = state[2], state[5]
        if time < burnout:
            return None
        if z - elev < c["deploy_above_agl_m"]:
            brakes.deployment_level = 0
        else:
            before = brakes.deployment_level
            new = before + c["gain_vz"] * vz + c["gain_prev_vz2"] * history[-1][6] ** 2
            step = c["max_rate_per_s"] / rate
            brakes.deployment_level = min(max(new, before - step), before + step)
        return (time, brakes.deployment_level)
    rocket.add_air_brakes(drag_coefficient_curve=_cases.path(case, ab["cd_file"]), controller_function=law, sampling_rate=ab["sampling_rate_hz"],
                          reference_area=None, clamp=ab["clamp"], initial_observed_variables=[0, 0], override_rocket_drag=ab["override_rocket_drag"],
                          name="Air Brakes")


def build(case) -> Built:
    env = build_environment(case)
    motor = build_motor(case)
    rocket = build_rocket(case, motor)
    if case["rocket"].get("air_brakes"):
        _example_brakes(case, rocket)
    la = case["launch"]
    return Built(env, motor, rocket, dict(rail_length=la["rail_length_m"], inclination=la["inclination_deg"],
                                          heading=la["heading_deg"]))


def results(flight, built: Built) -> dict:
    """Numbers we compare (SI): from RocketPy's own Flight attributes."""
    elev = built.environment.elevation
    t_ap = float(flight.apogee_time)
    return {
        "apogee_asl_m": float(flight.apogee),
        "apogee_agl_m": float(flight.apogee - elev),
        "apogee_time_s": t_ap,
        "apogee_x_m": float(flight.apogee_x),
        "apogee_y_m": float(flight.apogee_y),
        "max_speed_m_s": float(flight.max_speed),
        "max_mach": float(flight.max_mach_number),
        "rail_exit_time_s": float(flight.out_of_rail_time),
        "rail_exit_speed_m_s": float(flight.out_of_rail_velocity),
        "burnout_time_s": float(built.motor.burn_out_time),
        "burn_start_time_s": float(built.motor.burn_start_time),
        "thrust_at_10ms_N": float(built.motor.thrust(0.01)),
        "static_margin_t0_cal": float(built.rocket.static_margin(0.0)),
        "total_impulse_Ns": float(built.motor.total_impulse),
        "propellant_mass_kg": float(built.motor.propellant_initial_mass),
        "source_tag": source_tag(),
    }


def run(case, terminate_on_apogee: bool = False, **flight_kw) -> dict:
    """FLT-01: build and fly a case with RocketPy (LSODA, rtol 1e-6, max 600 s: RocketPy defaults,
    PLAN 8.7). Returns `results`."""
    from rocketpy import Flight
    built = build(case)
    kw = dict(built.flight_kwargs, terminate_on_apogee=terminate_on_apogee)
    kw.update(flight_kw)
    flight = Flight(rocket=built.rocket, environment=built.environment, **kw)
    return results(flight, built)


# ------------------------------------------------------------------------------ 3-DOF inputs

def sampled_atmosphere(env, z_min: float, z_max: float, dz: float = 5.0) -> _atm.LayeredAtmosphere:
    """A RocketPy Environment's processed profile as our LayeredAtmosphere (ASL altitude)."""
    z = np.arange(z_min, z_max + dz, dz)
    col = lambda f: np.array([float(f(zz)) for zz in z])  # noqa: E731
    return _atm.LayeredAtmosphere(z, col(env.temperature), col(env.pressure), col(env.density),
                                  col(env.speed_of_sound), col(env.wind_velocity_x), col(env.wind_velocity_y))


NOSE_KINDS = {"tangent": ("ogive", 1.0), "von karman": ("haack", 0.0), "vonkarman": ("haack", 0.0),
              "lvhaack": ("haack", 1.0 / 3.0), "conical": ("conical", 0.0), "elliptical": ("ellipsoid", 0.0),
              "parabolic": ("parabolic", 1.0)}


def case_design(case) -> dict:
    """The case's rocket as a rocketstudio.design tree, for rocketstudio.aero (T12): nose, body tube, tails
    (transitions at their positions) and trapezoidal fins, as the case gives them to RocketPy (a fin without
    a sweep has a straight trailing edge, RocketPy's default)."""
    from ..design.model import component
    r = case["rocket"]
    R = float(r["radius_m"])
    ends = [f["le_root_m"] + f["root_chord_m"] for f in r.get("fins", [])]
    ends += [t["top_m"] + t["length_m"] for t in r.get("tails", []) or []]
    ends.append(float(case["motor"]["nozzle_m"]))
    L_end = max(ends)
    nose = r.get("nose") or {"length_m": 0.0, "kind": "conical"}
    shape, k = NOSE_KINDS.get(str(nose["kind"]).lower(), ("ogive", 1.0))
    parts = [component("nose_cone", "nose", length_m=float(nose["length_m"]), shape=shape, shape_param=k, aft_radius_m=R)]
    x, rad = float(nose["length_m"]), R
    segs = []
    for t in sorted(r.get("tails", []) or [], key=lambda t: t["top_m"]):
        segs.append(("tube", x, t["top_m"], rad))
        segs.append(("tail", t["top_m"], t["top_m"] + t["length_m"], (t["top_radius_m"], t["bottom_radius_m"])))
        x, rad = t["top_m"] + t["length_m"], t["bottom_radius_m"]
    if x < L_end - 1e-9:
        segs.append(("tube", x, L_end, rad))
    fins = list(r.get("fins", []))
    for kind, a, b, rr in segs:
        if b - a <= 1e-12:
            continue
        if kind == "tail":
            parts.append(component("transition", "tail", length_m=b - a, shape="conical", fore_radius_m=rr[0], aft_radius_m=rr[1]))
            continue
        kids = []
        for f in fins:
            if a - 1e-9 <= f["le_root_m"] < b - 1e-9:
                sweep = (f["span_m"] * np.tan(np.radians(f["sweep_deg"])) if f.get("sweep_deg") is not None
                         else f["root_chord_m"] - f["tip_chord_m"])
                kids.append(component("trapezoid_fins", "fins", fin_count=f["n"], root_chord_m=f["root_chord_m"],
                                      tip_chord_m=f["tip_chord_m"], sweep_m=float(sweep), span_m=f["span_m"], thickness_m=0.0,
                                      position={"method": "top", "offset": f["le_root_m"] - a}))
        parts.append(component("body_tube", "body", length_m=b - a, outer_radius_m=rr, children=kids))
    st = component("stage", "stage", children=parts)
    return {"schema": 1, "rocket": component("rocket", case.get("name", "case"), children=[st]), "configurations": []}


def pitch_terms(case, t_burn: np.ndarray, thrust: np.ndarray, mach: float = 0.0) -> dict:
    """T12: the 3-DOF pitch term's inputs from a case: lifting surfaces (rocketstudio.aero, extended Barrowman at
    `mach`), CG and pitch inertia against time from the case's masses (rocket without motor, motor dry, propellant
    burning in place by delivered impulse: grains or chamber as a solid cylinder), and our static margin at t = 0."""
    from ..aero import barrowman as _bm
    from ..aero import geometry as _geo
    r, m = case["rocket"], case["motor"]
    model = _geo.build(case_design(case))
    a = _bm.analyze(model, mach, 0.0)
    surfaces = [(row["cp_x"], row["cna"]) for row in a["rows"] if abs(row["cna"]) > 1e-12]
    noz = float(m["nozzle_m"])
    m_r, x_r, i_r = float(r["mass_kg"]), float(r["cg_m"]), float(r["inertia_kg_m2"][0])
    m_d, x_d, i_d = float(m["dry_mass_kg"]), noz - float(m["dry_cg_fwd_of_nozzle_m"]), float(m["dry_inertia_kg_m2"][0])
    m_p0 = _cases.propellant_mass(case)
    if m["kind"] == "solid":
        g = m["grains"]
        x_p = noz - float(g["cg_fwd_of_nozzle_m"])
        rad, hgt = float(g["outer_radius_m"]), g["number"] * g["initial_height_m"] + (g["number"] - 1) * g["separation_m"]
    else:
        x_p = noz - float(m["chamber_cg_fwd_of_nozzle_m"])
        rad, hgt = float(m["chamber_radius_m"]), float(m["chamber_height_m"])
    imp = np.concatenate([[0.0], np.cumsum(0.5 * (thrust[1:] + thrust[:-1]) * np.diff(t_burn))])
    frac = imp / imp[-1] if imp[-1] > 0 else np.zeros_like(imp)
    ts, cg, ip = [], [], []
    for t, fb in zip(t_burn, frac):
        mp_ = m_p0 * (1.0 - fb)
        mt = m_r + m_d + mp_
        xc = (m_r * x_r + m_d * x_d + mp_ * x_p) / mt
        i_p = mp_ * (3 * rad * rad + hgt * hgt) / 12.0
        I = i_r + m_r * (x_r - xc) ** 2 + i_d + m_d * (x_d - xc) ** 2 + i_p + mp_ * (x_p - xc) ** 2
        ts.append(float(t))
        cg.append(float(xc))
        ip.append(float(I))
    return {"surfaces": surfaces, "cg_time_s": ts, "cg_x_m": cg, "inertia_time_s": ts, "inertia_kg_m2": ip,
            "cna": a["cna"], "cp_x_m": a["cp_x_m"], "ref_length_m": model.ref_length,
            "margin_t0_cal": (a["cp_x_m"] - cg[0]) / model.ref_length,
            # T15 (ADR-015 decision 14): the variable-mass terms' geometry, as RocketPy takes it
            "dry_cg_x_m": (m_r * x_r + m_d * x_d) / (m_r + m_d), "nozzle_x_m": noz, "nozzle_radius_m": float(m["nozzle_radius_m"])}


def fast3dof_input(case, env=None, z_top_agl: float = 20000.0, attitude: str = "velocity") -> _f3.Fast3DofInput:
    """Our 3-DOF input from the same case. Thrust, drag, masses and rail come from the case
    through our own readers. Atmosphere: ISA or our layered wind; for reanalysis cases (which
    our module cannot read yet) and for site gravity, `env` (a RocketPy Environment) is sampled,
    so a comparison isolates the flight model rather than the weather input."""
    e = case["environment"]
    t, F = _cases.read_thrust(case)
    m_off, cd_off = _cases.read_drag(case, "power_off")
    m_on, cd_on = _cases.read_drag(case, "power_on")
    grid = np.unique(np.concatenate([m_off, m_on]))
    elev = float(e["elevation_m"])
    model = e["atmosphere"]["model"]
    if model == "standard":
        atm = _atm.ISA()
    elif model == "layered":
        atm = _atm.LayeredAtmosphere.from_wind_levels(e["atmosphere"]["levels"], elevation_m=elev)
    else:
        if env is None:
            raise _cases.CaseError(f"{case['id']}: reanalysis atmosphere needs a RocketPy Environment to sample")
        atm = sampled_atmosphere(env, elev - 100.0, elev + z_top_agl)
    if e.get("gravity_m_s2") is not None:
        g = float(e["gravity_m_s2"])
    elif env is not None:
        zg = np.linspace(elev - 100.0, elev + z_top_agl, 401)
        g = (zg, np.array([float(env.gravity(z)) for z in zg]))
    else:
        g = _atm.G0
    m = case["motor"]
    r = case["rocket"]
    extra = {"attitude": attitude}
    if attitude == "pitch":
        pt = pitch_terms(case, t, F)
        extra.update(pitch_surfaces=pt["surfaces"], cg_time_s=pt["cg_time_s"], cg_x_m=pt["cg_x_m"],
                     pitch_inertia_time_s=pt["inertia_time_s"], pitch_inertia_kg_m2=pt["inertia_kg_m2"],
                     pitch_dry_cg_x_m=pt["dry_cg_x_m"], pitch_nozzle_x_m=pt["nozzle_x_m"],
                     pitch_nozzle_radius_m=pt["nozzle_radius_m"])
    return _f3.Fast3DofInput(
        **extra,
        dry_mass_kg=r["mass_kg"] + m["dry_mass_kg"], propellant_mass_kg=_cases.propellant_mass(case),
        thrust_time_s=t.tolist(), thrust_N=F.tolist(), reference_area_m2=np.pi * r["radius_m"] ** 2,
        cd_mach=grid.tolist(), cd_power_off=np.interp(grid, m_off, cd_off).tolist(),
        cd_power_on=np.interp(grid, m_on, cd_on).tolist(),
        rail_length_m=_cases.effective_rail_length(case), inclination_deg=case["launch"]["inclination_deg"],
        heading_deg=case["launch"]["heading_deg"], elevation_m=elev, gravity_m_s2=g, atmosphere=atm)
