"""HYB-09 flags raised just past and cleared just inside their conditions; HYB-01 sizing round trip (T19)."""

import pytest

from t19_helpers import grids, motor, require_coolprop  # noqa: F401

require_coolprop()

from rocketstudio.hybrid import golden, hazards, sizing  # noqa: E402


def recs(**kw):
    base = {"t_s": 0.0, "T_tank_K": 290.0, "p_tank_Pa": 5e6, "regime": "liquid", "injector_dp_Pa": 1.5e6, "pc_Pa": 3e6,
            "flameout": False, "backflow": False, "mdot_ox_kg_s": 1.0}
    a = dict(base, **kw)
    b = dict(a, t_s=1.0)
    return [a, b]


def ids(rs, **kw):
    return [f["id"] for f in hazards.evaluate(rs, "n2o_blowdown", kw.get("lim"), kw.get("m"), kw.get("V"), "N2O") if f["raised"]]


def test_HYB_09_near_critical():
    assert "HYB09-NEAR-CRITICAL" in ids(recs(T_tank_K=305.01))
    assert "HYB09-NEAR-CRITICAL" not in ids(recs(T_tank_K=304.99))


def test_HYB_09_meop():
    assert "HYB09-TANK-MEOP" in ids(recs(p_tank_Pa=6.01e6), lim={"meop_Pa": 6e6})
    assert "HYB09-TANK-MEOP" not in ids(recs(p_tank_Pa=5.99e6), lim={"meop_Pa": 6e6})


def test_HYB_09_low_injector_dp():
    assert "HYB09-LOW-INJECTOR-DP" in ids(recs(injector_dp_Pa=0.199 * 3e6))
    assert "HYB09-LOW-INJECTOR-DP" not in ids(recs(injector_dp_Pa=0.201 * 3e6))


def test_HYB_09_vapour_phase_and_backflow():
    assert "HYB09-VAPOUR-PHASE" in ids(recs(regime="vapour"))
    assert "HYB09-VAPOUR-PHASE" not in ids(recs(regime="liquid"))
    assert "HYB09-BACKFLOW" in ids(recs(backflow=True))
    assert "HYB09-BACKFLOW" not in ids(recs(backflow=False))


def test_HYB_09_fill_ullage():
    from rocketstudio.hybrid import n2o
    s = n2o.sat(303.15)
    V = 0.01
    m_hi = 0.951 * V * s.rho_l + 0.049 * V * s.rho_v
    m_lo = 0.949 * V * s.rho_l + 0.051 * V * s.rho_v
    assert "HYB09-FILL-ULLAGE" in ids(recs(), m=m_hi, V=V)
    assert "HYB09-FILL-ULLAGE" not in ids(recs(), m=m_lo, V=V)


def test_every_flag_labelled():
    for f in hazards.evaluate(recs(), "n2o_blowdown", None, 1.0, 0.01):
        assert f["label"] == "guidance — not a safety analysis" and f["condition"]


@pytest.mark.parametrize("feed", ["constant", "n2o_pressurant"])
def test_HYB_01_sizing_round_trip(grids, feed):
    d = motor(feed)
    d.update(mode="sizing", sizing=dict(golden.SIZING_TARGETS[feed]))
    v, w, _ = sizing.run(d, {})
    s = v["sizing"]
    for k, r in s["rel"].items():
        if r is not None:
            assert r <= 0.02, (k, r)
    if s["targets"].get("grain_od_m"):
        assert s["achieved"]["grain_od_m"] == s["targets"]["grain_od_m"]
    p = s["proposal"]
    assert p["grain"] and p["throat_diameter_m"] > 0 and p["eps"] > 1
    if feed != "constant":
        assert p["tank"] and p["injector"]
