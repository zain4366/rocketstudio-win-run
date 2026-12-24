"""verify_T21: Monte Carlo advanced (MC-04, MC-06, MC-07, MC-09), throat erosion (SOL-12) and its fit from a static fire
(TST-08), the Sensitivity page (UX-MC4) (PLAN 11.0 rule 4; T21 "Checks first"; PLAN 8.4, 8.9, 8.11, 8.13).

Run with the engine venv's Python (tools/verify_T21.ps1). Reads what tools/run_T21.py measured (results/T21/engine.json, and
results/T21/openmotor.json for the dev-only openMotor cross-check) and what the page run tools/t21/e2e_T21.cjs measured
(results/T21/ui.json); runs the repository checks and the unit tests itself. Numbers count only from source "laptop"
(engine.json), "laptop-openmotor" (openmotor.json) and "webview2" (ui.json, the installed app). Cloud dry runs carry other source
names and never count.
The same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision 2026-12-24,
ADR-020 decision 20; tools/measured_on.py). No limit changed.

Every threshold below was written in the commit "T21: checks", before any run (ADR-021). PLAN 8.9's MC-09 row and PLAN 8.4's
TST-08 row, "proposed" in PLAN v1.2.3, are frozen in that commit. Never loosened (PLAN 11.0 rule 4).

Checks
  E1  Sobol indices on the Ishigami function (MC-04; V-MC-01): Saltelli 2010 first-order and Jansen 1999 total estimators with
      bootstrap intervals; with N = SOBOL_N base samples, for each of SOBOL_SEEDS seeds, every first-order and total index within
      SOBOL_TOL (absolute) of the analytic value; the analytic values are case.yaml's; the intervals' level is SOBOL_LEVEL and
      they come from >= BOOTSTRAP_MIN resamples
  S1  sensitivity of the project's Monte Carlo (MC-04): a seeded run of the T16 test project gives first-order and total indices
      with intervals for every dispersed input (correlated inputs as one group) and for apogee and landing distance (and every
      other output in SENS_OUTPUTS_ALL that the runs give); base sample size stated; dropped base rows <= SENS_DROPPED_MAX of N;
      the ranked table is in descending total index; the same seed reproduces every index bit for bit (repeat digest equal)
  L1  Latin hypercube (MC-07): for each N in LHS_NS and >= LHS_SEEDS_MIN seeds, every input's marginal (normal, uniform, custom,
      a truncated factor, a per-layer and a per-device input) has exactly one sample in each of the N equal-probability strata,
      in the uniform space and, for continuous inputs, in the value space through the input's own (truncated) distribution
  C1  correlated inputs (MC-07): Iman-Conover on >= CORR_MATRICES_MIN target rank-correlation matrices (the mass-CG pair among
      them) and >= CORR_SEEDS_MIN seeds, random and Latin hypercube, N = CORR_N: every off-diagonal sample rank correlation
      (Spearman) within CORR_TOL (absolute) of its target; each marginal's values are exactly those of the uncorrelated design
      (rank-preserving: the sorted columns are identical); >= NON_PSD_MIN matrices that are not positive semi-definite are refused
      with CORR_NOT_PSD_CODE, and malformed ones (not symmetric, a diagonal not 1, |r| > 1, unknown input) with CORR_INVALID_CODE
  A1  auto-stop (MC-09; PLAN 8.9 frozen at T21): seeded runs with the band edited (AUTOSTOP_BANDS) stop exactly where the rule
      says, recomputed here from the run's own running means and sd: the first count k >= AUTOSTOP_MIN_RUNS at which, for apogee
      and landing distance, the mean and the sd over the last AUTOSTOP_WINDOW runs all stay within the band of their value at k
      (max over the window of |s(m) - s(k)| / |s(k)| < band); never past the cap N; a run whose band cannot be met runs to N;
      the same seed reproduces the stop and every result bit for bit, with 1 worker and with a pool; the convergence block
      carries the stop mark
  M6  propulsion uncertainty (MC-06): TST-07 calibrated parameters and the SOL-11 grain temperature feed the Monte Carlo as
      motor rows; with only the motor's sigma on (N = MC06_N runs), the Monte Carlo sd of every output in MC06_OUTPUTS is within
      MC06_TOL of the linearised (first-order, central differences) estimate; the per-source split adds up: the variance shares
      (motor, rocket, launch, weather, recovery, interactions and other) sum to 1 within SPLIT_TOL, on the motor-only run and on
      a run with every source on
  F1  throat erosion rate fitted from a static fire (TST-08; PLAN 8.4 frozen at T21): synthetic static fires made by our solver
      from a known erosion coefficient: noise-free recovery within TST08_NOISEFREE_TOL; with measurement noise (seeded,
      >= TST08_REALISATIONS sets) the known coefficient lies inside its stated TST08_LEVEL interval in >= TST08_COVERAGE_MIN of
      them; median half-width <= TST08_HALF_MAX_REL; the stored record has the TST-07 fields (ready for MC-06 and SOL-12)
  Z1  SOL-12, zero erosion: >= ZERO_MOTORS_MIN motors (BATES, multi-segment, transients on and off, hot/cold, .ric imports)
      solved with this code and with the code before T21 (the parent of "T21: checks", a git worktree) give identical results,
      bit for bit (SHA-256 of the canonical result JSON), with the erosion input absent and with a zero rate
  Z2  SOL-12, a constant rate: throat area at every stored step vs (pi/4)(D0 + 2 r t)^2 <= AREA_TOL relative on >= 2 motors,
      transients on and off; Kn = burning area / throat area at every step (<= 1e-12 relative); the peak chamber pressure falls
      below the uneroded motor's (Kn and Pc follow)
  O1  dev-only openMotor cross-check with an erosion coefficient set (PLAN 8.4, frozen at G1): >= OM_MOTORS_MIN motors, each
      Pc,max <= OM_PC_TOL, total impulse <= OM_IT_TOL, burn time <= OM_TB_TOL; openMotor's commit recorded, never bundled
  D1  old projects: a T16 Monte Carlo project with the defaults (random sampling, no correlation, no auto-stop) reproduces the
      results of the code before T21 bit for bit (run digest and statistics), with the 3-DOF and the 6-DOF engine
  M1  module and API: sensitivity, the per-source split and the auto-stop are in the Monte Carlo result; Latin hypercube is
      selectable and random stays the default; a refused matrix reaches the API with its code; a .ric erosion coefficient is
      imported into SOL-12; the TST-08 fit is applied to the motor as ONE undo step and undo restores it; a changed diameter
      makes the fit stale
  P1  page run (UX-MC4, MC-04, MC-06, MC-07, MC-09, SOL-12, TST-08): every T21 ID has >= 1 assertion and none failed; each named
      feature (UI_FEATURES) asserted; 0 console errors; 0 external requests
  P2  UX-PF1 page switch < PAGE_SWITCH_MS on every new tab: first visit and >= LATER_VISITS_MIN later visits
  P3  contrast as T18: every new tab in all four themes, text >= TEXT_CONTRAST:1, outlines >= LINE_CONTRAST:1, >= CONTRAST_SAMPLES_MIN
      samples per theme
  P4  keyboard: every control on the new tabs reachable by Tab, and a tornado bar opens its scatter from the keyboard
  X1  validation cases V-MC-01, V-SOL-12: case.yaml + source.md, citation, table or figure, how the numbers were read; only our
      own transcription (no third-party file in the repository or the installer)
  K1  no new network calls: the mc package, testdata/erosion.py, api/t21.py and tools/t21 import no network module
  Q2  carry-overs: run_T21's verify stage accepts exactly the known failures run_T20 accepts on T20's latest commit (FR-T15-01:
      verify_T15 B1; FR-T17-01: verify_T17 S2, carried since the rebase of 2026-12-23; FR-T19-02: verify_T19 A1, B1; FR-T20-01:
      verify_T20 R1, added by T20 on 2026-12-04); its installer builds ship T18's ThrustCurve.org snapshot (MOT-07); env refreshes
      the build venv; run_T6's t2measure fix kept; APP_NAME not in results/T21 (raw .log files aside); PLAN 8.4's TST-08 row and 8.9's MC-09 row say "frozen at T21"
  U1  T21 unit tests (engine/tests/unit/test_t21_*.py, tools/t21/test_verify_T21.py): 0 failed, 0 skipped
  T1  only laptop measurements count
  H2  results current: results/T21/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T21: PASS" only if all pass.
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
OUT = ROOT / "results" / "T21"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (written in "T21: checks", before any run; ADR-021; never loosened, PLAN 11.0 rule 4)
SOBOL_TOL = 0.02                  # T21 prompt: every first-order and total index within 0.02 (absolute)
SOBOL_N = 65536                   # base samples (N (k + 2) = 327,680 evaluations of the Ishigami function)
SOBOL_SEEDS = 5
SOBOL_LEVEL = 0.95
BOOTSTRAP_MIN = 500
SENS_OUTPUTS = ("apogee_agl_m", "landing_distance_m")
SENS_OUTPUTS_ALL = ("apogee_agl_m", "landing_distance_m", "max_speed_m_s", "max_mach", "rail_exit_speed_m_s",
                    "min_stability_margin_cal", "flight_time_s")
SENS_DROPPED_MAX = 0.01           # base rows dropped (a failed run in any block) <= 1 % of N
LHS_NS = (10, 37, 100, 500, 1000)
LHS_SEEDS_MIN = 5
LHS_KINDS = ("normal", "uniform", "custom", "truncated_factor", "per_layer", "per_device")
CORR_TOL = 0.02                   # Spearman within 0.02 of the target at N = 1000 (ADR-021 decision 4)
CORR_N = 1000
CORR_MATRICES_MIN = 3
CORR_SEEDS_MIN = 5
NON_PSD_MIN = 3
CORR_NOT_PSD_CODE = "MC_CORRELATION_NOT_PSD"
CORR_INVALID_CODE = "MC_CORRELATION_INVALID"
AUTOSTOP_BAND = 0.005             # PLAN 8.9 MC-09 (frozen at T21): 0.5 %
AUTOSTOP_WINDOW = 100             # over the last 100 runs
AUTOSTOP_MIN_RUNS = 200           # after at least 200 runs
AUTOSTOP_BANDS = (0.005, 0.01)    # the default band and an edited one (SET-09: the band is editable)
AUTOSTOP_OUTPUTS = ("apogee", "distance")
MC06_TOL = 0.10                   # T21 prompt: Monte Carlo sd vs linearised estimate <= 10 %
MC06_N = 1000
MC06_OUTPUTS = ("apogee_agl_m", "max_speed_m_s")
SPLIT_TOL = 1e-9                  # variance shares sum to 1 within 1e-9 (an exact decomposition; ADR-021 decision 7)
SPLIT_SOURCES = ("motor", "rocket", "launch", "weather", "recovery", "other")
TST08_LEVEL = 0.95
TST08_REALISATIONS = 100
TST08_COVERAGE_MIN = 0.90         # as T20 C1 (>= 90 of 100; the binomial chance of a correct 95 % interval missing is ~1.5 %)
TST08_NOISEFREE_TOL = 1e-4
TST08_HALF_MAX_REL = 0.25
CAL_RECORD_FIELDS = ("id", "value", "std_error", "ci_low", "ci_high", "level", "unit", "method", "points", "dof")
ZERO_MOTORS_MIN = 5
AREA_TOL = 1e-9
KN_TOL = 1e-12
OM_PC_TOL, OM_IT_TOL, OM_TB_TOL = 0.03, 0.02, 0.03      # PLAN 8.4 cross-check vs openMotor (frozen at G1)
OM_MOTORS_MIN = 2
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 200
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("monte-carlo/Sensitivity", "monte-carlo/Convergence", "monte-carlo/Landing", "solid/Define", "test-data/Erosion")
T21_IDS = ("MC-04", "MC-06", "MC-07", "MC-09", "SOL-12", "TST-08", "UX-MC4")
UI_FEATURES = ("units", "stale_badge", "credibility_popover", "show_calculation", "tornado_chart", "ranked_table",
               "bar_click_scatter", "sampling_lhs_selectable", "correlation_matrix", "correlation_error_named", "autostop_band_editable",
               "convergence_stop_mark", "source_split_text", "motor_rows_from_test_data", "erosion_input", "erosion_fit",
               "erosion_apply_one_undo")
CASES = ("V-MC-01", "V-SOL-12")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
SOURCE = "laptop"
OM_SOURCE = "laptop-openmotor"
UI_SOURCE = "webview2"
RUN_HINT = "laptop: tools\\run_T21.ps1 -Stage all"
# exactly what run_T20.ps1 accepts on T20's latest commit (T21 prompt carry-over; ADR-021 decision 12; FR-T17-01, verify_T17 S2, came
# with the rebase of 2026-12-23)
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"], "verify_T19": ["A1", "B1"], "verify_T20": ["R1"]}
THIRD_PARTY_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".xlsx", ".xls", ".mat", ".h5", ".nc")


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str, source: str = SOURCE, what: str = "engine.json"):
    if not eng:
        return None, f"results/T21/{what} not measured yet ({RUN_HINT})"
    if not counts(eng, source):
        return None, f"{what} measured in {eng.get('source')!r}, only {source!r} counts"
    p = eng.get(part) if part else eng
    if not p:
        return None, f"{what} has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T21/ui.json not measured yet ({RUN_HINT})"
    if not counts(ui, UI_SOURCE):
        return None, f"ui.json from {ui.get('source')!r}, only {UI_SOURCE!r} (the installed app) counts"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


def _case(root: Path, cid: str):
    try:
        return json.loads((root / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ----------------------------------------------------------------------------- the auto-stop rule (MC-09), recomputed here

def rule_holds(means: list, sds: list, k: int, band: float, window: int) -> bool:
    """PLAN 8.9 MC-09 at count k (1-based) for one output: the running mean and sd over counts k - window .. k all stay within
    `band` of their value at k (relative). means[i], sds[i] are the statistics after i + 1 runs."""
    if k < window + 1 or k > len(means):
        return False
    for s in (means, sds):
        ref = s[k - 1]
        if ref is None:
            return False
        ref = float(ref)
        for m in range(k - window, k + 1):
            v = s[m - 1]
            if v is None:
                return False
            d = abs(float(v) - ref)
            if ref == 0.0:
                if d != 0.0:
                    return False
            elif not d / abs(ref) < band:
                return False
    return True


def first_stop(conv: dict, band: float, window: int, min_runs: int) -> int | None:
    """The first count k >= min_runs at which the rule holds for apogee and landing distance (None: never)."""
    series = [(conv.get(f"{o}_mean") or [], conv.get(f"{o}_sd") or []) for o in AUTOSTOP_OUTPUTS]
    n = min(len(m) for m, _ in series) if series else 0
    for k in range(max(min_runs, window + 1), n + 1):
        if all(rule_holds(m, s, k, band, window) for m, s in series):
            return k
    return None


# ----------------------------------------------------------------------------- engine checks

def e1(eng, root: Path = ROOT):
    p, why = need(eng, "sobol_ishigami")
    if not p:
        return False, why
    probs = []
    case = _case(root, "V-MC-01") or {}
    an = case.get("analytic") or {}
    if int(_num(p.get("N"))) < SOBOL_N:
        probs.append(f"N {p.get('N')} (>= {SOBOL_N})")
    for k in ("S", "ST"):
        a, b = p.get("analytic", {}).get(k) or [], an.get(k) or []
        if len(a) != 3 or len(b) != 3 or any(abs(_num(x) - _num(y)) > 1e-12 for x, y in zip(a, b)):
            probs.append(f"analytic {k} {a} differs from V-MC-01 {b}")
    rows = [r for r in p.get("rows") or [] if isinstance(r, dict)]
    if len({r.get("seed") for r in rows}) < SOBOL_SEEDS:
        probs.append(f"{len({r.get('seed') for r in rows})} seeds (>= {SOBOL_SEEDS})")
    worst = 0.0
    for r in rows:
        for k in ("S", "ST"):
            est, ref = r.get(k) or [], an.get(k) or []
            if len(est) != 3:
                probs.append(f"seed {r.get('seed')}: {k} has {len(est)} values")
                continue
            for i, (x, y) in enumerate(zip(est, ref)):
                d = abs(_num(x) - _num(y))
                if not (math.isfinite(d) and d <= SOBOL_TOL):
                    probs.append(f"seed {r.get('seed')}: {k}{i + 1} {x} vs {y} (|d| {d:.4f} > {SOBOL_TOL})")
                elif d > worst:
                    worst = d
            ci = r.get(f"{k}_ci") or []
            if len(ci) != 3 or any(not (isinstance(c, list) and len(c) == 2 and _num(c[0]) <= _num(c[1])) for c in ci):
                probs.append(f"seed {r.get('seed')}: {k} without intervals")
        if _num(r.get("level")) != SOBOL_LEVEL or int(_num(r.get("bootstrap"))) < BOOTSTRAP_MIN:
            probs.append(f"seed {r.get('seed')}: level {r.get('level')}, bootstrap {r.get('bootstrap')}")
    if not str(p.get("estimators", "")).strip():
        probs.append("estimators not named")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} seeds, N {p['N']}: every S and ST within {SOBOL_TOL} (worst {worst:.4f})"


def s1(eng):
    p, why = need(eng, "sensitivity")
    if not p:
        return False, why
    probs = []
    inputs = list(p.get("inputs") or [])
    want = list(p.get("dispersed_groups") or [])
    if not inputs or sorted(inputs) != sorted(want):
        probs.append(f"inputs {inputs} vs dispersed groups {want}")
    N = int(_num(p.get("N")))
    if N < 1:
        probs.append("base sample size not stated")
    drop = int(_num(p.get("dropped")))
    if not (0 <= drop <= SENS_DROPPED_MAX * max(N, 1)):
        probs.append(f"{p.get('dropped')} base rows dropped (<= {SENS_DROPPED_MAX:.0%} of {N})")
    if _num(p.get("level")) != SOBOL_LEVEL or int(_num(p.get("bootstrap"))) < BOOTSTRAP_MIN:
        probs.append(f"level {p.get('level')}, bootstrap {p.get('bootstrap')}")
    outs = {o: b for o, b in (p.get("outputs") or {}).items() if isinstance(b, dict)}
    for o in SENS_OUTPUTS:
        if o not in outs:
            probs.append(f"no indices for {o}")
    for o, block in outs.items():
        rows = block.get("rows") or []
        if sorted(r.get("input") for r in rows) != sorted(inputs):
            probs.append(f"{o}: rows {[r.get('input') for r in rows]}")
            continue
        for r in rows:
            for k in ("S", "ST"):
                ci = r.get(f"{k}_ci") or []
                if not (math.isfinite(_num(r.get(k))) and len(ci) == 2 and _num(ci[0]) <= _num(ci[1])):
                    probs.append(f"{o} {r.get('input')}: {k} {r.get(k)} interval {ci}")
        sts = [_num(r.get("ST")) for r in rows]
        if any(a < b for a, b in zip(sts, sts[1:])):
            probs.append(f"{o}: rows not in descending total index")
    if not p.get("digest") or p.get("digest") != p.get("repeat_digest"):
        probs.append(f"repeat digest {str(p.get('repeat_digest'))[:12]} vs {str(p.get('digest'))[:12]}")
    if probs:
        return _fail(probs)
    return True, (f"{len(inputs)} inputs x {len(outs)} outputs, N {N} ({N * (len(inputs) + 2)} runs, {drop} rows dropped), "
                  f"95 % bootstrap intervals; repeat bit for bit")


def l1(eng):
    p, why = need(eng, "lhs")
    if not p:
        return False, why
    probs = []
    cases = [c for c in p.get("cases") or [] if isinstance(c, dict)]
    for n in LHS_NS:
        seeds = {c.get("seed") for c in cases if int(_num(c.get("N"))) == n}
        if len(seeds) < LHS_SEEDS_MIN:
            probs.append(f"N {n}: {len(seeds)} seeds (>= {LHS_SEEDS_MIN})")
    kinds = {i.get("kind") for c in cases for i in c.get("inputs") or []}
    for k in LHS_KINDS:
        if k not in kinds:
            probs.append(f"no {k} input")
    checked = 0
    for c in cases:
        for i in c.get("inputs") or []:
            checked += 1
            if i.get("u_one_per_stratum") is not True:
                probs.append(f"N {c.get('N')} seed {c.get('seed')} {i.get('id')}: uniform space {i.get('u_counts_bad')}")
            if i.get("continuous") and i.get("value_one_per_stratum") is not True:
                probs.append(f"N {c.get('N')} seed {c.get('seed')} {i.get('id')}: value space {i.get('value_counts_bad')}")
    if probs:
        return _fail(probs)
    return True, f"{len(cases)} designs, {checked} marginals: exactly one sample per stratum (uniform and value space)"


def c1(eng):
    p, why = need(eng, "correlation")
    if not p:
        return False, why
    probs = []
    cases = [c for c in p.get("cases") or [] if isinstance(c, dict)]
    names = {c.get("matrix") for c in cases}
    if len(names) < CORR_MATRICES_MIN:
        probs.append(f"{len(names)} matrices (>= {CORR_MATRICES_MIN})")
    if not any(set(c.get("ids") or []) >= {"structure_mass", "structure_cg"} for c in cases):
        probs.append("no mass-CG case")
    for nm in names:
        for samp in ("random", "lhs"):
            seeds = {c.get("seed") for c in cases if c.get("matrix") == nm and c.get("sampling") == samp}
            if len(seeds) < CORR_SEEDS_MIN:
                probs.append(f"{nm} {samp}: {len(seeds)} seeds (>= {CORR_SEEDS_MIN})")
    worst = 0.0
    for c in cases:
        if int(_num(c.get("N"))) != CORR_N:
            probs.append(f"{c.get('matrix')} seed {c.get('seed')}: N {c.get('N')} (must be {CORR_N})")
        t, a = c.get("target") or [], c.get("achieved") or []
        if not t or len(t) != len(a):
            probs.append(f"{c.get('matrix')}: no achieved matrix")
            continue
        for i in range(len(t)):
            for j in range(i + 1, len(t)):
                d = abs(_num(a[i][j]) - _num(t[i][j]))
                if not (math.isfinite(d) and d <= CORR_TOL):
                    probs.append(f"{c.get('matrix')} {c.get('sampling')} seed {c.get('seed')} ({i},{j}): {a[i][j]} vs {t[i][j]}")
                else:
                    worst = max(worst, d)
        if c.get("marginals_identical") is not True:
            probs.append(f"{c.get('matrix')} seed {c.get('seed')}: marginals changed (not rank-preserving)")
    bad = [r for r in p.get("refused") or [] if isinstance(r, dict)]
    npsd = [r for r in bad if r.get("expected") == CORR_NOT_PSD_CODE]
    if len(npsd) < NON_PSD_MIN:
        probs.append(f"{len(npsd)} non-PSD matrices tried (>= {NON_PSD_MIN})")
    if not any(r.get("expected") == CORR_INVALID_CODE for r in bad):
        probs.append("no malformed matrix tried")
    for r in bad:
        if r.get("code") != r.get("expected"):
            probs.append(f"{r.get('name')}: refused with {r.get('code')!r} (expected {r.get('expected')})")
    if probs:
        return _fail(probs)
    return True, (f"{len(cases)} designs at N {CORR_N}: Spearman worst |d| {worst:.4f} <= {CORR_TOL}, marginals identical; "
                  f"{len(npsd)} non-PSD refused with {CORR_NOT_PSD_CODE}")


def a1(eng):
    p, why = need(eng, "autostop")
    if not p:
        return False, why
    probs = []
    runs = [r for r in p.get("runs") or [] if isinstance(r, dict)]
    bands = {_num(r.get("band")) for r in runs}
    for b in AUTOSTOP_BANDS:
        if b not in bands:
            probs.append(f"no run with band {b}")
    if not any(int(_num(r.get("workers"))) == 1 for r in runs) or not any(int(_num(r.get("workers"))) > 1 for r in runs):
        probs.append("runs with 1 worker and with a pool both needed")
    for r in runs:
        nm = f"seed {r.get('seed')} band {r.get('band')} workers {r.get('workers')}"
        if _num(r.get("window")) != AUTOSTOP_WINDOW or _num(r.get("min_runs")) != AUTOSTOP_MIN_RUNS:
            probs.append(f"{nm}: window {r.get('window')}, min {r.get('min_runs')} (PLAN 8.9: {AUTOSTOP_WINDOW}, {AUTOSTOP_MIN_RUNS})")
        conv = r.get("convergence") or {}
        cap = int(_num(r.get("cap")))
        want = first_stop(conv, _num(r.get("band")), AUTOSTOP_WINDOW, AUTOSTOP_MIN_RUNS)
        got = r.get("stop_k")
        if got is None:
            if want is not None:
                probs.append(f"{nm}: did not stop; the rule holds at k {want}")
            elif int(_num(r.get("runs_ok"))) + int(_num(r.get("runs_failed"))) != cap:
                probs.append(f"{nm}: no stop but {r.get('runs_ok')} + {r.get('runs_failed')} runs (cap {cap})")
        else:
            if want != int(_num(got)):
                probs.append(f"{nm}: stopped at k {got}, the rule first holds at k {want}")
            if int(_num(got)) < AUTOSTOP_MIN_RUNS or int(_num(r.get("stop_index"))) > cap:
                probs.append(f"{nm}: stop k {got} / index {r.get('stop_index')} outside [{AUTOSTOP_MIN_RUNS}, cap {cap}]")
            if (conv.get("stop") or {}).get("k") != int(_num(got)):
                probs.append(f"{nm}: the convergence block has no stop mark at k {got}")
        if not r.get("digest") or r.get("digest") != r.get("repeat_digest") or r.get("stop_k") != r.get("repeat_stop_k"):
            probs.append(f"{nm}: repeat differs (digest {str(r.get('repeat_digest'))[:10]} vs {str(r.get('digest'))[:10]}, stop "
                         f"{r.get('repeat_stop_k')} vs {r.get('stop_k')})")
    stops = [r for r in runs if r.get("stop_k") is not None]
    nev = p.get("never") or {}
    if not stops:
        probs.append("no run stopped")
    if not (nev.get("stop_k") is None and int(_num(nev.get("runs_done"))) == int(_num(nev.get("cap"))) > 0):
        probs.append(f"a band that cannot be met: stop {nev.get('stop_k')}, {nev.get('runs_done')} of {nev.get('cap')} runs")
    by_seed: dict = {}
    for r in runs:
        by_seed.setdefault((r.get("seed"), r.get("band")), set()).add(r.get("digest"))
    if any(len(d) != 1 for d in by_seed.values()):
        probs.append("the same seed and band gave different results with 1 worker and with a pool")
    if probs:
        return _fail(probs)
    return True, (f"{len(runs)} runs stop where the rule says (k {sorted({r['stop_k'] for r in stops})}); repeat and pool sizes bit "
                  f"for bit; an unmeetable band runs to N")


def m6(eng):
    p, why = need(eng, "mc06")
    if not p:
        return False, why
    probs = []
    if int(_num(p.get("N"))) < MC06_N:
        probs.append(f"N {p.get('N')} (>= {MC06_N})")
    rows = p.get("motor_rows") or []
    srcs = {r.get("from") for r in rows}
    if "test_data" not in srcs or "grain_temperature" not in srcs:
        probs.append(f"motor rows come from {sorted(map(str, srcs))} (need test_data (TST-07) and grain_temperature (SOL-11))")
    if p.get("only_motor_on") is not True:
        probs.append("the propagation run had other sources on")
    outs = p.get("outputs") or {}
    worst = 0.0
    for o in MC06_OUTPUTS:
        r = outs.get(o) or {}
        a, b = _num(r.get("sigma_mc")), _num(r.get("sigma_lin"))
        rel = abs(a - b) / b if b > 0 else math.nan
        if not (math.isfinite(rel) and rel <= MC06_TOL):
            probs.append(f"{o}: MC sd {r.get('sigma_mc')} vs linearised {r.get('sigma_lin')} ({rel:.1%} > {MC06_TOL:.0%})")
        else:
            worst = max(worst, rel)
    for name in ("split_motor_only", "split_all"):
        s = p.get(name) or {}
        for o in MC06_OUTPUTS:
            sh = (s.get(o) or {}).get("shares") or {}
            if set(sh) != set(SPLIT_SOURCES):
                probs.append(f"{name} {o}: sources {sorted(sh)} (need {SPLIT_SOURCES})")
                continue
            tot = sum(_num(v) for v in sh.values())
            if not (math.isfinite(tot) and abs(tot - 1.0) <= SPLIT_TOL):
                probs.append(f"{name} {o}: shares sum to {tot!r} (1 within {SPLIT_TOL})")
            if not str((s.get(o) or {}).get("text", "")).strip():
                probs.append(f"{name} {o}: no 'of which' text")
    if probs:
        return _fail(probs)
    return True, (f"N {p['N']}: MC sd vs linearised worst {worst:.1%} (<= {MC06_TOL:.0%}); shares sum to 1 within {SPLIT_TOL}; "
                  f"motor rows from TST-07 and SOL-11")


def _check_record(rec: dict, probs: list[str], where: str) -> None:
    miss = [k for k in CAL_RECORD_FIELDS if rec.get(k) is None]
    if miss:
        probs.append(f"{where}: stored record lacks {', '.join(miss)}")
    elif _num(rec.get("level")) != TST08_LEVEL:
        probs.append(f"{where}: level {rec.get('level')} (must be {TST08_LEVEL})")
    elif not (_num(rec["ci_low"]) <= _num(rec["value"]) <= _num(rec["ci_high"]) and _num(rec["std_error"]) > 0):
        probs.append(f"{where}: interval [{rec['ci_low']}, {rec['ci_high']}] does not hold the value or no standard error")


def f1(eng):
    p, why = need(eng, "tst08")
    if not p:
        return False, why
    probs = []
    if int(_num(p.get("realisations"))) < TST08_REALISATIONS:
        probs.append(f"{p.get('realisations')} realisations (>= {TST08_REALISATIONS})")
    if _num(p.get("level")) != TST08_LEVEL:
        probs.append(f"level {p.get('level')}")
    if not (_num(p.get("coverage")) >= TST08_COVERAGE_MIN):
        probs.append(f"coverage {p.get('coverage')} (>= {TST08_COVERAGE_MIN})")
    if not _le(p.get("noise_free_rel"), TST08_NOISEFREE_TOL):
        probs.append(f"noise-free recovery {p.get('noise_free_rel')} (<= {TST08_NOISEFREE_TOL})")
    if not _le(p.get("median_half_width_rel"), TST08_HALF_MAX_REL):
        probs.append(f"median half-width {p.get('median_half_width_rel')} (<= {TST08_HALF_MAX_REL})")
    if not str(p.get("generator", "")).strip():
        probs.append("synthetic generator not described")
    _check_record(p.get("record") or {}, probs, "record")
    if probs:
        return _fail(probs)
    return True, (f"{p['realisations']} sets: coverage {p['coverage']:.2f}, noise-free {p['noise_free_rel']:.1e}, "
                  f"median half-width {p['median_half_width_rel']:.1%}")


def z1(eng):
    p, why = need(eng, "sol12_zero")
    if not p:
        return False, why
    probs = []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("base_commit", ""))):
        probs.append(f"base commit {p.get('base_commit')!r}")
    ms = [m for m in p.get("motors") or [] if isinstance(m, dict)]
    if len(ms) < ZERO_MOTORS_MIN:
        probs.append(f"{len(ms)} motors (>= {ZERO_MOTORS_MIN})")
    for m in ms:
        for k in ("absent", "zero"):
            if not m.get("base") or m.get(k) != m.get("base"):
                probs.append(f"{m.get('name')}: {k} {str(m.get(k))[:10]} vs before {str(m.get('base'))[:10]}")
    if probs:
        return _fail(probs)
    return True, f"{len(ms)} motors: erosion absent and zero identical to {p['base_commit'][:10]} bit for bit"


def z2(eng):
    p, why = need(eng, "sol12_constant")
    if not p:
        return False, why
    probs = []
    ms = [m for m in p.get("motors") or [] if isinstance(m, dict)]
    if len(ms) < 2 or {bool(m.get("transients")) for m in ms} != {True, False}:
        probs.append(f"{len(ms)} motors, transients {sorted({bool(m.get('transients')) for m in ms})} (>= 2, on and off)")
    worst = 0.0
    for m in ms:
        if not (int(_num(m.get("steps"))) > 10 and _le(m.get("area_max_rel"), AREA_TOL)):
            probs.append(f"{m.get('name')}: area {m.get('area_max_rel')} over {m.get('steps')} steps (<= {AREA_TOL})")
        else:
            worst = max(worst, _num(m["area_max_rel"]))
        if not _le(m.get("kn_max_rel"), KN_TOL):
            probs.append(f"{m.get('name')}: Kn vs Ab/At {m.get('kn_max_rel')} (<= {KN_TOL})")
        if not (_num(m.get("pc_max_eroded_Pa")) < _num(m.get("pc_max_uneroded_Pa"))):
            probs.append(f"{m.get('name')}: Pc,max {m.get('pc_max_eroded_Pa')} eroded vs {m.get('pc_max_uneroded_Pa')}")
    if probs:
        return _fail(probs)
    return True, f"{len(ms)} motors: area vs analytic worst {worst:.1e} (<= {AREA_TOL}); Kn and Pc follow"


def o1(om):
    p, why = need(om, "", OM_SOURCE, "openmotor.json")
    if not p:
        return False, why
    probs = []
    if not str(p.get("openmotor_commit", "")).strip():
        probs.append("openMotor commit not recorded")
    if p.get("bundled") is not False:
        probs.append("openMotor must stay a dev-only tool (bundled must be false)")
    ms = [m for m in p.get("motors") or [] if isinstance(m, dict)]
    if len(ms) < OM_MOTORS_MIN:
        probs.append(f"{len(ms)} motors (>= {OM_MOTORS_MIN})")
    for m in ms:
        if not (_num(m.get("erosion_coeff_m_s_Pa")) > 0 and _num((m.get("ours") or {}).get("throat_growth_m")) > 0):
            probs.append(f"{m.get('name')}: no erosion on our side ({m.get('erosion_coeff_m_s_Pa')})")
        if m.get("openmotor_errors"):
            probs.append(f"{m.get('name')}: openMotor errors {m['openmotor_errors'][:2]}")
        rel = m.get("rel") or {}
        for k, tol in (("pc_max_Pa", OM_PC_TOL), ("it_Ns", OM_IT_TOL), ("burn_time_s", OM_TB_TOL)):
            if not _le(rel.get(k), tol):
                probs.append(f"{m.get('name')}: {k} {rel.get(k)} (<= {tol})")
    if probs:
        return _fail(probs)
    return True, f"{len(ms)} motors with erosion: Pc,max, It, burn time within {OM_PC_TOL:.0%}/{OM_IT_TOL:.0%}/{OM_TB_TOL:.0%}"


def d1(eng):
    p, why = need(eng, "old_projects")
    if not p:
        return False, why
    probs = []
    ps = [x for x in p.get("projects") or [] if isinstance(x, dict)]
    engines = {x.get("engine") for x in ps}
    if not {"3dof", "6dof"} <= engines:
        probs.append(f"engines {sorted(map(str, engines))} (3dof and 6dof)")
    for x in ps:
        if not x.get("base_digest") or x.get("base_digest") != x.get("now_digest"):
            probs.append(f"{x.get('name')} ({x.get('engine')}): runs {str(x.get('now_digest'))[:10]} vs before {str(x.get('base_digest'))[:10]}")
        if not x.get("base_stats") or x.get("base_stats") != x.get("now_stats"):
            probs.append(f"{x.get('name')} ({x.get('engine')}): statistics differ")
    d = p.get("defaults") or {}
    if d != {"sampling": "random", "correlation": None, "auto_stop": None}:
        probs.append(f"defaults {d}")
    if probs:
        return _fail(probs)
    return True, f"{len(ps)} T16 projects ({', '.join(sorted(engines))}) reproduce the code before T21 bit for bit"


def m1(eng):
    p, why = need(eng, "module")
    if not p:
        return False, why
    keys = ("sensitivity_in_result", "split_in_result", "autostop_in_result", "lhs_selectable", "random_default",
            "correlation_error_via_api", "ric_erosion_imported", "erosion_fit_in_result", "erosion_apply_one_undo",
            "erosion_undo_restores", "erosion_stale_on_change", "motor_rows_from_test_data")
    bad = [k for k in keys if p.get(k) is not True]
    if bad:
        return False, f"not shown: {', '.join(bad)}"
    return True, "sensitivity, split, auto-stop in the result; LHS selectable (random default); named matrix error via the API; " \
                 ".ric erosion imported; TST-08 fit applied as one undo step, undo restores, stale on change"


# ----------------------------------------------------------------------------- page run

def p1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    cov = u.get("ids") or {}
    for i in T21_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    feat = u.get("features") or {}
    for f in UI_FEATURES:
        if feat.get(f) is not True:
            probs.append(f"feature {f}: {feat.get(f)}")
    if u.get("console_errors") != 0:
        probs.append(f"{u.get('console_errors')} console errors")
    if u.get("external_requests") != 0:
        probs.append(f"{u.get('external_requests')} external requests")
    if probs:
        return _fail(probs)
    return True, f"{len(T21_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p2(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw = u.get("page_switch") or {}
    probs, worst = [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        first, rest = _num(r.get("first_ms")), [_num(x) for x in r.get("later_ms") or []]
        if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
            probs.append(f"{key}: first visit {r.get('first_ms')} ms (< {PAGE_SWITCH_MS:g})")
        if len(rest) < LATER_VISITS_MIN:
            probs.append(f"{key}: {len(rest)} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
            probs.append(f"{key}: later worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, first, *rest)
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})"


def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    c = u.get("contrast") or {}
    for th in THEMES:
        t = c.get(th) or {}
        n = int(_num(t.get("samples")) if math.isfinite(_num(t.get("samples"))) else 0)
        if n < CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {n} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not (_num(t.get("worst_text")) >= TEXT_CONTRAST):
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not (_num(t.get("worst_line")) >= LINE_CONTRAST):
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        missing = set(NEW_TABS) - set(t.get("tabs") or [])
        if missing:
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    if probs:
        return _fail(probs)
    return True, f"{len(THEMES)} themes on every new tab: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    k = u.get("keyboard") or {}
    probs = []
    for key, r in (k.get("tabs") or {}).items():
        if not (int(_num(r.get("reached"))) == int(_num(r.get("focusable"))) and int(_num(r.get("focusable"))) > 0):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    missing = set(NEW_TABS) - set((k.get("tabs") or {}).keys())
    if missing:
        probs.append(f"not walked: {sorted(missing)}")
    if k.get("tornado_bar_keyboard") is not True:
        probs.append("a tornado bar does not open its scatter from the keyboard")
    if probs:
        return _fail(probs)
    return True, f"{len(k.get('tabs') or {})} tabs: every control reached by Tab; tornado bars open their scatter from the keyboard"


# ----------------------------------------------------------------------------- repository checks

def x1(root: Path = ROOT):
    probs = []
    for cid in CASES:
        d = root / "validation" / "cases" / cid
        if not (d / "case.yaml").is_file() or not (d / "source.md").is_file():
            probs.append(f"{cid}: case.yaml or source.md missing")
            continue
        case = _case(root, cid)
        if case is None:
            probs.append(f"{cid}: case.yaml is not JSON (JSON is YAML 1.2)")
            continue
        src = (d / "source.md").read_text(encoding="utf-8")
        if not case.get("tolerance"):
            probs.append(f"{cid}: no tolerance in case.yaml")
        for k in ("Citation:", "Table or figure:", "How the numbers were read:"):
            if k not in src:
                probs.append(f"{cid}: source.md has no '{k}' line")
        if case.get("reference_status") == "digitised" and ("Digitisation method:" not in src or "Read error:" not in src):
            probs.append(f"{cid}: digitised figure without its method and read error")
        for f in d.iterdir():
            if f.name not in ("case.yaml", "source.md"):
                probs.append(f"{cid}: file {f.name} (only our own case.yaml and source.md belong here)")
    for base in ("engine/tests/data/ric", "tools/t21", "data/testdata", "examples"):
        b = root / base
        for f in (b.rglob("*") if b.is_dir() else []):
            if f.is_file() and f.suffix.lower() in THIRD_PARTY_SUFFIXES:
                probs.append(f"{base}: third-party file type {f.name}")
    spec = root / "app" / "sidecar" / "rocketstudio-sidecar.spec"
    if spec.is_file() and ("V-MC" in spec.read_text(encoding="utf-8") or "V-SOL" in spec.read_text(encoding="utf-8")):
        probs.append("the sidecar spec ships a validation case file (only the app's own data ships)")
    if probs:
        return _fail(probs)
    return True, f"{len(CASES)} cases: citation, table/figure, reading method; our transcription only"


def k1(root: Path = ROOT):
    import ast
    files = sorted((root / "engine" / "rocketstudio" / "mc").glob("*.py"))
    files += [root / "engine" / "rocketstudio" / "testdata" / "erosion.py", root / "engine" / "rocketstudio" / "api" / "t21.py"]
    files += sorted((root / "tools" / "t21").glob("*.py"))
    probs, n = [], 0
    for f in files:
        if not f.is_file():
            probs.append(f"{f.relative_to(root).as_posix()} missing")
            continue
        if f.name == "crosscheck.py":
            continue                      # T16's dev-only RocketPy cross-check (checked by verify_T16)
        n += 1
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for nm in names:
                if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES):
                    probs.append(f"{f.relative_to(root).as_posix()} imports {nm}")
    if probs:
        return _fail(probs)
    return True, f"{n} files (mc package, testdata/erosion.py, api/t21.py, tools/t21): no network module imported"


def q2(root: Path = ROOT):
    probs = []
    t6 = (root / "tools" / "run_T6.ps1").read_text(encoding="utf-8")
    m = re.search(r"function Stage-T2Measure \{(.*?)\n\}\n", t6, re.S)
    body = m.group(1) if m else ""
    if not re.search(r"Get-NetAdapter -Physical[^\n]*Status -in @\('Up', 'Disconnected'\)", body):
        probs.append("run_T6.ps1 t2measure no longer switches off every enabled physical adapter (Up or Disconnected)")
    if not re.search(r"if \(\$left -gt 0\)\s*\{.{0,400}?Fail", body, re.S):
        probs.append("run_T6.ps1 t2measure does not stop when a default route is left")
    p21 = root / "tools" / "run_T21.ps1"
    t21 = p21.read_text(encoding="utf-8") if p21.is_file() else ""
    if not t21:
        probs.append("tools/run_T21.ps1 missing")
    km = re.search(r"\$KnownFailures\s*=\s*@\{([^}]*)\}", t21)
    pairs = dict(re.findall(r"'(verify_T\d+)'\s*=\s*@\(([^)]*)\)", km.group(1))) if km else {}
    got = {k: sorted(re.findall(r"'(\w+)'", v)) for k, v in pairs.items()}
    if got != KNOWN_FAILURES:
        probs.append(f"run_T21.ps1 known failures {got} (must be exactly {KNOWN_FAILURES})")
    if "known_failures.json" not in t21:
        probs.append("run_T21.ps1 does not write logs/known_failures.json")
    env = re.search(r"function Stage-Env \{(.*?)\n\}\n", t21, re.S)
    if not env or not re.search(r"run_T2\.ps1'\s*@\('-Stage',\s*'venv'\)", env.group(1)):
        probs.append("run_T21.ps1's env stage does not refresh the build venv (run_T2 -Stage venv)")
    if "$env:ROCKETSTUDIO_TC_BUNDLE = 'required'" not in t21 or "'tcbundle'  = { Stage-TcBundle }" not in t21:
        probs.append("run_T21.ps1 can build an installer without T18's ThrustCurve.org snapshot (tcbundle stage, ROCKETSTUDIO_TC_BUNDLE)")
    for v in ("'verify_T20'", "'verify_T21'", "'verify_all'"):
        if v not in t21:
            probs.append(f"run_T21.ps1's verify stage does not run {v}")
    plan = (root / "PLAN.md").read_text(encoding="utf-8")
    for row in ("Throat erosion fit (TST-08)", "Auto-stop (MC-09)"):
        line = next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), "")
        if "frozen at T21" not in line or "proposed" in line:
            probs.append(f"PLAN row '{row}' is not frozen at T21")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T21"
    if app and out.is_dir():
        for f in out.rglob("*"):
            if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl"):          # raw .log files aside (Tauri's names the installer), as verify_T0 C4
                try:
                    if app in f.read_text(encoding="utf-8", errors="replace"):
                        probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
                except OSError:
                    pass
    if probs:
        return _fail(probs)
    return True, ("run_T21 accepts only FR-T15-01, FR-T17-01, FR-T19-02 and FR-T20-01 and ships the ThrustCurve.org snapshot; build venv "
                  "refreshed; t2measure fix kept; APP_NAME not in results/T21 (raw .log files aside); PLAN 8.4 TST-08 and 8.9 MC-09 frozen at T21")


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t21_*.py"))
    if len(tests) < 3:
        return False, f"only {len(tests)} T21 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools" / "t21" / "test_verify_T21.py")], "t21")
    ok = code == 0 and "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail
    return ok, tail


def t1(eng, om, ui):
    probs = []
    for name, doc, src in (("engine.json", eng, SOURCE), ("openmotor.json", om, OM_SOURCE), ("ui.json", ui, UI_SOURCE)):
        if not doc:
            probs.append(f"{name} not measured")
        elif not counts(doc, src):
            probs.append(f"{name} from {doc.get('source')!r} (only {src!r} counts)")
    if probs:
        return _fail(probs)
    return True, f"engine.json from {eng['source']}, openmotor.json from {om['source']}, ui.json from the installed app ({ui['source']})"


def h2(m):
    from run_T21 import code_hash
    if not m:
        return False, f"results/T21/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, om, ui, m):
    return [
        ("E1 Sobol indices on the Ishigami function (V-MC-01)", lambda: e1(eng)),
        ("S1 sensitivity of the project's Monte Carlo (MC-04)", lambda: s1(eng)),
        ("L1 Latin hypercube: one sample per stratum (MC-07)", lambda: l1(eng)),
        ("C1 correlated inputs, Iman-Conover; non-PSD refused (MC-07)", lambda: c1(eng)),
        ("A1 auto-stop where the rule says, bit for bit (MC-09)", lambda: a1(eng)),
        ("M6 motor uncertainty vs linearised; source split adds up (MC-06)", lambda: m6(eng)),
        ("F1 throat erosion fit on synthetic static fires (TST-08)", lambda: f1(eng)),
        ("Z1 zero erosion = the solver before T21, bit for bit (SOL-12)", lambda: z1(eng)),
        ("Z2 constant erosion rate = analytic area; Kn and Pc follow (SOL-12)", lambda: z2(eng)),
        ("O1 openMotor cross-check with erosion (dev-only)", lambda: o1(om)),
        ("D1 old Monte Carlo projects reproduce T16 bit for bit", lambda: d1(eng)),
        ("M1 module and API", lambda: m1(eng)),
        ("P1 page run: T21 IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms on every new tab", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard reachable", lambda: p4(ui)),
        ("X1 validation cases V-MC-01, V-SOL-12", x1),
        ("K1 no network module in the T21 code", k1),
        ("Q2 carry-overs: known failures, build venv, t2measure, APP_NAME, frozen rows", q2),
        ("U1 T21 unit tests", u1),
        ("T1 only laptop measurements count", lambda: t1(eng, om, ui)),
        ("H2 results current", lambda: h2(m)),
    ]


def main() -> int:
    eng, om, ui, m = load("engine.json"), load("openmotor.json"), load("ui.json"), load("metrics.json")
    ok_all = True
    for label, fn in checks(eng, om, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T21: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
