"""List every module the sidecar's engines import (T2, ADR-007), for PyInstaller's hidden imports.

Runs in the T2 build venv: imports the server, warms both engines in this one process, runs both
T2 cases (so lazy imports inside RocketPy, SciPy and matplotlib happen too), then writes
sys.modules and the development-mode results.
Usage: python tools/packaging/probe_imports.py <out.json>
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("CEA_SKIP_INIT", "1")


def main(out: Path) -> int:
    t = time.perf_counter()
    from rocketstudio.api import main as _main, selfcheck as _sc, server as _srv  # noqa: F401
    from rocketstudio.api.worker import SMOKE_CASE, FlightHandler, ThermoHandler
    th, fl = ThermoHandler(), FlightHandler()
    th_info, fl_info = th.warm(), fl.warm()
    thermo = th.op_rocket(dict(SMOKE_CASE, fresh=True))
    flight = fl.op_calisto_example({})
    # T6: the project, unit, job and WebSocket routes and the pipeline op of the thermo worker
    # (pydantic, sqlite3, the module registry and its providers), exercised once each.
    import tempfile
    from rocketstudio.api import session as _sess, ui_routes as _ui, ws as _ws  # noqa: F401
    from rocketstudio.api.worker import pipeline_solve
    _sess.ProjectSession().demo()
    _ui.units_format({"items": [{"value": 1.0, "kind": "pressure"}]})
    _ui.units_parse({"text": "4 in", "quantity": "length"})
    _ui.credibility_methods()
    doc = (ROOT / "engine" / "tests" / "data" / "projects" / "p2_thermo_inputs.rocketstudio").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as td:
        solved = pipeline_solve({"document": doc, "module": "thermo", "store": str(Path(td) / "runs.sqlite")}, None)
    if not solved["outcomes"] or solved["outcomes"][-1]["status"] != "solved":
        raise SystemExit(f"probe: pipeline solve failed: {solved['outcomes']}")
    # T17 (ADR-017): the report engine, imported lazily by the report routes: one small PDF so reportlab's modules (and its
    # licence) are in the bundle's list
    from rocketstudio.reports import doc as _rdoc, pdf as _rpdf
    _d = _rdoc.Document(kind="probe", title="probe", subtitle="", fmt=_rdoc.Formatter({}))
    _d.section("probe", "Probe").para("packaging probe")
    _pdf_bytes, _pages = _rpdf.write(_d)
    if not _pdf_bytes.startswith(b"%PDF") or _pages != 1:
        raise SystemExit("probe: the report engine did not write a PDF")
    # T18 (I2): every third-party library the engine code imports anywhere (lazy imports included) is imported here too, so the
    # bundle cannot miss one; a solid-motor solve and an .ric read exercise scikit-fmm and PyYAML, the warm-up module its list
    import importlib
    sys.path.insert(0, str(ROOT / "tools" / "packaging"))
    from runtime_imports import scan
    not_importable = []
    for name in scan():
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - recorded; the spec stops the build on it
            not_importable.append(f"{name}: {type(exc).__name__}: {exc}")
    from rocketstudio.solid import motor as _sm, view as _sv  # noqa: F401
    from rocketstudio.api import warmup as _wu  # noqa: F401
    for name in _wu.IMPORTS:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001
            not_importable.append(f"{name}: {type(exc).__name__}: {exc}")
    # T19 (ADR-019): CoolProp (N2O properties) is imported lazily by the hybrid engine: one saturation state and one short hybrid
    # burn on the shipped grids so its modules and licence are in the bundle's lists; a failure is recorded and stops the spec
    try:
        import CoolProp.CoolProp as _CP
        _p = _CP.PropsSI("P", "T", 293.15, "Q", 0, "NitrousOxide")
        if not 5.0e6 < _p < 5.2e6:
            raise RuntimeError(f"N2O vapour pressure at 293.15 K = {_p} Pa")
        from rocketstudio.hybrid import golden as _hg, module as _hm
        _d = _hg.demo_motor("n2o_blowdown")
        _d["feed"]["tank"]["volume_m3"] = 0.001
        _hm.run_simulate(_d, {"dt_s": 0.005})
    except Exception as exc:  # noqa: BLE001
        not_importable.append(f"CoolProp/hybrid: {type(exc).__name__}: {exc}")
    # T20 (ADR-020): the Test Data module's filter, fit and interval use scipy.signal, scipy.optimize and scipy.stats: one small
    # reduction and one calibration so those modules are in the bundle; a failure is recorded and stops the spec
    try:
        from rocketstudio.testdata import calibrate as _tc, process as _tp, synth as _ts
        _rec, _tr = _ts.solid_record(noise=0.005, seed=1)
        _pp = _tp.prepare(_rec, {})
        _tc.calibrate(_pp, "solid_bates", _tr["fixed"])
    except Exception as exc:  # noqa: BLE001
        not_importable.append(f"testdata: {type(exc).__name__}: {exc}")
    # T21 (ADR-021): the Monte Carlo's designs use scipy.special and scipy.stats: a small correlated Latin hypercube and a Sobol
    # estimate, and the erosion modules imported; a failure is recorded and stops the spec
    try:
        from rocketstudio.api import t21 as _at  # noqa: F401
        from rocketstudio.mc import autostop as _ma, design as _md, params as _mp, propulsion as _mr, sobol as _ms  # noqa: F401
        _rw = _mp.resolve({"structure_mass": {"on": True, "sd": 0.02}, "structure_cg": {"on": True, "sd": 0.003}}, {})
        _md.matrix(_rw, 42, 16, 1, ["d"], sampling_kind="lhs", corr={"ids": ["structure_mass", "structure_cg"], "matrix": [[1.0, 0.5], [0.5, 1.0]]})
        _ms.ishigami_run(64, 1, bootstrap=20)
        from rocketstudio.solid import erosion as _se  # noqa: F401
        from rocketstudio.testdata import erosion as _te  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        not_importable.append(f"mc advanced/erosion: {type(exc).__name__}: {exc}")
    # T30a (ADR-035): the bench reads the list of ports and opens one with pySerial, both imported when they are needed; and a test needs
    # its modules, which the bench's process loads by name. A failure is recorded and stops the spec
    try:
        from rocketstudio.api import t30a as _bt  # noqa: F401
        from rocketstudio.bench import compare as _bc, example as _be, mavlink as _bm, players as _bp, ports as _bo, runner as _br, text as _bx, trace as _bz  # noqa: F401
        import serial as _ser  # noqa: F401
        _bo.listed()
    except Exception as exc:  # noqa: BLE001
        not_importable.append(f"bench/pyserial: {type(exc).__name__}: {exc}")
    from rocketstudio import examples as _ex  # noqa: F401
    from rocketstudio.help import validation as _hv, licences as _hl  # noqa: F401
    _hv.page()
    mods = sorted(m for m in sys.modules if m and not m.startswith("rocketstudio.tests"))
    doc = {"python": sys.version.split()[0], "seconds": time.perf_counter() - t,
           "modules": mods, "not_importable": not_importable, "thermo_info": th_info, "flight_info": fl_info,
           "thermo_summary": thermo["summary"], "flight_result": flight}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1, default=str) + "\n", encoding="utf-8")
    slim = {k: v for k, v in doc.items() if k != "modules"}
    slim["module_count"] = len(mods)
    slim["lgpl_simplekml_imported"] = "simplekml" in mods
    logs = ROOT / "results" / "T2" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "probe_results.json").write_text(json.dumps(slim, indent=1, default=str) + "\n", encoding="utf-8")
    # T18 (verify_T18 I2): the full module list of the probe, beside its results
    (logs / "probe_modules.json").write_text(json.dumps({"python": doc["python"], "modules": mods, "not_importable": not_importable},
                                                        indent=1) + "\n", encoding="utf-8")
    print(f"{len(mods)} modules; thermo Tc {thermo['summary']['Tc_K']:.3f} K; "
          f"flight apogee {flight['apogee_m']:.1f} m AGL, max speed {flight['max_speed_m_s']:.1f} m/s; "
          f"RocketPy {fl_info.get('rocketpy')}, netCDF selftest {fl_info.get('netcdf_selftest')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "T2" / "probe_modules.json"))
