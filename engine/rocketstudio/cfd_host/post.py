"""What a finished flow says: fields, probes, lines, streamlines, thrust, forces, balances, comparison with one-dimensional flow, screening (CFD-06, CFD-07, CFD-10; ADR-031 decisions 3, 12 to 14, 18).

The graphics card hands back 32-bit numbers without units; here everything is worked out again from them with 64-bit numbers and in SI."""

from __future__ import annotations

import base64
import math
import zlib
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from ..nozzle import separation
from . import case as C
from . import flow as F
from . import mesh as M
from .gas import Gas, choked, mach_of_pressure, static

G0 = 9.80665
FLOWS = 0.01                     # share of the choked mass flow below which nothing flows out yet
FIELDS = {                       # id: (name, unit, scale on the page)
    "mach": ("Mach number", "", "linear"),
    "pressure_Pa": ("Static pressure", "Pa", "log"),
    "density_kg_m3": ("Density", "kg/m3", "log"),
    "temperature_K": ("Temperature", "K", "linear"),
    "speed_m_s": ("Speed", "m/s", "linear"),
    "axial_velocity_m_s": ("Axial velocity", "m/s", "linear"),
    "radial_velocity_m_s": ("Radial velocity", "m/s", "linear"),
    "pressure_coefficient": ("Pressure coefficient", "", "linear"),
    "density_gradient": ("Density gradient (schlieren)", "", "log"),
}
FIELDS_TURBULENT = {"eddy_viscosity_ratio": ("Eddy viscosity over the gas's own", "", "linear")}
EVERY = {**FIELDS, **FIELDS_TURBULENT}
VECTOR = "velocity_m_s"


# ----------------------------------------------------------------------------- a field as text

def encode(W: np.ndarray, gas: np.ndarray) -> dict:
    """The four numbers of every cell that holds gas, as 32-bit numbers with their bytes sorted by place, compressed."""
    a = np.ascontiguousarray(W[gas].T, dtype="<f4")
    b = a.view(np.uint8).reshape(a.size, 4).T.copy()
    return {"cells": int(gas.sum()), "of": ["density", "axial velocity", "radial velocity", "pressure"], "encoding": "float32, little endian, one quantity after the other, bytes sorted by place, zlib, base64",
            "data": base64.b64encode(zlib.compress(b.tobytes(), 6)).decode("ascii")}


def encode_eddy(nu: np.ndarray, gas: np.ndarray) -> dict:
    """The turbulence model's own quantity of every cell that holds gas, in the case's units, packed like the field."""
    a = np.ascontiguousarray(nu[gas], dtype="<f4")
    return {"cells": int(gas.sum()), "of": "nu~ of Spalart and Allmaras over throat radius and sqrt(p0 / rho0)", "encoding": "float32, little endian, bytes sorted by place, zlib, base64",
            "data": base64.b64encode(zlib.compress(a.view(np.uint8).reshape(a.size, 4).T.copy().tobytes(), 6)).decode("ascii")}


def decode_eddy(f: dict, gas: np.ndarray) -> np.ndarray:
    n, b = int(gas.sum()), np.frombuffer(zlib.decompress(base64.b64decode(f["data"])), dtype=np.uint8)
    if b.size != 4 * n:
        raise ValueError("the stored turbulence does not belong to this mesh")
    out = np.zeros(gas.shape)
    out[gas] = b.reshape(4, n).T.copy().view("<f4").reshape(n)
    return out


def decode(f: dict, gas: np.ndarray) -> np.ndarray:
    n = int(f["cells"])
    if n != int(gas.sum()):
        raise ValueError("the stored field does not belong to this mesh")
    b = np.frombuffer(zlib.decompress(base64.b64decode(f["data"])), dtype=np.uint8)
    if b.size != 16 * n:
        raise ValueError("the stored field is not complete")
    a = b.reshape(4, 4 * n).T.copy().view("<f4").reshape(4, n)
    out = np.ones(gas.shape + (4,))
    out[..., 1:3] = 0.0
    out[gas] = a.T
    return out


# ----------------------------------------------------------------------------- one flow

@dataclass
class Flow:
    """A case with its state W (density, velocities, pressure; without units)."""
    case: F.Case
    W: np.ndarray
    gas: Gas

    @classmethod
    def of(cls, values: dict) -> Flow:
        """From a stored result: the nozzle's flow, or a port's (port.PortFlow) or a body's (body.BodyFlow)."""
        source = values["case"].get("source")
        if source in ("solid", "design") and cls is Flow:
            from . import body, port
            return (port.PortFlow if source == "solid" else body.BodyFlow).of(values)
        g, k, m = values["gas"], values["case"], M.from_spec(values["mesh"]["spec"])
        gas = Gas(g["gamma"], g["p0_Pa"], g["cstar_m_s"], g["molar_mass_kg_mol"])
        c = C.on_mesh(m, gas, values["mesh"]["throat_radius_m"], ambient_p_Pa=k["ambient_p_Pa"], ambient_T_K=k["ambient_T_K"], laminar=k["model"] == "laminar", t_end_s=k["t_end_s"],
                      turbulent=k["model"] == "turbulent", nu0=decode_eddy(values["eddy"], ~m.blank) if k["model"] == "turbulent" else None)
        return cls(c, decode(values["field"], ~m.blank), gas)

    @property
    def scale(self) -> dict:
        return self.case.meta["scale"]

    @cached_property
    def geo(self) -> dict:
        return M.geometry(self.case.mesh)

    @cached_property
    def there(self) -> np.ndarray:
        return ~self.case.mesh.blank

    @cached_property
    def solver(self) -> F.Solver:
        """The engine's solver of this case; a turbulent one with the wall's shear of this flow."""
        s = F.Solver(self.case)
        if s.turb:
            s.turb.near_wall(np.where(self.there[..., None], self.W, 1.0))
        return s

    @property
    def names(self) -> dict:
        """The quantities this flow has."""
        return EVERY if self.case.turbulent else FIELDS

    @cached_property
    def fluxes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """(all through the i faces, all through the j faces, friction's part of each)."""
        s = self.solver
        U = np.where(self.there[..., None], F.conserved(*(self.W[..., k] for k in range(4)), self.case.gamma), s.U)
        _, FI, FJ = s.residual(U)
        if not self.case.laminar:
            return FI, FJ, 0 * FI, 0 * FJ
        W = F.primitive(U, s.g)
        return FI, FJ, -s._viscous(W, "i"), -s._viscous(W, "j")

    # ------------------------------------------------------------------ fields
    def field(self, name: str) -> np.ndarray:
        """One quantity per cell in SI; empty cells are not a number."""
        rho, u, v, p = (self.W[..., k] for k in range(4))
        s, g = self.scale, self.case.gamma
        if name == "mach":
            q = np.sqrt((u * u + v * v) * rho / (g * p))
        elif name == "pressure_Pa":
            q = p * s["pressure_Pa"]
        elif name == "density_kg_m3":
            q = rho * s["density_kg_m3"]
        elif name == "temperature_K":
            q = p / rho * s["temperature_K"]
        elif name == "speed_m_s":
            q = np.hypot(u, v) * s["velocity_m_s"]
        elif name == "axial_velocity_m_s":
            q = u * s["velocity_m_s"]
        elif name == "radial_velocity_m_s":
            q = v * s["velocity_m_s"]
        elif name == "pressure_coefficient":
            q = (p - self.case.meta["ambient_p"]) / self.reference_q
        elif name == "density_gradient":
            q = self.gradient * self.case.meta["exit_radius"] / rho
        elif name == "eddy_viscosity_ratio" and self.case.turbulent:
            t = self.solver.turb
            q = t.mut / (rho * t._nu(np.where(self.there[..., None], self.W, 1.0)))
        else:
            raise KeyError(name)
        return np.where(self.there, q, np.nan)

    @property
    def reference_q(self) -> float:
        """Dynamic pressure of the one-dimensional flow in the exit plane, over the chamber pressure."""
        p, rho, q = static(self.case.meta["exit_mach_1d"], self.case.gamma)
        return 0.5 * rho * q * q

    @cached_property
    def gradient(self) -> np.ndarray:
        """Size of the density's gradient from the neighbours of every cell."""
        g, c, rho = self.geo, self.case, self.W[..., 0]
        r, l, u, d = M.neighbours(c.I, c.J)

        def across(q, a, b, axis):
            return M._shift(q, a, 1, axis) - M._shift(q, b, -1, axis)
        x1, y1, q1 = (across(q, r, l, 1) for q in (g["cx"], g["cy"], rho))
        x2, y2, q2 = (across(q, u, d, 0) for q in (g["cx"], g["cy"], rho))
        D = x1 * y2 - x2 * y1
        D = np.where(np.abs(D) > 0, D, 1.0)
        return np.hypot((q1 * y2 - q2 * y1) / D, (q2 * x1 - q1 * x2) / D)

    def ranges(self) -> dict:
        """Smallest and largest value of every field, and the range that holds 99 % of the cells, for the colours."""
        out = {}
        for k in self.names:
            q = self.field(k)[self.there]
            lo, hi = np.percentile(q, (0.5, 99.5))
            out[k] = {"min": float(q.min()), "max": float(q.max()), "low": float(lo), "high": float(hi)}
        return out

    # ------------------------------------------------------------------ places
    def cell_at(self, x_m: float, r_m: float) -> tuple[int, int] | None:
        """(row, column) of the cell at a place, or None outside the gas. The mirrored half is the same flow."""
        m, L = self.case.mesh, self.scale["length_m"]
        x, y = x_m / L, abs(r_m) / L
        xs = m.x[0]
        if not xs[0] <= x <= xs[-1]:
            return None
        i = min(int(np.searchsorted(xs, x, side="right")) - 1, len(xs) - 2)
        t = (x - xs[i]) / (xs[i + 1] - xs[i])
        inside = i < (m.i_exit if m.i_exit is not None else len(xs))
        rows = m.nj_in if inside and m.nj_in is not None else m.shape[0]
        ys = m.y[:rows + 1, i] * (1 - t) + m.y[:rows + 1, i + 1] * t
        if y > ys[-1] * (1 + 1e-12) or y < ys[0]:
            return None
        j = min(int(np.searchsorted(ys, y, side="right")) - 1, rows - 1)
        return None if m.blank[j, i] else (j, i)

    def probe(self, x_m: float, r_m: float) -> dict | None:
        at = self.cell_at(x_m, r_m)
        if at is None:
            return None
        g, L = self.geo, self.scale["length_m"]
        return {"x_m": x_m, "r_m": r_m, "cell": [int(at[0]), int(at[1])], "centre_m": [float(g["cx"][at] * L), float(g["cy"][at] * L)], "values": {k: float(self._all[k][at]) for k in self.names}}

    @cached_property
    def _all(self) -> dict:
        return {k: self.field(k) for k in self.names}

    def line(self, a: tuple[float, float], b: tuple[float, float], n: int = 200) -> dict:
        """Every field along a straight line; None outside the gas."""
        t = np.linspace(0.0, 1.0, n)
        x, r = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        cells = [self.cell_at(float(p), float(q)) for p, q in zip(x, r)]
        return {"distance_m": (t * math.hypot(b[0] - a[0], b[1] - a[1])).tolist(), "x_m": x.tolist(), "r_m": r.tolist(),
                "fields": {k: [None if c is None else float(q[c]) for c in cells] for k, q in self._all.items()}}

    def streamlines(self, count: int = 12) -> list[list[list[float]]]:
        """Lines of equal mass flow from the axis, evenly spaced in the throat; of a steady flow only."""
        total = self.fluxes[0][:self.case.mesh.nj_in, 0, 0].sum()
        return self.lines_of_flow([total * ((k + 0.5) / count) ** 2 for k in range(count)])

    def lines_of_flow(self, wants: list[float]) -> list[list[list[float]]]:
        """Lines below which these mass flows pass, column by column from the lowest row. A line whose gas is made on the way (a burning wall) begins where that much has been made."""
        m, L = self.case.mesh, self.scale["length_m"]
        FI = self.fluxes[0][..., 0]
        out = []
        psi = np.concatenate([np.zeros((1, FI.shape[1])), np.cumsum(np.where(self.case.I == M.CLOSED, 0.0, FI), axis=0)])
        psi = np.maximum.accumulate(psi, axis=0)
        for want in wants:
            pts = []
            for i in range(psi.shape[1]):
                rows = (m.nj_in if i <= m.i_exit else m.shape[0]) if m.i_exit is not None else m.shape[0]
                col = psi[:rows + 1, i]
                if col[-1] < want:
                    if pts:
                        break
                    continue
                j = max(1, int(np.searchsorted(col, want)))
                t = (want - col[j - 1]) / (col[j] - col[j - 1]) if col[j] > col[j - 1] else 0.0
                y0, y1 = m.y[j - 1, i], m.y[j, i]
                y = math.sqrt(max(0.0, y0 * y0 + t * (y1 * y1 - y0 * y0))) if m.axi else y0 + t * (y1 - y0)
                if not pts and i and psi[-1, i - 1] < want:
                    top = float(m.y[int(np.nonzero(~m.blank[:, i - 1])[0][-1]) + 1, i - 1])
                    if 0.8 * top < y <= top * (1 + 1e-6):                   # from the bore itself; gas of an end face begins on that face
                        s = (want - psi[-1, i - 1]) / (col[-1] - psi[-1, i - 1])
                        pts.append([float((m.x[0, i - 1] + s * (m.x[0, i] - m.x[0, i - 1])) * L), top * L])
                pts.append([float(m.x[0, i] * L), float(y * L)])
            if len(pts) > 1:
                out.append(pts)
        return out

    # ------------------------------------------------------------------ numbers
    def exit(self) -> dict:
        """The exit plane, from what flows through it."""
        m, s, g = self.case.mesh, self.scale, self.case.gamma
        ie, nj = m.i_exit, m.nj_in
        FI = self.fluxes[0]
        out, first = FI[:nj, ie], FI[:nj, 0]
        W = self.W[:nj, ie - 1]
        mass = out[:, 0]
        mach = np.sqrt((W[:, 1] ** 2 + W[:, 2] ** 2) * W[:, 0] / (g * W[:, 3]))
        area = self.geo["SI"][:nj, ie]
        two = 2 * math.pi
        unit_f, unit_m = s["pressure_Pa"] * s["length_m"] ** 2, s["density_kg_m3"] * s["velocity_m_s"] * s["length_m"] ** 2
        ae = math.pi * self.case.meta["exit_radius"] ** 2
        vac = two * out[:, 1].sum()
        mdot = two * mass.sum()
        at = math.pi
        flows = mdot > FLOWS * at * choked(g)                 # a sudden start stopped before the gas reached the exit has no specific impulse
        weight = mass if flows else area
        return {"thrust_vac_N": float(vac * unit_f), "thrust_N": float((vac - self.case.meta["ambient_p"] * ae) * unit_f), "mdot_kg_s": float(mdot * unit_m), "mdot_in_kg_s": float(two * first[:, 0].sum() * unit_m),
                "mach": float((mach * weight).sum() / weight.sum()), "pressure_Pa": float((W[:, 3] * area).sum() / area.sum() * s["pressure_Pa"]), "pressure_wall_Pa": float(W[-1, 3] * s["pressure_Pa"]),
                "velocity_m_s": float(((out[:, 1].sum() - (W[:, 3] * area).sum()) / mass.sum() if flows else (W[:, 1] * area).sum() / area.sum()) * s["velocity_m_s"]),
                "isp_vac_s": float(vac / mdot * s["velocity_m_s"] / G0) if flows else None, "isp_s": float((vac - self.case.meta["ambient_p"] * ae) / mdot * s["velocity_m_s"] / G0) if flows else None,
                "cf_vac": float(vac / at), "cf": float((vac - self.case.meta["ambient_p"] * ae) / at)}

    def forces(self) -> dict:
        """CFD-10. Axial force of the gas on every part, forwards positive; round flow without an angle has no side force and no moment."""
        m, s = self.case.mesh, self.scale
        FI, FJ, VI, VJ = self.fluxes
        ie, nj = m.i_exit, m.nj_in
        unit = 2 * math.pi * s["pressure_Pa"] * s["length_m"] ** 2
        wall = np.abs(self.case.J[nj, :ie]) == C.WALL
        xc = 0.5 * (m.x[0, :ie] + m.x[0, 1:ie + 1])
        push, rub = -(FJ - VJ)[nj, :ie, 1] * wall, -VJ[nj, :ie, 1] * wall
        rows = [("inlet", "Chamber end (injector or grain)", FI[:nj, 0, 1].sum()), ("convergent", "Convergent part, pressure", push[xc < 0].sum()), ("divergent", "Divergent part, pressure", push[xc >= 0].sum())]
        if self.case.laminar:
            rows.append(("friction", "Friction on the wall", rub.sum()))
        rows.append(("ambient", "Ambient pressure on the outside", -0.5 * self.case.meta["ambient_p"] * self.case.meta["exit_radius"] ** 2))
        total = sum(r[2] for r in rows)
        table = [{"id": k, "part": t, "axial_N": float(q * unit), "normal_N": 0.0, "moment_Nm": 0.0} for k, t, q in rows]
        table.append({"id": "total", "part": "Thrust", "axial_N": float(total * unit), "normal_N": 0.0, "moment_Nm": 0.0})
        return {"rows": table, "moment_about": "throat", "pitch_damping_Nms": 0.0, "note": "The flow is round and comes without an angle, so normal force, pitching moment and pitch damping are zero."}

    def one_dimensional(self, divergence: float | None) -> dict:
        """The same nozzle with one-dimensional flow, its thrust reduced by the contour's divergence factor."""
        g, s, eps = self.case.gamma, self.scale, self.case.meta["exit_radius"] ** 2
        me = self.case.meta["exit_mach_1d"]
        p, rho, q = static(me, g)
        at = math.pi * s["length_m"] ** 2
        mom = choked(g) * q
        lam = divergence if divergence else 1.0
        vac = lam * mom + p * eps
        return {"mdot_kg_s": s["pressure_Pa"] * at * choked(g) / s["velocity_m_s"], "mach": me, "pressure_Pa": p * s["pressure_Pa"], "divergence_factor": divergence,
                "thrust_vac_N": vac * s["pressure_Pa"] * at, "thrust_N": (vac - self.case.meta["ambient_p"] * eps) * s["pressure_Pa"] * at, "cf_vac": vac}

    def lines(self) -> dict:
        """Pressure and Mach number along the wall and along the axis."""
        m, s, g = self.case.mesh, self.scale, self.geo
        ie, nj = m.i_exit, m.nj_in
        out = {}
        for k, j, end in (("wall", nj - 1, ie), ("axis", 0, m.shape[1])):
            W = self.W[j, :end]
            out[k] = {"x_m": _short(g["cx"][j, :end] * s["length_m"]), "p_Pa": _short(W[:, 3] * s["pressure_Pa"]), "mach": _short(np.sqrt((W[:, 1] ** 2 + W[:, 2] ** 2) * W[:, 0] / (self.case.gamma * W[:, 3])))}
        return out

    def screening(self) -> list[dict]:
        """CFD-07: the two separation criteria of the Nozzle page in the throat, along the expansion section and at the exit, with this flow's wall pressure and Mach number."""
        s, g, m = self.scale, self.case.gamma, self.case.mesh
        pa = self.case.meta["ambient_p"] * s["pressure_Pa"]
        W = self.W[m.nj_in - 1, :m.i_exit]
        p, x = W[:, 3] * s["pressure_Pa"], 0.5 * (m.x[0, :m.i_exit] + m.x[0, 1:m.i_exit + 1])
        mach = np.sqrt(2 / (g - 1) * (np.clip(W[:, 3], 1e-12, 1.0) ** (-(g - 1) / g) - 1)) if not self.case.laminar else np.array([mach_of_pressure(min(1.0, float(q)), g) for q in W[:, 3]])
        rows = []

        def row(where, label, i):
            r = {"where": where, "label": label, "x_m": float(x[i] * s["length_m"]), "mach": float(mach[i]), "pressure_Pa": float(p[i]), "pressure_over_ambient": float(p[i] / pa) if pa > 0 else None, "badge": "ESTIMATE"}
            if mach[i] > 1.0 and pa > 0:
                r["criteria"] = [{k: c[k] for k in ("criterion", "title", "p_sep_over_pa", "separates")} for c in separation.screen(float(p[i]), pa, float(mach[i]))]
            else:
                r["criteria"] = []
            r["separates"] = any(c["separates"] for c in r["criteria"])
            rows.append(r)
        i0 = int(np.argmin(np.abs(x)))
        row("throat", "Throat", i0)
        down = np.arange(i0 + 1, len(x))
        down = down[mach[down] > 1.0]
        if len(down):
            if pa > 0:
                need = np.array([max(separation.SUMMERFIELD_RATIO, separation.schmucker_ratio(max(1.0001, float(q)))) for q in mach[down]])
                low = down[p[down] < need * pa]
                worst = int(low[0]) if len(low) else int(down[np.argmin(p[down] / (need * pa))])
            else:
                worst = int(down[np.argmin(p[down])])
            row("expansion", "Expansion section, " + ("where the wall pressure first falls below a limit" if pa > 0 and len(low) else "closest to a limit"), worst)
        row("exit", "Exit", len(x) - 1)
        return rows

    def boundary_layer(self) -> dict | None:
        """Runs with friction: cells across the boundary layer that a flat plate as long as the nozzle would have. Laminar: Blasius, 5 L / sqrt(Re); turbulent: 0.16 L / Re^(1/7), and where the first cell stands."""
        if not self.case.laminar:
            return None
        m = self.case.mesh
        re = self.case.meta["throat_reynolds"]
        length = max(1.0, float(-m.x[0, 0]))
        d = 5 * length / math.sqrt(max(1.0, re * length / 2))
        if self.case.turbulent:
            d = 0.16 * length / max(1.0, re * length / 2) ** (1 / 7)
        rows = np.asarray(m.spec["rows"])
        out = {"thickness_over_throat_radius": d, "cells": int(((1 - rows[:-1]) < d).sum()), "throat_reynolds": re}
        if self.case.turbulent:
            yp = self.solver.turb.y_plus[m.nj_in - 1, :m.i_exit]
            out["y_plus"] = {"throat": float(yp[int(np.argmin(np.abs(0.5 * (m.x[0, :m.i_exit] + m.x[0, 1:m.i_exit + 1]))))]), "exit": float(yp[-1]), "least": float(yp.min()), "most": float(yp.max())}
        return out


def _short(a) -> list[float]:
    return [float(f"{x:.6g}") for x in np.asarray(a, float).tolist()]


# ----------------------------------------------------------------------------- everything a result holds

def results(flow: Flow, *, divergence: float | None) -> dict:
    """The numbers beside the picture."""
    c = flow.case
    ex, forces, one = flow.exit(), flow.forces(), flow.one_dimensional(divergence)
    total = forces["rows"][-1]["axial_N"]
    steady = not c.unsteady
    out = {"exit": ex, "forces": forces, "one_dimensional": one, "lines": flow.lines(), "screening": flow.screening(), "ranges": flow.ranges(), "boundary_layer": flow.boundary_layer(),
           "balance": {"mass": ex["mdot_kg_s"] / ex["mdot_in_kg_s"] - 1 if ex["mdot_in_kg_s"] else None, "force": total / ex["thrust_N"] - 1 if ex["thrust_N"] else None, "steady": steady},
           "compare": [{"id": k, "label": t, "unit": u, "flow": ex[k], "one_dimensional": one[k], "difference": ex[k] / one[k] - 1 if one[k] else None}
                       for k, t, u in (("mdot_kg_s", "Mass flow", "kg/s"), ("mach", "Exit Mach number", ""), ("pressure_Pa", "Exit pressure", "Pa"), ("thrust_vac_N", "Thrust in vacuum", "N"), ("thrust_N", "Thrust", "N"))]}
    return out
