"""Negative tests for verify_T8: every check FAILs on a planted violation and PASSes on a clean
synthetic measurement (T8 checks-first commit). Run: python -m pytest tools/t8/test_verify_T8.py"""

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import verify_T8 as v  # noqa: E402

SRC = "Some Author, A Title, 2020, Table 1 p. 10"
NAKKA = "R. Nakka, Experimental Rocketry Web Site, some page, Example 2"


def clean() -> dict:
    """A synthetic engine.json on which every check passes."""
    ret_check = {"name": "bolt shear", "formula": "F / (n pi d^2 / 4)", "safety_factor": 3.1}
    return {
        "source": v.ENGINE_SOURCE,
        "kn_analytic": {"map": 512, "backend": "scikit-fmm 2025.6.23", "cases": [
            {"name": "BATES A", "shape": "bates", "path": "fast-marching", "points": 200, "web_fraction": 0.98, "max_rel": 0.0011},
            {"name": "BATES B", "shape": "bates", "path": "fast-marching", "points": 200, "web_fraction": 0.98, "max_rel": 0.002},
            {"name": "Rod and tube", "shape": "rod_tube", "path": "fast-marching", "points": 200, "web_fraction": 0.98, "max_rel": 0.003}]},
        "own_fmm": {"map": 512, "grains": 3, "kn_max_rel_analytic": 0.002, "kn_max_rel_vs_skfmm": 0.001},
        "convergence": {
            "web_steps": [{"motor": m, "coarse": 500, "fine": 1000, "it_coarse_Ns": 1000.0, "it_fine_Ns": 1000.5} for m in "abc"],
            "map_size": [{"motor": m, "coarse": 512, "fine": 1024, "it_coarse_Ns": 1000.0, "it_fine_Ns": 1001.0} for m in "abc"]},
        "impulse": [{"motor": m, "transients": t, "it_vac_Ns": 1500.0 * 900.0 * 1.6 / 1440.0 * 1.001, "cstar_m_s": 900.0,
                     "cf_vac": 1.6, "m_prop_geometry_kg": 1500.0 / 1440.0} for m in "ab" for t in (True, False)],
        "hand_calc": [{"id": h, "citation": NAKKA, "rows": [{"quantity": "q", "ours": 100.3, "published": 100.0}]}
                      for h in v.HAND_IDS],
        "grains": {"shapes": [{"shape": s, "path": "fast-marching" if s in v.FMM_SHAPES else "analytic", "web_m": 0.01,
                               "area_initial_m2": 0.02, "points": 100, "volume_rel": 0.001} for s in v.SHAPES],
                   "inhibited": [{"case": c, "rel": 0.0} for c in ("none", "forward", "both")]},
        "ballistics": {
            "ignition": {"criterion": 0.90, "p_end_over_first_quasi_steady": 0.90, "t_ignition_s": 0.012},
            "burn_end": {"criterion": 0.02, "thrust_end_over_peak": 0.0195, "thrust_before_end_over_peak": 0.021, "t_tailoff_s": 0.03},
            "ranges": {"ranges": 5, "ranges_used": 3, "all_points_in_own_range": True},
            "channels": ["t_s", "kn", "mass_flux_kg_m2s", "port_to_throat", "burn_rate_m_s", "pc_Pa", "thrust_vac_N",
                         "thrust_amb_N", "cf_amb"],
            "thrust": {"vac_minus_amb_rel": 1e-13},
            "separation": {"overexpanded_flag": True, "adapted_flag": False}},
        "erosive": {"with_viscosity": {"status": "screened", "method": "Mukunda and Paul 1997", "label": "ESTIMATE",
                                       "max_ratio": 1.08, "formula_rel": 0.0},
                    "without_viscosity": {"status": "skipped", "reason": "no gas viscosity was given", "max_ratio": None}},
        "temperature": {"T_nominal_K": 293.0, "delta_K": 25.0, "peak_pc_Pa": {"hot": 5.5e6, "nominal": 5.0e6, "cold": 4.6e6},
                        "hot_ratio_rel": 0.001, "cold_ratio_rel": 0.001, "case_check_uses": "hot"},
        "case": {"hoop_rel": 0.0, "pressure_from": "hot", "sf_target": 2.0, "sf_warn": 1.5,
                 "states": {"above_target": "ok", "between": "below-target", "below_warn": "warn"},
                 "retention": {"force_rel": 0.0,
                               "bolts": {"label": "ESTIMATE", "checks": [ret_check] * 4},
                               "snap_ring": {"label": "ESTIMATE", "checks": [ret_check] * 3}}},
        "sizing": {"proposal": {"segments": 4, "throat_diameter_m": 0.012, "expansion_ratio": 6.0, "segment_length_m": 0.09,
                                "core_diameter_m": 0.02},
                   "comparison": [{"target": "total_impulse_Ns", "asked": 1000.0, "result": 1010.0, "deviation": 0.01, "met": True},
                                  {"target": "burn_time_s", "asked": 2.0, "result": 2.05, "deviation": 0.025, "met": True},
                                  {"target": "max_pc_Pa", "asked": 6e6, "result": 5.8e6, "deviation": -0.033, "met": True},
                                  {"target": "grain_od_m", "asked": 0.05, "result": 0.05, "deviation": 0.0, "met": True}],
                   "peak_checked_at": "hot"},
        "files": {"eng": {"roundtrip_identical": True, "header_fields_equal": True, "points": 32, "last_thrust_zero": True,
                          "has_masses_diameter_length": True, "impulse_rel": 0.001},
                  "rse": {"well_formed": True, "impulse_rel": 0.001, "mass_decreasing": True},
                  "csv": {"columns_si": True, "rows": 600, "roundtrip_rel": 0.0},
                  "dxf": {"reread_max_m": 1e-9, "entities": 6, "drawings": ["section", "port"]}},
        "ric": {"files": [{"file": f"m{i}.ric", "imported": True, "simulated": True, "it_Ns": 500.0, "grain_types": [t]}
                          for i, t in enumerate(("BATES", "Finocyl", "Moon Burner", "Rod and Tube", "Star Grain"))],
                "unsupported": {"refused": True, "error_code": "RIC_UNSUPPORTED_GRAIN", "names_grain": True},
                "python_tags_executed": False},
        "fuzz": {**{i: {"inputs": 2000, "typed_errors": 1700, "accepted": 300, "other_exceptions": 0, "timeouts": 0}
                    for i in v.IMPORTERS},
                 "yaml_tags": {"probes": 6, "refused": 6, "side_effects": 0}},
        "thermo_source": {"cases": [
            {"name": "library_cea", "kind": "cea", "label": "NASA CEA 3.3.4", "badge": "VERIFIED", "through_chain": True, "burn_rate_source": SRC},
            {"name": "library_table", "kind": "table", "label": "Embedded table (KNSB)", "badge": "ESTIMATE", "through_chain": True, "burn_rate_source": SRC},
            {"name": "reference_values", "kind": "screening", "label": "Screening estimate", "badge": "ESTIMATE", "through_chain": True, "burn_rate_source": SRC}]},
        "project": {"pipeline_status": "solved", "credibility_badge": "ESTIMATE",
                    "loss_inputs": {"from": "project", "throat_diameter_m": 0.012, "half_angle_rad": 0.26, "time_s": 2.0, "lstar_m": 1.2},
                    "page_preferences_used": False,
                    "stale": {"before": "solved", "after_throat_change": "stale", "after_undo": "solved"},
                    "cli": {**{c: {"exit_code": 0} for c in ("solve", "simulate", "size", "import-ric", "export")},
                            "bad_file": {"exit_code": 2}}},
        "cancel": {"burnback": {"cancel_ms": [20, 30, 25, 40, 35], "ended": "cancelled", "result_stored": False, "backend": "scikit-fmm"},
                   "sizing": {"cancel_ms": [50, 60, 55, 70, 65], "ended": "cancelled", "result_stored": False}},
    }


def clean_om() -> dict:
    return {"source": v.OM_SOURCE, "openmotor_commit": "dcc7fd62045d", "bundled": False,
            "motors": [{"name": n, "ours": {"pc_max_Pa": 5.05e6, "it_Ns": 1005.0, "burn_time_s": 2.02},
                        "openmotor": {"pc_max_Pa": 5.0e6, "it_Ns": 1000.0, "burn_time_s": 2.0}} for n in "abc"]}


def put(d: dict, path: str, value):
    """Set d[a][b][0][c] from 'a.b.0.c' on a deep copy."""
    d = copy.deepcopy(d)
    cur = d
    keys = path.split(".")
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    last = keys[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    elif value is KeyError:
        cur.pop(last)
    else:
        cur[last] = value
    return d


ENGINE_CASES = [
    # (check, path, bad value)
    ("k1", "kn_analytic.cases.0.max_rel", 0.0051),
    ("k1", "kn_analytic.cases.2.max_rel", 0.02),
    ("k1", "kn_analytic.map", 1024),
    ("k1", "kn_analytic.backend", "own-fmm"),
    ("k1", "kn_analytic.cases.1.shape", "moon"),
    ("k1", "kn_analytic.cases.0.path", "analytic"),
    ("k1", "kn_analytic.cases.0.web_fraction", 0.5),
    ("k1", "kn_analytic.cases.0.max_rel", None),
    ("k2", "own_fmm.kn_max_rel_analytic", 0.006),
    ("k2", "own_fmm.kn_max_rel_vs_skfmm", 0.006),
    ("k2", "own_fmm.grains", 1),
    ("c1", "convergence.web_steps.1.it_fine_Ns", 1003.0),
    ("c1", "convergence.web_steps.0.fine", 600),
    ("c1", "convergence.web_steps", []),
    ("c2", "convergence.map_size.2.it_coarse_Ns", 990.0),
    ("c2", "convergence.map_size.0.coarse", 256),
    ("i1", "impulse.0.it_vac_Ns", 1500.0 * 1.006),
    ("i1", "impulse.3.m_prop_geometry_kg", 1.2),
    ("i1", "impulse", []),
    ("h1", "hand_calc.0.rows.0.ours", 101.1),
    ("h1", "hand_calc.1.citation", ""),
    ("h1", "hand_calc.2.id", "something-else"),
    ("h1", "hand_calc.2.rows", []),
    ("g1", "grains.shapes.2.volume_rel", 0.006),
    ("g1", "grains.shapes.4.web_m", 0.0),
    ("g1", "grains.shapes.6.shape", "x"),
    ("g1", "grains.shapes.3.path", "analytic"),
    ("g1", "grains.inhibited.1.rel", 1e-3),
    ("g1", "grains.inhibited", []),
    ("b1", "ballistics.ignition.p_end_over_first_quasi_steady", 0.85),
    ("b1", "ballistics.ignition.criterion", 0.8),
    ("b1", "ballistics.burn_end.thrust_end_over_peak", 0.05),
    ("b1", "ballistics.burn_end.criterion", 0.05),
    ("b1", "ballistics.burn_end.t_tailoff_s", 0.0),
    ("b1", "ballistics.ranges.all_points_in_own_range", False),
    ("b1", "ballistics.ranges.ranges_used", 1),
    ("b1", "ballistics.channels", ["t_s", "pc_Pa"]),
    ("b1", "ballistics.thrust.vac_minus_amb_rel", 1e-3),
    ("b1", "ballistics.separation.overexpanded_flag", False),
    ("b1", "ballistics.separation.adapted_flag", True),
    ("b2", "erosive.without_viscosity.status", "screened"),
    ("b2", "erosive.without_viscosity.max_ratio", 1.0),
    ("b2", "erosive.without_viscosity.reason", ""),
    ("b2", "erosive.with_viscosity.label", "VERIFIED"),
    ("b2", "erosive.with_viscosity.method", "Lenoir-Robillard"),
    ("b2", "erosive.with_viscosity.formula_rel", 0.01),
    ("b2", "temperature.delta_K", 20.0),
    ("b2", "temperature.peak_pc_Pa.hot", 4.9e6),
    ("b2", "temperature.hot_ratio_rel", 0.02),
    ("b2", "temperature.case_check_uses", "nominal"),
    ("s1", "case.hoop_rel", 0.01),
    ("s1", "case.pressure_from", "nominal"),
    ("s1", "case.sf_warn", 1.25),
    ("s1", "case.states.below_warn", "ok"),
    ("s1", "case.retention.bolts.label", "VERIFIED"),
    ("s1", "case.retention.snap_ring.checks", []),
    ("s1", "case.retention.force_rel", 0.1),
    ("z1", "sizing.comparison.0.deviation", 0.03),
    ("z1", "sizing.comparison.1.deviation", -0.06),
    ("z1", "sizing.comparison.2.result", 6.1e6),
    ("z1", "sizing.comparison.3.deviation", 0.01),
    ("z1", "sizing.comparison.1.target", "x"),
    ("z1", "sizing.proposal.throat_diameter_m", 0.0),
    ("z1", "sizing.peak_checked_at", "nominal"),
    ("f1", "files.eng.roundtrip_identical", False),
    ("f1", "files.eng.points", 40),
    ("f1", "files.eng.impulse_rel", 0.01),
    ("f1", "files.eng.has_masses_diameter_length", False),
    ("f1", "files.rse.well_formed", False),
    ("f1", "files.csv.columns_si", False),
    ("f1", "files.dxf.reread_max_m", 1e-5),
    ("f1", "files.dxf.drawings", ["section"]),
    ("r1", "ric.files.0.simulated", False),
    ("r1", "ric.files.4.imported", False),
    ("r1", "ric.unsupported.refused", False),
    ("r1", "ric.unsupported.error_code", "KEYERROR"),
    ("r1", "ric.python_tags_executed", True),
    ("q1", "fuzz.eng.inputs", 500),
    ("q1", "fuzz.ric.other_exceptions", 1),
    ("q1", "fuzz.dxf.timeouts", 2),
    ("q1", "fuzz.eng.typed_errors", 0),
    ("q1", "fuzz.yaml_tags.refused", 5),
    ("q1", "fuzz.yaml_tags.side_effects", 1),
    ("p1", "project.pipeline_status", "failed"),
    ("p1", "project.loss_inputs.from", "page preferences"),
    ("p1", "project.loss_inputs.lstar_m", None),
    ("p1", "project.page_preferences_used", True),
    ("p1", "project.stale.after_throat_change", "solved"),
    ("p1", "project.cli.size.exit_code", 1),
    ("p1", "project.cli.bad_file.exit_code", 0),
    ("j1", "cancel.burnback.cancel_ms", [20, 30, 25, 40, 250]),
    ("j1", "cancel.sizing.cancel_ms", [50, 60]),
    ("j1", "cancel.sizing.result_stored", True),
    ("j1", "cancel.burnback.ended", "done"),
    ("j1", "cancel.burnback.backend", "own-fmm"),
]


@pytest.mark.parametrize("name", ["k1", "k2", "c1", "c2", "i1", "h1", "g1", "b1", "b2", "s1", "z1", "f1", "r1", "q1", "p1", "j1"])
def test_clean_passes_and_source_is_required(name):
    fn = getattr(v, name)
    ok, msg = fn(clean())
    assert ok, msg
    assert not fn(None)[0]
    assert not fn(dict(clean(), source="cloud-dry-run"))[0]


@pytest.mark.parametrize("name,path,bad", ENGINE_CASES, ids=[f"{c[0]}:{c[1]}" for c in ENGINE_CASES])
def test_planted_violation_fails(name, path, bad):
    ok, msg = getattr(v, name)(put(clean(), path, bad))
    assert not ok, f"{name} passed with {path} = {bad!r}: {msg}"


def test_I1_needs_both_modes():
    d = clean()
    for r in d["impulse"]:
        r["transients"] = True
    assert not v.i1(d)[0]


def test_thresholds_are_the_plan_values():
    assert (v.KN_TOL, v.CONV_TOL, v.IMPULSE_TOL) == (0.005, 0.0025, 0.005)
    assert (v.OM_PC_TOL, v.OM_IT_TOL, v.OM_TB_TOL, v.OM_MOTORS_MIN) == (0.03, 0.02, 0.03, 3)
    assert (v.MAP_DEFAULT, v.MAP_FINE, v.WEB_DEFAULT, v.WEB_FINE) == (512, 1024, 500, 1000)
    assert (v.IGNITION_FRACTION, v.BURN_END_FRACTION, v.SF_TARGET, v.SF_WARN) == (0.90, 0.02, 2.0, 1.5)
    assert (v.T_NOMINAL_K, v.T_DELTA_K, v.CANCEL_MS, v.RIC_MIN, v.FUZZ_MIN) == (293.0, 25.0, 200.0, 5, 2000)
    assert len(v.SHAPES) == 10


# ------------------------------------------------------------------ X1 openMotor

def test_X1_pass_and_negatives():
    assert v.x1(clean_om())[0]
    assert not v.x1(None)[0]
    assert not v.x1(dict(clean_om(), source="laptop"))[0]
    for path, bad in (("motors.0.ours.pc_max_Pa", 5.2e6), ("motors.1.ours.it_Ns", 1025.0), ("motors.2.ours.burn_time_s", 2.07),
                      ("motors.2.ours.burn_time_s", None), ("openmotor_commit", ""), ("bundled", True)):
        ok, msg = v.x1(put(clean_om(), path, bad))
        assert not ok, f"{path}: {msg}"
    two = clean_om()
    two["motors"] = two["motors"][:2]
    assert not v.x1(two)[0]


# ------------------------------------------------------------------ D1 data rules

def guard(doc):
    """A stand-in for prp07_violations: only the allowed burn-rate keys."""
    allowed = {"schema", "description", "date", "burn_rates", "id", "name", "propellant", "source", "note", "ranges",
               "p_min_Pa", "p_max_Pa", "a_m_s_Pa_n", "n", "verified", "sigma_p_per_K", "T_ref_K", "status", "reason"}
    out = []

    def walk(x, p=""):
        if isinstance(x, dict):
            for k, val in x.items():
                if k not in allowed:
                    out.append(f"{p}/{k}: not allowed")
                walk(val, f"{p}/{k}")
        elif isinstance(x, list):
            for i, val in enumerate(x):
                walk(val, f"{p}[{i}]")
    walk(doc)
    return out


@pytest.fixture()
def data(tmp_path):
    d = tmp_path / "propellants"
    d.mkdir(parents=True)
    rng = [{"p_min_Pa": 1e5, "p_max_Pa": 4e6, "a_m_s_Pa_n": 1e-5, "n": 0.4, "verified": False},
           {"p_min_Pa": 4e6, "p_max_Pa": 1e7, "a_m_s_Pa_n": 2e-5, "n": 0.35, "verified": True}]
    recs = [{"id": f"p{i}", "name": f"p{i}", "propellant": "KNSB", "source": SRC, "ranges": rng, "sigma_p_per_K": None,
             "note": "temperature sensitivity not published"} for i in range(3)]
    recs.append({"id": "apcp", "name": "APCP", "propellant": "APCP generic", "source": SRC, "status": "unavailable",
                 "reason": "depends on the formulation"})
    (d / "burn_rates.json").write_text(json.dumps({"schema": "x", "burn_rates": recs}))
    return d


def edit(path: Path, fn):
    doc = json.loads(path.read_text())
    fn(doc)
    path.write_text(json.dumps(doc))


def test_D1_pass_and_negatives(data):
    ok, msg = v.d1(clean(), data, guard)
    assert ok, msg
    assert not v.d1(None, data, guard)[0]
    assert not v.d1(clean(), data, lambda doc: [])[0]                 # a guard that accepts the probes
    for path, bad in (("thermo_source.cases.1.badge", "VERIFIED"), ("thermo_source.cases.2.kind", "cea"),
                      ("thermo_source.cases.0.through_chain", False), ("thermo_source.cases.1.label", ""),
                      ("thermo_source.cases.2.burn_rate_source", ""), ("thermo_source.cases", [])):
        assert not v.d1(put(clean(), path, bad), data, guard)[0], path
    for fn in (lambda d: d["burn_rates"][0].pop("source"),
               lambda d: d["burn_rates"][1]["ranges"][0].update(n=1.2),
               lambda d: d["burn_rates"][1]["ranges"][0].pop("verified"),
               lambda d: d["burn_rates"][2].pop("sigma_p_per_K"),
               lambda d: d["burn_rates"][3].pop("reason"),
               lambda d: d["burn_rates"][0].update(mixing="stir"),
               lambda d: d.update(burn_rates=d["burn_rates"][:2])):
        f = data / "burn_rates.json"
        keep = f.read_text()
        edit(f, fn)
        assert not v.d1(clean(), data, guard)[0]
        f.write_text(keep)
    (data / "burn_rates.json").unlink()
    assert not v.d1(clean(), data, guard)[0]


# ------------------------------------------------------------------ A1 golden cases

def test_A1_pass_and_negatives():
    on_disk = sorted(p.parent.name for p in (ROOT / "validation" / "cases").glob("V-SOL-*/case.yaml"))
    ids = on_disk if len(on_disk) >= 3 else ["V-SOL-01", "V-SOL-02", "V-SOL-03"]
    gold = {"source": v.ENGINE_SOURCE, "cases": [{"id": i, "reference": "pass", "golden": "pass"} for i in ids]}
    if on_disk and len(on_disk) < 3:
        pytest.skip("fewer than 3 V-SOL cases on disk yet")
    assert v.a1(gold)[0], v.a1(gold)[1]
    assert not v.a1(None)[0]
    assert not v.a1(dict(gold, source="cloud-dry-run"))[0]
    assert not v.a1(put(gold, "cases.0.reference", "fail"))[0]
    assert not v.a1(put(gold, "cases.1.golden", "fail"))[0]
    assert not v.a1(dict(gold, cases=gold["cases"][:2]))[0]
