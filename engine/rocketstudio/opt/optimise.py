"""OPT-01, OPT-02 (T30): the design optimiser. PLAN 8.20; ADR-033.

`search` is the optimiser itself and knows nothing of rockets: it changes numbers within their ranges, asks `fly` what comes out,
and keeps the best point that respects the limits. Two methods:

  derivative_free   COBYQA (T. M. Ragonneau and Z. Zhang; SciPy): quadratic models of the goal and the limits, no point outside a range
  gradient          SLSQP (D. Kraft; SciPy) with the exact derivatives of rocketstudio.opt.ad

Both see every variable scaled to its range and the goal scaled to its first value. What is returned is the best point that was
flown, not the method's last one, so a cancelled or stalled search still has an answer. A point that cannot be flown counts as a bad
one, with the reason kept, and the search goes on.

`Rocket` is the subject: a project with one of its motor configurations and the numbers that may change. `run` optimises it for
every ticked configuration, one after the other, and compares the best rocket with the one from before.
"""

from __future__ import annotations

import copy
import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from . import chain, variables
from .ad.dual import value

METHODS = ("derivative_free", "gradient")
KINDS = ("max", "min", "target")
FEASIBLE = 1e-6                # a limit counts as kept when it is missed by less than this share of its own size
TIDY = 5e-4                    # the same for the rounded design
TOUCH = 1e-2                        # a limit within this share of its size is named as reached
TARGET_DONE = 1e-4             # a target counts as met when it is missed by less than this share
TARGET_SCALE = 0.1
STEP_FIRST, STEP_LAST = 0.2, 1e-3          # COBYQA's first and last step, in shares of a range
FINER = 3                      # searches more from the best point, each with a tenth of the step: once after designs that cannot fly, which bend the picture of the goal, and while a target lies between flights but is not met
GOAL_TOL = 1e-6                # SLSQP stops when a step gains less than this share of the goal
FLIGHTS = 150
BALLAST = "ballast"


class PointError(ValueError):
    """A design that cannot be flown."""


# how a study ended, for the page
WORDS = {"done": "the search found no better rocket nearby", "target_met": "a rocket that meets the target was found", "flights_used": "the number of flights is used up: more flights may find a better rocket",
         "cancelled": "cancelled: the best rocket so far is kept", "stalled": "the search could go no further from here"}
NOT_KEPT = "no rocket of these ranges was found that keeps every limit: this one misses them by the least"
OWN_FLIGHTS = 2                      # of every study: the rocket as it is, and the best one with numbers that can be built


class Cancelled(Exception):
    pass


class Enough(Exception):
    """The search ends here: the number of flights is used up, or the target is met."""


@dataclass(frozen=True)
class Goal:
    key: str
    kind: str = "max"                       # max | min | target
    target: float | None = None


@dataclass(frozen=True)
class Limit:
    key: str
    min: float | None = None
    max: float | None = None


@dataclass
class Point:
    n: int                                  # which flight of the search
    x: list[float]
    values: dict[str, Any] | None           # None: could not be flown
    gradient: bool
    error: str = ""
    missed: float = math.inf                # the largest share by which a limit is missed (0: all kept)
    score: float = math.inf                 # what the search makes small
    best: bool = False                      # the best one so far


@dataclass
class Outcome:
    best: Point | None
    points: list[Point]
    status: str                             # done | target_met | flights_used | cancelled | stalled
    message: str
    seconds: float
    flights: int
    gradients: int
    more: dict = field(default_factory=dict)


def _off(x: float, lim: Limit) -> float:
    """By which share of its size the limit is missed; 0 when it is kept."""
    out = 0.0
    for b, s in ((lim.min, 1.0), (lim.max, -1.0)):
        if b is not None:
            out = max(out, s * (b - x) / _size(b))
    return out


def _size(b: float) -> float:
    return abs(b) if abs(b) > 1e-9 else 1.0


def search(fly: Callable[[list[float]], dict], start: list[float], low: list[float], high: list[float], goal: Goal, limits: list[Limit] | tuple = (), method: str = "derivative_free",
           gradient: Callable[[list[float]], tuple[dict, dict]] | None = None, flights: int = FLIGHTS, on_point: Callable[[Point], None] | None = None,
           cancelled: Callable[[], bool] | None = None, step_first: float = STEP_FIRST, step_last: float = STEP_LAST,
           flat: tuple[int, float] | None = None) -> Outcome:
    """The best point within low..high. `fly(x)` gives the numbers that the goal and the limits name, or raises PointError; `gradient(x)` the same numbers and {name: derivatives by x}. `flat` = (k, share): stop when the last k points gained less than
    this share of the goal."""
    from scipy import optimize as so
    if method not in METHODS or goal.kind not in KINDS:
        raise ValueError(f"unknown method {method!r} or goal {goal.kind!r}")
    if method == "gradient" and gradient is None:
        raise ValueError("the gradient method needs gradients")
    lo, hi = np.asarray(low, float), np.asarray(high, float)
    width, n = hi - lo, len(low)
    if not (width > 0).all():
        raise ValueError("every range must have a width")
    t0, known, points = time.perf_counter(), {}, []
    state: dict[str, Any] = {"scale": None, "best": None, "bad": 0.0, "gradients": 0}
    active = [(lim, b, s) for lim in limits for b, s in ((lim.min, 1.0), (lim.max, -1.0)) if b is not None and lim.min != lim.max]
    equal = [lim for lim in limits if lim.min is not None and lim.min == lim.max]

    def at(u) -> list[float]:
        return [float(v) for v in np.minimum(np.maximum(lo + width * np.asarray(u, float), lo), hi)]

    def score(v: dict) -> float:
        x = float(v[goal.key])
        if goal.kind == "target":
            return ((x - goal.target) / (TARGET_SCALE * _size(goal.target))) ** 2
        if state["scale"] is None:
            state["scale"] = _size(x)
        return (-x if goal.kind == "max" else x) / state["scale"]

    def better(p: Point, q: Point | None) -> bool:
        if p.values is None:
            return False
        if q is None:
            return True
        kept, was = p.missed <= FEASIBLE, q.missed <= FEASIBLE
        return (kept and not was) or (kept == was and (p.score < q.score if kept else p.missed < q.missed))

    def point(u, with_gradient: bool = False) -> tuple[Point, dict | None]:
        x = at(u)
        k = tuple(x)
        if k in known and (known[k][1] is not None or not with_gradient or known[k][0].values is None):
            return known[k]
        if cancelled is not None and cancelled():
            raise Cancelled()
        if len(points) >= flights and k not in known:
            raise Enough("flights_used")
        v, g, err = None, None, ""
        try:
            if with_gradient:
                state["gradients"] += 1
                v, g = gradient(x)
            else:
                v = fly(x)
            for name in {goal.key, *(lim.key for lim in limits)}:
                if v.get(name) is None or not math.isfinite(float(v[name])):
                    raise PointError(f"{name} is not a number")
        except PointError as exc:
            v, g, err = None, None, str(exc) or type(exc).__name__
        if k in known:                                                       # flown before without its derivatives
            known[k] = (known[k][0], g)
            return known[k]
        p = Point(len(points) + 1, x, v, with_gradient, err)
        if v is not None:
            p.missed, p.score = max([_off(float(v[lim.key]), lim) for lim in limits], default=0.0), score(v)
            state["bad"] = max(state["bad"], p.score)
        if better(p, state["best"]):
            state["best"], p.best = p, True
        points.append(p)
        known[k] = (p, g)
        if on_point is not None:
            on_point(p)
        b = state["best"]
        if goal.kind == "target" and b is not None and b.missed <= FEASIBLE and abs(float(b.values[goal.key]) - goal.target) <= TARGET_DONE * _size(goal.target):
            raise Enough("target_met")
        if flat is not None and b is not None and b.missed <= FEASIBLE and len(points) > flat[0]:          # a goal that costs seconds to work out: not worth more points for so little
            then = min((q.score for q in points[:-flat[0]] if q.values is not None and q.missed <= FEASIBLE), default=math.inf)
            if then - b.score <= flat[1]:
                raise Enough("done")
        return known[k]

    use = method == "gradient"

    def f(u) -> float:
        p, _ = point(u, use)
        return p.score if p.values is not None else state["bad"] + 1.0

    def limit_values(u) -> np.ndarray:
        p, _ = point(u, use)
        if p.values is None:
            return np.full(len(active), -1.0)
        return np.array([s * (float(p.values[lim.key]) - b) / _size(b) for lim, b, s in active])

    def equal_values(u) -> np.ndarray:
        p, _ = point(u, use)
        if p.values is None:
            return np.full(len(equal), 1.0)
        return np.array([(float(p.values[lim.key]) - lim.min) / _size(lim.min) for lim in equal])

    def slope(u, name: str) -> np.ndarray:
        _, g = point(u, True)
        return np.zeros(n) if g is None else np.asarray(g[name], float) * width

    def df(u) -> np.ndarray:
        p, _ = point(u, True)
        d = slope(u, goal.key)
        if p.values is None:
            return d
        if goal.kind == "target":
            return 2.0 * (float(p.values[goal.key]) - goal.target) / (TARGET_SCALE * _size(goal.target)) ** 2 * d
        return (-d if goal.kind == "max" else d) / state["scale"]

    def within_reach() -> bool:
        """A target that is not met although flights ended on both sides of it."""
        y = [float(p.values[goal.key]) for p in points if p.values is not None] if goal.kind == "target" else []
        return bool(y) and min(y) < goal.target < max(y)

    u0 = np.clip((np.asarray(start, float) - lo) / width, 0.0, 1.0)
    status, message = "done", ""
    try:
        point(u0, use)
        if method == "derivative_free":
            cons = ([so.NonlinearConstraint(limit_values, 0.0, np.inf)] if active else []) + ([so.NonlinearConstraint(equal_values, 0.0, 0.0)] if equal else [])
            for k in range(FINER + 1):
                r = so.minimize(f, u0, method="COBYQA", bounds=[(0.0, 1.0)] * n, constraints=cons,
                                options={"maxfev": max(flights * 4, 2 * n + 2), "initial_tr_radius": step_first / 10 ** k, "final_tr_radius": step_last / 10 ** k})
                b = state["best"]
                if b is None or not (k == 0 and any(q.values is None for q in points) or within_reach()):
                    break
                u0 = np.clip((np.asarray(b.x) - lo) / width, 0.0, 1.0)
        else:
            cons = ([{"type": "ineq", "fun": limit_values, "jac": lambda u: np.array([s * slope(u, lim.key) / _size(b) for lim, b, s in active])}] if active else []) + (
                [{"type": "eq", "fun": equal_values, "jac": lambda u: np.array([slope(u, lim.key) / _size(lim.min) for lim in equal])}] if equal else [])
            for again in range(2):                                           # a kink of the flight can end it early: once more from the best point
                r = so.minimize(f, u0, jac=df, method="SLSQP", bounds=[(0.0, 1.0)] * n, constraints=cons, options={"ftol": GOAL_TOL, "maxiter": max(flights, 10)})
                b = state["best"]
                if r.success or b is None or again:
                    break
                u0 = np.clip((np.asarray(b.x) - lo) / width, 0.0, 1.0)
        message = str(r.message)
        if not r.success and state["best"] is not None and state["best"].missed > FEASIBLE:
            status = "stalled"
    except Enough as exc:
        status = str(exc)
    except Cancelled:
        status = "cancelled"
    return Outcome(state["best"], points, status, message, time.perf_counter() - t0, len(points), state["gradients"])


# ----------------------------------------------------------------------------- the rocket

# numbers a flight can be judged by; what a goal or a limit may name (chain.OUTPUTS has the words and units)
GOALS = ("apogee_m", "max_speed_m_s", "max_mach", "max_acceleration_m_s2", "rail_exit_speed_m_s", "stability_cal", "landing_distance_m", "landing_speed_m_s", "total_impulse_Ns",
         "liftoff_mass_kg", "length_m", "max_pressure_Pa")
LIMITS = GOALS
# what a builder decides; the rest of the numbers are properties of a material, a bought motor, the weather or the place
NOT_CHOSEN = {"density", "density_kg_m3", "elevation_m", "height_agl_m", "speed_m_s", "from_deg", "gravity_m_s2", "heading_deg", "nominal_K", "ambient_p_Pa", "a_m_s_Pa_n", "n", "combustion_efficiency", "efficiency",
              "sigma_p_per_K", "Tc_K", "line_length_m", "cd", "cg_m", "burn_time_s", "angle_offset_rad", "radial_direction_rad", "cluster_rotation_rad", "cluster_scale", "instance_separation_m", "packed_length_m",
              "packed_radius_m", "radial_position_m", "free_volume_m3", "cg_fraction"}
NOT_CHOSEN_PARTS = {"overrides", "hardware", "igniter", "erosive", "grain_temperature"}          # measured or bought, not drawn


def adjustable(v: variables.Variable) -> bool:
    if v.module not in ("design", "solid", "environment") or v.path[-1] in NOT_CHOSEN or NOT_CHOSEN_PARTS & {p for p in v.path if isinstance(p, str)}:
        return False
    if v.value == 0.0 and (v.path[-1] in ("fillet_radius_m",) or "tab" in v.path):               # a fillet or a tab that is not there
        return False
    return not (v.path[-1] == "offset" and "tab" in v.path) and not (v.path[-1] == "radius" and len(v.path) > 2)


def ballast_variable(design: dict) -> variables.Variable | None:
    """Weight in the nose: a mass component that the optimiser may add (OPT-01). None where the rocket has no nose cone to put it in."""
    nose = _nose(design)
    if nose is None:
        return None
    from ..design import model
    return variables.Variable(BALLAST, "design", (nose["id"], BALLAST), 0.0, model.labels(design["rocket"])[nose["id"]], "Ballast (new mass component)", "mass", "kg")


def _nose(design: dict) -> dict | None:
    from ..design import model
    return next((c for c, _ in model.walk(design["rocket"]) if c["type"] == "nose_cone" and not c.get("flipped")), None)


def ballast_component(nose: dict, mass: Any) -> dict:
    """In the middle of the nose cone, a third of its length long, no wider than fits there."""
    r = 0.4 * float(value(nose.get("aft_radius_m") or 0.0))
    return {"type": "mass_component", "id": f"{BALLAST}-{nose['id']}"[:64], "name": "Ballast", "mass_kg": mass, "packed_length_m": nose["length_m"] / 3.0, "packed_radius_m": r,
            "position": {"method": "bottom", "offset": 0.0}}


def list_variables(data: dict) -> list[variables.Variable]:
    """What may be changed in this project, front to back, ballast first."""
    b = ballast_variable(data["design"])
    return ([b] if b else []) + [v for v in variables.of_project(data, chain.devices(data)) if adjustable(v)]


def default_range(v: variables.Variable) -> tuple[float, float]:
    if v.id == BALLAST:
        return 0.0, 0.5
    return variables.bounds(v)


def put_design(design: dict, vs: list[variables.Variable], xs: list[Any]) -> dict:
    """A copy of the rocket (as `chain.complete_inputs` or the project holds it) with the numbers in it."""
    d = {"design": copy.deepcopy(design)}
    for v, x in zip(vs, xs):
        if v.id == BALLAST:
            if value(x) > 0.0 or value(x) != x:                              # 0 with a derivative is a mass that could appear
                nose = _nose(d["design"])
                nose.setdefault("children", []).append(ballast_component(nose, x))
        elif v.module == "design":
            variables.put(d, v, x)
    return d["design"]


class Rocket:
    """A project with one motor configuration; `fly` and `gradient` as `search` wants them."""

    def __init__(self, project: Any, wanted: list[dict], configuration: str | None = None):
        self.data = chain.complete_inputs(project, configuration)
        known = {v.id: v for v in list_variables(self.data)}
        missing = [w["id"] for w in wanted if w["id"] not in known]
        if missing:
            raise chain.ChainError("UNKNOWN_VARIABLE", f"the project has no input {missing[0]!r} to change", "the part may have been removed since it was chosen", "remove the row and add another variable",
                                   "variables")
        self.variables = [known[w["id"]] for w in wanted]
        self.low, self.high = [float(w["min"]) for w in wanted], [float(w["max"]) for w in wanted]
        self.start = [min(max(v.value, a), b) for v, a, b in zip(self.variables, self.low, self.high)]
        self.fixed_motor = None if any(v.module == "solid" for v in self.variables) else chain.motor_values(chain.PRODUCTION, self.data)
        self._twin = None

    def with_values(self, xs: list[Any]) -> dict:
        out = dict(self.data)
        out["design"] = put_design(self.data["design"], self.variables, xs)
        others = [(v, x) for v, x in zip(self.variables, xs) if v.module != "design"]
        for m in {v.module for v, _ in others}:
            out[m] = copy.deepcopy(self.data[m])
        for v, x in others:
            variables.put(out, v, x)
        return out

    def fly(self, xs: list[float]) -> dict:
        try:
            r = chain.evaluate(chain.PRODUCTION, self.with_values(xs), motors=self.fixed_motor)
        except Exception as exc:  # noqa: BLE001 - this rocket cannot be built or flown: a bad point, not a broken run
            raise PointError(_reason(exc)) from None
        return r

    def before(self) -> dict:
        return chain.evaluate(chain.PRODUCTION, self.data, motors=self.fixed_motor)

    def gradient(self, xs: list[float], watch: Callable[[], None] | None = None) -> tuple[dict, dict]:
        from .ad import twin
        w = twin.world()
        if self._twin is None:
            self._twin = chain.Twin(w)
        self._twin.watch = watch
        try:
            r = chain.evaluate(self._twin, self.with_values(w.kit.seeds(list(map(float, xs)))), motors=self.fixed_motor)
        except Cancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PointError(_reason(exc)) from None
        finally:
            self._twin.watch = None
        values = {k: None if v is None else float(value(v)) for k, v in r.items()}
        slopes = {k: np.array(v.d, float) if hasattr(v, "d") else np.zeros(len(xs)) for k, v in r.items() if v is not None}
        bad = [i for i in range(len(xs)) if any(not math.isfinite(d[i]) for d in slopes.values())]
        for i in bad:                                                        # at a kink (a root at 0): the slope over a small step towards the inside
            h = 1e-3 * (self.high[i] - self.low[i]) * (1.0 if xs[i] + 1e-3 * (self.high[i] - self.low[i]) <= self.high[i] else -1.0)
            near = self.fly([x + h if k == i else x for k, x in enumerate(xs)])
            for k, d in slopes.items():
                d[i] = (near[k] - values[k]) / h
        return values, slopes


def _reason(exc: BaseException) -> str:
    from pydantic import ValidationError
    if isinstance(exc, ValidationError):
        e = exc.errors()[0]
        return f"{'.'.join(map(str, e['loc']))}: {e['msg']}"[:240]
    return str(getattr(exc, "message", None) or exc or type(exc).__name__)[:240]


# ----------------------------------------------------------------------------- numbers one can build

STEPS = {"length": 1e-5, "mass": 1e-4, "angle": 1e-5, "angle_deg": 1e-3, "altitude": 0.1, "time": 1e-3, "ratio": 1e-4, "volume": 1e-9}          # a hundredth of a millimetre, a tenth of a gram


def tidy(xs: list[float], vs: list[variables.Variable], low: list[float], high: list[float]) -> list[float]:
    """The numbers rounded to what can be built or typed, still within their ranges."""
    out = []
    for x, v, a, b in zip(xs, vs, low, high):
        s = STEPS.get(v.kind)
        r = float(f"{round(x / s) * s:.12g}") if s else x
        out.append(r if a <= r <= b else x)
    return out


def limits_at(values: dict, limits: list[Limit]) -> list[dict]:
    """The limits that the best design touches (UX-OP3)."""
    out = []
    for lim in limits:
        x = values.get(lim.key)
        for side, b in (("min", lim.min), ("max", lim.max)):
            if x is not None and b is not None and abs(float(x) - b) <= TOUCH * _size(b):
                out.append({"key": lim.key, "side": side, "limit": b, "value": float(x)})
    return out


def _worth(goal: Goal, x: float) -> float:
    """Smaller is better."""
    return {"max": -x, "min": x, "target": abs(x - (goal.target or 0.0))}[goal.kind]


def run(project: Any, spec: dict, on_row: Callable[[dict], None] | None = None, cancelled: Callable[[], bool] | None = None) -> dict:
    """OPT-01: the best rocket. `spec` = module.vehicle_spec: {goal, variables, constraints, method, max_flights, motors}. Every flight goes to `on_row`."""
    goal = Goal(**spec["goal"])
    limits = [Limit(c["key"], c.get("min"), c.get("max")) for c in spec["constraints"]]
    motors = spec.get("motors") or [None]
    t0, runs, rows, total = time.perf_counter(), [], [], 0
    before, top = None, {"kept": False, "off": math.inf}
    for i, conf in enumerate(motors):
        subject = Rocket(project, spec["variables"], conf)
        if before is None:
            before = subject.before()

        def note(p: Point, i=i, conf=conf) -> None:
            v = p.values or {}
            row = {"n": len(rows) + 1, "motor": conf, "x": p.x, "goal": v.get(goal.key), "values": {k: v.get(k) for k in {goal.key, *(c.key for c in limits)}}, "missed": None if p.values is None else p.missed,
                   "kept": p.values is not None and p.missed <= FEASIBLE, "best": p.best, "gradient": p.gradient, "error": p.error}
            if p.best:                                                       # of all motors, not only of this one's own search
                off = _worth(goal, v[goal.key]) if row["kept"] else p.missed
                row["best"] = (row["kept"], -off) > (top["kept"], -top["off"])
                if row["best"]:
                    top.update(kept=row["kept"], off=off)
            rows.append(row)
            if on_row is not None:
                on_row(row)

        def watch() -> None:
            if cancelled is not None and cancelled():
                raise Cancelled()
        out = search(subject.fly, subject.start, subject.low, subject.high, goal, limits, spec["method"], lambda xs: subject.gradient(xs, watch), max(spec["max_flights"] - OWN_FLIGHTS, 1), note, cancelled)
        total += out.flights
        runs.append((conf, subject, out))
        if out.status == "cancelled":
            break

    def rank(r) -> tuple:
        b = r[2].best
        if b is None:
            return (2, 0.0)
        s = _worth(goal, b.values[goal.key])
        return (0, s) if b.missed <= FEASIBLE else (1, b.missed)
    conf, subject, out = min(runs, key=rank)
    result: dict[str, Any] = {"goal": spec["goal"], "constraints": spec["constraints"], "method": spec["method"], "status": next((r[2].status for r in runs if r[2].status == "cancelled"), out.status), "message": "",
                              "flights": total, "gradients": sum(r[2].gradients for r in runs), "seconds": time.perf_counter() - t0, "rows": rows, "motor": conf, "before": before, "best": None,
                              "motors": [{"motor": c, "status": o.status, "flights": o.flights, "goal": o.best.values[goal.key] if o.best else None, "kept": bool(o.best and o.best.missed <= FEASIBLE)} for c, _, o in runs]}
    result["flights"] += 1                                                    # the rocket from before
    result["message"] = WORDS[result["status"]]
    if out.best is None:
        result["message"] = "no rocket of these ranges could be flown"
        return result
    result["flights"] += 1                                                    # the best one with numbers that can be built
    x, values, missed = out.best.x, out.best.values, out.best.missed
    neat = tidy(x, subject.variables, subject.low, subject.high)
    if neat != x:
        try:
            v = subject.fly(neat)
            off = max([_off(float(v[c.key]), c) for c in limits], default=0.0)
            if off <= max(TIDY if missed <= FEASIBLE else missed, missed):
                x, values, missed = neat, v, off
        except PointError:
            pass
    else:
        values = subject.fly(x)
    result["best"] = {"x": x, "values": values, "missed": missed, "kept": missed <= TIDY, "limits": limits_at(values, limits), "limits_kept": sum(1 for lim in limits if _off(float(values[lim.key]), lim) <= TIDY), "motor": conf,
                      "variables": [{**v.as_dict(), "before": v.value, "after": a, "min": p, "max": q, "at_end": min(abs(a - p), abs(a - q)) <= 1e-3 * (q - p)}
                                    for v, a, p, q in zip(subject.variables, x, subject.low, subject.high)]}
    if not result["best"]["kept"]:
        result["message"] = NOT_KEPT
    return result
