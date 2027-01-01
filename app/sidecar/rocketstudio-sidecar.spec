# -*- mode: python -*-
# PyInstaller spec for the onedir sidecar (ADR-007). Built by tools\run_T2.ps1 -Stage sidecar in
# D:\rocket\venv-t2 after tools/packaging/probe_imports.py has listed every module the two engines
# import (including RocketPy's and SciPy's lazy imports), so nothing is found missing at run time.
import json
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

HERE = Path(SPECPATH).resolve()          # app/sidecar
ROOT = HERE.parents[1]
ENGINE = ROOT / "engine"
PROBE = Path(os.environ.get("RS_PROBE_JSON", ROOT / "build" / "T2" / "probe_modules.json"))
if not PROBE.is_file():
    raise SystemExit(f"{PROBE} missing: run tools/packaging/probe_imports.py first")
probe = json.loads(PROBE.read_text(encoding="utf-8"))

# --- T18 (I2): every third-party library the engine imports at run time must be in the probe (T17 laptop run 1 shipped a sidecar
# without reportlab). tools/packaging/runtime_imports.py scans engine/rocketstudio; one missing stops the build here.
sys.path.insert(0, str(ROOT / "tools" / "packaging"))
import runtime_imports  # noqa: E402
_rt = runtime_imports.check(probe["modules"])
_rt["not_importable_in_probe"] = probe.get("not_importable") or []
(ROOT / "results" / "T2" / "logs").mkdir(parents=True, exist_ok=True)
(ROOT / "results" / "T2" / "logs" / "spec_runtime_imports.json").write_text(json.dumps(_rt, indent=1) + "\n", encoding="utf-8")
if _rt["missing"] or _rt["not_importable_in_probe"]:
    raise SystemExit(f"rocketstudio spec: runtime imports missing from the probe: {_rt['missing']} {_rt['not_importable_in_probe']}")
print(f"rocketstudio spec: {len(_rt['runtime_imports'])} runtime imports, all in the probe")

# --- NASA CEA 3.3.4 (ADR-002 Consequences; results/T1/env.json) ---------------------------------
os.environ.setdefault("CEA_SKIP_INIT", "1")
import cea  # noqa: E402  (only to find its folder; data is not loaded)

cea_pkg = Path(cea.__file__).resolve().parent
site = cea_pkg.parent
binaries = []
for f in sorted(f for ext in ("*.pyd", "*.dll", "*.so", "*.dylib") for f in (cea_pkg / "lib").glob(ext)):
    binaries.append((str(f), "cea/lib"))
# delvewheel copy of the Fortran library with a hashed name; cea/__init__ adds ../cea.libs to the
# DLL search path, so it must sit beside the cea folder
for f in sorted((site / "cea.libs").glob("*.dll")):
    binaries.append((str(f), "cea.libs"))
# macOS (T32a): the wheel keeps its Fortran runtime inside the package, where the library looks for it
for f in sorted((cea_pkg / ".dylibs").glob("*.dylib")):
    binaries.append((str(f), "cea/.dylibs"))
if not any("cea/lib" == dst for _, dst in binaries):
    raise SystemExit(f"rocketstudio spec: no library of NASA CEA in {cea_pkg / 'lib'}")
datas = [(str(cea_pkg / "data" / "thermo.lib"), "cea/data"),
         (str(cea_pkg / "data" / "trans.lib"), "cea/data")]

# --- our files ----------------------------------------------------------------------------------
# UI (T6): every file of app/ui/shell except the chart benchmark page and the two benchmark-only
# libraries (ADR-008: they are measured from the repo with ROCKETSTUDIO_UI_DIR, never shipped).
UI_SRC = ROOT / "app" / "ui" / "shell"
UI_SKIP = ("bench/", "vendor/echarts/")     # Plotly ships since T7 (heat map, ADR-008)
for f in sorted(UI_SRC.rglob("*")):
    rel = f.relative_to(UI_SRC).as_posix()
    if f.is_file() and not rel.startswith(UI_SKIP) and "__pycache__" not in rel:
        datas.append((str(f), str(Path("ui") / Path(rel).parent)))
datas += [(str(ROOT / "shared" / "constants.json"), "shared"),
          (str(ROOT / "data" / "propellants"), "data/propellants"),
          # T6 (T5 carry-over): credibility data for the verification badges (HLP-07, PLAN 8.13)
          (str(ROOT / "data" / "credibility" / "methods.json"), "data/credibility"),
          # T9: Rao bell angles (Sutton and Biblarz Table 3-4) for the nozzle contour (NOZ-01)
          (str(ROOT / "data" / "nozzle"), "data/nozzle"),
          # T10: the three generic solved motors (ours; MOT-04 examples). No ThrustCurve file here; the one
          # exception is the permitted snapshot below (ADR-010 amendment 2; verify_T10 I1 scans the built bundle)
          (str(ROOT / "data" / "motors"), "data/motors"),
          # T12: surface roughness by finish (Niskanen 2013 Table 3.2, cited in the file) for the drag build-up
          (str(ROOT / "data" / "aero"), "data/aero"),
          # T13 (ADR-011 decision 8): the pinned openrocket-database parts snapshot with its Apache-2.0 LICENSE,
          # README and SNAPSHOT.md (presets, CERT-06), and the materials list (DES-04, the Designer's Material tab)
          (str(ROOT / "data" / "parts"), "data/parts"),
          (str(ROOT / "data" / "materials.json"), "data"),
          # T14: nylon shear-pin strengths with their sources (STR-09, data/recovery/shear_pins.json)
          (str(ROOT / "data" / "recovery"), "data/recovery"),
          # T22 (ADR-022): stiffness, strength and service temperature of the materials, each value with its source
          (str(ROOT / "data" / "structures"), "data/structures"),
          # T26 (ADR-029): propellant, wall material, drive-gas and element data of the liquid engine, each value with its source
          (str(ROOT / "data" / "liquid"), "data/liquid"),
          # T23 (FLT-20): the World Magnetic Model 2025 coefficients (NOAA NCEI and BGS, public domain; docs/licences.md)
          (str(ROOT / "data" / "flight"), "data/flight"),
          # T17: the dated certification rules (CERT-01, PLAN C9) and the offline help (methods, glossary, references, About)
          (str(ROOT / "data" / "rules"), "data/rules"),
          (str(ROOT / "data" / "help"), "data/help"),
          # T17 (ADR-017): the report fonts (Inter, JetBrains Mono TTF subsets embedded in every PDF) with their OFL texts
          (str(ENGINE / "rocketstudio" / "reports" / "fonts"), "rocketstudio/reports/fonts"),
          # T18 (SH-09): the five v0.1 example projects with their goldens (ours; examples/index.json cites the validated flight's data)
          (str(ROOT / "examples"), "examples"),
          # T18 (HLP-04): standard licence texts (also shipped under licenses/standard by collect_licences.py)
          (str(ROOT / "data" / "licences"), "data/licences"),
          # T19 (ADR-019): the hybrid regression law library (our transcription, cited per law) and the hybrid thermochemistry
          # grids (generated by our own CEA engine on the laptop, tools/t19/make_grids.py)
          (str(ROOT / "data" / "regression_laws.json"), "data"),
          (str(ROOT / "data" / "hybrid"), "data/hybrid"),
          # T25 (FLT-16): the five example plugins Settings copies into the user's plugins folder
          (str(ROOT / "data" / "plugins"), "data/plugins"),
          # T18 (HLP-03): the CERT-05 explanations the validation page shows next to an explained difference
          (str(ROOT / "docs" / "cert05_explanations.json"), "docs")]
# T18 (MOT-07; owner's decision 2026-11-28, ADR-010 amendment 2, ADR-018 decision 21): the ThrustCurve.org motor database,
# shipped with ThrustCurve.org's written permission, built by tools/packaging/thrustcurve_bundle.py into build/thrustcurve_bundle.
# Shipped only when it passes its full check (every file against its licence manifest, the permission text and its hash).
_tcb = ROOT / "build" / "thrustcurve_bundle"
if (_tcb / "BUNDLE.json").is_file():
    sys.path.insert(0, str(ROOT / "tools" / "packaging"))
    import thrustcurve_bundle as _tcbm
    _tcchk = _tcbm.check(_tcb)
    if not _tcchk["ok"]:
        raise SystemExit(f"rocketstudio spec: the ThrustCurve.org snapshot fails its check: {_tcchk['problems'][:3]}")
    datas.append((str(_tcb), "data/motors/thrustcurve"))
    print(f"rocketstudio spec: ThrustCurve.org snapshot {_tcchk['files']} files, {_tcchk['records']} motors ({_tcchk['snapshot_utc']})")
elif os.environ.get("ROCKETSTUDIO_TC_BUNDLE") == "required":
    raise SystemExit("rocketstudio spec: ROCKETSTUDIO_TC_BUNDLE=required but build/thrustcurve_bundle holds no snapshot "
                     "(tools/run_T18.py tcbundle)")
# T18 (HLP-03): the validation page reads the result files the verify scripts use, the same bytes (no second copy of a number),
# and each case's case.yaml and source.md (our own text and citation). No case data file is shipped (thrust curves, drag tables,
# weather files and flight logs stay in the repository: verify_T18 E1)
sys.path.insert(0, str(ENGINE))
from rocketstudio.help.validation import RESULT_FILES  # noqa: E402
for _rel in RESULT_FILES:
    _f = ROOT / _rel
    if not _f.is_file():
        raise SystemExit(f"rocketstudio spec: {_rel} missing (the validation page reads it)")
    datas.append((str(_f), str(Path(_rel).parent)))
for _case in sorted((ROOT / "validation" / "cases").glob("*/case.yaml")):
    datas.append((str(_case), f"validation/cases/{_case.parent.name}"))
    if (_case.parent / "source.md").is_file():
        datas.append((str(_case.parent / "source.md"), f"validation/cases/{_case.parent.name}"))

# --- libraries -------------------------------------------------------------------------------
datas += collect_data_files("rocketpy")
for dist in ("rocketpy", "cea", "numpy", "scipy", "netCDF4", "cftime", "matplotlib", "pyinstaller"):
    try:
        datas += copy_metadata(dist)
    except Exception as exc:  # noqa: BLE001
        print(f"note: no metadata for {dist}: {exc}")

# LGPL-3.0-or-later (simplekml, a RocketPy dependency for KML export only): left out of the
# bundle when the engines never import it at run time; if they do, it stays and G1 decides
# (ADR-007). PyInstaller would otherwise collect it because RocketPy's code mentions it.
LGPL_IF_UNUSED = ["simplekml"]
lgpl_excluded = [m for m in LGPL_IF_UNUSED if m not in probe["modules"]]
print(f"rocketstudio spec: LGPL modules left out (not imported at run time): {lgpl_excluded or 'none'}; "
      f"kept: {[m for m in LGPL_IF_UNUSED if m not in lgpl_excluded] or 'none'}")

SKIP_PREFIXES = ("__main__", "_pytest", "pytest", "pluggy", "IPython", "tkinter", "_tkinter",
                 "PyInstaller", "pip", "setuptools", "pkg_resources", "distutils")
hidden = sorted(m for m in probe["modules"] if not m.startswith(SKIP_PREFIXES))
# T8: module providers are imported by name at run time (core/modules.py PROVIDERS) and the solid
# motor imports its fast-marching backend and the YAML reader lazily, so name them here.
import importlib.util  # noqa: E402
from PyInstaller.utils.hooks import collect_submodules  # noqa: E402
sys.path.insert(0, str(ENGINE))
hidden = sorted(set(hidden) | {m for m in collect_submodules("rocketstudio") if ".tests" not in m and m != "rocketstudio.notebook"}
                | {m for m in ("skfmm", "yaml") if importlib.util.find_spec(m) is not None})
# T25 (FLT-16): a plugin is read from the user's folder at run time, so nothing here shows PyInstaller what it imports: name what
# docs/plugins.md promises
from rocketstudio.plugins.api import IMPORTS as PLUGIN_IMPORTS  # noqa: E402
_no = [m for m in PLUGIN_IMPORTS if importlib.util.find_spec(m) is None]
if _no:
    raise SystemExit(f"rocketstudio spec: plugins are promised {_no}, which the build venv has not")
hidden = sorted(set(hidden) | set(PLUGIN_IMPORTS))
print("rocketstudio spec: scikit-fmm", "bundled" if "skfmm" in hidden else "NOT in the build venv (own fast marching will be used)",
      "; PyYAML", "bundled" if "yaml" in hidden else "NOT in the build venv (.ric import will refuse)")
# T17 (ADR-017): reportlab writes the reports. Its modules are imported lazily (platypus, graphics, pdfbase), so name them;
# its own data (standard-font metrics it may look up) ships too. renderPM (raster output) is never used and not collected.
hidden = sorted(set(hidden) | {m for m in collect_submodules("reportlab") if ".renderPM" not in m and "rl_renderPM" not in m
                               and not m.startswith("reportlab.graphics.testshapes")})
datas += collect_data_files("reportlab")
if not any(m.startswith("reportlab.platypus") for m in hidden):
    # the reports, the flight card and the Simple wizard's last step need it: a sidecar without it is not shipped (T17 laptop run 1)
    raise SystemExit("rocketstudio spec: reportlab is NOT in the build venv; run tools\\run_T2.ps1 -Stage venv (engine\\requirements.txt)")
print("rocketstudio spec: reportlab bundled")
# T19 (ADR-019 decision 1): CoolProp gives the hybrid motor its N2O properties. It is a compiled extension with its own data; a
# sidecar without it cannot solve a hybrid motor, so the build stops (as for reportlab, T17 laptop run 1).
if importlib.util.find_spec("CoolProp") is None:
    raise SystemExit("rocketstudio spec: CoolProp is NOT in the build venv; run tools\\run_T2.ps1 -Stage venv (engine\\requirements.txt)")
# Its binaries need the C++ runtime delvewheel puts beside the package under a hashed name (coolprop.libs; CoolProp/__init__ adds
# ../coolprop.libs to the DLL search path, as cea does), and PyInstaller has no hook for it: collected here, one missing stops the
# build. Not shipped: CoolProp's C++ headers (29 MB), GUI, plots and tests; the fluid data is inside CoolProp.pyd.
from PyInstaller.utils.hooks import collect_delvewheel_libs_directory  # noqa: E402
_CP_UNUSED = ("CoolProp.GUI", "CoolProp.Plots", "CoolProp.tests")
hidden = sorted({m for m in hidden if not m.startswith(_CP_UNUSED)}
                | set(collect_submodules("CoolProp", filter=lambda m: not m.startswith(_CP_UNUSED))))
_cp_libs = collect_delvewheel_libs_directory("CoolProp", libdir_name="coolprop.libs")[1] if sys.platform == "win32" else []
if sys.platform == "win32" and not any(Path(s).name.lower().startswith("msvcp140") for s, _ in _cp_libs):
    raise SystemExit("rocketstudio spec: CoolProp's C++ runtime (coolprop.libs/msvcp140-*.dll) is NOT in the build venv; reinstall the pinned wheel")
binaries += _cp_libs
# the hybrid thermochemistry grids (data/hybrid/grids, generated by tools/t19/make_grids.py on the laptop) ship with the data folder
_grids = ROOT / "data" / "hybrid" / "grids"
if not any(_grids.glob("*.json")):
    raise SystemExit("rocketstudio spec: no hybrid thermochemistry grids in data/hybrid/grids; run tools\\run_T19.ps1 -Stage grids")
print("rocketstudio spec: CoolProp bundled;", len(list(_grids.glob("*.json"))), "hybrid grids")
# T30a (ADR-035 decision 6): pySerial opens the flight computer's port and lists the ports; both are imported when they are needed. Its
# handlers for addresses (socket://, rfc2217://) open network connections: the bench never calls them, and they are not shipped.
if importlib.util.find_spec("serial") is None:
    raise SystemExit("rocketstudio spec: pyserial is NOT in the build venv; run tools\\run_T2.ps1 -Stage venv (engine\\requirements.txt)")
_SERIAL_UNUSED = ("serial.urlhandler", "serial.rfc2217", "serial.tools.miniterm")
hidden = sorted({m for m in hidden if not m.startswith(_SERIAL_UNUSED)} | {"serial", "serial.tools.list_ports"}
                | ({"serial.serialwin32", "serial.win32", "serial.tools.list_ports_windows"} if sys.platform == "win32" else
                   {"serial.serialposix", "serial.tools.list_ports_posix", "serial.tools.list_ports_common"} | ({"serial.tools.list_ports_osx"} if sys.platform == "darwin" else {"serial.tools.list_ports_linux"})))
print("rocketstudio spec: pyserial bundled, without its handlers for network addresses")
for dist in ("scikit-fmm", "PyYAML", "reportlab", "pillow", "charset-normalizer", "CoolProp", "pyserial"):
    try:
        datas += copy_metadata(dist)
    except Exception as exc:  # noqa: BLE001
        print(f"note: no metadata for {dist}: {exc}")

a = Analysis(
    [str(HERE / "sidecar_main.py")],
    pathex=[str(ENGINE)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    # T18 (A2; LGPL-3.0 compliance, docs/licences.md): simplekml ships as its own unmodified .py files in _internal/simplekml, so a
    # user can replace it with a modified version; its source is also copied to licenses/python/simplekml/source
    module_collection_mode={"simplekml": "py"},
    excludes=["tkinter", "_tkinter", "IPython", "jupyter", "notebook", "pytest", "PyQt5", "PyQt6",
              "PySide2", "PySide6", "pyvista", "vtk", "sphinx", "Cython", "pandas", "rocketstudio.notebook", *_CP_UNUSED, *_SERIAL_UNUSED, *lgpl_excluded],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="rocketstudio-sidecar",
          console=True, debug=False, strip=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="rocketstudio-sidecar")
