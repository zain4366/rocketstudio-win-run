"""The native call stack of the crash: the replay under Windows' own debugger."""
import os, platform, subprocess, sys
ROOT = os.path.dirname(os.path.abspath(__file__))
env = dict(os.environ, ROCKET_T21_FULL="1", ROCKET_T21_SOURCE="diag", MPLBACKEND="Agg", PYTHONIOENCODING="utf-8", OPENBLAS_CORETYPE="Haswell",
           NPY_DISABLE_CPU_FEATURES="X86_V4 AVX512_ICL AVX512_SPR")
print("processor", platform.processor(), flush=True)
cmd = ".echo ==BREAK; .lastevent; r; u @rip-40 @rip+10; k 40; .echo ==STACK; !address @rsp; .echo ==MODULES; lm; q"
r = subprocess.run([r"C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe", "-g", "-G", "-c", cmd, sys.executable, "-u", os.path.join(ROOT, "diag6.py"), "replay-1", "child"],
                   env=env, cwd=ROOT, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=600)
o = r.stdout; i = o.find("==BREAK"); print("exit", r.returncode, "length", len(o)); print(o[:600]); print(o[max(0, i - 1500):i + 16000] if i >= 0 else o[-3000:])
