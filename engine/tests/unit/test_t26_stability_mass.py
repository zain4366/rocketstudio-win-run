"""T26, LIQ-12, LIQ-16: modes, chugging, hybrid motors, dry mass."""

from __future__ import annotations

import copy
import json
import math

import pytest
from t26_helpers import preset, small, solve, solved

from rocketstudio.liquid import drymass, stability
from rocketstudio.liquid.library import LiquidError


def test_LIQ_12_modes_of_a_plain_cavity():
    m = stability.modes(1200.0, 0.1, 0.3)
    assert m["1L"] == pytest.approx(2000.0) and m["1T"] == pytest.approx(1.8411837813 * 1200.0 / (math.pi * 0.1)) and m["1R"] == pytest.approx(3.8317059702 * 1200.0 / (math.pi * 0.1))
    with pytest.raises(LiquidError):
        stability.modes(1200.0, 0.0, 0.3)


@pytest.mark.parametrize("k", [1.05, 1.5, 3.0, 8.0])
def test_LIQ_12_the_chugging_limit_in_closed_form(k):
    w = math.sqrt(k * k - 1.0)
    assert stability.dead_time_limit(k, 1.0) == pytest.approx((math.pi - math.atan(w)) / w, rel=1e-9)


def test_LIQ_12_no_dead_time_no_verdict():
    s = [{"stream": "oxidizer", "share": 0.6, "dp_Pa": 2e5}, {"stream": "fuel", "share": 0.4, "dp_Pa": 2e5}]
    a = stability.screen(1200.0, 0.1, 0.3, 2e6, 1e-3, s)
    assert a["chugging"]["gain"] == pytest.approx(5.0) and a["chugging"]["stable"] is None and a["chugging"]["limit_s"] > 0
    limit = a["chugging"]["limit_s"]
    assert stability.screen(1200.0, 0.1, 0.3, 2e6, 1e-3, s, 0.9 * limit)["chugging"]["stable"] is True
    b = stability.screen(1200.0, 0.1, 0.3, 2e6, 1e-3, s, 1.1 * limit)
    assert b["chugging"]["stable"] is False and b["chugging"]["growth_per_s"] > 0 and any("Chugging expected" in w for w in b["warnings"])


def test_LIQ_12_a_line_in_tune_with_the_chamber():
    f = solved("small")["stability"]["modes_Hz"]["1L"]
    v = solve(small(feed={"kind": "pressure_fed", "oxidizer": {"line_length_m": 900.0 / (4.0 * f), "line_diameter_m": 0.02}}, stability={"oxidizer_sound_speed_m_s": 900.0}))
    assert any(n["mode"] == "1L" for r in v["stability"]["feed"] for n in r["near"]) and any("resonates" in w for w in v["warnings"])


@pytest.mark.parametrize("feed", ["n2o_blowdown", "gox_regulated"])
def test_LIQ_12_a_hybrid_motor_is_read_not_changed(feed):
    from rocketstudio.hybrid import golden
    from rocketstudio.hybrid import module as hybrid
    d = golden.demo_motor(feed)
    v, _, _ = hybrid.run_simulate(d, {}, None)
    before, inputs = json.dumps(v, sort_keys=True, default=str), copy.deepcopy(d)
    r = stability.screen_hybrid(v, d, 0.002)
    assert json.dumps(v, sort_keys=True, default=str) == before and d == inputs
    assert [x["at"] for x in r["instants"]][:2] == ["start", "peak pressure"] and r["length_m"] == d["grain"]["length_m"]
    for x in r["instants"]:
        assert x["modes_Hz"]["1L"] == pytest.approx(x["sound_speed_m_s"] / (2.0 * x["length_m"]))
        if feed == "gox_regulated":
            assert x["chugging"] is None or x["chugging"]["gain"] == 0.0 or x["chugging"]["limit_s"] is None or x["chugging"]["limit_s"] > 0
    assert "port" in r["note"] and r["label"] == "screening"


def test_LIQ_12_a_hybrid_that_never_burned():
    v = {"nominal": {"curves": {"mdot_fuel_kg_s": [0.0], "pc_Pa": [0.0]}, "throat_area_m2": 1e-4}, "thermo": {"pair": "N2O/HTPB"}, "feed": {"kind": "n2o_blowdown"}}
    with pytest.raises(LiquidError) as e:
        stability.screen_hybrid(v, {"grain": {"length_m": 0.3}})
    assert e.value.code == "NOT_BURNING"


def test_LIQ_16_the_parts_make_the_whole():
    for name in ("small", "gas_generator", "expander", "storable"):
        m = solved(name)["dry_mass"]
        assert m["total_kg"] == pytest.approx(sum(p["mass_kg"] for p in m["parts"]), rel=1e-12) and m["label"] == "rough estimate" and all(p["mass_kg"] > 0 for p in m["parts"])
    ids = {n: {p["id"] for p in solved(n)["dry_mass"]["parts"]} for n in ("small", "gas_generator", "storable")}
    assert "turbopump" in ids["gas_generator"] and "turbopump" not in ids["small"] and "ablative" in ids["storable"] and "jacket" in ids["gas_generator"]


def test_LIQ_16_a_plain_tube_by_hand():
    c = {"x_m": [-0.2, 0.0], "r_m": [0.05, 0.05]}
    m = drymass.estimate(c, lambda x: 4e6, 4e6, 0.1, {"strength_Pa": 200e6, "density_kg_m3": 8000.0}, accessories=0.5)
    shell = 2.0 * math.pi * 0.05 * 0.2 * (4e6 * 0.05 * 2.0 / 200e6) * 8000.0
    plate = max(0.05 * math.sqrt(3.0 * 4e6 * 2.0 / (4.0 * 200e6)), 3e-3)
    injector = 2.0 * math.pi * 0.05 ** 2 * plate * 8000.0 * drymass.INJECTOR_RIM
    assert m["total_kg"] == pytest.approx(2.0 * (shell + injector), rel=1e-12)


def test_LIQ_16_entered_pump_speeds_and_shares_count():
    a = solved("gas_generator")["dry_mass"]
    b = solve(preset("gas_generator", mass={"accessories_share": 0.2, "fuel_pump_speed_rad_s": 1000.0}))["dry_mass"]
    assert b["total_kg"] < a["total_kg"] and b["accessories_share"] == 0.2


def test_LIQ_16_the_budget_takes_the_engine_only_when_asked():
    from pathlib import Path

    from rocketstudio.design import build
    from rocketstudio.io import project_file
    design = project_file.load(Path(__file__).resolve().parents[3] / "examples" / "l2-generic-j.rocketstudio").modules["design"].inputs
    v = solved("small")
    plain, off, on = build.mass_budget(design, None, {}), build.mass_budget(design, None, {}, v), build.mass_budget(design, None, {"liquid_engine": True}, v)
    assert off == plain and on["mass_kg"] - plain["mass_kg"] == pytest.approx(v["dry_mass"]["total_kg"]) and on["engine"]["label"] == "rough estimate"
    assert build.mass_budget(design, None, {"liquid_engine": True}, None)["mass_kg"] == plain["mass_kg"]
