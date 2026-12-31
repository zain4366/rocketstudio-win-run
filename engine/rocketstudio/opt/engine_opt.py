"""OPT-03 (T30): the best mixture ratio, expansion ratio and chamber pressure of the project's liquid or hybrid engine. PLAN 8.20;
ADR-033, decisions 15 to 17.

Goals:
  isp_vac_s, isp_s   specific impulse in vacuum, or at the engine page's outside pressure: NASA CEA for every point, as in the
                     propellant sweep, times the page's combustion and nozzle efficiencies
  apogee_m           the project's rocket with this engine in the place of its motor. For every point the engine is sized by its own
                     page's code for the same thrust and the same burnt propellant, and the flight is the own 3-DOF

The best engine is then solved once more by its page's code with the inputs that "Apply to design" writes, and the numbers shown are
that solve's, so the page shows the same ones after applying.
"""

from __future__ import annotations

import copy
import math
import time
from typing import Any, Callable

from . import chain
from .optimise import Cancelled, Goal, Point, PointError, search

GOALS = {"isp_vac_s": ("Specific impulse in vacuum", "specific_impulse", "s"), "isp_s": ("Specific impulse at the outside pressure", "specific_impulse", "s"), "apogee_m": ("Apogee of the rocket", "altitude", "m")}
VARIABLES = {"of": ("Mixture ratio O/F", "ratio", "1"), "eps": ("Expansion ratio", "ratio", "1"), "pc_Pa": ("Chamber pressure", "pressure", "Pa")}
OUTPUTS = {"of": ("Mixture ratio O/F", "ratio"), "eps": ("Expansion ratio", "ratio"), "pc_Pa": ("Chamber pressure", "pressure"), "isp_s": ("Specific impulse at the outside pressure", "specific_impulse"),
           "isp_vac_s": ("Specific impulse in vacuum", "specific_impulse"), "thrust_N": ("Thrust at the outside pressure", "thrust"), "burn_time_s": ("Burn time", "time"), "total_impulse_Ns": ("Total impulse", "impulse"),
           "propellant_kg": ("Propellant burnt", "mass"), "dry_mass_kg": ("Engine, tanks and what stays in them", "mass"), "throat_diameter_m": ("Throat diameter", "length"), "exit_diameter_m": ("Exit diameter", "length"),
           "exit_pressure_Pa": ("Exit pressure", "pressure")}
POINTS = 60
CURVE = 21                          # points of the specific impulse against O/F that is drawn around the best one
SAME_MASS = 1e-4                    # thrust and burnt propellant of a sized engine against the wanted ones
FAST_DT_S, FINE_DT_S = 0.01, 0.004  # step of the hybrid's burn while engines are sized: in the search, and for the best one (whose numbers are then the page's own solve)
STRETCH = 0.03                      # a hybrid that burns this much more or less propellant than wanted is stretched in time instead of sized again
STEP_FIRST, STEP_LAST = 0.08, 5e-3  # where every point sizes an engine, the search starts at the best specific impulse, with this first and last step in shares of a range
FLAT = 5e-4                         # and where a round of points gained less than this share of the apogee
TIDY = {"of": 0.01, "eps": 0.01, "pc_Pa": 1e3}
END = {"pc_Pa": "Specific impulse always rises with chamber pressure, so the best one is the end of its range: what limits it (tank pressure, wall thickness, cooling) is not in this goal.",
       "eps": "In vacuum a larger nozzle always gives more specific impulse, so the best expansion ratio is the end of its range: what limits it is the nozzle's size and mass."}


class EngineError(chain.ChainError):
    pass


def kinds(project: Any) -> list[str]:
    """The project's engines that this study knows."""
    return [m for m in ("liquid", "hybrid") if chain._inputs(project, m)]


def _said(exc: BaseException) -> str:
    return str(getattr(exc, "message", None) or exc or type(exc).__name__)[:240]


# ----------------------------------------------------------------------------- the two kinds of engine

class Watch:
    """Asked between the steps of a hybrid's burn, so that Cancel need not wait for the engine to be sized."""

    def __init__(self, cancelled: Callable[[], bool] | None = None):
        self.cancelled = cancelled

    def check_cancelled(self) -> None:
        if self.cancelled is not None and self.cancelled():
            raise Cancelled()


class Liquid:
    kind, title = "liquid", "Liquid Engine"

    def __init__(self, inputs: dict, settings: dict | None = None):
        from ..liquid import library, performance
        from ..liquid.module import LiquidInputs, plain
        self.raw = copy.deepcopy(inputs)
        self.d = plain(LiquidInputs.model_validate(inputs))
        p, op, eff = self.d["propellant"], self.d["operating"], self.d.get("efficiency") or {}
        self.propellants, self.model = library.propellants(p["oxidizer"], p["fuel"]), p.get("model") or "shifting"
        self.eta_c, self.eta_n = eff.get("cstar") or performance.CSTAR_EFFICIENCY, eff.get("nozzle") or performance.NOZZLE_EFFICIENCY
        self.ambient = float(op.get("ambient_p_Pa", 101325.0))
        self.pair = f"{p['oxidizer']}/{p['fuel']}"
        self._now, self.watch = None, None

    def now(self) -> dict:
        """The engine as it is on its page."""
        if self._now is None:
            self._now = self.measure(self.d)
        return self._now

    def quick(self) -> dict[str, float]:
        """O/F, expansion ratio and chamber pressure of the page, without solving the engine."""
        op = self.d["operating"]
        eps = op.get("eps")
        if eps is None:
            eps = _cea(self, op["of"], op["pc_Pa"], None, op["pe_Pa"])["eps"]
        return {"of": float(op["of"]), "eps": float(eps), "pc_Pa": float(op["pc_Pa"])}

    def measure(self, d: dict) -> dict:
        from ..liquid import engine
        v = engine.solve(d)
        w, tk, gas, p = v["engine"], v.get("tanks"), v.get("pressurant"), v["performance"]
        tb = (d.get("tanks") or {}).get("burn_time_s")
        rest = sum(tk[s]["residual_kg"] for s in ("oxidizer", "fuel")) + tk["mass_kg"] if tk else 0.0
        bottle = (gas or {}).get("bottle") or {}
        dry = v["dry_mass"]["total_kg"] + rest + float((gas or {}).get("gas_kg") or 0.0) + float(bottle.get("mass_kg") or 0.0)
        return {"of": p["of"], "eps": p["eps"], "pc_Pa": p["pc_Pa"], "isp_s": w["isp_s"], "isp_vac_s": w["isp_vac_s"], "thrust_N": w["thrust_N"], "burn_time_s": tb, "total_impulse_Ns": w["thrust_N"] * tb if tb else None,
                "propellant_kg": w["mdot_kg_s"] * tb if tb else None, "dry_mass_kg": dry, "throat_diameter_m": p["throat_diameter_m"], "exit_diameter_m": p["throat_diameter_m"] * math.sqrt(p["eps"]), "exit_pressure_Pa": p["pe_Pa"],
                "_curve": [[0.0, w["thrust_N"]], [tb - 0.005, w["thrust_N"]], [tb + 0.005, 0.0]] if tb and tb > 0.05 else None, "_warnings": v["warnings"]}

    def at(self, x: dict) -> dict:
        """The page's inputs with this operating point; everything else as it is."""
        d = copy.deepcopy(self.d)
        d["operating"].update(of=x["of"], eps=x["eps"], pc_Pa=x["pc_Pa"])
        d["operating"].pop("pe_Pa", None)
        return d

    def sized(self, x: dict, fine: bool = False) -> tuple[dict, dict]:
        """(inputs, measured) of the engine with the thrust and the burnt propellant of the page's one at this operating point."""
        from ..liquid import performance
        now, d = self.now(), self.at(x)
        if not now["propellant_kg"]:
            raise EngineError("NO_BURN_TIME", "the engine has no burn time, so its propellant and tanks are not known", fix="enter the burn time on the Liquid Engine page", field="liquid.tanks.burn_time_s")
        g = _cea(self, x["of"], x["pc_Pa"], x["eps"], None)
        p = performance.delivered(g, x["pc_Pa"], self.eta_c, self.eta_n, self.ambient)
        if p["cf"] <= 0:
            raise PointError("no thrust at this outside pressure")
        thrust, tb = now["thrust_N"] * p["cf_vac"] / p["cf"], now["propellant_kg"] / (now["thrust_N"] / (p["isp_s"] * performance.G0))
        for _ in range(4):                                                   # one pass, unless film cooling or a pump cycle takes its share
            d["target"] = {"kind": "vacuum_thrust", "value": thrust}
            d.setdefault("tanks", {})["burn_time_s"] = tb
            m = self.measure(d)
            a, b = now["thrust_N"] / m["thrust_N"], now["propellant_kg"] / m["propellant_kg"]
            if abs(a - 1.0) <= SAME_MASS and abs(b - 1.0) <= SAME_MASS:
                return d, m
            thrust, tb = thrust * a, tb * b / a
        return d, m

    def inputs_for(self, d: dict) -> dict:
        """What Apply writes: the page's inputs with the changed numbers."""
        out = copy.deepcopy(self.raw)
        out["operating"] = {**(out.get("operating") or {}), "of": d["operating"]["of"], "eps": d["operating"]["eps"], "pe_Pa": None, "pc_Pa": d["operating"]["pc_Pa"]}
        out["target"] = dict(d["target"])
        if (d.get("tanks") or {}).get("burn_time_s"):
            out["tanks"] = {**(out.get("tanks") or {}), "burn_time_s": d["tanks"]["burn_time_s"]}
        return out

    def from_inputs(self, inputs: dict) -> dict:
        from ..liquid.module import LiquidInputs, plain
        return self.measure(plain(LiquidInputs.model_validate(inputs)))


class Hybrid:
    kind, title = "hybrid", "Hybrid Motor"

    def __init__(self, inputs: dict, settings: dict | None = None):
        from ..hybrid.module import HybridInputs, plain
        from ..propellants import library as plib
        self.raw = copy.deepcopy(inputs)
        self.settings = dict(settings or {})
        self.d = plain(HybridInputs.model_validate(inputs))
        self.pair = self.d["propellant"]["pair"]
        rec = next((r for r in plib.bundled()["library"]["hybrid_pairs"] if r["id"] == self.pair), None)
        if rec is None:
            raise EngineError("HYBRID_PAIR", f"the propellant library has no pair {self.pair!r}", field="hybrid.propellant.pair")
        self.propellants, self.model = {r: [{"name": c["name"], "fraction": c["fraction"], "T_K": c["T_K"]} for c in rec[r]] for r in ("oxidizer", "fuel")}, "shifting"
        self.range = {"of": tuple(map(float, rec["of_range"]))}
        self.eta_c, self.eta_n = float(self.d["propellant"].get("combustion_efficiency", 1.0)), float((self.d.get("nozzle") or {}).get("efficiency", 1.0))
        self.ambient = float(self.d.get("ambient_p_Pa", 101325.0))
        self._now = self._share = self.watch = None

    def now(self) -> dict:
        if self._now is None:
            d = self.d
            if d["mode"] == "sizing":                                        # the page shows the sized motor
                from ..hybrid import sizing
                d = sizing.run(d, self.settings)[0]["sizing"]["simulate_inputs"]
            self._now = self.measure(d, fine=True)
        return self._now

    def supply(self) -> float | None:
        """The pressure before the injector at ignition; None for a feed that only gives a flow."""
        from ..hybrid import n2o
        f = self.d["feed"]
        return {"n2o_blowdown": lambda: n2o.sat(float(f["tank"]["temperature_K"])).p, "n2o_pressurant": lambda: float(f["pressurant"]["pressure_Pa"]), "gox_regulated": lambda: float(f["regulator"]["pressure_Pa"])}.get(f["kind"], lambda: None)()

    def quick(self) -> dict[str, float] | None:
        """None: a hybrid's mixture ratio and pressure follow from its burn, which has to be solved first."""
        return None

    def measure(self, d: dict, fine: bool = True) -> dict:
        from ..hybrid import module
        v, warnings, _ = module.run_simulate(d, self.settings if fine else dict(self.settings, dt_s=FAST_DT_S))
        return self.read(v, d, warnings)

    def read(self, v: dict, d: dict, warnings: list[str]) -> dict:
        n, hw = v["nominal"], v["hardware"]
        burnt = n["oxidizer_used_kg"] + n["fuel_used_kg"]
        loaded = max(n["oxidizer_loaded_kg"] or 0.0, n["oxidizer_used_kg"])                  # a feed without a tank loads what it burns
        t, f = n["curves"]["t_s"], n["curves"]["thrust_amb_N"]
        return {"of": n["of_average"], "eps": n["eps"], "pc_Pa": n["pc_ignition_Pa"], "isp_s": n["isp_s"], "isp_vac_s": n["isp_vac_s"], "thrust_N": n["average_thrust_N"], "burn_time_s": n["burn_time_s"],
                "total_impulse_Ns": n["total_impulse_Ns"], "propellant_kg": burnt, "dry_mass_kg": hw["dry_mass_kg"] + loaded + n["fuel_loaded_kg"] - burnt, "throat_diameter_m": d["nozzle"]["throat_diameter_m"],
                "exit_diameter_m": d["nozzle"]["exit_diameter_m"], "exit_pressure_Pa": None, "_curve": [[float(a), max(float(b), 0.0)] for a, b in zip(t, f)], "_warnings": list(warnings)}

    def sized(self, x: dict, fine: bool = False) -> tuple[dict, dict]:
        """As Liquid.sized, by the hybrid's sizing code."""
        from ..hybrid import sizing
        from ..propellants.ideal import G0
        now, page = self.now(), self.d.get("sizing") or {}
        if self._share is None:                                              # what a sized engine's burn makes of the specific impulse at one point: pressure and mixture ratio drift
            self._share, here = 0.97, {k: now[k] for k in VARIABLES}
            if here != x:
                self._share = self.sized(here)[1]["isp_s"] / isp(self, here)["isp_s"]
        one = isp(self, x)["isp_s"]
        if one <= 0:
            raise PointError("no thrust at this outside pressure")
        d = {k: copy.deepcopy(v) for k, v in self.d.items() if k not in ("grain", "sizing")}
        if d["feed"]["kind"] in ("constant", "gox_regulated"):
            d["feed"]["duration_s"] = now["burn_time_s"]
            d["feed"].pop("oxidizer_mass_kg", None)
        tb = now["propellant_kg"] * G0 * one * self._share / now["thrust_N"]
        st = dict(self.settings, dt_s=FINE_DT_S if fine else FAST_DT_S)
        for _ in range(4):
            sz = {k: v for k, v in page.items() if k in ("injector_dp_fraction", "port_gox_kg_m2s", "fill_ullage", "injector_cd")}
            sz.update(average_thrust_N=now["thrust_N"], burn_time_s=tb, pc_ignition_Pa=x["pc_Pa"], of_average=x["of"], eps=x["eps"])
            sz.setdefault("injector_cd", ((self.d["feed"].get("injector") or {}).get("cd")) or 0.65)
            v, warnings, _ = sizing.run({**d, "mode": "sizing", "sizing": sz}, st, self.watch)
            out = v["sizing"]["simulate_inputs"]
            m = self.read(v, out, warnings)
            k = now["propellant_kg"] / m["propellant_kg"]
            if abs(k - 1.0) <= (0.002 if fine else STRETCH):
                break
            tb *= k
        if not fine:                                                         # the last bit of propellant burns at the same thrust for a little longer
            m.update(propellant_kg=m["propellant_kg"] * k, burn_time_s=m["burn_time_s"] * k, total_impulse_Ns=m["total_impulse_Ns"] * k, _curve=[[a * k, b] for a, b in m["_curve"]])
        return out, m

    def inputs_for(self, d: dict) -> dict:
        out = copy.deepcopy(self.raw)
        out.update(mode="simulate", grain=dict(d["grain"]), nozzle=dict(d["nozzle"]), feed=copy.deepcopy(d["feed"]))
        return out

    def from_inputs(self, inputs: dict) -> dict:
        from ..hybrid.module import HybridInputs, plain
        return self.measure(plain(HybridInputs.model_validate(inputs)))


ENGINES = {"liquid": Liquid, "hybrid": Hybrid}


def subject(project: Any, which: str | None = None) -> Liquid | Hybrid:
    from pydantic import ValidationError
    have = kinds(project)
    if not have:
        raise EngineError("NO_ENGINE", "the project has no liquid or hybrid engine to optimise", fix="define one on the Liquid Engine or the Hybrid Motor page; a solid motor's throat and exit are variables of the Rocket tab", field="engine")
    which = which or have[0]
    if which not in have:
        raise EngineError("NO_ENGINE", f"the project has no {which} engine", field="engine")
    try:
        return ENGINES[which](chain._inputs(project, which), dict(project.settings.solver.get(which, {}) or {}))
    except ValidationError as exc:
        e = exc.errors()[0]
        raise EngineError("BAD_INPUTS", f"the engine's inputs are not complete: {e['msg']}", fix=f"open the {ENGINES[which].title} page", field=f"{which}." + ".".join(map(str, e["loc"]))) from None


# ----------------------------------------------------------------------------- the numbers of one point

def _cea(e: Liquid | Hybrid, of: float, pc: float, eps: float | None, pe: float | None) -> dict:
    from ..propellants import sources
    from ..thermo.api import ThermoError
    try:
        v = sources.evaluate(e.propellants, of, pc, eps=eps, pe_Pa=pe, model=e.model, ambient_p_Pa=e.ambient).values
    except (ThermoError, sources.SourceError) as exc:
        raise PointError(_said(exc)) from None
    return {"cstar_m_s": float(v["cstar_m_s"]), "cf_vac": float(v["Cf_vac"]), "eps": float(v["eps"]), "pe_Pa": float(v["stations"]["exit"]["p_Pa"]), "source": v.get("source", "")}


def isp(e: Liquid | Hybrid, x: dict) -> dict[str, float]:
    """What the thermochemistry and the page's two efficiencies give; the vacuum thrust coefficient carries the nozzle's loss, as on the engine pages."""
    from ..propellants.ideal import G0
    g = _cea(e, x["of"], x["pc_Pa"], x["eps"], None)
    c = e.eta_c * g["cstar_m_s"] / G0
    return {"isp_vac_s": c * e.eta_n * g["cf_vac"], "isp_s": c * (e.eta_n * g["cf_vac"] - e.ambient / x["pc_Pa"] * g["eps"]), "exit_pressure_Pa": g["pe_Pa"]}


class Rocket:
    """The project's rocket with an engine in the place of its motor (ADR-033, decision 16)."""

    def __init__(self, project: Any):
        self.data = chain.complete_inputs(project)
        self.data["solid"] = None
        ml = self.data["motor_library"]
        conf = next(c for c in ml["configurations"] if c["id"] == (ml.get("active") or ml["configurations"][0]["id"]))
        mounts = [m for s in conf["stages"] for m in s["mounts"]]
        if len(mounts) != 1 or int(mounts[0].get("count") or 1) != 1:
            raise EngineError("ONE_MOTOR", "this study flies one engine in the place of one motor, and the rocket's active configuration has several", fix="choose a motor configuration with one motor, or optimise for specific impulse",
                              field="motor_library.active")
        self.place = mounts[0]
        ml["configurations"], ml["active"] = [conf], conf["id"]
        old = ml["motors"].get(self.place["motor"])
        if old is None:                                                      # the project's own solid motor
            raw, _ = chain.motor_values(chain.PRODUCTION, chain.complete_inputs(project))
            m = next(m for c in raw["configurations"] if c["id"] == conf["id"] for s in c["stages"] for m in s["mounts"])
            old = {"diameter_m": m["diameter_m"], "length_m": m["length_m"]}
        self.size = {"diameter_m": old["diameter_m"], "length_m": old["length_m"]}

    def fly(self, m: dict) -> dict:
        d = dict(self.data)
        ml = copy.deepcopy(d["motor_library"])
        key = "user:engine-study"
        ml["motors"] = {key: {"designation": "ENGINE", "manufacturer": "", **self.size, "total_mass_kg": m["dry_mass_kg"] + m["propellant_kg"], "propellant_mass_kg": m["propellant_kg"], "delays": "P", "points": m["_curve"],
                              "origin": "user", "licence": "unknown", "source": "engine study (OPT-03)", "badge": None}}
        ml["configurations"][0]["stages"] = [dict(s, mounts=[dict(self.place, motor=key, ejection_delay="plugged")] if s["mounts"] else []) for s in ml["configurations"][0]["stages"]]
        d["motor_library"] = ml
        try:
            return chain.evaluate(chain.PRODUCTION, d)
        except Exception as exc:  # noqa: BLE001 - this engine cannot fly this rocket: a bad point
            raise PointError(_said(exc)) from None


# ----------------------------------------------------------------------------- the study

def default_ranges(now: dict[str, float], engine: Liquid | Hybrid, goal: str) -> list[dict]:
    of = getattr(engine, "range", {}).get("of") or (0.5 * now["of"], 2.0 * now["of"])
    span = {"of": (min(of[0], now["of"]), max(of[1], now["of"])), "eps": (max(1.5, 0.4 * now["eps"]), max(4.0, 2.5 * now["eps"])), "pc_Pa": (0.5 * now["pc_Pa"], 2.0 * now["pc_Pa"])}
    feed = engine.supply() if engine.kind == "hybrid" else None
    if feed:                                                                 # the injector keeps a fifth of the chamber pressure as its drop
        span["pc_Pa"] = (span["pc_Pa"][0], max(min(span["pc_Pa"][1], feed / 1.2), now["pc_Pa"] * 1.01))
    return [{"id": k, "label": VARIABLES[k][0], "kind": VARIABLES[k][1], "value": now[k], "min": float(f"{span[k][0]:.3g}"), "max": float(f"{span[k][1]:.3g}"), "on": k == "of" or (k == "eps" and goal != "isp_vac_s") or goal == "apogee_m"} for k in VARIABLES]


def numbers(m: dict) -> dict:
    return {k: v for k, v in m.items() if not k.startswith("_")}


def run(project: Any, spec: dict, on_row: Callable[[dict], None] | None = None, cancelled: Callable[[], bool] | None = None, on_step: Callable[[float, str], None] | None = None) -> dict:
    """`spec` = {engine, goal, variables: [{id, min, max}], max_points}."""
    t0, say = time.perf_counter(), on_step or (lambda f, m: None)
    goal = spec["goal"]
    if goal not in GOALS:
        raise EngineError("BAD_GOAL", f"unknown goal {goal!r}", fix="one of: " + ", ".join(GOALS), field="goal")
    e = subject(project, spec.get("engine"))
    e.watch = Watch(cancelled)
    rocket = Rocket(project) if goal == "apogee_m" else None
    say(0.02, "solving the engine as it is")
    now = e.now()
    free = [v["id"] for v in spec["variables"]]
    base = {k: float(now[k]) for k in VARIABLES}
    low, high = [float(v["min"]) for v in spec["variables"]], [float(v["max"]) for v in spec["variables"]]

    def x_of(xs) -> dict:
        return {**base, **dict(zip(free, map(float, xs)))}

    def fly(xs) -> dict:
        x = x_of(xs)
        if goal != "apogee_m":
            return isp(e, x)
        try:
            _, m = e.sized(x)
        except (PointError, EngineError, Cancelled):
            raise
        except Exception as exc:  # noqa: BLE001 - the sizing code refuses this operating point and says why
            raise PointError(_said(exc)) from None
        f = rocket.fly(m)
        return {**isp(e, x), "apogee_m": f["apogee_m"], "max_mach": f["max_mach"], "rail_exit_speed_m_s": f["rail_exit_speed_m_s"], "liftoff_mass_kg": f["liftoff_mass_kg"]}
    rows: list[dict] = []

    def note(p: Point) -> None:
        v = p.values or {}
        row = {"n": p.n, "x": [x_of(p.x)[k] for k in VARIABLES], "goal": v.get(goal), "values": v, "kept": p.values is not None, "best": p.best, "error": p.error}
        rows.append(row)
        if on_row is not None:
            on_row(row)
    start = [min(max(base[k], a), b) for k, a, b in zip(free, low, high)]
    more = {}
    if rocket is not None:
        near = search(lambda xs: isp(e, x_of(xs)), start, low, high, Goal("isp_s"), flights=POINTS, cancelled=cancelled)
        start = near.best.x if near.best is not None else start
        more = {"step_first": STEP_FIRST, "step_last": STEP_LAST, "flat": (2 * len(free) + 1, FLAT)}
    out = search(fly, start, low, high, Goal(goal), flights=int(spec.get("max_points") or POINTS), on_point=note, cancelled=cancelled, **more)
    result: dict[str, Any] = {"engine": e.kind, "pair": e.pair, "goal": goal, "ambient_p_Pa": e.ambient, "efficiency": {"cstar": e.eta_c, "nozzle": e.eta_n}, "status": out.status, "points": out.flights, "rows": rows, "before": numbers(now),
                              "best": None, "after": None, "inputs": None, "flight": None, "curve": None, "notes": [], "variables": [{"id": v["id"], "min": a, "max": b} for v, a, b in zip(spec["variables"], low, high)]}
    if out.best is None:
        result["seconds"] = time.perf_counter() - t0
        return result
    say(0.9, "solving the best engine with its page's code")
    neat = [x if not (a <= round(x / TIDY[k]) * TIDY[k] <= b) else float(f"{round(x / TIDY[k]) * TIDY[k]:.12g}") for k, x, a, b in zip(free, out.best.x, low, high)]
    x = x_of(neat)
    if goal != "apogee_m":                                                   # drawn around the best point: a flat top says that O/F may be chosen for other reasons
        a, b = (low[free.index("of")], high[free.index("of")]) if "of" in free else (0.7 * x["of"], 1.4 * x["of"])
        c = {"of": [], "isp": []}
        for i in range(CURVE):
            of = a + (b - a) * i / (CURVE - 1)
            try:
                c["isp"].append(isp(e, {**x, "of": of})[goal])
                c["of"].append(of)
            except PointError:
                pass
        result["curve"] = c
    try:
        value = isp(e, x)
        if e.kind == "liquid" and goal != "apogee_m":
            d = e.at(x)
        else:
            d, _ = e.sized(x, fine=True)
        inputs = e.inputs_for(d)
        after = e.from_inputs(inputs)                                        # as the page will solve it
    except Cancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        result["notes"].append(f"The best operating point was found, but the engine page's code cannot build it: {_said(exc)}")
        value, inputs, after = isp(e, x), None, None
    result["best"] = {"x": x, "values": value, "at_end": [k for k, v, a, b in zip(free, neat, low, high) if min(v - a, b - v) <= 2e-3 * (b - a)]}
    if after is not None:
        result.update(after=numbers(after), inputs=inputs)
        result["notes"] += [w for w in after["_warnings"] if w not in now["_warnings"]][:6]
    if rocket is not None and after is not None:
        flights = {}
        for name, m in (("before", now), ("after", after)):
            try:
                f = rocket.fly(m)
                flights[name] = {k: f[k] for k in ("apogee_m", "max_speed_m_s", "max_mach", "max_acceleration_m_s2", "rail_exit_speed_m_s", "stability_cal", "liftoff_mass_kg", "total_impulse_Ns")}
            except PointError as exc:
                flights[name] = {"error": str(exc)}
        result["flight"] = flights
        result["place"] = rocket.size
    if goal != "apogee_m":
        for k in result["best"]["at_end"]:
            if k == "pc_Pa" or (k == "eps" and goal == "isp_vac_s"):
                result["notes"].append(END[k])
    result["seconds"] = time.perf_counter() - t0
    return result
