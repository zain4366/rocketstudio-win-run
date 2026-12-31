"""OPT-01, OPT-02, OPT-03, OPT-05 (T30): the Optimise module (module id "opt"; project inputs = modules.opt.inputs through OptInputs).
PLAN 8.20; ADR-033.

Three studies, each with a result of its own:
  rocket       the design optimiser (rocketstudio.opt.optimise)
  engine       the best mixture ratio, expansion ratio and chamber pressure (rocketstudio.opt.engine_opt)
  sensitivity  the local sensitivity table (rocketstudio.opt.gradients)

A study is a question about the project as it was when it ran, so each result carries the key of what it was computed from: `key_of`
now against `key` then says whether it is current. Setting up one study therefore marks no other one (`hash_view` leaves the module's
own inputs out of the stale hash), and a change of the rocket marks all of them.

`solve` runs the study named by ctx.opt_part, or every study the project has inputs for, and keeps the other results. The sidecar
gives ctx.opt_runner, which runs it in a process of its own (api/t30.py); without one it runs here.
"""

from __future__ import annotations

import copy
import math
from typing import Any, Callable, Literal

from pydantic import ConfigDict, Field, model_validator

from ..design.inputs import AsGiven
from . import chain, engine_opt, gradients, optimise, variables

MODULE_ID = "opt"
PARTS = ("rocket", "engine", "sensitivity")
FLOWN = ("design", "motor_library", "aero", "environment", "flight", "solid")          # what chain.complete_inputs reads
READS = FLOWN + ("recovery", "hybrid", "liquid")
ROWS_KEPT = 600
GOAL_IDS = Literal["apogee_m", "max_speed_m_s", "max_mach", "max_acceleration_m_s2", "rail_exit_speed_m_s", "stability_cal", "landing_distance_m", "landing_speed_m_s", "total_impulse_Ns", "liftoff_mass_kg", "length_m",
                   "max_pressure_Pa"]


class _M(AsGiven):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Range(_M):
    id: str = Field(min_length=1, max_length=200)
    on: bool = True
    min: float
    max: float

    @model_validator(mode="after")
    def _order(self):
        if not self.max > self.min:
            raise ValueError("the largest value must be above the smallest one")
        return self


class GoalIn(_M):
    key: GOAL_IDS = "apogee_m"
    kind: Literal["max", "min", "target"] = "max"
    target: float | None = None

    @model_validator(mode="after")
    def _target(self):
        if self.kind == "target" and self.target is None:
            raise ValueError("a target goal needs its target value")
        return self


class LimitIn(_M):
    key: GOAL_IDS
    on: bool = True
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _order(self):
        if self.min is not None and self.max is not None and self.max < self.min:
            raise ValueError("the largest allowed value is below the smallest one")
        return self


class RocketStudy(_M):
    """UX-OP1: what may change, what for, and what must be kept."""
    goal: GoalIn = Field(default_factory=GoalIn)
    variables: list[Range] = Field(default_factory=list, max_length=40)
    constraints: list[LimitIn] = Field(default_factory=list, max_length=24)
    method: Literal["derivative_free", "gradient"] = "derivative_free"
    max_flights: int = Field(optimise.FLIGHTS, ge=3, le=2000)
    motors: list[str] | None = Field(None, max_length=64)       # configurations tried one by one; None: the active one


class EngineStudy(_M):
    engine: Literal["liquid", "hybrid"] | None = None
    goal: Literal["isp_vac_s", "isp_s", "apogee_m"] = "isp_s"
    variables: list[Range] | None = Field(None, max_length=3)   # None: rocketstudio.opt.engine_opt.default_ranges
    max_points: int = Field(engine_opt.POINTS, ge=3, le=500)

    @model_validator(mode="after")
    def _names(self):
        bad = [v.id for v in self.variables or [] if v.id not in engine_opt.VARIABLES]
        if bad:
            raise ValueError(f"unknown engine variable {bad[0]!r}")
        return self


class SensitivityStudy(_M):
    pass


class OptInputs(_M):
    rocket: RocketStudy | None = None
    engine: EngineStudy | None = None
    sensitivity: SensitivityStudy | None = None


class StudyError(chain.ChainError):
    pass


def hash_view(inputs: dict) -> dict:
    """See the module text: the studies' own settings are in their keys."""
    return {}


def engine_source(inputs: Any) -> list[str]:
    e = (inputs or {}).get("engine") if isinstance(inputs, dict) else None
    return [e["engine"]] if isinstance(e, dict) and e.get("engine") in ("liquid", "hybrid") else []


def reads(inputs: Any) -> list[str]:
    return list(READS)


# ----------------------------------------------------------------------------- what a study is computed from

def spec_of(project: Any, inputs: OptInputs, part: str) -> dict:
    """The study as its solver takes it: only what is ticked. StudyError names what is missing."""
    if part == "sensitivity":
        return {}
    if part == "rocket":
        r = inputs.rocket or RocketStudy()
        vs = [v for v in r.variables if v.on]
        if not vs:
            raise StudyError("NO_VARIABLES", "nothing may change: no variable is ticked", fix="tick at least one row of the variables table", field="variables")
        out = r.model_dump(mode="python")
        return {"goal": {"key": r.goal.key, "kind": r.goal.kind, "target": r.goal.target if r.goal.kind == "target" else None}, "variables": [{"id": v.id, "min": v.min, "max": v.max} for v in vs],
                "constraints": [{"key": c.key, "min": c.min, "max": c.max} for c in r.constraints if c.on and (c.min is not None or c.max is not None)], "method": r.method, "max_flights": r.max_flights,
                "motors": out.get("motors") or None}
    e = inputs.engine or EngineStudy()
    have = engine_opt.kinds(project)
    kind = e.engine or (have[0] if have else None)
    if kind is None or kind not in have:
        engine_opt.subject(project, kind)                                    # raises with the words for it
    if e.variables is None:
        vs = None
    else:
        vs = [{"id": v.id, "min": v.min, "max": v.max} for v in e.variables if v.on]
        if not vs:
            raise StudyError("NO_VARIABLES", "nothing may change: no variable is ticked", fix="tick the mixture ratio, the expansion ratio or the chamber pressure", field="variables")
    return {"engine": kind, "goal": e.goal, "variables": vs, "max_points": e.max_points}


def key_of(project: Any, part: str, spec: dict) -> str:
    """What the result depends on: the study and the inputs of the modules it reads."""
    from ..core import state
    from ..core.canonical import sha256_of
    from ..core.modules import Registry
    reg = Registry.default()
    names = FLOWN if part != "engine" else ((spec["engine"],) + (FLOWN if spec["goal"] == "apogee_m" else ()))
    return sha256_of({"part": part, "spec": spec, "inputs": {m: state.own_hash(project, m, reg) for m in names if m in project.modules},
                      "settings": {m: project.settings.solver.get(m) or {} for m in ("solid", "hybrid", "liquid") if m in names}})


# ----------------------------------------------------------------------------- running one

def run_part(project: Any, part: str, spec: dict, on_row: Callable[[dict], None] | None = None, cancelled: Callable[[], bool] | None = None, on_step: Callable[[float, str], None] | None = None) -> dict:
    """One study of the project; raises ChainError with the words for the page."""
    say = on_step or (lambda f, m: None)
    if part == "sensitivity":
        def watch() -> None:
            if cancelled is not None and cancelled():
                raise optimise.Cancelled()
        return gradients.table(project, watch=watch, on_step=on_step)
    if part == "engine":
        if spec["variables"] is None:
            e = engine_opt.subject(project, spec["engine"])
            spec = dict(spec, variables=[{k: v[k] for k in ("id", "min", "max")} for v in engine_opt.default_ranges(e.quick() or e.now(), e, spec["goal"]) if v["on"]])
        return engine_opt.run(project, spec, on_row, cancelled, on_step)
    say(0.02, "flying the rocket as it is")
    out = optimise.run(project, spec, on_row, cancelled)
    if out["best"] is not None:
        out["best"]["changed"] = [v["id"] for v in out["best"]["variables"] if v["after"] != v["before"]]
        now = chain.complete_inputs(project)["design"]
        known = {v.id: v for v in optimise.list_variables(chain.complete_inputs(project, out["motor"]))}
        moved = [(known[r["id"]], r["after"]) for r in out["best"]["variables"]]
        out["drawing"] = {"before": outline(now), "after": outline(optimise.put_design(now, [v for v, _ in moved], [x for _, x in moved]))}
        if out["status"] != "cancelled":
            say(0.93, "flying both rockets as the Flight page does")
            out["check"] = page_flights(project, out)
    return out


def outline(design: dict) -> dict:
    """The rocket seen from the side, in metres (UX-OP3): one closed line per body part, fin and weight, from the Designer's own scene."""
    from ..design import scene
    from ..design.model import normalize_design
    v = scene.build(normalize_design(design))
    items = []
    for it in v["side"]:
        if it["kind"] not in ("body", "fin", "mass", "lug"):
            continue
        for sh in it["shapes"]:
            if sh.get("role") == "shoulder":
                continue
            items += [{"id": it["id"], "name": it["name"], "kind": it["kind"], "poly": [[p[0], p[1] + inst[0]] for p in sh["poly"]]} for inst in sh["inst"]]
        items += [{"id": it["id"], "name": it["name"], "kind": it["kind"], "poly": [[f["x0"] + p[0], f["ly"] + (f["r"] + p[1]) * math.cos(f["ang"])] for p in f["outline"]]} for f in it["fins"]]
    return {"length_m": v["length_m"], "radius_m": v["max_radius_m"], "span_radius_m": v["span_radius_m"], "items": items}


CHECKED = {"apogee_m": "apogee_agl_m", "max_mach": "max_mach", "max_speed_m_s": "max_speed_m_s", "max_acceleration_m_s2": "max_acceleration_m_s2", "rail_exit_speed_m_s": "rail_exit_speed_m_s", "landing_distance_m": "landing_distance_m"}


def page_flights(project: Any, result: dict) -> dict:
    """ADR-033, decision 12: the rocket from before and the best one through the project's own modules, with the engine that the Flight page flies (6-DOF unless the project says otherwise)."""
    from ..core import pipeline
    from ..core.schema import ModuleData
    out: dict[str, Any] = {}
    for name, changes in (("before", {}), ("after", apply_rocket(project, result))):
        p = project.model_copy(deep=True)
        p.results = {}
        for m in ("aero", "environment", "recovery", "flight"):
            p.modules.setdefault(m, ModuleData(inputs={}))
        for m, inputs in changes.items():
            p.modules[m] = ModuleData(inputs=inputs)
        try:
            last = pipeline.solve(p, "flight", store=None, use_cache=False)[-1]
            v = p.results["flight"].values if last.status == "solved" and last.module == "flight" else None
            if v is None:
                out[name] = {"error": str((last.error or {}).get("message") or f"{last.module} could not be solved")[:240]}
                continue
            s = v["summary"]
            out[name] = {k: float(s[q]) for k, q in CHECKED.items() if isinstance(s.get(q), (int, float)) and math.isfinite(s[q])}
            out["engine"] = (v.get("flown_inputs") or {}).get("engine", "6dof")
        except Exception as exc:  # noqa: BLE001 - an extra look, never the end of an optimisation
            out[name] = {"error": str(getattr(exc, "message", None) or exc)[:240]}
    return out


# ----------------------------------------------------------------------------- putting it in the project

def apply_rocket(project: Any, result: dict) -> dict[str, dict]:
    """{module: inputs} of the project with the best design in it (OPT-02)."""
    best = result.get("best")
    if not best:
        raise StudyError("NO_BEST", "the run found no rocket that flies, so there is nothing to apply", fix="widen the ranges or loosen the limits", field="opt")
    data = chain.complete_inputs(project, result.get("motor"))
    known = {v.id: v for v in optimise.list_variables(data)}
    raw = {m: copy.deepcopy(project.modules[m].inputs) for m in ("design", "solid", "environment", "motor_library", "flight") if m in project.modules}
    out: dict[str, dict] = {}
    for row in best["variables"]:
        v = known.get(row["id"])
        if v is None:
            raise StudyError("PROJECT_CHANGED", f"the project no longer has {row['part']}: {row['label'].lower()}", "it was removed after the run", "run the optimiser again", "opt")
        if row["after"] == row["before"]:
            continue
        x = row["after"]
        if v.id == optimise.BALLAST:
            nose = optimise._nose(raw["design"])
            nose.setdefault("children", []).append({**optimise.ballast_component(nose if nose.get("length_m") else optimise._nose(data["design"]), x)})
        else:
            raw.setdefault(v.module, {})
            variables.put(raw, v, x)
        out[v.module] = raw[v.module]
    conf = result.get("motor")
    if conf is not None:
        active = (raw.get("flight") or {}).get("configuration") or raw["motor_library"].get("active") or raw["motor_library"]["configurations"][0]["id"]
        if conf != active:
            if (raw.get("flight") or {}).get("configuration"):
                raw["flight"]["configuration"] = conf
                out["flight"] = raw["flight"]
            raw["motor_library"]["active"] = conf
            out["motor_library"] = raw["motor_library"]
    return out


def apply_engine(project: Any, result: dict) -> dict[str, dict]:
    if not result.get("inputs"):
        raise StudyError("NO_BEST", "the run gave no engine that its page's code can build, so there is nothing to apply", fix="widen the ranges, or change the engine on its page", field="opt")
    return {result["engine"]: copy.deepcopy(result["inputs"])}


def apply_changes(project: Any, part: str, result: dict) -> dict[str, dict]:
    changes = {"rocket": apply_rocket, "engine": apply_engine}[part](project, result)
    if not changes:
        raise StudyError("NOTHING_CHANGED", "the best design is the one the project already has", field="opt")
    return changes


# ----------------------------------------------------------------------------- a start for the page

FIRST = (("design", "span_m", True), ("design", "root_chord_m", True), ("design", "tip_chord_m", False), ("design", "sweep_m", False))


def suggest_rocket(project: Any, limits: dict | None = None) -> dict:
    """The first setting of UX-OP1: the highest apogee with the fins of the last set, within the app's own limits; the other usual variables listed, not ticked."""
    from ..recovery import limits as rl
    data = chain.complete_inputs(project)
    vs = optimise.list_variables(data)
    from ..design import model
    fins = [c["id"] for c, _ in model.walk(data["design"]["rocket"]) if "fin" in c["type"]]
    rows = []

    def add(v: variables.Variable | None, on: bool) -> None:
        if v is not None and all(r["id"] != v.id for r in rows):
            a, b = optimise.default_range(v)
            rows.append({"id": v.id, "on": on, "min": float(f"{a:.6g}"), "max": float(f"{b:.6g}")})

    def first(name: str, part: str | None = None, last: bool = False) -> variables.Variable | None:
        hit = [v for v in vs if v.path[-1] == name and (part is None or v.path[0] == part)]
        return (hit[-1] if last else hit[0]) if hit else None
    if fins:
        for _, name, on in FIRST:
            add(first(name, fins[-1]), on)
    nose = optimise._nose(data["design"])
    if nose is not None:
        add(first("length_m", nose["id"]), not fins)
    tubes = [c["id"] for c, _ in model.walk(data["design"]["rocket"]) if c["type"] == "body_tube" and (c.get("motor_mount") or {}).get("enabled") is not True]
    if tubes:
        add(first("length_m", tubes[0]), False)
    add(next((v for v in vs if v.id == optimise.BALLAST), None), False)
    add(first("altitude_m"), False)
    for name in ("throat_diameter_m", "exit_diameter_m"):
        add(next((v for v in vs if v.module == "solid" and v.path[-1] == name), None), False)
    lim = rl.resolve(limits)
    cons = []
    if lim["stability"]["enabled"]:
        cons.append({"key": "stability_cal", "on": True, "min": lim["stability"]["min_cal"], "max": lim["stability"]["max_cal"]})
    if lim["rail_exit"]["enabled"]:
        cons.append({"key": "rail_exit_speed_m_s", "on": True, "min": lim["rail_exit"]["min_m_s"], "max": None})
    cons += [{"key": "max_mach", "on": False, "min": None, "max": lim["max_mach"]["warn_above"]}, {"key": "max_acceleration_m_s2", "on": False, "min": None, "max": 150.0}]
    return {"goal": {"key": "apogee_m", "kind": "max", "target": None}, "variables": rows, "constraints": cons, "method": "derivative_free", "max_flights": optimise.FLIGHTS, "motors": None}


def catalog(project: Any) -> list[dict]:
    """Everything the rocket study may change, with a first range."""
    out = []
    for v in optimise.list_variables(chain.complete_inputs(project)):
        a, b = optimise.default_range(v)
        out.append({**v.as_dict(), "min": float(f"{a:.6g}"), "max": float(f"{b:.6g}")})
    return out


# ----------------------------------------------------------------------------- the module

def _project(upstream: dict) -> Any:
    """The project as far as the studies read it, from the inputs the pipeline hands over."""
    from ..core.schema import ModuleData, new_project
    p = new_project("study")
    p.modules = {m: ModuleData(inputs=v) for m, v in (upstream.get("_inputs") or {}).items()}
    return p


def _credibility(parts: dict) -> list:
    from ..core import credibility as cr
    out = []
    if parts.get("rocket"):
        out.append(cr.CredibilityRecord(method_id="opt.rocket", badge=cr.ESTIMATE, verification=["V-OPT-01"], reference="Hock and Schittkowski's test problems 35, 43 and 71; the flights are the own 3-DOF"))
    if parts.get("engine"):
        out.append(cr.CredibilityRecord(method_id="opt.engine", badge=cr.ESTIMATE, verification=["V-OPT-02"], reference="Huzel and Huang, NASA SP-125: best mixture ratios of three propellant pairs"))
    if parts.get("sensitivity"):
        out.append(cr.CredibilityRecord(method_id="opt.gradients", badge=cr.ESTIMATE, reference="central finite differences and the complex step on three example projects (verify_T30 G1, G2)"))
    return out


def solve(inputs: Any, upstream: dict, settings: dict, ctx: Any):
    from ..core.appinfo import utc_now
    from ..core.modules import SolverOutput
    inp = inputs if isinstance(inputs, OptInputs) else OptInputs.model_validate(inputs or {})
    project = getattr(ctx, "opt_project", None) or _project(upstream)
    part = getattr(ctx, "opt_part", None)
    todo = [part] if part else [k for k in PARTS if getattr(inp, k) is not None]
    if not todo:
        raise StudyError("NOTHING_TO_DO", "no study is set up", fix="open the Optimize page", field="opt")
    values = {k: v for k, v in (getattr(ctx, "opt_previous", None) or {}).items() if k in PARTS and k not in todo}
    runner = getattr(ctx, "opt_runner", None) or (lambda p, s: run_part(project, p, s, None, lambda: bool(getattr(ctx, "cancelled", False)), getattr(ctx, "progress", None)))
    for k in todo:
        spec = spec_of(project, inp, k)
        try:
            r = runner(k, spec)
        except optimise.Cancelled:
            from ..core.jobs import JobCancelled
            raise JobCancelled(getattr(ctx, "job_id", "")) from None
        if len(r.get("rows") or []) > ROWS_KEPT and k != "sensitivity":
            r["rows"] = [q for i, q in enumerate(r["rows"]) if q["best"] or i % (len(r["rows"]) // ROWS_KEPT + 1) == 0]
        values[k] = {**r, "key": key_of(project, k, spec), "spec": spec, "finished_utc": utc_now()}
    return SolverOutput(values=values, warnings=[], credibility=_credibility(values))


def engines() -> dict[str, str]:
    from importlib.metadata import version
    from ..flight.module import engines as fe
    return {**fe(), "scipy": str(version("scipy"))}


def register(reg: Any) -> None:
    reg.register_solver(MODULE_ID, solve, OptInputs, engines, task="T30", hash_view=hash_view, manual=True)
