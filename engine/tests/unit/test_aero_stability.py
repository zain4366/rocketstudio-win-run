"""T12 unit tests: stability through the burn and at the wind angle (AER-05), roll and pitch dynamics
(AER-03, AER-08), sweep and CSV (AER-03), the /v1/aero routes (UX-AE1..AE3)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from rocketstudio.aero import barrowman as bm, dynamics as dy, geometry as geo, module as am, stability as st, sweep as sw

ROOT = Path(__file__).resolve().parents[3]
FIX = json.loads((ROOT / "tools/t12/sample_rocket.json").read_text(encoding="utf-8"))


def test_AER_05_through_burn_ends_equal_launch_and_burnout():
    d, mot = FIX["design"], FIX["motors"]
    m = geo.build(d)
    tb = st.through_burn(d, mot, None, 1.5, 0.3, None, None, 11, m)
    a = bm.analyze(m, 0.3, 0.0)
    l, b = st.mass_state(d, mot, None, 0.0), st.mass_state(d, mot, None, 1.0)
    assert tb["rows"][0]["margin_cal"] == pytest.approx(st.margin(a["cp_x_m"], l["cg_x_m"], m.ref_length), abs=1e-12)
    assert tb["rows"][-1]["margin_cal"] == pytest.approx(st.margin(a["cp_x_m"], b["cg_x_m"], m.ref_length), abs=1e-12)
    assert tb["min_margin_cal"] <= tb["rows"][-1]["margin_cal"]


def test_AER_05_burnt_fraction_by_impulse():
    assert st.burnt_fraction(1.0, 2.0, [0, 2], [10, 10]) == pytest.approx(0.5)
    assert st.burnt_fraction(1.0, 2.0, [0, 1, 2], [0, 20, 0]) == pytest.approx(0.5)
    assert st.burnt_fraction(5.0, 2.0) == 1.0


def test_AER_05_wind_angle():
    m = geo.build(FIX["design"])
    w = st.at_wind(m, 0.4, 20.0, 5.0, 0.06)
    assert w["alpha_rad"] == pytest.approx(math.atan(5 / 20))
    assert w["cna"] > w["cna_alpha0"]


def test_AER_03_roll_closed_forms():
    m = geo.build(FIX["design"])
    f = m.fins[0]
    cr, ct, s, rt = 0.08, 0.04, 0.06, f.body_radius
    closed = (cr + ct) / 2 * rt ** 2 * s + (cr + 2 * ct) / 3 * rt * s ** 2 + (cr + 3 * ct) / 12 * s ** 3
    assert f.roll_sum == pytest.approx(closed, rel=1e-5)
    w = dy.solve_equilibrium_roll(f, 0.3, m.ref_area, m.ref_length, 100.0)
    assert w / (2 * math.pi) == pytest.approx(dy.equilibrium_roll(f, 0.3, m.ref_area, 100.0), rel=1e-6)
    assert dy.roll_damping(f, 2.0, m.ref_area, m.ref_length, 5.0, 600.0) > 0


def test_AER_08_dynamic_stability_and_resonance():
    c1, c2, inertia = 30.0, 0.4, 0.05
    assert dy.natural_frequency(c1, inertia) == pytest.approx(math.sqrt(600))
    assert dy.damping_ratio(c1, c2, inertia) == pytest.approx(0.4 / (2 * math.sqrt(1.5)))
    assert dy.natural_frequency(-1.0, inertia) == 0.0
    w = dy.resonance_warnings([0, 1, 2], [0, 10, 30], [20, 20, 20])
    assert len(w) == 1 and w[0]["time_s"] == pytest.approx(1.5)
    assert dy.resonance_warnings([0, 1, 2], [0, 5, 10], [20, 20, 20]) == []


def test_AER_03_sweep_csv_roundtrip():
    m = geo.build(FIX["design"])
    rows = sw.sweep(m, "alpha", [0, 2, 4])
    back = sw.from_csv(sw.to_csv(rows))
    assert [r["cn"] for r in back] == [r["cn"] for r in rows]
    with pytest.raises(ValueError):
        sw.sweep(m, "beta", [0])


def test_UX_AE1_analyze_carries_badges_and_margins():
    r = am.analyze(FIX["design"], "cfg-1", FIX["motors"], 0.5, 2.0, 5.0, 3.0)
    assert r["badge"] == "VERIFIED"
    assert r["margin_cal"]["burnout"] > r["margin_cal"]["launch"]
    assert all("badge" in row for row in r["table"]["rows"])
    assert r["drag"]["power_on"]["cd"][0] < r["drag"]["power_off"]["cd"][0]
    assert "through_burn" in r and "wind" in r
    assert r["dynamic"]["omega_n_rad_s"] > 0


class _Session:
    def __init__(self, design=None):
        self.mods = {"design": {"inputs": design, "status": "unsolved"}, "aero": {"inputs": None, "status": "absent"}}

    def module(self, mid):
        return dict(self.mods[mid])

    def inputs_of(self, mid):                    # the session has it since T23; the page's state asks for the drag table with it (T29)
        return self.mods[mid]["inputs"]

    def set_inputs(self, module, set_=None, inputs=None):
        self.mods[module]["inputs"] = inputs


class _SC:
    def __init__(self, design=None):
        self.session = _Session(design)


def test_UX_AE_routes():
    from rocketstudio.api import t12
    from rocketstudio.api.ui_routes import RouteError
    assert t12.state(_SC())["has_design"] is False
    with pytest.raises(RouteError):
        t12.analyze(_SC(), {})
    sc = _SC(FIX["design"])
    s = t12.state(sc)
    assert s["has_design"] and s["flight_source"] == {"cd": "builtin", "cna": "builtin"}
    r = t12.analyze(sc, {"mach": 0.9, "motors": FIX["motors"]})
    assert r["badge"] == "ESTIMATE"
    with pytest.raises(RouteError):
        t12.analyze(sc, {"mach": 9.0})
    sw_ = t12.sweep(sc, {"variable": "mach", "start": 0.1, "stop": 1.0, "points": 10})
    assert len(sw_["rows"]) == 10 and sw_["csv"].startswith("mach_1,")
    with pytest.raises(RouteError):
        t12.sweep(sc, {"variable": "mach", "start": 1.0, "stop": 0.5})
    with pytest.raises(RouteError):
        t12.source(sc, {"cd": "cfd"})
    t12.source(sc, {"cd": "builtin", "cna": "builtin"})
    assert sc.session.mods["aero"]["inputs"]["flight_source"]["cd"] == "builtin"
