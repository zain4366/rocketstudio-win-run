"""Turbulent flow: the one-equation model of P. R. Spalart and S. R. Allmaras (AIAA 92-0439, 1992; La Recherche Aerospatiale 1, 1994) with a wall law (CFD-02; ADR-037 decisions 21 to 23).

Form: "SA-noft2" of NASA's Turbulence Modeling Resource: without the trip and without f_t2, so that the flow is turbulent everywhere; the modified vorticity keeps its sign as in S. R. Allmaras,
F. T. Johnson and P. R. Spalart, ICCFD7-1902 (2012), eq. 11 and 12 (c2 0.7, c3 0.9); r at most 10. The eddy viscosity is rho nu~ f_v1; turbulent Prandtl number 0.9; what flows in carries 3 times
the gas's own kinematic viscosity (the Resource's 3 to 5).

Wall: the first cell may stand anywhere in the layer's inner part. Its shear comes from D. B. Spalding's single formula (J. Appl. Mech. 28, 1961) with the model's kappa 0.41 and B 5.0, on the speed
transformed as in E. R. van Driest, J. Aeronautical Sciences 18 (1951), for a wall that takes no heat and has the recovery factor Pr^(1/3); there nu~ is kappa y sqrt(tau_w / rho), which the model itself has all the way
down to a wall. The equation is solved for nu~ with the mass flux of the flow solver, first order upstream, and every part that drains a cell on the left side, so that nu~ never turns negative.

app/ui/shell/js/cfd/kernels.wgsl (k_turb_a, k_turb_b, k_turb_c) has the same with 32-bit numbers."""

from __future__ import annotations

from typing import Any

import numpy as np

from . import mesh as M

KAPPA, B_LOG = 0.41, 5.0
CB1, CB2, SIGMA = 0.1355, 0.622, 2 / 3
CW1 = CB1 / KAPPA ** 2 + (1 + CB2) / SIGMA
CW2, CW3, CV1 = 0.3, 2.0, 7.1
C2, C3 = 0.7, 0.9
R_MAX = 10.0
PRANDTL_T = 0.9
NU_IN = 3.0                                                  # nu~ over nu of what flows in, and of the first flow
FAR = 1e6                                                    # distance of a cell from a wall where there is none
NEWTON, RE_MIN = 5, 1e-2
LAW = (8.148221580024245, -6.9287093849022945, 7.4600876082527945, 7.468145790401841, 2.5496773539754747, 1.3301651588535228, 3.599459109332379, 3.6397531868684494)
B_LAW = 5.0333908790505579
GAUSS = tuple((0.5 + 0.5 * s * x, 0.5 * w) for x, w in ((0.3399810435848563, 0.6521451548625461), (0.8611363115940526, 0.3478548451374538)) for s in (-1, 1))


def fv1(chi):
    c = chi * chi * chi
    return c / (c + type_of(chi)(CV1 ** 3))


def type_of(a: Any) -> type:
    return getattr(a, "dtype", np.dtype(float)).type


# ----------------------------------------------------------------------------- the wall

def law(yp):
    """u+ at the distance y+ from a smooth wall: what the model itself gives where the shear is constant, du+/dy+ = 1 / (1 + chi f_v1(chi)) with chi = kappa y+, in the closed form of ICCFD7-1902, Appendix."""
    d = type_of(yp)
    a1, a2, b1, b2, c1, c2, c3, c4 = (d(x) for x in LAW)
    p, q = yp + a1, yp + a2
    return d(B_LAW) + c1 * np.log(p * p + b1 * b1) - c2 * np.log(q * q + b2 * b2) - c3 * np.arctan2(b1, p) - c4 * np.arctan2(b2, q)


def y_plus(re):
    """y+ where u+ y+ is the Reynolds number rho u y / mu of a cell: Newton's method on the logarithms."""
    d = type_of(re)
    want = np.log(np.maximum(re, d(RE_MIN)))
    x = np.maximum(want / 2, want - d(3))                                      # the sublayer, where u+ = y+, or u+ = 20
    for _ in range(NEWTON):
        y = np.exp(x)
        u, chi = law(y), d(KAPPA) * y
        x = x - (np.log(u) + x - want) / (1 + y / (u * (1 + chi * fv1(chi))))
    return np.exp(x)


def at_wall(speed, y, rho, p, g: float, prandtl: float, mu):
    """(shear at a wall that takes no heat, y+), from the speed along it at the distance y; mu: viscosity of a temperature."""
    d = type_of(rho)
    cp, r = d(g / (g - 1)), d(prandtl ** (1 / 3))
    tw = p / rho + r * speed * speed / (2 * cp)
    c = np.sqrt(2 * cp * tw / r)
    u = c * np.arcsin(np.minimum(speed / c, d(1)))
    rw = p / tw
    re = np.maximum(rw * u * y / mu(tw), d(RE_MIN))
    yp = y_plus(re)
    ut = u * yp / re                                                           # the speed over u+
    return rw * ut * ut, yp


def halves(a, b, rho, mu):
    """(from the first cell to the face, from the face to the second cell): what stands against a flux between two cells with nu~ a and b, as shares of the distance over the viscosity in units of the gas's own.
    nu~ is a straight line between them; Gauss' four points, two on each side."""
    d = type_of(mu)
    c0, c1 = rho * a / mu, rho * b / mu
    r = [d(w) / (1 + x * fv1(x)) for w, x in ((w, c0 + (c1 - c0) * d(t)) for t, w in GAUSS)]
    return r[0] + r[2], r[1] + r[3]


def on_face(a, b, rho, mu):
    """Eddy viscosity between two cells: with the gas's own viscosity it lets through what the layers between them let through."""
    r1, r2 = halves(a, b, rho, mu)
    return mu * (1 / (r1 + r2) - 1)


# ----------------------------------------------------------------------------- distances

def wall_distance(m: M.Mesh, geo: dict, I: np.ndarray, J: np.ndarray, walls: set[int], grad: dict) -> np.ndarray:
    """Distance of every cell's centre from the nearest face with friction; next to one, along that face's normal."""
    from scipy.spatial import cKDTree
    hi, hj = np.isin(np.abs(I), list(walls)), np.isin(np.abs(J), list(walls))
    a = np.concatenate([np.stack([m.x[:-1][hi], m.y[:-1][hi]], -1), np.stack([m.x[:, :-1][hj], m.y[:, :-1][hj]], -1)])
    b = np.concatenate([np.stack([m.x[1:][hi], m.y[1:][hi]], -1), np.stack([m.x[:, 1:][hj], m.y[:, 1:][hj]], -1)])
    out = np.full(m.shape, FAR)
    if not len(a):
        return out
    c = np.stack([geo["cx"], geo["cy"]], -1)[~m.blank]
    k = min(8, len(a))
    near = cKDTree(0.5 * (a + b)).query(c, k=k)[1].reshape(len(c), k)
    A, D = a[near], b[near] - a[near]
    t = np.clip(((c[:, None] - A) * D).sum(-1) / (D * D).sum(-1), 0, 1)
    ends = np.minimum(np.hypot(*(c[:, None] - a[near]).transpose(2, 0, 1)), np.hypot(*(c[:, None] - b[near]).transpose(2, 0, 1)))
    out[~m.blank] = np.minimum(ends, np.hypot(*(c[:, None] - A - t[..., None] * D).transpose(2, 0, 1))).min(axis=1)
    first = np.full(m.shape, np.inf)
    for face, lo, hi_, G in ((hi, np.s_[:, :-1], np.s_[:, 1:], grad["i"]), (hj, np.s_[:-1], np.s_[1:], grad["j"])):
        for side in (lo, hi_):
            first = np.where(face[side], np.minimum(first, G[side][..., 0]), first)
    return np.where(np.isfinite(first) & ~m.blank, first, out)


def spread(geo: dict, S: dict, n: dict, I: np.ndarray, J: np.ndarray, grad: dict) -> np.ndarray:
    """For every cell and its four faces (left, right, below, above): what a difference of 1 across the face is as a slope along the face's normal, times the face; 0 at a boundary."""
    q = {d: np.where(code == 0, (grad[d][..., 0] * n[d][0] + grad[d][..., 1] * n[d][1]) * S[d], 0) for d, code in (("i", I), ("j", J))}
    return np.stack([q["i"][:, :-1], q["i"][:, 1:], q["j"][:-1], q["j"][1:]], axis=-1)


# ----------------------------------------------------------------------------- the equation

class Model:
    """nu~ of every cell, and the eddy viscosity `mut` that follows from it."""

    def __init__(self, s: Any, start: np.ndarray | None = None):
        from . import flow as F
        self.s, c, d = s, s.case, s.dtype
        walls = {k + 1 for k, (kind, _) in enumerate(c.slots) if kind == F.WALL}
        if any(c.slots[k - 1][1][2] > 0 for k in walls):
            raise ValueError("the wall law holds for a wall that takes no heat")
        self.walls = walls
        self.d = np.asarray(wall_distance(c.mesh, s.geo64, c.I, c.J, walls, s.grad), dtype=d)
        self.faces = [np.isin(np.abs(a), list(walls)) for a in (c.I[:, :-1], c.I[:, 1:], c.J[:-1], c.J[1:])]
        self.next_to_wall = np.any(self.faces, axis=0) & s.gas
        self.spread = np.asarray(spread(s.geo64, {"i": np.where(c.I == M.CLOSED, 0, s.geo64["SI"]), "j": np.where(c.J == M.CLOSED, 0, s.geo64["SJ"])}, {"i": (s.geo64["nIx"], s.geo64["nIy"]), "j": (s.geo64["nJx"], s.geo64["nJy"])}, c.I, c.J,
                                        s.grad), dtype=d)
        W = F.primitive(s.U, s.g)
        self.nu = np.asarray(NU_IN * self._nu(W) if start is None else np.reshape(start, c.mesh.shape), dtype=d)
        self.nu[c.mesh.blank] = 0
        self.near_wall(W)

    def _nu(self, W):
        return self.s._mu(W[..., 3] / W[..., 0]) / W[..., 0]

    def eddy(self, W) -> np.ndarray:
        """Eddy viscosity in the case's units."""
        return W[..., 0] * self.nu * fv1(self.nu / self._nu(W))

    def shear(self, W) -> np.ndarray:
        """Shear at the wall of the cells next to one (elsewhere 0), from the largest speed along one of their wall faces; `y_plus` is kept beside it."""
        s, c = self.s, self.s.case
        along = np.zeros(c.mesh.shape, dtype=s.dtype)
        for here, (nx, ny), code in zip(self.faces, self._normals(), (c.I[:, :-1], c.I[:, 1:], c.J[:-1], c.J[1:])):
            at = np.abs(code) - 1
            for k in self.walls:
                uw, vw = (s.dtype(x) for x in c.slots[k - 1][1][:2])
                along = np.where(here & (at == k - 1), np.maximum(along, np.abs(-(W[..., 1] - uw) * ny + (W[..., 2] - vw) * nx)), along)
        tau, k = np.zeros_like(along), self.next_to_wall
        self.y_plus = np.zeros_like(along)
        tau[k], self.y_plus[k] = at_wall(along[k], self.d[k], W[k][:, 0], W[k][:, 3], c.gamma, c.prandtl, s._mu)
        return tau

    def shear_at(self, along, y, W) -> np.ndarray:
        """Shear at faces: the speed along them (any sign), the distance of the cell next to them, and that cell's state."""
        return at_wall(np.abs(along), y, W[..., 0], W[..., 3], self.s.case.gamma, self.s.case.prandtl, self.s._mu)[0]

    def _normals(self):
        ni, nj = self.s.n["i"], self.s.n["j"]
        return [(n[0][k], n[1][k]) for n, k in ((ni, np.s_[:, :-1]), (ni, np.s_[:, 1:]), (nj, np.s_[:-1]), (nj, np.s_[1:]))]

    def near_wall(self, W) -> None:
        d = self.s.dtype
        self.nu = np.where(self.next_to_wall, d(KAPPA) * self.d * np.sqrt(self.shear(W) / W[..., 0]), self.nu).astype(d)
        self.mut = np.where(self.s.gas, self.eddy(W), 0).astype(d)

    def vorticity(self, W) -> np.ndarray:
        """Size of the vorticity from the speeds on the cell's faces; round flow per radian: the circulation round the cell's section and what the radius adds."""
        s, c = self.s, self.s.case
        q, rho, half = W[..., 1:3], W[..., 0], s.dtype(0.5)
        T = W[..., 3] / rho
        right, left, above, below = s.near
        total = 0
        for (nx, ny), face, clear, step, axis, side in zip(self._normals(), (c.I[:, :-1], c.I[:, 1:], c.J[:-1], c.J[1:]), (left, right, below, above), (1, -1, 1, -1), (1, 1, 0, 0), (-1, 1, -1, 1)):
            S = {1: s.S["i"], 0: s.S["j"]}[axis][(np.s_[:, :-1] if side < 0 else np.s_[:, 1:]) if axis else (np.s_[:-1] if side < 0 else np.s_[1:])]
            r1, r2 = halves(self.nu, np.roll(self.nu, step, axis), half * (rho + np.roll(rho, step, axis)), s._mu(half * (T + np.roll(T, step, axis))))
            m = np.where(clear[..., None], (q * r2[..., None] + np.roll(q, step, axis) * r1[..., None]) / (r1 + r2)[..., None], q)        # the speed on the face: the same shear on both of its sides
            for k in self.walls:                                               # the gas on a wall moves with it
                wall = np.array(c.slots[k - 1][1][:2], dtype=s.dtype)
                m = np.where((np.abs(face) == k)[..., None], wall, m)
            total = total + side * (m[..., 1] * nx - m[..., 0] * ny) * S
        w = total / s.V
        return np.abs(w + W[..., 1] / s.radius if c.mesh.axi else w)

    def step(self, W, FI, FJ, dt) -> None:
        """One step with the mass flux of the flow solver and its time step."""
        s, c, d = self.s, self.s.case, self.s.dtype
        nu, lam, rho = self.nu, self._nu(W), W[..., 0]
        right, left, above, below = s.near
        gain = drain = 0
        pad = nu + lam
        out = (-FI[:, :-1, 0], FI[:, 1:, 0], -FJ[:-1, :, 0], FJ[1:, :, 0])
        for k, (m, clear, step, axis) in enumerate(zip(out, (left, right, below, above), (1, -1, 1, -1), (1, 1, 0, 0))):
            nb = np.where(clear, np.roll(nu, step, axis), d(NU_IN) * lam)
            into = np.maximum(-m, 0) / rho
            f = d(0.5) * (pad + np.where(clear, np.roll(pad, step, axis), pad))
            w = into + (d(1 + CB2) * f - d(CB2) * pad) * self.spread[..., k] / d(SIGMA)
            gain, drain = gain + w * nb, drain + w
        kd2 = d(KAPPA ** 2) * self.d * self.d
        chi = nu / lam
        f1 = fv1(chi)
        omega = self.vorticity(W)
        bar = nu / kd2 * (1 - chi / (1 + chi * f1))
        shat = np.where(bar >= -d(C2) * omega, omega + bar, omega + omega * (d(C2 * C2) * omega + d(C3) * bar) / np.where(bar >= -d(C2) * omega, 1, d(C3 - 2 * C2) * omega - bar))
        r = np.where(shat > 0, np.minimum(nu / np.maximum(shat * kd2, d(1e-30)), d(R_MAX)), d(R_MAX))
        gg = r + d(CW2) * (r ** 6 - r)
        fw = gg * ((1 + d(CW3 ** 6)) / (gg ** 6 + d(CW3 ** 6))) ** d(1 / 6)
        gain, drain = gain / s.V + d(CB1) * shat * nu, drain / s.V + d(CW1) * fw * nu / (self.d * self.d)
        self.nu = np.where(s.gas, (nu + dt * gain) / (1 + dt * drain), 0).astype(d)
        self.near_wall(W)
