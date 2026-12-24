"""verify_T20: hybrid pages and the Test Data module (PLAN 11.0 rule 4; T20 "Checks first"; PLAN 8.11, 8.13).

Run with the engine venv's Python (tools/verify_T20.ps1). Reads what tools/run_T20.py (results/T20/engine.json) and the page run
tools/t20/e2e_T20.cjs (results/T20/ui.json) measured on the laptop and runs the data checks and the unit tests itself. Numbers
count only from source "laptop" (engine.json) and "webview2" (ui.json, the installed app), or the same measurements from a named run on
GitHub's Windows machines under their own labels (owner's decision 2026-12-24, ADR-020 decision 20; tools/measured_on.py). Linux and
other dry runs carry other source names and never count.

Every threshold below was written in the commit "T20: checks", before any run (ADR-020). Never loosened (PLAN 11.0 rule 4).

Checks
  C1  calibration on synthetic test data from a known model (TST-04, TST-07): for each built-in design model (solid BATES grain:
      burn-rate a and n, c* and Cf efficiencies; hybrid single circular port: regression a and n, c* and Cf efficiencies), data
      generated from known parameters: noise-free data recovers every parameter within CAL_NOISEFREE_TOL; with Gaussian noise
      (seeded, >= CAL_REALISATIONS realisations per model), every parameter lies inside its stated CAL_LEVEL (95 %) confidence
      interval in >= CAL_COVERAGE_MIN of the realisations (the binomial chance of a correct 95 % interval scoring below 90 of 100
      is about 1.5 %); the stated intervals are informative (median half-width <= CI_HALF_MAX_REL of the value); every result is
      stored as value, standard error, interval, level, unit, method, points and degrees of freedom (ready for MC-06)
  D1  cold-flow / water-flow discharge coefficient (TST-06): Cd fitted from (dp, mdot) points with its standard error and 95 %
      interval: noise-free recovery <= CAL_NOISEFREE_TOL; coverage >= CAL_COVERAGE_MIN over >= CAL_REALISATIONS noisy sets
  R1  reduction of one published static-fire dataset (TST-03; V-TST-01): the case is "accepted" (FR-T20-01 decided) and our
      reduction of its primary firing meets the case's tolerances, written before any run: total impulse <= 2 %, average thrust
      <= 3 %, burn time <= max(3 %, one sample interval), Isp from the published propellant mass <= 2 %, class letter equal
  R2  reduction on planted records (TST-03): records generated with known c*, Cf, Cd, O/F, Isp, total impulse and class are
      reduced to each within RED_PLANTED_TOL, burn time within one sample, class letter equal; every reduced value carries its
      residuals (raw minus filtered, and the two-way mass and impulse balances where a record allows them)
  R3  thrust-curve trim and reduction (TST-09; PLAN 8.4 row frozen in "T20: checks (TST-09)"): on TRIM_CURVES_MIN measured curves
      the repository may use (RQ19: the ThrustCurve.org snapshot T18 ships with the maintainer's written permission, MOT-07):
      the TRIM_CURVES_MIN RASP files of data source "cert" in build/thrustcurve_bundle with the most thrust points (ties: lower
      simfile id; first motor of a file), each with more than TRIM_MAX_POINTS points so the reduction is exercised. verify
      re-selects the files and re-computes the trim itself from the raw file. Trim rule (stated): negative thrust set to 0; the
      RASP origin (0, 0) prepended when the first time is > 0; start and end = the first rise and the last fall through
      TRIM_FRACTION of the peak, interpolated linearly; trimmed curve = (0, F_thr), the samples strictly inside, (end - start,
      F_thr), (end - start + one median sample interval, 0). Engine start and end equal verify's within TRIM_RULE_TOL_S. Reduced
      curve (default TRIM_MAX_POINTS points): total impulse within TRIM_IMPULSE_TOL and peak thrust within TRIM_PEAK_TOL of the
      trimmed curve; .eng (<= TRIM_MAX_POINTS points, last thrust 0, re-read impulse within TRIM_IMPULSE_TOL) and .rse (a cg on
      every data point, auto-calc-cg 0, mass not increasing, re-read impulse within TRIM_IMPULSE_TOL) with the CG curve
  B1  burn detection, tare and filtering on planted cases (TST-02): >= PLANTED_CASES_MIN cases (noise, spikes, offset, slow drift,
      a slow ignition, a long tail-off, a dead channel): burn start and end within BURN_SAMPLES_TOL samples of the planted
      instants; tare within TARE_TOL_FRAC_PEAK of the peak; the zero-phase filter leaves RMS(filtered - truth) <=
      FILTER_RMS_MAX x the noise sigma, the impulse within FILTER_IMPULSE_TOL and the peak instant within
      FILTER_PEAK_SHIFT_SAMPLES samples; a manual start and end (the dragged handles) are used exactly
  Q1  import fuzzing (QA-02, TST-01): >= FUZZ_MIN malformed CSVs (seeded mutations of valid records): only the importer's own
      error type, no crash, none over FUZZ_TIME_MAX_S; >= NAMED_MALFORMED_MIN named malformed files each refused with its own
      error code; >= VARIANTS_MIN well-formed variants (comma, semicolon with decimal commas, tab, BOM, comment lines, units in
      the header, a unit choice per column) import to the same SI values within 1e-12
  F1  hybrid motor exports (HYB-06, as T8 F1): .eng round trip identical after export -> import -> export with 2..32 points,
      the last thrust zero, masses, diameter and length; curve impulse within ENG_IMPULSE_TOL of the solver's; .rse well-formed
      with the same impulse and mass decreasing; .csv every channel in SI (>= 100 rows) and re-read within 1e-9; .dxf section
      re-read within DXF_TOL_M; every text names the motor hybrid and none says "solid"
  E1  measured curve as .eng and .rse (TST-05): the reduced measured curve round trips as F1's .eng, impulse within
      ENG_IMPULSE_TOL of the reduced total impulse, .rse well-formed
  M1  module and pipeline (TST-01..07): the test_data module solves through the pipeline and the CLI; its result holds the
      reduction, the residuals and the calibration with uncertainties (MC-06 ready); "Apply to design" writes the calibrated
      values into the motor's inputs as ONE undo step (undo restores them); a changed record or mapping makes the result stale
  S1  SH-09 hybrid examples: >= HYBRID_EXAMPLES_MIN (an N2O blowdown / HTPB motor and a regulated GOX motor), each from our own
      data with its sources cited (nothing copied), opens and solves on the laptop with no error and nothing stale
  P1  page run (UX-HY1..HY4, UX-TD1..TD3, HYB-06, TST-01..07, SH-09): every T20 ID has >= 1 assertion and none failed; each
      named page feature of the T20 prompt was asserted (UI_FEATURES); 0 console errors; 0 external requests
  P2  UX-PF1 page switch < PAGE_SWITCH_MS on every new page and tab: first visit and >= LATER_VISITS_MIN later visits
  P3  contrast as T18: on every new page and tab in all four themes, text >= TEXT_CONTRAST:1 and input, button and table outlines
      >= LINE_CONTRAST:1 against the background behind them (>= CONTRAST_SAMPLES_MIN samples per theme)
  P4  keyboard: every control on the new pages is reachable by Tab (reached = focusable) and the burn handles move with the arrow
      keys
  X1  validation case V-TST-01: case.yaml + source.md; full citation, the table or figure, how the numbers were read; only our own
      transcription (no third-party data file in the repository or the installer)
  K1  no new network calls: the test-data package, the T20 API routes and tools/t20 import no network module
  Q2  carry-overs: run_T20's verify stage accepts exactly the known failures run_T19 accepts (FR-T15-01: verify_T15 B1; FR-T17-01:
      verify_T17 S2; FR-T19-02: verify_T19 A1 and B1); its installer builds ship T18's ThrustCurve.org snapshot (MOT-07); and FR-T20-01 (verify_T20 R1; decision C, ADR-020); run_T20's env stage refreshes the build venv; run_T6's t2measure fix kept; APP_NAME not in results/T20
  U1  T20 unit tests (engine/tests/unit/test_testdata_*.py, test_t20_*.py, tools/t20/test_verify_T20.py): 0 failed, 0 skipped
  T1  only laptop measurements count (engine.json from "laptop", ui.json from "webview2"), or the same from GitHub's Windows machines
      (tools/measured_on.py)
  H2  results current: results/T20/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T20: PASS" only if all pass.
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
OUT = ROOT / "results" / "T20"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (written in "T20: checks", before any run; ADR-020; never loosened, PLAN 11.0 rule 4)
CAL_LEVEL = 0.95                  # confidence level of every stated interval (TST-07)
CAL_REALISATIONS = 100            # noisy synthetic data sets per model
CAL_COVERAGE_MIN = 0.90           # each parameter inside its 95 % interval in >= 90 of 100 (binomial: ~1.5 % chance to miss)
CAL_NOISEFREE_TOL = 1e-4          # noise-free data: every parameter recovered within 1e-4 relative
CI_HALF_MAX_REL = 0.25            # an interval must say something: median half-width <= 25 % of the value
CAL_MODELS = {"solid_bates": ("a", "n", "eta_cstar", "eta_cf"), "hybrid_single_port": ("a", "n", "eta_cstar", "eta_cf")}
CAL_RECORD_FIELDS = ("id", "value", "std_error", "ci_low", "ci_high", "level", "unit", "method", "points", "dof")
COLDFLOW_MODEL = "cd_orifice"
RED_PLANTED_TOL = 1e-3            # planted records: c*, Cf, Cd, O/F, Isp, It, average thrust <= 0.1 %
RED_QUANTITIES = ("total_impulse_Ns", "average_thrust_N", "isp_s", "cstar_m_s", "cf", "cd", "of")
BURN_SAMPLES_TOL = 2              # burn start and end within 2 samples of the planted instants
TARE_TOL_FRAC_PEAK = 0.002        # tare within 0.2 % of the peak
FILTER_RMS_MAX = 0.5              # RMS(filtered - truth) <= 0.5 x noise sigma
FILTER_IMPULSE_TOL = 0.001        # the filter changes the impulse by <= 0.1 %
FILTER_PEAK_SHIFT_SAMPLES = 2     # and moves the peak by <= 2 samples (zero phase)
PLANTED_CASES_MIN = 6
FUZZ_MIN = 2000                   # as T8 Q1
FUZZ_TIME_MAX_S = 1.0
NAMED_MALFORMED_MIN = 12
VARIANTS_MIN = 6
# TST-09 (written in "T20: checks (TST-09)" before any trim/reduction code existed; PLAN 8.4 row; ADR-020; never loosened)
TRIM_IMPULSE_TOL = 0.005          # reduced vs trimmed curve: total impulse <= 0.5 % (PLAN 8.4, TST-09)
TRIM_PEAK_TOL = 0.01              # reduced vs trimmed curve: peak thrust <= 1 % (PLAN 8.4, TST-09)
TRIM_CURVES_MIN = 3               # measured curves (PLAN 8.4, TST-09)
TRIM_MAX_POINTS = 32              # default point budget (PLAN 8.4); every chosen curve has more raw points than this
TRIM_FRACTION = 0.05              # the stated trim rule: crossings at 5 % of the peak (as TST-02's burn detection default)
TRIM_RULE_TOL_S = 1e-9            # engine trim start/end vs verify's own computation from the raw file
TRIM_SNAPSHOT = "build/thrustcurve_bundle"   # MOT-07 snapshot (RQ19 permission); data_source "cert" RASP files
ENG_IMPULSE_TOL = 0.005           # as T8 F1 (SOL-10)
DXF_TOL_M = 1e-6                  # as T8 F1
HYBRID_EXAMPLES_MIN = 2           # SH-09: N2O blowdown / HTPB and regulated GOX
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 200
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_PAGES = {"hybrid": ("Define", "Review", "Tank", "Drawings"), "test-data": ("Import", "Results", "Calibration")}
T20_IDS = ("HYB-06", "UX-HY1", "UX-HY2", "UX-HY3", "UX-HY4", "TST-01", "TST-02", "TST-03", "TST-04", "TST-05", "TST-06", "TST-07",
           "TST-09", "UX-TD1", "UX-TD2", "UX-TD3", "SH-09")
UI_FEATURES = ("units", "stale_badge", "credibility_popover", "show_calculation", "dyer_spi_hem", "law_curve_flux_span", "of_shift",
               "peak_pc_instant", "events", "hazard_flags_label", "apply_proposal_one_undo", "tank_level_slider", "drawings_export",
               "import_preview_20_rows", "column_mapping_units", "tare_time_zero", "burn_handles_drag", "reduced_kpis_residuals",
               "coldflow_cd", "calibration_overlay", "parameters_with_ci", "apply_to_design_one_undo", "export_eng_rse",
               "trim_reduce_curve")
HAZARD_LABEL = "guidance — not a safety analysis"
CASES = ("V-TST-01",)
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
SOURCE = "laptop"
UI_SOURCE = "webview2"
RUN_HINT = "laptop: tools\\run_T20.ps1 -Stage all"
# what run_T19.ps1 accepts (T20 prompt carry-over; FR-T17-01, verify_T17 S2, added with the rebase of 2026-12-23) plus FR-T20-01 (decision C, 2026-12-04,
# owner delegated: R1 fails as written until a same-firing static-fire source exists; ADR-020, PLAN 15)
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"], "verify_T19": ["A1", "B1"], "verify_T20": ["R1"]}
THIRD_PARTY_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".xlsx", ".xls", ".mat", ".h5", ".nc", ".eng", ".rse")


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


def _rel(a, b) -> float:
    a, b = _num(a), _num(b)
    if not (math.isfinite(a) and math.isfinite(b)) or b == 0:
        return math.nan
    return abs(a - b) / abs(b)


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str):
    if not eng:
        return None, f"results/T20/engine.json not measured yet ({RUN_HINT})"
    if not counts(eng, SOURCE):
        return None, f"engine.json measured in {eng.get('source')!r}, only {SOURCE!r} counts"
    p = eng.get(part)
    if not p:
        return None, f"engine.json has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T20/ui.json not measured yet ({RUN_HINT})"
    if not counts(ui, UI_SOURCE):
        return None, f"ui.json from {ui.get('source')!r}, only {UI_SOURCE!r} (the installed app) counts"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


# ----------------------------------------------------------------------------- engine checks

def _check_record(rec: dict, probs: list[str], where: str) -> None:
    miss = [k for k in CAL_RECORD_FIELDS if rec.get(k) is None]
    if miss:
        probs.append(f"{where}: stored record lacks {', '.join(miss)}")
    elif _num(rec.get("level")) != CAL_LEVEL:
        probs.append(f"{where}: level {rec.get('level')} (must be {CAL_LEVEL})")
    elif not (_num(rec["ci_low"]) <= _num(rec["value"]) <= _num(rec["ci_high"]) and _num(rec["std_error"]) > 0):
        probs.append(f"{where}: interval [{rec['ci_low']}, {rec['ci_high']}] does not hold the value or no standard error")


def _coverage(model: dict, params, probs: list[str], name: str) -> float:
    worst = 1.0
    if int(model.get("realisations") or 0) < CAL_REALISATIONS:
        probs.append(f"{name}: {model.get('realisations')} realisations (>= {CAL_REALISATIONS})")
    if _num(model.get("level")) != CAL_LEVEL:
        probs.append(f"{name}: level {model.get('level')} (must be {CAL_LEVEL})")
    nf = model.get("noise_free") or {}
    cov = model.get("coverage") or {}
    half = model.get("median_half_width_rel") or {}
    for p in params:
        if not _le(nf.get(p), CAL_NOISEFREE_TOL):
            probs.append(f"{name}.{p}: noise-free error {nf.get(p)} (<= {CAL_NOISEFREE_TOL:g})")
        c = _num(cov.get(p))
        if not (math.isfinite(c) and c >= CAL_COVERAGE_MIN):
            probs.append(f"{name}.{p}: inside its {CAL_LEVEL:.0%} interval in {c} of runs (>= {CAL_COVERAGE_MIN:.0%})")
        else:
            worst = min(worst, c)
        if not _le(half.get(p), CI_HALF_MAX_REL):
            probs.append(f"{name}.{p}: median half-width {half.get(p)} of the value (<= {CI_HALF_MAX_REL:.0%})")
    rec = model.get("record") or []
    ids = {r.get("id") for r in rec if isinstance(r, dict)}
    if set(params) - ids:
        probs.append(f"{name}: stored record has no {sorted(set(params) - ids)}")
    for r in rec:
        if isinstance(r, dict):
            _check_record(r, probs, f"{name}.{r.get('id')}")
    return worst


def c1(eng):
    p, why = need(eng, "calibration")
    if not p:
        return False, why
    probs, worst = [], 1.0
    models = p.get("models") or {}
    for name, params in CAL_MODELS.items():
        m = models.get(name)
        if not m:
            probs.append(f"model {name} not run")
            continue
        worst = min(worst, _coverage(m, params, probs, name))
    if probs:
        return _fail(probs)
    return True, (f"{len(CAL_MODELS)} models x {CAL_REALISATIONS}+ noisy sets: worst coverage {worst:.0%} of the {CAL_LEVEL:.0%} "
                  f"intervals (>= {CAL_COVERAGE_MIN:.0%}); noise-free within {CAL_NOISEFREE_TOL:g}; records MC-06 ready")


def d1(eng):
    p, why = need(eng, "coldflow")
    if not p:
        return False, why
    probs = []
    worst = _coverage(p, ("cd",), probs, COLDFLOW_MODEL)
    if probs:
        return _fail(probs)
    return True, f"Cd: coverage {worst:.0%} of the {CAL_LEVEL:.0%} intervals over {p.get('realisations')} sets; noise-free exact"


def _case(root: Path, cid: str):
    try:
        return json.loads((root / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def r1(eng, root: Path = ROOT):
    case = _case(root, "V-TST-01")
    if not case:
        return False, "validation/cases/V-TST-01/case.yaml missing or unreadable"
    if case.get("reference_status") != "accepted":
        return False, (f"V-TST-01 reference {case.get('reference_status')!r}: the source is doubtful ({case.get('failure_report')} "
                       "open, the owner's decision is needed); never replaced by a looser threshold")
    p, why = need(eng, "reduction_published")
    if not p:
        return False, why
    tol = case.get("tolerance") or {}
    pub = case.get("published_totals") or {}
    probs = []
    if p.get("case") != "V-TST-01" or not p.get("primary"):
        probs.append(f"reduced {p.get('case')} firing {p.get('firing')} (not the primary firing of V-TST-01)")
    checks = (("total_impulse_Ns", "total_impulse_rel"), ("average_thrust_N", "average_thrust_rel"), ("isp_s", "isp_rel"))
    for key, tk in checks:
        r = _rel(p.get(key), pub.get(key))
        if not _le(r, _num(tol.get(tk))):
            probs.append(f"{key} {p.get(key)} vs {pub.get(key)}: {r:.2%} (<= {_num(tol.get(tk)):.0%})")
    dt = _num(p.get("sample_interval_s"))
    tb_tol = max(_num(tol.get("burn_time_rel")) * _num(pub.get("burn_time_s")), _num(tol.get("burn_time_abs_samples")) * dt)
    if not (math.isfinite(tb_tol) and abs(_num(p.get("burn_time_s")) - _num(pub.get("burn_time_s"))) <= tb_tol):
        probs.append(f"burn time {p.get('burn_time_s')} vs {pub.get('burn_time_s')} s (<= {tb_tol} s)")
    if str(p.get("class_letter")) != str(pub.get("class_letter") or "J"):
        probs.append(f"class {p.get('class_letter')} vs {pub.get('class_letter') or 'J'}")
    if probs:
        return _fail(probs)
    return True, f"V-TST-01 firing {p.get('firing')}: totals within the case's tolerances"


def r2(eng):
    p, why = need(eng, "reduction_planted")
    if not p:
        return False, why
    probs, worst = [], 0.0
    recs = p.get("records") or []
    if len(recs) < 3:
        probs.append(f"{len(recs)} planted records (>= 3)")
    seen = set()
    for r in recs:
        nm = r.get("name")
        for q, err in (r.get("rel") or {}).items():
            seen.add(q)
            if not _le(err, RED_PLANTED_TOL):
                probs.append(f"{nm}.{q}: {err} (<= {RED_PLANTED_TOL:.1%})")
            else:
                worst = max(worst, _num(err))
        if not (int(_num(r.get("burn_samples_off"))) <= 1):
            probs.append(f"{nm}: burn time {r.get('burn_samples_off')} samples off (<= 1)")
        if r.get("class_equal") is not True:
            probs.append(f"{nm}: class letter differs")
        if not r.get("residuals"):
            probs.append(f"{nm}: no residuals stored")
    miss = set(RED_QUANTITIES) - seen
    if miss:
        probs.append(f"not checked on any record: {sorted(miss)}")
    if probs:
        return _fail(probs)
    return True, f"{len(recs)} records: worst {worst:.2e} vs <= {RED_PLANTED_TOL:.1%} on {len(seen)} quantities; residuals stored"


# ---- TST-09: verify's own reading of the snapshot (independent of the engine's parser and trim code)

def _rasp_first_motor(text: str) -> list[tuple[float, float]]:
    """Data points of the first motor of a RASP file: comment lines (';') skipped, the first non-comment line is the header,
    then 'time thrust' pairs until the next header or the end."""
    pts, seen_header = [], False
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(";"):
            continue
        parts = s.split()
        nums = []
        for x in parts[:2]:
            try:
                nums.append(float(x))
            except ValueError:
                break
        if not seen_header:
            seen_header = True
            continue
        if len(parts) == 2 and len(nums) == 2:
            pts.append((nums[0], nums[1]))
        elif pts:
            break
    return pts


def tst09_selection(root: Path = ROOT, n: int = TRIM_CURVES_MIN) -> tuple[list[dict], str]:
    d = root / TRIM_SNAPSHOT
    try:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], f"{TRIM_SNAPSHOT}/manifest.json missing or unreadable (the MOT-07 snapshot T18 builds; RQ19)"
    cand = []
    for e in man.get("files") or []:
        if not (isinstance(e, dict) and e.get("file") and e.get("data_source") == "cert" and str(e.get("format", "")).upper() == "RASP"):
            continue
        try:
            pts = _rasp_first_motor((d / "files" / str(e["file"])).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        cand.append({"simfile_id": str(e.get("simfile_id")), "file": str(e["file"]), "points": len(pts), "curve": pts})
    cand.sort(key=lambda c: (-c["points"], c["simfile_id"]))
    return cand[:n], ""


def trim_rule(curve) -> tuple[float, float, float]:
    """(start, end, peak) by the stated TST-09 rule; times in the file's clock."""
    t = [float(a) for a, _ in curve]
    f = [max(float(b), 0.0) for _, b in curve]
    if t and t[0] > 0:
        t, f = [0.0] + t, [0.0] + f
    pk = max(f) if f else 0.0
    if pk <= 0:
        return math.nan, math.nan, pk
    thr = TRIM_FRACTION * pk
    ip = f.index(pk)
    i0 = next((i for i in range(ip + 1) if f[i] >= thr), ip)
    start = t[0] if i0 == 0 else t[i0 - 1] + (thr - f[i0 - 1]) * (t[i0] - t[i0 - 1]) / (f[i0] - f[i0 - 1])
    i1 = next((i for i in range(len(f) - 1, ip - 1, -1) if f[i] >= thr), ip)
    end = t[-1] if i1 == len(f) - 1 else t[i1] + (f[i1] - thr) * (t[i1 + 1] - t[i1]) / (f[i1] - f[i1 + 1])
    return start, end, pk


def r3(eng, root: Path = ROOT):
    p, why = need(eng, "trim_reduction")
    if not p:
        return False, why
    probs = []
    sel, err = tst09_selection(root)
    if err:
        return False, err
    if len(sel) < TRIM_CURVES_MIN:
        probs.append(f"the snapshot has {len(sel)} cert RASP curves (>= {TRIM_CURVES_MIN})")
    curves = [c for c in p.get("curves") or [] if isinstance(c, dict)]
    if [c.get("simfile_id") for c in curves[:TRIM_CURVES_MIN]] != [c["simfile_id"] for c in sel]:
        probs.append(f"curves {[c.get('simfile_id') for c in curves]} are not the rule's {[c['simfile_id'] for c in sel]}")
    worst_i = worst_p = 0.0
    for c, s in zip(curves, sel):
        sid = c.get("simfile_id")
        if s["points"] <= TRIM_MAX_POINTS:
            probs.append(f"{sid}: {s['points']} raw points (> {TRIM_MAX_POINTS} needed to exercise the reduction)")
        if int(_num(c.get("max_points"))) != TRIM_MAX_POINTS:
            probs.append(f"{sid}: reduced with max_points {c.get('max_points')} (default {TRIM_MAX_POINTS})")
        a, b, _ = trim_rule(s["curve"])
        if not (abs(_num(c.get("trim_start_s")) - a) <= TRIM_RULE_TOL_S and abs(_num(c.get("trim_end_s")) - b) <= TRIM_RULE_TOL_S):
            probs.append(f"{sid}: trim {c.get('trim_start_s')}..{c.get('trim_end_s')} s vs the rule's {a}..{b} s")
        n = int(_num(c.get("points_reduced")) if math.isfinite(_num(c.get("points_reduced"))) else 10 ** 9)
        if not 2 <= n <= TRIM_MAX_POINTS:
            probs.append(f"{sid}: {c.get('points_reduced')} reduced points (2..{TRIM_MAX_POINTS})")
        ri = _rel(c.get("impulse_reduced_Ns"), c.get("impulse_trimmed_Ns"))
        rp = _rel(c.get("peak_reduced_N"), c.get("peak_trimmed_N"))
        if not _le(ri, TRIM_IMPULSE_TOL):
            probs.append(f"{sid}: impulse {ri:.3%} (<= {TRIM_IMPULSE_TOL:.1%})")
        if not _le(rp, TRIM_PEAK_TOL):
            probs.append(f"{sid}: peak {rp:.3%} (<= {TRIM_PEAK_TOL:.0%})")
        worst_i, worst_p = max(worst_i, ri if math.isfinite(ri) else 1.0), max(worst_p, rp if math.isfinite(rp) else 1.0)
        e = c.get("eng") or {}
        if not (2 <= int(_num(e.get("points")) if math.isfinite(_num(e.get("points"))) else 0) <= TRIM_MAX_POINTS
                and e.get("last_thrust_zero") is True and _le(e.get("impulse_rel"), TRIM_IMPULSE_TOL)):
            probs.append(f"{sid} .eng: {json.dumps(e)[:140]}")
        r = c.get("rse") or {}
        if not (r.get("well_formed") is True and r.get("cg_every_point") is True and str(r.get("auto_calc_cg")) == "0"
                and r.get("mass_not_increasing") is True and _le(r.get("impulse_rel"), TRIM_IMPULSE_TOL)):
            probs.append(f"{sid} .rse: {json.dumps(r)[:160]}")
    if probs:
        return _fail(probs)
    return True, (f"{len(curves)} cert curves ({', '.join(str(c.get('simfile_id')) for c in curves)}): trim as the rule; impulse worst "
                  f"{worst_i:.2e} (<= {TRIM_IMPULSE_TOL:.1%}), peak worst {worst_p:.2e} (<= {TRIM_PEAK_TOL:.0%}); .eng/.rse with the CG curve")


def b1(eng):
    p, why = need(eng, "burn")
    if not p:
        return False, why
    probs = []
    cases = p.get("cases") or []
    if len(cases) < PLANTED_CASES_MIN:
        probs.append(f"{len(cases)} planted cases (>= {PLANTED_CASES_MIN})")
    for c in cases:
        nm = c.get("name")
        for k in ("start_samples_off", "end_samples_off"):
            v = _num(c.get(k))
            if not (math.isfinite(v) and abs(v) <= BURN_SAMPLES_TOL):
                probs.append(f"{nm}: {k} {c.get(k)} (<= {BURN_SAMPLES_TOL})")
        if not _le(c.get("tare_err_frac_peak"), TARE_TOL_FRAC_PEAK):
            probs.append(f"{nm}: tare error {c.get('tare_err_frac_peak')} of peak (<= {TARE_TOL_FRAC_PEAK:.1%})")
        if c.get("noise_sigma"):
            if not _le(c.get("filter_rms_over_sigma"), FILTER_RMS_MAX):
                probs.append(f"{nm}: filtered RMS {c.get('filter_rms_over_sigma')} sigma (<= {FILTER_RMS_MAX})")
            if not _le(c.get("filter_impulse_rel"), FILTER_IMPULSE_TOL):
                probs.append(f"{nm}: filter changed the impulse by {c.get('filter_impulse_rel')} (<= {FILTER_IMPULSE_TOL:.1%})")
            v = _num(c.get("filter_peak_shift_samples"))
            if not (math.isfinite(v) and abs(v) <= FILTER_PEAK_SHIFT_SAMPLES):
                probs.append(f"{nm}: peak moved {c.get('filter_peak_shift_samples')} samples (<= {FILTER_PEAK_SHIFT_SAMPLES})")
    if p.get("manual_handles_exact") is not True:
        probs.append("manual burn start and end (dragged handles) not used exactly")
    if not any(c.get("noise_sigma") for c in cases):
        probs.append("no noisy case (filter not checked)")
    if probs:
        return _fail(probs)
    return True, f"{len(cases)} planted cases: start/end within {BURN_SAMPLES_TOL} samples, tare, zero-phase filter; handles exact"


def q1(eng):
    p, why = need(eng, "fuzz")
    if not p:
        return False, why
    probs = []
    n = int(_num(p.get("inputs")) if _num(p.get("inputs")) == _num(p.get("inputs")) else 0)
    if n < FUZZ_MIN:
        probs.append(f"{n} fuzzed inputs (>= {FUZZ_MIN})")
    if p.get("crashes"):
        probs.append(f"{len(p['crashes'])} crashes (not the importer's own error), first: {str(p['crashes'][0])[:120]}")
    if not _le(p.get("max_seconds"), FUZZ_TIME_MAX_S):
        probs.append(f"slowest input {p.get('max_seconds')} s (<= {FUZZ_TIME_MAX_S} s)")
    named = p.get("named") or []
    if len(named) < NAMED_MALFORMED_MIN:
        probs.append(f"{len(named)} named malformed files (>= {NAMED_MALFORMED_MIN})")
    for c in named:
        if c.get("code") != c.get("expected"):
            probs.append(f"{c.get('name')}: code {c.get('code')} (expected {c.get('expected')})")
    var = p.get("variants") or []
    if len(var) < VARIANTS_MIN:
        probs.append(f"{len(var)} well-formed variants (>= {VARIANTS_MIN})")
    for v in var:
        if not _le(v.get("max_abs_diff"), 1e-12) or v.get("error"):
            probs.append(f"variant {v.get('name')}: {v.get('error') or v.get('max_abs_diff')}")
    if probs:
        return _fail(probs)
    return True, (f"{n} fuzzed CSVs: only the importer's error, slowest {_num(p.get('max_seconds')):.3f} s; {len(named)} named "
                  f"files refused by code; {len(var)} variants identical")


def _eng_ok(e: dict, probs: list[str], what: str) -> None:
    if not (e.get("roundtrip_identical") is True and e.get("header_fields_equal") is True
            and 2 <= int(_num(e.get("points")) if math.isfinite(_num(e.get("points"))) else 0) <= 32
            and e.get("last_thrust_zero") is True and e.get("has_masses_diameter_length") is True):
        probs.append(f"{what} .eng: {json.dumps(e)[:160]}")
    if not _le(e.get("impulse_rel"), ENG_IMPULSE_TOL):
        probs.append(f"{what} .eng curve impulse {e.get('impulse_rel')} from the reference (<= {ENG_IMPULSE_TOL:.1%})")


def f1(eng):
    p, why = need(eng, "hybrid_export")
    if not p:
        return False, why
    probs = []
    _eng_ok(p.get("eng") or {}, probs, "hybrid")
    r = p.get("rse") or {}
    if not (r.get("well_formed") is True and _le(r.get("impulse_rel"), ENG_IMPULSE_TOL) and r.get("mass_decreasing") is True):
        probs.append(f".rse: {json.dumps(r)[:140]}")
    c = p.get("csv") or {}
    if not (c.get("columns_si") is True and int(_num(c.get("rows")) if math.isfinite(_num(c.get("rows"))) else 0) >= 100
            and _le(c.get("roundtrip_rel"), 1e-9)):
        probs.append(f".csv: {json.dumps(c)[:140]}")
    d = p.get("dxf") or {}
    if not (_le(d.get("reread_max_m"), DXF_TOL_M) and int(_num(d.get("entities")) if math.isfinite(_num(d.get("entities"))) else 0) >= 3):
        probs.append(f".dxf: {json.dumps(d)[:140]}")
    t = p.get("texts") or {}
    if not (t.get("all_say_hybrid") is True and t.get("none_say_solid") is True):
        probs.append(f"comments: {json.dumps(t)[:140]} (every file names the motor hybrid, none says solid)")
    if probs:
        return _fail(probs)
    return True, "hybrid .eng round trip identical, .rse, .csv in SI, .dxf re-read; every file says hybrid"


def e1(eng):
    p, why = need(eng, "testdata_export")
    if not p:
        return False, why
    probs = []
    _eng_ok(p.get("eng") or {}, probs, "measured")
    r = p.get("rse") or {}
    if not (r.get("well_formed") is True and _le(r.get("impulse_rel"), ENG_IMPULSE_TOL)):
        probs.append(f".rse: {json.dumps(r)[:140]}")
    if probs:
        return _fail(probs)
    return True, f"measured curve: .eng round trip identical, impulse {p['eng'].get('impulse_rel'):.3%} of the reduced; .rse well-formed"


def m1(eng):
    p, why = need(eng, "module")
    if not p:
        return False, why
    want = ("pipeline_solved", "cli_solved", "result_has_reduction", "result_has_residuals", "result_has_calibration",
            "calibration_with_uncertainty", "apply_one_undo_step", "undo_restores", "stale_on_record_change", "stale_on_mapping_change")
    bad = [k for k in want if p.get(k) is not True]
    if bad:
        return False, f"not shown: {', '.join(bad)}"
    return True, "pipeline and CLI solve; reduction, residuals, calibration with uncertainties; apply = one undo step; stale on change"


def s1(eng):
    p, why = need(eng, "examples")
    if not p:
        return False, why
    probs = []
    ex = [e for e in p.get("hybrid") or [] if isinstance(e, dict)]
    if len(ex) < HYBRID_EXAMPLES_MIN:
        probs.append(f"{len(ex)} hybrid examples (>= {HYBRID_EXAMPLES_MIN})")
    feeds = {e.get("feed") for e in ex}
    for f in ("n2o_blowdown", "gox_regulated"):
        if f not in feeds:
            probs.append(f"no {f} example")
    for e in ex:
        if not (e.get("solved") is True and not e.get("error") and not e.get("stale")):
            probs.append(f"{e.get('id')}: solved {e.get('solved')}, error {str(e.get('error'))[:80]}, stale {e.get('stale')}")
        if not e.get("sources") or e.get("own_data") is not True:
            probs.append(f"{e.get('id')}: sources {e.get('sources')}, own data {e.get('own_data')}")
    if probs:
        return _fail(probs)
    return True, f"{len(ex)} hybrid examples ({', '.join(sorted(map(str, feeds)))}): our data, cited, solved"


# ----------------------------------------------------------------------------- page run

def p1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    cov = u.get("ids") or {}
    for i in T20_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    feat = u.get("features") or {}
    for f in UI_FEATURES:
        if feat.get(f) is not True:
            probs.append(f"feature {f}: {feat.get(f)}")
    if u.get("hazard_label") != HAZARD_LABEL:
        probs.append(f"HYB-09 label {u.get('hazard_label')!r}")
    if u.get("console_errors") != 0:
        probs.append(f"{u.get('console_errors')} console errors")
    if u.get("external_requests") != 0:
        probs.append(f"{u.get('external_requests')} external requests")
    if probs:
        return _fail(probs)
    return True, f"{len(T20_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p2(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw = u.get("page_switch") or {}
    probs, worst = [], 0.0
    for page, tabs in NEW_PAGES.items():
        for tab in tabs:
            key = f"{page}/{tab}"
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
    return True, f"{sum(map(len, NEW_PAGES.values()))} tabs: worst {worst:.1f} ms vs < {PAGE_SWITCH_MS:g} ms"


def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    c = u.get("contrast") or {}
    probs = []
    for th in THEMES:
        t = c.get(th) or {}
        n = int(_num(t.get("samples")) if math.isfinite(_num(t.get("samples"))) else 0)
        if n < CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {n} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not (_num(t.get("worst_text")) >= TEXT_CONTRAST):
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not (_num(t.get("worst_line")) >= LINE_CONTRAST):
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        missing = set(f"{p}/{x}" for p, ts in NEW_PAGES.items() for x in ts) - set(t.get("tabs") or [])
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
    missing = set(f"{p}/{x}" for p, ts in NEW_PAGES.items() for x in ts) - set((k.get("tabs") or {}).keys())
    if missing:
        probs.append(f"not walked: {sorted(missing)}")
    if k.get("burn_handles_arrow_keys") is not True:
        probs.append("burn handles do not move with the arrow keys")
    if probs:
        return _fail(probs)
    return True, f"{len(k.get('tabs') or {})} tabs: every control reached by Tab; burn handles move with the arrow keys"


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
    for base in ("data/testdata", "examples"):
        b = root / base
        for f in (b.rglob("*") if b.is_dir() else []):
            if f.is_file() and f.suffix.lower() in THIRD_PARTY_SUFFIXES[:-2]:
                probs.append(f"{base}: third-party file type {f.name}")
    spec = root / "app" / "sidecar" / "rocketstudio-sidecar.spec"
    if spec.is_file() and "V-TST" in spec.read_text(encoding="utf-8"):
        probs.append("the sidecar spec ships a V-TST file (only the app's own data ships)")
    if probs:
        return _fail(probs)
    return True, f"{len(CASES)} case: citation, table/figure, reading method; our transcription only"


def k1(root: Path = ROOT):
    import ast
    files = sorted((root / "engine" / "rocketstudio" / "testdata").glob("*.py"))
    files += [root / "engine" / "rocketstudio" / "api" / "t20.py"]
    files += sorted((root / "tools" / "t20").glob("*.py"))
    probs, n = [], 0
    if not (root / "engine" / "rocketstudio" / "testdata").is_dir():
        probs.append("engine/rocketstudio/testdata missing")
    for f in files:
        if not f.is_file():
            probs.append(f"{f.relative_to(root).as_posix()} missing")
            continue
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
    return True, f"{n} files (testdata package, api/t20.py, tools/t20): no network module imported"


def q2(root: Path = ROOT):
    probs = []
    t6 = (root / "tools" / "run_T6.ps1").read_text(encoding="utf-8")
    m = re.search(r"function Stage-T2Measure \{(.*?)\n\}\n", t6, re.S)
    body = m.group(1) if m else ""
    if not re.search(r"Get-NetAdapter -Physical[^\n]*Status -in @\('Up', 'Disconnected'\)", body):
        probs.append("run_T6.ps1 t2measure no longer switches off every enabled physical adapter (Up or Disconnected)")
    if not re.search(r"if \(\$left -gt 0\)\s*\{.{0,400}?Fail", body, re.S):
        probs.append("run_T6.ps1 t2measure does not stop when a default route is left")
    p20 = root / "tools" / "run_T20.ps1"
    t20 = p20.read_text(encoding="utf-8") if p20.is_file() else ""
    if not t20:
        probs.append("tools/run_T20.ps1 missing")
    km = re.search(r"\$KnownFailures\s*=\s*@\{([^}]*)\}", t20)
    pairs = dict(re.findall(r"'(verify_T\d+)'\s*=\s*@\(([^)]*)\)", km.group(1))) if km else {}
    got = {k: sorted(re.findall(r"'(\w+)'", v)) for k, v in pairs.items()}
    if got != KNOWN_FAILURES:
        probs.append(f"run_T20.ps1 known failures {got} (must be exactly {KNOWN_FAILURES})")
    if "known_failures.json" not in t20:
        probs.append("run_T20.ps1 does not write logs/known_failures.json")
    env = re.search(r"function Stage-Env \{(.*?)\n\}\n", t20, re.S)
    if not env or not re.search(r"run_T2\.ps1'\s*@\('-Stage',\s*'venv'\)", env.group(1)):
        probs.append("run_T20.ps1's env stage does not refresh the build venv (run_T2 -Stage venv)")
    if "$env:ROCKETSTUDIO_TC_BUNDLE = 'required'" not in t20 or "'tcbundle'  = { Stage-TcBundle }" not in t20:
        probs.append("run_T20.ps1 can build an installer without T18's ThrustCurve.org snapshot (tcbundle stage, ROCKETSTUDIO_TC_BUNDLE)")
    if "'verify_T20'" not in t20:
        probs.append("run_T20.ps1's verify stage does not run verify_T20")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T20"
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
    return True, "run_T20 accepts only FR-T15-01, FR-T17-01, FR-T19-02 and FR-T20-01 and ships the ThrustCurve.org snapshot; build venv refreshed; t2measure fix kept; APP_NAME not in results/T20 (raw .log files aside)"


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
    tests = sorted(str(p) for p in list(unit.glob("test_testdata_*.py")) + list(unit.glob("test_t20_*.py")))
    if len(tests) < 3:
        return False, f"only {len(tests)} T20 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools" / "t20" / "test_verify_T20.py")], "t20")
    ok = code == 0 and "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail
    return ok, tail


def t1(eng, ui):
    probs = []
    if not eng:
        probs.append("engine.json not measured")
    elif not counts(eng, SOURCE):
        probs.append(f"engine.json from {eng.get('source')!r} (only {SOURCE!r} counts)")
    if not ui:
        probs.append("ui.json not measured")
    elif not counts(ui, UI_SOURCE):
        probs.append(f"ui.json from {ui.get('source')!r} (only {UI_SOURCE!r} counts)")
    if probs:
        return _fail(probs)
    return True, f"engine.json from {eng['source']}, ui.json from the installed app ({ui['source']})"


def h2(m):
    from run_T20 import code_hash
    if not m:
        return False, f"results/T20/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, ui, m):
    return [
        ("C1 calibration recovers known parameters within their 95 % intervals", lambda: c1(eng)),
        ("D1 cold-flow Cd with its uncertainty", lambda: d1(eng)),
        ("R1 reduction of the published static fire (V-TST-01)", lambda: r1(eng)),
        ("R2 reduction on planted records (<= 0.1 %)", lambda: r2(eng)),
        ("R3 thrust-curve trim and reduction on 3 measured curves (TST-09)", lambda: r3(eng)),
        ("B1 burn detection, tare, filter on planted cases", lambda: b1(eng)),
        ("Q1 CSV import fuzzing (QA-02)", lambda: q1(eng)),
        ("F1 hybrid .eng .rse .csv .dxf (HYB-06)", lambda: f1(eng)),
        ("E1 measured curve as .eng/.rse (TST-05)", lambda: e1(eng)),
        ("M1 test_data module, apply to design, stale", lambda: m1(eng)),
        ("S1 SH-09 hybrid examples", lambda: s1(eng)),
        ("P1 page run: T20 IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms on every new tab", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard reachable", lambda: p4(ui)),
        ("X1 validation case V-TST-01", x1),
        ("K1 no network module in the T20 code", k1),
        ("Q2 carry-overs: known failures, build venv, t2measure, APP_NAME", q2),
        ("U1 T20 unit tests", u1),
        ("T1 only laptop measurements count", lambda: t1(eng, ui)),
        ("H2 results current", lambda: h2(m)),
    ]


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui.json"), load("metrics.json")
    ok_all = True
    for label, fn in checks(eng, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T20: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
