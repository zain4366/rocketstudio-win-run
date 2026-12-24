"""PRP-08: delivered-performance loss build-up. Each loss with its method and citation; every
correlation labelled ESTIMATE; ideal and delivered Isp side by side."""

import json
import math
from pathlib import Path

import pytest

from rocketstudio.propellants import ideal, losses, view

ROOT = Path(__file__).resolve().parents[3]
PSI, INCH = 6894.757293168, 0.0254


def point(g=1.2, pc=1000 * PSI, eps=9.0, pa=101325.0):
    nz = ideal.nozzle(g, pc, eps=eps, pa=pa)
    cs = ideal.cstar(3000.0, 0.025, g)
    return {"Isp_vac_s": nz["Cf_vac"] * cs / ideal.G0, "c_e_m_s": nz["Cf_mom"] * cs, "c_vac_m_s": nz["Cf_vac"] * cs,
            "cstar_m_s": cs, "eps": eps, "gamma": g, "pc_Pa": pc, "ambient_p_Pa": pa}


def rows(out):
    return {r["id"]: r for r in out["rows"]}


def test_PRP_08_five_losses_each_with_method_citation_and_label():
    out = losses.demo_build_up()
    assert [r["id"] for r in out["rows"]] == list(losses.ORDER)
    for r in out["rows"]:
        assert r["method"] and len(r["citation"]) > 20 and r["title"]
        assert r["kind"] in ("analytic", "correlation", "user")
        assert (r["label"] == "ESTIMATE") == (r["kind"] == "correlation")
        assert 0.0 <= r["fraction"] < 0.2 and r["dIsp_s"] == pytest.approx(r["fraction"] * out["ideal"]["Isp_vac_s"])
    r = rows(out)
    assert r["boundary_layer"]["kind"] == r["kinetic"]["kind"] == r["two_phase"]["kind"] == "correlation"
    assert r["divergence"]["kind"] == r["erosion"]["kind"] == "analytic"
    assert out["badge"] == "ESTIMATE" and out["method_id"] == "propellants.losses.buildup"
    assert out["delivered"]["Isp_vac_s"] == pytest.approx(out["ideal"]["Isp_vac_s"] * (1 - out["total_fraction"]))
    assert out["delivered"]["Isp_vac_s"] < out["ideal"]["Isp_vac_s"]
    assert out["left_out"] and "combustion (c*) efficiency" in out["left_out"]
    # the citations are the data file's, and unverified transcriptions say so
    data = json.loads((ROOT / "data/propellants/loss_methods.json").read_text(encoding="utf-8"))
    by = {m["id"]: m for m in data["methods"]}
    for lid, row in r.items():
        assert row["citation"] == by[lid]["source"] and row["verified"] == by[lid]["verified"]
        if not row["verified"]:
            assert "not" in row["transcription"]


def test_PRP_08_divergence_is_malinas_factor_on_the_momentum_term():
    p = point()
    for deg in (0.0, 10.0, 15.0, 20.0):
        a = math.radians(deg)
        out = losses.build_up(p, {"divergence": {"half_angle_rad": a}, "boundary_layer": {"mode": "off"},
                                  "two_phase": {"mode": "off"}, "kinetic": {"mode": "off"}, "erosion": {"mode": "off"}})
        d = rows(out)["divergence"]
        lam = (1 + math.cos(a)) / 2
        assert d["factor"] == pytest.approx(lam, abs=1e-15)
        assert d["fraction"] == pytest.approx((1 - lam) * p["c_e_m_s"] / p["c_vac_m_s"], rel=1e-14)
        # delivered vacuum thrust coefficient = lambda * momentum + pressure term
        nz = ideal.nozzle(p["gamma"], p["pc_Pa"], eps=p["eps"])
        cf_del = lam * nz["Cf_mom"] + (nz["Cf_vac"] - nz["Cf_mom"])
        assert out["delivered"]["Isp_vac_s"] == pytest.approx(cf_del * p["cstar_m_s"] / ideal.G0, rel=1e-13)
    assert (1 + math.cos(math.radians(15))) / 2 == pytest.approx(0.98296, abs=5e-6)


def test_PRP_08_boundary_layer_correlation_by_hand():
    p = point(pc=1000 * PSI, eps=9.0)
    out = losses.build_up(p, {"boundary_layer": {"throat_diameter_m": 1.0 * INCH, "time_s": 0.0}})
    # Pc = 1000 psia, Dt = 1 in, t = 0, eps = 9: 0.00365 * 1000^0.8 * (1 + 2) * 1 = 2.751 %
    assert rows(out)["boundary_layer"]["fraction"] == pytest.approx(0.00365 * 1000 ** 0.8 * 3 / 100, rel=1e-12)
    late = losses.build_up(p, {"boundary_layer": {"throat_diameter_m": 1.0 * INCH, "time_s": 1e4}})
    assert rows(late)["boundary_layer"]["fraction"] == pytest.approx(0.00365 * 1000 ** 0.8 / 100, rel=1e-9)
    steel = losses.build_up(p, {"boundary_layer": {"throat_diameter_m": 1.0 * INCH, "time_s": 5.0, "nozzle": "steel"}})
    assert rows(steel)["boundary_layer"]["fraction"] == pytest.approx(0.00506 * 1000 ** 0.8 * 3 / 100, rel=1e-12)
    big = losses.build_up(point(eps=19.0), {"boundary_layer": {"throat_diameter_m": 1.0 * INCH, "time_s": 1e4}})
    assert rows(big)["boundary_layer"]["fraction"] == pytest.approx(0.00365 * 1000 ** 0.8 * 1.16 / 100, rel=1e-9)


def test_PRP_08_kinetic_correlation_by_hand_and_without_frozen_isp():
    p = point(pc=400 * PSI)
    out = losses.build_up(p, {"kinetic": {"isp_frozen_s": 0.97 * p["Isp_vac_s"]}})
    # one third of a 3 % gap, times 200/400
    assert rows(out)["kinetic"]["fraction"] == pytest.approx(0.03 / 3 * 0.5, rel=1e-9)
    none = losses.build_up(p, {})
    k = rows(none)["kinetic"]
    assert k["fraction"] == 0.0 and "frozen Isp not given" in k["note"] and none["warnings"]


def test_PRP_08_two_phase_correlation_by_hand():
    p = point(pc=1000 * PSI, eps=10.0)
    out = losses.build_up(p, {"two_phase": {"condensed_mol_per_100g": 0.333, "lstar_m": 300 * INCH, "throat_diameter_m": 5 * INCH}})
    t = rows(out)["two_phase"]
    dp = 0.454 * 1000 ** (1 / 3) * 0.333 ** (1 / 3) * (1 - math.exp(-0.004 * 300)) * (1 + 0.045 * 5)
    assert t["inputs"]["particle_um"] == pytest.approx(dp, rel=1e-12) and t["inputs"]["particle_from"] == "correlation"
    want = 13.4 * 0.333 ** 0.5 * dp ** 0.8 / (1000 ** 0.15 * 10 ** 0.08 * 5 ** 0.8)       # Dt > 2 in, Dp < 4 um, xi >= 0.09
    assert t["fraction"] == pytest.approx(want / 100, rel=1e-12)
    small = losses.build_up(p, {"two_phase": {"condensed_mol_per_100g": 0.05, "particle_um": 2.0, "throat_diameter_m": 0.5 * INCH}})
    want = 30.0 * 0.05 ** 1.0 * 2.0 ** 1.0 / (1000 ** 0.15 * 10 ** 0.08 * 0.5 ** 1.0)     # Dt < 1 in, xi < 0.09
    assert rows(small)["two_phase"]["fraction"] == pytest.approx(want / 100, rel=1e-12)
    assert rows(small)["two_phase"]["inputs"]["particle_from"] == "user"
    none = losses.build_up(p, {})
    assert rows(none)["two_phase"]["fraction"] == 0.0 and "no condensed products" in rows(none)["two_phase"]["note"]


def test_PRP_08_erosion_is_the_thrust_coefficient_ratio():
    p = point(eps=10.0)
    out = losses.build_up(p, {"erosion": {"throat_diameter_m": 0.05, "throat_diameter_mean_m": 0.0525}})
    e = rows(out)["erosion"]
    eps_mean = 10.0 * (0.05 / 0.0525) ** 2
    assert e["inputs"]["eps_mean"] == pytest.approx(eps_mean)
    assert e["fraction"] == pytest.approx(1 - ideal.cf_vac(eps_mean, 1.2) / ideal.cf_vac(10.0, 1.2), rel=1e-12)
    assert rows(losses.build_up(p, {}))["erosion"]["fraction"] == 0.0
    with pytest.raises(losses.LossError) as err:
        losses.build_up(p, {"erosion": {"throat_diameter_m": 0.05, "throat_diameter_mean_m": 0.04}})
    assert err.value.field == "erosion.throat_diameter_mean_m"


def test_PRP_08_user_values_and_off():
    p = point()
    out = losses.build_up(p, {"divergence": {"mode": "user", "value": 0.01}, "two_phase": {"mode": "user", "value": 0.08},
                              "boundary_layer": {"mode": "off"}, "kinetic": {"mode": "off"}, "erosion": {"mode": "off"}})
    r = rows(out)
    assert r["divergence"]["kind"] == "user" and r["divergence"]["label"] == "user value" and r["divergence"]["fraction"] == 0.01
    assert r["boundary_layer"]["fraction"] == 0.0 and r["boundary_layer"]["method"].startswith("Not applied")
    assert out["total_fraction"] == pytest.approx(0.09)
    assert all(x["citation"] for x in out["rows"])
    with pytest.raises(losses.LossError):
        losses.build_up(p, {"divergence": {"mode": "user", "value": 0.9}})
    with pytest.raises(losses.LossError):
        losses.build_up(p, {"divergence": {"mode": "bell"}})
    with pytest.raises(losses.LossError) as e:
        losses.build_up({}, {})
    assert e.value.code == "NO_IDEAL_POINT"


def test_PRP_08_ambient_isp_keeps_the_pressure_term():
    p = point(pa=101325.0)
    out = losses.build_up(p, {})
    press = 101325.0 * p["eps"] * p["cstar_m_s"] / (p["pc_Pa"] * ideal.G0)
    assert out["ideal"]["Isp_amb_s"] == pytest.approx(out["ideal"]["Isp_vac_s"] - press)
    assert out["delivered"]["Isp_amb_s"] == pytest.approx(out["delivered"]["Isp_vac_s"] - press)
    assert out["delivered"]["Isp_sl_s"] == pytest.approx(out["delivered"]["Isp_amb_s"])


def test_condensed_moles_and_point_view():
    ch = {"mole_fractions": {"CO2": 0.2, "K2CO3(L)": 0.1, "H2O": 0.7}, "MW_kg_mol": 0.05}
    assert losses.condensed_mol_per_100g(ch) == pytest.approx(0.1 * 0.1 / 0.05)
    assert losses.condensed_mol_per_100g({"mole_fractions": {}}) is None
    from rocketstudio.propellants import tables
    t = tables.find("fuel=RP-1@298.15;oxidizer=O2(L)@90.17")
    vals = dict(tables.point(t, 2.6, 7e6, eps=20.0), source="Embedded table (LOX/RP-1): x", source_kind="table", source_detail="d")
    v = view.point_view(vals, {"pc_Pa": 7e6, "ambient_p_Pa": 101325.0}, [{"badge": "ESTIMATE"}], ["w"])
    assert [k["id"] for k in v["kpis"]] == ["cstar", "Tc", "Isp_vac", "Isp_sl", "gamma", "M"]
    sl = next(k["value"] for k in v["kpis"] if k["id"] == "Isp_sl")
    assert sl == pytest.approx(vals["Isp_vac_s"] - 101325.0 * 20.0 * vals["cstar_m_s"] / (7e6 * ideal.G0), rel=1e-12)
    assert v["source"] == {"kind": "table", "name": "Embedded table", "label": vals["source"], "detail": "d", "badge": "ESTIMATE"}
    assert v["stations"]["columns"] == ["Chamber", "Throat", "Exit"] and v["species"] == []
    assert view.point_view(None, None)["kpis"] == []
    il = view.ideal_for_losses(vals, {"pc_Pa": 7e6})
    assert losses.build_up(il, {})["ideal"]["Isp_vac_s"] == vals["Isp_vac_s"]
