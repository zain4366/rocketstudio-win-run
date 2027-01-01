"""DES-05: mass, CG and inertia tensor of a design, from geometry and densities, with overrides.

Method. Every component instance is a rigid body (mass, CG, inertia tensor about its CG) placed in
the rocket frame (x from the nose tip, aft positive; y, z lateral). Bodies of revolution are
integrated slice by slice (shapes.revolve) or exactly (shapes.cylinder); fins are flat plates whose
inertia comes from their planform area moments; packed recovery parts and mass components are solid
cylinders of their packed size with the CG at their middle. The rocket's tensor about its CG is the
sum of each body's tensor plus m (|d|^2 E - d d^T) (parallel axis theorem). RocketPy takes the
tensor about the CG as I11 = I22 (pitch, yaw), I33 (roll) and the products (rocketpy_inertia).

Overrides (DES-05), per component instance: mass_kg replaces the component's own mass (CG kept, inertia
scaled with the mass: the same shape, heavier or lighter; OpenRocket 24.12 instead keeps the computed
inertia, ADR-011);
with mass_subtree the component and everything inside it together weigh mass_kg (CG kept). cg_m puts
the component's own CG (or, with cg_subtree, the subtree's CG) at cg_m from the component's front.
cd is stored for the aerodynamics (T12).

Motors are given per mount as {launch_mass_kg, burnout_mass_kg, length_m, launch_cg_m,
burnout_cg_m (from the motor's front)}: the motor's aft end sits at the mount's aft end + overhang,
one motor per mount instance and cluster tube.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import fins as finmod
from . import shapes
from .model import ASSEMBLY_TYPES, BODY_TYPES, PACKED_TYPES, walk

E3 = np.eye(3)


@dataclass
class Rigid:
    m: float = 0.0
    c: np.ndarray = field(default_factory=lambda: np.zeros(3))
    I: np.ndarray = field(default_factory=lambda: np.zeros((3, 3)))     # about c

    def __add__(self, o: "Rigid") -> "Rigid":
        if o.m <= 0:
            return Rigid(self.m, self.c.copy(), self.I.copy())
        if self.m <= 0:
            return Rigid(o.m, o.c.copy(), o.I.copy())
        m = self.m + o.m
        c = (self.m * self.c + o.m * o.c) / m
        return Rigid(m, c, _shift(self, c) + _shift(o, c))

    def scaled(self, f: float) -> "Rigid":
        return Rigid(self.m * f, self.c.copy(), self.I * f)

    def moved(self, d) -> "Rigid":
        return Rigid(self.m, self.c + np.asarray(d, dtype=float), self.I.copy())


def _shift(b: Rigid, p) -> np.ndarray:
    d = b.c - np.asarray(p, dtype=float)
    return b.I + b.m * (float(d @ d) * E3 - np.outer(d, d))


def axisym(m: float, cg_x: float, i_ax: float, i_tr: float, at=(0.0, 0.0, 0.0)) -> Rigid:
    """An axisymmetric body (axis along x) with local CG cg_x from its front, front at `at`."""
    return Rigid(m, np.array([at[0] + cg_x, at[1], at[2]], dtype=float), np.diag([i_ax, i_tr, i_tr]))


# ---------------------------------------------------------------------------------------- cluster

def cluster_offsets(name: str, r_out: float, scale: float, rot: float, points: list | None = None) -> list[tuple[float, float]]:
    """DES-01: tube centres of a cluster, spacing = one tube diameter x scale between neighbours. DES-07 (T24): "custom" takes
    the stored tube centres `points` (m) times the scale, turned by the rotation like every other pattern."""
    d = 2.0 * r_out * scale
    if name == "custom":
        pts = [(float(y) * scale, float(z) * scale) for y, z in points or [(0.0, 0.0)]]
    elif name == "single":
        pts = [(0.0, 0.0)]
    elif name.endswith("-row") or name == "double" or name.endswith("-line"):
        n = 2 if name == "double" else int(name.split("-")[0])
        if name == "6-row":
            pts = [(-d, -d / 2), (0, -d / 2), (d, -d / 2), (-d, d / 2), (0, d / 2), (d, d / 2)]
        else:
            pts = [((i - (n - 1) / 2.0) * d, 0.0) for i in range(n)]
    else:
        n = int(name.split("-")[0])
        rr = d / (2.0 * math.sin(math.pi / n))
        pts = [(rr * math.cos(2 * math.pi * i / n + math.pi / 2), rr * math.sin(2 * math.pi * i / n + math.pi / 2))
               for i in range(n)]
    c, s = math.cos(rot), math.sin(rot)
    return [(y * c - z * s, y * s + z * c) for y, z in pts]


def cluster_count(comp: dict) -> int:
    return len(cluster_offsets(comp.get("cluster", "single"), 1.0, 1.0, 0.0, comp.get("cluster_points"))) if comp["type"] == "inner_tube" else 1


# ---------------------------------------------------------------------------------------- geometry

def profile(c: dict) -> shapes.Profile:
    if c["type"] == "nose_cone":
        r = c["aft_radius_m"]
        k = c["shape_param"]
        if c["flipped"]:
            return shapes.Profile(c["shape"], c["length_m"], r, 0.0, k, c.get("clipped", True))
        return shapes.Profile(c["shape"], c["length_m"], 0.0, r, k, c.get("clipped", True))
    return shapes.Profile(c["shape"], c["length_m"], c["fore_radius_m"], c["aft_radius_m"], c["shape_param"], c["clipped"])


def fore_radius(c: dict) -> float:
    t = c["type"]
    if t == "body_tube":
        return c["outer_radius_m"]
    if t == "nose_cone":
        return c["aft_radius_m"] if c["flipped"] else 0.0
    return c["fore_radius_m"]


def aft_radius(c: dict) -> float:
    t = c["type"]
    if t == "body_tube":
        return c["outer_radius_m"]
    if t == "nose_cone":
        return 0.0 if c["flipped"] else c["aft_radius_m"]
    return c["aft_radius_m"]


def length_of(c: dict) -> float:
    """Axial length used for positioning (fins: root chord; packed parts: packed length)."""
    t = c["type"]
    if t in ("trapezoid_fins", "elliptical_fins"):
        return c["root_chord_m"]
    if t == "freeform_fins":
        return finmod.polygon(c["points"]).root_chord
    if t in PACKED_TYPES:
        return c["packed_length_m"]
    if t == "rail_button":
        return c["outer_diameter_m"]
    if t in ASSEMBLY_TYPES:
        return assembly_length(c)
    if t == "rocket":
        return sum(assembly_length(s) for s in c["children"] if s["type"] == "stage")
    return c.get("length_m", 0.0)


def assembly_length(a: dict) -> float:
    return sum(ch["length_m"] for ch in a["children"] if ch["type"] in BODY_TYPES)


def inner_radius(c: dict, x_local: float = 0.0) -> float:
    """Radius available inside a component (for 'automatic' inner parts)."""
    t = c["type"]
    if t in ("body_tube", "inner_tube", "tube_coupler"):
        return 0.0 if c.get("filled") else max(c["outer_radius_m"] - c["thickness_m"], 0.0)
    if t in ("nose_cone", "transition"):
        sh = c.get("aft_shoulder") or {}
        if sh.get("length", 0) > 0 and sh.get("radius", 0) > 0:
            return max(sh["radius"] - sh["thickness"], 0.0)
        r = float(profile(c).radius(min(max(x_local, 0.0), c["length_m"])))
        return max(r - c["thickness_m"], 0.0)
    return 0.0


def outer_radius_at(c: dict, x_local: float = 0.0) -> float:
    t = c["type"]
    if t in ("body_tube", "inner_tube", "tube_coupler"):
        return c["outer_radius_m"]
    if t in ("nose_cone", "transition"):
        return float(profile(c).radius(min(max(x_local, 0.0), c["length_m"])))
    return 0.0


def rel_x(method: str, offset: float, parent_len: float, own_len: float) -> float:
    if method == "top":
        return offset
    if method == "bottom":
        return parent_len - own_len + offset
    if method == "middle":
        return (parent_len - own_len) / 2.0 + offset
    return offset


# ---------------------------------------------------------------------------------------- auto values

def resolve_auto(rocket: dict) -> None:
    """DES-01: re-resolve every 'automatic' value from neighbours and parents (in place, idempotent).

    Body radii, as OpenRocket resolves them (T11 round 3): first forward, a fore side that is automatic
    takes the aft radius of the component in front (that component's stored value if its aft side is
    automatic too); then backward, an aft side that is automatic takes the fore radius of the component
    behind unless that one is automatic as well (a mutual pair keeps the front component's stored value).
    A first component with nothing in front takes the radius behind it.
    Packed parts with an automatic radius fill the inside of their parent and keep their packed volume,
    so the packed length changes (OpenRocket 24)."""
    for a, _ in walk(rocket):
        if a["type"] not in ASSEMBLY_TYPES:
            continue
        body = [c for c in a["children"] if c["type"] in BODY_TYPES]
        for i, c in enumerate(body):                       # forward: automatic fore sides
            prev = body[i - 1] if i > 0 else None
            if prev is None or not aft_radius(prev):
                continue
            if c["type"] == "body_tube" and c["outer_radius_auto"]:
                c["outer_radius_m"] = aft_radius(prev)
            elif c["type"] == "transition" and c["fore_radius_auto"]:
                c["fore_radius_m"] = aft_radius(prev)
            elif c["type"] == "nose_cone" and c["flipped"] and c["aft_radius_auto"]:
                c["aft_radius_m"] = aft_radius(prev)
        for i in range(len(body) - 1, -1, -1):              # backward: automatic aft sides
            c = body[i]
            nxt = body[i + 1] if i + 1 < len(body) else None
            prev = body[i - 1] if i > 0 else None
            if nxt is not None and not _auto_fore(nxt) and fore_radius(nxt):
                if c["type"] == "nose_cone" and not c["flipped"] and c["aft_radius_auto"]:
                    c["aft_radius_m"] = fore_radius(nxt)
                elif c["type"] == "transition" and c["aft_radius_auto"]:
                    c["aft_radius_m"] = fore_radius(nxt)
                elif c["type"] == "body_tube" and c["outer_radius_auto"] and prev is None:
                    c["outer_radius_m"] = fore_radius(nxt)
    for p, _ in walk(rocket):
        for c in p["children"]:
            if c.get("outer_radius_auto") and c["type"] in ("tube_coupler", "centering_ring", "bulkhead", "engine_block"):
                x = rel_x(c["position"]["method"], c["position"]["offset"], length_of(p), length_of(c))
                c["outer_radius_m"] = inner_radius(p, x)
            if c["type"] == "tube_fins" and c.get("outer_radius_auto"):
                rb = outer_radius_at(p)
                s = math.sin(math.pi / max(c["fin_count"], 1))
                c["outer_radius_m"] = rb * s / (1.0 - s) if c["fin_count"] > 1 else rb
        for c in p["children"]:
            if c["type"] == "centering_ring" and c["inner_radius_auto"]:
                c["inner_radius_m"] = _ring_inner(p, c)
        for c in p["children"]:
            if c["type"] in PACKED_TYPES and c.get("packed_radius_auto"):
                x = rel_x(c["position"]["method"], c["position"]["offset"], length_of(p), length_of(c))
                r_new = inner_radius(p, x)
                r_old, L = c["packed_radius_m"], c["packed_length_m"]
                if r_new > 0:
                    if r_old > 0 and L > 0:
                        c["packed_length_m"] = L * (r_old / r_new) ** 2
                    c["packed_radius_m"] = r_new


def _auto_fore(c):
    return (c["type"] == "body_tube" and c["outer_radius_auto"]) or (c["type"] == "transition" and c["fore_radius_auto"])


def _ring_inner(parent: dict, ring: dict) -> float:
    """Largest outer radius of the inner tubes beside the ring that overlap it axially."""
    pl = length_of(parent)
    x0 = rel_x(ring["position"]["method"], ring["position"]["offset"], pl, ring["length_m"])
    x1 = x0 + ring["length_m"]
    best = 0.0
    for s in parent["children"]:
        if s["type"] != "inner_tube":
            continue
        a = rel_x(s["position"]["method"], s["position"]["offset"], pl, s["length_m"])
        b = a + s["length_m"]
        if b >= x0 - 1e-12 and a <= x1 + 1e-12:
            best = max(best, s["outer_radius_m"])
    return min(best, ring["outer_radius_m"])


# ---------------------------------------------------------------------------------------- placement

@dataclass
class Place:
    comp: dict
    parent: dict | None
    instances: list          # [(x_front, y, z, angle)]
    length: float
    parent_x: float = 0.0    # the parent's front x (first instance)


def place(rocket: dict) -> dict[str, Place]:
    """DES-01: absolute instance positions of every component (front x, lateral y and z, angle)."""
    out: dict[str, Place] = {}
    out[rocket["id"]] = Place(rocket, None, [(0.0, 0.0, 0.0, 0.0)], length_of(rocket))
    x = 0.0
    for st in rocket["children"]:
        if st["type"] != "stage":
            continue
        _place_assembly(st, rocket, [(x, 0.0, 0.0, 0.0)], out)
        x += assembly_length(st)
    return out


def _place_assembly(a: dict, parent: dict, insts: list, out: dict) -> None:
    out[a["id"]] = Place(a, parent, insts, assembly_length(a))
    xs = 0.0
    for c in a["children"]:
        if c["type"] in BODY_TYPES:
            ci = [(x + xs, y, z, ang) for (x, y, z, ang) in insts]
            out[c["id"]] = Place(c, a, ci, c["length_m"])
            xs += c["length_m"]
            for ch in c["children"]:
                _place_child(ch, c, out)
        else:
            _place_child(c, a, out)


def _place_child(c: dict, parent: dict, out: dict) -> None:
    pp = out[parent["id"]]
    t = c["type"]
    own = length_of(c)
    pos = c.get("position") or {"method": "top", "offset": 0.0}
    if pos["method"] == "absolute":
        base = [(pos["offset"], y, z, a) for (_, y, z, a) in pp.instances]
    else:
        dx = rel_x(pos["method"], pos["offset"], pp.length, own)
        base = [(x + dx, y, z, a) for (x, y, z, a) in pp.instances]
    insts = []
    if t in ("booster", "pod_set"):
        n = c["instance_count"]
        ro = c["radius_offset"]
        rpar = outer_radius_at(parent) if parent["type"] not in ASSEMBLY_TYPES else _max_radius(parent)
        rown = _max_radius(c)
        r = {"surface": rpar + rown + ro["value_m"], "relative": rpar + ro["value_m"], "coaxial": 0.0,
             "absolute": ro["value_m"]}.get(ro["method"], ro["value_m"])
        for (x, y, z, _) in base:
            for i in range(n):
                ang = c["angle_offset_rad"] + 2 * math.pi * i / n
                insts.append((x, y + r * math.cos(ang), z + r * math.sin(ang), ang))
        _place_assembly(c, parent, insts, out)
        return
    if t in ("trapezoid_fins", "elliptical_fins", "freeform_fins", "tube_fins"):
        n = c["fin_count"]
        for (x, y, z, _) in base:
            for i in range(n):
                insts.append((x, y, z, c["angle_offset_rad"] + 2 * math.pi * i / n))
    else:
        n = c.get("instance_count", 1)
        sep = c.get("instance_separation_m", 0.0)
        rp, rd = c.get("radial_position_m", 0.0), c.get("radial_direction_rad", 0.0)
        lat = [(rp * math.cos(rd), rp * math.sin(rd))]
        if t == "inner_tube":
            lat = [(rp * math.cos(rd) + a, rp * math.sin(rd) + b)
                   for a, b in cluster_offsets(c["cluster"], c["outer_radius_m"], c["cluster_scale"], c["cluster_rotation_rad"],
                                                c.get("cluster_points"))]
        if t in ("launch_lug", "rail_button", "add_on"):
            rpar = outer_radius_at(parent, base[0][0] - pp.instances[0][0]) if base else 0.0
            extra = c["outer_radius_m"] if t == "launch_lug" else 0.0
            ang = c["angle_offset_rad"]
            lat = [((rpar + extra) * math.cos(ang), (rpar + extra) * math.sin(ang))]
        for (x, y, z, a) in base:
            for k in range(n):
                for (ly, lz) in lat:
                    insts.append((x + k * sep, y + ly, z + lz, c.get("angle_offset_rad", 0.0)))
    out[c["id"]] = Place(c, parent, insts, own, pp.instances[0][0] if pp.instances else 0.0)
    for ch in c["children"]:
        _place_child(ch, c, out)


def _max_radius(c: dict) -> float:
    if c["type"] in ASSEMBLY_TYPES:
        return max([_max_radius(ch) for ch in c["children"] if ch["type"] in BODY_TYPES] or [0.0])
    if c["type"] == "body_tube":
        return c["outer_radius_m"]
    if c["type"] in ("nose_cone", "transition"):
        return max(fore_radius(c), aft_radius(c))
    return 0.0


# ---------------------------------------------------------------------------------------- own bodies

def _density(mat: dict) -> float:
    return float((mat or {}).get("density") or 0.0)


def own_body(c: dict, pl: Place, parent: dict | None) -> tuple[Rigid, dict]:
    """DES-05: the component's own mass (all its instances), before overrides; plus details."""
    t = c["type"]
    total = Rigid()
    info: dict = {}
    if t in ("rocket", "stage", "booster", "pod_set"):
        return total, info
    for (x, y, z, ang) in pl.instances:
        total = total + _one(c, (x, y, z), ang, parent, pl, info)
    return total, info


def _shoulder(sh: dict, x0: float, dens: float, at) -> Rigid:
    if not sh or sh.get("length", 0) <= 0 or sh.get("radius", 0) <= 0:
        return Rigid()
    r, t, L = sh["radius"], sh["thickness"], sh["length"]
    b = shapes.cylinder(L, r, max(r - t, 0.0))
    body = axisym(dens * b.volume, x0 + b.cg_x, dens * b.i_axial_per_density, dens * b.i_trans_per_density, at)
    if sh.get("capped") and t > 0:
        cap = shapes.cylinder(t, max(r - t, 0.0), 0.0)
        cx0 = x0 + L - t if x0 >= 0 else x0
        body = body + axisym(dens * cap.volume, cx0 + cap.cg_x, dens * cap.i_axial_per_density, dens * cap.i_trans_per_density, at)
    return body


def _one(c: dict, at, ang: float, parent, pl: Place, info: dict) -> Rigid:
    t = c["type"]
    rho = _density(c.get("material"))
    if t in ("nose_cone", "transition"):
        prof = profile(c)
        b = shapes.revolve(prof.radius, c["length_m"], c["thickness_m"], c["filled"])
        r = axisym(rho * b.volume, b.cg_x, rho * b.i_axial_per_density, rho * b.i_trans_per_density, at)
        info.setdefault("volume_m3", b.volume)
        L = c["length_m"]
        if t == "nose_cone":
            sh = c["aft_shoulder"]
            r = r + (_shoulder(sh, -sh.get("length", 0.0), rho, at) if c["flipped"] else _shoulder(sh, L, rho, at))
        else:
            fs = c["fore_shoulder"]
            r = r + _shoulder(fs, -fs.get("length", 0.0), rho, at) + _shoulder(c["aft_shoulder"], L, rho, at)
        return r
    if t in ("body_tube", "inner_tube", "tube_coupler", "engine_block", "launch_lug"):
        ro = c["outer_radius_m"]
        ri = 0.0 if c.get("filled") else max(ro - c["thickness_m"], 0.0)
        b = shapes.cylinder(c["length_m"], ro, ri)
        return axisym(rho * b.volume, b.cg_x, rho * b.i_axial_per_density, rho * b.i_trans_per_density, at)
    if t == "centering_ring":
        b = shapes.cylinder(c["length_m"], c["outer_radius_m"], c["inner_radius_m"])
        return axisym(rho * b.volume, b.cg_x, rho * b.i_axial_per_density, rho * b.i_trans_per_density, at)
    if t == "bulkhead":
        b = shapes.cylinder(c["length_m"], c["outer_radius_m"], 0.0)
        return axisym(rho * b.volume, b.cg_x, rho * b.i_axial_per_density, rho * b.i_trans_per_density, at)
    if t == "rail_button":
        ro, ri = c["outer_diameter_m"] / 2.0, c["inner_diameter_m"] / 2.0
        hb, hf, h = c["base_height_m"], c["flange_height_m"], c["height_m"]
        hs = max(h - hb - hf, 0.0)
        v = math.pi * ro * ro * (hb + hf) + math.pi * ri * ri * hs
        m = rho * v
        # radial part: modelled as a point at half height above the surface, x at its middle
        x = at[0] + ro
        rr = math.hypot(at[1], at[2])
        u = (at[1] / rr, at[2] / rr) if rr > 0 else (1.0, 0.0)
        cpos = np.array([x, at[1] + u[0] * h / 2, at[2] + u[1] * h / 2])
        i_loc = m * (3 * ro * ro + h * h) / 12.0
        return Rigid(m, cpos, np.diag([i_loc, i_loc, m * ro * ro / 2]))
    if t == "add_on":                                      # AER-13: a box on the surface with the given mass
        m, L, w, h = c["mass_kg"], c["length_m"], c["width_m"], c["height_m"]
        rr = math.hypot(at[1], at[2])
        u = (at[1] / rr, at[2] / rr) if rr > 0 else (1.0, 0.0)
        i_r, i_t = m * (L * L + w * w) / 12.0, m * (L * L + h * h) / 12.0             # about the radial and tangential axes
        yy, zz = i_r * u[0] ** 2 + i_t * u[1] ** 2, i_r * u[1] ** 2 + i_t * u[0] ** 2
        yz = (i_r - i_t) * u[0] * u[1]
        return Rigid(m, np.array([at[0] + L / 2.0, at[1] + u[0] * h / 2.0, at[2] + u[1] * h / 2.0]),
                     np.array([[m * (w * w + h * h) / 12.0, 0.0, 0.0], [0.0, yy, yz], [0.0, yz, zz]]))
    if t in ("trapezoid_fins", "elliptical_fins", "freeform_fins"):
        return _fin(c, at, ang, parent, pl, info)
    if t == "tube_fins":
        rb = outer_radius_at(parent)
        ro = c["outer_radius_m"]
        b = shapes.cylinder(c["length_m"], ro, max(ro - c["thickness_m"], 0.0))
        rr = rb + ro
        pos = (at[0], at[1] + rr * math.cos(ang), at[2] + rr * math.sin(ang))
        return axisym(rho * b.volume, b.cg_x, rho * b.i_axial_per_density, rho * b.i_trans_per_density, pos)
    if t in PACKED_TYPES:
        if t == "mass_component":
            m = c["mass_kg"]
        elif t == "shock_cord":
            m = c["cord_length_m"] * rho
        elif t == "parachute":
            m = math.pi * c["diameter_m"] ** 2 / 4.0 * rho + c["line_count"] * c["line_length_m"] * _density(c.get("line_material"))
        else:
            m = c["strip_length_m"] * c["strip_width_m"] * rho
        L, R = c["packed_length_m"], c["packed_radius_m"]
        return axisym(m, L / 2.0, m * R * R / 2.0, m * (3 * R * R + L * L) / 12.0, at)
    return Rigid()


def fin_planform(c: dict) -> finmod.Planform:
    t = c["type"]
    if t == "trapezoid_fins":
        return finmod.trapezoid(c["root_chord_m"], c["tip_chord_m"], c["sweep_m"], c["span_m"])
    if t == "elliptical_fins":
        return finmod.elliptical(c["root_chord_m"], c["span_m"])
    return finmod.polygon(c["points"])


def _fin(c: dict, at, ang: float, parent, pl: Place, info: dict) -> Rigid:
    """One fin as a plate in the plane of the axis and the radial direction at `ang`."""
    rho = _density(c.get("material"))
    th = c["thickness_m"]
    pf = fin_planform(c)
    kappa = (c.get("airfoil") or {}).get("kappa") if isinstance(c.get("airfoil"), dict) else None
    vol = finmod.section_volume(pf, th, c["cross_section"], kappa, finmod.bevel_of(c))
    parts = []                                           # (mass, planform) in fin-local coordinates
    if pf.area > 0:
        parts.append((rho * vol, pf))
    tr = finmod.tab_rect(c.get("tab") or {}, pf.root_chord)
    if tr:
        tp = finmod.rect(*tr)
        parts.append((rho * th * tp.area, tp))
    fr = c.get("fillet_radius_m", 0.0)
    if fr > 0 and pf.root_chord > 0:
        fv = finmod.fillet_volume(fr, pf.root_chord)
        fp = finmod.rect(0.0, pf.root_chord, 0.0, fr * 0.2234)     # fillet centroid height (1 - pi/4)-section ~ 0.2234 r
        parts.append((_density(c.get("fillet_material")) * fv, fp))
    info["fin_area_m2"] = pf.area
    info["fin_volume_m3"] = vol
    rb = outer_radius_at(parent, max(at[0] - pl.parent_x, 0.0)) if parent is not None else 0.0
    ca, sa = math.cos(ang), math.sin(ang)
    total = Rigid()
    for m, p in parts:
        if m <= 0 or p.area <= 0:
            continue
        k = m / p.area
        # moments about the fin root leading edge, then the radial offset rb
        mx, my = k * p.area * p.cx, k * p.area * (p.cy + rb)
        sxx = k * p.sxx
        syy = k * (p.syy + 2 * rb * p.area * p.cy + rb * rb * p.area)
        sxy = k * (p.sxy + rb * p.area * p.cx)
        cx, cr = mx / m, my / m
        # tensor about the part's CG in (axial, radial, tangential) axes; thickness adds th^2/12
        vxx = sxx / m - cx * cx
        vrr = syy / m - cr * cr
        vxr = sxy / m - cx * cr
        vtt = th * th / 12.0
        Iloc = m * np.array([[vrr + vtt, -vxr, 0.0], [-vxr, vxx + vtt, 0.0], [0.0, 0.0, vxx + vrr]])
        R = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]], dtype=float)   # radial -> (y, z) at ang
        I = R @ Iloc @ R.T
        cpos = np.array([at[0] + cx, at[1] + cr * ca, at[2] + cr * sa])
        total = total + Rigid(m, cpos, I)
    return total


# ---------------------------------------------------------------------------------------- assembly

def _with_overrides(c: dict, own: Rigid, kids: Rigid, pl: Place) -> tuple[Rigid, bool]:
    ov = c.get("overrides") or {}
    n = max(len(pl.instances), 1)
    x_front = float(np.mean([i[0] for i in pl.instances])) if pl.instances else 0.0
    used = False
    if ov.get("mass_kg") is not None and not ov.get("mass_subtree"):
        own = _set_mass(own, ov["mass_kg"] * n, c, pl)
        used = True
    if ov.get("cg_m") is not None and not ov.get("cg_subtree") and own.m > 0:
        own = own.moved([x_front + ov["cg_m"] - own.c[0], 0.0, 0.0])
        used = True
    tot = own + kids
    if ov.get("mass_kg") is not None and ov.get("mass_subtree"):
        tot = _set_mass(tot, ov["mass_kg"] * n, c, pl)
        used = True
    if ov.get("cg_m") is not None and ov.get("cg_subtree") and tot.m > 0:
        tot = tot.moved([x_front + ov["cg_m"] - tot.c[0], 0.0, 0.0])
        used = True
    return tot, used


def _set_mass(b: Rigid, m: float, c: dict, pl: Place) -> Rigid:
    if b.m > 1e-12:
        return b.scaled(m / b.m)
    x = (pl.instances[0][0] if pl.instances else 0.0) + length_of(c) / 2.0
    return Rigid(m, np.array([x, 0.0, 0.0]), np.zeros((3, 3)))


def stage_numbers(rocket: dict) -> dict[str, int]:
    """Stage numbers as OpenRocket counts them: stages and boosters in tree order from the top, from 0."""
    out: dict[str, int] = {}
    for c, _ in walk(rocket):
        if c["type"] in ("stage", "booster"):
            out[c["id"]] = len(out)
    return out


def inactive_ids(rocket: dict, active_stages) -> set[str]:
    """Ids of every component in a stage that is not active in the configuration."""
    if active_stages is None:
        return set()
    act = set(active_stages)
    nums = stage_numbers(rocket)
    off: set[str] = set()
    for c, _ in walk(rocket):
        if c["id"] in nums and nums[c["id"]] not in act:
            off |= {k["id"] for k, _ in walk(c)}
    return off


def structure(design: dict, active_stages=None) -> dict:
    """DES-05: the structure (no motors): total rigid body and a row per component. `active_stages`
    (stage numbers, see stage_numbers) leaves out the stages a flight configuration does not fly."""
    rocket = design["rocket"]
    resolve_auto(rocket)
    places = place(rocket)
    rows: list[dict] = []
    off = inactive_ids(rocket, active_stages)

    def agg(c: dict, parent) -> Rigid:
        pl = places.get(c["id"])
        if pl is None or c["id"] in off:
            return Rigid()
        own, info = own_body(c, pl, parent)
        kids = Rigid()
        for ch in c["children"]:
            kids = kids + agg(ch, c)
        tot, used = _with_overrides(c, own, kids, pl)
        rows.append({"id": c["id"], "name": c["name"], "type": c["type"], "instances": len(pl.instances),
                     "own_mass_kg": own.m, "own_cg_x_m": float(own.c[0]) if own.m > 0 else None,
                     "subtree_mass_kg": tot.m, "subtree_cg_x_m": float(tot.c[0]) if tot.m > 0 else None,
                     "x_front_m": pl.instances[0][0] if pl.instances else None, "length_m": pl.length,
                     "override": used, **info})
        return tot

    body = agg(rocket, None)
    return {"body": body, "rows": rows, "places": places, "inactive": off}


def motors_body(design: dict, places: dict, motors: dict, which: str = "launch", off: set | None = None) -> tuple[Rigid, list]:
    """DES-05: the motors of one configuration as rigid bodies (mount id -> motor data)."""
    tot, rows = Rigid(), []
    for c, _ in walk(design["rocket"]):
        mm = c.get("motor_mount")
        if not mm or c["id"] not in motors or c["id"] not in places or c["id"] in (off or set()):
            continue
        mot = motors[c["id"]]
        m = mot[f"{which}_mass_kg"]
        L = mot["length_m"]
        cg = mot[f"{which}_cg_m"]
        r = mot.get("diameter_m", 2 * c.get("outer_radius_m", 0.0)) / 2.0
        pl = places[c["id"]]
        for (x, y, z, _) in pl.instances:
            front = x + pl.length + mm["overhang_m"] - L
            tot = tot + axisym(m, cg, m * r * r / 2.0, m * (3 * r * r + L * L) / 12.0, (front, y, z))
        rows.append({"mount_id": c["id"], "count": len(pl.instances), "mass_each_kg": m})
    return tot, rows


def rocket_length(design: dict, places: dict) -> float:
    ends = [pl.instances[0][0] + pl.length for pl in places.values()
            if pl.comp["type"] in BODY_TYPES and pl.instances]
    starts = [pl.instances[0][0] for pl in places.values() if pl.comp["type"] in BODY_TYPES and pl.instances]
    return (max(ends) - min(starts)) if ends else 0.0


def reference_diameter(design: dict) -> float:
    r = 0.0
    for c, _ in walk(design["rocket"]):
        if c["type"] in BODY_TYPES:
            r = max(r, fore_radius(c), aft_radius(c))
    return 2.0 * r


def tensor_report(b: Rigid) -> dict:
    """Inertia about the CG, body axes (x = roll axis). RocketPy: I11 = I22 pitch/yaw, I33 roll."""
    I = b.I
    return {"mass_kg": b.m, "cg_m": [float(v) for v in b.c], "inertia_kgm2": [[float(v) for v in row] for row in I],
            "ixx_roll": float(I[0, 0]), "iyy": float(I[1, 1]), "izz": float(I[2, 2]),
            "rocketpy_inertia": {"I11": float(I[1, 1]), "I22": float(I[2, 2]), "I33": float(I[0, 0]),
                                 "I12": float(-I[1, 2]), "I13": float(-I[1, 0]), "I23": float(-I[2, 0])}}


def _finite(b: Rigid) -> bool:
    return math.isfinite(b.m) and bool(np.all(np.isfinite(b.c))) and bool(np.all(np.isfinite(b.I)))


def compute(design: dict, motors: dict | None = None, active_stages=None) -> dict:
    """DES-05: structure, and with motors (mount id -> data) launch and burnout; per component rows.
    `active_stages`: the stage numbers a flight configuration flies (None: all)."""
    from .model import DesignError
    s = structure(design, active_stages)
    if not _finite(s["body"]):
        raise DesignError("NOT_FINITE", "the mass properties are not finite numbers (a size or density is out of range)")
    places = s["places"]
    out = {"structure": tensor_report(s["body"]), "components": s["rows"],
           "length_m": rocket_length(design, places), "reference_diameter_m": reference_diameter(design)}
    if motors:
        ml, rows = motors_body(design, places, motors, "launch", s["inactive"])
        mb, _ = motors_body(design, places, motors, "burnout", s["inactive"])
        out["launch"] = tensor_report(s["body"] + ml)
        out["burnout"] = tensor_report(s["body"] + mb)
        out["motors"] = rows
    return out
