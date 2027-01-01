"""SOL-16 (T32a): the igniter's charge by the gas law, the published rule beside it, what is refused, and the routes of the card."""

import json
import math
import re
from pathlib import Path

import pytest

import t24a_helpers as H
from rocketstudio.io import project_file
from rocketstudio.solid import checks, igniter as I

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def motor():
    inputs = checks.demo_motors()["BATES x3"]
    return checks.solve(inputs).values, dict(inputs)


def test_the_published_worked_example():
    # R. Nakka, Appendix E: 0.600 g of a charge with R = 192.3 J/(kg K) at 1725 K in a tube of 3.48 cm by 22.0 cm make 139 psi
    V = math.pi / 4 * 0.0348 ** 2 * 0.22
    assert V == pytest.approx(209e-6, rel=5e-3)
    assert I.pressure_pa(0.6e-3, 0.0, V, 192.3 * 1725) / 6894.757 == pytest.approx(139, rel=0.01)
    assert I.charge_kg(139 * 6894.757, 0.0, V, 192.3 * 1725) == pytest.approx(0.6e-3, rel=0.01)


def test_the_rule_in_the_units_it_is_printed_in():
    # Sutton and Biblarz: 0.12 V^0.7 with grams and cubic inches; Salama et al. print the same rule as 0.016944 V^0.7 with cubic centimetres, and 0.71 g for 207 cm3
    assert I.rule_kg(28 * I.IN3) * 1000 == pytest.approx(0.12 * 28 ** 0.7, rel=1e-12)
    assert I.rule_kg(207e-6) * 1000 == pytest.approx(0.016944 * 207 ** 0.7, rel=1e-4)
    assert I.rule_kg(207e-6) * 1000 == pytest.approx(0.71, abs=0.005)


def test_free_volume_of_a_bates_motor_is_ports_plus_head_space(motor):
    values, inputs = motor
    ports = 3 * math.pi / 4 * 0.022 ** 2 * 0.1
    assert I.motor(values, inputs)["free_volume_m3"] == pytest.approx(ports, rel=5e-3)
    head = dict(inputs, free_volume_m3=5e-5)
    assert I.motor(checks.solve(head).values, head)["free_volume_m3"] == pytest.approx(ports + 5e-5, rel=5e-3)


def test_charge_follows_volume_pressure_and_gas(motor):
    m = I.motor(*motor)
    r = I.size(m, I.check({}))
    assert r["target_Pa"] == m["start_pressure_Pa"] and not r["target_own"]
    assert r["charge_kg"] == pytest.approx((m["start_pressure_Pa"] - 101325) * m["free_volume_m3"] / (22.16 * 4.4482216152605 * 0.3048 / 0.45359237 * 3307), rel=1e-9)
    own = I.size(m, I.check({"material": "own", "force_J_kg": 5e5, "target_Pa": 2e6}))
    assert own["charge_kg"] == pytest.approx((2e6 - 101325) * m["free_volume_m3"] / 5e5) and own["target_own"]
    assert I.pressure_pa(own["charge_kg"], 101325, m["free_volume_m3"], 5e5) == pytest.approx(2e6)
    assert r["practice"]["low_kg"] < r["charge_kg"] < r["practice"]["high_kg"]


def test_warnings(motor):
    m = I.motor(*motor)
    said = lambda **kw: " ".join(I.size(dict(m, **kw.pop("motor", {})), I.check(kw))["warnings"])  # noqa: E731
    assert "head space" in said() and "head space" not in said(motor={"head_space_m3": 1e-5})
    assert "highest pressure of the burn" in said(target_Pa=2 * m["peak_pressure_Pa"])
    assert "makes more pressure" in said(charge_kg=0.01) and "less than half" in said(charge_kg=1e-4)
    with pytest.raises(I.IgniterError) as e:
        I.size(dict(m, free_volume_m3=0.0), I.check({}))
    assert e.value.code == "NO_VOLUME"


@pytest.mark.parametrize("body, code, field", [({"material": "thermite"}, "UNKNOWN_MATERIAL", "material"), ({"material": "own"}, "FORCE_MISSING", "force_J_kg"), ({"material": "own", "force_J_kg": 1.0}, "BAD_VALUE", "force_J_kg"),
                                               ({"target_Pa": "much"}, "BAD_VALUE", "target_Pa"), ({"target_Pa": math.nan}, "BAD_VALUE", "target_Pa"), ({"target_Pa": 5e4}, "BAD_VALUE", "target_Pa"),
                                               ({"charge_kg": True}, "BAD_VALUE", "charge_kg"), ({"charge_kg": -1}, "BAD_VALUE", "charge_kg"), ([1], "BAD_VALUE", "material")])
def test_bad_choices_are_named(body, code, field):
    with pytest.raises(I.IgniterError) as e:
        I.check(body, 101325.0)
    assert (e.value.code, e.value.field) == (code, field)


def test_performance_only():
    text = json.dumps([{k: v for k, v in m.items()} for m in I.MATERIALS.values()]) + I.LABEL
    assert not re.search(r"\d\s*%|parts of|charcoal|sulphur|sulfur|\bmix\b|\bgrind|\bbinder", text, re.I)         # no mixture, no making of it (PRP-07)
    assert all(m["source"] for m in I.MATERIALS.values())


def test_the_card_over_http(tmp_path):
    from rocketstudio.core import pipeline
    p = project_file.load(ROOT / "examples" / "knsb-dual-deploy.rocketstudio")
    box = H.box_with(tmp_path, p)
    try:
        st, got = box.req("GET", "/v1/solid/igniter")
        assert st == 200 and got["solved"] is False and got["result"] is None and got["label"] == I.LABEL
        pipeline.solve(p, "solid", store=None, use_cache=False)
        box.stop()
        box = H.box_with(tmp_path, p)
        text = box.sc.session.document()
        r = box.req("GET", "/v1/solid/igniter")[1]
        assert r["choice"] == {"material": "black_powder"} and r["result"]["charge_kg"] > 0 and box.sc.session.document() == text
        st, r = box.req("POST", "/v1/solid/igniter", {"material": "bkno3", "charge_kg": 0.002})
        assert st == 200 and r["result"]["have"]["pressure_Pa"] > 101325 and box.req("GET", "/v1/solid/igniter")[1]["choice"] == r["choice"]
        st, bad = box.req("POST", "/v1/solid/igniter", {"material": "own"})
        assert st == 422 and "datasheet" in json.dumps(bad) and box.req("GET", "/v1/solid/igniter")[1]["choice"] == r["choice"]
        assert box.req("GET", "/v1/project/status")[1]["modules"]["solid"]["status"] == "solved"          # a choice makes nothing stale
        assert box.req("POST", "/v1/solid/igniter", {})[0] == 200 and box.sc.session.document() == text        # the plain choice leaves no trace in the file
        assert box.req("PUT", "/v1/solid/igniter", {})[0] in (404, 405, 501) and box.req("GET", "/v1/solid/export")[0] == 405
    finally:
        box.stop()
