"""Which linear algebra call stops Python on this machine: the calls of the Monte Carlo's split by source, on random numbers."""
import ctypes, glob, os, platform, subprocess, sys, threading, time
import numpy as np
def core():
    for f in glob.glob(os.path.join(os.path.dirname(np.__file__), "..", "numpy.libs", "*openblas*")):
        try:
            l = ctypes.CDLL(f)
            for n in ("scipy_openblas_get_corename64_", "openblas_get_corename64_", "scipy_openblas_get_corename"):
                if hasattr(l, n):
                    g = getattr(l, n); g.restype = ctypes.c_char_p; return g().decode()
        except OSError as e: return str(e)
    return "?"
def work(case, n, k):
    rng = np.random.default_rng(1); F = rng.standard_normal((n, k)); y = rng.standard_normal(n)
    for _ in range(30):
        if case == "lstsq": np.linalg.lstsq(F, y, rcond=None)
        elif case == "svd": np.linalg.svd(F, full_matrices=False)
        elif case == "qr": np.linalg.qr(F)
        elif case == "matvec": F @ F[0]; F.T @ y
        elif case == "matmat": F.T @ F
        elif case == "eigh": np.linalg.eigh(np.cov(F, rowvar=False))
        elif case == "chol": np.linalg.cholesky(np.cov(F, rowvar=False) + np.eye(k)); np.linalg.inv(np.cov(F, rowvar=False) + np.eye(k))
if len(sys.argv) > 1:
    case, n, k, where = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    if where == "main": work(case, n, k)
    else:
        t = threading.Thread(target=work, args=(case, n, k)); t.start(); t.join()
    sys.exit(0)
print(platform.platform(), os.environ.get("PROCESSOR_IDENTIFIER"), "numpy", np.__version__, "cpus", os.cpu_count(), "core", core(), flush=True)
t0 = time.time()
for ct in ("", "SkylakeX", "Haswell"):
    for case in ("lstsq", "svd", "qr", "matvec", "matmat", "eigh", "chol"):
        res = []
        for n, k in ((500, 47), (1000, 61)):
            for where in ("main", "thread"):
                e = dict(os.environ, PYTHONFAULTHANDLER="1"); e.pop("OPENBLAS_CORETYPE", None)
                if ct: e["OPENBLAS_CORETYPE"] = ct
                r = subprocess.run([sys.executable, __file__, case, str(n), str(k), where], env=e, capture_output=True, text=True)
                res.append(f"{n}x{k}/{where}:{r.returncode & 0xffffffff:#x}" if r.returncode else "ok")
                if r.returncode and len(sys.argv) == 1 and not globals().get("shown_" + case):
                    globals()["shown_" + case] = True; print(r.stderr[-1500:])
        print(f"{ct or 'own choice':10} {case:7} {' '.join(res)}  ({time.time() - t0:.0f} s)", flush=True)
