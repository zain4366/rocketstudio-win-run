"""DES-12: geometry warnings that name every component involved.

Each warning: {"code", "message", "components": [ids], "names": [names]}. The checks look at the
design after automatic radii are resolved (massprops.resolve_auto) and at the placed positions:

  RADIUS_STEP      adjacent body components meet with different radii (> 0.1 mm)
  SHOULDER_FIT     a nose cone or transition shoulder is wider than the inside of the tube it enters
  INNER_TOO_WIDE   an inner part (tube, coupler, ring, bulkhead, block) is wider than the inside of its
                   parent (a ring that sits on a motor tube is not "inside" it; packed parts are soft
                   and are not checked)
  OUTSIDE_PARENT   a centering ring or engine block sticks out of the front or back of its parent body
                   tube (> 0.1 mm); couplers, motor tubes and bulkheads may straddle an end on purpose
  FINS_PAST_END    a fin set's root extends past the front or aft end of its parent
  WALL_THICKNESS   wall thickness >= radius (the tube becomes solid) on a hollow part
  RING_NO_WIDTH    a centering ring whose inner radius is >= its outer radius
  NO_MATERIAL      a part with zero density and no mass override weighs nothing
  ZERO_SIZE        a body component of zero length, or fins of zero span or chord
  FIN_SELF_CROSS   a freeform fin outline crosses itself
  MOTOR_TOO_WIDE   a motor wider than the inside of its mount
  NO_MOTOR_MOUNT   a configuration names a motor for a component that is not a motor mount
"""

from __future__ import annotations

import numpy as np

from . import massprops as mp
from .model import BODY_TYPES, walk

TOL = 1e-4
INNER = ("inner_tube", "tube_coupler", "centering_ring", "bulkhead", "engine_block")


def _w(code: str, msg: str, *comps: dict) -> dict:
    return {"code": code, "message": msg, "components": [c["id"] for c in comps], "names": [c["name"] for c in comps]}


def mm(x: float) -> str:
    return f"{x * 1000:.1f} mm"


def check(design: dict) -> list[dict]:
    """DES-12: warnings for one design (resolves automatic values first)."""
    rocket = design["rocket"]
    mp.resolve_auto(rocket)
    places = mp.place(rocket)
    out: list[dict] = []
    for a, _ in walk(rocket):
        if a["type"] in ("stage", "booster", "pod_set"):
            body = [c for c in a["children"] if c["type"] in BODY_TYPES]
            for p, n in zip(body, body[1:]):
                ra, rb = mp.aft_radius(p), mp.fore_radius(n)
                if abs(ra - rb) > TOL and ra > TOL and rb > TOL:
                    out.append(_w("RADIUS_STEP", f"'{p['name']}' ends at radius {mm(ra)} but '{n['name']}' starts at {mm(rb)}", p, n))
                sh = p.get("aft_shoulder") or {}
                if sh.get("length", 0) > 0 and sh.get("radius", 0) > 0 and n["type"] == "body_tube":
                    inner = mp.inner_radius(n)
                    if sh["radius"] > inner + TOL:
                        out.append(_w("SHOULDER_FIT", f"the shoulder of '{p['name']}' ({mm(sh['radius'])} radius) is wider than "
                                      f"the inside of '{n['name']}' ({mm(inner)})", p, n))
    for c, parent in walk(rocket):
        t = c["type"]
        pl = places.get(c["id"])
        if t in BODY_TYPES and c.get("length_m", 0) <= 0:
            out.append(_w("ZERO_SIZE", f"'{c['name']}' has zero length", c))
        if t in ("body_tube", "inner_tube", "tube_coupler", "engine_block", "launch_lug") and not c.get("filled"):
            if c.get("thickness_m", 0) >= c.get("outer_radius_m", 0) > 0:
                out.append(_w("WALL_THICKNESS", f"the wall of '{c['name']}' ({mm(c['thickness_m'])}) is as thick as its radius: "
                              f"it is solid", c))
        if t == "centering_ring" and c["inner_radius_m"] >= c["outer_radius_m"] - 1e-9:
            pn = f" in '{parent['name']}'" if parent else ""
            out.append(_w("RING_NO_WIDTH", f"'{c['name']}'{pn} has inner radius {mm(c['inner_radius_m'])} >= outer radius "
                          f"{mm(c['outer_radius_m'])}", c, *([parent] if parent else [])))
        mat = c.get("material")
        if t not in ("rocket", "stage", "booster", "pod_set", "mass_component", "add_on") and isinstance(mat, dict) \
                and not (mat.get("density") or 0) > 0 and (c.get("overrides") or {}).get("mass_kg") is None:
            out.append(_w("NO_MATERIAL", f"'{c['name']}' has no material density and no mass override: it weighs nothing", c))
        if t == "add_on":
            if c["length_m"] <= 0 or c["height_m"] <= 0 or (c["width_m"] <= 0 and c["frontal_area_m2"] <= 0):
                out.append(_w("ZERO_SIZE", f"'{c['name']}' has zero length, height or width: it adds no drag", c))
            if c["mass_kg"] <= 0 and (c.get("overrides") or {}).get("mass_kg") is None:
                out.append(_w("NO_MASS", f"'{c['name']}' has no mass: enter what it weighs", c))
        if t in ("trapezoid_fins", "elliptical_fins", "freeform_fins"):
            pf = mp.fin_planform(c)
            if pf.area <= 0 or pf.span <= 0 or pf.root_chord <= 0:
                out.append(_w("ZERO_SIZE", f"'{c['name']}' has zero span, chord or area", c))
            if t == "freeform_fins" and _self_cross(c["points"]):
                out.append(_w("FIN_SELF_CROSS", f"the outline of '{c['name']}' crosses itself", c))
            if parent is not None and pl is not None and parent["id"] in places:
                pp = places[parent["id"]]
                x0 = pl.instances[0][0] - pp.instances[0][0]
                if x0 < -TOL or x0 + pf.root_chord > pp.length + TOL:
                    over = max(-x0, x0 + pf.root_chord - pp.length)
                    out.append(_w("FINS_PAST_END", f"the root of '{c['name']}' extends {mm(over)} past the end of '{parent['name']}'",
                                  c, parent))
        if t in INNER and parent is not None and parent["type"] not in ("stage", "booster", "pod_set") \
                and not (t == "centering_ring" and parent["type"] == "inner_tube"):
            r_need = c.get("outer_radius_m", 0.0)
            if t == "inner_tube" and c.get("cluster", "single") != "single":
                offs = mp.cluster_offsets(c["cluster"], c["outer_radius_m"], c["cluster_scale"], 0.0, c.get("cluster_points"))
                r_need = max(np.hypot(y, z) for y, z in offs) + c["outer_radius_m"]
            r_need += c.get("radial_position_m", 0.0)
            avail = mp.inner_radius(parent)
            capping = False
            if t == "bulkhead" and pl is not None and parent["id"] in places:
                pp0 = places[parent["id"]]
                bx = pl.instances[0][0] - pp0.instances[0][0]
                capping = bx < -TOL or bx + pl.length > pp0.length + TOL     # a bulkhead capping an end
            if avail > 0 and r_need > avail + TOL and not capping:
                out.append(_w("INNER_TOO_WIDE", f"'{c['name']}' ({mm(r_need)} radius) does not fit inside '{parent['name']}' "
                              f"({mm(avail)} inside radius)", c, parent))
            if pl is not None and parent["id"] in places:
                pp = places[parent["id"]]
                x0 = pl.instances[0][0] - pp.instances[0][0]
                n = c.get("instance_count", 1)
                x1 = x0 + pl.length + (n - 1) * c.get("instance_separation_m", 0.0)
                if t not in ("centering_ring", "engine_block") or parent["type"] != "body_tube":
                    pass   # couplers, motor tubes and bulkheads may straddle an end; noses have shoulders
                elif x0 < -TOL or x1 > pp.length + TOL:
                    side = "front" if x0 < -TOL else "back"
                    over = -x0 if x0 < -TOL else x1 - pp.length
                    out.append(_w("OUTSIDE_PARENT", f"'{c['name']}' sticks {mm(over)} out of the {side} of '{parent['name']}'",
                                  c, parent))
        mmount = c.get("motor_mount")
        for cfg in design.get("configurations") or []:
            m = (cfg.get("mounts") or {}).get(c["id"])
            if not m:
                continue
            if not mmount:
                out.append(_w("NO_MOTOR_MOUNT", f"configuration '{cfg.get('name') or cfg.get('id')}' puts a motor in '{c['name']}', "
                              f"which is not a motor mount", c))
                continue
            d = (m.get("diameter_m") or 0.0) / 2.0
            inside = mp.inner_radius(c)
            if d > inside + TOL:
                out.append(_w("MOTOR_TOO_WIDE", f"motor {m.get('designation')} ({mm(2 * d)} diameter) does not fit inside "
                              f"'{c['name']}' ({mm(2 * inside)} inside diameter)", c))
    # one warning per code and component set
    seen, uniq = set(), []
    for w in out:
        k = (w["code"], tuple(w["components"]))
        if k not in seen:
            seen.add(k)
            uniq.append(w)
    return uniq


def _self_cross(points) -> bool:
    p = [tuple(x) for x in points]
    n = len(p)
    segs = [(p[i], p[(i + 1) % n]) for i in range(n)]

    def orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return 0 if abs(v) < 1e-15 else (1 if v > 0 else -1)

    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            a, b = segs[i]
            c, d = segs[j]
            if orient(a, b, c) * orient(a, b, d) < 0 and orient(c, d, a) * orient(c, d, b) < 0:
                return True
    return False
