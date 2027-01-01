"""One flow field from a nozzle and its gas: mesh, boundaries, first flow, and what the run will take (CFD-01, CFD-08; ADR-031 decisions 6 to 10, 15, 17)."""

from __future__ import annotations

import json
import math
import struct

import numpy as np

from . import flow as F
from . import mesh as M
from .gas import Gas, area_ratio, mach_of_area, mach_of_pressure, static

INLET, WALL, OUTLET, AXIS, AMBIENT = 1, 2, 3, 4, 5            # boundary numbers of a nozzle's case
PLUME_LENGTH_D = 6.0                                          # exit diameters
PLUME_RADIUS_MIN = 3.0                                        # exit radii
BEHIND_DISK = 1.6                                             # length of an under-expanded plume's mesh over the distance of its Mach disk
CALM, MEMORY = 1.0, 1.5                                       # selective frequency damping of the plume: strength and width of the running average, in units of the exit's radius
AMBIENT_MIN = 1 / 200                                         # ambient over exit pressure: below it a plume has no edge the mesh could hold
LET_OUT = 0.9                                                 # share of a pressure wave that leaves through the plume's end
WALL_CELL_LAMINAR = 0.15                                      # height of the cell at a wall with friction, over the mean height


class CaseError(ValueError):
    def __init__(self, code: str, message: str, why: str = "", fix: str = "", field: str = ""):
        super().__init__(message)
        self.code, self.message, self.why, self.fix, self.field = code, message, why, fix, field


def jet_radius(gamma: float, exit_mach: float, pe_over_pa: float) -> float:
    """Radius of the jet once it has expanded to the ambient pressure, over the exit radius (one-dimensional)."""
    p0_pa = pe_over_pa / static(exit_mach, gamma)[0]
    mj = mach_of_pressure(1 / p0_pa, gamma) if p0_pa > 1 else 0.0
    return math.sqrt(max(1.0, area_ratio(mj, gamma) / area_ratio(exit_mach, gamma))) if mj > 1 else 1.0


def mach_disk_distance(gamma: float, exit_mach: float, pe_over_pa: float) -> float:
    """Exit diameters from the exit to the Mach disk of an under-expanded jet: C. H. Lewis and D. J. Carlson, AIAA Journal 2(4), 1964: 0.69 Me sqrt(gamma pe / pa)."""
    return 0.69 * exit_mach * math.sqrt(gamma * pe_over_pa)


def exit_state(eps: float, gamma: float) -> tuple[float, float]:
    """(Mach number, pressure over chamber pressure) of one-dimensional flow at an area ratio."""
    me = float(mach_of_area(eps, gamma, True)) if eps > 1 + 1e-9 else 1.0
    return me, float(static(me, gamma)[0])


def nozzle_case(contour: dict, gas: Gas, *, cells: int, domain: str = "nozzle_plume", ambient_p_Pa: float = 101325.0, ambient_T_K: float = 288.15, laminar: bool = False, turbulent: bool = False,
                t_end_s: float | None = None, plume_length_d: float | None = None, name: str = "nozzle") -> F.Case:
    """The flow in a nozzle, alone or with its plume. laminar: with friction; turbulent: with friction and turbulence, steady only. t_end_s: a sudden start from ambient gas at rest that ends at this time; None: the steady flow."""
    r = np.asarray(contour["r_m"], float)
    rt = float(r.min())
    re = float(r[-1]) / rt
    me, pe = exit_state(re * re, gas.gamma)
    pa = _ambient(gas, ambient_p_Pa)
    plume = domain == "nozzle_plume"
    wide = long = 0.0
    if plume:
        ratio = pe / pa if pa > 0 else math.inf
        if ratio > 1 / AMBIENT_MIN:
            raise CaseError("AMBIENT_TOO_LOW", f"the exit pressure is {ratio:.0f} times the ambient pressure: the plume would leave any mesh" if pa > 0 else "a plume in a vacuum has no edge",
                            why="a plume in near vacuum spreads without an edge, and its gas is too thin for this solver", fix="take the nozzle alone, or a lower altitude", field="domain")
        wide = max(PLUME_RADIUS_MIN, 1.8 * jet_radius(gas.gamma, me, ratio) + 1.0) * re
        long = 2 * re * (plume_length_d or max(PLUME_LENGTH_D, BEHIND_DISK * mach_disk_distance(gas.gamma, me, ratio) if ratio > 2 else 0.0))
    m = M.nozzle_mesh(contour, cells, plume=plume, plume_length=long, plume_radius=wide, wall_height=WALL_CELL_LAMINAR if laminar or turbulent else 1.0)
    return on_mesh(m, gas, rt, ambient_p_Pa=ambient_p_Pa, ambient_T_K=ambient_T_K, laminar=laminar, turbulent=turbulent, t_end_s=t_end_s, name=name)


def _ambient(gas: Gas, ambient_p_Pa: float) -> float:
    if not ambient_p_Pa < gas.p0_Pa:
        raise CaseError("AMBIENT_TOO_HIGH", f"the ambient pressure, {ambient_p_Pa / 1e5:.3g} bar, is not below the chamber pressure", why="nothing would flow out", fix="raise the chamber pressure or go higher", field="ambient")
    return ambient_p_Pa / gas.p0_Pa


def on_mesh(m: M.Mesh, gas: Gas, throat_radius_m: float, *, ambient_p_Pa: float, ambient_T_K: float, laminar: bool, t_end_s: float | None, name: str = "nozzle", turbulent: bool = False, nu0: np.ndarray | None = None) -> F.Case:
    """The case on a mesh that exists, as when a stored result is opened again; nu0: a turbulent flow's nu~."""
    laminar = laminar or turbulent
    g, rt = gas.gamma, throat_radius_m
    nj, ni = m.shape
    plume = m.i_exit is not None and m.i_exit < ni
    w = np.asarray(m.spec["wall"])
    re = float(w[m.i_exit if plume else ni])
    me, pe = exit_state(re * re, g)
    pa, ta = _ambient(gas, ambient_p_Pa), ambient_T_K / gas.t0_K
    I, J = M.codes(m.blank, imin=INLET, imax=OUTLET, jmin=AXIS, jmax=AMBIENT if plume else WALL, up=WALL, right=AMBIENT)
    ra = pa / ta
    slots = [(F.TOTAL, (1.0, 1.0, 1.0, 0.0)), (F.WALL if laminar else F.SLIP, (0.0, 0.0, 0.0, 0.0)), (F.OPEN if plume else F.BACKPRESS, (pa, ra, LET_OUT if plume else 0.0, 0.0)), (F.SLIP, (0.0,) * 4),
             (F.OPEN, (pa, ra, 0.0, 0.0))]
    U = F.conserved(np.full((nj, ni), ra), 0.0, 0.0, pa, g)
    if t_end_s is None:
        geo = M.geometry(m)
        xc, inside = 0.5 * (m.x[0, 1:] + m.x[0, :-1]), slice(0, m.nj_in)
        wc, dw = 0.5 * (w[1:] + w[:-1]), np.diff(w) / np.diff(m.x[0])
        mach = mach_of_area(np.where(xc > m.x[0, m.i_exit], re * re, wc * wc), g, xc > 0)
        p, rho, q = static(mach, g)
        slope = np.where(np.arange(ni) < m.i_exit, dw, 0.0)
        ang = np.arctan(geo["cy"][inside] / wc * slope)
        U[inside] = F.conserved(np.broadcast_to(rho, ang.shape), q * np.cos(ang), q * np.sin(ang), p, g)
    scale = {"length_m": rt, "pressure_Pa": gas.p0_Pa, "density_kg_m3": gas.rho0, "velocity_m_s": gas.velocity, "temperature_K": gas.t0_K, "time_s": rt / gas.velocity}
    meta = {"scale": scale, "ambient_p": pa, "ambient_rho": ra, "exit_radius": re, "exit_mach_1d": me, "domain": "nozzle_plume" if plume else "nozzle", "pe_over_pa_1d": pe / pa if pa > 0 else None,
            "throat_reynolds": gas.throat_reynolds(rt)}
    steady = t_end_s is None
    return F.Case(m, g, slots, I, J, U, t_end=None if steady else t_end_s / scale["time_s"], mu0=gas.mu0 / (gas.rho0 * gas.velocity * rt) if laminar else 0.0, mu_exponent=0.6, prandtl=gas.prandtl, turbulent=turbulent, nu0=nu0,
                  calm=CALM / re if plume and steady else 0.0, memory=MEMORY * re if plume and steady else 1.0, name=name, meta=meta)


# ----------------------------------------------------------------------------- what a run takes

BYTES_CELL = 16 + 16 + 8 + 8 + 16                            # state, state before, volume and area, time step and residual, copy for reading
BYTES_FACE = 16 + 16                                         # flux, normal with size and code
BYTES_FACE_LAMINAR = 16
BYTES_CELL_TURBULENT = 8 + 8 + 16                            # nu~ and the distance from the wall, its step, the slopes across the faces
BYTES_CELL_LAMINAR = 4                                       # and 16 for the running average of a steady plume


def memory_bytes(ni: int, nj: int, laminar: bool, calm: bool = False, body: bool = False, turbulent: bool = False) -> int:
    """Bytes the arrays of a run take on the graphics card (app/ui/shell/js/cfd/solver.js makes them)."""
    n, faces = ni * nj, (ni + 1) * nj + ni * (nj + 1)
    small = 2 * 8 * math.ceil(n / 256) + 3 * 2 * 16 * nj + 1024 + (2 * 2 * 16 * ni if body else 0)
    return n * (BYTES_CELL + (BYTES_CELL_LAMINAR if laminar else 0) + (BYTES_CELL_TURBULENT if turbulent else 0) + (16 if calm else 0)) + faces * (BYTES_FACE + (BYTES_FACE_LAMINAR if laminar else 0)) + small


def arrays(c: F.Case) -> dict[str, np.ndarray]:
    """The case as the kernels take it: 32-bit numbers, four for a state, two for a cell, four for a face."""
    s = F.Solver(c)
    g = s.geo64
    gas = s.gas

    def face(nx, ny, S, code):
        return np.stack([nx, ny, np.where(code == M.CLOSED, 0.0, S), code.astype(float)], axis=-1)
    out = {"U": s.U, "cell": np.stack([np.where(gas, g["V"], 0.0), g["src"] if c.mesh.axi else 0 * g["V"]], axis=-1), "faceI": face(g["nIx"], g["nIy"], g["SI"], c.I), "faceJ": face(g["nJx"], g["nJy"], g["SJ"], c.J)}
    if c.laminar:
        out["gradI"], out["gradJ"] = s.grad["i"].astype(float), s.grad["j"].astype(float)
        out["cell"][..., 1] = g["area"]
    if c.turbulent:
        out["turb"], out["spread"] = np.stack([s.turb.nu, s.turb.d], axis=-1), s.turb.spread
    return {k: np.ascontiguousarray(v, dtype="<f4") for k, v in out.items()}


def header(c: F.Case) -> dict:
    """The numbers beside the arrays."""
    nj, ni = c.mesh.shape
    return {"name": c.name, "ni": ni, "nj": nj, "cells": c.mesh.cells, "axi": c.mesh.axi, "gamma": c.gamma, "cfl": c.cfl, "t_end": c.t_end, "mu0": c.mu0, "mu_exponent": c.mu_exponent, "prandtl": c.prandtl, "calm": c.calm, "memory": c.memory,
            **({"turbulent": True} if c.turbulent else {}),
            "slots": [{"kind": k, "p": list(p)} for k, p in c.slots], "i_exit": c.mesh.i_exit or ni, "nj_in": c.mesh.nj_in or nj,
            "cells_nozzle": int((~c.mesh.blank[:, :c.mesh.i_exit]).sum()), "watch": c.watch, "calm_from": c.mesh.i_exit or ni if c.calm_from is None else c.calm_from,
            **({"mass_in": c.meta["mass_in"], "level": c.meta["level"]} if c.watch == "port" else {"body": c.meta["body"]} if c.watch == "body" else {}), "meta": c.meta}


# ----------------------------------------------------------------------------- one block of bytes for the page (solver.js pack, unpack)

def pack(head: dict, data: dict[str, np.ndarray]) -> bytes:
    """Length of the head, the head as JSON with the place of every array, then 32-bit numbers."""
    first, where = 0, {}
    for k, a in data.items():
        where[k] = [first, int(a.size)]
        first += int(a.size)
    text = json.dumps({**head, "arrays": where}, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return struct.pack("<I", len(text)) + text + b"\0" * (-len(text) % 4) + b"".join(np.ascontiguousarray(a, dtype="<f4").tobytes() for a in data.values())


def unpack(raw: bytes) -> tuple[dict, dict[str, np.ndarray]]:
    if len(raw) < 4:
        raise ValueError("too short")
    n = struct.unpack_from("<I", raw)[0]
    if 4 + n > len(raw):
        raise ValueError("the head is longer than the block")
    head = json.loads(raw[4:4 + n].decode("utf-8"))
    at = 4 + n + (-n % 4)
    out = {}
    for k, (first, count) in (head.get("arrays") or {}).items():
        if first < 0 or count < 0 or at + 4 * (first + count) > len(raw):
            raise ValueError(f"array {k} is longer than the block")
        out[k] = np.frombuffer(raw, dtype="<f4", count=count, offset=at + 4 * first)
    return head, out
