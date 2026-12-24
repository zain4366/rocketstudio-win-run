"""run_T13: Rocket Designer measurements (T13). Called by tools/run_T13.ps1, one stage at a time.

Stages
  env      versions of the engine venv                                             -> results/T13/env.json
  engine   every engine measurement verify_T13 reads: live numbers vs the engine functions called directly,
           quick mode, 2-D scene vs the model, edit commands and refusals, drag coalescing, palette reasons,
           100-step undo/redo through the session (saved files compared byte for byte), carry-overs (providers,
           pipeline, CLI, routes, mounts, .ork motors)                              -> results/T13/engine.json
  bundle   the built sidecar on this computer (build/T2/sidecar/rocketstudio-sidecar, as tools/run_T2.ps1 builds it):
           the parts snapshot (every file of its manifest, SHA-256), its LICENSE and SNAPSHOT.md, materials.json
                                                                                   -> results/T13/bundle.json
  report   metrics (code hash) and a summary                                       -> results/T13/metrics.json, summary.md

Every result file says where it was measured: "laptop" only when ROCKET_T13_SOURCE says so (run_T13.ps1 sets it); any
other source is a dry run and never counts.

Usage:  python tools/run_T13.py <stage> [--bundle-dir DIR]
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T13"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests" / "unit"))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T13_SOURCE", "cloud-dry-run")

# Everything T13's measured numbers depend on (verify_T13 H1). The page timings depend on the whole shell, so
# every UI file is in; the engine side on design, aero, the 3-DOF, the session (undo), the routes and the CLI.
HASHED = ["engine/rocketstudio/design/*.py", "engine/rocketstudio/aero/*.py", "engine/rocketstudio/flight/fast3dof.py",
          "engine/rocketstudio/flight/atmosphere.py", "engine/rocketstudio/motors/module.py", "engine/rocketstudio/motors/curve.py",
          "engine/rocketstudio/core/*.py", "engine/rocketstudio/api/*.py", "engine/rocketstudio/cli/*.py",
          "engine/rocketstudio/io/project_file.py", "engine/tests/unit/test_design_*.py", "engine/tests/unit/test_api_design*.py",
          "engine/tests/unit/t13_helpers.py",
          "app/sidecar/rocketstudio-sidecar.spec", "app/ui/shell/index.html", "app/ui/shell/js/*.js", "app/ui/shell/js/*/*.js",
          "app/ui/shell/css/*.css", "data/materials.json", "data/parts/openrocket-database/manifest.json",
          "tools/run_T13.py", "tools/t13/*.cjs", "tools/t13/*.json"]


def code_hash() -> str:
    """Hash of everything T13's measured numbers depend on (verify_T13 H1). POSIX path order, LF."""
    files = sorted({f for p in HASHED for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def jload(p: Path):
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):
        return _clean(o.item())
    return o


def jdump(obj, p: Path) -> None:
    from run_T11 import redact
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(_clean(obj)), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def now() -> str:
    return __import__("datetime").datetime.now().isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- env

def stage_env() -> int:
    from importlib.metadata import version
    vs = {}
    for d in ("numpy", "scipy", "pydantic", "pytest"):
        try:
            vs[d] = version(d)
        except Exception:  # noqa: BLE001
            vs[d] = None
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(), "versions": vs, "date": now()}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


# ----------------------------------------------------------------------------- engine

def _live_cases() -> dict:
    """verify_T13 L1: the live service vs the engine functions called directly, three rockets and quick mode."""
    from rocketstudio.design import edit, live, mounts
    from rocketstudio.flight.fast3dof import Fast3DofInput, simulate
    from t13_helpers import big, live_values, ml_inputs, reference_live, rel, two_stage
    cases = []
    for name, make, keys in (("starter (generic H)", edit.starter, ("generic-h",)), ("two stage, no motor", two_stage, None),
                             ("200 components (generic H + J)", big, ("generic-h", "generic-j"))):
        d = make()
        ml = mounts.solved_configurations(ml_inputs(d, keys)) if keys else None
        live.compute(d, ml)                                         # first call imports and warms; the timed one follows
        t0 = time.perf_counter()
        r = live.compute(d, ml)
        ms = (time.perf_counter() - t0) * 1000.0
        ref = reference_live(d, ml)
        got = live_values(r)
        errs = {k: rel(got[k], ref[k]) for k in got}
        cases.append({"name": name, "components": sum(1 for _ in _walk(d["rocket"])) - 1 - _stages(d), "with_motors": bool(keys),
                      "rel_err": errs, "attitude": (r.get("apogee") or {}).get("attitude", "velocity"), "ms": ms,
                      "timing_ms": r.get("timing_ms"), "live": got, "ref": ref})
        print(f"L1 {name}: worst rel {max((v for v in errs.values() if v is not None), default=0):.2e}, {ms:.1f} ms")
    d = edit.starter()
    d["quick"] = {"enabled": True, "mass_kg": 0.9, "diameter_m": 0.06, "cd": 0.45}
    ml = mounts.solved_configurations(ml_inputs(d))
    r = live.compute(d, ml)
    m = ml["configurations"][0]["stages"][0]["mounts"][0]
    th = m["thrust_curve"]
    inp = Fast3DofInput(dry_mass_kg=0.9 + m["total_mass_kg"] - m["propellant_mass_kg"], propellant_mass_kg=m["propellant_mass_kg"],
                        thrust_time_s=[p[0] for p in th], thrust_N=[p[1] for p in th], reference_area_m2=math.pi * 0.06 ** 2 / 4,
                        cd_mach=[0.0, 5.0], cd_power_off=[0.45, 0.45], cd_power_on=[0.45, 0.45], rail_length_m=1.0, inclination_deg=90.0,
                        heading_deg=0.0, elevation_m=0.0, attitude="velocity")
    quick = {"stability": r["margin_cal"], "apogee_rel_err": rel(r["apogee"]["apogee_m"], simulate(inp).apogee_agl_m), "mode": r["mode"]}
    print(f"L1 quick: stability {quick['stability']}, apogee rel {quick['apogee_rel_err']:.1e}")
    return {"cases": cases, "quick": quick}


def _walk(c):
    yield c
    for k in c.get("children") or []:
        yield from _walk(k)


def _stages(d) -> int:
    return sum(1 for c in _walk(d["rocket"]) if c["type"] == "stage")


def _scene() -> dict:
    from rocketstudio.design import edit, scene
    from t13_helpers import big, two_stage
    from test_design_scene_t13 import compare
    out = []
    for name, make in (("starter", edit.starter), ("two stage", two_stage), ("200 components", big)):
        d = make()
        n, worst = compare(d)
        s = scene.build(d)
        out.append({"name": name, "checked": n, "max_err_m": worst, "items": {"side": len(s["side"]), "back": len(s["back"])}})
        print(f"V1 {name}: {n} dimensions, worst {worst:.1e} m")
    return {"cases": out}


def _edits() -> dict:
    from rocketstudio.api.session import ProjectSession
    from rocketstudio.design import edit, model
    from test_design_edit_t13 import KINDS, _cmd
    from t13_helpers import _ids
    d = edit.starter()
    ok, fails = [], []
    for k in KINDS:
        try:
            snap = json.dumps(d)
            new, _ = edit.apply(d, _cmd(d, k))
            s = ProjectSession()
            s.set_inputs("design", inputs=d)
            a = s.document()
            s.set_inputs("design", inputs=new)
            changed = s.document() != a
            s.undo()
            (ok if (changed and s.document() == a and json.dumps(d) == snap) else fails).append(k)
        except Exception as exc:  # noqa: BLE001
            fails.append(f"{k}: {exc}")
    tube, mount, fins = _ids(d, "body_tube")[0], _ids(d, "inner_tube")[0], _ids(d, "trapezoid_fins")[0]
    refusals_ok = True
    for cmd in ({"op": "move", "ids": [tube], "parent": mount}, {"op": "add", "type": "parachute"}, {"op": "delete", "ids": [d["rocket"]["id"]]},
                {"op": "set", "ids": [tube], "path": "length_m", "value": -1.0}, {"op": "move", "ids": [fins], "parent": d["rocket"]["id"]}):
        snap = json.dumps(d)
        try:
            edit.apply(d, cmd)
            refusals_ok = False
        except edit.EditError as exc:
            refusals_ok &= bool(exc.message) and bool(exc.why or exc.fix) and json.dumps(d) == snap
    d2, _ = edit.apply(d, {"op": "lock", "ids": [fins], "value": True})
    locked = True
    for cmd in ({"op": "set", "ids": [fins], "path": "span_m", "value": 0.1}, {"op": "delete", "ids": [fins]}):
        try:
            edit.apply(d2, cmd)
            locked = False
        except edit.EditError as exc:
            locked &= exc.code == "LOCKED"
    s = ProjectSession()
    s.set_inputs("design", inputs=d)
    n0 = s.status()["undo"]
    cur = d
    steps = 40
    for j in range(steps):
        cur, _ = edit.apply(cur, {"op": "set", "ids": [fins], "path": "span_m", "value": 0.08 + 0.001 * j})
        s.set_inputs("design", inputs=cur, coalesce="drag")
    drag_undo = s.status()["undo"] - n0
    checked, missing = 0, []
    empty = edit.starter("empty")
    for design, sel in ((None, None), (empty, None), (d, None), (d, d["rocket"]["id"]), (d, tube), (d, fins), (d, _ids(d, "parachute")[0]),
                        (d, mount)):
        for b in edit.palette(design, sel):
            checked += 1
            if not b["enabled"] and not b["reason"]:
                missing.append(f"{b['key']} with {sel}")
    print(f"E1 {len(ok)} kinds round-trip, failures {fails}; refusals {refusals_ok}; locked {locked}; drag {steps} -> {drag_undo} step")
    return {"roundtrip_ok": ok, "roundtrip_failures": fails, "refusals_ok": refusals_ok, "locked_refused": locked, "drag_steps": steps,
            "drag_undo_steps": drag_undo, "palette": {"checked": checked, "disabled_without_reason": missing}}


def _undo_file() -> dict:
    """verify_T13 R1 (engine): 100 steps of every kind through the session, files saved and compared byte for byte."""
    from rocketstudio.api.session import ProjectSession
    from rocketstudio.design import edit
    from t13_helpers import ml_inputs
    from test_design_edit_t13 import run_steps
    d = edit.starter()
    s = ProjectSession()
    s.set_inputs("design", inputs=d)
    s.set_inputs("motor_library", inputs=ml_inputs(d))
    with tempfile.TemporaryDirectory(prefix="t13_undo_") as td:
        def save(n: str) -> bytes:
            p = Path(td) / f"{n}.rocketstudio"
            s.save(str(p))
            return p.read_bytes()
        a = save("A")
        s._undo.clear()
        kinds = run_steps(s, d, 100)
        steps = s.status()["undo"]
        b = save("B")
        for _ in range(100):
            s.undo()
        c = save("C")
        for _ in range(100):
            s.redo()
        dd = save("D")
    out = {"steps": steps, "kinds": sorted(set(kinds)), "b_differs": a != b, "a_equals_c": a == c, "b_equals_d": b == dd,
           "bytes": {"A": len(a), "B": len(b)}}
    print(f"R1 engine: {steps} steps; A==C {out['a_equals_c']}, B==D {out['b_equals_d']}")
    return out


def _carry() -> dict:
    import base64
    from pydantic import BaseModel
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import PROVIDERS, Registry
    from rocketstudio.core.schema import ModuleData, new_project
    from rocketstudio.design import edit, mounts
    from t13_helpers import ml_inputs
    reg = Registry.default()
    prov = {}
    for p, mid in (("rocketstudio.design.module", "design"), ("rocketstudio.aero.module", "aero")):
        im = reg.get(mid).input_model
        prov[p] = {"in_providers": p in PROVIDERS, "input_model": getattr(im, "__name__", None),
                   "input_model_is_pydantic": p in PROVIDERS and isinstance(im, type) and issubclass(im, BaseModel)}
    proj = new_project("t13 carry")
    d = edit.starter()
    proj.modules["motor_library"] = ModuleData(inputs=ml_inputs(d))
    proj.modules["design"] = ModuleData(inputs=d)
    proj.modules["aero"] = ModuleData(inputs={})
    pipeline.solve(proj, "aero", registry=reg)
    solved = sorted(m for m in ("design", "aero") if m in proj.results and proj.results[m].status == "solved")
    # CLI design import and mass on our own .ork (engine/tests: no OpenRocket example file)
    from test_api_design_t13 import GEN_XML
    from test_design_ork_presets import ork_bytes
    cli = {}
    with tempfile.TemporaryDirectory(prefix="t13_cli_") as td:
        ork = Path(td) / "ours.ork"
        ork.write_bytes(ork_bytes(GEN_XML))
        projp = Path(td) / "p.rocketstudio"
        env = dict(os.environ, PYTHONPATH=str(ENGINE), ROCKETSTUDIO_USER_DATA=str(Path(td) / "user"))
        a = subprocess.run([sys.executable, "-m", "rocketstudio", "design", "import", str(ork), "--project", str(projp), "--json"],
                           capture_output=True, text=True, env=env, encoding="utf-8", errors="replace")
        b = subprocess.run([sys.executable, "-m", "rocketstudio", "design", "mass", str(projp), "--json"], capture_output=True, text=True,
                           env=env, encoding="utf-8", errors="replace")
        cli = {"import_rc": a.returncode, "mass_rc": b.returncode, "import_stderr": a.stderr[-300:], "mass_stderr": b.stderr[-300:]}
        if b.returncode == 0:
            from rocketstudio.design.cli import mass_report
            got = json.loads(b.stdout)
            ref = mass_report(projp)
            key = "launch" if "launch" in ref else "structure"
            cli["mass_rel_err"] = abs(got[key]["mass_kg"] - ref[key]["mass_kg"]) / ref[key]["mass_kg"]
            cli["with_motor"] = key == "launch"
        # routes and the .ork import through an in-process sidecar
        from t6_helpers import req, start, stop
        from t7_helpers import DownEngines
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(Path(td) / "user2")
        httpd, sc, _ = start(Path(td), engines=DownEngines())
        try:
            port = httpd.server_port
            req(port, "POST", "/v1/project/new", {"name": "t13"})
            routes = {}
            st, s = req(port, "POST", "/v1/design/new", {"kind": "starter"})
            routes["/v1/design/new"] = st
            routes["/v1/design/state"] = req(port, "GET", "/v1/design/state")[0]
            tube = s["design"]["rocket"]["children"][0]["children"][1]["id"]
            routes["/v1/design/edit"] = req(port, "POST", "/v1/design/edit", {"command": {"op": "set", "ids": [tube], "path": "length_m", "value": 0.9},
                                                                               "live": True, "scene": "diff"})[0]
            routes["/v1/design/live"] = req(port, "POST", "/v1/design/live", {})[0]
            routes["/v1/design/scene"] = req(port, "POST", "/v1/design/scene", {})[0]
            routes["/v1/design/palette"] = req(port, "POST", "/v1/design/palette", {"selected": tube})[0]
            st, imp = req(port, "POST", "/v1/design/import", {"name": "ours.ork", "base64": base64.b64encode(ork_bytes(GEN_XML)).decode()})
            routes["/v1/design/import"] = st
            linked = [m for m in (imp or {}).get("mounts") or [] if m.get("motor")]
            expected = 1                                         # GEN-H is in the library (generic); Estes B6 of the other configuration is not
            ork_motors = {"expected": expected, "resolved": len(linked), "unresolved": (imp or {}).get("import", {}).get("unresolved_motors")}
        finally:
            stop(httpd)
    d = edit.starter()
    ok_link = mounts.link(d, mounts.solved_configurations(ml_inputs(d)))
    bad = mounts.link(d, mounts.solved_configurations(ml_inputs(d, names=["no-such-part"])))
    mount_link = {"linked": bool(ok_link["motors"]) and not ok_link["warnings"],
                  "unknown_warned": not bad["motors"] and any("no-such-part" in w for w in bad["warnings"])}
    out = {"providers": prov, "pipeline_solved": solved, "cli": cli, "routes_ok": sorted(k for k, v in routes.items() if v == 200),
           "routes": routes, "mount_link": mount_link, "ork_motors": ork_motors}
    print(f"M1 providers {prov}; solved {solved}; cli {cli.get('import_rc')}/{cli.get('mass_rc')}; routes {routes}; ork {ork_motors}")
    return out


def stage_engine() -> int:
    t0 = time.perf_counter()
    res = {"source": SOURCE, "date": now(), "code_hash": code_hash()}
    for key, fn in (("live", _live_cases), ("scene", _scene), ("edits", _edits), ("undo_file", _undo_file), ("carry", _carry)):
        try:
            res[key] = fn()
        except Exception as exc:  # noqa: BLE001 - a failing part is recorded, the others still run (verify judges)
            import traceback
            res[key] = {"error": f"{type(exc).__name__}: {exc}"}
            print(f"{key}: ERROR {exc}\n{traceback.format_exc()}")
    res["seconds"] = time.perf_counter() - t0
    jdump(res, OUT / "engine.json")
    print(f"engine.json written ({res['seconds']:.1f} s)")
    return 0


# ----------------------------------------------------------------------------- bundle

def stage_bundle(bundle_dir: str | None = None) -> int:
    """verify_T13 B1: the built sidecar holds the parts snapshot (every manifest file, SHA-256), its LICENSE and
    SNAPSHOT.md, and materials.json equal to the repository's."""
    cands = [Path(bundle_dir)] if bundle_dir else [ROOT / "build" / "T2" / "sidecar" / "rocketstudio-sidecar"]
    base = next((c for c in cands if c.is_dir()), None)
    out = {"source": SOURCE, "date": now(), "code_hash": code_hash(), "bundle_dir": str(base) if base else None}
    if base is None:
        out["error"] = f"no built sidecar at {', '.join(str(c) for c in cands)} (tools\\run_T2.ps1 -Stage sidecar builds it)"
        jdump(out, OUT / "bundle.json")
        print(out["error"])
        return 1
    data = next((p for p in (base / "_internal" / "data", base / "data") if p.is_dir()), None)
    snap = (data / "parts" / "openrocket-database") if data else None
    man = json.loads((ROOT / "data/parts/openrocket-database/manifest.json").read_text(encoding="utf-8"))
    files = man.get("files") or {}
    if isinstance(files, list):
        files = {f["path"]: f["sha256"] for f in files}
    missing, mismatch = [], []
    for rel_, sha in files.items():
        p = snap / rel_ if snap else None
        if p is None or not p.is_file():
            missing.append(rel_)
        elif hashlib.sha256(p.read_bytes()).hexdigest() != sha:
            mismatch.append(rel_)
    lic = (snap / "LICENSE") if snap else None
    mat = (data / "materials.json") if data else None
    out.update({"data_dir": str(data) if data else None, "snapshot_files": len(files) - len(missing), "manifest_files": len(files),
                "snapshot_missing": missing, "snapshot_mismatch": mismatch,
                "licence_apache": bool(lic and lic.is_file() and "Apache License" in lic.read_text(encoding="utf-8", errors="replace")),
                "snapshot_md": bool(snap and (snap / "SNAPSHOT.md").is_file()),
                "materials_equal": bool(mat and mat.is_file() and mat.read_bytes().replace(b"\r\n", b"\n") ==
                                        (ROOT / "data" / "materials.json").read_bytes().replace(b"\r\n", b"\n"))})
    jdump(out, OUT / "bundle.json")
    print(json.dumps({k: v for k, v in out.items() if k not in ("snapshot_missing", "snapshot_mismatch")}, indent=1))
    return 0


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    from run_T11 import redact
    h = code_hash()
    m = {"task": "T13", "source": SOURCE, "code_hash": h, "date": now()}
    for name in ("engine.json", "bundle.json", "ui/e2e.json"):
        d = jload(OUT / name) or {}
        m[name] = {"source": d.get("source"), "date": d.get("date"), "code_hash": d.get("code_hash")}
    jdump(m, OUT / "metrics.json")
    py = os.environ.get("ROCKET_PYTHON") or sys.executable
    p = subprocess.run([py, "-I", str(ROOT / "tools" / "verify_T13.py")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [f"# T13 results ({SOURCE}, {m['date']})", "", f"code hash {h[:12]}", "", "| Check | Result |", "|---|---|"]
    for ln in p.stdout.splitlines():
        if ln.startswith("[PASS]") or ln.startswith("[FAIL]"):
            res, rest = ln[1:5], ln[7:]
            lines.append(f"| {rest.replace('|', '/')} | {res} |")
    lines += ["", (p.stdout.strip().splitlines() or ["verify_T13: not run"])[-1]]
    (OUT / "summary.md").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
    print("\n".join(lines))
    return 0


STAGES = {"env": stage_env, "engine": stage_engine, "bundle": stage_bundle, "report": stage_report}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in STAGES:
        print(f"usage: run_T13.py {{{'|'.join(STAGES)}}} [--bundle-dir DIR]")
        return 2
    if argv[0] == "bundle":
        bd = argv[argv.index("--bundle-dir") + 1] if "--bundle-dir" in argv else None
        return stage_bundle(bd)
    return STAGES[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
