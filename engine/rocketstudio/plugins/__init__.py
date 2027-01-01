"""FLT-16 (T25, ADR-025): Python plugins that change a flight.

A plugin is one `.py` file in the user's plugins folder with one or more hook functions (rocketstudio.plugins.api.HOOKS). Off by default; run
only when the user has trusted exactly these bytes (trust.py); flown in a worker process of its own with a guard and a time limit (guard.py,
host.py; api/t25.py starts the worker). Python cannot be fully sandboxed: a plugin runs with the user's rights.

    active()          the plugins of the flight being flown in this process, or None
    mark(p)           "modified by plugin <name> <first 12 digits of the hash>"
    marks_of(values)  the marks a result carries ([] without plugins)
"""

from __future__ import annotations

from typing import Any

HASH_DIGITS = 12

_ACTIVE: Any = None


class PluginError(Exception):
    """Error with the sidecar's shape."""

    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = "plugins"):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": self.why, "fix": self.fix, "field": self.field}


def active() -> Any:
    return _ACTIVE


def _set_active(host: Any) -> None:
    global _ACTIVE
    _ACTIVE = host


def mark(p: dict) -> str:
    return f"modified by plugin {p.get('name')} {str(p.get('sha256') or '')[:HASH_DIGITS]}"


def marks_of(values: Any) -> list[str]:
    """The marks of a result: its own plugins', or those of the flight it was computed from."""
    rows = values.get("plugins") if isinstance(values, dict) else None
    return [mark(p) for p in rows or [] if isinstance(p, dict) and p.get("name")]


def flying(rows: list):
    """The context a flight with plugins is flown in (host.flying), loaded only when a flight names plugins."""
    from .host import flying as f
    return f(rows)


def flying_run(rows: list, seed: int):
    """The context one run of a Monte Carlo with plugins is flown in (host.flying_run)."""
    from .host import flying_run as f
    return f(rows, seed)


def refuse_outside(inputs: Any, what: str) -> None:
    """Called where a flight is flown: a flight that names plugins never flies without them, silently or not."""
    if getattr(inputs, "plugins", None) and _ACTIVE is None:
        raise PluginError("PLUGINS_NOT_HERE", f"{what} does not fly plugins", "this flight's inputs name plugins, and they run only in the flight itself (6-DOF)",
                          "take the plugins out of the flight's inputs for this")
