"""verify_T16: Monte Carlo v1 (PLAN 11.0 rule 4; T16 "Checks first"; MC-01, MC-02, MC-03, MC-05, MC-08, UX-MC1, UX-MC2, UX-MC3,
UX-C19; FLT-17 and FLT-18 carried from T15; PLAN 4.3, 8.9, 8.11, 8.12).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T16.ps1). Reads what tools/run_T16.py measured (results/T16: engine.json from
source "laptop", ui/e2e.json from the installed app, source "webview2", and the offline capture of the page run) and runs the
code checks and unit tests itself. Cloud dry runs carry other source names and never count: every measured check accepts only
laptop measurements. Thresholds are PLAN 8.9's and the T16 prompt's, written here before any T16 Monte Carlo code, and never
loosened (PLAN 11.0 rule 4).

Engine (source "laptop"; the same code runs in the cloud as a dry run)
  D1  bit-identical repeat (PLAN 8.9 "Reproducibility"): the same seed and inputs give the same runs, bit for bit, serially in
      one process and in the app's warm worker pool with 1, 2 and the physical cores' number of workers (>= 24 runs, every
      output of every run compared through a digest of its exact float text); the serial run repeated gives the same digest; a
      different master seed gives a different one (the check is not vacuous)
  E1  ellipse coverage (PLAN 8.9 radii): on >= 100,000 synthetic 2-D Gaussian points (correlated, unequal axes, offset), the
      fraction inside the Mahalanobis radius r of the sample's own mean and covariance is within +-1 % of 1 - exp(-r^2/2) for
      1 sigma (r = 1, 39.35 %), 2 sigma (r = 2, 86.47 %), 3 sigma (r = 3, 98.89 %) and 95 % (r = 2.4477, 95.00 %). "+-1 % of
      theory" is read as 1 % of the theoretical fraction (relative), the stricter of the two readings for all four radii; the
      theory values are recomputed here and must equal PLAN 8.9's printed percentages to 0.005 percentage points
  R1  our statistics vs RocketPy 1.13.0's own MonteCarlo on the same inputs: the same rocket (the rebuilt Calisto, V-FLT-21, as
      our adapter gives it to RocketPy), the same dispersions (structure mass, structure CG, total impulse, rail inclination,
      rail heading, each parachute's CdS and lag), >= 500 runs each. Tolerances, written before running (ADR-016):
        mean    |mean_ours - mean_rocketpy| <= 3 standard errors of the difference, SE = sqrt(s1^2/n1 + s2^2/n2)
        sigma   (s_ours / s_rocketpy)^2 inside the two-sided 99 % band of the F distribution with (n1 - 1, n2 - 1) degrees of
                freedom (the two-sample form of the chi-square band: both sigmas are estimates)
      for apogee, landing east, landing north, rail-exit speed and max Mach (5 quantities); both seeded, so the outcome is
      reproducible; RocketPy's plotting never called (PLAN C7); 0 network attempts; no failed run on either side
  W1  1,000-run wall time measured on the laptop with the app's warm pool at the physical cores' number of workers: 1,000 runs
      finished (0 lost), wall time and pool start-up reported against PLAN 2's estimate (15-40 min)
  C1  cancel keeps the finished runs (MC-02): a run cancelled after >= 10 finished runs keeps every finished run, each bit-
      identical to the same index of the uninterrupted run, and says it is incomplete; resuming finishes it, and the resumed
      result (runs and statistics) equals the uninterrupted run bit for bit; extending N reuses the runs already flown and
      equals an uninterrupted run of the larger N
  K1  watchdog (PLAN 8.9): a run that hangs is stopped by the watchdog and reported as failed with that reason, the other runs
      finish, and the pool goes on; no max_tasks_per_child anywhere in the Monte Carlo code (T3: it hangs on Python 3.12 on
      Windows); the default pool size is the physical cores' number
  S1  stale propagation (UX-X1, SH-04): a change to the flight inputs, the design, the motor, the environment (wind) or the
      recovery marks Monte Carlo Stale, and so does a change to its own inputs (runs, seed, a distribution); a changed
      safety limit, the site's ceiling, the launch-field boundary or the number of workers marks nothing Stale; undoing each
      change makes it Solved again
  B1  old project files open and save byte-identical with T16's registry (engine/tests/data/projects, >= 5 files); a project
      whose Monte Carlo inputs were changed and reset is byte-identical; a project with a Monte Carlo result round-trips
  P1  Monte Carlo is in core.modules.PROVIDERS with a pydantic AsGiven input model; it depends on flight (and the modules flight
      reads); the pipeline solves it
  M1  outputs (MC-03, MC-05, MC-08): the statistics table (mean, sigma, min, max, p5, p50, p95) equals numpy's on the runs
      (<= 1e-12 relative); each ellipse's semi-axes squared over r^2 equal the covariance's eigenvalues (<= 1e-9 relative); the
      field check passes a field that holds the ellipse, warns for one that cuts it, and agrees with a dense boundary test on
      every case; the convergence curve's last point equals the full sample's mean and sigma; histogram counts sum to the
      runs; the landing map carries the nominal track and the failure-mode impact points (FLT-17)
  U2  UX-C19 and FLT-18 through the sidecar routes: with a fresh Monte Carlo result the Flight cards carry +-1 sigma equal to the
      result's sigma of the same quantity (<= 1e-12 relative) and a histogram of its runs; after a flight input changes the
      sigmas are hidden (absent); the ceiling check's Monte Carlo 3-sigma apogee equals mean + 3 sigma of the runs' apogees
      (<= 1e-12 relative), warns exactly above the ceiling with no new solve, and reads n/a while the result is stale
  N1  0 network connection attempts over every RocketPy flight the engine stage flies (>= 1,000 flights, counted in the
      workers)
Page path, measured in the installed app on the laptop (source "webview2")
  P2  Monte Carlo page switch < 150 ms (UX-PF1, PLAN 8.11): first visit and >= 3 later visits
  U1  page run (MC-01, MC-02, MC-03, MC-05, MC-08, UX-MC1, UX-MC2, UX-MC3, UX-C19, FLT-17, FLT-18): every ID has at least one
      assertion and none failed; the numbers on the page equal the result's; 0 console errors; >= 10 screenshots on disk
      (Dark and Light; the owner approves them)
  N2  0 network packets in the page run (PLAN 4.3, C7, 11.0 rule 7): tools/offline_check.ps1 -Task T16 with tools/t16/
      tour_T16.ps1 (the shipped app runs a Monte Carlo in its worker pool and opens every Monte Carlo tab): 0 app network
      events and 0 DNS queries outside the named exceptions, loopback traffic seen, a default route up, the tour finished
      without errors
Code
  X1  no third-party branding in the page's UI strings (UI_SPEC 11 check 9) and no address off this computer in its code
  T2  T16 unit tests (test_mc_*.py, test_api_mc*.py, tools/t16/test_verify_T16.py): 0 failed, 0 skipped
  H1  results current: results/T16/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T16: PASS" only if all pass.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from measured_on import counts  # noqa: E402

OUT = ROOT / "results" / "T16"

# ---- thresholds (T16 prompt, PLAN 8.9, 8.11, 8.12; never loosened, PLAN 11.0 rule 4)
REPRO_RUNS_MIN = 24
REPRO_POOLS_FIXED = (1, 2)            # plus the physical cores' number (PLAN 8.9: "every pool size reproduced serial")
ELLIPSE_POINTS_MIN = 100_000
ELLIPSE_RADII = {"1sigma": 1.0, "2sigma": 2.0, "3sigma": 3.0, "95": 2.4477}            # PLAN 8.9 Mahalanobis radii
ELLIPSE_PLAN_PCT = {"1sigma": 39.35, "2sigma": 86.47, "3sigma": 98.89, "95": 95.0}      # PLAN 8.9 printed coverage
ELLIPSE_REL_TOL = 0.01                # +-1 % of theory (relative to the theoretical fraction)
ELLIPSE_PLAN_PP = 0.005               # the radii must give PLAN's printed percentages to their last digit
XC_RUNS_MIN = 500
XC_MEAN_SE = 3.0                      # means within 3 standard errors of the difference
XC_F_LEVEL = 0.99                     # sigma ratio squared inside the two-sided 99 % F band
XC_QUANTITIES = ("apogee_agl_m", "landing_x_m", "landing_y_m", "rail_exit_speed_m_s", "max_mach")
XC_PARAMETERS = ("structure_mass", "structure_cg", "thrust_scale", "rail_inclination", "rail_heading", "chute_cd", "chute_delay")
ROCKETPY_VERSION = "1.14.0"          # the pin of engine/requirements.txt; 1.13.0 until T32a (ADR-037)
WALL_RUNS = 1000
WALL_ESTIMATE_MIN = (15.0, 40.0)      # PLAN 2 (reported, not gated)
CANCEL_KEPT_MIN = 10
STATS_REL = 1e-12
AXES_REL = 1e-9
KPI_REL = 1e-12
CEIL_REL = 1e-12
STATS_FIELDS = ("mean", "sd", "min", "max", "p5", "p50", "p95")
STALE_YES = ("flight_inputs", "design", "motor", "environment", "recovery", "mc_inputs")
STALE_NO = ("limit", "ceiling", "field", "workers")
MC_DEPS = ("flight",)
FLIGHTS_MIN = 1000
PROJECT_FILES_MIN = 5
PAGE_SWITCH_MS = 150.0                # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 3
SHOTS_MIN = 10
UX_IDS = ("MC-01", "MC-02", "MC-03", "MC-05", "MC-08", "UX-MC1", "UX-MC2", "UX-MC3", "UX-C19", "FLT-17", "FLT-18")
SOURCE = "laptop"
UI_SOURCE = "webview2"
RUN_HINT = "laptop: tools\\run_T16.ps1 -Stage all"
PAGE_FILES = ("app/ui/shell/js/pages/mc*.js",)
MC_CODE = ("engine/rocketstudio/mc/*.py", "engine/rocketstudio/api/t16.py")
BRANDS = re.compile(r"\b(RPL|Engine Workbench|OpenRocket|RocketPy|ShockXRay|AltOS|Google Earth|OpenStreetMap|Mapbox)\b")
OFFBOX = re.compile(r"""["'`]\s*(?:https?|wss?)://(?!127\.0\.0\.1|localhost)""", re.I)


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(d, what: str, source: str = SOURCE):
    if not d:
        return False, f"{what} not measured yet ({RUN_HINT})"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
    return True, ""


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _fin(x) -> bool:
    return math.isfinite(_num(x))


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def _eng(eng, part: str):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return None, msg
    err = (eng.get("errors") or {}).get(part)
    if err:
        return None, f"{part} crashed in the engine stage: {err}"
    d = eng.get(part)
    if not d:
        return None, f"engine.json has no {part!r}"
    return d, ""


def f_band(n1: int, n2: int, level: float = XC_F_LEVEL) -> tuple[float, float]:
    """Two-sided band of the F distribution with (n1 - 1, n2 - 1) degrees of freedom."""
    from scipy.stats import f
    a = (1.0 - level) / 2.0
    return float(f.ppf(a, n1 - 1, n2 - 1)), float(f.ppf(1.0 - a, n1 - 1, n2 - 1))


# ----------------------------------------------------------------------------- engine

def d1(eng):
    d, msg = _eng(eng, "repro")
    if d is None:
        return False, msg
    probs = []
    pc = int(_num(d.get("physical_cores")) if _fin(d.get("physical_cores")) else 0)
    if pc < 1:
        probs.append(f"physical cores {d.get('physical_cores')!r}")
    n = _num(d.get("n_runs"))
    if not n >= REPRO_RUNS_MIN:
        probs.append(f"{d.get('n_runs')} runs compared (>= {REPRO_RUNS_MIN})")
    var = {v.get("name"): v for v in d.get("variants") or []}
    serial = var.get("serial") or {}
    if not serial.get("digest"):
        probs.append("no serial run")
    need_pools = sorted({*REPRO_POOLS_FIXED, max(pc, 1)})
    for k in need_pools:
        v = var.get(f"pool_{k}")
        if not v:
            probs.append(f"pool of {k} workers not run")
            continue
        if int(_num(v.get("workers"))) != k:
            probs.append(f"pool_{k} ran with {v.get('workers')} workers")
        if v.get("digest") != serial.get("digest"):
            probs.append(f"pool of {k}: digest {str(v.get('digest'))[:12]} != serial {str(serial.get('digest'))[:12]} "
                         f"(first difference: {v.get('first_diff')})")
    for v in var.values():
        if _num(v.get("n_ok")) != n:
            probs.append(f"{v.get('name')}: {v.get('n_ok')} of {d.get('n_runs')} runs ok")
    if d.get("repeat_digest_equal") is not True:
        probs.append("the serial run repeated gave another digest")
    if d.get("other_seed_digest_differs") is not True:
        probs.append("another master seed gave the same digest (comparison vacuous)")
    if probs:
        return _fail(probs)
    return True, (f"{int(n)} runs bit-identical: serial and pools of {', '.join(str(k) for k in need_pools)} workers "
                  f"({pc} physical cores); repeat identical; another seed differs")


def e1(eng):
    d, msg = _eng(eng, "ellipse")
    if d is None:
        return False, msg
    probs, out = [], []
    if not _num(d.get("n")) >= ELLIPSE_POINTS_MIN:
        probs.append(f"{d.get('n')} synthetic points (>= {ELLIPSE_POINTS_MIN})")
    cov = d.get("cov") or []
    try:
        c = [[float(x) for x in row] for row in cov]
        if not (len(c) == 2 and abs(c[0][1]) > 0.05 * math.sqrt(c[0][0] * c[1][1]) and max(c[0][0], c[1][1]) > 1.5 * min(c[0][0], c[1][1])):
            probs.append("synthetic points not correlated with unequal axes (the test would miss orientation errors)")
    except (TypeError, ValueError, IndexError):
        probs.append(f"covariance {cov!r}")
    rows = {r.get("label"): r for r in d.get("rows") or []}
    for lab, r in ELLIPSE_RADII.items():
        theory = 1.0 - math.exp(-r * r / 2.0)
        if abs(theory * 100.0 - ELLIPSE_PLAN_PCT[lab]) > ELLIPSE_PLAN_PP:
            probs.append(f"{lab}: r {r} gives {theory * 100:.3f} %, PLAN 8.9 prints {ELLIPSE_PLAN_PCT[lab]} %")
        row = rows.get(lab)
        if not row:
            probs.append(f"{lab}: not measured")
            continue
        if _num(row.get("r")) != r:
            probs.append(f"{lab}: measured with r {row.get('r')}, PLAN 8.9 radius {r}")
        fr = _num(row.get("fraction"))
        e = abs(fr - theory) / theory if math.isfinite(fr) else math.nan
        if not (math.isfinite(e) and e <= ELLIPSE_REL_TOL):
            probs.append(f"{lab}: {fr * 100:.3f} % inside vs {theory * 100:.3f} % ({e * 100:.2f} % of theory, tolerance 1 %)")
        else:
            out.append(f"{lab} {fr * 100:.2f} % ({(fr - theory) / theory * 100:+.2f} %)")
    if probs:
        return _fail(probs)
    return True, f"{int(_num(d.get('n')))} points: " + ", ".join(out) + " of theory (tolerance 1 %)"


def r1(eng):
    d, msg = _eng(eng, "crosscheck")
    if d is None:
        return False, msg
    probs, out = [], []
    if d.get("rocketpy_version") != ROCKETPY_VERSION:
        probs.append(f"RocketPy {d.get('rocketpy_version')!r}, pinned {ROCKETPY_VERSION}")
    n1, n2 = _num(d.get("n_ours")), _num(d.get("n_rocketpy"))
    if not (n1 >= XC_RUNS_MIN and n2 >= XC_RUNS_MIN):
        probs.append(f"{d.get('n_ours')} ours / {d.get('n_rocketpy')} RocketPy runs (>= {XC_RUNS_MIN} each)")
    for k in ("failed_ours", "failed_rocketpy"):
        if _num(d.get(k)) != 0:
            probs.append(f"{k} {d.get(k)}")
    missing = [p for p in XC_PARAMETERS if p not in (d.get("parameters") or [])]
    if missing:
        probs.append(f"parameters not dispersed on both sides: {missing}")
    if _num(d.get("plots_called")) != 0:
        probs.append(f"RocketPy's plotting called {d.get('plots_called')} times (PLAN C7)")
    if _num(d.get("network_attempts")) != 0:
        probs.append(f"{d.get('network_attempts')} network attempts")
    q = d.get("quantities") or {}
    if probs:
        return _fail(probs)
    lo, hi = f_band(int(n1), int(n2))
    for k in XC_QUANTITIES:
        a, b = (q.get(k) or {}).get("ours") or {}, (q.get(k) or {}).get("rocketpy") or {}
        m1, s1, k1 = _num(a.get("mean")), _num(a.get("sd")), _num(a.get("n"))
        m2, s2, k2 = _num(b.get("mean")), _num(b.get("sd")), _num(b.get("n"))
        if not all(math.isfinite(x) for x in (m1, s1, m2, s2)) or k1 != n1 or k2 != n2 or not (s1 > 0 and s2 > 0):
            probs.append(f"{k}: ours {a}, RocketPy {b}")
            continue
        se = math.sqrt(s1 * s1 / n1 + s2 * s2 / n2)
        z = (m1 - m2) / se
        ratio = (s1 / s2) ** 2
        if abs(z) > XC_MEAN_SE:
            probs.append(f"{k}: means {m1:.4g} vs {m2:.4g}, {z:+.2f} SE (<= {XC_MEAN_SE:g})")
        if not lo <= ratio <= hi:
            probs.append(f"{k}: sigma {s1:.4g} vs {s2:.4g}, ratio^2 {ratio:.3f} outside the 99 % F band {lo:.3f}..{hi:.3f}")
        out.append(f"{k} {z:+.2f} SE, sd ratio^2 {ratio:.3f}")
    if probs:
        return _fail(probs)
    return True, f"{int(n1)} ours vs {int(n2)} RocketPy runs: " + "; ".join(out) + f" (F band {lo:.3f}..{hi:.3f})"


def w1(eng):
    d, msg = _eng(eng, "walltime")
    if d is None:
        return False, msg
    probs = []
    if _num(d.get("n_runs")) != WALL_RUNS:
        probs.append(f"{d.get('n_runs')} runs (needs {WALL_RUNS})")
    if _num(d.get("ok")) != WALL_RUNS or _num(d.get("lost")) != 0:
        probs.append(f"{d.get('ok')} runs finished, {d.get('lost')} lost, {d.get('failed')} failed")
    pc = _num(d.get("physical_cores"))
    if not (pc >= 1 and _num(d.get("workers")) == pc):
        probs.append(f"{d.get('workers')} workers for {d.get('physical_cores')} physical cores")
    if d.get("pool") != "app":
        probs.append(f"pool {d.get('pool')!r} (needs the app's warm worker pool)")
    wall = _num(d.get("wall_s"))
    if not (math.isfinite(wall) and wall > 0):
        probs.append(f"wall time {d.get('wall_s')}")
    if probs:
        return _fail(probs)
    lo, hi = WALL_ESTIMATE_MIN
    mins = wall / 60.0
    where = "inside" if lo <= mins <= hi else ("below" if mins < lo else "above")
    return True, (f"{WALL_RUNS} runs in {mins:.1f} min with {int(pc)} workers (pool start {_num(d.get('pool_start_s')):.1f} s, "
                  f"median {_num(d.get('per_run_median_s')):.2f} s per flight); {where} PLAN 2's {lo:g}-{hi:g} min estimate")


def c1(eng):
    d, msg = _eng(eng, "cancel")
    if d is None:
        return False, msg
    probs = []
    if not _num(d.get("kept")) >= CANCEL_KEPT_MIN:
        probs.append(f"{d.get('kept')} runs kept after the cancel (>= {CANCEL_KEPT_MIN})")
    if not _num(d.get("kept")) < _num(d.get("n")):
        probs.append(f"the cancel came after every run ({d.get('kept')} of {d.get('n')})")
    for k, what in (("kept_equal_uninterrupted", "kept runs differ from the uninterrupted run"),
                    ("resumed_equal_uninterrupted", "the resumed result differs from the uninterrupted run"),
                    ("stats_equal", "the resumed statistics differ from the uninterrupted run's"),
                    ("extended_equal", "extending N does not equal an uninterrupted run of the larger N"),
                    ("extend_reused", "extending N flew the earlier runs again")):
        if d.get(k) is not True:
            probs.append(what)
    if d.get("complete_after_cancel") is not False:
        probs.append("the cancelled result does not say it is incomplete")
    if probs:
        return _fail(probs)
    return True, (f"cancel kept {d['kept']} of {d['n']} runs, each identical; resume = uninterrupted (runs and statistics); "
                  f"{d.get('extend_from')} -> {d.get('extend_to')} runs reuses and equals")


def k1(eng, root: Path = ROOT):
    probs = []
    for pat in MC_CODE:
        for f in sorted(root.glob(pat)):
            if "max_tasks_per_child" in f.read_text(encoding="utf-8"):
                probs.append(f"{f.relative_to(root).as_posix()} uses max_tasks_per_child")
    if not any(root.glob(MC_CODE[0])):
        probs.append("no Monte Carlo code (engine/rocketstudio/mc)")
    d, msg = _eng(eng, "watchdog")
    if d is None:
        return _fail(probs + [msg])
    if d.get("hung_reported") is not True or "watchdog" not in str(d.get("reason") or "").lower():
        probs.append(f"the hung run is not reported as stopped by the watchdog ({d.get('reason')!r})")
    if d.get("others_finished") is not True:
        probs.append("the other runs did not finish")
    if d.get("pool_alive_after") is not True:
        probs.append("the pool did not go on after the hang")
    pc = _num(d.get("physical_cores"))
    if not (pc >= 1 and _num(d.get("default_workers")) == pc):
        probs.append(f"default pool size {d.get('default_workers')} for {d.get('physical_cores')} physical cores")
    if probs:
        return _fail(probs)
    return True, (f"run {d.get('hang_index')} hung, stopped by the {_num(d.get('watchdog_s')):.0f} s watchdog, the others finished; "
                  f"no max_tasks_per_child; default pool {int(pc)} workers = physical cores")


def s1(eng):
    d, msg = _eng(eng, "stale")
    if d is None:
        return False, msg
    probs = [f"{k} change does not mark Monte Carlo Stale" for k in STALE_YES if (d.get("stale") or {}).get(k) is not True]
    probs += [f"{k} change marks something Stale" for k in STALE_NO if (d.get("not_stale") or {}).get(k) is not True]
    if d.get("undo_restores") is not True:
        probs.append(f"undo does not restore Solved: {d.get('undo_each')}")
    if probs:
        return _fail(probs)
    return True, (f"{', '.join(STALE_YES)} -> Monte Carlo Stale; {', '.join(STALE_NO)} -> nothing Stale; undo restores")


def b1(eng):
    d, msg = _eng(eng, "byte_identity")
    if d is None:
        return False, msg
    probs = []
    if not _num(d.get("files")) >= PROJECT_FILES_MIN:
        probs.append(f"{d.get('files')} files round-tripped (>= {PROJECT_FILES_MIN})")
    if d.get("failed"):
        probs.append(f"not byte-identical: {d['failed'][:3]}")
    if d.get("identical") != d.get("files"):
        probs.append(f"{d.get('identical')} of {d.get('files')} identical")
    if d.get("mc_reset_identical") is not True:
        probs.append("a project whose Monte Carlo inputs were changed and reset is not byte-identical")
    if d.get("mc_result_roundtrip") is not True:
        probs.append("a project with a Monte Carlo result does not round-trip byte-identical")
    if probs:
        return _fail(probs)
    return True, f"{d['files']} files byte-identical; Monte Carlo inputs changed and reset; a Monte Carlo result round-trips"


def p1(eng):
    d, msg = _eng(eng, "carry")
    if d is None:
        return False, msg
    probs = []
    if d.get("mc_in_providers") is not True or d.get("input_model_is_asgiven") is not True:
        probs.append("Monte Carlo is not a provider with an AsGiven pydantic input model")
    deps = set(d.get("mc_deps") or [])
    if not set(MC_DEPS) <= deps:
        probs.append(f"Monte Carlo depends on {sorted(deps)} (needs {', '.join(MC_DEPS)})")
    if "mc" not in (d.get("pipeline_solved") or []):
        probs.append(f"pipeline solved {d.get('pipeline_solved')}")
    if probs:
        return _fail(probs)
    return True, f"mc provider (AsGiven), depends on {', '.join(sorted(deps))}; pipeline solves it"


def m1(eng):
    d, msg = _eng(eng, "outputs")
    if d is None:
        return False, msg
    probs = []
    if sorted(d.get("stats_fields") or []) != sorted(STATS_FIELDS):
        probs.append(f"statistics fields {d.get('stats_fields')} (needs {', '.join(STATS_FIELDS)})")
    if not _le(d.get("stats_max_rel"), STATS_REL):
        probs.append(f"statistics vs numpy {d.get('stats_max_rel')} (<= {STATS_REL:g})")
    if not _le(d.get("axes_max_rel"), AXES_REL):
        probs.append(f"ellipse semi-axes vs eigenvalues {d.get('axes_max_rel')} (<= {AXES_REL:g})")
    f = d.get("field") or {}
    if f.get("inside_pass") is not True or f.get("cut_warn") is not True:
        probs.append(f"field check: holding field {f.get('inside_pass')}, cutting field {f.get('cut_warn')}")
    if f.get("exact_vs_dense") is not True or not _num(f.get("cases")) >= 3:
        probs.append(f"field check vs dense boundary test: {f.get('exact_vs_dense')} over {f.get('cases')} cases")
    if d.get("convergence_last_equal") is not True:
        probs.append("the convergence curve's last point is not the full sample's mean and sigma")
    if d.get("hist_sum_ok") is not True:
        probs.append("histogram counts do not sum to the runs")
    if not _num(d.get("failure_points")) >= 1 or not _num(d.get("nominal_track_points")) >= 2:
        probs.append(f"landing map: {d.get('nominal_track_points')} nominal track points, {d.get('failure_points')} failure-mode points")
    if probs:
        return _fail(probs)
    return True, (f"statistics = numpy ({_num(d.get('stats_max_rel')):.1e}); axes = eigenvalues ({_num(d.get('axes_max_rel')):.1e}); "
                  f"field pass/warn exact in {int(_num(f.get('cases')))} cases; convergence ends at the sample; histograms sum; "
                  f"map: nominal track, {int(_num(d.get('failure_points')))} failure-mode points")


def u2(eng):
    d, msg = _eng(eng, "kpi")
    if d is None:
        return False, msg
    probs = []
    cards = d.get("cards") or []
    if len(cards) < 5:
        probs.append(f"{len(cards)} cards with a sigma (>= 5)")
    for c in cards:
        if not _le(c.get("rel"), KPI_REL):
            probs.append(f"{c.get('id')}: sigma {c.get('sigma')} vs the result's {c.get('expected')}")
        if not _num(c.get("samples")) >= 1:
            probs.append(f"{c.get('id')}: no histogram samples")
    if d.get("hidden_when_stale") is not True:
        probs.append("sigmas still given after a flight input changed")
    ce = d.get("ceiling") or {}
    if not _le(ce.get("rel"), CEIL_REL):
        probs.append(f"Monte Carlo 3-sigma apogee {ce.get('mc_3sigma_m')} vs mean + 3 sigma {ce.get('expected_m')}")
    if ce.get("verdict_flips") is not True or ce.get("no_solve") is not True:
        probs.append(f"3-sigma ceiling verdict: flips {ce.get('verdict_flips')}, without a solve {ce.get('no_solve')}")
    if not str(ce.get("stale_text") or "").lower().startswith("n/a"):
        probs.append(f"stale Monte Carlo: 3-sigma line {ce.get('stale_text')!r} (n/a)")
    if probs:
        return _fail(probs)
    return True, (f"{len(cards)} Flight cards with +-1 sigma = the result's; hidden when stale; 3-sigma apogee "
                  f"{_num(ce.get('mc_3sigma_m')):.1f} m = mean + 3 sigma, verdict flips with no solve, n/a when stale")


def n1(eng):
    d, msg = _eng(eng, "network")
    if d is None:
        return False, msg
    n, a = _num(d.get("flights")), _num(d.get("attempts"))
    if not n >= FLIGHTS_MIN:
        return False, f"{d.get('flights')} RocketPy flights under the guard (>= {FLIGHTS_MIN})"
    if a != 0:
        return False, f"{d.get('attempts')} connection attempts: {d.get('examples')}"
    return True, f"{int(n)} RocketPy flights (workers included), 0 connection attempts"


# ----------------------------------------------------------------------------- page path

def p2(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    ps = (ui.get("perf") or {}).get("page_switch") or {}
    first, rest = _num(ps.get("first_ms")), [_num(x) for x in ps.get("later_ms") or []]
    probs = []
    if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
        probs.append(f"first visit {first:.1f} ms (< {PAGE_SWITCH_MS:g})")
    if len(rest) < LATER_VISITS_MIN:
        probs.append(f"{len(rest)} later visits measured (>= {LATER_VISITS_MIN})")
    elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
        probs.append(f"later visits worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
    if probs:
        return _fail(probs)
    return True, f"first visit {first:.1f} ms, later worst {max(rest):.1f} ms vs < {PAGE_SWITCH_MS:g} ms"


def u1(ui, out: Path = OUT):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    cov = ui.get("coverage") or {}
    probs = []
    for i in UX_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(not x.get("ok") for x in a):
            probs.append(f"{i}: " + "; ".join(str(x.get("name"))[:60] for x in a if not x.get("ok"))[:120])
    if ui.get("console_errors") != 0:
        probs.append(f"{ui.get('console_errors')} console errors")
    if (ui.get("numbers") or {}).get("equal") is not True:
        probs.append(f"page numbers vs the result: {(ui.get('numbers') or {}).get('mismatch')}")
    shots = [s for s in ui.get("screenshots") or [] if (out / "ui" / str(s.get("file"))).is_file()]
    if len(shots) < SHOTS_MIN:
        probs.append(f"{len(shots)} screenshots on disk (>= {SHOTS_MIN})")
    themes = {s.get("theme") for s in shots}
    if not {"dark", "light"} <= themes:
        probs.append(f"screenshot themes {sorted(t for t in themes if t)}")
    if probs:
        return _fail(probs)
    return True, (f"{len(UX_IDS)} IDs, {sum(len(cov[i]) for i in UX_IDS)} assertions, 0 failed; page numbers = result; "
                  f"0 console errors; {len(shots)} screenshots")


def n2(cap, tour):
    probs = []
    if not cap:
        return False, f"capture of the page run not made ({RUN_HINT})"
    if cap.get("task") != "T16" or cap.get("mode") != "app":
        probs.append(f"capture {cap.get('task')}/{cap.get('mode')}, not T16/app")
    if cap.get("etw_ok") is not True:
        probs.append("ETW capture did not run")
    ev = _num(cap.get("app_events_not_excepted"))
    dns = _num(cap.get("app_dns_not_excepted"))
    if ev != 0 or dns != 0:
        probs.append(f"{cap.get('app_events_not_excepted')} app network events and {cap.get('app_dns_not_excepted')} DNS queries outside "
                     "the named exceptions: " + str([a.get("address") for a in cap.get("app_remote_addresses") or []][:3]))
    if not _num(cap.get("app_events_loopback")) > 0:
        probs.append("no loopback traffic seen (attribution unproven)")
    if not _num((cap.get("network") or {}).get("default_routes")) >= 1:
        probs.append("no default route during the capture (Wi-Fi off proves little)")
    t = (tour or {}).get("tour") or {}
    if "monte-carlo" not in (t.get("pages") or []):
        probs.append("the tour did not open the Monte Carlo page")
    if t.get("mc_status") != "solved" or not _num(t.get("mc_runs")) >= 1:
        probs.append(f"Monte Carlo in the tour: {t.get('mc_status')!r}, {t.get('mc_runs')} runs")
    if t.get("errors"):
        probs.append(f"tour errors: {t['errors'][:2]}")
    if probs:
        return _fail(probs)
    return True, (f"0 app network events, 0 DNS queries outside the exceptions; {cap.get('app_events_loopback')} loopback events; "
                  f"Monte Carlo of {int(_num(t.get('mc_runs')))} runs in the worker pool, every tab in the run")


# ----------------------------------------------------------------------------- code

def page_files(root: Path = ROOT) -> list[Path]:
    return sorted({f for p in PAGE_FILES for f in root.glob(p) if f.is_file()})


def x1(root: Path = ROOT):
    files = page_files(root)
    if not files:
        return False, "no Monte Carlo page files"
    probs = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = line.strip()
            if s.startswith("//") or s.startswith("*"):
                continue
            if BRANDS.search(line):
                probs.append(f"{f.relative_to(root).as_posix()}:{i} names a third-party product")
            if OFFBOX.search(line):
                probs.append(f"{f.relative_to(root).as_posix()}:{i} has an address off this computer")
    if probs:
        return _fail(probs)
    return True, f"{len(files)} files: no third-party branding in UI strings, no address off this computer"


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    unit = ROOT / "engine/tests/unit"
    tests = sorted(str(p) for pat in ("test_mc_*.py", "test_api_mc*.py") for p in unit.glob(pat))
    if len(tests) < 4:
        return False, f"only {len(tests)} T16 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t16/test_verify_T16.py")], "t16")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T16 import code_hash
    if not m:
        return False, f"results/T16/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, ui, cap, tour, m):
    return [
        ("D1 bit-identical repeat: serial and pools of 1, 2 and physical-core workers", lambda: d1(eng)),
        ("E1 ellipse coverage on 100,000 Gaussian points within 1 % of theory", lambda: e1(eng)),
        ("R1 our statistics vs RocketPy's own MonteCarlo within sampling error", lambda: r1(eng)),
        ("W1 1,000-run wall time on the laptop", lambda: w1(eng)),
        ("C1 cancel keeps finished runs; resume = uninterrupted", lambda: c1(eng)),
        ("K1 watchdog stops a hung run; no max_tasks_per_child; pool = physical cores", lambda: k1(eng)),
        ("S1 stale propagation (flight and upstream -> Monte Carlo; limits stale nothing)", lambda: s1(eng)),
        ("B1 old project files open and save byte-identical", lambda: b1(eng)),
        ("P1 Monte Carlo provider, dependencies, pipeline", lambda: p1(eng)),
        ("M1 statistics, ellipses, field check, convergence, histograms, map (MC-03/05/08)", lambda: m1(eng)),
        ("U2 UX-C19 +-1 sigma on the Flight cards; FLT-18 3-sigma apogee", lambda: u2(eng)),
        ("N1 0 network attempts during the Monte Carlo flights", lambda: n1(eng)),
        ("P2 page switch to Monte Carlo < 150 ms", lambda: p2(ui)),
        ("U1 Monte Carlo page (MC-01/02/03/05/08, UX-MC1..MC3, UX-C19, FLT-17, FLT-18)", lambda: u1(ui)),
        ("N2 0 network packets in the page run", lambda: n2(cap, tour)),
        ("X1 no third-party branding, no off-box address in the page", x1),
        ("T2 T16 unit tests", t2),
        ("H1 results current", lambda: h1(m)),
    ]


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui/e2e.json"), load("metrics.json")
    cap, tour = load("logs/offline/offline_check_app.json"), load("logs/offline/tour_report.json")
    ok_all = True
    for label, fn in checks(eng, ui, cap, tour, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T16: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
