"""Turbulent flow on the flow pages (CFD-02; verify_T32a F1 to F5; ADR-037 decisions 21 to 23).

F1, F2: a flat plate at a low and a supersonic Mach number, run with the app's own graphics kernels, against van Driest's second theory and the law of the wall. F3: the same kernels beside the engine's
64-bit solver after the same number of iterations. F4: flows without friction and laminar ones, hashed bit for bit in the engine and on the graphics card. F5: a small engine's nozzle with the three
models. Beside them, without a limit: the length of a jet's core.

The graphics card runs through Dawn in Node: $DAWN_NODE names the folder that holds the npm package "webgpu"; here it draws on lavapipe, which $VK_ICD_FILENAMES names."""

from __future__ import annotations

import hashlib
import math
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

FILES = ("engine/rocketstudio/cfd_host/turbulence.py", "engine/rocketstudio/cfd_host/flow.py", "engine/rocketstudio/cfd_host/case.py", "engine/rocketstudio/cfd_host/known.py", "engine/rocketstudio/cfd_host/post.py",
         "engine/rocketstudio/cfd_host/module.py", "app/ui/shell/js/cfd/kernels.wgsl", "app/ui/shell/js/cfd/solver.js", "tools/t28/gpu.mjs", "tools/t32a/turbulence.py")
PLATES = {"low": (0.5, 1e7, (64, 40), 2e-4, 24000), "supersonic": (3.0, 1e7, (64, 48), 1.5e-4, 7000)}          # Mach number, Reynolds number, cells, height of the first one, iterations
GAS = (1.2, 3.0e6, 1500.0, 0.024)                                                                            # gamma, Pa, m/s, kg/mol
NOZZLE = {"throat_radius_m": 0.02, "exit_radius_m": 0.04}


def gpu(cases: list[tuple], root: Path | None = None) -> list[tuple[dict, np.ndarray, np.ndarray | None]]:
    """[(case, {"iterations": n} | {"cap": n, "orders": x})] -> [(what the run says, conserved quantities, nu~)], with the kernels of the tree the engine in use belongs to."""
    import rocketstudio
    from rocketstudio.cfd_host import case as C
    root = root or Path(rocketstudio.__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="t32a_") as tmp:
        files = []
        for k, (c, run) in enumerate(cases):
            files.append(Path(tmp) / f"{k}.bin")
            files[-1].write_bytes(C.pack({**C.header(c), "run": run}, C.arrays(c)))
        p = subprocess.run(["node", str(root / "tools" / "t28" / "gpu.mjs"), *map(str, files)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3000)
        if p.returncode:
            raise RuntimeError(f"gpu.mjs: {(p.stderr or p.stdout)[-800:]}")
        out = []
        for (c, _), f in zip(cases, files):
            h, a = C.unpack(Path(f"{f}.out").read_bytes())
            out.append((h, a["U"].reshape(c.U0.shape).astype(float), a["nu"].reshape(c.mesh.shape).astype(float) if "nu" in a else None))
        return out


def _gas():
    from rocketstudio.cfd_host.gas import Gas
    return Gas(*GAS)


def contour(throat: float = 0.02, exit_: float = 0.04, kind: str = "conical") -> dict:
    """A cone of 15 degrees behind a rounded throat, or the shortest contour with a parallel jet ("moc"); the radii in metres."""
    from t28 import flows
    return flows.contour(kind, throat, exit_)[0]


# ----------------------------------------------------------------------------- as before

def digests() -> dict[str, str]:
    """Flows of the kinds there were before, in the engine and on the graphics card."""
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host import known as K
    k, gas = contour(), _gas()
    todo = {"nozzle and plume, no friction": C.nozzle_case(k, gas, cells=3000), "nozzle and plume, laminar": C.nozzle_case(k, gas, cells=3000, laminar=True), "nozzle, laminar": C.nozzle_case(k, gas, cells=2000, domain="nozzle", laminar=True),
            "sudden start, laminar": C.nozzle_case(k, gas, cells=2000, domain="nozzle", laminar=True, t_end_s=1e-4), "flat plate, laminar": K.plate(cells=(48, 24))}
    out = {}
    for name, c in todo.items():
        s = F.Solver(c)
        for _ in range(60):
            s.step()
        out[f"engine: {name}"] = hashlib.sha256(s.U.tobytes()).hexdigest()
    for (name, _), (_, U, _) in zip(todo.items(), gpu([(c, {"iterations": 200}) for c in todo.values()])):
        out[f"graphics card: {name}"] = hashlib.sha256(U.tobytes()).hexdigest()
    return out


# ----------------------------------------------------------------------------- the measurements

def plate(name: str) -> dict:
    from rocketstudio.cfd_host import known as K
    mach, re, cells, first, n = PLATES[name]
    c = K.turbulent_plate(mach, re, cells, first)
    (h, U, nu), = gpu([(c, {"iterations": n, "every": 1000})])
    from rocketstudio.cfd_host import flow as F
    r = K.measure_turbulent_plate(replace(c, nu0=nu), F.primitive(U, c.gamma), mach, re)
    return {**r, "iterations": h["at"], "residual": [h["history"][0][1], h["history"][-1][1]], "adapter": h["adapter"]}


def twins() -> list[dict]:
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host import known as K
    k, gas, n = contour(), _gas(), 300
    todo = [("nozzle", C.nozzle_case(k, gas, cells=2000, domain="nozzle", turbulent=True)), ("nozzle and plume", C.nozzle_case(k, gas, cells=3000, turbulent=True)), ("plate, supersonic", K.turbulent_plate(3.0, 1e7, (48, 32), 3e-4))]
    rows = []
    for (name, c), (h, U, nu) in zip(todo, gpu([(c, {"iterations": n}) for _, c in todo])):
        s = F.Solver(c)
        for _ in range(n):
            s.step()
        there = ~c.mesh.blank
        a, b = F.primitive(U, c.gamma)[there], F.primitive(s.U, c.gamma)[there]
        rows += [{"what": f"{name}: density and pressure", "rel": float(np.abs(a[:, [0, 3]] / b[:, [0, 3]] - 1).max()), "iterations": n},
                 {"what": f"{name}: turbulence of the model", "rel": float((np.abs(nu - s.turb.nu)[there] / s.turb.nu[there]).max()), "iterations": n}]
    return rows


def nozzle() -> dict:
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host import post
    k, gas = contour(NOZZLE["throat_radius_m"], NOZZLE["exit_radius_m"]), _gas()
    todo = {n: C.nozzle_case(k, gas, cells=6000, domain="nozzle", **kw) for n, kw in (("euler", {}), ("laminar", {"laminar": True}), ("turbulent", {"turbulent": True}))}
    with ThreadPoolExecutor(3) as pool:
        got = dict(zip(todo, pool.map(lambda c: gpu([(c, {"cap": 40000, "orders": 4})])[0], todo.values())))
    thrust, out = {}, {}
    for n, c in todo.items():
        h, U, nu = got[n]
        f = post.Flow(replace(c, nu0=nu), F.primitive(U, c.gamma), gas)
        rows = {r["id"]: r["axial_N"] for r in f.forces()["rows"]}
        thrust[n] = f.exit()["thrust_N"]
        out[n] = {"verdict": h["verdict"], "iterations": h["at"], "orders": h["fallen"], "thrust_N": thrust[n], "friction_N": rows.get("friction"), "force_balance": rows["total"] / thrust[n] - 1, **({"boundary_layer": f.boundary_layer()} if nu is not None else {})}
    t = out["turbulent"]
    return {"runs": out, "converged": t["verdict"] in ("converged", "floor"), "reason": t["verdict"], "friction_loss": 1 - thrust["turbulent"] / thrust["euler"], "laminar_loss": 1 - thrust["laminar"] / thrust["euler"],
            "throat_reynolds": todo["turbulent"].meta["throat_reynolds"]}


def core() -> dict:
    """A jet at the ambient pressure and temperature: where the speed on its axis has fallen by 5 %, beside the core that J. C. Lau, P. J. Morris and M. J. Fisher measured with a laser for Mach numbers of 0.3 to
    1.4 (J. Fluid Mech. 93, 1979), 4.2 + 1.1 M^2 diameters, carried on to this jet's Mach number. The nozzle gives a parallel jet, so that no shocks of its own disturb the axis. Shown, without a limit."""
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host.gas import static
    gas = _gas()
    k = contour(kind="moc")
    me, pe = C.exit_state((NOZZLE["exit_radius_m"] / NOZZLE["throat_radius_m"]) ** 2, gas.gamma)
    t = static(me, gas.gamma)
    c = C.nozzle_case(k, gas, cells=9000, ambient_p_Pa=pe * gas.p0_Pa, ambient_T_K=t[0] / t[1] * gas.t0_K, plume_length_d=24, turbulent=True)
    (h, U, nu), = gpu([(c, {"cap": 20000, "orders": 4})])
    W = F.primitive(np.where(c.mesh.blank[..., None], F.conserved(1.0, 0.0, 0.0, 1.0, c.gamma), U), c.gamma)
    x = 0.5 * (c.mesh.x[0, 1:] + c.mesh.x[0, :-1]) / (2 * c.meta["exit_radius"])
    x -= c.mesh.x[0, c.mesh.i_exit] / (2 * c.meta["exit_radius"])
    u = W[0, :, 1]
    down = x > 0
    top = float(np.maximum.accumulate(u[down])[-1])
    after = np.nonzero(down & (u < 0.95 * top) & (x > x[down][int(np.argmax(u[down]))]))[0]
    return {"exit_mach": me, "verdict": h["verdict"], "iterations": h["at"], "core_diameters": float(x[after[0]]) if len(after) else None, "measured_by_lau": 4.2 + 1.1 * me * me, "end_of_mesh_diameters": float(x[-1]), "axis": [[round(float(a), 2), round(float(b), 4)] for a, b in zip(x[down][::6], u[down][::6] / top)]}


def measure() -> dict:
    from .common import unchanged
    with ThreadPoolExecutor(2) as pool:
        low, high, jet = pool.submit(plate, "low"), pool.submit(plate, "supersonic"), pool.submit(core)
        out = {"low": low.result(), "supersonic": high.result(), "jet": jet.result()}
    out.update(nozzle=nozzle(), f32_f64=twins(), unchanged=unchanged("turbulence", digests()))
    assert math.isfinite(out["nozzle"]["friction_loss"])
    return out
