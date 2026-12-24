"""FLT-07 (T23, ADR-023 decision 8): air brakes with a control law, flown by RocketPy's own `add_air_brakes`.

Inputs (modules.flight.inputs.air_brakes): the drag coefficient the brakes add at full deployment (one number, or a table of deployment, Mach
and Cd), its reference area (the rocket's when empty), the rate the law runs at and the fastest change of deployment per second.
The law decides the wanted deployment (0 closed, 1 open):
  deploy_at       `deployment` once the rocket is above `altitude_agl_m`
  target_apogee   the deployment whose predicted apogee is `target_agl_m`: at every step the coast to the top is integrated as a point mass
                  with the same atmosphere, wind and drag, and the deployment is found by bisection. Fully closed when even the closed brakes
                  stay below the target, fully open when open ones still pass it
  expression      an expression in the plot builder's language (rocketstudio.flight.expressions) of t, altitude, altitude_asl, vz, speed,
                  mach, dynamic_pressure, deployment (now) and apogee (predicted with the deployment held), and the units m, s and Pa, as
                  in (apogee - 600*m) / (50*m). No Python from a project file: a project is data (plugins are T25)
Whatever the law asks, the deployment stays inside 0 to 1 and moves no faster than `max_rate_per_s`; the brakes are closed before burnout
(`after_burnout`), above `max_mach`, and once the rocket falls. The deployment in use is held between two steps of the law.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Literal

import numpy as np
from pydantic import Field, model_validator

from .. import plugins
from ..design.inputs import AsGiven

NAMES = ("t", "altitude", "altitude_asl", "vz", "speed", "mach", "dynamic_pressure", "deployment", "apogee", "m", "s", "Pa")
UNITS = {"m": "m", "s": "s", "Pa": "Pa", "t": "s", "altitude": "m", "altitude_asl": "m", "vz": "m/s", "speed": "m/s", "mach": "1", "dynamic_pressure": "Pa", "deployment": "1", "apogee": "m"}
STEPS = 60                         # of the predicted coast
BISECTIONS = 14


class Law(AsGiven):
    kind: Literal["deploy_at", "target_apogee", "expression"] = "target_apogee"
    altitude_agl_m: float = Field(0.0, ge=0, le=200000)
    deployment: float = Field(1.0, ge=0, le=1)
    target_agl_m: float | None = Field(None, gt=0, le=200000)
    expression: str = Field("", max_length=300)

    @model_validator(mode="after")
    def _complete(self):
        if self.kind == "expression" and self.expression:
            error = check_expression(self.expression)
            if error:
                raise ValueError(error)
        return self


class AirBrakes(AsGiven):
    enabled: bool = False
    cd_full: float = Field(0.8, ge=0, le=20)
    cd_table: list[tuple[float, float, float]] | None = Field(None, max_length=2000)      # deployment, Mach, Cd
    reference_area_m2: float | None = Field(None, gt=0, le=100)
    replaces_rocket_drag: bool = False
    rate_hz: float = Field(10.0, ge=1, le=200)
    max_rate_per_s: float = Field(1.0, gt=0, le=100)
    after_burnout: bool = True
    max_mach: float | None = Field(None, gt=0, le=10)
    law: Law = Field(default_factory=Law)


def check_expression(text: str) -> str | None:
    """None, or what is wrong with a law's expression."""
    from . import expressions as ex
    fake = {k: np.zeros(2) for k in NAMES}
    fake["t"] = np.array([0.0, 1.0])
    try:
        r = ex.evaluate(text, fake, dict(UNITS))
    except ex.ExprError as exc:
        return f"{exc.message} (at character {(exc.position or 0) + 1})"
    if "ddt" in text or "integral" in text:
        return "ddt and integral need the whole flight and cannot be used in a control law"
    return None if r["unit"] == "1" else f"the expression gives {r['unit']}; a deployment is a plain number from 0 to 1"


def cd_function(ab: AirBrakes) -> Callable[[float, float], float]:
    """Cd of the brakes against (deployment, Mach): the table read linearly in both, held at its ends; or cd_full x deployment."""
    if not ab.cd_table:
        full = float(ab.cd_full)
        return lambda dep, mach: full * max(0.0, min(1.0, dep))
    rows: dict[float, list] = {}
    for d, m, c in ab.cd_table:
        rows.setdefault(float(d), []).append((float(m), float(c)))
    deps = sorted(rows)
    lines = [np.array(sorted(rows[d]), float) for d in deps]
    if deps[0] > 0.0:
        deps, lines = [0.0, *deps], [np.array([[0.0, 0.0]]), *lines]

    def cd(dep: float, mach: float) -> float:
        v = [float(np.interp(mach, ln[:, 0], ln[:, 1])) for ln in lines]
        return float(np.interp(dep, deps, v))
    return cd


class Controller:
    """RocketPy's controller function for one flight, and the record of what it did."""

    def __init__(self, ab: AirBrakes, *, t_burnout: float, elev: float, prof: Any, mass_kg: float, area_m2: float, rocket_cda: Callable[[float], float],
                 gravity: float = 9.80665):
        self.ab, self.t_burnout, self.elev, self.prof, self.mass, self.g = ab, t_burnout, elev, prof, mass_kg, gravity
        self.area = float(ab.reference_area_m2 or area_m2)
        self.cd, self.rocket_cda = cd_function(ab), rocket_cda
        self.level = 0.0
        self.log: list[tuple[float, float]] = []
        self.error: str | None = None
        self.plugin: str | None = None                                     # T25 (FLT-16): the plugin whose law moves them
        self._z = np.linspace(elev, elev + 1.0, 2)

    # ------------------------------------------------------------ the predicted coast
    def _cda(self, mach: float, dep: float) -> float:
        own = 0.0 if self.ab.replaces_rocket_drag and dep > 0 else self.rocket_cda(mach)
        return own + self.area * self.cd(dep, mach)

    def predicted_apogee(self, z: float, vh: float, vz: float, dep: float, wind: tuple[float, float] = (0.0, 0.0), az: tuple[float, float] = (1.0, 0.0)) -> float:
        """Height above the ground of the top of a point mass's coast from here with the deployment held: 60 midpoint steps in time."""
        if vz <= 0:
            return z - self.elev
        h = vz / self.g / STEPS
        v = [vh * az[0], vh * az[1], vz]

        def acc(zz, u):
            _, _, rho, a = self.prof.at(zz)
            wu, wv = self.prof.wind(zz)
            r = (u[0] - wu, u[1] - wv, u[2])
            s = math.sqrt(r[0] ** 2 + r[1] ** 2 + r[2] ** 2)
            k = 0.5 * rho * s * self._cda(s / a, dep) / self.mass
            return (-k * r[0], -k * r[1], -k * r[2] - self.g)
        for _ in range(4 * STEPS):
            a1 = acc(z, v)
            mid = [q + 0.5 * h * w for q, w in zip(v, a1)]
            a2 = acc(z + 0.5 * h * v[2], mid)
            new = [q + h * w for q, w in zip(v, a2)]
            if new[2] <= 0:
                f = v[2] / (v[2] - new[2])
                return z + 0.5 * v[2] * f * h - self.elev
            z, v = z + h * mid[2], new
        return z - self.elev

    # ------------------------------------------------------------ the law
    def wanted(self, t: float, z: float, v: tuple, mach: float, q: float) -> float:
        law, vh = self.ab.law, math.hypot(v[0], v[1])
        az = (v[0] / vh, v[1] / vh) if vh > 0 else (1.0, 0.0)
        top = lambda dep: self.predicted_apogee(z, vh, v[2], dep, az=az)  # noqa: E731
        if law.kind == "deploy_at":
            return law.deployment if z - self.elev >= law.altitude_agl_m else 0.0
        if law.kind == "target_apogee":
            goal = float(law.target_agl_m)
            if top(0.0) <= goal:
                return 0.0
            if top(1.0) >= goal:
                return 1.0
            lo, hi = 0.0, 1.0
            for _ in range(BISECTIONS):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if top(mid) > goal else (lo, mid)
            return 0.5 * (lo + hi)
        from . import expressions as ex
        val = {"m": 1.0, "s": 1.0, "Pa": 1.0, "t": t, "altitude": z - self.elev, "altitude_asl": z, "vz": v[2], "speed": math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2), "mach": mach,
               "dynamic_pressure": q, "deployment": self.level, "apogee": top(self.level) if "apogee" in law.expression else 0.0}
        x = float(ex.evaluate(law.expression, {k: np.array([y]) for k, y in val.items()}, dict(UNITS))["values"][0])
        if not math.isfinite(x):
            self.error = self.error or f"the air-brake law gave no number at t = {t:.2f} s; the brakes stayed where they were"
            return self.level
        return x

    def _state(self, t: float, z: float, v: tuple, mach: float, q: float):
        """What a plugin's `air_brakes` sees (rocketstudio.plugins.api.State): the same numbers the built-in laws use."""
        from ..plugins.api import State
        vh = math.hypot(v[0], v[1])
        az = (v[0] / vh, v[1] / vh) if vh > 0 else (1.0, 0.0)
        return State(t, z - self.elev, z, v[2], math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2), mach, q, self.level,
                     lambda dep: self.predicted_apogee(z, vh, v[2], dep, az=az))

    def __call__(self, time, sampling_rate, state, state_history, observed_variables, brakes, sensors, environment):
        t, z, v = float(time), float(state[2]), (float(state[3]), float(state[4]), float(state[5]))
        _, _, rho, a = self.prof.at(z)
        wu, wv = self.prof.wind(z)
        s = math.sqrt((v[0] - wu) ** 2 + (v[1] - wv) ** 2 + v[2] ** 2)
        mach = s / a if a > 0 else 0.0
        want, host = 0.0, plugins.active()
        if v[2] > 0 and not (self.ab.after_burnout and t < self.t_burnout) and not (self.ab.max_mach is not None and mach > self.ab.max_mach):
            q = 0.5 * rho * s * s
            law = host.air_brakes(self._state(t, z, v, mach, q)) if host is not None else None                # T25 (FLT-16): a plugin's law
            want = min(1.0, max(0.0, self.wanted(t, z, v, mach, q) if law is None else law))
        step = float(self.ab.max_rate_per_s) / float(self.ab.rate_hz)
        self.level = min(1.0, max(0.0, min(max(want, self.level - step), self.level + step)))
        brakes.deployment_level = self.level
        self.log.append((t, self.level))
        return (t, self.level)


def attach(rocket: Any, ab: AirBrakes, *, t_burnout: float, env_values: dict, mass_kg: float, area_m2: float, drag_off: list) -> Controller:
    """Put the brakes on a RocketPy rocket. `drag_off`: the rocket's own power-off (Mach, Cd) table."""
    from . import environment as envm
    from .project_adapter import AdapterError
    host = plugins.active()
    own = host is None or not host.with_hook("air_brakes")                 # T25 (FLT-16): a plugin's law needs no target and no expression
    if own and ab.law.kind == "target_apogee" and ab.law.target_agl_m is None:
        raise AdapterError("NO_TARGET", "the air brakes have no target apogee", "the law holds a target height above the ground", "enter the target apogee, or choose another law",
                           "air_brakes.law.target_agl_m")
    if own and ab.law.kind == "expression" and not ab.law.expression.strip():
        raise AdapterError("NO_LAW", "the air brakes' control law is empty", "the law is an expression for the wanted deployment", "write the expression, or choose another law",
                           "air_brakes.law.expression")
    tab = np.array(drag_off, float)
    site = env_values["site"]
    c = Controller(ab, t_burnout=t_burnout, elev=float(site["elevation_m"]), prof=envm.profile_of(env_values), mass_kg=mass_kg, area_m2=area_m2,
                   rocket_cda=lambda m: area_m2 * float(np.interp(m, tab[:, 0], tab[:, 1])), gravity=float(site.get("gravity_m_s2") or 9.80665))
    c.plugin = None if own else host.with_hook("air_brakes")[0].name
    rocket.add_air_brakes(drag_coefficient_curve=c.cd, controller_function=c.__call__, sampling_rate=float(ab.rate_hz), clamp=True, reference_area=c.area,
                          initial_observed_variables=[(0.0, 0.0)], override_rocket_drag=bool(ab.replaces_rocket_drag), name="Air brakes", controller_name="Air-brake law")
    return c


def report(c: Controller, t_apogee: float) -> dict:
    """What the flight result says about the brakes (key "air_brakes")."""
    up = [(t, d) for t, d in c.log if t <= t_apogee + 1e-9]
    steps = [abs(b[1] - a[1]) for a, b in zip(up, up[1:])]
    opened = next((t for t, d in up if d > 0), None)
    return {**({"plugin": c.plugin} if c.plugin else {}), "law": c.ab.law.kind if not c.plugin else "plugin", "target_agl_m": c.ab.law.target_agl_m if not c.plugin else None, "rate_hz": c.ab.rate_hz, "max_rate_per_s": c.ab.max_rate_per_s,
            "max_deployment": max((d for _, d in up), default=0.0), "min_deployment": min((d for _, d in up), default=0.0), "max_step": max(steps, default=0.0),
            "step_limit": c.ab.max_rate_per_s / c.ab.rate_hz, "first_open_t_s": opened, "track": {"t_s": [t for t, _ in up], "deployment": [d for _, d in up]},
            "warning": c.error}
