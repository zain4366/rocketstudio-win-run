"""Where T21's Monte Carlo part stops Python on Windows. replay: the main thread's work alone, with recorded flights; real: the part itself, with a
memory image and the native call stack of the crash."""
import faulthandler, glob, gzip, json, os, platform, subprocess, sys, threading, time
ROOT = os.path.dirname(os.path.abspath(__file__)); mode = sys.argv[1]
JOB = {"OPENBLAS_CORETYPE": "Haswell", "NPY_DISABLE_CPU_FEATURES": "X86_V4 AVX512_ICL AVX512_SPR"}          # the measuring job's own settings
if len(sys.argv) == 2:
    env = dict(os.environ, PYTHONFAULTHANDLER="1", ROCKET_T21_FULL="1", ROCKET_T21_SOURCE="diag", MPLBACKEND="Agg", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    if "free" not in mode: env.update(JOB)
    if "zen" in mode: env["OPENBLAS_CORETYPE"] = "Zen"
    if "real" in mode: env.pop("PYTHONFAULTHANDLER")
    print("processor", platform.processor(), "cpus", os.cpu_count(), flush=True)
    for k in range(2 if "real" in mode else 6):
        t = time.time(); r = subprocess.run([sys.executable, "-u", __file__, mode, "child"], env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(f"##### {mode} try {k + 1}: exit {r.returncode & 0xffffffff:#x} after {time.time() - t:.0f} s", flush=True); print(r.stdout[-1200:]); print(r.stderr[-1500:], flush=True)
        if r.returncode and "real" in mode:
            dumps = sorted(glob.glob(r"C:\dumps\*.dmp"), key=os.path.getmtime); print("dumps", dumps)
            cdb = next(iter(glob.glob(r"C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe")), None); print("cdb", cdb)
            if dumps and cdb:
                q = subprocess.run([cdb, "-z", dumps[-1], "-y", r"srv*C:\sym*https://msdl.microsoft.com/download/symbols", "-c",
                                    ".lines;.ecxr;r;k 60;u @rip-30 @rip+20;!address @rsp;!teb;lm;~*k 12;q"], capture_output=True, text=True, errors="replace", timeout=900)
                print(q.stdout[:30000]); print(q.stderr[-1500:], flush=True)
            break
    sys.exit(0)
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "engine")]
import run_T21 as R
if "replay" in mode:
    k = [0]; saved = json.load(gzip.open(os.path.join(ROOT, "rec6.json.gz"), "rt"))
    def runner(workers, folder):
        def run2(case, todo, on_result, cancel):
            for r in saved[k[0]]["records"]: on_result(r)
            st = saved[k[0]]["stats"]; print("replayed", k[0], len(saved[k[0]]["records"]), flush=True); k[0] += 1; return st
        return type("P", (), {"stop": lambda s: None})(), run2
    R._pool_runner = runner
    for i in range(3):
        k[0] = 0; out = R.p_mc06(1000, "6dof", 4); print("round", i, out["runs_ok"], out["runs_ok_all"], flush=True)
else:
    real = R._pool_runner; n = [0]
    def runner(workers, folder):
        pool, run = real(workers, folder)
        def run2(case, todo, on_result, cancel):
            got = [0]; t = time.time()
            def cb(r):
                got[0] += 1; on_result(r)
                if got[0] % 100 == 0 or got[0] > len(todo) - 3: print("result", got[0], f"{time.time() - t:.0f} s", flush=True)
            st = run(case, todo, cb, cancel); print("pool run done", len(todo), flush=True); return st
        return pool, run2
    R._pool_runner = runner
    out = R.p_mc06(1000, "6dof", 4); print("finished", out["runs_ok"], out["runs_ok_all"])
