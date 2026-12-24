"""N2O properties (RQ14, V-HYB-03): CoolProp through the engine's saturation table, tank states, refusals (T19)."""

import json
import math
from pathlib import Path

import pytest

from t19_helpers import require_coolprop

require_coolprop()

from rocketstudio.hybrid import n2o  # noqa: E402

CASE = json.loads((Path(__file__).resolve().parents[3] / "validation/cases/V-HYB-03/case.yaml").read_text(encoding="utf-8"))


def test_HYB_02_coolprop_matches_nist_webbook_within_0_1_percent():
    from rocketstudio.hybrid import golden
    for q in golden.n2o_points(CASE):
        for k in ("p_rel", "rho_l_rel", "rho_v_rel", "dh_lv_rel", "ds_lv_rel"):
            assert q[k] <= 1e-3, (q["T_K"], k, q[k])


def test_saturation_table_matches_coolprop_direct():
    c = n2o.table_check(80)
    assert c["max_rel"] <= 1e-4, c


def test_T_sat_inverts_p_sat():
    t = n2o.table()
    for T in (184.0, 220.0, 260.5, 290.25, 308.0):
        assert t.T_sat(t.p_sat(T)) == pytest.approx(T, abs=1e-8)


def test_tank_state_round_trip_two_phase_and_wall():
    for T0, x0, C in ((270.0, 0.05, 0.0), (290.0, 0.2, 5800.0), (300.0, 0.6, 0.0)):
        s = n2o.sat(T0)
        m, V = 10.0, 10.0 * (1 / s.rho_l + x0 * (1 / s.rho_v - 1 / s.rho_l))
        U = m * (s.u_l + x0 * (s.u_v - s.u_l)) + C * T0
        st = n2o.tank_state(m, U, V, C)
        assert st.phase == "two_phase"
        assert st.T == pytest.approx(T0, abs=1e-6) and st.x == pytest.approx(x0, abs=1e-8)
        assert st.p == pytest.approx(s.p, rel=1e-9)


def test_near_critical_and_liquid_full_are_refused():
    with pytest.raises(n2o.N2OError) as e:
        n2o.sat(309.0)
    assert e.value.code == "N2O_NEAR_CRITICAL"
    s = n2o.sat(280.0)
    with pytest.raises(n2o.N2OError) as e:
        n2o.tank_state(10.0, 10.0 * s.u_l, 10.0 / s.rho_l * 0.99)      # less volume than the liquid needs
    assert e.value.code in ("TANK_LIQUID_FULL", "N2O_NEAR_CRITICAL")


def test_vapour_state_single_phase():
    s = n2o.sat(270.0)
    rho = 0.6 * s.rho_v
    st = n2o.tank_state(1.0, s.u_v * 1.0 + 2000.0, 1.0 / rho)
    assert st.x == 1.0 and st.phase == "vapour" and st.p < s.p
