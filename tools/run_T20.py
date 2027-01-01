"""run_T20: the measurements verify_T20 reads (results/T20/), on the laptop (PLAN 11.0 rule 3; T20).

Stages (python tools/run_T20.py <stage>):
  env      versions in the engine venv and the build venv                                       -> results/T20/env.json
  engine   every measured engine part of verify_T20 (C1 D1 R1 R2 B1 Q1 F1 E1 M1 S1)               -> results/T20/engine.json
  report   metrics.json with the code hash, summary.md with one row per check
The page run (P1-P4) is tools/t20/e2e_T20.cjs (results/T20/ui.json). The source written is $ROCKET_T20_SOURCE ("laptop" from
run_T20.ps1); anything else never counts (verify_T20 T1). Each part runs on its own: a failing part is recorded with its error and
the others still run. Every part is a function with its sizes as arguments, so the unit tests run the same code smaller.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T20"
LOGS = OUT / "logs"
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "tools"))
SOURCE = os.environ.get("ROCKET_T20_SOURCE", "dev")
LEVEL = 0.95
REALISATIONS = 100
NOISE = 0.005
FUZZ_N = 2500
QUIET = {"filter": {"mode": "none"}, "despike": False, "tare": {"mode": "none"}}


def redact(obj, name: str | None = None):
    """Product name -> <APP_NAME>, home folder -> ~ in result files (verify_T0 C4, verify_T20 Q2; as run_T10)."""
    name = name or json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]
    home = str(Path.home())
    if isinstance(obj, str):
        s = obj.replace(name, "<APP_NAME>")
        if len(home) > 3:
            s = s.replace(home.replace("\\", "\\\\"), "~").replace(home, "~").replace(home.replace("\\", "/"), "~")
        return s
    if isinstance(obj, dict):
        return {k: redact(v, name) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v, name) for v in obj]
    return obj


def code_hash() -> str:
    """Hash of everything T20's measured numbers depend on (verify_T20 H2). POSIX path order, LF."""
    pats = ["engine/rocketstudio/testdata/*.py", "engine/rocketstudio/api/t20.py", "engine/rocketstudio/hybrid/*.py",
            "engine/rocketstudio/solid/export.py", "engine/rocketstudio/solid/ballistics.py", "engine/rocketstudio/io/*.py",
            "engine/rocketstudio/core/*.py", "engine/rocketstudio/units/*.py", "engine/rocketstudio/examples.py",
            "engine/requirements.txt", "validation/cases/V-TST-*/case.yaml", "examples/index.json", "examples/hybrid-*.rocketstudio",
            "engine/tests/unit/test_testdata_*.py", "engine/tests/unit/test_t20_*.py", "tools/run_T20.py", "tools/t20/*.py",
            "app/ui/shell/js/pages/hybrid*.js", "app/ui/shell/js/pages/testdata*.js", "tools/t20/e2e_T20.cjs"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]


def _part(name: str, fn, out: dict) -> None:
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        out[name] = {"error": _err(exc)}
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"error_{name}.txt").write_text(redact(traceback.format_exc()), encoding="utf-8")
    print(f"   {time.perf_counter() - t:.1f} s{' ERROR ' + out[name]['error'] if isinstance(out[name], dict) and out[name].get('error') else ''}",
          flush=True)


# ----------------------------------------------------------------------------- C1, D1: calibration on synthetic data

def _fit(kind: str, seed: int, noise: float):
    from rocketstudio.testdata import calibrate, process, synth
    if kind == "solid_bates":
        rec, tr = synth.solid_record(noise=noise, seed=seed)
        p = process.prepare(rec, QUIET)
        return calibrate.calibrate(p, kind, tr["fixed"], level=LEVEL), tr
    rec, tr = synth.hybrid_record(noise=noise, seed=seed)
    p = process.prepare(rec, QUIET)
    fm = {"kg": tr["fuel_mass_measured_kg"], "sigma_kg": tr["fuel_mass_sigma_kg"]}
    return calibrate.calibrate(p, kind, tr["fixed"], level=LEVEL, fuel_mass=fm), tr


def p_calibration(n: int = REALISATIONS) -> dict:
    import numpy as np
    out = {"level": LEVEL, "noise_rel": NOISE, "models": {}}
    for kind in ("solid_bates", "hybrid_single_port"):
        cal, tr = _fit(kind, 0, 0.0)
        nf = {r["id"]: abs(r["value"] / tr["params"][r["id"]] - 1.0) for r in cal["parameters"]}
        inside = {k: 0 for k in tr["params"]}
        half: dict[str, list[float]] = {k: [] for k in tr["params"]}
        record = None
        conv = 0
        t0 = time.perf_counter()
        for s in range(1, n + 1):
            c, tr = _fit(kind, s, NOISE)
            conv += bool(c["converged"])
            for r in c["parameters"]:
                inside[r["id"]] += r["ci_low"] <= tr["params"][r["id"]] <= r["ci_high"]
                half[r["id"]].append(0.5 * (r["ci_high"] - r["ci_low"]) / abs(r["value"]))
            if s == 1:
                record = c["parameters"]
        out["models"][kind] = {"realisations": n, "level": LEVEL, "noise_free": nf, "coverage": {k: v / n for k, v in inside.items()},
                               "median_half_width_rel": {k: float(np.median(v)) for k, v in half.items()}, "record": record,
                               "converged": conv, "truth": tr["params"], "seconds_per_fit": (time.perf_counter() - t0) / n}
    return out


def p_coldflow(n: int = REALISATIONS) -> dict:
    import numpy as np
    from rocketstudio.testdata import coldflow, synth
    pts, tr = synth.coldflow_points(noise=0.0)
    f0 = coldflow.fit_cd(pts, tr["area_m2"], tr["rho"], LEVEL)
    inside, half = 0, []
    for s in range(1, n + 1):
        pts, tr = synth.coldflow_points(noise=0.01, seed=s)
        f = coldflow.fit_cd(pts, tr["area_m2"], tr["rho"], LEVEL)["parameters"][0]
        inside += f["ci_low"] <= tr["cd"] <= f["ci_high"]
        half.append(0.5 * (f["ci_high"] - f["ci_low"]) / f["value"])
        if s == 1:
            rec = [f]
    return {"realisations": n, "level": LEVEL, "noise_free": {"cd": abs(f0["parameters"][0]["value"] / tr["cd"] - 1.0)},
            "coverage": {"cd": inside / n}, "median_half_width_rel": {"cd": float(np.median(half))}, "record": rec}


# ----------------------------------------------------------------------------- R1: the published static fire

def reduce_case(case: dict, firing: str | None = None) -> dict:
    from rocketstudio.testdata import importer, process, reduce
    fr = next(f for f in case["firings"] if (f["id"] == firing if firing else f.get("primary")))
    pts = [list(map(float, p)) for p in fr["t_s_thrust_N"]]
    st = case.get("reduction_settings") or {}
    if st.get("prepend_origin") and pts[0][0] > 0:
        pts = [[0.0, 0.0]] + pts
    rec = importer.from_channels({"time": [p[0] for p in pts], "thrust": [p[1] for p in pts]})
    p = process.prepare(rec, {"filter": {"mode": "none"}, "despike": False, "tare": {"mode": "none"},
                              "burn": {"threshold_fraction": float(st.get("burn_threshold_fraction", 0.05))}})
    pub = case["published_totals"]
    red = reduce.reduce(p, {"propellant_mass_kg": pub["propellant_mass_kg"]})
    k = red["kpis"]
    dts = [b[0] - a[0] for a, b in zip(pts, pts[1:])]
    return {"case": case["id"], "firing": fr["id"], "primary": bool(fr.get("primary")), "total_impulse_Ns": k["total_impulse_Ns"]["value"],
            "average_thrust_N": k["average_thrust_N"]["value"], "burn_time_s": k["burn_time_s"]["value"], "isp_s": k["isp_s"]["value"],
            "class_letter": red.get("class_letter"), "sample_interval_s": max(dts), "peak_thrust_N": k["peak_thrust_N"]["value"],
            "reference_status": case.get("reference_status")}


def p_reduction_published() -> dict:
    case = json.loads((ROOT / "validation/cases/V-TST-01/case.yaml").read_text(encoding="utf-8"))
    out = reduce_case(case)
    out["other_firings"] = [reduce_case(case, f["id"]) for f in case["firings"] if not f.get("primary")]
    return out


# ----------------------------------------------------------------------------- R2, B1: planted records

def smoothstep(x):
    import numpy as np
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def planted(name: str, fs: float = 1000.0, noise: float = 0.0, spikes: int = 0, offset: float = 0.0, drift: float = 0.0,
            rise: float = 0.06, fall: float = 0.12, burn: float = 3.0, pre: float = 0.5, post: float = 0.6, seed: int = 0,
            channels: str = "hybrid", dead: bool = False) -> tuple[dict, dict]:
    """A record with known c*, Cf, Cd, O/F and thrust shape (exact integrals on a fine grid), and its truth."""
    import numpy as np
    from rocketstudio.testdata import importer, process
    rng = np.random.default_rng(seed)
    t = np.arange(int(round((pre + burn + post) * fs)) + 1) / fs
    tb0 = pre
    env = smoothstep((t - tb0) / rise) * (1.0 - smoothstep((t - (tb0 + burn - fall)) / fall))
    tp = tb0 + 0.25 * burn                                                                 # one distinct peak (zero-phase check)
    shape = env * (1.0 + 0.15 * np.sin(np.pi * np.clip((t - tb0) / burn, 0, 1)) + 0.6 * np.exp(-(((t - tp) / 0.025) ** 2)))
    F0, cf, cstar, At = 1000.0, 1.45, 1520.0, math.pi * 0.02 ** 2 / 4.0
    thrust = F0 * shape
    pc = thrust / (cf * At)
    mdot = pc * At / cstar
    of = 6.5
    mox, mfu = mdot * of / (1 + of), mdot / (1 + of)
    cd, A, rho = 0.68, 12 * math.pi * 0.0015 ** 2 / 4.0, 780.0
    dp = (mox / (cd * A)) ** 2 / (2.0 * rho)
    ptank = pc + dp
    truth_thrust = thrust.copy()
    off = offset + drift * (t - t[0])
    meas = thrust + off
    if noise:
        meas = meas + noise * F0 * rng.standard_normal(len(t))
    if spikes:
        for i in rng.choice(np.arange(int(pre * fs) + 100, int((pre + burn) * fs) - 100), spikes, replace=False):
            meas[i] += (8.0 if rng.random() > 0.5 else -8.0) * max(noise, 0.01) * F0
    ch = {"time": t.tolist(), "thrust": meas.tolist()}
    if channels in ("hybrid", "solid"):
        ch["pc"] = pc.tolist()
    if channels == "hybrid":
        ch.update(p_tank=ptank.tolist(), mdot_ox=mox.tolist(), mdot_fuel=mfu.tolist())
    if dead:
        ch["T_tank"] = [290.0] * len(t)
    # truth: exact (fine-grid) integrals over the whole burn; crossing instants of the noise-free thrust
    tf = np.linspace(t[0], t[-1], 40 * len(t))
    envf = smoothstep((tf - tb0) / rise) * (1.0 - smoothstep((tf - (tb0 + burn - fall)) / fall))
    shf = envf * (1.0 + 0.15 * np.sin(np.pi * np.clip((tf - tb0) / burn, 0, 1)) + 0.6 * np.exp(-(((tf - tp) / 0.025) ** 2)))
    thr = 0.05 * float(np.max(F0 * shf))
    on = np.nonzero(F0 * shf >= thr)[0]
    ts, te = float(tf[on[0]]), float(tf[on[-1]])
    m = (tf >= ts) & (tf <= te)
    It = float(np.trapezoid(F0 * shf[m], tf[m]))
    pcf = F0 * shf / (cf * At)
    ipc = float(np.trapezoid(pcf[m], tf[m]))
    mp = ipc * At / cstar
    truth = {"start_s": ts, "end_s": te, "burn_time_s": te - ts, "total_impulse_Ns": It, "average_thrust_N": It / (te - ts),
             "isp_s": It / (9.80665 * mp), "cstar_m_s": cstar, "cf": cf, "cd": cd, "of": of, "propellant_mass_kg": mp,
             "peak_index": int(np.argmax(truth_thrust)), "offset_start": float(off[np.searchsorted(t, ts)]),
             "offset_end": float(off[np.searchsorted(t, te)]), "peak": float(np.max(truth_thrust)), "noise_sigma": noise * F0,
             "dt": 1.0 / fs, "truth_thrust": truth_thrust, "t": t}
    rec = importer.from_channels(ch)
    motor = {"throat_area_m2": At}
    if channels == "hybrid":
        motor["injector"] = {"area_m2": A, "density_kg_m3": rho, "upstream": "p_tank"}
    else:
        motor["propellant_mass_kg"] = mp
    _ = process
    return {"name": name, "record": rec, "motor": motor}, truth


def p_reduction_planted() -> dict:
    from rocketstudio.solid.ballistics import motor_class
    from rocketstudio.testdata import process, reduce
    out = []
    for name, kw, settings in (("hybrid, clean", {"channels": "hybrid"}, QUIET),
                               ("hybrid, noise 0.5 %, default processing", {"channels": "hybrid", "noise": 0.005, "seed": 4}, {}),
                               ("solid, offset load cell, tared", {"channels": "solid", "offset": 25.0}, {"filter": {"mode": "none"}})):
        rec, tr = planted(name, **kw)
        p = process.prepare(rec["record"], settings)
        red = reduce.reduce(p, rec["motor"])
        k = red["kpis"]
        rel = {}
        for q in ("total_impulse_Ns", "average_thrust_N", "isp_s", "cstar_m_s", "cf", "cd", "of"):
            if q in k and k[q]["value"] is not None:
                rel[q] = abs(k[q]["value"] / tr[q] - 1.0)
        off = abs(k["burn_time_s"]["value"] - tr["burn_time_s"]) / tr["dt"]
        letter = motor_class(tr["total_impulse_Ns"], tr["average_thrust_N"])["letter"]
        out.append({"name": name, "rel": rel, "burn_samples_off": math.floor(off + 1e-9), "burn_samples_off_exact": off,
                    "class_equal": red.get("class_letter") == letter, "residuals": red["residuals"],
                    "values": {q: k[q]["value"] for q in k if q != "class"}, "truth": {q: tr[q] for q in rel}})
    return {"records": out}


def p_burn() -> dict:
    import numpy as np
    from rocketstudio.testdata import process
    cases = [("clean", {}), ("noise 1 %", {"noise": 0.01, "seed": 1}), ("spikes on noise", {"noise": 0.005, "spikes": 12, "seed": 2}),
             ("load-cell offset", {"offset": 40.0, "noise": 0.003, "seed": 3}), ("slow drift", {"offset": 10.0, "drift": 4.0, "noise": 0.003, "seed": 5}),
             ("slow ignition", {"rise": 0.4, "noise": 0.003, "seed": 6}), ("long tail-off", {"fall": 0.8, "noise": 0.003, "seed": 7}),
             ("dead channel beside", {"dead": True, "noise": 0.003, "seed": 8})]
    out = []
    for name, kw in cases:
        rec, tr = planted(name, channels="thrust", **kw)
        p = process.prepare(rec["record"], {})
        dt = tr["dt"]
        tare = next((c for c in p.tare["channels"] if c["channel"] == "thrust"), None)
        if tare:
            tt = np.array([p.t[0], p.t[-1]])
            # the applied offset is linear in time (constant or linear tare): evaluate it at the burn start and end
            o = np.interp([tr["start_s"], tr["end_s"]], tt, [tare["offset_start"], tare["offset_end"]])
            terr = max(abs(o[0] - tr["offset_start"]), abs(o[1] - tr["offset_end"])) / tr["peak"]
        else:
            terr = max(abs(tr["offset_start"]), abs(tr["offset_end"])) / tr["peak"]
        row = {"name": name, "start_samples_off": (p.start_s - tr["start_s"]) / dt, "end_samples_off": (p.end_s - tr["end_s"]) / dt,
               "tare_err_frac_peak": terr, "noise_sigma": tr["noise_sigma"], "despiked": p.despiked.get("thrust", 0)}
        if tr["noise_sigma"]:
            m = (p.t >= tr["start_s"]) & (p.t <= tr["end_s"])
            d = p.processed["thrust"][m] - tr["truth_thrust"][m]
            row["filter_rms_over_sigma"] = float(np.sqrt(np.mean(d * d)) / tr["noise_sigma"])
            i_p = float(np.trapezoid(p.processed["thrust"][m], p.t[m]))
            i_t = float(np.trapezoid(tr["truth_thrust"][m], p.t[m]))
            row["filter_impulse_rel"] = abs(i_p / i_t - 1.0)
            row["filter_peak_shift_samples"] = int(np.argmax(p.processed["thrust"])) - tr["peak_index"]
        out.append(row)
    rec, tr = planted("handles", channels="thrust", noise=0.003, seed=9)
    a, b = tr["start_s"] + 0.0123, tr["end_s"] - 0.0456
    p = process.prepare(rec["record"], {"burn": {"start_s": a, "end_s": b}})
    return {"cases": out, "manual_handles_exact": p.start_s == a and p.end_s == b and p.manual == {"start": True, "end": True}}


# ----------------------------------------------------------------------------- Q1: import fuzzing

def _valid_csv(rows: int = 60, delim: str = ",", dec: str = ".", header: str = "time (s),thrust (N),Pc (bar)") -> str:
    lines = [header.replace(",", delim)]
    for i in range(rows):
        t, f, p = i * 0.01, 100.0 * math.sin(math.pi * i / rows) + 1.0, 20.0 * math.sin(math.pi * i / rows) + 1.0
        cells = [f"{t:.3f}", f"{f:.4f}", f"{p:.4f}"]
        if dec == ",":
            cells = [c.replace(".", ",") for c in cells]
        lines.append(delim.join(cells))
    return "\n".join(lines) + "\n"


MAP = {"columns": {"time": {"column": "time (s)", "unit": "s"}, "thrust": {"column": "thrust (N)", "unit": "N"},
                   "pc": {"column": "Pc (bar)", "unit": "bar"}}}


def named_cases() -> list[tuple[str, object, dict, str]]:
    base = _valid_csv()
    lines = base.splitlines()
    return [
        ("empty file", "", MAP, "EMPTY"),
        ("only spaces", "   \n\n  \n", MAP, "EMPTY"),
        ("binary (NUL bytes)", b"\x00\x01\x02time,thrust\n", MAP, "NOT_TEXT"),
        ("header only", lines[0] + "\n", MAP, "TOO_FEW_ROWS"),
        ("one column", "\n".join(["t"] + [str(i) for i in range(20)]), {"columns": {"time": {"column": 0, "unit": "s"}, "thrust": {"column": 1}}}, "ONE_COLUMN"),
        ("ragged row", "\n".join(lines[:10] + ["0.5,1"] + lines[10:]), MAP, "RAGGED_ROW"),
        ("text in a number cell", "\n".join(lines[:10] + ["0.095,abc,2.0"] + lines[10:]), MAP, "NOT_A_NUMBER"),
        ("NaN value", "\n".join(lines[:10] + ["0.095,nan,2.0"] + lines[10:]), MAP, "NOT_FINITE"),
        ("time going back", "\n".join(lines[:10] + ["0.001,5,2.0"] + lines[10:]), MAP, "TIME_NOT_INCREASING"),
        ("no time mapped", base, {"columns": {"thrust": {"column": "thrust (N)", "unit": "N"}}}, "NO_TIME"),
        ("no measured channel", base, {"columns": {"time": {"column": "time (s)", "unit": "s"}}}, "NO_CHANNEL"),
        ("unknown column", base, {"columns": {"time": {"column": "zeit", "unit": "s"}, "thrust": {"column": "thrust (N)"}}}, "UNKNOWN_COLUMN"),
        ("unit of the wrong kind", base, {"columns": {"time": {"column": "time (s)", "unit": "s"}, "thrust": {"column": "thrust (N)", "unit": "psi"}}}, "UNIT"),
        ("column mapped twice", base, {"columns": {"time": {"column": "time (s)", "unit": "s"}, "thrust": {"column": "thrust (N)"},
                                                  "pc": {"column": "thrust (N)", "unit": "Pa"}}}, "DUPLICATE_COLUMN"),
        ("unknown quantity", base, {"columns": {"time": {"column": "time (s)"}, "speed": {"column": "thrust (N)"}}}, "UNKNOWN_QUANTITY"),
        ("mapping not an object", base, ["time"], "BAD_MAPPING"),
        ("huge value (wrong unit)", "\n".join(lines[:10] + ["0.085,1e15,2.0"] + lines[10:]), MAP, "OUT_OF_RANGE"),
    ]


def variants() -> list[tuple[str, str, dict]]:
    base = _valid_csv()
    semi = _valid_csv(delim=";", dec=",")
    tab = _valid_csv(delim="\t")
    space = "\n".join(" ".join(ln.split(",")) if i else "t_s thrust_N Pc_bar" for i, ln in enumerate(base.splitlines())) + "\n"
    sp_map = {"columns": {"time": {"column": "t_s", "unit": "s"}, "thrust": {"column": "thrust_N", "unit": "N"}, "pc": {"column": "Pc_bar", "unit": "bar"}}}
    comments = "# static fire 3\n# rig B, 1 kHz\n" + base
    ms = "\n".join([base.splitlines()[0].replace("time (s)", "time (ms)")] + [
        ",".join([f"{round(float(c) * 1000.0)}" if j == 0 else c for j, c in enumerate(ln.split(","))]) for ln in base.splitlines()[1:]]) + "\n"
    kmap = {"columns": {"time": {"column": "time (ms)", "unit": "ms"}, "thrust": MAP["columns"]["thrust"], "pc": MAP["columns"]["pc"]}}
    noheader = "\n".join(base.splitlines()[1:]) + "\n"
    nmap = {"columns": {"time": {"column": 0, "unit": "s"}, "thrust": {"column": 1, "unit": "N"}, "pc": {"column": 2, "unit": "bar"}}}
    return [("comma", base, MAP), ("semicolon, decimal comma", semi, MAP), ("tab", tab, MAP), ("spaces, units as suffixes", space, sp_map),
            ("BOM and CRLF", "\ufeff" + base.replace("\n", "\r\n"), MAP), ("comment lines", comments, MAP), ("time column in ms (a unit per column)", ms, kmap),
            ("no header", noheader, nmap)]


def _mutate(text: str, rng: random.Random) -> str | bytes:
    ops = rng.randint(1, 4)
    s = text
    for _ in range(ops):
        k = rng.randrange(10)
        if not s:
            s = rng.choice(["", ",", "\n", "a"])
        i = rng.randrange(max(len(s), 1))
        if k == 0:
            s = s[:i] + s[i + rng.randint(1, 30):]
        elif k == 1:
            s = s[:i] + "".join(chr(rng.randrange(1, 0x2FF)) for _ in range(rng.randint(1, 8))) + s[i:]
        elif k == 2:
            s = s[:i]
        elif k == 3:
            ls = s.splitlines()
            rng.shuffle(ls)
            s = "\n".join(ls)
        elif k == 4:
            s = s.replace(",", rng.choice([";", ",,", "\t", " ", ""]), rng.randint(1, 50))
        elif k == 5:
            s = s[:i] + rng.choice(["nan", "inf", "-inf", "1e400", "--1", "0x1F", "1,2", '"', '""', "1e-400"]) + s[i:]
        elif k == 6:
            ls = s.splitlines()
            if ls:
                j = rng.randrange(len(ls))
                ls.insert(j, ls[j])
            s = "\n".join(ls)
        elif k == 7:
            s = s + "\n" + ",".join(str(rng.random()) for _ in range(rng.randint(0, 70)))
        elif k == 8:
            s = s.replace("\n", rng.choice(["\r", "\r\n", "\n\n", "\x0b"]), rng.randint(1, 40))
        else:
            return s.encode("utf-8", "replace")[:i] + bytes(rng.randrange(256) for _ in range(rng.randint(1, 16)))
    return s


def p_fuzz(n: int = FUZZ_N) -> dict:
    from rocketstudio.testdata import importer
    from rocketstudio.testdata.errors import TestDataError
    rng = random.Random(20)
    crashes, worst, counts = [], 0.0, {"ok": 0, "refused": 0}
    seeds = [v[1] for v in variants()]
    for k in range(n):
        text = _mutate(rng.choice(seeds), rng)
        t0 = time.perf_counter()
        try:
            sn = importer.sniff(text)
            importer.parse(text, dict(sn["proposed_mapping"], delimiter=sn["delimiter"], decimal=sn["decimal"]))
            counts["ok"] += 1
        except TestDataError:
            counts["refused"] += 1
        except Exception as exc:  # noqa: BLE001
            crashes.append(f"{k}: {type(exc).__name__}: {exc}"[:200])
        worst = max(worst, time.perf_counter() - t0)
    named = []
    for name, text, mapping, want in named_cases():
        try:
            importer.parse(text, mapping)
            code = None
        except TestDataError as exc:
            code = exc.code
        except Exception as exc:  # noqa: BLE001
            code = f"crash {type(exc).__name__}"
        named.append({"name": name, "code": code, "expected": want})
    ref = importer.parse(variants()[0][1], MAP).channels
    var = []
    for name, text, mapping in variants():
        try:
            got = importer.parse(text, mapping).channels
            d = max(abs(a - b) for q in ref for a, b in zip(got[q], ref[q]))
            var.append({"name": name, "max_abs_diff": d if all(len(got[q]) == len(ref[q]) for q in ref) else math.inf})
        except Exception as exc:  # noqa: BLE001
            var.append({"name": name, "error": _err(exc)})
    return {"inputs": n, "crashes": crashes, "max_seconds": worst, "counts": counts, "named": named, "variants": var}


# ----------------------------------------------------------------------------- F1, E1: exports

def eng_checks(text: str, it_ref: float, hw: dict) -> dict:
    from rocketstudio.io import eng
    back = eng.read(text)[0]
    hdr_ok = (abs(back["diameter_m"] - hw["outer_diameter_m"]) < 1e-5 and abs(back["length_m"] - hw["length_m"]) < 1e-4
              and abs(back["propellant_mass_kg"] - hw["propellant_mass_kg"]) < 1e-4 and abs(back["total_mass_kg"] - hw["loaded_mass_kg"]) < 1e-4)
    return {"roundtrip_identical": eng.write(back) == text, "header_fields_equal": hdr_ok, "points": len(back["points"]),
            "last_thrust_zero": back["points"][-1][1] == 0.0, "has_masses_diameter_length": hdr_ok and back["total_mass_kg"] > back["propellant_mass_kg"],
            "impulse_rel": abs(back["total_impulse_Ns"] - it_ref) / it_ref}


def rse_checks(text: str, it_ref: float) -> dict:
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text)
    ms = [float(x.get("m")) for x in root.iter("eng-data")]
    ts = [float(x.get("t")) for x in root.iter("eng-data")]
    fs = [float(x.get("f")) for x in root.iter("eng-data")]
    it = sum(0.5 * (fs[i] + fs[i + 1]) * (ts[i + 1] - ts[i]) for i in range(len(ts) - 1))
    return {"well_formed": root.find(".//engine") is not None, "impulse_rel": abs(it - it_ref) / it_ref,
            "mass_decreasing": all(a >= b for a, b in zip(ms, ms[1:])), "points": len(ts)}


def hybrid_values(feed: str = "n2o_blowdown") -> tuple[dict, dict]:
    from rocketstudio.hybrid import golden, module
    d = golden.demo_motor(feed)
    d["hardware"] = {"dry_mass_kg": 6.5, "outer_diameter_m": 0.11, "length_m": 1.6, "designation": "", "manufacturer": ""}
    inp = module.HybridInputs.model_validate(d)
    return module.solve(inp, {}, {}, None).values, d


SI_NAMES = ("_s", "_m", "_Pa", "_N", "_m2", "_kg_s", "_kg_m2s", "_m3", "_kg", "_m_s", "_K", "_J_kg")
NO_UNIT = ("of", "quality", "liquid_fraction")          # ratios: mixture ratio, vapour quality, share of the tank filled with liquid


def columns_si(cols) -> bool:
    """Every column names its SI unit, or is one of the known ratios."""
    return all(k.endswith(SI_NAMES) or k in NO_UNIT for k in cols)


def export_checks(v: dict, inputs: dict) -> dict:
    from rocketstudio.hybrid import export as hx
    from rocketstudio.io import dxf_min
    from rocketstudio.solid import export as sol
    it = v["nominal"]["total_impulse_Ns"]
    texts = {"eng": hx.to_eng(v), "rse": hx.to_rse(v), "csv": hx.to_csv(v)}
    dx = hx.to_dxf(v, inputs)
    csv = sol.read_csv(texts["csv"])
    rt = max(abs((a or 0) - (b or 0)) / max(abs(b or 0), 1e-300) for k in csv for a, b in zip(csv[k], v["nominal"]["curves"][k]))
    geo = hx.geometry(inputs, v)
    fp = hx._final_port(v)
    worst, n_ent = 0.0, 0
    for name, ents in (("section", hx.section_entities(geo, fp)), ("port", hx.port_entities(geo, fp))):
        doc = dxf_min.read(dx[name])
        lines = [e for e in ents if e[0] != "circle"]
        n_ent += len(ents)
        for e, got in zip(lines, doc["polylines"]):
            want = [[e[1], e[2]], [e[3], e[4]]] if e[0] == "line" else e[1]
            worst = max(worst, max(math.dist(a, b) for a, b in zip(want, got["points"])))
        for e, c in zip([e for e in ents if e[0] == "circle"], doc["circles"]):
            worst = max(worst, abs(c["radius"] - e[3]), math.dist(c["centre"], [e[1], e[2]]))
        if len(doc["polylines"]) != len(lines):
            worst = math.inf
    allt = list(texts.values()) + list(dx.values())
    heads = [t[:600].lower() for t in allt]
    used = [v["nominal"].get(k) for k in ("oxidizer_used_kg", "fuel_used_kg")]
    hw = v["hardware"] if None in used else dict(v["hardware"], propellant_mass_kg=sum(used))       # T32a (ADR-037): the file's propellant is what burns
    return {"eng": eng_checks(texts["eng"], it, hw), "rse": rse_checks(texts["rse"], it),
            "csv": {"columns_si": columns_si(csv), "rows": len(csv["t_s"]), "roundtrip_rel": rt,
                    "columns": sorted(csv)},
            "dxf": {"reread_max_m": worst, "entities": n_ent, "drawings": sorted(dx, reverse=True)},
            "texts": {"all_say_hybrid": all("hybrid" in h for h in heads), "none_say_solid": not any("solid" in t.lower() for t in allt),
                      "heads": [h.splitlines()[0][:120] for h in heads]}}


def p_hybrid_export() -> dict:
    v, d = hybrid_values("n2o_blowdown")
    return export_checks(v, d)


def p_testdata_export() -> dict:
    from rocketstudio.testdata import export as tx
    from rocketstudio.testdata import process, reduce
    rec, tr = planted("export", channels="hybrid", noise=0.003, seed=11)
    p = process.prepare(rec["record"], {})
    red = reduce.reduce(p, dict(rec["motor"], propellant_mass_kg=tr["propellant_mass_kg"]))
    red["motor"] = rec["motor"]
    hw = {"outer_diameter_m": 0.098, "length_m": 1.2, "propellant_mass_kg": tr["propellant_mass_kg"], "dry_mass_kg": 4.0}
    v = tx.values(p, red, hw, "planted")
    it = red["kpis"]["total_impulse_Ns"]["value"]
    te = tx.to_eng(v)
    return {"eng": eng_checks(te, it, v["hardware"]), "rse": rse_checks(tx.to_rse(v), it), "head": te.splitlines()[:3]}


# ----------------------------------------------------------------------------- R3: TST-09 trim and reduction on measured curves

TC_SNAPSHOT = ROOT / "build" / "thrustcurve_bundle"     # MOT-07: the ThrustCurve.org snapshot T18 builds (RQ19 permission)


def tst09_curves(d: Path = TC_SNAPSHOT, n: int = 3) -> list[dict]:
    """The engine's own choice by the frozen rule: the n RASP files of data source "cert" with the most points (first motor of a
    file; ties: lower simfile id). Read with the app's RASP reader (verify_T20 re-selects with its own)."""
    from rocketstudio.io import eng
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    out = []
    for e in man.get("files") or []:
        if not (isinstance(e, dict) and e.get("file") and e.get("data_source") == "cert" and str(e.get("format", "")).upper() == "RASP"):
            continue
        data = (d / "files" / str(e["file"])).read_bytes()
        try:
            motors = eng.read(data, strict=False)       # ThrustCurve files: the library's lenient reader (MOT-02)
        except Exception:  # noqa: BLE001
            continue
        if motors:
            m = motors[0]
            closed = any("did not end at zero" in r for r in m.get("repairs") or [])
            out.append({"simfile_id": str(e.get("simfile_id")), "file": str(e["file"]), "sha256": e.get("sha256"), "motor": m,
                        "points": len(m["points"]) - (1 if closed else 0)})    # the points the file holds
    out.sort(key=lambda c: (-c["points"], c["simfile_id"]))
    return out[:n]


def rse_cg_checks(text: str, it_ref: float) -> dict:
    import xml.etree.ElementTree as ET
    r = rse_checks(text, it_ref)
    root = ET.fromstring(text)
    e = root.find(".//engine")
    rows = list(root.iter("eng-data"))
    ms = [float(x.get("m")) for x in rows]
    return {"well_formed": r["well_formed"], "impulse_rel": r["impulse_rel"], "points": r["points"],
            "cg_every_point": bool(rows) and all(x.get("cg") not in (None, "") for x in rows),
            "cg_values": len({x.get("cg") for x in rows}), "auto_calc_cg": e.get("auto-calc-cg") if e is not None else None,
            "mass_not_increasing": all(a >= b for a, b in zip(ms, ms[1:]))}


def trim_one(c: dict, max_points: int = 32) -> dict:
    from rocketstudio.io import eng
    from rocketstudio.solid import export as sol
    from rocketstudio.testdata import export as tx
    m = c["motor"]
    t, f = [p[0] for p in m["points"]], [p[1] for p in m["points"]]
    hw = {"outer_diameter_m": m["diameter_m"], "length_m": m["length_m"], "propellant_mass_kg": m["propellant_mass_kg"],
          "dry_mass_kg": max(m["total_mass_kg"] - m["propellant_mass_kg"], 0.0), "designation": m.get("designation", ""),
          "manufacturer": m.get("manufacturer", ""), "max_points": max_points}
    v = tx.curve_values(t, f, hw, f"ThrustCurve.org file {c['simfile_id']} (cert data)", rasp_origin=True)
    s = v["curve_points"]["summary"]
    te, tr = sol.to_eng(v), sol.to_rse(v)
    back = eng.read(te)[0]
    it = s["impulse_trimmed_Ns"]
    return {"simfile_id": c["simfile_id"], "file": c["file"], "sha256": c.get("sha256"), "points_raw": c["points"],
            "max_points": max_points, "trim_start_s": s["start_s"], "trim_end_s": s["end_s"], "points_trimmed": s["points_trimmed"],
            "cut_before": s["cut_before"], "cut_after": s["cut_after"], "points_reduced": s["points_reduced"],
            "impulse_trimmed_Ns": it, "impulse_reduced_Ns": s["impulse_reduced_Ns"], "peak_trimmed_N": s["peak_trimmed_N"],
            "peak_reduced_N": s["peak_reduced_N"], "scale": s["scale"], "shape_error_N": s["shape_error_N"],
            "eng": {"points": len(back["points"]), "last_thrust_zero": back["points"][-1][1] == 0.0,
                    "impulse_rel": abs(back["total_impulse_Ns"] - it) / it},
            "rse": rse_cg_checks(tr, it)}


def p_trim_reduction(d: Path = TC_SNAPSHOT) -> dict:
    if not (d / "manifest.json").is_file():
        return {"error": f"{d.relative_to(ROOT).as_posix()}/manifest.json missing: the MOT-07 snapshot (run_T18 tcbundle) is needed"}
    info = {}
    try:
        info = json.loads((d / "BUNDLE.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return {"snapshot": {"dir": d.relative_to(ROOT).as_posix(), "snapshot_utc": info.get("snapshot_utc"), "files": info.get("files")},
            "rule": "3 cert RASP files with the most points; trim at 5 % of the peak; 32 points (TST-09, PLAN 8.4)",
            "curves": [trim_one(c) for c in tst09_curves(d)]}


# ----------------------------------------------------------------------------- M1: module, pipeline, CLI, apply, stale

def _td_inputs(seed: int = 3) -> tuple[dict, dict]:
    from rocketstudio.testdata import synth
    rec, tr = synth.hybrid_record(noise=NOISE, seed=seed)
    inp = {"records": [{"id": "r1", "name": "synthetic hybrid", "channels": rec.channels, "mapping": {"columns": {"time": {"column": "t"}}},
                        "motor": {"throat_diameter_m": tr["fixed"]["throat_diameter_m"], "oxidizer_mass_kg": tr["oxidizer_mass_kg"],
                                  "fuel_mass_kg": tr["fuel_mass_measured_kg"]}, "settings": {}}],
           "active": "r1",
           "calibration": {"record_id": "r1", "model": "hybrid_single_port", "fixed": tr["fixed"], "target": "hybrid",
                           "fuel_mass": {"kg": tr["fuel_mass_measured_kg"], "sigma_kg": tr["fuel_mass_sigma_kg"]}}}
    return inp, tr


def p_module() -> dict:
    from rocketstudio.core import pipeline, schema, state
    from rocketstudio.io import project_file
    inp, tr = _td_inputs()
    p = schema.new_project("t20")
    p.modules["test_data"] = schema.ModuleData(inputs=inp)
    out = pipeline.solve(p, "test_data", upstream=False)
    res = {"pipeline_solved": out[-1].status == "solved"}
    v = p.results["test_data"].values
    res["result_has_reduction"] = bool(v["records"]["r1"]["kpis"].get("cstar_m_s"))
    res["result_has_residuals"] = bool(v["records"]["r1"]["residuals"])
    cal = v.get("calibration") or {}
    res["result_has_calibration"] = bool(cal.get("parameters"))
    res["calibration_with_uncertainty"] = bool(v.get("uncertainty")) and all(
        r.get("std_error") and r["ci_low"] < r["value"] < r["ci_high"] and r.get("level") == LEVEL for r in v["uncertainty"])
    p.modules["test_data"].inputs["records"][0]["channels"]["thrust"][500] += 1.0
    res["stale_on_record_change"] = state.status(p, "test_data") == "stale"
    p.modules["test_data"].inputs["records"][0]["channels"]["thrust"][500] -= 1.0
    p.modules["test_data"].inputs["records"][0]["mapping"]["columns"]["time"]["unit"] = "ms"
    res["stale_on_mapping_change"] = state.status(p, "test_data") == "stale"
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.rocketstudio"
        pp = schema.new_project("t20cli")
        pp.modules["test_data"] = schema.ModuleData(inputs=inp)
        f.write_text(project_file.dumps(pp), encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "rocketstudio", "solve", "test_data", str(f), "--json", "--no-store"], cwd=str(ROOT),
                           env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")), capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        res["cli_solved"] = r.returncode == 0
        res["cli_tail"] = (r.stdout + r.stderr)[-300:]
    res.update(_apply_undo(inp, tr))
    return res


def _apply_undo(inp: dict, tr: dict) -> dict:
    sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines
    out = {}
    hyb = {"mode": "simulate", "propellant": {"pair": "N2O/HTPB", "fuel_density_kg_m3": 930.0, "combustion_efficiency": 1.0},
           "regression": {"law_id": "ZK06-02"}, "grain": {"port_diameter_m": 0.025, "outer_diameter_m": 0.07, "length_m": 0.35},
           "nozzle": {"throat_diameter_m": 0.014, "exit_diameter_m": 0.035, "efficiency": 1.0},
           "feed": {"kind": "constant", "mdot_kg_s": 0.25, "duration_s": 5.0, "oxidizer": "N2O"}}
    with tempfile.TemporaryDirectory() as td:
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(Path(td) / "user")
        httpd, sc, _ = start(Path(td), engines=DownEngines())
        try:
            port = httpd.server_port
            req(port, "POST", "/v1/project/new", {"name": "t20"})
            req(port, "POST", "/v1/project/inputs", {"module": "hybrid", "inputs": hyb})
            req(port, "POST", "/v1/project/inputs", {"module": "test_data", "inputs": inp})
            from rocketstudio.api.worker import pipeline_solve
            res = pipeline_solve({"document": sc.session.document(), "module": "test_data", "use_cache": False, "force": True,
                                  "store": None, "settings": None}, None, None)
            sc.session.merge_solved(res["document"], ["test_data"])
            before = req(port, "GET", "/v1/project/status")[1].get("revision")
            hb = sc.session.module("hybrid")["inputs"]
            st, body = req(port, "POST", "/v1/testdata/apply", {})
            out["apply_status"] = st
            out["apply_body"] = {k: body.get(k) for k in ("target", "changed", "skipped", "code", "message")}
            ha = sc.session.module("hybrid")["inputs"]
            after = req(port, "GET", "/v1/project/status")[1].get("revision")
            out["apply_one_undo_step"] = st == 200 and ha != hb and (after - before == 1 if isinstance(after, int) and isinstance(before, int) else True)
            req(port, "POST", "/v1/project/undo", {})
            out["undo_restores"] = sc.session.module("hybrid")["inputs"] == hb
        finally:
            stop(httpd)
    return out


# ----------------------------------------------------------------------------- S1: SH-09 hybrid examples

def p_examples() -> dict:
    from rocketstudio.core import pipeline, state
    from rocketstudio.io import project_file
    ix = json.loads((ROOT / "examples" / "index.json").read_text(encoding="utf-8"))
    out = []
    for x in ix.get("examples") or []:
        if not str(x.get("id", "")).startswith("hybrid-"):
            continue
        row = {"id": x["id"], "feed": x.get("feed"), "sources": x.get("sources") or [], "own_data": x.get("own_data") is True}
        try:
            p = project_file.loads((ROOT / "examples" / x["file"]).read_text(encoding="utf-8"))
            res = pipeline.solve(p, "hybrid", upstream=True)
            row["solved"] = res[-1].status == "solved"
            row["error"] = getattr(res[-1], "error", None)
            row["stale"] = any(state.status(p, m) == "stale" for m in p.modules if m in ("hybrid", "thermo"))
            v = p.results["hybrid"].values if row["solved"] else None
            if v:
                row["values"] = {k: v["nominal"][k] for k in ("total_impulse_Ns", "burn_time_s", "average_thrust_N", "pc_max_Pa", "of_average")}
                row["class"] = v["nominal"]["class"]["designation"]
        except Exception as exc:  # noqa: BLE001
            row.update(solved=False, error=_err(exc))
        out.append(row)
    return {"hybrid": out}


# ----------------------------------------------------------------------------- stages

def load(rel: str):
    p = OUT / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def stage_engine() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    eng: dict = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S")}
    for name, fn in (("calibration", p_calibration), ("coldflow", p_coldflow), ("reduction_published", p_reduction_published),
                     ("reduction_planted", p_reduction_planted), ("burn", p_burn), ("fuzz", p_fuzz), ("hybrid_export", p_hybrid_export),
                     ("testdata_export", p_testdata_export), ("trim_reduction", p_trim_reduction), ("module", p_module),
                     ("examples", p_examples)):
        _part(name, fn, eng)
        (OUT / "engine.json").write_text(json.dumps(redact(eng), indent=1, default=str, allow_nan=True) + "\n", encoding="utf-8")
    return 0


def stage_env() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    from importlib.metadata import version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("CoolProp", "cea", "numpy", "scipy", "pydantic"):
        try:
            env[d] = version(d)
        except Exception:  # noqa: BLE001
            env[d] = None
    (OUT / "env.json").write_text(json.dumps(redact(env), indent=1) + "\n", encoding="utf-8")
    return 0


def stage_report() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "engine": {k: (v if not isinstance(v, dict) else {kk: vv for kk, vv in v.items() if kk not in ("record", "records", "cases", "named", "variants")})
                    for k, v in (load("engine.json") or {}).items()}}
    ui = load("ui.json") or {}
    m["ui"] = {k: ui.get(k) for k in ("source", "console_errors", "external_requests", "page_switch", "contrast")}
    (OUT / "metrics.json").write_text(json.dumps(redact(m), indent=1, default=str) + "\n", encoding="utf-8")
    try:
        import verify_T20 as V
        lines = ["# T20 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
        eng, mm = load("engine.json"), load("metrics.json")
        for label, fn in V.checks(eng, ui or None, mm):
            if label.startswith("U1"):
                continue
            try:
                ok, msg = fn()
            except Exception as exc:  # noqa: BLE001
                ok, msg = False, f"crashed: {exc}"
            lines.append(f"| {label} | {'PASS' if ok else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
        (OUT / "summary.md").write_text(redact("\n".join(lines)) + "\n", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        (OUT / "summary.md").write_text(f"# T20 results\n\nsummary not written: {exc}\n", encoding="utf-8")
    return 0


def main(argv: list[str]) -> int:
    stages = {"env": stage_env, "engine": stage_engine, "report": stage_report}
    if len(argv) != 1 or argv[0] not in stages:
        print("usage: run_T20.py env|engine|report")
        return 2
    return stages[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
