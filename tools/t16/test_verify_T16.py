"""Negative tests of verify_T16: every check passes on a complete, good result and fails on each planted fault (wrong source, a
number past its threshold, a missing part, a failed assertion). No engine needed, except where a check reads the repository
itself (code scans)."""

from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T16 as v  # noqa: E402


def _xc_q(m1, s1, m2, s2, n=500):
    return {"ours": {"mean": m1, "sd": s1, "n": n}, "rocketpy": {"mean": m2, "sd": s2, "n": n}}


def good_engine() -> dict:
    theory = {k: 1.0 - math.exp(-r * r / 2.0) for k, r in v.ELLIPSE_RADII.items()}
    return {
        "source": "laptop", "errors": {},
        "repro": {"n_runs": 24, "physical_cores": 4, "repeat_digest_equal": True, "other_seed_digest_differs": True,
                  "variants": [{"name": "serial", "workers": 0, "digest": "abc", "n_ok": 24}] +
                              [{"name": f"pool_{k}", "workers": k, "digest": "abc", "n_ok": 24} for k in (1, 2, 4)]},
        "ellipse": {"n": 100000, "cov": [[400.0, 150.0], [150.0, 100.0]],
                    "rows": [{"label": k, "r": r, "fraction": theory[k] * 1.002} for k, r in v.ELLIPSE_RADII.items()]},
        "crosscheck": {"rocketpy_version": "1.13.0", "n_ours": 500, "n_rocketpy": 500, "failed_ours": 0, "failed_rocketpy": 0,
                       "parameters": list(v.XC_PARAMETERS), "plots_called": 0, "network_attempts": 0,
                       "quantities": {"apogee_agl_m": _xc_q(3300.0, 40.0, 3302.0, 41.0), "landing_x_m": _xc_q(1200.0, 300.0, 1210.0, 290.0),
                                      "landing_y_m": _xc_q(1100.0, 250.0, 1095.0, 255.0), "rail_exit_speed_m_s": _xc_q(26.2, 0.3, 26.21, 0.31),
                                      "max_mach": _xc_q(0.8, 0.01, 0.8005, 0.0102)}},
        "walltime": {"n_runs": 1000, "ok": 1000, "lost": 0, "failed": 0, "workers": 4, "physical_cores": 4, "pool": "app",
                     "wall_s": 420.0, "pool_start_s": 6.0, "per_run_median_s": 1.5},
        "cancel": {"n": 60, "kept": 18, "kept_equal_uninterrupted": True, "resumed_equal_uninterrupted": True, "stats_equal": True,
                   "extended_equal": True, "extend_reused": True, "complete_after_cancel": False, "extend_from": 60, "extend_to": 80},
        "watchdog": {"hang_index": 3, "watchdog_s": 20.0, "hung_reported": True, "reason": "stopped by the watchdog after 20 s",
                     "others_finished": True, "pool_alive_after": True, "physical_cores": 4, "default_workers": 4},
        "stale": {"stale": {k: True for k in v.STALE_YES}, "not_stale": {k: True for k in v.STALE_NO}, "undo_restores": True},
        "byte_identity": {"files": 7, "identical": 7, "failed": [], "mc_reset_identical": True, "mc_result_roundtrip": True},
        "carry": {"mc_in_providers": True, "input_model_is_asgiven": True, "mc_deps": ["design", "flight"], "pipeline_solved": ["flight", "mc"]},
        "outputs": {"stats_fields": list(v.STATS_FIELDS), "stats_max_rel": 0.0, "axes_max_rel": 1e-15,
                    "field": {"inside_pass": True, "cut_warn": True, "exact_vs_dense": True, "cases": 6},
                    "convergence_last_equal": True, "hist_sum_ok": True, "failure_points": 5, "nominal_track_points": 300},
        "kpi": {"cards": [{"id": f"c{i}", "sigma": 1.0, "expected": 1.0, "rel": 0.0, "samples": 100} for i in range(6)],
                "hidden_when_stale": True,
                "ceiling": {"mc_3sigma_m": 3420.0, "expected_m": 3420.0, "rel": 0.0, "verdict_flips": True, "no_solve": True,
                            "stale_text": "n/a until Monte Carlo runs again"}},
        "network": {"flights": 2200, "attempts": 0, "examples": []},
    }


def good_ui(tmp: Path) -> dict:
    shots = []
    (tmp / "ui").mkdir(parents=True, exist_ok=True)
    for i in range(10):
        f = f"T16_shot{i}.png"
        (tmp / "ui" / f).write_bytes(b"png")
        shots.append({"file": f, "theme": "dark" if i % 2 else "light"})
    return {"source": "webview2", "perf": {"page_switch": {"first_ms": 40.0, "later_ms": [20.0, 22.0, 25.0]}},
            "coverage": {i: [{"name": "x", "ok": True}] for i in v.UX_IDS}, "console_errors": 0,
            "numbers": {"equal": True}, "screenshots": shots}


def good_cap() -> tuple[dict, dict]:
    cap = {"task": "T16", "mode": "app", "etw_ok": True, "app_events_not_excepted": 0, "app_dns_not_excepted": 0,
           "app_events_loopback": 500, "network": {"default_routes": 1}}
    tour = {"tour": {"pages": ["monte-carlo"], "mc_status": "solved", "mc_runs": 60, "errors": []}}
    return cap, tour


ENGINE_CHECKS = {"d1": v.d1, "e1": v.e1, "r1": v.r1, "w1": v.w1, "c1": v.c1, "s1": v.s1, "b1": v.b1, "p1": v.p1, "m1": v.m1,
                 "u2": v.u2, "n1": v.n1}


@pytest.mark.parametrize("name", sorted(ENGINE_CHECKS))
def test_good_engine_passes(name):
    ok, msg = ENGINE_CHECKS[name](good_engine())
    assert ok, msg


def test_k1_good_passes(tmp_path):
    mc = tmp_path / "engine" / "rocketstudio" / "mc"
    mc.mkdir(parents=True)
    (mc / "runner.py").write_text("x = 1\n", encoding="utf-8")
    ok, msg = v.k1(good_engine(), tmp_path)
    assert ok, msg


@pytest.mark.parametrize("name", sorted(ENGINE_CHECKS) + ["k1"])
def test_only_laptop_measurements_count(name):
    e = good_engine()
    for src in ("cloud-dry-run", "chrome-cloud", None, "laptop "):
        e["source"] = src
        fn = v.k1 if name == "k1" else ENGINE_CHECKS[name]
        ok, msg = fn(e)
        assert not ok, (src, msg)


@pytest.mark.parametrize("name", sorted(ENGINE_CHECKS))
def test_missing_or_crashed_part_fails(name):
    part = {"d1": "repro", "e1": "ellipse", "r1": "crosscheck", "w1": "walltime", "c1": "cancel", "s1": "stale", "b1": "byte_identity",
            "p1": "carry", "m1": "outputs", "u2": "kpi", "n1": "network"}[name]
    e = good_engine()
    del e[part]
    assert not ENGINE_CHECKS[name](e)[0]
    e = good_engine()
    e["errors"] = {part: "RuntimeError: boom"}
    ok, msg = ENGINE_CHECKS[name](e)
    assert not ok and "crashed" in msg


def _mut(fn, path, value, check):
    e = good_engine()
    d = e
    for k in path[:-1]:
        d = d[k]
    if value is KeyError:
        del d[path[-1]]
    else:
        d[path[-1]] = value
    ok, msg = check(e)
    assert not ok, (path, value, msg)
    return msg


# ---------------------------------------------------------------------------- D1
def test_d1_faults():
    _mut(None, ("repro", "n_runs"), 10, v.d1)
    _mut(None, ("repro", "repeat_digest_equal"), False, v.d1)
    _mut(None, ("repro", "other_seed_digest_differs"), False, v.d1)
    e = good_engine()
    e["repro"]["variants"][2]["digest"] = "abd"                    # pool of 2 differs
    assert not v.d1(e)[0]
    e = good_engine()
    e["repro"]["variants"] = [x for x in e["repro"]["variants"] if x["name"] != "pool_4"]   # physical cores' pool missing
    assert not v.d1(e)[0]
    e = good_engine()
    e["repro"]["variants"] = [x for x in e["repro"]["variants"] if x["name"] != "pool_1"]
    assert not v.d1(e)[0]
    e = good_engine()
    e["repro"]["variants"][3]["workers"] = 3                       # pool_4 ran with 3 workers
    assert not v.d1(e)[0]
    e = good_engine()
    e["repro"]["variants"][1]["n_ok"] = 23
    assert not v.d1(e)[0]
    e = good_engine()                                               # 2 physical cores: pools 1 and 2 suffice
    e["repro"]["physical_cores"] = 2
    e["repro"]["variants"] = [x for x in e["repro"]["variants"] if x["name"] != "pool_4"]
    assert v.d1(e)[0]


# ---------------------------------------------------------------------------- E1
def test_e1_faults():
    _mut(None, ("ellipse", "n"), 99_999, v.e1)
    _mut(None, ("ellipse", "cov"), [[100.0, 0.0], [0.0, 100.0]], v.e1)          # isotropic: orientation untested
    e = good_engine()
    th = 1.0 - math.exp(-0.5)
    e["ellipse"]["rows"][0]["fraction"] = th * 1.011                               # 1.1 % of theory
    assert not v.e1(e)[0]
    e = good_engine()
    e["ellipse"]["rows"][0]["fraction"] = th * 0.989
    assert not v.e1(e)[0]
    e = good_engine()
    e["ellipse"]["rows"][3]["r"] = 2.45                                            # not PLAN's radius
    assert not v.e1(e)[0]
    e = good_engine()
    e["ellipse"]["rows"] = e["ellipse"]["rows"][:3]                                # 95 % missing
    assert not v.e1(e)[0]
    e = good_engine()
    e["ellipse"]["rows"][2]["fraction"] = float("nan")
    assert not v.e1(e)[0]


def test_e1_theory_matches_plan():
    for k, r in v.ELLIPSE_RADII.items():
        assert abs((1.0 - math.exp(-r * r / 2.0)) * 100.0 - v.ELLIPSE_PLAN_PCT[k]) <= v.ELLIPSE_PLAN_PP


def test_e1_tolerance_is_relative_and_stricter():
    # 0.6 percentage points off at 1 sigma: inside +-1 pp but outside 1 % of 39.35 % (0.39 pp): must fail
    e = good_engine()
    e["ellipse"]["rows"][0]["fraction"] = (1.0 - math.exp(-0.5)) + 0.006
    assert not v.e1(e)[0]


# ---------------------------------------------------------------------------- R1
def test_r1_faults():
    _mut(None, ("crosscheck", "rocketpy_version"), "1.12.0", v.r1)
    _mut(None, ("crosscheck", "n_ours"), 499, v.r1)
    _mut(None, ("crosscheck", "n_rocketpy"), 100, v.r1)
    _mut(None, ("crosscheck", "failed_ours"), 1, v.r1)
    _mut(None, ("crosscheck", "failed_rocketpy"), 2, v.r1)
    _mut(None, ("crosscheck", "plots_called"), 1, v.r1)
    _mut(None, ("crosscheck", "network_attempts"), 3, v.r1)
    _mut(None, ("crosscheck", "parameters"), list(v.XC_PARAMETERS[:-1]), v.r1)
    e = good_engine()                                                              # mean 4 SE apart
    q = e["crosscheck"]["quantities"]["apogee_agl_m"]
    se = math.sqrt(40.0 ** 2 / 500 + 41.0 ** 2 / 500)
    q["rocketpy"]["mean"] = q["ours"]["mean"] + 3.2 * se
    assert not v.r1(e)[0]
    e = good_engine()                                                              # sigma 30 % larger
    e["crosscheck"]["quantities"]["landing_x_m"]["ours"]["sd"] = 390.0
    assert not v.r1(e)[0]
    e = good_engine()                                                              # sigma 30 % smaller
    e["crosscheck"]["quantities"]["max_mach"]["ours"]["sd"] = 0.007
    assert not v.r1(e)[0]
    e = good_engine()
    del e["crosscheck"]["quantities"]["rail_exit_speed_m_s"]
    assert not v.r1(e)[0]
    e = good_engine()
    e["crosscheck"]["quantities"]["apogee_agl_m"]["ours"]["n"] = 400                # stats over other runs than counted
    assert not v.r1(e)[0]


def test_r1_band_edges():
    lo, hi = v.f_band(500, 500)
    assert 0.75 < lo < 1.0 < hi < 1.33 and abs(lo * hi - 1.0) < 1e-9
    e = good_engine()
    q = e["crosscheck"]["quantities"]["apogee_agl_m"]
    q["ours"]["sd"], q["rocketpy"]["sd"] = 40.0 * math.sqrt(hi) * 0.999, 40.0
    assert v.r1(e)[0]
    q["ours"]["sd"] = 40.0 * math.sqrt(hi) * 1.001
    assert not v.r1(e)[0]
    se = math.sqrt(2 * 40.0 ** 2 / 500)
    e = good_engine()
    q = e["crosscheck"]["quantities"]["apogee_agl_m"]
    q["ours"]["sd"] = q["rocketpy"]["sd"] = 40.0
    q["rocketpy"]["mean"] = q["ours"]["mean"] + 2.99 * se
    assert v.r1(e)[0]
    q["rocketpy"]["mean"] = q["ours"]["mean"] + 3.01 * se
    assert not v.r1(e)[0]


# ---------------------------------------------------------------------------- W1 C1 K1
def test_w1_faults():
    _mut(None, ("walltime", "n_runs"), 500, v.w1)
    _mut(None, ("walltime", "ok"), 999, v.w1)
    _mut(None, ("walltime", "lost"), 1, v.w1)
    _mut(None, ("walltime", "workers"), 8, v.w1)
    _mut(None, ("walltime", "pool"), "multiprocessing", v.w1)
    _mut(None, ("walltime", "wall_s"), None, v.w1)


def test_w1_reports_estimate_without_gating():
    e = good_engine()
    e["walltime"]["wall_s"] = 50 * 60.0
    ok, msg = v.w1(e)
    assert ok and "above" in msg


def test_c1_faults():
    _mut(None, ("cancel", "kept"), 9, v.c1)
    _mut(None, ("cancel", "kept"), 60, v.c1)                                       # cancelled after everything
    for k in ("kept_equal_uninterrupted", "resumed_equal_uninterrupted", "stats_equal", "extended_equal", "extend_reused"):
        _mut(None, ("cancel", k), False, v.c1)
    _mut(None, ("cancel", "complete_after_cancel"), True, v.c1)
    _mut(None, ("cancel", "complete_after_cancel"), KeyError, v.c1)


def test_k1_faults():
    _mut(None, ("watchdog", "hung_reported"), False, v.k1)
    _mut(None, ("watchdog", "reason"), "error", v.k1)
    _mut(None, ("watchdog", "others_finished"), False, v.k1)
    _mut(None, ("watchdog", "pool_alive_after"), False, v.k1)
    _mut(None, ("watchdog", "default_workers"), 8, v.k1)


def test_k1_code_scan(tmp_path):
    mc = tmp_path / "engine" / "rocketstudio" / "mc"
    mc.mkdir(parents=True)
    (mc / "runner.py").write_text("x = 1\n", encoding="utf-8")
    assert v.k1(good_engine(), tmp_path)[0]
    (mc / "pool.py").write_text("ProcessPoolExecutor(max_tasks_per_child=1)\n", encoding="utf-8")
    ok, msg = v.k1(good_engine(), tmp_path)
    assert not ok and "max_tasks_per_child" in msg
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not v.k1(good_engine(), empty)[0]


# ---------------------------------------------------------------------------- S1 B1 P1 M1 U2 N1
def test_s1_faults():
    for k in v.STALE_YES:
        _mut(None, ("stale", "stale", k), False, v.s1)
    for k in v.STALE_NO:
        _mut(None, ("stale", "not_stale", k), False, v.s1)
    _mut(None, ("stale", "undo_restores"), False, v.s1)


def test_b1_faults():
    _mut(None, ("byte_identity", "files"), 4, v.b1)
    _mut(None, ("byte_identity", "identical"), 6, v.b1)
    _mut(None, ("byte_identity", "failed"), ["a.rocketstudio"], v.b1)
    _mut(None, ("byte_identity", "mc_reset_identical"), False, v.b1)
    _mut(None, ("byte_identity", "mc_result_roundtrip"), False, v.b1)


def test_p1_faults():
    _mut(None, ("carry", "mc_in_providers"), False, v.p1)
    _mut(None, ("carry", "input_model_is_asgiven"), False, v.p1)
    _mut(None, ("carry", "mc_deps"), ["design"], v.p1)
    _mut(None, ("carry", "pipeline_solved"), ["flight"], v.p1)


def test_m1_faults():
    _mut(None, ("outputs", "stats_fields"), ["mean", "sd"], v.m1)
    _mut(None, ("outputs", "stats_max_rel"), 1e-9, v.m1)
    _mut(None, ("outputs", "axes_max_rel"), 1e-6, v.m1)
    _mut(None, ("outputs", "field", "inside_pass"), False, v.m1)
    _mut(None, ("outputs", "field", "cut_warn"), False, v.m1)
    _mut(None, ("outputs", "field", "exact_vs_dense"), False, v.m1)
    _mut(None, ("outputs", "field", "cases"), 2, v.m1)
    _mut(None, ("outputs", "convergence_last_equal"), False, v.m1)
    _mut(None, ("outputs", "hist_sum_ok"), False, v.m1)
    _mut(None, ("outputs", "failure_points"), 0, v.m1)
    _mut(None, ("outputs", "nominal_track_points"), 1, v.m1)


def test_u2_faults():
    _mut(None, ("kpi", "cards"), [], v.u2)
    e = good_engine()
    e["kpi"]["cards"][0]["rel"] = 1e-9
    assert not v.u2(e)[0]
    e = good_engine()
    e["kpi"]["cards"][1]["samples"] = 0
    assert not v.u2(e)[0]
    _mut(None, ("kpi", "hidden_when_stale"), False, v.u2)
    _mut(None, ("kpi", "ceiling", "rel"), 1e-6, v.u2)
    _mut(None, ("kpi", "ceiling", "verdict_flips"), False, v.u2)
    _mut(None, ("kpi", "ceiling", "no_solve"), False, v.u2)
    _mut(None, ("kpi", "ceiling", "stale_text"), "3420 m", v.u2)


def test_n1_faults():
    _mut(None, ("network", "flights"), 999, v.n1)
    _mut(None, ("network", "attempts"), 1, v.n1)


# ---------------------------------------------------------------------------- page path
def test_page_checks(tmp_path):
    ui = good_ui(tmp_path)
    assert v.p2(ui)[0]
    assert v.u1(ui, tmp_path)[0], v.u1(ui, tmp_path)[1]
    for src in ("chrome-cloud", "laptop", None):
        bad = dict(ui, source=src)
        assert not v.p2(bad)[0] and not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["perf"]["page_switch"]["first_ms"] = 151.0
    assert not v.p2(bad)[0]
    bad = copy.deepcopy(ui)
    bad["perf"]["page_switch"]["later_ms"] = [10.0, 11.0]
    assert not v.p2(bad)[0]
    bad = copy.deepcopy(ui)
    bad["perf"]["page_switch"]["later_ms"] = [10.0, 11.0, 150.0]
    assert not v.p2(bad)[0]
    for i in v.UX_IDS:
        bad = copy.deepcopy(ui)
        del bad["coverage"][i]
        assert not v.u1(bad, tmp_path)[0]
        bad = copy.deepcopy(ui)
        bad["coverage"][i].append({"name": "broken", "ok": False})
        assert not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["console_errors"] = 1
    assert not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["numbers"] = {"equal": False, "mismatch": ["apogee"]}
    assert not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["screenshots"] = bad["screenshots"][:9]
    assert not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    for s in bad["screenshots"]:
        s["theme"] = "dark"
    assert not v.u1(bad, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["screenshots"].append({"file": "missing.png", "theme": "dark"})
    bad["screenshots"] = bad["screenshots"][1:]                                  # 9 on disk + 1 missing
    assert not v.u1(bad, tmp_path)[0]


def test_n2_faults():
    cap, tour = good_cap()
    assert v.n2(cap, tour)[0]
    assert not v.n2(None, tour)[0]
    for k, val in (("task", "T15"), ("mode", "baseline"), ("etw_ok", False), ("app_events_not_excepted", 1), ("app_dns_not_excepted", 2),
                   ("app_events_loopback", 0)):
        c = dict(cap, **{k: val})
        assert not v.n2(c, tour)[0], k
    assert not v.n2(dict(cap, network={"default_routes": 0}), tour)[0]
    for k, val in (("pages", ["flight"]), ("mc_status", "stale"), ("mc_runs", 0), ("errors", ["boom"])):
        t = copy.deepcopy(tour)
        t["tour"][k] = val
        assert not v.n2(cap, t)[0], k


# ---------------------------------------------------------------------------- code
def test_x1(tmp_path):
    pg = tmp_path / "app" / "ui" / "shell" / "js" / "pages"
    pg.mkdir(parents=True)
    assert not v.x1(tmp_path)[0]                                                  # no page files
    (pg / "mc.js").write_text('// RocketPy in a comment is fine\nconst a = "Landing ellipses";\n', encoding="utf-8")
    assert v.x1(tmp_path)[0]
    (pg / "mc_draw.js").write_text('const t = "Made with RocketPy";\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
    (pg / "mc_draw.js").write_text('fetch("https://tile.example.org/1/2/3.png");\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
    (pg / "mc_draw.js").write_text('fetch("http://127.0.0.1:8080/v1/mc/state");\n', encoding="utf-8")
    assert v.x1(tmp_path)[0]


def test_h1_needs_metrics():
    assert not v.h1(None)[0]
    assert not v.h1({"code_hash": "0" * 64})[0]
