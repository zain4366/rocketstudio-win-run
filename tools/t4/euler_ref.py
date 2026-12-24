"""CPU reference for the T4 WebGPU Euler solver (NumPy, f64 or f32).

Implements exactly the scheme of app/ui/gpu/euler2d.wgsl: cell-centred finite volume on a
structured body-fitted grid, planar or axisymmetric (per-radian form with radial source p*A),
MUSCL reconstruction of primitive variables with the minmod limiter (first order at a face when
the reconstruction gives rho <= 0 or p <= 0), HLLC flux with Davis wave speeds, 2-stage SSP
Runge-Kutta, local time stepping (steady) or one global dt (unsteady).

Used for (1) the f64 Sod run that measures the GPU's f32 error (verify_T4 K3) and (2) debugging
the kernels on small grids. Case definitions come from app/ui/gpu/cases.js via
tools/t4/export_case.mjs (JSON), so both solvers see the same grid, boundary conditions and
initial state.

Usage:  python tools/t4/euler_ref.py <case.json> <out.json> [--dtype f64|f32] [--iters N]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

EXTRAP, WALL, FIXED, STAG, BACKPRESS = range(5)


class Case:
    def __init__(self, d: dict, dtype=np.float64):
        self.d = d
        self.dt_ = dtype
        self.name = d["name"]
        self.g = dtype(d["gamma"])
        self.ni, self.nj = d["ni"], d["nj"]
        self.axi = d["mode"] == "axi"
        ni, nj = self.ni, self.nj
        self.U = np.asarray(d["U0"], dtype=dtype).reshape(nj, ni, 4)
        cell = np.asarray(d["cell"], dtype=dtype).reshape(nj, ni, 2)
        self.V, self.srcA = cell[..., 0], cell[..., 1]
        fI = np.asarray(d["faceI"], dtype=dtype).reshape(nj, ni + 1, 3)
        fJ = np.asarray(d["faceJ"], dtype=dtype).reshape(nj + 1, ni, 3)
        self.nIx, self.nIy, self.SI = fI[..., 0], fI[..., 1], fI[..., 2]
        self.nJx, self.nJy, self.SJ = fJ[..., 0], fJ[..., 1], fJ[..., 2]
        self.bc = d["bc"]
        self.cfl = dtype(d["cfl"])
        self.steady = d["steady"]
        self.dtg = dtype(d.get("dtGlobal") or 0)

    # ---------------------------------------------------------------- state helpers
    def prim(self, U):
        g = self.g
        rho = U[..., 0]
        u = U[..., 1] / rho
        v = U[..., 2] / rho
        p = (g - 1) * (U[..., 3] - 0.5 * rho * (u * u + v * v))
        return np.stack([rho, u, v, p], axis=-1)

    def ghost(self, side, Wn0, Wn1, nx, ny):
        """Two ghost layers for one side. Wn0: interior cells next to the boundary, Wn1: the next
        ones in; nx, ny: the boundary face normal. Returns (g0, g1): g0 adjacent to the boundary."""
        b = self.bc[side]
        t = b["type"]
        g = self.g
        if t == EXTRAP:
            return Wn0.copy(), Wn0.copy()
        if t == WALL:
            def refl(W):
                W = W.copy()
                vn = W[..., 1] * nx + W[..., 2] * ny
                W[..., 1] -= 2 * vn * nx
                W[..., 2] -= 2 * vn * ny
                return W
            return refl(Wn0), refl(Wn1)
        p4 = [self.dt_(x) for x in b["p"]]
        if t == FIXED:
            W = np.empty_like(Wn0)
            W[...] = np.asarray(p4, dtype=self.dt_)
            return W, W.copy()
        if t == STAG:
            # Characteristic subsonic inflow (Blazek 2015, sec. 8.5): total enthalpy, entropy and flow
            # direction fixed; the outgoing invariant R- = u_n - 2c/(g-1) is taken from the interior.
            p0, rho0, ex, ey = p4
            c0sq = g * p0 / rho0
            dn = ex * nx + ey * ny
            rm = (Wn0[..., 1] * nx + Wn0[..., 2] * ny) - 2 * np.sqrt(g * Wn0[..., 3] / Wn0[..., 0]) / (g - 1)
            qa = 1 + 2 / ((g - 1) * dn * dn)
            qb = 2 * rm / (dn * dn)
            qc = (g - 1) * rm * rm / (2 * dn * dn) - c0sq
            cb = (-qb + np.sqrt(np.maximum(qb * qb - 4 * qa * qc, 0))) / (2 * qa)
            cb = np.minimum(cb, np.sqrt(c0sq))
            q = np.maximum((rm + 2 * cb / (g - 1)) / dn, 0)
            pb = p0 * (cb * cb / c0sq) ** (g / (g - 1))
            rb = g * pb / (cb * cb)
            W = np.stack([rb, q * ex, q * ey, pb], axis=-1)
            return W, W.copy()
        if t == BACKPRESS:
            pb = p4[0]
            c = np.sqrt(g * Wn0[..., 3] / Wn0[..., 0])
            mn = (Wn0[..., 1] * nx + Wn0[..., 2] * ny) / c
            W = Wn0.copy()
            W[..., 3] = np.where(mn >= 1, Wn0[..., 3], pb)
            return W, W.copy()
        raise ValueError(t)

    @staticmethod
    def minmod(a, b):
        return np.where(a * b > 0, np.sign(a) * np.minimum(np.abs(a), np.abs(b)), 0).astype(a.dtype)

    def hllc(self, WL, WR, nx, ny):
        g = self.g
        rL, uL, vL, pL = (WL[..., k] for k in range(4))
        rR, uR, vR, pR = (WR[..., k] for k in range(4))
        unL = uL * nx + vL * ny
        utL = -uL * ny + vL * nx
        unR = uR * nx + vR * ny
        utR = -uR * ny + vR * nx
        cL = np.sqrt(g * pL / rL)
        cR = np.sqrt(g * pR / rR)
        EL = pL / (g - 1) + 0.5 * rL * (uL * uL + vL * vL)
        ER = pR / (g - 1) + 0.5 * rR * (uR * uR + vR * vR)
        SL = np.minimum(unL - cL, unR - cR)
        SR = np.maximum(unL + cL, unR + cR)
        SM = (pR - pL + rL * unL * (SL - unL) - rR * unR * (SR - unR)) / (rL * (SL - unL) - rR * (SR - unR))

        def F(r, un, ut, p, E):
            return np.stack([r * un, r * un * un + p, r * un * ut, un * (E + p)], axis=-1)

        def Ustar(r, un, ut, p, E, S):
            f = r * (S - un) / (S - SM)
            return np.stack([f, f * SM, f * ut, f * (E / r + (SM - un) * (SM + p / (r * (S - un))))], axis=-1)

        FL = F(rL, unL, utL, pL, EL)
        FR = F(rR, unR, utR, pR, ER)
        UL = np.stack([rL, rL * unL, rL * utL, EL], axis=-1)
        UR = np.stack([rR, rR * unR, rR * utR, ER], axis=-1)
        FsL = FL + SL[..., None] * (Ustar(rL, unL, utL, pL, EL, SL) - UL)
        FsR = FR + SR[..., None] * (Ustar(rR, unR, utR, pR, ER, SR) - UR)
        Fn = np.where((SL >= 0)[..., None], FL,
                      np.where((SR <= 0)[..., None], FR, np.where((SM >= 0)[..., None], FsL, FsR)))
        out = np.empty_like(Fn)
        out[..., 0] = Fn[..., 0]
        out[..., 1] = Fn[..., 1] * nx - Fn[..., 2] * ny
        out[..., 2] = Fn[..., 1] * ny + Fn[..., 2] * nx
        out[..., 3] = Fn[..., 3]
        return out

    def face_flux(self, Wm2, Wm1, Wp0, Wp1, nx, ny, S):
        """Faces between cells m1 (left) and p0 (right); m2, p1 are the next cells out."""
        dL = self.minmod(Wm1 - Wm2, Wp0 - Wm1)
        dR = self.minmod(Wp0 - Wm1, Wp1 - Wp0)
        WL = Wm1 + 0.5 * dL
        WR = Wp0 - 0.5 * dR
        bad = (WL[..., 0] <= 0) | (WL[..., 3] <= 0) | (WR[..., 0] <= 0) | (WR[..., 3] <= 0)
        WL = np.where(bad[..., None], Wm1, WL)
        WR = np.where(bad[..., None], Wp0, WR)
        return self.hllc(WL, WR, nx, ny) * S[..., None]

    def residual(self, U):
        W = self.prim(U)
        ni, nj = self.ni, self.nj
        # i direction: pad to (nj, ni+4)
        Wi = np.empty((nj, ni + 4, 4), dtype=self.dt_)
        Wi[:, 2:ni + 2] = W
        g0, g1 = self.ghost("imin", W[:, 0], W[:, 1], self.nIx[:, 0], self.nIy[:, 0])
        Wi[:, 1], Wi[:, 0] = g0, g1
        g0, g1 = self.ghost("imax", W[:, ni - 1], W[:, ni - 2], self.nIx[:, ni], self.nIy[:, ni])
        Wi[:, ni + 2], Wi[:, ni + 3] = g0, g1
        FI = self.face_flux(Wi[:, 0:ni + 1], Wi[:, 1:ni + 2], Wi[:, 2:ni + 3], Wi[:, 3:ni + 4],
                            self.nIx, self.nIy, self.SI)
        Wj = np.empty((nj + 4, ni, 4), dtype=self.dt_)
        Wj[2:nj + 2] = W
        g0, g1 = self.ghost("jmin", W[0], W[1], self.nJx[0], self.nJy[0])
        Wj[1], Wj[0] = g0, g1
        g0, g1 = self.ghost("jmax", W[nj - 1], W[nj - 2], self.nJx[nj], self.nJy[nj])
        Wj[nj + 2], Wj[nj + 3] = g0, g1
        FJ = self.face_flux(Wj[0:nj + 1], Wj[1:nj + 2], Wj[2:nj + 3], Wj[3:nj + 4],
                            self.nJx, self.nJy, self.SJ)
        R = FI[:, 1:] - FI[:, :-1] + FJ[1:] - FJ[:-1]
        if self.axi:
            R[..., 2] -= W[..., 3] * self.srcA
        return R, W, FI

    def local_dt(self, W):
        g = self.g
        c = np.sqrt(g * W[..., 3] / W[..., 0])
        u, v = W[..., 1], W[..., 2]

        def lam(nx, ny, S):
            return (np.abs(u * nx + v * ny) + c) * S

        s = (lam(self.nIx[:, :-1], self.nIy[:, :-1], self.SI[:, :-1]) + lam(self.nIx[:, 1:], self.nIy[:, 1:], self.SI[:, 1:])
             + lam(self.nJx[:-1], self.nJy[:-1], self.SJ[:-1]) + lam(self.nJx[1:], self.nJy[1:], self.SJ[1:]))
        return self.cfl * self.V / (self.dt_(0.5) * s)

    def step(self):
        U0 = self.U
        if self.steady:
            dt = self.local_dt(self.prim(U0))
        else:
            dt = np.full(self.V.shape, self.dtg, dtype=self.dt_)
        R, _, _ = self.residual(U0)
        f = (dt / self.V)[..., None]
        U1 = U0 - f * R
        res = np.sqrt(np.mean((R[..., 0] / self.V) ** 2, dtype=np.float64))
        R2, _, self.FI = self.residual(U1)
        self.U = (self.dt_(0.5) * U0 + self.dt_(0.5) * (U1 - f * R2)).astype(self.dt_)
        return res


def run(d: dict, dtype, iters: int | None = None, log=print):
    cs = Case(d, dtype)
    hist = []
    t0 = time.perf_counter()
    n = iters if iters is not None else (d["steps"] if not d["steady"] else d.get("maxIters", 50000))
    rmax = 0.0
    for k in range(1, n + 1):
        r = cs.step()
        if not np.isfinite(r):
            raise FloatingPointError(f"{cs.name}: residual not finite at iteration {k}")
        if k <= 5:
            rmax = max(rmax, r)
        if k % 100 == 0 or k == n:
            hist.append([k, r])
            if d["steady"] and k > 5 and r <= rmax * 1e-4:
                break
            if k % 2000 == 0:
                log(f"  {cs.name} {k}: res {r / rmax:.3e}")
    return cs, hist, rmax, time.perf_counter() - t0


def main(argv):
    src, out = Path(argv[0]), Path(argv[1])
    dtype = np.float32 if "--dtype" in argv and argv[argv.index("--dtype") + 1] == "f32" else np.float64
    iters = int(argv[argv.index("--iters") + 1]) if "--iters" in argv else None
    d = json.loads(src.read_text(encoding="utf-8"))
    cs, hist, rmax, secs = run(d, dtype, iters)
    res = {"case": d["name"], "dtype": np.dtype(dtype).name, "ni": cs.ni, "nj": cs.nj, "seconds": secs,
           "res_hist": hist, "res_max5": rmax,
           "U": [float(x) for x in cs.U.reshape(-1)],
           "FI_in": [float(x) for x in cs.FI[:, 0].reshape(-1)],
           "FI_out": [float(x) for x in cs.FI[:, -1].reshape(-1)]}
    out.write_text(json.dumps(res), encoding="utf-8")
    print(f"{d['name']} {res['dtype']}: {len(hist) and hist[-1][0]} iterations, {secs:.1f} s -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
