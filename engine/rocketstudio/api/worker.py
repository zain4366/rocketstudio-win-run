"""Engine worker process: `<sidecar> --worker <name>` (ADR-007; protocol in engines.py).

The worker keeps a private duplicate of its stdout pipe for the protocol and points file
descriptor 1 (and, on Windows, the process's standard output handle) at stderr before any engine
is imported. Anything CEA's Fortran runtime or another library prints therefore lands in the
engine log instead of corrupting the protocol.

Engines
  thermo  NASA CEA through rocketstudio.thermo (PRP-01, PRP-02)
  flight  RocketPy (temporary T2 pin; ADR-006 pins it in T3) with SciPy and netCDF4; T16: also the Monte Carlo pool's workers
          (ops mc_warm, mc_run)
  plugins the flight engine for one flight with the user's plugins (T25, FLT-16)
  echo, echo_failwarm   test engines for the protocol (engine/tests/unit/test_api_engines.py)
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from typing import Any

from .engines import PROTO, EngineError

SMOKE_CASE = {"propellants": {"fuel": [["RP-1", 1, 298.15]], "oxidizer": [["O2(L)", 1, 90.17]]},
              "of": 2.6, "pc": 7.0e6, "eps": 20.0, "model": "shifting"}


def _protocol_stream():
    fd = os.dup(1)
    os.dup2(2, 1)
    if os.name == "nt":
        try:
            import ctypes
            import msvcrt
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.SetStdHandle.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
            k32.SetStdHandle(0xFFFFFFF5, msvcrt.get_osfhandle(2))  # STD_OUTPUT_HANDLE = -11
        except Exception:  # noqa: BLE001 - best effort; the PROTO prefix still protects us
            pass
    sys.stdout = sys.stderr
    return os.fdopen(fd, "wb", buffering=0)


def _jsonable(x):
    """NumPy scalars and arrays to plain JSON values; anything else as text."""
    if hasattr(x, "tolist"):
        return x.tolist()
    if hasattr(x, "item"):
        return x.item()
    return str(x)


def _error_dict(exc: BaseException) -> dict[str, str]:
    if hasattr(exc, "as_dict"):
        try:
            d = exc.as_dict()
            return {k: str(d.get(k) or "") for k in ("code", "message", "why", "fix", "field")}
        except Exception:  # noqa: BLE001
            pass
    return {"code": "ENGINE_ERROR", "message": str(exc) or type(exc).__name__,
            "why": type(exc).__name__, "fix": "", "field": ""}


# ------------------------------------------------------------------------------ engines

class EchoHandler:
    def warm(self) -> dict[str, Any]:
        return {"engine": "echo", "pid": os.getpid()}

    def op_progress(self, args):
        for i in range(int(args.get("n", 3))):
            self._emit({"fraction": (i + 1) / int(args.get("n", 3)), "message": f"step {i + 1}"})
            time.sleep(float(args.get("dt", 0.0)))
        return {"done": True}

    def op_pipeline_rerun(self, args):
        return pipeline_rerun(args, getattr(self, "_emit", None))

    def op_replay_attitude(self, args):
        from rocketstudio.flight import replay
        return replay.attitude(args)

    def op_pipeline_solve(self, args):
        return pipeline_solve(args, getattr(self, "_emit", None))

    def op_echo(self, args):
        return args

    def op_print(self, args):
        print(args.get("text", "noise"), flush=True)
        os.write(1, b"raw write on fd 1\n")
        return {"printed": True}

    def op_fail(self, args):
        raise EngineError(str(args.get("code", "FAIL")), "requested failure", field=str(args.get("field", "")))

    def op_crash(self, args):
        os._exit(int(args.get("exit_code", 3)))

    def op_sleep(self, args):
        time.sleep(float(args.get("s", 1.0)))
        return {"slept": float(args.get("s", 1.0))}


class EchoFailWarm(EchoHandler):
    def warm(self):
        raise RuntimeError("warm-up failed on purpose (test engine)")


class ThermoHandler:
    """NASA CEA. Warm-up imports CEA, loads its data and solves SMOKE_CASE once, because the
    first solve builds the solver (~0.3-0.4 s in T1); after that a point takes milliseconds."""

    def warm(self):
        t = time.perf_counter()
        from rocketstudio import thermo
        import numpy
        self.thermo = thermo
        t_imp = time.perf_counter() - t
        self._solve(SMOKE_CASE)
        return {"engine": "thermo", "source": thermo.source_tag(), "cea_version": thermo.cea_version(),
                "cea_data_dir": thermo.cea_data_dir(), "numpy": numpy.__version__,
                "import_s": t_imp, "warm_s": time.perf_counter() - t}

    def _solve(self, a):
        return self.thermo.rocket(a["propellants"], of=float(a["of"]), pc=float(a["pc"]),
                                  eps=None if a.get("eps") is None else float(a["eps"]),
                                  pe=None if a.get("pe") is None else float(a["pe"]),
                                  model=str(a.get("model", "shifting")),
                                  ambient_p=float(a.get("ambient_p", 101325.0)))

    def op_rocket(self, args):
        """PRP-01/PRP-02 rocket point. `fresh` clears the solver cache first, which repeats
        exactly what T1's env stage did for smoke_lox_rp1 (verify_T2 K6)."""
        if args.get("fresh"):
            self.thermo.clear_cache()
        r = self._solve(args)
        return {"summary": r.summary(), "warnings": list(r.warnings), "solve_time_s": r.solve_time_s,
                "fresh": bool(args.get("fresh")), "cea_data_dir": self.thermo.cea_data_dir()}

    def op_pipeline_rerun(self, args):
        return pipeline_rerun(args, getattr(self, "_emit", None))

    def op_replay_attitude(self, args):
        from rocketstudio.flight import replay
        return replay.attitude(args)

    def op_pipeline_solve(self, args):
        return pipeline_solve(args, getattr(self, "_emit", None))

    def op_sweep_chunk(self, args):
        """PRP-03 (T7): a chunk of sweep points, each through the PRP-06 chain."""
        from rocketstudio.propellants import sweep
        return sweep.solve_chunk(args["common"], args["points"], args.get("sources"), args.get("custom"))


class ThermoTablesHandler:
    """Test engine "thermo_tables": answers the thermo operations of the T7 routes from the embedded
    tables and the screening estimate, without NASA CEA (cloud tests; never used by the app).
    `delay` in the request slows each point down so that cancel can be tested."""

    SOURCES = ("table", "screening")

    def warm(self):
        from rocketstudio.propellants import tables
        return {"engine": "thermo_tables", "tables": len(tables.tables()), "pid": os.getpid()}

    def op_sweep_chunk(self, args):
        from rocketstudio.propellants import sweep
        rows = []
        for pt in args["points"]:
            if args["common"].get("options", {}).get("test_delay_s"):
                time.sleep(float(args["common"]["options"]["test_delay_s"]))
            com = dict(args["common"], options={})
            rows.extend(sweep.solve_chunk(com, [pt], self.SOURCES, args.get("custom")))
        return rows

    def op_pipeline_rerun(self, args):
        return pipeline_rerun(args, getattr(self, "_emit", None))

    def op_replay_attitude(self, args):
        from rocketstudio.flight import replay
        return replay.attitude(args)

    def op_pipeline_solve(self, args):
        return pipeline_solve(dict(args, settings={"thermo_sources": list(self.SOURCES)}), getattr(self, "_emit", None))


class _WorkerJobContext:
    """What core.pipeline expects of a job context, inside a worker: progress goes back to the
    sidecar as protocol messages; cancel is the sidecar killing this process (interrupt())."""

    job_id = ""
    cancelled = False

    def __init__(self, emit):
        self._emit = emit

    def progress(self, fraction: float, message: str = "") -> None:
        if self._emit:
            self._emit({"fraction": min(1.0, max(0.0, float(fraction))), "message": str(message)})

    def check_cancelled(self) -> None:
        return None

    def on_cancel(self, callback) -> None:
        return None


def pipeline_solve(args: dict, emit, job_ctx=None) -> dict:
    """SH-06 / API-01 in a worker (T6): the T5 pipeline on a project document, as
    `python -m rocketstudio solve <module> <project>` does it. Progress per module. `job_ctx`
    (T8): the sidecar job context when this runs in the sidecar process itself (the fallback when
    the engine is down), so that cancel reaches long solid motor computations."""
    from rocketstudio.core import pipeline, state
    from rocketstudio.core.store import RunStore
    from rocketstudio.io import project_file
    proj = project_file.loads(str(args["document"]))
    module = str(args["module"])
    ctx = job_ctx if job_ctx is not None else _WorkerJobContext(emit)
    st = args.get("store")
    store = RunStore() if st == "default" else (RunStore(st) if st else None)
    if store is not None:
        from rocketstudio.cfd_host.frames import FOLDER
        ctx.frames_folder = store.path.parent / FOLDER                     # T31: where a sudden start keeps its pictures in time
    outs = []
    try:
        order = pipeline.plan(proj, module)
        for i, m in enumerate(order):
            ctx.progress(i / len(order), f"solving {m} ({i + 1} of {len(order)})")
            last = m == module
            res = pipeline.solve(proj, m, store=store, use_cache=bool(args.get("use_cache", True)),
                                 force=bool(args.get("force")) and last, upstream=False, ctx=ctx,
                                 settings=args.get("settings") if last else None)
            outs.extend(res)
            if any(o.status == "failed" for o in res):
                break
        ctx.progress(1.0, "solved")
    finally:
        if store is not None:
            store.close()
    return {"document": project_file.dumps(proj), "outcomes": [o.as_dict() for o in outs],
            "states": state.statuses(proj)}


def pipeline_rerun(args: dict, emit) -> dict:
    """T31 (EXP-03): a stored case once more in this worker, compared with what is stored."""
    from rocketstudio.core import pipeline
    from rocketstudio.core.store import RunStore
    with RunStore(str(args["store"])) as store:
        return pipeline.rerun(store, int(args["run"]), ctx=_WorkerJobContext(emit))


class FlightHandler:
    """RocketPy 6-DOF with SciPy and netCDF4 loaded (the T2 prompt's package list)."""

    def warm(self):
        t = time.perf_counter()
        from rocketstudio.flight import examples
        self.examples = examples
        info = examples.versions()
        info.update(engine="flight", netcdf_selftest=examples.netcdf_selftest(),
                    warm_s=time.perf_counter() - t)
        return info

    def op_calisto_example(self, args):
        return self.examples.calisto_example()

    def op_pipeline_rerun(self, args):
        return pipeline_rerun(args, getattr(self, "_emit", None))

    def op_replay_attitude(self, args):
        from rocketstudio.flight import replay
        return replay.attitude(args)

    def op_pipeline_solve(self, args):
        """T15: the pipeline in the flight worker (RocketPy is warm here); FLT-01 runs."""
        return pipeline_solve(args, getattr(self, "_emit", None))

    def op_avionics(self, args):
        """T23 FLT-21: the sensors' readings along the project's flight, as CSV text."""
        from rocketstudio.flight import avionics
        return avionics.export(str(args["document"]), args.get("config"), str(args.get("title") or ""))

    def op_study(self, args):
        """T25 (API-04): the cases of an agent's study, one after another; the project itself is not changed."""
        from rocketstudio import batch
        from rocketstudio.io import project_file
        t = batch.run(project_file.loads(str(args["document"])), args["cases"], args.get("results"))
        return {"outputs": t.outputs, "rows": t.rows}

    def op_mc_warm(self, args):
        """T16 (PLAN 8.9 warm pool): one short flight, so the first Monte Carlo run is not the slow first flight."""
        from rocketstudio.mc import runner
        return runner.warm()

    def op_mc_run(self, args):
        """T16 MC-02: one Monte Carlo run of a case file (read once per worker, by key)."""
        from rocketstudio.mc import runner
        return runner.run_one(runner.load_case(str(args["case_path"]), str(args["case_key"])), int(args["index"]))

    def op_finder(self, args):
        """T23a MOT-05: a few motors flown in the project's rocket (api/t23a.py)."""
        from rocketstudio.api import t23a
        return t23a.op_finder(args)

    def op_calibrate(self, args):
        """T23a FLT-23: the drag correction from a measured apogee."""
        from rocketstudio.api import t23a
        return t23a.op_calibrate(args, self._step)

    def op_field_day(self, args):
        """T23a FLT-24: the project flown in the weather at hand, with a quick landing ellipse."""
        from rocketstudio.api import t23a
        return t23a.op_field_day(args, self._step)

    def _step(self, fraction, message):
        self._emit({"fraction": fraction, "message": message})


class PluginHandler(FlightHandler):
    """T25 (FLT-16): the flight engine for one flight, or one Monte Carlo (T32a), with the user's plugins, thrown away after it (rocketstudio.plugins.process)."""

    def op_arm(self, args):
        from rocketstudio.plugins import guard, host

        def on_timeout(plugin: str, hook: str, limit_s: float) -> None:
            self._fail(guard.timeout_error(plugin, hook, limit_s))
            os._exit(guard.EXIT)
        host.permit(args, on_timeout)
        return {"limit_s": args.get("limit_s")}

    def op_mc_run(self, args):
        """T32a (FLT-16, MC-02): a run of a Monte Carlo with plugins; each request says what this worker may run, because a worker that a plugin brought down starts again knowing nothing."""
        self.op_arm(args["plugins"])
        return super().op_mc_run(args)


class OptHandler:
    """T30 (OPT-01, 03, 05): the design optimiser's studies, in a process of their own (api/t30.py), so the Flight page's engine stays free. NASA CEA and
    RocketPy load when a study first needs them."""

    def warm(self):
        t = time.perf_counter()
        import scipy.optimize  # noqa: F401 - COBYQA and SLSQP

        from rocketstudio.opt import module  # noqa: F401
        return {"engine": "opt", "warm_s": time.perf_counter() - t}

    def op_opt_run(self, args):
        from rocketstudio.api import t30
        return t30.op_run(args, self._emit)


class BenchHandler:
    """T30a (FLT-25): a flight's sensor readings to a flight computer at their own moments, in a process of their own (api/t30a.py). RocketPy loads when a test first needs it."""

    def warm(self):
        t = time.perf_counter()
        from rocketstudio.bench import runner  # noqa: F401
        return {"engine": "bench", "warm_s": time.perf_counter() - t}

    def op_bench_run(self, args):
        from rocketstudio.api import t30a
        return t30a.op_run(args, self._emit)


HANDLERS = {"echo": EchoHandler, "echo_failwarm": EchoFailWarm,
            "thermo": ThermoHandler, "flight": FlightHandler, "thermo_tables": ThermoTablesHandler, "plugins": PluginHandler, "opt": OptHandler, "bench": BenchHandler}


# ------------------------------------------------------------------------------ loop

def run(name: str) -> int:
    out = _protocol_stream()

    def send(msg: dict) -> None:
        out.write((PROTO + json.dumps(msg, default=_jsonable) + "\n").encode("utf-8"))

    send({"type": "hello", "pid": os.getpid(), "engine": name})
    cls = HANDLERS.get(name)
    if cls is None:
        send({"type": "fatal", "error": {"code": "UNKNOWN_ENGINE", "message": f"no engine {name!r}",
                                         "why": "", "fix": "", "field": ""}})
        return 2
    try:
        handler = cls()
        info = handler.warm()
    except Exception as exc:  # noqa: BLE001 - reported to the sidecar, then exit
        traceback.print_exc()
        d = _error_dict(exc)
        send({"type": "fatal", "error": {"code": "WARMUP_FAILED",
                                         "message": f"{name} engine failed to start: {d['message']}",
                                         "why": d["why"], "fix": "see the engine log", "field": ""}})
        return 1
    send({"type": "ready", "info": info})
    for raw in sys.stdin.buffer:
        text = raw.decode("utf-8", "replace").strip()
        if not text.startswith(PROTO):
            continue
        try:
            req = json.loads(text[len(PROTO):])
        except ValueError:
            continue
        rid, op = req.get("id"), str(req.get("op", ""))
        fn = getattr(handler, "op_" + op, None) if op.isidentifier() else None
        if fn is None:
            send({"id": rid, "ok": False, "error": {"code": "UNKNOWN_OP", "message": f"{name} has no "
                                                    f"operation {op!r}", "why": "", "fix": "", "field": ""}})
            continue
        handler._emit = lambda m, rid=rid: send({"id": rid, "type": "progress", **m})
        handler._fail = lambda d, rid=rid: send({"id": rid, "ok": False, "error": d})
        try:
            send({"id": rid, "ok": True, "result": fn(req.get("args") or {})})
        except Exception as exc:  # noqa: BLE001 - every error goes back with the error shape
            traceback.print_exc()
            send({"id": rid, "ok": False, "error": _error_dict(exc)})
    return 0
