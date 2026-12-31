"""The air round the rocket's body: outline, mesh and case (CFD-04; ADR-032 decisions 9 to 11, 14).

Outline   the bodies on the axis of the active stages, nose to base, from the aerodynamic view of the design (aero/geometry.py). Fins, lugs, buttons, pods and boosters are left out and named.
          A step between two parts becomes a short slope whose pressure is reported and not counted. Behind the base the outline goes on straight, like a model on its sting: what a base feels does not
          come from a flow without friction, and stays with the drag build-up.
Mesh      one block: rows from the axis (ahead of the nose) or the skin to the far boundary, columns at one x each. Lengths in the body's largest radius, the tip of the nose at x = 0.
Air       pressures over the pressure ahead, densities over the density ahead, so the gas ahead is (1, M sqrt(g), 0, 1)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

from . import flow as F
from . import mesh as M
from .case import CaseError
from .gas import Gas, choked
from .post import Flow, _short, decode

GAMMA, MOLAR_MASS = 1.4, 0.0289647
AXIS, SKIN, AHEAD, FAR, BEHIND = 1, 2, 3, 4, 5                # boundary numbers
STEP_SLOPE = 1.0                                             # a step between two parts is this many times its own height long
MACH_MIN, MACH_MAX = 0.1, 5.0
POINTS_PART = 160                                            # points on the outline of a part
GROWTH_FAR = 1.09                                            # largest ratio of neighbouring rows
TIP = 0.25                                                   # length of the cells at the nose's tip over that of the body's


@dataclass
class Outline:
    """x and r in metres from the nose tip; parts: {id, name, x0, x1} and steps {"step": True}; left_out: names of what the flow does not see."""
    x: np.ndarray
    r: np.ndarray
    parts: list[dict[str, Any]]
    ref_area_m2: float
    left_out: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def length(self) -> float:
        return float(self.x[-1])

    @property
    def radius(self) -> float:
        return float(self.r.max())

    @property
    def base_radius(self) -> float:
        return float(self.r[-1])

    def as_dict(self) -> dict[str, Any]:
        return {"x_m": [float(f"{v:.7g}") for v in self.x], "r_m": [float(f"{v:.7g}") for v in self.r], "parts": self.parts, "ref_area_m2": self.ref_area_m2, "left_out": self.left_out, "notes": self.notes}

    @classmethod
    def from_dict(cls, d: dict) -> "Outline":
        return cls(np.asarray(d["x_m"], float), np.asarray(d["r_m"], float), [dict(p) for p in d["parts"]], float(d["ref_area_m2"]), list(d.get("left_out") or []), list(d.get("notes") or []))


def _put_together(profiles: Sequence[tuple[dict, np.ndarray, np.ndarray]], ref_area: float, left_out: list[str]) -> Outline:
    """profiles: ({id, name}, x, r) of the parts one behind the other, x from the nose tip."""
    xs, rs, parts, notes = [], [], [], []
    for n, (part, x, r) in enumerate(profiles):
        x, r = np.asarray(x, float).copy(), np.maximum(np.asarray(r, float), 0.0)
        if rs and abs(r[0] - rs[-1][-1]) > 1e-3 * max(r.max(), rs[-1].max()):              # a step: a slope at the front of the part behind it, or at the end of the part ahead when the body gets narrower
            h = abs(r[0] - rs[-1][-1])
            up = r[0] > rs[-1][-1]
            long = min(STEP_SLOPE * h, 0.25 * (x[-1] - x[0]))
            at = x[0] + long
            keep = x > at
            first = float(np.interp(at, x, r))
            parts.append({"id": None, "name": f"step ahead of {part['name']}" if up else f"step behind {profiles[n - 1][0]['name']}", "x0": float(x[0]), "x1": float(at), "step": True})
            notes.append(f"The step of {h * 1000:.3g} mm between {profiles[n - 1][0]['name']} and {part['name']} is drawn as a short slope. Its pressure drag is not counted.")
            x, r = np.concatenate([[at], x[keep]]), np.concatenate([[first], r[keep]])
        elif rs:
            x, r = x[1:], r[1:]
        parts.append({"id": part.get("id"), "name": part["name"], "x0": float(x[0] if not rs or parts and parts[-1].get("step") else xs[-1][-1]), "x1": float(x[-1])})
        xs.append(x)
        rs.append(r)
    return Outline(np.concatenate(xs), np.concatenate(rs), parts, ref_area, left_out, notes)


def _spaced(length: float, n: int) -> np.ndarray:
    """Points along a part, closer together at its front."""
    return length * (1 - np.cos(np.linspace(0, math.pi / 2, n + 1)))


def outline(model: Any) -> Outline:
    """The outline of an aerodynamic model (aero.geometry.build)."""
    on, off = [], []
    for b in model.bodies:
        for x, y, z in b.instances:
            (on if math.hypot(y, z) < 1e-6 else off).append((x, b))
    on.sort(key=lambda t: (t[0], t[1].length))
    if not on or on[-1][0] + on[-1][1].length - on[0][0] <= 0 or max(max(b.r_fore, b.r_aft) for _, b in on) <= 0:
        raise CaseError("NO_BODY", "the rocket has no body on its axis", why="the flow is worked out round a body of revolution: nose cone, tubes and transitions", fix="add a nose cone and a body tube on the Rocket Designer page", field="geometry_source")
    x0, profiles, end = on[0][0], [], on[0][0]
    for x, b in on:
        if b.length <= 0:
            continue
        if x < end - 1e-6:                                                  # inside or beside a part that is there already
            off.append((x, b))
            continue
        s = _spaced(b.length, POINTS_PART) if b.type != "body_tube" else np.array([0.0, b.length])
        r = np.asarray(b.radius_fn(s), float) if b.radius_fn is not None else np.interp(s, [0, b.length], [b.r_fore, b.r_aft])
        profiles.append(({"id": b.id, "name": b.name}, s + x - x0, r))
        end = x + b.length
    left = [f"{f.name}" for f in [*model.fins, *model.tube_fins, *model.protuberances]] + [b.name for _, b in off]
    return _put_together(profiles, float(model.ref_area), list(dict.fromkeys(left)))


def simple(name: str, calibres: float, body_calibres: float, *, diameter_m: float = 0.1, points: int = 400) -> Outline:
    """A cone or a tangent ogive of `calibres` on a cylinder: the bodies of the checks."""
    rb, ln = 0.5 * diameter_m, calibres * diameter_m
    s = _spaced(ln, points)
    if name == "cone":
        r = rb * s / ln
    else:
        rho = (rb * rb + ln * ln) / (2 * rb)
        r = np.sqrt(np.maximum(rho * rho - (ln - s) ** 2, 0)) + rb - rho
        r[0], r[-1] = 0.0, rb
    parts = [({"id": "nose", "name": name}, s, r)]
    if body_calibres > 0:
        parts.append(({"id": "cylinder", "name": "cylinder"}, np.array([ln, ln + body_calibres * diameter_m]), np.array([rb, rb])))
    return _put_together(parts, math.pi * rb * rb, [])


def outline_key(o: dict | Outline) -> str:
    """The outline as a short text, to see whether the rocket's outside has changed since (0.01 mm)."""
    import hashlib
    d = o.as_dict() if isinstance(o, Outline) else o
    text = ";".join(f"{x * 1e5:.0f},{r * 1e5:.0f}" for x, r in zip(d["x_m"], d["r_m"])) + f"|{d['ref_area_m2'] * 1e8:.0f}"
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def air(altitude_m: float) -> Gas:
    """The air ahead as a Gas: its pressure and temperature stand where a nozzle has chamber pressure and total temperature."""
    from ..aero.drag import R_AIR, isa
    a = isa(altitude_m)
    return Gas(GAMMA, a.pressure_Pa, math.sqrt(R_AIR * a.temperature_K) / choked(GAMMA), MOLAR_MASS)


# ----------------------------------------------------------------------------- mesh

def far_radius(length: float, machs: Sequence[float]) -> float:
    """Distance of the outer boundary from the axis, in body radii: a disturbance that comes back from there meets the body behind its end; wide below and near the speed of sound."""
    low = min(machs)
    if low < 1.15:
        return max(12.0, 0.6 * length)
    return max(6.0, min(0.6 * length, 0.62 * length / math.sqrt(low * low - 1)))


def body_mesh(o: Outline, cells: int, machs: Sequence[float]) -> M.Mesh:
    """About `cells` cells round the outline, for all the Mach numbers of a sweep."""
    s = o.radius
    x, r = o.x / s, o.r / s
    end = float(x[-1])
    far = far_radius(end, machs)
    low = min(machs)
    ahead = max(1.5, 0.35 * far) if low > 1.15 else max(8.0, 0.5 * far)
    behind = max(3.0, 0.12 * end) if low > 1.15 else max(8.0, 0.4 * far)

    def wall(t):
        return np.where(t < 0, 0.0, np.interp(t, x, r))
    corners = np.array([p["x0"] / s for p in o.parts] + [p["x1"] / s for p in o.parts])
    steep = np.unique(np.round(corners[corners > 0], 9))                    # joints, where the outline may turn

    def size(t):                                                           # lengths of the cells: short at the tip and at joints, long far ahead and behind
        t = np.asarray(t, float)
        body = np.minimum(TIP + 0.12 * np.maximum(t, 0), 1.0)
        near = np.min(np.abs(t[..., None] - steep), axis=-1) if len(steep) else np.full(t.shape, 1e9)
        body = np.minimum(body, 0.35 + 0.12 * near)
        body = np.where(t < 0, TIP + 0.12 * -t, body)
        return np.where(t > end, np.minimum(body, 1.0) + 0.15 * np.maximum(t - end, 0), body)
    long = M._weight(-ahead, end + behind, size)
    aspect = 5.0                                                           # length of a cell of the body over the height of the row at the skin
    lo, hi = 0.002, 2.0

    def plan(h):
        rows = len(M._stretched(h, far, GROWTH_FAR)) - 1
        return rows, max(24, round(long / (aspect * h)))
    for _ in range(60):
        h = math.sqrt(lo * hi)
        a, b = plan(h)
        lo, hi = (h, hi) if a * b > cells else (lo, h)
    h = hi
    nj, _ = plan(h)
    ni = max(24, round(cells / nj))
    xs = M._march(-ahead, end + behind, ni, size)
    for at in [0.0, *steep]:                                               # columns at the tip and at the joints
        if xs[0] < at < xs[-1]:
            k = int(np.argmin(np.abs(xs - at)))
            if 0 < k < len(xs) - 1:
                xs[k] = at
    xs = np.unique(xs)
    d = M._stretched(h, far, GROWTH_FAR)
    spec = {"kind": "body", "x": xs.tolist(), "wall": wall(xs).tolist(), "rows": (d / d[-1]).tolist(), "far": far, "body": [int(np.argmin(np.abs(xs))), int(np.argmin(np.abs(xs - end)))], "scale_m": s}
    return from_spec(spec)


def from_spec(spec: dict) -> M.Mesh:
    x, w, s = (np.asarray(spec[k], float) for k in ("x", "wall", "rows"))
    y = w + np.outer(s, spec["far"] - w)
    return M.Mesh(np.broadcast_to(x, y.shape).copy(), y, np.zeros((len(s) - 1, len(x) - 1), bool), True, None, None, spec)


# ----------------------------------------------------------------------------- case

def ahead(mach: float) -> tuple[float, float, float, float]:
    return 1.0, mach * math.sqrt(GAMMA), 0.0, 1.0


def on_mesh(m: M.Mesh, gas: Gas, mach: float, *, U0: np.ndarray | None = None, name: str = "") -> F.Case:
    """The flow at one Mach number on a mesh that exists; U0: a finished flow of a neighbouring Mach number to start from."""
    nj, ni = m.shape
    a, b = m.spec["body"]
    below = np.where(np.arange(ni) < a, AXIS, SKIN)
    I, J = M.codes(m.blank, imin=AHEAD, imax=BEHIND, jmin=below, jmax=FAR)
    w = ahead(mach)
    slots = [(F.SLIP, (0.0,) * 4), (F.SLIP, (0.0,) * 4), (F.FIXED, w), (F.FIXED, w), (F.BACKPRESS, (1.0, 1.0, 0.0, 0.0))]
    if U0 is None:
        geo = M.geometry(m)
        wall = np.asarray(m.spec["wall"])
        slope = np.diff(wall) / np.diff(m.x[0])
        rc = 0.5 * (wall[1:] + wall[:-1])
        turn = np.arctan(slope) * np.clip(rc / np.maximum(geo["cy"], 1e-12), 0, 1)              # along the skin, straight far from it
        q = w[1]
        U0 = F.conserved(np.ones((nj, ni)), q * np.cos(turn), q * np.sin(turn), 1.0, GAMMA)
    s = m.spec["scale_m"]
    scale = {"length_m": s, "pressure_Pa": gas.p0_Pa, "density_kg_m3": gas.rho0, "velocity_m_s": gas.velocity, "temperature_K": gas.t0_K, "time_s": s / gas.velocity}
    meta = {"scale": scale, "ambient_p": 1.0, "ambient_rho": 1.0, "exit_radius": 1.0, "exit_mach_1d": mach, "domain": "body", "pe_over_pa_1d": None, "throat_reynolds": None, "mach": mach, "body": [a, b]}
    return F.Case(m, GAMMA, slots, I, J, U0, name=name or f"Mach {mach:g}", watch="body", meta=meta)


def scaled(U: np.ndarray, old: float, new: float) -> np.ndarray:
    """A finished flow as the start of the next Mach number: velocities in the ratio of the two, pressures' distance from the pressure ahead in its square."""
    W = F.primitive(np.asarray(U, float), GAMMA)
    k = new / old
    p = np.maximum(1 + (W[..., 3] - 1) * min(k * k, 4.0), 0.05)
    return F.conserved(W[..., 0] * (p / W[..., 3]) ** (1 / GAMMA), W[..., 1] * k, W[..., 2] * k, p, GAMMA)


# ----------------------------------------------------------------------------- drag

def skin_force(c: F.Case, FJ: np.ndarray) -> np.ndarray:
    """Axial force of the gauge pressure on every column of the skin, per radian (units of the case)."""
    m = c.mesh
    a, b = c.meta["body"]
    w = np.asarray(m.spec["wall"])
    return -FJ[0, a:b, 1] - 0.5 * np.diff(w[a:b + 1] ** 2)


def drag_scale(c: F.Case, ref_area_m2: float) -> dict[str, float]:
    """From the skin's force in a run's samples to the drag coefficient, steps between parts included: cd = (force - less) * per."""
    a, b = c.meta["body"]
    w, s = np.asarray(c.mesh.spec["wall"]), c.mesh.spec["scale_m"]
    return {"per": float(2 * math.pi * s * s / (0.5 * GAMMA * c.meta["mach"] ** 2 * ref_area_m2)), "less": float(0.5 * (w[b] ** 2 - w[a] ** 2))}


def drag(c: F.Case, FJ: np.ndarray, o: Outline) -> dict[str, Any]:
    """Pressure drag of the body on the reference area: {cd, parts: [{id, name, cd, step}], cd_steps}."""
    a, b = c.meta["body"]
    s = c.mesh.spec["scale_m"]
    f = skin_force(c, FJ)
    q = 0.5 * GAMMA * c.meta["mach"] ** 2
    k = 2 * math.pi * s * s / (q * o.ref_area_m2)
    x = np.asarray(c.mesh.x[0, a:b + 1]) * s
    mid = 0.5 * (x[1:] + x[:-1])
    rows, taken = [], np.zeros(len(mid), bool)
    for n, p in enumerate(o.parts):
        here = (mid >= p["x0"]) & (mid < p["x1"]) & ~taken if n < len(o.parts) - 1 else ~taken
        taken |= here
        rows.append({"id": p["id"], "name": p["name"], "cd": float(k * f[here].sum()), "step": bool(p.get("step"))})
    return {"cd": sum(r["cd"] for r in rows if not r["step"]), "parts": rows, "cd_steps": sum(r["cd"] for r in rows if r["step"])}


# ----------------------------------------------------------------------------- what the finished flow says

class BodyFlow(Flow):
    """The flow round a body at one Mach number: lines that begin far ahead, pressure along the skin, drag by part."""
    shape: Outline

    @classmethod
    def of(cls, values: dict) -> "BodyFlow":
        g, m = values["gas"], from_spec(values["mesh"]["spec"])
        gas = Gas(g["gamma"], g["p0_Pa"], g["cstar_m_s"], g["molar_mass_kg_mol"])
        out = cls(on_mesh(m, gas, values["case"]["mach"]), decode(values["field"], ~m.blank), gas)
        out.shape = Outline.from_dict(values["body"]["outline"])
        return out

    @property
    def reference_q(self) -> float:
        """Dynamic pressure of the air ahead, over its pressure."""
        return 0.5 * GAMMA * self.case.meta["mach"] ** 2

    def streamlines(self, count: int = 12) -> list[list[list[float]]]:
        """Lines of the flow evenly spaced far ahead, out to three body radii."""
        q = ahead(self.case.meta["mach"])[1]
        return self.lines_of_flow([0.5 * q * (3.0 * (k + 0.5) / count) ** 2 for k in range(count)])

    def lines(self) -> dict[str, Any]:
        """Pressure, pressure coefficient and Mach number along the skin; x from the nose tip."""
        a, b = self.case.meta["body"]
        geo, L, s = self.geo, self.scale["length_m"], self.scale
        W = self.W[0, a:b]
        return {"skin": {"x_m": _short(geo["cx"][0, a:b] * L), "r_m": _short(geo["cy"][0, a:b] * L), "p_Pa": _short(W[:, 3] * s["pressure_Pa"]), "cp": _short((W[:, 3] - 1) / self.reference_q),
                         "mach": _short(np.sqrt((W[:, 1] ** 2 + W[:, 2] ** 2) * W[:, 0] / (GAMMA * W[:, 3])))}}

    def balance(self) -> float:
        """What flows out of the mesh over what flows in, less one."""
        FI, FJ = self.fluxes[0][..., 0], self.fluxes[1][..., 0]
        through = np.concatenate([-FI[:, 0], FI[:, -1], FJ[-1]])
        into = -through[through < 0].sum()
        return float(through[through > 0].sum() / into - 1)

    def drag(self) -> dict[str, Any]:
        return drag(self.case, self.fluxes[1], self.shape)

    def outlines(self) -> list[dict[str, Any]]:
        return body_outlines(self.case.mesh, self.scale["length_m"])


def body_outlines(m: M.Mesh, L: float) -> list[dict[str, Any]]:
    a, b = m.spec["body"]
    x, w = np.asarray(m.spec["x"]), np.asarray(m.spec["wall"])
    body = [[float(p * L), float(q * L)] for p, q in zip(x[a:b + 1], w[a:b + 1])]
    return [{"kind": "body", "points": [*body, [body[-1][0], 0.0], [body[0][0], 0.0]]}, {"kind": "sting", "points": [[float(p * L), float(q * L)] for p, q in zip(x[b:], w[b:])]}]
