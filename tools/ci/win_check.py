"""The checks of tasks 1 to 32 that need Windows, on GitHub's own machines: every measurement that verify_T2 to verify_T32 read and that the laptop
did not make on this code, the installer build, the page runs in the installed app, the network captures, the first launch, the clean install and
the unit suite. Called by tools/ci/public/win-check.yml in the public repository the owner made for these jobs (ADR-023).

Results count for T20 to T23 and the checks they repeat (owner's decision 2026-12-24, ADR-020 decision 20): every record carries this
machine's own label ("github-windows...", tools/measured_on.py) and names its run. No limit is changed here, and nothing is retried.

Usage: python tools/ci/win_check.py <job> --work <folder> [--part 1/3] [--tasks 6,7]
Uses the job class of t23_check.py: one log per step, a failing step does not stop the others. Exit 1 if any step failed.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "ci")]
import measured_on as M  # noqa: E402
import t23_check as C  # noqa: E402

OPENMOTOR = ("https://github.com/reilleya/openMotor", "dcc7fd62045d")          # the pin of tools/run_T8.ps1
OPENMOTOR_RIC = {"8": ("bates_knsb.ric", "finocyl_apcp.ric", "moon_apcp.ric"), "21": ("bates_knsb_erosion.ric", "finocyl_apcp_erosion.ric"),
                 "21a": ("bates_knsb.ric", "finocyl_apcp.ric", "moon_apcp.ric", "bates_knsb_erosion.ric", "finocyl_apcp_erosion.ric")}
# the development-only reference of verify_T23 S3 (PLAN 3 F3: never shipped): the program's own release file, as installed on the laptop
OPENROCKET = "https://github.com/openrocket/openrocket/releases/download/release-24.12/OpenRocket-24.12.jar"
# the examples whose flights RocketPy 1.14.0 moved (T32a, ADR-037 decision 30; results/T32a/changes.json), and the reason that goes into their stored results
MOVED = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
MOVED_BY = "RocketPy 1.14.0 replaced 1.13.0: the moments of a burning motor are taken about the right point, and the rocket can tip between the two rail buttons (ADR-037 decision 30)"
# these tests of the check scripts read the planning papers (PLAN.md, STATUS.md, docs/adr), which are not in this repository; they run,
# with all the others, in the project's own repository on Linux
NEED_PAPERS = ("tools/t17/test_verify_T17.py::test_e1_needs_the_engine_in_the_built_sidecar", "tools/t18/test_verify_T18.py::test_r2_lists_both_known_failures",
               "tools/t18/test_verify_T18.py::test_p1_ids_from_plan_include_t18_and_exclude_later",
               "tools/t19/test_verify_T19.py::test_e1_needs_pin_row_spec_probe_bundle_and_about", "tools/t19/test_verify_T19.py::test_f1_detects_unfrozen_plan",
               "tools/t19/test_verify_T19.py::test_q1_known_failures_exact")
CARRY = ("build/T2/installer", "build/T2/licenses", "results/T2/logs", "results/T18/installer.json", "results/T13/bundle.json")  # what the build hands to the other jobs
# the measuring stages of each task that need no app, in the order of its laptop runner
STAGES = {"3": ("env", "analytic", "validation", "set", "timing", "report"), "5": ("env", "golden", "cli"), "7": ("env", "engine"), "8": ("env", "engine"),
          "9": ("env", "engine"), "10": ("env", "engine"), "11": ("env", "engine", "compare"), "12": ("env", "engine", "compare"), "13": ("env", "engine"),
          "14": ("env", "engine"), "15": ("env", "engine"), "16": ("env", "engine"), "17": ("env", "fixtures", "engine"), "18": ("env", "engine", "upstream"),
          "19": ("env", "golden", "engine"), "20": ("env", "engine"), "21": ("env", "golden", "engine"), "22": ("env", "engine"), "23": ("env",), "24": ("env",), "25": ("env",),
          "21a": ("env",), "23a": ("env",), "24a": ("env",), "26": ("env",), "27": ("env",), "28": ("env",), "28n": ("env",), "29": ("env",), "29p": ("env",), "30": ("env",), "30a": ("env",), "31": ("env",), "32": ("env",), "32g": (), "32s": (), "32a": ()}
T2_FOLDER = Path(r"D:\rocket\install\T2")          # where run_T2.ps1's own stages install the app and look for it
T24_PARTS = ("roundtrip", "fidelity", "hostile", "meshes", "scene3d", "fin_files", "templates", "aids", "clusters", "budgets", "bom", "stale", "api")
NOTEBOOK = "engine/requirements-notebook.txt"          # T25 (API-02): pandas, for the tests and T25's measurement; never in the build's environment
MINUTES = {"timing": 40, "engine": 60, "upstream": 40}
# T28 and T29: Dawn, the WebGPU of Chromium, for Node. These machines have no graphics card: Windows' own software adapter (Direct3D 12) does the arithmetic,
# in Dawn by itself and in the installed app with these two switches, without which WebView2 leaves such an adapter out
DAWN = "webgpu@0.6.2"
T28_FLOWS = ("sod", "nozzle_q1d", "normal_shock", "wedge", "conical15", "as_t4", "f32_f64", "couette", "flat_plate", "pipe", "plumes", "sudden_start", "memory", "time_estimate", "engines")
T29_FLOWS = ("prandtl_meyer", "cones", "culick", "ogives", "subsonic", "f32_f64", "sweep", "memory", "rockets")          # all but "ports" and "time_estimate", which have a machine of their own
BEFORE_T32A = "2adb58ce51c7e7487e6aff45e528fc2f1ce98a5b"          # t32/run-10 of the public repository: the engine, data and examples of the last commit before T32a
T32A_PARTS = ("drag", "own_engines", "rocketpy", "burn_rates", "bench", "plugins", "tank", "turbulence", "igniter", "ork", "unchanged", "api")
WEBGPU = "--enable-unsafe-webgpu --ignore-gpu-blocklist"


def dawn(j: C.Job) -> dict:
    d = j.work / "dawn"
    if not d.is_dir():
        d.mkdir()
        j.run("dawn", ["cmd", "/c", "npm", "install", "--prefix", d, "--no-audit", "--no-fund", DAWN], 10)
    return {"DAWN_NODE": str(d)}


def pymavlink(j: C.Job) -> dict:
    """T30a: the MAVLink project's own reader, in an environment of its own (LGPL: test only, never shipped)."""
    v = j.work / "mav"
    j.python("mav_venv", ["-m", "venv", v], 5)
    py = v / "Scripts" / "python.exe"
    j.run("pymavlink", [py, "-m", "pip", "install", "-q", "--only-binary", ":all:", "pymavlink==2.4.50"], 10)
    return {"ROCKET_PYMAVLINK": str(py)}


def port_pair(j: C.Job) -> dict:
    """T30a: two virtual serial ports joined like the ends of a cable (com0com's driver; test only)."""
    j.ps("port_pair", "tools/t30a/port_pair.ps1", ["-Work", j.work / "pair"], 8)
    f = j.work / "pair" / "pair.txt"
    return {"ROCKET_PORT_PAIR": f.read_text(encoding="utf-8").strip()} if f.is_file() else {}


def label(j: C.Job) -> None:
    """This machine's own label for every task, and T21 at the laptop's sizes."""
    j.env.update({f"ROCKET_T{n}_SOURCE": M.GITHUB["laptop"] for n in (*range(8, 33), "21A", "23A", "24A", "30A", "32A")}, ROCKET_T21_FULL="1",
                 PYTHONFAULTHANDLER="1")          # a crash of Python itself names its place in the step's log


def user_data(j: C.Job, name: str) -> dict:
    """A new user's data folder with Online data off, as every run_T<n>.ps1 sets it before its page run."""
    d = j.work / f"user_{name}"
    d.mkdir(exist_ok=True)
    (d / "online_data.json").write_text('{"enabled": false, "by": "win_check"}', encoding="utf-8")
    return {"ROCKETSTUDIO_USER_DATA": str(d)}


def clear_screen(j: C.Job, *switches: str) -> None:
    """GitHub's machines show their agent's console over everything, and now and then Windows' own message about their paging file ("System
    Properties"), which holds the keyboard; the app must have the screen and the keyboard, as on the laptop. The app itself never runs here yet."""
    j.run("clear_screen", ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ROOT / "tools/ci/clear_screen.ps1", *switches], 2)


def stamp(j: C.Job) -> None:
    """The run, the machine and the maths path that the steps so far were given (the job's own setting, not this script's)."""
    M.stamp([ROOT / "results"], M.github_run() | {"maths_code_path": j.env.get("OPENBLAS_CORETYPE") or "chosen by the libraries"}, START - 2)


@contextlib.contextmanager
def libraries_choose(j: C.Job, when: bool = True):
    """Without the laptop's maths path, as the app runs for its users. T21's analysis of 1,000 flights stops Python (0xC0000005) when that path is
    forced on an AMD processor with AVX-512 (Zen 4, Zen 5), on every try; on the same machine it passes when the libraries choose. The path is
    forced for the goldens, which are compared at 1e-9; T21's Monte Carlo has none."""
    stamp(j)
    held = {k: j.env.pop(k) for k in ("OPENBLAS_CORETYPE", "NPY_DISABLE_CPU_FEATURES") if when}
    try:
        yield
        stamp(j)
    finally:
        j.env.update(held)


def copy_in(src_root: Path, rels) -> None:
    """Files that another job of this run made."""
    for rel in rels:
        src = src_root / rel
        for f in [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.is_file()):
            t = ROOT / f.relative_to(src_root)
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, t)
            os.utime(t, (START - 3600, START - 3600))          # another job's record: this job collects only what it wrote itself


def tests(j: C.Job) -> None:
    j.env["PYTEST_ADDOPTS"] = " ".join(f"--deselect={t}" for t in NEED_PAPERS)
    j.requirements += (NOTEBOOK,)
    C.tests(j)


def measure(j: C.Job, tasks: list[str]) -> None:
    if "25" in tasks:
        j.requirements += (NOTEBOOK,)
    j.setup()
    # run_T18's engine stage reads the numbers of the validation page from the results of the other tasks, measured by the jobs before it
    if os.environ.get("CARRY"):
        copy_in(Path(os.environ["CARRY"]), ("results", "build/T2/licenses"))          # T18 reads the About page, which lists the build's licences
    env = {"ROCKET_BUILD_PYTHON": str(j.py)}          # the build job packages from an environment made the same way
    if {"11", "12"} & set(tasks):
        # they read OpenRocket's own example files from its program; what OpenRocket computes for them stays the laptop's record
        env["ROCKET_OR_JAR"] = str(openrocket(j))
    for t in tasks:
        for s in STAGES[t]:
            with libraries_choose(j, (t, s) == ("21", "engine")):
                j.python(f"T{t}_{s}", [f"tools/run_T{t.rstrip('np')}.py", s], MINUTES.get(s, 10), env=env)
        if t == "5":          # what the app ships for its validation page, as run_T19.ps1's valdata stage makes it on the laptop
            j.python("T5_golden_verify", ["-m", "rocketstudio", "golden", "run", "--out", "results/T5/logs/golden_verify.json", "--json"], 10,
                     env={"PYTHONPATH": str(ROOT / "engine")})
        if t == "23":
            t23(j)
        if t == "24":
            # not "unchanged" (verify_T24 Z1): it compares with the code before T24, which only the project's own repository holds
            j.python("T24_engine", ["tools/run_T24.py", "engine", *T24_PARTS], 20)
        if t == "25":
            # "unchanged" (verify_T25 Z1) compares with the code before T25; this repository carries it as one archive
            with libraries_choose(j):
                j.python("T25_engine", ["tools/run_T25.py", "engine"], 40, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T25.tar")})
        if t == "21a":
            # its golden cases are compared at 1e-9, so with the laptop's maths path; "unchanged" (Z1) as T25's
            j.python("T21a_engine", ["tools/run_T21a.py", "engine"], 20, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T21a.tar")})
        if t == "23a":
            # verify_T23a F3: the finder over every ThrustCurve.org motor, which this machine fetches with the app's Download button; the engine
            # parts are measured where the private history is ("unchanged" compares with the code before T23a)
            j.python("T23a_motors", ["tools/ci/win_library.py", j.work / "library23a"], 20)
            with libraries_choose(j):
                j.python("T23a_library", ["tools/run_T23a.py", "library", j.work / "library23a"], 30, ("pip", "T23a_motors"))
        if t == "24a":
            with libraries_choose(j):
                j.python("T24a_engine", ["tools/run_T24a.py", "engine"], 20, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T24a.tar")})
        if t == "26":
            # its golden cases and "unchanged" (Z1) are compared at 1e-9 and to the last digit, so with the laptop's maths path
            j.python("T26_engine", ["tools/run_T26.py", "engine"], 20, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T26.tar")})
            j.python("T26_report", ["tools/run_T26.py", "report"], 5)
        if t == "27":
            # as T26: "unchanged" (Z1) to the last digit. The STEP files are read by FreeCAD in the cloud, not here
            j.python("T27_engine", ["tools/run_T27.py", "engine"], 20, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T27.tar")})
        if t == "28":
            # as T27; then the flows of the checks through the app's own kernels on this machine's adapter, two at a time on four processors
            j.python("T28_engine", ["tools/run_T28.py", "engine"], 30, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T28.tar")})
            j.python("T28_flow", ["tools/run_T28.py", "flow", *T28_FLOWS], 110, env=dawn(j) | {"ROCKET_T28_AT_ONCE": "2"})
        if t == "28n":          # the four nozzles of 25,000 cells, on a machine of their own
            j.python("T28_nozzles", ["tools/run_T28.py", "flow", "nozzles"], 170, env=dawn(j))
        if t == "29":          # as T28
            j.python("T29_engine", ["tools/run_T29.py", "engine"], 30, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T29.tar")})
            j.python("T29_flow", ["tools/run_T29.py", "flow", *T29_FLOWS], 110, env=dawn(j) | {"ROCKET_T29_AT_ONCE": "2"})
        if t == "30":          # its times are printed, not judged, but for the sensitivity table's, which is measured alone at the end
            j.python("T30_engine", ["tools/run_T30.py", "engine"], 80, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T30.tar")})
        if t == "31":          # its times are measured by a share of its own, at the end and alone
            j.python("T31_engine", ["tools/run_T31.py", "engine"], 60, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T31.tar")})
        if t == "32":          # "unchanged" (Z1) to the last digit and the goldens at 1e-9, so with the laptop's maths path; the coverage of the plan is counted in the project's own repository
            j.python("T32_engine", ["tools/run_T32.py", "engine"], 45, env={"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T32.tar")})
        if t == "32g":          # the stored results of the examples that have none yet (QA-01: once, on Windows, with the real engines), then all of them solved again
            j.python("T32_seed", ["tools/t32/goldens.py", "seed"], 15)
            new = ROOT / "results/T32/goldens"
            new.mkdir(parents=True, exist_ok=True)
            for f in (ROOT / "examples/goldens").glob("*.json"):
                if f.stat().st_mtime >= START:
                    shutil.copyfile(f, new / f.name)
            j.python("T32_goldens", ["tools/t32/goldens.py", "compare"], 15, ("pip", "T32_seed"))
        if t == "32s":          # the stored results that RocketPy 1.14.0 moved, made again with the reason in them; then all ten solved and compared
            j.python("T32_replace", ["tools/t32/goldens.py", "replace", MOVED_BY, *MOVED], 15)
            new = ROOT / "results/T32a/goldens"
            new.mkdir(parents=True, exist_ok=True)
            for eid in MOVED:
                f = ROOT / "examples/goldens" / f"{eid}.json"
                if f.stat().st_mtime >= START:
                    shutil.copyfile(f, new / f.name)
            j.python("T32_goldens", ["tools/t32/goldens.py", "compare"], 15, ("pip", "T32_replace"))
        if t == "32a":          # every part but signing and mac, which use Linux tools; then the signing step with Windows' own signtool
            old = j.work / "old"          # the code from before T32a on this same machine: "as before, bit for bit" can only be judged within one machine
            j.run("T32a_old", ["git", "fetch", "--depth", "1", "origin", BEFORE_T32A], 5)
            j.run("T32a_old_tree", ["git", "worktree", "add", "--detach", old, BEFORE_T32A], 5, ("T32a_old",))
            j.python("T32a_before", ["tools/t32a/before.py", old], 20, ("pip", "T32a_old_tree"), env=dawn(j))
            j.python("T32a_engine", ["tools/run_T32a.py", *T32A_PARTS], 30, env=dawn(j) | {"ROCKET_OR_JAR": str(openrocket(j))})
            j.python("T32a_signing", ["tools/t32a/signing_windows.py"], 5)
        if t == "30a":          # real-time streams: the pace and the serial ports are measured alone, after the rest
            j.python("T30a_engine", ["tools/run_T30a.py", "engine"], 45, env=pymavlink(j) | port_pair(j) | {"ROCKET_BEFORE_ENGINE": str(ROOT / "before" / "T30a.tar")})
        if t == "29p":          # the motors' ports two at a time, then the time estimates with nothing beside them
            j.python("T29_ports", ["tools/run_T29.py", "flow", "ports"], 110, env=dawn(j) | {"ROCKET_T29_AT_ONCE": "2"})
            j.python("T29_time", ["tools/run_T29.py", "flow", "time_estimate"], 60, env=dawn(j) | {"ROCKET_T29_AT_ONCE": "1"})


def repeat(j: C.Job, tasks: list[str]) -> None:
    """One part of a task's measurement several times over ("21.mc06" twice), to see how often it stops and where. Asked for by name only."""
    j.setup()
    for t in tasks:
        n, part = t.split(".")
        with libraries_choose(j, n == "21"):
            for i in (1, 2):
                j.python(f"T{n}_{part}_{i}", [f"tools/run_T{n}.py", "engine", part], MINUTES["engine"])


def openrocket(j: C.Job) -> Path:
    jar = j.work / "OpenRocket-24.12.jar"
    j.run("openrocket", ["curl", "-sSfL", "-o", jar, OPENROCKET], 5)
    return jar


def t23(j: C.Job) -> None:
    dev = {"ROCKET_T23_DEV": str(j.work / "dev")}
    j.python("T23_devdata", ["tools/t23/fetch_dev.py", j.work / "dev"], 10)
    jar = openrocket(j)
    # S3 flies OpenRocket's own example with the Estes motors of this computer's library: the app's Download button fills it
    j.python("T23_motors", ["tools/ci/win_library.py", j.work / "library"], 20)
    j.python("T23_engine", ["tools/run_T23.py", "engine"], 60, ("pip",), dev | {"ROCKET_OR_JAR": str(jar), "ROCKETSTUDIO_USER_DATA": str(j.work / "library")})
    j.python("T23_online", ["tools/run_T23.py", "online"], 20, ("pip",), dev)


def build(j: C.Job) -> None:
    # the package ships the validation page's result files: this run's own (CARRY), with the laptop's for the tasks not measured here
    copy_in(Path(os.environ["CARRY"]), ("results",))
    j.together(j.setup, lambda: j.run("cargo_fetch", ["cargo", "fetch", "--locked", "--manifest-path", "app/src-tauri/Cargo.toml"], 10))
    v = ["-Venv", j.venv, "-VenvT2", j.venv, "-InstallDir", j.work / "install"]
    j.ps("t2_venv", "tools/run_T2.ps1", ["-Stage", "venv", *v], 15, ("pip",))
    j.ps("t2_sidecar", "tools/run_T2.ps1", ["-Stage", "sidecar", *v], 45, ("t2_venv", "cargo_fetch"))
    j.ps("t2_tauri", "tools/run_T2.ps1", ["-Stage", "tauri", *v], 30, ("t2_sidecar",))
    j.ps("t2_installer", "tools/run_T2.ps1", ["-Stage", "installer", *v], 25, ("t2_tauri",))
    j.python("T18_installer", ["tools/run_T18.py", "installer"], 5, ("t2_installer",))
    j.python("T13_bundle", ["tools/run_T13.py", "bundle"], 5, ("t2_sidecar",))
    if (ROOT / "tools/t30/built.py").is_file():          # not in a run of an earlier task's own code
        j.python("T30_built", ["tools/t30/built.py"], 15, ("t2_installer",))
        j.python("T30_sizes", ["tools/run_T30.py", "sizes", "results/T30/logs/built.json"], 2, ("T30_built",))
    if (ROOT / "tools/t31/built.py").is_file():
        j.python("T31_built", ["tools/t31/built.py"], 15, ("t2_installer",))
        j.python("T31_sizes", ["tools/run_T31.py", "sizes", "results/T31/logs/built.json"], 2, ("T31_built",))
    if (ROOT / "tools/t30a/built.py").is_file():
        j.python("T30a_built", ["tools/t30a/built.py"], 15, ("t2_installer",))
        j.python("T30a_sizes", ["tools/run_T30a.py", "sizes", "results/T30a/logs/built.json"], 2, ("T30a_built",))
    if (ROOT / "tools/t32/built.py").is_file():
        j.python("T32_built", ["tools/t32/built.py"], 15, ("t2_installer",))
        j.python("T32_sizes", ["tools/run_T32.py", "sizes", "results/T32/logs/built.json"], 2, ("T32_built",))
    stamp(j)
    out = j.work / "carry"
    if (measured := Path(os.environ["CARRY"]) / "results").is_dir():           # not when the run holds no measuring job: the results are in the snapshot
        shutil.copytree(measured, out / "results", dirs_exist_ok=True)
    for rel in CARRY:
        src = ROOT / rel
        if src.is_dir():
            shutil.copytree(src, out / rel, dirs_exist_ok=True)
        elif src.is_file():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out / rel)


def install(j: C.Job, folder: Path | None = None) -> bool:
    """The installer of the build job into a new folder (or the one named); the page launcher and the tours read where from installer.json."""
    clear_screen(j)
    copy_in(Path(os.environ["CARRY"]), ("results", *CARRY))
    setup = next((ROOT / "build/T2/installer").glob("*-setup.exe"))
    dest = folder or j.work / "install"
    if not j.run("install", [setup, "/S", f"/D={dest}"], 10):
        return False
    p = ROOT / "results/T2/logs/installer.json"
    rec = json.loads(p.read_text(encoding="utf-8-sig"))
    exe = next(f for f in dest.glob("*.exe") if not f.name.lower().startswith("uninstall"))
    rec.update(install_dir=str(dest), exe=str(exe), date=time.strftime("%Y-%m-%dT%H:%M:%S"))
    p.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return True


def installed(j: C.Job) -> bool:
    ready: list[bool] = []
    j.together(j.setup, lambda: ready.append(install(j)))
    return ready == [True]


def packaged(j: C.Job) -> None:
    """The four starting engines of the Liquid Engine page solved by the installed program itself, every number against the source on this machine."""
    if installed(j):
        j.python("T26_packaged", ["tools/t26/packaged.py", next((j.work / "install").rglob("rocketstudio-sidecar.exe"))], 15, ("pip", "install"))


def pages(j: C.Job, tasks: list[str]) -> None:
    if not installed(j):
        return
    if "6" in tasks:
        j.ps("T6_env", "tools/run_T6.ps1", ["-Stage", "env", "-Venv", j.venv], 5, ("pip",))
        j.python("T10_installer", ["tools/run_T10.py", "installer"], 5, ("pip", "install"))
    for t in tasks:
        if t.startswith("31"):          # "31.explorer+matrix": groups of its page run (tools/run_T31.py GROUPS), each in a newly started app with an empty history
            t31_pages(j, t.partition(".")[2])
            continue
        if t == "32a":
            j.python("e2edata_T32a", ["tools/t32a/page.py", "--data", "results/T32a/logs/e2e_inputs.json"], 10)
        if t.startswith("32") and t != "32a":          # "32.a": one part of its page run (tools/run_T32.py SHARES), in a newly started app with an empty user folder
            t32_pages(j, t.partition(".")[2])
            continue
        if t in ("21", "22", "23", "24", "25", "21a", "24a", "27"):
            j.python(f"e2edata_T{t}", [f"tools/run_T{t}.py", "e2edata"], 5)
        env = user_data(j, f"T{t}")
        if t == "23a":          # its made-up motors and weather go into this user's data folder
            j.python("e2edata_T23a", ["tools/run_T23a.py", "e2edata"], 10, env=env)
        if t == "30":          # a project with finished studies
            j.python("e2edata_T30", ["tools/run_T30.py", "e2edata"], 15)
        if t == "30a":          # a project with a flight, and one with a test kept in it
            j.python("e2edata_T30a", ["tools/run_T30a.py", "e2edata"], 10)
        if t in ("28", "29"):          # flow fields that ran to their end
            j.python(f"e2edata_T{t}", [f"tools/run_T{t}.py", "e2edata"], 40, env=dawn(j))
        if t == "10":
            # its page shows a downloaded motor's licence and source; the laptop's library has motors from the app's own Download button
            j.python("T10_motors", ["tools/ci/win_library.py", env["ROCKETSTUDIO_USER_DATA"]], 20)
            user_data(j, "T10")          # and Online data off again
        with libraries_choose(j, t == "21"):
            j.ps(f"page_T{t}", "tools/run_T6.ps1", ["-Stage", "e2e", "-Venv", j.venv, "-E2EScript", f"tools\\t{t}\\e2e_T{t}.cjs", "-E2EOutDir", f"results\\T{t}", *(("-E2EBrowserArgs", WEBGPU) if t in ("28", "29", "32a") else ())],
                 {"28": 60, "29": 90}.get(t, 35), ("pip", "install"), env=env)
        app_logs(j, f"T{t}")


def app_logs(j: C.Job, name: str) -> None:
    """What the app itself logged, for the fault of the step before."""
    if j.steps[-1]["exit"] != 0:
        for f in sorted((Path(os.environ["LOCALAPPDATA"]) / "dev.rocketstudio.desktop" / "logs").glob("*")):
            if f.is_file() and f.stat().st_size < 5e6:
                (j.out / f"app_logs_{name}").mkdir(exist_ok=True)
                shutil.copyfile(f, j.out / f"app_logs_{name}" / f.name)


def t32_pages(j: C.Job, names: str) -> None:
    """Each part writes results/T32/parts/ui_<part>.json; `run_T32.py join` puts them together where all five are."""
    j.python("e2edata_T32", ["tools/run_T32.py", "e2edata"], 15)
    for k in names or "abcde":
        j.ps(f"page_T32_{k}", "tools/run_T6.ps1", ["-Stage", "e2e", "-Venv", j.venv, "-E2EScript", "tools\\t32\\e2e_T32.cjs", "-E2EOutDir", "results\\T32"], 40, ("pip", "install", "e2edata_T32"),
             env=user_data(j, f"release_{k}") | {"ROCKET_T32_SHARE": k})          # the app shows this folder's name, and no page may speak of a task (verify_T32 N1)
        app_logs(j, f"T32_{k}")


def t31_pages(j: C.Job, names: str) -> None:
    """The answers stay one file per group (results/T31/logs/ui_<group>.json); `run_T31.py join` puts them together where all of them are."""
    from run_T31 import GROUPS
    j.python("e2edata_T31", ["tools/run_T31.py", "e2edata"], 5)
    for g in names.split("+") if names else GROUPS:
        env = user_data(j, f"T31_{g}") | {"ROCKET_T31_SECTIONS": GROUPS[g], "ROCKET_T31_UI": f"logs/ui_{g}.json"}
        j.ps(f"page_T31_{g}", "tools/run_T6.ps1", ["-Stage", "e2e", "-Venv", j.venv, "-E2EScript", "tools\\t31\\e2e_T31.cjs", "-E2EOutDir", "results\\T31", "-E2EBrowserArgs", WEBGPU], 35, ("pip", "install"), env=env)
        app_logs(j, f"T31_{g}")
        log = ROOT / "results" / "T31" / "logs"
        for f in log.glob("node_e2e*.log"):          # the launcher's names are the same for every group
            f.replace(log / f"{f.stem}_{g}.log")


def online_off() -> None:
    """Online data is also off for an app that reads the machine's own user folder."""
    local = Path(os.environ["LOCALAPPDATA"]) / "rocketstudio"
    local.mkdir(exist_ok=True)
    (local / "online_data.json").write_text('{"enabled": false, "by": "win_check"}', encoding="utf-8")


def capture(j: C.Job, tasks: list[str]) -> None:
    if not installed(j):
        return
    online_off()
    for t in tasks:
        if t == "3":
            j.ps("baseline_T3", "tools/offline_check.ps1", ["-Task", "T3", "-Seconds", "60", "-Baseline"], 10, ("pip",))
        if t in ("25", "30a", "32"):
            # the same capture, and its record as verify_T25 O1, verify_T30a N2 and verify_T32 C8 read it
            j.python(f"capture_T{t}", [f"tools/run_T{t}.py", "capture"], 30, ("pip", "install"))
        tour = {"2": "tools\\packaging\\tour_T2.ps1", "3": "tools\\T3_offline_tour.ps1"}.get(t, f"tools\\t{t}\\tour_T{t}.ps1")
        if t not in ("25", "30a", "32"):
            j.ps(f"capture_T{t}", "tools/offline_check.ps1", ["-Task", f"T{t}", "-Tour", tour], 25, ("pip", "install"))
        if t == "3":
            # RocketPy flights without the app: no loopback traffic for offline_check's own control, on the laptop either. As in run_T3.ps1 its
            # exit code is printed only; verify_T3 F10 reads the record
            j.steps[-1]["informative"] = True
        # the raw captures hold every packet of the machine: only the summary stays
        for f in (ROOT / "results" / ("T25" if t in ("30a", "32") else f"T{t}") / "logs" / "offline").glob("*"):          # T30a's and T32's are T25's tour
            if f.suffix == ".etl" or f.name.startswith("capture_"):
                f.unlink()


def launches(j: C.Job) -> None:
    """T18's first launch after an install into a machine that never had the app, then T2's five launches with the network adapters off."""
    clear_screen(j)
    copy_in(Path(os.environ["CARRY"]), CARRY)
    j.setup()
    j.ps("T18_firstrun", "tools/run_T18.ps1", ["-Stage", "firstrun", "-Venv", j.venv, "-FreshDir", j.work / "fresh"], 20, ("pip",))
    if install(j, T2_FOLDER):
        online_off()
        j.ps("T2_measure", "tools/run_T6.ps1", ["-Stage", "t2measure", "-Venv", j.venv], 25, ("pip", "install"))


def clean(j: C.Job) -> None:
    """T18's clean install and keyboard-only walkthrough with the installer of the build job; the app has never run on this machine."""
    clear_screen(j, "-KeepWindows")
    copy_in(Path(os.environ["CARRY"]), CARRY)
    j.ps("clean_install", "tools/ci/t18_clean_install.ps1", [], 45)


def clean32(j: C.Job) -> None:
    """Version 1.0 on a machine that never had the app: installed without a question, the ten examples solved in it, removed again (verify_T32 I1). The examples are compared at 1e-9, so with the laptop's maths path."""
    clear_screen(j, "-KeepWindows")
    copy_in(Path(os.environ["CARRY"]), CARRY)
    j.ps("clean_T32", "tools/t32/clean_install.ps1", [], 40)
    j.run("clean_T32_record", [sys.executable, "tools/run_T32.py", "clean", "results/T32/logs/clean.json"], 2)


def openmotor(j: C.Job, tasks: list[str]) -> None:
    # dev-only (PLAN 8.4): openMotor is GPL-3.0, run in its own venv from its own checkout, never bundled
    om, omv = j.work / "openMotor", j.work / "venv-om"
    ompy = omv / ("Scripts/python.exe" if C.WIN else "bin/python")

    def checkout() -> None:
        j.run("om_clone", ["git", "clone", "-q", OPENMOTOR[0], om], 5)
        j.run("om_checkout", ["git", "-C", om, "checkout", "-q", "--detach", OPENMOTOR[1]], 1, ("om_clone",))
        j.run("om_venv", [sys.executable, "-m", "venv", omv], 5)
        j.run("om_pip", [ompy, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary", "numpy", "scipy", "scikit-fmm", "scikit-image",
                         "PyYAML", "cython", "setuptools"], 10, ("om_venv",))
        j.run("om_build_ext", [ompy, "setup.py", "build_ext", "--inplace"], 5, ("om_pip", "om_checkout"), cwd=om)

    j.together(j.setup, checkout)
    for t in tasks or ["21"]:
        logs = ROOT / f"results/T{t}/logs"
        logs.mkdir(parents=True, exist_ok=True)
        j.run(f"om_run_T{t}", [ompy, "-u", ROOT / "tools/t8/openmotor_run.py", om, logs / "openmotor_raw.json", *(ROOT / "engine/tests/data/ric" / f for f in OPENMOTOR_RIC[t])],
              10, ("om_build_ext",))
        j.python(f"openmotor_T{t}", [f"tools/run_T{t}.py", "openmotor"], 5, ("pip", f"om_run_T{t}"))


def collect(j: C.Job, dest: Path) -> None:
    """The records and logs this job wrote (every file newer than its start under results/), without raw captures."""
    n = 0
    about = ROOT / "build/T2/licenses/licences_index.json"       # the build's licence list (About), read by verify_T19 E1
    if about.is_file():
        shutil.copyfile(about, j.out / about.name)
    for f in (ROOT / "results").rglob("*"):
        if f.is_file() and f.stat().st_mtime >= START - 2 and f.suffix not in (".etl", ".exe") and f.stat().st_size < 20e6:
            t = dest / f.relative_to(ROOT)
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, t)
            n += 1
    (dest / f"run_{j.out.name}.json").write_text(json.dumps({"made_by": "a GitHub Actions machine, not the laptop", "job": j.out.name, "ci": M.github_run()}, indent=1)
                                                 + "\n", encoding="utf-8")
    print(f"{n} result files collected")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    jobs = {"tests": tests, "measure": measure, "repeat": repeat, "openmotor": openmotor, "build": build, "pages": pages, "capture": capture, "launches": launches, "clean": clean, "clean32": clean32, "packaged": packaged}
    ap = argparse.ArgumentParser()
    ap.add_argument("job", choices=sorted(jobs))
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--part", default="1/1")
    ap.add_argument("--tasks", default="")
    a = ap.parse_args()
    if M.github_run() is None:
        print("only for GitHub's Windows machines")
        return 2
    k, n = (int(x) for x in a.part.split("/"))
    tasks = [t for t in a.tasks.split(",") if t]
    j = C.Job(a.job + ("-" + "-".join(tasks) if tasks else ""), a.work.resolve(), (k, n))
    label(j)
    try:
        jobs[a.job](j, tasks) if a.job in ("measure", "repeat", "openmotor", "pages", "capture") else jobs[a.job](j)
        j.save()
        stamp(j)
    finally:
        collect(j, a.work.resolve() / "out")
    bad = [s["name"] for s in j.steps if s["exit"] != 0 and not s.get("informative")]
    print(f"{len(j.steps)} steps, failed or skipped: {', '.join(bad) or 'none'}")
    return 1 if bad else 0


START = time.time()
if __name__ == "__main__":
    sys.exit(main())
