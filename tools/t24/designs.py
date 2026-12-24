"""The T24 study designs (verify_T24 STUDIES): rockets made to hold what the examples do not, one theme each. Made-up rockets with round
numbers; materials from the app's own table."""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "engine"))

NAMES = ("clustered", "every-part", "ogive-secant", "elliptical-fins", "freeform-fins", "overrides", "pods")


def _m(name: str) -> dict:
    from rocketstudio.design.materials import by_name
    return by_name(name)


def _c(type_: str, name: str, children=None, **f) -> dict:
    return {"type": type_, "name": name, "children": children or [], **f}


def _pos(method: str, offset: float = 0.0) -> dict:
    return {"method": method, "offset": offset}


def _wrap(name: str, *stages) -> dict:
    from rocketstudio.design import model
    d = model.normalize_design({"rocket": _c("rocket", name, list(stages))})
    # ids follow the order in the tree, so two runs give the same file
    for i, (c, _) in enumerate(model.walk(d["rocket"])):
        c["id"] = f"{name}-{i:02d}"
    return d


def _simple(r: float, nose: dict, tube_len: float, inside: list, wall: float = 0.001) -> dict:
    card = _m("Cardboard, 0.689 g/cm3, bulk")
    return _c("stage", "Sustainer", [
        _c("nose_cone", "Nose cone", **{"length_m": 0.2, "aft_radius_m": r, "thickness_m": 0.002, "material": _m("Polystyrene"), **nose}),
        _c("body_tube", "Body tube", inside, length_m=tube_len, outer_radius_m=r, thickness_m=wall, material=card)])


def clustered() -> dict:
    """DES-07: a pattern of the list, a custom pattern, spacing and rotation, tubes beside the axis; rings with a hole per tube."""
    card, ply = _m("Cardboard, 0.689 g/cm3, bulk"), _m("Birch, bulk")
    mount = {"length_m": 0.18, "outer_radius_m": 0.0125, "thickness_m": 0.0006, "material": card, "motor_mount": {}}
    return _wrap("clustered",
        _c("stage", "Sustainer", [
            _c("nose_cone", "Nose cone", length_m=0.25, aft_radius_m=0.05, thickness_m=0.0025, material=_m("Polystyrene"),
               aft_shoulder={"radius": 0.0488, "length": 0.05, "thickness": 0.002, "capped": True}),
            _c("body_tube", "Upper tube", [
                _c("inner_tube", "Mount of three", cluster="3-ring", cluster_scale=1.2, cluster_rotation_rad=math.radians(20), position=_pos("bottom"), **mount),
                _c("centering_ring", "Ring of three", length_m=0.004, material=ply, position=_pos("bottom", -0.01)),
            ], length_m=0.5, outer_radius_m=0.05, thickness_m=0.0012, material=card),
            _c("body_tube", "Lower tube", [
                _c("inner_tube", "Mount of five", cluster="custom", cluster_scale=1.1, cluster_rotation_rad=math.radians(15), position=_pos("bottom", 0.005),
                   cluster_points=[[0.0, 0.0], [0.03, 0.0], [-0.03, 0.0], [0.0, 0.028], [0.0, -0.028]], **mount),
                _c("inner_tube", "Side tube", length_m=0.1, outer_radius_m=0.006, thickness_m=0.0005, radial_position_m=0.042,
                   radial_direction_rad=math.radians(45), position=_pos("top", 0.05), material=card),
                _c("centering_ring", "Front ring", length_m=0.004, material=ply, position=_pos("bottom", -0.15)),
                _c("centering_ring", "Rear ring", length_m=0.004, material=ply, position=_pos("bottom", -0.01)),
                _c("trapezoid_fins", "Fins", fin_count=4, root_chord_m=0.14, tip_chord_m=0.06, sweep_m=0.07, span_m=0.09, thickness_m=0.004, material=ply),
            ], length_m=0.45, outer_radius_m=0.05, thickness_m=0.0012, material=card)]))


def every_part() -> dict:
    """One of every part type, with the entries a file format may drop: cant, tab, fillets, rounded fins, rail buttons, an add-on."""
    card, ply, abs_ = _m("Cardboard, 0.689 g/cm3, bulk"), _m("Birch, bulk"), _m("Polystyrene")
    return _wrap("every-part",
        _c("stage", "Sustainer", [
            _c("nose_cone", "Nose cone", [_c("mass_component", "Nose weight", mass_kg=0.06, packed_length_m=0.03, packed_radius_m=0.012, position=_pos("bottom"))],
               length_m=0.24, shape="haack", shape_param=0.0, aft_radius_m=0.033, thickness_m=0.002, material=abs_,
               aft_shoulder={"radius": 0.0318, "length": 0.05, "thickness": 0.002, "capped": True}),
            _c("body_tube", "Payload tube", [
                _c("shock_cord", "Shock cord", cord_length_m=3.0, packed_length_m=0.05, packed_radius_m=0.02, position=_pos("top", 0.06),
                   material=_m("Elastic, flat, 1/2 in. width")),
                _c("streamer", "Streamer", strip_length_m=1.0, strip_width_m=0.08, packed_length_m=0.05, packed_radius_m=0.02, position=_pos("top", 0.12),
                   material=_m("Ripstop nylon")),
                _c("bulkhead", "Bulkhead", length_m=0.006, material=ply, position=_pos("bottom", -0.02)),
                _c("tube_coupler", "Coupler", length_m=0.1, thickness_m=0.0012, material=card, position=_pos("bottom", 0.05)),
            ], length_m=0.35, outer_radius_m=0.033, thickness_m=0.001, material=card),
            _c("transition", "Reducer", length_m=0.06, shape="ogive", shape_param=1.0, fore_radius_m=0.033, aft_radius_m=0.0285, thickness_m=0.002, material=abs_,
               aft_shoulder={"radius": 0.0273, "length": 0.03, "thickness": 0.0015, "capped": False}),
            _c("body_tube", "Motor tube section", [
                _c("inner_tube", "Motor mount", [_c("engine_block", "Engine block", length_m=0.006, thickness_m=0.004, material=ply, position=_pos("top"))],
                   length_m=0.2, outer_radius_m=0.0155, thickness_m=0.0008, position=_pos("bottom", 0.005), material=card, motor_mount={}),
                _c("centering_ring", "Rings", length_m=0.004, instance_count=2, instance_separation_m=0.14, position=_pos("bottom", -0.15), material=ply),
                _c("parachute", "Parachute", diameter_m=0.7, line_count=8, line_length_m=0.8, packed_length_m=0.07, packed_radius_m=0.022, position=_pos("top", 0.03),
                   material=_m("Ripstop nylon"), line_material=_m("Elastic cord (round 2 mm, 1/16 in)")),
                _c("trapezoid_fins", "Fins", fin_count=4, root_chord_m=0.12, tip_chord_m=0.05, sweep_m=0.06, span_m=0.07, thickness_m=0.003, material=ply,
                   cross_section="rounded", cant_rad=math.radians(1.0), fillet_radius_m=0.004, fillet_material=_m("Epoxy, West System 105/207, cured, bulk"),
                   tab={"height": 0.01, "length": 0.08, "position": _pos("middle")}),
                _c("rail_button", "Rail buttons", instance_count=2, instance_separation_m=0.25, angle_offset_rad=math.radians(45), position=_pos("bottom", -0.03),
                   outer_diameter_m=0.011, inner_diameter_m=0.007, height_m=0.011, base_height_m=0.002, flange_height_m=0.003, material=_m("Nylon, bulk")),
                _c("launch_lug", "Launch lug", length_m=0.05, outer_radius_m=0.004, thickness_m=0.0005, angle_offset_rad=math.radians(225), position=_pos("middle"),
                   material=card),
                _c("add_on", "Camera", addon_kind="camera_shroud", length_m=0.09, width_m=0.024, height_m=0.018, nose_length_m=0.03, base_fraction=0.5,
                   mass_kg=0.03, angle_offset_rad=math.radians(135), position=_pos("top", 0.05)),
            ], length_m=0.5, outer_radius_m=0.0285, thickness_m=0.001, material=card),
            _c("transition", "Boat tail", length_m=0.04, shape="conical", fore_radius_m=0.0285, aft_radius_m=0.02, thickness_m=0.002, material=abs_,
               fore_shoulder={"radius": 0.0274, "length": 0.02, "thickness": 0.0015, "capped": True})]),
        _c("stage", "Booster stage", [
            _c("body_tube", "Booster tube", [
                _c("inner_tube", "Booster mount", length_m=0.15, outer_radius_m=0.0155, thickness_m=0.0008, position=_pos("bottom"), material=card, motor_mount={}),
                _c("tube_fins", "Tube fins", fin_count=6, length_m=0.08, outer_radius_m=0.02, thickness_m=0.0006, material=card),
                _c("elliptical_fins", "Small fins", fin_count=3, root_chord_m=0.06, span_m=0.04, thickness_m=0.002, material=ply, position=_pos("top", 0.02)),
            ], length_m=0.25, outer_radius_m=0.02, thickness_m=0.0008, material=card)]))


def ogive_secant() -> dict:
    """Every nose family on tubes and transitions: a secant ogive nose, a clipped ellipsoid shoulder and a power-series tail."""
    al = _m("Aluminum, generic, bulk")
    return _wrap("ogive-secant", _c("stage", "Sustainer", [
        _c("nose_cone", "Secant ogive", length_m=0.3, shape="ogive", shape_param=0.4, aft_radius_m=0.04, filled=True, material=_m("Pine"),
           aft_shoulder={"radius": 0.038, "length": 0.06, "thickness": 0.038, "capped": False}),
        _c("body_tube", "Forward tube", length_m=0.4, outer_radius_m=0.04, thickness_m=0.002, material=al),
        _c("transition", "Flare", length_m=0.08, shape="ellipsoid", shape_param=0.0, clipped=True, fore_radius_m=0.04, aft_radius_m=0.055, thickness_m=0.003, material=al),
        _c("body_tube", "Main tube", [_c("trapezoid_fins", "Fins", fin_count=3, root_chord_m=0.2, tip_chord_m=0.08, sweep_m=0.12, span_m=0.12, thickness_m=0.0048,
                                         cross_section="airfoil", material=al)], length_m=0.7, outer_radius_m=0.055, thickness_m=0.002, material=al),
        _c("transition", "Tail", length_m=0.1, shape="power", shape_param=0.6, clipped=False, fore_radius_m=0.055, aft_radius_m=0.04, thickness_m=0.003, material=al)]))


def elliptical_fins() -> dict:
    ply = _m("Birch, bulk")
    return _wrap("elliptical-fins", _simple(0.027, {"shape": "ellipsoid", "shape_param": 0.0, "length_m": 0.12}, 0.6, [
        _c("elliptical_fins", "Elliptical fins", fin_count=4, root_chord_m=0.11, span_m=0.06, thickness_m=0.003, material=ply, angle_offset_rad=math.radians(10),
           tab={"height": 0.008, "length": 0.05, "position": _pos("top", 0.02)}),
        _c("elliptical_fins", "Canards", fin_count=2, root_chord_m=0.05, span_m=0.03, thickness_m=0.002, cross_section="rounded", material=ply, position=_pos("top", 0.05))]))


def freeform_fins() -> dict:
    """A swept outline, a notched one (its chord splits), and one that runs past the tube's end."""
    ply = _m("Birch, bulk")
    return _wrap("freeform-fins", _simple(0.027, {"shape": "parabolic", "shape_param": 0.75}, 0.7, [
        _c("freeform_fins", "Swept fins", fin_count=3, thickness_m=0.003, material=ply, position=_pos("bottom"),
           points=[[0.0, 0.0], [0.03, 0.02], [0.08, 0.06], [0.13, 0.065], [0.12, 0.03], [0.1, 0.0]]),
        _c("freeform_fins", "Notched fins", fin_count=3, thickness_m=0.002, material=ply, position=_pos("top", 0.1), angle_offset_rad=math.radians(60),
           points=[[0.0, 0.0], [0.02, 0.05], [0.04, 0.02], [0.06, 0.05], [0.08, 0.0]]),
        _c("freeform_fins", "Rounded fins", fin_count=3, thickness_m=0.003, material=ply, position=_pos("middle"), cross_section="rounded",
           points=[[0.0, 0.0], [0.05, 0.04], [0.09, 0.045], [0.08, 0.0]])]))


def overrides() -> dict:
    """Weighed parts: a mass, a CG, both for a part with everything in it."""
    card, ply = _m("Cardboard, 0.689 g/cm3, bulk"), _m("Birch, bulk")
    return _wrap("overrides", _c("stage", "Sustainer", [
        _c("nose_cone", "Weighed nose", [_c("mass_component", "Tracker", mass_kg=0.05, packed_length_m=0.05, packed_radius_m=0.012, position=_pos("bottom"))],
           length_m=0.22, aft_radius_m=0.0395, thickness_m=0.002, material=_m("Polystyrene"),
           aft_shoulder={"radius": 0.0383, "length": 0.05, "thickness": 0.002, "capped": True}, overrides={"mass_kg": 0.21, "cg_m": 0.15}),
        _c("body_tube", "Weighed bay", [
            _c("parachute", "Parachute", diameter_m=0.9, line_count=8, line_length_m=0.9, packed_length_m=0.09, packed_radius_m=0.03, position=_pos("top", 0.05),
               material=_m("Ripstop nylon"), overrides={"mass_kg": 0.075}),
            _c("bulkhead", "Bulkhead", length_m=0.006, material=ply, position=_pos("bottom", -0.05)),
        ], length_m=0.5, outer_radius_m=0.0395, thickness_m=0.0012, material=card, overrides={"mass_kg": 0.42, "mass_subtree": True, "cg_m": 0.21, "cg_subtree": True}),
        _c("body_tube", "Motor section", [
            _c("inner_tube", "Motor mount", length_m=0.3, outer_radius_m=0.0195, thickness_m=0.0008, position=_pos("bottom", 0.006), material=card, motor_mount={}),
            _c("centering_ring", "Rings", length_m=0.005, instance_count=2, instance_separation_m=0.24, position=_pos("bottom", -0.27), material=ply),
            _c("trapezoid_fins", "Fins", fin_count=4, root_chord_m=0.15, tip_chord_m=0.06, sweep_m=0.08, span_m=0.085, thickness_m=0.0032, material=ply,
               overrides={"mass_kg": 0.11, "cg_m": 0.085}),
        ], length_m=0.55, outer_radius_m=0.0395, thickness_m=0.0012, material=card)]))


def pods() -> dict:
    """Two pods and two strap-on boosters beside the body, each with a nose, a tube and fins."""
    card, ply, abs_ = _m("Cardboard, 0.689 g/cm3, bulk"), _m("Birch, bulk"), _m("Polystyrene")
    pod = _c("pod_set", "Pods", [
        _c("nose_cone", "Pod nose", length_m=0.06, aft_radius_m=0.012, thickness_m=0.0015, material=abs_),
        _c("body_tube", "Pod tube", [_c("trapezoid_fins", "Pod fins", fin_count=3, root_chord_m=0.04, tip_chord_m=0.02, sweep_m=0.02, span_m=0.02, thickness_m=0.002, material=ply)],
           length_m=0.15, outer_radius_m=0.012, thickness_m=0.0008, material=card)],
        instance_count=2, angle_offset_rad=math.radians(90), position=_pos("bottom", -0.02), radius_offset={"method": "surface", "value_m": 0.002})
    boost = _c("booster", "Strap-ons", [
        _c("nose_cone", "Strap-on nose", length_m=0.08, aft_radius_m=0.0165, thickness_m=0.0015, material=abs_),
        _c("body_tube", "Strap-on tube", [_c("inner_tube", "Strap-on mount", length_m=0.1, outer_radius_m=0.0125, thickness_m=0.0006, position=_pos("bottom"), material=card, motor_mount={})],
           length_m=0.3, outer_radius_m=0.0165, thickness_m=0.0009, material=card)],
        instance_count=2, angle_offset_rad=0.0, position=_pos("bottom", 0.01))
    return _wrap("pods", _simple(0.033, {"length_m": 0.18}, 0.9, [
        pod, boost,
        _c("inner_tube", "Motor mount", length_m=0.25, outer_radius_m=0.0195, thickness_m=0.0008, position=_pos("bottom", 0.005), material=card, motor_mount={}),
        _c("trapezoid_fins", "Fins", fin_count=4, root_chord_m=0.14, tip_chord_m=0.06, sweep_m=0.08, span_m=0.1, thickness_m=0.0032, material=ply,
           angle_offset_rad=math.radians(45))]))


MAKE = {"clustered": clustered, "every-part": every_part, "ogive-secant": ogive_secant, "elliptical-fins": elliptical_fins, "freeform-fins": freeform_fins,
        "overrides": overrides, "pods": pods}


def study(name: str) -> dict:
    return MAKE[name]()


def case(name: str):
    """(design, solved motor configurations or None) of an example or a study."""
    if name in MAKE:
        return study(name), None
    import before
    _, d, ml = before.load(name)
    return d, ml


def big(want: int = 200) -> dict:
    """At least `want` parts of every kind the 3-D view draws, for its frame rate (verify_T24 G1 and G2): three stages, two pods with fins, a cluster
    of seven, and a payload bay full of small parts. Made up to be drawn, not flown."""
    card, ply = _m("Cardboard, 0.689 g/cm3, bulk"), _m("Birch, bulk")
    rings, bay = 0, []

    def tube(name: str, r: float, length: float, kids: list) -> dict:
        nonlocal rings
        for k in range(8):
            rings += 1
            kids.append(_c("centering_ring", f"Ring {rings}", length_m=0.004, material=ply, position=_pos("top", 0.02 + 0.045 * k)))
        for k in range(4):
            kids.append(_c("launch_lug", f"{name} lug {k + 1}", length_m=0.05, outer_radius_m=0.005, thickness_m=0.0006, material=card, angle_offset_rad=k * math.pi / 2, position=_pos("top", 0.05 + 0.07 * k)))
            kids.append(_c("rail_button", f"{name} button {k + 1}", position=_pos("bottom", -0.05 - 0.04 * k)))
        return _c("body_tube", name, kids, length_m=length, outer_radius_m=r, thickness_m=0.0015, material=card)

    def fins(name: str, **f) -> dict:
        return _c("trapezoid_fins", name, fin_count=4, root_chord_m=0.12, tip_chord_m=0.06, sweep_m=0.05, span_m=0.08, thickness_m=0.003, material=ply, position=_pos("bottom"), **f)

    def pod(k: int) -> dict:
        return _c("pod_set", f"Pod {k + 1}", [_c("nose_cone", f"Pod nose {k + 1}", length_m=0.08, aft_radius_m=0.014, thickness_m=0.001, material=card),
                                             _c("body_tube", f"Pod tube {k + 1}", [_c("trapezoid_fins", f"Pod fins {k + 1}", fin_count=3, root_chord_m=0.04, tip_chord_m=0.02, sweep_m=0.02, span_m=0.025, thickness_m=0.002, material=ply, position=_pos("bottom"))],
                                                length_m=0.2, outer_radius_m=0.014, thickness_m=0.001, material=card)], instance_count=2, angle_offset_rad=k * math.pi / 4, radius_offset={"method": "surface", "value_m": 0.01}, position=_pos("bottom", -0.15))
    for k in range(60):
        bay.append(_c("mass_component", f"Small part {k + 1}", mass_kg=0.002, length_m=0.012, radius_m=0.004, radial_position_m=0.03, radial_direction_rad=k * 2.399963, position=_pos("top", 0.01 + 0.008 * k)))
    mount = _c("inner_tube", "Seven motors", cluster="7-ring", length_m=0.2, outer_radius_m=0.0125, thickness_m=0.0008, material=card, motor_mount={}, position=_pos("bottom"))
    stages, k = [], 0
    stages.append(_c("stage", "Stage 1", [_c("nose_cone", "Nose cone", length_m=0.35, aft_radius_m=0.05, thickness_m=0.002, material=card), _c("body_tube", "Bay", bay, length_m=0.52, outer_radius_m=0.05, thickness_m=0.0015, material=card),
                                          tube("Upper tube", 0.05, 0.45, [fins("Upper fins")])]))
    while True:
        k += 1
        stages.append(_c("stage", f"Stage {k + 1}", [tube(f"Tube {k}a", 0.05, 0.45, [pod(2 * k), fins(f"Fins {k}a")]), _c("transition", f"Cone {k}", length_m=0.04, fore_radius_m=0.05, aft_radius_m=0.05, thickness_m=0.0015, material=card),
                                                    tube(f"Tube {k}b", 0.05, 0.45, [fins(f"Fins {k}b"), *([mount] if k == 1 else [])])]))
        d = _wrap("big", *stages)
        from rocketstudio.design import scene3d
        if len(scene3d.build(d)["parts"]) >= want or k > 12:
            return d
