"""TST-02..07: burn detection, tare and filter on planted cases, reduction, cold-flow Cd, calibration with uncertainties, the
published static fire's reduction runs, and the measured curve as motor files (T20). Smaller counts than run_T20's engine stage;
the same functions."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import run_T20 as R  # noqa: E402
import verify_T20 as V  # noqa: E402
from rocketstudio.testdata import calibrate, coldflow, importer, models, module, process, reduce, synth  # noqa: E402
from rocketstudio.testdata.errors import TestDataError  # noqa: E402


def test_burn_tare_filter_planted_cases_meet_b1():
    out = R.p_burn()
    ok, msg = V.b1(dict(source="laptop", burn=out))
    assert ok, msg


def test_reduction_planted_meets_r2():
    ok, msg = V.r2(dict(source="laptop", reduction_planted=R.p_reduction_planted()))
    assert ok, msg


@pytest.mark.parametrize("model", list(V.CAL_MODELS))
def test_noise_free_calibration_recovers_the_parameters(model):
    cal, tr = R._fit(model, 0, 0.0)
    assert cal["converged"]
    for r in cal["parameters"]:
        assert abs(r["value"] / tr["params"][r["id"]] - 1.0) <= V.CAL_NOISEFREE_TOL, r
        for k in V.CAL_RECORD_FIELDS:
            assert r.get(k) is not None


def test_calibration_coverage_small():
    out = R.p_calibration(12)
    for name, m in out["models"].items():
        for p, c in m["coverage"].items():
            assert c >= 0.75, (name, p, c)           # 12 sets: a loose sanity bound; verify_T20 C1 uses 100 sets and 90 %
        assert all(v <= V.CI_HALF_MAX_REL for v in m["median_half_width_rel"].values())


def test_coldflow_cd():
    pts, tr = synth.coldflow_points(noise=0.0)
    f = coldflow.fit_cd(pts, tr["area_m2"], tr["rho"])
    assert f["parameters"][0]["value"] == pytest.approx(tr["cd"], rel=1e-12)
    with pytest.raises(TestDataError):
        coldflow.fit_cd(pts[:2], tr["area_m2"], tr["rho"])
    out = R.p_coldflow(30)
    assert out["coverage"]["cd"] >= 0.8


def test_thrust_only_cannot_separate_the_efficiencies():
    rec, tr = synth.solid_record(noise=0.005, seed=1)
    rec.channels.pop("pc")
    p = process.prepare(rec, R.QUIET)
    with pytest.raises(TestDataError) as e:
        calibrate.calibrate(p, "solid_bates", tr["fixed"])
    assert e.value.code == "UNIDENTIFIABLE"
    cal = calibrate.calibrate(p, "solid_bates", tr["fixed"], free=["a", "n", "eta_cstar"], init={"eta_cf": tr["params"]["eta_cf"]})
    assert {r["id"] for r in cal["parameters"]} == {"a", "n", "eta_cstar"}


def test_model_inputs_checked():
    with pytest.raises(TestDataError):
        models.check_fixed("solid_bates", dict(synth.SOLID_FIXED, core_diameter_m=0.2))
    with pytest.raises(TestDataError):
        models.check_fixed("nope", {})


def test_published_case_reduces():
    case = json.loads((ROOT / "validation/cases/V-TST-01/case.yaml").read_text(encoding="utf-8"))
    out = R.reduce_case(case)
    assert out["primary"] and out["class_letter"] == "J" and out["total_impulse_Ns"] > 0
    assert case["reference_status"] == "doubtful"        # FR-T20-01: R1 waits for the owner's decision


def test_measured_curve_export_meets_e1():
    ok, msg = V.e1(dict(source="laptop", testdata_export=R.p_testdata_export()))
    assert ok, msg


def test_manual_handles_and_time_zero():
    rec, tr = R.planted("x", channels="thrust", noise=0.002, seed=3)
    p = process.prepare(rec["record"], {"burn": {"start_s": 0.6, "end_s": 3.2}, "time_zero_s": "burn_start"})
    assert p.start_s == 0.0 and p.end_s == pytest.approx(2.6)
    with pytest.raises(TestDataError):
        process.prepare(rec["record"], {"burn": {"start_s": 3.0, "end_s": 1.0}})


def _pc_record(ambient, t0=-1.0, peak=2.0e6, n=4001):
    """A 2 MPa chamber-pressure record: quiet at `ambient`, a square burn from 0 to 2 s, quiet again."""
    t = np.linspace(t0, 3.0, n)
    pc = np.where((t >= 0.0) & (t <= 2.0), peak, ambient)
    return importer.from_channels({"time": t.tolist(), "pc": pc.tolist()})


@pytest.mark.parametrize("ambient", [0.0, 101325.0])
def test_burn_found_on_absolute_chamber_pressure(ambient):
    # 5 % of a 2 MPa peak is below the ambient an absolute transducer reads: without its quiet level the burn is the whole record
    p = process.prepare(_pc_record(ambient), {"filter": {"mode": "none"}})
    assert p.start_s == pytest.approx(0.0, abs=2 * p.dt) and p.end_s == pytest.approx(2.0, abs=2 * p.dt)
    assert p.baseline == pytest.approx(ambient)
    assert p.threshold == pytest.approx(ambient + 0.05 * (2.0e6 - ambient))


def test_record_that_starts_in_the_burn_keeps_the_plain_threshold():
    p = process.prepare(_pc_record(101325.0, t0=0.5), {"filter": {"mode": "none"}})
    assert p.baseline == 0.0 and p.start_s == p.t[0]


@pytest.mark.parametrize("tz", [None, 0.4, "burn_start"])
def test_handles_read_back_through_the_time_shift(tz):
    # what the page does: result time + time_shift_s goes back into the settings, for any time zero
    rec, _ = R.planted("x", channels="thrust", noise=0.002, seed=3)
    st = {} if tz is None else {"time_zero_s": tz}
    a = process.prepare(rec["record"], st)
    red = reduce.reduce(a)["burn"]
    assert red["time_shift_s"] == a.time_shift_s and red["threshold_fraction"] == 0.05
    b = process.prepare(rec["record"], dict(st, burn={"start_s": red["start_s"] + red["time_shift_s"], "end_s": red["end_s"] + red["time_shift_s"]}))
    assert b.start_s == pytest.approx(a.start_s, abs=1e-9) and b.end_s == pytest.approx(a.end_s, abs=1e-9)
    # a handle at the end of the shifted record survives the round-off
    c = process.prepare(rec["record"], dict(st, burn={"end_s": float(a.t[-1]) + a.time_shift_s + 1e-13}))
    assert c.end_s == pytest.approx(float(c.t[-1]))


def test_dead_pressure_channel_reduces_without_cstar_and_cf():
    rec, _ = R.planted("x", channels="thrust", noise=0.002, seed=3)
    ch = dict(rec["record"].channels, pc=[0.0] * rec["record"].rows)
    p = process.prepare(importer.from_channels(ch))
    out = reduce.reduce(p, {"throat_diameter_m": 0.02, "propellant_mass_kg": 1.0})
    assert "cf" not in out["kpis"] and "cstar_m_s" not in out["kpis"] and out["kpis"]["isp_s"]["value"] > 0
    assert "Cf" in out["missing"] and "c*" in out["missing"]


def test_pressure_only_cannot_give_the_cf_efficiency():
    rec, tr = synth.solid_record(noise=0.005, seed=1)
    rec.channels.pop("thrust")
    p = process.prepare(rec, R.QUIET)
    with pytest.raises(TestDataError) as e:
        calibrate.calibrate(p, "solid_bates", tr["fixed"])
    assert e.value.code == "UNIDENTIFIABLE"
    cal = calibrate.calibrate(p, "solid_bates", tr["fixed"], free=["a", "n", "eta_cstar"])
    assert all(r["std_error"] > 0 for r in cal["parameters"])


def test_plot_series_keep_the_burn_channels_peak():
    n = 20001
    t = np.linspace(0.0, 4.0, n)
    f = np.where((t > 1.0) & (t < 3.0), 500.0, 0.0)
    f[8000:8004] = 900.0                                   # four samples: too wide for the despiker, far narrower than a plot block
    rec = {"id": "r", "channels": {"time": t.tolist(), "pc": (1e6 * (f > 0)).tolist(), "thrust": f.tolist()}, "settings": {"filter": {"mode": "none"}}}
    _, out = module.run_record(rec)
    for s in out["series"].values():
        assert len(s["t_s"]) == len(s["thrust"]) == len(s["pc"]) < n
        assert max(s["thrust"]) == 900.0
