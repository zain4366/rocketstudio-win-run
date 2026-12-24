"""Where T21's Monte Carlo part stops Python on Windows: the part itself (smaller, 3-DOF), its main thread's calls written down one by one."""
import faulthandler, gzip, json, os, subprocess, sys, threading, time
ROOT = os.path.dirname(os.path.abspath(__file__))
MODES = {"plain": {}, "one-blas-thread": {"OPENBLAS_NUM_THREADS": "1"}, "debug-malloc": {"PYTHONMALLOC": "debug"}, "replay": {"REPLAY": "1"}, "no-trace": {"NOTRACE": "1"}}
if len(sys.argv) == 2:
    env = dict(os.environ, PYTHONFAULTHANDLER="1", ROCKET_T21_FULL="1", ROCKET_T21_SOURCE="diag", MPLBACKEND="Agg", PYTHONIOENCODING="utf-8", **MODES[sys.argv[1]])
    for k in range(2):
        t = time.time(); r = subprocess.run([sys.executable, "-u", __file__, sys.argv[1], "child"], env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(f"##### {sys.argv[1]} try {k + 1}: exit {r.returncode & 0xffffffff:#x} after {time.time() - t:.0f} s"); print(r.stdout[-1500:]); print(r.stderr[-2500:])
        if os.path.exists("trace.txt"): print("last calls:\n" + "".join(open("trace.txt", encoding="utf-8", errors="replace").readlines()[-45:]))
    sys.exit(0)
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "engine")]
import run_T21 as R
fd = os.open("trace.txt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC); main = threading.main_thread(); on = [False]
def prof(frame, ev, arg):
    if not on[0]: return
    f = frame.f_code.co_filename.replace("\\", "/")
    if "rocketstudio/mc/" in f or "run_T21" in f or "numpy/linalg" in f or "scipy" in f:
        what = getattr(arg, "__qualname__", arg.__class__.__name__) if ev.startswith("c_") else frame.f_code.co_name
        os.write(fd, f"{ev} {what} {f.rsplit('/', 1)[-1]}:{frame.f_lineno}\n".encode())
real = R._pool_runner; k = [0]; saved = json.load(gzip.open(os.path.join(ROOT, "rec3.json.gz"), "rt")) if os.environ.get("REPLAY") else None
def runner(workers, folder):
    if saved is None: pool, run = real(workers, folder)
    else: pool, run = type("P", (), {"stop": lambda s: None})(), None
    def run2(case, todo, on_result, cancel):
        on[0] = False; print("pool run", k[0], len(todo), flush=True)
        if saved is None: st = run(case, todo, on_result, cancel)
        else:
            st = saved[k[0]]["stats"]
            for r in saved[k[0]]["records"]: on_result(r)
        k[0] += 1; print("pool run done", flush=True); on[0] = True; return st
    return pool, run2
R._pool_runner = runner
if not os.environ.get("NOTRACE"): sys.setprofile(prof)
out = R.p_mc06(500, "3dof", 2); sys.setprofile(None); print("finished", out["runs_ok"], out["runs_ok_all"])
