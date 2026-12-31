"""What verify_T28 reads in results/T28/flow.json: flows worked out by the app's own solver.js and kernels.wgsl on a graphics card (tools/t28/gpu.mjs: Dawn, the WebGPU of Chromium), judged by the
engine as the page's runs are. The flows with an exact answer are those of rocketstudio.cfd_host.known; every other one goes through cfd_host.module.build and finish, the way of a run on the page.

One function per part, each on its own: `tools/run_T28.py flow [part ...]`."""

from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

GAMMA, CSTAR, P0, MOLAR = 1.2, 1500.0, 3.0e6, 0.024                  # the gas of the parts that need no engine
CONE = {"gamma": 1.2, "area_ratio": 10, "cells": [160, 40]}


# ----------------------------------------------------------------------------- on the graphics card

def gpu(cases: list[tuple], mirror_first: bool = False) -> list[tuple[dict, np.ndarray]]:
    """[(case, {"iterations": n} | {"cap": n, "orders": x} | {"timing": True})] -> [(what the run says, conserved quantities)]."""
    from rocketstudio.cfd_host import case as C
    with tempfile.TemporaryDirectory(prefix="t28_") as tmp:
        files = []
        for k, (c, run) in enumerate(cases):
            head = {**C.header(c), "run": run, **({"mirror_first": True} if mirror_first else {})}
            files.append(Path(tmp) / f"{k}.bin")
            files[-1].write_bytes(C.pack(head, C.arrays(c)))
        p = subprocess.run(["node", str(ROOT / "tools" / "t28" / "gpu.mjs"), *map(str, files)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=9000)
        print(p.stdout.rstrip(), flush=True)
        if p.returncode:
            raise RuntimeError(f"gpu.mjs: {(p.stderr or p.stdout)[-600:]}")
        out = []
        for (c, _), f in zip(cases, files):
            h, a = C.unpack(Path(f"{f}.out").read_bytes())
            out.append((h, a["U"].reshape(c.U0.shape).astype(float)))
        return out


def stamp(h: dict) -> dict:
    return {"solver": "webgpu", "adapter": h["adapter"]}


def prim(c, U: np.ndarray) -> np.ndarray:
    from rocketstudio.cfd_host import flow as F
    U = np.where(c.mesh.blank[..., None], F.conserved(1.0, 0.0, 0.0, 1.0, c.gamma), U)
    return F.primitive(U, c.gamma)


def fluxes(c, U: np.ndarray):
    """Flow through every face along the mesh, and the friction at the rows, from the finished field."""
    from rocketstudio.cfd_host import flow as F
    s = F.Solver(c)
    s.U = np.where(c.mesh.blank[..., None], s.U, U)
    _, FI, _ = s.residual(s.U)
    return FI, (-s._viscous(prim(c, U), "j") if c.laminar else None)


def data(case: str) -> dict:
    return json.loads((ROOT / "validation" / "cases" / case / "case.yaml").read_text(encoding="utf-8"))["data"]


def contour(kind: str = "conical", throat: float = 0.02, exit_: float = 0.04, inlet: float = 0.05, half_angle_deg: float = 15.0, **k) -> tuple[dict, object]:
    from rocketstudio.nozzle import contour as K
    from rocketstudio.nozzle import module as N
    c = K.build(N.geometry_dict({**N.ContourIn(type=kind).model_dump(mode="python"), **k}, throat, exit_, math.radians(half_angle_deg), inlet, GAMMA))
    return {"x_m": list(c.x), "r_m": list(c.r)}, c


# ----------------------------------------------------------------------------- through the app's module

def nozzle_values(inputs: dict, upstream: dict | None = None) -> dict:
    from rocketstudio.nozzle import module as N
    return N.solve(N.NozzleInputs.model_validate(inputs), upstream or {}, {}, None).values


def own_nozzle(kind: str = "conical", *, throat: float = 0.02, exit_: float = 0.056, pc: float = P0, ambient: float | None = None, **k) -> dict:
    d = {"engine": {"source": None}, "contour": {"type": kind, **k}, "geometry": {"throat_diameter_m": throat, "exit_diameter_m": exit_, "half_angle_rad": math.radians(15.0)}, "gas": {"gamma": GAMMA, "cstar_m_s": CSTAR, "pc_Pa": pc}}
    v = nozzle_values(d)
    if ambient is not None:
        v = {**v, "operating": {**v["operating"], "ambient_p_Pa": ambient}}
    return v


def app_run(nozzle: dict, **changes) -> tuple[dict, dict, object]:
    """(result values, what the run says, the case) of a flow field with these inputs, as the page works it out."""
    return app_runs([(nozzle, changes)])[0]


def app_runs(todo: list[tuple[dict, dict]]) -> list[tuple[dict, dict, object]]:
    from rocketstudio.cfd_host import module as cm
    ready = []
    for nozzle, changes in todo:
        i = cm.CfdInputs.model_validate({**cm.default_inputs(), "molar_mass_kg_mol": MOLAR, **changes})
        c, k = cm.build(i, nozzle)
        ready.append((i, nozzle, c, k))
    out = []
    for (i, nozzle, c, k), (h, U) in zip(ready, gpu([(c, {"cap": i.max_iterations if not c.unsteady else 400000, "orders": i.orders}) for i, _, c, _ in ready])):
        history = [[r[0], r[1], r[2], r[3], r[4], r[5], r[7]] for r in h["history"]]
        done = {"U": U, "history": history, "stopped": False, "solver": {"id": "webgpu", "name": "graphics card, 32-bit", "adapter": h["adapter"], "seconds": h["seconds"], "ms_per_iteration": h["ms_per_iteration"], "bytes": h["bytes"]}}
        out.append((cm.finish(i, nozzle, c, k, done).values, {**h, "U": U}, c))
    return out


# ----------------------------------------------------------------------------- flows with an exact answer (S1 to S7, L1 to L3)

def sod() -> dict:
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host import known as K
    d = data("V-CFD-01")
    c = K.sod(d)
    (h, U), = gpu([(c, {"cap": 3000})])
    W = prim(c, U)
    s = F.Solver(c)
    while s.time < c.t_end * (1 - 1e-12):
        s.step()
    V = F.primitive(s.U, c.gamma)
    return {**stamp(h), "cells": c.mesh.shape[1], "time_step": "solver", **{k: v for k, v in K.measure_sod(d, W).items()}, "f32_f64_max": float(np.abs(W[..., [0, 3]] - V[..., [0, 3]]).max()), "iterations": h["at"]}


def nozzle_q1d() -> dict:
    from rocketstudio.cfd_host import known as K
    d = data("V-CFD-05")
    c = K.duct(d)
    (h, U), = gpu([(c, {"cap": 30000})])
    m = K.measure_duct(d, prim(c, U), fluxes(c, U)[0])
    return {**stamp(h), "gamma": d["gamma"], "area_ratio": d["area_ratio"] if "area_ratio" in d else m["area_ratio"], **m, "verdict": h["verdict"], "iterations": h["at"]}


def normal_shock() -> dict:
    from rocketstudio.cfd_host import known as K
    d = data("V-CFD-04")
    c = K.duct(d)
    (h, U), = gpu([(c, {"cap": 40000})])
    return {**stamp(h), **K.measure_duct(d, prim(c, U), fluxes(c, U)[0]), "verdict": h["verdict"], "iterations": h["at"]}


def wedge() -> dict:
    from rocketstudio.cfd_host import known as K
    d = data("V-CFD-02")
    c = K.wedge(d)
    (h, U), = gpu([(c, {"cap": 20000})])
    return {**stamp(h), "mach": d["mach"], "angle_deg": d["angle_deg"], "gamma": d["gamma"], **K.measure_wedge(d, c, prim(c, U)), "verdict": h["verdict"], "iterations": h["at"]}


def conical15() -> dict:
    from rocketstudio.cfd_host import known as K
    c = K.cone(CONE)
    (h, U), = gpu([(c, {"cap": 30000})])
    return {**stamp(h), "gamma": CONE["gamma"], **K.measure_cone(CONE, c, prim(c, U), fluxes(c, U)[0]), "verdict": h["verdict"], "iterations": h["at"]}


def _from_t4(name: str, ni: int, nj: int) -> tuple[dict, object]:
    """A case of T4's own list (app/ui/gpu/cases.js), for T4's reference solver and for today's."""
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host import mesh as M
    with tempfile.TemporaryDirectory(prefix="t28_t4_") as tmp:
        f = Path(tmp) / "case.json"
        subprocess.run(["node", str(ROOT / "tools" / "t4" / "export_case.mjs"), name, str(f), str(ni), str(nj)], check=True, stdout=subprocess.DEVNULL)
        d = json.loads(f.read_text(encoding="utf-8"))
    x, y = (np.array(d[k]).reshape(nj + 1, ni + 1) for k in ("x", "y"))
    m = M.Mesh(x, y, np.zeros((nj, ni), bool), d["mode"] == "axi")
    slots = [(d["bc"][s]["type"], tuple(d["bc"][s].get("p") or (0, 0, 0, 0))) for s in ("imin", "imax", "jmin", "jmax")]
    return d, F.Case(m, d["gamma"], slots, *M.codes(m.blank, 1, 2, 3, 4), np.array(d["U0"]).reshape(nj, ni, 4), cfl=d["cfl"], name=name)


def as_t4() -> dict:
    """T4's three cases, 200 iterations, by T4's reference (tools/t4/euler_ref.py) and by today's kernels. T4 mirrored the gas at a wall before the reconstruction, T28 after it (ADR-031 decision 22):
    the kernels keep the old order behind a constant, and run with it here, so that everything else is compared."""
    sys.path.insert(0, str(ROOT / "tools" / "t4"))
    import euler_ref
    from rocketstudio.cfd_host import flow as F
    todo = [_from_t4(*a) for a in (("nozzle_q1d", 96, 12), ("wedge", 60, 30), ("conical15", 80, 20))]
    rows = []
    for (d, c), (h, U) in zip(todo, gpu([(c, {"iterations": 200}) for _, c in todo], mirror_first=True)):
        ref = euler_ref.Case(d)
        for _ in range(200):
            ref.step()
        a, b = F.primitive(U, c.gamma), F.primitive(ref.U.reshape(U.shape), c.gamma)
        rows.append({"case": c.name, "iterations": h["at"], "largest": float(np.abs(a[..., [0, 3]] / b[..., [0, 3]] - 1).max())})
    return {**stamp(h), "rows": rows}


def f32_f64() -> dict:
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host.gas import Gas
    k, _ = contour()
    gas, thin = Gas(GAMMA, P0, CSTAR, MOLAR), Gas(GAMMA, 1e5, CSTAR, MOLAR)
    todo = [("nozzle_plume", C.nozzle_case(k, gas, cells=3000)), ("nozzle_laminar", C.nozzle_case(k, thin, cells=2000, domain="nozzle", ambient_p_Pa=1000.0, laminar=True)), ("plume_laminar", C.nozzle_case(k, gas, cells=3000, laminar=True)),
            ("sudden_start", C.nozzle_case(k, gas, cells=3000, t_end_s=1e-4))]
    rows = []
    for (name, c), (h, U) in zip(todo, gpu([(c, {"iterations": 200}) for _, c in todo])):
        s = F.Solver(c)
        for _ in range(200):
            s.step()
        there = ~c.mesh.blank
        a, b = F.primitive(U, c.gamma)[there], F.primitive(s.U, c.gamma)[there]
        rows.append({"case": name, "iterations": h["at"], "largest": float(np.abs(a[:, [0, 3]] / b[:, [0, 3]] - 1).max())})
    return {**stamp(h), "rows": rows}


def couette() -> dict:
    from rocketstudio.cfd_host import known as K
    d = data("V-CFD-03")
    cases = [("constant", 0.0), ("power", 0.7)]
    rows = []
    cs = [K.couette(d, e) for _, e in cases]
    for (name, e), c, (h, U) in zip(cases, cs, gpu([(c, {"cap": 30000}) for c in cs])):
        rows.append({"viscosity": name, "exponent": e, "mach": d["mach"], **K.measure_couette(d, e, prim(c, U)), "verdict": h["verdict"], "iterations": h["at"]})
    return {**stamp(h), "rows": rows}


def flat_plate() -> dict:
    from rocketstudio.cfd_host import known as K
    c = K.plate()
    (h, U), = gpu([(c, {"cap": 80000})])
    got = K.measure_plate(c, prim(c, U), fluxes(c, U)[1])
    return {**stamp(h), "rows": got["rows"] if isinstance(got, dict) else got, "verdict": h["verdict"], "iterations": h["at"]}


def pipe() -> dict:
    from rocketstudio.cfd_host import known as K
    c = K.pipe()
    (h, U), = gpu([(c, {"cap": 40000})])
    return {**stamp(h), **K.measure_pipe(c, prim(c, U), fluxes(c, U)[1]), "verdict": h["verdict"], "iterations": h["at"]}


# ----------------------------------------------------------------------------- the app's nozzles and plumes (N1 to N3)

def nozzles() -> dict:
    """The four contours alone on the coarse mesh; area ratio 10.5, where a divergence factor is tabulated for the bell. The Mach number at the wall is the one of the wall's pressure, as it is measured in a
    nozzle: the cell at the wall also carries a little numerical heat from the throat's corner, which lowers its own Mach number (exit_wall_cell_mach; ADR-031 decision 26)."""
    from rocketstudio.cfd_host.gas import mach_of_pressure
    kinds = ("moc", "conical", "bell", "tic")
    values = [own_nozzle(k, exit_=0.0648) for k in kinds]
    rows = []
    for kind, n, (v, h, c) in zip(kinds, values, app_runs([(n, {"mesh": "coarse", "domain": "nozzle", "ambient": "own", "ambient_p_Pa": 2000.0, "max_iterations": 80000}) for n in values])):
        W, e, g = prim(c, h["U"]), v["exit"], v["gas"]
        at = math.pi * v["mesh"]["throat_radius_m"] ** 2
        ie, nj = c.mesh.i_exit or c.mesh.shape[1], c.mesh.nj_in
        q = W[:nj, ie - 1]
        mach = np.sqrt((q[:, 1] ** 2 + q[:, 2] ** 2) * q[:, 0] / (g["gamma"] * q[:, 3]))
        up = (n["geometry"].get("upstream_radius_ratio") if isinstance(n.get("geometry"), dict) else None) or _curvature()
        row = {"type": kind, "gamma": g["gamma"], "area_ratio": (v["mesh"]["exit_radius_m"] / v["mesh"]["throat_radius_m"]) ** 2, "cells": v["mesh"]["cells"], "verdict": v["convergence"]["verdict"], "orders": v["convergence"]["orders"], "iterations": h["at"],
               "mass_balance": v["balance"]["mass"], "force_balance": v["balance"]["force"], "throat_curvature": up, "cd": e["mdot_kg_s"] * g["cstar_m_s"] / (g["p0_Pa"] * at), "cf_vac": e["thrust_vac_N"] / (g["p0_Pa"] * at),
               "divergence_factor": v["one_dimensional"]["divergence_factor"], "exit_axis_mach": float(mach[0]), "exit_wall_mach": float(mach_of_pressure(float(q[-1, 3]), g["gamma"])),
               "exit_wall_cell_mach": float(mach[-1])}
        if kind == "moc":
            row["design_mach"] = n["geometry"]["design_mach"]
        rows.append(row)
    return {**stamp(h), "rows": rows}


def _curvature() -> float:
    from rocketstudio.nozzle import module as N
    return float(N.ContourIn().upstream_radius_ratio)


def _axis(c, U) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(distance from the exit in exit diameters, pressure over ambient, Mach number) along the axis of a plume."""
    from rocketstudio.cfd_host import mesh as M
    W, g = prim(c, U)[0], M.geometry(c.mesh)
    x = (g["cx"][0] - c.mesh.x[0, c.mesh.i_exit]) / (2 * c.meta["exit_radius"])
    mach = np.sqrt((W[:, 1] ** 2 + W[:, 2] ** 2) * W[:, 0] / (c.gamma * W[:, 3]))
    k = x > 0
    return x[k], W[k, 3] / c.meta["ambient_p"], mach[k]


def jet(mach: float, pe_over_pa: float, *, cells: int = 16000, length_d: float = 10.0):
    """A jet that leaves a straight pipe at one Mach number and one pressure, the jet of Prandtl's and Pack's theory: the app's mesh and boundaries of a plume, with the given state at the pipe's start."""
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host.gas import Gas, static
    p, rho, q = (float(z) for z in static(mach, GAMMA))
    r = 0.02
    c = C.nozzle_case({"x_m": [-2 * r, -r, 0.0, r], "r_m": [r, r, r, r]}, Gas(GAMMA, P0, CSTAR, MOLAR), cells=cells, ambient_p_Pa=P0 * p / pe_over_pa, plume_length_d=length_d, name=f"jet, Mach {mach:g}, pe/pa {pe_over_pa:g}")
    c.slots[C.INLET - 1] = (F.FIXED, (rho, q, 0.0, p))
    c.U0[:c.mesh.nj_in] = F.conserved(rho, q, 0.0, p, GAMMA)
    return c


JET_MACH = 2.5


def first_wave(x: np.ndarray, p: np.ndarray, guess: float) -> float:
    """Length of the first wave in the pressure along the axis, in exit diameters. The waves of a jet have lengths in the ratios of the zeros of J0, which no whole number describes, so the lows of the
    pressure do not repeat with any one of them (Pack 1950). Four such waves with free strengths and decays are fitted, and one free length for all."""
    from scipy.optimize import curve_fit
    from scipy.special import jn_zeros
    z = jn_zeros(0, 4) / jn_zeros(0, 1)[0]

    def waves(x, length, a, b, c, d, *decay):
        return 1.0 + sum(q * np.exp(-k * x) * np.cos(2 * math.pi * n * x / length) for q, k, n in zip((a, b, c, d), decay, z))
    best, _ = curve_fit(waves, x, p, p0=[guess, 0.15, -0.1, 0.05, -0.02, 0.05, 0.1, 0.2, 0.4], bounds=([0.6 * guess, -1, -1, -1, -1, 0, 0, 0, 0], [1.5 * guess, 1, 1, 1, 1, 5, 5, 5, 5]))
    return float(best[0])


def plumes() -> dict:
    """A jet that leaves at the ambient pressure, one a little above it (shock cells), and a sonic one far above it (Mach disk)."""
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host.gas import Gas, mach_of_pressure, static
    n = 0.02
    sonic = {"x_m": [-3 * n, -2 * n, -n, -0.5 * n, -0.15 * n, 0.0], "r_m": [1.6 * n / 2, 1.6 * n / 2, 1.25 * n / 2, 1.08 * n / 2, 1.008 * n / 2, n / 2]}
    ratio = 30.0
    cases = [jet(JET_MACH, 1.0), jet(JET_MACH, 1.1), C.nozzle_case(sonic, Gas(1.4, P0, CSTAR, MOLAR), cells=16000, ambient_p_Pa=P0 / ratio, name="disk")]
    got = gpu([(c, {"cap": 30000}) for c in cases])
    x, p, _ = _axis(cases[0], got[0][1])
    adapted = {"axis_pressure_error": float(np.abs(p[x < 4.0] - 1).max()), "to_diameters": 4.0, "verdict": got[0][0]["verdict"]}
    x, p, _ = _axis(cases[1], got[1][1])
    mj = float(mach_of_pressure(float(static(JET_MACH, GAMMA)[0]) / 1.1, GAMMA))
    dj = C.jet_radius(GAMMA, JET_MACH, 1.1)
    cells = {"jet_mach": mj, "pe_over_pa": 1.1, "cell_length_d": first_wave(x[x < 6.0], p[x < 6.0], 3.0) / dj, "to_diameters": 6.0, "verdict": got[1][0]["verdict"]}
    x, p, m = _axis(cases[2], got[2][1])
    top = int(np.argmax(m))
    after = top + int(np.argmin(np.diff(m[top:top + 60]))) if len(m) > top + 2 else top
    at = np.interp(0.5 * (m[top] + m[min(after + 4, len(m) - 1)]), m[top:after + 5][::-1], x[top:after + 5][::-1])
    disk = {"p0_over_pa": ratio, "gamma": 1.4, "disk_x_d": float(at), "mach_before": float(m[top]), "mach_after": float(m[min(after + 4, len(m) - 1)]), "verdict": got[2][0]["verdict"]}
    return {**stamp(got[0][0]), "adapted": adapted, "cells": cells, "disk": disk, "mesh_cells": [c.mesh.cells for c in cases], "iterations": [h["at"] for h, _ in got]}


def sudden_start() -> dict:
    n = own_nozzle(exit_=0.04)
    (v, h, c), (s, _, _) = app_runs([(n, {"mesh": "custom", "cells": 3000, "domain": "nozzle", "start": "sudden"}), (n, {"mesh": "custom", "cells": 3000, "domain": "nozzle"})])
    from rocketstudio.cfd_host import flow as F
    W0 = F.primitive(c.U0, c.gamma)
    t = v["convergence"]["history"]["thrust_N"]
    return {**stamp(h), "thrust_end_N": v["exit"]["thrust_N"], "thrust_steady_N": s["exit"]["thrust_N"], "time_reached_s": v["convergence"]["time_reached_s"], "time_asked_s": v["case"]["t_end_s"],
            "at_rest_first": bool(np.abs(W0[..., 1:3]).max() == 0.0), "thrust_rises": bool(abs(t[0]) < 0.02 * t[-1] and max(t) > 0.9 * t[-1]), "iterations": h["at"], "steady_verdict": s["convergence"]["verdict"]}


# ----------------------------------------------------------------------------- memory, time, engines (R1, R2, E1)

def memory() -> dict:
    from rocketstudio.cfd_host import case as C
    from rocketstudio.cfd_host.gas import Gas
    k, _ = contour()
    gas = Gas(GAMMA, P0, CSTAR, MOLAR)
    todo = [("nozzle, coarse", C.nozzle_case(k, gas, cells=25000, domain="nozzle")), ("nozzle and plume, medium", C.nozzle_case(k, gas, cells=100000)), ("nozzle and plume, laminar, coarse", C.nozzle_case(k, gas, cells=25000, laminar=True)),
            ("nozzle and plume, fine", C.nozzle_case(k, gas, cells=200000))]
    rows = [{"case": name, "estimated_bytes": C.memory_bytes(c.mesh.shape[1], c.mesh.shape[0], c.laminar, c.calm > 0), "allocated_bytes": h["bytes"]} for (name, c), (h, _) in zip(todo, gpu([(c, {"iterations": 10}) for _, c in todo]))]
    return {"solver": "webgpu", "adapter": _adapter_name(), "rows": rows}


_ADAPTER: list[str] = []


def _adapter_name() -> str:
    if not _ADAPTER:
        from rocketstudio.cfd_host import known as K
        (h, _), = gpu([(K.sod(data("V-CFD-01")), {"iterations": 1})])
        _ADAPTER.append(h["adapter"])
    return _ADAPTER[0]


def time_estimate() -> dict:
    """What the page would have said before the run, and what the run then took. As the page does it: a flow of another kind or size than the card has worked on is measured for a moment first."""
    from rocketstudio.api import t28
    from rocketstudio.cfd_host import module as cm
    n = own_nozzle(exit_=0.04)
    todo = [("nozzle and plume, draft", {"mesh": "draft"}), ("nozzle alone, draft", {"mesh": "draft", "domain": "nozzle"}), ("nozzle alone, 12,000 cells", {"mesh": "custom", "cells": 12000, "domain": "nozzle"})]
    kept, rows = [], []
    for _, ch in todo:
        c0, _ = cm.build(cm.CfdInputs.model_validate({**cm.default_inputs(), "molar_mass_kg_mol": MOLAR, **ch}), n)
        got = t28.speed(kept, c0.mesh.cells, "euler", c0.calm > 0)
        if not got or not got["near"]:
            (short, _), = gpu([(c0, {"timing": True})])
            kept.insert(0, {"cells": c0.mesh.cells, "model": "euler", "plume": c0.calm > 0, "ms": short["ms_per_iteration"]})
    for (name, _), (v, h, c) in zip(todo, app_runs([(n, {**ch, "max_iterations": 60000}) for _, ch in todo])):
        est = t28.speed(kept, c.mesh.cells, "euler", c.calm > 0)
        its = t28.iterations_expected(c, 4.0)
        rows.append({"case": name, "cells": c.mesh.cells, "verdict": v["convergence"]["verdict"], "estimated_ms_per_iteration": est["ms"], "ms_per_iteration": h["ms_per_iteration"], "estimated_iterations": its, "iterations": h["at"],
                     "estimated_s": its * est["ms"] / 1000, "seconds": h["seconds"]})
    return {**stamp(h), "rows": rows}


def engines() -> dict:
    """A solid motor and a liquid engine of the app and a nozzle of its own, through their modules, then the flow field; thrust against the engine's gas in one-dimensional flow with the contour's divergence.
    Conical nozzles, because a bell as short as this liquid engine's has no published divergence factor ("nozzles" has a bell that has one)."""
    import verify_T28 as V
    from rocketstudio.liquid import module as liquid
    from rocketstudio.solid import checks as solid_checks
    from rocketstudio.solid import module as solid
    motor = solid.solve(solid.SolidInputs.model_validate(copy.deepcopy(next(iter(solid_checks.demo_motors().values())))), {}, {"map_size": 256, "web_steps": 200}, None).values
    engine = liquid.solve(liquid.LiquidInputs.model_validate(liquid.default_inputs("pressure_fed")), {}, {}, None).values
    base = {"contour": {"type": "conical"}}
    todo = [("solid", nozzle_values(copy.deepcopy(base), {"solid": motor}), {"domain": "nozzle_plume"}), ("liquid", nozzle_values({"engine": {"source": "liquid"}, **copy.deepcopy(base)}, {"liquid": engine}), {"domain": "nozzle_plume"}),
            ("own", own_nozzle(exit_=0.04), {"domain": "nozzle"})]
    rows = []
    for (name, n, _), (v, h, c) in zip(todo, app_runs([(n, {"mesh": "draft", "max_iterations": 120000, **ch}) for _, n, ch in todo])):
        gm = n["geometry"]
        g, eps, at = v["gas"]["gamma"], (gm["exit_diameter_m"] / gm["throat_diameter_m"]) ** 2, math.pi / 4 * gm["throat_diameter_m"] ** 2
        m = V.mach_of_area(eps, g)
        lam = v["one_dimensional"]["divergence_factor"]
        want = at * (v["gas"]["p0_Pa"] * (lam * V.cf_momentum(m, g) + eps * V.pressure(m, g)) - eps * v["case"]["ambient_p_Pa"])
        rows.append({"engine": name, "status": "solved", "domain": v["case"]["domain"], "contour": gm["type"], "cells": c.mesh.cells, "verdict": v["convergence"]["verdict"], "iterations": h["at"], "thrust_N": v["exit"]["thrust_N"], "thrust_expected_N": want,
                     "mass_balance": v["balance"]["mass"], "force_balance": v["balance"]["force"], "divergence_factor": lam, "area_ratio": eps, "gamma": g})
    return {**stamp(h), "rows": rows}


PARTS = [("sod", sod), ("nozzle_q1d", nozzle_q1d), ("normal_shock", normal_shock), ("wedge", wedge), ("conical15", conical15), ("as_t4", as_t4), ("f32_f64", f32_f64), ("couette", couette), ("flat_plate", flat_plate), ("pipe", pipe), ("nozzles", nozzles),
         ("plumes", plumes), ("sudden_start", sudden_start), ("memory", memory), ("time_estimate", time_estimate), ("engines", engines)]


if __name__ == "__main__":
    for name in sys.argv[1:] or [n for n, _ in PARTS]:
        print(name, json.dumps(dict(PARTS)[name](), indent=1, default=str))
