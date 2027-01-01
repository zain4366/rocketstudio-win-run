"""DES-01: the rocket component tree (data model, SI units, x from the nose tip, positive aft).

A design is plain JSON (it lives in a project as modules.design.inputs):

    {"schema": 1, "rocket": <component>, "configurations": [...], "source": {...}}

Every component is {"id", "type", "name", "children": [...], <fields of its type>}. Fields and their
defaults are listed in FIELDS below; `normalize` fills defaults and refuses wrong types or values
with a DesignError naming the component and the field. Values that OpenRocket calls "automatic"
(a radius that follows the neighbour or the parent) are stored as the number last resolved plus a
flag "<field>_auto": true, and are resolved again on every computation (placement.resolve_auto).

Positions: body components (nose cone, body tube, transition) inside a stage, pod set or booster
follow one another ("after"). Every other component sits inside its parent at
{"method": "top" | "middle" | "bottom" | "absolute", "offset": m}: top = its front at the parent's
front + offset; bottom = its aft end at the parent's aft end + offset; middle = centres aligned +
offset; absolute = its front at offset from the nose tip. Fins use their root chord as length.

Component types (DES-01): rocket, stage, booster (parallel stage, strap-on / drop-off), pod_set,
nose_cone, body_tube, transition (also tail cone), inner_tube (motor mount, clusters), tube_coupler,
centering_ring, bulkhead, engine_block, launch_lug, rail_button, add_on (AER-13, T22: camera shroud, rail
guide, raceway, bracket or fairing on the outside of the body), trapezoid_fins, elliptical_fins,
freeform_fins, tube_fins, parachute, streamer, shock_cord, mass_component. Fins may be children of
body tubes, nose cones and transitions.
"""

from __future__ import annotations

import copy
import math
import uuid
from typing import Any

SCHEMA = 1


class DesignError(ValueError):
    def __init__(self, code: str, message: str, component: str = "", field: str = "", fix: str = ""):
        super().__init__(message)
        self.code, self.message, self.component, self.field, self.fix = code, message, component, field, fix

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "why": "", "fix": self.fix,
                "field": f"{self.component}.{self.field}".strip(".")}


POSITION_METHODS = ("after", "top", "middle", "bottom", "absolute")
SHAPE_NAMES = ("conical", "ogive", "ellipsoid", "power", "parabolic", "haack")
CROSS_SECTIONS = ("square", "rounded", "airfoil", "bevelled")          # bevelled (T32a): a flat plate with both edges ground sharp over bevel_length_m
CLUSTERS = ("single", "double", "3-row", "3-ring", "4-line", "4-ring", "5-ring", "6-row", "6-ring", "7-ring",
            "8-ring", "9-ring", "custom")
CLUSTER_POINTS_MAX = 19                 # DES-07 (T24): tubes of a custom pattern
# T14 (ADR-014 decision 4): "launch" is a timer from lift-off (deploys at the delay); "accelerometer" an altimeter that
# integrates its single-axis accelerometer and deploys when that velocity reaches zero (+ delay)
DEPLOY_EVENTS = ("ejection", "apogee", "altitude", "launch", "accelerometer", "lowerstageseparation", "never")
SEPARATION_EVENTS = ("upperignition", "ignition", "burnout", "ejection", "launch", "never")       # T23: rocketstudio.flight.staging flies these
IGNITION_EVENTS = ("automatic", "launch", "ejection", "burnout", "never")
RADIUS_METHODS = ("surface", "relative", "coaxial", "absolute")
MASS_KINDS = ("masscomponent", "altimeter", "flightcomputer", "deploymentcharge", "tracker", "payload",
              "recoveryhardware", "battery")

ADDON_KINDS = ("camera_shroud", "rail_guide", "raceway", "bracket", "fairing")          # AER-13 (T22)

MATERIAL = {"name": "", "type": "bulk", "density": 0.0, "source": ""}
OVERRIDES = {"mass_kg": None, "mass_subtree": False, "cg_m": None, "cg_subtree": False, "cd": None, "cd_subtree": False}
POSITION = {"method": "top", "offset": 0.0}
SHOULDER = {"radius": 0.0, "length": 0.0, "thickness": 0.0, "capped": False}
DEPLOY = {"event": "ejection", "altitude_m": 200.0, "delay_s": 0.0}
TAB = {"height": 0.0, "length": 0.0, "position": {"method": "middle", "offset": 0.0}}
MOTOR_MOUNT = {"overhang_m": 0.0, "ignition_event": "automatic", "ignition_delay_s": 0.0, "motors": {}}

_INNER = {"position": POSITION, "instance_count": 1, "instance_separation_m": 0.0, "radial_position_m": 0.0,
          "radial_direction_rad": 0.0}
_RECOVERY = {"position": POSITION, "packed_length_m": 0.0, "packed_radius_m": 0.0, "packed_radius_auto": False, "radial_position_m": 0.0,
             "radial_direction_rad": 0.0}
_FINS = {"position": {"method": "bottom", "offset": 0.0}, "fin_count": 3, "thickness_m": 0.003, "cross_section": "square",
         "airfoil": None, "cant_rad": 0.0, "angle_offset_rad": 0.0, "tab": TAB, "fillet_radius_m": 0.0,
         "fillet_material": MATERIAL, "material": MATERIAL, "finish": "normal", "instance_count": 1}

FIELDS: dict[str, dict[str, Any]] = {
    "rocket": {"designer": "", "revision": "", "reference": {"type": "maximum", "length_m": 0.0}},
    "stage": {"separation": {"event": "upperignition", "delay_s": 0.0}},
    "booster": {"position": {"method": "top", "offset": 0.0}, "instance_count": 2, "radius_offset": {"method": "surface", "value_m": 0.0},
                "angle_offset_rad": 0.0, "separation": {"event": "burnout", "delay_s": 0.0}},
    "pod_set": {"position": {"method": "top", "offset": 0.0}, "instance_count": 2, "radius_offset": {"method": "surface", "value_m": 0.0},
                "angle_offset_rad": 0.0},
    "nose_cone": {"length_m": 0.1, "shape": "ogive", "shape_param": 1.0, "aft_radius_m": 0.0125, "aft_radius_auto": False,
                  "thickness_m": 0.002, "filled": False, "aft_shoulder": SHOULDER, "flipped": False, "clipped": True,
                  "material": MATERIAL, "finish": "normal"},
    "transition": {"length_m": 0.05, "shape": "conical", "shape_param": 0.0, "clipped": True, "fore_radius_m": 0.0125,
                   "fore_radius_auto": False, "aft_radius_m": 0.01, "aft_radius_auto": False, "thickness_m": 0.002,
                   "filled": False, "fore_shoulder": SHOULDER, "aft_shoulder": SHOULDER, "material": MATERIAL, "finish": "normal"},
    "body_tube": {"length_m": 0.3, "outer_radius_m": 0.0125, "outer_radius_auto": False, "thickness_m": 0.0005,
                  "filled": False, "motor_mount": None, "material": MATERIAL, "finish": "normal"},
    "inner_tube": {**_INNER, "length_m": 0.075, "outer_radius_m": 0.0095, "thickness_m": 0.0005, "cluster": "single",
                   "cluster_scale": 1.0, "cluster_rotation_rad": 0.0, "motor_mount": None, "material": MATERIAL},
    "tube_coupler": {**_INNER, "length_m": 0.06, "outer_radius_m": 0.012, "outer_radius_auto": True, "thickness_m": 0.0005,
                     "material": MATERIAL},
    "centering_ring": {**_INNER, "length_m": 0.002, "outer_radius_m": 0.012, "outer_radius_auto": True,
                       "inner_radius_m": 0.0, "inner_radius_auto": True, "material": MATERIAL},
    "bulkhead": {**_INNER, "length_m": 0.002, "outer_radius_m": 0.012, "outer_radius_auto": True, "material": MATERIAL},
    "engine_block": {**_INNER, "length_m": 0.005, "outer_radius_m": 0.009, "outer_radius_auto": True, "thickness_m": 0.003,
                     "material": MATERIAL},
    "launch_lug": {**_INNER, "length_m": 0.035, "outer_radius_m": 0.0035, "thickness_m": 0.001, "angle_offset_rad": 0.0,
                   "material": MATERIAL, "finish": "normal"},
    "rail_button": {**_INNER, "outer_diameter_m": 0.0097, "inner_diameter_m": 0.008, "height_m": 0.0097,
                    "base_height_m": 0.002, "flange_height_m": 0.002, "screw_height_m": 0.0, "angle_offset_rad": 0.0,
                    "material": MATERIAL, "finish": "normal"},
    # AER-13 (T22): a part standing on the body; height_m is what stands out of it, frontal_area_m2 0 = from width and height,
    # base_fraction the blunt share of a camera shroud's rear, plate_angle_rad a bracket's angle to the flow
    "add_on": {"position": POSITION, "instance_count": 1, "instance_separation_m": 0.0, "addon_kind": "camera_shroud",
               "length_m": 0.06, "width_m": 0.02, "height_m": 0.015, "nose_length_m": 0.03, "base_fraction": 1.0,
               "plate_angle_rad": math.pi / 2, "frontal_area_m2": 0.0, "mass_kg": 0.0, "angle_offset_rad": 0.0, "finish": "normal"},
    "trapezoid_fins": {**_FINS, "root_chord_m": 0.05, "tip_chord_m": 0.025, "sweep_m": 0.025, "span_m": 0.03},
    "elliptical_fins": {**_FINS, "root_chord_m": 0.05, "span_m": 0.03},
    "freeform_fins": {**_FINS, "points": [[0.0, 0.0], [0.025, 0.05], [0.075, 0.05], [0.05, 0.0]]},
    "tube_fins": {"position": {"method": "bottom", "offset": 0.0}, "fin_count": 6, "length_m": 0.06, "outer_radius_m": 0.01,
                  "outer_radius_auto": False, "thickness_m": 0.0005, "angle_offset_rad": 0.0, "material": MATERIAL,
                  "finish": "normal", "instance_count": 1},
    "parachute": {**_RECOVERY, "diameter_m": 0.3, "cd": 0.8, "cd_auto": True, "material": MATERIAL, "line_count": 6,
                  "line_length_m": 0.3, "line_material": MATERIAL, "deploy": DEPLOY, "deploy_by_config": {}},
    "streamer": {**_RECOVERY, "strip_length_m": 0.5, "strip_width_m": 0.05, "cd": 0.0, "cd_auto": True, "material": MATERIAL,
                 "deploy": DEPLOY, "deploy_by_config": {}},
    "shock_cord": {**_RECOVERY, "cord_length_m": 0.4, "material": MATERIAL},
    "mass_component": {**_RECOVERY, "mass_kg": 0.0, "kind": "masscomponent"},
}

BODY_TYPES = ("nose_cone", "transition", "body_tube")
ASSEMBLY_TYPES = ("stage", "booster", "pod_set")
FIN_TYPES = ("trapezoid_fins", "elliptical_fins", "freeform_fins", "tube_fins")
RECOVERY_TYPES = ("parachute", "streamer")
PACKED_TYPES = ("parachute", "streamer", "shock_cord", "mass_component")
# hidden: left out of the 2-D views (UX-RD1 eye icon; still in every computation); locked: refuses edits (UX-RD1 lock
# icon) until unlocked. Both are design data, so they are saved and undone like any other edit (T13, ADR-013).
# appearance (UX-RD6, DES-08 2-D): colour "#rrggbb" ("" = the domain colour of the part's kind) and opacity 0..1 in the
# views. T24 (DES-08, 3-D) adds optional entries, stored only when given, so a design without them keeps its bytes:
#   color2          the second colour of a pattern ("#rrggbb")
#   texture         a surface pattern of TEXTURES, drawn by the page; texture_size_m its repeat length
#   sides           fins: {"left": "#rrggbb", "right": "#rrggbb"}, one or both faces in their own colour
#   decals          up to DECALS_MAX pictures or words on the outside, see _decal
APPEARANCE = {"color": "", "opacity": 1.0}
TEXTURES = ("none", "metal", "carbon", "wood", "cardboard", "rings", "stripes", "checker", "spiral")
DECALS_MAX = 8
DECAL_IMAGE_MAX = 280_000               # characters of a data URL, about 200 kB of picture
DECAL_TEXT_MAX = 48
COMMON = {"name": "", "children": [], "overrides": OVERRIDES, "comment": "", "preset": None, "hidden": False, "locked": False,
          "appearance": APPEARANCE}

# where each type may sit (parent types); DES-01 nesting rules
PARENTS: dict[str, tuple[str, ...]] = {
    "stage": ("rocket",), "booster": ("stage", "body_tube", "nose_cone", "transition", "inner_tube"), "pod_set": ("body_tube", "nose_cone", "transition", "stage", "inner_tube"),
    **{t: ("stage", "booster", "pod_set") for t in BODY_TYPES},
}
_INSIDE = ("body_tube", "inner_tube", "tube_coupler", "nose_cone", "transition")
for _t in ("inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block", *PACKED_TYPES):
    PARENTS[_t] = _INSIDE
for _t in ("launch_lug", "rail_button", "add_on", "trapezoid_fins", "elliptical_fins", "freeform_fins", "tube_fins"):
    PARENTS[_t] = ("body_tube", "nose_cone", "transition", "inner_tube")


def new_id() -> str:
    return str(uuid.uuid4())


_ATOMIC = (str, int, float, bool, type(None))


def clone(value: Any) -> Any:
    """A deep copy of a design tree (dicts, lists, tuples, scalars): equal to copy.deepcopy for this JSON-shaped
    data, about ten times faster (the live path copies the rocket on every edit; ADR-013 decision 20). Anything
    else falls back to copy.deepcopy."""
    t = type(value)
    if t is dict:
        return {k: clone(v) for k, v in value.items()}
    if t is list:
        return [clone(v) for v in value]
    if t in _ATOMIC:
        return value
    if t is tuple:
        return tuple(clone(v) for v in value)
    return copy.deepcopy(value)


def _merge(default, value, where: str, field: str):
    if isinstance(default, dict):
        if value is None:
            return copy.deepcopy(default)
        if not isinstance(value, dict):
            raise DesignError("BAD_FIELD", f"{where}: {field} must be an object", where, field)
        out = {k: _merge(v, value.get(k, v), where, f"{field}.{k}") for k, v in default.items()}
        for k, v in value.items():
            if k not in out:
                out[k] = copy.deepcopy(v)
        return out
    if value is None:
        return copy.deepcopy(default)
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise DesignError("BAD_FIELD", f"{where}: {field} must be true or false", where, field)
        return value
    if isinstance(default, (int, float)) and not isinstance(default, bool):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise DesignError("BAD_FIELD", f"{where}: {field} must be a finite number", where, field)
        return int(value) if isinstance(default, int) and float(value).is_integer() and "count" in field else float(value)
    return copy.deepcopy(value)


def _color(v: Any) -> bool:
    return isinstance(v, str) and len(v) == 7 and v[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in v[1:])


def _within(v: Any, lo: float, hi: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi


def _decal(d: Any, i: int, bad) -> dict:
    """DES-08 (T24): one decal: {kind "text" | "image", text, image (a PNG or JPEG data URL), color, at 0..1 (along the part, the
    middle of the decal), out 0..1 (fins: along the span), angle_rad (round the body), size_m (its height), turn_rad, side}."""
    if not isinstance(d, dict) or d.get("kind") not in ("text", "image"):
        bad(f"decal {i + 1} must be a text or an image")
    out: dict[str, Any] = {"kind": d["kind"]}
    if d["kind"] == "text":
        t = d.get("text")
        if not isinstance(t, str) or not 0 < len(t) <= DECAL_TEXT_MAX or not t.isprintable():
            bad(f"decal {i + 1} needs 1 to {DECAL_TEXT_MAX} characters of text")
        out["text"] = t
    else:
        im = d.get("image")
        if not isinstance(im, str) or not im.startswith(("data:image/png;base64,", "data:image/jpeg;base64,")):
            bad(f"decal {i + 1} needs a PNG or JPEG picture")
        if len(im) > DECAL_IMAGE_MAX:
            bad(f"the picture of decal {i + 1} is too large (at most about 200 kB)")
        if not all(ch.isalnum() or ch in "+/=" for ch in im.split(",", 1)[1]) or not im.isascii():
            bad(f"the picture of decal {i + 1} is not readable")
        out["image"] = im
        name = d.get("name")
        if isinstance(name, str) and name:
            out["name"] = name[:80]
    col = d.get("color", "")
    if col and not _color(col):
        bad(f"decal {i + 1}: the colour must be #rrggbb")
    out["color"] = col or ""
    for k, dflt, lo, hi in (("at", 0.5, 0.0, 1.0), ("out", 0.5, 0.0, 1.0), ("angle_rad", 0.0, -2 * math.pi, 2 * math.pi),
                            ("size_m", 0.02, 0.001, 2.0), ("turn_rad", 0.0, -2 * math.pi, 2 * math.pi)):
        v = d.get(k, dflt)
        if not _within(v, lo, hi):
            bad(f"decal {i + 1}: {k} must be between {lo:g} and {hi:g}")
        out[k] = float(v)
    out["side"] = d.get("side", "both")
    if out["side"] not in ("both", "left", "right"):
        bad(f"decal {i + 1}: side must be both, left or right")
    return out


def _appearance(ap: dict, t: str, name: str) -> dict:
    """UX-RD6, DES-08: the checked appearance; the entries of T24 only when given."""
    def bad(why: str):
        raise DesignError("BAD_FIELD", f"{name}: {why}", name, "appearance")
    if not (isinstance(ap.get("color"), str) and (ap["color"] == "" or _color(ap["color"]))) or not 0.0 <= ap.get("opacity", 1.0) <= 1.0:
        bad("appearance needs a colour #rrggbb (or none) and an opacity 0 to 1")
    out = {"color": ap["color"], "opacity": ap["opacity"]}
    if ap.get("color2"):
        if not _color(ap["color2"]):
            bad("the second colour must be #rrggbb")
        out["color2"] = ap["color2"]
    if ap.get("texture") not in (None, "", "none"):
        if ap["texture"] not in TEXTURES:
            bad(f"unknown surface pattern {str(ap['texture'])[:20]!r}")
        out["texture"] = ap["texture"]
    if ap.get("texture_size_m") is not None:
        if not _within(ap["texture_size_m"], 0.0005, 2.0):
            bad("the pattern size must be between 0.5 mm and 2 m")
        out["texture_size_m"] = float(ap["texture_size_m"])
    sides = ap.get("sides")
    if sides:
        if t not in ("trapezoid_fins", "elliptical_fins", "freeform_fins"):
            bad("only fins have a left and a right side")
        if not isinstance(sides, dict) or any(k not in ("left", "right") or not (v in ("", None) or _color(v)) for k, v in sides.items()):
            bad("the fin sides need colours #rrggbb")
        kept = {k: sides[k] for k in ("left", "right") if sides.get(k)}
        if kept:
            out["sides"] = kept
    decals = ap.get("decals")
    if decals:
        if not isinstance(decals, list) or len(decals) > DECALS_MAX:
            bad(f"at most {DECALS_MAX} decals on one part")
        out["decals"] = [_decal(d, i, bad) for i, d in enumerate(decals)]
    return out


def _cluster_points(pts: Any, name: str) -> list[list[float]]:
    """DES-07 (T24): the tube centres [y, z] (m) of a custom pattern, about the place where a single tube would sit."""
    if not (isinstance(pts, list) and 1 <= len(pts) <= CLUSTER_POINTS_MAX and
            all(isinstance(p, (list, tuple)) and len(p) == 2 and all(_within(v, -10.0, 10.0) for v in p) for p in pts)):
        raise DesignError("BAD_FIELD", f"{name}: a custom cluster needs 1 to {CLUSTER_POINTS_MAX} tube centres [y, z]", name, "cluster_points")
    return [[float(a), float(b)] for a, b in pts]


NONNEG = ("length_m", "thickness_m", "outer_radius_m", "inner_radius_m", "aft_radius_m", "fore_radius_m", "root_chord_m",
          "tip_chord_m", "span_m", "diameter_m", "line_length_m", "cord_length_m", "strip_length_m", "strip_width_m",
          "packed_length_m", "packed_radius_m", "mass_kg", "fillet_radius_m", "instance_separation_m", "outer_diameter_m",
          "inner_diameter_m", "height_m", "base_height_m", "flange_height_m", "screw_height_m", "overhang_m",
          "width_m", "nose_length_m", "frontal_area_m2")


def normalize(comp: dict, parent_type: str | None = None, seen: set | None = None) -> dict:
    """DES-01: a copy of `comp` (and its children) with every field present, types and ranges checked."""
    seen = set() if seen is None else seen
    if not isinstance(comp, dict):
        raise DesignError("BAD_COMPONENT", "a component must be an object")
    t = comp.get("type")
    if t not in FIELDS:
        raise DesignError("UNKNOWN_TYPE", f"unknown component type {t!r}", str(comp.get("name", "")), "type")
    name = str(comp.get("name") or t)
    if parent_type is not None and parent_type not in PARENTS.get(t, ()):
        raise DesignError("BAD_PARENT", f"{name}: a {t} cannot sit in a {parent_type}", name, "type",
                          fix=f"put it in one of: {', '.join(PARENTS.get(t, ()))}")
    cid = str(comp.get("id") or new_id())
    if cid in seen:
        raise DesignError("DUPLICATE_ID", f"{name}: id {cid} used twice", name, "id")
    seen.add(cid)
    out: dict[str, Any] = {"id": cid, "type": t}
    for k, d in {**COMMON, **FIELDS[t]}.items():
        if k == "children":
            continue
        if d is None:
            out[k] = copy.deepcopy(comp.get(k))
        else:
            out[k] = _merge(d, comp.get(k), name, k)
    out["name"] = name
    for k in NONNEG:
        if k in out and out[k] is not None and out[k] < 0:
            raise DesignError("NEGATIVE", f"{name}: {k} must not be negative", name, k)
    for k in ("fin_count", "instance_count", "line_count"):
        if k in out and (not isinstance(out[k], (int, float)) or out[k] < (1 if k != "line_count" else 0) or out[k] > 64):
            raise DesignError("BAD_COUNT", f"{name}: {k} must be 1 to 64", name, k)
        if k in out:
            out[k] = int(out[k])
    out["appearance"] = _appearance(out["appearance"], t, name)
    if "position" in out and out["position"].get("method") not in POSITION_METHODS:
        raise DesignError("BAD_FIELD", f"{name}: position method {out['position'].get('method')!r}", name, "position")
    if "shape" in out and out["shape"] not in SHAPE_NAMES:
        raise DesignError("BAD_FIELD", f"{name}: shape {out['shape']!r}", name, "shape")
    if "cross_section" in out and out["cross_section"] not in CROSS_SECTIONS:
        raise DesignError("BAD_FIELD", f"{name}: cross-section {out['cross_section']!r}", name, "cross_section")
    if out.get("cross_section") == "bevelled":                  # T32a: kept only where it is used, so older projects keep their bytes
        b = comp.get("bevel_length_m")
        if b is not None and not _within(b, 0.0, 10.0):
            raise DesignError("BAD_FIELD", f"{name}: the bevel's length must be 0 (automatic) or more", name, "bevel_length_m")
        out["bevel_length_m"] = float(b or 0.0)
    if "cluster" in out and out["cluster"] not in CLUSTERS:
        raise DesignError("BAD_FIELD", f"{name}: cluster {out['cluster']!r}", name, "cluster")
    if out.get("cluster") == "custom":
        out["cluster_points"] = _cluster_points(comp.get("cluster_points"), name)
    if t == "add_on":
        if out["addon_kind"] not in ADDON_KINDS:
            raise DesignError("BAD_FIELD", f"{name}: add-on kind {out['addon_kind']!r}", name, "addon_kind",
                              fix=f"one of: {', '.join(ADDON_KINDS)}")
        if not 0.0 <= out["base_fraction"] <= 1.0:
            raise DesignError("BAD_FIELD", f"{name}: the blunt share of the rear must be 0 to 1", name, "base_fraction")
        if not 0.0 < out["plate_angle_rad"] <= math.pi / 2 + 1e-9:
            raise DesignError("BAD_FIELD", f"{name}: the plate angle must be above 0 and at most 90 degrees", name, "plate_angle_rad")
    if t == "freeform_fins":
        pts = out["points"]
        if not (isinstance(pts, list) and len(pts) >= 3 and all(isinstance(p, (list, tuple)) and len(p) == 2 and
                all(isinstance(v, (int, float)) and math.isfinite(v) for v in p) for p in pts)):
            raise DesignError("BAD_FIELD", f"{name}: freeform fin needs >= 3 finite [x, y] points", name, "points")
        out["points"] = [[float(a), float(b)] for a, b in pts]
    if out.get("motor_mount") is not None:
        out["motor_mount"] = _merge(MOTOR_MOUNT, out["motor_mount"], name, "motor_mount")
    kids = comp.get("children") or []
    if not isinstance(kids, list):
        raise DesignError("BAD_FIELD", f"{name}: children must be a list", name, "children")
    out["children"] = [normalize(c, t, seen) for c in kids]
    return out


def normalize_design(design: dict) -> dict:
    """DES-01: the whole design, normalized (rocket tree, configurations, source)."""
    if not isinstance(design, dict) or not isinstance(design.get("rocket"), dict):
        raise DesignError("BAD_DESIGN", "a design needs a rocket")
    rocket = normalize(design["rocket"])
    if rocket["type"] != "rocket":
        raise DesignError("BAD_DESIGN", "the top component must be a rocket")
    return {"schema": SCHEMA, "rocket": rocket, "configurations": copy.deepcopy(design.get("configurations") or []),
            "source": copy.deepcopy(design.get("source") or {})}


def walk(comp: dict, parent: dict | None = None):
    """Yield (component, parent) depth first, the component before its children."""
    yield comp, parent
    for c in comp.get("children", []):
        yield from walk(c, comp)


def labels(rocket: dict) -> dict[str, str]:
    """{component id: a name for lists and drawings}: the part's own name, with the part it sits on where two parts share it (two sets called "Fins")."""
    every = [(c, p) for c, p in walk(rocket)]
    seen: dict[str, int] = {}
    for c, _ in every:
        seen[c["name"]] = seen.get(c["name"], 0) + 1
    return {c["id"]: f"{c['name']} on {p['name']}" if seen[c["name"]] > 1 and p is not None else c["name"] for c, p in every}


def find(design_or_comp: dict, cid: str) -> dict | None:
    root = design_or_comp.get("rocket", design_or_comp)
    for c, _ in walk(root):
        if c["id"] == cid:
            return c
    return None


def component(type_: str, name: str = "", children: list | None = None, **fields) -> dict:
    """DES-01: a new component of `type_` with defaults, for code and tests."""
    return normalize({"type": type_, "name": name or type_, "children": children or [], **fields})
