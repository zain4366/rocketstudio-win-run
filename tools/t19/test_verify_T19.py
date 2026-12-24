"""Negative and positive tests of verify_T19 (T19 "Checks first"): every measured check refuses cloud sources and data that misses
its threshold by a little, and passes data that meets it. Synthetic inputs only; nothing here measures anything."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T19 as V  # noqa: E402


def good() -> dict:
    feeds = list(V.FEEDS)
    return {
        "source": "laptop",
        "regression_closed_form": {"cases": [
            {"name": f"law{i}", "n": n, "dt_s": 0.001, "points": 4000, "max_rel_R": 1e-5, "max_rel_mdot_fuel": 2e-5,
             "rel_fuel_burned": 1e-5} for i, n in enumerate((0.5, 0.62, 0.8))]},
        "mass_conservation": {"runs": [{"feed": f, "ox_rel": 1e-6, "fuel_rel": 1e-6, "nozzle_rel": 1e-9,
                                        "vapour_phase_included": f == "n2o_blowdown"} for f in feeds]},
        "n2o_properties": {"backend": "CoolProp 8.0.0", "table_vs_direct_max_rel": 2e-6,
                           "points": [{"T_K": 245 + 10 * i, "p_rel": 1e-5, "rho_l_rel": 1e-5, "rho_v_rel": 1e-5, "dh_lv_rel": 1e-5,
                                       "ds_lv_rel": 1e-5} for i in range(7)]},
        "dyer": {"case": "V-HYB-04", "cd": 0.77, "cd_from": "paper",
                 "points": [{"two_phase": True, "dp_Pa": 1.3e6 + 1e5 * i, "measured_kg_s": 0.1, "dyer_kg_s": 0.105,
                             "read_error_rel": 0.01} for i in range(9)]},
        "injector_alongside": {"result_has_all_three": True,
                               "points": [{"name": f"p{i}", "dyer_kg_s": 0.1, "spi_kg_s": 0.12, "hem_kg_s": 0.08} for i in range(12)]},
        "blowdown": {"case": "V-HYB-05", "p0_measured_Pa": 4.2e6,
                     "points": [{"t_s": 0.2 * i, "p_meas_Pa": 4.2e6 - 1e5 * i, "p_model_Pa": (4.2e6 - 1e5 * i) * 1.05,
                                 "read_error_rel": 0.005} for i in range(20)],
                     "burn_time": {"measured_s": 5.0, "model_s": 5.2, "read_error_rel": 0.01}},
        "vapour_phase": {"runout_s": 5.1, "vapour_points": 40, "p_monotonic_decreasing": True, "quality_end": 1.0, "end_s": 7.0},
        "flux_warning": {"outside": {"warned": True, "law": "ZK06-01", "range_kg_m2s": [16.0, 369.0], "span_s": [0.0, 0.4],
                                     "badge": "OUTSIDE VALIDATED RANGE"},
                         "inside": {"warned": False, "badge": "VERIFIED"}},
        "grid": {"shipped": ["N2O/HTPB"], "pairs": [{"pair": "N2O/HTPB", "points": 400, "cell_centres_included": True,
                                                     "max_rel": {q: 5e-4 for q in V.GRID_QUANTITIES}, "code_hash_match": True,
                                                     "generated_by_source": "laptop"}]},
        "dt_convergence": {"runs": [{"feed": f, "coarse_dt_s": 0.001, "fine_dt_s": 0.00025, "it_coarse": 1000.0, "it_fine": 1000.5,
                                     "pc_max_coarse": 3e6, "pc_max_fine": 3.001e6, "tb_coarse": 5.0, "tb_fine": 5.0005}
                                    for f in feeds]},
        "hazards": {"flags": [{"id": f, "raised": True, "cleared": True, "raised_at": "x", "cleared_at": "y", "condition": "c",
                               "label": V.HAZARD_LABEL} for f in V.HAZARD_FLAGS]},
        "sizing": {"runs": [{"feed": f, "dt_s": 0.001,
                             "targets": {"average_thrust_N": 500.0, "burn_time_s": 5.0, "pc_ignition_Pa": 3e6,
                                         "of_average": 6.0 if f == "constant" else None, "grain_od_m": 0.1 if f == "constant" else None},
                             "achieved": {"average_thrust_N": 505.0, "burn_time_s": 4.95, "pc_ignition_Pa": 3.03e6, "of_average": 6.06,
                                          "grain_od_m": 0.1},
                             "proposal": {"grain": {"x": 1}, "throat_diameter_m": 0.01, "eps": 4.0, "tank": {"x": 1},
                                          "injector": {"x": 1}}} for f in feeds]},
        "outputs": {"series": list(V.OUTPUT_SERIES), "summary": list(V.SUMMARY_FIELDS), "peak_pc_instant": list(V.PEAK_FIELDS),
                    "hardware": list(V.EXPORT_HARDWARE), "of_shift": {"start": 3.0, "end": 8.0}, "warnings_list": True,
                    "export_roundtrip_eng": True},
        "pipeline": {"pipeline_solved": True, "cli_solved": True, "stale_on_throat": True, "stale_on_thermo": True,
                     "flight_depends": True, "routes": {r: 200 for r in V.API_ROUTES}},
        "env": {"CoolProp": "8.0.0", "CoolProp_build_venv": "8.0.0"},
    }


MEASURED = [("r1", "regression_closed_form"), ("m1", "mass_conservation"), ("n1", "n2o_properties"), ("d1", "dyer"),
            ("s1", "injector_alongside"), ("b1", "blowdown"), ("v1", "vapour_phase"), ("w1", "flux_warning"), ("g1", "grid"),
            ("c1", "dt_convergence"), ("h1", "hazards"), ("z1", "sizing"), ("o1", "outputs"), ("p1", "pipeline")]


@pytest.mark.parametrize("fn,part", MEASURED)
def test_good_data_passes(fn, part):
    ok, msg = getattr(V, fn)(good())
    assert ok, msg


@pytest.mark.parametrize("fn,part", MEASURED)
def test_cloud_source_refused(fn, part):
    e = good()
    e["source"] = "cloud"
    ok, msg = getattr(V, fn)(e)
    assert not ok and "cloud" in msg


@pytest.mark.parametrize("fn,part", MEASURED)
def test_missing_part_and_error_refused(fn, part):
    e = good()
    del e[part]
    assert not getattr(V, fn)(e)[0]
    e = good()
    e[part] = {"error": "boom"}
    assert not getattr(V, fn)(e)[0]
    assert not getattr(V, fn)(None)[0]


def test_r1_tolerance_edge_and_law_count():
    e = good()
    e["regression_closed_form"]["cases"][1]["max_rel_R"] = 0.0051
    assert not V.r1(e)[0]
    e = good()
    e["regression_closed_form"]["cases"][1]["max_rel_R"] = 0.0049
    assert V.r1(e)[0]
    e = good()
    e["regression_closed_form"]["cases"][2]["n"] = 0.5
    assert not V.r1(e)[0]                      # only two different n
    e = good()
    e["regression_closed_form"]["cases"][0]["dt_s"] = 0.0005
    assert not V.r1(e)[0]


def test_m1_tolerance_feeds_and_vapour():
    e = good()
    e["mass_conservation"]["runs"][0]["fuel_rel"] = 0.00101
    assert not V.m1(e)[0]
    e = good()
    e["mass_conservation"]["runs"] = e["mass_conservation"]["runs"][:3]
    assert not V.m1(e)[0]
    e = good()
    e["mass_conservation"]["runs"][1]["vapour_phase_included"] = False
    assert not V.m1(e)[0]


def test_n1_tolerance_stub_and_table():
    e = good()
    e["n2o_properties"]["points"][3]["rho_v_rel"] = 0.0011
    assert not V.n1(e)[0]
    e = good()
    e["n2o_properties"]["backend"] = "CoolProp 0.0.0-cloud-stub"
    assert not V.n1(e)[0]
    e = good()
    e["n2o_properties"]["table_vs_direct_max_rel"] = 2e-4
    assert not V.n1(e)[0]
    e = good()
    e["n2o_properties"]["points"] = e["n2o_properties"]["points"][:6]
    assert not V.n1(e)[0]


def test_d1_point_tolerance_cd_and_read_error():
    e = good()
    e["dyer"]["points"][4]["dyer_kg_s"] = 0.1101
    assert not V.d1(e)[0]
    e = good()
    e["dyer"]["points"][4]["dyer_kg_s"] = 0.0901      # 9.9 % low: inside
    assert V.d1(e)[0]
    e = good()
    e["dyer"]["cd_from"] = "fit"
    assert not V.d1(e)[0]
    e = good()
    e["dyer"]["points"][0]["read_error_rel"] = 0.025
    assert not V.d1(e)[0]
    e = good()
    for q in e["dyer"]["points"][:2]:
        q["two_phase"] = False
    assert not V.d1(e)[0]                      # 7 two-phase points left


def test_s1_dyer_outside_bounds():
    e = good()
    e["injector_alongside"]["points"][3]["dyer_kg_s"] = 0.13
    assert not V.s1(e)[0]
    e = good()
    e["injector_alongside"]["result_has_all_three"] = False
    assert not V.s1(e)[0]


def test_b1_pressure_burn_time_floor():
    e = good()
    e["blowdown"]["points"][5]["p_model_Pa"] = e["blowdown"]["points"][5]["p_meas_Pa"] * 1.101
    assert not V.b1(e)[0]
    e = good()
    e["blowdown"]["burn_time"]["model_s"] = 5.51
    assert not V.b1(e)[0]
    e = good()
    e["blowdown"]["burn_time"]["model_s"] = 4.51
    assert V.b1(e)[0]
    e = good()                                  # a point below the floor does not count, even if far off
    e["blowdown"]["points"].append({"t_s": 9.0, "p_meas_Pa": 0.5e6, "p_model_Pa": 2e6, "read_error_rel": 0.01})
    assert V.b1(e)[0]
    e = good()
    e["blowdown"]["points"] = e["blowdown"]["points"][:14]
    assert not V.b1(e)[0]


def test_v1_vapour_phase():
    for k, bad in (("runout_s", None), ("vapour_points", 9), ("p_monotonic_decreasing", False), ("quality_end", 0.98)):
        e = good()
        e["vapour_phase"][k] = bad
        assert not V.v1(e)[0], k


def test_w1_warning_content_and_inside():
    e = good()
    e["flux_warning"]["outside"]["warned"] = False
    assert not V.w1(e)[0]
    e = good()
    e["flux_warning"]["outside"]["badge"] = "VERIFIED"
    assert not V.w1(e)[0]
    e = good()
    e["flux_warning"]["inside"]["warned"] = True
    assert not V.w1(e)[0]
    e = good()
    del e["flux_warning"]["outside"]["span_s"]
    assert not V.w1(e)[0]


def test_g1_tolerance_hash_and_shipped():
    e = good()
    e["grid"]["pairs"][0]["max_rel"]["gamma"] = 0.00201
    assert not V.g1(e)[0]
    e = good()
    e["grid"]["pairs"][0]["code_hash_match"] = False
    assert not V.g1(e)[0]
    e = good()
    e["grid"]["shipped"] = ["N2O/HTPB", "N2O/paraffin"]
    assert not V.g1(e)[0]
    e = good()
    e["grid"]["pairs"][0]["points"] = 199
    assert not V.g1(e)[0]
    e = good()
    e["grid"]["pairs"][0]["generated_by_source"] = "cloud"
    assert not V.g1(e)[0]


def test_c1_convergence():
    e = good()
    e["dt_convergence"]["runs"][0]["it_coarse"] = 1001.6       # 0.11 %
    assert not V.c1(e)[0]
    e = good()
    e["dt_convergence"]["runs"][0]["tb_coarse"] = 5.0 - 0.0016  # 2.1 ms on a 5 s burn: inside max(0.1 % = 5 ms, 1 ms)
    assert V.c1(e)[0]
    e = good()
    e["dt_convergence"]["runs"][0]["tb_coarse"] = 5.0 - 0.006
    assert not V.c1(e)[0]
    e = good()
    e["dt_convergence"]["runs"][0]["fine_dt_s"] = 0.0005
    assert not V.c1(e)[0]


def test_h1_flags():
    e = good()
    e["hazards"]["flags"] = e["hazards"]["flags"][1:]
    assert not V.h1(e)[0]
    e = good()
    e["hazards"]["flags"][2]["cleared"] = False
    assert not V.h1(e)[0]
    e = good()
    e["hazards"]["flags"][0]["label"] = "guidance"
    assert not V.h1(e)[0]


def test_z1_sizing():
    e = good()
    e["sizing"]["runs"][0]["achieved"]["average_thrust_N"] = 511.0
    assert not V.z1(e)[0]
    e = good()
    e["sizing"]["runs"][0]["achieved"]["grain_od_m"] = 0.1001
    assert not V.z1(e)[0]
    e = good()
    del e["sizing"]["runs"][1]["proposal"]["tank"]
    assert not V.z1(e)[0]
    e = good()
    e["sizing"]["runs"][2]["dt_s"] = 0.005
    assert not V.z1(e)[0]
    e = good()
    for r in e["sizing"]["runs"]:
        r["targets"]["of_average"] = None
    assert not V.z1(e)[0]


def test_o1_and_p1_missing_fields():
    e = good()
    e["outputs"]["series"].remove("port_diameter_m")
    assert not V.o1(e)[0]
    e = good()
    e["outputs"]["hardware"].remove("loaded_mass_kg")
    assert not V.o1(e)[0]
    e = good()
    e["pipeline"]["stale_on_thermo"] = False
    assert not V.p1(e)[0]
    e = good()
    e["pipeline"]["routes"]["GET /v1/hybrid/review"] = 500
    assert not V.p1(e)[0]


def _repo(tmp_path: Path) -> Path:
    for rel in ("engine/requirements.txt", "docs/licences.md", "app/sidecar/rocketstudio-sidecar.spec",
                "tools/packaging/probe_imports.py", "PLAN.md", "tools/run_T6.ps1", "shared/constants.json"):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text((ROOT / rel).read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def test_e1_needs_pin_row_spec_probe_bundle_and_about(tmp_path):
    r = _repo(tmp_path)
    req = r / "engine/requirements.txt"
    if "CoolProp==" not in req.read_text(encoding="utf-8"):
        req.write_text(req.read_text(encoding="utf-8") + "\nCoolProp==8.0.0\n", encoding="utf-8")
    ver = __import__("re").search(r"^CoolProp==(\S+)", req.read_text(encoding="utf-8"), __import__("re").M).group(1)
    lic, idx = tmp_path / "lic.json", tmp_path / "idx.json"
    lic.write_text(json.dumps({"rows": [{"name": "CoolProp", "version": ver}]}), encoding="utf-8")
    idx.write_text(json.dumps({"entries": [{"name": "CoolProp", "files": ["python/CoolProp/LICENSE"],
                                            "extra_files": ["python/CoolProp/miniz-LICENSE.txt", "python/CoolProp/header-only-NOTICES.txt",
                                                            "standard/MPL-2.0.txt"]}]}), encoding="utf-8")
    eng = {"env": {"CoolProp": ver, "CoolProp_build_venv": ver}}
    logs = tmp_path / "t2logs"
    logs.mkdir()
    good = ["_internal/CoolProp/CoolProp.pyd", "_internal/coolprop.libs/msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll"]

    def built(files=good, hybrid={"ok": True, "coolprop": ver}):  # noqa: B006
        (logs / "bundle_files.json").write_text(json.dumps({"files": files}), encoding="utf-8")
        (logs / "selfcheck_frozen.json").write_text(json.dumps({"ok": True, "hybrid": hybrid}), encoding="utf-8")
    built()
    lmd = r / "docs/licences.md"
    rows = [ln for ln in lmd.read_text(encoding="utf-8").splitlines() if ln.startswith("| CoolProp")]
    spec = r / "app/sidecar/rocketstudio-sidecar.spec"
    probe = r / "tools/packaging/probe_imports.py"
    if not (rows and "Bundled" in rows[0] and ver in rows[0]) or "CoolProp" not in spec.read_text(encoding="utf-8") \
            or "CoolProp" not in probe.read_text(encoding="utf-8"):
        # the checks commit precedes the packaging work: the check must fail now
        assert not V.e1(eng, r, lic, idx, logs)[0]
        return
    ok, msg = V.e1(eng, r, lic, idx, logs)
    assert ok, msg
    # the C++ runtime left behind; the 29 MB of headers shipped; a frozen exe that cannot (or did not) solve a hybrid
    for files, hybrid, word in ((good[:1], {"ok": True, "coolprop": ver}, "msvcp140"),
                                (good + ["_internal/CoolProp/include/CoolProp.h"], {"ok": True, "coolprop": ver}, "unused"),
                                (good, {"ok": False, "error": "ImportError: DLL load failed"}, "DLL load failed"),
                                (good, {}, "not run")):
        built(files, hybrid)
        ok, msg = V.e1(eng, r, lic, idx, logs)
        assert not ok and word in msg, msg
    built()
    bad = copy.deepcopy(eng)
    bad["env"]["CoolProp_build_venv"] = None
    assert not V.e1(bad, r, lic, idx, logs)[0]
    idx.write_text(json.dumps({"entries": [{"name": "CoolProp", "files": ["python/CoolProp/LICENSE"],
                                            "extra_files": ["python/CoolProp/miniz-LICENSE.txt"]}]}), encoding="utf-8")
    ok, msg = V.e1(eng, r, lic, idx, logs)
    assert not ok and "header-only" in msg
    idx.write_text(json.dumps({"entries": [{"name": "CoolProp", "files": ["python/CoolProp/LICENSE"]}]}), encoding="utf-8")
    assert not V.e1(eng, r, lic, idx, logs)[0]


def test_f1_detects_unfrozen_plan(tmp_path):
    r = _repo(tmp_path)
    (r / "docs" / "adr").mkdir(parents=True, exist_ok=True)
    plan = (r / "PLAN.md").read_text(encoding="utf-8")
    (r / "PLAN.md").write_text(plan.replace("frozen at T19", "proposed"), encoding="utf-8")
    assert not V.f1(r)[0]


def test_q1_known_failures_exact(tmp_path):
    r = _repo(tmp_path)
    t19 = ("function Stage-Env {\n    Invoke-Child 'run_T2.ps1' @('-Stage', 'venv')\n}\n"
           "$KnownFailures = @{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2'); 'verify_T19' = @('A1', 'B1') }\n# writes logs\\known_failures.json\n"
           "$env:ROCKETSTUDIO_TC_BUNDLE = 'required'\n        'tcbundle'  = { Stage-TcBundle }\n")
    (r / "tools" / "run_T19.ps1").write_text(t19, encoding="utf-8")
    ok, msg = V.q1(r)
    assert ok, msg
    (r / "tools" / "run_T19.ps1").write_text(t19.replace("'verify_T15' = @('B1')", "'verify_T15' = @('B1', 'B2')"), encoding="utf-8")
    assert not V.q1(r)[0]
    # T18's known failure FR-T17-01 dropped, or an installer that may be built without the ThrustCurve.org snapshot (MOT-07)
    (r / "tools" / "run_T19.ps1").write_text(t19.replace(" 'verify_T17' = @('S2');", ""), encoding="utf-8")
    assert not V.q1(r)[0]
    (r / "tools" / "run_T19.ps1").write_text(t19.replace("$env:ROCKETSTUDIO_TC_BUNDLE = 'required'", ""), encoding="utf-8")
    assert not V.q1(r)[0]
    (r / "tools" / "run_T19.ps1").write_text(t19.replace("'run_T2.ps1' @('-Stage', 'venv')", "'run_T2.ps1' @('-Stage', 'sidecar')"),
                                             encoding="utf-8")
    assert not V.q1(r)[0]


def test_a1_and_t1():
    gold = {"source": "laptop", "cases": [{"id": c, "reference": {"status": "pass"}, "golden": {"status": "pass"}} for c in V.CASES]}
    assert V.a1(gold)[0]
    g2 = copy.deepcopy(gold)
    g2["cases"][3]["reference"]["status"] = "fail"
    assert not V.a1(g2)[0]
    g2 = copy.deepcopy(gold)
    g2["source"] = "cloud"
    assert not V.a1(g2)[0]
    assert V.t1(good(), gold)[0]
    assert not V.t1(dict(good(), source="cloud"), gold)[0]


def test_plan_85_values_match_constants():
    """The values F1 looks for in PLAN 8.5 are the constants the checks use."""
    assert V.PLAN_85_VALUES["tank pressure history"] == f"{V.BLOW_P_TOL:.0%}".replace("%", " %")
    assert V.PLAN_85_VALUES["burn time"] == f"{V.BLOW_TB_TOL:.0%}".replace("%", " %")
    assert V.PLAN_85_VALUES["mass conservation"] == f"{V.MASS_TOL:.1%}".replace("%", " %")
    assert V.PLAN_85_VALUES["closed-form single-port regression"] == f"{V.REG_CLOSED_TOL:.1%}".replace("%", " %")
    assert V.PLAN_85_VALUES["Dyer"] == f"{V.DYER_TOL:.0%}".replace("%", " %")
    assert V.PLAN_85_VALUES["grid interpolation"] == f"{V.GRID_TOL:.1%}".replace("%", " %")
    assert V.PLAN_85_VALUES["time-step convergence"] == f"{V.DT_TOL:.1%}".replace("%", " %")
    assert V.PLAN_85_VALUES["sizing round trip"] == f"{V.SIZING_TOL:.0%}".replace("%", " %")
