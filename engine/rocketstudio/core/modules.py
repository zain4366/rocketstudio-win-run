"""SH-06 / API-01: module registry and the declared dependency graph.

Every module of the app has an id, a title, the task that builds its solver, and the modules it
depends on. The graph below is declared now (T5) so that stale propagation works across the whole
pipeline from the start (motor -> flight -> Monte Carlo -> structures, UI_SPEC 11 check 6); each
later task registers its solver and input model, and may refine its module's dependencies in the
same commit as the test that covers it.

Solvers have the signature
    solver(inputs, upstream, settings, ctx) -> SolverOutput | dict
where `inputs` is the validated input model (or the raw dict when the module has no model),
`upstream` maps each dependency id to its solved result values, `settings` are the solver
settings in force (project overrides on top of the caller's), and `ctx` is a jobs.JobContext or
None (progress and cancel).

Providers: modules that implement solvers are imported lazily by Registry.default(), so the CLI
and sidecar pay for an engine import only when that engine is used.
"""

from __future__ import annotations

import importlib
import threading
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping

from pydantic import BaseModel

from .credibility import CredibilityRecord

PROPULSION = ("solid", "hybrid", "liquid", "motor_library", "test_data")


class ModuleError(Exception):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix,
                "field": self.field}


@dataclass
class SolverOutput:
    values: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    credibility: list[CredibilityRecord] = field(default_factory=list)


SolverFn = Callable[[Any, dict, dict, Any], "SolverOutput | dict"]


@dataclass(frozen=True)
class ModuleSpec:
    id: str
    title: str
    task: str                                         # task that builds the solver
    depends_on: tuple[str, ...] = ()
    dynamic_deps: Callable[[Mapping[str, Any]], list[str]] | None = None
    solver: SolverFn | None = None
    input_model: type[BaseModel] | None = None
    engines: Callable[[], dict[str, str]] | None = None
    # T15: the inputs as the stale hash sees them (core.state.own_hash): a module may leave out fields that never change its
    # solved result and are read only when a result is read (the site's altitude ceiling, FLT-18). None: all inputs
    hash_view: Callable[[dict], dict] | None = None
    # T21: modules whose (normalised) inputs the solver reads, given as upstream["_inputs"] (MC-06 re-solves the solid motor)
    reads_inputs: Callable[[Mapping[str, Any]], list[str]] | None = None
    # T28: a result too large for the run history: the values as the history keeps them. Such a result is never taken from the history again
    history: Callable[[dict], dict] | None = None
    # T28: left out of "Solve everything": the flow field runs on the page's graphics card for minutes (ADR-031 decision 5)
    manual: bool = False


def _motor_source(inputs: Mapping[str, Any]) -> list[str]:
    """Flight uses the propulsion module named in inputs.motor.source (SH-06)."""
    src = (inputs.get("motor") or {}).get("source") if isinstance(inputs.get("motor"), Mapping) else None
    return [src] if src in PROPULSION else []


def _engine_source(inputs: Mapping[str, Any]) -> list[str]:
    src = (inputs.get("engine") or {}).get("source") if isinstance(inputs.get("engine"), Mapping) else None
    return [src] if src in ("solid", "hybrid", "liquid") else []


def _library_sources(inputs: Mapping[str, Any]) -> list[str]:
    """MOT-04 (T10): motor configurations that fly the project's own solid motor depend on it. T32a: or its hybrid, or its liquid engine."""
    from ..motors.own import used
    return used(inputs)


def _library_reads(inputs: Mapping[str, Any]) -> list[str]:
    """T32a: where the grain of the project's hybrid sits in the engine is an input of its page."""
    return ["hybrid"] if "hybrid" in _library_sources(inputs) else []


def _design_motors(inputs: Mapping[str, Any]) -> list[str]:
    """T13: a rocket with a motor mount takes its motors from the motor configurations (ADR-011 decision 8)."""
    from ..design.module import has_motor_mount
    return ["motor_library"] if has_motor_mount(inputs) else []


def _mc_sources(inputs: Mapping[str, Any]) -> list[str]:
    """T21 (MC-06): with its motor rows on, the Monte Carlo reads Test Data and the solid motor's inputs."""
    from ..mc.module import uses_motor_rows
    return ["test_data", "solid"] if uses_motor_rows(inputs) else []


def _cfd_sources(inputs: Mapping[str, Any]) -> list[str]:
    src = inputs.get("geometry_source")
    return [src] if src in ("nozzle", "solid", "design") else []


def _cfd_reads(inputs: Mapping[str, Any]) -> list[str]:
    """T29 (SOL-09): the port flow reads the shapes of the grain segments from the solid motor's inputs."""
    return ["solid"] if inputs.get("geometry_source") == "solid" else []


def _opt_sources(inputs: Mapping[str, Any]) -> list[str]:
    """T30 (OPT-03): the engine study reads the engine it is about."""
    from ..opt.module import engine_source
    return engine_source(inputs)


def _opt_reads(inputs: Mapping[str, Any]) -> list[str]:
    """T30: the optimiser flies the project from its inputs, as no solved result fits a changed rocket."""
    from ..opt.module import reads
    return reads(inputs)


# Declared pipeline, in pipeline order (this order is also the order of `modules` and `results`
# in the project file). Dependencies follow PLAN 9 / UI_SPEC 6 UX-X1 and SH-06.
DECLARED: tuple[ModuleSpec, ...] = (
    ModuleSpec("thermo", "Propellants and thermochemistry (engine T1, page T7)", "T5"),
    ModuleSpec("solid", "Solid motor", "T8"),
    ModuleSpec("hybrid", "Hybrid motor", "T19", ("thermo",)),
    # T26: the engine has propellants of its own, as the solid motor: the Propellants page's point is another calculation (ADR-029 decision 33)
    ModuleSpec("liquid", "Liquid engine", "T26"),
    ModuleSpec("nozzle", "Nozzle", "T9", (), _engine_source),
    ModuleSpec("test_data", "Test data", "T20"),
    ModuleSpec("motor_library", "Motor library: motor configurations", "T10", (), _library_sources, reads_inputs=_library_reads),
    ModuleSpec("design", "Rocket design", "T11", (), _design_motors),
    ModuleSpec("aero", "Aerodynamics", "T12", ("design",)),
    ModuleSpec("environment", "Launch site, rail, atmosphere and wind", "T14"),
    # T14: recovery reads the rocket (design), the motors' burnout and ejection delays (motor_library), the drag the flight
    # uses (aero) and the site and wind (environment) (ADR-014 decision 2)
    ModuleSpec("recovery", "Structures and recovery: recovery", "T14", ("design", "motor_library", "aero", "environment")),
    # T15: flight reads the rocket (design), the motor configurations (motor_library: solid, library or file motors), the drag
    # and surfaces' aerodynamics (aero), the site, rail and wind (environment) and the devices' drag areas (recovery)
    # (ADR-015 decision 2); a motor change marks it Stale directly (UX-X1)
    ModuleSpec("flight", "Flight", "T15", ("design", "motor_library", "aero", "environment", "recovery"), _motor_source),
    # T16: Monte Carlo reads the flight (its flown inputs, nominal track and failure points) and the modules the flight reads,
    # whose solved values every run flies (ADR-016 decision 1); any change upstream of the flight marks it Stale (UX-X1)
    ModuleSpec("mc", "Monte Carlo", "T16", ("design", "motor_library", "aero", "environment", "recovery", "flight"), _mc_sources,
               reads_inputs=_mc_sources),
    # T22: the loads read the flown rocket (design, motor_library), its aerodynamics, the air (environment) and the flight
    # (ADR-022); any change upstream of the flight marks them Stale (UX-X1)
    ModuleSpec("structures", "Structures and loads", "T22", ("design", "motor_library", "aero", "environment", "flight")),
    # T30: the optimiser reads the flight (any change upstream of it marks the studies Stale) and, for the engine study, the engine (ADR-033)
    ModuleSpec("opt", "Optimise", "T30", ("flight",), _opt_sources, reads_inputs=_opt_reads),
    ModuleSpec("cfd", "Flowfield Studio", "T28", (), _cfd_sources, reads_inputs=_cfd_reads),
)

# Modules that register solvers (imported by Registry.default()). Later tasks append here.
PROVIDERS: tuple[str, ...] = ("rocketstudio.propellants.module", "rocketstudio.solid.module", "rocketstudio.nozzle.module",
                              "rocketstudio.motors.module", "rocketstudio.design.module", "rocketstudio.aero.module",
                              "rocketstudio.flight.environment", "rocketstudio.recovery.module", "rocketstudio.flight.module",
                              "rocketstudio.mc.module", "rocketstudio.hybrid.module", "rocketstudio.liquid.module",
                              "rocketstudio.testdata.module", "rocketstudio.structures.module", "rocketstudio.cfd_host.module", "rocketstudio.opt.module")


class Registry:
    """Module specs by id, in pipeline order."""

    _default: "Registry | None" = None
    _lock = threading.Lock()

    def __init__(self, specs: tuple[ModuleSpec, ...] = DECLARED):
        self._specs: dict[str, ModuleSpec] = {s.id: s for s in specs}

    @classmethod
    def default(cls) -> "Registry":
        with cls._lock:
            if cls._default is None:
                reg = cls()
                for mod in PROVIDERS:
                    importlib.import_module(mod).register(reg)
                cls._default = reg
            return cls._default

    # -------------------------------------------------------------- specs
    @property
    def order(self) -> list[str]:
        return list(self._specs)

    def __contains__(self, mid: str) -> bool:
        return mid in self._specs

    def get(self, mid: str) -> ModuleSpec:
        try:
            return self._specs[mid]
        except KeyError:
            raise ModuleError("UNKNOWN_MODULE", f"unknown module '{mid}'",
                              fix="one of: " + ", ".join(self._specs)) from None

    def add_module(self, spec: ModuleSpec) -> None:
        if spec.id in self._specs:
            raise ModuleError("DUPLICATE_MODULE", f"module '{spec.id}' already declared")
        self._specs[spec.id] = spec

    def register_solver(self, mid: str, solver: SolverFn, input_model: type[BaseModel] | None = None,
                        engines: Callable[[], dict[str, str]] | None = None, task: str | None = None,
                        hash_view: Callable[[dict], dict] | None = None, history: Callable[[dict], dict] | None = None, manual: bool = False) -> None:
        spec = self.get(mid)
        self._specs[mid] = replace(spec, solver=solver, input_model=input_model or spec.input_model,
                                   engines=engines or spec.engines, task=task or spec.task, hash_view=hash_view or spec.hash_view,
                                   history=history or spec.history, manual=manual or spec.manual)

    def sort_key(self, mid: str) -> tuple[int, str]:
        order = self.order
        return (order.index(mid), "") if mid in self._specs else (len(order), mid)

    # -------------------------------------------------------------- graph
    def deps_of(self, project: Any, mid: str) -> list[str]:
        spec = self._specs.get(mid)
        if spec is None:
            return []
        deps = list(spec.depends_on)
        md = project.modules.get(mid) if project is not None else None
        if spec.dynamic_deps is not None and md is not None:
            for d in spec.dynamic_deps(md.inputs):
                if d not in deps:
                    deps.append(d)
        return deps

    def dependents(self, project: Any, mid: str) -> list[str]:
        """Modules present in the project that depend on `mid`, directly or through others."""
        present = [m for m in self.topo_order(project) if m != mid]
        out: list[str] = []
        reach = {mid}
        for m in present:
            if set(self.deps_of(project, m)) & reach:
                reach.add(m)
                out.append(m)
        return out

    def topo_order(self, project: Any) -> list[str]:
        """Modules present in the project, dependencies first, pipeline order as tie-break."""
        present = sorted(project.modules, key=self.sort_key)
        done: list[str] = []
        state: dict[str, int] = {}

        def visit(m: str, path: tuple[str, ...]) -> None:
            if state.get(m) == 2:
                return
            if state.get(m) == 1:
                raise ModuleError("CYCLE", "module dependencies form a cycle: " + " -> ".join(path + (m,)))
            state[m] = 1
            for d in sorted(self.deps_of(project, m), key=self.sort_key):
                if d in project.modules:
                    visit(d, path + (m,))
            state[m] = 2
            done.append(m)

        for m in present:
            visit(m, ())
        return done
