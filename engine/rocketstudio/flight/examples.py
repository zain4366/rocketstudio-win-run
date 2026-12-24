"""T2 packaging example: one RocketPy 6-DOF flight with SciPy and netCDF4 loaded (ADR-007).

"Calisto example": the rocket geometry, masses and inertias of RocketPy's getting-started rocket
Calisto (RocketPy documentation, "First Simulation", MIT licence), flown with
  * a generic M-class thrust curve written for this project (6.40 kN s over 3.9 s), because the
    getting-started motor file Cesaroni_M1670.eng is a third-party ThrustCurve curve that PLAN C4
    forbids bundling, and RocketPy's data files are not in its wheel anyway;
  * our own rough drag table (ESTIMATE), not RocketPy's Calisto drag files;
  * no parachutes, terminated at apogee (the example reports apogee and maximum speed only);
  * the US Standard Atmosphere 1976, never a weather download (ADR-003 rule 5).
So the numbers are a packaging smoke test, not a validated flight: label ESTIMATE. The validated
RocketPy cases (Bella Lui and others) are T3's job.
"""

from __future__ import annotations

import time
from typing import Any

# t [s], thrust [N]: generic progressive-regressive M-class curve (ours, not a real motor)
GENERIC_M_CURVE = [(0.0, 0.0), (0.04, 2000.0), (0.2, 2050.0), (1.0, 1950.0), (2.0, 1800.0),
                   (3.0, 1550.0), (3.5, 1100.0), (3.8, 300.0), (3.9, 0.0)]
# Mach, Cd: rough subsonic-transonic-supersonic shape for a 4-fin minimum-diameter rocket (ours)
DRAG_POWER_OFF = [(0.0, 0.45), (0.3, 0.43), (0.6, 0.42), (0.8, 0.44), (0.9, 0.48), (1.0, 0.60),
                  (1.1, 0.62), (1.2, 0.60), (1.5, 0.55), (2.0, 0.48)]
DRAG_POWER_ON = [(m, cd - 0.05) for m, cd in DRAG_POWER_OFF]
SITE = {"latitude": 39.3897, "longitude": -8.288964, "elevation": 113.0}  # Calisto's example site
RAIL = {"rail_length": 5.2, "inclination": 85.0, "heading": 0.0}


def _version(mod) -> str | None:
    v = getattr(mod, "__version__", None)
    if v:
        return str(v)
    try:
        from importlib.metadata import version
        return version(mod.__name__)
    except Exception:  # noqa: BLE001
        return None


def versions() -> dict[str, Any]:
    import matplotlib
    import netCDF4
    import numpy
    import scipy
    import scipy.integrate  # noqa: F401  (RocketPy integrates with solve_ivp)
    import rocketpy
    return {"rocketpy": _version(rocketpy), "numpy": numpy.__version__, "scipy": scipy.__version__,
            "netCDF4": netCDF4.__version__, "matplotlib": matplotlib.__version__,
            "matplotlib_backend": matplotlib.get_backend()}


def netcdf_selftest() -> dict[str, Any]:
    """Write and read an in-memory netCDF file, so the netCDF/HDF5 DLLs are proven to load."""
    import netCDF4
    import numpy as np
    with netCDF4.Dataset("rs_selftest.nc", "w", diskless=True, persist=False) as ds:
        ds.createDimension("t", 3)
        v = ds.createVariable("x", "f8", ("t",))
        v[:] = np.arange(3.0)
        total = float(np.asarray(v[:]).sum())
    return {"ok": total == 3.0, "netcdf": getattr(netCDF4, "__netcdf4libversion__", None),
            "hdf5": getattr(netCDF4, "__hdf5libversion__", None)}


def calisto_example() -> dict[str, Any]:
    """Fly the example; SI results. Apogee is above ground level (RocketPy reports it above sea level)."""
    from rocketpy import Environment, Flight, Rocket, SolidMotor

    t0 = time.perf_counter()
    env = Environment(**SITE)
    env.set_atmospheric_model(type="standard_atmosphere")
    motor = SolidMotor(
        thrust_source=[list(p) for p in GENERIC_M_CURVE],
        dry_mass=1.815, dry_inertia=(0.125, 0.125, 0.002),
        nozzle_radius=0.033, grain_number=5, grain_density=1815.0,
        grain_outer_radius=0.033, grain_initial_inner_radius=0.015, grain_initial_height=0.12,
        grain_separation=0.005, grains_center_of_mass_position=0.397,
        center_of_dry_mass_position=0.317, nozzle_position=0.0, burn_time=3.9,
        throat_radius=0.011, coordinate_system_orientation="nozzle_to_combustion_chamber",
    )
    rocket = Rocket(
        radius=0.0635, mass=14.426, inertia=(6.321, 6.321, 0.034),
        power_off_drag=[list(p) for p in DRAG_POWER_OFF],
        power_on_drag=[list(p) for p in DRAG_POWER_ON],
        center_of_mass_without_motor=0.0, coordinate_system_orientation="tail_to_nose",
    )
    rocket.set_rail_buttons(upper_button_position=0.0818, lower_button_position=-0.6182,
                            angular_position=45)
    rocket.add_motor(motor, position=-1.255)
    rocket.add_nose(length=0.55829, kind="von karman", position=1.278)
    rocket.add_trapezoidal_fins(n=4, root_chord=0.120, tip_chord=0.060, span=0.110,
                                position=-1.04956, cant_angle=0.5)
    rocket.add_tail(top_radius=0.0635, bottom_radius=0.0435, length=0.060, position=-1.194656)
    t_build = time.perf_counter() - t0
    flight = Flight(rocket=rocket, environment=env, terminate_on_apogee=True, max_time=600, **RAIL)
    t_fly = time.perf_counter() - t0 - t_build

    def f(name):
        try:
            return float(getattr(flight, name))
        except Exception:  # noqa: BLE001 - attribute names differ between RocketPy versions
            return None

    apogee_asl = f("apogee")
    return {
        "apogee_m": None if apogee_asl is None else apogee_asl - env.elevation,
        "apogee_asl_m": apogee_asl,
        "apogee_time_s": f("apogee_time"),
        "max_speed_m_s": f("max_speed"),
        "max_mach": f("max_mach_number"),
        "out_of_rail_velocity_m_s": f("out_of_rail_velocity"),
        "total_impulse_Ns": float(motor.total_impulse),
        "build_s": t_build, "flight_s": t_fly,
        "label": "ESTIMATE: Calisto geometry, generic motor and drag table (packaging test)",
        "versions": versions(),
    }
