"""Negative and positive tests of verify_T20 (T20 "Checks first"): every measured check refuses cloud sources and data that misses
its threshold by a little, and passes data that meets it. Synthetic inputs only; nothing here measures anything."""

from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T20 as V  # noqa: E402


def _rec(pid: str, value: float = 1.0) -> dict:
    return {"id": pid, "value": value, "std_error": 0.01 * value, "ci_low": 0.98 * value, "ci_high": 1.02 * value, "level": 0.95,
            "unit": "1", "method": "least squares", "points": 3000, "dof": 2996}


def _model(params) -> dict:
    return {"realisations": 100, "level": 0.95, "noise_free": {p: 1e-7 for p in params}, "coverage": {p: 0.95 for p in params},
            "median_half_width_rel": {p: 0.02 for p in params}, "record": [_rec(p) for p in params]}


def good_eng() -> dict:
    eng = {"source": "laptop",
           "calibration": {"models": {m: _model(ps) for m, ps in V.CAL_MODELS.items()}},
           "coldflow": _model(("cd",)),
           "reduction_published": {"case": "V-TST-01", "firing": "A", "primary": True, "total_impulse_Ns": 740.0,
                                   "average_thrust_N": 248.0, "burn_time_s": 3.02, "isp_s": 187.0, "class_letter": "J",
                                   "sample_interval_s": 0.13},
           "reduction_planted": {"records": [{"name": f"r{i}", "rel": {q: 1e-5 for q in V.RED_QUANTITIES}, "burn_samples_off": 0,
                                              "class_equal": True, "residuals": {"rms_N": 1.0}} for i in range(3)]},
           "burn": {"manual_handles_exact": True,
                    "cases": [{"name": f"c{i}", "start_samples_off": 1, "end_samples_off": -1, "tare_err_frac_peak": 1e-4,
                               "noise_sigma": 2.0 if i % 2 else 0.0, "filter_rms_over_sigma": 0.3, "filter_impulse_rel": 1e-4,
                               "filter_peak_shift_samples": 1} for i in range(6)]},
           "fuzz": {"inputs": 2500, "crashes": [], "max_seconds": 0.05,
                    "named": [{"name": f"n{i}", "code": f"E{i}", "expected": f"E{i}"} for i in range(12)],
                    "variants": [{"name": f"v{i}", "max_abs_diff": 0.0} for i in range(6)]},
           "hybrid_export": {"eng": {"roundtrip_identical": True, "header_fields_equal": True, "points": 30, "last_thrust_zero": True,
                                     "has_masses_diameter_length": True, "impulse_rel": 0.001},
                             "rse": {"well_formed": True, "impulse_rel": 0.002, "mass_decreasing": True},
                             "csv": {"columns_si": True, "rows": 500, "roundtrip_rel": 0.0},
                             "dxf": {"reread_max_m": 1e-9, "entities": 12},
                             "texts": {"all_say_hybrid": True, "none_say_solid": True}},
           "testdata_export": {"eng": {"roundtrip_identical": True, "header_fields_equal": True, "points": 30, "last_thrust_zero": True,
                                       "has_masses_diameter_length": True, "impulse_rel": 0.001},
                               "rse": {"well_formed": True, "impulse_rel": 0.002}},
           "module": {k: True for k in ("pipeline_solved", "cli_solved", "result_has_reduction", "result_has_residuals",
                                        "result_has_calibration", "calibration_with_uncertainty", "apply_one_undo_step",
                                        "undo_restores", "stale_on_record_change", "stale_on_mapping_change")},
           "examples": {"hybrid": [{"id": "n2o-htpb", "feed": "n2o_blowdown", "solved": True, "stale": False, "error": None,
                                    "sources": ["x"], "own_data": True},
                                   {"id": "gox-pmma", "feed": "gox_regulated", "solved": True, "stale": False, "error": None,
                                    "sources": ["y"], "own_data": True}]}}
    return eng


def good_ui() -> dict:
    tabs = [f"{p}/{t}" for p, ts in V.NEW_PAGES.items() for t in ts]
    return {"source": "webview2", "console_errors": 0, "external_requests": 0, "hazard_label": V.HAZARD_LABEL,
            "ids": {i: [{"name": "x", "ok": True}] for i in V.T20_IDS},
            "features": {f: True for f in V.UI_FEATURES},
            "page_switch": {k: {"first_ms": 60.0, "later_ms": [40.0] * 5} for k in tabs},
            "contrast": {th: {"samples": 300, "worst_text": 4.8, "worst_line": 3.2, "tabs": tabs} for th in V.THEMES},
            "keyboard": {"tabs": {k: {"reached": 10, "focusable": 10} for k in tabs}, "burn_handles_arrow_keys": True}}


ENG_CHECKS = ("c1", "d1", "r2", "b1", "q1", "f1", "e1", "m1", "s1")
UI_CHECKS = ("p1", "p2", "p3", "p4")


@pytest.mark.parametrize("name", ENG_CHECKS)
def test_engine_checks_pass_on_good_data(name):
    ok, msg = getattr(V, name)(good_eng())
    assert ok, msg


@pytest.mark.parametrize("name", ENG_CHECKS)
def test_engine_checks_refuse_cloud(name):
    eng = good_eng()
    eng["source"] = "cloud"
    ok, msg = getattr(V, name)(eng)
    assert not ok and "only 'laptop' counts" in msg


@pytest.mark.parametrize("name", UI_CHECKS)
def test_ui_checks_pass_and_refuse_cloud(name):
    ok, msg = getattr(V, name)(good_ui())
    assert ok, msg
    ui = good_ui()
    ui["source"] = "chrome-cloud"
    ok, msg = getattr(V, name)(ui)
    assert not ok


def _mut(path, value, base=None):
    d = copy.deepcopy(base or good_eng())
    cur = d
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value
    return d


@pytest.mark.parametrize("path,value,check", [
    (("calibration", "models", "solid_bates", "coverage", "n"), 0.89, "c1"),
    (("calibration", "models", "hybrid_single_port", "noise_free", "a"), 2e-4, "c1"),
    (("calibration", "models", "solid_bates", "realisations"), 99, "c1"),
    (("calibration", "models", "solid_bates", "level"), 0.9, "c1"),
    (("calibration", "models", "solid_bates", "median_half_width_rel", "eta_cf"), 0.26, "c1"),
    (("coldflow", "coverage", "cd"), 0.85, "d1"),
    (("reduction_planted", "records", 0, "rel", "cstar_m_s"), 1.1e-3, "r2"),
    (("reduction_planted", "records", 1, "burn_samples_off"), 2, "r2"),
    (("reduction_planted", "records", 2, "residuals"), None, "r2"),
    (("burn", "cases", 0, "start_samples_off"), 3, "b1"),
    (("burn", "cases", 1, "tare_err_frac_peak"), 0.0021, "b1"),
    (("burn", "cases", 1, "filter_rms_over_sigma"), 0.51, "b1"),
    (("burn", "cases", 1, "filter_impulse_rel"), 0.0011, "b1"),
    (("burn", "cases", 1, "filter_peak_shift_samples"), 3, "b1"),
    (("burn", "manual_handles_exact"), False, "b1"),
    (("fuzz", "inputs"), 1999, "q1"),
    (("fuzz", "crashes"), ["ValueError: x"], "q1"),
    (("fuzz", "max_seconds"), 1.01, "q1"),
    (("fuzz", "named", 3, "code"), "OTHER", "q1"),
    (("hybrid_export", "eng", "impulse_rel"), 0.0051, "f1"),
    (("hybrid_export", "eng", "points"), 33, "f1"),
    (("hybrid_export", "texts", "none_say_solid"), False, "f1"),
    (("hybrid_export", "dxf", "reread_max_m"), 2e-6, "f1"),
    (("testdata_export", "eng", "impulse_rel"), 0.006, "e1"),
    (("module", "apply_one_undo_step"), False, "m1"),
    (("module", "stale_on_mapping_change"), False, "m1"),
    (("examples", "hybrid", 1, "feed"), "constant", "s1"),
    (("examples", "hybrid", 0, "own_data"), False, "s1"),
    (("examples", "hybrid", 0, "stale"), True, "s1"),
])
def test_engine_checks_refuse_near_misses(path, value, check):
    ok, msg = getattr(V, check)(_mut(path, value))
    assert not ok, msg


def test_calibration_record_must_hold_interval():
    eng = good_eng()
    rec = eng["calibration"]["models"]["solid_bates"]["record"][0]
    rec["ci_high"] = rec["value"] * 0.99
    ok, _ = V.c1(eng)
    assert not ok
    eng = good_eng()
    del eng["calibration"]["models"]["hybrid_single_port"]["record"][0]["std_error"]
    ok, _ = V.c1(eng)
    assert not ok


@pytest.mark.parametrize("path,value,check", [
    (("console_errors",), 1, "p1"),
    (("external_requests",), 1, "p1"),
    (("hazard_label",), "guidance", "p1"),
    (("features", "apply_proposal_one_undo"), False, "p1"),
    (("ids", "UX-TD2"), [], "p1"),
    (("ids", "HYB-06"), [{"name": "x", "ok": False}], "p1"),
    (("page_switch", "hybrid/Tank", "first_ms"), 150.0, "p2"),
    (("page_switch", "test-data/Results", "later_ms"), [40.0] * 4, "p2"),
    (("contrast", "light", "worst_text"), 4.49, "p3"),
    (("contrast", "hc-dark", "worst_line"), 2.99, "p3"),
    (("contrast", "dark", "samples"), 199, "p3"),
    (("keyboard", "burn_handles_arrow_keys"), False, "p4"),
    (("keyboard", "tabs", "hybrid/Define", "reached"), 9, "p4"),
])
def test_ui_checks_refuse_near_misses(path, value, check):
    ok, msg = getattr(V, check)(_mut(path, value, good_ui()))
    assert not ok, msg


def _root_with_case(tmp_path: Path, status: str) -> Path:
    root = tmp_path / "repo"
    d = root / "validation" / "cases" / "V-TST-01"
    d.mkdir(parents=True)
    assert (V.TRIM_IMPULSE_TOL, V.TRIM_PEAK_TOL, V.TRIM_CURVES_MIN, V.TRIM_MAX_POINTS, V.TRIM_FRACTION) == (0.005, 0.01, 3, 32, 0.05)
    assert V.TRIM_RULE_TOL_S == 1e-9 and V.TRIM_SNAPSHOT == "build/thrustcurve_bundle"
    case = json.loads((ROOT / "validation/cases/V-TST-01/case.yaml").read_text(encoding="utf-8"))
    case["reference_status"] = status
    (d / "case.yaml").write_text(json.dumps(case), encoding="utf-8")
    shutil.copy(ROOT / "validation/cases/V-TST-01/source.md", d / "source.md")
    return root


def test_r1_refuses_a_doubtful_source(tmp_path):
    ok, msg = V.r1(good_eng(), _root_with_case(tmp_path, "doubtful"))
    assert not ok and "doubtful" in msg


def test_r1_passes_and_refuses_on_an_accepted_source(tmp_path):
    root = _root_with_case(tmp_path, "accepted")
    ok, msg = V.r1(good_eng(), root)
    assert ok, msg
    for k, v in (("total_impulse_Ns", 744.5 * 0.979), ("average_thrust_N", 250.0 * 0.969), ("isp_s", 188 * 0.979),
                 ("burn_time_s", 3.0 + 0.131), ("class_letter", "I")):
        ok, msg = V.r1(_mut(("reduction_published", k), v), root)
        assert not ok, (k, msg)
    ok, _ = V.r1(_mut(("reduction_published", "primary"), False), root)
    assert not ok


def test_r1_on_the_repository_case_is_doubtful_now():
    ok, msg = V.r1(good_eng())
    assert not ok and "FR-T20-01" in msg


def test_x1_on_the_repository():
    ok, msg = V.x1()
    assert ok, msg


def test_x1_refuses_a_third_party_file(tmp_path):
    root = _root_with_case(tmp_path, "doubtful")
    (root / "validation/cases/V-TST-01/J250.eng").write_text("x", encoding="utf-8")
    ok, _ = V.x1(root)
    assert not ok


def test_k1_finds_a_network_import(tmp_path):
    root = tmp_path / "repo"
    (root / "engine/rocketstudio/testdata").mkdir(parents=True)
    (root / "engine/rocketstudio/api").mkdir(parents=True)
    (root / "tools/t20").mkdir(parents=True)
    (root / "engine/rocketstudio/testdata/a.py").write_text("import urllib.request\n", encoding="utf-8")
    (root / "engine/rocketstudio/api/t20.py").write_text("x = 1\n", encoding="utf-8")
    ok, msg = V.k1(root)
    assert not ok and "urllib" in msg


Q2_KNOWN = "'verify_T15' = @('B1'); 'verify_T17' = @('S2'); 'verify_T19' = @('A1', 'B1'); 'verify_T20' = @('R1')"
Q2_TCB = "$env:ROCKETSTUDIO_TC_BUNDLE = 'required'\n        'tcbundle'  = { Stage-TcBundle }\n"


def _q2_root(tmp_path: Path, known: str, env_venv: bool = True, tcb: str = Q2_TCB) -> Path:
    root = tmp_path / "repo"
    (root / "tools").mkdir(parents=True)
    shutil.copy(ROOT / "tools/run_T6.ps1", root / "tools/run_T6.ps1")
    env = "function Stage-Env {\n    PS-File 't2_venv' 'tools\\run_T2.ps1' @('-Stage', 'venv')\n}\n" if env_venv else "function Stage-Env {\n}\n"
    (root / "tools/run_T20.ps1").write_text(env + f"$KnownFailures = @{{ {known} }}\n'verify_T20'\nknown_failures.json\n" + tcb, encoding="utf-8")
    return root


def test_q2_known_failures_exact(tmp_path):
    ok, msg = V.q2(_q2_root(tmp_path, Q2_KNOWN))
    assert ok, msg


@pytest.mark.parametrize("known", ["'verify_T15' = @('B1')", Q2_KNOWN.replace("; 'verify_T20' = @('R1')", ""),
                                   Q2_KNOWN.replace("@('R1')", "@('R1', 'R2')"), Q2_KNOWN.replace("@('A1', 'B1')", "@('B1')"),
                                   Q2_KNOWN.replace(" 'verify_T17' = @('S2');", "")])
def test_q2_refuses_other_known_failures(tmp_path, known):
    ok, _ = V.q2(_q2_root(tmp_path, known))
    assert not ok


def test_q2_needs_the_build_venv_refresh(tmp_path):
    ok, _ = V.q2(_q2_root(tmp_path, Q2_KNOWN, env_venv=False))
    assert not ok


@pytest.mark.parametrize("tcb", ["", Q2_TCB.replace("required", "optional"), Q2_TCB.replace("'tcbundle'", "'other'")])
def test_q2_needs_the_motor_snapshot_in_every_build(tmp_path, tcb):
    ok, msg = V.q2(_q2_root(tmp_path, Q2_KNOWN, tcb=tcb))
    assert not ok and "snapshot" in msg


def test_t1_sources():
    assert V.t1(good_eng(), good_ui())[0]
    assert not V.t1(dict(good_eng(), source="dev"), good_ui())[0]
    assert not V.t1(good_eng(), dict(good_ui(), source="chrome-cloud"))[0]
    assert not V.t1(None, None)[0]


def test_thresholds_as_written():
    assert (V.CAL_LEVEL, V.CAL_REALISATIONS, V.CAL_COVERAGE_MIN, V.CAL_NOISEFREE_TOL) == (0.95, 100, 0.90, 1e-4)
    assert (V.RED_PLANTED_TOL, V.BURN_SAMPLES_TOL, V.TARE_TOL_FRAC_PEAK) == (1e-3, 2, 0.002)
    assert (V.FILTER_RMS_MAX, V.FILTER_IMPULSE_TOL, V.FILTER_PEAK_SHIFT_SAMPLES) == (0.5, 0.001, 2)
    assert (V.FUZZ_MIN, V.ENG_IMPULSE_TOL, V.PAGE_SWITCH_MS, V.TEXT_CONTRAST, V.LINE_CONTRAST) == (2000, 0.005, 150.0, 4.5, 3.0)
    assert V.KNOWN_FAILURES == {"verify_T15": ["B1"], "verify_T17": ["S2"], "verify_T19": ["A1", "B1"], "verify_T20": ["R1"]}
    case = json.loads((ROOT / "validation/cases/V-TST-01/case.yaml").read_text(encoding="utf-8"))
    assert case["tolerance"] == {"total_impulse_rel": 0.02, "average_thrust_rel": 0.03, "burn_time_rel": 0.03,
                                 "burn_time_abs_samples": 1, "isp_rel": 0.02, "class_letter": "equal"}


# ---- R3 (TST-09): a synthetic snapshot laid out as T18's build/thrustcurve_bundle (manifest.json + files/)

def _rasp(n: int, peak: float = 400.0, tail: int = 6, lead: float = 0.02) -> str:
    """A measured-looking curve: noise floor before ignition, rise, regressive burn, long tail-off below 5 %."""
    import math as _m
    lines = ["; synthetic test curve", "T400 54 500 P 0.4 1.2 Test"]
    for i in range(n):
        t = lead + 0.01 * i
        x = i / (n - 1)
        if i < 3:
            f = 0.01 * peak * (i % 2)                      # ignition noise below 5 %
        elif x < 0.85:
            f = peak * (0.6 + 0.4 * _m.exp(-8 * x)) * (1 + 0.02 * _m.sin(37 * i))
        else:
            f = max(peak * 0.5 * (1 - (x - 0.85) / 0.15) ** 3, 0.0)
        lines.append(f"{t:.4f} {f:.3f}")
    lines += [f"{lead + 0.01 * (n + k):.4f} {0.004 * peak:.3f}" for k in range(tail)] + [f"{lead + 0.01 * (n + tail):.4f} 0.0"]
    return "\n".join(lines) + "\n"


def _snapshot(tmp_path: Path, counts=(120, 90, 60, 40), extra=True) -> Path:
    root = tmp_path / "repo"
    d = root / V.TRIM_SNAPSHOT
    (d / "files").mkdir(parents=True)
    files = []
    for i, n in enumerate(counts):
        name = f"c{i}.eng"
        (d / "files" / name).write_text(_rasp(n), encoding="utf-8")
        files.append({"simfile_id": f"sf{i}", "file": name, "format": "RASP", "data_source": "cert"})
    if extra:   # more points but not cert data, and a cert RockSim file: both ignored by the rule
        (d / "files" / "m.eng").write_text(_rasp(500), encoding="utf-8")
        files.append({"simfile_id": "sfm", "file": "m.eng", "format": "RASP", "data_source": "mfr"})
        (d / "files" / "r.rse").write_text("<engine-database/>", encoding="utf-8")
        files.append({"simfile_id": "sfr", "file": "r.rse", "format": "RockSim", "data_source": "cert"})
    (d / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    return root


def _r3_eng(root: Path) -> dict:
    sel, err = V.tst09_selection(root)
    assert not err
    curves = []
    for s in sel:
        a, b, pk = V.trim_rule(s["curve"])
        curves.append({"simfile_id": s["simfile_id"], "max_points": 32, "trim_start_s": a, "trim_end_s": b, "points_raw": s["points"],
                       "points_reduced": 32, "impulse_trimmed_Ns": 1000.0, "impulse_reduced_Ns": 1004.0, "peak_trimmed_N": pk,
                       "peak_reduced_N": pk * 1.005,
                       "eng": {"points": 32, "last_thrust_zero": True, "impulse_rel": 0.004},
                       "rse": {"well_formed": True, "cg_every_point": True, "auto_calc_cg": "0", "mass_not_increasing": True,
                               "impulse_rel": 0.004}})
    return {"source": "laptop", "trim_reduction": {"curves": curves}}


def test_r3_selection_rule(tmp_path):
    sel, err = V.tst09_selection(_snapshot(tmp_path))
    assert not err and [s["simfile_id"] for s in sel] == ["sf0", "sf1", "sf2"]
    assert [s["points"] for s in sel] == [120 + 7, 90 + 7, 60 + 7]


def test_r3_trim_rule_crossings():
    curve = [(0.1, 0.0), (0.2, 10.0), (0.3, 100.0), (0.4, 100.0), (0.5, 10.0), (0.6, 0.0)]
    a, b, pk = V.trim_rule(curve)
    assert pk == 100.0 and a == pytest.approx(0.15) and b == pytest.approx(0.55)
    a, _, _ = V.trim_rule([(0.05, 50.0), (0.1, 100.0), (0.2, 0.0)])       # implicit RASP origin (0, 0)
    assert a == pytest.approx(0.005)


def test_r3_passes_at_the_thresholds(tmp_path):
    root = _snapshot(tmp_path)
    ok, msg = V.r3(_r3_eng(root), root)
    assert ok, msg


@pytest.mark.parametrize("mutate", [
    lambda c: c.update(impulse_reduced_Ns=1005.1),                     # 0.51 % > 0.5 %
    lambda c: c.update(peak_reduced_N=c["peak_trimmed_N"] * 1.0101),     # 1.01 % > 1 %
    lambda c: c.update(points_reduced=33),
    lambda c: c.update(max_points=40),
    lambda c: c.update(trim_start_s=c["trim_start_s"] + 1e-6),
    lambda c: c.update(trim_end_s=c["trim_end_s"] - 1e-6),
    lambda c: c["eng"].update(points=33),
    lambda c: c["eng"].update(last_thrust_zero=False),
    lambda c: c["eng"].update(impulse_rel=0.0051),
    lambda c: c["rse"].update(cg_every_point=False),
    lambda c: c["rse"].update(auto_calc_cg="1"),
    lambda c: c["rse"].update(mass_not_increasing=False),
    lambda c: c["rse"].update(impulse_rel=0.006),
])
def test_r3_refuses_a_curve_off_by_a_little(tmp_path, mutate):
    root = _snapshot(tmp_path)
    eng = _r3_eng(root)
    mutate(eng["trim_reduction"]["curves"][1])
    assert not V.r3(eng, root)[0]


def test_r3_refuses_other_curves_and_too_few(tmp_path):
    root = _snapshot(tmp_path)
    eng = _r3_eng(root)
    eng["trim_reduction"]["curves"][0]["simfile_id"] = "sfm"            # the non-cert file
    assert not V.r3(eng, root)[0]
    eng = _r3_eng(root)
    eng["trim_reduction"]["curves"].pop()
    assert not V.r3(eng, root)[0]


def test_r3_needs_curves_longer_than_the_budget(tmp_path):
    root = _snapshot(tmp_path, counts=(120, 90, 20, 10))                # the third has 27 points <= 32
    ok, msg = V.r3(_r3_eng(root), root)
    assert not ok and "raw points" in msg


def test_r3_needs_the_snapshot_and_the_laptop(tmp_path):
    root = _snapshot(tmp_path)
    eng = _r3_eng(root)
    ok, msg = V.r3(eng, tmp_path / "empty")
    assert not ok and "manifest.json" in msg
    assert not V.r3(dict(eng, source="cloud"), root)[0]


# ---- run_T20's own parts, checked here because only a laptop run would show them wrong


def test_run_every_exported_column_has_a_unit_or_is_a_known_ratio():
    """The CSV of a solved motor, not a list of names: a new column without a unit suffix must be noticed before the laptop round."""
    import run_T20 as R
    x = R.p_hybrid_export()
    assert "liquid_fraction" in x["csv"]["columns"] and x["csv"]["columns_si"] is True, x["csv"]["columns"]
    assert not R.columns_si([*x["csv"]["columns"], "pressure"]) and not R.columns_si(["tank_level"])


def test_run_results_do_not_name_the_product():
    import run_T20 as R
    app = json.loads((ROOT / "shared" / "constants.json").read_text(encoding="utf-8"))["APP_NAME"]
    home = str(Path.home())
    got = R.redact({"head": [f"; {app} 0.1.0 motor"], "tail": json.dumps({"written": home + "\\t.x"}), "n": 1.5, "ok": True, "none": None, "t": (app,)})
    text = json.dumps(got)
    assert app not in text and home not in text and json.dumps(home)[1:-1] not in text, text
    assert got["head"] == ["; <APP_NAME> 0.1.0 motor"] and got["n"] == 1.5 and got["ok"] is True and got["none"] is None
