"""verify_T9: Solid Motor pages and nozzle designer (PLAN 11.0 rule 4; T9 "Checks first"; PLAN 8.4,
8.11, 8.13; UI_SPEC 5.4, 5.6, 10, 11).

Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Run with the engine venv's Python (tools/verify_T9.ps1). Reads what tools/run_T9.py measured on the
laptop (results/T9/engine.json, source "laptop": engine venv with scikit-fmm and NASA CEA) and what
tools/t9/e2e_T9.cjs measured in the installed app (results/T9/ui/e2e.json, source "webview2"), and
runs the data checks and the unit tests itself. Cloud dry runs carry other source names and never
count. Thresholds are written here before any T9 code is tuned and are never loosened.

Engine checks
  N1  Rao bell (NOZ-01, T9 prompt: <= 1 %): for every node of the published table (Sutton and
      Biblarz, Rocket Propulsion Elements, 7th ed., Table 3-4: area ratios 10, 25, 50; 80 % and
      60 % bells) the generated contour's length, and its wall angles measured on the contour at
      the inflection point and at the exit, are within 1 % of the printed values; the 15 degree
      cone lengths of the same table within 1 %. One printed value is reported but not counted,
      decided here before any contour code exists: the 60 % length at area ratio 25 is printed
      9.96, while the same table's own definition (60 % of its cone length 14.93) gives 8.96.
  N2  conical nozzle and dimensions (NOZ-01, NOZ-02): the correction factor of a 15 degree cone is
      0.9829 (same table) within 0.01 %; for >= 3 half angles the divergent length equals
      [rt (sqrt(eps) - 1) + Rd (sec a - 1)] / tan a within 1e-9; throat, exit, length, area ratio
      and both throat radii of curvature are reported; the wall is continuous in position (1e-9 m)
      and in slope (1e-6 rad) at every joint
  N3  quasi-1D Mach (UX-N2): area ratio and pressure ratio against the printed isentropic tables
      of NACA Report 1135 (gamma 1.4; M 1.5, 2, 3, 4) within 0.1 %; Mach from area ratio inverts
      the relation to 1e-9 on both branches
  S1  one separation implementation (T8 carry-over): ballistics and the nozzle module call the
      same function object; for >= 4 motors (at least one flagged, one not) the Nozzle result's
      Summerfield flag at the motor's ambient pressure equals the motor's own flag; Schmucker's
      (1.88 M - 1)^-0.64 reproduced to 1e-12; both rows labelled screening and ESTIMATE
  A1  altitude curve (NOZ-04): thrust(h) = F_vac - p_a(h) A_e with U.S. Standard Atmosphere 1976
      pressures at 0, 5, 11 and 20 km geometric altitude (101325, 54048, 22700, 5529.3 Pa) within 0.1 %; Isp = F /
      (mdot g0) to 1e-9; the screening rows cover sea level and every chosen altitude
  D1  nozzle DXF (NOZ-05, T9 prompt: <= 1e-6 m): the exported contour, re-read with our reader,
      equals the contour within 1e-6 m for a conical and a bell nozzle; the preview shown is the
      same entity list that is written (same hash), with units and point count
  D2  motor drawings (UX-SM6): section and port drawings re-read within 1e-6 m; title block
      fields present
  C1  burnback contours (SOL-03, T8 carry-over): stored by the solver for every segment with a
      port; BATES fronts are circles of radius r0 + w within 1e-9 m; fronts taken from the map lie
      within 0.75 cell of the analytic front; building the Burnback view makes 0 fast-marching calls
  J1  job kinds (T8 carry-over): solid.simulate and solid.size through the sidecar's job system:
      each finishes and stores its result; cancel reaches "cancelled" within 200 ms (worst of >= 5
      each) with nothing stored (project result and run store unchanged)
  G1  shared geometry and stale graph: the nozzle throat is one project input; changing it marks
      the solid motor, the Nozzle module and the Propellants loss inputs stale; undo clears it
  E1  honest labels (T8 carry-over): every motor and nozzle view names its thermo source and
      carries ESTIMATE; burn-rate ranges, erosive screening and retention screening marked
      verified: false arrive in the view as not verified, never as verified
  X1  exports from the page routes: .eng, .rse, .csv, both motor .dxf and the nozzle .dxf are the
      engine's own text (byte-identical to rocketstudio.solid.export / rocketstudio.nozzle.export)
  A2  validation cases V-NOZ-* ran in the golden harness and passed (cases in verify_all)
UI checks (installed app, WebView2)
  U1  UX-SM1, SM2, SM3, SM4, SM6, UX-N1, N2, N3 each have >= 1 assertion and none failed
  S2  screenshots: Define, Review, Burnback, Drawings, Nozzle Contour, Nozzle Export in Dark and
      Light at 1536x864 (12 files), 0 console errors, no horizontal overflow, 0 external requests
  P1  burnback animation >= 30 fps (worst of >= 3 runs of >= 3 s) on the Intel UHD 620, with 0
      fast-marching calls while it plays
  P2  UX-PF1 / UX-P6: page switch during a running solid job < 150 ms (worst of >= 6); a typed
      dimension updates the live cross-section preview in < 50 ms (worst of >= 5); UI cancel of
      solid.simulate and solid.size <= 200 ms
  T1  stale test in the UI (T9 prompt): change the throat -> Review shows Stale, the Nozzle page
      and the Propellants loss inputs follow; solving again clears it
  L1  Propellants page, installed app (left open in T8): the project's loss inputs are shown
      read-only and the page keeps no copy
  B1  badges in the UI: ESTIMATE on the motor KPIs with the thermo source named; a "not checked at
      source" badge with a credibility popover on each verified: false item
Code checks
  K1  pages are built from pageFrame and the shared components; line plots through the uPlot
      component; 0 colour literals outside tokens.css; no fetch outside api.js; the pages compute
      no engine numbers (no burn-rate, Kn or thrust arithmetic in the page code)
  O1  open data issues stay open and visible: docs/open_data_issues.md lists them, and the data
      files still carry verified: false for each
  R1  ADR-009 (nozzle DXF: own writer or ezdxf) decided, licence row consistent with it, sidecar
      spec consistent with it
  T2  T9 unit tests (test_nozzle_*.py, test_solid_contours.py, test_api_t9_*.py,
      tools/t9/test_verify_T9.py): 0 failed, 0 skipped
  H1  results current: results/T9/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T9: PASS" only if all pass.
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
OUT = ROOT / "results" / "T9"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (T9 prompt, PLAN 8.4, 8.11, UI_SPEC 10; never loosened, PLAN 11.0 rule 4)
RAO_TOL = 0.01                   # T9 prompt: bell length/angles vs the published table <= 1 %
LAMBDA_15 = 0.9829               # Sutton Table 3-4, 15 degree cone
LAMBDA_TOL = 1e-4
CONE_FORMULA_TOL = 1e-9
JOINT_POS_M, JOINT_SLOPE_RAD = 1e-9, 1e-6
ISENTROPIC_TOL = 1e-3            # NACA 1135 tables are printed to 4 figures
INVERSE_TOL = 1e-9
SCHMUCKER_TOL = 1e-12
SEP_MOTORS_MIN = 4
ALT_TOL = 1e-3
US76_PA = {0.0: 101325.0, 5000.0: 54048.0, 11000.0: 22700.0, 20000.0: 5529.3}   # U.S. Standard Atmosphere 1976, Table I (geometric altitude)
DXF_TOL_M = 1e-6                 # T9 prompt
CIRCLE_TOL_M = 1e-9
MAP_FRONT_CELLS = 0.75
CANCEL_MS = 200.0                # T8 carry-over
CANCEL_SAMPLES_MIN = 5
FPS_MIN = 30.0                   # T9 prompt, UI_SPEC 10
FPS_RUNS_MIN, FPS_RUN_S = 3, 3.0
PAGE_SWITCH_MS = 150.0           # PLAN 8.11
PREVIEW_MS = 50.0                # PLAN 8.11
SWITCH_SAMPLES_MIN, PREVIEW_SAMPLES_MIN = 6, 5
ENGINE_SOURCE = "laptop"
UI_SOURCE = "webview2"
UX_IDS = ("UX-SM1", "UX-SM2", "UX-SM3", "UX-SM4", "UX-SM6", "UX-N1", "UX-N2", "UX-N3")
SHOTS = [(p, t, th) for p, t in (("solid", "Define"), ("solid", "Review"), ("solid", "Burnback"), ("solid", "Drawings"),
                                 ("nozzle", "Contour"), ("nozzle", "Export")) for th in ("dark", "light")]
# The published table (N1). Lengths in throat radii; angles in degrees (inflection / exit).
RAO_TABLE = {
    "source": "G. P. Sutton and O. Biblarz, Rocket Propulsion Elements, 7th ed., Wiley 2001, Table 3-4 "
              "'Data on Several Bell-Shaped Nozzles'",
    "cone_length": {10: 8.07, 25: 14.93, 50: 22.66},
    "rows": [
        {"fraction": 0.8, "eps": 10, "length": 6.45, "theta_n": 25.0, "theta_e": 10.0, "lambda": 0.985},
        {"fraction": 0.8, "eps": 25, "length": 11.94, "theta_n": 30.0, "theta_e": 8.0, "lambda": 0.987},
        {"fraction": 0.8, "eps": 50, "length": 18.12, "theta_n": 32.0, "theta_e": 7.5, "lambda": 0.988},
        {"fraction": 0.6, "eps": 10, "length": 4.84, "theta_n": 32.5, "theta_e": 17.0, "lambda": 0.961},
        {"fraction": 0.6, "eps": 25, "length": 9.96, "theta_n": 36.0, "theta_e": 14.0, "lambda": 0.968},
        {"fraction": 0.6, "eps": 50, "length": 13.59, "theta_n": 39.0, "theta_e": 18.0, "lambda": 0.974},
    ],
    # decided before any contour code: not counted, with the reason (see the module text, N1)
    "not_counted": [{"fraction": 0.6, "eps": 25, "quantity": "length", "printed": 9.96,
                     "reason": "inconsistent with the same table: 60 % of its cone length 14.93 is 8.96"}],
}
NACA_1135 = [("area", 1.5, 1.176), ("area", 2.0, 1.688), ("area", 3.0, 4.235), ("area", 4.0, 10.72),
             ("pressure", 2.0, 0.1278), ("pressure", 3.0, 0.02722)]
OPEN_ISSUES = ("KNSB", "KNDX", "sigma_p", "Mukunda", "Shigley", "Landsbaum", "Rao")
RUN_HINT = "laptop: tools\\run_T9.ps1 -Stage all"


def load(rel: str):
    p = OUT / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(d, source: str, what: str):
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


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v <= tol


def _lt(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v < tol


def _rel(ours, ref) -> float:
    a, b = _num(ours), _num(ref)
    return abs(a - b) / abs(b) if math.isfinite(a) and math.isfinite(b) and b != 0 else math.nan


# ----------------------------------------------------------------------------- engine checks

def n1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "Rao bell")
    if not ok:
        return False, why
    r = eng.get("rao") or {}
    got = {(round(_num(x.get("fraction")), 3), int(_num(x.get("eps")) if math.isfinite(_num(x.get("eps"))) else -1)): x
           for x in r.get("rows") or []}
    skip = {(n["fraction"], n["eps"], n["quantity"]) for n in RAO_TABLE["not_counted"]}
    probs, worst, n = [], 0.0, 0
    for row in RAO_TABLE["rows"]:
        g = got.get((row["fraction"], row["eps"]))
        if g is None:
            probs.append(f"{row['fraction']:.0%} eps {row['eps']}: not measured")
            continue
        for q, key in (("length", "length_over_rt"), ("theta_n", "theta_n_deg"), ("theta_e", "theta_e_deg")):
            if (row["fraction"], row["eps"], q) in skip:
                continue
            e = _rel(g.get(key), row[q])
            n += 1
            if not _le(e, RAO_TOL):
                probs.append(f"{row['fraction']:.0%} eps {row['eps']} {q}: ours {g.get(key)} vs printed {row[q]} ({e:.2%})")
            elif e > worst:
                worst = e
        if g.get("angles_measured_on") != "contour":
            probs.append(f"{row['fraction']:.0%} eps {row['eps']}: angles must be measured on the generated contour")
    cones = {int(_num(c.get("eps")) if math.isfinite(_num(c.get("eps"))) else -1): c for c in r.get("cone") or []}
    for eps, L in RAO_TABLE["cone_length"].items():
        e = _rel((cones.get(eps) or {}).get("length_over_rt"), L)
        n += 1
        if not _le(e, RAO_TOL):
            probs.append(f"15 degree cone eps {eps}: {e:.2%}" if math.isfinite(e) else f"15 degree cone eps {eps}: not measured")
        elif e > worst:
            worst = e
    if probs:
        return False, "; ".join(probs[:4])
    nc = RAO_TABLE["not_counted"][0]
    rep = got[(nc["fraction"], nc["eps"])].get("length_over_rt")
    return True, (f"{n} values vs Sutton Table 3-4, worst {worst:.2%} of {RAO_TOL:.0%} allowed; not counted: 60 % length at eps 25 "
                  f"printed {nc['printed']}, ours {_num(rep):.2f} (the table's own definition gives 8.96)")


def n2(eng):
    ok, why = need(eng, ENGINE_SOURCE, "conical nozzle")
    if not ok:
        return False, why
    c = eng.get("conical") or {}
    probs = []
    e = _rel(c.get("lambda_15deg"), LAMBDA_15)
    if not _le(e, LAMBDA_TOL):
        probs.append(f"correction factor of a 15 degree cone {c.get('lambda_15deg')} vs {LAMBDA_15}")
    rows = c.get("rows") or []
    if len({round(_num(x.get("half_angle_deg")), 3) for x in rows}) < 3:
        probs.append(f"{len(rows)} half angles (need >= 3)")
    for x in rows:
        if not _le(x.get("length_rel"), CONE_FORMULA_TOL):
            probs.append(f"{x.get('half_angle_deg')} deg: length differs from the formula by {x.get('length_rel')}")
        if not (_le(x.get("joint_position_m"), JOINT_POS_M) and _le(x.get("joint_slope_rad"), JOINT_SLOPE_RAD)):
            probs.append(f"{x.get('half_angle_deg')} deg: wall not continuous ({x.get('joint_position_m')} m, {x.get('joint_slope_rad')} rad)")
    b = c.get("bell_joints") or {}
    if not (_le(b.get("joint_position_m"), JOINT_POS_M) and _le(b.get("joint_slope_rad"), JOINT_SLOPE_RAD)):
        probs.append(f"bell wall not continuous: {b}")
    dims = c.get("dimensions") or {}
    for k in ("throat_diameter_m", "exit_diameter_m", "length_m", "area_ratio", "upstream_radius_m", "downstream_radius_m"):
        if not _num(dims.get(k)) > 0:
            probs.append(f"NOZ-02 dimension missing: {k}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"lambda(15 deg) {_num(c['lambda_15deg']):.4f} vs {LAMBDA_15}; {len(rows)} cones match the length formula to "
                  f"{max(_num(x['length_rel']) for x in rows):.1e}; joints continuous; NOZ-02 dimensions reported")


def n3(eng):
    ok, why = need(eng, ENGINE_SOURCE, "quasi-1D Mach")
    if not ok:
        return False, why
    q = eng.get("quasi1d") or {}
    got = {(x.get("quantity"), round(_num(x.get("mach")), 3)): x for x in q.get("rows") or []}
    probs, worst = [], 0.0
    for quantity, mach, table in NACA_1135:
        g = got.get((quantity, mach))
        e = _rel((g or {}).get("ours"), table)
        if not _le(e, ISENTROPIC_TOL):
            probs.append(f"{quantity} at M {mach}: ours {(g or {}).get('ours')} vs printed {table}")
        else:
            worst = max(worst, e)
    for branch in ("subsonic", "supersonic"):
        if not _le((q.get("inverse") or {}).get(branch), INVERSE_TOL):
            probs.append(f"Mach from area ratio, {branch} branch: {(q.get('inverse') or {}).get(branch)}")
    if not (q.get("profile") or {}).get("throat_mach_is_one"):
        probs.append("the axis profile does not pass through Mach 1 at the throat")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{len(NACA_1135)} printed values (NACA Report 1135, gamma 1.4), worst {worst:.3%} of {ISENTROPIC_TOL:.1%}; inverse to 1e-9 on both branches"


def s1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "separation screening")
    if not ok:
        return False, why
    s = eng.get("separation") or {}
    probs = []
    if s.get("same_function") is not True:
        probs.append("ballistics and the nozzle module do not call the same separation function")
    motors = s.get("motors") or []
    if len(motors) < SEP_MOTORS_MIN:
        probs.append(f"{len(motors)} motors (need >= {SEP_MOTORS_MIN})")
    flags = {bool(m.get("motor_flag")) for m in motors}
    if flags != {True, False}:
        probs.append("need at least one motor that is flagged and one that is not")
    for m in motors:
        if m.get("motor_flag") is not m.get("nozzle_flag") or not isinstance(m.get("motor_flag"), bool):
            probs.append(f"{m.get('name')}: motor flag {m.get('motor_flag')} vs Nozzle page {m.get('nozzle_flag')}")
    for x in s.get("schmucker") or [{}]:
        m_ = _num(x.get("mach"))
        want = (1.88 * m_ - 1.0) ** -0.64 if m_ > 0.6 else math.nan
        if not abs(_num(x.get("ours")) - want) <= SCHMUCKER_TOL:
            probs.append(f"Schmucker at M {x.get('mach')}: {x.get('ours')} vs {want}")
    if len(s.get("schmucker") or []) < 3:
        probs.append("Schmucker ratio at < 3 Mach numbers")
    lab = s.get("labels") or {}
    for crit in ("summerfield", "schmucker"):
        if (lab.get(crit) or {}).get("badge") != "ESTIMATE" or "screening" not in str((lab.get(crit) or {}).get("label", "")).lower():
            probs.append(f"{crit} row not labelled screening / ESTIMATE")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"one function ({s.get('function')}); {len(motors)} motors agree with the motor's own flag "
                  f"({sum(bool(m['motor_flag']) for m in motors)} flagged); Schmucker to 1e-12; both rows screening, ESTIMATE")


def a1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "altitude curve")
    if not ok:
        return False, why
    a = eng.get("altitude") or {}
    got = {round(_num(x.get("altitude_m")), 1): x for x in a.get("rows") or []}
    probs, worst = [], 0.0
    for h, pa in US76_PA.items():
        g = got.get(h) or {}
        e1, e2 = _rel(g.get("pa_Pa"), pa), _rel(g.get("thrust_N"), _num(a.get("thrust_vac_N")) - pa * _num(a.get("exit_area_m2")))
        if not (_le(e1, ALT_TOL) and _le(e2, ALT_TOL)):
            probs.append(f"{h / 1000:g} km: pressure {e1:.2%}, thrust {e2:.2%}")
        else:
            worst = max(worst, e1, e2)
    if not _le(a.get("isp_identity_rel"), 1e-9):
        probs.append(f"Isp = F / (mdot g0): {a.get('isp_identity_rel')}")
    sc = a.get("screening_altitudes_m") or []
    if 0.0 not in [round(_num(x), 3) for x in sc] or not set(round(_num(x), 3) for x in a.get("chosen_altitudes_m") or [None]) <= set(round(_num(x), 3) for x in sc):
        probs.append(f"screening rows {sc} do not cover sea level and the chosen altitudes {a.get('chosen_altitudes_m')}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"thrust and pressure at 0, 5, 11, 20 km within {worst:.3%} of {ALT_TOL:.1%} (U.S. Standard Atmosphere 1976); Isp identity; screening at {len(sc)} altitudes"


def d1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "nozzle DXF")
    if not ok:
        return False, why
    d = eng.get("dxf") or {}
    rows = d.get("nozzle") or []
    probs = []
    if {r.get("type") for r in rows} < {"conical", "bell"}:
        probs.append("need a conical and a bell export")
    for r in rows:
        if not _le(r.get("max_deviation_m"), DXF_TOL_M):
            probs.append(f"{r.get('type')}: re-read differs by {r.get('max_deviation_m')} m")
        if not (int(_num(r.get("points")) if math.isfinite(_num(r.get("points"))) else 0) >= 20 and r.get("points") == r.get("points_reread")):
            probs.append(f"{r.get('type')}: {r.get('points')} points written, {r.get('points_reread')} re-read")
        if r.get("preview_hash") != r.get("file_hash") or not r.get("preview_hash"):
            probs.append(f"{r.get('type')}: the preview is not the exported entity list")
        if r.get("units") != "mm":
            probs.append(f"{r.get('type')}: units {r.get('units')!r}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, ("; ".join(f"{r['type']} {r['points']} points, {_num(r['max_deviation_m']):.1e} m" for r in rows)
                  + f" vs <= {DXF_TOL_M:g} m; preview = file; units mm")


def d2(eng):
    ok, why = need(eng, ENGINE_SOURCE, "motor drawings")
    if not ok:
        return False, why
    m = (eng.get("dxf") or {}).get("motor") or {}
    probs = [f"{k}: {m.get(k)} m" for k in ("section_max_deviation_m", "port_max_deviation_m") if not _le(m.get(k), DXF_TOL_M)]
    tb = m.get("title_block") or {}
    for k in ("project", "drawing", "scale", "units", "date", "revision", "state", "app"):
        if not str(tb.get(k, "")).strip():
            probs.append(f"title block has no {k}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"section {_num(m['section_max_deviation_m']):.1e} m, port {_num(m['port_max_deviation_m']):.1e} m vs <= {DXF_TOL_M:g} m; "
                  "title block complete")


def c1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "burnback contours")
    if not ok:
        return False, why
    c = eng.get("contours") or {}
    probs = []
    rows = c.get("motors") or []
    if len(rows) < 3:
        probs.append(f"{len(rows)} motors (need >= 3)")
    for r in rows:
        if r.get("stored_in_result") is not True or not int(_num(r.get("levels")) if math.isfinite(_num(r.get("levels"))) else 0) >= 8:
            probs.append(f"{r.get('name')}: contours not stored by the solver ({r.get('levels')} levels)")
        if r.get("segments_with_port") != r.get("segments_with_contours"):
            probs.append(f"{r.get('name')}: {r.get('segments_with_contours')} of {r.get('segments_with_port')} segments have contours")
    if not _le(c.get("bates_circle_error_m"), CIRCLE_TOL_M):
        probs.append(f"BATES fronts differ from r0 + w by {c.get('bates_circle_error_m')} m")
    if not _le(c.get("map_front_error_cells"), MAP_FRONT_CELLS):
        probs.append(f"map fronts differ from the analytic front by {c.get('map_front_error_cells')} cells")
    if c.get("map_backend") != "scikit-fmm":
        probs.append(f"map fronts measured with {c.get('map_backend')!r} (the shipped path is scikit-fmm)")
    if c.get("fmm_calls_in_view") != 0:
        probs.append(f"building the Burnback view made {c.get('fmm_calls_in_view')} fast-marching calls")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"{len(rows)} motors, fronts stored by the solver; BATES circles to {_num(c['bates_circle_error_m']):.1e} m; map fronts "
                  f"within {_num(c['map_front_error_cells']):.2f} cell of {MAP_FRONT_CELLS}; 0 fast-marching calls in the view")


def j1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "job kinds")
    if not ok:
        return False, why
    j = eng.get("jobs") or {}
    probs, parts = [], []
    for kind in ("solid.simulate", "solid.size"):
        k = j.get(kind) or {}
        done = k.get("finished") or {}
        if not (done.get("state") == "done" and done.get("result_stored") is True and int(_num(done.get("progress_events")) if math.isfinite(_num(done.get("progress_events"))) else 0) >= 2):
            probs.append(f"{kind}: run to the end gave {done}")
        ms = [x for x in k.get("cancel_ms") or [] if isinstance(x, (int, float))]
        if len(ms) < CANCEL_SAMPLES_MIN:
            probs.append(f"{kind}: {len(ms)} cancel samples (need >= {CANCEL_SAMPLES_MIN})")
            continue
        if not max(ms) <= CANCEL_MS:
            probs.append(f"{kind}: cancel worst {max(ms):.0f} ms > {CANCEL_MS:g} ms")
        if k.get("ended") != "cancelled" or k.get("result_stored") is not False or k.get("runs_added") != 0:
            probs.append(f"{kind}: ended {k.get('ended')!r}, result stored {k.get('result_stored')}, run-store rows added {k.get('runs_added')}")
        parts.append(f"{kind} worst {max(ms):.0f} ms of {len(ms)}")
    if j.get("through") != "sidecar job system":
        probs.append(f"measured through {j.get('through')!r}, not the sidecar's job system")
    if probs:
        return False, "; ".join(probs[:3])
    return True, "; ".join(parts) + f" vs <= {CANCEL_MS:g} ms; nothing stored after a cancel; both finish and store"


def g1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "shared geometry")
    if not ok:
        return False, why
    g = eng.get("stale") or {}
    want_before = {"solid": "solved", "nozzle": "solved"}
    want_after = {"solid": "stale", "nozzle": "stale"}
    probs = []
    if {k: (g.get("before") or {}).get(k) for k in want_before} != want_before:
        probs.append(f"before: {g.get('before')}")
    for how in ("after_throat_on_solid", "after_throat_on_nozzle_page"):
        a = g.get(how) or {}
        if {k: a.get(k) for k in want_after} != want_after or a.get("loss_inputs_stale") is not True:
            probs.append(f"{how}: {a}")
    if {k: (g.get("after_undo") or {}).get(k) for k in want_before} != want_before:
        probs.append(f"after undo: {g.get('after_undo')}")
    if g.get("one_input") is not True:
        probs.append("the throat is stored in more than one place in the project inputs")
    if probs:
        return False, "; ".join(probs[:3])
    return True, "throat is one project input; a change from either page marks solid, nozzle and the loss inputs stale; undo clears it"


def rates_closed(text: str) -> bool:
    """Rows 1 and 2 of docs/open_data_issues.md are closed: both burn-rate tables were compared with their source (T32a)."""
    return all(re.search(rf"^\| {n} \|[^|]*\*\*closed \d{{4}}-\d\d-\d\d \(T\w+\)\*\*", text, re.M) for n in (1, 2))


def e1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "labels")
    if not ok:
        return False, why
    v = eng.get("view") or {}
    probs = []
    for name in ("review", "burnback", "nozzle"):
        x = v.get(name) or {}
        if x.get("badge") != "ESTIMATE" or len(str(x.get("thermo_source", ""))) < 8:
            probs.append(f"{name} view: badge {x.get('badge')!r}, thermo source {str(x.get('thermo_source'))[:40]!r}")
    un = {u.get("item"): u for u in v.get("unverified") or []}
    for item in ("burn-rate ranges", "erosive screening", "retention screening"):
        if item == "burn-rate ranges" and item not in un and rates_closed((ROOT / "docs" / "open_data_issues.md").read_text(encoding="utf-8")):
            continue                                         # checked at the source since T32a: nothing to mark
        u = un.get(item) or {}
        if u.get("verified") is not False or u.get("shown_as_verified") is not False or len(str(u.get("note", ""))) < 12:
            probs.append(f"{item}: {u}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"review, burnback and nozzle views: ESTIMATE with the thermo source named; {len(un)} unverified items arrive as not verified"


def x1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "exports")
    if not ok:
        return False, why
    e = eng.get("exports") or {}
    bad = [k for k in ("eng", "rse", "csv", "dxf_section", "dxf_port", "nozzle_dxf", "nozzle_csv") if e.get(k) is not True]
    if bad:
        return False, "page export differs from the engine's own text: " + ", ".join(bad)
    return True, ".eng .rse .csv, motor section and port .dxf, nozzle .dxf and .csv are the engine's own text"


def a2(gold):
    if not gold:
        return False, f"results/T9/golden.json missing ({RUN_HINT})"
    if not counts(gold, ENGINE_SOURCE):
        return False, f"golden run measured in {gold.get('source')!r}, needs {ENGINE_SOURCE!r}"
    rows = [r for r in gold.get("cases") or [] if str(r.get("id", "")).startswith("V-NOZ-")]
    bad = [f"{r.get('id')}: reference {r.get('reference')}, golden {r.get('golden')}" for r in rows
           if r.get("reference") != "pass" or r.get("golden") not in ("pass", "seeded")]
    on_disk = sorted(p.parent.name for p in (ROOT / "validation" / "cases").glob("V-NOZ-*/case.yaml"))
    missing = [c for c in on_disk if c not in {r.get("id") for r in rows}]
    if len(rows) < 3 or bad or missing:
        return False, (f"{len(rows)} V-NOZ cases ran (need >= 3)" + ("; " + "; ".join(bad[:3]) if bad else "")
                       + (f"; not run: {', '.join(missing)}" if missing else ""))
    return True, f"{len(rows)} V-NOZ cases pass their references and golden values (rocketstudio golden run)"


# ----------------------------------------------------------------------------- UI checks

def u1(ui):
    ok, why = need(ui, UI_SOURCE, "page run")
    if not ok:
        return False, why
    cov = ui.get("coverage") or {}
    probs = []
    for i in UX_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(not x.get("ok") for x in a):
            probs.append(f"{i}: " + "; ".join(str(x.get("name"))[:60] for x in a if not x.get("ok"))[:120])
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{len(UX_IDS)} UX IDs, {sum(len(cov[i]) for i in UX_IDS)} assertions, 0 failed"


def s2(ui):
    ok, why = need(ui, UI_SOURCE, "screenshots")
    if not ok:
        return False, why
    shots = {(s.get("page"), s.get("tab"), s.get("theme")): s for s in ui.get("screenshots") or []}
    probs = []
    for key in SHOTS:
        s = shots.get(key)
        if not s:
            probs.append(f"missing {key[0]} {key[1]} {key[2]}")
            continue
        f = OUT / "ui" / str(s.get("file"))
        if not (f.is_file() and f.stat().st_size > 5000):
            probs.append(f"{s.get('file')} not on disk")
        if (s.get("w"), s.get("h")) != (1536, 864):
            probs.append(f"{s.get('file')}: {s.get('w')}x{s.get('h')}")
        if s.get("console_errors") or s.get("overflow_x"):
            probs.append(f"{s.get('file')}: {len(s.get('console_errors') or [])} console errors, overflow {s.get('overflow_x')}")
    if ui.get("all_console_errors"):
        probs.append(f"{len(ui['all_console_errors'])} console errors in the run: {str(ui['all_console_errors'][0])[:80]}")
    ext = (ui.get("requests") or {}).get("external")
    if ext is None or ext:
        probs.append(f"external requests: {ext}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{len(SHOTS)} screenshots (6 tabs x Dark, Light) at 1536x864, 0 console errors, no overflow, 0 external requests"


def p1(ui):
    ok, why = need(ui, UI_SOURCE, "burnback animation")
    if not ok:
        return False, why
    a = (ui.get("perf") or {}).get("burnback") or {}
    runs = [r for r in a.get("runs") or [] if isinstance(r, dict)]
    probs = []
    good = [r for r in runs if _num(r.get("seconds")) >= FPS_RUN_S]
    if len(good) < FPS_RUNS_MIN:
        probs.append(f"{len(good)} runs of >= {FPS_RUN_S:g} s (need >= {FPS_RUNS_MIN})")
    elif not min(_num(r.get("fps")) for r in good) >= FPS_MIN:
        probs.append(f"worst {min(_num(r.get('fps')) for r in good):.1f} fps < {FPS_MIN:g}")
    gpu = str(a.get("gpu_renderer", ""))
    if "uhd" not in gpu.lower():
        probs.append(f"renderer {gpu!r} is not the Intel UHD 620")
    if a.get("fmm_calls_while_playing") != 0:
        probs.append(f"{a.get('fmm_calls_while_playing')} fast-marching calls while playing")
    if a.get("frames_differ") is not True:
        probs.append("the frames did not change while playing (nothing was animated)")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{gpu}: worst {min(_num(r['fps']) for r in good):.0f} fps of {len(good)} runs vs >= {FPS_MIN:g}; 0 fast-marching calls while playing"


def p2(ui):
    ok, why = need(ui, UI_SOURCE, "responsiveness")
    if not ok:
        return False, why
    p = ui.get("perf") or {}
    probs, parts = [], []
    sw = [x for x in p.get("page_switch_during_job_ms") or [] if isinstance(x, (int, float))]
    if len(sw) < SWITCH_SAMPLES_MIN:
        probs.append(f"{len(sw)} page switches during a job (need >= {SWITCH_SAMPLES_MIN})")
    elif not max(sw) < PAGE_SWITCH_MS:
        probs.append(f"page switch during a job worst {max(sw):.0f} ms >= {PAGE_SWITCH_MS:g}")
    else:
        parts.append(f"page switch during a job worst {max(sw):.0f} ms")
    if p.get("job_running_during_switches") is not True:
        probs.append("the job was not running during the page switches")
    pv = [x for x in p.get("preview_ms") or [] if isinstance(x, (int, float))]
    if len(pv) < PREVIEW_SAMPLES_MIN:
        probs.append(f"{len(pv)} preview timings (need >= {PREVIEW_SAMPLES_MIN})")
    elif not max(pv) < PREVIEW_MS:
        probs.append(f"cross-section preview worst {max(pv):.0f} ms >= {PREVIEW_MS:g}")
    else:
        parts.append(f"preview worst {max(pv):.0f} ms")
    for kind in ("solid.simulate", "solid.size"):
        c = (p.get("ui_cancel") or {}).get(kind) or {}
        if not (_le(c.get("cancel_ms"), CANCEL_MS) and c.get("state") == "cancelled" and c.get("cancel_button_shown") is True
                and c.get("progress_shown") is True):
            probs.append(f"UI cancel of {kind}: {c}")
        else:
            parts.append(f"{kind} cancel {_num(c['cancel_ms']):.0f} ms")
    if probs:
        return False, "; ".join(probs[:4])
    return True, "; ".join(parts) + f" (limits {PAGE_SWITCH_MS:g}, {PREVIEW_MS:g}, {CANCEL_MS:g} ms)"


def t1(ui):
    ok, why = need(ui, UI_SOURCE, "stale test")
    if not ok:
        return False, why
    s = ui.get("stale") or {}
    probs = []
    if (s.get("before") or {}).get("solid") != "solved":
        probs.append(f"before: {s.get('before')}")
    a = s.get("after_throat") or {}
    if not (a.get("solid") == "stale" and a.get("nozzle") == "stale" and a.get("review_badge_stale") is True and a.get("review_dimmed") is True
            and a.get("primary_text") in ("Simulate again", "Solve again") and a.get("nozzle_page_badge_stale") is True
            and a.get("loss_inputs_stale_note") is True):
        probs.append(f"after the throat change: {a}")
    if (s.get("after_solve") or {}).get("solid") != "solved" or (s.get("after_solve") or {}).get("review_badge_stale") is not False:
        probs.append(f"after solving again: {s.get('after_solve')}")
    if s.get("edited_on") not in ("solid", "nozzle") or s.get("also_from_other_page") is not True:
        probs.append("the throat must be changed once from each page")
    if probs:
        return False, "; ".join(probs[:3])
    return True, "throat change -> Review Stale and dimmed, Nozzle page Stale, loss inputs marked stale; solving again clears it; from both pages"


def l1(ui):
    ok, why = need(ui, UI_SOURCE, "loss inputs")
    if not ok:
        return False, why
    x = ui.get("loss_inputs") or {}
    probs = []
    if x.get("from") != "project":
        probs.append(f"loss inputs from {x.get('from')!r}")
    ro = x.get("read_only") or {}
    for k in ("half_angle_rad", "throat_diameter_m", "time_s", "lstar_m"):
        if ro.get(k) is not True:
            probs.append(f"{k} is editable on the Propellants page")
    if x.get("values_match_project") is not True:
        probs.append("shown values differ from the project's")
    if x.get("page_layout_keeps_copy") is not False:
        probs.append("the page layout still stores the motor's loss inputs")
    if probs:
        return False, "; ".join(probs[:4])
    return True, "Propellants page shows throat, half angle, burn time and L* from the project, read-only, and keeps no copy"


def b1(ui):
    ok, why = need(ui, UI_SOURCE, "badges")
    if not ok:
        return False, why
    b = ui.get("badges") or {}
    probs = []
    if b.get("kpi_badges") != ["ESTIMATE"] or not _num(b.get("kpi_badge_count")) >= 3:
        probs.append(f"motor KPI badges: {b.get('kpi_badges')} x {b.get('kpi_badge_count')}")
    if b.get("thermo_source_shown") is not True:
        probs.append("the thermo source is not shown on Review")
    if b.get("verified_shown_anywhere") is not False:
        probs.append("a VERIFIED badge is shown on a motor result")
    for item in ("burn-rate ranges", "erosive screening", "retention screening"):
        u = (b.get("unverified") or {}).get(item) or {}
        if item == "burn-rate ranges" and u.get("checked_at_source") is True and u.get("badge_shown") is False:
            continue                                                                                   # T32a: the record's ranges have been compared with the page, so no badge is right
        if not (u.get("badge_shown") is True and u.get("popover_opens") is True and u.get("says_not_verified") is True):
            probs.append(f"{item}: {u}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{int(_num(b['kpi_badge_count']))} KPI badges all ESTIMATE, thermo source shown, 3 'not checked at source' badges open a credibility popover"


# ----------------------------------------------------------------------------- code checks

PAGE_FILES = ("solid.js", "solid_define.js", "solid_review.js", "solid_burnback.js", "solid_drawings.js", "nozzle.js", "drawing.js")
COLOUR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
ENGINE_MATH_RE = re.compile(r"Math\.pow\([^)]*,\s*n\)|a_m_s_Pa_n|\bcstar\s*\*|\*\s*cstar\b|burn_rate\s*\*|kn\s*=\s*[A-Za-z_.]+\s*/")


def page_problems(pages_dir: Path, css_dir: Path) -> list[str]:
    probs = []
    for name in PAGE_FILES:
        f = pages_dir / name
        if not f.is_file():
            probs.append(f"{name} missing")
            continue
        src = f.read_text(encoding="utf-8")
        code = "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith("//"))
        if COLOUR_RE.search(code):
            probs.append(f"{name}: colour literal in the page code")
        if re.search(r"\bfetch\(|XMLHttpRequest|new WebSocket", code):
            probs.append(f"{name}: network call outside api.js")
        if ENGINE_MATH_RE.search(code):
            probs.append(f"{name}: engine arithmetic in the page")
    for name in ("solid.js", "nozzle.js"):
        f = pages_dir / name
        if f.is_file() and "pageFrame(" not in f.read_text(encoding="utf-8"):
            probs.append(f"{name}: not built on pageFrame")
    used = "\n".join((pages_dir / n).read_text(encoding="utf-8") for n in PAGE_FILES if (pages_dir / n).is_file())
    if "components/plot.js" not in used:
        probs.append("line plots do not use the shared uPlot component")
    if re.search(r"uPlot\(|Plotly\.", used):
        probs.append("a chart library is called directly from a page")
    for css in sorted(css_dir.glob("*.css")):
        if css.name == "tokens.css":
            continue
        for n, ln in enumerate(css.read_text(encoding="utf-8").splitlines(), 1):
            if COLOUR_RE.search(ln.split("/*")[0]):
                probs.append(f"{css.name}:{n} colour literal outside tokens.css")
    return probs


def k1(root: Path = ROOT):
    probs = page_problems(root / "app/ui/shell/js/pages", root / "app/ui/shell/css")
    if probs:
        return False, "; ".join(probs[:4])
    return True, "pageFrame + shared components; uPlot component for lines; 0 colour literals outside tokens.css; no engine arithmetic in the pages"


def open_issue_problems(root: Path) -> list[str]:
    probs = []
    doc = root / "docs" / "open_data_issues.md"
    text = doc.read_text(encoding="utf-8") if doc.is_file() else ""
    if not text:
        probs.append("docs/open_data_issues.md missing")
    for word in OPEN_ISSUES:
        if word not in text:
            probs.append(f"open issue not listed: {word}")
    try:
        br = json.loads((root / "data/propellants/burn_rates.json").read_text(encoding="utf-8"))
        flat = json.dumps(br)
        closed = rates_closed(text)
        if ('"verified": false' not in flat) != closed:
            probs.append("burn_rates.json says every range is checked, but rows 1 and 2 are open" if not closed else "rows 1 and 2 are closed, but burn_rates.json still has verified: false")
    except (OSError, ValueError) as exc:
        probs.append(f"burn_rates.json unreadable: {exc}")
    try:
        lm = json.loads((root / "data/propellants/loss_methods.json").read_text(encoding="utf-8"))
        if '"verified": false' not in json.dumps(lm):
            probs.append("loss_methods.json no longer marks unchecked correlations verified: false")
    except (OSError, ValueError) as exc:
        probs.append(f"loss_methods.json unreadable: {exc}")
    return probs


def o1(root: Path = ROOT):
    probs = open_issue_problems(root)
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{len(OPEN_ISSUES)} data issues listed in docs/open_data_issues.md, open or closed as the data files say"


def adr_problems(root: Path) -> list[str]:
    probs = []
    adr = sorted((root / "docs/adr").glob("ADR-009-*.md"))
    if not adr:
        return ["docs/adr/ADR-009-*.md missing"]
    text = adr[0].read_text(encoding="utf-8")
    m = re.search(r"^Decision:\s*(own writer|ezdxf)\b", text, re.M | re.I)
    if not m or "Status: Accepted" not in text:
        return ["ADR-009 has no 'Status: Accepted' and 'Decision: own writer | ezdxf' line"]
    choice = m.group(1).lower()
    lic = (root / "docs/licences.md").read_text(encoding="utf-8")
    row = next((ln for ln in lic.splitlines() if ln.lower().startswith("| ezdxf")), "")
    req = (root / "engine/requirements.txt").read_text(encoding="utf-8").lower()
    spec = (root / "app/sidecar/rocketstudio-sidecar.spec").read_text(encoding="utf-8").lower()
    if choice == "ezdxf":
        if not re.search(r"^ezdxf==\d", req, re.M):
            probs.append("ezdxf chosen but not pinned in engine/requirements.txt")
        if "ezdxf" not in spec:
            probs.append("ezdxf chosen but not in the sidecar spec")
        if "bundled" not in row.lower() or "not bundled" in row.lower():
            probs.append("ezdxf chosen but the licence row does not say Bundled")
    else:
        if re.search(r"^ezdxf", req, re.M) or "ezdxf" in spec:
            probs.append("own writer chosen but ezdxf is in requirements.txt or the sidecar spec")
        if "not bundled" not in row.lower() or "ADR-009" not in row:
            probs.append("own writer chosen but the ezdxf licence row does not say 'Not bundled' with ADR-009")
    return probs


def r1(root: Path = ROOT):
    probs = adr_problems(root)
    if probs:
        return False, "; ".join(probs[:3])
    return True, "ADR-009 accepted; licence row, requirements and sidecar spec agree with it"


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, ROCKET_REQUIRE_SKFMM="1", PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    import importlib.util
    if importlib.util.find_spec("skfmm") is None:
        return False, "scikit-fmm not importable in this Python (verify_T9.ps1 uses D:\\rocket\\venv)"
    unit = ROOT / "engine/tests/unit"
    tests = sorted(str(p) for pat in ("test_nozzle_*.py", "test_solid_contours.py", "test_api_t9_*.py") for p in unit.glob(pat))
    if len(tests) < 4:
        return False, f"only {len(tests)} T9 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t9/test_verify_T9.py")], "t9")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T9 import code_hash
    if not m:
        return False, f"results/T9/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}"
                  + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def main() -> int:
    eng, ui, gold, m = load("engine.json"), load("ui/e2e.json"), load("golden.json"), load("metrics.json")
    checks = [
        ("N1 Rao bell length and angles vs Sutton Table 3-4 (<= 1 %)", lambda: n1(eng)),
        ("N2 conical nozzle, dimensions, continuous wall (NOZ-01, NOZ-02)", lambda: n2(eng)),
        ("N3 quasi-1D Mach vs NACA 1135 tables (<= 0.1 %)", lambda: n3(eng)),
        ("S1 one separation implementation; Summerfield = motor flag; Schmucker", lambda: s1(eng)),
        ("A1 thrust and Isp against altitude (NOZ-04)", lambda: a1(eng)),
        ("D1 nozzle DXF re-read equals the contour (<= 1e-6 m)", lambda: d1(eng)),
        ("D2 motor drawings and title block (UX-SM6)", lambda: d2(eng)),
        ("C1 burnback contours stored by the solver, none recomputed", lambda: c1(eng)),
        ("J1 solid.simulate and solid.size: finish, cancel <= 200 ms, nothing stored", lambda: j1(eng)),
        ("G1 shared nozzle geometry and the stale graph", lambda: g1(eng)),
        ("E1 ESTIMATE and thermo source on every view; unverified items shown as such", lambda: e1(eng)),
        ("X1 page exports are the engine's own files", lambda: x1(eng)),
        ("A2 V-NOZ validation cases in the golden harness", lambda: a2(gold)),
        ("U1 UX IDs covered by e2e assertions", lambda: u1(ui)),
        ("S2 screenshots Dark and Light, 0 errors, 0 external requests", lambda: s2(ui)),
        ("P1 burnback animation >= 30 fps on the UHD 620", lambda: p1(ui)),
        ("P2 page switch during a job, live preview, UI cancel", lambda: p2(ui)),
        ("T1 stale test in the UI: change throat -> Review stale", lambda: t1(ui)),
        ("L1 Propellants page shows the project's loss inputs read-only", lambda: l1(ui)),
        ("B1 ESTIMATE and 'not checked at source' badges with popovers", lambda: b1(ui)),
        ("K1 shared components, tokens only, no engine arithmetic in pages", k1),
        ("O1 open data issues stay open and visible", o1),
        ("R1 ADR-009 nozzle DXF decision, licence row, sidecar spec", r1),
        ("T2 T9 unit tests (scikit-fmm required)", t2),
        ("H1 results current", lambda: h1(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T9: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
