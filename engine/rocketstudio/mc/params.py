"""MC-01 (T16): the stochastic-input table. Which project quantities a Monte Carlo can disperse, how, and their defaults.

Each parameter lives in one of two spaces:
  scale   a factor around 1 that multiplies the nominal value (thrust, burn time, drag, wind speed, parachute Cd): the
          spread is relative (sd 0.05 = 5 %); custom values are factors
  delta   an amount added to the nominal value, in the parameter's SI unit (structure mass kg, CG m, angles deg, delays s)
and has one of three distributions: normal (sd), uniform (nominal +- half_range) or custom (a table of values with weights,
drawn by its cumulative weights). Some parameters apply per item: the wind per layer or as one value for every layer (mode),
the parachute Cd and delay independently for each device.

The defaults are a starting point a flyer can run at once, labelled "default spread: edit to your data" on the page
(ADR-016 decision 3). Structure mass and CG have no fixed SI default: theirs is relative to the rocket (2 % of the structure's
mass, 0.5 % of the rocket's length) and is resolved against the project when the Monte Carlo runs.

MC-01 names "rail heading" and "launch heading" separately; in our conventions (PLAN 9) the launch heading is the rail's
heading, so they are one parameter (ADR-016 decision 2).
"""

from __future__ import annotations

from typing import Any

# id -> spec. kind: scale | delta; unit: SI unit of the spread (scale: "1", a factor); items: None | "layers" | "devices";
# modes: allowed modes for per-item parameters; default: the default setting.
SPECS: dict[str, dict[str, Any]] = {
    "wind_speed": {"label": "Wind speed", "kind": "scale", "unit": "1", "items": "layers", "modes": ("scale", "per_layer"),
                   "default": {"on": True, "dist": "normal", "sd": 0.2, "mode": "scale"},
                   "help": "every wind layer's speed times a factor: one factor for all layers (scale) or one per layer"},
    "wind_direction": {"label": "Wind direction", "kind": "delta", "unit": "deg", "items": "layers", "modes": ("scale", "per_layer"),
                       "default": {"on": True, "dist": "normal", "sd": 10.0, "mode": "scale"},
                       "help": "degrees added to every layer's direction: one offset for all layers (scale) or one per layer"},
    "thrust_scale": {"label": "Thrust (total impulse)", "kind": "scale", "unit": "1", "items": None,
                     "default": {"on": True, "dist": "normal", "sd": 0.02},
                     "help": "the thrust curve times a factor: total impulse times the factor, the same propellant"},
    "burn_time": {"label": "Burn time", "kind": "scale", "unit": "1", "items": None,
                  "default": {"on": True, "dist": "normal", "sd": 0.03},
                  "help": "the burn stretched by a factor with the thrust divided by it: the same total impulse"},
    "drag_scale": {"label": "Drag", "kind": "scale", "unit": "1", "items": None,
                   "default": {"on": True, "dist": "normal", "sd": 0.05},
                   "help": "both Cd(Mach) tables (power off and on) times a factor"},
    "structure_mass": {"label": "Mass (without motors)", "kind": "delta", "unit": "kg", "items": None,
                       "default": {"on": True, "dist": "normal", "sd": None}, "default_rel": 0.02, "rel_of": "structure mass",
                       "help": "kilograms added to the rocket without its motors; its inertia about its own CG is kept"},
    "structure_cg": {"label": "CG (without motors)", "kind": "delta", "unit": "m", "items": None,
                     "default": {"on": True, "dist": "normal", "sd": None}, "default_rel": 0.005, "rel_of": "rocket length",
                     "help": "metres the CG of the rocket without its motors moves aft (+) or forward (-)"},
    "rail_inclination": {"label": "Rail inclination", "kind": "delta", "unit": "deg", "items": None,
                         "default": {"on": True, "dist": "normal", "sd": 0.5},
                         "help": "degrees added to the rail's inclination (past 90 deg it leans the other way)"},
    "rail_heading": {"label": "Launch heading (rail)", "kind": "delta", "unit": "deg", "items": None,
                     "default": {"on": True, "dist": "normal", "sd": 2.0},
                     "help": "degrees added to the rail's heading, clockwise from North"},
    "fin_cant": {"label": "Fin cant", "kind": "delta", "unit": "deg", "items": None,
                 "default": {"on": False, "dist": "normal", "sd": 0.1},
                 "help": "degrees added to every fin set's cant"},
    "chute_cd": {"label": "Parachute Cd", "kind": "scale", "unit": "1", "items": "devices",
                 "default": {"on": True, "dist": "normal", "sd": 0.05},
                 "help": "each recovery device's drag area times its own factor"},
    "chute_delay": {"label": "Deployment delay", "kind": "delta", "unit": "s", "items": "devices",
                    "default": {"on": True, "dist": "normal", "sd": 0.1},
                    "help": "seconds added to each device's delay (never below 0)"},
}
IDS = tuple(SPECS)
DISTS = ("normal", "uniform", "custom")
CUSTOM_MAX = 200
SCALE_MIN = 1e-3                    # a factor is drawn again (same stream) until it is above this (ADR-016 decision 4)
REDRAW_MAX = 64


def resolve(given: dict | None, nominal: dict) -> list[dict]:
    """Every parameter with its setting in force: the defaults, then what the project gives. `nominal` carries what the
    relative defaults and the page's nominal column need: structure_mass_kg, length_m, and the nominal value of each
    parameter where one exists (thrust impulse, wind levels, rail, devices)."""
    rows = []
    for pid, spec in SPECS.items():
        s = dict(spec["default"])
        g = (given or {}).get(pid)
        if g:
            s.update({k: v for k, v in g.items() if v is not None or k in ("sd", "half_range")})
        if s.get("dist") == "normal" and s.get("sd") is None:
            base = {"structure mass": nominal.get("structure_mass_kg"), "rocket length": nominal.get("length_m")}.get(spec.get("rel_of"))
            s["sd"] = float(spec["default_rel"]) * float(base) if base else 0.0
            s["sd_rule"] = f"{spec['default_rel'] * 100:g} % of the {spec['rel_of']}"
        if s.get("dist") == "uniform" and s.get("half_range") is None:
            s["half_range"] = (s.get("sd") or 0.0) * 3.0 ** 0.5         # the uniform with the same sigma
        if spec["items"] == "layers":
            s.setdefault("mode", "scale")
        rows.append({"id": pid, "label": spec["label"], "kind": spec["kind"], "unit": spec["unit"], "items": spec["items"],
                     "help": spec["help"], "nominal": nominal.get(pid), **s})
    return rows


def spread_text(row: dict) -> str:
    """What the page's spread column says, e.g. "sd 5 %", "+-0.5 deg", "3 values"."""
    rel = row["kind"] == "scale"
    if row["dist"] == "normal":
        return f"sd {row['sd'] * 100:.3g} %" if rel else f"sd {row['sd']:.4g} {row['unit']}"
    if row["dist"] == "uniform":
        return f"+-{row['half_range'] * 100:.3g} %" if rel else f"+-{row['half_range']:.4g} {row['unit']}"
    return f"{len(row.get('values') or [])} values"
