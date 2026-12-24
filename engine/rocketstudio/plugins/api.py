"""FLT-16: what a plugin can do. This text is the reference (Help > Plugins shows HOOKS, `docs/plugins.md` is written from it).

A plugin is one Python file. The module's docstring says what it does (shown in Settings > Plugins). `PARAMS`, a dictionary of plain values,
holds what the user may change per project; the values arrive as `api.params`. Each function named after a hook is called by the flight; the last
argument is always `api`:

    api.params      the parameters: the file's PARAMS with the project's own values over them
    api.memory      a dictionary that is empty at the start of every flight (a failure mode is a flight of its own)
    api.output      the plugin's own folder (pathlib.Path): the only place it can write files to
    api.log(text)   a line in the plugin's log, shown with the result

SI units everywhere. A hook that returns something that is not a finite number, or breaks its rule, stops the flight with an error that
names the plugin and the hook. Several plugins act in the order they are listed. A plugin can import what stands in IMPORTS.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

LOG_LINES = 200
LOG_CHARS = 300
RESULTS_MAX = 50
# what the installed app has for a plugin to import (the build stops when one is missing: app/sidecar/rocketstudio-sidecar.spec)
IMPORTS = ("numpy", "scipy.constants", "scipy.fft", "scipy.integrate", "scipy.interpolate", "scipy.linalg", "scipy.ndimage", "scipy.optimize", "scipy.special", "scipy.stats",
           "array", "bisect", "cmath", "collections", "copy", "csv", "dataclasses", "datetime", "decimal", "enum", "fractions", "functools", "heapq", "io", "itertools", "json", "math", "operator",
           "pathlib", "random", "re", "statistics", "string", "textwrap", "time", "typing")

HOOKS: dict[str, dict[str, Any]] = {
    "air_brakes": {
        "signature": "air_brakes(state, api) -> float", "args": 2, "changes_flight": True, "example": "hold_apogee.py",
        "what": "The wanted deployment of the air brakes, from 0 (closed) to 1 (open), asked at the brakes' own rate. It takes the place of the law on the "
                "Flight page; the drag, the area, the fastest change, the highest Mach and 'closed until burnout' set there still hold.",
        "gives": "state.t (s), altitude (m above ground), altitude_asl, vz, speed (m/s), mach, dynamic_pressure (Pa), deployment (now), and "
                 "state.apogee(deployment): the predicted height above ground when the brakes stay at that deployment (m)."},
    "drag": {
        "signature": "drag(mach, cd, motor_on, api) -> float", "args": 4, "changes_flight": True, "example": "transonic_bump.py",
        "what": "The drag coefficient at one Mach number of the flight's drag table. Called once per table point before the flight, for the table with the motor "
                "off and the one with it on.",
        "gives": "mach, the table's cd, motor_on (True or False). Return the cd to fly, above 0."},
    "thrust": {
        "signature": "thrust(t, force, api) -> float", "args": 3, "changes_flight": True, "example": "cold_motor.py",
        "what": "The thrust at one point of a motor's curve. Called once per point before the flight; the propellant mass stays as it is.",
        "gives": "t (s after ignition), the curve's force (N). Return the force to fly, 0 or more."},
    "wind": {
        "signature": "wind(height, east, north, api) -> (east, north)", "args": 4, "changes_flight": True, "example": "sea_breeze.py",
        "what": "The wind at one height. Called once per height before the flight; between two heights the wind is read linearly.",
        "gives": "height (m above ground), the air's velocity towards east and north (m/s). Return both."},
    "results": {
        "signature": "results(flight, api) -> dict", "args": 2, "changes_flight": False, "example": "energy_report.py",
        "what": "Extra numbers after the flight, shown with its summary; the place to write files into api.output.",
        "gives": "flight.summary (the summary's numbers), flight.events, flight.variables() and flight.series(name) (NumPy arrays; 't' is the time). Return "
                 "{name: number}, {name: (number, unit)} or {name: text}."},
}


class Api:
    __slots__ = ("params", "memory", "output", "_log")

    def __init__(self, params: dict, output: Path, log: Callable[[str], None]):
        self.params, self.memory, self.output, self._log = dict(params), {}, output, log

    def log(self, text: Any) -> None:
        self._log(str(text)[:LOG_CHARS])


class State:
    """What `air_brakes` sees at one step."""
    __slots__ = ("t", "altitude", "altitude_asl", "vz", "speed", "mach", "dynamic_pressure", "deployment", "_top")

    def __init__(self, t: float, altitude: float, altitude_asl: float, vz: float, speed: float, mach: float, q: float, deployment: float,
                 top: Callable[[float], float]):
        self.t, self.altitude, self.altitude_asl, self.vz, self.speed, self.mach = t, altitude, altitude_asl, vz, speed, mach
        self.dynamic_pressure, self.deployment, self._top = q, deployment, top

    def apogee(self, deployment: float) -> float:
        return self._top(min(1.0, max(0.0, float(deployment))))


class Flight:
    """What `results` sees: copies, so nothing it does reaches the result except what it returns."""

    def __init__(self, summary: dict, events: list, series: dict):
        import copy
        self.summary, self.events, self._series = copy.deepcopy(summary), copy.deepcopy(events), series

    def variables(self) -> list[str]:
        return sorted(self._series)

    def series(self, name: str):
        import numpy as np
        if name not in self._series:
            raise KeyError(f"no variable {name!r} in this flight; flight.variables() lists them")
        return np.array(self._series[name], float)
