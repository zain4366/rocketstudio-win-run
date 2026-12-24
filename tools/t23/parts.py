"""The engine part of tools/run_T23.py: one function per key of results/T23/engine.json, in the shape verify_T23 reads (ADR-023).

Nothing here decides pass or fail. Files that may not be in the repository (logs under the GPL or without a licence, the OGC KML schema)
are read from the development folder that tools/t23/fetch_dev.py fills; OpenRocket's example is read from its installed jar in memory."""

from __future__ import annotations

import copy
import io
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "T23"
UNIT = ROOT / "engine" / "tests" / "unit"
for _p in (ROOT / "engine", ROOT / "tools", ROOT / "tools" / "t23", UNIT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from measured_on import GITHUB  # noqa: E402

SOURCE = os.environ.get("ROCKET_T23_SOURCE", "dev")
DEV = Path(os.environ.get("ROCKET_T23_DEV") or ROOT.parent / "dev" / "T23")
EXAMPLE = "three-stage-model"
NO_FAIL = {"failure": {"enabled": False}}


# ----------------------------------------------------------------------------- B1, B2: air brakes

def p_airbrakes() -> dict:
    from rocketpy import Flight
    from rocketstudio.flight import cases
    from rocketstudio.flight import rocketpy_adapter as ra
    import verify_T23 as V
    case = cases.load(ROOT / "validation" / "cases" / "V-FLT-30")

    def fly(c):
        b = ra.build(c)
        f = Flight(rocket=b.rocket, environment=b.environment, terminate_on_apogee=True, time_overshoot=False, **b.flight_kwargs)
        return ra.results(f, b), b
    r, b = fly(case)
    shut = copy.deepcopy(case)
    shut["rocket"].pop("air_brakes")
    levels = [float(x[1]) for x in b.rocket._controllers[0].observed_variables if hasattr(x, "__len__")]
    return {"case": "V-FLT-30", "apogee_agl_m": r["apogee_agl_m"], "published_m": V.AIRBRAKE_PUBLISHED_M, "tolerance_rel": V.AIRBRAKE_TOL,
            "apogee_shut_m": fly(shut)[0]["apogee_agl_m"], "max_deployment": max(levels), "burnout_time_s": r["burnout_time_s"]}


def p_control_laws() -> dict:
    from t15_helpers import flight_project, solve_flight
    rows = []
    for law, spec, target in (("deploy_at", {"kind": "deploy_at", "altitude_agl_m": 300, "deployment": 0.6}, None),
                              ("target_apogee", {"kind": "target_apogee", "target_agl_m": 600}, 600.0),
                              ("expression", {"kind": "expression", "expression": "(apogee - 620*m)/(20*m)"}, None)):
        v = solve_flight(flight_project(flight={**NO_FAIL, "air_brakes": {"enabled": True, "cd_full": 1.5, "law": spec}}))
        a = v["air_brakes"]
        rows.append({"law": law, "settings": spec, **{k: a[k] for k in ("min_deployment", "max_deployment", "max_step", "step_limit")},
                     "apogee_m": v["summary"]["apogee_agl_m"], "target_m": target})
    return {"rows": rows}


# ----------------------------------------------------------------------------- S1, S2, S3: stages

def p_staging_analytic() -> dict:
    from t23_helpers import analytic_cases, fly_vertical
    rows = []
    for c in analytic_cases():
        for eng in ("6dof", "3dof"):
            r, _ = fly_vertical(c["design"], c["ml"], eng)
            rows.append({"id": f"{c['id']} {eng}", "engine": eng, "features": c["features"],
                         "quantities": [{"name": "apogee", "ours": r["apogee"], "exact": c["exact"]["apogee"]},
                                        {"name": "burnout_speed_last", "ours": r["burnout_speed"], "exact": c["exact"]["burnout_speed"]}]})
    return {"rows": rows}


_STAGED: dict = {}


def _staged() -> dict:
    """The small three-stage rocket in wind, flown once for the parts that read it."""
    from t23_helpers import solve_flight, staged_project, three_stage
    if not _STAGED:
        p = staged_project(*three_stage(), flight=NO_FAIL)
        p.modules["environment"].inputs["site"].update(latitude_deg=39.5, longitude_deg=-98.5, elevation_m=600.0)
        _STAGED.update(solve_flight(p))
    return _STAGED


def p_staging_bookkeeping() -> dict:
    from t23_helpers import analytic_cases, solve_flight, staged_project
    cases = {c["id"]: c for c in analytic_cases()}
    seps, parts, side = [], [], []
    for name, v in (("three_stage", _staged()),
                    *((n, solve_flight(staged_project(cases[n]["design"], cases[n]["ml"], flight=NO_FAIL))) for n in ("coast_then_air_start", "two_boosters"))):
        for s in v["staging"]["separations"]:
            row = {"id": f"{name}: {s['name']}", **{k: s[k] for k in ("mass_before_kg", "mass_after_kg", "position_jump_m", "velocity_jump_m_s")},
                   "t_separation_s": s["t_s"], "t_upper_ignition_s": s["upper_ignition_s"]}
            (seps if s["upper_ignition_s"] is not None else side).append(row)
        for p in v["staging"]["parts"]:
            parts.append({"id": f"{name}: {p['name']}", "end_height_m": p["track"]["z_agl_m"][-1], "points": len(p["track"]["t_s"]), "how": p.get("how")})
    # boosters have no stage above them that could light: the same books, without the order of events
    for s in side:
        rel = abs(s["mass_after_kg"] / s["mass_before_kg"] - 1)
        if rel > 1e-9 or s["position_jump_m"] > 1e-6 or s["velocity_jump_m_s"] > 1e-6:
            raise RuntimeError(f"the boosters' separation does not balance: {s}")
    return {"separations": seps, "boosters": side, "dropped": parts}


def _openrocket():
    """(file bytes, OpenRocket's own numbers) of its three-stage example, from the installed program and results/T11."""
    import run_T11 as R11
    jar = R11.find_or_jar()
    if jar is None:
        raise RuntimeError("OpenRocket 24.12 is not installed here (development only)")
    ref = json.loads((ROOT / "results" / "T11" / "or_reference.json").read_text(encoding="utf-8"))
    f = next(x for x in ref["files"] if x["file"].startswith("Three stage"))
    return dict(R11.examples(jar))[f["file"]], f, ref.get("openrocket_version")


def _motor_library():
    """The motors the installed app offers: the owner's own library first (read only), then the ThrustCurve.org snapshot every build ships
    (tools/packaging/thrustcurve_bundle.py puts it in build/thrustcurve_bundle; the sidecar spec copies it to data/motors/thrustcurve)."""
    from rocketstudio.core.appinfo import user_data_dir
    from rocketstudio.motors.library import Library
    snapshot = ROOT / "build" / "thrustcurve_bundle"

    class Shipped(Library):
        bundled_tc_dir = property(lambda self: snapshot)
    return Shipped(user_data_dir())


def p_openrocket_three_stage() -> dict:
    from rocketstudio.api import t13
    from rocketstudio.design import mounts, ork
    from t15_helpers import env_inputs, flight_project, solve_flight
    data, f, version = _openrocket()
    lib = _motor_library()
    d = ork.import_ork(data, f["file"], mounts.library_lookup(lib))
    ml, warns = t13.ork_motor_configs(d, lib)
    if not ml or any(len(c["stages"][0]["mounts"]) != 3 for c in ml["configurations"]):
        raise RuntimeError("the Estes A8, B6 and C6 motors are neither in this computer's motor library nor in build/thrustcurve_bundle (run the tcbundle stage first)")
    # the file's own launch conditions: 1 m vertical rod at sea level, 45 deg north, standard atmosphere, 2 m/s from the east
    env = env_inputs(levels=[(0.0, 2.0, 90.0), (1000.0, 2.0, 90.0)], rail_m=1.0, inclination_deg=90.0)
    env["site"].update(latitude_deg=45.0, longitude_deg=0.0, elevation_m=0.0)
    sims, names, rows = {s["config_id"]: s for s in f["simulations"]}, {c["id"]: c["name"] for c in f["configs"]}, []
    for c in ml["configurations"]:
        v = solve_flight(flight_project(d, env=env, flight={**NO_FAIL, "configuration": c["id"]}, ml=dict(ml, active=c["id"])))
        s = sims[c["id"]]
        rows.append({"name": names[c["id"]], "ours_m": v["summary"]["apogee_agl_m"], "openrocket_m": s["apogee_m"],
                     "ours_max_speed_m_s": v["summary"].get("max_speed_m_s"), "openrocket_max_speed_m_s": s["max_velocity_ms"],
                     "ours_apogee_t_s": v["summary"].get("apogee_t_s"), "openrocket_apogee_t_s": s["time_to_apogee_s"]})
    return {"file": f["file"], "sha256": f["sha256"], "openrocket_version": version, "warnings": warns, "rows": rows}


# ----------------------------------------------------------------------------- Z1: ordinary designs as before T23

def _base_commit() -> str:
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    first = git("log", "--format=%H", "--grep=^T23: checks", "-1")
    if not first:
        raise RuntimeError("the commit 'T23: checks' was not found")
    before = git("log", "--format=%H", "--grep=^T23:", "--reverse", f"{first}~20..{first}").splitlines()
    return git("rev-parse", f"{before[0]}^")


def _dump(tree: Path) -> dict:
    env = dict(os.environ, PYTHONPATH=str(tree / "engine"), MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "t23" / "dump.py"), str(tree), str(UNIT), str(ROOT / "examples")], capture_output=True, text=True,
                       env=env, cwd=str(tree), encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"the flights of {tree.name} failed: {r.stderr[-400:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def p_unstaged_identical() -> dict:
    c = _base_commit()
    tmp = Path(tempfile.mkdtemp(prefix="t23_base_"))
    try:
        raw = subprocess.run(["git", "-C", str(ROOT), "archive", c, "engine", "data", "shared", "examples"], capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            t.extractall(tmp, filter="data")
        before, now = _dump(tmp), _dump(ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"before_commit": c, "rows": [{"id": k.rsplit(" ", 1)[0], "engine": k.rsplit(" ", 1)[1], "now": now.get(k), "before": before[k]} for k in before]}


# ----------------------------------------------------------------------------- D1: pods

def p_pods() -> dict:
    """A core with two pods against the core and one pod, each built alone, put together with pencil and paper."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.design import model
    from rocketstudio.flight import module as fm
    from rocketstudio.flight import project_adapter as pa
    from t23_helpers import env_inputs, flight_project, motor, stack
    curve = lambda f, t: [[0.0, 0.0], [0.1, f], [t - 0.1, f], [t, 0.0]]  # noqa: E731
    big, small = motor(60.0, 1.5, 0.05, 0.05, points=curve(60.0, 1.5)), motor(20.0, 1.0, 0.01, 0.015, points=curve(20.0, 1.0))
    core = {"name": "Core", "r": 0.03, "length": 0.6, "motor": big, "fins": 0.06, "delay": 4.0, "chute": "apogee"}
    pod = {"n": 2, "r": 0.015, "length": 0.2, "fins": 0.03, "chord": 0.05, "fin_count": 3, "motor": small}

    def built(d, ml):
        p = flight_project(d, env=env_inputs(), flight={}, ml=ml)
        for m in ("design", "motor_library", "aero", "environment"):
            out = pipeline.solve(p, m, registry=Registry.default())
            if any(o.status == "failed" for o in out):
                raise RuntimeError(f"{m}: {[o.error for o in out if o.status == 'failed']}")
        v = {m: p.results[m].values for m in ("design", "motor_library", "aero", "environment")}
        b = pa.build(v["design"]["design"], v["motor_library"], v["aero"], v["environment"], fm.FlightInputs())
        return {"mass": b.info["launch_mass_kg"], "cg": b.info["launch_cg_m"], "cna": float(b.rocket.total_lift_coeff_der.get_value_opt(0.3)),
                "impulse": float(b.motor.total_impulse), "radius": float(b.rocket.radius)}
    d, ml = stack([core], pods=pod)
    all_ = built(d, ml)
    a = built(*stack([core]))
    # the pod alone: the pod set's own children as the only stage of a rocket
    ps = next(c for c in _walk(d["rocket"]) if c["type"] == "pod_set")
    alone = model.normalize_design({"schema": model.SCHEMA, "rocket": model.component("rocket", "Pod", [model.component("stage", "Pod", copy.deepcopy(ps["children"]))]),
                                    "configurations": [], "source": {"kind": "new"}})
    m = next(dict(x, count=1) for x in ml["configurations"][0]["stages"][0]["mounts"] if x["motor"] == "p")
    b = built(alone, {"motors": {"p": ml["motors"]["p"]}, "configurations": [{"id": "c1", "name": "Pod", "stages": [{"name": "Stage 1", "mounts": [m]}]}], "active": "c1"})
    n = pod["n"]
    x0 = 4 * core["r"] + core["length"] - (0.05 + pod["length"])                      # the pod's aft end sits at the tube's aft end
    mass = a["mass"] + n * b["mass"]
    impulse = 60.0 * 1.4 + n * 20.0 * 0.9                                              # trapezia: thrust times (burn time - 0.1 s)
    return {"instances": n, "mass_kg": {"ours": all_["mass"], "by_hand": mass},
            "cg_m": {"ours": all_["cg"], "by_hand": (a["mass"] * a["cg"] + n * b["mass"] * (x0 + b["cg"])) / mass},
            "cna": {"ours": all_["cna"], "by_hand": a["cna"] + n * b["cna"] * (b["radius"] / a["radius"]) ** 2},
            "total_impulse_ns": {"ours": all_["impulse"], "by_hand": impulse}}


def _walk(c: dict):
    yield c
    for x in c.get("children") or []:
        yield from _walk(x)


# ----------------------------------------------------------------------------- G1: the map file

KML_SCHEMAS = {"ogckml22.xsd": "http://www.opengis.net/kml/2.2", "atom-author-link.xsd": "http://www.w3.org/2005/Atom",
               "xAL.xsd": "urn:oasis:names:tc:ciq:xsdschema:xAL:2.0"}


def _validate(files: list[Path]) -> tuple[str, dict[str, list[str]]]:
    """Schema errors of each file by .NET's validator (Windows PowerShell on the laptop, PowerShell 7 on GitHub's Linux machines)."""
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        raise RuntimeError("no PowerShell to run the schema validator with")
    r = subprocess.run([exe, "-NoProfile", *(["-ExecutionPolicy", "Bypass"] if os.name == "nt" else []), "-File", str(ROOT / "tools" / "t23" / "validate_kml.ps1"),
                        "-Schemas", str(DEV / "kml"), "-List", ";".join(str(f) for f in files)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"the validator failed: {(r.stderr or r.stdout)[-400:]}")
    doc = json.loads(r.stdout.strip().splitlines()[-1])
    return doc["validator"], {k: list(v or []) for k, v in doc["files"].items()}


def p_kml() -> dict:
    from rocketstudio.flight import kml as K
    from t15_helpers import WIND, env_inputs, flight_project, solve_flight
    flights = {"three_stage_kansas": _staged()}
    for name, lat, lon, elev in (("dual_deploy_chile", -23.65, -70.4, 120.0), ("date_line_fiji", -17.0, 179.9995, 5.0)):
        env = env_inputs(levels=WIND, rail_m=2.0, inclination_deg=86.0)
        env["site"].update(latitude_deg=lat, longitude_deg=lon, elevation_m=elev)
        flights[name] = solve_flight(flight_project(env=env, flight=NO_FAIL))
    tmp = Path(tempfile.mkdtemp(prefix="t23_kml_"))
    try:
        files = {}
        for name, v in flights.items():
            files[name] = tmp / f"{name}.kml"
            files[name].write_text(K.write(v, "A <test> & more"), encoding="utf-8", newline="\n")
        broken = tmp / "broken.kml"                          # well-formed XML that is not KML: the style before the name, an unknown element
        broken.write_text(files["three_stage_kansas"].read_text(encoding="utf-8").replace("<name>Flight</name><styleUrl>#track</styleUrl>",
                                                                                           "<styleUrl>#track</styleUrl><speed>3</speed><name>Flight</name>"), encoding="utf-8")
        ET.parse(broken)
        validator, errs = _validate([*files.values(), broken])
        rows = []
        for name, f in files.items():
            deg, alt = K.read_back_error(flights[name], f.read_text(encoding="utf-8"))
            rows.append({"id": name, "schema_errors": len(errs[f.name]), "first_error": (errs[f.name] or [None])[0], "max_deg": deg, "max_alt_m": alt})
        return {"validator": validator, "broken_file_errors": len(errs["broken.kml"]), "broken_file_first_error": (errs["broken.kml"] or [None])[0], "rows": rows}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ----------------------------------------------------------------------------- L1 to L4: logs and trackers

def p_logs() -> dict:
    import fetch_logs
    from rocketstudio.flight import logs
    rows = []
    for s in fetch_logs.sources():
        try:
            g = logs.read(fetch_logs.load(s, DEV / "logs"))
        except (logs.LogError, OSError, ValueError) as exc:
            rows.append({"id": s["id"], "error": str(exc)[:200]})
            continue
        rows.append({"id": s["id"], "sha256": g.sha256, "maker": g.maker, "rows_in_file": g.rows_in_file, "rows_read": g.rows_read,
                     "max_height_m": g.summary()["max_height_m"], "stated_apogee_m": (g.stated or {}).get("apogee_m")})
    return {"rows": rows}


def p_log_variants() -> dict:
    import fetch_logs
    import log_variants
    import verify_T23 as V
    from rocketstudio.flight import logs
    rows = []
    for s in fetch_logs.sources():
        raw = fetch_logs.load(s, DEV / "logs")
        want = logs.read(raw).digest()
        for name in V.VARIANTS:
            data, how = log_variants.variant(s, raw, name), "automatic"
            try:
                g = logs.read(data)
            except logs.LogError as exc:
                if exc.code != "NEEDS_MAPPING":
                    raise
                g, how = logs.read(data, mapping=log_variants.by_hand(s)), "by hand"
            rows.append({"id": s["id"], "variant": name, "digest": g.digest(), "original_digest": want, "mapping": how})
    return {"rows": rows}


def p_log_pairs() -> dict:
    """A real accelerometer record cut into the two files an altimeter with two rates writes, each with its own clock, and a made-up pair."""
    import fetch_logs
    from rocketstudio.flight import logs
    s = next(r for r in fetch_logs.sources() if r["id"] == "raven-ndrt")
    real = logs.read(fetch_logs.load(s, None)).traces["accel_axial_m_s2"]
    f = lambda t: 50.0 * math.sin(0.7 * t) * math.exp(-0.05 * t) + 9.8  # noqa: E731
    made = {"t": [0.0025 * i for i in range(12000)], "v": [f(0.0025 * i) for i in range(12000)]}
    rows = []
    for name, tr, every, off in (("raven-ndrt", real, 20, 0.4375), ("made-up", made, 20, 0.3125)):
        t, v = tr["t"], tr["v"]
        peak = max(range(len(v)), key=lambda i: abs(v[i]))
        span = [i for i in range(len(t)) if t[peak] - 3.0 <= t[i] <= t[peak] + 8.0]                 # the fast file holds the flight's middle only
        mk = lambda idx, d: logs.Log(s["maker"], "0" * 64, {"accel_axial_m_s2": {"t": [t[i] - d for i in idx], "v": [v[i] for i in idx]}},  # noqa: E731
                                     rows_in_file=len(idx), rows_read=len(idx))
        low, high = mk(range(0, len(t), every), 0.0), mk(span, off)
        log, info = logs.merge(low, high)
        lt = low.traces["accel_axial_m_s2"]["t"]
        rows.append({"id": name, "offset_found_s": info["offset_s"], "offset_true_s": off, "low_step_s": statistics.median(b - a for a, b in zip(lt, lt[1:])),
                     "rows_low": low.rows_read, "rows_low_kept": len(log.traces["accel_axial_m_s2 (slow)"]["t"]),
                     "rows_high": high.rows_read, "rows_high_kept": len(log.traces["accel_axial_m_s2"]["t"])})
    return {"rows": rows}


def p_trackers() -> dict:
    from rocketstudio.flight import geodesy, logs
    from test_t23_logs import GPX, KML
    rows = []
    for name, lat, lon in (("new_mexico", 32.99, -106.97), ("date_line", -17.0, 179.9999)):
        pts = [geodesy.offset(lat, lon, 12.0 * min(i, 60), 7.0 * min(i, 60)) for i in range(90)]
        z = [1400.0 + 40.0 * min(i, 60 - i if i < 60 else 0) for i in range(90)]
        end = geodesy.offset(lat, lon, 720.0, 420.0)
        gpx = GPX.format("".join(f'<trkpt lat="{a:.7f}" lon="{b:.7f}"><ele>{c:.1f}</ele><time>2026-06-20T10:{i // 60:02d}:{i % 60:02d}Z</time></trkpt>'
                                 for i, ((a, b), c) in enumerate(zip(pts, z))))
        kml = KML.format(" ".join(f"{b:.7f},{a:.7f},{c:.1f}" for (a, b), c in zip(pts, z)))
        for fmt, text in (("gpx", gpx), ("kml", kml)):
            land = logs.track(text)["landing"]
            rows.append({"id": name, "format": fmt, "error_m": geodesy.inverse(end[0], end[1], land["lat"], land["lon"])[0]})
    return {"rows": rows}


# ----------------------------------------------------------------------------- E1, E2: magnetic field, the Earth's shape and turning

def p_wmm() -> dict:
    from rocketstudio.flight import wmm
    n, md, mf = 0, 0.0, 0.0
    for ln in (ROOT / "validation" / "flight_ext" / "wmm2025" / "WMM2025_TestValues.txt").read_text(encoding="utf-8").splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        p = [float(x) for x in ln.split()]
        r = wmm.field(p[2], p[3], p[1] * 1000.0, p[0])
        n += 1
        md = max(md, abs((r["declination_deg"] - p[4] + 180.0) % 360.0 - 180.0))
        mf = max(mf, *(abs(r[k] - p[i]) for k, i in (("x_nt", 7), ("y_nt", 8), ("z_nt", 9), ("f_nt", 10))))
    return {"values": n, "max_declination_deg": md, "max_field_nt": mf, "model": "WMM2025"}


GEODESICS = (                                                # published distances on WGS84 (or GRS80, which differs by 1e-10)
    ("Flinders Peak to Buninyong", (-(37 + 57 / 60 + 3.72030 / 3600), 144 + 25 / 60 + 29.52440 / 3600),
     (-(37 + 39 / 60 + 10.15610 / 3600), 143 + 55 / 60 + 35.38390 / 3600), 54972.271, "Geoscience Australia, GDA technical manual, worked example"),
    ("Wellington to Salamanca", (-41.32, 174.81), (40.96, -5.50), 19959679.267, "GeographicLib documentation, examples (Karney)"),
    ("JFK to Singapore Changi", (40 + 38 / 60 + 23 / 3600, -(73 + 46 / 60 + 44 / 3600)), (1 + 21 / 60 + 33 / 3600, 103 + 59 / 60 + 22 / 3600), 15347628.0,
     "GeographicLib, GeodSolve manual page (to 1 m)"),
    ("Equator to the pole", (0.0, 10.0), (90.0, 10.0), 10001965.729, "the WGS84 quarter meridian"))


def p_earth() -> dict:
    from rocketpy import Flight
    from rocketstudio.flight import geodesy
    from rocketstudio.flight import module as fm
    from rocketstudio.flight import project_adapter as pa
    from t15_helpers import env_inputs, flight_project, upstream
    env = env_inputs(rail_m=2.0)
    env["site"].update(latitude_deg=45.0, longitude_deg=0.0, gravity_m_s2=9.80665)
    up, east, t0, t = upstream(flight_project(env=env, flight={})), {}, 100.0, 17.0       # t0: the drop starts long after burnout
    for on in (True, False):                                 # stopped just above the ground, as test_t23_control explains
        b = pa.build(up["design"]["design"], up["motor_library"], up["aero"], up["environment"], fm.FlightInputs.model_validate({"earth": {"rotation": on}}),
                     pa.Variant(devices=[], drag_scale=0.0))
        b.rocket.aerodynamic_surfaces.clear()
        fl = Flight(rocket=b.rocket, environment=b.environment, rail_length=1.0, initial_solution=[t0, 0, 0, 1500.0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0], max_time=t0 + t)
        east[on] = float(fl.x(t0 + t))
    return {"coriolis": {"fall_s": t, "east_m": east[True], "exact_east_m": 7.2921159e-5 * 9.80665 * t ** 3 * math.cos(math.radians(45.0)) / 3, "east_off_m": east[False]},
            "geodesic": [{"id": n, "ours_m": geodesy.inverse(*a, *b)[0], "published_m": s, "source": src} for n, a, b, s, src in GEODESICS]}


# ----------------------------------------------------------------------------- A1: simulated sensors

def p_avionics() -> dict:
    import hashlib

    import numpy as np
    from rocketpy import Accelerometer, Barometer, Flight, GnssReceiver, Gyroscope
    from rocketstudio.flight import avionics as av
    from rocketstudio.flight import geodesy
    from rocketstudio.flight import module as fm
    from rocketstudio.flight import project_adapter as pa
    from t15_helpers import WIND, env_inputs, flight_project, upstream
    lat, lon, elev = 33.0, -107.0, 1400.0
    env = env_inputs(levels=WIND, rail_m=2.0, inclination_deg=86.0)
    env["site"].update(latitude_deg=lat, longitude_deg=lon, elevation_m=elev)
    up = upstream(flight_project(env=env, flight={}))
    a = (up["design"]["design"], up["motor_library"], up["aero"], up["environment"], fm.FlightInputs())
    fl, built, _ = fm.run_6dof(*a)
    # RocketPy's own sensors without errors, on a flight of the same rocket
    b = pa.build(*a)
    zero = dict(noise_density=0, noise_variance=0, random_walk_density=0, random_walk_variance=0, constant_bias=0, temperature_bias=0, temperature_scale_factor=0)
    sensors = [Accelerometer(sampling_rate=50, **zero), Gyroscope(sampling_rate=50, **zero), Barometer(sampling_rate=50, **zero), GnssReceiver(sampling_rate=50)]
    for s in sensors:
        b.rocket.add_sensor(s, (0, 0, b.rocket._csys * b.rocket.center_of_dry_mass_position))
    Flight(rocket=b.rocket, environment=b.environment, **{**b.flight_kwargs, "time_overshoot": False})
    data = [np.array(s.measured_data, float) for s in sensors]
    _, i = np.unique(data[0][:, 0], return_index=True)
    i = i[data[0][i, 0] < min(fl.t_final, data[0][-1, 0])]
    tr = av.truth(av.Motion(fl, built), data[0][i, 0], None, elev)
    # its GNSS turns metres into degrees on a sphere: turned back the same way, so that the readings are compared and not the two maps (E2 checks ours)
    R = float(b.environment.earth_radius)
    p0, p1, dl = math.radians(lat), np.radians(data[3][i, 1]), np.radians(data[3][i, 2] - lon)
    c = np.arccos(np.clip(math.sin(p0) * np.sin(p1) + math.cos(p0) * np.cos(p1) * np.cos(dl), -1.0, 1.0))
    h = 2 * np.arcsin(np.sqrt(np.sin((p1 - p0) / 2) ** 2 + math.cos(p0) * np.cos(p1) * np.sin(dl / 2) ** 2))
    c = np.where(c < 1e-3, h, c)
    az = np.arctan2(np.sin(dl) * np.cos(p1), math.cos(p0) * np.sin(p1) - math.sin(p0) * np.cos(p1) * np.cos(dl))
    gnss = np.column_stack([R * c * np.sin(az), R * c * np.cos(az), data[3][i, 3]])
    refs = {"accelerometer": (tr["accel"], data[0][i, 1:4]), "gyroscope": (tr["rate"], data[1][i, 1:4]), "barometer": (tr["pressure"][:, None], data[2][i, 1:2]),
            "gnss": (tr["position"] - [0, 0, elev], gnss - [0, 0, elev])}
    # the noise as set, and the file
    cfg = av.Avionics()
    rec = av.record(fl, built, cfg, a[3])
    rows = []
    for k, (ours, ref) in refs.items():
        e = rec[k]["values"] - rec[k]["true"]
        if k == "gnss":
            e = np.array([geodesy.east_north(t[0], t[1], v[0], v[1]) for t, v in zip(rec[k]["true"], rec[k]["values"])])
        rows.append({"sensor": k, "samples": len(ref), "rms_vs_rocketpy_rel": math.sqrt(float(((ours - ref) ** 2).mean())) / float(np.abs(ref).max()),
                     "noise_sd": float(e.std()), "noise_sd_set": float(getattr(cfg, k).noise_sd)})
    dg = lambda text: hashlib.sha256(text.encode("utf-8")).hexdigest()  # noqa: E731
    other = av.Avionics(seed=cfg.seed + 8)
    return {"digest": dg(av.to_csv(rec, cfg)), "repeat_digest": dg(av.to_csv(av.record(fl, built, cfg, a[3]), cfg)),
            "other_seed_digest": dg(av.to_csv(av.record(fl, built, other, a[3]), cfg)), "rows": rows}


# ----------------------------------------------------------------------------- C1, Q1: comparison, event bar

def p_compare() -> dict:
    import fetch_logs
    from rocketstudio.flight import compare as C
    from rocketstudio.flight import logs
    v = _staged()
    run = C.curve_of_run("flight", "The flight", v["series"])
    same = C.overlay([run, dict(copy.deepcopy(run), id="again")])
    diffs = [x["max_abs"] for d in same["differences"] for x in d["vars"].values()]
    if not diffs:
        raise RuntimeError("nothing was compared")
    # the flight's height as an altimeter would have stored it: 20 readings a second, its clock 1.73 s late
    step, late, s = 0.05, 1.73, v["series"]
    k = [i for i, x in enumerate(s["vars"]["altitude"]) if x is not None]
    t, h = [s["t"][i] for i in k], [s["vars"]["altitude"][i] for i in k]
    import numpy as np
    grid = np.arange(0.0, t[-1], step)
    text = "time,height\n" + "\n".join(f"{a + late:.4f},{b:.3f}" for a, b in zip(grid, np.interp(grid, t, h)))
    log = logs.read(text, mapping={"columns": [{"index": 0, "quantity": "time", "unit": "s"}, {"index": 1, "quantity": "height_m", "unit": "m"}]})
    late_curve = C.curve_of_log("late", "Late clock", log.traces)
    found = C.align(run, late_curve)["offset_s"]
    real = next(r for r in fetch_logs.sources() if r["in_repository"])
    rg = logs.read(fetch_logs.load(real, None))
    out = C.overlay([run, C.curve_of_log("late", "Late clock", log.traces, found), C.curve_of_log("real", real["id"], rg.traces)], reference="flight")
    return {"self_max_difference": max(diffs), "shift_found_s": found, "shift_true_s": -late, "step_s": step, "curves": len(out["curves"]), "real_log": real["id"],
            "after_the_shift_max_m": next(d for d in out["differences"] if d["id"] == "late")["vars"]["altitude"]["max_abs"]}


def p_timeline() -> dict:
    from rocketstudio.flight import timeline
    v = _staged()
    left, rows = list(v["events"]), []
    for e in timeline.build(v)["events"]:
        own = next((x for x in left if x["kind"] == e["role"] and x["label"] == e["label"]), None)
        if own is not None:
            left.remove(own)
        rows.append({"kind": e["kind"], "label": e["label"], "t_s": e["t_s"], "flight_t_s": own and own["t_s"]})
    return {"events": rows}


# ----------------------------------------------------------------------------- the app's routes with the app's own engines

_BOX: list = []


def box():
    """The sidecar as the app runs it (run_T18.AppBox): the routes in this process, the engines in theirs; one for all parts."""
    if not _BOX:
        import run_T18 as R18
        _BOX.append(R18.AppBox())
    return _BOX[0]


def close() -> None:
    while _BOX:
        _BOX.pop().stop()


def ok(b, method: str, path: str, body=None):
    st, out = b.req(method, path, body)
    if st not in (200, 202):
        raise RuntimeError(f"{method} {path}: {st} {str(out)[:300]}")
    return out


def job(b, path: str, body: dict, timeout: float = 900.0) -> dict:
    j = b.job(path, body, timeout)
    if j.get("state") != "done":
        raise RuntimeError(f"{path}: {j.get('state')} {str(j.get('error') or j.get('why'))[:300]}")
    return j


def p_refusals() -> dict:
    import verify_T23 as V
    b = box()
    n = lambda: ok(b, "GET", "/v1/online/status")["net_log"]["requests"]  # noqa: E731
    ok(b, "POST", "/v1/project/new", {"name": "t23 refusals"})
    p, off = {"latitude_deg": 39.5, "longitude_deg": -98.5, "elevation_m": 600.0}, {}
    ok(b, "PUT", "/v1/online/settings", {"enabled": False})
    for button in V.BUTTON_HOSTS:
        a = n()
        _, e = b.req("POST", "/v1/online/download", {"button": button, "params": p})
        off[button] = {"code": (e or {}).get("code"), "requests": n() - a}
    ok(b, "PUT", "/v1/online/settings", {"enabled": True})
    try:
        a = n()
        st, e = b.req("POST", "/v1/online/download", {"button": "weather.hrrr", "params": {"latitude_deg": 47.0, "longitude_deg": 8.0, "elevation_m": 400.0}})
        outside = {"status": st, "code": (e or {}).get("code"), "message": (e or {}).get("message"), "requests": n() - a}
    finally:
        ok(b, "PUT", "/v1/online/settings", {"enabled": False})
    return {"outside_domain": outside, "switch_off": off}


def p_simtable() -> dict:
    """Every row of the table against the same flight made on its own: the project's inputs written out, solved by the pipeline."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    from rocketstudio.core.schema import ModuleData
    from rocketstudio.flight import simtable
    from rocketstudio.io import project_file
    b = box()
    ok(b, "POST", "/v1/project/new", {"name": "t23 table"})
    s = ok(b, "POST", "/v1/design/new", {"kind": "starter"})
    ok(b, "POST", "/v1/design/motor", {"mount_id": s["mounts"][0]["id"], "key": "generic:generic-h"})
    ok(b, "POST", "/v1/flight/inputs", {"inputs": NO_FAIL})
    windy = {"levels": [{"height_agl_m": 0.0, "speed_m_s": 8.0, "from_deg": 270.0}, {"height_agl_m": 600.0, "speed_m_s": 11.0, "from_deg": 250.0}]}
    rows = [{"id": "as_it_is", "name": "As it is", "changes": {}}, {"id": "windy", "name": "Windy", "changes": {"environment": {"wind": windy}}},
            {"id": "long_rail", "name": "Long rail", "changes": {"environment": {"rail": {"length_m": 3.0, "inclination_deg": 84.0}}}},
            {"id": "point_mass", "name": "3-DOF", "changes": {"flight": {"engine": "3dof"}}},
            {"id": "no_motor", "name": "No such motor", "changes": {"flight": {"configuration": "nope"}}}]
    ok(b, "POST", "/v1/flight/simulations/rows", {"rows": rows})
    job(b, "/v1/flight/simulations/run", {})
    table = lambda: {r["id"]: r for r in ok(b, "GET", "/v1/flight/extras")["simulations"]["rows"]}  # noqa: E731
    got, out = table(), []
    doc = b.sc.session.document()
    for r in rows[:-1]:
        p = project_file.loads(doc)
        for m in ("aero", "recovery", "environment"):           # as pressing Run does: a module without inputs of its own is solved with its defaults
            p.modules.setdefault(m, ModuleData(inputs={}))
        fi, env = p.modules["flight"].inputs, p.modules["environment"].inputs
        if r["id"] in ("windy", "long_rail"):
            if r["id"] == "windy":
                env["wind"] = {**(env.get("wind") or {}), **windy}
            else:
                env["rail"] = {**(env.get("rail") or {}), "length_m": 3.0, "inclination_deg": 84.0}
        elif r["id"] == "point_mass":
            fi["engine"] = "3dof"
        res = pipeline.solve(p, "flight", registry=Registry.default())
        bad = [o.error for o in res if o.status == "failed"]
        if bad:
            raise RuntimeError(f"{r['id']} alone: {bad}")
        out.append({"id": r["id"], "digest": (got[r["id"]].get("result") or {}).get("digest"), "single_digest": simtable.digest(p.results["flight"].values)})
    states = {"up_to_date": all(got[r["id"]]["status"] == "up_to_date" for r in rows[:-1]), "aborted": got["no_motor"]["status"] == "aborted"}
    back = simtable.read_csv(ok(b, "POST", "/v1/flight/simulations/csv", {})["text"])
    want = [{"name": got[r["id"]]["name"], "status": got[r["id"]]["status"], "summary": {a: ((got[r["id"]].get("result") or {}).get("summary") or {}).get(a) for a, _ in simtable.COLUMNS}}
            for r in rows]
    env = b.sc.session.inputs_of("environment") or {}
    env["rail"] = {**(env.get("rail") or {}), "length_m": 2.7}
    ok(b, "POST", "/v1/flight/environment", {"inputs": env})
    now = table()                                               # the long rail's row gives its own length, so this change is none to it
    states["outdated"] = all((x["status"] == "outdated") is (k != "long_rail") for k, x in now.items()) and now["long_rail"]["status"] == "up_to_date"
    return {"rows": out, "states": states, "csv_equal": back == want}


# which test of engine/tests/unit/test_t23_api.py shows each of verify_T23's API_FEATURES
FEATURE_TESTS = {"sites_library": "test_launch_sites", "declination": "test_launch_sites", "kml": "test_event_bar_track_and_map_file", "avionics_csv": "test_sensor_file",
                 "logs_import": "test_import_a_log_and_compare", "logs_mapping": "test_import_a_log_and_compare", "compare": "test_import_a_log_and_compare",
                 "simtable": "test_simulation_table", "timeline": "test_event_bar_track_and_map_file", "track3d": "test_event_bar_track_and_map_file",
                 "weather_status": "test_nothing_is_requested_while_off_or_outside_the_area", "weather_apply_one_undo": "test_a_download_becomes_project_inputs_in_one_undo_step",
                 "airbrakes_input": "test_what_makes_the_flight_out_of_date", "staged_flight": "test_a_staged_flight_through_the_routes"}


def p_api() -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="t23_api_"))
    try:
        x = tmp / "api.xml"
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(UNIT / "test_t23_api.py"), f"--junitxml={x}"], cwd=str(ROOT),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        good = {c.get("name") for c in ET.parse(x).iter("testcase") if len([e for e in c if e.tag in ("failure", "error", "skipped")]) == 0}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = {k: t in good for k, t in FEATURE_TESTS.items()}
    if not all(out.values()):
        (OUT / "logs").mkdir(parents=True, exist_ok=True)
        (OUT / "logs" / "api_tests.txt").write_text(re.sub(r"token=\S+", "token=...", r.stdout + r.stderr), encoding="utf-8")
    return out


# ----------------------------------------------------------------------------- X2: the example

def golden_path() -> Path:
    return (ROOT / "examples" / "goldens" if SOURCE in ("laptop", GITHUB["laptop"]) else OUT / "cloud_goldens") / f"{EXAMPLE}.json"      # QA-01: seeded on the laptop


def seed_golden() -> int:
    """Written once, never over an existing one; on another computer into results/T23/cloud_goldens, which never counts."""
    import run_T18 as R18
    p = golden_path()
    if p.is_file():
        print(f"golden: {EXAMPLE} has its golden (none written)")
        return 0
    if SOURCE != "laptop":
        p = OUT / "cloud_goldens" / p.name
    r = R18.solve_example(box(), EXAMPLE)
    if r["errors"] or any(v != "solved" for v in (r.get("states") or {}).values()) or not r.get("values"):
        print(f"golden: {EXAMPLE} did not solve: {r['errors']} {r.get('states')}; no golden written")
        return 1
    ver = {m: getattr(__import__(m), "__version__", None) for m in ("rocketpy", "numpy", "scipy")}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"example": EXAMPLE, "source": SOURCE, "seeded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tolerance_rel": 1e-9, "engines": ver,
                             "note": "Seeded once by tools/run_T23.py golden on the laptop (QA-01). Never edited by hand; a change needs a recorded reason.",
                             "engine_states": box().engine_status, "sources": r.get("sources") or {}, "values": r["values"]}, indent=1) + "\n", encoding="utf-8")
    print(f"golden: {EXAMPLE}: {len(r['values'])} values ({SOURCE})")
    return 0


def p_example() -> dict:
    import run_T18 as R18
    import verify_T18 as V18
    b = box()
    r = R18.solve_example(b, EXAMPLE)
    v = b.sc.session.result_values("flight") or {}
    st = v.get("staging") or {}
    down = [p["name"] for p in st.get("parts") or [] if p.get("landed")] + (["the rest"] if any(e["kind"] == "landing" for e in v.get("events") or []) else [])
    p, g = golden_path(), None
    if p.is_file():
        c = V18.compare_golden(json.loads(p.read_text(encoding="utf-8")), r.get("values") or {})
        g = "pass" if not (c["missing"] or c["new"] or c["bad"]) and c["n"] else f"{len(c['bad'])} values differ (worst {c['worst']}: {c['max_rel']:.3g}), missing {c['missing'][:3]}, new {c['new'][:3]}"
    return {"id": EXAMPLE, "stages": len({x["stage"] for x in st.get("burns") or []}), "solved": not r["errors"] and all(s == "solved" for s in (r.get("states") or {"": ""}).values()),
            "errors": r["errors"], "landed_parts": len(down), "landed": down, "golden": g or "no golden yet", "golden_source": SOURCE, "summary": v.get("summary")}


PARTS = (("airbrakes", p_airbrakes), ("control_laws", p_control_laws), ("staging_analytic", p_staging_analytic), ("staging_bookkeeping", p_staging_bookkeeping),
         ("openrocket_three_stage", p_openrocket_three_stage), ("unstaged_identical", p_unstaged_identical), ("pods", p_pods), ("kml", p_kml), ("logs", p_logs),
         ("log_variants", p_log_variants), ("log_pairs", p_log_pairs), ("trackers", p_trackers), ("wmm", p_wmm), ("earth", p_earth), ("avionics", p_avionics),
         ("compare", p_compare), ("timeline", p_timeline), ("refusals", p_refusals), ("simtable", p_simtable), ("api", p_api), ("example", p_example))
