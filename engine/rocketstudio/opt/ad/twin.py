"""OPT-05 (T30, ADR-033): the differentiated twin of RocketStudio's solvers.

A `World` runs the code of the production modules a second time, from the same compiled code, with three names changed: `float`,
`math` and `numpy` are the stand-ins of `rocketstudio.opt.ad.shims`, which take numbers that carry derivatives. Nothing is copied or
rewritten by hand, so the twin cannot drift away from the production code, and the production modules themselves are not touched:
they keep their floats, their speed and their results.

What is not run twice (`SHARED`) is code that no input's derivative passes through, or that gets its derivative another way
(thermochemistry, see `rocketstudio.opt.ad.rules`). A few functions of the twin are replaced (`rules.OVERRIDES`): an iteration that
ends on a tolerance (a root found by bisection, an adaptive ODE solver) has a value but no useful derivative of its own steps, so its
result is given the derivative of the equation that it solves.
"""

from __future__ import annotations

import builtins
import functools
import importlib
import importlib.util
import sys
import types
from typing import Any

from . import shims

REAL = "rocketstudio"
# prefixes (below rocketstudio.) that the twin takes from production as they are
SHARED = ("core", "io", "plugins", "propellants", "api", "opt", "thermo", "examples", "help", "reports", "cfd_host", "aero.openfoam")


def _shared(rel: str) -> bool:
    return any(rel == s or rel.startswith(s + ".") for s in SHARED)


class _Anything:
    """Stands for pydantic's names: input models are not needed in the twin (it gets validated inputs)."""

    def __init__(self, *a, **kw):
        pass

    def __init_subclass__(cls, **kw):
        pass

    def __class_getitem__(cls, item):
        return cls

    @classmethod
    def model_validate(cls, x, **kw):
        return x                                             # validated before it came here (rocketstudio.opt.chain)


def _pydantic() -> types.ModuleType:
    m = types.ModuleType("pydantic")

    def decorator(*a, **kw):
        return a[0] if len(a) == 1 and callable(a[0]) and not kw else (lambda f: f)
    for n in ("field_validator", "model_validator", "field_serializer", "model_serializer", "validator", "root_validator", "computed_field"):
        setattr(m, n, decorator)
    m.BaseModel = _Anything
    m.ConfigDict = dict
    m.Field = lambda default=None, **kw: default
    m.ValidationError = importlib.import_module("pydantic").ValidationError
    m.__getattr__ = lambda name: _Anything
    return m


def _functools() -> types.ModuleType:
    """A result kept by argument value would come back with another call's derivatives."""
    m = types.ModuleType("functools")
    m.__dict__.update({k: v for k, v in vars(functools).items() if not k.startswith("__")})
    m.cache = lambda f: f
    m.lru_cache = lambda *a, **kw: a[0] if len(a) == 1 and callable(a[0]) else (lambda f: f)
    return m


class World:
    """One set of twin modules for one kind of number. `get("flight.module")` gives the twin of rocketstudio.flight.module."""

    def __init__(self, kit: Any = None, overrides: dict | None = None, shared: tuple[str, ...] = ()):
        kit = shims.DualKit() if kit is None else kit
        self.kit = kit
        self.name = f"{REAL}<{kit.name}>"
        self.modules: dict[str, types.ModuleType] = {}
        self.float = shims.float_class(kit)
        self.math = getattr(kit, "math", None) or shims.MathShim(kit)
        self.np = shims.NumpyShim(kit, self.float)
        self._shared = tuple(shared)
        if overrides is None:
            from .rules import OVERRIDES
            overrides = OVERRIDES
        self.overrides = overrides
        self._std = {"math": self.math, "numpy": self.np, "pydantic": _pydantic(), "functools": _functools()}
        b = dict(vars(builtins))
        b.update(__import__=self._import, float=self.float)
        self.builtins = b

    def shared(self, rel: str) -> bool:
        return _shared(rel) or any(rel == s or rel.startswith(s + ".") for s in self._shared)

    # ---- loading
    def get(self, rel: str) -> types.ModuleType:
        """The twin module of rocketstudio.<rel>, or the production module where it is shared."""
        if rel and self.shared(rel):
            return importlib.import_module(f"{REAL}.{rel}")
        if rel in self.modules:
            return self.modules[rel]
        real = f"{REAL}.{rel}" if rel else REAL
        spec = importlib.util.find_spec(real)
        if spec is None:
            raise ModuleNotFoundError(f"No module named {real!r}", name=real)
        is_pkg = spec.submodule_search_locations is not None
        m = types.ModuleType(self.name + ("." + rel if rel else ""))
        m.__file__ = spec.origin
        m.__package__ = m.__name__ if is_pkg else m.__name__.rpartition(".")[0]
        m.__dict__["__builtins__"] = self.builtins
        self.modules[rel] = m
        sys.modules[m.__name__] = m                                          # dataclasses look their module up by its name
        try:
            code = spec.loader.get_code(real)
            if code is not None:
                exec(code, m.__dict__)                                       # noqa: S102  (our own compiled module)
            for patch in self.overrides.get(rel, ()):
                patch(self, m)
        except BaseException:
            self.modules.pop(rel, None)
            sys.modules.pop(m.__name__, None)
            raise
        if rel:
            parent, _, leaf = rel.rpartition(".")
            setattr(self.get(parent), leaf, m)
        return m

    def _rel(self, name: str) -> str | None:
        """'flight.module' for the twin's or production's name of that module; None for anything else."""
        for top in (self.name, REAL):
            if name == top:
                return ""
            if name.startswith(top + "."):
                return name[len(top) + 1:]
        return None

    def _import(self, name, globals=None, locals=None, fromlist=(), level=0):
        if level:
            base = (globals or {}).get("__package__") or ""
            for _ in range(level - 1):
                base = base.rpartition(".")[0]
            full = f"{base}.{name}" if name else base
        else:
            full = name
        rel = self._rel(full)
        if rel is None:
            if not level and name in self._std:
                return self._std[name]
            if not level and name == "scipy.integrate" and fromlist:
                from .rules import integrate_shim
                return integrate_shim(self)
            if not level and name.startswith("numpy.") and not name.startswith("numpy._core"):       # numpy's own C code imports numpy._core through here
                raise ImportError(f"{name} is not available in the differentiated twin")
            return builtins.__import__(name, globals, locals, fromlist, level)
        m = self.get(rel)
        if fromlist:
            for f in fromlist:
                if f != "*" and not hasattr(m, f):
                    try:
                        sub = self.get(f"{rel}.{f}" if rel else f)
                    except ModuleNotFoundError as exc:
                        if exc.name != f"{REAL}.{rel}.{f}" and exc.name != f"{REAL}.{f}":
                            raise
                        raise ImportError(f"cannot import name {f!r} from {full!r}") from None
                    if not hasattr(m, f):
                        setattr(m, f, sub)
            return m
        return self.get("")


_world: World | None = None


def world() -> World:
    """The process's twin with derivatives (built once: about 0.3 s)."""
    global _world
    if _world is None:
        _world = World()
    return _world


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
