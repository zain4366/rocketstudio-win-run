"""verify_T19: hybrid motor engine checks (PLAN 11.0 rule 4; T19 "Checks first"; PLAN 8.5, 8.13).

Run with the engine venv's Python (tools/verify_T19.ps1). Reads what tools/run_T19.py measured on the laptop (results/T19/) and
runs the data checks and the unit tests itself. Numbers count only from source "laptop" (results/T19/engine.json: the engine venv
with CoolProp and NASA CEA). Cloud dry runs are recorded with other source names and never count.
Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Every tolerance below was written in the commit "T19: checks", before any run against reference data. PLAN 8.5 is the one
exception to the G1 freeze (no hybrid reference data existed before T19): T19 sets these values there, marks 8.5 "frozen at
T19" and gives the reasons in ADR-019. They are never loosened afterwards (PLAN 11.0 rule 4).

Checks
  R1  closed-form single-port regression (HYB-03): constant oxidizer flow, r = a Gox^n, one circular port; port radius, fuel
      flow and fuel burned against R(t) = [R0^(2n+1) + (2n+1) a (mdot_ox/pi)^n t]^(1/(2n+1)): max relative error over the burn
      <= 0.5 %, for >= 3 laws with different n, at the default 1 ms step (T19 prompt)
  M1  mass conservation <= 0.1 % (PLAN 8.5) on every feed (constant flow, N2O blowdown incl. the vapour phase, regulated GOX,
      pressurant-topped N2O): oxidizer that left the tank or supply = integral of the injector flow; fuel burned from the port
      geometry = integral of the fuel flow; nozzle flow integral = oxidizer + fuel
  N1  N2O properties (RQ14, V-HYB-03): CoolProp (pinned) vs NIST WebBook saturation values (Lemmon and Span 2006) at >= 7
      temperatures 245-305 K: p_sat, liquid and vapour density, h_lv, s_lv each <= 0.1 %; the engine's saturation table vs
      CoolProp called directly <= 1e-4 relative (T19 tolerance)
  D1  Dyer NHNE injector vs published N2O data (HYB-08, RQ14, V-HYB-04: Waxman et al. 2013, injector 3, Fig. 11): every
      digitised point with P2 < Pv (two-phase flow) within 10 % of the measured mass flow, >= 8 points, at the paper's stated
      SPI discharge coefficient (no fit to the two-phase points); the digitisation read error is written in source.md and is
      <= 2 % of each reading (T19 tolerance, proposed before running; ADR-019)
  S1  SPI and HEM alongside Dyer (HYB-08): every injector result carries all three; Dyer lies between HEM and SPI (its weights
      are kappa/(1+kappa) and 1/(1+kappa)) at every reported point
  B1  blowdown vs one published test (PLAN 8.5; V-HYB-05: Zilliac and Karabeyoglu 2005 test 1, inputs and data as given by
      Fernandez 2009, Table 4.1 and Fig. 4.2.1a): tank pressure history <= 10 % at every digitised point while the reading is
      >= 25 % of the initial pressure, >= 15 points; burn time (liquid run-out) <= 10 %; read error <= 2 % of each reading
  V1  vapour phase after liquid run-out (HYB-02): the self-pressurising blowdown reports the run-out instant, continues on vapour
      (>= 10 output points after it), tank pressure falls monotonically in the vapour phase, and the tank quality is 1 at the
      run-out instant (the liquid pool is empty; afterwards the equilibrium tank may hold condensed mist as its vapour expands,
      and the tank mixture is what flows: wording clarified in session 1, the condition itself unchanged)
  W1  out-of-range flux warning (HYB-03): a run whose Gox leaves the law's tested range warns with the law, its range and the
      time span outside, and its regression result is OUTSIDE VALIDATED RANGE (PLAN 8.13); a run inside the range does not warn
  G1  thermochemistry grid (HYB-04): interpolation in the shipped O/F x Pc grid vs direct NASA CEA (our T1 engine) at >= 200
      off-grid points per pair (cell centres included): Tc, M, gamma, c*, Cf_vac each <= 0.2 % (tighter than the tightest frozen
      thermo tolerance, 0.5 %, PLAN 8.3); every shipped grid's code hash equals the generator's hash now
  C1  time-step convergence (PLAN 8.5 default 1 ms): 1 ms vs 0.25 ms on every feed: total impulse and peak Pc <= 0.1 %, burn time
      <= max(0.1 %, 1 ms)
  H1  N2O hazard flags (HYB-09): each flag is raised just past its stated condition and cleared just inside it, and carries the
      label "guidance — not a safety analysis"
  Z1  sizing round trip (HYB-01): size, then simulate the proposal at the default step, on every feed: average thrust, burn time
      and Pc at ignition each within 2 %, average O/F within 2 % when it was given, grain OD exactly as given; the proposal has the
      grain, throat, expansion ratio, and tank and injector for the tank feeds
  O1  outputs (HYB-05, HYB-04): thrust, Pc and tank pressure vs time; O/F, regression rate and port diameter vs time; burn
      summary; the peak-Pc instant; warnings; O/F shift; and the motor fields T20's export (HYB-06, as SOL-10) needs
  P1  project and pipeline (SH-06): the hybrid module solves through the pipeline and the CLI; a throat change and a thermo
      change make it stale; a flight whose motor source is hybrid depends on it; the /v1/hybrid routes answer
  L1  law library (HYB-03, RQ15, V-HYB-06): every law has oxidizer, fuel, a, n, units, tested Gox range, test conditions and a
      source; custom laws are validated the same way; each law's curve over its tested range is available as data
  E1  packaging (T19 item 1): CoolProp pinned in engine/requirements.txt and Bundled in docs/licences.md; the build venv has it
      (the env stage runs run_T2 -Stage venv); the probe imports it; the spec stops the build without it; the built sidecar's
      licence list names CoolProp at the pin with its licence and miniz's; About (licences_index.json) shows them and the
      notices of the header-only libraries compiled into it (Eigen's source pointer and MPL-2.0 text included; ADR-019); the built
      sidecar holds CoolProp's binary and its C++ runtime and none of its headers, GUI, plots or tests, and solved a hybrid motor
      frozen (--selfcheck; ADR-019 decision 13)
  F1  PLAN 8.5 says "frozen at T19" and holds the values this script checks; ADR-019 is Accepted and names them
  X1  validation cases V-HYB-*: case.yaml + source.md each; every external reference has a full citation, the table or figure,
      and how the numbers were read (a digitised figure: method and read error); no third-party data file in the repo
  A1  the V-HYB cases ran in the golden harness and passed
  K1  no new network calls: the hybrid package, its API routes and tools/t19 import no network module
  Q1  carry-overs: run_T19's env stage refreshes the build venv (run_T2 -Stage venv); run_T6's t2measure fix kept; run_T19's
      verify stage accepts exactly the known failures in its list (FR-T15-01, FR-T17-01; FR-T19-02: verify_T19 A1 and B1); its
      installer builds ship T18's ThrustCurve.org snapshot (MOT-07); APP_NAME not in results/T19
  U1  T19 unit tests (engine/tests/unit/test_hybrid_*.py, tools/t19/test_verify_T19.py): 0 failed, 0 skipped (CoolProp required)
  T1  only laptop measurements count (engine.json, golden.json from "laptop")
  H2  results current: results/T19/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T19: PASS" only if all pass.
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
OUT = ROOT / "results" / "T19"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (written in "T19: checks", before any run; PLAN 8.5 frozen at T19; never loosened, PLAN 11.0 rule 4)
REG_CLOSED_TOL = 0.005           # T19 prompt: closed-form single-port regression <= 0.5 %
REG_LAWS_MIN = 3
MASS_TOL = 0.001                 # PLAN 8.5: mass conservation <= 0.1 %
N2O_TOL = 0.001                  # T19: CoolProp vs NIST WebBook (same EOS, independent implementation) <= 0.1 %
N2O_TABLE_TOL = 1e-4             # T19: engine saturation table vs CoolProp direct
N2O_POINTS_MIN = 7
DYER_TOL = 0.10                  # T19 (proposed before running): Dyer vs measured, every two-phase point <= 10 %
DYER_POINTS_MIN = 8
READ_ERR_MAX = 0.02              # T19: digitisation read error <= 2 % of each reading (else the source is doubtful: FR)
BLOW_P_TOL = 0.10                # PLAN 8.5: tank pressure history <= 10 %
BLOW_TB_TOL = 0.10               # PLAN 8.5: burn time <= 10 %
BLOW_P_FLOOR = 0.25              # points compared while the reading is >= 25 % of the initial tank pressure
BLOW_POINTS_MIN = 15
VAPOUR_POINTS_MIN = 10
GRID_TOL = 0.002                 # T19: grid interpolation vs direct CEA <= 0.2 % (tightest frozen thermo tolerance 0.5 %)
GRID_POINTS_MIN = 200
GRID_QUANTITIES = ("Tc_K", "M_kg_mol", "gamma", "cstar_m_s", "Cf_vac")
DT_TOL = 0.001                   # T19: 1 ms vs 0.25 ms, total impulse and peak Pc <= 0.1 %
DT_TB_ABS_S = 0.001              # burn time <= max(0.1 %, 1 ms)
DT_DEFAULT_S, DT_FINE_S = 0.001, 0.00025      # PLAN 8.5 default step and the fine step
SIZING_TOL = 0.02                # T19: sizing round trip <= 2 %
FEEDS = ("constant", "n2o_blowdown", "gox_regulated", "n2o_pressurant")
TANK_FEEDS = ("n2o_blowdown", "n2o_pressurant")
HAZARD_LABEL = "guidance — not a safety analysis"
HAZARD_FLAGS = ("HYB09-NEAR-CRITICAL", "HYB09-TANK-MEOP", "HYB09-LOW-INJECTOR-DP", "HYB09-VAPOUR-PHASE", "HYB09-BACKFLOW",
                "HYB09-FILL-ULLAGE")
OUTPUT_SERIES = ("t_s", "thrust_amb_N", "thrust_vac_N", "pc_Pa", "p_tank_Pa", "of", "regression_rate_m_s", "port_diameter_m",
                 "mdot_ox_kg_s", "mdot_fuel_kg_s", "gox_kg_m2s", "propellant_mass_kg")
SUMMARY_FIELDS = ("total_impulse_Ns", "burn_time_s", "average_thrust_N", "peak_thrust_N", "pc_average_Pa", "pc_max_Pa",
                  "of_average", "of_min", "of_max", "isp_s", "class", "oxidizer_used_kg", "fuel_used_kg", "throat_area_m2",
                  "exit_area_m2")
PEAK_FIELDS = ("t_s", "pc_Pa", "thrust_N", "of", "p_tank_Pa", "port_diameter_m")
EXPORT_HARDWARE = ("outer_diameter_m", "length_m", "dry_mass_kg", "dry_mass_from", "propellant_mass_kg", "loaded_mass_kg",
                   "designation", "manufacturer")
LAW_FIELDS = ("id", "oxidizer", "fuel", "a", "n", "units", "a_si", "gox_min_kg_m2s", "gox_max_kg_m2s", "conditions", "source")
API_ROUTES = ("GET /v1/hybrid/defaults", "GET /v1/hybrid/laws", "POST /v1/hybrid/law_curve", "POST /v1/hybrid/injector",
              "GET /v1/hybrid/review", "POST /v1/hybrid/inputs")
CASES = ("V-HYB-01", "V-HYB-02", "V-HYB-03", "V-HYB-04", "V-HYB-05", "V-HYB-06", "V-HYB-07")
EXTERNAL_CASES = ("V-HYB-03", "V-HYB-04", "V-HYB-05", "V-HYB-06")
DIGITISED_CASES = ("V-HYB-04", "V-HYB-05")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
SOURCE = "laptop"
RUN_HINT = "laptop: tools\\run_T19.ps1 -Stage all"
# FR-T15-01 (owner, 2026-11-18), FR-T17-01 (verify_T17 S2, the owner's timed test, owner 2026-11-27) and FR-T19-02 (decision A, 2026-11-27, owner
# delegated: B1 fails as written until a non-equilibrium tank model exists; A1 fails with it because V-HYB-05 stays out of the
# golden harness while FR-T19-02 is open, so verify_T5 is not failed by it)
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"], "verify_T19": ["A1", "B1"]}
PLAN_85_VALUES = {"tank pressure history": "10 %", "burn time": "10 %", "mass conservation": "0.1 %",
                  "closed-form single-port regression": "0.5 %", "Dyer": "10 %", "grid interpolation": "0.2 %",
                  "time-step convergence": "0.1 %", "sizing round trip": "2 %"}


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


def _fin(x) -> bool:
    return math.isfinite(_num(x))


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
        return None, f"results/T19/engine.json not measured yet ({RUN_HINT})"
    if not counts(eng, SOURCE):
        return None, f"engine.json measured in {eng.get('source')!r}, only {SOURCE!r} counts"
    p = eng.get(part)
    if not p:
        return None, f"engine.json has no '{part}' ({RUN_HINT})"
    if p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


# ----------------------------------------------------------------------------- checks

def r1(eng):
    p, why = need(eng, "regression_closed_form")
    if p is None:
        return False, why
    cases = p.get("cases") or []
    probs, worst = [], 0.0
    ns = {round(_num(c.get("n")), 6) for c in cases if _fin(c.get("n"))}
    if len(cases) < REG_LAWS_MIN or len(ns) < REG_LAWS_MIN:
        probs.append(f"{len(cases)} cases with {len(ns)} different n (need >= {REG_LAWS_MIN})")
    for c in cases:
        if _num(c.get("dt_s")) != DT_DEFAULT_S:
            probs.append(f"{c.get('name')}: step {c.get('dt_s')} s, not the default {DT_DEFAULT_S}")
        if int(_num(c.get("points")) if _fin(c.get("points")) else 0) < 100:
            probs.append(f"{c.get('name')}: {c.get('points')} points compared (need >= 100)")
        for k in ("max_rel_R", "max_rel_mdot_fuel", "rel_fuel_burned"):
            if not _le(c.get(k), REG_CLOSED_TOL):
                probs.append(f"{c.get('name')}: {k} {_num(c.get(k)):.4%} > {REG_CLOSED_TOL:.1%}")
            worst = max(worst, _num(c.get(k)) if _fin(c.get(k)) else math.inf)
    if probs:
        return _fail(probs)
    return True, f"{len(cases)} laws (n = {sorted(ns)}): worst {worst:.4%} vs <= {REG_CLOSED_TOL:.1%}"


def m1(eng):
    p, why = need(eng, "mass_conservation")
    if p is None:
        return False, why
    runs = p.get("runs") or []
    probs, worst = [], 0.0
    feeds = {r.get("feed") for r in runs}
    if set(FEEDS) - feeds:
        probs.append(f"feeds missing: {sorted(set(FEEDS) - feeds)}")
    for r in runs:
        for k in ("ox_rel", "fuel_rel", "nozzle_rel"):
            if not _le(r.get(k), MASS_TOL):
                probs.append(f"{r.get('feed')}: {k} {_num(r.get(k)):.4%} > {MASS_TOL:.1%}")
            worst = max(worst, _num(r.get(k)) if _fin(r.get(k)) else math.inf)
        if r.get("feed") == "n2o_blowdown" and not r.get("vapour_phase_included"):
            probs.append("n2o_blowdown: the vapour phase is not in the balance")
    if probs:
        return _fail(probs)
    return True, f"{len(runs)} runs over {len(feeds)} feeds: worst imbalance {worst:.5%} vs <= {MASS_TOL:.1%}"


def n1(eng):
    p, why = need(eng, "n2o_properties")
    if p is None:
        return False, why
    pts = p.get("points") or []
    probs, worst = [], 0.0
    if len(pts) < N2O_POINTS_MIN:
        probs.append(f"{len(pts)} temperatures (need >= {N2O_POINTS_MIN})")
    if not str(p.get("backend", "")).startswith("CoolProp"):
        probs.append(f"properties from {p.get('backend')!r}, not CoolProp")
    if "stub" in str(p.get("backend", "")).lower():
        probs.append("CoolProp is a stub")
    for q in pts:
        for k in ("p_rel", "rho_l_rel", "rho_v_rel", "dh_lv_rel", "ds_lv_rel"):
            if not _le(q.get(k), N2O_TOL):
                probs.append(f"T {q.get('T_K')} K: {k} {_num(q.get(k)):.4%} > {N2O_TOL:.1%}")
            worst = max(worst, _num(q.get(k)) if _fin(q.get(k)) else math.inf)
    if not _le(p.get("table_vs_direct_max_rel"), N2O_TABLE_TOL):
        probs.append(f"saturation table vs CoolProp direct {_num(p.get('table_vs_direct_max_rel')):.2e} > {N2O_TABLE_TOL:.0e}")
    if probs:
        return _fail(probs)
    return True, (f"{p['backend']} vs NIST WebBook at {len(pts)} temperatures: worst {worst:.4%} vs <= {N2O_TOL:.1%}; "
                  f"table vs direct {p['table_vs_direct_max_rel']:.1e} vs <= {N2O_TABLE_TOL:.0e}")


def _read_errors(rows, probs, what):
    for r in rows:
        if not _le(r.get("read_error_rel"), READ_ERR_MAX):
            probs.append(f"{what}: a point's read error {_num(r.get('read_error_rel')):.2%} > {READ_ERR_MAX:.0%} (doubtful source: FR)")
            return


def d1(eng):
    p, why = need(eng, "dyer")
    if p is None:
        return False, why
    pts = [q for q in p.get("points") or [] if q.get("two_phase")]
    probs, worst = [], 0.0
    if p.get("case") != "V-HYB-04":
        probs.append(f"case {p.get('case')!r}, not V-HYB-04")
    if len(pts) < DYER_POINTS_MIN:
        probs.append(f"{len(pts)} two-phase points (need >= {DYER_POINTS_MIN})")
    if p.get("cd_from") != "paper":
        probs.append(f"discharge coefficient from {p.get('cd_from')!r} (must be the paper's stated SPI value, not a fit)")
    _read_errors(pts, probs, "Dyer data")
    for q in pts:
        rel = _rel(q.get("dyer_kg_s"), q.get("measured_kg_s"))
        worst = max(worst, rel if math.isfinite(rel) else math.inf)
        if not _le(rel, DYER_TOL):
            probs.append(f"dP {_num(q.get('dp_Pa')) / 1e6:.3f} MPa: Dyer {_num(q.get('dyer_kg_s')):.4f} vs measured "
                         f"{_num(q.get('measured_kg_s')):.4f} kg/s ({rel:.2%} > {DYER_TOL:.0%})")
    if probs:
        return _fail(probs)
    return True, f"{len(pts)} two-phase points, Cd {p.get('cd')} (paper): worst {worst:.2%} vs <= {DYER_TOL:.0%}"


def s1(eng):
    p, why = need(eng, "injector_alongside")
    if p is None:
        return False, why
    pts = p.get("points") or []
    probs = []
    if len(pts) < 10:
        probs.append(f"{len(pts)} points (need >= 10)")
    for q in pts:
        d, s, h = _num(q.get("dyer_kg_s")), _num(q.get("spi_kg_s")), _num(q.get("hem_kg_s"))
        if not all(math.isfinite(x) and x > 0 for x in (d, s, h)):
            probs.append(f"{q.get('name')}: Dyer/SPI/HEM not all given")
            continue
        lo, hi = min(s, h), max(s, h)
        if not (lo * (1 - 1e-9) <= d <= hi * (1 + 1e-9)):
            probs.append(f"{q.get('name')}: Dyer {d:.5g} outside [HEM, SPI] = [{h:.5g}, {s:.5g}]")
    if not p.get("result_has_all_three"):
        probs.append("the hybrid result does not show SPI and HEM beside Dyer")
    if probs:
        return _fail(probs)
    return True, f"{len(pts)} points: Dyer between HEM and SPI at every one; the result shows all three"


def b1(eng):
    p, why = need(eng, "blowdown")
    if p is None:
        return False, why
    probs, worst = [], 0.0
    if p.get("case") != "V-HYB-05":
        probs.append(f"case {p.get('case')!r}, not V-HYB-05")
    p0 = _num(p.get("p0_measured_Pa"))
    pts = [q for q in p.get("points") or [] if _num(q.get("p_meas_Pa")) >= BLOW_P_FLOOR * p0]
    if not math.isfinite(p0) or len(pts) < BLOW_POINTS_MIN:
        probs.append(f"{len(pts)} points above {BLOW_P_FLOOR:.0%} of the initial pressure (need >= {BLOW_POINTS_MIN})")
    _read_errors(pts, probs, "tank pressure data")
    for q in pts:
        rel = _rel(q.get("p_model_Pa"), q.get("p_meas_Pa"))
        worst = max(worst, rel if math.isfinite(rel) else math.inf)
        if not _le(rel, BLOW_P_TOL):
            probs.append(f"t {_num(q.get('t_s')):.2f} s: {_num(q.get('p_model_Pa')) / 1e6:.3f} vs {_num(q.get('p_meas_Pa')) / 1e6:.3f} "
                         f"MPa ({rel:.1%} > {BLOW_P_TOL:.0%})")
    tb = p.get("burn_time") or {}
    tb_rel = _rel(tb.get("model_s"), tb.get("measured_s"))
    if not _le(tb_rel, BLOW_TB_TOL):
        probs.append(f"burn time {_num(tb.get('model_s')):.3f} vs {_num(tb.get('measured_s')):.3f} s ({tb_rel:.1%} > {BLOW_TB_TOL:.0%})")
    if not _le(tb.get("read_error_rel"), READ_ERR_MAX):
        probs.append(f"burn time read error {_num(tb.get('read_error_rel')):.2%} > {READ_ERR_MAX:.0%}")
    if probs:
        return _fail(probs)
    return True, (f"{len(pts)} points: worst tank pressure {worst:.2%} vs <= {BLOW_P_TOL:.0%}; burn time {tb_rel:.2%} vs "
                  f"<= {BLOW_TB_TOL:.0%}")


def v1(eng):
    p, why = need(eng, "vapour_phase")
    if p is None:
        return False, why
    probs = []
    if not _fin(p.get("runout_s")) or not _num(p.get("runout_s")) > 0:
        probs.append("no liquid run-out instant")
    if int(_num(p.get("vapour_points")) if _fin(p.get("vapour_points")) else 0) < VAPOUR_POINTS_MIN:
        probs.append(f"{p.get('vapour_points')} output points after run-out (need >= {VAPOUR_POINTS_MIN})")
    if not p.get("p_monotonic_decreasing"):
        probs.append("tank pressure does not fall monotonically in the vapour phase")
    if not _num(p.get("quality_end")) >= 1.0 - 1e-9:
        probs.append(f"tank quality at run-out {p.get('quality_end')} (must be 1)")
    if probs:
        return _fail(probs)
    return True, (f"run-out at {p['runout_s']:.3f} s, {p['vapour_points']} vapour points to {_num(p.get('end_s')):.3f} s, "
                  f"pressure falling, quality 1")


def w1(eng):
    p, why = need(eng, "flux_warning")
    if p is None:
        return False, why
    probs = []
    o, i = p.get("outside") or {}, p.get("inside") or {}
    if not o.get("warned"):
        probs.append("a run outside the tested range did not warn")
    else:
        for k in ("law", "range_kg_m2s", "span_s"):
            if not o.get(k):
                probs.append(f"the warning does not name the {k}")
        if o.get("badge") != "OUTSIDE VALIDATED RANGE":
            probs.append(f"regression badge {o.get('badge')!r} outside the range")
    if i.get("warned") or i.get("badge") == "OUTSIDE VALIDATED RANGE":
        probs.append("a run inside the tested range warned")
    if probs:
        return _fail(probs)
    return True, f"outside: warned ({o['law']}, {o['range_kg_m2s']} kg/m2s, span {o['span_s']}); inside: no warning"


def g1(eng):
    p, why = need(eng, "grid")
    if p is None:
        return False, why
    pairs = p.get("pairs") or []
    probs, worst = [], 0.0
    if not pairs:
        probs.append("no grid compared")
    for g in pairs:
        if int(_num(g.get("points")) if _fin(g.get("points")) else 0) < GRID_POINTS_MIN:
            probs.append(f"{g.get('pair')}: {g.get('points')} points (need >= {GRID_POINTS_MIN})")
        if not g.get("cell_centres_included"):
            probs.append(f"{g.get('pair')}: cell centres not compared")
        mr = g.get("max_rel") or {}
        for q in GRID_QUANTITIES:
            if not _le(mr.get(q), GRID_TOL):
                probs.append(f"{g.get('pair')}: {q} {_num(mr.get(q)):.4%} > {GRID_TOL:.1%}")
            worst = max(worst, _num(mr.get(q)) if _fin(mr.get(q)) else math.inf)
        if not g.get("code_hash_match"):
            probs.append(f"{g.get('pair')}: the shipped grid's code hash is not the generator's hash now (regenerate on the laptop)")
        if g.get("generated_by_source") != SOURCE:
            probs.append(f"{g.get('pair')}: grid generated in {g.get('generated_by_source')!r}")
    shipped = set(p.get("shipped") or [])
    if shipped != {g.get("pair") for g in pairs}:
        probs.append(f"shipped grids {sorted(shipped)} not all compared")
    if probs:
        return _fail(probs)
    return True, f"{len(pairs)} grids: worst {worst:.4%} vs <= {GRID_TOL:.1%}; code hashes current"


def c1(eng):
    p, why = need(eng, "dt_convergence")
    if p is None:
        return False, why
    runs = p.get("runs") or []
    probs, worst = [], 0.0
    if set(FEEDS) - {r.get("feed") for r in runs}:
        probs.append(f"feeds missing: {sorted(set(FEEDS) - {r.get('feed') for r in runs})}")
    for r in runs:
        if (_num(r.get("coarse_dt_s")), _num(r.get("fine_dt_s"))) != (DT_DEFAULT_S, DT_FINE_S):
            probs.append(f"{r.get('feed')}: compared {r.get('coarse_dt_s')} with {r.get('fine_dt_s')} s")
            continue
        for k in ("it", "pc_max"):
            rel = _rel(r.get(f"{k}_coarse"), r.get(f"{k}_fine"))
            worst = max(worst, rel if math.isfinite(rel) else math.inf)
            if not _le(rel, DT_TOL):
                probs.append(f"{r.get('feed')}: {k} changes {rel:.4%} (> {DT_TOL:.1%})")
        dtb = abs(_num(r.get("tb_coarse")) - _num(r.get("tb_fine")))
        if not (math.isfinite(dtb) and dtb <= max(DT_TB_ABS_S, DT_TOL * _num(r.get("tb_fine")))):
            probs.append(f"{r.get('feed')}: burn time changes {dtb * 1e3:.2f} ms (> max(0.1 %, 1 ms))")
    if probs:
        return _fail(probs)
    return True, f"{len(runs)} runs, 1 ms vs 0.25 ms: worst {worst:.4%} vs <= {DT_TOL:.1%}; burn time within max(0.1 %, 1 ms)"


def h1(eng):
    p, why = need(eng, "hazards")
    if p is None:
        return False, why
    flags = {f.get("id"): f for f in p.get("flags") or []}
    probs = []
    for fid in HAZARD_FLAGS:
        f = flags.get(fid)
        if not f:
            probs.append(f"{fid} not tested")
            continue
        if not f.get("raised"):
            probs.append(f"{fid} not raised at {f.get('raised_at')}")
        if not f.get("cleared"):
            probs.append(f"{fid} not cleared at {f.get('cleared_at')}")
        if f.get("label") != HAZARD_LABEL:
            probs.append(f"{fid} label {f.get('label')!r}")
        if not f.get("condition"):
            probs.append(f"{fid} states no condition")
    if probs:
        return _fail(probs)
    return True, f"{len(HAZARD_FLAGS)} flags raised past and cleared inside their stated conditions, labelled '{HAZARD_LABEL}'"


def z1(eng):
    p, why = need(eng, "sizing")
    if p is None:
        return False, why
    runs = p.get("runs") or []
    probs, worst = [], 0.0
    if set(FEEDS) - {r.get("feed") for r in runs}:
        probs.append(f"feeds missing: {sorted(set(FEEDS) - {r.get('feed') for r in runs})}")
    for r in runs:
        tg, ach = r.get("targets") or {}, r.get("achieved") or {}
        if _num(r.get("dt_s")) != DT_DEFAULT_S:
            probs.append(f"{r.get('feed')}: simulated at {r.get('dt_s')} s, not the default step")
        keys = ["average_thrust_N", "burn_time_s", "pc_ignition_Pa"] + (["of_average"] if tg.get("of_average") else [])
        for k in keys:
            rel = _rel(ach.get(k), tg.get(k))
            worst = max(worst, rel if math.isfinite(rel) else math.inf)
            if not _le(rel, SIZING_TOL):
                probs.append(f"{r.get('feed')}: {k} {_num(ach.get(k)):.5g} vs target {_num(tg.get(k)):.5g} ({rel:.2%} > {SIZING_TOL:.0%})")
        if tg.get("grain_od_m") and _num(ach.get("grain_od_m")) != _num(tg.get("grain_od_m")):
            probs.append(f"{r.get('feed')}: grain OD {ach.get('grain_od_m')} vs given {tg.get('grain_od_m')}")
        prop = r.get("proposal") or {}
        want = ["grain", "throat_diameter_m", "eps"] + (["tank", "injector"] if r.get("feed") in TANK_FEEDS else [])
        miss = [k for k in want if not prop.get(k)]
        if miss:
            probs.append(f"{r.get('feed')}: proposal lacks {miss}")
    if not any((r.get("targets") or {}).get("of_average") for r in runs):
        probs.append("no run with an O/F target")
    if not any((r.get("targets") or {}).get("grain_od_m") for r in runs):
        probs.append("no run with a grain OD")
    if probs:
        return _fail(probs)
    return True, f"{len(runs)} runs: worst target error {worst:.3%} vs <= {SIZING_TOL:.0%}; OD as given"


def o1(eng):
    p, why = need(eng, "outputs")
    if p is None:
        return False, why
    probs = []
    miss = [k for k in OUTPUT_SERIES if k not in (p.get("series") or [])]
    if miss:
        probs.append(f"series missing: {miss}")
    miss = [k for k in SUMMARY_FIELDS if k not in (p.get("summary") or [])]
    if miss:
        probs.append(f"summary missing: {miss}")
    miss = [k for k in PEAK_FIELDS if k not in (p.get("peak_pc_instant") or [])]
    if miss:
        probs.append(f"peak-Pc instant missing: {miss}")
    miss = [k for k in EXPORT_HARDWARE if k not in (p.get("hardware") or [])]
    if miss:
        probs.append(f"export hardware fields missing: {miss}")
    if not p.get("of_shift"):
        probs.append("no O/F shift reported")
    if not p.get("warnings_list"):
        probs.append("no warnings list in the result")
    if not p.get("export_roundtrip_eng"):
        probs.append("the result does not export through the SOL-10 writers (.eng)")
    if probs:
        return _fail(probs)
    return True, f"{len(OUTPUT_SERIES)} series, summary, peak-Pc instant, O/F shift, warnings, export fields; .eng written"


def p1(eng):
    p, why = need(eng, "pipeline")
    if p is None:
        return False, why
    probs = []
    for k, what in (("pipeline_solved", "solved through the pipeline"), ("cli_solved", "solved by the CLI"),
                    ("stale_on_throat", "stale after a throat change"), ("stale_on_thermo", "stale after a thermo change"),
                    ("flight_depends", "a hybrid-motor flight depends on it")):
        if not p.get(k):
            probs.append(f"not {what}")
    routes = p.get("routes") or {}
    miss = [r for r in API_ROUTES if routes.get(r) != 200]
    if miss:
        probs.append(f"routes not answering 200: {miss}")
    if probs:
        return _fail(probs)
    return True, f"pipeline and CLI solve; stale on throat and thermo; flight depends; {len(API_ROUTES)} routes 200"


def l1(root: Path = ROOT):
    probs = []
    try:
        d = json.loads((root / "data" / "regression_laws.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"data/regression_laws.json unreadable: {exc}"
    recs = d.get("records") or []
    if len(recs) < 5:
        probs.append(f"{len(recs)} laws (need >= 5)")
    oxs = {r.get("oxidizer") for r in recs}
    if not {"GOX", "N2O"} <= oxs:
        probs.append(f"oxidizers {sorted(map(str, oxs))} (need GOX and N2O laws)")
    for r in recs:
        miss = [k for k in LAW_FIELDS if r.get(k) in (None, "", [], {})]
        if miss:
            probs.append(f"{r.get('id')}: missing {miss}")
            continue
        if not (0 < _num(r["gox_min_kg_m2s"]) < _num(r["gox_max_kg_m2s"])):
            probs.append(f"{r['id']}: tested range {r['gox_min_kg_m2s']}..{r['gox_max_kg_m2s']}")
        if len(str(r.get("source"))) < 40:
            probs.append(f"{r['id']}: source too short for a full citation")
    try:
        from rocketstudio.hybrid import regression as reg
        for r in recs[:3]:
            c = reg.law_curve(r["id"])
            if len(c.get("gox_kg_m2s") or []) < 20 or len(c.get("r_m_s") or []) != len(c["gox_kg_m2s"]):
                probs.append(f"{r['id']}: no curve over the tested range")
        try:
            reg.validate_law({"id": "x", "oxidizer": "N2O", "fuel": "HTPB", "a": 0.1, "n": 0.5, "units": "mm/s, g/cm2-s",
                              "gox_min_kg_m2s": 50.0, "gox_max_kg_m2s": 10.0, "conditions": "c", "source": "s" * 40})
            probs.append("a custom law with min > max range was accepted")
        except reg.RegressionError:
            pass
    except ImportError as exc:
        probs.append(f"rocketstudio.hybrid.regression not importable: {exc}")
    if probs:
        return _fail(probs)
    return True, f"{len(recs)} laws ({', '.join(sorted(map(str, oxs)))}) with ranges, conditions and sources; curves; custom laws validated"


def e1(eng, root: Path = ROOT, licences: Path | None = None, index: Path | None = None, logs: Path | None = None):
    probs = []
    req = (root / "engine" / "requirements.txt").read_text(encoding="utf-8")
    pin = re.search(r"^CoolProp==(\S+)", req, re.M)
    if not pin:
        return False, "CoolProp not pinned name==version in engine/requirements.txt"
    ver = pin.group(1)
    lic = (root / "docs" / "licences.md").read_text(encoding="utf-8")
    if not any(ln.startswith("| CoolProp") and ver in ln and "Bundled" in ln and "miniz" in ln for ln in lic.splitlines()):
        probs.append(f"docs/licences.md has no Bundled CoolProp {ver} row naming miniz")
    spec = (root / "app" / "sidecar" / "rocketstudio-sidecar.spec").read_text(encoding="utf-8")
    if "CoolProp" not in spec or not re.search(r"raise SystemExit\([^)]*CoolProp", spec):
        probs.append("the sidecar spec does not ship CoolProp or does not stop the build without it")
    probe = (root / "tools" / "packaging" / "probe_imports.py").read_text(encoding="utf-8")
    if "CoolProp" not in probe:
        probs.append("the packaging probe does not import CoolProp")
    lp = licences or root / "results" / "T2" / "logs" / "licences.json"
    try:
        lj = json.loads(lp.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        lj = {}
    rows = {str(r.get("name", "")).lower(): r for r in lj.get("rows") or []}
    row = rows.get("coolprop")
    if not row or str(row.get("version")) != ver:
        probs.append(f"the built sidecar does not bundle CoolProp {ver} (results/T2/logs/licences.json: "
                     f"{(row or {}).get('version')!r})")
    ip = index or root / "build" / "T2" / "licenses" / "licences_index.json"
    try:
        ij = json.loads(ip.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ij = {}
    ent = next((e for e in ij.get("entries") or [] if str(e.get("name", "")).lower() == "coolprop"), None)
    files = " ".join((ent or {}).get("files", []) + (ent or {}).get("extra_files", []) + (ent or {}).get("notices", []))
    if not ent:
        probs.append("About (licences_index.json) has no CoolProp entry")
    elif "miniz" not in files.lower():
        probs.append("About's CoolProp entry carries no miniz licence text")
    elif "header-only-notices" not in files.lower() or "mpl-2.0" not in files.lower():
        probs.append("About's CoolProp entry carries no notices for its header-only libraries (Eigen MPL-2.0, valijson BSD-2, ...)")
    # the built sidecar itself: CoolProp's binary with the C++ runtime it is linked to, none of its headers, GUI, plots or tests,
    # and the frozen exe solved a hybrid burn with it (--selfcheck, run_T2 -Stage sidecar)
    ld = logs or root / "results" / "T2" / "logs"
    def _load(name):
        try:
            return json.loads((ld / name).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
    bf = [str(f) for f in _load("bundle_files.json").get("files") or []]
    if "_internal/CoolProp/CoolProp.pyd" not in bf or not any(re.fullmatch(r"_internal/coolprop\.libs/msvcp140-\w+\.dll", f) for f in bf):
        probs.append("the built sidecar lacks CoolProp.pyd or its C++ runtime coolprop.libs/msvcp140-*.dll (bundle_files.json)")
    extra = [f for f in bf if re.match(r"_internal/CoolProp/(include|GUI|Plots|tests)/", f)]
    if extra:
        probs.append(f"the built sidecar ships {len(extra)} unused CoolProp files ({extra[0]}, ...)")
    hy = _load("selfcheck_frozen.json").get("hybrid") or {}
    if hy.get("ok") is not True or hy.get("coolprop") != ver:
        probs.append(f"the frozen sidecar did not solve a hybrid motor with CoolProp {ver} (selfcheck_frozen.json: "
                     f"{hy.get('error') or hy.get('coolprop') or 'not run'})")
    e = (eng or {}).get("env") or {}
    if e.get("CoolProp") != ver:
        probs.append(f"CoolProp installed {e.get('CoolProp')!r} in the engine venv, pinned {ver}")
    if e.get("CoolProp_build_venv") != ver:
        probs.append(f"CoolProp in the build venv {e.get('CoolProp_build_venv')!r}, pinned {ver}")
    if probs:
        return _fail(probs)
    return True, f"CoolProp {ver}: pinned, Bundled row with miniz, in both venvs, probe, spec (stops without it), bundle (solves a hybrid frozen) and About"


def f1(root: Path = ROOT):
    probs = []
    plan = (root / "PLAN.md").read_text(encoding="utf-8")
    m = re.search(r"### 8\.5 Hybrid.*?(?=\n### 8\.6)", plan, re.S)
    sec = m.group(0) if m else ""
    if "frozen at T19" not in sec:
        probs.append("PLAN 8.5 is not marked 'frozen at T19'")
    for k, v in PLAN_85_VALUES.items():
        if not re.search(rf"{re.escape(k)}[^|\n]*?{re.escape(v)}", sec, re.I) and not re.search(
                rf"{re.escape(k)}.{{0,120}}?{re.escape(v)}", sec, re.I | re.S):
            probs.append(f"PLAN 8.5 does not give '{k}' as {v}")
    adr = sorted((root / "docs" / "adr").glob("ADR-019-*.md"))
    if not adr:
        probs.append("docs/adr/ADR-019-*.md missing")
    else:
        t = adr[0].read_text(encoding="utf-8")
        if not re.search(r"^Status:\s*Accepted", t, re.M):
            probs.append("ADR-019 is not Accepted")
        if "frozen at T19" not in t:
            probs.append("ADR-019 does not record the T19 freeze of PLAN 8.5")
    if probs:
        return _fail(probs)
    return True, "PLAN 8.5 frozen at T19 with the values checked here; ADR-019 Accepted"


THIRD_PARTY_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".xlsx", ".xls", ".mat", ".h5", ".nc")


def x1(root: Path = ROOT):
    probs = []
    for cid in CASES:
        d = root / "validation" / "cases" / cid
        if not (d / "case.yaml").is_file() or not (d / "source.md").is_file():
            probs.append(f"{cid}: case.yaml or source.md missing")
            continue
        try:
            case = json.loads((d / "case.yaml").read_text(encoding="utf-8"))
        except ValueError:
            probs.append(f"{cid}: case.yaml is not JSON (JSON is YAML 1.2)")
            continue
        src = (d / "source.md").read_text(encoding="utf-8")
        if not case.get("tolerance"):
            probs.append(f"{cid}: no tolerance in case.yaml")
        if cid in EXTERNAL_CASES:
            for k in ("Citation:", "Table or figure:", "How the numbers were read:"):
                if k not in src:
                    probs.append(f"{cid}: source.md has no '{k}' line")
        if cid in DIGITISED_CASES:
            if "Digitisation method:" not in src or "Read error:" not in src:
                probs.append(f"{cid}: digitised figure without its method and read error")
            if case.get("reference_status") != "digitised":
                probs.append(f"{cid}: reference not digitised yet (status {case.get('reference_status')!r})")
        for f in d.iterdir():
            if f.suffix.lower() in THIRD_PARTY_SUFFIXES or f.name not in ("case.yaml", "source.md"):
                probs.append(f"{cid}: file {f.name} (only our own case.yaml and source.md belong here)")
    for f in (root / "data" / "hybrid").rglob("*") if (root / "data" / "hybrid").is_dir() else []:
        if f.is_file() and f.suffix.lower() in THIRD_PARTY_SUFFIXES:
            probs.append(f"data/hybrid: third-party file {f.name}")
    if probs:
        return _fail(probs)
    return True, f"{len(CASES)} cases with citation, table/figure, reading method; digitised ones with method and read error"


def a1(gold):
    if not gold:
        return False, f"results/T19/golden.json not measured ({RUN_HINT})"
    if not counts(gold, SOURCE):
        return False, f"golden run from {gold.get('source')!r}"
    cases = {c.get("id"): c for c in gold.get("cases") or []}
    probs = []
    for cid in CASES:
        c = cases.get(cid)
        if not c:
            probs.append(f"{cid} not run")
        elif c.get("reference", {}).get("status") != "pass" or c.get("golden", {}).get("status") not in ("pass", "seeded"):
            probs.append(f"{cid}: reference {c.get('reference', {}).get('status')}, golden {c.get('golden', {}).get('status')}")
    if probs:
        return _fail(probs)
    return True, f"{len(CASES)} V-HYB cases passed their reference and golden comparisons"


def k1(root: Path = ROOT):
    import ast
    files = sorted((root / "engine" / "rocketstudio" / "hybrid").glob("*.py"))
    files += [root / "engine" / "rocketstudio" / "api" / "t19.py"]
    files += sorted((root / "tools" / "t19").glob("*.py"))
    probs, n = [], 0
    for f in files:
        if not f.is_file():
            if f.name == "t19.py":
                probs.append("engine/rocketstudio/api/t19.py missing")
            continue
        n += 1
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for nm in names:
                if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES):
                    probs.append(f"{f.relative_to(root).as_posix()} imports {nm}")
    if n < 5:
        probs.append(f"only {n} files scanned")
    if probs:
        return _fail(probs)
    return True, f"{n} files (hybrid package, api/t19.py, tools/t19): no network module imported"


def q1(root: Path = ROOT):
    probs = []
    t6 = (root / "tools" / "run_T6.ps1").read_text(encoding="utf-8")
    m = re.search(r"function Stage-T2Measure \{(.*?)\n\}\n", t6, re.S)
    body = m.group(1) if m else ""
    if not re.search(r"Get-NetAdapter -Physical[^\n]*Status -in @\('Up', 'Disconnected'\)", body):
        probs.append("run_T6.ps1 t2measure no longer switches off every enabled physical adapter (Up or Disconnected)")
    if not re.search(r"if \(\$left -gt 0\)\s*\{.{0,400}?Fail", body, re.S):
        probs.append("run_T6.ps1 t2measure does not stop when a default route is left")
    p19 = root / "tools" / "run_T19.ps1"
    t19 = p19.read_text(encoding="utf-8") if p19.is_file() else ""
    if not t19:
        probs.append("tools/run_T19.ps1 missing")
    km = re.search(r"\$KnownFailures\s*=\s*@\{([^}]*)\}", t19)
    pairs = dict(re.findall(r"'(verify_T\d+)'\s*=\s*@\(([^)]*)\)", km.group(1))) if km else {}
    got = {k: sorted(re.findall(r"'(\w+)'", v)) for k, v in pairs.items()}
    if got != KNOWN_FAILURES:
        probs.append(f"run_T19.ps1 known failures {got} (must be exactly {KNOWN_FAILURES})")
    if "known_failures.json" not in t19:
        probs.append("run_T19.ps1 does not write logs/known_failures.json")
    env = re.search(r"function Stage-Env \{(.*?)\n\}\n", t19, re.S)
    if not env or not re.search(r"run_T2\.ps1'\s*@\('-Stage',\s*'venv'\)", env.group(1)):
        probs.append("run_T19.ps1's env stage does not refresh the build venv (run_T2 -Stage venv)")
    if "$env:ROCKETSTUDIO_TC_BUNDLE = 'required'" not in t19 or "'tcbundle'  = { Stage-TcBundle }" not in t19:
        probs.append("run_T19.ps1 can build an installer without T18's ThrustCurve.org snapshot (tcbundle stage, ROCKETSTUDIO_TC_BUNDLE)")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    # Not the .log files: they are the raw output of the build tools (Tauri names the installer it writes), which verify_T0 C4 leaves out too
    out = root / "results" / "T19"
    if app and out.is_dir():
        for f in out.rglob("*"):
            if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl"):
                try:
                    if app in f.read_text(encoding="utf-8", errors="replace"):
                        probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
                except OSError:
                    pass
    if probs:
        return _fail(probs)
    return True, "build venv refreshed; t2measure fix kept; run_T19 accepts only FR-T15-01, FR-T17-01 and FR-T19-02 and ships the ThrustCurve.org snapshot; APP_NAME not in results/T19 (raw .log files aside)"


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, ROCKET_REQUIRE_COOLPROP="1", PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def u1():
    import importlib.util
    if importlib.util.find_spec("CoolProp") is None:
        return False, "CoolProp not importable in this Python (verify_T19.ps1 uses D:\\rocket\\venv; run_T19.ps1 -Stage env)"
    try:
        import CoolProp
        if "stub" in str(getattr(CoolProp, "__version__", "")).lower():
            return False, "CoolProp is the cloud stub"
    except Exception as exc:  # noqa: BLE001
        return False, f"CoolProp import failed: {exc}"
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_hybrid_*.py"))
    if len(tests) < 5:
        return False, f"only {len(tests)} T19 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t19/test_verify_T19.py")], "t19")
    return code == 0 and _no_skips(tail), tail


def t1(eng, gold):
    probs = []
    for what, d in (("engine.json", eng), ("golden.json", gold)):
        if not d:
            probs.append(f"{what} not measured")
        elif not counts(d, SOURCE):
            probs.append(f"{what} from {d.get('source')!r} (only {SOURCE!r} counts)")
    if probs:
        return _fail(probs)
    return True, f"engine.json and golden.json measured on the laptop or GitHub's Windows machine: {eng.get('source')}, {gold.get('source')}"


def h2(m):
    from run_T19 import code_hash
    if not m:
        return False, f"results/T19/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, gold, m):
    return [
        ("R1 closed-form single-port regression (<= 0.5 %)", lambda: r1(eng)),
        ("M1 mass conservation on every feed (<= 0.1 %)", lambda: m1(eng)),
        ("N1 N2O properties: CoolProp vs NIST WebBook (<= 0.1 %)", lambda: n1(eng)),
        ("D1 Dyer vs published N2O injector data (<= 10 % per point)", lambda: d1(eng)),
        ("S1 SPI and HEM alongside Dyer", lambda: s1(eng)),
        ("B1 blowdown vs a published test: tank pressure and burn time (<= 10 %)", lambda: b1(eng)),
        ("V1 vapour phase after liquid run-out", lambda: v1(eng)),
        ("W1 out-of-range flux warning", lambda: w1(eng)),
        ("G1 CEA grid interpolation vs direct CEA (<= 0.2 %)", lambda: g1(eng)),
        ("C1 time-step convergence 1 ms vs 0.25 ms (<= 0.1 %)", lambda: c1(eng)),
        ("H1 HYB-09 hazard flags raised and cleared", lambda: h1(eng)),
        ("Z1 sizing round trip (<= 2 %)", lambda: z1(eng)),
        ("O1 outputs and export fields (HYB-05)", lambda: o1(eng)),
        ("P1 pipeline, stale graph, CLI, API", lambda: p1(eng)),
        ("L1 regression law library (HYB-03, RQ15)", l1),
        ("E1 CoolProp packaging and licences", lambda: e1(eng)),
        ("F1 PLAN 8.5 frozen at T19, ADR-019", f1),
        ("X1 validation cases: citations, reading method, no third-party files", x1),
        ("A1 V-HYB cases in the golden harness", lambda: a1(gold)),
        ("K1 no network module in the hybrid code", k1),
        ("Q1 carry-overs: build venv, t2measure, known failures, APP_NAME", q1),
        ("U1 T19 unit tests (CoolProp required)", u1),
        ("T1 only laptop measurements count", lambda: t1(eng, gold)),
        ("H2 results current", lambda: h2(m)),
    ]


def main() -> int:
    eng, gold, m = load("engine.json"), load("golden.json"), load("metrics.json")
    ok_all = True
    for label, fn in checks(eng, gold, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T19: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
