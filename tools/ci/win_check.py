"""The checks of tasks 1 to 23 that need Windows, on GitHub's own machines: the installer build, the page runs in the installed app, the
network captures, the clean install, openMotor's comparison, the unit suite and T23's measurements. Called by .github/workflows/win-check.yml.

A rehearsal: every number made here is a cloud number. The page runs' records say "webview2" because the installed app was driven, and
run.json beside them says that a GitHub machine did it. Nothing from here is copied to results/ of the project.

Usage: python tools/ci/win_check.py build|tests|measure|openmotor|pages|capture|clean --work <folder> [--part 1/3] [--tasks 6,7]
Uses the job class of t23_check.py: one log per step, a failing step does not stop the others. Exit 1 if any step failed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import t23_check as C  # noqa: E402

OPENMOTOR = ("https://github.com/reilleya/openMotor", "dcc7fd62045d")          # the pin of tools/run_T8.ps1
EROSION_RIC = ("bates_knsb_erosion.ric", "finocyl_apcp_erosion.ric")
# these six tests of the check scripts read the planning papers (PLAN.md, STATUS.md, docs/adr), which are not in this repository; they run,
# with all the others, in the project's own repository on Linux
NEED_PAPERS = ("tools/t17/test_verify_T17.py::test_e1_needs_the_engine_in_the_built_sidecar", "tools/t18/test_verify_T18.py::test_r2_lists_both_known_failures",
               "tools/t18/test_verify_T18.py::test_p1_ids_from_plan_include_t18_and_exclude_later",
               "tools/t19/test_verify_T19.py::test_e1_needs_pin_row_spec_probe_bundle_and_about", "tools/t19/test_verify_T19.py::test_f1_detects_unfrozen_plan",
               "tools/t19/test_verify_T19.py::test_q1_known_failures_exact")
CARRY = ("build/T2/installer", "results/T2/logs", "results/T18/installer.json")  # what the build hands to the other jobs


def app_name() -> str:
    return json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]


def user_data(j: C.Job, name: str) -> dict:
    """A new user's data folder with Online data off, as every run_T<n>.ps1 sets it before its page run."""
    d = j.work / f"user_{name}"
    d.mkdir(exist_ok=True)
    (d / "online_data.json").write_text('{"enabled": false, "by": "win_check"}', encoding="utf-8")
    return {"ROCKETSTUDIO_USER_DATA": str(d)}


def build(j: C.Job) -> None:
    j.together(j.setup, lambda: j.run("cargo_fetch", ["cargo", "fetch", "--locked", "--manifest-path", "app/src-tauri/Cargo.toml"], 10))
    v = ["-Venv", j.venv, "-VenvT2", j.venv, "-InstallDir", j.work / "install"]
    j.ps("t2_venv", "tools/run_T2.ps1", ["-Stage", "venv", *v], 15, ("pip",))
    j.ps("t2_sidecar", "tools/run_T2.ps1", ["-Stage", "sidecar", *v], 45, ("t2_venv", "cargo_fetch"))
    j.ps("t2_tauri", "tools/run_T2.ps1", ["-Stage", "tauri", *v], 30, ("t2_sidecar",))
    j.ps("t2_installer", "tools/run_T2.ps1", ["-Stage", "installer", *v], 25, ("t2_tauri",))
    j.python("t18_installer", ["tools/run_T18.py", "installer"], 5, ("t2_installer",))
    out = j.work / "carry"
    for rel in CARRY:
        src = ROOT / rel
        if src.is_dir():
            shutil.copytree(src, out / rel, dirs_exist_ok=True)
        elif src.is_file():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out / rel)


def install(j: C.Job) -> bool:
    """The installer of the build job into a new folder; the page launcher and the tours read where from installer.json."""
    carry = Path(os.environ["CARRY"])
    for rel in CARRY:
        src = carry / rel
        if src.is_dir():
            shutil.copytree(src, ROOT / rel, dirs_exist_ok=True)
        elif src.is_file():
            (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, ROOT / rel)
    setup = next((ROOT / "build/T2/installer").glob("*-setup.exe"))
    dest = j.work / "install"
    if not j.run("install", [setup, "/S", f"/D={dest}"], 10):
        return False
    p = ROOT / "results/T2/logs/installer.json"
    rec = json.loads(p.read_text(encoding="utf-8-sig"))
    exe = next(f for f in dest.glob("*.exe") if not f.name.lower().startswith("uninstall"))
    rec.update(install_dir=str(dest), exe=str(exe), date=time.strftime("%Y-%m-%dT%H:%M:%S"))
    p.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return True


def tests(j: C.Job) -> None:
    j.env["PYTEST_ADDOPTS"] = " ".join(f"--deselect={t}" for t in NEED_PAPERS)
    C.tests(j)


def measure(j: C.Job) -> None:
    # Z1 and D1 compare with the code before T23: that history is not in this repository (they run on Linux in the project's own)
    C.ENGINE_CHECKS = tuple(c for c in C.ENGINE_CHECKS if c not in ("Z1", "D1"))
    C.measure(j)


def pages(j: C.Job, tasks: list[str]) -> None:
    ready: list[bool] = []
    j.together(j.setup, lambda: ready.append(install(j)))
    if ready != [True]:
        return
    for t in tasks:
        if t in ("21", "22", "23"):
            j.python(f"e2edata_T{t}", [f"tools/run_T{t}.py", "e2edata"], 5)
        j.ps(f"page_T{t}", "tools/run_T6.ps1", ["-Stage", "e2e", "-Venv", j.venv, "-E2EScript", f"tools\\t{t}\\e2e_T{t}.cjs", "-E2EOutDir", f"results\\T{t}"],
             35, ("pip", "install"), env=user_data(j, f"T{t}"))


def capture(j: C.Job, tasks: list[str]) -> None:
    ready: list[bool] = []
    j.together(j.setup, lambda: ready.append(install(j)))
    if ready != [True]:
        return
    # Online data is also off for an app that reads the machine's own user folder
    local = Path(os.environ["LOCALAPPDATA"]) / "rocketstudio"
    local.mkdir(exist_ok=True)
    (local / "online_data.json").write_text('{"enabled": false, "by": "win_check"}', encoding="utf-8")
    for t in tasks:
        if t == "3":
            j.ps("baseline_T3", "tools/offline_check.ps1", ["-Task", "T3", "-Seconds", "60", "-Baseline"], 10, ("pip",))
        tour = {"2": "tools\\packaging\\tour_T2.ps1", "3": "tools\\T3_offline_tour.ps1"}.get(t, f"tools\\t{t}\\tour_T{t}.ps1")
        j.ps(f"capture_T{t}", "tools/offline_check.ps1", ["-Task", f"T{t}", "-Tour", tour], 25, ("pip", "install"))
        # the raw captures hold every packet of the machine: only the summary stays
        for f in (ROOT / "results" / f"T{t}" / "logs" / "offline").glob("*"):
            if f.suffix == ".etl" or f.name.startswith("capture_"):
                f.unlink()


def clean(j: C.Job) -> None:
    """T18's clean install and keyboard-only walkthrough with the installer of the build job; the app has never run on this machine."""
    carry = Path(os.environ["CARRY"])
    for rel in ("build/T2/installer", "results/T18/installer.json"):
        src = carry / rel
        (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, ROOT / rel, dirs_exist_ok=True) if src.is_dir() else shutil.copyfile(src, ROOT / rel)
    j.ps("clean_install", "tools/ci/t18_clean_install.ps1", [], 45)


def openmotor(j: C.Job) -> None:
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
    (ROOT / "results/T21/logs").mkdir(parents=True, exist_ok=True)
    j.run("om_run", [ompy, "-u", ROOT / "tools/t8/openmotor_run.py", om, ROOT / "results/T21/logs/openmotor_raw.json",
                     *(ROOT / "engine/tests/data/ric" / f for f in EROSION_RIC)], 10, ("om_build_ext",))
    j.python("openmotor", ["tools/run_T21.py", "openmotor"], 5, ("pip", "om_run"))


def collect(j: C.Job, dest: Path) -> None:
    """The records and logs this job wrote (every file newer than its start under results/), without raw captures."""
    n = 0
    for f in (ROOT / "results").rglob("*"):
        if f.is_file() and f.stat().st_mtime >= START - 2 and f.suffix not in (".etl", ".exe") and f.stat().st_size < 20e6:
            t = dest / f.relative_to(ROOT)
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, t)
            n += 1
    (dest / "run.json").write_text(json.dumps({"made_by": "a GitHub Actions machine, not the laptop", "run": os.environ.get("GITHUB_RUN_ID"),
                                               "snapshot_commit": os.environ.get("GITHUB_SHA"), "job": j.out.name}, indent=1) + "\n", encoding="utf-8")
    print(f"{n} result files collected")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job", choices=("build", "tests", "measure", "openmotor", "pages", "capture", "clean"))
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--part", default="1/1")
    ap.add_argument("--tasks", default="")
    a = ap.parse_args()
    if not os.environ.get("GITHUB_RUN_ID"):
        print("only for GitHub Actions")
        return 2
    k, n = (int(x) for x in a.part.split("/"))
    j = C.Job(a.job, a.work.resolve(), (k, n))
    tasks = [t for t in a.tasks.split(",") if t]
    {"build": build, "tests": tests, "measure": measure, "openmotor": openmotor, "clean": clean,
     "pages": lambda j: pages(j, tasks), "capture": lambda j: capture(j, tasks)}[a.job](j)
    j.save()
    bad = [s["name"] for s in j.steps if s["exit"] != 0 and not s.get("informative")]
    print(f"{len(j.steps)} steps, failed or skipped: {', '.join(bad) or 'none'}")
    collect(j, a.work.resolve() / "out")
    return 1 if bad else 0


START = time.time()
if __name__ == "__main__":
    sys.exit(main())
