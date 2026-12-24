"""Negative tests of verify_T15: every check passes on a complete, good result and fails on each planted fault (wrong
source, a number past its threshold, a missing part, a failed assertion). No engine needed, except where a check reads the
repository itself (code scans)."""

from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T15 as v  # noqa: E402


def good_engine() -> dict:
    reb = {"rocketpy_version": "1.13.0",
           "rows": [{"case": "V-FLT-21", "ours": {"apogee_agl_m": 3310.0, "max_speed_m_s": 280.0},
                     "rocketpy_own": {"apogee_agl_m": 3317.0, "max_speed_m_s": 280.5}},
                    {"case": "V-FLT-01", "ours": {"apogee_agl_m": 460.1, "max_speed_m_s": 89.0},
                     "rocketpy_own": {"apogee_agl_m": 460.6, "max_speed_m_s": 89.1}}],
           "measured": {"case": "V-FLT-01", "measured_m": 458.97, "ours_m": 460.1}}
    adapter_row = {"name": "x", "mass_rel": 1e-15, "cg_diff_m": 1e-12, "i11_rel": 1e-12, "drag_max_abs": 0.0, "wind_max_abs": 0.0,
                   "cds_max_rel": 0.0, "drag_points": 41}
    ev = [{"event": "apogee", "sampling_rate_hz": 100, "trigger_t_s": 25.004, "expected_t_s": 25.0, "inflated_t_s": 26.004, "lag_s": 1.0},
          {"event": "altitude", "sampling_rate_hz": 100, "deploy_altitude_agl_m": 299.9, "set_altitude_agl_m": 300.0, "descent_speed_m_s": 25.0},
          {"event": "launch", "sampling_rate_hz": 100, "trigger_t_s": 10.0, "expected_t_s": 10.0, "inflated_t_s": 10.0, "lag_s": 0.0},
          {"event": "ejection", "sampling_rate_hz": 100, "trigger_t_s": 9.005, "expected_t_s": 9.0, "inflated_t_s": 9.005, "lag_s": 0.0},
          {"event": "accelerometer", "sampling_rate_hz": 100, "trigger_t_s": 25.03, "expected_t_s": 25.0, "inflated_t_s": 25.03, "lag_s": 0.0}]

    def mode(**k):
        r = {"impact_m": [100.0, 50.0], "impact_speed_m_s": 6.0, "landing_t_s": 120.0, "apogee_agl_m": 900.0}
        r.update(k)
        return {"6dof": r, "3dof": dict(r)}
    failure = {"nominal": {"impact_speed_m_s": 6.0, "landing_t_s": 120.0, "apogee_agl_m": 900.0},
               "modes": [dict(mode(impact_speed_m_s=60.0), id="no_parachute"), dict(mode(impact_speed_m_s=25.0), id="drogue_only"),
                         dict(mode(landing_t_s=200.0), id="main_at_apogee"), dict(mode(apogee_agl_m=500.0), id="motor_failure"),
                         dict(mode(deploy_t_s=3.004, set_t_s=3.0, sampling_rate_hz=100), id="early_deployment")],
               "single_deployment": {"drogue_only_applies": False, "why": "single deployment: there is no drogue"}}
    return {
        "source": "laptop", "errors": {},
        "rebuilt": reb,
        "margin": {"rows": [{"name": n, "ours_cal": 2.1, "rocketpy_cal": 2.15} for n in ("a", "b", "c")]},
        "adapter": {"rows": [dict(adapter_row, name=n) for n in ("a", "b", "c")]},
        "ballistic": {"rows": [{"case": "V-FLT-21", "impact_6dof_m": [-277.0, 747.0], "impact_3dof_m": [-270.0, 760.0]},
                               {"case": "V-FLT-01", "impact_6dof_m": [150.0, 150.0], "impact_3dof_m": [152.0, 149.0]}]},
        "events": {"rows": ev, "noise": {"same_seed_identical": True, "noise_changes_deployment": True, "zero_noise_equals_none": True}},
        "failure": failure,
        "ceiling": {"rows": [{"source": "site", "ceiling_m": 800.0, "apogee_m": 900.0, "verdict": "warn"},
                             {"source": "limit", "ceiling_m": 1000.0, "apogee_m": 900.0, "verdict": "pass"}],
                    "resolved": False, "mc_3sigma": "n/a until Monte Carlo (T16)"},
        "warnings": {"kinds": {k: {"raised": True, "t_s": 5.0, "flight_time_s": 100.0, "on_plot": True} for k in v.WARNING_KINDS},
                     "benign_unearned": []},
        "variables": {"categories": ["a", "b", "c", "d", "e", "f"], "count": 60, "all_have_unit_and_category": True, "series_lengths_ok": True,
                      "presets": {p: {"unknown": []} for p in v.PRESETS},
                      "expressions": [{"expr": "speed**2", "max_rel": 0.0, "unit": "m2/s2", "expected_unit": "m2/s2"}],
                      "syntax_error": {"position": 4, "message": "unexpected token"},
                      "unsafe": [{"expr": f"u{i}", "refused": True} for i in range(5)]},
        "environment": {"csv_rows_max_rel": 0.0, "p_max_rel": 1e-12, "T_max_rel": 0.0, "rho_max_rel": 1e-10, "wind_max_abs": 0.0,
                        "heights_compared": 50, "date_reaches_rocketpy": True, "set04_defaults_applied": True, "isa_unchanged": True},
        "stale": {"motor": True, "design": True, "environment": True, "recovery": True, "flight_to_mc": True, "undo_restores": True},
        "carry": {"flight_input_model_is_pydantic": True, "flight_deps": list(v.FLIGHT_DEPS), "pipeline_solved": ["design", "flight"]},
        "byte_identity": {"files": 7, "identical": 7, "failed": [], "flight_reset_identical": True},
        "network": {"flights": 25, "attempts": 0},
    }


def good_ui(tmp: Path) -> dict:
    shots = [{"file": f"shot_{i}.png", "theme": "dark" if i % 2 else "light"} for i in range(v.SHOTS_MIN)]
    (tmp / "ui").mkdir(parents=True, exist_ok=True)
    for s in shots:
        (tmp / "ui" / s["file"]).write_bytes(b"png")
    return {"source": "webview2", "coverage": {i: [{"name": f"{i} works", "ok": True}] for i in v.UX_IDS}, "console_errors": 0,
            "screenshots": shots, "numbers": {"equal": True},
            "perf": {"page_switch": {"first_ms": 60.0, "later_ms": [20.0, 25.0, 30.0]}, "plot": {"fps": 58.0, "points": 10000}}}


def good_capture():
    cap = {"task": "T15", "mode": "app", "etw_ok": True, "app_events_not_excepted": 0, "app_dns_not_excepted": 0,
           "app_events_loopback": 120, "network": {"default_routes": 1}}
    tour = {"tour": {"pages": ["flight"], "flight_status": "solved", "errors": []}}
    return cap, tour


ENGINE_CHECKS = {"r1": v.r1, "r2": v.r2, "m1": v.m1, "a1": v.a1, "b1": v.b1, "e1": v.e1, "f1": v.f1, "c1": v.c1, "w1": v.w1,
                 "v1": v.v1, "e2": v.e2, "s1": v.s1, "p1": v.p1, "b2": v.b2, "n1": v.n1}


@pytest.mark.parametrize("name", sorted(ENGINE_CHECKS))
def test_engine_checks_pass_on_good(name):
    ok, msg = ENGINE_CHECKS[name](good_engine())
    assert ok, msg


@pytest.mark.parametrize("name", sorted(ENGINE_CHECKS))
def test_engine_checks_need_laptop(name):
    e = good_engine()
    e["source"] = "cloud-dry-run"
    ok, msg = ENGINE_CHECKS[name](e)
    assert not ok and "laptop" in msg


@pytest.mark.parametrize("name", sorted(ENGINE_CHECKS))
def test_engine_checks_fail_when_missing_or_crashed(name):
    assert not ENGINE_CHECKS[name](None)[0]
    part = {"r1": "rebuilt", "r2": "rebuilt", "m1": "margin", "a1": "adapter", "b1": "ballistic", "e1": "events", "f1": "failure",
            "c1": "ceiling", "w1": "warnings", "v1": "variables", "e2": "environment", "s1": "stale", "p1": "carry", "b2": "byte_identity",
            "n1": "network"}[name]
    e = good_engine()
    e["errors"] = {part: "boom"}
    ok, msg = ENGINE_CHECKS[name](e)
    assert not ok and "crashed" in msg


def _mut(fn):
    e = good_engine()
    fn(e)
    return e


def test_r1_faults():
    assert not v.r1(_mut(lambda e: e["rebuilt"]["rows"][0]["ours"].update(apogee_agl_m=3317.0 * 1.0051)))[0]
    assert v.r1(_mut(lambda e: e["rebuilt"]["rows"][0]["ours"].update(apogee_agl_m=3317.0 * 1.0049)))[0]
    assert not v.r1(_mut(lambda e: e["rebuilt"]["rows"][1]["ours"].update(max_speed_m_s=89.1 * 0.994)))[0]
    assert not v.r1(_mut(lambda e: e["rebuilt"]["rows"].pop()))[0]
    assert not v.r1(_mut(lambda e: e["rebuilt"].update(rocketpy_version="1.12.1")))[0]
    assert not v.r1(_mut(lambda e: e["rebuilt"]["rows"][0]["ours"].update(apogee_agl_m=None)))[0]


def test_r2_faults():
    assert not v.r2(_mut(lambda e: e["rebuilt"]["measured"].update(ours_m=458.97 * 1.021)))[0]
    assert v.r2(_mut(lambda e: e["rebuilt"]["measured"].update(ours_m=458.97 * 0.981)))[0]
    assert not v.r2(_mut(lambda e: e["rebuilt"]["measured"].update(measured_m=460.0)))[0]
    assert not v.r2(_mut(lambda e: e["rebuilt"]["measured"].update(case="V-FLT-02")))[0]


def test_m1_faults():
    assert not v.m1(_mut(lambda e: e["margin"]["rows"][1].update(rocketpy_cal=2.21)))[0]
    assert v.m1(_mut(lambda e: e["margin"]["rows"][1].update(rocketpy_cal=2.19)))[0]
    assert not v.m1(_mut(lambda e: e["margin"]["rows"].pop()))[0]
    assert not v.m1(_mut(lambda e: e["margin"]["rows"][0].update(ours_cal=None)))[0]


@pytest.mark.parametrize("key,bad", [("mass_rel", 2e-9), ("cg_diff_m", 2e-6), ("i11_rel", 2e-6), ("drag_max_abs", 1e-6),
                                     ("wind_max_abs", 1e-6), ("cds_max_rel", 1e-6), ("mass_rel", None)])
def test_a1_faults(key, bad):
    assert not v.a1(_mut(lambda e: e["adapter"]["rows"][2].update({key: bad})))[0]


def test_a1_needs_three_rockets_and_drag_points():
    assert not v.a1(_mut(lambda e: e["adapter"]["rows"].pop()))[0]
    assert not v.a1(_mut(lambda e: e["adapter"]["rows"][0].update(drag_points=1)))[0]


def test_b1_faults():
    # 5 % of the impact distance: Calisto's 6-DOF impact is 796.7 m from the pad
    rng = math.hypot(-277.0, 747.0)
    ok_pt = [-277.0, 747.0 + 0.049 * rng]
    bad_pt = [-277.0, 747.0 + 0.051 * rng]
    assert v.b1(_mut(lambda e: e["ballistic"]["rows"][0].update(impact_3dof_m=ok_pt)))[0]
    assert not v.b1(_mut(lambda e: e["ballistic"]["rows"][0].update(impact_3dof_m=bad_pt)))[0]
    assert not v.b1(_mut(lambda e: e["ballistic"]["rows"].pop()))[0]
    assert not v.b1(_mut(lambda e: e["ballistic"]["rows"][1].update(impact_6dof_m=[0.0, 0.0])))[0]
    assert not v.b1(_mut(lambda e: e["ballistic"]["rows"][1].update(impact_3dof_m=[None, 1.0])))[0]


def test_e1_faults():
    assert not v.e1(_mut(lambda e: e["events"]["rows"][0].update(trigger_t_s=25.0 + 0.0102)))[0]
    assert v.e1(_mut(lambda e: e["events"]["rows"][0].update(trigger_t_s=25.0 + 0.0099, inflated_t_s=26.0099)))[0]
    assert not v.e1(_mut(lambda e: e["events"]["rows"][1].update(deploy_altitude_agl_m=300.0 - 0.27)))[0]
    assert v.e1(_mut(lambda e: e["events"]["rows"][1].update(deploy_altitude_agl_m=300.0 - 0.25)))[0]
    assert not v.e1(_mut(lambda e: e["events"]["rows"][4].update(trigger_t_s=25.0 + 0.0611)))[0]
    assert v.e1(_mut(lambda e: e["events"]["rows"][4].update(trigger_t_s=25.0 + 0.0599, inflated_t_s=25.0599)))[0]
    assert not v.e1(_mut(lambda e: e["events"]["rows"][2].update(inflated_t_s=10.5)))[0]
    assert not v.e1(_mut(lambda e: e["events"]["rows"].pop(3)))[0]
    for k in ("same_seed_identical", "noise_changes_deployment", "zero_noise_equals_none"):
        assert not v.e1(_mut(lambda e, k=k: e["events"]["noise"].update({k: False})))[0]


def test_f1_faults():
    def mode(e, mid):
        return next(m for m in e["failure"]["modes"] if m["id"] == mid)
    assert not v.f1(_mut(lambda e: e["failure"]["modes"].pop()))[0]
    assert not v.f1(_mut(lambda e: mode(e, "no_parachute")["3dof"].update(impact_m=[None, 0.0])))[0]
    assert not v.f1(_mut(lambda e: mode(e, "drogue_only")["6dof"].update(impact_speed_m_s=70.0)))[0]
    assert not v.f1(_mut(lambda e: mode(e, "main_at_apogee")["6dof"].update(landing_t_s=100.0)))[0]
    assert not v.f1(_mut(lambda e: mode(e, "motor_failure")["6dof"].update(apogee_agl_m=950.0)))[0]
    assert not v.f1(_mut(lambda e: mode(e, "early_deployment")["6dof"].update(deploy_t_s=3.02)))[0]
    assert not v.f1(_mut(lambda e: e["failure"]["single_deployment"].update(why="")))[0]


def test_c1_faults():
    assert not v.c1(_mut(lambda e: e["ceiling"]["rows"][0].update(verdict="pass")))[0]
    assert not v.c1(_mut(lambda e: e["ceiling"]["rows"].pop()))[0]
    assert not v.c1(_mut(lambda e: e["ceiling"].update(resolved=True)))[0]
    assert not v.c1(_mut(lambda e: e["ceiling"].update(mc_3sigma="1234 m")))[0]
    assert not v.c1(_mut(lambda e: e["ceiling"]["rows"][1].update(ceiling_m=850.0)))[0]


def test_w1_faults():
    assert not v.w1(_mut(lambda e: e["warnings"]["kinds"]["mach"].update(raised=False)))[0]
    assert not v.w1(_mut(lambda e: e["warnings"]["kinds"]["stability"].update(t_s=150.0)))[0]
    assert not v.w1(_mut(lambda e: e["warnings"]["kinds"]["ceiling"].update(on_plot=False)))[0]
    assert not v.w1(_mut(lambda e: e["warnings"].update(benign_unearned=["mach"])))[0]
    assert not v.w1(_mut(lambda e: e["warnings"].pop("benign_unearned")))[0]
    assert not v.w1(_mut(lambda e: e["warnings"]["kinds"].pop("high_alpha")))[0]


def test_v1_faults():
    assert not v.v1(_mut(lambda e: e["variables"].update(categories=["a"] * 0 + ["a", "b", "c", "d", "e"])))[0]
    assert not v.v1(_mut(lambda e: e["variables"].update(all_have_unit_and_category=False)))[0]
    assert not v.v1(_mut(lambda e: e["variables"]["presets"]["motor"].update(unknown=["zz"])))[0]
    assert not v.v1(_mut(lambda e: e["variables"]["presets"].pop("aero")))[0]
    assert not v.v1(_mut(lambda e: e["variables"]["expressions"][0].update(max_rel=1e-9)))[0]
    assert not v.v1(_mut(lambda e: e["variables"]["expressions"][0].update(unit="m/s")))[0]
    assert not v.v1(_mut(lambda e: e["variables"].update(syntax_error={"message": "x"})))[0]
    assert not v.v1(_mut(lambda e: e["variables"]["unsafe"][0].update(refused=False)))[0]
    assert not v.v1(_mut(lambda e: e["variables"]["unsafe"].pop()))[0]


def test_e2_faults():
    for k, bad in (("csv_rows_max_rel", 1e-6), ("p_max_rel", 2e-6), ("T_max_rel", 2e-6), ("rho_max_rel", 2e-6), ("wind_max_abs", 1e-6),
                   ("heights_compared", 3), ("date_reaches_rocketpy", False), ("set04_defaults_applied", False), ("isa_unchanged", False)):
        assert not v.e2(_mut(lambda e, k=k, bad=bad: e["environment"].update({k: bad})))[0], k


def test_s1_p1_b2_n1_faults():
    for k in ("motor", "design", "environment", "recovery", "flight_to_mc", "undo_restores"):
        assert not v.s1(_mut(lambda e, k=k: e["stale"].update({k: False})))[0]
    assert not v.p1(_mut(lambda e: e["carry"].update(flight_deps=["design", "aero", "recovery"])))[0]
    assert not v.p1(_mut(lambda e: e["carry"].update(flight_input_model_is_pydantic=False)))[0]
    assert not v.p1(_mut(lambda e: e["carry"].update(pipeline_solved=["design"])))[0]
    assert not v.b2(_mut(lambda e: e["byte_identity"].update(failed=["p4"], identical=6)))[0]
    assert not v.b2(_mut(lambda e: e["byte_identity"].update(flight_reset_identical=False)))[0]
    assert not v.b2(_mut(lambda e: e["byte_identity"].update(files=3, identical=3)))[0]
    assert not v.n1(_mut(lambda e: e["network"].update(attempts=1)))[0]
    assert not v.n1(_mut(lambda e: e["network"].update(flights=9)))[0]


def test_page_checks(tmp_path):
    ui = good_ui(tmp_path)
    assert v.p2(ui)[0] and v.g1(ui)[0]
    assert v.u1(ui, tmp_path)[0]
    bad = copy.deepcopy(ui)
    bad["source"] = "headless-chrome"
    assert not v.p2(bad)[0] and not v.g1(bad)[0] and not v.u1(bad, tmp_path)[0]
    for mut in (lambda u: u["perf"]["page_switch"].update(first_ms=150.0), lambda u: u["perf"]["page_switch"].update(later_ms=[20.0, 151.0, 3.0]),
                lambda u: u["perf"]["page_switch"].update(later_ms=[20.0, 21.0])):
        b = copy.deepcopy(ui)
        mut(b)
        assert not v.p2(b)[0]
    for mut in (lambda u: u["perf"]["plot"].update(fps=29.9), lambda u: u["perf"]["plot"].update(points=9999)):
        b = copy.deepcopy(ui)
        mut(b)
        assert not v.g1(b)[0]
    for mut in (lambda u: u["coverage"].pop("UX-MP1"), lambda u: u["coverage"]["FLT-17"].append({"name": "x", "ok": False}),
                lambda u: u.update(console_errors=1), lambda u: u.update(numbers={"equal": False}),
                lambda u: u.update(screenshots=u["screenshots"][:9]),
                lambda u: u.update(screenshots=[dict(s, theme="dark") for s in u["screenshots"]])):
        b = copy.deepcopy(ui)
        mut(b)
        assert not v.u1(b, tmp_path)[0]


def test_capture_check():
    cap, tour = good_capture()
    assert v.n2(cap, tour)[0]
    for mut in (lambda c, t: c.update(task="T14"), lambda c, t: c.update(app_events_not_excepted=1), lambda c, t: c.update(app_dns_not_excepted=2),
                lambda c, t: c.update(app_events_loopback=0), lambda c, t: c.update(network={"default_routes": 0}),
                lambda c, t: c.update(etw_ok=False), lambda c, t: t["tour"].update(pages=["designer"]),
                lambda c, t: t["tour"].update(flight_status="stale"), lambda c, t: t["tour"].update(errors=["boom"])):
        c, t = copy.deepcopy(cap), copy.deepcopy(tour)
        mut(c, t)
        assert not v.n2(c, t)[0]
    assert not v.n2(None, tour)[0]


def test_x1_flags_branding_and_offbox(tmp_path):
    d = tmp_path / "app/ui/shell/js/pages"
    d.mkdir(parents=True)
    (d / "flight.js").write_text('const a = "Altitude";\n// RocketPy in a comment is fine\n', encoding="utf-8")
    assert v.x1(tmp_path)[0]
    (d / "flight_plot.js").write_text('const t = "Flown by RocketPy";\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
    (d / "flight_plot.js").write_text('fetch("https://tile.example.org/1/2/3.png");\n', encoding="utf-8")
    assert not v.x1(tmp_path)[0]
    (d / "flight_plot.js").write_text('fetch("http://127.0.0.1:1234/v1/flight/state");\n', encoding="utf-8")
    assert v.x1(tmp_path)[0]


def test_thresholds_are_plan_values():
    assert v.REBUILT_TOL == 0.005 and v.MEASURED_TOL == 0.02 and v.MEASURED_APOGEE_M == 458.97
    assert v.MARGIN_TOL == 0.1 and v.BALLISTIC_TOL == 0.05 and v.PAGE_SWITCH_MS == 150.0 and v.PLOT_FPS_MIN == 30.0
    assert v.SOURCE == "laptop" and v.UI_SOURCE == "webview2" and v.ROCKETPY_VERSION == "1.13.0"
    assert set(v.REBUILT_CASES) == {"V-FLT-21", "V-FLT-01"}
