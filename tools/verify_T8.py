"""verify_T8: solid motor engine checks (PLAN 11.0 rule 4; T8 "Checks first"; PLAN 8.4, 8.13).

Run with the engine venv's Python (tools/verify_T8.ps1). Reads what tools/run_T8.py measured on
the laptop (results/T8/) and runs the data checks and the unit tests itself. Engine numbers count
only from source "laptop" (results/T8/engine.json, engine venv with scikit-fmm); the openMotor
cross-check counts only from source "laptop-openmotor" (results/T8/openmotor.json, dev venv).
Cloud dry runs are recorded with other source names and never count.
Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Checks (thresholds from PLAN 8.4 unless a line says otherwise)
  K1  BATES Kn against the analytic burning area, through the fast-marching path on a 512^2 map:
      max relative error over the burn <= 0.5 % for >= 2 BATES geometries and a rod-and-tube
      grain; on the laptop the map is made by scikit-fmm (cleared in T0, docs/licences.md)
  K2  our own fast-marching code (the fallback when scikit-fmm is missing) meets the same 0.5 %
      and agrees with scikit-fmm to 0.5 % on Kn over the burn
  C1  web-step convergence: total impulse with 500 and 1000 web steps differs by < 0.25 %
  C2  map-size convergence: total impulse with 512^2 and 1024^2 maps differs by < 0.25 %
  I1  impulse = Isp * m_prop * g0: vacuum total impulse integrated from the thrust curve equals
      c* x Cf,vac x (propellant mass from the grain geometry) to 0.5 %, with and without the
      ignition and tail-off transients
  H1  published hand calculations (T8 prompt; tolerance 1 % of each printed value, set in T8
      because PLAN 8.4 names none): R. Nakka, BATES Kn example (design1.html, Example 2), ideal
      chamber pressure and thrust for Kn 250 (th_2phf_ex2.htm) and ideal chamber pressure for
      Kn 350 with the burn rate chosen by pressure range (thr_example8.pdf)
  X1  dev-only cross-check against openMotor on 3 motors, run on the laptop: peak chamber
      pressure <= 3 %, total impulse <= 2 %, burn time <= 3 %
  G1  grain library (SOL-02): BATES, tubular, star, finocyl, moon, C-slot, slotted, end burner,
      rod-and-tube and custom-from-DXF each give a burnback; the integral of burning area over
      web equals the initial propellant volume to 0.5 %; inhibited faces change the initial
      burning area by exactly the faces removed
  B1  ballistics (SOL-04, SOL-05): ignition ends at >= 90 % of the first quasi-steady pressure;
      the burn ends at thrust < 2 % of peak; the burn-rate law is picked by pressure range; Kn,
      mass flux and port-to-throat ratio are reported; thrust in vacuum and at ambient pressure
      with Cf, and the separation flag is raised on an over-expanded nozzle and not otherwise
  B2  erosive screening (SOL-06) only when viscosity is given, otherwise the result says it was
      skipped; temperature sensitivity (SOL-11): hot, nominal and cold curves at 293 +/- 25 K,
      peak pressure ratio equal to exp(sigma_p dT / (1 - n)) to 0.5 % on a neutral grain
  S1  case check (SOL-07, STR-03): hoop stress equals p r / t at the hot-case peak pressure;
      safety factor against the target 2.0 with the warning below 1.5; bolt and snap-ring
      retention screening present and labelled ESTIMATE
  Z1  sizing mode (SOL-01): targets -> segments, throat, expansion ratio, with every target
      compared with the simulated result; on the demonstration targets total impulse within 2 %,
      burn time within 5 %, peak pressure not above the limit, grain OD as given (T8 values)
  F1  exports (SOL-10): .eng round trip (header and points identical after export -> import ->
      export; curve impulse within 0.5 % of the solver's), .rse well-formed with the same
      totals, .csv columns in SI, .dxf re-read equal to the contour within 1e-6 m
  R1  .ric import: >= 5 files import and simulate; a grain type we cannot represent is refused
      by name, never approximated silently
  Q1  importer fuzzing (QA-02): >= 2000 malformed inputs each for .eng, .ric and DXF: only the
      importer's own error type, no crash, no hang; YAML with executable tags is refused
  D1  data rules (T7 carry-overs): every burn-rate record has a source and passes the PRP-07
      guard, planted formulation fields are rejected; every motor result names its thermo source
      and carries ESTIMATE when a table or screening value was used
  P1  project and CLI: the solid module solves through the pipeline and the CLI; the loss inputs
      (throat diameter, half angle, burn time, L*) come from the project; changing the throat
      makes the result stale
  J1  long computations are cancellable (T9 runs them as jobs): cancel of a burnback map and of
      a sizing run reaches JobCancelled within 200 ms (worst of >= 5), nothing stored
  A1  validation cases V-SOL-* ran in the golden harness and passed (cases in verify_all)
  U1  T8 unit tests (test_solid_*.py, tools/t8/test_verify_T8.py): 0 failed, 0 skipped
  H2  results current: results/T8/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T8: PASS" only if all pass.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T8"
DATA = ROOT / "data" / "propellants"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (PLAN 8.4 and the T8 prompt; never loosened, PLAN 11.0 rule 4)
KN_TOL = 0.005                   # PLAN 8.4: Kn vs analytic BATES <= 0.5 %
CONV_TOL = 0.0025                # PLAN 8.4: total impulse change < 0.25 %
IMPULSE_TOL = 0.005              # T8 prompt: impulse = Isp m g0 <= 0.5 %
HAND_TOL = 0.01                  # T8: published hand calculations (printed to 3-4 figures)
OM_PC_TOL, OM_IT_TOL, OM_TB_TOL = 0.03, 0.02, 0.03      # PLAN 8.4 cross-check vs openMotor
OM_MOTORS_MIN = 3
MAP_DEFAULT, MAP_FINE = 512, 1024                        # PLAN 8.4
WEB_DEFAULT, WEB_FINE = 500, 1000                        # PLAN 8.4
IGNITION_FRACTION = 0.90         # PLAN 8.4: ignition ends at Pc >= 90 % of first quasi-steady value
BURN_END_FRACTION = 0.02         # PLAN 8.4: burn end at thrust < 2 % of peak
SF_TARGET, SF_WARN = 2.0, 1.5    # PLAN 8.4
T_NOMINAL_K, T_DELTA_K = 293.0, 25.0                     # PLAN 8.4
VOLUME_TOL = 0.005
TEMP_TOL = 0.005
SIZING_IT_TOL, SIZING_TB_TOL = 0.02, 0.05
ENG_IMPULSE_TOL = 0.005
DXF_TOL_M = 1e-6
RIC_MIN = 5
FUZZ_MIN = 2000
CANCEL_MS = 200.0
CANCEL_SAMPLES_MIN = 5
ENGINE_SOURCE = "laptop"
OM_SOURCE = "laptop-openmotor"
SHAPES = ("bates", "tubular", "star", "finocyl", "moon", "c_slot", "slotted", "end_burner", "rod_tube", "custom")
FMM_SHAPES = ("star", "finocyl", "moon", "c_slot", "slotted", "custom")
HAND_IDS = ("nakka-bates-kn", "nakka-kn250-knsu", "nakka-kn350-knsb")
IMPORTERS = ("eng", "ric", "dxf")
LOSS_INPUTS = ("throat_diameter_m", "half_angle_rad", "time_s", "lstar_m")
RUN_HINT = "laptop: tools\\run_T8.ps1 -Stage all"


def load(rel: str):
    p = OUT / rel
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def need(d, source: str, what: str):
    if not d:
        return False, f"{what} not measured yet ({RUN_HINT})"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
    return True, ""


def _num(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return math.nan
    return v


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v <= tol


def _lt(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v < tol


# ----------------------------------------------------------------------------- checks

def k1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "BATES Kn")
    if not ok:
        return False, why
    b = eng.get("kn_analytic") or {}
    cases = b.get("cases") or []
    probs = []
    if b.get("map") != MAP_DEFAULT:
        probs.append(f"map {b.get('map')} (must be the default {MAP_DEFAULT})")
    if not str(b.get("backend", "")).startswith("scikit-fmm"):
        probs.append(f"map made by {b.get('backend')!r}, not scikit-fmm (cleared in T0; pinned in requirements.txt)")
    n_bates = sum(1 for c in cases if c.get("shape") == "bates")
    if n_bates < 2:
        probs.append(f"{n_bates} BATES geometries (need >= 2)")
    if not any(c.get("shape") == "rod_tube" for c in cases):
        probs.append("no rod-and-tube case")
    worst = 0.0
    for c in cases:
        if c.get("path") != "fast-marching":
            probs.append(f"{c.get('name')}: computed by {c.get('path')!r}, not the fast-marching path")
        if int(c.get("points") or 0) < 50 or not _num(c.get("web_fraction")) >= 0.95:
            probs.append(f"{c.get('name')}: {c.get('points')} points over {c.get('web_fraction')} of the web")
        if not _le(c.get("max_rel"), KN_TOL):
            probs.append(f"{c.get('name')}: Kn max error {_num(c.get('max_rel')):.3%} > {KN_TOL:.1%}")
        worst = max(worst, _num(c.get("max_rel")))
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"{len(cases)} grains on {MAP_DEFAULT}^2 ({b['backend']}): worst Kn error {worst:.3%} "
                  f"vs <= {KN_TOL:.1%}")


def k2(eng):
    ok, why = need(eng, ENGINE_SOURCE, "own fast marching")
    if not ok:
        return False, why
    o = eng.get("own_fmm") or {}
    probs = []
    if o.get("map") != MAP_DEFAULT:
        probs.append(f"map {o.get('map')}")
    if not _le(o.get("kn_max_rel_analytic"), KN_TOL):
        probs.append(f"own code vs analytic {_num(o.get('kn_max_rel_analytic')):.3%} > {KN_TOL:.1%}")
    if not _le(o.get("kn_max_rel_vs_skfmm"), KN_TOL):
        probs.append(f"own code vs scikit-fmm {_num(o.get('kn_max_rel_vs_skfmm')):.3%} > {KN_TOL:.1%}")
    if int(o.get("grains") or 0) < 3:
        probs.append(f"{o.get('grains')} grains compared (need >= 3)")
    if probs:
        return False, "; ".join(probs)
    return True, (f"own fast marching on {o['grains']} grains: {o['kn_max_rel_analytic']:.3%} vs analytic, "
                  f"{o['kn_max_rel_vs_skfmm']:.3%} vs scikit-fmm (<= {KN_TOL:.1%})")


def _conv(eng, key: str, a: int, b: int, what: str):
    ok, why = need(eng, ENGINE_SOURCE, what)
    if not ok:
        return False, why
    rows = (eng.get("convergence") or {}).get(key) or []
    probs, worst = [], 0.0
    if len(rows) < 3:
        probs.append(f"{len(rows)} motors (need >= 3)")
    for r in rows:
        if (r.get("coarse"), r.get("fine")) != (a, b):
            probs.append(f"{r.get('motor')}: compared {r.get('coarse')} with {r.get('fine')}, not {a} with {b}")
            continue
        try:
            rel = abs(float(r["it_fine_Ns"]) - float(r["it_coarse_Ns"])) / float(r["it_fine_Ns"])
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            probs.append(f"{r.get('motor')}: incomplete")
            continue
        worst = max(worst, rel)
        if not rel < CONV_TOL:
            probs.append(f"{r.get('motor')}: total impulse changes {rel:.3%} (need < {CONV_TOL:.2%})")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{len(rows)} motors, {a} vs {b}: worst total impulse change {worst:.4%} vs < {CONV_TOL:.2%}"


def c1(eng):
    return _conv(eng, "web_steps", WEB_DEFAULT, WEB_FINE, "web-step convergence")


def c2(eng):
    return _conv(eng, "map_size", MAP_DEFAULT, MAP_FINE, "map-size convergence")


def i1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "impulse identity")
    if not ok:
        return False, why
    rows = eng.get("impulse") or []
    probs, worst = [], 0.0
    modes = {bool(r.get("transients")) for r in rows}
    if modes != {True, False} or len(rows) < 4:
        probs.append(f"{len(rows)} rows, transients {sorted(modes)} (need both, >= 4 rows)")
    for r in rows:
        try:
            it, m = float(r["it_vac_Ns"]), float(r["m_prop_geometry_kg"])
            ref = float(r["cstar_m_s"]) * float(r["cf_vac"]) * m
            rel = abs(it - ref) / ref
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            probs.append(f"{r.get('motor')}: incomplete")
            continue
        worst = max(worst, rel)
        if not rel <= IMPULSE_TOL:
            probs.append(f"{r.get('motor')} (transients {r.get('transients')}): {it:.2f} N s vs c* Cf m "
                         f"{ref:.2f} ({rel:.3%} > {IMPULSE_TOL:.1%})")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"{len(rows)} runs: vacuum impulse equals c* x Cf,vac x geometric propellant mass, worst "
                  f"{worst:.3%} vs <= {IMPULSE_TOL:.1%}")


def h1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "published hand calculations")
    if not ok:
        return False, why
    ex = {e.get("id"): e for e in eng.get("hand_calc") or []}
    probs, worst, n = [], 0.0, 0
    for hid in HAND_IDS:
        e = ex.get(hid)
        if not e:
            probs.append(f"{hid}: not measured")
            continue
        if len(str(e.get("citation", "")).strip()) < 20 or "nakka" not in str(e.get("citation", "")).lower():
            probs.append(f"{hid}: no citation")
        rows = e.get("rows") or []
        if len(rows) < 1:
            probs.append(f"{hid}: no values")
        for r in rows:
            try:
                rel = abs(float(r["ours"]) - float(r["published"])) / abs(float(r["published"]))
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                probs.append(f"{hid} {r.get('quantity')}: incomplete")
                continue
            n += 1
            worst = max(worst, rel)
            if not rel <= HAND_TOL:
                probs.append(f"{hid} {r.get('quantity')}: {float(r['ours']):.5g} vs published "
                             f"{float(r['published']):g} ({rel:.2%} > {HAND_TOL:.0%})")
    if probs:
        return False, "; ".join(probs[:4])
    return True, f"{len(HAND_IDS)} published examples (R. Nakka), {n} values: worst {worst:.2%} vs <= {HAND_TOL:.0%}"


def x1(om):
    ok, why = need(om, OM_SOURCE, "openMotor cross-check")
    if not ok:
        return False, why
    motors = om.get("motors") or []
    probs, parts = [], []
    if len(motors) < OM_MOTORS_MIN:
        probs.append(f"{len(motors)} motors (need >= {OM_MOTORS_MIN})")
    if not str(om.get("openmotor_commit", "")).strip():
        probs.append("openMotor commit not recorded")
    if om.get("bundled") is not False:
        probs.append("openMotor must stay a dev-only tool (bundled must be false)")
    worst = {"pc": 0.0, "it": 0.0, "tb": 0.0}
    for m in motors:
        a, b = m.get("ours") or {}, m.get("openmotor") or {}
        for key, q, tol in (("pc", "pc_max_Pa", OM_PC_TOL), ("it", "it_Ns", OM_IT_TOL), ("tb", "burn_time_s", OM_TB_TOL)):
            try:
                rel = abs(float(a[q]) - float(b[q])) / abs(float(b[q]))
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                probs.append(f"{m.get('name')} {q}: missing")
                continue
            worst[key] = max(worst[key], rel)
            if not rel <= tol:
                probs.append(f"{m.get('name')} {q}: {float(a[q]):.5g} vs openMotor {float(b[q]):.5g} "
                             f"({rel:.2%} > {tol:.0%})")
    if probs:
        return False, "; ".join(probs[:4])
    parts = (f"Pc,max {worst['pc']:.2%} vs <= {OM_PC_TOL:.0%}, total impulse {worst['it']:.2%} vs <= {OM_IT_TOL:.0%}, "
             f"burn time {worst['tb']:.2%} vs <= {OM_TB_TOL:.0%}")
    return True, f"{len(motors)} motors vs openMotor {str(om['openmotor_commit'])[:7]} (dev-only): worst {parts}"


def g1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "grain library")
    if not ok:
        return False, why
    g = eng.get("grains") or {}
    rows = {r.get("shape"): r for r in g.get("shapes") or []}
    probs, worst = [], 0.0
    for s in SHAPES:
        r = rows.get(s)
        if not r:
            probs.append(f"{s}: missing")
            continue
        if not (_num(r.get("web_m")) > 0 and _num(r.get("area_initial_m2")) > 0 and int(r.get("points") or 0) >= 20):
            probs.append(f"{s}: no burnback ({r.get('error') or 'web/area/points missing'})")
            continue
        if not _le(r.get("volume_rel"), VOLUME_TOL):
            probs.append(f"{s}: integral of burning area vs volume {_num(r.get('volume_rel')):.3%} > {VOLUME_TOL:.1%}")
        worst = max(worst, _num(r.get("volume_rel")))
        if s in FMM_SHAPES and r.get("path") != "fast-marching":
            probs.append(f"{s}: path {r.get('path')!r}")
    inh = g.get("inhibited") or []
    if len(inh) < 3:
        probs.append(f"{len(inh)} inhibited-face cases (need >= 3)")
    for r in inh:
        if not _le(r.get("rel"), 1e-9):
            probs.append(f"inhibited {r.get('case')}: initial area differs from the analytic value by {r.get('rel')}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"{len(SHAPES)} shapes burn back; integral of burning area equals the volume to {worst:.3%} "
                  f"(<= {VOLUME_TOL:.1%}); {len(inh)} inhibited-face cases exact")


def b1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "ballistics")
    if not ok:
        return False, why
    b = eng.get("ballistics") or {}
    probs = []
    ign = b.get("ignition") or {}
    if not (_num(ign.get("p_end_over_first_quasi_steady")) >= IGNITION_FRACTION - 1e-9 and _num(ign.get("t_ignition_s")) > 0):
        probs.append(f"ignition ends at {ign.get('p_end_over_first_quasi_steady')} of the first quasi-steady pressure "
                     f"(need >= {IGNITION_FRACTION:.0%})")
    if _num(ign.get("criterion")) != IGNITION_FRACTION:
        probs.append(f"ignition criterion {ign.get('criterion')} (PLAN 8.4: {IGNITION_FRACTION})")
    end = b.get("burn_end") or {}
    if not (_lt(end.get("thrust_end_over_peak"), BURN_END_FRACTION + 1e-12) and _num(end.get("criterion")) == BURN_END_FRACTION
            and _num(end.get("thrust_before_end_over_peak")) >= BURN_END_FRACTION):
        probs.append(f"burn end: last thrust {end.get('thrust_end_over_peak')} of peak, criterion {end.get('criterion')}")
    if not _num(end.get("t_tailoff_s")) > 0:
        probs.append("no tail-off time")
    rng = b.get("ranges") or {}
    if not (int(rng.get("ranges") or 0) >= 2 and rng.get("all_points_in_own_range") is True
            and int(rng.get("ranges_used") or 0) >= 2):
        probs.append(f"burn-rate law by pressure range: {json.dumps(rng)[:120]}")
    ch = b.get("channels") or []
    for c in ("kn", "mass_flux_kg_m2s", "port_to_throat", "burn_rate_m_s", "pc_Pa", "thrust_vac_N", "thrust_amb_N", "cf_amb"):
        if c not in ch:
            probs.append(f"channel {c} missing")
    th = b.get("thrust") or {}
    if not _le(th.get("vac_minus_amb_rel"), 1e-9):
        probs.append(f"F_vac - F_amb differs from p_a A_e by {th.get('vac_minus_amb_rel')}")
    sep = b.get("separation") or {}
    if not (sep.get("overexpanded_flag") is True and sep.get("adapted_flag") is False):
        probs.append(f"separation flag: over-expanded {sep.get('overexpanded_flag')}, adapted {sep.get('adapted_flag')}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"ignition to {ign['p_end_over_first_quasi_steady']:.0%} of quasi-steady in {ign['t_ignition_s'] * 1e3:.1f} ms; "
                  f"burn end below {BURN_END_FRACTION:.0%} of peak, tail-off {end['t_tailoff_s'] * 1e3:.1f} ms; "
                  f"{rng['ranges_used']} pressure ranges used; Kn, mass flux, port/throat, Cf reported; separation flag correct")


def b2(eng):
    ok, why = need(eng, ENGINE_SOURCE, "erosive screening and temperature sensitivity")
    if not ok:
        return False, why
    e = eng.get("erosive") or {}
    t = eng.get("temperature") or {}
    probs = []
    w, wo = e.get("with_viscosity") or {}, e.get("without_viscosity") or {}
    if not (w.get("status") == "screened" and "Mukunda" in str(w.get("method", "")) and w.get("label") == "ESTIMATE"
            and _num(w.get("max_ratio")) >= 1.0):
        probs.append(f"with viscosity: {json.dumps(w)[:140]}")
    if not (wo.get("status") == "skipped" and len(str(wo.get("reason", ""))) >= 10 and wo.get("max_ratio") is None):
        probs.append(f"without viscosity the result must say it was skipped: {json.dumps(wo)[:120]}")
    if not _le(w.get("formula_rel"), 1e-9):
        probs.append(f"correlation differs from 1 + 0.023 (g^0.8 - 35^0.8) by {w.get('formula_rel')}")
    if (_num(t.get("T_nominal_K")), _num(t.get("delta_K"))) != (T_NOMINAL_K, T_DELTA_K):
        probs.append(f"default temperatures {t.get('T_nominal_K')} +/- {t.get('delta_K')} (PLAN 8.4: {T_NOMINAL_K} +/- {T_DELTA_K})")
    pk = t.get("peak_pc_Pa") or {}
    if not (_num(pk.get("hot")) > _num(pk.get("nominal")) > _num(pk.get("cold")) > 0):
        probs.append(f"peak pressure hot/nominal/cold not ordered: {pk}")
    for k in ("hot_ratio_rel", "cold_ratio_rel"):
        if not _le(t.get(k), TEMP_TOL):
            probs.append(f"{k} {t.get(k)} > {TEMP_TOL:.1%} (exp(sigma_p dT/(1-n)))")
    if t.get("case_check_uses") != "hot":
        probs.append(f"case check uses the {t.get('case_check_uses')!r} curve, not the hot one")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"erosive screening (Mukunda-Paul, ESTIMATE) max r/r0 {w['max_ratio']:.3f} with viscosity, skipped and "
                  f"said so without; hot/nominal/cold peak {pk['hot'] / 1e6:.3f}/{pk['nominal'] / 1e6:.3f}/"
                  f"{pk['cold'] / 1e6:.3f} MPa, ratio vs pi_K to {max(_num(t['hot_ratio_rel']), _num(t['cold_ratio_rel'])):.3%}")


def s1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "case check")
    if not ok:
        return False, why
    c = eng.get("case") or {}
    probs = []
    if not _le(c.get("hoop_rel"), 1e-9):
        probs.append(f"hoop stress differs from p r / t by {c.get('hoop_rel')}")
    if c.get("pressure_from") != "hot":
        probs.append(f"design pressure from the {c.get('pressure_from')!r} curve (must be the hot case)")
    if (_num(c.get("sf_target")), _num(c.get("sf_warn"))) != (SF_TARGET, SF_WARN):
        probs.append(f"safety factor defaults {c.get('sf_target')}/{c.get('sf_warn')} (PLAN 8.4: {SF_TARGET}/{SF_WARN})")
    st = c.get("states") or {}
    if not (st.get("above_target") == "ok" and st.get("between") == "below-target" and st.get("below_warn") == "warn"):
        probs.append(f"safety-factor states {st}")
    r = c.get("retention") or {}
    for kind in ("bolts", "snap_ring"):
        k = r.get(kind) or {}
        if not (len(k.get("checks") or []) >= 3 and k.get("label") == "ESTIMATE"
                and all(_num(x.get("safety_factor")) > 0 and str(x.get("formula", "")).strip() for x in k.get("checks") or [])):
            probs.append(f"retention {kind}: {json.dumps(k)[:120]}")
    if not _le(r.get("force_rel"), 1e-9):
        probs.append(f"closure force differs from p pi D^2/4 by {r.get('force_rel')}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"hoop stress = p r / t at the hot-case peak; target {SF_TARGET}, warning below {SF_WARN}; "
                  f"bolt ({len(r['bolts']['checks'])} checks) and snap-ring ({len(r['snap_ring']['checks'])}) screening, ESTIMATE")


def z1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "sizing mode")
    if not ok:
        return False, why
    s = eng.get("sizing") or {}
    probs = []
    p = s.get("proposal") or {}
    if not (int(p.get("segments") or 0) >= 1 and _num(p.get("throat_diameter_m")) > 0 and _num(p.get("expansion_ratio")) > 1
            and _num(p.get("segment_length_m")) > 0 and _num(p.get("core_diameter_m")) > 0):
        probs.append(f"proposal incomplete: {json.dumps(p)[:140]}")
    cmp_ = {c.get("target"): c for c in s.get("comparison") or []}
    for tname in ("total_impulse_Ns", "burn_time_s", "max_pc_Pa", "grain_od_m"):
        c = cmp_.get(tname)
        if not c or any(k not in c for k in ("asked", "result", "deviation", "met")):
            probs.append(f"target {tname}: not compared")
    try:
        if not abs(float(cmp_["total_impulse_Ns"]["deviation"])) <= SIZING_IT_TOL:
            probs.append(f"total impulse off by {float(cmp_['total_impulse_Ns']['deviation']):.2%} (> {SIZING_IT_TOL:.0%})")
        if not abs(float(cmp_["burn_time_s"]["deviation"])) <= SIZING_TB_TOL:
            probs.append(f"burn time off by {float(cmp_['burn_time_s']['deviation']):.2%} (> {SIZING_TB_TOL:.0%})")
        if not float(cmp_["max_pc_Pa"]["result"]) <= float(cmp_["max_pc_Pa"]["asked"]) * (1 + 1e-9):
            probs.append(f"peak pressure {float(cmp_['max_pc_Pa']['result']):.4g} above the limit {float(cmp_['max_pc_Pa']['asked']):.4g}")
        if not abs(float(cmp_["grain_od_m"]["deviation"])) <= 1e-12:
            probs.append("grain OD changed")
    except (KeyError, TypeError, ValueError):
        probs.append("comparison values missing")
    if s.get("peak_checked_at") != "hot":
        probs.append(f"peak pressure limit checked on the {s.get('peak_checked_at')!r} curve (must be hot)")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"{p['segments']} segments, throat {p['throat_diameter_m'] * 1e3:.2f} mm, expansion ratio "
                  f"{p['expansion_ratio']:.2f}; total impulse {float(cmp_['total_impulse_Ns']['deviation']):+.2%}, burn time "
                  f"{float(cmp_['burn_time_s']['deviation']):+.2%}, peak Pc {float(cmp_['max_pc_Pa']['result']) / 1e6:.3f} MPa "
                  f"<= {float(cmp_['max_pc_Pa']['asked']) / 1e6:.3f} MPa (hot)")


def f1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "exports")
    if not ok:
        return False, why
    f = eng.get("files") or {}
    probs = []
    e = f.get("eng") or {}
    if not (e.get("roundtrip_identical") is True and e.get("header_fields_equal") is True
            and 2 <= int(e.get("points") or 0) <= 32 and e.get("last_thrust_zero") is True
            and e.get("has_masses_diameter_length") is True):
        probs.append(f".eng: {json.dumps(e)[:160]}")
    if not _le(e.get("impulse_rel"), ENG_IMPULSE_TOL):
        probs.append(f".eng curve impulse differs from the solver's by {e.get('impulse_rel')} (> {ENG_IMPULSE_TOL:.1%})")
    r = f.get("rse") or {}
    if not (r.get("well_formed") is True and _le(r.get("impulse_rel"), ENG_IMPULSE_TOL) and r.get("mass_decreasing") is True):
        probs.append(f".rse: {json.dumps(r)[:140]}")
    c = f.get("csv") or {}
    if not (c.get("columns_si") is True and int(c.get("rows") or 0) >= 100 and _le(c.get("roundtrip_rel"), 1e-9)):
        probs.append(f".csv: {json.dumps(c)[:140]}")
    d = f.get("dxf") or {}
    if not (_le(d.get("reread_max_m"), DXF_TOL_M) and int(d.get("entities") or 0) >= 3 and d.get("drawings") == ["section", "port"]):
        probs.append(f".dxf: {json.dumps(d)[:140]}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f".eng round trip identical ({e['points']} points, impulse {e['impulse_rel']:.3%} from the solver's), "
                  f".rse well-formed, .csv {c['rows']} rows in SI, .dxf re-read within {d['reread_max_m']:.1e} m")


def r1(eng):
    ok, why = need(eng, ENGINE_SOURCE, ".ric import")
    if not ok:
        return False, why
    r = eng.get("ric") or {}
    files = r.get("files") or []
    good = [x for x in files if x.get("imported") and x.get("simulated") and _num(x.get("it_Ns")) > 0]
    probs = []
    if len(good) < RIC_MIN:
        bad = [f"{x.get('file')}: {x.get('error')}" for x in files if x not in good]
        probs.append(f"{len(good)} of {len(files)} files imported and simulated (need >= {RIC_MIN}); " + "; ".join(bad[:3]))
    if len({x.get("grain_types") and tuple(x["grain_types"]) for x in good}) < 4:
        probs.append("fewer than 4 different grain combinations among the files")
    u = r.get("unsupported") or {}
    if not (u.get("refused") is True and u.get("error_code") == "RIC_UNSUPPORTED_GRAIN" and u.get("names_grain") is True):
        probs.append(f"unsupported grain type not refused by name: {json.dumps(u)[:120]}")
    if r.get("python_tags_executed") is not False:
        probs.append("the reader must never construct Python objects from YAML tags")
    if probs:
        return False, "; ".join(probs[:3])
    return True, f"{len(good)} .ric files imported and simulated; unsupported grain type refused by name"


def q1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "importer fuzzing")
    if not ok:
        return False, why
    fz = eng.get("fuzz") or {}
    probs, parts = [], []
    for imp in IMPORTERS:
        r = fz.get(imp) or {}
        n = int(r.get("inputs") or 0)
        if n < FUZZ_MIN:
            probs.append(f"{imp}: {n} inputs (need >= {FUZZ_MIN})")
        if r.get("other_exceptions") != 0:
            probs.append(f"{imp}: {r.get('other_exceptions')} exceptions that are not the importer's error type "
                         f"(e.g. {str(r.get('example', ''))[:80]})")
        if r.get("timeouts") != 0:
            probs.append(f"{imp}: {r.get('timeouts')} inputs over the time limit")
        if n and int(r.get("typed_errors") or 0) + int(r.get("accepted") or 0) != n:
            probs.append(f"{imp}: outcomes do not add up")
        if not int(r.get("typed_errors") or 0) > 0:
            probs.append(f"{imp}: no input was rejected (the fuzzer is not producing malformed files)")
        parts.append(f"{imp} {n} ({r.get('typed_errors')} rejected, {r.get('accepted')} read)")
    y = fz.get("yaml_tags") or {}
    if not (int(y.get("probes") or 0) >= 5 and y.get("refused") == y.get("probes") and y.get("side_effects") == 0):
        probs.append(f"executable YAML tags: {json.dumps(y)[:120]}")
    if probs:
        return False, "; ".join(probs[:4])
    return True, ("; ".join(parts) + f": 0 crashes, 0 hangs; {y['probes']}/{y['probes']} executable-tag files refused")


def _burn_rate_probes():
    base = {"id": "probe", "name": "probe", "propellant": "KNSB", "source": "planted probe record (PRP-07 test)",
            "ranges": [{"p_min_Pa": 1e5, "p_max_Pa": 1e7, "a_m_s_Pa_n": 1e-5, "n": 0.4}]}
    extras = [{"formulation": "65/35"}, {"mixing": "x"}, {"casting_temperature_K": 380}, {"cure_time_h": 24},
              {"particle_size_um": 100}, {"oxidizer_grind": "fine"}, {"additives": ["x"]}, {"catalyst": "x"},
              {"preparation": "x"}, {"recipe": {"a": 1}}, {"procedure": "x"}, {"unlisted_field": 1}]
    return [dict(base, id=f"probe-{i:02d}", **e) for i, e in enumerate(extras)]


def d1(eng, data_dir: Path | None = None, guard=None):
    d = data_dir or DATA
    f = d / "burn_rates.json"
    probs = []
    if not f.is_file():
        return False, "data/propellants/burn_rates.json missing"
    doc = json.loads(f.read_text(encoding="utf-8"))
    if guard is None:
        try:
            from rocketstudio.propellants import library as libmod
            guard = libmod.prp07_violations
        except Exception as exc:  # noqa: BLE001
            return False, f"rocketstudio.propellants.library not importable: {exc}"
    v = guard(doc)
    if v:
        probs.append(f"burn_rates.json: {v[0]}")
    recs = doc.get("burn_rates") or []
    if len(recs) < 3:
        probs.append(f"{len(recs)} burn-rate records (need >= 3)")
    for r in recs:
        if not (isinstance(r.get("source"), str) and len(r["source"].strip()) >= 12):
            probs.append(f"{r.get('id')}: no source")
        if r.get("status") == "unavailable":
            if not str(r.get("reason", "")).strip():
                probs.append(f"{r.get('id')}: unavailable without a reason")
            continue
        rng = r.get("ranges") or []
        if not rng:
            probs.append(f"{r.get('id')}: no pressure ranges")
        for x in rng:
            if not (_num(x.get("p_max_Pa")) > _num(x.get("p_min_Pa")) >= 0 and _num(x.get("a_m_s_Pa_n")) > 0
                    and -1 < _num(x.get("n")) < 1 and "verified" in x):
                probs.append(f"{r.get('id')}: bad range {json.dumps(x)[:80]}")
        if "sigma_p_per_K" not in r:
            probs.append(f"{r.get('id')}: temperature sensitivity not stated (a number, or null with a note)")
    probes = _burn_rate_probes()
    accepted = [p["id"] for p in probes if not guard({"burn_rates": [p]})]
    if accepted:
        probs.append(f"guard accepted {len(accepted)} probe records with formulation/manufacturing fields: {', '.join(accepted[:4])}")
    ok, why = need(eng, ENGINE_SOURCE, "thermo source on motor results")
    if not ok:
        probs.append(why)
    else:
        cases = {c.get("name"): c for c in (eng.get("thermo_source") or {}).get("cases") or []}
        for name, kind, badge in (("library_cea", "cea", None), ("library_table", "table", "ESTIMATE"),
                                  ("reference_values", "screening", "ESTIMATE")):
            c = cases.get(name)
            if not c:
                probs.append(f"thermo source case {name}: not measured")
                continue
            if c.get("kind") != kind or not str(c.get("label", "")).strip():
                probs.append(f"{name}: kind {c.get('kind')!r}, label {str(c.get('label'))[:40]!r}")
            if badge and c.get("badge") != badge:
                probs.append(f"{name}: badge {c.get('badge')!r}, expected {badge}")
            if c.get("through_chain") is not True:
                probs.append(f"{name}: combustion properties did not come through rocketstudio.propellants.sources")
            if not str(c.get("burn_rate_source", "")).strip():
                probs.append(f"{name}: burn-rate source not named on the result")
    if probs:
        return False, "; ".join(probs[:4])
    return True, (f"{len(recs)} burn-rate records, each with a source; PRP-07 guard clean, {len(probes)}/{len(probes)} probes "
                  "rejected; motor results name their thermo source (CEA, table, reference values), ESTIMATE on fallbacks")


def p1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "project and CLI")
    if not ok:
        return False, why
    p = eng.get("project") or {}
    probs = []
    if not (p.get("pipeline_status") == "solved" and p.get("credibility_badge") in ("ESTIMATE", "VERIFIED", "OUTSIDE VALIDATED RANGE")):
        probs.append(f"pipeline solve: {p.get('pipeline_status')} / {p.get('credibility_badge')}")
    li = p.get("loss_inputs") or {}
    if li.get("from") != "project" or any(not _num(li.get(k)) > 0 for k in LOSS_INPUTS):
        probs.append(f"loss inputs not taken from the project: {json.dumps(li)[:140]}")
    if p.get("page_preferences_used") is not False:
        probs.append("the Propellants page still keeps the loss inputs in its preferences for a project with a solid motor")
    st = p.get("stale") or {}
    if not (st.get("before") == "solved" and st.get("after_throat_change") == "stale" and st.get("after_undo") == "solved"):
        probs.append(f"stale test: {st}")
    cli = p.get("cli") or {}
    for cmd in ("solve", "simulate", "size", "import-ric", "export"):
        if (cli.get(cmd) or {}).get("exit_code") != 0:
            probs.append(f"CLI {cmd}: {json.dumps(cli.get(cmd))[:100]}")
    if (cli.get("bad_file") or {}).get("exit_code") != 2:
        probs.append("CLI on a malformed file must exit 2 with the error shape")
    if probs:
        return False, "; ".join(probs[:4])
    return True, ("solid module solves through the pipeline and the CLI (solve, simulate, size, import-ric, export); loss "
                  "inputs come from the project; throat change -> stale, undo -> solved")


def j1(eng):
    ok, why = need(eng, ENGINE_SOURCE, "cancel timing")
    if not ok:
        return False, why
    c = eng.get("cancel") or {}
    probs, parts = [], []
    for kind in ("burnback", "sizing"):
        k = c.get(kind) or {}
        ms = [x for x in k.get("cancel_ms") or [] if isinstance(x, (int, float))]
        if len(ms) < CANCEL_SAMPLES_MIN:
            probs.append(f"{kind}: {len(ms)} samples (need >= {CANCEL_SAMPLES_MIN})")
            continue
        if not max(ms) <= CANCEL_MS:
            probs.append(f"{kind}: cancel worst {max(ms):.0f} ms > {CANCEL_MS:g} ms")
        if k.get("ended") != "cancelled" or k.get("result_stored") is not False:
            probs.append(f"{kind}: ended {k.get('ended')!r}, result stored {k.get('result_stored')}")
        if k.get("backend") != "scikit-fmm" and kind == "burnback":
            probs.append(f"burnback cancel measured with {k.get('backend')!r} (the shipped path is scikit-fmm)")
        parts.append(f"{kind} worst {max(ms):.0f} ms of {len(ms)}")
    if probs:
        return False, "; ".join(probs[:3])
    return True, "; ".join(parts) + f" vs <= {CANCEL_MS:g} ms; nothing stored after a cancel"


def a1(gold):
    if not gold:
        return False, f"results/T8/golden.json missing ({RUN_HINT})"
    if not counts(gold, ENGINE_SOURCE):
        return False, f"golden run measured in {gold.get('source')!r}, needs {ENGINE_SOURCE!r}"
    rows = [r for r in gold.get("cases") or [] if str(r.get("id", "")).startswith("V-SOL-")]
    bad = [f"{r.get('id')}: reference {r.get('reference')}, golden {r.get('golden')}" for r in rows
           if r.get("reference") != "pass" or r.get("golden") not in ("pass", "seeded")]
    on_disk = sorted(p.parent.name for p in (ROOT / "validation" / "cases").glob("V-SOL-*/case.yaml"))
    missing = [c for c in on_disk if c not in {r.get("id") for r in rows}]
    if len(rows) < 3 or bad or missing:
        return False, (f"{len(rows)} V-SOL cases ran (need >= 3)" + ("; " + "; ".join(bad[:3]) if bad else "")
                       + (f"; not run: {', '.join(missing)}" if missing else ""))
    return True, f"{len(rows)} V-SOL cases pass their references and golden values (rocketstudio golden run)"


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


def u1():
    import importlib.util
    if importlib.util.find_spec("skfmm") is None:
        return False, "scikit-fmm not importable in this Python (verify_T8.ps1 uses D:\\rocket\\venv; run_T8.ps1 -Stage env installs it)"
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_solid_*.py"))
    tests += sorted(str(p) for p in (ROOT / "engine/tests/fuzz").glob("test_fuzz_*.py"))
    if len(tests) < 5:
        return False, f"only {len(tests)} T8 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t8/test_verify_T8.py")], "t8")
    return code == 0 and _no_skips(tail), tail


def h2(m):
    from run_T8 import code_hash
    if not m:
        return False, f"results/T8/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}"
                  + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def main() -> int:
    eng, om, gold, m = load("engine.json"), load("openmotor.json"), load("golden.json"), load("metrics.json")
    checks = [
        ("K1 BATES Kn vs analytic, fast marching 512^2 (<= 0.5 %)", lambda: k1(eng)),
        ("K2 own fast marching: analytic and scikit-fmm agreement", lambda: k2(eng)),
        ("C1 web-step convergence, 500 vs 1000 (< 0.25 %)", lambda: c1(eng)),
        ("C2 map-size convergence, 512^2 vs 1024^2 (< 0.25 %)", lambda: c2(eng)),
        ("I1 impulse = Isp m_prop g0 (<= 0.5 %)", lambda: i1(eng)),
        ("H1 published hand calculations (R. Nakka)", lambda: h1(eng)),
        ("X1 cross-check vs openMotor, 3 motors (dev-only)", lambda: x1(om)),
        ("G1 grain library and inhibited faces (SOL-02)", lambda: g1(eng)),
        ("B1 ballistics: ignition, tail-off, ranges, Kn, Cf, separation", lambda: b1(eng)),
        ("B2 erosive screening and temperature sensitivity (SOL-06, SOL-11)", lambda: b2(eng)),
        ("S1 case hoop stress and retention screening (SOL-07, STR-03)", lambda: s1(eng)),
        ("Z1 sizing mode: targets compared (SOL-01)", lambda: z1(eng)),
        ("F1 exports .eng .rse .csv .dxf (SOL-10)", lambda: f1(eng)),
        ("R1 .ric import of 5 files", lambda: r1(eng)),
        ("Q1 importer fuzzing (QA-02)", lambda: q1(eng)),
        ("D1 burn-rate data sources, PRP-07, thermo source on results", lambda: d1(eng)),
        ("P1 project inputs, pipeline, stale, CLI", lambda: p1(eng)),
        ("J1 burnback and sizing cancellable (<= 200 ms)", lambda: j1(eng)),
        ("A1 V-SOL validation cases in the golden harness", lambda: a1(gold)),
        ("U1 T8 unit and fuzz tests (scikit-fmm required)", u1),
        ("H2 results current", lambda: h2(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T8: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
