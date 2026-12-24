"""run_T9: Solid Motor pages and nozzle designer measurements (T9). Called by tools/run_T9.ps1, one
stage at a time.

Stages
  env      versions of the engine venv (scikit-fmm, NumPy, NASA CEA)              -> results/T9/env.json
  engine   every engine measurement verify_T9 reads (N1 to X1)                    -> results/T9/engine.json,
           the V-NOZ cases in the golden harness (seeds a missing golden file)   -> results/T9/golden.json
  report   metrics (code hash) and a summary                                      -> results/T9/metrics.json, summary.md

The UI measurements come from tools/t9/e2e_T9.cjs (results/T9/ui/e2e.json), run by run_T9.ps1 in the
installed app. Every result file says where it was measured: "laptop" only when ROCKET_T9_SOURCE says
so (run_T9.ps1 sets it); anything else, e.g. a cloud dry run, is recorded under another name and never
counts in verify_T9.

Usage:  python tools/run_T9.py <stage>
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import math
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T9"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))

SOURCE = os.environ.get("ROCKET_T9_SOURCE", "cloud-dry-run")
CANCEL_N = 6
NACA_1135 = [("area", 1.5), ("area", 2.0), ("area", 3.0), ("area", 4.0), ("pressure", 2.0), ("pressure", 3.0)]
US76_ALTITUDES = (0.0, 5000.0, 11000.0, 20000.0)
SEP_MOTORS = (("BATES x3", None), ("Finocyl", None), ("Moon", None), ("Rod and tube", None), ("End burner", None),
              ("BATES x3", 20000.0), ("Finocyl", 25000.0))      # name, ambient pressure (None: as defined)


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def _app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def redact(obj, name: str | None = None):
    """Product name -> <APP_NAME> in result files (verify_T0 C4)."""
    name = name or _app_name()
    if isinstance(obj, str):
        return obj.replace(name, "<APP_NAME>")
    if isinstance(obj, dict):
        return {k: redact(v, name) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, name) for v in obj]
    return obj


def _clean(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(_clean(obj)), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def code_hash() -> str:
    """Hash of everything T9's measured numbers depend on (verify_T9 H1). POSIX path order, LF."""
    pats = ["engine/rocketstudio/nozzle/*.py", "engine/rocketstudio/solid/*.py", "engine/rocketstudio/io/*.py",
            "engine/rocketstudio/propellants/*.py", "engine/rocketstudio/core/*.py", "engine/rocketstudio/api/*.py",
            "engine/rocketstudio/thermo/*.py", "engine/rocketstudio/units/*.py", "engine/rocketstudio/cli/*.py", "engine/requirements.txt",
            "data/nozzle/*.json", "data/propellants/*.json", "data/propellants/tables/*.json", "data/credibility/*.json",
            "validation/cases/V-NOZ-*/case.yaml", "engine/tests/golden/V-NOZ-*.json", "engine/tests/unit/test_nozzle_*.py",
            "engine/tests/unit/test_solid_contours.py", "engine/tests/unit/test_api_t9_*.py", "app/ui/shell/js/*.js",
            "app/ui/shell/js/pages/*.js", "app/ui/shell/js/components/*.js", "app/ui/shell/css/*.css", "app/ui/shell/index.html",
            "tools/run_T9.py", "tools/t9/*.cjs", "tools/t9/*.py"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:300]


def _part(name: str, fn, out: dict, errors: dict) -> None:
    """Run one measurement; a failure is recorded and the others still run (PLAN 11.0 rule 3)."""
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        import traceback
        errors[name] = _err(exc)
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"error_{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print(f"   FAILED: {errors[name]}", flush=True)
    print(f"   {time.perf_counter() - t:.1f} s", flush=True)


def _version(dist: str) -> str | None:
    try:
        from importlib.metadata import version
        return version(dist)
    except Exception:  # noqa: BLE001
        return None


# ----------------------------------------------------------------------------- env

def stage_env() -> int:
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(),
           "versions": {d: _version(d) for d in ("scikit-fmm", "numpy", "scipy", "pydantic", "cea", "pytest", "PyYAML")},
           "skfmm_importable": importlib.util.find_spec("skfmm") is not None,
           "ezdxf_installed": importlib.util.find_spec("ezdxf") is not None,
           "dxf": "own writer (ADR-009, rocketstudio.io.dxf_min)"}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0 if env["skfmm_importable"] else 1


# ----------------------------------------------------------------------------- helpers

def _project(motor: dict, nozzle: dict | None = None):
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.nozzle import module as nmod
    p = new_project("t9-check")
    p.modules["solid"] = ModuleData(inputs=copy.deepcopy(motor))
    p.modules["nozzle"] = ModuleData(inputs=nozzle or nmod.default_inputs("solid"))
    return p


def _solve_nozzle(motor: dict, nozzle: dict | None = None):
    from rocketstudio.core import pipeline
    p = _project(motor, nozzle)
    outs = pipeline.solve(p, "nozzle")
    bad = [o for o in outs if o.status != "solved"]
    if bad:
        raise RuntimeError(f"pipeline: {[(o.module, o.status, o.error) for o in bad]}")
    return p


def _test_motor() -> dict:
    """BATES x3 with a case, bolt retention and an entered viscosity: every unverified item appears."""
    from rocketstudio.solid import checks
    m = copy.deepcopy(checks.demo_motors()["BATES x3"])
    m["propellant"] = checks.demo_propellant(viscosity=8.0e-5)
    m["case"] = {"inner_diameter_m": 0.0762, "wall_thickness_m": 0.003, "material": "6061-T6", "yield_strength_Pa": 2.75e8,
                 "ultimate_strength_Pa": 3.1e8, "retention": {"type": "bolts", "count": 8, "bolt_diameter_m": 0.006,
                                                                "bolt_minor_diameter_m": 0.0048, "bolt_shear_strength_Pa": 4.0e8,
                                                                "edge_distance_m": 0.012}}
    return m


# ----------------------------------------------------------------------------- engine parts

def part_rao() -> dict:
    import yaml

    from rocketstudio.nozzle import contour, golden
    case = yaml.safe_load((ROOT / "validation/cases/V-NOZ-02/case.yaml").read_text(encoding="utf-8"))
    rows = golden.rao_rows(case["rows"])
    cone = []
    for eps in (10, 25, 50):
        c = contour.build({"type": "conical", "throat_diameter_m": 2 * golden.RT, "exit_diameter_m": 2 * golden.RT * math.sqrt(eps),
                           "half_angle_rad": math.radians(15.0)})
        cone.append({"eps": eps, "length_over_rt": c.dims["reference_cone_length_m"] / golden.RT,
                     "note": "length of the 15 degree reference cone from the throat plane, as the table defines it"})
    return {"table": case["title"], "rows": rows, "cone": cone, "not_counted": case.get("not_counted")}


def part_conical() -> dict:
    from rocketstudio.nozzle import contour
    rt, eps = 0.01, 8.0
    base = {"type": "conical", "throat_diameter_m": 2 * rt, "exit_diameter_m": 2 * rt * math.sqrt(eps)}
    rows = []
    for deg in (10.0, 15.0, 20.0, 25.0):
        a = math.radians(deg)
        c = contour.build(dict(base, half_angle_rad=a))
        rd = c.dims["downstream_radius_m"]
        want = (rt * (math.sqrt(eps) - 1.0) + rd * (1.0 / math.cos(a) - 1.0)) / math.tan(a)
        j = c.joints()
        rows.append({"half_angle_deg": deg, "length_m": c.dims["length_m"], "formula_m": want, "length_rel": abs(c.dims["length_m"] - want) / want,
                     "joint_position_m": j["position_m"], "joint_slope_rad": j["slope_rad"], "lambda": c.divergence["factor"]})
    c15 = contour.build(dict(base, half_angle_rad=math.radians(15.0), inlet_diameter_m=0.05))
    bell = contour.build({"type": "bell", "throat_diameter_m": 2 * rt, "exit_diameter_m": 2 * rt * 5.0, "bell_fraction": 0.8, "points": 400})
    jb = bell.joints()
    return {"lambda_15deg": c15.divergence["factor"], "rows": rows, "bell_joints": {"joint_position_m": jb["position_m"], "joint_slope_rad": jb["slope_rad"]},
            "dimensions": {k: c15.dims[k] for k in ("throat_diameter_m", "exit_diameter_m", "length_m", "area_ratio", "upstream_radius_m",
                                                    "downstream_radius_m", "convergent_length_m", "total_length_m")}}


def part_quasi1d() -> dict:
    import numpy as np

    from rocketstudio.nozzle import contour, flow
    g = 1.4
    rows = [{"quantity": q, "mach": m, "ours": flow.area_ratio(m, g) if q == "area" else flow.pressure_ratio(m, g)} for q, m in NACA_1135]
    sub = sup = 0.0
    for gg in (1.15, 1.2, 1.3, 1.4):
        for m in (0.1, 0.3, 0.5, 0.8, 0.95):
            sub = max(sub, abs(flow.mach_from_area(flow.area_ratio(m, gg), gg, supersonic=False) - m) / m)
        for m in (1.05, 1.5, 2.0, 3.0, 4.0, 6.0):
            sup = max(sup, abs(flow.mach_from_area(flow.area_ratio(m, gg), gg, supersonic=True) - m) / m)
    c = contour.build({"type": "bell", "throat_diameter_m": 0.014, "exit_diameter_m": 0.014 * math.sqrt(10.0), "bell_fraction": 0.8,
                       "inlet_diameter_m": 0.05})
    p = flow.axis_profile(c, 1.2)
    x, mm = np.array(p["x_m"]), np.array(p["mach"])
    i = int(np.argmin(np.abs(x)))
    return {"gamma": g, "rows": rows, "inverse": {"subsonic": sub, "supersonic": sup},
            "profile": {"throat_mach": float(mm[i]), "throat_mach_is_one": bool(x[i] == 0.0 and abs(mm[i] - 1.0) <= 1e-9
                                                                                 and np.all(np.diff(mm) > 0)), "points": len(x)}}


def part_separation() -> dict:
    from rocketstudio.nozzle import separation
    from rocketstudio.solid import ballistics, checks
    motors = []
    for name, pa in SEP_MOTORS:
        m = copy.deepcopy(checks.demo_motors()[name])
        if pa is not None:
            m["ambient_p_Pa"] = pa
        p = _solve_nozzle(m)
        sep = p.results["solid"].values["nominal"]["separation"]
        sc = p.results["nozzle"].values["screening"]
        motors.append({"name": name + ("" if pa is None else f" at {pa:g} Pa"), "ambient_p_Pa": m.get("ambient_p_Pa", 101325.0),
                       "motor_flag": bool(sep["flag"]), "nozzle_flag": bool(sc["motor"]["flag"]), "pe_over_pa_min": sep.get("pe_over_pa_min")})
    labels = None
    if motors:
        labels = {k: {"badge": v["badge"], "label": v["label"]} for k, v in sc["labels"].items()}
    return {"same_function": ballistics.separation.summerfield_separates is separation.summerfield_separates
            and ballistics.SEPARATION_RATIO == separation.SUMMERFIELD_RATIO,
            "function": f"{separation.summerfield_separates.__module__}.{separation.summerfield_separates.__name__}",
            "motors": motors, "schmucker": [{"mach": m, "ours": separation.schmucker_ratio(m)} for m in (1.5, 2.0, 3.0, 4.0)],
            "labels": labels}


def part_altitude() -> dict:
    from rocketstudio.nozzle import flow
    from rocketstudio.solid import checks
    p = _solve_nozzle(checks.demo_motors()["BATES x3"])
    v = p.results["nozzle"].values
    op = v["operating"]
    c = flow.altitude_curve(thrust_vac=op["thrust_vac_N"], exit_area=op["exit_area_m2"], mdot=op["mdot_kg_s"], altitudes=list(US76_ALTITUDES))
    rows = [{"altitude_m": h, "pa_Pa": pa, "thrust_N": f, "isp_s": isp} for h, pa, f, isp in zip(US76_ALTITUDES, c["pa_Pa"], c["thrust_N"], c["isp_s"])]
    ident = max(abs(r["isp_s"] - r["thrust_N"] / (op["mdot_kg_s"] * flow.G0)) / r["isp_s"] for r in rows)
    return {"rows": rows, "thrust_vac_N": op["thrust_vac_N"], "exit_area_m2": op["exit_area_m2"], "mdot_kg_s": op["mdot_kg_s"],
            "isp_identity_rel": ident, "screening_altitudes_m": [r["altitude_m"] for r in v["screening"]["rows"]],
            "chosen_altitudes_m": list(p.modules["nozzle"].inputs["altitudes_m"]), "curve_points": len(v["altitude"]["altitude_m"])}


def part_dxf() -> dict:
    from rocketstudio.io import dxf_min
    from rocketstudio.nozzle import export as nexport
    from rocketstudio.nozzle import module as nmod
    from rocketstudio.solid import checks, export, view
    nozzle = []
    for kind in ("conical", "bell"):
        nz = nmod.default_inputs("solid")
        nz["contour"].update(type=kind, points=400)
        p = _solve_nozzle(checks.demo_motors()["BATES x3"], nz)
        v = p.results["nozzle"].values
        text = nexport.to_dxf(v)
        r = nexport.reread_deviation(text, v)
        pv = nexport.preview(v)
        nozzle.append({"type": kind, "points": r["points"], "points_reread": r["points_reread"], "max_deviation_m": r["max_deviation_m"],
                       "units": r["units"], "preview_hash": pv["hash"], "file_hash": nexport.entities_hash(nexport.entities(v)),
                       "entities": len(pv["entities"]), "bytes": len(text)})
    m = checks.demo_motors()["Finocyl"]
    out = checks.solve(m)
    dx = export.to_dxf(out.values, m)
    dev = {}
    for name, ents in (("section", export.section_entities(m)), ("port", export.port_entities(m))):
        doc = dxf_min.read(dx[name])
        lines = [e for e in ents if e[0] != "circle"]
        worst = 0.0
        for e, got in zip(lines, doc["polylines"]):
            want = [[e[1], e[2]], [e[3], e[4]]] if e[0] == "line" else e[1]
            if len(want) != len(got["points"]):
                worst = math.inf
                continue
            worst = max(worst, max(math.dist(a, b) for a, b in zip(want, got["points"])))
        for e, c in zip([e for e in ents if e[0] == "circle"], doc["circles"]):
            worst = max(worst, abs(c["radius"] - e[3]), math.dist(c["centre"], [e[1], e[2]]))
        if len(doc["polylines"]) != len(lines) or len(doc["circles"]) != len([e for e in ents if e[0] == "circle"]):
            worst = math.inf
        dev[name] = worst
    d = view.drawings(m, out.values, "T9 check", "solved", 1)
    return {"nozzle": nozzle, "motor": {"section_max_deviation_m": dev["section"], "port_max_deviation_m": dev["port"],
                                        "title_block": d["drawings"][0]["title_block"], "drawings": [x["id"] for x in d["drawings"]]}}


def part_contours() -> dict:
    import numpy as np

    from rocketstudio.solid import burnback, checks, fmm, view
    motors, worst_circle = [], 0.0
    for name in ("BATES x3", "Finocyl", "Moon", "Star", "Rod and tube", "End burner"):
        v = checks.solve(checks.demo_motors()[name]).values
        c = v["geometry"].get("contours") or {}
        segs = v["geometry"]["segments"]
        with_port = sum(1 for s in segs if s["shape"] != "end_burner")
        with_c = sum(1 for s in segs if s.get("contour_set") is not None)
        before = fmm.CALLS
        b = view.burnback(v)
        motors.append({"name": name, "stored_in_result": bool(c.get("sets")) or with_port == 0, "levels": c.get("levels"),
                       "segments_with_port": with_port, "segments_with_contours": with_c, "sets": len(c.get("sets") or []),
                       "methods": sorted({s["method"] for s in c.get("sets") or []}), "view_fmm_calls": fmm.CALLS - before + b["fmm_calls"]})
        if name == "BATES x3":
            s = c["sets"][0]
            r0 = 0.5 * checks.demo_motors()[name]["segments"][0]["core_diameter_m"]
            for w, front in zip(s["web_m"], s["fronts"]):
                for it in front:
                    worst_circle = max(worst_circle, abs(it["c"][2] - (r0 + w)), abs(it["c"][0]), abs(it["c"][1]))
    # fronts taken from the map (shipped backend) against the analytic BATES front
    seg = dict(checks.SHAPE_EXAMPLES["bates"])
    cs = burnback.cross_section(burnback.grains.validate(seg), force_map=True, contour_levels=16)
    h = seg["outer_diameter_m"] / (burnback.MAP_DEFAULT - 1)
    r0 = 0.5 * seg["core_diameter_m"]
    cells = 0.0
    for w, lines in zip(cs.contour_webs, cs.contours):
        if w >= cs.web - h:
            continue
        pts = np.array([p for ln in lines for p in ln])
        cells = max(cells, float(np.max(np.abs(np.hypot(pts[:, 0], pts[:, 1]) - (r0 + w)))) / h)
    return {"motors": [m for m in motors if m["segments_with_port"] > 0], "end_burner": [m for m in motors if m["segments_with_port"] == 0],
            "bates_circle_error_m": worst_circle, "map_front_error_cells": cells, "map_size": burnback.MAP_DEFAULT,
            "map_backend": "scikit-fmm" if fmm.backend_label("auto").lower().startswith("scikit") else fmm.backend_label("auto"),
            "map_backend_label": fmm.backend_label("auto"), "fmm_calls_in_view": sum(m["view_fmm_calls"] for m in motors)}


# ----------------------------------------------------------------------------- through the sidecar

class _Sidecar:
    """The real sidecar with the real engine workers (NASA CEA on the laptop), on a free port."""

    def __enter__(self):
        from rocketstudio.api import server
        from t6_helpers import start
        self.tmp = Path(tempfile.mkdtemp(prefix="t9_"))
        self.user = self.tmp / "user"
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(self.user)
        (self.tmp / "logs").mkdir(parents=True, exist_ok=True)
        if os.environ.get("ROCKET_T9_ENGINES") == "tables":          # cloud dry run without NASA CEA (never counts)
            from t7_helpers import table_engines
            self.em = table_engines(self.tmp, self.user)
        else:
            self.em = server.build_engines(self.tmp / "logs", ("thermo",))
            self.em.start_all()
            if not self.em.wait_all_ready(180.0):
                raise RuntimeError(f"engine workers did not start: {self.em.status()}")
        self.httpd, self.sc, _ = start(self.tmp, engines=self.em)
        self.port = self.httpd.server_port
        return self

    def __exit__(self, *exc):
        from t6_helpers import stop
        try:
            stop(self.httpd)
        finally:
            self.em.stop_all()

    def req(self, method, path, body=None):
        from t6_helpers import req
        return req(self.port, method, path, body)

    def ok(self, method, path, body=None):
        st, b = self.req(method, path, body)
        if st >= 300:
            raise RuntimeError(f"{method} {path}: {st} {b}")
        return b

    def job(self, kind, timeout=600.0):
        from t7_helpers import wait_job
        jid = self.ok("POST", "/v1/jobs", {"kind": kind, "params": {}})["job_id"]
        return wait_job(self.port, jid, timeout=timeout)

    def runs(self) -> int:
        from rocketstudio.core.store import RunStore
        f = self.user / "runs.sqlite"
        if not f.is_file():
            return 0
        s = RunStore(f)
        try:
            return len(s.list(limit=100000))
        finally:
            s.close()


def _sizing_inputs() -> dict:
    from rocketstudio.solid import checks
    return {"mode": "sizing", "propellant": checks.demo_propellant(),
            "sizing": {"total_impulse_Ns": 2000.0, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.07}}


def part_sidecar() -> dict:
    """J1 job kinds, G1 shared geometry and stale graph, E1 labels, X1 exports: all through the sidecar."""
    from t6_helpers import WSClient

    from rocketstudio.nozzle import export as nexport
    from rocketstudio.nozzle import module as nmod
    from rocketstudio.solid import checks, export
    out: dict = {}
    with _Sidecar() as s:
        out["engine_state"] = s.em.status()
        # ---------------------------------------------------------------- J1
        jobs = {"through": "sidecar job system"}
        for kind, inputs in (("solid.simulate", checks.demo_motors()["Finocyl"]), ("solid.size", _sizing_inputs())):
            s.ok("POST", "/v1/project/new", {"name": "t9-jobs"})
            s.ok("POST", "/v1/project/inputs", {"module": "solid", "inputs": inputs})
            runs0 = s.runs()
            ms = []
            ended = None
            for k in range(CANCEL_N):
                s.em.engines["thermo"].wait_ready(120.0)
                ws = WSClient(s.port)
                ws.recv()
                jid = s.ok("POST", "/v1/jobs", {"kind": kind, "params": {}})["job_id"]
                got = ws.events(jid, until=("progress", "done", "failed", "cancelled"), timeout=120.0)
                if got[-1]["type"] != "progress":
                    ws.close()
                    raise RuntimeError(f"{kind}: ended before it could be cancelled: {got[-1]}")
                time.sleep(0.04 * (k % 3))
                t0 = time.perf_counter()
                s.ok("DELETE", f"/v1/jobs/{jid}")
                got = ws.events(jid, timeout=30.0)
                ms.append(1000.0 * (time.perf_counter() - t0))
                ws.close()
                ended = got[-1]["type"]
            st = s.ok("GET", "/v1/project/status")["modules"]["solid"]["status"]
            res = s.ok("GET", "/v1/project/module/solid")["result"]
            runs1 = s.runs()
            s.em.engines["thermo"].wait_ready(120.0)
            ws = WSClient(s.port)
            ws.recv()
            jid = s.ok("POST", "/v1/jobs", {"kind": kind, "params": {}})["job_id"]
            evs = ws.events(jid, timeout=900.0)
            ws.close()
            done = s.ok("GET", f"/v1/jobs/{jid}")
            st2 = s.ok("GET", "/v1/project/status")["modules"]["solid"]["status"]
            jobs[kind] = {"cancel_ms": ms, "ended": ended, "status_after_cancels": st, "result_stored": res is not None,
                          "runs_added": runs1 - runs0,
                          "finished": {"state": done["state"], "result_stored": st2 == "solved", "progress_events": sum(1 for e in evs if e["type"] == "progress"),
                                       "where": (done.get("result") or {}).get("where"), "runs_added": s.runs() - runs1}}
        out["jobs"] = jobs
        # ---------------------------------------------------------------- E1, X1 with the test motor
        motor = _test_motor()
        s.ok("POST", "/v1/project/new", {"name": "t9-views"})
        s.ok("POST", "/v1/project/inputs", {"module": "solid", "inputs": motor})
        s.ok("POST", "/v1/project/inputs", {"module": "nozzle", "inputs": nmod.default_inputs("solid")})
        j = s.ok("POST", "/v1/project/solve", {"module": "nozzle"})
        from t7_helpers import wait_job
        jj = wait_job(s.port, j["job_id"], timeout=600.0)
        if jj["state"] != "done":
            raise RuntimeError(f"solve failed: {jj}")
        rv, bb, nv = s.ok("GET", "/v1/solid/review"), s.ok("GET", "/v1/solid/burnback"), s.ok("GET", "/v1/nozzle/view")
        out["view"] = {"review": {"badge": rv["badge"], "thermo_source": rv["thermo_source"], "source_kind": rv.get("source_kind")},
                       "burnback": {"badge": bb["badge"], "thermo_source": bb["thermo_source"], "fmm_calls": bb["fmm_calls"]},
                       "nozzle": {"badge": nv["badge"], "thermo_source": nv["thermo_source"]},
                       "unverified": [{k: u[k] for k in ("item", "verified", "shown_as_verified", "note", "title")} for u in rv["unverified"]]}
        mod = s.ok("GET", "/v1/project/module/solid")
        values = mod["result"]["values"]
        nval = s.ok("GET", "/v1/project/module/nozzle")["result"]["values"]
        want = {"eng": export.to_eng(values), "rse": export.to_rse(values), "csv": export.to_csv(values)}
        dx = export.to_dxf(values, mod["inputs"])
        want.update(dxf_section=dx["section"], dxf_port=dx["port"])
        ex = {}
        for kind, text in want.items():
            r = s.ok("POST", "/v1/solid/export", {"kind": kind})
            ex[kind] = Path(r["path"]).read_text(encoding="utf-8") == text
        for kind, text in (("dxf", nexport.to_dxf(nval)), ("csv", nexport.to_csv(nval))):
            r = s.ok("POST", "/v1/nozzle/export", {"kind": kind})
            ex[f"nozzle_{kind}"] = Path(r["path"]).read_text(encoding="utf-8") == text
        out["exports"] = ex
        # ---------------------------------------------------------------- G1
        def states():
            m = s.ok("GET", "/v1/project/status")["modules"]
            li = s.ok("GET", "/v1/propellants/loss-inputs")
            return {"solid": m["solid"]["status"], "nozzle": m["nozzle"]["status"], "loss_inputs_stale": bool(li.get("stale")),
                    "loss_inputs_throat_m": li.get("throat_diameter_m")}
        g = {"before": states()}
        doc = s.sc.session.document()
        doc = json.loads(doc) if isinstance(doc, str) else doc
        mods = doc.get("modules", doc) if isinstance(doc, dict) else doc
        inputs_only = {k: (v or {}).get("inputs") for k, v in mods.items()} if isinstance(mods, dict) else mods
        g["one_input"] = json.dumps(inputs_only).count('"throat_diameter_m"') == 1
        t0 = mod["inputs"]["nozzle"]["throat_diameter_m"]
        s.ok("POST", "/v1/project/inputs", {"module": "solid", "set": {"nozzle.throat_diameter_m": t0 + 0.0005}})
        g["after_throat_on_solid"] = states()
        s.ok("POST", "/v1/project/undo")
        g["after_undo"] = states()
        s.ok("POST", "/v1/nozzle/geometry", {"throat_diameter_m": t0 - 0.0005})
        g["after_throat_on_nozzle_page"] = dict(states(), motor_throat_m=s.ok("GET", "/v1/project/module/solid")["inputs"]["nozzle"]["throat_diameter_m"])
        s.ok("POST", "/v1/project/undo")
        g["after_second_undo"] = states()
        out["stale"] = g
    return out


def part_golden() -> dict:
    from rocketstudio.core import golden
    rep = golden.run(only=["V-NOZ-01", "V-NOZ-02", "V-NOZ-03"], seed_missing=True, log=lambda s: print("   " + s, flush=True))
    return {"source": SOURCE, "pass": rep["pass"],
            "cases": [{"id": c["id"], "reference": (c.get("reference") or {}).get("status"), "golden": (c.get("golden") or {}).get("status"),
                       "summary": (c.get("reference") or {}).get("summary"), "seconds": c.get("seconds")} for c in rep["cases"]]}


def stage_engine() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    from rocketstudio.solid import fmm
    t0 = time.perf_counter()
    out: dict = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(),
                 "fmm_backend": fmm.backend_label("auto"), "code_hash": code_hash()}
    errors: dict = {}
    for name, fn in (("rao", part_rao), ("conical", part_conical), ("quasi1d", part_quasi1d), ("separation", part_separation),
                     ("altitude", part_altitude), ("dxf", part_dxf), ("contours", part_contours)):
        _part(name, fn, out, errors)
    side: dict = {}
    _part("sidecar", part_sidecar, side, errors)
    out.update(side.get("sidecar") or {})
    gold: dict = {}
    _part("golden", part_golden, gold, errors)
    out["errors"] = errors
    out["seconds"] = time.perf_counter() - t0
    jdump(out, OUT / "engine.json")
    if "golden" in gold:
        jdump(gold["golden"], OUT / "golden.json")
    print(f"engine: {len(errors)} parts failed ({', '.join(errors) or 'none'}); {out['seconds']:.0f} s")
    return 1 if errors else 0


# ----------------------------------------------------------------------------- report

def _f(x, nd=2):
    return "—" if not isinstance(x, (int, float)) or not math.isfinite(x) else f"{x:.{nd}f}"


def stage_report() -> int:
    eng, gold, ui = jload(OUT / "engine.json") or {}, jload(OUT / "golden.json") or {}, jload(OUT / "ui" / "e2e.json") or {}
    h = code_hash()
    m = {"task": "T9", "source": SOURCE, "code_hash": h, "engine_code_hash": eng.get("code_hash"), "engine_current": eng.get("code_hash") == h,
         "engine_errors": eng.get("errors"), "golden_pass": gold.get("pass"), "ui_source": ui.get("source"), "ui_date": ui.get("date"),
         "date": time.strftime("%Y-%m-%dT%H:%M:%S")}
    jdump(m, OUT / "metrics.json")
    lines = [f"# T9 results ({SOURCE}, {m['date']})", "", f"code hash {h[:12]}; engine.json current: {m['engine_current']}", ""]
    if eng.get("rao"):
        lines.append("## Rao bell vs Sutton and Biblarz Table 3-4")
        lines += [f"- {r['fraction']:.0%} eps {r['eps']}: L/rt {_f(r['length_over_rt'])}, theta_n {_f(r['theta_n_deg'])}, theta_e {_f(r['theta_e_deg'])}"
                  for r in eng["rao"]["rows"]]
    if eng.get("jobs"):
        lines.append("## Cancel through the sidecar")
        lines += [f"- {k}: worst {_f(max(v['cancel_ms'] or [math.nan]), 0)} ms of {len(v['cancel_ms'])}" for k, v in eng["jobs"].items() if isinstance(v, dict)]
    p = ui.get("perf") or {}
    if p.get("burnback"):
        lines.append("## UI")
        lines.append(f"- burnback: {', '.join(_f(r.get('fps'), 0) for r in p['burnback'].get('runs') or [])} fps on {p['burnback'].get('gpu_renderer')}")
        lines.append(f"- page switch during a job: worst {_f(max(p.get('page_switch_during_job_ms') or [math.nan]), 0)} ms; "
                     f"preview worst {_f(max(p.get('preview_ms') or [math.nan]), 1)} ms")
    if eng.get("errors"):
        lines += ["## Failed parts"] + [f"- {k}: {v}" for k, v in eng["errors"].items()]
    (OUT / "summary.md").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
    print("\n".join(lines))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "report": stage_report}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STAGES:
        print(__doc__)
        sys.exit(2)
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    sys.exit(STAGES[sys.argv[1]]())
