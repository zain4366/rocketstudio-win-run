"""T21: throat erosion in the solid ballistics (SOL-12), the .ric erosion coefficient, and the erosion fit from a static fire (TST-08)."""

import copy
import json
import math
from pathlib import Path

import numpy as np
import pytest

from rocketstudio.solid import burnback, checks, erosion, motor as SM, ric
from rocketstudio.solid.module import NozzleIn, SolidInputs

RIC = Path(__file__).resolve().parents[1] / "data" / "ric"


def knsb():
    r = ric.read((RIC / "bates_knsb.ric").read_bytes(), "bates_knsb.ric")
    return r["inputs"], dict(r["settings"], map_size=192)


def parts(inputs, settings):
    inp = SolidInputs.model_validate(inputs)
    d = inp.model_dump(mode="python")
    d["segments"] = [s.geometry() for s in inp.segments]
    s = SM.settings_in_force(settings)
    geo = burnback.motor_geometry(d["segments"], map_size=s["map_size"], web_steps=s["web_steps"], backend=s["fmm_backend"],
                                  free_volume=float(d.get("free_volume_m3", 0.0)), contour_levels=s["contour_levels"])
    return d, s, geo


def test_absent_input_is_not_dumped():
    n = NozzleIn(throat_diameter_m=0.01, exit_diameter_m=0.03)
    assert "throat_erosion" not in n.model_dump(mode="python")
    inp, _ = knsb()
    d = SolidInputs.model_validate(inp).model_dump(mode="python")
    assert "throat_erosion" not in d["nozzle"]


@pytest.mark.parametrize("transients", [True, False])
def test_zero_rate_is_the_solver_before(transients):
    inp, st = knsb()
    st = dict(st, transients=transients)
    a = checks.solve(inp, st).values
    z = copy.deepcopy(inp)
    z["nozzle"]["throat_erosion"] = {"material": "graphite", "model": "pressure", "rate": 0.0}
    b = checks.solve(z, st).values
    sa = json.dumps(a, sort_keys=True)
    sb = json.dumps(b, sort_keys=True)
    assert sa == sb


@pytest.mark.parametrize("transients", [True, False])
def test_constant_rate_area_is_analytic_and_pressure_falls(transients):
    inp, st = knsb()
    d, s, geo = parts(inp, dict(st, transients=transients))
    base = SM.simulate_all(d, geo, s)
    d2 = copy.deepcopy(d)
    d2["nozzle"]["throat_erosion"] = {"material": "graphite", "model": "constant", "rate": 2e-4}
    r = SM.simulate_all(d2, geo, s, gas=base["gas"])["runs"]["nominal"]
    ch = r.channels
    ana = 0.25 * math.pi * (d["nozzle"]["throat_diameter_m"] + 2 * 2e-4 * ch["t_s"]) ** 2
    assert np.max(np.abs(ch["throat_area_m2"] - ana) / ana) <= 1e-9
    assert np.array_equal(ch["kn"], ch["burning_area_m2"] / ch["throat_area_m2"])
    assert r.summary["pc_max_Pa"] < base["runs"]["nominal"].summary["pc_max_Pa"]
    assert r.summary["throat_erosion"]["throat_growth_m"] == pytest.approx(2 * 2e-4 * float(ch["t_s"][-1]), rel=1e-12)


def test_pressure_model_growth_is_twice_c_times_the_pressure_integral():
    inp, st = knsb()
    d, s, geo = parts(inp, dict(st, transients=False))
    d["nozzle"]["throat_erosion"] = {"material": "graphite", "model": "pressure", "rate": 1e-10}
    r = SM.simulate_all(d, geo, s)["runs"]["nominal"]
    ch = r.channels
    I = float(np.sum(0.5 * (ch["pc_Pa"][1:] + ch["pc_Pa"][:-1]) * np.diff(ch["t_s"])))
    assert r.summary["throat_erosion"]["throat_growth_m"] == pytest.approx(2e-10 * I, rel=1e-9)
    assert np.all(np.diff(ch["throat_diameter_m"]) >= 0)


def test_coefficients_at_the_design_diameter_are_the_gas_values():
    inp, st = knsb()
    d, s, geo = parts(inp, st)
    base = SM.simulate_all(d, geo, s)
    th = erosion.Throat(SM.make_nozzle(d["nozzle"]), base["gas"])
    e, pepc, cf = th.coeffs(th.d0)
    assert pepc == base["gas"].pe_over_pc
    e2, pepc2, cf2 = th.coeffs(th.d0 * 1.2)
    assert e2 < e and pepc2 > pepc
    assert erosion.mach_supersonic(1.0, 1.2) == 1.0
    M = erosion.mach_supersonic(4.0, 1.2)
    g = 1.2
    area = (1 / M) * ((2 / (g + 1)) * (1 + 0.5 * (g - 1) * M * M)) ** ((g + 1) / (2 * (g - 1)))
    assert area == pytest.approx(4.0, rel=1e-10)


def test_ric_erosion_coefficient_is_imported():
    r = ric.read((RIC / "bates_knsb_erosion.ric").read_bytes(), "bates_knsb_erosion.ric")
    te = r["inputs"]["nozzle"]["throat_erosion"]
    assert te["model"] == "pressure" and te["rate"] == 1e-10
    assert not any("erosion coefficient" in w and "not imported" in w for w in r["warnings"])
    v = checks.solve(r["inputs"], dict(r["settings"], map_size=192)).values
    assert v["nominal"]["throat_erosion"]["throat_growth_m"] > 0
    assert "throat_diameter_m" in v["nominal"]["curves"] and v["nozzle"]["throat_erosion"]["model"] == "pressure"


def test_tst08_fit_recovers_the_coefficient():
    from rocketstudio.testdata import erosion as E, process
    inp, st = knsb()
    syn = E.synthetic(inp, 1e-10, settings=st)

    def fit(noise, dsd, seed):
        rec, pre, post = E.noisy_record(syn, noise_rel=noise, diameter_sd_m=dsd, seed=seed)
        p = process.prepare(rec, {"filter": {"mode": "none"}, "despike": False, "tare": {"mode": "none"},
                                  "burn": {"channel": "pc", "start_s": float(syn["t_s"][0]), "end_s": float(syn["t_s"][-1])}})
        return E.fit(p, pre, post, max(dsd, 1e-12))
    nf = fit(0.0, 0.0, 0)
    assert nf["value"] == pytest.approx(1e-10, rel=1e-4)
    inside = 0
    for s in range(1, 21):
        r = fit(0.01, 2e-5, s)["parameters"][0]
        inside += r["ci_low"] <= 1e-10 <= r["ci_high"]
        assert set(r) >= {"id", "value", "std_error", "ci_low", "ci_high", "level", "unit", "method", "points", "dof"}
    assert inside >= 16


def test_tst08_through_the_module_and_stale():
    from rocketstudio.core import pipeline, schema, state
    inp, st = knsb()
    v = checks.solve(inp, st).values
    cur = v["nominal"]["curves"]
    keep = [0] + [i for i in range(1, len(cur["t_s"])) if cur["t_s"][i] > cur["t_s"][i - 1]]
    p = schema.new_project("t21")
    p.modules["test_data"] = schema.ModuleData(inputs={
        "records": [{"id": "e", "name": "e", "channels": {"time": [cur["t_s"][i] for i in keep], "pc": [cur["pc_Pa"][i] for i in keep],
                                                          "thrust": [cur["thrust_amb_N"][i] for i in keep]},
                     "mapping": {"columns": {"time": {"column": "t"}}}, "settings": {"filter": {"mode": "none"}}}],
        "active": "e", "erosion": {"record_id": "e", "throat_pre_m": 0.014, "throat_post_m": 0.0145, "diameter_sd_m": 2e-5}})
    pipeline.solve(p, "test_data", upstream=False)
    vals = p.results["test_data"].values
    assert vals["erosion"]["value"] > 0
    assert any(u["id"] == "erosion_coeff" and u["target"] == "solid" for u in vals["uncertainty"])
    p.modules["test_data"].inputs["erosion"]["throat_post_m"] = 0.0146
    assert state.status(p, "test_data") == "stale"


def test_testdata_inputs_without_erosion_dump_as_before():
    from rocketstudio.testdata.module import TestDataInputs
    d = TestDataInputs.model_validate({"records": []}).model_dump(mode="python")
    assert "erosion" not in d


def test_v_sol_12_golden_runner_passes():
    """V-SOL-12 runs in the golden harness (verify_T8 A1 wants every V-SOL case): zero bit for bit, constant-rate area, inversion."""
    from rocketstudio.core import golden
    assert "solid_throat_erosion" in golden.registry()
    case = golden.load_case(golden.CASES_DIR / "V-SOL-12")
    out = golden.registry()["solid_throat_erosion"](case, {})
    assert out["reference"]["status"] == "pass", out["reference"]
    assert {p["key"] for p in out["points"]} == {"BATES x3 pressure 1e-10", "BATES x3 constant 2e-4", "inverse"}
