"""STR-01: loads along the body in flight: shear, bending moment and axial force, and the stresses they give.

The rocket is a free body. At one instant the air pushes it sideways (nose, shoulders, boattails, body and fins at an angle of
attack) and along its axis (drag); the motor pushes at its mount. The rocket answers by accelerating sideways, turning and
accelerating along its axis, and its own mass resists: that inertia balances the outer forces exactly, so the shear force and
the bending moment are zero at both ends (rigid-body inertial relief). With x from the nose tip, forces to the same side
positive, p(x) the side load and m'(x) the mass per length:

    a = F / m,   w = M_cg / I,          V(x) = integral_0^x [p - m' (a + w (x_cg - s))] ds,      M(x) = integral_0^x V ds

Gravity acts on every part alike and gives no load in free flight. Axial force N(x) is positive in compression: what the
section must carry to push the part of the rocket ahead of it, N(x) = drag ahead of x + mass ahead of x (T - D) / m, less the
thrust once x is behind the mount.

Where the loads sit: slender-body lift along each nose cone, shoulder or boattail by the change of cross-section (Barrowman);
body lift at the angle of attack in proportion to the local diameter (Galejs' term of aero.barrowman); each fin set's force
over its root chord, with its resultant at the fins' centre of pressure; friction and pressure drag of a part along the part,
base drag at its rear end. A component's mass is spread over its length with its own centre of mass. All of it is carried by
the outer body; the stiffness of couplers and inner tubes is left out.

Numerically every load is a set of point loads at the Gauss points (three per cell) of a grid that has a node at every edge,
so the balance holds to rounding and the diagrams at the nodes are exact for piecewise polynomial loads.
"""

from __future__ import annotations

import math

import numpy as np

CELLS = 240
GAUSS_X = np.array([-math.sqrt(0.6), 0.0, math.sqrt(0.6)])
GAUSS_W = np.array([5.0, 8.0, 5.0]) / 18.0            # over a cell of unit length


# ----------------------------------------------------------------------------- shapes of a distributed quantity

def segment(x0: float, x1: float, cg: float) -> tuple[float, float, float, float]:
    """A unit amount spread over [x0, x1] with its centre at cg: (from, to, density at from, density at to), linear between.
    The centre in the middle third gives a trapezoid over the whole length, nearer an end a triangle against that end; a
    centre outside the part, or no length, gives a point (from = to)."""
    L = x1 - x0
    if L <= 1e-12 or not x0 <= cg <= x1:
        return cg, cg, 0.0, 0.0
    c = (cg - x0) / L
    if c > 2.0 / 3.0:
        s = x0 + L * (3.0 * c - 2.0)
        return (s, x1, 0.0, 2.0 / (x1 - s)) if x1 - s > 1e-9 else (cg, cg, 0.0, 0.0)
    if c < 1.0 / 3.0:
        e = x0 + 3.0 * L * c
        return (x0, e, 2.0 / (e - x0), 0.0) if e - x0 > 1e-9 else (cg, cg, 0.0, 0.0)
    b = 12.0 * (c - 0.5)
    return x0, x1, (1.0 - b / 2.0) / L, (1.0 + b / 2.0) / L


class Grid:
    """Nodes with one at every edge given, and three Gauss points in each cell."""

    def __init__(self, edges, length: float, cells: int = CELLS):
        e = sorted({round(float(x), 12) for x in edges if 0.0 <= x <= length} | {0.0, float(length)})
        nodes = [e[0]]
        for a, b in zip(e, e[1:]):
            if b - a < 1e-9:
                continue
            n = max(1, math.ceil((b - a) / length * cells))
            nodes += [a + (b - a) * i / n for i in range(1, n + 1)]
        self.length = float(length)
        self.nodes = np.array(nodes)
        self.h = np.diff(self.nodes)
        mid = 0.5 * (self.nodes[1:] + self.nodes[:-1])
        self.xg = (mid[:, None] + 0.5 * self.h[:, None] * GAUSS_X[None, :]).ravel()
        self.wg = (self.h[:, None] * GAUSS_W[None, :]).ravel()
        self.points: list[float] = []

    def spread(self, seg) -> tuple[np.ndarray, list[tuple[float, float]]]:
        """Amounts at the Gauss points of a unit segment, and point amounts [(x, amount)]."""
        a, b, fa, fb = seg
        if b - a <= 1e-12:
            return np.zeros_like(self.xg), [(min(max(a, 0.0), self.length), 1.0)]
        inside = (self.xg > a) & (self.xg < b)
        v = np.where(inside, (fa + (fb - fa) * (self.xg - a) / (b - a)) * self.wg, 0.0)
        s = float(v.sum())
        return (v / s if s > 0 else v), []

    def spread_fn(self, x0: float, x1: float, fn) -> np.ndarray:
        """Amounts at the Gauss points of a density fn(x) between x0 and x1 (not normalised)."""
        inside = (self.xg > x0) & (self.xg < x1)
        out = np.zeros_like(self.xg)
        if inside.any():
            out[inside] = np.asarray(fn(self.xg[inside]), float) * self.wg[inside]
        return out


class Distribution:
    """A quantity along the body: amounts at the grid's Gauss points plus point amounts."""

    def __init__(self, grid: Grid):
        self.g, self.q, self.pt = grid, np.zeros_like(grid.xg), []

    def add(self, amount: float, seg) -> "Distribution":
        v, pts = self.g.spread(seg)
        self.q = self.q + amount * v
        self.pt += [(x, amount * a) for x, a in pts]
        return self

    def add_fn(self, x0, x1, fn) -> "Distribution":
        self.q = self.q + self.g.spread_fn(x0, x1, fn)
        return self

    def all(self) -> tuple[np.ndarray, np.ndarray]:
        """Positions and amounts, point amounts last."""
        if not self.pt:
            return self.g.xg, self.q
        return np.concatenate([self.g.xg, [x for x, _ in self.pt]]), np.concatenate([self.q, [a for _, a in self.pt]])


def _cumulative(nodes: np.ndarray, x: np.ndarray, f: np.ndarray, x_max: float) -> tuple[np.ndarray, np.ndarray]:
    """At every node: the sum of the point loads at or ahead of it, and their moment about it. A load at the very end of the
    body counts at the last node, where the balance closes."""
    o = np.argsort(x, kind="stable")
    xs, fs = x[o], f[o]
    cf = np.concatenate([[0.0], np.cumsum(fs)])
    cm = np.concatenate([[0.0], np.cumsum(fs * xs)])
    k = np.searchsorted(xs, nodes, side="right")
    return cf[k], nodes * cf[k] - cm[k]


def balance(grid: Grid, mass: Distribution, side: Distribution, axial: Distribution, thrust: float, x_thrust: float) -> dict:
    """STR-01: the diagrams of one instant, with the residuals at the aft end (zero for a free body in balance)."""
    xm, m = mass.all()
    xs, p = side.all()
    xa, d = axial.all()
    M = float(m.sum())
    cg = float((m * xm).sum()) / M
    I = float((m * (xm - cg) ** 2).sum())
    F = float(p.sum())
    acc = F / M
    ang = float((p * (cg - xs)).sum()) / I if I > 0 else 0.0
    x = np.concatenate([xs, xm])
    f = np.concatenate([p, -m * (acc + ang * (cg - xm))])
    n = grid.nodes
    V, Mo = _cumulative(n, x, f, grid.length)
    ax = (thrust - float(d.sum())) / M
    Nf, _ = _cumulative(n, np.concatenate([xa, xm, [x_thrust]]), np.concatenate([d, m * ax, [-thrust]]), grid.length)
    vmax, mmax, nmax = float(np.abs(V).max()), float(np.abs(Mo).max()), float(np.abs(Nf).max())
    i = int(np.abs(Mo).argmax())
    return {"x_m": n, "shear_N": V, "moment_N_m": Mo, "axial_N": Nf, "mass_kg": M, "cg_x_m": cg, "pitch_inertia_kg_m2": I,
            "side_force_N": F, "side_acceleration_m_s2": acc, "angular_acceleration_rad_s2": ang, "axial_acceleration_m_s2": ax,
            "max_shear_N": vmax, "max_moment_N_m": mmax, "max_moment_x_m": float(n[i]), "max_axial_N": float(Nf.max()),
            "shear_residual_rel": float(V[-1]) / vmax if vmax > 0 else 0.0,
            "moment_residual_rel": float(Mo[-1]) / mmax if mmax > 0 else 0.0,
            "axial_residual_rel": float(Nf[-1]) / nmax if nmax > 0 else 0.0}


# ----------------------------------------------------------------------------- the rocket's distributions

def mass_segments(design: dict, stages=None) -> list[dict]:
    """The structure's mass, component by component, with the design's mass and CG overrides applied as design.massprops
    applies them (an override on a whole subtree scales and shifts everything inside it)."""
    from ..design import massprops as mp
    from ..design.model import clone
    d = clone(design)
    s = mp.structure(d, stages)
    rows = {r["id"]: r for r in s["rows"]}

    def parts(c: dict) -> list[dict]:
        r = rows.get(c["id"])
        if r is None:
            return []
        pl = s["places"][c["id"]]
        n = max(len(pl.instances), 1)
        x0s = [float(i[0]) for i in pl.instances] or [0.0]
        front = sum(x0s) / n
        L = float(pl.length)
        ov = c.get("overrides") or {}
        m, cg = float(r["own_mass_kg"]), r["own_cg_x_m"]
        if ov.get("mass_kg") is not None and not ov.get("mass_subtree"):
            if m <= 1e-12:
                cg = x0s[0] + L / 2.0
            m = float(ov["mass_kg"]) * n
        if ov.get("cg_m") is not None and not ov.get("cg_subtree") and m > 0:
            cg = front + float(ov["cg_m"])
        own = []
        if m > 0:
            for x0 in x0s:
                own.append({"id": c["id"], "name": c["name"], "type": c["type"], "mass_kg": m / n, "cg_x_m": x0 + (cg - front),
                            "x0_m": x0, "x1_m": x0 + L})
        kids = [k for ch in c["children"] for k in parts(ch)]
        out = own + kids
        if ov.get("mass_kg") is not None and ov.get("mass_subtree"):
            tot, want = sum(k["mass_kg"] for k in out), float(ov["mass_kg"]) * n
            if tot > 1e-12:
                out = [dict(k, mass_kg=k["mass_kg"] * want / tot) for k in out]
            elif want > 0:
                out = [{"id": c["id"], "name": c["name"], "type": c["type"], "mass_kg": want, "cg_x_m": x0s[0] + L / 2.0, "x0_m": x0s[0],
                        "x1_m": x0s[0] + L}]
        if ov.get("cg_m") is not None and ov.get("cg_subtree") and out:
            tot = sum(k["mass_kg"] for k in out)
            dx = front + float(ov["cg_m"]) - sum(k["mass_kg"] * k["cg_x_m"] for k in out) / tot if tot > 0 else 0.0
            out = [dict(k, cg_x_m=k["cg_x_m"] + dx, x0_m=k["x0_m"] + dx, x1_m=k["x1_m"] + dx) for k in out]
        return out
    # an assembly has no body of its own, and its children carry their own instances already
    return [p for p in parts(d["rocket"]) if p["mass_kg"] > 0]


def motor_segments(design: dict, motors: dict | None, stages=None) -> list[dict]:
    """Every motor as an empty case and its propellant: {burnout_kg, propellant_kg, their centres, x0, x1, x_thrust}."""
    from ..design import massprops as mp
    from ..design.model import clone, walk
    if not motors:
        return []
    d = clone(design)
    s = mp.structure(d, stages)
    out = []
    for c, _ in walk(d["rocket"]):
        mm, mot = c.get("motor_mount"), motors.get(c["id"])
        if not mm or mot is None or c["id"] in s["inactive"] or c["id"] not in s["places"]:
            continue
        pl = s["places"][c["id"]]
        ml, mb, L = float(mot["launch_mass_kg"]), float(mot["burnout_mass_kg"]), float(mot["length_m"])
        prop = max(ml - mb, 0.0)
        cb = float(mot["burnout_cg_m"])
        cp = (ml * float(mot["launch_cg_m"]) - mb * cb) / prop if prop > 1e-12 else cb
        block = [k for k in c["children"] if k["type"] == "engine_block"]
        for (x, y, z, _) in pl.instances:
            front = float(x) + float(pl.length) + float(mm["overhang_m"]) - L
            x_t = float(x) + float(pl.length)                          # the thrust ring at the mount's rear end
            if block:                                                  # or the engine block ahead of the motor
                bp = s["places"].get(block[0]["id"])
                x_t = float(bp.instances[0][0]) + float(bp.length) if bp and bp.instances else x_t
            out.append({"id": c["id"], "name": c["name"], "burnout_kg": mb, "propellant_kg": prop, "burnout_cg_m": front + cb,
                        "propellant_cg_m": front + cp, "x0_m": front, "x1_m": front + L, "x_thrust_m": x_t})
    return out


class Rocket:
    """The load model of one rocket: grid, mass and the shapes of every aerodynamic load."""

    def __init__(self, design: dict, motors: dict | None = None, stages=None, lit=None, cells: int = CELLS, aero_values: dict | None = None):
        from ..aero import geometry as geo
        self.model = m = geo.build(design, stages)
        self.x0 = float(m.x_front)
        self.aero_values = aero_values or {}
        self.length = float(m.length)
        self.mass_parts = mass_segments(design, stages)
        self.motors = motor_segments(design, motors, stages)
        edges = []
        segs = [(segment(p["x0_m"] - self.x0, p["x1_m"] - self.x0, p["cg_x_m"] - self.x0), p["mass_kg"]) for p in self.mass_parts]
        msegs = [(segment(k["x0_m"] - self.x0, k["x1_m"] - self.x0, k["burnout_cg_m"] - self.x0), k["burnout_kg"],
                  segment(k["x0_m"] - self.x0, k["x1_m"] - self.x0, k["propellant_cg_m"] - self.x0), k["propellant_kg"]) for k in self.motors]
        for s, _ in segs:
            edges += [s[0], s[1]]
        for a, _, b, _ in msegs:
            edges += [a[0], a[1], b[0], b[1]]
        for b in m.bodies:
            for i in b.instances:
                edges += [i[0] - self.x0, i[0] - self.x0 + b.length]
        for f in (*m.fins, *m.tube_fins):
            c = f.root_chord if hasattr(f, "root_chord") else f.length
            for i in f.instances:
                edges += [i[0] - self.x0, i[0] - self.x0 + c]
        lit_ids = set(lit) if lit else {k["id"] for k in self.motors}
        thr = [k["x_thrust_m"] - self.x0 for k in self.motors if k["id"] in lit_ids]
        self.x_thrust = min(max(sum(thr) / len(thr), 0.0), self.length) if thr else self.length
        self.grid = g = Grid(edges + [self.x_thrust], self.length, cells)
        self.structure = Distribution(g)
        for s, w in segs:
            self.structure.add(w, _clip(s, self.length))
        self.empty, self.propellant = Distribution(g), Distribution(g)
        for a, wa, b, wb in msegs:
            self.empty.add(wa, _clip(a, self.length))
            self.propellant.add(wb, _clip(b, self.length))
        # the slender-body lift per (2 q alpha): dS/dx; the body lift per (K q sin^2 alpha): the diameter
        self.potential, self.viscous = Distribution(g), Distribution(g)
        for b in m.bodies:
            for (x, _, _) in b.instances:
                a = x - self.x0
                s0, s1 = math.pi * b.r_fore ** 2, math.pi * b.r_aft ** 2
                if abs(s1 - s0) > 1e-15:
                    cp = (b.length * s1 - b.volume) / (s1 - s0)
                    fn = _area_slope(b, a)
                    v = g.spread_fn(a, a + b.length, fn)
                    t = float(v.sum())
                    if abs(t) > 0 and abs(float((v * (g.xg - a)).sum()) / t - cp) < 0.05 * b.length:
                        self.potential.q = self.potential.q + v * (s1 - s0) / t
                    else:                                               # a blunt profile the grid cannot follow: its resultant
                        self.potential.add(s1 - s0, segment(a, a + b.length, a + cp))
                self.viscous.add_fn(a, a + b.length, _diameter(b, a))

    def mass(self, burnt: float) -> Distribution:
        """The mass at a burnt fraction of the propellant."""
        d = Distribution(self.grid)
        k = 1.0 - min(max(burnt, 0.0), 1.0)
        d.q = self.structure.q + self.empty.q + k * self.propellant.q
        d.pt = self.structure.pt + self.empty.pt + [(x, k * a) for x, a in self.propellant.pt]
        return d

    def launch_mass(self) -> float:
        return float(sum(self.mass(0.0).all()[1]))

    def side(self, q: float, mach: float, alpha: float) -> tuple[Distribution, list[dict]]:
        """The side load at dynamic pressure q and angle alpha (rad), and each fin set's force."""
        from ..aero import barrowman as bm
        from ..aero.imported import fin_factor_at
        k_imp = fin_factor_at(self.aero_values, mach)                   # AER-04: the CN_alpha source the flight uses
        d = Distribution(self.grid)
        sa = math.sin(alpha)
        d.q = q * (2.0 * sa * self.potential.q + bm.BODY_LIFT_K * sa * sa * self.viscous.q)
        d.pt = [(x, q * 2.0 * sa * a) for x, a in self.potential.pt]
        fins = []
        rows = {r.id: r for r in bm.fin_rows(self.model, mach, alpha, 0.0) + bm.tube_fin_rows(self.model, mach, alpha)}
        for f in (*self.model.fins, *self.model.tube_fins):
            r = rows[f.id]
            force = q * self.model.ref_area * r.cn * k_imp
            xs = sorted({round(float(i[0]), 9) for i in f.instances})
            c = f.root_chord if hasattr(f, "root_chord") else f.length
            for x in xs:
                a = x - self.x0
                cp = a + (r.cp_x - f.instances[0][0])
                d.add(force / len(xs), _clip(segment(a, a + c, min(max(cp, a), a + c)), self.length))
            fins.append({"id": f.id, "name": f.name, "type": f.type if hasattr(f, "type") else "tube_fins", "force_N": force,
                         "extra": r.extra, "factor": k_imp, "alpha_eff_rad": min(abs(alpha), bm.STALL_ANGLE)})
        return d, fins

    def drag(self, total: float, mach: float, air=None, power_on: bool = False, motor_area: dict | None = None) -> Distribution:
        """The drag along the body: the build-up's own split between the parts, scaled to the flight's drag."""
        from ..aero import drag as dg
        d = Distribution(self.grid)
        b = dg.build_up(self.model, max(mach, 0.01), air, power_on, motor_area)
        if b["cd"] <= 0 or total <= 0:
            return d
        where = {}
        for p in self.model.bodies:
            where[p.id] = [(i[0] - self.x0, p.length) for i in p.instances]
        for p in (*self.model.fins, *self.model.tube_fins):
            c = p.root_chord if hasattr(p, "root_chord") else p.length
            where[p.id] = [(x - self.x0, c) for x in sorted({round(float(i[0]), 9) for i in p.instances})]
        for p in self.model.protuberances:
            where[p.id] = [(i[0] - self.x0, p.length) for i in p.instances]
        k = total / b["cd"]
        for r in b["rows"]:
            at = where.get(r["id"]) or [(0.0, self.length)]
            for a, L in at:
                along = (r["total"] - r["base"]) * k / len(at)     # a drag override has only a total
                if along:
                    d.add(along, _clip((a, a + L, 1.0 / L, 1.0 / L) if L > 1e-9 else (a, a, 0.0, 0.0), self.length))
                if r["base"]:
                    x = min(a + L, self.length)
                    d.pt.append((x, r["base"] * k / len(at)))
        return d

    def at(self, state: dict, air=None, motor_area: dict | None = None) -> dict:
        """STR-01: the diagrams of one instant. state: t_s, q_Pa, mach, alpha_rad, thrust_N, drag_N, burnt."""
        side, fins = self.side(state["q_Pa"], state["mach"], state["alpha_rad"])
        ax = self.drag(state["drag_N"], state["mach"], air, state["thrust_N"] > 0, motor_area)
        r = balance(self.grid, self.mass(state["burnt"]), side, ax, state["thrust_N"], self.x_thrust)
        r["x_m"] = r["x_m"] + self.x0
        r["max_moment_x_m"] += self.x0
        r["fins"] = fins
        r.update({k: state[k] for k in state})
        return r


def _clip(s, length: float):
    """A segment moved inside the body (a motor's overhang, a fin's rear corner): the part outside is carried at the end."""
    a, b, fa, fb = s
    if a >= length or b <= 0.0:
        x = min(max(a, 0.0), length)
        return x, x, 0.0, 0.0
    if b <= length + 1e-12 and a >= -1e-12:
        return max(a, 0.0), min(b, length), fa, fb
    c = (a * (2 * fa + fb) + b * (fa + 2 * fb)) / (3 * (fa + fb)) if fa + fb > 0 else 0.5 * (a + b)
    a1, b1 = max(a, 0.0), min(b, length)
    return segment(a1, b1, min(max(c, a1), b1))


def _area_slope(b, a: float):
    def fn(x):
        if b.radius_fn is None:
            return np.full_like(x, math.pi * (b.r_aft ** 2 - b.r_fore ** 2) / b.length)
        h = b.length * 1e-5
        lo, hi = np.clip(x - a - h, 0.0, b.length), np.clip(x - a + h, 0.0, b.length)
        return math.pi * (np.asarray(b.radius_fn(hi), float) ** 2 - np.asarray(b.radius_fn(lo), float) ** 2) / (hi - lo)
    return fn


def _diameter(b, a: float):
    def fn(x):
        if b.radius_fn is None:
            return 2.0 * (b.r_fore + (b.r_aft - b.r_fore) * (x - a) / b.length)
        return 2.0 * np.asarray(b.radius_fn(np.clip(x - a, 0.0, b.length)), float)
    return fn


# ----------------------------------------------------------------------------- stresses

def section_stress(axial: float, moment: float, shear: float, ro: float, ri: float) -> dict:
    """STR-01: a round section under compression N, bending M and shear V: the largest compressive and tensile stress at the
    outer fibre, and the mean shear stress doubled (a thin tube's peak)."""
    A = math.pi * (ro ** 2 - ri ** 2)
    I = math.pi / 4.0 * (ro ** 4 - ri ** 4)
    b = abs(moment) * ro / I
    return {"area_m2": A, "I_m4": I, "compression_Pa": axial / A + b, "tension_Pa": -axial / A + b, "shear_Pa": 2.0 * abs(shear) / A}


def fin_root(force: float, arm: float, root_chord: float, thickness: float) -> dict:
    """STR-01: the root of one fin as a solid clamped plate: bending moment, bending stress 6 M / (c t^2), mean shear."""
    M = force * arm
    return {"force_N": force, "arm_m": arm, "root_moment_N_m": M, "root_chord_m": root_chord, "thickness_m": thickness,
            "root_stress_Pa": 6.0 * M / (root_chord * thickness ** 2), "root_shear_Pa": force / (root_chord * thickness)}
