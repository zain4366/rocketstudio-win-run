"""T22 on GitHub Actions (ADR-022 decision 15): the unit suite, T22's measurements at the laptop's sizes, the page run against the
development sidecar (Linux), the installer build and the page run in the installed app (Windows), on machines that are new for every run.
A rehearsal of tools/run_T22.ps1 for finding defects: its numbers are labelled "github-actions", never count (verify_T22 T1) and are never
committed under results/. Called by .github/workflows/t22-check.yml; standard library only. After tools/ci/t21_check.py.

Usage: python tools/ci/t22_check.py tests|measure|page|build --work <folder for the venv> [--part 1/3]
--part splits tests (whole test files, share()) over machines of their own, so that they finish sooner without sharing a processor;
together the parts run everything.
Every step's output goes to results/T22/ci/<job>/<nn>_<step>.log and its exit code to steps.json (written after every step, so a job
that is stopped still tells how far it came). A failing step does not stop the others, except those that need it. Exit 1 if any failed.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIN = os.name == "nt"
# the parts of engine.json the validation page and the page run read: all the installer build needs
SHIPPED_PARTS = ("addons", "rasaero", "flutter_example", "heating")

# seconds of the slowest test files (run 2, Windows), so that the parts take about as long as each other; any other file counts 1.5 s
SLOW = {"hybrid_motor": 127, "t21_mc": 119, "mc_runner": 54, "mc_module": 53,
        "api_mc_t16": 27, "mc_crosscheck": 17, "api_t10_routes": 15, "hybrid_hazards_sizing": 13,
        "hybrid_pipeline_api": 12, "t22_routes": 12, "t22_structures": 10, "solid_project": 9, "api_t9_routes": 8, "t17_flycard": 8}


def share(files: list[Path], k: int, n: int) -> list[Path]:
    """Part k of n: every file is in exactly one part."""
    load, parts = [0.0] * n, [[] for _ in range(n)]
    for f in sorted(files, key=lambda f: (-SLOW.get(f.stem[5:], 1.5), f.as_posix())):
        i = load.index(min(load))
        load[i] += SLOW.get(f.stem[5:], 1.5)
        parts[i].append(f)
    assert sorted(f for p in parts for f in p) == sorted(files)
    return sorted(parts[k - 1])


class Job:
    def __init__(self, name: str, work: Path, part: tuple[int, int] = (1, 1)):
        self.name, self.work, self.part = name, work, part
        self.lock = threading.RLock()
        self.out = ROOT / "results" / "T22" / "ci" / f"{'windows' if WIN else 'linux'}-{name}{'' if part[1] == 1 else f'-{part[0]}'}"
        self.out.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        self.venv = work / "venv"
        self.py = self.venv / ("Scripts/python.exe" if WIN else "bin/python")
        self.steps: list[dict] = []
        self.env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", MPLBACKEND="Agg", ROCKET_PYTHON=str(self.py),
                        ROCKET_T22_SOURCE="github-actions", ROCKET_T21_SOURCE="github-actions", ROCKET_T19_SOURCE="github-actions",
                        ROCKET_REQUIRE_CEA="1", ROCKET_REQUIRE_ROCKETPY="1", ROCKET_REQUIRE_SKFMM="1", ROCKET_REQUIRE_COOLPROP="1",
                        # the laptop's code path in OpenBLAS and NumPy: the goldens are compared at 1e-9 (tools/ci/t18_clean_install.ps1)
                        OPENBLAS_CORETYPE="Haswell", NPY_DISABLE_CPU_FEATURES="X86_V4 AVX512_ICL AVX512_SPR")
        self.save()

    def ok(self, *names: str) -> bool:
        return all(any(s["name"] == n and s["exit"] == 0 for s in self.steps) for n in names)

    def save(self) -> None:
        cpu = platform.processor()
        if not WIN:
            cpu = next((ln.split(":", 1)[1].strip() for ln in Path("/proc/cpuinfo").read_text().splitlines() if ln.startswith("model name")), cpu)
        doc = {"source": "github-actions", "run": os.environ.get("GITHUB_RUN_ID"), "commit": os.environ.get("GITHUB_SHA"), "job": self.name,
               "system": platform.platform(), "cpu": cpu, "logical_cpus": os.cpu_count(), "steps": self.steps}
        with self.lock:
            (self.out / "steps.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")

    def together(self, *steps) -> None:
        """Steps that don't depend on each other, at the same time."""
        ts = [threading.Thread(target=f) for f in steps]
        for t in ts:
            t.start()
        for t in ts:
            t.join()

    def run(self, name: str, argv: list, minutes: float, needs: tuple = (), env: dict | None = None, cwd: Path = ROOT) -> bool:
        rec = {"name": name, "exit": None, "seconds": 0.0}
        with self.lock:
            self.steps.append(rec)
            log = self.out / f"{len(self.steps):02d}_{name}.log"
        if not self.ok(*needs):
            rec["skipped"] = "needs " + ", ".join(n for n in needs if not self.ok(n))
            print(f"== {name}: skipped, {rec['skipped']}", flush=True)
            self.save()
            return False
        argv = [str(a) for a in argv]
        print(f"== {name}: {' '.join(argv)[:300]}", flush=True)
        t = time.monotonic()
        with open(log, "wb") as f:
            try:
                p = subprocess.Popen(argv, cwd=str(cwd), env=dict(self.env, **(env or {})), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                     start_new_session=not WIN)
                try:
                    rec["exit"] = p.wait(minutes * 60)
                except subprocess.TimeoutExpired:
                    rec["exit"], rec["timed_out_after_min"] = -1, minutes
                    if WIN:
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
                    else:
                        os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
            except OSError as exc:
                rec["exit"] = -2
                f.write(f"{type(exc).__name__}: {exc}\n".encode())
        rec["seconds"] = round(time.monotonic() - t, 1)
        tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-(12 if rec["exit"] == 0 else 60):]
        print("\n".join(tail) + f"\n-- {name}: exit {rec['exit']}, {rec['seconds']} s", flush=True)
        self.save()
        return rec["exit"] == 0

    # -------------------------------------------------------------------------------- steps shared by the jobs

    def python(self, name: str, args: list, minutes: float, needs: tuple = ("pip",), env: dict | None = None) -> bool:
        return self.run(name, [self.py, "-u", *args], minutes, needs, env)

    def setup(self) -> None:
        self.run("venv", [sys.executable, "-m", "venv", self.venv], 5)
        # wheels only, as on the laptop; scikit-fmm has no Linux wheel and is compiled there
        self.run("pip", [self.py, "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:" if WIN else "--prefer-binary",
                         "-r", "engine/requirements.txt", "-r", "engine/requirements-test.txt"], 15, ("venv",))
        self.run("pip_freeze", [self.py, "-m", "pip", "freeze", "--all"], 2, ("pip",))

    def ps(self, name: str, script: str, args: list, minutes: float, needs: tuple = (), env: dict | None = None) -> bool:
        return self.run(name, ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ROOT / script, *args], minutes, needs, env)


def tests(j: Job) -> None:
    j.setup()
    k, n = j.part
    files = [*sorted(ROOT.glob("engine/tests/unit/test_*.py")), *sorted(ROOT.glob("tools/t*/test_verify_T*.py"))]
    j.python("unit", ["-m", "pytest", "-q", "-rs", "--durations=25", "-p", "no:cacheprovider", *(f.relative_to(ROOT) for f in share(files, k, n))], 60)


def measure(j: Job) -> None:
    j.setup()
    r = "tools/run_T22.py"
    j.python("env", [r, "env"], 2)
    j.python("engine", [r, "engine"], 40)
    j.python("report", [r, "report"], 2)
    # verify_T22 cannot pass here (T1 wants laptop numbers, P1-P4 the page run of the other jobs): its lines are read, not its exit code
    j.python("verify_T22", ["tools/verify_T22.py"], 25)
    j.steps[-1]["informative"] = True
    judge(j)


def judge(j: Job, ui: bool = False) -> None:
    """verify_T22's own checks on this machine's numbers: every measured part must pass with nothing but the source set aside."""
    code = ("import sys; sys.path[:0] = ['tools', 'engine']; import verify_T22 as V; V.SOURCE = 'github-actions'; V.UI_SOURCE = %r; "
            "V.need.__defaults__ = ('github-actions', *V.need.__defaults__[1:]); "
            "want = %r; bad = 0\n"
            "for label, fn in V.checks(V.load('engine.json'), V.load('ui.json'), V.load('metrics.json')):\n"
            "    if label.split()[0] not in want: continue\n"
            "    ok, msg = fn(); bad += not ok; print('PASS' if ok else 'FAIL', label, '|', msg)\n"
            "sys.exit(bad)")
    want = ("P1", "P2", "P3", "P4") if ui else ("A13", "B13", "R1", "L1", "L2", "F1", "F2", "K1", "H1", "I1", "A9", "A10", "A11", "D1", "M1", "X1", "X2", "N1", "Q2")
    j.python("judge_page" if ui else "judge_engine", ["-c", code % ("webview2" if WIN else "chrome-cloud", want)], 5)


def page(j: Job) -> None:
    """The page run against the development sidecar in this machine's own Chrome: minutes instead of an installer build."""
    j.setup()
    r = "tools/run_T22.py"
    j.together(lambda: j.python("engine_parts", [r, "engine", *SHIPPED_PARTS], 10), lambda: j.python("e2edata", [r, "e2edata"], 5))
    user = j.work / "user_data"
    user.mkdir(exist_ok=True)
    (user / "online_data.json").write_text('{"enabled": false, "by": "t22_check"}', encoding="utf-8")
    log = j.out / "sidecar.log"
    with open(log, "wb") as f:
        p = subprocess.Popen([str(j.py), "-u", "-m", "rocketstudio.api"], cwd=str(ROOT / "engine"), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                             env=dict(j.env, ROCKETSTUDIO_USER_DATA=str(user)), start_new_session=not WIN)
        try:
            url = None
            for _ in range(120):
                m = re.search(r"open (http://127\.0\.0\.1:\d+/auth\?token=\S+)", log.read_text(encoding="utf-8", errors="replace"))
                if m or p.poll() is not None:
                    url = m and m.group(1)
                    break
                time.sleep(1)
            chrome = shutil.which("google-chrome") or shutil.which("chromium") or ""
            j.run("page_run", ["node", "tools/t22/e2e_T22.cjs", "--url", url or "none", "--out", "results/T22", "--source", "chrome-cloud", "--chrome", chrome], 30,
                  ("e2edata", "engine_parts"))
        finally:
            p.terminate()
            p.wait(30)
    log.write_text(re.sub(r"token=\S+", "token=...", log.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
    judge(j, ui=True)


def build(j: Job) -> None:
    j.together(j.setup, lambda: j.run("cargo_fetch", ["cargo", "fetch", "--locked", "--manifest-path", "app/src-tauri/Cargo.toml"], 10))
    r = "tools/run_T22.py"
    # the hybrid grids are made on the laptop (T19) and the package needs them: a stand-in made here, for this build only. The package also
    # needs results/T22/engine.json, which the laptop run measures: this machine's own numbers, for this build only
    j.together(lambda: j.python("grids", ["tools/t19/make_grids.py"], 30), lambda: j.python("e2edata", [r, "e2edata"], 5),
               lambda: j.python("engine_parts", [r, "engine", *SHIPPED_PARTS], 10))
    v = ["-Venv", j.venv, "-VenvT2", j.venv, "-InstallDir", j.work / "install"]
    j.ps("t2_venv", "tools/run_T2.ps1", ["-Stage", "venv", *v], 10, ("pip",))
    j.ps("t2_sidecar", "tools/run_T2.ps1", ["-Stage", "sidecar", *v], 40, ("t2_venv", "grids", "engine_parts", "cargo_fetch"))
    j.ps("t2_tauri", "tools/run_T2.ps1", ["-Stage", "tauri", *v], 25, ("t2_sidecar",))
    j.ps("t2_installer", "tools/run_T2.ps1", ["-Stage", "installer", *v], 25, ("t2_tauri",))
    user = j.work / "user_data"                      # a new user's folder, with Online data off as run_T22.ps1 sets it before its page run
    user.mkdir(exist_ok=True)
    (user / "online_data.json").write_text('{"enabled": false, "by": "t22_check"}', encoding="utf-8")
    j.ps("page_run", "tools/run_T6.ps1", ["-Stage", "e2e", "-Venv", j.venv, "-E2EScript", "tools\\t22\\e2e_T22.cjs", "-E2EOutDir", "results\\T22"], 45,
         ("t2_installer", "e2edata"), env={"ROCKETSTUDIO_USER_DATA": str(user)})
    judge(j, ui=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job", choices=("tests", "measure", "page", "build"))
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--part", default="1/1", choices=("1/1", "1/3", "2/3", "3/3"))
    a = ap.parse_args()
    if not os.environ.get("GITHUB_RUN_ID"):
        print("only for GitHub Actions: on the laptop run tools\\run_T22.ps1")
        return 2
    k, n = (int(x) for x in a.part.split("/"))
    j = Job(a.job, a.work.resolve(), (k, n))
    {"tests": tests, "measure": measure, "page": page, "build": build}[a.job](j)
    j.save()
    bad = [s["name"] for s in j.steps if s["exit"] != 0 and not s.get("informative")]
    print(f"{len(j.steps)} steps, failed or skipped: {', '.join(bad) or 'none'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
