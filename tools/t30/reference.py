"""verify_T30 G1, G2: the same derivatives without any differentiation rule, from outside: central differences of the production solvers, and the complex step (complex_kit.py).

Three projects: a rocket on a library motor, the KNSB rocket whose motor is burnt by the app's own ballistics, and a larger rocket on a library motor. Nakka's burn-rate law of KNSB is
given in ranges of pressure and jumps where they meet, so a small change of a grain moves the jumps and a difference quotient has no limit to settle to. For this comparison the motor
therefore burns by one of the law's ranges at every pressure; the law as it is in ranges is compared over wide steps (parts.py, "ranges").

A difference quotient is only as good as it agrees with itself: the quotients of several steps are taken, each a part of the one before, and the reference is the second of the two
neighbours that agree best. How far these two are apart is its uncertainty.

The motor's inputs are taken in two halves (`in_two`), and three things are held meanwhile (`held`) because they are no smooth functions. The motor's ignition is solved by LSODA, which
chooses its own time steps, and the thrust curve is stored at them: the times stay those of the unchanged motor. The stored curve is thinned to a few hundred points, and one more or less of
them is a jump: the same ones are stored. And it is rounded to a number of digits: here it is not."""

from __future__ import annotations

import contextlib
import copy
import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "engine"))

PROJECTS = ("l1-generic-h", "knsb-dual-deploy", "l3-generic-m")
STEPS = tuple(4e-3 / 4 ** k for k in range(8))
MOTOR_STEPS, FLIGHT_STEPS = (1e-3, 5e-4, 2.5e-4), (1.6e-5, 4e-6, 1e-6)
ONE_LAW = {"library_id": None, "ranges": [{"p_min_Pa": 0.0, "p_max_Pa": 5e7, "a_m_s_Pa_n": 1.0068854087119397e-4, "n": 0.319}], "source": "one range of Nakka's KNSB law, for this comparison"}
AT_ZERO = {"mass": 0.1, "length": 0.05, "angle": 0.05, "angle_deg": 5.0, "altitude": 100.0, "time": 1.0}          # the size a step is taken of where the value is 0


def data_of(name: str, one_law: bool = True) -> dict:
    from rocketstudio.io import project_file
    from rocketstudio.opt import chain
    p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
    if one_law and name == "knsb-dual-deploy":
        p.modules["solid"].inputs["propellant"] = {**copy.deepcopy(p.modules["solid"].inputs["propellant"]), "burn_rate": copy.deepcopy(ONE_LAW)}
    return chain.complete_inputs(p)


def variables_of(data: dict) -> list:
    from rocketstudio.opt import chain, variables
    return variables.of_project(data, chain.devices(data))


def size(v) -> float:
    return abs(v.value) or AT_ZERO.get(v.kind, 1.0)


def flown(data: dict, v, x: float) -> dict:
    from rocketstudio.opt import chain, variables
    return chain.evaluate(chain.PRODUCTION, variables.with_values(data, [v], [x]))


@contextlib.contextmanager
def held(data: dict):
    """The adaptive solver answers at the times it chose for the unchanged project, and the stored thrust curve keeps the same points and all their digits."""
    import numpy as np
    import scipy.integrate as si
    from rocketstudio.opt import chain
    from rocketstudio.solid import motor
    solve, rounded, thin, times, kept, calls = si.solve_ivp, motor._sig, motor._keep, [], [], itertools.count()

    def first(*a, **kw):
        r = solve(*a, **kw)
        times.append(r.t[:-1])
        return r

    def first_kept(n, must=()):
        kept.append((n, thin(n, must)))
        return kept[-1][1]
    try:
        si.solve_ivp, motor._keep = first, first_kept
        chain.motor_values(chain.PRODUCTION, data)
        if len(times) != 1:
            raise RuntimeError(f"{len(times)} adaptive solutions in one motor, not 1")

        def again(*a, **kw):
            r = solve(*a, **{**kw, "t_eval": times[0]})
            r.t, r.y = np.append(r.t, r.t_events[0][0]), np.column_stack([r.y, r.y_events[0][0]])          # the event ends the solution, as without t_eval
            return r

        def same_kept(n, must=()):
            m, idx = kept[next(calls) % len(kept)]
            return idx if m == n else thin(n, must)
        si.solve_ivp, motor._keep = again, same_kept
        motor._sig = lambda a: np.asarray(a, dtype=float).tolist()
        yield
    finally:
        si.solve_ivp, motor._sig, motor._keep = solve, rounded, thin


def central(data: dict, v, outputs: tuple) -> dict:
    """{output: (derivative, its uncertainty)} by central differences; an output is None where a flight could not be worked out."""
    if v.module == "solid":
        return in_two(data, v, outputs)
    return settle([quotient(lambda x: flown(data, v, x), v.value, h * size(v), outputs) for h in STEPS], outputs)


def quotient(f, x: float, d: float, outputs: tuple) -> dict | None:
    try:
        up, down = f(x + d), f(x - d)
    except Exception:  # noqa: BLE001 - one side is not a rocket: a value at the end of its range
        return None
    return {k: (up[k] - down[k]) / (2 * d) for k in outputs}


def settle(rows: list, outputs: tuple) -> dict:
    if None in rows:
        return {k: None for k in outputs}
    out = {}
    for k in outputs:
        q = [r[k] for r in rows]
        i = min(range(1, len(q)), key=lambda j: abs(q[j] - q[j - 1]))
        out[k] = (q[i], abs(q[i] - q[i - 1]))
    return out


def in_two(data: dict, v, outputs: tuple) -> dict:
    """An input of the motor: the chain rule with a central difference for each half. The motor is solved a wide step to each side, because its thermochemistry (an iteration of NASA CEA with a
    tolerance of its own) does not follow a small one; that gives how fast every number of the motor moves. Then the flight is flown with these numbers moved by a small step, because its
    tables have a kink every few metres and a wide one runs over them."""
    from rocketstudio.opt import chain, variables

    def motor(x: float):
        return chain.motor_values(chain.PRODUCTION, variables.with_values(data, [v], [x]))
    rows = []
    try:
        with held(data):
            base = motor(v.value)
            for h in MOTOR_STEPS:
                d = h * size(v)
                up, down = motor(v.value + d), motor(v.value - d)

                def fly(t: float, up=up, down=down, d=d) -> dict:
                    return chain.evaluate(chain.PRODUCTION, data, motors=moved(base, up, down, t / (2 * d)))
                rows.append(settle([quotient(fly, 0.0, e * size(v), outputs) for e in FLIGHT_STEPS], outputs))
    except Exception:  # noqa: BLE001 - one side is no motor
        return {k: None for k in outputs}
    if any(r[k] is None for r in rows for k in outputs):
        return {k: None for k in outputs}
    return settle([{k: r[k][0] for k in outputs} for r in rows], outputs)


def moved(base, up, down, s: float):
    """base + s (up - down), number by number; words, counts and whatever is not there on both sides stay."""
    if isinstance(base, dict):
        return {k: moved(v, up[k], down[k], s) if k in up and k in down else v for k, v in base.items()}
    if isinstance(base, (list, tuple)):
        return type(base)(moved(b, u, d, s) for b, u, d in zip(base, up, down)) if len(base) == len(up) == len(down) else base
    if type(base) is float and isinstance(up, (int, float)) and isinstance(down, (int, float)):
        return base + s * (up - down)
    return base


def complex_step(data: dict, v, outputs: tuple, _twin: list = []) -> dict:  # noqa: B006 - one twin per process
    from rocketstudio.opt import chain, variables
    from rocketstudio.opt.ad import twin
    sys.path.insert(0, str(Path(__file__).parent))
    import complex_kit as ck
    if not _twin:
        _twin.append(chain.Twin(twin.World(ck.ComplexKit())))
    r = chain.evaluate(_twin[0], variables.with_values(data, [v], _twin[0].world.kit.seeds([v.value], 0)))
    return {k: ck.raw(r[k]).imag / ck.H if isinstance(ck.raw(r[k]), complex) else 0.0 for k in outputs}


def key(v) -> str:
    """The name of an input in verify_T30's list: its part and its place in the part."""
    return f"{v.part}|{'.'.join(map(str, v.path[-1:] if v.module == 'motor_library' else v.path[1:] if v.module == 'design' else v.path))}"
