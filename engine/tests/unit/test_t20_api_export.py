"""T20: hybrid exports through the SOL-10 writers (HYB-06) on a hybrid-shaped result, the test_data module through the pipeline,
CLI and stale graph (M1), and the /v1/testdata and T20 /v1/hybrid routes in an in-process sidecar."""

import json
import math
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import run_T20 as R  # noqa: E402
import verify_T20 as V  # noqa: E402
from rocketstudio.solid.ballistics import motor_class  # noqa: E402


def hybrid_like(n: int = 400) -> tuple[dict, dict]:
    """A result laid out as rocketstudio.hybrid.results.build writes it (no CoolProp needed): the writers' contract."""
    tb = 4.0
    t = [tb * i / (n - 1) for i in range(n)]
    th = [1200.0 * (1.0 - 0.3 * x / tb) if 0 < x < tb else 0.0 for x in t]
    pc = [2.8e6 * (1.0 - 0.3 * x / tb) if 0 < x < tb else 0.0 for x in t]
    mp0 = 5.0
    it = sum(0.5 * (th[i] + th[i + 1]) * (t[i + 1] - t[i]) for i in range(n - 1))
    cum, m = 0.0, []
    for i in range(n):
        if i:
            cum += 0.5 * (th[i] + th[i - 1]) * (t[i] - t[i - 1])
        m.append(mp0 * (1 - cum / it))
    curves = {"t_s": t, "thrust_amb_N": th, "thrust_vac_N": [x * 1.08 for x in th], "pc_Pa": pc, "p_tank_Pa": [4e6] * n,
              "T_tank_K": [290.0] * n, "quality": [0.1] * n, "of": [6.0] * n, "regression_rate_m_s": [1e-3] * n,
              "port_diameter_m": [0.03 + 0.02 * x / tb for x in t], "mdot_ox_kg_s": [1.0] * n, "mdot_fuel_kg_s": [0.17] * n,
              "propellant_mass_kg": m}
    nom = {"curves": curves, "total_impulse_Ns": it, "burn_time_s": tb, "average_thrust_N": it / tb, "peak_thrust_N": max(th),
           "isp_s": it / (9.80665 * mp0), "class": motor_class(it, it / tb), "throat_area_m2": math.pi * 0.022 ** 2 / 4,
           "exit_area_m2": math.pi * 0.05 ** 2 / 4, "port_diameter_final_m": 0.05}
    v = {"nominal": nom, "of_shift": {"start": 6.0}, "feed": {"kind": "n2o_blowdown", "oxidizer": "N2O"},
         "source": "NASA CEA grid for N2O/HTPB; N2O properties: CoolProp",
         "hardware": {"outer_diameter_m": 0.11, "length_m": 1.6, "dry_mass_kg": 6.5, "dry_mass_from": "entered", "propellant_mass_kg": mp0,
                      "loaded_mass_kg": 6.5 + mp0, "designation": "", "manufacturer": ""}}
    inputs = {"mode": "simulate", "grain": {"port_diameter_m": 0.03, "outer_diameter_m": 0.09, "length_m": 0.5},
              "nozzle": {"throat_diameter_m": 0.022, "exit_diameter_m": 0.05, "efficiency": 0.98}}
    return v, inputs


def test_hybrid_exports_meet_f1_on_a_hybrid_shaped_result():
    v, inputs = hybrid_like()
    out = R.export_checks(v, inputs)
    ok, msg = V.f1({"source": "laptop", "hybrid_export": out})
    assert ok, (msg, out["texts"])


def test_solid_texts_still_say_solid():
    from rocketstudio.solid import export as sol
    v, _ = hybrid_like()
    v.pop("of_shift")
    v.pop("feed")
    assert sol.motor_kind(v) == "solid" and "solid motor" in sol.to_eng(v)


def test_module_pipeline_cli_apply_meet_m1():
    out = R.p_module()
    ok, msg = V.m1({"source": "laptop", "module": out})
    assert ok, (msg, out.get("cli_tail"), out.get("apply_body"))


def test_testdata_routes(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
    from t6_helpers import req, start, stop
    from t7_helpers import DownEngines
    monkeypatch.setenv("ROCKETSTUDIO_USER_DATA", str(tmp_path / "user"))
    httpd, sc, _ = start(tmp_path, engines=DownEngines())
    try:
        port = httpd.server_port
        req(port, "POST", "/v1/project/new", {"name": "t20"})
        text = R._valid_csv(200)
        st, sn = req(port, "POST", "/v1/testdata/sniff", {"text": text})
        assert st == 200 and len(sn["preview"]) == 20
        st, bad = req(port, "POST", "/v1/testdata/sniff", {"text": ""})
        assert st == 422 and bad["code"] == "EMPTY"
        st, im = req(port, "POST", "/v1/testdata/import", {"text": text, "mapping": sn["proposed_mapping"], "name": "bench 1",
                                                           "motor": {"throat_diameter_m": 0.01, "propellant_mass_kg": 0.05}})
        assert st == 200 and im["record_id"] == "r1" and im["rows"] == 200
        st, pv = req(port, "POST", "/v1/testdata/preview", {"record_id": "r1", "settings": {"burn": {"start_s": 0.2, "end_s": 1.5}}})
        assert st == 200 and pv["burn"]["start_s"] == 0.2 and pv["burn"]["manual"] == {"start": True, "end": True}
        st, _ = req(port, "POST", "/v1/testdata/record", {"record_id": "r1", "settings": {"burn": {"start_s": 0.2}}, "coalesce": "handles"})
        assert st == 200
        st, vw = req(port, "GET", "/v1/testdata/view")
        assert st == 200 and vw["records"][0]["rows"] == 200 and vw["records"][0]["channels"] == ["pc", "thrust", "time"]
        st, e = req(port, "POST", "/v1/testdata/apply", {})
        assert st == 409
        st, e = req(port, "POST", "/v1/testdata/export", {"kind": "eng"})
        assert st == 409
        # TST-09: the trim preview of the measured curve (no hardware yet: no CG curve, no export)
        st, tp = req(port, "POST", "/v1/testdata/trim", {"record_id": "r1", "max_points": 12})
        assert st == 200 and tp["points_reduced"] <= 12 and tp["max_points"] == 12 and tp["cg"] is None and not tp["can_export"]
        assert tp["impulse_rel"] <= V.TRIM_IMPULSE_TOL and tp["peak_rel"] <= V.TRIM_PEAK_TOL and tp["reduced"]["thrust_N"][-1] == 0.0
        st, e = req(port, "POST", "/v1/testdata/trim", {"record_id": "r1", "trim_fraction": 0.9})
        assert st == 422 and e["code"] == "BAD_TRIM"
        st, _ = req(port, "POST", "/v1/testdata/record", {"record_id": "r1", "export": {"outer_diameter_m": 0.029, "length_m": 0.2,
                                                                                         "propellant_mass_kg": 0.05, "dry_cg_m": 0.12}})
        st, tp = req(port, "POST", "/v1/testdata/trim", {"record_id": "r1"})
        assert st == 200 and tp["can_export"] and len(tp["cg"]["cg_m"]) == tp["points_reduced"] and tp["max_points"] == 32
        st, e = req(port, "POST", "/v1/testdata/calibration", {"calibration": {"record_id": "nope", "model": "solid_bates", "fixed": {}}})
        assert st == 422
        st, e = req(port, "POST", "/v1/hybrid/export", {"kind": "eng"})
        assert st == 409
        st, d = req(port, "GET", "/v1/hybrid/drawings")
        assert st == 200 and d["drawings"] == []
        st, e = req(port, "POST", "/v1/hybrid/apply-proposal", {})
        assert st == 409
        st, _ = req(port, "POST", "/v1/testdata/remove", {"record_id": "r1"})
        assert st == 200 and req(port, "GET", "/v1/testdata/view")[1]["records"] == []
    finally:
        stop(httpd)
    _ = os, pytest


def _tank(kind: str, tank: dict, **cols) -> dict:
    """GET /v1/hybrid/tank on a stored result with the curves the feed writes."""
    from types import SimpleNamespace as NS

    from rocketstudio.api import t20
    n = len(cols["m_oxidizer_kg"])
    cur = dict({"t_s": [0.1 * i for i in range(n)], "p_tank_Pa": [5e6] * n, "T_tank_K": [290.0] * n, "quality": [None] * n, "pc_Pa": [3e6] * n}, **cols)
    m = {"status": "solved", "inputs": {}, "result": {"status": "solved", "values": {"feed": {"kind": kind}, "tank": tank, "nominal": {"curves": cur}}}}
    return t20.hybrid_tank(NS(session=NS(module=lambda mid: m)))


def test_tank_level_of_a_pressurant_topped_tank_is_the_feeds_own():
    """That feed stores no quality: the level comes from the N2O mass (it was empty at every instant)."""
    pytest.importorskip("CoolProp")
    from rocketstudio.hybrid import feeds, golden
    f = feeds.PressurantFeed(golden.demo_motor("n2o_pressurant")["feed"])
    mass = [f.mn0, 0.5 * f.mn0, f.s.rho_v * f.V]
    r = _tank("n2o_pressurant", {"volume_m3": f.V}, T_tank_K=[f.T] * 3, m_oxidizer_kg=mass)
    assert r["available"] and r["liquid_fraction"][0] == pytest.approx(f.liquid_fraction0, rel=1e-9)
    assert r["liquid_fraction"][1] == pytest.approx(f._split(mass[1])[0] / f.s.rho_l / f.V, rel=1e-9)
    assert r["liquid_fraction"][2] == pytest.approx(0.0, abs=1e-12)
    s = _tank("n2o_blowdown", {"volume_m3": f.V}, T_tank_K=[f.T] * 2, m_oxidizer_kg=[f.mn0, None], quality=[0.25, None])
    assert s["liquid_fraction"] == [pytest.approx(0.75 * f.mn0 / f.s.rho_l / f.V, rel=1e-9), None]


@pytest.mark.parametrize("feed", ["n2o_blowdown", "n2o_pressurant"])
def test_the_burn_stores_the_tank_level_the_route_would_compute(feed, monkeypatch):
    """Stored with the burn, so the Tank tab does not wait for the property table; the route's own value is the same."""
    pytest.importorskip("CoolProp")
    from types import SimpleNamespace as NS

    from rocketstudio.api import t20
    from rocketstudio.hybrid import golden, module, n2o
    values = module.run_simulate(golden.demo_motor(feed), {"dt_s": 0.01})[0]
    cur = values["nominal"]["curves"]
    stored = cur["liquid_fraction"]
    assert len(stored) == len(cur["t_s"]) and stored[0] == pytest.approx(values["tank"]["liquid_volume_fraction"], rel=1e-3)
    assert min(stored) >= 0.0 and stored[-1] < 0.02
    m = {"status": "solved", "inputs": {}, "result": {"status": "solved", "values": values}}
    sc = NS(session=NS(module=lambda mid: m))
    without = dict(cur)
    del without["liquid_fraction"]
    values["nominal"]["curves"] = without
    assert t20.hybrid_tank(sc)["liquid_fraction"] == pytest.approx(stored, abs=1e-9)
    values["nominal"]["curves"] = cur
    monkeypatch.setattr(n2o, "sat", lambda T: pytest.fail("the property table is not needed"))
    assert t20.hybrid_tank(sc)["liquid_fraction"] == stored


def test_feeds_without_an_n2o_tank_have_no_level():
    r = _tank("gox_regulated", {"bottle_volume_m3": 0.01}, m_oxidizer_kg=[3.0, 1.0])
    assert not r["available"] and "liquid_fraction" not in r and r["kind"] == "gox_regulated" and r["m_oxidizer_kg"] == [3.0, 1.0]


def test_defaults_give_the_of_range_of_every_grid():
    """The Define page's O/F limits are the shipped grids' own."""
    from rocketstudio.api import t19
    from rocketstudio.hybrid import grid
    d = t19.defaults(None)
    assert set(d["of_ranges"]) == set(d["pairs"])
    for pair in d["pairs_with_grid"]:
        edges = json.loads((grid.grids_dir() / f"{grid.PAIRS[pair]}.json").read_text(encoding="utf-8"))["of_edges"]
        assert d["of_ranges"][pair] == [edges[0][0], edges[-1][0]], pair


def test_hybrid_drawings_from_inputs():
    from rocketstudio.hybrid import export as hx
    v, inputs = hybrid_like()
    d = hx.drawings(inputs, v, "p", "solved")
    assert [x["id"] for x in d["drawings"]] == ["section", "port"] and d["can_export"]
    assert "PORT_BURNOUT" in d["drawings"][1]["layers"]
    sizing = {"mode": "sizing"}
    assert hx.drawings(sizing, None, "p", "absent")["drawings"] == []
