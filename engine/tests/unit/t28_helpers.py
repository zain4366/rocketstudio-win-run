"""Shared by the T28 tests: a small nozzle, its gas, and flows that take a few seconds."""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from rocketstudio.cfd_host import case as C
from rocketstudio.cfd_host import flow as F
from rocketstudio.cfd_host import flow as M_
from rocketstudio.cfd_host import module as cm
from rocketstudio.cfd_host import post
from rocketstudio.cfd_host.gas import Gas

GAS = Gas(1.2, 5e6, 1550.0, 0.025)
RT = 0.01


def simple(eps: float = 4.0, points: int = 121) -> dict:
    """A contour written down here: a cosine inlet from 2 throat radii, and a cosine to the exit."""
    re = eps ** 0.5
    a = np.linspace(-3.0, 0.0, points)
    b = np.linspace(0.0, 5.0, points)[1:]
    r = np.concatenate([1.5 + 0.5 * np.cos(np.pi * (1 + a / 3.0)), 0.5 * (1 + re) - 0.5 * (re - 1) * np.cos(np.pi * b / 5.0)])
    return {"x_m": (np.concatenate([a, b]) * RT).tolist(), "r_m": (r * RT).tolist()}


def nozzle_values(eps: float = 4.0, pc: float = 5e6, pa: float = 101325.0) -> dict:
    """What the module takes from a solved nozzle."""
    return {"contour": simple(eps), "geometry": {"type": "test", "divergence": {"factor": 0.99}}, "source": {"kind": "own"},
            "operating": {"pc_Pa": pc, "pc_max_Pa": 1.2 * pc, "ambient_p_Pa": pa, "gamma": GAS.gamma, "cstar_m_s": GAS.cstar_m_s, "thrust_vac_N": 1.0}}


@lru_cache(maxsize=4)
def finished(domain: str = "nozzle", model: str = "euler", cells: int = 2000, iterations: int = 900) -> dict:
    """The stored values of a flow the engine's own solver worked out."""
    i = cm.CfdInputs(domain=domain, model=model, mesh="custom", cells=cells, max_iterations=iterations)
    return cm.solve(i, {"nozzle": nozzle_values()}, {}, None).values


def flow_of(**kw) -> post.Flow:
    return post.Flow.of(finished(**kw))


__all__ = ["C", "F", "GAS", "M_", "RT", "cm", "finished", "flow_of", "nozzle_values", "post", "simple"]
