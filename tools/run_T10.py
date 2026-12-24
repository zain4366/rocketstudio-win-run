"""run_T10: Motor library and ThrustCurve download measurements (T10). Called by tools/run_T10.ps1, one
stage at a time.

Stages
  env        versions of the engine venv                                             -> results/T10/env.json
  engine     every engine measurement verify_T10 reads that needs no network: fuzz, rocketstudio.net
             refusals, API use against the fixture transport, generic motors (fresh solve), our
             solved motors, motor configurations and the stale graph, classes and the compare
             tray, cancel of the download / re-index / import jobs through the sidecar's job system
                                                                                     -> results/T10/engine.json
  library    the real download made by the Download button in the installed app (download stage of
             run_T10.ps1, switch ON for that stage only): manifest, licence and source per file, 50
             files parsed and compared with ThrustCurve's own parse of the same file
                                                                                     -> results/T10/library.json
  installer  scan of the built sidecar bundle: no ThrustCurve file, cache or marker  -> results/T10/installer.json
  report     metrics (code hash) and a summary                                       -> results/T10/metrics.json, summary.md

Every result file says where it was measured: "laptop" only when ROCKET_T10_SOURCE says so
(run_T10.ps1 sets it); anything else, e.g. a cloud dry run, is recorded under another name and never
counts in verify_T10.

Usage:  python tools/run_T10.py <stage>
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T10"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T10_SOURCE", "cloud-dry-run")


def code_hash() -> str:
    """Hash of everything T10's measured numbers depend on (verify_T10 H1). POSIX path order, LF."""
    pats = ["engine/rocketstudio/net/*.py", "engine/rocketstudio/motors/*.py", "engine/rocketstudio/io/*.py",
            "engine/rocketstudio/solid/*.py", "engine/rocketstudio/propellants/*.py", "engine/rocketstudio/core/*.py",
            "engine/rocketstudio/api/*.py", "engine/rocketstudio/thermo/*.py", "engine/rocketstudio/units/*.py",
            "engine/rocketstudio/cli/*.py", "engine/requirements.txt", "data/motors/generic/*", "data/propellants/*.json",
            "data/propellants/tables/*.json", "data/credibility/*.json", "engine/tests/unit/test_motors_*.py",
            "engine/tests/unit/test_net_*.py", "engine/tests/unit/test_api_t10_*.py", "engine/tests/fuzz/fuzz_motor_files.py",
            "app/ui/shell/js/*.js", "app/ui/shell/js/pages/*.js", "app/ui/shell/js/components/*.js", "app/ui/shell/css/*.css",
            "app/ui/shell/index.html", "app/sidecar/rocketstudio-sidecar.spec", "tools/run_T10.py", "tools/t10/*.cjs", "tools/t10/*.py",
            "tools/t10/*.ps1"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def redact(obj, name: str | None = None):
    """Product name -> <APP_NAME>, home folder -> ~ in result files (verify_T0 C4; T9 lesson b)."""
    name = name or _app_name()
    home = str(Path.home())
    if isinstance(obj, str):
        s = obj.replace(name, "<APP_NAME>")
        if len(home) > 3:
            s = s.replace(home, "~").replace(home.replace("\\", "/"), "~").replace(home.replace("\\", "\\\\"), "~")
        return s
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


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def jdump(obj, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(_clean(obj)), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def stage_env() -> int:
    from importlib.metadata import version
    vs = {}
    for d in ("numpy", "scipy", "pydantic", "cea", "pytest", "PyYAML", "scikit-fmm"):
        try:
            vs[d] = version(d)
        except Exception:  # noqa: BLE001
            vs[d] = None
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(), "versions": vs,
           "network": "standard library urllib in rocketstudio.net only (ADR-010)"}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


# ----------------------------------------------------------------------------- engine

def _part(name: str, fn, out: dict, errors: dict) -> None:
    """Run one measurement; a failure is recorded and the others still run (PLAN 11.0 rule 3)."""
    import time
    import traceback
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        errors[name] = f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:300]
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"error_{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print(f"   FAILED: {errors[name]}", flush=True)
    print(f"   {time.perf_counter() - t:.1f} s", flush=True)


def m_fuzz() -> dict:
    import tempfile
    sys.path.insert(0, str(ENGINE / "tests" / "fuzz"))
    import fuzz_motor_files as fz
    out = {k: fz.run(k, 1200, seed=10) for k in ("eng", "rse", "tc")}
    out["library_import"] = fz.library_import(Path(tempfile.mkdtemp(prefix="t10_fuzz_")), n=250)
    return out


def m_net() -> dict:
    """verify_T10 N1: the switch defaults OFF; every refusal, with 0 requests sent while refusing."""
    import tempfile
    from rocketstudio.motors import thrustcurve
    from rocketstudio.motors.library import Library
    from rocketstudio.net import Client, NetError, OnlineSettings, grant_for_button
    from rocketstudio.net.core import Grant
    from rocketstudio.net.fixture import FixtureTransport
    tmp = Path(tempfile.mkdtemp(prefix="t10_net_"))
    s = OnlineSettings(tmp)
    tr = FixtureTransport(motors=8)
    ref: dict = {}

    def code(key, fn):
        try:
            fn()
            ref[key] = "NOT REFUSED"
        except NetError as exc:
            ref[key] = exc.code
    out = {"default_off": s.enabled() is False and not (tmp / "online_data.json").exists()}
    code("switch_off", lambda: grant_for_button("thrustcurve.download", s))
    s.set_enabled(True)
    code("unknown_button", lambda: grant_for_button("weather.download", s))
    code("no_grant", lambda: Client(Grant("thrustcurve.download", "thrustcurve", ("www.thrustcurve.org",), s), transport=tr))
    c = Client(grant_for_button("thrustcurve.download", s), transport=tr, min_gap_s=0.0)
    code("foreign_host", lambda: c.post_json("https://example.com/api/v1/metadata.json", {}))
    code("plain_http", lambda: c.post_json("http://www.thrustcurve.org/api/v1/metadata.json", {}))
    red = Client(grant_for_button("thrustcurve.download", s), transport=FixtureTransport(motors=2, redirect_to="https://cdn.example.com/x"), min_gap_s=0.0)
    code("redirect", lambda: red.post_json(thrustcurve.BASE + "metadata.json", {}))
    out["requests_while_refused"] = len(tr.calls)

    class FlipOff(FixtureTransport):
        def request(self, *a, **kw):
            r = super().request(*a, **kw)
            if len(self.calls) == 2:
                s.set_enabled(False)          # the user turns Online data off during the download
            return r
    lib = Library(tmp / "lib")
    before = lib.state_hash()
    flip = Client(grant_for_button("thrustcurve.download", s), transport=FlipOff(motors=20), min_gap_s=0.0)
    code("switch_off_mid_job", lambda: thrustcurve.run_download(lib, flip))
    out["switch_off_mid_job_requests"] = len(flip.transport.calls)
    out["switch_off_mid_job_stored_nothing"] = lib.state_hash() == before and lib.staging_left() == 0
    out["refusals"] = ref
    return out


def m_client() -> dict:
    """verify_T10 A1: what a download sends, with the real 1.0 s spacing (fixture answers)."""
    import tempfile
    from rocketstudio.motors import thrustcurve
    from rocketstudio.motors.library import Library
    from rocketstudio.net import Client, NetError, OnlineSettings, grant_for_button
    from rocketstudio.net.fixture import FixtureTransport
    tmp = Path(tempfile.mkdtemp(prefix="t10_client_"))
    s = OnlineSettings(tmp)
    s.set_enabled(True)
    tr = FixtureTransport(motors=60)
    c = Client(grant_for_button("thrustcurve.download", s), transport=tr)
    res = thrustcurve.run_download(Library(tmp / "lib"), c)
    reqs = [{"path": r["path"], "body_keys": r["body_keys"], "gap_s": r["gap_s"], "ids": r["ids"], "data": r["data"],
             "bytes_sent": r["bytes_sent"], "status": r["status"]} for r in c.requests]
    rt = FixtureTransport(motors=2, fail=(503, 1.5, 1))
    cr = Client(grant_for_button("thrustcurve.download", s), transport=rt)
    cr.post_json(thrustcurve.BASE + "metadata.json", {})
    honoured = len(cr.requests) == 2 and cr.requests[1]["gap_s"] >= 1.5
    gt = FixtureTransport(motors=2, fail=(503, 0.0, 10))
    cg = Client(grant_for_button("thrustcurve.download", s), transport=gt, backoff_s=(0.1, 0.1))
    try:
        cg.post_json(thrustcurve.BASE + "metadata.json", {})
        gave_up = False
    except NetError as exc:
        gave_up = exc.code == "DOWNLOAD_FAILED" and len(gt.calls) == 3
    return {"requests": reqs, "download": res, "user_agent": tr.calls[0]["headers"]["User-Agent"],
            "retry": {"max_attempts": len(gt.calls), "retry_after_honoured": honoured, "gave_up_cleanly": gave_up},
            "transport": "fixture (generated motors, not ThrustCurve data); spacing measured with the real clock"}


def m_generic() -> list:
    from rocketstudio.motors import generic
    data = ROOT / "data" / "motors"
    recs = {r["key"]: r for r in generic.records(data)}
    out = []
    for c in generic.fresh_check(data):
        rec = recs.get(f"generic:{c['id']}") or {}
        out.append({"name": c["name"], "id": c["id"], "class": c["class"], "class_from_curve": c["class_from_curve"],
                    "designation": c["designation"], "label_in_file": c["label_in_file"],
                    "label_in_record": generic.LABEL in (rec.get("labels") or []), "badge": c["badge"],
                    "record_badge": rec.get("badge"), "thermo_source": c["thermo_source"], "inputs_file": c["inputs_file"],
                    "fresh": {"eng": c["eng"], "rse": c["rse"], "impulse_rel": c["impulse_rel"], "sha_equal": c["fresh_sha_equal"]}})
    return out


def _registry_with_flight():
    import importlib
    from rocketstudio.core.modules import PROVIDERS, Registry, SolverOutput
    reg = Registry()
    for mod in PROVIDERS:
        importlib.import_module(mod).register(reg)
    # stand-in for the T15 flight solver: shows what the stale graph does downstream of the configurations
    reg.register_solver("flight", lambda i, up, s, c: SolverOutput(values={"upstream": sorted(up)}), None, None)
    return reg


def _generic_inputs(name: str) -> dict:
    return json.loads((ROOT / "data" / "motors" / "generic" / f"{name}.json").read_text(encoding="utf-8"))["inputs"]


def m_solved_motor() -> dict:
    import copy
    from rocketstudio import units
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.motors import project
    from rocketstudio.solid import export
    import rocketstudio.solid.module as smod
    import rocketstudio.solid.motor as smotor
    reg = _registry_with_flight()
    p = new_project("t10")
    p.modules["solid"] = ModuleData(inputs=_generic_inputs("generic-j"))
    o = pipeline.solve(p, "solid", registry=reg)
    assert o[-1].status == "solved", o[-1].error
    sol = p.results["solid"].values

    def view(st):
        return {"inputs": p.modules["solid"].inputs, "status": st, "result": json.loads(p.results["solid"].model_dump_json())}
    real = (smod.solve, smotor.run)

    def boom(*a, **k):
        raise RuntimeError("the library must not run the solid solver")
    smod.solve, smotor.run = boom, boom
    try:
        rec = project.record(view(state.status(p, "solid", reg)))
        not_recomputed = rec is not None
    finally:
        smod.solve, smotor.run = real
    nom = sol["nominal"]
    em = export.eng_motor(sol)
    equal = (rec["stats"]["total_impulse_Ns"] == nom["total_impulse_Ns"] and rec["stats"]["burn_time_s"] == nom["burn_time_s"]
             and rec["stats"]["average_thrust_N"] == nom["average_thrust_N"] and rec["designation"] == em["designation"]
             and rec["total_mass_kg"] == em["total_mass_kg"] and rec["propellant_mass_kg"] == em["propellant_mass_kg"]
             and rec["points"][-1][0] == nom["curves"]["t_s"][-1])
    inp = copy.deepcopy(p.modules["solid"].inputs)
    inp["nozzle"]["throat_diameter_m"] *= 1.03
    p.modules["solid"] = ModuleData(inputs=inp)
    st = state.status(p, "solid", reg)
    stale = project.record(view(st))
    return {"appears": rec is not None and rec["origin"] == "project", "from_values_equal": equal, "not_recomputed": not_recomputed,
            "estimate": rec["badge"] == "ESTIMATE", "thermo_source": rec.get("thermo_source"), "designation": rec["stats"]["designation"],
            "class_units": units.motor_class(nom["total_impulse_Ns"]), "class_solver": (nom.get("class") or {}).get("letter"),
            "stale_shown": st == "stale" and stale is not None and stale["state"] == "stale",
            "absent_hidden": project.record(None) is None and project.record({"status": "unsolved", "result": None}) is None}


def m_configs() -> dict:
    import copy
    from pydantic import ValidationError
    from rocketstudio import units
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.io import eng
    from rocketstudio.motors import curve
    from rocketstudio.motors.module import MotorLibraryInputs
    reg = _registry_with_flight()
    m = eng.read((ROOT / "data/motors/generic/generic-j.eng").read_bytes())[0]
    emb = {"designation": m["designation"], "manufacturer": "Generic", "diameter_m": m["diameter_m"], "length_m": m["length_m"],
           "total_mass_kg": m["total_mass_kg"], "propellant_mass_kg": m["propellant_mass_kg"], "delays": "6-10-14", "points": m["points"],
           "origin": "generic", "licence": "app", "source": "generic J", "badge": "ESTIMATE"}

    def cfg(count=3, delay=10.0, solid=False):
        return {"motors": {"generic:generic-j": emb},
                "configurations": [{"id": "two", "name": "Two stage", "stages": [
                    {"name": "Booster", "mounts": [{"motor": "generic:generic-j", "count": count, "ejection_delay": "plugged"}]},
                    {"name": "Sustainer", "mounts": [{"motor": "project:solid" if solid else "generic:generic-j", "count": 1, "ejection_delay": delay}]}]}],
                "active": "two"}
    p = new_project("t10")
    p.modules["motor_library"] = ModuleData(inputs=cfg(delay=7.0))
    p.modules["flight"] = ModuleData(inputs={"motor": {"source": "motor_library"}})
    pipeline.solve(p, "flight", registry=reg)
    v = p.results["motor_library"].values
    b = v["configurations"][0]["stages"][0]["mounts"][0]
    single = curve.impulse(m["points"])
    warned = any("7 s is not one the motor lists" in w for w in p.results["motor_library"].warnings)
    neg = copy.deepcopy(cfg())
    neg["configurations"][0]["stages"][1]["mounts"][0]["ejection_delay"] = -1.0
    try:
        MotorLibraryInputs.model_validate(neg)
        refused = False
    except ValidationError:
        refused = True
    solved_flight = state.status(p, "flight", reg) == "solved"
    old = copy.deepcopy(p.modules["motor_library"].inputs)
    p.modules["motor_library"] = ModuleData(inputs=cfg(count=2, delay=7.0))
    dep = state.status(p, "flight", reg) == "stale" and state.status(p, "motor_library", reg) == "stale"
    p.modules["motor_library"] = ModuleData(inputs=old)
    undo = state.status(p, "flight", reg) == "solved"
    q = new_project("t10s")
    q.modules["solid"] = ModuleData(inputs=_generic_inputs("generic-h"))
    q.modules["motor_library"] = ModuleData(inputs=cfg(solid=True))
    pipeline.solve(q, "motor_library", registry=reg)
    inp = copy.deepcopy(q.modules["solid"].inputs)
    inp["nozzle"]["throat_diameter_m"] *= 1.04
    q.modules["solid"] = ModuleData(inputs=inp)
    from_solid = state.status(q, "motor_library", reg) == "stale"
    return {"one_place": "modules.motor_library.inputs.configurations",
            "cluster_impulse_rel": abs(b["total_impulse_Ns"] - 3 * single) / (3 * single),
            "cluster_class_ok": b["class"] == units.motor_class(3 * single) and b["motor_class"] == units.motor_class(single),
            "plugged_ok": b["ejection_delay"] == "plugged", "negative_delay_refused": refused, "unlisted_delay_warned": warned,
            "per_stage_ok": len(v["configurations"][0]["stages"]) == 2 and v["configurations"][0]["total_impulse_Ns"] > 0,
            "stale_dependent": solved_flight and dep, "stale_from_solid": from_solid, "undo_clears": undo,
            "flight_solver": "stand-in (T15 builds the real one); the stale graph is the real one"}


def m_classes() -> dict:
    import tempfile
    from rocketstudio import units
    from rocketstudio.motors import thrustcurve
    from rocketstudio.motors.library import COMPARE_MAX, Library, LibraryError
    from rocketstudio.net import Client, OnlineSettings, grant_for_button
    from rocketstudio.net.fixture import FixtureTransport
    tmp = Path(tempfile.mkdtemp(prefix="t10_cls_"))
    s = OnlineSettings(tmp)
    s.set_enabled(True)
    lib = Library(tmp)
    thrustcurve.run_download(lib, Client(grant_for_button("thrustcurve.download", s), transport=FixtureTransport(motors=80), min_gap_s=0.0))
    recs = lib.records()
    bad = [r["key"] for r in recs if r["stats"]["class"] != units.motor_class(r["stats"]["total_impulse_Ns"])
           or r["stats"]["designation"] != units.motor_designation(r["stats"]["total_impulse_Ns"], r["stats"]["average_thrust_N"])]
    keys = [r["key"] for r in recs]
    six = len(lib.compare(keys[:COMPARE_MAX])["series"]) == COMPARE_MAX
    try:
        lib.compare(keys[:COMPARE_MAX + 1])
        seventh = False
    except LibraryError as exc:
        seventh = exc.code == "TOO_MANY"
    return {"records": len(recs), "mismatches": len(bad), "examples": bad[:5], "implementation": "rocketstudio.units.format.motor_class",
            "overlay": {"max": COMPARE_MAX, "six_ok": six, "seventh_refused": seventh}}


def m_jobs() -> dict:
    """verify_T10 J1 through the sidecar's job system (HTTP routes, the real JobManager)."""
    import base64
    import tempfile
    import time
    sys.path.insert(0, str(ENGINE / "tests" / "unit"))
    os.environ["ROCKETSTUDIO_NET_FIXTURE"] = "seed=7,motors=400,latency=0.25"
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines
    from rocketstudio.api import t10
    tmp = Path(tempfile.mkdtemp(prefix="t10_jobs_"))
    os.environ["ROCKETSTUDIO_USER_DATA"] = str(tmp / "user")
    httpd, sc, _ = start(tmp, engines=DownEngines())
    port = httpd.server_port
    lib = t10.state(sc).library
    gen = (ROOT / "data/motors/generic/generic-h.eng").read_bytes()

    def ok(method, path, body=None):
        st, b = req(port, method, path, body)
        if st >= 300:
            raise RuntimeError(f"{method} {path}: {st} {b}")
        return b

    def wait(jid, timeout=600.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            j = ok("GET", f"/v1/jobs/{jid}")
            if j["state"] in ("done", "failed", "cancelled"):
                return j
            time.sleep(0.005)
        raise RuntimeError(f"job {jid} did not end")

    def upload(n, tag):
        uid = None
        files = [{"name": f"{tag}{i}.eng", "base64": base64.b64encode(b"; %s %d\n" % (tag.encode(), i) + gen).decode()} for i in range(n)]
        for k in range(0, n, 250):
            uid = ok("POST", "/v1/motors/upload", {"files": files[k:k + 250], **({"upload_id": uid} if uid else {})})["upload_id"]
        return uid

    def cancel_once(start_job, delay):
        before = lib.state_hash()
        jid = start_job()
        time.sleep(delay)
        t0 = time.perf_counter()
        st, _ = req(port, "DELETE", f"/v1/jobs/{jid}")
        j = wait(jid)
        ms = (time.perf_counter() - t0) * 1000.0
        return ms, j, lib.state_hash() == before and lib.staging_left() == 0

    def timed(start_job):
        jid = start_job()
        t0 = time.perf_counter()
        j = wait(jid)
        return j, time.perf_counter() - t0

    out: dict = {"through": "sidecar job system",
                 "cancel_points": "fractions 0.05 to 0.9 of the same job's finished run time, so cancels land in every phase "
                                  "(reading, staging, writing the index, the commit); T10 laptop round 1 found a UI cancel "
                                  "late in an import at 432 ms that cancels at a fixed 0.15 s never met"}
    try:
        ok("PUT", "/v1/online/settings", {"enabled": True})
        dl = lambda: ok("POST", "/v1/online/download", {"button": "thrustcurve.download"})["job_id"]          # noqa: E731
        # an upload is used up by an import that finishes, so every run gets its own (uploaded before the job starts)
        imp = lambda: ok("POST", "/v1/motors/import", {"upload_id": upload(3000, "c")})["job_id"]             # noqa: E731
        rex = lambda: ok("POST", "/v1/motors/reindex", {})["job_id"]                                          # noqa: E731
        # finished runs (they also fill the library, so the re-index has work to cancel) and their run times
        j, t_dl = timed(dl)
        out["thrustcurve.download"] = {"finished": {k: v for k, v in j.items() if k in ("state", "result")}, "run_s": t_dl}
        fin_uid = upload(3000, "f")
        j, _ = timed(lambda: ok("POST", "/v1/motors/import", {"upload_id": fin_uid})["job_id"])
        out["motors.import"] = {"finished": {k: v for k, v in j.items() if k in ("state",)}}
        # the import's own run time, measured on the files the cancels use (then removed again)
        prev = {r["key"] for r in lib.stored()}

        def undo_import():
            new = [r["key"] for r in lib.stored() if r["key"] not in prev]
            if new:
                ok("POST", "/v1/motors/remove", {"keys": new})
        j, t_imp = timed(imp)
        undo_import()
        out["motors.import"]["run_s"] = t_imp
        # round 4: the first re-index read 6,000 files cold (23.9 s) and later ones took about 2 s, so cancels
        # at fractions of the cold run came after the job had ended; the run time is the faster of two runs
        j, t_rex_cold = timed(rex)
        j2, t_rex = timed(rex)
        t_rex = min(t_rex_cold, t_rex)
        out["motors.reindex"] = {"finished": {k: v for k, v in j.items() if k in ("state", "result")}, "run_s": t_rex,
                                 "run_s_cold": t_rex_cold}
        fractions = (0.05, 0.2, 0.4, 0.6, 0.75, 0.9)
        for kind, fn, run_s in (("thrustcurve.download", dl, t_dl), ("motors.import", imp, t_imp), ("motors.reindex", rex, t_rex)):
            ms, states, unchanged, points, late = [], [], [], [], 0
            for f in fractions:
                delay = f * run_s
                for _ in range(3):
                    a, j, c = cancel_once(fn, delay)
                    if j["state"] == "cancelled":
                        break
                    late += 1                                   # it finished first: undo it, try earlier
                    if kind == "motors.import" and j["state"] == "done":
                        undo_import()
                    took = (j.get("finished") or 0) - (j.get("started") or 0)
                    # earlier, at the same fraction of the run that just finished (or 0.6 of the delay)
                    delay = min(delay * 0.6, f * took) if took > 0 else delay * 0.6
                ms.append(a)
                states.append(j["state"])
                unchanged.append(c)
                points.append(round(delay, 3))
            out[kind].update(cancel_ms=ms, cancel_after_s=points, finished_before_cancel=late,
                             ended="cancelled" if all(x == "cancelled" for x in states) else states,
                             unchanged_after_cancel=all(unchanged), staging_left=lib.staging_left())
    finally:
        stop(httpd)
        os.environ.pop("ROCKETSTUDIO_NET_FIXTURE", None)
    return out


def stage_engine() -> int:
    out: dict = {"source": SOURCE, "date": __import__("datetime").datetime.now().isoformat(timespec="seconds"), "code_hash": code_hash()}
    errors: dict = {}
    for name, fn in (("fuzz", m_fuzz), ("net", m_net), ("client", m_client), ("generic", m_generic), ("solved_motor", m_solved_motor),
                     ("configs", m_configs), ("classes", m_classes), ("jobs", m_jobs)):
        _part(name, fn, out, errors)
    out["errors"] = errors
    jdump(out, OUT / "engine.json")
    print(f"engine: {len(errors)} parts failed: {sorted(errors)}" if errors else "engine: every part measured")
    return 1 if errors else 0


# ----------------------------------------------------------------------------- library (the real download)

L1_FILES = 50


def stage_library() -> int:
    """verify_T10 L1, C1 from the cache the installed app's Download button filled (run_T10.ps1 download)."""
    import hashlib
    from rocketstudio.core.appinfo import user_data_dir
    from rocketstudio.motors import curve, thrustcurve
    from rocketstudio.motors.library import Library, parse_file
    from rocketstudio.net.fixture import LABEL
    os.environ.pop("ROCKETSTUDIO_USER_DATA", None)
    lib = Library(user_data_dir())
    man = thrustcurve.read_manifest(lib.tc_dir) or {}
    files = [e for e in man.get("files") or [] if isinstance(e, dict)]
    recs = {r["key"]: r for r in lib.stored() if r.get("origin") == "thrustcurve"}
    cached = sorted(p.name for p in (lib.tc_dir / "files").glob("*")) if lib.tc_dir and (lib.tc_dir / "files").is_dir() else []
    rows = []
    fixture = False
    for e in files:
        rec = recs.get(f"tc:{e.get('simfile_id')}") or {}
        rows.append({"simfile_id": e.get("simfile_id"), "format": e.get("format"), "licence": e.get("licence"), "data_source": e.get("data_source"),
                     "sha256": e.get("sha256"), "size": e.get("size"), "data_url": e.get("data_url"), "parse_error": e.get("parse_error"),
                     "inspector_licence": (rec.get("licence") or {}).get("class") if rec else (e.get("licence") if e.get("parse_error") else None),
                     "inspector_source": (rec.get("source") or {}).get("data_source") if rec else (e.get("data_source") if e.get("parse_error") else None)})
    ok_files = [e for e in files if not e.get("parse_error") and (e.get("tc_samples") or 0) >= 2 and e.get("file")]
    key = lambda e: hashlib.sha256(str(e["simfile_id"]).encode()).hexdigest()      # noqa: E731 - a fixed, unbiased choice
    rasp = sorted((e for e in ok_files if e["format"] == "RASP"), key=key)
    rse = sorted((e for e in ok_files if e["format"] == "RockSim"), key=key)
    pick = rasp[:L1_FILES // 2] + rse[:L1_FILES // 2]
    rest = sorted((e for e in ok_files if e not in pick), key=key)
    pick += rest[:max(0, L1_FILES - len(pick))]
    sample, perr = [], []
    for e in pick:
        data = (lib.tc_dir / "files" / e["file"]).read_bytes()
        if LABEL.encode() in data:
            fixture = True
        try:
            m = parse_file(data, e["format"])[0]
        except Exception as exc:  # noqa: BLE001
            perr.append(f"{e['simfile_id']}: {exc}")
            continue
        ours = curve.impulse(m["points"])
        tc = e.get("tc_impulse_Ns")
        cat = (e.get("catalogue") or {}).get("totImpulseNs")
        sample.append({"simfile_id": e["simfile_id"], "format": e["format"], "data_url": e.get("data_url"), "tc_samples": e.get("tc_samples"),
                       "our_impulse_Ns": ours, "tc_impulse_Ns": tc, "rel": abs(ours - tc) / tc if tc else None,
                       "catalogue_impulse_Ns": cat, "catalogue_rel": (ours - cat) / cat if cat else None, "licence": e.get("licence"),
                       "repairs": m.get("repairs") or []})
    rep = jload(LOGS / "offline" / "download_report.json") or {}
    out = {"source": SOURCE, "date": __import__("datetime").datetime.now().isoformat(timespec="seconds"), "folder": str(lib.tc_dir),
           "origin": man.get("origin"), "fixture": fixture or any(not str(e.get("data_url", "")).startswith("https://www.thrustcurve.org/") for e in files),
           "last_download_utc": man.get("last_download_utc"), "manifest": {"files": rows, "cached_files": len(cached),
                                                                           "licence_counts": man.get("licence_counts"), "source_counts": man.get("source_counts")},
           "parse_errors": perr, "parse_errors_in_cache": [r["simfile_id"] for r in rows if r["parse_error"]][:50], "sample": sample,
           "download_report": rep.get("download")}
    jdump(out, OUT / "library.json")
    worst = max((r["rel"] for r in sample if r["rel"] is not None), default=None)
    print(f"library: {len(files)} files cached ({man.get('licence_counts')}); {len(sample)} parsed, worst {worst}")
    return 0 if len(sample) >= L1_FILES and not perr else 1


# ----------------------------------------------------------------------------- installer

def stage_installer() -> int:
    """verify_T10 I1: nothing third-party in the installed app (no ThrustCurve file, cache or marker)."""
    inst = jload(ROOT / "results" / "T2" / "logs" / "installer.json") or {}
    root = Path(inst.get("install_dir") or "")
    out = {"source": SOURCE, "install_dir": str(root), "files_scanned": 0, "thrustcurve_markers": [], "cache_dirs": [], "foreign_motor_files": [],
           "generic_motor_files": [], "bundled_snapshot": None, "licence_text_dirs": []}
    # The one permitted exception (owner's decision 2026-11-28, ADR-010 amendment 2): the ThrustCurve.org snapshot shipped with
    # ThrustCurve.org's written permission, in exactly data/motors/thrustcurve, checked in full (tools/packaging/thrustcurve_bundle.py
    # --check: every file's sha256 against its licence manifest, the permission text and its hash). Anything ThrustCurve outside
    # that folder still counts below.
    SNAP = "data/motors/thrustcurve"
    if not root.is_dir():
        out["error"] = "no installed app (tools\\run_T2.ps1 -Stage installer)"
        jdump(out, OUT / "installer.json")
        return 1
    # About's licence text for the snapshot (collect_licences.py writes licenses/data/thrustcurve/LICENSE.txt): not a cache, but
    # only that one file, and only beside a snapshot that passes its check; otherwise it counts as a ThrustCurve cache folder
    LICENCE_DIR = "licenses/data/thrustcurve"
    licence_dirs: list[str] = []
    from rocketstudio.motors.thrustcurve import MANIFEST_SCHEMA
    from rocketstudio.net.fixture import LABEL
    for f in root.rglob("*"):
        rel = f.relative_to(root).as_posix()
        if rel.endswith("/" + SNAP) and f.is_dir():
            sys.path.insert(0, str(ROOT / "tools" / "packaging"))
            import thrustcurve_bundle
            try:
                chk = thrustcurve_bundle.check(f)
            except (OSError, ValueError) as exc:
                chk = {"ok": False, "problems": [f"unreadable: {exc}"]}
            out["bundled_snapshot"] = {"dir": rel, **chk}
            continue
        if "/" + SNAP + "/" in rel:
            out["files_scanned"] += 1
            continue
        if f.is_dir():
            if rel.lower().endswith("cache/thrustcurve") or rel.lower().endswith("/thrustcurve"):
                (licence_dirs if rel == LICENCE_DIR else out["cache_dirs"]).append(rel)
            continue
        out["files_scanned"] += 1
        suf = f.suffix.lower()
        if suf in (".eng", ".rse"):
            (out["generic_motor_files"] if "data/motors/generic/" in rel else out["foreign_motor_files"]).append(rel)
        if suf in (".json", ".eng", ".rse", ".csv", ".txt") and f.stat().st_size < 20_000_000:
            text = f.read_text(encoding="utf-8", errors="replace")
            if MANIFEST_SCHEMA in text or LABEL in text or "thrustcurve.org/simfiles" in text:
                out["thrustcurve_markers"].append(rel)
    snap_ok = bool(out["bundled_snapshot"] and out["bundled_snapshot"].get("ok") is True)
    for rel in licence_dirs:
        names = sorted(x.name for x in (root / rel).iterdir())
        text = (root / rel / "LICENSE.txt").read_text(encoding="utf-8", errors="replace") if names == ["LICENSE.txt"] else ""
        if snap_ok and names == ["LICENSE.txt"] and "ThrustCurve.org" in text and "permission" in text:
            out["licence_text_dirs"].append(rel)
        else:
            out["cache_dirs"].append(rel)
    jdump(out, OUT / "installer.json")
    print(f"installer: {out['files_scanned']} files; markers {out['thrustcurve_markers'][:3]}; foreign motor files {out['foreign_motor_files'][:3]}")
    return 0 if not (out["thrustcurve_markers"] or out["cache_dirs"] or out["foreign_motor_files"]) else 1


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    import subprocess
    h = code_hash()
    m = {"task": "T10", "source": SOURCE, "code_hash": h, "date": __import__("datetime").datetime.now().isoformat(timespec="seconds")}
    for name in ("engine.json", "library.json", "installer.json", "ui/e2e.json"):
        d = jload(OUT / name) or {}
        m[name] = {"source": d.get("source"), "date": d.get("date"), "code_hash": d.get("code_hash")}
    jdump(m, OUT / "metrics.json")
    py = os.environ.get("ROCKET_PYTHON") or sys.executable
    p = subprocess.run([py, "-I", str(ROOT / "tools" / "verify_T10.py")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [f"# T10 results ({SOURCE}, {m['date']})", "", f"code hash {h[:12]}", "", "| Check | Result |", "|---|---|"]
    for ln in p.stdout.splitlines():
        if ln.startswith("[PASS]") or ln.startswith("[FAIL]"):
            res, rest = ln[1:5], ln[7:]
            lines.append(f"| {rest.replace('|', '/')} | {res} |")
    lines += ["", (p.stdout.strip().splitlines() or ["verify_T10: not run"])[-1]]
    (OUT / "summary.md").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
    print("\n".join(lines))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "library": stage_library, "installer": stage_installer, "report": stage_report}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in STAGES:
        print(f"usage: run_T10.py {{{'|'.join(STAGES)}}}")
        return 2
    return STAGES[argv[1]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
