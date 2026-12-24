"""run_T3: T3 flight-baseline measurements (one stage per call; tools/run_T3.ps1 drives it).

Stages
  env         results/T3/env.json: Python, RocketPy and its requirements, CPU
  analytic    V-FLT-10/11 closed forms vs RocketPy and our 3-DOF
  validation  V-FLT-01..03: our pipeline vs RocketPy's own notebook re-run vs published vs measured
  set         10-rocket set: RocketPy (our adapter) vs our 3-DOF apogee; 3-DOF run time
  timing      RocketPy: one flight; 100 dispersed flights serial and with process pools 2/4/6/8
  offline_tour  a few RocketPy flights for the pktmon capture (tools/offline_check.ps1 -Tour)
  report      results/T3/metrics.json + tables in results/T3/summary.md + scaling plot
  all         env analytic validation set timing report

Every RocketPy flight runs inside rocketpy_adapter.NetworkGuard; the guard counts are summed into
metrics.json["offline"] (verify_T3 F10). Raw stage outputs: results/T3/raw/<stage>.json.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
OUT = Path(os.environ.get("T3_DEV_OUT", ROOT / "results" / "T3"))   # dev override only
RAW = OUT / "raw"
CASES = ROOT / "validation" / "cases"
VALIDATION = ("V-FLT-01", "V-FLT-02", "V-FLT-03")
SET = VALIDATION + tuple(f"V-FLT-2{i}" for i in range(1, 8))
POOLS = (2, 4, 6, 8)
N_FLIGHTS = int(os.environ.get("T3_DEV_N_FLIGHTS", "100"))   # dev override only; verify_T3 requires 100
MASTER_SEED = 42          # PLAN 8.9
TIMING_CASE = "V-FLT-21"  # Calisto: full flight to landing with two parachutes


def rel(a, b):
    return (a - b) / b


def save(name, obj):
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / f"{name}.json").write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def load(name):
    p = RAW / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def code_hash() -> str:
    """Hash of everything the measured numbers depend on (verify_T3 F11)."""
    h = hashlib.sha256()
    # Sorted by the relative POSIX path, case-sensitive: Windows sorts Path objects case-insensitively,
    # which gave a different hash for identical files on the laptop and in the cloud (T3, 2026-11-09).
    rel = lambda p: p.relative_to(ROOT).as_posix()  # noqa: E731
    files = sorted((ROOT / "engine" / "rocketstudio" / "flight").glob("*.py"), key=rel)
    # T12: the set's pitch term takes CN_alpha and CP from rocketstudio.aero (and its design model)
    files += sorted((ROOT / "engine" / "rocketstudio" / "aero").glob("*.py"), key=rel)
    files += sorted((ROOT / "engine" / "rocketstudio" / "design").glob("*.py"), key=rel)
    files += [ROOT / "data" / "aero" / "roughness.json"]
    files += sorted((p for p in CASES.glob("V-FLT-*/*") if p.is_file()), key=rel)
    files += [ROOT / "tools" / "run_T3.py", ROOT / "engine" / "requirements.txt"]
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


# --------------------------------------------------------------------------------------- env

def stage_env():
    from importlib.metadata import requires, version
    import numpy
    import scipy

    reqs = []
    for r in requires("rocketpy") or []:
        if "extra ==" in r:
            continue
        reqs.append(re.split(r"[<>=!~;\s\[]", r, maxsplit=1)[0])
    cpu = {"processor": platform.processor(), "logical_cpus": os.cpu_count()}
    if os.name == "nt":
        try:
            ps = ("Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,"
                  "MaxClockSpeed | ConvertTo-Json")
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60)
            cpu["win32_processor"] = json.loads(out.stdout)
        except Exception as exc:  # noqa: BLE001
            cpu["win32_processor_error"] = str(exc)
    env = {
        "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version, "platform": platform.platform(),
        "rocketpy_version": version("rocketpy"), "rocketpy_requires": reqs,
        "installed": {n: version(n) for n in ["numpy", "scipy", "matplotlib", "netCDF4", "requests", "pytz",
                                              "simplekml", "dill", "cftime"]},
        "numpy": numpy.__version__, "scipy": scipy.__version__, "cpu": cpu,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "env.json").write_text(json.dumps(env, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(env, indent=2))


# --------------------------------------------------------------------------------------- helpers

def _rocketpy_flight(case, guard_tot, **kw):
    from rocketpy import Flight
    from rocketstudio.flight import rocketpy_adapter as rpa
    with rpa.NetworkGuard() as g:
        b = rpa.build(case)
        t0 = time.perf_counter()
        fl = Flight(rocket=b.rocket, environment=b.environment, **{**b.flight_kwargs, **kw})
        dt = time.perf_counter() - t0
        res = rpa.results(fl, b)
    guard_tot["flights"] += 1
    guard_tot["attempts"] += g.attempts
    guard_tot["examples"] += g.examples
    return fl, b, res, dt


def _guard():
    return {"flights": 0, "attempts": 0, "examples": []}


# --------------------------------------------------------------------------------------- analytic

def stage_analytic():
    from rocketstudio.flight import cases, fast3dof as F, rocketpy_adapter as rpa
    guard = _guard()
    rows = []
    for cid in ("V-FLT-10", "V-FLT-11"):
        c = cases.load(CASES / cid)
        a = c["analytic"]
        Fn, m0, mp, tb, g = a["thrust_N"], a["m0_kg"], a["propellant_kg"], a["burn_time_s"], a["g_m_s2"]
        mdot = mp / tb
        ve = Fn / mdot
        m = m0 - mp
        vb = ve * math.log(m0 / m) - g * tb
        hb = ve * tb - 0.5 * g * tb ** 2 - ve * (m / mdot) * math.log(m0 / m)
        ref = {"burnout_altitude_m": hb, "burnout_speed_m_s": vb,
               "apogee_altitude_m": hb + vb ** 2 / (2 * g), "apogee_time_s": tb + vb / g}
        fl, b, res, _ = _rocketpy_flight(c, guard, terminate_on_apogee=True)
        elev = b.environment.elevation
        rp = {"burnout_altitude_m": float(fl.z(tb) - elev), "burnout_speed_m_s": float(fl.speed(tb)),
              "apogee_altitude_m": res["apogee_agl_m"], "apogee_time_s": res["apogee_time_s"]}
        r3 = F.simulate(rpa.fast3dof_input(c, env=b.environment))
        f3 = {"burnout_altitude_m": r3.burnout_altitude_agl_m, "burnout_speed_m_s": r3.burnout_speed_m_s,
              "apogee_altitude_m": r3.apogee_agl_m, "apogee_time_s": r3.apogee_time_s}
        qs = ("burnout_altitude_m", "burnout_speed_m_s") if cid == "V-FLT-10" else ("apogee_altitude_m", "apogee_time_s")
        for q in qs:
            for eng, val in (("rocketpy", rp[q]), ("fast3dof", f3[q])):
                rows.append({"id": cid, "engine": eng, "quantity": q, "value": val, "reference": ref[q],
                             "rel_err": rel(val, ref[q])})
                print(f"{cid} {eng:8s} {q:20s} {val:12.5f} vs {ref[q]:12.5f}  {100 * rel(val, ref[q]):+.6f} %")
    save("analytic", {"rows": rows, "guard": guard})


# --------------------------------------------------------------------------------------- validation

NB_RUNNER = (
    "import json, runpy, sys\n"
    "sys.path.insert(0, sys.argv[2])\n"
    "from rocketstudio.flight.rocketpy_adapter import NetworkGuard\n"
    "with NetworkGuard() as g:\n"
    "    runpy.run_path(sys.argv[1], run_name='__main__')\n"
    "print('T3_GUARD ' + json.dumps({'attempts': g.attempts, 'examples': g.examples}))\n"
)


def run_notebook(cid):
    nb = CASES / cid / "notebook_rocketpy.py"
    env = dict(os.environ, MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, "-c", NB_RUNNER, str(nb), str(ROOT / "engine")],
                       capture_output=True, text=True, env=env, cwd=str(nb.parent), timeout=1800)
    dt = time.perf_counter() - t0
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"notebook_{cid}.log").write_text(p.stdout + p.stderr, encoding="utf-8")
    res = guard = None
    for ln in p.stdout.splitlines():
        if ln.startswith("T3_RESULT "):
            res = json.loads(ln[10:])
        if ln.startswith("T3_GUARD "):
            guard = json.loads(ln[9:])
    if res is None or guard is None:
        raise RuntimeError(f"{cid}: notebook re-run failed (log results/T3/logs/notebook_{cid}.log)")
    return res, guard, dt


def stage_validation():
    from rocketstudio.flight import cases
    guard = _guard()
    rows, measured, details = [], [], []
    for cid in VALIDATION:
        c = cases.load(CASES / cid)
        _, _, ours, t_flight = _rocketpy_flight(c, guard)
        nb, nb_guard, t_nb = run_notebook(cid)
        guard["flights"] += 1
        guard["attempts"] += nb_guard["attempts"]
        guard["examples"] += nb_guard["examples"]
        pub = json.loads((CASES / cid / "published.json").read_text(encoding="utf-8"))["values"]
        for q in ("apogee_agl_m", "max_speed_m_s", "apogee_time_s"):
            r = {"id": cid, "name": c["name"], "quantity": q, "ours": ours[q], "notebook_rerun": nb[q],
                 "published": pub.get(q), "rel_vs_rerun": rel(ours[q], nb[q]),
                 "rel_vs_published": rel(ours[q], pub[q]) if pub.get(q) else None}
            rows.append(r)
            print(f"{cid} {q:15s} ours {ours[q]:10.4f}  rerun {nb[q]:10.4f} ({100 * r['rel_vs_rerun']:+.4f} %)"
                  f"  published {pub.get(q)} ({100 * (r['rel_vs_published'] or 0):+.4f} %)")
        m = c["measured"]
        measured.append({"id": cid, "name": c["name"], "quantity": "apogee_agl_m", "ours": ours["apogee_agl_m"],
                         "measured": m["apogee_agl_m"], "rel_err": rel(ours["apogee_agl_m"], m["apogee_agl_m"]),
                         "notebook_measured": nb["measured_apogee_agl_m"], "method": m["method"]})
        if m.get("max_vz_m_s") is not None:
            measured.append({"id": cid, "name": c["name"], "quantity": "max_vz_m_s", "ours": None,
                             "measured": m["max_vz_m_s"], "notebook_measured": nb["measured_max_vz_m_s"]})
        details.append({"id": cid, "ours": ours, "notebook": nb, "published": pub, "flight_s": t_flight,
                        "notebook_wall_s": t_nb})
    save("validation", {"rows": rows, "measured": measured, "details": details, "guard": guard})


# --------------------------------------------------------------------------------------- set

def stage_set():
    from rocketstudio.flight import cases, fast3dof as F, rocketpy_adapter as rpa
    guard = _guard()
    rows = []
    loads = [machine_load("before set")]
    for cid in SET:
        c = cases.load(CASES / cid)
        _, b, rp, t_rp = _rocketpy_flight(c, guard)
        t0 = time.perf_counter()
        inp = rpa.fast3dof_input(c, env=b.environment)
        t_inp = time.perf_counter() - t0
        F.simulate(inp)                                           # warm-up (tables, caches)
        ts = []
        for _ in range(7):
            t0 = time.perf_counter()
            r3v = F.simulate(inp)
            ts.append(time.perf_counter() - t0)
        air = F.simulate(F.Fast3DofInput(**{**inp.__dict__, "attitude": "airflow"}))
        # T12: the pitch (weathercocking) term from CN_alpha and the static margin (rocketstudio.aero)
        inp_p = rpa.fast3dof_input(c, env=b.environment, attitude="pitch")
        F.simulate(inp_p)
        tp = []
        for _ in range(7):
            t0 = time.perf_counter()
            r3 = F.simulate(inp_p)
            tp.append(time.perf_counter() - t0)
        th_t, th_f = cases.read_thrust(c)
        pt = rpa.pitch_terms(c, th_t, th_f)
        row = {"id": cid, "name": c["name"], "apogee_rocketpy_m": rp["apogee_agl_m"], "apogee_3dof_m": r3.apogee_agl_m,
               "attitude": "pitch", "rel_err": rel(r3.apogee_agl_m, rp["apogee_agl_m"]),
               "apogee_3dof_velocity_m": r3v.apogee_agl_m, "rel_err_velocity_attitude": rel(r3v.apogee_agl_m, rp["apogee_agl_m"]),
               "rel_err_airflow_attitude": rel(air.apogee_agl_m, rp["apogee_agl_m"]),
               "margin_ours_cal": pt["margin_t0_cal"], "cna_ours": pt["cna"], "cp_ours_m": pt["cp_x_m"],
               "max_aoa_burn_deg": r3.method.get("max_angle_of_attack_deg"),
               "t3dof_pitch_ms": 1e3 * statistics.median(tp), "t3dof_pitch_worst_ms": 1e3 * max(tp),
               "apogee_time_rocketpy_s": rp["apogee_time_s"], "apogee_time_3dof_s": r3.apogee_time_s,
               "max_speed_rocketpy_m_s": rp["max_speed_m_s"], "max_speed_3dof_m_s": r3.max_speed_m_s,
               "max_mach": rp["max_mach"], "burn_time_s": rp["burnout_time_s"],
               "static_margin_t0_cal": rp["static_margin_t0_cal"], "atmosphere": c["environment"]["atmosphere"]["model"],
               "t3dof_ms": 1e3 * statistics.median(ts), "t3dof_input_ms": 1e3 * t_inp, "t_rocketpy_s": t_rp}
        rows.append(row)
        print(f"{cid} {c['name'][:34]:34s} RocketPy {rp['apogee_agl_m']:9.1f}  3-DOF pitch {r3.apogee_agl_m:9.1f} "
              f"({100 * row['rel_err']:+.2f} %, gravity turn {100 * row['rel_err_velocity_attitude']:+.2f} %)  margin ours "
              f"{pt['margin_t0_cal']:.2f} vs RocketPy {rp['static_margin_t0_cal']:.2f} cal  Mach {rp['max_mach']:.2f}  "
              f"burn {rp['burnout_time_s']:.2f} s  3-DOF {row['t3dof_ms']:.1f} ms (pitch {row['t3dof_pitch_ms']:.1f})  RocketPy {t_rp:.2f} s")
    loads.append(machine_load("after set"))
    save("set", {"rows": rows, "guard": guard, "machine_load": loads})


# --------------------------------------------------------------------------------------- timing

def dispersed_case(i):
    """Run i of the 100-flight timing batch: Calisto with seeded dispersions (PLAN 8.9 seeding)."""
    import numpy as np
    from rocketstudio.flight import cases
    c = cases.load(CASES / TIMING_CASE)
    rng = np.random.default_rng(np.random.SeedSequence([MASTER_SEED, i]))
    c["rocket"]["mass_kg"] *= 1 + 0.005 * rng.standard_normal()
    c["launch"]["inclination_deg"] += 1.0 * rng.standard_normal()
    c["launch"]["heading_deg"] += 3.0 * rng.standard_normal()
    k = 1 + 0.15 * rng.standard_normal()
    for lv in c["environment"]["atmosphere"]["levels"]:
        lv["wind_speed_m_s"] *= k
    return c


def fly_one(i):
    """Worker task (top level so Windows 'spawn' pools can pickle it). Python errors are returned,
    not raised, so one bad flight cannot break the pool."""
    try:
        from rocketpy import Flight
        from rocketstudio.flight import rocketpy_adapter as rpa
        c = dispersed_case(i)
        with rpa.NetworkGuard() as g:
            b = rpa.build(c)
            fl = Flight(rocket=b.rocket, environment=b.environment, **b.flight_kwargs)
            out = (float(fl.apogee), float(fl.apogee_time), float(fl.max_speed), float(fl.x_impact),
                   float(fl.y_impact), float(fl.t_final))
        return i, out, g.attempts, g.examples
    except Exception as exc:  # noqa: BLE001
        return i, f"ERROR {type(exc).__name__}: {exc}", 0, []


def warm(_):
    import rocketpy  # noqa: F401
    from rocketstudio.flight import rocketpy_adapter  # noqa: F401
    return os.getpid()


_LOAD_PS = (
    "$os = Get-CimInstance Win32_OperatingSystem; "
    "$cpu = (Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average; "
    "$n = [Environment]::ProcessorCount; "
    "$top = (Get-Counter '\\Process(*)\\% Processor Time' -ErrorAction SilentlyContinue).CounterSamples | "
    "Where-Object { $_.InstanceName -notin @('_total', 'idle') } | Sort-Object CookedValue -Descending | "
    "Select-Object -First 6 @{n='name'; e={$_.InstanceName}}, @{n='cpu_pct'; e={[math]::Round($_.CookedValue / $n, 1)}}; "
    "$pw = (Get-CimInstance -Namespace root/cimv2 -ClassName Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1).BatteryStatus; "
    "@{cpu_load_pct = $cpu; free_mb = [math]::Round($os.FreePhysicalMemory / 1024); "
    "total_mb = [math]::Round($os.TotalVisibleMemorySize / 1024); battery_status = $pw; top = $top} | ConvertTo-Json -Depth 3"
)


def machine_load(label):
    """Snapshot of CPU load, free memory and the busiest processes (Windows), to judge timings."""
    snap = {"label": label, "time": time.strftime("%H:%M:%S")}
    if os.name == "nt":
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", _LOAD_PS], capture_output=True,
                                 text=True, timeout=60)
            snap.update(json.loads(out.stdout))
        except Exception as exc:  # noqa: BLE001
            snap["error"] = str(exc)
    else:
        snap["loadavg"] = os.getloadavg()
    top = ", ".join(f"{t['name']} {t['cpu_pct']} %" for t in (snap.get("top") or []) if isinstance(t, dict))
    print(f"[load {label}] cpu {snap.get('cpu_load_pct')} %  free {snap.get('free_mb')} of {snap.get('total_mb')} MB"
          f"  battery_status {snap.get('battery_status')}  top: {top}", flush=True)
    return snap


class PoolTimeout(RuntimeError):
    pass


def _pool_timeout_s(serial_s: float) -> float:
    """Watchdog for one pool: 3 x the serial batch, at least 5 min (dev override for tests)."""
    return float(os.environ.get("T3_DEV_POOL_TIMEOUT", max(300.0, 3.0 * serial_s)))


def _kill_pool(ex):
    """Terminate a pool's workers (a hung or broken pool) without waiting on them."""
    for proc in list((getattr(ex, "_processes", None) or {}).values()):
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
    try:
        ex.shutdown(wait=False, cancel_futures=True)
    except Exception:  # noqa: BLE001
        pass


def _run_pool(n, ref, timeout_s):
    """One pool size: spawn n workers, warm them (import RocketPy), run the batch.

    No max_tasks_per_child: with it, Python 3.12's ProcessPoolExecutor hung on Windows (laptop
    run 2, every attempt, at the first pool). Each wait has a watchdog; on timeout the workers are
    terminated and PoolTimeout is raised, so a pool can fail but never hang."""
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor, wait
    t0 = time.perf_counter()
    ex = ProcessPoolExecutor(max_workers=n, mp_context=mp.get_context("spawn"))
    try:
        warm_f = [ex.submit(warm, k) for k in range(n)]
        _, pending = wait(warm_f, timeout=timeout_s)
        if pending:
            raise PoolTimeout(f"{len(pending)} of {n} workers not started after {timeout_s:.0f} s")
        pids = {f.result() for f in warm_f}
        t_start = time.perf_counter() - t0
        t1 = time.perf_counter()
        futs = [ex.submit(fly_one, i) for i in range(N_FLIGHTS)]
        _, pending = wait(futs, timeout=timeout_s)
        if pending:
            raise PoolTimeout(f"{len(pending)} of {N_FLIGHTS} flights unfinished after {timeout_s:.0f} s")
        res = [f.result() for f in futs]
        t_run = time.perf_counter() - t1
        ex.shutdown(wait=True)
    except BaseException:
        _kill_pool(ex)
        raise
    t_total = time.perf_counter() - t0
    errors = [out for _, out, _, _ in res if isinstance(out, str)]
    identical = not errors and len(res) == N_FLIGHTS and all(out == ref[i] for i, out, _, _ in res)
    return res, {"workers": n, "workers_started_before_batch": len(pids), "s": t_total, "startup_s": t_start,
                 "run_s": t_run, "identical": identical, "errors": errors[:3],
                 "extrapolated_1000_s": t_start + 10 * t_run, "timeout_s": timeout_s}


def stage_timing(resume=False):
    """RQ5. `resume` reuses the saved single-flight and serial results and redoes only the pools
    that are missing or failed (results/T3/raw/timing_partial.json)."""
    from concurrent.futures.process import BrokenProcessPool
    part = load("timing_partial") if resume else None
    if part is None:
        part = {"guard": _guard(), "loads": [], "pools": {}}
    guard = part["guard"]

    def tally(results):
        for _, out, a, ex in results:
            if isinstance(out, str):
                continue
            guard["flights"] += 1
            guard["attempts"] += a
            guard["examples"] += ex

    if "serial" not in part:
        part["loads"].append(machine_load("before single flights"))
        singles = []
        for k in range(4):
            t0 = time.perf_counter()
            r = fly_one(k)
            singles.append(time.perf_counter() - t0)
            tally([r])
        print(f"one flight: first {singles[0]:.3f} s, then median {statistics.median(singles[1:]):.3f} s", flush=True)
        t0 = time.perf_counter()
        serial = [fly_one(i) for i in range(N_FLIGHTS)]
        t_serial = time.perf_counter() - t0
        errs = [o for _, o, _, _ in serial if isinstance(o, str)]
        if errs:
            raise RuntimeError(f"serial flights failed: {errs[:3]}")
        tally(serial)
        part.update(singles=singles, serial={str(i): list(out) for i, out, _, _ in serial}, serial_s=t_serial)
        print(f"{N_FLIGHTS} flights serial: {t_serial:.2f} s", flush=True)
        save("timing_partial", part)
    ref = {int(i): tuple(v) for i, v in part["serial"].items()}

    for n in POOLS:
        if part["pools"].get(str(n), {}).get("identical"):
            continue
        part["loads"].append(machine_load(f"before pool {n}"))
        rec = None
        for attempt in (1, 2):
            try:
                res, rec = _run_pool(n, ref, _pool_timeout_s(part["serial_s"]))
                tally(res)
                rec["attempt"] = attempt
                break
            except (BrokenProcessPool, PoolTimeout) as exc:
                print(f"pool {n}: attempt {attempt} failed ({type(exc).__name__}: {exc})", flush=True)
                part["loads"].append(machine_load(f"after pool {n} failed (attempt {attempt})"))
                rec = {"workers": n, "identical": False, "error": f"{type(exc).__name__}: {exc}", "attempt": attempt}
        rec["speedup"] = part["serial_s"] / rec["s"] if rec.get("s") else None
        part["pools"][str(n)] = rec
        save("timing_partial", part)
        if rec.get("s"):
            print(f"pool {n}: total {rec['s']:.2f} s (start {rec['startup_s']:.2f}, run {rec['run_s']:.2f}) "
                  f"x{rec['speedup']:.2f} identical {rec['identical']}", flush=True)
    part["loads"].append(machine_load("after timing"))
    singles, pools = part["singles"], part["pools"]
    timing = {"case": TIMING_CASE, "n_flights": N_FLIGHTS, "one_flight_s": statistics.median(singles[1:]),
              "one_flight_first_s": singles[0], "serial_s": part["serial_s"], "pools": pools,
              "extrapolated_1000_s": {"serial": 10 * part["serial_s"],
                                      **{f"pool_{k}": v.get("extrapolated_1000_s") for k, v in pools.items()}},
              "machine_load": part["loads"],
              "dispersions": "mass x N(1, 0.5 %), inclination +N(0, 1 deg), heading +N(0, 3 deg), "
                             "wind speeds x N(1, 15 %); per-run seed SeedSequence([42, i])",
              "flight": "full flight to landing, two parachutes, LSODA rtol 1e-6",
              "pool": "ProcessPoolExecutor, spawn context, workers warmed (RocketPy imported) before timing "
                      "the batch, one flight per task, watchdog 3 x serial (min 300 s)"}
    save("timing", {"timing": timing, "guard": guard})


def stage_offline_tour():
    """A short RocketPy workload for the pktmon capture (tools/offline_check.ps1 -Tour)."""
    guard = _guard()
    from rocketstudio.flight import cases
    for cid in SET[:5]:
        _rocketpy_flight(cases.load(CASES / cid), guard)
    print(f"offline tour: {guard['flights']} flights, guard attempts {guard['attempts']}")
    save("offline_tour", {"guard": guard})


# --------------------------------------------------------------------------------------- report

def plot_scaling(timing):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    blue, ink, muted, grid, surface = "#2a78d6", "#0b0b0b", "#6b6a64", "#e4e3df", "#fcfcfb"
    ok = [timing["pools"][str(n)] for n in POOLS if timing["pools"].get(str(n), {}).get("s")]
    workers = [1] + [p["workers"] for p in ok]
    wall = [timing["serial_s"]] + [p["s"] for p in ok]
    speed = [1.0] + [p["speedup"] for p in ok]
    plt.rcParams.update({"font.size": 9, "text.color": ink, "axes.labelcolor": ink, "xtick.color": muted,
                         "ytick.color": muted, "axes.edgecolor": grid})
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(8.0, 3.2), facecolor=surface)
    for a in (a1, a2):
        a.set_facecolor(surface)
        a.grid(axis="y", color=grid, linewidth=0.8)
        a.set_axisbelow(True)
        for s in ("top", "right"):
            a.spines[s].set_visible(False)
        a.set_xticks(workers)
        a.set_xticklabels(["serial" if w == 1 else str(w) for w in workers])
        a.set_xlabel("worker processes")
    a1.bar(workers, wall, width=0.8, color=blue)
    for w, v in zip(workers, wall):
        a1.text(w, v, f"{v:.1f} s" if v < 10 else f"{v:.0f} s", ha="center", va="bottom", fontsize=8, color=ink)
    a1.set_ylabel(f"wall time, {timing['n_flights']} flights (s)")
    a1.set_title("RocketPy batch wall time", loc="left", fontsize=10)
    a2.plot(workers, workers, linestyle="--", color=muted, linewidth=1.2, label="ideal (linear)")
    a2.plot(workers, speed, color=blue, linewidth=2, marker="o", markersize=5, label="measured")
    a2.text(workers[-1], speed[-1], f"  x{speed[-1]:.1f}", va="center", fontsize=8, color=ink)
    a2.set_ylabel("speed-up vs serial")
    a2.set_title("Process-pool scaling (incl. pool start-up)", loc="left", fontsize=10)
    a2.legend(frameon=False, fontsize=8, loc="upper left")
    fig.tight_layout()
    figs = OUT / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    fig.savefig(figs / "rocketpy_scaling.png", dpi=300, facecolor=surface)
    fig.savefig(figs / "rocketpy_scaling.svg", facecolor=surface)
    plt.close(fig)


def stage_report():
    an, va, se, ti = load("analytic"), load("validation"), load("set"), load("timing")
    tour = load("offline_tour")
    missing = [n for n, v in (("analytic", an), ("validation", va), ("set", se), ("timing", ti)) if v is None]
    if missing:
        raise SystemExit(f"run stages first: {', '.join(missing)}")
    env = json.loads((OUT / "env.json").read_text(encoding="utf-8"))
    guards = [x["guard"] for x in (an, va, se, ti) + ((tour,) if tour else ())]
    offline = {"guard_flights": sum(g["flights"] for g in guards), "guard_attempts": sum(g["attempts"] for g in guards),
               "guard_examples": sum((g["examples"] for g in guards), [])[:5]}
    pk = OUT / "logs" / "offline" / "offline_check_app.json"
    if pk.is_file():
        offline["pktmon"] = json.loads(pk.read_text(encoding="utf-8-sig"))
    pkb = OUT / "logs" / "offline" / "offline_check_baseline.json"
    if pkb.is_file():
        offline["pktmon_baseline"] = json.loads(pkb.read_text(encoding="utf-8-sig"))
    metrics = {"task": "T3", "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "code_hash": code_hash(),
               "rocketpy_version": env["rocketpy_version"], "source_tag": f"RocketPy {env['rocketpy_version']}",
               "thresholds": {"analytic_rel": 0.001, "wrapper_rel": 0.005, "bella_lui_measured_rel": 0.02,
                              "set_rel": 0.05, "fast3dof_ms": 100.0},
               "analytic": an["rows"], "wrapper": va["rows"], "measured": va["measured"], "set": se["rows"],
               "timing": ti["timing"], "offline": offline, "cpu": env.get("cpu")}
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    plot_scaling(ti["timing"])
    write_tables(metrics)
    print("metrics.json, figures and summary tables written")


def write_tables(m):
    L = []
    L.append("### Analytic cases (threshold 0.1 %)\n")
    L.append("| Case | Engine | Quantity | Value | Closed form | Error |\n|---|---|---|---|---|---|")
    for r in m["analytic"]:
        L.append(f"| {r['id']} | {r['engine']} | {r['quantity']} | {r['value']:.4f} | {r['reference']:.4f} | "
                 f"{100 * r['rel_err']:+.5f} % |")
    L.append("\n### Wrapper fidelity (threshold 0.5 %)\n")
    L.append("| Flight | Quantity | Ours | Notebook re-run (1.13.0) | vs re-run | Published | vs published |\n|---|---|---|---|---|---|---|")
    for r in m["wrapper"]:
        L.append(f"| {r['name']} | {r['quantity']} | {r['ours']:.3f} | {r['notebook_rerun']:.3f} | "
                 f"{100 * r['rel_vs_rerun']:+.4f} % | {r['published']} | {100 * r['rel_vs_published']:+.4f} % |")
    L.append("\n### Measured flights (Bella Lui target 2 %)\n")
    L.append("| Flight | Ours apogee AGL (m) | Measured (m) | Error | Measured value source |\n|---|---|---|---|---|")
    for r in m["measured"]:
        if r["quantity"] == "apogee_agl_m":
            L.append(f"| {r['name']} | {r['ours']:.2f} | {r['measured']:.2f} | {100 * r['rel_err']:+.2f} % | {r['method']} |")
    L.append("\n### Own 3-DOF vs RocketPy, 10-rocket set (threshold 5 %, 100 ms; T12: pitch term, worst <= 3.07 %)\n")
    L.append("| Case | Rocket | Max Mach | Burn (s) | Margin RocketPy (cal) | Margin ours (cal) | Atmosphere | RocketPy apogee (m) | "
             "3-DOF pitch term (m) | Error | Error, gravity turn (T3) | Error if thrust follows airflow | 3-DOF time, gravity turn (ms) | "
             "3-DOF time, pitch term (ms) | RocketPy time (s) |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in m["set"]:
        L.append(f"| {r['id']} | {r['name']} | {r['max_mach']:.2f} | {r['burn_time_s']:.2f} | {r['static_margin_t0_cal']:.2f} | "
                 f"{r.get('margin_ours_cal', float('nan')):.2f} | {r['atmosphere']} | {r['apogee_rocketpy_m']:.1f} | {r['apogee_3dof_m']:.1f} | "
                 f"{100 * r['rel_err']:+.2f} % | {100 * r.get('rel_err_velocity_attitude', float('nan')):+.2f} % | "
                 f"{100 * r['rel_err_airflow_attitude']:+.2f} % | {r['t3dof_ms']:.1f} | {r.get('t3dof_pitch_ms', float('nan')):.1f} | "
                 f"{r['t_rocketpy_s']:.2f} |")
    t = m["timing"]
    L.append(f"\n### RocketPy timing ({t['case']}, {t['flight']})\n")
    L.append(f"One flight: {t['one_flight_s']:.3f} s (first call {t['one_flight_first_s']:.3f} s).\n")
    L.append(f"| Workers | {t['n_flights']} flights (s) | of which pool start-up (s) | Speed-up | Identical to serial | 1,000 flights, extrapolated (s) |\n|---|---|---|---|---|---|")
    L.append(f"| serial | {t['serial_s']:.2f} | 0 | 1.00 | - | {10 * t['serial_s']:.0f} |")
    for n in POOLS:
        p = t["pools"][str(n)]
        if p.get("s") is None:
            L.append(f"| {n} | failed: {p.get('error')} | | | False | |")
            continue
        L.append(f"| {n} | {p['s']:.2f} | {p['startup_s']:.2f} | {p['speedup']:.2f} | {p['identical']} | {p['extrapolated_1000_s']:.0f} |")
    L.append("\nMachine load during timing (CPU %, free memory, busiest processes):\n")
    for ld in t.get("machine_load", []):
        top = ", ".join(f"{x['name']} {x['cpu_pct']} %" for x in (ld.get("top") or []) if isinstance(x, dict))
        L.append(f"- {ld['label']} ({ld['time']}): CPU {ld.get('cpu_load_pct')} %, free {ld.get('free_mb')} of "
                 f"{ld.get('total_mb')} MB; {top}")
    o = m["offline"]
    L.append(f"\n### Offline\n\nSocket guard: {o['guard_attempts']} outbound attempts over {o['guard_flights']} RocketPy flights.")
    if "pktmon" in o:
        pk = o["pktmon"]
        L.append(f" pktmon (whole machine, no per-process attribution yet): {pk.get('packets_non_loopback')} "
                 f"non-loopback packets of {pk.get('packets_total')} during the tour"
                 + (f"; baseline of equal length without the tour: {o['pktmon_baseline'].get('packets_non_loopback')}"
                    if "pktmon_baseline" in o else "") + ".")
    text = "\n".join(L) + "\n"
    s_path = OUT / "summary.md"
    start, end = "<!-- tables:start (written by tools/run_T3.py report) -->", "<!-- tables:end -->"
    if s_path.is_file():
        s = s_path.read_text(encoding="utf-8")
        if start in s and end in s:
            s = s[:s.index(start) + len(start)] + "\n" + text + s[s.index(end):]
        else:
            s += f"\n{start}\n{text}{end}\n"
    else:
        s = f"# T3 summary\n\n{start}\n{text}{end}\n"
    s_path.write_text(s, encoding="utf-8")


STAGES = {"env": stage_env, "analytic": stage_analytic, "validation": stage_validation, "set": stage_set,
          "timing": stage_timing, "offline_tour": stage_offline_tour, "report": stage_report}

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which == "timing" and "resume" in sys.argv[2:]:
        print("== timing (resume) ==", flush=True)
        stage_timing(resume=True)
        sys.exit(0)
    for name in (["env", "analytic", "validation", "set", "timing", "report"] if which == "all" else [which]):
        print(f"== {name} ==", flush=True)
        STAGES[name]()
