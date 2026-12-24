"""Short burns and RocketPy's integrator (T23, found with OpenRocket's three-stage example).

LSODA chooses its first step from the time limit it is given (0.6 s for RocketPy's 600 s) and lets it grow as long as nothing changes. A
rocket on the pad does not move until the thrust exceeds its weight, so a burn shorter than that step, or a leg of a staged flight that
ends at burnout, was stepped over: the rocket stayed on the rail. An upper stage with a short burn would only have coasted.

`flight(until_s, step_s, **kw)` is RocketPy's Flight with LSODA held to steps of `step_s` until `until_s`, and free after that. A flight
that needs none of this is made without it, so its numbers stay what they were."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

STEP_MAX_S = 0.02
STEPS_PER_BURN = 20


def step_for(burn_s: float) -> float:
    """The largest step that cannot miss a burn of this length."""
    return min(STEP_MAX_S, max(burn_s, 1e-3) / STEPS_PER_BURN)


def _solver(until_s: float, step_s: float) -> type:
    from scipy.integrate import LSODA

    class BurnLSODA(LSODA):
        def __init__(self, fun, t0, y0, t_bound, **kw):
            self._after = (fun, kw) if t0 < until_s else None
            held = {**kw, "max_step": min(step_s, kw.get("max_step", math.inf))} if self._after else kw
            super().__init__(fun, t0, y0, t_bound, **held)

        def _step_impl(self):
            if self._after and self.t >= until_s:                    # the last motor is out: start again from here without the limit
                fun, kw = self._after
                self._after, count = None, self.nfev
                super().__init__(fun, self.t, self.y, self.t_bound, **kw)
                self.nfev += count
            return super()._step_impl()
    return BurnLSODA


def flight(until_s: float, step_s: float, **kw: Any) -> Any:
    from rocketpy import Flight
    from rocketpy.simulation.flight import ODE_SOLVER_MAP
    s = _solver(until_s, step_s)
    ODE_SOLVER_MAP[s] = s                                            # RocketPy takes a solver of one's own only by its name in this table
    try:
        return Flight(ode_solver=s, **kw)
    finally:
        del ODE_SOLVER_MAP[s]


def on_rail(fl: Any) -> bool:
    """The flight never left the rail."""
    return len(np.atleast_1d(fl.out_of_rail_state)) == 1
