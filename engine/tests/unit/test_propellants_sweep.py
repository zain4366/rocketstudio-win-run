"""PRP-03: O/F and pc sweeps, optimum O/F marker and the Isp(O/F, pc) map. Runs without NASA CEA
(the points come from the embedded tables); real CEA numbers are measured by tools/run_T7.py."""

import math

import json

import pytest

from rocketstudio.propellants import sweep
from rocketstudio.thermo import api

LOX_RP1 = {"fuel": [["RP-1", 1.0, 298.15]], "oxidizer": [["O2(L)", 1.0, 90.17]]}


@pytest.fixture(autouse=True)
def no_cea(monkeypatch):
    def missing():
        raise api.ThermoError("CEA_MISSING", "NASA CEA (pip package 'cea') is not installed")
    monkeypatch.setattr(api, "_cea", missing)
    monkeypatch.setattr(api, "_CEA", None)        # as without CEA installed (see test_propellants_sources.no_cea)


def spec(**kw):
    s = {"kind": "of", "propellants": LOX_RP1, "eps": 20.0, "of": {"min": 2.0, "max": 3.0, "n": 21},
         "pc_Pa": {"values": [2e6, 7e6, 2e7]}, "ambient_p_Pa": 101325.0}
    s.update(kw)
    return s


def test_PRP_03_of_sweep_with_pressure_curves_and_optimum():
    r = sweep.run(spec())
    assert r["kind"] == "of" and len(r["of"]) == 21 and r["pc_Pa"] == [2e6, 7e6, 2e7]
    for q in sweep.QUANTITIES:
        assert len(r["data"][q]) == 3 and all(len(row) == 21 for row in r["data"][q])
        assert all(isinstance(v, float) and math.isfinite(v) for row in r["data"][q] for v in row)
    assert r["failed"] == [] and r["points"] == 63
    assert [s["kind"] for s in r["sources"]] == ["table"] and r["sources"][0]["badge"] == "ESTIMATE" and r["estimate"]
    assert r["sources"][0]["label"].startswith("Embedded table")
    for j, o in enumerate(r["optimum"]):
        ys = r["data"]["Isp_vac_s"][j]
        assert not o["at_edge"] and o["refined"]
        assert r["of"][o["index"] - 1] <= o["of"] <= r["of"][o["index"] + 1]
        assert o["value"] >= max(ys) - 1e-9 and o["value"] < max(ys) * 1.001
    # optimum O/F rises with chamber pressure for LOX/RP-1 (less dissociation)
    assert r["optimum"][0]["of"] < r["optimum"][1]["of"] < r["optimum"][2]["of"]
    # sea-level Isp is below vacuum Isp by the pressure term
    assert all(sl < vac for sl, vac in zip(r["data"]["Isp_sl_s"][1], r["data"]["Isp_vac_s"][1]))


def test_PRP_03_pc_sweep_and_map():
    r = sweep.run(spec(kind="pc", of=2.6, pc_Pa={"min": 2e6, "max": 2e7, "n": 10}))
    assert r["kind"] == "pc" and len(r["pc_Pa"]) == 10 and r["optimum"] == []
    tc = [row[0] for row in r["data"]["Tc_K"]]
    assert tc == sorted(tc)                               # hotter at higher pressure
    m = sweep.run(spec(kind="map", of={"min": 2.0, "max": 3.0, "n": 11}, pc_Pa={"min": 2e6, "max": 2e7, "n": 7, "spacing": "log"}))
    assert m["points"] == 77 and len(m["data"]["Isp_vac_s"]) == 7 and len(m["optimum"]) == 7
    assert m["pc_Pa"][0] == 2e6 and m["pc_Pa"][-1] == 2e7
    assert m["pc_Pa"][1] / m["pc_Pa"][0] == pytest.approx(m["pc_Pa"][2] / m["pc_Pa"][1])


def test_PRP_03_objective_and_explicit_values():
    r = sweep.run(spec(of={"values": [2.0, 2.4, 2.56, 2.73, 3.0]}, pc_Pa=6894757.293168, eps=None, pe_Pa=101325.35,
                       ambient_p_Pa=101325.35, objective="Isp_amb_s"))
    assert r["of"] == [2.0, 2.4, 2.56, 2.73, 3.0] and r["objective"] == "Isp_amb_s"
    o = r["optimum"][0]
    assert 2.4 < o["of"] < 2.9


def test_PRP_03_failed_points_are_null_and_listed():
    # sweep across the end of the LOX/RP-1 table (T8: read its reach instead of assuming T1's 3.0)
    from rocketstudio.core.appinfo import data_dir
    top = max(json.loads((data_dir() / "propellants" / "tables" / "lox_rp_1.json").read_text(encoding="utf-8"))["axes"]["of"])
    r = sweep.run(spec(of={"min": 2.0, "max": top + 0.4, "n": 8}, pc_Pa={"values": [7e6]}, kind="of"))
    assert r["failed"] and all(f["of"] > top and f["code"] == "NO_DATA_SOURCE" for f in r["failed"])
    row = r["data"]["Isp_vac_s"][0]
    assert row[-1] is None and row[0] is not None
    assert r["optimum"][0] is not None


def test_PRP_03_serial_pool_and_chunk_size_give_identical_results():
    s = sweep.normalise(spec(of={"min": 2.0, "max": 3.0, "n": 15}))
    a = sweep.run(s)
    b = sweep.run(s, chunk=4)
    c = sweep.run(s, runner=sweep.pool_runner(2, sources=("table", "screening")), chunk=5)
    assert a["data"] == b["data"] == c["data"] and a["optimum"] == c["optimum"]


def test_PRP_03_progress_and_cancel():
    seen = []
    sweep.run(spec(), progress=lambda done, total: seen.append((done, total)), chunk=10)
    assert seen[-1] == (63, 63) and [d for d, _ in seen] == sorted(d for d, _ in seen) and len(seen) == 7
    with pytest.raises(InterruptedError):
        sweep.run(spec(), cancelled=lambda: True)


def test_PRP_03_spec_errors_name_the_field():
    for bad, field in ((dict(kind="x"), "kind"), (dict(eps=None), "eps"), (dict(of={"min": 3, "max": 2, "n": 5}), "of"),
                       (dict(of={"min": 1, "max": 3, "n": 400}, pc_Pa={"min": 1e6, "max": 2e6, "n": 100}, kind="map"), "of"),
                       (dict(objective="thrust"), "objective"), (dict(kind="pc"), "pc_Pa"),
                       (dict(eps=None, pe_Pa=3e6), "pe_Pa"), (dict(propellants={}), "propellants")):
        with pytest.raises(sweep.SweepError) as e:
            sweep.normalise(spec(**bad))
        assert e.value.field == field, (bad, e.value.as_dict())


def test_optimum_and_band():
    xs = [1.0, 2.0, 3.0, 4.0, 5.0]
    ys = [-(x - 3.3) ** 2 + 10 for x in xs]
    o = sweep.optimum(xs, ys)
    assert o["x"] == pytest.approx(3.3) and o["y"] == pytest.approx(10.0) and o["refined"] and not o["at_edge"]
    assert sweep.optimum(xs, [1, 2, 3, 4, 5])["at_edge"]
    assert sweep.optimum(xs, [None] * 5) is None
    lo, hi = sweep.band(xs, ys, 10.0, 0.1)                 # y >= 9: |x - 3.3| <= 1, by linear interpolation
    assert 2.0 < lo < 2.6 and 4.0 < hi < 4.6
