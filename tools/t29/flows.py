"""What verify_T29 reads in results/T29/flow.json: flows in ports and round bodies worked out by the app's own solver.js and kernels.wgsl on a graphics card (tools/t28/gpu.mjs: Dawn, the WebGPU of
Chromium), judged by the engine as the page's runs are. The flows with an exact or a published answer are those of rocketstudio.cfd_host.known_flows; every other one goes through cfd_host.module.build and
finish, the way of a run on the page.

One function per part, each on its own: `tools/run_T29.py flow [part ...]`."""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "engine", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def t28(name: str):
    """A module of tools/t28 under a name of its own: both folders have a flows.py and a parts.py."""
    key = f"t28_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, ROOT / "tools" / "t28" / f"{name}.py")
        sys.modules[key] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[key])
    return sys.modules[key]


_f = t28("flows")
gpu, stamp, prim, data = _f.gpu, _f.stamp, _f.prim, _f.data
CAP = 100_000                                                # iterations; every flow here ends by itself long before


# ----------------------------------------------------------------------------- through the app's module

@lru_cache(maxsize=None)
def motor(name: str) -> tuple[dict, dict]:
    """(inputs, result) of a demo motor of the solid module."""
    from rocketstudio.solid import checks
    m = copy.deepcopy(checks.demo_motors()[name])
    return m, checks.solve(m).values


@lru_cache(maxsize=None)
def rocket(name: str) -> dict:
    """The solved design of an example."""
    from rocketstudio.core import pipeline
    from rocketstudio.io import project_file
    p = project_file.load(ROOT / "examples" / f"{name}.rocketstudio")
    pipeline.solve(p, "design", use_cache=False)
    if p.results["design"].status != "solved":
        raise RuntimeError(f"{name}: {p.results['design'].error}")
    return p.results["design"].values


def upstream(source: str, name: str) -> dict:
    if source == "design":
        return {"design": rocket(name)}
    i, v = motor(name)
    return {"_inputs": {"solid": i}, "solid": v}


def app_runs(todo: list[tuple[str, str, dict]]) -> list[tuple[dict, dict, object]]:
    """[(source, name, inputs)] -> [(result values, what the run says, the case)], as the page works them out; a body at one Mach number each."""
    from rocketstudio.cfd_host import module as cm
    ready = []
    for source, name, changes in todo:
        i = cm.CfdInputs.model_validate({**cm.default_inputs(), "geometry_source": source, "mesh": "draft", "max_iterations": CAP, **changes})
        src = cm.given(i, upstream(source, name))
        ready.append((i, src, *cm.build(i, src)))
    out = []
    for (i, src, c, k), (h, U) in zip(ready, gpu([(c, {"cap": i.max_iterations, "orders": i.orders}) for i, _, c, _ in ready])):
        done = {"U": U, "history": [[r[0], r[1], r[2], r[3], r[4], r[5], r[7]] for r in h["history"]], "stopped": False,
                "solver": {"id": "webgpu", "name": "graphics card, 32-bit", "adapter": h["adapter"], "seconds": h["seconds"], "ms_per_iteration": h["ms_per_iteration"], "bytes": h["bytes"]}}
        if i.geometry_source == "design":
            done = {"points": [{"mach": k["machs"][0], **done}]}
        out.append((cm.finish_port if i.geometry_source == "solid" else cm.finish_body, i, src, c, k, done, h))
    return [(f(i, src, c, k, done).values, h, c) for f, i, src, c, k, done, h in out]


# ----------------------------------------------------------------------------- flows with an exact or a published answer (S1, S2, S4 to S6)

def prandtl_meyer() -> dict:
    import verify_T29 as V
    from rocketstudio.cfd_host import known_flows as K
    ds = [{**data("V-CFD-06"), "mach": m, "angle_deg": a} for m, a in V.PM_CASES]
    cs = [K.corner(d) for d in ds]
    got = gpu([(c, {"cap": CAP}) for c in cs])
    return {**stamp(got[0][0]), "rows": [{**K.measure_corner(d, c, prim(c, U)), "verdict": h["verdict"], "iterations": h["at"]} for d, c, (h, U) in zip(ds, cs, got)]}


def cones() -> dict:
    import verify_T29 as V
    from rocketstudio.cfd_host import known_flows as K
    ds = [{**data("V-CFD-07"), "mach": m, "half_angle_deg": a} for m, a in V.CONES]
    cs = [K.cone(d)[0] for d in ds]
    got = gpu([(c, {"cap": CAP}) for c in cs])
    return {**stamp(got[0][0]), "rows": [{**K.measure_cone(d, c, prim(c, U)), "cells": c.mesh.cells, "verdict": h["verdict"], "iterations": h["at"]} for d, c, (h, U) in zip(ds, cs, got)]}


def culick() -> dict:
    """The gas enters at half a hundredth of the speed of sound: in 32 bits the residual of so slow a flow stops 2.6 powers of ten down, short of the page's three, long after the flow has settled. So the run has a
    length of its own, and its verdict stands in the results."""
    from rocketstudio.cfd_host import known_flows as K
    d = data("V-CFD-08")
    c = K.culick(d)
    (h, U), = gpu([(c, {"cap": 20_000})])
    return {**stamp(h), **K.measure_culick(d, c, prim(c, U)), "injection_mach": d["injection_mach"], "verdict": h["verdict"], "iterations": h["at"]}


def ogives() -> dict:
    """The five noses of verify_T29 S5. cd_exact_method: the same nose by a method of its own that fits the shock and marches along the nose (tools/t29/ogive_exact.py), for the report on this check."""
    import ogive_exact
    import verify_T29 as V
    from rocketstudio.cfd_host import known_flows as K
    ds = [{**data("V-CFD-09"), "calibres": n, "mach": m} for n, m in V.OGIVES]
    cs = [K.ogive(d) for d in ds]
    got = gpu([(c, {"cap": CAP}) for c, _ in cs])
    return {**stamp(got[0][0]), "rows": [{**K.measure_ogive(d, c, prim(c, U), o), "cd_exact_method": ogive_exact.drag(d["calibres"], d["mach"]), "cells": c.mesh.cells, "verdict": h["verdict"], "iterations": h["at"]}
                                          for d, (c, o), (h, U) in zip(ds, cs, got)]}


def subsonic() -> dict:
    from rocketstudio.cfd_host import known_flows as K
    d = {**data("V-CFD-09"), "calibres": 3.0, "mach": 0.6}
    c, o = K.ogive(d)
    (h, U), = gpu([(c, {"cap": CAP})])
    return {**stamp(h), **K.measure_ogive(d, c, prim(c, U), o), "cells": c.mesh.cells, "verdict": h["verdict"], "iterations": h["at"]}


# ----------------------------------------------------------------------------- the app's motors (S3, S8) and rockets (B1)

MOTOR_NAMES = {"bates": "BATES x3", "tubular": "Tubular", "star": "Star"}


def ports() -> dict:
    """Three motors at three instants on the draft mesh."""
    import verify_T29 as V
    todo = [(m, at) for m in V.MOTORS for at in V.INSTANTS]
    rows = []
    for (m, at), (v, h, c) in zip(todo, app_runs([("solid", MOTOR_NAMES[m], {"instant": at}) for m, at in todo])):
        p = v["port"]
        rows.append({"motor": m, "instant": at, "t_s": p["t_s"], "status": "solved", "verdict": v["convergence"]["verdict"], "iterations": h["at"], "cells": c.mesh.cells, "mass_balance": v["balance"]["mass"], "force_balance": v["balance"]["force"],
                     "mass_flow_kg_s": p["mdot_kg_s"], "motor_mass_flow_kg_s": p["motor_mdot_kg_s"], "gamma": v["gas"]["gamma"], "throat_curvature": p["throat_curvature"], "nozzle_total_pressure_Pa": p["nozzle_total_pressure_Pa"],
                     "motor_pressure_Pa": p["motor_pressure_Pa"], "head_pressure_Pa": p["head_pressure_Pa"], "core": [{k: q[k] for k in ("segment", "mach", "mach_1d", "mach_sol15")} for q in p["core"]]})
    return {**stamp(h), "rows": rows}


ROCKETS, ROCKET_MACHS = ("l1-generic-h", "l3-generic-m", "knsb-dual-deploy", "rocketpy-valetudo"), (0.6, 1.3, 2.0)


def rockets() -> dict:
    rows = []
    todo = [(r, m) for r in ROCKETS for m in ROCKET_MACHS]
    for (r, m), (v, h, c) in zip(todo, app_runs([("design", r, {"machs": [m]}) for r, m in todo])):
        w = v["sweep"][0]
        rows.append({"rocket": r, "mach": m, "status": "solved", "verdict": w["verdict"], "iterations": h["at"], "cells": c.mesh.cells, "mass_balance": w["balance"], "cd": w["cd"], "cd_build_up": w["build_up_body_pressure"], "cd_steps": w["cd_steps"]})
    return {**stamp(h), "rows": rows}


# ----------------------------------------------------------------------------- 32 and 64 bits (S7), a sweep (W1)

def f32_f64() -> dict:
    from rocketstudio.cfd_host import flow as F
    from rocketstudio.cfd_host import known_flows as K
    from rocketstudio.cfd_host import port as P
    p = P.motor_at(*motor("BATES x3"), "peak")
    nose = {**data("V-CFD-09"), "calibres": 3.0, "cells": 3000}
    todo = [("port", P.on_mesh(P.port_mesh(p, 3000), p)), ("body_supersonic", K.ogive({**nose, "mach": 2.0})[0]), ("body_subsonic", K.ogive({**nose, "mach": 0.6})[0])]
    rows = []
    for (name, c), (h, U) in zip(todo, gpu([(c, {"iterations": 200}) for _, c in todo])):
        s = F.Solver(c)
        for _ in range(200):
            s.step()
        there = ~c.mesh.blank
        a, b = prim(c, U)[there], F.primitive(s.U, c.gamma)[there]
        rows.append({"case": name, "iterations": h["at"], "largest": float(np.abs(a[:, [0, 3]] / b[:, [0, 3]] - 1).max())})
    return {**stamp(h), "rows": rows}


SWEEP = (0.5, 0.8, 1.2, 1.6, 2.2)


def sweep() -> dict:
    """An ogive nose on a cylinder at five Mach numbers: each from the flow before it, as the page's sweep runs, and each from the start of its own."""
    from rocketstudio.cfd_host import body as B
    from rocketstudio.cfd_host import sweep as W
    o, gas = B.simple("ogive", 3.0, 6.0), B.air(0.0)
    first = W.cases(o, gas, SWEEP, 6000)
    alone = [B.on_mesh(first.mesh, gas, m) for m in SWEEP]
    single = gpu([(c, {"cap": CAP}) for c in alone])

    def cd(c, U) -> float:
        f = B.BodyFlow(c, prim(c, U), gas)
        f.shape = o
        return f.drag()["cd"]
    rows, c, U = [], first, None
    for k, m in enumerate(SWEEP):
        if k:
            c = W.next_case(c, U, gas, m)
        (h, U), = gpu([(c, {"cap": CAP})])
        rows.append({"mach": m, "cd_sweep": cd(c, U), "verdict": h["verdict"], "iterations": h["at"], "cd_alone": cd(alone[k], single[k][1]), "verdict_alone": single[k][0]["verdict"], "iterations_alone": single[k][0]["at"]})
    return {**stamp(h), "cells": first.mesh.cells, "rows": rows}


# ----------------------------------------------------------------------------- memory and time (R1, R2)

def memory() -> dict:
    from rocketstudio.api import t28 as api
    from rocketstudio.cfd_host import body as B
    from rocketstudio.cfd_host import port as P
    p, o = P.motor_at(*motor("BATES x3"), "peak"), B.simple("ogive", 3.0, 6.0)
    todo = [("port, coarse", P.on_mesh(P.port_mesh(p, 25000), p)), ("port, fine", P.on_mesh(P.port_mesh(p, 200000), p)), ("body, draft", B.on_mesh(B.body_mesh(o, 6000, [2.0]), B.air(0), 2.0)),
            ("body, medium", B.on_mesh(B.body_mesh(o, 100000, [0.8]), B.air(0), 0.8))]
    got = gpu([(c, {"iterations": 10}) for _, c in todo])
    return {**stamp(got[0][0]), "rows": [{"case": name, "estimated_bytes": api.size_of(c), "allocated_bytes": h["bytes"]} for (name, c), (h, _) in zip(todo, got)]}


def time_estimate() -> dict:
    """What the page would have said before the run, and what the run then took. As the page does it: a flow of another kind or size than the card has worked on is measured for a moment first."""
    from rocketstudio.api import t28 as api
    from rocketstudio.cfd_host import module as cm
    todo = [("port of a BATES motor, draft", "solid", "BATES x3", {"instant": "peak"}), ("port of a tubular grain, draft", "solid", "Tubular", {"instant": "start"}), ("rocket at Mach 1.5, draft", "design", "l1-generic-h", {"machs": [1.5]}),
            ("rocket at Mach 0.7, 12,000 cells", "design", "l1-generic-h", {"machs": [0.7], "mesh": "custom", "cells": 12000})]
    kept, rows = [], []
    for _, source, name, ch in todo:
        i = cm.CfdInputs.model_validate({**cm.default_inputs(), "geometry_source": source, "mesh": "draft", **ch})
        c0, _ = cm.build(i, cm.given(i, upstream(source, name)))
        got = api.speed(kept, c0.mesh.cells, "euler", api.kind_of(c0))
        if not got or not got["near"]:
            (short, _), = gpu([(c0, {"timing": True})])
            kept.insert(0, {"cells": c0.mesh.cells, "model": "euler", "plume": api.kind_of(c0), "ms": short["ms_per_iteration"]})
    for (name, source, _, _), (v, h, c) in zip(todo, app_runs([(s, n, ch) for _, s, n, ch in todo])):
        est, its = api.speed(kept, c.mesh.cells, "euler", api.kind_of(c)), api.iterations_expected(c, 4.0)
        rows.append({"case": name, "source": source, "cells": c.mesh.cells, "verdict": v["convergence"]["verdict"], "estimated_ms_per_iteration": est["ms"], "ms_per_iteration": h["ms_per_iteration"], "estimated_iterations": its, "iterations": h["at"],
                     "estimated_s": its * est["ms"] / 1000, "seconds": h["seconds"]})
    return {**stamp(h), "rows": rows}


PARTS = [("ports", ports), ("rockets", rockets), ("prandtl_meyer", prandtl_meyer), ("cones", cones), ("culick", culick), ("ogives", ogives), ("subsonic", subsonic), ("f32_f64", f32_f64), ("sweep", sweep), ("memory", memory), ("time_estimate", time_estimate)]


if __name__ == "__main__":
    for name in sys.argv[1:] or [n for n, _ in PARTS]:
        print(name, json.dumps(dict(PARTS)[name](), indent=1, default=str))
