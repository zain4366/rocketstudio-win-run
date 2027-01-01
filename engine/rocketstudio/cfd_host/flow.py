"""The flow solver in the engine: the same equations as the page's WebGPU kernels (app/ui/shell/js/cfd/kernels.wgsl) in NumPy, with 64-bit or 32-bit numbers (CFD-01, CFD-02; ADR-031
decision 4; PLAN 8.10).

Cell-centred finite volumes on one block with empty parts, plane or round per radian; HLLC flux with Davis' wave speeds; MUSCL on density, velocity and pressure with the minmod limiter, first
order at a face whose reconstruction is not positive; two-stage SSP Runge-Kutta; a time step of its own for every cell (steady) or the smallest one for all (a transient). Laminar: central gradients on
the faces, viscosity mu = mu0 (p/rho)^w, one Prandtl number. A burning wall lets gas in at a given mass flow and total temperature (T29; ADR-032 decision 3). Everything is without units: p / p0, rho / rho0, u / sqrt(p0 / rho0), lengths over the throat's radius; p / rho stands for the temperature.

It checks the graphics card, works small cases where there is no card, and evaluates every finished flow once more for its fluxes and forces."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import mesh as M
from .turbulence import PRANDTL_T, Model, on_face

EXTRAP, SLIP, FIXED, TOTAL, BACKPRESS, OPEN, WALL, INJECT = range(8)
KINDS = {EXTRAP: "outflow", SLIP: "wall without friction", FIXED: "given state", TOTAL: "total pressure and temperature", BACKPRESS: "outflow against a pressure", OPEN: "ambient gas", WALL: "wall with friction", INJECT: "burning wall"}
SLOTS = 32
CFL = 0.5
SLOW, FAST = 0.5, 1.5             # Mach numbers between which the second order fades in behind the nozzle


@dataclass
class Case:
    """One flow to work out. slots: up to 32 boundaries (kind, four numbers); a face code of k means slots[k - 1]."""
    mesh: M.Mesh
    gamma: float
    slots: list[tuple[int, tuple[float, float, float, float]]]
    I: np.ndarray                                   # face codes (mesh.codes)
    J: np.ndarray
    U0: np.ndarray                                  # (nj, ni, 4) density, momentum, energy
    cfl: float = CFL
    t_end: float | None = None                      # a transient that ends at this time
    mu0: float = 0.0                                # 0: inviscid
    mu_exponent: float = 0.6
    prandtl: float = 0.72
    turbulent: bool = False                         # with mu0: Spalart-Allmaras and a wall law (turbulence.py), steady flow only
    nu0: np.ndarray | None = None                   # turbulent: nu~ of every cell to start from
    calm: float = 0.0                               # selective frequency damping behind the nozzle (steady plumes): strength, and
    memory: float = 1.0                             # width of the running average, both in the case's unit of time
    calm_from: int | None = None                    # first column that is damped; None: behind the exit plane
    watch: str = "nozzle"                           # what the convergence monitor reads: "nozzle" | "port" | "body" (module.sample)
    name: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def laminar(self) -> bool:
        return self.mu0 > 0

    @property
    def unsteady(self) -> bool:
        return self.t_end is not None


def conserved(rho, u, v, p, g: float) -> np.ndarray:
    return np.stack(np.broadcast_arrays(rho, rho * u, rho * v, p / (g - 1) + 0.5 * rho * (u * u + v * v)), axis=-1).astype(float)


def primitive(U: np.ndarray, g: float) -> np.ndarray:
    rho = U[..., 0]
    u, v = U[..., 1] / rho, U[..., 2] / rho
    return np.stack([rho, u, v, (g - 1) * (U[..., 3] - 0.5 * rho * (u * u + v * v))], axis=-1)


def _minmod(a, b):
    return np.where(a * b > 0, np.copysign(np.minimum(np.abs(a), np.abs(b)), a), 0)


def _mirror(W, nx, ny):
    vn = W[..., 1] * nx + W[..., 2] * ny
    return np.stack([W[..., 0], W[..., 1] - 2 * vn * nx, W[..., 2] - 2 * vn * ny, W[..., 3]], axis=-1)


class Solver:
    mirror_last = True                                  # False: walls as in the solver's first version (T4), which let a little gas through a slanted wall

    def __init__(self, case: Case, dtype=np.float64):
        self.case, self.dtype = case, dtype
        self.g = dtype(case.gamma)
        self.geo64 = M.geometry(case.mesh)
        geo = {k: np.asarray(v, dtype=dtype) for k, v in self.geo64.items()}
        self.gas = ~case.mesh.blank
        self.V, self.src = np.where(self.gas, geo["V"], dtype(1)), geo["src"]
        self.n = {"i": (geo["nIx"], geo["nIy"]), "j": (geo["nJx"], geo["nJy"])}
        self.S = {"i": np.where(case.I == M.CLOSED, dtype(0), geo["SI"]), "j": np.where(case.J == M.CLOSED, dtype(0), geo["SJ"])}
        self.U = np.asarray(case.U0, dtype=dtype).copy()
        self.U[case.mesh.blank] = conserved(1.0, 0.0, 0.0, 1.0, case.gamma)
        self.slowly = self.U.copy()
        self.time, self.iterations = 0.0, 0
        self.groups = {"i": self._groups(case.I), "j": self._groups(case.J)}
        self.ngas = int(self.gas.sum())
        if case.laminar:
            gi, gj = M.face_gradients(case.mesh, self.geo64, case.I, case.J)
            self.grad = {"i": gi.astype(dtype), "j": gj.astype(dtype)}
            self.near = M.neighbours(case.I, case.J)
            self.radius = np.asarray(np.where(self.gas, self.geo64["V"] / np.where(self.geo64["src"] > 0, self.geo64["src"], 1.0), 1.0), dtype=dtype)
        self.turb = None
        if case.turbulent:
            if not case.laminar or case.unsteady:
                raise ValueError("a turbulent flow needs a viscosity and is steady")
            self.turb = Model(self, case.nu0)

    # ------------------------------------------------------------------ boundaries
    def _groups(self, code: np.ndarray) -> list[dict]:
        """The boundary faces, by boundary and by the side the gas is on, as indices with the face number first along the direction of the faces."""
        c = code if code.shape[1] == self.case.mesh.shape[1] + 1 else code.T
        out = []
        for k in np.unique(c[(c != 0) & (c != M.CLOSED)]):
            line, f = np.nonzero(c == k)
            low = k > 0                                                        # gas on the lower side
            first = f - 1 if low else f
            behind = f - 1 if low else f + 1                                   # the next face inwards
            single = c[line, behind] != 0
            out.append({"slot": abs(int(k)) - 1, "low": low, "line": line, "face": f, "w0": first, "w1": np.where(single, first, first - 1 if low else first + 1), "behind": behind, "single": single})
        return out

    def _ghost(self, kind: int, prm, W0, W1, nx, ny, layer: int, inner: bool):
        """State beyond a boundary, for faces with the unit normal (nx, ny) that points out of the gas. inner: asked for by the next face inwards."""
        g, d = self.g, self.dtype
        a, b, c, e = (d(x) for x in prm)
        if kind == EXTRAP:
            return W0
        if kind == FIXED:
            return np.broadcast_to(np.array([a, b, c, e], dtype=d), W0.shape)
        rho, u, v, p = (W0[..., k] for k in range(4))
        if kind == SLIP or (kind == WALL and not inner):
            return _mirror(W0 if layer == 0 else W1, nx, ny)
        if kind == WALL:                                                       # what the gas next to the wall sees behind it: no slip
            return np.stack([rho, 2 * a - u, 2 * b - v, p], axis=-1)
        if kind == TOTAL:
            return self._drawn_in(a, b, c, e, rho, u, v, p, nx, ny)
        if kind == INJECT:                                                     # beyond the wall: the wall's velocity lies half way
            w = self._burning(prm, p, nx, ny)
            return np.stack([w[..., 0], 2 * w[..., 1] - u, 2 * w[..., 2] - v, p], axis=-1)
        mn = (u * nx + v * ny) / np.sqrt(g * p / rho)
        out = np.stack([rho, u, v, np.where(mn >= 1, p, a + c * (p - a))], axis=-1)      # c: the share of a pressure wave that is let out
        if kind == BACKPRESS:
            return out
        # OPEN: ambient gas at rest beyond the boundary: waves leave through the Riemann problem and gas is drawn in
        return np.where((mn >= (0 if c > 0 else 1))[..., None], out, np.array([b, 0, 0, a], dtype=d))

    def _drawn_in(self, p0, r0, ex, ey, rho, u, v, p, nx, ny):
        """Characteristic subsonic inflow (J. Blazek, Computational Fluid Dynamics, 8.5): total pressure, total density and direction given, the outgoing invariant from inside."""
        g = self.g
        c0sq = g * p0 / r0
        dn = -(ex * nx + ey * ny)
        rm = -(u * nx + v * ny) - 2 * np.sqrt(g * p / rho) / (g - 1)
        qa = 1 + 2 / ((g - 1) * dn * dn)
        qb = 2 * rm / (dn * dn)
        qc = (g - 1) * rm * rm / (2 * dn * dn) - c0sq
        cb = np.minimum((-qb + np.sqrt(np.maximum(qb * qb - 4 * qa * qc, 0))) / (2 * qa), np.sqrt(c0sq))
        q = np.maximum((rm + 2 * cb / (g - 1)) / dn, 0)
        pb = p0 * (cb * cb / c0sq) ** (g / (g - 1))
        return np.stack([g * pb / (cb * cb), q * ex, q * ey, pb], axis=-1)

    def _burning(self, prm, p, nx, ny):
        """State on a burning wall: the mass flow per area prm[0] of gas with the total temperature prm[1] enters at right angles; the pressure is the flow's. (nx, ny) points out of the gas."""
        m, t0 = self.dtype(prm[0]), self.dtype(prm[1])
        cp = self.g / (self.g - 1)
        a = self.dtype(2) * cp * t0 * (m / p) ** 2
        t = 2 * cp * t0 / (cp + np.sqrt(cp * cp + a))                           # total enthalpy: cp t + (m t / p)^2 / 2 = cp t0
        q = m * t / p
        return np.stack([p / t, -q * nx, -q * ny, p], axis=-1)

    # ------------------------------------------------------------------ fluxes
    def _hllc(self, WL, WR, nx, ny):
        g = self.g
        rL, uL, vL, pL = (WL[..., k] for k in range(4))
        rR, uR, vR, pR = (WR[..., k] for k in range(4))
        unL, utL, unR, utR = uL * nx + vL * ny, vL * nx - uL * ny, uR * nx + vR * ny, vR * nx - uR * ny
        cL, cR = np.sqrt(g * pL / rL), np.sqrt(g * pR / rR)
        EL, ER = pL / (g - 1) + 0.5 * rL * (uL * uL + vL * vL), pR / (g - 1) + 0.5 * rR * (uR * uR + vR * vR)
        SL, SR = np.minimum(unL - cL, unR - cR), np.maximum(unL + cL, unR + cR)
        SM = (pR - pL + rL * unL * (SL - unL) - rR * unR * (SR - unR)) / (rL * (SL - unL) - rR * (SR - unR))
        left = SM >= 0
        r, un, ut, p, E, S = (np.where(left, a, b) for a, b in ((rL, rR), (unL, unR), (utL, utR), (pL, pR), (EL, ER), (SL, SR)))
        S = np.where(left, np.minimum(S, 0), np.maximum(S, 0))                 # supersonic faces: the plain flux of the upwind side
        f = r * (S - un) / (S - SM)
        f0 = r * un + S * (f - r)
        f1 = r * un * un + p + S * (f * SM - r * un)
        f2 = r * un * ut + S * (f * ut - r * ut)
        f3 = un * (E + p) + S * (f * (E / r + (SM - un) * (SM + p / (r * (S - un)))) - E)
        return np.stack([f0, f1 * nx - f2 * ny, f1 * ny + f2 * nx, f3], axis=-1)

    def _faces(self, W, d: str):
        """Fluxes through the faces of one direction; axis 1 runs across the faces."""
        flip = d == "j"
        w = np.swapaxes(W, 0, 1) if flip else W
        nx, ny = (n.T if flip else n for n in self.n[d])
        S = self.S[d].T if flip else self.S[d]
        lines, n, _ = w.shape
        idx = np.clip(np.arange(-2, n + 2), 0, n - 1)
        P = w[:, idx]                                                          # two cells beyond each side; replaced below where there is a boundary
        m2, m1, p0, p1 = P[:, 0:n + 1].copy(), P[:, 1:n + 2].copy(), P[:, 2:n + 3].copy(), P[:, 3:n + 4].copy()
        for q in self.groups[d]:
            kind, prm = self.case.slots[q["slot"]]
            L, F = q["line"], q["face"]
            W0, W1 = w[L, q["w0"]], w[L, q["w1"]]
            s = self.dtype(1 if q["low"] else -1)
            nxo, nyo = s * nx[L, F], s * ny[L, F]
            g0, g1 = self._ghost(kind, prm, W0, W1, nxo, nyo, 0, False), self._ghost(kind, prm, W0, W1, nxo, nyo, 1, False)
            gi = self._ghost(kind, prm, W0, W1, nxo, nyo, 0, True)
            if q["low"]:
                m2[L, F], m1[L, F], p0[L, F], p1[L, F] = W1, W0, g0, g1
                k = ~q["single"]
                p1[L[k], q["behind"][k]] = gi[k]
            else:
                p1[L, F], p0[L, F], m1[L, F], m2[L, F] = W1, W0, g0, g1
                k = ~q["single"]
                m2[L[k], q["behind"][k]] = gi[k]
            if q["single"].any():                                              # one cell between two boundaries: the other side's ghost
                k = q["single"]
                other = next((o for o in self.groups[d] if o["low"] != q["low"]), None)
                if other is not None:
                    at = np.searchsorted(other["line"], L[k])
                    ok, op = self.case.slots[other["slot"]]
                    so = -s
                    lo, fo = other["line"][at], other["face"][at]
                    go = self._ghost(ok, op, W0[k], W0[k], so * nx[lo, fo], so * ny[lo, fo], 0, True)
                    if q["low"]:
                        m2[L[k], F[k]] = go
                    else:
                        p1[L[k], F[k]] = go
        WL = m1 + self.dtype(0.5) * self._share(m1, flip) * _minmod(m1 - m2, p0 - m1)
        WR = p0 - self.dtype(0.5) * self._share(p0, flip) * _minmod(p0 - m1, p1 - p0)
        bad = ((WL[..., 0] <= 0) | (WL[..., 3] <= 0) | (WR[..., 0] <= 0) | (WR[..., 3] <= 0))[..., None]
        WL, WR = np.where(bad, m1, WL), np.where(bad, p0, WR)
        for q in self.groups[d]:                                               # at a wall the other side is the exact mirror image, so that nothing passes
            kind, prm = self.case.slots[q["slot"]]
            at = (q["line"], q["face"])
            here, there = (WL, WR) if q["low"] else (WR, WL)
            if self.mirror_last and kind in (SLIP, WALL):
                there[at] = _mirror(here[at], nx[at], ny[at])
            elif kind == INJECT:                                               # both sides are the wall's state: exactly the given flow passes
                s = self.dtype(1 if q["low"] else -1)
                here[at] = there[at] = self._burning(prm, here[at][..., 3], s * nx[at], s * ny[at])
        F = self._hllc(WL, WR, nx, ny) * S[..., None]
        F[S == 0] = 0
        return np.swapaxes(F, 0, 1) if flip else F

    def _share(self, W, flip: bool):
        """Share of the second order. Behind the nozzle it fades out where the gas is slow: a jet's edge without friction rolls up and never comes to rest (ADR-031 decision 21)."""
        ie = self.case.mesh.i_exit
        if ie is None or ie >= self.case.mesh.shape[1]:
            return self.dtype(1)
        out = np.ones(W.shape[:2] + (1,), dtype=self.dtype)
        part = np.s_[ie:] if flip else np.s_[:, ie + 1:]
        w = W[part]
        t = np.clip((np.sqrt((w[..., 1] ** 2 + w[..., 2] ** 2) * w[..., 0] / (self.g * w[..., 3])) - SLOW) / (FAST - SLOW), 0, 1)
        out[part] = (t * t * (3 - 2 * t))[..., None]
        return out

    def _mu(self, T):
        return self.dtype(self.case.mu0) * T ** self.dtype(self.case.mu_exponent)

    def _viscous(self, W, d: str):
        """What friction and heat conduction take away from the flux of _faces."""
        flip = d == "j"
        t = (lambda a: np.swapaxes(a, 0, 1)) if flip else (lambda a: a)
        q = np.stack([W[..., 1], W[..., 2], W[..., 3] / W[..., 0]], axis=-1)   # u, v, temperature
        right, left, above, below = self.near
        if flip:
            up, down = np.where(right[..., None], np.roll(q, -1, 1), q), np.where(left[..., None], np.roll(q, 1, 1), q)
        else:
            up, down = np.where(above[..., None], np.roll(q, -1, 0), q), np.where(below[..., None], np.roll(q, 1, 0), q)
        along, q, w = t(up - down), t(q), t(W)
        nx, ny, S, G, r = t(self.n[d][0]), t(self.n[d][1]), t(self.S[d]), t(self.grad[d]), t(self.radius)
        lines, n, _ = q.shape
        F = np.zeros((lines, n + 1, 4), dtype=self.dtype)
        cp = self.g / (self.g - 1)
        code = t(self.case.I if d == "i" else self.case.J)[:, 1:-1]
        if n > 1:
            a = q[:, 1:] - q[:, :-1]
            b = self.dtype(0.5) * (along[:, 1:] + along[:, :-1])
            g = G[:, 1:-1]
            ux, vx, Tx = (a[..., k] * g[..., 0] + b[..., k] * g[..., 2] for k in range(3))
            uy, vy, Ty = (a[..., k] * g[..., 1] + b[..., k] * g[..., 3] for k in range(3))
            u, v, T = (self.dtype(0.5) * (q[:, 1:, k] + q[:, :-1, k]) for k in range(3))
            mu = self._mu(T)
            carry = mu * cp / self.dtype(self.case.prandtl)
            if self.turb:
                a, b = t(self.turb.nu), w[..., 0]
                e = on_face(a[:, 1:], a[:, :-1], self.dtype(0.5) * (b[:, 1:] + b[:, :-1]), mu)
                mu, carry = mu + e, carry + e * cp / self.dtype(PRANDTL_T)
            div = ux + vy + (v / (self.dtype(0.5) * (r[:, 1:] + r[:, :-1])) if self.case.mesh.axi else 0)
            nxi, nyi = nx[:, 1:-1], ny[:, 1:-1]
            txx, tyy, txy = mu * (2 * ux - self.dtype(2 / 3) * div), mu * (2 * vy - self.dtype(2 / 3) * div), mu * (uy + vx)
            fx, fy = txx * nxi + txy * nyi, txy * nxi + tyy * nyi
            heat = carry * (Tx * nxi + Ty * nyi)
            use = (code == 0)[..., None]
            F[:, 1:-1] = np.where(use, np.stack([0 * fx, fx, fy, u * fx + v * fy + heat], axis=-1), 0)
        for k in self.groups[d]:
            kind, prm = self.case.slots[k["slot"]]
            if kind != WALL:
                continue
            L, f = k["line"], k["face"]
            s = self.dtype(1 if k["low"] else -1)                              # the wall's force on the gas acts along the face's own normal's flux
            uw, vw, Tw = (self.dtype(x) for x in prm[:3])
            d1, d2 = G[L, f, 0], G[L, f, 1]
            c1, c2 = q[L, k["w0"]], q[L, k["w1"]]
            two = d2 > 0
            d2s = np.where(two, d2, 2 * d1)

            def slope(x1, x2):                                                 # d/dn at the wall, away from it: a parabola through the wall and two cells
                return np.where(two, (x1 * d2s / d1 - x2 * d1 / d2s) / np.where(two, d2s - d1, 1), x1 / d1)
            nxf, nyf = nx[L, f], ny[L, f]
            du1, dv1, du2, dv2 = c1[:, 0] - uw, c1[:, 1] - vw, c2[:, 0] - uw, c2[:, 1] - vw
            t1, t2 = -du1 * nyf + dv1 * nxf, -du2 * nyf + dv2 * nxf
            T = np.where(Tw > 0, Tw, c1[:, 2])
            mu = self._mu(T)
            tau = -s * mu * slope(t1, t2)                                      # shear along the face's tangent (-ny, nx)
            if self.turb:
                tau = -s * np.sign(t1) * self.turb.shear_at(t1, d1, w[L, k["w0"]])
            heat = np.where(Tw > 0, -s * mu * cp / self.dtype(self.case.prandtl) * slope(c1[:, 2] - Tw, c2[:, 2] - Tw), 0)
            fx, fy = -tau * nyf, tau * nxf
            F[L, f] = np.stack([0 * fx, fx, fy, uw * fx + vw * fy + heat], axis=-1)
        return t(F * S[..., None])

    def _hoop(self, W):
        """Stress round the axis at the centre of every cell."""
        q = W[..., 1:3]
        n = {"i": self.n["i"], "j": self.n["j"]}
        right, left, above, below = self.near
        total = 0
        for d, (lo, hi), (clear_lo, clear_hi), axis in (("i", (np.s_[:, :-1], np.s_[:, 1:]), (left, right), 1), ("j", (np.s_[:-1], np.s_[1:]), (below, above), 0)):
            for side, face, clear, step in ((-1, lo, clear_lo, 1), (1, hi, clear_hi, -1)):
                nb = np.where(clear[..., None], np.roll(q, step, axis), q)
                m = self.dtype(0.5) * (q + nb)
                code = (self.case.I if d == "i" else self.case.J)[face]
                un = m[..., 0] * n[d][0][face] + m[..., 1] * n[d][1][face]
                for k, (kind, prm) in enumerate(self.case.slots):              # nothing passes a wall
                    if kind in (SLIP, WALL):
                        un = np.where(np.abs(code) == k + 1, 0, un)
                total = total + side * un * self.S[d][face]
        div = total / self.V
        T = W[..., 3] / W[..., 0]
        mu = self._mu(T) + self.turb.mut if self.turb else self._mu(T)
        return np.where(self.gas, mu * (2 * W[..., 2] / self.radius - self.dtype(2 / 3) * div), 0)

    def residual(self, U):
        """(net outflow of every cell, fluxes through the i faces, through the j faces)."""
        W = primitive(U, self.g)
        FI, FJ = self._faces(W, "i"), self._faces(W, "j")
        if self.case.laminar:
            FI, FJ = FI - self._viscous(W, "i"), FJ - self._viscous(W, "j")
        R = FI[:, 1:] - FI[:, :-1] + FJ[1:] - FJ[:-1]
        if self.case.mesh.axi:
            R[..., 2] -= (W[..., 3] - (self._hoop(W) if self.case.laminar else 0)) * self.src
        return R, FI, FJ

    # ------------------------------------------------------------------ time
    def local_dt(self, U):
        W = primitive(U, self.g)
        c = np.sqrt(self.g * W[..., 3] / W[..., 0])
        s, visc = 0, 0
        for d, faces in (("i", (np.s_[:, :-1], np.s_[:, 1:])), ("j", (np.s_[:-1], np.s_[1:]))):
            for f in faces:
                S = self.S[d][f]
                s = s + (np.abs(W[..., 1] * self.n[d][0][f] + W[..., 2] * self.n[d][1][f]) + c) * S
                visc = visc + S * S
        s = self.dtype(0.5) * s
        if self.case.laminar:
            mu = self._mu(W[..., 3] / W[..., 0])
            nu = max(4 / 3, self.case.gamma / self.case.prandtl) * (mu + self.turb.mut if self.turb else mu) / W[..., 0]
            s = s + nu * visc / self.V
        return self.dtype(self.case.cfl) * self.V / np.where(self.gas, s, 1)

    def step(self) -> float:
        """One iteration; returns the residual, the root mean square of the change of density."""
        U0 = self.U
        dt = self.local_dt(U0)
        if self.case.unsteady:
            one = min(float(dt[self.gas].min()), self.case.t_end - self.time)
            self.time = self.case.t_end if one >= self.case.t_end - self.time else self.time + one
            dt = np.full_like(dt, one)
        f = np.where(self.gas, dt / self.V, 0)[..., None]
        R, _, _ = self.residual(U0)
        U1 = U0 - f * R
        r = R[..., 0] / self.V
        res = float(np.sqrt(np.sum(np.where(self.gas, r * r, 0), dtype=np.float64) / self.ngas))
        R, self.FI, self.FJ = self.residual(U1)
        self.U = (self.dtype(0.5) * U0 + self.dtype(0.5) * (U1 - f * R)).astype(self.dtype)
        if self.case.calm > 0 and not self.case.unsteady:
            self._calm(dt)
        if self.turb:
            self.turb.step(primitive(self.U, self.g), self.FI, self.FJ, dt)
        self.iterations += 1
        return res

    def _calm(self, dt):
        """Selective frequency damping (E. Akervik et al., Physics of Fluids 18, 068102, 2006) in the split form of B. E. Jordi, C. J. Cotter and S. J. Sherwin (Physics of Fluids 26, 034101, 2014): the
        flow behind the nozzle (or from the column calm_from on) is drawn towards its own running average. That stops waves which would travel along the jet's edge for ever, and vanishes in a steady flow, which is therefore
        the one of the equations without it."""
        part = np.s_[:, self.case.mesh.i_exit if self.case.calm_from is None else self.case.calm_from:]
        q, a = self.U[part], self.slowly[part]
        x, w = self.case.calm, self.case.memory
        s = x + 1 / w
        m, d = (q / w + x * a) / s, (q - a) * np.exp(-s * dt[part])[..., None] / s
        here = self.gas[part][..., None]
        self.U[part], self.slowly[part] = np.where(here, m + x * d, q), np.where(here, m - d / w, a)

    @property
    def done(self) -> bool:
        return self.case.unsteady and self.time >= self.case.t_end
