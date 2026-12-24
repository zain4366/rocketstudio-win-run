"""T24: design aids (DES-11): every number quoted is the live numbers' for the design proposed; what cannot be reached is refused with the closest."""

from __future__ import annotations

import pytest

from t24_helpers import designs, scaled_motors
from rocketstudio.design import aids, edit, live, massprops, model


@pytest.mark.parametrize("name,target,way", [("elliptical-fins", 1.5, "span"), ("elliptical-fins", 2.0, "size"), ("overrides", 2.0, "span"), ("freeform-fins", 1.3, "span")])
def test_fins_for_a_margin(name, target, way):
    d, ml = designs.case(name)
    a = aids.fins(d, ml, target, None, way)
    e = edit.apply_all(d, a["commands"])[0]
    assert live.compute(e, ml)["margin_cal"] == pytest.approx(target, abs=0.01)
    assert a["after"]["margin_cal"] == pytest.approx(target, abs=1e-3)


def test_a_margin_out_of_reach_is_refused_with_the_closest():
    d, ml = designs.case("elliptical-fins")
    with pytest.raises(aids.AidError) as e:
        aids.fins(d, ml, 15.0)
    assert e.value.code == "OUT_OF_REACH" and "closest" in e.value.why and e.value.fix
    fin = aids.fin_sets(d)[0]
    locked = edit.apply(d, {"op": "lock", "ids": [f["id"] for f in aids.fin_sets(d)], "value": True})[0]
    with pytest.raises(aids.AidError) as e:
        aids.fins(locked, ml, 1.5, fin["id"])
    assert e.value.code == "LOCKED"


@pytest.mark.parametrize("i,options", [(5, {}), (2, {"rail_length_m": 1.8}), (11, {"payload_kg": 0.5, "margin_cal": 2.0}), (17, {"rail_length_m": 2.4, "recovery": "dual"}), (5, {"diameter_m": 0.102, "fin_count": 4})])
def test_a_vehicle_around_a_motor_fits_is_stable_and_leaves_the_rail(i, options):
    rec = scaled_motors()[i]
    x = aids.layout(rec, options)
    o = aids.options(options)
    d = x["design"]
    r = live.compute(model.clone(d), aids.motor_values(rec, x["mount_id"]), launch={"rail_length_m": o["rail_length_m"], "inclination_deg": 90.0, "heading_deg": 0.0, "elevation_m": 0.0})
    mount = model.find(d, x["mount_id"])
    assert massprops.inner_radius(mount) * 2 >= rec["diameter_m"] and mount["length_m"] >= rec["length_m"] - 1e-9
    assert r["margin_cal"] >= o["margin_cal"] - 1e-3 and r["apogee"]["rail_exit_speed_m_s"] >= 15.0
    assert x["summary"]["apogee_m"] == pytest.approx(r["apogee"]["apogee_m"], rel=1e-9)
    if "payload_kg" in options:
        assert any(c["type"] == "mass_component" and c["kind"] == "payload" and c["mass_kg"] == options["payload_kg"] for c, _ in model.walk(d["rocket"]))


def test_a_payload_too_heavy_and_a_body_too_slim_are_refused():
    rec = scaled_motors()[5]
    with pytest.raises(aids.AidError) as e:
        aids.layout(rec, {"payload_kg": 9.0})
    assert e.value.code == "SLOW_OFF_THE_RAIL" and "m/s" in e.value.message
    with pytest.raises(aids.AidError) as e:
        aids.layout(rec, {"diameter_m": 0.03})
    assert e.value.code == "MOTOR_TOO_WIDE"
    with pytest.raises(aids.AidError) as e:
        aids.layout(rec, {"payload_kg": float("nan")})
    assert e.value.code == "BAD_OPTION"


@pytest.mark.parametrize("target", [250.0, 600.0, 2500.0])
def test_motor_and_vehicle_for_an_apogee(target):
    seen = []
    recs = {r["key"]: r for r in scaled_motors()}
    a = aids.vehicle(list(recs.values()), target, {}, answers=2, progress=lambda f, m: seen.append((f, m)))
    assert a["answers"] and seen and all(0 <= f < 1 for f, _ in seen)
    imp = [x["summary"]["motor"]["impulse_Ns"] for x in a["answers"]]
    assert imp == sorted(imp)
    for x in a["answers"]:
        o = aids.options()
        r = live.compute(model.clone(x["design"]), aids.motor_values(recs[x["motor_key"]], x["mount_id"]), launch={"rail_length_m": o["rail_length_m"], "inclination_deg": 90.0, "heading_deg": 0.0, "elevation_m": 0.0})
        assert r["apogee"]["apogee_m"] == pytest.approx(target, rel=0.01)
        assert all(x["summary"]["checks"].values())


def test_an_apogee_no_motor_reaches_is_refused_with_the_closest():
    with pytest.raises(aids.AidError) as e:
        aids.vehicle(scaled_motors()[:3], 9000.0)
    assert e.value.code == "OUT_OF_REACH" and e.value.why
    with pytest.raises(aids.AidError) as e:
        aids.vehicle([], 500.0)
    assert e.value.code == "NO_MOTORS"
