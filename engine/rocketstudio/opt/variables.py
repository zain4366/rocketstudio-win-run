"""OPT-01, OPT-05 (T30): the numbers of a project that an optimiser may change or a gradient is taken in.

`of_project(project)` lists every numeric input of the modules that the 3-DOF flight is computed from: the rocket's parts, the
project's own solid motor, the launch site and wind, and the flight's own numbers. Counts (fins, tubes, lines), looks, names and
numbers that the app works out itself (an "automatic" radius) are not in it. Each has an id that stays the same while the project is
edited (`design:<part id>:span_m`), the part and parameter in words, the unit kind the page shows it in, and its value.

Beside them are the Monte Carlo's twelve parameters (MC-01) at their nominal values, so that the local sensitivities can be put next
to the Monte Carlo's global ones (MC-04).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

GROUPS = {"design": "Rocket", "solid": "Solid motor", "motor_library": "Motor", "environment": "Site and wind", "flight": "Flight",
          "spread": "Monte Carlo parameter"}

# field (last name of the path) -> (words, unit kind)
WORDS: dict[str, tuple[str, str]] = {
    "length_m": ("Length", "length"), "thickness_m": ("Thickness", "length"), "outer_radius_m": ("Outer radius", "length"),
    "inner_radius_m": ("Inner radius", "length"), "aft_radius_m": ("Aft radius", "length"), "fore_radius_m": ("Fore radius", "length"),
    "shape_param": ("Shape parameter", "ratio"), "root_chord_m": ("Root chord", "length"), "tip_chord_m": ("Tip chord", "length"),
    "sweep_m": ("Sweep", "length"), "span_m": ("Span", "length"), "cant_rad": ("Cant", "angle"), "fillet_radius_m": ("Fillet radius", "length"),
    "mass_kg": ("Mass", "mass"), "diameter_m": ("Diameter", "length"), "cd": ("Drag coefficient", "ratio"), "density": ("Material density", "density"),
    "offset": ("Position", "length"), "packed_length_m": ("Packed length", "length"), "packed_radius_m": ("Packed radius", "length"),
    "radial_position_m": ("Radial position", "length"), "radial_direction_rad": ("Radial direction", "angle"), "line_length_m": ("Line length", "length"),
    "altitude_m": ("Deployment altitude", "altitude"), "delay_s": ("Delay", "time"), "overhang_m": ("Motor overhang", "length"),
    "ignition_delay_s": ("Ignition delay", "time"), "instance_separation_m": ("Spacing", "length"), "cluster_scale": ("Cluster scale", "ratio"),
    "cluster_rotation_rad": ("Cluster rotation", "angle"), "angle_offset_rad": ("Angle around the body", "angle"), "value_m": ("Offset from the body", "length"),
    "strip_length_m": ("Strip length", "length"), "strip_width_m": ("Strip width", "length"), "cord_length_m": ("Cord length", "length"),
    "width_m": ("Width", "length"), "height_m": ("Height", "length"), "nose_length_m": ("Nose length", "length"), "base_fraction": ("Blunt share of the rear", "ratio"),
    "plate_angle_rad": ("Plate angle", "angle"), "frontal_area_m2": ("Frontal area", "area"), "outer_diameter_m": ("Outer diameter", "length"),
    "inner_diameter_m": ("Inner diameter", "length"), "base_height_m": ("Base height", "length"), "flange_height_m": ("Flange height", "length"),
    "screw_height_m": ("Screw height", "length"), "radius": ("Radius", "length"), "length": ("Length", "length"),
    "thickness": ("Thickness", "length"), "height": ("Height", "length"),
    # solid motor
    "density_kg_m3": ("Density", "density"), "combustion_efficiency": ("Combustion efficiency", "ratio"), "core_diameter_m": ("Core diameter", "length"),
    "throat_diameter_m": ("Throat diameter", "length"), "exit_diameter_m": ("Exit diameter", "length"), "half_angle_rad": ("Half angle", "angle"),
    "efficiency": ("Efficiency", "ratio"), "ambient_p_Pa": ("Ambient pressure", "pressure"), "nominal_K": ("Grain temperature", "temperature"),
    "free_volume_m3": ("Free volume", "volume"), "burn_time_s": ("Burn time", "time"), "dry_mass_kg": ("Dry mass", "mass"), "of": ("Oxidizer to fuel ratio", "ratio"),
    "rod_diameter_m": ("Rod diameter", "length"), "support_diameter_m": ("Support diameter", "length"), "Tc_K": ("Chamber temperature", "temperature"),
    "a_m_s_Pa_n": ("Burn-rate coefficient", "ratio"), "n": ("Burn-rate exponent", "ratio"), "sigma_p_per_K": ("Temperature sensitivity", "ratio"),
    # site, wind, flight
    "elevation_m": ("Elevation", "altitude"), "gravity_m_s2": ("Gravity", "acceleration"), "inclination_deg": ("Rail inclination", "angle_deg"),
    "heading_deg": ("Rail heading", "angle_deg"), "height_agl_m": ("Height", "altitude"), "speed_m_s": ("Wind speed", "speed"),
    "from_deg": ("Wind from", "angle_deg"), "factor": ("Drag correction", "ratio"),
    "total_mass_kg": ("Loaded mass", "mass"), "propellant_mass_kg": ("Propellant mass", "mass"),
}
SECTIONS = {"aft_shoulder": "Aft shoulder", "fore_shoulder": "Fore shoulder", "tab": "Fin tab", "material": "", "fillet_material": "Fillet", "line_material": "Lines",
            "deploy": "", "position": "", "motor_mount": "", "separation": "Separation", "radius_offset": "", "nozzle": "Nozzle", "propellant": "Propellant",
            "igniter": "Igniter", "hardware": "Case and hardware", "grain_temperature": "", "case": "Case", "burn_rate": "", "reference": "Propellant", "rail": "", "site": "Site"}
# integers, looks and anything a flight does not read; the hot and cold grains and the case are not part of the nominal flight
SKIP_KEYS = {"appearance", "schema", "schema_version", "fin_count", "instance_count", "line_count", "count", "motors", "deploy_by_config", "cluster_points", "points", "warnings",
             "counts", "delta_K", "more_propellants", "sizing", "losses", "case", "date_utc", "field_boundary_m", "ceiling_agl_m", "latitude_deg", "longitude_deg", "strength_factor",
             "sigma_n", "configurations", "source", "preset", "decals", "separation", "throat_erosion", "rows", "p_min_Pa", "p_max_Pa", "T_ref_K"}
POSITIVE = {"length_m", "outer_radius_m", "aft_radius_m", "fore_radius_m", "root_chord_m", "tip_chord_m", "span_m", "thickness_m", "diameter_m", "outer_diameter_m",
            "core_diameter_m", "throat_diameter_m", "exit_diameter_m", "density_kg_m3", "density", "mass_kg", "strip_length_m", "strip_width_m"}


@dataclass
class Variable:
    id: str
    module: str                     # design | solid | motor_library | environment | flight | spread
    path: tuple                     # in the module's inputs; design: (part id, field, ...)
    value: float
    part: str = ""                  # the part it belongs to, in words
    label: str = ""
    kind: str = "ratio"             # unit kind for the page
    unit: str = "1"
    more: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return f"{self.part}: {self.label}" if self.part else self.label

    def as_dict(self) -> dict:
        return {"id": self.id, "module": self.module, "group": GROUPS[self.module], "part": self.part, "label": self.label, "kind": self.kind, "unit": self.unit,
                "value": self.value}


UNITS = {"length": "m", "altitude": "m", "angle": "rad", "angle_deg": "deg", "mass": "kg", "density": "kg/m3", "time": "s", "pressure": "Pa", "temperature": "K",
         "volume": "m3", "area": "m2", "speed": "m/s", "acceleration": "m/s2", "ratio": "1", "surface_density": "kg/m2", "line_density": "kg/m"}
BY_MATERIAL = {"surface": ("Material weight per area", "surface_density"), "line": ("Material weight per length", "line_density")}


def _number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _leaves(x: Any, path: tuple = ()):
    if isinstance(x, dict):
        for k, v in x.items():
            if k in SKIP_KEYS or k == "children" or k.endswith("_auto"):
                continue
            if x.get(f"{k}_auto") is True:                       # the app works this number out itself
                continue
            yield from _leaves(v, path + (k,))
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            yield from _leaves(v, path + (i,))
    elif _number(x):
        yield path, float(x)


def _words(path: tuple) -> tuple[str, str]:
    last = next((p for p in reversed(path) if isinstance(p, str)), "")
    label, kind = WORDS.get(last, (last.replace("_", " "), "ratio"))
    if "tab" in path:                                            # a fin's tab has a length, a height and a place of its own
        label = {"length": "Length", "height": "Height", "offset": "Position"}.get(last, label)
    for p in path[:-1]:
        s = SECTIONS.get(p) if isinstance(p, str) else None
        if s:
            label = f"{s}, {label[0].lower()}{label[1:]}"
    return label, kind


def _var(module: str, path: tuple, value: float, part: str, key: str) -> Variable:
    label, kind = _words(path)
    return Variable(f"{module}:{key}", module, path, value, part, label, kind, UNITS[kind])


def design_variables(design: dict) -> list[Variable]:
    """Every number of the rocket's parts, front to back."""
    from ..design import model
    names = model.labels(design["rocket"])
    out = []
    quick = design.get("quick") or {}
    if quick.get("enabled"):
        return out
    for c, _ in model.walk(design["rocket"]):
        if c["type"] == "rocket":
            continue
        for path, v in _leaves({k: x for k, x in c.items() if k not in ("id", "type", "name", "children", "overrides")}):
            if path == ("deploy", "altitude_m") and (c.get("deploy") or {}).get("event") != "altitude":
                continue
            if path[-1] == "cd" and c.get("cd_auto", False):
                continue
            if path[-1] == "ignition_delay_s" and v == 0.0:              # with a delay the flight is another one (a staged flight)
                continue
            var = _var("design", (c["id"],) + path, v, names[c["id"]], f"{c['id']}:{'.'.join(map(str, path))}")
            if path[-1] == "density" and (kind := (c.get(path[0]) or {}).get("type")) in BY_MATERIAL:
                words, var.kind = BY_MATERIAL[kind]
                var.label, var.unit = words if path[0] == "material" else f"{SECTIONS.get(path[0]) or 'Material'}, {words[0].lower()}{words[1:]}", UNITS[var.kind]
            out.append(var)
        for k, (words, kind) in {"mass_kg": ("Mass override", "mass"), "cg_m": ("CG override", "length"), "cd": ("Cd override", "ratio")}.items():
            v = (c.get("overrides") or {}).get(k)
            if _number(v):
                out.append(Variable(f"design:{c['id']}:overrides.{k}", "design", (c["id"], "overrides", k), float(v), names[c["id"]], words, kind, UNITS[kind]))
    return link_surface(design, out)


def _surface(design: dict) -> list[list[tuple]]:
    """The radii of the outside that meet at a joint and are equal there, as groups of (part id, field): one number of the rocket
    drawn in several parts. Moving one of them alone would make a step in the airframe, which has another drag from the first
    tenth of a millimetre on, so no derivative."""
    from ..design import model
    groups: list[list[tuple]] = []
    for c, _ in model.walk(design["rocket"]):
        if c["type"] not in model.ASSEMBLY_TYPES + ("rocket",):
            continue
        chain = [k for s in c["children"] for k in ([s] if s["type"] in model.BODY_TYPES else s["children"] if s["type"] == "stage" else []) if k["type"] in model.BODY_TYPES]
        if c["type"] == "stage" and any(p["type"] == "rocket" for p in [design["rocket"]] if c in p["children"]):
            continue                                                         # its bodies are in the rocket's own chain
        for fore, aft in zip(chain, chain[1:]):
            a = (fore["id"], "outer_radius_m" if fore["type"] == "body_tube" else "aft_radius_m")
            b = (aft["id"], {"body_tube": "outer_radius_m", "transition": "fore_radius_m", "nose_cone": "aft_radius_m"}[aft["type"]])
            if fore.get(a[1]) != aft.get(b[1]):
                continue
            hit = [g for g in groups if a in g or b in g]
            merged = [a, b] if not hit else sorted({x for g in hit for x in g} | {a, b}, key=lambda x: x)
            groups = [g for g in groups if g not in hit] + [merged]
    return groups


def link_surface(design: dict, out: list[Variable]) -> list[Variable]:
    drop = set()
    for g in _surface(design):
        vs = [v for v in out if (v.path[0], v.path[-1]) in g and len(v.path) == 2]          # in the rocket's order, the automatic ones left out
        if len(vs) < 2:
            continue
        lead = next((v for v in vs if v.path[1] == "outer_radius_m"), vs[0])
        lead.more["also"] = [v.path for v in vs if v is not lead]
        lead.label, lead.part = "Outer radius", " + ".join(v.part for v in vs)
        drop |= {v.id for v in vs if v is not lead}
    return [v for v in out if v.id not in drop]


def solid_variables(d: dict) -> list[Variable]:
    """The motor's numbers. Grain segments with the same dimensions are one kind of grain: their dimension is one number."""
    out = []
    segs = d.get("segments") or []
    alike: dict[int, list[int]] = {}
    for i, s in enumerate(segs):
        j = next((k for k in alike if segs[k] == s), None)
        alike.setdefault(i if j is None else j, []).append(i)
    for path, v in _leaves(d):
        if path[0] != "segments":
            out.append(_var("solid", path, v, "Solid motor", ".".join(map(str, path))))
            continue
        if path[1] not in alike:
            continue
        label, kind = _words(path[2:])
        same = alike[path[1]]
        part = f"Grain segment {path[1] + 1}" if len(same) == 1 else "Grain segments " + ", ".join(str(i + 1) for i in same)
        more = {"also": [("segments", i) + path[2:] for i in same[1:]]} if len(same) > 1 else {}
        out.append(Variable("solid:" + ".".join(map(str, path)), "solid", path, v, part, label, kind, UNITS[kind], more))
    return out


def environment_variables(e: dict) -> list[Variable]:
    out = []
    for path, v in _leaves(e):
        part = f"Wind level {path[2] + 1}" if path[0] == "wind" else {"rail": "Rail", "site": "Launch site"}.get(path[0], "")
        label, kind = _words(path)
        label = {"Rail inclination": "Inclination", "Rail heading": "Heading", "Site, elevation": "Elevation", "Site, gravity": "Gravity"}.get(label, label)
        out.append(Variable("environment:" + ".".join(map(str, path)), "environment", path, v, part, label, kind, UNITS[kind]))
    return out


def motor_variables(ml: dict) -> list[Variable]:
    """The masses and size of the library motors that the active configuration flies (its curve moves through the Monte Carlo's thrust and burn-time factors)."""
    out = []
    active = ml.get("active") or next((c["id"] for c in ml.get("configurations") or []), None)
    used = [m["motor"] for c in ml.get("configurations") or [] if c["id"] == active for s in c["stages"] for m in s["mounts"]]
    for key, m in (ml.get("motors") or {}).items():
        if key not in used:
            continue
        for k in ("total_mass_kg", "propellant_mass_kg", "length_m", "diameter_m"):
            if _number(m.get(k)):
                label, kind = WORDS[k]
                out.append(Variable(f"motor_library:{key}:{k}", "motor_library", ("motors", key, k), float(m[k]), m.get("designation") or key, label, kind, UNITS[kind]))
    for ic, c in enumerate(ml.get("configurations") or []):
        if c["id"] != active:
            continue
        for i, s in enumerate(c["stages"]):
            for j, m in enumerate(s["mounts"]):
                if _number(m.get("ejection_delay")):
                    out.append(Variable(f"motor_library:{c['id']}:{i}.{j}.ejection_delay", "motor_library", ("configurations", ic, "stages", i, "mounts", j, "ejection_delay"),
                                        float(m["ejection_delay"]), "Motor", "Ejection delay", "time", "s"))
    return out


def flight_variables(f: dict) -> list[Variable]:
    out = []
    drag = f.get("drag") or {}
    if drag.get("source") == "constant" and _number(drag.get("cd")):
        out.append(Variable("flight:drag.cd", "flight", ("drag", "cd"), float(drag["cd"]), "Flight", "Constant drag coefficient", "ratio", "1"))
    c = f.get("drag_calibration") or {}
    if _number(c.get("factor")):
        out.append(Variable("flight:drag_calibration.factor", "flight", ("drag_calibration", "factor"), float(c["factor"]), "Flight", "Drag correction", "ratio", "1"))
    return out


SPREAD_UNITS = {"1": "ratio", "kg": "mass", "m": "length", "deg": "angle_deg", "s": "time"}


def spread_variables(devices: list[dict], has_wind: bool) -> list[Variable]:
    """MC-01's parameters at their nominal: factors at 1, additions at 0. A parameter per device moves every device together."""
    from ..mc.params import SPECS
    out = []
    for pid, spec in SPECS.items():
        if (spec["items"] == "layers" and not has_wind) or (spec["items"] == "devices" and not devices):
            continue
        out.append(Variable(f"spread:{pid}", "spread", (pid,), 1.0 if spec["kind"] == "scale" else 0.0, "", spec["label"], SPREAD_UNITS[spec["unit"]], spec["unit"],
                            {"devices": [d["id"] for d in devices] if spec["items"] == "devices" else None}))
    return out


# ----------------------------------------------------------------------------- reading and writing them

def put(data: dict[str, Any], v: Variable, x: Any) -> None:
    """Writes the value into {module: inputs}, also where the same number stands in other parts; `design` holds a rocket tree whose
    parts have ids."""
    for path in (v.path, *v.more.get("also", ())):
        _put(data, v, path, x)


def _put(data: dict[str, Any], v: Variable, path: tuple, x: Any) -> None:
    if v.module == "spread":
        data.setdefault("spread", {})[v.path[0]] = {d: x for d in v.more["devices"]} if v.more.get("devices") else x
        return
    target = data[v.module]
    if v.module == "design":
        from ..design import model
        target = model.find(target, path[0])
        if target is None:
            raise KeyError(f"no part {path[0]!r} in the rocket")
        path = path[1:]
    for k in path[:-1]:
        if isinstance(target, dict) and not isinstance(target.get(k), (dict, list)):
            target[k] = {}
        target = target[k]
    target[path[-1]] = x


def bounds(v: Variable) -> tuple[float, float]:
    """A first range for the page: half to one and a half times the value (angles and positions: around it), never below zero for a size."""
    x = v.value
    if v.path[-1] == "cant_rad":
        return x - 0.0349066, x + 0.0349066
    if v.kind in ("angle", "angle_deg"):
        w = 10.0 if v.kind == "angle_deg" else 0.1745329
        lo, hi = x - w, x + w
        if v.path[-1] == "inclination_deg":
            lo, hi = max(lo, 60.0), 90.0
        return lo, hi
    if v.path[-1] == "offset":
        return x - 0.05, x + 0.05
    if x == 0.0:
        return 0.0, {"mass": 0.5, "length": 0.1, "altitude": 300.0, "time": 5.0}.get(v.kind, 1.0)
    lo, hi = sorted((0.5 * x, 1.5 * x))
    return lo, max(1.0, x) if v.path[-1] == "shape_param" else hi


def snapshot(project: Any) -> dict[str, Any]:
    """{module: complete inputs} that the flight of the project is computed from, defaults filled in, parts with their ids."""
    from .chain import complete_inputs
    return complete_inputs(project)


def of_project(data: dict[str, Any], devices: list[dict] | None = None) -> list[Variable]:
    """Every variable of `complete_inputs`' answer."""
    out = design_variables(data["design"])
    if data.get("solid"):
        out += solid_variables(data["solid"])
    out += motor_variables(data["motor_library"])
    out += environment_variables(data["environment"])
    out += flight_variables(data["flight"])
    out += spread_variables(devices or [], bool(data["environment"]["wind"]["levels"]))
    return out


def with_values(data: dict[str, Any], variables: list[Variable], xs: list[Any]) -> dict[str, Any]:
    out = copy.deepcopy(data)
    for v, x in zip(variables, xs):
        put(out, v, x)
    return out
