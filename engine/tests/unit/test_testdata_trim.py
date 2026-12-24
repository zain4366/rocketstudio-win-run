"""TST-09: the stated trim rule, the reduction (peak and impulse kept), the CG curve and the .eng/.rse it writes (ADR-020)."""

import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import verify_T20 as V  # noqa: E402
from rocketstudio.io import eng  # noqa: E402
from rocketstudio.solid import export as sol  # noqa: E402
from rocketstudio.testdata import export as tx  # noqa: E402
from rocketstudio.testdata import trim as T  # noqa: E402
from rocketstudio.testdata.errors import TestDataError  # noqa: E402


def measured(seed: int = 1, fs: float = 1000.0, noise: float = 5.0, tail: float = 20.0) -> tuple[np.ndarray, np.ndarray]:
    """A dense record: noise before ignition, a regressive burn, a long low tail-off."""
    rng = np.random.default_rng(seed)
    t = np.arange(0.0, 4.0, 1.0 / fs)
    f = np.where((t > 0.3) & (t < 3.2), 800.0 * (0.7 + 0.3 * np.exp(-3.0 * (t - 0.3))), 0.0) + rng.normal(0.0, noise, t.size)
    f[(t > 3.2) & (t < 3.6)] += tail
    return t, f


HW = {"outer_diameter_m": 0.054, "length_m": 0.6, "propellant_mass_kg": 0.4, "dry_mass_kg": 0.9}


def test_trim_rule_on_a_simple_curve():
    r = T.trim([0.1, 0.2, 0.3, 0.4, 0.5, 0.6], [0.0, 10.0, 100.0, 100.0, 10.0, 0.0])
    assert r["start_s"] == pytest.approx(0.15) and r["end_s"] == pytest.approx(0.55)
    assert r["t_s"][0] == 0.0 and r["thrust_N"][0] == pytest.approx(5.0)
    assert r["t_s"][-2] == pytest.approx(0.4) and r["thrust_N"][-2] == pytest.approx(5.0)
    assert r["t_s"][-1] == pytest.approx(0.5) and r["thrust_N"][-1] == 0.0          # zero one median sample after the end
    assert r["cut_before"] == 1 and r["cut_after"] == 1


def test_trim_cuts_ignition_and_tail_noise_and_agrees_with_verify():
    t, f = measured()
    r = T.trim(t, f)
    a, b, pk = V.trim_rule(list(zip(t.tolist(), f.tolist())))
    assert abs(r["start_s"] - a) <= V.TRIM_RULE_TOL_S and abs(r["end_s"] - b) <= V.TRIM_RULE_TOL_S and r["peak_N"] == pk
    assert 0.29 < r["start_s"] < 0.31 and 3.19 < r["end_s"] < 3.21        # the 20 N tail (2.5 % of the peak) is cut
    assert min(r["thrust_N"]) >= 0.0


def test_rasp_origin_and_negative_thrust():
    r = T.trim([0.05, 0.1, 0.2], [50.0, 100.0, -3.0], rasp_origin=True)
    assert r["start_s"] == pytest.approx(0.005)
    a, _, _ = V.trim_rule([(0.05, 50.0), (0.1, 100.0), (0.2, -3.0)])
    assert r["start_s"] == pytest.approx(a, abs=1e-12)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_reduction_keeps_peak_and_impulse(seed):
    t, f = measured(seed)
    r = T.trim_reduce(t, f)
    rd = r["reduced"]
    assert rd["count"] <= 32 and rd["points"][-1][1] == 0.0 and rd["points"][0][0] > 0.0
    assert r["impulse_rel"] <= 1e-12 and r["peak_rel"] == 0.0
    assert r["impulse_rel"] <= V.TRIM_IMPULSE_TOL and r["peak_rel"] <= V.TRIM_PEAK_TOL
    assert abs(rd["scale"] - 1.0) < 0.05


def test_budget_respected_and_short_curve_kept_whole():
    t, f = measured()
    for n in (4, 10, 32, 100):
        assert T.trim_reduce(t, f, max_points=n)["reduced"]["count"] <= n
    r = T.trim_reduce([0.1, 0.2, 0.3, 0.4], [0.0, 100.0, 80.0, 0.0], max_points=32)
    assert r["reduced"]["count"] == r["trimmed"]["points"] and r["impulse_rel"] <= 1e-12


@pytest.mark.parametrize("kw, code", [({"fraction": 0.0}, "BAD_TRIM"), ({"fraction": 0.9}, "BAD_TRIM"), ({"max_points": 3}, "BAD_TRIM"),
                                      ({"max_points": True}, "BAD_TRIM"), ({"max_points": 32.0}, "BAD_TRIM")])
def test_bad_settings_refused(kw, code):
    t, f = measured()
    with pytest.raises(TestDataError) as e:
        T.trim_reduce(t, f, **kw)
    assert e.value.code == code


@pytest.mark.parametrize("t, f, code", [([0.0, 1.0], [0.0, 0.0], "NO_THRUST"), ([0.0], [1.0], "BAD_CURVE"),
                                        ([0.0, float("nan")], [1.0, 2.0], "BAD_CURVE"), ([0.0, 1.0], ["a", 2.0], "BAD_CURVE")])
def test_bad_curves_refused(t, f, code):
    with pytest.raises(TestDataError) as e:
        T.trim(t, f)
    assert e.value.code == code


def test_cg_curve_defaults_and_entered_values():
    pts = T.trim_reduce(*measured())["reduced"]["points"]
    d = T.mass_cg(pts, HW)
    assert d["cg0_m"] == pytest.approx(0.3) and all(x == pytest.approx(0.3) for x in d["cg_m"]) and "not entered" in d["cg_from"]
    assert d["mass0_kg"] == pytest.approx(0.4) and d["mass_kg"][-1] == pytest.approx(0.0, abs=1e-12)
    assert all(a >= b for a, b in zip(d["mass_kg"], d["mass_kg"][1:]))
    d = T.mass_cg(pts, dict(HW, dry_cg_m=0.4, propellant_cg_start_m=0.2, propellant_cg_end_m=0.1))
    assert d["cg_from"] == "entered"
    assert d["cg0_m"] == pytest.approx((0.9 * 0.4 + 0.4 * 0.2) / 1.3) and d["cg_m"][-1] == pytest.approx(0.4)
    with pytest.raises(TestDataError):
        T.mass_cg(pts, dict(HW, dry_cg_m=0.7))


def test_eng_and_rse_hold_the_reduced_points_and_the_cg_curve():
    t, f = measured()
    v = tx.curve_values(t, f, dict(HW, propellant_cg_start_m=0.25, propellant_cg_end_m=0.35), "static fire test")
    s = v["curve_points"]["summary"]
    back = eng.read(sol.to_eng(v))[0]
    assert len(back["points"]) == s["points_reduced"] <= 32 and back["points"][-1][1] == 0.0
    assert abs(back["total_impulse_Ns"] - s["impulse_trimmed_Ns"]) / s["impulse_trimmed_Ns"] <= V.TRIM_IMPULSE_TOL
    assert "TST-09" in sol.to_eng(v) and "measured thrust curve" in sol.to_eng(v)
    root = ET.fromstring(sol.to_rse(v))
    e = root.find(".//engine")
    rows = list(root.iter("eng-data"))
    assert e.get("auto-calc-cg") == "0" and len(rows) == s["points_reduced"] + 1
    cgs = [float(x.get("cg")) for x in rows]
    assert len(set(cgs)) > 2 and all(0 < c < 600 for c in cgs)               # the CG moves (mm from the forward end)
    ms = [float(x.get("m")) for x in rows]
    assert all(a >= b for a, b in zip(ms, ms[1:]))
    assert v["nominal"]["burn_time_s"] == pytest.approx(s["end_s"] - s["start_s"])


def test_trim_can_be_switched_off():
    t, f = measured(noise=0.0)
    w = (t > 0.31) & (t < 3.19)                    # the burn window, as TST-05 cut it before TST-09
    v = tx.curve_values(t[w] - 0.31, f[w], dict(HW, trim=False), "static fire test")
    assert "curve_points" not in v
    assert 'auto-calc-cg="1"' in sol.to_rse(v) and len(eng.read(sol.to_eng(v))[0]["points"]) <= 32
