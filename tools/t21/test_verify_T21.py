"""Negative and positive tests of verify_T21 (T21 "Checks first"): every measured check refuses cloud sources and data that misses
its threshold by a little, and passes data that meets it. Synthetic inputs only; nothing here measures anything."""

from __future__ import annotations

import copy
import json
import math
import random
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T21 as V  # noqa: E402

ANALYTIC = {"S": [0.31390519114781146, 0.4424111447900409, 0.0], "ST": [0.5575888552099592, 0.4424111447900409, 0.24368366406214773]}


def _rec(pid: str, value: float = 1e-10) -> dict:
    return {"id": pid, "value": value, "std_error": 0.05 * value, "ci_low": 0.9 * value, "ci_high": 1.1 * value, "level": 0.95,
            "unit": "m/(s Pa)", "method": "closed form", "points": 2000, "dof": 1999}


def _running(xs):
    means, sds, m, s2 = [], [], 0.0, 0.0
    for k, x in enumerate(xs, 1):
        d = x - m
        m += d / k
        s2 += d * (x - m)
        means.append(m)
        sds.append(math.sqrt(s2 / (k - 1)) if k > 1 else None)
    return means, sds


def _conv(seed: int, n: int, band: float) -> tuple[dict, int | None]:
    rnd = random.Random(seed)
    a = [800.0 + 20.0 * rnd.gauss(0, 1) for _ in range(n)]
    d = [300.0 + 40.0 * abs(rnd.gauss(0, 1)) for _ in range(n)]
    am, asd = _running(a)
    dm, dsd = _running(d)
    conv = {"apogee_mean": am, "apogee_sd": asd, "distance_mean": dm, "distance_sd": dsd}
    k = V.first_stop(conv, band, V.AUTOSTOP_WINDOW, V.AUTOSTOP_MIN_RUNS)
    if k is not None:
        conv = {key: v[:k] for key, v in conv.items()}
        conv["stop"] = {"k": k}
    return conv, k


def _as_run(seed, band, workers, cap=6000):
    conv, k = _conv(seed, cap, band)
    return {"seed": seed, "band": band, "workers": workers, "window": 100, "min_runs": 200, "cap": cap, "convergence": conv,
            "stop_k": k, "stop_index": k, "runs_ok": k or cap, "runs_failed": 0, "digest": f"d{seed}-{band}",
            "repeat_digest": f"d{seed}-{band}", "repeat_stop_k": k}


def _sens_rows(inputs):
    return [{"input": i, "S": 0.5 - 0.1 * j, "ST": 0.6 - 0.1 * j, "S_ci": [0.4 - 0.1 * j, 0.6 - 0.1 * j],
             "ST_ci": [0.5 - 0.1 * j, 0.7 - 0.1 * j]} for j, i in enumerate(inputs)]


def good_eng() -> dict:
    inputs = ["wind", "thrust_scale", "drag_scale"]
    split = {o: {"shares": {"motor": 0.6, "rocket": 0.2, "launch": 0.05, "weather": 0.1, "recovery": 0.0, "other": 0.05},
                 "text": "apogee 1,840 +- 95 m, of which +- 60 m from the motor"} for o in V.MC06_OUTPUTS}
    lhs_inputs = [{"id": k, "kind": k, "continuous": k != "custom", "u_one_per_stratum": True, "value_one_per_stratum": True}
                  for k in V.LHS_KINDS]
    corr_cases = []
    for name, ids in (("mass_cg", ["structure_mass", "structure_cg"]), ("three", ["a", "b", "c"]), ("neg", ["a", "b"])):
        t = [[1.0 if i == j else 0.5 for j in range(len(ids))] for i in range(len(ids))]
        for samp in ("random", "lhs"):
            for s in range(5):
                corr_cases.append({"matrix": name, "ids": ids, "sampling": samp, "seed": s, "N": 1000, "target": t,
                                   "achieved": [[x + (0.01 if i != j else 0.0) for j, x in enumerate(r)] for i, r in enumerate(t)],
                                   "marginals_identical": True})
    runs = [_as_run(s, b, w) for s in (1, 2) for b in V.AUTOSTOP_BANDS for w in (1, 4)]
    return {"source": "laptop",
            "sobol_ishigami": {"N": 65536, "estimators": "Saltelli 2010 (first order), Jansen 1999 (total)", "analytic": ANALYTIC,
                               "rows": [{"seed": s, "S": [x + 0.005 for x in ANALYTIC["S"]], "ST": [x - 0.005 for x in ANALYTIC["ST"]],
                                         "S_ci": [[0, 1]] * 3, "ST_ci": [[0, 1]] * 3, "level": 0.95, "bootstrap": 1000}
                                        for s in range(1, 6)]},
            "sensitivity": {"inputs": inputs, "dispersed_groups": inputs, "N": 128, "dropped": 0, "level": 0.95, "bootstrap": 1000,
                            "outputs": {o: {"rows": _sens_rows(inputs)} for o in V.SENS_OUTPUTS}, "digest": "x", "repeat_digest": "x"},
            "lhs": {"cases": [{"N": n, "seed": s, "inputs": lhs_inputs} for n in V.LHS_NS for s in range(5)]},
            "correlation": {"cases": corr_cases,
                            "refused": [{"name": f"np{i}", "expected": V.CORR_NOT_PSD_CODE, "code": V.CORR_NOT_PSD_CODE} for i in range(3)]
                            + [{"name": "asym", "expected": V.CORR_INVALID_CODE, "code": V.CORR_INVALID_CODE}]},
            "autostop": {"runs": runs, "never": {"stop_k": None, "runs_done": 500, "cap": 500}},
            "mc06": {"N": 1000, "only_motor_on": True,
                     "motor_rows": [{"id": "burn_rate_a", "from": "test_data"}, {"id": "grain_temperature", "from": "grain_temperature"}],
                     "outputs": {o: {"sigma_mc": 10.5, "sigma_lin": 10.0} for o in V.MC06_OUTPUTS},
                     "split_motor_only": split, "split_all": split},
            "tst08": {"realisations": 100, "level": 0.95, "coverage": 0.94, "noise_free_rel": 1e-7, "median_half_width_rel": 0.08,
                      "generator": "our solver with a known coefficient", "record": _rec("erosion_coeff")},
            "sol12_zero": {"base_commit": "a" * 40, "motors": [{"name": f"m{i}", "base": f"h{i}", "absent": f"h{i}", "zero": f"h{i}"}
                                                             for i in range(5)]},
            "sol12_constant": {"motors": [{"name": "a", "transients": True, "steps": 600, "area_max_rel": 2e-16, "kn_max_rel": 0.0,
                                           "pc_max_eroded_Pa": 4.9e6, "pc_max_uneroded_Pa": 5.0e6},
                                          {"name": "b", "transients": False, "steps": 500, "area_max_rel": 1e-15, "kn_max_rel": 1e-16,
                                           "pc_max_eroded_Pa": 4.0e6, "pc_max_uneroded_Pa": 4.2e6}]},
            "old_projects": {"projects": [{"name": "t16", "engine": e, "base_digest": "q", "now_digest": "q", "base_stats": "s",
                                           "now_stats": "s"} for e in ("3dof", "6dof")],
                             "defaults": {"sampling": "random", "correlation": None, "auto_stop": None}},
            "module": {k: True for k in ("sensitivity_in_result", "split_in_result", "autostop_in_result", "lhs_selectable",
                                         "random_default", "correlation_error_via_api", "ric_erosion_imported", "erosion_fit_in_result",
                                         "erosion_apply_one_undo", "erosion_undo_restores", "erosion_stale_on_change",
                                         "motor_rows_from_test_data")}}


def good_om() -> dict:
    return {"source": "laptop-openmotor", "openmotor_commit": "dcc7fd62045d", "bundled": False,
            "motors": [{"name": n, "erosion_coeff_m_s_Pa": 1e-10, "ours": {"throat_growth_m": 0.002}, "openmotor_errors": [],
                        "rel": {"pc_max_Pa": 0.01, "it_Ns": 0.01, "burn_time_s": 0.01}} for n in ("a.ric", "b.ric")]}


def good_ui() -> dict:
    return {"source": "webview2", "console_errors": 0, "external_requests": 0,
            "ids": {i: [{"name": "x", "ok": True}] for i in V.T21_IDS},
            "features": {f: True for f in V.UI_FEATURES},
            "page_switch": {k: {"first_ms": 60.0, "later_ms": [40.0] * 5} for k in V.NEW_TABS},
            "contrast": {th: {"samples": 300, "worst_text": 4.8, "worst_line": 3.2, "tabs": list(V.NEW_TABS)} for th in V.THEMES},
            "keyboard": {"tabs": {k: {"reached": 10, "focusable": 10} for k in V.NEW_TABS}, "tornado_bar_keyboard": True}}


ENG_CHECKS = ("s1", "l1", "c1", "a1", "m6", "f1", "z1", "z2", "d1", "m1")
UI_CHECKS = ("p1", "p2", "p3", "p4")


def test_the_synthetic_autostop_runs_stop():
    assert all(r["stop_k"] is not None for r in good_eng()["autostop"]["runs"])


def test_e1_passes_on_good_data():
    ok, msg = V.e1(good_eng())
    assert ok, msg


@pytest.mark.parametrize("name", ENG_CHECKS)
def test_engine_checks_pass_on_good_data(name):
    ok, msg = getattr(V, name)(good_eng())
    assert ok, msg


@pytest.mark.parametrize("name", ENG_CHECKS + ("e1",))
def test_engine_checks_refuse_cloud(name):
    eng = good_eng()
    eng["source"] = "cloud"
    ok, msg = getattr(V, name)(eng)
    assert not ok and "only 'laptop' counts" in msg


def test_o1_passes_and_refuses_cloud():
    ok, msg = V.o1(good_om())
    assert ok, msg
    ok, msg = V.o1(dict(good_om(), source="cloud-openmotor"))
    assert not ok


@pytest.mark.parametrize("name", UI_CHECKS)
def test_ui_checks_pass_and_refuse_cloud(name):
    ok, msg = getattr(V, name)(good_ui())
    assert ok, msg
    ui = good_ui()
    ui["source"] = "chrome-cloud"
    ok, msg = getattr(V, name)(ui)
    assert not ok


def _mut(path, value, base=None):
    d = copy.deepcopy(base if base is not None else good_eng())
    cur = d
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value
    return d


@pytest.mark.parametrize("path,value,check", [
    (("sobol_ishigami", "rows", 0, "S", 0), ANALYTIC["S"][0] + 0.0201, "e1"),
    (("sobol_ishigami", "rows", 4, "ST", 2), ANALYTIC["ST"][2] - 0.021, "e1"),
    (("sobol_ishigami", "N"), 65535, "e1"),
    (("sobol_ishigami", "rows", 1, "bootstrap"), 499, "e1"),
    (("sobol_ishigami", "rows", 1, "level"), 0.9, "e1"),
    (("sobol_ishigami", "rows", 2, "S_ci"), [[0, 1]] * 2, "e1"),
    (("sobol_ishigami", "analytic", "S", 1), 0.44, "e1"),
    (("sensitivity", "dispersed_groups"), ["wind", "thrust_scale"], "s1"),
    (("sensitivity", "dropped"), 2, "s1"),
    (("sensitivity", "repeat_digest"), "y", "s1"),
    (("sensitivity", "outputs", "landing_distance_m"), None, "s1"),
    (("sensitivity", "bootstrap"), 100, "s1"),
    (("lhs", "cases", 0, "inputs", 0, "u_one_per_stratum"), False, "l1"),
    (("lhs", "cases", 7, "inputs", 1, "value_one_per_stratum"), False, "l1"),
    (("correlation", "cases", 0, "achieved", 0, 1), 0.5201, "c1"),
    (("correlation", "cases", 3, "marginals_identical"), False, "c1"),
    (("correlation", "cases", 3, "N"), 999, "c1"),
    (("correlation", "refused", 0, "code"), "MC_CORRELATION_INVALID", "c1"),
    (("autostop", "runs", 0, "stop_k"), None, "a1"),
    (("autostop", "runs", 1, "repeat_digest"), "other", "a1"),
    (("autostop", "runs", 2, "window"), 50, "a1"),
    (("autostop", "never", "stop_k"), 300, "a1"),
    (("mc06", "outputs", "apogee_agl_m", "sigma_mc"), 11.01, "m6"),
    (("mc06", "outputs", "max_speed_m_s", "sigma_mc"), 8.99, "m6"),
    (("mc06", "split_all", "apogee_agl_m", "shares", "other"), 0.05 + 2e-9, "m6"),
    (("mc06", "motor_rows"), [{"id": "a", "from": "test_data"}], "m6"),
    (("mc06", "only_motor_on"), False, "m6"),
    (("mc06", "N"), 999, "m6"),
    (("tst08", "coverage"), 0.89, "f1"),
    (("tst08", "noise_free_rel"), 1.01e-4, "f1"),
    (("tst08", "median_half_width_rel"), 0.26, "f1"),
    (("tst08", "realisations"), 99, "f1"),
    (("tst08", "record", "std_error"), None, "f1"),
    (("sol12_zero", "motors", 2, "zero"), "other", "z1"),
    (("sol12_zero", "motors", 4), {"name": "m4", "base": None, "absent": None, "zero": None}, "z1"),
    (("sol12_zero", "base_commit"), "abc", "z1"),
    (("sol12_constant", "motors", 0, "area_max_rel"), 1.1e-9, "z2"),
    (("sol12_constant", "motors", 1, "kn_max_rel"), 2e-12, "z2"),
    (("sol12_constant", "motors", 1, "pc_max_eroded_Pa"), 4.3e6, "z2"),
    (("old_projects", "projects", 1, "now_digest"), "r", "d1"),
    (("old_projects", "defaults", "sampling"), "lhs", "d1"),
    (("module", "erosion_apply_one_undo"), False, "m1"),
    (("module", "random_default"), False, "m1"),
])
def test_engine_checks_refuse_near_misses(path, value, check):
    ok, msg = getattr(V, check)(_mut(path, value))
    assert not ok, msg


def test_a1_refuses_a_stop_one_run_early_or_late():
    eng = good_eng()
    r = eng["autostop"]["runs"][0]
    for k in (r["stop_k"] - 1, r["stop_k"] + 1):
        e = copy.deepcopy(eng)
        e["autostop"]["runs"][0]["stop_k"] = k
        e["autostop"]["runs"][0]["repeat_stop_k"] = k
        e["autostop"]["runs"][0]["convergence"]["stop"] = {"k": k}
        ok, msg = V.a1(e)
        assert not ok and "rule first holds" in msg


def test_a1_pool_and_single_worker_must_agree():
    eng = good_eng()
    eng["autostop"]["runs"][1]["digest"] = eng["autostop"]["runs"][1]["repeat_digest"] = "pool"
    ok, msg = V.a1(eng)
    assert not ok and "1 worker and with a pool" in msg


def test_rule_holds_by_hand():
    means = [100.0] * 300
    sds = [10.0] * 300
    assert V.rule_holds(means, sds, 200, 0.005, 100)
    means[150] = 100.6                       # 0.6 % away inside the window
    assert not V.rule_holds(means, sds, 200, 0.005, 100)
    assert V.rule_holds(means, sds, 252, 0.005, 100)      # out of the window again (count 151 is index 150)
    assert not V.rule_holds(means, sds, 100, 0.005, 100)  # window needs k > 100


@pytest.mark.parametrize("path,value,check", [
    (("motors", 0, "rel", "pc_max_Pa"), 0.0301, "o1"),
    (("motors", 1, "rel", "it_Ns"), 0.0201, "o1"),
    (("motors", 1, "rel", "burn_time_s"), 0.031, "o1"),
    (("motors", 0, "erosion_coeff_m_s_Pa"), 0.0, "o1"),
    (("bundled",), True, "o1"),
    (("openmotor_commit",), "", "o1"),
])
def test_o1_refuses_near_misses(path, value, check):
    ok, msg = V.o1(_mut(path, value, good_om()))
    assert not ok, msg


@pytest.mark.parametrize("path,value,check", [
    (("console_errors",), 1, "p1"),
    (("external_requests",), 1, "p1"),
    (("features", "bar_click_scatter"), False, "p1"),
    (("features", "convergence_stop_mark"), None, "p1"),
    (("ids", "UX-MC4"), [], "p1"),
    (("ids", "TST-08"), [{"name": "x", "ok": False}], "p1"),
    (("page_switch", "monte-carlo/Sensitivity", "first_ms"), 150.0, "p2"),
    (("page_switch", "test-data/Erosion", "later_ms"), [40.0] * 4, "p2"),
    (("contrast", "light", "worst_text"), 4.49, "p3"),
    (("contrast", "hc-dark", "worst_line"), 2.99, "p3"),
    (("contrast", "dark", "samples"), 199, "p3"),
    (("keyboard", "tornado_bar_keyboard"), False, "p4"),
    (("keyboard", "tabs", "monte-carlo/Sensitivity", "reached"), 9, "p4"),
])
def test_ui_checks_refuse_near_misses(path, value, check):
    ok, msg = getattr(V, check)(_mut(path, value, good_ui()))
    assert not ok, msg


def test_x1_on_the_repository():
    ok, msg = V.x1()
    assert ok, msg


def _root_with_cases(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for cid in V.CASES:
        d = root / "validation" / "cases" / cid
        d.mkdir(parents=True)
        shutil.copy(ROOT / "validation/cases" / cid / "case.yaml", d / "case.yaml")
        shutil.copy(ROOT / "validation/cases" / cid / "source.md", d / "source.md")
    return root


def test_x1_refuses_a_third_party_file_and_a_missing_line(tmp_path):
    root = _root_with_cases(tmp_path)
    assert V.x1(root)[0]
    (root / "validation/cases/V-SOL-12/paper.pdf").write_text("x", encoding="utf-8")
    assert not V.x1(root)[0]
    root2 = _root_with_cases(tmp_path / "b")
    p = root2 / "validation/cases/V-MC-01/source.md"
    p.write_text(p.read_text(encoding="utf-8").replace("How the numbers were read:", "Read:"), encoding="utf-8")
    assert not V.x1(root2)[0]


def test_e1_uses_the_case_values(tmp_path):
    root = _root_with_cases(tmp_path)
    p = root / "validation/cases/V-MC-01/case.yaml"
    c = json.loads(p.read_text(encoding="utf-8"))
    c["analytic"]["ST"][2] = 0.25
    p.write_text(json.dumps(c), encoding="utf-8")
    ok, msg = V.e1(good_eng(), root)
    assert not ok and "analytic" in msg


def test_k1_finds_a_network_import(tmp_path):
    root = tmp_path / "repo"
    for d in ("engine/rocketstudio/mc", "engine/rocketstudio/testdata", "engine/rocketstudio/api", "tools/t21"):
        (root / d).mkdir(parents=True)
    (root / "engine/rocketstudio/mc/a.py").write_text("import socket\n", encoding="utf-8")
    (root / "engine/rocketstudio/testdata/erosion.py").write_text("x = 1\n", encoding="utf-8")
    (root / "engine/rocketstudio/api/t21.py").write_text("x = 1\n", encoding="utf-8")
    ok, msg = V.k1(root)
    assert not ok and "socket" in msg


Q2_KNOWN = "'verify_T15' = @('B1'); 'verify_T17' = @('S2'); 'verify_T19' = @('A1', 'B1'); 'verify_T20' = @('R1')"
Q2_TCB = "$env:ROCKETSTUDIO_TC_BUNDLE = 'required'\n        'tcbundle'  = { Stage-TcBundle }\n"


def _q2_root(tmp_path: Path, known: str, env_venv: bool = True, frozen: bool = True, tcb: str = Q2_TCB) -> Path:
    root = tmp_path / "repo"
    (root / "tools").mkdir(parents=True)
    shutil.copy(ROOT / "tools/run_T6.ps1", root / "tools/run_T6.ps1")
    env = "function Stage-Env {\n    PS-File 't2_venv' 'tools\\run_T2.ps1' @('-Stage', 'venv')\n}\n" if env_venv else "function Stage-Env {\n}\n"
    (root / "tools/run_T21.ps1").write_text(env + f"$KnownFailures = @{{ {known} }}\n'verify_T20' 'verify_T21' 'verify_all'\n"
                                            "known_failures.json\n" + tcb, encoding="utf-8")
    word = "frozen at T21" if frozen else "proposed; frozen in the task's checks commit"
    (root / "PLAN.md").write_text(f"| Throat erosion fit (TST-08) | - | x *({word})* |\n| Auto-stop (MC-09) | y *({word})* |\n",
                                  encoding="utf-8")
    return root


def test_q2_known_failures_exact(tmp_path):
    ok, msg = V.q2(_q2_root(tmp_path, Q2_KNOWN))
    assert ok, msg


@pytest.mark.parametrize("known", ["'verify_T15' = @('B1')", Q2_KNOWN.replace("; 'verify_T20' = @('R1')", ""),
                                   Q2_KNOWN.replace("@('A1', 'B1')", "@('B1')"), Q2_KNOWN.replace(" 'verify_T17' = @('S2');", ""),
                                   Q2_KNOWN.replace("@('R1')", "@('R1', 'R3')"), Q2_KNOWN + "; 'verify_T21' = @('E1')"])
def test_q2_refuses_other_known_failures(tmp_path, known):
    ok, _ = V.q2(_q2_root(tmp_path, known))
    assert not ok


def test_q2_needs_the_build_venv_refresh_and_frozen_rows(tmp_path):
    ok, _ = V.q2(_q2_root(tmp_path, Q2_KNOWN, env_venv=False))
    assert not ok
    ok, msg = V.q2(_q2_root(tmp_path / "b", Q2_KNOWN, frozen=False))
    assert not ok and "frozen" in msg


@pytest.mark.parametrize("tcb", ["", Q2_TCB.replace("required", "optional"), Q2_TCB.replace("'tcbundle'", "'other'")])
def test_q2_needs_the_motor_snapshot_in_every_build(tmp_path, tcb):
    ok, msg = V.q2(_q2_root(tmp_path, Q2_KNOWN, tcb=tcb))
    assert not ok and "snapshot" in msg


def test_t1_sources():
    assert V.t1(good_eng(), good_om(), good_ui())[0]
    assert not V.t1(dict(good_eng(), source="dev"), good_om(), good_ui())[0]
    assert not V.t1(good_eng(), dict(good_om(), source="cloud-openmotor"), good_ui())[0]
    assert not V.t1(good_eng(), good_om(), dict(good_ui(), source="chrome-cloud"))[0]
    assert not V.t1(None, None, None)[0]


def test_thresholds_as_written():
    assert (V.SOBOL_TOL, V.SOBOL_N, V.SOBOL_SEEDS, V.SOBOL_LEVEL, V.BOOTSTRAP_MIN) == (0.02, 65536, 5, 0.95, 500)
    assert (V.CORR_TOL, V.CORR_N, V.CORR_MATRICES_MIN, V.CORR_SEEDS_MIN, V.NON_PSD_MIN) == (0.02, 1000, 3, 5, 3)
    assert (V.AUTOSTOP_BAND, V.AUTOSTOP_WINDOW, V.AUTOSTOP_MIN_RUNS) == (0.005, 100, 200)
    assert (V.MC06_TOL, V.MC06_N, V.SPLIT_TOL) == (0.10, 1000, 1e-9)
    assert (V.TST08_LEVEL, V.TST08_REALISATIONS, V.TST08_COVERAGE_MIN, V.TST08_NOISEFREE_TOL, V.TST08_HALF_MAX_REL) == (0.95, 100, 0.90, 1e-4, 0.25)
    assert (V.AREA_TOL, V.OM_PC_TOL, V.OM_IT_TOL, V.OM_TB_TOL, V.ZERO_MOTORS_MIN) == (1e-9, 0.03, 0.02, 0.03, 5)
    assert (V.PAGE_SWITCH_MS, V.TEXT_CONTRAST, V.LINE_CONTRAST, V.CONTRAST_SAMPLES_MIN) == (150.0, 4.5, 3.0, 200)
    assert V.LHS_NS == (10, 37, 100, 500, 1000) and V.LHS_SEEDS_MIN == 5
    assert V.KNOWN_FAILURES == {"verify_T15": ["B1"], "verify_T17": ["S2"], "verify_T19": ["A1", "B1"], "verify_T20": ["R1"]}
    case = json.loads((ROOT / "validation/cases/V-MC-01/case.yaml").read_text(encoding="utf-8"))
    assert case["tolerance"]["index_abs"] == 0.02 and case["tolerance"]["base_samples_N"] == 65536
    sol = json.loads((ROOT / "validation/cases/V-SOL-12/case.yaml").read_text(encoding="utf-8"))
    assert sol["tolerance"]["constant_rate_area_rel"] == 1e-9
    assert sol["tolerance"]["openmotor_crosscheck"] == {"pc_max_rel": 0.03, "total_impulse_rel": 0.02, "burn_time_rel": 0.03,
                                                        "source": "PLAN 8.4 (frozen at G1)"}


def _dump_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("t21_dump", ROOT / "tools" / "t21" / "dump.py")
    dump = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dump)
    return dump


def test_d1_fingerprint_leaves_out_only_the_sentences_on_left_out_effects():
    """ADR-021 decision 19: a reworded sentence is no difference, everything else still is."""
    dump = _dump_module()
    from rocketstudio.mc import runner
    case = {"seed": 1, "rows": [{"id": "wind", "sd": 1.0}], "aero": {"cd": [0.4, 0.5], "method": {"name": "Barrowman", "effects_left_out": ["a", "b"]}}}
    before = copy.deepcopy(case)
    key = runner.case_key(dump.without_notes(case))
    assert case == before                                                                   # the case itself is not touched
    reworded = copy.deepcopy(case)
    reworded["aero"]["method"]["effects_left_out"][1] = "b, said otherwise"
    assert runner.case_key(reworded) != runner.case_key(case) and runner.case_key(dump.without_notes(reworded)) == key
    for change in (lambda c: c.update(seed=2), lambda c: c["rows"][0].update(sd=1.0 + 1e-15), lambda c: c["aero"]["cd"].__setitem__(1, 0.51),
                   lambda c: c["aero"]["method"].update(name="other"), lambda c: c.pop("aero")):
        c = copy.deepcopy(case)
        change(c)
        assert runner.case_key(dump.without_notes(c)) != key


def test_z1_leaves_out_only_the_block_a_later_task_added(tmp_path, monkeypatch, capsys):
    """T21a adds by_segment to a motor's result. Z1 compares all the rest: a changed bit, a lost value or another new one still shows."""
    dump = _dump_module()
    from rocketstudio.solid import checks
    before = {"nominal": {"pc_max_Pa": 4.1e6, "note": "a text"}, "geometry": {"kn": [100.0, 101.5]}}
    now = {**before, "by_segment": {"core_mach": [0.31]}}
    f = tmp_path / "cases.json"
    f.write_text(json.dumps([{"name": "m", "inputs": {}}]), encoding="utf-8")

    def digest(values: dict) -> str:
        monkeypatch.setattr(checks, "solve", lambda inputs, settings: type("R", (), {"values": values})())
        return dump.solid(str(f))["m"]
    same = digest(before)
    assert digest(now) == same
    bit = copy.deepcopy(now)
    bit["nominal"]["pc_max_Pa"] = math.nextafter(4.1e6, 5e6)
    text = copy.deepcopy(now)
    text["nominal"]["note"] = "another text"
    lost = {k: v for k, v in now.items() if k != "geometry"}
    for other in (bit, text, lost, {**now, "new_block": 1}, {**before, "nominal": {**before["nominal"], "by_segment": 1}}):
        assert digest(other) != same
