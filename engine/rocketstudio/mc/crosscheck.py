"""verify_T16 R1 (T16, development and measurement only; never used by the app): the same dispersion flown by RocketPy
1.13.0's own MonteCarlo, to compare its statistics with ours.

Same inputs: RocketPy's MonteCarlo flies the very objects our adapter builds for the project's nominal flight (T15's
project_adapter.build: the GenericMotor, the Rocket with its surfaces, rail buttons and parachutes, the Environment), wrapped in
RocketPy's stochastic classes with the dispersions ours draws (XC_PARAMETERS): structure mass and CG, total impulse (our thrust
scale), rail inclination and heading, each parachute's CdS and lag. Equivalences (ADR-016 decision 8):
  structure mass, CG        StochasticRocket(mass=sd, center_of_mass_without_motor=sd): the rocket without motors, as ours
  thrust scale k ~ N(1, s)  StochasticGenericMotor(total_impulse=(I0, s I0)): RocketPy reshapes the curve to that impulse,
                            thrust times I/I0, the burn time and the propellant kept, as ours
  inclination, heading      StochasticFlight(inclination=sd, heading=sd)
  CdS, lag                  StochasticParachute(cd_s=s CdS0, lag=sd) per device, as ours (each device its own draw)
Three things RocketPy 1.13.0's stochastic classes need, found while building this (none changes a flight):
  * rail buttons: their position must be given as a one-item list (a number is read as a standard deviation, none crashes)
  * every stochastic object is seeded on its own (StochasticRocket._set_stochastic gives all its parts one seed, so their
    first draws would be identical: perfectly correlated inputs)
  * StochasticParachute rebuilds a parachute from its CdS alone (radius and Cd dropped): with no dispersion the landing point
    moves by about 0.2 m on the Calisto (measured; reported in zero_dispersion)
RocketPy's plotting is never called (PLAN C7: its Monte Carlo plots download map backgrounds): every method of its plots class
is counted while this runs (plots_called must stay 0), all inside a NetworkGuard.
"""

from __future__ import annotations

import json
import math
import tempfile
import time
from pathlib import Path

XC_PARAMETERS = ("structure_mass", "structure_cg", "thrust_scale", "rail_inclination", "rail_heading", "chute_cd", "chute_delay")
XC_QUANTITIES = ("apogee_agl_m", "landing_x_m", "landing_y_m", "rail_exit_speed_m_s", "max_mach")
# the dispersion of the comparison (the RocketPy documentation's Calisto example uses mass 0.5 kg, impulse ~1 %, inclination
# 1 deg, heading 2 deg, lag 0.1-0.2 s)
SETTINGS = {"structure_mass": {"sd": 0.5}, "structure_cg": {"sd": 0.01}, "thrust_scale": {"sd": 0.01},
            "rail_inclination": {"sd": 1.0}, "rail_heading": {"sd": 2.0}, "chute_cd": {"sd": 0.05}, "chute_delay": {"sd": 0.1}}


def mc_parameters() -> dict:
    """Our McInputs.parameters for the comparison: the XC parameters on (normal, SETTINGS' sd), everything else off."""
    from .params import IDS
    return {pid: ({"on": True, "dist": "normal", **SETTINGS[pid]} if pid in SETTINGS else {"on": False}) for pid in IDS}


class PlotCounter:
    """Counts (and blocks) every call of RocketPy's Monte Carlo plots while active."""

    def __enter__(self):
        from rocketpy.plots import monte_carlo_plots as mp
        self.cls, self.n, self.saved = mp._MonteCarloPlots, 0, {}
        for name in dir(self.cls):
            if name.startswith("_"):
                continue
            fn = getattr(self.cls, name)
            if callable(fn):
                self.saved[name] = fn

                def blocked(*a, _name=name, **k):
                    self.n += 1
                    raise RuntimeError(f"RocketPy Monte Carlo plotting ({_name}) is never called (PLAN C7)")
                setattr(self.cls, name, blocked)
        return self

    def __exit__(self, *exc):
        for name, fn in self.saved.items():
            setattr(self.cls, name, fn)
        return False


def rocketpy_mc(case: dict, n: int, seed: int = 1616, folder: str | None = None) -> dict:
    """RocketPy's MonteCarlo on the case's nominal objects with SETTINGS' dispersions; n runs, serial, seeded."""
    import numpy as np
    from rocketpy import Flight, MonteCarlo
    from rocketpy.rocket.aero_surface import NoseCone, Tail, TrapezoidalFins
    from rocketpy.stochastic import (StochasticEnvironment, StochasticFlight, StochasticGenericMotor, StochasticNoseCone,
                                     StochasticParachute, StochasticRailButtons, StochasticRocket, StochasticTail,
                                     StochasticTrapezoidalFins)
    from ..flight import module as fm
    from ..flight import project_adapter as pa
    from ..flight.rocketpy_adapter import NetworkGuard
    inp = fm.FlightInputs.model_validate(case["flight_inputs"])
    with NetworkGuard() as guard, PlotCounter() as plots:
        built = pa.build(case["design"], case["ml"], case["aero"], case["env"], inp)
        elev = float(built.environment.elevation)
        nominal = Flight(rocket=built.rocket, environment=built.environment, **built.flight_kwargs)
        r = built.rocket
        sr = StochasticRocket(rocket=r, mass=SETTINGS["structure_mass"]["sd"], center_of_mass_without_motor=SETTINGS["structure_cg"]["sd"])
        i0 = float(built.motor.total_impulse)
        smot = StochasticGenericMotor(generic_motor=built.motor, total_impulse=(i0, SETTINGS["thrust_scale"]["sd"] * i0))
        sr.add_motor(smot)
        parts = [smot]
        for c in r.aerodynamic_surfaces:
            o = c.component
            if isinstance(o, NoseCone):
                s = StochasticNoseCone(nosecone=o)
                sr.add_nose(s)
            elif isinstance(o, TrapezoidalFins):
                s = StochasticTrapezoidalFins(trapezoidal_fins=o)
                sr.add_trapezoidal_fins(s)
            elif isinstance(o, Tail):
                s = StochasticTail(tail=o)
                sr.add_tail(s)
            else:
                raise RuntimeError(f"surface {type(o).__name__} has no RocketPy stochastic class: use another rocket")
            parts.append(s)
        for c in r.rail_buttons:
            s = StochasticRailButtons(rail_buttons=c.component)
            sr.set_rail_buttons(s, lower_button_position=[float(c.position.z)])
            parts.append(s)
        for pc in r.parachutes:
            s = StochasticParachute(parachute=pc, cd_s=SETTINGS["chute_cd"]["sd"] * float(pc.cd_s), lag=SETTINGS["chute_delay"]["sd"])
            sr.add_parachute(s)
            parts.append(s)
        senv = StochasticEnvironment(environment=built.environment)
        sfl = StochasticFlight(flight=nominal, inclination=SETTINGS["rail_inclination"]["sd"], heading=SETTINGS["rail_heading"]["sd"])
        # each stochastic object seeded on its own (see the module text)
        senv._set_stochastic(seed)
        sr._set_stochastic(seed + 1)
        for k, s in enumerate(parts):
            s._set_stochastic(seed + 10 + k)
        sfl._set_stochastic(seed + 2)
        folder = folder or tempfile.mkdtemp(prefix="rs_xc_")
        Path(folder).mkdir(parents=True, exist_ok=True)
        fn = Path(folder) / "rocketpy_mc"
        mc = MonteCarlo(filename=str(fn), environment=senv, rocket=sr, flight=sfl,
                        export_list=["apogee", "x_impact", "y_impact", "out_of_rail_velocity", "max_mach_number", "t_final"])
        t0 = time.perf_counter()
        failed = 0
        import contextlib
        with open(Path(folder) / "rocketpy_mc_console.txt", "w", encoding="utf-8") as con, contextlib.redirect_stdout(con):
            try:
                # its progress line goes to the console file; include_function_data=False keeps RocketPy's inputs log to the
                # drawn numbers (with its default every run's Function arrays are written: about 20 MB per run, measured)
                mc.simulate(number_of_simulations=int(n), append=False, include_function_data=False)
            except Exception:  # noqa: BLE001 - counted: R1 needs no failed run
                failed += 1
        wall = time.perf_counter() - t0
        rows = [json.loads(x) for x in fn.with_suffix(".outputs.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
        errs = [x for x in fn.with_suffix(".errors.txt").read_text(encoding="utf-8").splitlines() if x.strip()] \
            if fn.with_suffix(".errors.txt").is_file() else []
        failed += len(errs)
    vals = {"apogee_agl_m": [float(x["apogee"]) - elev for x in rows], "landing_x_m": [float(x["x_impact"]) for x in rows],
            "landing_y_m": [float(x["y_impact"]) for x in rows], "rail_exit_speed_m_s": [float(x["out_of_rail_velocity"]) for x in rows],
            "max_mach": [float(x["max_mach_number"]) for x in rows]}
    return {"n": len(rows), "failed": failed, "values": vals, "wall_s": wall, "plots_called": plots.n, "network_attempts": guard.attempts,
            "nominal": {"apogee_agl_m": float(nominal.apogee) - elev, "landing_x_m": float(nominal.x_impact),
                        "landing_y_m": float(nominal.y_impact)}, "seed": seed, "folder": str(folder),
            "values_finite": all(math.isfinite(v) for a in vals.values() for v in a), "numpy": np.__version__}


def zero_dispersion(case: dict) -> dict:
    """RocketPy's stochastic rebuild with no dispersion against our nominal flight (the same built objects)."""
    from rocketpy import Flight
    from rocketpy.rocket.aero_surface import NoseCone, Tail, TrapezoidalFins
    from rocketpy.stochastic import (StochasticGenericMotor, StochasticNoseCone, StochasticParachute, StochasticRailButtons,
                                     StochasticRocket, StochasticTail, StochasticTrapezoidalFins)
    from ..flight import module as fm
    from ..flight import project_adapter as pa
    from ..flight.rocketpy_adapter import NetworkGuard
    inp = fm.FlightInputs.model_validate(case["flight_inputs"])
    with NetworkGuard():
        built = pa.build(case["design"], case["ml"], case["aero"], case["env"], inp)
        f0 = Flight(rocket=built.rocket, environment=built.environment, **built.flight_kwargs)
        r = built.rocket
        sr = StochasticRocket(rocket=r)
        sr.add_motor(StochasticGenericMotor(generic_motor=built.motor))
        for c in r.aerodynamic_surfaces:
            o = c.component
            if isinstance(o, NoseCone):
                sr.add_nose(StochasticNoseCone(nosecone=o))
            elif isinstance(o, TrapezoidalFins):
                sr.add_trapezoidal_fins(StochasticTrapezoidalFins(trapezoidal_fins=o))
            elif isinstance(o, Tail):
                sr.add_tail(StochasticTail(tail=o))
        for c in r.rail_buttons:
            sr.set_rail_buttons(StochasticRailButtons(rail_buttons=c.component), lower_button_position=[float(c.position.z)])
        for pc in r.parachutes:
            sr.add_parachute(StochasticParachute(parachute=pc))
        f1 = Flight(rocket=sr.create_object(), environment=built.environment, **built.flight_kwargs)
    e = float(built.environment.elevation)
    return {"apogee_ours_m": float(f0.apogee) - e, "apogee_rocketpy_m": float(f1.apogee) - e,
            "apogee_rel": abs(float(f1.apogee) - float(f0.apogee)) / (float(f0.apogee) - e),
            "landing_apart_m": math.hypot(float(f1.x_impact) - float(f0.x_impact), float(f1.y_impact) - float(f0.y_impact)),
            "rail_exit_ours_m_s": float(f0.out_of_rail_velocity), "rail_exit_rocketpy_m_s": float(f1.out_of_rail_velocity)}


def compare(ours: dict, theirs: dict) -> dict:
    """Means, sds and counts of each XC quantity on both sides (verify_T16 R1 judges them)."""
    import numpy as np
    q = {}
    for k in XC_QUANTITIES:
        a = np.asarray([v for v in ours[k] if v is not None], float)
        b = np.asarray(theirs[k], float)
        se = math.sqrt(a.var(ddof=1) / a.size + b.var(ddof=1) / b.size)
        q[k] = {"ours": {"mean": float(a.mean()), "sd": float(a.std(ddof=1)), "n": int(a.size)},
                "rocketpy": {"mean": float(b.mean()), "sd": float(b.std(ddof=1)), "n": int(b.size)},
                "z": float((a.mean() - b.mean()) / se), "sd_ratio_sq": float((a.std(ddof=1) / b.std(ddof=1)) ** 2)}
    return q
